"""
小帳「遊戲留著不關」（msctl.Phone.save_live／keep_open／resume）的離線測試：用假的手機（記憶體裡的檔案和程序），不連真的手機。

  python3 tools/test_keep_open.py
"""
import os
import tempfile
for _k in ("MS_LOCK_DIR", "MS_SHOTS_DIR"):       # 直接執行也不寫進正式的鎖和出手紀錄；要在 import 專案模組之前
    os.environ.setdefault(_k, tempfile.mkdtemp(prefix="ms_test_"))
import json
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp()
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(ROOT)), "msctl"))
import msctl as M  # noqa: E402
# 2026-12-16 iPhone XS 取代 iPhone 7：msctl.PHONES 只有現役的 iphone8、iphonexs（iphone7 在 RETIRED_PHONES），下面的篩選只是保險；
# 兩台的 find_data10 都關掉（不然用到 data10 會真的 ssh 去手機找容器；2026-12-22 起 iPhone 8 也是動態找；測試不連手機）
M.PHONES = {_h: dict(_p, find_data10=False) for _h, _p in M.PHONES.items() if _h in ("iphone8", "iphonexs")}
M.DEFAULT.data10 = M.PHONES[M.HOST]["data10"]      # import msctl 時就建好的那台（預設 iPhone 8），上面改 PHONES 影響不到它
M.Phone._lookup_data10 = lambda self: (_ for _ in ()).throw(AssertionError("測試不該去手機上找容器"))      # 這支有假的 ssh，不能裝 no_phone

FAILS = []
CALLS = []
PENDING = []
M._pending_load = lambda: list(PENDING)
M._pending_save = lambda items: PENDING.__setitem__(slice(None), items)
time.sleep = lambda s: HOOK["sleep"]()
HOOK = {"sleep": lambda: None}


def check(name, got, want):
    ok = got == want
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f" -> {got}，應該是 {want}"))
    if not ok:
        FAILS.append(name)


class Phone(M.Phone):
    """假的手機：files[路徑]＝內容，proc＝遊戲程序。"""

    def __init__(self, host="iphone8"):
        super().__init__(host)
        self.state, self.kept_file = os.path.join(TMP, f"state_{host}"), os.path.join(TMP, f"kept_{host}.json")
        self.files = {self.v("A"): "a0", self.v("B"): "b0", self.data10: ""}
        self.n, self.proc, self.on_copy = 0, "", lambda: None

    def v(self, acc): return f"{M.ACCOUNTS}/{acc}/data10.bin"
    def log(self, msg): pass
    def game_proc(self): return self.proc
    def _game_gone(self): return not self.proc
    def current_account(self): return None, False
    def has_data10(self): return bool(self.files.get(self.data10))
    def account_hashes(self): return {self.files[self.v(a)]: a for a in "AB" if self.v(a) in self.files}

    def sha(self, path):
        if path not in self.files:
            raise RuntimeError("沒有這個檔")
        return self.files[path]

    def launch_game(self):
        CALLS.append("launch")
        if not self.proc:
            self.n += 1
            self.proc = f"{self.n} Mon Nov 30 08:00:00 2026"

    def kill_game(self):
        CALLS.append("kill")
        self.proc = ""

    def sh(self, cmd, check=True):
        import shlex
        for part in cmd.split(" && "):
            w = shlex.split(part) if part.startswith(("cp", "mv", "rm -f '")) else [""]
            if w[0] == "cp":
                if HOOK.get("bad_cp") and w[3].startswith(M.UNSURE):
                    if HOOK["bad_cp"] == "fail":
                        raise RuntimeError("空間不足")
                    self.files[w[3]] = "壞掉"
                    continue
                self.files[w[3]] = self.files[w[2]]
                if w[2] == self.data10:
                    self.on_copy()
            elif w[0] == "mv":
                self.files[w[2]] = self.files.pop(w[1])
            elif w[0] == "rm":
                self.files.pop(w[2], None)
        return ""


def fresh(host="iphone8"):
    """換進 A、打一打（遊戲裡的存檔變成 a1）。"""
    for f in os.listdir(TMP):
        os.remove(os.path.join(TMP, f))
    PENDING.clear()
    HOOK.update(sleep=lambda: None, bad_cp="")
    p = Phone(host)
    p.switch("A")
    p.files[p.data10] = "a1"
    CALLS.clear()
    return p


def vault(p): return {a: p.files[p.v(a)] for a in "AB"}


# ---------- 開著存回 ----------
p = fresh()
check("檔案穩定：不關遊戲就存回", (p.save_live("A", p.proc), vault(p), CALLS), (True, {"A": "a1", "B": "b0"}, []))
check("存回前有備份舊的、沒有留下暫存檔", ("a0" in [v for k, v in p.files.items() if k.startswith(M.BACKUP)], [k for k in p.files if k.endswith(".live")]), (True, []))
p = fresh()
HOOK["sleep"] = lambda: p.files.update({p.data10: "a2"})
check("等待的時候遊戲改了檔：不存回、帳號資料夾沒動、暫存檔刪掉", (p.save_live("A", p.proc), vault(p), [k for k in p.files if k.endswith(".live")]), (False, {"A": "a0", "B": "b0"}, []))
p = fresh()
p.on_copy = lambda: p.files.update({p.data10: "a3"})
check("複製完遊戲又改了檔：不存回", (p.save_live("A", p.proc), vault(p)), (False, {"A": "a0", "B": "b0"}))


def live(p, acc):
    try:
        return p.save_live(acc, p.proc)
    except M.IdentityChanged:
        return "身分變了"


p = fresh()
HOOK["sleep"] = lambda: setattr(p, "proc", "77 x")
check("中途遊戲重開過：丟例外、不存回", (live(p, "A"), vault(p), [k for k in p.files if k.endswith(".live")]), ("身分變了", {"A": "a0", "B": "b0"}, []))
p = fresh()
p.proc = ""
check("遊戲沒在跑：丟例外、不存回", (live(p, "A"), vault(p)), ("身分變了", {"A": "a0", "B": "b0"}))
p = fresh()
check("記錄的帳號不是它：丟例外、不存回", (live(p, "B"), vault(p)), ("身分變了", {"A": "a0", "B": "b0"}))

# ---------- 真正的 run_one_account：存回時帳號被換掉，A、B 的資料夾都不能變 ----------
sys.path.insert(0, ROOT)
import account_runner as R  # noqa: E402
import types  # noqa: E402
R.orb_ledger = types.SimpleNamespace(begin=lambda *a: None, end=lambda *a: None, script_name=lambda: "t")


def mss(p):
    """有人用 MSSwitch 換成 B：遊戲關掉重開、存檔變成 B 的（不會更新帳號記錄）。"""
    p.proc = "55 Mon Nov 30 10:00:00 2026"
    p.files[p.data10] = "b0"


def ssh_down(p):
    def bad(path):
        raise RuntimeError("ssh 斷線")
    p.sha = bad


def run_one(before=lambda p: None, during=lambda p: None, keep=True):
    p = fresh()
    p.files[p.data10] = "a0"             # 開始時都存回過（不然換帳號會停下來）
    ev = []

    def play(dev, rec):
        p.files[p.data10] = "a1"
        before(p)
        CALLS.clear()
        HOOK["sleep"] = lambda: during(p)
        return 1
    try:
        R.run_one_account(types.SimpleNamespace(name="iphone8"), {"path": "A"}, p, True, release=lambda r, ok: ev.append(f"release{int(ok)}"), play=play,
                          on_ok=lambda r, x: ev.append("ok"), on_fail=lambda r, e: ev.append("fail") or "fatal", log=lambda m: None, stopped=lambda: False,
                          sync=lambda *a, **k: ev.append("sync"), expected=(), boot_wait_s=0, keep=lambda: keep)
    except R._Done as d:
        ev.append(d.verdict)
    return p, ev


p, ev = run_one()
check("正常打完：開著存回、同步、留著", (ev, vault(p), CALLS, os.path.exists(p.kept_file)), (["ok", "sync", "release1", "ok"], {"A": "a1", "B": "b0"}, [], True))
for name, kw in (("存回前就換成 B", {"before": mss}), ("存回等待的 1.5 秒換成 B", {"during": mss}),
                 ("帳號記錄變成 B", {"before": lambda p: open(p.state, "w").write("B")}),
                 ("ssh 斷線", {"before": ssh_down})):
    p, ev = run_one(**kw)
    check(f"{name}：A、B 資料夾都沒變、不同步、不留著、不關遊戲，記失敗",
          (ev, vault(p), CALLS, os.path.exists(p.kept_file), os.path.exists(p.state)), (["release0", "fail", "fatal"], {"A": "a0", "B": "b0"}, [], False, False))
    if name == "ssh 斷線":                # 連備份都做不到：進度還在手機上，連線恢復後換帳號會停下來、不會被蓋掉
        del p.sha
        try:
            p.switch("B")
            r = "換了"
        except M.PhoneSaveChanged:
            r = "停"
        check(f"{name}：備份不了，之後換帳號會停、進度還在手機上", (r, p.files[p.data10]), ("停", "a1"))
        continue
    check(f"{name}：遊戲裡的存檔另外備份成「未確認」", any("未確認" in k for k in p.files), True)
p, ev = run_one(during=lambda p: p.files.update({p.data10: "a2"}))
check("只是檔案還在寫（帳號、程序都沒變）：照舊關遊戲存回＋同步", (ev, vault(p), CALLS, os.path.exists(p.kept_file)),
      (["ok", "sync", "release1", "ok"], {"A": "a2", "B": "b0"}, ["kill"], False))


# ---------- 停在選單上（被停止、怪物箱滿）：先存回＋同步，再留著（2026-11-30 打完 4 場後怪物箱滿，進度沒存回） ----------
class BoxFull(Exception):
    at_menu = True


def run_stop(exc, keep=True, during=lambda p: None, before=lambda p: None, sync=None):
    p = fresh()
    p.files[p.data10] = "a0"             # 開始時都存回過（不然換帳號保護會多備份一份）
    ev = []

    def play(dev, rec):
        p.files[p.data10] = "a1"
        before(p)
        CALLS.clear()
        HOOK["sleep"] = lambda: during(p)
        raise exc
    try:
        R.run_one_account(types.SimpleNamespace(name="iphone8"), {"path": "A"}, p, True, release=lambda r, ok: ev.append(f"release{int(ok)}"), play=play,
                          on_ok=lambda r, x: ev.append("ok"), on_fail=lambda r, e: ev.append(f"fail（存回{int(getattr(e, 'saved', False))}）") or "fatal", log=lambda m: None,
                          stopped=lambda: False, sync=sync or (lambda *a, **k: ev.append("sync")), expected=(), boot_wait_s=0, keep=(lambda: keep) if keep is not None else None)
    except R._Done as d:
        ev.append(d.verdict)
    return p, ev


unsure = lambda p: [v for k, v in p.files.items() if "未確認" in k]
p, ev = run_stop(R.Stopped())
check("在選單上被停止：存回、同步、留著、不關遊戲", (ev, vault(p), CALLS, os.path.exists(p.kept_file)),
      (["sync", "release0", "stopped"], {"A": "a1", "B": "b0"}, [], True))
check("存回後可以直接沿用", p.resume("A"), True)
p, ev = run_stop(BoxFull("怪物箱已滿"))
check("怪物箱滿：存回、同步、留著、不關遊戲，照樣記失敗", (ev, vault(p), CALLS, os.path.exists(p.kept_file)),
      (["sync", "release0", "fail（存回1）", "fatal"], {"A": "a1", "B": "b0"}, [], True))
for name, exc, kw in (("被停止但不在選單上", R.Stopped(), {"keep": False}), ("怪物箱滿但不確定在選單上", BoxFull("x"), {"keep": False}),
                      ("一般錯誤（在選單上）", RuntimeError("認不出畫面"), {})):
    p, ev = run_stop(exc, **kw)
    check(f"{name}：關遊戲、不存回、不留著，最新存檔另外備份成「未確認」", (vault(p), CALLS, os.path.exists(p.kept_file), "sync" in ev, unsure(p)),
          ({"A": "a0", "B": "b0"}, ["kill"], False, False, ["a1"]))
for exc in (R.Stopped(), BoxFull("x")):
    for name, kw in (("存回前就換成 B", {"before": mss}), ("等待時換成 B", {"during": mss})):
        p, ev = run_stop(exc, **kw)
        check(f"{type(exc).__name__}／{name}：A、B 都沒變、不同步、不留著、不關別人的遊戲、另外備份",
              (vault(p), CALLS, os.path.exists(p.kept_file), os.path.exists(p.state), "sync" in ev, unsure(p)),
              ({"A": "a0", "B": "b0"}, [], False, False, False, ["b0"]))
    n = [0]

    def once(p):
        n[0] += 1
        if n[0] == 1:
            p.files[p.data10] = "a2"
    n[0] = 0
    p, ev = run_stop(exc, during=once)
    check(f"{type(exc).__name__}／第一次存檔還在變：再試一次就存回", (vault(p), CALLS, "sync" in ev, os.path.exists(p.kept_file)),
          ({"A": "a2", "B": "b0"}, [], True, True))

    def always(p):
        n[0] += 1
        p.files[p.data10] = f"x{n[0]}"
    p, ev = run_stop(exc, during=always)
    check(f"{type(exc).__name__}／一直在變：不存回、不同步，遊戲留著，另外備份", (vault(p), CALLS, "sync" in ev, os.path.exists(p.kept_file), len(unsure(p))),
          ({"A": "a0", "B": "b0"}, [], False, True, 1))


def bad_sync(*a, **k):
    raise RuntimeError("同步壞了")


p, ev = run_stop(R.Stopped(), sync=bad_sync)
check("同步出錯：已存回，照樣留著", (vault(p), CALLS, os.path.exists(p.kept_file), ev[-1]), ({"A": "a1", "B": "b0"}, [], True, "stopped"))
p, ev = run_stop(R.Stopped(), keep=None)
check("沒有用 keep 的腳本：行為不變（關遊戲、不存回、不多備份）", (ev, vault(p), CALLS, unsure(p)), (["release0", "stopped"], {"A": "a0", "B": "b0"}, ["kill"], []))

# ---------- 換帳號前的保護：還沒存回的存檔，沒講就停；明講 overwrite 也要備份並核對過才准覆蓋 ----------
for save_current in (True, False):
    for st in ("A", ""):
        p = fresh()
        open(p.state, "w").write(st)
        p.switch("B", save_current=save_current, if_changed="overwrite")
        check(f"存檔對不上任何帳號（記錄「{st}」、save_current={save_current}）：先備份再換", (unsure(p), p.files[p.data10], vault(p)), (["a1"], "b0", {"A": "a0", "B": "b0"}))
    for st, data in (("A", "a0"), ("", "a0"), ("B", "a0")):
        p = fresh()
        open(p.state, "w").write(st)
        p.files[p.data10] = data
        p.switch("B", save_current=save_current, if_changed="overwrite")
        check(f"存檔和帳號資料夾一樣（記錄「{st}」）：不用備份，照常換", (unsure(p), p.files[p.data10]), ([], "b0"))
    for bad in ("fail", "corrupt"):
        p = fresh()
        HOOK["bad_cp"] = bad
        try:
            p.switch("B", save_current=save_current, if_changed="overwrite")
            r = "換了"
        except RuntimeError:
            r = "擋下"
        check(f"備份{'失敗' if bad == 'fail' else '的雜湊不符'}：不覆蓋遊戲裡的存檔", (r, p.files[p.data10], "launch" in CALLS), ("擋下", "a1", False))
p = fresh()
p.files[p.data10] = ""
p.switch("B", if_changed="overwrite")
check("剛重裝、沒有存檔：照常換", (p.files[p.data10], unsure(p)), ("b0", []))
p = fresh()
p.keep_open("A", p.proc)
p.files[p.data10] = "整理過"
rec = json.load(open(p.kept_file))
json.dump(dict(rec, t=0), open(p.kept_file, "w"))
p.resume("A") or p.switch("A", if_changed="overwrite")
check("留著的遊戲整理過、超過 3 小時才換：整理後的存檔有備份", unsure(p), ["整理過"])

for acc in "AB":
    p = fresh()
    p.keep_open("A", p.proc)
    p.files[p.data10] = "整理過"
    try:
        p.switch(acc)
        r = "換了"
    except M.PhoneSaveChanged as e:
        r = e.can_keep
    check(f"留著的遊戲整理過、換成 {acc}（沒講怎麼辦＝停）：不覆蓋、不關遊戲、留著的紀錄還在", (r, p.files[p.data10], CALLS, os.path.exists(p.kept_file)), (acc == "A", "整理過", [], True))

# ---------- 待同步：這台是舊的就完全不碰；連打每場存回 ----------


def run_rounds(rounds, exc=None, pending=(), keep=lambda: True, saves=True, during=None, sync_ok=lambda n: True):
    """play：每場遊戲存檔變成 a1、a2…，每場後 checkpoint；最後丟 exc 或正常結束。"""
    p = fresh()
    p.files[p.data10] = "a0"
    PENDING.extend(pending)
    before, ev = dict(p.files), []

    def sync(ph, a, backup=True, **k):
        """和真的一樣：成功就清掉待同步，失敗不丟例外、留著待同步。"""
        n = sum("sync" in x for x in ev) + 1
        ev.append(("sync:" if backup else "sync（不備份）:") + ph.files[ph.v(a)])
        if sync_ok(n):
            PENDING[:] = [x for x in PENDING if not (x["account"] == a and x["from"] == ph.host)]

    def play(dev, rec):
        CALLS.clear()
        for i in range(1, rounds + 1):
            p.files[p.data10] = f"a{i}"
            if during:
                during(p, i)
            if saves:
                rec["checkpoint"]()
                ev.append(f"第{i}場後")
        p.files[p.data10] = "a9"
        if exc:
            raise exc
        return rounds
    try:
        R.run_one_account(types.SimpleNamespace(name="iphone8"), {"path": "A"}, p, True, release=lambda r, ok: ev.append(f"release{int(ok)}"), play=play,
                          on_ok=lambda r, x: ev.append("ok"), on_fail=lambda r, e: ev.append("fail") or "fatal", log=lambda m: None, stopped=lambda: False,
                          sync=sync, expected=(), boot_wait_s=0, keep=keep)
    except R._Done as d:
        ev.append(d.verdict)
    return p, ev, before


for exc in (None, R.Stopped()):
    p, ev, before = run_rounds(1, exc, pending=[{"account": "A", "from": "iphonexs", "to": "iphone8"}])
    check("另一台的新存檔還沒同步過來：遊戲、存檔、記錄都不碰", (ev, p.files == before, CALLS, os.path.exists(p.state)), (["release0", "fail", "fatal"], True, [], True))
p, ev, _ = run_rounds(1, pending=[{"account": "B", "from": "iphonexs", "to": "iphone8"}, {"account": "A", "from": "iphone8", "to": "iphonexs"}])
check("別的帳號、或「這台→另一台」的待同步：照常打", ev, ["sync:a1", "第1場後", "ok", "sync:a9", "release1", "ok"])
p, ev, _ = run_rounds(3)
check("連打 3 場：只備份一次舊檔（a0），最後存回最新的", ([v for k, v in p.files.items() if "存回前" in k], vault(p), ev), (["a0"], {"A": "a9", "B": "b0"},
       ["sync:a1", "第1場後", "sync（不備份）:a2", "第2場後", "sync（不備份）:a3", "第3場後", "ok", "sync:a9", "release1", "ok"]))
check("每場都同步完才開下一場，最後沒有待同步", PENDING, [])
p, ev, _ = run_rounds(3, sync_ok=lambda n: n != 2)
check("第 2 場後同步失敗：不開下一場；收尾再試一次成功，遊戲留著", (ev, vault(p)["A"], PENDING, CALLS, os.path.exists(p.kept_file)),
      (["sync:a1", "第1場後", "sync（不備份）:a2", "sync:a2", "release0", "fail", "fatal"], "a2", [], [], True))
p, ev, _ = run_rounds(3, sync_ok=lambda n: n < 2)
check("第 2 場後一直同步不了：不開下一場，待同步留著，遊戲留著", (vault(p)["A"], PENDING, "第2場後" in ev, CALLS, os.path.exists(p.kept_file)),
      ("a2", [{"account": "A", "from": "iphone8", "to": "iphonexs"}], False, [], True))
for exc, kp in ((RuntimeError("房間等太久"), True), (R.Stopped(), False)):
    p, ev, _ = run_rounds(3, exc, keep=lambda: kp)
    check(f"打完 3 場後{exc or '在房間被停止'}：前 3 場已存回並同步，最後的存檔另外備份，關遊戲",
          (vault(p)["A"], [x[-2:] for x in ev if "sync" in x][:3], unsure(p), CALLS, os.path.exists(p.kept_file)), ("a3", ["a1", "a2", "a3"], ["a9"], ["kill"], False))
p, ev, _ = run_rounds(3, R.Stopped())
check("打完 3 場後在選單被停止：存回並同步最新的、留著", (vault(p)["A"], [x for x in ev if "sync" in x][-1], CALLS, os.path.exists(p.kept_file)), ("a9", "sync:a9", [], True))
p, ev, _ = run_rounds(3, during=lambda p, i: mss(p) if i == 2 else None)
check("打完第 1 場存回後被換成 B：B 沒有蓋進 A、同步的是第 1 場的 A、不關遊戲、記失敗",
      (vault(p), {x[-2:] for x in ev if "sync" in x}, CALLS, unsure(p), ev[-1]), ({"A": "a1", "B": "b0"}, {"a1"}, [], ["b0"], "fatal"))


def noisy(p, i):
    if i == 2:
        k = [0]

        def s():
            k[0] += 1
            p.files[p.data10] = f"z{k[0]}"
        HOOK["sleep"] = s


p, ev, _ = run_rounds(3, during=noisy)
check("第 2 場後一直存不了：不開下一場、遊戲不關、第 1 場已同步", (vault(p)["A"], CALLS, {x[-2:] for x in ev if "sync" in x}, "第2場後" in ev, os.path.exists(p.kept_file)), ("a1", [], {"a1"}, False, True))

p, ev, _ = run_rounds(1, during=lambda p, i: noisy(p, 2))
check("一次都沒存成：不可以記待同步（不然舊檔會同步到另一台）", (vault(p)["A"], PENDING), ("a0", []))
p, ev, _ = run_rounds(1, during=lambda p, i: mss(p))
check("存回前被換成 B：不可以記待同步", (vault(p), PENDING), ({"A": "a0", "B": "b0"}, []))

# 兩個方向都待同步：不能自動挑一邊蓋過去
COPIED = []
PENDING[:] = [{"account": "A", "from": "iphone8", "to": "iphonexs"}, {"account": "A", "from": "iphonexs", "to": "iphone8"},
              {"account": "B", "from": "iphone8", "to": "iphonexs"}]
P0, M.Phone = M.Phone, type("D", (), {"__init__": lambda s, h: setattr(s, "host", h), "reachable": lambda s: True,
                                      "copy_account_to": lambda s, o, a: COPIED.append((a, s.host, o.host))})
sys.modules["devlock"], _dl = types.SimpleNamespace(account_owner=lambda a: None), sys.modules.get("devlock")
MSG = []
n = M.sync_pending(log_fn=MSG.append)
M.Phone = P0
if _dl:
    sys.modules["devlock"] = _dl
else:
    sys.modules.pop("devlock")
check("兩個方向都待同步：兩筆都不複製、都留著、日誌寫明；其他帳號照常同步",
      (n, COPIED, [(x["account"], x["from"]) for x in PENDING], len(MSG)), (1, [("B", "iphone8", "iphonexs")], [("A", "iphone8"), ("A", "iphonexs")], 1))
PENDING.clear()

# 真正的 sync_after_saveback：成功就刪掉自己記的待同步，失敗就留著
for ok in (True, False):
    PENDING[:] = []
    p = fresh()
    p.mark_pending("A")
    PENDING.append({"account": "B", "from": "iphone8", "to": "iphonexs"})
    P0, M.Phone, M.push_status = M.Phone, type("D", (), {"__init__": lambda s, h: setattr(s, "host", h), "reachable": lambda s: ok}), lambda *a, **k: None
    p.copy_account_to = lambda dst, a, backup=True: None
    M.sync_after_saveback(p, "A", log_fn=lambda m: None)
    M.Phone = P0
    check(f"同步{'成功：只刪掉這個帳號的待同步' if ok else '失敗：待同步還在，而且不重複'}", sorted(x["account"] for x in PENDING), ["B"] if ok else ["A", "B"])
PENDING.clear()

# ---------- 留著、沿用 ----------
p = fresh()
p.save_live("A", p.proc)
proc = p.proc
check("留得住", p.keep_open("A", p.proc), True)
check("同一個帳號：沿用，只叫到前景，不關、不換檔", (p.resume("A"), CALLS, p.proc == proc, p.files[p.data10]), (True, ["launch"], True, "a1"))
check("沿用過的紀錄不能再用一次（中途當掉就走正常換帳號）", p.resume("A"), False)
p.keep_open("A", p.proc)
CALLS.clear()
p.switch("B")
check("換別的帳號：紀錄刪掉，照原本的流程，什麼都不存回", (CALLS, vault(p), p.files[p.data10], os.path.exists(p.kept_file)),
      (["kill", "launch"], {"A": "a1", "B": "b0"}, "b0", False))


def rewrite(p, **kw):
    k = json.load(open(p.kept_file))
    json.dump(dict(k, **kw), open(p.kept_file, "w"))


for name, change in (("遊戲被關掉過又開", lambda p: setattr(p, "proc", "99 Mon Nov 30 09:00:00 2026")),
                     ("遊戲沒在跑", lambda p: setattr(p, "proc", "")),
                     ("帳號記錄變了（別的程式換過）", lambda p: open(p.state, "w").write("B")),
                     ("帳號資料夾被別台同步了新存檔", lambda p: p.files.update({p.v("A"): "a9"})),
                     ("帳號資料夾不見了", lambda p: p.files.pop(p.v("A"))),
                     ("另一台打過、還沒同步過來", lambda p: PENDING.append({"account": "A", "from": "iphonexs", "to": "iphone8"})),
                     ("留太久", lambda p: rewrite(p, t=time.time() - M.Phone.KEPT_MAX_S - 1)),
                     ("紀錄檔壞掉", lambda p: open(p.kept_file, "w").write("壞掉")),
                     ("紀錄檔格式不對", lambda p: open(p.kept_file, "w").write("[]")),
                     ("紀錄檔少欄位", lambda p: open(p.kept_file, "w").write('{"account": "A"}'))):
    p = fresh()
    p.keep_open("A", p.proc)
    change(p)
    before = dict(p.files)
    check(f"{name}：不沿用、不動任何檔案", (p.resume("A"), p.files == before, CALLS), (False, True, []))
    p.switch("B", if_changed="overwrite")
    check(f"{name}：照常能換別的帳號", (p.files[p.data10], os.path.exists(p.kept_file)), ("b0", False))
p = fresh()
p.keep_open("A", p.proc)
check("不是這個帳號：不沿用，紀錄還在", (p.resume("B"), os.path.exists(p.kept_file)), (False, True))
p.files[p.v("A")] = p.files[p.data10] = "a1"
PENDING.append({"account": "A", "from": "iphone8", "to": "iphonexs"})
p.keep_open("A", p.proc)
check("待同步是「這台→另一台」：這台的是新的，可以沿用", p.resume("A"), True)

p8 = fresh()
p8.keep_open("A", p8.proc)
p7 = Phone("iphonexs")
p7.switch("B")
check("另一台換別的帳號：不影響這台的紀錄", os.path.exists(p8.kept_file), True)
p7.switch("A")
check("另一台要用同一個帳號：這台不能再沿用", (os.path.exists(p8.kept_file), p8.resume("A")), (False, False))
p = fresh()
p.keep_open("A", p.proc)
p.saveback("A")
check("正常存回後（會關遊戲）：留著的紀錄清掉", os.path.exists(p.kept_file), False)
p = fresh()
p.proc = ""
check("遊戲沒在跑就留不住（照舊處理）", p.keep_open("A", p.proc), False)
p = fresh()
open(p.state, "w").write("B")
check("程序和換進來時不同就留不住", fresh().keep_open("A", "88 x"), False)
p = fresh()
open(p.state, "w").write("B")
check("記錄的帳號不同就留不住", p.keep_open("A", p.proc), False)
one = lambda out: M.Phone.game_proc(type("X", (), {"sh": lambda s, c: out})())
check("程序比對：剛好一個才算", (one(" 12  Mon Nov  2 08:39:49 2026   /a/monsterstrikeTW\n"), one("1 a\n2 b\n"), one("")),
      ("12 Mon Nov 2 08:39:49 2026 /a/monsterstrikeTW", "", ""))

# ---------- 真正的 copy_account_to：用假的 ssh 在本機資料夾執行（h8、h7 各一個資料夾） ----------
import subprocess  # noqa: E402
BIN, REAL = os.path.join(TMP, "bin"), M.ACCOUNTS
os.makedirs(BIN, exist_ok=True)
with open(os.path.join(BIN, "ssh"), "w") as fh:
    # 每台的絕對路徑都換到自己的資料夾；CUT=1 時來源只傳前 1000 位元組，而且回報成功
    fh.write(f"""#!/bin/sh
host=$1; shift
cmd=$(printf '%s' "$1" | sed "s#/var/mobile#{TMP}/$host#g")
case "$cmd" in cat\\ *) if [ "$CUT" = 1 ]; then sh -c "$cmd" | head -c 1000; exit 0; fi;; esac
exec sh -c "$cmd"
""")
os.chmod(os.path.join(BIN, "ssh"), 0o755)
_path = os.environ["PATH"]
os.environ["PATH"] = BIN + ":" + _path
where = lambda h: os.path.join(TMP, h, REAL[len("/var/mobile/"):], "X", "data10.bin")
new, old = os.urandom(50000), os.urandom(40000)
for cut in ("", "1"):
    for h, d in (("iphone8", new), ("iphonexs", old)):
        os.makedirs(os.path.dirname(where(h)), exist_ok=True)
        open(where(h), "wb").write(d)
    os.environ["CUT"] = cut
    a8, a7 = P0("iphone8"), P0("iphonexs")
    a8.log = lambda m: None
    try:
        a8.copy_account_to(a7, "X")
        r = "成功"
    except RuntimeError:
        r = "失敗"
    got = open(where("iphonexs"), "rb").read()
    check("同步傳到一半就斷：報失敗，另一台的原檔不變" if cut else "正常同步：另一台換成新檔，沒有留下暫存檔",
          (r, got == (old if cut else new), os.path.exists(where("iphonexs") + ".sync")), ("失敗" if cut else "成功", True, False))
os.environ["PATH"] = _path
os.environ.pop("CUT", None)

print(f"\n{'全部通過' if not FAILS else '失敗 ' + str(len(FAILS)) + ' 項：' + '、'.join(FAILS)}")
sys.exit(1 if FAILS else 0)
