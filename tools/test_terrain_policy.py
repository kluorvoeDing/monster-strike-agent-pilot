"""地形對策表（planner.terrain_policy，2026-12-11）與球能力代碼（ms/battle/skills.py）的離線測試。不碰手機、不連網。

涵蓋：
1. skills.normalize：舊代碼 mine→ms、認不得的丟掉（每個只警告一次、不會當掉）、去重。
2. terrain_policy 表：無能力全是 hazard；無視型 → ignore；增益型 → damage_buff／speed_buff；同時有增益和無視時增益優先（暫定）。
3. 關卡檔 route.skills（1～4 顆）：load_stage 正規化、沒寫就沒有這個鍵；tactics.ball_kind 單人／連線（account 空字串）都拿得到。
4. skills=() 不退步：同一份輸入 plan／_simulate 逐位元相同；真實 xmas 截圖上 smart.decide 和改動前（git HEAD）逐字相同。
5. 順序（_simulate 零誤差）：先撿地雷再打敵人才增傷、打完才撿只存著；超掃雷開場 4 下、撿到補滿；超反傷害壁先碰牆才增傷；
   超反重力第一次進圈路程 ×1.35（一發一次）、不減速；存貨小分不能勝過打到目標。
6. 撞兩個隊友那層：避開沒有對應能力的傷害壁（真實圖＋手做盤面）、全部撞到就不給並寫原因、有增益的球同品質時選撿得到增益的方向。
7. 真實截圖同一顆球換 6 種能力（無／飛行／掃雷／超掃雷／超反傷害壁／超反重力）的比較表（印出來），檢查路線照物理語意。
8. 有傷害壁、關卡沒有 dw_damage（聖夜之王）：撞兩個隊友的線因傷害壁被否決後，退路「最近隊友」撞牆更多時，保留被否決的那條。

**手做（合成）資料**另外註明在各 check；真實圖在 tools/fixtures/terrain_policy_1211/（見 README）。
"""
import json
import logging
import math
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tools")]
os.environ.setdefault("MS_SHOTS_DIR", tempfile.mkdtemp(prefix="ms_shots_"))
os.environ["MS_USE_ONNX"] = "1"
import numpy as np  # noqa: E402
from ms.battle import planner as RP  # noqa: E402
from ms.battle import skills as SK  # noqa: E402
from ms.battle import smart as SM  # noqa: E402
from ms.battle import tactics as TC  # noqa: E402
from ms.battle import view as V  # noqa: E402
from ms.core.devices import PROFILES  # noqa: E402
from ms.screens import event as E  # noqa: E402

FX = os.path.join(ROOT, "tools", "fixtures", "terrain_policy_1211")
F8 = PROFILES["iphone8"]["field"]
ASP = 750 / 1334
NZ0 = dict(deg=0.0, pos=0.0, r=0.0)
BOX = RP.bounds(ASP, F8)
bad = 0


def check(name, ok, info=""):
    global bad
    bad += not ok
    print(("✅ " if ok else "❌ ") + name + ("" if ok else f"：{info}"))


def U(x, y):
    """u（寬 750）→ 遊戲座標。"""
    return (x / 750, y / 1334)


def sim(start_u, deg, boxes, kind, path_u, buffs=None, **kw):
    """零誤差、一條線的 _simulate；回 (回傳 tuple, diag)。"""
    dg = {}
    r = RP._simulate(start_u, np.array([float(deg)]), 1, boxes, kind, BOX, path_u, np.random.default_rng(0), NZ0, [],
                     buffs=buffs, diag=dg, **kw)
    return r, dg


# ================================================================ 1. skills.normalize
class _Cap(logging.Handler):
    def __init__(self):
        super().__init__()
        self.msgs = []

    def emit(self, rec):
        self.msgs.append(rec.getMessage())


cap = _Cap()
logging.getLogger(SK.__name__).addHandler(cap)
check("normalize：舊代碼 mine → ms、大小寫和空白不分、去重、保留順序",
      SK.normalize(["mine", " MS ", "fly", "ms"]) == ("ms", "fly"), SK.normalize(["mine", " MS ", "fly", "ms"]))
n1 = SK.normalize(["warp", "bogus_x", 3, None, "block"])
n2 = SK.normalize(["bogus_x"])
check("normalize：認不得的代碼、不是字串的丟掉，不會當掉", n1 == ("warp", "block") and n2 == (), n1)
check("normalize：同一個認不得的代碼只警告一次", sum("bogus_x" in m for m in cap.msgs) == 1, cap.msgs)
check("normalize：單一字串當一個代碼；None／數字／dict 當沒有能力",
      SK.normalize("super_ms") == ("super_ms",) and SK.normalize(None) == () and SK.normalize(5) == () and SK.normalize({"a": 1}) == ())
check("normalize_slots：補滿 4 格、每格正規化、不是清單的格當沒有",
      SK.normalize_slots([["mine"], "fly", ["super_dw", "zzz"]]) == [["ms"], [], ["super_dw"], []])
check("代碼表：無視型 6 個＋保留 2、增益型 5 個＋保留 3，互不重複",
      len(set(SK.KNOWN)) == len(SK.KNOWN) == 16 and set(SK.IGNORE) == {"gravity", "dw", "warp", "block", "wall", "fly"}
      and set(SK.BUFF) == {"ms", "super_ms", "super_dw", "super_gravity", "super_warp"})

# ================================================================ 2. terrain_policy
P0 = RP.terrain_policy(())
check("terrain_policy(())：每種地形都是 hazard", set(P0.values()) == {RP.HAZARD} and set(P0) == set(RP.POLICY_RULES), P0)
EXP = {  # 能力 → 只有這些地形不是 hazard
    "gravity": {"gravity": "ignore"}, "dw": {"damage_wall": "ignore"}, "warp": {"warp": "ignore"}, "block": {"block": "ignore"},
    "wall": {"transfer_wall": "ignore"}, "fly": {"mine": "ignore"}, "decel": {"decel": "ignore"}, "anti_mc": {},
    "ms": {"mine": "damage_buff"}, "mine": {"mine": "damage_buff"}, "super_ms": {"mine": "damage_buff"},
    "super_dw": {"damage_wall": "damage_buff"}, "super_gravity": {"gravity": "speed_buff"}, "super_warp": {"warp": "ignore"},
    "super_decel": {"decel": "speed_buff"}, "super_wall": {"transfer_wall": "ignore"}, "mc_boost": {},
}
for code, want in EXP.items():
    got = {k: v for k, v in RP.terrain_policy((code,)).items() if v != RP.HAZARD}
    check(f"terrain_policy(('{code}',))＝{want or '全部 hazard'}", got == want, got)
check("同時有飛行和掃雷：地雷是 damage_buff（增益優先，暫定）", RP.terrain_policy(("fly", "ms"))["mine"] == RP.DAMAGE_BUFF)
check("同時有反傷害壁和超反傷害壁：damage_buff", RP.terrain_policy(("dw", "super_dw"))["damage_wall"] == RP.DAMAGE_BUFF)
check("認不得的代碼：等於沒有能力", RP.terrain_policy(("nope",)) == P0)
MN = {"mines": [{"x": 375.0, "y": 600.0, "r": 30.0}], "damage_walls": [{"side": "top", "lo": 0.0, "hi": 750.0}],
      "gravities": [{"x": 375.0, "y": 500.0, "r": 60.0}]}
check("hazard 取得函式：掃雷／飛行時 mines_of 空、超反傷害壁時 dwalls_of 空、超反重力時 land_extra 的重力圈空",
      RP.mines_of(MN, ("ms",)) == [] and RP.mines_of(MN, ("fly",)) == [] and RP.mines_of(MN, ()) != []
      and RP.dwalls_of(MN, ("super_dw",)) == [] and RP.dwalls_of(MN, ()) != []
      and RP.land_extra(MN, ("super_gravity",))[0] == [] and RP.land_extra(MN, ())[0] != [])
b_ms, b_sms = RP.buffs_of(MN, ("ms",)), RP.buffs_of({}, ("super_ms",))
check("buffs_of：掃雷帶地雷、開場 0；超掃雷沒有地雷也開場 4；掃雷沒地雷＝空；沒有增益型能力＝空",
      b_ms.get("ms_start") == 0 and len(b_ms["mines"]) == 1 and b_sms == {"mines": [], "ms_start": RP.MS_MAX}
      and RP.buffs_of({}, ("ms",)) == {} and RP.buffs_of(MN, ()) == {} and RP.buffs_of(MN, ("dw", "fly", "gravity")) == {})
check("buffs_of：超反傷害壁給牆段、超反重力給圈", RP.buffs_of(MN, ("super_dw",)).get("dwalls") == [(2, 0.0, 750.0)]
      and RP.buffs_of(MN, ("super_gravity",)).get("grav") == [(375.0, 500.0, 60.0)])

# ================================================================ 3. 關卡檔 route.skills → ball_kind
tmp = tempfile.mkdtemp(prefix="ms_stages_")
base = {"engine": "unified", "quest_name": "測試關", "nav": {"source": "event", "list_kw": ["測試"], "title_kw": "測試"}, "aim": "smart"}
json.dump(dict(base, route={"focus": "balance", "kinds": ["bounce"] * 4, "skills": [["mine"], ["super_dw", "zzz"], "bad", ["fly"]]}),
          open(os.path.join(tmp, "sk.json"), "w", encoding="utf-8"), ensure_ascii=False)
json.dump(dict(base, route={"focus": "balance", "kinds": ["pierce"] * 4}), open(os.path.join(tmp, "nosk.json"), "w", encoding="utf-8"))
json.dump(dict(base, route={"focus": "balance", "kinds": ["pierce"] * 4, "skills": [["ms"], [], [], []]}, team="隊伍1",
               ball_types={"A28/隊伍1": {"kinds": ["bounce"] * 4, "skills": [["gravity", "mine"], [], [], []]}}),
          open(os.path.join(tmp, "bt.json"), "w", encoding="utf-8"), ensure_ascii=False)
_dir = E.STAGES_DIR
try:
    E.STAGES_DIR = tmp
    st_sk, st_no, st_bt = E.load_stage("sk"), E.load_stage("nosk"), E.load_stage("bt")
finally:
    E.STAGES_DIR = _dir
check("load_stage：route.skills 正規化成 4 格（mine→ms、認不得的丟掉、不是清單的格＝空）",
      st_sk["route"]["skills"] == [["ms"], ["super_dw"], [], ["fly"]], st_sk["route"])
check("load_stage：沒寫 route.skills 的關卡沒有這個鍵（和以前的 dict 一樣）", "skills" not in st_no["route"], st_no["route"])
check("load_stage：ball_types 的 skills 不再只收 block／warp／wall（反重力、舊代碼 mine 都帶得到）",
      st_bt["ball_types"]["A28/隊伍1"]["skills"][0] == ["gravity", "ms"], st_bt["ball_types"])
check("ball_kind 單人（帳號沒有 ball_types）：route.skills 第 me 顆", TC.ball_kind(st_sk, 2, "1 主力/A01 (1)") == ("bounce", ("super_dw",)))
check("ball_kind 連線（account 空字串，me＝房間第幾顆）：第 1 顆＝ms、第 4 顆＝fly",
      TC.ball_kind(st_sk, 1, "", "") == ("bounce", ("ms",)) and TC.ball_kind(st_sk, 4, "", "") == ("bounce", ("fly",)))
check("ball_kind：沒寫 route.skills → 沒有能力（和以前一樣）", TC.ball_kind(st_no, 1, "", "") == ("pierce", ()))
check("ball_kind：有這個帳號的 ball_types 時用它的球型和能力（不混 route.skills）",
      TC.ball_kind(st_bt, 1, "1 主力/A28 (1)") == ("bounce", ("gravity", "ms")) and TC.ball_kind(st_bt, 1, "") == ("pierce", ("ms",)))
check("ball_kind：沒經過 load_stage 的 dict 也正規化（測試、工具直接給的）",
      TC.ball_kind({"route": {"kinds": ["", "", "", ""], "skills": [["mine", "??"]]}}, 1) == ("", ("ms",)))
# 手改壞的關卡檔（離線工具 eval_trap_plan／smart_preview 直接讀原始 JSON，沒經過 load_stage）：不當掉、能用的照用、格式不對的各警告一次
BAD = [  # (說明, stage dict, me, 預期)
    ("skills 是 dict（鍵 \"1\"）", {"route": {"kinds": ["pierce"] * 4, "skills": {"1": ["ms"], "3": ["fly"]}}}, 1, ("pierce", ("ms",))),
    ("skills 是 dict（鍵 1）", {"route": {"kinds": ["pierce"] * 4, "skills": {1: ["mine"], 3: ["fly"]}}}, 3, ("pierce", ("fly",))),
    ("skills 是 dict、沒寫這顆", {"route": {"kinds": ["pierce"] * 4, "skills": {"1": ["ms"]}}}, 2, ("pierce", ())),
    ("skills 是 dict、怪鍵", {"route": {"kinds": ["pierce"] * 4, "skills": {"x": ["ms"], "9": ["fly"], "2": ["dw"]}}}, 2, ("pierce", ("dw",))),
    ("skills 是 None", {"route": {"kinds": ["pierce"] * 4, "skills": None}}, 1, ("pierce", ())),
    ("skills 是字串", {"route": {"kinds": ["pierce"] * 4, "skills": "ms"}}, 1, ("pierce", ())),
    ("skills 是數字", {"route": {"kinds": ["pierce"] * 4, "skills": 5}}, 1, ("pierce", ())),
    ("skills 清單裡有不是清單的格", {"route": {"kinds": ["pierce"] * 4, "skills": [["ms"], "x", 3]}}, 2, ("pierce", ())),
    ("同上，第 1 顆照用", {"route": {"kinds": ["pierce"] * 4, "skills": [["ms"], "x", 3]}}, 1, ("pierce", ("ms",))),
    ("ball_types 是清單", {"team": "隊伍1", "ball_types": [1, 2], "route": {"kinds": ["bounce"] * 4, "skills": [["ms"]]}}, 1, ("bounce", ("ms",))),
    ("ball_types 這筆不是 dict", {"ball_types": {"A28": "bad"}, "route": {"kinds": ["bounce"] * 4, "skills": [["fly"]]}}, 1, ("bounce", ("fly",))),
    ("ball_types 的 skills 是 dict", {"ball_types": {"A28": {"kinds": ["pierce"] * 4, "skills": {"2": ["super_dw"]}}}}, 2, ("pierce", ("super_dw",))),
    ("route 是字串", {"route": "oops"}, 1, ("", ())),
    ("kinds 是 dict", {"route": {"kinds": {"1": "pierce"}, "skills": [["ms"]]}}, 1, ("", ("ms",))),
    ("kinds 是數字", {"route": {"kinds": 7, "skills": [["ms"]]}}, 1, ("", ("ms",))),
]
SK._warned.clear()
cap.msgs.clear()
bad_got = []
for name, stg, me_, want in BAD:
    try:
        got = TC.ball_kind(stg, me_, "1 主力/A28 (1)")
    except Exception as e:          # noqa: BLE001
        got = f"{type(e).__name__}: {e}"
    bad_got.append((name, got == want, got))
check("ball_kind：壞掉的 skills／kinds／route／ball_types 都不當掉，能用的照用（dict 鍵 1～4／\"1\"～\"4\" 照位置）",
      all(ok for _, ok, _ in bad_got), [x for x in bad_got if not x[1]])
n_warn = len(cap.msgs)
for name, stg, me_, want in BAD:
    TC.ball_kind(stg, me_, "1 主力/A28 (1)")
# 壞值 4 個：有怪鍵的 dict、"ms"、5、[["ms"], "x", 3]（出現兩次只算一個）；None、正確的 dict、route 是字串（＝沒寫）不警告
check(f"ball_kind：每個格式不對的 skills 值只警告一則（{n_warn} 則；同樣的輸入再跑一輪不再警告）；None、正確的 dict 不警告",
      n_warn == 4 and len(cap.msgs) == n_warn and all("格式不對" in m for m in cap.msgs), cap.msgs)
check("normalize_slots：dict 照位置、None 是 4 格空的",
      SK.normalize_slots({"4": ["mine"], 2: ["fly"]}) == [[], ["fly"], [], ["ms"]] and SK.normalize_slots(None) == [[], [], [], []])

# ================================================================ 4. skills=() 不退步
START = U(375, 900)
SU = RP.to_u(*START, ASP)
foe = [{"x": 375 / 750, "y": 300 / 1334, "r": 0.07}]
LAND = dict(MN, damage_walls=[{"side": "left", "lo": 0.0, "hi": 1400.0}])
p_none = RP.plan(START, [], foe, "pierce", ASP, "balance", field=F8, land=LAND, robust=True)
p_bogus = RP.plan(START, [], foe, "pierce", ASP, "balance", field=F8, land=LAND, skills=("bogus_y",), robust=True)
check("plan：skills=() 和只有認不得代碼的逐位元相同（地雷、傷害壁、重力圈都在）", json.dumps(p_none) == json.dumps(p_bogus))
check("plan：skills=() 的結果沒有增益鍵", not any(k in p_none[0] for k in ("ms_buff_hits", "sdw_hits", "grav_boost")), p_none[0])
r_a = RP._simulate(SU, np.array([90.0, 60.0]), 4, [RP.box_of(foe[0], ASP)], "bounce", BOX, None, np.random.default_rng(3), RP.NOISE, [])
r_b = RP._simulate(SU, np.array([90.0, 60.0]), 4, [RP.box_of(foe[0], ASP)], "bounce", BOX, None, np.random.default_rng(3), RP.NOISE, [],
                   buffs={}, diag={})
check("_simulate：buffs={}／None 回傳 11 個、逐位元相同", len(r_a) == len(r_b) == 11 and all(np.array_equal(x, y) for x, y in zip(r_a, r_b)))
HEAD = json.load(open(os.path.join(FX, "head_decide.json"), encoding="utf-8"))
IDX = {f["file"]: f for f in json.load(open(os.path.join(FX, "index.json"), encoding="utf-8"))["frames"]}


class Frame:
    """一張真實截圖：盤面用 board_v3 ONNX 算一次（smart.scene），球位用出手紀錄（index.json）。"""

    def __init__(self, fn):
        r = IDX[fn]
        self.fn, self.stage = fn, r["stage"]
        self.a = V.load(os.path.join(FX, fn), (0.0, 0.0, 1.0, 1.0))
        self.asp = self.a.shape[1] / self.a.shape[0]
        self.balls = {int(k): tuple(v) for k, v in r["balls"].items()}
        self.me = r["me_recorded"]
        self.t, self.land = SM.scene(self.a, self.stage, balls=self.balls)

    def decide(self, kind, skills=(), me=None, land=None):
        return SM.decide([dict(e) for e in self.t], self.land if land is None else land, kind, skills, me or self.me, self.balls, F8, self.asp)


FR = {fn: Frame(fn) for fn in IDX}
# 逐字比對用凍結的盤面（head_scene.json：smart.scene 的 targets／land，view／terrain 沒改所以等於 HEAD 的），
# 不受 ONNX 模型換版或浮點漂移影響；上面 FR 的 ONNX 盤面只拿來做下面的語意檢查。
SCENE = json.load(open(os.path.join(FX, "head_scene.json"), encoding="utf-8"))
for k, want in sorted(HEAD.items()):
    fn, kind, sk = k.split("|")
    sc, fr_ = SCENE[fn], FR[fn]
    got = SM.decide([dict(e) for e in sc["targets"]], sc["land"], kind, tuple(s for s in sk.split(",") if s), fr_.me, fr_.balls, F8, sc["aspect"])
    check(f"真實截圖 {fn[:19]}（{kind}、能力 {sk or '無'}）：smart.decide 和改動前（git HEAD）逐字相同（{want[0]['mode']} {want[0]['deg']}°）",
          json.dumps(got, sort_keys=True) == json.dumps(want, sort_keys=True), (got[0] or {}).get("deg"))

# ================================================================ 5. 順序（零誤差 _simulate；手做盤面）
up_box = [RP.box_of({"x": 375 / 750, "y": 300 / 1334, "r": 0.07}, ASP)]
MINE_MID = [(375.0, 600.0, 30.0)]                     # 球和敵人中間
r, dg = sim(SU, 90.0, up_box, "bounce", 800.0, buffs={"mines": MINE_MID, "ms_start": 0})
check("掃雷（手做）：往上先撿到中間的地雷、再撞敵人 → 那一下 ×MS_HIT_MULT（加權命中 1.6、碰撞次數仍是 1）",
      dg["ms_picked"][0] == 1 and dg["ms_buff"][0] == 1 and abs(r[6][0][0] - RP.MS_HIT_MULT) < 1e-9 and r[0][0][0] == 1,
      (dg, r[6], r[0]))
r0, _ = sim(SU, 90.0, up_box, "bounce", 800.0)
check("　同一條線沒有能力：加權命中 1.0", abs(r0[6][0][0] - 1.0) < 1e-9)
# 貫通：先穿過敵人（y 600）、再經過地雷（y 380），路程在回頭之前就用完 → 打完才撿，只存著
mid_box = [RP.box_of({"x": 375 / 750, "y": 600 / 1334, "r": 0.07}, ASP)]
r, dg = sim(SU, 90.0, mid_box, "pierce", 560.0, buffs={"mines": [(375.0, 380.0, 30.0)], "ms_start": 0})
check("掃雷（手做）：先打敵人、之後才撿到地雷 → 那一下不增傷，地雷存著（ms_left 1）",
      r[0][0][0] == 1 and dg["ms_buff"][0] == 0 and dg["ms_picked"][0] == 1 and dg["ms_left"][0] == 1 and abs(r[6][0][0] - 1.0) < 1e-9,
      (dg, r[6]))
# 貫通球在上牆和下牆之間來回穿同一隻敵人：每穿一次算一下
r, dg = sim(SU, 90.0, up_box, "pierce", 6000.0, buffs={"mines": [], "ms_start": RP.MS_MAX})
h = int(r[0][0][0])
check(f"超掃雷（手做）：沒有地雷也開場帶 4 個，前 4 下增傷、第 5 下起不增傷（共 {h} 下）",
      h >= 6 and dg["ms_buff"][0] == 4 and abs(r[6][0][0] - (4 * RP.MS_HIT_MULT + (h - 4))) < 1e-6, (h, dg, r[6]))
# 敵人在 y 600、地雷在它上面 y 380：第 1 下用掉 1 個（剩 3）之後才撿到地雷 → 補回 4；存滿時撿到的不算多
r, dg = sim(SU, 90.0, mid_box, "pierce", 6000.0, buffs={"mines": [(375.0, 380.0, 30.0)], "ms_start": RP.MS_MAX})
check("超掃雷（手做）：用掉之後再經過地雷會補（增傷 5 下＝開場 4＋補 1）", dg["ms_buff"][0] == 5 and dg["ms_picked"][0] == 1, dg)
r, dg = sim(SU, 90.0, up_box, "pierce", 6000.0, buffs={"mines": [(375.0, 700.0, 30.0)], "ms_start": RP.MS_MAX})
check("超掃雷（手做）：還是滿的（4 個）時撿到的地雷不會多存（增傷仍是 4 下）", dg["ms_buff"][0] == 4 and dg["ms_picked"][0] == 1, dg)
r, dg = sim(SU, 90.0, up_box, "pierce", 6000.0, buffs={"mines": [(375.0, 700.0, 30.0)] * 1 + [(375.0, 650.0, 20.0)] * 5, "ms_start": 0})
check("掃雷（手做）：打敵人之前撿 6 個也最多存 4 個（之後碰撞 ≥4 下，只增傷 4 下）",
      dg["ms_picked"][0] == 6 and r[0][0][0] >= 4 and dg["ms_buff"][0] == 4, (dg, r[0]))
# 超反傷害壁：上牆是傷害壁。貫通往上：第 1 下（還沒碰牆）不增傷，撞上牆之後往下第 2 下起 ×1.3
TOPW = [(2, 0.0, 750.0)]
r, dg = sim(SU, 90.0, up_box, "pierce", 1500.0, buffs={"dwalls": TOPW})
h = int(r[0][0][0])
check(f"超反傷害壁（手做）：碰牆前那下不增傷、碰牆後每下 ×SUPER_DW_MULT（共 {h} 下）",
      h >= 2 and bool(dg["dw_on"][0]) and dg["dw_buff"][0] == h - 1 and abs(r[6][0][0] - (1 + (h - 1) * RP.SUPER_DW_MULT)) < 1e-6
      and r[8][0] == 0, (h, dg, r[6], r[8]))
r, dg = sim(SU, 90.0, up_box, "pierce", 1500.0, buffs={"dwalls": [(0, 0.0, 1400.0)]})
check("超反傷害壁（手做）：路線沒碰到傷害壁（在左牆）→ 一下都不增傷", not dg["dw_on"][0] and dg["dw_buff"][0] == 0, dg)
pd = RP.plan(START, [], foe, "pierce", ASP, "balance", field=F8, land={"damage_walls": [{"side": "top", "lo": 0.0, "hi": 750.0}]},
             skills=("super_dw",), robust=True)
check("超反傷害壁：plan 不扣傷害壁分（沒有 dw_hits／gain），有 sdw_hits", "dw_hits" not in pd[0] and "gain" not in pd[0] and "sdw_hits" in pd[0], pd[0])
# 超反重力：圈在路上，路程 400u（撞到上牆之前就停，比較好算）
G1 = {"gravities": [{"x": 375.0, "y": 700.0, "r": 60.0}]}
G2 = {"gravities": [{"x": 375.0, "y": 700.0, "r": 60.0}, {"x": 375.0, "y": 450.0, "r": 60.0}]}
L_ = lambda land, sk: SM.path_len(RP.trace(START, 90.0, [], "pierce", ASP, max_hits=20, field=F8, path_u=400.0, land=land, skills=sk,
                                            gravities=land["gravities"]), ASP)
e1 = (900 - 700) - 60                  # 第一次進圈的距離
lh, li, lb, lb2 = L_(G1, ()), L_(G1, ("gravity",)), L_(G1, ("super_gravity",)), L_(G2, ("super_gravity",))
check(f"超反重力（trace，手做）：沒能力 {lh:.0f}u＜反重力 400u＜超反重力 {lb:.0f}u＝進圈距離＋剩下 ×{RP.SUPER_GRAV_DIST_MULT:g}",
      lh < 399 and abs(li - 400) < 1 and abs(lb - (e1 + (400 - e1) * RP.SUPER_GRAV_DIST_MULT)) < 1.0, (lh, li, lb))
check(f"超反重力：兩個圈也只加速一次（{lb2:.0f}u）、不減速", abs(lb2 - lb) < 1.0, (lb, lb2))
r, dg = sim(SU, 90.0, [], "pierce", 400.0, buffs={"grav": [(375.0, 700.0, 60.0), (375.0, 450.0, 60.0)]})
check("超反重力（_simulate，手做）：grav_boost、停的位置和 trace 一樣遠",
      bool(dg["grav_boost"][0]) and abs((900 - r[2][0][1]) - lb2) < 1.5, (dg, r[2]))
r, dg = sim((375.0, 720.0), 90.0, [], "pierce", 400.0, buffs={"grav": [(375.0, 700.0, 60.0)]})
check("超反重力：起點就在圈裡不算進圈（不加速）", not dg["grav_boost"][0] and abs((720 - r[2][0][1]) - 400) < 1.0, (dg, r[2]))
# 存貨小分不能勝過打到目標（手做）：右邊一排 4 個地雷、正上方 1 隻 BOSS
boss = [{"x": 375 / 750, "y": 300 / 1334, "r": 0.07, "boss": True}]
ROW = {"mines": [{"x": float(x), "y": 900.0, "r": 30.0} for x in (480, 560, 640, 700)]}
pb = RP.plan(START, [], boss, "pierce", ASP, "balance", field=F8, land=ROW, skills=("ms",), robust=True)
check("掃雷：撿 4 個地雷但沒打到東西的線不會進候選（存貨小分只給有打到敵人的線）；第一名打得到 BOSS",
      all(p["hits"] > 0 for p in pb) and pb[0]["boss"] >= 1 and pb[0]["reach"] >= 0.8, pb[:2])
check(f"存貨小分上限 {RP.MS_MAX}×{RP.MS_STORE_BONUS:g}＜balance 碰一隻小怪 1.0", RP.MS_MAX * RP.MS_STORE_BONUS < RP.FOCUS["balance"]["enemy"])
# 有增益的球會偏好「先撿再打」（手做）：左右對稱兩隻小怪，地雷只在右邊那條路上
two = [{"x": 230 / 750, "y": 330 / 1334, "r": 0.07}, {"x": 520 / 750, "y": 330 / 1334, "r": 0.07}]
q0 = RP.plan(START, [], two, "pierce", ASP, "balance", field=F8, robust=True)
side = lambda d: "右" if math.cos(math.radians(d)) > 0 else "左"
d_r = next(q for q in q0 if side(q["deg"]) == "右")["deg"]
d_l = next(q for q in q0 if side(q["deg"]) == "左")["deg"]
MR = {"mines": [{"x": SU[0] + 250 * math.cos(math.radians(d_r)), "y": SU[1] - 250 * math.sin(math.radians(d_r)), "r": 28.0}]}
q_ms = RP.plan(START, [], two, "pierce", ASP, "balance", field=F8, land=MR, skills=("ms",), robust=True)
q_no = RP.plan(START, [], two, "pierce", ASP, "balance", field=F8, land=MR, robust=True)
check(f"同等的兩條線、地雷只在右邊（{d_r:.0f}°）那條：掃雷選右邊（先撿再打、ms_buff_hits>0），沒能力選左邊（避開）",
      side(q_ms[0]["deg"]) == "右" and q_ms[0]["ms_buff_hits"] > 0.5 and side(q_no[0]["deg"]) == "左",
      (q0[:2], q_ms[0], q_no[0]))

# ================================================================ 6. 撞兩個隊友那層的地形避讓
check("_combo_key：盤面沒有要看的地形時和舊鍵 (幾顆, 邊界, -路程) 同順序",
      sorted([(3, 10.0, 500.0), (2, 40.0, 300.0), (3, 30.0, 600.0)], key=lambda c: RP._combo_key(*c, None)) ==
      sorted([(3, 10.0, 500.0), (2, 40.0, 300.0), (3, 30.0, 600.0)], key=lambda c: (c[0], round(c[1] / 5), -c[2])))
k_dw = RP._combo_key(3, 40.0, 300.0, {"dw": 1, "mine": 0, "pick": 0})
k_ok = RP._combo_key(2, 10.0, 600.0, {"dw": 0, "mine": 2, "pick": 0})
k_pk = RP._combo_key(2, 10.0, 600.0, {"dw": 0, "mine": 2, "pick": 3})
check("_combo_key：撞傷害壁的永遠排在不撞的後面（就算多撞一顆隊友）；同品質時撿得到增益的優先", k_ok > k_dw and k_pk > k_ok)
# 手做盤面（重建，非真實截圖）：左下角出發、兩顆隊友，穩定方向一定要先撞一面牆
ME, AL = U(150, 900), {2: U(60, 600), 3: U(200, 350)}
ALLDW = {"damage_walls": [{"side": s, "lo": -50.0, "hi": 2000.0} for s in RP.SIDES]}
c_free = RP.combo(ME, AL, [], "pierce", ASP, field=F8)
why = []
c_wall = RP.combo(ME, AL, [], "pierce", ASP, field=F8, land=ALLDW, why=why)
c_dw = RP.combo(ME, AL, [], "pierce", ASP, field=F8, land=ALLDW, skills=("dw",))
check("（重建盤面）四面都是傷害壁、每個穩定方向都會撞到：這層不給（None），why 寫原因；有反傷害壁照舊找得到",
      c_free is not None and c_wall is None and why and "傷害壁" in why[0] and c_dw is not None and c_dw["deg"] == c_free["deg"],
      (c_free, c_wall, why, c_dw))
ME2, AL2 = U(200, 900), {2: U(40, 700), 3: U(160, 450)}
c0 = RP.combo(ME2, AL2, [], "pierce", ASP, field=F8)
hz0 = RP._combo_hazard(RP._combo_line(ME2, AL2, [], "pierce", ASP, c0["deg"], F8, {}, (), RP.COMBO_U)[1],
                       {"damage_walls": [{"side": "bottom", "lo": -50.0, "hi": 2000.0}]}, (), ASP, F8)
c1 = RP.combo(ME2, AL2, [], "pierce", ASP, field=F8, land={"damage_walls": [{"side": "bottom", "lo": -50.0, "hi": 2000.0}]})
check(f"（重建盤面）原本選的 {c0['deg']:.1f}° 會撞下牆；下牆是傷害壁時改選不撞的 {c1 and c1['deg']}°（隊友一樣 2 顆）",
      hz0["dw"] >= 1 and c1 is not None and c1["dw_touch"] == 0 and len(c1["allies"]) >= 2 and c1["deg"] != c0["deg"], (c0, hz0, c1))
# 真實截圖：聖夜之王小怪波第 1 顆。改動前選 196°（撞第 2、3、4 顆），那條線先撞到下牆的傷害壁
kf = FR["20261209-091623_001_before.jpg"]
st1, al1 = kf.balls[1], {n: b for n, b in kf.balls.items() if n != 1}
hz196 = RP._combo_hazard(RP._combo_line(st1, al1, kf.t, "pierce", kf.asp, 196.0, F8, kf.land, (), RP.COMBO_U)[1], kf.land, (), kf.asp, F8)
cn = RP.combo(st1, al1, kf.t, "pierce", kf.asp, field=F8, land=kf.land)
cd = RP.combo(st1, al1, kf.t, "pierce", kf.asp, field=F8, land=kf.land, skills=("dw",))
cs = RP.combo(st1, al1, kf.t, "pierce", kf.asp, field=F8, land=kf.land, skills=("super_dw",))
check("真實截圖（聖夜之王小怪波）：ONNX 看到下牆傷害壁；改動前的 196° 撞到它 1 次",
      any(w["side"] == "bottom" for w in kf.land["damage_walls"]) and hz196["dw"] == 1, (kf.land["damage_walls"], hz196))
check(f"　沒能力：改選不撞傷害壁的 {cn and cn['deg']}°（撞 {cn and cn['allies']}）；反傷害壁：照舊 196°；超反傷害壁：196°、標明先蹭牆（buff_pick）",
      cn is not None and cn["dw_touch"] == 0 and len(cn["allies"]) >= 2 and cd and cd["deg"] == 196.0 and "dw_touch" not in cd
      and cs and cs["deg"] == 196.0 and cs["buff_pick"] >= 1, (cn, cd, cs))
bw, ww = kf.decide("pierce", ("super_dw",), me=1)
check("　smart.decide（超反傷害壁）：combo 的 why 有「超反傷先蹭牆」", bw is not None and bw["mode"] == "combo" and "超反傷先蹭牆" in bw["why"],
      (bw and bw["why"][-200:]) or ww)
# 真實截圖：聖誕女王 BOSS 戰第 4 顆（強制反射）撞兩個隊友：掃雷選撿得到地雷的方向
qf = FR["20261209-092042_002_before.jpg"]
# 傷害壁用凍結盤面的（head_scene.json，只有右牆）：這裡和後面只比較「能力對路線的影響」，不驗偵測。這張其實還有下牆，
# 2026-12-13 起 terrain.complete_walls 會補出來，沒能力的反射球撞兩個隊友的線就都會撞下牆、無解，比不出能力的差別。
qf.land = dict(qf.land, damage_walls=SCENE[qf.fn]["land"]["damage_walls"])
cq = {sk: qf.decide("bounce", sk, me=4)[0] for sk in ((), ("ms",))}
check(f"真實截圖（聖誕女王第 4 顆、強制反射）撞兩個隊友：沒能力 {cq[()]['deg']}°（踩雷 {cq[()]['mine_touch']}）、"
      f"掃雷 {cq[('ms',)]['deg']}°（撿 {cq[('ms',)]['buff_pick']} 個，why 標「掃雷增傷」）",
      cq[()]["mode"] == cq[("ms",)]["mode"] == "combo" and cq[()]["mine_touch"] == 0 and cq[("ms",)]["buff_pick"] >= 1
      and "掃雷增傷" in cq[("ms",)]["why"] and len(cq[("ms",)]["allies"]) >= len(cq[()]["allies"]), cq)

# 6b. 「扣分後沒有能用的線 → 改用不扣分的選線」那條退路（smart.decide 的 layer）：只拿掉對這顆球是 hazard 的那一種，
# 增益型的地雷（掃雷）／傷害壁（超反傷害壁）要留著，buffs_of 才拿得到（2026-12-13 審查：以前兩種一起拿掉，增益在退路裡消失）。
# 用真實截圖（聖誕女王 BOSS：地雷 8、右牆傷害壁）；_plan 換成「盤面上還有要扣分的地形就回空」來逼出退路（手做條件，不是真實無解盤面）。
_plan0 = SM._plan
fb = {}
try:
    for sk in ((), ("ms",), ("super_dw",)):
        seen = []

        def _fake(start, allies, targets, kind, aspect, focus, field, land, skills, *a, _seen=seen, **kw):
            _seen.append(land)
            if RP.mines_of(land, skills) or RP.dwalls_of(land, skills):
                return []
            return _plan0(start, allies, targets, kind, aspect, focus, field, land, skills, *a, **kw)
        SM._plan = _fake
        b_, w_ = qf.decide("pierce", sk, me=4)
        retry = [ld for ld in seen if not (RP.mines_of(ld, sk) or RP.dwalls_of(ld, sk))]
        fb[sk] = (b_, w_, retry)
finally:
    SM._plan = _plan0
st4 = qf.balls[4]
su4 = RP.to_u(float(st4[0]), float(st4[1]), qf.asp)
r0, rms, rsd = fb[()][2], fb[("ms",)][2], fb[("super_dw",)][2]
check("（逼出退路）沒能力：退路盤面地雷、傷害壁都拿掉（和以前一樣）",
      r0 and all("mines" not in ld and "damage_walls" not in ld for ld in r0), [sorted(ld) for ld in r0[:1]])
check("（逼出退路）掃雷：退路盤面只拿掉傷害壁、地雷留著，buffs_of 拿得到要撿的地雷",
      rms and all("mines" in ld and "damage_walls" not in ld for ld in rms) and RP.buffs_of(rms[0], ("ms",), su4).get("mines"),
      [sorted(ld) for ld in rms[:1]])
check("（逼出退路）超反傷害壁：退路盤面只拿掉地雷、傷害壁留著，buffs_of 拿得到牆段",
      rsd and all("damage_walls" in ld and "mines" not in ld for ld in rsd) and RP.buffs_of(rsd[0], ("super_dw",), su4).get("dwalls"),
      [sorted(ld) for ld in rsd[:1]])
bms_ = fb[("ms",)][0]
check("（逼出退路）掃雷：退路選出的線（plan 層）why 寫明改用不扣分的選線、增益照樣算，標稱線先撿地雷、標「掃雷增傷」",
      bms_ is not None and bms_["mode"] != "combo" and "改用不扣分的選線" in bms_["why"] and "增益照樣算" in bms_["why"]
      and "掃雷增傷" in bms_["why"], (bms_ or {}).get("why", fb[("ms",)][1])[-300:])

# ================================================================ 7. 真實截圖：同一顆球換 6 種能力
SIX = ((), ("fly",), ("ms",), ("super_ms",), ("super_dw",), ("super_gravity",))
NAME = {(): "無", ("fly",): "飛行", ("ms",): "掃雷", ("super_ms",): "超掃雷", ("super_dw",): "超反傷害壁", ("super_gravity",): "超反重力"}
TAGS = ("掃雷增傷", "超反傷先蹭牆", "超反重加速")
table = []


def row(fr, kind, me, sk):
    b, w = fr.decide(kind, sk, me=me)
    nm = (b or {}).get("nominal") or {}
    nk = next(iter(nm.get("by_kind", {}).values()), {})
    # 同一個方向「沒有能力」時的標稱線（地雷／傷害壁都當 hazard 算）：比較「避開／無視」用
    path0 = SM._plan_path(fr.balls[me], b["deg"], fr.t, kind, fr.asp, F8, fr.land, ()) if b and b["mode"] != "combo" else None
    h0 = SM.nominal(fr.balls[me], b["deg"], fr.t, kind, fr.asp, F8, fr.land, (), path0) if path0 else {}
    tags = [t for t in TAGS if b and f"［{t}" in b["why"]]
    table.append((fr.fn[:19], kind, me, NAME[sk], b and b["mode"], b and b["deg"], nk.get("hits"), nk.get("boss"), h0.get("mine"), h0.get("dw"),
                  nk.get("ms_picked", "-"), nk.get("ms_buff", "-"), nk.get("sdw_buff", "-"), b and b.get("grav_boost", "-"), "／".join(tags) or "-"))
    return b, nk, h0, tags


# 7a. 聖誕女王 BOSS（地雷 8、右牆傷害壁），第 4 顆強制貫通
Q = {sk: row(qf, "pierce", 4, sk) for sk in SIX}
(b0, n0, h0, t0), (bf, nf, hf, tf) = Q[()], Q[("fly",)]
check(f"女王第 4 顆（貫通）無能力：避開地雷——選的線（{b0['deg']}°）踩雷 {h0['mine']} 個 ≤ 飛行選的線（{bf['deg']}°）照 hazard 算的 {hf['mine']} 個，"
      "why 寫地雷已算進扣分", h0["mine"] <= hf["mine"] and "地雷 8 個已算進扣分" in b0["why"] and not t0, (h0, hf))
land_nomine = {k: v for k, v in qf.land.items() if k != "mines"}
bx, _ = qf.decide("pierce", (), me=4, land=dict(land_nomine, mines=[]))
check("女王第 4 顆 飛行＝地雷不存在（無視：方向、模式、分數都和拿掉地雷時相同），why 寫「有飛行，不算」",
      (bf["mode"], bf["deg"], bf["score"]) == (bx["mode"], bx["deg"], bx["score"]) and "有飛行，不算" in bf["why"], (bf["deg"], bx["deg"]))
bm, nm_, hm, tm = Q[("ms",)]
check(f"女王第 4 顆 掃雷：標稱線先撿 {nm_.get('ms_picked')} 個再打、增傷 {nm_.get('ms_buff')} 下，不扣地雷分，why 標「掃雷增傷」",
      nm_.get("ms_buff", 0) >= 1 and nm_.get("ms_picked", 0) >= 1 and "mine_hits" not in bm and "掃雷增傷" in tm and bm["boss"] >= 1, (bm["deg"], nm_))
bs_, ns_, hs_, ts_ = Q[("super_ms",)]
check(f"女王第 4 顆 超掃雷：開場 4 個，標稱線增傷 {ns_.get('ms_buff')} 下 ≥ min(4, 碰撞 {ns_.get('hits')})，why 標「掃雷增傷」",
      ns_.get("ms_buff", 0) >= min(RP.MS_MAX, ns_.get("hits", 0)) and "掃雷增傷" in ts_, ns_)
bd_, nd_, hd_, td_ = Q[("super_dw",)]
check("女王第 4 顆 超反傷害壁：傷害壁不扣分（沒有 dw_hits），地雷照扣（mine_hits 在）",
      "dw_hits" not in bd_ and "mine_hits" in bd_, {k: bd_.get(k) for k in ("dw_hits", "mine_hits", "sdw_hits")})
bg_ = Q[("super_gravity",)][0]
check("女王 超反重力：沒有重力圈 → 和無能力同方向同分數", (bg_["mode"], bg_["deg"], bg_["score"]) == (b0["mode"], b0["deg"], b0["score"]))
# 7b. 聖夜之王 BOSS（重力圈 2、右＋下牆傷害壁），第 4 顆強制貫通
K = {sk: row(FR["20261209-091623_006_before.jpg"], "pierce", 4, sk) for sk in SIX}
kb0, kbd, kbg = K[()][0], K[("super_dw",)], K[("super_gravity",)]
check(f"王第 4 顆 超反傷害壁：選先碰傷害壁再打 BOSS 的線（標稱線 sdw_buff {kbd[1].get('sdw_buff')}），why 標「超反傷先蹭牆」",
      kbd[1].get("sdw_on") == 1 and kbd[1].get("sdw_buff", 0) >= 1 and "超反傷先蹭牆" in kbd[3] and kbd[1].get("boss", 0) >= 1, kbd[1])
kf6 = FR["20261209-091623_006_before.jpg"]
Lsg = SM.path_len(kbg[0]["path"], kf6.asp)
Lig = SM.path_len(SM._plan_path(kf6.balls[4], kbg[0]["deg"], kf6.t, "pierce", kf6.asp, F8, kf6.land, ("gravity",)), kf6.asp)
check(f"王第 4 顆 超反重力：plan 統計 grav_boost {kbg[0].get('grav_boost')}、why 標「超反重加速」、同方向畫的線 {Lsg:.0f}u ≥ 反重力（只無視）{Lig:.0f}u",
      kbg[0].get("grav_boost", 0) > 0.5 and "超反重加速" in kbg[3] and Lsg >= Lig - 1, (kbg[0].get("grav_boost"), Lsg, Lig))
bgi, _ = kf6.decide("pierce", ("gravity",), me=4)
bgn, _ = kf6.decide("pierce", (), me=4, land=dict(kf6.land, gravities=[]))
check("王第 4 顆 反重力＝重力圈不存在（無視）", (bgi["mode"], bgi["deg"], bgi["score"]) == (bgn["mode"], bgn["deg"], bgn["score"]))
check("王：沒有地雷時掃雷、超掃雷以外的能力不會出現掃雷標籤", not any("掃雷增傷" in K[s][3] for s in ((), ("fly",), ("super_dw",), ("super_gravity",))))

# ================================================================ 8. 沒有血量預算時，最近隊友那條退路也要數傷害壁（2026-12-14）
# 盤面是 tools/fixtures/dw_fallback_1214/scenes.json：聖夜之王四張真實出手前截圖的 smart.scene＋倒數（凍結，不受模型換版影響），
# 球位照當時的出手紀錄，球型、能力未知（連線場）。撞牆次數＝標稱線整條（反射、貫通各一條加起來），兩條線用同一把尺量。
FB8 = {q["sid"]: q for q in json.load(open(os.path.join(ROOT, "tools", "fixtures", "dw_fallback_1214", "scenes.json"), encoding="utf-8"))}


def fall(sid, kind="", skills=(), drop_walls=False, dw=None, me=None, foes=True):
    """照主迴圈的叫法選一次（tactics.choose aim＝smart）。回 (pick, smart 的原因, 數撞牆次數的函式, 最近隊友的角度)。
    數的是這個球型的標稱線整條；球型未知＝反射、貫通加起來。me：換一顆球；foes=False：拿掉敵人（手做條件）。"""
    q = FB8[sid]
    q = dict(q, me=me or q["me"], targets=q["targets"] if foes else [])
    p = PROFILES[q["dev"]]
    balls = {int(k): tuple(v) for k, v in q["balls"].items()}
    land = dict(q["land"], damage_walls=[]) if drop_walls else q["land"]
    got = {}

    def smart():
        got["b"], got["w"] = SM.decide([dict(e) for e in q["targets"]], land, kind, skills, q["me"], balls, p["field"], p["aspect"],
                                       **({"dw": dw} if dw else {}))
        return got["b"], got["w"]
    pick, _ = TC.choose(q["me"], balls, "smart", p["aspect"], q["targets"], smart=smart)

    def walls(deg):
        n = 0
        for k in ([kind] if kind else ["bounce", "pierce"]):
            path = SM._plan_path(balls[q["me"]], deg, q["targets"], k, p["aspect"], p["field"], q["land"], ())
            n += SM.nominal(balls[q["me"]], deg, q["targets"], k, p["aspect"], p["field"], q["land"], (), path)["dw"]
        return n
    near, _ = TC.choose(q["me"], balls, "ally", p["aspect"])
    return pick, got["w"], walls, near["deg"]


P8, W8, n8, near8 = fall("main16pm/20261210-011628_001")
check(f"聖夜之王（011628）：最近隊友 {near8:.1f}° 撞牆 {n8(near8)} 次，被否決的 330° 只有 {n8(330.0)} 次 → 保留 330°（撞第 1、4 顆），why 寫明",
      P8 is not None and P8["kind"] == "smart" and P8["deg"] == 330.0 and P8["target"] == [1, 4] and n8(330.0) < n8(near8)
      and P8["route"]["mode"] == "combo" and "最近隊友" in P8["why"] and "傷害壁" in P8["why"], (P8 and (P8["kind"], P8["deg"], P8["why"][-300:]), n8(near8), n8(330.0)))
Q8, _, m8, near9 = fall("iphone8/20261209-091623_002")
check(f"聖夜之王（091623_002）：被否決的 342.5° 整條線撞牆 {m8(342.5)} 次，最近隊友 {near9:.1f}° 只有 {m8(near9)} 次 → 照舊撞最近隊友",
      Q8["kind"] == "ally" and Q8["deg"] == near9 and "會撞傷害壁" in Q8["fallback"] and m8(near9) < m8(342.5), (Q8["kind"], Q8["deg"], m8(near9), m8(342.5)))
for sk in (("dw",), ("super_dw",)):
    D8, _, _, _ = fall("main16pm/20261210-011628_001", skills=sk)
    check(f"球有 {sk[0]}：本來就不會否決，照舊走撞兩個隊友那層（不是保留的線）",
          D8["kind"] == "smart" and D8["route"]["mode"] == "combo" and "保留" not in D8["why"], D8["why"][-200:])
# 三個邊界：一樣多（平手）、只有貫通延長層或反射層那條撞得比較少。後兩個是真實盤面＋手做條件（強制球型、換一顆球；貫通那個再拿掉敵人，
# 才不會先選到清怪／BOSS 線），只驗「每一層被否決的線都有拿來比」。
T8, _, t8, _ = fall("ipad/20261210-002415_001")
check(f"平手：被否決的 16° 和最近隊友整條線都撞 {t8(16.0)} 次 → 照舊撞最近隊友", T8["kind"] == "ally" and "16.0°（short" in T8["fallback"]
      and t8(16.0) == t8(T8["deg"]) > 0, (T8["kind"], T8["deg"], T8["fallback"][-200:]))
for kind, tier, sid, me, want, foes in (("pierce", "long", "ipad/20261210-002415_001", 3, 213.0, False), ("bounce", "bounce", "ipad/20261210-005759_001", 4, 208.5, True)):
    q = FB8[sid]
    p_, al = PROFILES[q["dev"]], {int(k): tuple(v) for k, v in q["balls"].items() if int(k) != me}
    out8, why8, args8 = [], [], (tuple(q["balls"][str(me)]), al, q["targets"] if foes else [], kind, p_["aspect"])
    kw8 = dict(field=p_["field"], land=q["land"])
    none8 = RP.combo(*args8, why=why8, walled_out=out8, **kw8)
    check(f"planner.combo（{kind}）：walled_out 收到 short、{tier} 兩層各一條，和 why 寫的同一批；回傳、why 和沒給清單時一樣",
          none8 is None and [c["tier"] for c in out8] == ["short", tier] and all(f"{c['deg']:.1f}°（{c['tier']}" in why8[0] for c in out8)
          and (lambda w: (RP.combo(*args8, why=w, **kw8), w))([]) == (None, why8), (none8, out8, why8))
    B8, _, b8, near = fall(sid, kind=kind, me=me, foes=foes)
    n_short, n_tier, n_near = b8(out8[0]["deg"]), b8(want), b8(near)
    check(f"{kind}：最近隊友撞 {n_near} 次、short 那條 {n_short} 次、{tier} 那條 {n_tier} 次 → 保留 {tier} 的 {want}°",
          B8["kind"] == "smart" and B8["deg"] == want and B8["route"]["tier"] == tier and n_tier < n_near <= n_short, (B8["kind"], B8["deg"], n_near, n_short, n_tier))
_pc, seen8 = RP.combo, []
RP.combo = lambda *a, **k: seen8.append("walled_out" in k) or _pc(*a, **k)
try:
    fall("main16pm/20261210-011628_001", drop_walls=True)
    fall("main16pm/20261210-011628_001", dw={"damage": 20000.0, "now": 140000.0, "src": "ocr"})
    N8 = fall("main16pm/20261210-011628_001", dw={"damage": 20000.0, "now": 0.0, "src": "ocr"})[0]
    fall("main16pm/20261210-011628_001", skills=("dw",))
    fall("main16pm/20261210-011628_001")
finally:
    RP.combo = _pc
check("盤面沒有傷害壁、關卡有血量預算（含血量算不出來）、球有反傷：都不留被否決的線；只有「會扣血又沒有預算」才留",
      seen8 == [False, False, False, False, True] and N8["kind"] == "ally", (seen8, N8["kind"]))

print()
print("| 圖 | 球型 | 第幾顆 | 能力 | 模式 | 角度 | 標稱碰敵 | 標稱碰BOSS | 同方向踩雷(hazard) | 同方向撞傷害壁(hazard) | 撿雷 | 掃雷增傷 | 超反傷增傷 | 加速比例 | why 標籤 |")
print("|" + "---|" * 15)
for t in table:
    print("| " + " | ".join("-" if v is None else str(v) for v in t) + " |")
print()
print("全部通過" if not bad else f"{bad} 項失敗")
sys.exit(1 if bad else 0)
