"""ONNX消除法（ms/battle/eyes.py 的 elim_candidates／Eyes._eliminate，2026-12-10）與 detector 的 v3 選模型／類別可用判斷。
離線、不碰手機、不執行任何 farm_*.py。board_v3（有 ally 類別）還沒訓練好，所以偵測結果一律是**合成的**（換掉 eyes.ally_boxes／
eyes.ally_usable）；真圖只用來跑 Eyes.see 的其他部分（輪到誰、球號），框的位置是 tools/fixtures/top_ball_1210/index.json 的
人工球心（manual）——不是模型的輸出，不能拿來說模型準不準（那是 tools/eval_ally_elim.py 的事）。

1. detector：v3 兩個檔都在才優先；MS_BOARD_MODEL=v1／v2／v3；v3 不在時和以前一樣（v2 → v1）；usable_in／class_usable（iPhone 7 當 8）。
2. elim_candidates：已知三顆一對一認領 50u 內最近的框（都要認領到；兩顆不能搶同一個，疊著 <60u 可共用）、剩的框離已知球 <55u
   （疊球／重複框）整張不用、場外扣掉、信心 <0.30 不看、0.30～ALLY_MIN（0.70）算競爭者（2026-12-10 晚以前是「80u 內全扣」）。
3. Eyes._eliminate（照 see() 的順序合成每一張）：剛好一個＋連續兩張同一處才用；0 個、2 個、已知 2 顆、只有一張、移動、換回合、
   這一回合拉過、模型沒有 ally、這台不可靠、MS_USE_ONNX=0 都不用；既有方法（同一張呼叫端補的 1P～4P、放大文字）蓋過它；
   still()／重拉不用它；n_labels／「這張已經看到」不算它；不餵給 ball_tracker（同一串畫面開／關消除法，tracker 狀態逐項相同）。
4. 真圖重播（Eyes.see＋合成框）：12/10 fixture 可救的那幾張第二張採用、位置＝框；疊在一起的不用；已知 <3 不跑 ONNX。
6. 12/10 晚最上排擠球（tools/fixtures/top_ball_crowd_1210，框是 v3 在 fixture JPG 上的真輸出）：貼著的第 4 顆救回（Eyes.see 重播）、
   有競爭框／事件 B 照舊不用；有 v3 時另外真跑模型核對。
"""
import json
import os
import pickle
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tools")]
os.environ.setdefault("MS_SHOTS_DIR", tempfile.mkdtemp(prefix="ms_shots_"))       # 不寫進真正的 shots.jsonl／runs.jsonl
os.environ["MS_USE_ONNX"] = "1"
os.environ.pop("MS_BOARD_MODEL", None)

import numpy as np  # noqa: E402
from ms.battle import detector as DT  # noqa: E402
from ms.battle import eyes as BE  # noqa: E402
from ms.battle.loop import deck_slot  # noqa: E402
from ms.core.devices import PROFILES  # noqa: E402

FX = os.path.join(ROOT, "tools", "fixtures", "top_ball_1210")
FAILS = []


def check(name, ok, info=""):
    print(("✅ " if ok else "❌ ") + name + ("" if ok else f"：{info}"))
    if not ok:
        FAILS.append(name)


# ================= 1. detector：選模型、類別可用 =================
print("— detector —")
HAS_V2 = os.path.exists(DT.MODEL_V2) and os.path.exists(DT.INFO_V2)
HAS_V3 = os.path.exists(DT.MODEL_V3) and os.path.exists(DT.INFO_V3)
if not HAS_V3:
    check("v3 不在：預設和以前一樣（v2 在就 v2）", DT.pick_model() == ((DT.MODEL_V2, DT.INFO_V2) if HAS_V2 else (DT.MODEL_V1, DT.INFO_V1)),
          DT.pick_model())
tmp = tempfile.mkdtemp(prefix="ms_v3_")
saved = (DT.MODEL_V3, DT.INFO_V3, DT.MODEL_V2)
try:
    DT.MODEL_V3, DT.INFO_V3 = os.path.join(tmp, "board_v3.onnx"), os.path.join(tmp, "board_v3.json")
    check("v3 只有 onnx 沒有 json：不選 v3", (open(DT.MODEL_V3, "w").close() or DT.pick_model())[0] != DT.MODEL_V3)
    open(DT.INFO_V3, "w").close()
    check("v3 兩個檔都在：預設選 v3（最高版）", DT.pick_model() == (DT.MODEL_V3, DT.INFO_V3), DT.pick_model())
    for want, exp in (("v2", (DT.MODEL_V2, DT.INFO_V2)), ("v1", (DT.MODEL_V1, DT.INFO_V1)), ("v3", (DT.MODEL_V3, DT.INFO_V3)),
                      (" V2 ", (DT.MODEL_V2, DT.INFO_V2)), ("v9", (DT.MODEL_V3, DT.INFO_V3))):
        os.environ["MS_BOARD_MODEL"] = want
        check(f"MS_BOARD_MODEL={want!r} → {os.path.basename(exp[0])}", DT.pick_model() == exp, DT.pick_model())
    os.environ.pop("MS_BOARD_MODEL")
    DT.MODEL_V2 = os.path.join(tmp, "沒有_v2.onnx")
    os.environ["MS_BOARD_MODEL"] = "v2"
    check("強制 v2 但 v2 不在：照預設順序退回 v3", DT.pick_model() == (DT.MODEL_V3, DT.INFO_V3), DT.pick_model())
    os.environ.pop("MS_BOARD_MODEL")
    os.remove(DT.MODEL_V3)
    os.environ["MS_BOARD_MODEL"] = "v3"
    check("強制 v3 但 v3 不在、v2 也不在：退回 v1", DT.pick_model() == (DT.MODEL_V1, DT.INFO_V1), DT.pick_model())
finally:
    os.environ.pop("MS_BOARD_MODEL", None)
    DT.MODEL_V3, DT.INFO_V3, DT.MODEL_V2 = saved

V3_INFO = {"classes": ["boss", "enemy", "weakpoint", "move_panel", "warp", "block", "mine", "gravity", "shield", "damage_wall",
                       "heart", "ally"], "unreliable_classes": {"mine": "x"}, "unreliable_on_device": {"ipad": {"warp": "x"}}}
check("usable_in：v3 的 ally 在 iphone8／ipad／main16pm 都可用",
      all(DT.usable_in(V3_INFO, "ally", d) for d in ("iphone8", "iphone7", "ipad", "main16pm", "")))
check("usable_in：沒有 ally 類別（v2）→ 不可用", not DT.usable_in(json.load(open(DT.INFO_V2, encoding="utf-8")), "ally", "iphone8")
      if HAS_V2 else True)
check("usable_in：全域不可靠（unreliable_classes）→ 不可用", not DT.usable_in({**V3_INFO, "unreliable_classes": {"ally": "x"}}, "ally", "iphone8"))
check("usable_in：這台不可靠（unreliable_on_device）→ 只有那台不可用",
      not DT.usable_in({**V3_INFO, "unreliable_on_device": {"ipad": ["ally"]}}, "ally", "ipad")
      and DT.usable_in({**V3_INFO, "unreliable_on_device": {"ipad": ["ally"]}}, "ally", "iphone8"))
check("usable_in：寫 iphone8 不可靠時 iPhone 7 也不可用（device_of 把 7 認成 8）",
      not DT.usable_in({**V3_INFO, "unreliable_on_device": {"iphone8": {"ally": "x"}}}, "ally", "iphone7"))
check("usable_in：說明檔讀不到（{}）→ 不可用", not DT.usable_in({}, "ally", "iphone8"))
if HAS_V2:
    d2 = DT.BoardDetector(DT.MODEL_V2, DT.INFO_V2)
    check("BoardDetector(v2).usable：ally 否、warp 在 iPad 否、在 iPhone 8 可（只讀說明檔、沒載入模型）",
          not d2.usable("ally", "iphone8") and not d2.usable("warp", "ipad") and d2.usable("warp", "iphone8") and d2._sess is None)
# 預設模型是 v3（2026-12-10 起）：ally 在 iPhone 8／iPad 可用；釘成 v2（同 test_battle_rules.pin_v2）就不可用
if os.path.basename(DT.default().model_path) == "board_v3.onnx":
    check("預設 v3：class_usable('ally') 在 iphone8／ipad 都 True",
          DT.class_usable("ally", "iphone8") and DT.class_usable("ally", "ipad"),
          (DT.class_usable("ally", "iphone8"), DT.class_usable("ally", "ipad")))
else:
    check("預設模型不是 v3（v3 不在或 MS_BOARD_MODEL 指定別版）：ally 不可用", not HAS_V3 and not DT.class_usable("ally", "iphone8"),
          DT.default().model_path)
if HAS_V2:
    _saved_def = DT._default
    try:
        DT._default = DT.BoardDetector(DT.MODEL_V2, DT.INFO_V2)
        check("釘成 v2：class_usable('ally') 在 iphone8／ipad 都 False、ally_usable 全部 False",
              not DT.class_usable("ally", "iphone8") and not DT.class_usable("ally", "ipad")
              and not any(BE.ally_usable(d) for d in PROFILES))
    finally:
        DT._default = _saved_def
os.environ["MS_USE_ONNX"] = "0"
check("MS_USE_ONNX=0：ally_usable False", not any(BE.ally_usable(d) for d in PROFILES))
os.environ["MS_USE_ONNX"] = "1"

# ================= 2. elim_candidates =================
print("— elim_candidates —")
H8 = 1334
KNOWN = {2: (0.40, 0.50), 3: (0.60, 0.55), 4: (0.20, 0.60)}       # iPhone 8，三顆在中間
FAR = (0.70, 0.14)                                                 # 最上排、離三顆都很遠（187u 以上）


def box(x, y, conf=0.9):
    return {"x": x, "y": y, "conf": conf}


KB = [box(x, y, 0.9) for x, y in KNOWN.values()]                # 已知三顆自己的框（一對一認領：已知球都要對到框才用）


def kb(*extra):
    return KB + list(extra)


c, note = BE.elim_candidates(kb(box(*FAR)), KNOWN, "iphone8", H8)
check("已知三顆各有自己的框＋一個遠的框 → 剩 1（說明寫對到幾個框）", len(c) == 1 and "對到 3 個框" in note and "剩 1" in note, note)
c, note = BE.elim_candidates([box(*FAR)], KNOWN, "iphone8", H8)
check("已知球沒有自己的框（模型和球號對不起來）→ 不用", c == [] and "沒有框" in note and "剩 0" in note, note)
c, note = BE.elim_candidates([box(*FAR)] + KB[:2], KNOWN, "iphone8", H8)
check("只有一顆已知球（第 4 顆）沒框 → 不用，說明寫第 4 顆", c == [] and "第 4 顆" in note, note)
c, note = BE.elim_candidates(kb(box(0.40 + 70 / 750, 0.50)), KNOWN, "iphone8", H8)
check("離已知球 70u 的框（第 2 顆已經認領自己的框）→ 不扣，留下（最上排貼著的球不會被當成鄰球扣掉）", len(c) == 1, note)
c, _ = BE.elim_candidates(kb(box(0.40 + 85 / 750, 0.50)), KNOWN, "iphone8", H8)
check("離已知球 85u 的框留下", len(c) == 1)
c, note = BE.elim_candidates(kb(box(0.40 + 30 / 750, 0.50)), KNOWN, "iphone8", H8)
check("離已知球 30u 的多餘框（疊球或同一顆的重複框）→ 整張不用", c == [] and "疊球" in note, note)
c, note = BE.elim_candidates(kb(box(0.40, 0.50 + 40 / H8)), KNOWN, "iphone8", H8)
check("y 方向用 u 比（多餘框 y 差 40u < ELIM_SEP_U → 不用）", c == [] and "疊球" in note, note)
c, note = BE.elim_candidates(kb(box(0.40 + 20 / 750, 0.50 + 5 / H8)), KNOWN, "iphone8", H8)
check("同一顆的重複框（20u）→ 不會被當成 k，整張不用", c == [] and "疊球" in note, note)
# 兩顆已知球最近的都是同一個框：一對一只給一顆，另一顆拿 50u 內次近的（自己的）
K2 = {2: (0.40, 0.50), 3: (0.40 + 70 / 750, 0.50), 4: KNOWN[4]}
mid, own3 = box(0.40 + 35 / 750, 0.50), box(0.40 + 70 / 750, 0.50 + 45 / H8)
c, note = BE.elim_candidates([mid, own3, box(*KNOWN[4]), box(*FAR)], K2, "iphone8", H8)
check("兩顆已知球最近的是同一個框 → 只給一顆，另一顆認 50u 內次近的 → 剩遠的那個", len(c) == 1 and (c[0]["x"], c[0]["y"]) == FAR, note)
c, note = BE.elim_candidates([mid, box(*KNOWN[4]), box(*FAR)], K2, "iphone8", H8)
check("兩顆已知球（相距 70u ≥ ELIM_TWIN_U）只有同一個框可認 → 分不開 → 不用", c == [] and "分不到" in note, note)
KT = {2: (0.40, 0.50), 3: (0.40 + 30 / 750, 0.50), 4: KNOWN[4]}
c, note = BE.elim_candidates([box(0.40 + 15 / 750, 0.50), box(*KNOWN[4]), box(*FAR)], KT, "iphone8", H8)
check("兩顆已知球疊著（相距 30u < ELIM_TWIN_U）只有一個框 → 共用，剩遠的那個（03:43 iPad 第 2、3 顆）", len(c) == 1 and (c[0]["x"], c[0]["y"]) == FAR, note)
c, note = BE.elim_candidates([box(0.40 + 15 / 750, 0.50), box(*KNOWN[4])], KT, "iphone8", H8)
check("共用之後沒有別的框 → 剩 0", c == [] and "剩 0" in note, note)
# 最上排貼著（12/10 20:57:50 iPhone 7 的幾何）：k 的框離第 3 顆 72.6u → 一對一認領後剩它
KA = {3: (147.5 / 750, 202.0 / H8), 1: (543.8 / 750, 537.0 / H8), 2: (659.3 / 750, 672.1 / H8)}
BA = [box(155.2 / 750, 201.4 / H8, 0.881), box(545.2 / 750, 536.8 / H8, 0.867), box(662.0 / 750, 669.4 / H8, 0.885),
      box(75.4 / 750, 193.4 / H8, 0.853)]
c, note = BE.elim_candidates(BA, KA, "iphone7", H8)
check("最上排兩顆貼著（k 離第 3 顆 72.6u）→ 第 3 顆只認領自己的框 → 剩 k 的框", len(c) == 1 and abs(c[0]["x"] * 750 - 75.4) < 1e-6, note)
check("ELIM_MATCH_U < ELIM_SEP_U < 72u（貼著的球要救、疊著的要停）", BE.ELIM_MATCH_U < BE.ELIM_SEP_U < 72.0,
      (BE.ELIM_MATCH_U, BE.ELIM_SEP_U))
c, _ = BE.elim_candidates(kb(box(0.70, 100 / H8)), KNOWN, "iphone8", H8)
check("框中心在 field 上面（y 100u < 170−10）→ 場外扣掉", c == [])
c, _ = BE.elim_candidates(kb(box(0.70, 165 / H8)), KNOWN, "iphone8", H8)
check("框中心比 field 上緣高 5u（放寬 ELIM_FIELD_PAD_U 以內）→ 留下", len(c) == 1)
c, _ = BE.elim_candidates(kb(box(0.99, 0.3)), KNOWN, "iphone8", H8)
check("框中心在右牆外 → 扣掉", c == [])
c, _ = BE.elim_candidates(kb(box(*FAR, conf=0.2)), KNOWN, "iphone8", H8)
check("信心 0.2（<ALLY_FLOOR）不看", c == [])
c, _ = BE.elim_candidates(kb(box(*FAR, conf=0.45)), KNOWN, "iphone8", H8)
check("信心 0.45 的框算候選（競爭者），採不採用由呼叫端看 ALLY_MIN", len(c) == 1 and c[0]["conf"] == 0.45)
# 主手機：同一個 u 距離在不同圖高
H16 = 1630
k16 = {2: (0.40, 0.50)}
c, note = BE.elim_candidates([box(0.40, 0.50), box(0.40, 0.50 + 40 / H16)], k16, "main16pm", H16)
check("main16pm：多餘框 y 差 40u（用 1630 高換算）→ 疊球 → 不用", c == [] and "疊球" in note, note)
c, note = BE.elim_candidates([box(0.40, 0.50), box(0.40, 0.50 + 70 / H16)], k16, "main16pm", H16)
check("main16pm：多餘框 y 差 70u → 留下", len(c) == 1, note)
c, _ = BE.elim_candidates([box(0.40, 0.50), box(0.70, 0.12)], k16, "main16pm", H16)
check("main16pm：y 0.12（196u，field 上緣 317u）→ 場外", c == [])
c, why = BE.elim_candidates(kb(box(*FAR)), KNOWN, "iphone8", 1000)
check("圖高認不得 → 不用", c == [] and "認不出" in why, why)
# m2：圖高要是「這台」的（認得出是別台也不行：field 和 u 換算都會錯）
c, why = BE.elim_candidates(kb(box(*FAR)), KNOWN, "iphone8", H16)
check("iphone8 但圖高 1630（主手機的）→ 不用", c == [] and "不是 iphone8" in why, why)
c, why = BE.elim_candidates([box(0.70, 0.40)], {}, "main16pm", H8)
check("main16pm 但圖高 1334（iPhone 8 的）→ 不用", c == [] and "不是 main16pm" in why, why)
c, why = BE.elim_candidates([box(0.70, 0.40)], {}, "ipad", 1282)
check("ipad、圖高 1282（iPad 自己的）→ 照常", len(c) == 1, why)
c, why = BE.elim_candidates(kb(box(*FAR)), KNOWN, "iphone7", H8)
check("iphone7、圖高 1334（和 8 同高）→ 照常", len(c) == 1, why)
c, why = BE.elim_candidates(kb(box(*FAR)), KNOWN, "iphone8", H8 + 5)
check("iphone8、圖高差 5（<= SHIFT_TOL）→ 照常", len(c) == 1, why)

# ================= 3. Eyes._eliminate（照 see() 的順序合成） =================
print("— Eyes._eliminate —")
A8 = np.zeros((H8, 750, 3), np.int16)
CALLS = []
LOGS = []
_orig = (BE.ally_boxes, BE.ally_usable)


def mock(boxes, usable=True):
    """換掉偵測：boxes＝這張的 ally 框（list，或每次呼叫依序取的 list of list）。"""
    seq = list(boxes) if boxes and isinstance(boxes[0], list) else None

    def fake(a):
        CALLS.append(a.shape)
        return seq.pop(0) if seq is not None else list(boxes)
    BE.ally_boxes = fake
    BE.ally_usable = lambda dev: usable


def new_eyes():
    e = BE.Eyes("iphone8", PROFILES["iphone8"]["rect"])
    e.log = LOGS.append
    return e


def frame(e, t, slot, known, src="球號", a=A8, extra=()):
    """和 see() 一樣的順序：時間 → 輪到誰（換人就新回合）→ 這張看到的球 add → _eliminate。
    extra：這張另外看到的 (第幾顆, x, y, 來源)，同一張、在 _eliminate 之前 add（混合來源用）。"""
    e.last_t, e.seen_t = e.seen_t, t
    if slot != e.slot:
        e.slot, e.n, e.turn_t = slot, 0, t
        e.turn_id += 1
    e.n += 1
    for n, (x, y) in known.items():
        e.add(n, x, y, t, src, 0.9)
    for n, x, y, s_ in extra:
        e.add(n, x, y, t, s_, 0.9)
    e._eliminate(a, t)


def run(frames_boxes, known=KNOWN, k=1, src="球號", usable=True):
    e = new_eyes()
    CALLS.clear()
    LOGS.clear()
    mock(frames_boxes, usable)
    for i in range(len(frames_boxes) if frames_boxes and isinstance(frames_boxes[0], list) else 2):
        frame(e, 100.0 + i, k, known, src)
    return e


try:
    B1 = kb(box(*FAR, 0.85))                                          # 已知三顆自己的框＋第 1 顆的框
    e = run([B1, B1])
    p = e.pos.get(1)
    check("剛好一個、連續兩張同一處 → 採用，來源 ONNX消除法、位置＝框中心（不補左右偏差）",
          p is not None and p[3] == BE.ELIM_SRC and (p[0], p[1]) == FAR and p[4] == 0.85, p)
    check("記在這張截圖時間 − 1 ms：balls()／ready() 第一次出手看得到", p and p[2] == 101.0 - BE.ELIM_T_EPS
          and 1 in e.balls() and 1 in e.ready(0.0, 0.0, False), (p, e.balls()))
    check("寫一行日誌（ONNX消除法、球心、框數、對到幾個框、剩幾個）", len(LOGS) == 1 and "ONNX消除法" in LOGS[0] and "(0.700, 0.140)" in LOGS[0]
          and "ally 框 4 個" in LOGS[0] and "對到 3 個框" in LOGS[0] and "剩 1" in LOGS[0], LOGS)
    check("「這張已經看到」（pos 時間 == 這張；loop 的 n_labels、刷羈絆 my_balls、連線 player_balls）不算消除法",
          sum(1 for q in e.pos.values() if q[2] == e.seen_t) == 3 and e.pos[1][2] != e.seen_t)
    check("still()／重拉（again）不用消除法的位置", 1 not in e.still(0.0) and 1 not in e.ready(0.0, 0.0, True),
          (e.still(0.0), e.ready(0.0, 0.0, True)))

    e = run([B1])
    check("只有一張（沒有連續兩張）→ 不用，要等下一張", 1 not in e.pos and "等下一張" in e.elim_why, e.elim_why)

    e = run([[], []])
    check("0 個框 → 不用（照舊找不到就不射）", 1 not in e.pos and len(LOGS) == 1 and "不用消除法" in LOGS[0], (e.pos.get(1), LOGS))
    B2 = kb(box(*FAR), box(0.30, 0.20))
    e = run([B2, B2])
    check("剩 2 個框 → 不用", 1 not in e.pos and "剩 2" in e.elim_why, e.elim_why)
    B2b = kb(box(*FAR, 0.9), box(0.30, 0.20, 0.45))
    e = run([B2b, B2b])
    check("一個 0.9＋另一個 0.45（ALLY_FLOOR～ALLY_MIN 的競爭者）→ 不用", 1 not in e.pos, e.elim_why)
    B2c = kb(box(*FAR, 0.9), box(0.30, 0.20, 0.65))
    e = run([B2c, B2c])
    check("一個 0.9＋另一個 0.65（舊門檻 0.60 以上、新門檻 0.70 以下：仍是競爭者）→ 不用", 1 not in e.pos and "剩 2" in e.elim_why, e.elim_why)
    Blow = kb(box(*FAR, 0.45))
    e = run([Blow, Blow])
    check("唯一的框信心 0.45（< ALLY_MIN 0.70）→ 不用", 1 not in e.pos and "0.45" in e.elim_why, e.elim_why)
    check("ALLY_MIN 是 0.70（2026-12-10 v3 eval：0.60 時有一次 69u 挑錯，信心 0.674）", BE.ALLY_MIN == 0.70, BE.ALLY_MIN)
    Bmid = kb(box(*FAR, 0.674))
    e = run([Bmid, Bmid])
    check("唯一的框信心 0.674（舊門檻 0.60 會用；main16pm 211142_001_after 挑錯的那個信心）→ 不用", 1 not in e.pos and "0.67" in e.elim_why, e.elim_why)
    Bedge = kb(box(*FAR, 0.70))
    e = run([Bedge, Bedge])
    check("唯一的框信心剛好 0.70（= ALLY_MIN）→ 採用", e.pos.get(1, (0, 0, 0, ""))[3] == BE.ELIM_SRC, e.elim_why)
    Bfloor = kb(box(*FAR, 0.9), box(0.30, 0.20, 0.2))
    e = run([Bfloor, Bfloor])
    check("另一個框信心 0.2（< ALLY_FLOOR）不算 → 採用", e.pos.get(1, (0, 0, 0, ""))[3] == BE.ELIM_SRC, e.elim_why)
    Bnear = kb(box(*FAR), box(0.40 + 60 / 750, 0.50))
    e = run([Bnear, Bnear])
    check("第 2 顆已經認領自己的框，離它 60u 的多餘框不再扣掉 → 算競爭者 → 剩 2 → 不用", 1 not in e.pos and "剩 2" in e.elim_why, e.elim_why)
    Bdup = kb(box(*FAR), box(0.40 + 25 / 750, 0.50))
    e = run([Bdup, Bdup])
    check("離已知球 25u 的多餘框（疊球／重複框）→ 整張不用", 1 not in e.pos and "疊球" in e.elim_why, e.elim_why)
    e = run([[box(0.40 + 60 / 750, 0.50)]] * 2)
    check("已知球沒有自己的框（只有離它 60u 的框）→ 不用", 1 not in e.pos and "沒有框" in e.elim_why, e.elim_why)
    Bout = kb(box(0.70, 80 / H8))
    e = run([Bout, Bout])
    check("場外的框不算 → 0 → 不用", 1 not in e.pos and "場外 1" in e.elim_why, e.elim_why)

    known2 = {2: KNOWN[2], 3: KNOWN[3]}
    e = run([B1, B1], known=known2)
    check("已知只有 2 顆 → 不用，而且不跑 ONNX", 1 not in e.pos and CALLS == [] and "只確認了 2 顆" in e.elim_why, (CALLS, e.elim_why))

    e = run([B1, kb(box(FAR[0] + 12 / 750, FAR[1]))])
    check("兩張的框差 12u（> ELIM_STILL_U 9u）→ 不用", 1 not in e.pos, e.elim_why)
    e = run([B1, kb(box(FAR[0] + 8 / 750, FAR[1] - 8 / H8))])
    check("兩張的框每軸差 8u（<= 9u）→ 採用", e.pos.get(1, (0, 0, 0, ""))[3] == BE.ELIM_SRC, e.elim_why)

    e = run([B1, B1], usable=False)
    check("模型沒有 ally／這台不可用（ally_usable False）→ 不用，而且不跑 ONNX", 1 not in e.pos and CALLS == [], CALLS)

    # 換回合：第一張輪到 1、中間一張認不出（None）、再輪到 1 → turn_id 不同，不能接成兩張
    e = new_eyes()
    mock(B1)
    frame(e, 100.0, 1, KNOWN)
    frame(e, 101.0, None, KNOWN)
    frame(e, 102.0, 1, KNOWN)
    check("中間換過回合（turn_id 變了）→ 第一張不算，不用", 1 not in e.pos, e.elim_why)
    frame(e, 103.0, 1, KNOWN)
    check("同一回合再連兩張 → 採用", e.pos.get(1, (0, 0, 0, ""))[3] == BE.ELIM_SRC)

    # 同一回合已經拉過這一顆：球可能在飛
    e = new_eyes()
    mock(B1)
    frame(e, 100.0, 1, KNOWN)
    e.fired(1, None)
    frame(e, 101.0, 1, KNOWN)
    frame(e, 102.0, 1, KNOWN)
    check("這一回合已經拉過這一顆 → 不用", 1 not in e.pos, e.elim_why)

    # 既有方法這一回合找到過 k（前一張呼叫端補的 1P～4P）→ 不用
    e = new_eyes()
    CALLS.clear()
    mock(B1)
    frame(e, 100.0, 1, KNOWN)
    e.add(1, 0.5, 0.3, 100.0, "玩家編號")
    frame(e, 101.0, 1, KNOWN)
    frame(e, 102.0, 1, KNOWN)
    check("前一張呼叫端用 1P～4P 找到過 k → 這一回合不再用消除法（也不再跑 ONNX）",
          e.pos[1][3] == "玩家編號" and len(CALLS) == 1, (e.pos[1], CALLS))

    # 採用之後，同一張呼叫端用 1P～4P 找到 → 蓋過消除法，之後也不再用
    e = run([B1, B1, B1])
    e2 = new_eyes()
    CALLS.clear()
    mock(B1)
    frame(e2, 100.0, 1, KNOWN)
    frame(e2, 101.0, 1, KNOWN)
    e2.add(1, 0.69, 0.135, 101.0, "玩家編號")
    frame(e2, 102.0, 1, KNOWN)
    check("採用後同一張呼叫端補到 1P～4P → 既有方法蓋過消除法（同一張截圖時間比較新）",
          e2.pos[1][3] == "玩家編號" and e2.pos[1][2] == 102.0 - 1.0 and len(CALLS) == 2, (e2.pos[1], CALLS))
    e3 = new_eyes()
    mock(B1)
    frame(e3, 100.0, 1, KNOWN)
    frame(e3, 101.0, 1, KNOWN)
    n_add = e3.add_text([{"text": "1st", "x": 0.70, "y": 0.30, "w": 0.03, "h": 0.02}], 101.0)
    check("採用後同一張的放大文字（add_text）照樣補得進來、蓋過消除法",
          n_add == 1 and e3.pos[1][3] == "放大文字", (n_add, e3.pos.get(1)))

    # 連線／刷羈絆：另外三顆是呼叫端用 1P～4P 補的（前一張補的也算這一回合）
    e = new_eyes()
    mock(B1)
    frame(e, 100.0, 1, {})
    for n, (x, y) in KNOWN.items():
        e.add(n, x, y, 100.0, "玩家編號")
    frame(e, 101.0, 1, {})
    for n, (x, y) in KNOWN.items():
        e.add(n, x, y, 101.0, "編號樣板")
    frame(e, 102.0, 1, {})
    check("另外三顆是 1P～4P（呼叫端 add）→ 算確認過，連續兩張剩一個 → 採用",
          e.pos.get(1, (0, 0, 0, ""))[3] == BE.ELIM_SRC, e.elim_why)
    e = new_eyes()
    mock(B1)
    frame(e, 100.0, 1, {2: KNOWN[2], 3: KNOWN[3]})
    frame(e, 101.0, 1, {2: KNOWN[2], 3: KNOWN[3]})
    check("共用編號分不出（呼叫端沒 add 第 4 顆）→ 只有 2 顆 → 不用", 1 not in e.pos)

    # M1：另外三顆的位置只收看得到編號的來源；球圖／部分球圖（ball_tracker 可能誤配）不算 → 消除法不跑、也不跑 ONNX
    for src_ in ("球圖", "部分球圖"):
        e = run([B1, B1], src=src_)
        check(f"另外三顆只有{src_} → 不用消除法，而且不跑 ONNX", 1 not in e.pos and CALLS == [] and "只確認了 0 顆" in e.elim_why,
              (CALLS, e.elim_why))
    e = new_eyes()
    CALLS.clear()
    mock(B1)
    for t_ in (100.0, 101.0):
        frame(e, t_, 1, {2: KNOWN[2], 3: KNOWN[3]}, extra=[(4, KNOWN[4][0], KNOWN[4][1], "球圖")])
    check("兩顆球號＋一顆球圖 → 只算 2 顆 → 不用、不跑 ONNX", 1 not in e.pos and CALLS == [] and "只確認了 2 顆" in e.elim_why,
          (CALLS, e.elim_why))
    # 同一回合前一張是球號、這一張最新的是球圖（tracker 可能把它配到別處）：退回前一張的球號位置（k 還沒拉，三顆不會動）
    e = new_eyes()
    mock(B1)
    frame(e, 100.0, 1, KNOWN)
    frame(e, 101.0, 1, {2: KNOWN[2], 3: KNOWN[3]}, extra=[(4, FAR[0], FAR[1], "球圖")])   # 球圖把第 4 顆誤配到 FAR（其實是第 1 顆的球身）
    check("最新是誤配的球圖、前一張是球號 → 用球號位置扣，FAR 的框留給第 1 顆", e._real(4)[3] == "球號"
          and e.pos.get(1, (0, 0, 0, ""))[3] == BE.ELIM_SRC and (e.pos[1][0], e.pos[1][1]) == FAR, (e._real(4), e.pos.get(1), e.elim_why))
    for src_ in sorted(BE.ELIM_KNOWN_SRC):
        e = run([B1, B1], src=src_)
        check(f"另外三顆是{src_} → 算確認過 → 採用", e.pos.get(1, (0, 0, 0, ""))[3] == BE.ELIM_SRC, e.elim_why)
    check("ELIM_KNOWN_SRC 沒有球圖、部分球圖、消除法", not ({"球圖", "部分球圖", BE.ELIM_SRC} & BE.ELIM_KNOWN_SRC))

    # 上一回合看到的另外三顆不算這一回合
    e = new_eyes()
    mock(B1)
    frame(e, 100.0, 2, KNOWN)
    frame(e, 101.0, 1, {})
    frame(e, 102.0, 1, {})
    check("另外三顆只在上一回合看過 → 這一回合已知 0 顆 → 不用", 1 not in e.pos and "只確認了 0 顆" in e.elim_why, e.elim_why)

    # 採用之後，下一張沒有再確認 → 收回（出手延後時不能用被推翻的位置）
    B2far = kb(box(*FAR), box(0.30, 0.20))
    e = run([B1, B1, B2far])
    check("第 1、2 張採用、第 3 張出現第二個框 → 收回，balls() 沒有第 1 顆", 1 not in e.balls() and 1 not in e.pos and 1 not in e.prev,
          (e.pos.get(1), e.prev.get(1)))
    e = run([B1, B1, kb(box(FAR[0] + 12 / 750, FAR[1]))])
    check("第 1、2 張採用、第 3 張框動了 12u → 收回", 1 not in e.balls(), e.pos.get(1))
    e = run([B1, B1, []])
    check("第 1、2 張採用、第 3 張 0 個框 → 收回", 1 not in e.balls(), e.pos.get(1))
    e = run([B1, B1, B1])
    check("第 1、2 張採用、第 3 張再確認 → 還在（時間是第 3 張 − 1 ms）",
          1 in e.balls() and e.pos[1][3] == BE.ELIM_SRC and e.pos[1][2] == 102.0 - BE.ELIM_T_EPS, e.pos.get(1))
    e = run([B1, B1, B2far, B1])
    check("收回後下一張又剩一個、但上一張不是 → 先不用（要重新連兩張）", 1 not in e.balls(), e.pos.get(1))
    e = new_eyes()
    mock(B1)
    frame(e, 100.0, 1, KNOWN)
    frame(e, 101.0, 1, KNOWN)
    frame(e, 102.0, 1, {2: KNOWN[2], 3: KNOWN[3]})
    check("第 3 張另外三顆只有前面看過（這一回合仍算確認過）→ 照樣再確認、還在", 1 in e.balls(), e.elim_why)

    # 模型說明檔沒有 ally／iPad 不可靠：走真的 ally_usable → detector.class_usable → default().usable
    BE.ally_boxes, BE.ally_usable = _orig
    _d = DT._default
    try:
        fake = DT.BoardDetector(DT.MODEL_V2, DT.INFO_V2)
        fake._info = {**V3_INFO, "unreliable_on_device": {"ipad": {"ally": "x"}}}
        DT._default = fake
        check("真 ally_usable（假 v3 說明檔）：iphone8 可用、ipad 不可用（unreliable_on_device）",
              BE.ally_usable("iphone8") and not BE.ally_usable("ipad"))
        fake._info = json.load(open(DT.INFO_V2, encoding="utf-8")) if HAS_V2 else {}
        check("真 ally_usable（v2 說明檔）：全部不可用", not any(BE.ally_usable(d) for d in PROFILES))
        CALLS.clear()
        BE.ally_boxes = lambda a: CALLS.append(1) or [box(*FAR)]
        e = new_eyes()
        frame(e, 100.0, 1, KNOWN)
        frame(e, 101.0, 1, KNOWN)
        check("v2（沒有 ally）→ Eyes 完全不做（不跑 ONNX、不加位置）", 1 not in e.pos and CALLS == [], CALLS)
    finally:
        DT._default = _d
        BE.ally_boxes, BE.ally_usable = _orig
finally:
    BE.ally_boxes, BE.ally_usable = _orig

# ================= 4. 真圖重播（Eyes.see＋合成框） =================
print("— 真圖重播（框是合成的：已知球＋人工球心） —")
IDX = json.load(open(os.path.join(FX, "index.json"), encoding="utf-8"))["events"]


def items_of(name, dev):
    x0, y0, x1, y1 = PROFILES[dev]["rect"]
    raw = json.load(open(os.path.join(FX, name), encoding="utf-8"))
    return [dict(i, x=(i["x"] - x0) / (x1 - x0), y=(i["y"] - y0) / (y1 - y0)) for i in raw if x0 <= i["x"] <= x1]


def tracker_state(e):
    tr = e.tracker
    return pickle.dumps((tr.tpl, tr.area, tr.twins, tr.looks, tr.labelled, getattr(tr, "miss", None), tr._open), protocol=4)


def replay(r, boxes_fn, usable=True, frames=None):
    """同一張（或 frames 給的幾張）連看兩次（t、t+2）：連線／刷羈絆的 Eyes（不是單人）。
    和 farm_coop／farm_bond 一樣先用橘色條（loop.deck_slot）給 strip_slot：iPad 三張的卡上有 SS「OK」，只看圓牌讀不到輪到誰。"""
    dev = r["dev"]
    e = BE.Eyes(dev, PROFILES[dev]["rect"])
    e.log = LOGS.append
    CALLS.clear()
    LOGS.clear()

    def fake(a):
        CALLS.append(a.shape)
        return boxes_fn(e, a)
    BE.ally_boxes, BE.ally_usable = fake, (lambda d: usable)
    names = frames or [r["file"], r["file"]]
    try:
        for i, f in enumerate(names):
            png = os.path.join(FX, f)
            e.see(png, items_of(f.replace(".jpg", ".vision.json"), dev), 5000.0 + 2 * i, deck_slot(png, dev))
    finally:
        BE.ally_boxes, BE.ally_usable = _orig
    return e


def synth(r):
    """合成 ally 框：這一張已知的球（Eyes 看到的）各一個框＋人工球心一個框（main16pm／iPad 用各自的圖高）。"""
    m = r["manual"]

    def f(e, a):
        bx = [box(p[0], p[1], 0.9) for n, p in e.balls().items() if p[3] != BE.ELIM_SRC]
        return bx + [box(m["x"], m["y"], 0.8)]
    return f


for r in IDX:
    if not r.get("file"):
        check(f"{r['event']} {r['dev']}：沒有截圖（不補做）", r["expected"] == "no_frame")
        continue
    k = r["k"]
    e = replay(r, synth(r))
    tag = f"{r['file']}（k={k}，{r['expected']}）"
    if e.slot != k:
        # iPad 三張（卡上有 SS「OK」）：新的 Eyes 只看一張讀不到輪到誰（現場是靠前幾張記住的卡面原位＋橘色條）。
        # 這幾張改用合成的 frame()：輪到 k、已知球＝index.json 的 finder_on_jpg（既有方法在這張 JPG 上找到的），圖高照這台
        check(f"{tag}：單張讀不到輪到誰的只有 iPad 卡上有 OK 的那三張", r["dev"] == "ipad", (e.slot, e.how, e.err))
        fj = r["finder_on_jpg"]
        known = {int(n): (v[0], v[1]) for src in ("文字", "玩家編號樣板", "球號") for n, v in fj[src].items() if int(n) != k}
        e = BE.Eyes(r["dev"], PROFILES[r["dev"]]["rect"])
        e.log = LOGS.append
        CALLS.clear()
        m = r["manual"]
        BE.ally_usable = lambda d: True
        BE.ally_boxes = lambda a: CALLS.append(a.shape) or [box(x, y, 0.9) for x, y in known.values()] + [box(m["x"], m["y"], 0.8)]
        try:
            za = np.zeros((r["game_h"], 750, 3), np.int16)
            frame(e, 5000.0, k, known, a=za)
            frame(e, 5002.0, k, known, a=za)
        finally:
            BE.ally_boxes, BE.ally_usable = _orig
        tag += "（輪到誰、已知球用合成）"
    got = e.pos.get(k)
    if r["expected"] == "rescue_candidate":
        check(f"{tag}：第二張採用，位置＝人工球心的框", got is not None and got[3] == BE.ELIM_SRC
              and abs(got[0] - r["manual"]["x"]) < 1e-9 and abs(got[1] - r["manual"]["y"]) < 1e-9, (got, e.elim_why))
    elif r["expected"] == "rescue_candidate_borderline":
        # 2026-12-10 晚改成一對一認領：離第 4 顆 77u 的框不再被當成第 4 顆扣掉（第 4 顆只認領自己的框）→ 救回（舊規則是剩 0）
        check(f"{tag}：人工球心離第 4 顆 77u（貼著、沒疊）→ 一對一認領後採用，位置＝人工球心的框", got is not None and got[3] == BE.ELIM_SRC
              and abs(got[0] - r["manual"]["x"]) < 1e-9 and abs(got[1] - r["manual"]["y"]) < 1e-9, (got, e.elim_why))
    elif r["expected"] == "abstain_stacked":
        check(f"{tag}：和另一顆疊著 → 多餘框離已知球 < ELIM_SEP_U → 不用", got is None and "疊球" in e.elim_why, (got, e.elim_why))
    elif r["expected"] == "abstain_known_lt3":
        check(f"{tag}：已知 <3 → 不用、不跑 ONNX", got is None and CALLS == [], (got, CALLS, e.elim_why))

# 刷羈絆 03:43 iPad：同一回合的兩張真圖（034322 → 034333）
r = next(x for x in IDX if x.get("file") == "034322_ipad_k1.jpg")
e = replay(r, synth(r), frames=["034322_ipad_k1.jpg", "034333_ipad_k1.jpg"])
check("刷羈絆 03:43 iPad 兩張不同的真圖（同一回合）→ 第二張採用第 1 顆", e.pos.get(1, (0, 0, 0, ""))[3] == BE.ELIM_SRC, e.elim_why)
check("刷羈絆 03:43 iPad：沒有 ally 模型（ally_usable False）→ 照舊找不到", 1 not in
      replay(r, synth(r), usable=False, frames=["034322_ipad_k1.jpg", "034333_ipad_k1.jpg"]).pos)

# 偵測丟例外：see() 接住，照舊回輪到誰、不加位置、elim_why 寫出錯
r = next(x for x in IDX if x.get("file") == "015709_iphone8_k1.jpg")
e = BE.Eyes("iphone8", PROFILES["iphone8"]["rect"])


def _boom(a):
    raise RuntimeError("壞掉")


BE.ally_boxes, BE.ally_usable = _boom, (lambda d: True)
try:
    got = [e.see(os.path.join(FX, r["file"]), items_of(r["ocr"], "iphone8"), 6000.0 + 2 * i) for i in range(2)]
    check("偵測丟例外：see() 不丟出、照舊回輪到第 1 顆、不加位置、elim_why 寫「出錯」",
          got == [1, 1] and 1 not in e.pos and "出錯" in e.elim_why and e.err == "", (got, e.pos.get(1), e.elim_why, e.err))
except Exception as ex:
    check("偵測丟例外：see() 不丟出", False, repr(ex))
finally:
    BE.ally_boxes, BE.ally_usable = _orig

# 採用之後偵測丟例外 → 也收回
e = BE.Eyes("iphone8", PROFILES["iphone8"]["rect"])
e.log = LOGS.append
_m = r["manual"]
_seq = [None, None, "boom"]


def _seq_boxes(a):
    if _seq.pop(0) == "boom":
        raise RuntimeError("壞掉")
    return [box(p[0], p[1], 0.9) for n, p in e.balls().items() if p[3] != BE.ELIM_SRC] + [box(_m["x"], _m["y"], 0.8)]


BE.ally_boxes, BE.ally_usable = _seq_boxes, (lambda d: True)
try:
    for i in range(2):
        e.see(os.path.join(FX, r["file"]), items_of(r["ocr"], "iphone8"), 6100.0 + 2 * i)
    ok2 = 1 in e.balls()
    e.see(os.path.join(FX, r["file"]), items_of(r["ocr"], "iphone8"), 6104.0)
    check("採用後下一張偵測丟例外 → 收回", ok2 and 1 not in e.balls() and "出錯" in e.elim_why, (ok2, e.pos.get(1), e.elim_why))
finally:
    BE.ally_boxes, BE.ally_usable = _orig

# 不餵給 ball_tracker：同一串真圖，消除法開／關，tracker 狀態逐項相同（單人 Eyes：會跑 learn_labels／see／faint）
r = next(x for x in IDX if x.get("file") == "015709_iphone8_k1.jpg")
states = []
for usable in (True, False):
    e = BE.Eyes("iphone8", PROFILES["iphone8"]["rect"])
    e.solo = True
    e.log = LOGS.append
    BE.ally_usable = (lambda d, u=usable: u)
    BE.ally_boxes = (lambda f, ee: (lambda a: f(ee, a)))(synth(r), e)
    try:
        for i in range(4):
            e.see(os.path.join(FX, r["file"]), items_of(r["ocr"], "iphone8"), 7000.0 + 2 * i)
    finally:
        BE.ally_boxes, BE.ally_usable = _orig
    states.append((tracker_state(e), e.pos.get(1)))
check("單人 Eyes 連看 4 張：開消除法有採用第 1 顆", states[0][1] is not None and states[0][1][3] == BE.ELIM_SRC, states[0][1])
check("tracker 狀態（tpl、area、twins、looks、labelled、miss、_open）開／關消除法完全一樣（不餵給 ball_tracker）",
      states[0][0] == states[1][0])

# ================= 5. 接線：eyes.log 寫進各流程的日誌、連線合併時看到的蓋過消除法、why／src 註明（2026-12-10） =================
print("— 接線（loop／farm_coop／farm_bond） —")
import types  # noqa: E402
_tmp5 = tempfile.mkdtemp(prefix="ms_elim_wire_")
os.environ.setdefault("MS_CONSOLE_DATA", _tmp5)            # farm_bond 的 bond.log／設定檔不碰正式的
import farm_event as FE  # noqa: E402
for _k, _n in (("LEDGER", "ledger.json"), ("STATUS", "status.json"), ("STOPFILE", "x.stop"), ("PAUSEFILE", "x.pause"), ("BOARD_DIR", "boards")):
    setattr(FE, _k, os.path.join(_tmp5, _n))               # 同 test_coop_nav：不碰正式的帳本、狀態檔、停止檔
FE.log = (lambda m: None)
import farm_coop as P  # noqa: E402
import farm_bond as FB  # noqa: E402
from ms.battle import loop as LP  # noqa: E402

COOP_LOG, BOND_LOG, SOLO_LOG = [], [], []
_p_log, _fb_log = P.log, FB.log


def elim_twice(e):
    """同一回合連兩張、剛好一個框：第 1 顆用消除法（日誌走 e.log）。"""
    mock(kb(box(*FAR, 0.85)))
    frame(e, 100.0, 1, KNOWN)
    frame(e, 101.0, 1, KNOWN)
    return e.pos.get(1)


try:
    dev8 = types.SimpleNamespace(name="iphone8", rect=PROFILES["iphone8"]["rect"])
    e = P.new_eyes(dev8)
    P.log = COOP_LOG.append                                   # 建好之後才換：晚綁定，換掉 log 也收得到
    p = elim_twice(e)
    check("連線 new_eyes：消除法那一行寫進 farm_coop.log（event.log），帶 [iphone8]",
          p is not None and p[3] == BE.ELIM_SRC and any("ONNX消除法" in m and m.startswith("[iphone8]") for m in COOP_LOG), COOP_LOG)

    FB.log = BOND_LOG.append
    e = FB.new_eyes("iphone8")
    p = elim_twice(e)
    check("刷羈絆 new_eyes：消除法那一行寫進 farm_bond.log（bond.log），帶 [iphone8]",
          p is not None and p[3] == BE.ELIM_SRC and any("ONNX消除法" in m and m.startswith("[iphone8]") for m in BOND_LOG), BOND_LOG)

    e = LP.solo_eyes("iphone8", SOLO_LOG.append)
    p = elim_twice(e)
    check("單人 solo_eyes：solo＝True、消除法那一行寫進傳進來的 log_fn",
          e.solo and p is not None and p[3] == BE.ELIM_SRC and any("ONNX消除法" in m for m in SOLO_LOG), SOLO_LOG)
    check("m8：消除法那一行說「暫用」、同一張之後找到會蓋過（連線／刷羈絆的 1P～4P 在 see() 之後才補）",
          all(any("暫用 ONNX消除法" in m and "會蓋過它" in m for m in L) for L in (COOP_LOG, BOND_LOG, SOLO_LOG)), (COOP_LOG, BOND_LOG))
    # m1：shots.jsonl 的 seen／after.balls 只放真的看到的球（消除法推的拿掉；balls、src 照樣有）
    _b = {1: (0.7, 0.14, 100.999, "iphone8"), 2: (0.4, 0.5, 101.0, "iphone8"), 3: (0.6, 0.55, 101.0, "iphone8")}
    _s = {"1": BE.ELIM_SRC, "2": "球號", "3": "玩家編號"}
    check("real_seen：拿掉消除法的那顆、其他照舊；沒寫來源的照舊（另一台看到的）",
          LP.real_seen(_b, _s) == {2: _b[2], 3: _b[3]} and LP.real_seen(_b, {"2": "球號"}) == _b
          and LP.real_seen(_b, {**_s, "1": "另一台（iphone7）"}) == _b, LP.real_seen(_b, _s))
    check("why 註明：ELIM_NOTE 有「ONNX消除法」；elim_used 只認消除法",
          "ONNX消除法" in LP.ELIM_NOTE and LP.elim_used(BE.ELIM_SRC) and not LP.elim_used("球號") and not LP.elim_used(None))

    # ---- 連線合併：兩人房另一台這一回合真的看到的，不能被自己的消除法蓋掉；消除法只補空位 ----
    _party, _smalls = list(P.PARTY), P.SMALLS
    try:
        # 2026-12-16 iPhone XS 取代 iPhone 7：現役小帳（iphone8＋iphonexs）畫面比例不同、產品刻意不共用球位置（farm_coop.board_balls）。
        # 這一段測的是「畫面比例相同的兩台小帳共用球位置、看到的優先於消除法」的合併邏輯（產品端還在）：用同比例的 iphone8＋iphone7 暫時當小帳測；XS 的不共用另外驗
        assert PROFILES["iphone7"]["aspect"] == PROFILES["iphone8"]["aspect"], (PROFILES["iphone7"]["aspect"], PROFILES["iphone8"]["aspect"])
        P.SMALLS = ("iphone8", "iphone7")
        P.PARTY[:] = ["iphone8", "iphone7"]
        P.new_room()
        e = P.new_eyes(dev8)
        elim_twice(e)                                         # 第 1 顆：消除法（101 − 1 ms）；2～4：球號（101）
        t_cap = 101.0
        seen_now = {n: (b[0], b[1]) for n, b in e.pos.items() if b[2] == t_cap}
        check("消除法不在「這張看到的」（seen_now）：不會寫進共用 BOARD", 1 not in seen_now and set(seen_now) == {2, 3, 4}, seen_now)
        gap = P.turn_balls("iphone8", e, seen_now, t_cap)
        check("另一台沒看到第 1 顆 → 消除法補空位", gap.get(1, ())[:2] == FAR and gap[1][3] == "iphone8"
              and P.ball_srcs("iphone8", e, gap).get("1") == BE.ELIM_SRC, (gap.get(1), P.ball_srcs("iphone8", e, gap)))
        check("連線出手的 seen（real_seen＋ball_srcs）不含消除法的第 1 顆，balls 照樣有",
              1 not in LP.real_seen(gap, P.ball_srcs("iphone8", e, gap)) and set(LP.real_seen(gap, P.ball_srcs("iphone8", e, gap))) == {2, 3, 4}
              and 1 in gap)
        check("BOARD 沒有消除法的位置", 1 not in P.BOARD and all(P.BOARD[n][3] == "iphone8" for n in (2, 3, 4)), P.BOARD)
        P.board_balls("iphone7", {1: (0.30, 0.45)}, 100.5, 0.0)     # iPhone 7 這一回合（turn_t＝100 之後）真的看到第 1 顆
        got = P.turn_balls("iphone8", e, seen_now, t_cap)
        srcs = P.ball_srcs("iphone8", e, got)
        check("另一台這一回合看到第 1 顆 → 用它的（看到的優先），不用自己的消除法",
              got[1] == (0.30, 0.45, 100.5, "iphone7") and srcs.get("1") == "另一台（iphone7）", (got.get(1), srcs))
        check("src 不會把被蓋掉的消除法寫成來源；其他三顆照舊是自己的球號",
              BE.ELIM_SRC not in srcs.values() and all(srcs.get(str(n)) == "球號" for n in (2, 3, 4)), srcs)
        check("why 不加消除法註明（這一發的位置是另一台看到的）", not LP.elim_used(srcs.get("1")))
        e.add(1, 0.52, 0.33, 101.0, "文字", 0.9)                 # 自己這張也真的讀到第 1 顆（比另一台新）
        own = P.turn_balls("iphone8", e, seen_now, t_cap)
        check("自己真的看到（不是消除法）→ 照舊自己的優先", own[1][3] == "iphone8" and own[1][:2] == (0.52, 0.33)
              and P.ball_srcs("iphone8", e, own).get("1") == "文字", own.get(1))
        P.SMALLS = _smalls
        P.PARTY[:] = ["iphone8", "iphonexs"]                    # 現役的兩台小帳：畫面比例不同 → 不共用，另一台看到的第 1 顆不能蓋掉自己的消除法
        P.new_room()
        e = P.new_eyes(dev8)
        elim_twice(e)
        _seen = {n: (b[0], b[1]) for n, b in e.pos.items() if b[2] == 101.0}
        _got = P.board_balls("iphonexs", {1: (0.30, 0.45)}, 100.5, 0.0)
        check("iPhone XS＋iPhone 8（畫面比例不同）：XS 看到的球不寫進共用 BOARD、也不會被 iPhone 8 拿去用",
              1 in _got and _got[1][3] == "iphonexs" and 1 not in P.BOARD, (_got, P.BOARD))
        _own = P.turn_balls("iphone8", e, _seen, 101.0)
        check("iPhone XS＋iPhone 8：iPhone 8 的第 1 顆照舊用自己的消除法（不用 XS 的位置）",
              _own.get(1, ())[:2] == FAR and _own[1][3] == "iphone8" and P.ball_srcs("iphone8", e, _own).get("1") == BE.ELIM_SRC, (_own.get(1), P.ball_srcs("iphone8", e, _own)))
        P.PARTY[:] = ["ipad", "main16pm", "iphone8"]
        P.new_room()
        e = P.new_eyes(dev8)
        elim_twice(e)
        three = P.turn_balls("iphone8", e, {n: (b[0], b[1]) for n, b in e.pos.items() if b[2] == 101.0}, 101.0)
        check("三人房（不共用）：消除法照樣補空位", three.get(1, ())[:2] == FAR, three.get(1))
    finally:
        P.PARTY[:] = _party
        P.SMALLS = _smalls
        P.new_room()
finally:
    BE.ally_boxes, BE.ally_usable = _orig
    P.log, FB.log = _p_log, _fb_log

# ================= 6. 12/10 晚最上排擠球（tools/fixtures/top_ball_crowd_1210：真圖＋v3 在那張 JPG 上的框） =================
# 20:57:48～50 四台「ally 框 4 個：離已知球 80u 內 4、剩 0」：第 4 顆和第 3 顆在最上排貼著（框心距 72.6u），舊規則連 k 自己的框一起扣掉。
# 改成一對一認領之後：貼著的要救回；有競爭框（金色圓盤誤判 0.395）、事件 B 那張都要照舊不用。來源和限制見 fixture 的 README／.vision.json
print("— 12/10 晚最上排擠球（真圖＋存下的 v3 框） —")
import math  # noqa: E402
FXC = os.path.join(ROOT, "tools", "fixtures", "top_ball_crowd_1210")
CIDX = json.load(open(os.path.join(FXC, "index.json"), encoding="utf-8"))["cases"]
VJ = {c["file"]: json.load(open(os.path.join(FXC, c["vision"]), encoding="utf-8")) for c in CIDX}


def _u(p, q, h):
    return math.hypot((p[0] - q[0]) * 750, (p[1] - q[1]) * h)


def _decide(vj, boxes):
    known = {int(n): tuple(v) for n, v in vj["known"].items()}
    c, note = BE.elim_candidates(boxes, known, vj["dev"], vj["game_h"])
    return (c[0] if len(c) == 1 and float(c[0]["conf"]) >= BE.ALLY_MIN else None), note, known


def _legacy_left(vj):
    """舊規則（離任何已知球 80u 內全扣）剩幾個框：記錄當晚為什麼剩 0（不是現行邏輯）。"""
    h = vj["game_h"]
    return sum(1 for b in vj["ally"] if not any(_u((b["x"], b["y"]), q, h) < 80 for q in vj["known"].values()))


for cf in CIDX:
    vj = VJ[cf["file"]]
    h, truth = vj["game_h"], tuple(vj["truth"])
    pick, note, known = _decide(vj, [dict(b) for b in vj["ally"]])
    tag = f"{cf['file']}（k={vj['k']}，{cf['expected']}）"
    if cf["expected"] == "rescue_crowd":
        check(f"{tag}：k 和已知球貼著（人工球心離最近已知球 <80u）", min(_u(truth, q, h) for q in known.values()) < 80)
        check(f"{tag}：一對一認領後剩剛好一個高信心框、離人工球心 ≤20u", pick is not None and _u((pick["x"], pick["y"]), truth, h) <= 20,
              (pick, note))
    elif cf["expected"] == "abstain_rival":
        check(f"{tag}：另有一個 ≥ALLY_FLOOR 的競爭框（金色圓盤誤判）→ 剩 2 → 不用", pick is None and "剩 2" in note, note)
    elif cf["expected"] == "abstain_event_b":
        check(f"{tag}：事件 B（已知 1、4＝球號、3＝shots.jsonl 前一張）→ 不用", pick is None, note)
check("205752（20:57:50 iPhone 7 那一回合）：舊規則剩 0（重現當晚日誌），新規則救回", _legacy_left(VJ["205752_iphone7_k4.jpg"]) == 0
      and _decide(VJ["205752_iphone7_k4.jpg"], VJ["205752_iphone7_k4.jpg"]["ally"])[0] is not None)

# Eyes.see 重播：205752 真圖連看兩張（輪到誰、另外三顆都由 Eyes 自己從圖上讀：圓牌、球號），框用存下的 v3 輸出
vjA = VJ["205752_iphone7_k4.jpg"]
e = BE.Eyes("iphone7", PROFILES["iphone7"]["rect"])
e.log = LOGS.append
LOGS.clear()
BE.ally_boxes, BE.ally_usable = (lambda a: [dict(b) for b in vjA["ally"]]), (lambda d: True)
try:
    _png = os.path.join(FXC, "205752_iphone7_k4.jpg")
    _slots = [e.see(_png, [], 8000.0 + 2 * i, deck_slot(_png, "iphone7")) for i in range(2)]
finally:
    BE.ally_boxes, BE.ally_usable = _orig
got = e.pos.get(4)
check("Eyes.see 重播 205752：讀到輪到第 4 顆、第 1～3 顆球號，第二張採用 ONNX消除法、離人工球心 ≤20u",
      _slots == [4, 4] and got is not None and got[3] == BE.ELIM_SRC and _u(got[:2], tuple(vjA["truth"]), vjA["game_h"]) <= 20
      and all(e.pos[n][3] == "球號" for n in (1, 2, 3)), (_slots, got, e.elim_why))
check("日誌寫「對到 3 個框」「剩 1」", any("ONNX消除法" in m and "對到 3 個框" in m and "剩 1" in m for m in LOGS), LOGS)

# 同一盤面的兩張不同真圖（20:57:44 → 20:57:52；44 那張字幕還在、輪到誰讀不到，所以輪次用合成的 frame()，已知球＝各張自己的球號）
vjP = VJ["205744_iphone7_k4.jpg"]
e = BE.Eyes("iphone7", PROFILES["iphone7"]["rect"])
e.log = LOGS.append
_seq2 = [vjP["ally"], vjA["ally"]]
BE.ally_boxes, BE.ally_usable = (lambda a: [dict(b) for b in _seq2.pop(0)]), (lambda d: True)
try:
    za = np.zeros((H8, 750, 3), np.int16)
    for t_, vv in ((8100.0, vjP), (8102.0, vjA)):
        frame(e, t_, 4, {int(n): tuple(v) for n, v in vv["known"].items()}, a=za)
finally:
    BE.ally_boxes, BE.ally_usable = _orig
got = e.pos.get(4)
check("20:57:44 → 20:57:52 兩張真圖的框（第 4 顆框心差 ≤9u）→ 第二張採用", got is not None and got[3] == BE.ELIM_SRC, (got, e.elim_why))

# 有 v3 時：對 fixture JPG 真跑模型（不是存下的框），判定要和存下的一樣（JPG 重新偵測的結果在 tools/eval_ally_elim.py (c) 也有）
if os.path.basename(DT.default().model_path) == "board_v3.onnx" and DT.default().usable(BE.ALLY, "iphone7"):
    from ms.battle import view as V  # noqa: E402
    for cf in CIDX:
        vj = VJ[cf["file"]]
        a = V.load(os.path.join(FXC, cf["file"]), PROFILES[vj["dev"]]["rect"])
        live = BE.ally_boxes(a)
        p_live, note_live, _ = _decide(vj, live)
        p_saved = _decide(vj, [dict(b) for b in vj["ally"]])[0]
        same = (p_live is None) == (p_saved is None) and (p_live is None or _u((p_live["x"], p_live["y"]), (p_saved["x"], p_saved["y"]), vj["game_h"]) <= 2)
        check(f"{cf['file']}：v3 真跑 JPG 的判定和存下的框一樣", same, (note_live, p_live, p_saved))

print("\nALL TESTS PASSED" if not FAILS else f"\n{len(FAILS)} FAILED")
sys.exit(1 if FAILS else 0)
