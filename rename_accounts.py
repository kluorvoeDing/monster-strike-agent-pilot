"""
小帳改暱稱：遊戲內暱稱、手機上的帳號資料夾（MSSwitch 顯示的名字）、Mac 的帳號清單與帳本一起改。
對照表：msctl/rename_plan.csv（分類、舊暱稱、新暱稱、舊資料夾、新資料夾），可以自己改。

遊戲內流程（2026-11-07 使用者在 iPhone 8 示範，tools/fixtures/rename/demo）：
  主選單 → 底部「彈珠好手」→ 上方「彈珠好手」分頁 → 名字列右上的鉛筆 →「變更彈珠好手情報」名字左邊的鉛筆
  →「變更暱稱」框：點輸入框 → 切到英文鍵盤 → 刪掉舊名字 → 打新名字（字母、再切 123 打數字）→ OK
  改名不花寶珠；出現寶珠、購買等字樣就整個停。

用法：
  python3 rename_accounts.py                    接上幾台小帳就用幾台，照對照表把還沒改的改完
  python3 rename_accounts.py --phones iphone8   只用指定的手機
  python3 rename_accounts.py --only A01         只改這一個（新暱稱）
  python3 rename_accounts.py --once             每台只改 1 個（實測用）
  python3 rename_accounts.py --folders-only     只補改資料夾／帳本（遊戲內已經改好的）
手機上有還沒存回的變動（例如你手動換了隊伍）：那一台停下來，不覆蓋、不換下一個帳號。
停止：建立 rename.stop 檔。進度記在 rename_ledger.json，中斷後重跑會接著做。
"""
import csv
import datetime
import json
import os
import re
import subprocess
import sys
import threading
import time
import traceback
from typing import Any, Dict, List, Optional

import account_runner as R
import bond_screens as S
from bond_devices import MSCTL_DIR, open_device
from ms.core import cli as CLI

HERE = os.path.dirname(os.path.abspath(__file__))
PLAN = os.path.join(MSCTL_DIR, "rename_plan.csv")
LEDGER = os.path.join(HERE, "rename_ledger.json")
LOG = os.path.join(HERE, "rename.log")
STOPFILE = os.path.join(HERE, "rename.stop")
SMALLS = ("iphone8", "iphonexs")      # 2026-12-16 iPhone XS 取代 iPhone 7
ROUND_TIMEOUT_S = 240
TW = datetime.timezone(datetime.timedelta(hours=8))

STOP = threading.Event()
_lock = threading.RLock()     # apply_folder 會在持有鎖時再呼叫 log()／mark()，要可重入
CLAIMED: set = set()


def log(msg: str) -> None:
    line = f"[{datetime.datetime.now(TW):%Y-%m-%d %H:%M:%S}] {msg}"
    print(line, flush=True)
    with _lock, open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def jload(path: str, default: Any) -> Any:
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def jsave(path: str, data: Any) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def load_plan() -> List[Dict[str, str]]:
    with open(PLAN, encoding="utf-8-sig") as f:
        return [r for r in csv.DictReader(f) if r.get("新暱稱") and r.get("舊資料夾")]


# ---------- 鍵盤（iPhone 7／8 的 375×667，2026-11-07 截圖量的位置，螢幕比例） ----------
# iPhone XS（375×812）的位置 2026-12-16 實機量（LAYOUT["iphonexs"]，tools/fixtures/xs_1216/rename_*，tools/test_xs_rename.py）；
# 2026-12-22 A03 用「同名改同名」把整段點擊走完（改名框 → 清空 → 打字 → OK →「已變更暱稱。」→ 主選單）。main() 還沒開放 XS：
# 帳本裡舊的紀錄沒有 iphonexs，一開放就會對 XS 逐筆補改資料夾（folder_topup_rows），要先決定怎麼補，再從 NOT_MEASURED 拿掉
NOT_MEASURED = {"iphonexs": "iPhone XS 還沒開放改暱稱：點擊位置已實測（2026-12-22 同名改同名），但舊帳本的資料夾補改還沒處理"}
KEY_ROWS = {0.721: "qwertyuiop", 0.801: "asdfghjkl", 0.881: "zxcvbnm"}
KEY_X = {0.721: [0.048, 0.148, 0.252, 0.351, 0.450, 0.548, 0.649, 0.748, 0.850, 0.949],
         0.801: [0.099, 0.200, 0.299, 0.400, 0.501, 0.600, 0.697, 0.800, 0.900],
         0.881: [0.199, 0.299, 0.399, 0.499, 0.601, 0.703, 0.800]}
DIGIT_X = [0.047, 0.151, 0.249, 0.349, 0.448, 0.549, 0.651, 0.749, 0.851, 0.950]   # 1～9、0（數字頁第一列）
SHIFT = (0.063, 0.881)
BACKSPACE_EN = (0.936, 0.881)        # 英文／數字鍵盤
BACKSPACE_ZY = (0.953, 0.903)        # 注音鍵盤
GLOBE = (0.187, 0.965)               # 切換輸入法
MODE_KEY = (0.063, 0.963)            # 「123」或「ABC」
DONE_KEY = (0.877, 0.963)            # 「done／完成」：收起鍵盤（鍵盤開著時按 OK 只會收鍵盤，2026-11-07 17:45 實測）
PENCIL_CARD_ROW = (0.921, 0.585)     # 彈珠好手頁：名字列右上的鉛筆
PENCIL_NAME_GAP = 0.04               # 變更情報頁：鉛筆在名字文字左緣再往左 0.04（示範：文字左緣 0.32 → 鉛筆 0.28）
TAB_Y = 0.95                         # 底部分頁：點圖示（標籤 y − 0.036）；iPhone 7／8 的值，每台的值看 S.tab_bar（mem["dev"]）

# 每台的位置（螢幕比例）。iphone8＝上面的常數原封不動；沒列的裝置（iphone7、None）也用 iphone8（同 S.tab_bar 的慣例）。
_L8: Dict[str, Any] = {
    "key_rows": KEY_ROWS, "key_x": KEY_X, "digit_x": DIGIT_X, "digit_y": 0.721,
    "shift": SHIFT, "backspace_en": BACKSPACE_EN, "backspace_zy": BACKSPACE_ZY,
    "globe": GLOBE, "mode_key": MODE_KEY, "done_key": DONE_KEY,
    "kb_bottom_y": 0.94,                 # keyboard_kind：只看這條線以下的字（space／done／ABC／空格／完成）
    "field_band": (0.465, 0.515),        # field_text：輸入框的字
    "field_tap": (0.45, 0.489),          # 點輸入框
    "ok_band": (0.52, 0.59),             # 找「OK」
    "pencil_card_row": PENCIL_CARD_ROW,
    "name_band": (0.29, 0.35),           # 變更情報頁：名字文字的 y 範圍
    "pencil_fallback": (0.28, 0.319),    # 名字沒讀到時的鉛筆
    "player_tab_fallback": (0.168, 0.262),
    "shift_first": False,                # iPhone 7／8 空框會自動大寫：不先按 Shift
}
# iPhone XS 2026-12-16 實機量（英文鍵盤沒有預測列；tools/fixtures/xs_1216/rename_*、scratchpad taps.log）：
# 變更暱稱框：輸入框中心 (0.45, 0.434)、y 0.415～0.453；OK 中心 (0.498, 0.487)、y 0.468～0.505
# ——iPhone 8 的「點輸入框」(0.45, 0.489) 在 XS 上正好是 OK，field_text 的 0.465～0.515 在 XS 也會讀到「OK.」。
# 鍵盤底列（123／space／done）y 0.877～0.883；注音的刪除鍵比英文低。空框不會自動大寫：大寫要先按 Shift。
_LXS: Dict[str, Any] = {
    "key_rows": {0.677: "qwertyuiop", 0.744: "asdfghjkl", 0.810: "zxcvbnm"},
    "key_x": {0.677: [0.049, 0.150, 0.250, 0.350, 0.450, 0.550, 0.650, 0.750, 0.850, 0.950],
              0.744: [0.099, 0.199, 0.299, 0.399, 0.500, 0.600, 0.700, 0.800, 0.900],
              0.810: [0.199, 0.299, 0.399, 0.500, 0.600, 0.700, 0.800]},
    "digit_x": [0.049, 0.150, 0.250, 0.350, 0.450, 0.550, 0.650, 0.750, 0.850, 0.950], "digit_y": 0.677,
    "shift": (0.064, 0.810), "backspace_en": (0.934, 0.810), "backspace_zy": (0.954, 0.828),
    "globe": (0.110, 0.951), "mode_key": (0.124, 0.877), "done_key": (0.875, 0.877),
    "kb_bottom_y": 0.86,
    "field_band": (0.41, 0.46),
    "field_tap": (0.45, 0.434),
    "ok_band": (0.47, 0.51),
    "pencil_card_row": (0.921, 0.511),
    "name_band": (0.275, 0.32),          # 名字 y 0.295；上面 0.262 是稱號的鉛筆、下面 0.346 是「變更稱號」，都不能選
    "pencil_fallback": (0.281, 0.293),
    "player_tab_fallback": (0.168, 0.248),   # XS 彈珠好手卡上「彈珠好手」分頁標籤 y 0.248（rename_player_card）；只在 OCR 沒讀到時用
    "shift_first": True,
}
LAYOUT: Dict[str, Dict[str, Any]] = {"iphone8": _L8, "iphonexs": _LXS}


def layout(dev: Optional[str] = None) -> Dict[str, Any]:
    """這台的改暱稱位置；dev 沒給或沒列＝iPhone 7／8。"""
    return LAYOUT.get(dev or "", _L8)


def key_pos(ch: str, dev: Optional[str] = None) -> Optional[tuple]:
    L = layout(dev)
    c = ch.lower()
    for y, row in L["key_rows"].items():
        if c in row:
            return L["key_x"][y][row.index(c)], y
    return None


def digit_pos(ch: str, dev: Optional[str] = None) -> tuple:
    L = layout(dev)
    return L["digit_x"][(int(ch) - 1) % 10], L["digit_y"]


def keyboard_kind(items: List[S.Item], dev: Optional[str] = None) -> Optional[str]:
    """zy＝注音、letters＝英文字母頁、digits＝數字頁、None＝沒有鍵盤。"""
    bottom = [S.norm(i["text"]) for i in items if i["y"] > layout(dev)["kb_bottom_y"]]
    if "空格" in bottom or "完成" in bottom:
        return "zy"
    if "space" in [b.lower() for b in bottom] or "done" in [b.lower() for b in bottom]:
        if "ABC" in [b.upper() for b in bottom]:
            return "digits"
        return "letters"
    return None


def same_name(shown: str, want: str) -> bool:
    """OCR 讀名字：數字位置的 O／o 當 0、l／I 當 1；字母大小寫要對。"""
    a = S.norm(shown)
    if len(a) != len(want):
        return False
    for x, y in zip(a, want):
        if y.isdigit():
            x = {"O": "0", "o": "0", "l": "1", "I": "1", "|": "1"}.get(x, x)
        if x != y:
            return False
    return True


def field_text(items: List[S.Item], dev: Optional[str] = None) -> str:
    """「變更暱稱」輸入框裡目前的字（iPhone 7／8 框在 y≈0.489，XS 在 0.434）。"""
    y0, y1 = layout(dev)["field_band"]
    c = [i for i in items if y0 <= i["y"] <= y1 and i["x"] < 0.8]
    return S.norm(c[0]["text"]) if c else ""


# ---------- 畫面判斷（純函式，tools/test_rename_nav.py 用示範截圖測） ----------
def screen_of(items: List[S.Item]) -> str:
    txt = "".join(S.norm(i["text"]) for i in items)
    base = S.classify(items)
    if base == "danger":
        return "danger"
    if "變更暱稱" in txt and "請輸入您的名字" in txt:
        return "name_dialog"
    if "變更彈珠好手情報" in txt:
        return "player_edit"
    if any(S.norm(i["text"]) == "彈珠好手" and 0.15 < i["y"] < 0.22 for i in items) and S.has(items, "戰績"):
        return "player_card" if ("讚貼圖" in txt or "MONSTERSTRIKE" in txt.upper()) else "player_other"
    if sum(1 for i in items if S.norm(i["text"]) in ("時鐘", "工具程式", "檔案", "Sileo", "尋找", "設定", "相機")) >= 2:
        return "ios_home"
    return base


def tab(items: List[S.Item], name: str, x_default: float, dev: Optional[str] = None) -> S.Action:
    tap_y, y0 = S.tab_bar(dev)        # dev 沒給＝iPhone 7／8（0.95, 0.95）
    it = S.find(items, name, y0=y0)
    return S.tap((it["x"] if it else x_default, tap_y), f"底部分頁：{name}")


def rename_step(items: List[S.Item], mem: Dict[str, Any], new: str) -> S.Action:
    sc = screen_of(items)
    mem["screen"] = sc
    header = S.header_name(items, mem.get("dev"))
    if header:
        mem["header"] = header
    renamed = bool(header and same_name(header, new))
    if renamed:
        mem["renamed"] = True
    if sc == "danger":
        return S.stop("危險畫面（寶珠／購買／接關）：不點、全部停止", fatal=True)

    if sc == "home":
        mem["seen_home"] = True
        if mem.get("renamed"):
            return {"kind": "done", "why": f"主選單顯示 {header}"}
        mem["home_n"] = mem.get("home_n", 0) + 1
        if mem.get("player_taps") and mem["home_n"] < 3:
            return S.wait("剛點了彈珠好手，等畫面切換")
        mem["home_n"] = 0
        mem["player_taps"] = mem.get("player_taps", 0) + 1
        if mem["player_taps"] > 4:
            return S.stop("點了 4 次「彈珠好手」都沒進去")
        return tab(items, "彈珠好手", 0.915, mem.get("dev"))

    if sc in ("player_card", "player_other", "player_edit", "name_dialog"):
        mem["seen_home"] = True
        if mem.get("renamed"):
            return tab(items, "主選單", 0.087, mem.get("dev"))          # 改好了：變更暱稱框不會自己關，直接點底部「主選單」回去（示範也是這樣）
    L = layout(mem.get("dev"))
    if sc == "player_other":
        b = S.find(items, "彈珠好手", y0=0.24, y1=0.29)
        return S.tap(b or L["player_tab_fallback"], "彈珠好手頁：切到「彈珠好手」分頁")
    if sc == "player_card":
        mem["pencil1"] = mem.get("pencil1", 0) + 1
        if mem["pencil1"] > 4:
            return S.stop("名字列的鉛筆點了 4 次都沒進到變更情報")
        return S.tap(L["pencil_card_row"], "彈珠好手卡：名字列右上的鉛筆")
    if sc == "player_edit":
        mem["pencil2"] = mem.get("pencil2", 0) + 1
        if mem["pencil2"] > 4:
            return S.stop("名字旁的鉛筆點了 4 次都沒打開變更暱稱")
        ny0, ny1 = L["name_band"]
        row = next((i for i in items if ny0 <= i["y"] <= ny1 and 0.3 <= i["x"] <= 0.75), None)
        x, y = (row["x"] - row.get("w", 0.2) / 2 - PENCIL_NAME_GAP, row["y"]) if row else L["pencil_fallback"]
        return S.tap((max(0.25, min(x, 0.31)), y), "變更情報：名字旁的鉛筆")
    if sc == "name_dialog":
        return type_step(items, mem, new)

    # ---- 登入前後的其他畫面（同任選徽章腳本） ----
    if sc == "ios_home":
        mem["ios_looks"] = mem.get("ios_looks", 0) + 1
        return S.stop("遊戲一直沒有開起來") if mem["ios_looks"] >= 20 else S.wait("遊戲還沒開起來")
    if mem.get("gacha_return") and sc not in ("gacha_promo",):
        mem["promo_back"] = mem.get("promo_back", 0) + 1
        return S.stop("轉蛋推廣：回不到主選單") if mem["promo_back"] > 4 else tab(items, "主選單", 0.087, mem.get("dev"))
    if sc == "title":
        return S.tap((0.5, 0.55), "標題畫面：點一下開始")
    if sc in ("blank", "unknown") and not mem.get("seen_home"):
        return S.tap((0.5, 0.55), "開場動畫：點中央跳過")
    if sc == "menu_other":
        mem["seen_home"] = True
        mem["stray"] = mem.get("stray", 0) + 1
        if mem["stray"] >= 3:
            mem["stray"] = 0
            b = S.ok_button(items)
            if b and mem.get("stray_ok", 0) < 3:
                mem["stray_ok"] = mem.get("stray_ok", 0) + 1
                return S.tap(b, "其他選單頁的說明：OK")
            mem["stray_back"] = mem.get("stray_back", 0) + 1
            return S.stop("一直停在其他選單頁") if mem["stray_back"] > 4 else tab(items, "主選單", 0.087, mem.get("dev"))
        return S.wait("選單過場")
    a = S.common_step(sc, items, mem)
    return a or S.wait(f"等畫面（{sc}）")


def type_step(items: List[S.Item], mem: Dict[str, Any], new: str) -> S.Action:
    """「變更暱稱」框：輸入框 → 英文鍵盤 → 清空 → 逐字打 → 核對 → OK。每一步都看畫面再決定。"""
    dev = mem.get("dev")
    L = layout(dev)
    kb = keyboard_kind(items, dev)
    text = field_text(items, dev)
    mem["type_n"] = mem.get("type_n", 0) + 1
    if mem["type_n"] > 60:
        return S.stop("打字超過 60 步還沒打好")
    oy0, oy1 = L["ok_band"]
    ok = S.find(items, "OK", y0=oy0, y1=oy1) or next((i for i in items if S.norm(i["text"]).upper().startswith("OK") and oy0 < i["y"] < oy1), None)
    if mem.get("ok_tapped"):
        mem["after_ok"] = mem.get("after_ok", 0) + 1
        if mem["after_ok"] == 6 and ok and same_name(text, new) and mem.get("ok_taps", 0) < 2:
            mem["ok_taps"] = mem.get("ok_taps", 0) + 1
            return S.tap(ok, f"變更暱稱：名字還沒變，再按一次 OK（{new}）")
        if mem["after_ok"] > 12:
            return S.stop(f"按了 OK 但名字沒有變成 {new}（畫面上是 {mem.get('header')}）")
        return S.wait("按了 OK，等連線")
    if same_name(text, new):
        if kb is not None:
            mem["done_taps"] = mem.get("done_taps", 0) + 1
            if mem["done_taps"] > 3:
                return S.stop("鍵盤收不起來")
            return S.tap(L["done_key"], "名字打好了，先收起鍵盤")
        if not ok:
            return S.wait("名字打好了，找 OK")
        mem["ok_tapped"] = True
        mem["ok_taps"] = 1
        return S.tap(ok, f"變更暱稱：OK（{new}）")
    if kb is None:
        mem["field_taps"] = mem.get("field_taps", 0) + 1
        if mem["field_taps"] > 4:
            return S.stop("點輸入框 4 次都沒出現鍵盤")
        return S.tap(L["field_tap"], "變更暱稱：點輸入框")
    if kb == "zy":
        if text:
            mem.pop("shift_at", None)
            bz = L["backspace_zy"]
            return {"kind": "hold", "x": bz[0], "y": bz[1], "ms": 2500, "why": "注音鍵盤：按住刪除鍵清掉舊名字"}
        mem["globe"] = mem.get("globe", 0) + 1
        if mem["globe"] > 4:
            return S.stop("切了 4 次輸入法都不是英文鍵盤")
        return S.tap(L["globe"], "切換輸入法（要英文鍵盤）")
    # 英文或數字鍵盤
    want_prefix_ok = text and all(same_name(text[:k], new[:k]) for k in range(1, len(text) + 1)) and len(text) < len(new)
    if text and not want_prefix_ok:
        if text.lower() == new[:len(text)].lower() and len(text) <= len(new):
            # 大小寫不對（例如自動大寫沒觸發）：刪最後一個字，按 Shift 再打
            mem["case_fix"] = mem.get("case_fix", 0) + 1
            if mem["case_fix"] > 3:
                return S.stop("大寫字母一直打不出來")
            # 輸入框空著時 iOS 可能已經自動大寫，按 Shift 反而變小寫：第 1 次修正按 Shift，第 2 次不按，輪流試
            # （XS 空框不會自動大寫：每次都按 Shift）
            mem["need_shift"] = True if L["shift_first"] else mem["case_fix"] % 2 == 1
            mem.pop("shift_at", None)
            return S.tap(L["backspace_en"], "刪掉大小寫不對的字")
        mem["clears"] = mem.get("clears", 0) + 1
        if mem["clears"] > 4:
            return S.stop(f"輸入框一直清不乾淨（{text}）")
        mem.pop("shift_at", None)
        be = L["backspace_en"]
        return {"kind": "hold", "x": be[0], "y": be[1], "ms": 2500, "why": f"按住刪除鍵清掉「{text}」"}
    ch = new[len(text)]
    if ch.isdigit():
        if kb != "digits":
            return S.tap(L["mode_key"], "切到數字鍵盤（123）")
        x, y = digit_pos(ch, dev)
        return S.tap((x, y), f"打「{ch}」")
    if kb != "letters":
        return S.tap(L["mode_key"], "切回字母鍵盤（ABC）")
    pos = key_pos(ch, dev)
    if not pos:
        return S.stop(f"不會打這個字：{ch}（新暱稱只能用英文字母和數字）")
    need = mem.pop("need_shift", False)          # 照舊：不管這個字是不是大寫都拿掉
    # XS（shift_first）空框不會自動大寫：每個大寫字母先按一次 Shift；shift_at 記按過的位置，下一張畫面字數沒變就直接打，不會再按一次把 Shift 關掉
    if ch.isupper() and (need or (L["shift_first"] and mem.get("shift_at") != len(text))):
        if L["shift_first"]:
            mem["shift_at"] = len(text)
        return S.tap(L["shift"], "按 Shift（要大寫）")
    return S.tap(pos, f"打「{ch}」")


# ---------- 資料夾與帳本 ----------
def q(path: str) -> str:
    return "'" + path.replace("'", "'\\''") + "'"


def rename_folder_on(host: str, old: str, new: str) -> None:
    import msctl
    base = msctl.ACCOUNTS
    cmd = (f"cd {q(base)} && if [ -d {q(new)} ] && [ -d {q(old)} ]; then echo both; "
           f"elif [ -d {q(new)} ]; then echo exists; "
           f"elif [ -d {q(old)} ]; then mv {q(old)} {q(new)} && echo moved; else echo missing; fi")
    r = subprocess.run(["ssh", host, cmd], capture_output=True, text=True, errors="replace", timeout=20)
    out = r.stdout.strip()
    if out == "both":
        raise RuntimeError(f"{host} 新舊資料夾都在（{old}、{new}），不動它，請手動確認")
    if r.returncode != 0 or out not in ("moved", "exists"):
        raise RuntimeError(f"{host} 改資料夾失敗（{out or r.stderr.strip()}）：{old}")


def update_mac_records(row: Dict[str, str]) -> None:
    """accounts.json、刷羈絆／任選徽章帳本、目前帳號記錄、待同步清單，把舊資料夾換成新的。"""
    import msctl
    old, new, nick = row["舊資料夾"], row["新資料夾"], row["新暱稱"]
    acc_path = os.path.join(MSCTL_DIR, "accounts.json")
    acc = jload(acc_path, {})
    if old in acc:
        rec = acc.pop(old)
        rec.update(path=new, prev_name=rec.get("name"), name=nick)
        acc[new] = rec
        jsave(acc_path, acc)
    gl = os.path.join(HERE, "gacha_signin_ledger.json")
    g = jload(gl, {})
    for day in g.values():
        if old in day:
            day[new] = day.pop(old)
            day[new]["name"] = nick
    jsave(gl, g)
    bl = os.path.join(HERE, "bond_ledger.json")
    b = jload(bl, {})
    for day in b.values():
        for k in list(day):
            r = day[k]
            if r.get("path") == old:
                r.update(path=new, name=nick)
            if k == f"path:{old}":
                day[f"path:{new}"] = day.pop(k)
    jsave(bl, b)
    for host, ph in msctl.PHONES.items():
        msctl.Phone(host).rename_left(old, new)       # 離開紀錄的帳號也跟著改
        st = os.path.join(MSCTL_DIR, ph["state"])
        if os.path.exists(st) and open(st, encoding="utf-8").read().strip() == old:
            with open(st, "w", encoding="utf-8") as f:
                f.write(new)
    pend = msctl._pending_load()
    for x in pend:
        if x.get("account") == old:
            x["account"] = new
    msctl._pending_save(pend)


def apply_folder(row: Dict[str, str]) -> bool:
    """兩台手機的資料夾都改；沒接上的那台記著，下次再補。Mac 的記錄改一次。"""
    import msctl
    led = jload(LEDGER, {})
    rec = led.setdefault(row["新暱稱"], {})
    # 全部手機都接上才改（只改一台的話，另一台之後同步會用新名字建出重複的帳號）
    missing = [h for h in msctl.PHONES if h not in rec.get("folders", []) and not msctl.Phone(h).reachable()]
    if missing:
        log(f"{'、'.join(missing)} 沒接上（只要插 USB，不用開遊戲），資料夾和帳本先不改，之後重跑會補：{row['舊資料夾']}")
        return False
    for host in msctl.PHONES:
        if host in rec.get("folders", []):
            continue
        rename_folder_on(host, row["舊資料夾"], row["新資料夾"])
        rec.setdefault("folders", []).append(host)
        log(f"[{host}] 資料夾 {row['舊資料夾']} → {row['新資料夾']}")
    if not rec.get("mac"):
        update_mac_records(row)
        rec["mac"] = True
    with _lock:
        led[row["新暱稱"]] = rec
        jsave(LEDGER, led)
    msctl.push_status(log)       # MSSwitch 的進度檔換成新資料夾名稱
    return True


def mark(row: Dict[str, str], **kw: Any) -> None:
    with _lock:
        led = jload(LEDGER, {})
        led.setdefault(row["新暱稱"], {}).update(kw)
        jsave(LEDGER, led)


# ---------- 執行 ----------
def run_account(dev, row: Dict[str, str]) -> None:
    new = row["新暱稱"]
    mem: Dict[str, Any] = {"dev": dev.name}     # 底部分頁位置每台不同（S.tab_bar）
    t0 = time.time()
    unknown = 0
    while not STOP.is_set():
        if time.time() - t0 > ROUND_TIMEOUT_S:
            dev.keep("rename_timeout")
            raise RuntimeError("超過 4 分鐘還沒改好")
        items = dev.look()
        act = rename_step(items, mem, new)
        unknown = unknown + 1 if mem["screen"] == "unknown" and mem.get("seen_home") else 0
        if unknown >= 15:
            dev.keep("rename_unknown")
            raise RuntimeError("連續 15 次認不出畫面")
        k = act["kind"]
        if k == "stop":
            dev.keep("rename_stop")
            if act.get("fatal"):
                STOP.set()
            raise RuntimeError(act["why"])
        if k == "done":
            return
        if k == "tap":
            dev.tap(act["x"], act["y"], act["why"])
            time.sleep(0.8 if mem["screen"] == "name_dialog" else 1.2)
        elif k == "hold":
            dev.hold(act["x"], act["y"], act["ms"], act["why"])
            time.sleep(0.6)
        else:
            time.sleep(1.0)
    raise RuntimeError("已停止")


def todo(only: Optional[str]) -> List[Dict[str, str]]:
    led = jload(LEDGER, {})
    rows = [r for r in load_plan() if not led.get(r["新暱稱"], {}).get("game")]
    return [r for r in rows if r["新暱稱"] == only] if only else rows


def phone_loop(dev, once: bool, only: Optional[str]) -> None:
    import msctl
    phone = dev.m
    fails = 0
    just_saved = False
    tried: set = set()
    while not STOP.is_set():
        with _lock:
            row = next((r for r in todo(only) if r["新暱稱"] not in CLAIMED and r["新暱稱"] not in tried
                        and r["舊資料夾"] not in R.NO_RECLAIM), None)
            if row:
                CLAIMED.add(row["新暱稱"])
        if not row:
            log(f"[{dev.name}] 沒有要改的帳號了")
            return
        tried.add(row["新暱稱"])
        log(f"[{dev.name}] ===== {row['舊資料夾']} → {row['新暱稱']} =====")
        switched = False
        try:
            phone.switch(row["舊資料夾"], save_current=not just_saved, if_changed="stop")
            switched = True
            just_saved = False
            time.sleep(4)
            run_account(dev, row)
        except Exception as e:
            if getattr(e, "stale", False):      # 只是這台的是舊存檔：跳過，不歸還認領（這一輪不會再領到），換下一個帳號
                R.note_skip(dev.name, row["舊資料夾"], e, log)
                continue
            if getattr(e, "untouched", False):
                # 手機上的存檔沒有覆蓋、沒開始改：進度檔不寫、遊戲和帳號記錄不動、不換下一個帳號，這台停止
                with _lock:
                    CLAIMED.discard(row["新暱稱"])
                R.note_untouched(dev.name, e, log)
                return
            log(f"[{dev.name}] 失敗：{e}（不存回）")
            mark(row, error=str(e))
            phone.kill_game()
            if switched:
                R.mark_left(dev.name, phone, row["舊資料夾"], log)     # 遊戲內還沒改成功，資料夾還是舊名字
            if os.path.exists(phone.state):
                os.remove(phone.state)
            fails += 1
            if fails >= 3:
                log(f"[{dev.name}] 連續 3 個帳號失敗，全部停止")
                STOP.set()
            with _lock:
                CLAIMED.discard(row["新暱稱"])
            if once:
                return
            continue
        try:
            phone.saveback(row["舊資料夾"])
        except Exception as e:          # 帳號記錄留著、不記離開紀錄：下次換帳號會被擋下來，進度不會被蓋掉
            raise R.save_failed(dev.name, phone, row["舊資料夾"], e, log) from e
        just_saved = True
        fails = 0
        mark(row, game=True, error=None, time=datetime.datetime.now(TW).strftime("%m-%d %H:%M"))
        log(f"[{dev.name}] 遊戲內已改成 {row['新暱稱']}")
        R.sync_safe(dev, row["舊資料夾"], phone, msctl.sync_after_saveback, log)
        with _lock:
            try:
                apply_folder(row)
            except Exception as e:
                log(f"[{dev.name}] 資料夾／帳本改名失敗（遊戲內已改好，之後用 --folders-only 補）：{e}")
            if os.path.exists(phone.state):
                with open(phone.state, encoding="utf-8") as f:
                    cur = f.read().strip()
                if cur == row["舊資料夾"]:
                    with open(phone.state, "w", encoding="utf-8") as f:
                        f.write(row["新資料夾"])
            CLAIMED.discard(row["新暱稱"])
        if once:
            return


def reachable(name: str) -> bool:
    import msctl
    p = msctl.PHONES.get(name)
    ids = subprocess.run(["idevice_id", "-l"], capture_output=True, text=True).stdout.split()
    if not p or p["udid"] not in ids:
        return False
    r = subprocess.run(["ssh", "-o", "ConnectTimeout=5", "-o", "BatchMode=yes", name, "echo ok"], capture_output=True, text=True)
    return r.stdout.strip() == "ok"


def check_args(args: List[str]) -> None:
    CLI.check(args, ("--phones", "--only"), ("--once", "--folders-only"))


def folder_topup_rows(led: Dict[str, Any], plan: List[Dict[str, str]], want: List[str], phones: Any) -> List[Dict[str, str]]:
    """開始時要補改資料夾的列：遊戲內已改好，而且
    - Mac 記錄還沒改（mac 不是 True）：照舊 apply_folder 全部手機一起改（只改一台，之後同步會建出重複帳號）；
    - Mac 記錄改好了：只看這次要用的手機（want ∩ phones）有沒有都在 folders 裡（子集合，不是相等）。
      2026-12-16 iPhone XS 取代 iPhone 7：帳本裡 79 筆都是 {iphone8, iphone7}，XS 是換好名字之後才加入的；
      用「相等」會每次啟動都對 XS 補 79 次（ssh 檢查、mv、push_status），只跑 iPhone 8 時也一樣。"""
    use = set(want) & set(phones)
    out = []
    for row in plan:
        r = led.get(row["新暱稱"], {})
        if r.get("game") and (not r.get("mac") or not use <= set(r.get("folders", []))):
            out.append(row)
    return out


def main() -> None:
    check_args(sys.argv[1:])
    if MSCTL_DIR not in sys.path:
        sys.path.insert(0, MSCTL_DIR)
    import msctl
    # 改暱稱會改帳號資料夾名稱：一定要獨佔，其他每日腳本都不能同時跑
    for pat in ("farm_bond.py", "gacha_signin.py", r"[Pp]ython[0-9.]* .*farm_training\.py", "hero_check.py", "friend_links.py"):
        if subprocess.run(["pgrep", "-f", pat], capture_output=True).returncode == 0:
            log(f"{pat} 正在跑（會用同一批手機換帳號），這次不啟動")
            return
    once = "--once" in sys.argv
    only = sys.argv[sys.argv.index("--only") + 1] if "--only" in sys.argv else None
    want = sys.argv[sys.argv.index("--phones") + 1].split(",") if "--phones" in sys.argv else list(SMALLS)
    bad = [n for n in want if n in NOT_MEASURED]
    if bad and "--phones" in sys.argv:     # 明確指定 XS：什麼都還沒做（沒補資料夾、沒連手機）就停
        raise SystemExit("；".join(NOT_MEASURED[n] for n in bad) + "。請改用 --phones iphone8")
    for n in bad:                          # 沒指定（預設兩台）：XS 不用，其他照常
        log(f"[{n}] {NOT_MEASURED[n]}，這次不用這台")
    want = [n for n in want if n not in NOT_MEASURED]
    if os.path.exists(STOPFILE):
        os.remove(STOPFILE)

    # 先補：遊戲內已改好、但資料夾或帳本還沒改的
    for row in folder_topup_rows(jload(LEDGER, {}), load_plan(), want, msctl.PHONES):
        try:
            apply_folder(row)
        except Exception as e:
            log(f"補改資料夾失敗：{e}")
    if "--folders-only" in sys.argv:
        log("===== 只補資料夾，結束 =====")
        msctl.push_status(log)
        return

    def watch() -> None:
        while not STOP.is_set():
            if os.path.exists(STOPFILE):
                log("收到停止")
                STOP.set()
            time.sleep(1)
    threading.Thread(target=watch, daemon=True).start()

    phones = [n for n in SMALLS if n in want and reachable(n)]
    log(f"===== 改暱稱開始：{'、'.join(phones) or '沒有手機'}；待改 {len(todo(only))} 個 =====")
    if not phones:
        return
    msctl.sync_pending(log_fn=log)
    threads = []
    for n in phones:
        d = open_device(n, log)
        t = threading.Thread(target=lambda d=d: _guard(d, once, only), name=n)
        threads.append(t)
        t.start()
    for t in threads:
        t.join()
    led = jload(LEDGER, {})
    done = sum(1 for r in load_plan() if led.get(r["新暱稱"], {}).get("game"))
    msctl.push_status(log)
    log(R.end_line(f"改暱稱結束：遊戲內已改 {done} / {len(load_plan())}"))      # 指揮艙只顯示最後一行，放最後


def _guard(dev, once: bool, only: Optional[str]) -> None:
    try:
        phone_loop(dev, once, only)
    except Exception as e:
        log(f"[{dev.name}] 未預期的錯誤，全部停止：\n{traceback.format_exc()}")
        R.note_crash(dev.name, e)
        STOP.set()
    finally:
        try:
            dev.close()
        except Exception:
            pass


if __name__ == "__main__":
    main()
