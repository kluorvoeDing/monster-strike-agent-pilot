"""傷害壁血量預算（planner.dw_table、smart.decide 的 dw、hp 的 HP 數字，2026-12-13）的離線測試。不碰手機、不連網。

資料：tools/fixtures/dw_budget_1213/（xmas_queen 真實出手前盤面；見 README）。驗證撞幾次用另一個亂數種子、兩種球型都算（walls）。
標「手做」的是合成盤面。
"""
import copy
import json
import math
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tools")]
os.environ.setdefault("MS_SHOTS_DIR", tempfile.mkdtemp(prefix="ms_shots_"))
os.environ["MS_USE_ONNX"] = "1"
import numpy as np  # noqa: E402
from ms.battle import hp as HP  # noqa: E402
from ms.battle import planner as RP  # noqa: E402
from ms.battle import smart as SM  # noqa: E402
from ms.battle import tactics as TC  # noqa: E402
from ms.core.devices import PROFILES  # noqa: E402
from ms.screens import event as E  # noqa: E402

FX = os.path.join(ROOT, "tools", "fixtures", "dw_budget_1213")
F8 = PROFILES["iphone8"]["field"]
ASP = 750 / 1334
DMG = 20000.0
A28 = "1 羈絆主力/A28 (010160767)"
bad = 0


def check(name, ok, info=""):
    global bad
    bad += not ok
    print(("✅ " if ok else "❌ ") + name + ("" if ok else f"：{info}"))


dump = lambda v: json.dumps(v, sort_keys=True, ensure_ascii=False)
INDEX = json.load(open(os.path.join(FX, "index.json"), encoding="utf-8"))
SHOTS, MORE = ({r["id"]: dict(r, balls={int(k): tuple(v) for k, v in r["balls"].items()}) for r in INDEX[g]} for g in ("shots", "more"))


def decide(r, dw=True, kind="", skills=(), land=None, **kw):
    if dw:
        kw["dw"] = {"damage": DMG, "now": float(r["hp"]), "src": "ocr"}
    return SM.decide(copy.deepcopy(r["targets"]), copy.deepcopy(r["land"]) if land is None else land, kind, skills, kw.pop("me", r["me"]),
                     r["balls"], F8, r["aspect"], **kw)


def walls(r, deg, kinds=("pierce", "bounce"), n=300, seed=4321):
    """這個方向整發撞幾次傷害壁（驗證用：和選線不同的亂數）→ (平均, 扣光血的機率, 碰到敵人的機率)。"""
    box = RP.bounds(r["aspect"], F8)
    u = RP.to_u(*r["balls"][r["me"]], r["aspect"])
    u = (min(max(u[0], box[0]), box[1]), min(max(u[1], box[2]), box[3]))
    si = RP.sim_inputs(r["land"], (), u)
    bx = [RP.box_of(e, r["aspect"]) for e in r["targets"]]
    out = []
    for k in kinds:
        go = lambda path, sd: RP._simulate(u, np.array([float(deg)]), n, bx, k, box, path, np.random.default_rng(sd), RP.NOISE, [],
                                           si["blocks"] + RP.shields_of(r["land"], k), si["holes"], (), si["gates"], si["gv"], (), (),
                                           [RP.loose_box(e) for e in r["targets"]], si["dws"])
        c = go(RP.DW_LONG_U, seed)[8]
        out.append((c.mean(), (c * DMG >= r["hp"]).mean(), np.isfinite(go(None, seed + 1)[3]).mean()))
    return tuple(float(v) for v in np.mean(out, 0))


# ================================================================ 1. 關卡設定
q, k = E.load_stage("xmas_queen"), E.load_stage("xmas_king")
# 歷史 8＋3 發都是 A28 隊伍4 打的：重播時隊伍和球型寫死在這裡，不看現在的關卡檔（聖誕女王 2026-12-13 起使用者改用隊伍5）
q4 = dict(q, team="隊伍4", ball_types={"A28/隊伍4": {"kinds": ["bounce", "", "", ""], "skills": [["dw", "super_ms"], [], [], []]}})
for nm, s in (("xmas_king（關卡檔）", k), ("xmas_queen 歷史隊伍4（測試寫死）", q4)):
    check(f"{nm}：A28/隊伍4 第 1 顆＝反射、反傷害壁＋超掃雷；第 2、3 顆未知、沒有能力",
          s["team"] == "隊伍4" and TC.ball_kind(s, 1, A28) == ("bounce", ("dw", "super_ms")) and TC.ball_kind(s, 2, A28) == TC.ball_kind(s, 3, A28) == ("", ()),
          [TC.ball_kind(s, n, A28) for n in (1, 2, 3)])
check("xmas_queen（關卡檔）：隊伍5 成員能力還不知道，四顆都是未知、沒有能力（不沿用隊伍4 的）",
      q["team"] == "隊伍5" and all(TC.ball_kind(q, n, A28) == ("", ()) for n in (1, 2, 3, 4)), [TC.ball_kind(q, n, A28) for n in (1, 2, 3, 4)])
check("　第 4 顆沒有寫死球型：用選幫手讀到的", all(TC.ball_kind(s, 4, A28, h)[0] == h for s in (q, q4, k) for h in ("pierce", "bounce")))
check("dw_damage：xmas_queen 20000；xmas_king 沒寫＝0（不啟用）；不合理的值當沒寫",
      SM.stage_dw_damage(q) == DMG and SM.stage_dw_damage(k) == 0.0
      and not any(SM.stage_dw_damage({"dw_damage": v}) for v in (0, -1, True, "20000", float("nan"), None)) and SM.stage_dw_damage({"id": "../xmas_queen"}) == 0.0)

# ================================================================ 2. HP 數字
T_ = lambda *ts: [{"text": t, "x": x, "y": 0.762} for t, x in ts]
for items, want in ((T_(("88218/", 0.559), ("102598", 0.704)), (88218, 102598)), (T_(("51-299/1:02598", 0.637)), (51299, 102598)),
                    (T_(("51.079/102598", 0.635)), (51079, 102598)), (T_(("49079|102598", 0.637)), (49079, 102598)),
                    (T_(("731-⑨1/", 0.556), ("1-051-01", 0.712)), (73191, 105101)), (T_(("-0/102598", 0.675)), (0, 102598)),
                    (T_(("102598", 0.709)), (None, None)), (T_(("10410910510", 0.612)), (None, None)), ([], (None, None))):
    check(f"hp.parse 真實辨識文字 {[i['text'] for i in items]} → {want}", HP.parse(items, 1334) == want, HP.parse(items, 1334))
for r in SHOTS.values():
    g = HP.now({}, r["hp_items"], 1334)
    check(f"{r['id']}：從全文辨識讀到 HP {r['hp']}", g["now"] == r["hp"] and g["src"] == "ocr", g)
st = {}
HP.note(st, T_(("99354/", 0.559), ("99354", 0.719)), 1334)
half = {"ratio": 0.505, "at_least": False}
g = HP.now(st, T_(("4967/", 0.553), ("99354", 0.719)), 1334, half)
check("少讀一位（1209 第 4 發真實文字 4967/99354，血條 50%）：不信數字，用血條", g["src"] == "bar" and 45000 < g["now"] < 55000, g)
g = HP.now({"now": 60357, "tops": {105151: 2}}, T_(("827454/", 0.564), ("105151", 0.712)), 1334, {"ratio": 0.518, "at_least": True})
check("目前值大於上限（真實文字 827454/）：不信，用這一場最近一次可靠的", g == {"now": 60357.0, "max": 105151.0, "src": "last"}, g)
st = {"now": 102598, "tops": {102598: 2}}
HP.note(st, T_(("-0/102598", 0.675)), 1334)
g = HP.now(st, [], 1334)
check("打光（0/）之後讀不到：不拿之前的滿血，當作剩一半", g["src"] == "guess" and g["now"] == 51299, g)
# 每張畫面的 note：少讀一位、血條核對、血條讀不到時的大幅下降（12/9 003_after 真實文字 4967/、前值 59354、血條 50%）
L_, n_bar = lambda: T_(("4967/", 0.553), ("99354", 0.719)), [0]


def bar_of(v):
    def f():
        n_bar[0] += 1
        return v
    return f


st = {"now": 59354, "tops": {99354: 3}}
check("note：4967/（血條 50%）不會被記成最近一次可靠的值", HP.note(st, L_(), 1334, bar_of(half)) is None and st["now"] == 59354 and n_bar[0] == 1, st)
dark = {"ratio": None, "at_least": False}
one = L_()                                          # 同一張圖：先 note、出手前再 now（同 loop 的順序）
a1 = HP.note(st, one, 1334, bar_of(dark))
g = HP.now(st, one, 1334, dark)
check("　血條讀不到：第一張不收，出手前也不拿之前的高血量、最多當作剩一半", a1 is None and st["now"] == 59354 and g["src"] == "guess" and g["now"] == 99354 / 2, (st, g))
D_ = lambda: T_(("6218/", 0.571), ("102598", 0.705))
st, one = {"now": 88218, "tops": {102598: 3}}, D_()
r1, r1b, r2_ = HP.note(st, one, 1334, bar_of(dark)), HP.note(st, one, 1334, bar_of(dark)), HP.note(st, D_(), 1334, bar_of(dark))
check("真的掉到 6218（前值 88218、血條讀不到）：同一張看兩次不算，第二張一樣才收", (r1, r1b, r2_) == (None, None, 6218) and st["now"] == 6218, (r1, r1b, r2_))
st = {"now": 88218, "tops": {102598: 3}}
check("　血條讀得到（6.5%）：第一張就收", HP.note(st, D_(), 1334, bar_of({"ratio": 0.065, "at_least": False})) == 6218)
st = {"now": 88218, "tops": {102598: 3}}
HP.note(st, D_(), 1334, dark)
HP.note(st, T_(("88218/", 0.559), ("102598", 0.704)), 1334, dark)
check("　中間夾了別的數字就重新算兩張", HP.note(st, D_(), 1334, dark) is None and st["now"] == 88218, st)
st = {"now": 6218, "tops": {102598: 3}}
HP.note(st, T_(("-0/102598", 0.675)), 1334, dark)
z = "now" not in st
low_ = HP.note(st, T_(("5129/", 0.56), ("102598", 0.705)), 1334, dark)
up_ = HP.note(st, T_(("51-299/1:02598", 0.637)), 1334, dark)
check("打光後復活：忘掉舊值；少讀一位的 5129 不收、51299 一張就收", z and low_ is None and up_ == 51299 and st["now"] == 51299, (z, low_, up_))
n_bar[0] = 0
HP.note(st, T_(("51-299/1:02598", 0.637)), 1334, bar_of(dark))
check("數字和上一次一樣時不讀血條（不多花時間）", n_bar[0] == 0, n_bar)
g = HP.now(None, None, 1334)
check("什麼都沒有：保守當作剩一半", g["src"] == "guess" and g["now"] == 50000, g)

# ================================================================ 3. 不啟用時逐位元不變、不多跑模擬
r2, r6 = SHOTS["1213#2"], SHOTS["1213#6"]
_sim, n_sim = RP._simulate, [0]


def counted(*a, **kw):
    n_sim[0] += 1
    return _sim(*a, **kw)


RP._simulate = counted
try:
    off = [RP.dw_table(r2["balls"][1], r2["targets"], "bounce", ASP, F8, r2["land"], sk, DMG, 1e5) for sk in (("dw", "super_ms"), ("super_dw",))]
    off += [RP.dw_table(r2["balls"][2], r2["targets"], "", ASP, F8, dict(r2["land"], damage_walls=[]), (), DMG, 1e5),
            RP.dw_table(r2["balls"][2], r2["targets"], "", ASP, F8, r2["land"], (), 0.0, 1e5)]
    check("dw／super_dw、盤面沒有傷害壁、沒有傷害設定：不建表、一次模擬都不跑", off == [None] * 4 and n_sim[0] == 0, n_sim[0])
    for name, kw in (("第 1 顆（反傷害壁＋超掃雷）", dict(me=1, kind="bounce", skills=("dw", "super_ms"))),
                     ("第 2 顆、盤面沒有傷害壁", dict(land=dict(r6["land"], damage_walls=[])))):
        n_sim[0] = 0
        a = decide(r6, dw=False, **kw)
        na, n_sim[0] = n_sim[0], 0
        b = decide(r6, **kw)
        nb = n_sim[0]
        check(f"{name}：有沒有給血量預算結果逐字相同、模擬次數也一樣（{na} 次）", dump(a) == dump(b) and na == nb > 0 and a[0] is not None, (na, nb))
finally:
    RP._simulate = _sim

# ================================================================ 4. 球程校準：估計次數對得上實際掉血
err = {"pierce": [], "bounce": []}
for r in SHOTS.values():
    if r["walls"] is None:
        continue
    for kd in err:
        m = walls(r, r["fired_deg"], (kd,))[0]
        err[kd].append(max(0.0, r["walls"] - m) if r["walls_at_least"] else abs(m - r["walls"]))
check(f"DW_LONG_U {RP.DW_LONG_U:g}u：實際出手 {len(err['pierce'])} 發的平均誤差 貫通 {np.mean(err['pierce']):.2f}、反射 {np.mean(err['bounce']):.2f} 次（都 ≤1）",
      len(err["pierce"]) == 8 and np.mean(err["pierce"]) <= 1 and np.mean(err["bounce"]) <= 1, err)
# 同一批補上漏掉的牆（walls_fixed），再加 20261213-234007 的 3 發：誤差變大（只記錄、不改常數；上限是現況留一點餘地，擋再變差）
err2 = {"pierce": [], "bounce": []}
for r in [dict(r, land=dict(r["land"], damage_walls=INDEX["walls_fixed"][r["id"]])) for r in SHOTS.values()] + list(MORE.values()):
    if r["walls"] is None:
        continue
    m = {kd: walls(r, r["fired_deg"], (kd,))[0] for kd in err2}
    for kd in err2:
        err2[kd].append(max(0.0, r["walls"] - m[kd]) if r["walls_at_least"] else abs(m[kd] - r["walls"]))
    print(f"   {r['id']} {r['fired_deg']:g}°：實際 {'≥' if r['walls_at_least'] else ''}{r['walls']}、貫通 {m['pierce']:.1f}、反射 {m['bounce']:.1f}")
check(f"　牆補齊後 11 發的平均誤差 貫通 {np.mean(err2['pierce']):.2f}、反射 {np.mean(err2['bounce']):.2f} 次（都 ≤1.5）",
      len(err2["pierce"]) == 11 and np.mean(err2["pierce"]) <= 1.5 and np.mean(err2["bounce"]) <= 1.5, err2)

# ================================================================ 5. 第 2、3 顆選出的線
KEYS = ("dw_long", "dw_p75", "dw_dmg", "dw_die", "hp_now", "hp_src")
tot_old = tot_new = 0.0
for sid in ("1209#2", "1209#3", "1210#2", "1210#3", "1213#2", "1213#3", "1213#6"):
    r = SHOTS[sid]
    old, new = decide(r, dw=False)[0], decide(r)[0]
    o, n = walls(r, old["deg"]), walls(r, new["deg"])
    tot_old, tot_new = tot_old + o[0], tot_new + n[0]
    check(f"{sid}（HP {r['hp']}）：{old['deg']:g}°［{old['mode']}］撞壁 {o[0]:.1f} 次、扣光 {o[1]:.0%} → {new['deg']:g}°［{new['mode']}］{n[0]:.1f} 次、扣光 {n[1]:.0%}，碰敵人機率 {n[2]:.0%}",
          n[0] <= o[0] + 0.15 and n[1] <= 0.35 and n[2] >= 0.8, (o, n))
    check("　紀錄欄位齊、轉得成 JSON、why 寫了預估次數和血量來源",
          all(x in new for x in KEYS) and new["hp_now"] == r["hp"] and new["hp_src"] == "ocr" and new["dw_dmg"] == new["dw_p75"] * DMG
          and "預估整發撞傷害壁" in new["why"] and "畫面數字" in new["why"] and json.loads(json.dumps(new, allow_nan=False)), {x: new.get(x) for x in KEYS})
    if sid != "1209#3":
        check("　選的線不會扣光血（p75 × 20000 < HP）", new["dw_dmg"] < r["hp"] and "可能扣光" not in new["why"], new["dw_dmg"])
check(f"7 發合計撞壁 {tot_old:.1f} → {tot_new:.1f} 次（至少少兩成；兩面牆的盤面全方向最少也要 2～3 次）", tot_new <= tot_old * 0.8, (tot_old, tot_new))
r = SHOTS["1209#2"]
tab = RP.dw_table(r["balls"][2], r["targets"], "", r["aspect"], F8, r["land"], (), DMG, r["hp"])
check("1209#2：原本撞兩個隊友的線（整條撞 4 次以上）被長球程擋掉", decide(r, dw=False)[0]["mode"] == "combo"
      and RP._combo_dw_bad(tab, decide(r, dw=False)[0]["deg"]) and decide(r)[0]["mode"] != "combo")

# ================================================================ 6. 殘血 6218：撞一次就死
r = SHOTS["1213#7"]
new, _ = decide(r)
tab = RP.dw_table(r["balls"][3], r["targets"], "", r["aspect"], F8, r["land"], (), DMG, r["hp"])
rm = RP.reach_map(r["balls"][3], r["targets"], "", r["aspect"], F8, r["land"], ())
low = float(tab["die"][rm >= SM.DW_SAFE_REACH].min())
o, n = walls(r, r["fired_deg"]), walls(r, new["deg"])
check(f"1213#7（HP 6218）：選 {new['deg']:g}°［{new['mode']}］，扣光機率 {o[1]:.0%} → {n[1]:.0%}，是碰得到敵人的方向裡最低的（差 ≤{SM.DW_DIE_TIE:g}）；why 寫明",
      new["mode"] == "dw_safe" and new["dw_die"] <= low + SM.DW_DIE_TIE + 0.01 and n[1] < o[1] - 0.3 and "扣光" in new["why"], (new["dw_die"], low, o, n))
check("　標稱線真的碰到敵人（兩種球型都是），不是盲射", all(v["hits"] >= 1 for v in new["nominal"]["by_kind"].values()), new.get("nominal"))

# 每條線都多半會扣光（扣血比例封頂、比不出來）：照平均次數挑撞得最少的
r = SHOTS["1210#3"]
new, _ = SM.decide(copy.deepcopy(r["targets"]), r["land"], "", (), r["me"], r["balls"], F8, r["aspect"], dw={"damage": DMG, "now": 60000.0, "src": "ocr"})
tab = RP.dw_table(r["balls"][r["me"]], r["targets"], "", r["aspect"], F8, r["land"], (), DMG, 60000.0)
rm = RP.reach_map(r["balls"][r["me"]], r["targets"], "", r["aspect"], F8, r["land"], ())
near_ = (rm >= SM.DW_SAFE_REACH) & (tab["die"] <= tab["die"][rm >= SM.DW_LAST_REACH].min() + SM.DW_DIE_TIE)
check(f"1210#3 假設 HP 60000（每條都可能扣光）：選 {new['deg']:g}°、平均 {new['dw_long']} 次＝同一級扣光機率裡最少的（原本 3.84 次）",
      new["mode"] == "dw_safe" and new["dw_long"] <= 3.25 and new["dw_long"] <= float(tab["mean"][near_].min()) + 0.01, (new["deg"], new["dw_long"]))
# 重找（不扣地雷分）時傷害壁要留在盤面：plan 才分得出扣分前的 gain
r, saw, plan_ = SHOTS["1209#2"], [], RP.plan


def plan_spy(*a, **kw):
    got = plan_(*a, **kw)
    saw.append((bool(kw["land"].get("mines")), bool(kw["land"].get("damage_walls")), all("gain" in q_ for q_ in got), len(got)))
    return got


RP.plan = plan_spy
try:
    new, _ = SM.decide(copy.deepcopy(r["targets"]), r["land"], "", (), r["me"], r["balls"], F8, r["aspect"], dw={"damage": DMG, "now": 60000.0, "src": "ocr"})
finally:
    RP.plan = plan_
again = [x for x in saw if not x[0]]
check("有血量預算的重找只拿掉地雷、留著傷害壁，每個候選都有 gain（1209#2 HP 60000）",
      bool(again) and all(w and g_ and c_ > 0 for _m, w, g_, c_ in again) and "地雷扣分後沒有能用的線" in new["why"], (saw, new["mode"]))

# ================================================================ 7. 備用路線
r = SHOTS["1213#4"]                                        # 幫手（反射）：原本 smart 無解 → tactics 退回最近隊友（實際出手 81.16°）
pick = lambda dw: TC.choose(r["me"], r["balls"], "smart", r["aspect"], r["targets"], smart=lambda: decide(r, dw=dw, kind="bounce"))[0]
a, b = pick(False), pick(True)
wa, wb = walls(r, a["deg"], ("bounce",)), walls(r, b["deg"], ("bounce",))
check(f"1213#4：沒有預算時退回最近隊友 {a['deg']:.0f}°（撞壁 {wa[0]:.1f} 次、扣光 {wa[1]:.0%}）；有預算時 smart 自己給備用線 {b['deg']:.0f}°（{wb[0]:.1f} 次、{wb[1]:.0%}）",
      a["kind"] == "ally" and b["kind"] == "smart" and b["route"]["mode"] == "dw_safe" and b["fallback"] == "" and wb[1] <= wa[1], (a["deg"], wa, b["deg"], wb))
check("　指揮艙／連線畫線要的欄位都在", all(x in b["route"] for x in ("me", "deg", "path", "targets", "kind", "hits", "boss", "allies")), sorted(b["route"]))
# 手做：只看得到隊友、右牆是傷害壁 → 瞄隊友附近幾度；近的那顆在右邊（會撞右牆），遠的在正上方
U = lambda x, y: (x / 750, y / 1334)
RW = {"damage_walls": [{"side": "right", "lo": 0.0, "hi": 1334.0}]}
balls = {1: U(375, 800), 2: U(600, 760), 3: U(375, 350)}
g, why = SM.decide([], RW, "pierce", (), 1, balls, F8, ASP, dw={"damage": DMG, "now": 50000.0, "src": "bar"})
check("（手做）只有隊友：不瞄最近但會一直撞右牆的第 2 顆，換瞄第 3 顆；why 寫明", g is not None and g["mode"] == "dw_safe" and g["target"] == [3]
      and g["dw_long"] < 0.5 and "第 3 顆隊友" in g["why"], (g and (g["deg"], g["target"], g["dw_long"]), why))
g0, why0 = SM.decide([], RW, "pierce", (), 1, balls, F8, ASP)
check("　同一盤面沒有預算：照舊回 None（交給 tactics 的最近隊友）", g0 is None and bool(why0))
ALL = {"damage_walls": [{"side": s, "lo": -50.0, "hi": 2000.0} for s in RP.SIDES]}
g, why = SM.decide([], ALL, "pierce", (), 1, balls, F8, ASP, dw={"damage": DMG, "now": 20000.0, "src": "ocr"})
check("（手做）四面都是傷害壁、撞一次就死：還是給一條有目標的線，why 寫「都可能扣光血」", g is not None and "都可能扣光血" in g["why"] and g["target"] in ([2], [3]), (g, why))
g, why = SM.decide([], RW, "pierce", (), 1, {1: U(375, 800)}, F8, ASP, dw={"damage": DMG, "now": 50000.0, "src": "ocr"})
check("（手做）沒有隊友也沒有敵人：不射（None），不因為有預算就盲射", g is None and bool(why), g)

# ================================================================ 8. 真實截圖走 plan_smart；單人 loop、連線 farm_coop 都傳得到
class Dev:
    def __init__(self, png, aspect):
        self.profile, self.rect, self.last_png, self._a = {"field": F8}, (0.0, 0.0, 1.0, 1.0), png, aspect

    def aspect(self):
        return self._a


class Text:
    """hp_items 用過一次就知道：沒有 dw_damage 的關卡不可以去讀。"""


for sid in ("1213#2", "1213#6", "1213#7"):
    r = SHOTS[sid]
    mem, dev = {}, Dev(os.path.join(FX, r["jpg"]), r["aspect"])
    n0 = SM.dw_ctx(q4, r["hp_items"], mem, dev, shooting=False)
    single = SM.plan_smart(dev, q4, r["me"], r["balls"], A28, "", **SM.dw_ctx(q4, r["hp_items"], mem, dev))[0]
    coop = SM.plan_smart(dev, q4, r["me"], r["balls"], "", "", **SM.dw_ctx(q4, r["hp_items"], {}, dev))[0]
    check(f"{sid} 截圖＋全文辨識文字 → plan_smart：HP {r['hp']}（畫面數字）、有撞壁預估；單人和連線的呼叫方式結果相同",
          n0 == {} and mem["hp_state"]["now"] == r["hp"] and single["hp_now"] == r["hp"] and single["hp_src"] == "ocr" and "dw_long" in single
          and dump(single) == dump(coop), single and {x: single.get(x) for x in KEYS})
r = SHOTS["1213#6"]
bar = HP.read(__import__("ms.battle.view", fromlist=["x"]).load(os.path.join(FX, r["jpg"]), (0.0, 0.0, 1.0, 1.0)))
check("1213#6 血條變暗：血條讀不到比例（所以一定要看數字）", bar["ratio"] is None, bar)
noocr = SM.plan_smart(Dev(os.path.join(FX, r["jpg"]), r["aspect"]), q4, 2, r["balls"], A28, "")[0]
check("　沒有文字可讀：保守當作剩一半，照樣有預算", noocr["hp_src"] == "guess" and noocr["hp_now"] == 50000, {x: noocr.get(x) for x in KEYS})
mem = {}
check("沒有 dw_damage 的關卡（xmas_king）：dw_ctx 回空 dict、不看文字、不記血量",
      SM.dw_ctx(k, Text(), mem, None, shooting=False) == {} and SM.dw_ctx(k, Text(), mem, None) == {} and "hp_state" not in mem, mem)
p0 = SM.plan_smart(Dev(os.path.join(FX, r["jpg"]), r["aspect"]), k, 2, r["balls"], A28, "")[0]
check("　plan_smart 也沒有撞壁欄位", p0 is not None and not any(x in p0 for x in KEYS))
_sd, n_rd = SM.stage_dw_damage, [0]


def rd(s):
    n_rd[0] += 1
    return _sd(s)


SM.stage_dw_damage = rd
try:
    for stage in (q, k):
        n_rd[0], mem = 0, {}
        dev = Dev(os.path.join(FX, r["jpg"]), r["aspect"])
        for _ in range(5):
            SM.dw_ctx(stage, r["hp_items"], mem, dev, shooting=False)
        check(f"{stage['id']}：連看 5 張戰鬥畫面，關卡檔只讀一次", n_rd[0] == 1, n_rd)
finally:
    SM.stage_dw_damage = _sd
for f in ("ms/battle/loop.py", "farm_coop.py"):
    src = open(os.path.join(ROOT, f), encoding="utf-8").read()
    check(f"{f}：每張戰鬥畫面記血量、plan_smart 拿得到（靜態檢查）",
          src.count("shooting=False)") == 1 and src.count("**SM.dw_ctx(") == 1 and src.index("shooting=False)") < src.index("**SM.dw_ctx("))

# ================================================================ 9. 漏認上牆的那一發（20261213-234007 第 6 發：97204 → 0）
r = MORE["1213b#6"]
a6 = __import__("ms.battle.view", fromlist=["x"]).load(os.path.join(FX, r["jpg"]), (0.0, 0.0, 1.0, 1.0))
land6 = SM.scene(a6, "xmas_queen", balls=r["balls"])[1]
check("234007 第 6 發截圖：左、上兩面傷害壁都認得到，而且各是整面", sorted(s["side"] for s in land6["damage_walls"]) == ["left", "top"]
      and all(s["lo"] <= 170 and s["hi"] >= 715 for s in land6["damage_walls"]), land6["damage_walls"])
left = dict(r["land"], damage_walls=[{"side": "left", "lo": 143.5, "hi": 965.5, "v": 0.755}])          # 當時認到的
old, new = decide(r, land=left)[0], decide(r)[0]
o = walls(r, 301.0)
check(f"　當時的盤面（只有左牆）重現 {old['deg']:g}°、預估 {old['dw_long']} 次；兩面都在：{new['deg']:g}°［{new['mode']}］預估 {new['dw_long']} 次、扣光 {new['dw_die']:.0%}"
      f"（301° 其實是 {o[0]:.1f} 次、扣光 {o[1]:.0%}）", old["deg"] == 301.0 and old["dw_long"] < 2 and new["dw_long"] >= 3 and o[0] >= 3.5, (old["deg"], new["deg"], o))

print(f"\n{'全部通過' if not bad else f'{bad} 項失敗'}")
sys.exit(1 if bad else 0)
