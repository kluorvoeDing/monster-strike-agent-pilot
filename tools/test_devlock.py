"""裝置鎖／帳號鎖（msctl/devlock.py）與小帳迴圈跳過「別的腳本正在用的帳號」。

用另一個程式當「別的腳本」拿鎖，確認：拿不到、看得到是誰、kill -9 之後自動放掉。
"""
import os
import signal
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MSCTL = os.path.join(os.path.dirname(os.path.dirname(ROOT)), "msctl")
TMP = tempfile.mkdtemp()
os.environ["MS_LOCK_DIR"] = os.path.join(TMP, "locks")
os.environ["MS_ORB_LEDGER"] = os.path.join(TMP, "orbs.json")
sys.path.insert(0, ROOT)
sys.path.insert(0, MSCTL)
import devlock as L  # noqa: E402
import account_runner as R  # noqa: E402

fails = []


def check(name, got, want):
    if got != want:
        fails.append(f"{name}: got {got!r}, want {want!r}")


OTHER = f"""
import sys, time; sys.path.insert(0, {MSCTL!r})
import devlock as L
L.hold_device("iphone8", "訓練冒險")
assert L.lock_account("A/X", "訓練冒險", "iphone8")
print("ready", flush=True)
time.sleep(60)
"""
p = subprocess.Popen([sys.executable, "-c", OTHER], stdout=subprocess.PIPE, text=True, env=os.environ.copy())
check("另一個程式拿到鎖", p.stdout.readline().strip(), "ready")

# 1. 裝置鎖
try:
    L.hold_device("iphone8", "簽到領獎")
    fails.append("iphone8 被別人拿著，應該拿不到")
except L.Busy as e:
    check("Busy 訊息寫是誰在用", str(e), "iPhone 8 正在被訓練冒險使用")
check("看得到誰在用", (L.devices_in_use().get("iphone8") or {}).get("task"), "訓練冒險")
L.hold_device("iphone7", "簽到領獎")
check("另一台照樣拿得到", (L.device_owner("iphone7") or {}).get("task"), "簽到領獎")
L.hold_device("iphone7", "簽到領獎")        # 同一個程式重複拿不會出錯

# 2. 帳號鎖
check("別人在用的帳號拿不到", L.lock_account("A/X", "簽到領獎"), False)
check("看得到帳號誰在用", (L.account_owner("A/X") or {}).get("task"), "訓練冒險")
check("沒人用的帳號拿得到", L.lock_account("A/Y", "簽到領獎"), True)
check("自己拿著的帳號不算別人在用", L.account_owner("A/Y"), None)
L.unlock_account("A/Y")

# 3. 認領：跳過別人在用的，還回去、不算處理過
CLAIMED = set()
todo = [{"path": "A/X"}, {"path": "A/Y"}, {"path": "A/Z"}]


DONE: set = set()


def claim():
    for r in todo:
        if r["path"] not in CLAIMED and r["path"] not in DONE:
            CLAIMED.add(r["path"])
            return r
    return None


rec, busy = R.claim_free(claim, lambda r: CLAIMED.discard(r["path"]), L, "簽到領獎", "iphone7")
check("跳過 X 拿到 Y", rec["path"], "A/Y")
check("X 記在被佔用清單", [(r["path"], o.get("task")) for r, o in busy], [("A/X", "訓練冒險")])
check("X 已還回去（之後還能認領）", sorted(CLAIMED), ["A/Y"])
L.unlock_account("A/Y")


# 4. 小帳迴圈：Y、Z 跑完，剩 X 被佔用 → 等，不說「沒有帳號了」；帳號鎖跑完就放
class Phone:
    state = os.path.join(TMP, "state.txt")
    log: list = []

    def switch(self, path, save_current=True, if_changed=None):
        self.log.append(("switch", path, L.account_owner(path), L._path("acc", path) in L.held_by_me()))

    def kill_game(self):
        pass

    def saveback(self, path):
        self.log.append(("saveback", path))


class Dev:
    name = "iphone7"
    orbs = None

    def __init__(self):
        self.m = Phone()

    def log(self, m):
        pass


CLAIMED.clear()
done, logs, synced = [], [], []
waits = [0]


def stopped():
    return waits[0] >= 1


def log(m):
    logs.append(m)
    if "正被別的腳本用" in m:
        waits[0] += 1


dev = Dev()
R.run_small_accounts(dev, claim=claim, release=lambda r, ok: (CLAIMED.discard(r["path"]), ok and (done.append(r["path"]), DONE.add(r["path"]))),
                     play=lambda d, r: "ok", on_ok=lambda r, x: None, on_fail=lambda r, e: "count", log=log,
                     stopped=stopped, stop_all=lambda: None, sync=lambda ph, path, log_fn=None: synced.append(path),
                     boot_wait_s=0, busy_wait_s=0.1)
check("Y、Z 跑完", done, ["A/Y", "A/Z"])
check("每個都同步", synced, ["A/Y", "A/Z"])
check("換進帳號時已拿著帳號鎖", [x[3] for x in dev.m.log if x[0] == "switch"], [True, True])
check("等被佔用的帳號", any("剩下的 1 個帳號正被別的腳本用（訓練冒險）" in m for m in logs), True)
check("沒有誤說沒帳號了", any("沒有要處理的帳號了" in m for m in logs), False)
check("跑完放掉帳號鎖", [h for h in L.held_by_me() if "acc_" in h], [])

# 4b. iphone-use 連線：剛釋放（釋放中）就啟動，變成已釋放後要補一次重連（2026-11-30 iPad 等 2 分鐘連不上）
import bond_devices as BD  # noqa: E402


class Client:
    """照時間順序回狀態；phone_reconnect 之後要再看 after 次才可以操作（0＝永遠連不上）。"""

    def __init__(self, seq, after):
        self.seq, self.after, self.reconnects, self.left = list(seq), after, 0, None

    def status(self):
        if self.left is not None and self.after:
            self.left -= 1
            return {"drivable": True} if self.left < 0 else {"drivable": False, "reconnecting": True}
        return dict(self.seq.pop(0) if len(self.seq) > 1 else self.seq[0])

    def call_tool(self, name):
        self.reconnects += name == "phone_reconnect"
        self.left = self.after

    def ensure_drivable(self):
        from ms_pilot.core.client import iPhoneClient
        return iPhoneClient.ensure_drivable(self)


_sleep, BD.time.sleep = BD.time.sleep, lambda s: None
REL, RELD = {"drivable": False, "releasing": True}, {"drivable": False, "released": True}
for what, seq, after, want in (("已經可以操作：不重連", [{"drivable": True}], 1, (True, 0)),
                               ("已釋放：重連一次", [RELD], 2, (True, 1)),
                               ("釋放中→已釋放：補一次重連", [REL, REL, RELD], 2, (True, 1)),
                               ("一直釋放中：不重連", [REL], 1, (False, 0)),
                               ("重連後還是已釋放：最多補一次", [RELD], 0, (False, 2))):
    c = Client(seq, after)
    check(f"iphone-use 連線 {what}", (bool(BD.wait_drivable(c, 10).get("drivable")), c.reconnects), want)
BD.time.sleep = _sleep

# 5. kill -9 之後鎖自動放掉
os.kill(p.pid, signal.SIGKILL)
p.wait()
time.sleep(0.2)
check("程式死掉後裝置空出來", L.device_owner("iphone8"), None)
check("程式死掉後帳號空出來", L.lock_account("A/X", "簽到領獎"), True)
L.hold_device("iphone8", "簽到領獎")
L.release_device("iphone8")
check("放掉之後沒人用", L.device_owner("iphone8"), None)

if fails:
    print("FAIL")
    for f in fails:
        print("  " + f)
    sys.exit(1)
print("ALL TESTS PASSED")
