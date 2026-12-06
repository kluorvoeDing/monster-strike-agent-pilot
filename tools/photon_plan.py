"""
光子路線規劃（原型，2026-10-28 黎絕第 4 面手動用）。
找出角度：先收集 >= need 個光子，第一個碰到的怪物是目標（途中碰別的怪物光子會歸零）。
座標用 552x1200 截圖像素；牆反射；不算傳送點（給有超反傳送的角色用）。
"""
import math

X0, X1, Y0, Y1 = 25, 527, 240, 785   # 球心可到的範圍
R = 24                                # 球半徑


def trace(sx, sy, deg, length=2600, step=3.0):
    dx, dy = math.cos(math.radians(deg)), -math.sin(math.radians(deg))
    x, y, pts, bounces = sx, sy, [], 0
    for _ in range(int(length / step)):
        x += dx * step; y += dy * step
        if x < X0: x, dx, bounces = 2 * X0 - x, -dx, bounces + 1
        if x > X1: x, dx, bounces = 2 * X1 - x, -dx, bounces + 1
        if y < Y0: y, dy, bounces = 2 * Y0 - y, -dy, bounces + 1
        if y > Y1: y, dy, bounces = 2 * Y1 - y, -dy, bounces + 1
        pts.append((x, y, bounces))
    return pts


def evaluate(start, deg, photons, monsters, target, avoid=()):
    got, taken = 0, set()
    for k, (x, y, nb) in enumerate(trace(*start, deg)):
        for i, (px, py) in enumerate(photons):
            if i not in taken and math.hypot(x - px, y - py) < R + 8:
                taken.add(i); got += 1
        for a in (avoid if k * 3.0 > 60 else ()):  # 出發點本來就貼著的障礙不算
            if math.hypot(x - a[0], y - a[1]) < R + a[2]:
                return None
        for name, (mx, my, mr) in monsters.items():
            if math.hypot(x - mx, y - my) < R + mr:
                return (name, got, nb)
    return ("none", got, 0)


def search(start, photons, monsters, target, need, avoid=(), step=0.25):
    ok = []
    a = 0.0
    while a < 360:
        r = evaluate(start, a, photons, monsters, target, avoid)
        ok.append((a, r is not None and r[0] == target and r[1] >= need, r))
        a += step
    # 連續成功的角度區間，越寬越穩
    wins, cur = [], []
    for a, good, r in ok:
        if good:
            cur.append((a, r))
        elif cur:
            wins.append(cur); cur = []
    if cur:
        wins.append(cur)
    wins.sort(key=len, reverse=True)
    return [(w[0][0], w[-1][0], w[len(w) // 2][0], w[len(w) // 2][1]) for w in wins]


if __name__ == "__main__":
    photons = [(281, 277), (326, 278), (130, 381), (97, 399), (133, 417),
               (493, 463), (474, 578), (494, 618), (280, 762), (325, 763)]
    monsters = {"B": (180, 265, 36), "C": (40, 628, 36), "pappy": (240, 512, 58), "angel": (375, 515, 30)}
    start = (360, 392)
    for tgt, need in (("B", 5), ("C", 3), ("pappy", 5)):
        res = search(start, photons, monsters, tgt, need)
        print(tgt, "need", need, "->", [(f"{lo:.2f}-{hi:.2f}", f"mid {mid:.2f}", r) for lo, hi, mid, r in res[:4]])
