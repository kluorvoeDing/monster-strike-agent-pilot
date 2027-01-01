"""
跟打（只用一台，加入別人開的房間，輪到自己才出手）的畫面判斷。純函式，可以拿真實畫面離線重播。

這裡只「看」，不「點」：沒有任何函式會回傳點擊、也不會解鎖或更改友情暗語（只回報讀到的狀態）。
還沒有腳本接它；流程、缺的畫面、要使用者同意的事見 docs/JOIN_PLAN.md。

原則：認不出來就回 "unknown"（或 None），呼叫端要存圖，連續認不出就停。蓋著沒看過的視窗時能擋到哪裡：
- 募集名單、房間、隊伍、篩選面板：中間（LIST_Y）每個字都要認得，否則 unknown。內容不固定的欄位（稱號、名字、關卡、難度）只核對
  位置和行數，單獨一個字當成雜訊放行。募集名單上房間卡的範圍內不逐字核對，只擋 BUTTONS 和 NOTICE 的字。
- 主選單、戰鬥：中間會出現的字太雜，做不到逐字核對，只擋 BUTTONS、「設定」和 NOTICE 的字；其他視窗會照樣是 home／battle。
- PASS 裡其餘的畫面（結算、讀取中…）照 coop.classify 的結果，沒有另外檢查。
真實畫面：tools/fixtures/{temple/live0101,coop,bond}。房間卡只量過 iPhone 8 與 16 Pro Max，而且名單上都只有一間房。
"""
import re
import unicodedata
from typing import Any, Dict, Iterable, List, Optional, Tuple, Union

from ms.screens import common as S
from ms.screens import coop as C
from ms.screens import event as E
from ms.screens.common import Item, find, has, norm

# coop.classify 的結果裡可以原樣交出去的（都有真實畫面）。其餘（menu_other、popup、info_popup、defeat…）是兜底分類，
# 或沒有「加入者在別人房間」的真圖：沒看過的彈窗會混在裡面，一律當 unknown。
PASS = ("danger", "home", "team", "lobby", "room_closed", "battle", "clear", "result", "loading", "blank", "title", "ios_home",
        "location_prompt", "conn_error", "stamina", "box_full", "badge_full", "empty_team", "resume_quest", "friend_req",
        "extra_chance", "rank_up", "victory_pic", "fruit", "fruit_confirm", "fruit_popup", "fruit_replaced", "fruit_list")
BUTTONS = ("OK", "是", "否", "取消", "確定", "關閉", "重試", "中止", "返回", "離開", "放棄", "繼續", "退出")     # 已知底圖上不該有的鈕：有＝蓋著沒看過的視窗
# 視窗內文常見的字，現有真圖的底圖上都沒有。不放「嗎」「！」：房主名字（K2（道具全開好嗎））、關卡名（出沒！沙漠的快遞）就有
NOTICE = re.compile(r"離開|放棄|中斷|解散|已結束|失敗|無法")
HOST_ONLY = ("開始", "變更順序")      # 房間頁有這些＝自己是房主（coop/iphone7_host_lobby），不是跟打
# 加入者的隊伍頁沒有道具列，「出擊」比較高（主手機 0.633、iPhone 7／8 0.662）；房主、單人的在 0.80 上下，按下去會自己開場、扣體力
JOIN_SORTIE_Y = (0.60, 0.70)
LIST_Y = (0.225, 0.845)               # 募集名單的內容區：上面是標題列，下面是「重新搜尋」（主手機 0.858、iPhone 8 0.884）與分頁列
NONE_TEXT = ("找不到募集", "找不到有效的募集", "有可能是友情暗語不同", "請確認您的定位資訊", "訊號狀況", "重新搜尋")
SEARCH_TEXT = ("搜尋中",)
LOCATE_TEXT = ("定位資訊確認中", "請在電波訊號較強的地方遊玩")


def _plain(t: str) -> str:
    """完整比對用：全形半形統一、常見錯字、去掉空白與標點（「時之間•壹」「時之間、壹」「時之間 壹」是同一個）。"""
    return re.sub(r"[^\w]|_", "", E.fix(unicodedata.normalize("NFKC", str(t))))


def _body(items: List[Item]) -> List[Item]:
    return [i for i in items if LIST_Y[0] <= i["y"] <= LIST_Y[1] and norm(i["text"])]


def _button_over(items: List[Item], extra: Iterable[str] = ()) -> bool:
    words = set(BUTTONS) | set(extra)
    return any(_plain(i["text"]).upper() in words and not S.ss_light(i) for i in _body(items))


def _notice_over(items: List[Item]) -> bool:
    return any(NOTICE.search(norm(i["text"])) for i in _body(items))


def _battle_over(items: List[Item]) -> bool:
    """戰鬥畫面上蓋著視窗（只認得 BUTTONS、「設定」、NOTICE）。隊伍卡上 SS 集滿的 OK 燈（y 0.75～0.83，不在正中間）不算。"""
    return _notice_over(items) or _button_over([i for i in items if not (_plain(i["text"]).upper() == "OK" and i["y"] > 0.74
                                                                        and abs(i["x"] - 0.5) > 0.04)], ("設定",))


def _join_team(items: List[Item]) -> bool:
    """是不是像「加入者」的隊伍頁：出擊鈕的高度，再加上沒有道具列的「持有數」。
    訓練冒險單人的隊伍頁也沒有道具列、長得一樣（training/demo/iphone8/121738），所以呼叫端還要確定是這一場自己點房間進來的。"""
    b = C.sortie_button(items)
    return bool(b) and JOIN_SORTIE_Y[0] <= b["y"] <= JOIN_SORTIE_Y[1] and not any("持有數" in i["text"] for i in items)


def _only(body: List[Item], words: Iterable[str]) -> bool:
    return bool(body) and all(any(w in norm(i["text"]) for w in words) for i in body)


# ---------- 房間、隊伍、篩選面板：中間每個字都要認得 ----------
def _chars(t: str, word: str) -> int:
    return sum(c in word for c in t)


def _lobby_known(items: List[Item]) -> bool:
    """房間頁：四列，每列最多一個標籤、一行稱號、一行名字；有「參加者受理中」的列不能有名字。位置都是真圖量的（以列距為單位）。
    稱號、名字是別人取的，什麼字都可能，所以靠位置和「一列只有一個」擋，不靠內容。"""
    body = _body(items)
    if _button_over(items, HOST_ONLY) or _notice_over(items):
        return False

    def fits(y1: float, step: float) -> bool:
        used = set()
        for i in body:
            t, x, k = norm(i["text"]), i["x"], int((i["y"] - y1) / step + 0.3)
            d, left, w = (i["y"] - y1) / step - k, _left(i), i.get("w", 0.0)
            if i["y"] > 0.70 and (_chars(t, "前往募集名單单") >= 4 and len(t) <= 8 and x < 0.30
                                  or _chars(t, "組隊者變更順序中") >= 5 and len(t) <= 10 and 0.45 < x < 0.62):
                continue
            if not 0 <= k <= 3:
                return False
            if len(t) == 1 and 0.10 < x < 0.22 and 0.3 < d < 0.55:
                continue                   # 頭像上的屬性圖示，讀成「極」之類一個字
            if re.fullmatch(r"[1-4ZTIl]?P", t) and x < 0.20 and abs(d) < 0.06:      # 範圍同 S.lobby_joined（進場時還在滑）
                kind = "label"
            elif k and _chars(t, "參参加者受理中") >= 4 and len(t) <= 9 and 0.54 < x < 0.64 and abs(d) < 0.10:
                kind = "name"              # 和名字互斥
            elif -0.26 <= d <= -0.14 and (0.27 <= left <= 0.30 and w <= 0.30 if w else 0.25 <= x <= 0.56):
                kind = "title"             # 真圖最寬 0.232；置中的視窗文字要寬 0.40 以上左緣才會落在這裡
            elif 0.05 <= d <= 0.17 and (0.25 <= left <= 0.295 or 0.34 <= left <= 0.36 if w else 0.25 <= x <= 0.56):
                kind = "name"              # 左緣有兩種：名字前面有沒有徽章
            else:
                return False
            if (k, kind) in used:
                return False
            used.add((k, kind))
        return True

    return any(fits(*g) for g in sorted(set(S.LOBBY_ROWS.values())))


# 隊伍頁上除了關卡、難度以外的字（_plain 之後）。沒看過的字（例如 ON 的那個開關變成別的字）就是 unknown
TEAM_TEXT = re.compile(r"詳情|ON|紀錄|切換|合計HP|\d{1,6}|隊伍\d{1,2}|上次出擊時的.{2}|好友|彈珠好手|紋章|育成|一次編組|出擊|.")


def _team_known(items: List[Item]) -> bool:
    """隊伍頁：固定的字，加上一個關卡名、正下方一行難度。"""
    if _button_over(items) or _notice_over(items):
        return False
    rest = [i for i in _body(items) if not TEAM_TEXT.fullmatch(_plain(i["text"])) and _plain(i["text"])]
    t = E.stage_title(items)
    if t:
        rest = [i for i in rest if i is not t]
        d = [i for i in rest if 0.012 <= i["y"] - t["y"] <= 0.045 and abs(i["x"] - t["x"]) < 0.04]
        rest = [i for i in rest if not d or i is not d[0]]
    return not rest


# 篩選面板上看過的字。分類會換，新分類沒看過就是 unknown，要補真圖再加
FILTER_TEXT = ("以冒險篩選", "以類型篩選", "快速多人", "設定中", "搜尋", "其他", "一般", "訓練", "活動", "英雄神殿", "守護獸之森", "強化進化", "追憶書庫",
               "期間限定", "禁忌之獄", "禁忌之獄深淵", "絕級淘汰賽", "霸者之塔", "未開之大地", "未開之幻洞", "破界星墓", "神獸聖域", "歷戰遺址",
               "奇想遊技場", "友情暗語", "好運怪物", "怪彈探險團", "導航", "冒險", "不指定搜尋", "重置")


def _filter_known(items: List[Item]) -> bool:
    """篩選面板：字要在 FILTER_TEXT 裡（4 個字以上容許錯約四成：真圖有「業忌之獄」「怪彈𢱌險區」），或是數字、單一個字。
    「設定」只准在「友情暗語」那一列。"""
    if _button_over(items) or _notice_over(items):
        return False
    pw = find(items, "友情暗語", y0=0.60, y1=0.85)

    def known(i: Item) -> bool:
        t = _plain(i["text"])
        if len(t) <= 1 or re.fullmatch(r".?\d{1,4}|最高.{0,3}", t):
            return True
        if t == "設定":
            return bool(pw) and abs(i["y"] - pw["y"]) < 0.015
        return any(t == w or len(w) >= 4 and len(t) == len(w) and sum(a == b for a, b in zip(t, w)) >= 0.6 * len(w) for w in FILTER_TEXT)

    return all(known(i) for i in _body(items))


# ---------- 募集名單 ----------
# 房間卡（遊戲座標）：第 1 行房主名字、第 2 行關卡、第 3 行難度；第 2、3 行左緣對齊。
# 停穩時左緣：iPhone 8 0.2345（bond/20261104-224806/iphone8/073）、主手機 0.2315（coop/main16pm_room_list_*）；
# 還在滑入 0.28（main16pm/129）、0.19（main16pm/143）。左邊頭像會被讀成「極」（x<0.15），不是難度。
CARD_LEFT, CARD_LEFT_TOL = 0.232, 0.012
LINE_GAP = (0.013, 0.028)             # 關卡→難度：實測 0.014～0.022
HOST_GAP = (0.015, 0.036)             # 房主→關卡：實測 0.018～0.029
CARD_DOWN = 0.065                     # 卡片下緣在關卡那行下面多少（第 4 行掉落怪物、最高運氣都在內）
# 兩間房以上的名單還沒有真實畫面（間距、最多幾張都不知道）：先當 unknown。拿到真圖、補好測試才改成 True
MULTI_ROOM_VERIFIED = False
SETTLED_TOL = 0.006                   # 兩張之間移動超過這麼多＝還在動


def _left(i: Item) -> float:
    return i["x"] - i.get("w", 0.0) / 2


def _cards(items: List[Item]) -> List[Dict[str, Any]]:
    """把左緣對齊的「關卡、難度」兩行配成卡片（不管停穩了沒有）。"""
    col = sorted((i for i in _body(items) if 0.15 <= _left(i) <= 0.33 and i["x"] < 0.55), key=lambda i: i["y"])
    out, used = [], set()
    for a, q in enumerate(col):
        if a in used:
            continue
        b = next((k for k in range(a + 1, len(col)) if k not in used and LINE_GAP[0] <= col[k]["y"] - q["y"] <= LINE_GAP[1]
                  and abs(_left(col[k]) - _left(q)) <= 0.008), None)
        host = sorted((i for i in _body(items) if HOST_GAP[0] <= q["y"] - i["y"] <= HOST_GAP[1] and 0.20 <= i["x"] <= 0.75),
                      key=lambda i: i["x"])
        if b is None or not host:
            continue
        used |= {a, b}
        d = col[b]
        zone = [i for i in _body(items) if q["y"] - HOST_GAP[1] <= i["y"] <= q["y"] + CARD_DOWN]
        luck = next((m.group(1) for i in zone for m in [re.fullmatch(r"最高\D{0,2}(\d{1,3})", norm(i["text"]))] if m), None)
        out.append({"host": "".join(norm(i["text"]) for i in host), "quest": norm(q["text"]), "difficulty": norm(d["text"]),
                    "luck": int(luck) if luck else None, "x": q["x"], "y": q["y"], "left": _left(q), "zone": zone})
    return out


def _room_state(items: List[Item]) -> Tuple[str, List[Dict[str, Any]]]:
    """標題是「募集名單」的畫面細分；回 (狀態, 房間)。"""
    body = _body(items)
    txt = "".join(norm(i["text"]) for i in body)
    if "請設定3位數號碼" in txt:
        return "pw_dialog", []             # 友情暗語輸入框：不處理，呼叫端要停
    if "大家一起玩" in txt and "可以從這裡參加" in txt:
        return "room_list_tip", []         # 第一次進來的教學視窗（bond/live1120/s09），後面的房間被蓋住
    if S.room_list_sliding(items):
        return "room_list_sliding", []
    if _only(body, NONE_TEXT):
        return ("room_list_none", []) if "找不到" in txt else ("unknown", [])
    if _button_over(items) or _notice_over(items):
        return "unknown", []
    if _only(body, LOCATE_TEXT):
        return "room_list_locating", []
    if not body or _only(body, SEARCH_TEXT):
        return "room_list_searching", []   # 搜尋圖示轉到一半時「搜尋中」讀不到字（coop/iphone8_room_list_empty）
    cards = _cards(items)
    covered = {id(i) for c in cards for i in c["zone"]}
    if not cards or any(id(i) not in covered for i in body):
        return "unknown", []               # 有解釋不了的字：可能是第 2 間房、或沒看過的視窗
    if len(cards) > 1 and not MULTI_ROOM_VERIFIED:
        return "unknown", []
    if any(abs(c["left"] - CARD_LEFT) > CARD_LEFT_TOL for c in cards):
        return "room_list_sliding", []
    return "room_list", [{k: v for k, v in c.items() if k not in ("left", "zone")} for c in cards]


def parse_rooms(items: List[Item]) -> Optional[List[Dict[str, Any]]]:
    """名單上的房間 [{host, quest, difficulty, luck, x, y}]（x、y＝畫面上讀到的關卡名位置，不是推算的）。
    []＝確定現在沒有房間；None＝看不懂、還在動、還在搜尋或不是募集名單：不能當成沒有房間，也不能點。
    host 常讀壞（「K2（…）」讀成「12（…）」「（…）」）：只給紀錄用，不拿來判斷。"""
    if C.classify(items) != "room_list":
        return None
    state, rooms = _room_state(items)
    return rooms if state == "room_list" else [] if state == "room_list_none" else None


def rooms_settled(prev: Optional[List[Dict[str, Any]]], now: Optional[List[Dict[str, Any]]]) -> bool:
    """連續兩張是不是同一份、停著不動的名單（名單會自己刷新、卡片會滑入：沒停穩不准點）。"""
    return bool(prev and now) and len(prev) == len(now) and all(
        _plain(a["quest"]) == _plain(b["quest"]) and _plain(a["difficulty"]) == _plain(b["difficulty"])
        and abs(a["x"] - b["x"]) <= SETTLED_TOL and abs(a["y"] - b["y"]) <= SETTLED_TOL for a, b in zip(prev, now))


# ---------- 整張畫面 ----------
def classify_join(items: List[Item]) -> str:
    """跟打用的畫面分類。認不出來是 "unknown"；蓋著沒看過的視窗時能擋到哪裡，見檔案開頭。
    除了 PASS，另外分出：mp_filter、mp_filter_help、join_failed，以及募集名單的 room_list、room_list_none、room_list_searching、
    room_list_locating、room_list_sliding、room_list_tip、pw_dialog。
    蓋在主選單、戰鬥上的視窗，只有寫著 BUTTONS、「設定」、NOTICE 的才擋得住；其他（例如房主在考慮接關的等待畫面）會照樣是 home／battle。
    篩選面板上本來就有「快速多人」「設定中」的字，所以「快速多人」有沒有打開，目前看不出來。"""
    s = C.classify(items)
    if s == "danger":
        return s
    txt = "".join(norm(i["text"]) for i in items)
    if "連線中斷" in txt and s != "room_closed":
        return "unknown"                   # coop.classify 會因為有「連線中」三個字當成讀取中一直等；戰鬥中斷線還沒有真圖
    if s == "conn_error":
        return "join_failed" if "無法順利連線至" in txt and "您所選擇的募集名單" in txt else s
    if find(items, "何謂以冒險篩選", y0=0.20, y1=0.35) and S.ok_button(items):
        return "mp_filter_help"
    if s == "room_list":
        return _room_state(items)[0]
    if s == "battle":
        return "unknown" if _battle_over(items) else s
    if s == "home":
        return "unknown" if _button_over(items, ("設定",)) or _notice_over(items) else s
    if s == "mp_filter":
        return s if _filter_known(items) else "unknown"
    if s == "lobby":
        return s if _lobby_known(items) else "unknown"
    if s == "team":
        return s if _join_team(items) and _team_known(items) else "unknown"
    return s if s in PASS else "unknown"


def team_page_room(items: List[Item]) -> Optional[Dict[str, Any]]:
    """隊伍頁上寫的關卡與難度（給 allow_room 再查一次：點下去那一刻名單可能剛好刷新，進到別間）。
    標題列沒讀到（coop/iphone8_team_roa_join 就是）回 None：不能出擊。"""
    if classify_join(items) != "team":
        return None
    t = E.stage_title(items)
    d = t and next((i for i in items if 0.012 <= i["y"] - t["y"] <= 0.045 and abs(i["x"] - t["x"]) < 0.15), None)
    return {"quest": re.sub(r"^[-－—一]+|[-－—一]+$", "", norm(t["text"])), "difficulty": norm(d["text"])} if t and d else None


# ---------- 哪些房間可以進 ----------
# 只放行簡單難度；究極以上（含超究極、爆絕、轟絕…）就算寫在名單上也不進（AGENTS 紅線 3：可能打輸的高難關先問）
EASY = ("初級", "中級", "上級", "極", "時之間壹")
REWARD = re.compile(r"獎|勵|限時|特別")


def allow_room(room: Optional[Dict[str, Any]], allow: Iterable[Dict[str, str]]) -> Tuple[bool, str]:
    """這間能不能進，回 (可不可以, 原因)。allow＝使用者同意的關卡 [{"quest": "光明神殿", "difficulty": "時之間 壹"}]，空的就全部不進。
    關卡、難度都要完整相同：不容錯字（壹／貳只差一個字），也不看有沒有包含（超究極包含究極）。"""
    q, d = _plain((room or {}).get("quest") or ""), _plain((room or {}).get("difficulty") or "")
    if not q or not d:
        return False, "關卡或難度沒讀到，不進"
    if REWARD.search(q + d):
        return False, f"「{q} {d}」像是獎勵關，不進"
    if d not in {_plain(e) for e in EASY}:
        return False, f"難度「{d}」不在簡單難度內，不進"
    if not any(_plain(a.get("quest", "")) == q and _plain(a.get("difficulty", "")) == d for a in allow):
        return False, f"「{q} {d}」不在同意的關卡名單，不進"
    return True, f"「{q} {d}」在名單內"


# ---------- 人數與自己的格子 ----------
def party_size(items: List[Item], dev: str = "iphone8") -> Optional[int]:
    """房間現在幾個人（含房主）。四列都說得清楚（有人或「參加者受理中」）才回，否則 None。
    這是這一張的人數：開打前還可能有人進出，要用最後一張，開打後再和戰鬥隊伍列核對。
    沒看過的視窗剛好蓋掉一列、它的字落在名字的位置時會多算一個人：要和同一張的 room_names（標籤、名字都要有）一起用。"""
    if dev not in S.LOBBY_ROWS or classify_join(items) != "lobby":
        return None
    y1, step = S.LOBBY_ROWS[dev]
    row = lambda k: [i for i in items if y1 + (k - 0.25) * step <= i["y"] <= y1 + (k + 0.30) * step]
    waiting = lambda i: sum(c in norm(i["text"]) for c in "參参加者受理中") >= 3
    host = [i for i in row(0) if not waiting(i) and 0.25 <= i["x"] <= 0.56 and len(norm(i["text"])) >= 2]
    empty = sum(any(waiting(i) for i in row(k)) for k in (1, 2, 3))
    n = S.lobby_joined(items, dev)
    return n + 1 if host and n >= 1 and n + empty == 3 else None


def room_names(items: List[Item], dev: str = "iphone8") -> Optional[List[str]]:
    """房間頁上每個人的完整名字（房主在最前面），給 own_slots_exact 用。讀到的名字數和人數不一樣（有一列沒讀好）回 None。
    和 party_size 要用同一張，而且是開打前最後一張。"""
    got = S.lobby_names(items)
    return [got[k] for k in sorted(got)] if got and len(got) == party_size(items, dev) else None


_LOOKALIKE = str.maketrans({"O": "0", "o": "0", "〇": "0", "I": "1", "l": "1", "|": "1"})


def _mistakable(t: str, my: str) -> bool:
    """t 不是我的名字，但截短或讀錯之後可能和我的一樣：0/O、1/I/l 當成同一個字；
    前面的徽章可能被讀成 1～2 個非中文字（同 coop.is_host），去掉後再比開頭。"""
    key = lambda a: a.translate(_LOOKALIKE).upper()
    return t != my and any(key(t[k:]).startswith(key(my)) and not re.search(r"[\u4e00-\u9fff]", t[:k]) for k in range(3))


def own_slots_exact(names: Union[Dict[int, str], Iterable[Dict[int, str]]], me: str, players: int, room_names: Iterable[str]) -> List[int]:
    """自己是哪幾格（加入者，不是房主）。有任何疑問都回 []（＝不出手）。
    names＝戰鬥隊伍列讀到的 {格: 名字}，可以給「這一場」累積的很多張；room_names＝房間頁讀到的完整名字（見 room_names()）。
    - 名單要剛好 players 個人，我的名字剛好一次，而且沒有別人的名字會和我的搞混（_mistakable）。
    - 隊伍列的名字要完整相同。隊伍列會把長名字截短（「4-3 嘉蘭」只剩「4-3」）：長名字的帳號配不到是正常的，不改成比開頭。
      只讀到我名字的前幾個字（「6-1」讀成「6-」）不算證據；同一格又讀到別的字就是分不清。
    - 兩人房：加入者是 2、4 兩格（docs/BATTLE_SPEC.md），兩格都讀到我才算。只讀到一格、或對方 1、3 同名都不夠：
      三人房的房主也是 1、3 兩格，第 4 格是第三個人（bond/20261104-224806/iphone8/149～166）。人數、名單可能是他進房前讀的，也不能拿來補。
    - 三、四人房：剛好一格才算。"""
    my = norm(me)
    room = [norm(r) for r in room_names or () if norm(r or "")]
    if not my or players not in (2, 3, 4) or len(room) != players or room.count(my) != 1 or any(_mistakable(r, my) for r in room):
        return []
    seen: Dict[int, set] = {1: set(), 2: set(), 3: set(), 4: set()}
    for f in [names] if isinstance(names, dict) else names:
        for k, v in f.items():
            t = norm(v or "")
            if k in seen and t and not (t != my and my.startswith(t)):
                seen[k].add(t)
    hit = [k for k in seen if my in seen[k]]
    if any(len(seen[k]) > 1 for k in hit) or any(_mistakable(t, my) for v in seen.values() for t in v):
        return []
    if players > 2:
        return hit if len(hit) == 1 else []
    if any(not (a.startswith(b) or b.startswith(a)) for a in seen[1] for b in seen[3]):
        return []                          # 1、3 應該是同一個房主：不同名字＝不只兩個人（或讀錯）
    return hit if hit == [2, 4] else []


# ---------- 回合時限 ----------
SIMPLE_AFTER_S = 15.0     # 輪到自己這麼久還沒算好完整路線：改打一個現在看得到的目標
GIVE_UP_S = 25.0          # 一回合約 30 秒（第三方資料，沒有實機量過）；同 farm_coop.THINK_MAX_AGE_S。超過就不出手，等下一回合
SIGHT_MAX_AGE_S = 8.0     # 球、目標的位置最多用幾秒前的截圖（出手時位置的年齡 95% 在 7.4 秒內）
TURN_SEEN_MAX_AGE_S = 3.0 # 最近一張「還是自己回合」的截圖最多幾秒前。借用 farm_coop.THINK_FRESH_S，跟打沒有實測


def turn_deadline(turn_t: Optional[float], now: float, ball: Optional[Dict[str, Any]], targets: Iterable[Dict[str, Any]] = (),
                  plan: Optional[Dict[str, Any]] = None, aspect: float = 750 / 1334, *, turn_seen_t: Optional[float], fired: bool) -> Dict[str, Any]:
    """輪到自己之後現在該做什麼：{"mode", "target", "why"}。只做決定，不算角度、不出手。
    turn_t＝這一回合第一次確認輪到自己的「截圖時間」；turn_seen_t＝最近一次還看到是自己回合（自己的卡浮起、沒有思考中）的截圖時間；
    fired＝這一回合已經出手（換到下一回合才清掉）。後兩個一定要給：少了就分不出回合已經結束，會在別人的回合出手。
    ball、targets＝{"x", "y", "t"}，t 是看到它的截圖時間；plan＝算好的路線，至少要有 {"target": {"x", "y", "t"}}（算路線時用的那個目標）。
    mode：wait 等｜plan 照完整路線打｜simple 打 target（離球最近、這一回合看得到的）｜find_ball 先找球（拉弓看箭頭）｜skip 這回合不打。
    球和目標都要是「這一回合、而且夠新」的截圖看到的，路線的目標也一樣，不合格就當成路線還沒好；沒有看得到的目標永遠不打（AGENTS 紅線 5）。"""
    def out(mode: str, why: str, target: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        return {"mode": mode, "target": target, "why": why}

    def seen(o: Optional[Dict[str, Any]]) -> bool:
        return bool(o) and all(o.get(k) is not None for k in ("x", "y", "t")) and turn_t <= o["t"] <= now and now - o["t"] <= SIGHT_MAX_AGE_S

    if turn_t is None or now < turn_t:
        return out("wait", "還沒確認輪到自己")
    if fired:
        return out("skip", "這一回合已經出手，等下一回合")
    if turn_seen_t is None or not turn_t <= turn_seen_t <= now or now - turn_seen_t > TURN_SEEN_MAX_AGE_S:
        return out("wait", "最近沒有看到還是自己的回合，可能已經換人，不出手")
    dt = now - turn_t
    if dt >= GIVE_UP_S:
        return out("skip", f"輪到自己已經 {dt:.0f} 秒，可能快換人了，這回合不出手")
    goal = plan.get("target") if plan else None
    plan_ready = seen(goal)
    if (plan_ready or dt >= SIMPLE_AFTER_S) and not seen(ball):
        return out("find_ball", "這一回合還沒看到自己的球，先找球，不出手")
    if plan_ready:
        return out("plan", "照算好的路線打", goal)
    if dt < SIMPLE_AFTER_S:
        return out("wait", f"第 {dt:.0f} 秒，等完整路線")
    vis = [t for t in targets if seen(t)]
    if not vis:
        return out("wait", f"第 {dt:.0f} 秒，沒有看得到的目標，不出手")
    best = min(vis, key=lambda t: (t["x"] - ball["x"]) ** 2 + ((t["y"] - ball["y"]) / aspect) ** 2)
    return out("simple", f"第 {dt:.0f} 秒還沒有完整路線，改打最近的看得到的目標", best)


# ---------- 房主離開、暗語狀態 ----------
def host_lost(items: List[Item], dev: str = "iphone8") -> Optional[bool]:
    """房主是不是離開了。True＝房間頁跳「連線中斷了」（coop/iphone8_after_cancel）；False＝房間頁每個字都認得，而且每一列（含房主）的標籤、名字都讀到了；
    None＝不知道。戰鬥中房主離開還沒有真實畫面，所以戰鬥中永遠是 None，不能當成「房主還在」。"""
    s = classify_join(items)
    return True if s == "room_closed" else False if room_names(items, dev) else None


def password_state(items: List[Item], lock_rgb: Optional[Tuple[float, float, float]] = None) -> Dict[str, Any]:
    """友情暗語現在的狀態，只回報、不更改：{"code", "lock"}。
    code："222" 之類讀到的字；""＝框是空的；None＝沒讀到或不是這種畫面。鎖關著時框裡照樣寫 222，所以兩個要分開看。
    lock：True 鎖開著（金色）／False 沒開（灰色）／None 沒量。lock_rgb＝鎖圖示的平均顏色（S.PW_LOCK_DX，只在募集名單量過）。"""
    code = None
    if find(items, "募集名單", y0=0.12, y1=0.24):
        if not S.room_list_sliding(items) and find(items, "友情暗語", y0=0.12, y1=0.21):
            box = S.pw_box(items) or S.pw_box_other(items)
            code = norm(box["text"]) if box else ""
        return {"code": code, "lock": None if lock_rgb is None or not code else S.lock_is_on(lock_rgb)}
    label = find(items, "友情暗語", y0=0.60, y1=0.85) if has(items, "不指定搜尋") else None
    if label:                              # 篩選面板：「友情暗語 222 設定」同一列
        box = next((i for i in items if abs(i["y"] - label["y"]) < 0.015 and re.fullmatch(r"\d{2,3}", norm(i["text"]))), None)
        code = norm(box["text"]) if box else None
    return {"code": code, "lock": None}
