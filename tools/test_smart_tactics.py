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
    if not sid:                 # 不指定關卡（走 ONNX 的 smart_1207 圖）
        return {"id": ""}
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
check("smart.MODES 的名稱齊全（2026-12-08 加 heal_heart：殘血吃愛心；2026-12-10 加 multi_wp：多弱點同時打）", set(SM.MODES) == {"combo", "clear_balance", "pierce_weakpoint", "pierce_boss", "bounce_pin", "unknown_balance", "heal_heart", "multi_wp"}, SM.MODES)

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

# ---------------------------------------------------------------- 2026-12-07 抽檢圖修正的覆蓋（卡點卡 BOSS、弱點側命中、球型未知、單次 ONNX）
import numpy as np  # noqa: E402
from ms.battle import detector as DT  # noqa: E402

A28 = "1 羈絆主力/A28 (000000000)"      # account_code 只認「/A28」（和 smart_preview.py 同一個寫法；寫的是格式範例，不是真實帳號）
A01 = "1 羈絆主力/A01 (000000000)"

# --- 單次 ONNX：計 BoardDetector._run 的實際推論次數（ONNX 開著每發 1 次、MS_USE_ONNX=0 為 0 次）
_runs = [0]
_run_orig = DT.BoardDetector._run


def _run_counted(self, *args, **kw):
    _runs[0] += 1
    return _run_orig(self, *args, **kw)


DT.BoardDetector._run = _run_counted
try:
    ONNX_IMGS = [("vision/lib_boss_val_004909_003.jpg", "lib_notrap"), ("board/kemono_boss1.jpg", "kemono"), ("terrain/roa_left.jpg", "roa")]
    for rel, sid in ONNX_IMGS:
        a_ = V.load(os.path.join(FX, rel), FULL)
        balls_ = {n: (V.ball_x(n, x), y) for n, (x, y, v) in V.find_labels(a_).items()} or {1: (0.5, 0.6), 2: (0.3, 0.6), 3: (0.7, 0.6)}
        name = f"{os.path.basename(rel)}（{sid}）"
        me_ = sorted(balls_)[0]
        _runs[0] = 0
        SM.scene(a_, sid)
        n_scene = _runs[0]
        check(f"單次 ONNX：{name} scene 的 BoardDetector._run 恰為 1 次", n_scene == 1, n_scene)
        for kind_ in ("pierce", "bounce", ""):
            _runs[0] = 0
            SM.decide_image(a_, sid, me_, balls_, kind_, ())
            check(f"單次 ONNX：{name} decide_image（{kind_ or '球型未知'}）恰為 1 次", _runs[0] == 1, _runs[0])
        # 共用 det 和不帶 det 的 view.targets 結果一樣
        det_ = V.detect_board(a_, SM.det_conf())
        t_share, t_alone = V.targets(a_, None, sid, det=det_), V.targets(a_, None, sid)
        check(f"共用 det 與不帶 det 的 view.targets 結果相同：{name}（{len(t_share)} 個目標）",
              json.dumps(t_share, sort_keys=True, default=float) == json.dumps(t_alone, sort_keys=True, default=float), (t_share, t_alone))
        check(f"　共用 det 時 view.targets 自己不再推論：{name}", (lambda c0: (V.targets(a_, None, sid, det=det_), _runs[0] - c0)[1])(_runs[0]) == 0)
    # 沒有樣板的關卡以前每發跑 2 次：targets（BOSS）＋find_universal；現在 scene 合一
    check("單次 ONNX：沒有樣板的無陷阱關（lib_notrap）有 BOSS 也只推論 1 次", any(t.get("boss") for t in SM.scene(V.load(os.path.join(FX, ONNX_IMGS[0][0]), FULL), "lib_notrap")[0]))
    old = os.environ.get("MS_USE_ONNX")
    os.environ["MS_USE_ONNX"] = "0"
    try:
        for rel, sid in ONNX_IMGS:
            a_ = V.load(os.path.join(FX, rel), FULL)
            _runs[0] = 0
            err = None
            try:
                SM.decide_image(a_, sid, 1, {1: (0.5, 0.6), 2: (0.3, 0.6), 3: (0.7, 0.6)}, "pierce", ())
                SM.scene(a_, sid)
            except Exception as e:  # noqa: BLE001
                err = repr(e)
            check(f"MS_USE_ONNX=0：{os.path.basename(rel)} 推論 0 次、不丟例外", _runs[0] == 0 and err is None, (_runs[0], err))
    finally:
        if old is None:
            os.environ.pop("MS_USE_ONNX", None)
        else:
            os.environ["MS_USE_ONNX"] = old
finally:
    DT.BoardDetector._run = _run_orig

# --- BOSS 卡點不卡小怪
a01 = bosses[2]     # label_hidden/a01_235648_1st_top.jpg（lib_notrap；畫面上找不到 1 號球）
stg = a01.stage
for me in (2, 3):
    kd, sk = TC.ball_kind(stg, me, A28)
    best, why = keep(a01.decide(me, kd, sk))
    check(f"a01_235648_1st_top 第 {me} 顆（A28 帳號→球型 {kd or '未知'}）：不得回 bounce_pin（卡到小怪不算）", kd == "bounce" and (best is None or best["mode"] != "bounce_pin"), (kd, best and best["mode"]))
    check(f"　預期無解（退回最近隊友）且有原因", best is None and "沒有穩健的 BOSS 卡點" in why, (best and best["mode"], why[:120]))
vb = Board("vision/lib_boss_val_004909_003.jpg", "lib_notrap")
vc = Board("vision/lib_boss_val_175404_001.jpg", "lib_notrap")
pins = [r[0] for r in results if isinstance(r, tuple) and r[0] and r[0]["mode"] == "bounce_pin"]
for b in (vb, vc, a01, bosses[0], bosses[1]):
    for me in sorted(b.balls):
        best, _ = b.decide(me, "bounce")
        if best and best["mode"] == "bounce_pin":
            pins.append(best)
check(f"通則：所有測到的 bounce_pin（{len(pins)} 個）都卡 BOSS（boss ≥ PIN_BOSS_MIN、p25_boss ≥ PIN_P25_BOSS_MIN）且 target 落在某個 BOSS 上",
      len(pins) >= 3 and all(p["boss"] >= SM.PIN_BOSS_MIN and p["p25_boss"] >= SM.PIN_P25_BOSS_MIN
                             and any(t.get("boss") and [t.get("x"), t.get("y")] == p["target"] for t in p["targets"]) for p in pins),
      [(p["deg"], p["boss"], p.get("p25_boss"), p["target"]) for p in pins if not (p["boss"] >= SM.PIN_BOSS_MIN and p["p25_boss"] >= SM.PIN_P25_BOSS_MIN)])
best, _ = vb.decide(2, "bounce")
check("lib_boss_val_004909_003 第 2 顆（反射）：仍是 bounce_pin、p25_boss ≥ 門檻", best is not None and best["mode"] == "bounce_pin" and best["p25_boss"] >= SM.PIN_P25_BOSS_MIN, best and (best["mode"], best["deg"], best["p25_boss"]))

# --- 反射弱點側命中（**合成盤面**：真實 fixture 沒有「弱點貼著 BOSS 框邊」又能固定路線的例子）
# 一隻 BOSS 框（中心 (370,600)、半寬 150、半高 100，u）＋一個弱點在框內靠右邊（(510,600)，離右緣 10u）。
# 球心停在框外 BALL_R（圓角矩形），所以從右邊撞的接觸點約 (560, y)：離弱點 50u（y=600）／70.7u（y=650）≤ WP_R+BALL_R=85；
# 從左邊撞的接觸點約 (180, 600) 離弱點 330u。
ASPS = 750 / 1334
BOX_S = RP.bounds(ASPS, FIELD)
BOSS_S = (370.0, 600.0, 150.0, 100.0)
WP_S = [(510.0, 600.0, RP.WP_R)]
NZ0 = dict(deg=0.0, pos=0.0, r=0.0)


def syn_wp(start, deg, kind, bosses=(True,), path_u=200.0):      # path_u 200：反射球撞一下就停（不要再從右牆彈回來算第二次）
    r = RP._simulate(start, np.array([deg], float), 1, [BOSS_S], kind, BOX_S, path_u, np.random.default_rng(1), NZ0, [],
                     weakpoints=WP_S, bosses=bosses)
    return float(r[7][0]), float(r[0].sum())        # (弱點命中, 碰 BOSS 次數)


check("合成弱點側命中：反射球從弱點那側（右）撞 BOSS，弱點命中 1、碰 BOSS 1", syn_wp((680, 600), 180, "bounce") == (1.0, 1.0), syn_wp((680, 600), 180, "bounce"))
check("　接觸點離弱點 70u（≤ WP_R+BALL_R）但球心沒進 WP_R：反射球仍計 1（貫通球同一條線不計）",
      syn_wp((680, 650), 180, "bounce") == (1.0, 1.0) and syn_wp((680, 650), 180, "pierce")[0] == 0.0, (syn_wp((680, 650), 180, "bounce"), syn_wp((680, 650), 180, "pierce")))
check("　從 BOSS 另一側（左，離弱點 > WP_R+BALL_R）撞：反射球不計弱點（碰 BOSS 1）", syn_wp((60, 600), 0, "bounce") == (0.0, 1.0), syn_wp((60, 600), 0, "bounce"))
check("　球從弱點附近路過、沒撞 BOSS（x=580 往上，離弱點 70u、離框 20u 空隙）：反射球不計", syn_wp((580, 900), 90, "bounce") == (0.0, 0.0), syn_wp((580, 900), 90, "bounce"))
check("　沒標 BOSS（bosses=()）時反射球不算弱點側命中（舊行為）", syn_wp((680, 600), 180, "bounce", bosses=())[0] == 0.0, syn_wp((680, 600), 180, "bounce", bosses=()))
check("　貫通球仍只在球心進 WP_R 才計：穿過弱點中心 1、擦過離弱點 50u 的線 0、路過 0",
      syn_wp((680, 600), 180, "pierce")[0] == 1.0 and syn_wp((60, 600), 0, "pierce", path_u=600.0)[0] == 1.0
      and syn_wp((680, 650), 180, "pierce")[0] == 0.0 and syn_wp((580, 900), 90, "pierce")[0] == 0.0,
      [syn_wp((680, 600), 180, "pierce"), syn_wp((60, 600), 0, "pierce", path_u=600.0), syn_wp((680, 650), 180, "pierce"), syn_wp((580, 900), 90, "pierce")])

# --- 球型未知
kd, sk = TC.ball_kind(stg, 2, A01)
best, why = keep(a01.decide(2, kd, sk))
check("a01_235648_1st_top 第 2 顆（A01 帳號）：球型未知", kd == "", kd)
check("　結果是 unknown_balance、不再是 127°", best is not None and best["mode"] == "unknown_balance" and round(best["deg"]) != 127, best and (best["mode"], best["deg"], why))
if best:
    pl = SM.path_len(best["path"], a01.aspect)
    check(f"　path 不退化（degenerate 為空字串、總長 {pl:.0f}u ≥ PATH_MIN_U {SM.PATH_MIN_U:g}u）", SM.degenerate(best["path"], a01.aspect) == "" and pl >= SM.PATH_MIN_U, (SM.degenerate(best["path"], a01.aspect), pl))
    check("　by_kind 兩種球型各自都過 BOSS 門檻", all(v["boss"] >= SM.BOSS_HITS_MIN and v["reach"] >= SM.BOSS_REACH_MIN for v in best["by_kind"].values()), best.get("by_kind"))
# --- 標稱線一致性（2026-12-07）：選中的方向零誤差沿畫出的線重跑，必須碰到 why 主張的目標；球型未知時貫通、反射兩條都要
MODE_CLAIM = {"unknown_balance": "boss", "pierce_boss": "boss", "bounce_pin": "pin", "pierce_weakpoint": "wp", "clear_balance": "enemy"}


def nom_hits(best):
    """{球型: 主張目標被標稱線碰幾下}，直接讀 best["nominal"]["by_kind"]（hits／boss／wp／per），不呼叫 SM.nominal。"""
    nm, out = best["nominal"], {}
    for k, v in nm["by_kind"].items():
        c = nm["claim"]
        out[k] = (v["per"][best["best_boss"]] if c == "pin" else v["boss"] if c == "boss" else v["wp"] if c == "wp" else v["hits"])
    return out


for me in (2, 4):
    kd_, sk_ = TC.ball_kind(stg, me, A01)
    b_, w_ = keep(a01.decide(me, kd_, sk_))
    if me == 4:
        check("a01_235648_1st_top 第 4 顆（A01 帳號）：球型未知（標稱線檢查前提）", kd_ == "", kd_)
    if b_ is None:
        check(f"a01_235648_1st_top 第 {me} 顆（A01）：無解時有原因（標稱線檢查略過）", bool(w_), w_)
        continue
    bk = b_.get("nominal", {}).get("by_kind", {})
    check(f"a01_235648_1st_top 第 {me} 顆（A01）：有 nominal，貫通、反射兩種的 BOSS 標稱命中都 ≥ 1（{b_['mode']} {b_['deg']:.0f}°）",
          set(bk) == {"pierce", "bounce"} and all(v["boss"] >= 1 for v in bk.values()), b_.get("nominal"))
    if me == 2:
        check("　第 2 顆不是舊的 54° 也不是 127°", round(b_["deg"]) not in (54, 127), b_["deg"])

check("degenerate／path_len：兩點很近的線（<PATH_MIN_U）是退化、長線不是（合成）",
      SM.degenerate([(0.5, 0.6), (0.5, 0.55)], ASPS) != "" and SM.degenerate([(0.5, 0.6), (0.5, 0.3)], ASPS) == ""
      and abs(SM.path_len([(0.5, 0.6), (0.5, 0.3)], ASPS) - 0.3 * 750 / ASPS) < 1e-6, SM.path_len([(0.5, 0.6), (0.5, 0.3)], ASPS))
check("degenerate：4 段以上而每段平均 < BALL_R 的鋸齒線也是退化（合成；總長仍 ≥ PATH_MIN_U）",
      SM.degenerate([(0.5 + (0.004 if i % 2 else 0.0), 0.5) for i in range(12)], ASPS) != "", SM.degenerate([(0.5 + (0.004 if i % 2 else 0.0), 0.5) for i in range(12)], ASPS))
best, why = keep(vb.decide(3, ""))
check("球型未知＋BOSS 戰（lib_boss_val_004909_003 第 3 顆，真實圖、球型未知為指定）：有雙隊友路線時優先 combo（先於 unknown_balance）",
      best is not None and best["mode"] == "combo" and len(best["target"]) >= 2, best and (best["mode"], best["target"], why))
best, why = keep(vb.decide(2, ""))
check("　同一張圖第 2 顆（球型未知）找不到合適友情路線時才退回 unknown_balance，且 why 先寫「球型未知先找友情」或撞兩個隊友找不到",
      best is not None and best["mode"] == "unknown_balance" and "撞兩個隊友找不到" in best["why"], best and (best["mode"], best["why"][:160]))
best, why = keep(kn.decide(1, ""))
check("球型未知＋小怪波（kemono_none 第 1 顆）：combo 或 clear_balance", best is None or best["mode"] in ("combo", "clear_balance"), best and best["mode"])

# --- plan(robust=...) 欄位
pstart = (float(vb.balls[2][0]), float(vb.balls[2][1]))
pallies = [(float(b[0]), float(b[1])) for n, b in vb.balls.items() if n != 2]
P25 = {"p25_hits", "p25_boss", "p25_score", "best_boss", "best_boss_hits"}
plain = RP.plan(pstart, pallies, vb.targets, "bounce", vb.aspect, "pin", field=FIELD, land=vb.land, top=3)
check("plan(robust=False 預設)：不含 p25／best_boss／by_kind 欄位", plain and all(not (P25 | {"by_kind"}) & set(r) for r in plain), plain[:1])
rob = RP.plan(pstart, pallies, vb.targets, "bounce", vb.aspect, "pin", field=FIELD, land=vb.land, top=3, robust=True)
check("plan(robust=True)：含 p25_hits／p25_boss／p25_score／best_boss／best_boss_hits（球型已知沒有 by_kind），可 json.dumps(allow_nan=False)",
      rob and all(P25 <= set(r) and "by_kind" not in r for r in rob) and jsonable(rob), rob[:1])
robu = RP.plan(pstart, pallies, vb.targets, "", vb.aspect, "balance", field=FIELD, land=vb.land, top=3, robust=True)
check("plan(robust=True)＋球型未知：另有 by_kind（pierce、bounce 各有 hits／boss／reach），可 json.dumps(allow_nan=False)",
      robu and all(set(r["by_kind"]) == {"pierce", "bounce"} and all({"hits", "boss", "reach"} <= set(v) for v in r["by_kind"].values()) for r in robu) and jsonable(robu), robu[:1])
check("robust 只加欄位、不改排序和分數：同樣輸入前三名 deg／score 與 robust=False 一致", [(r["deg"], r["score"]) for r in plain] == [(r["deg"], r["score"]) for r in rob][:len(plain)],
      ([(r["deg"], r["score"]) for r in plain], [(r["deg"], r["score"]) for r in rob]))

# ---------------------------------------------------------------- 指揮艙 /api/stage_aim 接受 smart（只測驗證函式，不啟動伺服器、不寫關卡檔）
import web_console as W  # noqa: E402
check('validate_stage_aim({"aim":"smart"}) 接受', W.validate_stage_aim({"aim": "smart"}) == ({"aim": "smart"}, ""), W.validate_stage_aim({"aim": "smart"}))
check("　tactics.AIMS 每一個都被指揮艙接受（兩份清單一致）", all(W.validate_stage_aim({"aim": a})[0] == {"aim": a} for a in TC.AIMS))
check("　不認得的 aim 被拒", W.validate_stage_aim({"aim": "rotate"})[0] is None and W.validate_stage_aim({"aim": "smarter"})[0] is None)

# ---------------------------------------------------------------- 標稱線一致性：通則＋獨立幾何
smart_res = [r[0] for r in results if isinstance(r, tuple) and r and isinstance(r[0], dict) and r[0].get("mode")]
nm_res = [b for b in smart_res if b["mode"] != "combo"]
check(f"通則：{len(nm_res)} 個非 combo 結果都帶 nominal，claim 對得上 mode，依 mode 的主張目標標稱命中（球型未知時貫通、反射各自）都 ≥ 1",
      len(nm_res) >= 20 and all("nominal" in b and b["nominal"]["claim"] == MODE_CLAIM[b["mode"]]
                                and nom_hits(b) and all(c >= 1 for c in nom_hits(b).values()) for b in nm_res),
      [(b["mode"], b["deg"], b.get("nominal")) for b in nm_res if not ("nominal" in b and nom_hits(b) and all(c >= 1 for c in nom_hits(b).values()))][:2])
check(f"通則：球型未知的 unknown_balance／clear_balance 結果 nominal 同時有貫通、反射；球型已知的只有那一種",
      all((set(b["nominal"]["by_kind"]) == {"pierce", "bounce"}) == (b["kind"] == "unknown") for b in nm_res),
      [(b["mode"], b["kind"], list(b["nominal"]["by_kind"])) for b in nm_res][:3])
check(f"通則：{len([b for b in smart_res if b['mode'] == 'combo'])} 個 combo 結果不帶 nominal", all("nominal" not in b for b in smart_res if b["mode"] == "combo"))
check("通則：mode 只會是 MODES 之一，nominal 的 per／數字都是有限整數、可 json.dumps(allow_nan=False)",
      all(b["mode"] in SM.MODES for b in smart_res) and all(jsonable(b["nominal"]) and all(isinstance(v[k], int) for v in b["nominal"]["by_kind"].values() for k in ("hits", "boss", "wp"))
                                                         and all(isinstance(x, int) for v in b["nominal"]["by_kind"].values() for x in v["per"]) for b in nm_res))


def rect_dist(p, box):
    """點 p 到矩形 box（中心 x、中心 y、半寬、半高）的距離（在裡面＝0）。"""
    return math.hypot(max(abs(p[0] - box[0]) - box[2], 0.0), max(abs(p[1] - box[1]) - box[3], 0.0))


def seg_rect_dist(a, b, box):
    """線段 ab 到矩形的最短距離（穿過或碰到＝0）。兩個凸形分離時，最近點必在線段端點或矩形角上。"""
    cx, cy, hw, hh = box
    lo_x, hi_x, lo_y, hi_y = cx - hw, cx + hw, cy - hh, cy + hh
    t0, t1 = 0.0, 1.0                       # Liang-Barsky：線段是否和矩形相交
    for d, q0, q1 in ((b[0] - a[0], lo_x - a[0], hi_x - a[0]), (b[1] - a[1], lo_y - a[1], hi_y - a[1])):
        if abs(d) < 1e-12:
            if q0 > 0 or q1 < 0:
                t0, t1 = 1.0, 0.0
            continue
        ta, tb = sorted((q0 / d, q1 / d))
        t0, t1 = max(t0, ta), min(t1, tb)
    if t0 <= t1:
        return 0.0
    return min([rect_dist(a, box), rect_dist(b, box)] + [seg_dist(c, a, b) for c in ((lo_x, lo_y), (lo_x, hi_y), (hi_x, lo_y), (hi_x, hi_y))])


def path_box_dist(best, box, aspect):
    """best['path']（遊戲座標 0～1）折線到矩形（u）的最短距離。"""
    pts = [RP.to_u(x, y, aspect) for x, y in best["path"]]
    return min(seg_rect_dist(pts[i], pts[i + 1], box) for i in range(len(pts) - 1)) if len(pts) >= 2 else math.inf


# 不用 SM.nominal、不用 planner 模擬：只拿回傳的 path 折線（遊戲座標→u）和 targets 的碰撞框（planner.box_of：BOSS 的 x／y／r 換算，
# 和既有弱點測試同一套換算）做純幾何。反射（和球型未知畫的反射線）：折線離 BOSS 框 ≤ BALL_R（球心停在框外 BALL_R；path 轉折點四捨五入，容許 1u）；
# 貫通：折線穿過 BOSS 框。
GEO = [("a01_235648_1st_top 第 2 顆（A01，球型未知→畫反射線）", a01, 2, "", ("unknown_balance",), "bounce", None),
       ("lib_boss_val_175404_001 第 3 顆（貫通 pierce_boss）", vc, 3, "pierce", ("pierce_boss",), "pierce", None),
       ("lib_boss_val_004909_003 第 2 顆（反射 bounce_pin）", vb, 2, "bounce", ("bounce_pin",), "bounce", "pin")]
for name, bd, me, kd_, modes_, how, which in GEO:
    g, gw = bd.decide(me, kd_, ())
    if g is None or g["mode"] not in modes_:
        check(f"獨立幾何：{name}：mode 為 {modes_}", False, (g and g["mode"], gw))
        continue
    boxes = [RP.box_of(t, bd.aspect) for t in g["targets"]]
    bidx = [i for i, t in enumerate(g["targets"]) if t.get("boss")]
    if which == "pin":
        bidx = [g["best_boss"]]
    d = min(path_box_dist(g, boxes[i], bd.aspect) for i in bidx)
    if how == "pierce":
        check(f"獨立幾何：{name}：path 折線穿過 BOSS 框（最短距離 {d:.1f}u ＝ 0）", d == 0.0, d)
    else:
        check(f"獨立幾何：{name}：path 折線到 BOSS 框 {d:.1f}u ≤ BALL_R {RP.BALL_R:g}u（容許 1u）", d <= RP.BALL_R + 1.0, d)
check("獨立幾何的函式自測（合成）：穿過矩形＝0、離 30u＝30、斜擦角＝到角的距離",
      seg_rect_dist((0, 0), (200, 0), (100, 0, 20, 20)) == 0.0 and abs(seg_rect_dist((0, 50), (200, 50), (100, 0, 20, 20)) - 30.0) < 1e-9
      and abs(seg_rect_dist((0, 0), (0, 100), (50, 150, 30, 30)) - math.hypot(20, 20)) < 1e-9,
      (seg_rect_dist((0, 0), (200, 0), (100, 0, 20, 20)), seg_rect_dist((0, 50), (200, 50), (100, 0, 20, 20)), seg_rect_dist((0, 0), (0, 100), (50, 150, 30, 30))))

# ================================================================ 2026-12-07 Wave 2：倒數威脅、起點重疊框、關卡優先序、全自動 SS
from ms.battle import countdown as CD  # noqa: E402
from ms.battle import loop as LP  # noqa: E402
from ms.screens import common as SC  # noqa: E402
import copy  # noqa: E402

# ---------------------------------------------------------------- ① 倒數 1 威脅怪
# 合成盤面（註明：真實 fixture 沒有「只有 1 顆隊友、三隻小怪分開站」又能固定比較的例子）：自己 (0.5, 0.66)、隊友只有 1 顆（不能撞兩個，
# 一定走 clear_balance），三隻小怪左上、右上、正上。貫通球：哪一隻帶 urgent＋weight，選出的線的標稱線就要碰到那一隻。
TB = {1: (0.5, 0.66), 2: (0.9, 0.68)}


def threat_board(urg=()):
    es = [{"x": 0.2, "y": 0.28, "r": 0.06}, {"x": 0.8, "y": 0.28, "r": 0.06}, {"x": 0.5, "y": 0.25, "r": 0.06}]
    for i in urg:
        es[i].update(cd=1, cds=[1], urgent=True, weight=SM.THREAT_W)
    return es


t_none, _ = SM.decide(threat_board(), {}, "pierce", (), 1, TB, FIELD, ASP)
check("威脅（合成）：沒有倒數 1 時是 clear_balance、why 不提威脅怪", t_none is not None and t_none["mode"] == "clear_balance"
      and "倒數 1" not in t_none["why"], t_none and (t_none["mode"], t_none["why"][:80]))
t_deg = {}
for u in (0, 1, 2):
    b_, w_ = SM.decide(threat_board((u,)), {}, "pierce", (), 1, TB, FIELD, ASP)
    per = b_ and b_["nominal"]["by_kind"]["pierce"]["per"]
    t_deg[u] = b_ and b_["deg"]
    check(f"威脅（合成）：第 {u} 隻倒數 1（weight {SM.THREAT_W:g}）→ 選的線標稱碰到牠、why 寫「優先處理倒數 1 威脅怪」和碰到幾隻",
          b_ is not None and b_["mode"] == "clear_balance" and per[u] >= 1 and "優先處理倒數 1 威脅怪" in b_["why"]
          and "標稱線碰到倒數 1 威脅怪 1 隻" in b_["why"], b_ and (b_["deg"], per, b_["why"][:120]))
    check(f"　回傳的 targets 保留 cd／urgent（第 {u} 隻）", b_ is not None and b_["targets"][u]["cd"] == 1 and b_["targets"][u]["urgent"] is True)
check("威脅（合成）：倒數 1 的是左邊或右邊時，選的方向不同（權重真的改變選線）", t_deg[0] != t_deg[1] and None not in t_deg.values(), t_deg)
# urgent 但沒有 weight：plan 不加權（decide 不自己設 weight，mark_threats 才設）；why 照實寫權重 ×1
b_, _ = SM.decide([dict(e, weight=1.0) if e.get("urgent") else e for e in threat_board((0,))], {}, "pierce", (), 1, TB, FIELD, ASP)
check("威脅：urgent 但 weight 1.0 → why 寫權重 ×1（不誇大）", b_ is not None and "權重 ×1］" in b_["why"], b_ and b_["why"][:80])
# mark_threats
mt = SM.mark_threats([{"urgent": True}, {"urgent": True, "weight": 3.0}, {"urgent": True, "weight": 1.0}, {"urgent": True, "weight": "x"},
                      {"urgent": True, "weight": float("nan")}, {"urgent": True, "boss": True}, {"urgent": False}, {"cd": None}, {"urgent": 1}])
check("mark_threats：urgent 小怪設 2.5、已有更高的 3.0 保留、1.0／非數字／NaN 換成 2.5；BOSS、不 urgent、urgent 不是 True 的都不加 weight 鍵",
      [e.get("weight", "無") for e in mt] == [2.5, 3.0, 2.5, 2.5, 2.5, "無", "無", "無", "無"], [e.get("weight", "無") for e in mt])
# combo 選中時不宣稱瞄了威脅怪
kn_u = [dict(t, cd=1, cds=[1], urgent=True, weight=SM.THREAT_W) for t in kn.targets]
b_, _ = SM.decide(kn_u, kn.land, "pierce", (), 1, kn.balls, FIELD, kn.aspect)
b0_, _ = kn.decide(1, "pierce")
check("威脅（kemono_none 真實圖，全部小怪倒數 1）：層的順序不變，照樣先撞兩個隊友（同方向），why 寫明撞隊友那層不看威脅權重",
      b_ is not None and b_["mode"] == "combo" and b_["deg"] == b0_["deg"] and "優先處理倒數 1 威脅怪 8 隻" in b_["why"]
      and "撞隊友那層不看威脅權重" in b_["why"], b_ and (b_["mode"], b_["deg"], b_["why"][:100]))


# 真實圖走 attach_countdowns＋plan_smart：weight 真的傳到 planner.plan 用的那份敵人 dict
class SmartDev:
    profile = {"field": FIELD}
    rect = FULL

    def __init__(self, png, aspect):
        self.last_png, self._a = png, aspect

    def aspect(self):
        return self._a


_plan_seen = []
_plan_orig = RP.plan


def _plan_spy(me, allies, enemies, *a, **kw):
    _plan_seen.append([dict(e) for e in enemies])
    return _plan_orig(me, allies, enemies, *a, **kw)


for rel, sid, me_, kd_ in (("smart_1207/200037_007_before.jpg", "", 2, "bounce"), ("board/kemono_boss1.jpg", "kemono", 2, "bounce")):
    bd = Board(rel, sid)
    a_cd = CD.attach_countdowns(bd.a, copy.deepcopy(bd.targets))
    n_urg = sum(1 for t in a_cd if t["urgent"] and not t.get("boss"))
    stg_ = {"id": sid, "route": {"kinds": [kd_] * 4}}          # 球型強制指定（不看帳號）；沒有 guide／smart_rules＝auto
    RP.plan, _plan_seen[:] = _plan_spy, []
    try:
        got_, why_ = SM.plan_smart(SmartDev(os.path.join(FX, rel), bd.aspect), stg_, me_, bd.balls)
    finally:
        RP.plan = _plan_orig
    name = f"{os.path.basename(rel)} 第 {me_} 顆（{kd_}）"
    check(f"plan_smart 真實圖 {name}：attach_countdowns 認到倒數 1 的小怪 {n_urg} 隻（≥1）", n_urg >= 1, [(t.get("boss"), t["cd"]) for t in a_cd])
    # 第一次呼叫是加權的那份（之後可能是「加權後沒有能用的線」改用不加權的重找，見 smart.decide 的 layer）
    ok_w = bool(_plan_seen) and all((e.get("weight") == SM.THREAT_W) == bool(e.get("urgent") and not e.get("boss")) for e in _plan_seen[0]) \
        and sum(1 for e in _plan_seen[0] if e.get("weight") == SM.THREAT_W) == n_urg and all("weight" not in e for es in _plan_seen for e in es if e.get("boss"))
    check(f"　planner.plan 第一次收到的敵人（共 {len(_plan_seen)} 次呼叫）：倒數 1 小怪 weight＝{SM.THREAT_W:g}、其他小怪沒有、BOSS 都沒有 weight 鍵", ok_w,
          [[(e.get("boss"), e.get("cd"), e.get("weight")) for e in es] for es in _plan_seen[:1]])
    if got_:
        check(f"　回傳 targets 每隻都有 cd／cds／urgent、why 寫「優先處理倒數 1 威脅怪」", all({"cd", "cds", "urgent"} <= set(t) for t in got_["targets"])
              and "優先處理倒數 1 威脅怪" in got_["why"] and jsonable(got_), got_["why"][:120])
    else:
        check(f"　無解時原因也寫「優先處理倒數 1 威脅怪」", "優先處理倒數 1 威脅怪" in why_, why_[:160])
# 加權擠掉原本的穩健線時退回不加權（roa_left 真實圖：倒數 1 小怪 2 隻；第 2 顆強制反射，不加權是 bounce_pin）
rl_w = SM.mark_threats(CD.attach_countdowns(bosses[1].a, copy.deepcopy(bosses[1].targets)))
fb_w, fb_why = SM.decide(rl_w, bosses[1].land, "bounce", (), 2, bosses[1].balls, FIELD, bosses[1].aspect)
fb_0, _ = bosses[1].decide(2, "bounce")
check("威脅加權後沒有能用的卡點線（小怪加權把 BOSS 候選擠出 PLAN_TOP）：退回不加權重找，結果和不加權相同、why 寫明",
      fb_0 is not None and fb_0["mode"] == "bounce_pin" and fb_w is not None and (fb_w["mode"], fb_w["deg"]) == (fb_0["mode"], fb_0["deg"])
      and "倒數 1 威脅怪加權後沒有能用的線" in fb_w["why"], (fb_0 and (fb_0["mode"], fb_0["deg"]), fb_w and (fb_w["mode"], fb_w["deg"]), (fb_w or {}).get("why", fb_why)[:200]))
# attach_countdowns 壞掉：plan_smart 照沒有倒數的結果
bd = Board("smart_1207/200037_007_before.jpg", "")
_acd = CD.attach_countdowns
CD.attach_countdowns = lambda a, t: (_ for _ in ()).throw(RuntimeError("壞掉"))
try:
    g_bad, w_bad = SM.plan_smart(SmartDev(os.path.join(FX, bd.rel), bd.aspect), {"id": "", "route": {"kinds": ["pierce"] * 4}}, 1, bd.balls)
finally:
    CD.attach_countdowns = _acd
g_ref, w_ref = SM.decide(bd.targets, bd.land, "pierce", (), 1, bd.balls, FIELD, bd.aspect)
check("attach_countdowns 丟例外：plan_smart 不失敗，結果和沒有倒數的 decide 一樣（deg／mode）",
      (g_bad and (g_bad["mode"], g_bad["deg"])) == (g_ref and (g_ref["mode"], g_ref["deg"])) and "計算失敗" not in (w_bad or ""), (g_bad and g_bad["mode"], w_bad, g_ref and g_ref["mode"]))

# ---------------------------------------------------------------- ② 反射球起點在 BOSS 框內不再退化／穿過去
OV_BOSS = {"x": 0.5, "y": 0.35, "r": 0.12, "boss": True}
OV_ME = (0.5, 0.4472)          # 在 BOSS 框底邊內（gap ≈ -0.335u）
ob = RP.box_of(OV_BOSS, ASP)
ou = RP.to_u(*OV_ME, ASP)
check("重疊（合成）前提：起點在 BOSS 框裡（_gap < 0）", float(RP._gap(np.array([ou[0] - ob[0], ou[1] - ob[1]]), np.array(ob[2:]))) < 0)
up = RP.trace(OV_ME, 90, [OV_BOSS], "bounce", ASP)
boss_top = (ob[1] - ob[3] - RP.BALL_R) * ASP / 750        # 框上緣（球心碰得到的位置），遊戲座標
check("重疊：往框內（90° 朝上）打，線長 > 0、smart.degenerate 回空、不會有點跑到 BOSS 上面（不再穿過去）",
      SM.path_len(up, ASP) > 0 and SM.degenerate(up, ASP) == "" and all(y > OV_ME[1] - 1e-3 for _, y in up), up)
check("　90° 和 270°（離開）走的是同一條往下的線（當場彈回）", up == RP.trace(OV_ME, 270, [OV_BOSS], "bounce", ASP), (up, RP.trace(OV_ME, 270, [OV_BOSS], "bounce", ASP)))
r90 = RP._simulate(ou, np.array([90.0]), 1, [ob], "bounce", RP.bounds(ASP, RP.FIELD), SM.path_len(up, ASP), np.random.default_rng(0), NZ0, [])
check("　_simulate 同一個方向：當場算一次命中（first＝0）、停的位置在 BOSS 下面、和 trace 畫的終點一樣",
      r90[0][0][0] >= 1 and r90[3][0] == 0.0 and abs(r90[2][0][1] * ASP / 750 - up[-1][1]) < 2e-3, (r90[0], r90[2], r90[3], up[-1]))
pu = RP.trace(OV_ME, 90, [OV_BOSS], "pierce", ASP)
check("　貫通球不變：90° 直接穿過 BOSS 到上牆", pu[1][1] < boss_top, pu)
lv = RP.trace(OV_ME, 270, [OV_BOSS], "bounce", ASP)
check("　往外（270°）照舊：第一段直接往下牆", lv[1][1] > 0.7, lv)
check("　_first_enemy（combo_at 反射／球型未知用）：往框內回 0、往外不是 0",
      RP._first_enemy([ou, (ou[0], ou[1] - 300)], [ob]) == 0.0 and RP._first_enemy([ou, (ou[0], ou[1] + 300)], [ob]) > 0, (RP._first_enemy([ou, (ou[0], ou[1] - 300)], [ob]), RP._first_enemy([ou, (ou[0], ou[1] + 300)], [ob])))
check("　_out_normal：框內深處取陷得最淺的軸、框外圓角取徑向",
      np.allclose(RP._out_normal(np.array([0.0, 129.0]), np.array([86.4, 90.0])), [0, 1]) and np.allclose(RP._out_normal(np.array([-80.0, 0.0]), np.array([86.4, 90.0])), [-1, 0])
      and np.allclose(RP._out_normal(np.array([100.0, 100.0]), np.array([90.0, 90.0])), [2 ** -0.5, 2 ** -0.5]))
ob_res, ob_why = SM.decide([OV_BOSS], {}, "bounce", (), 1, {1: OV_ME, 2: (0.2, 0.62)}, FIELD, ASP)
check("　smart.decide（反射、起點在 BOSS 框裡）：選出的線不退化，而且沒有點跑到 BOSS 上面", ob_res is None or (SM.degenerate(ob_res["path"], ASP) == ""
      and all(y > OV_ME[1] - 1e-3 for _, y in ob_res["path"])), ob_res and (ob_res["mode"], ob_res["deg"], ob_res["path"]))

# ---------------------------------------------------------------- ③ 關卡優先序
SP = SM.stage_priority
check("stage_priority：真實 roa → panels_first（來源是原句「先踩弱點板，再打弱點。」）", SP(stage_of("roa")) == ("panels_first", "攻略規則「先踩弱點板，再打弱點。」"), SP(stage_of("roa")))
check("stage_priority：真實 maou → mobs_first（只用「清完小怪再集中打 BOSS。」；BOSS3、魔導師兩句帶條件不用）",
      SP(stage_of("maou")) == ("mobs_first", "攻略規則「清完小怪再集中打 BOSS。」"), SP(stage_of("maou")))
check("stage_priority：真實 kemono → mobs_first（「每一關先用友情技清小怪和小頭目。」；實測那句不用）",
      SP(stage_of("kemono")) == ("mobs_first", "攻略規則「每一關先用友情技清小怪和小頭目。」"), SP(stage_of("kemono")))
check("stage_priority：真實 fushi（BOSS1、BOSS2／BOSS3 都是指定階段）、lib_notrap（沒有 guide）→ auto、來源空",
      SP(stage_of("fushi")) == ("auto", "") and SP(stage_of("lib_notrap")) == ("auto", ""), (SP(stage_of("fushi")), SP(stage_of("lib_notrap"))))
check("stage_priority：smart_rules 優先於 guide；不認得的值當 auto 並寫明；沒有 priority 鍵才看 guide",
      SP(dict(stage_of("roa"), smart_rules={"priority": "boss_first"}))[0] == "boss_first"
      and SP({"smart_rules": {"priority": "rotate"}})[0] == "auto" and "不認得" in SP({"smart_rules": {"priority": "rotate"}})[1]
      and SP(dict(stage_of("roa"), smart_rules={}))[0] == "panels_first" and SP({"smart_rules": "boss_first"}) == ("auto", ""))
check("stage_priority：同一關推出衝突（先踩板＋先清小怪）→ auto 並寫衝突；只有 BOSS3 那句 → auto；空的／壞的 stage 不丟例外",
      SP({"guide": {"rules": ["先踩弱點板，再打弱點。", "清完小怪再集中打 BOSS。"]}})[0] == "auto" and "衝突" in SP({"guide": {"rules": ["先踩弱點板，再打弱點。", "清完小怪再集中打 BOSS。"]}})[1]
      and SP({"guide": {"rules": ["BOSS3 不用管小怪，直接打 BOSS。"]}}) == ("auto", "") and SP({}) == ("auto", "") and SP(None) == ("auto", "")
      and SP({"guide": {"rules": "先踩弱點板"}}) == ("auto", "") and SP({"guide": ["x"]}) == ("auto", ""))
check("stage_priority：直接打 BOSS（沒指定階段）→ boss_first", SP({"guide": {"rules": ["直接打 BOSS。"]}})[0] == "boss_first")


def dump(r):
    return json.dumps(r, sort_keys=True, ensure_ascii=False, default=str)


# auto＝沒設定：逐字相同
same = []
for bd, me_, kd_ in ((vb, 3, ""), (vb, 2, "bounce"), (kn, 1, "pierce"), (bosses[1], 1, "pierce")):
    same.append(dump(bd.decide(me_, kd_)) == dump(SM.decide(bd.targets, bd.land, kd_, (), me_, bd.balls, FIELD, bd.aspect, priority="auto", rule_src="")))
check("priority＝auto（沒有 smart_rules、沒有 guide 關鍵字）：4 個案例整個結果 JSON 和不給參數逐字相同", all(same), same)
# boss_first：球型未知的 BOSS 戰原本先撞兩個隊友（vb 第 3 顆是 combo），改成先找打 BOSS 的線
b_auto, _ = vb.decide(3, "")
b_bf, w_bf = SM.decide(vb.targets, vb.land, "", (), 3, vb.balls, FIELD, vb.aspect, priority="boss_first", rule_src="測試")
check("boss_first（lib_boss_val_004909_003 第 3 顆，球型未知）：auto 是 combo，先打 BOSS 改成 unknown_balance、why 寫關卡優先序",
      b_auto["mode"] == "combo" and b_bf is not None and b_bf["mode"] == "unknown_balance" and "關卡優先序：先打 BOSS（測試）" in b_bf["why"],
      (b_auto["mode"], b_bf and b_bf["mode"], (b_bf or {}).get("why", w_bf)[:120]))
ka_ = kn.decide(1, "pierce")[0]
best_auto_kn = (ka_["mode"], ka_["deg"])
b_bf2, _ = SM.decide(kn.targets, kn.land, "pierce", (), 1, kn.balls, FIELD, kn.aspect, priority="boss_first", rule_src="測試")
check("boss_first 在小怪波：不適用，選線照自動（同方向同 mode），why 寫「這一發不適用（沒有 BOSS）」",
      b_bf2["mode"] == best_auto_kn[0] and b_bf2["deg"] == best_auto_kn[1] and "這一發不適用（沒有 BOSS）" in b_bf2["why"], (b_bf2["mode"], b_bf2["why"][:100]))
# mobs_first：BOSS 戰有小怪 → 先撞兩個隊友／清小怪（BOSS 降權、標稱線要碰到小怪）
b_m, w_m = SM.decide(vb.targets, vb.land, "bounce", (), 2, vb.balls, FIELD, vb.aspect, priority="mobs_first", rule_src="測試")
b_ma, _ = vb.decide(2, "bounce")
mob_nom = b_m and b_m.get("nominal") and SM.nom_count(b_m["nominal"]["by_kind"]["bounce"], "mob", b_m)
check("mobs_first（lib_boss_val_004909_003 第 2 顆反射）：auto 是 bounce_pin，先清小怪改成 combo 或 clear_balance（標稱線碰到小怪）、why 寫關卡規則",
      b_ma["mode"] == "bounce_pin" and b_m is not None and (b_m["mode"] == "combo" or (b_m["mode"] == "clear_balance" and b_m["nominal"]["claim"] == "mob" and mob_nom >= 1))
      and "關卡優先序：先清小怪（測試）" in b_m["why"] and "關卡規則先清小怪" in b_m["why"],
      (b_ma["mode"], b_m and b_m["mode"], mob_nom, (b_m or {}).get("why", w_m)[:160]))
b_m0, _ = SM.decide([t for t in vb.targets if t.get("boss")], vb.land, "bounce", (), 2, vb.balls, FIELD, vb.aspect, priority="mobs_first", rule_src="測試")
b_a0, _ = SM.decide([t for t in vb.targets if t.get("boss")], vb.land, "bounce", (), 2, vb.balls, FIELD, vb.aspect)
check("mobs_first 但場上只剩 BOSS：不適用，選線和 auto 相同、why 寫「場上沒有小怪」",
      (b_m0 and (b_m0["mode"], b_m0["deg"])) == (b_a0 and (b_a0["mode"], b_a0["deg"])) and b_m0 is not None and "場上沒有小怪" in b_m0["why"], (b_m0 and b_m0["mode"], b_a0 and b_a0["mode"]))
# panels_first：真實 roa_left（亮著的弱點板 1 塊）小怪波版本 → plan 的層排在撞兩個隊友前面
rl = bosses[1]
check("roa_left（真實圖）前提：有亮著的弱點板", any(q.get("lit") for q in rl.land["panels"]), rl.land["panels"])
mobs_rl = [t for t in rl.targets if not t.get("boss")]         # 拿掉 BOSS 當小怪波（註明：只改 targets，land 是真實的）
p_auto, _ = SM.decide(mobs_rl, rl.land, "pierce", (), 1, rl.balls, FIELD, rl.aspect)
p_pf, w_pf = SM.decide(mobs_rl, rl.land, "pierce", (), 1, rl.balls, FIELD, rl.aspect, priority="panels_first", rule_src="攻略規則「先踩弱點板，再打弱點。」")
check("panels_first（roa_left 小怪、亮板）：auto 先撞兩個隊友（combo），先踩板改成 clear_balance、why 寫採用的攻略原句",
      p_auto is not None and p_auto["mode"] == "combo" and p_pf is not None and p_pf["mode"] == "clear_balance" and "先踩弱點板，再打弱點。" in p_pf["why"],
      (p_auto and p_auto["mode"], p_pf and p_pf["mode"], (p_pf or {}).get("why", w_pf)[:120]))
p_nl, _ = SM.decide(mobs_rl, dict(rl.land, panels=[dict(q, lit=False) for q in rl.land["panels"]]), "pierce", (), 1, rl.balls, FIELD, rl.aspect, priority="panels_first", rule_src="x")
check("panels_first 但弱點板都暗著：不適用，和 auto 同方向同 mode、why 寫「沒看到亮著的弱點板」",
      p_nl is not None and (p_nl["mode"], p_nl["deg"]) == (p_auto["mode"], p_auto["deg"]) and "沒看到亮著的弱點板" in p_nl["why"], p_nl and (p_nl["mode"], p_nl["why"][:80]))
# plan_smart 讀 stage：smart_rules 會傳到 decide
_dec_seen = {}
_dec_orig = SM.decide
SM.decide = lambda *a, **kw: (_dec_seen.update(kw), (None, "spy"))[1]
try:
    SM.plan_smart(SmartDev(os.path.join(FX, kn.rel), kn.aspect), dict(stage_of("kemono"), smart_rules={"priority": "boss_first"}), 1, kn.balls)
    k1 = dict(_dec_seen)
    _dec_seen.clear()
    SM.plan_smart(SmartDev(os.path.join(FX, kn.rel), kn.aspect), stage_of("kemono"), 1, kn.balls)
    k2 = dict(_dec_seen)
    _dec_seen.clear()
    SM.plan_smart(SmartDev(os.path.join(FX, kn.rel), kn.aspect), {"id": "kemono"}, 1, kn.balls)
    k3 = dict(_dec_seen)
finally:
    SM.decide = _dec_orig
check("plan_smart：smart_rules／guide 推導的優先序傳進 decide（boss_first、kemono guide→mobs_first、什麼都沒有→auto 空來源）",
      k1.get("priority") == "boss_first" and k2.get("priority") == "mobs_first"
      and {k: v for k, v in k3.items() if k != "hp"} == {"priority": "auto", "rule_src": ""}, (k1, k2, k3))
check("plan_smart：HP 條讀值（hp.read 的 dict）也傳進 decide（2026-12-08）", isinstance(k3.get("hp"), dict) and "low" in k3["hp"], k3.get("hp"))

# ---------------------------------------------------------------- ⑤ 全自動 SS：loop.ss_boss 真值表、devices.ss 結構、真實 OK 燈
it_boss = [{"text": "BOSS", "x": 0.5, "y": 0.1}]
it_none = [{"text": "BATTLE", "x": 0.05, "y": 0.9}]
pk_sb = {"kind": "smart", "route": {"targets": [{"boss": False}, {"boss": True}]}}
pk_sn = {"kind": "smart", "route": {"targets": [{"boss": False}]}}
pk_ab = {"kind": "ally", "route": {"targets": [{"boss": True}]}}
TT = [("OCR 有 BOSS、pick 是最近隊友", it_boss, {"kind": "ally", "route": None}, True), ("OCR 沒有、smart＋boss target", it_none, pk_sb, True),
      ("OCR 沒有、smart 沒有 boss target", it_none, pk_sn, False), ("OCR 沒有、非 smart 有 boss target", it_none, pk_ab, False),
      ("空輸入", [], {}, False), ("pick 是 None", [], None, False), ("smart 但 boss＝1（不是 True）", it_none, {"kind": "smart", "route": {"targets": [{"boss": 1}]}}, False),
      ("smart 的 route 不是 dict", it_none, {"kind": "smart", "route": [1]}, False)]
for name, it_, pk_, want in TT:
    check(f"loop.ss_boss：{name} → {want}", LP.ss_boss(it_, pk_) is want, LP.ss_boss(it_, pk_))
for dv in ("iphone7", "iphone8", "ipad", "main16pm"):
    s_ = PROFILES[dv].get("ss")
    ok_ = isinstance(s_, dict) and len(s_.get("x", ())) == 4 and all(a < b for a, b in zip(s_["x"], s_["x"][1:])) and s_["ok_y"][0] < s_["tap_y"] < s_["ok_y"][1]
    check(f"devices.PROFILES[{dv}]['ss']：4 個 x 遞增、ok_y[0] < tap_y < ok_y[1]", ok_, s_)


def ss_lamps(items, ss):
    """ms/battle/ss.py 同一條判斷式（lit_tap；2026-12-11 從 loop._play_stage 搬過去，逐字不變）：每一格的 OK 燈有沒有亮。"""
    return [any(SC.norm(i["text"]).upper() == "OK" and ss["ok_y"][0] <= i["y"] <= ss["ok_y"][1]
                and abs(i["x"] - ss["x"][slot - 1]) < ss.get("x_tol", 0.10) for i in items) for slot in (1, 2, 3, 4)]


def ss_items(rel, dev):
    """vision.json → 遊戲座標（同 tools/test_bond_nav.py 的 load()：用 rect 換算、rect 外的字丟掉）。"""
    it = json.load(open(os.path.join(FX, rel), encoding="utf-8"))
    it = it if isinstance(it, list) else it["items"]
    x0, y0, x1, y1 = PROFILES[dev]["rect"]
    return [dict(i, x=(i["x"] - x0) / (x1 - x0), y=(i["y"] - y0) / (y1 - y0)) for i in it if x0 <= i["x"] <= x1]


_lp_src = open(os.path.join(ROOT, "ms", "battle", "ss.py"), encoding="utf-8").read()     # 2026-12-11 判斷式從 loop.py 搬到 ss.py
check("ss_lamps 和 ms/battle/ss.py 是同一條判斷式（ss.py 原文還在；改了要一起改這裡）",
      'S.norm(i["text"]).upper() == "OK" and ss["ok_y"][0] <= i["y"] <= ss["ok_y"][1]' in _lp_src
      and 'and abs(i["x"] - ss["x"][slot - 1]) < ss.get("x_tol", 0.10) for i in items)' in _lp_src)
l8 = ss_lamps(ss_items("coop/iphone8_battle_ss_ready.vision.json", "iphone8"), PROFILES["iphone8"]["ss"])
check("真實 iphone8_battle_ss_ready：第 1、3、4 格 OK 亮（第 2 格 OCR 讀成「OK®」不算、第 5 個 x 0.84 的 OK 不屬於任何格）", l8 == [True, False, True, True], l8)
lp = ss_lamps(ss_items("coop/ipad_battle_ss_ready.vision.json", "ipad"), PROFILES["ipad"]["ss"])
check("真實 ipad_battle_ss_ready（rect 換算後）：四格 OK 都亮", lp == [True, True, True, True], lp)
check("　沒換算（直接用 iPad 原始座標）時對不上（換算確實必要）", ss_lamps(ss_items("coop/ipad_battle_ss_ready.vision.json", "iphone8"), PROFILES["ipad"]["ss"]) != lp)

# ---------------------------------------------------------------- 愛心板（land["hearts"] 的 kind＝"panel"，2026-12-10）
# 真實截圖 bond/20261104-224806/iphone8/094.png（左邊有一顆愛心，同 test_board_v2 的殘血測試）；**合成**：把 ONNX 認到的那顆愛心
# 標成 kind＝"panel"（terrain 認愛心板是另一個人在做，還沒有真實愛心板截圖）。HP 用 dict 指定（low 是 True／False＝這台驗證過）。
a94 = V.load(os.path.join(FX, "bond", "20261104-224806", "iphone8", "094.png"), FULL)
b94 = {n: (V.ball_x(n, x), y) for n, (x, y, _v) in V.find_labels(a94).items()}
t94, l94 = SM.scene(a94, "", balls=b94)
pad94 = dict(l94, hearts=[dict(h, kind="panel") for h in l94["hearts"]])
A94 = 750 / 1334
check("094：ONNX 認到 1 顆愛心（愛心板測試的底圖）", len(l94["hearts"]) == 1, l94["hearts"])


def d94(land, hp, me=1, kind="bounce"):
    return SM.decide(t94, land, kind, (), me, b94, FIELD, A94, hp=hp)


for me in (1, 3):
    base94, _ = d94(pad94, None, me)
    pk, wk = d94(pad94, {"ratio": 0.40, "low": False, "at_least": False}, me)
    results.append(pk)
    check(f"094 第 {me} 顆：愛心板＋HP 0.40（確定、>= hp.LOW）→ heal_heart，只看愛心板、標稱線踩到板、target 是板",
          pk is not None and pk["mode"] == "heal_heart" and pk["nominal"]["claim"] == "pad"
          and all(v["heart"] >= 1 for v in pk["nominal"]["by_kind"].values()) and pk["heart"] >= SM.HEART_REACH_MIN
          and pk["target"] == [round(l94["hearts"][0]["x"] / 750, 4), round(l94["hearts"][0]["y"] / 1334, 4)]
          and "踩愛心板補血" in pk["why"] and "HP 約 40%＜45%" in pk["why"] and "碰 愛心板" in pk["why"],
          (pk and (pk["mode"], pk["why"][:200]), wk[:200]))
    same = {
        "愛心板＋HP 0.50（>= HEAL_PANEL_LOW）": d94(pad94, {"ratio": 0.50, "low": False}, me)[0],
        "愛心板＋HP 看不清楚（ratio None）": d94(pad94, {"ratio": None, "low": None}, me)[0],
        "愛心板＋HP 0.40 但這台沒驗證（low None，例如 iPad）": d94(pad94, {"ratio": 0.40, "low": None}, me)[0],
        "愛心板＋HP「至少」0.40（at_least）": d94(pad94, {"ratio": 0.40, "low": False, "at_least": True}, me)[0],
        "愛心板＋HP ratio 不是有限數": d94(pad94, {"ratio": float("nan"), "low": False}, me)[0],
    }
    for name, r in same.items():
        check(f"094 第 {me} 顆：{name} → 不補血，和沒給 hp 整份相同（{base94 and base94['mode']}）",
              r is not None and r["mode"] != "heal_heart" and json.dumps(r, sort_keys=True) == json.dumps(base94, sort_keys=True),
              r and (r["mode"], r["why"][:120]))
    nb, _ = d94(l94, None, me)
    nh40, _ = d94(l94, {"ratio": 0.40, "low": False}, me)
    check(f"094 第 {me} 顆：一般愛心（不是板）＋HP 0.40 → 行為不變（和沒給 hp 整份相同，一般愛心照舊只看 hp.LOW）",
          nh40 is not None and nh40["mode"] != "heal_heart" and json.dumps(nh40, sort_keys=True) == json.dumps(nb, sort_keys=True),
          nh40 and nh40["mode"])
    nlow, _ = d94(l94, {"ratio": 0.20, "low": True}, me)
    plow, _ = d94(pad94, {"ratio": 0.20, "low": True}, me)
    check(f"094 第 {me} 顆：殘血（low True）時一般愛心照舊 heal_heart（claim＝heart）；愛心板也照殘血規則吃，why 註明其中愛心板",
          nlow and nlow["mode"] == "heal_heart" and nlow["nominal"]["claim"] == "heart" and "愛心板" not in nlow["why"]
          and plow and plow["mode"] == "heal_heart" and plow["deg"] == nlow["deg"] and "其中愛心板 1 個" in plow["why"],
          (nlow and nlow["why"][:120], plow and plow["why"][:120]))
nh0, _ = d94(dict(l94, hearts=[]), {"ratio": 0.2, "low": True})
check("殘血但沒有愛心：why 寫「沒看到愛心或愛心板」（12/10 實機 log 的「殘血但沒看到愛心」）",
      nh0 is not None and nh0["mode"] != "heal_heart" and "沒看到愛心或愛心板" in nh0["why"], nh0 and nh0["why"][:160])
check("hp_sure：只有有限數、非「至少」、low 是 True／False 才算確定",
      SM.hp_sure({"ratio": 0.4, "low": False}) and SM.hp_sure({"ratio": 0.2, "low": True})
      and not any(SM.hp_sure(h) for h in (None, {}, {"ratio": None, "low": None}, {"ratio": 0.4, "low": None},
                                          {"ratio": 0.4, "low": False, "at_least": True}, {"ratio": True, "low": False},
                                          {"ratio": float("inf"), "low": False}, {"ratio": "0.4", "low": False})))
check("常數：HEAL_PANEL_LOW＝0.45（> hp.LOW）", SM.HEAL_PANEL_LOW == 0.45)

# ---------------------------------------------------------------- 全部結果都能轉成嚴格 JSON
check(f"{len(results)} 個決策結果都能 json.dumps(allow_nan=False)", all(jsonable(r) for r in results),
      [r for r in results if not jsonable(r)][:1])

print("全部通過" if not bad else f"{bad} 項失敗")
sys.exit(1 if bad else 0)
