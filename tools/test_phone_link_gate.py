"""
主手機要不要連，聽使用者的（ms/core/phone_link.intent，指揮艙「連接／斷開」）：沒有要連（False）就一次 phone_reconnect 都不送，
也不呼叫會自己把手機叫回來的工具；現在就能操作的照用。連不上、逾時、中途退出要呼叫 give_up，不留下在背景重試的服務。iPad 不變。
2026-12-22 使用者：主手機被強制關閉後一直要密碼。假 client、假 phone_link，不碰手機。

  python3 tools/test_phone_link_gate.py
"""
import os
import tempfile
for _k in ("MS_LOCK_DIR", "MS_SHOTS_DIR", "MS_CONSOLE_DATA"):       # 要在 import 專案模組之前
    os.environ[_k] = tempfile.mkdtemp(prefix="ms_test_")
import json
import sys
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "tools"), ROOT]
import no_phone  # noqa: E402
no_phone.install()
from PIL import Image  # noqa: E402
import farm_bond as FB  # noqa: E402
from ms.core import devices as D  # noqa: E402
from ms_pilot.core import client as C  # noqa: E402

FAILS, LOGS = [], []
FB.log = LOGS.append


def check(name, cond, detail=""):
    print(("ok  " if cond else "FAIL"), name, "" if cond else detail)
    if not cond:
        FAILS.append(name)


class Link:
    """假的 phone_link。"""
    def __init__(self, intent=False, present=None):
        self._i, self._p, self.gave = intent, present, []
    def intent(self, name):
        assert name == "main16pm", name
        return self._i(clock[0]) if callable(self._i) else self._i
    def present(self, name):
        return self._p(clock[0]) if callable(self._p) else self._p
    def give_up(self, name, why):
        self.gave.append((name, why))
        self._i = False


class Fake(C.iPhoneClient):
    """真的 iPhoneClient（call_tool 的把關照跑），只換掉送給 iphone-use 的那一層。tl：[(從第幾秒起, 狀態)]。"""
    owner = "ms-bond"
    def __init__(self, tl, phone="main16pm", app="怪物彈珠"):
        self.tl, self.phone, self.app, self.sent, self.proc, self.req_id = tl, phone, app, [], type("P", (), {"poll": lambda s: 0})(), 0
    def _call_raw(self, msg):
        name = msg["params"]["name"]
        self.sent.append(name)
        clock[0] += 0.1
        out = dict([st for t, st in self.tl if clock[0] >= t][-1]) if name == "phone_status" else {}
        text = f'#0 [Application] "{self.app}"' if name == "phone_elements" else json.dumps(out)
        return {"result": {"content": [{"type": "text", "text": text}]}}


clock = [0.0]
real = time.sleep, time.time


class fake_time:
    def __enter__(self):
        clock[0] = 0.0
        time.sleep, time.time = (lambda s: clock.__setitem__(0, clock[0] + s)), (lambda: clock[0])
    def __exit__(self, *a):
        time.sleep, time.time = real


def use(link):
    C.main_link = lambda: link
    return link


OK, REL = {"drivable": True}, {"released": True, "device_state": "released", "drivable": False}
STALE = dict(REL, setup_blocked_on="not_connected")          # pause 之後停在舊值
BLOCK = {"drivable": False, "device_state": "blocked", "setup_blocked_on": "not_connected"}
LOCK, REC = {"drivable": False, "locked": True}, {"drivable": False, "reconnecting": True}
recon = lambda c: c.sent.count("phone_reconnect")
wakes = lambda c: [s for s in c.sent if s not in ("phone_status", "phone_release_owner")]


def wait(tl, link):
    c, msg = Fake(tl), ""
    use(link)
    with fake_time():
        try:
            D.wait_main(c, LOGS.append)
        except D.MainNotReady as e:
            msg = str(e)
        return msg, c, clock[0]


# ---------- 1. 沒有要連 ----------
for name, st in (("已釋放", REL), ("已釋放（舊的沒接上）", STALE), ("鎖著", LOCK), ("重連中", REC), ("離線", BLOCK)):
    m, c, s = wait([(0, st)], Link(False, True))
    check(f"沒按連接、主手機{name} -> 馬上放棄、一次重連都不送、不等", "指揮艙" in m and "連接" in m and wakes(c) == [] and s < 1, (m, c.sent, s))
m, c, s = wait([(0, OK)], Link(False))
check("沒按連接、但現在就能操作 -> 照用", m == "" and recon(c) == 0, (m, c.sent))

# ---------- 2. 要連 ----------
m, c, s = wait([(0, STALE), (1, REC), (10, OK)], Link(True, True))
check("按過連接、接著線、狀態停在舊的「沒接上」-> 忽略舊值、重連 1 次就連上", m == "" and recon(c) == 1, (m, c.sent, s))
m, c, s = wait([(0, STALE)], Link(True, False))
check("按過連接、手機不在 -> 馬上放棄、不重連", "沒有接上" in m and recon(c) == 0 and s < 8, (m, c.sent, s))
m, c, s = wait([(0, REL), (1, BLOCK), (30, REC), (60, OK)], Link(True, True))
check("重連途中狀態一直寫「沒接上」、但手機確實接著 -> 繼續等到連上，只重連 1 次", m == "" and recon(c) == 1, (m, c.sent, s))
m, c, s = wait([(0, BLOCK), (8, OK)], Link(True, True))
check("沒有寫已釋放、卡在舊的「沒接上」、手機接著 -> 重連 1 次", m == "" and recon(c) == 1, (m, c.sent, s))
m, c, s = wait([(0, REL), (1, OK)], Link(True, lambda t: False if t < 0.5 else True))
check("只有一下查不到手機（4 秒快取內）-> 不當成離線", m == "", (m, c.sent, s))
L = Link(True, True)
L.connecting = lambda n: clock[0] < 20
m, c, s = wait([(0, REL), (15, OK)], L)
check("指揮艙正在連接 -> 等它，不另外送重連", m == "" and recon(c) == 0, (m, c.sent, s))
m, c, s = wait([(0, REL)], Link(True, True))
check("一直連不上 -> 最多重連 1 次、有上限", m and recon(c) == 1 and s <= 155, (m, recon(c), s))
m, c, s = wait([(0, REL), (.5, LOCK)], Link(lambda t: t < 20, True))
check("等密碼的時候使用者按了斷開 -> 馬上不等", "指揮艙" in m and recon(c) == 1 and s < 26, (m, recon(c), s))
m, c, s = wait([(0, REL), (1, REC), (10, OK)], None)
check("沒有 phone_link 這個模組（舊環境）-> 照舊", m == "" and recon(c) == 1, (m, c.sent))


# ---------- 3. 所有會重連的路 ----------
def raw_dev(c, name="main16pm"):
    d = D.IphoneUseDevice.__new__(D.IphoneUseDevice)
    d.name, d.log, d.lock, d.c, d.rect, d.guard_app = name, LOGS.append, threading.Lock(), c, (0, 0, 1, 1), False
    return d


def attempt(fn):
    try:
        with fake_time():
            fn()
        return ""
    except Exception as e:
        return f"{type(e).__name__}: {e}"


for name, fn in (("ensure_drivable", lambda c: c.ensure_drivable()), ("wait_drivable", lambda c: D.wait_drivable(c, 40)),
                 ("phone_reconnect", lambda c: c.call_tool("phone_reconnect")), ("截圖", lambda c: c.get_screenshot_image()),
                 ("元素", lambda c: c.elements()), ("點擊", lambda c: c.tap(.5, .5)), ("_reconnect", lambda c: raw_dev(c)._reconnect("斷線")),
                 ("裝置截圖", lambda c: raw_dev(c)._shot("/dev/null")), ("front_app", lambda c: raw_dev(c).front_app()), ("裝置點擊", lambda c: raw_dev(c)._tap(.5, .5))):
    for st in (REL, BLOCK, REC):
        use(Link(False))
        c = Fake([(0, st)])
        e = attempt(lambda: fn(c))
        check(f"沒按連接、{st.get('device_state') or '重連中'}：{name} -> 清楚的錯誤、什麼都不送", "指揮艙" in e and wakes(c) == [], (e, c.sent))
use(Link(False))
c = Fake([(0, REL)])
with fake_time():
    r = raw_dev(c).front_app(reconnect=False)
check("沒按連接：front_app(reconnect=False) -> 空字串、什麼都不送", r == "" and wakes(c) == [], c.sent)
use(Link(False))
c = Fake([(0, OK)])
check("沒按連接、但能操作：截圖、點擊照送", attempt(lambda: (c.elements(), c.tap(.5, .5))) == "" and wakes(c) == ["phone_elements", "phone_tap"], c.sent)
c = Fake([(0, OK), (5, REL)])
e = attempt(lambda: (c.elements(), time.sleep(6), raw_dev(c).front_app()))
check("跑到一半被使用者關閉：不重連、丟清楚的錯誤", "指揮艙" in e and recon(c) == 0 and wakes(c) == ["phone_elements"], (e, c.sent))
use(Link(True, True))
c = Fake([(0, REL), (1, OK)])
check("按過連接：ensure_drivable 照舊重連", attempt(lambda: c.ensure_drivable()) == "" and recon(c) == 1, c.sent)
use(Link(False))
c = Fake([(0, REL), (1, OK)], phone="ipad")
check("iPad 不看這個開關：照舊重連", attempt(lambda: c.ensure_drivable()) == "" and recon(c) == 1, c.sent)
check("用 mcp 路徑認得出是哪一台", C.phone_of("/Users/x/Applications/iPhoneUse.app/Contents/MacOS/iphone-use-mcp", "") == "main16pm"
      and C.phone_of("/Users/x/.iphone-use/instances/ipad/runtime/iPhoneUse.app/Contents/MacOS/iphone-use-mcp", "") == "ipad"
      and C.phone_of("/x/iphone-use-mcp", "ipad") == "ipad" and C.phone_of("/x/iphone-use-mcp", "default") == "main16pm")


# ---------- 4. 放棄、收工：不留下背景重試 ----------
def build(tl, link, optional=True, app="怪物彈珠"):
    use(link)
    made = []
    saved = C.iPhoneClient, C.resolve_mcp_binary
    class F(Fake):
        def __init__(self, mcp_path=None, **k):
            super().__init__(tl, app=app); made.append(self)
    C.iPhoneClient, C.resolve_mcp_binary = F, lambda: "/fake/iphone-use-mcp"
    try:
        with fake_time():
            try:
                return D.IphoneUseDevice("main16pm", "default", LOGS.append, **({"optional": True} if optional else {})), made[0], ""
            except Exception as e:
                return None, made[0], f"{type(e).__name__}: {e}"
    finally:
        C.iPhoneClient, C.resolve_mcp_binary = saved


for opt in (True, False):
    L = Link(True, True)
    d, c, e = build([(0, REL)], L, opt)
    check(f"{'刷羈絆' if opt else '其他腳本'}：連不上、逾時 -> 呼叫 give_up 1 次、有釋放", d is None and len(L.gave) == 1 and "phone_release_owner" in c.sent and recon(c) <= (1 if opt else 2), (e, L.gave, recon(c)))
    L = Link(False)
    d, c, e = build([(0, REL)], L, opt)
    check(f"{'刷羈絆' if opt else '其他腳本'}：沒按連接 -> 不重連，也不用 give_up", d is None and "指揮艙" in e and recon(c) == 0 and not L.gave, (e, L.gave))
L = Link(True, True)
d, c, e = build([(0, REL), (1, OK)], L)
with fake_time():
    d.close()
check("正常收工：釋放、沒有殘留重試就不動連接狀態", "phone_release_owner" in c.sent and not L.gave, (c.sent, L.gave))
d, c, e = build([(0, OK), (.5, REC)], L)
with fake_time():
    d.close()
check("收工後還在背景重連 -> give_up", len(L.gave) == 1, (c.sent, L.gave))
L = Link(True, True)
d, c, e = build([(0, OK)], L)
d.quit_why, c._call_raw = "連線程式死了", lambda msg: (_ for _ in ()).throw(RuntimeError("iphone-use-mcp process terminated unexpectedly"))
with fake_time():
    d.close()
check("中途退出、連狀態都讀不到 -> 照樣 give_up", len(L.gave) == 1, L.gave)
L = Link(True, True)
d, c, e = build([(0, OK)], L)
d.quit_why, c.tl = "主帳退出", [(0, {"drivable": True, "owner": "別的工作階段", "owner_lease_remaining_secs": 60})]
with fake_time():
    d.close()
check("別的工作階段正在用主手機 -> 不暫停它", not L.gave, L.gave)
L = Link(True, True)
d, c, e = build([(0, OK), (.5, {"releasing": True}), (2, REL)], L)
with fake_time():
    d.close()
check("收工後只是還在釋放中 -> 等它釋放完，不 give_up", not L.gave, (c.sent, L.gave))
ip = raw_dev(Fake([(0, REC)], phone="ipad"), "ipad")
L = use(Link(True))
os.environ.pop("MS_KEEP_IPAD", None)
with fake_time():
    ip.close()
check("iPad 收工：不看、不 give_up", not L.gave and "phone_status" not in ip.c.sent, ip.c.sent)

# 刷羈絆：中途退出一定 give_up；沒按連接時日誌說得清楚
L = Link(True, True)
d, c, e = build([(0, OK)], L)
FB.set_status = lambda *a, **k: None
FB.NO_MAIN.clear()
with fake_time():
    FB.main_out(d, "畫面卡住（menu_other）")
check("刷羈絆主帳中途退出（卡住）-> give_up 1 次、有釋放", len(L.gave) == 1 and "卡住" in L.gave[0][1] and "phone_release_owner" in c.sent, (L.gave, c.sent))

# 主手機能操作、只是沒開怪物彈珠：這輪不帶主帳，但連接留著（不釋放、不 give_up），打開遊戲再按開始就能用
STAT = []
FB.set_status = lambda name, **k: STAT.append(k.get("action"))


def not_in_game(link, tl, app="LINE", mid=False, keep=True):
    """開始時（open_main）或中途（main_loop 丟 MainAway）前景不是怪物彈珠；回 (client, 有沒有主帳)。"""
    FB.NO_MAIN.clear(); FB.STOP.clear(); LOGS.clear(); STAT.clear()
    json.dump({"mode": "auto", **({} if keep is None else {"keep_main_link": keep})}, open(FB.CONFIG, "w"))
    d, c, e = build([(0, OK)], link, app=app)
    c.tl = tl
    oo, FB.open_device = FB.open_device, lambda *a, **k: d
    pr = FB.play_round
    def away(*a, **k):
        raise FB.MainAway(f"{FB.not_in_game()}（前景超過 30 秒都不是怪物彈珠）")
    FB.play_round = away
    try:
        with fake_time():
            if mid:
                FB.main_loop(d, [3])
                return c, not FB.NO_MAIN.is_set()
            return c, FB.open_main(None) is not None
    finally:
        FB.open_device, FB.play_round = oo, pr


SAY, SAY_OFF = "主手機沒開怪物彈珠：打開後再按開始", "主手機沒開怪物彈珠：打開後，先按連接再開始"
check("保持連接預設關閉（紅線 4：結束必釋放）", FB.DEFAULT_CONFIG.get("keep_main_link") is False)
for mid in (False, True):
    w = "中途切走 30 秒" if mid else "開始時前景是別的 App"
    L = Link(True, True)
    c, has = not_in_game(L, [(0, OK)], mid=mid)
    check(f"{w}、能操作 -> 這輪不帶主帳，不釋放、不 give_up、intent 不變", not has and not L.gave and "phone_release_owner" not in c.sent and L.intent("main16pm"), (has, L.gave, c.sent))
    check("　日誌、狀態都寫打開後再按開始", any(SAY in x for x in LOGS) and SAY in STAT[-1], (LOGS, STAT))
    L = Link(True, True)
    c, has = not_in_game(L, [(0, LOCK)], mid=mid)
    check(f"{w}、收線時已經不能操作 -> 照舊釋放、give_up", len(L.gave) == 1 and "phone_release_owner" in c.sent, (L.gave, c.sent))
    for off in (None, False, "true", 1):
        L = Link(True, True)
        c, has = not_in_game(L, [(0, OK)], mid=mid, keep=off)
        check(f"{w}、keep_main_link={off!r} -> 照舊釋放、give_up，寫先按連接", not has and len(L.gave) == 1 and "phone_release_owner" in c.sent
              and any(SAY_OFF in x for x in LOGS) and SAY_OFF in STAT[-1], (L.gave, c.sent, STAT))
    L = Link(False)
    c, has = not_in_game(L, [(0, OK), (.5, REL)], mid=mid)
    check(f"{w}、使用者沒按連接 -> 照舊釋放", "phone_release_owner" in c.sent, c.sent)
L = Link(True, True)
c, has = not_in_game(L, [(0, OK)], app="")
check("開始時讀不到前景 -> 不算沒開遊戲，照舊釋放、give_up", not has and len(L.gave) == 1 and "phone_release_owner" in c.sent and "讀不到" in STAT[-1], (L.gave, STAT))


def away_round(front):
    """真的 _play_round：主手機 in_game 一直是 False，front_app 回 front；回丟出的例外。"""
    class A:
        name, rect, profile, guard_app, last_png, orbs, cheap_look = "main16pm", (0, 0, 1, 1), D.PROFILES["main16pm"], True, "", None, False
        def in_game(self): return False
        def front_app(self, reconnect=True): return front
    try:
        with fake_time():
            FB.play_round(A(), "main", [3])
    except FB.RoundFailed as e:
        return e


for front, want in (("LINE", True), ("", False)):
    e = away_round(front)
    check(f"中途 30 秒前景讀到「{front}」-> {'' if want else '不'}算切到別的 App", isinstance(e, FB.MainAway) is want and "前景" in str(e), repr(e))
c, has = not_in_game(None, [(0, OK)])
check("沒有 phone_link 的環境 -> 照舊釋放", "phone_release_owner" in c.sent, c.sent)
FB.set_status = lambda *a, **k: None
FB.NO_MAIN.clear()
use(Link(False))
oo, FB.open_device = FB.open_device, lambda n, log, task="", optional=False, say=None: (_ for _ in ()).throw(D.MainNotReady(D.LINK_OFF))
LOGS.clear()
FB.open_main(None)
FB.open_device = oo
check("刷羈絆：沒按連接 -> 這輪沒有主帳，日誌寫去指揮艙按連接", FB.NO_MAIN.is_set() and any("指揮艙" in x and "沒有主帳" in x for x in LOGS), LOGS)

# 指揮艙正在連接／續簽：腳本放棄時不能把那次連接關掉（只收子行程）
def busy_link(until=1e9):
    L = Link(True, True)
    L.connecting = lambda n: clock[0] < until
    return L


def stopper(text):
    if clock[0] > 10:
        raise D.MainNotReady("已停止")


def build_say(tl, link, say):
    """刷羈絆開主手機（optional、帶 say）。"""
    use(link)
    made, saved = [], (C.iPhoneClient, C.resolve_mcp_binary)
    class F(Fake):
        def __init__(self, mcp_path=None, **k):
            super().__init__(tl); made.append(self)
    C.iPhoneClient, C.resolve_mcp_binary = F, lambda: "/fake/iphone-use-mcp"
    try:
        with fake_time():
            try:
                D.IphoneUseDevice("main16pm", "default", LOGS.append, optional=True, say=say)
            except D.MainNotReady as e:
                return made[0], str(e)
    finally:
        C.iPhoneClient, C.resolve_mcp_binary = saved


for what, say in (("逾時", None), ("按停止", stopper)):
    L = busy_link()
    c, e = build_say([(0, REC)], L, say)
    check(f"指揮艙正在連接、腳本{what} -> 只收子行程：不釋放、不重連、不 give_up", e and not L.gave and wakes(c) == [] and "phone_release_owner" not in c.sent, (e, L.gave, c.sent))
    L = busy_link(5)
    c, e = build_say([(0, REC)], L, say)
    check(f"　指揮艙已經連完了、腳本{what} -> 照舊釋放、give_up", len(L.gave) == 1 and "phone_release_owner" in c.sent, (e, L.gave, c.sent))
L = busy_link()
d, c, e = build([(0, OK), (.5, REC)], L)
d.quit_why = "畫面卡住"
with fake_time():
    d.close()
check("刷到一半使用者按續簽、主帳退出 -> 一樣不釋放、不 give_up", not L.gave and "phone_release_owner" not in c.sent, (L.gave, c.sent))

# 開始後主手機斷線／被強制關閉：主帳直接退出，連會自己叫醒手機的工具都不送
def opened(tl, link):
    """真的走 open_main 開起來，再把狀態換成 tl。"""
    FB.NO_MAIN.clear(); FB.STOP.clear()
    use(link)
    made, saved, dl = [], (C.iPhoneClient, C.resolve_mcp_binary), D.devlock()
    class F(Fake):
        def __init__(self, mcp_path=None, **k):
            super().__init__([(0, REL), (.3, OK)]); made.append(self)
    C.iPhoneClient, C.resolve_mcp_binary = F, lambda: "/fake/iphone-use-mcp"
    hd, rd, dl.hold_device, dl.release_device = dl.hold_device, dl.release_device, lambda *a, **k: None, lambda *a, **k: None
    try:
        with fake_time():
            d = FB.open_main(None)
    finally:
        C.iPhoneClient, C.resolve_mcp_binary = saved
        dl.hold_device, dl.release_device = hd, rd
    c = made[0]
    first = recon(c)
    c.tl, c.sent = tl, []
    return d, c, first


for lk in (Link(True, True), None):
    for st in (REL, REC, BLOCK, LOCK):
        for name, fn in (("看畫面", lambda d: d._shot("/dev/null")), ("查前景", lambda d: d.front_app()), ("點擊", lambda d: d._tap(.5, .5)), ("重連", lambda d: d._reconnect("斷線"))):
            d, c, first = opened([(0, st)], lk)
            e = attempt(lambda: fn(d))
            now_ = st in (REL, BLOCK)          # 已釋放、離線＝明確斷了，馬上退出；鎖著、重連中只讀狀態等 10 秒
            check(f"{'有' if lk else '沒有'} phone_link、刷到一半{st.get('device_state') or ('鎖著' if st is LOCK else '重連中')}：{name} -> {'馬上' if now_ else '等 10 秒後'}丟錯誤、什麼都不送（開始時那 1 次重連照舊）",
                  first == 1 and "中途" in e and wakes(c) == [] and (clock[0] < 1 if now_ else 9.5 <= clock[0] < 12), (first, e, clock[0], c.sent))
d, c, first = opened([(0, OK)], Link(True, True))
check("刷到一半單次失敗、但還能操作 -> 不退出、也不重連", attempt(lambda: d._reconnect("一次失敗")) == "" and wakes(c) == [], c.sent)
# 短暫讀不到（degraded）：只讀狀態等它恢復，最多 10 秒
DEG = {"drivable": False, "device_state": "degraded"}
d, c, first = opened([(0, DEG), (6, OK)], Link(True, True))
r = []
e = attempt(lambda: r.append(d.front_app()))
i_ = c.sent.index("phone_elements") if "phone_elements" in c.sent else 0
check("短暫 degraded 6 秒 -> 只讀狀態、每 2 秒一次，恢復後照常查前景", e == "" and r == ["怪物彈珠"] and 6 <= clock[0] < 9 and set(c.sent[:i_]) == {"phone_status"} and 3 <= i_ <= 5, (e, r, clock[0], c.sent))
for name, act in (("點擊", lambda d: d._tap(.5, .5)), ("拉弓", lambda d: d._drag((.5, .5), (.3, .3), 200))):
    for guard in (True, False):
        for t_bad in ((0, 0.25) if guard else (0,)):             # 查前景時就斷、或查完前景正要送出時才斷
            d, c, first = opened([(0, OK), (t_bad, DEG), (6, OK)], Link(True, True))
            d.guard_app = guard
            e = attempt(lambda: act(d))
            check(f"{name}（前景檢查{'開' if guard else '關'}、第 {t_bad} 秒斷）：恢復後不送出舊座標", e == "" and not {"phone_tap", "phone_run_steps"} & set(c.sent) and clock[0] >= 6, (e, clock[0], c.sent))
            c.tl, c.sent = [(0, OK)], []
            attempt(lambda: act(d))
            check("　還沒重新截圖：還是不送", not {"phone_tap", "phone_run_steps"} & set(c.sent), c.sent)
            shot, c.get_screenshot_image = c.get_screenshot_image, lambda: Image.new("RGB", (552, 1200))
            attempt(lambda: d._shot(os.path.join(os.environ["MS_SHOTS_DIR"], "x.png")))
            d.to_screen(.5, .5)
            attempt(lambda: act(d))
            check("　重新截圖後：照常送出", len({"phone_tap", "phone_run_steps"} & set(c.sent)) == 1, c.sent)
d, c, first = opened([(0, DEG), (4, REL)], Link(True, True))
e = attempt(lambda: d.front_app())
check("等的時候變成已釋放 -> 馬上退出", "中途" in e and 4 <= clock[0] < 7 and wakes(c) == [], (e, clock[0]))
L = Link(True, True)
d, c, first = opened([(0, DEG)], L)
L._i = lambda t: t < 4
e = attempt(lambda: d.front_app())
check("等的時候使用者按關閉 -> 馬上退出", "指揮艙" in e and 4 <= clock[0] < 7 and wakes(c) == [], (e, clock[0]))
d, c, first = opened([(0, DEG)], Link(True, True))
e = attempt(lambda: d._shot("/dev/null"))
check("一直 degraded -> 10 秒退出，不會重複等成 20 秒", "中途" in e and 9.5 <= clock[0] < 12 and wakes(c) == [], (e, clock[0]))
FB.NO_MAIN.clear()
print("全部通過" if not FAILS else f"失敗 {len(FAILS)} 項")
sys.exit(1 if FAILS else 0)
