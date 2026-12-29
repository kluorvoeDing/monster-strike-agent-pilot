"""
刷羈絆：沒有主帳（主手機）也能跑、共用出手引擎、SHORT CUT 走錯關、iPhone XS 當小帳（2026-12-22 使用者更正需求）。

  python3 tools/test_bond_nomain.py
"""
import os
import tempfile
TMP = tempfile.mkdtemp(prefix="ms_test_")
for _k in ("MS_LOCK_DIR", "MS_SHOTS_DIR", "MS_TEAM_DIR", "MS_CONSOLE_DATA"):   # 不寫進正式的鎖、紀錄、帳本；要在 import 專案模組之前
    os.environ[_k] = os.path.join(TMP, _k)
    os.makedirs(os.environ[_k], exist_ok=True)
os.environ["MS_ORB_LEDGER"], os.environ["MS_RANK_FILE"] = os.path.join(TMP, "orbs.json"), os.path.join(TMP, "ranks.json")
import datetime
import json
import sys
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "tools"), ROOT]
import no_phone  # noqa: E402
no_phone.install()
import farm_bond as FB  # noqa: E402
from ms.core import devices as D  # noqa: E402
from ms.screens import common as S  # noqa: E402

FIX = os.path.join(ROOT, "tools", "fixtures")
FAILS, LOGS = [], []
FB.log = LOGS.append


def check(name, cond, detail=""):
    print(("ok  " if cond else "FAIL"), name, "" if cond else detail)
    if not cond:
        FAILS.append(name)


def load(path, dev=None):
    """辨識結果 → 遊戲座標（dev 給了就用那台的 rect 換算）。"""
    it = json.load(open(os.path.join(FIX, path), encoding="utf-8"))
    it = it if isinstance(it, list) else it["items"]
    if not dev:
        return it
    x0, y0, x1, y1 = D.GAME_RECTS[dev]
    return [dict(i, x=(i["x"] - x0) / (x1 - x0), y=(i["y"] - y0) / (y1 - y0)) for i in it if x0 <= i["x"] <= x1]


# ======================================================================= A. 主帳可有可無
def room(main=True, smalls=(), **kw):
    (FB.NO_MAIN.clear if main else FB.NO_MAIN.set)()
    (FB.MAIN_ACTIVE.set if main else FB.MAIN_ACTIVE.clear)()
    FB.ACTIVE_SMALLS.clear()
    FB.ACTIVE_SMALLS.update(smalls)
    FB.ROOM.update({"id": 5, "players": 4, "entered": {d: 5 for d in smalls}, "main_used": 5}, **kw)
    FB.TEAM["small_names"] = {"iphone8": "A05", "iphonexs": "A10"}


now = time.time()
room(False, ["iphone8"])
check("沒有主帳、1 台小帳：1 人加入就開始", FB.host_expected({"lobby_t0": now}) == 1, FB.host_expected({"lobby_t0": now}))
room(False, ["iphone8", "iphonexs"])
check("沒有主帳、2 台小帳：等 2 人", FB.host_expected({"lobby_t0": now}) == 2)
check("沒有主帳、2 台小帳：等太久 -> 1 人就開始", FB.host_expected({"lobby_t0": now - FB.HOST_WAIT_S - 1}) == 1)
room(False, [])
check("沒有主帳、小帳都在換帳號：至少等 1 人（不會 0 人開始）", FB.host_expected({"lobby_t0": now - 999}) == 1)
room(True, ["iphone8"])
check("有主帳：照舊等 2 人", FB.host_expected({"lobby_t0": now}) == 2)
for main, sm, want in ((False, ["iphone8"], 2), (False, ["iphone8", "iphonexs"], 3), (True, ["iphone8"], 3), (True, ["iphone8", "iphonexs"], 4)):
    room(main, sm)
    FB.new_room()
    check(f"開房預估人數：主帳 {main}、小帳 {len(sm)} 台 -> {want}", FB.ROOM["players"] == want, FB.ROOM["players"])

room(False, ["iphone8"], players=2)
check("2 人房的設定槽位：房主 1、3，加入者 2、4", FB.room_slots("host") == [1, 3] and FB.room_slots("small") == [2, 4], (FB.room_slots("host"), FB.room_slots("small")))
rn = FB.role_names()
check("沒有主帳：角色名單沒有 main", set(rn) == {"small:iphone8", "host"}, rn)
K = "K2（道具全開好嗎）"
dd = lambda names, players: S.deduce_slots(names, FB.role_names(), players=players)
for names in ({1: K, 2: "A05", 3: K, 4: "A05"}, {1: K, 2: "A05", 3: K}, {1: K, 2: "A05"}, {2: "A05"}, {}):
    r = dd(names, 2)
    check(f"2 人房讀到 {sorted(names)} 格：房主 1、3，小帳 2、4", r == {"host": [1, 3], "small:iphone8": [2, 4]}, r)
r = dd({1: K, 2: K, 3: "A05", 4: "A05"}, 2)
check("2 人房讀到的名字和預設不一樣 -> 照讀到的", r == {"host": [1, 2], "small:iphone8": [3, 4]}, r)
room(False, ["iphone8", "iphonexs"], players=3)
check("3 人房沒有主帳：房主 1、4，小帳沒有固定位置（看名字）", FB.room_slots("host") == [1, 4] and FB.room_slots("small") == [], FB.room_slots("small"))
r = dd({1: K, 2: "A10", 3: "A05", 4: K}, 3)
check("3 人房沒有主帳：照名字分", r == {"host": [1, 4], "small:iphone8": [3], "small:iphonexs": [2]}, r)
r = dd({1: K, 2: "A10", 3: "A05"}, 3)
check("3 人房沒有主帳：第 4 格沒讀到 -> 房主補的", r.get("host") == [1, 4], r)
r = dd({1: K, 2: "A10", 4: K}, 3)
check("3 人房沒有主帳：一個小帳沒讀到 -> 剩下那格", r.get("small:iphone8") == [3], r)
room(True, ["iphone8"], players=3)
check("有主帳 3 人房：照舊 房主 1、4／主帳 3／小帳 2", FB.room_slots("host") == [1, 4] and FB.room_slots("main") == [3] and FB.room_slots("small") == [2])
check("有主帳：角色名單有 main", "main" in FB.role_names())

# 帳本：沒有主帳刷過的，有主帳的一輪還要再刷（不受 4 小時冷卻）；沒有主帳的一輪算刷過。舊紀錄沒有欄位＝有主帳
TW = datetime.timezone(datetime.timedelta(hours=8))
ACC = {f"1 羈絆主力/A0{k}": {"path": f"1 羈絆主力/A0{k}", "id": str(k), "name": f"A0{k}"} for k in (1, 2, 3, 4)}
LED = {"2026-12-21": {"4": {"status": "done", "time": "22:30:00", "with_main": False}},
       "2026-12-22": {"1": {"status": "done", "time": "20:00:00"}, "2": {"status": "done", "time": "20:10:00", "with_main": False}}}
at = datetime.datetime(2026, 12, 22, 21, 0, tzinfo=TW)
plan = lambda t=at, **k: {r["path"][-3:]: r["status"] for r in FB.account_plan(ACC, LED, ["1 羈絆主力"], [], now=t, **k)}
check("有主帳的一輪（預設）：A01 刷過、A02 只在沒有主帳時刷過 -> 待刷", plan() == {"A01": "done", "A02": "todo", "A03": "todo", "A04": "todo"}, plan())
check("沒有主帳的一輪：A01、A02 都算刷過", plan(with_main=False) == {"A01": "done", "A02": "done", "A03": "todo", "A04": "todo"}, plan(with_main=False))
t2 = datetime.datetime(2026, 12, 22, 0, 30, tzinfo=TW)
check("昨晚沒有主帳刷的 A04：有主帳的一輪不受 4 小時限制", plan(t2)["A04"] == "todo", plan(t2))
check("昨晚沒有主帳刷的 A04：沒有主帳的一輪照樣冷卻", plan(t2, with_main=False)["A04"] == "cool", plan(t2, with_main=False))
# --no-cool（2026-12-30 使用者要求只跳過這一次）：昨晚剛刷過的可以刷，今天刷過的照樣不重刷；沒帶參數就是 4 小時
led3 = {"2026-12-21": {"1": {"status": "done", "time": "23:50:00"}}, "2026-12-22": {"3": {"status": "done", "time": "00:05:00"}}}
nc = lambda h: {r["path"][-3:]: r["status"] for r in FB.account_plan(ACC, led3, ["1 羈絆主力"], [], now=t2, cool_hours=h)}
check("4 小時規則：昨晚 23:50 刷的 A01 冷卻、今天刷的 A03 完成", (nc(4.0)["A01"], nc(4.0)["A03"]) == ("cool", "done"), nc(4.0))
check("跳過 4 小時規則：A01 可以刷，今天刷過的 A03 不重刷", (nc(0.0)["A01"], nc(0.0)["A03"]) == ("todo", "done"), nc(0.0))
check("平常啟動照舊 4 小時", FB.COOL_HOURS == [4.0], FB.COOL_HOURS)
FB.check_args(["--no-cool"]), FB.check_args(["--once", "--no-cool"])
row = next(r for r in FB.account_plan(ACC, LED, ["1 羈絆主力"], [], now=at) if r["path"].endswith("A02"))
check("名單列標出「今天只在沒有主帳時刷過」", row.get("solo") is True and row["time"] == "20:10:00", row)
json.dump(LED, open(FB.LEDGER, "w"))

# 主手機打不打得開
class Client:
    def __init__(self, states):
        self.states, self.calls, self.closed = list(states), [], []
    def status(self):
        return dict(self.states.pop(0) if len(self.states) > 1 else self.states[0])
    def call_tool(self, name, args=None):
        self.calls.append(name)
    def close(self, release=True):
        self.closed.append(release)


READY = {"drivable": True, "device_state": "ready"}
OFF = {"drivable": False, "device_state": "offline"}
REL = {"drivable": False, "released": True, "device_state": "released"}
REL_GONE = dict(REL, setup_blocked_on="not_connected")
WARM = {"drivable": False, "warming": True, "device_state": "reconnecting"}
LOCK = {"drivable": False, "setup_phase": "lock-wait", "device_state": "blocked"}
clock = [1000.0]
real_sleep, real_time = time.sleep, time.time
ME = threading.get_ident()


# 假時鐘只給主執行緒用：前面跑過 main() 的 watchdog 執行緒還在背景睡，它們也撥的話時間會亂跳（Mac 忙的時候逾時測試偶發失敗，2026-12-22）
def fake_sleep(s):
    if threading.get_ident() != ME:
        return real_sleep(s)
    clock[0] += s


def fake_now():
    return clock[0] if threading.get_ident() == ME else real_time()


def fake_tick():
    if threading.get_ident() == ME:
        clock[0] += 0.01
    return fake_now()


def try_main(states):
    c = Client(states)
    t0, msg = clock[0], ""
    time.sleep, time.time = fake_sleep, fake_now
    try:
        D.wait_main(c, LOGS.append)
    except D.MainNotReady as e:
        msg = str(e)
    finally:
        time.sleep, time.time = real_sleep, real_time
    return msg, c.calls.count("phone_reconnect"), clock[0] - t0


m, n, s = try_main([READY])
check("主手機可以操作 -> 直接用、不重連", (m, n, s) == ("", 0, 0), (m, n, s))
for name, st in (("離線", OFF), ("已釋放而且沒接上", REL_GONE)):
    m, n, s = try_main([st])
    check(f"主手機{name} -> 馬上放棄、一次重連都不送", m and n == 0 and s <= 10, (m, n, s))
m, n, s = try_main([REL, WARM, WARM, READY])
check("主手機已釋放 -> 重連一次就連上", m == "" and n == 1, (m, n, s))
m, n, s = try_main([REL])
check("主手機已釋放、連不回來 -> 最多重連 1 次、60 秒左右放棄", m and n == 1 and s <= 66, (m, n, s))
m, n, s = try_main([REL, WARM, OFF])
check("重連後變離線 -> 看 20 秒還是離線就放棄、不再重連", m and n == 1 and 15 <= s < 35, (m, n, s))
m, n, s = try_main([LOCK])
check("主手機要密碼 -> 等到總上限（約 150 秒）才放棄，原因寫解鎖", "解鎖" in m and n == 0 and 140 <= s <= 156, (m, n, s))
m, n, s = try_main([LOCK, LOCK, READY])
check("主手機等的時候解鎖了 -> 照常用", m == "", (m, n, s))
m, n, s = try_main([dict(READY, owner="mcp-1", owner_lease_remaining_secs=500)])
check("主手機被別的工作階段握著 -> 放棄（點擊會送不出去），原因帶原始狀態", "佔用" in m and "owner=mcp…" in m and n == 0, (m, n, s))
m, n, s = try_main([dict(READY, owner="ms-bond", owner_lease_remaining_secs=500)])
check("上一輪自己留下的 ms-bond -> 照常用", m == "", m)


# main() 全自動：各種缺主手機的情況都照樣跑；iPad 沒有就不行
class Dev:
    can_switch = cheap_look = False
    def __init__(self, name, app="怪物彈珠"):
        self.name, self.app, self.closed, self.guard_app = name, app, 0, False
    def front_app(self, reconnect=True):
        self.asked = getattr(self, "asked", []) + [reconnect]
        return self.app
    def close(self):
        self.closed += 1


import msctl  # noqa: E402
msctl.sync_pending = lambda log_fn=None: 0
FB.small_reachable = lambda n: n in ("iphone8", "iphonexs")
FB.battle_review.log_batch = lambda *a: None
FB.CLI.check = lambda *a: None
real_popen = FB.subprocess.run
FB.subprocess.run = lambda a, **k: type("R", (), {"returncode": 1, "stdout": "", "stderr": ""})()


def start(main_dev, mode="auto", ipad=True, cfg=None):
    """main_dev：Dev 物件，或開裝置時要丟的例外。回傳 (哪些角色的迴圈有跑, 裝置)。"""
    ran, opened = [], {}
    json.dump(dict({"mode": mode, "small_devices": ["iphone8", "iphonexs"]}, **(cfg or {})), open(FB.CONFIG, "w"))
    if os.path.exists(FB.STATUS):
        os.remove(FB.STATUS)
    FB.STATE.clear(); FB.STATE.update({"devices": {}, "started": 0})
    FB.STOP.clear(); FB.MAIN_ACTIVE.clear(); FB.NO_MAIN.clear(); LOGS.clear()

    def opener(n, log, task="", **k):
        if n == "main16pm" and isinstance(main_dev, Exception) or n == "ipad" and not ipad:
            raise main_dev if n == "main16pm" else RuntimeError("iPad 無法控制")
        opened[n] = main_dev if n == "main16pm" else Dev(n)
        return opened[n]
    save = FB.open_device, FB.small_loop, FB.host_loop, FB.main_loop
    FB.open_device = opener
    FB.small_loop = lambda d, s, o: ran.append(("small", d.name, FB.NO_MAIN.is_set()))
    FB.host_loop = lambda d, s, j: ran.append(("host", d.name, j))
    FB.main_loop = lambda d, s: ran.append(("main", d.name))
    sys.argv = ["farm_bond.py"]
    try:
        FB.main()
    finally:
        FB.STOP.set()
        FB.open_device, FB.small_loop, FB.host_loop, FB.main_loop = save
    return ran, opened


busy = D.devlock().Busy("主手機", {"task": "訓練冒險"})
for name, md in (("離線", D.MainNotReady("主手機沒有接上")), ("被別的腳本佔用", busy), ("開啟時丟例外", RuntimeError("boom")),
                 ("前景不是怪物彈珠", Dev("main16pm", "LINE")), ("讀不到前景", Dev("main16pm", ""))):
    ran, op = start(md)
    st = json.load(open(FB.STATUS))
    check(f"主手機{name}：房主＋2 台小帳照跑、沒有主帳迴圈", {r[0] for r in ran} == {"small", "host"} and len(ran) == 3 and all(r[2] for r in ran if r[0] == "small"), ran)
    check(f"主手機{name}：狀態檔 with_main＝False、日誌寫清楚", st.get("with_main") is False and any("這輪沒有主帳" in x for x in LOGS), (st.get("with_main"), LOGS[-6:]))
    check(f"主手機{name}：開過的裝置都有關", all(d.closed == 1 for d in op.values()), {k: d.closed for k, d in op.items()})
ran, op = start(Dev("main16pm"))
st = json.load(open(FB.STATUS))
check("主手機在：打開前景檢查；開起來時查前景不會再重連", op["main16pm"].guard_app is True and set(op["main16pm"].asked) == {False}, op["main16pm"].asked)
check("主手機在：照舊加入、with_main＝True", {r[0] for r in ran} == {"small", "host", "main"} and st.get("with_main") is True and not FB.NO_MAIN.is_set(), (ran, st))
ran, op = start(Dev("main16pm"), ipad=False)
check("iPad 開不起來：不跑（房主一定要）", not ran and op.get("main16pm") is None, (ran, list(op)))
ran, op = start(Dev("main16pm"), mode="semi")
check("半自動：只有小帳，當作使用者自己操作主帳", ran == [("small", "iphone8", False)], ran)

# ======================================================================= C. SHORT CUT 走錯關（改版後 iPad 的 SHORT CUT 多半指向書庫／活動）
IPL = "library_ipad/"
P12 = "ipad_portrait_1222/"
PT = lambda n: [dict(i, x=(i["x"] - D.IPAD_PORTRAIT_RECT[0]) / (D.IPAD_PORTRAIT_RECT[2] - D.IPAD_PORTRAIT_RECT[0]),
                    y=(i["y"] - D.IPAD_PORTRAIT_RECT[1]) / (D.IPAD_PORTRAIT_RECT[3] - D.IPAD_PORTRAIT_RECT[1])) for i in load(P12 + n + ".vision.json")]      # 直放原圖座標
HN = lambda n: load(f"bond/host_nav/{n}.vision.json", "ipad")


def hs(items, mem, n=2):
    return S.host_step(S.classify(items), items, mem, n)


def fresh():
    S.HOST_NAV["shortcut_bad"] = False
    return {"dev": "ipad", "sc_tapped": True}


HELPER = PT("05_helper")
WRONG = {"書庫的選擇遊玩類型": load(IPL + "14_play_type.json"), "書庫清單": load(IPL + "02_library.json"), "書庫橫幅": load(IPL + "11_banner.json"),
         "選擇幫手": HELPER, "活動冒險": PT("04_event_list"),
         "書庫的選擇隊伍": PT("06_team")}
for name, it in WRONG.items():
    m = fresh()
    a = hs(it, m)
    check(f"SHORT CUT 走到「{name}」-> 馬上回主選單、之後不用 SHORT CUT", a["kind"] == "tap" and a["x"] < 0.15 and a["y"] > 0.9 and S.HOST_NAV["shortcut_bad"], (S.classify(it), a))
    for ban in ("多人", "出擊", "和大家"):
        check(f"　「{name}」不點「{ban}」", ban not in a["why"], a)
m = fresh()
a = hs(HN("134422"), m)
check("時之間的選擇遊玩類型，但這一趟沒點過時之間 壹（不知道是哪一關）-> 不點多人、回主選單", "多人" not in a["why"] or "回主選單" in a["why"], a)
a = hs(HN("ipad_recruit_method"), fresh())
check("選擇募集方法，沒確認過關卡 -> 不點「和大家一起」", a["kind"] == "tap" and a["y"] > 0.9, a)
S.HOST_NAV["shortcut_bad"] = True
m = {"dev": "ipad"}
seq = []
for n in ("134355", "134359", "134414", "134416", "134422", "ipad_recruit_method", "134426"):
    it = HN(n)
    if n == "134355":
        while True:
            a = hs(it, m)
            if a["kind"] != "wait":
                break
    else:
        a = hs(it, m)
    seq.append(a["why"])
want = ("冒險", "英雄神殿", "光明神殿", "時之間 壹", "募集多人", "和大家一起", "出擊開房")
check("走「冒險」整條路線：照樣開得了房", all(w in s for w, s in zip(want, seq)), seq)
home = HN("134355")
a = hs(home, m)
check("回到主選單 -> 「確認過是時之間 壹」作廢", not m.get("quest_ok"), m)
# 冒險路線也一直走到別的關卡：有上限，不會無限來回
m, kinds = fresh(), []
for _ in range(12):
    m["wrong_t"] = 0                  # 模擬隔了一趟
    a = hs(WRONG["選擇幫手"], m)
    kinds.append(a["kind"])
    if a["kind"] == "stop":
        break
check("一直走錯關：有上限，停下來", kinds[-1] == "stop" and len(kinds) <= 6, kinds)
S.HOST_NAV["shortcut_bad"] = False
pop = load("bond/20261104-224806/ipad/026.vision.json", "ipad")
a = hs(pop, {"dev": "ipad"})
check("「○○」出現中！（內讀成内）-> 按 OK，不點後面的英雄神殿", S.classify(pop) == "info_popup" and "OK" in a["why"], (S.classify(pop), a))

# 12/22 新版真圖（iPhone 8，和 iPad 同一套判斷）
UI = lambda n: load(f"bond/ui_1222/iphone8_{n}.vision.json")
S.HOST_NAV["shortcut_bad"] = True
a = hs(UI("quest_grid"), {"dev": "ipad"})
check("新版冒險分類 -> 點英雄神殿", a["kind"] == "tap" and "英雄神殿（" in a["why"] and abs(a["y"] - 0.432) < 0.01, a)
a = hs(UI("hero"), {"dev": "ipad"})
check("新版英雄神殿（「無接關獎勵中保證出現…」不算危險）-> 點光明神殿", S.classify(UI("hero")) == "menu_other" and "光明神殿（" in a["why"] and abs(a["y"] - 0.887) < 0.01, a)
for n_ in ("event_play_type", "event_helper", "event_team"):
    S.HOST_NAV["shortcut_bad"] = False
    a = hs(UI(n_), fresh())
    check(f"新版活動頁 {n_}：不開房，回主選單", a["kind"] == "tap" and a["y"] > 0.9 and "回主選單" in a["why"], a)
a = S.joiner_step(S.classify(UI("mp_filter")), UI("mp_filter"), {"dev": "iphone8"})
check("新版多人篩選面板 -> 不指定搜尋", "不指定搜尋" in a["why"] and a["kind"] == "tap", a)
S.HOST_NAV["shortcut_bad"] = False

# ======================================================================= D. iPhone XS 當小帳
# 換算：同一種畫面、同樣的字，XS 比主手機（16 Pro Max）高 2～7 u（寬 750；主選單、分頁、選幫手、選隊伍 60 多個字實際量的）。
# 下面把主手機的羈絆真圖換成 XS 的位置重播——「換算通過」不等於實機通過，沒有真圖的畫面見回報清單
def to_xs(items, d):
    return [dict(i, y=(i["y"] * 1630.4 - d) / 1624) for i in items]


def step_small(items, mem):
    sc = S.classify(items)
    a = S.joiner_step(sc, items, mem)
    if a["kind"] == "wait" and "停穩" in a["why"]:
        a = S.joiner_step(sc, items, mem)
    return sc, a


import glob  # noqa: E402
base = {"menu_other_n": 0, "room_tapped": True, "battled": True, "seen_home": True}
bad, n, seen = [], 0, {}
src = sorted(glob.glob(os.path.join(FIX, "bond", "20261104-224806", "main16pm", "*.vision.json"))) + \
    sorted(glob.glob(os.path.join(FIX, "bond", "live*", "main*.vision.json"))) + [os.path.join(FIX, "bond_slide_1210", "main16pm_settled_222.vision.json"),
                                                                                    os.path.join(FIX, "bond_slide_1210", "main16pm_slide_22.vision.json")]
for f in src:
    it = json.load(open(f, encoding="utf-8"))
    sc0, a0 = step_small(it, dict(base))
    for d in (2, 7):
        x = to_xs(it, d)
        sc, a = step_small(x, dict(base, dev="iphonexs"))
        n += 1
        seen[sc] = seen.get(sc, 0) + 1
        # 只剩狀態列數字的黑畫面：上移 7 u 可能從「認不出」變「空白」，兩種都是等
        ok = (sc == sc0 or {sc, sc0} == {"unknown", "blank"}) and a["kind"] == a0["kind"] and (a["kind"] != "tap" or a["why"] == a0["why"] and abs(a["x"] - a0["x"]) < 0.005
                                                        and (abs(a["y"] - a0["y"]) < 0.006 or "主選單" in a["why"]))
        if not ok:
            bad.append((os.path.basename(f), d, sc0, sc, a0, a))
check(f"主手機羈絆真圖換成 XS 的位置：{n} 張判斷都一樣（{'、'.join(sorted(seen))}）", not bad, bad[:3])
check("　涵蓋募集名單、暗語框、選隊、房間、戰鬥、結算、果實、彈窗", {"room_list", "mp_filter", "team_select", "lobby", "battle", "result", "fruit",
      "fruit_confirm", "info_popup", "home"} <= set(seen), sorted(seen))
xs = lambda f: load(f"xs_1216/{f}.vision.json")
sc, a = step_small(xs("main_menu"), {"dev": "iphonexs"})
check("XS 真圖主選單 -> 參加多人遊玩（字心，0.833）", sc == "home" and "參加多人遊玩" in a["why"] and abs(a["y"] - 0.833) < 0.005, a)
sc, a = step_small(xs("team_3"), {"dev": "iphonexs", "room_tapped": True})
check("XS 真圖選擇隊伍 -> 出擊", sc == "team_select" and "出擊" in a["why"] and abs(a["y"] - 0.633) < 0.005, a)
sc, a = step_small(xs("team_3"), {"dev": "iphonexs"})
check("XS 真圖選擇隊伍，但不是從時之間的房間進來 -> 停", a["kind"] == "stop", a)
m = {"dev": "iphonexs", "seen_home": True}
for _ in range(10):
    sc, a = step_small(xs("friend_tab"), m)
check("XS 走到別的選單頁：等 10 張後點分頁圖示（y 0.909，不是標籤字）", a["kind"] == "tap" and abs(a["y"] - 0.909) < 1e-6, a)
m = {}
FB.check_name(m, "room_list", to_xs(json.load(open(os.path.join(FIX, "bond", "live1105", "small_pwlock_off.vision.json"))), 0), "新好友06", "iphonexs")
hdr = [i for i in xs("main_menu") if i["x"] < 0.35 and 0.10 < i["y"] < 0.12]
m = {}
FB.check_name(m, "room_list", hdr, "A03", "iphonexs")
check("XS 真圖左上角暱稱（讀成 AO3、y 0.1105）-> 核對得到 A03", m.get("name_ok") is True, (hdr, m))
m = {}
FB.check_name(m, "room_list", hdr, "A05", "iphonexs")
check("XS 暱稱是別的帳號 -> 不算核對過", not m.get("name_ok") and m["name_bad"] == 1, m)

# 路西法參考圖：XS 沒有 → 不當機、只寫一次日誌；主手機的參考圖在 XS 真圖上不會誤認（沒有路西法的圖，只能證明不誤認）
class XsDev(D.Device):
    def __init__(self, png, name="iphonexs"):
        self.name, self.rect, self.last_png, self.log = name, D.GAME_RECTS[name], png, LOGS.append


LOGS.clear()
xd = XsDev(os.path.join(FIX, "xs_1216", "battle_turn1.jpg"))
check("XS 沒有路西法參考圖：回空清單、只寫一次日誌", [xd.lucifer_slots() for _ in range(3)] == [[]] * 3 and sum("參考頭像" in x for x in LOGS) == 1, LOGS)

# 友情暗語框（XS 沒有真圖：iPhone 8 的真圖換成 XS 的位置，手動重建；鍵盤位置是假設的，只驗證「照讀到的字點」）
P8 = lambda n: load(f"bond/live1120/{n}.vision.json")


def pw_xs(items, up=122.0):
    out = []
    for i in items:
        if i["y"] > 0.69 and i["text"] not in ("搜尋", "取消"):       # 系統鍵盤：貼著底部
            out.append(dict(i, y=0.655 + (i["y"] - 0.7106) * 0.82))
        else:
            out.append(dict(i, y=(i["y"] * 1334 + up) / 1624))
    return out


a = S.joiner_step("room_list", pw_xs(P8("s05")), {"dev": "iphonexs", "seen_home": True})
check("XS 碰到友情暗語框：沒有真圖 -> 停、不點、只算這個帳號失敗", a["kind"] == "stop" and not a.get("fatal"), a)
S.PW_UNSEEN.clear()                      # 下面只測推算的程式本身（還沒啟用；拿到真圖才開）
m = {"dev": "iphonexs", "seen_home": True}
why = []
for n_ in ("s05", "s06", "s07_1", "s07_2", "s07_3", "s08"):
    it = pw_xs(P8(n_))
    m["pw_box_t"] = 0
    a = S.pw_dialog_step(it, m)
    why.append(a)
key = S.find(pw_xs(P8("s06")), "ABC")
check("XS 暗語框：點輸入框（照說明文字算，約 0.560）→ ABC 鍵 3 次 → 說明文字 → 搜尋", [w["kind"] for w in why] == ["tap"] * 6
      and abs(why[0]["y"] - (0.590 * 1334 + 122) / 1624) < 0.002 and all(abs(w["y"] - key["y"]) < 1e-6 and abs(w["x"] - 0.5) < 0.01 for w in why[1:4])
      and "收起鍵盤" in why[4]["why"] and "搜尋" in why[5]["why"], [(w["why"], round(w.get("y", 0), 3)) for w in why])
a = S.pw_dialog_step([i for i in pw_xs(P8("s05")) if "請設定" not in i["text"]], {"dev": "iphonexs"})
check("XS 暗語框讀不到說明文字 -> 等，不用 iPhone 8 的固定座標", a["kind"] == "wait", a)
m = {"dev": "iphone8"}
check("iPhone 8 暗語框：座標完全照舊", S.pw_dialog_step(P8("s05"), m)["y"] == S.PW_BOX[1], m)

# ======================================================================= B. 共用出手引擎（farm_bond.aim_pick → tactics.choose → smart.plan_smart）
from ms.battle import eyes as BE  # noqa: E402
from ms.battle.loop import deck_slot  # noqa: E402
check("預設用共用引擎；bond_config 可以退回舊瞄準", FB.DEFAULT_CONFIG["aim"] == "smart")


class ShotDev(XsDev):
    def __init__(self, png, name, luc=()):
        super().__init__(png, name)
        self.profile, self.drags, self.luc = D.PROFILES[name], [], list(luc)
    def drag(self, a, b, ms, why, **kw):
        self.drags.append((a, b, ms, why, kw))
        return True
    def tap(self, *a):
        raise AssertionError(f"不該點：{a}")
    def keep(self, tag):
        return tag
    def ss(self):
        return None
    def gauge_pull(self, ms):
        return ms - 5, ms


def table(name, f, players=3):
    """真圖 → (假裝置, 辨識結果, 看完一張的 Eyes)。"""
    b = os.path.join(FIX, "bond", "20261104-224806", name, f)
    items = load(f"bond/20261104-224806/{name}/{f}.vision.json", name)
    d = ShotDev(b + ".png", name)
    e = BE.Eyes(name, d.rect)
    e.log = lambda m: None
    e.see(b + ".png", items, time.time(), deck_slot(b + ".png", name))
    FB.ROOM["players"] = players
    return d, items, e


json.dump({"mode": "auto"}, open(FB.CONFIG, "w"))
room(True, ["iphone8"], players=3)
for name, f, me in (("ipad", "084", 2), ("iphone8", "154", 1), ("main16pm", "106", 2)):
    d, items, e = table(name, f)
    balls = e.ready(0.0, FB.AIM_FRESH_S, False)
    t = time.time()
    with_l, _ = FB.aim_pick(d, me, balls, [3, 4], "smart")
    no_l, _ = FB.aim_pick(d, me, balls, [], "smart")
    old, _ = FB.aim_pick(d, me, balls, [3, 4], "nearest")
    check(f"{name} {f} 真圖：撞第 3、4 顆觸發友情；沒有路西法也一樣", with_l["kind"] == no_l["kind"] == "smart" and with_l["route"]["hit"] == [3, 4]
          and len(no_l["route"]["hit"]) >= 2, (with_l["why"], no_l["why"]))
    check(f"{name} {f}：退回舊瞄準＝最近的路西法", old["kind"] == "ally" and old["target"] in (3, 4) and "路西法" in old["why"], old)
    for luc in ([3, 4], []):
        d.drags.clear()
        ok = FB.shoot(d, items, {"my_slots": [me], "lucifers": luc, "eyes": e}, [me])
        check(f"{name} {f}：整套 shoot 會拉弓（路西法 {luc}）、照聚能時間按", ok and len(d.drags) == 1 and "顆隊友" in d.drags[0][3] and d.drags[0][4] == {"gauge": True}, (ok, d.drags))
d, items, e = table("ipad", "084")
json.dump({"mode": "auto", "aim": "nearest"}, open(FB.CONFIG, "w"))
ok = FB.shoot(d, items, {"my_slots": [2], "lucifers": [], "eyes": e}, [2])
check("設定 aim＝nearest：舊瞄準（最近隊友、160 ms、不聚能）", ok and d.drags[0][2] == 160 and d.drags[0][4] == {} and "（隊友）" in d.drags[0][3], d.drags)
json.dump({"mode": "auto"}, open(FB.CONFIG, "w"))
d, items, e = table("iphone8", "152")
p_, _ = FB.aim_pick(d, 1, e.ready(0.0, FB.AIM_FRESH_S, False), [], "smart")
check("撞不到兩個隊友 -> 改瞄最近隊友（一定觸發友情）", p_["kind"] == "ally" and "撞兩個隊友" in p_["fallback"], p_)
# combo_only：刷羈絆只要「撞兩個隊友」，找不到就不往下算清怪／打 BOSS 線（那些線碰不到隊友，本來就會丟掉）
from ms.battle import planner as RP  # noqa: E402
calls, rp = [], RP.plan
RP.plan = lambda *a, **k: calls.append(1) or rp(*a, **k)
bl = e.ready(0.0, FB.AIM_FRESH_S, False)
FB.aim_pick(d, 1, bl, [], "smart")
check("　刷羈絆：找不到就停，沒有再跑模擬", not calls, len(calls))
full, _ = FB.SM.plan_smart(d, FB.BOND_STAGE, 1, bl)
check("　平常（單人、連線）預設照舊往下算", calls and full and full["mode"] == "clear_balance", (len(calls), full and full["mode"]))
RP.plan = rp
import inspect  # noqa: E402
check("　參數預設關閉、只有刷羈絆打開", all(inspect.signature(f).parameters["combo_only"].default is False for f in (FB.SM.decide, FB.SM.plan_smart))
      and not any("combo_only" in open(os.path.join(ROOT, f), encoding="utf-8").read() for f in ("ms/battle/loop.py", "farm_coop.py", "farm_event.py", "farm_training.py")))
real_ps = FB.SM.plan_smart
FB.SM.plan_smart = lambda *a, **k: 1 / 0
d, items, e = table("ipad", "084")
ok = FB.shoot(d, items, {"my_slots": [2], "lucifers": [], "eyes": e}, [2])
check("共用引擎出錯 -> 照樣朝最近隊友出手", ok and "（隊友）" in d.drags[0][3] and "ZeroDivisionError" in d.drags[0][3], d.drags)
FB.SM.plan_smart = real_ps
bs = {2: (0.5, 0.5, time.time(), "球號")}
check("只看到自己的球、剛輪到 -> 先不打敵人（多看幾秒）", FB.aim_pick(d, 2, bs, [], "smart", foes=False)[0] is None)
check("看不到自己的球 -> 不射", FB.aim_pick(d, 1, bs, [3], "smart")[0] is None)
d, items, e = table("ipad", "084")
check("輪到別人（2P 的回合，自己是 1、4）-> 不射", not FB.shoot(d, items, {"my_slots": [1, 4], "lucifers": [], "eyes": e}, [1, 4]) and not d.drags)

# ======================================================================= E. 啟動前的檢查（改暱稱、停止檔）
PY = "/Library/Frameworks/Python.framework/Versions/3.14/Resources/Python.app/Contents/MacOS/Python"


def renaming(cmd):
    """假的 pgrep／ps：有一個程序的命令列是 cmd。"""
    old = FB.subprocess.run
    FB.subprocess.run = lambda a, **k: type("R", (), {"returncode": 0, "stderr": "", "stdout": "4242\n" if a[0] == "pgrep" else f" 4242 {cmd}\n"})()
    try:
        return FB.rename_running()
    finally:
        FB.subprocess.run = old


for cmd, want in ((f"{PY} -u {ROOT}/rename_accounts.py --go", True), ("python3 rename_accounts.py", True), (f"{PY} {ROOT}/rename_accounts.py", True),
                  ("/bin/zsh -c grep -n x rename_accounts.py", False), ("vim rename_accounts.py", False), ("python3 -m py_compile rename_accounts.py", False),
                  ("tail -f rename_accounts.py.log", False), ("python3 tools/check_nav.py rename_accounts.py", False), ("python3 tools/test_rename_accounts.py", False)):
    check(f"改暱稱在跑沒：{cmd[-60:]} -> {want}", renaming(cmd) is want)
real_rr = FB.rename_running
FB.rename_running = lambda: True
ran, op = start(Dev("main16pm"))
check("改暱稱在跑：不啟動，原因寫進 bond.log（指揮艙看得到）", not ran and not op and any("改暱稱" in x for x in LOGS) and "刷羈絆結束" in LOGS[-1], LOGS)
FB.rename_running = real_rr
open(FB.STOPFILE, "w").close()
ran, op = start(Dev("main16pm"))
check("程式啟動之後才按的停止：尊重，不開任何裝置", not ran and not op and any("停止" in x for x in LOGS) and "刷羈絆結束" in LOGS[-1], (ran, LOGS))
open(FB.STOPFILE, "w").close()
os.utime(FB.STOPFILE, (FB.T_START - 60,) * 2)
ran, op = start(Dev("main16pm"))
check("上一輪留下的停止檔：刪掉、照常開始", {r[0] for r in ran} == {"small", "host", "main"} and not os.path.exists(FB.STOPFILE), ran)

# ======================================================================= F. 主手機重連、中途失敗（2026-12-22 第二批）
class Timeline:
    """審查者的狀態序列：[(從第幾秒起, 狀態)]。"""
    def __init__(self, tl):
        self.tl, self.rec = tl, 0
    def status(self):
        clock[0] += 0.1
        return dict([st for t, st in self.tl if clock[0] >= t][-1])
    def call_tool(self, name, args=None):
        self.rec += name == "phone_reconnect"
        clock[0] += 0.5
    def close(self, release=True):
        pass


OK_, RL, OF, NC = {"drivable": True}, {"released": True, "hint": "released after inactivity — reconnect"}, {"device_state": "offline"}, {"setup_blocked_on": "not_connected"}
RC, LK, WM = {"reconnecting": True}, {"locked": True, "setup_phase": "lock-wait"}, {"warming": True}
SAID = []
for name, tl, want, lo, hi, rec_n in (
        ("離線", [(0, OF)], False, 0, 5, 0), ("釋放 → 連上", [(0, RL), (.3, RC), (8, OK_)], True, 0, 15, 1),
        ("釋放 → 短暫離線 5 秒 → 連上", [(0, RL), (.3, OF), (5, OK_)], True, 0, 12, 1),
        ("釋放 → 沒接上 10 秒 → 連上", [(0, RL), (.3, NC), (10, OK_)], True, 0, 16, 1),
        ("釋放 → 離線＋重連中 → 連上", [(0, RL), (.3, dict(OF, reconnecting=True)), (20, OK_)], True, 0, 26, 1),
        ("鎖 40 秒 → 暖機 25 秒 → 連上", [(0, RL), (.3, LK), (40, WM), (65, OK_)], True, 0, 72, 1),
        ("鎖 70 秒才解", [(0, RL), (.3, LK), (70, OK_)], True, 0, 76, 1),
        ("鎖著、同時寫沒接上", [(0, RL), (.3, dict(LK, **NC)), (20, OK_)], True, 0, 26, 1),
        ("一開始就鎖＋沒接上，60 秒後解", [(0, dict(LK, **NC)), (60, OK_)], True, 0, 66, 0),
        ("釋放一直沒清掉", [(0, RL)], False, 50, 70, 1), ("一開始就鎖", [(0, LK), (30, OK_)], True, 0, 36, 0),
        ("人不在：釋放 → 離線", [(0, RL), (.3, RC), (6, OF)], False, 15, 40, 1),
        ("人不在（12/22 12:47 實況）：釋放 → 沒接上＋重連中一直寫著", [(0, RL), (.3, dict(NC, reconnecting=True, device_state="blocked"))], False, 25, 40, 1),
        ("人不在、一開始就沒接上＋重連中", [(0, dict(NC, reconnecting=True))], False, 25, 40, 0),
        ("鎖 100 秒 → 暖機 → 連上", [(0, RL), (.3, LK), (100, WM), (125, OK_)], True, 0, 132, 1),
        ("一直鎖著", [(0, RL), (.3, LK)], False, 140, 158, 1), ("一直暖機", [(0, RL), (.3, WM)], False, 140, 158, 1)):
    c, t0, got = Timeline(tl), 0.0, True
    clock[0] = 0.0
    SAID.clear()
    time.sleep, time.time = fake_sleep, fake_now
    try:
        D.wait_main(c, LOGS.append, SAID.append)
    except D.MainNotReady as e:
        got = False
    finally:
        time.sleep, time.time = real_sleep, real_time
    check(f"主手機狀態「{name}」-> {'可用' if want else '放棄'}（{lo}～{hi} 秒、重連 {rec_n} 次）", got is want and lo <= clock[0] <= hi and c.rec == rec_n, (got, round(clock[0], 1), c.rec))
    if "一直鎖著" in name:
        check("　鎖著時一直回報「等主手機解鎖／輸入密碼」（狀態檔看得到）", len(SAID) > 20 and all("解鎖" in x and "密碼" in x for x in SAID[2:]), SAID[:4])

fd = D.IphoneUseDevice.__new__(D.IphoneUseDevice)
fd.name, fd.log, fd.lock, fd._recon = "main16pm", LOGS.append, __import__("threading").Lock(), 0
fd.c = type("C", (), {"call_tool": lambda s, *a: "", "status": lambda s: {"drivable": False}})()
fd._reconnect = lambda why: setattr(fd, "_recon", fd._recon + 1)
check("front_app(reconnect=False)：讀不到就回空字串、不重連", fd.front_app(reconnect=False) == "" and fd._recon == 0, fd._recon)
fd.front_app()
check("front_app()：平常照舊（讀不到又不能操作會重連）", fd._recon == 1, fd._recon)


def main_out(err, entered=("iphone8", "iphonexs"), in_room=False, started=True):
    """跑 main_loop，play_round 丟 err；回傳裝置。"""
    room(True, entered, players=4, main_rooms={5} if in_room else set(), started=5 if started else 4)
    FB.STOP.clear(); FB.FINISHED.clear(); FB.MAIN_ACTIVE.clear(); LOGS.clear()
    FB.STATE.clear(); FB.STATE.update({"devices": {}, "with_main": True})
    d, old = Dev("main16pm"), FB.play_round
    def boom(*a, **k):
        if isinstance(err, FB.RoundFailed) and "危險" in str(err):
            FB.STOP.set()                    # 和 _play_round 的 fatal 一樣
        raise err
    FB.play_round = boom
    try:
        FB.main_loop(d, [3])
    finally:
        FB.play_round = old
    return d


for err in (FB.RoundFailed("畫面卡住（menu_other）"), FB.RoundFailed("前景超過 30 秒都不是怪物彈珠"), RuntimeError("main16pm 重連後仍無法控制")):
    d = main_out(err)
    st = json.load(open(FB.STATUS))
    check(f"主帳中途失敗（{type(err).__name__}：{str(err)[:14]}）：只退出主帳、不停整輪", not FB.STOP.is_set() and FB.NO_MAIN.is_set() and d.closed == 1, (FB.STOP.is_set(), FB.NO_MAIN.is_set(), d.closed))
    check("　狀態檔 with_main＝False、寫原因；日誌寫原因", st["with_main"] is False and "沒有主帳" in st["devices"]["main16pm"]["action"] and any("主帳退出" in x and str(err) in x for x in LOGS), (st, LOGS))
    check("　房主馬上只等 2 台小帳", FB.host_expected({"lobby_t0": time.time()}) == 2)
FB.new_room()
check("　下一間房：照沒有主帳算（3 人房、角色沒有 main）", FB.ROOM["players"] == 3 and "main" not in FB.role_names() and FB.room_slots("small") == [])
main_out(FB.RoundFailed("x"), ("iphone8",), in_room=True)
FB.ROOM["players"] = 3
check("主帳已經進了這一間才失敗：這一間的槽位照舊有主帳", "main" in FB.role_names() and FB.room_slots("small") == [2] and FB.room_slots("host") == [1, 4], FB.role_names())
FB.ROOM["started"] = -1
main_out(FB.RoundFailed("x"), ("iphone8",), in_room=True, started=False)
check("主帳進了房、還沒開打就退出：這一間不算有主帳", 5 not in FB.ROOM["main_rooms"] and "main" not in FB.role_names(), FB.ROOM)
d = main_out(FB.RoundFailed("危險畫面（接關／購買／寶珠）：不點、停止"))
check("主帳看到危險畫面：全部停", FB.STOP.is_set() and not FB.NO_MAIN.is_set())
FB.STOP.clear()


# _play_round：主帳一般問題不設 STOP；前景是別的 App 就不截圖、超過時間退出
class MainDev(Dev):
    rect, last_png, orbs = (0, 0, 1, 1), "", None
    profile = D.PROFILES["main16pm"]
    mean_rgb = D.Device.mean_rgb        # 主帳在募集名單也量暗語鎖的顏色；沒有截圖（last_png 空的）回 None＝不判斷
    def __init__(self, items, game=True):
        super().__init__("main16pm"); self.items, self.game, self.looks, self.taps, self.guard_app = items, game, 0, [], True
    def in_game(self):
        return self.game
    def look(self):
        self.looks += 1
        return self.items
    def tap(self, *a):
        self.taps.append(a)
    def keep(self, t):
        return t
    def aspect(self):
        return 0.46


def main_round(dev):
    room(True, ["iphone8"])
    FB.STOP.clear()
    clock[0] = 1000.0
    time.sleep, time.time = fake_sleep, fake_tick
    try:
        FB.play_round(dev, "main", [3])
    except FB.RoundFailed as e:
        return str(e)
    finally:
        time.sleep, time.time = real_sleep, real_time


json.dump({"mode": "auto"}, open(FB.CONFIG, "w"))
LINE = [{"text": t, "x": .5, "y": .3 + k * .1} for k, t in enumerate(("購買", "使用寶珠", "OK"))]
md = MainDev(LINE, game=False)
why = main_round(md)
check("主手機在別的 App：不截圖、不點、30 秒左右退出、不停整輪", "前景" in why and md.looks == 0 and not md.taps and not FB.STOP.is_set() and clock[0] - 1000 < 45, (why, md.looks, clock[0]))
md = MainDev([{"text": "選擇隊伍", "x": .5, "y": .1}, {"text": "出擊", "x": .5, "y": .8}])
why = main_round(md)
check("主帳一般停止（不是從時之間進來）：不停整輪", "選擇隊伍" in why and not FB.STOP.is_set(), why)
md = MainDev(LINE)
why = main_round(md)
check("主帳在遊戲裡看到寶珠字樣：全部停", "危險" in why and FB.STOP.is_set(), why)
FB.STOP.clear()

# 帳本 with_main：以那一場主帳真的有進房為準
class SmallPhone:
    state = os.path.join(TMP, "none.state")
    def switch(self, *a, **k):
        return False
    def saveback(self, p):
        pass
    def kill_game(self):
        pass


def small_done(main_active, no_main, in_room):
    room(not no_main, [], main_rooms={5} if in_room else set())
    (FB.MAIN_ACTIVE.set if main_active else FB.MAIN_ACTIVE.clear)()
    FB.STOP.clear(); FB.CLAIMED.clear(); FB.STARTED.clear(); FB.TRIED.clear()
    json.dump({"mode": "auto", "account_groups": ["測試"], "extra_accounts": ["1 羈絆主力/A01"]}, open(FB.CONFIG, "w"))
    if os.path.exists(FB.LEDGER):
        os.remove(FB.LEDGER)
    old = FB.play_round, FB.ACCOUNTS_JSON, FB.R.sync_safe, FB.SMALLS_ALIVE[0], time.sleep
    json.dump(ACC, open(os.path.join(TMP, "acc.json"), "w"))
    def played(dev, *a, **k):
        FB.ROOM["entered"][dev.name] = 5
        return {"shots": 1, "secs": 9, "name_ok": True, "started": time.time()}
    FB.play_round, FB.ACCOUNTS_JSON, FB.R.sync_safe, FB.SMALLS_ALIVE[0], time.sleep = played, os.path.join(TMP, "acc.json"), lambda *a, **k: None, 2, lambda s: None
    d = Dev("iphone8"); d.m = SmallPhone(); d.orbs = None
    try:
        FB.small_loop(d, [2], True)
    finally:
        FB.play_round, FB.ACCOUNTS_JSON, FB.R.sync_safe, FB.SMALLS_ALIVE[0], time.sleep = old
    return next((r for day in FB.load_json(FB.LEDGER, {}).values() for r in day.values()), {})


FB.ROOM["main_bad"] = set()
r = small_done(True, False, True)
check("有主帳、主帳有進房 -> done、with_main＝True", (r.get("status"), r.get("with_main")) == ("done", True), r)
r = small_done(True, False, False)
check("有主帳、主帳沒進這一間 -> 照舊不算完成（稍後重刷）", r.get("status") == "failed", r)
FB.ROOM["main_bad"] = set()
r = small_done(False, True, True)
check("主帳打到過關之後才退出 -> done、with_main＝True", (r.get("status"), r.get("with_main")) == ("done", True), r)
FB.ROOM["main_bad"] = {5}
r = small_done(False, True, True)
check("主帳進了房、沒打到過關就退出 -> done、with_main＝False（晚點和主帳再刷一次）", (r.get("status"), r.get("with_main")) == ("done", False), r)
FB.ROOM["main_bad"] = set()
r = small_done(False, True, False)
check("主帳沒進房就退出（或整輪沒有主帳）-> done、with_main＝False", (r.get("status"), r.get("with_main")) == ("done", False), r)
r = small_done(False, False, False)
check("半自動（主帳是使用者自己操作）-> 照舊當作有主帳", (r.get("status"), r.get("with_main")) == ("done", True), r)

# ======================================================================= G. 走錯關的計數、逾時、房主等人的空檔、兩人房的球
m = fresh()
hs(WRONG["選擇幫手"], m)
for _ in range(5):
    hs(WRONG["選擇幫手"], m)
check("走錯關：同一次停在同一頁只算 1 次", m["wrong_n"] == 1, m["wrong_n"])
clock[0] = real_time()
ks = []
time.time = fake_now
for _ in range(60):
    clock[0] += 2
    ks.append(hs(WRONG["選擇幫手"], m)["kind"])
    if ks[-1] == "stop":
        break
time.time = real_time
check("走錯關：回不了主選單、一直停在那頁 -> 每 20 秒再算一次，約 60 秒後停", ks[-1] == "stop" and 25 <= len(ks) <= 35, len(ks))
m = fresh()
for _ in range(2):
    hs(WRONG["選擇幫手"], m)
    hs(HN("134355"), m)
check("走錯關：回過主選單、又走錯 -> 算第 2 次", m["wrong_n"] == 2, m["wrong_n"])


class SlowDev(MainDev):
    """iPad 房主：wait 秒前在房間等人，然後看到戰鬥，at 秒時過關，之後一直在結算；end 秒回主選單。"""
    wait = 0
    def __init__(self, at, end):
        super().__init__([]); self.name, self.at, self.end, self.guard_app = "ipad", at, end, False
        self.profile = D.PROFILES["ipad"]
    def look(self):
        clock[0] += 3
        t = clock[0] - 1000
        T = lambda *ts: [{"text": x, "x": .5, "y": .2 + k * .06} for k, x in enumerate(ts)]
        if t < self.wait:
            return [dict(i) for i in LOBBY1] + [{"text": f"{int(t)}", "x": .5, "y": .95}]
        if t < self.at:
            return T("BATTLE", f"別人思考中{int(t)}")
        if t < self.at + 4:
            return T("STAGE CLEAR")
        if t < self.end:
            return T("破關情報", f"獲得經驗值{int(t)}")
        return [{"text": "主選單", "x": .09, "y": .99}, {"text": "冒險", "x": .5, "y": .8}]
    def lucifer_slots(self):
        return []


LOBBY1 = load("bond/lobby_1222/ipad_portrait_3p_label_missing.vision.json", "ipad")


def host_round(at, end, wait=0):
    room(False, ["iphone8"])
    FB.ROOM["started"], SlowDev.wait = -1, wait
    FB.STOP.clear()
    clock[0] = 1000.0
    time.sleep, time.time = fake_sleep, fake_now
    try:
        return FB.play_round(SlowDev(at, end), "host", [1, 4])
    except FB.RoundFailed as e:
        return str(e)
    finally:
        time.sleep, time.time = real_sleep, real_time


check("一場上限預設 600 秒", FB.DEFAULT_CONFIG["round_timeout_s"] == 600)
r = host_round(580, 700)
check("580 秒過關、結算到 700 秒：不算逾時", isinstance(r, dict), r)
r = host_round(99999, 99999)
check("沒過關：600 秒逾時", "超過時間" in str(r) and 600 <= clock[0] - 1000 < 620, (r, clock[0] - 1000))
r = host_round(300, 99999)
check("過關後一直回不來：600＋180 秒逾時", "超過時間" in str(r) and 780 <= clock[0] - 1000 < 800, (r, clock[0] - 1000))
he, FB.host_expected = FB.host_expected, lambda mem: 9          # 一直等不到人
r = host_round(900, 960, wait=500)
check("等人 500 秒、打 400 秒：從開打算起，不算逾時", isinstance(r, dict), r)
r = host_round(99999, 99999, wait=500)
check("等人 500 秒後開打、一直打不完：開打後 600 秒逾時", "超過時間" in str(r) and 1100 <= clock[0] - 1000 < 1125, (r, clock[0] - 1000))
r = host_round(99999, 99999, wait=99999)
check("一直等不到人：有總上限（30 分鐘），不會無限等", "30 分鐘" in str(r) and 1800 <= clock[0] - 1000 < 1830, (r, clock[0] - 1000))
FB.host_expected = he
t_bg = threading.Thread(target=lambda: [time.sleep(0.001) for _ in range(50)])
clock[0], time.sleep, time.time = 1000.0, fake_sleep, fake_now
t_bg.start(); t_bg.join()
time.sleep, time.time = real_sleep, real_time
check("（測試本身）背景執行緒睡覺不會撥快假時鐘", clock[0] == 1000.0, clock[0])

now = time.time()
real_left = FB.accounts_left
for main, base_n in ((False, 0), (True, 1)):
    room(main, ["iphone8"])
    FB.SMALLS_ON.clear(); FB.SMALLS_ON.update({"iphone8", "iphonexs"})
    FB.accounts_left = lambda: 3
    check(f"主帳 {main}：第 2 台在存回、還有帳號要刷 -> 一樣等 2 台", FB.host_expected({"lobby_t0": now}) == base_n + 2, FB.host_expected({"lobby_t0": now}))
    check(f"主帳 {main}：等超過 {FB.HOST_WAIT_S} 秒 -> 放寬", FB.host_expected({"lobby_t0": now - FB.HOST_WAIT_S - 1}) == base_n + 1)
    FB.accounts_left = lambda: 0
    check(f"主帳 {main}：沒有帳號了 -> 只等正在跑的那台", FB.host_expected({"lobby_t0": now}) == base_n + 1)
    FB.accounts_left = lambda: 3
    FB.SMALLS_ON.discard("iphonexs")
    check(f"主帳 {main}：第 2 台已經收工 -> 不等它", FB.host_expected({"lobby_t0": now}) == base_n + 1)
FB.SMALLS_ON.clear()
FB.accounts_left = real_left
json.dump({"mode": "auto", "account_groups": ["1 羈絆主力"], "round_limit": 2, "small_devices": ["iphone8", "iphonexs"]}, open(FB.CONFIG, "w"))
json.dump(ACC, open(os.path.join(TMP, "acc.json"), "w"))
aj, FB.ACCOUNTS_JSON = FB.ACCOUNTS_JSON, os.path.join(TMP, "acc.json")
if os.path.exists(FB.LEDGER):
    os.remove(FB.LEDGER)
FB.CLAIMED.clear(); FB.STARTED.clear(); FB.TRIED.clear()
got = [FB.accounts_left()]
FB.CLAIMED.add("1 羈絆主力/A01"); FB.STARTED.add("1 羈絆主力/A01"); got.append(FB.accounts_left())
FB.CLAIMED.add("1 羈絆主力/A02"); FB.STARTED.add("1 羈絆主力/A02"); got.append(FB.accounts_left())
check("還有幾個帳號可以領（這輪上限 2 個、共 4 個）：2 → 1 → 0", got == [2, 1, 0], got)
FB.CLAIMED.clear(); FB.STARTED.clear()
FB.ACCOUNTS_JSON = aj

# 12/22 12:53 實機第一場（iPad＋iPhone 8＋XS、沒有主帳；fixtures/bond/live1222）：房主少數 1 人，ROOM["players"]＝2，
# 開戰時 iPhone 8 算成 [2, 4]、iPad 算成 [1]，1 分鐘後讀到第 4 格名字才修正
L22 = lambda n: load(f"bond/live1222/{n}.vision.json", n.split("_")[0])
WANT22 = {"ipad": ("host", [1, 4]), "iphone8": ("small", [2]), "iphonexs": ("small", [3])}


class Live(MainDev):
    """照順序給畫面；最後一張一直重複，看滿就停。"""
    def __init__(self, name, frames):
        super().__init__([]); self.name, self.frames, self.guard_app = name, frames, False
        self.rect, self.profile = D.GAME_RECTS[name], D.PROFILES[name]
    def look(self):
        self.looks += 1
        if self.looks > len(self.frames) + 3:
            FB.STOP.set()
        f = self.frames[min(self.looks, len(self.frames)) - 1]
        self.last_png = f[1] or ""
        return f[0]
    def tap(self, x, y, why):
        self.taps.append(why)
    def drag(self, *a, **k):
        return True
    def lucifer_slots(self):
        return [1]
    def ss(self):
        return None


def live(name, players, names_only=None, lobby=False):
    """真圖跑 _play_round；回傳日誌裡第一次、最後一次的「我是 …P」和假裝置。"""
    room(False, ["iphone8", "iphonexs"], players=players, main_rooms=set(), started=5, fight=-1)
    # 照真圖：房間畫面讀到的名字（XS 那張）已經併進來了，和實況一樣；names_only 那幾種當作房間名字也沒讀到
    FB.TEAM.update(seq=5, names={} if names_only else S.lobby_names(L22("iphonexs_lobby4p")), lucifers=set(), excl={}, small_names={"iphone8": "A03", "iphonexs": "A28"})
    FB.SHARED.clear(); FB.STOP.clear(); LOGS.clear()
    b = L22(f"{name}_battle4p")
    if names_only is not None:          # 隊伍列只讀到這幾格的名字
        y0, y1 = D.TEAM_NAME_Y[name]
        b = [i for i in b if not y0 <= i["y"] <= y1]
        b = b + [{"text": t, "x": x, "y": (y0 + y1) / 2} for k, (t, x) in {1: ("K2", .11), 2: ("A03", .30), 3: ("A28", .49)}.items() if k in names_only]
    fr = [(b, os.path.join(FIX, "bond", "live1222", f"{name}_battle4p.jpg"))] * 2
    if lobby:
        fr = [(load("bond/lobby_1222/ipad_portrait_3p_label_missing.vision.json", "ipad"), None)] + fr
    dev = Live(name, fr)
    z, D.zoom_items, sl, time.sleep = D.zoom_items, lambda *a, **k: [], time.sleep, lambda s: None
    try:
        FB.play_round(dev, WANT22[name][0], [1, 4], my_name="")
    except FB.RoundFailed:
        pass
    finally:
        D.zoom_items, time.sleep = z, sl
    FB.STOP.clear()
    me = [x.split("我是 ")[1].split("P")[0] for x in LOGS if "我是 " in x]
    return me, dev


me, dv = live("ipad", 3, lobby=True)
check("實機第一場：房主在房間就數到 2 人、按開始、記成 3 人房", any("2 人到齊" in t for t in dv.taps) and FB.ROOM["players"] == 3, (dv.taps, FB.ROOM["players"]))
check("實機第一場：房主一開戰就是 [1, 4]", me and me[0] == "[1, 4]", me)
for name, (_, want) in WANT22.items():
    for only in (None, (1, 2, 3)):
        me, _d = live(name, 3, only)
        check(f"實機第一場 {name}（名字{'照真圖' if only is None else '只讀到前 3 格'}）：一開戰就是 {want}", me and me[0] == str(want), (me, LOGS[-4:]))
        me, _d = live(name, 2, only)
        check(f"　人數又少記成 2：讀到 3 個不同的名字就改成 3 人房、{name} 是 {want}", me and me[-1] == str(want) and (only is None or me[0] == str(want)), (me, LOGS[-4:]))
room(False, ["iphone8"], players=2, fight=-1, started=5)
FB.TEAM["names"] = {1: K, 2: "A05", 3: K, 4: "A05"}
FB.fix_players(FB.role_names(), "small:iphone8")
check("真的 2 人房：名字只有 2 個人，不會被改成 3 人房", FB.ROOM["players"] == 2, FB.ROOM["players"])

room(False, ["iphone8", "iphonexs"], players=2, fight=-1, started=5)
FB.TEAM["names"] = {}
got = []
for rk in ("host", "small:iphone8", "small:iphonexs"):
    FB.fix_players(FB.role_names(), rk)
    got.append(FB.ROOM["players"])
check("名字都沒讀到：三台都進了這一間的戰鬥，也會改成 3 人房", got == [2, 2, 3], got)
FB.new_room()
FB.ROOM["players"] = 2
FB.fix_players(FB.role_names(), "host")
check("　下一間重新算", FB.ROOM["players"] == 2, FB.ROOM["players"])
# 只有 iPhone 8 進了這一間；XS 還停在上一場的戰鬥畫面 → 不能把 2 人房改成 3 人房
room(False, ["iphone8", "iphonexs"], players=2, fight=-1, started=5)
FB.ROOM["entered"] = {"iphone8": 5, "iphonexs": 4}
FB.TEAM["names"] = {}
for rk in ("host", "small:iphone8", "small:iphonexs"):
    FB.fix_players(FB.role_names(), rk)
check("還停在上一場戰鬥畫面的小帳不算進這一間", FB.ROOM["players"] == 2, FB.ROOM["players"])
room(False, ["iphone8", "iphonexs"], players=2, fight=-1, started=4)
for rk in ("host", "small:iphone8", "small:iphonexs"):
    FB.fix_players(FB.role_names(), rk)
check("這一間還沒按開始：不改人數", FB.ROOM["players"] == 2, FB.ROOM["players"])

# 主帳一直沒進這一間（停在募集名單搜尋不到）：房主不能死等
RL22 = [i for i in load("bond_slide_1210/main16pm_settled_222.vision.json") if "時之間" not in i["text"]]


def main_stuck(smalls, step=3.0, used=4, frames=None):
    """小帳都進了房，主帳一直看到 frames；回傳 (主帳失敗原因, 過了幾秒)。"""
    room(True, smalls, players=4, main_used=used, main_rooms=set(), started=4, first_t=1000.0, last_t=1000.0)
    FB.STOP.clear()
    dv = MainDev(frames or RL22)
    lk = dv.look
    def look():
        clock[0] += step
        if clock[0] > 3000:
            FB.STOP.set()
        return [dict(i) for i in lk()] + [{"text": f"{int(clock[0])}", "x": .5, "y": .95}]
    dv.look = look
    clock[0] = 1000.0
    time.sleep, time.time = fake_sleep, fake_now
    try:
        FB.play_round(dv, "main", [3])
    except FB.RoundFailed as e:
        return str(e), clock[0] - 1000, dv
    finally:
        time.sleep, time.time = real_sleep, real_time
        FB.STOP.clear()


for sm in (["iphone8"], ["iphone8", "iphonexs"]):
    why, secs, dv = main_stuck(sm)
    check(f"{len(sm)} 台小帳都進房了、主帳搜尋不到房間：約 180 秒後主帳退出（不停整輪）", "沒進" in why and 175 <= secs <= 215 and not FB.STOP.is_set(), (why, secs))
why, secs, dv = main_stuck(["iphone8"], used=5)
check("主帳進過房又掉出來（還沒開打）：一樣 180 秒後退出", "沒進" in why and 175 <= secs <= 215, (why, secs))
room(True, ["iphone8"], main_used=4, main_rooms=set(), started=4)
t0_ = time.time() - 300
check("　主帳退出前：1 台小帳時房主等 2 人（主帳＋小帳）", FB.host_expected({"lobby_t0": t0_}) == 2)
FB.NO_MAIN.set(); FB.MAIN_ACTIVE.clear()
check("　主帳退出後：房主只等 1 台小帳，馬上開始", FB.host_expected({"lobby_t0": t0_}) == 1)
room(True, ["iphone8", "iphonexs"], main_used=4, main_rooms=set(), started=4)
FB.ROOM["entered"] = {}
clock[0] = 1000.0
time.time = fake_now
m = {}
for k in range(100):
    clock[0] += 10
    FB.main_join_late(m, "room_list")
time.time = real_time
check("小帳還沒進房（主帳本來就要等）：不計時", not m.get("go_t"), m)

# 主帳中途退出：還留在房間裡的那一格要扣掉；有沒有打到過關
LM = load("bond/20261104-224806/ipad/122.vision.json", "ipad")      # 房間真圖：6-1、OK.L（主帳 K.L 讀錯一個字）
check("房間裡看得到主帳的名字（讀成 OK.L 也認得）", FB.main_in_lobby(LM) and not FB.main_in_lobby(load("bond/lobby_1222/ipad_portrait_3p_label_missing.vision.json", "ipad")))
room(False, ["iphone8", "iphonexs"])
now = time.time()
check("主帳退出、人還留在房間：2 台小帳＋它那一格＝等 3 人（不會少帶一台小帳）", FB.host_expected({"lobby_t0": now, "main_ghost": True}) == 3)
check("　等太久：1 台小帳＋它那一格就開始", FB.host_expected({"lobby_t0": now - 999, "main_ghost": True}) == 2)
for ok_room, want in ((5, set()), (4, {5})):
    main_out(FB.RoundFailed("x"), ("iphone8",), in_room=True)
    FB.ROOM.update(main_bad=set(), main_ok=ok_room, main_used=5)
    FB.main_out(Dev("main16pm"), "x")
    check(f"主帳{'打到過關後' if not want else '沒過關就'}退出：{'算' if not want else '不算'}和主帳刷到", FB.ROOM["main_bad"] == want, FB.ROOM["main_bad"])

# 等主手機的時候 iPad 不能閒置（會被釋放）：每 30 秒讀一次前景
ip = Dev("ipad")
def slow_open(n, log, task="", optional=False, say=None):
    for _ in range(50):
        clock[0] += 3
        say("等主手機解鎖／輸入密碼")
    raise D.MainNotReady("主手機要解鎖")
oo, FB.open_device = FB.open_device, slow_open
clock[0] = 1000.0
time.time = fake_now
FB.open_main(ip)
ip2 = Dev("ipad")
ip2.front_app = lambda reconnect=True: 1 / 0
FB.open_main(ip2)
FB.open_device, time.time = oo, real_time
check("等主手機 150 秒：iPad 每 30 秒看一次、不觸發重連；讀不到也不影響", len(ip.asked) == 5 and set(ip.asked) == {False}, getattr(ip, "asked", None))
FB.NO_MAIN.clear()

# 兩人房：帳號顯示 1P～4P 時自己兩顆都是「2P」，分不出第幾顆 → 用另一台（顯示 1st～4th）這一回合看到、停住的位置換算
# 同一秒 iPad／iPhone 8／主手機的真圖 37 組換算後差 1.3～3.2 u；兩組差 28、36 u 是球正在動（所以要連兩張停住）
json.dump({"mode": "auto"}, open(FB.CONFIG, "w"))
def two_p(ipad_frames, t_ipad, src="iphone8", f="099"):
    """小帳看不到任何球號、輪到第 2 顆；iPad 照 ipad_frames 看過幾張。回傳 (有沒有拉, 裝置)。"""
    room(False, ["iphone8"], players=2)
    FB.SHARED.clear()
    for k, fr in enumerate(ipad_frames):
        di, ii, ei = table("ipad", fr, 2)
        ei.pos = {n: (*b[:2], t_ipad + k * 0.1, *b[3:]) for n, b in ei.pos.items()}
        ei.seen_t = t_ipad + k * 0.1
        FB.share_balls("ipad", ei)
    d, it, e = table(src, f, 2)
    e.slot, e.how, e.n, e.turn_t, e.pos = 2, "圓牌", 3, time.time() - 5, {}
    z, D.zoom_items = D.zoom_items, lambda *a, **k: []
    mb, FB.my_balls = FB.my_balls, lambda *a, **k: None
    try:
        return FB.shoot(d, it, {"my_slots": [2, 4], "lucifers": [], "eyes": e}, [2, 4]), d
    finally:
        D.zoom_items, FB.my_balls = z, mb


ok, d = two_p(["079", "079"], time.time())
check("兩人房分不出自己的球：用 iPad 這一回合看到的位置出手", ok and "2P ->" in d.drags[0][3], d.drags)
di, ii, ei = table("ipad", "079", 2)
d8, i8, e8 = table("iphone8", "099", 2)
FB.SHARED.clear()
for k in range(2):
    ei.pos = {n: (*b[:2], 100.0 + k, *b[3:]) for n, b in ei.pos.items()}; ei.seen_t = 100.0 + k
    FB.share_balls("ipad", ei)
sh = FB.shared_balls("iphone8", 99.0)
check("　換算後和 iPhone 8 自己看到的差不到 5 u", len(sh) == 4 and all(abs(sh[n][0] - e8.pos[n][0]) * 750 < 5 and abs(sh[n][1] - e8.pos[n][1]) * 1334 < 5 for n in e8.pos), (sh, e8.pos))
check("　這一回合之前看到的不用", FB.shared_balls("iphone8", 105.0) == {})
ok, d = two_p(["079"], time.time())
check("　另一台只看到一張（可能還在動）-> 不射", not ok and not d.drags, d.drags)
ok, d = two_p(["079", "082"], time.time())
check("　另一台前後兩張位置不同（球在動）-> 不用那顆", not ok or "2P" in d.drags[0][3], d.drags)
room(False, ["iphone8"], players=4)
check("四人房：編號不重複，不用別台的位置", FB.shared_balls("iphone8", 99.0) == {})
FB.SHARED.clear()

# ======================================================================= H. 暫停不算等人的時間、完成紀錄不被失敗蓋掉、收工時還在讀取（12/25）
HOME_ = [{"text": "SHORT CUT", "x": .5, "y": .74}, {"text": "冒險", "x": .5, "y": .80}, {"text": "參加多人遊玩", "x": .79, "y": .83}, {"text": "主選單", "x": .09, "y": .985}]


class PauseDev(MainDev):
    """一直停在同一個畫面；pause 秒前是暫停中，之後按繼續；stop 秒時按停止（代表還活著）。"""
    def __init__(self, name, items, pause, stop):
        super().__init__(items); self.name, self.pause, self.stop, self.guard_app = name, pause, stop, False
        self.profile = D.PROFILES[name]
    def look(self):
        clock[0] += 3
        t = clock[0] - 1000
        json.dump({"mode": "auto", "paused": t < self.pause}, open(FB.CONFIG, "w"))
        if t >= self.stop:
            FB.STOP.set()
        return [dict(i) for i in self.items] + [{"text": f"{int(t)}", "x": .5, "y": .95}]


def pause_run(role, items, pause, stop, main=False):
    """回傳 (原因, 過了幾秒, 裝置, 房主最後一次算人數時已經等了幾秒)。"""
    room(main, ["iphone8"], players=3, main_used=4, main_rooms=set(), started=4, first_t=1000.0, last_t=1000.0)
    FB.STOP.clear()
    dv, waited = PauseDev("ipad" if role == "host" else "main16pm", items, pause, stop), []
    he, FB.host_expected = FB.host_expected, lambda mem: waited.append(clock[0] - mem.get("lobby_t0", clock[0])) or 9      # 一直等不到人
    json.dump({"mode": "auto", "paused": pause > 0}, open(FB.CONFIG, "w"))
    clock[0] = 1000.0
    time.sleep, time.time = fake_sleep, fake_now
    try:
        FB.play_round(dv, role, [1, 4])
    except FB.RoundFailed as e:
        return str(e), clock[0] - 1000, dv, waited[-1] if waited else None
    finally:
        time.sleep, time.time = real_sleep, real_time
        FB.host_expected = he
        FB.STOP.clear()
        json.dump({"mode": "auto"}, open(FB.CONFIG, "w"))


S.HOST_NAV["shortcut_bad"] = False          # 前面走錯關的測試留下的
why, secs, dv, _ = pause_run("host", HOME_, 2400, 2430)
check("房主停在主選單暫停 40 分鐘：不會自己結束，按繼續後照常點 SHORT CUT", why == "已停止" and secs >= 2430 and dv.taps and "SHORT CUT" in dv.taps[0][2], (why, secs, dv.taps[:1]))
why, secs, dv, w = pause_run("host", LOBBY1, 2400, 2430)
check("房主在房間裡暫停 40 分鐘：不會自己結束，等人的時間也沒算進去", why == "已停止" and secs >= 2430 and w <= 40, (why, secs, w))
why, secs, dv, _ = pause_run("host", LOBBY1, 1200, 9999)
check("　暫停 20 分鐘後按繼續、還是等不到人：再等滿 30 分鐘照樣停", "30 分鐘" in why and 3000 <= secs <= 3015, (why, secs))
why, secs, dv, _ = pause_run("host", LOBBY1, 0, 9999)
check("　沒有暫停：30 分鐘照樣停", "30 分鐘" in why and 1800 <= secs <= 1815, (why, secs))
why, secs, dv, _ = pause_run("main", RL22, 2400, 9999, main=True)
check("輪到主帳進房時暫停 40 分鐘：不會判它太久沒進房，按繼續後才算 180 秒", "沒進" in why and 2400 + 150 <= secs <= 2400 + 215, (why, secs))

# 帳本：同一天已經有完成紀錄
REC = {"path": "1 羈絆主力/A01", "name": "A01", "id": "h1"}
NOON = datetime.datetime.now(FB.TW).replace(hour=12, minute=0, second=0, microsecond=0)


def plan_h(with_main):
    return [(r["status"], r["solo"]) for r in FB.account_plan({REC["path"]: REC}, FB.load_json(FB.LEDGER, {}), ["1 羈絆主力"], [], now=NOON, with_main=with_main)]


room(True)
if os.path.exists(FB.LEDGER):
    os.remove(FB.LEDGER)
FB.ledger_mark(REC, "done", at=NOON.timestamp() - 3600, with_main=False, shots=3)
FB.ledger_mark(REC, "failed", at=NOON.timestamp() - 60, reason="畫面卡住")
r = FB.load_json(FB.LEDGER, {})[NOON.strftime("%Y-%m-%d")]["h1"]
check("沒有主帳刷完、同一天又失敗：沒有主帳的一輪仍是完成", plan_h(False) == [("done", True)], plan_h(False))
check("　有主帳的一輪仍是待刷", plan_h(True) == [("todo", True)], plan_h(True))
check("　完成的時間不變，失敗另外記", (r["time"], r.get("shots"), r.get("last_fail"), r.get("last_reason")) == ("11:00:00", 3, "11:59:00", "畫面卡住"), r)
FB.ledger_mark(REC, "done", at=NOON.timestamp(), with_main=True)
check("　再和主帳刷完：照舊蓋成新的完成紀錄", plan_h(True) == [("done", False)], plan_h(True))
os.remove(FB.LEDGER)
FB.ledger_mark(REC, "failed", at=NOON.timestamp(), reason="畫面卡住")
check("沒有完成過：失敗照舊記成失敗", plan_h(False) == [("failed", False)], plan_h(False))


def small_fail(reason, stop):
    """小帳打到一半失敗（stop：同時按了停止）；回傳帳本裡的紀錄。"""
    room(False, [])
    for x in (FB.STOP, FB.FINISHED, FB.CLAIMED, FB.STARTED, FB.TRIED):
        x.clear()
    json.dump({"mode": "auto", "account_groups": ["測試"], "extra_accounts": ["1 羈絆主力/A01"]}, open(FB.CONFIG, "w"))
    json.dump(ACC, open(os.path.join(TMP, "acc.json"), "w"))
    if os.path.exists(FB.LEDGER):
        os.remove(FB.LEDGER)
    def played(*a, **k):
        if stop:
            FB.STOP.set()
        raise FB.RoundFailed(reason)
    old = FB.play_round, FB.ACCOUNTS_JSON, FB.R.mark_left, FB.SMALLS_ALIVE[0], time.sleep
    FB.play_round, FB.ACCOUNTS_JSON, FB.R.mark_left, FB.SMALLS_ALIVE[0], time.sleep = played, os.path.join(TMP, "acc.json"), lambda *a: None, 2, lambda s: None
    d = Dev("iphone8"); d.m = SmallPhone(); d.orbs = None
    try:
        FB.small_loop(d, [2], True)
    finally:
        FB.play_round, FB.ACCOUNTS_JSON, FB.R.mark_left, FB.SMALLS_ALIVE[0], time.sleep = old
        FB.STOP.clear()
    return [r["status"] for day in FB.load_json(FB.LEDGER, {}).values() for r in day.values()]


r = small_fail("已停止", True)
check("打到一半按停止：帳本不記失敗", r == [], r)
r = small_fail("畫面卡住（menu_other）", True)
check("　停止時剛好真的失敗：照舊記失敗", r == ["failed"], r)
r = small_fail("畫面卡住（menu_other）", False)
check("　一般失敗：照舊記失敗", r == ["failed"], r)

# 收工：房主的房間
LOAD_ = [{"text": "連線中", "x": .5, "y": .5}]


def close_room(*frames):
    """回傳 (點了什麼, 看了幾次, 過了幾秒)。"""
    dv = Live("ipad", [(f, None) for f in frames])
    clock[0] = 1000.0
    time.sleep, time.time = fake_sleep, fake_now
    FB.STOP.set()                       # 收工時停止旗標一定是設著的
    try:
        FB.close_host_room(dv)
    finally:
        time.sleep, time.time = real_sleep, real_time
        FB.STOP.clear()
    return dv.taps, dv.looks, clock[0] - 1000


check("（測試本身）讀取中、房間、主選單認得出來", [S.classify(x) for x in (LOAD_, LOBBY1, HOME_)] == ["loading", "lobby", "home"], [S.classify(x) for x in (LOAD_, LOBBY1, HOME_)])
t, n, s = close_room(LOAD_, LOAD_, LOBBY1, LOBBY1)
check("收工時還在讀取：等房間出現，「取消」剛好點一次", len(t) == 1 and "取消" in t[0] and n == 3, (t, n, s))
t, n, s = close_room([i for i in LOBBY1 if "取消" not in i["text"]], LOBBY1)
check("　房間出現但「取消」還沒讀到：不亂點，下一張再點", len(t) == 1 and n == 2, (t, n, s))
t, n, s = close_room(HOME_)
check("　在主選單：不點、不多等", not t and n == 1 and s == 0, (t, n, s))
t, n, s = close_room(LOAD_)
check("　一直讀取中：約 8 秒就結束、不點", not t and 7 <= s <= 9, (t, n, s))

print("全部通過" if not FAILS else f"失敗 {len(FAILS)} 項：{FAILS}")
sys.exit(1 if FAILS else 0)
