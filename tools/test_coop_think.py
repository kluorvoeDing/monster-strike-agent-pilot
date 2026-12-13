"""
連線「隊友思考中交叉通報認回合」、全房空等診斷、四台狀態短句（farm_coop.py，2026-12-11）的離線測試。只讀圖、不碰手機。

真實畫面（OCR 都是 Mac Vision 的 .vision.json）：
- tools/fixtures/bond/20261104-224806/：三台同時錄的刷羈絆（iPad＝K2 房主第 1、3 格，iPhone 8＝4-3 第 2 格，主手機＝K.L 第 4 格）。
  22:52:17～26 輪到第 2 格（三台圓牌都說 2）：iPad 083／085、主手機 105／108 讀到「第 2 格思考中」，iPhone 8 自己 102～104 沒有。
- tools/fixtures/coop_think_1211/：12/11 02:26:51→02:27:54 主手機第 3 顆空等那一段（四台連線 神聖反律）。
  main16pm_022731_own_turn_ok_cover：自己的回合，SS 的 OK 蓋住圓牌（TurnReader 認不出），畫面沒有思考中，球號樣板找得到第 3 顆；
  iphone7_022710_teammate_reads_slot3：同一段時間 iPhone 7 讀到「第 3 格思考中」（只有這一台有存圖）。
標「重建」的是：同一張真實讀數拿來當第二台的讀數、時間軸、假看盤（只給輪到誰／球在哪）。
"""
import json
import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
_TMP = tempfile.mkdtemp(prefix="coop_think_")
os.environ.setdefault("MS_SHOTS_DIR", os.path.join(_TMP, "shots"))      # 不寫進真正的 shots.jsonl
FX = os.path.join(ROOT, "tools", "fixtures")
from ms.core.devices import GAME_RECTS, TEAM_NAME_Y  # noqa: E402
from ms.screens import common as SC  # noqa: E402
from ms.battle import turn as TV  # noqa: E402
import coop_screens as C  # noqa: E402
import farm_event as FE  # noqa: E402

for k, n in (("LEDGER", "ledger.json"), ("STATUS", "status.json"), ("STOPFILE", "x.stop"), ("PAUSEFILE", "x.pause"), ("BOARD_DIR", "boards")):
    setattr(FE, k, os.path.join(_TMP, n))          # 不碰正式的帳本、狀態檔、停止檔
LOGS = []
FE.log = LOGS.append
import farm_coop as P  # noqa: E402
P.log = LOGS.append

FAILS = []


def check(name, ok, got=""):
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"：{got}"))
    if not ok:
        FAILS.append(name)


def vis(rel, dev):
    it = json.load(open(os.path.join(FX, rel), encoding="utf-8"))
    x0, y0, x1, y1 = GAME_RECTS[dev]
    return [dict(i, x=(i["x"] - x0) / (x1 - x0), y=(i["y"] - y0) / (y1 - y0)) for i in it if x0 <= i["x"] <= x1]


def bond(dev, n):
    return vis(f"bond/20261104-224806/{dev}/{n:03d}.vision.json", dev)


def bar(dev, items):
    return SC.team_bar(items, TEAM_NAME_Y[dev])


T11 = "coop_think_1211/"
M16 = vis(T11 + "main16pm_022731_own_turn_ok_cover.vision.json", "main16pm")
M16_JPG = os.path.join(FX, T11, "main16pm_022731_own_turn_ok_cover.jpg")
I7 = vis(T11 + "iphone7_022710_teammate_reads_slot3.vision.json", "iphone7")

# ======================================================================= ① 前提（真實畫面）
for n in (102, 103, 104):
    it = bond("iphone8", n)
    check(f"前提 (a)：iPhone 8 自己的回合（第 2 格，圓牌浮起）{n}：自己畫面沒有思考中",
          not P.own_thinking(it, bar("iphone8", it)), bar("iphone8", it))
for n in (72, 73, 74, 75, 76):
    it = bond("ipad", n)
    check(f"前提 (a)：iPad（K2）自己的回合（第 1 格）{n}：自己畫面沒有思考中", not P.own_thinking(it, bar("ipad", it)), bar("ipad", it))
_FRUIT = TV.fruit_states
_NO_FRUIT = lambda a, dev, slots=(1, 2, 3, 4): {k: ("?", 0.0) for k in slots}   # noqa: E731（重建：沒有果實欄的卡，或果實欄也被蓋住）
TV.fruit_states = _NO_FRUIT
check("前提 (a)：12/11 主手機自己的回合（OK 蓋住圓牌）：自己畫面沒有思考中、圓牌／卡面認不出（真實圖，果實欄關掉）",
      not P.own_thinking(M16, bar("main16pm", M16)) and TV.TurnReader("main16pm").read(M16_JPG, GAME_RECTS["main16pm"])[0] is None
      and C.classify(M16) == "battle")
TV.fruit_states = _FRUIT
check("同一張（真實圖）：2026-12-11 起看果實欄就認得出輪到第 3 格（不用互報）",
      TV.TurnReader("main16pm").read(M16_JPG, GAME_RECTS["main16pm"]) == (3, "果實欄"), TV.TurnReader("main16pm").read(M16_JPG, GAME_RECTS["main16pm"]))
for n in (81, 82):
    it = bond("ipad", n)
    check(f"只讀到半個「思」（真實 iPad {n}：隊伍列第 2 格）：coop_screens 照樣回 shoot，但 own_thinking 算有思考中（互報不會成立）",
          C.step("battle", it, {"acc": {"target": {}, "role": "join"}})["kind"] == "shoot" and bar("ipad", it)["thinking"] == 2
          and P.own_thinking(it, bar("ipad", it)))
th_same = {(d, n): bar(d, bond(d, n))["thinking"] for d, n in (("ipad", 83), ("ipad", 85), ("main16pm", 105), ("main16pm", 108))}
check("前提 (b)：同一時間 iPad、主手機都讀到「第 2 格思考中」＝iPhone 8 的格（三台格號一致）", set(th_same.values()) == {2}, th_same)
check("12/11：iPhone 7 在主手機空等時讀到「第 3 格思考中」", bar("iphone7", I7)["thinking"] == 3, bar("iphone7", I7))
nm = {}
for d, ns in (("iphone8", range(94, 98)), ("main16pm", range(96, 100)), ("ipad", range(72, 77))):
    for n in ns:
        for k, v in bar(d, bond(d, n))["names"].items():
            nm.setdefault(k, set()).add(SC.norm(v)[:2])
check("前提 (b)：22:52 同一回合三台隊伍列每一格讀到的名字開頭都一樣（K2／4-／K2）",
      nm.get(1) == {"K2"} and nm.get(2) == {"4-"} and nm.get(3, {"K2"}) == {"K2"}, nm)


# ======================================================================= ② think_turn
class E_:
    """假看盤（重建）：只給 think_turn 要的欄位。"""
    def __init__(self, slot=None, n=0, all_down=False):
        self.slot, self.n, self.all_down = slot, n, all_down


FOUR = ["ipad", "main16pm", "iphone8", "iphone7"]


def room(party=FOUR):
    P.PARTY[:] = list(party)
    P.new_room()


T0 = 1_000_000.0
th_ipad, th_main = bar("ipad", bond("ipad", 83))["thinking"], bar("main16pm", bond("main16pm", 105))["thinking"]
th_i7 = bar("iphone7", I7)["thinking"]
room()
P.note_think("ipad", T0 - 2.0, th_ipad, T0)
P.note_think("main16pm", T0 - 1.0, th_main, T0)
r = P.think_turn("iphone8", [2], E_(), False, T0, None, 0.0)
check("2 台隊友 6 秒內都讀到第 2 格（真實讀數）→ 確認輪到第 2 格，依據最早的截圖時間", r is not None and r[0] == 2 and r[1] == T0 - 2.0
      and "ipad" in r[2] and "main16pm" in r[2], r)
r_eq = P.think_turn("iphone8", [2], E_(slot=2, n=1), False, T0, None, 0.0)
check("自己的圓牌也說第 2 格（只看到一張）→ 一樣確認", r_eq is not None and r_eq[0] == 2, r_eq)
check("自己的圓牌說輪到別格（第 1 格）→ 不確認", P.think_turn("iphone8", [2], E_(slot=1, n=3), False, T0, None, 0.0) is None)
check("四張卡都確定在原位（沒人的回合）→ 不確認", P.think_turn("iphone8", [2], E_(all_down=True), False, T0, None, 0.0) is None)
check("本台畫面上有思考中 → 不確認", P.think_turn("iphone8", [2], E_(), True, T0, None, 0.0) is None)
check("不是自己的格（我是第 4 格）→ 不確認", P.think_turn("iphone8", [4], E_(), False, T0, None, 0.0) is None)
check("不知道自己是第幾格 → 不確認", P.think_turn("iphone8", [], E_(), False, T0, None, 0.0) is None)
check("過期：讀數在 6 秒前 → 不確認", P.think_turn("iphone8", [2], E_(), False, T0 + 4.5, None, 0.0) is None)
room()
P.note_think("ipad", T0 - 2.0, th_ipad, T0)
check("只有 1 台隊友讀到 → 不確認", P.think_turn("iphone8", [2], E_(), False, T0, None, 0.0) is None)
P.note_think("main16pm", T0 - 1.0, 4, T0)
check("另一台最新讀到的是別格（第 4 格）→ 不算數，不確認", P.think_turn("iphone8", [2], E_(), False, T0, None, 0.0) is None)
P.note_think("main16pm", T0 - 0.5, None, T0)
check("那台最新一張讀不到（None）→ 仍不確認", P.think_turn("iphone8", [2], E_(), False, T0, None, 0.0) is None)
P.note_think("main16pm", T0 - 0.2, th_main, T0)
check("那台最新又讀到第 2 格 → 確認", (P.think_turn("iphone8", [2], E_(), False, T0, None, 0.0) or [0])[0] == 2)
P.note_think("main16pm", T0 + 0.5, None, T0 + 0.5)
check("（審查 B1-c）讀到第 2 格之後較新的一張是 None → 作廢（None 蓋得掉）", P.think_turn("iphone8", [2], E_(), False, T0 + 1, None, 0.0) is None)
room()
P.note_think("ipad", T0 - 4.0, th_ipad, T0)
P.note_think("main16pm", T0 - 1.0, th_main, T0)
check("（審查 B1-b）支持的隊友最新的第 2 格讀數在 4 秒前（超過 3 秒）→ 那台不算，不確認",
      P.think_turn("iphone8", [2], E_(), False, T0, None, 0.0) is None)
room()
for i in range(14):                                    # 第 2 格從 -26 秒起一直被讀到思考中（一回合約 30 秒）
    for d in ("ipad", "main16pm"):
        P.note_think(d, T0 - 26 + 2 * i, 2, T0 - 26 + 2 * i)
check("（審查 B1-a）這一格 26 秒前就被讀到思考中（超過 25 秒）→ 不用互報", P.think_turn("iphone8", [2], E_(), False, T0 + 1, None, 0.0) is None)
room()
P.note_fire("ipad", 1, T0 - 60)
P.note_snap("iphone7", "battle", E_(slot=2, n=3), T0 - 27)
P.note_think("ipad", T0 - 1.5, 2, T0)
P.note_think("main16pm", T0 - 1.0, 2, T0)
check("（審查 B1-a）第 2 格 27 秒前就有台看到浮起（pend）→ 不用互報", P.think_turn("iphone8", [2], E_(), False, T0, None, 0.0) is None)

# 審查 B1 重現（repro.py 情境）：四人房，iPhone 8（第 2 格）這一回合逾時沒出手、換 iPhone 7（第 3 格）；ipad／main16pm 漏讀新的「3」
for last_shot, shot_slot, nm_ in ((0.0, None, "這一場還沒出過手"), (T0 - 100, 2, "上一輪出過手")):
    room()
    P.note_fire("ipad", 1, T0 - 60)
    P.note_think("ipad", T0 - 4, 2, T0 - 4)
    P.note_think("main16pm", T0 - 3, 2, T0 - 3)
    P.note_think("iphone7", T0 - 3.5, 2, T0 - 3.5)
    P.note_think("iphone7", T0 + 1, None, T0 + 1)
    P.note_think("ipad", T0 + 1.2, None, T0 + 1.2)
    P.note_think("main16pm", T0 + 1.5, None, T0 + 1.5)
    check(f"（審查 B1 重現）四人房：我的回合逾時換人、沒出手（{nm_}）→ 舊的「第 2 格思考中」不會讓我拉",
          P.think_turn("iphone8", [2], E_(), False, T0 + 2, shot_slot, last_shot) is None)
room(["iphone8", "iphone7"])
for i in range(15):                                    # 對方從 -29 秒起一直讀到第 3 格（我的回合）……
    P.note_think("iphone7", T0 - 29 + 2 * i, 3, T0 - 29 + 2 * i)
check("（審查 B1 重現）兩人房：對方連續讀到我的第 3 格已經 29 秒（逾時換人前一刻）→ 不用互報",
      P.think_turn("iphone8", [1, 3], E_(), False, T0 + 0.5, None, 0.0) is None)
room(["iphone8", "iphone7"])
P.note_think("iphone7", T0 - 2, 3, T0 - 2)
P.note_think("iphone7", T0 - 0.8, 3, T0 - 0.8)
P.note_think("iphone7", T0 + 0.2, None, T0 + 0.2)
check("（審查 B1 重現）兩人房：對方最新一張讀不到 → 不確認", P.think_turn("iphone8", [1, 3], E_(), False, T0 + 0.5, None, 0.0) is None)
room(["iphone8", "iphone7"])
P.note_think("iphone7", T0 - 6, 3, T0 - 6)
P.note_think("iphone7", T0 - 4, 3, T0 - 4)
check("兩人房：對方連續 2 張但最新那張在 4 秒前 → 不確認", P.think_turn("iphone8", [1, 3], E_(), False, T0, None, 0.0) is None)

# excl 要有佐證（審查 Q1）
room()
P.note_think("iphone8", T0, 1, T0)
check("（Q1）只有一張讀到第 1 格思考中 → 還不寫 excl", not P.TEAM["excl"].get("iphone8"), P.TEAM["excl"])
P.note_think("iphone8", T0 + 1.5, 1, T0 + 1.5)
check("（Q1）同一台連續 2 張都讀到第 1 格 → 寫 excl", P.TEAM["excl"].get("iphone8") == {1}, P.TEAM["excl"])
room()
P.note_think("ipad", T0, 3, T0)
P.note_think("iphone8", T0 + 1, 3, T0 + 1)
check("（Q1）別台 3 秒內也讀到同一格 → 寫 excl", P.TEAM["excl"].get("iphone8") == {3}, P.TEAM["excl"])
room()
P.note_think("ipad", T0, 4, T0)
P.note_think("iphone8", T0 + 1, 3, T0 + 1)
P.note_think("iphone8", T0 + 2, None, T0 + 2)
check("（Q1）一次讀到、別台讀的是別格 → 不寫", not P.TEAM["excl"].get("iphone8"), P.TEAM["excl"])

# 出手後：同一回合不會因為隊友畫面還留著思考中而重拉
room()
P.note_fire("iphone8", 2, T0)
for d, dt_ in (("ipad", 2.5), ("main16pm", 3.0)):
    P.note_think(d, T0 + dt_, 2, T0 + 4)
check("自己剛出手、還沒有別台出手：隊友還讀到第 2 格（球在飛）→ 不確認（不重拉）",
      P.think_turn("iphone8", [2], E_(), False, T0 + 12, 2, T0) is None)
P.note_fire("iphone7", 3, T0 + 20)
check("別台出手之後，之前的讀數不算（要在全房最後一發之後）→ 不確認",
      P.think_turn("iphone8", [2], E_(), False, T0 + 22, 2, T0) is None)
P.note_think("ipad", T0 + 40, 2, T0 + 41)
P.note_think("main16pm", T0 + 41, 2, T0 + 41)
check("別台出過手、之後兩台又讀到第 2 格 → 新的一回合，確認", (P.think_turn("iphone8", [2], E_(), False, T0 + 42, 2, T0) or [0])[0] == 2)

# 三人房房主有兩格：兩格同時成立（不可能的讀數）就不用
room(["ipad", "iphone8", "iphone7"])
P.note_think("iphone8", T0 - 1, 1, T0)
P.note_think("iphone7", T0 - 1, 1, T0)
check("三人房：2 台隊友都讀到房主的第 1 格 → 確認第 1 格", (P.think_turn("ipad", [1, 3], E_(), False, T0, None, 0.0) or [0])[0] == 1)
P.note_think("iphone8", T0 - 0.5, 3, T0)
check("三人房：兩台說的不一樣（一台第 1、一台第 3）→ 不確認", P.think_turn("ipad", [1, 3], E_(), False, T0, None, 0.0) is None)

# 兩人房：對方連續 2 張
TWO = ["iphone8", "iphone7"]
room(TWO)
P.note_think("iphone7", T0 - 3, 3, T0)
check("兩人房：對方只讀到 1 張 → 不確認", P.think_turn("iphone8", [1, 3], E_(), False, T0, None, 0.0) is None)
P.note_think("iphone7", T0 - 1.5, 3, T0)
check("兩人房：對方連續 2 張都讀到第 3 格 → 確認", (P.think_turn("iphone8", [1, 3], E_(), False, T0, None, 0.0) or [0])[0] == 3)
P.note_think("iphone7", T0 - 0.5, None, T0)
check("兩人房：對方最新一張沒讀到（像 iPhone 8 真實的一張有一張沒有）→ 不確認", P.think_turn("iphone8", [1, 3], E_(), False, T0, None, 0.0) is None)
room(TWO)
P.note_think("iphone7", T0 - 1.5, 3, T0)
P.note_think("iphone7", T0 - 0.5, 3, T0)
check("兩人房：冷卻內（同一顆 18 秒內）→ 不確認",
      P.note_fire("iphone7", 2, T0 - 2) or P.think_turn("iphone8", [1, 3], E_(), False, T0, 3, T0 - 10) is None)
check("新的一間（new_room）：思考中讀數、出手紀錄、順序、格號都清掉",
      P.new_room() or (P.TEAM["think"] == {} and P.TEAM["fires"] == {} and P.TEAM["order"] == [] and P.TEAM["slots"] == {} and P.TEAM["room"] == {}))

# ======================================================================= ③ 接進 _play_round（真實 OCR＋真實看盤；12/11 主手機空等那一張）
# 這一段測互報本身：那一張的果實欄認得出第 3 格，所以把果實欄關掉（重建：自己的眼睛圓牌、果實欄、卡面都認不出），到檔尾都關著。
# 隊伍列 hud（ms/battle/hud.py）在這一張也有把握看到第 3 格浮起，一樣關掉（MS_USE_HUD_ONNX=0），到檔尾才還原。
from ms.battle import eyes as EY  # noqa: E402
TV.fruit_states = _NO_FRUIT
_e = EY.Eyes("main16pm", GAME_RECTS["main16pm"])
_s = _e.see(M16_JPG, M16, time.time())
check("同一張（真實圖）、果實欄關掉、hud 開著：hud 有把握看到第 3 格（依據寫 hud）",
      _s == 3 and _e.how == "hud", (_s, _e.how, _e.hud_how))
_HUD_ENV = os.environ.get("MS_USE_HUD_ONNX")
os.environ["MS_USE_HUD_ONNX"] = "0"
class Done(Exception):
    pass


class Dev:
    can_switch, cheap_look, settle, guard_app, drag_hold_ms = False, True, 0, False, 30

    def __init__(self, name, frames, png):
        self.name, self.rect, self.frames, self.last_png = name, GAME_RECTS[name], list(frames), png
        self.ev, self.kept = [], []

    def look(self):
        if not self.frames:
            raise Done()
        return self.frames.pop(0)

    def tap(self, x, y, why):
        self.ev.append(("tap", why))

    def drag(self, a, b, ms, why):
        self.ev.append(("drag", why))

    def keep(self, tag):
        self.kept.append(tag)

    def ss(self):
        return None

    def aspect(self):
        return 0.46

    def in_game(self):
        return True

    def mean_rgb(self, *a):
        return (130, 117, 72)


class Rec:
    def __init__(self):
        self.fires, self.counts = [], {}

    def fire(self, *a):
        self.fires.append(a)

    def fired(self, *a):
        pass

    observe = close = fired


TGT = dict(P.E.load_stage("roa"), aim="ally", ss=False)


def run(dev, slots=(3,), eyes_cls=None, seed=None):
    """跑戰鬥畫面的 _play_round：frames 看完就結束。seed(now) 在開始前放隊友讀數。"""
    saved = (P.my_slots, P.BE.Eyes, P.show_route, P.save_board)
    P.my_slots = lambda name, its: list(slots)
    if eyes_cls:
        P.BE.Eyes = eyes_cls
    P.show_route = P.save_board = lambda *a, **k: None
    rec = Rec()
    try:
        if seed:
            seed(time.time())
        acc = {"target": TGT, "role": "join", "host_name": "K2", "joiners": 3}
        P._play_round(dev, acc, "device:think_test", {"acc": acc}, rec)
    except Done:
        pass
    finally:
        P.my_slots, P.BE.Eyes, P.show_route, P.save_board = saved
    return rec


NAMES0 = {"ipad": "K2", "main16pm": "K.L", "iphone8": "A02", "iphone7": "A03"}
P.NAMES.update(NAMES0)


def seed2(now):     # 重建：iPhone 7 的真實讀數（第 3 格），同一張也當 iPhone 8 的讀數（只有 iPhone 7 有存圖）
    P.TEAM["slots"]["main16pm"] = [3]          # 真的 my_slots 會登記（這裡換成固定值）
    P.TEAM["fires"]["iphone7"] = now - 20.0
    P.TEAM["fire_t"] = now - 20.0
    P.note_think("iphone7", now - 2.0, th_i7, now)
    P.note_think("iphone8", now - 1.0, th_i7, now)


def seed1(now):
    P.TEAM["fires"]["iphone7"] = now - 20.0
    P.TEAM["fire_t"] = now - 20.0
    P.note_think("iphone7", now - 2.0, th_i7, now)


room()
LOGS.clear()
d = Dev("main16pm", [M16, M16], M16_JPG)
rc = run(d, seed=seed2)
drags = [w for k, w in d.ev if k == "drag"]
check("12/11 主手機空等那一張（真實圖＋真實看盤）＋2 台隊友讀到第 3 格 → 拉第 3 顆，發射文字、紀錄都標「隊友思考中互報」",
      len(drags) == 1 and drags[0].startswith("發射：第 3 顆") and P.THINK_SRC in drags[0] and rc.fires and rc.fires[0][0] == 3
      and rc.fires[0][-1]["turn_how"] == P.THINK_SRC, (d.ev, LOGS[-5:]))
check("　日誌寫明來源、哪幾台、自己的圓牌認不出、順序印證", any("來源：隊友思考中互報" in x and "iphone7" in x and "認不出" in x and "順序" in x for x in LOGS), LOGS[-5:])
check("　出手寫進全房紀錄（最後一發、順序）", P.TEAM["fires"].get("main16pm") and P.TEAM["order"][-1][1:] == (3, "main16pm"), P.TEAM["order"])
st = json.load(open(FE.STATUS, encoding="utf-8"))
check("　狀態檔 meta：主手機 p＝3（格號）、出手後下一張 state＝wait「已出手，等球停」、t 是剛剛（不會又認成輪到自己）",
      st["meta"]["main16pm"]["p"] == 3 and st["meta"]["main16pm"]["state"] == "wait" and st["devs"]["main16pm"] == "已出手，等球停"
      and abs(st["meta"]["main16pm"]["t"] - time.time()) < 30, (st.get("meta"), st.get("devs")))

room()
d = Dev("main16pm", [M16, M16, M16], M16_JPG)
run(d, seed=seed1)
st = json.load(open(FE.STATUS, encoding="utf-8"))
check("同一張只有 1 台隊友讀到 → 不拉（圓牌認不出，原本就不拉）",
      not [1 for k, w in d.ev if k == "drag"], d.ev)
check("　狀態：全房最近讀到的是自己的第 3 格 → 「輪到出手（確認畫面中）」、state＝turn",
      st["devs"]["main16pm"] == "輪到出手（確認畫面中）" and st["meta"]["main16pm"]["state"] == "turn", st["devs"])
TV.fruit_states = _FRUIT
room()
d = Dev("main16pm", [M16, M16, M16], M16_JPG)
rc = run(d, seed=seed1)
TV.fruit_states = _NO_FRUIT
check("同一張、果實欄打開（真實圖＋真實看盤）：只有 1 台隊友讀到也會拉第 3 顆，紀錄 turn_how＝果實欄",
      [w for k, w in d.ev if k == "drag"][:1] and [w for k, w in d.ev if k == "drag"][0].startswith("發射：第 3 顆")
      and rc.fires and rc.fires[0][0] == 3 and rc.fires[0][-1]["turn_how"] == "果實欄", (d.ev, [f[-1].get("turn_how") for f in rc.fires]))


class NoBallEyes:
    """假看盤（重建）：圓牌認不出（slot None），球號只看到第 1、2、4 顆（自己的第 3 顆找不到）。"""
    POS = {1: (0.93, 0.66), 2: (0.11, 0.60), 4: (0.77, 0.55)}

    def __init__(self, name, rect):
        self.slot, self.n, self.err, self.how, self.turn_t, self.pos, self.turn_id, self.all_down = None, 1, "", "", float("inf"), {}, 1, False

    def see(self, png, items, t, strip):
        self.pos = {n: (x, y, t, "球號") for n, (x, y) in self.POS.items()}
        return None

    def balls(self, since=None):
        return {}

    def ready(self, *a):
        return {}

    def add(self, *a, **k):
        pass

    def add_text(self, *a, **k):
        return 0

    fired = away = interrupt = add


room()
_zoom, P.D.zoom_items = P.D.zoom_items, lambda *a, **k: []
d = Dev("main16pm", [M16, M16, M16], M16_JPG)
run(d, eyes_cls=NoBallEyes, seed=seed2)
P.D.zoom_items = _zoom
st = json.load(open(FE.STATUS, encoding="utf-8"))
check("確認輪到第 3 格，但找不到自己的球 → 不射（不盲射）", not [1 for k, w in d.ev if k == "drag"], d.ev)
check("　狀態：「找不到球（已等 Ns）」、state＝noball", st["devs"]["main16pm"].startswith("找不到球（已等 ") and st["meta"]["main16pm"]["state"] == "noball",
      st["devs"])

# excl 寫入不再被「別人思考中就等」擋住（以前只在 shoot 分支記）
room()
d = Dev("iphone8", [bond("iphone8", 96), bond("iphone8", 96)], os.path.join(FX, "bond/20261104-224806/iphone8/096.png"))
P.NAMES.update(iphone8="4-3")
run(d, slots=(2,))
check("戰鬥畫面有思考中（真實 iPhone 8 096：第 1 格，連續 2 張）→ coop_screens 回等待，但 excl 照樣記到第 1 格",
      C.step("battle", bond("iphone8", 96), {"acc": {"target": TGT, "role": "join"}})["kind"] == "wait"
      and P.TEAM["excl"].get("iphone8") == {1}, P.TEAM["excl"])
check("　思考中讀數也記進全房（diag／互報用）", P.TEAM["think"].get("iphone8") and P.TEAM["think"]["iphone8"][-1][1] == 1, P.TEAM["think"])
src = open(os.path.join(ROOT, "farm_coop.py"), encoding="utf-8").read()
check("死碼移除：farm_coop 不再寫 mem[\"last_thinking\"]、沒有每台 90 秒 idle 日誌", 'last_thinking' not in src and "NO_TURN_S" not in src
      and "idle_logged" not in src)
P.NAMES.update(NAMES0)

# ======================================================================= ④ 全房空等診斷（時間軸模擬，重建）


class Sn:
    def __init__(self, slot=None, n=0, all_down=False):
        self.slot, self.n, self.all_down = slot, n, all_down


def sim(events, until, step=0.5):
    """events：[(時間, 函式)]，照時間做；每 step 秒呼叫一次 diag_line。回傳記到的行。"""
    out, ev = [], sorted(events, key=lambda e: e[0])
    t = T0
    while t <= until:
        while ev and ev[0][0] <= t:
            ev.pop(0)[1]()
        line = P.diag_line(t)
        if line:
            out.append((t, line))
        t += step
    return out


def snaps(t, slot=None, n=0, all_down=False, noball=None):
    def f():
        for d in FOUR:
            P.note_snap(d, "battle", Sn(slot, n, all_down), t, noball.get(d, 0.0) if noball else 0.0)
    return f


def normal_turn(start, k, think_from, shot_at, shooter, recall_every=2, down=True):
    """正常一回合：start 出手的球在飛（8 秒，射手的卡還浮著）→ 敵人行動（四張卡都在原位，down＝圓牌看得到）→ think_from 輪到 k：
    三台隊友每 1.5 秒看一張，每 recall_every 張讀到一次（OCR 常漏讀）。down=False＝圓牌全被 OK 蓋住，看不出四張都在原位。"""
    ev = [(start + x, snaps(start + x, all_down=down and start + 8 <= start + x < think_from))
          for x in range(0, int(shot_at - start) + 1)]
    i = 0
    t = think_from
    while t < shot_at:
        for d in FOUR:
            if d != shooter:
                ev.append((t, (lambda d=d, t=t, hit=(i % recall_every == 0): P.note_think(d, t, k if hit else None, t))))
        i += 1
        t += 1.5
    ev.append((shot_at, lambda: P.note_fire(shooter, k, shot_at)))
    return ev


room()
P.note_think("ipad", T0, None, T0)                      # 開打
ev = []
order = [(1, "ipad"), (2, "iphone7"), (3, "main16pm"), (4, "iphone8")] * 2
t, gaps = T0, [18, 16, 21, 24, 13, 19, 17, 22]          # 12/10–12/11 的節奏：中位數 18 秒、p90 24 秒
for (k, shooter), g in zip(order, gaps):
    ev += normal_turn(t, k, t + g - 7.0, t + g, shooter)     # 思考中出現在出手前 7 秒（機器人看到自己的回合到出手）
    t += g
out = sim(ev, t + 1)
check("正常節奏（8 回合、間隔 13～24 秒、思考中出手前 7 秒才出現、OCR 一半漏讀、圓牌看得到）→ 診斷一行都不記", out == [], out)
room()
P.note_think("ipad", T0, None, T0)
ev, t = [], T0
for (k, shooter), g in zip(order, gaps):
    ev += normal_turn(t, k, t + g - 7.0, t + g, shooter, down=False)
    t += g
out = sim(ev, t + 1)
check("（已知限制）圓牌全被 OK 蓋住時：只有「球飛＋敵人行動」超過 15 秒的那段空檔（間隔 24 秒，+55 出手、+72 才有思考中）記一行，"
      "其餘 7 段不記、不洗版", len(out) == 1 and round(out[0][0] - T0) == 70, [(round(x - T0), y[:40]) for x, y in out])

room()
P.note_think("ipad", T0, None, T0)
ev = normal_turn(T0, 1, T0 + 22.0, T0 + 28.0, "ipad")
ev += [(T0 + x, snaps(T0 + x, all_down=True)) for x in range(0, 18)]   # 四張卡都在原位到 +17 秒（球在飛、敵人行動、過場）
out = sim(ev, T0 + 29)
check("長過場（四張卡都在原位到 +17 秒，+22 秒才有人思考中）→ 不記（空檔從沒人的回合結束才算）", out == [], out)

room()
P.note_think("ipad", T0, None, T0)
P.note_fire("iphone7", 2, T0)
ev = [(T0 + x, snaps(T0 + x, slot=3, n=5, noball={"main16pm": T0 + 3})) for x in range(0, 61)]
out = sim(ev, T0 + 60)
check("真的卡住（第 3 顆的回合 60 秒沒人出手、沒人讀到思考中）→ 只記一行", len(out) == 1 and abs(out[0][0] - (T0 + 15)) < 1.01, out)
ln = out[0][1] if out else ""
check("　那一行：輪到 3P（第 3 顆）、各台看到第幾顆、最近思考中、找不到球、畫面、全房最後一發",
      "輪到 3P（第 3 顆）" in ln and "main16pm：battle，看到第 3 顆×5" in ln and "找不到球" in ln and "沒讀過思考中" in ln
      and "全房最後一發" in ln and "iphone7" in ln, ln)
P.note_fire("main16pm", 3, T0 + 61)
ev = [(T0 + 61 + x, snaps(T0 + 61 + x, slot=4, n=5)) for x in range(0, 30)]
out2 = sim(ev, T0 + 90)
check("下一段空檔又卡住 → 再記一行（每段空檔一行）", len(out2) == 1 and "第 4 顆" in out2[0][1], out2)

room()
P.note_think("ipad", T0, None, T0)
P.note_fire("iphone7", 2, T0)
ev = [(T0 + x, snaps(T0 + x, slot=3, n=5)) for x in range(0, 61)]
ev += [(T0 + 10 + 1.5 * i, (lambda t=T0 + 10 + 1.5 * i: P.note_think("ipad", t, 3, t))) for i in range(34)]
out = sim(ev, T0 + 60)
check("卡住期間隊友一直讀到「第 3 格思考中」（A 擋掉）→ B：第 3 格待出手 30 秒時記一行（出手後第一張 +1 秒起算），只記一行、標明是 B",
      len(out) == 1 and abs(out[0][0] - (T0 + 31)) < 0.6 and "B：第 3 格待出手" in out[0][1] and "A：" not in out[0][1], out)


def incident(down):
    """重建時間軸：12/11 02:26:51 iPhone 7 出手（第 2 顆）→ 02:27:10 起 iPhone 7 讀到「第 3 格思考中」（真實讀數，那張圖），
    之後隊友每 2 秒看一張、一半讀到；主手機（第 3 格）圓牌被 OK 蓋住、看不出浮起 → 02:27:54 iPad 出手（第 4 顆）。
    down＝02:26:59～02:27:09 四張卡都在原位看得到（球停、敵人行動）；False＝全被 OK 蓋住看不出來。"""
    room()
    t_fire = T0 + 0.0                       # 02:26:51
    P.note_think("ipad", t_fire - 60, None, t_fire - 60)       # 開打
    P.note_fire("iphone7", 2, t_fire)
    ev = [(t_fire + x, snaps(t_fire + x, all_down=down and 8 <= x <= 18)) for x in range(0, 64)]
    ev.append((t_fire + 19, lambda: P.note_think("iphone7", t_fire + 19, th_i7, t_fire + 19)))      # 02:27:10
    for i in range(1, 18):
        t_ = t_fire + 19 + 2 * i
        for d in ("iphone7", "iphone8", "ipad"):
            ev.append((t_, (lambda d=d, t_=t_, hit=(i + len(d)) % 2 == 0: P.note_think(d, t_, 3 if hit else None, t_))))
    ev.append((t_fire + 63, lambda: P.note_fire("ipad", 4, t_fire + 63)))                            # 02:27:54
    return sim(ev, t_fire + 63)


out = incident(True)
check("12/11 02:27:10（iPhone 7 讀到第 3 格思考中）→02:27:54：圓牌看得到原位時 → 02:27:40 記一行（B：第 3 格待出手 30 秒）",
      len(out) == 1 and abs(out[0][0] - (T0 + 49)) < 0.6 and "B：第 3 格待出手" in out[0][1] and "輪到 3P（第 3 顆）" in out[0][1]
      and "iphone7 讀到思考中起算" in out[0][1], out)
out = incident(False)
check("　同一段、圓牌全被 OK 蓋住：02:27:06 先由 A 記一行（還沒人讀到思考中），之後 B 不再重複 → 整段只有一行",
      len(out) == 1 and "A：" in out[0][1], out)

# 正常 24 秒回合：第 4 格 +17 秒浮起（四張卡在原位到 +16）、+17 起隊友讀到思考中、+24 出手
room()
P.note_think("ipad", T0 - 60, None, T0 - 60)
P.note_fire("main16pm", 3, T0)
ev = [(T0 + x, snaps(T0 + x, slot=(4 if x >= 17 else None), n=(x - 16 if x >= 17 else 0), all_down=8 <= x <= 16)) for x in range(0, 25)]
ev += [(T0 + 17 + 1.5 * i, (lambda t=T0 + 17 + 1.5 * i, i=i: P.note_think("ipad", t, 4 if i % 2 == 0 else None, t))) for i in range(5)]
ev.append((T0 + 24, lambda: P.note_fire("iphone8", 4, T0 + 24)))
out = sim(ev, T0 + 25)
check("正常 24 秒回合（+17 第 4 格浮起、讀到思考中，+24 出手）→ 兩條規則都不記", out == [], out)
room()
P.note_fire("iphone7", 2, T0)
P.note_snap("iphone7", "battle", Sn(2, 5), T0 + 1, 0.0)
check("剛出手那一格（球在飛、射手的卡還浮著）不算待出手", P.TEAM["pend"] is None, P.TEAM["pend"])
P.note_think("ipad", T0 + 2, 3, T0 + 2)
P.note_snap("ipad", "battle", Sn(4, 2), T0 + 5, 0.0)
check("待出手換成別格就重算（第 3 格 → 第 4 格，從 +5 秒起）", P.TEAM["pend"]["k"] == 4 and P.TEAM["pend"]["t"] == T0 + 5, P.TEAM["pend"])
P.note_fire("ipad", 4, T0 + 9)
check("有人出手 → 待出手清掉", P.TEAM["pend"] is None)

# ======================================================================= ⑤ 狀態短句
room()
P.NAMES.update(NAMES0)
P.merge_names({1: "K2", 2: "A03", 3: "K.L", 4: "A02"})
check("房間位置：merge_names 記下 1P～4P", P.room_pos("main16pm") == 3 and P.room_pos("iphone8") == 4 and P.dev_pos("ipad") == 1)
P.TEAM["slots"].update(main16pm=[3])
check("等待 NP：第 3 格的主人是主手機（3P）", P.wait_text(3) == "等待 3P" and P.wait_text(None) == "等待隊友")
room(["ipad", "iphone8", "iphone7"])
P.merge_names({1: "K2", 2: "A02", 3: "A03"})
P.TEAM["slots"].update(ipad=[1, 3], iphone8=[2], iphone7=[4])
check("三人房：第 4 格是 3P 的人、第 3 格是房主（1P）", P.wait_text(4) == "等待 3P" and P.wait_text(3) == "等待 1P", (P.wait_text(4), P.wait_text(3)))
P.TEAM["slots"].clear()
check("三人房：不知道誰的格 → 等待隊友", P.wait_text(4) == "等待隊友")
room()
m = {"acc": {}}
check("狀態短句：房主選單點擊 → 準備開房（nav）", P.nav_status("event_list", {"kind": "tap", "why": "活動冒險：點 … 很長的原因"}, m, True) == ("準備開房", "nav"))
check("狀態短句：房主隊伍頁點出擊 → 出擊開房", P.nav_status("team", {"kind": "tap", "why": "選擇隊伍：出擊開房（道具：寶箱+2 開）"}, m, True) == ("出擊開房", "nav"))
check("狀態短句：房間等人 → 等待加入（2/3）（lobby）",
      P.nav_status("lobby", C.host_step("lobby", [{"text": "1P", "x": 0.1, "y": 0.3}, {"text": "2P", "x": 0.1, "y": 0.4}, {"text": "3P", "x": 0.1, "y": 0.5}],
                                        {"acc": {"target": TGT, "role": "host", "joiners": 3}}), m, True) == ("等待加入（2/3）", "lobby"))
check("狀態短句：等友情暗語", P.nav_status("team", {"kind": "wait", "why": "等友情暗語"}, m, True) == ("等友情暗語", "nav"))
check("狀態短句：戰鬥畫面上有第 2 格思考中 → 等待 2P（wait）", P.nav_status("battle", {"kind": "wait", "why": "等待隊友（思考中）"}, m, False, 2) == ("等待 2P", "wait"))
check("狀態短句：過關後 → 結算中（result）", P.nav_status("battle", {"kind": "wait", "why": "結算中"}, {"cleared": True}, False) == ("結算中", "result"))
long_stop = "房間開了 3 分鐘還沒到齊（缺 iphone7、iphone8）"
check("狀態短句：停止原因太長 → 留第一段（≤20 字），state＝stop", P.nav_status("lobby", {"kind": "stop", "why": long_stop}, m, True) == ("房間開了 3 分鐘還沒到齊", "stop"))
check("coop_screens 戰鬥 why 改成短句（不再寫「輪到我就發射…」）", C.step("battle", M16, {"acc": {"target": TGT, "role": "join"}})["why"] == "戰鬥：看是不是輪到我")
P.set_status("ipad", "測試", code="lobby")
st = json.load(open(FE.STATUS, encoding="utf-8"))
check("set_status：meta 有 p／t／state，state 是規定的短代碼", set(st["meta"]["ipad"]) == {"p", "t", "state"} and st["meta"]["ipad"]["state"] in P.STATE_CODES
      and st["devs"]["ipad"] == "測試", st["meta"])
P.set_status("ipad", "沒給代碼")
check("set_status：沒給 code 就沿用上一次的 state", json.load(open(FE.STATUS, encoding="utf-8"))["meta"]["ipad"]["state"] == "lobby")
_w, cnt = P.FE.write_status, []
P.FE.write_status = lambda **k: cnt.append(k)
P.set_status("ipad", "沒給代碼")
n_same = len(cnt)
P.ST["meta"]["ipad"]["t"] -= 6
P.set_status("ipad", "沒給代碼")
n_old = len(cnt)
P.set_status("ipad", "換字了")
P.set_status(routes={})
P.FE.write_status = _w
check("（Q4）內容沒變、5 秒內 → 不寫檔；超過 5 秒、換字、其他欄位要改 → 寫", (n_same, n_old, len(cnt)) == (0, 1, 3), (n_same, n_old, len(cnt)))
check("（Q4）寫出去的是複本（之後改 ST 不影響已寫的內容）", cnt and cnt[1]["devs"]["ipad"] == "換字了" and cnt[1] is not P.ST)
# 並行寫狀態檔（複審）：四條執行緒狂寫，最後檔案是合法 JSON、內容是最新的那一份（序號最大）
import threading  # noqa: E402
P.ST.clear()
_wst, w_seqs = P.FE.write_status, []


def _slow_write(**k):         # 真的寫檔（FE.write_status，共用 .tmp），寫之前讓出執行緒、放大競爭
    time.sleep(0.0005)
    _wst(**k)


P.FE.write_status = _slow_write


def hammer(dev):
    for i in range(150):
        P.set_status(dev, f"{dev} 第 {i} 張", code="wait" if i % 2 else "aim")


ths = [threading.Thread(target=hammer, args=(d,)) for d in FOUR]
for t_ in ths:
    t_.start()
for t_ in ths:
    t_.join()
P.FE.write_status = _wst
try:
    final = json.load(open(FE.STATUS, encoding="utf-8"))
    ok_json = True
except Exception as e:
    final, ok_json = repr(e), False
check("（複審）四條執行緒各寫 150 次：狀態檔是合法 JSON、已寫出的就是最新序號、內容等於最後的 ST（每台都是第 149 張）",
      ok_json and P.WSEQ["written"] == P.WSEQ["next"] and final.get("devs") == P.ST["devs"]
      and all(final["devs"][d] == f"{d} 第 149 張" for d in FOUR) and final.get("meta") == P.ST["meta"],
      (ok_json, P.WSEQ, final if not ok_json else final.get("devs")))
P.WSEQ["written"] = P.WSEQ["next"] + 5
_n0 = os.path.getmtime(FE.STATUS)
with P._lock:
    _old = P._take_seq() - 10
P._write(_old, {"devs": {"x": "舊的"}})
check("（複審）序號比已寫出的小 → 不寫（不讓舊快照蓋新的）", json.load(open(FE.STATUS, encoding="utf-8")).get("devs", {}).get("x") != "舊的")
P.WSEQ["written"] = 0
_dl = P.diag_line
P.diag_line = lambda now: 1 / 0
room()
LOGS.clear()
d = Dev("main16pm", [M16, M16, M16], M16_JPG)
run(d, seed=seed1)
P.diag_line = _dl
check("（Q3）診斷出錯：不影響戰鬥，只記一次日誌", sum("空等診斷出錯" in x for x in LOGS) == 1, [x for x in LOGS if "診斷" in x])

P.PARTY[:] = list(P.DEVS)
if _HUD_ENV is None:
    os.environ.pop("MS_USE_HUD_ONNX", None)
else:
    os.environ["MS_USE_HUD_ONNX"] = _HUD_ENV
print("\n全部通過" if not FAILS else f"\n{len(FAILS)} 項失敗")
sys.exit(1 if FAILS else 0)
