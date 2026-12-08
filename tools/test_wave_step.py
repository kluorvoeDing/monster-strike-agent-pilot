"""BATTLE 數字合理性（ms/battle/eyes.py 的 wave_step／wave_read，2026-12-08）的離線測試。不碰手機、不執行任何 farm_*.py。

起因（tools/fixtures/live_16pm_1208/README.md B 案）：main16pm 的 Vision 把 BATTLE 1 讀成 7、4 讀不到；收圖模式、友情試打
「變大才換波」，開場讀到 7 整場鎖在 7。現在 loop 每張戰鬥畫面先用 wave_read 換算：自己按出擊的新一場從 1 開始（還沒有人射過時
目前波次不動）、之後只收 +1／+2；下游（Eyes 開場、collect、friend_trial）拿換算過的讀值，仍是「變大才換波」。

1. 規則表：None 不換、變小不換、+1／+2 換、跳太多不換、還沒有目前波次（接回）第一個照收；hold 時目前波次不動、讀值照算。
2. 12/8 晚上 16PM 五場 live 讀值（README 表）：目前波次照真的 BATTLE 走；收圖（collect.decide）、友情試打（friend_trial.step）
   每發的波次也一樣（開場那一發讀不到時下游還不知道波次＝None，換波照常）；接回、2↔3 跳動、3→5、變小、跳太多。
3. 真圖（文件化的檢查）：引擎同一條 OCR 路（devices.vision_ocr → to_game → battle_no）讀 fixture，讀值和 README 一致、
   換算後開場的 7 當成 1、4 讀不到時 3→5 照收。找不到 OCR 程式（不是這台 Mac）就略過這一節、不算失敗。
loop 的掛點（出擊／接回、傳給 Eyes 和下游的是換算過的讀值）在 tools/test_battle_flow.py（開場）和 tools/test_friend_trial.py
（--loop-harness 子行程：友情試打、收圖模式的每發波次）。
"""
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tools")]
os.environ.setdefault("MS_SHOTS_DIR", tempfile.mkdtemp(prefix="ms_shots_"))       # 不寫進真正的 shots.jsonl／runs.jsonl
for _k in ("MS_TRAP_COLLECT", "MS_TRAP_COLLECT_MAX"):
    os.environ.pop(_k, None)

from ms.battle import collect as CL  # noqa: E402
from ms.battle import eyes as BE  # noqa: E402
from ms.battle import friend_trial as FT  # noqa: E402
from ms.core import devices as D  # noqa: E402

FAILS = []


def check(name, ok, info=""):
    print(("✅ " if ok else "❌ ") + name + ("" if ok else f"：{info}"))
    if not ok:
        FAILS.append(name)


# ================= 1. 規則表 =================
print("— 規則表 —")
for cur, seen, want in ((None, None, (None, False)), (None, 7, (7, True)), (None, 3, (3, True)),
                        (1, None, (1, False)), (1, 1, (1, False)), (1, 2, (2, True)), (1, 3, (3, True)), (1, 7, (1, False)),
                        (3, 2, (3, False)), (3, 4, (4, True)), (3, 5, (5, True)), (3, 6, (3, False)), (5, 1, (5, False)),
                        (6, 20, (6, False))):
    check(f"wave_step({cur}, {seen}) → {want}", BE.wave_step(cur, seen) == want, BE.wave_step(cur, seen))
for cur, seen, hold, want in ((1, None, False, (1, None)), (1, 7, False, (1, 1)), (1, 2, False, (2, 2)), (3, 2, False, (3, 3)),
                              (None, None, False, (None, None)), (None, 7, False, (7, 7)),
                              (1, 7, True, (1, 1)), (1, 2, True, (1, 2)), (1, None, True, (1, None)), (None, 4, True, (None, 4))):
    check(f"wave_read({cur}, {seen}, hold={hold}) → {want}", BE.wave_read(cur, seen, hold) == want, BE.wave_read(cur, seen, hold))
check("collect.wave_step、friend_trial.wave_step 仍在（下游：變大才換波，讀值已經換算過）",
      CL.wave_step(3, 5) == (5, True) == FT.wave_step(3, 5) and CL.wave_step(3, 2) == (3, False) == FT.wave_step(3, 2))

# ================= 2. 讀值序列（每發出手前的 live 讀值，N＝None） =================
print("— 讀值序列 —")
BALLS = {1: (0.2, 0.6), 2: (0.6, 0.6), 3: (0.2, 0.3), 4: (0.6, 0.3)}
BAR = {"ratio": 1.0, "layer": "yellow", "conf": "high", "why": "", "label": "BOSS"}
SMART = {"deg": 45.0, "kind": "smart", "target": None, "why": "smart", "fallback": "", "route": None}


def run(readings, fresh=True):
    """模擬 loop：每發出手前那張先 wave_read（新的一場、還沒射過＝hold），再把讀值給 collect.decide 和 friend_trial.step。
    回（每發之後的目前波次, 收圖狀態的波次, 友情試打狀態的波次）。"""
    cur = 1 if fresh else None
    hold = fresh
    cst, fst = CL.new_state(), FT.new_state()
    curs, cws, fws = [], [], []
    for k, r in enumerate(readings):
        cur, w = BE.wave_read(cur, r, hold)
        CL.decide(cst, "mine", 3, wave=w, turn=k, me=1, balls=BALLS,
                  look=lambda: {"seen": False, "hp": None, "targets": [], "land": {}}, aspect=0.56, field=None)
        FT.step(fst, me=1 + k % 4, balls=BALLS, aspect=0.56, wave=w, turn=k, shots=k, bar=BAR, cleared_fn=lambda: None,
                combo_fn=lambda: (None, "沒有前後 1 度都會經過 2 顆隊友的方向"), smart_fn=lambda: (dict(SMART), ""), log=lambda s: None)
        hold = False                     # 這一發射出去了
        curs.append(cur), cws.append(cst["wave"]), fws.append(fst["wave"])
    return curs, cws, fws


N = None
LIVE = {   # 場次: (live 讀值, 真的 BATTLE（README「建議規則的波次」欄）)
    "213205": ([7, 2, 3, N, 5, 5, 6, 6], [1, 2, 3, 3, 5, 5, 6, 6]),
    "220005": ([N, 2, 3, N, 5, 6], [1, 2, 3, 3, 5, 6]),
    "220246": ([7, 2, 3, N], [1, 2, 3, 3]),
    "220459": ([7, 2, 3, 3, N, 5, 5, 6], [1, 2, 3, 3, 3, 5, 5, 6]),
    "220756": ([N, 2, 3, 4], [1, 2, 3, 4]),
}
for name, (raw, want) in LIVE.items():
    curs, cws, fws = run(raw)
    # 下游只在讀得到（或換算成目前波次）時才知道波次：開場那一發讀不到時還是 None，之後跟著換算過的讀值走
    known, down = False, []
    for r, w in zip(raw, want):
        known = known or r is not None
        down.append(w if known else None)
    check(f"{name}（{','.join('N' if r is None else str(r) for r in raw)}）：目前波次 {want}", curs == want, curs)
    check(f"{name}：收圖模式每發的波次 {down}", cws == down, cws)
    check(f"{name}：友情試打每發的波次 {down}", fws == down, fws)

curs, cws, fws = run([3, 2, 4, N, 5, 8, 6], fresh=False)
check("接回（不知道打到第幾關）：第一個讀到的 3 照收，之後 2 不換、4 換、N 不換、5 換、8 跳太多不換、6 換",
      curs == [3, 3, 4, 4, 5, 5, 6] and cws == fws == [3, 3, 4, 4, 5, 5, 6], (curs, cws, fws))
curs, _, fws = run([7, 2, 3], fresh=False)
check("接回時第一個就讀成 7：照收（和以前一樣，已知限制），之後 2、3 都不換", curs == [7, 7, 7] and fws == [7, 7, 7], (curs, fws))
curs, cws, fws = run([1, 2, 3, 2, 3, 2, 4])
check("2↔3 跳動：不換回 2；之後 4 照換", curs == [1, 2, 3, 3, 3, 3, 4] and cws == fws == curs, (curs, cws, fws))
curs, cws, fws = run([1, 2, 3, N, 5])
check("4 讀不到：3→5（+2）照收", curs == [1, 2, 3, 3, 5] and cws == fws == curs, (curs, cws, fws))
curs, cws, fws = run([1, 2, 6, 3, 9, 4])
check("跳太多（2→6、3→9）不換，真的 3、4 照收", curs == [1, 2, 2, 3, 3, 4] and cws == fws == curs, (curs, cws, fws))
curs, cws, fws = run([1, 3, 1, 2])
check("變小（3→1、3→2）不換", curs == [1, 3, 3, 3] and cws == fws == curs, (curs, cws, fws))
curs, _, _ = run([2, 1, 2, 3])
check("開場第一發前讀成 2（hold）：目前波次還是 1；射過之後真的 2、3 照收", curs == [1, 1, 2, 3], curs)

# 換波時下游真的重置：友情試打效果差（weak）只限那一波；收圖每波上限歸零
fst = FT.new_state()
fst.update(wave=1, status="weak", trials=1)
cur = 1
for k, r in enumerate([7, 2]):
    cur, w = BE.wave_read(cur, r, k == 0)
    FT.step(fst, me=1, balls=BALLS, aspect=0.56, wave=w, turn=k, shots=k, bar=BAR, cleared_fn=lambda: None,
            combo_fn=lambda: (None, "沒有"), smart_fn=lambda: (dict(SMART), ""), log=lambda s: None)
check("友情試打：開場讀成 7 不換波、真的 2 來了才重新待試", fst["wave"] == 2 and fst["status"] == "pending" and fst["trials"] == 0, fst)
cst = CL.new_state()
cst.update(wave=1, wave_n=3)
cur = 1
for k, r in enumerate([7, 7, 2]):
    cur, w = BE.wave_read(cur, r, k == 0)
    CL.decide(cst, "mine", 3, wave=w, turn=k, me=1, balls=BALLS, look=lambda: {"seen": False, "hp": None, "targets": [], "land": {}},
              aspect=0.56, field=None)
    if k == 1:
        check("收圖模式：本波拖滿 3 發後又讀成 7 → 不換波、計數不歸零", cst["wave"] == 1 and cst["wave_n"] == 3, cst)
check("收圖模式：真的 BATTLE 2 → 換波、計數歸零", cst["wave"] == 2 and cst["wave_n"] == 0, cst)

# ================= 3. 真圖：引擎同一條 OCR 路 =================
print("— 真圖（vision_ocr → to_game → battle_no）—")
FX = os.path.join(ROOT, "tools", "fixtures", "live_16pm_1208")
FRAMES = (   # 檔名, 裝置, 真的 BATTLE, 這條路讀到的（README 表；重跑 3 次都一樣）
    ("b_16pm_220246_001_before.jpg", "main16pm", 1, 7),
    ("b_16pm_220005_004_before.jpg", "main16pm", 4, None),
    ("b_16pm_220246_002_before.jpg", "main16pm", 2, 2),
    ("b_16pm_220459_007_before.jpg", "main16pm", 5, 5),
    ("b_iphone8_175404_001_before.jpg", "iphone8", 1, 7),
)


def read(fn, dev):
    x0, y0, x1, y1 = D.GAME_RECTS[dev]
    items = D.vision_ocr(os.path.join(FX, fn))
    return BE.battle_no([dict(i, x=(i["x"] - x0) / (x1 - x0), y=(i["y"] - y0) / (y1 - y0)) for i in items if x0 <= i["x"] <= x1])


if not os.path.exists(D.OCR_BIN):
    print(f"⚠️ 找不到 OCR 程式（{D.OCR_BIN}），略過真圖這一節")
else:
    got = {fn: read(fn, dev) for fn, dev, _, _ in FRAMES}
    for fn, dev, true_no, want in FRAMES:
        check(f"{fn}（{dev}，真的 BATTLE {true_no}）：battle_no 讀到 {want}", got[fn] == want, got[fn])
    seq = [got["b_16pm_220246_001_before.jpg"], got["b_16pm_220246_002_before.jpg"], 3,
           got["b_16pm_220005_004_before.jpg"], got["b_16pm_220459_007_before.jpg"]]
    curs, cws, fws = run(seq)
    check("真圖序列（7、2、3、讀不到、5）：目前波次和下游都是 1、2、3、3、5",
          curs == cws == fws == [1, 2, 3, 3, 5], (seq, curs, cws, fws))
    cur, w = BE.wave_read(1, got["b_iphone8_175404_001_before.jpg"], True)
    check("iPhone 8 開場讀成 7：新的一場換算成第 1 關", (cur, w) == (1, 1), (cur, w))

print("\nALL TESTS PASSED" if not FAILS else f"\n{len(FAILS)} FAILED")
sys.exit(1 if FAILS else 0)
