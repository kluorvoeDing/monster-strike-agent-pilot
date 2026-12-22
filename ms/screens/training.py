"""
訓練冒險（單人、打「NEW」的關卡）的畫面判斷與導航。純函式，可以拿真實畫面離線重播。

座標一律是「遊戲畫面座標」（bond_devices.Device 換算過），所以 iPad、iPhone 8／7、16 Pro Max 共用。
真實畫面：tools/fixtures/training/demo（2026-11-08 使用者在 iPad、iPhone 8 各示範兩關）。

流程：主選單 →「冒險」→（第一次登入的小帳：選擇顯示模式 → 一覽 → 確定）→ 冒險分類 →「訓練冒險」
     → 訓練冒險清單（有 NEW 的區域 → 展開 → 有 NEW 的子關卡，絕不點「獎勵關卡」）
     → 選擇遊玩類型「單人」→ 選擇幫手（大家的過關怪物第一位）→ 選擇隊伍「出擊」→ 戰鬥 → 結算 → 主選單。
"""
import os
import re
import time
from typing import Any, Dict, List, Optional

from ms.screens import common as S
from ms.screens.common import Item, Action, find, has, norm, ok_button, stop, tap, wait

# 清單捲動後標題會被區域橫幅蓋住一部分，「冒」每次讀錯都不一樣：「訓練骨險」「訂練冒險」「訓練昌險」
# （2026-11-09～10 iPhone 8 兜圈好幾分鐘），所以中間那個字不限定；位置另外限定在左上標題列
TRAIN_TITLE = re.compile(r"[訓訂][練綀].險")
# 獎勵關卡（AGENTS 規則 3：絕不點）。OCR 會讀錯（「獎呦關卡」「介獎勵關卡」「樊勵」），所以只要有一個字像就算
BONUS_LIKE = re.compile(r"獎|勵|呦|樊|關卡")
STAMINA_LINE = re.compile(r"消耗")
NEW_TAG = re.compile(r"^N[E£]W$", re.I)
IOS_HOME = ("AppStore", "Sileo", "palera1n", "paleraln", "搜尋暱稱或")   # 越獄小帳切換帳號後，遊戲還沒開起來
STABLE_LOOKS = 2       # 清單、冒險分類頁會播解鎖動畫：位置連續這麼多張不變才點
# 按了這些前進按鈕之後的過場（暗掉的主選單、載入）會被認成 menu_other：FORWARD_WAIT_S 秒內只等，不走回主選單的退路
# （2026-12-02 23:54 iPhone 7：點「單人」2 秒後就「其他選單頁停太久：回主選單」，因為計數是整場累計；審查第三十輪）
FORWARD_WORDS = ("選擇遊玩類型：單人", "選擇幫手：", "選擇隊伍：出擊")
FORWARD_WAIT_S = 8.0
MAX_SCROLL_UP = 3      # 看不到 NEW 時往上捲找幾次，才算這個帳號打完了


# 放棄中斷的冒險（opt-in）：只有使用者單場授權、呼叫端設 MS_DECLINE_RESUME=1（值正好是 "1"）才啟用，
# 預設一律接回（AGENTS 紅線 6）。每次呼叫重讀環境變數。真實畫面：live1108/iphone8_resume_quest（「否」0.684, 0.653）、
# live1201/iphone8_resume_confirm（「重開」0.311, 0.627／「不重開」0.685, 0.627，疊著「連線中」）
DECLINE_ENV = "MS_DECLINE_RESUME"
DECLINE_WAIT_MAX = 6       # 讀不到按鈕、或點過之後同一層還在（過場）：最多再看這麼多張就停，絕不點第二下
DECLINE_BUSY_WAIT_MAX = 15  # 點過之後同一層還在、而且疊著「連線中」：多等一些（iPhone 7 連線中約 15 秒不消失，見 event.EXTRA_BUSY_WAIT）
DECLINE_WHY = "依使用者授權放棄中斷的冒險（MS_DECLINE_RESUME）"   # 寫進點擊日誌；不可含「重開中斷」（loop 用它認接回）


def swipe(x1: float, y1: float, x2: float, y2: float, why: str, ms: int = 500) -> Action:
    return {"kind": "swipe", "from": (x1, y1), "to": (x2, y2), "ms": ms, "why": why}


# ---------- 畫面分類 ----------
def classify(items: List[Item]) -> str:
    if not items:
        return "blank"
    base = S.classify(items)
    if base in ("danger", "defeat", "retry_offer", "box_full", "empty_team", "friend_req", "badge_full"):
        return base
    txt = "".join(norm(i["text"]) for i in items)
    if "程式發生錯誤" in txt and has(items, "重試"):
        return "app_error"
    if "要重開中斷的冒險" in txt or "出擊中的冒險" in txt:
        return "resume_quest"
    if "選擇顯示模式" in txt:
        return "display_mode"
    if any(k in txt for k in IOS_HOME):
        return "ios_home"
    if find(items, "選擇遊玩類型", y0=0.10, y1=0.28):
        return "play_type"
    if find(items, "選擇幫手", y0=0.10, y1=0.28):
        return "helper"
    if find(items, "選擇隊伍", y0=0.10, y1=0.28) and has(items, "出擊"):
        return "team"
    if "何謂獎勵關卡" in txt:   # 11/18 iPhone 7 A19：進訓練冒險先跳說明窗（挑戰！／否），不能當成清單
        return "bonus_intro"
    if any(TRAIN_TITLE.search(norm(i["text"])) and 0.10 <= i["y"] <= 0.25 and i["x"] < 0.5 for i in items):
        return "train_list"
    if has(items, "更換操作") and any(TRAIN_TITLE.search(norm(i["text"])) for i in items):
        return "quest_grid"
    return base


# ---------- 訓練冒險清單 ----------
def _new_above(items: List[Item], name: Item) -> bool:
    """名字正上方（0.01～0.06）有 NEW 標籤。"""
    return any(NEW_TAG.match(norm(i["text"])) and 0.008 <= name["y"] - i["y"] <= 0.065 and i["x"] < 0.4 for i in items)


def list_rows(items: List[Item]) -> Dict[str, List[Dict[str, Any]]]:
    """清單上的子關卡（名字下面有「消耗」那一行）與區域（右邊有「×5」寶珠獎勵）。"""
    subs, areas = [], []
    names = [i for i in items if 0.20 <= i["y"] <= 0.90 and i["x"] < 0.72 and len(norm(i["text"])) >= 2
             and not NEW_TAG.match(norm(i["text"])) and not STAMINA_LINE.search(norm(i["text"]))]
    for n in names:
        t = norm(n["text"])
        if any(STAMINA_LINE.search(norm(i["text"])) and 0.015 <= i["y"] - n["y"] <= 0.06 and i["x"] < 0.45 for i in items):
            subs.append({"item": n, "name": t, "new": _new_above(items, n), "bonus": bool(BONUS_LIKE.search(t))})
        elif 0.30 <= n["x"] <= 0.46 and len(t) >= 5:
            # 區域名稱置中在 x≈0.38（右邊的「×5」常讀不到）；子關卡名稱靠左（x≈0.25）、下面有「消耗」
            areas.append({"item": n, "name": t, "new": _new_above(items, n), "bonus": bool(BONUS_LIKE.search(t))})
    return {"subs": subs, "areas": areas}


def _list_key(items: List[Item]) -> str:
    return "|".join(f"{norm(i['text'])}@{round(i['y'], 2)}" for i in sorted(items, key=lambda i: i["y"]) if 0.20 <= i["y"] <= 0.90)


def list_step(items: List[Item], mem: Dict[str, Any]) -> Action:
    key = _list_key(items)
    prev, mem["list_key"] = mem.get("list_key"), key
    if key != prev:
        return wait("訓練冒險清單：等畫面停穩（解鎖動畫、自動展開）")
    rows = list_rows(items)
    tried = mem.setdefault("tried", [])
    for s in rows["subs"]:
        if s["new"] and not s["bonus"] and s["name"] not in tried:
            tried.append(s["name"])
            mem["stage"] = s["name"]
            return tap((0.30, s["item"]["y"]), f"訓練冒險：NEW 關卡「{s['name']}」")
    taps = mem.setdefault("area_taps", {})
    for a in rows["areas"]:
        # 區域點一下會展開；展開中被截到時可能點到收起來，所以沒看到子關卡可以再點一次（最多 2 次）
        if a["new"] and taps.get(a["name"], 0) < 2:
            taps[a["name"]] = taps.get(a["name"], 0) + 1
            return tap((0.38, a["item"]["y"]), f"訓練冒險：展開 NEW 區域「{a['name']}」（第 {taps[a['name']]} 次）")
    n = mem.get("scroll_up", 0)
    if n < MAX_SCROLL_UP:
        mem["scroll_up"] = n + 1
        mem.pop("list_key", None)
        return swipe(0.5, 0.35, 0.5, 0.75, f"訓練冒險：畫面上沒有 NEW，往上捲找（第 {n + 1} 次）")
    acc = mem.setdefault("acc", {})
    if not acc.get("no_new_once"):
        # 只看一次就判定「打完了」太冒險（帳號會被永久跳過）：回主選單重新進一次清單再確認
        acc["no_new_once"] = True
        for k in ("scroll_up", "area_taps", "list_key"):
            mem.pop(k, None)
        mem["tried"].clear()
        return tap(S.home_tab(items, mem, (0.09, 0.97)), "訓練冒險：沒看到 NEW，回主選單重新進一次確認")
    return {"kind": "no_new", "why": "訓練冒險清單找不到 NEW 關卡（看了兩次，可能都打完了）"}


# ---------- 選幫手 ----------
def bonus_subtitle(items: List[Item]) -> Optional[Item]:
    """選擇幫手／選擇隊伍上方的關卡副標題（第二行，y≈0.31～0.36）像「獎勵關卡」：再確認一次沒點錯。"""
    return next((i for i in items if 0.28 <= i["y"] <= 0.37 and 0.25 <= i["x"] <= 0.80
                 and BONUS_LIKE.search(norm(i["text"]))), None)


HELPER_KINDS = {"貫通": "pierce", "反射": "bounce"}
RANK = re.compile(r"^階級[:：]*\d")     # 別人的幫手那一列的「階級：N」。冒號偶爾讀成兩個（helper_fold_1222/ipad_fold1「階級：：780」）


def helper_kind(items: List[Item], rank: Item) -> str:
    """幫手列的球型：同一列「階級：N」下面、下一位的「階級」上面、左半邊的「貫通／反射」（2026-12-05，幫手頁真實畫面）。
    讀不到或同一列有兩個就回 ""（當不知道）。"""
    below = [i["y"] for i in items if RANK.match(norm(i["text"])) and i["y"] > rank["y"] + 0.02]
    y1 = min(min(below), rank["y"] + 0.12) if below else rank["y"] + 0.12     # 最多到下面 0.12：自己掛的幫手（沒有階級）在正下方時不算進來
    hit = {HELPER_KINDS[norm(i["text"])] for i in items
           if norm(i["text"]) in HELPER_KINDS and i["x"] < 0.45 and rank["y"] < i["y"] < y1}
    return hit.pop() if len(hit) == 1 else ""


# 幫手的點擊 y（階級＋0.035）不能到這條線以下的裝置：XS 底部分頁圖示在 y 0.909（common.TAB_BAR），被分頁蓋住一半的幫手
# （2026-12-16 xs_1216/event_helper_scrolled「已過關怪物」的「階級：86」y 0.976）點下去會夾到 0.90、點到分頁。其他裝置照舊（不檢查）
HELPER_TAP_MAX = {"iphonexs": 0.88}
# 新版幫手頁（2026-12-22，helper_fold_1222、xs_1216）改用這組：下方多了浮動的「已過關怪物」鈕（x 0.245～0.753，點擊的 x 0.45 在裡面；
# y iPhone 8 0.862～0.905、iPad 0.857～0.900、XS 0.8415～0.876），門檻在鈕的上緣上方約 0.012。舊版頁沒有這顆鈕，照上面那組
# （11/09 iPhone 8 A02 唯一別人的幫手就在 y 0.855、要點 0.890）
HELPER_BTN_MAX = {"iphone8": 0.85, "ipad": 0.845, "iphonexs": 0.829}
HELPER_BTN_Y = {"iphone8": (0.862, 0.905), "ipad": (0.857, 0.900), "iphonexs": (0.8415, 0.876)}     # 鈕的 y 範圍（從圖量）
HELPER_BTN_TEXT = re.compile(r"^[已己]\w{1,3}怪物$")      # 「已過關怪物」，中間偶爾讀錯（已過閘怪物、已遏關怪物）


def _cleared_button(items: List[Item], dev: str) -> bool:
    """畫面下方中間有浮動的「已過關怪物」鈕（新版幫手頁）。字中心要在這台量到的鈕範圍裡（x 實測 0.494～0.497；y 上下多留 0.005）；
    「大家的過關怪物」「對應關卡怪物」開頭不是「已」，不會算進來。"""
    y0, y1 = HELPER_BTN_Y.get(dev, (1.0, 0.0))
    return any(abs(i["x"] - 0.5) <= 0.05 and y0 - 0.005 <= i["y"] <= y1 + 0.005 and HELPER_BTN_TEXT.match(re.sub(r"[^\w]", "", norm(i["text"])))
               for i in items)


def _under_tabs(mem: Dict[str, Any], rank: Item, items: List[Item] = ()) -> bool:
    """這一位的點擊位置會不會碰到底部分頁（XS）或「已過關怪物」鈕（新版頁）。捲過第一屏的一定是新版頁，那一張沒讀到鈕也算。"""
    dev = S.mem_dev(mem) or ""
    new_page = bool(mem.get("helper_fold")) or _cleared_button(items, dev)
    lim = (HELPER_BTN_MAX if new_page and dev in HELPER_BTN_MAX else HELPER_TAP_MAX).get(dev)
    return lim is not None and rank["y"] + 0.035 >= lim


def _pick_helper(items: List[Item], mem: Dict[str, Any], first: Item, why: str) -> Action:
    """點這位幫手，順便記下他的球型（mem["helper_kind"]，第 4 顆用；單人才有幫手）。"""
    if _under_tabs(mem, first, items):
        return stop(f"選擇幫手：{first['text']} 在底部分頁或「已過關怪物」鈕旁邊（y {first['y']:.3f}），點了可能點錯，不點")
    k = helper_kind(items, first)
    mem["helper_kind"] = k
    return tap((0.45, min(first["y"] + 0.035, 0.90)), why + (f"，{'貫通' if k == 'pierce' else '反射'}" if k else ""))


# 選擇幫手頁「大家的過關怪物」在第一屏下面、要先往下捲的裝置（2026-12-16 XS 活動「咒眼」：上面多了「小幫手角色」「自動編組隊伍」，
# 標題被推到畫面外；tools/fixtures/xs_1216/event_helper → 手動捲過的 event_helper_scrolled）。2026-12-22 改版後 iPhone 8、iPad 也一樣（helper_fold_1222，
# 同樣的捲動捲一次就看到標題）。其他裝置（含主手機，還沒有新版實機畫面）照舊：等 3 張後停
HELPER_FOLD_DEVICES = ("iphonexs", "iphone8", "ipad")
HELPER_FOLD_MAX = 2         # 最多捲幾次
HELPER_TOP_MARKS = ("好友幫手角色", "現在的好友幫手角色", "小幫手角色")   # 第一屏上面那幾區（看得到才算還在頁首、往下捲有東西可看）


def _helper_fold_scroll(items: List[Item], mem: Dict[str, Any]) -> Optional[Action]:
    """三區標題都沒看到、本來要停的時候：量過的裝置、確定是選擇幫手頁（標題列「選擇幫手」＋頁首的好友幫手區）才往下捲，最多 2 次。"""
    if (S.mem_dev(mem) or "") not in HELPER_FOLD_DEVICES:
        return None
    n = mem.get("helper_fold", 0)
    if n >= HELPER_FOLD_MAX or not find(items, "選擇幫手", y1=0.25) or not any(find(items, w) for w in HELPER_TOP_MARKS):
        return None
    mem["helper_fold"] = n + 1
    mem["helper_nohead"] = 0          # 捲完重新等標題出現
    mem["helper_fold_settle"] = True  # 捲完的下一張先等（清單可能還在滑，不點）
    return swipe(0.5, 0.80, 0.5, 0.50, f"選擇幫手：「大家的過關怪物」在畫面下面看不到，往下捲（第 {n + 1}／{HELPER_FOLD_MAX} 次）")


HELPER_UP_MAX = 3           # 找回頁首最多往上捲幾次


def _helper_scroll_up(items: List[Item], mem: Dict[str, Any]) -> Optional[Action]:
    """遊戲會記住幫手清單上次捲到哪裡：換一關打開可能停在清單下面，「大家的過關怪物」在更上面（2026-12-22 iPad，helper_fold_1222/ipad_kept）。
    使用者規則是只從「大家的過關怪物」挑，所以先往上捲回頁首再照原流程選；就算看得到下面的「對應關卡怪物」「其他」也一樣。
    條件：量過的裝置、標題列是「選擇幫手」、「大家的過關怪物」和頁首標記都沒有（看得到頁首標記＝真的沒有這一區，照原規則退到下一區）、
    清單已經出來（看得到「階級」或下面分區的標題）、而且這一場還沒自己往下捲過（捲過的照原本的規則，不拉回來，免得上下來回）。
    第一次要連續兩張都這樣才捲（一張可能只是標題沒讀到）；不等滿原本的 4 張：清單已經出來了，再等標題也不會出現。"""
    listed = (any(RANK.match(norm(i["text"])) and 0.40 < i["y"] < 0.90 for i in items) or find(items, "對應關卡怪物") is not None
              or any(norm(i["text"]) == "其他" and 0.3 < i["x"] < 0.7 and 0.3 < i["y"] < 0.90 for i in items))
    kept = (listed and (S.mem_dev(mem) or "") in HELPER_FOLD_DEVICES and not mem.get("helper_fold") and not mem.get("helper_scrolls")
            and find(items, "選擇幫手", y1=0.25) is not None
            and not any(find(items, w) for w in ("大家的過關怪物",) + HELPER_TOP_MARKS))
    n = mem.get("helper_up", 0)
    if not kept or n >= HELPER_UP_MAX:
        mem.pop("helper_kept", None)
        return None
    mem["helper_kept"] = mem.get("helper_kept", 0) + 1
    if not n and mem["helper_kept"] < 2:
        return wait("選擇幫手：看不到「大家的過關怪物」也不在頁首（可能停在上次捲到的位置），再看一張")
    mem["helper_up"] = n + 1
    mem["helper_nohead"] = 0            # 捲完重新等標題出現
    mem["helper_fold_settle"] = True    # 捲完的下一張先等
    return swipe(0.5, 0.50, 0.5, 0.80, f"選擇幫手：停在清單下面、看不到「大家的過關怪物」，往上捲回頁首（第 {n + 1}／{HELPER_UP_MAX} 次）")


def helper_step(items: List[Item], mem: Dict[str, Any]) -> Action:
    """依序從「大家的過關怪物」「對應關卡怪物」「其他」挑第一位別人的幫手；絕不選使用者自己掛的。"""
    if mem.pop("helper_fold_settle", None):
        return wait("選擇幫手：剛捲動，等畫面停穩")
    up = _helper_scroll_up(items, mem)
    if up:
        return up
    head = find(items, "大家的過關怪物")
    label = "大家的過關怪物"
    scrolled = mem.get("helper_scrolls", 0)
    if not head and scrolled:
        # 往下捲過之後「大家的過關怪物」標題已經捲出畫面：直接找畫面上的下一區
        head = find(items, "對應關卡怪物") or next(
            (i for i in items if norm(i["text"]) == "其他" and 0.3 < i["x"] < 0.7 and 0.3 < i["y"] < 0.90), None)
        label = "下方區域"
        if not head:
            rank = [i for i in items if RANK.match(norm(i["text"])) and 0.40 < i["y"] < 0.90]
            if rank and all(_under_tabs(mem, r, items) for r in rank):
                return stop("選擇幫手：往下捲後別人的幫手都在底部分頁或「已過關怪物」鈕旁邊，不點")
            rank = [r for r in rank if not _under_tabs(mem, r, items)]
            if rank:
                first = min(rank, key=lambda i: i["y"])
                return _pick_helper(items, mem, first, f"選擇幫手：往下捲後第一位別人的（{first['text']}）")
    if not head:
        mem["helper_nohead"] = mem.get("helper_nohead", 0) + 1
        if mem["helper_nohead"] < 4:
            return wait("選擇幫手：等「大家的過關怪物」出現")
        # 有些關卡沒有「大家的過關怪物」，只有「對應關卡怪物」（2026-11-10 iPhone 8 A01），改選它的第一位
        head = find(items, "對應關卡怪物")
        label = "對應關卡怪物"
        if not head:
            # 兩區都沒有、只有「其他」（2026-11-10 iPhone 8 A02「祕藏怨恨與暗器的策謀家」）：使用者同意選「其他」第一位別人的
            head = next((i for i in items if norm(i["text"]) == "其他" and 0.3 < i["x"] < 0.7 and 0.45 < i["y"] < 0.90), None)
            label = "其他"
        if not head:
            return _helper_fold_scroll(items, mem) or stop("選擇幫手：找不到「大家的過關怪物」「對應關卡怪物」「其他」，不亂選")
    rank = [i for i in items if RANK.match(norm(i["text"])) and i["y"] > head["y"] + 0.03]
    if label == "其他":
        # 「其他」區第一位可能是自己掛的幫手（顯示自己的暱稱、沒有階級）；別人的才有「階級：N」。
        # 再保險：這一列附近出現自己的暱稱就不選
        me = next((norm(i["text"]) for i in items if i["x"] < 0.2 and 0.07 < i["y"] < 0.11), "")
        fb = S.HEADER_FALLBACK.get(S.mem_dev(mem) or "")
        if not me and fb:
            # 暱稱比較低的裝置（XS 在 y 0.1105，tools/fixtures/xs_1216/event_helper_scrolled）：原本的帶一個字都沒有才看後備帶；其他裝置不變
            me = next((norm(i["text"]) for i in items if i["x"] < 0.2 and fb[0] < i["y"] <= fb[1]), "")
        mine = [i["y"] for i in items if me and norm(i["text"]) == me and i["y"] > head["y"]]
        rank = [r for r in rank if not any(abs(y - (r["y"] + 0.035)) < 0.04 for y in mine)]
        if not rank:
            return stop("選擇幫手：「其他」區只有自己掛的幫手，不選")
    if rank and all(_under_tabs(mem, r, items) for r in rank):
        # 剩下的幫手都在底部分頁或「已過關怪物」鈕旁邊：不點、不夾到分頁上，也不往下捲（捲完的「下方區域」不再排除自己）
        return stop(f"選擇幫手：{label}剩下的幫手都在底部分頁或「已過關怪物」鈕旁邊，不點")
    rank = [r for r in rank if not _under_tabs(mem, r, items)]
    if not rank:
        # 改版後（2026-11-17 iPhone 8 A07/A10/A14）「大家的過關怪物」常是空的，畫面上只剩自己掛的幫手，
        # 別人的在下面「對應關卡怪物」「其他」：等兩次還沒有就往下捲，最多 4 次，之後才停（原本一直等到 10 分鐘超時）
        mem["helper_empty"] = mem.get("helper_empty", 0) + 1
        if mem["helper_empty"] < 3:
            return wait("選擇幫手：等第一位幫手出現")
        if scrolled >= 4:
            return stop("選擇幫手：往下捲了 4 次都只看到自己掛的幫手，不選")
        mem["helper_scrolls"] = scrolled + 1
        mem["helper_empty"] = 0
        return swipe(0.5, 0.80, 0.5, 0.50, f"選擇幫手：{label}沒有別人的幫手，往下捲找（第 {scrolled + 1} 次）")
    first = min(rank, key=lambda i: i["y"])
    return _pick_helper(items, mem, first, f"選擇幫手：{label}第一位（{first['text']}）")


# ---------- 主流程 ----------
def note_forward(why: str, mem: Dict[str, Any], now: Optional[float] = None) -> None:
    """點了前進按鈕（單人／幫手／出擊）：記下時間，過場的 menu_other 先等。"""
    if any(w in why for w in FORWARD_WORDS):
        mem["fwd_t"] = time.time() if now is None else now


def decline_resume_on() -> bool:
    """MS_DECLINE_RESUME 正好是 "1" 才啟用（" 1"、"true"、"0"、空字串都算沒開）。每次呼叫重讀。"""
    return os.environ.get(DECLINE_ENV) == "1"


def _row_buttons(items: List[Item], word: str, right: bool) -> List[Item]:
    """對話框按鈕列（y 0.55～0.75）上文字完整等於 word、在指定半邊的項目。"""
    return [i for i in items if re.sub(r"[^\w]", "", norm(i["text"])) == word and 0.55 <= i["y"] <= 0.75
            and (i["x"] > 0.5 if right else i["x"] < 0.5)]


def _decline_wait(mem: Dict[str, Any], why: str, limit: int = DECLINE_WAIT_MAX) -> Action:
    n = mem["decline_wait"] = mem.get("decline_wait", 0) + 1
    if n > limit:
        return stop(f"放棄中斷的冒險：{why}，等了 {limit} 張還是這樣，不點，停止")
    return wait(f"放棄中斷的冒險：{why}，再看一張")


def decline_resume_step(items: List[Item], mem: Dict[str, Any]) -> Action:
    """MS_DECLINE_RESUME=1：「要重開中斷的冒險嗎」點「否」→「不重開並結束中斷的冒險？」點「不重開」，各最多 1 次。
    按鈕只認 OCR 完整讀到的字（不用對稱推）；點過之後同一層還在只等不點，等太久就停。不設 battled，之後照一般導航。"""
    txt = "".join(norm(i["text"]) for i in items)
    after = DECLINE_BUSY_WAIT_MAX if "連線中" in txt else DECLINE_WAIT_MAX     # 只用在「已經點過、同一層還在」
    ask = "要重開中斷的冒險" in txt
    confirm = "不重開" in txt
    if ask and confirm:
        return stop("出擊中的冒險：兩層確認混在一起（或「否」讀成「不重開」），不點，停止")
    if confirm:
        if not ("不重開並結束" in txt or "確定要繼續" in txt):
            return _decline_wait(mem, "有「不重開」但不是「不重開並結束中斷的冒險」確認框")
        if not mem.get("decline_no_n"):
            return stop("出擊中的冒險：還沒按過「否」就看到「不重開並結束」確認框，不點，請在遊戲裡決定")
        if mem.get("decline_confirm_n"):
            return _decline_wait(mem, "已按過一次「不重開」，確認框還在", after)
        quit_, keep_ = _row_buttons(items, "不重開", True), _row_buttons(items, "重開", False)
        if len(quit_) != 1 or len(keep_) != 1 or abs(quit_[0]["y"] - keep_[0]["y"]) > 0.03:
            return _decline_wait(mem, "確認框沒有同時讀到左邊「重開」、右邊「不重開」兩顆鈕")
        mem["decline_confirm_n"] = 1
        mem["decline_wait"] = 0
        mem["resume_declined"] = True
        return tap(quit_[0], f"出擊中的冒險：{DECLINE_WHY}：不重開")
    if ask:
        if mem.get("decline_no_n"):
            return _decline_wait(mem, "已按過一次「否」，「要重開中斷的冒險嗎」還在", after)
        no = _row_buttons(items, "否", True)
        if len(no) != 1:
            return _decline_wait(mem, "讀不到右邊的「否」")
        mem["decline_no_n"] = 1
        mem["decline_wait"] = 0
        return tap(no[0], f"出擊中的冒險：{DECLINE_WHY}：否")
    return _decline_wait(mem, "「出擊中的冒險」視窗沒有看過的提問（可能是放棄後的通知）")


def step(screen: str, items: List[Item], mem: Dict[str, Any]) -> Action:
    """回傳下一個動作。kind：tap / swipe / wait / shoot / stop / done / lost / no_new。"""
    if screen == "danger":
        if mem.get("battled") and not mem.get("cleared"):
            return {"kind": "lost", "why": "打輸了（接關畫面）：不點，關掉遊戲"}
        return stop("危險畫面（接關／購買／寶珠）：不點、停止", fatal=True)
    if mem.get("defeated") and not mem.get("cleared") and screen in (
            "home", "menu_other", "quest_grid", "train_list", "event_list", "play_type", "helper", "team"):
        return {"kind": "lost", "why": "打輸了，已撤退回選單（沒吃奇蹟罐、沒接關）"}
    if mem.get("cleared") and screen in ("quest_grid", "train_list", "play_type", "helper", "team"):
        # 過關後遊戲有時不回主選單、直接回到冒險分類或訓練清單（2026-11-09 iPhone 8 A04、A06）：
        # 這關到這裡就算打完，否則「已過關」會帶進下一關，戰鬥時一直等結算、一發都不射，直到逾時
        return {"kind": "done", "why": "打完回到冒險選單"}
    if screen not in ("quest_grid", "train_list"):
        mem.pop("grid_key", None)
        mem.pop("list_key", None)
    if screen == "display_mode":
        t = find(items, "選擇顯示模式")
        if t and t["y"] > 0.30:
            return wait("選擇顯示模式：視窗還在放大，等一下")
        n = mem["display_n"] = mem.get("display_n", 0) + 1
        if n > 6:
            return stop("選擇顯示模式：按了幾次還關不掉")
        card = find(items, "一覽") or find(items, "一覧")
        if n % 2 == 1:
            return tap((card["x"], card["y"] + 0.12) if card else (0.27, 0.52), "選擇顯示模式：選左邊的「一覽」")
        ok = find(items, "確定")
        return tap(ok, "選擇顯示模式：確定") if ok else wait("選擇顯示模式：等「確定」")
    if screen == "ios_home":
        return wait("iOS 主畫面：等遊戲開起來（不點，免得點到別的 App）")
    if screen == "bonus_intro":
        # 獎勵關卡說明窗：只點右下「否」，絕不點左下「挑戰！」（AGENTS 規則 3）
        n = mem["bonus_intro_n"] = mem.get("bonus_intro_n", 0) + 1
        no = next((i for i in items if norm(i["text"]) == "否" and i["x"] > 0.55 and i["y"] > 0.75), None)
        if not no or n > 3:
            return stop("獎勵關卡說明窗：找不到「否」或按了還關不掉，不點、停止", fatal=True)
        return tap(no, "獎勵關卡說明窗：否（不挑戰獎勵關卡）")
    if screen == "quest_grid":
        lab = next((i for i in items if TRAIN_TITLE.search(norm(i["text"]))), None)
        key = (round(lab["x"], 2), round(lab["y"], 2), len(items))
        prev, mem["grid_key"] = mem.get("grid_key"), key
        if key != prev:
            return wait("冒險分類：等解鎖動畫播完、畫面停穩")
        # 點圖示右半邊：iPhone 7 左緣 x<0.2 點不動（11/18 實測 0.145 連點無效、0.225 一次就進），圖示寬到約 0.25
        return tap((lab["x"] + 0.06, lab["y"] - 0.036), "冒險分類：訓練冒險（點圖示右半邊）")
    if screen == "train_list":
        return list_step(items, mem)
    if screen == "play_type":
        b = find(items, "單人", y0=0.35)
        return tap(b, "選擇遊玩類型：單人") if b else wait("選擇遊玩類型：等「單人」")
    if screen in ("helper", "team") and bonus_subtitle(items):
        return stop(f"進到的關卡像是獎勵關卡（{bonus_subtitle(items)['text']}），不打，停止", fatal=True)
    if screen == "helper":
        return helper_step(items, mem)
    if screen == "team":
        # 主手機的「出擊」在 0.754（iPhone 8 是 0.812）；只認中間那顆大按鈕
        b = next((i for i in items if norm(i["text"]) == "出擊" and 0.35 <= i["x"] <= 0.65 and 0.55 <= i["y"] <= 0.90), None)
        if not b:
            return wait("選擇隊伍：等「出擊」")
        mem["sortie"] = True
        return tap(b, "選擇隊伍：出擊")
    if screen == "battle":
        mem["battled"] = True
        if mem.get("cleared"):
            return wait("已過關，等結算")
        return {"kind": "shoot", "why": "戰鬥：輪到我就發射"}
    if screen == "clear":
        mem["cleared"] = True
        return wait("STAGE CLEAR 動畫")
    if screen == "result":
        if mem.get("battled") and not mem.get("defeated"):
            mem["cleared"] = True      # 沒打輸才算過關（0 接關關卡打輸撤退後也會經過結算）
        b = ok_button(items)
        return tap(b, "結算：OK") if b else tap((0.5, 0.80), "結算：點畫面跳過")
    if screen == "home":
        if mem.get("cleared"):
            return {"kind": "done", "why": "打完回到主選單"}
        if mem.get("battled"):
            return stop("戰鬥後回到主選單，但沒看到過關與結算")
        mem["seen_home"] = True
        b = find(items, "冒險", y0=0.70, y1=0.88)
        if b:
            return tap(b, "主選單：冒險")
        # 「冒險」是藝術字，有時 OCR 整個讀不到（2026-11-10 A02 等了 10 分鐘）：
        # 等 3 張還是沒有，就用按鈕下方的副標「…進行中」或上方的「SHORT CUT」推算按鈕中央
        n = mem["home_noadv"] = mem.get("home_noadv", 0) + 1
        if n < 4:
            return wait("主選單：等「冒險」")
        sub = next((i for i in items if "進行中" in norm(i["text"]) and 0.35 < i["x"] < 0.65 and 0.80 < i["y"] < 0.90), None)
        if sub:
            return tap((0.5, sub["y"] - 0.055), f"主選單：冒險（讀不到字，從「{sub['text']}」往上推算）")
        sc = next((i for i in items if re.match(r"^SHOR", norm(i["text"]).upper()) and 0.35 < i["x"] < 0.65 and 0.70 < i["y"] < 0.80), None)
        if sc:
            return tap((0.5, sc["y"] + 0.045), f"主選單：冒險（讀不到字，從「{sc['text']}」往下推算）")
        return wait("主選單：等「冒險」")
    if screen == "menu_other":
        # 冒險相關頁面以外的選單頁（例如點冒險的過場）：先等，連續太久才回主選單（計數是連續的：看到別的畫面就歸零，見 farm_training）
        if time.time() - mem.get("fwd_t", 0.0) < FORWARD_WAIT_S:
            return wait("剛按了前進按鈕：過場先等，不回主選單")
        n = mem["menu_other_n"] = mem.get("menu_other_n", 0) + 1
        if n < 8:
            return wait("其他選單頁：先等（可能是過場）")
        mem["menu_other_n"] = 0
        return tap(S.home_tab(items, mem, (0.09, 0.97)), "其他選單頁停太久：回主選單")
    if screen == "app_error":
        # 「很抱歉。目前程式發生錯誤。請稍後再試。〔重試〕」（2026-11-08 iPhone 8 A02 登入時）
        n = mem["app_error_n"] = mem.get("app_error_n", 0) + 1
        if n > 4:
            return stop("遊戲一直顯示「程式發生錯誤」，重試 4 次都沒好")
        return tap(find(items, "重試"), f"程式發生錯誤：重試（第 {n} 次）")
    if screen == "resume_quest":
        if decline_resume_on() and not (mem.get("sortie") or mem.get("battled")):
            return decline_resume_step(items, mem)       # 這一場自己出擊過：那是這輪的戰鬥，照預設接回
        # 「出擊中的冒險：要重開中斷的冒險嗎？〔是〕〔否〕」（2026-11-08 iPhone 8：戰鬥中停腳本後重新登入）
        # 一律按「是」接著打，不管上次怎麼停的（使用者 2026-12-01：「遊戲被中斷你就接回啊」）。接回後如果是打輸畫面，
        # 照打輸的流程處理；出現寶珠接關就停，一下都不點。
        # **腳本不放棄關卡**（2026-12-01：按「否」之後還有「不重開並結束中斷的冒險？〔重開〕〔不重開〕」，按下去就不能復原；
        # 審查：找不到球、ssh 出錯、閃退都會記成失敗，會把還能打的關卡丟掉）
        txt = "".join(norm(i["text"]) for i in items)
        if "不重開" in txt:
            return stop("出擊中的冒險：正在問要不要放棄中斷的關卡，不點，請在遊戲裡決定")
        if "要重開中斷的冒險" not in txt:
            return wait("出擊中的冒險：還沒看到「要重開中斷的冒險嗎」")
        b = find(items, "是", y0=0.55, y1=0.75)
        no = find(items, "否", y0=0.55, y1=0.75)
        if not (b and b["x"] < 0.5) and no:
            b = {"x": 1 - no["x"], "y": no["y"]}      # OCR 常讀不到單字「是」：兩顆鈕左右對稱
        if b and b["x"] < 0.5:
            mem["battled"] = True
            return tap(b, "出擊中的冒險：重開中斷的關卡（是）")
        return wait("出擊中的冒險：等「是」")
    if (screen == "popup" and mem.get("resume_risk") and not mem.get("seen_home")
            and any(k in "".join(norm(i["text"]) for i in items) for k in ("途中中斷", "再度執行"))):
        # 上次打輸（關掉遊戲）的帳號重新登入，可能會問要不要回到剛才的關卡：還沒看過真實畫面，先停。
        # 其他時候這是一般的連線重試（刷羈絆每晚都按 OK），交給 common_step。
        return stop("登入時問要不要接著剛才中斷的關卡：還沒看過這個畫面，先停")
    a = S.common_step(screen, items, mem)
    if a:
        return a
    if screen == "title":
        return tap((0.5, 0.55), "標題畫面：點一下開始")
    if screen in ("blank", "unknown"):
        n = mem["anim_n"] = mem.get("anim_n", 0) + 1
        if not mem.get("seen_home") and not mem.get("battled") and not mem.get("sortie") and (mem.get("acc") or {}).get("no_open_tap"):
            # 主手機、iPad：腳本不會自己開遊戲，還沒看到遊戲畫面就認不出＝可能在別的 App（2026-11-29 21:49 主手機停在
            # 路由器設定 App，被當成開場動畫點了 5 次中央）。只等不點，等太久由 play_stage 判失敗
            return wait("還沒看到遊戲畫面（可能在別的 App）：不點，等")
        if not mem.get("seen_home") and not mem.get("battled") and not mem.get("sortie"):   # 出擊之後不算開場動畫（從隊伍頁接著跑時 seen_home 是空的）
            return tap((0.5, 0.55), "開場動畫：點中央跳過") if n % 2 == 0 else wait("開場動畫：等一下")
        if mem.get("cleared"):
            return tap((0.5, 0.80), "結算後的動畫（運極達成等）：點畫面跳過") if n % 2 == 0 else wait("結算後的動畫：等一下")
        if mem.get("battled"):
            return wait("戰鬥中認不出的畫面：等（不點，(0.5, 0.8) 是第 3 張卡）")
        return wait("認不出的畫面（解鎖動畫？）：先等")
    return wait(f"認不出的畫面（{screen}）")
