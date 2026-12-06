import re
from typing import Any, Dict, List, Optional, Tuple
from .client import iPhoneClient


def has_text_any(items: List[Dict[str, Any]], keywords: List[str]) -> bool:
    for it in items:
        for k in keywords:
            if k in it["text"]:
                return True
    return False


def check_chest_2100_active(client: iPhoneClient) -> bool:
    """
    Pixel-level inspection of the leftmost '寶箱+2' (2100 medals) assist item card.
    Returns True if the orange/gold selection border glow is active, preventing accidental unchecking.
    """
    try:
        im = client.get_screenshot_image()
        if im is None:
            return False
        w, h = im.size
        pix = im.load()
        # Scale reference coordinates (x=35..42, y=800 in 552x1200 logical frame)
        y_probe = int(h * (800 / 1200.0))
        x_start = int(w * (35 / 552.0))
        x_end = int(w * (42 / 552.0))
        for x in range(x_start, x_end + 1):
            r, g, b = pix[x, y_probe][:3]
            if r > 140 and r > 1.8 * b:
                return True
    except Exception as e:
        print(f"  [Vision] Warning checking chest active glow: {e}")
    return False


# Deck cards at the bottom of the battle screen (normalized x ranges).
DECK_CARDS_X = [(0.02, 0.21), (0.21, 0.40), (0.40, 0.585), (0.585, 0.775)]
# Lower half of the orange band under the HP bar (y 0.720-0.728): a raised card covers it,
# inactive cards leave it orange. Calibrated on 552x1200 captures of two teams (2026-10-26).
DECK_STRIP_Y = (0.725, 0.7265, 0.728)


def deck_orange_fractions(im: Any) -> List[float]:
    """Share of orange background visible in the thin strip just above each deck card."""
    im = im.convert("RGB")
    w, h = im.size
    px = im.load()
    out = []
    for a, b in DECK_CARDS_X:
        xs = range(int((a + 0.04) * w), int((b - 0.04) * w))
        n = t = 0
        for yy in DECK_STRIP_Y:
            y = int(yy * h)
            for x in xs:
                r, g, bl = px[x, y][:3]
                t += 1
                # Strict orange: the raised card's gold frame (b > 110) and the SS-ready
                # burst both fail this test, so they are handled by the shape rule below.
                n += 1 if (r > 185 and 150 < g < 222 and bl < 110) else 0
        out.append(n / max(1, t))
    return out


def active_deck_slot(im: Any) -> Optional[int]:
    """
    Whose turn it is, read from the deck: the active card is drawn larger and covers
    the orange strip above it. Returns 1-4, or None when no card is raised
    (enemy attack, battle transition, stage clear, ball still flying on enemy turn).
    Calibrated 2026-10-26 on two teams (see DECK_STRIP_Y).
    """
    if im is None:
        return None
    fr = deck_orange_fractions(im)
    order = sorted(range(4), key=lambda i: fr[i])
    lo, second = fr[order[0]], fr[order[1]]
    # One card clearly covered, the rest clearly not. Active reads 0.00-0.08,
    # inactive 0.56-1.00; the SS-ready burst reads about 0.25 next to 0.49 and is rejected.
    if lo < 0.35 and second - lo >= 0.35:
        return order[0] + 1
    return None


def parse_current_luck(items: List[Dict[str, Any]]) -> Optional[int]:
    """
    Zero-detour Luck tracker: extracts character Luck directly from settlement popups
    ('達成運極', '自動合成') or quest banners ('最高 89', '最高 極') without entering Monster Box.
    """
    for it in items:
        txt = it["text"].strip()
        if any(k in txt for k in ["達成運極", "最高 極", "運極達成"]):
            return 99
        m = re.search(r"最高\s*(\d{1,2})", txt)
        if m:
            return int(m.group(1))
        m_syn = re.search(r"運氣\s*(\d{1,2})\s*[+＋]", txt)
        if m_syn:
            return int(m_syn.group(1))
    return None


def parse_banner_luck(items: List[Dict[str, Any]], quest_keywords: List[str]) -> Optional[int]:
    """
    Read '最高 ♣ 7' from the quest-list banner of OUR quest (OCR often turns ♣ into junk).
    Only luck text just below the quest name counts, so other quests' luck is ignored.
    """
    names = [it for it in items if any(k in it["text"] for k in quest_keywords)]
    for it in items:
        txt = it["text"].strip()
        if "最高" not in txt:
            continue
        if not any(0.0 <= it["y"] - n["y"] <= 0.06 for n in names):
            continue
        if "極" in txt:
            return 99
        m = re.search(r"最高\D{0,3}(\d{1,2})", txt)
        if m:
            return int(m.group(1))
    return None


_RANK_TEMPLATES: Optional[List[Dict[str, Any]]] = None


def _rank_mask(px: Any, cy: float, dx: int = 0, dy: int = 0) -> List[List[int]]:
    y0 = int(cy * 1200) - 34 + dy
    return [[1 if (min(px[x, y]) > 140 and max(px[x, y]) - min(px[x, y]) < 50) else 0
             for x in range(13 + dx, 31 + dx)] for y in range(y0, y0 + 22)]


def read_helper_rank(im: Any, cy: float, max_dist: int = 8) -> Optional[int]:
    """
    適合度 rank: the small white number left of a helper's portrait on the
    「大家的過關怪物」 list (1 = best for this quest). cy is the entry centre
    (the 「階級」 label y + 0.045). Template match against
    assets/helpers/rank_templates.json (552x1200 screenshots, measured 2026-10-26).
    Returns None when no rank is shown or the digit is not recognised.
    """
    global _RANK_TEMPLATES
    if _RANK_TEMPLATES is None:
        import json, os
        path = os.path.join(os.path.dirname(__file__), "..", "..", "assets", "helpers", "rank_templates.json")
        with open(path, encoding="utf-8") as f:
            _RANK_TEMPLATES = [{"rank": t["rank"], "mask": [[int(c) for c in row] for row in t["mask"]],
                                "pix": sum(row.count("1") for row in t["mask"])} for t in json.load(f)]
    im = im.convert("RGB")
    if im.size != (552, 1200):
        im = im.resize((552, 1200))
    px = im.load()
    best: Optional[Tuple[int, int]] = None
    for dx in range(-2, 3):
        # 列表捲動後 OCR 的「階級」位置會偏，數字可能比預估低 ~15px（2026-10-28 黎絕實測）。
        for dy in range(-3, 21):
            m = _rank_mask(px, cy, dx, dy)
            for t in _RANK_TEMPLATES:
                d = sum(abs(a - b) for ra, rb in zip(m, t["mask"]) for a, b in zip(ra, rb))
                # An empty slot sits close to the thin "1" template; demand the match
                # explain most of the template's lit pixels.
                if d * 2 >= t["pix"]:
                    continue
                if best is None or d < best[0]:
                    best = (d, t["rank"])
    return best[1] if best and best[0] <= max_dist else None


def estimate_hp_ratio(client: iPhoneClient) -> float:
    """
    Estimate current player HP ratio (0.0 to 1.0) by sampling the horizontal HP bar
    located above the character deck (y ~ 0.706, x ~ 0.16 to 0.92).
    """
    try:
        im = client.get_screenshot_image()
        if im is None:
            return 1.0
        w, h = im.size
        pix = im.load()
        y_bar = int(h * 0.706)
        x_min = int(w * 0.18)
        x_max = int(w * 0.90)
        total_samples = 30
        lit_samples = 0
        for i in range(total_samples):
            x = x_min + int((x_max - x_min) * (i / max(1, total_samples - 1)))
            r, g, b = pix[x, y_bar][:3]
            # HP bar is bright green, yellow, or red; empty bar is dark gray/black
            if max(r, g) > 110:
                lit_samples += 1
        return round(lit_samples / total_samples, 2)
    except Exception:
        return 1.0


def profile_team_on_screen(client: iPhoneClient, items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Visual team profiler for Co-Pilot handover: inspects the 4 party slots on the deploy
    or combat screen to record dominant attribute color and luck/status labels.
    """
    im = client.get_screenshot_image()
    slot_centers_x = [0.16, 0.36, 0.56, 0.76]
    profiles: List[Dict[str, Any]] = []

    for idx, cx in enumerate(slot_centers_x, start=1):
        dominant_attr = "unknown"
        if im is not None:
            w, h = im.size
            pix = im.load()
            px, py = int(w * cx), int(h * 0.45)
            r, g, b = pix[px, py][:3]
            if r > max(g, b) + 30:
                dominant_attr = "fire/red"
            elif b > max(r, g) + 30:
                dominant_attr = "water/blue"
            elif g > max(r, b) + 30:
                dominant_attr = "wood/green"
            elif r > 160 and g > 160:
                dominant_attr = "light/yellow"
            else:
                dominant_attr = "dark/purple"

        nearby_labels = [
            it["text"]
            for it in items
            if abs(it["x"] - cx) < 0.10 and 0.32 <= it["y"] <= 0.58
        ]
        profiles.append({
            "slot": idx,
            "x": cx,
            "dominant_color": dominant_attr,
            "labels": nearby_labels,
        })
    return profiles


# ---------------------------------------------------------------------------
# Black holes (purple swirls). Calibrated 2026-10-26 on 爆絕「盤遊鬥技場」frames:
# hole pixels are violet with blue clearly dominant (centre is bright violet-white);
# the board is red (B ~50).
# ---------------------------------------------------------------------------
PLAYFIELD_Y = (0.17, 0.69)


def detect_black_holes(im: Any, step: int = 3) -> List[Tuple[float, float, float]]:
    """
    Find black holes on the board. Returns [(x, y, r)] in normalized screen coords,
    r normalized to screen WIDTH. Works on a downsampled grid for speed (~20 ms).
    """
    if im is None:
        return []
    im = im.convert("RGB")
    w, h = im.size
    px = im.load()
    y0, y1 = int(PLAYFIELD_Y[0] * h), int(PLAYFIELD_Y[1] * h)
    gw, gh = w // step, (y1 - y0) // step
    mask = [[False] * gw for _ in range(gh)]
    for gy in range(gh):
        y = y0 + gy * step
        row = mask[gy]
        for gx in range(gw):
            r, g, b = px[gx * step, y][:3]
            row[gx] = b > 140 and b > r + 30 and b > g + 90
    seen = [[False] * gw for _ in range(gh)]
    holes: List[Tuple[float, float, float]] = []
    for gy in range(gh):
        for gx in range(gw):
            if not mask[gy][gx] or seen[gy][gx]:
                continue
            stack = [(gx, gy)]
            seen[gy][gx] = True
            pts = []
            while stack:
                cx, cy = stack.pop()
                pts.append((cx, cy))
                for nx, ny in ((cx + 1, cy), (cx - 1, cy), (cx, cy + 1), (cx, cy - 1)):
                    if 0 <= nx < gw and 0 <= ny < gh and mask[ny][nx] and not seen[ny][nx]:
                        seen[ny][nx] = True
                        stack.append((nx, ny))
            xs = [p[0] for p in pts]
            ys = [p[1] for p in pts]
            bw = (max(xs) - min(xs) + 1) * step
            bh = (max(ys) - min(ys) + 1) * step
            area = len(pts) * step * step
            # A hole is a fat, roughly round blob 40-130 px wide on a 552-px screen.
            scale = w / 552.0
            if not (35 * scale <= bw <= 140 * scale and 35 * scale <= bh <= 140 * scale):
                continue
            if not (0.6 <= bw / bh <= 1.6) or area < 0.25 * bw * bh:
                continue
            cx = (min(xs) + max(xs) + 1) / 2 * step / w
            cy = (y0 + (min(ys) + max(ys) + 1) / 2 * step) / h
            holes.append((round(cx, 3), round(cy, 3), round(max(bw, bh) / 2 / w, 3)))
    return holes


def detect_energy_blocks(im: Any, step: int = 3) -> List[Tuple[float, float, float]]:
    """
    Yellow numbered blocks (能量容器) on the 盤遊鬥技場 board: touching one gives the ball
    energy, and its next hit on an enemy deals the big damage.
    Calibrated 2026-10-26: each block is a ~57x51 px yellow square (fill 0.45-0.8, a dark
    digit sits inside). The yellow weak-point triangle is a thin outline and is rejected.
    Returns [(x, y, r)] normalized, r relative to screen width.
    """
    if im is None:
        return []
    im = im.convert("RGB")
    w, h = im.size
    px = im.load()
    y0, y1 = int(PLAYFIELD_Y[0] * h), int(PLAYFIELD_Y[1] * h)
    gw, gh = w // step, (y1 - y0) // step
    mask = [[False] * gw for _ in range(gh)]
    for gy in range(gh):
        y = y0 + gy * step
        for gx in range(gw):
            r, g, b = px[gx * step, y][:3]
            mask[gy][gx] = r > 210 and g > 170 and b < 110
    seen = [[False] * gw for _ in range(gh)]
    blocks: List[Tuple[float, float, float]] = []
    scale = w / 552.0
    for gy in range(gh):
        for gx in range(gw):
            if not mask[gy][gx] or seen[gy][gx]:
                continue
            stack = [(gx, gy)]
            seen[gy][gx] = True
            pts = []
            while stack:
                cx, cy = stack.pop()
                pts.append((cx, cy))
                for nx, ny in ((cx + 1, cy), (cx - 1, cy), (cx, cy + 1), (cx, cy - 1)):
                    if 0 <= nx < gw and 0 <= ny < gh and mask[ny][nx] and not seen[ny][nx]:
                        seen[ny][nx] = True
                        stack.append((nx, ny))
            xs = [p[0] for p in pts]
            ys = [p[1] for p in pts]
            bw = (max(xs) - min(xs) + 1) * step
            bh = (max(ys) - min(ys) + 1) * step
            fill = len(pts) * step * step / float(bw * bh)
            if 42 * scale <= bw <= 75 * scale and 38 * scale <= bh <= 68 * scale and fill >= 0.35:
                cx = (min(xs) + max(xs) + 1) / 2 * step / w
                cy = (y0 + (min(ys) + max(ys) + 1) / 2 * step) / h
                blocks.append((round(cx, 3), round(cy, 3), round(bw / 2 / w, 3)))
    return blocks


def detect_pedestals(im: Any, y_range: Tuple[float, float] = (0.17, 0.70)) -> List[Tuple[float, float, float, float]]:
    """
    Pink crystal pedestals (pale lavender tiles, ~74x61 px on a 552-wide screen) on the
    盤遊鬥技場 board. Returns tile rectangles (x0, y0, x1, y1), normalized, slightly
    enlarged to cover the dark rim, since the ball bounces off the whole tile.
    """
    import numpy as np
    a = np.asarray(im.convert("RGB")).astype(np.int16)
    H, W, _ = a.shape
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    m = (r > 195) & (b > 195) & (g > 150) & (np.abs(r - b) < 45) & (g < np.minimum(r, b) - 4)
    m[: int(y_range[0] * H)] = False
    m[int(y_range[1] * H):] = False
    cs = 8
    gh, gw = H // cs, W // cs
    d = m[: gh * cs, : gw * cs].reshape(gh, cs, gw, cs).mean(axis=(1, 3)) > 0.30
    seen = np.zeros_like(d)
    out = []
    for y in range(gh):
        for x in range(gw):
            if not d[y, x] or seen[y, x]:
                continue
            stack, cells = [(y, x)], []
            seen[y, x] = True
            while stack:
                cy, cx = stack.pop()
                cells.append((cy, cx))
                for ny, nx in ((cy + 1, cx), (cy - 1, cx), (cy, cx + 1), (cy, cx - 1)):
                    if 0 <= ny < gh and 0 <= nx < gw and d[ny, nx] and not seen[ny, nx]:
                        seen[ny, nx] = True
                        stack.append((ny, nx))
            ys = [c[0] for c in cells]
            xs = [c[1] for c in cells]
            bw, bh = (max(xs) - min(xs) + 1) * cs, (max(ys) - min(ys) + 1) * cs
            if 40 <= bw <= 100 and 32 <= bh <= 90 and len(cells) * cs * cs / (bw * bh) > 0.45:
                pad = 5
                out.append(((min(xs) * cs - pad) / W, (min(ys) * cs - pad) / H,
                            ((max(xs) + 1) * cs + pad) / W, ((max(ys) + 1) * cs + pad + 8) / H))
    return out


ICON_WARM_MIN = 0.06   # fire-element icon; other stages may need another colour


def detect_enemies(im: Any, allies: Any = (), blocks: Any = ()) -> List[Tuple[float, float, float, float]]:
    """
    Find enemies by their small HP bar: a black-framed rounded bar ~28-60 px wide
    (552-px screen) whose top and bottom black edges are ~9-15 px apart, with a coloured
    fill row (yellow/green/orange) inside. The enemy body sits above the bar.
    `allies` are teammate label positions [(x, y)] (normalized); bars just below a
    teammate label are ignored.
    Returns [(x, y, r, hp)]: enemy centre estimate, hit radius (relative to width) and the
    filled fraction of the bar (0..1). Calibrated 2026-10-26 on 法伊特 boards.
    """
    if im is None:
        return []
    import numpy as np
    a = np.asarray(im.convert("RGB"), dtype=np.int16)
    h, w = a.shape[:2]
    s = w / 552.0
    y0, y1 = int(PLAYFIELD_Y[0] * h), int(PLAYFIELD_Y[1] * h)
    dark = a.max(axis=2) < 70
    r, g, b = a[:, :, 0], a[:, :, 1], a[:, :, 2]
    fill = ((r > 170) & (g > 140) & (b < 120)) | ((g > 150) & (r < 170) & (b < 120)) | \
           ((r > 200) & (g > 90) & (g < 170) & (b < 80))
    min_len, max_len = int(26 * s), int(64 * s)
    runs = []  # (y, x0, x1) dark horizontal runs, gaps of <= 2 px bridged
    for y in range(y0, y1):
        row = dark[y]
        x = 0
        while x < w:
            if not row[x]:
                x += 1
                continue
            x0 = x
            gap = 0
            while x < w and gap <= 2:
                gap = 0 if row[x] else gap + 1
                x += 1
            x1 = x - gap - 1
            if min_len <= x1 - x0 + 1 <= max_len:
                runs.append((y, x0, x1))
    found = []
    # A bar = a black top edge + a thin coloured fill 3-8 px below it, and NOT a filled
    # area further down (yellow energy blocks have a black top edge and are yellow all
    # the way through). The bottom edge is often dark red, not black, so it is not used.
    for (yt, a0, a1) in runs:
        x0, x1 = a0 + 2, a1 - 2
        if x1 - x0 < 16:
            continue
        band = fill[yt + 3:yt + 9, x0:x1]
        if band.size == 0:
            continue
        cols = band.any(axis=0)
        best = 0
        cur = 0
        for c in cols:
            cur = cur + 1 if c else 0
            best = max(best, cur)
        if best < int(8 * s):
            continue
        below = fill[yt + int(13 * s):yt + int(20 * s), x0:x1]
        if below.size and below.mean() > 0.25:
            continue
        # Element icon left of the bar (fire on this stage: red/orange). Board-frame
        # decorations have the same black line but no icon.
        icon = a[max(0, yt - int(4 * s)):yt + int(14 * s), max(0, a0 - int(22 * s)):max(1, a0 - int(3 * s))]
        if icon.size == 0:
            continue
        warm = ((icon[:, :, 0] > 170) & (icon[:, :, 1] < 130) & (icon[:, :, 2] < 100)).mean()
        if warm < ICON_WARM_MIN:
            continue
        hp = float(cols.mean())
        found.append(((a0 + a1) / 2, yt + 6 * s, hp, a1 - a0))
    # merge duplicates (several run pairs per bar)
    out: List[Tuple[float, float, float, float]] = []
    for cx, cy, hp, bw in sorted(found, key=lambda f: -f[2]):
        if any(abs(cx - o[0] * w) < 20 * s and abs(cy - o[4]) < 14 * s for o in out):
            continue
        nx, ny = cx / w, cy / h
        if (cy - 42 * s) / h >= 0.65:
            continue  # bottom board frame
        if any(abs(nx - ax) < 0.09 and 0.0 <= ny - ay <= 0.06 for ax, ay in allies):
            continue  # teammate's own gauge under its label
        by_ = (cy - 42 * s) / h
        if any(abs(nx - bx) <= br + 0.02 and abs(by_ - bly) <= br * w / h + 0.04 for bx, bly, br in blocks):
            continue  # the black frame + dark digit of a yellow energy block, not an HP bar
        if abs(nx - 0.099) < 0.03 and abs((cy - 42 * s) / h - 0.637) < 0.012:
            continue  # fixed board decoration (bottom-left corner)
        # body centre sits ~42 px above the bar; big enemies have wider bars
        out.append((round(nx, 3), round((cy - 42 * s) / h, 3), round(max(0.055, bw / w * 0.9), 3),
                    round(hp, 2), cy))
    return [o[:4] for o in out]


# ---- 適合度數字 v2（2026-10-28，黎絕幫手頁實測）----
# 舊版 read_helper_rank 的模板是半截數字，會把 3 讀成 7。v2 先找出數字的外框，
# 縮成 7x10 再和真實樣本比對。label_y 是該列「階級：」OCR 的 y。
_RANK_DIGITS: Optional[Dict[str, List[str]]] = None


def _digit_cells(px: Any, x0: int, x1: int, y0: int, y1: int) -> List[str]:
    w, h = x1 - x0 + 1, y1 - y0 + 1
    rows = []
    for gy in range(10):
        row = ""
        for gx in range(7):
            ax, bx = x0 + gx * w // 7, x0 + max((gx + 1) * w // 7, gx * w // 7 + 1)
            ay, by = y0 + gy * h // 10, y0 + max((gy + 1) * h // 10, gy * h // 10 + 1)
            hit = any(_is_rank_white(px[x, y]) for x in range(ax, bx) for y in range(ay, by))
            row += "1" if hit else "0"
        rows.append(row)
    return rows


def _is_rank_white(p: Any) -> bool:
    return min(p) > 185 and max(p) - min(p) < 40


def rank_digit_boxes(im: Any, label_y: float) -> List[Tuple[int, int, int, int]]:
    """數字的外框（可能兩位數）。搜尋範圍：x 12..33，y 階級標籤 +30..+56 px。"""
    im = im.convert("RGB")
    if im.size != (552, 1200):
        im = im.resize((552, 1200))
    px = im.load()
    ly = int(label_y * 1200)
    ys = range(ly + 30, min(1199, ly + 56))
    cols = [x for x in range(12, 34) if any(_is_rank_white(px[x, y]) for y in ys)]
    groups: List[List[int]] = []
    for x in cols:
        if groups and x - groups[-1][-1] <= 2:
            groups[-1].append(x)
        else:
            groups.append([x])
    boxes = []
    for g in groups:
        yy = [y for y in ys if any(_is_rank_white(px[x, y]) for x in g)]
        if len(yy) >= 7:  # 數字高約 10px；太矮的是雜點
            boxes.append((g[0], yy[0], g[-1], yy[-1]))
    return boxes


def read_helper_rank_v2(im: Any, label_y: float) -> Optional[int]:
    global _RANK_DIGITS
    if _RANK_DIGITS is None:
        import json, os
        path = os.path.join(os.path.dirname(__file__), "..", "..", "assets", "helpers", "rank_digits.json")
        with open(path, encoding="utf-8") as f:
            _RANK_DIGITS = json.load(f)
    boxes = rank_digit_boxes(im, label_y)
    if not boxes or len(boxes) > 2:
        return None
    im = im.convert("RGB")
    if im.size != (552, 1200):
        im = im.resize((552, 1200))
    px = im.load()
    digits = ""
    for (x0, y0, x1, y1) in boxes:
        if x1 - x0 <= 2:  # 「1」只有一條直線
            digits += "1"
            continue
        cells = _digit_cells(px, x0, x1, y0, y1)
        best = None
        for d, tpl in _RANK_DIGITS.items():
            dist = sum(a != b for ra, rb in zip(cells, tpl) for a, b in zip(ra, rb))
            if best is None or dist < best[0]:
                best = (dist, d)
        if best is None or best[0] > 14:
            return None
        digits += best[1]
    return int(digits)
