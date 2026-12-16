"""
戰鬥盤面物件偵測（2026-12-07 board_v1.onnx：YOLO11n 8 類；2026-12-08 起優先用 board_v2.onnx：11 類；
2026-12-10 起 board_v3.onnx＋board_v3.json 都在時優先用 v3：v2 的 11 類照順序＋第 12 類 ally＝我方球的圓形本體）。只讀圖，不碰手機。

執行期只用 onnxruntime、numpy、PIL（不 import torch／ultralytics）。模型、說明檔不存在或 onnxruntime 載入失敗時
一律回空結果（BoardDetections.ok=False），不丟例外——呼叫端照舊走手做的判斷。

模型選擇（pick_model）：預設用「兩個檔都在」的最高版（v3 → v2 → v1）；v3 不在時和以前一樣是 v2 優先、退回 v1。
環境變數 MS_BOARD_MODEL＝v1／v2／v3 可以強制指定（A/B 用；指定的那一版檔案不在就照預設順序退回）。board_v1.onnx 保留不刪。
某一類能不能在某台用：class_usable(類別, 裝置)（json 的 unreliable_classes、unreliable_on_device；iPhone 7 當 iPhone 8 查）。

輸入：`ms.battle.view.load(png, rect)` 的陣列（寬 750 的遊戲畫面，int16 或 uint8，RGB）。訓練圖就是這個陣列存成
JPEG，再 letterbox（等比縮到長邊 640、灰 114 置中補邊）。這裡的前處理必須和訓練一模一樣（board_v*.json
的 crop_spec），所以**不要**直接把原始截圖丟進來。

座標慣例（和 view.enemies_in／find_boss 一樣，遊戲座標 0～1）：
- x、x0、x1、w 除以遊戲圖的「寬」（750）；
- y、y0、y1、h 除以遊戲圖的「高」（750x1334 → 1334；main16pm 1630；iPad 1282）。
  所以 w 和 h 的分母不同，正方形的東西 w != h；要換成 u（寬 750 的像素）用 x*750、y*750/aspect（planner.to_u）。
每個框：{x, y（框中心）, x0, y0, x1, y1, w, h, conf}，數值都是 Python float。

類別、門檻、不可靠類別**一律從模型對應的 .json 讀**（classes、conf_threshold、unreliable_classes、unreliable_on_device），
不寫死在程式裡：
- unreliable_classes（v1：mine；v2：move_panel、mine、damage_wall）**預設不輸出**、也不在 by_class 裡。要看原始輸出得自己給
  include_unreliable=True，結果放在 BoardDetections.unreliable，不混進 by_class。
- unreliable_on_device（v2：ipad 的 warp，iPad val 召回 0.07）：那台的那一類預設不輸出——by_class 仍有這個鍵但是空的
  （下游 by_class["warp"] 照樣能用），include_unreliable=True 時框放在 unreliable。裝置從圖高認（device_of；
  和 view.y_shift 一樣用 devices.PROFILES 的 aspect），也可以 detect(..., device=) 直接給。

開關：環境變數 MS_USE_ONNX（預設 "1"；"0" 關掉）。**每次呼叫都重讀**，方便 A/B。關掉時 detect 回空結果、
view.targets 走舊行為。
"""
import json
import os
import threading
from typing import Any, Dict, List, Optional, Tuple

from ms import ROOT

VISION = os.path.join(ROOT, "assets", "vision")
MODEL_V1 = os.path.join(VISION, "board_v1.onnx")
INFO_V1 = os.path.join(VISION, "board_v1.json")
MODEL_V2 = os.path.join(VISION, "board_v2.onnx")
INFO_V2 = os.path.join(VISION, "board_v2.json")
MODEL_V3 = os.path.join(VISION, "board_v3.onnx")      # 2026-12-10：v2 的 11 類＋ally（還在訓練，檔案不在時照舊用 v2）
INFO_V3 = os.path.join(VISION, "board_v3.json")
V1_CLASSES = ("boss", "enemy", "weakpoint", "move_panel", "warp", "block", "mine", "gravity")   # 讀不到 json 時的保底


def pick_model() -> Tuple[str, str]:
    """(模型檔, 說明檔)：預設用兩個檔都在的最高版（v3 → v2 → v1）。MS_BOARD_MODEL＝v1／v2／v3 強制
    （那一版不齊就照預設順序退回）。v3 不在時結果和以前一樣（v2 優先、MS_BOARD_MODEL=v1 用 v1）。"""
    want = os.environ.get("MS_BOARD_MODEL", "").strip().lower()
    ver = {"v3": (MODEL_V3, INFO_V3), "v2": (MODEL_V2, INFO_V2), "v1": (MODEL_V1, INFO_V1)}
    order = [ver["v3"], ver["v2"], ver["v1"]]
    if want in ver:
        order.remove(ver[want])
        order.insert(0, ver[want])
    for m, i in order:
        if os.path.exists(m) and os.path.exists(i):
            return m, i
    return order[-1]                 # 都不齊：和以前一樣回順序最後一個（載入時失敗、回空結果）


def _read_info(path: str) -> Dict[str, Any]:
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return {}


MODEL_PATH, INFO_PATH = pick_model()
_INFO = _read_info(INFO_PATH)
# 模組層級的類別表＝預設模型 json 的（給 BoardDetections 的預設鍵、__getattr__ 用）；偵測器自己的以它載入的 json 為準。
CLASSES: Tuple[str, ...] = tuple(_INFO.get("classes") or V1_CLASSES)
# 不可靠、預設不輸出的類別（原因見 json 的 unreliable_classes）
UNRELIABLE = frozenset(_INFO.get("unreliable_classes") or ({"mine"} if CLASSES == V1_CLASSES else ()))
# 某台裝置不可靠的類別 {裝置: frozenset(類別)}（json 的 unreliable_on_device）
UNRELIABLE_ON_DEVICE: Dict[str, frozenset] = {d: frozenset(v) for d, v in (_INFO.get("unreliable_on_device") or {}).items()}
IMGSZ = 640
PAD = 114
# onnxruntime 執行緒數：M4 有 4 顆效能核。2026-12-07 主環境量（roa_left.jpg，整個 detect 含前處理與 NMS，100 次中位數）：
# 預設（全部 10 核）28.9 ms、2 執行緒 24.8、4 執行緒 22.1、6 執行緒 32.3、8 執行緒 36.8（多了會排到效率核被拖慢）。
# 其中推論約 18.5 ms、PIL 縮放 2.8 ms、其他 <1 ms。關掉 spinning 或記憶體 arena 都比較慢（20.6／20.5 ms 推論）。
# CoreML EP（onnxruntime 內建，不用新套件）推論 4.4 ms，但輸出和 CPU 不一樣（框座標最多差 9 px、分數差 0.009，像是 fp16），
# 門檻附近的框會進進出出，所以不用；要用得先另外驗過整個 val。
THREADS = 4
DEVICE_TOL = 6          # 圖高和 750／aspect 差這麼多以內算那台（同 view.SHIFT_TOL）


def device_of(h: int) -> str:
    """寬 750、高 h 的遊戲圖是哪一台（devices.PROFILES 的 aspect）；iPhone 7／8 同高回 "iphone8"；認不得回 ""。
    範圍內有好幾台時取最接近的（一樣近取 PROFILES 裡前面那台）：iPhone XS 1624 和 16PM 1630.4 只差 6.4，不能靠順序。
    知道是哪一台的呼叫端請直接傳裝置名（detect(..., device=)、hp.read(..., device=)），不要靠圖高。"""
    try:
        from ms.core.devices import PROFILES
    except Exception:
        return ""
    best = None
    for name, p in PROFILES.items():
        a = p.get("aspect")
        if a and abs(h - 750 / a) <= DEVICE_TOL and (best is None or abs(h - 750 / a) < best[0]):
            best = (abs(h - 750 / a), name)
    if not best:
        return ""
    return "iphone8" if best[1] == "iphone7" else best[1]


def _dev_keys(device: Optional[str]) -> Tuple[str, ...]:
    """unreliable_on_device 要查的鍵：裝置本身＋iPhone 7 當成 iPhone 8（device_of 也把 7 認成 8，兩種寫法都要擋）。"""
    d = (device or "").strip()
    return tuple(k for k in {d, "iphone8" if d == "iphone7" else ""} if k)


def usable_in(info: Dict[str, Any], cls: str, device: Optional[str] = None) -> bool:
    """說明檔 info（board_v*.json 的內容）有這一類，而且不在 unreliable_classes、也不在 unreliable_on_device[這台]。
    device 給 PROFILES 的名字（iphone7／iphone8／main16pm／ipad）；空字串或 None＝只看全域的不可靠類別。"""
    classes = tuple(str(c) for c in (info.get("classes") or ()))
    if cls not in classes or cls in set(info.get("unreliable_classes") or ()):
        return False
    on_dev = info.get("unreliable_on_device") or {}
    return not any(cls in set(on_dev.get(k) or ()) for k in _dev_keys(device))


def class_usable(cls: str, device: Optional[str] = None) -> bool:
    """共用偵測器（default()，也就是 detect() 用的那一個模型）的 json 裡，這一類能不能在這台用（usable_in）。
    只讀說明檔，不載入 onnxruntime；說明檔讀不到就是 False。v1／v2 沒有 ally：class_usable("ally", …) 一律 False。"""
    return default().usable(cls, device)


def enabled() -> bool:
    """MS_USE_ONNX 不是 "0" 就開（每次呼叫都讀，A/B 不用重開程式）。"""
    return os.environ.get("MS_USE_ONNX", "1").strip() != "0"


class BoardDetections:
    """一張畫面的偵測結果。by_class[類別名] = [{x, y, x0, y0, x1, y1, w, h, conf}, ...]（信心高到低）。
    ok=False：沒跑（開關關掉、模型不存在、載入或推論失敗），每一類都是空的；why 說明原因。"""

    __slots__ = ("by_class", "ok", "why", "unreliable", "ms", "model", "device")

    def __init__(self, by_class: Optional[Dict[str, List[Dict[str, float]]]] = None, ok: bool = False,
                 why: str = "", unreliable: Optional[Dict[str, List[Dict[str, float]]]] = None, ms: float = 0.0,
                 classes: Optional[Tuple[str, ...]] = None, skip: Any = None, model: str = "", device: str = ""):
        """classes／skip：預設鍵用的類別表和不放進 by_class 的類別（沒給＝模組預設 CLASSES／UNRELIABLE）。
        model：哪一個模型檔（檔名）；device：認到的裝置（device_of；認不得是 ""）。"""
        cl = CLASSES if classes is None else tuple(classes)
        sk = UNRELIABLE if skip is None else frozenset(skip)
        self.by_class = {c: [] for c in cl if c not in sk}
        self.by_class.update(by_class or {})
        self.ok, self.why, self.ms = ok, why, ms
        self.unreliable = unreliable or {}
        self.model, self.device = model, device

    def __getitem__(self, cls: str) -> List[Dict[str, float]]:
        return self.by_class.get(cls, [])

    def __getattr__(self, cls: str) -> List[Dict[str, float]]:
        if cls.startswith("__") or cls in self.__slots__:      # copy／pickle 時 by_class 還沒設：不能再讀 self.by_class（會無限遞迴）
            raise AttributeError(cls)
        if cls in CLASSES or cls in self.by_class:
            return self.by_class.get(cls, [])
        raise AttributeError(cls)

    def to_dict(self) -> Dict[str, Any]:
        return {"ok": self.ok, "why": self.why, **{c: list(v) for c, v in self.by_class.items()}}

    def __repr__(self) -> str:
        n = ", ".join(f"{c}={len(v)}" for c, v in self.by_class.items() if v)
        return f"BoardDetections(ok={self.ok}, {n or self.why or '空'})"


def _nms(boxes: Any, scores: Any, cls: Any, iou_thr: float) -> List[int]:
    """分類別貪婪 NMS（純 NumPy）。boxes：(N,4) xyxy。回傳保留的索引（各類別內信心高到低）。"""
    import numpy as np
    keep: List[int] = []
    for c in np.unique(cls):
        idx = np.flatnonzero(cls == c)
        idx = idx[np.argsort(-scores[idx], kind="stable")]
        while idx.size:
            i = int(idx[0])
            keep.append(i)
            if idx.size == 1:
                break
            rest = idx[1:]
            xx1 = np.maximum(boxes[i, 0], boxes[rest, 0])
            yy1 = np.maximum(boxes[i, 1], boxes[rest, 1])
            xx2 = np.minimum(boxes[i, 2], boxes[rest, 2])
            yy2 = np.minimum(boxes[i, 3], boxes[rest, 3])
            inter = np.clip(xx2 - xx1, 0, None) * np.clip(yy2 - yy1, 0, None)
            a = (boxes[i, 2] - boxes[i, 0]) * (boxes[i, 3] - boxes[i, 1])
            b = (boxes[rest, 2] - boxes[rest, 0]) * (boxes[rest, 3] - boxes[rest, 1])
            idx = rest[inter / (a + b - inter + 1e-9) <= iou_thr]
    return keep


class BoardDetector:
    """board_v*.onnx 的包裝：第一次 detect 才載入模型（加鎖，多台裝置的執行緒可以同時呼叫）。
    model_path／info_path 沒給（None）就用 pick_model()（v2 優先，不在退回 v1）；只給一個時另一個照副檔名配對。
    類別、門檻、不可靠類別都從 info_path 的 json 讀。
    conf：各類門檻覆寫 {類別: 門檻}；沒給的類別用 json 的 conf_threshold.per_class（val F1 最佳點）。"""

    def __init__(self, model_path: Optional[str] = None, info_path: Optional[str] = None, threads: int = THREADS):
        if model_path is None and info_path is None:
            model_path, info_path = pick_model()
        elif model_path is None:
            model_path = os.path.splitext(info_path)[0] + ".onnx"
        elif info_path is None:
            info_path = os.path.splitext(model_path)[0] + ".json"
        self.model_path, self.info_path, self.threads = model_path, info_path, threads
        self.classes: Tuple[str, ...] = ()
        self.unreliable: frozenset = frozenset()
        self.on_device: Dict[str, frozenset] = {}
        self._lock = threading.Lock()
        self._sess: Any = None
        self._in_name = ""
        self._buf: Any = None
        self._why = ""              # 載入失敗的原因（失敗一次就不再試，免得每一幀都重讀檔）
        self.conf: Dict[str, float] = {}
        self.iou = 0.5
        self._info: Optional[Dict[str, Any]] = None

    def info(self) -> Dict[str, Any]:
        """這個偵測器的說明檔內容（只讀一次；讀不到是 {}）。不載入模型。"""
        if self._info is None:
            self._info = _read_info(self.info_path)
        return self._info

    def usable(self, cls: str, device: Optional[str] = None) -> bool:
        """這個模型的這一類能不能在這台用（usable_in；只看說明檔）。"""
        return usable_in(self.info(), cls, device)

    # ---------- 載入 ----------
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
                classes = tuple(str(c) for c in info.get("classes") or ())
                if not classes or len(set(classes)) != len(classes) or int(info.get("imgsz", IMGSZ)) != IMGSZ:
                    raise ValueError("board json 沒有類別表、類別重複或 imgsz 和程式不一樣")
                th = info.get("conf_threshold", {})
                per = th.get("per_class", {})
                self.conf = {c: float(per.get(c, th.get("default", 0.4))) for c in classes}
                self.iou = float(info.get("iou_nms", 0.5))
                unrel = frozenset(info.get("unreliable_classes") or ())
                on_dev = {str(d): frozenset(v) for d, v in (info.get("unreliable_on_device") or {}).items()}
                import numpy as np
                import onnxruntime as ort
                so = ort.SessionOptions()
                so.intra_op_num_threads = self.threads
                so.inter_op_num_threads = 1
                so.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
                so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
                so.log_severity_level = 3
                sess = ort.InferenceSession(self.model_path, sess_options=so, providers=["CPUExecutionProvider"])
                self._in_name = sess.get_inputs()[0].name
                nc = sess.get_outputs()[0].shape[1] if len(sess.get_outputs()[0].shape) == 3 else None
                if isinstance(nc, int) and nc != 4 + len(classes):
                    raise ValueError(f"模型輸出 {nc} 列，和 json 的 {len(classes)} 類對不上")
                self._buf = np.full((1, 3, IMGSZ, IMGSZ), PAD / 255.0, dtype=np.float32)
                self.classes, self.unreliable, self.on_device = classes, unrel, on_dev
                self._sess = sess
            except Exception as e:          # 沒裝 onnxruntime、檔案壞掉……：退回空結果
                self._why = f"{type(e).__name__}: {e}"
                return False
        return True

    # ---------- 偵測 ----------
    def detect(self, a: Any, conf: Optional[Dict[str, float]] = None, include_unreliable: bool = False,
               device: Optional[str] = None) -> BoardDetections:
        """a：view.load 的陣列（H×W×3，RGB，寬 750）。回傳 BoardDetections；任何失敗都回 ok=False 的空結果。
        device：哪一台（unreliable_on_device 用）；None＝從圖高認（device_of）。"""
        import time
        if not enabled():
            return BoardDetections(why="MS_USE_ONNX=0")
        if not self._load():
            return BoardDetections(why=self._why)
        t0 = time.perf_counter()
        name = os.path.basename(self.model_path)
        try:
            dev = device if device is not None else device_of(int(a.shape[0]))
            got, bad = self._run(a, conf or {}, include_unreliable, self.on_device.get(dev, frozenset()))
        except Exception as e:
            return BoardDetections(why=f"{type(e).__name__}: {e}", classes=self.classes, skip=self.unreliable, model=name)
        return BoardDetections(got, ok=True, unreliable=bad, ms=round((time.perf_counter() - t0) * 1000, 1),
                               classes=self.classes, skip=self.unreliable, model=name, device=dev)

    def _run(self, a: Any, conf: Dict[str, float], include_unreliable: bool, dev_bad: frozenset = frozenset()):
        import numpy as np
        from PIL import Image
        h, w = int(a.shape[0]), int(a.shape[1])
        if a.ndim != 3 or a.shape[2] != 3 or h < 8 or w < 8:
            raise ValueError(f"圖的形狀不對 {a.shape}")
        # letterbox：和 ultralytics LetterBox 一樣（長邊 640、等比、置中補 114）。訓練時圖是 view.load 存的 JPEG；
        # 這裡直接用同一個陣列（clip 到 0～255 轉 uint8，等於訓練存檔前那一步）。
        r = IMGSZ / max(w, h)
        nw, nh = round(w * r), round(h * r)
        px, py = (IMGSZ - nw) // 2, (IMGSZ - nh) // 2
        u8 = a if a.dtype == np.uint8 else np.clip(a, 0, 255).astype(np.uint8)
        im = np.asarray(Image.fromarray(u8, "RGB").resize((nw, nh), Image.BILINEAR), dtype=np.float32)
        with self._lock:             # 輸入緩衝共用：同時兩幀要排隊（onnxruntime 本身也是吃滿 4 顆核，並行沒有比較快）
            buf = self._buf
            # 補邊每次重設：上一張長寬比不同（iPad 1282 高、主手機 1630 高）時，它的像素會留在這一張的補邊裡，
            # 之後同一張圖的結果就和訓練（乾淨的灰 114 補邊）不一樣（2026-12-07：弱點信心 0.401→0.397）。
            # fill 中位數 0.04 ms（2000 次）；整個 detect 中位數 21.5 ms（100 次，roa_left.jpg），和改前約 21 ms 一樣。
            buf.fill(PAD / 255.0)
            buf[0, :, py:py + nh, px:px + nw] = im.transpose(2, 0, 1)
            buf[0, :, py:py + nh, px:px + nw] *= 1.0 / 255.0
            out = self._sess.run(None, {self._in_name: buf})[0][0]      # (4+nc, 8400)
        CL, UN = self.classes, self.unreliable
        sc = out[4:]
        best = sc.max(0)
        thr = {c: float(conf.get(c, self.conf[c])) for c in CL}
        cand = np.flatnonzero(best >= min(thr.values()))
        res: Dict[str, List[Dict[str, float]]] = {c: [] for c in CL if c not in UN}
        bad: Dict[str, List[Dict[str, float]]] = {}
        if not cand.size:
            return res, bad
        cls = sc[:, cand].argmax(0)
        score = best[cand]
        ok = score >= np.array([thr[c] for c in CL], dtype=np.float32)[cls]
        cand, cls, score = cand[ok], cls[ok], score[ok]
        if not cand.size:
            return res, bad
        cx, cy, bw, bh = out[0, cand], out[1, cand], out[2, cand], out[3, cand]
        xyxy = np.stack([cx - bw / 2, cy - bh / 2, cx + bw / 2, cy + bh / 2], 1)
        for i in _nms(xyxy, score, cls, self.iou):
            name = CL[int(cls[i])]
            off = name in UN or name in dev_bad              # 全域不可靠，或這台不可靠
            if off and not include_unreliable:
                continue
            x0 = max(0.0, (float(xyxy[i, 0]) - px) / r / w)
            x1 = min(1.0, (float(xyxy[i, 2]) - px) / r / w)
            y0 = max(0.0, (float(xyxy[i, 1]) - py) / r / h)
            y1 = min(1.0, (float(xyxy[i, 3]) - py) / r / h)
            if x1 <= x0 or y1 <= y0:
                continue
            d = {"x": round((x0 + x1) / 2, 4), "y": round((y0 + y1) / 2, 4), "x0": round(x0, 4), "y0": round(y0, 4),
                 "x1": round(x1, 4), "y1": round(y1, 4), "w": round(x1 - x0, 4), "h": round(y1 - y0, 4),
                 "conf": round(float(score[i]), 3)}
            (bad.setdefault(name, []) if off else res[name]).append(d)
        for v in list(res.values()) + list(bad.values()):
            v.sort(key=lambda d: -d["conf"])
        return res, bad


_default: Optional[BoardDetector] = None
_default_lock = threading.Lock()


def default() -> BoardDetector:
    """共用的偵測器（整個程式只載入一次模型）。"""
    global _default
    if _default is None:
        with _default_lock:
            if _default is None:
                _default = BoardDetector()
    return _default


def detect(a: Any, conf: Optional[Dict[str, float]] = None, include_unreliable: bool = False,
           device: Optional[str] = None) -> BoardDetections:
    """用共用的偵測器看一張 view.load 的陣列。MS_USE_ONNX=0 時回空結果。"""
    return default().detect(a, conf, include_unreliable, device)
