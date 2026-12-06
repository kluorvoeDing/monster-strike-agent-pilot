"""反射模擬：牆＋圓形怪＋矩形怪（Boss 身體下緣當平面）。原型，2026-10-29。"""
import math
X0, X1, Y0, Y1, R = 25, 527, 240, 785, 24


def sim(sx, sy, deg, circles, rects, photons, length=3200, step=2.0):
    dx, dy = math.cos(math.radians(deg)), -math.sin(math.radians(deg))
    x, y = sx, sy
    ev, path, taken, inside = [], [(x, y)], set(), None
    for _ in range(int(length / step)):
        x += dx * step; y += dy * step
        hitwall = False
        if x < X0: x, dx, hitwall = 2 * X0 - x, -dx, True
        if x > X1: x, dx, hitwall = 2 * X1 - x, -dx, True
        if y < Y0: y, dy, hitwall = 2 * Y0 - y, -dy, True
        if y > Y1: y, dy, hitwall = 2 * Y1 - y, -dy, True
        if hitwall: path.append((x, y))
        for i, (px, py) in enumerate(photons):
            if i not in taken and math.hypot(x - px, y - py) < R + 8:
                taken.add(i); ev.append(("photon", i, x, y))
        cur = None
        for n, (mx, my, mr) in circles.items():
            d = math.hypot(x - mx, y - my)
            if d < R + mr:
                cur = n
                if inside != n:
                    nx, ny = (x - mx) / d, (y - my) / d
                    dot = dx * nx + dy * ny
                    if dot < 0: dx, dy = dx - 2 * dot * nx, dy - 2 * dot * ny
                    ev.append(("hit", n, x, y)); path.append((x, y))
                break
        if cur is None:
            for n, (rx0, ry0, rx1, ry1) in rects.items():
                if rx0 - R < x < rx1 + R and ry0 - R < y < ry1 + R:
                    cur = n
                    if inside != n:
                        # 從哪一側進來就反哪一軸
                        pen = {"L": x - (rx0 - R), "R": (rx1 + R) - x, "T": y - (ry0 - R), "B": (ry1 + R) - y}
                        side = min(pen, key=pen.get)
                        if side in "LR": dx = -dx
                        else: dy = -dy
                        ev.append(("hit", n, x, y)); path.append((x, y))
                    break
        inside = cur
    return ev, path
