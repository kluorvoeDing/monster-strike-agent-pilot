"""
MS_KEEP_IPAD（2026-12-09 使用者要求：不在家時 iPad 不釋放，免得重連要人輸密碼）的離線測試。
用假 client／假子行程，不連手機。

  python3 tools/test_keep_ipad.py
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from ms.core.devices import IphoneUseDevice  # noqa: E402
from ms_pilot.core.client import iPhoneClient  # noqa: E402

FAILS = []


def check(name, got, want):
    ok = got == want
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f" -> {got}，應該是 {want}"))
    if not ok:
        FAILS.append(name)


class FakeClient:
    def __init__(self):
        self.calls = []

    def release_owner(self):
        self.calls.append("release_owner")

    def close(self, release=True):
        self.calls.append(("close", release))


def close_device(name, env_value):
    """回傳 (client 呼叫紀錄, log 行)；環境變數用完還原。"""
    old = os.environ.get("MS_KEEP_IPAD")
    if env_value is None:
        os.environ.pop("MS_KEEP_IPAD", None)
    else:
        os.environ["MS_KEEP_IPAD"] = env_value
    try:
        dev = object.__new__(IphoneUseDevice)
        dev.name = name
        logs = []
        dev.log = logs.append
        dev.c = FakeClient()
        dev.close()
        return dev.c.calls, logs
    finally:
        if old is None:
            os.environ.pop("MS_KEEP_IPAD", None)
        else:
            os.environ["MS_KEEP_IPAD"] = old


# devices 層
calls, logs = close_device("ipad", "1")
check("ipad+MS_KEEP_IPAD=1：不呼叫 release_owner", "release_owner" in calls, False)
check("ipad+MS_KEEP_IPAD=1：close(release=False) 一次", calls, [("close", False)])
check("ipad+MS_KEEP_IPAD=1：有寫 log", any("不釋放（MS_KEEP_IPAD=1）" in s for s in logs), True)

calls, logs = close_device("ipad", None)
check("ipad 沒設：照舊釋放", calls, ["release_owner", ("close", True)])
check("ipad 沒設：不寫不釋放 log", logs, [])

calls, _ = close_device("main16pm", "1")
check("main16pm+MS_KEEP_IPAD=1：照舊釋放", calls, ["release_owner", ("close", True)])

for v in ("true", "0", "", " 1", "yes"):
    calls, _ = close_device("ipad", v)
    check(f"ipad+MS_KEEP_IPAD={v!r}：照舊釋放", calls, ["release_owner", ("close", True)])


# client 層：iPhoneClient.close() 本身會送 phone_release_owner，release=False 才不送
class FakeProc:
    def __init__(self):
        self.terminated = False

    def poll(self):
        return None

    def terminate(self):
        self.terminated = True


def client_close(**kw):
    c = object.__new__(iPhoneClient)
    sent = []
    c.call_tool = lambda name, arguments=None: sent.append(name)
    c.proc = FakeProc()
    c.close(**kw)
    return sent, c.proc.terminated


sent, term = client_close()
check("client.close() 預設：送 phone_release_owner", sent, ["phone_release_owner"])
check("client.close() 預設：結束子行程", term, True)
sent, term = client_close(release=False)
check("client.close(release=False)：不送任何工具呼叫", sent, [])
check("client.close(release=False)：仍結束子行程", term, True)

# owner：只有 ipad＋MS_KEEP_IPAD=1＋外部 IPHONE_USE_OWNER 非空才沿用外部，其他一律 ms-bond。
# 走真的 IphoneUseDevice.__init__，假 iPhoneClient 記下建立當下子行程會拿到的 IPHONE_USE_OWNER。
import ms.core.devices as D  # noqa: E402
import ms_pilot.core.client as C  # noqa: E402


class RecClient:
    seen = []

    def __init__(self, owner=None, mcp_path=None):
        RecClient.seen.append(os.environ.get("IPHONE_USE_OWNER"))

    def status(self):
        return {"drivable": True}


def init_owner(name, keep, ext):
    keys = ("MS_KEEP_IPAD", "IPHONE_USE_OWNER")
    old = {k: os.environ.get(k) for k in keys}
    saved = (C.iPhoneClient, C.resolve_mcp_binary, D.wait_drivable)
    for k, v in zip(keys, (keep, ext)):
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v
    C.iPhoneClient, C.resolve_mcp_binary = RecClient, lambda: "/fake/iphone-use-mcp"
    D.wait_drivable = lambda c, tries: {"drivable": True}
    RecClient.seen = []
    logs = []
    try:
        D.IphoneUseDevice(name, "default" if name == "main16pm" else "ipad", logs.append)
        after = os.environ.get("IPHONE_USE_OWNER")
        return RecClient.seen, logs, after
    finally:
        C.iPhoneClient, C.resolve_mcp_binary, D.wait_drivable = saved
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


seen, logs, after = init_owner("ipad", "1", "claude-main")
check("ipad+1+外部 owner：子行程用外部 owner", seen, ["claude-main"])
check("ipad+1+外部 owner：log 寫出 owner", any("擁有者：claude-main" in s for s in logs), True)
check("ipad+1+外部 owner：建完還原環境變數", after, "claude-main")
seen, logs, _ = init_owner("ipad", "1", None)
check("ipad+1 沒外部 owner：ms-bond", seen, ["ms-bond"])
check("ipad+1 沒外部 owner：log 寫 ms-bond", any("擁有者：ms-bond" in s for s in logs), True)
seen, _, _ = init_owner("ipad", "1", "")
check("ipad+1 外部 owner 空字串：ms-bond", seen, ["ms-bond"])
seen, _, after = init_owner("main16pm", "1", "claude-main")
check("main16pm+1+外部 owner：ms-bond", seen, ["ms-bond"])
check("main16pm：建完還原環境變數", after, "claude-main")
seen, _, _ = init_owner("ipad", None, "claude-main")
check("ipad 沒設開關+外部 owner：ms-bond", seen, ["ms-bond"])
seen, _, _ = init_owner("ipad", "true", "claude-main")
check("ipad 開關 'true'+外部 owner：ms-bond", seen, ["ms-bond"])

# 重連（2026-12-22）：MS_KEEP_IPAD=1 時 iPad 被釋放、離線、要密碼就停，絕不送 phone_reconnect；
# phone_screenshot／phone_elements／phone_tap 也會自己把釋放的 iPad 叫回來，所以送之前先看狀態。
import threading  # noqa: E402
from PIL import Image  # noqa: E402

TOOLS = ("phone_reconnect", "phone_screenshot", "phone_elements", "phone_tap", "phone_run_steps")
READY = {"drivable": True}
REL = {"drivable": False, "released": True, "hint": "direct device service was released after inactivity — reconnect"}
LOCK = {"drivable": False, "setup_phase": "lock-wait", "hint": "unlock"}
OFF = {"drivable": False, "device_state": "offline", "screen_state": "offline", "hint": "offline"}
WARM = {"drivable": False, "warming": True, "hint": "warming"}


class StClient(iPhoneClient):
    """真的 iPhoneClient，只換掉送出去那一層：seq＝每次 phone_status 的回覆（用完停在最後一個）；fail＝前幾次非狀態呼叫丟例外。"""
    seq, fail, made = [READY], 0, None

    def __init__(self, owner=None, mcp_path=None):
        self.st, self.left, self.sent, self.closed = list(self.seq), self.fail, [], []
        StClient.made = self

    def close(self, release=True):
        self.closed.append(release)

    def call_tool(self, name, arguments=None):
        self.sent.append(name)
        if name == "phone_status":
            return dict(self.st.pop(0) if len(self.st) > 1 else self.st[0])
        if name == "phone_reconnect":
            self.st = [READY]
            return {"ok": True}
        if self.left:
            self.left -= 1
            raise RuntimeError("呼叫失敗")
        return '#0 [Application] "怪物彈珠"' if name == "phone_elements" else "ok"

    def get_screenshot_image(self):
        self.call_tool("phone_screenshot")
        return Image.new("RGB", (1200, 838))


ACT = {"tap": lambda d: d.tap(0.5, 0.5, "測試"), "drag": lambda d: d.drag((0.5, 0.45), (0.6, 0.6), 100, "測試"), "snap": lambda d: d.snap()}


def run(what, seq, keep="1", name="ipad", fail=0, guard=True):
    """what：init／snap／tap／drag；或函式（拿到截過一張圖的裝置，seq 不用）。回 (例外或 None, 送過的工具（不含 phone_status）)，函式就回它的結果。"""
    old, sleep = os.environ.get("MS_KEEP_IPAD"), D.time.sleep
    saved = (C.iPhoneClient, C.resolve_mcp_binary, D.SHOT_DIR)
    if keep is None:
        os.environ.pop("MS_KEEP_IPAD", None)
    else:
        os.environ["MS_KEEP_IPAD"] = keep
    C.iPhoneClient, C.resolve_mcp_binary = StClient, lambda: "/fake/iphone-use-mcp"
    D.SHOT_DIR = TMP
    D.time.sleep = lambda s: None
    StClient.seq, StClient.fail = (seq if what == "init" else [READY]), 0
    try:
        try:
            d = D.IphoneUseDevice(name, "default" if name == "main16pm" else "ipad", lambda m: None)
            c = d.c
            if what != "init":
                d.guard_app = guard
                d.snap()
                c.sent.clear()
                if callable(what):
                    return what(d, c)
                c.st, c.left = list(seq), fail
                ACT[what](d)
            return None, [t for t in c.sent if t != "phone_status"]
        except RuntimeError as e:
            return e, [t for t in StClient.made.sent if t != "phone_status"]
    finally:
        D.time.sleep = sleep
        C.iPhoneClient, C.resolve_mcp_binary, D.SHOT_DIR = saved
        if old is None:
            os.environ.pop("MS_KEEP_IPAD", None)
        else:
            os.environ["MS_KEEP_IPAD"] = old


import tempfile  # noqa: E402
TMP = tempfile.mkdtemp(prefix="keep_ipad_")
clear = lambda e: e is not None and "MS_KEEP_IPAD=1" in str(e) and "不自動重連" in str(e)
for label, st in (("已釋放", REL), ("要密碼", LOCK), ("離線", OFF)):
    e, sent = run("init", [st])
    check(f"iPad+1 啟動時{label}：丟清楚的例外、什麼工具都不叫", (clear(e), sent), (True, []))
    for what in ("snap", "tap", "drag"):
        for guard in (True, False):
            e, sent = run(what, [st], guard=guard)
            check(f"iPad+1 {what}（前景檢查{'開' if guard else '關'}）時{label}：丟清楚的例外，沒有重連、也沒有任何會叫醒的呼叫", (clear(e), sent), (True, []))
    e, sent = run("snap", [READY, st], fail=1)
    check(f"iPad+1 截圖失敗、再看狀態是{label}：停，不重連、不再截", (clear(e), sent), (True, ["phone_screenshot"]))
e, sent = run("snap", [READY], fail=1)
check("iPad+1 只是單次截圖失敗、狀態還能操作：照舊再截一次，沒有重連", (e, sent), (None, ["phone_screenshot", "phone_screenshot"]))
e, sent = run("tap", [READY], fail=1, guard=False)
check("iPad+1 點擊失敗、狀態還能操作：不重送、不重連、不丟例外", (e, sent), (None, ["phone_tap"]))
e, sent = run("init", [WARM, WARM, READY])
check("iPad+1 啟動時服務正在暖機：只等、不重連", (e, sent), (None, []))
e, sent = run("init", [WARM])
check("iPad+1 一直暖機：等到上限後停，不重連", (clear(e), sent), (True, []))
e, sent = run("init", [WARM, REL])
check("iPad+1 暖機後變成已釋放：停，不重連", (clear(e), sent), (True, []))

# 審查必修（2026-12-22）：查狀態時碰到暖機、短暫離線，等到恢復後手上的座標是等待前的，這一下不能送
for label, st in (("暖機", WARM), ("短暫離線", OFF)):
    for what in ("tap", "drag"):
        for guard in (True, False):
            def after_wait(d, c, st=st, what=what, guard=guard):
                d.guard_app, logs = guard, []
                d.log = logs.append
                touch = lambda: [t for t in c.sent if t in ("phone_tap", "phone_run_steps")]
                c.st = [st, st, READY]
                r = ACT[what](d)
                first = touch()
                ACT[what](d)               # 狀態已經正常，但還沒重新截圖
                second = touch()
                d.snap()
                ACT[what](d)
                return (first, second, len(touch()), "phone_reconnect" in c.sent, r in (None, False),
                        any("沒有送出" in m for m in logs))
            check(f"iPad+1 {what}（前景檢查{'開' if guard else '關'}）{label}後恢復：這一下不送、重新截圖後照常送",
                  run(after_wait, None), ([], [], 1, False, True, True))


def steady(d, c):
    d.guard_app = False
    c.st = [READY]
    for _ in range(3):
        ACT["tap"](d)
    return c.sent.count("phone_tap")


check("iPad+1 狀態一直正常：連點不受影響", run(steady, None), 3)

# 小修 B、C：暖機／重連中就等（released 同時為真也等）；單純 released、releasing 馬上停，而且優先於 drivable
REL_WARM = dict(REL, warming=True)
REL_RECON = dict(REL, reconnecting=True)
REL_READY = {"drivable": True, "released": True}
STATE_REL = {"drivable": True, "device_state": "released"}
RELEASING = {"drivable": False, "releasing": True}
for label, st in (("已釋放＋暖機", REL_WARM), ("已釋放＋重連中", REL_RECON)):
    e, sent = run("init", [st, st, READY])
    check(f"iPad+1 啟動時{label}：等它恢復，不重連", (e, sent), (None, []))
    e, sent = run("init", [st])
    check(f"iPad+1 啟動時一直{label}：等到上限後停，不重連", (clear(e), sent), (True, []))


def reads(seq):
    """第幾次看狀態時停下（馬上停＝1）。"""
    run("init", seq)
    return StClient.made.sent.count("phone_status")


for label, st in (("單純已釋放", REL), ("釋放中", RELEASING), ("已釋放卻寫能操作", REL_READY), ("device_state 已釋放卻寫能操作", STATE_REL)):
    e, sent = run("init", [st])
    check(f"iPad+1 啟動時{label}：馬上停，不重連", (clear(e), sent, reads([st])), (True, [], 1))
    for what in ("snap", "tap", "drag"):
        e, sent = run(what, [st])
        check(f"iPad+1 {what} 時{label}：停，什麼工具都不叫", (clear(e), sent), (True, []))
e, sent = run("init", [{"drivable": True, "released": True, "reconnecting": True}])
check("iPad+1 能操作、released 還沒清掉但標著重連中：照常用", (e, sent), (None, []))

e, sent = run("init", [{"drivable": True, "setup_phase": "lock-wait"}])
check("iPad+1 能操作、setup_phase 還留著 lock-wait：照常用（能不能操作以 drivable 為準）", (e, sent), (None, []))

# 小修 E：啟動失敗時收掉子行程、不送釋放（只限保留模式）
e, _ = run("init", [REL])
check("iPad+1 啟動失敗：close(release=False) 一次", (clear(e), StClient.made.closed), (True, [False]))
e, _ = run("init", [LOCK], keep=None)
check("iPad 沒設、啟動失敗：和原本一樣不另外 close", (e is not None, StClient.made.closed), (True, []))
e, _ = run("init", [LOCK], name="main16pm")
check("主手機+1 啟動失敗：釋放並收掉子行程，不留下背景重試（2026-12-22）", (e is not None, StClient.made.closed), (True, [True]))


# 小修 D：收尾時一行寫狀態查詢的次數與中位耗時
def stats(d, c):
    logs = []
    d.log, d.guard_app = logs.append, False
    for _ in range(3):
        ACT["tap"](d)
    n = c.sent.count("phone_status")
    d.close()
    return n, [m for m in logs if "狀態查詢" in m]


n_, line = run(stats, None)
check("iPad+1 收尾：一行寫狀態查詢次數（含啟動、截圖）與中位毫秒", (n_, len(line), "狀態查詢 5 次" in "".join(line), "中位" in "".join(line) and "毫秒" in "".join(line)),
      (3, 1, True, True))
check("iPad 沒設：不查、不寫這一行", run(stats, None, keep=None), (0, []))
check("主手機+1：不查、不寫這一行", run(stats, None, name="main16pm"), (0, []))

for keep in (None, "0", "true", " 1"):
    e, sent = run("init", [REL], keep=keep)
    check(f"iPad MS_KEEP_IPAD={keep!r} 啟動時已釋放：照舊自動重連", (e, sent), (None, ["phone_reconnect"]))
    e, sent = run("snap", [REL], keep=keep, fail=1)
    check(f"iPad MS_KEEP_IPAD={keep!r} 截圖失敗、已釋放：照舊重連再截", (e, sent), (None, ["phone_screenshot", "phone_reconnect", "phone_screenshot"]))
e, sent = run("init", [REL], name="main16pm")
check("主手機+1 啟動時已釋放：照舊自動重連", (e, sent), (None, ["phone_reconnect"]))
e, sent = run("snap", [REL], name="main16pm", fail=1)
check("主手機+1 截圖失敗、已釋放：照舊重連再截", (e, sent), (None, ["phone_screenshot", "phone_reconnect", "phone_screenshot"]))

if FAILS:
    print(f"\n{len(FAILS)} 項失敗")
    sys.exit(1)
print("\n全部通過")
