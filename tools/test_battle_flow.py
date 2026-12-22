"""
三種模式「真正的戰鬥迴圈」會不會用到舊位置、亂拉、卡住（2026-12-01 審查時重現過的問題，每一條都要擋住）。
只控制每張畫面看到什麼（圓牌狀態、球號位置、第幾關），迴圈、Eyes、tactics、紀錄都跑真的。真實截圖的測試在 test_battle_rules.py。
"""
import json
import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import tempfile as _tf  # noqa: E402
os.environ.setdefault("MS_SHOTS_DIR", _tf.mkdtemp(prefix="ms_shots_"))   # 不寫進真正的 shots.jsonl／runs.jsonl
import ball_tracker as BT  # noqa: E402
import battle_eyes as BE  # noqa: E402
import battle_view as V  # noqa: E402
import bond_devices as D  # noqa: E402
import farm_bond as FB  # noqa: E402
import farm_coop as P  # noqa: E402
import farm_training as F  # noqa: E402
import shot_log  # noqa: E402
import turn_view as TV  # noqa: E402
P.FE.STOPFILE, P.FE.PAUSEFILE = (os.path.join(tempfile.mkdtemp(), "event.stop"), os.path.join(tempfile.mkdtemp(), "event.pause"))   # 不讀（也不刪）正式的停止／暫停檔：指揮艙按停止留下的 event.stop 會讓連線案例直接「已停止」

FAILS = []
NOW = [1_000_000.0]
time.time = lambda: NOW[0]
time.sleep = lambda s: NOW.__setitem__(0, NOW[0] + s)
shot_log.DIR = tempfile.mkdtemp()
shot_log._jpg = lambda png, dst: "x.jpg"
VIEW = [{}]                                      # 現在這張畫面
_learn_pending = BE.Eyes.learn_pending
BE.Eyes.learn_pending = lambda self: False      # 模擬畫面沒有球圖：其他測試照四顆樣子都確認過的時序（第 2 張出手）；多看一張在第 3 節另外測


def check(name, ok, extra=""):
    print(("ok  " if ok else "FAIL"), name, "" if ok else extra)
    if not ok:
        FAILS.append(name)


# ---------- 只換掉「從圖讀到什麼」 ----------
V.load = lambda png, rect: VIEW[0]
V.enemies = lambda png, rect: VIEW[0].get("foes", [])
V.targets = lambda png, rect, stage: VIEW[0].get("foes", [])
V.find_labels = lambda a: {n: (x, y, 0.95) for n, (x, y) in a.get("balls", {}).items()}
TV.badge_states = lambda a, dev: [("up" if k == a.get("slot") else "down", 0.95) for k in range(1, 5)]
TV.TurnReader._patch = lambda self, a, k, up: 0
TV.fruit_states = lambda a, dev, slots=(1, 2, 3, 4): {k: ("?", 0.0) for k in slots}   # 假圖（dict）沒有果實欄：只測圓牌／卡面／橘色條的規則
BT.Tracker.learn = lambda self, a, labels, turn=0: LEARN.append((NOW[0], VIEW[0].get("tag"))) or False
BT.Tracker.see = lambda self, a, labels: {}
LAB = []
BT.Tracker.learn_labels = lambda self, a, labels, turn=None: LAB.append((dict(labels), VIEW[0].get("tag"))) or False
F.deck_slot = FB.deck_slot = P.F.deck_slot = lambda png, dev: None
D.zoom_items = lambda *a, **k: []
LEARN = []


class Dev:
    can_switch, cheap_look, guard_app = False, True, False
    settle, drag_hold_ms = 0.0, 30

    def __init__(self, name, views):
        self.name, self.views, self.i, self.drags, self.kept, self.last_png = name, views, 0, [], [], "x.png"
        self.profile, self.rect = D.PROFILES[name], D.GAME_RECTS[name]

    def look(self):
        v = self.views[min(self.i, len(self.views) - 1)]
        self.i += 1
        NOW[0] += v.get("dt", 1.0)
        VIEW[0] = v
        items = [{"text": v.get("screen", "battle"), "x": 0.5, "y": 0.02, "w": 0.1, "h": 0.01}]
        if v.get("battle", 1):
            items += [{"text": "BATTLE", "x": 0.05, "y": 0.91, "w": 0, "h": 0}, {"text": str(v.get("battle", 1)), "x": 0.05, "y": 0.93, "w": 0, "h": 0}]
        return items + v.get("items", [])

    def in_game(self):
        v = self.views[min(self.i, len(self.views) - 1)]
        if v.get("away", 0) > 0:
            v["away"] -= 1
            NOW[0] += 3
            return False
        return True

    def keep(self, tag):
        self.kept.append(tag)
        return ""

    def tap(self, x, y, why):
        pass

    def drag(self, a, b, ms, why, **kw):
        self.drags.append((NOW[0], why, VIEW[0].get("tag"), a, b))
        self.__dict__.setdefault("gauge_kw", []).append(kw)     # 聚能那一發才帶 gauge=True（越獄機改走 gshot）

    def aspect(self):
        return self.profile["aspect"]

    def lucifer_slots(self):
        return []

    def close(self):
        pass


class NoPacer:
    def __init__(self, *a, **k):
        pass

    def looked(self, key):
        pass

    def tapped(self, why, key):
        return 0.0


F.R.Pacer = NoPacer
scr = lambda items: items[0]["text"]


def act(screen, items, mem):
    return {"battle": {"kind": "shoot", "why": ""}, "team": {"kind": "tap", "x": .5, "y": .7, "why": "選擇隊伍：出擊"},
            "resume": {"kind": "tap", "x": .5, "y": .7, "why": "出擊中的冒險：重開中斷的關卡（是）"},
            "end": {"kind": "done", "why": "打完"}}.get(screen, {"kind": "wait", "why": screen})


class Screens:
    classify, step = staticmethod(scr), staticmethod(act)


def solo(views, name="iphone8", timeout=9999, paused=None, semi=None, start=True, acc=None):
    """單人（訓練、活動、書庫都是這個迴圈）。"""
    dev = Dev(name, ([{"screen": "team"}] if start else []) + views + [{"screen": "end"}])
    logs = []
    try:
        r = F.play_stage(dev, dict({"target": {"id": "t"}}, **(acc or {})), "", screens=Screens, timeout_s=timeout, stopped_fn=lambda: False,
                         log_fn=logs.append, paused_fn=(lambda: paused(dev)) if paused else None, semi_fn=semi)
    except F.RoundFailed as e:
        r = e
    dev.logs, dev.result = logs, r
    return dev


P.C.classify, P.C.step, P.C.zoom_band = scr, act, lambda *a: None
P.log = FB.log = lambda m: None
P.set_status = FB.set_status = lambda *a, **k: None
P.FE.mark_status = lambda *a, **k: None
P.save_board = lambda d: None
P.burst = lambda d, u: None


def coop(views, name="iphone8", slots=(1,), party=4):
    P.PARTY[:] = {4: list(P.DEVS), 2: list(P.SMALLS)}[party]
    P.my_slots = lambda d, it: list(slots)
    P.BOARD.clear()
    P.HALT.clear()
    dev = Dev(name, views + [{"screen": "end"}])
    dev.guard_app = any("away" in v for v in views)
    acc = {"target": dict(P.E.load_stage("roa"), aim="ally", id="t"), "role": "join", "host_name": "A28", "joiners": party - 1, "ready": False}
    try:
        dev.result = P.play_round(dev, acc, "device:x")
    except P.F.RoundFailed as e:
        dev.result = e
    return dev


FB.S.classify = scr
FB.S.host_step = lambda s, i, m, n: act(s, i, m)
FB.S.joiner_step = act
FB.cfg = lambda: dict(FB.DEFAULT_CONFIG, round_timeout_s=9999)
FB.host_expected = lambda m: 3
_real_shoot = FB.shoot


def bond(views, name="ipad", slots=(1,), players=4):
    FB.ROOM["players"] = players
    FB.STOP.clear()

    def shoot(dev, items, mem, s):
        mem["my_slots"], mem["lucifers"] = list(slots), []      # 隊伍名字怎麼推出來由 test_bond_nav 測
        return _real_shoot(dev, items, mem, s)
    FB.shoot = shoot
    dev = Dev(name, views + [{"screen": "end"}])
    try:
        dev.result = FB.play_round(dev, "host", list(slots))
    except FB.RoundFailed as e:
        dev.result = e
    return dev


A, B_, C_ = (0.2, 0.6), (0.6, 0.6), (0.2, 0.3)
b = lambda slot, balls=None, **kw: dict({"slot": slot, "balls": balls or {}}, **kw)
both, me_only, ally_only = {1: A, 2: B_}, {1: A}, {2: B_}
MODES = (("單人", solo), ("連線", coop), ("刷羈絆", bond))

# ---------- 正常情況一定會拉（不然下面的「不拉」都沒有意義） ----------
for name, run in MODES:
    d = run([b(1, both)] * 3)
    check(f"{name}：輪到自己、看得到自己和隊友 → 拉", len(d.drags) == 1 and d.result in ("done",) or name == "刷羈絆" and len(d.drags) == 1, (d.drags, d.result))
    d = run([b(1, me_only)] + [b(1, ally_only)] * 3)
    check(f"{name}：同一回合先看到自己、下一張看到隊友 → 可以用", len(d.drags) == 1, d.drags)
    d = run([b(1, me_only), b(2, {2: B_}), b(2, {2: B_})] + [b(1, ally_only)] * 4)
    check(f"{name}：中間輪到別顆，回來只看到隊友 → 不能用上一輪的自己", not [x for x in d.drags if "1" in x[1].split("→")[0].split("->")[0]], d.drags)
    d = run([b(1, me_only), b(None)] + [b(1, ally_only)] * 4)
    check(f"{name}：中間有一張認不出輪到誰 → 重新看，不用之前的位置", not d.drags, d.drags)
    d = run([b(2 if name != "單人" else None, both)] * 8)
    check(f"{name}：輪到別人或認不出 → 看得到自己也不拉", not d.drags, d.drags)

# ---------- 1. 中斷後不能用中斷前的位置 ----------
for name, run in MODES:
    for what, gap in (("載入畫面 1 張", [{"screen": "loading"}]), ("載入畫面很久", [{"screen": "loading"}] * 30), ("認不出的畫面 1 張", [{"screen": "unknown"}])):
        d = run([b(1, me_only)] + [dict(g) for g in gap] + [b(1, ally_only)] * 4)
        check(f"{name}：中間是{what} → 不用之前的位置", not d.drags, d.drags)
    d = run([b(1, me_only), b(1, ally_only, dt=BE.GAP_S + 5)] + [b(1, ally_only)] * 3)
    check(f"{name}：太久沒看畫面 → 不用之前的位置", not d.drags, d.drags)
d = coop([b(1, me_only, tag="前"), b(1, ally_only, away=15)] + [b(1, ally_only)] * 4, name="main16pm")
check("連線：離開遊戲再回來 → 不用之前的位置", not d.drags and d.result == "done", (d.drags, d.result))
d = coop([b(1, me_only), b(1, me_only), b(1, ally_only, away=1)] + [b(1, ally_only)] * 4, name="main16pm")
check("連線：只離開遊戲幾秒（比「太久沒看」短）→ 也不用之前的位置", not d.drags and d.result == "done", (d.drags, d.result))
d = coop([b(1, me_only), b(1, ally_only)] + [b(1, ally_only)] * 4, name="main16pm")
check("連線（對照）：沒有離開就可以用", len(d.drags) == 1, d.drags)


def pause_at(k, secs):
    """第 k 張開始暫停 secs 秒。"""
    state = {}

    def fn(dev):
        if dev.i >= k and "t" not in state:
            state["t"] = NOW[0]
        return "t" in state and NOW[0] - state["t"] < secs
    return fn


for secs in (3, 300):
    vs = [b(1, me_only)] + [b(1)] * (secs // 2 + 1) + [b(1, ally_only)] * 5
    d = solo(vs, paused=pause_at(3, secs))
    check(f"單人：暫停 {secs} 秒後 → 不用暫停前的位置", not d.drags, d.drags)
d = solo([b(1)] * 250, paused=pause_at(2, 400), timeout=60)
check("單人：暫停的時間不算進這一關，也不算「沒出手」", "分鐘還沒打完" not in str(d.result) and "分鐘" not in str(d.result), d.result)
d = solo([b(1)] * 250, paused=pause_at(2, 9e9), timeout=60)
check("單人：一直暫停不會被當成逾時或找不到目標", not isinstance(d.result, F.RoundFailed), d.result)

# 兩人房：另一台中斷前看到的位置也不能用
P.PARTY[:] = list(P.SMALLS)
P.BOARD.clear()
P.BOARD[1] = (0.2, 0.6, NOW[0] - 50, "iphone7")
e_ = BE.Eyes("iphone8", D.GAME_RECTS["iphone8"])
check("兩人房共用的位置：還沒看到輪到誰 → 一個都不能用", P.turn_balls("iphone8", e_, {}, NOW[0]) == {})
e_.turn_t = NOW[0] - 10
check("兩人房共用的位置：這一回合之前的不能用", 1 not in P.turn_balls("iphone8", e_, {}, NOW[0]))

# ---------- 2. 打到一半不能當成開場 ----------
OPEN_CASES = (
    ("正常開場", [b(1, tag="open")] * 2, None, True),
    ("沒有按出擊（接續上一場）", [b(1, tag="x")] * 3, "nostart", False),
    ("按「重開中斷的關卡」", [{"screen": "resume"}] + [b(1, tag="x")] * 3, None, False),
    ("讀不到第幾關", [b(1, battle=0, tag="x")] * 3, None, False),
    ("不是第 1 關", [b(1, battle=2, tag="x")] * 3, None, False),
    ("連續兩張都是第 2 關（之後讀成 1 也不算）", [b(1, battle=2)] * 2 + [b(1, tag="x")] * 3, None, False),
    ("連續兩張都輪到第 2 顆", [b(2)] * 2 + [b(1, tag="x")] * 3, None, False),
    ("卡片進場時認錯一張（12/1 17:01）", [b(2)] + [b(1, tag="x")] * 3, None, True),
    ("只有一張讀錯第幾關", [b(1, battle=2)] + [b(1, tag="x")] * 3, None, True),
    ("認錯、認不出、又認錯", [b(2), b(None), b(2)] + [b(1, tag="x")] * 3, None, False),
    ("第 2 關、讀不到、又第 2 關", [b(1, battle=2), b(1, battle=0), b(1, battle=2)] + [b(1, tag="x")] * 3, None, False),
    ("認錯的兩張不連續", [b(2), b(1), b(2)] + [b(1, tag="x")] * 3, None, True),
    ("離開戰鬥畫面很久", [b(None)] + [{"screen": "loading"}] * 10 + [b(1, tag="x")] * 3, None, False),
    ("開場時很久沒看", [b(None), b(1, dt=BE.OPEN_GAP_S + 1, tag="x"), b(1, tag="x")], None, False),
    ("按出擊後很久才看到戰鬥", [{"screen": "loading", "dt": BE.OPEN_WAIT_S + 5}, b(1, tag="x"), b(1, tag="x")], None, False),
    # 2026-12-08 main16pm：Vision 把 BATTLE 1 讀成 7（tools/fixtures/live_16pm_1208）。新的一場從 1 開始、只收 +1／+2：7 當成第 1 關
    ("開場前兩張讀成 7（16PM 把 1 讀成 7）", [b(1, battle=7)] * 2 + [b(1, tag="x")] * 3, None, True),
    ("開場一直讀成 7", [b(1, battle=7, tag="x")] * 3, None, True),
)
for what, vs, how, want_ in OPEN_CASES:
    LEARN.clear()
    solo([dict(v) for v in vs], start=how != "nostart")
    check(f"開場：{what} → {'記' if want_ else '不記'}球的樣子", bool(LEARN) == want_, LEARN)
LEARN.clear()
solo([b(1)] * 3 + [b(1, tag="x")] * 4, paused=pause_at(2, 2))
check("開場：暫停過 → 之後不記", not [x for x in LEARN if x[1] == "x"], LEARN)
LEARN.clear()
solo([b(1, both)] * 3 + [b(1, tag="x")] * 10)
check("開場：自己射過 → 之後不記", not [x for x in LEARN if x[1] == "x"], LEARN)
LEARN.clear()
skips = []
solo([b(1)] * 3 + [b(1, tag="x")] * 20, semi=lambda i: None if i.get("peek") else (skips.append(1) or {"skip": True}))
check("開場：半自動選「我自己打」→ 之後不記", skips and not [x for x in LEARN if x[1] == "x"], (skips, LEARN))

# ---------- 2b. 波次（BE.wave_read）：新的一場從 1 開始、還沒射過不動；接回第一個讀到的照收 ----------
WAVES = []
_wave_read = BE.wave_read


def _spy_wave_read(cur, seen, hold=False):
    out = _wave_read(cur, seen, hold)
    WAVES.append((seen, hold, out))
    return out


BE.wave_read = _spy_wave_read
LEARN.clear()
solo([b(1, battle=7)] + [b(1, battle=2)] * 2 + [b(1, tag="x")] * 3)
check("開場：讀成 7（當第 1 關）之後連續兩張第 2 關 → 之後不記", not [x for x in LEARN if x[1] == "x"], LEARN)
WAVES.clear()
solo([b(1, both, battle=2), b(1, both)] + [b(2, both, battle=2)] * 3)
check("波次：開場第一張讀成 2（還沒射過，不動）→ 射過之後真的 2 照收",
      WAVES and WAVES[0][1] is True and WAVES[0][2] == (1, 2) and WAVES[-1][2] == (2, 2) and not WAVES[-1][1], WAVES)
WAVES.clear()
solo([b(1, battle=7)] * 3 + [b(2, battle=3)] * 2, semi=lambda i: None if i.get("peek") else {"skip": True})
check("波次：半自動「我自己打」之後不再當開場（hold 解除），讀到 3（+2）照收", WAVES and WAVES[-1][2] == (3, 3) and not WAVES[-1][1], WAVES)
WAVES.clear()
solo([b(1, battle=7)] * 2 + [b(1, battle=3)] * 2, paused=pause_at(3, 3))
check("波次：開場暫停過（中斷）→ hold 解除，讀到 3 照收", WAVES and WAVES[-1][2] == (3, 3), WAVES)
WAVES.clear()
solo([{"screen": "resume"}] + [b(1, battle=3)] * 2 + [b(1, battle=2), b(1, battle=4)], start=False)
check("波次：接回（不知道打到第幾關）→ 第一個讀到的 3 照收、2 不換、4 換",
      [w[2][0] for w in WAVES] == [3, 3, 3, 4] and not any(w[1] for w in WAVES), WAVES)
WAVES.clear()
solo([b(1, battle=7)] * 2, start=False)
check("波次：沒有按出擊（接續上一場）→ 第一個讀到的照收（7，和以前一樣）", WAVES and WAVES[0][2] == (7, 7), WAVES)
BE.wave_read = _wave_read

# 接回：記憶檔跟著帳號走，開新的一場和過關都要刪掉；真的射過就不能再當開場
F.EYES_DIR = P.F.EYES_DIR = tempfile.mkdtemp()      # P.F＝ms.battle.loop：主迴圈本體在那裡（2026-12-07），patch 要打在那裡才生效
_acc = lambda: {"key": "測試帳號", "film": False}
_file = F.eyes_file(type("X", (), {"name": "iphone8"}), _acc())
saves = []
_save, _load = BE.Eyes.save, BE.Eyes.load
BE.Eyes.save = lambda self, path: (saves.append((path, self.fresh)), open(path, "wb").close())
BE.Eyes.load = lambda self, path, t: (self.interrupt(), saves.append(("load", path)), "讀到上次記住的")[2]
_drag = Dev.drag
Dev.drag = lambda self, *a: (saves.append("drag"), _drag(self, *a))[1]
solo([b(1, both)] * 4, acc=_acc())
check("記憶檔：拉弓之前就先存成「已經有人射過」", "drag" in saves and saves[saves.index("drag") - 1] == (_file, False), saves)
saves.clear()
solo([{"screen": "resume"}] + [b(1, both)] * 2, start=False, acc=_acc())
check("記憶檔：接回時讀檔，之後不會再記成開場", saves[0] == ("load", _file) and len(saves) > 1 and all(x[1] is False for x in saves[1:] if x != "drag"), saves)
saves.clear()
solo([b(1)] * 3 + [b(1, tag="x")] * 4, paused=pause_at(2, 2), acc=_acc())
check("記憶檔：暫停過（可能自己打過）就存成不是開場", saves and saves[-1] == (_file, False), saves)
saves.clear()
solo([b(1, both)] * 4)
check("記憶檔：不知道帳號就不存", not [x for x in saves if x != "drag"], saves)
Dev.drag = _drag
BE.Eyes.save = lambda self, path: None

# 錄影：只錄關卡檔指定的那幾顆，而且只有越獄機（can_switch）才錄
import shot_log as SL  # noqa: E402
_film, FILMED = SL.Recorder.film, []
SL.Recorder.film = lambda self, dev: FILMED.append(self.pend["me"] if self.pend else None)
for jb, want_film, got_film in ((True, [3], False), (True, [1], True), (True, True, True), (True, False, False), (False, True, False), (False, [1], False)):
    FILMED.clear()
    Dev.can_switch = jb
    solo([b(1, both)] * 4, acc=dict(_acc(), film=want_film))
    check(f"錄影：輪到第 1 顆、設定 {want_film}、{'越獄機' if jb else '其他裝置'} → {'錄' if got_film else '不錄'}", bool(FILMED) == got_film, FILMED)
Dev.can_switch = False
SL.Recorder.film = _film
open(_file, "wb").close()
solo([b(1)], acc=_acc())
check("記憶檔：開新的一場先刪掉上一場的", not os.path.exists(_file))
open(_file, "wb").close()
try:
    F.play_stage(Dev("iphone8", [{"screen": "end"}]), _acc(), "", screens=Screens, stopped_fn=lambda: False, log_fn=lambda m: None)
finally:
    pass
check("記憶檔：沒過關也沒打輸就留著", os.path.exists(_file))


class Lost(Screens):
    @staticmethod
    def step(screen, items, mem):
        mem["defeated"] = True
        return act(screen, items, mem)


F.play_stage(Dev("iphone8", [{"screen": "end"}]), _acc(), "", screens=Lost, stopped_fn=lambda: False, log_fn=lambda m: None)
check("記憶檔：打輸就刪掉", not os.path.exists(_file))
BE.Eyes.save, BE.Eyes.load = _save, _load

# ---------- 3. 重拉：要先確定球停了，也不能用出手前的位置 ----------
move = [b(1, {1: (0.2 + (k % 7) * 0.05, 0.6 - (k % 5) * 0.05), 2: B_}, tag="move") for k in range(60)]
for name, run in MODES:
    first = [b(1, both)] * 2
    d = run(first + move)
    check(f"{name}：球一直在動 → 等再久都不重拉", len(d.drags) == 1, d.drags)
    d = run(first + [b(1, ally_only)] * 40)
    check(f"{name}：出手後都看不到自己 → 不用出手前的位置重拉", len(d.drags) == 1, d.drags)
    d = run(first + [b(1, {1: (0.5, 0.5), 2: B_}, dt=3.5)] + [b(1, ally_only)] * 40)
    check(f"{name}：出手後只看到一次（飛行中）→ 不用那個位置重拉", len(d.drags) == 1, d.drags)
    d = run(first + [b(1, both, dt=9.0), b(1, both, dt=1.0)] + [b(1)] * 3)      # 第一張在剛出手時開始截
    check(f"{name}：兩張裡的第一張是剛出手時拍的（球還沒動）→ 不算停住", len(d.drags) == 1, d.drags)
    d = run(first + [b(1)] + [b(1, both)] * 2 + [b(1)] * 30)
    check(f"{name}：看到停住之後又看不到了 → 不用那個位置重拉", len(d.drags) == 1, d.drags)
    d = run(first + [b(1, both)] * 25)
    gap_ = d.drags[1][0] - d.drags[0][0] if len(d.drags) > 1 else 0
    want_gap = {"單人": F.RESHOOT_S, "連線": P.RESHOOT_S, "刷羈絆": FB.RESHOOT_S}[name]
    check(f"{name}（對照）：一直停在原地＝沒射出去 → 隔 {want_gap:.0f} 秒才再拉", len(d.drags) >= 2 and want_gap <= gap_ <= want_gap + 2.5, (gap_, d.drags[:3]))
    d = run(first + [b(2)] * 2 + [b(1, both)] * 2)
    check(f"{name}：輪過別顆再輪回來 → 是新的一發，馬上可以拉", len(d.drags) == 2, d.drags)
    if name == "單人":
        t0_ = NOW[0]
        d0_ = solo([b(1, both)] * 4)
        BE.Eyes.learn_pending = _learn_pending
        t1_ = NOW[0]
        d1_ = solo([b(1, both)] * 4)
        BE.Eyes.learn_pending = lambda self: False
        w0_, w1_ = (d0_.drags[0][0] - t0_ if d0_.drags else None), (d1_.drags[0][0] - t1_ if d1_.drags else None)
        check("單人：還有球的樣子沒確認 → 多看一張（第 3 張）才出手，只多等一張、只拉一次",
              len(d0_.drags) == 1 and len(d1_.drags) == 1 and abs(w1_ - w0_ - 1.0) < 1e-6, (w0_, w1_, d0_.drags, d1_.drags))
    k_ = (1, 2) if name == "刷羈絆" else (2, 3)          # 刷羈絆第 1 張就拉、5 秒後可以重拉；另外兩種第 2 張才拉、8 秒
    d = run(first + [b(1)] * k_[0] + [b(1, both)] * k_[1] + [b(1)] * 30)
    check(f"{name}：允許重拉之前就看到停住、之後看不到了 → 不用那個位置重拉", len(d.drags) == 1, d.drags)
    d = run(first + [b(1, both, dt=0.5)] * 40)
    gap_ = d.drags[1][0] - d.drags[0][0] if len(d.drags) > 1 else 0
    check(f"{name}：畫面看得很密也要等 {want_gap:.0f} 秒才重拉", want_gap <= gap_ <= want_gap + 2, gap_)
    d = run(first + [b(2, {2: B_})] + move)
    check(f"{name}：出手後只有一張說輪到別人、球還在動 → 重拉的保護還在", len(d.drags) == 1, d.drags)
    _dec = TV.TurnReader.decide
    TV.TurnReader.decide = lambda self, st, strip: (VIEW[0].get("slot"), VIEW[0].get("how", "圓牌"))
    d = run(first + [b(2, {2: B_}, how="橘色條")] + move)
    check(f"{name}：出手後橘色條有一張認錯成別人 → 重拉的保護還在", len(d.drags) == 1, d.drags)
    d = run([b(1, both, how="橘色條"), b(None)] * 5)
    check(f"{name}：橘色條只有一張說輪到自己 → 不拉", not d.drags, d.drags)
    TV.TurnReader.decide = _dec
# 球已經離開出手的位置＝射出去了（2026-12-01 14:40 iPhone 7：一發打倒 BOSS，9 秒後卻說「沒射出去」又拉一次）
gone = {1: (0.84, 0.42), 2: B_}
for name, run in MODES:
    first = [b(1, both)] * 2
    d = run(first + [b(1)] + [b(1, gone)] * 70)
    check(f"{name}：球停在別的地方、卡片一直浮著（同一回合，還在跑友情技）→ 70 秒都不重拉", len(d.drags) == 1, d.drags)
    for what, dx, dy in (("橫向", 0.2, 0.0), ("縱向", 0.0, 0.2)):
        there = {1: (A[0] + dx, A[1] - dy), 2: B_}
        d = run(first + [b(1, there)] * 25)
        check(f"{name}：球停在別的地方（只有{what}移動）→ 不重拉", len(d.drags) == 1, d.drags)
        back = {1: (A[0] + dx / 10, A[1] - dy / 10), 2: B_}
        d = run(first + [b(1, there)] * 2 + [b(1, back)] * 30)
        check(f"{name}：飛出去（{what}）又停回原位附近 → 還是射出去了，不重拉", len(d.drags) == 1, d.drags)
    for what, dx, dy in (("橫向", 0.006, 0.0), ("縱向", 0.0, 0.008)):
        d = run(first + [b(1)] + [b(1, {1: (A[0] + dx, A[1] + dy), 2: B_})] * 12)
        check(f"{name}：球只有{what}起伏（沒射出去）→ 照常重拉", len(d.drags) >= 2, d.drags)
for what, mid in (("認不出", b(None)), ("載入畫面", {"screen": "loading"})):
    d = solo([b(1, both)] * 2 + [b(1, gone)] * 5 + [dict(mid)] + [b(1, gone)] * 5 + [dict(mid)] + [b(1, gone)] * 60)
    check(f"單人：射出去之後夾了{what} → 不是換人，70 秒都不重拉", len(d.drags) == 1, d.drags)


def paused_once(dev, st={}):
    if dev.i == 8 and id(dev) not in st:
        st[id(dev)] = NOW[0]
    return id(dev) in st and NOW[0] - st[id(dev)] < 3


d = solo([b(1, both)] * 2 + [b(1, gone)] * 60, paused=paused_once)
gap_ = d.drags[1][0] - d.drags[0][0] if len(d.drags) > 1 else 0
check("單人：射出去之後暫停過（使用者可能自己打過）→ 滿 30 秒、看到球停住才能再拉", BE.MOVED_S <= gap_ <= BE.MOVED_S + 4, (gap_, d.drags))
for name, run in MODES[1:]:
    others = [b(1, gone)] * 4 + [b(2, gone), b(1, gone, dt=0.5)] * 1 + [b(3, gone), b(4, gone)]
    d = run([b(1, both)] * 2 + others + [b(1, gone)] * 45)
    gap_ = d.drags[1][0] - d.drags[0][0] if len(d.drags) > 1 else 0
    check(f"{name}：別人都只看到一張就輪回自己 → {BE.MOVED_S:.0f} 秒後可以拉，不會整場不出手", BE.MOVED_S <= gap_ <= BE.MOVED_S + 4, (gap_, d.drags))
g4 = {1: A, 4: (0.3, 0.3)}
d = bond([b(4, {1: A, 4: B_})] * 2 + [b(4, g4)] * 60 + [b(1, g4)] * 3, slots=(1, 4), players=3)
check("刷羈絆三人房 [1,4]：第 4 顆停在別處 60 秒都不重拉，輪到第 1 顆照常出手",
      [x[1].split(" ->")[0] for x in d.drags] == ["發射：4P", "發射：1P"], d.drags)
d = coop([b(4, {1: A, 4: B_})] * 2 + [b(4, g4)] * 60 + [b(1, g4)] * 3, slots=(1, 4))
check("連線房主有兩顆（4→1）：第 4 顆停在別處 60 秒都不重拉，輪到第 1 顆照常出手",
      len(d.drags) == 2 and "第 4 顆→" in d.drags[0][1] and "第 1 顆→" in d.drags[1][1], d.drags)
_mk = []
_init = BE.Eyes.__init__
BE.Eyes.__init__ = lambda self, *a: (_init(self, *a), _mk.append(self))[0]
flags = []
for name, run in MODES:
    _mk.clear()
    run([b(1, both)] * 2)
    flags.append([getattr(e, "solo", None) for e in _mk])
BE.Eyes.__init__ = _init
used = []
for name, run in MODES:
    LAB.clear()
    run([b(1, both, tag="x")] * 3)
    used.append(bool(LAB))
check("只有單人會用球號記樣子（連線、刷羈絆還沒驗證，不用球圖）", used == [True, False, False], used)
LAB.clear()
txt_ = [{"text": "3rd", "x": 0.5, "y": 0.6, "w": 0.06, "h": 0.02}]
solo([b(1, both, items=txt_)] * 3)
check("用球號記樣子：只用樣板找到的，不用文字辨識的", LAB and all(set(x[0]) == {1, 2} for x in LAB), LAB[:2])
check("只有單人會設 solo（連線、刷羈絆可能漏看別人，要保留 30 秒後可以拉）", flags == [[True], [False], [False]], flags)
move4 = [dict(v, balls={**v["balls"], 4: B_}) for v in move]
d = bond([b(1, {1: A, 4: B_})] * 2 + [b(4, {1: A, 4: B_})] + move4, slots=(1, 4), players=3)
check("刷羈絆三人房 [1,4]：第 1 顆出手後，只有一張說輪到自己的第 4 顆 → 兩顆都不拉，保護還在", len(d.drags) == 1, d.drags)
d = bond([b(1, {1: A, 4: B_})] * 2 + [b(4, {1: A, 4: B_})] * 2, slots=(1, 4), players=3)
check("刷羈絆三人房 [1,4]（對照）：連續兩張輪到第 4 顆 → 可以拉", len(d.drags) == 2, d.drags)
d = bond([b(1, {1: A, 4: B_}), b(1, {1: A, 4: B_}), b(4, {1: A}), b(4, {1: A}), b(4, {1: A})], slots=(1, 4), players=3)
check("刷羈絆三人房房主 [1,4]：換成第 4 顆還沒看到它 → 不用上一回合的位置", len(d.drags) == 1 and d.drags[0][1].startswith("發射：1P"), d.drags)
d = bond([b(4, {1: A, 4: B_})] * 2 + [b(1, {1: C_, 4: B_})] * 2, slots=(1, 4), players=3)
check("刷羈絆三人房房主（對照）：4 → 1 各用自己這一回合的位置", [x[1][:6] for x in d.drags] == ["發射：4P -"[:6], "發射：1P -"[:6]], d.drags)
d = bond([b(2, both)] * 2 + [b(3, both)] * 2, slots=(2, 3))
check("刷羈絆還不確定自己是 2 還是 3：先多看兩張，不急著拉", not d.drags, d.drags)
d = bond([b(1, both)] + [b(2, both)] * 2 + [b(1, both)] * 2)
check("刷羈絆：輪過別人再輪到自己 → 馬上可以拉（不用等重拉的間隔）", len(d.drags) == 2, d.drags)

# ---------- 只看到一張不算（單人、連線） ----------
for name, run in MODES[:2]:
    d = run([b(1, both), b(None), b(1, both), b(2, {2: B_}), b(1, both), b(None)] * 5)
    check(f"{name}：輪到自己只看到一張 → 不拉", not d.drags, d.drags)

# ---------- 玩家編號：一個人有兩顆球時分不出是哪一顆 ----------
tag = lambda n, x, y: {"text": f"{n}P", "x": x, "y": y, "w": 0.05, "h": 0.02}
own2 = [tag(1, 0.2, 0.6), tag(2, 0.6, 0.6)]
d = coop([b(1, items=own2)] * 5, party=2)
check("兩人房連線：1P、2P 是玩家編號，不能當成第 1、2 顆", not d.drags, d.drags)
d = coop([b(1, items=own2)] * 5)
check("四人房連線（對照）：1P、2P 就是第 1、2 顆", len(d.drags) >= 1 and "玩家編號" not in str(d.kept), d.drags)
d = bond([b(1, items=own2)] * 5, players=2)
check("刷羈絆兩人房：1P、2P 不能當成第 1、2 顆", not d.drags, d.drags)
d = bond([b(1, items=own2)] * 5, players=4)
check("刷羈絆四人房（對照）：可以用", len(d.drags) >= 1, d.drags)

# ---------- 球圖比對出錯：只是少一種找球的方法 ----------
_see, _learn, _ll = BT.Tracker.see, BT.Tracker.learn, BT.Tracker.learn_labels
for what in ("see", "learn", "learn_labels"):
    setattr(BT.Tracker, what, lambda self, a, labels: 1 / 0)
    for name, run in MODES:
        check(f"{name}：球圖比對（{what}）出錯，圓牌和球號正常 → 照常出手", len(run([b(1, both)] * 3).drags) == 1)
        check(f"{name}：球圖比對（{what}）出錯，也沒有球號 → 不拉", not run([b(1)] * 6).drags)
    BT.Tracker.see, BT.Tracker.learn, BT.Tracker.learn_labels = _see, _learn, _ll

# ---------- 同一張或更舊的截圖不能蓋掉新位置 ----------
e_ = BE.Eyes("iphone8", D.GAME_RECTS["iphone8"])
e_.add(1, 0.5, 0.5, 20.0, "球號")
e_.add(1, 0.1, 0.1, 10.0, "球號")
check("比較舊的截圖不能蓋掉新的位置", e_.pos[1][:3] == (V.ball_x(1, 0.5), 0.5, 20.0) and not e_.prev, e_.pos)

# ---------- 4. 半自動：換過人之後，舊的候選和決定都作廢 ----------
asked = []


def semi(info):
    if not info.get("peek"):
        asked.append((info["turn"], info["slot"], [c for c in info["cands"] if c["id"] == "ally2"], VIEW[0].get("tag")))
    return None


new = {1: (0.8, 0.3), 2: (0.2, 0.3)}
for what, mid in (("別人各看到一張", [b(2, {2: B_}), b(3), b(4)]), ("只有一張認不出", [b(None)]), ("離開戰鬥畫面一張", [{"screen": "loading"}])):
    asked.clear()
    solo([b(1, both, tag="old")] * 3 + [dict(m) for m in mid] + [b(1, new, tag="new")] * 4, semi=semi)
    old_, new_ = [a for a in asked if a[3] == "old"], [a for a in asked if a[3] == "new"]
    check(f"半自動：{what} → 換新編號，角度照新位置算（0° → 180°）",
          old_ and new_ and old_[0][0] != new_[0][0] and old_[0][2][0]["deg"] == 0 and new_[0][2][0]["deg"] == 180, (old_[:1], new_[:1]))
asked.clear()
solo([b(1, both, tag="same")] * 8, semi=semi)
check("半自動（對照）：同一回合等待時編號不變", len(asked) > 2 and len({a[0] for a in asked}) == 1, asked)
turns, n_ask = [], [0]


def semi_once(info):
    if info.get("peek"):
        return None
    turns.append(info["turn"])
    return {"deg": 10.0} if len(turns) in (3, 4) else None


d = solo([b(1, both)] * 40, semi=semi_once)
check("半自動：用過的決定就作廢，同一顆要再拉會換新編號再問", len(d.drags) >= 1 and len(turns) > 3 and turns[3] != turns[2], turns[:6])
d = solo([b(1)] * 200, semi=lambda i: None)
check("半自動：等使用者選擇不會被當成找不到目標而停掉", not isinstance(d.result, F.RoundFailed), d.result)

# ---------- 5. 看圖失敗、或沒看過原位樣子：不能只靠橘色條 ----------
_bs, _strip = TV.badge_states, F.deck_slot
F.deck_slot = FB.deck_slot = P.F.deck_slot = lambda png, dev: 1
TV.badge_states = lambda a, dev: 1 / 0
for name, run in MODES:
    check(f"{name}：看圖失敗 → 不知道輪到誰，不拉", not run([b(1, both)] * 6).drags)
    txt = [{"text": t, "x": x, "y": 0.6, "w": 0.06, "h": 0.02} for t, x in (("1st", 0.2), ("2nd", 0.6))]
    check(f"{name}：看圖失敗，但文字讀得到 1st、2nd → 還是不拉", not run([b(1, both, items=txt)] * 6).drags)
TV.badge_states = lambda a, dev: [("?", 0.5)] + [("down", 0.95)] * 3
for name, run in MODES:
    check(f"{name}：一開始就認不出圓牌 → 橘色條說輪到它也不算", not run([b(1, both)] * 6).drags)
TV.badge_states, F.deck_slot, FB.deck_slot, P.F.deck_slot = _bs, _strip, _strip, _strip

# ---------- 6. 停止計時：累計「能出手卻沒出手」的時間 ----------


def run_secs(views, **kw):
    t = NOW[0]
    d = solo(views, **kw)
    return d, NOW[0] - t


for real_ in (False, True):          # 真的 learn_pending（還有球的樣子沒確認，每回合多看一張）也要照樣在時間內停
    BE.Eyes.learn_pending = _learn_pending if real_ else (lambda self: False)
    tag_, k_ = ("（多看一張）" if real_ else ""), (3 if real_ else 2)
    for every in (3, 30):
        d, s = run_secs([b(None) if k % every == every - 1 else b(1) for k in range(900)], timeout=600)
        check(f"一直找不到目標、每 {every} 張夾一張認不出 → 還是約 1 分多鐘就停，不會拖到逾時{tag_}",
              "沒有有依據的目標" in str(d.result) and s < 150 and not d.drags, (str(d.result), s))
    d, s = run_secs([b(1)] * 10 + [{"screen": "loading"}] * 60 + [b(1, both)] * (k_ + 1))
    check(f"找不到目標後載入 60 秒 → 載入不算，回來看到目標就照常出手", len(d.drags) == 1, (str(d.result), d.drags))
    d, s = run_secs([b(1)] * 400)
    check(f"找不到目標而停：確定輪到自己，記成可以接著打（safe）", getattr(d.result, "safe", None) is True, d.result)
    check(f"一直找不到目標 → 約 40 秒停{tag_}", "沒有有依據的目標" in str(d.result) and 38 <= s <= 55 and "no_target" in d.kept, (str(d.result), s))
    d, s = run_secs([b(None)] * 400)
    check(f"認不出輪到誰而停：可能是沒看過的畫面，不能記成可以接著打", getattr(d.result, "safe", None) is False, d.result)
    check(f"一直認不出輪到誰 → 約 90 秒停{tag_}", "認不出輪到誰" in str(d.result) and 88 <= s <= 110 and "no_turn" in d.kept, (str(d.result), s))
    d, s = run_secs([b(1, both)] * (k_ + 1) + [b(1)] * 400)
    check(f"出手後一直確定不了球停了沒 → 停下來，不會拖到逾時{tag_}", "確定不了球停了沒" in str(d.result) and 88 <= s <= 115 and len(d.drags) == 1, (str(d.result), s))
    d, s = run_secs(([b(1)] * 30 + [b(2, both)] * (k_ + 1) + [b(None)] * 30) * 4)
    check(f"每一回合都有出手或換人 → 累計歸零，不會誤停{tag_}", not isinstance(d.result, F.RoundFailed), (str(d.result), len(d.drags)))
    d, s = run_secs([b(1)] * 3 + [b(None)] * 50 + [b(1, both)] * k_ + [b(1)] * 60 + [b(2, both)] * k_)
    check(f"認不出 50 秒後有出手，再等 60 秒 → 出手就重新累計，不會把兩段加起來誤停{tag_}", not isinstance(d.result, F.RoundFailed) and len(d.drags) == 2, (str(d.result), d.drags))
    if real_:
        d = solo([b(1, both), b(1, both), b(1)] + [b(1)] * 5)
        check("多看一張：第 3 張看不到自己的球 → 用這一回合第 2 張的位置出手（同一回合、球沒動），只拉一次", len(d.drags) == 1, d.drags)
        d = solo([b(1, both), b(1, both)] + [b(2, both)] * 3)
        check("多看一張：第 3 張換成別顆 → 第 1 顆不拉，第 2 顆照樣多看一張再拉", len(d.drags) == 1 and "第 2 顆" in d.drags[0][1], d.drags)
        d = solo([b(1, both)] * 28)
        gp_ = d.drags[1][0] - d.drags[0][0] if len(d.drags) > 1 else 0
        check("多看一張：沒射出去要重拉 → 重拉不會再多等（間隔照舊）", len(d.drags) >= 2 and F.RESHOOT_S <= gp_ <= F.RESHOOT_S + 2.5, (gp_, d.drags[:3]))
BE.Eyes.learn_pending = lambda self: False
d, s = run_secs([b(None)] * 200, semi=lambda i: None)
check("半自動：一直認不出輪到誰也不會自己停", not isinstance(d.result, F.RoundFailed), str(d.result))
d, s = run_secs([b(1)] * 30 + [b(2)] * 30 + [b(3)] * 30 + [b(4)] * 30)
check("沒有出手但一直有換人（例如使用者自己在打）→ 每次換人重新累計，不會誤停", not isinstance(d.result, F.RoundFailed), str(d.result))
d, s = run_secs([b(1, dt=60.0)] + [b(1, both)] * 3)
check("兩張之間隔很久 → 最多只算 5 秒", len(d.drags) == 1, (str(d.result), d.drags))

d, s = run_secs(([{"screen": "loading"}] * 8 + [b(None)]) * 25 + [b(1, both)] * 3)
check("一直進出載入畫面、每次只看到一張戰鬥 → 載入的時間不算，不會誤停", len(d.drags) == 1, (str(d.result), d.drags))
d, s = run_secs([b(1)] * 4 + [b(1, dt=15.0)] * 3 + [b(1, both)] * 3)
check("找不到目標時看圖很慢（每張 15 秒）→ 每張最多算 5 秒，不會三張就停", len(d.drags) == 1, (str(d.result), d.drags))

# ---------- 紀錄：end 是這一發、敵人行動前的 ----------


def rows():
    with open(os.path.join(shot_log.DIR, shot_log.FILE), encoding="utf-8") as f:
        return [json.loads(x) for x in f]


open(os.path.join(shot_log.DIR, shot_log.FILE), "w").close()
foe = lambda n: [{"x": .1 * k, "y": .2} for k in range(n)]
solo([b(1, both, foes=foe(5))] * 2 + [b(None, foes=foe(5), dt=1.0)] + [b(None, foes=foe(2), dt=3.0)] + [b(2, both, foes=foe(4))] * 3)
r = rows()[0]
check("end：剛出手 1 秒的畫面不算（球還沒動），用球停之後那張", r["end"]["dt"] >= F.AIM_FRESH_S and len(r["end"]["enemies"]) == 2, r.get("end"))
check("這一發寫了打什麼、怎麼知道輪到誰、位置從哪來", r["kind"] == "ally" and r["turn_how"] == "圓牌" and r["src"]["1"] == "球號" and r["pid"] == os.getpid(), r)
open(os.path.join(shot_log.DIR, shot_log.FILE), "w").close()
solo([b(1, both, foes=foe(5))] * 2 + [b(2, foes=foe(4))] * 2 + [b(None, foes=foe(1))] * 3)
check("已經輪到別顆之後才回到原位：不能算成上一發的結果", all(not x.get("end") for x in rows()), [x.get("end") for x in rows()])
open(os.path.join(shot_log.DIR, shot_log.FILE), "w").close()
d = solo([b(1, both)] * 30)
check("重拉不算第二發：日誌的發數和紀錄一樣", len(d.drags) >= 2 and "撞隊友 1 發" in str(d.logs) and len(rows()) == 1 and len(rows()[0]["pulls"]) == len(d.drags), (len(d.drags), d.logs))
for name, run in MODES[1:]:
    open(os.path.join(shot_log.DIR, shot_log.FILE), "w").close()
    run([b(1, both)] * 2 + [b(2, both)] * 2)
    r = rows()
    check(f"{name}：每一發也有紀錄（目標、輪到誰、位置來源）", len(r) == 1 and r[0]["kind"] == "ally" and r[0]["turn_how"] == "圓牌" and r[0]["src"]["1"] == "球號", r)

# ---------- 聚能（ms/battle/gauge.py）：單人 gauge 開、連線一律開；放手後一張驗證圖，結果寫進這一發 ----------
FX95 = json.load(open(os.path.join(ROOT, "tools", "fixtures", "bond", "20261104-224806", "iphone8", "095.vision.json"), encoding="utf-8"))
D.vision_ocr = lambda png: FX95                 # 真實 fixture：放手後有 FANTASTIC 的畫面


class GDev(Dev):
    """會換算聚能、會截驗證圖的假裝置（截圖時間＝拉完後 0.2 秒；fail 就丟例外）。"""
    fail = False

    def gauge_pull(self, target):
        return target - 5, target + 5

    def gauge_snap(self, png):
        self.snaps = getattr(self, "snaps", 0) + 1
        if self.fail:
            raise RuntimeError("截圖壞了")
        return {"png": png, "t0": NOW[0] + 0.1, "t1": NOW[0] + 0.3, "cap": NOW[0] + 0.2}

    def to_game(self, items):
        return items


_Dev = Dev
for fail in (False, True):
    Dev = type("GDevX", (GDev,), {"fail": fail})
    open(os.path.join(shot_log.DIR, shot_log.FILE), "w").close()
    d = solo([b(1, both)] * 2 + [b(2, both)] * 2, acc={"gauge": True})
    r = rows()
    want = "unknown" if fail else "ok"
    check(f"單人 gauge 開（截圖{'失敗' if fail else '正常'}）：拉 480（裝置換算）、日誌寫聚能目標、紀錄 gauge={want}",
          len(d.drags) == 2 and len(r) == 2 and all(x["ms"] == 480 and x["gauge_ms"] == 485 and x["gauge"] == want for x in r)
          and "聚能 485ms" in d.drags[0][1] and sum(x.startswith("[iphone8] 聚能：" + ("成功" if not fail else "看不到")) for x in d.logs) == 2, (d.drags, r, d.logs[-5:]))
    check("單人 gauge 開：每一發 drag 都帶 gauge=True（越獄機走 gshot）", d.gauge_kw == [{"gauge": True}] * 2, d.gauge_kw)
    open(os.path.join(shot_log.DIR, shot_log.FILE), "w").close()
    d = coop([b(1, both)] * 2 + [b(2, both)] * 2)
    r = rows()
    check(f"連線（截圖{'失敗' if fail else '正常'}）：拉 480、紀錄 gauge={want}，出手時序和沒有聚能時一樣（1 發）",
          len(d.drags) == 1 and len(r) == 1 and r[0]["ms"] == 480 and r[0]["gauge"] == want and d.snaps == 1, (d.drags, r))
    check("連線：聚能那一發 drag 帶 gauge=True", d.gauge_kw == [{"gauge": True}], d.gauge_kw)
Dev = _Dev
open(os.path.join(shot_log.DIR, shot_log.FILE), "w").close()
d = solo([b(1, both)] * 2 + [b(2, both)] * 2, acc={"shot_ms": 160})
r = rows()
check("單人 gauge 沒開（訓練冒險）：照關卡 shot_ms、不截驗證圖、紀錄沒有 gauge", len(r) == 2 and all(x["ms"] == 160 and "gauge" not in x for x in r), r)
check("單人 gauge 沒開：drag 不帶 gauge（照舊 touch swipe）", d.gauge_kw == [{}] * 2, d.gauge_kw)

# ---------- 看箭頭找球（aim_probe，2026-12-22）：三個流程都要接對；辨識、觸發條件在 test_aim_probe ----------
from ms.battle import aim_probe as AP  # noqa: E402
from ms.core import devices as _DV  # noqa: E402
_sw = _DV.aim_probe_on.__globals__["AIM_PROBE"]
_sw0 = dict(_sw)
_find, _env = AP.AR.find, os.environ.get("MS_AIM_PROBE")
_probe = lambda self, p1, p2, why: (self.__dict__.setdefault("probes", []).append(NOW[0]), ([None] * 4, {"mode": "ok"}))[1]
hid = {2: B_, 3: C_}                                  # 第 1 顆看不到，別的球看得到、沒動
for name, run in MODES:
    if name == "刷羈絆":
        run = lambda v, _r=run: _r(v, name="iphone8")
    Dev.can_switch, Dev.aim_probe = True, _probe
    AP.AR.find = lambda *a: ({"x": 0.4, "y": 0.45, "score": 2000.0}, "測試")
    guess = AP.step
    AP.step = lambda d, e, k, have, log, sure=True: guess(d, e, k, have, log, True)      # 刷羈絆「認出自己是第幾顆」由 test_aim_probe 測
    try:
        os.environ.pop("MS_AIM_PROBE", None)
        AP.OFF.clear()
        _sw.update(iphone8=False)                    # iPhone 8 正式預設是開（12/22 實機驗過）：這裡關掉，測關著時照舊
        d = run([b(1, hid)] * 8)
        _sw.update(_sw0)
        check(f"{name}：找不到自己的球、功能關著 → 不探測、不拉", not d.drags and not hasattr(d, "probes"), (d.drags, d.result))
        d = run([b(1, hid)] * 8)                     # 正式預設：不用環境變數就會探測
        check(f"{name}：開著 → 探測一次、拉一次、註明位置來源", len(getattr(d, "probes", [])) == 1 and len(d.drags) == 1 and "（位置：箭頭）" in d.drags[0][1],
              (getattr(d, "probes", None), d.drags, d.result))
        d = run([b(1, both)] * 3)
        check(f"{name}：看得到自己的球 → 不探測、照常拉", not hasattr(d, "probes") and len(d.drags) == 1, (d.drags, d.result))
        fly = dict(hid)                              # 探測一送出，第 2 顆就被撞開
        Dev.aim_probe = lambda self, p1, p2, why: (fly.update({2: (0.7, 0.5)}), _probe(self, p1, p2, why))[1]
        d = run([b(1, fly)] * 10)
        check(f"{name}：探測後別的球動了 → 不拉、這台不再探測", len(getattr(d, "probes", [])) == 1 and not d.drags and "iphone8" in AP.OFF,
              (getattr(d, "probes", None), d.drags, AP.OFF))
    finally:
        _sw.update(_sw0)
        Dev.can_switch, AP.AR.find, AP.step = False, _find, guess
        del Dev.aim_probe
        AP.OFF.clear()
        os.environ.pop("MS_AIM_PROBE", None)
        if _env is not None:
            os.environ["MS_AIM_PROBE"] = _env

# 2026-12-22 審查：誤判成「可能射出去了」只能關掉探測，不能把整場／整回合停掉（以前 eyes.fired 沒帶位置，單人 90 秒後 RoundFailed）
for name, run in MODES:
    if name == "刷羈絆":
        run = lambda v, _r=run: _r(v, name="iphone8")
    Dev.can_switch, AP.AR.find = True, lambda *a: (None, "測試")
    Dev.aim_probe = lambda self, p1, p2, why: (self.views.__setitem__(slice(self.i, self.i + 6), [b(1, hid)] * 6), _probe(self, p1, p2, why))[1]
    guess = AP.step
    AP.step = lambda d, e, k, have, log, sure=True: guess(d, e, k, have, log, True)
    try:
        os.environ["MS_AIM_PROBE"] = "verify"
        AP.OFF.clear(), AP.VERIFIED.clear(), AP.PASSED.clear()
        d = run([b(1, {**both, 3: C_})] * 120)      # 探測後球號被蓋住 6 張（aim_probe 換掉），之後一直停在原位
        check(f"{name}：探測誤判成射出去 → 這台不再探測；球停在原位就再拉，不停整場", len(getattr(d, "probes", [])) == 1 and "iphone8" in AP.OFF
              and len(d.drags) >= 1 and not isinstance(d.result, Exception), (getattr(d, "probes", None), d.drags[:3], d.result, AP.OFF))
    finally:
        Dev.can_switch, AP.AR.find, AP.step = False, _find, guess
        del Dev.aim_probe
        AP.OFF.clear()
        os.environ.pop("MS_AIM_PROBE", None)
        if _env is not None:
            os.environ["MS_AIM_PROBE"] = _env

# 同一件事，一般模式（探測前看不到球）：手指回起點後箭頭還在（STAYED）→ 之後球號露出來、停在原位就再拉（以前單人 90 秒後停整場）
_loc = AP.AR.locate
for name, run in MODES:
    if name == "刷羈絆":
        run = lambda v, _r=run: _r(v, name="iphone8")
    Dev.can_switch, AP.AR.find = True, lambda *a: (None, AP.AR.STAYED)
    AP.AR.locate = lambda *a, **k: {"x": A[0] * 375, "y": A[1] * 667}
    Dev.aim_probe = lambda self, p1, p2, why: (_probe(self, p1, p2, why), ([type("F", (), {"shape": (667, 375, 3)})()] * 4, {"mode": "ok"}))[1]
    guess = AP.step
    AP.step = lambda d, e, k, have, log, sure=True: guess(d, e, k, have, log, True)
    try:
        os.environ["MS_AIM_PROBE"] = "1"
        AP.OFF.clear()
        d = run([b(1, hid)] * 8 + [b(1, {**both, 3: C_})] * 110)
        check(f"{name}：箭頭沒消失（一般模式）→ 只關掉探測，球露出來就再拉，不停整場", len(getattr(d, "probes", [])) == 1 and "iphone8" in AP.OFF
              and len(d.drags) >= 1 and not isinstance(d.result, Exception), (getattr(d, "probes", None), d.drags[:3], d.result, AP.OFF))
    finally:
        Dev.can_switch, AP.AR.find, AP.AR.locate, AP.step = False, _find, _loc, guess
        del Dev.aim_probe
        AP.OFF.clear()
        os.environ.pop("MS_AIM_PROBE", None)
        if _env is not None:
            os.environ["MS_AIM_PROBE"] = _env

# 刷羈絆房主只認出自己是第 1 顆、第 4 顆是用設定槽位補的：第 4 顆算「還沒認出」，不探測（真的 _play_round 算 slots_guess）
_ds, _rs, _step, SURE = FB.S.deduce_slots, FB.room_slots, AP.step, {}
FB.S.deduce_slots, FB.room_slots = lambda *a, **k: {"host": [1]}, lambda role: [1, 4]
AP.step = lambda d, e, k, have, log, sure=True: (SURE.setdefault(k, sure), "")[1]
try:
    for k in (1, 4):
        bond([b(k, {2: B_, 3: C_})] * 4, slots=(1, 4), players=3)
    check("刷羈絆：認出來的那顆才算確定是自己的，設定槽位補的不算（不探測）", SURE == {1: True, 4: False}, SURE)
finally:
    FB.S.deduce_slots, FB.room_slots, AP.step = _ds, _rs, _step

print("\nALL TESTS PASSED" if not FAILS else f"\n{len(FAILS)} FAILED")
sys.exit(1 if FAILS else 0)
