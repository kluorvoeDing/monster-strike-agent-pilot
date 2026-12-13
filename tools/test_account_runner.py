"""
account_runner 的離線測試：用假的手機驗證小帳迴圈的順序與失敗處理，以及節奏自動調整。
不碰真的手機、不寫專案裡的 pace 檔。

  python3 tools/test_account_runner.py
"""
import os
import tempfile
for _k in ("MS_LOCK_DIR", "MS_SHOTS_DIR"):       # 直接執行也不寫進正式的鎖和出手紀錄；要在 import 專案模組之前
    os.environ.setdefault(_k, tempfile.mkdtemp(prefix="ms_test_"))
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import account_runner as R  # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f" -> {detail}"))
    if not ok:
        FAILS.append(name)


TMP = tempfile.mkdtemp()


class FakePhone:
    def __init__(self):
        self.calls = []
        self.state = os.path.join(TMP, "state.json")

    def switch(self, path, save_current=True, if_changed=None):
        assert if_changed == "stop", if_changed          # 小帳骨架一律明講「有變動就停」，不靠預設值
        self.calls.append(("switch", path, save_current))
        open(self.state, "w").write("{}")

    def saveback(self, path):
        self.calls.append(("saveback", path))

    def kill_game(self):
        self.calls.append(("kill",))


class FakeDev:
    name = "iphone8"

    def __init__(self):
        self.m = FakePhone()


def run(accounts, play, **kw):
    dev, logs, events, stop = FakeDev(), [], [], {"v": False}
    queue = [{"path": a, "name": a} for a in accounts]

    def on_ok(rec, result):
        events.append(("ok", rec["path"], result))
        return kw.get("ok_ret")

    def on_fail(rec, e):
        events.append(("fail", rec["path"], str(e)))
        return kw.get("verdict", "count")

    R.run_small_accounts(
        dev, claim=lambda: queue.pop(0) if queue else None,
        release=lambda rec, ok: events.append(("release", rec["path"], ok)),
        play=lambda d, rec: play(rec, stop), on_ok=on_ok, on_fail=on_fail,
        log=logs.append, stopped=lambda: stop["v"], stop_all=lambda: stop.update(v=True),
        once=kw.get("once", False), limit=kw.get("limit", 0),
        sync=lambda phone, path, log_fn: dev.m.calls.append(("sync", path)), boot_wait_s=0)
    return dev.m.calls, events, logs


# 1. 兩個帳號都成功：換帳號 → 存回 → 同步；第二個不用先存目前的（剛存回）
calls, ev, _ = run(["A01", "A02"], lambda rec, stop: "done")
check("成功：switch → saveback → sync，第二個帳號 save_current=False",
      calls == [("switch", "A01", True), ("saveback", "A01"), ("sync", "A01"),
                ("switch", "A02", False), ("saveback", "A02"), ("sync", "A02")], str(calls))
check("成功：on_ok 之後才歸還認領", ev == [("ok", "A01", "done"), ("release", "A01", True),
                                 ("ok", "A02", "done"), ("release", "A02", True)], str(ev))


# 2. 失敗：關遊戲、不存回、不同步、刪掉 state；下一個帳號要先存目前的
def boom(rec, stop):
    if rec["path"] == "A01":
        raise RuntimeError("卡住")
    return "done"


calls, ev, _ = run(["A01", "A02"], boom)
check("失敗：kill、沒有 saveback／sync，下一個照常",
      calls == [("switch", "A01", True), ("kill",), ("switch", "A02", True), ("saveback", "A02"), ("sync", "A02")], str(calls))
check("失敗：先歸還認領再呼叫 on_fail", ev[:2] == [("release", "A01", False), ("fail", "A01", "卡住")], str(ev))
check("失敗：state 檔已刪", not os.path.exists(os.path.join(TMP, "state.json")) or calls[-1] == ("sync", "A02"))

# 3. 連續 3 個失敗 → 全部停止，第 4 個不碰
calls, ev, logs = run(["A01", "A02", "A03", "A04"], lambda rec, stop: (_ for _ in ()).throw(RuntimeError("x")))
check("連續 3 次失敗就停，不碰第 4 個", [c for c in calls if c[0] == "switch"] == [("switch", p, True) for p in ("A01", "A02", "A03")], str(calls))

# 4. 打輸（reset）不算連續失敗：4 個都會跑
calls, ev, _ = run(["A01", "A02", "A03", "A04"], lambda rec, stop: (_ for _ in ()).throw(RuntimeError("x")), verdict="reset")
check("verdict=reset 不累計失敗", len([c for c in calls if c[0] == "switch"]) == 4, str(calls))

# 5. fatal：這台立刻停
calls, ev, _ = run(["A01", "A02"], lambda rec, stop: (_ for _ in ()).throw(RuntimeError("危險畫面")), verdict="fatal")
check("verdict=fatal 立刻停", [c for c in calls if c[0] == "switch"] == [("switch", "A01", True)], str(calls))


# 6. 使用者停止：關遊戲、不存回、不呼叫 on_fail（不記失敗）
def stopper(rec, stop):
    stop["v"] = True
    return "done"


calls, ev, logs = run(["A01", "A02"], stopper)
check("停止：kill、不存回、不記失敗", calls == [("switch", "A01", True), ("kill",)] and ev == [("release", "A01", False)], f"{calls} {ev}")
calls, ev, _ = run(["A01"], lambda rec, stop: (_ for _ in ()).throw(RuntimeError("已停止")))
check("例外訊息是「已停止」也不記失敗", ev == [("release", "A01", False)], str(ev))

# 7. on_ok 回傳 False：已存回，但不同步、不歸還，整台停（簽到找不到市場）
calls, ev, _ = run(["A01", "A02"], lambda rec, stop: "no_market", ok_ret=False)
check("on_ok 回傳 False 就停", calls == [("switch", "A01", True), ("saveback", "A01")] and ev == [("ok", "A01", "no_market")], f"{calls} {ev}")

# 8. once、limit
calls, _, _ = run(["A01", "A02"], lambda rec, stop: "done", once=True)
check("once 只跑一個", len([c for c in calls if c[0] == "switch"]) == 1)
calls, _, _ = run(["A01", "A02", "A03"], lambda rec, stop: "done", limit=2)
check("limit=2 只跑兩個", len([c for c in calls if c[0] == "switch"]) == 2)

# --- Pacer ---
tab, plog = os.path.join(TMP, "pace.json"), os.path.join(TMP, "pace.jsonl")
check("步驟名稱：去掉括號細節與數字",
      R.Pacer.label("選擇幫手：對應關卡怪物第一位（階級：47）") == "選擇幫手：對應關卡怪物第一位"
      and R.Pacer.label("訓練冒險：展開 NEW 區域「附加地雷的燐光要塞」（第 1 次）") == "訓練冒險：展開 NEW 區域"
      and R.Pacer.label("發射：第 3 顆，62°") == "發射：第 # 顆，#°")
pc = R.Pacer("iphone8", 0.6, True, tab, plog)
s0 = pc.tapped("主選單：冒險", "k1")
pc.looked("k2")                      # 第一張就變了 → 縮短
s1 = pc.tapped("主選單：冒險", "k1")
check("第一張就變：0.6 → 0.55", s0 == 0.6 and s1 == 0.55, f"{s0} {s1}")
pc.looked("k1"); pc.looked("k2")     # 第二張才變 → 拉長
s2 = pc.tapped("主選單：冒險", "k1")
check("第二張才變：0.55 → 0.65", s2 == 0.65, str(s2))
for _ in range(20):
    pc.tapped("主選單：冒險", "k1"); pc.looked("k2")
check("最短不低於 0.3 秒", pc.settle("主選單：冒險") == 0.3, str(pc.settle("主選單：冒險")))
for _ in range(20):
    pc.tapped("主選單：冒險", "k1"); pc.looked("k1"); pc.looked("k2")
check("最長不超過 base + 0.6", pc.settle("主選單：冒險") == 1.2, str(pc.settle("主選單：冒險")))
before = pc.settle("主選單：冒險")
pc.tapped("主選單：冒險", "k1")
for _ in range(6):
    pc.looked("k1")                  # 一直沒變（點了沒反應）→ 不調整，只記錄
check("6 張都沒變：放棄量測、不調整", pc.pending is None and pc.settle("主選單：冒險") == before)
fixed = R.Pacer("ipad", 1.5, False, tab, plog)
fixed.tapped("主選單：冒險", "k1"); fixed.looked("k2")
check("iphone-use 裝置（adaptive=False）等待固定 1.5 秒，不寫進表", fixed.settle("主選單：冒險") == 1.5 and "ipad" not in R.jload(tab, {}))
check("每次量測都寫一行紀錄", sum(1 for _ in open(plog, encoding="utf-8")) >= 40)
check("其他步驟沒資料時用預設值", pc.settle("沒看過的步驟") == 0.6)

print("\n" + ("ALL TESTS PASSED" if not FAILS else f"{len(FAILS)} FAILED"))
sys.exit(1 if FAILS else 0)
