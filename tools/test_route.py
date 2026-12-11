"""自動選路線的離線測試：反射路線用真實發射資料驗證，另外測 BOSS 位置、選路線、接進連線流程和設定檔。不碰手機。"""
import json
import math
import os
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tools")]
import battle_view as V  # noqa: E402
import bond_devices as D  # noqa: E402
import event_screens as E  # noqa: E402
import farm_coop as P  # noqa: E402
import route_planner as RP  # noqa: E402
import score_route as SR  # noqa: E402
import shot_log as L  # noqa: E402

BO = os.path.join(ROOT, "tools", "fixtures", "board")
FULL, ASP = (0.0, 0.0, 1.0, 1.0), 750 / 1334
bad = 0


def check(name, ok, info=""):
    global bad
    bad += not ok
    print(("✅ " if ok else "❌ ") + name + ("" if ok else f"：{info}"))


# ---------- 反射路線：真實的 26 發（2026-11-30 17:51～18:11，兩台打獸族大小姐，四顆都是貫通） ----------
# 這些位置是修正球號左右偏差（V.LABEL_DX）之前記的，讀的時候補上
rows = [json.loads(x) for x in open(os.path.join(BO, "shots_1130.jsonl"), encoding="utf-8")]
OLD_FIELD, raw26 = (0.052, 0.945, 0.134, 0.708), [dict(r) for r in rows]
for r in rows:
    dx_ = V.LABEL_DX[r["me"]] / 750
    r["start"], r["points"] = [r["start"][0] + dx_, r["start"][1]], [[x + dx_, y] for x, y in r["points"]]
mean26 = lambda rs, field: sum(SR.cost(r["start"], r["deg"], r["points"], r["enemies"], "pierce", r["aspect"], 3500, field) for r in rs) / len(rs)
m26 = (mean26(raw26, OLD_FIELD), mean26(rows, OLD_FIELD), mean26(raw26, RP.FIELD), mean26(rows, RP.FIELD))
check(f"沒拿來量的 26 發（11/30 另一關）：舊位置舊牆 {m26[0]:.1f} u → 兩個都修 {m26[3]:.1f} u，比只修一個都好", m26[3] < 3.8 and m26[3] < min(m26[:3]) - 0.4, m26)
res = {}
for kind in ("pierce", "bounce"):
    ranks, costs = [], []
    for r in rows:
        mine = SR.cost(r["start"], r["deg"], r["points"], r["enemies"], kind, r["aspect"], 3500)
        oth = [SR.cost(r["start"], r["deg"] + k, r["points"], r["enemies"], kind, r["aspect"], 3500) for k in range(6, 355, 6)]
        ranks.append(sum(o < mine for o in oth) / len(oth))
        costs.append(min(60, mine))
    res[kind] = (sorted(ranks)[len(ranks) // 2], sum(costs) / len(costs), sum(x <= 0.1 for x in ranks))
check(f"真實 {len(rows)} 發：貫通路線平均差 {res['pierce'][1]:.1f} u、{res['pierce'][2]} 發排在前 10%", len(rows) == 26 and res["pierce"][1] < 9 and res["pierce"][2] >= 23 and res["pierce"][0] < 0.03, res)
check("　把球當成反射型就明顯對不上（分得出球型）", res["bounce"][0] > 0.15 and res["bounce"][1] > res["pierce"][1] * 3, res)
for dev in ("iphone7", "iphone8"):
    check(f"{dev} 的牆和驗證用的相同", D.PROFILES[dev]["field"] == RP.FIELD)
# 主手機、iPad：2026-12-08 由 iPhone 8 的牆平移（tools/measure_device_fields.py；左右牆相同，上下牆＝iPhone 8 的 u＋平移）
check("主手機的牆＝iPhone 8 往下平移 146.8 u", D.PROFILES["main16pm"]["field"] == (0.04667, 0.95333, 0.19448, 0.66931))
check("iPad 的牆＝iPhone 8 往上平移 49.3 u", D.PROFILES["ipad"]["field"] == (0.04667, 0.95333, 0.0944, 0.69845))

# ---------- 幾何 ----------
t = RP.trace((0.5, 0.5), 0, [], "pierce", ASP, 2, path_u=99999)
check("往正右方：撞右牆後原路彈回", abs(t[1][0] - RP.FIELD[1]) < 1e-3 and abs(t[1][1] - 0.5) < 1e-3 and abs(t[2][0] - RP.FIELD[0]) < 1e-3, t)
t = RP.trace((0.5, 0.5), 90, [], "pierce", ASP, 1, path_u=99999)
check("往正上方：撞上緣", abs(t[1][1] - RP.FIELD[2]) < 1e-3 and abs(t[1][0] - 0.5) < 1e-3, t)
e = [{"x": 0.5, "y": 0.3, "r": 0.08}]
t = RP.trace((0.5, 0.6), 90, e, "bounce", ASP, 2, path_u=99999)
check("反射型：正面撞敵人彈回來", 0.3 < t[1][1] < 0.5 and t[2][1] > 0.6, t)
check("貫通型：穿過敵人", RP.trace((0.5, 0.6), 90, e, "pierce", ASP, 1, path_u=99999)[1][1] < 0.15)
for kind in ("pierce", "bounce", ""):
    g = RP.plan((0.2, 0.6), [(0.8, 0.6)], e, kind, ASP)
    check(f"球型「{kind}」：最多 3 個方向，彼此差至少 12 度，會碰到敵人", 1 <= len(g) <= 3 and g[0]["reach"] > 0.6 and g[0]["hits"] >= 1
          and all(abs((a["deg"] - b["deg"] + 180) % 360 - 180) >= 12 for i, a in enumerate(g) for b in g[:i]), g)
check("同一個盤面算兩次，結果一樣", RP.plan((0.2, 0.6), [], e, "pierce", ASP) == RP.plan((0.2, 0.6), [], e, "pierce", ASP))
check("沒有敵人：不給路線", RP.plan((0.2, 0.6), [(0.8, 0.6)], [], "pierce", ASP) == [])
# 卡點：反射型的球、敵人離上牆只有一點縫，從旁邊出手
g = RP.plan((0.08, 0.16), [], [{"x": 0.5, "y": 0.245, "r": 0.0733}], "bounce", ASP, "enemy", path_u=4500)
check("敵人和上牆之間的縫：球滾得夠遠時，反射型會選進縫來回撞（同一隻 3 次以上）", g[0]["best_hits"] >= 3, g)
many = [{"x": x, "y": 0.35, "r": 0.07} for x in (0.2, 0.4, 0.6, 0.8)]
g = RP.plan((0.07, 0.35), [], many, "pierce", ASP, "enemy")
check("敵人排成一橫排、自己在最左邊：貫通型橫著打", min(g[0]["deg"] % 180, 180 - g[0]["deg"] % 180) < 12 and g[0]["hits"] >= 4, g)
ally = [(0.5, 0.66)]
a = RP.plan((0.2, 0.6), ally, e, "pierce", ASP, "ally")[0]
b = RP.plan((0.2, 0.6), ally, e, "pierce", ASP, "enemy")[0]
check("打法重點：撞隊友那種經過的隊友比較多，打敵人那種碰敵人比較多", a["allies"] > b["allies"] and b["hits"] >= a["hits"], (a, b))
g = RP.plan((0.2, 0.6), [], [{"x": 0.2, "y": 0.3, "r": 0.08}, {"x": 0.8, "y": 0.4, "r": 0.16, "boss": True}], "pierce", ASP, "enemy")
check("BOSS 的分數比小怪高：會打 BOSS", g[0]["boss"] >= 1, g)
check("日誌文字", "預計碰敵人" in RP.describe(g[0]) and "BOSS" in RP.describe(g[0]), RP.describe(g[0]))

# ---------- 真實飛行路線（每秒 30 張，2026-12-01 羅亞）：撞牆、貫通、撞敵人 ----------
import numpy as np  # noqa: E402
sys.path.insert(0, os.path.join(ROOT, "tools"))
import tempfile as _tf  # noqa: E402
os.environ.setdefault("MS_SHOTS_DIR", _tf.mkdtemp(prefix="ms_shots_"))   # 不寫進真正的 shots.jsonl／runs.jsonl
import bounce_stats as BS  # noqa: E402
ANG = lambda a: (a + 180) % 360 - 180
films = {d["id"]: d for d in json.load(open(os.path.join(ROOT, "tools", "fixtures", "route_film", "roa_1201.json"), encoding="utf-8"))}
turns_ = {i: BS.turns(BS.segments(d["pts"])) for i, d in films.items()}
wall_err = []
for ts_ in turns_.values():
    for t_ in ts_:
        w_ = BS.wall(t_["at"])
        if w_ and min(t_["n"]) >= 4:
            a_, b_ = BS.deg(t_["d1"]), BS.deg(t_["d2"])
            wall_err.append(abs(ANG(b_ - (180 - a_ if w_ in "左右" else -a_))))
check(f"撞牆：{len(wall_err)} 次（前後都至少 4 個點）反射角和鏡射最多差 {max(wall_err):.1f}°", len(wall_err) >= 9 and max(wall_err) <= 1.5, wall_err)
wall_pos = {}
for i_, ts_ in turns_.items():
    for t_ in ts_:
        w_, a_, b_ = BS.wall(t_["at"]), BS.deg(t_["d1"]), BS.deg(t_["d2"])
        if w_ and min(t_["n"]) >= 3 and abs(ANG(b_ - (180 - a_ if w_ in "左右" else -a_))) <= 2:
            want_ = RP.bounds(ASP)["左右上下".index(w_)]
            wall_pos.setdefault(w_, []).append(float(t_["at"][0] if w_ in "左右" else t_["at"][1]) - want_)
worst_ = max(abs(x) for v in wall_pos.values() for x in v)
lr_ = [x for w_ in "左右" for x in wall_pos.get(w_, [])]
check(f"{sum(map(len, wall_pos.values()))} 次撞牆四面都有，位置最多差 {worst_:.1f} px；左右牆（含沒有球號的 A01，修正前差 7 px）最多差 {max(map(abs, lr_)):.1f} px", set(wall_pos) == set("左右上下") and worst_ <= 5 and max(map(abs, lr_)) <= 1.5 and len(lr_) >= 5, wall_pos)
gs_ = json.load(open(os.path.join(ROOT, "tools", "fixtures", "route_film", "roa_gate_1201.json"), encoding="utf-8"))
check("測試用的球路都是修正過球號位置的", all(d.get("lab") == L.LAB for d in films.values()) and gs_.get("lab") == L.LAB)
old_ = {"me": 3, "src": {"1": "球號", "2": "文字", "3": "球圖"}, "balls": {"1": [0.5, 0.5], "2": [0.4, 0.4], "3": [0.96, 0.3]}, "seen": {"3": [0.96, 0.3, 1.2, "iphone7"]},
        "after": {"turn": 4, "balls": {"3": [0.2, 0.3, 1.0, "iphone7"]}}, "end": None, "mid": [[1.0, 0.4, 0.5]]}
keep_ = json.dumps(old_, sort_keys=True)
fx2 = L.fixed(old_)
d3_ = V.LABEL_DX[3] / 750
check("舊紀錄：球號和球圖的位置補上左右偏差，文字的不補；不改原本的資料", json.dumps(old_, sort_keys=True) == keep_ and fx2["lab"] == L.LAB and fx2["balls"]["2"][0] == 0.4
      and all(abs(a - b) < 1e-9 for a, b in ((fx2["balls"]["3"][0], 0.96 + d3_), (fx2["balls"]["1"][0], 0.5 + V.LABEL_DX[1] / 750), (fx2["seen"]["3"][0], 0.96 + d3_),
                                             (fx2["after"]["balls"]["3"][0], 0.2 + d3_), (fx2["mid"][0][1], 0.4 + d3_))) and fx2["seen"]["3"][1:] == [0.3, 1.2, "iphone7"], fx2)
check("新紀錄、沒有記來源的：不動；補過的不會再補一次", L.fixed(fx2) is fx2 and all(L.fixed(x) is x for x in (dict(old_, lab=1), {"me": 3, "balls": {}})))
import ball_tracker as BT2  # noqa: E402
op_ = [V.ball_x(n, BT2.OPEN_X[n - 1]) for n in (1, 2, 3, 4)]
check("開場的四個位置（62 場都一樣，沒拿來量偏差）：補上之後是等距的 0.2、0.4、0.6、0.8，差 1 px 內", all(abs(x - 0.2 * n) * 750 < 1 for n, x in enumerate(op_, 1)), op_)
import battle_eyes as BE2  # noqa: E402
ey_ = BE2.Eyes("iphone7", FULL)
for k_, src_ in enumerate(("球號", "球圖", "部分球圖", "文字", "放大文字", "玩家編號")):
    ey_.add(3, 0.5, 0.5, 10.0 + k_, src_)
    want_ = 0.5 + (d3_ if src_ in V.DX_SRC else 0)
    check(f"記下位置：{src_}{'補上左右偏差' if src_ in V.DX_SRC else '不補'}", abs(ey_.pos[3][0] - want_) < 1e-9, ey_.pos[3])
import tempfile as _tf2  # noqa: E402
import film_frames as FF2  # noqa: E402
with _tf2.TemporaryDirectory() as td2:
    json.dump({"pts": [], "quality": {"bad": ""}}, open(os.path.join(td2, "a.json"), "w"))
    json.dump({"lab": L.LAB, "pts": [], "quality": {"bad": ""}}, open(os.path.join(td2, "b.json"), "w"))
    check("修正之前追的球路不能拿來分析，要重追", "重跑" in FF2.read(os.path.join(td2, "a.json"))["quality"]["bad"] and FF2.read(os.path.join(td2, "b.json"))["quality"]["bad"] == "")


def straight(d, lo, hi):
    """第 lo～hi 張的點（含撞到敵人停頓的），離一條直線最多幾 px、經過幾隻敵人（球心離敵人中心 60 px 內）、方向。"""
    pts_ = np.array([p[2:4] for p in d["pts"] if lo <= p[0] <= hi], float)
    c_ = pts_.mean(0)
    v_ = np.linalg.svd(pts_ - c_)[2][0]
    v_ = v_ if (pts_[-1] - pts_[0]) @ v_ > 0 else -v_
    off = np.abs((pts_ - c_) @ np.array([-v_[1], v_[0]])).max()
    n_ = sum(abs((np.array([x * 750, y * 1334]) - c_) @ np.array([-v_[1], v_[0]])) < 60 for x, y, _ in d["enemies"])
    return float(off), n_, BS.deg(v_)


off, n_, dg = straight(films["20261201-165534_001"], 33, 56) if "20261201-165534_001" in films else straight(films[next(i for i in films if i.endswith("_001") and films[i]["deg"] == 50.0)], 33, 56)
check(f"貫通型（A28 第 1 顆）穿過 {n_} 隻敵人還是直線：最多偏 {off:.1f} px，方向 {dg:.1f}°（拉 50°）", off < 8 and n_ >= 2 and abs(ANG(dg - 50)) < 1.5)
side = []
for k_ in ((89, 426), (98, 619), (106, 422)):
    d_ = next(i for i in films if films[i]["deg"] == 69.0)
    t_ = next(t for t in turns_[d_] if abs(t["f"][0] - k_[0]) <= 1 and abs(t["at"][0] - k_[1]) < 10)
    side.append(abs(ANG(BS.deg(t_["d2"]) - (180 - BS.deg(t_["d1"])))))
check(f"反射型（A28 第 3 顆）在 BOSS 和小怪之間來回 3 次，都像撞直立的牆（差 {max(side):.1f}° 以內）", max(side) <= 1.5, side)
# 用現在的模型重播其中一次：小怪左側面（圓形算法會差 80°）
foe = {"x": 703 / 750, "y": 770 / 1334, "r": 56 / 750}
tr = [RP.to_u(x, y, ASP) for x, y in RP.trace((520 / 750, 680 / 1334), 349.2, [foe], "bounce", ASP, 2, path_u=99999)]
out_ = math.degrees(math.atan2(-(tr[2][1] - tr[1][1]), tr[2][0] - tr[1][0]))
check("模型：撞小怪側面往回彈（實測 189.9°），碰撞位置的 x 和 619 差 12 px 內（實測 619～625，看前後用哪幾點；小怪的框還不準）", abs(ANG(out_ - 189.9)) < 2 and abs(tr[1][0] - 619) < 12, (tr, out_))

foe = {"x": 509 / 750, "y": 509 / 1334, "r": 56 / 750}
tr = [RP.to_u(x, y, ASP) for x, y in RP.trace((505 / 750, 680 / 1334), 100.2, [foe], "bounce", ASP, 2, path_u=99999)]
out_ = math.degrees(math.atan2(-(tr[2][1] - tr[1][1]), tr[2][0] - tr[1][0]))
check("模型：撞小怪底面往下彈（實測 260.1°，圓形差 29°），碰撞位置的 y 差 5 px 內（實測 585）", abs(ANG(out_ - 260.1)) < 2 and abs(tr[1][1] - 585) < 5, (tr, out_))

# 圓角矩形：和一小步一小步走的結果一樣（側面、角落、擦邊、從旁邊過）
rng_ = np.random.default_rng(3)
wrong = []
for _ in range(400):
    h_ = rng_.uniform(10, 120, 2)
    while True:
        p_ = rng_.uniform(-400, 400, 2)
        if RP._gap(p_, h_) > 1:
            break
    th_ = rng_.uniform(0, 2 * math.pi)
    v_ = np.array([math.cos(th_), math.sin(th_)])
    if rng_.random() < 0.2:
        v_ = np.array([(1.0, 0.0), (-1.0, 0.0), (0.0, 1.0), (0.0, -1.0)][rng_.integers(4)])
    t_ = float(RP._enter(p_, v_, h_))
    s_ = np.arange(0, 1300, 0.25)
    g_ = RP._gap(p_ + s_[:, None] * v_, h_)
    hit_ = np.nonzero(g_ <= 0)[0]
    want_ = float(s_[hit_[0]]) if len(hit_) else math.inf
    if not (t_ == want_ or abs(t_ - want_) <= 0.5 or (want_ == math.inf and g_.min() < 0.05) or (t_ == math.inf and g_.min() > -0.05)):
        wrong.append((p_, v_, h_, t_, want_))
check("圓角矩形的碰撞距離和逐步走的結果一樣（400 組）", not wrong, wrong[:2])
got_ = RP._simulate((375.0, 1000.0 * 0.6), np.array([90.0]), 2, [(375.0, 300.0, 45.0, 56.0)], "bounce", (-9e3, 9e3, -9e3, 9e3), 400.0,
                    np.random.default_rng(1), dict(deg=0, pos=0, r=0), [])
check("模擬和畫線用同一個碰撞範圍：正面撞上就直直彈回", abs(got_[3][0] - (300 - 56 - RP.BALL_R)) < 0.01 and got_[0][0][0] == 1 and abs(got_[2][0][0] - 375) < 0.01, got_)

# ---------- 地形：方塊、傳送洞、弱點板 ----------
import terrain as TR  # noqa: E402
tf = lambda n: V.load(os.path.join(ROOT, "tools", "fixtures", "terrain", n), FULL)
near_ = lambda got, want: len(got) == len(want) and all(any(math.hypot(g["x"] - x, g["y"] - y) < 12 for g in got) for x, y in want)
ld = TR.find(tf("a01_b5.jpg"))
check("真實盤面：2 個方塊、3 個看得到的傳送洞、4 塊亮的弱點板（第 4 個洞被球蓋住，漏掉）", near_(ld["blocks"], [(375, 385), (375, 479)])
      and near_(ld["holes"], [(621, 452), (315, 615), (433, 615)]) and near_(ld["panels"], [(270, 260), (481, 260), (129, 777), (621, 777)])
      and all(q["lit"] for q in ld["panels"]), ld)
gp = TR.find(tf("panel_grey.jpg"))["panels"]
check("踩過的弱點板（灰色）認得出來", any(not q["lit"] for q in gp) and any(abs(q["x"] - 678) < 12 and not q["lit"] for q in gp), gp)
km = TR.find(V.load(os.path.join(BO, "kemono_boss2.jpg"), FULL))
check("沒有這些地形的關卡：一個都不會認成", not km["blocks"] and not km["holes"] and not km["panels"], km)
blk = {"blocks": [{"x": 375.0, "y": 600.0}]}
t1 = [RP.to_u(*q, ASP) for q in RP.trace((375 / 750, 800 / 1334), 90, [], "pierce", ASP, 2, path_u=9999, land=blk)]
check("方塊：貫通型也會彈開", abs(t1[1][1] - (600 + TR.BLOCK_H + RP.BALL_R)) < 1 and t1[2][1] > 900, t1)
t2 = RP.trace((375 / 750, 800 / 1334), 90, [], "pierce", ASP, 1, path_u=9999, land=blk, skills=("block",))
check("有反方塊就穿過去", abs(t2[1][1] - RP.FIELD[2]) < 1e-3, t2)
hol = {"holes": [{"x": 375.0, "y": 600.0}]}
t3 = [RP.to_u(*q, ASP) for q in RP.trace((375 / 750, 800 / 1334), 90, [], "pierce", ASP, 5, path_u=9999, land=hol)]
check("沒有反傳送：路線到洞口為止", len(t3) == 2 and abs(t3[1][1] - (600 + TR.HOLE_R)) < 1, t3)
check("有反傳送：穿過洞", len(RP.trace((375 / 750, 800 / 1334), 90, [], "pierce", ASP, 5, path_u=9999, land=hol, skills=("warp",))) > 2)
foe_ = [{"x": 0.5, "y": 0.25, "r": 56 / 750}]
g_ = lambda d, **k: RP._simulate((375.0, 800.0), np.array([d]), 4, [RP.box_of(foe_[0], ASP)], "pierce", RP.bounds(ASP), 700.0, np.random.default_rng(1),
                                 dict(deg=0, pos=0, r=0), [], **k)
bl_, ho_, pa_ = RP.land_of({"blocks": blk["blocks"], "holes": hol["holes"], "panels": [{"x": 375.0, "y": 600.0, "lit": True}, {"x": 100.0, "y": 600.0, "lit": False}]})
check("灰色的弱點板不算", len(pa_) == 1, pa_)
check("模擬：方塊、洞擋住就打不到後面的敵人", g_(90.0)[0].sum() > 0 and g_(90.0, blocks=bl_)[0].sum() == 0 and g_(90.0, holes=ho_)[0].sum() == 0)
w0, w1 = g_(90.0, panels=[(100.0, 900.0, 46.0)])[6].sum(), g_(90.0, panels=pa_)[6].sum()
check("模擬：先踩板再打，比沒踩板值錢；沒有弱點板時和原來一樣", 0 < w0 < w1 and g_(90.0)[6].sum() == g_(90.0)[0].sum(), (w0, w1))
best_ = RP.plan((0.2, 0.62), [], foe_, "pierce", ASP, "enemy", land={"holes": [{"x": 375.0 * .75, "y": 600.0}]})
check("選路線帶地形也不會出錯", best_ and math.isfinite(best_[0]["score"]), best_)

# ---------- 羅亞：BOSS、固定地形、影片工具 ----------
import bounce_stats as BS  # noqa: E402
import compare_film as CF  # noqa: E402
import tempfile  # noqa: E402
import enemy_contacts as EC  # noqa: E402
for name, want, board in (("roa_left", "left", "BOSS 在左下"), ("roa_top", "top", "BOSS 在上"), ("roa_bottom", "bottom", "兩隻龍在上、BOSS 在下"),
                          ("roa_house", None, "中頭目和房子"), ("roa_two_rows", None, "兩隻龍和兩排方塊")):
    im_ = tf(name + ".jpg")
    b_ = V.find_boss(im_, "roa")
    g0, g1 = TR.find(im_), TR.complete(TR.find(im_), "roa")
    check(f"羅亞 {name}：BOSS → {want}、盤面 → {board}", (b_["name"] if b_ else None) == want and g1.get("board") == board, (b_, g1.get("board")))
    check(f"羅亞 {name}：補上的不會重複，洞剛好 4 個", len(g1["holes"]) == 4 and len(g1["blocks"]) >= len(g0["blocks"])
          and all(math.hypot(a["x"] - b["x"], a["y"] - b["y"]) > 60 for i, a in enumerate(g1["blocks"]) for b in g1["blocks"][:i]), g1)
check("中頭目和房子：補上三塊方塊", len(TR.complete(TR.find(tf("roa_house.jpg")), "roa")["blocks"]) == 3)
check("別關的畫面認不出羅亞的 BOSS", V.find_boss(V.load(os.path.join(BO, "kemono_boss2.jpg"), FULL), "roa") is None)
bt = [x for x in V.targets(os.path.join(ROOT, "tools", "fixtures", "terrain", "roa_left.jpg"), FULL, "roa") if x.get("boss")]
check("羅亞 targets 有 BOSS，也能存成 JSON", len(bt) == 1 and json.loads(json.dumps(bt)) == bt, bt)
b1, b2 = RP.box_of(bt[0], ASP), RP.box_of(dict(bt[0], y=bt[0]["y"] + 0.01), ASP)
check("量過的 BOSS：框用平常的位置，不跟著這一張晃到哪裡跑", b1 == b2 and abs(b1[0] - 270) < 1 and abs(b1[1] - 695) < 2 and b1[2:] == (108.5, 105.0), (b1, b2))
kb = next(x for x in V.targets(os.path.join(BO, "kemono_boss2.jpg"), FULL, "kemono") if x.get("boss"))
check("沒量過的 BOSS：照舊", "hit" not in kb and RP.box_of(kb, ASP)[2] == kb["r"] * RP.W * RP.BOX[0], kb)
full_ = {"holes": [{"x": x, "y": y, "v": 1.0} for x, y in ((176, 780), (504, 686), (504, 428))], "blocks": [], "panels": []}
check("3 個洞對上就補", len(TR.complete(full_, "roa")["blocks"]) == 2 and len(TR.complete(full_, "roa")["holes"]) == 4)
check("原本的地形不會被改到", len(full_["holes"]) == 3 and full_["blocks"] == [] and "board" not in full_)
check("只有 2 個洞：不補", "board" not in TR.complete(dict(full_, holes=full_["holes"][:2]), "roa"))
check("有一個洞對不上：不補", "board" not in TR.complete(dict(full_, holes=full_["holes"] + [{"x": 300.0, "y": 300.0}]), "roa"))
check("沒有記地形的關卡：原樣回去", TR.complete(full_, "kemono") is full_ and TR.complete(full_, "") is full_ and TR.complete(full_, "../roa") is not None)
pt_ = lambda i, x, y: [i, i / 30, x, y, 0.9]
tk_ = lambda *ps, **k: dict({"pts": list(ps)}, **k)
check("錄影開頭球不在起點、或一張都看不到：不比", CF.in_start(tk_(pt_(0, 100, 100), pt_(3, 110, 100)), (100, 100))
      and not CF.in_start(tk_(pt_(0, 143, 219)), (641, 307)) and not CF.in_start(tk_(pt_(6, 100, 100), ts0=0.0), (100, 100)))
hs_ = [{"x": 434, "y": 780}, {"x": 692, "y": 206}]
still = [pt_(0, 440, 900)] + [pt_(i, 441, 782) for i in range(3, 12)]
check("停在洞裡、下一次從另一個洞出來＝被吸住", CF.sucked(still + [pt_(30, 697, 206)], hs_) == (1, []))
check("停在洞旁邊、從旁邊走掉：不是被吸住，列成不明", CF.sucked(still + [pt_(12, 500, 730), pt_(13, 560, 680)], hs_) == (None, [3]))
check("停在洞裡就再也看不到：沒有證據，列成不明", CF.sucked(still, hs_) == (None, [3]))
check("只看到一張在洞旁邊，之後看不到，再從另一個洞出現：停多久沒有畫面，不算", CF.sucked([pt_(0, 440, 900), pt_(3, 441, 782), pt_(30, 697, 206)], hs_)[0] is None)
check("穿過洞、沒有洞：都不是", CF.sucked([pt_(i, 434, 1000 - 60 * i) for i in range(12)], hs_) == (None, []) and CF.sucked(still, []) == (None, []))
fx_ = lambda tail: next(d["pts"] for i, d in films.items() if i.endswith(tail))
for tail, board, want in (("165521_003", "兩隻龍和兩排方塊", 45), ("165521_007", "BOSS 在左下", 53), ("164835_007", "BOSS 在左下", None),
                          ("164835_003", "中頭目和房子", None), ("165521_006", "BOSS 在上", None)):
    ho2 = [{"x": x, "y": y} for x, y in next(b for b in json.load(open(os.path.join(ROOT, "assets", "terrain", "roa.json"), encoding="utf-8"))["boards"]
                                          if b["name"] == board)["holes"]]
    pp = [p for p in fx_(tail) if p[0] > 5]
    k1, _m = CF.sucked(pp, ho2)
    check(f"真實影片 {tail}：" + (f"第 {want} 張附近被洞吸住" if want else "停在洞旁邊不會當成被吸住"), (k1 is None) if want is None else (k1 is not None and abs(pp[k1][0] - want) <= 3), k1)

up_ = [pt_(i, 100 + 10 * i, 500 - 40 * i) for i in range(4)]
check("轉彎旁邊已經彈開的那一點不算進前一段；本來就在線上的不會被拿掉", BS.trim(up_ + [pt_(4, 130, 345)], True) == up_ and BS.trim(up_, True) == up_
      and BS.trim([pt_(9, 60, 560)] + up_, False) == up_)
mi_ = []
dn_ = [pt_(i, 100 + 10 * (i - 5), 340 + 40 * (i - 5)) for i in range(5, 9)]
hd_ = [pt_(i, 130 - 10 * (i - 4), 380 + 40 * (i - 5)) for i in range(5, 9)]
BS.turns([up_, hd_], mi_)
check("正面彈回：不會消失，列在沒有量的裡面", len(mi_) == 1 and "正面彈回" in mi_[0]["why"], mi_)
mi_ = []
check("中間看不清楚：不會消失，列在沒有量的裡面", BS.turns([up_, [pt_(i + 20, *p[2:4]) for i, p in enumerate(dn_)]], mi_) == [] and "看不清楚" in mi_[0]["why"], mi_)
tr_ = BS.turns([up_, dn_])
check("一般轉彎：另外帶沒有拿掉點的位置，快要平行的會標出來", len(tr_) == 1 and tr_[0]["raw"]["at"] is not None and tr_[0]["cut"] == (0, 0)
      and tr_[0]["shaky"] > 1, tr_)
m16 = next(i for i in films if i.endswith("165521_006"))
c16 = next(t for t in turns_[m16] if abs(t["f"][0] - 75) <= 1)
n16 = BS.deg(c16["d2"] - c16["d1"])
ang16, gap16 = EC.normal(c16["raw"]["at"], (293.0, 698.0, TR.BLOCK_H, TR.BLOCK_H))
check(f"已知不合（方塊角落）：165521_006 第 75 張實測面向 {n16:.0f}°，圓角模型 {ang16:.0f}°、離框 {gap16:.0f} px（原因還不知道，修好時要改這條）",
      abs(ANG(n16 - 180)) < 2 and abs(ANG(ang16 - 180)) > 10, (n16, ang16, gap16))
import film_frames as FF  # noqa: E402
import freeze_eval as FZ  # noqa: E402
f30, f60 = [[i, i / 30, 100 + 20 * i, 800 - 40 * i, .9] for i in range(8)], [[i, i / 60, 100 + 10 * i, 800 - 20 * i, .9] for i in range(16)]
check("每秒 30 張和 60 張：同一條直線都切成一段；60 張的點全部留下", len(BS.segments(f60)) == len(BS.segments(f30)) == 1 and len(BS.thin(f60)) == 16)
hole_ = f60[:8] + [[i, t + 0.15, x, y, c] for i, t, x, y, c in f60[8:]]
check("錄影卡住 0.15 秒（影格編號連續）：直線會斷開；再久一點就列成看不清楚", len(BS.segments(hole_)) == 2 and FF.far(hole_[7], hole_[8], 3))
mi_ = []
BS.turns(BS.segments(f60[:8] + [[i, t + 0.3, 600 - x, y, c] for i, t, x, y, c in f60[8:]]), mi_)
check("卡住期間可能轉過彎：不會算成一次量得到的轉彎", any("看不清楚" in m["why"] for m in mi_), mi_)
slow = [[i, i / 60, 300 + 3 * i, 600 + (i % 2), .9] for i in range(60)]
check("慢球（180 u/s）：當成看不清楚，不會有直線和假轉彎", BS.segments(slow) == [])


def fly(fps, speed, noise, seed, grid=0):
    """已知答案：球在場地裡直線飛、碰牆鏡射，加上追蹤誤差。回 (撞牆量到幾次, 假的轉彎幾次)。"""
    g, (x0, x1, y0, y1), real, fake = np.random.default_rng(seed), BS.BOX, 0, 0
    fold = lambda v, lo, hi: lo + min((v - lo) % (2 * (hi - lo)), 2 * (hi - lo) - (v - lo) % (2 * (hi - lo)))
    for k_ in range(12):
        an = math.radians(25 + 27.4 * k_)
        ps = [[i, i / fps, *(fold(c + speed * i / fps * m, lo, hi) + g.normal(0, noise) for c, m, lo, hi in
                             ((300, math.cos(an), x0, x1), (600, -math.sin(an), y0, y1))), .9] for i in range(int(fps * 3))]
        ps = [[p[0], p[1], *(round(v / grid) * grid if grid else v for v in p[2:4]), .9] for p in ps]
        for t in BS.turns(BS.segments(ps)):
            real, fake = real + bool(BS.wall(t["at"], 25)), fake + (not BS.wall(t["at"], 25))
    return real, fake


for nm_, nz_, gr_ in (("球號", 0.7, 0), ("球身 2 px 一格", 1.2, 2)):
    (r3, k3), (r6, k6) = fly(30, 500, nz_, 1, gr_), fly(60, 500, nz_, 1, gr_)
    check(f"慢球 500 u/s（{nm_}）：60 張的假轉彎不會暴增（30 張 {k3}、60 張 {k6}）", k6 <= k3 + 8 and r6 >= r3 - 6, (r3, k3, r6, k6))
(r3, _k), (r6, _k) = fly(30, 3400, 0.7, 2), fly(60, 3400, 0.7, 2)
check(f"快球 3400 u/s：60 張量到的撞牆比較多（{r3} → {r6}）", r6 > r3)
tq = lambda d: FF.quality(np.cumsum([0.0] + list(d)))
check("錄影時間：正常、卡住會寫出來；往回跳、斷很久、太短都不能用", not tq([1 / 60] * 200)["bad"] and tq([1 / 60] * 100 + [0.2] + [1 / 60] * 100)["stall"] == 1
      and not tq([1 / 60] * 100 + [0.2] + [1 / 60] * 100)["bad"] and all(tq(d)["bad"] for d in ([1 / 60] * 90 + [-3.0] + [1 / 60] * 90, [1 / 60] * 90 + [3.0] + [1 / 60] * 90, [1 / 60] * 9)))
tk60 = {"ts0": 0.5, "pts": [[i, 0.5 + i / 60, 0, 0, 1] for i in range(480)]}
tk30 = {"pts": [[i, 0.5 + i / 30, 0, 0, 1] for i in range(240)]}
check("只看某一段時間：30 張和 60 張是同樣的秒數", all(abs(FF.between(tk30, 5, 190)[k][1] - FF.between(tk60, 5, 190)[k][1]) < 0.03 for k in (0, -1)), [FF.between(t, 5, 190)[k][1] for t in (tk30, tk60) for k in (0, -1)])
check("沒有路線的錄影：不會出錯", FF.between({"pts": []}, 5, 190) == [] and not CF.in_start({"pts": []}, (0, 0)))

check("固定規則：檔案改過、多了、少了都抓得到；要看的檔案都在", FZ.changed({"a": "1", "b": "2"}, {"a": "1", "b": "3", "c": "4"}) == ["b", "c"]
      and not FZ.changed(FZ.hashes(), FZ.hashes()) and "沒有這個檔" not in FZ.hashes().values())
R_ = lambda run, n, me=3, **k: dict({"run": run, "dev": "iphone7", "stage": "roa", "n": n, "me": me}, **k)
al_ = FZ.after([R_("20261201-100000", 1), R_("20261201-120000", 1, 1), R_("20261201-120000", 2, film="a_film.raw"), R_("20261201-120000", 3, film_want=True, film_err="磁碟滿了"),
                R_("20261201-130000", 1), dict(R_("20261201-130000", 2), dev="iphone8"), dict(R_("20261201-140000", 1), stage="maou")], "20261201-110000")
check("驗證組：固定之後的每一場、每一發都在，沒錄到的也在；別台、別關不算", {k: [x["n"] for x in v] for k, v in al_.items()} == {"20261201-120000": [1, 2, 3], "20261201-130000": [1]})
okq = lambda f: {"quality": {"bad": "", "secs": 7.98, "fps": 60.0}}
kd = [FZ.kind_of(x, lambda f: f.endswith(".raw")) for x in al_["20261201-120000"] + al_["20261201-130000"]]
check("每一發都寫出錄影怎麼了；該錄卻沒錄、原始錄影不見會讓整組作廢", [k for k, _ in kd] == ["別顆", "還沒追", "失敗", "作廢"] and "磁碟滿了" in kd[2][1] and kd[3][1] == "應該錄卻沒有錄"
      and FZ.kind_of(R_("x", 1, film="a.raw"), lambda f: False) == ("作廢", "原始錄影不見了") and FZ.kind_of(R_("x", 1, film="a.raw"), lambda f: True, okq) == ("好", ""), kd)
check("收完之後：原始錄影被清掉但路線沒變不算改過；路線變了、紀錄變了照樣算",
      FZ.changed({"k:a.raw": "1", "k:a.track.json": "2", "k": "3"}, {"k:a.raw": "沒有這個檔", "k:a.track.json": "2", "k": "3"}) == []
      and FZ.changed({"k:a.raw": "1", "k:a.track.json": "2"}, {"k:a.raw": "沒有這個檔", "k:a.track.json": "9"}) == ["k:a.raw", "k:a.track.json"]
      and FZ.changed({"k:a.raw": "1", "k:a.track.json": "2"}, {"k:a.raw": "5", "k:a.track.json": "2"}) == ["k:a.raw"]
      and FZ.changed({"k:a.raw": "1"}, {"k:a.raw": "沒有這個檔"}) == ["k:a.raw"])
check("原始錄影清掉了但路線已經追好 → 照樣算", FZ.kind_of(R_("x", 1, film="a.raw"), lambda f: f.endswith(".track.json"), okq) == ("好", ""))
qk = lambda **k: FZ.kind_of(R_("x", 1, film="a.raw"), lambda f: True, lambda f: {"quality": dict({"bad": "", "secs": 7.98, "fps": 60.0}, **k)})[0]
check("錄影太短、張數太少、壞掉、沒有品質資料：都算失敗；剛好到標準就可以", qk(secs=6.4, fps=50.0) == "好" and [qk(secs=6.39), qk(fps=49.9), qk(bad="不到 30 張"), qk(fps=30.0)] == ["失敗"] * 4
      and FZ.kind_of(R_("x", 1, film="a.raw"), lambda f: True, lambda f: {})[0] == "失敗")
M_ = lambda ev, run="20261201-120000", **k: {**{"ev": ev, "run": run, "dev": "iphone7", "stage": "roa"},
                                            **({"mode": "auto", "aim": "ally", "party": 1} if ev == "start" else {"result": "過關"}), **k}
G_ = lambda *ns, **k: {"20261201-120000": [R_("20261201-120000", n, 3 if n == 3 else 1, before_jpg="b.jpg", **(dict(film="a.raw") if n == 3 else {})) for n in ns]}
pb = lambda runs, marks, card=True, has=True: FZ.problems(runs, marks, lambda p: card, lambda p: has)
se = [M_("start"), M_("end", n=3)]
check("一切正常：沒有問題", pb(G_(1, 2, 3), se) == [])
for nm_, args_, word in (("少了中間一發", (G_(1, 3), [M_("start"), M_("end", n=2)]), "不連續"), ("最後一發沒寫進去", (G_(1, 2), se), "紀錄只有 2 發"),
                         ("同一發記了兩次", (G_(1, 2, 2), se), "不連續"), ("當掉：有開始沒有結束", (G_(1, 2, 3), se[:1]), "沒有結束"),
                         ("當掉而且一發都沒打", ({}, se[:1]), "沒有結束"), ("沒有開始", (G_(1, 2, 3), se[1:]), "沒有開始"), ("整場的紀錄都不見", ({}, se), "紀錄只有 0 發"),
                         ("開始記了兩次", (G_(1, 2, 3), se + se[:1]), "記了兩次"), ("換了隊伍、卡面認不出來", (G_(1, 2, 3), se, False), "不是固定的那一張"),
                         ("截圖不見了", (G_(1, 2, 3), se, True, False), "沒有出手前的截圖")):
    check(f"整組作廢：{nm_}", any(word in p for p in pb(*args_)), pb(*args_))
for nm_, ms_, word in (("半自動", [M_("start", mode="semi"), se[1]], "不是單人自動"), ("連線", [M_("start", mode="coop", party=2), se[1]], "不是單人自動"),
                       ("換打法", [M_("start", aim="route"), se[1]], "不是單人自動"), ("舊紀錄沒寫模式", [M_("start", mode=None), se[1]], "不是單人自動"),
                       ("中途停止", [se[0], M_("end", n=3, result="沒有打完")], "沒有打完"), ("結束沒寫結果", [se[0], M_("end", n=3, result=None)], "沒有打完")):
    check(f"整組作廢：{nm_}", any(word in p for p in pb(G_(1, 2, 3), ms_)), pb(G_(1, 2, 3), ms_))
check("打輸也算打完（不能只收過關的）", pb(G_(1, 2, 3), [se[0], M_("end", n=3, result="打輸")]) == [])
ls_ = lambda d: ["20261201-120000_001_before.jpg", "20261201-120000_003_film.raw", "20261201-090000_001_before.jpg", "x.png"] if d.endswith("iphone7") else []
rw_ = [R_("20261201-120000", n) for n in (1, 3)]
check("有檔案沒紀錄：固定之後的都要對得到；固定之前的、別的檔名不管", FZ.orphans("20261201-100000", rw_, se, ls_) == []
      and any("第 3 發" in p for p in FZ.orphans("20261201-100000", rw_[:1], se, ls_)) and any("場次紀錄裡卻沒有" in p for p in FZ.orphans("20261201-100000", rw_, [], ls_)),
      FZ.orphans("20261201-100000", rw_[:1], se, ls_))
sv_ = {"time": "20261202-080000"}
cl_ = dict(sv_, data={"a": "1"}, runs=["r"], marks=[])
check("save／close 的只追加紀錄：可以依序開很多組；只看最後一次 save：之後又固定過、同一組固定兩次、沒有紀錄、拿掉收的資料、改了收的資料、收兩次都抓得到",
      FZ.log_problems(sv_, [{"ev": "save", "time": sv_["time"]}]) == []
      and FZ.log_problems(cl_, [{"ev": "save", "time": sv_["time"]}, {"ev": "close", "sha": FZ.data_sha(cl_)}]) == []
      and FZ.log_problems(sv_, [{"ev": "save", "time": "20261201-000000"}, {"ev": "close", "sha": "舊組"}, {"ev": "save", "time": sv_["time"]}]) == []
      and FZ.log_problems(sv_, [{"ev": "save", "time": "20261201-000000"}, {"ev": "save", "time": sv_["time"]}]) == []
      and FZ.log_problems(sv_, [{"ev": "save", "time": sv_["time"]}, {"ev": "save", "time": "20261203-000000"}])
      and FZ.log_problems(sv_, [{"ev": "save", "time": sv_["time"]}, {"ev": "save", "time": sv_["time"]}])
      and FZ.log_problems(sv_, [])
      and FZ.log_problems(sv_, [{"ev": "save", "time": sv_["time"]}, {"ev": "close", "sha": FZ.data_sha(cl_)}])
      and FZ.log_problems(dict(cl_, data={"a": "2"}), [{"ev": "save", "time": sv_["time"]}, {"ev": "close", "sha": FZ.data_sha(cl_)}])
      and FZ.log_problems(cl_, [{"ev": "save", "time": sv_["time"]}, {"ev": "close", "sha": FZ.data_sha(cl_)}] * 2)
      and FZ.log_problems(cl_, [{"ev": "save", "time": sv_["time"]}]))
nofilm = G_(1, 2, 3)
nofilm["20261201-120000"][2].pop("film")
check("整組作廢：該錄卻沒有錄；錄影失敗（有寫原因）不會作廢，算失敗", any("應該錄卻沒有錄" in p for p in pb(nofilm, se))
      and pb({"20261201-120000": nofilm["20261201-120000"][:2] + [dict(nofilm["20261201-120000"][2], film_want=True, film_err="斷線")]}, se) == [])
ng = lambda *ns: {f"2026120{i + 1}-120000": [R_("x", k + 1, 3 if k < n else 1) for k in range(n + 2)] for i, n in enumerate(ns)}
check("什麼時候停：第 3 顆滿 30 次的那一場打完；沒滿、滿了又多打一場（就算沒輪到）都不行", FZ.SHOTS == 30 and FZ.enough(ng(10, 10, 11)) == (31, True)
      and FZ.enough(ng(10, 20)) == (30, True) and FZ.enough(ng(10, 10)) == (20, False)
      and FZ.enough(ng(10, 20, 2)) == (32, False) and FZ.enough(ng(10, 20, 0)) == (30, False) and FZ.enough({}) == (0, False))
tv = lambda n, a, b, c, far=8000.0, bend=20: {("規則", "bounce", "發"): n, ("規則", "bounce", "看"): far, ("規則", "bounce", "新"): a * far / 100, ("全部", "bounce", "看"): 100.0,
                                               ("全部", "bounce", "新"): b, ("全部", "bounce", "舊"): c, ("規則", "bounce", "彎"): bend}
vd = lambda t, n=30, f=6, q=0: FZ.verdict(t, n, f, q)[0]
check("標準由程式算：剛好到就過；發數、總路程、比例、失敗太多、沒有比舊引擎高、沒有資料都不過", vd(tv(10, 70.0, 30.0, 29.0)) and not vd(tv(9, 90.0, 30.0, 1.0))
      and not vd(tv(10, 69.9, 30.0, 1.0)) and not vd(tv(10, 90.0, 30.0, 30.0)) and not vd({}) and not vd(tv(10, 90.0, 30.0, 1.0, 7999.0))
      and not vd(tv(10, 90.0, 30.0, 1.0), 30, 7) and not vd(tv(10, 90.0, 30.0, 1.0), 29, 0))
check("太短的上限：很快結束最多 50%、和失敗合計最多 60%；轉彎不到 20 次不過", vd(tv(10, 90.0, 30.0, 1.0), 30, 3, 15) and not vd(tv(10, 90.0, 30.0, 1.0), 30, 0, 16)
      and not vd(tv(10, 90.0, 30.0, 1.0), 30, 4, 15) and not vd(tv(10, 90.0, 30.0, 1.0), 30, 7, 0) and not vd(tv(10, 90.0, 30.0, 1.0, bend=19), 30))
import compare_film as CF  # noqa: E402
check("數轉彎：直線 0 次、撞一次牆 1 次、抖動不算", CF.turns([(0, i * 10) for i in range(30)]) == 0
      and CF.turns([(i * 10, i * 10) for i in range(20)] + [(200 + i * 10, 200 - i * 10) for i in range(1, 20)]) == 1
      and CF.turns([(i * 10 + (i % 2) * 3, 0) for i in range(40)]) == 0)
with tempfile.TemporaryDirectory() as td_:
    _dir, L.DIR = L.DIR, td_
    with open(os.path.join(td_, L.FILE), "w") as g_:
        g_.write(json.dumps(R_("20261202-090000", 1)) + "\n" + '{"run": "20261202-0900')
    with open(os.path.join(td_, L.RUNS), "w") as g_:
        g_.write(json.dumps(M_("start", run="20261202-090000")) + "\n")
    try:
        ld_ = FZ.load("20261202-080000")
    finally:
        L.DIR = _dir
with tempfile.TemporaryDirectory() as td_:
    _dir, L.DIR = L.DIR, td_
    sr_ = dict(R_("20261202-090000", 1), sure=True, pulls=[[0, 10.0]], deg=10.0, seen={"3": [0.5, 0.5, 0]}, mid=[[1.0, 0.6, 0.4, "iphone7", 1.0]], after=None)
    with open(os.path.join(td_, L.FILE), "w") as g_:
        for x_ in (sr_, dict(sr_, lab=1), dict(sr_, n=2, src={"3": "球號"})):
            g_.write(json.dumps(x_) + "\n")
    try:
        _, sok_, sold_ = SR.load()
    finally:
        L.DIR = _dir
check("score_route：沒寫來源的舊紀錄不用（補不了左右偏差，不能和新的牆混用）；新的和補得了的照用", sold_ == 1 and len(sok_) == 2, (sold_, len(sok_)))
check("紀錄檔只寫了半行：標成紀錄損壞（寫出檔名和第幾行），不會當掉", any("紀錄損壞" in p and "shots.jsonl 第 2 行" in p for p in ld_[2]) and len(ld_[0]) == 1, ld_)
import tempfile  # noqa: E402
with tempfile.TemporaryDirectory() as td_:
    _dir, L.DIR = L.DIR, td_
    for nm_ in ("b.jpg", "a_film.raw", "a_film.track.json"):
        open(os.path.join(td_, nm_), "w").write(nm_)
    rs_ = {"r": [R_("r", 1, film="a_film.raw", before_jpg="b.jpg"), R_("r", 2, film_want=True)]}
    m0 = FZ.manifest(rs_)
    open(os.path.join(td_, "a_film.track.json"), "w").write("改過")
    m1 = FZ.manifest(rs_)
    os.remove(os.path.join(td_, "a_film.raw"))
    m2 = FZ.manifest({"r": [dict(rs_["r"][0], deg=5), rs_["r"][1]]})
    L.DIR = _dir
check("收完以後：路線重做過、原始錄影不見、紀錄改過都抓得到", len(m0) == 5 and FZ.changed(m0, m1) == ["r/iphone7/1:a_film.track.json"]
      and {"r/iphone7/1", "r/iphone7/1:a_film.raw"} <= set(FZ.changed(m0, m2)), (m0.keys(), FZ.changed(m0, m2)))
with tempfile.TemporaryDirectory() as td_:
    for nm_, body in (("empty", b""), ("short", b"abc"), ("zero", b"\0" * 64), ("huge", b"\xff" * 64)):
        open(os.path.join(td_, nm_ + ".raw"), "wb").write(body)
    open(os.path.join(td_, "empty.log"), "w").write("ssh: connect to host iphone7: timed out\n")
    ld = {nm_: FF.load(os.path.join(td_, nm_ + ".raw")) for nm_ in ("empty", "short", "zero", "huge")}
    check("錄影是空的或檔頭壞掉：當成 0 張，不會當掉；印得出背景錄影失敗的原因", all(v[2] == 0 and FF.quality(v[0])["bad"] for v in ld.values())
          and "timed out" in FF.why(os.path.join(td_, "empty.raw")) and FF.why(os.path.join(td_, "short.raw")) == "沒有訊息檔", ld)
    import track_film as TF
    _dir, L.DIR, _argv = L.DIR, td_, sys.argv
    ok_raw = np.array([0, 1, 1], "<u4").tobytes() + b"".join(np.array([i / 60], "<f8").tobytes() + b"\0\0" for i in range(60))
    open(os.path.join(td_, "good.raw"), "wb").write(ok_raw)
    with open(os.path.join(td_, L.FILE), "w") as g_:
        for k_, f_ in enumerate(("empty.raw", "good.raw", "zero.raw")):
            g_.write(json.dumps(dict(R_("r", k_ + 1, 3, film=f_, deg=1.0, t=1.0, lab=1, battle=1), **({"seen": {}} if f_ == "good.raw" else {"seen": {"3": [0.5, 0.5]}}))) + "\n")
    sys.argv = ["track_film.py"]
    try:
        TF.main()
        tj = {f_: json.load(open(os.path.join(td_, f_ + ".track.json")))["quality"]["bad"] for f_ in ("empty", "good", "zero")}
    finally:
        L.DIR, sys.argv = _dir, _argv
    check("追路線：一段壞掉、一段起點不明都寫下原因，後面的照做", "timed out" in tj["empty"] and tj["good"] == "起點不明" and "錄影壞掉" in tj["zero"], tj)
    rec_ = types.SimpleNamespace
    L.DIR = td_
    r1 = L.Recorder(rec_(name="iphone7"), "roa", 1, lambda m: None, meta={"mode": "auto", "aim": "ally"})
    r1.films.append("empty.raw")
    r1.close("過關")
    r2 = L.Recorder(rec_(name="iphone7"), "bond", 1, lambda m: None, images=False)
    r2.close("過關")
    mk = [json.loads(x) for x in open(os.path.join(td_, L.RUNS))]
    L.DIR = _dir
    check("每一場都記開始和結束，開始寫下怎麼打的，結束時寫下發數和背景錄影的結果；刷羈絆不記", [m["ev"] for m in mk] == ["start", "end"] and mk[1]["n"] == 0 and mk[1]["result"] == "過關"
          and (mk[0]["mode"], mk[0]["aim"], mk[0]["party"]) == ("auto", "ally", 1)
          and "0 bytes" in mk[1]["films"]["empty.raw"] and "timed out" in mk[1]["films"]["empty.raw"], mk)
fxc = lambda n: os.path.join(FZ.DATA, n + ".jpg")
check("第 3 顆的卡面（真實畫面，含最不像的那張 0.962）：A28 兩張都對，A01、讀不到、尺寸不對都不算", FZ.card_ok(fxc("card_a28")) and FZ.card_ok(fxc("card_a28_low"))
      and not FZ.card_ok(fxc("card_a01")) and not FZ.card_ok("/沒有.jpg") and not FZ.card_ok(FZ.CARD))
check("錄影設定：true、[3] 可以；其他都不錄", E.film_of(True) is True and E.film_of([3, 1, 3]) == [1, 3]
      and all(E.film_of(v) is False for v in (None, False, "true", 1, [], [0], [5], ["3"], [True], {"a": 1})))
check("羅亞只錄第 3 顆", E.load_stage("event:roa" if "event:roa" in E.STAGES else "roa")["film"] == [3])
# 轉送牆（2026-12-01 22:00 A28 第 3 顆，每秒 60 張）
roa_b = {b["name"]: b for b in json.load(open(os.path.join(ROOT, "assets", "terrain", "roa.json"), encoding="utf-8"))["boards"]}
check("六種盤面都有轉送牆和圓盤，牆的寫法正確", len(roa_b) == 6 and all(b["walls"] and b["discs"] and all(w[0] in RP.SIDES and 0 <= w[1] < w[2] <= 1000 for w in b["walls"])
                                                          for b in roa_b.values()))
gt = json.load(open(os.path.join(ROOT, "tools", "fixtures", "route_film", "roa_gate_1201.json"), encoding="utf-8"))
gl = roa_b[gt["board"]]
gp_ = [p for p in gt["pts"] if p[0] > 10]
gi, gu = CF.gated(gp_, gl["walls"], [{"x": x, "y": y} for x, y in gl["discs"]])
check("真實影片：球碰到下面的轉送牆（602, 944），下一次出現在左邊的圓盤（中心差 3 px 內；球號位置沒修正時差 6 px）", gi is not None and abs(gp_[gi][2] - 600.5) < 5 and abs(gp_[gi][3] - 944) < 5
      and math.dist(gp_[gi + 1][2:4], (70, 333)) < 3, gi and gp_[gi:gi + 2])
d70 = [{"x": 70, "y": 333}]
check("沒有轉送牆的資料、跳到的地方不是圓盤、最後不在牆邊、沒有跳：都不算", CF.gated(gp_, [], d70) == (None, []) and CF.gated(gp_, gl["walls"], [{"x": 400, "y": 400}]) == (None, [])
      and CF.gated([pt_(i, 400, 600) for i in range(9)] + [pt_(9, 70, 333)], gl["walls"], d70) == (None, [])
      and CF.gated([pt_(1, 600, 944), pt_(2, 560, 900)], gl["walls"], d70) == (None, []))
atw = [pt_(i, 600, 944) for i in range(12)]
check("停在轉送牆邊、馬上出現在圓盤：算；中間 2.5 秒看不到、沒有停就跳：只列成不確定，不截斷", CF.gated(atw + [pt_(13, 70, 333)], gl["walls"], d70) == (11, [])
      and CF.gated(atw + [pt_(86, 70, 333)], gl["walls"], d70) == (None, [11]) and CF.gated([pt_(0, 500, 800), pt_(1, 600, 944), pt_(2, 70, 333)], gl["walls"], d70) == (None, [1]))
gw = {"walls": [["bottom", 0, 750], ["top", 240, 510], ["left", 100, 300], ["right", 400, 600]]}
tr2 = lambda x, y, d, land, **k: [RP.to_u(*q, ASP) for q in RP.trace((x / 750, y / 1334), d, [], "pierce", ASP, 3, path_u=9999, land=land, **k)]
for nm, args, want in (("下", (300, 700, 270), True), ("上、在轉送牆上", (375, 700, 90), True), ("上、轉送牆旁邊的普通牆", (150, 700, 90), False),
                       ("左、在轉送牆上", (375, 200, 180), True), ("左、普通牆", (375, 700, 180), False), ("右、在轉送牆上", (375, 500, 0), True), ("右、普通牆", (375, 800, 0), False)):
    n_ = len(tr2(*args, gw))
    check(f"畫線：碰到{nm} → {'停在那裡' if want else '照常反彈'}；有反轉送牆就照常反彈", (n_ == 2) == want and len(tr2(*args, gw, skills=("wall",))) > 2, n_)
gm = lambda d, g: RP._simulate((375.0, 500.0), np.array([d]), 3, [(375.0, 250.0, 30.0, 30.0)], "pierce", RP.bounds(ASP), 1500.0, np.random.default_rng(2),
                               dict(deg=0, pos=0, r=0), [], gates=g)
s0, s1 = gm(270.0, RP.gates_of(gw)), gm(270.0, RP.gates_of(gw, ("wall",)))
check("模擬和畫線一樣：往下碰到轉送牆就停，打不到上面的敵人；有反轉送牆就會彈上去打到", s0[0].sum() == 0 and abs(s0[2][0][1] - RP.bounds(ASP)[3]) < 1e-6 and s1[0].sum() > 0, (s0[0], s1[0]))
check("沒有轉送牆的盤面：和原來一樣", RP.gates_of({}) == RP.gates_of(None) == [] and (gm(270.0, [])[0] == s1[0]).all())
check("認得盤面就有轉送牆；不認得就沒有", TR.complete(full_, "roa")["walls"] == roa_b["BOSS 在上"]["walls"] and "walls" not in TR.complete(dict(full_, holes=[]), "roa"))

fb_ = (300.0, 300.0, 50.0, 40.0)
check("碰撞面方向：左邊 180°、下面 270°、右上角 45°", abs(EC.normal((205, 310), fb_)[0] - 180) < .1 and abs(EC.normal((300, 385), fb_)[0] - 270) < .1
      and abs(EC.normal((380, 230), fb_)[0] - 45) < .1 and abs(EC.normal((205, 310), fb_)[1] - 5) < .1)

# 換亂數種子，選出來的方向要一樣好（用另一組很多次的模擬當裁判）
def judge(args, deg, n=600):
    import numpy as np
    me, al, es, kind, asp, focus = args
    _r, RP.REFINE = RP.REFINE, 1
    w = RP.FOCUS[focus]
    box = RP.bounds(asp)
    isb = np.array([bool(x.get("boss")) for x in es])
    ew = np.where(isb, w["boss"], w["enemy"])
    h, ah, *_ = RP._simulate(RP.to_u(*me, asp), np.array(deg, float), n, [RP.box_of(x, asp) for x in es], kind, box, None,
                             np.random.default_rng(12345), RP.NOISE, [RP.to_u(*x, asp) for x in al])
    h = np.minimum(h, 12)
    s = ((((h > 0) * 1.0 + np.maximum(h - 1, 0) * w["repeat"]) * ew).sum(1) + ah.sum(1) * w["ally"]).reshape(len(deg), n)
    RP.REFINE = _r
    return s.mean(1) - 0.25 * s.std(1)


worst, spread, boards = 1.0, 0, 0
for nm in ("mid", "boss1", "boss2", "boss3", "none"):
    f = os.path.join(BO, f"kemono_{nm}.jpg")
    im = V.load(f, FULL)
    lab = V.find_labels(im)
    es = V.targets(f, FULL, "kemono")
    for me in list(lab)[:2]:
        args = (lab[me][:2], [v[:2] for n, v in lab.items() if n != me], es, "pierce", ASP, "balance")
        args = (tuple(float(x) for x in args[0]), [tuple(float(x) for x in v) for v in args[1]], *args[2:])
        ds = [RP.plan(*args, seed=sd)[0]["deg"] for sd in (1, 2, 3, 4)]
        sc = judge(args, ds)
        worst = min(worst, float(sc.min() / sc.max()))
        boards += 1
        spread += max(abs((a - b + 180) % 360 - 180) for a in ds for b in ds) > 30
check(f"換 4 組亂數，{boards} 個真實盤面選出來的方向一樣好（最差的也有最好的 {worst:.0%}；差 30 度以上的有 {spread} 個）", boards >= 8 and worst > 0.9, (worst, spread))
nan = float("nan")
check("自己的位置是無限大：不給路線", RP.plan((float("inf"), 0.5), [], e, "pierce", ASP) == [])
check("位置是 NaN：不給路線，不會亂選 0 度", RP.plan((nan, 0.5), [], e, "pierce", ASP) == [] and RP.plan((0.2, 0.6), [], [{"x": nan, "y": 0.3, "r": 0.08}], "pierce", ASP) == []
      and RP.plan((0.2, 0.6), [(0.5, nan)], e, "pierce", ASP) == [])

# ---------- BOSS 位置（真實畫面） ----------
for name, want in (("mid", "mid"), ("boss1", "boss1"), ("boss2", "boss2"), ("boss3", "boss3"), ("boss3_shift", "boss3"), ("none", None)):
    f = os.path.join(BO, f"kemono_{name}.jpg")
    b = V.find_boss(V.load(f, FULL), "kemono")
    check(f"BOSS 位置（真實 kemono_{name}）→ {want}", (b["name"] if b else None) == want, b)
other = os.path.join(ROOT, "tools", "fixtures", "bond", "20261104-224806", "iphone8", "101.png")
check("別關的畫面不會認成這一關的 BOSS", V.find_boss(V.load(other, FULL), "kemono") is None)
check("沒有做過樣板的關卡：找不到 BOSS，不會出錯", V.find_boss(V.load(other, FULL), "沒有這一關") is None)
ts = V.targets(os.path.join(BO, "kemono_boss2.jpg"), FULL, "kemono")
check("targets：小怪＋BOSS", sum(1 for x in ts if x.get("boss")) == 1 and len(ts) >= 2, ts)

# ---------- 接進連線流程 ----------
dev = types.SimpleNamespace(name="iphone7", rect=FULL, profile=D.PROFILES["iphone7"], last_png=os.path.join(BO, "kemono_boss2.jpg"), aspect=lambda: ASP)
tgt = {"id": "kemono", "route": {"focus": "enemy", "kinds": ["pierce"] * 4}}
balls = {1: (0.2, 0.65, 1.0, "iphone7"), 2: (0.8, 0.65, 1.0, "iphone7")}
r, why = P.route_shot(dev, tgt, 1, balls)
check("看得到自己的球和敵人：有路線，含畫線用的點、目標", r and why == "" and len(r["path"]) >= 2 and r["targets"] and r["me"] == 1 and r["kind"] == "pierce", (r, why))
json.dumps(r)
th = math.radians(r["deg"])
p, q = P.F.pull_points(math.cos(th), -math.sin(th), ASP)
check("拉弓方向換算回來就是選的角度", abs((L.launch_deg(p, q, ASP) - r["deg"] + 180) % 360 - 180) < 0.01, (L.launch_deg(p, q, ASP), r["deg"]))
for what, d2, b2, key in (("沒看到自己的球", dev, {2: balls[2]}, "看到自己的球"),
                          ("沒量過牆（iPad 拿掉 field 的副本）", types.SimpleNamespace(**{**vars(dev), "profile": {k: v for k, v in D.PROFILES["ipad"].items() if k != "field"}}), balls, "牆"),
                          ("讀不到圖", types.SimpleNamespace(**{**vars(dev), "last_png": "/沒有.png"}), balls, "計算失敗"),
                          ("畫面上沒有敵人", types.SimpleNamespace(**{**vars(dev), "last_png": os.path.join(ROOT, "tools/fixtures/training/demo/iphone8/121840.png")}), balls, "找不到敵人")):
    r2, why = P.route_shot(d2, tgt, 1, b2)
    check(f"不能用就說原因：{what}", r2 is None and key in why, why)

LG = []
_lg, P.log, _ws, P.FE.write_status = P.log, LG.append, P.FE.write_status, lambda **k: json.dumps(k, allow_nan=False)
P.ST.clear()
P.show_route("iphone7", r)
P.show_route("iphone8", None)
check("指揮艙的路線：兩台各自一份，沒用路線就清掉", P.ST["routes"]["iphone7"]["deg"] == r["deg"] and P.ST["routes"]["iphone8"] is None and not LG, P.ST)
P.show_route("iphone8", dict(r, deg=nan))
check("路線資料有問題：不寫進狀態、只記日誌、不丟例外", P.ST["routes"]["iphone8"] is None and len(LG) == 1, LG)
P.ST.clear()
P.log, P.FE.write_status = _lg, _ws

# ---------- 設定 ----------
import web_console as W  # noqa: E402
for m in E.AIM_MODES:
    check(f"瞄準方式 {m}：指揮艙存得進去", W.validate_stage_aim({"aim": m})[0] == {"aim": m})
check("不認得的瞄準方式還是拒絕", W.validate_stage_aim({"aim": "magic"})[0] is None)
ok_rt = {"focus": "enemy", "kinds": ["pierce", "bounce", "", ""]}
check("打法重點和球型：存得進去", W.validate_stage_aim({"route": ok_rt})[0] == {"route": ok_rt})
for b2 in ({"focus": "x", "kinds": [""] * 4}, {"focus": "enemy", "kinds": ["pierce"]}, {"focus": "enemy", "kinds": ["貫通"] * 4}, "enemy",
           {"focus": "enemy", "kinds": [""] * 4, "x": 1}):
    check(f"打法重點格式不對就拒絕：{b2}", W.validate_stage_aim({"route": b2})[0] is None)
_part = W.validate_stage_aim({"route": {"focus": "enemy"}})[0]
check("只帶打法重點（部分更新）：接受，且不自己補 kinds", _part == {"route": {"focus": "enemy"}}, _part)
check("只帶打法重點但值不對：還是拒絕", W.validate_stage_aim({"route": {"focus": "x"}})[0] is None)
import tempfile  # noqa: E402
_sd, E.STAGES_DIR = E.STAGES_DIR, tempfile.mkdtemp()
base = {"engine": "unified", "quest_name": "x", "nav": {"source": "event", "list_kw": ["x"], "title_kw": "x"}}
for d, want in (({"aim": "route", "route": ok_rt}, ("route", "enemy", ["pierce", "bounce", "", ""])),
                ({"aim": "route"}, ("route", "balance", [""] * 4)), ({"aim": "route", "route": {"focus": "?", "kinds": ["pierce", 3]}}, ("route", "balance", ["pierce", "", "", ""]))):
    json.dump({**base, **d}, open(os.path.join(E.STAGES_DIR, "t.json"), "w"))
    s = E.load_stage("t")
    check(f"關卡檔的 route 不會被默默改成輪流角度：{d}", (s["aim"], s["route"]["focus"], s["route"]["kinds"]) == want, s)
E.STAGES_DIR = _sd
for sid in ("kemono", "fushi", "roa", "maou"):
    g = W.unified_guide(sid)
    check(f"{sid} 有攻略：陷阱、打法、推薦角色、來源", g and g["gimmicks"] and g["rules"] and g["units"] and g["source"], g)
check("獸族大小姐有 BOSS 位置，其他關還沒有；沒寫攻略的回 None", W.unified_guide("kemono")["boss"] and not W.unified_guide("maou")["boss"] and W.unified_guide("lib_sweep") is None)
# 反彈點還原（tools/hitbox_points.py，2026-12-03）：合成路線
import hitbox_points as HP  # noqa: E402
tt = [i / 60 for i in range(40)]
T = [(400 + 15 * i, 500 - 10 * i) if i <= 20 else (700 - 15 * (i - 20), 300 - 10 * (i - 20)) for i in range(40)]
got = HP.turns(T, tt)
check("撞右牆的反彈點：交點就在 x=700、法線朝左", len(got) == 1 and abs(got[0][0][0] - 700) < 1 and got[0][3][0] < -0.99, got)
check("球停下（連續 5 格幾乎沒動）就截斷，停下之後的不算", HP.cut_stop(T + [T[-1]] * 8, tt + [tt[-1] + (k + 1) / 60 for k in range(8)]) == 40)
still = [(100, 900)] * 6 + T
check("出手前還沒動的那幾格不算停球", HP.cut_stop(still, [i / 60 for i in range(len(still))]) == len(still))
bent = T[:18] + [(T[18][0], T[18][1] - 12)] + T[19:]
check("轉彎前後不是直線（偏差 > 4 px）就不採用", HP.turns(bent, tt) == [], HP.turns(bent, tt))
import tempfile  # noqa: E402
with tempfile.TemporaryDirectory() as td:
    check("原始錄影不在：不存小圖、不出錯", HP.save_crops({"film": "iphone7/不存在_film.raw"}, [{"p": [1, 1], "fi": 0}], td) == 0 and os.listdir(td) == [])
print("全部通過" if not bad else f"{bad} 項失敗")
sys.exit(1 if bad else 0)
