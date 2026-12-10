"""
募集名單滑入中不可以單張畫面就判「暗語不是 222」而停（2026-12-10 03:06:58 main16pm 主帳整輪停掉）。

真實畫面（tools/fixtures/bond_slide_1210/，主手機 552×1200 整張就是遊戲範圍，.vision.json 直接是遊戲座標；
.vision.json 是對 q85 JPG 重新辨識的結果，和原 PNG 一樣讀到「22」）：
  main16pm_slide_22     .debug_captures/bond/main16pm/1210-030658_stop.png：右邊面板還在從右邊滑進來，
                        暗語框只讀到「22」（x 0.975，停穩是 0.804）、標題「募集名單」在 x 0.089（停穩 0.266）
  main16pm_settled_222  .debug_captures/bond/main16pm/1210-002024_coop_room_list.png：同一天同一台、停穩、暗語 222
  ipad_settled_222      .debug_captures/bond/ipad/1210-002024_coop_room_list.png：iPad 停穩、暗語 222（y 0.178，比 iPhone 高），
                        右邊鎖的圖示被讀成「6」（0.922, 0.183）。.vision.json 是原 PNG 的辨識（截圖座標，測試裡用 GAME_RECTS 換）；
                        q85 JPG 重新辨識會把暗語「設定」讀成「股定」、也沒有「6」，所以不用 JPG 的結果
手動重建（只在記憶體裡做，不存成 fixture）：把停穩畫面的「222」改成「223」＝停穩後真的不是 222；
  iPad 拿掉「222」＝暗語框空的（沒有 iPad 空框的真圖）；募集名單標題移到滑入中的 x＝版面還在滑。
連線加入者（ms/screens/coop.join_step）：coop/main16pm_room_list_roa（真實）、coop/iphone7_after_cancel（真實，房主關了房間）。

  python3 tools/test_bond_pw_slide.py
"""
import json
import os
import sys
import tempfile as _tf

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("MS_SHOTS_DIR", _tf.mkdtemp(prefix="ms_shots_"))
from ms.screens import common as S  # noqa: E402
from ms.screens import coop as C  # noqa: E402
from ms.screens import event as E  # noqa: E402
from ms.core.devices import GAME_RECTS  # noqa: E402

FIX = os.path.join(ROOT, "tools", "fixtures", "bond_slide_1210")
FAILS = []


def check(name, cond, detail=""):
    print(("ok  " if cond else "FAIL"), name, detail)
    if not cond:
        FAILS.append(name)


def load(n, dev=""):
    it = json.load(open(os.path.join(FIX, n + ".vision.json"), encoding="utf-8"))
    if dev:
        x0, y0, x1, y1 = GAME_RECTS[dev]
        it = [dict(i, x=(i["x"] - x0) / (x1 - x0), y=(i["y"] - y0) / (y1 - y0)) for i in it if x0 <= i["x"] <= x1]
    return it


def to_223(items):
    """手動重建：暗語框的 222（用 pw_box 找，位置不變）改讀成 223。"""
    pw = S.pw_box(items)
    return [dict(i, text="223") if i is pw else dict(i) for i in items]


SLIDE = load("main16pm_slide_22")
SETTLED = load("main16pm_settled_222")
# 手動重建：停穩畫面的暗語框改讀成 223（位置不變）
NOROOM = [i for i in SETTLED if S.ROOM_QUEST not in S.norm(i["text"])]   # 同一張拿掉時之間的房間（不點房間）
WRONG = to_223(SETTLED)


def step(items, mem):
    return S.joiner_step(S.classify(items), items, mem)


check("樣本：滑入畫面認成募集名單、只讀到 22", S.classify(SLIDE) == "room_list" and S.pw_box(SLIDE) is None
      and any(S.norm(i["text"]) == "22" and i["x"] > 0.95 for i in SLIDE))
check("樣本：停穩畫面有 222", S.classify(SETTLED) == "room_list" and S.pw_box(SETTLED) is not None)
check("樣本：手動重建的錯暗語畫面沒有 222", S.classify(WRONG) == "room_list" and S.pw_box(WRONG) is None)

# 1. 滑入中的那一張：等，不停、不點
m = {"seen_home": True}
a = step(SLIDE, m)
check("1. 滑入中只讀到 22 -> 等，不停", a["kind"] == "wait", str(a))

# 2. 滑入一張，接著停穩讀到 222 -> 照常往下（這張名單上已有時之間 壹的房間：點房間）
m = {"seen_home": True}
a1, a2 = step(SLIDE, m), step(SETTLED, m)
check("2. 滑入 -> 停穩 222：照常點時之間房間", a1["kind"] == "wait" and a2["kind"] == "tap" and "時之間" in a2["why"], f"{a1} {a2}")
check("2. 讀到 222 後計數清掉", not m.get("pw_bad_n") and not m.get("pw_slide_n"), str(m))

# 3. 停穩後真的不是 222：連續 PW_BAD_LIMIT 張才停（停止字樣不變）
N = getattr(S, "PW_BAD_LIMIT", 1)
check("3. 連續張數門檻是 3", N == 3, str(N))
m = {"seen_home": True}
k = [step(WRONG, m) for _ in range(N)]
check("3. 停穩錯暗語：前 N-1 張等、第 N 張停", [x["kind"] for x in k] == ["wait"] * (N - 1) + ["stop"]
      and k[-1]["why"] == f"募集名單的友情暗語不是 {S.ROOM_PASSWORD}", str(k))
check("3. 從頭到尾沒有點任何東西", all(x["kind"] != "tap" for x in k))

# 中間讀到一次 222 就重算：錯、錯、222、錯、錯 -> 不停
m = {"seen_home": True}
k = [step(f, m)["kind"] for f in (WRONG, WRONG, NOROOM, WRONG, WRONG)]
check("錯、錯、222、錯、錯 -> 不停", "stop" not in k and "tap" not in k, str(k))
# 滑入的張數不算、也不清掉：滑入、錯、滑入、錯、錯 -> 第 3 張停穩的錯暗語才停
m = {"seen_home": True}
k = [step(f, m)["kind"] for f in (SLIDE, WRONG, SLIDE, WRONG, WRONG)]
check("滑入、錯、滑入、錯、錯 -> 最後一張才停", k == ["wait"] * 4 + ["stop"], str(k))
# 換到別的畫面再回來：重算
m = {"seen_home": True}
step(WRONG, m); step(WRONG, m)
S.joiner_step("lobby", [], m)
k = [step(WRONG, m)["kind"] for _ in range(2)]
check("離開募集名單再回來 -> 重算（2 張還不停）", k == ["wait", "wait"], str(k))

# 滑入中讀到完整 222 但位置還沒到：也只等，不點房間／鎖
_shift = [dict(i, text="222") if S.norm(i["text"]) == "22" else dict(i) for i in SLIDE] + [
    {"text": "時之間•壹", "x": 0.50, "y": 0.29, "w": 0.15, "h": 0.02}]       # 手動加上：名單上已經有房間
m = {"seen_home": True}
a = step(_shift, m)
check("滑入中讀到 222（位置偏）-> 等，不點房間", a["kind"] == "wait", str(a))
a = step(_shift, {"seen_home": True, "pw_lock_on": False, "room_list_t": 0})
check("滑入中、鎖讀成灰的 -> 等，不點鎖", a["kind"] == "wait", str(a))
# 滑入中暗語框空的、搜尋的「設定」剛好滑到 x>0.85（手動移位）：不可以當成暗語「設定」去點
_empty = [dict(i, x=0.86) if S.norm(i["text"]) == "設定" else dict(i) for i in SLIDE if S.norm(i["text"]) != "22"]
a = step(_empty, {"seen_home": True})
check("滑入中暗語框空的 -> 等，不點「設定」", a["kind"] == "wait", str(a))

# 一直判成滑入中（沒量過的版面）：等夠張數後回到原本的判斷（照舊停止），不會永遠等
M = getattr(S, "PW_SLIDE_MAX", 0)
m = {"seen_home": True}
k = [step(SLIDE, m)["kind"] for _ in range(M + 1)]
check("一直沒停穩：等 PW_SLIDE_MAX 張後照原本規則判斷", M >= 4 and "tap" not in k and k[:M] == ["wait"] * M
      and k[-1] in ("wait", "stop"), f"{M} {k}")
k = [step(SLIDE, m)["kind"] for _ in range(N)]
check("一直沒停穩：最後還是會停（暗語讀不到 222）", k[-1] == "stop" and "tap" not in k, str(k))

# 原本的正常畫面不受影響
a = step(NOROOM, {"seen_home": True})
check("停穩＋222＋沒有時之間房間 -> 等房間開好（不變）", a["kind"] == "wait" and "等房間開好" in a["why"], str(a))

# ---------- iPad：暗語框在 y≈0.178（iPhone／主手機是 0.204～0.208），右邊還有鎖被讀成的「6」 ----------
IPAD = load("ipad_settled_222", "ipad")
IPAD_SET = (0.920, 0.142)     # iPad 暗語的「設定」（真圖量的）
check("樣本 iPad：停穩、讀到 222（y 0.178）、有「6」", S.classify(IPAD) == "room_list" and S.pw_box(IPAD) is not None
      and abs(S.pw_box(IPAD)["y"] - 0.178) < 0.005 and any(S.norm(i["text"]) == "6" and i["x"] > 0.9 for i in IPAD))
check("iPad 停穩：不算滑入", not S.room_list_sliding(IPAD))
IPAD_NOROOM = [i for i in IPAD if S.ROOM_QUEST not in S.norm(i["text"])]
a = step(IPAD_NOROOM, {"seen_home": True})
check("iPad 停穩＋222 -> 照常（不停、不點設定）", a["kind"] != "stop" and "設定" not in a["why"], str(a))
# F1：iPad 停穩後暗語是 223（手動重建）：前 N-1 張等、第 N 張停，從頭到尾不點「設定」
IPAD_WRONG = to_223(IPAD_NOROOM)
check("樣本 iPad 錯暗語（重建）：沒有 222、有 223", S.pw_box(IPAD_WRONG) is None and any(i["text"] == "223" for i in IPAD_WRONG))
m = {"seen_home": True}
k = [step(IPAD_WRONG, m) for _ in range(N)]
check("iPad 停穩錯暗語 223 -> 前 N-1 張等、第 N 張停", [x["kind"] for x in k] == ["wait"] * (N - 1) + ["stop"]
      and k[-1]["why"] == f"募集名單的友情暗語不是 {S.ROOM_PASSWORD}", str(k))
check("iPad 停穩錯暗語 223 -> 從頭到尾沒有點（不點設定）", all(x["kind"] != "tap" for x in k), str(k))
# iPad 暗語框空的（手動重建：拿掉 222，「6」留著）-> 照舊：名單還在「搜尋中」先等，搜完點暗語「設定」（B 系列的路不變）
IPAD_EMPTY = [i for i in IPAD_NOROOM if i is not S.pw_box(IPAD_NOROOM)]
m = {"seen_home": True}
a1 = step(IPAD_EMPTY, m)
a2 = step([i for i in IPAD_EMPTY if "搜尋中" not in S.norm(i["text"])], m)     # 重建：搜尋結束
check("iPad 暗語框空的（重建）-> 搜尋中先等、搜完點暗語「設定」(0.920, 0.142)",
      a1["kind"] == "wait" and "搜尋中" in a1["why"] and a2["kind"] == "tap" and abs(a2["x"] - IPAD_SET[0]) < 0.01
      and abs(a2["y"] - IPAD_SET[1]) < 0.01 and not m.get("pw_bad_n"), f"{a1} {a2}")

# 真實空框（11/20 iPhone 8 B34，tools/fixtures/bond/live1120/s04）：照舊點暗語「設定」；「友情暗語」標題字（y 0.162）不能當成別的暗語
it = json.load(open(os.path.join(ROOT, "tools", "fixtures", "bond", "live1120", "s04.vision.json"), encoding="utf-8"))
check("樣本：live1120/s04 是募集名單、暗語框空的", S.classify(it) == "room_list" and S.pw_box(it) is None)
a = step(it, {"seen_home": True})
check("真實空框 live1120/s04 -> 點暗語「設定」(0.924, 0.169)", a["kind"] == "tap" and abs(a["x"] - 0.924) < 0.01
      and abs(a["y"] - 0.169) < 0.01, str(a))

# ---------- 連線加入者（coop.join_step） ----------
ROA = E.load_stage("roa")
FULL = "K2（道具全開好嗎）"


def cmem(**kw):
    acc = dict(target=ROA, role="join", host_name="K2", host_full=FULL, no_open_tap=True)
    acc.update(kw)
    return {"acc": acc, "from_list": True, "seen_home": True}


ROA_LIST = json.load(open(os.path.join(ROOT, "tools", "fixtures", "coop", "main16pm_room_list_roa.vision.json"), encoding="utf-8"))
CLOSED = json.load(open(os.path.join(ROOT, "tools", "fixtures", "coop", "iphone7_after_cancel.vision.json"), encoding="utf-8"))
a = C.join_step("room_list", ROA_LIST, cmem())
check("連線（真實羅亞名單、停穩、222）-> 點房主的房間", a["kind"] == "tap" and "K2 開的" in a["why"], str(a))
# F2：版面還在滑入（手動重建：只把標題移到滑入中的 x 0.089，222 和房間都讀得到）-> 等，不點房間
ROA_SHIFT = [dict(i, x=0.089) if S.norm(i["text"]) == "募集名單" else dict(i) for i in ROA_LIST]
check("樣本：移位的羅亞名單算滑入、222 讀得到", S.room_list_sliding(ROA_SHIFT) and S.pw_box(ROA_SHIFT) is not None)
a = C.join_step("room_list", ROA_SHIFT, cmem())
check("連線：滑入中（讀到 222、房間也在）-> 等，不點房間", a["kind"] == "wait", str(a))
# F3：錯、錯、房間、房主關房、錯 -> 不停（離開募集名單就重算）
ROA_WRONG = to_223([i for i in ROA_LIST if "道具全開" not in i["text"]])
check("樣本：連線錯暗語（重建）沒有 222", S.pw_box(ROA_WRONG) is None)
check("樣本：房主關了房間（真實）", C.classify(CLOSED) == "room_closed")
m = cmem()
k = [C.join_step("room_list", ROA_WRONG, m), C.join_step("room_list", ROA_WRONG, m),
     C.join_step("lobby", [], m), C.join_step("room_closed", CLOSED, m), C.join_step("room_list", ROA_WRONG, m)]
check("連線：錯、錯、房間、房主關房、錯 -> 不停", all(x["kind"] != "stop" for x in k), str([(x["kind"], x["why"]) for x in k]))
check("連線：上面那串最後一張是等（第 1 張錯）", k[-1]["kind"] == "wait" and m.get("pw_bad_n") == 1, f"{k[-1]} {m.get('pw_bad_n')}")
m = cmem()
k = [C.join_step("room_list", ROA_WRONG, m) for _ in range(N)]
check("連線：停穩錯暗語連續 N 張 -> 停（不變）", [x["kind"] for x in k] == ["wait"] * (N - 1) + ["stop"], str(k))
# 點了房間：計數清掉
m = cmem()
m.update(pw_bad_n=2, pw_slide_n=3)
a = C.join_step("room_list", ROA_LIST, m)
check("連線：點房間時清掉暗語錯誤、滑入張數", a["kind"] == "tap" and "pw_bad_n" not in m and "pw_slide_n" not in m, f"{a} {m}")

# m3：連線加入者一直判成滑入中（ROA_SHIFT，手動重建：標題停在滑入中的 x）：前 PW_SLIDE_MAX 張等，之後停；從頭到尾不點
m = cmem()
k = [C.join_step("room_list", ROA_SHIFT, m) for _ in range(M + 2)]
check("連線：一直滑入 -> 前 PW_SLIDE_MAX 張等、下一張停，從頭到尾不點", [x["kind"] for x in k[:M]] == ["wait"] * M
      and k[M]["kind"] == "stop" and "滑入" in k[M]["why"] and all(x["kind"] != "tap" for x in k), str([(x["kind"], x["why"]) for x in k]))
# 滑入幾張後停穩：照常點房間（計數沒到上限不影響）
m = cmem()
k = [C.join_step("room_list", ROA_SHIFT, m) for _ in range(M - 1)] + [C.join_step("room_list", ROA_LIST, m)]
check("連線：滑入 PW_SLIDE_MAX−1 張後停穩 -> 點房主的房間", all(x["kind"] == "wait" for x in k[:-1]) and k[-1]["kind"] == "tap"
      and "K2 開的" in k[-1]["why"], str([(x["kind"], x["why"]) for x in k]))

print("全部通過" if not FAILS else f"失敗 {len(FAILS)} 項")
sys.exit(1 if FAILS else 0)
