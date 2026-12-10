"""訓練冒險：用使用者示範的真實畫面（tools/fixtures/training/demo，2026-11-08 iPad、iPhone 8 各兩關）離線重播。"""
import glob
import json
import math
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.pop("MS_DECLINE_RESUME", None)   # 預設（接回）的案例不受外層環境影響；opt-in 案例自己設
import farm_training as F  # noqa: E402
import training_screens as T  # noqa: E402
from bond_devices import GAME_RECTS  # noqa: E402

DEMO = os.path.join(ROOT, "tools", "fixtures", "training", "demo")
FAILS = []


def check(name, cond, detail=""):
    print(("ok  " if cond else "FAIL"), name, detail)
    if not cond:
        FAILS.append(name)


def fx(dev, n):
    x0, y0, x1, y1 = GAME_RECTS[dev]
    raw = json.load(open(os.path.join(DEMO, dev, f"{n}.vision.json"), encoding="utf-8"))
    return [dict(i, x=(i["x"] - x0) / (x1 - x0), y=(i["y"] - y0) / (y1 - y0)) for i in raw if x0 <= i["x"] <= x1]


def act(dev, n, mem):
    """同一張畫面最多看兩次（清單、冒險分類要等畫面停穩）。"""
    it = fx(dev, n)
    sc = T.classify(it)
    a = T.step(sc, it, mem)
    if a["kind"] == "wait" and "停穩" in a["why"]:
        a = T.step(sc, it, mem)
    return sc, a


def near(a, x, y, tol=0.04):
    return a["kind"] == "tap" and abs(a["x"] - x) < tol and abs(a["y"] - y) < tol


# --- iPad 第一關（K2）：主選單 → 冒險 → 訓練冒險 → 展開 NEW 區域 → NEW 子關卡 → 單人 → 幫手 → 出擊 ---
m = {}
sc, a = act("ipad", "121357", m)
check("iPad 主選單 -> 點「冒險」（不是 SHORT CUT）", sc == "home" and a["kind"] == "tap" and "冒險" in a["why"] and a["y"] > 0.75, f"{sc} {a}")
sc, a = act("ipad", "121359", m)
check("冒險分類 -> 停穩後點「訓練冒險」圖示右半邊", sc == "quest_grid" and near(a, 0.22, 0.38), f"{sc} {a}")
it = fx("ipad", "121359")
check("冒險分類第一眼先等（解鎖動畫）", T.step("quest_grid", it, {})["kind"] == "wait")
sc, a = act("ipad", "121403", m)
check("清單：展開 NEW 區域「極寒之地削弱的攻勢」", sc == "train_list" and "極寒之地" in a["why"] and near(a, 0.38, 0.79), f"{sc} {a}")
sc, a = act("ipad", "121405", m)
check("展開後：點 NEW 子關卡「出沒！沙漠的快遞」，不點獎勵關卡", "沙漠" in a["why"] and near(a, 0.30, 0.48), f"{sc} {a}")
sc, a = act("ipad", "121409", m)
check("選擇遊玩類型 -> 單人", sc == "play_type" and a["kind"] == "tap" and "單人" in a["why"], f"{sc} {a}")
sc, a = act("ipad", "121651", m)
check("選擇幫手 -> 大家的過關怪物第一位（不是自己掛的 K2）", sc == "helper" and a["kind"] == "tap" and a["y"] > 0.77 and "1070" in a["why"], f"{sc} {a}")
sc, a = act("ipad", "121417", m)
check("選擇隊伍 -> 出擊", sc == "team" and near(a, 0.50, 0.65), f"{sc} {a}")
sc, a = act("ipad", "121441", m)
check("戰鬥 -> 發射", sc == "battle" and a["kind"] == "shoot", f"{sc} {a}")
sc, a = act("ipad", "121543", m)
check("STAGE CLEAR -> 等", sc == "clear" and a["kind"] == "wait")
sc, a = act("ipad", "121552", m)
check("結算 -> 點畫面跳過", sc == "result" and near(a, 0.5, 0.8), f"{sc} {a}")
sc, a = act("ipad", "121622", m)
check("破關情報 -> OK", sc == "result" and a["kind"] == "tap" and a["y"] > 0.9, f"{sc} {a}")
sc, a = act("ipad", "121643", m)
check("打完回主選單 -> 這一關完成", sc == "home" and a["kind"] == "done", f"{sc} {a}")

# --- iPad 第二關：過關後清單自動展開下一個 NEW 區域（還在動畫中） ---
m = {}
sc, a = act("ipad", "121647", m)
check("第二關：NEW 區域「樹海深處」，下面的「獎勵關卡出現中」不點", "樹海深處" in a["why"] and near(a, 0.38, 0.56), f"{sc} {a}")

# --- iPhone 8（小帳 A01，第一次用訓練冒險） ---
m = {}
sc, a = act("iphone8", "121711", m)
check("小帳：選擇顯示模式 -> 先點左邊的「一覽」", sc == "display_mode" and a["kind"] == "tap" and a["x"] < 0.4, f"{sc} {a}")
it = fx("iphone8", "121711")
a2 = T.step("display_mode", it, m)
check("再按「確定」", a2["kind"] == "tap" and "確定" in a2["why"] and a2["y"] > 0.8, str(a2))
sc, a = act("iphone8", "121707", {})
check("顯示模式視窗還在放大 -> 等", sc == "display_mode" and a["kind"] == "wait", f"{sc} {a}")
sc, a = act("iphone8", "121723", m)
check("小帳冒險分類 -> 訓練冒險圖示右半邊", sc == "quest_grid" and near(a, 0.22, 0.39), f"{sc} {a}")
sc, a = act("iphone8", "121728", m)
check("小帳清單（捲到最下面）-> 展開 NEW「極寒之地」", "極寒之地" in a["why"] and near(a, 0.38, 0.80), f"{sc} {a}")
sc, a = act("iphone8", "121729", m)
check("小帳：NEW 子關卡「出沒！沙漠…」，不點獎勵關卡（y 0.58）", near(a, 0.30, 0.64), f"{sc} {a}")
sc, a = act("iphone8", "121734", m)
check("小帳選幫手：大家的過關怪物第一位（不是自己掛的 A01）", a["kind"] == "tap" and 0.77 < a["y"] < 0.83, f"{sc} {a}")
sc, a = act("iphone8", "121939", {})
check("小帳第二關：展開 NEW「樹海深處」", "樹海深處" in a["why"], f"{sc} {a}")
for n in ("121547", "121556", "121604"):
    sc, a = act("iphone8", n, {})
    check(f"iOS 主畫面（{n}）-> 不點", sc == "ios_home" and a["kind"] == "wait", f"{sc} {a}")

# --- 獎勵關卡（AGENTS 規則 3）：OCR 讀錯字也不能點 ---
it = fx("ipad", "121405")
for bad in ("獎呦關卡", "介獎勵關卡", "樊勵關卡"):
    fake = [dict(i, text=bad) if "獎勵關卡" in i["text"] else i for i in it]     # 手動重建：把獎勵關卡換成 OCR 錯字
    fake = [i for i in fake if "沙漠" not in i["text"]] + [{"text": "NEW", "x": 0.12, "y": 0.34, "w": 0.05, "h": 0.02}]
    m = {}
    T.step("train_list", fake, m)
    a = T.step("train_list", fake, m)
    check(f"手動重建：只有「{bad}」有 NEW -> 不點它", not (a["kind"] == "tap" and abs(a["y"] - 0.37) < 0.03), str(a))

# --- 清單上沒有 NEW：往上捲 3 次 -> 回主選單重新進一次 -> 再捲 3 次還是沒有，才算這個帳號打完 ---
nonew = [i for i in fx("ipad", "121403") if i["text"] != "NEW"]    # 手動重建：拿掉 NEW
m = {}
acts = []
for _ in range(20):
    a = T.step("train_list", nonew, m)
    acts.append(a)
    if a["kind"] == "no_new":
        break
kinds = [a["kind"] for a in acts]
check("手動重建：沒有 NEW -> 捲 3 次、回主選單重看、再捲 3 次才 no_new",
      kinds.count("swipe") == 6 and kinds[-1] == "no_new" and any(a["kind"] == "tap" and "回主選單" in a["why"] for a in acts), str(kinds))

# --- 區域點了沒展開（點到收起來）：同一區域最多點 2 次 ---
it = fx("ipad", "121403")
m = {}
taps = []
for _ in range(8):
    a = T.step("train_list", it, m)
    if a["kind"] == "tap":
        taps.append(a["why"])
check("同一個 NEW 區域最多點 2 次", sum("極寒之地" in w for w in taps) == 2, str(taps))

# --- 選幫手：沒看到「大家的過關怪物」不亂選 ---
friend_only = [i for i in fx("iphone8", "121734") if i["y"] < 0.66]   # 手動重建：只看得到自己掛的幫手
m = {}
k = [T.step("helper", friend_only, m)["kind"] for _ in range(4)]
check("手動重建：只看到自己掛的幫手 -> 等 3 次後停", k == ["wait"] * 3 + ["stop"], str(k))

# --- 危險畫面 ---
danger = [{"text": "接關", "x": 0.5, "y": 0.5}, {"text": "使用寶珠", "x": 0.5, "y": 0.6}]   # 手動重建
check("手動重建：戰鬥中打輸（接關）-> lost，不點", T.step(T.classify(danger), danger, {"battled": True})["kind"] == "lost")
a = T.step(T.classify(danger), danger, {})
check("手動重建：戰鬥前出現購買 -> 全部停", a["kind"] == "stop" and a.get("fatal"), str(a))
resume = [{"text": "剛剛的資料處理於途中中斷了", "x": 0.5, "y": 0.45}, {"text": "OK", "x": 0.5, "y": 0.6}]   # 手動重建
check("手動重建：上次打輸的帳號，登入問要不要接著中斷的關卡 -> 先停", T.step(T.classify(resume), resume, {"resume_risk": True})["kind"] == "stop")
check("手動重建：一般的連線中斷重試 -> 照常按 OK", T.step(T.classify(resume), resume, {})["kind"] == "tap")
it = fx("iphone8", "121734")
bonus = [dict(i, text="獎呦關卡") if "沙漠" in i["text"] else i for i in it]     # 手動重建：副標題是獎勵關卡
a = T.step(T.classify(bonus), bonus, {})
check("手動重建：選幫手畫面的關卡是獎勵關卡 -> 全部停", a["kind"] == "stop" and a.get("fatal"), str(a))
check("戰鬥中認不出的畫面 -> 不點", T.step("unknown", [{"text": "?", "x": 0.5, "y": 0.5}], {"battled": True, "anim_n": 1})["kind"] == "wait")

# --- 新關卡開打時的「攻略關卡的關鍵」說明（2026-11-08 iPad 卡在這裡 10 分鐘：被當成戰鬥一直等發射） ---
LIVE = os.path.join(ROOT, "tools", "fixtures", "training", "live1108")
x0, y0, x1, y1 = GAME_RECTS["ipad"]
raw = json.load(open(os.path.join(LIVE, "ipad_stage_tip.vision.json"), encoding="utf-8"))
it = [dict(i, x=(i["x"] - x0) / (x1 - x0), y=(i["y"] - y0) / (y1 - y0)) for i in raw if x0 <= i["x"] <= x1]
sc = T.classify(it)
a = T.step(sc, it, {"battled": True})
check("攻略關卡的關鍵 -> 按 OK（不是當戰鬥等發射）", sc == "info_popup" and near(a, 0.50, 0.62, 0.05), f"{sc} {a}")

def live(name):
    raw = json.load(open(os.path.join(LIVE, name + ".vision.json"), encoding="utf-8"))
    return [dict(i, x=(i["x"] - x0) / (x1 - x0), y=(i["y"] - y0) / (y1 - y0)) for i in raw if x0 <= i["x"] <= x1]


it = live("ipad_battle_battttle")
check("BATTLE 讀成 BATTTLE 的戰鬥畫面 -> 還是戰鬥", T.classify(it) == "battle", T.classify(it))
ss = it + [{"text": "OK", "x": 0.24, "y": 0.80, "w": 0.03, "h": 0.02}]     # 手動重建：隊伍卡上的 SS「OK」標記
check("手動重建：戰鬥中隊伍卡有 SS「OK」-> 不當彈窗去點", T.classify(ss) == "battle", T.classify(ss))

it = json.load(open(os.path.join(LIVE, "iphone8_resume_quest.vision.json"), encoding="utf-8"))   # iPhone 8 全螢幕，不用換座標
sc = T.classify(it)
m = {}
a = T.step(sc, it, m)
check("出擊中的冒險（上次是手動停止）-> 點「是」接著打", sc == "resume_quest" and near(a, 0.31, 0.65, 0.06) and m.get("battled"), f"{sc} {a}")
a = T.step(sc, it, {"resume_risk": True})
check("出擊中的冒險（上次打輸或出錯）-> 也點「是」接回", near(a, 0.31, 0.65, 0.06) and "（是）" in a["why"], str(a))
check("出擊中的冒險只讀到標題 -> 等，不用「否」推「是」", T.step(sc, [i for i in it if "要重開中斷" not in i["text"]], {})["kind"] == "wait")

# 按「否」之後的第二層確認：「不重開並結束中斷的冒險。確定要繼續嗎？〔重開〕〔不重開〕」（2026-12-01 15:06 iPhone 8 真實畫面）
# 按「不重開」就真的放棄那一場，無法復原。腳本一律不點，由使用者決定（審查：失敗、閃退、剛開的新場都可能被誤放棄）
it2 = json.load(open(os.path.join(ROOT, "tools", "fixtures", "training", "live1201", "iphone8_resume_confirm.vision.json"), encoding="utf-8"))
for m in ({}, {"resume_risk": True}, {"resume_risk": True, "battled": True, "sortie": True, "seen_home": True}):
    acts = [T.step(T.classify(it2), it2, m) for _ in range(45)]
    check(f"放棄關卡的第二層確認（{m}）-> 連看 45 張都不點", T.classify(it2) == "resume_quest" and all(x["kind"] == "stop" for x in acts), acts[:2])
both_ = it2 + [dict(i, text="要重開中斷的冒險嗎？") for i in it2[:1]] + [{"text": "是", "x": 0.31, "y": 0.65, "w": 0.03, "h": 0.02}, {"text": "否", "x": 0.69, "y": 0.65, "w": 0.03, "h": 0.02}]
check("兩層確認混在一起（切換中）-> 停，不點", all(T.step("resume_quest", both_, {"resume_risk": r})["kind"] == "stop" for r in (True, False)))
misread = [dict(i, text="不重開") if i["text"] == "否" else i for i in it]
check("第一層的「否」讀成「不重開」-> 停，不點", all(T.step("resume_quest", misread, {"resume_risk": r})["kind"] == "stop" for r in (True, False)))

# ---------- MS_DECLINE_RESUME=1（使用者單場授權放棄中斷的冒險，opt-in）：否 → 不重開，各最多 1 次 ----------
_old_dr = os.environ.pop("MS_DECLINE_RESUME", None)
try:
    a = T.step("resume_quest", it, {})
    check("沒設 MS_DECLINE_RESUME -> 照舊點「是」接回", near(a, 0.31, 0.65, 0.06) and "（是）" in a["why"], str(a))
    check("沒設 MS_DECLINE_RESUME -> 第二層確認照舊停", T.step("resume_quest", it2, {})["kind"] == "stop")
    for v in ("0", "", " 1", "1 ", "true", "yes", "2"):
        os.environ["MS_DECLINE_RESUME"] = v
        m = {}
        a = T.step("resume_quest", it, m)
        check(f"MS_DECLINE_RESUME={v!r}（不是正好 \"1\"）-> 視為沒開：點「是」", near(a, 0.31, 0.65, 0.06) and "（是）" in a["why"] and m.get("battled"), str(a))
        check(f"MS_DECLINE_RESUME={v!r} -> 第二層確認照舊停", T.step("resume_quest", it2, {})["kind"] == "stop")
    os.environ["MS_DECLINE_RESUME"] = "1"
    m = {"resume_risk": True}
    a = T.step(T.classify(it), it, m)
    check("MS_DECLINE_RESUME=1：要重開中斷的冒險嗎 -> 點 OCR 讀到的「否」(0.684, 0.653)",
          a["kind"] == "tap" and abs(a["x"] - 0.684) < 0.005 and abs(a["y"] - 0.653) < 0.005
          and "MS_DECLINE_RESUME" in a["why"] and "重開中斷" not in a["why"] and not m.get("battled"), str(a))
    acts = [T.step("resume_quest", it, m) for _ in range(T.DECLINE_WAIT_MAX + 1)]
    check("MS_DECLINE_RESUME=1：按過「否」畫面還在 -> 只等不點第二下，等太久停",
          all(x["kind"] == "wait" for x in acts[:-1]) and acts[-1]["kind"] == "stop", [x["kind"] for x in acts])
    m = {"resume_risk": True}
    a1 = T.step("resume_quest", it, m)
    a2 = T.step(T.classify(it2), it2, m)
    check("MS_DECLINE_RESUME=1：第二層確認 -> 點 OCR 讀到的「不重開」(0.685, 0.627)",
          a1["kind"] == "tap" and a2["kind"] == "tap" and abs(a2["x"] - 0.685) < 0.005 and abs(a2["y"] - 0.627) < 0.005
          and "不重開" in a2["why"] and "重開中斷" not in a2["why"] and m.get("resume_declined") and not m.get("battled"), str(a2))
    acts = [T.step("resume_quest", it2, m) for _ in range(T.DECLINE_BUSY_WAIT_MAX + 1)]
    check("MS_DECLINE_RESUME=1：第二次看到確認框（真實畫面疊著「連線中」）-> 不點第二下，多等一些後停",
          all(x["kind"] == "wait" for x in acts[:-1]) and acts[-1]["kind"] == "stop", [x["kind"] for x in acts])
    m2 = {"decline_no_n": 1}
    it2_quiet = [i for i in it2 if i["text"] != "連線中"]
    a = T.step("resume_quest", it2_quiet, m2)
    acts = [T.step("resume_quest", it2_quiet, m2) for _ in range(T.DECLINE_WAIT_MAX + 1)]
    check("手動改字：確認框沒有「連線中」-> 照樣點「不重開」；按過還在只等 DECLINE_WAIT_MAX 張就停",
          a["kind"] == "tap" and all(x["kind"] == "wait" for x in acts[:-1]) and acts[-1]["kind"] == "stop", [x["kind"] for x in acts])
    check("MS_DECLINE_RESUME=1：按過「不重開」又看到第一層 -> 不再點「否」",
          all(T.step("resume_quest", it, m)["kind"] != "tap" for _ in range(3)))
    check("MS_DECLINE_RESUME=1：放棄後回主選單 -> 照一般導航（不當成戰鬥後）",
          T.step("home", [{"text": "冒險", "x": 0.5, "y": 0.80, "w": 0.1, "h": 0.03}], m)["kind"] == "tap")
    check("MS_DECLINE_RESUME=1：沒按過「否」就看到第二層確認 -> 停，不點", T.step("resume_quest", it2, {})["kind"] == "stop")
    check("MS_DECLINE_RESUME=1：兩層確認混在一起 -> 停，不點", all(T.step("resume_quest", both_, {"resume_risk": r, "decline_no_n": 1})["kind"] == "stop" for r in (True, False)))
    check("MS_DECLINE_RESUME=1：第一層的「否」讀成「不重開」-> 停，不點", all(T.step("resume_quest", misread, {"resume_risk": r})["kind"] == "stop" for r in (True, False)))
    no_no = [i for i in it if i["text"] != "否"]
    mm = {}
    acts = [T.step("resume_quest", no_no, mm) for _ in range(T.DECLINE_WAIT_MAX + 1)]
    check("MS_DECLINE_RESUME=1：讀不到「否」-> 等，不用對稱推，等太久停",
          all(x["kind"] == "wait" for x in acts[:-1]) and acts[-1]["kind"] == "stop", [x["kind"] for x in acts])
    left_no = [dict(i, x=0.31) if i["text"] == "否" else i for i in it]
    check("手動改字：「否」在左半邊 -> 不點", T.step("resume_quest", left_no, {})["kind"] == "wait")
    low_no = [dict(i, y=0.80) if i["text"] == "否" else i for i in it]
    check("手動改字：「否」不在按鈕列 y 0.55～0.75 -> 不點", T.step("resume_quest", low_no, {})["kind"] == "wait")
    for nm, bad in (("少了左邊的「重開」", [i for i in it2 if i["text"] != "重開"]),
                    ("「重開」和「不重開」不在同一列", [dict(i, y=0.70) if i["text"] == "重開" else i for i in it2]),
                    ("「不重開」跑到左半邊", [dict(i, x=0.45) if i["text"] == "不重開" else i for i in it2])):
        mm = {"decline_no_n": 1}
        acts = [T.step("resume_quest", bad, mm) for _ in range(T.DECLINE_WAIT_MAX + 1)]
        check(f"手動改字：確認框{nm} -> 不點，等太久停", all(x["kind"] == "wait" for x in acts[:-1]) and acts[-1]["kind"] == "stop", [x["kind"] for x in acts])
    for flag in ("sortie", "battled"):
        mm = {flag: True}
        a = T.step("resume_quest", it, mm)
        check(f"MS_DECLINE_RESUME=1 但這一場已經 {flag} -> 是這輪的戰鬥，照預設接回「是」", near(a, 0.31, 0.65, 0.06) and "（是）" in a["why"], str(a))
finally:
    if _old_dr is None:
        os.environ.pop("MS_DECLINE_RESUME", None)
    else:
        os.environ["MS_DECLINE_RESUME"] = _old_dr

it = json.load(open(os.path.join(LIVE, "iphone8_app_error.vision.json"), encoding="utf-8"))
sc = T.classify(it)
m = {}
acts = [T.step(sc, it, m) for _ in range(5)]
check("程式發生錯誤 -> 點「重試」，4 次沒好就停", sc == "app_error" and near(acts[0], 0.50, 0.60, 0.05)
      and [a["kind"] for a in acts] == ["tap"] * 4 + ["stop"], f"{sc} {acts[0]} {[a['kind'] for a in acts]}")

# --- 2026-11-09 iPhone 8 A04～A06 全部逾時的兩個原因 ---
LIVE9 = os.path.join(ROOT, "tools", "fixtures", "training", "live1109")


def live9(name):
    return json.load(open(os.path.join(LIVE9, name + ".vision.json"), encoding="utf-8"))   # iPhone 8 全螢幕


# 1. 清單捲動後標題被區域橫幅蓋住，OCR 讀成「訓練骨險」「訂練冒險」：被當成其他選單頁，兜圈 3～9 分鐘
for name, area in (("iphone8_list_title_gugu", "蒼之胎動"), ("iphone8_list_title_ding", "砲盤戰線"),
                   ("iphone8_list_title_chang", "閃耀的傷害")):   # 「訓練昌險」：2026-11-10 實測
    it = live9(name)
    sc = T.classify(it)
    m = {"tried": []}
    a = T.step(sc, it, m)
    a = T.step(sc, it, m)
    check(f"標題讀錯的訓練冒險清單（{name}）-> 展開 NEW 區域「{area}」", sc == "train_list" and area in a.get("why", "")
          and near(a, 0.38, 0.32), f"{sc} {a}")

# 2. 打完沒回主選單、直接回到冒險分類／訓練清單：要算這關打完，不能把「已過關」帶進下一關（下一關就一發都不射）
it = fx("iphone8", "121723")
a = T.step(T.classify(it), it, {"battled": True, "cleared": True})
check("過關後直接回到冒險分類 -> 這關算打完", a["kind"] == "done", str(a))
it = live9("iphone8_list_title_gugu")
a = T.step(T.classify(it), it, {"battled": True, "cleared": True, "tried": []})
check("過關後直接回到訓練冒險清單 -> 這關算打完", a["kind"] == "done", str(a))
it = live9("iphone8_battle_next_stage")
sc = T.classify(it)
check("下一關的戰鬥畫面（新的一關）-> 發射", sc == "battle" and T.step(sc, it, {"battled": True})["kind"] == "shoot", sc)
check("下一關的戰鬥畫面：輪到第 1 張", F.deck_slot(os.path.join(LIVE9, "iphone8_battle_next_stage.png"), "iphone8") == 1)

# 4. 主選單的「冒險」藝術字讀不到（2026-11-10 A02 打完一關後在主選單等了 10 分鐘）：等 3 張後從副標推算
it = live9("iphone8_home_no_adventure_text")
sc = T.classify(it)
m = {"tried": []}
acts = [T.step(sc, it, m) for _ in range(4)]
a = acts[-1]
check("讀不到「冒險」-> 等 3 次後點冒險鈕中央（約 0.80）", sc == "home" and [x["kind"] for x in acts] == ["wait"] * 3 + ["tap"]
      and near(a, 0.5, 0.80), f"{sc} {acts}")
it2 = [i for i in it if "進行中" not in i["text"]]   # 手動重建：副標也讀不到，只剩 SHORT CUT
m = {"tried": []}
a = [T.step("home", it2, m) for _ in range(4)][-1]
check("手動重建：只讀到 SHORT CUT -> 往下推算冒險鈕", a["kind"] == "tap" and near(a, 0.5, 0.80), str(a))

# 3. 幫手清單沒有「大家的過關怪物」、只有「對應關卡怪物」（2026-11-10 A01 停在這裡）：等 3 次後選它的第一位，不選自己掛的
it = live9("iphone8_helper_no_everyone")
sc = T.classify(it)
m = {}
acts = [T.step(sc, it, m) for _ in range(4)]
a = acts[-1]
check("沒有大家的過關怪物 -> 等 3 次後選對應關卡怪物第一位（階級：112）",
      sc == "helper" and [x["kind"] for x in acts] == ["wait"] * 3 + ["tap"] and "對應關卡怪物" in a["why"]
      and "112" in a["why"] and 0.72 < a["y"] < 0.80, f"{sc} {acts}")

# 3b. 只有「現在的好友幫手角色」與「其他」（2026-11-10 A02 停在這裡）：選「其他」裡第一位別人的（階級：59），跳過自己的 A02
it = live9("iphone8_helper_only_other")
sc = T.classify(it)
m = {}
acts = [T.step(sc, it, m) for _ in range(4)]
a = acts[-1]
check("只有其他區 -> 等 3 次後選第一位別人的（階級：59），不點自己的 A02（y≈0.58、0.76）",
      sc == "helper" and [x["kind"] for x in acts] == ["wait"] * 3 + ["tap"] and "其他" in a["why"]
      and "59" in a["why"] and 0.86 < a["y"] <= 0.90, f"{sc} {acts}")
it2 = [i for i in it if not i["text"].startswith("階級：")]   # 手動重建：其他區只剩自己掛的
m = {}
a = [T.step(sc, it2, m) for _ in range(4)][-1]
check("手動重建：其他區只有自己的幫手 -> 停止不選", a["kind"] == "stop", str(a))

# --- 輪到誰（底部卡片浮起）：示範的戰鬥畫面要依序 1→2→3→4 ---
for dev, frames in (("iphone8", {"121757": 1, "121810": 2, "121820": 3, "121835": 4, "121850": 1, "121803": None}),
                    ("ipad", {"121441": 1, "121454": 2, "121504": 3, "121521": 4, "121535": 1, "121500": None})):
    got = {n: F.deck_slot(os.path.join(DEMO, dev, n + ".png"), dev) for n in frames}
    check(f"{dev} 輪到第幾顆", got == frames, str(got))
seq = []
for p in sorted(glob.glob(os.path.join(DEMO, "iphone8", "1218*.png")) + glob.glob(os.path.join(DEMO, "iphone8", "1219*.png"))):
    s = F.deck_slot(p, "iphone8")
    if s and (not seq or seq[-1] != s):
        seq.append(s)
check("iPhone 8 整場：輪替順序一直是 1→2→3→4", all(b == a % 4 + 1 for a, b in zip(seq, seq[1:])), str(seq))

got = F.deck_slot(os.path.join(LIVE, "iphone8_gold_frame_slot3.png"), "iphone8")
check("第 4 張是金框幫手時，第 3 張浮起來 -> 3（2026-11-08 iPhone 8 卡住）", got == 3, str(got))

for n, want in (("slot1", 1), ("slot1b", 1), ("slot3", 3)):
    got = F.deck_slot(os.path.join(os.path.dirname(LIVE9), "live1111", f"iphone8_timeout_{n}.png"), "iphone8")
    check(f"2026-11-11 整關沒出手的畫面 {n} -> 輪到第 {want} 張", got == want, str(got))

# --- 拉法：角度是畫面角度，往反方向拉（角度由 tactics.choose 決定，不再有輪流角度） ---
for deg in (0, 45, 90, 135, 200, 300):
    (ax, ay), (ex, ey) = F.pull_deg(deg, 750 / 1334)
    got = math.degrees(math.atan2(ey - ay, (ax - ex) * 750 / 1334)) % 360
    check(f"拉法：往 {deg}° 發射", abs((got - deg + 180) % 360 - 180) < 1e-6, f"{got}")

# --- 2026-11-17 改版後「大家的過關怪物」是空的，只剩自己掛的幫手（真實畫面 fixtures/training/live1117） ---
L17 = os.path.join(ROOT, "tools", "fixtures", "training", "live1117")
for n in ("100135", "102819", "105045"):
    it = json.load(open(os.path.join(L17, f"iphone8_helper_empty_{n}.vision.json"), encoding="utf-8"))
    mem = {}
    kinds = [T.helper_step(it, mem)["kind"] for _ in range(3)]
    check(f"{n}：沒有別人的幫手 -> 先等兩次再往下捲（不再等到 10 分鐘超時）", kinds == ["wait", "wait", "swipe"], str(kinds))
    acts = [T.helper_step(it, mem) for _ in range(20)]
    check(f"{n}：沒有任何一步點到自己的幫手", all(a["kind"] != "tap" for a in acts), str([a["why"] for a in acts if a["kind"] == "tap"]))
    check(f"{n}：捲 4 次還是只有自己 -> 停止", acts[-1]["kind"] == "stop", acts[-1]["why"])

# --- 2026-11-18 iPhone 7：冒險分類左緣點不動、進訓練冒險先跳「何謂獎勵關卡」（真實畫面 fixtures/training/live1118） ---
L18 = os.path.join(ROOT, "tools", "fixtures", "training", "live1118")
it = json.load(open(os.path.join(L18, "iphone7_quest_grid.vision.json"), encoding="utf-8"))
check("iPhone 7 冒險分類 -> quest_grid", T.classify(it) == "quest_grid", T.classify(it))
mem = {}
T.step("quest_grid", it, mem)
a = T.step("quest_grid", it, mem)
check("冒險分類：點訓練冒險圖示右半邊（x 在 0.20～0.26，避開 iPhone 7 左緣死區）",
      a["kind"] == "tap" and 0.20 <= a["x"] <= 0.26 and 0.34 <= a["y"] <= 0.40, str(a))
it = json.load(open(os.path.join(L18, "iphone7_bonus_intro.vision.json"), encoding="utf-8"))
check("何謂獎勵關卡說明窗 -> bonus_intro（不是訓練清單）", T.classify(it) == "bonus_intro", T.classify(it))
mem = {}
acts = [T.step("bonus_intro", it, mem) for _ in range(4)]
check("說明窗：點右下「否」", acts[0]["kind"] == "tap" and acts[0]["x"] > 0.6 and acts[0]["y"] > 0.8, str(acts[0]))
check("說明窗：絕不點左邊的「挑戰！」", all(a["kind"] != "tap" or a["x"] > 0.6 for a in acts), str(acts))
check("說明窗：按了 3 次還在 -> 停止", acts[-1]["kind"] == "stop", acts[-1]["why"])
it2 = [i for i in it if i["text"] != "否"]
check("說明窗：找不到「否」 -> 停止、不點", T.step("bonus_intro", it2, {})["kind"] == "stop")

# --- 2026-11-19 B 系列：霸者之塔開辦通知蓋在冒險分類上、改版後的接關窗（真實畫面 fixtures/training/live1119） ---
L19 = os.path.join(ROOT, "tools", "fixtures", "training", "live1119")
it = json.load(open(os.path.join(L19, "iphone8_tower_notice.vision.json"), encoding="utf-8"))
a = T.step(T.classify(it), it, {})
check("霸者之塔出現中通知 -> 按 OK（不點底部主選單、不點「設定」）",
      T.classify(it) == "info_popup" and a["kind"] == "tap" and abs(a["x"] - 0.5) < 0.05 and 0.6 < a["y"] < 0.72, f"{T.classify(it)} {a}")
it = json.load(open(os.path.join(L19, "iphone7_continue_orbs.vision.json"), encoding="utf-8"))
check("改版接關窗「繼續挑戰？寶珠1個」-> danger", T.classify(it) == "danger", T.classify(it))
a = T.step(T.classify(it), it, {"battled": True})
check("戰鬥中跳出接關窗 -> 打輸、不點、關遊戲", a["kind"] == "lost", str(a))
a = T.step(T.classify(it), it, {})
check("沒在戰鬥時看到接關窗 -> 停止、不點", a["kind"] == "stop" and a.get("fatal"), str(a))
import farm_373
check("farm_373 也認得改版接關窗", farm_373.is_continue_or_purchase(it))

_lb = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "training", "live1121", "iphone7_low_battery.vision.json"), encoding="utf-8"))
_a = T.step(T.classify(_lb), _lb, {"tried": [], "acc": {}})
check("iOS 電量不足警告 -> 點「關閉」，不點低耗電模式", T.classify(_lb) == "ios_battery" and _a["kind"] == "tap" and _a["x"] < 0.5 and "關閉" in _a["why"], str(_a))

# --- 2026-11-25 整關 10 分鐘沒出手（fixtures/training/live1125）：橘色條認不出，改看圓牌（2026-12-01，不再盲射） ---
import turn_view as TV  # noqa: E402
L25 = os.path.join(ROOT, "tools", "fixtures", "training", "live1125")
for n, want in (("1125-102624", 1), ("1125-103923", 4), ("1124-094055", 1)):
    png = os.path.join(L25, f"iphone8_timeout_{n}.png")
    got = F.deck_slot(png, "iphone8")
    check(f"{n} 橘色條認不出輪到哪張卡", got is None, str(got))
    check(f"{n} 圓牌認得出輪到第 {want} 張", TV.TurnReader("iphone8").read(png, F.GAME_RECTS["iphone8"], got) == (want, "圓牌"))
png = os.path.join(L25, "iphone8_timeout_1125-101509.png")
check("1125-101509 第 2 張浮起來 -> 橘色條認得出 2；圓牌是 OK、沒看過原位的樣子，但果實欄認得出第 2 張（2026-12-11）",
      F.deck_slot(png, "iphone8") == 2 and TV.TurnReader("iphone8").read(png, F.GAME_RECTS["iphone8"], 2) == (2, "果實欄"))
_fs, TV.fruit_states = TV.fruit_states, lambda a, dev, slots=(1, 2, 3, 4): {k: ("?", 0.0) for k in slots}
check("同一張、果實欄也認不出時（重建：關掉果實欄）：只有這一張、沒看過原位 → 橘色條不算",
      TV.TurnReader("iphone8").read(png, F.GAME_RECTS["iphone8"], 2) == (None, ""))
TV.fruit_states = _fs
check("認不出輪到誰不會拉：沒有盲射的函式", not hasattr(F, "blind_fire") and not hasattr(F, "ANGLES"))

# --- 帳號順序：沒打過 -> 打輸 -> 之前出錯（2026-11-25 出錯的 B03 排最前，連 3 個出錯整台停） ---
import tempfile
_tmp = tempfile.mkdtemp()
_acc = {f"2 羈絆養成/B{i:02d}": {"name": f"B{i:02d}"} for i in (1, 3, 10, 13, 40)}
_led = {"2 羈絆養成/B03": {"status": "failed", "date": "2026-11-25"},
        "2 羈絆養成/B13": {"status": "failed", "date": F.today()},
        "2 羈絆養成/B10": {"status": "lost", "date": "2026-11-24"},
        "2 羈絆養成/B40": {"status": "no_stamina", "date": "2026-11-24"}}
json.dump(_acc, open(os.path.join(_tmp, "a.json"), "w", encoding="utf-8"), ensure_ascii=False)
json.dump(_led, open(os.path.join(_tmp, "l.json"), "w", encoding="utf-8"), ensure_ascii=False)
_old = (F.ACCOUNTS_JSON, F.LEDGER)
F.ACCOUNTS_JSON, F.LEDGER = os.path.join(_tmp, "a.json"), os.path.join(_tmp, "l.json")
_order = [r["name"] for r in F.accounts_todo(False)]
F.ACCOUNTS_JSON, F.LEDGER = _old
check("順序：沒打過 B01、B40（沒體力罐不算出錯）-> 打輸 B10 -> 以前出錯 B03；今天出錯的 B13 不排",
      _order == ["B01", "B40", "B10", "B03"], str(_order))

# --only（2026-12-05，先讓 B43 拿到神殿資格）：只排指定暱稱，其他帳號一個都不放進來
F.ACCOUNTS_JSON, F.LEDGER = os.path.join(_tmp, "a.json"), os.path.join(_tmp, "l.json")
F.ONLY[:] = ["B10"]
_only = [r["name"] for r in F.accounts_todo(False)]
F.ONLY[:] = ["B13"]                      # 今天出錯過：--only 也不會讓它今天再排
_only_today = [r["name"] for r in F.accounts_todo(False)]
F.ONLY[:] = []
F.ACCOUNTS_JSON, F.LEDGER = _old
check("--only B10：只排 B10", _only == ["B10"], str(_only))
check("--only B13：今天出錯過的照樣不排", _only_today == [], str(_only_today))

# 幫手球型（2026-12-05）：選幫手時讀同一列的「貫通／反射」，記在 mem["helper_kind"]，給第 4 顆用
import tactics as TC  # noqa: E402
_m = {}
_a = T.helper_step(fx("iphone8", "121734"), _m)
check("幫手球型：iPhone 8 真實畫面，A20 那一列是反射", _m.get("helper_kind") == "bounce" and "反射" in _a["why"], f"{_m} {_a['why']}")
_real = json.load(open(os.path.join(ROOT, "tools", "fixtures", "real_helper.json"), encoding="utf-8"))
_m = {}
T.helper_step(_real, _m)
check("幫手球型：主手機真實畫面，第一位（階級 804）是反射，不會讀到上面自己掛的貫通", _m.get("helper_kind") == "bounce", str(_m))
_r = [i for i in _real if i["text"] == "階級：804"][0]
_nok = [i for i in _real if i["text"] not in ("反射", "貫通")]
check("幫手球型：那一列讀不到球型字就當不知道", T.helper_kind(_nok, _r) == "", T.helper_kind(_nok, _r))
_two = _real + [dict(_r, text="貫通", x=0.3, y=_r["y"] + 0.05)]
check("幫手球型：同一列讀到兩種就當不知道", T.helper_kind(_two, _r) == "", T.helper_kind(_two, _r))
_st = {"ball_types": {"B43": {"kinds": ["pierce", "bounce", "", ""]}}}
check("ball_kind：第 4 顆沒寫球型才用幫手的", TC.ball_kind(_st, 4, "2 羈絆養成/B43 (1)", "bounce")[0] == "bounce")
check("ball_kind：第 1～3 顆不用幫手的", TC.ball_kind(_st, 3, "2 羈絆養成/B43 (1)", "pierce")[0] == "")
_st4 = {"ball_types": {"B43": {"kinds": ["", "", "", "pierce"]}}}
check("ball_kind：第 4 顆有寫就照寫的（不被幫手蓋掉）", TC.ball_kind(_st4, 4, "2 羈絆養成/B43 (1)", "bounce")[0] == "pierce")
check("ball_kind：沒讀到幫手球型照舊是不知道", TC.ball_kind({}, 4, "", "")[0] == "")
# 2026-12-05 關卡指定隊伍時，球型用「帳號/隊伍」那筆，不用只寫帳號的舊隊伍
import json as _json
_lib = dict(_json.load(open(os.path.join(ROOT, "stages", "lib_notrap.json"))), team="隊伍3")   # 關卡檔目前的 team 會換（A28 隊伍3／A01 隊伍1），這裡固定
_A28 = "1 羈絆主力/A28 (010160767)"
check("ball_kind：lib_notrap 指定隊伍 3，A28 第 1 顆是反射", TC.ball_kind(_lib, 1, _A28)[0] == "bounce")
check("ball_kind：lib_notrap 指定隊伍 3，能力當成沒有", TC.ball_kind(_lib, 3, _A28)[1] == ())
_A01 = "1 羈絆主力/A01 (418615927)"
check("ball_kind：A01 指定隊伍 1 是全反射", [TC.ball_kind(dict(_lib, team="隊伍1"), n, _A01)[0] for n in (1, 2, 3)] == ["bounce"] * 3)
check("ball_kind：A01 指定隊伍 2 是全貫通", [TC.ball_kind(dict(_lib, team="隊伍2"), n, _A01)[0] for n in (1, 2, 3)] == ["pierce"] * 3)
_nt = dict(_lib); _nt.pop("team")
check("ball_kind：沒指定隊伍照舊用 A28 那筆（第 1 顆貫通）", TC.ball_kind(_nt, 1, _A28)[0] == "pierce")
_ot = dict(_lib, team="隊伍2")
check("ball_kind：指定的隊伍沒有球型紀錄就是不知道（不退回舊的 A28）", TC.ball_kind(_ot, 1, _A28) == ("", ()))

print(f"\n{'ALL TESTS PASSED' if not FAILS else str(len(FAILS)) + ' FAILED'}")
sys.exit(1 if FAILS else 0)
