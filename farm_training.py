"""
訓練冒險：單人打「NEW」的關卡（首次通關有寶珠），iPad／iPhone 8／iPhone 7／主手機 16 Pro Max 共用。

  python3 farm_training.py                         預設 iPad + iPhone 8
  python3 farm_training.py --devices iphone8       只用 iPhone 8（輪流刷小帳）
  python3 farm_training.py --devices ipad --once   只打一關（實測用）
  python3 farm_training.py --max 3                 每個帳號最多打 3 關
  python3 farm_training.py --devices iphone8 --accounts 1   小帳只刷 1 個帳號（實測用）
  python3 farm_training.py --recheck               連「已經沒有 NEW」的帳號也重新看一次
  python3 farm_training.py --devices iphone8 --only B43   只刷指定帳號（暱稱，逗號分隔）
  python3 farm_training.py --no-ss                 不自動放 Strike Shot（預設開；指揮艙「自動 SS」選「不放」時會帶這個）
  python3 farm_training.py --ss-mode stage2        SS 等第 2 段才放（off／stage1／stage2；指揮艙選「等 2 段」時會帶這個）
  停止：touch training.stop

- 越獄小帳（iPhone 8／7）：輪流切換「1 羈絆主力」「2 羈絆養成」的帳號；打到沒有 NEW、或第一次打輸就換下一個。
  打完存回並同步到另一台；打輸、出錯就關遊戲、不存回。手機上有還沒存回的變動（例如你手動換了隊伍）就停這一台，不覆蓋、不換下一個帳號。
- iPad、主手機：只打目前登入的帳號；打輸就停（不點接關，請手動處理）。
- **iPad 打完訓練冒險後，主選單的 SHORT CUT 會指到訓練冒險**，刷羈絆的房主靠 SHORT CUT 開時之間 壹：
  刷羈絆前要先在 iPad 手動開一次時之間 壹的房間（腳本結束時也會提醒）。
- 體力不夠：用體力罐（使用者 2026-11-08 同意），一場最多 3 罐；沒有體力罐就換下一個帳號。
- 規則：AGENTS.md（不花寶珠、不點獎勵關卡、每次點擊寫日誌、認不出就停）。
"""
import datetime
import hashlib
import json
import math
import os
import subprocess
import sys
import threading
import time
import traceback
from typing import Any, Dict, List, Optional, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import battle_eyes as BE  # noqa: E402,F401
import battle_view as V  # noqa: E402,F401
import bond_devices as D  # noqa: E402,F401
import bond_screens as S  # noqa: E402,F401
import shot_log  # noqa: E402,F401
import tactics as TC  # noqa: E402,F401
import training_screens as T  # noqa: E402
import account_runner as R  # noqa: E402
import battle_review  # noqa: E402
from account_runner import jload, jsave  # noqa: E402
from bond_devices import DECK_STRIP_Y, GAME_RECTS, MSCTL_DIR, TEAM_SLOTS_X, Device, open_device  # noqa: E402
from ms.battle.loop import (  # noqa: E402,F401   共用戰鬥 helper（2026-12-06 搬出；這裡保留原名，F.xxx 照舊可用、可 patch）
    AIM_FRESH_S, PULL, RoundFailed, deck_fractions, deck_slot, pull_deg, pull_points, semi_candidates, semi_shot)
from ms.battle import loop as _loop  # noqa: E402   單人主迴圈本體（2026-12-07 搬出）
from ms.battle import ss_mode as SSMODE  # noqa: E402   自動 SS 三段（off／stage1／stage2）
from ms.core import cli as CLI  # noqa: E402
from ms.screens import fruit as FR  # noqa: E402   英雄果實還沒選完的帳號不登入
from ms.battle.loop import (  # noqa: E402,F401   主迴圈的常數、STOP、接回用的 eyes 檔（同一個物件；F.xxx 照舊可讀）
    EYES_DIR, LOOK_MAX_S, NO_BASIS_S, NO_TURN_S, RESHOOT_S, ROUND_TIMEOUT_S, SHOT_MS, STOP, ZOOM_S, _play_stage,
    eyes_file, last_eyes_file, same_name)

LEDGER = os.path.join(HERE, "training_ledger.json")
LOG = os.path.join(HERE, "training.log")
STOPFILE = os.path.join(HERE, "training.stop")
ACCOUNTS_LIMIT = 0     # 小帳每台最多刷幾個帳號（0＝不限；--accounts）
AUTO_SS: Any = True    # 全自動 Strike Shot：False／True／"stage2"（ss_mode.to_field；預設 True＝1 段就放；--no-ss 關、--ss-mode 選段）。仍要 BOSS 戰、OK 亮、裝置量過 SS 位置才放（ms/battle/ss.py）
ONLY: List[str] = []   # 只刷這些帳號（暱稱完全相同，例：B43；--only B43,B13）。2026-12-05 使用者要先讓 B43 拿到神殿資格
ACCOUNTS_JSON = os.path.join(MSCTL_DIR, "accounts.json")
# EYES_DIR（接回用的 eyes 檔位置）、SHOT_MS～ROUND_TIMEOUT_S、STOP 在 ms.battle.loop（上面 re-export）
GROUPS = ("1 羈絆主力", "2 羈絆養成")
TW = datetime.timezone(datetime.timedelta(hours=8))


_lock = threading.RLock()
CLAIMED: set = set()


log =R.make_log(LOG, _lock)


def today() -> str:
    return datetime.datetime.now(TW).strftime("%Y-%m-%d")


def mark(key: str, **kw: Any) -> None:
    with _lock:
        led = jload(LEDGER, {})
        rec = led.setdefault(key, {})
        rec.update(kw, date=today(), time=datetime.datetime.now(TW).strftime("%m-%d %H:%M"))
        jsave(LEDGER, led)


def stopped() -> bool:
    return STOP.is_set() or os.path.exists(STOPFILE)


# ---------- 一關 ----------
def play_stage(dev: Device, mem_acc: Dict[str, Any], my_name: str = "", screens: Any = T,
               timeout_s: float = ROUND_TIMEOUT_S, stopped_fn: Any = None, log_fn: Any = None,
               paused_fn: Any = None, on_shot: Any = None, semi_fn: Any = None) -> str:
    """單人主迴圈（本體在 ms.battle.loop.play_stage，2026-12-07 搬出）綁上訓練冒險的預設值：
    畫面 training_screens、一關 ROUND_TIMEOUT_S、停止 training.stop（stopped）、日誌 training.log（log）。
    簽章、預設值和搬出前相同；fatal 時 set 的 STOP 和這裡的 STOP 是同一個物件。"""
    return _loop.play_stage(dev, mem_acc, my_name, screens=screens, timeout_s=timeout_s, stopped_fn=stopped_fn or stopped,
                            log_fn=log_fn or log, paused_fn=paused_fn, on_shot=on_shot, semi_fn=semi_fn)


# ---------- 帳號 ----------
def accounts_todo(recheck: bool) -> List[Dict[str, Any]]:
    acc = jload(ACCOUNTS_JSON, {})
    led = jload(LEDGER, {})
    out, lost, failed = [], [], []
    for path in sorted(acc):
        if not path.startswith(GROUPS):
            continue
        if ONLY and (acc[path].get("name") or "") not in ONLY:
            continue
        r = led.get(path, {})
        if r.get("status") == "no_new" and not recheck:
            continue
        if r.get("status") in ("lost", "no_stamina", "failed") and r.get("date") == today():
            continue
        # 打輸過的排後面：先掃完沒打過的，使用者再統一換輸隊的隊伍（2026-11-24）
        # 之前出錯（逾時等）的排最後：2026-11-25 B03、B13、B27 逾時排最前面，連 3 個出錯整台停，
        # 換過隊伍的打輸帳號一直輪不到（2026-11-27）
        st = r.get("status")
        (lost if st == "lost" else failed if st in ("failed", "fatal") else out).append(
            {"path": path, "name": acc[path].get("name") or ""})
    return out + lost + failed


FRUIT_TOLD: set = set()       # 已經寫過日誌的「英雄果實還沒選完」帳號


def fruit_pending(path: str) -> bool:
    """刷神殿的果實還沒選完的帳號不登入（登入會把果實按掉），跳過、換下一個。標記檔讀不出來時每個帳號都跳過。"""
    bad = FR.pending_text(path)
    if bad and path not in FRUIT_TOLD:
        FRUIT_TOLD.add(path)
        log(f"跳過 {path}：{bad}")
        if (FR.pending_get(path) or {}).get("unreadable"):
            R.note_end("訓練冒險", "英雄果實標記檔讀不出來，全部先不打")
    return bool(bad)


def claim(recheck: bool) -> Optional[Dict[str, Any]]:
    with _lock:
        for r in accounts_todo(recheck):
            if r["path"] not in CLAIMED and not fruit_pending(r["path"]):
                CLAIMED.add(r["path"])
                return r
    return None


def play_account(dev: Device, key: str, name: str, max_n: int, once: bool) -> Tuple[str, int, Dict[str, Any]]:
    """同一個帳號一直打到沒有 NEW（或到上限）。回傳（狀態、打了幾關、帳號記憶）。打輸、出錯丟 RoundFailed。"""
    last = jload(LEDGER, {}).get(key, {})
    # ss：全自動 Strike Shot（訓練冒險沒有關卡檔；預設開，--no-ss 關；仍要 BOSS 戰、OK 亮、裝置量過 SS 位置才放，見 ms/battle/ss.py）
    mem_acc: Dict[str, Any] = {"key": key, "resume_risk": last.get("status") in ("lost", "failed", "fatal") and last.get("safe") is not True,
                               "ss": SSMODE.to_field(SSMODE.normalize(AUTO_SS))}   # False／True／"stage2"（ss.py 用 ss_mode.normalize 分三段；stage2 要 hud 連續兩張 ok2）
    clears = 0
    while not stopped():
        r = play_stage(dev, mem_acc, name)
        if r == "no_new":
            return "no_new", clears, mem_acc
        clears += 1
        mem_acc["tried"] = []           # 打完一關，清單會解鎖新的區域
        mem_acc["resume_risk"] = False
        mem_acc.pop("no_new_once", None)
        mark(key, clears_total=jload(LEDGER, {}).get(key, {}).get("clears_total", 0) + 1, last="cleared")
        if once or (max_n and clears >= max_n):
            return "partial", clears, mem_acc
    return "partial", clears, mem_acc


def small_loop(dev: Device, max_n: int, once: bool, recheck: bool) -> None:
    """越獄小帳：輪流換帳號。換帳號、存回、同步、失敗處理都在 account_runner.run_small_accounts。"""
    def release(rec: Dict[str, Any], ok: bool) -> None:
        if ok:
            return          # 打完的這一輪不再領（到 --max 上限的還有 NEW，還回去會一直換回來打）
        with _lock:
            CLAIMED.discard(rec["path"])

    def play(dev: Device, rec: Dict[str, Any]) -> Tuple[str, int]:
        status, clears, mem_acc = play_account(dev, rec["path"], rec["name"], max_n, once)
        if stopped():
            raise RoundFailed("已停止")      # 停止時還沒核對到暱稱，不算這個帳號失敗（2026-11-08 A03 被誤記失敗）
        if not mem_acc.get("name_ok"):
            raise RoundFailed("沒有核對到遊戲裡登入的暱稱，不存回")
        return status, clears

    def on_ok(rec: Dict[str, Any], result: Tuple[str, int]) -> None:
        status, clears = result
        mark(rec["path"], status=status, clears=clears)
        log(f"[{dev.name}] 帳號 {rec['path']} 完成：打了 {clears} 關（{'已經沒有 NEW' if status == 'no_new' else '到上限'}）")

    def on_fail(rec: Dict[str, Any], e: Exception) -> str:
        if getattr(e, "untouched", False):       # 手機上的存檔沒有覆蓋、沒開打：帳號狀態照舊（原因由 runner 記）
            return "fatal"
        kind = "no_stamina" if "體力罐" in str(e) else getattr(e, "kind", "failed")
        log(f"[{dev.name}] {'打輸了' if kind == 'lost' else '失敗'}：{e}（關遊戲、不存回）")
        mark(rec["path"], status="lost" if kind == "lost" else kind, reason=str(e), safe=getattr(e, "safe", False))
        return "fatal" if kind == "fatal" else "reset" if kind in ("lost", "no_stamina") else "count"

    R.run_small_accounts(dev, claim=lambda: claim(recheck), release=release, play=play, on_ok=on_ok, on_fail=on_fail,
                         log=log, stopped=stopped, stop_all=STOP.set, once=once, limit=ACCOUNTS_LIMIT,
                         expected=(RoundFailed,), fail_stop_device_only=True, skip_stale=True)


def single_loop(dev: Device, max_n: int, once: bool) -> None:
    """iPad、主手機：不切帳號，只打目前登入的帳號。"""
    key = f"device:{dev.name}"
    try:
        status, clears, _ = play_account(dev, key, "", max_n, once)
    except RoundFailed as e:
        if str(e) == "已停止":
            log(f"[{dev.name}] 收到停止")
            return
        log(f"[{dev.name}] {'打輸了，停在這裡（不點接關，請手動處理）' if e.kind == 'lost' else '失敗'}：{e}")
        mark(key, status=e.kind, reason=str(e), safe=e.safe)
        return
    mark(key, status=status, clears=clears)
    log(f"[{dev.name}] 完成：打了 {clears} 關（{'已經沒有 NEW' if status == 'no_new' else '到上限'}）")
    if dev.name == "ipad" and clears:
        log("[ipad] 提醒：SHORT CUT 現在指到訓練冒險；刷羈絆前請先在 iPad 手動開一次時之間 壹的房間")


def check_args(args: List[str]) -> None:
    CLI.check(args, ("--devices", "--max", "--accounts", "--only", "--ss-mode"), ("--once", "--recheck", "--no-ss"),
              numbers=("--max", "--accounts"))


def main() -> None:
    args = sys.argv[1:]
    check_args(args)
    devs = args[args.index("--devices") + 1].split(",") if "--devices" in args else ["ipad", "iphone8"]
    max_n = int(args[args.index("--max") + 1]) if "--max" in args else 0
    once, recheck = "--once" in args, "--recheck" in args
    global ACCOUNTS_LIMIT, AUTO_SS
    ACCOUNTS_LIMIT = int(args[args.index("--accounts") + 1]) if "--accounts" in args else 0
    ss_arg = args[args.index("--ss-mode") + 1] if "--ss-mode" in args and args.index("--ss-mode") + 1 < len(args) else None
    if ss_arg is not None and SSMODE.parse(ss_arg) is None:
        log(f"--ss-mode 只能是 off、stage1、stage2（收到 {ss_arg}），不啟動")
        return
    AUTO_SS = False if "--no-ss" in args else SSMODE.to_field(SSMODE.normalize(ss_arg))
    if "--only" in args:
        ONLY[:] = [x for x in args[args.index("--only") + 1].split(",") if x]
        acc = jload(ACCOUNTS_JSON, {})
        names = {(v.get("name") or "") for v in acc.values()}
        bad = [x for x in ONLY if x not in names]
        if not ONLY or bad:
            log(f"--only 找不到這些帳號：{'、'.join(bad) or '（空的）'}，不啟動")
            return
    if os.path.exists(STOPFILE):
        os.remove(STOPFILE)
    began = time.time()
    log(f"===== 訓練冒險開始：{'、'.join(devs)}" + (f"，每個帳號最多 {max_n} 關" if max_n else "") + (" ，只打一關" if once else "") + ("" if AUTO_SS is True else ("，不自動放 SS" if AUTO_SS is False else "，SS 等 2 段")) + " =====")
    threads, devs_open = [], []
    for n in devs:
        if n not in GAME_RECTS:
            log(f"不認得的裝置：{n}")
            continue
        got = R.open_devices([n], log)     # 別的腳本正在用這台就略過（裝置鎖）
        if not got:
            continue
        D.guard_device(got[0])             # iPad：點擊、拉弓前先查前景是不是怪物彈珠
        devs_open.append(got[0])
    if any(d.can_switch for d in devs_open):
        R.sync_before(log)
    for dev in devs_open:
        target = R.guarded(small_loop if dev.can_switch else single_loop, log)
        extra = (max_n, once, recheck) if dev.can_switch else (max_n, once)
        th = threading.Thread(target=target, args=(dev, *extra), daemon=True)
        th.start()
        threads.append((th, dev))
    try:
        while any(th.is_alive() for th, _ in threads):
            if os.path.exists(STOPFILE):
                STOP.set()
            time.sleep(1)
    except KeyboardInterrupt:
        STOP.set()
    for th, dev in threads:
        th.join(15)
        try:
            dev.close()
        except Exception:
            pass
    battle_review.log_batch(began, log)
    log(R.end_line("訓練冒險結束"))


if __name__ == "__main__":
    main()
