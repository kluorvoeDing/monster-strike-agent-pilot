"""
看懂地形：方塊、傳送洞、弱點板（2026-12-01，羅亞）。只讀圖，不碰手機。

樣板在 assets/terrain/w750.npz（tools/build_terrain_templates.py）。位置是寬 750 的像素。
只有羅亞的資料；被球、敵人、特效蓋住的會漏掉，所以「沒找到」不代表沒有。
固定地形記在 assets/terrain/<關卡>.json：認得是哪一種盤面，就補上被擋住的方塊和洞（complete）。
"""
import json
import math
import os
import sys
import threading
from typing import Any, Dict, List, Tuple

from ms import ROOT as HERE
sys.path.insert(0, HERE)

FILE = os.path.join(HERE, "assets", "terrain", "w750.npz")
TOP, BOTTOM = 0.10, 0.735        # 找的範圍（佔畫面高）
BLOCK_MIN, HOLE_MIN, PANEL_MIN = 0.87, 0.85, 0.75      # 真的 0.9／0.9／0.8 以上；假的多半 0.71 以下、0.53、0.61（見 ROUTE_PLAN）
BLOCK_H = 46.0                   # 方塊半寬、半高
HOLE_R = 40.0                    # 球心離洞中心這麼近就算碰到（還沒量準）
PANEL_H = 46.0                   # 弱點板半寬、半高
LIT = 35.0                       # 板子中間的飽和度：亮 65～82、灰約 3、過渡最高 16
SAME = 8.0                       # 固定地形：同一個洞最多差這麼多
NEED = 3                         # 至少要有這麼多個洞對上，才算認得這個盤面
_tpl: Dict[str, Any] = {}
_boards: Dict[str, Any] = {}
_lock = threading.Lock()


def _load() -> Dict[str, Any]:
    import numpy as np
    with _lock:
        if not _tpl:
            with np.load(FILE) as z:
                _tpl.update({k: z[k].astype("float32") for k in z.files})
    return _tpl


def _match(f: Any, t: Any, m: Any) -> Any:
    """f：(高, 寬, 色)；t：樣板；m：要比的地方。回每個位置的相似度（左上角對齊）。"""
    import numpy as np
    th, tw, c = t.shape
    sz = (f.shape[0] + th, f.shape[1] + tw)
    w = m[..., None]
    n = float(m.sum()) * c
    t0 = (t - (t * w).sum() / n) * w
    inv = lambda X: np.fft.irfft2(X, sz)[:f.shape[0] - th + 1, :f.shape[1] - tw + 1]
    mf = np.conj(np.fft.rfft2(m, sz))
    num = s1 = s2 = 0
    for k in range(c):
        F = np.fft.rfft2(f[..., k], sz)
        num = num + F * np.conj(np.fft.rfft2(t0[..., k], sz))
        s1 = s1 + F * mf
        s2 = s2 + np.fft.rfft2(f[..., k] ** 2, sz) * mf
    var = np.maximum(inv(s2) - inv(s1) ** 2 / n, 1.0)
    return inv(num) / np.sqrt(var * float((t0 ** 2).sum())) * (var / n > 100)


def _peaks(s: Any, low: float, apart: int, top: int = 12) -> List[Tuple[float, int, int]]:
    import numpy as np
    s, out = s.copy(), []
    for _ in range(top):
        y, x = np.unravel_index(int(s.argmax()), s.shape)
        v = float(s[y, x])
        if v < low:
            break
        out.append((v, int(x), int(y)))
        s[max(0, y - apart):y + apart + 1, max(0, x - apart):x + apart + 1] = -1
    return out


def find(a: Any, low: float = 0.0) -> Dict[str, List[Dict[str, float]]]:
    """a：battle_view.load 的圖（寬 750）。回 {"blocks": [{x, y, v}], "holes": [...], "panels": [{x, y, v, lit}]}（像素）。
    low＞0 時連不夠像的候選也回（只給檢查用）。"""
    import numpy as np
    T = _load()
    h = a.shape[0]
    ya, yb = int(TOP * h) // 2 * 2, int(BOTTOM * h) // 2 * 2
    f = a[ya:yb, :a.shape[1] // 2 * 2].astype("float32")
    half = f.reshape(f.shape[0] // 2, 2, f.shape[1] // 2, 2, 3).mean((1, 3))
    out: Dict[str, List[Dict[str, float]]] = {}
    for name, key, mask, mn in (("blocks", "block", None, BLOCK_MIN), ("holes", "hole", "disc", HOLE_MIN)):
        t = T[key]
        m = T[mask] if mask else np.ones(t.shape[:2], "float32")
        out[name] = [{"x": x * 2.0 + t.shape[1], "y": y * 2.0 + t.shape[0] + ya, "v": round(v, 3)}
                     for v, x, y in _peaks(_match(half, t, m), low or mn, 18)]
    t = T["panel"][..., None]
    out["panels"] = []
    for v, x, y in _peaks(_match(f.mean(2, keepdims=True), t, T["panel_mask"]), low or PANEL_MIN, 40):
        cx, cy = x + t.shape[1] // 2, y + t.shape[0] // 2 + ya
        c = a[cy - 22:cy + 22, cx - 24:cx + 24].astype("float32")
        out["panels"].append({"x": float(cx), "y": float(cy), "v": round(v, 3), "lit": bool((c.max(2) - c.min(2)).mean() > LIT)})
    return out


def complete(land: Dict[str, List[Dict[str, float]]], stage: str) -> Dict[str, Any]:
    """認得是這一關的哪一種盤面，就補上被擋住的方塊和洞（v＝0），並多回 board（盤面名稱）、
    walls（轉送牆）、discs（轉送牆的出口）；不認得就原樣回去。
    至少 NEED 個洞對上、看到的洞全部對上，而且只有一種盤面符合才算。弱點板亮不亮會變，不補。"""
    with _lock:
        if stage not in _boards:
            f = os.path.join(HERE, "assets", "terrain", os.path.basename(stage or "") + ".json")
            got: List[Any] = []
            if os.path.exists(f):
                with open(f, encoding="utf-8") as fp:
                    got = json.load(fp)["boards"]
            _boards[stage] = got
        boards = _boards[stage]
    seen = [(h["x"], h["y"]) for h in land.get("holes", ())]
    ok = [b for b in boards if len(seen) >= NEED and all(any(math.dist(s, h) <= SAME for h in b["holes"]) for s in seen)]
    if len(ok) != 1:
        return land
    out: Dict[str, Any] = dict(land, board=ok[0]["name"], walls=[list(w) for w in ok[0].get("walls", ())],
                               discs=[{"x": float(x), "y": float(y)} for x, y in ok[0].get("discs", ())])
    for key in ("holes", "blocks"):
        have = list(land.get(key, ()))
        out[key] = have + [{"x": float(x), "y": float(y), "v": 0.0} for x, y in ok[0][key]
                           if not any(math.dist((x, y), (o["x"], o["y"])) <= 2 * SAME for o in have)]
    return out


# ---------- 通用地形：ONNX 盤面偵測補進來（2026-12-07） ----------
# 門檻（ONNX 信心）。board_v1.json 的預設門檻 warp 0.704、gravity 0.589、move_panel 0.945 比這裡嚴，所以呼叫 detect_board 時要往下傳。
ONNX_WARP_MIN = 0.50
ONNX_BLOCK_MIN = 0.50
ONNX_GRAVITY_MIN = 0.55
ONNX_WEAKPOINT_MIN = 0.45
ONNX_MOVE_PANEL_MIN = 0.70          # val 只有 3 個框，保守啟用
ONNX_DEDUP = 46.0                   # 和已有的洞／方塊（或弱點板）中心距離這麼近就算同一個；相鄰方塊約差 94
NEW_KEYS = ("gravities", "weakpoints", "move_panels")
# 呼叫 detect_board 用的門檻。自己傳 det 給 find_universal 時要用 view.detect_board(a, ONNX_CONF) 產生，
# 不然實際生效的是模型較嚴的預設門檻（事後篩選只能更嚴、不能放寬）。
ONNX_CONF = {"warp": ONNX_WARP_MIN, "block": ONNX_BLOCK_MIN, "gravity": ONNX_GRAVITY_MIN,
             "weakpoint": ONNX_WEAKPOINT_MIN, "move_panel": ONNX_MOVE_PANEL_MIN}
# 認得固定盤面（complete 回 board）時，洞和方塊只用固定盤面、不加 ONNX 的：固定盤面已經把被擋住的都補齊了。
# 依據：tools/fixtures/terrain/panel_grey.jpg（盤面「三隻龍」沒有方塊）ONNX 把灰色弱點板認成 block（0.656、0.587），
# 加進去就會多出會反彈的假方塊；roa_house 的 ONNX 洞、方塊和固定盤面差約 10 px。


def _onnx_on() -> bool:
    return os.environ.get("MS_USE_ONNX", "1").strip() != "0"


def find_universal(a: Any, stage: str = "", det: Any = None) -> Dict[str, Any]:
    """complete(find(a), stage) ＋ ONNX 偵測到的通用地形。座標和 find 一樣是寬 750 的像素（＝planner 的 u）。
    - holes／blocks：沒認出固定盤面時，補上 ONNX 的 warp（>=ONNX_WARP_MIN）／block（>=ONNX_BLOCK_MIN）；離已有的洞／方塊
      或任何弱點板（亮或灰）ONNX_DEDUP 以內的不加。新加的每筆 {x, y, v＝信心, src="onnx"}。認出固定盤面時不加（見上）。
    - gravities：[{x, y, r, v}]，r＝框半寬、半高平均（u）；weakpoints：[{x, y, v}]；move_panels：[{x, y, hw, hh, v}]（hw、hh 半寬半高，u）。
    det：同一張圖的 view.detect_board(a, conf) 結果（沒給就自己用 ONNX_CONF 呼叫）。conf 每一類都要 <= ONNX_CONF
    （例如 smart.DET_CONF＝ONNX_CONF 加上 targets 要的 boss 門檻）：這裡每一類都會用自己的門檻事後篩選，結果和單獨呼叫一樣。
    MS_USE_ONNX=0、ONNX 不能用或任何失敗：回傳統結果加上空的新鍵，不丟例外。"""
    land: Dict[str, Any] = complete(find(a), stage)
    out: Dict[str, Any] = dict(land, **{k: [] for k in NEW_KEYS})
    if not _onnx_on():
        return out
    try:
        if det is None:
            from ms.battle import view as V
            det = V.detect_board(a, dict(ONNX_CONF))
        if not getattr(det, "ok", False):
            return out
        h, w = float(a.shape[0]), float(a.shape[1])
        got = lambda cls, mn: [b for b in (det.by_class.get(cls) or []) if float(b["conf"]) >= mn]
        xy = lambda b: (float(b["x"]) * w, float(b["y"]) * h)
        add: Dict[str, List[Dict[str, Any]]] = {}
        if "board" not in land:
            panels = [(p["x"], p["y"]) for p in land.get("panels", ())]
            for key, cls, mn in (("holes", "warp", ONNX_WARP_MIN), ("blocks", "block", ONNX_BLOCK_MIN)):
                have = [(o["x"], o["y"]) for o in land.get(key, ())] + panels
                new: List[Dict[str, Any]] = []
                for b in got(cls, mn):
                    p = xy(b)
                    if any(math.dist(p, q) <= ONNX_DEDUP for q in have):
                        continue
                    have.append(p)
                    new.append({"x": round(p[0], 1), "y": round(p[1], 1), "v": round(float(b["conf"]), 3), "src": "onnx"})
                add[key] = list(land.get(key, ())) + new
        grav = [{"x": round(xy(b)[0], 1), "y": round(xy(b)[1], 1),
                 "r": round((float(b["w"]) * w + float(b["h"]) * h) / 4, 1), "v": round(float(b["conf"]), 3)}
                for b in got("gravity", ONNX_GRAVITY_MIN)]
        wps = [{"x": round(xy(b)[0], 1), "y": round(xy(b)[1], 1), "v": round(float(b["conf"]), 3)}
               for b in got("weakpoint", ONNX_WEAKPOINT_MIN)]
        mps = [{"x": round(xy(b)[0], 1), "y": round(xy(b)[1], 1), "hw": round(float(b["w"]) * w / 2, 1),
                "hh": round(float(b["h"]) * h / 2, 1), "v": round(float(b["conf"]), 3)}
               for b in got("move_panel", ONNX_MOVE_PANEL_MIN)]
    except Exception:
        return out
    out.update(add, gravities=grav, weakpoints=wps, move_panels=mps)
    return out
