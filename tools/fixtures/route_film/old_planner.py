"""
自動選路線（2026-11-30，設計與驗證進度見 docs/ROUTE_PLAN.md）。純計算，不碰手機。

輸入：自己的球、隊友、敵人的位置（遊戲座標）和球型（反射 bounce／貫通 pierce）。
做法：360 個方向各加上隨機誤差（角度、敵人位置、大小）模擬很多次，取平均分數。
敵人的位置只是從血條推估的，碰到敵人之後的方向會差很多；只看一條理想路線，會挑到「剛好擦到」的假答案。
所以選出來的是「稍微偏一點也還是好」的方向：例如敵人和牆之間來回（卡點）、敵人之間來回、一路經過很多敵人。

單位：寬 750 的像素（u）。和裝置解析度無關，只要給遊戲畫面的寬高比。
"""
import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

W = 750.0
BALL_R = 40.0                 # 球的碰撞半徑：球心最靠左牆 x≈39（0.052×750）
# 球心到得了的範圍（x0, x1, y0, y1；750x1334 的遊戲座標）。2026-11-30 用 26 發、77 個點量：貫通型只在牆反彈，平均差 7 u；
# 分兩半交叉驗證（沒有拿來校正的那半）差 5～6 u；26 發有 24 發的實際方向排在前 10%。反射模型中位數只有 0.25。
FIELD = (0.052, 0.945, 0.134, 0.708)
# 一發實際走多遠（u）：2026-11-30 獸族大小姐 25 發量到的，從短到長。和碰幾個敵人、反彈幾次的關係還說不準
# （重力護罩、清關會提早停），所以每次模擬從這裡隨機抽一個，等於「越後面的路越可能走不到」。停在哪裡還不能預測。
PATHS = (604, 716, 771, 788, 881, 899, 906, 1005, 1104, 1239, 1370, 1377, 1440, 1649, 1680, 1759, 1913, 1929,
         2177, 2275, 2307, 2314, 3133, 3241, 3637)
PATH_U = 1650.0               # 畫線用的路程（中位數）
KINDS = ("pierce", "bounce")  # 貫通（已驗證）／反射（碰敵人彈開，還沒有反射型的球可以驗證）
FOCUS = {                     # 打法：撞隊友只是其中一項分數
    "enemy": {"enemy": 1.0, "boss": 2.5, "repeat": 0.7, "ally": 0.2},
    "balance": {"enemy": 1.0, "boss": 2.0, "repeat": 0.6, "ally": 0.8},
    "ally": {"enemy": 0.5, "boss": 1.0, "repeat": 0.3, "ally": 2.0},
}
REFINE = 24                   # 進第二輪重算的方向數
NOISE = dict(deg=0.5, pos=14.0, r=8.0)     # 角度（度）、敵人位置與半徑（u）的標準差


def to_u(x: float, y: float, aspect: float) -> Tuple[float, float]:
    return x * W, y * W / aspect


def bounds(aspect: float, field: Sequence[float] = FIELD) -> Tuple[float, float, float, float]:
    return field[0] * W, field[1] * W, field[2] * W / aspect, field[3] * W / aspect


def _simulate(start, degs, per, circles, kind, box, path_u, rng, noise, allies):
    """每個方向各模擬 per 條。每個方向都用同一組誤差（角度、敵人位置、路程）：比較的是方向，不是誰剛好抽到好運氣
    （2026-11-30 審查：每個方向各抽各的時，只換亂數種子，15 張裡有 9 張的第一名差 30 度以上）。
    回傳 (每條對每個敵人的碰撞次數, 每條碰到的隊友, 停下來的位置, 碰敵人前的路程)。"""
    import numpy as np
    nd, k = len(degs), len(circles)
    n = nd * per
    share = lambda x: np.tile(x, (nd,) + (1,) * (x.ndim - 1))         # 每個方向重複同一組
    a = np.radians(np.repeat(degs, per) + share(rng.normal(0, noise["deg"], per)))
    p = np.tile(np.array(start, float), (n, 1))
    v = np.stack([np.cos(a), -np.sin(a)], 1)
    c = np.array([[x, y] for x, y, _ in circles], float).reshape(k, 2)
    cr = np.array([r for _, _, r in circles], float).reshape(k) + BALL_R
    C = np.tile(c, (n, 1, 1))
    R = np.tile(cr, (n, 1))
    if k:
        C = C + share(rng.normal(0, noise["pos"], (per, k, 2)))
        R = np.maximum(R + share(rng.normal(0, noise["r"], (per, k))), BALL_R + 10)
    al = np.array(allies, float).reshape(-1, 2)
    if path_u is None:                # 路程平均分布在量到的 25 個值上，不會剛好都抽到短的
        left = share(rng.permutation(np.resize(rng.permutation(np.array(PATHS, float)), per)))
    else:
        left = np.full(n, path_u, float)
    hits = np.zeros((n, k))
    ahit = np.zeros((n, len(al)), bool)
    first = np.full(n, np.inf)
    gone = np.zeros(n)
    inside = np.zeros((n, k), bool)          # 貫通：還在敵人裡面，不能重複算
    if k:
        inside = ((p[:, None, :] - C) ** 2).sum(2) < R ** 2
    x0, x1, y0, y1 = box
    idx = np.arange(n)
    for _ in range(80):
        live = left > 1e-6
        if not live.any():
            break
        with np.errstate(divide="ignore", invalid="ignore"):
            tx = np.where(v[:, 0] > 1e-9, (x1 - p[:, 0]) / v[:, 0], np.where(v[:, 0] < -1e-9, (x0 - p[:, 0]) / v[:, 0], np.inf))
            ty = np.where(v[:, 1] > 1e-9, (y1 - p[:, 1]) / v[:, 1], np.where(v[:, 1] < -1e-9, (y0 - p[:, 1]) / v[:, 1], np.inf))
        tx, ty = np.maximum(tx, 0), np.maximum(ty, 0)
        t = np.minimum(np.minimum(tx, ty), left)
        which = np.full(n, -1)
        if k:
            d = C - p[:, None, :]
            b = (d * v[:, None, :]).sum(2)
            q = b * b - ((d ** 2).sum(2) - R ** 2)
            ent = np.where((q > 0) & (b > 0), b - np.sqrt(np.maximum(q, 0)), np.inf)
            if kind == "pierce":
                ent = np.where(inside, np.inf, ent)
            ent = np.where(ent < 0, np.where(inside | (kind == "pierce"), np.inf, 0.0), ent)   # 反射：貼在邊上又往裡走，馬上彈開
            ent = np.where((ent == 0.0) & inside, np.inf, ent)
            e = ent.argmin(1)
            te = ent[idx, e]
            hit_e = (te < t) & live
            t = np.where(hit_e, te, t)
            which = np.where(hit_e, e, -1)
        t = np.where(live, t, 0.0)
        if len(al):                           # 這一段有沒有碰到隊友
            da = al[None] - p[:, None, :]
            s = np.clip((da * v[:, None, :]).sum(2), 0, t[:, None])
            near = ((da - s[:, :, None] * v[:, None, :]) ** 2).sum(2) < (2 * BALL_R) ** 2
            ahit |= near & live[:, None]
        p = p + v * t[:, None]
        left = left - t
        gone = gone + t
        wall = live & (which < 0) & (left > 1e-6)
        hx, hy = wall & (tx <= ty + 1e-9), wall & (ty <= tx + 1e-9)
        v[hx, 0] *= -1
        v[hy, 1] *= -1
        if k:
            h = which >= 0
            if h.any():
                i, e = idx[h], which[h]
                hits[i, e] += 1
                first[i] = np.minimum(first[i], gone[i])
                if kind == "pierce":
                    inside[i, e] = True
                else:
                    nv = p[i] - C[i, e]
                    nv /= np.maximum(np.linalg.norm(nv, axis=1, keepdims=True), 1e-9)
                    v[i] -= 2 * (v[i] * nv).sum(1, keepdims=True) * nv
            if inside.any():                  # 已經離開的就可以再算一次
                dd = ((p[:, None, :] - C) ** 2).sum(2)
                out = dd > (R + 1.0) ** 2
                moving = which[:, None] != np.arange(k)[None]
                inside &= ~(out & moving)
    return hits, ahit, p, first, C, R


def trace(start: Tuple[float, float], deg: float, enemies: List[Dict[str, float]], kind: str, aspect: float,
          max_hits: int = 6, field: Sequence[float] = FIELD, path_u: float = PATH_U) -> List[Tuple[float, float]]:
    """理想路線（不加誤差）的轉折點，遊戲座標。給指揮艙畫線用：碰到第一隻敵人之後只是參考。"""
    x0, x1, y0, y1 = bounds(aspect, field)
    px, py = to_u(*start, aspect)
    px, py = min(max(px, x0), x1), min(max(py, y0), y1)
    vx, vy = math.cos(math.radians(deg)), -math.sin(math.radians(deg))
    es = [(*to_u(e["x"], e["y"], aspect), e["r"] * W + BALL_R) for e in enemies] if kind == "bounce" else []
    pts, left, n = [(px, py)], path_u, 0
    while left > 1 and n < max_hits:
        tx = (x1 - px) / vx if vx > 1e-9 else (x0 - px) / vx if vx < -1e-9 else math.inf
        ty = (y1 - py) / vy if vy > 1e-9 else (y0 - py) / vy if vy < -1e-9 else math.inf
        t, hit = min(max(tx, 0), max(ty, 0), left), None
        for ex, ey, er in es:
            dx, dy = ex - px, ey - py
            b = dx * vx + dy * vy
            q = b * b - (dx * dx + dy * dy - er * er)
            if q > 0 and b > 0 and dx * dx + dy * dy >= er * er - 1 and 0 <= b - math.sqrt(q) < t:
                t, hit = b - math.sqrt(q), (ex, ey)
        px, py, left, n = px + vx * t, py + vy * t, left - t, n + 1
        pts.append((px, py))
        if hit:
            nx, ny = px - hit[0], py - hit[1]
            m = math.hypot(nx, ny) or 1.0
            dot = (vx * nx + vy * ny) / m
            vx, vy = vx - 2 * dot * nx / m, vy - 2 * dot * ny / m
        else:
            if tx <= ty + 1e-9:
                vx = -vx
            if ty <= tx + 1e-9:
                vy = -vy
    return [(round(x / W, 4), round(y * aspect / W, 4)) for x, y in pts]


def plan(me: Tuple[float, float], allies: List[Tuple[float, float]], enemies: List[Dict[str, Any]], kind: str,
         aspect: float, focus: str = "balance", samples: int = 50, seed: int = 7, top: int = 3,
         field: Sequence[float] = FIELD, path_u: Optional[float] = None, noise: Optional[Dict[str, float]] = None) -> List[Dict[str, Any]]:
    """回傳最多 top 個差很多（至少差 12 度）的方向，分數高的在前：
    [{deg, score, hits（平均碰敵人幾次）, best（碰最多次的是第幾個敵人）, best_hits, allies（平均碰到幾個隊友）, boss（平均碰 BOSS 幾次）, reach（會碰到敵人的機率）}]。
    kind 不是 pierce／bounce（還不知道球型）：兩種各算一半，選兩種都不差的方向。沒有敵人時回空的（呼叫端改用別的瞄準）。"""
    import numpy as np
    if not enemies:
        return []
    w = FOCUS.get(focus) or FOCUS["balance"]
    box = bounds(aspect, field)
    sx, sy = to_u(*me, aspect)
    start = (min(max(sx, box[0]), box[1]), min(max(sy, box[2]), box[3]))
    circles = [(*to_u(e["x"], e["y"], aspect), e["r"] * W) for e in enemies]
    isb = np.array([bool(e.get("boss")) for e in enemies])
    ew = np.where(isb, w["boss"], w["enemy"])
    al = [to_u(*a, aspect) for a in allies]
    if not all(math.isfinite(v) for v in (sx, sy, *(x for c in circles for x in c), *(x for a in al for x in a))):
        return []
    nz = {**NOISE, **(noise or {})}
    kinds = [kind] if kind in KINDS else list(KINDS)

    def score(degs: Any, total: int, sd: int) -> Dict[str, Any]:
        per = max(2, total // len(kinds))
        rng = np.random.default_rng(sd)
        parts = [_simulate(start, degs, per, circles, k, box, path_u, rng, nz, al) for k in kinds]
        pick = lambda j: np.concatenate([p[j].reshape(len(degs), per, *p[j].shape[1:]) for p in parts], axis=1)
        hits, ahit, first = pick(0), pick(1), pick(3)
        h = np.minimum(hits, 12)          # 同一隻敵人打很多下（卡點）也算分，但一隻最多算到 12 下
        s = (((h > 0) * 1.0 + np.maximum(h - 1, 0) * w["repeat"]) * ew).sum(2) + ahit.sum(2) * w["ally"]
        return {"s": s.mean(1) - 0.25 * s.std(1), "hits": hits.mean(1), "allies": ahit.sum(2).mean(1),      # 不穩定的扣一點
                "reach": np.isfinite(first).mean(1)}

    # 先粗略比 360 個方向，再把前幾名（彼此至少差 4 度）用另一組、多很多次的誤差重算；前後 1 度一起算，選稍微偏一點也好的
    degs = np.arange(0, 360, 1.0)
    rough = score(degs, samples, seed)["s"]
    rough = (np.roll(rough, 1) + 2 * rough + np.roll(rough, -1)) / 4
    short: List[float] = []
    for i in np.argsort(-rough):
        if all(abs((degs[i] - d + 180) % 360 - 180) >= 4 for d in short):
            short.append(float(degs[i]))
        if len(short) >= REFINE:
            break
    tri = np.array([(d + o) % 360 for d in short for o in (-1, 0, 1)])
    fine = score(tri, samples * 8, seed + 1)
    m = lambda key: fine[key].reshape(len(short), 3, *fine[key].shape[1:])
    val = (m("s") * np.array([1, 2, 1])).sum(1) / 4
    out: List[Dict[str, Any]] = []
    for i in np.argsort(-val):
        dg, v = short[int(i)], float(val[i])
        if not math.isfinite(v) or v <= 0:
            continue
        if any(abs((dg - o["deg"] + 180) % 360 - 180) < 12 for o in out):
            continue
        hm = m("hits")[i][1]
        b = int(hm.argmax())
        out.append({"deg": dg, "score": round(v, 2), "hits": round(float(hm.sum()), 1),
                    "best": b, "best_hits": round(float(hm[b]), 1), "boss": round(float(hm[isb].sum()), 1),
                    "allies": round(float(m("allies")[i][1]), 1), "reach": round(float(m("reach")[i][1]), 2)})
        if len(out) >= top:
            break
    return out


def describe(p: Dict[str, Any]) -> str:
    return (f"{p['deg']:.0f}°，預計碰敵人 {p['hits']:.1f} 次" + (f"（BOSS {p['boss']:.1f}）" if p["boss"] >= 0.1 else "") +
            (f"，同一隻最多 {p['best_hits']:.1f} 次" if p["best_hits"] >= 2 else "") + f"，經過隊友 {p['allies']:.1f} 顆")
