"""
刷羈絆（光明神殿 時之間 壹，友情暗語 222）。

角色：
  host  ：iPad 副帳開房（auto 或 human），一定要有
  main  ：主手機主帳，在 3P（房主 1P＋4P、小帳 2P）（auto 或 human）；全自動時可有可無：用不了就沒有主帳，房主＋小帳照樣刷
  small ：越獄 iPhone 8，輪替小帳（auto）
模式：
  全自動 = host、main、small 都 auto
  半自動 = host、main 由使用者操作，只有 small auto（小帳會一直搜尋 222 的房間）

設定：bond_config.json（指揮艙寫入）；帳本：bond_ledger.json；狀態：bond_status.json；日誌：bond.log
停止：SIGTERM 或建立 bond.stop。暫停：bond_config.json 的 paused=true（只在主選單停；滿 30 分鐘沒按繼續就自動停止）。

  python3 farm_bond.py            依設定跑
  python3 farm_bond.py --once     小帳只跑 1 個帳號（實測用）
  python3 farm_bond.py --no-cool  只有這一輪不管「4 小時內刷過就跳過」（今天刷過的照樣不重刷；使用者說要跳過才用）
小帳手機上有還沒存回的變動（例如你手動換了隊伍）：那一台停下來，不覆蓋、不換下一個帳號；另一台小帳照常打完（沒有另一台就整輪結束）。
"""
import time
T_START = time.time()      # 本程式啟動的時間（要在其他模組載入之前）：比它舊的停止檔才是上一輪留下的
import datetime
import json
import math
import os
import re
import signal
import sys
import subprocess
import threading
import traceback
from typing import Any, Dict, List, Optional

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import battle_eyes as BE  # noqa: E402
import battle_review  # noqa: E402
import battle_view as V  # noqa: E402
import bond_screens as S  # noqa: E402
import bond_devices as D  # noqa: E402
import shot_log  # noqa: E402
import tactics as TC  # noqa: E402
import orb_ledger  # noqa: E402
import account_runner as R  # noqa: E402   結束註記、離開紀錄（和其他小帳腳本同一套）
from ms.core import cli as CLI  # noqa: E402
from ms.screens import fruit as FR  # noqa: E402   英雄果實還沒選完的帳號不刷
from bond_devices import open_device, Device, MSCTL_DIR, TEAM_NAME_Y  # noqa: E402
from ms.battle.loop import AIM_FRESH_S, deck_slot, elim_used, pos_note, real_seen  # noqa: E402
from ms.battle import aim_probe as AP  # noqa: E402   找不到自己的球：拉弓看箭頭
from ms.battle import gauge as GA  # noqa: E402
from ms.battle import smart as SM  # noqa: E402   智慧戰術（單人、連線、刷羈絆共用）
from ms.battle import ss as SSM  # noqa: E402   全自動 Strike Shot（所有戰鬥腳本共用）
from ms.battle import ss_mode as SSMODE  # noqa: E402   自動 SS 三段（off／stage1／stage2）
if MSCTL_DIR not in sys.path:
    sys.path.insert(0, MSCTL_DIR)   # msctl.Phone（兩台小帳各一個）

DATA = os.environ.get("MS_CONSOLE_DATA") or HERE      # 測試時可指到隔離資料夾
CONFIG = os.path.join(DATA, "bond_config.json")
LEDGER = os.path.join(DATA, "bond_ledger.json")
STATUS = os.path.join(DATA, "bond_status.json")
LOG = os.path.join(DATA, "bond.log")
STOPFILE = os.path.join(DATA, "bond.stop")
ACCOUNTS_JSON = os.path.join(MSCTL_DIR, "accounts.json")
TW = datetime.timezone(datetime.timedelta(hours=8))

DEFAULT_CONFIG = {
    "mode": "semi",                       # semi | auto
    "paused": False,
    "account_group": "1 羈絆主力",
    "account_groups": [],                 # 要刷的群組（可多個，照順序）；空的就用 account_group
    "round_limit": 0,                     # 這一輪最多刷幾個帳號；0＝全部
    "extra_accounts": [],                 # 群組以外個別加入的帳號路徑（例如階級夠的 B 系列）
    "bond_skip": [],                      # 有資格但使用者在指揮艙點掉、這次不刷的帳號（2026-11-24）
    "ss": True,                           # 全自動 Strike Shot（指揮艙「自動 SS」三段：false＝不放、true＝1 段就放、"stage2"＝等 2 段；ms/battle/ss_mode.py）
    "aim": "smart",                       # 瞄準：smart＝共用引擎的智慧戰術（撞兩個隊友觸發友情，aim_pick）；"nearest"＝舊的最近路西法／隊友（出狀況時的退路，改了下一發就生效）
    "devices": {
        # 槽位依房間人數決定（room_slots）：3 人房 房主 1P＋4P、小帳 2P、主帳 3P；
        # 4 人房（兩台小帳）房主 1P、兩個小帳 2P／3P（看誰先進房，從房間畫面讀）、主帳 4P
        "ipad": {"role": "host", "slots": [1, 4]},
        "iphone8": {"role": "small", "slots": [2]},
        "iphone7": {"role": "small", "slots": [2]},     # 已退役（2026-12-16 由 iPhone XS 取代）；留著：舊的 bond_config.json 還寫 iphone7 時不會 KeyError
        "iphonexs": {"role": "small", "slots": [2]},
        "main16pm": {"role": "main", "slots": [3]},
    },
    "small_devices": ["iphone8", "iphonexs"],  # 接得上的才會用；只有一台時就是原本的 3 人房（bond_config.json 有寫就以它為準）
    "names": {"ipad": "K2", "main16pm": "K.L"},   # 底部隊伍列上的玩家名字（小帳用帳號暱稱）
    "pull_length": 0.18,
    "shot_ms": 160,
    "round_timeout_s": 600,               # 開打後這麼久還沒打完就算逾時；已過關（在結算、選果實）另給 CLEARED_EXTRA_S。開打前等人另有 WAIT_CAP_S
    "keep_main_link": False,              # 主手機只是沒開怪物彈珠時，連接留著不釋放（紅線 4「結束必釋放」的例外，使用者同意才設 true）
}

# 反應速度（2026-11-05 檢討昨天的日誌：點完固定睡 1.5 秒＋截圖，每一步要 2.5～3 秒）
TAP_SETTLE_FAST_S = 0.6 # 越獄 iPhone 點完先等這麼久再看畫面（截圖走 USB，不經 iphone-use）
TAP_SETTLE_S = 1.5      # iphone-use 裝置維持原本的節奏：截圖太密會讓手機發燙（使用者 2026-11-05）
TAP_RETRY_S = 2.5       # 同一個動作（同畫面、同位置、同理由）至少隔這麼久（或看了 3 次）才再點，避免過場中連點
SHOT_GAP_S = 1.2        # 戰鬥中兩次拉彈弓的最短間隔（不是自己的回合拉了不會射出）
MAIN_JOIN_DELAY_S = 1.5 # 小帳按「出擊」後隔這麼久，主帳才點房間（主帳要排在小帳後面）
MAIN_WAIT_SECOND_S = 60 # 兩台小帳時：第一個小帳進房後最多等第二個這麼久，主帳就先進
CLEARED_EXTRA_S = 180   # 過關後多給的收尾時間（和 ms/battle/loop.py 一樣）：打贏了不能因為結算慢就不存回
WAIT_CAP_S = 1800        # 從這一場開始到開打最多等這麼久（等小帳換帳號、等主帳進房都算在內）
MAIN_JOIN_S = 180       # 輪到主帳進房之後這麼久還沒進（募集名單搜尋不到、進房又掉出來）：主帳退出，房主改等小帳
IPAD_POKE_S = 30        # 等主手機連線時，隔這麼久讀一次 iPad 前景，免得它閒置被釋放
CLOSE_ROOM_S = 8        # 收工時畫面還在讀取：最多再看這麼久，等房間出現才按「取消」
MAIN_AWAY_S = 30        # 主手機前景不是怪物彈珠（或讀不到）連續這麼久：主帳退出，其他裝置繼續
PAUSE_MAX_S = 1800      # 暫停滿這麼久沒按繼續：停止刷羈絆、關掉小帳手機的遊戲（2026-12-27 使用者指定；iPad 照舊不釋放）
PAUSE_FIGHT_S = 900     # 滿 30 分鐘時有小帳在打，最多再等這麼久（一場 600＋180 秒就會逾時；截圖或 SSH 整個卡死時也不能永遠不停）
CLOSE_GAME_S = 30       # 自動停止時關小帳遊戲最多等這麼久
PAUSE_END = "暫停滿 30 分鐘沒按繼續，已自動停止"
HOST_WAIT_S = 120       # 房主在房間等不齊人：等這麼久後，只要有主帳＋1 個小帳就開始

STOP = threading.Event()
FIGHTING: set = set()             # 正在打的小帳裝置（開打到離開結算）：暫停逾時要等它打完
PAUSED_OUT = threading.Event()    # 暫停太久而自動停止（watch_pause）：收尾時要關小帳手機的遊戲
FINISHED = threading.Event()
MAIN_ACTIVE = threading.Event()   # 這一輪有主帳在跑（沒有主帳時不檢查主帳有沒有進房）   # 小帳的帳號都刷完而收工（不是出錯）
NO_MAIN = threading.Event()       # 這一輪確定沒有主帳（2026-12-22 使用者：沒有主手機也要能刷）：只有房主＋小帳。半自動不設（主帳是使用者自己操作）
# 房間：房主每按一次「出擊開房」id＋1。小帳進房記下 entered[裝置]=id；主帳等這一間的小帳都進去了才加入。
# players：房主按「開始」時的人數（3 或 4），決定房主有 1 格還是 2 格。
ROOM: Dict[str, Any] = {"id": 0, "players": 3, "entered": {}, "first_t": 0.0, "last_t": 0.0, "main_used": -1, "main_rooms": set()}
# 各台共用的隊伍資訊（每一間房一份）：合併各台讀到的隊伍列／房間畫面名字與路西法頭像
TEAM: Dict[str, Any] = {"seq": -1, "names": {}, "lucifers": set(), "small_names": {}, "excl": {}}
_team_lock = threading.Lock()
# 小帳：正在跑一個帳號的裝置（主帳、房主要等誰）、帳號認領（兩台不會拿到同一個帳號）、還活著的小帳執行緒數
ACTIVE_SMALLS: set = set()
_claim_lock = threading.Lock()
CLAIMED: set = set()
TRIED: Dict[str, int] = {}
STARTED: set = set()          # 這一輪拿過的帳號（round_limit 用；失敗重試不重複算）
SMALLS_ALIVE = [0]
SMALLS_ON: set = set()        # 執行緒還在跑的小帳裝置（含兩個帳號之間的存回、同步、換帳號）
BUSY_LEFT: Dict[str, int] = {}   # 每台小帳上次認領時，有幾個帳號因為別的腳本正在用而跳過
ROLE_OF = {"small": "small", "host": "host", "main": "main"}
_log_lock = threading.Lock()
STATE: Dict[str, Any] = {"devices": {}, "started": time.time()}


def log(msg: str) -> None:
    line = f"[{datetime.datetime.now():%Y-%m-%d %H:%M:%S}] {msg}"
    with _log_lock:
        print(line, flush=True)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(line + "\n")
        STATE.setdefault("recent", []).append(line)
        STATE["recent"] = STATE["recent"][-40:]


def load_json(path: str, default: Any) -> Any:
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save_json(path: str, data: Any) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def cfg() -> Dict[str, Any]:
    c = dict(DEFAULT_CONFIG)
    c.update(load_json(CONFIG, {}))
    return c


def today() -> str:
    return datetime.datetime.now(TW).strftime("%Y-%m-%d")   # 羈絆台灣時間 0:00 重置


def set_status(dev: str, **kw: Any) -> None:
    with _log_lock:
        STATE["devices"].setdefault(dev, {}).update(kw, t=time.time())
        save_json(STATUS, STATE)


# ---------- 帳本 ----------
_ledger_lock = threading.Lock()


def account_key(rec: Dict[str, Any]) -> str:
    return rec.get("id") or f"path:{rec['path']}"


def ledger_done_today() -> Dict[str, Any]:
    return load_json(LEDGER, {}).get(today(), {})


def ledger_mark(rec: Dict[str, Any], status: str, at: float = 0.0, **kw: Any) -> None:
    """at：這一場開始的時間（epoch）。羈絆算在開房那一天：23:58 開打、0:00 打完的要記在前一天
    （2026-11-18 A04、A30 記成新的一天，被當成今天刷過，主帳卻顯示還沒刷）。"""
    when = datetime.datetime.fromtimestamp(at, TW) if at else datetime.datetime.now(TW)
    with _ledger_lock:
        led = load_json(LEDGER, {})
        day = led.setdefault(when.strftime("%Y-%m-%d"), {})
        old = day.get(account_key(rec)) or {}
        if status == "failed" and old.get("status") == "done":      # 同一天刷完過：完成紀錄留著，不然沒有主帳的一輪 4 小時內又重刷
            old.update(last_fail=when.strftime("%H:%M:%S"), last_reason=kw.get("reason"))
            save_json(LEDGER, led)
            return
        kw.setdefault("with_main", not NO_MAIN.is_set())      # False＝這一場沒有主帳，和主帳的羈絆沒有刷到（account_plan）
        day[account_key(rec)] = dict(
            status=status, name=rec.get("name"), path=rec["path"],
            time=when.strftime("%H:%M:%S"), **kw)
        save_json(LEDGER, led)


def account_plan(acc: Dict[str, Any], led: Dict[str, Any], groups: List[str], extra: List[str],
                 now: Optional[datetime.datetime] = None, cool_hours: float = 4.0,
                 skip: Any = (), with_main: bool = True) -> List[Dict[str, Any]]:
    """刷羈絆名單的唯一判斷（farm_bond 與指揮艙共用，2026-11-22 兩邊各算各的，午夜後顯示不一致）。
    回傳照刷的順序排好的列：群組（A 系列）在前、extra_accounts（B 系列）在後。
    status：done（今天刷過）／cool（今天還沒刷，但 cool_hours 內剛刷過，until 之後才刷）／failed／todo。
    skip：使用者在指揮艙點掉的帳號（bond_skip），不進名單。
    with_main：這一輪有沒有主帳（預設有）。帳本 with_main＝False 的完成（那一場沒有主帳）只在沒有主帳的一輪算刷過；有主帳的一輪仍是待刷，
    也不受 cool_hours 限制，列上 solo＝True。舊紀錄沒有這個欄位＝有主帳。"""
    counts = lambda r: r.get("status") == "done" and (not with_main or r.get("with_main") is not False)
    skip = set(skip or ())
    now = now or datetime.datetime.now(TW)
    today = now.strftime("%Y-%m-%d")
    extra = [p for p in extra if p.split("/")[0] not in groups]
    last_done: Dict[str, datetime.datetime] = {}
    for day, recs in led.items():
        for k, r in (recs or {}).items():
            if not counts(r):
                continue
            try:
                t = datetime.datetime.strptime(f"{day} {r['time']}", "%Y-%m-%d %H:%M:%S").replace(tzinfo=TW)
            except (KeyError, ValueError, TypeError):
                continue
            if k not in last_done or t > last_done[k]:
                last_done[k] = t
    rows = []
    for k, v in acc.items():
        g = k.split("/")[0]
        if not (g in groups or k in extra) or k in skip:
            continue
        key = account_key(v)
        r = (led.get(today) or {}).get(key, {})
        free = last_done[key] + datetime.timedelta(hours=cool_hours) if key in last_done else None
        if counts(r):
            st = "done"
        elif free and free > now:
            st = "cool"
        else:
            st = "failed" if r.get("status") == "failed" else "todo"
        rows.append({"rec": v, "path": k, "key": key, "tier": 0 if g in groups else 1,
                     "order": (groups.index(g), k) if g in groups else (len(groups) + extra.index(k), k),
                     "status": st, "until": free.strftime("%H:%M") if st == "cool" else None,
                     "time": r.get("time"), "reason": r.get("reason"), "secs": r.get("secs"),
                     "solo": r.get("status") == "done" and r.get("with_main") is False})
    return sorted(rows, key=lambda x: x["order"])


COOL_HOURS = [4.0]      # 跨日時剛刷過的不重刷；--no-cool 只在這一輪改成 0（2026-12-30 使用者要求跳過一次）


def _plan(group: Any) -> List[Dict[str, Any]]:
    groups = [group] if isinstance(group, str) else list(group)
    return account_plan(load_json(ACCOUNTS_JSON, {}), load_json(LEDGER, {}), groups,
                        list(cfg().get("extra_accounts") or []), skip=cfg().get("bond_skip") or (), with_main=not NO_MAIN.is_set(),
                        cool_hours=COOL_HOURS[0])


def cooling_down(group: Any) -> List[str]:
    """今天還沒刷、但被 4 小時規則擋住的帳號，回傳各自可以再刷的時間（HH:MM）。"""
    return [r["until"] for r in _plan(group) if r["status"] == "cool"]


def groups_of(c: Dict[str, Any]) -> List[str]:
    """設定裡要刷的群組（account_groups 優先；沒有就用舊的 account_group）。"""
    return [g for g in (c.get("account_groups") or []) if g] or [c["account_group"]]


def accounts_todo(group: Any) -> List[Dict[str, Any]]:
    """group 可以是一個群組名稱或一串；群組照順序、群組內照資料夾名稱排，extra_accounts（B 系列）排在最後。"""
    return [r["rec"] for r in _plan(group) if r["status"] in ("todo", "failed")]


# ---------- 房間協調（兩台小帳＋主帳＋房主） ----------
def role_key(dev: Device, role: str) -> str:
    return f"small:{dev.name}" if role == "small" else role


def main_here() -> bool:
    """這一間房要不要把主帳算進去：這輪有主帳，或主帳中途退出之前已經進了這一間（它的卡還在隊伍列上）。"""
    return not NO_MAIN.is_set() or ROOM["id"] in ROOM.get("main_rooms", ())


def role_names() -> Dict[str, str]:
    """這一間房各角色的名字（呼叫時要拿著 _team_lock）。"""
    c = cfg()
    rn = {f"small:{d}": n for d, n in TEAM["small_names"].items()
          if n and ROOM["entered"].get(d) == ROOM["id"]}
    rn.update(host=c["names"]["ipad"], **({"main": c["names"]["main16pm"]} if main_here() else {}))
    return rn


def team_for_room() -> None:
    """換了一間房（房主又開了一間）就清掉上一間的隊伍資訊（呼叫時要拿著 _team_lock）。"""
    if TEAM["seq"] != ROOM["id"]:
        TEAM.update(seq=ROOM["id"], names={}, lucifers=set(), excl={}, lobby_n=0)


def merge_lobby_names(ln: Dict[int, str]) -> None:
    """房間畫面讀到的 1P～4P 名字併進 TEAM（呼叫時要拿著 _team_lock）。
    房間裡的人會換位置：主帳先進房是 2P，退出重進排到小帳後面變 3P（11/20 02:40 B37 補上 2P，
    舊的 2P=K.L 一直留著，iPhone 7 找不到自己整場沒出手）。人數不比之前少的讀數＝最新名單，直接覆蓋；
    人數變少的（讀漏、有人還沒進）只補空位。"""
    if len(ln) >= TEAM.get("lobby_n", 0):
        TEAM["names"].update(ln)
        TEAM["lobby_n"] = len(ln)
    else:
        for k, v in ln.items():
            TEAM["names"].setdefault(k, v)


def new_room() -> None:
    smalls = smalls_coming()
    with _team_lock:
        ROOM["id"] += 1
        ROOM["players"] = 1 + smalls + (0 if NO_MAIN.is_set() else 1)    # 先估：房主＋小帳＋主帳（有的話）；按開始時再改成實際人數


def room_slots(role: str) -> List[int]:
    """設定的備用槽位（讀到隊伍列的名字就以名字為準）：只有房主、主帳有固定位置；小帳兩台時誰先進房不一定，沒有備用位置。
    2 人房（房主＋1 個小帳）每人 2 顆：房主 1、3，加入的 2、4。"""
    if ROOM["players"] == 2:
        return [1, 3] if role == "host" else [2, 4]
    four = ROOM["players"] >= 4
    if role == "host":
        return [1] if four else [1, 4]
    if role == "main":
        rid, pos = ROOM.get("main_pos") or (-1, 0)
        if rid == ROOM["id"] and pos:
            return [pos]                # 實際進房的順序（等太久先進時可能是 3P，不是 4P）
        return [4] if four else [3]
    return [] if four or not main_here() else [2]      # 沒有主帳的 3 人房＝兩台小帳


def fix_players(rn: Dict[str, str], role: str) -> None:
    """開戰後核對人數（呼叫時要拿著 _team_lock）：隊伍列讀到幾個不同的人、哪幾台真的進了這一間的戰鬥，比房主按開始時數的多就改用多的。
    2026-12-22 12:52 實機：房主少數 1 人（3P 標籤讀不到），三人房被當成兩人房，槽位錯了 1 分鐘。只會往上改，不會往下改。"""
    if ROOM.get("fight") != ROOM["id"]:
        ROOM["fight"], ROOM["fighters"] = ROOM["id"], set()
    if ROOM.get("started") != ROOM["id"]:
        return                          # 這一間還沒按開始：看到的是上一場的戰鬥畫面
    if role != "main" and role in rn or role == "main" and ROOM["id"] in ROOM.get("main_rooms", ()):
        ROOM["fighters"].add(role)      # 只算記錄進了這一間的（rn 的小帳都是）：還停在上一場戰鬥畫面的不算
    who = {r for r, v in S.match_roles(TEAM["names"], rn).items() if v} | {"host"} | ROOM["fighters"]
    if ROOM["players"] < len(who) <= 4:
        log(f"這一間其實是 {len(who)} 人（{'、'.join(sorted(who))}），房主按開始時數成 {ROOM['players']} 人：照 {len(who)} 人房算")
        ROOM["players"] = len(who)


def smalls_coming() -> int:
    """這一間要等幾台小帳：正在跑帳號的，加上兩個帳號之間（存回、同步中）而且還有帳號可以領的（至少算 1 台）。
    以前只看正在跑的：第 2 台剛打完還在存回時，房主只等 1 台就開始，第 2 台那個帳號要多等一整場。"""
    idle = len(SMALLS_ON - ACTIVE_SMALLS)
    return max(1, len(ACTIVE_SMALLS) + (min(idle, accounts_left()) if idle else 0))


def main_should_wait() -> bool:
    """主帳要排在小帳後面：這一間的小帳都進房了（或第一個進房後等第二個超過 MAIN_WAIT_SECOND_S）才加入。"""
    if ROOM["main_used"] == ROOM["id"]:
        return True                     # 這一間已經加入過
    entered = [d for d, rid in ROOM["entered"].items() if rid == ROOM["id"]]
    if not entered:
        return True
    if time.time() - ROOM["last_t"] < MAIN_JOIN_DELAY_S:
        return True
    need = smalls_coming()
    if len(entered) >= need:
        return False
    if time.time() - ROOM["first_t"] < MAIN_WAIT_SECOND_S:
        return True
    if ROOM.get("early_logged") != ROOM["id"]:
        ROOM["early_logged"] = ROOM["id"]
        log(f"[main16pm] 第二個小帳等超過 {MAIN_WAIT_SECOND_S} 秒，主帳先進房（這一間主帳不是最後一個）")
    return False


def host_expected(mem: Dict[str, Any]) -> int:
    """房主要等幾個人加入：主帳（有的話）＋正在跑帳號的小帳。等太久就有主帳＋1 個小帳先開始；沒有主帳時有 1 個小帳就開始。"""
    if NO_MAIN.is_set():
        late = mem.get("lobby_t0") and time.time() - mem["lobby_t0"] > HOST_WAIT_S
        # 主帳退出了、人還留在這一間房：它那一格不能當成小帳，不然會少帶一台就開始
        return (1 if late else smalls_coming()) + (1 if mem.get("main_ghost") else 0)
    want = 1 + smalls_coming()
    if want > 2 and mem.get("lobby_t0") and time.time() - mem["lobby_t0"] > HOST_WAIT_S:
        # 只有主帳已經在房裡才提早開始：不然來的兩個可能都是小帳，開打後沒有主帳、羈絆白刷
        # （2026-11-18 00:06 房間 #5、06:17 房間 #1：主帳剛點進房，房主就只帶兩個小帳開始）
        if not MAIN_ACTIVE.is_set() or ROOM["main_used"] == ROOM["id"]:
            return 2
    return want


def main_in_lobby(items: List[Dict[str, Any]]) -> bool:
    """房間畫面上有沒有主帳的名字（徽章會多讀一個字：「OK.L」「2K.L」，標點會漏）。"""
    clean = lambda t: re.sub(r"[^\w]", "", S.norm(t)).upper()
    me = clean(cfg()["names"]["main16pm"])
    return any(0.25 <= i["x"] <= 0.56 and 0.24 <= i["y"] <= 0.66 and clean(i["text"]).endswith(me) and len(clean(i["text"])) <= len(me) + 1 for i in items)


def main_join_late(mem: Dict[str, Any], screen: str) -> bool:
    """主帳是不是該進房卻一直沒進（這一間還沒開打）。計時從「輪到主帳可以進」（小帳都進了）那一刻起；進過房又掉出來也算。
    沒有這個的話，主帳停在募集名單搜尋不到房間，房主會一直等它，600 秒後整輪停。"""
    rid = ROOM["id"]
    if screen in ("lobby", "battle") or ROOM.get("started") == rid:
        mem.pop("go_t", None)
        return False
    if (mem.get("go_t") or (None,))[0] != rid:
        mem.pop("go_t", None)
        if not main_should_wait() or ROOM["main_used"] == rid:
            mem["go_t"] = (rid, time.time())
        return False
    return time.time() - mem["go_t"][1] > MAIN_JOIN_S


def note_main_joined(mem: Dict[str, Any], screen: str) -> None:
    """主帳進了這一間：記下來，小帳打完才知道羈絆有沒有算到。
    主帳最後一個進房，房主一看到人齊 2～5 秒就開打，主帳常常沒看到房間畫面就直接進戰鬥；以前只在房間畫面記，
    11/27～12/4 共 31 場被誤判「主帳沒有進這一間房」、存回卻不算完成、之後重刷（那些房間的隊伍名單都有主帳）。
    戰鬥畫面一定是進了房：新的一間要等這場打完、房主再按「出擊開房」才會開，所以這時的房號就是這一間。"""
    if screen not in ("lobby", "battle") or mem.get("counted_room"):
        return
    mem["counted_room"] = True
    with _team_lock:
        ROOM["main_used"] = ROOM["id"]
        ROOM["main_rooms"].add(ROOM["id"])
        before = sum(1 for rid in ROOM["entered"].values() if rid == ROOM["id"])
        ROOM["main_pos"] = (ROOM["id"], 2 + before)   # 房主 1P，之前進了幾個小帳，主帳就排在後面


NAME_BAD_LIMIT = 4


def check_name(mem: Dict[str, Any], screen: str, items: List[Dict[str, Any]], my_name: str, dev: Optional[str] = None) -> Optional[str]:
    """存回前一定要確定遊戲裡登入的就是認領的帳號（不然存回會把別人的存檔蓋進這個帳號）。
    回傳畫面上的暱稱＝確定不是這個帳號，要停。
    2026-12-03 07:14 B06 在募集名單核對過，07:16 遊戲在手機上被 MSSwitch 換成別的帳號（寶珠 176、階級 73，
    和 B07 一樣），舊規則「看過一次對的就好」沒有再核對，07:22 把別的帳號的存檔存回 B06 並同步。現在：
    遊戲回到標題畫面或離開遊戲，之前的核對作廢；核對過之後，連續 NAME_BAD_LIMIT 張讀到別的名字也停
    （單張 OCR 誤讀不算，中間讀到一次對的就重新數）。"""
    if screen in ("title", "ios_home"):
        mem.pop("name_ok", None)
        mem["name_bad"] = 0
        return None
    if screen != "room_list":
        return None
    shown = S.header_name(items, dev)
    if not shown:
        return None
    if len(S.norm(shown)) < min(len(S.norm(my_name)), 4):
        # 讀到一半（「B0」「B」）：name_matches 會當成對，換成 B07 時一張「B0」就把錯誤計數歸零（審查 12/4）。
        # 不算對也不算錯；一直讀不完整就是沒核對到，最後不存回
        return None
    if S.name_matches(shown, my_name):
        mem["name_ok"] = True
        mem["name_bad"] = 0
        return None
    mem["name_bad"] = mem.get("name_bad", 0) + 1
    if mem["name_bad"] >= NAME_BAD_LIMIT:
        mem.pop("name_ok", None)
        return shown
    return None


# ---------- 單台裝置跑一場 ----------
class RoundFailed(Exception):
    pass


def keep_main_link() -> bool:
    return cfg().get("keep_main_link") is True


def not_in_game() -> str:
    """主手機沒開遊戲時給使用者看的話：連接有沒有留著，下一步不一樣。"""
    return f"主手機沒開{D.GAME_APP}：" + ("打開後再按開始" if keep_main_link() else "打開後，先按連接再開始")


class MainAway(RoundFailed):
    """主手機切到別的 App 太久：只退出主帳；手機還能操作的話連接留著（main_out 的 keep_link）。"""


FOE_AFTER_S = 5.0         # 輪到自己、看不到任何隊友超過這麼久，才改打最近的敵人（一回合只有 30 秒）
RESHOOT_S = 5.0           # 同一顆隔這麼久才再拉（以前每 1.2 秒拉一次，球在飛時也拉）；還要確定球停了


def popup_ok_zoom(dev: Device, items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """彈窗讀不到 OK 時，把畫面中段放大 2 倍再辨識一次，只補 OK／確定／關閉這幾個按鈕字（同一張截圖，不多拍）。
    2026-12-04 07:20 iPhone 7「攻略提示：體力值超限回復」：橘色 OK 原圖讀不到、放大後讀得到（fixtures/bond/live1204/iphone7_tip_no_ok）。"""
    if S.ok_button(items) or not dev.last_png:
        return items
    try:
        extra = [i for i in D.zoom_items(dev.last_png, dev.rect, 0.35, 0.85)
                 if S.ok_button([i]) and abs(i["x"] - 0.5) < 0.15]     # 彈窗的 OK 都在中間；右邊的「確認」是存截圖，讀錯成「確定」也不能點
    except Exception as e:
        log(f"[{dev.name}] 彈窗放大辨識失敗：{type(e).__name__}: {e}")
        return items
    if extra:
        log(f"[{dev.name}] 彈窗原圖沒讀到 OK，放大後讀到 {[(i['text'], round(i['x'], 2), round(i['y'], 2)) for i in extra]}")
    return items + extra


def my_balls(eyes: Any, items: List[Dict[str, Any]], png: Optional[str] = None, rect: Any = None) -> None:
    """沒有標第幾顆的帳號：用這張畫面的 1P～4P 補進 eyes（只補這張還沒看到的）。
    一個人有兩顆球時編號會重複，分不出是第幾顆，不用：三人房的 1P 是房主兩顆共用，兩人房每個人都有兩顆。
    png：這張截圖。給了就先用圖形比對（battle_view.find_player_labels），比對不到的才用文字辨識。
    2026-12-04：A01 的「2P」停在畫面最上面、或被敵人血條蓋住一點，文字辨識讀不到，連續幾回合沒出手；
    同樣的截圖圖形比對都找得到（2,003 張真實截圖，戰鬥畫面沒有認錯）。"""
    shared = {2: (1, 2, 3, 4), 3: (1,)}.get(ROOM["players"], ())
    need = lambda n: n not in shared and eyes.pos.get(n, (0, 0, 0.0))[2] < eyes.seen_t
    if png and rect and any(need(n) for n in range(1, 5)):
        try:
            for n, (x, y, v) in V.find_player_labels(V.load(png, rect)).items():
                if need(n):
                    eyes.add(n, float(x), float(y), eyes.seen_t, "編號樣板", v)
        except Exception as e:          # 讀圖失敗只是少一種方法，照樣用文字辨識
            log(f"編號樣板比對失敗：{type(e).__name__}: {e}")
    for n, it in S.player_labels(items).items():
        if need(n):
            eyes.add(n, it["x"], min(it["y"] + 0.03, 0.72), eyes.seen_t, "玩家編號")


# 刷羈絆沒有關卡檔：內建一份給共用引擎（ms/battle/smart.py）。球型、能力每個帳號不同、都不知道 → 不寫 route.kinds／skills；
# 球型未知時 smart 第一層就是「撞兩個隊友」。
BOND_STAGE: Dict[str, Any] = {"id": "bond_toki1", "quest_name": "光明神殿 時之間 壹", "aim": "smart"}


def allies_hit(best: Dict[str, Any], me: int, balls: Dict[int, Any], asp: float) -> List[int]:
    """智慧戰術這條線會碰到第幾顆隊友。combo 自己有列；其他打法看畫出來的線（標稱路線）有沒有經過，而且模擬平均也要碰得到。"""
    if best.get("mode") == "combo":
        return [int(n) for n in best["allies"]]
    if not float(best.get("allies") or 0) >= 0.8:
        return []
    from ms.battle import planner as RP
    pts = [RP.to_u(x, y, asp) for x, y in best.get("path") or ()]
    return sorted(RP._allies_on(pts, {n: tuple(b[:2]) for n, b in balls.items() if n != me}, asp))


def aim_pick(dev: Device, me: int, balls: Dict[int, Any], lucifers: Any, aim: str, foes: bool = True) -> Any:
    """這一發瞄哪裡：(pick, 原因)，格式同 tactics.choose。2026-12-22 使用者：刷羈絆要套共用引擎；有沒有路西法都要能打。
    smart（預設，和 farm_coop／單人同一套 smart.plan_smart）：一定要碰得到隊友（刷羈絆靠友情技）——
      1. 智慧戰術的線碰得到隊友：用它；看得到別的路西法時，線要經過路西法才用。
      2. 不然：看得到別的路西法就直接瞄最近的路西法，沒有就最近隊友。
      3. 連隊友都看不到：foes 才打最近的敵人（呼叫端先多看幾秒：隊友的球號常常晚一張才讀到）。
    nearest：舊的（最近路西法 → 最近隊友）。智慧戰術算不出來、出錯，一律走 2，不會因此不出手。"""
    asp = dev.aspect()
    if aim != "smart":
        return TC.choose(me, balls, "lucifer", asp, (), lucifers=lucifers)
    luc = {n for n in lucifers if n != me and n in balls}

    def smart() -> Any:
        try:
            best, why = SM.plan_smart(dev, BOND_STAGE, me, balls, combo_only=True)      # 只要「撞兩個隊友」，找不到就換下面的直接瞄
            if not best:
                return None, why
            hit = allies_hit(best, me, balls, asp)
            if not hit:
                return None, f"［{best.get('mode')}］這條線碰不到隊友"
            if luc and not luc & set(hit):
                return None, f"［{best.get('mode')}］這條線只碰第 {'、'.join(map(str, hit))} 顆，碰不到路西法"
            return dict(best, hit=hit), ""
        except Exception as e:
            return None, f"出錯（{type(e).__name__}: {e}）"
    pick, why = TC.choose(me, balls, "smart", asp, (lambda: V.targets(dev.last_png, dev.rect, BOND_STAGE["id"])) if foes else (), smart=smart)
    if pick and pick["kind"] == "ally" and luc:
        pick = dict(TC.choose(me, balls, "lucifer", asp, (), lucifers=luc)[0], fallback=pick["fallback"])
    return pick, why


# 各台戰鬥中看到的球 {裝置: {第幾顆: (x, 場地上緣往下幾 u, 看到的時間, 連兩張停住沒)}}（一間房一份，room_id 不同就作廢）
SHARED: Dict[str, Any] = {}
SHARE_STILL_U = 8.0        # 連續兩張差不到這麼多才算停住


def share_balls(name: str, eyes: Any) -> None:
    """記下這一張真的看到的球給別台用（消除法推的不算）。各台畫面都是寬 750 u，場地上緣（PROFILES["field"]）對齊後同一顆球的位置相同：
    2026-12-22 用同一秒的 iPad／iPhone 8／主手機真圖比 37 組，停著的球差 1.3～3.2 u。"""
    f, h = D.PROFILES[name].get("field"), 750 / D.PROFILES[name]["aspect"]
    if not f:
        return
    old = SHARED.get(name) or {}
    old = old["balls"] if old.get("room") == ROOM["id"] else {}
    new = dict(old)
    for n, b in eyes.pos.items():
        if b[2] != eyes.seen_t or elim_used(b[3]):
            continue
        x, y, o = b[0], (b[1] - f[2]) * h, old.get(n)
        new[n] = (x, y, b[2], bool(o) and math.hypot((o[0] - x) * 750, o[1] - y) <= SHARE_STILL_U)
    SHARED[name] = {"room": ROOM["id"], "balls": new}


def shared_balls(name: str, since: float) -> Dict[int, Any]:
    """別台 since 之後看到、停住的球，換成這台的遊戲座標。只用在球號分不出來的房間：帳號設定顯示 1P～4P 時，2 人房每個人的兩顆都標同一個號碼
    （3 人房只有房主的 1、4 號球）；房主 iPad 顯示 1st～4th，看得出是第幾顆。"""
    want = {2: (1, 2, 3, 4), 3: (1, 4)}.get(ROOM["players"], ())
    f, h = D.PROFILES[name].get("field"), 750 / D.PROFILES[name]["aspect"]
    out: Dict[int, Any] = {}
    for d, got in list(SHARED.items()):
        if d == name or not f or got["room"] != ROOM["id"]:
            continue
        for n, (x, y, t, still) in got["balls"].items():
            if n in want and still and t >= since and (n not in out or t > out[n][2]):
                out[n] = (x, f[2] + y / h, t, f"另一台（{d}）", 1.0)
    return out


def shoot(dev: Device, items: List[Dict[str, Any]], mem: Dict[str, Any], slots: List[int]) -> bool:
    """確定輪到自己才出手；瞄哪裡見 aim_pick（共用引擎：撞兩個隊友；路西法是比較好的友情目標，不是必要）。回傳是否有拉彈弓。
    2026-12-01：以前不看輪到誰、每 1.2 秒拉一次，球的位置也一直沿用（可能早就動過）。改成確定輪到自己、只用這一回合看到的位置。
    球號用樣板找（「1st」文字讀不到的 35 張真實畫面，樣板都讀到），所以拿掉同一天加的紅字補救。
    找不到自己的球或目標就不射（不亂打）。"""
    c = cfg()
    my_slots = mem.get("my_slots")      # 一定要從隊伍列讀到自己的名字；讀不到就不射（不用預設槽位）
    eyes = mem.get("eyes")
    if not my_slots or not eyes:
        return False
    me = eyes.slot
    # 圓牌很準（1422 張沒有認錯；110 張「思考中」全部對得上）、果實欄和圓牌對照 5423 張 0 張說反（2026-12-11），看一張就夠；其他依據要連續兩張
    if me not in my_slots or (eyes.how not in ("圓牌", "果實欄") and eyes.n < 2) or mem.get("think_id") == eyes.turn_id:
        return False
    two = set(my_slots) == {1, 4} if ROOM["players"] == 3 else ROOM["players"] == 2 and set(my_slots) in ({1, 3}, {2, 4})     # 真的有兩顆球
    if len(my_slots) > (2 if two else 1) and eyes.n < 3:
        return False                    # 還不確定自己是哪一顆（候選不只一個）：多看兩張，別人的回合會出現「思考中」
    if me != mem.get("shot_slot"):
        if mem.get("shot_slot") and eyes.n < 2:
            return False                 # 剛射過、只有一張說換成自己的另一顆：可能認錯，再看一張（2026-12-01 審查）
        mem["shot_slot"] = None          # 確定輪到另一顆：再輪回來就是新的回合
    again = me == mem.get("shot_slot")
    shot_t = mem.get("shot_t", 0.0)
    if again and time.time() - shot_t < RESHOOT_S:
        return False
    my_balls(eyes, items, dev.last_png, dev.rect)
    balls = eyes.ready(shot_t, AIM_FRESH_S, again)
    if again and me not in balls:
        return False                     # 上一發之後還沒有連續兩張看到球停住：可能還在飛
    # 位置是 ONNX消除法 推的也再放大一次：讀到 1st～4th／1P～4P 就蓋過它（消除法記在 seen_t − 1 ms，my_balls／add_text 都收比它新的）
    if (me not in balls or elim_used(balls[me][3])) and dev.last_png and time.time() - mem.get("zoom_t", 0) > 2.5:
        mem["zoom_t"] = time.time()      # 球號被特效蓋住：戰場放大 2 倍再辨識一次（同一張截圖，不多拍）
        try:
            extra = [i for i in D.zoom_items(dev.last_png, dev.rect)
                     if S.ordinal_of(i["text"]) or S.player_label_of(i["text"])]
            eyes.add_text(extra, eyes.seen_t)
            my_balls(eyes, extra)
            balls = eyes.ready(shot_t, AIM_FRESH_S, again)
        except Exception as e:
            log(f"[{dev.name}] 放大辨識失敗：{e}")
    if not again and ROOM["players"] < 4:
        # 自己分不出球號的，用別台這一回合看到、停住的位置補（重拉不用：要自己看到球真的停在哪）
        # 優先序：自己真的看到的 > 別台看到的 > ONNX消除法推的
        own = lambda guess: {n: b for n, b in balls.items() if elim_used(b[3]) is guess}
        balls = {**own(True), **shared_balls(dev.name, eyes.turn_t), **own(False)}
    asp = dev.aspect()
    if not again:
        # 還是找不到自己的球：拉弓看箭頭。還沒認出自己是第幾顆（用設定槽位、候選）時不探測，不能在別人的回合拉
        st = AP.step(dev, eyes, me, me in balls, log, sure=not mem.get("slots_guess", True))
        if st == "fired":                # 可能射出去了：當成拉過這一顆，不重拉
            eyes.fired(me, AP.fired_at(eyes))
            mem["shot_slot"], mem["shot_t"] = me, time.time()
        if st in ("fired", "wait"):
            return False
        if st == "found":
            balls = eyes.ready(shot_t, AIM_FRESH_S, again)
        balls = AP.apart(me, balls, balls[me][3] if me in balls else "", asp)
    t_aim, aim = time.time(), "nearest" if c.get("aim") == "nearest" else "smart"        # 不認得的值當成預設
    if (mem.get("aim_turn") or (None,))[0] != eyes.turn_id:
        mem["aim_turn"] = (eyes.turn_id, t_aim)
    pick, why = aim_pick(dev, me, balls, mem.get("lucifers") or (), aim,
                         foes=t_aim - mem["aim_turn"][1] > FOE_AFTER_S)
    aim_s = time.time() - t_aim
    if not pick:
        t0 = mem.setdefault("noaim_t0", time.time())
        if why != mem.get("noaim_why"):
            mem["noaim_why"] = why
            log(f"[{dev.name}] 輪到自己（第 {me} 顆），先不射：{why}")
        if time.time() - t0 > 10 and mem.get("noaim_kept", 0) < 3:
            # 輪到自己卻找不到球或目標超過 10 秒：存幾張畫面來查（一回合只有 30 秒）
            mem["noaim_kept"] = mem.get("noaim_kept", 0) + 1
            mem["noaim_t0"] = time.time()
            dev.keep(f"noaim{my_slots}")
        return False
    mem.pop("noaim_t0", None)
    mem.pop("noaim_why", None)
    r = math.radians(pick["deg"])
    ux, uy = math.cos(r), -math.sin(r)
    pull = float(c["pull_length"])
    ax, ay = 0.50, 0.45
    # 彈弓：手指往發射方向的反方向拉
    ex, ey = ax - ux * pull / asp, ay - uy * pull
    ex, ey = min(max(ex, 0.06), 0.94), min(max(ey, 0.06), 0.94)
    if pick["kind"] == "ally":
        text = f"{me}P -> {pick['target']}P{'（路西法）' if pick['target'] in (mem.get('lucifers') or ()) else '（隊友）'}"
        if pick["fallback"] and aim != "nearest":
            text += f"（{pick['fallback'][:120]}）"
    else:
        text = f"{me}P -> " + (f"第 {'、'.join(map(str, pick['route']['hit']))} 顆隊友；" if pick["kind"] == "smart" else "") + pick["why"]
    text += pos_note(balls[me][3]) if me in balls else ""
    # 全自動 SS（和單人、連線同一套 ms/battle/ss.py）：刷羈絆沒有關卡檔，預設開（設定 ss: false 可關）；
    # 仍要 BOSS 戰、這一格（me＝戰鬥隊伍列第幾張卡）的 OK 亮了、這台量過 SS 位置才點，點完再拉弓
    # 同一回合重拉（again）、這顆剛才已點過 SS（mem["ss_slot"]）：不再點；不是重拉就清掉（ss.repeat）
    ss_mode = SSMODE.to_field(SSMODE.from_config(c))      # False／True／"stage2"（ss.py 用 ss_mode.normalize 分三段）
    # SS 等 2 段（設定 ss＝"stage2"）：hud 剛看到黃字 OK、還沒連續兩張確認（或 ok1／ok2 互換）→ 這一張先不拉，多看一張
    # （同一格同一回合最多 ss.STAGE2_HOLD_S 秒，過了照常拉、不放 SS；ss.hold 不點、不截圖；和 loop.py、farm_coop.py 相同）
    if not again and SSM.hold(dev, items, pick, me, ss_mode, log):
        return False
    if SSM.repeat(again, mem.get("ss_slot"), me):
        ss_done = False
        log(f"[{dev.name}] SS：第 {me} 顆這一回合已經點過，重拉不再點")
    else:
        ss_done = SSM.auto(dev, items, pick, me, ss_mode, log)
    if ss_done:
        mem["ss_slot"] = me
    elif not again:
        mem.pop("ss_slot", None)
    # 按多久：共用引擎和連線、單人一樣照這台的聚能設定（gauge.pull）；舊瞄準照舊用 shot_ms（不聚能）
    pull_ms, press_ms, gauge_ms = (int(c["shot_ms"]),) * 2 + (None,) if aim == "nearest" else GA.pull(dev, int(c["shot_ms"]))
    rec = mem.get("rec")
    if rec:
        seen = {n: (b[0], b[1], b[2], dev.name) for n, b in balls.items() if not str(b[3]).startswith("另一台")}
        # seen 只放真的看到的球（消除法推的拿掉；出手用的位置照樣在 balls，來源在 src）
        rec.fire(me, (ax, ay), (ex, ey), pull_ms, text, seen, me, real_seen(seen, {str(n): b[3] for n, b in balls.items()}), True,
                 {"aim": "lucifer" if aim == "nearest" else "smart", "kind": pick["kind"], "target": pick["target"], "fallback": pick["fallback"],
                  "route": pick["route"], "aim_s": round(aim_s, 2), **({"press_ms": press_ms, "gauge_ms": gauge_ms} if gauge_ms else {}),
                  "turn_how": eyes.how, "src": {str(n): b[3] for n, b in balls.items()}, "ss": ss_done})
    dev.drag((ax, ay), (ex, ey), pull_ms, f"發射：{text}", **({"gauge": True} if gauge_ms else {}))   # 聚能那一發：越獄機 closed_loop 改走 gshot
    if rec:
        rec.fired()
    eyes.fired(me, balls.get(me))
    mem["shot_slot"], mem["shot_t"] = me, time.time()
    mem["shots"] = mem.get("shots", 0) + 1
    return True


def new_eyes(dev_name: str) -> Any:
    """這一場的 Eyes：ONNX消除法的日誌（訊息自己帶 [裝置]）寫進 bond.log（log 晚綁定：測試換掉 log 也收得到）。
    刷羈絆沒有跨裝置合併球位置：自己的 1P～4P／樣板（my_balls）記在 seen_t，一定蓋過記在 seen_t − 1 ms 的消除法。"""
    eyes = BE.Eyes(dev_name, D.GAME_RECTS[dev_name])
    eyes.log = lambda m: log(m)
    SSM.reset(dev_name)                   # SS 連續兩張確認的 hud 紀錄：每一場重來，上一場的不能拿來配對（2026-12-13）
    return eyes


def play_round(dev: Device, role: str, slots: List[int], expected_joiners: int = 0, my_name: str = "") -> Dict[str, Any]:
    """從目前畫面一路走到「打完回主選單」。回傳這一場的摘要。失敗丟 RoundFailed。"""
    mem: Dict[str, Any] = {"eyes": new_eyes(dev.name), "rec": shot_log.Recorder(dev, "bond", 4, log, images=False),
                           "account": my_name if role == "small" else "",      # 規約更新按「同意」時日誌寫是哪個帳號
                           "dev": dev.name}      # 底部分頁回主選單的點擊位置每台不同（S.home_tab／tab_bar）
    try:
        return _play_round(dev, role, slots, expected_joiners, my_name, mem)
    finally:
        FIGHTING.discard(dev.name)
        mem["rec"].close("過關" if mem.get("cleared") else "沒有打完")


def _play_round(dev: Device, role: str, slots: List[int], expected_joiners: int, my_name: str, mem: Dict[str, Any]) -> Dict[str, Any]:
    t_lobby: Optional[float] = None            # 第一次看到房間（或戰鬥）
    t_fight: Optional[float] = None            # 開打：一場的逾時從這裡算起，等人的時間不算
    t_wait0 = prev = time.time()
    last_key, same, unknown = None, 0, 0
    last_tap, same_tap = None, 0
    last_tap_t, looks_since_tap = 0.0, 0
    last_shot = 0.0
    if role == "main":
        mem["shop_home"] = True      # 使用者自己點進遊戲商店：只點底部「主選單」回來，繼續流程（S.shop_step）
    if role == "small":
        mem["quick_exit"] = True     # 果實選完、離開結算就算打完，不用等回到主選單（每個帳號省約 4 秒）
    while not STOP.is_set():
        c = cfg()
        if not t_fight and t_lobby and ROOM.get("started") == ROOM["id"]:
            t_fight = time.time()                  # 房主已經按開始：這台卡在讀取也算開打了
        if t_fight and role == "small":
            FIGHTING.add(dev.name)
        gap, prev = time.time() - prev, time.time()
        if c.get("paused") and not t_fight:        # 暫停的時間不算在等人裡（同 farm_coop），不然停 30 分鐘整輪會自己結束
            t_wait0 += gap
            if mem.get("lobby_t0"):
                mem["lobby_t0"] += gap
            if mem.get("go_t"):
                mem["go_t"] = (mem["go_t"][0], mem["go_t"][1] + gap)
        if t_fight and time.time() - t_fight > c["round_timeout_s"] + (CLEARED_EXTRA_S if mem.get("cleared") else 0):
            raise RoundFailed("開打後超過時間還沒打完")
        if not t_fight and time.time() - t_wait0 > WAIT_CAP_S:
            raise RoundFailed(f"等了 {WAIT_CAP_S // 60} 分鐘還沒{'開打' if t_lobby else '進到房間'}")
        t_cap = time.time()
        # 主手機是日常用機：截圖前後都要在遊戲裡才看這一張（別的 App 不截圖；別的 App 上的「購買」也不能被當成危險畫面停掉整輪）
        guard = role == "main" and getattr(dev, "guard_app", False)
        items = dev.look() if not guard or dev.in_game() else None
        if guard and (items is None or not dev.in_game()):
            if items is not None and dev.last_png and os.path.exists(dev.last_png):
                os.remove(dev.last_png)           # 截圖當下切走：可能拍到別的 App
                dev.last_png = ""
            mem["eyes"].away()
            away = mem.setdefault("away_t", t_cap)
            set_status(dev.name, screen=None, action=f"前景不是{D.GAME_APP}，等它回來（{MAIN_AWAY_S} 秒後這輪改成沒有主帳）")
            if time.time() - away > MAIN_AWAY_S:
                app = dev.front_app(reconnect=False)
                late = f"前景超過 {MAIN_AWAY_S} 秒都不是{D.GAME_APP}"
                if app and app != D.GAME_APP:      # 真的讀到別的 App 才算沒開遊戲；讀不到不算
                    raise MainAway(f"{not_in_game()}（{late}）")
                raise RoundFailed(f"{late}（或讀不到）")
            time.sleep(2)
            continue
        mem.pop("away_t", None)
        looks_since_tap += 1
        screen = S.classify(items)
        if screen == "info_popup":
            items = popup_ok_zoom(dev, items)
        if role == "small" and my_name:
            bad = check_name(mem, screen, items, my_name, dev.name)
            if bad:
                dev.keep("wrong_account")
                raise RoundFailed(f"登入的帳號不是 {my_name}（畫面是 {bad}）")
        if screen == "room_list" and role != "host":    # 加入者（小帳、主帳）都量；友情暗語的鎖：金色＝開，灰色＝沒開，找不到有暗語的房間
            pw = S.pw_box(items)
            rgb = dev.mean_rgb(pw["x"] + S.PW_LOCK_DX, pw["y"]) if pw else None
            mem["pw_lock_on"] = None if rgb is None else S.lock_is_on(rgb)
        if screen in ("lobby", "battle") and not t_lobby:
            t_lobby = time.time()
        if screen == "battle" and not t_fight:
            t_fight = time.time()
        rk = role_key(dev, role)
        if screen == "lobby":
            ln = S.lobby_names(items)        # 房間畫面有完整的 1P～4P 名字，比戰鬥中被截斷的隊伍列可靠
            if ln:
                with _team_lock:
                    team_for_room()
                    merge_lobby_names(ln)
        if screen != "battle":
            mem["eyes"].away()          # 離開戰鬥畫面：輪次和位置重新看
        if screen == "battle":
            eyes = mem["eyes"]
            strip = None
            try:
                strip = deck_slot(dev.last_png, dev.name) if dev.last_png else None
            except Exception:
                pass
            eyes.see(dev.last_png, items, t_cap, strip)
            share_balls(dev.name, eyes)
            if eyes.err and not mem.get("eyes_logged"):
                mem["eyes_logged"] = True
                log(f"[{dev.name}] 看盤失敗，這張不知道輪到誰：{eyes.err}")
            # 連續兩張都輪到別人才算換人：只看到一張可能是認錯，不能就解除重拉的保護（2026-12-01 審查）
            other = eyes.slot if eyes.slot and eyes.n >= 2 and eyes.slot not in (mem.get("my_slots") or [eyes.slot]) else None
            if other:
                mem["shot_slot"] = None      # 確定輪到別人：再輪到自己就是新的回合
            mem["rec"].observe({}, other)
            mem["battled"] = True
            bar = S.team_bar(items, TEAM_NAME_Y[dev.name])
            if bar["thinking"]:
                mem["last_thinking"] = bar["thinking"]
                mem["think_id"] = eyes.turn_id       # 這一回合看過「思考中」：是別人的回合
            mem["luc_n"] = mem.get("luc_n", 0) + 1
            luc_now = dev.lucifer_slots() if (mem["luc_n"] <= 6 or mem["luc_n"] % 5 == 0) else []
            with _team_lock:
                team_for_room()
                if bar["thinking"]:
                    TEAM["excl"].setdefault(rk, set()).add(bar["thinking"])
                rn = role_names()
                def _known(t: str) -> bool:
                    return any(v for v in S.match_roles({1: t}, rn).values())
                for k, v in bar["names"].items():
                    old = TEAM["names"].get(k)
                    if old is None or (not _known(old) and _known(v)):   # 讀錯的名字會被認得的名字取代
                        TEAM["names"][k] = v
                TEAM["lucifers"] |= set(luc_now)
                fix_players(rn, rk)
                roles = S.deduce_slots(TEAM["names"], rn, players=ROOM["players"], excl=TEAM["excl"])
                luc = sorted(TEAM["lucifers"])
                ex = set(TEAM["excl"].get(rk, set()))
            mine = roles.get(rk, [])
            slots = room_slots(role)
            fallback = False
            mem["slots_guess"] = eyes.slot not in mine      # 輪到的這顆是不是自己的還是用猜的（下面的候選、設定槽位補上的都算猜）
            if not mine:
                # 還推不出來：先用候選位置（別人確定的、自己看過「思考中」的都排除）。
                # 猜錯也沒關係：不是自己的回合時拉彈弓不會射出去。
                others = {k for r, v in roles.items() if r != rk for k in v}
                mine = [k for k in range(1, 5) if k not in others and k not in ex]
                # 候選不只一個、而且設定的槽位都在候選裡：用設定的（房主、主帳的位置固定；小帳兩台時沒有固定位置）
                # 2026-11-05 21:51 主帳讀不到自己的名字，在 3P／4P 之間換來換去，從錯的球拉彈弓。
                if len(mine) > len(slots) and slots and set(slots) <= set(mine):
                    mine = sorted(slots)
                    fallback = True
            # 房主有 2 格但只認出 1 格：設定的槽位包含它、沒被別人占走、自己也沒看過它「思考中」，就用設定的
            others_known = {k for r, v in roles.items() if r != rk for k in v}
            if slots and set(mine) < set(slots) and not (set(slots) & (others_known | ex)):
                mine = sorted(slots)
                fallback = True
            if mine != mem.get("my_slots") or luc != mem.get("lucifers"):
                log(f"[{dev.name}] 隊伍 {dict(sorted(TEAM['names'].items()))}；路西法 {luc}P；我是 {mine}P"
                    + ("（用設定槽位）" if fallback else ""))
            mem["my_slots"], mem["lucifers"] = mine, luc
        if mem.get("battled") and mem.get("cleared") and screen in ("fruit", "fruit_confirm", "fruit_replaced", "fruit_popup", "result"):
            mem["finished"] = True          # 有戰鬥、看到 STAGE CLEAR、進到結算，才算打完
        if screen in ("lobby", "battle") and not mem.get("kept_" + screen) and len(ACTIVE_SMALLS) >= 2:
            mem["kept_" + screen] = True
            dev.keep(screen + "4p")   # 4 人房的房間畫面、戰鬥隊伍列：存下來補測試資料（2026-11-06 第一次四台）
        if screen in ("menu_other", "unknown") and mem.get("kept_screen") != screen:
            dev.keep(screen)        # 每段連續出現只存第一張，之後補規則用（以前每看一次都存）
        mem["kept_screen"] = screen if screen in ("menu_other", "unknown") else None
        if screen != "menu_other":
            mem["menu_other_n"] = 0
        if screen not in ("fruit", "fruit_confirm"):
            mem.pop("fruit_el_tapped", None)
        if c.get("paused") and not mem.get("battled") and (screen == "home" or mem.get("shop_home") and screen == "danger" and S.shop_shell(items)):
            mem["seen_home"] = True          # 已經在遊戲裡：按繼續之後的過場不是開場動畫，不可以點中央
            set_status(dev.name, screen=screen, action="暫停中（停在主選單）" if screen == "home" else "暫停中（主手機在商店，不動它）")
            time.sleep(2)
            continue
        if role == "small" and not mem.get("counted_room") and (
                screen == "lobby" or (mem.get("sortie_tapped") and screen in ("loading", "blank"))):
            mem["counted_room"] = True      # 按出擊後已經離開選擇隊伍、正在進房（或已在房間）
            with _team_lock:
                if not any(rid == ROOM["id"] for rid in ROOM["entered"].values()):
                    ROOM["first_t"] = time.time()
                ROOM["entered"][dev.name] = ROOM["id"]
                ROOM["last_t"] = time.time() - (MAIN_JOIN_DELAY_S if screen == "lobby" else 0)
        if role == "main":
            mem["hold_join"] = main_should_wait()
            note_main_joined(mem, screen)
            if mem.get("cleared"):
                ROOM["main_ok"] = ROOM["main_used"]      # 主帳這一間打到過關了
            if main_join_late(mem, screen):
                dev.keep("main_late")
                raise RoundFailed(f"輪到主帳進房後 {MAIN_JOIN_S} 秒還沒進這一間")
        if role == "host":
            if screen == "lobby":
                mem.setdefault("lobby_t0", time.time())
                # 主帳真的進過這一間才看名字：沒來的時候名字讀錯會白等 HOST_WAIT_S
                mem["main_ghost"] = NO_MAIN.is_set() and ROOM["main_used"] == ROOM["id"] and main_in_lobby(items)
            expected_joiners = host_expected(mem)
        if role == "host":
            act = S.host_step(screen, items, mem, expected_joiners)
        else:
            act = S.joiner_step(screen, items, mem)
        set_status(dev.name, screen=screen, action=act.get("why"), role=role)

        key = (screen, "".join(sorted(S.norm(i["text"]) for i in items if i["y"] > 0.15))[:200])
        same = same + 1 if key == last_key else 0
        last_key = key
        unknown = unknown + 1 if screen == "unknown" else 0
        if unknown >= 15:
            dev.keep("unknown")
            raise RoundFailed("連續 15 次認不出畫面")
        if same >= 40 and screen not in ("lobby", "battle", "room_list"):
            dev.keep("stuck")
            raise RoundFailed(f"畫面卡住（{screen}）")

        kind = act["kind"]
        if kind == "stop":
            dev.keep("stop")
            # 小帳的一般問題（鎖、按鈕沒反應…）只算這個帳號失敗，換下一個；主帳的一般問題只退出主帳（main_loop）；
            # 危險畫面或房主出問題才全部停
            if role == "host" or act.get("fatal"):
                STOP.set()
            raise RoundFailed(act["why"])
        if kind == "done":
            return {"shots": mem.get("shots", 0), "secs": round(time.time() - (t_lobby or t_wait0)),
                    "name_ok": bool(mem.get("name_ok")), "started": t_lobby or t_wait0}
        if kind == "tap":
            tk = (screen, round(act["x"], 2), round(act["y"], 2), act["why"])
            # 同一個動作剛點過：不管畫面字有沒有變（過場中常常會變），都先等，避免連點出擊／開始／體力罐
            if tk == last_tap and time.time() - last_tap_t < TAP_RETRY_S and looks_since_tap < 3:
                time.sleep(0.3)
                continue
            same_tap = same_tap + 1 if (tk == last_tap and same > 0) else 0
            last_tap = tk
            if same_tap >= 5 and not act["why"].startswith(("開場動畫", "募集名單")):   # AGENTS：同一點連點 5 次沒進展就停（開場動畫除外，由「認不出」上限管）
                dev.keep("same_tap")
                raise RoundFailed(f"同一個位置點了 5 次畫面都沒變（{act['why']}）")
            dev.tap(act["x"], act["y"], act["why"])
            last_tap_t, looks_since_tap = time.time(), 0
            if role == "small" and screen == "team_select":
                mem["sortie_tapped"] = True      # 下一張畫面離開選擇隊伍才算數（房間滿了會跳彈窗，不算）
            if role == "host" and screen == "team_select" and "出擊開房" in act["why"]:
                new_room()
            if role == "host" and screen == "lobby" and "到齊，開始" in act["why"]:
                ROOM["started"] = ROOM["id"]
                ROOM["players"] = mem.get("joined_count", 0) + 1   # 房主＋加入的人；決定房主 1 格還是 2 格
                log(f"[{dev.name}] 這一間 {ROOM['players']} 人開始（房間 #{ROOM['id']}）")
            time.sleep(TAP_SETTLE_FAST_S if getattr(dev, "cheap_look", False) else TAP_SETTLE_S)
        elif kind == "drag":
            dev.drag((act["x"], act["y"]), (act["x2"], act["y2"]), act.get("ms", 600), act["why"])
            last_tap, looks_since_tap = None, 0
            time.sleep(TAP_SETTLE_S)
        elif kind == "shoot":
            if time.time() - last_shot >= SHOT_GAP_S and shoot(dev, items, mem, slots):
                last_shot = time.time()
            # 戰鬥中不睡，盡快再看
        else:
            # 等待／連線中：每看一張本來就要約 1 秒（截圖＋文字辨識）。越獄機縮短（2026-11-28），iphone-use 裝置維持（發燙）
            time.sleep(0.3 if getattr(dev, "cheap_look", False) else 1.0)
    raise RoundFailed("已停止")


# ---------- 各角色的迴圈 ----------
def guarded(fn):
    """任何未預期的錯誤都要讓整輪停下（不然其他裝置會繼續跑）。"""
    def run(dev: Device, *a: Any) -> None:
        try:
            fn(dev, *a)
        except Exception as e:
            log(f"[{dev.name}] 未預期的錯誤，全部停止：\n{traceback.format_exc()}")
            R.note_crash(dev.name, e)
            try:
                dev.keep("error")
            except Exception:
                pass
            STOP.set()
    return run


FRUIT_TOLD: set = set()       # 已經寫過日誌的「英雄果實還沒選完」帳號


def fruit_pending(path: str) -> bool:
    """刷神殿停在果實頁的帳號（fruit_pending_status.json）：一登入就會跳出果實頁，刷羈絆會照「依照原樣」按掉，掉到的果實就沒了，所以跳過。
    標記檔讀不出來時每個帳號都跳過。只由刷神殿走完流程、或使用者用 ms.screens.fruit --clear 清掉。"""
    rec = FR.pending_get(path)
    if rec and path not in FRUIT_TOLD:
        FRUIT_TOLD.add(path)
        log(f"跳過 {path}：英雄果實還沒選完（{rec.get('why')}）。先用刷神殿接著選完，或自己在遊戲裡選好之後執行 python3 -m ms.screens.fruit --clear \"{path}\"")
        if rec.get("unreadable"):          # 每個帳號都不刷：要寫進最後一行（指揮艙看得到）。一般的跳過不算停止，只寫日誌
            R.note_end("刷羈絆", "英雄果實標記檔讀不出來，全部先不刷")
    return bool(rec)


def claimable(group: Any, limit: int) -> List[Dict[str, Any]]:
    """現在還可以領的帳號，照刷的順序（呼叫時要拿著 _claim_lock）。"""
    todo = [r for r in accounts_todo(group) if not fruit_pending(r["path"])]
    if limit > 0:
        # 名額固定給清單最前面的帳號（已經開始的優先），第二台從尾端拿也不會超出這幾個
        keep = [r for r in todo if r["path"] in STARTED]
        keep += [r for r in todo if r["path"] not in STARTED and r["path"] not in CLAIMED][:max(0, limit - len(STARTED))]
        todo = sorted(keep, key=lambda r: todo.index(r))
    return [r for r in todo if r["path"] not in CLAIMED and r["path"] not in R.NO_RECLAIM and TRIED.get(r["path"], 0) < 2]


def accounts_left() -> int:
    """還有幾個帳號可以領（房主決定要不要等另一台小帳用）。"""
    c = cfg()
    with _claim_lock:
        return len(claimable(groups_of(c), int(c.get("round_limit") or 0)))


def claim_account(group: Any, dev_name: str, limit: int = 0) -> Optional[Dict[str, Any]]:
    """兩台小帳共用一份待刷清單：拿到的帳號先登記，另一台就不會選到同一個。
    每個帳號這次最多試 2 次；沒失敗過的先跑，失敗過的排最後再試一次。
    limit > 0：這一輪只拿前 limit 個帳號（兩台合計；失敗重試的不另外算）。"""
    with _claim_lock:
        pending = claimable(group, limit)
        if dev_name != cfg()["small_devices"][0]:
            # 第二台從尾端拿：相鄰帳號名字很像（3-01／3-02），同一間房會分不出誰是誰。
            # 只在同一層裡反過來：群組帳號（A 系列）全部拿完才輪到另加的 B 系列
            # （2026-11-21 22:57 整串反過來，iPhone 7 一開始就刷 B37，A、B 混著刷；使用者要 A 先刷完）
            groups = groups_of(cfg())
            tier = lambda r: 0 if r["path"].split("/")[0] in groups else 1
            pending = sorted(pending, key=lambda r: (tier(r), -pending.index(r)))
        fresh = [r for r in pending if r["path"] not in TRIED]
        # 帳號鎖：別的腳本（例如訓練冒險、簽到）正在用的帳號跳過，拿到鎖的才算認領（2026-11-23）
        dl = D.devlock()
        BUSY_LEFT[dev_name] = 0
        pick = None
        for r in fresh + [r for r in pending if r["path"] in TRIED]:
            if dl.lock_account(r["path"], "刷羈絆", dev_name):
                pick = r
                break
            BUSY_LEFT[dev_name] += 1
        if pick:
            CLAIMED.add(pick["path"])
            STARTED.add(pick["path"])
            if TRIED.get(pick["path"]):
                log(f"[{dev_name}] 重試失敗過的帳號：{pick['path']}")
        return pick


def release_account(path: str, failed: bool) -> None:
    with _claim_lock:
        CLAIMED.discard(path)
        if failed:
            TRIED[path] = TRIED.get(path, 0) + 1


@guarded
def small_loop(dev: Device, slots: List[int], once: bool) -> None:
    phone = dev.m                 # 這台的 msctl.Phone（切換帳號、存回、關遊戲）
    import msctl
    group = groups_of(cfg())
    limit = int(cfg().get("round_limit") or 0)
    fails_in_row = 0
    just_saved = False
    busy_waited = 0
    halted = False
    SMALLS_ON.add(dev.name)
    try:
        while not STOP.is_set():
            while cfg().get("paused") and not STOP.is_set():
                set_status(dev.name, action="暫停中（換帳號前）")
                time.sleep(2)
            if STOP.is_set():
                break
            rec = claim_account(group, dev.name, limit)
            if not rec and BUSY_LEFT.get(dev.name) and not STOP.is_set() and busy_waited < 9:
                busy_waited += 1                # 最多等約 3 分鐘（一個簽到帳號）；房主開著房間，不能一直等
                busy = sorted({o.get("task") or "?" for o in D.devlock().accounts_in_use() if o.get("task") != "刷羈絆"})
                log(f"[{dev.name}] 剩下的 {BUSY_LEFT[dev.name]} 個帳號正被{'、'.join(busy) or '別的腳本'}使用，20 秒後再看")
                for _ in range(20):
                    set_status(dev.name, action=f"等 {BUSY_LEFT[dev.name]} 個帳號（被{'、'.join(busy) or '別的腳本'}使用）")
                    if STOP.is_set():
                        break
                    time.sleep(1)
                continue
            if not rec:
                held = cooling_down(group)
                log(f"[{dev.name}] {'、'.join(group)} 沒有剩下要刷的帳號了" + (f"（這一輪上限 {limit} 個）" if limit else "")
                    + (f"；另有 {BUSY_LEFT[dev.name]} 個正被別的腳本使用，這輪先不等" if BUSY_LEFT.get(dev.name) else "")
                    + (f"；另有 {len(held)} 個 4 小時內剛刷過，最早 {min(held)} 後才能再刷" if held else ""))
                break
            busy_waited = 0
            try:
                with _team_lock:
                    TEAM["small_names"][dev.name] = rec.get("name") or ""
                    ACTIVE_SMALLS.add(dev.name)
                log(f"[{dev.name}] ===== 帳號 {rec['path']}（{rec.get('name')} / {rec.get('id')}）=====")
                set_status(dev.name, account=rec["path"])
                try:
                    phone.switch(rec["path"], save_current=not just_saved, if_changed="stop")
                    just_saved = False
                    orb_ledger.begin(dev, rec["path"])
                    time.sleep(4)   # 太早看會看到 iOS 主畫面，開場動畫的「點中央」會點到別的 App
                    r = play_round(dev, "small", slots, my_name=rec.get("name") or "")
                    if not r.pop("name_ok", False):
                        raise RoundFailed("沒有核對到遊戲裡登入的暱稱，不存回")
                except msctl.PhoneSaveChanged as e:
                    if e.stale:                        # 只是這台的是舊存檔：跳過，不歸還認領（這一輪不會再領到），換下一個帳號
                        R.note_skip(dev.name, rec["path"], e, log)
                        with _claim_lock:
                            STARTED.discard(rec["path"])       # 沒打，不佔這一輪的名額（round_limit）
                        continue
                    # 手機上的存檔沒有覆蓋、沒開打：帳本不寫、遊戲和帳號記錄不動、不換下一個帳號，這台停止
                    release_account(rec["path"], failed=False)
                    R.note_untouched(dev.name, e, log)
                    set_status(dev.name, action=f"停止：{e.short}")
                    halted = True
                    break
                except RoundFailed as e:
                    release_account(rec["path"], failed=True)
                    fails_in_row += 1
                    log(f"[{dev.name}] 失敗：{e}（不存回、不記為完成）")
                    if not (STOP.is_set() and str(e) == "已停止"):      # 按停止不是失敗（同 ms/core/runner.py）
                        ledger_mark(rec, "failed", reason=str(e))
                    phone.kill_game()
                    R.mark_left(dev.name, phone, rec["path"], log)     # RoundFailed 一定是換進這個帳號之後才有
                    if os.path.exists(phone.state):
                        os.remove(phone.state)
                    if fails_in_row >= 3:
                        log(f"[{dev.name}] 連續 3 個帳號失敗，全部停止")
                        STOP.set()
                    if STOP.is_set() or once:
                        break
                    continue
                finally:
                    orb_ledger.end(dev)
                    with _team_lock:
                        ACTIVE_SMALLS.discard(dev.name)
                try:
                    phone.saveback(rec["path"])        # 內含雜湊驗證，失敗會丟例外
                except Exception as e:                 # 帳號記錄留著、不記離開紀錄：下次換帳號會被擋下來，進度不會被蓋掉
                    err = R.save_failed(dev.name, phone, rec["path"], e, log)
                    release_account(rec["path"], failed=True)
                    raise err from e
                just_saved = True
                fails_in_row = 0
                started = r.pop("started", 0.0)
                with _team_lock:
                    rid = ROOM["entered"].get(dev.name)
                    main_in = rid in ROOM["main_rooms"]
                if MAIN_ACTIVE.is_set() and not main_in:
                    # 房主等太久先開始、主帳沒進到這一間（2026-11-18 00:06 房間 #5：A06、A28 打完卻沒有和主帳的羈絆）。
                    # 存檔照樣存回（打過的進度是真的），但不記為完成，排到最後重刷。
                    why = "主帳沒有進這一間房，羈絆沒算到"
                    ledger_mark(rec, "failed", at=started, reason=why)
                    release_account(rec["path"], failed=True)
                    log(f"[{dev.name}] 打完但{why}：存回、不記為完成，稍後重刷 {rec['path']}")
                    R.sync_safe(dev, rec["path"], phone, msctl.sync_after_saveback, log)
                    if once:
                        break
                    continue
                # 有沒有和主帳刷到：主帳要進了這一間，而且不是沒過關就中途退出（main_bad；寧可晚點多刷一場）；
                # 半自動的主帳是使用者自己操作，照舊當作有
                ledger_mark(rec, "done", at=started, with_main=main_in and rid not in ROOM.get("main_bad", ())
                            or not (MAIN_ACTIVE.is_set() or NO_MAIN.is_set()), **r)
                release_account(rec["path"], failed=False)
                log(f"[{dev.name}] 完成 {rec['path']}：{r}")
                # 每一台小帳都放同一批帳號：存檔同步過去（沒接上的記著，下次開始時補），避免下次用到舊存檔
                R.sync_safe(dev, rec["path"], phone, msctl.sync_after_saveback, log)
                if once:
                    break
            finally:
                D.devlock().unlock_account(rec["path"])   # 存回＋同步完（或失敗關遊戲）才放帳號鎖：同步途中別的腳本不能換進這個帳號
    finally:
        SMALLS_ON.discard(dev.name)
        with _claim_lock:
            SMALLS_ALIVE[0] -= 1
            last = SMALLS_ALIVE[0] <= 0
        if last:
            FINISHED.set()
            STOP.set()   # 最後一台小帳跑完，整輪結束（先跑完的那台不能把另一台正在打的一場停掉）
        else:
            log(f"[{dev.name}] 這台停下來了" if STOP.is_set() else
                f"[{dev.name}] {'這台停止（手機上的存檔沒有覆蓋）' if halted else '這台沒有帳號了'}，等另一台小帳打完")


@guarded
def host_loop(dev: Device, slots: List[int], expected_joiners: int) -> None:
    while not STOP.is_set():
        try:
            r = play_round(dev, "host", slots, expected_joiners, my_name=cfg()["names"]["ipad"])
            log(f"[{dev.name}] 房主一場完成：{r}")
        except RoundFailed as e:
            if FINISHED.is_set():
                log(f"[{dev.name}] 收工：小帳的帳號都刷完了")
                break
            log(f"[{dev.name}] 房主失敗：{e}")
            if not STOP.is_set():
                STOP.set()
    close_host_room(dev)


def close_host_room(dev: Device) -> None:
    """整輪結束時房主常停在剛開的房間（玩家受理中）：按「取消」收掉，下次開始才不會有舊房間（2026-11-06 每次都要手動清）。
    剛按完「出擊開房」還在讀取：等房間出現再按，最多看 CLOSE_ROOM_S 秒；「取消」只點一次。"""
    try:
        t0 = time.time()
        while time.time() - t0 < CLOSE_ROOM_S:
            items = dev.look()
            screen = S.classify(items)
            b = S.find(items, "取消") if screen == "lobby" else None
            if b:
                dev.tap(b["x"], b["y"], "收工：取消房主開著的房間")
                return
            if screen not in ("lobby", "loading", "blank", "unknown", "team_select"):
                return
            time.sleep(1)
    except Exception as e:
        log(f"[{dev.name}] 收掉房間失敗：{e}")


CLOSED: set = set()        # 中途退出、已經釋放的裝置


def main_out(dev: Device, why: str, keep_link: bool = False) -> None:
    """主帳中途用不了：只退出主帳，釋放主手機；房主和小帳繼續（2026-12-22 使用者：沒有主帳也要能運作）。
    已經開打的那一間，槽位照樣算有主帳（main_here）；帳本要主帳打到過關才算和主帳刷到（main_bad）。下一間起照沒有主帳算。"""
    with _team_lock:
        if ROOM.get("main_ok") != ROOM["main_used"]:
            ROOM.setdefault("main_bad", set()).add(ROOM["main_used"])
        if ROOM.get("started") != ROOM["id"]:
            ROOM["main_rooms"].discard(ROOM["id"])      # 只到房間、還沒開打：這一間不算有主帳
    no_main(f"主帳退出（{why}）")
    MAIN_ACTIVE.clear()                 # 在 NO_MAIN 之後：小帳判斷「主帳沒進房」時兩個不會同時都沒有
    CLOSED.add(dev.name)
    dev.keep_link = keep_link           # 只是切到別的 App：還能操作就把連接留著
    dev.quit_why = why                  # 收線時官方暫停，不留下一直要密碼的背景重試（ms_pilot client.settle）
    try:
        dev.close()
    except Exception as e:
        log(f"[{dev.name}] 釋放失敗：{e}")
    finally:
        D.devlock().release_device(dev.name)


def main_loop(dev: Device, slots: List[int]) -> None:
    """主帳：一般失敗（卡住、斷線、切到別的 App）只退出主帳；危險畫面（fatal）_play_round 已經設了 STOP，全部停。"""
    MAIN_ACTIVE.set()
    while not STOP.is_set():
        try:
            r = play_round(dev, "main", slots, my_name=cfg()["names"]["main16pm"])
            log(f"[{dev.name}] 主帳一場完成：{r}")
        except Exception as e:
            if FINISHED.is_set():
                log(f"[{dev.name}] 收工：小帳的帳號都刷完了")
            elif STOP.is_set():
                log(f"[{dev.name}] 主帳停止：{e}")
            else:
                if not isinstance(e, RoundFailed):
                    log(f"[{dev.name}] 主帳未預期的錯誤：\n{traceback.format_exc()}")
                    try:
                        dev.keep("error")
                    except Exception:
                        pass
                main_out(dev, str(e), keep_link=isinstance(e, MainAway) and keep_main_link())
            break


def small_reachable(name: str) -> bool:
    """小帳手機有接上（USB 看得到、SSH 通）才用；另一台沒接時照原本 3 人房跑。"""
    import msctl
    p = msctl.PHONES.get(name)
    if not p:
        return False
    ids = subprocess.run(["idevice_id", "-l"], capture_output=True, text=True).stdout.split()
    if p["udid"] not in ids:
        log(f"{name} 沒有接上 USB，這次不用它")
        return False
    r = subprocess.run(["ssh", "-o", "ConnectTimeout=5", "-o", "BatchMode=yes", name, "echo ok"],
                       capture_output=True, text=True)
    if r.stdout.strip() != "ok":
        log(f"{name} SSH 連不上（iproxy 有開嗎？），這次不用它")
        return False
    return True


def watch_pause() -> None:
    """暫停滿 PAUSE_MAX_S 沒按繼續就停止。照時鐘算（Mac 睡著的時間也算）；設定檔讀不到不算按了繼續。
    暫停只擋主選單和換帳號前，已經進房的那場照打；滿 30 分鐘時剛好有小帳在打，就等它打完（最多再等 PAUSE_FIGHT_S）。
    狀態檔頂層 pause_until＝幾點會自動停止，給指揮艙顯示。停止時也寫停止檔：指揮艙才知道還在收尾，這時按開始不會說「開始了」。"""
    since = 0.0

    def show(until: Optional[float]) -> None:
        with _log_lock:
            STATE["pause_until"] = until
            save_json(STATUS, STATE)
    show(None)
    while not STOP.is_set():
        c = load_json(CONFIG, None)
        if isinstance(c, dict):
            if not c.get("paused"):
                if since:
                    since = 0.0
                    show(None)
            elif not since:
                since = time.time()
                show(since + PAUSE_MAX_S)
        over = time.time() - since - PAUSE_MAX_S if since else -1.0
        if over >= 0 and (not FIGHTING or over >= PAUSE_FIGHT_S):
            log(f"暫停滿 {PAUSE_MAX_S // 60} 分鐘沒有按繼續：停止刷羈絆，關掉小帳手機的遊戲")
            R.note_end("刷羈絆", PAUSE_END)
            PAUSED_OUT.set()
            STOP.set()
            open(STOPFILE, "w").close()
            return
        time.sleep(1)


def close_small_games(smalls: List[Device]) -> None:
    """暫停太久而停止：小帳手機的遊戲都關掉（只關遊戲，不存回、不動存檔和帳號記錄；小帳迴圈該存的、該記的都做完了）。
    兩台一起關，最多等 CLOSE_GAME_S（SSH 卡住時不能一直不收尾）。要在釋放這台的裝置鎖之前做，不然會關到別的腳本剛開的遊戲。"""
    done: Dict[str, str] = {}

    def close(d: Device) -> None:
        try:
            d.m.close_game()
            done[d.name] = ""
        except Exception as e:
            done[d.name] = str(e) or type(e).__name__
    ts = [threading.Thread(target=close, args=(d,), daemon=True) for d in smalls]
    for t in ts:
        t.start()
    end = time.time() + CLOSE_GAME_S
    for t in ts:
        t.join(max(0.0, end - time.time()))
    for d in smalls:
        why = done.get(d.name, f"{CLOSE_GAME_S} 秒沒有回應")
        log(f"[{d.name}] 遊戲已關閉" if not why else f"[{d.name}] 遊戲關不掉：{why}")
        if why:
            R.note_end(d.name, "暫停太久自動停止時，遊戲關不掉，請手動關")


def check_args(args: List[str]) -> None:
    CLI.check(args, (), ("--once", "--no-cool"))


def open_main(ipad: Any = None) -> Optional[Device]:
    """全自動時開主手機；這次用不了（沒接上、被佔用、要解鎖、遊戲不在前景）就回 None，這輪沒有主帳，房主＋小帳照樣跑
    （2026-12-22 使用者：沒有主帳號也要能運作）。遊戲要先在主手機前景：它是日常用機，認不出的畫面會被當成開場動畫去點中央。"""
    dev = None
    poke = [time.time()]
    try:
        def say(text: str) -> None:
            if ipad and time.time() - poke[0] >= IPAD_POKE_S:
                poke[0] = time.time()
                try:
                    ipad.front_app(reconnect=False)        # 只讀，不截圖、不重連；真的不能用，開打時房主那條會停
                except Exception as e:
                    log(f"[ipad] 等主手機時讀不到狀態：{e}")
            if STOP.is_set():
                raise D.MainNotReady("已停止")
            set_status("main16pm", role="main", control="auto", screen=None, action=text)
        dev = open_device("main16pm", log, "刷羈絆", optional=True, say=say)
        if hasattr(dev, "c"):
            dev.c.no_wake = True                  # 只有開始時可以重連一次；之後斷線或被使用者關閉就退出主帳，不再叫醒（會要密碼）
        app = ""
        for n in range(3):                        # 剛連上可能第一次讀不到；不重連（wait_main 已經連過一次）
            if n:
                time.sleep(2)
            app = dev.front_app(reconnect=False)
            if app:
                break
        if app == D.GAME_APP:
            dev.guard_app = True                  # 日常用機：點擊、拉弓、截圖前先看前景是不是怪物彈珠
            return dev
        why = not_in_game() if app else "讀不到主手機前景是哪個 App"
        dev.keep_link = bool(app) and keep_main_link()      # 能操作、只是沒開遊戲：沒有在背景重試，可以把連接留著（預設不留）
    except (D.MainNotReady, D.devlock().Busy) as e:
        why = str(e)
    except Exception as e:
        why = f"主手機開不起來（{type(e).__name__}: {e}）"
    if dev:
        dev.quit_why = why                        # 收線時官方暫停，不留下在背景重試的服務（ms_pilot client.settle）
        try:
            dev.close()
        except Exception as e:
            log(f"[main16pm] 釋放失敗：{e}")
        finally:
            D.devlock().release_device("main16pm")
    no_main(why)
    return None


def no_main(why: str) -> None:
    """這輪（從現在起）沒有主帳：日誌、狀態檔寫原因。"""
    NO_MAIN.set()
    log(f"[main16pm] {why}：這輪沒有主帳，房主和小帳照樣刷；完成的帳號下次有主帳時會再刷一次")
    with _log_lock:
        STATE["with_main"] = False
    set_status("main16pm", role="main", control="auto", screen=None, action=f"這輪沒有主帳：{why}")


def rename_running() -> bool:
    """改暱稱（rename_accounts.py）真的在跑嗎。pgrep 只縮小範圍，再看 ps 的整行命令列：開頭要是 Python 本身、腳本緊接在後面
    （zsh -c、grep、編輯器、check_nav.py … rename_accounts.py 都不算；寫法同 web_console.script_pattern）。"""
    pids = subprocess.run(["pgrep", "-f", r"rename_accounts\.py"], capture_output=True, text=True).stdout.split()
    if not pids:
        return False
    out = subprocess.run(["ps", "-ww", "-o", "pid=,args=", "-p", ",".join(pids)], capture_output=True, text=True, errors="replace").stdout
    pat = r"\s*\d+ [^ ]*[Pp]ython[0-9.]*( -[BEIOPRSsuv]+)* (" + re.escape(HERE) + r"/|[^ ]*/)?rename_accounts\.py( .*)?"
    return any(re.fullmatch(pat, ln) for ln in out.splitlines())


def main() -> None:
    check_args(sys.argv[1:])
    once = "--once" in sys.argv
    if "--no-cool" in sys.argv:
        COOL_HOURS[0] = 0.0
    # 2026-11-23 起各腳本可以同時跑在不同裝置上（裝置鎖、帳號鎖），只有改暱稱要獨佔
    if rename_running():
        log("改暱稱正在跑（會改帳號資料夾），刷羈絆這次不啟動")
        R.note_end("刷羈絆", "改暱稱正在跑，沒有啟動")
        log(R.end_line("刷羈絆結束"))
        return
    c = cfg()
    auto = c["mode"] == "auto"
    began = time.time()
    log(f"===== 刷羈絆開始：{'全自動' if auto else '半自動'}，帳號群組 {'、'.join(groups_of(c))}{'，這一輪最多 ' + str(c['round_limit']) + ' 個' if c.get('round_limit') else ''}{'，不自動放 SS' if SSMODE.from_config(c) == 'off' else ('，SS 等 2 段' if SSMODE.from_config(c) == 'stage2' else '')} =====")
    if not COOL_HOURS[0]:
        log("這一輪跳過「4 小時內刷過就不刷」（今天刷過的照樣不重刷）")
    signal.signal(signal.SIGTERM, lambda *_: STOP.set())
    if os.path.exists(STOPFILE):
        if os.path.getmtime(STOPFILE) >= T_START - 1:      # 啟動之後才按的停止：尊重，什麼裝置都不開
            log("剛按了停止，這次不開始")
            log(R.end_line("刷羈絆結束"))
            return
        os.remove(STOPFILE)
    def watch_stopfile() -> None:
        while not STOP.is_set():
            if os.path.exists(STOPFILE) and not STOP.is_set():
                log("收到停止")
                STOP.set()
            time.sleep(1)
    threading.Thread(target=watch_stopfile, daemon=True).start()

    t_begin = time.time()

    def watchdog() -> None:   # 300 秒沒有任何日誌就停止（避免卡住的呼叫一直佔著手機）
        while not STOP.is_set():
            time.sleep(10)
            last = max(t_begin, os.path.getmtime(STATUS) if os.path.exists(STATUS) else 0)
            # 從這一輪開始算：狀態檔還是上一輪的時間不算（11-23 20:59 開始 10 秒就被判定 300 秒沒進度）
            if time.time() - last > 300 and not STATE.get("pause_until"):   # 每看一次畫面都會更新狀態檔；暫停中由 watch_pause 管（Mac 睡醒時不要搶先停）
                log("300 秒沒有進度，停止")
                STOP.set()
    threading.Thread(target=watchdog, daemon=True).start()
    threading.Thread(target=watch_pause, daemon=True).start()

    devs: Dict[str, Device] = {}
    threads: List[threading.Thread] = []
    try:
        roles = {name: d for name, d in c["devices"].items()}
        smalls = [n for n in c["small_devices"] if small_reachable(n)] if auto else ["iphone8"]
        if not smalls:
            raise RuntimeError("沒有接得上的小帳手機")
        log(f"小帳手機：{'、'.join(smalls)}")
        import msctl
        n_sync = msctl.sync_pending(log_fn=log)
        if n_sync:
            log(f"補同步了 {n_sync} 個之前沒同步的存檔")
        for n in list(smalls):
            try:
                devs[n] = open_device(n, log, "刷羈絆")
                set_status(n, role=roles[n]["role"], control="auto")
            except D.devlock().Busy as e:
                log(f"[{n}] {e}，這次不用這台")
                smalls.remove(n)
        if not smalls:
            raise RuntimeError("小帳手機都被別的腳本使用中")
        if auto:
            try:
                devs["ipad"] = open_device("ipad", log, "刷羈絆")
            except D.devlock().Busy as e:
                raise RuntimeError(f"{e}，刷羈絆需要這台（房主）")
            D.guard_device(devs["ipad"])   # iPad：點擊、拉弓前先查前景是不是怪物彈珠（主手機在 open_main 打開）
            set_status("ipad", role=roles["ipad"]["role"], control="auto")
            main_dev = open_main(devs["ipad"])         # 主帳可有可無，最後才開（等它的時候別台都準備好了）
            if main_dev:
                devs["main16pm"] = main_dev
                set_status("main16pm", role=roles["main16pm"]["role"], control="auto")
                with _log_lock:
                    STATE["with_main"] = True      # 指揮艙看 bond_status.json 頂層這個欄位；沒有主帳見 no_main
                    save_json(STATUS, STATE)
            n_party = len(smalls) + (2 if main_dev else 1)
            log(f"這一輪：iPad 開房、小帳 {'、'.join(smalls)}、{'有主帳' if main_dev else '沒有主帳'}（最多 {n_party} 人房）")
        SMALLS_ALIVE[0] = len(smalls)
        joiners = len(smalls) + (0 if NO_MAIN.is_set() else 1)      # 主帳 + 小帳（房主實際等的人數由 host_expected 隨時算）
        for n, d in devs.items():
            role, slots = roles[n]["role"], roles[n]["slots"]
            if role == "small":
                t = threading.Thread(target=small_loop, args=(d, slots, once), name=n)
            elif role == "host":
                t = threading.Thread(target=host_loop, args=(d, slots, joiners), name=n)
            else:
                t = threading.Thread(target=main_loop, args=(d, slots), name=n)
            threads.append(t)
            t.start()
        for t in threads:
            t.join()
    except Exception:
        log("錯誤：" + traceback.format_exc())
        STOP.set()
    finally:
        smalls_dev = [d for n, d in devs.items() if c["devices"][n]["role"] == "small"]
        for d in [d for d in devs.values() if d not in smalls_dev] + smalls_dev:      # 先收 iPad、主手機
            if PAUSED_OUT.is_set() and smalls_dev and d is smalls_dev[0]:
                close_small_games(smalls_dev)
            if d.name in CLOSED:
                continue                           # 中途退出的主帳已經釋放過
            try:
                d.close()
            except Exception as e:
                log(f"釋放 {d.name} 失敗：{e}")
        battle_review.log_batch(began, log)
        log(R.end_line("刷羈絆結束"))


if __name__ == "__main__":
    main()
