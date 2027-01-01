"""
所有「每日任務」腳本共用的骨架（2026-11-11 從 farm_training／gacha_signin 抽出來）。

新增一個任務時只需要寫「畫面規則」（classify／step）和「一個帳號怎麼跑」（play），
換帳號、存回、同步、失敗處理、停止、節奏量測都用這裡的，不要再各抄一份。

- run_small_accounts：越獄小帳的「認領 → 換帳號 → 跑 → 存回 → 同步」迴圈
- Pacer：量每一步「點完到畫面變化」花多久，越獄手機自動縮短／拉長點擊後的等待
- note_untouched／note_end／end_line：停止原因記在共用的結束註記，日誌最後一行帶出來（指揮艙只顯示最後一行）
- make_log／jload／jsave／phone_reachable／others_running／guarded：零碎工具
"""
import datetime
import json
import os
import re
import subprocess
import threading
import time
import traceback
from typing import Any, Callable, Dict, List, Optional, Tuple

from ms.core import orbs as orb_ledger

from ms import ROOT as HERE
TW = datetime.timezone(datetime.timedelta(hours=8))
SMALLS = ("iphone8", "iphonexs")      # 2026-12-16 iPhone XS 取代 iPhone 7
PACE_JSON = os.path.join(HERE, "pace.json")       # 每台、每一步目前用的等待秒數（自動調整）
PACE_LOG = os.path.join(HERE, "pace.jsonl")       # 每次量測一行（tools/pace_report.py 讀）


# ---------- 零碎工具 ----------
def make_log(path: str, lock: Optional[threading.RLock] = None) -> Callable[[str], None]:
    lock = lock or threading.RLock()

    def log(msg: str) -> None:
        line = f"[{datetime.datetime.now(TW).strftime('%Y-%m-%d %H:%M:%S')}] {msg}"
        print(line, flush=True)
        with lock:
            with open(path, "a", encoding="utf-8") as f:
                f.write(line + "\n")
    return log


def jload(path: str, default: Any) -> Any:
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def jsave(path: str, data: Any) -> None:
    tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"     # 兩支腳本同時寫同一檔（pace.json）不會互相蓋到暫存檔
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def phone_reachable(name: str) -> bool:
    """小帳手機有沒有接上、SSH 通不通。"""
    import msctl
    p = msctl.PHONES.get(name)
    ids = subprocess.run(["idevice_id", "-l"], capture_output=True, text=True).stdout.split()
    if not p or p["udid"] not in ids:
        return False
    r = subprocess.run(["ssh", "-o", "ConnectTimeout=5", "-o", "BatchMode=yes", name, "echo ok"],
                       capture_output=True, text=True)
    return r.stdout.strip() == "ok"


SCRIPTS = ("farm_bond.py", "gacha_signin.py", "rename_accounts.py", "farm_training.py", "farm_event.py", "farm_coop.py", "fruit_top10.py")


def _ancestors() -> set:
    out, pid = set(), os.getpid()
    while pid > 1 and pid not in out:
        out.add(pid)
        r = subprocess.run(["ps", "-o", "ppid=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
        pid = int(r) if r.isdigit() else 0
    return out


def open_devices(names: List[str], log: Callable[[str], None], task: str = "") -> List[Any]:
    """打開這幾台裝置（各拿裝置鎖）。別的腳本正在用的那台略過，其他照常（2026-11-23 起各台可以各跑各的）。"""
    from ms.core.devices import devlock, open_device
    out = []
    for n in names:
        try:
            out.append(open_device(n, log, task))
        except devlock().Busy as e:
            log(f"[{n}] {e}，這次不用這台")
        except Exception as e:
            log(f"[{n}] 連不上，略過：{e}")
    return out


def others_running() -> List[str]:
    """還有哪些會用手機的腳本在跑（自己和啟動自己的 shell 不算）。"""
    mine = _ancestors()
    out = []
    for name in SCRIPTS:
        pat = r"[Pp]ython[0-9.]* .*" + re.escape(name)
        pids = [int(p) for p in subprocess.run(["pgrep", "-f", pat], capture_output=True, text=True).stdout.split()]
        if any(p not in mine for p in pids):
            out.append(name)
    return out


# ---------- 結束註記：日誌最後一行要說得出為什麼停 ----------
END_NOTES: List[str] = []
SKIPPED: List[str] = []       # 這一輪跳過的帳號（note_skip）
SKIPPED_BOTH: List[str] = []  # 其中兩台都有還沒同步的進度、要人工確認的
KEPT_TEXT = "手機上的存檔沒有覆蓋、沒有開打"      # 指揮艙靠「手機上的存檔沒有覆蓋」辨識，不可以改


def _short(text: Any, n: int = 120) -> str:
    s = " ".join(str(text).split())           # 有換行會把最後一行切開
    return s if len(s) <= n else s[:n - 1] + "…"


def note_end(dev_name: str, why: Any) -> None:
    note = f"{dev_name} {_short(why)}"
    if note not in END_NOTES:
        END_NOTES.append(note)


def note_crash(dev_name: str, e: Exception) -> None:
    """未預期的錯誤讓這台（或整輪）停下來；原因已經記過的（save_failed）不重複寫。"""
    if not getattr(e, "noted", False):
        note_end(dev_name, f"未預期的錯誤：{e}")


def note_untouched(dev_name: str, e: Exception, log: Callable[[str], None]) -> None:
    """switch 停下來（msctl.PhoneSaveChanged：沒有覆蓋、沒有開打）：寫日誌（原因＋接下來怎麼做），並記到結束註記。"""
    hint = getattr(e, "hint", "")
    log(f"[{dev_name}] 停止：{_short(e, 400)}" + (f"。{hint}" if hint else ""))
    note_end(dev_name, f"{KEPT_TEXT}：{_short(getattr(e, 'short', '') or e)}")


def note_skip(dev_name: str, path: str, e: Exception, log: Callable[[str], None]) -> None:
    """輪流換帳號時遇到「這台的是舊存檔」（PhoneSaveChanged.stale）：跳過、換下一個。呼叫的人不可以歸還認領（不然會一直領到同一個）。"""
    log(f"[{dev_name}] 跳過 {path}：{_short(e, 400)}。{getattr(e, 'hint', '')}")
    for names in (SKIPPED, SKIPPED_BOTH) if getattr(e, "both", False) else (SKIPPED,):
        if path not in names:
            names.append(path)


def end_note() -> str:
    """跳過不是停止：寫在「（停止：…）」前面、不用括號，指揮艙才不會把它當成停止原因。"""
    both = len(SKIPPED_BOTH)
    skip = (f"，跳過 {len(SKIPPED)} 個帳號（另一台打過、新存檔還沒同步過來；兩台都接上再開始"
            + (f"；其中 {both} 個兩台都有還沒同步的進度，需要人工確認" if both else "") + "）") if SKIPPED else ""
    return skip + (f"（停止：{'；'.join(END_NOTES)}）" if END_NOTES else "")


def end_line(title: str) -> str:
    """日誌最後一行，例如 end_line("訓練冒險結束")；有跳過的帳號、停止原因就接在後面。"""
    note = end_note()
    return f"===== {title}{note}{'' if note.endswith('）') else ' '}====="


# 這一輪兩台都不可以再領的帳號（存回失敗）：進度還在原本那台手機上，另一台的存檔是舊的，再打一次就會有兩份。
# 同一支腳本的兩台共用；claim_free 會擋，自己挑帳號的腳本（farm_bond、rename_accounts）挑的時候也要看。
NO_RECLAIM: set = set()


def mark_left(dev_name: str, phone: Any, path: str, log: Callable[[str], None]) -> None:
    """關遊戲、不存回之後，刪帳號記錄之前呼叫：記下離開時的存檔，下次才分得出是腳本留下的、還是有人動過。
    只能在「已經換進 path」之後用；打完卻存不回（進度還在手機上）不可以用。失敗只寫日誌。"""
    try:
        if hasattr(phone, "mark_left"):
            phone.mark_left(path)
    except Exception as e:
        log(f"[{dev_name}] 離開時的存檔沒記下來（下次換帳號可能會多停一次）：{e}")


def save_failed(dev_name: str, phone: Any, path: str, e: Exception, log: Callable[[str], None]) -> RuntimeError:
    """打完了、saveback 卻丟例外：進度還在手機上。呼叫的人不可以刪帳號記錄、不可以記離開紀錄（下次換帳號才擋得住覆蓋）。
    這一輪兩台都不會再領到這個帳號（NO_RECLAIM）：一定要在歸還認領之前呼叫。回傳說明原因的例外，給 on_fail 或往外丟。"""
    NO_RECLAIM.add(path)
    log(f"[{dev_name}] 打完了，但存回失敗，進度還在手機上：{path}（{_short(e)}）")
    note_end(dev_name, f"打完了但存回失敗，進度還在手機上：{path}")
    try:
        if phone.current_account() == (path, True):      # 其實換上去了，是之後的核對才斷線：另一台的就是舊的，要記待同步
            phone.mark_pending(path)
    except Exception:
        pass
    err: Any = RuntimeError(f"打完了，但存回失敗，進度還在手機上（{_short(e)}）")
    err.noted = True
    return err


def sync_before(log: Callable[[str], None]) -> None:
    """開始換帳號之前，把上次沒同步的存檔補上（兩台都接上才補得了）。失敗只寫日誌：這台的是舊存檔時 switch 照樣會擋。"""
    try:
        import msctl
        n = msctl.sync_pending(log_fn=log)
        if n:
            log(f"補同步了 {n} 個之前沒同步的存檔")
    except Exception as e:
        log(f"之前沒同步的存檔沒有補成：{e}")


def guarded(fn: Callable, log: Callable[[str], None]) -> Callable:
    def run(dev, *a: Any) -> None:
        try:
            fn(dev, *a)
        except Exception as e:
            log(f"[{dev.name}] 未預期的錯誤，這台停止：\n{traceback.format_exc()}")
            note_crash(dev.name, e)
            try:
                dev.keep("error")
            except Exception:
                pass
    return run


# ---------- 節奏量測與自動調整 ----------
class Pacer:
    """
    量「點完某一步之後，看第幾張畫面才變」，並調整這一步點完要等多久才看。

    - 第一張就變了：等待可以再短一點（-0.05 秒，最短 floor）
    - 第一張還沒變：看太早、白看一張（+0.10 秒，最長 base + 0.6）
    只影響「什麼時候看」，不影響「點哪裡」；同一點 2.5 秒內不重點的保護仍在各腳本裡。
    adaptive=False（iphone-use 裝置：截圖太密會發燙）只量測、等待固定用 base。
    """
    FLOOR = 0.3
    GIVE_UP_LOOKS = 6
    _lock = threading.RLock()

    def __init__(self, dev_name: str, base: float, adaptive: bool,
                 table_path: str = PACE_JSON, log_path: Optional[str] = PACE_LOG) -> None:
        self.dev, self.base, self.adaptive = dev_name, base, adaptive
        self.table_path, self.log_path = table_path, log_path
        self.pending: Optional[Dict[str, Any]] = None

    @staticmethod
    def label(why: str) -> str:
        """把點擊原因收成步驟名稱：去掉括號裡的細節與數字（關卡名、階級、第幾次）。"""
        s = re.split(r"[（(「]", why, 1)[0]
        return re.sub(r"\d+", "#", s).strip() or "?"

    def settle(self, step: str) -> float:
        if not self.adaptive:
            return self.base
        with self._lock:
            v = jload(self.table_path, {}).get(self.dev, {}).get(step)
        return min(max(float(v), self.FLOOR), self.base + 0.6) if isinstance(v, (int, float)) else self.base

    def tapped(self, why: str, key: Any) -> float:
        """剛點完一下：回傳要等幾秒再看畫面。key 是點之前那張畫面的指紋。"""
        step = self.label(why)
        s = self.settle(step)
        self.pending = {"step": step, "t": time.time(), "key": key, "looks": 0, "settle": s}
        return s

    def looked(self, key: Any) -> None:
        """每看完一張畫面呼叫一次。"""
        p = self.pending
        if not p:
            return
        p["looks"] += 1
        changed = key != p["key"]
        if not changed and p["looks"] < self.GIVE_UP_LOOKS:
            return
        self.pending = None
        first = changed and p["looks"] == 1
        self._record(p["step"], round(time.time() - p["t"], 2), p["looks"], changed, p["settle"])
        if self.adaptive and changed:
            new = p["settle"] - 0.05 if first else p["settle"] + 0.10
            new = round(min(max(new, self.FLOOR), self.base + 0.6), 2)
            if new != p["settle"]:
                with self._lock:
                    tab = jload(self.table_path, {})
                    tab.setdefault(self.dev, {})[p["step"]] = new
                    jsave(self.table_path, tab)

    def _record(self, step: str, dt: float, looks: int, changed: bool, settle: float) -> None:
        if not self.log_path:
            return
        row = {"t": datetime.datetime.now(TW).strftime("%m-%d %H:%M:%S"), "dev": self.dev, "step": step,
               "dt": dt, "looks": looks, "changed": changed, "settle": settle}
        with self._lock:
            with open(self.log_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")


# ---------- 小帳迴圈 ----------
class Stopped(Exception):
    """使用者按了停止：這個帳號不算失敗。"""


def run_small_accounts(dev, *, claim: Callable[[], Optional[Dict[str, Any]]],
                       release: Callable[[Dict[str, Any], bool], None],
                       play: Callable[[Any, Dict[str, Any]], Any],
                       on_ok: Callable[[Dict[str, Any], Any], Optional[bool]],
                       on_fail: Callable[[Dict[str, Any], Exception], str],
                       log: Callable[[str], None], stopped: Callable[[], bool],
                       stop_all: Callable[[], None], once: bool = False, limit: int = 0,
                       sync: Optional[Callable] = None, expected: Tuple[type, ...] = (),
                       boot_wait_s: float = 4.0, fail_stop_device_only: bool = False,
                       unclaim: Optional[Callable[[Dict[str, Any]], None]] = None, busy_wait_s: float = 30.0,
                       keep: Optional[Callable[[], bool]] = None, skip_stale: bool = False) -> None:
    """
    一台越獄小帳手機輪流處理帳號。

    claim()            認領下一個帳號 {"path", "name", ...}；沒有了回傳 None。可以帶 "if_changed"："stop"／"keep"
                       （msctl.Phone.switch：手機上的存檔在上次存回後有變動時停下來／沿用；沒帶＝stop）。
                       停下來時存檔、帳號記錄都不動（例外帶 untouched），release、on_fail 之後這台停止，不換下一個帳號；
                       原因由這裡寫日誌、記到結束註記（end_line），on_fail 不要把帳號記成失敗。沿用後失敗也不刪帳號記錄，下次照樣會停。
                       失敗／停止、關遊戲之後會記下離開時的存檔雜湊（mark_left），帳號記錄刪了也看得出有沒有人動過
    release(rec, ok)   這個帳號處理完（成功或失敗）時歸還認領
    play(dev, rec)     跑這個帳號；失敗就丟例外，回傳值交給 on_ok
    on_ok(rec, result) 已存回之後：記帳本、寫日誌。回傳 False＝整台到此為止（不同步、不歸還）
    on_fail(rec, exc)  已關遊戲、沒存回之後：記帳本、寫日誌。回傳
                       "count"（算一次失敗）／"reset"（不算，例如打輸）／"fatal"（這台停止）
    連續 3 次 "count" 就 stop_all()。收到停止（Stopped 或訊息是「已停止」）不呼叫 on_fail。
    打完卻存不回（saveback 丟例外）：進度還在手機上，帳號記錄留著、不記離開紀錄，on_fail 之後這台停止，下次換帳號會被擋下來；
    這一輪另一台也不會再領到它（NO_RECLAIM）。
    skip_stale         這個帳號在另一台打過、新存檔還沒同步過來：輪流換很多帳號的腳本給 True＝跳過它換下一個（不歸還認領、不呼叫 release／on_fail、
                       不算進 once／limit，最後一行寫跳過幾個）；指定帳號的不要給，會照「停下來」處理
    存回之後同步出錯：記「待同步」，照常往下；on_ok 丟例外：歸還認領、同步，再往外丟。
    unclaim(rec)       認領到的帳號正被別的腳本用（帳號鎖）：還回去、不算處理過。預設 release(rec, False)
    keep()             給了就不急著關遊戲（四台連線）：同一個帳號的遊戲還開著就直接沿用（rec["resumed"]=True）；
                       打完時 keep() 回 True 就開著存回＋同步（msctl.Phone.save_live，不穩定就照舊關遊戲存回），
                       再把遊戲留著。被停止、或例外帶 at_menu=True（怪物箱滿）時 keep() 回 True，也是先存回＋同步再留著
                       （2026-11-30：打完 4 場後怪物箱滿，沒存回就關遊戲，下次換帳號會用舊存檔蓋掉）。
                       其他出錯還是關遊戲、不存回（重開才救得回卡住的畫面），但會另外備份成「未確認」。沒給＝原本的行為。
    帳號鎖從換進帳號前一直拿到存回＋同步完；剩下的帳號都被別的腳本用時，每 busy_wait_s 秒再看一次。
    """
    if sync is None:
        import msctl
        sync = msctl.sync_after_saveback
    from ms.core.devices import devlock
    dl = devlock()
    task = orb_ledger.script_name()
    unclaim = unclaim or (lambda r: release(r, False))
    phone = dev.m
    just_saved, fails, n = False, 0, 0
    while not stopped():
        if limit and n >= limit:
            log(f"[{dev.name}] 已處理 {n} 個帳號，到上限")
            return
        rec, busy = claim_free(claim, unclaim, dl, task, dev.name)
        if not rec:
            if busy and not stopped():
                log(f"[{dev.name}] 剩下的 {len(busy)} 個帳號正被別的腳本用（{busy_text(busy)}），{busy_wait_s:.0f} 秒後再看")
                t_end = time.time() + busy_wait_s
                while time.time() < t_end and not stopped():
                    time.sleep(1)
                continue
            log(f"[{dev.name}] 沒有要處理的帳號了")
            return
        n += 1
        path = rec["path"]
        try:
            run_one_account(dev, rec, phone, just_saved, release=release, play=play, on_ok=on_ok, on_fail=on_fail,
                            log=log, stopped=stopped, sync=sync, expected=expected, boot_wait_s=boot_wait_s, keep=keep, skip_stale=skip_stale)
        except _Done as d:
            verdict = d.verdict
        finally:
            dl.unlock_account(path)       # 存回＋同步完（或失敗、關遊戲）才放帳號鎖
        if verdict == "stopped":
            return
        if verdict == "skip":
            n -= 1
            continue
        if verdict == "ok":
            just_saved, fails = True, 0
            if once:
                return
            continue
        if verdict == "end" or rec.get("untouched"):     # untouched：沒開打，不算連續失敗，只停這一台
            return
        just_saved = False
        fails = fails + 1 if verdict in ("count", "fatal") else 0
        if fails >= 3:
            if fail_stop_device_only:
                # 帳號各打各的（訓練冒險）：只停這一台，另一台照常（2026-11-21／22 iPhone 7 出錯把正常的 iPhone 8 一起停掉）
                log(f"[{dev.name}] 連續 3 個帳號出錯，這台先停（另一台繼續）")
                return
            log(f"[{dev.name}] 連續 3 個帳號出錯，全部停止")
            stop_all()
        if once or verdict == "fatal":
            return


class _Done(Exception):
    def __init__(self, verdict: str):
        self.verdict = verdict


def busy_text(busy: List[Dict[str, Any]]) -> str:
    return "、".join(sorted({f"{o.get('task') or '?'}" for _, o in busy}))


def claim_free(claim: Callable[[], Optional[Dict[str, Any]]], unclaim: Callable[[Dict[str, Any]], None],
               dl: Any, task: str, dev_name: str) -> Tuple[Optional[Dict[str, Any]], List[Tuple[Dict[str, Any], Dict[str, Any]]]]:
    """認領下一個「沒有被別的腳本用」的帳號並拿帳號鎖。回傳（帳號或 None、被別人用而跳過的 [(帳號, 誰在用)]）。
    這一輪不可以再領的（NO_RECLAIM）留著不還，claim 才會給下一個。"""
    seen = set()
    skipped: List[Tuple[Dict[str, Any], Dict[str, Any]]] = []
    rec = None
    try:
        while True:
            r = claim()
            if not r or r["path"] in seen:       # 留著不還還一直給同一個：沒有別的了
                break
            if r["path"] in NO_RECLAIM:
                seen.add(r["path"])
                continue
            if dl.lock_account(r["path"], task, dev_name):
                rec = r
                break
            skipped.append((r, dl.account_owner(r["path"]) or {}))   # 先留著（不還），claim 才會給下一個
    finally:
        for r, _ in skipped:
            unclaim(r)
    return rec, skipped


def _try_open(dev, fn: Callable[[str], bool], path: str, keep: Optional[Callable[[], bool]], log: Callable[[str], None]) -> bool:
    """keep() 同意才把遊戲留著（fn＝keep_open）；不同意、做不到或出錯都回 False（照舊處理）。不能拿來包 save_live。"""
    try:
        return bool(keep and keep() and fn(path))
    except Exception as e:
        log(f"[{dev.name}] 遊戲不能留著（{e}），照舊關遊戲")
        return False


def _backup_unsure(dev, path: str, phone: Any, log: Callable[[str], None]) -> None:
    try:
        phone.backup_unsure(path)
    except Exception as e:
        log(f"[{dev.name}] 備份未確認的存檔失敗：{e}")


def sync_safe(dev, path: str, phone: Any, sync: Callable[..., None], log: Callable[[str], None]) -> None:
    """已經存回之後的同步：出錯不影響這台，但一定要記「待同步」，不然另一台會拿舊存檔來打。"""
    try:
        sync(phone, path, log_fn=lambda m: log(f"[{dev.name}] {m}"))
    except Exception as e:
        log(f"[{dev.name}] 已存回，但同步出錯：{e}")
        try:
            phone.mark_pending(path)
        except Exception as e2:
            log(f"[{dev.name}] ！！待同步也沒記到，另一台先不要用 {path}：{e2}")
            note_end(dev.name, f"{path} 已存回，但沒同步、待同步也沒記到，另一台先不要用")


def _checkpoint(dev, rec: Dict[str, Any], phone: Any, proc: str, sync: Callable[..., None], log: Callable[[str], None]) -> None:
    """連打時每打完一場（確定在選單上）就開著存回＋同步：之後在房間或戰鬥中出錯，也不會掉前面的進度；
    中途被強制結束，別的腳本也不會在另一台拿到舊存檔。存不了或同步不了就丟例外（at_menu），不開下一場。"""
    path = rec["path"]
    try:
        for _ in range(5):
            first = not rec.get("ckpt")
            if phone.save_live(path, proc, backup=first):
                rec["ckpt"] = True
                phone.mark_pending(path)     # 一定要真的存回了才記：沒存回就記，之後會把這台的舊檔同步過去（2026-11-30 審查重現）
                sync(phone, path, log_fn=lambda m: log(f"[{dev.name}] {m}"), backup=first)
                if phone.unsynced(path):     # sync 會自己接住複製失敗，要看待同步清掉了沒
                    raise RuntimeError("這一場已存回，但還沒同步到另一台：不開下一場")
                return
            time.sleep(1)
        raise RuntimeError("遊戲一直在寫存檔，這一場沒有存回：不開下一場")
    except Exception as e:
        e.at_menu = True
        raise


def _save_and_keep(dev, path: str, phone: Any, proc: str, keep: Callable[[], bool], sync: Callable[..., None],
                   log: Callable[[str], None]) -> Tuple[str, bool]:
    """停在選單上（被停止、怪物箱滿）：開著存回＋同步，再把遊戲留著。不會改用 saveback。回傳 (結果, 有沒有存回)：
    kept＝留著了；close＝不在選單上或留不住（呼叫的人照舊關遊戲）；unsure＝不確定遊戲裡是不是這個帳號（不存回、不關）。"""
    if not proc or not keep():
        return "close", False
    saved = False
    try:
        for _ in range(3):                 # 遊戲剛好在寫檔就再試
            saved = phone.save_live(path, proc)
            if saved:
                break
    except Exception as e:
        log(f"[{dev.name}] 不確定遊戲裡還是不是 {path}：不存回、不同步（{e}）")
        return "unsure", False
    if saved:
        sync_safe(dev, path, phone, sync, log)
    else:
        log(f"[{dev.name}] 遊戲一直在寫存檔，這次沒有存回：{path}")
        _backup_unsure(dev, path, phone, log)
    return ("kept" if _try_open(dev, lambda a: phone.keep_open(a, proc), path, keep, log) else "close"), saved


def run_one_account(dev, rec, phone, just_saved, *, release, play, on_ok, on_fail, log, stopped, sync, expected,
                    boot_wait_s, keep=None, skip_stale=False) -> None:
    """處理一個帳號；結果用 _Done(verdict) 丟回：ok／stopped／skip（這台的是舊存檔）／end（on_ok 要這台停）／count／reset／fatal。"""
    path = rec["path"]
    log(f"[{dev.name}] ===== 帳號 {path} =====")
    proc = ""
    if True:
        try:
            rec["resumed"] = resumed = bool(keep) and phone.resume(path)
            if resumed:
                log(f"[{dev.name}] 遊戲還開著、就是這個帳號：直接沿用，不重開")
            else:
                rec["phone_save_kept"] = phone.switch(path, save_current=not just_saved, if_changed=rec.get("if_changed") or "stop") is True
                rec["switched"] = True
            orb_ledger.begin(dev, path)
            time.sleep(min(1.0, boot_wait_s) if resumed else boot_wait_s)
            if keep:
                # 記住這一次的遊戲程序：存回、留著之前都要還是同一個（中途被 MSSwitch 換帳號一定會重開遊戲）
                for _ in range(10):
                    proc = phone.game_proc()
                    if proc:
                        break
                    time.sleep(1)
                else:
                    raise RuntimeError("開了遊戲卻找不到遊戲程序")
                rec["checkpoint"] = lambda: _checkpoint(dev, rec, phone, proc, sync, log)
            result = play(dev, rec)
            if stopped():
                raise Stopped()
        except Exception as e:
            if skip_stale and getattr(e, "stale", False):
                note_skip(dev.name, path, e, log)
                raise _Done("skip")
            if getattr(e, "untouched", False):
                # 手機上的存檔不能覆蓋（msctl.PhoneSaveChanged）：不關遊戲、不刪帳號記錄（刪了就認不出手機上是誰）
                rec["untouched"] = True
                note_untouched(dev.name, e, log)
                release(rec, False)
                on_fail(rec, e)
                raise _Done("fatal")
            orb_ledger.end(dev)
            is_stop = isinstance(e, Stopped) or str(e) == "已停止"
            if not is_stop and expected and not isinstance(e, expected):
                log(f"[{dev.name}] 未預期的錯誤：\n{traceback.format_exc()}")
            how, saved = "close", False
            if keep and (is_stop or getattr(e, "at_menu", False)):
                how, saved = _save_and_keep(dev, path, phone, proc, keep, sync, log)
                e.saved = saved
            if how == "close":
                phone.kill_game()
            if rec.get("ckpt") and not saved:
                sync_safe(dev, path, phone, sync, log)    # 前面幾場存回過、還沒同步（複製的是帳號資料夾，不是遊戲裡的檔）
            if how == "kept":
                release(rec, False)
                log(f"[{dev.name}] {'收到停止' if is_stop else '停在選單上'}：{path} {'已存回，' if saved else ''}遊戲留著不關，下次直接沿用")
                raise _Done("stopped" if is_stop else on_fail(rec, e))
            if how == "unsure":
                _backup_unsure(dev, path, phone, log)
                try:
                    os.remove(phone.state)
                except OSError:
                    pass
                release(rec, False)
                raise _Done("stopped" if is_stop else on_fail(rec, e))
            if keep and proc and not saved:
                _backup_unsure(dev, path, phone, log)      # 這一輪打完的場次可能還沒存回，換帳號前先留一份
            if (rec.get("switched") or rec.get("resumed")) and not rec.get("phone_save_kept"):
                # 帳號記錄等一下就刪掉：先記下離開時的存檔，換下一個帳號才分得出是腳本留下的、還是使用者手動改過隊伍（2026-12-14）
                mark_left(dev.name, phone, path, log)
            if os.path.exists(phone.state) and not rec.get("phone_save_kept"):    # 沿用的存檔還沒存回：記錄留著，下次才擋得住覆蓋
                os.remove(phone.state)
            release(rec, False)
            if is_stop:
                log(f"[{dev.name}] 收到停止：{path} {'已存回、關遊戲' if saved else '關遊戲、不存回'}（不記失敗，下次照常處理）")
                raise _Done("stopped")
            raise _Done(on_fail(rec, e))
        orb_ledger.end(dev)
        live = False
        if keep and keep():
            try:
                live = phone.save_live(path, proc, backup=not rec.get("ckpt"))          # 開著存回；False＝帳號沒問題、只是檔案還在寫，照舊先關遊戲再存回
            except Exception as e:
                # 帳號可能換過、或查不到狀態：不能退回 saveback（它不查身分，會把別的帳號的存檔蓋進來，2026-11-30 審查重現）
                log(f"[{dev.name}] 不確定遊戲裡還是不是 {path}：不存回、不同步（{e}）")
                for undo in (lambda: phone.backup_unsure(path), lambda: os.remove(phone.state)):
                    try:
                        undo()
                    except Exception as e2:
                        log(f"[{dev.name}] 收尾：{e2}")
                if rec.get("ckpt"):
                    sync_safe(dev, path, phone, sync, log)
                release(rec, False)
                raise _Done(on_fail(rec, RuntimeError(f"打完了，但存回前{e}")))
        if not live:
            try:
                phone.saveback(path)
            except Exception as e:
                err = save_failed(dev.name, phone, path, e, log)      # 帳號記錄留著、不記離開紀錄
                release(rec, False)
                on_fail(rec, err)
                raise _Done("fatal")
        try:
            go_on = on_ok(rec, result)
        except Exception:
            sync_safe(dev, path, phone, sync, log)     # 已經存回了：另一台還是要拿到新的
            release(rec, True)
            raise
        if go_on is False:
            raise _Done("end")
        sync_safe(dev, path, phone, sync, log)
        if live and _try_open(dev, lambda a: phone.keep_open(a, proc), path, keep, log):
            log(f"[{dev.name}] 已存回，遊戲留著不關，下次直接沿用")
        release(rec, True)
        raise _Done("ok")
