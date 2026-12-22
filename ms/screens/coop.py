"""
活動冒險「四台連線」的畫面判斷與導航（farm_coop.py 用）。純函式，可以拿真實畫面離線重播。

房主：主選單 → 冒險 → 活動冒險 → 目標橫幅 → 難度 → 選擇遊玩類型「多人」→（選擇募集方法「和大家一起」）
      → 選擇隊伍（標題是目標關卡、右上有友情暗語 222）「出擊」→ 房間：三台都到齊才「開始」→ 最終確認「是」
加入：主選單「參加多人遊玩」→ 募集名單（房主名字＋目標關卡都對才點）→ 選擇隊伍「出擊」→ 房間等開始
戰鬥、結算、彈窗沿用 event_screens（它再接 training_screens／bond_screens）；暗語鎖、暗語框沿用刷羈絆的 joiner_step。

不走 SHORT CUT：它會記住上次的單人／多人和關卡，每一場都從「活動冒險」走進去最單純。
絕不點「單人」、也不點同一頁的「參加多人遊玩」（那是加入別人的房間）。

真實畫面：房主選單與房間＝刷羈絆（時之間 壹，tools/fixtures/bond）、活動清單＝tools/fixtures/event、event_main。
活動關卡的「募集名單、多人隊伍頁、房間」還沒有真實畫面（2026-11-30），第一次實測先用 --dry 錄。
"""
import re
import time
from typing import Any, Dict, List, Optional

from ms.screens import common as S
from ms.screens import event as E
from ms.screens import training as T
from ms.screens.common import Action, Item, find, has, norm, stop, tap, wait

JOINERS = 3                       # 四台：房主＋3 台加入（三台時 acc["joiners"]＝2）
START_WHY = "房間：全員到齊，開始"
MENU_SCREENS = ("home", "menu_other", "quest_grid", "event_list", "play_type", "helper", "team", "room_list", "mp_filter")
REMATCH = re.compile(r"再|一起|繼續|挑戰|遊玩|出擊|募集")   # 過關後認不出的畫面有這些字：可能是「再打一次」，不點
# 過關後卡在戰鬥／STAGE CLEAR 畫面（2026-12-11 05:19:30→05:27:00 iPhone 8 靜靜等了 7.5 分鐘，別台 05:19:57 就結算完；
# 畫面＝tools/fixtures/coop/iphone8_clear_stuck，認成 clear）：同一段超過 CLEAR_STUCK_S 秒，STAGE CLEAR 畫面每 CLEAR_TAP_GAP_S 秒
# 點一次結算的「點畫面跳過」位置；戰鬥畫面不點、只報一次
CLEAR_STUCK_S = 45
CLEAR_TAP_GAP_S = 15
CLEAR_STUCK_SCREENS = ("battle", "clear")
CLEAR_KEEP_SCREENS = ("loading", "blank")       # 這兩種夾在中間不算離開（不重新計時）


def classify(items: List[Item]) -> str:
    s = E.classify(items)
    if s in ("danger", "extra_chance", "badge_full", "limited_quest"):
        return s                  # limited_quest：限制冒險〔設定〕〔取消〕，不能落到下面的 room_list／lobby 判斷
    if find(items, "選擇募集方法", y0=0.10, y1=0.28):
        return "recruit_method"
    if "連線中斷" in "".join(norm(i["text"]) for i in items) and find(items, "重新搜尋", y0=0.45, y1=0.80):
        return "room_closed"      # 「您與所參加募集名單的連線中斷了。〔重新搜尋〕」＝房主關了房間（文字含「連線中」，原本被當成連線中一直等）
    raw = S.classify(items)
    # 房間、募集名單上會列出活動名稱，不能被當成活動清單
    return raw if raw in ("lobby", "room_list", "mp_filter") else s


def multi_button(items: List[Item]) -> Optional[Item]:
    """選擇遊玩類型的「（募集）多人」。同一頁下面的「參加多人遊玩」是加入別人的房間，不能點。
    文字會讀成「糯多人」「覊多人」；實測 y：iPad 0.573、iPhone 8 0.591、主手機 0.618。"""
    return next((i for i in items if re.fullmatch(r".{0,2}多人", norm(i["text"])) and "參" not in i["text"] and "加" not in i["text"]
                 and i["x"] > 0.5 and 0.50 <= i["y"] <= 0.66), None)


def is_host(text: str, host_name: str, full: str = "") -> bool:
    """畫面上的名字是不是房主。名字前面有徽章圖示，可能被讀成一兩個字（iPad 把「K.L」讀成「OK.L」）：開頭去掉最多 2 個非中文字再比。
    name_matches 容許名字被截斷，名字很短時單獨一個「K」也會算 K2，所以讀到的字不能比房主名字短。
    full：房主自己在房間裡讀到的完整名字（K2（道具全開好嗎））。主手機會把開頭的「K2」整個漏掉，只讀到
    「（道具全開好嗎）」（2026-11-30 演練 5 分鐘都沒進房）：讀到的字（至少 5 個）剛好是完整名字的後半段也算。"""
    a, b = re.sub(r"[^\w]", "", norm(text)), re.sub(r"[^\w]", "", norm(full))
    if len(a) >= 5 and len(b) - len(a) <= len(norm(host_name)) and b.endswith(a) and is_host(full, host_name):
        return True
    t, need = norm(text), min(len(norm(host_name)), 4)
    return any(S.name_matches(t[k:], host_name) for k in range(3)
               if len(t) - k >= need and not re.search(r"[\u4e00-\u9fff]", t[:k]))


def find_room(items: List[Item], host_name: str, tgt: Dict[str, Any], full: str = "") -> Dict[str, Any]:
    """募集名單上「房主名字對、關卡也對」的那一間。回 {"room": 要點的文字或 None, "host": 有沒有看到房主, "lines": 那間寫的關卡字,
    "quest": 沒看到房主、但名單上有目標關卡（可能是別人的，也可能是房主名字沒讀好）}。
    卡片上第一行是房主名字，下面兩行是關卡（刷羈絆實測：+0.027～0.030、+0.048～0.051）。"""
    kws = (tgt["title_kw"],) + tuple(tgt["list_kw"])
    is_quest = lambda i: any(k and k in E.fix(i["text"]) for k in kws) or E.name_hit(i["text"], tgt)
    for h in items:
        if not (0.15 <= h["x"] <= 0.80 and 0.22 <= h["y"] <= 0.80 and is_host(h["text"], host_name, full)):
            continue
        lines = sorted((i for i in items if 0.015 <= i["y"] - h["y"] <= 0.075 and 0.10 <= i["x"] <= 0.75), key=lambda i: i["y"])
        hit = next((i for i in lines if is_quest(i)), None)
        return {"room": hit, "host": True, "lines": [i["text"] for i in lines], "quest": False}
    return {"room": None, "host": False, "lines": [],
            "quest": any(is_quest(i) and 0.22 <= i["y"] <= 0.85 and i["x"] < 0.75 for i in items)}


def zoom_band(screen: str, items: List[Item], mem: Dict[str, Any]) -> Optional[tuple]:
    """這張畫面有沒有「該認得卻認不出」的地方：有就回要放大再讀的範圍（遊戲座標 y），沒有回 None。
    用同一張截圖放大，不多拍。小字、細字原圖讀錯，放大 2 倍常常就讀對了（2026-11-30 募集名單的「K2」）。"""
    acc, tgt = mem["acc"], mem["acc"]["target"]
    if screen == "room_list" and acc["role"] != "host":
        r = find_room(items, acc["host_name"], tgt, acc.get("host_full", ""))
        return (0.22, 0.82) if r["quest"] or (r["host"] and not r["room"]) else None
    if screen == "team" and (mem.get("from_list") or mem.get("room_tapped")):
        return (0.26, 0.42) if not T.bonus_subtitle(items) and E.stage_title(items) and not E.is_target_page(items, tgt) else None
    if screen == "event_list" and acc["role"] == "host":
        return (E.LIST_Y0, E.LIST_Y1) if E.difficulty_rows(items, tgt) and not E.open_row(items, mem, tgt) else None
    return None


def zoom_ok(screen: str, orig: List[Item], z: List[Item], mem: Dict[str, Any]) -> bool:
    """放大後是不是「真的讀到了」才採用。不能只看 zoom_band 變成 None：難度列、標題在放大後不見了也會變成 None。"""
    acc, tgt = mem["acc"], mem["acc"]["target"]
    if screen == "room_list":
        a, b = (find_room(x, acc["host_name"], tgt, acc.get("host_full", "")) for x in (orig, z))
        return bool(b["room"]) or (b["host"] and not a["host"])
    if screen == "team":
        return E.is_target_page(z, tgt) and not T.bonus_subtitle(z)
    return screen == "event_list" and bool(E.open_row(z, mem, tgt))


def go_home(items: List[Item], mem: Dict[str, Any], who: str) -> Action:
    """停在不該出擊的頁面：點底部「主選單」重新走（要點標籤上方的圖示，標籤字點了沒反應）。"""
    n = mem["back_home"] = mem.get("back_home", 0) + 1
    if n > 12:
        return stop(f"{who}：一直回不到主選單")
    hm = find(items, "主選單", y0=0.90)
    return tap((hm["x"], hm["y"] - 0.035), f"{who}，先回主選單") if hm else wait("等底部「主選單」")


def page_ok(screen: str, items: List[Item], mem: Dict[str, Any], tgt: Dict[str, Any]) -> Optional[Action]:
    """選擇隊伍：確認標題與難度是目標關卡。對了回 None；連續 5 張不對就停。"""
    if T.bonus_subtitle(items):
        return stop(f"進到的關卡像是獎勵關卡（{T.bonus_subtitle(items)['text']}），不打，停止", fatal=True)
    if E.is_target_page(items, tgt):
        mem.pop("wrong_page", None)
        return None
    n = mem["wrong_page"] = mem.get("wrong_page", 0) + 1
    if n < 5:
        return wait("確認關卡名稱中")
    t = E.stage_title(items)
    return stop(f"選擇隊伍的關卡不是「{tgt['name']}」（畫面是 {t['text'] if t else '讀不到'}），不出擊")


def sortie_button(items: List[Item]) -> Optional[Item]:
    # 加入者的隊伍頁沒有道具列，「出擊」比房主高（主手機 0.632、iPhone 8 0.661；房主 0.804）
    return next((i for i in items if re.sub(r"[^\w]", "", norm(i["text"])) == "出擊"
                 and 0.35 <= i["x"] <= 0.65 and 0.55 <= i["y"] <= 0.90), None)


def items_step(items: List[Item], mem: Dict[str, Any], tgt: Dict[str, Any], sortie_y: float) -> Optional[Action]:
    """房主的出擊道具：交給單人周回的 E.items_step（同一套顏色判斷與次數上限）。
    多一道保護：道具列上 4200 不只一個（iPad 房主真實畫面 coop/ipad_team_chest_off：沒持有的「HP 回復」愛心也標 4200，
    而且 OCR 順序排在 HP−10% 前面）就分不出哪個是 HP−10%，把 4200 都拿掉，HP−10% 不動（寶箱照常）。"""
    row = lambda i: sortie_y - 0.13 <= i["y"] <= sortie_y - 0.02
    is4200 = lambda i: row(i) and re.sub(r"\D", "", i["text"]).endswith("4200") and len(re.sub(r"\D", "", i["text"])) <= 5
    dup = sum(1 for i in items if is4200(i)) > 1
    if dup:
        items = [i for i in items if not is4200(i)]
    a = E.items_step(items, mem, tgt, sortie_y)
    if dup and mem.get("item_seen", {}).get("敵人 HP−10%") == "找不到":
        mem["item_seen"]["敵人 HP−10%"] = "兩個 4200 分不出，不動"     # 日誌寫真正的原因（不是沒讀到價格）
    return a


def sortie(items: List[Item], why: str, mem: Dict[str, Any]) -> Action:
    b = sortie_button(items)
    if not b:
        return wait("等「出擊」鈕")
    mem["sortie"] = True
    return tap(b, why)


def leave_menu(items: List[Item], mem: Dict[str, Any], what: str) -> Action:
    """加入者停在用不到的選單頁：先等（可能是過場），太久才點底部「主選單」。"""
    n = mem["menu_n"] = mem.get("menu_n", 0) + 1
    if n % 10:
        return wait("過場中，先等")
    return tap(S.home_tab(items, mem, (0.09, 0.97)), f"{what}：停太久，回主選單")


def clear_stuck(screen: str, mem: Dict[str, Any]) -> Action:
    """已過關（mem["cleared"]）卻一直停在 STAGE CLEAR／戰鬥畫面：第一次看到起算，超過 CLEAR_STUCK_S 秒——
    - clear（STAGE CLEAR 字樣，12/11 證據圖就是這種）：點結算的「點畫面跳過」位置（同 common.common_step 的 result 分支 (0.5, 0.8)），
      之後至少隔 CLEAR_TAP_GAP_S 秒才再點；
    - battle（沒有 STAGE CLEAR 字）：不點（(0.5, 0.8) 在戰鬥 HUD 上是第 3 張卡，cleared 萬一誤設會點到亮著的 SS），只報一次。
    回 None＝照原本的判斷。沒過關一律 None（不計時、不點）。tap 的 why 以「結算」開頭：farm_coop 同點 5 次、tap_guard 都豁免
    （和結算一樣），上限靠開打逾時；點擊由 dev.tap 寫日誌（why 帶已等幾秒、第幾次）。第一次（點或報）另外存圖（keep）。
    step 不能寫日誌：battle 那一次只能靠 wait 的 why（指揮艙狀態）＋存圖，要進 event.log 得由 farm_coop 處理。"""
    if not mem.get("cleared") or screen not in CLEAR_STUCK_SCREENS:
        if screen not in CLEAR_KEEP_SCREENS:
            mem.pop("clear_stuck_t", None)
        return None
    now = time.time()
    t0 = mem.setdefault("clear_stuck_t", now)
    if now - t0 < CLEAR_STUCK_S:
        return None
    if screen == "battle":
        if mem.get("clear_stuck_noted"):
            return None
        mem["clear_stuck_noted"] = True
        a = wait(f"結算：過關後 {int(now - t0)} 秒還停在戰鬥畫面（不點：那裡是第 3 張卡），繼續等")
        a["keep"] = "clear_stuck_battle"
        return a
    if now - mem.get("clear_stuck_tap_t", 0.0) < CLEAR_TAP_GAP_S:
        return None
    mem["clear_stuck_tap_t"] = now
    n = mem["clear_stuck_n"] = mem.get("clear_stuck_n", 0) + 1
    a = tap((0.5, 0.80), f"結算：過關後 {int(now - t0)} 秒還停在 STAGE CLEAR 畫面，點畫面跳過（第 {n} 次）")
    if n == 1:
        a["keep"] = "clear_stuck"
    return a


# ---------- 主流程 ----------
def step(screen: str, items: List[Item], mem: Dict[str, Any]) -> Action:
    """mem["acc"]：target（關卡）、role（host／join）、host_name、ready（房主用：三台是不是都在房間裡）、dry、hold。"""
    acc = mem["acc"]
    # 體力不夠（stamina）：房主、加入者、每一台都一樣（AGENTS 紅線 2）。host_step／join_step 不處理，落到 E.step：
    # 指揮艙「體力罐」關著就停；開著由 common.stamina_step 確認持有數 ≥1、沒有寶珠字樣才點「體力罐」
    early = E.early_result(screen, mem, not mem.get("battled"))
    if early:
        return early
    # 限制冒險（★5 以下限定）：只點「取消」再停。要比 host_step／join_step 先：加入者的 join_step 會把
    # 按完取消後的清單當成「不在主選單」去點主選單，停止就不會發生
    lim = E.limited_step(screen, items, mem)
    if lim:
        return lim
    stuck = clear_stuck(screen, mem)
    if stuck:
        return stuck
    if screen == "result":
        # 刷羈絆 2068 筆紀錄：結算點擊中位數 3 次、最多 8 次
        n = mem["result_n"] = mem.get("result_n", 0) + 1
        if n > 20:
            return stop("結算：點了 20 次還沒離開，停止")
    if screen not in ("danger", "extra_chance"):
        if mem.get("cleared") and screen in ("room_list", "mp_filter"):
            return {"kind": "done", "why": f"{acc['target']['name']} 打完回到選單"}
        if not (mem.get("cleared") and screen in MENU_SCREENS) and not (mem.get("defeated") and screen in MENU_SCREENS):
            a = host_step(screen, items, mem) if acc["role"] == "host" else join_step(screen, items, mem)
            if a:
                return a
    if screen == "resume_quest":          # 連線一律不接（單人才接回）：可能是別的模式的關卡
        return stop("有一場中斷的冒險（要重開嗎）：不知道是哪一場，不點，請先在遊戲裡處理")
    if screen == "battle":
        mem["battled"] = True
        if mem.get("cleared"):
            return wait("結算中")
        if any("思考中" in norm(i["text"]) for i in items):
            return wait("等待隊友（思考中）")
        return {"kind": "shoot", "why": "戰鬥：看是不是輪到我"}
    if mem.get("cleared") and screen in ("unknown", "popup") and any(
            len(norm(i["text"])) <= 12 and REMATCH.search(norm(i["text"])) for i in items):
        return wait("過關後有再戰字樣，不點")
    return E.step(screen, items, mem)


def joined_count(items: List[Item], dev: Optional[str] = None) -> int:
    """房間裡加入了幾個人（標籤或名字，和刷羈絆同一套；直放 iPad 的 3P 標籤會讀不到）。"""
    return S.lobby_joined(items, dev)


def confirm_start(items: List[Item], mem: Dict[str, Any]) -> Action:
    """「最終確認：確定要開始冒險？」：按「是」前再數一次人。對話框不會蓋到左邊的 1P～4P（真實：ipad_start_confirm），
    但會蓋住空位的字和第 3、4 列的名字，那兩列主要看標籤。多一個人就停；少讀或按鈕讀不到就多看幾張，還是不對才停。"""
    joined, need = joined_count(items, S.mem_dev(mem)), mem["acc"].get("joiners", JOINERS)
    if joined > need:
        return stop(f"最終確認：房間有 {joined} 人加入（應該是 {need} 人），可能有別人進來，不按「是」")
    n = mem["confirm_n"] = mem.get("confirm_n", 0) + 1
    if joined < need:
        return wait(f"確認人數（{joined}/{need}）") if n < 6 else stop(
            f"最終確認：一直只讀到 {joined}/{need} 人，不按「是」")
    yes, no = (find(items, w, y0=0.50, y1=0.75) for w in ("是", "否"))
    if not (yes and yes["x"] < 0.5):
        # OCR 有時漏讀單字「是」：兩顆鈕左右對稱，用「否」推（和 training_screens 的 resume_quest 一樣）
        yes = {"x": 1 - no["x"], "y": no["y"]} if no and no["x"] > 0.5 else None
    if yes:
        mem["confirm_n"] = 0
        return dict(tap(yes, "最終確認：是"), keep="start_confirm")
    return wait("等「是」鈕") if n < 6 else stop("最終確認：一直讀不到「是」「否」，不點")


def host_step(screen: str, items: List[Item], mem: Dict[str, Any]) -> Optional[Action]:
    acc, tgt = mem["acc"], mem["acc"]["target"]
    if screen != "lobby":
        mem["full_n"] = 0                       # 「連續兩張都到齊」只算同一間房
    if screen in ("event_list", "play_type"):
        mem["from_list"] = True
    if screen == "room_list" and mem.get("from_list"):
        n = mem["host_list_n"] = mem.get("host_list_n", 0) + 1
        return wait("回到募集名單，再看一張") if n < 8 else stop("房主：退回募集名單了（房間可能沒開成），停止")
    if screen in ("team", "helper", "recruit_method", "room_list") and not mem.get("from_list"):
        # 開始時停在別的地方（2026-11-30：iPad 停在刷羈絆收掉房間後的「時之間」隊伍頁）：這一場還沒從活動清單走進來，
        # 這一頁一定不是我們要的，回主選單重新走。底部分頁要點標籤上方的圖示（標籤字點了沒反應）
        return go_home(items, mem, "房主：還沒從活動清單走進來")
    if screen == "mp_filter":
        return go_home(items, mem, "房主：停在多人搜尋頁")      # 沿用的小帳上次是加入者，可能停在這裡
    if screen == "room_closed" and not mem.get("battled"):
        return tap(find(items, "重新搜尋", y0=0.45, y1=0.80), "房主：上次的房間已經關了，重新搜尋（再回主選單）")
    if screen == "play_type":
        b = multi_button(items)
        n = mem["multi_n"] = mem.get("multi_n", 0) + 1
        if n > 12:
            return stop("選擇遊玩類型：一直點不進「多人」")
        return tap(b, "選擇遊玩類型：多人（募集）") if b else wait("等「多人」鈕")
    if screen == "recruit_method":
        # 「起」會讀錯（2026-11-30 iPad 演練讀成「和大家一超」，一直點不進去）：只要求「大家」，限定左邊那顆；右邊是 SNS
        b = next((i for i in items if "大家" in norm(i["text"]) and 0.1 < i["x"] < 0.45 and 0.50 <= i["y"] <= 0.68), None)
        n = mem["recruit_n"] = mem.get("recruit_n", 0) + 1
        if n > 12:
            return stop("選擇募集方法：一直點不進「和大家一起」")
        return tap(b, "選擇募集方法：和大家一起") if b else wait("等「和大家一起」")
    if screen == "helper":
        return stop("房主進到「選擇幫手」（單人遊玩），不是多人，停止")
    if screen == "team":
        bad = page_ok(screen, items, mem, tgt)
        if bad:
            return bad
        # 多人的隊伍頁右上有「友情暗語 222」，單人的沒有：沒看到就不出擊（不會變成自己單人打）
        if not S.pw_box(items):
            n = mem["no_pw"] = mem.get("no_pw", 0) + 1
            return wait("等友情暗語") if n < 5 else stop(
                f"選擇隊伍右上沒有友情暗語 {S.ROOM_PASSWORD}（不是多人的隊伍頁，或暗語不同），不出擊")
        mem.pop("no_pw", None)
        # 出擊道具（寶箱+2、HP−10%）：和單人周回同一套 E.items_step（看橘框、只在狀態不對時點、每個最多 2 次、讀不到顏色不點）。
        # 只有房主會走到這裡（加入者的隊伍頁沒有道具列）；farm_coop 只給主手機、iPhone 7／8 房主放 acc["pixel"]（iPhone 另帶 item_layout），沒有就不動道具
        b = sortie_button(items)
        if b:
            it = items_step(items, mem, tgt, b["y"])
            if it:
                return it
        note = "、".join(f"{k} {v}" for k, v in (mem.get("item_seen") or {}).items())
        a = sortie(items, "選擇隊伍：出擊開房" + (f"（道具：{note}）" if note else "")
                   + (f"（{'、'.join(sorted(mem['item_fail']))} 調不過來，照原樣出擊）" if mem.get("item_fail") else ""), mem)
        if a["kind"] == "tap":
            # 出擊的邊界：遊戲每出擊一場就把道具重設成關（2026-12-11 iPhone 8 實測）。記下這一刻開著的道具，
            # 下一場（新的 mem）第一次讀到關才不算讀數不可信（E.items_step_layout）
            E.items_deployed(acc)
        return a
    if screen == "lobby":
        mem["seen_home"] = True
        if acc.get("dry") and mem.get("ready_once"):
            return {"kind": "dry_done", "why": "演練：全員都進房了，取消房間、不開打"}
        if has(items, "確定要開始冒險", exact=False):
            if not acc.get("ready") or acc.get("dry"):
                return stop("最終確認：不是全員都在房間裡（或正在演練），不按「是」")
            return confirm_start(items, mem)
        if not any(norm(i["text"]).upper() in ("1P", "IP") for i in items):
            return wait("房間載入中")
        joined = mem["joined"] = joined_count(items, S.mem_dev(mem))
        need = acc.get("joiners", JOINERS)
        # 三台時第 4 格還開著：要讀到剛好的空位（「參加者受理中」），連續兩張都一樣才開始，免得漏讀陌生人的「4P」
        empty = sum(1 for i in items if "加者受理中" in norm(i["text"]))
        full = joined == need and (need == JOINERS or empty == JOINERS - need)
        mem["full_n"] = mem.get("full_n", 0) + 1 if full else 0
        if full and acc.get("ready") and need < JOINERS and mem["full_n"] < 2:
            return wait("全員到齊，再確認一張")
        if full and acc.get("ready"):
            if acc.get("dry"):
                mem["ready_once"] = True
                return wait("演練：全員已進房")
            b = find(items, "開始")
            return tap(b, START_WHY) if b else wait("找不到開始鈕")
        return wait(f"等待加入（{joined}/{need}）" + ("：有陌生人或未回報" if joined >= need else ""))
    return None


def join_step(screen: str, items: List[Item], mem: Dict[str, Any]) -> Optional[Action]:
    acc, tgt = mem["acc"], mem["acc"]["target"]
    if screen != "room_list":
        # 離開募集名單（房間、隊伍頁、房主關房…這些畫面不經過 joiner_step）：暗語連續錯誤、滑入的張數重算
        mem.pop("pw_bad_n", None)
        mem.pop("pw_slide_n", None)
    if screen in ("home", "room_list", "team", "lobby", "mp_filter"):
        mem["seen_home"] = True
    if screen in ("home", "mp_filter"):
        if mem.get("battled"):
            return stop("戰鬥後回到主選單，但沒看到過關與結算") if screen == "home" else None
        if acc.get("hold"):
            return wait("演練結束，不加入")
        return S.joiner_step(screen, items, mem)
    if screen == "room_closed" and not mem.get("battled"):
        return tap(find(items, "重新搜尋", y0=0.45, y1=0.80), "房主關了房間：重新搜尋（回募集名單）")
    if screen == "room_list":
        mem["joined_room"] = False
        if acc.get("hold"):
            return wait("演練結束，不加入")
        if "請設定3位數號碼" not in "".join(norm(i["text"]) for i in items):
            # 一直像在滑入（沒量過的版面）：joiner_step 等滿 PW_SLIDE_MAX 張（pw_slide_n）後會回到原本的判斷，
            # 但這裡的「點房間」永遠要停穩才點、沒有自己的上限：等滿就停（安全），不往下走到別的點擊
            if S.room_list_sliding(items) and mem.get("pw_slide_n", 0) >= S.PW_SLIDE_MAX:
                return stop(f"募集名單：連續 {S.PW_SLIDE_MAX} 張以上都像還在滑入（版面沒量過？），不點房間，停止")
            # 還在滑入：222、房間的位置都是偏的，不點房間（交給下面的 joiner_step 等停穩）
            if S.pw_box(items) and mem.get("pw_lock_on") is not False and not S.room_list_sliding(items):
                r = find_room(items, acc["host_name"], tgt, acc.get("host_full", ""))
                if r["room"]:
                    mem["room_tapped"] = True
                    mem.pop("other_quest", None)
                    mem.pop("pw_bad_n", None)
                    mem.pop("pw_slide_n", None)
                    return tap(r["room"], f"募集名單：點 {acc['host_name']} 開的「{tgt['name']}」房間")
                if r["host"]:
                    n = mem["other_quest"] = mem.get("other_quest", 0) + 1
                    if n >= 8:
                        return stop(f"募集名單：{acc['host_name']} 的房間寫的是「{'／'.join(r['lines']) or '讀不到'}」，認不出是「{tgt['name']}」，不進")
                    return wait("找到房主，核對關卡名")
        # 暗語鎖、暗語框、重新搜尋：沿用刷羈絆；把「時之間」的字拿掉，它就不會去點刷羈絆的房間
        rest = [i for i in items if S.ROOM_QUEST not in norm(i["text"])]
        a = S.joiner_step(screen, rest, mem)
        if find_room(items, acc["host_name"], tgt, acc.get("host_full", ""))["quest"]:
            a = dict(a, why=f"{a['why']}（名單上有「{tgt['name']}」，但房主讀起來不是 {acc['host_name']}，不進）")
        return a
    if screen == "team":
        if not mem.get("room_tapped"):
            # 遊戲沒關、上次停在隊伍頁（2026-11-30 起小帳停止後不關遊戲）：不是這一場從房主的房間進來的，不出擊
            return go_home(items, mem, "加入者：隊伍頁不是從房主的房間進來的")
        if acc.get("hold"):
            return wait("演練結束，不加入")
        return page_ok(screen, items, mem, tgt) or sortie(items, "選擇隊伍：出擊（加入房間，用目前隊伍）", mem)
    if screen == "lobby":
        mem["joined_room"] = True
        n1 = S.lobby_names(items).get(1)
        if n1 and not is_host(n1, acc["host_name"], acc.get("host_full", "")):
            n = mem["bad_host"] = mem.get("bad_host", 0) + 1
            if n >= 4:
                return stop(f"房間的 1P 是「{n1}」，不是 {acc['host_name']}：進錯房間，停止")
            return wait("核對房主名字")
        mem.pop("bad_host", None)
        return wait("等房主開始")
    if screen in ("quest_grid", "event_list", "play_type", "recruit_method", "helper", "menu_other", "train_list"):
        return leave_menu(items, mem, "加入者不在主選單")
    return None
