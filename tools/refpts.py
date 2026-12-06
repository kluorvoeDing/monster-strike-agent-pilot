"""refpts.py：從錄影路線還原反彈點（轉彎前後各 4 點擬直線、求交點），分成牆、看得到的小怪、看不到的東西（多半是 BOSS）。
小怪：反彈點（球心）離小怪中心多遠 → 實際碰撞半徑，和 route_planner 的框（半寬＋球半徑）比。只讀。"""
import sys, os, json, math, collections, statistics as S
os.chdir("/Users/Openclaw/Documents/05_iphone use/games/monster-strike"); sys.path[:0] = [".", "tools"]
import shot_log as L, route_planner as RP, tactics as TC, bond_devices as B
field = B.PROFILES["iphone7"]["field"]; st = __import__("event_screens").load_stage("lib_notrap"); acc = "1 羈絆主力/A28 (010160767)"
STRAIGHT = float(os.environ.get('STRAIGHT', 4))
def fit(P):
    (x0, y0), (x1, y1) = P[0], P[-1]; d = math.dist(P[0], P[-1]) or 1
    return (x0, y0), ((x1 - x0) / d, (y1 - y0) / d)
def cross(a, u, b, v):
    den = u[0] * v[1] - u[1] * v[0]
    if abs(den) < 1e-6: return None
    t = ((b[0] - a[0]) * v[1] - (b[1] - a[1]) * v[0]) / den
    return (a[0] + t * u[0], a[1] + t * u[1])
rows = [L.fixed(r) for r in L.read_jsonl(os.path.join(L.DIR, L.FILE))[0]]
cnt = collections.Counter(); wall_err = collections.defaultdict(list); foe = []; unseen = []
for r in rows:
    if not (r.get("dev") == "iphone7" and r.get("stage") == "lib_notrap" and r.get("film")): continue
    tf = os.path.join(L.DIR, r["film"])[:-4] + ".track.json"
    if not os.path.exists(tf): continue
    kind, _ = TC.ball_kind(st, r["me"], acc); asp = r["aspect"]
    raw = json.load(open(tf))["pts"]; T = [(p[2], p[3]) for p in raw[3:]]; tt = [p[1] for p in raw[3:]]
    x0, x1, y0, y1 = RP.bounds(asp, field); boxes = [RP.box_of(e, asp) for e in (r.get("enemies") or [])]
    i = 4
    while i < len(T) - 5:
        a, b = T[i - 4:i + 1], T[i:i + 5]
        if max(tt[k + 1] - tt[k] for k in range(i - 4, i + 4)) > 0.05 or math.dist(a[0], a[-1]) < 25 or math.dist(b[0], b[-1]) < 25: i += 1; continue
        (pa, u), (pb, v) = fit(a), fit(b)
        dev = max([abs((q[0] - pa[0]) * u[1] - (q[1] - pa[1]) * u[0]) for q in a] + [abs((q[0] - pb[0]) * v[1] - (q[1] - pb[1]) * v[0]) for q in b])
        if dev > STRAIGHT: i += 1; continue
        ang = math.degrees(math.acos(max(-1, min(1, u[0] * v[0] + u[1] * v[1]))))
        if ang < 35: i += 1; continue
        p = cross(pa, u, pb, v)
        if not p or math.dist(p, T[i]) > 40: i += 1; continue
        n = (v[0] - u[0], v[1] - u[1]); nn = math.hypot(*n) or 1; n = (n[0] / nn, n[1] / nn)
        dw = {"左": p[0] - x0, "右": x1 - p[0], "上": p[1] - y0, "下": y1 - p[1]}
        side = min(dw, key=dw.get)
        if dw[side] < 25 and abs(n[0] if side in "左右" else n[1]) > 0.8:
            cnt[(kind, "牆")] += 1; wall_err[side].append(round(dw[side], 1))
        else:
            near = [(max(abs(p[0] - c[0]) - c[2], abs(p[1] - c[1]) - c[3]), c) for c in boxes]
            near = [z for z in near if z[0] < 60]
            if near:
                g, c = min(near, key=lambda z: z[0]); cnt[(kind, "看得到的小怪")] += 1
                foe.append((kind, round(g, 1), round(math.dist(p, c[:2]), 1), round(c[2], 1)))
            else:
                cnt[(kind, "看不到的東西")] += 1; unseen.append((kind, r["run"][-6:], r["me"], round(p[0]), round(p[1]), round(n[0], 2), round(n[1], 2), side, round(dw[side]), round(ang), round(tt[i], 2)))
        i += 5
for k, v in sorted(cnt.items()): print(k, v)
for s, v in wall_err.items(): print("牆", s, "反彈點（球心）離預測牆", "中位數", S.median(v), "n", len(v))
fb = [f for f in foe if f[0] == "bounce"]
if fb: print("反射球撞小怪：球心到框外緣（不含球半徑）中位數", S.median([f[1] for f in fb]), "→ 碰撞時球心離框", sorted(f[1] for f in fb), "（現在模型是 40）")
[print(u) for u in unseen]
