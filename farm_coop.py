"""
多台連線周回活動冒險（2026-11-30 怪物彈珠日：讓主帳、副帳運極）。四台一起、不用主手機的三台，或只用兩台小帳。

  python3 farm_coop.py --plan roa:10,maou:5 --host iphone7 --accounts "iphone8=<帳號>,iphone7=<帳號>" [--no-main]
  python3 farm_coop.py --plan roa:1 --host ipad --accounts ... --dry     演練：開房、全員進房就取消，不開打（順便錄畫面）
  --smalls-only：只用兩台小帳（每人 2 顆球）；加 --dry 就是只演練開房、進房、收房
  停止：touch event.stop（全部立刻停）。暫停：event.pause（這一場打完才停；要好好收工就先暫停、等停下來再按停止）

- 參加的裝置都要能用：iPad、主手機（--no-main 就不用）、iPhone 8、iPhone 7（各換進一個小帳，整輪不換，打完就存回＋同步，
  遊戲留著不關，下次同一個帳號直接沿用）。任何一台都可以當房主。
- 房主付體力：小帳的自然體力很多（A28 七千多），讓小帳當房主，主帳、副帳就不用吃體力罐。
- 關卡設定和單人周回同一份（stages/<代號>.json，event_screens.STAGES）。日誌、帳本、狀態檔也和 farm_event 共用。
- 每台只用遊戲裡「上次使用的隊伍」：四人連線每人只出第 1 隻；三人連線房主出 2 隻；兩人連線每人出 2 隻。腳本不換隊伍。
- 出擊道具（寶箱+2、HP−10%，關卡檔 items）只有房主調：主手機和單人周回同一套；iPhone 7／8 房主照 event.ITEM_LAYOUT（每道具每場最多點 1 次）；iPad 房主不調。
- 全自動 SS：關卡檔 ss 開著（沒寫＝開）、BOSS 戰、自己這一格的 OK 亮了才放（ms/battle/ss.py，和單人同一套）。
- 體力不夠只用體力罐（指揮艙的「體力罐」關掉就停）。打輸不接關。
- 房主要「其他台都回報人在房間裡」而且房裡人數剛好才開始；加入者只進房主名字＋關卡名都對的房間。
- 有一台出問題：不再開新的一場；已經在打的那一場，其他台會打完再停。
- 規則：AGENTS.md（不花寶珠、不點獎勵關卡、每次點擊寫日誌、認不出就停）。
"""
import json
import math
import os
import re
import shutil
import sys
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import account_runner as R  # noqa: E402
import battle_review  # noqa: E402
import battle_view as V  # noqa: E402
import bond_devices as D  # noqa: E402
import route_planner as RP  # noqa: E402
import bond_screens as S  # noqa: E402
import coop_screens as C  # noqa: E402
import event_screens as E  # noqa: E402
import farm_event as FE  # noqa: E402
from ms.battle import loop as F  # noqa: E402   共用戰鬥 helper（RoundFailed、deck_slot、AIM_FRESH_S、pull_deg；原本借 farm_training）
import shot_log  # noqa: E402
import tactics as TC  # noqa: E402
from ms.battle import smart as SM  # noqa: E402
from ms.battle import ss as SSM  # noqa: E402   全自動 Strike Shot（所有戰鬥腳本共用）
from ms.battle import tap_guard as TG  # noqa: E402
import battle_eyes as BE  # noqa: E402
from battle_eyes import battle_no  # noqa: E402
from account_runner import jload  # noqa: E402
from farm_bond import cfg as bond_cfg  # noqa: E402   （只讀設定：房主、主帳在遊戲裡的名字）

TASK = "活動連線"
FIXED = ("ipad", "main16pm")                    # 打目前登入的帳號
SMALLS = ("iphone8", "iphone7")                 # 換進指定的小帳
DEVS = FIXED + SMALLS                           # 每一台都可以當房主（房主付體力；小帳的自然體力很多，副帳、主帳不用吃體力罐）
CFG: Dict[str, str] = {"host": "ipad"}          # 這一次的房主
PARTY: List[str] = list(DEVS)                   # 這一次參加的裝置（--no-main：不用主手機，三台）
BATTLE_TIMEOUT_S = 900      # 從戰鬥開始算，一場最多 15 分鐘（過關後多給 3 分鐘收尾）
PRE_TIMEOUT_S = 900         # 進房開打前最多等 15 分鐘（暫停的時間不算）
HOST_LOBBY_S = 180          # 房主開好房間後最多等其他台 3 分鐘（實測小帳 10 秒內就進房；等太久只會讓手機發燙）
STRANGER_S = 45             # 房裡人數到了（或太多）、卻不是剛好我們這幾台，超過這麼久＝有別人進來
FRESH_S = 20                # 「我在房間裡」的回報多久內算數
ITEM_DEVICES = ("main16pm", "iphone8", "iphone7")   # 房主會調出擊道具的裝置。主手機＝單人同一套；iPhone 7／8 用 E.ITEM_LAYOUT（價格＋位置、每道具每場最多點 1 次）
                                                   # iPad 不調：道具列有兩個 4200、也沒有選上的真實畫面
HALT_GRACE_S = 25           # 別台出問題時，已經在房間或剛按開始的裝置再看這麼久：萬一開打了就打完
# 連點沒進展即停（AGENTS 紅線 5，ms/battle/tap_guard.TapGuard，和單人 loop 同一套）：每台每場一個。
# 加入者在募集名單「還沒有房間」時每 5 張按一次「重新搜尋」，screen 一直是 room_list、位置也一樣，是正常的等房間，
# 不交給 guard（不記入、也不打斷歷史）；它仍受原本的 same_tap 豁免與 PRE_TIMEOUT_S 等房間上限管。
GUARD_EXEMPT_WHY = ("募集名單：還沒有房間",)
NO_TURN_S = 90.0            # 開打後這麼久都沒輪到自己或找不到目標：留一張圖、寫日誌（不亂拉；多人房有倒數，別人會繼續打）
BURST_S = 5.0               # 兩人房：出手後連拍這麼久（只截圖找球號、不做文字辨識；只有截圖便宜的小帳手機）
DUO_RESHOOT_S = 18.0        # 兩人房：同一顆球隔這麼久才重拉（一顆球含友情技約 15 秒，8 秒時多半還在飛）
RESHOOT_S = 8.0             # 三、四人房：同一顆球隔這麼久才重拉（一個人一回合只有 30 秒，球在飛時拉了沒反應）
AWAY_S = 120.0              # 主手機、iPad：前景不是怪物彈珠（或讀不到）連續這麼久就停

BOARD: Dict[int, Tuple[float, float, float, str]] = {}   # 兩人房共用：第幾顆球 → (x, y, 開始截圖的時間, 哪一台)

HALT = threading.Event()    # 不再開新的一場（有一台出問題，或演練完成）
DRY_DONE = threading.Event()
_lock = threading.RLock()
IN_LOBBY: Dict[str, float] = {}                 # 加入者最後一次「看到自己在房主的房間裡」的時間
TEAM: Dict[str, Any] = {"names": {}, "excl": {}, "lobby_n": 0, "host_full": "", "bar": {}}   # 這一場：1P～4P 的名字（各台合併）
NAMES: Dict[str, str] = {}                      # 裝置 → 遊戲裡的名字
DONE: Dict[str, int] = {}                       # 裝置 → 打完幾場
CKPT: Dict[str, Any] = {}                       # 小帳 → 開著存回的函式（連打時每打完一場就存）
SEEN: Dict[str, Dict[str, Any]] = {}            # 裝置 → {"menu": 確定在選單上, "battle": 這一場開打了還沒打完}（能不能把遊戲留著）
ST: Dict[str, Any] = {}                         # 寫進 event_status.json 的內容

log = FE.log
stopped = FE.stopped


def set_status(dev: str = "", text: str = "", **kw: Any) -> None:
    with _lock:
        ST.update(kw)
        if dev:
            ST.setdefault("devs", {})[dev] = text
        FE.write_status(**ST)


def new_room() -> None:
    """房主又開了一間：清掉上一場的房間回報與名字。"""
    with _lock:
        IN_LOBBY.clear()
        BOARD.clear()
        TEAM.update(names={}, excl={}, lobby_n=0, bar={})


def all_in_lobby(host: str, now: float) -> bool:
    with _lock:
        return all(now - IN_LOBBY.get(d, 0.0) <= FRESH_S for d in PARTY if d != host)


KEEP_OK = ("home", "menu_other", "quest_grid", "event_list", "play_type", "helper", "room_list", "mp_filter", "room_closed")


def note_screen(name: str, screen: str) -> None:
    """記下小帳是不是確定在選單上（可以把遊戲留著）。載入中、空白、認不出、怪物箱或徽章滿了的畫面沿用前一張的結論；
    隊伍頁（可能已經按了出擊）、房間、戰鬥、結算等都不算。"""
    with _lock:
        st = SEEN.setdefault(name, {})
        if screen in KEEP_OK:
            st["menu"] = True
        elif screen not in ("loading", "blank", "unknown", "box_full", "badge_full"):     # 怪物箱、徽章滿了的對話框蓋在選單上：看前一張
            st["menu"] = False


def can_keep(name: str) -> bool:
    """小帳停下來時可不可以把遊戲留著（下次直接沿用）：要確定在選單上，而且沒有打到一半的一場。"""
    with _lock:
        st = SEEN.get(name) or {}
        return bool(st.get("menu")) and not st.get("battle")


def canonical(text: str) -> str:
    """畫面上讀到的名字是我們其中一台就換成標準寫法；分不出是哪一個就照原樣。"""
    hit = {n for n in NAMES.values() if C.is_host(text, n)}
    return hit.pop() if len(hit) == 1 else text


def merge_names(ln: Dict[int, str]) -> None:
    """房間畫面讀到的 1P～4P 名字（人會換位置：人數不比之前少的讀數直接覆蓋，少的只補空位；同刷羈絆）。
    認得的名字先換成標準寫法（iPad 把 A01 讀成「AO1」、K.L 讀成「OK.L」）；讀壞的不能蓋掉已經認得的。"""
    with _lock:
        ln = {k: canonical(v) for k, v in ln.items()}
        known = set(NAMES.values())
        ln = {k: v for k, v in ln.items()
              if v in known or TEAM["names"].get(k) not in known or TEAM["names"][k] in ln.values()}
        if len(ln) >= TEAM["lobby_n"]:
            TEAM["names"].update(ln)
            TEAM["lobby_n"] = len(ln)
        else:
            for k, v in ln.items():
                TEAM["names"].setdefault(k, v)


def duo_slots(dev_name: str, bar: Dict[str, Any]) -> List[int]:
    """兩人房：每人 2 顆。房間的 1P、2P 是人的編號，不是球的編號，所以只看戰鬥隊伍列的名字。
    自己的兩格都讀到，或對方的兩格都讀到（剩下的是自己的）才算；兩邊加起來對不上就不算。"""
    other = next(d for d in PARTY if d != dev_name)
    with _lock:
        for k, v in bar["names"].items():
            v = canonical(v)
            if v in (NAMES[dev_name], NAMES[other]):
                TEAM["bar"].setdefault(k, v)
        got = {d: sorted(k for k, v in TEAM["bar"].items() if v == NAMES[d]) for d in (dev_name, other)}
    mine, theirs = got[dev_name], got[other]
    if len(mine) > 2 or len(theirs) > 2:
        return []
    if len(mine) == 2:
        return mine
    return [k for k in range(1, 5) if k not in theirs] if len(theirs) == 2 else []


def board_balls(dev_name: str, seen: Dict[int, Tuple[float, float]], t_cap: float, since: float) -> Dict[int, Tuple[float, float, float, str]]:
    """現在看得到的球 {第幾顆: (球心 x, y, 截圖時間, 哪一台)}。seen＝這張畫面讀到的；t_cap＝這張開始截圖的時間。
    自己這張讀到的優先；兩人房裡讀不到的，用另一台 since 之後「開始截圖」的（OCR 完成的時間比較晚，不能用來判斷新舊）。
    球要標成 1st～4th 還是 1P～4P，是每個帳號自己的遊戲設定：2026-11-30 A01 整場都是 1P／2P、A28 是 1st～4th，
    只靠自己的畫面，A01 永遠不知道自己的球在哪。兩台小帳解析度相同、球停著時位置也相同，所以共用；其他裝置畫面比例不同，不共用。"""
    own = {n: (x, y, t_cap, dev_name) for n, (x, y) in seen.items()}
    if len(PARTY) != 2 or dev_name not in SMALLS:
        return own
    with _lock:
        for n, b in own.items():
            if n not in BOARD or BOARD[n][2] <= t_cap:
                BOARD[n] = b
        out = {n: b for n, b in BOARD.items() if b[2] >= since}
    return {**out, **own}


def my_turn(eyes: Any, slots: List[int], now: float, shot_slot: Optional[int], last_shot: float) -> bool:
    """現在可不可以拉：確定輪到自己（自己的卡連續兩張都浮著）才拉，兩人房到四人房都一樣（2026-12-01）。
    同一顆球剛拉過就先等（球可能還在飛，也免得紀錄分不清是哪一發）。
    認不出輪到誰、不知道自己是哪一顆就不拉：多人房有倒數，別人會繼續打。以前的保底拉弓和「畫面上沒有思考中就拉」都已移除。"""
    wait = DUO_RESHOOT_S if len(PARTY) == 2 else RESHOOT_S
    return bool(slots and eyes.slot in slots and eyes.n >= 2 and (eyes.slot != shot_slot or now - last_shot >= wait))


def drop_shared_labels(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """拿掉分不出是哪一顆的「1P～4P」：那是玩家編號，一個人有兩顆球時會出現兩個（2026-11-30 三人房真實畫面有兩個 1P）。
    四人房每人一顆，1P～4P 就是第 1～4 顆，照舊使用。"""
    shared = {2: (1, 2, 3, 4), 3: (1,)}.get(len(PARTY), ())
    return [i for i in items if S.ordinal_of(i["text"]) or S.player_label_of(i["text"]) not in shared]


def my_slots(dev_name: str, items: List[Dict[str, Any]]) -> List[int]:
    """這台是第幾顆球：房間畫面的名字為主，戰鬥隊伍列補空位，再用「看到別人思考中」排除。推不出來回空的。
    三人房的房主有 2 顆（其他人各 1 顆，規則同刷羈絆），沒有剛好湊齊就不算。兩人房見 duo_slots。"""
    bar = S.team_bar(items, D.TEAM_NAME_Y[dev_name])
    if len(PARTY) == 2:
        return duo_slots(dev_name, bar)
    role = lambda d: "host" if d == CFG["host"] else d           # deduce_slots 用 "host" 這個角色判斷誰有 2 格
    with _lock:
        if bar["thinking"]:
            TEAM["excl"].setdefault(dev_name, set()).add(bar["thinking"])
        for k, v in bar["names"].items():
            TEAM["names"].setdefault(k, canonical(v))
        got = S.deduce_slots(TEAM["names"], {role(d): NAMES[d] for d in PARTY if d in NAMES}, players=len(PARTY),
                             excl={role(d): v for d, v in TEAM["excl"].items()}).get(role(dev_name)) or []
    return got if len(got) == (2 if dev_name == CFG["host"] and len(PARTY) == 3 else 1) else []


def player_balls(items: List[Dict[str, Any]], seen: Dict[int, Any], h: int = V.REF_H) -> Dict[int, Tuple[float, float]]:
    """標成 1P～4P、而且分得出是第幾顆的球（items 已經用 drop_shared_labels 拿掉分不出的）：只補 seen 沒有的。
    h＝遊戲畫面縮成寬 750 的高（V.game_h(dev.aspect())），球心依裝置換算；沒給＝iPhone 7／8，結果不變。"""
    return {n: (it["x"], V.ball_y(it["y"], h)) for n, it in S.player_labels(items).items() if n not in seen}


def turn_balls(dev_name: str, eyes: Any, seen_now: Dict[int, Any], t_cap: float) -> Dict[int, Any]:
    """這一回合看得到的球 {第幾顆: (x, y, 截圖時間, 哪一台)}。自己 eyes 記的優先；
    但 ONNX消除法（BE.ELIM_SRC，推出來的、不是看到的）只補空位：兩人房另一台這一回合真的看到（球號／文字）的那顆不蓋掉。
    消除法的位置記在截圖時間 − 1 ms，不在 seen_now（== t_cap），所以也不會寫進共用的 BOARD。"""
    board = board_balls(dev_name, seen_now, t_cap, eyes.turn_t)
    own = {n: (b[0], b[1], b[2], dev_name) for n, b in eyes.balls().items()
           if not (n in board and len(b) > 3 and b[3] == BE.ELIM_SRC)}
    return {**board, **own}


def ball_srcs(dev_name: str, eyes: Any, balls: Dict[int, Any]) -> Dict[str, str]:
    """balls（turn_balls 合併後）每一顆的位置從哪來（shots.jsonl 的 src）：是自己 eyes 記的那一筆才用它的來源
    （球號／文字／ONNX消除法…）；兩人房另一台看到的寫「另一台（裝置）」，不會把被蓋掉的消除法寫成來源。"""
    out: Dict[str, str] = {}
    for n, b in balls.items():
        p = eyes.pos.get(n)
        if b[3] != dev_name:
            out[str(n)] = f"另一台（{b[3]}）"
        elif p and (p[2] == b[2] or p[3] != BE.ELIM_SRC):   # 消除法只有真的是這一筆才寫（防萬一被共用位置蓋掉時誤記）
            out[str(n)] = p[3]
    return out


def new_eyes(dev: Any) -> Any:
    """這一場的 Eyes：ONNX消除法的日誌（訊息自己帶 [裝置]）寫進 event.log（log 晚綁定：測試換掉 log 也收得到）。"""
    eyes = BE.Eyes(dev.name, dev.rect if hasattr(dev, "rect") else D.GAME_RECTS[dev.name])
    eyes.log = lambda m: log(m)
    return eyes


route_shot = TC.plan_route


def show_route(name: str, route: Optional[Dict[str, Any]]) -> None:
    """把這一發的路線寫進狀態檔，給指揮艙左邊畫面畫線；沒用自動選路線就清掉。出錯只寫日誌，不影響戰鬥。"""
    try:
        with _lock:
            routes = dict(ST.get("routes") or {})
            routes[name] = {k: route[k] for k in ("me", "deg", "path", "targets", "kind", "hits", "boss", "allies")} if route else None
            json.dumps(routes, allow_nan=False)
            set_status(routes=routes)
    except Exception as e:
        log(f"[{name}] 路線畫面寫不進狀態檔（不影響戰鬥）：{e}")


def burst(dev: Any, useful: bool) -> None:
    """出手後連拍，記下球飛過的位置（驗證反射路線用）。只有兩人房、截圖便宜、看得到 1st～4th 的小帳手機才拍。
    這段時間球還在飛，本來就不用點任何東西；出錯就不拍了，不影響戰鬥。"""
    if len(PARTY) != 2 or not dev.cheap_look or not useful:
        return
    end = time.time() + BURST_S
    try:
        while time.time() < end and not stopped():
            t = time.time()
            png = dev.glance()
            t_done = time.time()
            shot_log.sight(dev.name, {n: (V.ball_x(n, v[0]), *v[1:]) for n, v in V.find_labels(V.load(png, D.GAME_RECTS[dev.name])).items()}, t, t_done)
    except Exception as e:
        log(f"[{dev.name}] 出手後連拍失敗（不影響戰鬥）：{e}")


def save_board(dev: Any) -> None:
    if dev.last_png and os.path.exists(dev.last_png):
        os.makedirs(FE.BOARD_DIR, exist_ok=True)
        board = os.path.join(FE.BOARD_DIR, f"{dev.name}_board.png")
        shutil.copy(dev.last_png, board + ".tmp")
        os.replace(board + ".tmp", board)


def play_round(dev: Any, acc: Dict[str, Any], key: str) -> str:
    """一台裝置從選單打一場到回選單。回 done／dry（演練完成）；出錯丟 F.RoundFailed。"""
    tgt, host = acc["target"], acc["role"] == "host"
    mem: Dict[str, Any] = {"acc": acc, "resume_risk": acc.get("resume_risk", False), "seen_home": acc.get("seen_home", False)}
    rec = shot_log.Recorder(dev, tgt.get("id", "?"), len(PARTY), log, meta={"mode": "coop"})
    try:
        return _play_round(dev, acc, key, mem, rec)
    finally:
        rec.close("過關" if mem.get("cleared") else "沒有打完")


def _play_round(dev: Any, acc: Dict[str, Any], key: str, mem: Dict[str, Any], rec: Any) -> str:
    tgt, host = acc["target"], acc["role"] == "host"
    t_pre = time.time()
    t_battle = halt_t = lobby_t = odd_t = away_t = 0.0
    last_key, same, unknown = None, 0, 0
    last_tap, same_tap, last_tap_t, looks = None, 0, 0.0, 0
    last_shot = 0.0
    shot_slot: Optional[int] = None       # 上一發是哪一顆；確定輪到別顆就清掉
    ss_slot: Optional[int] = None         # 這一回合已點過 SS 的那顆（同一回合重拉不再點；不是重拉就清掉，見 ss.repeat）
    eyes = new_eyes(dev)
    guard = TG.TapGuard()                 # 同一點第 5 次、兩點交替第 5 輪（screen 沒換）就停，那一下不送出
    kept: set = set()
    prev = time.time()
    seen = SEEN.setdefault(dev.name, {})
    seen["battle"] = False
    while not stopped():
        now = time.time()
        if FE.paused() and not t_battle:     # 暫停的時間不算：有的裝置已經在等下一場，別台還停在兩場之間
            t_pre += now - prev
            lobby_t = lobby_t and lobby_t + (now - prev)
        prev = now
        if t_battle and now - t_battle > BATTLE_TIMEOUT_S + (180 if mem.get("cleared") else 0):
            dev.keep("coop_timeout")
            raise F.RoundFailed(f"開打後超過 {BATTLE_TIMEOUT_S // 60} 分鐘還沒打完")
        if not t_battle and now - t_pre > PRE_TIMEOUT_S:
            dev.keep("coop_timeout")
            raise F.RoundFailed(f"等了 {PRE_TIMEOUT_S // 60} 分鐘還沒開打")
        t_cap = time.time()
        # 截圖前後都要在遊戲裡才看這張畫面：別的 App 不截圖，也不會改到任何狀態（2026-11-30 審查：別的 App 上的「OK」「BATTLE」會被點、被拉）
        items = dev.look() if not dev.guard_app or dev.in_game() else None
        if items is None or (dev.guard_app and not dev.in_game()):
            if not host:
                with _lock:                  # 每次都清：不然房主 20 秒內還會當成到齊、按下開始
                    IN_LOBBY.pop(dev.name, None)
            if items is not None and dev.last_png:       # 截圖當下切走：可能拍到別的 App，馬上刪掉（指揮艙、keep 都不能用）
                if os.path.exists(dev.last_png):
                    os.remove(dev.last_png)
                dev.last_png = ""
            if not away_t:
                away_t = now
                eyes.interrupt()         # 離開的時候球可能動過：回來全部重新看
                log(f"[{dev.name}] 前景不是{D.GAME_APP}（或讀不到）：不截圖、不點，等它回來")
                set_status(dev.name, f"前景不是{D.GAME_APP}，等它回來")
            if now - away_t > AWAY_S:
                raise F.RoundFailed(f"前景超過 {round(AWAY_S)} 秒都不是{D.GAME_APP}")
            if HALT.is_set() and not t_battle and now - away_t > HALT_GRACE_S:
                raise F.RoundFailed("已停止")
            last_key, same = None, 0
            time.sleep(2)
            continue
        if away_t:
            log(f"[{dev.name}] 回到{D.GAME_APP}了（離開約 {round(now - away_t)} 秒），繼續")
            away_t = 0.0
        looks += 1
        now = time.time()
        screen = C.classify(items)
        guard.observe(screen)                # screen 名稱換了＝有進展（含等待畫面）：連點歷史清空
        note_screen(dev.name, screen)
        if screen in ("room_list", "team", "lobby", "recruit_method", "battle", "clear", "result", "room_closed", "info_popup", "badge_full") and screen not in kept:
            kept.add(screen)
            dev.keep(f"coop_{screen}")          # 活動連線的真實畫面還很少：每場每種存一張，之後補測試
        if screen == "result" and "items" not in kept and S.has(items, "破關情報", exact=False):
            kept.add("items")
            dev.keep("coop_items")              # 結算最後一頁（怪物掉落、自動合成結果＝目前運氣）
        if acc.get("my_name") and screen in ("home", "room_list"):
            shown = S.header_name(items)
            if shown and S.name_matches(shown, acc["my_name"]):
                acc["name_ok"] = True
            elif shown and not acc.get("name_ok"):
                acc["name_bad"] = acc.get("name_bad", 0) + 1
                if acc["name_bad"] >= 4:
                    dev.keep("wrong_account")
                    raise F.RoundFailed(f"登入的帳號不是 {acc['my_name']}（畫面是 {shown}）")
        if screen == "room_list" and dev.can_switch:     # 暗語鎖的顏色只在小帳機量過（同刷羈絆）
            pw = S.pw_box(items)
            rgb = dev.mean_rgb(pw["x"] + S.PW_LOCK_DX, pw["y"]) if pw else None
            mem["pw_lock_on"] = None if rgb is None else S.lock_is_on(rgb)
        if screen == "lobby":
            names = S.lobby_names(items)
            if host and C.is_host(names.get(1) or "", acc["host_name"]):
                with _lock:
                    TEAM["host_full"] = max(TEAM["host_full"], names[1], key=len)   # 房主自己看到的完整名字，給加入者認房間
            merge_names(names)
            lobby_t = lobby_t or now
        else:
            lobby_t = 0.0
        if screen == "battle" and not t_battle:
            t_battle = now
            seen["battle"] = True
            FE.mark_status(key, "failed", "連線戰鬥還沒打完")   # 中途停掉的話，下次開始遇到「要重開中斷的冒險嗎」就停，不點
        if screen == "battle":
            items = drop_shared_labels(items)
            strip = None
            try:
                strip = F.deck_slot(dev.last_png, dev.name) if dev.last_png else None
            except Exception as e:
                if not mem.get("strip_err"):
                    mem["strip_err"] = True
                    log(f"[{dev.name}] 橘色條讀不到：{e}")
            turn = eyes.see(dev.last_png, items, t_cap, strip)
            if eyes.err and not mem.get("eyes_logged"):
                mem["eyes_logged"] = True
                log(f"[{dev.name}] 看盤失敗，這張不知道輪到誰：{eyes.err}")
            for n, (x, y) in player_balls(items, {n: 1 for n, b in eyes.pos.items() if b[2] == t_cap}, V.game_h(dev.aspect())).items():
                eyes.add(n, x, y, t_cap, "玩家編號")
            seen_now = {n: (b[0], b[1]) for n, b in eyes.pos.items() if b[2] == t_cap}
            shot_log.sight(dev.name, seen_now, t_cap, now)
            # 這一回合看到的球：自己這台看到的＋兩人房另一台看到的。更早的位置可能已經動過，不用
            mem["balls_now"] = turn_balls(dev.name, eyes, seen_now, t_cap)
            th = S.team_bar(items, D.TEAM_NAME_Y[dev.name])["thinking"]
            mem["last_thinking"] = th or mem.get("last_thinking")       # 三人房的房主有 2 顆：用「上一個是誰」推輪到哪一顆
            # 停球位置只在確定輪到別人時記：讀到別人的「思考中」，或自己有兩顆時，同一張別人的卡連兩張都浮著
            mine = mem.get("slots") or []
            other = th if th and th not in mine else turn if turn and len(mine) == 2 and turn not in mine and eyes.n >= 2 else None
            mem["other_t"] = (mem.get("other_t") or t_cap) if other else 0.0       # 從哪張截圖起確定輪到別人
            rec.observe(board_balls(dev.name, seen_now, t_cap, mem["other_t"]) if other else {}, other, battle_no(items))
        else:
            eyes.away()                     # 離開戰鬥畫面（載入、過場也算）：輪次和位置重新看
            mem["balls_now"] = {}
        if host:
            acc["ready"] = all_in_lobby(dev.name, now)
        else:
            acc["host_full"] = TEAM["host_full"]
        band = C.zoom_band(screen, items, mem)
        if band and now - mem.get("zoom_band_t", 0.0) > (5 if screen == "room_list" else 0):
            # 該認得卻認不出（房主名字、關卡名、難度）：那一段放大 2 倍再讀一次（同一張截圖，不多拍）。讀對了才採用
            mem["zoom_band_t"] = now
            try:
                z = [i for i in items if not band[0] <= i["y"] <= band[1]] + D.zoom_items(dev.last_png, dev.rect, *band)
                if C.zoom_ok(screen, items, z, mem):
                    log(f"[{dev.name}] {screen}：原圖認不出，放大後讀到了")
                    items = z
            except Exception as e:
                log(f"[{dev.name}] 放大辨識失敗：{e}")
        act = C.step(screen, items, mem)
        if not host:
            with _lock:      # 只有確定是房主的房間才回報；離開房間就取消回報
                if screen == "lobby" and not mem.get("bad_host") and mem.get("room_tapped"):
                    IN_LOBBY[dev.name] = now
                elif screen not in ("lobby", "loading", "blank"):
                    IN_LOBBY.pop(dev.name, None)
        if mem.get("early_result_t") and not mem.get("reminder_logged"):
            mem["reminder_logged"] = True
            dev.keep("coop_reminder")
            log(f"[{dev.name}] {act['why']}（最多等 {E.REMINDER_WAIT_S} 秒）")
        acc["seen_home"] = acc.get("seen_home") or mem.get("seen_home", False)
        set_status(dev.name, act.get("why") or screen)

        # 別台出問題：還沒開打的就停；已經在房間或剛按開始的多看一下，開打了就打完
        if HALT.is_set() and not t_battle and not mem.get("cleared"):
            halt_t = halt_t or now
            started = mem.get("started") or mem.get("joined_room")
            if host and screen == "lobby" and not mem.get("started"):
                raise F.RoundFailed("已停止")        # host_worker 會把房間收掉
            if not started or now - halt_t > HALT_GRACE_S:
                raise F.RoundFailed("已停止")
        # 房主：等不到人，或有不認識的人進來
        if host and screen == "lobby" and not mem.get("started") and act["kind"] != "dry_done":
            odd_t = (odd_t or now) if (mem.get("joined", 0) > acc["joiners"] or
                                       mem.get("joined", 0) == acc["joiners"] and not acc["ready"]) else 0.0
            if odd_t and now - odd_t > STRANGER_S:
                dev.keep("coop_stranger")
                raise F.RoundFailed("房間的人數到了，但不是我們這幾台（可能有別人進來），取消房間")
            if now - lobby_t > HOST_LOBBY_S:
                dev.keep("coop_lobby_timeout")
                miss = [d for d in PARTY if d != dev.name and now - IN_LOBBY.get(d, 0.0) > FRESH_S]
                raise F.RoundFailed(f"房間開了 {HOST_LOBBY_S // 60} 分鐘還沒到齊（缺 {'、'.join(miss) or '？'}）")

        sig = (screen, "".join(sorted(S.norm(i["text"]) for i in items if i["y"] > 0.15))[:200])
        same = same + 1 if sig == last_key else 0
        last_key = sig
        unknown = unknown + 1 if screen == "unknown" else 0
        if screen in ("unknown", "menu_other", "retry_offer") and same == 0:
            dev.keep(f"coop_{screen}")
        if unknown >= 20:
            dev.keep("coop_unknown")
            raise F.RoundFailed("連續 20 次認不出畫面")
        if same >= 40 and screen not in ("battle", "loading", "lobby", "room_list", "ios_home") and not acc.get("hold") and not mem.get("early_result_t"):
            dev.keep("coop_stuck")
            raise F.RoundFailed(f"畫面卡住（{screen}）")
        if screen == "ios_home" and not dev.can_switch and same >= 8:
            raise F.RoundFailed("停在 iOS 主畫面：遊戲沒開（這台腳本不會自己開遊戲）")

        kind = act["kind"]
        if kind in ("stop", "lost"):
            dev.keep(f"coop_{kind}")
            if act.get("fatal"):
                FE.STOP.set()
            err = F.RoundFailed(act["why"], kind="lost" if kind == "lost" else ("fatal" if act.get("fatal") else "failed"))
            err.at_menu = screen == "box_full"      # 小帳：先存回，遊戲留著給使用者整理（account_runner）
            raise err
        if kind == "dry_done":
            log(f"[{dev.name}] {act['why']}")
            DRY_DONE.set()
            return "dry"
        if act.get("keep"):
            dev.keep(f"coop_{act['keep']}")
        if kind == "done":
            seen["battle"] = False
            FE.mark_status(key, "ok")
            log(f"[{dev.name}] {act['why']}（{mem.get('shots', 0)} 發，{round(time.time() - t_battle) if t_battle else '?'} 秒"
                + (f"，{shot_log.summary_text(rec.counts)}" if rec.counts else "") + "）")
            return "done"
        if DRY_DONE.is_set() and not host:
            # 演練完成：房主已取消房間。有彈窗就照規則按掉，回到清單或選單就結束，不再加入
            acc["hold"] = True
            if screen in C.MENU_SCREENS or now - acc.setdefault("dry_t", now) > 30:
                return "dry"
        if kind == "tap":
            tk = (screen, round(act["x"], 2), round(act["y"], 2), act["why"])
            if tk == last_tap and time.time() - last_tap_t < 2.5 and looks < 3:
                time.sleep(0.3)
                continue
            same_tap = same_tap + 1 if (tk == last_tap and same > 0) else 0
            last_tap = tk
            if same_tap >= 5 and not act["why"].startswith(("開場動畫", "結算", "募集名單：還沒有房間")):
                dev.keep("coop_same_tap")
                raise F.RoundFailed(f"同一個位置點了 5 次畫面都沒變（{act['why']}）")
            if not act["why"].startswith(GUARD_EXEMPT_WHY):
                # 放在 new_room()、started 之前：guard 停下時那一下沒送出，也不留下「開過房／按過開始」的狀態
                loop_why = guard.check(screen, act["x"], act["y"], act["why"])
                if loop_why:
                    dev.keep("tap_loop")
                    raise F.RoundFailed(loop_why)
            if host and "出擊開房" in act["why"]:
                new_room()                       # 先清再點：加入者可能馬上就進房
            if host and act["why"] in (C.START_WHY, "最終確認：是"):
                if not mem.get("started") and (stopped() or HALT.is_set()):
                    continue                     # 看完畫面後才收到停止：不開始（回到迴圈開頭處理）；已經點過開始的照樣按「是」，不然加入的會卡在房間
                mem["started"] = True            # 有時沒有「最終確認」、點開始就直接進戰鬥（2026-11-30 刷羈絆日誌）
            dev.tap(act["x"], act["y"], act["why"])
            last_tap_t, looks = time.time(), 0
            time.sleep(dev.settle)
        elif kind in ("swipe", "drag"):
            a, b = (act["from"], act["to"]) if kind == "swipe" else ((act["x"], act["y"]), (act["x2"], act["y2"]))
            dev.drag(a, b, act.get("ms", 500), act["why"])
            last_tap = None
            time.sleep(dev.settle + 0.8)
        elif kind == "shoot":
            slots = mem["slots"] = my_slots(dev.name, items)
            turn = eyes.slot
            if turn and eyes.n >= 2 and turn != shot_slot:
                shot_slot = None                 # 確定輪到別顆：之後再輪到同一顆就是新的回合
            if slots != mem.get("slot_logged", "?"):
                mem["slot_logged"] = slots
                log(f"[{dev.name}] 隊伍 {dict(sorted(TEAM['names'].items()))}；我是 {'、'.join(map(str, slots)) or '？'}P")
            # 越獄機截圖走 USB，可以密一點；主手機、iPad 拉開間隔（截圖太密會發燙）
            gap = 1.2 if dev.cheap_look else 2.0
            if not my_turn(eyes, slots, now, shot_slot, last_shot):
                if now - max(last_shot, t_battle) >= NO_TURN_S and not mem.get("idle_logged"):
                    mem["idle_logged"] = True
                    dev.keep("coop_idle")
                    log(f"[{dev.name}] {NO_TURN_S:.0f} 秒沒有出手：認到第 {turn or '？'} 顆，我是 {slots or '？'}（不亂拉，繼續看）")
                if not dev.cheap_look:
                    time.sleep(0.4)
                continue
            # 再拉同一顆：只用自己這台在上一發之後、最後兩張都看到而且沒動的球（球停了，也不是出手前的位置）
            again = turn == shot_slot
            own = lambda: {n: (b[0], b[1], b[2], dev.name) for n, b in eyes.ready(last_shot, F.AIM_FRESH_S, again).items()}
            balls = own() if again else turn_balls(dev.name, eyes, seen_now, t_cap)
            if again and turn not in balls:
                if not dev.cheap_look:
                    time.sleep(0.4)              # 等球停的時候也要留間隔：主手機、iPad 截圖太密會發燙
                continue
            if (turn not in balls or ball_srcs(dev.name, eyes, balls).get(str(turn)) == BE.ELIM_SRC) and now - mem.get("zoom_t", 0.0) > 2.5:
                # 自己的球標籤被特效蓋住：戰場放大 2 倍再辨識一次（同刷羈絆；同一張截圖，不多拍）。
                # 位置是 ONNX消除法 推的也再放大一次：讀到 1st～4th／1P～4P 就蓋過它（消除法記在這張 − 1 ms）
                mem["zoom_t"] = now
                try:
                    z = drop_shared_labels(D.zoom_items(dev.last_png, dev.rect))
                    eyes.add_text(z, t_cap)
                    for n, (x, y) in player_balls(z, {n: 1 for n, b in eyes.pos.items() if b[2] == t_cap}, V.game_h(dev.aspect())).items():
                        eyes.add(n, x, y, t_cap, "玩家編號")
                    balls = turn_balls(dev.name, eyes, seen_now, t_cap)
                except Exception as e:
                    log(f"[{dev.name}] 放大辨識失敗：{e}")
            if tgt["aim"] == "smart" and now - last_shot < gap:
                # 智慧戰術每次決策要跑 ONNX＋規劃：還沒到出手間隔就先不算（不然每圈空轉重算）；其他 aim 照舊每圈都選
                if not dev.cheap_look:
                    time.sleep(0.4)
                continue
            pick, why = TC.choose(turn, balls, tgt["aim"], dev.aspect(), lambda: V.targets(dev.last_png, dev.rect, tgt.get("id", "")),
                                  int(tgt.get("aim_slot") or 3), tgt.get("lucifer_slots") or (), lambda: route_shot(dev, tgt, turn, balls),
                                  # 智慧戰術：account 傳空字串。ball_types 是「帳號單人隊伍第幾格」的球型，連線的 turn 是房間第幾顆，
                                  # 兩者對不上；空字串時 ball_kind 退回關卡 route.kinds[turn-1]，和連線 route 模式一樣。連線沒有幫手
                                  smart=lambda: SM.plan_smart(dev, tgt, turn, balls, "", ""))
            if not pick:
                if why != mem.get("no_basis_why"):
                    mem["no_basis_why"] = why
                    log(f"[{dev.name}] 輪到第 {turn} 顆，先不射：{why}")
                    dev.keep("coop_no_target")
            elif now - last_shot >= gap:
                mem.pop("no_basis_why", None)
                # 全自動 SS（和單人同一套 ms/battle/ss.py）：關卡開了 ss、BOSS 戰、這一格（turn＝戰鬥隊伍列第幾張卡）的 OK 亮了才點，再拉弓
                if SSM.repeat(again, ss_slot, turn):
                    ss_done = False              # 同一回合重拉、這顆剛才已點過 SS：不再點
                    log(f"[{dev.name}] SS：第 {turn} 顆這一回合已經點過，重拉不再點")
                else:
                    ss_done = SSM.auto(dev, items, pick, turn, tgt.get("ss"), log)
                if ss_done:
                    ss_slot = turn
                elif not again:
                    ss_slot = None
                route = pick["route"]
                p_, q_ = F.pull_deg(pick["deg"], dev.aspect())
                text = pick["why"] + (f" {RP.describe(route)}" if route and pick["kind"] != "smart" else "") + (f"（{pick['fallback']}）" if pick["fallback"] else "")   # smart 的 why 已含說明，它的 route 格式 describe 讀不了
                srcs = ball_srcs(dev.name, eyes, balls)
                if F.elim_used(srcs.get(str(turn))):
                    text += F.ELIM_NOTE          # 這一發的球位置是 ONNX消除法 推的：why、src 都查得到
                # seen 只放真的看到的球（消除法推的拿掉；出手用的位置照樣在 balls，來源在 src）
                rec.fire(turn, p_, q_, int(tgt["shot_ms"]), text, balls, turn, F.real_seen(balls, srcs), True,
                         {"battle": battle_no(items), "aim": tgt["aim"], "kind": pick["kind"], "target": pick["target"],
                          "fallback": pick["fallback"], "route": route, "turn_how": eyes.how,
                          "src": srcs, "ss": ss_done})
                dev.drag(p_, q_, int(tgt["shot_ms"]), f"發射：{text}")
                last_shot, shot_slot = time.time(), turn
                eyes.fired(turn, balls.get(turn))
                rec.fired()
                show_route(dev.name, route)
                burst(dev, bool(seen_now))
                mem["shots"] = mem.get("shots", 0) + 1
                save_board(dev)
            elif not dev.cheap_look:
                time.sleep(0.4)
        else:
            time.sleep(0.3 if dev.cheap_look else 1.0)
    raise F.RoundFailed("已停止")


def play_all(dev: Any, role: str, schedule: List[str], key: str, my_name: str, opts: Dict[str, Any],
             resumed: bool = False) -> int:
    """照順序打完整份場次。每一場開始前重讀關卡檔；暫停在兩場之間生效。"""
    if hasattr(dev, "drag_hold_ms"):
        dev.drag_hold_ms = 30          # 聚能：按住 30ms＋拉 shot_ms（和 farm_event 相同；只改這個物件，不影響刷羈絆）
    dev.guard_app = not dev.can_switch     # 主手機、iPad 是日常用機：前景不是怪物彈珠就不截圖、不點、不拉
    acc: Dict[str, Any] = {"role": role, "host_name": NAMES[opts["host"]], "my_name": my_name, "dry": opts["dry"],
                           "joiners": len(PARTY) - 1, "no_open_tap": not dev.can_switch, "resume_risk": FE.last_risky(key),
                           "seen_home": resumed}       # 沿用的遊戲早就過了開場：認不出的畫面不能當開場動畫點中央
    if role == "host" and dev.name in ITEM_DEVICES and getattr(dev, "pixel", None):
        acc["pixel"] = dev.pixel           # 出擊道具看橘框；沒有 pixel，coop_screens 就不動道具
        if dev.name in E.ITEM_LAYOUT:
            acc["item_layout"] = E.ITEM_LAYOUT[dev.name]     # 小帳：價格 3000／6000，用位置分愛心和 HP−10%，每道具每場最多點 1 次
    for n, sid in enumerate(schedule, 1):
        while FE.paused() and not stopped() and not HALT.is_set():
            set_status(dev.name, "暫停中")
            time.sleep(1)
        if stopped() or HALT.is_set():
            raise F.RoundFailed("已停止")
        acc["target"] = E.load_stage(sid) or E.STAGES[sid]
        if role == "host":
            set_status(stage=sid, name=acc["target"]["name"], run=n, state="RUN", routes={})
            log(f"[{dev.name}] ---- {acc['target']['name']}（{len(PARTY)} 台連線）第 {n}/{len(schedule)} 場 ----")
        r = play_round(dev, acc, key)
        if r == "dry":
            return 0
        acc["resume_risk"] = False
        with _lock:
            DONE[dev.name] = n
        if role == "host":
            log(f"[{dev.name}] 過關：{acc['target']['name']}（第 {n}/{len(schedule)} 場）")   # 指揮艙數這行；幾台一起也只算一場
            prev = jload(FE.LEDGER, {}).get(key, {}).get(sid, {})
            FE.mark(key, sid, clears=prev.get("clears", 0) + 1, last="cleared")
        save = CKPT.get(dev.name)
        if save and n < len(schedule):           # 最後一場由 account_runner 收尾時存
            if can_keep(dev.name):
                save()
            else:
                log(f"[{dev.name}] 第 {n} 場打完不確定在選單上，先不存回（下一場再存）")
    return len(schedule)


def close_room(dev: Any) -> None:
    """房主停下來時還開著房間：按「取消」收掉（刷羈絆同樣做法）。"""
    try:
        if dev.guard_app and not dev.in_game():
            log(f"[{dev.name}] 前景不是{D.GAME_APP}（或讀不到），不收房間")
            return
        items = dev.look()
        if C.classify(items) == "lobby" and not S.has(items, "確定要開始冒險", exact=False):
            b = S.find(items, "取消")
            if b:
                dev.tap(b["x"], b["y"], "收工：取消房主開著的房間")
                if dev.can_switch:               # 小帳當房主：確定房間真的關了、回到選單，才可以把遊戲留著
                    time.sleep(2.5)
                    scr = C.classify(dev.look())
                    with _lock:
                        SEEN.setdefault(dev.name, {})["menu"] = scr in C.MENU_SCREENS
    except Exception as e:
        log(f"[{dev.name}] 收掉房間失敗：{e}")


def fixed_worker(dev: Any, role: str, schedule: List[str], opts: Dict[str, Any]) -> None:
    """主手機、iPad：打目前登入的帳號。"""
    key = f"device:{dev.name}"
    try:
        n = play_all(dev, role, schedule, key, "", opts)
        if n:
            log(f"[{dev.name}] 完成：打了 {n}/{len(schedule)} 場")
    except F.RoundFailed as e:
        if str(e) == "已停止":
            log(f"[{dev.name}] 停止（打完 {DONE.get(dev.name, 0)} 場）")
        else:
            FE.mark_status(key, e.kind, str(e))
            log(f"[{dev.name}] {'打輸了' if e.kind == 'lost' else '失敗'}：{e}")
    finally:
        if role == "host":
            close_room(dev)


def small_worker(dev: Any, account: str, role: str, schedule: List[str], opts: Dict[str, Any]) -> None:
    """越獄小帳：換進指定帳號（遊戲還開著、就是這個帳號就直接沿用）。每打完一場就開著存回，整輪打完再同步，遊戲留著不關；
    在選單上被停止或怪物箱滿，也是先存回＋同步再留著。停在房間、戰鬥、結算或這台自己出錯，才關遊戲、不存回
    （2026-11-30 使用者：不要一直關遊戲重開）。"""
    state = {"given": False, "begun": False}
    SEEN[dev.name] = {}

    def claim() -> Optional[Dict[str, Any]]:
        if state["given"]:
            return None
        state["given"] = True
        return {"path": account, "name": NAMES[dev.name]}

    def release(rec: Dict[str, Any], ok: bool) -> None:
        if not state["begun"]:
            state["given"] = False           # 帳號被別的腳本鎖著：還回去，等一下再拿

    def play(d: Any, rec: Dict[str, Any]) -> int:
        state["begun"] = True
        if rec.get("resumed"):
            SEEN[dev.name]["menu"] = True        # 上次就是確定在選單上才留著的
        CKPT[dev.name] = rec.get("checkpoint")
        try:
            n = play_all(d, role, schedule, rec["path"], rec["name"], opts, bool(rec.get("resumed")))
        finally:
            CKPT.pop(dev.name, None)
            if role == "host":
                close_room(d)
        if not n:
            raise R.Stopped()                # 演練：不記失敗（遊戲留著；選單上會順便存回）
        return n

    def on_ok(rec: Dict[str, Any], n: int) -> None:
        log(f"[{dev.name}] 帳號 {rec['path']} 完成：打了 {n}/{len(schedule)} 場")

    def on_fail(rec: Dict[str, Any], e: Exception) -> str:
        kind = getattr(e, "kind", "failed")
        FE.mark_status(rec["path"], kind, str(e))
        log(f"[{dev.name}] {'打輸了' if kind == 'lost' else '失敗'}：{e}（{'已存回' if getattr(e, 'saved', False) else '沒有存回'}）")
        return "fatal"

    R.run_small_accounts(dev, claim=claim, release=release, play=play, on_ok=on_ok, on_fail=on_fail, log=log,
                         stopped=lambda: stopped() or (HALT.is_set() and not state["begun"]), stop_all=HALT.set,
                         once=True, limit=1, expected=(F.RoundFailed,), keep=lambda: can_keep(dev.name))


def run_worker(dev: Any, fn: Any, total: int, *a: Any) -> None:
    """不管怎麼結束，只要沒打完就通知大家不要再開新的一場。"""
    try:
        R.guarded(fn, log)(dev, *a)
    finally:
        if DONE.get(dev.name, 0) < total and not DRY_DONE.is_set() and not HALT.is_set():
            log(f"[{dev.name}] 沒有打完全部場次就停了：其他台打完手上這一場就停")
            HALT.set()


def parse_accounts(s: str) -> Dict[str, str]:
    """"iphone8=<帳號>,iphone7=<帳號>" → 檢查兩台都有、帳號存在、不是同一個。"""
    out = {k.strip(): v.strip() for k, _, v in (p.partition("=") for p in s.split(",") if p.strip())}
    known = jload(FE.ACCOUNTS_JSON, {})
    for d in SMALLS:
        if not out.get(d):
            raise SystemExit(f"--accounts 少了 {d} 的帳號")
        if out[d] not in known:
            raise SystemExit(f"accounts.json 沒有這個帳號：{out[d]}")
        if not (known[out[d]].get("name") or ""):
            raise SystemExit(f"{out[d]} 沒有暱稱紀錄，無法核對登入的帳號")
    if out[SMALLS[0]] == out[SMALLS[1]]:
        raise SystemExit("兩台小帳不能用同一個帳號")
    return {d: out[d] for d in SMALLS}


FLAGS, OPTS = ["--no-main", "--dry", "--smalls-only"], ["--plan", "--host", "--accounts", "--stage", "--count"]


def main() -> None:
    args = sys.argv[1:]
    bad = [a for i, a in enumerate(args) if a not in FLAGS + OPTS and not (i and args[i - 1] in OPTS)]
    if bad:     # 「--no-main」打錯不能當成沒寫：會變成四台、連上主手機
        raise SystemExit(f"不認得的參數：{' '.join(bad)}")
    plan = FE.parse_plan(args)
    host = args[args.index("--host") + 1] if "--host" in args else "ipad"
    PARTY[:] = list(SMALLS) if "--smalls-only" in args else [d for d in DEVS if not (d == "main16pm" and "--no-main" in args)]
    if host not in PARTY:
        raise SystemExit(f"房主只能是 {'、'.join(PARTY)}")
    CFG["host"] = host
    for sid, _ in plan:
        if E.STAGES[sid]["source"] != "event":
            raise SystemExit(f"{E.STAGES[sid]['name']} 不是活動冒險，不能多台連線")
    accounts = parse_accounts(args[args.index("--accounts") + 1] if "--accounts" in args else "")
    opts = {"host": host, "dry": "--dry" in args}
    if opts["dry"]:
        plan = [(plan[0][0], 1)]
    schedule = [sid for sid, n in plan for _ in range(n)]
    known = jload(FE.ACCOUNTS_JSON, {})
    NAMES.update({d: bond_cfg()["names"][d] for d in FIXED if d in PARTY})
    NAMES.update({d: known[p]["name"] for d, p in accounts.items()})
    for f in (FE.STOPFILE, FE.PAUSEFILE):
        if os.path.exists(f):
            os.remove(f)
    desc = "、".join(f"{E.STAGES[s]['name']} ×{n}" for s, n in plan)
    began = time.time()
    log(f"===== 活動冒險開始（{len(PARTY)} 台連線{'・演練不開打' if opts['dry'] else ''}）：房主 {host}，{desc}；"
        f"iphone8 {accounts['iphone8']}、iphone7 {accounts['iphone7']} =====")
    # 連線要約 10 秒：先寫狀態，指揮艙才看得到「連接中」（2026-11-30 剛按開始沒反應，又被按了停止）
    set_status(coop=True, device=host, state="NAV", run=0, total=len(schedule), stage=plan[0][0],
               name=E.STAGES[plan[0][0]]["name"], devs={d: "連接中" for d in PARTY})
    devs = R.open_devices(list(PARTY), log, TASK)
    try:
        if len(devs) < len(PARTY):
            miss = [n for n in PARTY if n not in [d.name for d in devs]]
            log(f"{len(PARTY)} 台要都能用才開始，缺 {'、'.join(miss)}")
            return
        set_status(coop=True, device=host, state="NAV", run=0, total=len(schedule), stage=plan[0][0],
                   name=E.STAGES[plan[0][0]]["name"], devs={d: "準備中" for d in PARTY})
        import msctl
        if msctl.sync_pending(log_fn=log):
            log("已補上之前沒同步的小帳存檔")
        threads = []
        for d in devs:
            role = "host" if d.name == host else "join"
            if d.name in SMALLS:
                a: Tuple[Any, ...] = (small_worker, len(schedule), accounts[d.name], role, schedule, opts)
            else:
                a = (fixed_worker, len(schedule), role, schedule, opts)
            threads.append(threading.Thread(target=run_worker, args=(d, *a), name=d.name, daemon=True))
        for t in threads:
            t.start()
        try:
            while any(t.is_alive() for t in threads):
                if os.path.exists(FE.STOPFILE) and not FE.STOP.is_set():
                    log("收到停止（有人在指揮艙按了停止）")
                    FE.STOP.set()
                time.sleep(1)
        except KeyboardInterrupt:
            FE.STOP.set()
        for t in threads:
            t.join(30)
    finally:
        for d in devs:
            try:
                d.close()
            except Exception as e:
                log(f"釋放 {d.name} 失敗：{e}")
        FE.write_status(device=host, state="IDLE")
        battle_review.log_batch(began, log)
        log("===== 活動冒險結束 =====")


if __name__ == "__main__":
    main()
