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

HERE = os.path.dirname(os.path.abspath(__file__))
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
