"""主手機、iPad 的連接／關閉（ms/core/phone_link.py）、指揮艙的按鈕與看守、auto-renew/renew.sh 的離線測試。
全部用假指令、假時鐘：不碰真手機、不執行真的 pause／resume／setup／重連、不碰 8765、不寫正式的 phone_link.json。"""
import calendar
import json
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import types
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
TMP = tempfile.mkdtemp(prefix="ms_phone_link_")
os.environ["MS_PHONE_LINK"] = os.path.join(TMP, "phone_link.json")
os.environ["MS_CONSOLE_DATA"] = os.path.join(TMP, "console")
os.makedirs(os.environ["MS_CONSOLE_DATA"])
import atexit  # noqa: E402
atexit.register(shutil.rmtree, TMP, True)
from ms.core import phone_link as P  # noqa: E402

M = "main16pm"
FAILS = []


def check(name, got, want=True):
    if got != want:
        FAILS.append(name)
        print(f"FAIL {name}\n  得到 {got!r}\n  應該 {want!r}")


def write_profile(name, hours, now):
    f = os.path.join(P.DEVICES[name]["dir"], P.PROFILE)
    os.makedirs(os.path.dirname(f), exist_ok=True)
    exp = __import__("datetime").datetime.fromtimestamp(now + hours * 3600, __import__("datetime").timezone.utc).replace(tzinfo=None)
    with open(f, "wb") as h:
        h.write(b"\x30\x82junk" + plistlib.dumps({"ExpirationDate": exp, "Entitlements": {"application-identifier": "T.com.leeguoo.iphone-use.runner.t"}}) + b"\x00sig")


class World:
    """一台假手機＋iphone-use＋launchd。here：接上了嗎；unlock_at：開始連之後幾秒使用者會解鎖（None＝不解鎖）。"""

    def __init__(self, name=M, here=True, unlock_at=6, sup="off", up=False, hours=100, setup=(0, "", 160), owner="", stale="", pause_works=True, stuck=""):
        self.name, self.here, self.unlock_at, self.sup, self.up = name, here, unlock_at, sup, up
        self.setup, self.owner, self.stale, self.pause_works, self.stuck = setup, owner, stale, pause_works, stuck
        self.t, self.trying, self.calls, self.said, self.jobs, self.on_tick = 1_800_000_000.0, None, [], [], [], None
        self.dir = tempfile.mkdtemp(dir=TMP)
        P.DEVICES[name]["dir"] = self.dir
        if hours is not None:
            write_profile(name, hours, self.t)

    # --- 假時鐘
    def now(self):
        return self.t

    def sleep(self, s):
        self.t += s
        if self.on_tick:
            self.on_tick(self)
        if self.trying is not None and self.here and self.unlock_at is not None and self.t - self.trying >= self.unlock_at:
            self.up, self.trying = True, None

    # --- 假指令
    def status(self):
        d = {"drivable": self.up, "device_state": "ready" if self.up else "released", "screen_state": "waiting" if self.up else "offline", "released": not self.up,
             "releasing": False, "reconnecting": False, "warming": False, "setup_blocked_on": "" if self.up else self.stale, "setup_phase": "ready" if self.up else "stopped",
             "runner_locked": False, "hint": ""}
        if self.trying is not None:
            d.update(device_state="reconnecting", reconnecting=True, setup_phase="building", setup_blocked_on=self.stuck or "")
        if self.owner:
            d.update(owner=self.owner, owner_lease_remaining_secs=240)
        return d

    def run(self, args, env=None, timeout=5.0):
        a = " ".join(args)
        if a.endswith("status --json"):
            inst = (env or {}).get("IPHONE_USE_INSTANCE", "default")
            assert inst == P.DEVICES[self.name]["instance"], inst
            return (0 if self.up else 1), json.dumps(self.status())
        if "devicectl list devices" in a:
            self.calls.append("devicectl")
            c = {"transportType": "wired", "tunnelState": "connected"} if self.here else {"tunnelState": "unavailable"}
            with open(args[-1], "w") as f:
                json.dump({"result": {"devices": [{"hardwareProperties": {"udid": P.DEVICES[self.name]["udid"]}, "connectionProperties": c}]}}, f)
            return 0, ""
        if "idevice_id" in a:
            return 0, P.DEVICES[self.name]["udid"] if self.here else ""
        if "print-disabled" in a:
            return 0, f'\t"{P.DEVICES[self.name]["job"]}" => {"disabled" if self.sup == "off" else "enabled"}\n\t"{P.DEVICES[self.name]["job"]}.x" => enabled\n'
        assert args[0] == "/bin/bash" and args[1] == os.path.join(self.dir, "setup-runner.sh") and args[2] == "pause", f"沒想到的指令：{a}"
        assert env["IPHONE_USE_INSTANCE"] == P.DEVICES[self.name]["instance"]
        self.calls.append("pause")
        if self.pause_works:
            self.sup, self.trying, self.up = "off", None, False
        return 0, ""

    def spawn(self, args, env):
        kind = "setup" if args[:2] == [P.CLI, "setup"] else args[-1] if args[-1] == "resume" else args[-2]
        assert kind in ("setup", "resume", "reconnect"), args
        self.calls.append(kind)
        self.jobs.append((kind, args, env))
        w, t0 = self, self.t
        job = types.SimpleNamespace(stopped=False)
        if kind == "setup":
            assert env["IPU_RUNNER_REBUILD"] == "1" and args[2:] == ([] if self.name == M else ["--instance", "ipad"]), args

            def rc():
                if job.stopped or w.setup[0] is None or w.t - t0 < 60:
                    return None
                if w.setup[0] == 0 and not getattr(job, "done", False):
                    job.done = True
                    if w.setup[2] is not None:         # None＝裝好了，但簽署還是原來那一份
                        write_profile(w.name, w.setup[2], w.t)
                    w.sup, w.up = "on", True
                return w.setup[0]
            job.rc, job.out = rc, lambda: w.setup[1]
        else:
            self.sup = "on"
            self.trying = self.t if self.trying is None else self.trying
            job.rc, job.out = (lambda: 0), (lambda: "{}")
        job.stop = lambda: setattr(job, "stopped", True)
        return job

    def __enter__(self):
        for f in (os.environ["MS_PHONE_LINK"],):
            if os.path.exists(f):
                os.remove(f)
        P._present.clear(), P._progress.clear()
        self.ps = [patch.object(P, "_run", self.run), patch.object(P, "_spawn", self.spawn), patch.object(P, "_now", self.now), patch.object(P, "_sleep", self.sleep),
                   patch.object(P, "PROFILE_DIR", os.path.join(self.dir, "profiles")), patch.object(P, "BACKUP_DIR", os.path.join(self.dir, "backup"))]
        [p.start() for p in self.ps]
        return self

    def __exit__(self, *a):
        [p.stop() for p in self.ps]

    def did(self, *kinds):
        return [c for c in self.calls if c in (kinds or ("pause", "resume", "reconnect", "setup"))]

    def connect(self, fn=P.connect, **k):
        t = self.t
        r = fn(self.name, self.said.append, **k)
        self.took = self.t - t
        return r


# ---------- 測試環境絕不執行真的指令 ----------
check("這支測試是沙箱", P.sandboxed())
for fn in (lambda: P._run(["true"]), lambda: P._spawn(["true"], {})):
    try:
        fn()
        check("沙箱要拒絕執行", False)
    except RuntimeError:
        pass
r = subprocess.run([sys.executable, os.path.join(ROOT, "ms/core/phone_link.py"), "reconnect", M], capture_output=True, text=True, env={**os.environ, "IPHONE_USE_MCP_PATH": "/x"})
check("子程式在沙箱也不重連", r.returncode, 2)

# ---------- intent ----------
with World():
    check("沒有紀錄＝不要連", P.intent(M), False)
    P.set_intent(M, True, "測試")
    check("記得要連、還沒連上", (P.intent(M), P.record(M)["up"]), (True, False))
    P.set_intent(M, True, "", up=True)
    P.set_intent(M, True, "")
    check("連上過的記號留著", P.record(M)["up"])
    P.set_intent(M, False, "關")
    check("不要連就清掉連上過", (P.intent(M), P.record(M)["up"], P.record(M)["why"]), (False, False, "關"))
    for bad in ("", "[]", "{", '{"main16pm": 1}', '{"main16pm": {"on": "true"}}'):
        with open(P.path(), "w") as f:
            f.write(bad)
        check(f"檔案壞掉 {bad!r}＝不要連", P.intent(M), False)

# ---------- connect ----------
with World(up=True, sup="on") as w:
    check("已經可以操作：什麼都不做", (w.connect(), w.did(), P.intent(M)), ((True, "主手機已連接"), [], True))
with World(up=True, sup="on", owner="mcp-9") as w:
    check("主手機別人在用：不搶、不停", (w.connect()[0], w.did(), P.intent(M)), (False, [], False))
with World("ipad", up=True, sup="on", owner="mcp-9", hours=5) as w:
    check("iPad 可以操作：完全不動（簽署快到期也不動）", (w.connect(), w.calls), ((True, "iPad已連接"), []))
with World() as w:
    r = w.connect()
    check("正常連接", (r, w.did(), P.intent(M), P.record(M)["up"], w.sup), ((True, "主手機已連接"), ["resume"], True, True, "on"))
    check("過程有叫使用者解鎖", any("解鎖" in s for s in w.said))
    check("主手機一律用 ms-bond", w.jobs[0][2]["IPHONE_USE_OWNER"], "ms-bond")
with World(sup="on") as w:
    check("服務開著、已釋放：只送一次重連", (w.connect()[0], w.did()), (True, ["reconnect"]))
with World(stale="not_connected") as w:
    check("pause 留下的舊 not_connected 不算", w.connect()[0])
for sup in ("off", "on"):
    with World(here=False, sup=sup) as w:
        r = w.connect()
        check(f"沒有接上（服務 {sup}）：幾秒內回、不啟動任何東西", (r[0], "沒有接上" in r[1], w.did("resume", "reconnect", "setup"), w.took <= 5, w.sup, P.intent(M)),
              (False, True, [], True, "off", False))
with World("ipad", here=False, sup="on") as w:
    r = w.connect()
    check("iPad 沒接上：不啟動、也不停它的服務", (r[0], w.did(), w.sup), (False, [], "on"))
with World(unlock_at=None) as w:
    r = w.connect()
    check("不解鎖：逾時就停掉、不再問密碼", (r[0], w.did(), w.sup, P.intent(M), 150 <= w.took <= 160), (False, ["resume", "pause"], "off", False, True))
with World(unlock_at=None, stuck="automation_mode_disabled") as w:
    r = w.connect()
    check("原因是沒解鎖", "沒有解鎖" in r[1] and "沒有解鎖" in P.status(M)["text"], True)
with World(unlock_at=None, stuck="trust") as w:
    check("原因是沒信任憑證", "信任" in w.connect()[1])
with World("ipad", unlock_at=None, sup="on") as w:
    r = w.connect()
    check("iPad 是我們叫它連、又沒連上：停掉，避免一直問密碼", (r[0], w.did(), w.sup), (False, ["reconnect", "pause"], "off"))
with World("ipad", sup="on", owner="mcp-7") as w:
    check("iPad 沿用主對話的擁有者", (w.connect()[0], w.jobs[0][2]["IPHONE_USE_OWNER"], w.jobs[0][2]["IPHONE_USE_INSTANCE"]), (True, "mcp-7", "ipad"))
for n in (M, "ipad"):
    with World(n, sup="on", owner="someone") as w:
        r = w.connect()
        check(f"{n} 別人握著：不搶也不停", (r[0], "別的工作階段" in r[1], w.did(), w.sup), (False, True, [], "on"))
with World(unlock_at=None, pause_works=False) as w:
    r = w.connect()
    check("停不下來要講清楚", (r[0], "停不下來" in r[1], w.did("pause"), P.intent(M)), (False, True, ["pause"] * 2, False))
with World(unlock_at=None) as w:
    w.on_tick = lambda s: setattr(s, "here", s.t - s.trying < 10 if s.trying else s.here)
    r = w.connect()
    check("中途拔線：很快就停", (r[0], "斷線" in r[1], w.sup, w.took < 40), (False, True, "off", True))
with World(unlock_at=None) as w:
    w.on_tick = lambda s: s.trying and s.t - s.trying > 8 and P.intent(M) and P.disconnect(M)
    r = w.connect()
    check("連接中按關閉：馬上停，狀態是已關閉", (r, w.sup, P.record(M)["why"], w.took < 20), ((False, "已取消"), "off", "已關閉", True))
with World(unlock_at=None) as w:
    r = w.connect(cancel=lambda: w.t - 1_800_000_000 > 10)
    check("腳本按了停止：取消並停掉", (r, w.sup, P.intent(M)), ((False, "已取消"), "off", False))
with World() as w:
    with P._busy(M) as mine:
        r = w.connect()
        check("別的程式正在連：不重複", (mine, r, w.did(), P.connecting(M)), (True, (False, "主手機已經在連接中"), [], True))
    check("連完就放開", P.connecting(M), False)
with World() as w:
    w.spawn = lambda *a: (_ for _ in ()).throw(OSError("壞了"))
    with patch.object(P, "_spawn", w.spawn):
        r = w.connect()
    check("程式出錯也要停掉", (r[0], w.sup, P.intent(M), P._progress), (False, "off", False, {}))

# ---------- 審查必修（2026-12-22 下午） ----------
# 1. 查狀態的那一刻按「關閉」：不可以把取消蓋掉、又把 intent 寫回 True
for up in (False, True):
    with World(up=up, sup="on" if up else "off") as w:
        real, n = w.run, []

        def run(args, env=None, timeout=5.0, real=real, n=n):
            r = real(args, env, timeout)
            if args[-1] == "--json" and not n:         # 第一次查狀態：查完、還沒決定之前使用者按了關閉
                n.append(1)
                P.disconnect(M)
            return r
        with patch.object(P, "_run", run):
            r = w.connect()
        check(f"第一次查狀態時按關閉（可以操作={up}）", (r, w.did("resume", "reconnect", "setup"), P.intent(M), w.sup), ((False, "已取消"), [], False, "off"))
with World() as w:
    since = P.ticket(M)
    P.disconnect(M)
    check("按下連接之後、執行緒開始前按關閉", (w.connect(since=since), w.did("resume"), P.intent(M)), ((False, "已取消"), [], False))
    check("之後再按連接照常", w.connect(since=P.ticket(M))[0])
with World() as w:
    w.on_tick = lambda s: setattr(s, "off", s.trying and not getattr(s, "off", 0) and s.t - s.trying >= 6 and P.set_intent(M, False, "別的程式關的") or getattr(s, "off", 0))
    w.unlock_at = 6
    r = w.connect()
    check("連上的同一刻別的程式關閉：以關閉為準", (r[0], w.sup, P.intent(M)), (False, "off", False))
# 3. 一小時內再續簽一次
with World(hours=167.5, setup=(0, "", 168), up=True, sup="on") as w:
    P.set_intent(M, True, up=True)
    check("剛續過又續一次（只多半小時）也算成功", w.connect(P.renew)[0])
with World(hours=20, setup=(0, "", None)) as w:
    check("到期日沒變、又不到 6 天：不算", w.connect()[0], False)
# 4、5. iPad：查不到、暫時讀不到畫面都不動它；其他不能操作的要持續約 10 秒
def ipad(seq, **k):
    """seq(第幾秒) → 要蓋在狀態上的欄位；None＝查不到。"""
    w = World("ipad", sup="on", **k)
    base, t0, real = w.status, w.t, w.run

    def run(args, env=None, timeout=5.0):
        if args[-1] == "--json" and seq(w.t - t0) is None:
            return 1, "daemon 沒有回應"
        return real(args, env, timeout)
    w.status = lambda: {**base(), **(seq(w.t - t0) or {})}
    w.run = run
    return w


DEG = {"device_state": "degraded", "released": False}
GOOD = {"drivable": True, "device_state": "ready", "released": False}
for label, seq, hours in (("查不到", lambda s: None, 100), ("查不到、簽署也過期", lambda s: None, -5), ("讀不到畫面", lambda s: DEG, 100), ("讀不到畫面、簽署也過期", lambda s: DEG, -5)):
    with ipad(seq, hours=hours) as w:
        r = w.connect()
        check(f"iPad {label}：完全不動", (r[0], w.did(), w.sup, w.took <= 40), (False, [], "on", True))
        check(f"iPad {label}：續簽也不動", (w.connect(P.renew)[0], w.did()), (False, []))
with ipad(lambda s: {} if s < 6 else GOOD) as w:
    check("iPad 不能操作不到 10 秒就好了：不動它", (w.connect(), w.did()), ((True, "iPad已連接"), []))
with ipad(lambda s: {} if s % 6 < 3 else None, unlock_at=None) as w:
    check("iPad 時好時壞查不到：不算持續", (w.connect()[0], w.did()), (False, []))
with ipad(lambda s: {}) as w:
    r = w.connect()
    check("iPad 持續不能操作 10 秒：才送重連", (r[0], w.did(), w.took >= 10), (True, ["reconnect"], True))
with ipad(lambda s: {} if s < 100 else None, unlock_at=None) as w:
    check("iPad 我們叫它連、之後查不到狀態：絕不停", (w.connect()[0], w.did("pause"), w.sup), (False, [], "on"))
with ipad(lambda s: {} if s < 100 else DEG, unlock_at=None) as w:
    check("iPad 我們叫它連、之後只是讀不到畫面：不停", (w.connect()[0], w.did("pause")), (False, []))
# 斷線要真的查 3 次（不是同一個快取數 3 次）
with World(unlock_at=None) as w:
    blips = []
    w.on_tick = lambda s: setattr(s, "here", not (s.trying and 8 < s.t - s.trying <= 11))
    r = w.connect(deadline=40)
    check("只斷一下（兩次）不算斷線", "斷線" in r[1], False)

# ---------- 續簽 ----------
for h in (-168, 0, 10, 23.9):
    with World(hours=h) as w:
        r = w.connect()
        check(f"剩 {h} 小時：先續簽再連", (r, w.did()[0], P.cert_left_h(M) > 100), ((True, "主手機已連接，簽署已更新"), "setup", True))
with World(hours=24.5) as w:
    check("剩 24.5 小時：直接連", (w.connect()[0], w.did()), (True, ["resume"]))
with World(hours=None) as w:
    check("讀不到簽署：直接連", (w.connect()[0], w.did()), (True, ["resume"]))
FAILOUT = ("\x1b[0;32m✓\x1b[0m Xcode: Xcode 26.6\n\x1b[0;31m✗ Xcode could not find or create a development provisioning profile for the device runner.\n"
           "   In Xcode → Settings → Accounts, refresh the selected team, keep the iPhone\n   registered, then rerun.\x1b[0m\n\x1b[1;33m⚠\x1b[0m  setup failed — restoring the prior runner supervisor file and loaded state\n")
with World(hours=-1, setup=(1, FAILOUT, 0)) as w:
    pd = os.path.join(w.dir, "profiles")
    os.makedirs(pd)
    shutil.copy(os.path.join(w.dir, P.PROFILE), os.path.join(pd, "a.mobileprovision"))
    r = w.connect()
    check("續簽失敗：真正原因、停掉、舊描述檔放回去", (r[0], "描述檔" in r[1], w.sup, P.intent(M), os.listdir(pd), P.status(M)["state"]), (False, True, "off", False, ["a.mobileprovision"], "expired"))
    with open(os.path.join(w.dir, "runner-product-build.log"), "w") as f:
        f.write("error: No Accounts: Add a new account in Accounts settings.\n")
    check("建置紀錄寫沒有帳號：說 Apple ID", "Apple ID" in w.connect()[1])
with World(hours=5, setup=(None, "", 0)) as w:
    r = w.connect()
    check("續簽卡住：約 5 分鐘停", (r[0], "5 分鐘" in r[1], w.sup, 300 <= w.took <= 320), (False, True, "off", True))
with World(hours=5, setup=(0, "", None)) as w:
    check("續簽完還是舊的：說清楚", "沒有拿到新的簽署" in w.connect()[1])
with World(hours=30) as w:
    r = w.connect(P.renew)
    check("主手機沒有要連、只按續簽：續完放開", (r, w.did(), w.sup, P.intent(M)), ((True, "主手機續簽完成"), ["setup", "pause"], "off", False))
with World(hours=30, setup=(1, FAILOUT, 0)) as w:                       # 2026-12-24：第一次失敗、第二次成功，頁面還寫著「續簽失敗」
    w.connect(P.renew)
    before = P.status(M)["text"]
    w.setup = (0, "", 168)
    r = w.connect(P.renew)
    check("續簽失敗後再續成功：不再顯示舊的失敗原因", ("續簽失敗" in before, r[0], P.status(M)["state"], P.status(M)["text"], P.intent(M)), (True, True, "off", "續簽完成；要用再按連接", False))
with World(hours=30, up=True, sup="on") as w:
    P.set_intent(M, True, up=True)
    r = w.connect(P.renew)
    check("連著時續簽：續完還是連著", (r[0], w.did(), P.intent(M)), (True, ["setup"], True))
with World(hours=30, up=True, sup="on") as w:
    P.set_intent(M, True, up=True)
    seen = []
    w.on_tick = lambda s: seen.append(P.status(M)["text"])
    w.connect(P.renew)
    check("連著時續簽，頁面顯示續簽中而不是已連接", "續簽中" in seen[0] and P.status(M)["state"] == "connected", True)
with World("ipad", hours=-1, setup=(1, FAILOUT, 0), sup="on") as w:
    check("iPad 續簽失敗、不能操作：停掉避免一直問", (w.connect()[0], w.did()), (False, ["setup", "pause"]))
with World("ipad", hours=30, up=True, sup="on", setup=(1, FAILOUT, 0)) as w:
    check("iPad 續簽失敗、還能操作：不停", (w.connect(P.renew)[0], w.did(), w.up), (False, ["setup"], True))

R = P.failure_reason
for text, want in (("the iPhone isn't connected to this Mac — plug it in over USB (or join the same Wi-Fi) and unlock it; it did not come back within 10 minutes", "沒有接上"),
                   ("target 0-0 is not currently connected over USB, and IPU_RUNNER_TRANSPORT=usb rules out its Wi-Fi tunnel.", "沒有接上"),
                   ("Developer cert not trusted. On the iPhone: Settings → General → VPN & Device Management → Trust", "信任"),
                   ("the iPhone stayed locked for 300s. Unlock it, then rerun setup.", "解鎖"),
                   ("the device runner did not become ready for UI automation — check Settings › Developer and handle any passcode", "解鎖"),
                   ('the iPhone is being driven by session "ms-bond" (owner lease, 275s left); setup would', "別的工作階段"),
                   ("Could not resolve host: developerservices2.apple.com", "網路"), ("something nobody has seen", "something nobody has seen")):
    check(f"原因：{text[:30]}", want in R(f"✗ 前面的錯\n✓ ok\n\x1b[0;31m✗ {text}\x1b[0m\n⚠  setup failed"), True)
check("沒有 ✗ 行", R("✓ ok"), "")
with tempfile.TemporaryDirectory() as td:                               # 2026-12-25：建置失敗只顯示被截斷的英文
    blog = os.path.join(td, "build.log")
    BUILD = f"✗ device runner product is not launchable: build-for-testing failed (log: {blog})\n"
    check("建置失敗、沒有紀錄檔：不出錯", R(BUILD, blog).startswith("device runner product"), True)
    check("描述檔失敗、沒有紀錄檔：不出錯", "描述檔" in R(FAILOUT, blog), True)
    IOS = "xcodebuild: error: Unable to find a destination matching the provided destination specifier:\n\t{ platform:iOS, error:iOS 26.5 is not installed. }"
    for what, deep, want in (("缺 iOS 元件", IOS, "少了 iOS 元件"), ("只有 not installed 那句", "error:iOS 26.5 is not installed.", "少了 iOS 元件"),
                             ("登入失效", "error: No Accounts: Add a new account in Accounts settings.", P.LOGIN),
                             ("鑰匙圈", "errSecInteractionNotAllowed", "鑰匙圈"), ("網路", "Could not resolve host: x", "沒有網路")):
        with open(blog, "w", encoding="utf-8") as f:
            f.write("Provisioning Profile: x\n" + deep + "\n")
        check(f"看建置紀錄：{what}", (want in R(BUILD, blog), want in R(FAILOUT, blog)), (True, True))
    with open(blog, "w", encoding="utf-8") as f:
        f.write("locked proxy timed out\nUnable to find a destination matching\n")   # 不在清單上的字不可拿來猜；「找不到目的地」手機剛好斷線也會印
    check("紀錄看不出原因：照舊", (R(BUILD, blog).startswith("device runner product"), "描述檔" in R(FAILOUT, blog)), (True, True))

# ---------- 關閉、放棄 ----------
with World(up=True, sup="on") as w:
    P.set_intent(M, True, up=True)
    check("主手機關閉", (P.disconnect(M), w.did(), P.intent(M), w.sup), ((True, "主手機已關閉"), ["pause"], False, "off"))
    check("關閉後顯示", (P.status(M)["state"], P.status(M)["text"]), ("off", "已關閉"))
    P.disconnect(M)
    check("已經關好的不重複送", w.did(), ["pause"])
with World(sup="on", here=False) as w:
    w.trying = w.t
    P.give_up(M, "連不上")
    check("腳本放棄：停掉無限重試", (w.did(), w.sup, P.intent(M), P.record(M)["why"]), (["pause"], "off", False, "連不上"))
with World("ipad", up=True, sup="on") as w:
    P.give_up("ipad", "x")
    check("iPad：放棄不做事；關閉要確認", (P.disconnect("ipad")[0], P.disconnect("ipad", confirm="yes")[0], w.did()), (False, False, []))
    check("iPad 確認後關閉", (P.disconnect("ipad", confirm=True)[0], w.did()), (True, ["pause"]))

# ---------- status ----------
with World(stale="not_connected") as w:
    s = P.status(M)
    check("主手機沒有要連：不查 devicectl、不看舊原因", (s["state"], s["text"], s["supervisor"], s["released"], w.did("devicectl")), ("off", "沒有連接", "off", True, []))
    P.set_intent(M, True)
    check("要連、實體在：舊原因不看", P.status(M)["state"], "off")
    w.here = False
    P._present.clear()
    check("要連、沒接上", P.status(M)["state"], "absent")
with World("ipad", here=False) as w:
    check("iPad 沒接上", (P.status("ipad")["state"], P.status("ipad")["text"]), ("absent", "沒有接上 USB"))
with World(hours=-3) as w:
    check("過期", (P.status(M)["state"], P.status(M)["cert_left_h"]), ("expired", -3.0))
with World(stuck="needs_passcode_on_phone") as w:
    w.trying = w.t
    check("要密碼", (P.status(M)["state"], P.status(M)["text"]), ("need_unlock", "請解鎖手機、輸入密碼"))
    w.stuck = ""
    check("連接中", P.status(M)["state"], "connecting")
with World() as w:
    with patch.object(P, "raw_status", lambda n: None):
        check("查不到", P.status(M)["state"], "error")
    dc = lambda **c: {"result": {"devices": [{"hardwareProperties": {"udid": "U"}, "connectionProperties": c}]}}
    for usb, c, want in ((False, dict(transportType="localNetwork", tunnelState="disconnected"), True), (True, dict(transportType="localNetwork", tunnelState="connected"), False),
                         (True, dict(transportType="wired", tunnelState="connected"), True), (False, dict(tunnelState="unavailable", pairingState="paired"), False),
                         (False, dict(transportType="localNetwork", tunnelState="unavailable"), False)):
        check(f"實體在不在 {c} usb_only={usb}", P._in_devicectl(dc(**c), "U", usb), want)
    check("清單裡沒有", P._in_devicectl(dc(), "X", False), False)
    with patch.object(P, "_run", lambda *a, **k: (_ for _ in ()).throw(OSError())):
        P._present.clear()
        check("兩種都查不到＝None", P.present(M), None)

# ---------- 看守 ----------
def watch(w, secs, mem=None, step=5):
    mem = {} if mem is None else mem
    out = []
    for _ in range(int(secs // step) + 1):
        out.append(P.watch_once(mem, w.said.append))
        w.t += step
    return [x for x in out if x]


with World(sup="off") as w:
    n, real = [], w.run

    def run(args, *a, **k):
        assert "print-disabled" in args, f"沒有要連、服務也關著：只能看 launchd，不可以查 {args}"
        n.append(1)
        return real(args, *a, **k)
    with patch.object(P, "_run", run):
        check("沒有要連：只低頻看 launchd", (watch(w, 120), 5 <= len(n) <= 14), ([], True))
# 沒有要連、服務卻開著（指揮艙連到一半重啟、停不下來、別的程式送了重連）：約 30 秒後停掉
with World(sup="on", unlock_at=None) as w:
    w.trying = w.t
    got = watch(w, 25)
    check("還不到 30 秒不動", (got, w.did()), ([], []))
    w.sup, w.trying = "on", w.t
with World(sup="on", unlock_at=None) as w:
    w.trying = w.t
    got = watch(w, 60)
    check("沒有要連卻一直重試：停掉", (len(got), w.did(), w.sup, P.intent(M)), (1, ["pause"], "off", False))
for label, k in (("別人握著", dict(owner="mcp-9")), ("可以操作", dict(up=True))):
    with World(sup="on", unlock_at=None, **k) as w:
        check(f"沒有要連但{label}：不動", (watch(w, 120), w.did()), ([], []))
with World(sup="on", unlock_at=None) as w:
    with P._busy(M):
        check("沒有要連但正在續簽：不動", (watch(w, 120), w.did()), ([], []))
with World(sup="on", unlock_at=None) as w:
    with patch.object(P, "raw_status", lambda n: None):
        check("沒有要連但查不到狀態：不動", (watch(w, 120), w.did()), ([], []))
with World(sup="on", unlock_at=None, pause_works=False) as w:
    watch(w, 200)
    check("停不下來：之後再試，不是只試一次", len(w.did("pause")) >= 4)
with World(up=True, sup="on") as w:
    P.set_intent(M, True, up=True)
    check("正常連著", (watch(w, 60), w.did()), ([], []))
    w.up, w.trying = False, w.t                     # 在手機上強制關閉：服務會自己重試、一直問密碼
    got = watch(w, 60)
    check("強制關閉約 10 秒後停掉", (len(got), "不會自動重連" in got[0], w.did(), w.sup, P.intent(M), P.status(M)["text"] == got[0]), (1, True, ["pause"], "off", False, True))
with World(up=True, sup="on") as w:
    P.set_intent(M, True, up=True)
    mem = {}
    w.up = False
    check("5 秒內恢復不算", watch(w, 5, mem), [])
    w.up = True
    watch(w, 5, mem)
    w.up = False
    check("重新計時", (watch(w, 5, mem), P.intent(M)), ([], True))
    w.t += 5
    check("腳本用完放開也收成關閉", "放開" in "".join(watch(w, 10, mem)))
for extra in ({"device_state": "degraded"}, {"runner_locked": True, "runner_actionable": False, "device_state": "locked", "released": False}):
    with World(sup="on") as w:
        P.set_intent(M, True, up=True)
        base = w.status
        w.status = lambda: {**base(), **extra}
        check(f"服務還在的不算中斷 {extra['device_state']}", (watch(w, 60), P.intent(M)), ([], True))
with World(up=True, sup="on") as w:                    # 還沒記「連上過」時，看守查狀態的那一刻使用者按關閉
    P.set_intent(M, True)
    real, once = P.raw_status, []
    with patch.object(P, "raw_status", lambda n: (real(n), once or (once.append(1), P.set_intent(M, False, "已關閉")))[0]):
        P.watch_once({}, w.said.append)
    check("看守不可以把剛按的關閉蓋掉", (P.intent(M), P.record(M)["why"]), (False, "已關閉"))
# 腳本正拿著主手機、自己在重連：寬限到 90 秒；沒有腳本、或不是在重連，維持約 10 秒
def drop(using, secs, back=None, trying=lambda s: True, **extra):
    """主手機連著時斷線，過 secs 秒 → (看守有沒有關掉, 第幾秒關的, intent)。back＝第幾秒恢復；trying(秒)＝那時候是不是在重連。"""
    with World(up=True, sup="on", unlock_at=None) as w, patch.object(P, "_script_using", lambda n: using):
        P.set_intent(M, True, up=True)
        mem, t0, base, at = {}, w.t, w.status, None
        w.up = False
        w.status = lambda: {**base(), "reconnecting": trying(w.t - t0), "device_state": "reconnecting" if trying(w.t - t0) else "blocked", **extra}
        while w.t - t0 <= secs:
            if back is not None and w.t - t0 >= back:
                w.up, w.status = True, base
            if P.watch_once(mem, w.said.append):
                at = w.t - t0
                break
            w.t += 5
        return at, P.intent(M), w.did("pause")


check("沒有腳本在用：重連中也是約 10 秒關", drop(False, 200), (10, False, ["pause"]))
check("腳本在用、重連中：寬限到 90 秒", drop(True, 200), (90, False, ["pause"]))
check("腳本在用、60 秒連回來：不關", drop(True, 200, back=60), (None, True, []))
check("腳本在用、暖機也算", drop(True, 200, trying=lambda s: False, warming=True)[0], 90)
check("腳本在用但沒有在重連：約 10 秒關", drop(True, 200, trying=lambda s: False)[0], 10)
check("重連停了約 10 秒：不等到 90 秒", drop(True, 200, trying=lambda s: s < 40)[0], 50)
check("剛連好、狀態還沒跟上的幾秒不算", drop(True, 200, trying=lambda s: s < 40, back=45), (None, True, []))
check("鎖著但服務還在：不算中斷", drop(True, 200, trying=lambda s: False, runner_locked=True, released=False), (None, True, []))
LOCKS = os.environ.get("MS_LOCK_DIR")
os.environ["MS_LOCK_DIR"] = os.path.join(TMP, "locks")
DL2 = subprocess.Popen([sys.executable, "-c", f"import sys,time; sys.path.insert(0, {P.MSCTL_DIR!r}); import devlock; devlock.hold_device('main16pm', '測試'); print('ok', flush=True); time.sleep(30)"],
                       stdout=subprocess.PIPE, text=True, env=os.environ.copy())
check("真的裝置鎖：別的程式拿著看得到", DL2.stdout.readline().strip(), "ok")
r = subprocess.run([sys.executable, "-c", f"import sys; sys.path.insert(0, {ROOT!r}); from ms.core import phone_link as P; print(P._script_using('main16pm'), P._script_using('ipad'))"],
                   capture_output=True, text=True, env=os.environ.copy())
check("真的裝置鎖：只認那一台", r.stdout.strip(), "True False")
DL2.kill(), DL2.wait()
r = subprocess.run([sys.executable, "-c", f"import sys; sys.path.insert(0, {ROOT!r}); from ms.core import phone_link as P; print(P._script_using('main16pm'))"], capture_output=True, text=True, env=os.environ.copy())
check("程式結束就不算在用", r.stdout.strip(), "False")
os.environ.pop("MS_LOCK_DIR")
check("沒指定測試的鎖資料夾：不看正式的鎖", P._script_using(M), False)
os.environ["MS_LOCK_DIR"] = LOCKS or os.path.join(TMP, "locks")
with patch.object(P, "_devlock", lambda: (_ for _ in ()).throw(ImportError())):
    check("查不到裝置鎖＝當作沒有腳本", P._script_using(M), False)
with World(sup="on") as w:
    P.set_intent(M, True)
    with P._busy(M):
        check("正在連接：不插手", watch(w, 60), [])
    check("指揮艙連到一半被關掉：收掉，不留著重試", (len(watch(w, 60)), w.sup, P.intent(M)), (1, "off", False))

# ---------- 指揮艙按鈕 ----------
import web_console as W  # noqa: E402
check("UDID 和指揮艙一致", all(W.BOND_DEVICE_UDIDS[n] == d["udid"] for n, d in P.DEVICES.items()))


def console(w, users=None):
    W.PHONE_JOBS.clear(), W.PHONE_LAST.clear()
    W._phones_cache.update(t=0.0)
    return patch.object(W, "device_users", lambda: users or {})


def settle():
    for t in threading.enumerate():
        if t.name.startswith("phone-"):
            t.join(10)


with World() as w, console(w):
    gate, real = threading.Event(), w.sleep
    w.sleep = lambda s: (gate.wait(10), real(s))
    with patch.object(P, "_sleep", w.sleep):
        first = W.phone_action("連接", {"name": M})
        second = W.phone_action("連接", {"name": M})
        job = W.phones_state()[M]["job"]
        gate.set()
        settle()
    s = W.phones_state()[M]
    check("連按兩次只連一次", (first["ok"], second["ok"], job, w.did(), s["state"], s["job"], s["last"]["ok"]), (True, False, "連接", ["resume"], "connected", "", True))
with World(here=False) as w, console(w):
    W.phone_action("連接", {"name": M})
    settle()
    s = W.phones_state()[M]
    check("失敗原因留在頁面上", (s["last"]["ok"], "沒有接上" in s["last"]["msg"], s["state"]), (False, True, "off"))
with World("ipad", up=True, sup="on") as w, console(w):
    r = W.phone_action("關閉", {"name": "ipad"})
    check("iPad 關閉先問", (r["ok"], "密碼" in r["ask"], w.did()), (False, True, []))
    check("iPad 確認後才關", (W.phone_action("關閉", {"name": "ipad", "confirm": True})["ok"], w.did()), (True, ["pause"]))
with World(up=True, sup="on") as w, console(w, {M: "刷羈絆"}):
    check("有腳本在用：關閉先問", "刷羈絆" in W.phone_action("關閉", {"name": M})["ask"])
    check("有腳本在用：不續簽、不重連", (W.phone_action("續簽", {"name": M, "confirm": True})["ok"], W.phone_action("連接", {"name": M})["ok"], w.did()), (False, False, []))
    check("確認後關閉", (W.phone_action("關閉", {"name": M, "confirm": True})["ok"], P.intent(M)), (True, False))
with World(unlock_at=None) as w, console(w):
    gate, real = threading.Event(), w.sleep
    w.sleep = lambda s: (gate.wait(10), real(s))
    with patch.object(P, "_sleep", w.sleep):
        W.phone_action("連接", {"name": M})
        r = W.phone_action("關閉", {"name": M})
        gate.set()
        settle()
    check("連接中可以關閉，結果看關閉的", (r["ok"], w.sup, P.intent(M), W.PHONE_LAST[M]["msg"], W.PHONE_JOBS), (True, "off", False, "主手機已關閉", {}))
with World(up=True, sup="on", owner="mcp-9") as w, console(w):
    r = W.phone_action("關閉", {"name": M})
    check("主手機別的工作階段在用：關閉先問", (r["ok"], "別的工作階段" in r.get("ask", ""), w.did()), (False, True, []))
    check("確認後才關", (W.phone_action("關閉", {"name": M, "confirm": True})["ok"], w.did()), (True, ["pause"]))
with World(up=True, sup="on", owner="ms-bond") as w, console(w):
    check("我們自己握著：直接關", W.phone_action("關閉", {"name": M})["ok"])
check("不認得的裝置", W.phone_action("連接", {"name": "iphone8"})["ok"], False)
with World(unlock_at=None) as w, console(w):
    seen = dict(W.STOPS)
    w.on_tick = lambda s: s.t - 1_800_000_000 > 10 and "assist" not in done and (done.append("assist"), W.note_stop("assist"))
    done = []
    check("等主手機連接時按停止：不連了、停掉", (W.connect_main_for(seen, ("assist",)), w.sup, w.took if hasattr(w, "took") else 0), (W.STOPPED_MSG, "off", 0))
    check("沒連上的原因會帶到開始", W.connect_main_for(dict(W.STOPS), ("assist",)).startswith("主手機沒有連上，這次沒有開始："))

# ---------- renew.sh（假的 HOME、假指令） ----------
SRC = os.path.join(os.path.dirname(os.path.dirname(ROOT)), "auto-renew", "renew.sh")
H = os.path.join(TMP, "home")


def sh(path, body):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write("#!/bin/bash\n" + body)
    os.chmod(path, 0o755)


def signed(path, hours):
    """描述檔：這裡不簽章，假的 security 直接把內容印出來。"""
    exp = __import__("datetime").datetime.fromtimestamp(time.time() + hours * 3600, __import__("datetime").timezone.utc).replace(tzinfo=None)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        plistlib.dump({"ExpirationDate": exp, "Entitlements": {"application-identifier": "T.com.leeguoo.iphone-use.runner.t"}}, f)


CALLS = os.path.join(TMP, "calls.txt")
PROF = {"default": os.path.join(H, ".iphone-use", P.PROFILE), "ipad": os.path.join(H, ".iphone-use/instances/ipad", P.PROFILE)}
for inst, lab in (("default", "com.leeguoo.iphone-use"), ("ipad", "com.leeguoo.iphone-use.ipad")):
    pl = os.path.join(H, "Library/LaunchAgents", lab + ".plist")
    os.makedirs(os.path.dirname(pl), exist_ok=True)
    with open(pl, "wb") as f:
        plistlib.dump({"EnvironmentVariables": {"IPHONE_USE_UDID": "U-" + inst}}, f)
sh(os.path.join(H, "security"), 'cat "${@: -1}"\n')
sh(os.path.join(H, "osa"), f'echo "notify ${{@: -1}}" >> "{CALLS}"\n')
sh(os.path.join(H, "xcrun"), f'echo devicectl >> "{CALLS}"\ncp "{TMP}/devs.json" "${{@: -1}}"\n')
sh(os.path.join(H, "iu"), f'if [ "$1" = status ]; then cat "{TMP}/status.json"; exit 1; fi\necho "iu $*" >> "{CALLS}"\n[ -f "{TMP}/new.bin" ] && cp "{TMP}/new.bin" "$(cat "{TMP}/target")"\ncat "{TMP}/setup.txt"\nexit $(cat "{TMP}/rc")\n')
sh(os.path.join(H, ".iphone-use/setup-runner.sh"), f'echo "runner $1" >> "{CALLS}"\n')


def renew(*args, here=("default", "ipad"), left=(100, 100), rc=0, out="", new=None, on=None, owner=None, keep=False, hour=20, xs=None):
    for inst, h in zip(("default", "ipad"), left):
        signed(PROF[inst], h)
    xp = os.path.join(H, "xs.mobileprovision")
    if xs is not None:
        signed(xp, xs)
    elif os.path.exists(xp):
        os.remove(xp)
    for fn in (CALLS, os.path.join(TMP, "new.bin")) + (() if keep else (os.path.join(H, ".iphone-use-renew", "last-notice"),)):
        if os.path.exists(fn):
            os.remove(fn)
    if new:
        signed(os.path.join(TMP, "new.bin"), new)
    files = {"devs.json": json.dumps({"result": {"devices": [{"hardwareProperties": {"udid": "U-" + i}, "connectionProperties": {"transportType": "wired", "tunnelState": "connected"} if i in here
             else {"tunnelState": "unavailable"}} for i in PROF]}}), "status.json": json.dumps({"owner": owner, "owner_lease_remaining_secs": 100} if owner else {}),
             "setup.txt": out, "rc": str(rc), "target": PROF[args[1]] if len(args) == 2 and args[1] in PROF else "", "pl.json": json.dumps({"main16pm": {"on": on}})}
    for fn, body in files.items():
        with open(os.path.join(TMP, fn), "w", encoding="utf-8") as f:
            f.write(body)
    env = {"HOME": H, "PATH": "/usr/bin:/bin", "LANG": "en_US.UTF-8", "RENEW_IPHONE_USE": os.path.join(H, "iu"), "RENEW_XCRUN": os.path.join(H, "xcrun"), "RENEW_SECURITY": os.path.join(H, "security"),
           "RENEW_OSASCRIPT": os.path.join(H, "osa"), "RENEW_PHONE_LINK": os.path.join(TMP, "pl.json"), "RENEW_XS_PROFILE": xp, "RENEW_HOUR": f"{hour:02d}"}
    r = subprocess.run(["/bin/bash", SRC, *args], capture_output=True, text=True, env=env, timeout=60)
    got = open(CALLS, encoding="utf-8").read().splitlines() if os.path.exists(CALLS) else []
    return r.returncode, [c for c in got if c != "devicectl"], "devicectl" in got, r.stdout + r.stderr


src = open(SRC, encoding="utf-8").read()
check("renew.sh 不再有視窗", "display dialog" in src or "ask_user" in src or "未知錯誤，" in src, False)
check("排程：還久，不查手機、不通知", renew()[:3], (0, [], False))
check("排程：快到期但沒接上，不吵", renew(left=(20, -100), here=())[:2], (0, []))
rc, got, _, _ = renew(left=(100, 20), here=("ipad",))
check("排程：接著又快到期，只提醒", (rc, len(got), "iPad" in got[0] and "主手機" in got[0] if got else got), (0, 1, True))
check("排程：同一天不再提醒", renew(left=(100, 20), keep=True)[1], [])
got = renew(left=(30, 20), xs=100)[1]                              # 2026-12-23 使用者要求：主手機、iPad、XS 合成一則
check("排程：三台合成一則，早到期的在前", (len(got), got[0].find("iPad") < got[0].find("主手機") < got[0].find("XS") if got else got), (1, True))
check("排程：還沒到期的不寫已過期、過期的要寫", ["主手機 已過期" in g and "iPad 已過期" not in g for g in renew(left=(-5, 100))[1]], [True])
check("排程：不急的只在 19～23 點跳", [len(renew(left=(100, 20), hour=h)[1]) for h in (3, 8, 12, 18, 19, 23)], [0, 0, 0, 0, 1, 1])
check("排程：剩不到 12 小時早上 8 點起就跳，半夜不跳", [len(renew(left=(100, 6), hour=h)[1]) for h in (3, 7, 8, 9)], [0, 0, 1, 1])
renew(left=(100, 20), hour=12)
check("排程：白天沒跳的，不算今天提醒過", len(renew(left=(100, 20), keep=True)[1]), 1)
check("--status 三台都列", [n in renew("--status", xs=50)[3] for n in ("主手機", "iPad", "XS")], [True] * 3)
check("--now 要指定一台", [renew("--now")[0], renew("--now", "xx")[0], renew("--now", "ipad", "default")[0], renew("--bad")[0]], [2] * 4)
rc, got, _, _ = renew("--now", "default", here=("ipad",))
check("--now 沒接上：馬上說，不跑 setup", (rc, len(got), "沒有接上" in got[0]), (1, 1, True))
rc, got, _, _ = renew("--now", "ipad", owner="mcp-1")
check("--now 有人在用：不跑", (rc, any(c.startswith("iu") for c in got)), (1, False))
rc, got, _, _ = renew("--now", "ipad", left=(5, 5), new=168)
check("--now ipad：只處理 iPad、不停它", (rc, [c for c in got if not c.startswith("notify")], "續簽完成" in got[-1]), (0, ["iu setup --instance ipad"], True))
rc, got, _, _ = renew("--now", "default", left=(5, 5), new=168, on=False)
check("--now 主手機沒有要連：續完放開", (rc, [c for c in got if not c.startswith("notify")]), (0, ["iu setup", "runner pause"]))
rc, got, _, _ = renew("--now", "default", left=(5, 5), new=168, on=True)
check("--now 主手機要連著：不放開", (rc, [c for c in got if not c.startswith("notify")]), (0, ["iu setup"]))
rc, got, _, _ = renew("--now", "default", left=(5, 5), rc=1, out=FAILOUT, on=True)
check("--now 失敗：真正原因、停掉重試", (rc, "描述檔" in got[-1], "runner pause" in got), (1, True, True))
rc, got, _, _ = renew("--now", "ipad", left=(5, 5), rc=1, out="✗ brand new failure text\n")
check("--now 沒見過的錯：照原文寫", "brand new failure text" in got[-1])

rc, got, _, _ = renew("--now", "ipad", left=(167, 167), new=167.6)
check("--now 剛續過又續一次也算成功", rc, 0)
import fcntl  # noqa: E402
for inst, dev in (("ipad", "ipad"), ("default", M)):
    with open(os.path.join(TMP, f"pl.json.{dev}.lock"), "w") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        rc, got, _, _ = renew("--now", inst, left=(5, 5), new=168)
        check(f"--now {inst}：指揮艙正在連接就不跑", (rc, any(c.startswith("iu") for c in got), "指揮艙" in got[-1]), (1, False, True))
    check(f"--now {inst}：放開後照常", renew("--now", inst, left=(5, 5), new=168, on=True)[0], 0)
    with open(os.path.join(TMP, f"pl.json.{dev}.lock"), "w") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB)      # 跑完有放開（子程式沒有把鎖帶走）
import re  # noqa: E402
check("renew.sh：變數後面緊接中文要寫 ${x}（bash 3.2 會讀錯）", re.findall(r"\$[A-Za-z_]\w*(?=[^\x00-\x7f])", re.sub(r"(?m)^\s*#.*$", "", src), re.A), [])
ins = open(os.path.join(os.path.dirname(SRC), "install.sh"), encoding="utf-8").read()
check("install.sh：先 enable 再 bootstrap", 0 < ins.find('launchctl enable "$DOMAIN/$LABEL"') < ins.find("launchctl bootstrap"))

print("全部通過" if not FAILS else f"{len(FAILS)} 項失敗")
sys.exit(1 if FAILS else 0)
