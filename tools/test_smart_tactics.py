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

# ---------------------------------------------------------------- 全部結果都能轉成嚴格 JSON
check(f"{len(results)} 個決策結果都能 json.dumps(allow_nan=False)", all(jsonable(r) for r in results),
      [r for r in results if not jsonable(r)][:1])

print("全部通過" if not bad else f"{bad} 項失敗")
sys.exit(1 if bad else 0)
