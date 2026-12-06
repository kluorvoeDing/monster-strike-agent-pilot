"""
反射角的卡點路線規劃（原型）：牆反射＋圓形怪物反射。
條件：先收集 need 顆光子 -> 第一個碰到的是 target -> 第二個碰到的是 pin（盾），之後計算在兩者之間來回的次數。
"""
import math
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from photon_plan import X0, X1, Y0, Y1, R


def simulate(sx, sy, deg, photons, monsters, length=2600, step=2.0, avoid=()):
    dx, dy = math.cos(math.radians(deg)), -math.sin(math.radians(deg))
    x, y = sx, sy
    taken, events, path = set(), [], [(x, y)]
    inside = None  # 正在接觸的怪物，避免同一次接觸重複算
    for k in range(int(length / step)):
        x += dx * step; y += dy * step
        if k * step > 60 and any(math.hypot(x - a[0], y - a[1]) < R + a[2] for a in avoid):
            events.append(("warp", None, x, y)); path.append((x, y)); break
        if x < X0: x, dx = 2 * X0 - x, -dx; path.append((x, y))
        if x > X1: x, dx = 2 * X1 - x, -dx; path.append((x, y))
        if y < Y0: y, dy = 2 * Y0 - y, -dy; path.append((x, y))
        if y > Y1: y, dy = 2 * Y1 - y, -dy; path.append((x, y))
        for i, (px, py) in enumerate(photons):
            if i not in taken and math.hypot(x - px, y - py) < R + 8:
                taken.add(i); events.append(("photon", i, x, y))
        hit = None
        for name, (mx, my, mr) in monsters.items():
            d = math.hypot(x - mx, y - my)
            if d < R + mr:
                hit = name
                if inside != name:
                    nx, ny = (x - mx) / d, (y - my) / d
                    dot = dx * nx + dy * ny
                    if dot < 0:
                        dx, dy = dx - 2 * dot * nx, dy - 2 * dot * ny
                    events.append(("hit", name, x, y)); path.append((x, y))
                break
        inside = hit
    path.append((x, y))
    return events, path


def score(events, target, pin, need):
    got = 0
    hits = []
    for e in events:
        if e[0] == "warp" and len(hits) < 2:
            return None
        if e[0] == "photon" and not hits:
            got += 1
        elif e[0] == "hit":
            hits.append(e[1])
    if got < need or len(hits) < 2 or hits[0] != target or hits[1] != pin:
        return None
    n = 0
    for h in hits:
        if h in (target, pin):
            n += 1
        else:
            break
    return got, n


def search(start, photons, monsters, target, pin, need, step=0.25, avoid=()):
    out = []
    a = 0.0
    while a < 360:
        ev, _ = simulate(*start, a, photons, monsters, avoid=avoid)
        s = score(ev, target, pin, need)
        if s:
            out.append((a, s))
        a += step
    return out
