"""
活動冒險周回：單人重複打指定的活動關卡（2026-11-29 起：羅亞的劍術訓練、魔王 巴迪岡迪，都是究極）。

  python3 farm_event.py --stage roa --count 2 --account best          iPhone 8 換到階級最高的小帳，打羅亞 2 場
  python3 farm_event.py --plan roa:2,maou:1 --account "1 羈絆主力/A01 (418615927)"
  python3 farm_event.py --device main16pm --stage maou --count 3       主手機：不換帳號，打目前登入的帳號
  python3 farm_event.py --stage xmas_queen --account "..." --keep-phone-save    沿用手機上現在的存檔（不用資料夾裡的覆蓋）
  python3 farm_event.py --stage temple_gensei --count 10 --account "..."        刷神殿：觀察模式，只記果實、一律留著原本的
  python3 farm_event.py --stage temple_gensei --count 30 --account "..." --fruit-mode pick --fruit-sets "同族加擊+同族加擊速,同族加擊+熱血友擊"
  停止：touch event.stop

- 關卡設定在 event_screens.STAGES（清單上找的字、幫手／隊伍頁標題、難度）。新增活動關卡就在那裡加一筆，並錄畫面補測試。
- 裝置走 bond_devices（遊戲座標、Mac 文字辨識），所以換裝置、換帳號都能沿用：
  越獄小帳（iphone8／iphone7）可用 --account 換帳號（打完存回＋同步；打輸、出錯關遊戲、不存回）；
  主手機、iPad 只打目前登入的帳號，遊戲要先開著。
- 小帳機上的存檔在上次存回（或打輸離開）後有變動（例如你手動換了隊伍；不管手機上是不是這個帳號）：停下來，不覆蓋、不開打。
  手機上就是這個帳號、要用現在的存檔就加 --keep-phone-save（指揮艙單人活動勾「沿用手機存檔」）：重開遊戲、主選單的暱稱核對無誤才開打，打完照常存回；打輸或出錯不存回，手機上的存檔留著。
  不知道手機上是哪個帳號（沒有帳號記錄）時也可以用：以 --account 指定的為準，暱稱核對無誤才寫帳號記錄。
- 隊伍用遊戲裡「上次使用的隊伍」（請先在遊戲裡換好對應陷阱能力的角色），不點道具。例外：書庫在 iPhone 7／8／XS、關卡檔寫了 team 時，
  隊伍頁會橫向滑到指定的「隊伍N」（2026-12-05，event_screens.team_check + PROFILES[...]["library"]["team_swipe"]）；
  2026-12-09 起活動關卡在 iPhone 8（原本還有已退役的 iPhone 7；iPhone XS 2026-12-22 起）用 --account 換進 A28 時也一樣（TEAM_SWIPE_DEVICES、TEAM_SWIPE_ACCOUNTS）；其他情況腳本不換隊伍（寫了 team 但不符就停）。
- 打輸（出現接關）：不點，關遊戲，停止。體力不夠只用帳上已有的體力罐（所有裝置含 iPad；每場最多點 3 次），指揮艙「體力罐」關、持有數讀不到或 0、有寶珠字樣就停（common.stamina_step）。
- iPad 點擊前先查前景 App（guard_device）：不是怪物彈珠就不送。
- 神殿關卡（nav.source＝temple，2027-01-01）：用當下選好的隊伍，打完自己選英雄果實（ms/screens/fruit.py）。果實是給隊伍第一位的，換錯救不回來，
  所以選取模式要綁定隊伍＋第一位角色（讀 TOP10 時記下的名字和頭像；指揮艙按「綁定」存進設定，只給 --fruit-sets 時用最近一次讀的 TOP10），
  沒有綁定不開打；隊伍或頭像不同不出擊；接回、登入補選時，不知道那一場是哪一隊打的就停在果實頁。同一種角色的兩隻頭像一樣，分不出來。
  預設觀察模式；選取模式、想要的組合可以寫在
  fruit_wanted_config.json（不用加參數，指揮艙照樣能開），或用 --fruit-mode／--fruit-wanted／--fruit-sets。--count 是最多幾場，集滿想要的組合、
  或裝著的特級L 擋住永遠放不進去就提早結束（回到選單後照常存回）。只開放量過果實頁的裝置（FR.FRUIT_DEVICES），一定要給 --account。
  神殿一出擊就留「果實還沒選完」的標記（fruit_pending_status.json），選完、打輸、或沒有果實可選才清；打到一半或停在果實頁斷掉時，
  刷羈絆、訓練冒險會跳過這個帳號，連線和別的活動關卡不開打；下次用同一個模式再刷神殿會先接回去、接著選完。
  回到選單要連看約 6 秒才算這一場結束（果實頁可能晚一點才出現）；那時還沒核對過暱稱，就回主選單核對一次再存回。
  加了 --keep-phone-save、還沒到主選單就先跳果實頁：看不到暱稱，不選、停下來，請自己在遊戲裡選完再重跑。
- 規則：AGENTS.md（不花寶珠、不點獎勵關卡、每次點擊寫日誌、認不出就停）。
"""
import datetime
import os
import shutil
import sys
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import account_runner as R  # noqa: E402
import battle_review  # noqa: E402
import event_screens as E  # noqa: E402
import library_screens as L  # noqa: E402
from ms.battle import loop as F  # noqa: E402   單人主迴圈 F.play_stage（2026-12-07 從 farm_training 搬出；不再載入 farm_training）
from ms.battle.loop import RoundFailed  # noqa: E402
from ms.core import cli as CLI  # noqa: E402
from ms.screens import common as S  # noqa: E402
from ms.screens import fruit as FR  # noqa: E402
from account_runner import jload, jsave  # noqa: E402
from bond_devices import GAME_RECTS, MSCTL_DIR, PROFILES  # noqa: E402

LOG = os.path.join(HERE, "event.log")
LEDGER = os.path.join(HERE, "event_ledger.json")
STOPFILE = os.path.join(HERE, "event.stop")
PAUSEFILE = os.path.join(HERE, "event.pause")          # 有這個檔就暫停（只在出手前檢查）；指揮艙的暫停鈕建立／刪除
STATUS = os.path.join(HERE, "event_status.json")       # 指揮艙進度卡讀：第幾場、輪到誰、瞄哪裡（每一發更新）
FRUIT: Dict[str, str] = {}                             # 神殿：--fruit-mode／--fruit-wanted／--fruit-sets（沒給的照 fruit_wanted_config.json）
FRUIT_DIR = os.path.join(HERE, ".debug_captures", "fruit")   # 每一頁果實的截圖和判讀（<帳號代號>/<時間>_page.png、.json）
SEMI = False                                           # --semi：半自動，每一發等指揮艙送來的決定才拉


def semi_decision_file(dev_name: str) -> str:
    """指揮艙寫給這台裝置的決定（{turn, action: fire|skip, deg, ss, label}）；每台一個檔。"""
    return os.path.join(HERE, f"semi_decision_{dev_name}.json")


BOARD_DIR = os.path.join(HERE, ".debug_captures", "event")   # 每一發出手前那張畫面（<裝置>_board.png）
RANKS = os.path.join(HERE, "ranks.json")
ACCOUNTS_JSON = os.path.join(MSCTL_DIR, "accounts.json")
TIMEOUT_S = 900            # 一場最多 15 分鐘
TW = datetime.timezone(datetime.timedelta(hours=8))

STOP = threading.Event()
_lock = threading.RLock()
log = R.make_log(LOG, _lock)


def stopped() -> bool:
    return STOP.is_set() or os.path.exists(STOPFILE)


def paused() -> bool:
    return os.path.exists(PAUSEFILE)


def write_status(**kw: Any) -> None:
    """先寫暫存檔再改名（指揮艙不會讀到半個檔）。"""
    try:
        kw["t"] = time.time()
        tmp = STATUS + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            import json
            json.dump(kw, f, ensure_ascii=False)
        os.replace(tmp, STATUS)
    except OSError:
        pass


def mark(key: str, stage: str, **kw: Any) -> None:
    with _lock:
        led = jload(LEDGER, {})
        rec = led.setdefault(key, {}).setdefault(stage, {})
        rec.update(kw, time=datetime.datetime.now(TW).strftime("%Y-%m-%d %H:%M"))
        jsave(LEDGER, led)


def mark_status(key: str, status: str, reason: str = "") -> None:
    """帳號（或裝置）上次跑完的狀態。中斷的關卡一律接回（2026-12-01 使用者決定），這裡只影響登入時沒看過的
    「途中中斷」彈窗；safe_stop＝確定輪到自己、只是找不到目標。"""
    with _lock:
        led = jload(LEDGER, {})
        led.setdefault(key, {})["_last"] = {"status": status, "reason": reason,
                                            "time": datetime.datetime.now(TW).strftime("%Y-%m-%d %H:%M")}
        jsave(LEDGER, led)


def last_risky(key: str) -> bool:
    return jload(LEDGER, {}).get(key, {}).get("_last", {}).get("status") in ("lost", "failed", "fatal")


GUARD_DEVICES = ("ipad",)       # 點擊、拉弓前先查前景 App 是不是怪物彈珠（iPad 是日常用機）


def guard_device(dev) -> None:
    """iPad 打開前景 App 檢查（devices.IphoneUseDevice._can_send：前景不是怪物彈珠就不送點擊）；其他裝置不動。"""
    if dev.name in GUARD_DEVICES:
        dev.guard_app = True


def parse_plan(args: List[str]) -> List[Tuple[str, int]]:
    """--plan roa:2,maou:1，或 --stage roa --count 2（--stage 可用逗號列多關，每關各 --count 場）。兩個都沒給就不啟動。"""
    if "--plan" not in args and "--stage" not in args:
        raise SystemExit("要用 --plan 或 --stage 指定關卡，沒有啟動")
    if "--plan" in args:
        out = []
        for part in args[args.index("--plan") + 1].split(","):
            sid, _, n = part.partition(":")
            if n and not n.strip().isdigit():
                raise SystemExit(f"場數要是數字：{part}")
            out.append((sid.strip(), int(n or 1)))
    else:
        stages = args[args.index("--stage") + 1].split(",")
        n = int(args[args.index("--count") + 1]) if "--count" in args else 1
        out = [(s.strip(), n) for s in stages]
    for sid, n in out:
        if sid not in E.STAGES:
            raise SystemExit(f"不認得的關卡：{sid}（可用：{'、'.join(E.STAGES)}）")
        if n < 1:
            raise SystemExit(f"場數要 ≥ 1：{sid}:{n}")
    return out


def best_account() -> str:
    """ranks.json 裡階級最高的小帳（只看 accounts.json 有的帳號）。"""
    ranks, acc = jload(RANKS, {}), jload(ACCOUNTS_JSON, {})
    cand = [(v.get("rank", 0), p) for p, v in ranks.items() if p in acc and isinstance(v, dict)]
    if not cand:
        raise SystemExit("ranks.json 沒有可用的小帳階級")
    return max(cand)[1]


TEAM_SWIPE_DEVICES = ("iphone8", "iphonexs")    # 活動隊伍頁可以自動換隊的裝置（和書庫同一組滑動位置）；iPhone XS 2026-12-22 A28 整場實跑過
# 活動隊伍頁自動換隊只限這些帳號（--account 換進來的帳號路徑，完全相同才算）。2026-12-09 使用者只同意 A28 的聖誕兩關用隊伍4
# （12-13 改：聖誕女王用隊伍5，聖夜之王照舊隊伍4）；
# 沒給 --account（key 是 device:...）判斷不出帳號，不換隊、隊伍不符就停
TEAM_SWIPE_ACCOUNTS = ("1 羈絆主力/A28 (010160767)",)


def temple_refusal(dev_name: str, plan: List[Tuple[str, int]], key: str) -> str:
    """計畫裡有神殿時能不能跑；可以回空字串。也擋「果實還沒選完」的帳號去打別的關卡（登入時會照舊規則按掉，掉到的果實就沒了）。"""
    temple = [sid for sid, _ in plan if E.STAGES[sid]["source"] == "temple"]
    try:
        pend = FR.pending_all().get(key)
    except ValueError as e:
        return f"{e}；請先看一下這個檔"
    if pend and len(temple) < len(plan):
        return f"這個帳號的英雄果實還沒選完（{pend.get('why')}，{pend.get('time')}），只能先跑神殿關卡；或自己在遊戲裡打完、選完，再執行 {FR.clear_cmd(key)}"
    if not temple:
        return "--fruit-* 只有神殿關卡能用" if FRUIT else ""
    if dev_name not in FR.FRUIT_DEVICES:
        return f"神殿選果實只在 {'、'.join(FR.FRUIT_DEVICES)} 量過畫面位置，{dev_name} 還不能用"
    if not key or key.startswith("device:"):
        return "神殿要用 --account 指定帳號（想要的果實、還沒選完的標記都跟著帳號）"
    try:
        pol = fruit_policy(None, key)
    except ValueError as e:
        return str(e)
    if pend and pend.get("mode") == "pick" and pol["mode"] != "pick":
        return "上次是選取模式、果實還沒選完；這次是觀察模式，會留著原本的把它按掉。請用選取模式接著選，或自己在遊戲裡選完"
    return FR.observed_problem(pend, pol["wanted"], key) if pol["mode"] == "pick" else ""


def fruit_policy(dev, key: str) -> Dict[str, Any]:
    """這一輪選果實的設定。參數優先，其次是設定檔裡這個帳號的；都沒有＝觀察模式。內容不對丟 ValueError。"""
    wanted = FR.load_wanted(key, FRUIT.get("wanted", "")) or {}
    if FRUIT.get("sets"):
        wanted = FR.make_wanted(FR.parse_sets(FRUIT["sets"]), **{k: v for k, v in wanted.items() if k != "sets"})
        top = {} if FR.bound(wanted) else FR.top10_bind(key)          # 設定檔沒有綁定（或只寫了隊伍）：用讀 TOP10 時的那一隊
        if FR.bound(top) and (not wanted.get("team") or FR.same_team(top["team"], wanted["team"])):
            wanted.update({k: top[k] for k in FR.BIND_KEYS})
    mode = FRUIT.get("mode") or wanted.get("mode") or "observe"
    if mode not in FR.MODES:
        raise ValueError(f"--fruit-mode 只能是 {'、'.join(FR.MODES)}：{mode}")
    if mode == "pick" and not wanted.get("sets"):
        raise ValueError(f"選取模式要先寫想要的組合：--fruit-sets，或 {FR.WANTED_NAME} 裡這個帳號的 sets")
    bad = FR.bind_problem(wanted, key) if mode == "pick" else ""
    if bad:
        raise ValueError(bad)
    return {"key": key, "mode": mode, "wanted": wanted, "dev": getattr(dev, "name", "")}


def fruit_save(dev, key: str, tag: str, info: Dict[str, Any]) -> None:
    """存這一頁果實的截圖和判讀（觀察模式的資料；失敗只寫日誌，不影響選果實）。"""
    try:
        d = os.path.join(FRUIT_DIR, FR.account_code(key) or "unknown")
        os.makedirs(d, exist_ok=True)
        base = os.path.join(d, f"{datetime.datetime.now(TW).strftime('%Y%m%d-%H%M%S')}_{tag}")
        if dev.last_png and os.path.exists(dev.last_png):
            shutil.copy(dev.last_png, base + ".png")
        jsave(base + ".json", dict(info, account=key, device=dev.name))
    except (OSError, TypeError, ValueError) as e:
        log(f"[{dev.name}] 果實頁沒存到：{e}")


def after_temple(dev, pol: Dict[str, Any], key: str) -> str:
    """神殿打完回到選單之後：果實流程要走完才算。回傳要提早結束的原因（空字串＝繼續下一場）。"""
    if pol.get("no_battle"):
        got = pol["resumed"]
    else:
        got = FR.outcome(pol)
        if got["seen"] and not got["completed"]:
            raise RoundFailed("回到選單了，但英雄果實的選取沒有走完：不存回，請看日誌和截圖")
        if not got["seen"]:
            FR.release(pol, "回到選單了，沒有果實可以選")          # 只清這一場出擊時記的；之前留下的不清
            return "這一場沒有看到選果實的畫面（隊伍第一位可能沒有英雄之証）"
    if got["goal"]:
        return f"目標達成：{'、'.join(got['final'])}"
    return f"達不到目標：{got['blocked']}" if got["blocked"] else ""


def play_plan(dev, plan: List[Tuple[str, int]], key: str, my_name: str, name_first: bool = False) -> Tuple[int, int]:
    """照計畫打。回傳（打完幾場、計畫幾場）。打輸、出錯丟 RoundFailed。name_first：暱稱核對無誤才往下走（NameFirst）。"""
    total, done = sum(n for _, n in plan), 0
    # 上次打輸／出錯：只有登入時沒看過的「途中中斷」彈窗會停；「要重開中斷的冒險嗎」一律接回
    risky = last_risky(key)
    if hasattr(dev, "drag_hold_ms"):
        # 聚能看的是「手指按下到放開」的總時間。這裡原本按住 120ms，總時間多 90ms，聚能條的時機就錯了
        # （2026-11-29 使用者：聚能都是失敗的）。按住 30ms，拉的時間由 gauge.pull 補到這台的總按壓（devices.GAUGE，預設 30＋455）
        dev.drag_hold_ms = 30
    name_st: Dict[str, Any] = {}        # name_first：這一輪核對暱稱的結果
    lock: Dict[str, str] = {}           # 神殿：這一輪第一場用的隊伍，之後每一場都要是這一隊（event._keep_team 寫）
    lib_state: Dict[str, Any] = {}      # 書庫掃蕩整輪保留：讀過的陷阱、跳過的關卡（用關卡名稱記）
    bad = temple_refusal(dev.name, plan, key)
    if bad:
        raise RoundFailed(bad)
    for sid, n in plan:
        tgt = E.STAGES[sid]
        is_lib = tgt["source"] == "library_sweep"
        pol = fruit_policy(dev, key) if tgt["source"] == "temple" else None
        tgt = dict(tgt) if pol else tgt          # 神殿會把讀到的隊伍記進去，不能改到共用的關卡設定
        if pol:
            pol.update(lock=lock, png=lambda: dev.last_png, rect=GAME_RECTS[dev.name], log=lambda t: log(f"[{dev.name}] {t}"),
                       save=lambda tag, info: fruit_save(dev, key, tag, info))
            log(f"[{dev.name}] 選果實：{'選取' if pol['mode'] == 'pick' else '觀察（一律留著原本的）'}"
                + (f"，想要 {'／'.join('＋'.join(s) for s in pol['wanted']['sets'])}，{pol['wanted']['min_grade']} 以上" if pol["wanted"].get("sets") else ""))
        lib_no = lambda t: (L.refusal(dev.name, t) or L.account_refusal(dev.name, t, key)) if is_lib else ""      # 裝置、重打／換隊的帳號限制
        if lib_no(tgt):
            raise RoundFailed(f"{tgt['name']}：{lib_no(tgt)}")
        for k in range(n):
            if stopped():
                raise RoundFailed("已停止")
            log(f"[{dev.name}] ---- {tgt['name']} 第 {k + 1}/{n} 場 ----")
            tgt = E.load_stage(sid) or tgt   # 每一場重讀關卡檔：指揮艙改了瞄準方式，下一場就生效（檔案讀不到就用上一場的）
            if pol and lock.get("team"):
                tgt["team"] = lock["team"]   # 重讀會把第一場讀到的隊伍洗掉：第二場變成別隊要停
            if lib_no(tgt):
                # 指揮艙書庫卡片的篩選每一場重讀：只准無陷阱掃蕩的裝置（library.NOTRAP_ONLY_DEVICES），中途改成陷阱篩選就停
                raise RoundFailed(f"{tgt['name']}：{lib_no(tgt)}")
            if tgt.get("aim_note"):
                log(f"[{dev.name}] {tgt['name']}：{tgt['aim_note']}")
            mem_acc: Dict[str, Any] = {"target": tgt, "key": key, "resume_risk": risky, "aim": tgt["aim"], "aim_slot": tgt["aim_slot"],
                                       "lucifer_slots": tgt["lucifer_slots"], "shot_ms": tgt["shot_ms"], "ss": tgt["ss"], "film": tgt.get("film") or False,
                                       "gauge": True}    # 聚能：總按壓照裝置設定（devices.GAUGE）、每一發驗證 FANTASTIC（ms/battle/gauge.py）
            if pol:
                pol.pop("no_battle", None)
                pol.pop("now", None)
                pol["st"] = {}
                mem_acc.update(fruit_policy=pol, team_late=True)
            if dev.name == "main16pm":
                mem_acc["pixel"] = dev.pixel      # 出擊道具的橘框只在主手機量過；其他台沒有 pixel 就不動道具
            if not is_lib and not pol and dev.name in TEAM_SWIPE_DEVICES and key in TEAM_SWIPE_ACCOUNTS:      # 神殿一律用當下選好的隊伍，不換隊
                # 活動關卡檔寫了 team：隊伍頁照書庫那套橫向滑到指定隊伍（2026-12-09 使用者指定 A28 的聖誕兩關用隊伍4）。
                # 只有 TEAM_SWIPE_DEVICES、而且是同意過的帳號；其他情況沒有 team_swipe，隊伍不符就停（event_screens.team_check）
                mem_acc["team_swipe"] = (PROFILES[dev.name].get("library") or {}).get("team_swipe")
            if is_lib:
                mem_acc["lib"] = lib_state
                mem_acc["rgb"] = lambda x, y: dev.mean_rgb(x, y, 0.006, 0.004)   # 篩選按鈕取色（看最後一張截圖，不多拍）
                mem_acc["lib_layout"] = PROFILES[dev.name].get("library")        # 這台的書庫位置（沒量過就是 None，導航會停）
                mem_acc["dev"] = dev.name
            if my_name:
                mem_acc["name_ok"] = dev.__dict__.get("_event_name_ok", False)
            base = dict(device=dev.name, stage=sid, name=tgt["name"], run=done + 1, total=total, aim=tgt["aim"], account=key)
            write_status(**base, state="NAV")

            def on_shot(info: Dict[str, Any], base=base) -> None:
                board = ""
                if info.get("png") and os.path.exists(info["png"]):
                    os.makedirs(BOARD_DIR, exist_ok=True)
                    board = os.path.join(BOARD_DIR, f"{dev.name}_board.png")
                    shutil.copy(info["png"], board + ".tmp")
                    os.replace(board + ".tmp", board)
                write_status(**base, state="COMBAT", board=board, **{k: v for k, v in info.items() if k != "png"})

            semi_seen: Dict[str, Any] = {}

            def semi_fn(info: Dict[str, Any], base=base, seen=semi_seen) -> Optional[Dict[str, Any]]:
                """半自動：新回合就把候選路線寫給指揮艙，然後等決定檔。回合編號對不上的決定一律丟掉。"""
                fn, turn = semi_decision_file(dev.name), info["turn"]
                if seen.get("turn") != turn:
                    seen["turn"] = turn
                    if os.path.exists(fn):
                        os.remove(fn)            # 上一回合留下的決定不能用在這一回合
                    board = ""
                    if info.get("png") and os.path.exists(info["png"]):
                        os.makedirs(BOARD_DIR, exist_ok=True)
                        board = os.path.join(BOARD_DIR, f"{dev.name}_board.png")
                        shutil.copy(info["png"], board + ".tmp")
                        os.replace(board + ".tmp", board)
                    write_status(**base, state="AWAIT", board=board, slot=info["slot"], shots=info["shots"], labels=info["labels"],
                                 balls=info["balls"], semi={"turn": turn, "slot": info["slot"], "cands": info["cands"]})
                    log(f"[{dev.name}] 半自動：第 {info['slot']} 顆，等你選路線（{len(info['cands'])} 條候選）")
                d = jload(fn, None)
                if not isinstance(d, dict) or d.get("turn") != turn:
                    return None
                if info.get("peek"):
                    return {"peek": True}        # 只問「決定來了沒」：不刪檔、不出手（play_stage 會重看畫面後再來拿）
                try:
                    os.remove(fn)
                except OSError:
                    pass
                if d.get("action") == "skip":
                    write_status(**base, state="COMBAT", slot=info["slot"], shots=info["shots"], labels=info["labels"], how="你自己出手，Mac 不拉")
                    return {"skip": True}
                return {"deg": d.get("deg"), "ss": d.get("ss") is True, "label": str(d.get("label") or "自訂角度")[:20]}

            if SEMI:
                mem_acc["semi_base"] = (done + 1) * 1000      # 回合編號跨場不重複
            scr: Any = L if is_lib else E.TEMPLE if pol else E
            r = F.play_stage(dev, mem_acc, my_name, screens=NameFirst(scr, my_name, lambda: dev.m.confirm_account(key), name_st, dev.name) if name_first else scr, timeout_s=TIMEOUT_S, semi_fn=semi_fn if SEMI else None, stopped_fn=stopped, log_fn=log,
                             paused_fn=paused, on_shot=on_shot)
            if name_first and not name_st.get("ok"):
                raise RoundFailed("沿用手機上的存檔：打完了，但主選單沒有連續兩張核對到暱稱，不存回")
            if my_name and mem_acc.get("name_ok"):
                dev.__dict__["_event_name_ok"] = True
            if is_lib and r == "no_new":
                # 點數用完、沒有未領取的關卡：掃蕩正常結束（play_stage 已把原因寫進日誌）
                skipped = lib_state.get("skipped") or []
                replayed = lib_state.get("replayed") or []
                skipped = [n for n in skipped if n not in replayed]
                log(f"[{dev.name}] 書庫掃蕩結束：這一輪過了 {k} 關" + (f"（重打：{'、'.join(replayed)}）" if replayed else "")
                    + (f"，因陷阱跳過 {len(skipped)} 關：{'、'.join(skipped)}" if skipped else ""))
                break
            if r != "done":
                raise RoundFailed(f"{tgt['name']}：沒有打完（{r}）")
            early = after_temple(dev, pol, key) if pol else ""
            if pol and pol.get("no_battle"):
                log(f"[{dev.name}] 神殿：補選完上次的果實，{early}，這一輪不打")
                R.note_end(dev.name, f"神殿{early}")
                return done, total
            risky = False
            done += 1
            log(f"[{dev.name}] 過關：{tgt['name']}（第 {k + 1}/{n} 場）")   # 指揮艙用這行數今天過幾場
            prev = jload(LEDGER, {}).get(key, {}).get(sid, {})
            mark(key, sid, clears=prev.get("clears", 0) + 1, last="cleared")
            if early:
                log(f"[{dev.name}] 神殿提早結束（打了 {k + 1}/{n} 場）：{early}")
                R.note_end(dev.name, f"神殿{early}")
                return done, total
    return done, total


class NameFirst:
    """沿用手機上的存檔（--keep-phone-save）時包在畫面模組外面：主選單的暱稱還沒核對無誤，不往下走。
    一般情況讀不到暱稱照樣會開打、最後才不存回；這裡存檔不是腳本放的，所以要先確認。
    核對無誤＝主選單連續兩張都讀到一樣的暱稱；只要有一張讀到別的暱稱（play_stage 的 name_bad，或這裡讀到），這一輪就不放行。
    中斷的關卡照既有規則處理（接回，或 MS_DECLINE_RESUME=1 放棄；那個視窗看不到暱稱），回到主選單再核對。
    on_ok：核對無誤後、往下走之前呼叫一次（把帳號記錄寫成這個帳號）；失敗就停。st：這一輪共用（第二場不用再核對），ok＝核對無誤。"""
    LOOKS = 12
    BLOCK = ("quest_grid", "event_list", "train_list", "temple_list", "temple_excl", "play_type", "helper", "team", "stamina")

    def __init__(self, screens: Any, name: str, on_ok: Any = None, st: Optional[Dict[str, Any]] = None, dev: Optional[str] = None) -> None:
        self._s, self._name, self._on_ok, self._dev = screens, name, on_ok, dev       # dev：header_name 的裝置（XS 暱稱位置不同）
        self.st = st if st is not None else {}

    def __getattr__(self, name: str) -> Any:
        return getattr(self._s, name)

    def confirm(self) -> None:
        if self._on_ok:
            self._on_ok()
        self.st["ok"] = True

    def fruit_stop(self, pol: Dict[str, Any]) -> Dict[str, Any]:
        """主選單之前就是果實頁：這裡看不到暱稱，不能確定是哪個帳號，所以不按、不選。先記標記（多擋比漏擋安全）。重跑還是一樣，要使用者自己選完。"""
        bad = FR.reopen(pol, "沿用手機存檔、暱稱還沒核對就到了選果實的畫面")
        return {"kind": "stop", "keep": "fruit_stop", "why":
                "沿用手機上的存檔：主選單的暱稱還沒核對就到了英雄果實的畫面，這裡看不到暱稱、不能確定是哪個帳號，所以沒有選（果實還在，重跑也會停在這裡）。"
                "請自己打開遊戲把果實選完、回到主選單，再用同樣的參數（--keep-phone-save）重跑；"
                + (f"「果實還沒選完」記不下來（{bad}），選完以前不要刷這個帳號的羈絆" if bad else f"要先刷羈絆或別的關卡，選完後執行 {FR.clear_cmd(pol['key'])}")}

    def step(self, screen: str, items: List[Dict[str, Any]], mem: Dict[str, Any]) -> Dict[str, Any]:
        st = self.st
        if st.get("ok") or mem.get("defeated"):
            return self._s.step(screen, items, mem)
        pol = (mem.get("acc") or {}).get("fruit_policy")
        if pol and (screen in FR.FRUIT_SCREENS or FR.resume_prompt(screen, items)):
            return self.fruit_stop(pol)           # 過關後（接回中斷的戰鬥）也一樣
        if screen == "home":
            acc = mem.get("acc") or {}
            shown = S.header_name(items, self._dev)
            same = bool(shown) and F.same_name(shown, self._name)
            if shown and not same:
                st["bad"] = shown
            st["streak"] = st.get("streak", 0) + 1 if same else 0
            if same and (st.get("bad") or acc.get("name_bad")):
                return {"kind": "stop", "why": f"沿用手機上的存檔：主選單的暱稱有時讀到「{st.get('bad') or '別的'}」、有時讀到「{shown}」，"
                                               "不能確定是哪個帳號，不開打"}
            if st["streak"] >= 2 and acc.get("name_ok"):
                try:
                    self.confirm()
                except Exception as e:
                    return {"kind": "stop", "why": f"沿用手機上的存檔：暱稱核對無誤，但帳號記錄寫不進去（{e}），不開打"}
                return self._s.step(screen, items, mem)
            n = mem["name_wait"] = mem.get("name_wait", 0) + 1
            if n > self.LOOKS:
                return {"kind": "stop", "why": "沿用手機上的存檔：主選單讀不到暱稱，不能確定是哪個帳號，不開打"}
            return {"kind": "wait", "why": "沿用手機上的存檔：等主選單的暱稱核對無誤（連續兩張）"}
        st["streak"] = 0
        if not mem.get("cleared") and (screen in self.BLOCK or screen.startswith("lib_")):
            return {"kind": "stop", "why": f"沿用手機上的存檔：還沒核對到暱稱就到了別的畫面（{screen}），不開打"}
        return self._s.step(screen, items, mem)


def account_name(account: str, keep_phone_save: bool = False) -> str:
    """--account 的暱稱；帳號不在 accounts.json、或要沿用手機存檔卻沒有暱稱可以核對，就不啟動。"""
    acc = jload(ACCOUNTS_JSON, {})
    if account not in acc:
        raise SystemExit(f"accounts.json 沒有這個帳號：{account}，沒有啟動")
    name = acc[account].get("name") or ""
    if keep_phone_save and not name:
        raise SystemExit(f"accounts.json 沒有 {account} 的暱稱，沒辦法核對是不是這個帳號，不能用 --keep-phone-save")
    return name


def small_run(dev, account: str, plan: List[Tuple[str, int]], keep_phone_save: bool = False) -> None:
    """越獄小帳：換到指定帳號打完計畫；成功存回＋同步，失敗關遊戲不存回（account_runner）。
    手機上的存檔有還沒存回的變動：預設停下來不動；keep_phone_save＝就是這個帳號時沿用手機上的存檔。"""
    name = account_name(account, keep_phone_save)
    given = {"n": 0}

    def claim() -> Optional[Dict[str, Any]]:
        given["n"] += 1
        return {"path": account, "name": name, "if_changed": "keep" if keep_phone_save else "stop"} if given["n"] == 1 else None

    def play(dev, rec: Dict[str, Any]) -> Tuple[int, int]:
        dev.__dict__.pop("_event_name_ok", None)
        if rec.get("phone_save_kept"):
            log(f"[{dev.name}] 沿用手機上現在的存檔（沒有覆蓋），先核對暱稱是不是「{rec['name']}」")
        elif keep_phone_save:
            log(f"[{dev.name}] 手機上的存檔沒有變動，照常換帳號（--keep-phone-save 用不到）")
        res = play_plan(dev, plan, rec["path"], rec["name"], name_first=bool(rec.get("phone_save_kept")))
        if stopped():
            raise RoundFailed("已停止")
        if rec["name"] and not dev.__dict__.get("_event_name_ok"):
            raise RoundFailed("沒有核對到遊戲裡登入的暱稱，不存回")
        return res

    def on_ok(rec: Dict[str, Any], res: Tuple[int, int]) -> None:
        mark_status(rec["path"], "ok")
        log(f"[{dev.name}] 帳號 {rec['path']} 完成：打了 {res[0]}/{res[1]} 場")

    def on_fail(rec: Dict[str, Any], e: Exception) -> str:
        if getattr(e, "untouched", False):       # msctl.PhoneSaveChanged：沒開打，帳號上次跑完的狀態照舊（原因由 runner 記）
            return "fatal"
        kind = getattr(e, "kind", "failed")
        mark_status(rec["path"], "safe_stop" if getattr(e, "safe", False) else kind, str(e))
        log(f"[{dev.name}] {'打輸了' if kind == 'lost' else '失敗'}：{e}（關遊戲、不存回）")
        if rec.get("phone_save_kept"):
            log(f"[{dev.name}] 手機上的存檔沒有被覆蓋，也還沒存回；下次要繼續沿用，一樣要加 --keep-phone-save")
        return "fatal"

    # unclaim：帳號被別的腳本鎖著才還回去，等一下再領；不能寫在 release（打輸也會呼叫，會重打同一個帳號）
    R.run_small_accounts(dev, claim=claim, release=lambda rec, ok: None, unclaim=lambda rec: given.update(n=0),
                         play=play, on_ok=on_ok, on_fail=on_fail,
                         log=log, stopped=stopped, stop_all=STOP.set, once=True, limit=1, expected=(RoundFailed,))


def single_run(dev, plan: List[Tuple[str, int]]) -> None:
    """主手機、iPad（或不換帳號的小帳機）：只打目前登入的帳號。"""
    key = f"device:{dev.name}"
    try:
        done, total = play_plan(dev, plan, key, "")
    except RoundFailed as e:
        if str(e) == "已停止":
            log(f"[{dev.name}] 收到停止")
            return
        mark_status(key, "safe_stop" if e.safe else e.kind, str(e))
        log(f"[{dev.name}] {'打輸了' if e.kind == 'lost' else '失敗'}：{e}")
        return
    mark_status(key, "ok")
    log(f"[{dev.name}] 完成：打了 {done}/{total} 場")


FRUIT_ARGS = ("--fruit-mode", "--fruit-wanted", "--fruit-sets")


def check_args(args: List[str]) -> None:
    CLI.check(args, ("--device", "--plan", "--stage", "--count", "--account", *FRUIT_ARGS), ("--semi", CLI.KEEP), numbers=("--count",))


def main() -> None:
    args = sys.argv[1:]
    check_args(args)
    dev_name = args[args.index("--device") + 1] if "--device" in args else "iphone8"
    plan = parse_plan(args)
    account = args[args.index("--account") + 1] if "--account" in args else ""
    if account == "best":
        account = best_account()
    if dev_name not in GAME_RECTS:
        raise SystemExit(f"不認得的裝置：{dev_name}")
    keep_phone_save = "--keep-phone-save" in args
    if keep_phone_save and not account:
        raise SystemExit("--keep-phone-save 要和 --account 一起用（要核對手機上是不是這個帳號）")
    if account:
        account_name(account, keep_phone_save)
    FRUIT.clear()
    FRUIT.update({a[len("--fruit-"):]: args[args.index(a) + 1] for a in FRUIT_ARGS if a in args})
    bad = temple_refusal(dev_name, plan, account or f"device:{dev_name}")
    if bad:
        raise SystemExit(f"{bad}。沒有啟動")
    global SEMI
    SEMI = "--semi" in args
    for f in (STOPFILE, PAUSEFILE, semi_decision_file(dev_name)):
        if os.path.exists(f):
            os.remove(f)
    desc = "、".join(f"{E.STAGES[s]['name']} ×{n}" for s, n in plan)
    began = time.time()
    log(f"===== 活動冒險開始{'（半自動）' if SEMI else ''}：{dev_name}，{desc}" + (f"，帳號 {account}" if account else "，目前登入的帳號") + " =====")
    got = R.open_devices([dev_name], log)
    if not got:
        log("===== 活動冒險結束（裝置被佔用或連不上） =====")
        return
    dev = got[0]
    guard_device(dev)
    if account and not dev.can_switch:
        log(f"[{dev_name}] 這台不能換帳號，--account 不適用")
        dev.close()
        return
    if account:
        R.sync_before(log)
    target = small_run if account else single_run
    th = threading.Thread(target=R.guarded(target, log), args=(dev, account, plan, keep_phone_save) if account else (dev, plan),
                          daemon=True)
    th.start()
    try:
        while th.is_alive():
            if os.path.exists(STOPFILE):
                STOP.set()
            time.sleep(1)
    except KeyboardInterrupt:
        STOP.set()
    th.join(15)
    try:
        dev.close()
    except Exception:
        pass
    write_status(device=dev_name, state="IDLE")
    battle_review.log_batch(began, log)
    log(R.end_line("活動冒險結束"))      # 指揮艙只顯示最後一行


if __name__ == "__main__":
    main()
