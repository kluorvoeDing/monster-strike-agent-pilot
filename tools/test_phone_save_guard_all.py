"""
所有會換帳號的腳本：手機上有還沒存回的變動就停（不覆蓋、不關遊戲、不換下一個），日誌最後一行寫得出哪一台、為什麼；
正常輪流換帳號不誤停；存回失敗進度不會不見；參數打錯（含 --help）不啟動；指揮艙實際會組的參數都過得了。
從每支腳本的 main() 跑到底，只把開裝置、戰鬥／畫面操作換成假的；換帳號、存回用真的 msctl（指令在本機暫存資料夾執行）。

  python3 tools/test_phone_save_guard_all.py
"""
import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix="ms_guard_all_")
for k, v in (("MS_LOCK_DIR", "locks"), ("MS_SHOTS_DIR", "shots"), ("MS_TEAM_DIR", "team"), ("MS_CONSOLE_DATA", "data")):
    os.environ[k] = os.path.join(TMP, v)
    os.makedirs(os.environ[k], exist_ok=True)
DATA = os.environ["MS_CONSOLE_DATA"]
sys.path[:0] = [os.path.join(ROOT, "tools"), ROOT, os.path.join(os.path.dirname(os.path.dirname(ROOT)), "msctl")]
import no_phone  # noqa: E402
no_phone.install()
import subprocess  # noqa: E402
import time  # noqa: E402
import msctl as M  # noqa: E402
# 2026-12-16 iPhone XS 取代 iPhone 7：msctl.PHONES 只有現役的 iphone8、iphonexs（iphone7 在 RETIRED_PHONES），下面的篩選只是保險；
# 兩台的 find_data10 都關掉（用到 data10 才不會 ssh 去找遊戲容器；2026-12-22 起 iPhone 8 也是動態找；測試不連手機）
M.PHONES = {_h: dict(_p, find_data10=False) for _h, _p in M.PHONES.items() if _h in ("iphone8", "iphonexs")}
M.DEFAULT.data10 = M.PHONES[M.HOST]["data10"]      # import msctl 時就建好的那台（預設 iPhone 8），上面改 PHONES 影響不到它
import crawl as CR  # noqa: E402
import devlock as DL  # noqa: E402
import account_runner as R  # noqa: E402
import battle_review  # noqa: E402
from ms.battle import loop as BL  # noqa: E402
import farm_bond as FB  # noqa: E402
import farm_coop as FC  # noqa: E402
import farm_event as FE  # noqa: E402
import farm_training as FT  # noqa: E402
import friend_links as FL  # noqa: E402
import gacha_signin as GS  # noqa: E402
import hero_check as HC  # noqa: E402
import rename_accounts as RN  # noqa: E402
import web_console as W  # noqa: E402

A, B, C = "1 羈絆主力/A01 (418615927)", "1 羈絆主力/A28 (010160767)", "3 其他/C01 (333333333)"      # C 不在任何腳本的名單
A2, B2 = "2 羈絆養成/B01 (640185699)", "2 羈絆養成/B02 (952624689)"
ALL = (A, B, C, A2, B2)
USER = "使用者換了隊伍"
KEY = "手機上的存檔沒有覆蓋、沒有開打"
FAILS, CMDS, PLAYED, STARTS, LINES = [], [], [], [], []        # STARTS＝每次開打時手機上的存檔 (裝置, 內容)


def check(name, got, want=True):
    ok = got == want
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f" -> {got}，應該是 {want}"))
    if not ok:
        FAILS.append(name)


# ---------- 隔離：正式的狀態檔、帳本、日誌、同步一律換掉 ----------
_sleep = time.sleep
time.sleep = lambda s: _sleep(min(s, 0.002))
M.HERE, M.LOG, M.SYNC_PENDING = TMP, os.path.join(TMP, "msctl.log"), os.path.join(TMP, "sync_pending.json")
LINK = {}               # 現在接著的假手機 {主機: Phone}；沒在裡面的那台＝沒接上
BasePhone, M.Phone = M.Phone, lambda host: LINK.get(host) or types.SimpleNamespace(host=host, reachable=lambda: False)
_sync, _pending = M.sync_after_saveback, M.sync_pending        # 用真的：真的把檔案複製到另一台假手機、真的記／清待同步
M.sync_after_saveback = lambda phone, path, *a, **kw: (CMDS.append(f"sync {path}"), _sync(phone, path, *a, **kw))[1]
M.sync_pending = lambda *a, **kw: (CMDS.append("sync_pending"), _pending(*a, **kw))[1]
M.push_status = lambda *a, **k: None
battle_review.log_batch = lambda *a, **k: None
R.orb_ledger = FB.orb_ledger = types.SimpleNamespace(begin=lambda *a: None, end=lambda *a: None, script_name=lambda: "t")
ACC = os.path.join(TMP, "accounts.json")
with open(ACC, "w", encoding="utf-8") as fh:
    json.dump({a: {"path": a, "name": a.split("/")[1][:3], "id": a[-10:-1]} for a in ALL}, fh, ensure_ascii=False)
for mod in (FB, FE, FT, FL, GS, HC):
    mod.ACCOUNTS_JSON = ACC
LOGF = os.path.join(TMP, "script.log")


def log(msg):
    for line in str(msg).split("\n"):          # 和真的日誌檔一樣：有換行就是好幾行
        LINES.append(line)


for mod in (FB, FC, FE, FT, FL, GS, HC, RN):
    mod.log = log
    for n in ("STOPFILE", "PAUSEFILE", "LEDGER", "STATUS", "RESULT", "OUT", "LOG", "VOTE_FILE", "BOND_CONFIG"):
        if hasattr(mod, n):
            setattr(mod, n, os.path.join(DATA, f"{mod.__name__}_{n}"))
_run = subprocess.run


def fake_run(args, *a, **k):
    """pgrep 查別的腳本有沒有在跑：一律沒有。其他照跑（碰手機的會被絆線擋下）。"""
    if isinstance(args, list) and args[0] == "pgrep":
        CMDS.append("pgrep")
        return types.SimpleNamespace(returncode=1, stdout="", stderr="")
    return _run(args, *a, **k)


subprocess.run = fake_run


GAME_PS = "/var/containers/Bundle/Application/6E6D2A3C-0000-4000-8000-000000000000/monsterstrikeTW.app/monsterstrikeTW"


class Phone(BasePhone):
    def __init__(self, host="iphone8", box=None):
        super().__init__(host)
        self.box = box or tempfile.mkdtemp(dir=TMP)
        self.root = os.path.join(self.box, host)
        self.data10 = os.path.join(self.root, "game", "data10.bin")
        os.makedirs(os.path.dirname(self.data10))
        self.state, self.kept_file = os.path.join(self.root, "state.txt"), os.path.join(self.root, f"kept_{host}.json")
        for a in ALL:
            os.makedirs(os.path.join(self.root, "acc", a))
            put(self.folder(a), f"{a} 存好的")
        self.open, self.n, self.cut, self.stuck = True, 1, None, False        # stuck＝killall 沒有作用
        LINK[host] = self

    def folder(self, a): return os.path.join(self.root, "acc", a, "data10.bin")
    def log(self, msg): pass
    def reachable(self): return LINK.get(self.host) is self

    def copy_account_to(self, other, account, backup=True):
        """照 msctl.copy_account_to：對方的舊檔先備份成「同步前」，再換上這台資料夾裡的。"""
        if self.cut:
            self.cut("copy")
        bak = os.path.join(other.root, "bak")
        os.makedirs(bak, exist_ok=True)
        if backup:
            shutil.copy2(other.folder(account), os.path.join(bak, f"{time.strftime('%Y%m%d-%H%M%S')}_同步前_{account.replace('/', '_')}.bin"))
        shutil.copy2(self.folder(account), other.folder(account))

    def game_proc(self): return f"{self.n} x" if self.open else ""

    def sh(self, cmd, check=True):
        if self.cut:
            self.cut(cmd)
        CMDS.append(cmd)
        for real, sub in ((M.ACCOUNTS, "acc"), (M.BACKUP, "bak"), (M.UNSURE, "unsure")):      # 每台各自的資料夾（兩台一起測）
            cmd = cmd.replace(real, os.path.join(self.root, sub))
        if cmd.startswith("ps -A -o pid= -o stat="):       # 判斷遊戲關了沒有用真的 _game_gone，這裡只給 ps 的輸出
            return "    1 Ss   /sbin/launchd\n  500 Ss   sh\n" + (f"59264 S    {GAME_PS}\n" if self.open else "") + "  501 R    ps\n__me=500 rc=0\n"
        one = re.fullmatch(r"sha256sum '([^']+)'", cmd)
        if one and os.path.exists(one.group(1)):         # 只讀的雜湊直接算（省時間）；cp／mv／find 照樣用 bash 執行
            with open(one.group(1), "rb") as f:
                return f"{hashlib.sha256(f.read()).hexdigest()}  {one.group(1)}"
        r = subprocess.run(["/bin/bash", "-c", cmd], capture_output=True, text=True)
        if check and r.returncode:
            raise RuntimeError(f"{cmd}\n{r.stderr}")
        return r.stdout

    def kill_game(self):
        CMDS.append("KILL")
        self.open = self.open and self.stuck

    def launch_game(self):
        CMDS.append("LAUNCH")
        self.n += not self.open
        self.open = True

    def everything(self):
        """手機上所有檔案的內容（遊戲、帳號資料夾、備份）。"""
        return [get(os.path.join(d, f)) for d, _, fs in os.walk(self.root) for f in fs]


def put(path, text):
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def get(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


class Dev:
    can_switch, cheap_look, settle, last_png, guard_app = True, True, 0.0, "", False

    def __init__(self, phone=None, name="iphone8"):
        self.m, self.name, self.can_switch = phone, name, phone is not None

    def look(self): return []
    def keep(self, tag): return ""
    def close(self): CMDS.append(f"close {self.name}")


def phone(state="", data=None, host="iphone8"):
    """state＝帳號記錄；data＝手機上的存檔（沒給＝和那個帳號的資料夾一樣）。"""
    p = Phone(host)
    if state:
        put(p.state, state)
    put(p.data10, data if data is not None else f"{state or A} 存好的")
    return p


def snap(p):
    return (get(p.data10), [get(p.folder(a)) for a in ALL], get(p.state) if os.path.exists(p.state) else None, p.open, p._left())


# ---------- 每支腳本：main 的參數、名單、怎麼假裝「跑一個帳號」 ----------
def reset():
    for stop in {id(x): x for x in (FB.STOP, FE.STOP, FT.STOP, FL.STOP, GS.STOP, HC.STOP, RN.STOP, FC.HALT, FC.DRY_DONE, FB.FINISHED, FB.MAIN_ACTIVE)}.values():
        stop.set()
    _sleep(0.02)                       # 讓上一輪的監看執行緒結束
    for stop in (FB.STOP, FE.STOP, FT.STOP, FL.STOP, GS.STOP, HC.STOP, RN.STOP, FC.HALT, FC.DRY_DONE, FB.FINISHED, FB.MAIN_ACTIVE):
        stop.clear()
    for s in (FB.CLAIMED, FB.TRIED, FB.STARTED, FB.ACTIVE_SMALLS, FT.CLAIMED, FL.CLAIMED, GS.CLAIMED, GS.FINISHED, HC.CLAIMED, HC.CHECKED, RN.CLAIMED,
              FC.DONE, FC.CKPT, FC.SEEN, FC.ST, R.END_NOTES, R.NO_RECLAIM, R.SKIPPED, R.SKIPPED_BOTH, CMDS, PLAYED, STARTS, LINES):
        s.clear()
    M._pending_save([])
    FB.ROOM.update(id=0, entered={}, main_used=-1, main_rooms=set())
    for f in os.listdir(DATA):
        f = os.path.join(DATA, f)
        shutil.rmtree(f) if os.path.isdir(f) else os.remove(f)
    put(FB.CONFIG, json.dumps({"mode": "semi", "account_group": "1 羈絆主力", "small_devices": ["iphone8", "iphonexs"]}))


OUTCOME = {}            # 帳號 → 例外（這個帳號跑失敗）


def fake_play(ret):
    def play(dev, *a, **k):
        acc = get(dev.m.state)
        PLAYED.append(acc)
        STARTS.append((dev.name, get(dev.m.data10)))
        assert get(dev.m.data10) == get(dev.m.folder(acc)), "開打時遊戲裡不是剛換進來的存檔"
        put(dev.m.data10, f"{acc} 打完")
        if acc in OUTCOME:
            raise OUTCOME[acc]
        return ret
    return play


def bond_play(dev, role, slots, *a, **k):
    """房主、主帳：等到整輪結束；小帳：進房、打完。"""
    if role != "small":
        while not FB.STOP.is_set():
            time.sleep(0.01)
        raise FB.RoundFailed("已停止")
    FB.ROOM["entered"][dev.name] = FB.ROOM["id"]
    FB.ROOM["main_rooms"].add(FB.ROOM["id"])
    return fake_play({"shots": 1, "secs": 1, "name_ok": True, "started": 0.0})(dev)


def event_stage(dev, mem_acc, my_name, **kw):
    fake_play(None)(dev)
    mem_acc["name_ok"] = True
    return "done"


S1, S2 = [A, B], [A2, B2]
Case = lambda mod, argv, names, title, boom, patch: types.SimpleNamespace(mod=mod, argv=argv, names=names, title=title, boom=boom, patch=patch)
CASES = {
    "刷羈絆": Case(FB, [], S1, "刷羈絆結束", FB.RoundFailed("畫面卡住"), lambda: setattr(FB, "play_round", bond_play)),
    "訓練冒險": Case(FT, ["--devices", "iphone8"], S1, "訓練冒險結束", FT.RoundFailed("畫面卡住"),
                 lambda: (setattr(FT, "play_account", fake_play(("no_new", 1, {"name_ok": True}))), setattr(FT, "GROUPS", ("1 羈絆主力",)))),
    "簽到領獎": Case(GS, ["--groups", "1 羈絆主力"], S1, "任選徽章結束：今天領到", RuntimeError("畫面卡住"),
                 lambda: (setattr(GS, "run_account", fake_play("got")), GS.OPTS.update(rewards=False))),
    "加好友": Case(FL, [], S2, "B 系列加好友結束：已送出", RuntimeError("畫面卡住"), lambda: setattr(FL, "run_account", fake_play(["主帳"]))),
    "英雄神殿": Case(HC, [], S2, "英雄神殿檢查結束", RuntimeError("畫面卡住"), lambda: setattr(HC, "run_account", fake_play({"rank": 1, "guess": "locked", "status": "seen"}))),
    "改暱稱": Case(RN, [], S1, "改暱稱結束：遊戲內已改", RuntimeError("畫面卡住"), lambda: setattr(RN, "run_account", fake_play(None))),
}
NEW = {A: "1 羈絆主力/N01 (418615927)", B: "1 羈絆主力/N28 (010160767)"}
RN.load_plan = lambda: [{"新暱稱": NEW[a].split("/")[1][:3], "舊資料夾": a, "新資料夾": NEW[a]} for a in S1]
RN.apply_folder = lambda row: CMDS.append(f"資料夾 {row['舊資料夾']}")
OPENED = []


def run_main(case, phones, argv=None, pending=()):
    """跑 main()；phones＝{裝置: 假手機}（只有這幾台接著）；pending＝開始前就有的待同步。回傳日誌最後一行。"""
    devs = {n: Dev(p, n) for n, p in phones.items()}
    reset()
    M._pending_save(list(pending))
    LINK.clear()
    LINK.update({n: p for n, p in phones.items() if p})
    case.patch()
    opener = lambda n, *a, **k: OPENED.append(n) or devs[n]
    reach = lambda n: n in phones and phones[n] is not None
    R.open_devices = lambda names, *a, **k: [opener(n) for n in names if n in devs]
    FB.open_device = RN.open_device = opener
    R.phone_reachable = GS.reachable = RN.reachable = FB.small_reachable = reach
    sys.argv = [case.mod.__file__, *(case.argv if argv is None else argv)]
    dog = threading.Timer(60, lambda: (print(f"FAIL {case.mod.__name__}：main 60 秒還沒結束（有人一直等）", LINES[-5:], file=sys.__stdout__, flush=True), os._exit(1)))
    dog.daemon = True
    dog.start()
    err = _call(case.mod.main)
    dog.cancel()
    if err:
        check(f"{case.mod.__name__}：main 沒有例外", err, "")
    return LINES[-1] if LINES else ""


def _call(fn):
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            fn()
        return ""
    except BaseException as e:  # noqa: B902
        return f"{type(e).__name__}: {e}"


held = lambda: [x for x in DL.held_by_me() if "acc_" in x]
ledgers = lambda mod: {f: get(os.path.join(DATA, f)) for f in os.listdir(DATA) if "LEDGER" in f or "RESULT" in f or "ledger" in f}
end_re = lambda title, dev, why: re.compile(rf"^===== {re.escape(title)}.*（停止：{dev} {KEY}：{re.escape(why)}）=====$")

for name, case in CASES.items():
    first, second = case.names
    for who, why in ((first, f"{first} 在上次存回後有變動"), (C, f"{C} 在上次存回後有變動，這次要換的是 {first}"), ("", "不知道手機上是哪個帳號，存檔和每個帳號存好的都不一樣")):
        OUTCOME.clear()
        p = phone(who, USER)
        before = snap(p)
        last = run_main(case, {"iphone8": p})
        check(f"{name}：別人動過（記錄 {who or '不明'}）-> 停，存檔／資料夾／記錄／遊戲都沒動，沒開打、沒換下一個帳號",
              (snap(p) == before, PLAYED, [c for c in CMDS if c in ("KILL", "LAUNCH") or "cp -p" in c or c.startswith("sync ")]), (True, [], []))
        check("　最後一行寫哪一台、為什麼", bool(re.match(rf"^===== {re.escape(case.title)}.*（停止：iphone8 {KEY}：{re.escape(why)}.*）=====$", last)), True)
        check("　帳本沒寫失敗、帳號鎖有放、講得出怎麼處理", (any("failed" in v or "error" in v for v in ledgers(case.mod).values()), held(),
              any("停止：" in x and "沿用手機存檔" in x and "--overwrite" in x for x in LINES)), (False, [], True))
    # 正常輪流：A 成功 → B；A 失敗 → B；失敗後再跑單人活動
    p = phone(C)
    last = run_main(case, {"iphone8": p})
    check(f"{name}：A 打完存回 → 換 B，不誤停", (PLAYED, get(p.folder(first)), get(p.folder(second)), "停止" in last), ([first, second], f"{first} 打完", f"{second} 打完", False))
    OUTCOME[first] = case.boom
    p = phone(C)
    last = run_main(case, {"iphone8": p})
    n_first = PLAYED.count(first)
    check(f"{name}：A 失敗（不存回）→ 換 B，不誤停", (PLAYED[:2], get(p.folder(first)), get(p.folder(second)), KEY in last), ([first, second], f"{first} 存好的", f"{second} 打完", False))
    OUTCOME[second] = case.boom
    p = phone(C)
    run_main(case, {"iphone8": p}, (case.argv + ["--once"]))
    check(f"{name}：失敗離開：遊戲關了、刪帳號記錄、有離開紀錄", (p.open, os.path.exists(p.state), p._left().get("account"), p._left().get("sha") == p.sha(p.data10)), (False, False, first, True))
    OUTCOME.clear()
    ev = Case(FE, ["--stage", "xmas_king", "--account", A], [A], "活動冒險結束", None, lambda: setattr(BL, "play_stage", event_stage))
    last = run_main(ev, {"iphone8": p})
    check(f"{name}失敗後沒有人動過 -> 單人活動不誤停", (PLAYED, KEY in last, get(p.folder(A))), ([A], False, f"{A} 打完"))
    # 已存回、同步丟例外：不影響這台，待同步有記到
    M._pending_save([])
    M.sync_after_saveback, _ok = (lambda *a, **k: (_ for _ in ()).throw(RuntimeError("同步壞了"))), M.sync_after_saveback
    p = phone(C)
    run_main(case, {"iphone8": p})
    M.sync_after_saveback = _ok
    check(f"{name}：同步丟例外 -> 照常打完兩個帳號、都記待同步", (PLAYED, sorted((x["account"], x["from"], x["to"]) for x in M._pending_load())),
          ([first, second], sorted((a, "iphone8", "iphonexs") for a in (first, second))))
    M._pending_save([])
    # 打完卻存不回：進度留在手機上，下次換帳號擋得住
    p = phone(C)
    p.saveback = lambda acc: (_ for _ in ()).throw(RuntimeError("ssh 斷線\n第二行"))
    last = run_main(case, {"iphone8": p})
    check(f"{name}：存回失敗 -> 停、進度還在手機上、記錄留著、沒有離開紀錄、沒換下一個、鎖有放",
          (PLAYED, get(p.data10), get(p.state), p._left(), held()), ([first], f"{first} 打完", first, {}, []))
    check("　最後一行有原因", "（停止：iphone8 打完了但存回失敗，進度還在手機上：" + first in last and last.endswith("）====="), True)
    del p.saveback
    run_main(case, {"iphone8": p})
    check("　再跑一次：停，進度沒有被蓋掉", (PLAYED, get(p.data10)), ([], f"{first} 打完"))

# ---------- 刷羈絆：兩台小帳＋房主＋主帳，一台停下來，另一台照常打完，房主不會一直等 ----------
p8, p7 = phone(C, USER), phone(C, host="iphonexs")


def auto_cfg():
    bond = CASES["刷羈絆"]
    bond.patch()
    put(FB.CONFIG, json.dumps({"mode": "auto", "account_group": "1 羈絆主力", "small_devices": ["iphone8", "iphonexs"]}))


auto = types.SimpleNamespace(mod=FB, argv=[], title="刷羈絆結束", patch=auto_cfg)
last = run_main(auto, {"iphone8": p8, "iphonexs": p7, "ipad": None, "main16pm": None})
check("刷羈絆全自動：iPhone 8 停、iPhone XS 照常打完兩個帳號，房主、主帳都收工", (sorted(PLAYED), get(p8.data10), p8.open, sum(c.startswith("close") for c in CMDS)), (sorted([A, B]), USER, True, 4))
check("　最後一行寫 iPhone 8 停的原因；中途日誌寫「這台停止」", (bool(end_re("刷羈絆結束", "iphone8", "").pattern) and f"（停止：iphone8 {KEY}：{C} 在上次存回後有變動" in last, any("這台停止" in x for x in LINES)), (True, True))
p8, p7 = phone(C, USER), phone(C, USER, host="iphonexs")
last = run_main(auto, {"iphone8": p8, "iphonexs": p7, "ipad": None, "main16pm": None})
check("刷羈絆全自動：兩台都停 -> 整輪結束，最後一行兩台都寫", (PLAYED, sorted(re.findall(rf"(iphone\w+) {KEY}：", last)), last.count("停止："), last.count("；")), ([], ["iphone8", "iphonexs"], 1, 1))
p = phone(C)
real_switch, p.switch = p.switch, lambda *a, **k: (_ for _ in ()).throw(RuntimeError("ssh 斷線\n第二行"))
last = run_main(CASES["刷羈絆"], {"iphone8": p})
check("刷羈絆：未預期的例外 -> 記錄沒刪、鎖有放、最後一行有原因", (get(p.state), held(), "（停止：iphone8 未預期的錯誤：ssh 斷線 第二行）=====" in last), (C, [], True))

# ---------- 四台連線的小帳端：一台停，全部停 ----------
FC.set_status = lambda *a, **k: None
FC.FE.write_status = lambda **k: None


def coop_play(dev, role, schedule, key, my_name, opts, resumed=False):
    if dev.name == "iphone8":
        PLAYED.append(key)
    while not FC.HALT.is_set():
        time.sleep(0.01)
    raise BL.RoundFailed("已停止")


coop = types.SimpleNamespace(mod=FC, title="活動冒險結束", argv=["--plan", "roa:2", "--host", "iphonexs", "--smalls-only", "--accounts", f"iphone8={A},iphonexs={B}"],
                             patch=lambda: (setattr(FC, "play_all", coop_play), setattr(FC, "close_room", lambda d: None)))
p8, p7 = phone(C, USER), phone(B, host="iphonexs")
last = run_main(coop, {"iphone8": p8, "iphonexs": p7})
check("連線：iPhone 8 停 -> 全部停；存檔沒動、帳號狀態沒寫失敗", (PLAYED, get(p8.data10), p8.open, "failed" in str(ledgers(FC))), ([], USER, True, False))
check("　最後一行寫哪一台、為什麼", last, f"===== 活動冒險結束（停止：iphone8 {KEY}：{C} 在上次存回後有變動，這次要換的是 {A}）=====")

# ---------- runner：存回之後的步驟出錯 ----------


def one(p, **kw):
    q, ev = [{"path": A, "name": "A01"}, {"path": B, "name": "A28"}], []
    R.NO_RECLAIM.clear()

    def play(d, r):
        put(p.data10, f"{r['path']} 打完")
        return 1
    args = dict(claim=lambda: q.pop(0) if q else None, release=lambda r, ok: ev.append((r["path"], ok)), play=play, on_ok=lambda r, x: None,
                on_fail=lambda r, e: ev.append(str(e)) or "count", log=log, stopped=lambda: False, stop_all=lambda: ev.append("stop_all"), boot_wait_s=0)
    err = _call(lambda: R.run_small_accounts(Dev(p), **dict(args, **kw)))
    return ev, err


boom = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("壞了"))
reset()
M._pending_save([])
p = phone(C)
ev, err = one(p, sync=boom)
check("同步丟例外：記待同步、兩個帳號都照常存回", (ev, err, sorted(x["account"] for x in M._pending_load()), get(p.folder(A))), ([(A, True), (B, True)], "", [A, B], f"{A} 打完"))
p = phone(C)
ev, err = one(p, on_ok=boom)
check("on_ok 丟例外：歸還認領、有同步、鎖有放，例外照樣往外丟", (ev, err, f"sync {A}" in CMDS, held()), ([(A, True)], "RuntimeError: 壞了", True, []))
p = phone(C)
p.saveback = boom
ev, err = one(p)
check("saveback 丟例外：歸還、on_fail 之後這台停", (ev[0], "存回失敗" in ev[1], len(ev), err, get(p.state)), ((A, False), True, 2, "", A))
M._pending_save([])
p = phone(C)
real_sha, seen = p.sha, []


def late_cut(path):
    if path == f"{M.ACCOUNTS}/{A}/data10.bin" and get(p.folder(A)) == f"{A} 打完" and not seen:       # 已經換上去了，核對那一下才斷線
        seen.append(1)
        raise RuntimeError("ssh 斷線")
    return real_sha(path)


p.sha = late_cut
ev, err = one(p)
check("存回其實換上去了、核對才斷線：記待同步（另一台的是舊的）", [x["account"] for x in M._pending_load()], [A])
M._pending_save([])

p = phone(A, USER)
bad = iter([1, 2])


def two_fail(d, r):
    raise RuntimeError("卡住")


p = phone(C)
q = [{"path": A}, {"path": B}, {"path": A2}]
ev = []
_real = p.switch
p.switch = lambda path, **k: _real(path, **k) if path != A2 else (_ for _ in ()).throw(M.PhoneSaveChanged("x"))
R.run_small_accounts(Dev(p), claim=lambda: q.pop(0) if q else None, release=lambda r, ok: None, play=two_fail, on_ok=lambda *a: None, on_fail=lambda r, e: "count" if not getattr(e, "untouched", 0) else "fatal",
                     log=log, stopped=lambda: False, stop_all=lambda: ev.append("stop_all"), boot_wait_s=0)
check("連兩個失敗後遇到「沒有覆蓋」：只停這一台，不算第 3 次失敗、不停另一台", ev, [])


# ---------- 第 n 個指令斷線／被強制結束：打完的進度、使用者的變動都不會不見 ----------
class Killed(BaseException):
    pass


lost, n = [], 0
for exc in (RuntimeError, Killed):
    for start, data in ((C, None), (C, USER), (A, USER), ("", USER)):
        for fail in (False, True):
            for i in range(1, 90):
                reset()
                p, cnt = phone(start, data), [0]

                def cut(cmd, cnt=cnt, i=i, exc=exc):
                    cnt[0] += 1
                    if cnt[0] == i:
                        raise exc("斷\n線")
                p.cut = cut
                done = []

                def play(d, r, p=p, done=done, fail=fail):
                    assert get(p.data10) == get(p.folder(r["path"]))
                    put(p.data10, f"{r['path']} 打完")
                    if fail and r["path"] == A:
                        raise RuntimeError("卡住")
                    done.append(r["path"])
                    return 1
                q = [{"path": A}, {"path": B}]
                run = lambda q, play: _call(lambda: R.run_small_accounts(Dev(p), claim=lambda: q.pop(0) if q else None, release=lambda *a: None, play=play,
                                                                         on_ok=lambda *a: None, on_fail=lambda r, e: "fatal" if getattr(e, "untouched", 0) else "count",
                                                                         log=log, stopped=lambda: False, stop_all=lambda: None, boot_wait_s=0))
                run(q, play)
                p.cut = None
                for a in (A, B):
                    DL.unlock_account(a)
                run([{"path": B}, {"path": A2}], lambda d, r, p=p: put(p.data10, "之後打的") or 1)      # 沒有人看，又直接再跑一次
                have = p.everything()
                must = [f"{a} 打完" for a in done] + ([USER] if data else [])
                if any(m not in have for m in must) or (data and get(p.data10) != USER):
                    lost.append((exc.__name__, start, data, fail, i, must))
                n += 1
                if cnt[0] < i:
                    break
check(f"輪流換帳號：每個指令都試過斷線／強制結束（{n} 種），打完的進度和使用者的變動都還在", lost, [])

# ---------- 兩台一起跑：正常同步、存回失敗不可再領、這台的是舊存檔 ----------
pend = lambda: [(x["account"], x["from"], x["to"]) for x in M._pending_load()]
to = lambda src, dst, *accs: [{"account": a, "from": src, "to": dst} for a in accs]
BOTH_ARGV = {"訓練冒險": ["--devices", "iphone8,iphonexs"]}
two_dev = lambda name: (auto, {"ipad": None, "main16pm": None}) if name == "刷羈絆" else (CASES[name], {})
argv_of = lambda name: [] if name == "刷羈絆" else BOTH_ARGV.get(name, CASES[name].argv)
SKIP = lambda n: f"，跳過 {n} 個帳號（另一台打過、新存檔還沒同步過來；兩台都接上再開始）"


def event_on(dev):
    return Case(FE, ["--device", dev, "--stage", "xmas_king", "--account", A], [A], "活動冒險結束", None, lambda: setattr(BL, "play_stage", event_stage))


for name, case in CASES.items():
    run, extra = two_dev(name)
    first, second = case.names
    p8, p7 = phone(C), phone(C, host="iphonexs")
    last = run_main(run, {"iphone8": p8, "iphonexs": p7, **extra}, argv_of(name))
    check(f"{name}：兩台接著正常跑完：每個帳號只打一次、兩台資料夾一樣、沒有待同步、沒有誤停或誤判衝突",
          (sorted(PLAYED), [get(p8.folder(a)) == get(p7.folder(a)) == f"{a} 打完" for a in case.names], pend(), [x for x in LINES if "兩台都有還沒同步" in x], "停止" in last or "跳過" in last),
          (sorted([first, second]), [True, True], [], [], False))
    # iPhone 8 打完第一個帳號卻存不回；iPhone XS 等它失敗之後才開始換帳號
    p8, p7, failed = phone(C), phone(C, host="iphonexs"), threading.Event()
    LINK.update(iphone8=p8, iphonexs=p7)

    def no_save(acc):
        failed.set()
        raise RuntimeError("ssh 斷線")

    def late(path, real=p7.switch, **k):
        failed.wait(5)
        _sleep(0.1)
        return real(path, **k)
    p8.saveback, p7.switch = no_save, late
    last = run_main(run, {"iphone8": p8, "iphonexs": p7, **extra}, argv_of(name))
    bad = get(p8.state)
    check(f"{name}：兩台、iPhone 8 存回失敗：這一輪 iPhone XS 不可以再領到同一個帳號（它的是舊存檔）；記錄留著、沒有待同步",
          (PLAYED.count(bad), get(p8.data10), [x for x in pend() if x[0] == bad], "打完了但存回失敗" in last), (1, f"{bad} 打完", [], True))
    # 這台的是舊存檔：跳過，換下一個
    p8 = phone(C)
    last = run_main(case, {"iphone8": p8}, pending=to("iphonexs", "iphone8", first))
    check(f"{name}：第一個帳號在另一台打過、還沒同步過來 -> 跳過它、打第二個，帳本沒寫失敗，最後一行看得到跳過幾個",
          (PLAYED, get(p8.folder(first)), SKIP(1) in last, "停止" in last, bool(re.search(r'failed|"error": "', str(ledgers(case.mod)))), any(f"跳過 {first}" in x for x in LINES), held()),
          ([second], f"{first} 存好的", True, False, False, True, []))
    p8 = phone(C)
    before = snap(p8)
    last = run_main(case, {"iphone8": p8}, pending=to("iphonexs", "iphone8", first, second))
    check("　兩個都是舊的：都跳過就結束（不會一直領），手機完全沒動", (PLAYED, SKIP(2) in last, snap(p8) == before, [c for c in CMDS if c in ("KILL", "LAUNCH")]), ([], True, True, []))
    p8, p7 = phone(C), phone(C, host="iphonexs")
    put(p7.folder(first), "另一台的新進度")
    last = run_main(run, {"iphone8": p8, "iphonexs": p7, **extra}, argv_of(name), pending=to("iphonexs", "iphone8", first))
    check("　兩台都接上：開始換帳號前先補同步，用新的存檔打，不跳過", ("另一台的新進度" in [d for _, d in STARTS], [x for x in CMDS if x in ("sync_pending", "KILL")][:1] == ["sync_pending"], "跳過" in last, pend()), (True, True, False, []))

# 自己挑帳號的兩支：存回失敗的帳號，挑的時候就要排除（上面靠整輪停止也擋得住，時間差擋不住）
reset()
CASES["刷羈絆"].patch()
got = FB.claim_account(["1 羈絆主力"], "iphone8")["path"]
R.save_failed("iphone8", phone(C), got, RuntimeError("x"), log)
FB.release_account(got, failed=True)
nxt = [(FB.claim_account(["1 羈絆主力"], d) or {}).get("path") for d in ("iphonexs", "iphone8")]
check("刷羈絆：存回失敗、歸還之後，兩台都領不到它", (got in nxt, nxt[1]), (False, None))
for a in S1:
    DL.unlock_account(a)
real_release, order = FB.release_account, []
FB.release_account = lambda path, failed: (order.append(path in R.NO_RECLAIM) if failed else None, real_release(path, failed))[1]
p = phone(C)
p.saveback = lambda acc: (_ for _ in ()).throw(RuntimeError("ssh 斷線"))
run_main(CASES["刷羈絆"], {"iphone8": p})
FB.release_account = real_release
check("　存回失敗：先登記不可再領、才歸還認領（另一台沒有空檔可以搶）", order, [True])
lim = Case(FB, [], S1, "刷羈絆結束", None, lambda: (CASES["刷羈絆"].patch(), put(FB.CONFIG, json.dumps({"mode": "semi", "account_group": "1 羈絆主力", "small_devices": ["iphone8", "iphonexs"], "round_limit": 1}))))
last = run_main(lim, {"iphone8": phone(C)}, pending=to("iphonexs", "iphone8", A))
check("刷羈絆：跳過的帳號不佔這一輪的名額（上限 1 個，照樣打下一個）", (PLAYED, SKIP(1) in last), ([B], True))
reset()
CASES["改暱稱"].patch()
R.save_failed("iphone8", phone(C), A, RuntimeError("x"), log)
_call(lambda: RN.phone_loop(Dev(phone(C, host="iphonexs"), "iphonexs"), False, None))
check("改暱稱：存回失敗的帳號，另一台不會領到", PLAYED, [B])
reset()
R.NO_RECLAIM.add(A)
n_claim = []
check("一直領到「不可再領」的帳號：不會沒完沒了", R.claim_free(lambda: n_claim.append(1) or ({"path": A} if len(n_claim) < 50 else None), lambda r: None, DL, "t", "iphone8") + (len(n_claim),), (None, [], 2))
for kw in (dict(limit=1), dict(once=True)):
    reset()
    M._pending_save(to("iphonexs", "iphone8", A))
    p = phone(C)
    ev, err = one(p, skip_stale=True, **kw)
    check(f"跳過的不算進 {'、'.join(kw)}：照樣打下一個；跳過的不歸還認領、不呼叫 on_fail", (ev, err, get(p.folder(B))), ([(B, True)], "", f"{B} 打完"))

# ---------- 指定帳號（單人活動、連線）：這台的是舊存檔就停。第一個就是正式 sync_pending.json 現在的情況 ----------
p8, p7 = phone(A), phone(C, host="iphonexs")
put(p8.folder(A), "換好的隊伍")
before = snap(p7)
last = run_main(event_on("iphonexs"), {"iphonexs": p7}, pending=to("iphone8", "iphonexs", A))
check("單人活動：iPhone 8 存回過、iPhone XS 沒同步到，iPhone XS 打同一個帳號 -> 停，手機完全沒動；最後一行寫得出原因",
      (PLAYED, snap(p7) == before, last, pend()), ([], True, f"===== 活動冒險結束（停止：iphonexs {KEY}：{A} 在另一台打過、新存檔還沒同步過來；兩台都接上再開始）=====", [(A, "iphone8", "iphonexs")]))
check("　勾了沿用也一樣停", (run_main(event_on("iphonexs"), {"iphonexs": p7}, event_on("iphonexs").argv + ["--keep-phone-save"], to("iphone8", "iphonexs", A)) == last, snap(p7) == before), (True, True))
last = run_main(event_on("iphonexs"), {"iphonexs": p7, "iphone8": p8}, pending=to("iphone8", "iphonexs", A))
check("　兩台都接上：先同步，iPhone XS 從換好的隊伍開打，打完兩台一樣", (STARTS, "停止" in last, get(p8.folder(A)), get(p7.folder(A)), pend()), ([("iphonexs", "換好的隊伍")], False, f"{A} 打完", f"{A} 打完", []))
real_pending, M.sync_pending = M.sync_pending, lambda *a, **k: (_ for _ in ()).throw(RuntimeError("同步壞了"))
p7 = phone(C, host="iphonexs")
last = run_main(event_on("iphonexs"), {"iphonexs": p7}, pending=to("iphone8", "iphonexs", A))
check("　補同步丟例外：不影響檢查，照樣停", (PLAYED, "還沒同步過來" in last), ([], True))
last = run_main(event_on("iphonexs"), {"iphonexs": p7})
check("　補同步丟例外、沒有待同步：照常打", (PLAYED, "停止" in last), ([A], False))
last = run_main(CASES["訓練冒險"], {"iphone8": phone(C)}, pending=to("iphonexs", "iphone8", A))
check("　訓練冒險也一樣：照常打其他帳號、跳過舊的", (PLAYED, SKIP(1) in last), ([B], True))
M.sync_pending = real_pending
p8, p7 = phone(C), phone(B, host="iphonexs")
before, real_stale = snap(p8), p8.stale_here
p8.stale_here = lambda a: a == A
last = run_main(coop, {"iphone8": p8, "iphonexs": p7})
check("連線：iPhone 8 的是舊存檔 -> 全部停、手機沒動、最後一行有原因", (PLAYED, snap(p8) == before, last),
      ([], True, f"===== 活動冒險結束（停止：iphone8 {KEY}：{A} 在另一台打過、新存檔還沒同步過來；兩台都接上再開始）====="))
for mode in ("stop", "keep", "overwrite"):
    reset()
    M._pending_save(to("iphonexs", "iphone8", A))
    p = phone(C)
    before = snap(p)
    try:
        r = p.switch(A, if_changed=mode)
    except M.PhoneSaveChanged as e:
        r = (e.stale, e.can_keep, snap(p) == before)
    check(f"switch（{mode}）遇到舊存檔：{'放行' if mode == 'overwrite' else '停、不動手機'}", r, False if mode == "overwrite" else (True, False, True))

# 兩邊都待同步：接上兩台也不會自動同步，不可以叫人「兩台都接上再開始」
conflict = to("iphonexs", "iphone8", A) + to("iphone8", "iphonexs", A)
for mode in ("stop", "keep"):
    reset()
    M._pending_save(conflict)
    p = phone(C)
    before = snap(p)
    try:
        r = p.switch(A, if_changed=mode)
    except M.PhoneSaveChanged as e:
        r = (e.stale, e.both, e.can_keep, e.short, "兩台都接上再開始" in e.short + e.hint + str(e), snap(p) == before)
    check(f"兩邊都待同步（{mode}）：停、原因寫要人工確認、不叫人接上兩台", r, (True, True, False, f"{A} 兩台都有還沒同步的進度，分不出哪一份是新的，需要人工確認", False, True))
p8, p7 = phone(C), phone(C, host="iphonexs")
last = run_main(event_on("iphone8"), {"iphone8": p8, "iphonexs": p7}, pending=conflict)
check("　單人活動、兩台都接著：停、最後一行寫原因，待同步兩筆都留著", (PLAYED, f"{KEY}：{A} 兩台都有還沒同步的進度" in last, len(pend())), ([], True, 2))
last = run_main(CASES["訓練冒險"], {"iphone8": phone(C)}, pending=conflict + to("iphonexs", "iphone8", B))
check("　輪流的：跳過，最後一行寫其中幾個要人工確認", (PLAYED, "，跳過 2 個帳號（另一台打過" in last, "其中 1 個兩台都有還沒同步的進度，需要人工確認）=====" in last), ([], True, True))
p8, p7 = phone(C), phone(C, host="iphonexs")
put(p8.folder(A), "確認過是新的")
last = run_main(event_on("iphonexs"), {"iphone8": p8, "iphonexs": p7}, pending=[x for x in conflict if x["from"] != "iphonexs"])
check("　照 PITFALLS 的解法刪掉舊的那一筆：兩台接上就自動同步、用新的打", (STARTS, pend()), ([("iphonexs", "確認過是新的")], []))

# ---------- 存回之後、同步完成之前被強制結束：待同步要已經記下來 ----------
for live in (False, True):
    for at in ("sync", "on_ok"):
        reset()
        p, q = phone(C), [{"path": A}]

        def die(*a, **k):
            raise Killed()
        _call(lambda: R.run_small_accounts(Dev(p), claim=lambda: q.pop(0) if q else None, release=lambda *a: None, play=lambda d, r: put(p.data10, "打完") or 1,
                                           on_ok=die if at == "on_ok" else lambda *a: None, on_fail=lambda *a: "count", log=log, stopped=lambda: False, stop_all=lambda: None,
                                           sync=die, boot_wait_s=0, keep=(lambda: True) if live else None))
        DL.unlock_account(A)
        check(f"存回完（{'開著存回' if live else '關遊戲存回'}）、在 {at} 被強制結束：已經記了待同步", (get(p.folder(A)), pend()), ("打完", [(A, "iphone8", "iphonexs")]))
reset()
p = phone(A, USER)
p.cut = lambda cmd: (_ for _ in ()).throw(RuntimeError("斷線")) if "存回前" in cmd else None
_call(lambda: p.saveback(A))
check("沒有真的存回：不可以記待同步（2026-11-30）", (get(p.folder(A)), pend()), (f"{A} 存好的", []))

# ---------- 兩台接著跑：iPhone 8 打 A，第 i 個指令被強制結束／斷線；之後 iPhone XS 打 A、再回 iPhone 8 換 A（2026-12-14 複審） ----------
# 不可以發生：iPhone XS 拿舊存檔打，而且回 iPhone 8 時沒有停下來（iPhone 8 的新進度只剩備份）。


def queue_run(p, play, **kw):
    q = [{"path": A}]
    return _call(lambda: R.run_small_accounts(Dev(p, p.host), claim=lambda: q.pop(0) if q else None, release=lambda *a: None, play=play, on_ok=lambda *a: None,
                                              on_fail=lambda r, e: "fatal" if getattr(e, "untouched", 0) else "count", log=log, stopped=lambda: False, stop_all=lambda: None, boot_wait_s=0, **kw))


for live in (False, True):
    for how in ("強制結束", "斷線一次", "斷線到底"):
        lost, n = [], 0
        for i in range(1, 80):
            reset()
            p8, p7, cnt, at, start = phone(C), phone(C, host="iphonexs"), [0], [], []

            def cut(cmd, i=i, how=how, cnt=cnt, at=at):
                cnt[0] += 1
                if cnt[0] == i or (how == "斷線到底" and cnt[0] > i):
                    at.append(cmd[:80])
                    raise Killed() if how == "強制結束" else RuntimeError("ssh 斷線")

            def play8(d, r, at=at, p8=p8):
                put(p8.data10, "iPhone 8 的新進度")
                return 1

            def play7(d, r, p7=p7, start=start):
                start.append(get(p7.data10))
                put(p7.data10, start[0] + "＋iPhone XS")
                return 1
            p8.cut = cut
            queue_run(p8, play8, **({"keep": lambda: True} if live else {}))
            p8.cut = None
            DL.unlock_account(A)
            if cnt[0] < i:
                break
            if "iPhone 8 的新進度" not in p8.everything():          # 還沒打就斷了
                continue
            n += 1
            R.sync_before(log)
            queue_run(p7, play7)
            stopped8 = _call(lambda: p8.switch(A))
            if start and "iPhone 8 的新進度" not in start[0] and not stopped8:
                lost.append((i, at[0]))
        check(f"兩台接著跑（{'開著存回' if live else '關遊戲存回'}、{how}，{n} 個斷點）：沒有一個會讓 iPhone 8 的新進度被舊的蓋掉還不停", (lost, n > 3), ([], True))

# ---------- 關遊戲沒關掉：不覆蓋、不存回 ----------
for mode in ("stop", "keep", "overwrite"):
    reset()
    p = phone(A, USER if mode == "keep" else None)
    p.stuck, before = True, get(p.data10)
    try:
        r = p.switch(A if mode == "keep" else B, if_changed=mode)
    except M.PhoneSaveChanged as e:
        r = e.untouched
    check(f"killall 沒有作用（{mode}）：不覆蓋、記錄不變、試了 {M.Phone(p.host).KILL_TRIES} 次", (r, get(p.data10), get(p.state), CMDS.count("KILL"), any("cp -p" in c for c in CMDS), CMDS.count("LAUNCH")),
          (True, before, A, 5, False, int(mode == "stop")))       # 原本開著的遊戲叫回來（它可能其實關掉了，只是查不出來）
reset()
p = phone(A, USER)
p.stuck = True
r = _call(lambda: p.saveback(A))
check("　存回也一樣：丟例外，帳號資料夾、待同步都沒動", (r.startswith("RuntimeError: 遊戲關不掉"), get(p.folder(A)), pend()), (True, f"{A} 存好的", []))
for what, ps in (("ps 沒有輸出", ""), ("ps 失敗", "__me=500 rc=1\n"), ("清單裡沒有自己", "    1 Ss /sbin/launchd\n__me=500 rc=0\n"), ("輸出被切斷", "    1 Ss /sbin/launchd\n  500 Ss sh\n")):
    p, real = phone(A), Phone.sh
    p.sh = lambda cmd, check=True, p=p, ps=ps: ps if cmd.startswith("ps ") else real(p, cmd, check)
    r = _call(lambda: p.switch(B))
    check(f"　{what}：不知道關了沒有，當成沒關，停", (r.startswith("PhoneSaveChanged"), get(p.data10), get(p.state)), (True, f"{A} 存好的", A))
p = phone(A)
kills = []
p.kill_game = lambda: kills.append(1) or setattr(p, "open", len(kills) < 2)
check("第一次沒關掉、第二次關掉了：照常換", (p.switch(B), get(p.data10), len(kills)), (False, f"{B} 存好的", 2))
ps = lambda row: M.game_in_ps(f"    1 Ss   /sbin/launchd\n  500 Ss   -sh\n{row}\n__me=500 rc=0\n")
check("ps 的每一種寫法：完整路徑、只剩名字、括號（正在結束）都算還在；殭屍、別的程式不算",
      [ps(x) for x in (f"59264 S    {GAME_PS}", "59264 R    monsterstrikeTW", "59264 ?E   (monsterstrikeTW)", "59264 Z    (monsterstrikeTW)", "59264 Z    <defunct>",
                       "59264 S    /x/monsterstrikeTW.app/PlugIns/Widget", "59264 S    grep monsterstrikeTW2", "59264 S    /usr/bin/monsterstrike")],
      [True, True, True, False, False, False, False, False])
check("　少了 stat 那一欄：看不出是不是殭屍，當成還在", [ps(x) for x in (f"59264      {GAME_PS}", "59264 monsterstrikeTW", "59264 (monsterstrikeTW)", "59264", "59264 <defunct>")], [True, True, True, False, False])

# ---------- 沿用開著的遊戲（連線），之後打輸：換別的帳號不會誤停 ----------
reset()
p, q = phone(A), [{"path": A}]
# 這裡的假程序（game_proc＝"1 x"、ps 沒有 lstart）不會讓 kept 記到 pid＋啟動時間（舊格式）：換帳號時不會「先存回再換」。
# 「同一個程序、同一個帳號先存回再換」的行為在 tools/test_kept_saveback.py 測。
check("（前提）遊戲留著、可以沿用", p.keep_open(A, p.game_proc()), True)


def lose(d, r):
    PLAYED.append(r.get("resumed"))
    put(p.data10, "打輸留下的")
    raise RuntimeError("打輸")


R.run_small_accounts(Dev(p), claim=lambda: q.pop(0) if q else None, release=lambda *a: None, play=lose, on_ok=lambda *a: None, on_fail=lambda r, e: "fatal", log=log,
                     stopped=lambda: False, stop_all=lambda: None, boot_wait_s=0, keep=lambda: True, once=True)
r = _call(lambda: p.switch(B))
check("沿用的遊戲打輸離開後沒有人動過：換 B 不誤停，打輸那份有備份", (PLAYED, r, get(p.data10), "打輸留下的" in p.everything()), ([True], "", f"{B} 存好的", True))

# ---------- 備份只留 200 份：照檔名時間，不照修改時間；不是自動備份的不刪 ----------
for folder, how, keep in (("bak", lambda p: p.saveback(A), 200), ("bak", lambda p: p.save_live(A, p.game_proc()), 200), ("unsure", lambda p: p.backup_unsure(A), 100)):
    reset()
    p = phone(A, USER)
    d = os.path.join(p.root, folder)
    os.makedirs(d, exist_ok=True)
    for i in range(keep):
        put(os.path.join(d, f"20261213-{i:06d}_{'data10' if i % 2 else '存回前_x'}.bin"), f"x{i}")
    put(os.path.join(d, "使用者自己放的.bin"), "手動")
    put(os.path.join(d, "1 備份 20261213-000000.bin"), "手動2")
    src, what = (p.data10, USER) if folder == "unsure" else (p.folder(A), f"{A} 存好的")
    os.utime(src, (time.time() - 30 * 86400,) * 2)
    how(p)
    have = [get(os.path.join(d, f)) for f in os.listdir(d)]
    check(f"備份滿 {keep} 份（{folder}）：剛做的留著（就算修改時間很舊），刪掉的是檔名最舊的那份，手動放的不刪",
          (what in have, "x0" in have, "x1" in have, "手動" in have and "手動2" in have, len(have)), (True, False, True, True, keep + 2))

# ---------- crawl：出錯後換下一個、存回失敗、舊存檔 ----------


def crawl(p, accs, look=None, one=None, pending=()):
    reset()
    M._pending_save(list(pending))
    M.DEFAULT, M.STATE, M.log, M.sh = p, p.state, log, p.sh
    for n in ("switch", "saveback", "kill_game", "launch_game"):
        setattr(M, n, getattr(p, n))
    CR.OUT, CR.SHOTS = os.path.join(TMP, f"crawl{len(os.listdir(TMP))}.json"), TMP
    real, CR.look = (CR.look, CR.crawl_one), look or CR.look
    try:
        return _call(lambda: CR.main(list(accs)))
    finally:
        CR.look = real[0]


p, seen = phone(C), []


def broken_look(tag):
    seen.append(get(p.state))
    put(p.data10, "登入後遊戲自己寫的")
    raise RuntimeError("截圖失敗")


r = crawl(p, [A, B, A2], broken_look)
check("crawl：讀一個帳號出錯 -> 下一個不誤停，三個都試過；記錄有刪、有離開紀錄", (r, seen, os.path.exists(p.state), p._left().get("account"), "停止" in LINES[-1]), ("", [A, B, A2], False, A2, False))
top = [{"text": "A01", "x": 0.1, "y": 0.09, "px": 40, "py": 60}, {"text": "130", "x": 0.5, "y": 0.1, "px": 190, "py": 70}, {"text": "階級", "x": 0.4, "y": 0.1, "px": 150, "py": 70}]
p, seen = phone(C), []
p.saveback = lambda acc: (_ for _ in ()).throw(RuntimeError("ssh 斷線\n第二行"))
r = crawl(p, [A, B], lambda tag: seen.append(get(p.state)) or put(p.data10, "登入後的進度") or ("x.png", top))
check("crawl：存回失敗 -> 停、記錄留著、沒有離開紀錄、進度還在，最後一行有原因",
      (r, set(seen), os.path.exists(p.state) and get(p.state), p._left(), get(p.data10), LINES[-1].startswith("完成：") and f"（停止：iphone8 {A} 登入了但存回失敗" in LINES[-1]), ("", {A}, A, {}, "登入後的進度", True))
p, seen = phone(C), []
r = crawl(p, [A, B], broken_look, pending=to("iphonexs", "iphone8", A))
check("crawl：這台的是舊存檔 -> 跳過、讀下一個，最後一行寫跳過幾個", (r, seen, "，跳過 1 個帳號" in LINES[-1], "停止" in LINES[-1]), ("", [B], True, False))
p = phone(C, USER)
r = crawl(p, [A, B])
check("crawl：手機上有變動 -> 最後一行有原因", (r, f"（停止：iphone8 {KEY}：{C} 在上次存回後有變動" in LINES[-1]), ("", True))

# ---------- 指揮艙讀最後一行：只有跳過不是停止；跳過＋停止讀得出是哪一台 ----------


def summary(last):
    f = os.path.join(TMP, "round2.log")
    put(f, "".join(f"[2026-12-14 05:00:00] {x}\n" for x in ["===== 訓練冒險開始：iphone8 =====", f"[iphone8] 跳過 {A}：這次沒有覆蓋手機上的存檔，也沒有開打", last]))
    r = W.run_summary(f, False)
    return r["stop_code"], [(x["device"], x["account"]) for x in r["stops"]], r["fail"]


reset()
R.note_skip("iphone8", A, RuntimeError("x"), log)
check("指揮艙：只有跳過 -> 不算停止、不算失敗", summary(R.end_line("訓練冒險結束")), ("", [], 0))
R.note_untouched("iphonexs", M.PhoneSaveChanged("x", short=f"{B} 在上次存回後有變動"), log)
check("指揮艙：跳過＋iPhone XS 停 -> 停的是 iPhone XS", summary(R.end_line("訓練冒險結束")), (W.STOP_PHONE_SAVE, [("iphonexs", B)], 0))

# ---------- 改暱稱：離開紀錄的帳號跟著改名 ----------
p = phone("", USER)
p._write_left(A, "abc")
p.rename_left(A, NEW[A])
p.rename_left(B, NEW[B])
check("帳號資料夾改名：離開紀錄跟著改，雜湊不變；別的帳號不動", (p._left()["account"], p._left()["sha"]), (NEW[A], "abc"))

# ---------- msctl 指令列、crawl ----------
p = phone(C, USER)
M.switch, M.saveback, M.kill_game, M.DEFAULT, M.STATE = p.switch, p.saveback, p.kill_game, p, p.state
for args, word in ((["switch", A], "--overwrite"), (["switch", "--help"], "用法"), (["switch"], "用法"), (["switch", A, "--overwite"], "用法"), (["switch", A, B], "用法"), (["switch", ""], "用法"),
                   (["switch", "--overwrite"], "用法"), (["saveback", "--help"], "不用參數"), (["kill", "x"], "不用參數")):
    before = snap(p)
    r = _call(lambda: M.main(args))
    check(f"msctl.py {args}：非 0 離開、什麼都沒動", (r.startswith("SystemExit") and word in r, snap(p) == before), (True, True))
check("msctl.py switch --overwrite：備份後換", (_call(lambda: M.main(["switch", A, "--overwrite"])), get(p.data10), get(p.state), USER in p.everything()), ("", f"{A} 存好的", A, True))
p = phone(C, USER)
M.switch, M.kill_game, M.DEFAULT, M.STATE = p.switch, p.kill_game, p, p.state
M.log = log
CR.OUT, CR.SHOTS, before = os.path.join(TMP, "crawl.json"), TMP, snap(p)
check("crawl：手機上有變動 -> 停、不關遊戲、不換下一個；參數打錯不開始", (_call(lambda: CR.main([A, B])), snap(p) == before, os.path.exists(CR.OUT), _call(lambda: CR.main(["--help"])).startswith("SystemExit")), ("", True, False, True))

# ---------- 參數防呆：main 的第一個動作 ----------
import farm_373, farm_fight, farm_fujin, farm_library, farm_reizetsu, farm_zen  # noqa: E401,E402
OLD = (farm_373, farm_fight, farm_fujin, farm_library, farm_reizetsu, farm_zen)
NEWS = {m.__name__: m for m in (FB, FC, FE, FT, FL, GS, HC, RN)}


class Touched(Exception):
    pass


def forbid(*a, **k):
    raise Touched(f"檢查參數之前就動了：{a}")


def try_main(mod, argv):
    """每個會有副作用的入口都換成絆線，再叫 main。"""
    saved = (subprocess.run, os.remove, threading.Thread, R.open_devices, os.makedirs)
    subprocess.run = os.remove = threading.Thread = R.open_devices = os.makedirs = forbid
    real_log, mod.log = getattr(mod, "log", None), forbid
    sig, __import__("signal").signal = __import__("signal").signal, forbid
    sys.argv = [mod.__name__ + ".py", *argv]
    try:
        return _call(mod.main)
    finally:
        subprocess.run, os.remove, threading.Thread, R.open_devices, os.makedirs = saved
        mod.log = real_log
        __import__("signal").signal = sig


VAL = {"farm_coop": "--plan", "farm_event": "--account", "farm_training": "--devices", "friend_links": "--only", "gacha_signin": "--phones", "hero_check": "--only", "rename_accounts": "--only"}
for name, mod in NEWS.items():
    bad = [["--help"], ["-h"], ["—once"], ["--onec"], ["help"], [""], ["--once=1"]]
    if name in VAL:
        bad += [[VAL[name]], [VAL[name], ""], [VAL[name], "--once"], [VAL[name], "—once"], [VAL[name], "x", "y"], [VAL[name], "x", VAL[name], "y"]]
    got = {str(b): try_main(mod, b) for b in bad}
    check(f"{name}：{len(bad)} 種打錯的參數都不啟動，而且是第一個動作", [k for k, v in got.items() if not v.startswith("SystemExit")], [])
    r = try_main(mod, (["--stage", "roa", "--account", A] if mod is FE else []) + ["--keep-phone-save"])
    check(f"{name}：--keep-phone-save {'認得' if mod is FE else '拒絕並說明原因'}", ("單人活動" in r and r.startswith("SystemExit")) if mod is not FE else "不認得" not in r, True)
for mod in OLD:
    got = [try_main(mod, b) for b in (["--help"], ["-h"], ["abc"], ["3", "4"], ["0"], [""], ["—3"], ["--keep-phone-save"])]
    check(f"{mod.__name__}：不是場數就不啟動", [x for x in got if not x.startswith("SystemExit")], [])
check("farm_event：沒給關卡、帳號不存在、帳號空白都不啟動", [try_main(FE, b).startswith("SystemExit") for b in ([], ["--account", A], ["--stage", "roa", "--account", "沒有"], ["--stage", "roa", "--account", ""])], [True] * 4)

# ---------- 正常啟動不可以被擋：指揮艙真的組出來的參數、各腳本說明裡的用法 ----------
SENT = []
import http.client  # noqa: E402
from http.server import ThreadingHTTPServer  # noqa: E402
_names = [x for x in dir(W) if x.isupper() and isinstance(getattr(W, x), str) and os.path.isabs(getattr(W, x)) and getattr(W, x).endswith((".log", ".stop", ".pause", ".json"))]
for x in _names:
    if x != "BOND_ACCOUNTS":
        setattr(W, x, os.path.join(TMP, "w_" + x + os.path.splitext(getattr(W, x))[1]))
W.BOND_ACCOUNTS = ACC
W.subprocess = types.SimpleNamespace(Popen=lambda args, **k: SENT.append([str(a) for a in args[1:]]) or types.SimpleNamespace(poll=lambda: 0), DEVNULL=-3,
                                     run=lambda *a, **k: types.SimpleNamespace(stdout="" if k.get("text") else b"", stderr="", returncode=1))
W.accounts_busy = W.device_users = lambda: {}
W.busy_msg = lambda *a, **k: None
W.gacha_active = lambda *a: True
W.stage_ended = lambda *a, **k: False
W.phone_state = lambda instance: {"drivable": True, "locked": False}      # 指揮艙啟動前會查 iPad 狀態：假的，可以操作
W.PL.connect = lambda name, **k: (True, "")                               # 只用主手機的任務會先連主手機：假的，連上了
W.usb_ids = lambda: list(W.BOND_DEVICE_UDIDS.values())                    # 刷羈絆啟動前會看小帳手機有沒有接
W.battle_accounts = lambda: [{"path": A, "name": "A01", "rank": 130, "busy": ""}]
srv = ThreadingHTTPServer(("127.0.0.1", 0), W.ConsoleHandler)
threading.Thread(target=srv.serve_forever, daemon=True).start()


def post(path, body):
    c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=10)
    c.request("POST", path, json.dumps(body).encode("utf-8"), {"Content-Type": "application/json"})
    out = json.loads(c.getresponse().read().decode("utf-8"))
    c.close()
    n0 = len(SENT)
    return out, n0


solo = {"stage": "event:maou", "runs": 2, "account": B}
two = {"host": "iphonexs", "accounts": {"iphone8": A, "iphonexs": B}, "two": True}
jobs = [("/api/battle/start", dict(solo, device=d, **kw)) for d in ("iphone8", "iphonexs", "main16pm", "ipad") for kw in ({}, {"semi": True})]
jobs += [("/api/battle/start", dict(solo, device="iphone8", account="best")), ("/api/battle/start", dict(solo, device="iphone8", keep_phone_save=True)),
         ("/api/event/start", {"device": "iphone8", "plan": {"maou": 2, "roa": 1}, "account": A})]
jobs += [("/api/battle/start", dict(solo, coop=dict(two, **kw))) for kw in ({}, {"dry": True}, {"two": False, "main": False}, {"two": False, "host": "ipad"})]
jobs += [("/api/training/start", dict(devices=d, **kw)) for d in (["iphone8"], ["ipad", "iphone8", "iphonexs", "main16pm"]) for kw in ({}, {"once": True}, {"ss": False}, {"ss": "stage2"})]
jobs += [("/api/bond/start", kw) for kw in ({}, {"once": True})] + [("/api/hero/start", {})]
jobs += [("/api/gacha/start", dict(phones=ph, **kw)) for ph in (["iphone8"], ["iphone8", "iphonexs"]) for kw in ({}, {"draw": False}, {"rewards": False, "draw": False})]
out = [(path, body, post(path, body)[0]) for path, body in jobs]
check(f"指揮艙每一種「開始」都有啟動（{len(jobs)} 種）", ([(a, b, c) for a, b, c in out if not c.get("ok")], len(SENT)), ([], len(jobs)))
srv.shutdown()
srv.server_close()
bad = []
for script, *argv in SENT:
    mod = NEWS[os.path.basename(script)[:-3]]
    r = _call(lambda: mod.check_args(argv))
    if r:
        bad.append((mod.__name__, argv, r))
    if mod is FE and "--plan" not in argv:
        bad.append(("沒有 --plan", argv))
check("　組出來的參數每支腳本都收", bad, [])
check("　涵蓋指揮艙會啟動的每一支（farm_bond、coop、event、training、gacha、hero）", sorted({os.path.basename(x[0])[:-3] for x in SENT}),
      ["farm_bond", "farm_coop", "farm_event", "farm_training", "gacha_signin", "hero_check"])
for mod in OLD:
    for argv in (["1"], ["5"], ["99"], []):       # start_farm_proc：str(runs)
        bad += [x for x in [_call(lambda: __import__("ms.core.cli", fromlist=["x"]).check_runs(argv))] if x]
check("　舊腳本的場數都收", bad, [])
import shlex  # noqa: E402
bad, n = [], 0
for name, mod in NEWS.items():
    for line in re.findall(rf"^\s*python3 {name}\.py(.*)$", mod.__doc__, re.M):
        argv = shlex.split(re.split(r"\s{2,}|　", line)[0])       # 用兩格以上空白隔開的是說明
        argv = [w.strip("[]") for w in argv]
        r = _call(lambda: mod.check_args(argv))
        n += 1
        if r:
            bad.append((name, argv, r))
check(f"說明裡寫的 {n} 種用法都收", (bad, n > 20), ([], True))

# ---------- 兩邊的格式要對得上：真的停下來寫的日誌 → 指揮艙讀得出哪一台、手機上是哪個帳號、能不能沿用 ----------


def stopped_summary(p, acc, synced=False):
    """換帳號被擋 → 照腳本的寫法寫日誌 → 指揮艙 run_summary 讀出來的 (裝置, 帳號, 能不能沿用)。"""
    reset()
    if synced:                      # 另一台打過、已經同步過來，手機上又有變動
        p.sh(f"mkdir -p {M.q(M.BACKUP)} && cp -p {M.q(M.ACCOUNTS + '/' + acc + '/data10.bin')} {M.q(M.BACKUP + '/29991231-000000_同步前_' + acc.replace('/', '_') + '.bin')}")
    try:
        p.switch(acc)
    except M.PhoneSaveChanged as e:
        R.note_untouched("iphone8", e, log)
    f = os.path.join(TMP, "round.log")
    put(f, "".join(f"[2026-12-14 05:00:00] {x}\n" for x in ["===== 訓練冒險開始：iphone8 =====", *LINES, R.end_line("訓練冒險結束")]))
    r = W.run_summary(f, False)
    return r["stop_code"], [(x["device"], x["account"], x["can_keep"]) for x in r["stops"]]


p = phone("", USER)
p._write_left(C, "打輸時的雜湊")
cut = phone(A, USER)
cut.cut = lambda cmd: (_ for _ in ()).throw(RuntimeError("iphone8 指令失敗：test\nkex_exchange"))
CHANGED, UNCHECKED = W.STOP_PHONE_SAVE, W.STOP_PHONE_UNCHECKED      # 指揮艙把「沒查成功」分開算：照它現在的名字，不寫死
stuck = phone(C)
stuck.stuck = True
for what, args, want, *code in (("就是這個帳號", (phone(A, USER), A), (A, True)), ("記錄是別的帳號：指到手機上那個帳號", (phone(C, USER), A), (C, True)),
                         ("離開紀錄是別的帳號", (p, A), (C, True)), ("不知道是哪個帳號：不亂寫帳號", (phone("", USER), A), ("", True)),
                         ("兩台都有新的：不叫人沿用", (phone(A, USER), A, True), (A, False)), ("斷線查不出來", (cut, A), (A, False), UNCHECKED), ("遊戲關不掉", (stuck, A), (A, False), UNCHECKED)):
    check(f"指揮艙讀得懂停止原因：{what}", stopped_summary(*args), ((code or [CHANGED])[0], [("iphone8", *want)]))

check("絆線：整支測試沒有想碰真的手機", no_phone.HITS, [])
print(f"\n{'ALL TESTS PASSED' if not FAILS else str(len(FAILS)) + ' 項失敗：' + '、'.join(FAILS)}")
sys.stdout.flush()
os._exit(1 if FAILS else 0)          # 有監看用的背景執行緒，直接結束
