"""智慧戰術（aim="smart"，ms/battle/smart.py）的離線測試。全部用真實截圖 fixture（tools/fixtures/ 下），不碰手機、不啟動伺服器。

圖（都是真實截圖）：
- board/kemono_none.jpg、board/overlap_1st_2nd.jpg：kemono 小怪波（有重力護罩）。
- board/kemono_boss1.jpg：kemono BOSS＋弱點（重力護罩）。
- terrain/roa_left.jpg：roa BOSS＋弱點＋固定盤面（傳送洞、方塊）。
- label_hidden/a01_235648_1st_top.jpg：書庫無陷阱 BOSS＋弱點（lib_notrap，沒有 BOSS 樣板，BOSS 走 ONNX；畫面上找不到 1 號球）。
- vision/lib_boss_val_*.jpg：書庫 BOSS（lib_notrap），只用在 MS_USE_ONNX=0 的優雅降級。

**合成資料**（註明如下，因為真實 fixture 不一定剛好有）：
- 重力圈的「路線變短」、洞／方塊「擋在路上」用手做的 land（真實 kemono 圖有偵測到重力圈，另外也有用真實圖驗證有／無反重力）。
- 球型：kemono 隊伍全是貫通，反射案例是**強制**指定 "bounce"（為了涵蓋反射路徑）；球型的來源註明在各 check。
"""
import json
import math
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tools")]
os.environ.setdefault("MS_SHOTS_DIR", tempfile.mkdtemp(prefix="ms_shots_"))       # 不寫進真正的 shots.jsonl／runs.jsonl
os.environ.setdefault("MS_CONSOLE_DATA", tempfile.mkdtemp(prefix="ms_console_"))  # web_console 的資料夾指到暫存，不碰正式設定
os.environ["MS_USE_ONNX"] = "1"
from ms.battle import planner as RP  # noqa: E402
from ms.battle import smart as SM  # noqa: E402
from ms.battle import tactics as TC  # noqa: E402
from ms.battle import terrain as TR  # noqa: E402
from ms.battle import view as V  # noqa: E402
from ms.core.devices import PROFILES  # noqa: E402

FX = os.path.join(ROOT, "tools", "fixtures")
FULL = (0.0, 0.0, 1.0, 1.0)
FIELD = PROFILES["iphone8"]["field"]
bad = 0


def check(name, ok, info=""):
    global bad
    bad += not ok
    print(("✅ " if ok else "❌ ") + name + ("" if ok else f"：{info}"))


def stage_of(sid):
    return dict(json.load(open(os.path.join(ROOT, "stages", sid + ".json"), encoding="utf-8")), id=sid)


class Board:
    """一張真實截圖：球位、targets、land 只算一次（ONNX 約 1 秒），之後 decide 用不同球號／球型。"""

    def __init__(self, rel, sid):
        self.rel, self.sid = rel, sid
        self.a = V.load(os.path.join(FX, rel), FULL)
        self.aspect = self.a.shape[1] / self.a.shape[0]
        self.h = self.a.shape[0]
        self.balls = {n: (V.ball_x(n, x), y) for n, (x, y, v) in V.find_labels(self.a).items()}
        self.targets, self.land = SM.scene(self.a, sid)
        self.stage = stage_of(sid)

    def decide(self, me, kind, skills=()):
        return SM.decide(self.targets, self.land, kind, skills, me, self.balls, FIELD, self.aspect)


def seg_dist(p, a, b):
    """點 p 到線段 ab 的距離（同單位）。"""
    ax, ay, bx, by = a[0], a[1], b[0], b[1]
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy
    t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / L2))
    return math.hypot(p[0] - (ax + t * dx), p[1] - (ay + t * dy))


def path_wp_dist(best, aspect):
    """best['path']（遊戲座標 0～1）到各弱點中心（best['wps']，u）的最短距離（u）。"""
    pts = [RP.to_u(x, y, aspect) for x, y in best["path"]]
    wps = [(w["x"], w["y"]) for w in best["wps"]]
    if len(pts) < 2 or not wps:
        return math.inf
    return min(seg_dist(w, pts[i], pts[i + 1]) for w in wps for i in range(len(pts) - 1))


def jsonable(x):
    try:
        json.dumps(x, allow_nan=False)
        return True
    except (TypeError, ValueError):
        return False


results = []        # 每個決策結果（都要能轉 JSON）


def keep(r):
    results.append(r)
    return r


# ---------------------------------------------------------------- 介面常數
check('"smart" 在 tactics.AIMS、AIM_NAME["smart"]＝智慧戰術', "smart" in TC.AIMS and TC.AIM_NAME["smart"] == "智慧戰術", (TC.AIMS, TC.AIM_NAME))
check("smart.MODES 的名稱齊全", set(SM.MODES) == {"combo", "clear_balance", "pierce_weakpoint", "pierce_boss", "bounce_pin", "unknown_balance"}, SM.MODES)

# ---------------------------------------------------------------- 小怪波：combo 或清怪
kn = Board("board/kemono_none.jpg", "kemono")
ov = Board("board/overlap_1st_2nd.jpg", "kemono")
check("小怪波圖：4 顆球都找到、畫面上沒有 BOSS", len(kn.balls) == 4 and not any(t.get("boss") for t in kn.targets), (kn.balls, kn.targets))
for b in (kn, ov):
    for me in sorted(b.balls):
        for kind in ("pierce", "bounce", ""):
            best, why = keep(b.decide(me, kind))
            ok = best is None or best["mode"] in ("combo", "clear_balance")
            check(f"小怪波 {os.path.basename(b.rel)} 第 {me} 顆（{kind or '未知'}）：combo／clear_balance（不得是 BOSS 模式）",
                  ok and (best is not None or "不能" not in why), best and best["mode"])
best, _ = kn.decide(1, "pierce")
check("小怪波（kemono_none 第 1 顆）：真的有解、是 combo、撞到至少 2 顆隊友、有 path", best is not None and best["mode"] == "combo"
      and len(best["target"]) >= 2 and len(best["path"]) >= 2, best and (best["mode"], best["target"]))
check("小怪波：目前球型之下 decide_image 和 scene＋decide 結果一致",
      SM.decide_image(kn.a, "kemono", 1, kn.balls, "pierce", ())[0]["deg"] == best["deg"])

# ---------------------------------------------------------------- BOSS＋弱點：貫通要穿過弱點
bosses = [Board("board/kemono_boss1.jpg", "kemono"), Board("terrain/roa_left.jpg", "roa"),
          Board("label_hidden/a01_235648_1st_top.jpg", "lib_notrap")]
n_pw = 0
for b in bosses:
    check(f"BOSS 圖 {os.path.basename(b.rel)}：有 BOSS、有弱點", any(t.get("boss") for t in b.targets) and b.land["weakpoints"],
          (len(b.targets), b.land["weakpoints"]))
    for me in sorted(b.balls):
        best, why = keep(b.decide(me, "pierce"))
        ok = best is not None and best["mode"] == "pierce_weakpoint"
        check(f"貫通 {os.path.basename(b.rel)} 第 {me} 顆：選 pierce_weakpoint", ok, (best and best["mode"], why))
        if not ok:
            continue
        n_pw += 1
        d = path_wp_dist(best, b.aspect)
        check(f"　path 穿過某個弱點（線段到弱點中心 {d:.0f}u ≤ WP_R {RP.WP_R:g}u）", d <= RP.WP_R, d)
        check(f"　wp_hits {best['wp_hits']:.2f} ≥ 門檻 {SM.WP_PIERCE_MIN}", best["wp_hits"] >= SM.WP_PIERCE_MIN, best["wp_hits"])
check("至少 8 個貫通穿弱點案例", n_pw >= 8, n_pw)

# ---------------------------------------------------------------- BOSS 盤面：反射卡點要過門檻，否則安全退回
n_pin = n_other = 0
for b in bosses:
    for me in sorted(b.balls):
        best, why = keep(b.decide(me, "bounce"))   # kemono 隊伍全是貫通：這裡的反射是強制指定，只為涵蓋反射路徑
        if best is None:
            n_other += 1
            check(f"反射 {os.path.basename(b.rel)} 第 {me} 顆：無解時有原因（退回最近隊友）", bool(why), why)
        elif best["mode"] == "bounce_pin":
            n_pin += 1
            ok = best["reach"] >= SM.PIN_REACH_MIN and (best["best_hits"] >= SM.PIN_HITS_MIN or best.get("wp_hits", 0.0) >= SM.PIN_WP_MIN)
            check(f"反射 {os.path.basename(b.rel)} 第 {me} 顆：bounce_pin 達門檻（reach {best['reach']:.2f}、best_hits {best['best_hits']:.1f}、"
                  f"wp_hits {best.get('wp_hits', 0.0):.2f}）", ok, best)
        else:
            n_other += 1
            check(f"反射 {os.path.basename(b.rel)} 第 {me} 顆：只能退回 combo（沒有未達門檻的卡點）", best["mode"] == "combo", best["mode"])
check("反射：至少有 1 個 bounce_pin、至少有 1 個退回（combo／無解）", n_pin >= 1 and n_other >= 1, (n_pin, n_other))
# 球型未知＋BOSS：unknown_balance／combo／無解
best, _ = keep(bosses[0].decide(1, ""))
check("BOSS＋球型未知：unknown_balance／combo／無解", best is None or best["mode"] in ("unknown_balance", "combo"), best and best["mode"])

# ---------------------------------------------------------------- 邊界
best, why = SM.decide(bosses[0].targets, bosses[0].land, "pierce", (), 9, bosses[0].balls, FIELD, bosses[0].aspect)
check("me 不在 balls：回 None 並說原因", best is None and bool(why), (best, why))
best, why = SM.decide(bosses[0].targets, bosses[0].land, "pierce", (), 1, bosses[0].balls, [], bosses[0].aspect)
check("沒量過牆（field 空）：回 None 並說原因", best is None and bool(why), (best, why))
best, why = SM.decide([], {}, "pierce", (), 1, bosses[0].balls, FIELD, bosses[0].aspect)
check("畫面沒有敵人、也沒有 land：不丟例外（None 或 combo）", best is None or best["mode"] == "combo", best and best["mode"])

# ---------------------------------------------------------------- 通用地形融合：有技能無視、沒技能生效
roa = Board("terrain/roa_two_rows.jpg", "roa")      # 真實圖：有傳送洞也有方塊（roa_left 只有洞）
blocks, holes, _ = RP.land_of(roa.land, ())
check("roa 固定盤面（真實圖）：沒技能時 land_of 有方塊和洞", len(blocks) > 0 and len(holes) > 0, (len(blocks), len(holes)))
b2, h2, _ = RP.land_of(roa.land, ("warp", "block"))
check("　有 warp／block 技能時無視", b2 == [] and h2 == [], (b2, h2))
b3, h3, _ = RP.land_of(roa.land, ("block",))
check("　只有 block 技能：方塊無視、洞仍在", b3 == [] and len(h3) == len(holes), (b3, h3))
# 合成：一個方塊擋在發射線上（手做的 land，註明：真實圖的方塊位置不一定剛好擋住固定的線）
ASP = 750 / 1334
start, deg = (0.5, 0.62), 90.0
sx, sy = RP.to_u(*start, ASP)
syn_block = {"blocks": [{"x": sx, "y": sy - 300}]}
flat = RP.trace(start, deg, [], "pierce", ASP, field=FIELD, land={})
hit = RP.trace(start, deg, [], "pierce", ASP, field=FIELD, land=syn_block)
free = RP.trace(start, deg, [], "pierce", ASP, field=FIELD, land=syn_block, skills=("block",))
check("合成方塊擋在線上：沒技能時路線被改變，有 block 技能時和沒有方塊一樣", hit != flat and free == flat, (flat, hit, free))
syn_hole = {"holes": [{"x": sx, "y": sy - 300}]}
bl, ho, _ = RP.land_of(syn_hole, ())
check("合成傳送洞：沒技能時 land_of 有洞、有 warp 技能時沒有", len(ho) == 1 and RP.land_of(syn_hole, ("warp",))[1] == [], ho)
# 重力：真實 kemono 圖偵測到重力圈
check("kemono 真實圖：偵測到重力護罩；沒有反重力時算進模擬、有 gravity 技能時 land_extra 為空",
      len(kn.land["gravities"]) >= 1 and len(RP.land_extra(kn.land, ())[0]) == len(kn.land["gravities"])
      and RP.land_extra(kn.land, ("gravity",))[0] == [], kn.land["gravities"])
best, _ = kn.decide(1, "pierce")
best_g, _ = kn.decide(1, "pierce", ("gravity",))
check("　重力護罩有寫進 why；反重力球的 why 標「不算」", "重力護罩" in best["why"] and best_g is not None and "不算" in best_g["why"], (best["why"], best_g and best_g["why"]))
# 合成重力圈：圈在發射線上，路線（同樣的路程）要變短；反重力時不變
syn_g = {"gravities": [{"x": sx, "y": sy - 250, "r": 90.0, "v": 0.9}]}
gv = RP.land_extra(syn_g, ())[0]
gv_skill = RP.land_extra(syn_g, ("gravity",))[0]
free = RP.trace(start, deg, [], "pierce", ASP, field=FIELD)
slow = RP.trace(start, deg, [], "pierce", ASP, field=FIELD, gravities=gv)
anti = RP.trace(start, deg, [], "pierce", ASP, field=FIELD, gravities=gv, skills=("gravity",))


def plen(p):
    return sum(math.dist(RP.to_u(*p[i], ASP), RP.to_u(*p[i + 1], ASP)) for i in range(len(p) - 1))


check("合成重力圈：land_extra 非空、有 gravity 技能時為空、路線被重力吃掉變短、反重力球不受影響",
      len(gv) == 1 and gv_skill == [] and plen(slow) < plen(free) - 30 and anti == free, (len(gv), plen(free), plen(slow), plen(anti)))

# ---------------------------------------------------------------- MS_USE_ONNX=0：優雅降級
lib = os.path.join(FX, "vision", "lib_boss_val_004909_003.jpg")
a_lib = V.load(lib, FULL)
old = os.environ.get("MS_USE_ONNX")
os.environ["MS_USE_ONNX"] = "0"       # terrain._onnx_on／detector.enabled 每次呼叫都重讀環境變數，同一個行程內改就行（再用子行程確認啟動時就是 0）
try:
    land0 = TR.find_universal(a_lib, "lib_notrap")
    check("MS_USE_ONNX=0：find_universal 新鍵全是空的、不丟例外", all(land0[k] == [] for k in TR.NEW_KEYS), {k: land0[k] for k in TR.NEW_KEYS})
    t0 = SM.targets_in(a_lib, "lib_notrap")
    check("MS_USE_ONNX=0：沒有樣板的關卡找不到 BOSS（不丟例外）", not any(t.get("boss") for t in t0), t0)
    sc_ok, sc = True, None
    try:
        sc = SM.decide_image(a_lib, "lib_notrap", 1, {1: (0.5, 0.6), 2: (0.3, 0.6), 3: (0.7, 0.6)}, "pierce", ())
    except Exception as e:  # noqa: BLE001
        sc_ok, sc = False, repr(e)
    check("MS_USE_ONNX=0：decide_image 不丟例外、回 (dict／None, str)", sc_ok and isinstance(sc, tuple) and len(sc) == 2, sc)
    if sc_ok:
        keep(sc)
finally:
    if old is None:
        os.environ.pop("MS_USE_ONNX", None)
    else:
        os.environ["MS_USE_ONNX"] = old
# 子行程：啟動時環境變數就是 0（kemono 有樣板、lib 沒有）
code = (
    "import json,sys;sys.path.insert(0,sys.argv[1]);"
    "from ms.battle import view as V, smart as SM, terrain as TR\n"
    "out={}\n"
    "for rel,sid in (('vision/lib_boss_val_175404_001.jpg','lib_notrap'),('board/kemono_none.jpg','kemono')):\n"
    "    a=V.load(sys.argv[1]+'/tools/fixtures/'+rel,(0,0,1,1))\n"
    "    land=TR.find_universal(a,sid)\n"
    "    r=SM.decide_image(a,sid,1,{1:(0.5,0.6),2:(0.3,0.6),3:(0.7,0.6),4:(0.8,0.5)},'pierce',())\n"
    "    out[rel]=[all(land[k]==[] for k in TR.NEW_KEYS), r[0] is None or r[0]['mode']]\n"
    "print(json.dumps(out))\n")
p = subprocess.run([sys.executable, "-c", code, ROOT], capture_output=True, text=True, timeout=120, env=dict(os.environ, MS_USE_ONNX="0"))
try:
    got = json.loads(p.stdout.strip().splitlines()[-1])
except Exception:  # noqa: BLE001
    got = None
check("子行程 MS_USE_ONNX=0：兩張圖都不丟例外、新鍵全空", p.returncode == 0 and got and all(v[0] for v in got.values()), (p.returncode, p.stdout[-300:], p.stderr[-500:]))

# ---------------------------------------------------------------- 指揮艙 /api/stage_aim 接受 smart（只測驗證函式，不啟動伺服器、不寫關卡檔）
import web_console as W  # noqa: E402
check('validate_stage_aim({"aim":"smart"}) 接受', W.validate_stage_aim({"aim": "smart"}) == ({"aim": "smart"}, ""), W.validate_stage_aim({"aim": "smart"}))
check("　tactics.AIMS 每一個都被指揮艙接受（兩份清單一致）", all(W.validate_stage_aim({"aim": a})[0] == {"aim": a} for a in TC.AIMS))
check("　不認得的 aim 被拒", W.validate_stage_aim({"aim": "rotate"})[0] is None and W.validate_stage_aim({"aim": "smarter"})[0] is None)

# ---------------------------------------------------------------- 全部結果都能轉成嚴格 JSON
check(f"{len(results)} 個決策結果都能 json.dumps(allow_nan=False)", all(jsonable(r) for r in results),
      [r for r in results if not jsonable(r)][:1])

print("全部通過" if not bad else f"{bad} 項失敗")
sys.exit(1 if bad else 0)
