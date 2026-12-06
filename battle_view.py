"""
看懂戰鬥盤面（2026-11-30，自動選路線用；設計見 docs/ROUTE_PLAN.md）。只讀圖，不碰手機。

- 敵人：用小血條的外框找（黑框、上下兩條灰白線，中間是血量）。這個外框和屬性、關卡背景無關。
  舊的 ms_pilot.core.vision.detect_enemies 還要求血條左邊是火屬性圖示，換一關就全部找不到。
- BOSS 的血條在畫面最上面，身體附近沒有小血條：用每一關的位置樣板找（find_boss）；沒做樣板的關卡找不到 BOSS。
- 球：1st～4th 標籤。會不會標是每個帳號自己的遊戲設定，單人也一樣（2026-12-01 更正：原本寫「單人沒有標籤」是錯的）；
  沒有標的帳號用球自己的樣子找（ball_tracker.py）。先用樣板比對（see_balls），四種裝置都驗證過：
  2026-11-30 有標的 333 個全部對上（最低 0.88），沒標的最高 0.54；OCR 在 29 張戰鬥圖只讀到 47 個，樣板讀到 109 個。不用 1P～4P：那是玩家編號，
  三人房的房主、兩人房的每個人都有兩顆球，會配錯。

座標一律是遊戲座標（0～1）。圖先縮放到寬 750（兩台小帳的原始寬度）再找。
"""
import os
import sys
import threading
from typing import Any, Dict, List, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import bond_screens as S  # noqa: E402

W0 = 750                       # 找血條用的圖寬
FIELD_Y = (0.12, 0.735)        # 戰場在畫面上的 y 範圍
BAR_MIN, BAR_MAX = 28, 130     # 血條外框中段（直線部分）的寬度。一般約 46，大隻約 64
# 球號樣板、開場位置（ball_tracker.OPEN_X）和球心的左右差（750 寬的 px，加上去才是球心）。樣板是照 OCR 讀到的位置裁的，
# 每個球號歪得不一樣，「3rd」最多；球圖照同樣的位置裁，所以沒有球號的帳號也一樣歪。2026-12-01 用錄影量：
# - 第 1、2 顆撞左右牆，第 3 顆撞右牆＋撞左牆的最低點：三顆的左右牆都相距 680，中心當成 375。第 4 顆只量到停在右轉送牆的位置。
# 沒拿來量、可以核對的：
# - 從圓盤出來時停在圓盤中心：第 1、3、4 顆修正後左右差大多在 1 px 內。
# - 開場位置 62 場都一樣：修正後是 0.200、0.399、0.600、0.800（等距）。
# - 11/30 另一關 26 發（連同修正後的牆）：平均差 5.0 → 3.6 px。
# **找球和比對用原本的位置（門檻都是照它量的），只在 battle_eyes.Eyes.add 記下位置時補上**；
# 直接用 find_labels、Tracker.see 的地方拿到的是沒補的。OCR 讀到的位置偏差不一樣，不補。
LABEL_DX = {1: 0.75, 2: 2.35, 3: -5.5, 4: -3.0}
DX_SRC = ("球號", "球圖", "部分球圖")
LABEL_DY = 0.030               # 球心在標籤下方多少（2026-11-30 在 750x1334 的 16 張裁圖上量：38～40 px）


def load(png: str, rect: Tuple[float, float, float, float]) -> Any:
    """遊戲畫面 → 寬 750 的陣列（int16，RGB）。"""
    import numpy as np
    from PIL import Image
    im = Image.open(png).convert("RGB")
    W, H = im.size
    x0, y0, x1, y1 = rect
    im = im.crop((round(x0 * W), round(y0 * H), round(x1 * W), round(y1 * H)))
    if im.width != W0:
        im = im.resize((W0, round(im.height * W0 / im.width)), Image.LANCZOS)
    return np.asarray(im, dtype=np.int16)


def bar_frames(a: Any) -> List[Tuple[int, int, int]]:
    """小血條的外框：[(中心 x, 中心 y, 直線部分寬)]，單位是寬 750 的像素。"""
    import numpy as np
    h, w = a.shape[:2]
    hi, lo = a.max(axis=2), a.min(axis=2)
    black = hi < 60
    white = (lo > 175) & (hi - lo < 30)
    pale = (lo > 135) & (hi - lo < 30)      # 戰場最下面一排有陰影：血條下緣的白邊只有 150 左右（2026-12-05：458 張出手前截圖漏了 65 隻，多半在最下面一排）
    dark = hi < 150

    def near(m: Any, d0: int, d1: int) -> Any:
        """這一點往下 d0～d1 px 裡有沒有任何一點是 True。"""
        out = np.zeros_like(m)
        for d in range(d0, d1 + 1):
            out |= np.roll(m, -d, axis=0)
        return out

    hit = (near(black, -9, -7) & near(white, -7, -5) & near(dark, -4, -3) &
           near(dark, 2, 4) & near(pale, 4, 6) & near(black, 6, 9) & ~white)
    y0, y1 = int(FIELD_Y[0] * h), min(int(FIELD_Y[1] * h), h - 10)
    out: List[Tuple[int, int, int]] = []
    for y in range(max(y0, 10), y1):
        xs = np.flatnonzero(hit[y])
        if len(xs) < BAR_MIN:
            continue
        for seg in np.split(xs, np.flatnonzero(np.diff(xs) > 2) + 1):
            n = int(seg[-1] - seg[0] + 1)
            if BAR_MIN <= n <= BAR_MAX and len(seg) >= 0.9 * n:
                out.append((int(seg[0] + seg[-1]) // 2, y, n))
    best: List[Tuple[int, int, int]] = []
    for x, y, n in sorted(out, key=lambda b: -b[2]):
        if not any(abs(x - bx) < 40 and abs(y - by) < 10 for bx, by, _ in best):
            best.append((x, y, n))
    return best


def bar_fill(a: Any, x: int, y: int, n: int) -> float:
    """血量比例（0～1）：直線部分裡黃色或綠色的欄位佔多少。紅色是剛扣掉的血（真實：152.png 整排敵人同時變紅），不算。"""
    seg = a[y - 1:y + 2, max(0, x - n // 2):x + n // 2 + 1].mean(axis=0)
    if not len(seg):
        return 0.0
    return float(((seg[:, 1] > 110) & (seg[:, 1] - seg[:, 2] > 60)).mean())


# 身體中心在血條上方多少、碰撞半徑多少（寬 750 的像素）。2026-11-30 在 4 隻敵人的裁圖上目測 62～92 px，
# 取中間值，只是粗估；選路線時要把這個誤差算進去。
BODY_DY, BODY_R = 74, 55


def targets(png: str, rect: Tuple[float, float, float, float], stage: str) -> List[Dict[str, Any]]:
    """這張畫面的小怪＋BOSS（boss=True），給選路線用。"""
    a = load(png, rect)
    b = find_boss(a, stage)
    return enemies_in(a) + ([dict(b, boss=True)] if b else [])


def enemies(png: str, rect: Tuple[float, float, float, float]) -> List[Dict[str, float]]:
    return enemies_in(load(png, rect))


def enemies_in(a: Any) -> List[Dict[str, float]]:
    """[{x, y, r, hp, bar_x, bar_y}]：x、y 是身體中心的估計（遊戲座標）；r 是佔畫面寬的比例。"""
    h, w = a.shape[:2]
    out = []
    for x, y, n in bar_frames(a):
        k = max(1.0, n / 46)                                  # 血條比較長的體型比較大
        out.append({"x": round(x / w, 4), "y": round((y - BODY_DY * k) / h, 4), "r": round(BODY_R * k / w, 4),
                    "hp": round(bar_fill(a, x, y, n), 2), "bar_x": round(x / w, 4), "bar_y": round(y / h, 4)})
    return sorted(out, key=lambda e: (e["bar_y"], e["bar_x"]))


# ---------- BOSS：每一關固定的幾個位置，看那裡的圖像不像（tools/build_boss_templates.py） ----------
BOSS_DIR = os.path.join(HERE, "assets", "boss")
BOSS_MIN = 0.55              # 2026-11-30 獸族大小姐 4 個位置：74 張找到的最低 0.756，別關的畫面最高 0.33（全白特效蓋住時找不到）
BOSS_N = 48
_boss: Dict[str, Any] = {}


def boss_patch(a: Any, x: float, y: float, r: float) -> Any:
    import numpy as np
    from PIL import Image
    h, w = a.shape[:2]
    R, X, Y = int(r * w), int(x * w), int(y * h)
    p = a[max(0, Y - R):Y + R, max(0, X - R):X + R].astype("uint8")
    return np.asarray(Image.fromarray(p).resize((BOSS_N, BOSS_N), Image.BILINEAR), dtype=np.float32)


def ncc(p: Any, t: Any) -> float:
    import numpy as np
    p, t = p - p.mean((0, 1)), t - t.mean((0, 1))
    return float((p * t).sum() / np.sqrt((p * p).sum() * (t * t).sum() + 1e-6))


def find_boss(a: Any, stage: str) -> Any:
    """這一關的 BOSS 現在在哪：{name, x, y, r, score}；沒有樣板或都不像就回 None。
    量過碰撞範圍的多回 base（平常的位置）、hit（中心偏右、偏下、半寬、半高，單位 u）：BOSS 會上下晃，
    碰撞範圍跟著晃，但撞到時晃到哪裡沒辦法先知道，所以用平常的位置（2026-12-01 羅亞影片）。"""
    import numpy as np
    with _tpl_lock:
        if stage not in _boss:
            f = os.path.join(BOSS_DIR, stage + ".npz")
            got = {}
            if os.path.exists(f):
                with np.load(f) as z:
                    got = {k[2:]: (z[k], [float(v) for v in z["p_" + k[2:]]],
                                   [float(v) for v in z["h_" + k[2:]]] if "h_" + k[2:] in z.files else None)
                           for k in z.files if k.startswith("t_")}
            _boss[stage] = got
        tpl = _boss[stage]
    if not tpl:
        return None
    h, w = a.shape[:2]
    best = None
    for name, (t, (x, y, r), hit) in tpl.items():
        # BOSS 的位置每次會差一點（2026-11-30 B6 偏了十幾 px 就認不出）：先每 12 px 找，再每 4 px 細找
        cand, step = (0, 0), 12
        score = -1.0
        for rng in (range(-3, 4), range(-2, 3)):
            cx, cy = cand
            for i in rng:
                for j in rng:
                    dx, dy = cx + i * step, cy + j * step
                    s = ncc(boss_patch(a, x + dx / w, y + dy / h, r), t)
                    if s > score:
                        score, cand = s, (dx, dy)
            step = 4
        if score >= BOSS_MIN and (not best or score > best["score"]):
            best = {"name": name, "x": round(x + cand[0] / w, 4), "y": round(y + cand[1] / h, 4), "r": round(r, 4), "score": round(score, 3)}
            if hit:
                best.update(base=[round(x, 4), round(y, 4)], hit=list(hit))
    return best


def balls(items: List[Dict[str, Any]]) -> Dict[int, Tuple[float, float]]:
    """1st～4th 標籤 → {第幾顆: 球心}。"""
    return {n: (it["x"], min(it["y"] + LABEL_DY, 0.72)) for n, it in S.ball_labels(items).items()}


# ---------- 球號的樣板比對（OCR 在戰鬥畫面上四個球號平均只讀到兩個） ----------
TPL_FILE = os.path.join(HERE, "assets", "labels", "ordinal_w750.npz")
TPL_MIN = 0.68               # 最低相似度。2026-11-30：看得到的 0.84 以上、被遮住一半的 0.73～0.88、沒有球號的畫面最高 0.49
TPL_GAP = 0.06               # 同一個位置有兩種球號都像時，至少要贏這麼多
# 球號可能出現的 y（樣板高度的關係，從 0.065 找起大約能找到球心 0.094 以下的球）。2026-12-01 13:35 iPhone 7 從 0.13 找起，
# 第 2 顆停在左上角就讀不到、整場停下。放寬到 0.095 後，8,576 張真實截圖多找到 94 個，逐一看圖都是真的；
# 審查又看到 0.095 上面還漏 80 個真的球號（球心最高約 0.094），不是球號的最高約 0.53（門檻 0.68），所以改成 0.065。
# 原本找到的都沒有少，位置差不到 0.002
LABEL_Y = (0.065, 0.70)
_tpl: Dict[int, Any] = {}
_tpl_lock = threading.Lock()


# 1P～4P 玩家編號（沒有標第幾顆的帳號，例如 A01，球上顯示這個）。樣板用大廳左邊的編號和戰場上的編號做
# （tools/build_label_templates.py --player），字型、大小和戰場上一樣。
PLAYER_FILE = os.path.join(HERE, "assets", "labels", "player_w750.npz")
_ptpl: Dict[int, Any] = {}


def _load_tpl(path: str, into: Dict[int, Any]) -> Dict[int, Any]:
    with _tpl_lock:                  # 兩台同時第一次載入時，不能讓另一台拿到只有一半的樣板
        if len(into) != 4:
            import numpy as np
            with np.load(path) as z:
                got = {n: (z[f"t{n}"].astype(np.float32), z[f"m{n}"].astype(np.float32)) for n in (1, 2, 3, 4)}
            into.update(got)
    return into


def _templates() -> Dict[int, Any]:
    return _load_tpl(TPL_FILE, _tpl)


def _player_templates() -> Dict[int, Any]:
    return _load_tpl(PLAYER_FILE, _ptpl)


def see_balls(png: str, rect: Tuple[float, float, float, float], items: List[Dict[str, Any]],
              on_error: Any = None) -> Dict[int, Tuple[float, float]]:
    """這張畫面看得到的球：樣板比對為主，樣板沒找到的才用 OCR。讀圖失敗就只用 OCR，原因交給 on_error(文字)。"""
    out = balls(items)
    try:
        out.update({n: (float(v[0]), float(v[1])) for n, v in find_labels(load(png, rect)).items()})
    except Exception as e:
        if on_error:
            on_error(f"{type(e).__name__}: {e}")
    return out


def label_scores(g: Any, n: int, tpl: Any = None) -> Any:
    """整張圖每個位置和第 n 個樣板的相似度（只比字和外框的像素；-1～1，左上角對齊）。g＝min(R,G,B)。
    tpl：用哪一組樣板（預設 1st～4th）。"""
    import numpy as np
    t, m = (tpl or _templates())[n]
    H, W = g.shape[0] + t.shape[0], g.shape[1] + t.shape[1]
    k = m.sum()
    t0 = (t - (t * m).sum() / k) * m
    F = np.fft.rfft2(g, (H, W))
    F2 = np.fft.rfft2(g * g, (H, W))
    Mf = np.conj(np.fft.rfft2(m, (H, W)))
    h, w = g.shape[0] - t.shape[0] + 1, g.shape[1] - t.shape[1] + 1
    inv = lambda X: np.fft.irfft2(X, (H, W))[:h, :w]
    s1, s2 = inv(F * Mf), inv(F2 * Mf)
    num = inv(F * np.conj(np.fft.rfft2(t0, (H, W))))
    var = np.maximum(s2 - s1 * s1 / k, 1.0)
    return num / np.sqrt(var * (t0 * t0).sum()) * (var / k > 20 ** 2)      # 太平的地方（全白特效）不算


def label_peaks(a: Any, top: int = 3, tpl: Any = None) -> List[Tuple[float, int, float, float]]:
    """寬 750 的圖 → [(相似度, 第幾顆, 標籤中心 x, y（遊戲座標）)]，每個球號最多 top 個。tpl：用哪一組樣板（預設 1st～4th）。"""
    import numpy as np
    tpl = tpl or _templates()
    h, w = a.shape[:2]
    y0, y1 = int(LABEL_Y[0] * h) - 22, int(LABEL_Y[1] * h) + 22
    g = np.pad(a[y0:y1].min(axis=2).astype(np.float32), ((0, 0), (24, 24)), mode="edge")     # 貼著左右邊的球號可能被切掉一點
    out = []
    for n, (t, _) in tpl.items():
        sc = label_scores(g, n, tpl)
        for _i in range(top):
            y, x = np.unravel_index(int(sc.argmax()), sc.shape)
            v = float(sc[y, x])
            out.append((v, n, (x + t.shape[1] / 2 - 24) / w, (y + t.shape[0] / 2 + y0) / h))
            sc[max(0, y - 12):y + 13, max(0, x - 20):x + 21] = -1
    return sorted(out, reverse=True)


def ball_x(n: int, x: float, src: str = "球號") -> float:
    """球號／球圖比對到的 x → 球心的 x（遊戲座標）。"""
    return x + LABEL_DX.get(n, 0.0) / 750 if src in DX_SRC else x


PLAYER_MIN = 0.62           # 1P～4P 的最低相似度。2026-12-04：2,003 張真實截圖，看得到的 0.63～0.94；沒有編號的地方最高 0.60，
                            # 都是「3rd」被當成「3P」——所以同一個位置序數樣板比較像的一律不算（見 find_player_labels）


def find_player_labels(a: Any, ord_peaks: Any = None) -> Dict[int, Tuple[float, float, float]]:
    """樣板比對找 1P～4P：{第幾顆: (x, 球心 y, 相似度)}，格式和 find_labels 一樣。
    ord_peaks：同一張圖的 label_peaks(a)（序數），沒給就自己算。同一個位置序數樣板（1st～4th）差不多像或更像，就不算：
    「3rd」的「3」和「3P」很像（最高 0.60）。"""
    pk = label_peaks(a, 3, _player_templates())
    op = label_peaks(a) if ord_peaks is None else ord_peaks
    near = lambda x, y, x2, y2: abs(x - x2) < 0.03 and abs(y - y2) < 0.012
    out: Dict[int, Tuple[float, float, float]] = {}
    for v, n, x, y in pk:
        if v < PLAYER_MIN or n in out:
            continue
        if any(m != n and u > v - TPL_GAP and near(x, y, x2, y2) for u, m, x2, y2 in pk):
            continue
        if any(u > v - TPL_GAP and abs(x - x2) < 0.06 and abs(y - y2) < 0.02 for u, _m, x2, y2 in op):
            continue
        out[n] = (x, min(y + LABEL_DY, 0.72), v)
    return out


def find_labels(a: Any) -> Dict[int, Tuple[float, float, float]]:
    """樣板比對找 1st～4th：{第幾顆: (x, 球心 y, 相似度)}。x 是樣板中心，還沒補左右偏差（ball_x）。
    相似度不夠，或同一個位置分不出是哪一號，就不算。最上排被 BOSS 血條蓋住上半部的，另外用下半部樣板補（find_top_labels）。"""
    pk = label_peaks(a)
    out: Dict[int, Tuple[float, float, float]] = {}
    for v, n, x, y in pk:
        if v < TPL_MIN or n in out:
            continue
        if any(m != n and u > v - TPL_GAP and abs(x - x2) < 0.03 and abs(y - y2) < 0.012 for u, m, x2, y2 in pk):
            continue
        out[n] = (x, min(y + LABEL_DY, 0.72), v)
    if len(out) < 4:
        out.update(find_top_labels(a, out))
    return out


# 最上排的球：球號上半部被上方 BOSS／ENEMY 血條蓋住，整個樣板只有 0.6 左右（2026-12-05 21:55 iPhone 8「1st」0.636，
# 第 1、3 顆又是同一隻角色，40 秒找不到球停下）。只比樣板下半部，而且只在標籤中心 y 在 TOP_Y 之間、整個樣板沒找到的球號才用。
# 依據：iPhone 7／8 的 497 張出手前截圖，頂端整個樣板沒找到、下半部 ≥0.60 又不衝突的 19 個，逐張裁圖看都是真的球號、號碼也對；
# 其他位置的雜訊最高約 0.56。
TOP_Y = (0.095, 0.135)
TOP_MIN = 0.70
TOP_CUT = 0.5               # 樣板上面這個比例不比
TOP_SCORE_CAP = 0.84        # 回報的相似度上限：低於 ball_tracker.SURE（0.85），只拿來找球、不拿來記球的樣子（半個球號比較可能認錯號碼，記錯會影響之後好幾回合；2026-12-05 審查）
_half: Dict[int, Any] = {}


def _half_templates() -> Dict[int, Any]:
    full = _templates()                       # 自己會拿鎖；鎖不能重入，所以先在外面載好
    with _tpl_lock:
        if len(_half) != 4:
            got = {}
            for n, (t, m) in full.items():
                m2 = m.copy()
                m2[: int(m.shape[0] * TOP_CUT)] = 0
                got[n] = (t, m2)
            _half.update(got)
    return _half


def find_top_labels(a: Any, have: Any = ()) -> Dict[int, Tuple[float, float, float]]:
    """最上排、上半部被蓋住的球號（格式同 find_labels）。have：已經找到的球號，不再找。"""
    import numpy as np
    h, w = a.shape[:2]
    tpl = _half_templates()
    th = max(t.shape[0] for t, _ in tpl.values())
    y0, y1 = max(0, int(TOP_Y[0] * h) - th // 2 - 14), int(TOP_Y[1] * h) + th // 2 + 14     # 只算最上排那一條（比較快）
    g = np.pad(a[y0:y1].min(axis=2).astype(np.float32), ((0, 0), (24, 24)), mode="edge")
    pk = []
    for n, (t, _) in tpl.items():
        sc = label_scores(g, n, tpl)
        for _i in range(3):
            y, x = np.unravel_index(int(sc.argmax()), sc.shape)
            pk.append((float(sc[y, x]), n, (x + t.shape[1] / 2 - 24) / w, (y + t.shape[0] / 2 + y0) / h))
            sc[max(0, y - 12):y + 13, max(0, x - 20):x + 21] = -1
    pk.sort(reverse=True)
    out: Dict[int, Tuple[float, float, float]] = {}
    for v, n, x, y in pk:
        if v < TOP_MIN or n in have or n in out or not TOP_Y[0] <= y <= TOP_Y[1]:
            continue
        if any(m != n and u > v - TPL_GAP and abs(x - x2) < 0.03 and abs(y - y2) < 0.012 for u, m, x2, y2 in pk):
            continue
        taken = list(out.values()) + (list(have.values()) if isinstance(have, dict) else [])
        if any(abs(x - q[0]) < 0.06 and abs(y + LABEL_DY - q[1]) < 0.03 for q in taken):
            continue          # 和已經找到的球號同一個位置：不會是另一顆
        out[n] = (x, min(y + LABEL_DY, 0.72), min(v, TOP_SCORE_CAP))
    return out
