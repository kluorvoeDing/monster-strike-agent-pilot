"""主手機、iPad 的「連接／關閉」（2026-12-22 使用者要求：想接的時候接得上，不想接的時候不要一直問密碼）。

為什麼要有這一層：iphone-use 的 launchd 服務（com.leeguoo.iphone-use.runner，KeepAlive）只要還開著就無限重試，手機一接上就要密碼。
所以主手機只有使用者按「連接」才開，連不上、斷線、用完都要用官方的 pause 把那個服務關掉，不留下會自己重試的東西。

給腳本用：
  intent("main16pm")            使用者要不要主手機（False 就完全不要碰主手機，也不要送重連）
  give_up("main16pm", "原因")    腳本連不上主手機、要放棄時：關掉服務，不再問密碼（iPad 不做事）
指揮艙用：status、connect、renew、disconnect、watch_once。

狀態存在 phone_link.json（MS_PHONE_LINK 可以指到別的檔）。測試環境（有設 MS_PHONE_LINK／MS_CONSOLE_DATA／MS_LOCK_DIR，或正在跑 test_*.py）
一律不執行任何真的外部指令：測試要自己把 _run、_spawn 換成假的。
"""
import calendar
import contextlib
import fcntl
import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
HOME = os.path.expanduser("~")
MSCTL_DIR = os.path.join(os.path.dirname(os.path.dirname(ROOT)), "msctl")
CLI = os.path.join(HOME, ".local/bin/iphone-use")
MAIN = "main16pm"
# usb_only：iPad 的 iphone-use 設定是 IPU_RUNNER_TRANSPORT=usb，只有 Wi-Fi 接不上
DEVICES: Dict[str, Dict[str, Any]] = {
    MAIN: {"instance": "default", "label": "主手機", "udid": "00008140-000A7C592133001C", "usb_only": False,
           "dir": os.path.join(HOME, ".iphone-use"), "job": "com.leeguoo.iphone-use.runner"},
    "ipad": {"instance": "ipad", "label": "iPad", "udid": "00008027-000170E83CF0402E", "usb_only": True,
             "dir": os.path.join(HOME, ".iphone-use/instances/ipad"), "job": "com.leeguoo.iphone-use.runner.ipad"}}
PROFILE = "runner-build/Build/Products/Debug-iphoneos/iPhoneUse-Runner.app/embedded.mobileprovision"
PROFILE_DIR = os.path.join(HOME, "Library/Developer/Xcode/UserData/Provisioning Profiles")
BACKUP_DIR = os.path.join(HOME, ".iphone-use-renew/backup")
RUNNER_ID = ".com.leeguoo.iphone-use.runner."
OWNER = "ms-bond"                                      # 腳本用的擁有者（ms.core.devices.iphone_use_owner）
IPAD_OWNERS = re.compile(r"mcp-[0-9]+|ms-bond")        # iPad 可以沿用的擁有者（和指揮艙啟動腳本同一套）
RENEW_BELOW_H = 24.0      # 剩不到這麼久，連接時先續簽
SETUP_SECS = 300.0        # 續簽最多等多久
GONE_SECS = 10.0          # 連上之後不能操作多久就當作使用者關掉了；iPad 也要持續這麼久才算真的不能操作
SCRIPT_SECS = 90.0        # 腳本正拿著主手機、自己在重連時，寬限到這麼久
FRESH_H = 144.0           # 簽署剩超過 6 天＝剛續過（一份 7 天）
STRAY_SECS = 30.0         # 沒有要連主手機，服務卻開著、沒人在用這麼久就停掉
STRAY_EVERY = 10.0        # 沒有要連時多久看一次 launchd（不查手機）
UNLOCK = ("locked", "locked_after_restart", "needs_passcode_on_phone", "automation_mode_disabled", "automation_not_allowed")

_progress: Dict[str, Tuple[str, str]] = {}             # {裝置: (state, text)}：這個程式正在連接
_present: Dict[str, Tuple[float, Optional[bool]]] = {}
_pause_lock = threading.Lock()
_now, _sleep = time.time, time.sleep                   # 測試換成假時鐘


# ---------- 外部指令（全部經過這兩個） ----------
def sandboxed() -> bool:
    return any(os.environ.get(k) for k in ("MS_PHONE_LINK", "MS_CONSOLE_DATA", "MS_LOCK_DIR")) or \
        os.path.basename(sys.argv[0] or "").startswith(("test_", "_tmp"))


def _env(name: str, owner: str = "", **extra: str) -> Dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k not in ("IPHONE_USE_INSTANCE", "IPHONE_USE_OWNER")}
    if DEVICES[name]["instance"] != "default":
        env["IPHONE_USE_INSTANCE"] = DEVICES[name]["instance"]
    if owner:
        env["IPHONE_USE_OWNER"] = owner
    return {**env, **extra}


def _run(args: List[str], env: Optional[Dict[str, str]] = None, timeout: float = 5.0) -> Tuple[int, str]:
    """跑完才回 (結束碼, 輸出)。測試環境不執行。"""
    if sandboxed():
        raise RuntimeError("測試環境不執行真的指令")
    r = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace", timeout=timeout, env=env)
    return r.returncode, r.stdout


class Job:
    """在背景跑、可以隨時問結果或停掉的指令（自己一個程序群組，停的時候子程序一起停）。"""

    def __init__(self, args: List[str], env: Dict[str, str]) -> None:
        self.f = tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace")
        self.p = subprocess.Popen(args, env=env, stdin=subprocess.DEVNULL, stdout=self.f, stderr=subprocess.STDOUT, start_new_session=True)

    def rc(self) -> Optional[int]:
        return self.p.poll()

    def out(self) -> str:
        with contextlib.suppress(OSError, ValueError):
            return os.pread(self.f.fileno(), 1 << 20, 0).decode("utf-8", "replace")
        return ""

    def stop(self) -> None:
        for sig, wait in ((15, 15), (9, 3)):           # 先好好停：setup 收到 TERM 會還原原本的服務設定
            if self.p.poll() is not None:
                return
            with contextlib.suppress(OSError):
                os.killpg(self.p.pid, sig)
            with contextlib.suppress(subprocess.TimeoutExpired):
                self.p.wait(wait)


def _spawn(args: List[str], env: Dict[str, str]) -> Job:
    if sandboxed():
        raise RuntimeError("測試環境不執行真的指令")
    return Job(args, env)


# ---------- 使用者要不要主手機 ----------
def path() -> str:
    if os.environ.get("MS_PHONE_LINK"):
        return os.environ["MS_PHONE_LINK"]
    if os.environ.get("MS_CONSOLE_DATA") or not sandboxed():
        return os.path.join(os.environ.get("MS_CONSOLE_DATA") or ROOT, "phone_link.json")
    return os.path.join(os.environ.get("MS_LOCK_DIR") or tempfile.gettempdir(), f"phone_link_{os.getpid()}.json")      # 測試：不寫正式的


def _load() -> Dict[str, Any]:
    try:
        with open(path(), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def record(name: str) -> Dict[str, Any]:
    """{on, why, ts, up}；up＝這次有真的連上過。沒有紀錄就是空的。"""
    r = _load().get(name)
    return r if isinstance(r, dict) else {}


def intent(name: str) -> bool:
    """使用者要不要這台（主手機）。沒有紀錄、檔案壞掉＝不要。"""
    return record(name).get("on") is True


def ticket(name: str) -> int:
    """按過幾次「關閉」（記在檔案，別的程式關的也算）。按「連接」的當下記住，之後變了＝中途有人關閉，這次就不連了。"""
    n = record(name).get("seq")
    return n if type(n) is int else 0


def set_intent(name: str, on: bool, why: str = "", up: Optional[bool] = None, since: Optional[int] = None) -> bool:
    """since：只有從那時候到現在都沒有人按過關閉才寫（判斷和寫入在同一把鎖裡）；有人關過就不寫，回 False。"""
    with open(path() + ".lock", "w") as lk:            # 腳本和指揮艙都會寫：讀、改、寫要一起
        fcntl.flock(lk, fcntl.LOCK_EX)
        d = _load()
        old = d.get(name) if isinstance(d.get(name), dict) else {}
        seq = old.get("seq") if type(old.get("seq")) is int else 0
        if since is not None and seq != since:
            return False
        keep_up = bool(on and old.get("on") and old.get("up")) if up is None else bool(on and up)
        d[name] = {"on": bool(on), "why": why, "ts": _now(), "up": keep_up, "seq": seq + (not on)}
        tmp = f"{path()}.{os.getpid()}.{threading.get_ident()}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False)
        os.replace(tmp, path())
    return True


@contextlib.contextmanager
def _busy(name: str):
    """同一台同時只能有一個連接／續簽（指揮艙和腳本是不同程式，用檔案鎖）。拿到回 True，別人在連回 False。"""
    with open(f"{path()}.{name}.lock", "w") as lk:
        try:
            fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            yield False
            return
        yield True                                     # 檔案關掉（程式死掉也算）就放開


def connecting(name: str) -> bool:
    with _busy(name) as mine:
        return not mine


# ---------- 查狀態（唯讀） ----------
def raw_status(name: str) -> Optional[Dict[str, Any]]:
    """iphone-use status --json；查不到回 None。不能操作時結束碼不是 0，但 JSON 照樣有。"""
    try:
        st = json.loads(_run([CLI, "status", "--json"], _env(name), 3.0)[1])
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(st, dict) or not isinstance(st.get("drivable"), bool):
        return None
    st["locked"] = bool(st.get("locked") or st.get("runner_locked"))
    return st


def present(name: str, max_age: float = 4.0) -> Optional[bool]:
    """實體上接得到嗎：USB，或 devicectl 看得到的 Wi-Fi（iPad 只算 USB）。查不到回 None。
    不看 iphone-use 的 setup_blocked_on：pause 之後它會停在舊值 not_connected。"""
    hit = _present.get(name)
    if hit and 0 <= _now() - hit[0] < max_age:
        return hit[1]
    udid, got = DEVICES[name]["udid"], None
    tmp = os.path.join(tempfile.gettempdir(), f"ms_devicectl_{os.getpid()}_{threading.get_ident()}.json")
    try:
        _run(["/usr/bin/xcrun", "devicectl", "list", "devices", "--json-output", tmp], None, 8.0)
        with open(tmp, encoding="utf-8") as f:
            got = _in_devicectl(json.load(f), udid, DEVICES[name]["usb_only"])
    except Exception:  # noqa: BLE001
        got = None
    finally:
        with contextlib.suppress(OSError):
            os.remove(tmp)
    if got is not True:
        with contextlib.suppress(Exception):
            rc, out = _run([shutil.which("idevice_id") or "/opt/homebrew/bin/idevice_id", "-l"], None, 4.0)
            if rc == 0:
                got = udid in out.split() or (False if DEVICES[name]["usb_only"] else got)      # 主手機可能是走 Wi-Fi：USB 沒有不代表不在
    _present[name] = (_now(), got)
    return got


def _in_devicectl(d: Any, udid: str, usb_only: bool) -> bool:
    """沒接上的也會列出來（tunnelState=unavailable、沒有 transportType），不能只看有沒有列。"""
    for x in d["result"]["devices"]:
        if (x.get("hardwareProperties") or {}).get("udid") == udid:
            c = x.get("connectionProperties") or {}
            return c.get("tunnelState") != "unavailable" and c.get("transportType") in (("wired",) if usb_only else ("wired", "localNetwork"))
    return False


def supervisor(name: str) -> str:
    """自動重試的服務開著嗎：on／off，查不到回 ''。"""
    try:
        rc, out = _run(["/bin/launchctl", "print-disabled", f"gui/{os.getuid()}"], None, 5.0)
    except Exception:  # noqa: BLE001
        return ""
    if rc != 0:
        return ""
    m = re.search(r'"' + re.escape(DEVICES[name]["job"]) + r'"\s*=>\s*(\w+)', out)
    return "off" if m and m.group(1) in ("disabled", "true") else "on"


def _plist_of(file: str) -> Dict[str, Any]:
    """mobileprovision 裡的 plist（外面包一層簽章，內容是明文）。"""
    with open(file, "rb") as f:
        b = f.read()
    return plistlib.loads(b[b.index(b"<?xml"):b.index(b"</plist>") + 8])


def cert_expiry(name: str) -> Optional[float]:
    """簽署的到期時間（epoch 秒），讀不到回 None。"""
    try:
        return float(calendar.timegm(_plist_of(os.path.join(DEVICES[name]["dir"], PROFILE))["ExpirationDate"].timetuple()))
    except Exception:  # noqa: BLE001
        return None


def cert_left_h(name: str) -> Optional[float]:
    """簽署還剩幾小時（負的＝已過期），讀不到回 None。"""
    exp = cert_expiry(name)
    return None if exp is None else (exp - _now()) / 3600


def _lease(st: Optional[Dict[str, Any]]) -> Tuple[str, float]:
    """現在握著這台的 (擁有者, 剩幾秒)；沒人握著回 ('', 0)。"""
    owner, left = (st or {}).get("owner"), (st or {}).get("owner_lease_remaining_secs")
    return (owner.strip(), float(left)) if isinstance(owner, str) and owner.strip() and type(left) in (int, float) and left > 0 else ("", 0.0)


def _ok(st: Optional[Dict[str, Any]]) -> bool:
    return bool(st and st["drivable"] and not st["locked"] and not st.get("releasing"))


def holder(name: str) -> str:
    """現在握著這台的別人（不是我們的腳本）；沒有回 ''。關閉前要先問。"""
    who = _lease(raw_status(name))[0]
    return "" if who == OWNER else who


def settled(name: str, cancelled: Callable[[], bool] = lambda: False) -> str:
    """現在到底能不能操作："ok"／"down"（連續讀到、持續約 10 秒都不能操作）／"unknown"。
    查不到狀態、畫面暫時讀不到（degraded）都不算不能操作，而且要重新計時。iPad 要動它之前一定先問這個。"""
    t0, since, reads = _now(), None, 0
    while _now() - t0 <= 30 and not cancelled():
        st = raw_status(name)
        if _ok(st):
            return "ok"
        if st is None or st.get("device_state") == "degraded":
            since, reads = None, 0
        else:
            since, reads = _now() if since is None else since, reads + 1
            if reads >= 4 and _now() - since >= GONE_SECS:
                return "down"
        _sleep(2.5)
    return "unknown"


def _devlock() -> Any:
    if MSCTL_DIR not in sys.path:
        sys.path.append(MSCTL_DIR)
    import devlock
    return devlock


def _script_using(name: str) -> bool:
    """有我們的腳本正拿著這台的裝置鎖嗎（只查，不拿）。查不到當作沒有。"""
    if sandboxed() and not os.environ.get("MS_LOCK_DIR"):
        return False                                   # 測試不看正式的鎖
    try:
        return _devlock().device_owner(name) is not None
    except Exception:  # noqa: BLE001
        return False


def _trying(st: Dict[str, Any]) -> bool:
    return bool(st.get("reconnecting") or st.get("warming"))


def _wants_person(st: Dict[str, Any]) -> bool:
    return bool(st["locked"] or st.get("setup_phase") == "lock-wait" or st.get("setup_blocked_on") in UNLOCK)


def _blocked_text(st: Dict[str, Any]) -> str:
    """setup_blocked_on → 給使用者看的原因（呼叫端要先確定不是舊值）。"""
    why = str(st.get("setup_blocked_on") or "")
    if _wants_person(st):
        return "手機沒有解鎖或沒有輸入密碼"
    return {"not_connected": "手機沒有接上", "usb": "手機沒有接 USB", "trust": TRUST, "account": LOGIN, "warp": PROXY, "proxy": PROXY,
            "xcode_too_old": "Xcode 太舊，不支援這台手機的 iOS", "ddi": "開發者映像檔掛不上，請重開手機再試",
            "ddi_needs_reboot": "要先把手機重新開機", "wifi_automation_refused": "這台要接 USB 線才能連"}.get(why, "")


def status(name: str) -> Dict[str, Any]:
    """state：connected／connecting／need_unlock／off／absent／expired／error；text：一句話。
    主手機沒有要連的時候（intent=off）不查 devicectl。released 又沒有在重連時，setup_blocked_on 是上次留下的，不看。"""
    st, left, sup = raw_status(name), cert_left_h(name), supervisor(name)
    prog, rec, idle_ok = _progress.get(name), record(name), name == MAIN and not intent(name)
    who = DEVICES[name]["label"] if name == "ipad" else "手機"

    def pick() -> Tuple[str, str]:
        if st and st["locked"] and not st.get("released") or st and _trying(st) and _wants_person(st):
            return "need_unlock", f"請解鎖{who}、輸入密碼"
        if prog:                                       # 續簽時手機可能還連著：先顯示正在做的事
            return prog
        if _ok(st):
            return "connected", "已連接"
        if st is None:
            return "error", "查不到狀態（iphone-use 沒有回應）"
        if _trying(st):
            return "connecting", "連接中…"
        if left is not None and left <= 0:
            return "expired", "簽署已過期，按連接會先續簽"
        if not idle_ok and present(name) is False:
            return "absent", "沒有接上 USB" if DEVICES[name]["usb_only"] else "沒有接上（USB 或同一個 Wi-Fi）"
        if not st.get("released") and sup != "off":
            why = _blocked_text(st)
            if why and st.get("setup_blocked_on") != "not_connected":
                return "error", why
        return "off", str(rec.get("why") or "") if name == MAIN and rec.get("why") else "沒有連接"
    state, text = pick()
    return {"state": state, "text": text, "cert_left_h": None if left is None else round(left, 1), "released": bool(st and st.get("released")),
            "supervisor": sup, "intent": intent(name)}


# ---------- 失敗原因 ----------
LOGIN = "Xcode 的 Apple ID 登入失效：打開 Xcode › Settings › Accounts 重新登入"
TRUST = "手機還沒信任開發者憑證：設定 › 一般 › VPN 與裝置管理 › 信任"
PROXY = "網路代理或 VPN 擋住了，先關掉再試"
# 建置紀錄（build log）只看這幾種；其他字在正常的紀錄裡也會出現
_BUILD_REASONS = (("iOS [\\d.]+ is not installed", "Xcode 少了 iOS 元件：打開 Xcode › Settings › Components 安裝 iOS，再試一次"),
                  ("No Accounts?\\b|No Account for Team|Unable to log in|session has expired|[Ii]nvalid credentials|sign in with your Apple", LOGIN),
                  ("errSecInteractionNotAllowed|User interaction is not allowed", "Mac 的鑰匙圈鎖住了：先解鎖 Mac"),
                  ("Could not resolve host|NSURLErrorDomain|Internet connection|network connection", "Mac 沒有網路，連不到 Apple"))
_REASONS = (("driven by session|phone_owned", "正被別的工作階段使用，等它結束再試"),
            *_BUILD_REASONS,
            ("provisioning profile", "拿不到 Apple 的描述檔：打開 Xcode › Settings › Accounts 重新整理帳號，再試一次"),
            ("not trusted|VPN & Device Management", TRUST),
            ("isn't connected|not currently connected|not on USB|did not come back", "手機沒有接上"),
            ("stayed locked|passcode|UI [Aa]utomation|locked", "手機沒有解鎖或沒有輸入密碼"),
            ("proxy|WARP", PROXY), ("timed out|readiness|exited before", "手機上的服務啟動不了，拔線重接再試"))


def failure_reason(out: str, build_log: str = "") -> str:
    """setup 輸出最後一條 ✗（含它下面縮排的說明）→ 繁中原因。描述檔或建置失敗時再看建置紀錄，分得出是缺 iOS 元件、登入還是網路。"""
    lines = re.sub(r"\x1b\[[0-9;]*m", "", out).splitlines()
    at = [i for i, ln in enumerate(lines) if ln.lstrip().startswith("✗")]
    if not at:
        return ""
    msg = [lines[at[-1]].lstrip()[1:].strip()]
    for ln in lines[at[-1] + 1:]:
        if not ln.startswith("   "):
            break
        msg.append(ln.strip())
    text = " ".join(msg)

    def zh(s: str, only: Any = _REASONS) -> str:
        return next((t for pat, t in only if re.search(pat, s)), "")
    if build_log and re.search("provisioning profile|build-for-testing failed", text):
        with contextlib.suppress(OSError):
            with open(build_log, "rb") as f:
                f.seek(max(0, os.path.getsize(build_log) - 40000))
                deep = zh(f.read().decode("utf-8", "replace"), _BUILD_REASONS)
            if deep:
                return deep
    return zh(text) or text[:80]


# ---------- 關閉 ----------
def _pause(name: str, log: Callable[[str], None] = lambda m: None) -> bool:
    """官方 pause：停掉手機上的服務、把會自動重試的 launchd 服務設成停用。回傳有沒有確認停用。"""
    d = DEVICES[name]
    with _pause_lock:
        st = raw_status(name)
        if supervisor(name) == "off" and st and not st["drivable"] and not _trying(st):
            return True                                # 已經停好了
        for _ in range(2):
            try:
                rc, out = _run(["/bin/bash", os.path.join(d["dir"], "setup-runner.sh"), "pause"], _env(name, _lease(st)[0] or OWNER, IPHONE_USE_INSTANCE=d["instance"]), 45.0)
                log(f"[{name}] 停止自動重連（結束碼 {rc}）" + (f"：{failure_reason(out)}" if rc else ""))
            except Exception as e:  # noqa: BLE001
                log(f"[{name}] 停止自動重連沒有完成：{type(e).__name__}")
            if supervisor(name) == "off":
                return True
        return False


NOT_STOPPED = "；自動重試停不下來，手機可能還會要密碼，再按一次「關閉」"


def disconnect(name: str, confirm: bool = False, why: str = "", log: Callable[[str], None] = lambda m: None) -> Tuple[bool, str]:
    """關閉：不再自動重連、不再要密碼。iPad 要帶 confirm=True（下次連接要在 iPad 上輸入密碼）。正在連接的也會停。"""
    if name == "ipad" and confirm is not True:
        return False, "關閉 iPad 要先確認：下次連接要在 iPad 上輸入密碼"
    set_intent(name, False, why or "已關閉")            # 兩台都記：正在連接的看到序號變了就停
    if _pause(name, log):
        return True, f"{DEVICES[name]['label']}已關閉"
    return False, f"{DEVICES[name]['label']}沒有完全關閉" + NOT_STOPPED


def give_up(name: str, why: str) -> None:
    """腳本用：主手機連不上、要放棄時叫這個（關掉服務、之後不再碰主手機）。iPad 不做事。"""
    if name == MAIN:
        disconnect(name, why=why)


# ---------- 連接、續簽 ----------
class _Stop(Exception):
    """這次沒連上：訊息就是給使用者看的原因。"""


def _say(name: str, text: str, log: Callable[[str], None], state: str = "connecting") -> None:
    if _progress.get(name) != (state, text):
        _progress[name] = (state, text)
        log(f"[{name}] {text}")


def _owner_for(name: str, st: Optional[Dict[str, Any]]) -> str:
    """要用哪個擁有者：主手機一律 ms-bond；iPad 有人握著就沿用（只限主對話或腳本）。別人在用就停，不搶。"""
    who, left = _lease(st)
    if not who or who == OWNER:
        return OWNER
    if name == "ipad" and IPAD_OWNERS.fullmatch(who):
        return who
    raise _Stop(f"{DEVICES[name]['label']}正被別的工作階段使用，約 {max(1, round(left / 60))} 分鐘後再試")


def _stash_profiles() -> Tuple[str, List[str]]:
    """把 Xcode 快取的舊描述檔移到備份（不移走的話 Xcode 會沿用舊的，到期日不變）。"""
    bk, moved = os.path.join(BACKUP_DIR, time.strftime("%Y%m%d-%H%M%S")), []
    for fn in (sorted(os.listdir(PROFILE_DIR)) if os.path.isdir(PROFILE_DIR) else []):
        src = os.path.join(PROFILE_DIR, fn)
        with contextlib.suppress(Exception):
            if fn.endswith(".mobileprovision") and RUNNER_ID in _plist_of(src)["Entitlements"]["application-identifier"] + ".":
                os.makedirs(bk, exist_ok=True)
                shutil.move(src, os.path.join(bk, fn))
                moved.append(fn)
    return bk, moved


def _restore_profiles(bk: str, moved: List[str]) -> None:
    """Xcode 沒產生新的就放回去。"""
    for fn in sorted(os.listdir(PROFILE_DIR)) if os.path.isdir(PROFILE_DIR) else []:
        with contextlib.suppress(Exception):
            if RUNNER_ID in _plist_of(os.path.join(PROFILE_DIR, fn))["Entitlements"]["application-identifier"] + ".":
                return
    for fn in moved:
        with contextlib.suppress(OSError):
            shutil.copy2(os.path.join(bk, fn), os.path.join(PROFILE_DIR, fn))


def _setup(name: str, owner: str, log: Callable[[str], None], cancelled: Callable[[], bool]) -> None:
    """重建並安裝（拿新的 7 天簽署）。失敗丟 _Stop。"""
    d = DEVICES[name]
    before = cert_expiry(name)
    _say(name, "續簽中，請解鎖並輸入密碼（約 1～3 分鐘）", log)
    bk, moved = _stash_profiles()
    job = None
    try:
        job = _spawn([CLI, "setup"] + (["--instance", d["instance"]] if d["instance"] != "default" else []), _env(name, owner, IPU_RUNNER_REBUILD="1"))
        t0 = _now()
        while job.rc() is None:
            if cancelled():
                raise _Stop("已取消")
            if _now() - t0 > SETUP_SECS:
                raise _Stop(f"續簽超過 {SETUP_SECS / 60:.0f} 分鐘沒有完成" + (f"：{r}" if (r := failure_reason(job.out())) else ""))
            _sleep(2)
        if job.rc() != 0:
            raise _Stop("續簽失敗：" + (failure_reason(job.out(), os.path.join(d["dir"], "runner-product-build.log")) or f"setup 結束碼 {job.rc()}"))
        exp, after = cert_expiry(name), cert_left_h(name)
        if exp is None or after is None or after <= 0 or before is not None and exp <= before and after <= FRESH_H:
            raise _Stop("續簽沒有拿到新的簽署，請稍後再試")
        log(f"[{name}] 續簽完成，剩 {after / 24:.1f} 天")
    finally:
        if job:
            job.stop()
        _restore_profiles(bk, moved)


def _bring_up(name: str, owner: str, log: Callable[[str], None], cancelled: Callable[[], bool], deadline: float, touched: List[str]) -> None:
    """等到可以操作；服務停用中就先 resume，然後最多送一次重連。連不上丟 _Stop。"""
    d, t0, resume, asked, fresh, gone = DEVICES[name], _now(), None, None, False, 0
    st: Optional[Dict[str, Any]] = None
    up = False
    try:
        while True:
            st = raw_status(name)
            if _ok(st):
                up = True
                return
            if cancelled():
                raise _Stop("已取消")
            if st and st.get("device_state") != "degraded":        # 查不到、暫時讀不到畫面：只等，不送任何東西
                fresh = fresh or _trying(st)           # 看過「重連中」之後的 setup_blocked_on 才是這一次的
                if st["locked"] or fresh and _wants_person(st):
                    _say(name, f"請解鎖{d['label'] if name == 'ipad' else '手機'}、輸入密碼", log, "need_unlock")
                elif fresh and st.get("setup_blocked_on") == "trust":
                    _say(name, TRUST, log, "need_unlock")
                elif resume or asked:
                    _say(name, "連接中，請解鎖並看著手機", log)
                if resume is None and "resume" not in touched and supervisor(name) == "off":
                    touched.append("resume")
                    resume = _spawn(["/bin/bash", os.path.join(d["dir"], "setup-runner.sh"), "resume"], _env(name, owner, IPHONE_USE_INSTANCE=d["instance"]))
                elif asked is None and not _trying(st) and not st.get("releasing") and (st.get("released") or not st["locked"]) \
                        and (resume is None or resume.rc() is not None or _now() - t0 > 20):
                    touched.append("reconnect")
                    asked = _spawn([sys.executable, os.path.abspath(__file__), "reconnect", name], _env(name, owner))
            if asked and asked.rc() is not None and "phone_owned" in asked.out():
                raise _Stop(f"{d['label']}正被別的工作階段使用，等它結束再試")
            gone = gone + 1 if present(name, 0) is False else 0      # 每次都真的查，不用幾秒內的舊結果
            if gone >= 3:
                raise _Stop(f"{d['label']}中途斷線了，請接好再試")
            if _now() - t0 > deadline:
                why = _blocked_text(st) if st and (fresh or st["locked"]) else ""
                raise _Stop(why or failure_reason((resume.out() if resume else "") + "\n" + (asked.out() if asked else "")) or f"{deadline:.0f} 秒內沒有連上")
            _sleep(2)
    finally:
        for j in (resume, asked):
            if j and not up:                           # 連上了就讓它自己跑完：中途砍掉 resume 可能把服務還原成停用
                j.stop()


def _attempt(name: str, log: Callable[[str], None], deadline: float, renew_first: Optional[bool], cancel: Optional[Callable[[], bool]],
             since: int) -> Tuple[bool, str]:
    label = DEVICES[name]["label"]
    want = intent(name)                                # 續簽前使用者有沒有要主手機
    with _busy(name) as mine:
        if not mine:
            return False, f"{label}已經在連接中"
        touched: List[str] = []
        ignore_lease = False
        cancelled = lambda: ticket(name) != since or bool(cancel and cancel())

        def want_main(why: str, up: bool = False) -> None:
            if name == MAIN and not set_intent(name, True, why, up=up, since=since):
                raise _Stop("已取消")
        try:
            _say(name, "檢查中…", log)
            _present.pop(name, None)
            if present(name) is False:
                raise _Stop(f"{label}沒有接上，請用 USB 接到 Mac" + ("" if DEVICES[name]["usb_only"] else "（或連同一個 Wi-Fi）"))
            if name == "ipad" and (now := settled(name, cancelled)) != "down":
                if cancelled():
                    raise _Stop("已取消")
                if now == "unknown":                   # 沒有把握就不動：重連、續簽都會讓 iPad 要密碼
                    raise _Stop("iPad 的狀態讀不到，這次沒有動它；過一下再按")
                if not renew_first:
                    return True, "iPad已連接"
            if cancelled():
                raise _Stop("已取消")
            try:
                owner = _owner_for(name, raw_status(name))
            except _Stop:
                ignore_lease = True                    # 別人正在用：不是我們的，失敗也不可以把它停掉
                raise
            if renew_first is not True:
                want_main("連接中")
            left = cert_left_h(name)
            if renew_first or left is not None and left < RENEW_BELOW_H:
                touched.append("setup")
                _setup(name, owner, log, cancelled)
            if not (renew_first and name == MAIN and not want):
                _bring_up(name, owner, log, cancelled, deadline, touched)
                want_main("", up=True)                 # 連上的同一刻有人按關閉：以關閉為準
                if cancelled():
                    raise _Stop("已取消")
                log(f"[{name}] 已連接")
                return True, f"{label}已連接" + ("，簽署已更新" if "setup" in touched else "")
            ok = _pause(name, log)                     # 主手機本來就沒有要連：續簽完放開
            set_intent(name, False, "續簽完成" + ("；要用再按連接" if ok else NOT_STOPPED), since=since)      # 蓋掉上次失敗的原因；有人按過關閉就不蓋
            return ok, "主手機續簽完成" + ("" if ok else NOT_STOPPED)
        except Exception as e:  # noqa: BLE001
            why = str(e) if isinstance(e, _Stop) else f"{label}連接時出錯（{type(e).__name__}）"
            log(f"[{name}] 沒有連上：{why}")
            stopped = True
            if name == MAIN and not ignore_lease:
                set_intent(name, False, why, since=since)      # 有人按過關閉就不蓋掉它寫的原因
                stopped = _pause(name, log)
            elif name == "ipad" and touched and settled(name) == "down" and not holder(name):
                # iPad 平常絕不停。只有「這次是我們自己叫它連（resume／重連／續簽），而且連續讀到、持續約 10 秒都不能操作」才停：
                # 不停的話服務會無限重試，一直在 iPad 上要密碼。查不到狀態、暫時讀不到畫面、沒接上、別人在用、還能操作，都不停
                stopped = _pause(name, log)
            return False, why + ("" if stopped else NOT_STOPPED)
        finally:
            _progress.pop(name, None)


def connect(name: str, log: Callable[[str], None] = lambda m: None, deadline: float = 150, cancel: Optional[Callable[[], bool]] = None,
            since: Optional[int] = None) -> Tuple[bool, str]:
    """連接（會等到連上或失敗，最多約 deadline 秒；要續簽時再加 5 分鐘）→ (成功, 給使用者看的一句話)。
    已經可以操作就什麼都不做。主手機只要失敗就關掉自動重試、intent 設回 False。cancel()＝回 True 就中途停下來。
    since：按下「連接」當下的 ticket(name)（在背景執行緒跑的要帶）；之後有人按關閉就不連。沒帶＝從現在算。"""
    since = ticket(name) if since is None else since
    st = raw_status(name)
    if _ok(st):
        who, _ = _lease(st)
        if name == MAIN and who not in ("", OWNER):
            return False, "主手機正被別的工作階段使用，等它結束再試"
        if ticket(name) != since or name == MAIN and not set_intent(name, True, "", up=True, since=since):
            return False, "已取消"
        return True, f"{DEVICES[name]['label']}已連接"
    return _attempt(name, log, deadline, None, cancel, since)


def renew(name: str, log: Callable[[str], None] = lambda m: None, deadline: float = 150, cancel: Optional[Callable[[], bool]] = None,
          since: Optional[int] = None) -> Tuple[bool, str]:
    """使用者按「續簽」：重建安裝，過程會斷線、要輸入密碼。主手機本來沒有要連的話，續簽完就放開。"""
    return _attempt(name, log, deadline, True, cancel, ticket(name) if since is None else since)


# ---------- 看守（指揮艙每 5 秒叫一次） ----------
def watch_once(mem: Dict[str, float], log: Callable[[str], None] = lambda m: None) -> str:
    """主手機連上之後不能操作了（在手機上強制關閉、拔線、腳本用完放開）約 10 秒 → 關閉，不讓它自己重連。回傳關閉的原因，沒事回 ''。
    腳本正在用主手機、而且正在重連（它自己會送一次）：寬限到 90 秒；重連停了約 10 秒還是不能操作，也不再等。
    沒有要連（intent=off）時每 10 秒只看一次 launchd：服務卻開著、不能操作、沒人在用、沒有在連接，持續約 30 秒 → 停掉
    （指揮艙在連接途中被重啟、上次停不下來、別的程式送了重連，都會留下一直要密碼的服務）。mem 由呼叫端保管。"""
    rec = record(MAIN)
    if rec.get("on") is not True:
        return _watch_off(mem, log)
    mem.pop("stray", None)
    if connecting(MAIN):
        mem.clear()
        return ""
    st = raw_status(MAIN)
    # 還在的不算：查不到狀態、只是鎖螢幕（服務還在，不會再要密碼）、畫面暫時讀不到
    alive = st is None or st["drivable"] or st.get("device_state") == "degraded" or (st["locked"] and not st.get("released") and not _trying(st))
    if alive:
        if st and st["drivable"] and not rec.get("up"):
            set_intent(MAIN, True, "", up=True, since=rec.get("seq", 0))      # 查狀態時剛好有人按關閉：不蓋掉
        mem.clear()
        return ""
    now = _now()
    since = mem.setdefault("since", now)               # 從什麼時候開始不能操作
    if _trying(st) and _script_using(MAIN):
        mem.pop("quiet", None)
        if now - since < SCRIPT_SECS:
            return ""
    elif now - mem.setdefault("quiet", now) < GONE_SECS and now - since < SCRIPT_SECS:      # quiet＝沒有寬限的時間從哪裡算
        return ""
    mem.clear()
    if not rec.get("up"):
        why = "上次連接沒有完成；要用再按連接"          # 指揮艙在連接途中被關掉：不能留著一直重試
    elif st.get("released") and not _trying(st):       # 強制關閉後服務自己在重試時也標 released，那不是用完放開
        why = "用完已放開；要用再按連接"
    else:
        why = "主手機已中斷，不會自動重連；要用再按連接"
    disconnect(MAIN, why=why, log=log)
    return why


def _watch_off(mem: Dict[str, float], log: Callable[[str], None]) -> str:
    mem.pop("since", None), mem.pop("quiet", None)
    if _now() < mem.get("next", 0.0):
        return ""
    mem["next"] = _now() + STRAY_EVERY
    st = raw_status(MAIN) if supervisor(MAIN) == "on" and not connecting(MAIN) else None
    # 查不到、能操作、有人握著：都不是沒人收的服務
    if st is None or st["drivable"] or _lease(st)[0] or st.get("device_state") == "degraded":
        mem.pop("stray", None)
        return ""
    if _now() - mem.setdefault("stray", _now()) < STRAY_SECS:
        return ""
    mem.pop("stray", None)                             # 停不下來的話，再過 30 秒重試
    with _busy(MAIN) as mine:                          # 這段時間不讓新的連接開始，免得把剛按的停掉
        if not mine or intent(MAIN):
            return ""
        return "主手機沒有要連，已停掉自動重連" if _pause(MAIN, log) else ""


def _child_reconnect(name: str) -> int:
    """（子程式）送一次 phone_reconnect。不釋放：釋放會把剛叫起來的服務停掉。"""
    sys.path[0] = ROOT                                 # 換掉 ms/core：裡面的檔名不可以蓋到別的模組
    from ms_pilot.core.client import iPhoneClient, resolve_mcp_binary
    c = iPhoneClient(owner=os.environ.get("IPHONE_USE_OWNER") or OWNER, mcp_path=resolve_mcp_binary() if name == MAIN else os.path.join(
        DEVICES[name]["dir"], "runtime/iPhoneUse.app/Contents/MacOS/iphone-use-mcp"))
    try:
        print(json.dumps(c.call_tool("phone_reconnect"), ensure_ascii=False)[:2000])
    finally:
        c.close(release=False)
    return 0


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "reconnect" and sys.argv[2] in DEVICES and not sandboxed():
        sys.exit(_child_reconnect(sys.argv[2]))
    print("這支只給指揮艙和腳本用")
    sys.exit(2)
