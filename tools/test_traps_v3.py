"""地雷／傷害壁避讓（2026-12-10，board_v3 準備）：terrain 的 mines／damage_walls、planner 的軟扣分（MINE_PENALTY／DW_PENALTY）、
能力（飛行 "fly"、反傷害壁 "dw"；舊代碼 "mine" 2026-12-11 起＝掃雷 ms，見 test_terrain_policy.py）、smart 的 why。全部用合成輸入（BoardDetections 手做、合成敵人與地形），
只有 find_universal 需要一張真實截圖當底圖（tools/fixtures/bond/20261104-224806/iphone8/094.png，地形樣板比對用；不碰手機）。

重點：
- 空的 mines／damage_walls（或沒有這兩個鍵）時 plan／_simulate／nominal 逐位元不變。
- 扣分只影響排序、不會讓本來有解的盤面變成無解（plan 的 v<=0 過濾看的是扣分前的 gain；smart._plan 同）。
- 起點就碰到的地雷（每個方向都一樣）不算。
"""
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
from ms.battle import detector as DT  # noqa: E402
from ms.battle import planner as RP  # noqa: E402
from ms.battle import smart as SM  # noqa: E402
from ms.battle import terrain as TR  # noqa: E402
from ms.battle import view as V  # noqa: E402
from ms.core.devices import PROFILES  # noqa: E402

bad = 0


def check(name, ok, info=""):
    global bad
    bad += not ok
    print(("✅ " if ok else "❌ ") + name + ("" if ok else f"：{info}"))


H8, F8 = 1334.0, PROFILES["iphone8"]["field"]
ASP = 750 / 1334
x0u, x1u, y0u, y1u = RP.bounds(ASP, F8)


def gbox(cx, cy, hw, hh, conf=0.8, H=H8):
    """u（寬 750 的像素）→ detector 格式的框（0～1）。"""
    return {"x": cx / 750, "y": cy / H, "x0": (cx - hw) / 750, "y0": (cy - hh) / H, "x1": (cx + hw) / 750, "y1": (cy + hh) / H,
            "w": 2 * hw / 750, "h": 2 * hh / H, "conf": conf}


# ================================================================ 1. terrain
check("常數：ONNX_MINE_MIN 0.45、ONNX_CONF 有 mine、board_v3 弱點門檻 0.50、NEW_KEYS 有 mines",
      TR.ONNX_MINE_MIN == 0.45 and TR.ONNX_CONF.get("mine") == TR.ONNX_MINE_MIN
      and TR.ONNX_WEAKPOINT_MIN_BY_MODEL.get("board_v3.onnx") == 0.50 and "mines" in TR.NEW_KEYS)
check("smart.det_conf 帶 mine、damage_wall 門檻（給 detect_board，v3 可靠時才會進 by_class）",
      SM.det_conf().get("mine") == TR.ONNX_MINE_MIN and SM.det_conf().get("damage_wall") == TR.ONNX_DAMAGE_WALL_MIN)

a8 = V.load(os.path.join(ROOT, "tools", "fixtures", "bond", "20261104-224806", "iphone8", "094.png"), PROFILES["iphone8"]["rect"])
check("底圖是 iPhone 8 的 750×1334", a8.shape[:2] == (1334, 750), a8.shape)
mines_in = [gbox(200, 400, 28, 28, 0.62), gbox(500, 600, 26, 30, 0.40), gbox(300, 700, 25, 25, 0.9)]
# 左牆一條火牆被 YOLO 切成兩段重疊的框（150～520、480～900）；上牆一條（場中間的長條不是牆）
dw_in = [gbox(18, 335, 18, 185, 0.7), gbox(18, 690, 18, 210, 0.6), gbox(375, y0u - 40, 200, 12, 0.8), gbox(375, 500, 150, 10, 0.9)]
syn = DT.BoardDetections({"mine": mines_in, "damage_wall": dw_in}, ok=True, model="board_v3.onnx")
land = TR.find_universal(a8, "", det=syn)
ms_ = land["mines"]
check("find_universal：mines 只收信心 >= 0.45 的（0.40 那個不算），{x, y, r, v}，r＝框半寬、半高平均",
      len(ms_) == 2 and abs(ms_[0]["x"] - 200) < 0.2 and abs(ms_[0]["y"] - 400) < 0.2 and abs(ms_[0]["r"] - 28) < 0.2
      and ms_[0]["v"] == 0.62 and abs(ms_[1]["r"] - 25) < 0.2, ms_)
dws = land["damage_walls"]
seg0 = TR.wall_segments(dw_in, 750, H8, F8)
check("傷害壁：同一面牆重疊的兩段合併成一段（左 150～900）、上牆一段；場中間的長條不算",
      [s["side"] for s in seg0] == ["left", "top"] and abs(seg0[0]["lo"] - 150) < 0.2 and abs(seg0[0]["hi"] - 900) < 0.2
      and seg0[0]["v"] == 0.7, seg0)
check("　find_universal：左牆框到 88% → 補成整面；上牆只有 53% → 照原樣；底圖沒有火牆（參考色是背景）不會多認別面",
      [s["side"] for s in dws] == ["left", "top"] and dws[0]["lo"] <= y0u and dws[0]["hi"] >= y1u and dws[0]["v"] == 0.7 and dws[1] == seg0[1], dws)
segs = TR.wall_segments([gbox(18, 300, 18, 100), gbox(18, 700, 18, 100)], 750, H8, F8)
check("傷害壁：同一面牆不重疊（差 200u）的兩段不合併", [(s["lo"], s["hi"]) for s in segs] == [(200.0, 400.0), (600.0, 800.0)], segs)
check("舊測資：四面牆各一段的順序照舊（上、左、右、下）",
      [s["side"] for s in TR.wall_segments([gbox(375, y0u - 40, 200, 12), gbox(x0u - 40, 600, 12, 150), gbox(x1u + 30, 500, 15, 100),
                                             gbox(375, y1u + 40, 100, 10)], 750, H8, F8)] == ["top", "left", "right", "bottom"])
# 不依離球多近過濾：v3 的 mine 框都是綠色齒輪，真的地雷常貼在停下來的球旁邊（58～78u）
balls = {1: (200 / 750, 470 / 1334), 2: (600 / 750, 900 / 1334)}       # 第 1 顆離 (200, 400) 70u
land_b = TR.find_universal(a8, "", det=syn, balls=balls)
check("給 balls 時地雷照收（貼在球旁邊的也算），和沒給 balls 一樣", land_b["mines"] == land["mines"], land_b["mines"])
v2syn = DT.BoardDetections({"weakpoint": [gbox(375, 300, 20, 20, 0.45)], "boss": [gbox(375, 300, 120, 120, 0.9)]},
                           ok=True, model="board_v3.onnx")
check("board_v3 的弱點門檻跟 v2 一樣 0.50（0.45 不收）", TR.find_universal(a8, "", det=v2syn)["weakpoints"] == [])
off = TR.find_universal(a8, "", det=DT.BoardDetections({}, ok=False))
check("ONNX 沒跑：mines 鍵在、是空的", off["mines"] == [] and off["damage_walls"] == [])

# ---------- 補漏掉的牆（complete_walls，真實截圖 tools/fixtures/damage_walls_1213/） ----------
DWX = os.path.join(ROOT, "tools", "fixtures", "damage_walls_1213")
for fr in json.load(open(os.path.join(DWX, "labels.json"), encoding="utf-8"))["frames"]:
    prof = PROFILES[fr["dev"]]
    ad = V.load(os.path.join(DWX, fr["file"]), prof["rect"])
    det = V.detect_board(ad, SM.det_conf())
    bx = RP.bounds(ad.shape[1] / ad.shape[0], prof["field"])
    raw = TR.wall_segments(det["damage_wall"], ad.shape[1], ad.shape[0], prof["field"])
    got = TR.find_universal(ad, fr["stage"], det=det)["damage_walls"]
    full = all(s["lo"] <= bx[2 if s["side"] in ("left", "right") else 0] and s["hi"] >= bx[3 if s["side"] in ("left", "right") else 1] for s in got)
    check(f"{fr['file'][:-11]}（{fr['stage']}）：ONNX 認到 {[s['side'] for s in raw]} → {[s['side'] for s in got]}，和人工標註相同、每面都是整面",
          sorted(s["side"] for s in got) == fr["walls"] and full and not (fr["walls"] == [] and got), got)
# 轉場（2026-12-14）：真實停球圖 20261213-210654_002_end，上牆正往上滑出畫面（框中心在牆面外 31u），牆帶取到的參考色是木地板，
# 左邊的地板就被補成傷害壁。參考牆不在它該在的牆面裡側時不拿來當參考。圖重壓 q85；同一場 iphone8 234007_004、091623_001 是同類轉場。
_sl = V.load(os.path.join(DWX, "iphone8_20261213-210654_002_end.jpg"), PROFILES["iphone8"]["rect"])
_sd = V.detect_board(_sl, SM.det_conf())["damage_wall"]
_sw = TR.find_universal(_sl, "xmas_queen", det=V.detect_board(_sl, SM.det_conf()))["damage_walls"]
check(f"轉場停球圖：ONNX 只認到滑出去的上牆（框中心 y {[round((b['y0'] + b['y1']) / 2 * H8, 1) for b in _sd]}，牆面 {y0u - 40:.1f}）→ 不拿它當參考、不多補左牆",
      len(_sd) == 1 and (_sd[0]["y0"] + _sd[0]["y1"]) / 2 * H8 < y0u - 40 and [w["side"] for w in _sw] == ["top"] and not any(w.get("src") for w in _sw), _sw)
_out, _in = gbox(375, y0u - 40 - 10, 340, 12, 0.8), gbox(375, y0u - 40 + 17, 340, 12, 0.8)
check("　框中心在牆面外：那一段標 off；在裡側（正常最小 17u）：沒有這個鍵、輸出和以前一樣",
      TR.wall_segments([_out], 750, H8, F8)[0].get("off") is True and "off" not in TR.wall_segments([_in], 750, H8, F8)[0],
      (TR.wall_segments([_out], 750, H8, F8), TR.wall_segments([_in], 750, H8, F8)))
check("　同一面牆有一段正常、一段滑出去：合併後照樣能當參考（不標 off）", "off" not in TR.wall_segments([_out, _in], 750, H8, F8)[0]
      and "off" not in TR.wall_segments([_in, _out], 750, H8, F8)[0])
check("補牆：沒有任何一面過門檻時原樣回傳、不看圖", TR.complete_walls(None, [], F8) == [])
_one = [{"side": "left", "lo": 300.0, "hi": 600.0, "v": 0.8}]
check("補牆：只蓋到三成五的牆不補滿（可能真的只有一段；全黑的圖也不會多認別面）",
      TR.complete_walls(np.zeros((1334, 750, 3), "int16"), _one, F8) == _one, TR.complete_walls(np.zeros((1334, 750, 3), "int16"), _one, F8))

# ================================================================ 2. planner
START = (375 / 750, 900 / 1334)
SU = RP.to_u(*START, ASP)
foe = [{"x": 375 / 750, "y": 330 / 1334, "r": 0.07}]
NZ0 = dict(deg=0.0, pos=0.0, r=0.0)

# 2a. 空的 → 逐位元相同
p0 = RP.plan(START, [], foe, "pierce", ASP, "balance", field=F8, robust=True)
for nm, ld in (("land={}", {}), ("mines=[]、damage_walls=[]", {"mines": [], "damage_walls": []})):
    check(f"plan：{nm} 和沒給 land 逐位元相同（沒有 mine_hits／dw_hits／gain 欄位）",
          json.dumps(RP.plan(START, [], foe, "pierce", ASP, "balance", field=F8, land=ld, robust=True)) == json.dumps(p0)
          and "mine_hits" not in p0[0] and "gain" not in p0[0])
pu = RP.plan(START, [], foe, "", ASP, "balance", field=F8, robust=True)
check("plan（球型未知）：mines=[] 逐位元相同",
      json.dumps(RP.plan(START, [], foe, "", ASP, "balance", field=F8, land={"mines": []}, robust=True)) == json.dumps(pu))
r_old = RP._simulate(SU, np.array([90.0, 45.0]), 3, [RP.box_of(foe[0], ASP)], "bounce", RP.bounds(ASP, F8), None,
                     np.random.default_rng(5), RP.NOISE, [])
r_new = RP._simulate(SU, np.array([90.0, 45.0]), 3, [RP.box_of(foe[0], ASP)], "bounce", RP.bounds(ASP, F8), None,
                     np.random.default_rng(5), RP.NOISE, [], mines=())
check("_simulate：mines=() 前 10 個回傳值逐位元相同，第 11 個是 (n, 0) 的空陣列",
      all(np.array_equal(x, y) for x, y in zip(r_old[:10], r_new[:10])) and r_new[10].shape == (6, 0))

# 2b. 正上方的路上放一個地雷：有等價的不經過地雷的路線時要避開
MN = {"mines": [{"x": 375.0, "y": 560.0, "r": 28.0, "v": 0.9}]}
r_m = RP._simulate(SU, np.array([90.0, 0.0]), 1, [], "pierce", RP.bounds(ASP, F8), 300.0, np.random.default_rng(0), NZ0, [],
                   mines=RP.mines_of(MN, ()))
check("_simulate：往上的線經過地雷算 1 次，往右的 0 次", r_m[10].sum(1).tolist() == [1, 0], r_m[10])
r_m2 = RP._simulate(SU, np.array([90.0]), 1, [], "pierce", RP.bounds(ASP, F8), 1400.0, np.random.default_rng(0), NZ0, [],
                    mines=RP.mines_of(MN, ()))
check("_simulate：同一條線上下來回經過同一個地雷只算 1 次（每條路每個地雷最多一次）", int(r_m2[10].sum()) == 1, r_m2[10])


def mine_of(deg, ld=MN, kind="pierce"):
    """這個方向（照 PATHS 抽路程、加誤差 25 條）平均經過幾個地雷。"""
    return float(np.mean(RP._simulate(SU, np.array([deg]), 25, [RP.box_of(foe[0], ASP)], kind, RP.bounds(ASP, F8), None,
                                      np.random.default_rng(3), RP.NOISE, [], mines=RP.mines_of(ld, ()))[10].sum(1)))


pm = RP.plan(START, [], foe, "pierce", ASP, "balance", field=F8, land=MN, robust=True)
check("有地雷：選的方向平均經過地雷比不管地雷時選的少，結果帶 mine_hits、gain",
      "mine_hits" in pm[0] and "gain" in pm[0] and mine_of(pm[0]["deg"]) < mine_of(p0[0]["deg"]),
      (p0[0]["deg"], mine_of(p0[0]["deg"]), pm[0]))
bs, ws = SM.decide(foe, MN, "pierce", (), 1, {1: START}, F8, ASP)
check("只有一條好路而且上面有地雷：smart 的門檻（碰到機率 ≥80%）照樣成立，選的線碰得到敵人（扣分不會讓它放棄目標）",
      bs is not None and bs["reach"] >= SM.CLEAR_REACH_MIN and bs["nominal"]["by_kind"]["pierce"]["hits"] >= 1, (bs and bs["why"]) or ws)
# 等價的兩條路（左右對稱兩隻小怪）：把地雷放在不管地雷時選的那條路上 → 改走另一條，一樣碰得到敵人
two = [{"x": 230 / 750, "y": 330 / 1334, "r": 0.07}, {"x": 520 / 750, "y": 330 / 1334, "r": 0.07}]
q0 = RP.plan(START, [], two, "pierce", ASP, "balance", field=F8, robust=True)
d0 = math.radians(q0[0]["deg"])
MQ = {"mines": [{"x": SU[0] + 200 * math.cos(d0), "y": SU[1] - 200 * math.sin(d0), "r": 28.0, "v": 0.9}]}
q1 = RP.plan(START, [], two, "pierce", ASP, "balance", field=F8, land=MQ, robust=True)
mq = lambda d: float(np.mean(RP._simulate(SU, np.array([d]), 25, [RP.box_of(e, ASP) for e in two], "pierce", RP.bounds(ASP, F8), None,
                                          np.random.default_rng(3), RP.NOISE, [], mines=RP.mines_of(MQ, ()))[10].sum(1)))
check("有等價的沒地雷路線：改選沒地雷的那條（平均踩雷變少、方向差 ≥12°），碰敵人機率 ≥80%、平均碰敵人 ≥1",
      mq(q1[0]["deg"]) < mq(q0[0]["deg"]) and abs((q1[0]["deg"] - q0[0]["deg"] + 180) % 360 - 180) >= 12
      and q1[0]["reach"] >= 0.8 and q1[0]["hits"] >= 1.0 and q1[0]["mine_hits"] < 0.2,
      (q0[0]["deg"], mq(q0[0]["deg"]), q1[0]))
check("有能力 fly（飛行）：mines_of 是空的、plan 和沒有地雷逐位元相同",
      RP.mines_of(MN, ("fly",)) == []
      and json.dumps(RP.plan(START, [], foe, "pierce", ASP, "balance", field=F8, land=MN, skills=("fly",), robust=True)) == json.dumps(p0))
# 2026-12-11：舊代碼 "mine"（反地雷）＝掃雷 ms（ms/battle/skills.py）：地雷不扣分（mines_of 空的、沒有 mine_hits／gain），
# 但會撿起來增傷（terrain_policy 的 damage_buff），所以 plan 和沒有地雷不再相同，多 ms_buff_hits（細節見 tools/test_terrain_policy.py）
pm_ms = RP.plan(START, [], foe, "pierce", ASP, "balance", field=F8, land=MN, skills=("mine",), robust=True)
check("有能力 mine（舊代碼＝掃雷）：mines_of 是空的、不扣分（沒有 mine_hits／gain），往上的線撿地雷增傷（ms_buff_hits > 0）",
      RP.mines_of(MN, ("mine",)) == [] and "mine_hits" not in pm_ms[0] and "gain" not in pm_ms[0]
      and pm_ms[0].get("ms_buff_hits", 0) > 0, pm_ms[:1])
check("反傷害壁（dw）不會讓地雷失效", RP.mines_of(MN, ("dw",)) != [])
# 起點就碰到的地雷：每個方向都一樣，不算
MS0 = {"mines": [{"x": SU[0] + 30, "y": SU[1] - 20, "r": 28.0}]}
check("起點就碰到的地雷不算（plan 和沒有地雷逐位元相同）",
      json.dumps(RP.plan(START, [], foe, "pierce", ASP, "balance", field=F8, land=MS0, robust=True)) == json.dumps(p0))

# 2c. 一整片地雷（仿 20261210-014320_002_before.jpg 的 11 個綠色齒輪，再多 1 個）＋只有 1 隻小怪：還是要有解
DENSE = [(210, 262), (540, 270), (320, 375), (128, 460), (128, 645), (320, 725), (210, 845), (540, 830), (450, 520),
         (600, 640), (240, 560), (450, 180)]
DL = {"mines": [{"x": float(x), "y": float(y), "r": 30.0, "v": 0.8} for x, y in DENSE]}
mob = [{"x": 600 / 750, "y": 300 / 1334, "r": 0.07}]
pd0 = RP.plan(START, [], mob, "pierce", ASP, "balance", field=F8, robust=True)
pd = RP.plan(START, [], mob, "pierce", ASP, "balance", field=F8, land=DL, robust=True)
check("滿場地雷（12 個）＋1 隻小怪：plan 仍有結果（扣分不會變成硬擋）", len(pd) >= 1 and all(math.isfinite(p["score"]) for p in pd),
      pd[:1])
check("滿場地雷：選的方向經過地雷不比不管地雷時多",
      mine_of(pd[0]["deg"], DL) <= mine_of(pd0[0]["deg"], DL) + 1e-9, (pd0[0]["deg"], pd[0]))
for kd in ("pierce", "bounce", ""):
    b, w = SM.decide(mob, DL, kd, (), 1, {1: START}, F8, ASP)
    check(f"滿場地雷 smart.decide（{SM.KIND_ZH[kd]}）有解，why 寫地雷已算進扣分、結果帶 mine_hits",
          b is not None and "地雷 12 個" in b["why"] and "mine_hits" in b, (w or (b and b["why"]))[:300])
# 四面牆全是傷害壁＋反射球：也不能全部無解
ALLDW = {"damage_walls": [{"side": s, "lo": -50.0, "hi": 2000.0, "v": 0.9} for s in RP.SIDES]}
pw = RP.plan(START, [], mob, "bounce", ASP, "balance", field=F8, land=ALLDW, robust=True)
check("四面牆全是傷害壁（反射球每條撞好幾次）：plan 仍有結果，dw_hits > 0", len(pw) >= 1 and pw[0]["dw_hits"] > 0, pw[:1])
b, w = SM.decide(mob, dict(ALLDW, **DL), "bounce", (), 1, {1: START}, F8, ASP)
check("四面傷害壁＋滿場地雷 smart.decide（反射）仍有解，why 寫傷害壁、地雷都已算進扣分",
      b is not None and "傷害壁 4 段已算進扣分" in b["why"] and "地雷 12 個已算進扣分" in b["why"], (w or (b and b["why"]))[:400])
# 扣分把過門檻的候選擠出 PLAN_TOP：smart 的那一層改用不扣分的盤面再找一次（同倒數 1 威脅怪加權的退路）。
# 合成：正上方小怪的路上有地雷、右邊一顆隊友（沒地雷）；PLAN_TOP 暫時改 1，扣分後第一名是只撞隊友的線（過不了清怪門檻）。
top0 = SM.PLAN_TOP
SM.PLAN_TOP = 1
try:
    one_ally = {1: START, 2: (650 / 750, 900 / 1334)}
    MN2 = {"mines": [{"x": 375.0, "y": 650.0, "r": 30.0}, {"x": 375.0, "y": 520.0, "r": 30.0}]}
    first_pick = RP.plan(START, [one_ally[2]], foe, "pierce", ASP, "balance", field=F8, land=MN2, robust=True, top=1)
    rb, rw = SM.decide(foe, MN2, "pierce", (), 1, one_ally, F8, ASP)
finally:
    SM.PLAN_TOP = top0
check("扣分後 PLAN_TOP 內沒有過門檻的線 → 改用不扣分的選線（why 寫明），不會因為扣分變無解",
      first_pick and first_pick[0]["reach"] < SM.CLEAR_REACH_MIN and rb is not None and rb["mode"] == "clear_balance"
      and "改用不扣分的選線" in rb["why"] and "這條線沒有扣分" in rb["why"] and "已算進扣分" not in rb["why"],
      (first_pick, (rb and rb["why"][-300:]) or rw[:300]))
gain_ok = all(p["gain"] > 0 for p in pd + pw)
check("扣分後 score 可以 <= 0，但 gain（扣分前）一定 > 0 才收", gain_ok, [(p["score"], p["gain"]) for p in pd + pw])

# ================================================================ 3. smart：nominal、why
path = SM._plan_path(START, 90.0, foe, "pierce", ASP, F8, MN, ())
nm = SM.nominal(START, 90.0, foe, "pierce", ASP, F8, MN, (), path)
nm0 = SM.nominal(START, 90.0, foe, "pierce", ASP, F8, {}, (), path)
check("nominal：往上的標稱線 mine＝1；沒有地雷時 mine＝0、其他欄位一樣",
      nm["mine"] == 1 and nm0["mine"] == 0 and {k: v for k, v in nm.items() if k != "mine"} == {k: v for k, v in nm0.items() if k != "mine"},
      (nm, nm0))
note = SM._land_note(MN, ())
check("_land_note（模擬選線的層）：地雷 1 個已算進扣分", "地雷 1 個已算進扣分" in note, note)
note_c = SM._land_note(dict(MN, damage_walls=[{"side": "top", "lo": 0.0, "hi": 750.0}]), (), "combo")
check("_land_note（combo）：寫撞兩個隊友那層只拿地雷、傷害壁排序，不說已算進扣分",
      "撞兩個隊友那層只拿來排序" in note_c and "地雷 1 個" in note_c and "傷害壁 1 段" in note_c and "已算進扣分" not in note_c, note_c)
check("_land_note：飛行寫「不算」；舊代碼 mine（＝掃雷）寫「掃雷：不扣分」",
      "不算" in SM._land_note(MN, ("fly",)) and "有掃雷：不扣分" in SM._land_note(MN, ("mine",)), SM._land_note(MN, ("mine",)))
check("_land_note：沒有地雷、傷害壁時不提", SM._land_note({"mines": [], "damage_walls": []}, ()) == "")
b, w = SM.decide(foe, MN, "pierce", (), 1, {1: START}, F8, ASP)
check("decide（BOSS 以外的單隻小怪＋地雷）：why 寫明地雷、選的線帶 mine_hits", b is not None and "地雷 1 個" in b["why"]
      and "mine_hits" in b, (w or (b and b["why"]))[:300])
# combo 層：撞兩個隊友那層不扣地雷／傷害壁分（2026-12-11 起只拿來排序），why 要誠實寫（不能說已算進扣分）
cballs = {1: (375 / 750, 900 / 1334), 2: (375 / 750, 700 / 1334), 3: (375 / 750, 520 / 1334)}
cb, cw = SM.decide(foe, MN, "pierce", (), 1, cballs, F8, ASP)
check("combo 的 why：寫「撞兩個隊友那層只拿來排序」、不說已算進扣分；結果帶 mine_touch（只有正上方一條線，躲不掉）",
      cb is not None and cb["mode"] == "combo" and "撞兩個隊友那層只拿來排序" in cb["why"] and "已算進扣分" not in cb["why"]
      and cb.get("mine_touch") == 1,
      (cb and (cb["mode"], cb["why"][-200:])) or cw[:200])

print("全部通過" if not bad else f"{bad} 項失敗")
sys.exit(1 if bad else 0)
