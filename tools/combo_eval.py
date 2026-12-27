"""combo_eval.py [起始場次]：撞兩個隊友上線後，有錄影的每一發，錄影上真的經過幾顆隊友（線段距離 < 80 像素，短暫追丟 < 0.12 秒的空檔用直線補）。
分「撞兩個隊友（前 700u／貫通算到 1200u 的第二層）」和「找不到改撞最近隊友」。
主要看兩個數（2026-12-03 使用者：撞 2 個隊友是出手前就規劃好）：規劃出撞 2 隊友路線的比例、照規劃真的撞到的比例。基準：12/2 下午最近隊友 31 發中 22 發 ≥2 顆（71%，同一套算法）。只讀。"""
import sys, os, json, math
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); os.chdir(HERE); sys.path[:0] = [".", "tools"]
import shot_log as L
SINCE = sys.argv[1] if len(sys.argv) > 1 else "20261202-2300"
DEV = sys.argv[2] if len(sys.argv) > 2 else ""
def seg_d(p, a, b):
    ax, ay = b[0]-a[0], b[1]-a[1]; l2 = ax*ax+ay*ay or 1
    t = max(0, min(1, ((p[0]-a[0])*ax+(p[1]-a[1])*ay)/l2)); return math.dist(p, (a[0]+t*ax, a[1]+t*ay))
rows = [L.fixed(r) for r in L.read_jsonl(os.path.join(L.DIR, L.FILE))[0]]
rows = [r for r in rows if r.get("run", "") >= SINCE and r.get("stage") == "lib_notrap" and r.get("film") and (not DEV or r["dev"] == DEV)]
tab = {}; wait = 0
for r in rows:
    tf = os.path.join(L.DIR, r["film"])[:-4] + ".track.json"
    if not os.path.exists(tf):
        wait += 1; continue
    track = json.load(open(tf))
    raw, high = track["pts"], (track.get("size") or [750, 1334])[1]      # 高：iPhone 7／8 是 1334，iPhone XS 是 1624
    if len(raw) < 10 or (track.get("quality") or {}).get("bad"):
        continue
    pts = [(p[2], p[3]) for p in raw]
    al = {k: (v[0]*750, v[1]*high) for k, v in r["balls"].items() if k != str(r["me"])}
    real = {k for k, a in al.items() if any(seg_d(a, p, q) < 80 for (p, q), (r0, r1) in zip(zip(pts[3:], pts[4:]), zip(raw[3:], raw[4:])) if r1[1] - r0[1] < 0.12)}
    said = [str(x) for x in (r.get("target") if isinstance(r.get("target"), list) else [])]
    tier = (r.get("route") or {}).get("tier") if isinstance(r.get("route"), dict) else None
    grp = ("撞兩個隊友" + ("（第二層 1200u）" if tier == "long" else "")) if r.get("kind") == "combo" else "改撞最近隊友"
    t = tab.setdefault(grp, [0, 0, 0, 0, 0]); t[0] += 1; t[1] += len(real) >= 2; t[2] += bool(said) and set(said) <= real; t[3] += len(real); t[4] += len(real) == 0
    print(r["dev"], r["run"][-6:], r["n"], f"第{r['me']}顆", grp, "預計", said or "-", "錄影", sorted(real))
allv = [sum(v[i] for v in tab.values()) for i in range(2)]
for g, (n, two, ok, tot, zero) in tab.items():
    print(f"{g}：{n} 發，錄影上 ≥2 顆 {two}（{two/n:.0%}），平均 {tot/n:.1f} 顆，一顆都沒碰到 {zero}" + (f"，預計的隊友全部碰到 {ok}（{ok/n:.0%}）" if g.startswith("撞兩個隊友") else ""))
if allv[0]:
    planned = sum(v[0] for g, v in tab.items() if g.startswith("撞兩個隊友"))
    print(f"規劃出撞 2 隊友路線：{planned}/{allv[0]}（{planned/allv[0]:.0%}）")
    print(f"合計 {allv[0]} 發，≥2 顆 {allv[1]}（{allv[1]/allv[0]:.0%}）；基準 22/31（71%）。還沒追的 {wait} 發")
