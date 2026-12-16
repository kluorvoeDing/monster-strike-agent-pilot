"""
活動冒險周回：單人重複打指定的活動關卡（2026-11-29 起：羅亞的劍術訓練、魔王 巴迪岡迪，都是究極）。

  python3 farm_event.py --stage roa --count 2 --account best          iPhone 8 換到階級最高的小帳，打羅亞 2 場
  python3 farm_event.py --plan roa:2,maou:1 --account "1 羈絆主力/A01 (418615927)"
  python3 farm_event.py --device main16pm --stage maou --count 3       主手機：不換帳號，打目前登入的帳號
  python3 farm_event.py --stage xmas_queen --account "..." --keep-phone-save    沿用手機上現在的存檔（不用資料夾裡的覆蓋）
  停止：touch event.stop

- 關卡設定在 event_screens.STAGES（清單上找的字、幫手／隊伍頁標題、難度）。新增活動關卡就在那裡加一筆，並錄畫面補測試。
- 裝置走 bond_devices（遊戲座標、Mac 文字辨識），所以換裝置、換帳號都能沿用：
  越獄小帳（iphone8／iphone7）可用 --account 換帳號（打完存回＋同步；打輸、出錯關遊戲、不存回）；
  主手機、iPad 只打目前登入的帳號，遊戲要先開著。
- 小帳機上的存檔在上次存回（或打輸離開）後有變動（例如你手動換了隊伍；不管手機上是不是這個帳號）：停下來，不覆蓋、不開打。
  手機上就是這個帳號、要用現在的存檔就加 --keep-phone-save（指揮艙單人活動勾「沿用手機存檔」）：重開遊戲、主選單的暱稱核對無誤才開打，打完照常存回；打輸或出錯不存回，手機上的存檔留著。
  不知道手機上是哪個帳號（沒有帳號記錄）時也可以用：以 --account 指定的為準，暱稱核對無誤才寫帳號記錄。
- 隊伍用遊戲裡「上次使用的隊伍」（請先在遊戲裡換好對應陷阱能力的角色），不點道具。例外：書庫在 iPhone 7／8、關卡檔寫了 team 時，
  隊伍頁會橫向滑到指定的「隊伍N」（2026-12-05，event_screens.team_check + PROFILES[...]["library"]["team_swipe"]）；
  2026-12-09 起活動關卡在 iPhone 8（原本還有已退役的 iPhone 7；XS 量過、還沒整場實跑，先不開）用 --account 換進 A28 時也一樣（TEAM_SWIPE_DEVICES、TEAM_SWIPE_ACCOUNTS）；其他情況腳本不換隊伍（寫了 team 但不符就停）。
- 打輸（出現接關）：不點，關遊戲，停止。體力不夠只用帳上已有的體力罐（所有裝置含 iPad；每場最多點 3 次），指揮艙「體力罐」關、持有數讀不到或 0、有寶珠字樣就停（common.stamina_step）。
- iPad 點擊前先查前景 App（guard_device）：不是怪物彈珠就不送。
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
from account_runner import jload, jsave  # noqa: E402
from bond_devices import GAME_RECTS, MSCTL_DIR, PROFILES  # noqa: E402

LOG = os.path.join(HERE, "event.log")
LEDGER = os.path.join(HERE, "event_ledger.json")
STOPFILE = os.path.join(HERE, "event.stop")
PAUSEFILE = os.path.join(HERE, "event.pause")          # 有這個檔就暫停（只在出手前檢查）；指揮艙的暫停鈕建立／刪除
STATUS = os.path.join(HERE, "event_status.json")       # 指揮艙進度卡讀：第幾場、輪到誰、瞄哪裡（每一發更新）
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


TEAM_SWIPE_DEVICES = ("iphone8",)    # 活動隊伍頁可以自動換隊的裝置（和書庫同一組滑動位置）；
                                     # TODO(XS): iPhone XS 的 team_swipe values measured 12/16（devices.py，team_3→team_4_after_swipe 實滑過）, awaiting live run：
                                     # 整場實跑過再加 "iphonexs"；現在不列進來，隊伍不符就停（2026-12-16 iPhone 7 退役）
# 活動隊伍頁自動換隊只限這些帳號（--account 換進來的帳號路徑，完全相同才算）。2026-12-09 使用者只同意 A28 的聖誕兩關用隊伍4
# （12-13 改：聖誕女王用隊伍5，聖夜之王照舊隊伍4）；
# 沒給 --account（key 是 device:...）判斷不出帳號，不換隊、隊伍不符就停
TEAM_SWIPE_ACCOUNTS = ("1 羈絆主力/A28 (010160767)",)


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
    lib_state: Dict[str, Any] = {}      # 書庫掃蕩整輪保留：讀過的陷阱、跳過的關卡（用關卡名稱記）
    for sid, n in plan:
        tgt = E.STAGES[sid]
        is_lib = tgt["source"] == "library_sweep"
        if is_lib and L.refusal(dev.name, tgt):
            raise RoundFailed(f"{tgt['name']}：{L.refusal(dev.name, tgt)}")
        for k in range(n):
            if stopped():
                raise RoundFailed("已停止")
            log(f"[{dev.name}] ---- {tgt['name']} 第 {k + 1}/{n} 場 ----")
            tgt = E.load_stage(sid) or tgt   # 每一場重讀關卡檔：指揮艙改了瞄準方式，下一場就生效（檔案讀不到就用上一場的）
            if is_lib and L.refusal(dev.name, tgt):
                # 指揮艙書庫卡片的篩選每一場重讀：XS 只准無陷阱掃蕩，中途改成陷阱篩選就停（library.NOTRAP_ONLY_DEVICES）
                raise RoundFailed(f"{tgt['name']}：{L.refusal(dev.name, tgt)}")
            if tgt.get("aim_note"):
                log(f"[{dev.name}] {tgt['name']}：{tgt['aim_note']}")
            mem_acc: Dict[str, Any] = {"target": tgt, "key": key, "resume_risk": risky, "aim": tgt["aim"], "aim_slot": tgt["aim_slot"],
                                       "lucifer_slots": tgt["lucifer_slots"], "shot_ms": tgt["shot_ms"], "ss": tgt["ss"], "film": tgt.get("film") or False,
                                       "gauge": True}    # 聚能：總按壓照裝置設定（devices.GAUGE）、每一發驗證 FANTASTIC（ms/battle/gauge.py）
            if dev.name == "main16pm":
                mem_acc["pixel"] = dev.pixel      # 出擊道具的橘框只在主手機量過；其他台沒有 pixel 就不動道具
            if not is_lib and dev.name in TEAM_SWIPE_DEVICES and key in TEAM_SWIPE_ACCOUNTS:
                # 活動關卡檔寫了 team：隊伍頁照書庫那套橫向滑到指定隊伍（2026-12-09 使用者指定 A28 的聖誕兩關用隊伍4）。
                # 只有 TEAM_SWIPE_DEVICES（iPhone 8；XS 量過、還沒整場實跑）、而且是同意過的帳號；其他情況沒有 team_swipe，隊伍不符就停（event_screens.team_check）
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
            scr: Any = L if is_lib else E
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
            risky = False
            done += 1
            log(f"[{dev.name}] 過關：{tgt['name']}（第 {k + 1}/{n} 場）")   # 指揮艙用這行數今天過幾場
            prev = jload(LEDGER, {}).get(key, {}).get(sid, {})
            mark(key, sid, clears=prev.get("clears", 0) + 1, last="cleared")
    return done, total


class NameFirst:
    """沿用手機上的存檔（--keep-phone-save）時包在畫面模組外面：主選單的暱稱還沒核對無誤，不往下走。
    一般情況讀不到暱稱照樣會開打、最後才不存回；這裡存檔不是腳本放的，所以要先確認。
    核對無誤＝主選單連續兩張都讀到一樣的暱稱；只要有一張讀到別的暱稱（play_stage 的 name_bad，或這裡讀到），這一輪就不放行。
    中斷的關卡照既有規則處理（接回，或 MS_DECLINE_RESUME=1 放棄；那個視窗看不到暱稱），回到主選單再核對。
    on_ok：核對無誤後、往下走之前呼叫一次（把帳號記錄寫成這個帳號）；失敗就停。st：這一輪共用（第二場不用再核對），ok＝核對無誤。"""
    LOOKS = 12
    BLOCK = ("quest_grid", "event_list", "train_list", "play_type", "helper", "team", "stamina")

    def __init__(self, screens: Any, name: str, on_ok: Any = None, st: Optional[Dict[str, Any]] = None, dev: Optional[str] = None) -> None:
        self._s, self._name, self._on_ok, self._dev = screens, name, on_ok, dev       # dev：header_name 的裝置（XS 暱稱位置不同）
        self.st = st if st is not None else {}

    def __getattr__(self, name: str) -> Any:
        return getattr(self._s, name)

    def confirm(self) -> None:
        if self._on_ok:
            self._on_ok()
        self.st["ok"] = True

    def step(self, screen: str, items: List[Dict[str, Any]], mem: Dict[str, Any]) -> Dict[str, Any]:
        st = self.st
        if st.get("ok") or mem.get("defeated"):
            return self._s.step(screen, items, mem)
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

    R.run_small_accounts(dev, claim=claim, release=lambda rec, ok: None, play=play, on_ok=on_ok, on_fail=on_fail,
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


def check_args(args: List[str]) -> None:
    CLI.check(args, ("--device", "--plan", "--stage", "--count", "--account"), ("--semi", CLI.KEEP), numbers=("--count",))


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
