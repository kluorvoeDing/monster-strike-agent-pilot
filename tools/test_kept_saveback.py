"""
遊戲留著不關（連線／keep_open）之後，遊戲自己改了存檔：下次換帳號時，只有「同一個遊戲程序（pid＋啟動時間都一樣）、同一個帳號」
才先存回那個帳號再換（2026-12-15 使用者同意的例外）；其他情況照舊停（PhoneSaveChanged，原因一字不差、手機什麼都不動）。
不連手機：假的手機用暫存資料夾當檔案系統，cp／mv／sha256sum 在本機真的執行；ps 的輸出由測試給，解析用 msctl 真的函式。

  python3 tools/test_kept_saveback.py
  MS_MSCTL_DIR=<另一份 msctl 資料夾> python3 tools/test_kept_saveback.py     # 變異測試用
"""
import json
import os
import subprocess
import sys
import shutil
import tempfile
import threading
import time
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix="ms_kept_saveback_")
os.environ["MS_LOCK_DIR"] = os.path.join(TMP, "locks")          # 一定要在 import 專案模組之前：不碰正式的鎖、截圖
os.environ["MS_SHOTS_DIR"] = os.path.join(TMP, "shots")
os.makedirs(os.environ["MS_LOCK_DIR"])
MSCTL_DIR = os.environ.get("MS_MSCTL_DIR") or os.path.join(os.path.dirname(os.path.dirname(ROOT)), "msctl")
sys.path[:0] = [os.path.join(ROOT, "tools"), ROOT, MSCTL_DIR]
import no_phone  # noqa: E402
no_phone.install()
import msctl as M  # noqa: E402
# 2026-12-16 iPhone XS 取代 iPhone 7：msctl.PHONES 只有現役的 iphone8、iphonexs（iphone7 在 RETIRED_PHONES），下面的篩選只是保險；
# 兩台的 find_data10 都關掉（用到 data10 才不會真的 ssh 去找遊戲容器；2026-12-22 起 iPhone 8 也是動態找；測試不連手機）
M.PHONES = {_h: dict(_p, find_data10=False) for _h, _p in M.PHONES.items() if _h in ("iphone8", "iphonexs")}
M.DEFAULT.data10 = M.PHONES[M.HOST]["data10"]      # import msctl 時就建好的那台（預設 iPhone 8），上面改 PHONES 影響不到它
import devlock  # noqa: E402

assert os.path.dirname(os.path.abspath(M.__file__)) == os.path.abspath(MSCTL_DIR), M.__file__
assert devlock.LOCK_DIR == os.environ["MS_LOCK_DIR"], devlock.LOCK_DIR
M.LOG = os.path.join(TMP, "msctl.log")
M.SYNC_PENDING = os.path.join(TMP, "sync_pending.json")           # 正式的 sync_pending.json 絕不碰
M.HERE = TMP
M.sync_after_saveback = lambda *a, **k: CMDS.append("sync")
M.push_status = M.sync_pending = lambda *a, **k: None
time.sleep = lambda s: None
REAL_OWNER = devlock.account_owner

A, B = "1 羈絆主力/A03 (415504484)", "1 羈絆主力/A28 (010160767)"
GAME = "/var/containers/Bundle/Application/2DFF3D78/monsterstrikeTW.app/monsterstrikeTW"
FAILS, CMDS, LOGS = [], [], []


def check(name, got, want=True):
    ok = got == want
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f" -> {got!r}，應該是 {want!r}"))
    if not ok:
        FAILS.append(name)


def put(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def get(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def ps_text(rows, tail="__me=500 rc=0"):
    """PS_PROC_CMD 的輸出：rows 是遊戲那幾行（pid stat 啟動時間 comm）。"""
    return ("    1 Ss   Thu Dec 10 08:00:00 2026 /sbin/launchd\n  500 Ss   Tue Dec 15 07:00:00 2026 -sh\n"
            + "".join(r + "\n" for r in rows) + "  501 R    Tue Dec 15 07:00:00 2026 ps\n" + tail + "\n")


class Phone(M.Phone):
    def __init__(self, host="iphone8"):
        super().__init__(host)
        self.box = tempfile.mkdtemp(dir=TMP)
        M.ACCOUNTS, M.BACKUP, M.UNSURE = (os.path.join(self.box, d) for d in ("彈珠帳號 20241003", "彈珠切換備份", "彈珠未確認存檔"))
        self.data10 = os.path.join(self.box, "game", "data10.bin")
        self.state, self.kept_file = os.path.join(self.box, "state.txt"), os.path.join(self.box, f"kept_{host}.json")
        for a in (A, B):
            put(self.folder(a), f"{a} 存好的")
        put(self.data10, f"{B} 存好的")
        self.open, self.pid, self.start = True, 59264, "Fri Dec 11 09:17:34 2026"
        self.ps_hook = None              # ps 輸出換成別的（測試各種 ps 情況）
        self.broken = ""                 # 指令裡有這段字就當成斷線

    def folder(self, a): return os.path.join(M.ACCOUNTS, a, "data10.bin")
    def log(self, msg): LOGS.append(msg)
    def reachable(self): return False

    def row(self):
        return f"{self.pid:5d} S    {self.start} {GAME}"

    def sh(self, cmd, check=True):
        if self.broken and self.broken in cmd:
            raise RuntimeError("ssh 斷線")
        CMDS.append(cmd)
        if cmd == M.PS_PROC_CMD:
            out = ps_text([self.row()] if self.open else [])
            return self.ps_hook(out) if self.ps_hook else out
        if cmd == M.PS_GONE_CMD:
            return "    1 Ss   /sbin/launchd\n  500 Ss   -sh\n" + (f"{self.pid} S    {GAME}\n" if self.open else "") + "__me=500 rc=0\n"
        if cmd.startswith("ps -A -o pid= -o lstart= -o comm="):          # game_proc()：ps … | grep '/monsterstrikeTW$' || true
            return f"{self.pid} {self.start} {GAME}\n" if self.open else ""
        r = subprocess.run(["/bin/bash", "-c", cmd], capture_output=True, text=True)
        if check and r.returncode:
            raise RuntimeError(f"{cmd}\n{r.stderr}")
        return r.stdout

    def kill_game(self):
        CMDS.append("KILL")
        self.open = False

    def launch_game(self):
        CMDS.append("LAUNCH")
        if not self.open:
            self.pid += 1
            self.start = time.strftime(M.LSTART_FMT, time.localtime(time.time() + self.pid))   # 每次重開都是新的啟動時間
            self.open = True


def writes():
    """會改手機的動作：關／開遊戲、cp、mv、rm、mkdir、同步。"""
    return [c for c in CMDS if c in ("KILL", "LAUNCH", "sync") or any(w in c for w in ("cp -p", "mv ", "rm -f", "mkdir"))]


def pending():
    return sorted((x["account"], x["from"], x["to"]) for x in M._pending_load())


def kept_phone(drift=True, synced=True):
    """連線打完 A：開著存回、遊戲留著不關（kept），之後遊戲自己又改了存檔（drift）。synced＝存回後已同步到另一台。"""
    M._pending_save([])
    devlock.account_owner = REAL_OWNER
    p = Phone()
    p.switch(A)
    proc = p.game_proc()
    put(p.data10, "打完")
    assert p.save_live(A, proc) is True
    assert p.keep_open(A, proc) is True
    if synced:
        M._pending_save([])
    if drift:
        put(p.data10, "放著幾小時遊戲自己改的")
    CMDS.clear()
    LOGS.clear()
    return p


def snap(p):
    return (get(p.data10), get(p.folder(A)), get(p.folder(B)), os.path.exists(p.state) and get(p.state),
            os.path.exists(p.kept_file), pending(), sorted(os.listdir(M.BACKUP)) if os.path.isdir(M.BACKUP) else [])


def baseline(target=B):
    """一樣的情況但沒有 kept 紀錄（＝改之前的行為）：停下來的 short。"""
    p = kept_phone()
    os.remove(p.kept_file)
    try:
        p.switch(target)
    except M.PhoneSaveChanged as e:
        return e.short
    return "沒有停"


def stopped(name, mut, target=B, why=None):
    """kept_phone() 之後做 mut(p)：應該照舊停——丟 PhoneSaveChanged、short 和同樣情況沒有 kept 紀錄時（改之前）一字不差、手機什麼都沒動。"""
    b = kept_phone()
    mut(b)
    if os.path.exists(b.kept_file):
        os.remove(b.kept_file)
    try:
        b.switch(target)
        want_short = "沒有停"
    except M.PhoneSaveChanged as e:
        want_short = e.short
    p = kept_phone()
    mut(p)
    LOGS.clear()
    before = snap(p)
    CMDS.clear()
    try:
        p.switch(target)
        r = "換了"
    except M.PhoneSaveChanged as e:
        r = e.short
    check(f"{name}：停", r, want_short)
    check(f"{name}：沒有關遊戲、cp、mv、同步，存檔／帳號資料夾／記錄／kept／待同步／備份都沒動", (writes(), snap(p) == before), ([], True))
    check(f"{name}：沒有寫「先存回再換」", any("先存回再換" in x for x in LOGS), False)
    if why:                              # 停在對的那一關（不是後面別的地方剛好出錯）
        check(f"{name}：日誌寫原因（{why}）", any("不自動存回" in x and why in x for x in LOGS), True)


SHORT_B = baseline(B)
SHORT_A = baseline(A)
check("（前提）沒有 kept 紀錄時本來就會停", (SHORT_B.startswith(A), SHORT_A.startswith(A)), (True, True))

# ---------- 同一個程序、同一個帳號：先存回再換 ----------
p = kept_phone()
k = json.load(open(p.kept_file, encoding="utf-8"))
check("keep_open 記下這台、pid、啟動時間（換進 A 時重開過遊戲）", (k.get("host"), k.get("pid"), k.get("start")), ("iphone8", str(p.pid), M._lstart(p.start)))
r = p.switch(B)
check("換 B：沒有停，換好了", (r, get(p.data10), get(p.state)), (False, f"{B} 存好的", B))
check("A 的帳號資料夾是遊戲自己改過的那一份（先存回了）", get(p.folder(A)), "放著幾小時遊戲自己改的")
check("存回前有備份 A 原本存好的", "打完" in [get(os.path.join(M.BACKUP, f)) for f in os.listdir(M.BACKUP) if "存回前" in f and "A03" in f], True)
check("A 記成「這台 → 另一台」待同步", pending(), [(A, "iphone8", "iphonexs")])
check("kept 紀錄刪掉了", os.path.exists(p.kept_file), False)
check("日誌有一行說明", [x for x in LOGS if "遊戲沒關過、同一個帳號" in x], [f"遊戲沒關過、同一個帳號（{A}），先存回再換：{B}"])
i_kill = CMDS.index("KILL")
i_save = next(i for i, c in enumerate(CMDS) if "存回前" in c)
check("先關遊戲才存回", i_kill < i_save, True)

p = kept_phone()
r = p.switch(A)
check("同一個帳號超過 3 小時（沒沿用）：一樣先存回，再換進同一個帳號", (r, get(p.folder(A)), get(p.data10), pending()),
      (False, "放著幾小時遊戲自己改的", "放著幾小時遊戲自己改的", [(A, "iphone8", "iphonexs")]))

p = kept_phone(synced=False)
check("（前提）存回後還沒同步到另一台：只有「這台 → 另一台」", pending(), [(A, "iphone8", "iphonexs")])
r = p.switch(B)
check("只有「這台 → 另一台」待同步不會擋：先存回再換", (r, get(p.folder(A)), pending()), (False, "放著幾小時遊戲自己改的", [(A, "iphone8", "iphonexs")]))


# ---------- 帳號鎖 ----------
def held(acc):
    return devlock._path("acc", acc) in devlock.held_by_me()


p = kept_phone()
assert devlock.lock_account(A, "測試：這次 switch 自己拿的", "iphone8")
r = p.switch(A)
check("要換的就是 kept 的帳號、鎖是這次 switch 自己拿的：照樣先存回，鎖還拿著（不放掉）", (r, get(p.folder(A)), held(A)), (False, "放著幾小時遊戲自己改的", True))
devlock.unlock_account(A)
p = kept_phone()
r = p.switch(A)
check("要換的就是 kept 的帳號、沒有人拿著鎖（指令列）：先存回，結束後鎖沒有留著", (r, get(p.folder(A)), held(A)), (False, "放著幾小時遊戲自己改的", False))

p = kept_phone()
seen = []
real_saveback = p.saveback
p.saveback = lambda acc: seen.append((acc, held(acc), held(B))) or real_saveback(acc)
r = p.switch(B)
check("存回 A 的時候拿著 A 的鎖；換完 A 的鎖放掉了", (r, seen, held(A)), (False, [(A, True, False)], False))

p = kept_phone(drift=False)
r = p.switch(B)
check("遊戲沒改過存檔：照常換，不另外存回", (r, get(p.data10), [x for x in LOGS if "先存回" in x]), (False, f"{B} 存好的", []))

# ---------- 遊戲程序 ----------


def _m1(p):
    p.start = "Fri Dec 11 10:00:00 2026"


stopped("pid 一樣但啟動時間不同（pid 被重用）", _m1, why='啟動時間不同')


def _m2(p):
    p.pid = 61000


stopped("pid 不同", _m2, why='pid 不同')


def _m3(p):
    p.open = False


stopped("遊戲程序不見了", _m3, why='遊戲已經不在了')


def _m4(p):
    p.ps_hook = lambda out: out.replace(p.row(), p.row() + "\n61000 S    Tue Dec 15 07:30:00 2026 " + GAME)


stopped("遊戲程序有兩個", _m4, why='遊戲程序有 2 個')


def _m5(p):
    p.ps_hook = lambda out: out.replace("rc=0", "rc=1")


stopped("ps 失敗（rc 不是 0）", _m5, why='程序清單讀不出來')


def _m6(p):
    p.ps_hook = lambda out: out.replace("__me=500 rc=0\n", "")


stopped("ps 輸出被切斷（沒有最後一行）", _m6, why='程序清單讀不出來')


def _m7(p):
    p.ps_hook = lambda out: out.replace("  500 Ss", "  777 Ss")


stopped("ps 清單裡沒有自己的 shell", _m7, why='程序清單讀不出來')


def _m8(p):
    p.ps_hook = lambda out: ""


stopped("ps 沒有輸出", _m8, why='程序清單讀不出來')


def _m9(p):
    p.ps_hook = lambda out: out.replace(p.row(), f"{p.pid} S    {GAME}")


stopped("ps 不支援 lstart（少了啟動時間那一欄）", _m9, why='欄位不齊')


def _m10(p):
    p.ps_hook = lambda out: out.replace(p.row(), f"{p.pid} {p.start} {GAME}")


stopped("少了 stat 那一欄", _m10, why='欄位不齊')


def _m11(p):
    p.ps_hook = lambda out: out.replace(p.row(), f"{p.pid} S    11 Dec 2026 09:17:34 xx {GAME}")


stopped("啟動時間格式看不懂", _m11, why='啟動時間看不懂')


def _m12(p):
    p.ps_hook = lambda out: out.replace(p.row(), f"{p.pid} Z    {p.start} ({M.EXE})")


stopped("只剩殭屍（已經結束）", _m12, why='遊戲已經不在了')


def _m13(p):
    p.broken = "lstart"


stopped("查 ps 時斷線", _m13, why='ssh 斷線')

# ---------- kept 紀錄、身分 ----------


def _m14(p):
    os.remove(p.kept_file)


stopped("沒有 kept 紀錄", _m14)
check("沒有 kept 紀錄：不另外寫「不自動存回」", [x for x in LOGS if "不自動存回" in x], [])


def edit_kept(p, **kw):
    k = json.load(open(p.kept_file, encoding="utf-8"))
    for key, v in kw.items():
        if v is None:
            k.pop(key, None)
        else:
            k[key] = v
    with open(p.kept_file, "w", encoding="utf-8") as f:
        json.dump(k, f, ensure_ascii=False)




def _m15(p):
    edit_kept(p, host=None)


stopped("kept 紀錄是舊格式（沒有記哪一台）", _m15, why='不是這台寫的')


def _m16(p):
    edit_kept(p, host="iphonexs")


stopped("kept 紀錄是別台寫的", _m16, why='不是這台寫的')


def _m17(p):
    edit_kept(p, pid=None, start=None)


stopped("kept 紀錄沒有 pid＋啟動時間（keep_open 時嚴格的 ps 查不到）", _m17, why='紀錄沒有遊戲程序的 pid')


def _m18(p):
    edit_kept(p, start="2026-12-11 10:00:00")


stopped("kept 紀錄的啟動時間和 proc 對不起來", _m18, why='啟動時間不同')


def _m19(p):
    put(p.kept_file, "{壞掉")


stopped("kept 紀錄讀不懂", _m19, why='紀錄讀不懂')


def _m20(p):
    edit_kept(p, account=B)


stopped("kept 紀錄的帳號和帳號記錄不同", _m20, why='帳號記錄已經不是這個帳號')


def _m21(p):
    put(p.state, B)


stopped("帳號記錄已經換成別的帳號", _m21, why='帳號記錄已經不是這個帳號')


def _m22(p):
    os.remove(p.state)


stopped("沒有帳號記錄（身分不確定）", _m22, why='帳號記錄已經不是這個帳號')

# ---------- 待同步、帳號資料夾、帳號鎖 ----------
p = kept_phone()
M._pending_save([{"account": A, "from": "iphonexs", "to": "iphone8"}])
before = snap(p)
CMDS.clear()
try:
    p.switch(A)
    r = "換了"
except M.PhoneSaveChanged as e:
    r = ("stale" if e.stale else "") + ("both" if e.both else "")
check("要換的帳號在這台是舊的：開頭就照舊停（stale）", (r, writes(), snap(p) == before), ("stale", [], True))


def _m23(p):
    M._pending_save([{"account": A, "from": "iphonexs", "to": "iphone8"}])


stopped("kept 的帳號在這台是舊的（另一台 → 這台待同步）", _m23, why='這台的是舊存檔')


def _m24(p):
    M._pending_save([{"account": A, "from": "iphonexs", "to": "iphone8"}, {"account": A, "from": "iphone8", "to": "iphonexs"}])


stopped("kept 的帳號兩向都待同步", _m24, why='兩台都有還沒同步的進度')
check("兩向待同步：日誌寫原因", any("兩台都有還沒同步的進度" in x for x in LOGS), True)


def _m25(p):
    put(p.folder(A), "另一台同步過來的新存檔")


stopped("帳號資料夾在留著之後換過（另一台同步過來、待同步已清掉）", _m25, why='帳號資料夾在遊戲留著之後換過')


def _m26(p):
    later = time.strftime("%Y%m%d-%H%M%S", time.localtime(time.time() + 3600))
    put(os.path.join(M.BACKUP, f"{later}_同步前_{A.replace('/', '_')}.bin"), "x")


stopped("這台最後一次存回之後，另一台同步過這個帳號過來", _m26, why='另一台同步過這個帳號過來')


def _other_thread(p):
    """同一支程式的另一台（例如 iPhone XS 的執行緒）已經拿著 A、正要換進 A。"""
    if not held(A):
        t = threading.Thread(target=lambda: devlock.lock_account(A, "測試：iPhone XS 執行緒", "iphonexs"))
        t.start()
        t.join()


stopped("同一支程式的另一個執行緒拿著 A 的鎖", _other_thread, why="同一支程式的另一台正在用這個帳號")
check("同一支程式的另一個執行緒拿著 A：鎖還是它的（沒有被放掉）", held(A), True)
devlock.unlock_account(A)

HOLDER = subprocess.Popen([sys.executable, "-c", "import sys; sys.path.insert(0, sys.argv[1]); import devlock; "
                           "print(devlock.lock_account(sys.argv[2], '測試：別的腳本', 'iphonexs'), flush=True); sys.stdin.read()",
                           MSCTL_DIR, A], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=dict(os.environ))
check("（前提）別的程式拿到 A 的鎖", HOLDER.stdout.readline().strip(), "True")
stopped("別的程式（另一支腳本）拿著 A 的鎖", lambda p: None, why="拿不到這個帳號的鎖")
check("別的程式拿著 A：這支沒有拿到 A 的鎖", held(A), False)
HOLDER.stdin.close()
HOLDER.wait(timeout=30)


def _care(p):
    devlock.care_mark("iphone8", {"account": B, "proc": "x", "base": "x", "t": "測試"})     # 標記是別的帳號：A 的鎖照樣拿得到


stopped("這台有整理標記（box_care 沒收尾、標記是別的帳號）", _care, why="整理標記")
devlock.care_clear("iphone8")
devlock.account_owner = REAL_OWNER
p = kept_phone()
p.broken = "find . -name data10.bin"
before = snap(p)
CMDS.clear()
try:
    p.switch(B)
    r = "換了"
except M.PhoneSaveChanged as e:
    r = "停"
check("核對時斷線：照舊停、不存回", (r, writes(), snap(p) == before), ("停", [], True))

# ---------- 只有 if_changed="stop" ----------
p = kept_phone()
r = p.switch(A, if_changed="keep")
check("if_changed=keep：照舊沿用手機上的存檔，不先存回", (r, get(p.folder(A)), [x for x in LOGS if "先存回再換" in x]), (True, "打完", []))
p = kept_phone()
before = snap(p)
CMDS.clear()
try:
    p.switch(B, if_changed="keep")
    r = "換了"
except M.PhoneSaveChanged as e:
    r = e.short
check("if_changed=keep 要沿用 B、手機上是 kept 的 A：照舊停（不可以改成先存回 A 再換 B）",
      (r.startswith(B) and "不能沿用" in r, writes(), snap(p) == before, [x for x in LOGS if "先存回" in x]), (True, [], True, []))

# ---------- 存回失敗：停、不換 ----------
for where, what in (("存回前", "備份／複製時失敗"), ("sha256sum '" , "核對時失敗")):
    p = kept_phone()
    if where == "存回前":
        p.broken = "存回前"
    else:
        real_sha = p.sha
        n = {"x": 0}

        def sha(path, p=p, real_sha=real_sha, n=n):
            if path == p.folder(A) and n["x"] > 0 and "KILL" in CMDS:
                raise RuntimeError("ssh 斷線")
            n["x"] += 1
            return real_sha(path)
        p.sha = sha
    CMDS.clear()
    try:
        p.switch(B)
        r = "換了"
    except M.PhoneSaveChanged as e:
        r = ("停" if e.short.startswith(A) and "先存回時失敗" in e.short else e.short)
    check(f"存回{what}：停（PhoneSaveChanged）", r, "停")
    check(f"存回{what}：沒有換成 B、帳號記錄還是 A、原本開著的遊戲重新打開",
          (get(p.data10), get(p.state), "LAUNCH" in CMDS, get(p.folder(B))), ("放著幾小時遊戲自己改的", A, True, f"{B} 存好的"))
    check(f"存回{what}：日誌寫不換帳號", any("失敗，不換帳號" in x for x in LOGS), True)

# ---------- 解析函式（phone_ps_probe.py 用的就是這幾個） ----------
good = ps_text([f"59264 S    Fri Dec 11 09:17:34 2026 {GAME}"])
check("解析：pid＋啟動時間", M.game_procs_in_ps(good), [("59264", "2026-12-11 09:17:34")])
check("解析：同一份輸出 game_in_ps 也看得懂（stat 在第二欄）", M.game_in_ps(good), True)
check("解析：日期是個位數（兩個空白）", M.game_procs_in_ps(ps_text([f"59264 S    Tue Dec  1 09:17:34 2026 {GAME}"])), [("59264", "2026-12-01 09:17:34")])
check("解析：別的程式名字像遊戲不算", M.game_procs_in_ps(ps_text(["  70 S    Fri Dec 11 09:17:34 2026 /x/monsterstrikeTW.app/PlugIns/Widget"])), [])
check("same_game_proc：一樣", M.same_game_proc(good, "59264", "2026-12-11 09:17:34"), "")
check("same_game_proc：沒有記下", M.same_game_proc(good, "", "") != "", True)
check("proc_record：game_proc 的字串", M.proc_record(f"59264 Fri Dec 11 09:17:34 2026 {GAME}"), ("59264", "2026-12-11 09:17:34"))
check("proc_record：看不懂（測試用的假程序）", (M.proc_record("1 x"), M.proc_record(""), M.proc_record(None)), ((), (), ()))
q = Phone()
q.ps_hook = lambda out: out.replace(q.row(), f"{q.pid} S    {GAME}")
put(q.state, A)
q.drop_kept()
check("keep_open：嚴格的 ps 查不到啟動時間，照樣留著，只是沒有 pid＋啟動時間",
      (q.keep_open(A, q.game_proc()), "pid" in json.load(open(q.kept_file, encoding="utf-8"))), (True, False))

# ---------- 跑過 account_runner（連線的收尾和下一次換帳號） ----------
import account_runner as R  # noqa: E402
R.orb_ledger = types.SimpleNamespace(begin=lambda *a: None, end=lambda *a: None, script_name=lambda: "t")


class Dev:
    can_switch, cheap_look, settle, last_png, guard_app = True, True, 0.0, "", False

    def __init__(self, phone):
        self.m, self.name = phone, "iphone8"

    def look(self): return []
    def keep(self, tag): return ""
    def close(self): pass


M._pending_save([])
p = Phone()
RUNLOG = []


def run(acc, play):
    q = [{"path": acc}]
    R.run_small_accounts(Dev(p), claim=lambda: q.pop(0) if q else None, release=lambda *a: None, play=play,
                         on_ok=lambda *a: None, on_fail=lambda r, e: "fatal", log=RUNLOG.append, stopped=lambda: False,
                         stop_all=lambda: None, boot_wait_s=0, keep=lambda: True, once=True, sync=lambda *a, **k: None)


def win(d, rec):
    put(p.data10, f"{rec['path']} 打完")
    return 1


run(A, win)
check("（runner）打完 A：開著存回、遊戲留著", (get(p.folder(A)), os.path.exists(p.kept_file), p.open), (f"{A} 打完", True, True))
put(p.data10, "放著幾小時遊戲自己改的")
M._pending_save([])
run(B, win)
check("（runner）下一次換 B：先存回 A 再換，B 打完", (get(p.folder(A)), get(p.folder(B)), [x for x in RUNLOG if "停止" in x]),
      ("放著幾小時遊戲自己改的", f"{B} 打完", []))
check("（runner）A 記成待同步", (A, "iphone8", "iphonexs") in pending(), True)

# ---------- 拿鎖前後 kept 紀錄換了帳號 ----------
p = kept_phone()
edit_kept(p, account=B, base=p.sha(p.folder(B)))        # 拿鎖之後才讀到的紀錄：B，而且 B 的每一項都對得上
put(p.state, B)
p._kept_account = lambda: A                              # 拿鎖之前讀到的是 A（拿的是 A 的鎖）
before = (get(p.folder(A)), get(p.folder(B)))
CMDS.clear()
try:
    p.switch(A)
    r = "換了"
except M.PhoneSaveChanged:
    r = "停"
check("拿鎖之前是 A、之後 kept 變成 B：停，不把遊戲裡的存檔存到任何一個帳號", (r, (get(p.folder(A)), get(p.folder(B))) == before, writes()), ("停", True, []))
check("拿鎖前後 kept 換了：日誌寫原因", any("剛剛換過" in x for x in LOGS), True)

# ---------- 真的覆蓋前再看一次「這台是舊的」 ----------
p = kept_phone()
real_kill = p.kill_game


def kill_and_sync():          # 關遊戲的這段時間，別的執行緒在另一台存回了 B（記成 iphonexs → iphone8）
    real_kill()
    M._pending_save([{"account": B, "from": "iphonexs", "to": "iphone8"}])


p.kill_game = kill_and_sync
CMDS.clear()
try:
    p.switch(B)
    r = "換了"
except M.PhoneSaveChanged as e:
    r = "stale" if e.stale else e.short
check("先存回 A 之後、覆蓋前 B 變成「這台是舊的」：停（stale），B 沒有換上去，遊戲重新打開",
      (r, get(p.data10), get(p.state), "LAUNCH" in CMDS), ("stale", "放著幾小時遊戲自己改的", A, True))
p = kept_phone(drift=False)
p.kill_game = lambda: (setattr(p, "open", False), M._pending_save([{"account": B, "from": "iphonexs", "to": "iphone8"}]))
try:
    p.switch(B)
    r = "換了"
except M.PhoneSaveChanged as e:
    r = "stale" if e.stale else e.short
check("一般換帳號：關遊戲之後才變成「這台是舊的」也停", (r, get(p.data10)), ("stale", "打完"))

check("沒有碰到真的手機", no_phone.HITS, [])
shutil.rmtree(TMP, ignore_errors=True)      # 暫存資料夾（假手機、鎖、待同步）清掉
print(f"\n{'全部通過' if not FAILS else '失敗 ' + str(len(FAILS)) + ' 項：' + '、'.join(FAILS)}")
sys.exit(1 if FAILS else 0)
