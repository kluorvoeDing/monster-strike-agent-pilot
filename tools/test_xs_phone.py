"""
iPhone XS、iPhone 8（find_data10：遊戲容器照 bundle 動態找）和退役手機的安全測試（2026-12-16 審查；2026-12-22 遊戲 33.2.0 更新後
iPhone 8 的容器也換了 UUID，寫死的路徑失效，兩台改用同一套，(a)(b)(c) 兩台都跑）。不連手機：
假的手機用暫存資料夾當 /var/mobile/Containers/Data/Application 和帳號資料夾，cp／mv／sha256sum 在本機真的執行。

  (a) 找容器失敗／沒有／不只一個 → NoGameContainer，不拿設定裡的舊路徑充數；下次用到再找
  (b) switch 時找不到容器 → PhoneSaveChanged（指揮艙判成 unchecked），不關遊戲、不寫存檔、帳號記錄不刪（走 runner 也一樣）
  (c) 遊戲中途更新換了容器（舊容器還在）→ 重新找、用新的；重新找失敗 → 停
  (d) sync_pending.json 裡退役手機的待同步 → 提醒、不擋、不連那台，檔案不動
  (e) grab 截圖解碼：顏色正確；資料不完整丟錯
  (f) 建 Phone 物件、import msctl 都不連手機；預設手機（iPhone 8）的 GAME_DATA10 也是現在找到的；退役的 iPhone 7 照舊用設定裡的路徑

  python3 tools/test_xs_phone.py
"""
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix="ms_xs_phone_")
os.environ["MS_LOCK_DIR"] = os.path.join(TMP, "locks")          # 一定要在 import 專案模組之前：不碰正式的鎖、截圖
os.environ["MS_SHOTS_DIR"] = os.path.join(TMP, "shots")
os.makedirs(os.environ["MS_LOCK_DIR"])
MSCTL_DIR = os.environ.get("MS_MSCTL_DIR") or os.path.join(os.path.dirname(os.path.dirname(ROOT)), "msctl")
sys.path[:0] = [os.path.join(ROOT, "tools"), ROOT, MSCTL_DIR]
import no_phone  # noqa: E402
no_phone.install()
import msctl as M  # noqa: E402
import devlock  # noqa: E402

assert os.path.dirname(os.path.abspath(M.__file__)) == os.path.abspath(MSCTL_DIR), M.__file__
assert devlock.LOCK_DIR == os.environ["MS_LOCK_DIR"], devlock.LOCK_DIR
assert set(M.PHONES) == {"iphone8", "iphonexs"} and os.environ.get("MS_HOST", "iphone8") == "iphone8", M.PHONES   # 這支要測真的設定，不關掉 find_data10
REAL_PENDING = M.SYNC_PENDING
M.LOG = os.path.join(TMP, "msctl.log")
M.SYNC_PENDING = os.path.join(TMP, "sync_pending.json")           # 正式的 sync_pending.json 絕不碰
M.HERE = TMP                                                       # 帳號記錄、kept／left 都放暫存資料夾

A, B = "1 羈絆主力/A03 (415504484)", "1 羈絆主力/A28 (010160767)"
APP = "/var/mobile/Containers/Data/Application/"
FAILS = []


TAG = ""


def check(name, got, want=True):
    name = TAG + name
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


def raises(fn):
    try:
        fn()
    except Exception as e:
        return e
    return None


class XS(M.Phone):
    """假的手機（預設 XS）：find_data10 的查詢由 self.found 決定（字串＝ssh 的輸出、例外＝ssh 失敗）；其他指令把手機路徑換成暫存資料夾在本機跑。"""
    def __init__(self, host="iphonexs"):
        super().__init__(host)
        self.box = tempfile.mkdtemp(dir=TMP)
        self.app = os.path.join(self.box, "Application") + "/"
        M.ACCOUNTS, M.BACKUP, M.UNSURE = (os.path.join(self.box, d) for d in ("彈珠帳號 20241003", "彈珠切換備份", "彈珠未確認存檔"))
        for a in (A, B):
            put(os.path.join(M.ACCOUNTS, a, "data10.bin"), f"{a} 存好的")
        self.found, self.lookups, self.cmds, self.logs, self.open = RuntimeError("ssh 斷線"), 0, [], [], True

    def log(self, msg): self.logs.append(msg)
    def reachable(self): return False
    def local(self, remote): return remote.replace(APP, self.app)

    def sh(self, cmd, check=True):
        if "mobile_container_manager.metadata.plist" in cmd:
            self.lookups += 1
            self.cmds.append("LOOKUP")
            if isinstance(self.found, Exception):
                raise self.found
            return self.found
        self.cmds.append(cmd)
        if cmd.startswith("ps -A -o pid= -o lstart= -o comm="):          # game_proc()
            return "700 Tue Dec 15 07:00:00 2026 /x/monsterstrikeTW.app/monsterstrikeTW\n" if self.open else ""
        if cmd == M.PS_GONE_CMD:
            return "    1 Ss   /sbin/launchd\n  500 Ss   -sh\n" + ("  700 S    /x/monsterstrikeTW.app/monsterstrikeTW\n" if self.open else "") + "__me=500 rc=0\n"
        r = subprocess.run(["/bin/bash", "-c", self.local(cmd)], capture_output=True, text=True)
        if check and r.returncode:
            raise RuntimeError(f"{cmd}\n{r.stderr}")
        return r.stdout

    def kill_game(self):
        self.cmds.append("KILL")
        self.open = False

    def launch_game(self):
        self.cmds.append("LAUNCH")
        self.open = True

    def container(self, uuid, text):
        put(os.path.join(self.app, uuid, "Documents", "data10.bin"), text)
        return os.path.join(self.app, uuid, "Documents", "data10.bin")


def writes(p):
    return [c for c in p.cmds if c in ("KILL", "LAUNCH") or any(w in c for w in ("cp -p", "mv ", "rm -f", "mkdir"))]


import ms.core.runner as R  # noqa: E402
import web_console as W  # noqa: E402


def kind_of(e, dev):
    """runner 怎麼寫日誌、指揮艙怎麼判：照真的流程走一次，回 phone_save_stop 的 kind。"""
    R.END_NOTES.clear()
    lines = [f"[12:00:00] ===== 測試開始，帳號 {A} ====="]
    R.note_untouched(dev, e, lambda m: lines.append(f"[12:00:01] {m}"))
    lines.append(f"[12:00:02] {R.end_line('測試結束')}")
    marks = W.end_notes(lines[-1])
    stops = [W.phone_save_stop(d, n, lines) for d, n in marks if W.PHONE_SAVE_KEY in n]
    return stops[0]["kind"] if len(stops) == 1 else stops


def container_cases(HOST):
    """(a)(b)(c)：兩台都照同一套 fail-closed。"""
    # ---------- (a) 找容器失敗：不充數、下次再找 ----------
    CONF = M.PHONES[HOST]["data10"]
    p = XS(HOST)
    for name, found in (("ssh 失敗", RuntimeError("ssh 斷線")), ("沒有容器", ""), ("兩個容器", "AAA 1\nBBB 1\n"),
                        ("兩個容器、只有舊的有 data10（不可以挑它）", "OLD 1\nNEW 0\n"), ("一個容器、沒有 data10", "NEW 0\n")):
        p.found, before = found, p.lookups
        e = raises(lambda: p.data10)
        check(f"(a) {name}：丟 NoGameContainer", type(e).__name__, "NoGameContainer")
        check(f"(a) {name}：訊息寫找不到遊戲容器、不換帳號，沒有句號（指揮艙用句號切）", ("找不到遊戲容器" in str(e) and "不換帳號" in str(e), "。" in str(e)), (True, False))
        check(f"(a) {name}：沒有拿設定裡的舊路徑充數", p._data10, None)
        check(f"(a) {name}：has_data10 也丟例外（不是「沒有存檔」）", type(raises(p.has_data10)).__name__, "NoGameContainer")
        check(f"(a) {name}：每次用到都重找", p.lookups - before, 2)
    p.found = "AAA/ 1\n"
    check("(a) 恢復後：找到唯一的容器", p.data10, APP + "AAA/Documents/data10.bin")
    n = p.lookups
    _ = p.data10, p.data10
    check("(a) 找到之後記下來，不再每次 ssh", p.lookups, n)
    check("(a) 設定裡的路徑不是現在找到的（只是參考）", CONF != p.data10, True)

    # ---------- (b) switch 時找不到容器：PhoneSaveChanged（unchecked），什麼都不動 ----------

    for mode in ("stop", "keep", "overwrite"):
        p = XS(HOST)
        put(p.state, A)
        p.container("OLD", f"{B} 存好的")              # 設定裡那種舊容器還在：以前會被當成遊戲存檔讀寫
        e = raises(lambda: p.switch(B, if_changed=mode))
        check(f"(b) {mode}：丟 PhoneSaveChanged", type(e).__name__, "PhoneSaveChanged")
        check(f"(b) {mode}：untouched（runner 不關遊戲、不刪帳號記錄）", getattr(e, "untouched", False), True)
        check(f"(b) {mode}：短原因是「查不出手機上的存檔有沒有變動」", e.short.startswith(f"{B} 查不出手機上的存檔有沒有變動："), True)
        check(f"(b) {mode}：指揮艙判成 unchecked", kind_of(e, HOST), "unchecked")
        check(f"(b) {mode}：只找了容器，沒有關遊戲、沒有寫檔", (p.cmds, writes(p)), (["LOOKUP"], []))
        check(f"(b) {mode}：帳號記錄還在、沒變", get(p.state), A)
        check(f"(b) {mode}：舊容器的存檔沒被動", get(os.path.join(p.app, "OLD", "Documents", "data10.bin")), f"{B} 存好的")

    # 先存回留著的遊戲（saved_first，遊戲已經關了）之後 current_account 讀不到：重新打開遊戲再停，kept 紀錄、帳號記錄都還在
    p = XS(HOST)
    p.found = "NEW 1\n"
    p.container("NEW", f"{A} 存好的")
    put(p.state, A)
    put(p.kept_file, json.dumps({"account": A}))
    p._phone_save_changed = lambda acc, keep=False: (_ for _ in ()).throw(M.PhoneSaveChanged("有變動", can_keep=True, short=f"{acc} 在上次存回後有變動"))
    p._save_kept_first = lambda acc, refused: (p.kill_game(), False)[1]       # 先存回成功（會關遊戲），重新核對沒問題
    p.current_account = lambda: (_ for _ in ()).throw(RuntimeError("ssh 斷線"))
    e = raises(lambda: p.switch(B, if_changed="stop"))
    check("(b) saved_first 後讀不到存檔：PhoneSaveChanged、unchecked", (type(e).__name__, kind_of(e, HOST) if e else None), ("PhoneSaveChanged", "unchecked"))
    check("(b) saved_first 後讀不到存檔：關掉的遊戲重新打開，沒有寫檔", ([c for c in p.cmds if c in ("KILL", "LAUNCH")], [c for c in writes(p) if c not in ("KILL", "LAUNCH")]),
          (["KILL", "LAUNCH"], []))
    check("(b) saved_first 後讀不到存檔：kept 紀錄、帳號記錄都還在", (os.path.exists(p.kept_file), get(p.state)), (True, A))

    # 走 runner：找不到容器 → fatal，不 kill、帳號記錄不刪
    p = XS(HOST)
    put(p.state, A)
    LOGS = []
    rec = {"path": B}
    try:
        R.run_one_account(types.SimpleNamespace(name=HOST), rec, p, False, release=lambda r, ok: None,
                          play=lambda d, r: (_ for _ in ()).throw(AssertionError("不該開打")), on_ok=lambda r, res: True,
                          on_fail=lambda r, e: "fail", log=LOGS.append, stopped=lambda: False, sync=lambda *a, **k: None,
                          expected=None, boot_wait_s=0)
        verdict = "沒有結束"
    except R._Done as d:
        verdict = d.verdict
    check("(b) runner：找不到容器 → fatal、untouched", (verdict, rec.get("untouched")), ("fatal", True))
    check("(b) runner：沒有關遊戲、沒有寫檔，帳號記錄還在", (writes(p), get(p.state)), ([], A))

    # 讀得到容器、讀存檔時斷線（overwrite 不檢查，save_current 的 current_account 讀不到）：一樣停，不關遊戲
    p = XS(HOST)
    put(p.state, A)
    p.found = "NEW 1\n"
    p.container("NEW", f"{A} 存好的")
    real_sha = p.sha
    p.sha = lambda path: (_ for _ in ()).throw(RuntimeError("ssh 斷線")) if path == p.data10 else real_sha(path)
    e = raises(lambda: p.switch(B, if_changed="overwrite"))
    check("(b) overwrite＋讀存檔斷線：PhoneSaveChanged、unchecked", (type(e).__name__, kind_of(e, HOST) if e else None), ("PhoneSaveChanged", "unchecked"))
    check("(b) overwrite＋讀存檔斷線：沒有關遊戲、沒有寫檔，帳號記錄還在", (writes(p), get(p.state)), ([], A))

    # ---------- (c) 遊戲中途更新換了容器 ----------
    p = XS(HOST)
    put(p.state, A)
    old = p.container("OLD", f"{A} 存好的")
    new = p.container("NEW", f"{A} 存好的")
    p.found = "OLD 1\n"
    check("(c) 一開始找到 OLD", p.data10, APP + "OLD/Documents/data10.bin")
    p.found = "NEW 1\n"                                   # 更新後換了 UUID；舊容器的檔案還在（test -f 會過）
    check("(c) recheck：改用 NEW", p.recheck_data10(), APP + "NEW/Documents/data10.bin")
    check("(c) recheck：日誌寫容器換了", any("遊戲容器換了" in x for x in p.logs), True)
    p.found = "OLD 1\n"
    r = p.switch(B, if_changed="overwrite")             # switch 開頭重新找：寫進現在找到的容器，不是之前記下的
    check("(c) switch 重新找、寫進現在的容器（OLD）", (r, get(old), get(new), get(p.state)), (False, f"{B} 存好的", f"{A} 存好的", B))
    p.found = ""
    e = raises(p.recheck_data10)
    check("(c) 重新找失敗：丟 NoGameContainer、清掉記下的路徑", (type(e).__name__, p._data10), ("NoGameContainer", None))
    n = len(p.cmds)
    e = raises(lambda: p.saveback(B))
    check("(c) saveback 找不到容器：不關遊戲、不存回", (type(e).__name__, [c for c in p.cmds[n:] if c != "LOOKUP"]), ("NoGameContainer", []))
    p.found = "NEW 1\n"
    check("(c) 之後恢復：照樣找得到", p.data10, APP + "NEW/Documents/data10.bin")

    # 沿用留著的遊戲（resume）：之後 save_live 才第一次讀存檔，所以沿用前就要確認容器；找不到就不沿用，kept 紀錄留著
    p = XS(HOST)
    put(p.state, A)
    p.container("NEW", f"{A} 存好的")
    proc = "700 Tue Dec 15 07:00:00 2026 /x/monsterstrikeTW.app/monsterstrikeTW"
    put(p.kept_file, json.dumps({"account": A, "proc": proc, "t": __import__("time").time(),
                                 "base": p.sha(os.path.join(M.ACCOUNTS, A, "data10.bin")), "host": HOST}))
    p.found = RuntimeError("ssh 斷線")
    check("(c) resume 找不到容器：不沿用、不開遊戲、kept 紀錄留著", (p.resume(A), "LAUNCH" in p.cmds, os.path.exists(p.kept_file)), (False, False, True))
    p.found = "NEW 1\n"
    check("(c) resume 找得到容器：照常沿用", (p.resume(A), p.data10), (True, APP + "NEW/Documents/data10.bin"))


for _h in ("iphonexs", "iphone8"):
    TAG = f"{_h} "
    container_cases(_h)
TAG = ""

# ---------- (d) 退役手機的待同步 ----------
RETIRED = [{"account": B, "from": "iphone8", "to": "iphone7"}]
with open(M.SYNC_PENDING, "w", encoding="utf-8") as f:
    json.dump(RETIRED, f, ensure_ascii=False, indent=1)


def raw_bytes():
    with open(M.SYNC_PENDING, "rb") as f:
        return f.read()


before = raw_bytes()
M.Phone.reachable = lambda self: (_ for _ in ()).throw(AssertionError("不該連手機"))
p8 = M.Phone("iphone8")
p8.log = lambda m: None
check("(d) _pending_load 看不到退役手機的（box_care 的「待同步是空的」會過）", M._pending_load(), [])
check("(d) stale_here／unsynced 不擋", (p8.stale_here(B), p8.unsynced(B), XS().stale_here(B)), (False, False, False))
SLOG = []
check("(d) sync_pending 補了 0 個", M.sync_pending(log_fn=SLOG.append), 0)
check("(d) sync_pending 沒有試著連手機、沒有失敗", ([x for x in SLOG if "補同步失敗" in x], no_phone.HITS), ([], []))
check("(d) 檔案一個位元組都沒變", raw_bytes(), before)
with open(M.LOG, encoding="utf-8") as f:
    text = f.read()
check("(d) 提醒一行（帳號、退役手機），同一支程式只寫一次", (text.count("退役手機 iphone7"), f"退役手機 iphone7 的 {B}" in text), (1, True))
p8.mark_pending(A)                                  # 別的帳號：新增待同步，退役的那筆照樣留著
check("(d) mark_pending：新增 A 的待同步，退役的留著", sorted((x["account"], x["to"]) for x in M._pending_raw()), sorted([(A, "iphonexs"), (B, "iphone7")]))
p8.mark_pending(B)                                  # 同一個帳號：以前會順手刪掉 B → iphone7；現在不自動清
check("(d) mark_pending 同一個帳號：退役的不會被順手刪掉", RETIRED[0] in M._pending_raw(), True)
pend = M._pending_load()                            # rename_accounts 的寫法：讀出來改帳號名稱再寫回
M._pending_save(pend)
check("(d) 讀出來再寫回（rename_accounts 的寫法）：退役的還在", RETIRED[0] in M._pending_raw(), True)
with open(M.SYNC_PENDING, "w", encoding="utf-8") as f:
    json.dump([{"account": A, "from": "iphone7", "to": "iphone8"}], f, ensure_ascii=False, indent=1)
before = raw_bytes()
check("(d) from 是退役手機（最新存檔在那台）：iPhone 8 照樣當成舊的、擋著", (p8.stale_here(A), [x["from"] for x in M._pending_load()]), (True, ["iphone7"]))
SLOG = []
check("(d) from 是退役手機：sync_pending 不連那台、不失敗、留著", (M.sync_pending(log_fn=SLOG.append), [x for x in SLOG if "補同步失敗" in x], no_phone.HITS, raw_bytes() == before),
      (0, [], [], True))
check("(d) 測試沒碰正式的 sync_pending.json", os.path.abspath(M.SYNC_PENDING) != os.path.abspath(REAL_PENDING), True)

# ---------- (e) grab 截圖解碼 ----------
PIX = [0xF800, 0x07E0, 0x001F, 0xFFFF, 0x0000, 0x8410]          # 紅、綠、藍、白、黑、灰
WANT = [(248, 0, 0), (0, 252, 0), (0, 0, 248), (248, 252, 248), (0, 0, 0), (128, 128, 128)]
buf = b"MSG1" + struct.pack("<II", 3, 2) + b"\0" * 8 + struct.pack("<6H", *PIX)
rgb = M.decode_grab(buf)
check("(e) 解碼：形狀 (高, 寬, 3)", (rgb.shape, str(rgb.dtype)), ((2, 3, 3), "uint8"))
check("(e) 解碼：顏色正確", [tuple(int(v) for v in rgb[i // 3, i % 3]) for i in range(6)], WANT)
for name, bad in (("少一個位元組", buf[:-1]), ("只有開頭", buf[:20]), ("開頭不對", b"MSG2" + buf[4:]),
                  ("比開頭還短", buf[:10]), ("寬是 0", b"MSG1" + struct.pack("<II", 0, 2) + b"\0" * 8)):
    check(f"(e) {name}：丟 ValueError", type(raises(lambda: M.decode_grab(bad))).__name__, "ValueError")
real_run = subprocess.run
try:
    xs = M.Phone("iphonexs")
    subprocess.run = lambda *a, **k: types.SimpleNamespace(stdout=buf[:-2], returncode=0)
    e = raises(lambda: xs.shot(os.path.join(TMP, "shots", "bad.png")))
    check("(e) shot：資料不完整 → RuntimeError「截圖失敗」，不存圖", (type(e).__name__, "截圖失敗" in str(e), os.path.exists(os.path.join(TMP, "shots", "bad.png"))),
          ("RuntimeError", True, False))
    subprocess.run = lambda *a, **k: types.SimpleNamespace(stdout=buf, returncode=0)
    png = xs.shot(os.path.join(TMP, "shots", "ok.png"))
finally:
    subprocess.run = real_run
from PIL import Image  # noqa: E402
check("(e) shot：存出來的 png 顏色正確", [Image.open(png).convert("RGB").getpixel((i % 3, i // 3)) for i in range(6)], WANT)

# ---------- (f) 建物件不連手機；預設手機、退役手機 ----------
class NoSsh(M.Phone):
    calls = []

    def sh(self, cmd, check=True):
        NoSsh.calls.append(cmd)
        raise AssertionError("這裡不該連手機")


for h, pts, grab in (("iphone8", (375, 667), False), ("iphonexs", (375, 812), True)):
    p = NoSsh(h)
    check(f"(f) {h}：點的單位、截圖方式", (p.points, p.grab_shot), (pts, grab))
    check(f"(f) {h}：建物件時不找容器，也不把設定裡的路徑當成現在的", (p._data10, p._find_data10), (None, True))
check("(f) 退役的 iPhone 7：還能開，data10 是設定裡的路徑、recheck 也不連手機",
      (NoSsh("iphone7").data10, NoSsh("iphone7").recheck_data10()), (M.RETIRED_PHONES["iphone7"]["data10"],) * 2)
check("(f) import msctl、建 Phone 物件都不連手機", (NoSsh.calls, no_phone.HITS), ([], []))
OLD8 = "AF5138BB-49A3-4058-92ED-EC8E1DF4E67C"            # 12/16 遊戲更新前 iPhone 8 的容器，已經不存在
M.DEFAULT.sh = lambda cmd, check=True: (_ for _ in ()).throw(RuntimeError("ssh 斷線"))
check("(f) 預設手機（iPhone 8）查不到容器：GAME_DATA10 丟 NoGameContainer，不給舊路徑", type(raises(lambda: M.GAME_DATA10)).__name__, "NoGameContainer")
check("(f) 預設手機查不到容器：msctl.py current／saveback 都停", [type(raises(lambda c=c: M.main([c]))).__name__ for c in ("current", "saveback")], ["NoGameContainer"] * 2)
M.DEFAULT.sh = lambda cmd, check=True: "B4F0FA1C-513D-43E0-8B4E-4F7A4523D6EB 1\n"
check("(f) 預設手機查得到：GAME_DATA10 是現在的容器，不是更新前的", (M.GAME_DATA10, OLD8 in M.GAME_DATA10),
      (APP + "B4F0FA1C-513D-43E0-8B4E-4F7A4523D6EB/Documents/data10.bin", False))
check("(f) 現役手機的設定裡沒有更新前的舊容器", [h for h, x in M.PHONES.items() if OLD8 in x["data10"]], [])

shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{'全部通過' if not FAILS else f'失敗 {len(FAILS)} 項：' + '、'.join(FAILS)}")
sys.exit(1 if FAILS else 0)
