import math
from typing import Any, Dict, List, Optional, Tuple

PLAYFIELD_BOUNDS = (0.04, 0.96, 0.11, 0.68)  # (x_min, x_max, y_min, y_max)


def parse_ordinal_slot(txt: str) -> Optional[int]:
    """
    Strictly parse ball slot tags (1st, 2nd, 3rd, 4th).
    NEVER match bare single digits ("1", "2", "3", "4") which are enemy attack turn counters.
    """
    t = txt.lower().strip()
    if any(k in t for k in ["1st", "ist", "jst"]):
        return 1
    if "2nd" in t:
        return 2
    if "3rd" in t:
        return 3
    if "4th" in t:
        return 4
    return None


def extract_playfield_balls(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Locate friendly balls strictly inside the active combat playfield (0.11 <= y <= 0.68)."""
    balls: List[Dict[str, Any]] = []
    for it in items:
        txt = it["text"].strip()
        if 0.11 <= it["y"] <= 0.68:
            if len(txt) > 6 or "," in txt or "." in txt:
                continue
            slot_num = parse_ordinal_slot(txt)
            if slot_num:
                balls.append({
                    "raw": txt,
                    "slot": slot_num,
                    "x": it["x"],
                    "y": it["y"],
                })
    return balls


def clamp_launch_vector(ux: float, uy: float) -> Tuple[float, float]:
    """
    Ensure the launch vector has a valid non-zero magnitude and slight variance if purely vertical,
    WITHOUT EVER flipping the sign of uy (which caused shots to fire backwards/away from target).
    """
    if abs(ux) < 0.04:
        sign_x = 1.0 if ux >= 0 else -1.0
        ux = 0.08 * sign_x
        norm = math.hypot(ux, uy)
        return (ux / norm, uy / norm) if norm > 1e-4 else (0.0, -1.0)
    return ux, uy


def compute_ally_aim_vector(
    active: Dict[str, Any],
    balls: List[Dict[str, Any]],
    role_weights: Optional[Dict[int, float]] = None,
) -> Tuple[Dict[str, Any], float, float]:
    """
    Direct Ally Raycast with optional Role Priority Weights.
    Higher weight on Slot 2/3/4 (Main Cannons) makes Slot 1 (Luck Leader) prioritize hitting them.
    """
    weights = role_weights or {1: 0.8, 2: 1.5, 3: 1.5, 4: 1.3}
    candidates = [
        b for b in balls
        if b != active and math.hypot(b["x"] - active["x"], b["y"] - active["y"]) > 0.05
    ]
    if not candidates:
        candidates = [b for b in balls if b != active]

    if not candidates:
        return active, 0.7071, -0.7071

    def score_candidate(b: Dict[str, Any]) -> float:
        dist = max(0.05, math.hypot(b["x"] - active["x"], b["y"] - active["y"]))
        w = weights.get(b.get("slot", 2), 1.0)
        # Prefer high role weight and moderate/short distance
        return dist / w

    target = min(candidates, key=score_candidate)
    dx = target["x"] - active["x"]
    dy = target["y"] - active["y"]
    dist = math.hypot(dx, dy)
    if dist < 0.03:
        ux, uy = 0.7071, -0.7071
    else:
        ux, uy = clamp_launch_vector(dx / dist, dy / dist)

    return target, ux, uy


def solve_2d_wall_bounce(
    start_pos: Tuple[float, float],
    target_pos: Tuple[float, float],
    bounces: int = 1,
    bounds: Tuple[float, float, float, float] = PLAYFIELD_BOUNDS,
) -> List[Dict[str, Any]]:
    """
    2D Method-of-Images Wall Reflection Solver for High-Difficulty Tactical Boss Mode.
    Computes exact launch vectors that reflect off 1 or 2 playfield walls to strike a weak point
    or wedge into a narrow gap between enemies.
    """
    x_min, x_max, y_min, y_max = bounds
    x0, y0 = start_pos
    xt, yt = target_pos
    solutions: List[Dict[str, Any]] = []

    # 1-bounce virtual mirror images across Left, Right, Top, Bottom walls
    mirrors_1 = [
        ("LEFT_WALL", 2 * x_min - xt, yt),
        ("RIGHT_WALL", 2 * x_max - xt, yt),
        ("TOP_WALL", xt, 2 * y_min - yt),
        ("BOTTOM_WALL", xt, 2 * y_max - yt),
    ]
    for label, mx, my in mirrors_1:
        dx, dy = mx - x0, my - y0
        dist = math.hypot(dx, dy)
        if dist > 1e-4:
            solutions.append({
                "type": f"1_BOUNCE_{label}",
                "bounces": 1,
                "ux": dx / dist,
                "uy": dy / dist,
                "path_length": round(dist, 3),
            })

    if bounces >= 2:
        # 2-bounce corner & opposite wall reflections
        mirrors_2 = [
            ("LEFT_THEN_TOP", 2 * x_min - xt, 2 * y_min - yt),
            ("RIGHT_THEN_TOP", 2 * x_max - xt, 2 * y_min - yt),
            ("LEFT_THEN_RIGHT", 2 * x_min - (2 * x_max - xt), yt),
            ("RIGHT_THEN_LEFT", 2 * x_max - (2 * x_min - xt), yt),
        ]
        for label, mx, my in mirrors_2:
            dx, dy = mx - x0, my - y0
            dist = math.hypot(dx, dy)
            if dist > 1e-4:
                solutions.append({
                    "type": f"2_BOUNCE_{label}",
                    "bounces": 2,
                    "ux": dx / dist,
                    "uy": dy / dist,
                    "path_length": round(dist, 3),
                })

    return sorted(solutions, key=lambda s: s["path_length"])


def vector_to_slingshot_drag(
    ux: float,
    uy: float,
    anchor: Tuple[float, float] = (0.50, 0.50),
    pull_len: float = 0.24,
) -> Tuple[float, float, float, float]:
    """Convert launch unit vector (ux, uy) into reverse slingshot drag coordinates (x1, y1, x2, y2)."""
    ax, ay = anchor
    x2 = max(0.06, min(0.94, ax - pull_len * ux))
    y2 = max(0.06, min(0.94, ay - pull_len * uy))
    return ax, ay, x2, y2


# ---------------------------------------------------------------------------
# Trap-aware shot planning (2026-10-26)
# Balls pierce enemies and pass allies, so only walls bounce them; black holes
# (and warps) end or divert the shot. Everything below works in screen pixels
# (552 x 1200 logical frame) so reflections keep their true angles.
# ---------------------------------------------------------------------------
SCREEN_PX = (552.0, 1200.0)
BOARD_BOUNDS = (0.03, 0.97, 0.17, 0.69)   # inner walls of the board (x0, x1, y0, y1), normalized
BALL_R_PX = 28.0                          # ball radius on a 552-px wide screen


def _seg_point_dist(ax, ay, bx, by, px, py):
    """Distance from P to segment AB, and the parameter t (0..1) of the closest point."""
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy
    t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / L2))
    cx, cy = ax + t * dx, ay + t * dy
    return math.hypot(px - cx, py - cy), t


def _ray_rect(x, y, dx, dy, rx0, ry0, rx1, ry1):
    """Entry distance of a ray into an axis-aligned rect and the axis it enters through."""
    tmin, tmax, axis = -1e18, 1e18, None
    for o, d, lo, hi, ax in ((x, dx, rx0, rx1, "x"), (y, dy, ry0, ry1, "y")):
        if abs(d) < 1e-12:
            if o < lo or o > hi:
                return None
            continue
        t1, t2 = (lo - o) / d, (hi - o) / d
        if t1 > t2:
            t1, t2 = t2, t1
        if t1 > tmin:
            tmin, axis = t1, ax
        tmax = min(tmax, t2)
    if tmax < max(tmin, 0.0) or tmin < 1e-6 or axis is None:
        return None
    return tmin, axis


def obstacle_rects_px(blocks=(), pedestals=()):
    """
    Solid obstacles as pixel rects grown by the ball radius (centre-point collision).
    blocks: [(x, y, r)] yellow blocks (half size r * W); pedestals: [(x0, y0, x1, y1)].
    Verified on video 2026-10-26: the ball bounces off yellow blocks (counter drops).
    """
    W, H = SCREEN_PX
    out = []
    for x, y, r in blocks:
        h = r * W
        out.append((x * W - h - BALL_R_PX, y * H - h - BALL_R_PX, x * W + h + BALL_R_PX, y * H + h + BALL_R_PX))
    for x0, y0, x1, y1 in pedestals:
        out.append((x0 * W - BALL_R_PX, y0 * H - BALL_R_PX, x1 * W + BALL_R_PX, y1 * H + BALL_R_PX))
    return out


def simulate_path(
    start: Tuple[float, float],
    direction_px: Tuple[float, float],
    max_len_px: float = 1600.0,
    max_bounces: int = 3,
    bounds: Tuple[float, float, float, float] = BOARD_BOUNDS,
    obstacles: Optional[List[Tuple[float, float, float, float]]] = None,
) -> List[Tuple[float, float]]:
    """
    Straight-line path with reflections off the walls and off solid obstacles
    (pixel rects already grown by the ball radius, see obstacle_rects_px).
    Returns pixel polyline points.
    """
    W, H = SCREEN_PX
    x0, x1 = bounds[0] * W + BALL_R_PX, bounds[1] * W - BALL_R_PX
    y0, y1 = bounds[2] * H + BALL_R_PX, bounds[3] * H - BALL_R_PX
    x, y = start[0] * W, start[1] * H
    x, y = min(max(x, x0), x1), min(max(y, y0), y1)
    dx, dy = direction_px
    n = math.hypot(dx, dy) or 1.0
    dx, dy = dx / n, dy / n
    pts = [(x, y)]
    remaining = max_len_px
    for _ in range(max_bounces + 1):
        # distance to each wall along the ray
        ts = []
        if dx > 1e-9: ts.append(((x1 - x) / dx, "x"))
        if dx < -1e-9: ts.append(((x0 - x) / dx, "x"))
        if dy > 1e-9: ts.append(((y1 - y) / dy, "y"))
        if dy < -1e-9: ts.append(((y0 - y) / dy, "y"))
        t, axis = min(ts, key=lambda a: a[0]) if ts else (remaining, "x")
        t = max(0.0, t)
        for rect in obstacles or ():
            hit = _ray_rect(x, y, dx, dy, *rect)
            if hit and hit[0] < t:
                t, axis = hit
        if t >= remaining:
            pts.append((x + dx * remaining, y + dy * remaining))
            break
        x, y = x + dx * t, y + dy * t
        pts.append((x, y))
        remaining -= t
        if axis == "x":
            dx = -dx
        else:
            dy = -dy
    return pts


def path_events(
    pts: List[Tuple[float, float]],
    target: Tuple[float, float, float],
    holes: List[Tuple[float, float, float]],
    solid: bool = False,
) -> Dict[str, Any]:
    """
    solid=True: the target is a solid block (also in `obstacles`), so it counts as hit
    only where the path really bounces off its ball-grown square.
    Walk the polyline and report the travel distance at which it first touches the
    target and first enters a hole, plus the closest pass to any hole before the target.
    target / holes: (x, y, r) normalized, r relative to screen width.
    """
    W, H = SCREEN_PX
    tx, ty, tr = target[0] * W, target[1] * H, target[2] * W
    travelled = 0.0
    hit_target = hit_hole = None
    min_clear = float("inf")
    for (ax, ay), (bx, by) in zip(pts, pts[1:]):
        seg = math.hypot(bx - ax, by - ay)
        d, t = _seg_point_dist(ax, ay, bx, by, tx, ty)
        if hit_target is None:
            if solid:
                hx = tr + BALL_R_PX
                ex, ey = abs(bx - tx), abs(by - ty)
                if max(ex, ey) <= hx + 2 and (abs(ex - hx) <= 2 or abs(ey - hx) <= 2):
                    hit_target = travelled + seg
            elif d <= tr * 1.2 + BALL_R_PX:
                hit_target = travelled + t * seg
        for hx, hy, hr in holes:
            hd, ht = _seg_point_dist(ax, ay, bx, by, hx * W, hy * H)
            at = travelled + ht * seg
            # The ball is swallowed once its centre gets inside most of the swirl.
            if hd <= hr * W * 0.8 + BALL_R_PX * 0.5:
                if hit_hole is None or at < hit_hole:
                    hit_hole = at
            if hit_target is None or at <= hit_target:
                min_clear = min(min_clear, hd - hr * W - BALL_R_PX)
        travelled += seg
        if hit_hole is not None and hit_hole < travelled and (hit_target is None or hit_hole < hit_target):
            break
    return {"hit_target": hit_target, "hit_hole": hit_hole, "clearance": min_clear}


def plan_safe_shot(
    start: Tuple[float, float],
    target: Tuple[float, float, float],
    holes: List[Tuple[float, float, float]],
    step_deg: float = 0.5,
    max_bounces: int = 2,
    after_weight: float = 0.0,
    obstacles: Optional[List[Tuple[float, float, float, float]]] = None,
    solid_target: bool = False,
) -> Dict[str, Any]:
    """
    Pick the launch direction that reaches `target` before touching any hole.
    Preference: direct over bounced, short path, and >= 1 ball-radius clearance from holes.
    Returns {ux, uy (normalized-coords unit vector), path (normalized points), safe, reason}.
    """
    W, H = SCREEN_PX
    best = None
    for i in range(int(360 / step_deg)):
        a = math.radians(i * step_deg)
        d = (math.cos(a), math.sin(a))
        # clamp_launch_vector bends near-vertical shots; skip those angles so the
        # planned path is the one actually fired.
        nx, ny = d[0] / W, d[1] / H
        if abs(nx) / math.hypot(nx, ny) < 0.04:
            continue
        pts = simulate_path(start, d, max_bounces=max_bounces, obstacles=obstacles)
        ev = path_events(pts, target, holes, solid=solid_target)
        if ev["hit_target"] is None:
            continue
        if ev["hit_hole"] is not None and ev["hit_hole"] < ev["hit_target"]:
            continue
        # Bounces that happen before the target is reached.
        acc, b_before = 0.0, 0
        for (ax, ay), (bx, by) in zip(pts, pts[1:-1]):
            acc += math.hypot(bx - ax, by - ay)
            if acc < ev["hit_target"]:
                b_before += 1
        clear = ev["clearance"]
        # How far the ball keeps going hole-free after the target (the energised hit
        # lands somewhere along this stretch, so longer is better).
        total = sum(math.hypot(bx - ax, by - ay) for (ax, ay), (bx, by) in zip(pts, pts[1:]))
        after = (ev["hit_hole"] if ev["hit_hole"] is not None else total) - ev["hit_target"]
        # Tier 0: keeps a full ball-width off every hole. Tier 1: grazes one.
        tier = 0 if clear >= 0 else 1
        cost = (tier, ev["hit_target"] + 250.0 * b_before - min(clear, 80.0) * 2 - min(after, 700.0) * after_weight)
        if best is None or cost < best[0]:
            best = (cost, d, pts, ev, b_before)
    if best is None:
        # No safe route: aim straight at the target and say so.
        dxp, dyp = (target[0] - start[0]) * W, (target[1] - start[1]) * H
        pts = simulate_path(start, (dxp, dyp), max_bounces=max_bounces, obstacles=obstacles)
        n = math.hypot(dxp / W, dyp / H) or 1.0
        return {"ux": dxp / W / n, "uy": dyp / H / n, "safe": False, "cost": (9, 0.0),
                "path": [(round(px / W, 3), round(py / H, 3)) for px, py in pts],
                "reason": "no hole-free route; direct aim"}
    _, d, pts, ev, b = best
    ux, uy = d[0] / W, d[1] / H
    n = math.hypot(ux, uy)
    return {"ux": ux / n, "uy": uy / n, "safe": True, "bounces": b, "cost": best[0],
            "clearance_px": round(ev["clearance"], 1),
            "path": [(round(px / W, 3), round(py / H, 3)) for px, py in pts],
            "reason": f"{'direct' if b == 0 else str(b) + '-bounce'}, hole clearance {ev['clearance']:.0f}px"}


# ---------------------------------------------------------------------------
# Several distinct shot choices for the semi-auto mode (the player picks one).
# ---------------------------------------------------------------------------

def path_signature(pts_px, step=120.0, n=14):
    """Ball positions every `step` px of travel; used to tell two routes apart on the board."""
    out, acc, i = [], 0.0, 0
    want = step
    for (ax, ay), (bx, by) in zip(pts_px, pts_px[1:]):
        seg = math.hypot(bx - ax, by - ay)
        while seg > 0 and acc + seg >= want and len(out) < n:
            f = (want - acc) / seg
            out.append((ax + f * (bx - ax), ay + f * (by - ay)))
            want += step
        acc += seg
        if len(out) >= n:
            break
    while len(out) < n and out:
        out.append(out[-1])
    return out


def path_difference(sig_a, sig_b):
    """Mean pixel distance between two signatures (large = visibly different route)."""
    if not sig_a or not sig_b:
        return float("inf")
    m = min(len(sig_a), len(sig_b))
    return sum(math.hypot(a[0] - b[0], a[1] - b[1]) for a, b in zip(sig_a[:m], sig_b[:m])) / m


def fired_route(start, ux, uy, obstacles=None):
    """Clamp the vector exactly like the script does and return (ux, uy, long path in px)."""
    W, H = SCREEN_PX
    ux, uy = clamp_launch_vector(ux, uy)
    pts = simulate_path(start, (ux * W, uy * H), max_len_px=9000.0, max_bounces=14, obstacles=obstacles)
    return ux, uy, pts


def plan_shot_options(start, targets, holes, obstacles=None, step_deg=1.0, per_target=3):
    """
    Hole-free routes to each target. targets: [(x, y, r, label, after_weight)].
    A target may carry a 6th field solid=True (yellow block: must really be bounced off).
    For each target keep the best route per number of bounces before the hit, so the
    options differ in shape (direct / 1-bounce / 2-bounce), not just by a few degrees.
    Returns a list sorted by cost: {ux, uy, label, reason, bounces, cost}.
    """
    W, H = SCREEN_PX
    found = []
    for tg in targets:
        tx, ty, tr, label, aw = tg[:5]
        solid = bool(tg[5]) if len(tg) > 5 else False
        best = {}
        for i in range(int(360 / step_deg)):
            a = math.radians(i * step_deg)
            d = (math.cos(a), math.sin(a))
            nx, ny = d[0] / W, d[1] / H
            if abs(nx) / math.hypot(nx, ny) < 0.04:
                continue
            pts = simulate_path(start, d, max_bounces=2, obstacles=obstacles)
            ev = path_events(pts, (tx, ty, tr), holes, solid=solid)
            if ev["hit_target"] is None:
                continue
            if ev["hit_hole"] is not None and ev["hit_hole"] < ev["hit_target"]:
                continue
            acc, b = 0.0, 0
            for (ax, ay), (bx, by) in zip(pts, pts[1:-1]):
                acc += math.hypot(bx - ax, by - ay)
                if acc < ev["hit_target"]:
                    b += 1
            total = sum(math.hypot(bx - ax, by - ay) for (ax, ay), (bx, by) in zip(pts, pts[1:]))
            after = (ev["hit_hole"] if ev["hit_hole"] is not None else total) - ev["hit_target"]
            clear = ev["clearance"]
            tier = 0 if clear >= 0 else 1
            cost = tier * 10000 + ev["hit_target"] + 250.0 * b - min(clear, 80.0) * 2 - min(after, 700.0) * aw
            if b not in best or cost < best[b][0]:
                n = math.hypot(nx, ny)
                kind = "直射" if b == 0 else f"{b}次反彈"
                best[b] = (cost, {"ux": nx / n, "uy": ny / n, "label": label, "bounces": b, "cost": round(cost, 1),
                                  "reason": f"{label}・{kind}・離黑洞{clear:.0f}px"})
        found += [v for _, v in sorted(best.values(), key=lambda o: o[0])[:per_target]]
    found.sort(key=lambda o: o["cost"])
    return found


def pick_distinct(candidates, start, obstacles=None, k=3, min_diff_px=70.0):
    """
    candidates: dicts with ux, uy (first = the auto choice, always kept).
    Re-clamps each, attaches the long fired path (normalized), and keeps up to k whose
    routes differ visibly on the board.
    """
    W, H = SCREEN_PX
    chosen, sigs = [], []
    for c in candidates:
        ux, uy, pts = fired_route(start, c["ux"], c["uy"], obstacles)
        sig = path_signature(pts)
        if any(path_difference(sig, s) < min_diff_px for s in sigs):
            continue
        cc = dict(c)
        cc["ux"], cc["uy"] = round(ux, 4), round(uy, 4)
        cc["path"] = [(round(px / W, 4), round(py / H, 4)) for px, py in pts]
        chosen.append(cc)
        sigs.append(sig)
        if len(chosen) >= k:
            break
    return chosen


# ---------------------------------------------------------------------------
# Energy combos (盤遊鬥技場 / 法伊特): touching a yellow energy container gives the ball one
# energy (max 4, each container at most its number, usually 2); the next enemy touched
# takes a big hit and uses one energy. Enemies other than 反射制限 barely take damage
# without energy. Energy and container counts reset after every shot.
# Source: user (2026-10-26) + appmedia/game8, see stages/notes_fight.md.
# The team is all 貫通 (pierce), so enemies do not change the ball's path.
# ---------------------------------------------------------------------------
ENERGY_MAX = 4
BLOCK_CHARGES = 2          # container number is not read yet; 2 is the usual value
BIG_HIT = 1.0
PLAIN_HIT = 0.08
COMBO_TRAVEL_PX = 3000.0   # ball slows down; later events count less (see _travel_weight)


def _travel_weight(s):
    return 1.0 if s <= 1500 else max(0.4, 1.0 - (s - 1500) / 2500)


def combo_events(pts, blocks, enemies, holes):
    """
    Walk a pixel polyline in travel order. Returns (events, swallowed_at, min_hole_clear):
    events = [(travel_px, "block"|"enemy", index, bounces_before)].
    A block counts only where the path bounces off its ball-grown square (a vertex);
    an enemy counts each time the ball enters its circle (pierce).
    """
    W, H = SCREEN_PX
    ev = []
    travelled = 0.0
    inside = [False] * len(enemies)
    swallowed = None
    min_clear = float("inf")
    for nb, ((ax, ay), (bx, by)) in enumerate(zip(pts, pts[1:])):
        seg = math.hypot(bx - ax, by - ay)
        for hx, hy, hr in holes:
            hd, ht = _seg_point_dist(ax, ay, bx, by, hx * W, hy * H)
            if hd <= hr * W * 0.8 + BALL_R_PX * 0.5:
                swallowed = travelled + ht * seg
            min_clear = min(min_clear, hd - hr * W - BALL_R_PX)
        # enemies passed on this segment, ordered along it
        hits = []
        for j, (ex, ey, er, *_rest) in enumerate(enemies):
            d, t = _seg_point_dist(ax, ay, bx, by, ex * W, ey * H)
            hit = d <= er * W + BALL_R_PX * 0.6
            if hit and not inside[j]:
                hits.append((travelled + t * seg, "enemy", j, nb))
            inside[j] = hit
        ev += sorted(hits)
        travelled += seg
        for i, (x, y, r) in enumerate(blocks):
            hx = r * W + BALL_R_PX
            ex, ey = abs(bx - x * W), abs(by - y * H)
            if max(ex, ey) <= hx + 2 and (abs(ex - hx) <= 2 or abs(ey - hx) <= 2):
                ev.append((travelled, "block", i, nb))
        if swallowed is not None:
            break
    if swallowed is not None:
        ev = [e for e in ev if e[0] <= swallowed]
    return ev, swallowed, min_clear


def _bounce_weight(nb):
    """The path is unverified after the first couple of bounces: halve per extra bounce."""
    return 1.0 if nb <= 2 else 0.5 ** (nb - 2)


def score_combo(events, n_blocks, charges=None):
    """
    Energy bookkeeping over the ordered events. charges[i] = number on block i (how many
    energies it can give this shot); unknown -> BLOCK_CHARGES.
    Returns (score, big_hits, plain_hits, story).
    """
    energy = 0
    used = [0] * n_blocks
    cap = [(charges[i] if charges and i < len(charges) and charges[i] else BLOCK_CHARGES) for i in range(n_blocks)]
    score, big, plain = 0.0, 0, 0
    story = []
    for s, kind, k, nb in events:
        w = _travel_weight(s) * _bounce_weight(nb)
        if kind == "block":
            if used[k] < cap[k] and energy < ENERGY_MAX:
                used[k] += 1
                energy += 1
                score += 0.03 * w          # a little credit for charging
                story.append(f"方塊{k + 1}")
        else:
            if energy > 0:
                energy -= 1
                big += 1
                score += BIG_HIT * w
                story.append(f"⚡敵{k + 1}")
            else:
                plain += 1
                score += PLAIN_HIT * w
                story.append(f"敵{k + 1}")
    return score, big, plain, story


def plan_energy_combos(start, blocks, enemies, holes, obstacles=None, step_deg=1.0, k=6, charges=None):
    """
    Sweep launch angles and score each route by energy combos (charge on blocks, then hit
    enemies). Returns up to k best distinct-angle routes, best first:
    {ux, uy, score, big, plain, story, reason, label}.
    """
    W, H = SCREEN_PX
    rows = []
    for i in range(int(360 / step_deg)):
        a = math.radians(i * step_deg)
        d = (math.cos(a), math.sin(a))
        nx, ny = d[0] / W, d[1] / H
        if abs(nx) / math.hypot(nx, ny) < 0.04:
            continue   # clamp_launch_vector bends these; the fired path would differ
        pts = simulate_path(start, d, max_len_px=COMBO_TRAVEL_PX, max_bounces=10, obstacles=obstacles)
        ev, swallowed, clear = combo_events(pts, blocks, enemies, holes)
        score, big, plain, story = score_combo(ev, len(blocks), charges)
        if clear < 0:
            score -= 0.6                   # overlaps a hole: the model may be off by that much
        elif clear < 15:
            score -= 0.15                  # grazes a hole
        if swallowed is not None and swallowed < 600:
            score -= 1.0                   # falls in almost at once
        n = math.hypot(nx, ny)
        rows.append({"ux": nx / n, "uy": ny / n, "score": round(score, 3), "big": big, "plain": plain,
                     "story": story[:8], "deg": i * step_deg,
                     "reason": f"大傷害{big}・普通{plain}・" + ("→".join(story[:6]) or "沒碰到東西")
                               + (f"・離黑洞{clear:.0f}px" if clear < 200 else "")})
    rows.sort(key=lambda r: -r["score"])
    out = []
    for r in rows:
        if all(abs((r["deg"] - o["deg"] + 180) % 360 - 180) >= 6 for o in out):
            r["label"] = f"連擊{len(out) + 1}"
            out.append(r)
        if len(out) >= k:
            break
    return out
