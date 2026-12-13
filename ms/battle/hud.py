"""
戰鬥隊伍列（HUD）四張卡的小分類器 hud_v1（2026-12-13）。只讀圖，不碰手機、不點擊。

每張卡兩個頭：
- turn：active（輪到它、浮起來、沒有「思考中」）／thinking（浮起來＋「思考中」，連線隊友的回合）／idle（在原位）
- ss：none／ok1（白字 OK＋紅圈數字，還能再升一段）／ok2（黃字 OK，或白字 OK 沒紅圈＝一段 SS 已滿）／armed（「GO!」，SS 已啟動）

執行期只用 onnxruntime、numpy、PIL（不 import torch）。模型、說明檔不在、onnxruntime 載入失敗、圖讀不到：classify 一律回 None，
不丟例外——呼叫端照舊走 turn.py／ss.py 的手做判斷。載入失敗只試一次（記住原因，免得每一幀都重讀檔）。

前處理（必須和訓練一模一樣；數值全在 assets/vision/hud_v1.json 的 crop_spec，這裡不 import ms.core.devices）：
  截圖 → 遊戲範圍 rect（截圖本身的寬高比已經是遊戲畫面時用整張，例如 iPad 750x1282、主手機 750x1630）
  → 等於「LANCZOS 等比縮成寬 750」的座標系（ms.battle.view.load）→ 第 k 格框＝(badge_x[k]+box_dx, badge_y[裝置]+box_dy)
  → 超出畫面補黑 → BILINEAR 縮成 128x128 → 存成 JPEG（input.jpeg_q，訓練圖就是這樣存的）再讀回 → BILINEAR 縮成 input_size
  → (x/255−mean)/std。
  為了快，不把整張縮成寬 750：每一格直接用 PIL resize(box=原圖座標) 做同一個 LANCZOS（2026-12-13 量：和整張縮再裁平均差 ≤0.4 灰階）。

安全規則（SS）：ss(k) 只在 armed 機率 < armed_guard、最高類別機率 ≥ ss_min_prob、而且贏第二名 ≥ ss_min_margin 時才回 ok1／ok2；
armed 機率 ≥ armed_guard 一律回 "armed"（呼叫端看到 armed 或 None 都要當「不要再點這張卡」——再點會把已啟動的 SS 取消）。

開關：環境變數 MS_USE_HUD_ONNX（預設開；"0" 關掉）。每次呼叫都重讀，A/B 不用重開程式。
"""
import io
import json
import os
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from ms import ROOT

VISION = os.path.join(ROOT, "assets", "vision")
MODEL_PATH = os.path.join(VISION, "hud_v1.onnx")
INFO_PATH = os.path.join(VISION, "hud_v1.json")
TURN_CLASSES = ("active", "thinking", "idle")
SS_CLASSES = ("none", "ok1", "ok2", "armed")
# onnxruntime 執行緒數：2026-12-13 主環境量 batch-4 推論中位數 1 執行緒 3.8 ms、2 執行緒 2.0 ms、4 執行緒 2.4 ms（舊一版較大的網路），用 2。
THREADS = 2
ASPECT_TOL = 0.012        # 截圖寬高比和遊戲畫面差這麼多以內＝截圖已經是遊戲畫面（rect 用整張）


def enabled() -> bool:
    """MS_USE_HUD_ONNX 不是 "0"，而且模型＋說明檔載入得了。"""
    return _switch_on() and default()._load()


def _switch_on() -> bool:
    return os.environ.get("MS_USE_HUD_ONNX", "1").strip() != "0"


class HudSlot:
    """一張卡的結果。turn／ss＝argmax（沒套門檻）；要套門檻請用 HudFrame.ss(k)、active_slot()。"""
    __slots__ = ("k", "turn", "turn_probs", "ss_raw", "ss_probs")

    def __init__(self, k: int, turn_p: Any, ss_p: Any) -> None:
        self.k = k
        self.turn_probs = {c: round(float(p), 4) for c, p in zip(TURN_CLASSES, turn_p)}
        self.ss_probs = {c: round(float(p), 4) for c, p in zip(SS_CLASSES, ss_p)}
        self.turn = max(self.turn_probs, key=lambda c: self.turn_probs[c])
        self.ss_raw = max(self.ss_probs, key=lambda c: self.ss_probs[c])

    def to_dict(self) -> Dict[str, Any]:
        return {"k": self.k, "turn": self.turn, "turn_probs": self.turn_probs, "ss_raw": self.ss_raw, "ss_probs": self.ss_probs}

    def __repr__(self) -> str:
        return f"HudSlot({self.k}, turn={self.turn} {self.turn_probs[self.turn]:.2f}, ss={self.ss_raw} {self.ss_probs[self.ss_raw]:.2f})"


class HudFrame:
    """一張截圖四張卡的結果。slots[0..3]＝第 1～4 張；slot(k) 用 1～4。ms＝這一張花的毫秒（裁切＋推論）。"""

    def __init__(self, slots: List[HudSlot], device: str, th: Dict[str, float], ms: float) -> None:
        self.slots, self.device, self.th, self.ms = slots, device, th, ms

    def slot(self, k: int) -> HudSlot:
        return self.slots[k - 1]

    def turn(self, k: int) -> str:
        return self.slots[k - 1].turn

    def active_slot(self) -> Optional[int]:
        """最像「輪到它」的那一張：active 機率 ≥ active_min_prob，而且贏第二像的 ≥ active_min_margin；否則 None（不猜）。"""
        ps = sorted(((s.turn_probs["active"], s.k) for s in self.slots), reverse=True)
        (p1, k1), (p2, _) = ps[0], ps[1]
        if p1 >= self.th["active_min_prob"] and p1 - p2 >= self.th["active_min_margin"]:
            return k1
        return None

    def thinking_slots(self) -> List[int]:
        """thinking 機率 ≥ thinking_min_prob 的卡（連線隊友在想）。"""
        return [s.k for s in self.slots if s.turn_probs["thinking"] >= self.th["thinking_min_prob"]]

    def ss(self, k: int) -> Optional[str]:
        """第 k 張的 SS：'none'／'ok1'／'ok2'／'armed'，信心不夠回 None。armed 機率 ≥ armed_guard 一律 'armed'（不准點）。"""
        p = self.slots[k - 1].ss_probs
        if p["armed"] >= self.th["armed_guard"]:
            return "armed"
        top = sorted(p.values(), reverse=True)
        best = max(p, key=lambda c: p[c])
        if p[best] >= self.th["ss_min_prob"] and top[0] - top[1] >= self.th["ss_min_margin"]:
            return best
        return None

    def to_dict(self) -> Dict[str, Any]:
        return {"device": self.device, "ms": round(self.ms, 2), "active_slot": self.active_slot(),
                "thinking_slots": self.thinking_slots(), "ss": {k: self.ss(k) for k in (1, 2, 3, 4)},
                "slots": [s.to_dict() for s in self.slots]}

    def __repr__(self) -> str:
        return (f"HudFrame({self.device}, active={self.active_slot()}, thinking={self.thinking_slots()}, "
                f"ss={[self.ss(k) for k in (1, 2, 3, 4)]}, {self.ms:.1f} ms)")


def _open(img: Any) -> Any:
    from PIL import Image
    if isinstance(img, Image.Image):
        im = img
    elif isinstance(img, (bytes, bytearray, memoryview)):
        im = Image.open(io.BytesIO(bytes(img)))
    else:
        im = Image.open(os.fspath(img))
    return im if im.mode == "RGB" else im.convert("RGB")


class HudClassifier:
    """model_path／info_path 沒給就用 assets/vision/hud_v1.{onnx,json}。整個程式共用 default()。"""

    def __init__(self, model_path: Optional[str] = None, info_path: Optional[str] = None, threads: int = THREADS) -> None:
        self.model_path = model_path or MODEL_PATH
        self.info_path = info_path or (os.path.splitext(self.model_path)[0] + ".json" if model_path else INFO_PATH)
        self.threads = threads
        self._lock = threading.Lock()
        self._sess: Any = None
        self._why = ""
        self.info: Dict[str, Any] = {}
        self.th: Dict[str, float] = {}

    @property
    def why(self) -> str:
        return self._why

    def _load(self) -> bool:
        if self._sess is not None:
            return True
        if self._why:
            return False
        with self._lock:
            if self._sess is not None or self._why:
                return self._sess is not None
            try:
                if not os.path.exists(self.model_path):
                    raise FileNotFoundError(f"沒有模型檔 {os.path.basename(self.model_path)}")
                with open(self.info_path, encoding="utf-8") as fh:
                    info = json.load(fh)
                if tuple(info["classes"]["turn"]) != TURN_CLASSES or tuple(info["classes"]["ss"]) != SS_CLASSES:
                    raise ValueError("hud json 的類別和程式不一樣")
                cs = info["crop_spec"]
                for key in ("crop_px", "box_dx", "box_dy", "badge_x", "devices"):
                    if key not in cs:
                        raise ValueError(f"hud json 的 crop_spec 少了 {key}")
                th = {k: float(v) for k, v in info["thresholds"].items()}
                for key in ("active_min_prob", "active_min_margin", "thinking_min_prob", "ss_min_prob", "ss_min_margin", "armed_guard"):
                    if key not in th:
                        raise ValueError(f"hud json 的 thresholds 少了 {key}")
                import numpy as np
                import onnxruntime as ort
                so = ort.SessionOptions()
                so.intra_op_num_threads = self.threads
                so.inter_op_num_threads = 1
                so.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
                so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
                so.log_severity_level = 3
                sess = ort.InferenceSession(self.model_path, sess_options=so, providers=["CPUExecutionProvider"])
                outs = [o.name for o in sess.get_outputs()]
                if outs[:2] != ["turn", "ss"]:
                    raise ValueError(f"模型輸出 {outs}，應該是 turn、ss")
                n = int(info["input"]["size"])
                self._in_name = sess.get_inputs()[0].name
                self._mean = np.array(info["input"]["mean"], dtype=np.float32).reshape(1, 3, 1, 1)
                self._std = np.array(info["input"]["std"], dtype=np.float32).reshape(1, 3, 1, 1)
                self._n = n
                self._jpeg_q = int(info["input"].get("jpeg_q") or 0)
                self.info, self.th = info, th
                self._sess = sess
            except Exception as e:      # 沒裝 onnxruntime、檔案壞掉……：之後都回 None
                self._why = f"{type(e).__name__}: {e}"
                return False
        return True

    # ---------- 裁切（和 tools/vision/hud_dataset.crop_slot 同一個框）----------
    def game_rect(self, size: Tuple[int, int], device: str) -> Tuple[float, float, float, float]:
        """截圖寬高 → 遊戲範圍 rect。截圖寬高比已經等於遊戲畫面（±ASPECT_TOL）就用整張。"""
        d = self.info["crop_spec"]["devices"][device]
        rect = tuple(float(v) for v in d["rect"])
        w, h = size
        if rect != (0.0, 0.0, 1.0, 1.0) and abs(w / h - float(d["aspect"])) <= ASPECT_TOL:
            return (0.0, 0.0, 1.0, 1.0)
        return rect

    def crops(self, img: Any, device: str) -> List[Any]:
        """完整截圖 → 四張 128x128 PIL 裁切（和 ml_work/hud/crops 的訓練圖同一個做法）。"""
        from PIL import Image
        im = _open(img)
        cs = self.info["crop_spec"]
        W, H = im.size
        x0, y0, x1, y1 = self.game_rect((W, H), device)
        gx0, gy0 = round(x0 * W), round(y0 * H)
        gw, gh = round(x1 * W) - gx0, round(y1 * H) - gy0
        w750 = 750
        h750 = gh if gw == w750 else round(gh * w750 / gw)
        sx, sy = gw / w750, gh / h750                       # 寬 750 的 1 px ＝ 原圖幾 px
        by = int(cs["devices"][device]["badge_y"])
        (dx0, dx1), (dy0, dy1), px = cs["box_dx"], cs["box_dy"], int(cs["crop_px"])
        out = []
        for bx in cs["badge_x"]:
            bx0, by0, bx1, by1 = bx + dx0, by + dy0, bx + dx1, by + dy1
            cx0, cy0, cx1, cy1 = max(0, bx0), max(0, by0), min(w750, bx1), min(h750, by1)
            canvas = Image.new("RGB", (bx1 - bx0, by1 - by0))
            if cx1 > cx0 and cy1 > cy0:
                if gw == w750:
                    part = im.crop((gx0 + cx0, gy0 + cy0, gx0 + cx1, gy0 + cy1))
                else:
                    part = im.resize((cx1 - cx0, cy1 - cy0), Image.LANCZOS,
                                     box=(gx0 + cx0 * sx, gy0 + cy0 * sy, gx0 + cx1 * sx, gy0 + cy1 * sy))
                canvas.paste(part, (cx0 - bx0, cy0 - by0))
            out.append(canvas.resize((px, px), Image.BILINEAR))
        return out

    def tensor(self, crops: List[Any]) -> Any:
        """128x128 裁切 →（訓練圖是 JPEG：先照 input.jpeg_q 存成 JPEG 再讀回，雜訊和訓練一樣）→ BILINEAR 縮成 input_size → 正規化。"""
        import numpy as np
        from PIL import Image
        n, q = self._n, self._jpeg_q
        arr = []
        for c in crops:
            if q and c.size != (n, n):
                b = io.BytesIO()
                c.save(b, "JPEG", quality=q)
                b.seek(0)
                c = Image.open(b).convert("RGB")
            arr.append(np.asarray(c if c.size == (n, n) else c.resize((n, n), Image.BILINEAR), dtype=np.float32))
        a = np.stack(arr)
        a = a.transpose(0, 3, 1, 2) / 255.0
        return np.ascontiguousarray((a - self._mean) / self._std, dtype=np.float32)

    def probs(self, crops: List[Any]) -> Tuple[Any, Any]:
        """128x128（或 input_size）裁切清單 → (turn 機率 Nx3, ss 機率 Nx4)。"""
        import numpy as np
        x = self.tensor(crops)
        with self._lock:
            t, s = self._sess.run(["turn", "ss"], {self._in_name: x})

        def sm(z: Any) -> Any:
            z = z - z.max(axis=1, keepdims=True)
            e = np.exp(z)
            return e / e.sum(axis=1, keepdims=True)
        return sm(t), sm(s)

    def classify(self, img: Any, device: str) -> Optional[HudFrame]:
        """完整截圖（PIL／路徑／PNG bytes）＋裝置名 → HudFrame；關掉、載入失敗、讀圖失敗都回 None，不丟例外。"""
        try:
            if not _switch_on() or not self._load():
                return None
            if device not in self.info["crop_spec"]["devices"]:
                return None
            t0 = time.perf_counter()
            tp, sp = self.probs(self.crops(img, device))
            slots = [HudSlot(k, tp[k - 1], sp[k - 1]) for k in (1, 2, 3, 4)]
            return HudFrame(slots, device, dict(self.th), (time.perf_counter() - t0) * 1000.0)
        except Exception:
            return None


_default: Optional[HudClassifier] = None
_default_lock = threading.Lock()


def default() -> HudClassifier:
    """共用的分類器（整個程式只載入一次模型）。"""
    global _default
    if _default is None:
        with _default_lock:
            if _default is None:
                _default = HudClassifier()
    return _default


def classify(img: Any, device: str) -> Optional[HudFrame]:
    """用共用的分類器看一張完整截圖。MS_USE_HUD_ONNX=0、模型不在、失敗 → None（不丟例外）。"""
    try:
        return default().classify(img, device)
    except Exception:
        return None
