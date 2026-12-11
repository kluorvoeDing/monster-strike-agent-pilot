"""board_v2（11 類 ONNX）接進戰鬥：detector 選模型／不可靠類別、terrain 的盾／傷害壁／愛心、planner 的盾碰撞／傷害壁扣分／愛心、
smart 的主手機／iPad 小怪與殘血吃愛心、hp 條讀值。全部離線（硬碟上的真實截圖＋合成輸入），不碰手機。

圖（真實截圖）：
- tools/fixtures/bond/20261104-224806/{iphone8,ipad,main16pm}/：刷羈絆三台同一場（151／130／157 同一秒；094／097 同一秒、有愛心）。
- tools/fixtures/smart_1207/200037_002_before.jpg：BOSS 身旁 3 個有翅膀的盾（12/7 實機那發反射卡點沒成立）。
- tools/fixtures/training/live1111/iphone8_timeout_battle_noslot.png：HP 10944/80404（14%）。
- tools/fixtures/reizetsu/36_boss2_t4.png（16PM）：HP 33283/102885（32%）；39_boss2_t9.png：43094/102885（42%）。
- tools/fixtures/hp/iphone8_dim_{olive,purple}_full.jpg：滿血但 HP 條整條變暗（灰綠／灰紫），
  .debug_captures/shots/iphone8/20261205-235332_001_before.jpg、20261206-055136_001_before.jpg 複製過來。
"""
import json
import math
import os
import statistics
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tools")]
os.environ.setdefault("MS_SHOTS_DIR", tempfile.mkdtemp(prefix="ms_shots_"))
os.environ["MS_USE_ONNX"] = "1"
# 2026-12-10 board_v3 進來後預設模型改成 v3；本檔驗的是 v2 的行為（類別、不可靠類別、門檻前提），所以固定 v2。v3 的選模型另外測。
os.environ["MS_BOARD_MODEL"] = "v2"
import numpy as np  # noqa: E402
from ms.battle import detector as DT  # noqa: E402
from ms.battle import hp as HP  # noqa: E402
from ms.battle import planner as RP  # noqa: E402
from ms.battle import smart as SM  # noqa: E402
from ms.battle import terrain as TR  # noqa: E402
from ms.battle import view as V  # noqa: E402
from ms.core.devices import PROFILES  # noqa: E402

FX = os.path.join(ROOT, "tools", "fixtures")
SYNC = os.path.join(FX, "bond", "20261104-224806")
FULL = (0.0, 0.0, 1.0, 1.0)
bad = 0


def check(name, ok, info=""):
    global bad
    bad += not ok
    print(("✅ " if ok else "❌ ") + name + ("" if ok else f"：{info}"))


def arr(dev, path):
    return V.load(path, PROFILES[dev]["rect"])


def sync(dev, n):
    return arr(dev, os.path.join(SYNC, dev, n + ".png"))


HAS_V2 = os.path.exists(DT.MODEL_V2) and os.path.exists(DT.INFO_V2)
info2 = json.load(open(DT.INFO_V2, encoding="utf-8")) if HAS_V2 else {}
info1 = json.load(open(DT.INFO_V1, encoding="utf-8"))

# ================================================================ 1. detector：v2 優先、v1 退回、類別從 json 讀
check("board_v1.onnx／board_v1.json 都還在（退回用）", os.path.exists(DT.MODEL_V1) and os.path.exists(DT.INFO_V1))
check("MS_BOARD_MODEL=v2：用 board_v2（pick_model、MODEL_PATH）", not HAS_V2 or (DT.pick_model() == (DT.MODEL_V2, DT.INFO_V2) and DT.MODEL_PATH == DT.MODEL_V2),
      (DT.pick_model(), DT.MODEL_PATH))
check("模組的 CLASSES／UNRELIABLE／UNRELIABLE_ON_DEVICE 都是從預設 json 讀的",
      DT.CLASSES == tuple(info2.get("classes") or info1["classes"])
      and DT.UNRELIABLE == frozenset(info2.get("unreliable_classes") or info1["unreliable_classes"])
      and DT.UNRELIABLE_ON_DEVICE == {d: frozenset(v) for d, v in (info2.get("unreliable_on_device") or {}).items()},
      (DT.CLASSES, DT.UNRELIABLE, DT.UNRELIABLE_ON_DEVICE))
_m2, _m3 = DT.MODEL_V2, DT.MODEL_V3
DT.MODEL_V2 = os.path.join(FX, "沒有這個_v2.onnx")
DT.MODEL_V3 = os.path.join(FX, "沒有這個_v3.onnx")      # v3 也藏起來：只驗「v2 不在就退回 v1」
try:
    check("v2（和 v3）不在：pick_model 退回 v1", DT.pick_model() == (DT.MODEL_V1, DT.INFO_V1), DT.pick_model())
finally:
    DT.MODEL_V2, DT.MODEL_V3 = _m2, _m3
os.environ["MS_BOARD_MODEL"] = "v1"
check("MS_BOARD_MODEL=v1：強制 v1", DT.pick_model() == (DT.MODEL_V1, DT.INFO_V1))
os.environ["MS_BOARD_MODEL"] = "v2"
check("BoardDetector(只給 v1 模型檔)：說明檔照檔名配對", DT.BoardDetector(DT.MODEL_V1).info_path == DT.INFO_V1)

a8 = sync("iphone8", "094")
det1 = DT.BoardDetector(DT.MODEL_V1, DT.INFO_V1).detect(a8, SM.det_conf())
check("v1 偵測器：8 類（沒有 shield／heart 鍵），mine 不在 by_class，model＝board_v1.onnx",
      det1.ok and set(det1.by_class) == set(info1["classes"]) - {"mine"} and det1.model == "board_v1.onnx", (det1, det1.why))
if HAS_V2:
    det2 = DT.BoardDetector().detect(a8, SM.det_conf())
    unrel = set(info2["unreliable_classes"])
    check("v2 偵測器：by_class＝json 的 11 類扣掉不可靠類別（move_panel、mine、damage_wall）",
          det2.ok and set(det2.by_class) == set(info2["classes"]) - unrel and unrel == {"move_panel", "mine", "damage_wall"},
          (sorted(det2.by_class), sorted(unrel)))
    check("v2 的 device：圖高 1334 認成 iphone8、model＝board_v2.onnx", det2.device == "iphone8" and det2.model == "board_v2.onnx",
          (det2.device, det2.model))
    check("detector.device_of：1334→iphone8、1282→ipad、1630／1633→main16pm、認不得→空字串",
          [DT.device_of(h) for h in (1334, 1282, 1630, 1633, 1000)] == ["iphone8", "ipad", "main16pm", "main16pm", ""])
    # 不可靠類別：合成一張「模型輸出」直接走 _run（真實圖不一定有 damage_wall），確認預設不輸出、要明講才放進 unreliable
    d2 = DT.BoardDetector()
    d2._load()
    nc = len(d2.classes)

    class _Sess:
        def __init__(self, cls_scores):
            self.cls_scores = cls_scores

        def run(self, _o, _i):
            out = np.zeros((1, 4 + nc, 8400), np.float32)
            for j, (c, sc) in enumerate(self.cls_scores):
                out[0, :4, j] = (180 + 50 * j, 200, 40, 40)          # letterbox 裡圖的範圍是 x 140～500
                out[0, 4 + d2.classes.index(c), j] = sc
            return [out]

    _sess = d2._sess
    d2._sess = _Sess([("damage_wall", 0.9), ("mine", 0.9), ("move_panel", 0.99), ("warp", 0.9), ("shield", 0.9), ("heart", 0.9)])
    try:
        r0 = d2.detect(a8, SM.det_conf())
        r1 = d2.detect(a8, SM.det_conf(), include_unreliable=True)
        rp = d2.detect(a8, SM.det_conf(), device="ipad")
        rp1 = d2.detect(a8, SM.det_conf(), include_unreliable=True, device="ipad")
    finally:
        d2._sess = _sess
    check("不可靠類別（damage_wall、mine、move_panel）預設不輸出、不在 by_class",
          all(c not in r0.by_class for c in unrel) and r0.unreliable == {} and len(r0["shield"]) == 1 and len(r0["heart"]) == 1,
          (r0.to_dict(), r0.unreliable))
    check("include_unreliable=True：放在 unreliable、不混進 by_class", set(r1.unreliable) == unrel and all(c not in r1.by_class for c in unrel),
          r1.unreliable)
    check("unreliable_on_device：iPad 的 warp 預設不輸出（by_class 有鍵但是空的），iPhone 8 照常",
          rp.by_class.get("warp") == [] and len(r0["warp"]) == 1 and rp.device == "ipad", (rp.to_dict(), r0["warp"]))
    check("　iPad＋include_unreliable：warp 放在 unreliable", len(rp1.unreliable.get("warp", [])) == 1 and rp1.by_class["warp"] == [],
          rp1.unreliable)
    # json 類別數和模型輸出對不上：安全退回空結果
    tmpj = os.path.join(tempfile.mkdtemp(), "board_v2.json")
    json.dump(dict(info2, classes=info2["classes"][:8]), open(tmpj, "w", encoding="utf-8"))
    rb = DT.BoardDetector(DT.MODEL_V2, tmpj).detect(a8)
    check("json 類別數和模型輸出對不上：回空結果、不丟例外", not rb.ok and "對不上" in rb.why, rb.why)
os.environ["MS_USE_ONNX"] = "0"
r_off = DT.detect(a8)
os.environ["MS_USE_ONNX"] = "1"
check("MS_USE_ONNX=0：detect 回空結果", not r_off.ok and "MS_USE_ONNX" in r_off.why)

# 延遲：純 onnxruntime（sess.run）與整個 detect；忙的時候最多量 5 輪取最好的
d0 = DT.default()
d0.detect(a8)
best_run = best_det = 1e9
for _ in range(5):
    tr, td = [], []
    for _i in range(15):
        t0 = time.perf_counter()
        d0._sess.run(None, {d0._in_name: d0._buf})
        tr.append((time.perf_counter() - t0) * 1000)
        t0 = time.perf_counter()
        d0.detect(a8)
        td.append((time.perf_counter() - t0) * 1000)
    best_run, best_det = min(best_run, statistics.median(tr)), min(best_det, statistics.median(td))
    if best_run < 25:
        break
    time.sleep(1.0)
# 只印不判：check_nav 並行跑時 CPU 滿載會量到 50～100 ms（不是程式變慢）；整個 detect 的上限由 test_vision_detector.py 守。
print(f"   （延遲，只供參考：{os.path.basename(d0.model_path)} 純 onnxruntime 中位數 {best_run:.1f} ms、整個 detect {best_det:.1f} ms）")

# ================================================================ 2. terrain：盾、愛心、傷害壁
a02 = V.load(os.path.join(FX, "smart_1207", "200037_002_before.jpg"), FULL)
land02 = TR.find_universal(a02, "lib_notrap")
if HAS_V2:
    sh = land02["shields"]
    # 看圖確認的 3 個盾（像素中心，寬 750）：BOSS 上方、左側、下方
    want = [(230, 550), (115, 727), (303, 812)]
    check("200037_002：BOSS 身旁 3 個有翅膀的盾都認到（離看圖位置 30u 內）、信心 >= ONNX_SHIELD_MIN",
          len(sh) == 3 and all(any(math.dist((s["x"], s["y"]), w) < 30 for s in sh) for w in want)
          and all(s["v"] >= TR.ONNX_SHIELD_MIN and s["hw"] > 0 and s["hh"] > 0 for s in sh), sh)
    h094 = TR.find_universal(a8, "")["hearts"]
    h097 = TR.find_universal(sync("main16pm", "097"), "")["hearts"]
    check("094（iPhone 8）／097（16PM 同一秒）：都看到左邊那顆愛心，扣掉平移後位置差 < 10u",
          len(h094) == 1 and len(h097) == 1 and abs(h094[0]["x"] - h097[0]["x"]) < 10
          and abs(h094[0]["y"] - (h097[0]["y"] - V.y_shift(1630))) < 10 and h094[0]["r"] > 0, (h094, h097))
land_v1 = TR.find_universal(a02, "lib_notrap", det=DT.BoardDetector(DT.MODEL_V1, DT.INFO_V1).detect(a02, SM.det_conf()))
check("v1 結果（沒有新類別）：shields／hearts／damage_walls 都是空的", all(land_v1[k] == [] for k in ("shields", "hearts", "damage_walls")))
os.environ["MS_USE_ONNX"] = "0"
land_off = TR.find_universal(a02, "lib_notrap")
os.environ["MS_USE_ONNX"] = "1"
check("MS_USE_ONNX=0：新鍵都有、都是空的", all(land_off[k] == [] for k in TR.NEW_KEYS), {k: land_off[k] for k in TR.NEW_KEYS})

# 傷害壁：合成框（damage_wall 是不可靠類別，真實輸出平常沒有）
H8, F8 = 1334.0, PROFILES["iphone8"]["field"]
x0u, x1u, y0u, y1u = RP.bounds(750 / 1334, F8)


def gbox(cx, cy, hw, hh, conf=0.8, H=H8):
    return {"x": cx / 750, "y": cy / H, "x0": (cx - hw) / 750, "y0": (cy - hh) / H, "x1": (cx + hw) / 750, "y1": (cy + hh) / H,
            "w": 2 * hw / 750, "h": 2 * hh / H, "conf": conf}


segs = TR.wall_segments([gbox(375, y0u - 40, 200, 12), gbox(x0u - 40, 600, 12, 150), gbox(x1u + 30, 500, 15, 100),
                         gbox(375, y1u + 40, 100, 10), gbox(375, 500, 60, 10)], 750, H8, F8)
check("傷害壁框 → 四面牆區段（上、左、右、下；場中間的不算）",
      [s["side"] for s in segs] == ["top", "left", "right", "bottom"]
      and abs(segs[0]["lo"] - 175) < 0.2 and abs(segs[0]["hi"] - 575) < 0.2 and abs(segs[1]["lo"] - 450) < 0.2, segs)
check("傷害壁：認不得裝置（沒有 field）就不輸出", TR.wall_segments([gbox(375, y0u - 40, 200, 12)], 750, 1000.0, None) == [])
syn = DT.BoardDetections({"damage_wall": [gbox(375, y0u - 40, 200, 12)], "shield": [gbox(375, 500, 40, 35, 0.44)],
                          "heart": [gbox(200, 700, 30, 30, 0.5)]}, ok=True, model="board_v2.onnx")
lsyn = TR.find_universal(a8, "", det=syn)
check("find_universal：合成 det 的傷害壁進 damage_walls；盾信心 0.44 < 0.45 不算；愛心進 hearts",
      [s["side"] for s in lsyn["damage_walls"]] == ["top"] and lsyn["shields"] == [] and len(lsyn["hearts"]) == 1, lsyn)

# 重力護罩半徑上限 GRAVITY_MAX_R（2026-12-08）：真實重力圈全保留、BOSS 招式特效的超大框丟掉。全部真實截圖。
GRAV_REAL = [("iphone8", "countdown/iphone8/20261204-084404_008_before.jpg", 250),     # 訓練冒險 BOSS 大圈 r≈258.6（v1 272.2）
             ("iphone8", "countdown/iphone7/20261204-090204_018_before.jpg", 240),     # 同關 iPhone 7 r≈250.2
             ("iphone8", "countdown/iphone7/20261204-090204_019_before.jpg", 230),     # v2 r≈241.7＋114.4；v1 r≈280.7（v1 真實最大）
             ("iphone8", "board/kemono_boss3_shift.jpg", 245),                          # kemono 大圈 r≈254.8＋三個小圈
             ("ipad", "training/demo/ipad/121721.png", 140)]                            # iPad r≈151.7


def grav_raw(a, det):
    h = a.shape[0]
    return [round((float(b["w"]) * 750 + float(b["h"]) * h) / 4, 1) for b in det.by_class.get("gravity") or []
            if float(b["conf"]) >= TR.ONNX_GRAVITY_MIN]


check("GRAVITY_MAX_R 在真實最大（v1 280.7）與 162 誤判框（336.9）之間", 280.7 < TR.GRAVITY_MAX_R < 336.9, TR.GRAVITY_MAX_R)
for dev, rel, big in GRAV_REAL:
    a = arr(dev, os.path.join(FX, rel))
    for tag, dt in (("v2", DT.BoardDetector() if HAS_V2 else None), ("v1", DT.BoardDetector(DT.MODEL_V1, DT.INFO_V1))):
        if dt is None:
            continue
        det = dt.detect(a, SM.det_conf())
        raw = grav_raw(a, det)
        kept = [g["r"] for g in TR.find_universal(a, "", det=det)["gravities"]]
        if not raw:
            # v2 是主力模型：這幾張一定要認到圈，不然底下的「全保留」等於沒測（模型換了要重看）；v1 只是退回用，沒認到就跳過
            check(f"真實重力圈 {rel}（{tag}）：原始輸出有過門檻的 gravity 框（前提）", tag != "v2", raw)
            continue
        floor = big if tag == "v2" else 0          # 大圈的大小下限是照 v2 量的；v1 框大小不同（iPad 121721 v1 只有 129.3），只驗全保留
        check(f"真實重力圈 {rel}（{tag}）：原始框全部保留" + (f"、最大圈 >= {big}u" if floor else "") + f"（原始 {sorted(raw)}）",
              sorted(kept) == sorted(raw) and max(kept) >= floor, (raw, kept))
if HAS_V2:
    a162 = sync("iphone8", "162")
    det162 = DT.BoardDetector().detect(a162, SM.det_conf())
    raw162 = grav_raw(a162, det162)
    check("162（iPhone 8，BOSS 招式特效）：v2 原始輸出真的有過門檻、半徑超過上限的 gravity 框（前提，模型換了要重看）",
          any(r > TR.GRAVITY_MAX_R for r in raw162), raw162)
    check("162（iPhone 8）：find_universal 把超大框丟掉，gravities 是空的",
          TR.find_universal(a162, "", det=det162)["gravities"] == [], TR.find_universal(a162, "", det=det162)["gravities"])
    for d in ("ipad", "main16pm"):
        check(f"162（{d}，同一場）：沒有重力圈", TR.find_universal(sync(d, "162"), "")["gravities"] == [])

# ================================================================ 3. planner：盾、傷害壁、愛心
ASP = 750 / 1334
START = (375 / 750, 900 / 1334)
SHL = {"shields": [{"x": 375.0, "y": 500.0, "hw": 40.0, "hh": 35.0, "v": 0.9}]}
pb = RP.trace(START, 90.0, [], "bounce", ASP, field=F8, land=SHL)
pp = RP.trace(START, 90.0, [], "pierce", ASP, field=F8, land=SHL)
check("盾擋住反射球：往上 90° 在盾下緣＋球半徑（y≈575u）彈回", abs(pb[1][1] * 1334 - (500 + 35 + RP.BALL_R)) < 1, pb[:3])
check("貫通球穿過盾：直接到上牆", abs(pp[1][1] * 1334 - y0u) < 1, pp[:3])
nb = SM.nominal(START, 90.0, [], "bounce", ASP, F8, SHL, (), pb)
check("nominal 和畫出的線一致（反射球撞盾不算命中）", nb["hits"] == 0 and nb["dw"] == 0 and nb["heart"] == 0, nb)
foe = [{"x": 375 / 750, "y": 300 / 1334, "r": 0.07}]
cb = RP.combo_at(START, {2: (375 / 750, 420 / 1334)}, foe, "bounce", ASP, 90.0, field=F8, land=SHL)
cp = RP.combo_at(START, {2: (375 / 750, 420 / 1334)}, foe, "pierce", ASP, 90.0, field=F8, land=SHL)
check("撞隊友（combo_at）：反射球算到盾為止（盾後面的隊友不算）、貫通球照算", cb == {} and 2 in cp, (cb, cp))
foes = [{"x": 200 / 750, "y": 400 / 1334, "r": 0.07}, {"x": 560 / 750, "y": 350 / 1334, "r": 0.07}]
base_b = RP.plan(START, [], foes, "bounce", ASP, "balance", field=F8, land={}, robust=True)
check("沒有盾／傷害壁的 land：plan 結果和沒給 land 逐位元相同", json.dumps(base_b) == json.dumps(RP.plan(START, [], foes, "bounce", ASP,
      "balance", field=F8, robust=True)))
pk_plain = RP.plan(START, [], foes, "pierce", ASP, "balance", field=F8, robust=True)
check("貫通球：有盾的 land 和沒有盾逐位元相同（盾只擋反射球）",
      json.dumps(RP.plan(START, [], foes, "pierce", ASP, "balance", field=F8, land=SHL, robust=True)) == json.dumps(pk_plain))
check("反射球：有盾時 plan 結果不同（盾有算進去）",
      json.dumps(RP.plan(START, [], foes, "bounce", ASP, "balance", field=F8, land=SHL, robust=True)) != json.dumps(base_b))

# 傷害壁：整面上牆都是傷害壁。往上 90° 的線一定撞上牆
DWL = {"damage_walls": [{"side": "top", "lo": x0u - 50, "hi": x1u + 50, "v": 0.9}]}
r_ = RP._simulate(RP.to_u(*START, ASP), np.array([90.0]), 1, [], "pierce", RP.bounds(ASP, F8), 900.0, np.random.default_rng(0),
                  dict(deg=0.0, pos=0.0, r=0.0), [], dwalls=RP.dwalls_of(DWL, ()))
check("_simulate：往上的線撞上牆傷害壁 1 次（反彈照舊）", float(r_[8][0]) == 1.0, r_[8])
check("有反傷害壁（dw）時 dwalls_of 是空的", RP.dwalls_of(DWL, ("dw",)) == [] and len(RP.dwalls_of(DWL, ())) == 1)
top_foe = [{"x": 375 / 750, "y": 330 / 1334, "r": 0.07}]
p_no = RP.plan(START, [], top_foe, "pierce", ASP, "balance", field=F8, land={}, robust=True)
p_dw = RP.plan(START, [], top_foe, "pierce", ASP, "balance", field=F8, land=DWL, robust=True)
p_ok = RP.plan(START, [], top_foe, "pierce", ASP, "balance", field=F8, land=DWL, skills=("dw",), robust=True)


def dw_of(deg):
    """這個方向（照 PATHS 抽路程、加誤差 25 條）平均撞傷害壁幾次。"""
    return float(np.mean(RP._simulate(RP.to_u(*START, ASP), np.array([deg]), 25, [RP.box_of(top_foe[0], ASP)], "pierce",
                                      RP.bounds(ASP, F8), None, np.random.default_rng(3), RP.NOISE, [],
                                      dwalls=RP.dwalls_of(DWL, ()))[8]))


check("無反傷害壁：自動避開火牆（選的方向平均撞傷害壁次數比不管傷害壁時選的少，結果帶 dw_hits）",
      "dw_hits" in p_dw[0] and dw_of(p_dw[0]["deg"]) < dw_of(p_no[0]["deg"]), (p_no[0]["deg"], dw_of(p_no[0]["deg"]), p_dw[0]))
check("有反傷害壁（dw）：和沒有傷害壁逐位元相同", json.dumps(p_ok) == json.dumps(p_no))
SHH = {"hearts": [{"x": 120.0, "y": 600.0, "r": 30.0, "v": 0.9}]}
r_h = RP._simulate(RP.to_u(*START, ASP), np.array([180.0 - math.degrees(math.atan2(300, 255))]), 1, [], "pierce", RP.bounds(ASP, F8),
                   900.0, np.random.default_rng(0), dict(deg=0.0, pos=0.0, r=0.0), [], hearts=[(120.0, 600.0, 30.0)])
check("_simulate：朝愛心的線吃到愛心", bool(r_h[9][0].any()), r_h[9])

# ================================================================ 4. smart：主手機／iPad 小怪、殘血吃愛心、盾的 why


class Dev:
    def __init__(self, name, png):
        self.name, self.profile, self.rect, self.last_png = name, PROFILES[name], PROFILES[name]["rect"], png

    def aspect(self):
        return self.profile["aspect"]


SYNC_FR = {"iphone8": "151", "ipad": "130", "main16pm": "157"}
cnt = {}
for d, n in SYNC_FR.items():
    a = sync(d, n)
    t, _land = SM.scene(a, "")
    cnt[d] = (len([e for e in t if not e.get("boss")]), sum(e.get("src") == "onnx" for e in t), len(V.bar_frames(a)))
check("同一秒三台看到的小怪數一樣（iPhone 8 血條 6 隻；iPad／16PM 血條只找到 1～2 隻，ONNX 補齊到 6 隻）",
      cnt["iphone8"][0] == cnt["ipad"][0] == cnt["main16pm"][0] == 6 and cnt["iphone8"][1] == 0
      and cnt["ipad"][1] >= 4 and cnt["main16pm"][1] >= 3, cnt)
ta = SM.targets_in(sync("iphone8", "151"), "")
check("iPhone 8：targets_in 和 view.targets 逐位元相同（不補 ONNX 小怪）",
      json.dumps(ta) == json.dumps(V.targets(sync("iphone8", "151"), None, "", det=V.detect_board(sync("iphone8", "151"), SM.det_conf()))))
pos = {}
for d, n in SYNC_FR.items():
    a = sync(d, n)
    pos[d] = sorted((round(e["x"] * 750), round(e["y"] * a.shape[0] - V.y_shift(a.shape[0]))) for e in SM.scene(a, "")[0])
far = {d: max(min(math.dist(p, q) for q in pos["iphone8"]) for p in pos[d]) for d in ("ipad", "main16pm")}
check("　iPad／16PM 的每隻小怪（扣平移）離 iPhone 8 同一隻 < 40u", all(v < 40 for v in far.values()), (far, pos))

for d, n in SYNC_FR.items():
    png = os.path.join(SYNC, d, n + ".png")
    a = sync(d, n)
    balls = {k: (V.ball_x(k, x), y) for k, (x, y, _v) in V.find_labels(a).items()}
    p, why = SM.plan_smart(Dev(d, png), {}, 3, balls)
    tg = (p or {}).get("targets") or []
    check(f"{d} 真實圖 plan_smart：不再是「這台還沒量過牆的位置」、有路線、看得到敵人（不是只有隊友）",
          p is not None and "還沒量過牆" not in why and len([e for e in tg if not e.get("boss")]) >= 4, (why[:200], len(tg)))

# 殘血吃愛心（094：左邊有愛心；HP 用 dict 指定，HP 條讀法另外測）
lab = V.find_labels(a8)
b8 = {k: (V.ball_x(k, x), y) for k, (x, y, _v) in lab.items()}
t8, l8 = SM.scene(a8, "", balls=b8)
for me in (1, 3):
    base, _w = SM.decide(t8, l8, "", (), me, b8, F8, 750 / 1334)
    low, wl = SM.decide(t8, l8, "", (), me, b8, F8, 750 / 1334, hp={"ratio": 0.2, "low": True})
    unk, _wu = SM.decide(t8, l8, "", (), me, b8, F8, 750 / 1334, hp={"ratio": None, "low": None})
    hi, _wh = SM.decide(t8, l8, "", (), me, b8, F8, 750 / 1334, hp={"ratio": 0.9, "low": False})
    check(f"094 第 {me} 顆：殘血 → heal_heart，why 寫「殘血優先吃愛心補血」、標稱線吃到愛心",
          low is not None and low["mode"] == "heal_heart" and "殘血優先吃愛心補血" in low["why"]
          and all(v["heart"] >= 1 for v in low["nominal"]["by_kind"].values()) and low["heart"] >= SM.HEART_REACH_MIN
          and low["target"] == [round(l8["hearts"][0]["x"] / 750, 4), round(l8["hearts"][0]["y"] / 1334, 4)],
          (low and (low["mode"], low["why"][:160]), wl[:160]))
    check(f"094 第 {me} 顆：HP 未知／不低 → 和沒給 hp 一模一樣（{base and base['mode']}）",
          json.dumps(base) == json.dumps(unk) == json.dumps(hi))
nh, wn = SM.decide(t8, dict(l8, hearts=[]), "", (), 1, b8, F8, 750 / 1334, hp={"ratio": 0.2, "low": True})
check("殘血但沒有愛心：照原本的情境，why 寫明", nh is not None and nh["mode"] != "heal_heart" and "沒看到愛心" in nh["why"],
      nh and (nh["mode"], nh["why"][:120]))
dwl = dict(l8, damage_walls=[{"side": "top", "lo": x0u, "hi": x1u, "v": 0.9}])
bd, _ = SM.decide(t8, dwl, "pierce", (), 1, b8, F8, 750 / 1334)
# 2026-12-10：撞兩個隊友（combo）那層不扣傷害壁分；2026-12-11 起那層拿傷害壁排序（避開沒有對應能力的），why 寫「撞兩個隊友那層只拿來排序」；
# plan 來的層才寫「已算進扣分」
check("why 寫明傷害壁（combo：那層只拿來排序；其他模式：已算進扣分）",
      bd is not None and (("傷害壁 1 段：撞兩個隊友那層只拿來排序" in bd["why"] and "已算進扣分" not in bd["why"]) if bd["mode"] == "combo"
                          else "傷害壁 1 段已算進扣分" in bd["why"]), bd and (bd["mode"], bd["why"][-80:]))
if HAS_V2:
    rows = {r["key"]: r for r in json.load(open(os.path.join(FX, "smart_1207", "shots.json"), encoding="utf-8"))}
    r02 = rows["200037_002"]
    bl02 = {int(k): tuple(v) for k, v in r02["balls"].items()}
    t02, l02 = SM.scene(a02, "lib_notrap", balls=bl02)
    best02, w02 = SM.decide(t02, l02, "bounce", (), r02["me"], bl02, F8, r02["aspect"])
    check("200037_002（反射）：why 寫明盾已算進反彈；不再是實機那條沒成立的 157° 卡點",
          "盾 3 個" in (best02["why"] if best02 else w02)
          and not (best02 and best02["mode"] == "bounce_pin" and abs((best02["deg"] - 157 + 180) % 360 - 180) < 12),
          best02 and (best02["mode"], best02["deg"]) or w02[:200])

# ================================================================ 5. HP 條
def hp_of(dev, rel):
    return HP.read(arr(dev, os.path.join(FX, rel)))


r = hp_of("iphone8", "training/live1111/iphone8_timeout_battle_noslot.png")
check("iPhone 8 HP 10944/80404（13.6%）：讀成 0.13～0.15、殘血", r["low"] is True and 0.13 <= r["ratio"] <= 0.15, r)
r = hp_of("main16pm", "reizetsu/36_boss2_t4.png")
check("16PM HP 33283/102885（32.3%）：讀成 0.32～0.33、殘血", r["low"] is True and 0.32 <= r["ratio"] <= 0.335, r)
r = hp_of("main16pm", "reizetsu/39_boss2_t9.png")
check("16PM HP 43094/102885（41.9%）：讀成 0.415～0.43、不是殘血", r["low"] is False and 0.415 <= r["ratio"] <= 0.43, r)
# 2026-12-10 xmas_santathese 連線（四台共用 HP）的出手前截圖：引擎說「殘血但沒看到愛心」的那幾張，畫面上的 HP 數字都對得上讀值
# （不是誤讀；真正的問題是場上的愛心板沒認出來，見 tools/test_heart_panel.py）。21_main16pm_hp34_misread 檔名寫「誤讀」，
# 但畫面數字是 34780/104232＝33.4%，讀 0.338 是對的。q85 JPG，數字在 .vision.json。
for rel, dev, cur, top in (("event_santathese_1210/21_main16pm_hp34_misread.jpg", "main16pm", 34780, 104232),
                           ("heart_panel_1210/hp_main16pm_10pct.jpg", "main16pm", 10740, 104236),
                           ("heart_panel_1210/hp_main16pm_32pct.jpg", "main16pm", 32964, 104244),
                           ("heart_panel_1210/hp_iphone8_2pct.jpg", "iphone8", 2540, 104236),
                           ("heart_panel_1210/hp_iphone7_18pct.jpg", "iphone7", 18316, 104236),
                           ("heart_panel_1210/hp_iphone7_44pct.jpg", "iphone7", 45654, 104236)):
    r = hp_of(dev, rel)
    want = cur / top
    check(f"12/10 {dev} HP {cur}/{top}（{want:.1%}）：讀值差 ≤0.01、{'殘血' if want < HP.LOW else '不是殘血'}",
          r["ratio"] is not None and not r["at_least"] and abs(r["ratio"] - want) <= 0.01 and r["low"] is (want < HP.LOW),
          r)
for d, n in SYNC_FR.items():
    r = HP.read(sync(d, n))
    check(f"{d} {n} 滿血：讀成「至少 {r['ratio'] or 0:.0%}」" + ("、iPad 沒驗證過 → low=None" if d == "ipad" else "、不是殘血"),
          r["at_least"] and r["ratio"] > 0.5 and r["low"] is (None if d == "ipad" else False), r)
for f in ("iphone8_dim_olive_full.jpg", "iphone8_dim_purple_full.jpg"):
    r = HP.read(V.load(os.path.join(FX, "hp", f), FULL))
    check(f"滿血但整條變暗（{f}）：未知，不能當成殘血", r["ratio"] is None and r["low"] is None, r)
r = HP.read(V.load(os.path.join(FX, "hp", "iphone8_dim_olive_full.jpg"), FULL)[:1000])
check("認不得的圖高：未知", r["ratio"] is None and r["low"] is None, r)
check("hp.VERIFIED 不含 iPad（硬碟上沒有 iPad 半血以下的截圖可驗）", "ipad" not in HP.VERIFIED and {"iphone8", "main16pm"} <= set(HP.VERIFIED))

print("全部通過" if not bad else f"{bad} 項失敗")
sys.exit(1 if bad else 0)
