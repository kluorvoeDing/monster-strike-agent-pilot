"""
刷羈絆：畫面判斷與「下一步要點哪裡」（純函式，離線可測）。

輸入的 items 一律是「遊戲畫面座標」：x、y 為 0~1，原點在遊戲畫面左上。
iPad 橫放時遊戲只佔中間一條，由 bond_devices 先換算好再丟進來。
規則來源：tools/fixtures/bond/20261104-224806（使用者示範錄影，三台裝置）。
"""
import re
import time
from typing import Any, Dict, List, Optional, Tuple

from ms.core.safety import is_continue_or_purchase

Item = Dict[str, Any]
Action = Dict[str, Any]   # {"kind": "tap"|"drag"|"wait"|"stop"|"done", "x", "y", "why", ...}

ROOM_PASSWORD = "222"
ROOM_QUEST = "時之間"          # 光明神殿 時之間 壹
# 11/19 改版後的接關窗沒有「接關」兩字：「繼續挑戰？／寶珠1個 全員復活！／目前持有寶珠：59個〔是〕〔否〕」
# （iPhone 7 B03 被當成戰鬥畫面等到逾時；沒點到）
DANGER_EXTRA = ("使用寶珠", "寶珠不足", "體力不足", "全部刪除", "繼續挑戰", "全員復活", "持有寶珠")


def norm(t: str) -> str:
    return re.sub(r"\s", "", t)


def find(items: List[Item], word: str, exact: bool = True, y0: float = 0.0, y1: float = 1.01) -> Optional[Item]:
    w = re.sub(r"[^\w]", "", word)
    for it in items:
        t = norm(it["text"])
        # 完整比對時忽略標點：OCR 常多讀一個句點（「主選單.」「OK.」）
        if (re.sub(r"[^\w]", "", t) == w if exact else word in t) and y0 <= it["y"] <= y1:
            return it
    return None


def has(items: List[Item], word: str, **kw: Any) -> bool:
    return find(items, word, **kw) is not None


# 底部分頁（主選單／怪物／商店／轉蛋／好友／彈珠好手）：(要點的 y, 找標籤字的 y 下限)。標籤字點了沒反應，要點上方圖示。
# 沒列的裝置照舊 (0.95, 0.95)（iPhone 7／8：標籤 y≈0.987，AGENTS 第 5 節）。
# iPhone XS 2026-12-16 實機：標籤字 y 0.943（主選單 0.0849、怪物 0.2531、商店 0.4182、轉蛋 0.5818、好友 0.7484、彈珠好手 0.9151，
# tools/fixtures/xs_1216/home_tabs），圖示中心 0.909 實點過會換頁；0.95 點在字上沒反應（home_after_tab095）
TAB_BAR = {"iphonexs": (0.909, 0.93)}


def tab_bar(dev: Optional[str]) -> Tuple[float, float]:
    """這台的底部分頁 (點擊 y, 標籤搜尋 y0)；dev 不知道（None）就是 iPhone 7／8 的值。"""
    return TAB_BAR.get(dev or "", (0.95, 0.95))


def mem_dev(mem: Dict[str, Any]) -> Optional[str]:
    """這一場的裝置名：mem["dev"]（loop／farm_coop／farm_bond／各每日腳本放的），或書庫的 mem["acc"]["dev"]。"""
    return mem.get("dev") or (mem.get("acc") or {}).get("dev")


def home_tab(items: List[Item], mem: Dict[str, Any], fallback: Optional[Tuple[float, float]] = None) -> Any:
    """回主選單要點哪裡（給 tap()）。TAB_BAR 沒列的裝置完全照舊：底部「主選單」標籤字本身（find y0=0.90），
    沒讀到就是 fallback（可能是 None）。TAB_BAR 有的裝置（XS）：標籤字點了沒反應（xs_1216/home_after_tab095），
    改點圖示＝(標籤 x，沒讀到用 fallback 的 x, 這台的 tab_bar y)；標籤和 fallback 都沒有回 None。"""
    hm = find(items, "主選單", y0=0.90)
    dev = mem_dev(mem)
    if (dev or "") not in TAB_BAR:
        return hm or fallback
    if not hm and not fallback:
        return None
    return (hm["x"] if hm else fallback[0], tab_bar(dev)[0])


def shortcut_button(items: List[Item]) -> Optional[Item]:
    """主選單「冒險」上方的「SHORT CUT」。OCR 會讀錯（2026-11-08 02:40 iPad 讀成「SHORLCULE」，整輪停掉），
    所以只要求像 SH?OR..CU 的樣子，並限定在冒險鈕附近。"""
    for it in items:
        t = re.sub(r"\s", "", it["text"]).upper()
        if 0.65 <= it["y"] <= 0.86 and re.search(r"S?H[O0]R.{0,2}C[UL]", t):
            return it
    return None


def mp_button(items: List[Item]) -> Optional[Item]:
    """主選單的「參加多人遊玩」。OCR 會讀錯一個字（2026-11-07 主帳讀成「參加多八遊玩」，整輪停掉），
    所以只要求「參加多」或「多人遊」這兩段之一，並限定在畫面下半部。"""
    for it in items:
        t = norm(it["text"])
        # 只認右下角那顆按鈕（主帳 0.79,0.83；iPhone 0.79,0.85）。2026-11-07 12:07 主帳出擊後的過場，
        # 中間 (0.50,0.63) 的字被放寬的比對當成按鈕，點到出擊的位置。
        if it["x"] >= 0.6 and it["y"] >= 0.75 and re.search(r"參加多.?遊玩|多人遊玩", t):
            return it
    return None


def tap(it_or_xy: Any, why: str) -> Action:
    if isinstance(it_or_xy, dict):
        return {"kind": "tap", "x": it_or_xy["x"], "y": it_or_xy["y"], "why": why}
    return {"kind": "tap", "x": it_or_xy[0], "y": it_or_xy[1], "why": why}


def wait(why: str) -> Action:
    return {"kind": "wait", "why": why}


def stop(why: str, fatal: bool = False) -> Action:
    """fatal=True：全部裝置都停（危險畫面）。否則小帳只算這個帳號失敗、換下一個；房主／主帳仍然全部停。"""
    return {"kind": "stop", "why": why, "fatal": fatal}


# ---------- 序數標籤（戰鬥中自己的球） ----------
ORDINALS = {1: ("1st", "ist", "jst", "tst", "lst"), 2: ("2nd", "znd"), 3: ("3rd",), 4: ("4th",)}


def ordinal_of(text: str) -> Optional[int]:
    t = norm(text).lower()
    if len(t) > 5:
        return None
    for n, keys in ORDINALS.items():
        if any(t.startswith(k) for k in keys):
            return n
    return None


PLAYER_FIRST = {"1": 1, "I": 1, "l": 1, "2": 2, "Z": 2, "3": 3, "4": 4}


def player_label_of(text: str) -> Optional[int]:
    """戰場上球頭頂的「1P～4P」標籤。OCR 常把 P 讀成 R／尺、2 讀成 Z（2026-11-07 iPhone 7：3P 讀成「3R」）。"""
    t = norm(text)
    if len(t) == 2 and t[0] in PLAYER_FIRST and t[1] in "PpRr尺":
        return PLAYER_FIRST[t[0]]
    return None


# 球頭頂標籤的上限：iPhone 8 戰場上緣 0.128，最上排的球標籤在 0.14 左右（2026-12-05 21:02「2nd」在 0.141 被濾掉，
# 找不到球 40 秒停下）；上方 BOSS／ENEMY 血條在 0.09，不會進來
LABEL_Y0 = 0.115


def ball_labels(items: List[Item]) -> Dict[int, Item]:
    """戰場上的序數標籤（只看戰場範圍，避開底部隊伍列與上方 HUD）。"""
    out: Dict[int, Item] = {}
    for it in items:
        n = ordinal_of(it["text"])
        if n and LABEL_Y0 <= it["y"] <= 0.72 and n not in out:
            out[n] = it
    return out


def player_labels(items: List[Item]) -> Dict[int, Item]:
    """戰場上球頭頂的「nP」標籤，只拿來補球的位置（不用來判斷畫面或輪到誰）。
    2026-11-07 iPhone 7 當 3P 整場沒讀到「3rd」，不知道自己的球在哪，一發都沒射。"""
    out: Dict[int, Item] = {}
    for it in items:
        n = player_label_of(it["text"])
        if n and LABEL_Y0 <= it["y"] <= 0.72 and n not in out:
            out[n] = it
    return out


# ---------- 怪物箱的強化頁（自動流程誤入時只停、不點） ----------
def enhance_page(items: List[Item]) -> bool:
    """怪物箱的強化頁（標題「育成」，舊版是「強化」）：頁面上有「獲得經驗值」，以前會被當成結算去點 (0.5, 0.80)——那裡靠近「重置／開始強化」，
    會消耗素材（2026-12-22 新版點「怪物」分頁直接進怪物箱，更容易誤入）。
    一定要有「素材自動選擇」或「開始強化／開始合成」（兩個都收：iPhone 8 把按鈕讀成「開始強心」、iPad 小圖讀成「素材自動選提」），
    再加頁面標題；標題漏讀時，兩個都有或有「所需金幣」也算。結算畫面沒有這些字（tools/test_enhance_nav.py 掃全部真實畫面）。"""
    ts = [(norm(i["text"]), i) for i in items]
    auto = any("素材自動" in t for t, _ in ts)
    go = any(re.fullmatch(r"開始(強.|合成)", re.sub(r"[^\w]", "", t)) for t, _ in ts)
    title = any(re.sub(r"[^\w]", "", t) in ("育成", "強化") and i["x"] < 0.35 and 0.12 <= i["y"] <= 0.21 for t, i in ts)
    return (auto or go) and (title or (auto and go) or any("所需金幣" in t for t, _ in ts))


# ---------- 登入時的「更新確認」（使用規約／隱私政策有更新，2026-12-22 每個小帳登入都會跳一次） ----------
# 使用者 2026-12-22 明確同意：小帳由程式按「同意」。主手機主帳、iPad 副帳不按，停下來等使用者自己按。
TERMS_DEVICES = ("iphone8", "iphonexs")
TERMS_TAP_MAX, TERMS_TAP_GAP, TERMS_WAIT_MAX = 3, 4.0, 10      # 最多點幾次、兩次至少隔幾秒（等畫面變）、讀不完整時最多等幾張
TERMS_RED = re.compile(r"寶珠|購買|付款|付費|儲值|接關|費用|扣款")


def terms_text(items: List[Item]) -> bool:
    """像這個框（寬鬆）：絕不能當成開場動畫去點中央。能不能按「同意」看 terms_agree。"""
    txt = "".join(norm(i["text"]) for i in items)
    return "使用規約" in txt and "隱私政策" in txt and (has(items, "更新確認", y1=0.45) or has(items, "不同意", y0=0.55))


def terms_agree(items: List[Item]) -> Optional[Item]:
    """「同意」鈕（嚴格）：標題「更新確認」、標題下面的內文同時有使用規約和隱私政策、三顆鈕同一排而且「使用規約｜同意｜不同意」由左到右。
    任何一項不符就 None。"""
    title = find(items, "更新確認", y0=0.15, y1=0.45)
    only = lambda w: [i for i in items if re.sub(r"[^\w]", "", norm(i["text"])) == w and i["y"] > 0.55]
    b = [only(w) for w in ("使用規約", "同意", "不同意")]
    if not title or any(len(x) != 1 for x in b):
        return None
    left, mid, right = (x[0] for x in b)
    if not (left["x"] < 0.40 < mid["x"] < 0.60 < right["x"]) or max(abs(i["y"] - mid["y"]) for i in (left, right)) > 0.012:
        return None
    body = "".join(norm(i["text"]) for i in items if title["y"] < i["y"] < mid["y"] - 0.03)
    return mid if "使用規約" in body and "隱私政策" in body else None


def terms_step(items: List[Item], mem: Dict[str, Any]) -> Action:
    dev = mem_dev(mem)
    if dev not in TERMS_DEVICES:
        return stop("規約更新：主帳／副帳請使用者自己按「同意」，這裡不點、停止")
    b = terms_agree(items)
    if not b:
        n = mem["terms_wait"] = mem.get("terms_wait", 0) + 1
        return stop("規約更新：標題、內文或三顆按鈕讀不完整，不點、停止") if n > TERMS_WAIT_MAX else wait("規約更新：標題、內文或按鈕還沒讀完整，先等")
    if time.time() - mem.get("terms_t", 0) < TERMS_TAP_GAP:
        return wait("規約更新：剛按了同意，等畫面變")
    n = mem["terms_n"] = mem.get("terms_n", 0) + 1
    if n > TERMS_TAP_MAX:
        return stop(f"規約更新：按了 {TERMS_TAP_MAX} 次同意還在這個框，停止")
    mem["terms_t"] = time.time()
    who = mem.get("account") or (mem.get("acc") or {}).get("my_name") or dev
    return tap(b, f"規約更新：同意（{who}）" + (f"第 {n} 次" if n > 1 else ""))


# ---------- 畫面分類 ----------
# iOS 主畫面上常見的 App 名稱（遊戲裡不會同時出現 4 個）
IOS_APP_LABELS = {"AppStore", "照片", "相機", "設定", "Safari", "YouTube", "LINE", "Gmail", "Facebook", "時鐘", "天氣",
                  "電話", "訊息", "怪物彈珠", "Discord", "ChatGPT", "Gemini", "Claude", "地圖", "日曆", "備忘錄", "檔案"}


def downloading(items: List[Item]) -> bool:
    """遊戲開著在下載資料：「資料下載中」加下面的進度列（計算剩餘時間／預計還需／幾 MB）。2026-12-29 21:56 iPhone 8 要下載 63～190 MB，
    被當成認不出的畫面，約 30 秒就換下一個帳號、把下載打斷，連續 3 個帳號失敗（fixtures/bond/live1229）。
    上半部是輪播的小提示（可能寫到寶珠、接關），所以要比危險畫面先判斷；但只要有單獨的按鈕字（對話框、接關、購買）就不算，照原本的規則。"""
    if not any(norm(i["text"]).startswith("資料下載中") and 0.60 <= i["y"] <= 0.85 for i in items):
        return False
    if not any(re.search(r"計算剩餘時間|預計還需|\d+MB", norm(i["text"]), re.I) and 0.70 <= i["y"] <= 0.90 for i in items):
        return False
    return not ok_button(items) and not any(re.sub(r"[^\w]", "", i["text"]).upper() in DOWNLOAD_BUTTONS for i in items)


DOWNLOAD_BUTTONS = ("重試", "是", "否", "取消", "中斷", "返回", "設定", "接關", "購買", "付款", "CONTINUE")


def classify(items: List[Item]) -> str:
    if not items:
        return "blank"
    if downloading(items):
        return "loading"
    # 改版後啟動時的黑底龍圖示載入畫面：只有狀態列的字，加上圖示被讀成一兩個短數字（2026-11-16 19:34
    # 兩台小帳都讀成「23」，被算成「認不出」，44 秒就連續 15 次停掉）。當成空白畫面等待。
    # 只認「狀態列以外全是 1～3 位數字」：iPad 的「階級提升」在 y=0.04，也不能吃掉（2026-11-08 樣本）
    body = [i for i in items if i["y"] >= 0.03]
    # 圖示也會被讀成圈號數字「②3」（2026-11-17 23:48 iPhone 8），\d 不含圈號，要另外列
    if len(body) <= 2 and all(re.fullmatch(r"[\d①-⓿]{1,3}", norm(i["text"])) for i in body):
        return "blank"
    # iOS 主畫面（遊戲被關掉了）：2026-11-24 00:44 主手機停在主畫面，被當成「認不出→開場動畫」點中央 8 次，
    # 主畫面上點中央可能開到別的 App（證券、銀行）。認出來就絕對不點。
    if sum(norm(i["text"]) in IOS_APP_LABELS for i in items) >= 4:
        return "ios_home"
    # 「公告」彈窗（標題在上、底部只有 OK）：內文可能寫「可購買商品頁面」（2026-11-16 19:48 iPhone 8
    # 怪彈Market 公告被當成購買畫面，整輪停掉）。和攻略提示一樣只看單獨的按鈕字。
    notice = bool(find(items, "公告", y1=0.30)) and bool(ok_button([i for i in items if i["y"] > 0.75]))
    if notice:
        if any(norm(i["text"]).upper() in ("接關", "購買", "付款", "CONTINUE") for i in items) or \
                any(w in norm(i["text"]) for i in items for w in DANGER_EXTRA):
            return "danger"
        return "info_popup"
    # 攻略提示的內文可能寫「使用寶珠」之類（2026-11-05 主手機：體力值超限回復），
    # 這種彈窗交給 is_continue_or_purchase 判斷（它只看單獨的按鈕字），其他字不算危險。
    # 活動開辦通知「「霸者之塔」出現中！／…的期間內出現！〔設定〕〔OK〕」蓋在冒險分類上（11/19 iPhone 8 B04、B05：
    # 被當成其他選單頁一直點底部主選單，逾時）。只按 OK，不點「設定」
    if any("出現中" in norm(i["text"]) for i in items if 0.25 <= i["y"] <= 0.50) and re.search("期間[內内]出現", "".join(
            norm(i["text"]) for i in items)) and ok_button(items):
        return "info_popup"
    # 標題「攻略提示」本身就夠（2026-12-04 07:20 iPhone 7「體力值超限回復」：橘色 OK 沒讀到，內文「使用寶珠」被當成危險，
    # 四台整輪停掉，fixtures/bond/live1204/iphone7_tip_no_ok）。真的接關／購買字樣照樣由 is_continue_or_purchase 擋；
    # 沒讀到 OK 就交給 info_popup 等下一張，不會亂點（旁邊的「確認」是存截圖，不點）。
    tip = any(norm(i["text"]) == "攻略提示" and 0.15 <= i["y"] <= 0.45 for i in items)
    if is_continue_or_purchase(items) or (not tip and any(w in norm(i["text"]) for i in items for w in DANGER_EXTRA)):
        return "danger"
    if terms_text(items):           # 要比「認不出」先：剛登入時認不出會被當成開場動畫點中央
        return "danger" if any(TERMS_RED.search(norm(i["text"])) for i in items) else "terms_update"
    txt = "".join(norm(i["text"]) for i in items)
    # 0 接關關卡打輸的對話框蓋在戰鬥畫面上（球的標籤還在，以前被當成戰鬥繼續拉彈弓）：要比戰鬥先判斷。
    # 畫面：tools/fixtures/zen/defeat_retry_dialog、reizetsu/08_miracle_can_dialog（主手機，Mac Vision 重新辨識）
    if is_defeat(txt):
        return "defeat"
    if retry_offer(items):
        return "retry_offer"          # 「再挑戰／相同隊伍／再次出擊」：絕不點（AGENTS：書庫再挑戰會重打、扣點數）
    if "怪物箱已滿" in txt or ("怪物BOX" in txt.upper() and "已滿" in txt):
        return "box_full"
    if "尚未在隊伍中編入怪物" in txt:
        # 按「出擊」後跳「尚未在隊伍中編入怪物。〔OK〕」：這個帳號選到的隊伍是空的。以前被當成其他選單頁，
        # 等 10 張回主選單再進房、再出擊，同一個帳號空轉 30 分鐘（11/30、12/1、12/2、12/3 都是 B06，fixtures/bond/live1203）
        return "empty_team"
    if "好友申請" in txt and any(norm(i["text"]) == "不申請" for i in items):
        return "friend_req"
    if "要允許" in txt and "位置" in txt:
        return "location_prompt"
    if "電量不足" in txt and "低耗電模式" in txt:
        return "ios_battery"         # iOS「電量不足／關閉｜低耗電模式」蓋住遊戲（2026-11-21 19:40 iPhone 7，同一點點了 5 次）
    if "徽章達到上限" in txt or "無法獲得更多徽章" in txt or "目前的徽章持有數" in txt:
        return "badge_full"          # 「所持徽章達到上限〔交換〕〔關閉〕」蓋在選單上（2026-11-30 13:13 A01 被當成募集名單，等了 3 分鐘）
    if "選擇顯示模式" in txt and find(items, "關閉", y0=0.75, y1=0.90):
        return "display_mode"        # 改版後主選單跳「選擇顯示模式〔確定〕〔關閉〕」（2026-11-29 簽到抽完轉蛋回主選單，被當成轉蛋動畫連點 60 次）
    # 「連線錯誤／與伺服器的連線失敗」蓋在戰鬥上（2026-11-16 19:27 iPad 被當成戰鬥一直等，5 分鐘後超時）
    if "發生連線錯誤" in txt or "無法順利連線" in txt or "與伺服器的連線失敗" in txt or has(items, "連線錯誤"):   # 後者：點的房間剛關掉或滿了（2026-11-06 主手機卡 100 秒）
        return "conn_error"
    if "體力回復" in txt and "體力罐" in txt and "要回復體力" in txt:
        # 體力不夠：只能用帳上已有的體力罐（AGENTS 紅線 2），不能看廣告、不能用寶珠。
        # 體力框裡出現寶珠／購買／彈窗內的「商店」字樣（底部分頁的「商店」不算）＝可能是寶珠回體力，當危險畫面
        return "danger" if stamina_red_flag(items) else "stamina"
    if not tip and ("要回復體力" in txt or "體力罐" in txt) and "寶珠" in txt:
        return "danger"              # 用寶珠回體力的視窗（沒有「體力罐」按鈕或少了標題）：絕不當成體力罐框
    if has(items, "階級提升") and not ok_button(items) and "連線中" not in txt:   # 完整比對：攻略提示內文有「階級提升或使用寶珠」
        return "rank_up"             # 升級畫面「階級提升／體力回復了！」，點一下就關（2026-11-08 02:14 iPad 認不出，整輪停掉）
    if "體力已回復" in txt:
        return "popup"               # 用完體力罐的確認（OK）
    if "程式發生錯誤" in txt and has(items, "重試"):
        return "app_error"           # 「很抱歉。目前程式發生錯誤。請稍後再試。〔重試〕」（2026-11-17 23:49 iPhone 8 登入時，被當成開場動畫亂點）
    if "途中中斷" in txt or "再度執行" in txt:
        return "popup"               # 「剛剛的資料處理於途中中斷了…」會疊在連線中上面
    if "連線中" in txt:
        return "loading"
    # 每月第一次登入自動開「彈珠好手紀錄」，上面蓋「本月的紀錄／確認目前的紀錄吧〔OK〕」（2027-01-01 iPhone 8 六個小帳全卡在這裡，
    # 以前被當成其他選單頁，底部主選單被蓋住點不到）：只按 OK，之後那一頁照其他選單頁回主選單。fixtures/monthly_record
    if has(items, "本月的紀錄") and "確認目前的紀錄" in txt and ok_button(items):
        return "info_popup"
    if "確定選擇這個英雄果實嗎" in txt:
        return "fruit_confirm"
    # 「獲得的新果實已替換如下！已重置英雄果實。」出現在選定之前（2026-11-05 23:37 iPhone 8 沒有確認那步），
    # 不代表果實選完，只按 OK（fruit_popup，不記 fruit_done）
    if "新果實已替換" in txt or "已重置英雄果實" in txt:
        return "fruit_popup"
    if "未食用的其他果實已替換" in txt:
        return "fruit_replaced"
    if "英雄果實" in txt and (has(items, "依照原樣") or has(items, "選定此能力")):
        if find(items, "OK", y0=0.45, y1=0.80):
            return "fruit_popup"      # 果實頁上蓋著不認得的 OK 彈窗：先按 OK，不算果實選完
        return "fruit"
    if re.search(r"英雄果實\d個選擇", txt):
        return "fruit_list"           # 果實清單但底部沒有按鈕（2026-11-07 iPhone 7 點到清單裡的果實後卡在這頁）
    if "何謂會面獎勵" in txt or "攻略提示" in txt or re.search(r"攻略關卡|關卡的關鍵", txt):
        return "info_popup"           # 會蓋在戰鬥／結算畫面上，要比戰鬥先判斷；「攻略關卡的關鍵」是新關卡開打時的陷阱說明（2026-11-08 訓練冒險卡在這裡）
    if "日期已改變" in txt or (len(items) <= 2 and ok_button(items)):
        return "info_popup"           # 換日彈窗「日期已改變。」只有一個 OK；iPad 上 OCR 只讀到「oK」（2026-11-06 04:02）
    if "勝利圖片" in txt and has(items, "結束"):
        return "victory_pic"          # 過關截圖分享頁（2026-11-05 22:42 iPhone 8）；只點「結束」，不點「儲存」
    if "STAGECLEAR" in txt.upper():
        return "clear"
    # 「換你出招」會同時出現在所有人的畫面（2026-11-04 三台同一秒），只是每輪開始的提示，
    # 不代表輪到自己，所以當一般戰鬥畫面處理。
    # OCR 會把 BATTLE 讀成 BATTTLE；認不出時看左下的 HP 條＋「超速」（2026-11-08 iPad 訓練冒險：
    # 戰鬥畫面被當成彈窗，去點了隊伍卡上的 SS「OK」標記）
    hud = any(norm(i["text"]).upper() == "HP" and i["x"] < 0.2 and 0.70 <= i["y"] <= 0.80 for i in items) and "超速" in txt
    if re.search(r"B\w?A?TT+L?E", txt.upper()) or hud or "思考中" in txt or "換你出招" in txt or len(ball_labels(items)) >= 2:
        return "battle"   # 戰鬥中出現的「OK」是 Strike Shot 可用標記，不是彈窗
    if enhance_page(items):
        return "enhance"            # 要比 result 先：這頁也有「獲得經驗值」。疊著「連線中」時上面已經回 loading（只等）
    if has(items, "特別獎勵") and has(items, "過關獎勵"):
        return "result"
    if "面對面獎勵" in txt or "破關情報" in txt or "獲得經驗值" in txt:
        return "result"
    # 通知橫幅會蓋住結算上方的標題（2026-11-05 22:21 主手機 LINE 通知），只剩下半部的「運氣獎勵」
    if "運氣獎勵" in txt:
        return "result"
    if "何謂會面獎勵" in txt or "攻略提示" in txt:
        return "info_popup"
    if has(items, "玩家受理中"):
        return "lobby"
    if has(items, "選擇隊伍") and has(items, "出擊"):
        return "team_select"
    if has(items, "募集名單"):
        return "room_list"
    if has(items, "快速多人") and has(items, "不指定搜尋"):
        return "mp_filter"
    if "前往轉蛋" in txt:
        return "gacha_promo"
    if has(items, "主選單", y0=0.90) and (mp_button(items) or has(items, "冒險", y0=0.70, y1=0.86)):
        return "home"
    if "MONSTERSTRIKE" in txt.upper() and ("資料修復" in txt or re.search(r"[I|l1!]D[:：]", txt)):
        return "title"
    if has(items, "主選單", y0=0.90):
        return "menu_other"
    ok = [i for i in items if re.sub(r"[^\w]", "", i["text"]) in ("OK", "確定", "關閉") and not ss_light(i)]
    if ok:
        return "popup"
    return "unknown"


SS_LIGHT_X = (0.053, 0.243, 0.428, 0.617, 0.843)


def ss_light(i: Item) -> bool:
    """戰鬥時隊伍卡上「SS 集滿」的 OK 燈（四台實測 x 0.05／0.24／0.43／0.62／0.84，y 主手機 0.75、其他 0.79～0.81）。
    戰鬥畫面剛好沒讀到「BATTLE」時，會被當成彈窗的 OK 去點（到 2026-11-30：刷羈絆約 80 次、訓練冒險 5 次）。
    真正彈窗的 OK 都在中間（x≈0.50）。"""
    return (re.sub(r"[^\w]", "", i["text"]).upper() == "OK" and 0.73 <= i["y"] <= 0.82
            and any(abs(i["x"] - x) <= 0.03 for x in SS_LIGHT_X))


def is_defeat(txt: str) -> bool:
    """打輸的對話框與 GAME OVER（txt 是整張畫面去空白後接起來的字）。寶珠接關是 danger，不在這裡。"""
    return (("再次挑戰" in txt and ("同一關卡" in txt or "上次使用的道具" in txt))
            or ("奇蹟罐" in txt and "回復全部HP" in txt)
            or "真的要放棄" in txt or "確定不繼續挑戰" in txt or "GAMEOVER" in txt.upper())


def retry_offer(items: List[Item]) -> bool:
    """結算後的「再挑戰」畫面：只看短的按鈕字（提示內文寫到「再挑戰」不算）。"""
    return any(len(norm(i["text"])) <= 10 and re.search(r"再挑戰|相同隊伍|再次出擊", norm(i["text"])) for i in items)


def defeat_step(items: List[Item], mem: Dict[str, Any]) -> Action:
    """打輸：不吃奇蹟罐、不再次挑戰，撤退（舊腳本 handle_defeat_retreat 的流程）。只點讀得到的「是／否」，不猜位置。"""
    txt = "".join(norm(i["text"]) for i in items)
    mem["defeated"] = True
    n = mem["defeat_n"] = mem.get("defeat_n", 0) + 1
    if n > 10:
        return stop("打輸後撤退：按了 10 次還在打輸的畫面，停止")
    btn = lambda w: next((i for i in items if norm(i["text"]) == w and 0.45 <= i["y"] <= 0.75), None)
    if "真的要放棄" in txt or "確定不繼續挑戰" in txt:
        b = btn("是")
        return tap(b, "打輸：確認放棄（是）") if b else wait("打輸：等「是」出現")
    if ("奇蹟罐" in txt and "回復全部HP" in txt) or "再次挑戰" in txt:
        b = btn("否")
        what = "不用奇蹟罐" if "奇蹟罐" in txt else "不再次挑戰"
        return tap(b, f"打輸：{what}（否）") if b else wait("打輸：等「否」出現")
    return tap((0.5, 0.65), "打輸：GAME OVER，點畫面")


CONN_RETRY_GAP, CONN_RETRY_MAX = 20.0, 9    # 連線錯誤的「重試」：間隔秒數、最多幾次（12/5 iPhone 8 斷網約 2～3 分鐘才回來）
CONN_OK_WINDOW, CONN_OK_MAX, CONN_OK_GAP = 180.0, 12, 3.0   # 只有 OK 的連線錯誤：3 分鐘內按了 12 次 OK 還跳出就停（隔 3 秒以上才算一次；11/28 曾按 8 次後自己恢復）


def ok_button(items: List[Item]) -> Optional[Item]:
    btn = [i for i in items if re.sub(r"[^\w]", "", i["text"]).upper() in ("OK", "確定", "關閉") and not ss_light(i)]   # OCR 會讀成 oK
    return min(btn, key=lambda i: i["y"]) if btn else None


# ---------- 體力回復（AGENTS 紅線 2：只用帳上已有的體力罐） ----------
# 所有裝置、所有模式（活動、書庫、羈絆、連線房主／加入者、訓練）都一樣；指揮艙「體力罐」開關由 event.step 先擋。
# 規則：持有數要讀得到且 ≥1、按鈕要是完整的「體力罐」、畫面不能有寶珠／購買字樣；任一不符就停，不點。
# 點完不追加任何「是」確認：之後的「體力已回復〔OK〕」走 popup，認不出的畫面照一般規則存圖停。
STAMINA_TAP_MAX = 3          # 同一場最多真的點幾次「體力罐」（第 4 次看到體力框就停）
STAMINA_TAP_GAP = 2.5        # 點完這麼久內看到的還是舊畫面：等，不算次數（和 rank_up 相同做法）
STAMINA_RED_WORDS = ("寶珠", "儲值")   # 接關／購買／付款／CONTINUE／繼續挑戰／全員復活交給 is_continue_or_purchase（它會排除「無接關」等說明字）
TAB_BAR_Y = 0.90             # 底部分頁列（主選單／怪物／商店／轉蛋…）在這之下；「商店」只在彈窗裡才算危險


def stamina_red_flag(items: List[Item]) -> Optional[str]:
    """體力框上不該出現的字（寶珠／購買／付款／接關…，以及彈窗裡的「商店」）。回傳讀到的那段字，沒有就 None。
    真實體力框（tools/fixtures/bond/ipad_stamina）底部分頁就有「商店」，所以「商店」只看 y < TAB_BAR_Y。"""
    if is_continue_or_purchase(items):
        return next((i["text"] for i in items if re.search(r"購買|付款|CONTINUE|接關|繼續挑戰|全員復活|持有寶珠",
                                                             i["text"], re.I)), "接關／購買")
    for i in items:
        t = norm(i["text"])
        if any(w in t for w in STAMINA_RED_WORDS) or ("商店" in t and i["y"] < TAB_BAR_Y):
            return i["text"]
    return None


def stamina_cans_held(items: List[Item]) -> Optional[int]:
    """體力框上的「體力罐持有數：807個」。只取「持有數」後面的數字（不是「消耗體力罐1個」的 1）；
    OCR 把數字拆成同一列右邊另一框（「807個」）也接受。千分位的 , . ，一律去掉。讀不到回 None。"""
    num = r"([0-9](?:[0-9,，.]*[0-9])?)個?"
    tail = re.compile(r"[。．.，,!！]+$")      # 結尾標點（「807個。」）

    def value(t: str) -> Optional[re.Match]:
        return re.fullmatch(num, tail.sub("", t.lstrip(":：")))
    for i in items:
        t = norm(i["text"])
        if "體力罐持有數" not in t:
            continue
        rest = t.split("持有數", 1)[1]
        if tail.sub("", rest.lstrip(":：")):
            m = value(rest)
            if not m:
                return None          # 後面有字但不是數字（讀錯，例如「8O7個」）：當成讀不到
        else:
            nb = [j for j in items if j is not i and abs(j["y"] - i["y"]) < 0.012 and j["x"] > i["x"] and value(norm(j["text"]))]
            if len(nb) != 1:
                return None          # 數字拆到同一列右邊的另一框（可以帶開頭冒號「：807個」）；沒有或不只一個就當讀不到
            m = value(norm(nb[0]["text"]))
        return int(re.sub(r"[,，.]", "", m.group(1)))
    return None


def stamina_step(items: List[Item], mem: Dict[str, Any]) -> Action:
    """體力不夠的視窗：確認是體力罐框、帳上有罐，才點「體力罐」。mem 每一場新建，所以上限是「同一場」。"""
    bad = stamina_red_flag(items)
    if bad:
        # why 不寫「體力罐」三個字：farm_training.on_fail 只要原因含「體力罐」就記成 no_stamina（換下一個帳號、不算連續失敗）。
        # 只有「持有數讀到 0」該這樣記；讀不到、找不到按鈕、點了還在、寶珠字樣都是異常，要算失敗（或 fatal）
        return stop(f"體力回復視窗有寶珠／購買字樣（{bad.replace('體力罐', '體力…')}）：不點、停止", fatal=True)
    held = stamina_cans_held(items)
    if held is None:
        return stop("體力框：持有數讀不到，不確定有沒有罐，不點、停止")
    if held < 1:
        return stop("體力回復：體力罐持有數是 0，沒有罐可用，不點、停止（不用寶珠）")
    if time.time() - mem.get("stamina_t", 0) < STAMINA_TAP_GAP:
        return wait("體力回復：剛點過體力罐，等畫面換掉")
    line = max((i["y"] for i in items if re.search(r"體力罐持有數|要回復體力", norm(i["text"]))), default=1.0)
    b = next((i for i in items if re.sub(r"[^\w]", "", norm(i["text"])) == "體力罐"
              and line + 0.03 <= i["y"] < TAB_BAR_Y and 0.30 <= i["x"] <= 0.70), None)
    if not b:
        return stop("體力框：找不到可點的罐按鈕（說明文字下方、中間那顆），不點、停止")
    n = mem["stamina_n"] = mem.get("stamina_n", 0) + 1
    if n > STAMINA_TAP_MAX:
        return stop(f"體力框：同一場已經點了 {STAMINA_TAP_MAX} 次罐還在這個畫面，停止")
    mem["stamina_t"] = time.time()
    return tap(b, f"體力回復：用體力罐（持有 {held} 個，這一場第 {n} 次）")


# ---------- 商店首頁：刷羈絆的主帳自己回主選單（2026-12-27 使用者指定；AGENTS 紅線 1 例外三） ----------
# 主手機是日常用機，使用者會自己點進商店（12/23 03:29，四台整輪停掉，fixtures/bond/live1227/main16pm_shop）。
# 只有 mem["shop_home"]（farm_bond 的主帳）才走這裡，其他角色、其他腳本看到商店照舊是危險畫面。商店裡的東西一律不點，只點底部「主選單」。
SHOP_MENU = ("購買寶珠", "購買限定禮包", "購買怪彈會員", "登入印章", "禮物轉蛋", "購買讚貼圖", "綜合交換所")
SHOP_TABS = ("主選單", "怪物", "商店", "轉蛋", "好友", "彈珠好手")
SHOP_DIALOG = {"OK", "是", "否", "是否", "確定", "購買", "接關", "CONTINUE"}      # 整段就是這個字＝有彈窗或付款鈕
# 接關、付款單的字樣：畫面上任何地方都不行
SHOP_RED = re.compile(r"接關|繼續挑戰|全員復活|持有寶珠|寶珠不足|使用寶珠|回復體力|付款|密碼|側邊按鈕|APPSTORE|APPLE|CONTINUE|TOUCHID|FACEID", re.I)
# 彈窗、價格的字樣：上方輪播橫幅（SHOP_BANNER 的 y）的廣告詞會有「330元」「寶珠120個」，那一帶不看；彈窗的按鈕都在下面
# （商店首頁本來就有的「寶珠•購買」「僅限1次！能以超值價格購買」不算）
SHOP_POPUP = re.compile(r"取消|關閉|確認|同意|返回|要使用|要購買|嗎[?？]?$|NT\$|[$¥￥]\d|\d元|寶珠\d+個|\d+個寶珠", re.I)
SHOP_BANNER = (0.22, 0.37)
SHOP_TAP_MAX = 3         # 同一場最多自己回主選單幾次；還一直回到商店＝使用者正在用，主帳退出
SHOP_HALF_MAX = 3        # 標題和分頁在、選單字沒讀到（還在載入）：最多再等幾張
SHOP_BLANK = 3           # 主帳：認不出的畫面連續這麼多張，才當成開場動畫去點中央（中央可能是商店的「購買限定禮包」）


def shop_shell(items: List[Item]) -> bool:
    """左上角標題是「商店」、底部分頁沒被蓋住、畫面上沒有彈窗或付款的字。"""
    ts = [(norm(i["text"]), i) for i in items]
    title = any(t == "商店" and i["x"] < 0.25 and 0.14 <= i["y"] <= 0.24 for t, i in ts)
    tabs = {t for t, i in ts if t in SHOP_TABS and i["y"] >= 0.90}
    return title and {"主選單", "商店"} <= tabs and len(tabs) >= 4 and not any(
        re.sub(r"[^\w]", "", t).upper() in SHOP_DIALOG or SHOP_RED.search(t)
        or (SHOP_POPUP.search(t) and not SHOP_BANNER[0] <= i["y"] <= SHOP_BANNER[1]) for t, i in ts)


def shop_front(items: List[Item]) -> bool:
    """遊戲商店的首頁（一排購買項目的選單），上面沒有蓋任何彈窗。"""
    return shop_shell(items) and sum(any(norm(i["text"]).startswith(w) and 0.35 <= i["x"] <= 0.65 for i in items) for w in SHOP_MENU) >= 2


def shop_step(items: List[Item], mem: Dict[str, Any]) -> Optional[Action]:
    """危險畫面其實是商店首頁：連看兩張都是才點底部「主選單」。回 None＝不是（呼叫的人照舊全部停）。"""
    if not mem.get("shop_home") or not shop_shell(items):
        return None
    mem["seen_home"] = True         # 已經在遊戲裡：接下來過場只讀到狀態列時，不可以當成開場動畫點中央（那裡是「購買限定禮包」）
    if any("連線中" in norm(i["text"]) for i in items):
        return wait("商店：連線中，先等、不點")
    if not shop_front(items):
        mem["shop_seen"] = 0
        n = mem["shop_half"] = mem.get("shop_half", 0) + 1
        return wait("商店：還沒載入完，先等、不點") if n <= SHOP_HALF_MAX else None
    mem["shop_half"] = 0
    mem["shop_seen"] = mem.get("shop_seen", 0) + 1
    if mem["shop_seen"] < 2:
        return wait("商店首頁：再看一張，確定停穩了")
    if mem.get("shop_taps", 0) >= SHOP_TAP_MAX:
        return stop(f"商店首頁：已經回主選單 {SHOP_TAP_MAX} 次又回到商店，主帳先退出")
    mem["shop_seen"], mem["shop_taps"] = 0, mem.get("shop_taps", 0) + 1
    return tap(home_tab(items, mem), f"商店首頁：只點底部「主選單」回去（第 {mem['shop_taps']} 次，商店裡的東西都不點）")


def opening_wait(items: List[Item], mem: Dict[str, Any]) -> bool:
    """刷羈絆的主帳看到認不出的畫面：是不是先不要點中央。讀得到底部分頁或商店的字，或還沒連續 SHOP_BLANK 張，都先等。"""
    if not mem.get("shop_home"):
        return False
    mem["blank_n"] = mem.get("blank_n", 0) + 1
    return mem["blank_n"] < SHOP_BLANK or any(norm(i["text"]) in SHOP_TABS or re.search(r"商店|購買|寶珠|禮包|交換所|貼圖", norm(i["text"])) for i in items)


# ---------- 共通：結算與彈窗 ----------
def common_step(screen: str, items: List[Item], mem: Dict[str, Any]) -> Optional[Action]:
    """所有角色都一樣的畫面。回傳 None 表示交給角色自己處理。"""
    if screen != "danger":
        mem.pop("shop_seen", None)      # 離開商店：下次回到商店要重新連看兩張
        mem.pop("shop_half", None)
    if screen not in ("blank", "unknown"):
        mem.pop("blank_n", None)
    if screen == "enhance":         # 要最先看：任何狀態（過關後、轉蛋頁返回中…）都只停、不點，連底部分頁也不點
        return stop("誤入怪物箱的強化頁（素材自動選擇／開始強化）：不點、停止，請先在遊戲裡回主選單")
    if screen == "terms_update":
        return terms_step(items, mem)
    if mem.get("gacha_return") and screen not in ("home", "gacha_promo"):
        tab = home_tab(items, mem)
        if tab:   # 在轉蛋頁：只點底部分頁回主選單，其他一律不點
            return tap(tab, "轉蛋頁：只點底部「主選單」返回")
        return wait("轉蛋頁：等底部分頁出現")
    if screen == "home":
        mem.pop("gacha_return", None)
    if screen == "danger":
        return shop_step(items, mem) or stop("危險畫面（接關／購買／寶珠）：不點、停止", fatal=True)
    if screen == "defeat":
        return defeat_step(items, mem)
    if screen == "retry_offer":
        tab = home_tab(items, mem)
        return tap(tab, "再挑戰畫面：只點底部「主選單」（不點再挑戰、不點 OK）") if tab else \
            stop("再挑戰畫面：沒有底部「主選單」可以離開，不點、停止")
    if screen == "box_full":
        return stop("怪物箱已滿：請先整理怪物箱")
    if screen == "empty_team":
        return stop("隊伍是空的（尚未在隊伍中編入怪物）：請先在遊戲裡幫這個帳號編隊")
    if screen == "friend_req":
        b = next((i for i in items if norm(i["text"]) == "不申請"), None)
        return tap(b, "好友申請：不申請") if b else wait("好友申請：等「不申請」")
    if screen == "ios_home":
        # 遊戲沒開：小帳剛開遊戲時可能先看到幾張主畫面，等一下；一直是主畫面就停（主手機、iPad 腳本不會自己開遊戲）
        n = mem["ios_home_n"] = mem.get("ios_home_n", 0) + 1
        if n > 8:
            return stop("停在 iOS 主畫面：遊戲沒開（請先打開怪物彈珠）")
        return wait("iOS 主畫面：等遊戲開起來（不點）")
    if screen == "victory_pic":
        b = find(items, "結束")
        return tap(b, "勝利圖片：結束（不存圖）") if b else wait("勝利圖片：等「結束」出現")
    if screen == "app_error":
        n = mem["app_error_n"] = mem.get("app_error_n", 0) + 1
        if n > 4:
            return stop("遊戲一直顯示「程式發生錯誤」，重試 4 次都沒好")
        b = find(items, "重試")
        return tap(b, f"程式發生錯誤：重試（第 {n} 次）") if b else wait("程式發生錯誤：等「重試」出現")
    if screen == "ios_battery":
        b = find(items, "關閉", y0=0.45, y1=0.75)
        return tap(b, "iOS 電量不足：關閉（不開低耗電模式）") if b else wait("iOS 電量不足：等「關閉」出現")
    if screen == "display_mode":
        # 使用者指示（2026-11-29）：選左邊「一覽」再按「確定」。只按「關閉」下次還會一直跳出來。
        n = mem["display_mode_n"] = mem.get("display_mode_n", 0) + 1
        if n > 6:
            return stop("「選擇顯示模式」選了一覽、按了確定還是一直出現")
        if n % 2 == 1:
            b = find(items, "一覽", y0=0.35, y1=0.45)
            return tap(b, "選擇顯示模式：選左邊「一覽」") if b else wait("選擇顯示模式：等「一覽」")
        b = find(items, "確定", y0=0.75, y1=0.90)
        return tap(b, "選擇顯示模式：確定（一覽）") if b else wait("選擇顯示模式：等「確定」")
    if screen == "badge_full":
        # 只點右邊的「關閉」，絕不點左邊的「交換」（會花掉徽章）
        n = mem["badge_full_n"] = mem.get("badge_full_n", 0) + 1
        if n > 12:
            return stop("徽章滿了的提醒一直關不掉（或讀不到「關閉」），停止")
        b = find(items, "關閉", y0=0.50, y1=0.80)
        return tap(b, "徽章滿了：關閉（不交換）") if b and b["x"] > 0.5 else wait("徽章滿了：等「關閉」")
    if screen == "location_prompt":
        b = find(items, "不允許")
        return tap(b, "定位權限：不允許") if b else stop("定位權限彈窗找不到「不允許」")
    if screen != "conn_error":
        mem.pop("conn_retry_n", None)
    if screen == "conn_error" and not ok_button(items):
        # 「連線錯誤／連線失敗〔重試〕〔放棄〕」（2026-12-05 20:37 iPhone 8 過關後手機斷 Wi-Fi，原本只認 OK 的版本，等了 90 秒）。
        # 只點「重試」，絕不點「放棄」；每 CONN_RETRY_GAP 秒最多一次，CONN_RETRY_MAX 次還不行就停（手機多半沒網路）
        r, give_up = find(items, "重試"), find(items, "放棄")
        if not (r and give_up):
            return wait("conn_error：等 OK 或「重試」出現")
        if time.time() - mem.get("conn_retry_t", 0) < CONN_RETRY_GAP:
            return wait("連線錯誤：等一下再重試")
        n = mem["conn_retry_n"] = mem.get("conn_retry_n", 0) + 1
        if n > CONN_RETRY_MAX:
            return stop(f"連線錯誤：重試 {CONN_RETRY_MAX} 次還是失敗（手機可能沒網路），停止；沒有點「放棄」")
        mem["conn_retry_t"] = time.time()
        return tap(r, f"連線錯誤：重試（第 {n} 次，不點放棄）")
    if screen == "conn_error":
        # 只有 OK 的連線錯誤：以前沒有上限（2026-12-06 01:56～02:11 iPhone 8 開遊戲就一直跳，按了 222 次 OK，15 分鐘後才超時）。
        # 中間會夾著載入畫面，所以用時間窗算：CONN_OK_WINDOW 秒內已經按了 CONN_OK_MAX 次、又跳出來就停（不點）
        now = time.time()
        ts = [t for t in mem.get("conn_ok_ts", []) if now - t < CONN_OK_WINDOW]
        if len(ts) >= CONN_OK_MAX:
            return stop(f"連線錯誤：{int(CONN_OK_WINDOW)} 秒內按了 {CONN_OK_MAX} 次 OK 還是一直跳出（網路或伺服器有問題），停止")
        if not ts or now - ts[-1] >= CONN_OK_GAP:   # 同一個 OK 會被判斷好幾次才真的點（點完要等畫面變）：隔 CONN_OK_GAP 秒才算一次
            mem["conn_ok_ts"] = ts + [now]
    if screen in ("fruit", "fruit_list", "fruit_confirm", "fruit_popup", "fruit_replaced") and (mem.get("acc") or {}).get("fruit_policy"):
        from ms.screens import fruit as FR       # 刷神殿選果實（只有帶 fruit_policy 的流程）；刷羈絆等沒有這個鍵，走下面原本的
        return FR.policy_step(screen, items, mem)
    if screen in ("conn_error", "info_popup", "popup", "fruit_replaced", "fruit_popup"):
        if screen == "fruit_replaced":
            mem["fruit_done"] = True
            mem["fruit_fade"] = 2     # 接下來 2 張還看得到淡出中的果實畫面，不要再按（2026-11-05 21:52 iPad 多按了一次選定此能力）
        b = ok_button(items)
        return tap(b, f"{screen}：OK") if b else wait(f"{screen}：等 OK 出現")
    if screen == "gacha_promo":
        # 沒有關閉鈕的轉蛋推廣：使用者指示「點前往轉蛋再返回」（2026-11-04）。
        # 轉蛋頁裡什麼都不點，只點底部「主選單」回來（gacha_return）。
        mem["gacha_return"] = mem.get("gacha_return", 0) + 1
        if mem["gacha_return"] > 3:
            return stop("轉蛋推廣：試了 3 次回不到主選單，停止")
        return tap(find(items, "前往轉蛋", exact=False), "轉蛋推廣（沒有關閉鈕）：前往轉蛋，接著回主選單")
    if screen == "stamina":
        return stamina_step(items, mem)
    if screen == "rank_up":
        # 只算真的點下去的次數：剛點完 2.5 秒內看到的還是舊畫面（2026-11-22 19:54 iPhone 7 只點了 3 下就被判 8 次）
        if time.time() - mem.get("rank_up_t", 0) < 2.5:
            return wait("階級提升：剛點過，等畫面關掉")
        mem["rank_up_t"] = time.time()
        mem["rank_up_n"] = mem.get("rank_up_n", 0) + 1
        if mem["rank_up_n"] > 8:
            return stop("階級提升：點了 8 次還在這個畫面，停止")
        return tap((0.5, 0.8), "階級提升：點畫面關掉")
    if screen in ("loading", "blank"):
        return wait(screen)
    if screen == "battle":
        if mem.get("cleared"):
            return wait("已過關，等結算")
        if any("思考中" in norm(i["text"]) for i in items):
            return wait("戰鬥：別人思考中")
        # 不是自己的回合時拉彈弓不會發射，所以戰鬥中每隔一段時間就朝最近的路西法拉一次
        return {"kind": "shoot", "why": "戰鬥：試著朝路西法發射"}
    if screen == "clear":
        mem["cleared"] = True
        return wait("STAGE CLEAR 動畫")
    if screen == "result":
        if mem.get("battled"):
            # 輸了只會出現接關／購買（danger，全部停），不會到結算；所以戰鬥後看到結算就算過關。
            # 2026-11-06 iPhone 7 錯過 STAGE CLEAR 動畫，打完卻被判失敗、沒存回。
            mem["cleared"] = True
        b = ok_button(items)
        return tap(b, "結算：OK") if b else tap((0.5, 0.80), "結算：點畫面跳過")
    if screen == "fruit":
        if mem.get("fruit_fade", 0) > 0:
            mem["fruit_fade"] -= 1
            return wait("英雄果實：已替換，等果實畫面淡出")
        return fruit_step(items, mem)
    if screen == "fruit_list":
        mem["fruit_list_seen"] = mem.get("fruit_list_seen", 0) + 1
        # 使用者確認（2026-11-07）：按鈕不見是因為誤點了清單裡的果實（橘紅框）；在同一點再點一次就取消，按鈕會回來。
        # 只在知道剛才點哪裡時做，而且只做一次。
        xy = mem.get("fruit_tap_xy")
        if mem["fruit_list_seen"] >= 2 and xy and not mem.get("fruit_undo"):
            mem["fruit_undo"] = True
            mem.pop("fruit_btn", None)
            return tap(xy, "英雄果實清單：再點一次剛才誤點的果實，取消選取讓按鈕回來")
        if mem["fruit_list_seen"] < 6:       # 可能只是還在滑入，按鈕等一下就出來
            return wait("英雄果實清單：等底部按鈕出現")
        return stop("英雄果實清單頁沒有「依照原樣／選定此能力」按鈕（可能點到清單裡的果實），不亂點，請手動處理")
    if screen == "fruit_confirm":
        b = next((i for i in items if re.sub(r"[^\w]", "", i["text"]) == "OK"), None)   # 會辨識成「OK.」
        return tap(b, "英雄果實確認：OK") if b else wait("果實確認框：等 OK")
    return None


def fruit_step(items: List[Item], mem: Dict[str, Any]) -> Action:
    """
    維持原狀：「依照原樣」→（原本的果實被選起）「選定此能力」→ 確認 OK → 已替換 OK。
    只按「依照原樣」不算選完，下次登入會再跳出來（2026-11-04 23:26 實機，fixtures/bond/fruit2）。
    只有完全是「特級EL」才換：點那張卡 →「選定此能力」。
    """
    el = next((i for i in items if "特級EL" in norm(i["text"]).upper()), None)
    if el and not mem.get("fruit_el_tapped"):
        mem["fruit_el_tapped"] = True
        return tap(el, f"英雄果實：選特級EL「{el['text']}」")
    b = find(items, "選定此能力") or find(items, "依照原樣")
    if not b:
        return stop("英雄果實畫面找不到按鈕")
    # 果實頁會從下往上滑進來：滑動中讀到的按鈕位置是錯的，點下去會點到清單裡的果實，
    # 底部按鈕就消失、卡在「英雄果實N個選擇」清單（2026-11-07 iPhone 7 三個帳號，按鈕在 y=0.74 被點，正常是 0.91）。
    # 所以同一個按鈕要連續兩張畫面在同一個位置才點。
    key = (norm(b["text"]), round(b["y"], 2))
    prev = mem.get("fruit_btn")
    mem["fruit_btn"] = key
    if not prev or prev[0] != key[0] or abs(prev[1] - key[1]) > 0.015:
        return wait("英雄果實：等按鈕停穩")
    mem["fruit_tap_xy"] = (b["x"], b["y"])     # 萬一點到清單裡的果實，要在同一點再點一次取消
    if "選定此能力" in key[0]:
        return tap(b, "英雄果實：選定此能力")
    return tap(b, "英雄果實：依照原樣（接著要按選定此能力）")


# ---------- 加入者（小帳、主帳） ----------
PW_LOCK_DX = 0.12   # 鎖在「222」右邊這麼遠（遊戲座標）
PW_LOCK_WAIT_S = 5  # 點完鎖等這麼久才算沒點開：要大於主迴圈的連點保護 2.5 秒＋點一下的耗時，不然第 2 下被吞掉、卻算點過 2 次
PW_SEARCH_MAX_S = 20  # 灰鎖時最多等搜尋這麼久（實測一次約 7～9 秒）；過了還讀不到「重新搜尋」就照樣點，不會一直等
PW_BOX_Y = (0.13, 0.28)   # 募集名單右上的暗語框（實測 y 0.185～0.21）


def pw_box(items: List[Item]) -> Optional[Item]:
    """募集名單上的暗語「222」。只看暗語框那一帶：寶珠數剛好是 222 時（y≈0.08）會被當成暗語框，
    量到「＋」按鈕的顏色而判成鎖沒開（2026-11-22 00:02 A28 寶珠 222，連 4 次失敗）。"""
    return find(items, ROOM_PASSWORD, y0=PW_BOX_Y[0], y1=PW_BOX_Y[1])


# 募集名單會從兩邊滑進來（標題從左、右上面板從右）：滑到一半暗語框只露出「22」（2026-12-10 03:06:58 主帳整輪停掉，
# fixtures/bond_slide_1210）。停穩時的 x（遊戲座標，主手機／iPhone 7／8 都一樣，tools/fixtures/{bond,coop} 量的）：
ROOM_LIST_SETTLED_X = {"title": 0.268, "search": 0.517, "pw": 0.804}
ROOM_LIST_SETTLED_TOL = 0.04
PW_SLIDE_MAX = 8    # 連續這麼多張都像在滑入（沒量過的版面）就不再等，回到原本的判斷
PW_BAD_LIMIT = 3    # 停穩後連續這麼多張暗語都不是 222 才停
# 暗語框裡的字（遊戲座標）。停穩時 y：iPad 0.178、iPhone 7／8 0.208、主手機 0.204（.debug_captures/bond/*/*room_list*、tools/fixtures）；
# x 0.804。同一列還有：「友情暗語」標題（y 0.162～0.168，iPad 讀成「友情略嚭」）、暗語「設定」（x 0.92）、
# 鎖（x 0.922，iPad 常讀成單一個「6」）、搜尋的「設定」（主手機 y 0.174，滑入時會滑過來）——都不是暗語框裡的字。
PW_TEXT_Y = (0.16, 0.23)
PW_TEXT_X = (0.72, 0.88)
_NOT_PW_TEXT = ("設定", "友", "情", "暗", "語", "搜")
_PW_DIGITS = re.compile(r"\d{2,3}")


def _pw_row(items: List[Item]) -> List[Item]:
    return [i for i in items if PW_TEXT_Y[0] <= i["y"] <= PW_TEXT_Y[1] and i["x"] > PW_TEXT_X[0]
            and not any(w in norm(i["text"]) for w in _NOT_PW_TEXT)]


def pw_box_other(items: List[Item]) -> Optional[Item]:
    """暗語框裡讀到、但不是 222 的字（呼叫前先確認 pw_box 沒讀到 222）。框的範圍內任何字都算；
    框右邊（x≥0.88）只有 2～3 位數字才算（滑入沒停穩的暗語），單一個字是鎖的圖示（iPad 的「6」）。"""
    return next((i for i in _pw_row(items)
                 if i["x"] < PW_TEXT_X[1] or _PW_DIGITS.fullmatch(norm(i["text"]))), None)


def room_list_sliding(items: List[Item]) -> bool:
    """募集名單還在滑入：讀得到的定位字（標題、右上「搜尋」、暗語框裡的字）有一個不在停穩的位置。
    讀不到定位字不算滑入（照原本的規則判斷）。暗語框只看 2～3 位數字（標題、設定、鎖的「6」不算）。"""
    sx, tol = ROOM_LIST_SETTLED_X, ROOM_LIST_SETTLED_TOL
    title = find(items, "募集名單", y0=0.12, y1=0.24)
    search = find(items, "搜尋", y0=0.12, y1=0.21)
    pw = [i for i in _pw_row(items) if _PW_DIGITS.fullmatch(norm(i["text"]))]
    return bool((title and abs(title["x"] - sx["title"]) > tol)
                or (search and abs(search["x"] - sx["search"]) > tol)
                or any(abs(i["x"] - sx["pw"]) > tol for i in pw))


def lock_is_on(rgb) -> bool:
    """鎖是金色（開）還是灰色（沒開）：金色紅明顯大於藍（實測 (129,117,72)）。"""
    return rgb[0] - rgb[2] > 30


# 「友情暗語／請設定3位數號碼」框（11/20 iPhone 8 B34 錄的，recordings/pw_setup）：
# 點輸入框 → 跳出數字鍵盤（沒有完成鍵）→ 按 3 次「2」→ 點框裡的說明文字收鍵盤 → 綠色「搜尋」
PW_BOX = (0.499, 0.590)
PW_KEY_2 = (0.500, 0.718)       # 數字鍵盤的「2」（iPhone 7／8 的系統鍵盤）
PW_BLANK = (0.500, 0.525)       # 框裡的說明文字：點這裡只會收起鍵盤
PW_NOTE_Y = 0.512               # 說明文字第一行「請設定3位數號碼」（iPhone 8 真圖 live1120/s05～s08）
# iPhone XS 沒有這個框的真圖：不用上面的固定座標，照畫面上讀到的字算——框裡的距離用 iPhone 8 的（兩台都是寬 750 u、彈窗同大小，
# 只差畫面高 1334／1624 u），數字鍵盤的「2」直接點讀到的「ABC」（和 2 是同一顆鍵）。讀不到就等。
# 這是推算的、沒有真圖對過（紅線 5 不猜座標）：PW_UNSEEN 的裝置碰到這個框先停（只算這個帳號失敗，會存圖），拿到真圖核對後再從 PW_UNSEEN 拿掉
PW_FROM_TEXT = {"iphonexs": 1334 / 1624}
PW_UNSEEN = {"iphonexs"}


def pw_places(items: List[Item], mem: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """友情暗語框要點哪裡、輸入框的字和「搜尋」在哪一段 y。PW_FROM_TEXT 的裝置讀不到說明文字回 None。"""
    k = PW_FROM_TEXT.get(mem_dev(mem) or "")
    if not k:
        return dict(box=PW_BOX, key=PW_KEY_2, blank=PW_BLANK, box_y=(0.56, 0.62), go_y=(0.64, 0.73))
    note = find(items, "請設定3位數號碼", exact=False)
    if not note:
        return None
    at = lambda y: note["y"] + (y - PW_NOTE_Y) * k
    return dict(box=(PW_BOX[0], at(PW_BOX[1])), key=find(items, "ABC", y0=0.62), blank=(PW_BLANK[0], at(PW_BLANK[1])),
                box_y=(at(0.56), at(0.62)), go_y=(at(0.64), at(0.73)))


def pw_dialog_step(items: List[Item], mem: Dict[str, Any]) -> Action:
    mem["pw_dlg_n"] = mem.get("pw_dlg_n", 0) + 1
    if mem["pw_dlg_n"] > 25:
        return stop("友情暗語框一直設不好")
    if mem_dev(mem) in PW_UNSEEN:
        return stop("友情暗語框：這台還沒有這個框的真圖，不猜位置、不點；請在手機上手動設 222（這張已存圖，核對後可以改成自動）")
    pos = pw_places(items, mem)
    if not pos:
        return wait("友情暗語框：等說明文字出現")
    kb = has(items, "ABC") and has(items, "DEF", y0=0.65)
    box = next((norm(i["text"]) for i in items if 0.30 <= i["x"] <= 0.70 and pos["box_y"][0] <= i["y"] <= pos["box_y"][1]), "")
    keys = mem.get("pw_keys", 0)
    if box == ROOM_PASSWORD:
        if kb:
            return tap(pos["blank"], "友情暗語框：已輸入 222，點說明文字收起鍵盤")
        b = find(items, "搜尋", y0=pos["go_y"][0], y1=pos["go_y"][1])
        if not b:
            return stop("友情暗語框：找不到「搜尋」")
        return tap(b, "友情暗語框：搜尋（暗語 222）")
    if box and not ROOM_PASSWORD.startswith(box):
        return stop(f"友情暗語框裡是「{box}」，不是 {ROOM_PASSWORD}（不自己刪）")
    if keys >= 3:
        # 按了 3 次還沒讀到 222：OCR 讀單一字常漏，多看幾次；還不對就停（不再多按，免得打成 2222）
        mem["pw_read_n"] = mem.get("pw_read_n", 0) + 1
        if mem["pw_read_n"] >= 4:
            return stop(f"友情暗語框按了 3 次 2，讀到的是「{box}」")
        return wait("友情暗語框：等輸入框顯示 222")
    if not kb:
        if keys:
            return stop("友情暗語框：打到一半鍵盤不見了")
        if time.time() - mem.get("pw_box_t", 0) < 3:
            return wait("友情暗語框：剛點輸入框，等鍵盤出來")
        mem["pw_box_taps"] = mem.get("pw_box_taps", 0) + 1
        if mem["pw_box_taps"] > 3:
            return stop("友情暗語框：點輸入框 3 次都沒跳出鍵盤")
        mem["pw_box_t"] = time.time()
        return tap(pos["box"], f"友情暗語框：點輸入框（第 {mem['pw_box_taps']} 次）")
    mem["pw_keys"] = keys + 1
    return tap(pos["key"], f"數字鍵盤：2（第 {keys + 1} 個）")


def joiner_step(screen: str, items: List[Item], mem: Dict[str, Any]) -> Action:
    # 小帳：果實已經選完（看到「已替換」並按了 OK），畫面也離開結算、不在連線中，就算打完。
    # 不等回主選單的那段讀取與說明彈窗（昨天每個帳號 13～18 秒），接著由 small_loop 關遊戲存回。
    if (mem.get("quick_exit") and mem.get("finished") and mem.get("fruit_done")
            and screen in ("home", "info_popup", "popup", "menu_other")):
        return {"kind": "done", "why": "果實選完、已離開結算"}
    if screen != "room_list":
        mem.pop("pw_bad_n", None)       # 離開募集名單：暗語連續錯誤、滑入的張數重算
        mem.pop("pw_slide_n", None)
        mem.pop("room_list_t", None)    # 再進來時重新等畫面穩定、重新算等搜尋的時間
        mem.pop("pw_search_t", None)
    a = common_step(screen, items, mem)
    if a:
        return a
    if screen == "title":
        return tap((0.5, 0.55), "標題畫面：點一下開始")
    if screen in ("room_list", "team_select", "lobby", "mp_filter"):
        mem["seen_home"] = True      # 已經進到遊戲裡，之後的空白畫面不是開場動畫（不要亂點）
    if screen in ("blank", "unknown") and not mem.get("seen_home"):
        if opening_wait(items, mem):
            return wait("認不出的畫面：先等，不點中央（可能是商店或過場）")
        return tap((0.5, 0.55), "開場動畫：點中央跳過")
    if screen == "home":
        mem["seen_home"] = True
        if mem.get("finished"):
            return {"kind": "done", "why": "打完回到主選單"}
        if mem.get("battled"):
            return stop("戰鬥後回到主選單，但沒看到過關與結算")
        b = mp_button(items)
        if b:
            return tap(b, "主選單：參加多人遊玩")
        mem["home_no_mp"] = mem.get("home_no_mp", 0) + 1
        if mem["home_no_mp"] < 4:      # OCR 偶爾整個字串讀壞，多看幾張再決定
            return wait("主選單：還沒讀到「參加多人遊玩」，再看一次")
        return stop("主選單找不到「參加多人遊玩」")
    if screen == "mp_filter":
        pw = find(items, ROOM_PASSWORD)
        if not pw:
            return stop(f"篩選面板的友情暗語不是 {ROOM_PASSWORD}，請先在遊戲裡設定")
        return tap(find(items, "不指定搜尋"), "篩選面板：不指定搜尋（暗語 222）")
    if screen == "room_list":
        if "請設定3位數號碼" in "".join(norm(i["text"]) for i in items):
            return pw_dialog_step(items, mem)
        tip = find(items, "OK", y0=0.40, y1=0.86)   # 第一次進募集名單的教學彈窗（大家一起玩）
        if tip:
            return tap(tip, "募集名單：教學彈窗 OK")
        # 還在滑入：位置都是偏的（暗語只露出一半、搜尋的「設定」會滑過暗語「設定」的位置、鎖和房間的點也會偏），
        # 這張不判斷也不點。滑入的張數不算進暗語錯誤，也不清掉它
        if room_list_sliding(items) and mem.get("pw_slide_n", 0) < PW_SLIDE_MAX:
            mem["pw_slide_n"] = mem.get("pw_slide_n", 0) + 1
            return wait("募集名單：畫面還在滑入，等停穩再看友情暗語")
        if not room_list_sliding(items):
            mem.pop("pw_slide_n", None)
        if pw_box(items):
            mem.pop("pw_bad_n", None)
        else:
            # B 系列小帳從沒設過暗語，框是空的（11/20 iPhone 7 B37、B36、B34 連續失敗）：點右上「設定」自己設 222。
            # 暗語框（右上，iPad y≈0.178、iPhone y≈0.21）有別的字＝設成別的暗語，不動它，照舊停止
            # （OCR 偶爾漏讀一個字：停穩後連續 PW_BAD_LIMIT 張才停）
            other = pw_box_other(items)
            btn = next((i for i in items if norm(i["text"]) == "設定" and i["x"] > 0.85 and i["y"] < 0.25), None)
            if other or not btn:
                n = mem["pw_bad_n"] = mem.get("pw_bad_n", 0) + 1
                if n < PW_BAD_LIMIT:
                    seen = f"「{norm(other['text'])}」" if other else "空的、也沒有「設定」"
                    return wait(f"募集名單：友情暗語讀到{seen}，不是 {ROOM_PASSWORD}，再看一張（第 {n} 次）")
                return stop(f"募集名單的友情暗語不是 {ROOM_PASSWORD}")
            # 剛進募集名單還在「搜尋中」時點「設定」沒反應（11/20 iPhone 7 B37 第 1 次沒開、第 2 次才開）
            if has(items, "搜尋中"):
                return wait("募集名單：還在搜尋中，等一下再點暗語「設定」")
            if time.time() - mem.get("pw_set_t", 0) < 4:
                return wait("募集名單：剛點了暗語「設定」，等框跳出來")
            if mem.get("pw_set_taps", 0) >= 3:
                return stop(f"點了 3 次友情暗語「設定」，募集名單還是沒有 {ROOM_PASSWORD}")
            mem["pw_set_taps"] = mem.get("pw_set_taps", 0) + 1
            mem["pw_set_t"] = time.time()
            for k in ("pw_keys", "pw_box_taps", "pw_box_t", "pw_read_n", "pw_dlg_n"):
                mem.pop(k, None)
            return tap(btn, f"募集名單：友情暗語是空的，點「設定」（第 {mem['pw_set_taps']} 次）")
        mem.setdefault("room_list_t", time.time())
        if mem.get("pw_lock_on") is False:
            # 剛進募集名單時點右上的按鈕沒反應，等畫面穩定再點（2026-11-05 23:28 新好友06）
            if time.time() - mem["room_list_t"] < 4:
                return wait("募集名單：暗語鎖沒開，等畫面穩定再點")
            # 點完鎖要等畫面更新（會跳「找不到募集」），剛點完看到的還是舊畫面，不算沒點開（2026-11-05 23:25）
            if time.time() - mem.get("pw_lock_t", 0) < PW_LOCK_WAIT_S:
                return wait("募集名單：剛點了暗語鎖，等畫面更新")
            # 鎖在哪種畫面點得動還沒有定論，2 下各試一種：
            # 第 1 下等搜尋完（讀到「重新搜尋」，彈窗、名單底部都有）：旁邊的暗語「設定」在「找不到募集」開著時點得動（recordings/pw_setup
            # s04→s05；bond.log 進名單 6～12 秒點 32 次都開，3～4 秒點 15 次都沒開）。不能只等「沒有彈窗又不在搜尋」：沒有房間時沒有這種畫面。
            # 第 2 下按「重新搜尋」關掉彈窗、等 4 秒就點：2026-11-05 23:31:30 唯一點開鎖的那次，畫面上沒有彈窗
            if has(items, "找不到募集") and mem.get("pw_lock_taps", 0) == 1 and not mem.get("pw_lock_retry"):
                b = find(items, "重新搜尋")
                if b:
                    mem["pw_lock_retry"], mem["room_list_t"] = True, time.time()
                    return tap(b, "募集名單：鎖點了還是灰的，按重新搜尋關掉「找不到募集」再點一次")
            if has(items, "重新搜尋"):
                mem.pop("pw_search_t", None)
            elif not mem.get("pw_lock_retry") and time.time() - mem.setdefault("pw_search_t", time.time()) < PW_SEARCH_MAX_S:
                return wait("募集名單：暗語鎖沒開，還在搜尋，等搜尋完再點")
            if mem.get("pw_lock_taps", 0) >= 2:
                return stop("友情暗語的鎖點了 2 次還是灰的")
            mem["pw_lock_taps"] = mem.get("pw_lock_taps", 0) + 1
            mem["pw_lock_t"] = time.time()
            mem.pop("pw_search_t", None)
            pw = pw_box(items)
            return tap((pw["x"] + PW_LOCK_DX, pw["y"]), "募集名單：友情暗語沒開（鎖是灰的），點鎖打開")
        mem.pop("pw_search_t", None)
        room = next((i for i in items if ROOM_QUEST in norm(i["text"]) and i["y"] < 0.85), None)
        if room and mem.get("hold_join"):
            return wait("募集名單：等小帳先進房（主帳要排在小帳後面）")
        if room:
            mem["room_tapped"] = True
            return tap(room, "募集名單：點時之間 壹的房間")
        mem["empty_searches"] = mem.get("empty_searches", 0) + 1
        b = find(items, "重新搜尋")
        if b and mem["empty_searches"] % 5 == 0:     # 約每 10 秒才重新搜尋一次
            return tap(b, "募集名單：還沒有房間，重新搜尋")
        return wait("募集名單：等房間開好")
    if screen == "team_select":
        # 加入者的選擇隊伍畫面不一定顯示關卡名；房間已在募集名單確認過是時之間
        if not mem.get("room_tapped") and not has(items, "時之間", exact=False):
            return stop("選擇隊伍：不是從時之間的房間進來的")
        if mem.get("hold_join"):
            # 主帳不小心進到選擇隊伍（2026-11-07 12:08 按「重新搜尋」時清單剛好刷新，點進了房間）：
            # 小帳還沒進房就先不出擊，不然主帳會搶到 2P、記錯名字。
            return wait("選擇隊伍：等小帳先進房（主帳要排在小帳後面）")
        return tap(find(items, "出擊"), "選擇隊伍：出擊（用目前隊伍）")
    if screen == "lobby":
        mem["joined"] = True
        return wait("房間：等房主開始")
    if screen == "menu_other":
        return menu_other_step(items, mem)
    return wait(f"認不出的畫面（{screen}）")


def menu_other_step(items: List[Item], mem: Dict[str, Any]) -> Action:
    """其他選單頁：多半是按完「參加多人遊玩／出擊」後的過場（2026-11-04 實測可超過 9 秒），
    先等；連續 10 次都還在才回主選單。"""
    mem["menu_other_n"] = mem.get("menu_other_n", 0) + 1
    if mem["menu_other_n"] < 10:
        return wait("其他選單頁：先等（可能是過場）")
    mem["menu_other_n"] = 0
    return tap(home_tab(items, mem, (0.09, 0.99)), "其他選單頁停太久：回主選單")


# ---------- 房主：沒有 SHORT CUT 時自己從「冒險」找時之間 壹（2026-11-21 使用者在 iPad 示範，fixtures/bond/host_nav） ----------
# 冒險分類（全部）→ 英雄神殿 → 光明神殿（點了展開）→ 時之間•壹 → 選擇遊玩類型「募集多人」→ 選擇隊伍
HOST_NAV: Dict[str, Any] = {"shortcut_bad": False}   # 這次執行中 SHORT CUT 曾指到別的關卡：之後都走冒險


def quest_is_target(items: List[Item]) -> bool:
    return any(re.search(r"時之間\W?壹", norm(i["text"])) for i in items)


def quest_title(items: List[Item]) -> str:
    """選擇隊伍畫面中間的關卡名（「-光明神殿-」下一行，y≈0.33）。數字鍵盤蓋住時（ABC／DEF…）不算；
    一定要先看到「-xx-」那行分類名，才回傳。"""
    if any(norm(i["text"]) in ("ABC", "DEF", "GHI", "JKL") for i in items):
        return ""
    if not any(re.fullmatch(r"[-－一].+[-－一]", norm(i["text"])) and 0.22 <= i["y"] <= 0.34 for i in items):
        return ""
    for it in items:
        t = norm(it["text"])
        if 0.28 <= it["y"] <= 0.38 and 0.3 <= it["x"] <= 0.75 and len(t) >= 3 and \
                not re.search(r"神殿|合計|紀錄|詳情|隊伍|HP|\d{3,}", t):
            return t
    return ""


# 不會經過的關卡頁（左上標題）：看到就是走錯了。冒險分類、英雄神殿、選擇遊玩類型不在這裡
WRONG_PAGE = re.compile(r"追憶書庫|選擇幫手|活動冒險|訓.{1,2}險|霸者之塔|禁忌之獄|未開之|破界星墓|守護獸之森|絕級淘汰賽|訓練場|遊技場|歷戰遺址|神獸聖域|天魔的孤城")
WRONG_MAX = 3           # 同一場走錯關回主選單這麼多次還是錯：停
WRONG_STUCK_S = 20.0    # 點了底部分頁還停在錯的頁面這麼久：再算一次


def wrong_quest(items: List[Item], mem: Dict[str, Any], why: str) -> Action:
    """走到不是時之間 壹的地方：回主選單，之後都走「冒險→英雄神殿→光明神殿→時之間 壹」，這一輪不再用 SHORT CUT。只點底部分頁。
    2026-12-22：改版後 iPad 的 SHORT CUT 多半指向書庫／活動，以前會在錯的關卡點「募集多人」，或每次等 10 張再回主選單無限來回。"""
    HOST_NAV["shortcut_bad"] = True
    mem["no_shortcut_n"] = 0
    mem.pop("quest_ok", None)
    if not mem.get("wrong_on") or time.time() - mem.get("wrong_t", 0) >= WRONG_STUCK_S:
        # 回到主選單之前只算一次（剛點過、畫面還沒換）；一直回不去，每 WRONG_STUCK_S 秒再算一次
        mem["wrong_n"], mem["wrong_t"], mem["wrong_on"] = mem.get("wrong_n", 0) + 1, time.time(), True
    if mem["wrong_n"] > WRONG_MAX:
        return stop(f"{why}：回主選單改走冒險 {WRONG_MAX} 次還是走不到時之間 壹，停止")
    hm = find(items, "主選單", y0=0.90)
    # 底部分頁要點標籤上方的圖示（標籤字點了沒反應，AGENTS 第 5 節）；y 每台不同（tab_bar：iPhone 7／8 0.95、XS 0.909）
    return tap((hm["x"] if hm else 0.09, tab_bar(mem_dev(mem))[0]), f"{why}，回主選單改走冒險")


def host_nav_step(items: List[Item], mem: Dict[str, Any]) -> Optional[Action]:
    txt = "".join(norm(i["text"]) for i in items)
    if ("遊玩類型" in txt or "選擇募集方法" in txt) and not mem.get("quest_ok"):
        # 這兩個框上看不到是哪一關：這一趟沒點過「時之間 壹」就不點「多人」（2026-12 以前 21 次都是點完時之間 壹才出現）
        return wrong_quest(items, mem, "選擇遊玩類型／募集方法：沒有從時之間 壹點進來，不知道是哪一關")
    if "遊玩類型" in txt:        # 「選」會讀錯（12/08 iPad「邋擇遊玩類型」）
        # 只點「多人」（OCR 讀成「糯多人」「募集多人」），絕對不點「單人」
        b = next((i for i in items if "多人" in norm(i["text"]) and i["x"] > 0.5 and 0.45 <= i["y"] <= 0.70), None)
        return tap(b, "選擇遊玩類型：募集多人") if b else wait("選擇遊玩類型：找不到「多人」")
    if "選擇募集方法" in txt:
        # 募集多人之後有時多一步「選擇募集方法：和大家一起／SNS」（2026-11-22 22:42 iPad 沒規則，16 秒後回主選單一直繞圈）。
        # 小帳是從「參加多人遊玩 → 募集名單」找房，對應「和大家一起」；SNS 是分享連結，不點
        # 「起」會讀錯（2026-12-01 iPad「和大家一超」）；左邊只有這一顆，SNS 在右邊
        b = next((i for i in items if re.fullmatch(r".{0,2}大家一.{0,2}", norm(i["text"])) and i["x"] < 0.5 and 0.45 <= i["y"] <= 0.75), None)
        n = mem["recruit_taps"] = mem.get("recruit_taps", 0) + 1
        if n > 4:
            return stop("選擇募集方法：點了 4 次「和大家一起」還在這個畫面")
        return tap(b, "選擇募集方法：和大家一起") if b else wait("選擇募集方法：找不到「和大家一起」")
    row = next((i for i in items if re.search(r"時之間\W?壹", norm(i["text"])) and i["x"] < 0.45), None)
    if row:
        n = mem["one_taps"] = mem.get("one_taps", 0) + 1
        if n > 4:
            return stop("光明神殿：點了 4 次時之間 壹都沒進去")
        mem["quest_ok"] = True
        return tap(row, f"光明神殿：時之間 壹（第 {n} 次）")
    if has(items, "英雄神殿", y1=0.20):
        # 神殿清單：光明神殿在最下面，點了才展開關卡。已展開（看得到時之間／錢之間）就不要再點（會收起來）
        hall = find(items, "光明神殿", exact=False, y0=0.15)
        opened = any(re.search(r"時之間|錢之間|修羅場", norm(i["text"])) for i in items)
        if hall and not opened:
            n = mem["hall_taps"] = mem.get("hall_taps", 0) + 1
            if n > 3:
                return stop("英雄神殿：點了 3 次光明神殿都沒展開")
            return tap(hall, f"英雄神殿：光明神殿（第 {n} 次）")
        n = mem["hall_scroll"] = mem.get("hall_scroll", 0) + 1
        if n > 4:
            return stop("英雄神殿：找不到光明神殿／時之間 壹")
        return {"kind": "drag", "x": 0.5, "y": 0.75, "x2": 0.5, "y2": 0.50, "ms": 600,
                "why": f"英雄神殿：往下捲找{'時之間 壹' if opened else '光明神殿'}（第 {n} 次）"}
    hero = find(items, "英雄神殿", exact=False, y0=0.30, y1=0.65)
    if hero and has(items, "全部", y1=0.32):
        n = mem["hero_taps"] = mem.get("hero_taps", 0) + 1
        if n > 3:
            return stop("冒險分類：點了 3 次英雄神殿都沒進去")
        return tap(hero, f"冒險分類：英雄神殿（第 {n} 次）")
    if has(items, "全部", y1=0.32) and has(items, "推薦", y1=0.32):
        n = mem["all_tab"] = mem.get("all_tab", 0) + 1
        if n > 3:
            return stop("冒險分類：找不到英雄神殿")
        return tap(find(items, "全部", y1=0.32), "冒險分類：切到「全部」找英雄神殿")
    page = next((norm(i["text"]) for i in items if i["x"] < 0.45 and 0.135 <= i["y"] <= 0.205 and WRONG_PAGE.search(norm(i["text"]))), None)
    if page:
        return wrong_quest(items, mem, f"走到「{page}」，不是時之間 壹")
    return None


# ---------- 房主（iPad 副帳） ----------
# 房間裡 1P～4P 四列的位置：(第 1 列標籤的 y, 列距)。由 tools/fixtures 的房間真圖量（iPad 橫放、直放相同；列距都約 128.6 u）
LOBBY_ROWS = {"ipad": (0.281, 0.1000), "iphone8": (0.307, 0.0964), "iphone7": (0.307, 0.0964), "main16pm": (0.327, 0.0795),
              "iphonexs": (0.327, 0.0793)}     # XS：12/22 實機房間圖 live1222/iphonexs_lobby4p


def lobby_joined(items: List[Item], dev: Optional[str]) -> int:
    """房間裡加入了幾個人（不含房主那一列）。每一列有「nP」標籤或玩家名字就算有人（取聯集）；空的列寫「參加者受理中」。
    標籤的號碼是加入順序、不是第幾列（真圖有 3P 在第 4 列），所以用位置分列。什麼都沒讀到的列不算有人。
    2026-12-22 iPad 直放綠色「3P」讀不到，只數標籤會少算。dev 沒有列位置（LOBBY_ROWS）就照舊只數標籤。"""
    is_label = lambda i: i["x"] < 0.2 and bool(re.fullmatch(r"[2-4Z]P", norm(i["text"]).upper()))
    if (dev or "") not in LOBBY_ROWS:
        return sum(1 for i in items if is_label(i))
    y1, step = LOBBY_ROWS[dev or ""]
    n = 0
    for k in (1, 2, 3):
        y = y1 + k * step
        row = [i for i in items if y - 0.25 * step <= i["y"] <= y + 0.30 * step]      # 標籤 +0、名字 +0.012 上下；稱號和下一列不在內
        # 名字靠左（中心 x ≤0.54）；「參加者受理中」在 0.57～0.61，讀錯幾個字也認得（6 個字對到 3 個）
        name = any(0.25 <= i["x"] <= 0.56 and len(norm(i["text"])) >= 2 and sum(c in norm(i["text"]) for c in "參参加者受理中") < 3
                   and not re.search(r"最終確認|將以目前|確定要", norm(i["text"])) for i in row)      # 最終確認框蓋在第 3、4 列上
        n += name or any(is_label(i) for i in row)
    return n


def host_step(screen: str, items: List[Item], mem: Dict[str, Any], expected_joiners: int) -> Action:
    a = common_step(screen, items, mem)
    if a:
        return a
    if screen == "title":
        return tap((0.5, 0.55), "標題畫面：點一下開始")
    if screen == "home":
        mem.pop("quest_ok", None)
        mem.pop("wrong_on", None)
        if mem.get("finished"):
            return {"kind": "done", "why": "打完回到主選單"}
        if mem.get("battled"):
            return stop("戰鬥後回到主選單，但沒看到過關與結算")
        if shortcut_button(items) and not HOST_NAV["shortcut_bad"]:
            mem["no_shortcut_n"] = 0
            # 「冒險」會開關卡分類選單；SHORT CUT 直接到上次的關卡（2026-11-04 23:44 iPad 實機）。有就優先用
            mem["sc_tapped"] = True
            return tap(shortcut_button(items), "主選單：SHORT CUT（直接到上次的時之間）")
        # 剛點完 SHORT CUT 的淡出過場也讀不到字（2026-11-05 21:48 iPad 實機）：先等幾張；
        # 一直沒有（App 重開後就沒有，2026-11-21 使用者示範）或它指到別的關卡，就從「冒險」一路點進去
        mem["no_shortcut_n"] = mem.get("no_shortcut_n", 0) + 1
        if mem["no_shortcut_n"] < (8 if mem.get("sc_tapped") else 4) and not HOST_NAV["shortcut_bad"]:
            return wait("主選單：看不到 SHORT CUT，可能在過場，先等")
        adv = find(items, "冒險", y0=0.70, y1=0.86)
        mem["adv_taps"] = mem.get("adv_taps", 0) + 1
        if not adv and mem["no_shortcut_n"] < 8:
            mem["adv_taps"] -= 1
            return wait("主選單：SHORT CUT、冒險都還沒讀到，先等（可能在過場）")
        if not adv or mem["adv_taps"] > 4:
            return stop("主選單：沒有 SHORT CUT，也點不進「冒險」")
        return tap(adv, "主選單：冒險（沒有 SHORT CUT，自己找時之間 壹）")
    if screen == "team_select":
        if any(re.search(r"時之間\W?[貳二]", norm(i["text"])) for i in items) or (
                not has(items, "時之間", exact=False) and quest_title(items) and not re.search(r"時.?間|之間", quest_title(items))):
            return wrong_quest(items, mem, f"選擇隊伍：關卡不是時之間 壹（{quest_title(items)}）")     # SHORT CUT 指到別的關卡（訓練冒險會改它）
        if has(items, "時之間", exact=False) and not quest_is_target(items):
            mem["no_one_n"] = mem.get("no_one_n", 0) + 1
            if mem["no_one_n"] < 5:
                return wait("選擇隊伍：時之間後面的「壹」沒讀到，先等")
            return stop("選擇隊伍：讀不出是時之間 壹還是貳，不開房")
        if not has(items, "時之間", exact=False):
            # 數字鍵盤或彈窗蓋住關卡名時先等；一直看不到才停
            mem["no_quest_n"] = mem.get("no_quest_n", 0) + 1
            if mem["no_quest_n"] < 5:
                return wait("選擇隊伍：看不到關卡名，先等")
            if not mem.get("quest_ok"):
                return wrong_quest(items, mem, "選擇隊伍：看不到關卡名")
            return stop("選擇隊伍的關卡不是時之間")
        mem["no_quest_n"] = 0
        if not has(items, ROOM_PASSWORD):
            return stop(f"友情暗語不是 {ROOM_PASSWORD}，請先在遊戲裡設定")
        return tap(find(items, "出擊"), "選擇隊伍：出擊開房")
    if screen == "lobby":
        if has(items, "確定要開始冒險", exact=False):   # 「最終確認」框（2026-11-04 23:47 iPad 實機）
            b = find(items, "是")
            return tap(b, "最終確認：是") if b else wait("最終確認：找不到「是」")
        if not any(norm(i["text"]).upper() in ("1P", "IP") for i in items):
            return wait("房間：還在載入")
        joined = lobby_joined(items, mem_dev(mem))
        mem["joined_count"] = joined
        if joined >= expected_joiners:
            b = find(items, "開始")
            return tap(b, f"房間：{joined} 人到齊，開始") if b else wait("房間：找不到開始鈕")
        return wait(f"房間：已加入 {joined}/{expected_joiners}")
    if screen == "menu_other":
        return host_nav_step(items, mem) or menu_other_step(items, mem)
    return wait(f"認不出的畫面（{screen}）")


# ---------- 發射 ----------
def remember_balls(items: List[Item], mem: Dict[str, Any]) -> None:
    """戰鬥中每看到一張畫面，就記下各序數標籤的位置（球心約在標籤下方 0.03）。"""
    pos = mem.setdefault("ball_pos", {})
    labels = ball_labels(items)
    for n, it in player_labels(items).items():
        if n not in labels:
            pos[n] = (it["x"], min(it["y"] + 0.03, 0.72))
    for n, it in labels.items():
        pos[n] = (it["x"], min(it["y"] + 0.03, 0.72))


def slot_of_x(x: float) -> Optional[int]:
    for k, (a, b) in enumerate(((0.0, 0.205), (0.205, 0.395), (0.395, 0.585), (0.585, 0.78)), 1):
        if a <= x < b:
            return k
    return None


def team_bar(items: List[Item], name_y: tuple) -> Dict[str, Any]:
    """底部隊伍列：各槽位的玩家名字、正在「思考中」的槽位。"""
    names: Dict[int, str] = {}
    thinking = None
    for it in items:
        k = slot_of_x(it["x"])
        if not k:
            continue
        t = norm(it["text"])
        if name_y[0] <= it["y"] <= name_y[1] and len(t) >= 2 and k not in names and "BATTLE" not in t.upper():
            names[k] = t
        if "思" in t and name_y[0] - 0.07 <= it["y"] <= name_y[0] + 0.01:
            thinking = k
    return {"names": names, "thinking": thinking}


def my_slots_from_names(names: Dict[int, str], my_name: str) -> List[int]:
    key = norm(my_name).upper()[:4]
    return sorted(k for k, t in names.items() if key and t.upper().startswith(key[:min(len(key), 3)]))


def _prefix_len(a: str, b: str) -> int:
    a, b = norm(a).upper(), norm(b).upper()
    n = 0
    while n < min(len(a), len(b)) and a[n] == b[n]:
        n += 1
    return n


def match_roles(names: Dict[int, str], role_names: Dict[str, str]) -> Dict[str, List[int]]:
    """每一格的名字配給「開頭最長相同」的角色。兩個小帳名字很像（3-01／3-02、10-1／10-2）時
    只比前 3 個字會配錯（2026-11-06 四台一起刷）；同分就不配。"""
    out: Dict[str, List[int]] = {r: [] for r, n in role_names.items() if n}
    for k, t in names.items():
        best, best_n, tie = None, 0, False
        for r, n in role_names.items():
            if not n:
                continue
            key = norm(n)
            m = _prefix_len(key, t)
            if m < min(len(key), 3):          # 至少前 3 個字（名字比 3 字短就要全中）
                continue
            if m > best_n:
                best, best_n, tie = r, m, False
            elif m == best_n:
                tie = True
        if best and not tie:
            out[best].append(k)
    return {r: sorted(v) for r, v in out.items()}


def deduce_slots(names: Dict[int, str], role_names: Dict[str, str], players: int = 3,
                 excl: Optional[Dict[str, set]] = None) -> Dict[str, List[int]]:
    """
    用各台合起來讀到的隊伍列（或房間畫面）名字，推出每個角色的槽位。
    role_names：{"small": 小帳暱稱, "main": "K.L", "host": "K2"}；兩個小帳時是 {"small:iphone8": …, "small:iphone7": …}。
    3 人時房主有 2 格，4 人時 1 格。其他角色都是 1 格。沒有主帳時 role_names 不放 main，規則一樣。
    2 人（房主＋1 個小帳）：每人 2 格，房主 1、3，加入的 2、4（docs/BATTLE_SPEC.md 兩人房）；讀到的名字對不上時照讀到的。
    """
    if players == 2 and len(role_names) == 2 and "host" in role_names:
        base = {r: ([1, 3] if r == "host" else [2, 4]) for r in role_names}
        got = {r: v for r, v in match_roles(names, role_names).items() if v}
        return base if all(set(v) <= set(base[r]) for r, v in got.items()) else got
    host_n = 2 if players == 3 else 1
    need = {r: (host_n if r == "host" else 1) for r in role_names}
    out: Dict[str, List[int]] = {r: v for r, v in match_roles(names, role_names).items()}
    for r in role_names:
        out.setdefault(r, [])
    free = lambda: [k for k in range(1, 5) if k not in {x for v in out.values() for x in v}]
    others_full = lambda r: all(len(out[x]) >= need[x] for x in out if x != r)
    # 其他角色都確定了，剩下的格子就是還缺的那個（房主 2 格時一次補滿）
    for r in role_names:
        if len(out[r]) < need[r] and others_full(r) and len(free()) == need[r] - len(out[r]):
            out[r] = sorted(out[r] + free())
    # 刪去法：某台看到 k 號「思考中」，k 就不是它自己（輪過一圈後每台都推得出來）
    for _ in range(3):
        for r in role_names:
            if len(out[r]) >= need[r]:
                continue
            others = {k for rr, v in out.items() if rr != r for k in v}
            cand = [k for k in range(1, 5) if k not in others and k not in (excl or {}).get(r, set())]
            if len(cand) == need[r]:
                out[r] = cand
    return {r: v for r, v in out.items() if v}


# 暱稱的後備帶（只給列在這裡的裝置）：iPhone XS 的暱稱比較低（2026-12-16 tools/fixtures/xs_1216 都是 y 0.1105；「體力」0.134）。
# 其他裝置不能用：iPhone 8 的體力倒數「1:09」在 y 0.113、主手機稱號下面的「K.L」在 0.1117，暱稱沒讀到時會被當成暱稱（2026-12-16 審查）
HEADER_FALLBACK = {"iphonexs": (0.11, 0.115)}


def header_name(items: List[Item], dev: Optional[str] = None) -> Optional[str]:
    """選單頁左上角的玩家暱稱（募集名單等頁面的頂部列，y≈0.09）。
    dev 是 HEADER_FALLBACK 的裝置時，原本的 0.07～0.11 一個字都沒有才看後備帶（0.11 < y ≤ 0.115）；
    dev 沒給或是其他裝置＝舊行為（只看 0.07～0.11）。"""
    c = [i for i in items if 0.07 <= i["y"] <= 0.11 and i["x"] < 0.35]
    fb = HEADER_FALLBACK.get(dev or "")
    if not c and fb:
        c = [i for i in items if fb[0] < i["y"] <= fb[1] and i["x"] < 0.35]
    return norm(c[0]["text"]) if c else None


def name_matches(shown: str, name: str) -> bool:
    """畫面上的暱稱是不是這個帳號：要相同，或被截斷時開頭至少 4 個字相同（3-01／3-02 不能算同一個）。"""
    # OCR 會把數字 0 讀成字母 O（2026-11-29 B07 讀成「BO7」，整個帳號失敗不存回）：比對前把容易混的字統一
    conf = str.maketrans({"O": "0", "o": "0", "〇": "0", "I": "1", "l": "1", "|": "1"})
    a, b = norm(shown).translate(conf), norm(name).translate(conf)
    if not a or not b:
        return False
    return a == b or _prefix_len(a, b) >= min(len(a), len(b), 4) and (a.startswith(b) or b.startswith(a))


def lobby_names(items: List[Item]) -> Dict[int, str]:
    """房間（玩家受理中）畫面：左邊的 1P～4P 標籤配同一列右邊的玩家名字。
    名字上面那行小字是稱號（例如「失智列車的輪機員」），取同列裡最靠下的那個。"""
    out: Dict[int, str] = {}
    labels = [(int(m.group(1)), it) for it in items
              for m in [re.fullmatch(r"([1-4])P", norm(it["text"]).upper().replace("I", "1").replace("Z", "2"))] if m and it["x"] < 0.2]
    for n, lab in labels:
        row = [it for it in items if it["x"] > 0.25 and abs(it["y"] - lab["y"]) < 0.04
               and "受理中" not in it["text"] and not re.fullmatch(r"[1-4]P", norm(it["text"]).upper())]
        if row:
            out[n] = norm(max(row, key=lambda it: it["y"])["text"])
    return out


def aim(items: List[Item], mem: Dict[str, Any], my_slots: List[int], lucifers: Optional[List[int]] = None) -> Optional[Dict[str, Any]]:
    """
    使用者規則（2026-11-04）：不管是誰，都優先瞄準「最近的路西法」（不含自己）。
    沒有其他路西法時，瞄最近的隊友。
    自己的球：只有一格就是那格；房主兩格時，用「這張畫面沒出現標籤的那格」，
    再不行用「上一個思考中的下一格」。
    回傳 {"me", "target", "from", "to"}；資料不足回傳 None。
    """
    labels = ball_labels(items)
    pos = dict(mem.get("ball_pos", {}))
    for n, it in player_labels(items).items():
        if n not in labels:
            pos[n] = (it["x"], min(it["y"] + 0.03, 0.72))
    for n, it in labels.items():
        pos[n] = (it["x"], min(it["y"] + 0.03, 0.72))
    me = None
    if len(my_slots) == 1:
        me = my_slots[0]
    elif my_slots:
        missing = [s for s in my_slots if s not in labels]
        if len(missing) == 1:
            me = missing[0]
        elif mem.get("last_thinking"):
            nxt = mem["last_thinking"] % 4 + 1
            me = nxt if nxt in my_slots else None
    if me is None or me not in pos:
        return None
    mx, my = pos[me]
    luc = [n for n in (lucifers or []) if n != me and n in pos]
    pool = luc or [n for n in pos if n != me]
    if not pool:
        return None
    target = min(pool, key=lambda n: (pos[n][0] - mx) ** 2 + (pos[n][1] - my) ** 2)
    return {"me": me, "target": target, "from": pos[me], "to": pos[target], "lucifer": bool(luc)}
