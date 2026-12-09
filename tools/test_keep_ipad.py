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

if FAILS:
    print(f"\n{len(FAILS)} 項失敗")
    sys.exit(1)
print("\n全部通過")
