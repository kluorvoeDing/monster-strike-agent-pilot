"""活動冒險（farm_event.py／event_screens.py）：用真實畫面離線重播。

- tools/fixtures/event/：2026-11-29 iPhone 8 小帳 A01 錄（jb_capture.py，已是遊戲座標），進到「選擇隊伍」為止，沒有出擊。
- 戰鬥／過關／結算：活動關卡還沒有真實畫面，借用訓練冒險示範的 iPhone 8 畫面（tools/fixtures/training/demo，同一套遊戲介面）。
- EXTRA CHANCE：借用追憶書庫的真實畫面（tools/fixtures/library/46_extra_chance.json）。
- 接關窗：借用訓練冒險的真實畫面（tools/fixtures/training/live1119）。
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.pop("MS_DECLINE_RESUME", None)   # 預設（接回）的案例不受外層環境影響；opt-in 案例自己設
import tempfile as _tf  # noqa: E402
os.environ.setdefault("MS_SHOTS_DIR", _tf.mkdtemp(prefix="ms_shots_"))   # 不寫進真正的 shots.jsonl／runs.jsonl
import event_screens as E  # noqa: E402
import farm_event as FE  # noqa: E402
import farm_training as F  # noqa: E402
from ms.battle import loop as BL  # noqa: E402   單人主迴圈本體（2026-12-07 從 farm_training 搬出）：patch 要打在這裡才生效

import tempfile  # noqa: E402
FE.LEDGER = os.path.join(tempfile.mkdtemp(), "event_ledger.json")   # 不寫正式帳本
FE.log = lambda msg: None                                            # 不寫正式 event.log
_TMP = tempfile.mkdtemp()
FE.STATUS = os.path.join(_TMP, "event_status.json")                  # 不寫正式狀態檔（2026-11-29：實測進行中跑了這支測試，
FE.BOARD_DIR = os.path.join(_TMP, "boards")                          #  把正在等決定的狀態蓋掉，指揮艙看不到候選路線）
FE.semi_decision_file = lambda dev_name: os.path.join(_TMP, f"semi_decision_{dev_name}.json")
FE.STOPFILE, FE.PAUSEFILE = os.path.join(_TMP, "event.stop"), os.path.join(_TMP, "event.pause")   # 不讀正式的停止／暫停檔（指揮艙按停止留下的 event.stop 會讓 play_plan 直接「已停止」）
EV = os.path.join(ROOT, "tools", "fixtures", "event")
DEMO = os.path.join(ROOT, "tools", "fixtures", "training", "demo", "iphone8")
FAILS = []
ROA, MAOU = E.STAGES["roa"], E.STAGES["maou"]


def check(name, cond, detail=""):
    print(("ok  " if cond else "FAIL"), name, detail)
    if not cond:
        FAILS.append(name)


def ev(n):
    return json.load(open(os.path.join(EV, f"{n}.json"), encoding="utf-8"))


def demo(n):
    return json.load(open(os.path.join(DEMO, f"{n}.vision.json"), encoding="utf-8"))   # iPhone 8 整個畫面＝遊戲座標


def M(tgt, **kw):
    return {"tried": [], "acc": {"target": tgt}, **kw}


def act(items, mem, twice=True):
    sc = E.classify(items)
    a = E.step(sc, items, mem)
    if twice and a["kind"] == "wait" and "停穩" in a["why"]:
        a = E.step(sc, items, mem)
    return sc, a


def near(a, x, y, tol=0.03):
    return a["kind"] == "tap" and abs(a["x"] - x) < tol and abs(a["y"] - y) < tol


ALL_TAPS = []


def rec(a):
    if a["kind"] == "tap":
        ALL_TAPS.append(a)
    return a


# ---------- 羅亞的劍術訓練：主選單 → 出擊 ----------
m = M(ROA)
sc, a = act(ev("01_boot"), m)
check("登入公告 -> OK", sc == "info_popup" and near(rec(a), 0.50, 0.865), f"{sc} {a}")
sc, a = act(ev("02"), m)
check("主選單 -> 冒險", sc == "home" and near(rec(a), 0.50, 0.818), f"{sc} {a}")
sc, a = act(ev("03_after_adv"), m)
check("「絕級淘汰賽出現中」通知 -> OK（不點「設定」）", sc == "info_popup" and near(rec(a), 0.50, 0.669), f"{sc} {a}")
it = ev("04_adv_menu")
check("冒險分類第一眼先等", E.step(E.classify(it), it, M(ROA))["kind"] == "wait")
sc, a = act(it, m)
check("冒險分類 -> 活動冒險圖示（字的上方）", sc == "quest_grid" and near(rec(a), 0.20, 0.528), f"{sc} {a}")
sc, a = act(ev("05_event_list"), m)
check("清單看不到羅亞 -> 往下捲（起點 ≤ 0.80）", sc == "event_list" and a["kind"] == "swipe" and a["from"][1] <= 0.80
      and a["to"][1] < a["from"][1], f"{sc} {a}")
sc, a = act(ev("06_list_scrolled"), m)
check("捲下來看到「羅亞的劍術訓練」-> 點橫幅", sc == "event_list" and near(rec(a), 0.40, 0.618), f"{sc} {a}")
sc, a = act(ev("07_roa_open"), m)
check("展開後 -> 點「究極」列（不點右邊詳情）", sc == "event_list" and near(rec(a), 0.40, 0.491) and "究極" in a["why"], f"{sc} {a}")
sc, a = act(ev("08_roa_kyuukyoku"), m)
check("選擇遊玩類型 -> 單人", sc == "play_type" and near(rec(a), 0.27, 0.591), f"{sc} {a}")
sc, a = act(ev("09_helper"), M(ROA))
check("點單人後的過場（標題還是選擇遊玩類型、沒有單人鈕）-> 等", sc == "play_type" and a["kind"] == "wait", f"{sc} {a}")
sc, a = act(ev("10_helper"), m)
check("選擇幫手 -> 大家的過關怪物第一位（不是自己掛的 A01）", sc == "helper" and near(rec(a), 0.45, 0.805), f"{sc} {a}")
sc, a = act(ev("11_team"), m)
check("選擇隊伍（標題 -羅亞的劍術訓練- 究極）-> 出擊", sc == "team" and near(rec(a), 0.50, 0.812)
      and a["why"].startswith("選擇隊伍：出擊"), f"{sc} {a}")
sc, a = act(ev("14_back3"), M(ROA))
check("從選擇遊玩類型返回（清單還展開著）-> 直接點究極，不再點橫幅", sc == "event_list" and near(a, 0.40, 0.491), f"{sc} {a}")

# ---------- 2026-11-29 實測：橫幅右上標語輪播（徽章5倍／運氣＋99／持有時間UP），清單一直「等停穩」 ----------
live = json.load(open(os.path.join(EV, "live1129", "list_rotating_tag.json"), encoding="utf-8"))
mm = M(ROA)
a1 = E.step(E.classify(ev("05_event_list")), ev("05_event_list"), mm)
a2 = E.step(E.classify(live), live, mm)
check("同一個捲動位置、只有右上標語換了 -> 算停穩，往下捲找羅亞", a1["kind"] == "wait" and a2["kind"] == "swipe", f"{a1} {a2}")

# ---------- 魔王 巴迪岡迪 ----------
m = M(MAOU)
sc, a = act(ev("05_event_list"), m)
check("巴迪岡迪：清單上看得到 -> 點橫幅（找「巴迪岡迪」，不靠兩個字的「魔王」）", near(rec(a), 0.40, 0.799), f"{sc} {a}")
sc, a = act(ev("16_event_list2"), M(MAOU))
check("巴迪岡迪（清單捲過的位置）-> 點橫幅", near(rec(a), 0.40, 0.484), f"{sc} {a}")
sc, a = act(ev("17_maou_open"), m)
check("巴迪岡迪展開（標題被讀成「一：」）-> 點究極", sc == "event_list" and near(rec(a), 0.40, 0.491), f"{sc} {a}")
sc, a = act(ev("18_maou_playtype"), m)
check("巴迪岡迪：單人", sc == "play_type" and near(rec(a), 0.27, 0.591), f"{sc} {a}")
sc, a = act(ev("19_maou_helper"), m)
check("巴迪岡迪：幫手第一位", sc == "helper" and near(rec(a), 0.45, 0.805), f"{sc} {a}")
sc, a = act(ev("20_maou_team"), m)
check("巴迪岡迪：選擇隊伍（標題 -魔王-）-> 出擊", sc == "team" and near(rec(a), 0.50, 0.812), f"{sc} {a}")

# ---------- 走錯關卡：不出擊 ----------
mm = M(MAOU)
first = [act(ev("07_roa_open"), mm, twice=False)[1] for _ in range(E.WRONG_OPEN_LOOKS)]      # 第一張等停穩，之後再多看幾張才返回
check("展開的不是目標：先多看幾張", all(x["kind"] == "wait" for x in first), f"{first}")
sc, a = act(ev("07_roa_open"), mm)
check("要打巴迪岡迪但展開的是羅亞 -> 返回（不點究極）", near(a, *E.BACK_XY) and "不是目標" in a["why"], f"{sc} {a}")
for page, n in (("helper", "10_helper"), ("team", "11_team")):
    mm = M(MAOU)
    acts = [E.step(E.classify(ev(n)), ev(n), mm) for _ in range(5)]
    check(f"要打巴迪岡迪但{page}頁是羅亞 -> 先等、再停止，不點", all(x["kind"] in ("wait", "stop") for x in acts)
          and acts[-1]["kind"] == "stop", str(acts[-1]))
mm = M(ROA)
acts = [E.step(E.classify(ev("20_maou_team")), ev("20_maou_team"), mm) for _ in range(5)]
check("要打羅亞但隊伍頁是魔王 -> 不出擊", all(x["kind"] != "tap" for x in acts), str(acts[-1]))

# ---------- 清單找不到目標：有限次數捲動後停止 ----------
fake = {**ROA, "list_kw": ("不存在的關卡名",), "name": "不存在"}
mm = M(fake)
it = ev("06_list_scrolled")
acts = [E.step("event_list", it, mm) for _ in range(40)]
kinds = [x["kind"] for x in acts]
check("找不到關卡：捲動有上限，最後停止", "stop" in kinds and kinds.count("swipe") == E.SCROLL_DOWN_MAX + E.SCROLL_UP_MAX,
      f"swipe={kinds.count('swipe')} last={acts[-1]}")
check("找不到關卡：只捲動、不點任何東西", "tap" not in kinds)

# ---------- 關卡詳情彈窗（誤點到時）：只按 OK ----------
for n in ("21_maou_detail", "22_maou_gimmick", "29_roa_detail", "30_roa_gimmick"):
    sc, a = act(ev(n), M(ROA))
    check(f"關卡／陷阱詳情（{n}）-> OK", sc == "stage_detail" and near(rec(a), 0.50, 0.868), f"{sc} {a}")

# ---------- 清單上的禁點區 ----------
LIST_TAPS = [t for t in ALL_TAPS if t["why"].startswith("活動冒險")]
check("活動冒險清單上的點擊都不在 y > 0.86 的禮包／商店區", LIST_TAPS and all(t["y"] <= E.LIST_Y1 for t in LIST_TAPS),
      str([t for t in LIST_TAPS if t["y"] > E.LIST_Y1]))
check("所有導航點擊都不點右邊「詳情」（x > 0.75）", all(t["x"] <= 0.75 for t in ALL_TAPS))

# ---------- 戰鬥、過關、結算（訓練冒險的 iPhone 8 真實畫面） ----------
m = M(ROA, sortie=True)
sc, a = act(demo("121757"), m)
check("戰鬥畫面 -> 發射", sc == "battle" and a["kind"] == "shoot", f"{sc} {a}")
sc, a = act(demo("121902"), m)
check("STAGE CLEAR -> 等、記過關", sc == "clear" and a["kind"] == "wait" and m.get("cleared"), f"{sc} {a}")
sc, a = act(demo("121912"), m)
check("結算 -> 點", sc == "result" and a["kind"] == "tap", f"{sc} {a}")
for n, label in (("16_event_list2", "活動冒險清單"), ("33_home", "主選單"), ("11_team", "選擇隊伍")):
    sc, a = act(ev(n), dict(m))
    check(f"過關後回到{label} -> 這場算完成", a["kind"] == "done", f"{sc} {a}")
it = demo("121719")
sc, a = act(it, dict(m))
check("過關後停在其他選單頁 -> 點 OK 或底部主選單（不亂點）", sc == "menu_other" and a["kind"] == "tap"
      and (a["y"] > 0.9 or "OK" in a["why"]), f"{sc} {a}")
sc, a = act(ev("33_home"), M(ROA, battled=True))
check("戰鬥後直接回主選單、沒看到過關 -> 停止", a["kind"] == "stop", f"{sc} {a}")

# ---------- 危險畫面 ----------
it = json.load(open(os.path.join(ROOT, "tools", "fixtures", "training", "live1119", "iphone7_continue_orbs.vision.json"), encoding="utf-8"))
sc, a = act(it, M(ROA, battled=True))
check("戰鬥中跳出接關窗 -> 打輸、不點", sc == "danger" and a["kind"] == "lost", f"{sc} {a}")
sc, a = act(it, M(ROA))
check("選單中看到接關／寶珠 -> 停止、不點", a["kind"] == "stop" and a.get("fatal"), f"{sc} {a}")
it = json.load(open(os.path.join(ROOT, "tools", "fixtures", "library", "46_extra_chance.json"), encoding="utf-8"))
sc, a = act(it, M(ROA, cleared=True))
check("EXTRA CHANCE -> 放棄（不點挑戰）", sc == "extra_chance" and near(a, 0.69, 0.60) and "放棄" in a["why"], f"{sc} {a}")
it2 = [i for i in it if i["text"] != "放棄"]
# 2026-12-08 起找不到「放棄」先等幾張（動畫中／連線中），超過上限才停；全程不點（原本是第一張就停）
_m = M(ROA)
_acts = [E.step("extra_chance", it2, _m) for _ in range(getattr(E, "EXTRA_WAIT_MAX", 0) + 1)]
check("EXTRA CHANCE 找不到放棄 -> 等幾張後停止、全程不點",
      _acts[-1]["kind"] == "stop" and not any(a["kind"] == "tap" for a in _acts), [a["kind"] for a in _acts])

# ---------- EXTRA CHANCE 真實畫面（2026-12-08 iPhone 7 書庫 lib_dw 過關後；tools/fixtures/extra_chance_1208）----------
# 「放棄」被讀成「放莱」(0.685, 0.641)、下方疊「連線中」；左鈕「挑戰」(0.312, 0.642)。原本第一張就停（沒點）。
XC = os.path.join(ROOT, "tools", "fixtures", "extra_chance_1208")
xc = json.load(open(os.path.join(XC, "02_extra_chance_connecting.json"), encoding="utf-8"))
CHALLENGE_X = 0.312


def not_challenge(a):
    return a["kind"] != "tap" or abs(a["x"] - CHALLENGE_X) > 0.2


check("EXTRA CHANCE 1208（真實）-> 判成 extra_chance", E.classify(xc) == "extra_chance", E.classify(xc))
gb = getattr(E, "give_up_button", lambda _: None)(xc)
check("EXTRA CHANCE 1208（真實）-> 認得出讀壞的「放莱」是放棄鈕",
      bool(gb) and abs(gb["x"] - 0.685) < 0.01 and abs(gb["y"] - 0.641) < 0.01, gb)
sc, a = act(xc, M(ROA, cleared=True))
check("EXTRA CHANCE 1208（真實，疊連線中）-> 先等、不點", sc == "extra_chance" and a["kind"] == "wait" and "連線中" in a["why"], f"{sc} {a}")
# 「連線中」持續不消失：2026-12-08 iPhone 7 同一關兩次實機（10:57、13:17）都疊著連線中約 15 秒（8 張）不消失，
# 原本「連線中一律不點、等到上限就停」兩次都停在這裡。改成：先等 EXTRA_BUSY_WAIT 張，之後只要 give_up_button
# 明確讀到右邊的「放棄」就照點（why 註明），點了還在沿用 EXTRA_TAP_MAX 後停；讀不到就維持等到上限停、不盲點。
_m = M(ROA, cleared=True)
_bw, _tm = getattr(E, "EXTRA_BUSY_WAIT", 99), E.EXTRA_TAP_MAX
_acts = [E.step("extra_chance", xc, _m) for _ in range(3 + _tm + 1)]
_taps = [a for a in _acts if a["kind"] == "tap"]
check("EXTRA CHANCE 1208（真實）一直連線中、讀得到放棄 -> 等 3 張後點放棄、點了還在 3 次後停",
      [a["kind"] for a in _acts] == ["wait"] * 3 + ["tap"] * _tm + ["stop"] and _bw == 3
      and all(near(a, 0.685, 0.641, 0.02) and a["x"] > 0.55 and not_challenge(a)
              and "連線中持續，仍按放棄" in a["why"] for a in _taps),
      [(a["kind"], a.get("x"), a["why"]) for a in _acts])
# 13:17 第二次的真實停止畫面：右鈕被讀成「从葉」(0.687, 0.642)，左鈕「挑戰」(0.311, 0.642)。
# 第二條規則：右邊同列 2 個字、第 2 字是棄／葉／莱、和「挑戰」左右對稱（0.311 + 0.687 ≈ 1）-> 認得出是放棄鈕
xc3 = json.load(open(os.path.join(XC, "03_extra_chance_connecting_persist.json"), encoding="utf-8"))
gb3 = E.give_up_button(xc3)
check("EXTRA CHANCE 1317（真實）-> 判成 extra_chance、右鈕「从葉」認得出是放棄鈕（回傳 OCR 到的那一項）",
      E.classify(xc3) == "extra_chance" and bool(gb3) and gb3["text"] == "从葉"
      and abs(gb3["x"] - 0.687) < 0.01 and abs(gb3["y"] - 0.642) < 0.01, gb3)
_m = M(ROA, cleared=True)
_acts = [E.step("extra_chance", xc3, _m) for _ in range(3 + _tm + 1)]
_taps = [a for a in _acts if a["kind"] == "tap"]
check("EXTRA CHANCE 1317（真實，从葉）一直連線中 -> 等 3 張後點右鈕、點了還在 3 次後停",
      [a["kind"] for a in _acts] == ["wait"] * 3 + ["tap"] * _tm + ["stop"]
      and all(near(a, 0.687, 0.642, 0.01) and a["x"] > 0.55 and not_challenge(a)
              and "連線中持續，仍按放棄" in a["why"] for a in _taps),
      [(a["kind"], a.get("x"), a["why"]) for a in _acts])
# 讀得到／讀不到交錯（同樣疊連線中）：任何一張點擊都只落在 OCR 到的右鈕，讀不到的那張絕不點
# 手動重建：xc3 拿掉「从葉」（保留連線中）當讀不到的那張
xc3_none = [i for i in xc3 if i["text"] != "从葉"]
check("EXTRA CHANCE 1317 拿掉从葉（手動重建）-> 讀不到放棄", E.give_up_button(xc3_none) is None, E.give_up_button(xc3_none))
_m = M(ROA, cleared=True)
_acts = [E.step("extra_chance", f, _m) for f in [xc3_none, xc, xc3_none, xc, xc3_none, xc, xc3_none, xc, xc3_none, xc]]
check("EXTRA CHANCE 連線中、放棄鈕時有時無 -> 只在讀到的那張點右鈕、最後停",
      all(a["kind"] != "tap" for a in _acts[0::2])
      and all(near(a, 0.685, 0.641, 0.02) and not_challenge(a) for a in _acts if a["kind"] == "tap")
      and any(a["kind"] == "stop" for a in _acts), [a["kind"] for a in _acts])
# 手動重建：拿掉「連線中」那一項（同一張真實畫面，模擬連線框消失後的下一張；按鈕位置不變）
xc_ok = [i for i in xc if "連線中" not in i["text"]]
sc, a = act(xc_ok, M(ROA, cleared=True))
check("EXTRA CHANCE 1208（拿掉連線中，手動重建）-> 點右鈕「放棄」",
      sc == "extra_chance" and near(a, 0.685, 0.641, 0.02) and "放棄" in a["why"], f"{sc} {a}")
check("EXTRA CHANCE 1208 -> 絕不點左鈕「挑戰」", not_challenge(a) and (a["kind"] != "tap" or a["x"] > 0.55), a)
# 先連線中、再出現按鈕：等完照樣點放棄（等的次數不算進點擊次數）
_m = M(ROA, cleared=True)
_a1, _a2 = E.step("extra_chance", xc, _m), E.step("extra_chance", xc_ok, _m)
check("EXTRA CHANCE 1208 連線中 -> 連線框消失 -> 點放棄", _a1["kind"] == "wait" and near(_a2, 0.685, 0.641, 0.02), f"{_a1} {_a2}")
# 按了還在：點 3 次後停
_m = M(ROA, cleared=True)
_acts = [E.step("extra_chance", xc_ok, _m) for _ in range(4)]
check("EXTRA CHANCE 1208 點了放棄還在 -> 3 次後停",
      [a["kind"] for a in _acts] == ["tap", "tap", "tap", "stop"] and all(not_challenge(a) for a in _acts), [a["kind"] for a in _acts])
# 負面：右鈕整個沒讀到 -> 等到上限就停、不點
_noright = [i for i in xc_ok if i["text"] != "放莱"]
_m = M(ROA, cleared=True)
_acts = [E.step("extra_chance", _noright, _m) for _ in range(getattr(E, "EXTRA_WAIT_MAX", 0) + 1)]
check("EXTRA CHANCE 1208 右鈕沒讀到 -> 等到上限停、不點",
      _acts[-1]["kind"] == "stop" and not any(a["kind"] == "tap" for a in _acts), [a["kind"] for a in _acts])
# 負面：只剩「挑戰」、或「放X」在左半邊／和「挑戰」不同列、或「挑戰」沒讀到 -> 都不算放棄鈕
_bad = {
    "只有挑戰": _noright,
    "放X 在左半邊": [i for i in _noright] + [dict(text="放莱", x=0.30, y=0.641)],
    "放X 和挑戰不同列": [i for i in _noright] + [dict(text="放莱", x=0.685, y=0.70)],
    "挑戰沒讀到": [i for i in xc_ok if i["text"] != "挑戰"],
    "右鈕讀成三個字": [i for i in _noright] + [dict(text="放莱了", x=0.685, y=0.641)],
    "右鈕讀成挑戰": [i for i in _noright] + [dict(text="挑戰", x=0.685, y=0.641)],
}
for _k, _it in _bad.items():
    _b = getattr(E, "give_up_button", lambda _: "missing")(_it)
    _a = E.step("extra_chance", _it, M(ROA, cleared=True))
    check(f"EXTRA CHANCE 負面（{_k}）-> 不認成放棄、不點", _b is None and _a["kind"] != "tap", f"{_b} {_a}")
# 「挑戰」在右、「放棄」在左（左右顛倒，沒看過的版面）-> 不點
_swap = [dict(i, x=1 - i["x"]) if i["text"] in ("挑戰", "放莱") else i for i in xc_ok]
_a = E.step("extra_chance", _swap, M(ROA, cleared=True))
check("EXTRA CHANCE 左右顛倒 -> 不點", _a["kind"] != "tap", _a)
# 負面（第二條「2 字＋第 2 字棄／葉／莱＋對稱」規則）：底圖用 xc3 拿掉「从葉」（手動重建，挑戰 (0.311, 0.642) 與連線中都還在），
# 每項只加一個假的右鈕，所以失敗時看得出是哪一個條件沒擋住
_R = dict(x=0.687, y=0.642)
_bad2 = {
    "右邊 3 個字": xc3_none + [dict(_R, text="从葉了")],
    "2 字但第 2 字不在集合（从業）": xc3_none + [dict(_R, text="从業")],
    "2 字但第 2 字不在集合（取消）": xc3_none + [dict(_R, text="取消")],
    "位置不對稱（x 0.60）": xc3_none + [dict(_R, text="从葉", x=0.60)],
    "从葉在左半邊": xc3_none + [dict(_R, text="从葉", x=0.30)],
    "从葉和挑戰不同列": xc3_none + [dict(_R, text="从葉", y=0.70)],
    "挑戰沒讀到": [i for i in xc3 if i["text"] != "挑戰"],
    "挑戰出現在右邊": [i for i in xc3 if i["text"] != "挑戰"] + [dict(_R, text="挑戰", x=0.80)],
    "左右顛倒（从葉在左、挑戰在右）": [dict(i, x=1 - i["x"]) if i["text"] in ("挑戰", "从葉") else i for i in xc3],
    "右邊同列兩個候選": xc3 + [dict(_R, text="从莱", x=0.70)],
}
for _k, _it in _bad2.items():
    _b = E.give_up_button(_it)
    _m = M(ROA, cleared=True)
    _acts = [E.step("extra_chance", _it, _m) for _ in range(E.EXTRA_WAIT_MAX + 1)]
    check(f"EXTRA CHANCE 負面 2（{_k}）-> 不認成放棄、等到上限停、全程不點",
          _b is None and _acts[-1]["kind"] == "stop" and not any(a["kind"] == "tap" for a in _acts), f"{_b} {[a['kind'] for a in _acts]}")
# 正面對照：同一張底圖加回對稱位置的「从葉」-> 認得出（確認上面的負面不是底圖本身就壞了）
_ok2 = E.give_up_button(xc3_none + [dict(_R, text="从葉")])
check("EXTRA CHANCE 正面對照（xc3 底圖＋對稱从葉）-> 認得出", bool(_ok2) and _ok2["text"] == "从葉", _ok2)
# 前一張「超級稀有」動畫：不是 EXTRA CHANCE；有點的話不能落在「挑戰」上
xa = json.load(open(os.path.join(XC, "01_super_rare_anim.json"), encoding="utf-8"))
sc, a = act(xa, M(ROA, cleared=True, battled=True))
check("超級稀有動畫（真實）-> 不是 extra_chance、不點挑戰", sc != "extra_chance" and not_challenge(a), f"{sc} {a}")

# ---------- EXTRA CHANCE 上疊連線錯誤〔重試〕〔放棄〕（手動重建）----------
# 手動重建：xc3（真實 1317 畫面）再加連線錯誤三項：「發生連線錯誤」、「重試」(0.224, 0.63)、「放棄」(0.774, 0.63)。
# 連線錯誤是 EXTRA CHANCE 的「連線中」失敗跳出來的，蓋在最上層：PITFALLS §4 只點「重試」、絕不點「放棄」。
# 原本 E.classify 先判 extra_chance，等 3 張後點 (0.774, 0.63)＝連線錯誤的「放棄」（y=0.613 時改點底下的「从葉」）。
# 判斷要和基底分類一樣是 conn_error；全程沒有任何 x>0.5 的點擊，只點「重試」，照既有上限 CONN_RETRY_MAX 次後停。
from ms.screens import common as _SC  # noqa: E402


def conn_over(base, y=0.63, busy=True):
    b = [i for i in base if busy or "連線中" not in i["text"]]
    return b + [dict(text="發生連線錯誤", x=0.5, y=0.45), dict(text="重試", x=0.224, y=y), dict(text="放棄", x=0.774, y=y)]


for _k, _it in {"疊連線中": conn_over(xc3), "沒有連線中": conn_over(xc3, busy=False), "按鈕列 y=0.613": conn_over(xc3, y=0.613)}.items():
    _sc = E.classify(_it)
    _m = M(ROA, cleared=True)
    _acts = []
    for _ in range(_SC.CONN_RETRY_MAX + 2):
        _m["conn_retry_t"] = 0          # 模擬每張之間已隔 CONN_RETRY_GAP 秒，才碰得到重試上限
        _acts.append(E.step(_sc, _it, _m))
    _taps = [a for a in _acts if a["kind"] == "tap"]
    check(f"EXTRA CHANCE 疊連線錯誤（{_k}，手動重建）-> 判成 conn_error、只點重試、{_SC.CONN_RETRY_MAX} 次後停、全程不點右半邊",
          _sc == "conn_error" and len(_taps) == _SC.CONN_RETRY_MAX and _acts[_SC.CONN_RETRY_MAX]["kind"] == "stop"
          and all(near(a, 0.224, _it[-2]["y"], 0.01) and "重試" in a["why"] for a in _taps)
          and not any(a["kind"] == "tap" and a["x"] > 0.5 for a in _acts),
          f"{_sc} {[(a['kind'], a.get('x')) for a in _acts]}")
# 其他基底分類疊上 EXTRA CHANCE（手動重建：真實彈窗畫面＋xc3 狀態列以外的字）：原本都被判成 extra_chance、
# 點 (0.687, 0.642)，在這些視窗上會點到「出售」（怪物箱滿，紅線 1）、「允許一次」（iOS 定位）或 iOS 主畫面的 App。
# 要照基底分類：怪物箱滿／空隊伍只停、iOS 主畫面只等、定位只點「不允許」，全程不點右半邊。
_FXD = os.path.join(ROOT, "tools", "fixtures")
_xc_body = [i for i in xc3 if i["y"] > 0.03]
for _base, _rel in [("box_full", "coop/iphone7_box_full.vision.json"),
                    ("box_full", "coop/ipad_box_full.vision.json"),
                    ("empty_team", "bond/live1203/iphone8_empty_team.vision.json"),
                    ("ios_home", "bond/ios_home/main16pm_springboard.vision.json"),
                    ("location_prompt", "bond/20261104-224806/iphone8/070.json")]:
    _d = json.load(open(os.path.join(_FXD, _rel), encoding="utf-8"))
    _it = (_d.get("items") if isinstance(_d, dict) else _d) + _xc_body
    _sc = E.classify(_it)
    _m = M(ROA, cleared=True, battled=True)
    _acts = [E.step(_sc, _it, _m) for _ in range(4)]
    check(f"EXTRA CHANCE 疊 {_base}（{os.path.basename(_rel)}，手動重建）-> 照 {_base} 處理、不點右半邊",
          _sc == _base and not any(a["kind"] == "tap" and a["x"] > 0.5 for a in _acts)
          and not any(near(a, 0.687, 0.642, 0.05) for a in _acts)
          and all("不允許" in a["why"] for a in _acts if a["kind"] == "tap" and _base == "location_prompt"),
          f"{_sc} {[(a['kind'], a.get('x'), a.get('y')) for a in _acts]}")

# ---------- 整場串起來：play_stage + 假裝置（真實畫面依序播放） ----------
class FakeDev:
    name, can_switch, cheap_look, settle = "iphone8", False, True, 0.0

    def __init__(self, frames):
        self.frames, self.i, self.taps, self.drags, self.last_png = frames, 0, [], [], ""

    def look(self):
        it = self.frames[min(self.i, len(self.frames) - 1)]
        self.i += 1
        return it

    def keep(self, tag):
        return ""

    def tap(self, x, y, why):
        self.taps.append((round(x, 3), round(y, 3), why))

    def drag(self, a, b, ms, why):
        self.drags.append((a, b, why))

    def aspect(self):
        return 750 / 1334


class NoPacer:
    def __init__(self, *a, **k):
        pass

    def looked(self, key):
        pass

    def tapped(self, why, key):
        return 0.0


F.R.Pacer = NoPacer
F.EYES_DIR = BL.EYES_DIR = os.path.join(_TMP, "eyes")         # 測試不寫進真的「打到一半」紀錄
F.time.sleep = lambda s: None
F.deck_slot = BL.deck_slot = lambda png, name: None        # 假裝置沒有截圖：認不出輪到誰，一發都不會拉（2026-12-01 起沒有盲射）
import shot_log  # noqa: E402
shot_log.DIR = tempfile.mkdtemp()           # 測試不寫進真的紀錄
frames = [ev("02"), ev("04_adv_menu"), ev("04_adv_menu"), ev("06_list_scrolled"), ev("06_list_scrolled"),
          ev("07_roa_open"), ev("07_roa_open"), ev("08_roa_kyuukyoku"), ev("10_helper"), ev("11_team"),
          demo("121757"), demo("121902"), demo("121912"), ev("16_event_list2")]
dev = FakeDev(frames)
logs = []
r = F.play_stage(dev, {"target": ROA}, "", screens=E, timeout_s=900, stopped_fn=lambda: False, log_fn=logs.append)
whys = [t[2] for t in dev.taps]
check("整場重播：打完回清單 -> done", r == "done", r)
check("整場重播：依序點 冒險→活動冒險→羅亞→究極→單人→幫手→出擊→結算",
      [w.split("：")[0] for w in whys] == ["主選單", "冒險分類", "活動冒險", "活動冒險", "選擇遊玩類型", "選擇幫手", "選擇隊伍", "結算"],
      str(whys))
check("整場重播：認不出輪到誰 -> 一發都不盲射", dev.drags == [], str(dev.drags))
check("整場重播：日誌寫到活動冒險（不是 training.log）", any("打完" in l for l in logs), str(logs))

# ---------- 連續多場（--count 2）：第二場從第一場結束的主選單接著打，場數累加 ----------
one = [ev("02"), ev("04_adv_menu"), ev("04_adv_menu"), ev("06_list_scrolled"), ev("06_list_scrolled"),
       ev("07_roa_open"), ev("07_roa_open"), ev("08_roa_kyuukyoku"), ev("10_helper"), ev("11_team"),
       demo("121757"), demo("121902"), demo("121912"), ev("33_home")]
dev = FakeDev(one + one)
res = FE.play_plan(dev, [("roa", 2)], "測試帳號", "")
whys = [t[2].split("：")[0] for t in dev.taps]
check("連續 2 場：回傳 (2, 2)", res == (2, 2), str(res))
check("連續 2 場：兩輪 冒險→…→出擊→結算", whys == ["主選單", "冒險分類", "活動冒險", "活動冒險", "選擇遊玩類型",
                                            "選擇幫手", "選擇隊伍", "結算"] * 2, str(whys))
check("連續 2 場：帳本 clears = 2", json.load(open(FE.LEDGER, encoding="utf-8"))["測試帳號"]["roa"]["clears"] == 2)

# ---------- 中斷的關卡：不管上次怎麼停的都接回（按「是」），絕不按「不重開」 ----------
FE.mark_status("1 羈絆主力/A01", "lost", "打輸了")
check("打輸記進帳本 -> 下次算有風險", FE.last_risky("1 羈絆主力/A01"))
FE.mark_status("1 羈絆主力/A01", "ok")
check("之後打完 -> 不再有風險", not FE.last_risky("1 羈絆主力/A01"))
it = json.load(open(os.path.join(ROOT, "tools", "fixtures", "training", "live1108", "iphone8_resume_quest.vision.json"), encoding="utf-8"))
sc, a = act(it, M(ROA, resume_risk=True))
check("上次打輸或出錯：要重開中斷的冒險嗎 -> 也按「是」接回", sc == "resume_quest" and a["kind"] == "tap" and "（是）" in a["why"], f"{sc} {a}")
it2 = json.load(open(os.path.join(ROOT, "tools", "fixtures", "training", "live1201", "iphone8_resume_confirm.vision.json"), encoding="utf-8"))
for risk in (True, False):
    sc, a = act(it2, M(ROA, resume_risk=risk))
    check(f"放棄關卡的第二層確認（真實畫面，resume_risk={risk}）-> 停，不點", sc == "resume_quest" and a["kind"] == "stop", f"{sc} {a}")
for st, want_ in (("lost", True), ("failed", True), ("fatal", True), ("safe_stop", False), ("ok", False)):
    FE.mark_status("1 羈絆主力/A01", st)
    check(f"上次狀態 {st} -> {'有風險' if want_ else '沒有風險'}", FE.last_risky("1 羈絆主力/A01") is want_)
FE.mark_status("1 羈絆主力/A01", "ok")
sc, a = act(it, M(ROA, resume_risk=False))
check("上次是停止：要重開中斷的冒險嗎 -> 是（接著打）", a["kind"] == "tap" and "（是）" in a["why"], f"{sc} {a}")

# ---------- 打輸（0 接關關卡）：主手機真實畫面，Mac Vision 重新辨識（tools/reocr_fixtures.py） ----------
FX = os.path.join(ROOT, "tools", "fixtures")


def vis(rel):
    return json.load(open(os.path.join(FX, rel + ".vision.json"), encoding="utf-8"))


for rel, word in (("zen/defeat_retry_dialog", "不再次挑戰"), ("fujin_raijin/defeat_retry_dialog", "不再次挑戰"),
                  ("reizetsu/08_miracle_can_dialog", "不用奇蹟罐"), ("reizetsu/37_boss2_wipe", "不用奇蹟罐"),
                  ("reizetsu/40_boss2_wipe2", "不用奇蹟罐"), ("reizetsu/44_boss2_wipe3", "不用奇蹟罐")):
    it = vis(rel)
    m = M(ROA, battled=True)
    sc, a = act(it, m)
    no = next(i for i in it if i["text"].strip() == "否")
    check(f"打輸對話框 {rel} -> 只按「否」，不發射", sc == "defeat" and a["kind"] == "tap" and word in a["why"]
          and abs(a["x"] - no["x"]) < 0.01 and abs(a["y"] - no["y"]) < 0.01 and m.get("defeated"), f"{sc} {a}")
it = vis("zen/defeat_after_game_over")
sc, a = act(it, M(ROA, battled=True, defeated=True))
check("打輸撤退後回到選單 -> lost（不當成過關）", a["kind"] == "lost", f"{sc} {a}")
it = vis("reizetsu/09_after_miracle")
sc, a = act(it, M(ROA))
check("一般戰鬥畫面不受影響 -> shoot", sc == "battle" and a["kind"] == "shoot", f"{sc} {a}")
# 再挑戰畫面沒有真實畫面：手寫（短的按鈕字）；只准點底部「主選單」
fake = [{"text": "再挑戰", "x": 0.3, "y": 0.6}, {"text": "OK", "x": 0.5, "y": 0.8}, {"text": "主選單", "x": 0.08, "y": 0.96}]
sc, a = act(fake, M(ROA, battled=True, cleared=True))
check("再挑戰畫面（手寫）-> 只點底部主選單", sc == "retry_offer" and a["kind"] == "tap" and a["y"] > 0.9, f"{sc} {a}")
sc, a = act(fake[:2], M(ROA, battled=True, cleared=True))
check("再挑戰畫面沒有主選單分頁 -> 停，不點", sc == "retry_offer" and a["kind"] == "stop", f"{sc} {a}")
# 主手機的幫手／隊伍頁（位置和 iPhone 8 不同）也要認得是不是目標關卡
REI = dict(name="義務的教唆 · 黎絕", list_kw=("義務的教唆",), title_kw="義務的教唆", difficulty="黎絕")
check("主手機幫手頁：是目標關卡", E.is_target_page(vis("reizetsu/03_helper_list"), REI))
check("主手機隊伍頁：是目標關卡", E.is_target_page(vis("reizetsu/05_deploy"), REI))
check("主手機隊伍頁：難度不同就不是", not E.is_target_page(vis("reizetsu/05_deploy"), dict(REI, difficulty="究極")))
sc, a = act(vis("reizetsu/05_deploy"), M(REI))
check("主手機隊伍頁 -> 出擊（y≈0.754）", sc == "team" and a["kind"] == "tap" and "出擊" in a["why"] and abs(a["y"] - 0.754) < 0.01, f"{sc} {a}")

# ---------- 瞄準（統一引擎）----------
import math  # noqa: E402
ASP = 552 / 1200
import battle_eyes as BE  # noqa: E402
import tactics as TC  # noqa: E402
for deg in (0, 90, 45, 135):
    ux, uy = math.cos(math.radians(deg)), -math.sin(math.radians(deg))
    got, why = TC.choose(1, {1: (0.5, 0.5), 2: (0.5 + ux * 0.1 / ASP, 0.5 + uy * 0.1)}, "ally", ASP)
    a, b = F.pull_points(ux, uy, ASP)
    a1, b1 = F.pull_deg(got["deg"], ASP)
    check(f"瞄準：目標在畫面 {deg}° 方向 -> 角度 {deg}°、拉法和直接算的一樣",
          abs(got["deg"] - deg) < 1e-6 and abs(b1[0] - b[0]) < 1e-6 and abs(b1[1] - b[1]) < 1e-6, f"{got}")
a2, b2 = F.pull_points(1.0, 0.0, 0.3)       # 很窄的畫面：會出界，等比例縮短、方向不變
check("pull_points 出界時等比例縮短", abs(b2[0] - 0.06) < 1e-6 and abs(b2[1] - 0.45) < 1e-6, f"{b2}")
# 舊位置不能用：Eyes.balls() 只給這一回合（turn_t 之後）看到的
eyes = BE.Eyes("main16pm", (0, 0, 1, 1))
eyes.turn_t = 60.0
eyes.pos = {1: (0.3, 0.5, 50.0, "球號", 1), 2: (0.6, 0.5, 100.0, "球號", 1), 3: (0.3, 0.3, 100.0, "球號", 1), 4: (0.8, 0.2, 100.0, "球號", 1)}
now_balls = eyes.balls()
who = lambda r: r[0]["target"] if r[0] else r[1]
check("瞄準：自己的位置是上一發之前看到的 -> 不射，寫明找不到自己", "找不到自己的球" in who(TC.choose(1, now_balls, "ally", ASP)))
check("瞄準：指定格 4", who(TC.choose(2, now_balls, "slot", ASP, aim_slot=4)) == 4)
check("瞄準：輪到指定格自己 -> 改瞄最近隊友（第 3 顆最近），寫明原因", who(TC.choose(4, now_balls, "slot", ASP, aim_slot=4)) == 3
      and "自己" in TC.choose(4, now_balls, "slot", ASP, aim_slot=4)[0]["fallback"])
check("瞄準：路西法優先", who(TC.choose(2, now_balls, "lucifer", ASP, lucifers=[4])) == 4)
check("瞄準：路西法的位置太舊 -> 改瞄最近隊友", who(TC.choose(2, now_balls, "lucifer", ASP, lucifers=[1])) == 3)
# 真實戰鬥畫面（主手機，Vision 重新辨識）：讀得到球號、記得截圖時間
eyes = BE.Eyes("main16pm", F.GAME_RECTS["main16pm"])
slot = eyes.see(os.path.join(FX, "reizetsu", "09_after_miracle.png"), vis("reizetsu/09_after_miracle"), 10.0)
check("真實戰鬥畫面（主手機）讀得到球號、記得時間和來源", len(eyes.balls(10.0)) >= 3 and not eyes.balls(10.1)
      and all(p[3] in ("球號", "文字") for p in eyes.pos.values()) and not eyes.err, f"{slot} {eyes.pos} {eyes.err}")
eyes = BE.Eyes("main16pm", F.GAME_RECTS["main16pm"])
check("讀圖失敗：不知道輪到誰（不能只靠橘色條），寫下原因", eyes.see("沒有這個檔.png", vis("reizetsu/09_after_miracle"), 10.0, 2) is None
      and eyes.how == "" and eyes.err, f"{eyes.slot} {eyes.err}")
check("關卡從 stages/*.json 讀", set(E.STAGES) >= {"roa", "maou"} and ROA["aim"] in E.AIM_MODES and ROA["title_kw"] == "羅亞的劍術")

# 怪物箱已滿：主手機真實畫面（2026-11-29 20:40，第一場的掉落把箱子塞滿；按鈕是 擴充／合成／出售，都不能點）
it = json.load(open(os.path.join(FX, "event_main", "10_after_boxfull.json"), encoding="utf-8"))
sc, a = act(it, M(ROA))
check("怪物箱已滿（真實畫面）-> 停，不點", sc == "box_full" and a["kind"] == "stop", f"{sc} {a}")
# 體力已回復：主手機真實畫面（2026-11-29 21:01，用完體力罐後的 OK 視窗蓋在關卡清單上）
it = json.load(open(os.path.join(FX, "event_main", "11_stamina_done.json"), encoding="utf-8"))
sc, a = act(it, M(ROA))
check("體力已回復（真實畫面）-> 只按 OK", sc == "info_popup" and a["kind"] == "tap" and abs(a["x"] - 0.5) < 0.05 and 0.57 < a["y"] < 0.63, f"{sc} {a}")
# 巴迪岡迪展開的橫幅：主手機真實畫面（2026-11-29 21:29，怪物名被讀成「巴迪岡迎」，原本只認「巴迪岡迪」而一直返回重進）
it = json.load(open(os.path.join(FX, "event_main", "12_maou_open.json"), encoding="utf-8"))
mm = M(E.load_stage("maou")); E.step(E.classify(it), it, mm)      # 第一張：等畫面停穩
sc, a = act(it, mm)
check("主手機巴迪岡迪展開（真實畫面，名稱讀錯一個字）-> 點究極", sc == "event_list" and a["kind"] == "tap" and 0.42 < a["y"] < 0.45, f"{sc} {a}")
for n in ("01_home", "02_adv_menu", "03_event_list", "04_roa_open", "05_play_type", "06_helper", "07_team"):
    it = json.load(open(os.path.join(FX, "event_main", n + ".json"), encoding="utf-8"))
    sc, a = act(it, M(ROA))
    check(f"主手機導航 {n} -> {sc}", a["kind"] == "tap" and sc == {"01": "home", "02": "quest_grid", "03": "event_list", "04": "event_list",
          "05": "play_type", "06": "helper", "07": "team"}[n[:2]], f"{sc} {a}")

# ---------- 指令列 ----------
check("--plan roa:2,maou:1", FE.parse_plan(["--plan", "roa:2,maou:1"]) == [("roa", 2), ("maou", 1)])
check("--stage roa,maou --count 3", FE.parse_plan(["--stage", "roa,maou", "--count", "3"]) == [("roa", 3), ("maou", 3)])
try:
    FE.parse_plan(["--stage", "xxx"])
    check("不認得的關卡 -> 拒絕", False)
except SystemExit:
    check("不認得的關卡 -> 拒絕", True)

# ---------- 出擊前核對隊伍（關卡檔的 team）：主手機真實隊伍頁「隊伍8」被讀成「陈伍8」；iPhone 8 是「隊伍4」 ----------
tm = json.load(open(os.path.join(ROOT, "tools", "fixtures", "event_main", "07_team.json"), encoding="utf-8"))
check("隊伍頁讀得到隊伍名稱（主手機、iPhone 8）", E.team_name(tm) == "陈伍8" and E.team_name(ev("11_team")) == "隊伍4", f"{E.team_name(tm)} {E.team_name(ev('11_team'))}")
check("名稱比對：錯一個字但數字一樣 -> 同一隊；數字不同 -> 不是", E.team_matches("陈伍8", "隊伍8") and not E.team_matches("陈伍8", "隊伍3")
      and not E.team_matches("隊伍4", "反傳送") and E.team_matches("反傳迭隊", "反傳送隊") and not E.team_matches("", "隊伍8"))
sc, a = act(tm, M(dict(ROA, team="隊伍8")))
check("指定隊伍和畫面一樣 -> 出擊", sc == "team" and a["kind"] == "tap" and "出擊" in a["why"], f"{sc} {a}")
m = M(dict(ROA, team="隊伍3"))
acts = [E.step(E.classify(tm), tm, m) for _ in range(3)]
check("指定隊伍和畫面不一樣 -> 多看一張後停，不出擊", [x["kind"] for x in acts] == ["wait", "stop", "stop"] and "隊伍3" in acts[1]["why"], acts)
sc, a = act(tm, M(dict(ROA, team="")))
check("沒有指定隊伍 -> 不檢查，照常出擊", a["kind"] == "tap" and "出擊" in a["why"], a)
it = [i for i in tm if not (0.44 < i["y"] < 0.46)]
m = M(dict(ROA, team="隊伍8"))
acts = [E.step(E.classify(it), it, m) for _ in range(5)]
check("讀不到隊伍名稱（拿掉那一行）-> 等幾張後停，不出擊", acts[0]["kind"] == "wait" and acts[-1]["kind"] == "stop" and not m.get("sortie"), acts)
import web_console as W0  # noqa: E402
check("伺服器：指定隊伍可以存、可以清空、太長拒絕", W0.validate_stage_aim({"team": " 隊伍8 "})[0] == {"team": "隊伍8"}
      and W0.validate_stage_aim({"team": ""})[0] == {"team": ""} and W0.validate_stage_aim({"team": "x" * 13})[0] is None
      and W0.validate_stage_aim({"team": 8})[0] is None)

# ---------- 出擊道具（寶箱+2／HP−10%）：主手機真實隊伍頁。reizetsu/05＝都沒選、06＝選了 4200；event_main/07＝都沒選 ----------
from PIL import Image  # noqa: E402


def pix_of(png):
    im = Image.open(png).convert("RGB")
    w, h = im.size
    return lambda x, y: im.getpixel((int(x * w), int(y * h))) if 0 <= x < 1 and 0 <= y < 1 else None


RZ = os.path.join(ROOT, "tools", "fixtures", "reizetsu")
d5, d6 = (json.load(open(os.path.join(RZ, n + ".vision.json"), encoding="utf-8")) for n in ("05_deploy", "06_item4200_tapped"))
p5, p6 = pix_of(os.path.join(RZ, "05_deploy.png")), pix_of(os.path.join(RZ, "06_item4200_tapped.png"))
t5, t6 = (next(i for i in d if i["text"].strip() == "4200") for d in (d5, d6))
check("道具橘框：沒選 -> False、選了 4200 -> True", E.item_selected(p5, t5) is False and E.item_selected(p6, t6) is True)
check("道具橘框：讀不到顏色 -> None（不動道具）", E.item_selected(lambda x, y: None, t6) is None)
sy = next(i for i in d6 if "出擊" in i["text"] or "出撃" in i["text"])["y"] if any("出擊" in i["text"] or "出撃" in i["text"] for i in d6) else t6["y"] + 0.07
a = E.items_step(d6, {"acc": {"pixel": p6}}, {"items": {"chest": False, "hp10": False}}, sy)
check("HP−10% 已選、設定是關 -> 點一下取消", a and a["kind"] == "tap" and "關「敵人 HP−10%」" in a["why"] and abs(a["x"] - t6["x"]) < 0.01 and abs(a["y"] - (t6["y"] - 0.035)) < 0.005, a)
check("HP−10% 已選、設定是開 -> 不點（點了會取消）", E.items_step(d6, {"acc": {"pixel": p6}}, {"items": {"chest": False, "hp10": True}}, sy) is None)
a = E.items_step(d5, {"acc": {"pixel": p5}}, {"items": {"chest": False, "hp10": True}}, sy)
check("HP−10% 沒選、設定是開 -> 點一下選上", a and "開「敵人 HP−10%」" in a["why"], a)
check("沒有取色（其他裝置）-> 不動道具", E.items_step(d5, {"acc": {}}, {"items": {"chest": True, "hp10": True}}, sy) is None)
p7 = pix_of(os.path.join(ROOT, "tools", "fixtures", "event_main", "07_team.png"))
m = M(dict(ROA, items={"chest": True, "hp10": False}))
m["acc"]["pixel"] = p7
acts = [E.step("team", tm, m) for _ in range(3)]
check("隊伍頁：寶箱+2 沒選、設定是開 -> 先點寶箱（最多 2 次），還是沒亮就照原樣出擊並寫在原因裡",
      [x["why"].split("：")[0] for x in acts] == ["出擊道具", "出擊道具", "選擇隊伍"] and "寶箱+2 調不過來" in acts[2]["why"] and abs(acts[0]["x"] - 0.138) < 0.01, acts)
m = M(dict(ROA, items={"chest": False, "hp10": False}))
m["acc"]["pixel"] = p7
a = E.step("team", tm, m)
check("隊伍頁：道具都和設定一樣 -> 直接出擊，原因寫出看到的道具狀態", a["kind"] == "tap" and a["why"] == "選擇隊伍：出擊（道具：寶箱+2 關、敵人 HP−10% 關）", a)
no2100 = [dict(i, text="62100") if "2100" in i["text"] else i for i in tm]
m = M(dict(ROA, items={"chest": True, "hp10": False})); m["acc"]["pixel"] = p7
a = E.step("team", no2100, m)
check("寶箱價格被讀成「62100」（改過文字）-> 還是找得到、點寶箱", "寶箱" in a["why"] and abs(a["x"] - 0.138) < 0.01, a)
gone = [i for i in tm if "2100" not in i["text"]]
m = M(dict(ROA, items={"chest": True, "hp10": False})); m["acc"]["pixel"] = p7
a = E.step("team", gone, m)
check("寶箱價格沒讀到（拿掉那個字）-> 用 4200 的位置往左推，點寶箱", "寶箱" in a["why"] and abs(a["x"] - 0.138) < 0.012 and abs(a["y"] - 0.668) < 0.01, a)
# 出擊道具要花徽章（2026-12-11 實測開著出擊會扣、每場重設）：要「開」之前持有數要讀得到、而且夠付
check("持有數（真實主手機隊伍頁）：07_team 35436、reizetsu/05 11996、06 7796",
      E.item_wallet(tm, sy) == 35436 and E.item_wallet(d5, sy) == 11996 and E.item_wallet(d6, sy) == 7796)
poor = [dict(i, text="1500") if i["text"].strip() == "35436" else i for i in tm]
m = M(dict(ROA, items={"chest": True, "hp10": False})); m["acc"]["pixel"] = p7
a = E.step("team", poor, m)
check("持有數 1500 < 寶箱 2100（改過文字）-> 不點寶箱，直接出擊並寫原因", a["why"].startswith("選擇隊伍：出擊") and "徽章 1500 不夠 2100，不開" in a["why"], a)
blind = [i for i in tm if i["text"].strip() != "35436"]
m = M(dict(ROA, items={"chest": True, "hp10": False})); m["acc"]["pixel"] = p7
a = E.step("team", blind, m)
check("持有數讀不到（拿掉數字）-> 不點寶箱，直接出擊並寫原因", a["why"].startswith("選擇隊伍：出擊") and "持有數讀不到，不開" in a["why"], a)
a = E.items_step([i for i in d6 if "持有數" not in i["text"]], {"acc": {"pixel": p6}}, {"items": {"chest": False, "hp10": False}}, sy)
check("持有數讀不到但要「關」HP−10% -> 照樣點（關掉不花徽章）", a and "關「敵人 HP−10%」" in a["why"], a)
st_it = json.load(open(os.path.join(ROOT, "tools", "fixtures", "event_main", "07_team.json"), encoding="utf-8"))
check("體力罐關掉：體力不夠 -> 停，不用體力罐", E.step("stamina", st_it, M(dict(ROA, stamina_cans=False)))["kind"] == "stop")
check("關卡設定：寶箱+2 預設開、HP−10% 預設關、體力罐跟指揮艙", E.load_stage("roa")["items"] == {"chest": True, "hp10": False}
      and isinstance(E.load_stage("roa")["stamina_cans"], bool))
check("伺服器：道具設定只收 chest／hp10 的開關", W0.validate_stage_aim({"items": {"chest": False, "hp10": True}})[0] == {"items": {"chest": False, "hp10": True}}
      and W0.validate_stage_aim({"items": {"chest": 1}})[0] is None and W0.validate_stage_aim({"items": {"orb": True}})[0] is None)

# ---------- 通用半自動（play_stage 的 semi_fn）：真實戰鬥畫面 121755 的文字重複餵，輪到誰看真實截圖 121807（第 2 張） ----------
F.deck_slot = BL.deck_slot = lambda png, name: 2
PNG2 = os.path.join(FX, "training", "demo", "iphone8", "121807.png")
calls = []


def semi_wait_then_fire(info):
    if info.get("peek"):
        return None                  # 等待中的「決定來了沒」：這個測試一律答還沒，等下一張畫面再問
    calls.append(info)
    return {"deg": 33.4, "label": "測試路線"} if len(calls) == 4 else None


dev = FakeDev([ev("11_team")] + [demo("121757")] * 9 + [demo("121902"), demo("121912"), ev("33_home")])
dev.last_png = PNG2
r = F.play_stage(dev, {"target": ROA, "semi_base": 1000}, "", screens=E, timeout_s=900, stopped_fn=lambda: False,
                 log_fn=lambda m: None, semi_fn=semi_wait_then_fire)
check("半自動：等決定的時候一發都不拉，決定來了只拉一發", r == "done" and len(dev.drags) == 1 and "半自動：測試路線" in dev.drags[0][2]
      and "33°" in dev.drags[0][2], f"{r} {dev.drags}")
check("半自動：同一顆球等待期間回合編號不變、是整數、帶場次基數", len({c["turn"] for c in calls[:4]}) == 1 and calls[0]["turn"] == 1001
      and type(calls[0]["turn"]) is int, [c["turn"] for c in calls])
check("半自動：看不到自己的球就沒有候選（不再塞輪流角度），由使用者給角度", calls[0]["cands"] == [], calls[0]["cands"])
a0, b0 = dev.drags[0][0], dev.drags[0][1]
check("半自動：33° 往右上發射＝往左下拉", b0[0] < a0[0] and b0[1] > a0[1], f"{a0} {b0}")
dev = FakeDev([ev("11_team")] + [demo("121757")] * 9 + [demo("121902"), demo("121912"), ev("33_home")])
dev.last_png = PNG2
r = F.play_stage(dev, {"target": ROA}, "", screens=E, timeout_s=900, stopped_fn=lambda: False, log_fn=lambda m: None,
                 semi_fn=lambda info: {"skip": True})
check("半自動：使用者自己打了（skip）-> Mac 一發都不拉", len(dev.drags) == 0, dev.drags)
dev = FakeDev([ev("11_team")] + [demo("121757")] * 9 + [demo("121902"), demo("121912"), ev("33_home")])
dev.last_png = PNG2
r = F.play_stage(dev, {"target": ROA}, "", screens=E, timeout_s=900, stopped_fn=lambda: False, log_fn=lambda m: None,
                 semi_fn=lambda info: {"deg": float("nan")})
check("半自動：角度不是有限數字 -> 不拉", len(dev.drags) == 0, dev.drags)
# farm_event 的決定檔協定：用真的 play_plan 跑，決定檔由測試在第 3 次被問時寫入
FE.SEMI = True
fn = FE.semi_decision_file("iphone8")
json.dump({"turn": 999, "action": "fire", "deg": 10}, open(fn, "w"))        # 上一回合留下的舊決定
asked = {"n": 0}
real_jload = FE.jload


def jload_spy(path, default=None):
    if path == fn:
        asked["n"] += 1
        if asked["n"] == 3:
            st = json.load(open(FE.STATUS, encoding="utf-8"))
            json.dump({"turn": st["semi"]["turn"], "action": "fire", "deg": 120, "label": "撞第 3 顆"}, open(fn, "w"))
    return real_jload(path, default)


FE.jload = jload_spy
dev = FakeDev([ev("11_team")] + [demo("121757")] * 12 + [demo("121902"), demo("121912"), ev("33_home")])
dev.last_png = PNG2
res = FE.play_plan(dev, [("roa", 1)], "半自動測試", "")
FE.jload, FE.SEMI = real_jload, False
check("決定檔協定：舊回合的決定不會被用（沒有 10° 那一發），新決定只拉一發 120°",
      res == (1, 1) and len(dev.drags) == 1 and "120°" in dev.drags[0][2] and "撞第 3 顆" in dev.drags[0][2], f"{res} {dev.drags}")
check("決定檔協定：用過就刪", not os.path.exists(fn))

F.deck_slot = BL.deck_slot = lambda png, name: None
PNG2 = os.path.join(FX, "training", "demo", "iphone8", "121814.png")      # 真實：四張卡都在原位，不知道輪到誰
old_turn, F.NO_TURN_S, BL.NO_TURN_S = BL.NO_TURN_S, 0.001, 0.001
dev = FakeDev([ev("11_team")] + [demo("121757")] * 9 + [demo("121902"), demo("121912"), ev("33_home")])
dev.last_png = PNG2
F.play_stage(dev, {"target": ROA}, "", screens=E, timeout_s=900, stopped_fn=lambda: False, log_fn=lambda m: None, semi_fn=lambda info: None)
check("半自動：認不出輪到誰也不拉、也不會自己停", len(dev.drags) == 0, dev.drags)
F.NO_TURN_S = BL.NO_TURN_S = old_turn
cands = F.semi_candidates({1: (0.2, 0.6), 2: (0.6, 0.6), 3: (0.2, 0.3)}, 1, 0.5, [{"x": 0.2, "y": 0.9}, {"x": 0.9, "y": 0.1, "boss": True}], {"deg": 33.4})
check("候選路線：每一條都有目標（路線、隊友、敵人），方向對、不重複",
      [(c["id"], c["deg"]) for c in cands][:3] == [("route", 33), ("ally2", 0), ("ally3", 90)] and ("foe1", 270) in [(c["id"], c["deg"]) for c in cands]
      and any(c["label"] == "撞 BOSS" for c in cands) and len({c["deg"] for c in cands}) == len(cands), cands)
check("候選路線：看不到自己的球 -> 沒有候選", F.semi_candidates({2: (0.6, 0.6)}, 1, 0.5, [{"x": .5, "y": .5}]) == [])
import web_console as W  # noqa: E402
ST = {"state": "AWAIT", "device": "main16pm", "semi": {"turn": 1001}}
ok = {"device": "main16pm", "turn": 1001, "action": "fire", "deg": 75.5}
check("伺服器：合格的決定 -> 收", W.validate_semi_decision(ok, ST) == "")
for name, bad, st in (("回合對不上", dict(ok, turn=1000), ST), ("回合是布林", dict(ok, turn=True), ST), ("別台裝置", dict(ok, device="iphone8"), ST),
                      ("角度 NaN", dict(ok, deg=float("nan")), ST), ("角度超出範圍", dict(ok, deg=400), ST), ("角度是字串", dict(ok, deg="75"), ST),
                      ("不認得的操作", dict(ok, action="revive"), ST), ("不是在等決定", ok, {"state": "COMBAT", "device": "main16pm"}),
                      ("沒有在跑", ok, None)):
    check(f"伺服器：{name} -> 拒絕", W.validate_semi_decision(bad, st) != "")
check("伺服器：半自動＋舊腳本關卡 -> 拒絕", W.battle_plan({"stage": "library", "device": "main16pm", "runs": 1, "semi": True})[0] is None)
check("開始時帶 semi -> 參數有 --semi", "--semi" in (W.event_args({"device": "main16pm", "plan": {"roa": 1}, "semi": True})[0] or [])
      and "--semi" not in (W.event_args({"device": "main16pm", "plan": {"roa": 1}})[0] or []))

# 單人：出擊後、開打前出現「像結算」的畫面（怪物彈珠日提醒）不點；打完後的結算照舊
_res = json.load(open(os.path.join(ROOT, "tools", "fixtures", "bond", "live1105", "main_result_banner.vision.json"), encoding="utf-8"))
_m = M(ROA, sortie=True)
check("單人：出擊後還沒開打卻像結算 -> 不點、等", all(E.step("result", _res, _m)["kind"] == "wait" for _ in range(50)))
_m["early_result_t"] -= E.REMINDER_WAIT_S + 1
check("單人：提醒等太久 -> 停", E.step("result", _res, _m)["kind"] == "stop")
check("單人：打完後的結算照常點", E.step("result", _res, M(ROA, sortie=True, battled=True))["kind"] == "tap")

# 紅線 2（2026-12-08）：活動／訓練的體力框。真圖 tools/fixtures/bond/ipad_stamina（套 iPad rect）；
# iPhone 版面＝手動重建（AGENTS §2）tools/fixtures/stamina_1208/iphone_stamina.rebuilt.json（同一張真圖的遊戲座標）
import training_screens as TS  # noqa: E402
from bond_devices import GAME_RECTS as _GR  # noqa: E402
_x0, _y0, _x1, _y1 = _GR["ipad"]
_st_ipad = [dict(i, x=(i["x"] - _x0) / (_x1 - _x0), y=(i["y"] - _y0) / (_y1 - _y0)) for i in
            json.load(open(os.path.join(FX, "bond", "ipad_stamina.vision.json"), encoding="utf-8")) if _x0 <= i["x"] <= _x1]
_st_ip = json.load(open(os.path.join(FX, "stamina_1208", "iphone_stamina.rebuilt.json"), encoding="utf-8"))["items"]
for _what, _it in (("iPad 真圖", _st_ipad), ("iPhone 手動重建", _st_ip)):
    _a = TS.step(TS.classify(_it), _it, {"tried": [], "acc": {}})
    check(f"訓練冒險體力不夠（{_what}）-> 點體力罐", TS.classify(_it) == "stamina" and _a["kind"] == "tap" and near(_a, 0.515, 0.731, 0.02), _a)
    _sc, _a = act(_it, M(dict(ROA, stamina_cans=True)))
    check(f"活動體力不夠（{_what}，體力罐開著）-> 點體力罐", _sc == "stamina" and _a["kind"] == "tap" and near(_a, 0.515, 0.731, 0.02), _a)
    _sc, _a = act(_it, M(dict(ROA, stamina_cans=False)))
    check(f"活動體力不夠（{_what}，體力罐關著）-> 停，不點", _a["kind"] == "stop", _a)
_zero = [dict(i, text="體力罐持有數：0個") if "持有數" in i["text"] else i for i in _st_ip]
_sc, _a = act(_zero, M(dict(ROA, stamina_cans=True)))
check("改過文字：活動體力框持有數 0 -> 停，不點（不會改用寶珠）", _sc == "stamina" and _a["kind"] == "stop" and "0" in _a["why"], _a)
_orb = json.load(open(os.path.join(FX, "stamina_1208", "orb_stamina.rebuilt.json"), encoding="utf-8"))["items"]
_sc, _a = act(_orb, M(dict(ROA, stamina_cans=True)))
check("手動重建：寶珠回體力視窗（活動，體力罐開著）-> 危險、停，不點", _sc == "danger" and _a["kind"] == "stop" and _a.get("fatal"), _a)
_m = M(dict(ROA, stamina_cans=True))
_ks = []
for _k in range(5):
    _ks.append(E.step("stamina", _st_ip, _m)["kind"])
    _m["stamina_t"] = 0             # 模擬每張隔 2.5 秒以上
check("活動同一場連續看到體力框：點 3 次後第 4 次停", _ks == ["tap", "tap", "tap", "stop", "stop"], _ks)

# ---------- 聖誕活動三關（2026-12-09 iPhone 8 A28 實機盤點，tools/fixtures/event_xmas_1209；只錄到隊伍頁，沒有出擊） ----------
XD = os.path.join(FX, "event_xmas_1209")


def xm(n):
    return json.load(open(os.path.join(XD, n + ".vision.json"), encoding="utf-8"))


KING, QUEEN, BEAST = (E.load_stage(s_) for s_ in ("xmas_king", "xmas_queen", "xmas_beast"))
check("聖誕關卡檔：難度 究極／激究極／究極、國王隊伍4、女王隊伍5（12/13 指定；聖夜獸沒指定）、smart、自動 SS 開（2026-12-11 預設開）、標題字",
      (KING["difficulty"], QUEEN["difficulty"], BEAST["difficulty"]) == ("究極", "激究極", "究極")
      and (KING["team"], QUEEN["team"], BEAST["team"]) == ("隊伍4", "隊伍5", "")
      and all(t["aim"] == "smart" and t["source"] == "event" and t["ss"] is True for t in (KING, QUEEN, BEAST))
      and (KING["title_kw"], QUEEN["title_kw"], BEAST["title_kw"]) == ("聖夜之王", "聖誕女王", "聖夜獸"))
# 手改關卡檔的 ss（2026-12-13）：照 ms/battle/ss_mode.py 正規化，存成 False／True／"stage2" 三種之一；"off" 不能被 bool() 讀成開
_ss_dir = tempfile.mkdtemp()
_ss_old = E.STAGES_DIR
_ss_cases = (("off", False), ("stage1", True), ("stage2", "stage2"), (" Stage2 ", "stage2"), (True, True), (False, False),
             ("garbage", True), (None, False), ("", False), ("on", True), ("true", True), ("yes", True), ("no", False), ("0", False),
             (0, False), (1, True), ("__missing__", True))     # 2026-12-13：寫明 null／"" 照舊的 bool() 是關；沒寫才是開
_ss_got = []
try:
    E.STAGES_DIR = _ss_dir
    for _i, (_raw, _want) in enumerate(_ss_cases):
        _d = {"engine": "unified", "quest_name": "測試", "nav": {"source": "event", "list_kw": ["測試"], "title_kw": "測試"}}
        if _raw != "__missing__":
            _d["ss"] = _raw
        with open(os.path.join(_ss_dir, f"ss{_i}.json"), "w", encoding="utf-8") as _fh:
            json.dump(_d, _fh, ensure_ascii=False)
        _st = E.load_stage(f"ss{_i}")
        _ss_got.append((_raw, _st and _st["ss"], _st is not None and _st["ss"] is _want if _want in (True, False) else _st and _st["ss"] == _want))
finally:
    E.STAGES_DIR = _ss_old
check("手改關卡檔 ss：off→False、stage1→True、stage2→\"stage2\"、True／False 照舊；null、\"\"、no、0→False（同舊的 bool()）；"
      "on／true／yes／1→True；認不得的和沒寫→True（預設 1 段就放）",
      all(ok for _, _, ok in _ss_got), _ss_got)
import datetime as _dt  # noqa: E402
_tw = _dt.timezone(_dt.timedelta(hours=8))
check("聖誕關卡檔：12/9 指揮艙列得出來、12/18 10:59 之後不列",
      all(not W.stage_ended(W.stage_file(s_), _dt.datetime(2026, 12, 9, 12, 0, tzinfo=_tw))
          and W.stage_ended(W.stage_file(s_), _dt.datetime(2026, 12, 18, 10, 59, tzinfo=_tw)) for s_ in ("xmas_king", "xmas_queen", "xmas_beast")))
from ms.battle import smart as _SM  # noqa: E402
check("聖誕關卡檔：guide 規則不會被推成特定的出手優先序（auto）",
      all(_SM.stage_priority(json.load(open(os.path.join(ROOT, "stages", s_ + ".json"), encoding="utf-8")))[0] == "auto"
          for s_ in ("xmas_king", "xmas_queen", "xmas_beast")))

# 三關互不誤中：每張聖誕畫面上，每一關只認得自己的字（「聖夜之王」「聖夜獸」都含「聖夜」）
_own = {"xmas_king": ("聖夜之王", "克里斯"), "xmas_queen": ("聖誕女王", "艾蕾波爾"), "xmas_beast": ("聖夜獸", "托納犀諾")}
_bad = []
for _f in sorted(os.listdir(XD)):
    if not _f.endswith(".vision.json"):
        continue
    for _t in (KING, QUEEN, BEAST):
        for _i in E.target_hits(xm(_f[:-12]), _t):
            if not any(k in _i["text"] for k in _own[_t["id"]]):
                _bad.append((_f, _t["id"], _i["text"]))
check("聖誕三關的清單字互不誤中（所有聖誕畫面）", not _bad, _bad)
for _t, _txt in ((KING, "克里斯稱特"), (KING, "克里斯梅持"), (QUEEN, "艾蕾波爾．瑟蕾絲特"), (QUEEN, "• 艾蕾波爾．瑟蕾絲特"), (BEAST, "托納犀諾")):
    check(f"聖誕：OCR 實際讀到的「{_txt}」認得是 {_t['id']}", E.name_hit(_txt, _t))
check("聖誕：別關的字都不算（含只寫「聖夜」）", not any(E.name_hit(x, KING) for x in ("迅叮噹！疾馳雪原的聖夜獸", "托納犀諾", "聖夜", "機甲的聖誕女王"))
      and not any(E.name_hit(x, BEAST) for x in ("傳遞溫暖的聖夜之王", "克里斯海持", "聖夜"))
      and not any(E.name_hit(x, QUEEN) for x in ("傳遞溫暖的聖夜之王", "聖夜獸", "聖誕")))

# 難度列：「激究極」不是「究極」，「究極」也不是「激究極」（真實展開畫面）
check("聖誕：女王展開（激究極）-> 聖夜之王（究極）找不到難度列；聖夜之王展開（究極）-> 女王找不到",
      not E.difficulty_rows(xm("11_queen_open"), KING) and not E.difficulty_rows(xm("17_king_open"), QUEEN)
      and [i["text"] for i in E.difficulty_rows(xm("11_queen_open"), QUEEN)] == ["激究極"]
      and [i["text"] for i in E.difficulty_rows(xm("17_king_open"), KING)] == ["究極"])
check("聖誕：隊伍頁難度也分得開（真實 32／35）", E.is_target_page(xm("32_king_team"), KING) and E.is_target_page(xm("35_queen_team"), QUEEN)
      and not E.is_target_page(xm("32_king_team"), dict(KING, difficulty="激究極"))
      and not E.is_target_page(xm("35_queen_team"), dict(QUEEN, difficulty="究極")))

# 正常：冒險分類 → 清單（看不到就捲）→ 展開 → 難度列 → 單人 → 幫手 → 隊伍頁出擊
# 隊伍頁真實畫面是「隊伍3」：出擊這一步用 team＝隊伍3 驗證（關卡檔的隊伍4／隊伍5 在下面的換隊測試）
for tgt, lst, ly, opn, pt, hp, tm in ((KING, "16_list_king", 0.424, "17_king_open", "30_king_playtype", "31_king_helper", "32_king_team"),
                                      (QUEEN, "10_list_xmas", 0.665, "11_queen_open", "33_queen_playtype", "34_queen_helper", "35_queen_team")):
    m = M(dict(tgt, team="隊伍3"))
    sc, a = act(xm("nav_8"), m)
    check(f"{tgt['id']}：冒險分類（真實）-> 活動冒險圖示", sc == "quest_grid" and near(a, 0.22, 0.528), f"{sc} {a}")
    sc, a = act(xm("nav_9"), m)
    check(f"{tgt['id']}：清單頂端看不到（真實）-> 往下捲", sc == "event_list" and a["kind"] == "swipe", f"{sc} {a}")
    sc, a = act(xm(lst), m)
    check(f"{tgt['id']}：{lst}（真實）-> 點目標橫幅", sc == "event_list" and near(a, 0.40, ly, 0.005) and "展開" in a["why"], f"{sc} {a}")
    sc, a = act(xm(opn), m)
    check(f"{tgt['id']}：{opn}（真實）-> 點「{tgt['difficulty']}」列（不點詳情）", near(a, 0.40, 0.491, 0.005) and f"（{tgt['difficulty']}）" in a["why"], f"{sc} {a}")
    sc, a = act(xm(pt), m)
    check(f"{tgt['id']}：{pt}（真實）-> 單人", sc == "play_type" and near(a, 0.271, 0.591, 0.01) and "單人" in a["why"], f"{sc} {a}")
    sc, a = act(xm(hp), m)
    check(f"{tgt['id']}：{hp}（真實）-> 大家的過關怪物第一位", sc == "helper" and near(a, 0.45, 0.805, 0.01), f"{sc} {a}")
    sc, a = act(xm(tm), m)
    check(f"{tgt['id']}：{tm}（真實，隊伍3）-> 出擊", sc == "team" and near(a, 0.50, 0.812, 0.01) and a["why"].startswith("選擇隊伍：出擊"), f"{sc} {a}")
for n, y in (("21_list_beast", 0.660), ("list_p4", 0.394), ("list_p3", 0.780)):
    sc, a = act(xm(n), M(BEAST))
    check(f"xmas_beast：{n}（真實）-> 點聖夜獸橫幅", sc == "event_list" and near(a, 0.40, y, 0.005), f"{sc} {a}")
sc, a = act(xm("nav_9"), M(BEAST))
check("xmas_beast：清單頂端看不到（真實）-> 往下捲", a["kind"] == "swipe", f"{sc} {a}")

# 關卡檔指定隊伍4（國王）／隊伍5（女王）、畫面是隊伍3：iPhone 8、iPhone XS 照書庫那套橫向滑（不是出擊）；換到後連續兩張都對才出擊；其他裝置停
from bond_devices import PROFILES as _PF  # noqa: E402
_sw = _PF["iphone8"]["library"]["team_swipe"]
# iPhone XS：team_swipe 12/16 量（tools/test_xs_layout_nav.py）、12/22 A28 整場實跑過才列進來
check("farm_event：只有 iPhone 8、iPhone XS＋A28 會把 team_swipe 交給活動隊伍頁，名單裡每台都有量過的 team_swipe", FE.TEAM_SWIPE_DEVICES == ("iphone8", "iphonexs")
      and FE.TEAM_SWIPE_ACCOUNTS == ("1 羈絆主力/A28 (010160767)",)
      and all(_PF[d]["library"].get("team_swipe") for d in FE.TEAM_SWIPE_DEVICES))
for tgt, tm in ((KING, "32_king_team"), (QUEEN, "35_queen_team")):
    m = M(tgt)
    m["acc"]["team_swipe"] = _sw
    want = tgt["team"]
    acts = [E.step("team", xm(tm), m) for _ in range(2)]
    check(f"{tgt['id']}：{tm}（真實，隊伍3）、設定{want}、iPhone 8 -> 先多看一張、再橫向滑（不出擊）",
          [x["kind"] for x in acts] == ["wait", "swipe"] and f"往「{want}」" in acts[1]["why"] and not m.get("sortie")
          and abs(acts[1]["from"][1] - (0.396 + _sw["dy"])) < 0.005, acts)
    t4 = [dict(i, text=want) if i["text"] == "隊伍3" else i for i in xm(tm)]      # 手動重建：同一張隊伍頁把「隊伍3」換成指定的隊伍＝滑過去之後
    a1, a2 = E.step("team", t4, m), E.step("team", t4, m)
    check(f"{tgt['id']}：滑到{want}（手動重建）-> 再看一張確認、第二張才出擊", a1["kind"] == "wait" and a2["kind"] == "tap" and "出擊" in a2["why"], (a1, a2))
    m = M(tgt)
    acts = [E.step("team", xm(tm), m) for _ in range(3)]
    check(f"{tgt['id']}：{tm}（真實）、設定{want}、沒有 team_swipe 的裝置 -> 停、不滑不出擊",
          acts[-1]["kind"] == "stop" and all(x["kind"] not in ("tap", "swipe") for x in acts), acts)
# 女王改用隊伍5（2026-12-13）：A28 上次用的是隊伍4。隊伍頁是真實的 35_queen_team，只把隊伍名稱換掉（手動重建，沒有隊伍4／5 的真實女王隊伍頁）
def qt(n):
    return [dict(i, text=f"隊伍{n}") if i["text"] == "隊伍3" else i for i in xm("35_queen_team")]


def q_run(*teams):
    m_ = M(QUEEN)
    m_["acc"]["team_swipe"] = _sw
    return [E.step("team", qt(n), m_) for n in teams]


_a = q_run(4, 4, 5, 5)
check("女王：隊伍4 兩張 -> 滑 1 次（從右往左，和 3→4 同方向）-> 隊伍5 連續兩張才出擊",
      [x["kind"] for x in _a] == ["wait", "swipe", "wait", "tap"] and (_a[1]["from"][0], _a[1]["to"][0]) == (_sw["x1"], _sw["x2"])
      and "往「隊伍5」" in _a[1]["why"] and "出擊" in _a[3]["why"], _a)
_a = q_run(4, 4, 5, 4, 5, 5)
check("女王：換到隊伍5 後夾一張隊伍4 -> 兩張重算，不提早出擊", [x["kind"] for x in _a] == ["wait", "swipe", "wait", "wait", "wait", "tap"], _a)
_a = q_run(4, 4, 4, 4, 4, 4)
check("女王：滑了 2 次還是隊伍4 -> 停、不出擊", [x["kind"] for x in _a] == ["wait", "swipe", "wait", "swipe", "wait", "stop"], _a)
_a = q_run(4, 4, 3, 3, 4, 4, 5, 5)
check("女王：往反方向跑到隊伍3 -> 改方向一次 -> 隊伍5 兩張才出擊",
      [x["kind"] for x in _a] == ["wait", "swipe", "wait", "swipe", "wait", "swipe", "wait", "tap"] and _a[3]["from"][0] == _sw["x2"], _a)
_k = [TC.ball_kind(t, 1, "1 羈絆主力/A28 (010160767)")[0] for t in (QUEEN, KING)]
check("女王：「A28/隊伍4」的球型不會套到隊伍5（當成不知道）；國王照舊是反射", _k == ["", "bounce"], _k)
# farm_event 的接線：iPhone 8 跑 play_plan，隊伍頁真的會滑（FakeDev 名稱 iphone8）
_t4 = [dict(i, text="隊伍4") if i["text"] == "隊伍3" else i for i in xm("32_king_team")]
A28 = "1 羈絆主力/A28 (010160767)"
dev = FakeDev([xm("32_king_team"), xm("32_king_team"), _t4, _t4, demo("121757"), demo("121902"), demo("121912"), ev("33_home")])
res = FE.play_plan(dev, [("xmas_king", 1)], A28, "")
check("farm_event（iPhone 8、A28）聖夜之王：隊伍3 -> 橫向滑一次 -> 隊伍4 確認兩張 -> 出擊、打完",
      res == (1, 1) and len(dev.drags) == 1 and "橫向滑動" in dev.drags[0][2] and any("出擊" in t[2] for t in dev.taps), f"{res} {dev.drags} {dev.taps}")
dev = FakeDev([qt(4), qt(4), qt(5), qt(5), demo("121757"), demo("121902"), demo("121912"), ev("33_home")])
res = FE.play_plan(dev, [("xmas_queen", 1)], A28, "")
check("farm_event（iPhone 8、A28）聖誕女王：隊伍4 -> 橫向滑一次 -> 隊伍5 確認兩張 -> 出擊、打完",
      res == (1, 1) and len(dev.drags) == 1 and "往「隊伍5」" in dev.drags[0][2] and any("出擊" in t[2] for t in dev.taps), f"{res} {dev.drags} {dev.taps}")
dev = FakeDev([xm("32_king_team"), xm("32_king_team"), _t4, _t4, demo("121757"), demo("121902"), demo("121912"), ev("33_home")])
dev.name = "iphonexs"                          # 畫面是 iPhone 8 的，只驗接線：XS 用自己的滑動位置（真圖的位置在 test_xs_layout_nav）
res = FE.play_plan(dev, [("xmas_king", 1)], A28, "")
_xsw = FE.PROFILES["iphonexs"]["library"]["team_swipe"]
check("farm_event（iPhone XS、A28）聖夜之王：隊伍3 -> 用 XS 的位置橫向滑一次 -> 隊伍4 確認兩張 -> 出擊、打完（2026-12-22 開放）",
      res == (1, 1) and len(dev.drags) == 1 and "橫向滑動" in dev.drags[0][2] and dev.drags[0][0][0] == _xsw["x1"] and any("出擊" in t[2] for t in dev.taps), f"{res} {dev.drags} {dev.taps}")
# 反向：別的帳號、沒給 --account（device:...）、iPad／主手機（就算是 A28 的 key）-> 不滑、停、不出擊
for _name, _key in (("iphone8", "1 羈絆主力/A01 (418615927)"), ("iphonexs", "3 小帳/B01"), ("iphonexs", "device:iphonexs"), ("iphone8", "device:iphone8"),
                    ("ipad", A28), ("main16pm", A28), ("ipad", "device:ipad"), ("main16pm", "device:main16pm")):
    dev = FakeDev([xm("32_king_team")] * 8)
    dev.name = _name
    dev.pixel = lambda x, y: None              # 主手機會取道具色：讀不到色就不動道具
    try:
        FE.play_plan(dev, [("xmas_king", 1)], _key, "")
        _r = "沒有停"
    except FE.RoundFailed as e:
        _r = str(e)
    check(f"farm_event（{_name}、{_key}）聖夜之王隊伍3、設定隊伍4 -> 不滑、停、不出擊",
          "隊伍4" in _r and not dev.drags and not any("出擊" in t[2] for t in dev.taps), f"{_r} {dev.drags} {dev.taps}")

# 走錯關卡：女王的隊伍／幫手頁不幫聖夜之王出擊，反之亦然（先等、再停，全程不點）
for tgt, pages in ((KING, ("34_queen_helper", "35_queen_team")), (QUEEN, ("31_king_helper", "32_king_team"))):
    for n in pages:
        m = M(dict(tgt, team=""))
        acts = [E.step(E.classify(xm(n)), xm(n), m) for _ in range(5)]
        check(f"{tgt['id']}：{n}（真實，是另一關）-> 先等、最後停，不點", acts[-1]["kind"] == "stop"
              and all(x["kind"] in ("wait", "stop") for x in acts), acts[-1])

# 危險不點：接關／寶珠畫面
_it = json.load(open(os.path.join(ROOT, "tools", "fixtures", "training", "live1119", "iphone7_continue_orbs.vision.json"), encoding="utf-8"))
for tgt in (KING, QUEEN, BEAST):
    sc, a = act(_it, M(tgt))
    check(f"{tgt['id']}：選單中看到接關／寶珠 -> 停止、不點", sc == "danger" and a["kind"] == "stop" and a.get("fatal"), f"{sc} {a}")
    sc, a = act(_it, M(tgt, battled=True))
    check(f"{tgt['id']}：戰鬥中跳出接關窗 -> 打輸、不點", a["kind"] == "lost", f"{sc} {a}")

# 限制冒險彈窗（真實 22_beast_open：〔設定 (0.277, 0.672)〕〔取消 (0.719, 0.672)〕；按取消後 23_beast_cancel）
SET_X = 0.277


def not_setting(a):
    return a["kind"] != "tap" or (a["x"] > 0.5 and "設定" not in a["why"].replace("不按「設定」", ""))


check("限制冒險（真實）-> limited_quest；清單上的「限制-女5以下限定」橫幅不算",
      E.classify(xm("22_beast_open")) == "limited_quest"
      and all(E.classify(xm(n)) == "event_list" for n in ("21_list_beast", "list_p3", "23_beast_cancel", "16_list_king")))
for tgt in (BEAST, KING):
    m = M(tgt)
    sc, a1 = act(xm("22_beast_open"), m)
    sc2, a2 = act(xm("23_beast_cancel"), m)
    check(f"限制冒險（真實，目標 {tgt['id']}）-> 只點「取消」、回清單後停（原因寫★5 以下好友幫手）",
          near(a1, 0.719, 0.672, 0.005) and not_setting(a1) and a1.get("keep") == "limited_quest"
          and a2["kind"] == "stop" and "★5" in a2["why"] and "好友幫手" in a2["why"], (a1, a2))
m = M(BEAST)
acts = [E.step("limited_quest", xm("22_beast_open"), m) for _ in range(4)]
check("限制冒險：按了取消視窗還在 -> 最多再按一次、之後停，全程不點設定",
      [x["kind"] for x in acts[:3]] == ["tap", "tap", "stop"] and all(not_setting(x) for x in acts), acts)
_noc = [i for i in xm("22_beast_open") if i["text"] != "取消"]       # 手動重建：拿掉「取消」（只剩「設定」）
m = M(BEAST)
acts = [E.step(E.classify(_noc), _noc, m) for _ in range(E.LIMITED_WAIT_MAX + 2)]
check("限制冒險（拿掉取消，手動重建）-> 仍是限制冒險、等幾張後停，絕不點設定、不推位置",
      E.classify(_noc) == "limited_quest" and acts[-1]["kind"] == "stop" and not any(x["kind"] == "tap" for x in acts), acts)
_sw2 = [dict(i, x=1 - i["x"]) if i["text"] in ("設定", "取消") else i for i in xm("22_beast_open")]   # 手動重建：左右對調
check("限制冒險（左右對調，手動重建）-> 不點左邊的「取消」", not any(x["kind"] == "tap" for x in
      [E.step("limited_quest", _sw2, M(BEAST)) for _ in range(3)]))
check("限制冒險：不會被當成一般彈窗（popup／info_popup 會點 OK 類按鈕）", E.classify(xm("22_beast_open")) not in ("popup", "info_popup"))
# 整段重播（play_stage）：清單 -> 展開聖夜獸 -> 限制冒險只按取消 -> 停
dev = FakeDev([xm("21_list_beast"), xm("21_list_beast"), xm("22_beast_open"), xm("23_beast_cancel")])
try:
    F.play_stage(dev, {"target": BEAST}, "", screens=E, timeout_s=900, stopped_fn=lambda: False, log_fn=lambda m_: None)
    r = "沒有停"
except BL.RoundFailed as e:
    r = str(e)
check("限制冒險整段重播（真實）：展開聖夜獸 -> 只按取消 -> 停，沒有任何一下在左半邊（設定）",
      "★5" in r and len(dev.taps) == 2 and "展開" in dev.taps[0][2] and near({"kind": "tap", "x": dev.taps[1][0], "y": dev.taps[1][1]}, 0.719, 0.672, 0.005)
      and not any(abs(t[0] - SET_X) < 0.1 and abs(t[1] - 0.672) < 0.03 for t in dev.taps), (r, dev.taps))

print("\nALL TESTS PASSED" if not FAILS else f"\n{len(FAILS)} FAILED")
sys.exit(1 if FAILS else 0)
