"""多弱點同時打（smart_rules.priority＝weakpoint_first，2026-12-10）：planner 的 wp_all_enemies／distinct_wp／distinct_enemies／
FOCUS["multi_wp"]、smart 的 multi_wp 模式與退路順序、load_stage 帶 smart_rules。不碰手機。

盤面：小怪波是**手動合成**（4 隻小怪各帶 1 個弱點、全反射；2026-12-10 掃過 smart_1207（19 張）、smart_1208（12 張）、board/kemono_none，
小怪波 ONNX 都沒認到弱點），弱點放在小怪框下緣（球從下面打上去會撞到的那一面），不是小怪正中間（正中間的弱點離框邊太遠，
反射球撞框時球心離弱點 > WP_R＋BALL_R，一定算不到）。BOSS 戰用真實截圖 board/kemono_boss1.jpg。
5b 節是 2026-12-10 main16pm xmas_santathese BATTLE 2 的實機回歸（放寬層），輸入照當時 shots.jsonl 的紀錄手動重建（原因見該節）。
"""
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tools")]
os.environ.setdefault("MS_SHOTS_DIR", tempfile.mkdtemp(prefix="ms_shots_"))
os.environ["MS_USE_ONNX"] = "1"
import numpy as np  # noqa: E402
from ms.battle import planner as RP  # noqa: E402
from ms.battle import smart as SM  # noqa: E402
from ms.battle import view as V  # noqa: E402
from ms.core.devices import PROFILES  # noqa: E402
from ms.screens import event as E  # noqa: E402

FX = os.path.join(ROOT, "tools", "fixtures")
F8 = PROFILES["iphone8"]["field"]
ASP = 750 / 1334
bad = 0


def check(name, ok, info=""):
    global bad
    bad += not ok
    print(("✅ " if ok else "❌ ") + name + ("" if ok else f"：{info}"))


def js(x):
    return json.dumps(x, ensure_ascii=False, sort_keys=True)


# ---------------------------------------------------------------- 手動合成的 BATTLE 2：4 隻小怪各帶弱點（框下緣）、全反射、3 顆隊友
MOBS = [{"x": x, "y": y, "r": 0.075} for x, y in ((0.22, 0.24), (0.78, 0.24), (0.36, 0.40), (0.64, 0.40))]
WPS = [{"x": m["x"] * 750, "y": m["y"] * 1334 + 30} for m in MOBS]
LAND = {"weakpoints": WPS}
BALLS = {1: (0.5, 0.62), 2: (0.15, 0.60), 3: (0.85, 0.60), 4: (0.5, 0.52)}
ALLIES = [BALLS[n] for n in (2, 3, 4)]
BOXES = [RP.box_of(e, ASP) for e in MOBS]
WV = RP._circles(WPS, RP.WP_R)

# ================================================================ 1. 弱點 → 宿主敵人
check("wp_hosts：4 個弱點各配到自己那隻小怪（0、1、2、3）", RP.wp_hosts(WV, BOXES) == [0, 1, 2, 3], RP.wp_hosts(WV, BOXES))
far = [(375.0, 900.0, RP.WP_R)]
check("wp_hosts：離所有框邊都 > WP_HOST_PAD_U 的弱點沒有宿主（-1）", RP.wp_hosts(far, BOXES) == [-1], RP.wp_hosts(far, BOXES))
b0 = BOXES[0]
mid = [(b0[0] + b0[2] + 30.0, b0[1], RP.WP_R)]
two = [b0, (b0[0] + 2 * b0[2] + 70.0, b0[1], b0[2], b0[3])]       # 兩個框之間：離第 1 個框邊 30u、第 2 個 40u
check("wp_hosts：兩隻都夠近時取離框邊近的那隻", RP.wp_hosts(mid, two) == [0], RP.wp_hosts(mid, two))
check("常數：WP_HOST_PAD_U＝40u（terrain 的 20u＋ONNX 框和 planner 小怪框的差約 20u）、FOCUS multi_wp 有 dwp／de 和 ally",
      RP.WP_HOST_PAD_U == 40.0 and {"dwp", "de", "ally", "wp"} <= set(RP.FOCUS["multi_wp"]) and RP.FOCUS["multi_wp"]["ally"] > 0)

# ================================================================ 2. _simulate：直接往上打第 3 隻（下緣有弱點）
NZ0 = dict(deg=0.0, pos=0.0, r=0.0)
bx = RP.bounds(ASP, F8)
st = (BOXES[2][0], 820.0)
args = (st, np.array([90.0]), 1, BOXES, "bounce", bx, 150.0 + 820.0 - BOXES[2][1], np.random.default_rng(0), NZ0, [], (), (), (), (),
        (), WV, [False] * 4, (), (), (), ())
r_off = RP._simulate(*args)
r_def = RP._simulate(*args, wp_all_enemies=False)
r_on = RP._simulate(*args, wp_all_enemies=True)
check("_simulate：wp_all_enemies=False 和不給一樣（11 個回傳值逐位元相同）",
      len(r_off) == len(r_def) == 11 and all(np.array_equal(a, b) for a, b in zip(r_off, r_def)))
check("_simulate：沒有 BOSS、關掉時撞小怪的弱點側不算（wp 0）；打開時算 1 次、記到第 3 個弱點（第 12 個回傳值）",
      float(r_off[7][0]) == 0.0 and float(r_on[7][0]) == 1.0 and len(r_on) == 12 and r_on[11][0].tolist() == [False, False, True, False],
      (r_off[7], r_on[7], r_on[11] if len(r_on) > 11 else None))
check("_simulate：打開時前 11 個回傳值除了弱點次數（第 8 個）都不變（不抽新的亂數、不改路線）",
      all(np.array_equal(a, b) for j, (a, b) in enumerate(zip(r_off, r_on[:11])) if j != 7))

# 只有 BOSS 的盤面：打開後 BOSS 弱點側照舊（同一份數字）
BOSS = [{"x": 0.5, "y": 0.30, "r": 0.12, "boss": True}]
bw = [{"x": 375.0, "y": 0.30 * 1334 + 70}]
pb_off = RP.plan((0.5, 0.62), ALLIES, BOSS, "bounce", ASP, "pin", field=F8, land={"weakpoints": bw}, robust=True, samples=20)
pb_on = RP.plan((0.5, 0.62), ALLIES, BOSS, "bounce", ASP, "pin", field=F8, land={"weakpoints": bw}, robust=True, samples=20, wp_all_enemies=True)
strip = lambda ps: [{k: v for k, v in p.items() if "distinct" not in k} for p in ps]
check("plan：只有 BOSS（pin 打法）時打開 wp_all_enemies，除了新加的 distinct 鍵整份結果不變（BOSS 弱點側規則照舊）",
      js(strip(pb_on)) == js(pb_off), (pb_on[:1], pb_off[:1]))

# ================================================================ 3. plan：關掉＝和改動前逐位元相同；打開有 distinct 鍵、找得到打 ≥2 弱點的方向
# 改動前（baf2f2a）同一個盤面、同參數的輸出（手動合成盤面；改動前跑出來存下的）
GOLD = [{"allies": 0.7, "best": 3, "best_boss": -1, "best_boss_hits": 0.0, "best_hits": 2.9, "boss": 0.0, "deg": 33.0, "hits": 5.9, "p25_boss": 0.0,
         "p25_hits": 3.0, "p25_score": 2.6, "reach": 1.0, "score": 4.15, "wp_hits": 0.0},
        {"allies": 1.3, "best": 2, "best_boss": -1, "best_boss_hits": 0.0, "best_hits": 2.4, "boss": 0.0, "deg": 231.0, "hits": 4.9, "p25_boss": 0.0,
         "p25_hits": 2.0, "p25_score": 2.8, "reach": 0.97, "score": 4.11, "wp_hits": 0.01},
        {"allies": 1.2, "best": 1, "best_boss": -1, "best_boss_hits": 0.0, "best_hits": 2.6, "boss": 0.0, "deg": 308.0, "hits": 5.1, "p25_boss": 0.0,
         "p25_hits": 2.0, "p25_score": 2.8, "reach": 0.96, "score": 4.1, "wp_hits": 0.03}]
GOLD_MOBS = [{"x": x, "y": y, "r": 0.075} for x, y in ((0.25, 0.25), (0.75, 0.25), (0.25, 0.42), (0.75, 0.42))]
GOLD_LAND = {"weakpoints": [{"x": 0.25 * 750, "y": 0.25 * 1334}, {"x": 0.75 * 750, "y": 0.25 * 1334}]}
g_def = RP.plan((0.5, 0.62), [(0.2, 0.6), (0.8, 0.6), (0.5, 0.5)], GOLD_MOBS, "bounce", ASP, "balance", field=F8, land=GOLD_LAND, robust=True, samples=20)
g_off = RP.plan((0.5, 0.62), [(0.2, 0.6), (0.8, 0.6), (0.5, 0.5)], GOLD_MOBS, "bounce", ASP, "balance", field=F8, land=GOLD_LAND, robust=True, samples=20,
                wp_all_enemies=False)
check("plan：wp_all_enemies 關掉（預設／False）時和改動前的輸出逐位元相同、沒有 distinct 鍵", js(g_def) == js(GOLD) and js(g_off) == js(GOLD), g_def)

p_on = RP.plan(BALLS[1], ALLIES, MOBS, "bounce", ASP, "multi_wp", field=F8, land=LAND, robust=True, top=4, wp_all_enemies=True)
check("plan(multi_wp, wp_all_enemies)：每個結果都有 distinct_wp／distinct_enemies／p25_distinct_*",
      p_on and all({"distinct_wp", "distinct_enemies", "p25_distinct_wp", "p25_distinct_enemies"} <= set(p) for p in p_on), p_on[:1])
best = max(p_on, key=lambda p: p["distinct_wp"])
check("plan(multi_wp)：有方向平均打到 ≥1.5 個不同弱點、≥1.5 隻不同敵人", best["distinct_wp"] >= 1.5 and best["distinct_enemies"] >= 1.5, best)
nom = SM.nominal(BALLS[1], best["deg"], MOBS, "bounce", ASP, F8, LAND, (),
                 SM._plan_path(BALLS[1], best["deg"], MOBS, "bounce", ASP, F8, LAND, ()), wp_all_enemies=True)
check(f"nominal(wp_all_enemies)：{best['deg']:.0f}° 零誤差標稱線打到 ≥2 個不同弱點、≥2 隻不同敵人（都是帶弱點的）",
      nom["dwp"] >= 2 and nom["de"] >= 2 and nom["dte"] >= 2, nom)
nom0 = SM.nominal(BALLS[1], best["deg"], MOBS, "bounce", ASP, F8, LAND, (),
                  SM._plan_path(BALLS[1], best["deg"], MOBS, "bounce", ASP, F8, LAND, ()))
check("nominal：不給 wp_all_enemies 時沒有 dwp／de／dte 鍵（和以前一樣）", not ({"dwp", "de", "dte"} & set(nom0)), nom0)
p_noflag = RP.plan(BALLS[1], ALLIES, MOBS, "bounce", ASP, "multi_wp", field=F8, land=LAND, robust=True, top=2)
check("plan：focus=multi_wp 但沒開 wp_all_enemies 時沒有 distinct 鍵（dwp／de 權重不作用）",
      all("distinct_wp" not in p for p in p_noflag), p_noflag[:1])

# ================================================================ 4. smart：只有 weakpoint_first 才走 multi_wp
SP = SM.stage_priority
check("stage_priority：smart_rules.priority＝weakpoint_first 認得；攻略原句推不出 weakpoint_first（GUIDE_RULES 沒有）",
      SP({"smart_rules": {"priority": "weakpoint_first"}}) == ("weakpoint_first", "關卡設定 smart_rules.priority＝weakpoint_first")
      and all(p != "weakpoint_first" for _, p in SM.GUIDE_RULES) and "weakpoint_first" in SM.PRIORITIES and "multi_wp" in SM.MODES)


def dec(kind, pri="auto", targets=MOBS, land=LAND, me=1, balls=BALLS):
    return SM.decide(targets, land, kind, (), me, balls, F8, ASP, priority=pri, rule_src="測試")


a_b, _ = dec("bounce")
w_b, _ = dec("bounce", "weakpoint_first")
w_p, _ = dec("pierce", "weakpoint_first")
check("小怪波 auto（反射）：不走 multi_wp（照舊先撞兩個隊友）", a_b and a_b["mode"] == "combo", a_b and a_b["mode"])
check("小怪波 weakpoint_first（反射）：mode＝multi_wp，標稱線 claim＝mwp、打到 ≥2 個不同弱點",
      w_b and w_b["mode"] == "multi_wp" and w_b["nominal"]["claim"] == "mwp" and w_b["nominal"]["by_kind"]["bounce"]["dwp"] >= 2,
      w_b and (w_b["mode"], w_b.get("nominal")))
check("　why（繁中）寫關卡優先序、平均不同弱點／敵人、標稱線打到的不同弱點與敵人數",
      w_b and "多弱點同時打" in w_b["why"] and "不同弱點" in w_b["why"] and "不同敵人" in w_b["why"] and "標稱線" in w_b["why"]
      and f"打到不同弱點 {w_b['nominal']['by_kind']['bounce']['dwp']} 個" in w_b["why"], w_b and w_b["why"])
check("　結果有 distinct_wp／distinct_enemies，能轉 JSON", w_b and "distinct_wp" in w_b and "distinct_enemies" in w_b
      and json.dumps(w_b, allow_nan=False) is not None)
check("小怪波 weakpoint_first（貫通）：也走 multi_wp（貫通穿最多不同弱點），why 寫貫通的規則",
      w_p and w_p["mode"] == "multi_wp" and "貫通球心穿進弱點才算" in w_p["why"], w_p and (w_p["mode"], w_p["why"]))
nw_a, _ = dec("bounce", "auto", land={})
nw_w, _ = dec("bounce", "weakpoint_first", land={})
check("小怪波 weakpoint_first 但沒看到弱點：不適用，和 auto 同方向同 mode，why 寫「沒看到弱點」",
      nw_a and nw_w and (nw_w["deg"], nw_w["mode"]) == (nw_a["deg"], nw_a["mode"]) and "沒看到弱點" in nw_w["why"], nw_w and nw_w["why"])
uk_a, _ = dec("", "auto")
uk_w, _ = dec("", "weakpoint_first")
check("小怪波 weakpoint_first 但球型未知：不適用，和 auto 同方向同 mode",
      uk_a and uk_w and (uk_w["deg"], uk_w["mode"]) == (uk_a["deg"], uk_a["mode"]) and "球型未知" in uk_w["why"], uk_w and uk_w["why"])

# 退路順序：multi_wp（原門檻 → 放寬層）→ clear_balance → combo
_saved = (SM.MWP_MULTI_MIN, SM.CLEAR_HITS_MIN, SM.MWP_RELAX_WP_HITS)
try:
    SM.MWP_MULTI_MIN = 99.0
    f0, _ = dec("bounce", "weakpoint_first")          # 原門檻過不了、放寬層還在
    SM.MWP_RELAX_WP_HITS = 99.0
    f1, _ = dec("bounce", "weakpoint_first")
    SM.CLEAR_HITS_MIN = 99.0
    f2, _ = dec("bounce", "weakpoint_first")
finally:
    SM.MWP_MULTI_MIN, SM.CLEAR_HITS_MIN, SM.MWP_RELAX_WP_HITS = _saved
check("退路：原門檻過不了但放寬層過（合成盤面）→ 仍是 multi_wp，claim＝mwp_side、標稱線真的打到弱點，why 寫放寬門檻",
      f0 and f0["mode"] == "multi_wp" and f0["nominal"]["claim"] == "mwp_side" and f0["nominal"]["by_kind"]["bounce"]["dwp"] >= 1
      and "放寬門檻" in f0["why"] and f0["wp_hits"] >= SM.MWP_RELAX_WP_HITS, f0 and (f0["mode"], f0["why"]))
check("退路：多弱點線過不了門檻 → clear_balance（why 先寫多弱點線不夠穩）",
      f1 and f1["mode"] == "clear_balance" and "多弱點線不夠穩" in f1["why"], f1 and (f1["mode"], f1["why"]))
check("退路：多弱點、清怪都不行 → combo（why 依序寫多弱點線、清怪線不夠穩）",
      f2 and f2["mode"] == "combo" and 0 <= f2["why"].find("多弱點線不夠穩") < f2["why"].find("清怪線不夠穩"), f2 and (f2["mode"], f2["why"]))

# ================================================================ 5. BOSS 戰（真實截圖 kemono_boss1）
FULL = (0.0, 0.0, 1.0, 1.0)
a = V.load(os.path.join(FX, "board", "kemono_boss1.jpg"), FULL)
kb_asp = a.shape[1] / a.shape[0]
kb_balls = {n: (V.ball_x(n, x), y) for n, (x, y, v) in V.find_labels(a).items()}
kb_t, kb_l = SM.scene(a, "kemono")


def kdec(kind, pri="auto", me=1):
    return SM.decide(kb_t, kb_l, kind, (), me, kb_balls, F8, kb_asp, priority=pri, rule_src="測試")


ka, _ = kdec("bounce")
kw, _ = kdec("bounce", "weakpoint_first")
check("BOSS 戰＋反射：weakpoint_first 照舊先 bounce_pin，方向、整份數字和 auto 一樣（只多 why 的關卡優先序）",
      ka and kw and ka["mode"] == kw["mode"] == "bounce_pin"
      and js({k: v for k, v in kw.items() if k != "why"}) == js({k: v for k, v in ka.items() if k != "why"})
      and "多弱點同時打" in kw["why"], (ka and ka["mode"], kw and kw["mode"]))
kpa, _ = kdec("pierce")
kpw, _ = kdec("pierce", "weakpoint_first")
check("BOSS 戰＋貫通：weakpoint_first 不適用，和 auto 同方向同 mode，why 寫不適用",
      kpa and kpw and (kpw["deg"], kpw["mode"]) == (kpa["deg"], kpa["mode"]) and "這一發不適用" in kpw["why"], kpw and kpw["why"])
_saved = (SM.PIN_BOSS_MIN, SM._combo)
try:
    SM.PIN_BOSS_MIN = 99.0
    SM._combo = lambda *a_, **k_: None
    kn_a, why_a = kdec("bounce")
    kn_w, why_w = kdec("bounce", "weakpoint_first")
finally:
    SM.PIN_BOSS_MIN, SM._combo = _saved
check("BOSS 戰＋反射退路：卡點、撞兩個隊友都不行時 auto 無解；weakpoint_first 再找 clear_balance（順序 bounce_pin → combo → clear_balance）",
      kn_a is None and kn_w and kn_w["mode"] == "clear_balance"
      and 0 <= kn_w["why"].find("沒有穩健的 BOSS 卡點") < kn_w["why"].find("撞兩個隊友找不到"), (why_a, kn_w and kn_w["why"]))

# ================================================================ 5b. 實機回歸：2026-12-10 20:49:27 main16pm xmas_santathese BATTLE 2（全反射、第 4 顆）
# 當時 224°（刷弱點 1.58、不同弱點 1.32、不同敵人 2.08、p25_distinct_wp 1）被「平均不同弱點 ≥MWP_MULTI_MIN 1.5」擋掉，
# 退回刷弱點 0.18 的 143° clear_balance。輸入照 .debug_captures/shots/shots.jsonl（run 20261210-204703、dev main16pm、n 1）的
# route.targets（含倒數 1 威脅怪的 weight 2.5）、route.wps、balls、aspect **手動重建**；洞是同一張 _001_before.jpg 用 scene() 認到的
# （ONNX hole 1 個；帶這個洞時 224° 的 plan 數字和當時紀錄逐位相同）。不直接重播 JPG：存下來的 JPG 重跑 scene() 血條只找到 1 隻
# 小怪、沒認到倒數 1，會選別的方向（當時用的是無損截圖）。
LV_T = [{"x": 0.9053, "y": 0.4874, "r": 0.0749, "hp": 0.91, "bar_x": 0.9053, "bar_y": 0.5337, "cd": None, "cds": [], "urgent": False},
        {"x": 0.316, "y": 0.6368, "r": 0.0733, "hp": 0.95, "bar_x": 0.316, "bar_y": 0.6822, "cd": None, "cds": [], "urgent": False},
        {"x": 0.6264, "y": 0.216, "r": 0.0906, "hp": None, "src": "onnx", "conf": 0.88, "cd": None, "cds": [], "urgent": False},
        {"x": 0.1224, "y": 0.3676, "r": 0.0959, "hp": None, "src": "onnx", "conf": 0.869, "cd": 1, "cds": [1], "urgent": True, "weight": 2.5}]
LV_LAND = {"holes": [{"x": 212.7, "y": 428.0, "v": 0.565, "src": "onnx"}],
           "weakpoints": [{"x": 231.1, "y": 971.3, "v": 0.848}, {"x": 148.9, "y": 592.0, "v": 0.816},
                          {"x": 598.3, "y": 764.1, "v": 0.741}, {"x": 477.7, "y": 406.8, "v": 0.72}]}
LV_BALLS = {3: (0.6967, 0.3982), 4: (0.9147, 0.6681), 1: (0.8037, 0.2601), 2: (0.3338, 0.5025)}
LV_F = PROFILES["main16pm"]["field"]
LV_ASP = 0.46          # shots.jsonl 的 aspect（main16pm 552／1200）


def lv_dec():
    return SM.decide([dict(e) for e in LV_T], LV_LAND, "bounce", (), 4, LV_BALLS, LV_F, LV_ASP, priority="weakpoint_first",
                     rule_src="關卡設定 smart_rules.priority＝weakpoint_first")


lv_ps = RP.plan(LV_BALLS[4], [LV_BALLS[n] for n in (3, 1, 2)], LV_T, "bounce", LV_ASP, "multi_wp", field=LV_F, land=LV_LAND, robust=True,
                top=SM.PLAN_TOP, wp_all_enemies=True)
lv0 = lv_ps[0] if lv_ps else {}
check("實機重建 12/10 main16pm：multi_wp 第一名 224°，數字和當時紀錄相同（刷弱點 1.58、不同弱點 1.32、不同敵人 2.08、p25 不同弱點 1）",
      lv0.get("deg") == 224.0 and (lv0.get("wp_hits"), lv0.get("distinct_wp"), lv0.get("distinct_enemies"), lv0.get("p25_distinct_wp"))
      == (1.58, 1.32, 2.08, 1.0), lv0)
_saved = SM.MWP_RELAX_WP_HITS
try:
    SM.MWP_RELAX_WP_HITS = 99.0                       # 關掉放寬層＝改動前的行為
    lv_old, _ = lv_dec()
finally:
    SM.MWP_RELAX_WP_HITS = _saved
check("實機重建：關掉放寬層時重現當晚的退路（clear_balance 143°、刷弱點 <0.3，why 寫 224° 多弱點線不夠穩）",
      lv_old and lv_old["mode"] == "clear_balance" and lv_old["deg"] == 143.0 and lv_old["wp_hits"] < 0.3
      and "多弱點線不夠穩（最好的 224°" in lv_old["why"], lv_old and (lv_old["mode"], lv_old["deg"], lv_old["why"]))
lv, lv_why = lv_dec()
lv_nom = (lv or {}).get("nominal", {}).get("by_kind", {}).get("bounce", {})
check("實機重建：放寬層採用 multi_wp 224°（刷弱點 ≥1.5），標稱線（零誤差）真的打到 ≥1 個弱點（claim＝mwp_side）",
      lv and lv["mode"] == "multi_wp" and abs(lv["deg"] - 224.0) <= 2 and lv["wp_hits"] >= 1.5
      and lv["nominal"]["claim"] == "mwp_side" and lv_nom.get("dwp", 0) >= 1, lv and (lv["mode"], lv["deg"], lv.get("nominal")) or lv_why)
check("　why 寫放寬門檻與標稱線打到的弱點數；倒數 1 威脅怪照寫",
      lv and "用放寬門檻" in lv["why"] and "放寬門檻：刷弱點 ≥1 次" in lv["why"] and f"打到不同弱點 {lv_nom.get('dwp')} 個" in lv["why"]
      and "倒數 1 威脅怪" in lv["why"], lv and lv["why"])
# 那個 ONNX 洞（212.7, 428）其實是灰框愛心板（terrain 的愛心板樣板在同一張圖認到 (210, 424)、(550, 1010)，洞不再出現）：
# 換成「沒有洞、兩塊愛心板、HP 未知」也要走 multi_wp 放寬層（不依賴那個誤認的洞；HP 未知不觸發踩板）
LV_LAND2 = {"weakpoints": LV_LAND["weakpoints"], "holes": [],
            "hearts": [{"x": 210.0, "y": 424.0, "r": 45.0, "v": 0.998, "kind": "panel"}, {"x": 550.0, "y": 1010.0, "r": 45.0, "v": 0.994, "kind": "panel"}]}
lv2, lv2_why = SM.decide([dict(e) for e in LV_T], LV_LAND2, "bounce", (), 4, LV_BALLS, LV_F, LV_ASP, priority="weakpoint_first", rule_src="測試",
                         hp={"ratio": 0.518, "low": False, "at_least": True})
check("實機重建（沒有誤認的洞、有兩塊愛心板、HP「至少 52%」）：仍是 multi_wp（刷弱點 ≥1.5、標稱線打到弱點），不踩板",
      lv2 and lv2["mode"] == "multi_wp" and lv2["wp_hits"] >= 1.5 and lv2["nominal"]["by_kind"]["bounce"]["dwp"] >= 1,
      lv2 and (lv2["mode"], lv2["deg"], lv2["why"][:200]) or lv2_why)
check("　放寬層不收「只碰到帶弱點的敵人、沒打到弱點」的標稱線（mwp_side 只看 dwp）",
      SM.nom_count({"dwp": 0, "dte": 2}, "mwp_side", {}) == 0 and SM.nom_count({"dwp": 0, "dte": 2}, "mwp", {}) == 2
      and SM.nom_count({"dwp": 2, "dte": 3}, "mwp_side", {}) == 2)
# 原門檻有候選過時永遠先用原門檻（放寬層不搶）：合成盤面的結果和放寬層關掉時一樣
_saved = SM.MWP_RELAX_WP_HITS
try:
    SM.MWP_RELAX_WP_HITS = 99.0
    w_b_norelax, _ = dec("bounce", "weakpoint_first")
finally:
    SM.MWP_RELAX_WP_HITS = _saved
check("原門檻過得了的盤面（合成）：放寬層開不開結果整份相同（claim 仍是 mwp）",
      w_b and w_b_norelax and js(w_b) == js(w_b_norelax) and w_b["nominal"]["claim"] == "mwp", (w_b and w_b["deg"], w_b_norelax and w_b_norelax["deg"]))

# ================================================================ 6. 關卡檔 smart_rules 傳得到 plan_smart（單人 loop、連線 farm_coop 都用 load_stage 的 dict）
tmp = tempfile.mkdtemp(prefix="ms_stages_")
base = {"engine": "unified", "quest_name": "測試關", "nav": {"source": "event", "list_kw": ["測試"], "title_kw": "測試"},
        "aim": "smart", "route": {"focus": "balance", "kinds": ["bounce"] * 4}}
json.dump(dict(base, smart_rules={"priority": "weakpoint_first"}), open(os.path.join(tmp, "wf.json"), "w", encoding="utf-8"), ensure_ascii=False)
json.dump(dict(base, guide={"rules": ["清完小怪再集中打 BOSS。"]}), open(os.path.join(tmp, "plain.json"), "w", encoding="utf-8"), ensure_ascii=False)
_dir = E.STAGES_DIR
try:
    E.STAGES_DIR = tmp
    st_wf, st_plain = E.load_stage("wf"), E.load_stage("plain")
finally:
    E.STAGES_DIR = _dir
check("load_stage：關卡檔有 smart_rules 就帶上（stage_priority 認得 weakpoint_first）",
      st_wf and st_wf.get("smart_rules") == {"priority": "weakpoint_first"} and SP(st_wf)[0] == "weakpoint_first", st_wf)
check("load_stage：沒有 smart_rules 的關卡沒有這個鍵；guide 刻意不帶（現有關卡維持 auto）",
      st_plain and "smart_rules" not in st_plain and "guide" not in st_plain and SP(st_plain) == ("auto", ""), st_plain)


class FakeDev:
    profile = {"field": F8}
    rect = FULL
    last_png = os.path.join(FX, "board", "kemono_boss1.jpg")

    def aspect(self):
        return kb_asp


_seen = {}
_orig = SM.decide
SM.decide = lambda *a_, **kw_: (_seen.update(kw_), (None, "spy"))[1]
try:
    SM.plan_smart(FakeDev(), st_wf, 1, kb_balls, "", "")          # 連線 farm_coop 的呼叫方式（account、helper 空字串）
finally:
    SM.decide = _orig
check("plan_smart（連線的呼叫方式）：load_stage 帶的 smart_rules 傳進 decide 的 priority＝weakpoint_first",
      _seen.get("priority") == "weakpoint_first" and "smart_rules" in _seen.get("rule_src", ""), _seen)

print("全部通過" if not bad else f"{bad} 項失敗")
sys.exit(1 if bad else 0)
