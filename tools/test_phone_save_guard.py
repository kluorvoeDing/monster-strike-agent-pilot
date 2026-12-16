"""
手機上的存檔在上次存回後有變動（使用者手動換了隊伍）時，msctl.switch 與 farm_event 不可以覆蓋（2026-12-13 23:40 A28 事故）。
其他會換帳號的腳本、結束行、參數防呆在 test_phone_save_guard_all.py。
不連手機：假的手機用暫存資料夾當檔案系統，msctl 的指令（cp／mv／find／sha256sum）在本機真的執行；關遊戲、開遊戲只記錄。

  python3 tools/test_phone_save_guard.py
"""
import json
import os
import subprocess
import sys
import tempfile
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix="ms_guard_")
os.environ["MS_LOCK_DIR"] = os.path.join(TMP, "locks")
os.environ["MS_SHOTS_DIR"] = os.path.join(TMP, "shots")
os.environ.pop("MS_DECLINE_RESUME", None)
sys.path[:0] = [os.path.join(ROOT, "tools"), ROOT, os.path.join(os.path.dirname(os.path.dirname(ROOT)), "msctl")]
import no_phone  # noqa: E402
no_phone.install()
import msctl as M  # noqa: E402
import account_runner as R  # noqa: E402
import event_screens as E  # noqa: E402
import farm_event as FE  # noqa: E402
from ms.battle import loop as BL  # noqa: E402

M.LOG = os.path.join(TMP, "msctl.log")
M.SYNC_PENDING = os.path.join(TMP, "sync_pending.json")
M.HERE = TMP                     # Phone() 的 state／kept／left 都不會指到正式檔
M.sync_after_saveback = lambda phone, path, **kw: CMDS.append("sync")
M.push_status = M.sync_pending = lambda *a, **k: None
R.orb_ledger = types.SimpleNamespace(begin=lambda *a: None, end=lambda *a: None, script_name=lambda: "t")
LOGS, CMDS, FAILS = [], [], []
FE.log = LOGS.append
FE.LEDGER, FE.STATUS = os.path.join(TMP, "ledger.json"), os.path.join(TMP, "status.json")
FE.STOPFILE, FE.PAUSEFILE, FE.BOARD_DIR = os.path.join(TMP, "stop"), os.path.join(TMP, "pause"), os.path.join(TMP, "boards")
FE.ACCOUNTS_JSON = os.path.join(TMP, "accounts.json")
R.time.sleep = lambda s: None
A, B = "1 羈絆主力/A01 (418615927)", "1 羈絆主力/A28 (010160767)"
with open(FE.ACCOUNTS_JSON, "w", encoding="utf-8") as fh:
    json.dump({A: {"name": "A01"}, B: {"name": "A28"}}, fh)


def check(name, got, want=True):
    ok = got == want
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f" -> {got}，應該是 {want}"))
    if not ok:
        FAILS.append(name)


class Phone(M.Phone):
    def __init__(self, host="iphone8"):
        super().__init__(host)
        self.box = tempfile.mkdtemp(dir=TMP)
        M.ACCOUNTS, M.BACKUP, M.UNSURE = (os.path.join(self.box, d) for d in ("彈珠帳號 20241003", "彈珠切換備份", "彈珠未確認存檔"))
        self.data10 = os.path.join(self.box, "game", "data10.bin")
        self.state, self.kept_file = os.path.join(self.box, "state.txt"), os.path.join(self.box, f"kept_{host}.json")
        os.makedirs(os.path.dirname(self.data10))
        for a in (A, B):
            os.makedirs(os.path.join(M.ACCOUNTS, a))
            put(self.folder(a), f"{a} 舊")
        put(self.data10, f"{B} 舊")
        self.broken, self.open = "", False        # open＝遊戲有沒有開著

    def folder(self, a):
        return os.path.join(M.ACCOUNTS, a, "data10.bin")

    def sh(self, cmd, check=True):
        if self.broken and self.broken in cmd:
            raise RuntimeError("ssh 斷線")
        CMDS.append(cmd)
        r = subprocess.run(["/bin/bash", "-c", cmd], capture_output=True, text=True)
        if check and r.returncode:
            raise RuntimeError(f"{cmd}\n{r.stderr}")
        return r.stdout

    def log(self, msg): pass
    def _game_gone(self): return not self.open

    def kill_game(self):
        CMDS.append("KILL")
        self.open = False

    def launch_game(self):
        CMDS.append("LAUNCH")
        self.open = True


def put(path, text):
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def get(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def writes():
    """會改手機的動作：關／開遊戲、cp、mv、rm、mkdir。"""
    return [c for c in CMDS if c in ("KILL", "LAUNCH", "sync") or any(w in c for w in ("cp -p", "mv ", "rm -f", "mkdir"))]


def after_saveback(acc=A):
    """腳本打完 acc、存回（23:30:26 的狀態）。"""
    M._pending_save([])
    p = Phone()
    p.switch(acc)
    put(p.data10, "腳本打完")
    p.saveback(acc)
    CMDS.clear()
    LOGS.clear()
    return p


def snap(p):
    return (get(p.data10), get(p.folder(A)), get(p.folder(B)), os.path.exists(p.state) and get(p.state), os.path.exists(p.kept_file))


def switch(p, acc, **kw):
    try:
        return p.switch(acc, **kw)
    except M.PhoneSaveChanged as e:
        return "可沿用" if e.can_keep else "停"


# ---------- msctl.switch ----------
p = after_saveback()
put(p.data10, "使用者換了隊伍")
put(p.kept_file, "{}")
before = snap(p)
check("事故重現：同帳號、存回後存檔有變動 -> 丟例外", switch(p, A, if_changed="stop"), "可沿用")
check("事故重現：沒有 cp／mv／kill／launch，存檔、帳號資料夾、帳號記錄、kept 都沒動", (writes(), snap(p) == before), ([], True))
check("再來一次照樣停", (switch(p, A, if_changed="stop"), writes(), snap(p) == before), ("可沿用", [], True))
for bad in ("sha256sum", "find ", "test -f"):
    p.broken = bad
    check(f"查到一半斷線（{bad.strip()}）：也停、什麼都不動", (switch(p, A, if_changed="stop"), switch(p, A, if_changed="keep"), writes(), snap(p) == before), ("停", "停", [], True))
p.broken = ""
check("沒帶參數＝停", (switch(p, A), writes(), snap(p) == before), ("可沿用", [], True))
for bad in ("", None, "yes"):
    try:
        p.switch(A, if_changed=bad)
        got = "換了"
    except ValueError:
        got = "拒絕"
    check(f"if_changed={bad!r}：不接受、什麼都不動", (got, writes(), snap(p) == before), ("拒絕", [], True))
check("明講 overwrite：備份後覆蓋", (switch(p, A, if_changed="overwrite"), get(p.data10), [get(os.path.join(M.UNSURE, f)) for f in os.listdir(M.UNSURE)]),
      (False, "腳本打完", ["使用者換了隊伍"]))

for opt in ("stop", "keep"):
    p = after_saveback()
    check(f"雜湊相同（{opt}）：照常換、開遊戲，沒有多備份", (switch(p, A, if_changed=opt), get(p.data10), CMDS[-1], os.path.exists(M.UNSURE)), (False, "腳本打完", "LAUNCH", False))

p = after_saveback()
put(p.data10, "使用者換了隊伍")
before = snap(p)
try:
    p.switch(B)
    e = None
except M.PhoneSaveChanged as x:
    e = x
check("換不同帳號：也停、不能沿用，什麼都不動", (e is not None and e.can_keep, writes(), snap(p) == before), (False, [], True))
check("　訊息講清楚手機上是誰、有變動、這次要換誰；short 一行含兩個帳號；怎麼處理", (all(k in str(e) for k in (A, B, "有變動", "還沒有存回")), e.short == f"{A} 在上次存回後有變動，這次要換的是 {B}",
      all(k in e.hint for k in (A, "沿用手機存檔", f'switch "{B}" --overwrite'))), (True, True, True))
for what, data in (("離開紀錄", "打輸留下的"), ("別的帳號資料夾", f"{B} 舊"), ("這個帳號的舊版", f"{A} 舊"), ("別的帳號的舊版", "第三個帳號的舊版")):
    p = after_saveback()
    put(p.data10, data)
    p._write_left(A, p.sha(p.data10) if what == "離開紀錄" else "別的雜湊")
    put(os.path.join(M.BACKUP, "20261201-000000_同步前_2 羈絆養成_B43 (815908177).bin"), "第三個帳號的舊版")
    check(f"換不同帳號、手機上和{what}一樣：有存著，照常換", (switch(p, B), get(p.data10), get(p.state)), (False, f"{B} 舊", B))
p = after_saveback()
p.sh = lambda cmd, check=True: (_ for _ in ()).throw(RuntimeError("iphone8 指令失敗：x\nkex_exchange: closed\n"))
try:
    p.switch(B)
except M.PhoneSaveChanged as x:
    check("ssh 錯誤有換行：short 還是一行", ("\n" in x.short, B in x.short and "查不出" in x.short), (False, True))
p = after_saveback()
put(p.data10, "使用者換了隊伍")
before = snap(p)
check("換不同帳號（keep）：不能確定是這個帳號，停、不動", (switch(p, B, if_changed="keep"), writes(), snap(p) == before), ("停", [], True))
p = after_saveback()
put(p.data10, "使用者換了隊伍")
os.remove(p.state)
before = snap(p)
check("帳號記錄不明、沒有離開紀錄、哪裡都對不上（stop）：停、不動", (switch(p, A, if_changed="stop"), switch(p, B, if_changed="stop"), writes(), snap(p) == before), ("可沿用", "可沿用", [], True))
for what, data in (("這個帳號的舊版", f"{A} 舊"), ("別的帳號的舊版", "別的帳號舊版"), ("別的帳號資料夾", f"{B} 舊")):
    p = after_saveback()
    put(p.data10, data)
    put(os.path.join(M.BACKUP, "20261201-000000_存回前_" + B.replace("/", "_") + ".bin"), "別的帳號舊版")
    os.remove(p.state)
    check(f"帳號記錄不明、但和{what}一樣（stop）：不誤停，照舊換", (switch(p, A, if_changed="stop"), get(p.data10)), (False, "腳本打完"))
p = after_saveback()
put(p.data10, "使用者換了隊伍")
os.remove(p.state)
check("帳號記錄不明（明講 overwrite）：備份後覆蓋", (switch(p, A, if_changed="overwrite"), get(p.data10), len(os.listdir(M.UNSURE))), (False, "腳本打完", 1))
for st in (A, ""):
    p = after_saveback()
    if not st:
        os.remove(p.state)
    p.kill_game = lambda: (CMDS.append("KILL"), put(p.data10, "關掉前才寫入"))[0]
    check(f"keep、帳號記錄「{st or '不明'}」、第一次查和資料夾一樣、關遊戲瞬間才改寫：走沿用，不覆蓋（審查重現）",
          (switch(p, A, if_changed="keep"), get(p.data10), get(p.folder(A)), [get(os.path.join(M.UNSURE, f)) for f in os.listdir(M.UNSURE)], CMDS[-1], p._left().get("account")),
          (True, "關掉前才寫入", "腳本打完", ["關掉前才寫入"], "LAUNCH", A))
    p = after_saveback()
    if not st:
        os.remove(p.state)
    p.kill_game = lambda: (CMDS.append("KILL"), put(p.data10, "關掉前才寫入"))[0]
    check(f"stop、帳號記錄「{st or '不明'}」、同上：停，不覆蓋", (switch(p, A, if_changed="stop"), get(p.data10), "LAUNCH" in CMDS), ("可沿用", "關掉前才寫入", False))

p = after_saveback()
put(p.data10, "使用者換了隊伍")
os.remove(p.state)
check("帳號記錄不明、沒有離開紀錄（keep，2026-12-14 A28 的情況；待同步是這台→另一台）：沿用、先備份，身分還沒確認所以不寫帳號記錄",
      (M._pending_save([{"account": A, "from": "iphone8", "to": "iphonexs"}]), switch(p, A, if_changed="keep"), get(p.data10), get(p.folder(A)), os.path.exists(p.state),
       [get(os.path.join(M.UNSURE, f)) for f in os.listdir(M.UNSURE)], CMDS.count("LAUNCH")), (None, True, "使用者換了隊伍", "腳本打完", False, ["使用者換了隊伍"], 1))
check("　之後被強制結束、沒加參數再跑：停，不覆蓋", (switch(p, A, if_changed="stop"), get(p.data10)), ("可沿用", "使用者換了隊伍"))
check("　帳號指定錯了、改指定另一個再沿用：可以", switch(p, B, if_changed="keep"), True)
for what, data in (("別的帳號", f"{B} 舊"), ("舊版", f"{A} 舊")):
    p = after_saveback()
    put(p.data10, data)
    os.remove(p.state)
    before = snap(p)
    check(f"帳號記錄不明、手機上是{what}的存檔（keep）：停、不動", (switch(p, A, if_changed="keep"), writes(), snap(p) == before), ("停", [], True))

p = after_saveback()
put(p.data10, get(p.folder(B)))
check("MSSwitch 換成別的帳號、還沒玩（stop）：那份已存著，照舊換", (switch(p, A, if_changed="stop"), get(p.data10)), (False, "腳本打完"))
p = after_saveback()
put(p.data10, get(p.folder(B)))
before = snap(p)
check("手機上是別的帳號（keep）：停、不動", (switch(p, A, if_changed="keep"), writes(), snap(p) == before), ("停", [], True))


def other_phone_synced(p, stamp="29991231-000000"):
    """另一台打了 A 並同步過來（copy_account_to：先備份舊的、再換成新的）。"""
    p.sh(f"mkdir -p {M.q(M.BACKUP)} && cp -p {M.q(p.folder(A))} {M.q(M.BACKUP + '/' + stamp + '_同步前_' + A.replace('/', '_') + '.bin')}")
    put(p.folder(A), "另一台的新進度")
    CMDS.clear()


p = after_saveback()
other_phone_synced(p)
before = snap(p)
check("兩台同步：手機上是存回過的舊版（keep）-> 不能沿用舊的", (switch(p, A, if_changed="keep"), writes(), snap(p) == before), ("停", [], True))
check("兩台同步（stop）：不誤停，換成同步過來的新版", (switch(p, A, if_changed="stop"), get(p.data10)), (False, "另一台的新進度"))
p = after_saveback()
other_phone_synced(p)
put(p.data10, "使用者換了隊伍")
before = snap(p)
check("兩邊都有新的：停，而且不能沿用", (switch(p, A, if_changed="stop"), switch(p, A, if_changed="keep"), writes(), snap(p) == before), ("停", "停", [], True))
p = after_saveback()
put(p.data10, "使用者換了隊伍")
M._pending_save([{"account": A, "from": "iphonexs", "to": "iphone8"}])
check("另一台的新存檔還沒同步過來：停，不能沿用", (switch(p, A, if_changed="stop"), switch(p, A, if_changed="keep"), writes()), ("停", "停", []))
# 2026-12-16 iPhone 7 退役：要送去退役手機的那筆永遠送不到，不擋（和沒有待同步一樣），檔案裡照樣留著、不自動刪
p = after_saveback()
put(p.data10, "使用者換了隊伍")
RETIRED = [{"account": A, "from": "iphone8", "to": "iphone7"}]
with open(M.SYNC_PENDING, "w", encoding="utf-8") as f:
    json.dump(RETIRED, f, ensure_ascii=False)
check("待同步只有「送去退役手機」的：不擋（和沒有待同步一樣，可沿用），檔案裡還在",
      (switch(p, A, if_changed="stop"), p.stale_here(A), p.unsynced(A), M._pending_load(), M._pending_raw() == RETIRED), ("可沿用", False, False, [], True))
# 從退役手機來的：最新存檔在退役手機上，這台的是舊的，照樣停（不可以當成沒事）
p = after_saveback()
put(p.data10, "使用者換了隊伍")
FROM_RETIRED = [{"account": A, "from": "iphone7", "to": "iphone8"}]
with open(M.SYNC_PENDING, "w", encoding="utf-8") as f:
    json.dump(FROM_RETIRED, f, ensure_ascii=False)
check("待同步是「從退役手機來」的：照樣停、不能沿用，檔案裡還在",
      (switch(p, A, if_changed="stop"), switch(p, A, if_changed="keep"), writes(), p.stale_here(A), M._pending_raw() == FROM_RETIRED), ("停", "停", [], True, True))
with open(M.SYNC_PENDING, "w", encoding="utf-8") as f:      # _pending_save 會保留退役的那幾筆，後面的案例要真的清空
    json.dump([], f)

p = after_saveback()
put(p.data10, "使用者換了隊伍")
p.kill_game = lambda: (CMDS.append("KILL"), put(p.data10, "關掉前又寫了一次"))[0]
check("沿用：關遊戲、另外備份、重開；手機上的存檔沒有被資料夾的蓋掉、資料夾沒動、記錄還在",
      (switch(p, A, if_changed="keep"), get(p.data10), get(p.folder(A)), get(p.state), [c for c in CMDS if c in ("KILL", "LAUNCH")],
       [get(os.path.join(M.UNSURE, f)) for f in os.listdir(M.UNSURE)]),
      (True, "關掉前又寫了一次", "腳本打完", A, ["KILL", "LAUNCH"], ["關掉前又寫了一次"]))
p = after_saveback()
put(p.data10, "使用者換了隊伍")
p.broken = "mkdir -p " + M.q(M.UNSURE)
before = snap(p)
check("沿用前的備份失敗：停、不開遊戲，存檔和帳號記錄都還在", (switch(p, A, if_changed="keep"), "LAUNCH" in CMDS, snap(p) == before), ("停", False, True))
p = after_saveback()

for was_open in (True, False):
    for acc, want in ((A, "可沿用"), (B, "停")):
        p = after_saveback()
        p.open = was_open
        p.kill_game = lambda p=p: (CMDS.append("KILL"), setattr(p, "open", False), put(p.data10, "檢查後才存檔"))[0]
        check(f"檢查時相同、關遊戲後才變（原本遊戲{'開著' if was_open else '沒開'}、換 {acc[-16:]}）：不覆蓋、記錄還在，{'重新打開遊戲' if was_open else '不開遊戲'}",
              (switch(p, acc), get(p.data10), p.open, CMDS.count("LAUNCH"), get(p.state)), (want, "檢查後才存檔", was_open, int(was_open), A))
p = after_saveback()
p.open, p.launch_game = True, lambda: (_ for _ in ()).throw(RuntimeError("打不開"))
p.kill_game = lambda: (CMDS.append("KILL"), setattr(p, "open", False), put(p.data10, "檢查後才存檔"))[0]
check("　重新打開失敗：照樣是停，記錄還在", (switch(p, A), get(p.data10), get(p.state)), ("可沿用", "檢查後才存檔", A))
p = after_saveback()
os.remove(p.data10)
check("剛重裝、沒有存檔：照常換", (switch(p, A, save_current=False, if_changed="stop"), get(p.data10)), (False, "腳本打完"))


# ---------- farm_event.small_run → account_runner → 真的 switch ----------
class Dev:
    name, can_switch, cheap_look, settle = "iphone8", True, True, 0.0

    def __init__(self, phone, frames=()):
        self.m, self.frames, self.i, self.taps, self.last_png = phone, list(frames), 0, [], ""

    def look(self):
        self.i += 1
        return self.frames[min(self.i, len(self.frames)) - 1]

    def keep(self, tag): return ""
    def tap(self, x, y, why): self.taps.append(why)
    def drag(self, *a, **k): self.taps.append(a[3])
    def aspect(self): return 750 / 1334
    def launch_game(self): self.m.launch_game()
    def kill_game(self): self.m.kill_game()


def event(p, acc=A, keep=False, result="done", name_ok=True, play=None):
    """跑一次 small_run。戰鬥換成假的：result＝done 或例外。回傳有沒有開打。"""
    played = []

    def fake(dev, mem_acc, my_name, **kw):
        played.append(type(kw["screens"]).__name__ == "NameFirst")
        mem_acc["name_ok"] = name_ok
        if name_ok and played[-1]:
            kw["screens"].confirm()
        if isinstance(result, Exception):
            put(p.data10, "打輸時的存檔")
            raise result
        if name_ok:
            put(p.data10, "這一場打完")
        return result
    real, BL.play_stage = BL.play_stage, play or fake
    try:
        FE.small_run(Dev(p), acc, [("xmas_king", 1)], keep)
    finally:
        BL.play_stage = real
    return played


def ledger():
    return FE.jload(FE.LEDGER, {}).get(A, {}).get("_last", {}).get("status")


p = after_saveback()
put(p.data10, "使用者換了隊伍")
before = snap(p)
check("farm_event 事故重播：連跑 2 次都停、沒開打、沒有動手機，帳號記錄還在", (event(p), event(p), writes(), snap(p) == before), ([], [], [], True))
check("日誌（指揮艙看得到）：講清楚原因、沒覆蓋沒開打、怎麼沿用；沒有寫成關遊戲",
      (len(LOGS), all(k in LOGS[-1] for k in ("停止：", A, "有變動", "手動改了隊伍", "沒有覆蓋", "沒有開打", "--keep-phone-save", "『沿用手機存檔』", "另一台打過")), any("關遊戲、不存回" in x for x in LOGS)), (4, True, False))
check("沒開打：不改這個帳號上次跑完的狀態", ledger(), None)
check("帳號鎖有放掉", R.claim_free(iter([{"path": A}, None]).__next__, lambda r: None, __import__("devlock"), "t", "iphone8")[0], {"path": A})
__import__("devlock").unlock_account(A)

check("加 --keep-phone-save：從手機上的存檔開打（有先核對暱稱），打完存回＋同步", (event(p, keep=True), get(p.folder(A)), get(p.data10), CMDS[-1], get(p.state), ledger()),
      ([True], "這一場打完", "這一場打完", "sync", A, "ok"))
check("之後照常：不會誤停", (event(p), get(p.folder(A))), ([False], "這一場打完"))

for what, kw in (("打輸", dict(result=FE.RoundFailed("打輸了", kind="lost"))), ("暱稱沒核對到", dict(name_ok=False))):
    p = after_saveback()
    put(p.data10, "使用者換了隊伍")
    event(p, keep=True, **kw)
    check(f"沿用後{what}：不存回，帳號記錄留著，下一次不會覆蓋", (get(p.folder(A)), get(p.state), event(p), "LAUNCH" in CMDS[CMDS.index("LAUNCH") + 1:]), ("腳本打完", A, [], False))

LOST = FE.RoundFailed("打輸了", kind="lost")


def after_lost():
    """一般打輸：關遊戲、不存回、刪帳號記錄，留下離開紀錄。"""
    p = after_saveback()
    event(p, result=LOST)
    CMDS.clear()
    LOGS.clear()
    return p


for what, exc in (("打輸", LOST), ("出錯", RuntimeError("ssh 斷線")), ("停止", FE.RoundFailed("已停止"))):
    p = after_saveback()
    event(p, result=exc)
    check(f"{what}：刪帳號記錄、不存回，離開紀錄記下帳號", (os.path.exists(p.state), get(p.folder(A)), p._left().get("account")), (False, "腳本打完", A))
    check(f"{what}後沒有人動過：照舊換、照常開打，不誤停", (event(p), get(p.folder(A)), p._left()), ([False], "這一場打完", {}))
p = after_lost()
put(p.data10, "使用者換了隊伍")
before = snap(p)
check("打輸後使用者手動換隊伍：連跑 2 次都停、不開打、不動手機", (event(p), event(p), writes(), snap(p) == before), ([], [], [], True))
check("　日誌講清楚", all(k in LOGS[-1] for k in ("腳本上次離開後有變動", "沒有覆蓋", "--keep-phone-save")))
check("　加 --keep-phone-save：沿用、核對暱稱後寫帳號記錄、打完存回", (event(p, keep=True), get(p.folder(A)), os.path.exists(p.state) and get(p.state)), ([True], "這一場打完", A))
put(p.data10, "又換一次隊伍")
check("　之後再手動改：照樣停", (event(p), get(p.data10)), ([], "又換一次隊伍"))
p = after_lost()
put(p.data10, "使用者換了隊伍")
event(p, keep=True, result=LOST)
check("打輸→改隊伍→沿用又打輸：不存回，沒加參數再跑會停", (get(p.folder(A)), event(p), get(p.data10)), ("腳本打完", [], "打輸時的存檔"))
p = after_lost()
put(p.data10, "其實是別的帳號")
event(p, keep=True, name_ok=False)
check("沿用但暱稱不符：不寫帳號記錄、不存回、不覆蓋；沒加參數再跑也停", (os.path.exists(p.state), get(p.folder(A)), event(p), get(p.data10)), (False, "腳本打完", [], "其實是別的帳號"))
p = after_lost()
put(p.data10, "使用者換了隊伍")
check("離開紀錄是別的帳號、之後有人動過：沿用、沒加參數都停，不動", (switch(p, B, if_changed="keep"), switch(p, B, if_changed="stop"), writes(), get(p.data10)), ("停", "停", [], "使用者換了隊伍"))
p = after_lost()
check("離開紀錄是別的帳號、之後沒有人動過：照舊換，不誤停", (switch(p, B, if_changed="stop"), get(p.data10), p._left()), (False, f"{B} 舊", {}))
p = after_lost()
switch(p, B)                # 其他腳本換過帳號，之後沒記離開紀錄就刪了記錄
os.remove(p.state)
put(p.data10, "別的腳本打的")
check("其他腳本換過帳號：離開紀錄失效；沒有記離開紀錄的腳本留下的存檔 -> 停", (p._left(), switch(p, A, if_changed="stop"), get(p.data10)), ({}, "可沿用", "別的腳本打的"))
p = after_lost()
other_phone_synced(p)
check("打輸後另一台打過並同步過來：不誤停，換成新版", (switch(p, A, if_changed="stop"), get(p.data10)), (False, "另一台的新進度"))
p = after_lost()
put(p._left_file(), "{壞掉")
put(p.data10, "使用者換了隊伍")
check("離開紀錄讀不懂：當成不明，停", (switch(p, A, if_changed="stop"), get(p.data10)), ("可沿用", "使用者換了隊伍"))


def other_script(p, acc, boom):
    """別的小帳腳本跑 acc 出錯。"""
    def play(dev, rec):
        put(p.data10, "別的腳本打輸時的存檔")
        raise boom
    q_ = [{"path": acc, "name": ""}]
    R.run_small_accounts(Dev(p), claim=lambda: q_.pop() if q_ else None, release=lambda *a: None, play=play, on_ok=lambda *a: None,
                         on_fail=lambda *a: "count", log=LOGS.append, stopped=lambda: False, stop_all=lambda: None, once=True, boot_wait_s=0)


for acc in (A, B):
    p = after_saveback()
    other_script(p, acc, LOST)
    check(f"訓練冒險這類腳本打輸（{acc[-16:]}）、沒有人動過：單人活動不誤停", (event(p), get(p.folder(A))), ([False], "這一場打完"))

# keep：第 n 個指令斷線／被強制結束 -> 手機上的存檔都不能變，之後沒加參數再跑也不能蓋掉
class Killed(BaseException):
    pass


def unknown():
    p = after_saveback()
    put(p.data10, "使用者換了隊伍")
    os.remove(p.state)
    return p


_bad, _n = [], 0
for exc in (RuntimeError, Killed):
    for i in range(1, 40):
        p = unknown()
        cnt, real = [0], p.sh

        def cut(cmd, check=True, real=real, cnt=cnt, i=i, exc=exc):
            cnt[0] += 1
            if cnt[0] == i:
                raise exc("斷")
            return real(cmd, check)
        p.sh = cut
        try:
            event(p, keep=True, result=LOST)
        except BaseException as e:
            assert isinstance(e, (Killed, RuntimeError)), e
        p.sh = real
        __import__("devlock").unlock_account(A)
        now = get(p.data10)
        again = event(p)
        if now not in ("使用者換了隊伍", "打輸時的存檔") or again or get(p.data10) != now or get(p.folder(A)) != "腳本打完":
            _bad.append((exc.__name__, i, now, again, get(p.data10)))
        _n += 1
        if cnt[0] < i:
            break
check(f"沿用：每個指令都試過斷線／強制結束（{_n} 種），存檔都沒被蓋掉、再跑都會停", _bad, [])
p = unknown()
p._write_left = lambda *a: (_ for _ in ()).throw(OSError("磁碟滿了"))
before = snap(p)
check("沿用前的標記寫不進去：停、不動手機", (switch(p, A, if_changed="keep"), writes(), snap(p) == before), ("停", [], True))
p = unknown()
p.kill_game = lambda: (_ for _ in ()).throw(Killed())
try:
    p.switch(A, if_changed="keep")
except Killed:
    pass
check("標記在關遊戲之前就寫好", p._left().get("account"), A)
p = unknown()
R.END_NOTES.clear()
event(p)
check("帳號不明時也停：訊息講清楚，最後一行接上原因",
      (all(k in LOGS[-1] for k in ("沒有記錄是哪個帳號", "改了隊伍", "沒有覆蓋", "沒有開打", "--keep-phone-save")),
       R.end_line("活動冒險結束").startswith("===== 活動冒險結束（停止：iphone8 手機上的存檔沒有覆蓋、沒有開打：不知道手機上是哪個帳號"), R.end_line("x").endswith("）=====")), (True, True, True))
p = after_saveback()
p._game_gone, n_ = lambda: next(n_) >= 2, iter(range(99))
check("離開時前兩次還沒關乾淨、之後好了：有限次重試後記下來", (p.mark_left(A), p._left().get("sha") == p.sha(p.data10)), (True, True))
p = after_saveback()
p._write_left(A, "舊的")
p._game_gone, n_ = lambda: next(n_) < 0, iter(range(99))
check("離開時一直關不乾淨：最多看 5 次就放棄，舊紀錄也失效", (p.mark_left(A), next(n_), p._left()), (False, 5, {}))
for what in ("遊戲沒關掉", "存檔還在變", "讀不到"):
    p = after_saveback()
    if what == "遊戲沒關掉":
        p._game_gone = lambda: "LAUNCH" not in CMDS          # 換帳號那一次關得掉，打完離開時關不掉
    elif what == "存檔還在變":
        n_ = iter(range(99))
        real_sha, p.sha = p.sha, lambda path: f"{real_sha(path)}{next(n_) if path == p.data10 and 'KILL2' in CMDS else ''}"
        p.kill_game = lambda: CMDS.extend(("KILL", "KILL2")) if CMDS.count("LAUNCH") else CMDS.append("KILL")
    else:
        p._game_gone = lambda: "LAUNCH" not in CMDS or (_ for _ in ()).throw(RuntimeError("ssh 斷線"))
    event(p, result=LOST)
    check(f"離開時{what}：不記，收尾照常（刪帳號記錄、不存回）", (p._left(), os.path.exists(p.state), get(p.folder(A))), ({}, False, "腳本打完"))
p = after_saveback()
p.broken = f"cp -p {M.q(p.folder(B))}"
event(p, acc=B, result=LOST)
check("換帳號途中就失敗：遊戲裡不是這個帳號，不記離開紀錄", (p._left(), os.path.exists(p.state)), ({}, False))

# ---------- 暱稱核對（真的 play_stage，真實主選單畫面：登入的是 A01） ----------
EV = os.path.join(ROOT, "tools", "fixtures", "event")


def ev(n):
    with open(os.path.join(EV, n + ".json"), encoding="utf-8") as f:
        return json.load(f)


class NoPacer:
    def __init__(self, *a, **k): pass
    def looked(self, key): pass
    def tapped(self, why, key): return 0.0


BL.R.Pacer = NoPacer
BL.EYES_DIR = os.path.join(TMP, "eyes")
BL.deck_slot = lambda png, name: None
home, grid = ev("33_home"), ev("04_adv_menu")
noname = [i for i in home if not (0.07 <= i["y"] <= 0.11 and i["x"] < 0.35)]


def login(frames, name, on_ok=None, st=None, **kw):
    dev, acc = Dev(None, frames), {"target": E.STAGES["xmas_king"], **kw}
    try:
        BL.play_stage(dev, acc, name, screens=FE.NameFirst(E, name, on_ok and (lambda: on_ok(dev)), st), timeout_s=900, stopped_fn=lambda: dev.i > len(frames) + 5, log_fn=lambda m: None)
        why = ""
    except FE.RoundFailed as e:
        why = str(e)
    return dev.taps, why, acc.get("name_ok")


taps, why, ok = login([home, home, home], "A01")
check("暱稱核對無誤 -> 往下走（點冒險）", (taps[:1], ok), (["主選單：冒險"], True))
taps, why, ok = login([home] * 20, "A28")
check("登入的是別的帳號 -> 停，一下都沒點", (taps, "登入的帳號不是 A28" in why, ok), ([], True, None))
taps, why, ok = login([noname] * 30, "A01")
check("主選單讀不到暱稱 -> 停，一下都沒點", (taps, "讀不到暱稱" in why), ([], True))
taps, why, ok = login([noname, home, home], "A01")
check("第一張沒讀到、第二張讀到 -> 照常往下走", (taps[:1], ok), (["主選單：冒險"], True))
taps, why, ok = login([grid] * 5, "A01")
check("還沒核對就到冒險分類 -> 停、不點", (taps, "還沒核對到暱稱" in why), ([], True))



def named(t):
    """真實主選單，只把左上角的暱稱換掉（手動重建）。"""
    return [dict(i, text=t) if 0.07 <= i["y"] <= 0.11 and i["x"] < 0.35 else i for i in home]


for what, frames, n_tap in (("只有一張讀到對的、之後讀不到", [home] + [noname] * 20, 0), ("對、讀不到、對、讀不到…（沒有連續）", [home, noname] * 10, 0),
                            ("先別的、後來都對", [named("A23")] + [home] * 10, 0), ("先對、後來讀到別的、再對", [home, named("A23"), home, home, home], 0),
                            ("單張誤讀成對的（實際是 A23）", [named("A23"), named("A23"), home, named("A23"), home, home], 0)):
    st = {}
    taps, why, ok = login(frames, "A01", st=st)
    check(f"暱稱：{what} -> 停、一下都沒點", (len(taps), bool(why), st.get("ok")), (n_tap, True, None))
st = {}
taps, why, ok = login([home, home, home], "A01", st=st)
taps, why, ok = login([grid, grid, grid], "A01", st=st, name_ok=True)
check("同一輪第二場：不用再核對，可以從冒險分類直接往下", (st.get("ok"), taps[:1]), (True, ["冒險分類：活動冒險（點圖示）"]))
SEEN = []
taps, why, ok = login([noname, home, home, home], "A01", lambda dev: SEEN.append(list(dev.taps)))
check("帳號記錄：核對無誤才寫、只寫一次，而且在第一下點擊之前", (SEEN, taps[:1]), ([[]], ["主選單：冒險"]))
for name, frames in (("A28", [home] * 20), ("A01", [noname] * 30)):
    SEEN.clear()
    taps, why, ok = login(frames, name, lambda dev: SEEN.append(1))
    check(f"暱稱不符／讀不到（{name}）：不寫帳號記錄、不點", (SEEN, taps, bool(why)), ([], [], True))


def disk_full(dev):
    raise OSError("磁碟滿了")


taps, why, ok = login([home] * 3, "A01", disk_full)
check("帳號記錄寫不進去：停、不點", (taps, "寫不進去" in why), ([], True))

# ---------- 中斷的關卡（彈窗出現在核對暱稱之前）；彈窗與主選單都是真實畫面，順序是手動排的 ----------
TR = os.path.join(ROOT, "tools", "fixtures", "training")


def tr(*n):
    with open(os.path.join(TR, *n), encoding="utf-8") as f:
        return json.load(f)


ask, confirm = tr("live1108", "iphone8_resume_quest.vision.json"), tr("live1201", "iphone8_resume_confirm.vision.json")
os.environ["MS_DECLINE_RESUME"] = "1"
try:
    SEEN.clear()
    taps, why, ok = login([ask, confirm, noname, home, home], "A01", lambda dev: SEEN.append(len(dev.taps)))
    check("MS_DECLINE_RESUME=1：否 → 不重開 → 主選單核對暱稱 → 寫帳號記錄 → 才點冒險",
          ([t.split("：")[-1] for t in taps[:3]], SEEN, ok), (["否", "不重開", "冒險"], [2], True))
    check("　全程沒有點「是」／接回", not any("（是）" in t for t in taps))
    SEEN.clear()
    taps, why, ok = login([ask, confirm] + [home] * 20, "A28", lambda dev: SEEN.append(1))
    check("放棄後發現是別的帳號 -> 停，不往下走、不寫記錄", ([t.split("：")[-1] for t in taps], "登入的帳號不是 A28" in why, SEEN), (["否", "不重開"], True, []))
    taps, why, ok = login([ask, confirm, grid, grid], "A01")
    check("放棄後沒回主選單、到了冒險分類 -> 停，不開打", ([t.split("：")[-1] for t in taps], "還沒核對到暱稱" in why), (["否", "不重開"], True))
finally:
    os.environ.pop("MS_DECLINE_RESUME", None)
taps, why, ok = login([ask, ask, ask], "A01")
check("沒設 MS_DECLINE_RESUME：照舊按「是」接回", "重開中斷的關卡（是）" in taps[0])

# ---------- 指令列 ----------
argv = sys.argv
R.open_devices = lambda *a, **k: CMDS.append("OPEN") or []
for args, want in ((["--stage", "roa", "--keep-phone-save"], "要和 --account 一起用"),
                   (["--stage", "roa", "--account", A, "--keep-phone-saves"], "不認得的參數：--keep-phone-saves"),
                   (["--stage", "roa", "--account", A, "—keep-phone-save"], "不認得的參數"),
                   (["--stage", "roa", "--account", "--keep-phone-save"], "--account 後面要接內容"), (["--plan"], "--plan 後面要接內容"),
                   (["--account", A], "--plan 或 --stage"), ([], "--plan 或 --stage"), (["--stage", "roa", "--account", ""], "--account 後面要接內容"),
                   (["--stage", "roa", "--account", "1 羈絆主力/沒有這個"], "沒有這個帳號"), (["--plan", "roa:x"], "場數要是數字")):
    sys.argv = ["farm_event.py", *args]
    CMDS.clear()
    try:
        FE.main()
        got = ""
    except SystemExit as e:
        got = str(e)
    check(f"參數 {args}：不啟動", (want in got, CMDS), (True, []))
sys.argv = argv
import web_console as W  # noqa: E402
W.accounts_busy = lambda: {}
W._read_json = lambda p: {A: {}}
for d in ("iphone8", "main16pm", "ipad"):
    for semi in (True, False):
        a, err = W.event_args({"device": d, "plan": {W.event_stages()[0][0]: 2}, "account": A, "semi": semi})
        check(f"指揮艙會傳的參數都認得（{d}、半自動 {semi}）", (err, FE.check_args(a or ["--bad"])), ("", None))
for a in (["--stage", "roa", "--count", "2", "--account", "best"], ["--plan", "roa:2,maou:1", "--account", A], ["--device", "main16pm", "--stage", "maou", "--count", "3"]):
    check(f"說明裡的用法都認得：{a}", FE.check_args(a), None)
check("絆線：整支測試沒有想碰真的手機", no_phone.HITS, [])

print(f"\n{'ALL TESTS PASSED' if not FAILS else str(len(FAILS)) + ' 項失敗：' + '、'.join(FAILS)}")
sys.exit(1 if FAILS else 0)
