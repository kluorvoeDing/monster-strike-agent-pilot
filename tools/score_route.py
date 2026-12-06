"""
用每發紀錄（shot_log）檢查路線預測準不準，並量牆和角度。只讀檔，不碰手機。

  python3 tools/score_route.py [--since 20261130-1750] [--fit]

每發用：起點（出手那一回合看到的自己的球）、飛行中連拍到的點、停下來的位置（同一點連續出現）。
路線會在整個盤面來回，隨便一個方向也常常「經過」某一點附近，所以拿實際角度和其他方向比名次：
名次＝有多少方向比它更貼近全部的點（0 最好、0.5 等於亂猜）。距離單位 u＝寬 750 的像素，每個點最多算 200。
貫通模型＝碰敵人不轉向（球只在牆上反彈）；反射模型＝碰敵人彈開。小怪被打死後球不會再彈，反射模型會不準。
--fit：用貫通模型掃牆的範圍和角度偏差，看哪一組最貼近（點夠多才有意義）。
"""
import math
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import route_planner as P  # noqa: E402
import shot_log as L  # noqa: E402

CAP = 200.0
TOL = 0.008


def points(r):
    """(飛行中的點, 停球位置 或 None)。停球位置＝最後連續兩點以上都在同一個地方的第一點。"""
    m = sorted(r["mid"], key=lambda p: p[0])
    xy = [(p[1], p[2]) for p in m]
    near = lambda a, b: abs(a[0] - b[0]) < TOL and abs(a[1] - b[1]) < TOL
    rest, k = None, len(xy)
    for i in range(len(xy) - 1):
        if near(xy[i], xy[i + 1]):
            rest, k = xy[i], i
            break
    fly = xy[:k]
    if rest is None and L.usable(r):
        rest = tuple(r["after"]["balls"][str(r["me"])][:2])
    return fly, rest


def load(since=""):
    """(全部紀錄, 能比對的, 球位置版本不明而不用的發數)。舊紀錄沒寫球的位置怎麼來的就補不了左右偏差：
    和新的牆一起用會混在一起，整體分數和 --fit 都不可靠，所以不用（2026-12-02 第十六輪審查）。"""
    rows = [L.fixed(r) for r in L.read_jsonl(os.path.join(L.DIR, L.FILE))[0]]
    out, old = [], 0
    for r in rows:
        me = str(r["me"])
        if r.get("lab") != L.LAB:
            old += r["run"] >= since
            continue
        if r["run"] < since or not r.get("sure") or r.get("blind") or len(r["pulls"]) != 1 or me not in (r.get("seen") or {}):
            continue
        st = tuple(r["seen"][me][:2])
        fly, rest = points(r)
        fly = [p for p in fly if math.hypot(p[0] - st[0], p[1] - st[1]) > 0.015]        # 還沒射出去的那張不算
        if rest and math.hypot(rest[0] - st[0], rest[1] - st[1]) < 0.015:
            continue                                                                    # 沒射出去
        pts = fly + ([rest] if rest else [])
        if pts:
            out.append((r, st, fly, rest, pts))
    return rows, out, old


def seg_dist(pts, q):
    best = 1e9
    for (ax, ay), (bx, by) in zip(pts, pts[1:]):
        dx, dy = bx - ax, by - ay
        n = dx * dx + dy * dy
        t = 0.0 if n == 0 else min(1.0, max(0.0, ((q[0] - ax) * dx + (q[1] - ay) * dy) / n))
        best = min(best, math.hypot(ax + t * dx - q[0], ay + t * dy - q[1]))
    return best


def cost(st, deg, pts, enemies, kind, a, path_u, field=P.FIELD):
    path = [P.to_u(x, y, a) for x, y in P.trace(st, deg, enemies, kind, a, 60, field=field, path_u=path_u)]
    return sum(min(CAP, seg_dist(path, P.to_u(x, y, a))) for x, y in pts) / len(pts)


def main():
    since = sys.argv[sys.argv.index("--since") + 1] if "--since" in sys.argv else ""
    rows, ok, old = load(since)
    print(f"球位置版本不明（沒寫來源，補不了左右偏差）而不用的 {old} 發")
    print(f"{len(rows)} 發，能比對的 {len(ok)} 發，共 {sum(len(o[4]) for o in ok)} 個點（名次 0 最好、0.5 等於亂猜；括號是平均差幾 u）")
    tot = {}
    for r, st, fly, rest, pts in ok:
        a, line = r["aspect"], f"{r['dev'][-1]} {r['run'][-6:]}-{r['n']} 球{r['me']} B{r.get('battle')} {r['deg']:6.1f}° 敵{len(r['enemies'])} 飛{len(fly)}{'停' if rest else ''}"
        for kind, nm in (("pierce", "貫"), ("bounce", "反")):
            for pu in (2000, 3500):
                mine = cost(st, r["deg"], pts, r["enemies"], kind, a, pu)
                oth = [cost(st, r["deg"] + k, pts, r["enemies"], kind, a, pu) for k in range(6, 355, 3)]
                k = sum(o < mine for o in oth) / len(oth)
                line += f"  {nm}{pu}:{k:.2f}({mine:.0f})"
                for who in (r["me"], "全部"):
                    tot.setdefault((str(who), nm, pu), []).append(k)
        print(line)
    for k, v in sorted(tot.items()):
        print(" ", *k, f"{len(v)} 發，名次平均 {sum(v) / len(v):.2f}、中位數 {sorted(v)[len(v) // 2]:.2f}、前 10% 的有 {sum(x <= 0.1 for x in v)} 發")
    if "--fit" in sys.argv and ok:
        base = list(P.FIELD)
        good = lambda f, dd: sum(min(60.0, cost(st, r["deg"] + dd, pts, [], "pierce", r["aspect"], 3500, f)) for r, st, _, _, pts in ok) / len(ok)
        print("目前的牆", base, round(good(base, 0), 2))
        for i, nm in enumerate(("左", "右", "上", "下")):
            res = []
            for d in (-0.03, -0.02, -0.01, -0.005, 0, 0.005, 0.01, 0.02, 0.03):
                f = list(base)
                f[i] += d
                res.append(f"{f[i]:.3f}:{good(f, 0):.1f}")
            print(nm, " ".join(res))
        print("角度偏差", " ".join(f"{d:+.1f}:{good(base, d):.1f}" for d in (-4, -2, -1, -.5, 0, .5, 1, 2, 4)))


if __name__ == "__main__":
    main()
