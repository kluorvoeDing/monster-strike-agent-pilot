"""
瞄準箭頭 → 球心（2026-12-22）。只讀圖、純計算，不碰手機。

輪到自己時按住空白處往反方向拖，遊戲會畫出一支以「輪到的那顆球」為中心的半透明箭頭。方向是我們自己給的，所以只要在畫面上找到這支箭，
就知道球在哪——兩顆球疊在一起、球號被血條蓋住都有效（2026-12-22 21:16 iPhone XS 第 2 顆疊在第 3 顆上，整回合 35 秒沒出手）。

外形（13 段實機錄影：iPhone 8 書庫 2026-12-22 103615、iPhone XS 訓練 2026-12-16 134538，拉弓前就開始錄；單位是「點」＝畫面寬 375）：
- 箭尖離球心＝手指拖的距離 L（iPhone 8 120、XS 146），箭尾也是 L，球心在正中間；寬度不隨 L 變：頸部半寬 19、倒鉤半寬 32（在球前 0.375 L）。
- 半透明（約 50～70%），顏色從藍綠到紅、也有整支黃橘的，所以不看顏色，只看「和按下前比，這個形狀裡蓋了一層同色的東西」。
- 箭尖會頂到畫面邊緣時整支往回推（iPhone 8 001：球離左牆 75 點、往左拉，箭尖停在 x=0，球不在箭的正中間）→ 箭尖太靠邊就不算，換反方向再探。

用法：find(base, holds, back, p1, p2, field)，四種圖都來自同一次 ~/bin/aimprobe（msctl/src/aimprobe.c）。
"""
import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

W_PT = 375.0
HEAD, NECK, BARB = 32.0, 19.0, 0.375     # 倒鉤半寬、頸部半寬（點）、倒鉤在球前幾個 L
TAU, CLIP = 16.0, 90.0                   # 每個像素「沒有變化」扣 TAU²；單一像素最多貢獻 CLIP²（隊友圖示、光圈這類大變化不能獨大）
BAND = (3.0, 13.0)                       # 箭形外側這一條（點）應該沒什麼變化：全畫面特效、大招會讓裡外一起變，要扣掉
ALPHAS = (0.5, 0.7)                      # 箭頭的不透明度（兩種外觀）
COV_MIN = 0.5                            # 箭的面積至少這麼多在戰場裡
# 門檻（量測：tools/eval_aim_arrow.py，13 段錄影）：箭頭完全伸出時分數最低 1981；盤面靜止、沒有箭頭最高 529。分數跟底色有關：
# 刷羈絆那關（土黃底）把錄影量到的箭頭顏色貼上去算，56 個位置最低 1624、球心都在 7 u 內，所以門檻取中間偏低。
# 大招、球在飛時沒有箭頭也可能到 7500，但那時「其他地方的變化」、「回起點後消失」過不了；而且盤面要先靜止才會探測
SCORE_MIN = 1000.0
BG_MAX = 900.0                           # 箭形以外整個戰場的平均變化。底圖是 1 秒前的 before.jpg 時正例最高 847；盤面靜止時 ≤259
BACK_MAX = 800.0                         # 手指回到起點後，同一個位置的分數要降到這以下＝箭頭消失了
AGREE_U = 16.0                           # 幾張的球心最多差這麼多（u；第二張用較粗的格子，本身就差到 10 u）
STAYED = "手指回到起點後箭頭還在"
OUT_PT = 3.5                             # 球心最多超出 field 這麼多點（搜尋多留 5 點）：最高分落在搜尋邊界＝真正的東西在外面，不是球
EDGE_PT = 12.0                           # 箭尖離畫面左右邊緣這麼近＝可能被往回推，不用
FAR_PT = 25.0                            # 第二名要離第一名這麼遠才算另一個候選
PAD_TOP, PAD_BOT = 14, 22                # 比對範圍：field 上下各多這麼多點（球心到得了的範圍外還有球身；聚能條、HP 面板不能算進來）


def halfwidth(s: float, L: float) -> float:
    """離球心 s（往箭尖為正）處的半寬（點）。"""
    if not -L <= s <= L:
        return 0.0
    return NECK * (s + L) / ((1 + BARB) * L) if s < BARB * L else HEAD * (L - s) / ((1 - BARB) * L)


def _rotate(st: Any, deg: float) -> Tuple[Any, Any, Tuple[float, ...]]:
    """整張轉成「發射方向＝往右」。回（轉好的, 有沒有落在原圖裡, 換回去用的 (s0, v0, ux, uy, vx, vy)）。"""
    import numpy as np
    h, w = st.shape[:2]
    t = math.radians(deg)
    ux, uy = math.cos(t), -math.sin(t)
    vx, vy = -uy, ux
    cs = [(x * ux + y * uy, x * vx + y * vy) for x in (0, w) for y in (0, h)]
    s0, v0 = min(c[0] for c in cs), min(c[1] for c in cs)
    S = np.arange(s0, max(c[0] for c in cs), 1.0)[None]
    T = np.arange(v0, max(c[1] for c in cs), 1.0)[:, None]
    xi, yi = np.floor(S * ux + T * vx).astype(int), np.floor(S * uy + T * vy).astype(int)
    ok = (xi >= 0) & (xi < w) & (yi >= 0) & (yi < h)
    return st[np.clip(yi, 0, h - 1), np.clip(xi, 0, w - 1)], ok, (s0, v0, ux, uy, vx, vy)


def _score(rot: Any, ok: Any, L: float, k: int, alpha: float) -> Tuple[Any, Any, Any]:
    """每個位置當球心的（分數, 扣掉外側的分數, 蓋到戰場的面積比例）。
    分數＝（沒有箭頭時解釋不了的變化 − 有一層半透明顏色之後還解釋不了的 − TAU²）÷ 面積，拿來定位；
    再扣掉箭形外側那一條的平均變化＝「只有這個形狀裡面在變」，拿來決定要不要相信。"""
    import numpy as np
    I, B, m = rot[..., :3], rot[..., 3:6], ((rot[..., 6] > 0.8) & ok).astype(np.float32)
    E = I - (1 - alpha) * B
    g0 = np.minimum(((I - B) ** 2).mean(-1), CLIP * CLIP) * m
    cum = lambda z: np.concatenate([np.zeros((1,) + z.shape[1:]), np.cumsum(z, 0, dtype=np.float64)], 0)
    cg, cm, ce, ce2 = cum(g0), cum(m), cum(E * m[..., None]), cum((E ** 2).mean(-1) * m)
    n, w = m.shape
    tot, area, full = np.zeros((n, w)), np.zeros((n, w)), 0.0
    out, oarea, tot_g = np.zeros((n, w)), np.zeros((n, w)), np.zeros((n, w))
    g1, g2 = int(round(BAND[0] / k)), int(round(BAND[1] / k))
    rows, cols = np.arange(n), np.arange(w)
    for s in range(-int(L / k), int(L / k) + 1):
        hw = halfwidth(s * k, L) / k
        if hw < 0.6:
            continue
        q = int(round(hw))
        a, b, c = np.clip(rows - q, 0, n), np.clip(rows + q + 1, 0, n), cols + s
        good, cc = (c >= 0) & (c < w), np.clip(c, 0, w - 1)
        A = (cm[b] - cm[a])[:, cc]
        e1, e2 = (ce[b] - ce[a])[:, cc], (ce2[b] - ce2[a])[:, cc]
        res = np.maximum(e2 - (e1 ** 2).mean(-1) / np.maximum(A, 1), 0)     # 同一段（同色）裡的散亂程度
        G = (cg[b] - cg[a])[:, cc]
        tot += (G - res - TAU * TAU * A) * good
        tot_g += G * good
        area += A * good
        full += 2 * q + 1
        for lo, hi in ((rows - q - g2, rows - q - g1), (rows + q + g1 + 1, rows + q + g2 + 1)):      # 箭形外側上下各一條
            lo, hi = np.clip(lo, 0, n), np.clip(hi, 0, n)
            out += (cg[hi] - cg[lo])[:, cc] * good
            oarea += (cm[hi] - cm[lo])[:, cc] * good
    # 箭形與外側那一條以外，整個戰場的平均變化（盤面靜止時很小；大招、球在飛時很大）
    allg, alla = float(cg[-1].sum()), float(cm[-1].sum())
    bg = (allg - tot_g - out) / np.maximum(alla - area - oarea, 1)
    tot = tot / np.maximum(area, 1)
    return tot, bg, area / full


def locate(base: Any, img: Any, deg: float, L: float, field: Sequence[float], k: int = 2, at: Any = None) -> Dict[str, float]:
    """一張：base、img 是同樣大小的 RGB 陣列（寬任意，內部換成寬 375）；deg 畫面角度（0＝右、90＝上）；L 手指拖的距離（點）；
    field 球心到得了的範圍（遊戲座標 0～1，x0, x1, y0, y1）。回最像的球心 {x, y（點）, score, bg（箭形以外的平均變化）, second, cov}，不判斷要不要用。
    at＝(x, y)（點）：只看這個位置附近 4 點（箭頭消失了沒）。"""
    import numpy as np
    h, w = img.shape[:2]
    f = w / (W_PT / k)                                      # 縮成寬 375/k
    if abs(f - round(f)) > 1e-6 or base.shape != img.shape:
        raise ValueError(f"畫面大小不對：{base.shape}、{img.shape}")
    f = int(round(f))
    H = h * W_PT / w
    st = np.concatenate([img[..., :3], base[..., :3]], -1).astype(np.float32)
    hh, ww = h // f, w // f
    st = st[:hh * f, :ww * f].reshape(hh, f, ww, f, 6).mean((1, 3))
    r0 = max(0, int((field[2] * H - PAD_TOP) / k) - 1)       # 戰場以外的列不用算
    st = st[r0:int((field[3] * H + PAD_BOT) / k) + 2]
    hh = st.shape[0]
    y = (np.arange(hh) + r0 + 0.5) * k
    val = ((y >= field[2] * H - PAD_TOP) & (y <= field[3] * H + PAD_BOT)).astype(np.float32)
    st = np.concatenate([st, np.broadcast_to(val[:, None, None], (hh, ww, 1))], -1)
    rot, ok, (s0, v0, ux, uy, vx, vy) = _rotate(st, deg)
    n, m = ok.shape
    S, T = s0 + np.arange(m)[None], v0 + np.arange(n)[:, None]
    X, Y = (S * ux + T * vx) * k, (S * uy + T * vy + r0) * k
    inside = (X >= field[0] * W_PT - 5) & (X <= field[1] * W_PT + 5) & (Y >= field[2] * H - 5) & (Y <= field[3] * H + 5)
    if at is not None:
        inside = np.hypot(X - at[0], Y - at[1]) <= max(4.0, 1.5 * k)
    best: Optional[Dict[str, float]] = None
    for al in ALPHAS:
        sc, sc2, cov = _score(rot, ok, L, k, al)
        z = np.where(inside & (cov >= COV_MIN), sc, -1e9)
        i = np.unravel_index(int(z.argmax()), z.shape)
        v = float(z[i])
        if best is None or v > best["score"]:
            best = {"x": float(X[i]), "y": float(Y[i]), "score": v, "bg": float(sc2[i]), "cov": float(cov[i]),
                    "second": float(z[np.hypot(X - X[i], Y - Y[i]) > FAR_PT].max())}
    return best or {"x": 0.0, "y": 0.0, "score": -1e9, "bg": 1e9, "cov": 0.0, "second": -1e9}


def pull_vec(p1: Sequence[float], p2: Sequence[float], w: int, h: int) -> Tuple[float, float]:
    """手指 p1→p2（遊戲座標 0～1）→（箭頭方向 deg，拖的距離 L 點）。箭頭往手指的反方向。"""
    dx, dy = (p1[0] - p2[0]) * W_PT, (p1[1] - p2[1]) * h * W_PT / w
    return math.degrees(math.atan2(-dy, dx)) % 360, math.hypot(dx, dy)


def find(base: Any, holds: List[Any], back: Any, p1: Sequence[float], p2: Sequence[float], field: Sequence[float]
         ) -> Tuple[Optional[Dict[str, Any]], str]:
    """找箭頭定球心。base 按下前、holds 按住（手指停在 p2）的幾張、back 手指回到 p1、放手前的那張；都是 RGB 陣列、同樣大小。
    回（{x, y 遊戲座標 0～1, score}, 說明）；沒有把握回 (None, 原因)。原因是 STAYED＝回到起點後箭頭還在（放手可能會射出去）。
    全部成立才用：每一張分數 >= SCORE_MIN、盤面其他地方沒有大變化（BG_MAX）、幾張的球心一致、回到起點後箭頭消失（BACK_MAX）、箭尖沒頂到畫面邊緣。"""
    if not holds:
        return None, "沒有按住時的畫面"
    h, w = base.shape[:2]
    H = h * W_PT / w
    deg, L = pull_vec(p1, p2, w, h)
    g = locate(base, holds[0], deg, L, field)
    got = [g] + [locate(base, f, deg, L, field, 3) for f in holds[1:]]
    low, bg = min(x["score"] for x in got), max(x["bg"] for x in got)
    if low < SCORE_MIN:
        return None, f"沒看到箭頭（分數 {low:.0f} < {SCORE_MIN:.0f}）"
    left = locate(base, back, deg, L, field, 3, at=(g["x"], g["y"]))["score"]
    if left > BACK_MAX:
        return None, STAYED
    if bg > BG_MAX:
        return None, f"盤面還在動（{bg:.0f} > {BG_MAX:.0f}）"
    if any(math.hypot(x["x"] - g["x"], x["y"] - g["y"]) * 2 > AGREE_U for x in got):
        return None, "幾張看到的箭頭位置不一致"
    if not (field[0] * W_PT - OUT_PT <= g["x"] <= field[1] * W_PT + OUT_PT and field[2] * H - OUT_PT <= g["y"] <= field[3] * H + OUT_PT):
        return None, "落在球到不了的地方（搜尋範圍的邊上）"
    tip = g["x"] + L * math.cos(math.radians(deg))
    if not EDGE_PT <= tip <= W_PT - EDGE_PT:
        return None, f"箭尖頂到畫面邊緣（x {tip:.0f}），球心不準"
    return {"x": g["x"] / W_PT, "y": g["y"] / H, "score": low}, f"箭頭分數 {low:.0f}（回起點後 {left:.0f}、其他地方 {bg:.0f}）"
