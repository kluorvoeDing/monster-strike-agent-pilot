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


def try_main(states):
    c = Client(states)
    t0, msg = clock[0], ""
    time.sleep, time.time = (lambda s: clock.__setitem__(0, clock[0] + s)), (lambda: clock[0])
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
check("重連後變離線 -> 不等滿、不再重連", m and n == 1 and s < 30, (m, n, s))
m, n, s = try_main([LOCK])
check("主手機要密碼 -> 等一下，之後放棄，原因寫解鎖", "解鎖" in m and n == 0 and s <= 66, (m, n, s))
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
    def front_app(self):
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
check("智慧戰術的線碰不到隊友 -> 改瞄最近隊友（一定觸發友情）", p_["kind"] == "ally" and "碰不到隊友" in p_["fallback"], p_)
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

print("全部通過" if not FAILS else f"失敗 {len(FAILS)} 項：{FAILS}")
sys.exit(1 if FAILS else 0)
