"""隊伍列 hud（ms/battle/hud.py）接進戰鬥的離線測試（2026-12-13）。不碰手機、不啟動伺服器、不寫正式檔、不呼叫任何網路 API。

涵蓋：
1. 輪到誰（eyes.Eyes._hud_turn）：hud 和既有規則同意／既有規則認不出／衝突／hud 沒把握／hud 沒結果；真實畫面＋真模型（模型檔在才跑）。
2. 省 OCR（eyes.HudGate）：只在越獄機、真的 Device、hud 開著、上一張是戰鬥時才跳；隊伍列有變、hud 沒把握、有卡浮起（單人）／
   有 active（連線）、連續跳過滿 HUD_SKIP_MAX 張、滿 FULL_OCR_MAX_S（保險）都一定全文辨識；不重拍；MS_USE_HUD_ONNX=0 每張都 dev.look()。
3. 單人 loop._play_stage、連線 farm_coop._play_round 實跑（替身 Device 子類別＋真實截圖）：跳過的那一張不判畫面、不跑 step、不 eyes.see、
   不點不拉；連線跳過的那一張只記 hud 讀到的思考中（絕不寫 None）。MS_USE_HUD_ONNX=0：每張都全文辨識（和以前一樣）。
4. 離線計時：tools/fixtures 的 iPhone 8 真實戰鬥截圖，Mac Vision OCR（devices.vision_ocr）vs hud.classify 的中位 ms（只印，不設門檻：
   check_nav 並行跑時 CPU 很忙）。

重建（註明）：假的 HudFrame（hud.HudSlot／HudFrame 直接造機率）、假的 OCR 結果（只有畫面名稱）、假的畫面模組、替身裝置（截圖＝複製 fixture）。
"""
import json
import os
import shutil
import statistics
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tools")]
_TMP = tempfile.mkdtemp(prefix="ms_hud_integ_")
os.environ.setdefault("MS_SHOTS_DIR", os.path.join(_TMP, "shots"))      # 不寫進真正的 shots.jsonl／runs.jsonl
os.environ["MS_CONSOLE_DATA"] = os.path.join(_TMP, "console")
os.makedirs(os.environ["MS_CONSOLE_DATA"], exist_ok=True)
os.environ.pop("MS_USE_HUD_ONNX", None)

from ms.core import devices as D  # noqa: E402
from ms.battle import hud as HUD  # noqa: E402
from ms.battle import eyes as BE  # noqa: E402
from ms.battle import turn as TV  # noqa: E402
from ms.battle import ss as SSM  # noqa: E402
from ms.battle import loop as LP  # noqa: E402
import farm_event as FE  # noqa: E402

for k, n in (("LEDGER", "ledger.json"), ("STATUS", "status.json"), ("STOPFILE", "x.stop"), ("PAUSEFILE", "x.pause"),
             ("BOARD_DIR", "boards"), ("LOG", "event.log")):
    setattr(FE, k, os.path.join(_TMP, n))            # 不碰正式的帳本、狀態檔、停止檔、日誌
LOGS = []
FE.log = LOGS.append
import farm_coop as P  # noqa: E402
P.log = LOGS.append
import coop_screens as C  # noqa: E402

D.SHOT_DIR = os.path.join(_TMP, "devshots")         # 替身 Device 的 now.png 寫到暫存
D.zoom_items = lambda *a, **k: []                    # 不在 fixtures 旁邊寫 *_zoom.png
FX = os.path.join(ROOT, "tools", "fixtures")
REAL_OCR = D.vision_ocr
REAL_CLASSIFY, REAL_ENABLED = HUD.classify, HUD.enabled
FAILS = []


def check(name, ok, info=""):
    print(("✅ " if ok else "❌ ") + name + ("" if ok else f"：{info}"))
    if not ok:
        FAILS.append(name)


assert FE.STATUS.startswith(_TMP) and D.SHOT_DIR.startswith(_TMP), "沒隔離，不跑"

TH = {"active_min_prob": 0.6, "active_min_margin": 0.3, "thinking_min_prob": 0.6, "ss_min_prob": 0.7, "ss_min_margin": 0.3,
      "armed_guard": 0.1}


def hframe(turns="iiii", ss="nnnn", dev="iphone8", p=0.97):
    """turns：四個字 a（active）／t（thinking）／i（idle）；ss：n／1／2／g（armed）。p：主類機率（< HUD_SURE_P＝沒把握）。"""
    rest = (1.0 - p) / 2
    tp = {"a": [p, rest, rest], "t": [rest, p, rest], "i": [rest, rest, p]}
    sp = {"n": [0.97, 0.01, 0.01, 0.01], "1": [0.01, 0.97, 0.01, 0.01], "2": [0.01, 0.01, 0.97, 0.01], "g": [0.01, 0.01, 0.01, 0.97]}
    return HUD.HudFrame([HUD.HudSlot(k, tp[turns[k - 1]], sp[ss[k - 1]]) for k in (1, 2, 3, 4)], dev, dict(TH), 1.0)


# ======================================================================= 1. 輪到誰
E_LOG = []
e = BE.Eyes("iphone8", D.GAME_RECTS["iphone8"])
e.log = E_LOG.append
U, DN, Q = ("up", 0.9, "圓牌"), ("down", 0.9, "圓牌"), ("?", 0.3, "")
cases = [
    # (名稱, 既有規則 st, decide 的 (slot, how), hud, 期待 (slot, how))
    ("同意：圓牌說 2、hud 說 2 → 2，依據照舊「圓牌」", [DN, U, DN, DN], (2, "圓牌"), hframe("iaii"), (2, "圓牌")),
    ("既有規則認不出（第 3 張 ?、沒有浮起）、hud 有把握說 3 → 3，依據 hud", [DN, DN, Q, DN], (None, ""), hframe("iiai"), (3, "hud")),
    ("既有規則認不出、hud 說 3 但四張沒把握（0.8）→ 照舊 None（hud 不自己生回合）", [DN, DN, Q, DN], (None, ""), hframe("iiai", p=0.8), (None, "")),
    ("衝突：圓牌說 1、hud 說 3 → None（不射）", [U, DN, DN, DN], (1, "圓牌"), hframe("iiai"), (None, "")),
    ("衝突：第 3 張圓牌確定在原位、hud 說 3 → None", [DN, DN, DN, DN], (None, ""), hframe("iiai"), (None, "")),
    ("衝突：橘色條說 4、hud 說 3 → None", [DN, DN, Q, Q], (4, "橘色條"), hframe("iiai"), (None, "")),
    ("hud 沒結果（None）→ 照舊", [U, DN, DN, DN], (1, "圓牌"), None, (1, "圓牌")),
    ("hud 沒有有把握的 active（都 idle）→ 照舊（不會否決）", [U, DN, DN, DN], (1, "圓牌"), hframe("iiii"), (1, "圓牌")),
    ("hud 只看到思考中（連線隊友）→ 照舊", [DN, U, DN, DN], (2, "圓牌"), hframe("itii"), (2, "圓牌")),
    ("hud 沒結果、既有規則認不出 → 照舊 None", [DN, DN, Q, DN], (None, ""), None, (None, "")),
]
for name, st, dec, fr, want in cases:
    got = e._hud_turn(fr, st, dec[0], dec[1], 100.0)
    check(f"輪到誰：{name}", got == want, got)
n0 = len(E_LOG)
e.hud_said_t = -BE.NEVER
for t in (200.0, 201.0, 203.0, 205.5):
    e._hud_turn(hframe("iiai"), [U, DN, DN, DN], 1, "圓牌", t)
check("衝突的日誌每台最多 5 秒一行（200、205.5 各一行），寫明 hud 和既有規則各說什麼",
      len(E_LOG) - n0 == 2 and "hud 說第 3 顆" in E_LOG[-1] and "第 1 顆（圓牌）" in E_LOG[-1] and "不射" in E_LOG[-1], E_LOG[n0:])

# 真實畫面：12/11 主手機自己的回合，SS 的 OK 蓋住圓牌（tools/fixtures/coop_think_1211；果實欄關掉＝既有規則認不出）
M16_JPG = os.path.join(FX, "coop_think_1211", "main16pm_022731_own_turn_ok_cover.jpg")
_fruit = TV.fruit_states
if REAL_ENABLED():
    TV.fruit_states = lambda a, dev, slots=(1, 2, 3, 4): {k: ("?", 0.0) for k in slots}
    e2 = BE.Eyes("main16pm", D.GAME_RECTS["main16pm"])
    e2.log = E_LOG.append
    got = e2.see(M16_JPG, [], 300.0)
    check("真實（主手機 OK 蓋住圓牌、果實欄關掉）：hud 認出第 3 顆，依據 hud", got == 3 and e2.how == "hud" and "hud 第 3 顆" in e2.hud_how,
          (got, e2.how, e2.hud_how))
    os.environ["MS_USE_HUD_ONNX"] = "0"
    e3 = BE.Eyes("main16pm", D.GAME_RECTS["main16pm"])
    got = e3.see(M16_JPG, [], 300.0)
    check("同一張、MS_USE_HUD_ONNX=0 → 和以前一樣認不出（None）", got is None and e3.hud is None, (got, e3.how))
    del os.environ["MS_USE_HUD_ONNX"]
    TV.fruit_states = _fruit
    e4 = BE.Eyes("main16pm", D.GAME_RECTS["main16pm"])
    got = e4.see(M16_JPG, [], 300.0)
    check("同一張、果實欄打開：既有規則（果實欄）和 hud 都說 3 → 3，依據照舊「果實欄」", got == 3 and e4.how == "果實欄" and "同意" in e4.hud_how,
          (got, e4.how, e4.hud_how))
    e5 = BE.Eyes("main16pm", D.GAME_RECTS["main16pm"])
    e5.log = E_LOG.append
    got = e5.see(M16_JPG, [], 300.0, hud=hframe("aiii", dev="main16pm"))
    check("同一張、呼叫端給的 hud 說 1（重建的衝突）→ None，日誌寫不一致", got is None and "不一致" in E_LOG[-1], (got, E_LOG[-1:]))
    SSM.reset()
else:
    print("（hud 模型不在：跳過真實畫面的輪到誰檢查）")
TV.fruit_states = _fruit


# ======================================================================= 2. HudGate（省 OCR 的閘）
class GDev(D.Device):
    """替身越獄機（重建）：截圖＝複製 fixture 到 now.png；OCR 用假的（只有畫面名稱）。frames：[(fixture 路徑, 畫面名稱, HudFrame)]。"""
    cheap_look = True

    def __init__(self, frames, name="iphone8", delay=0.0):
        super().__init__(name, LOGS.append)
        self.q, self.cur, self.delay = list(frames), None, delay
        self.shots = self.ocrs = 0
        self.ev = []

    def _shot(self, png):
        if not self.q:
            raise Done()
        self.cur = self.q.pop(0)
        shutil.copy(self.cur[0], png)
        self.shots += 1
        if self.delay:
            time.sleep(self.delay)

    def _tap(self, sx, sy):
        self.ev.append(("tap", sx, sy))

    def _drag(self, s1, s2, ms):
        self.ev.append(("drag", s1, s2))
        return True


class Done(Exception):
    pass


def fake_ocr(png):
    """假的 OCR：回這一張的畫面名稱（第一個字框），座標是截圖座標（to_game 會換算）。"""
    dev = GDEV[0]
    dev.ocrs += 1
    x0, y0, x1, y1 = dev.rect
    return [{"text": dev.cur[1], "x": (x0 + x1) / 2, "y": y0 + 0.02 * (y1 - y0), "w": 0.1, "h": 0.01}]


def fake_classify(png, device):
    """假的 hud：回這一張排好的 HudFrame（MS_USE_HUD_ONNX=0 時回 None，和真的一樣）。"""
    if not HUD._switch_on():
        return None
    dev = GDEV[0]
    return dev.cur[2] if dev and dev.cur else None


GDEV = [None]
D.vision_ocr = fake_ocr
HUD.classify = fake_classify
HUD.enabled = lambda: HUD._switch_on()             # 和模型檔在不在無關：只看開關
IMG = os.path.join(FX, "ss_1211", "iphone8_unlit_12_0919.jpg")
IDLE, ACT1, THINK2, LOWC = hframe("iiii"), hframe("aiii"), hframe("itii"), hframe("iiii", p=0.8)


SLEEPS = []


def gate_run(frames, mode, ts, arm=True, dev=None, wall=None):
    """frames 一張一張看，ts＝每張截圖時 gate 的時鐘（self.clock，正式是 time.monotonic；這裡換成假的，sleep 只記下來）。
    wall：傳給 look 的 t_cap（呼叫端的 time.time()；沒給就同 ts）。每張全文辨識後 arm(arm)。回 (每張 OCR 了沒, dev, gate)。"""
    d = dev or GDev(frames)
    GDEV[0] = d
    g = BE.HudGate(d, LOGS.append, mode)
    now = [0.0]
    g.clock = lambda: now[0]
    g.sleep = SLEEPS.append
    out = []
    for i, t in enumerate(ts):
        now[0] = t
        items = g.look(wall[i] if wall else t)
        out.append(items is not None)
        if items is not None:
            g.seen(items[0]["text"])
            g.arm(arm and items[0]["text"] == "battle")
    return out, d, g


# 2026-12-13 21:06 iPhone 8 實測：USB 截圖 971 ms＋OCR 283 ms，每張從開始到開始約 1.25～1.3 秒 → 舊的「離上一次全文辨識 < 1 秒才跳」
# 永遠不成立，71 張跳過 0 張。改成「連續跳過 < HUD_SKIP_MAX 張」為主、FULL_OCR_MAX_S 4 秒只當保險。
got, d, g = gate_run([(IMG, "battle", IDLE)] * 8, "solo", [0.0, 1.25, 2.25, 3.25, 4.5, 5.5, 6.5, 7.75])
check("iPhone 8 實測重現（每張約 1 秒以上）：第 2 張隊伍列第一次看要全文辨識，之後 OCR、跳、跳、OCR…（舊的 1 秒規則一張都跳不到）",
      got == [True, True, False, False, True, False, False, True], got)
fr = [(IMG, "battle", IDLE)] * 8
got, d, g = gate_run(fr, "solo", [0.0, 0.3, 0.6, 0.9, 1.2, 1.35, 1.6, 2.4])
check(f"單人：四張都在原位、沒變 → 第 1 張（還沒 arm）、第 2 張（隊伍列第一次看）全文辨識，之後跳過；連續跳過 {BE.HUD_SKIP_MAX} 張下一張一定全文辨識（不看時間）",
      got == [True, True, False, False, True, False, False, True], got)
check("　跳過的不重拍：截圖次數＝張數、OCR 次數＝全文辨識張數", d.shots == 8 and d.ocrs == sum(got), (d.shots, d.ocrs))
# 2026-12-13 審查修正（先寫會失敗的測試）
got, _, _ = gate_run([(IMG, "battle", IDLE)] * 4, "solo", [0.0, 0.3, 3.0, 4.4], wall=[100.0, 100.3, 50.0, 50.1])
check(f"保險 {BE.FULL_OCR_MAX_S:.0f} 秒（time.monotonic）：只跳過 1 張（< {BE.HUD_SKIP_MAX}）但離上一次全文辨識 0.3→4.4 滿 4 秒 → 全文辨識；"
      "呼叫端的 time.time() 往回跳（校時）不影響",
      got == [True, True, False, True], got)
got, _, _ = gate_run([(IMG, "battle", IDLE)] * 4, "solo", [0.0, 0.3, 3.0, 4.2])
check("　離上一次全文辨識 3.9 秒（未滿 4 秒）、只跳過 1 張 → 還可以再跳", got == [True, True, False, False], got)
got, _, _ = gate_run([(IMG, "battle", IDLE)] * 3, "solo", [0.0, 0.3, 4.4])
check("　截圖卡住（兩張隔 4 秒以上）：一張都還沒跳也一定全文辨識", got == [True, True, True], got)
got, _, g = gate_run([(IMG, "battle", IDLE)] * 12, "solo", [0.0] + [0.01 + 0.05 * i for i in range(11)])
check(f"最多連續跳過 {BE.HUD_SKIP_MAX} 張就一定全文辨識（不管時間）", got[2:2 + BE.HUD_SKIP_MAX] == [False] * BE.HUD_SKIP_MAX
      and got[2 + BE.HUD_SKIP_MAX] is True, got)
check(f"　HUD_SKIP_MAX＝2：快的截圖也是 OCR、跳、跳、OCR、跳、跳…（至少每 3 張看一次字）",
      BE.HUD_SKIP_MAX == 2 and got == [True, True] + [False, False, True] * 3 + [False], got)
del SLEEPS[:]
got, _, g = gate_run([(IMG, "battle", IDLE)] * 5, "solo", [0.0, 0.3, 0.35, 0.40, 0.70])
check(f"跳過之後下一次截圖至少隔 {BE.SKIP_GAP_S} 秒：0.35 跳過→0.40 要拍前先睡 0.10 秒；0.70 不用睡",
      got[:3] == [True, True, False] and len(SLEEPS) >= 1 and abs(SLEEPS[0] - 0.10) < 1e-6 and all(x > 0 for x in SLEEPS), (got, SLEEPS))
got, _, _ = gate_run([(IMG, "battle", IDLE), (IMG, "battle", IDLE), (IMG, "battle", ACT1), (IMG, "battle", ACT1)], "solo", [0, 0.2, 0.4, 0.6])
check("單人：有卡浮起（active）→ 每張全文辨識（出手要字）", got == [True, True, True, True], got)
got, _, _ = gate_run([(IMG, "battle", IDLE), (IMG, "battle", IDLE), (IMG, "battle", IDLE), (IMG, "battle", THINK2)], "solo", [0, 0.2, 0.4, 0.6])
check("單人：隊伍列一變（第 2 張浮起）→ 馬上全文辨識", got == [True, True, False, True], got)
got, _, _ = gate_run([(IMG, "battle", THINK2)] * 4, "coop", [0, 0.2, 0.4, 0.6])
check("連線：只有隊友思考中、沒變 → 跳過", got == [True, True, False, False], got)
got, _, _ = gate_run([(IMG, "battle", ACT1)] * 4, "coop", [0, 0.2, 0.4, 0.6])
check("連線：有 active（可能是自己）→ 每張全文辨識", got == [True] * 4, got)
got, _, _ = gate_run([(IMG, "battle", LOWC)] * 4, "solo", [0, 0.2, 0.4, 0.6])
check("hud 沒把握（過場、彈窗、暗掉：四張 < 0.9）→ 每張全文辨識", got == [True] * 4, got)
got, _, _ = gate_run([(IMG, "battle", hframe("iiii", ss="n1nn"))] * 2 + [(IMG, "battle", HUD.HudFrame(
    [HUD.HudSlot(k, [0.015, 0.015, 0.97], [0.4, 0.35, 0.2, 0.05]) for k in (1, 2, 3, 4)], "iphone8", dict(TH), 1.0))] * 2,
    "solo", [0, 0.2, 0.4, 0.6])
check("SS 頭看不清楚（ss(k) 是 None）→ 全文辨識", got == [True, True, True, True], got)
got, _, _ = gate_run([(IMG, "battle", None)] * 4, "solo", [0, 0.2, 0.4, 0.6])
check("hud 沒結果 → 每張全文辨識", got == [True] * 4, got)
got, _, _ = gate_run([(IMG, "home", IDLE)] * 4, "solo", [0, 0.2, 0.4, 0.6])
check("不是戰鬥畫面（沒 arm）→ 每張全文辨識", got == [True] * 4, got)
os.environ["MS_USE_HUD_ONNX"] = "0"
got, d, g = gate_run([(IMG, "battle", IDLE)] * 5, "solo", [0, 0.2, 0.4, 0.6, 0.8])
check("MS_USE_HUD_ONNX=0：每張都 dev.look()（usable 為 False）", got == [True] * 5 and not g.usable() and d.ocrs == 5, got)
del os.environ["MS_USE_HUD_ONNX"]


class NotDevice:
    name, cheap_look, guard_app, last_png = "iphone8", True, False, ""


class LookDev(GDev):
    def look(self):           # 換掉 look 的替身（測試常見寫法）：不能走 snap／read
        return super().look()


class UseDev(GDev):
    cheap_look = False        # 主手機／iPad（iphone-use 截圖）


check("不是 Device（測試替身）、look 被換掉、iphone-use 裝置（不 cheap_look）、guard_app：都不用省 OCR",
      not BE.HudGate(NotDevice(), LOGS.append, "solo").usable() and not BE.HudGate(LookDev([]), LOGS.append, "solo").usable()
      and not BE.HudGate(UseDev([]), LOGS.append, "solo").usable()
      and not BE.HudGate(type("G", (GDev,), {"guard_app": True})([]), LOGS.append, "solo").usable()
      and BE.HudGate(GDev([]), LOGS.append, "solo").usable())
check("hud_thinking：四張有把握、一格思考中 → (True, 2)；沒有思考中 → (True, None)；沒把握／兩格 → (False, None)",
      [BE.hud_thinking(f) for f in (THINK2, IDLE, hframe("itii", p=0.8), hframe("ttii"), None)] ==
      [(True, 2), (True, None), (False, None), (False, None), (False, None)])
n0 = len(LOGS)
_, _, g = gate_run([(IMG, "battle", IDLE)] * 6, "solo", [0, 0.2, 0.4, 0.6, 0.8, 1.2])
g.summary()
check("看畫面計時：一場結束寫一行（全文辨識／只看隊伍列各幾張、中位 ms、跳過比例、全文辨識原因）",
      any("看畫面計時" in x and "全文辨識 3 張" in x and "只看隊伍列 3 張" in x and "跳過 OCR 50%" in x
          and "全文辨識原因：" in x and "沒 arm 1" in x and "隊伍列變了 1" in x and f"連續跳過 {BE.HUD_SKIP_MAX} 張 1" in x
          for x in LOGS[n0:]), LOGS[n0:])


# ======================================================================= 3. 實跑單人 loop 與連線 farm_coop
class NoPacer:
    def __init__(self, *a, **k):
        pass

    def looked(self, key):
        pass

    def tapped(self, why, key):
        return 0.0


LP.R.Pacer = NoPacer
LP.deck_slot = P.F.deck_slot = lambda png, dev: None
CNT = {"cls": 0, "step": 0, "see": 0}


class Scr:
    """假的畫面模組（重建）：畫面名稱＝OCR 第一個字；戰鬥一律 shoot。"""
    @staticmethod
    def classify(items):
        CNT["cls"] += 1
        return items[0]["text"] if items else "unknown"

    @staticmethod
    def step(screen, items, mem):
        CNT["step"] += 1
        return {"kind": "shoot", "why": "戰鬥：輪到我就發射"} if screen == "battle" else {"kind": "wait", "why": screen}


_see = BE.Eyes.see


def see_count(self, *a, **k):
    CNT["see"] += 1
    _see(self, *a, **k)
    return None                       # 不出手：只測「跳過的那一張什麼都不做」


def solo(frames, delay=0.0):
    d = GDev(frames, delay=delay)
    GDEV[0] = d
    for k in CNT:
        CNT[k] = 0
    BE.Eyes.see = see_count
    n0 = len(LOGS)
    try:
        LP.play_stage(d, {"target": {"id": "hudtest"}}, "", screens=Scr, timeout_s=600, stopped_fn=lambda: False,
                      log_fn=LOGS.append)
        why = "沒停"
    except Done:
        why = "看完"
    except LP.RoundFailed as ex:
        why = f"RoundFailed {ex}"
    finally:
        BE.Eyes.see = _see
    return d, why, LOGS[n0:]


d, why, lg = solo([(IMG, "battle", IDLE)] * 30)
skipped = d.shots - d.ocrs
check("單人 loop（30 張戰鬥、四張都在原位）：有跳過；判畫面、step、eyes.see 的次數都＝全文辨識張數（跳過的什麼都不做）；沒點沒拉",
      why == "看完" and skipped > 0 and CNT["cls"] == CNT["step"] == CNT["see"] == d.ocrs and not d.ev, (why, d.shots, d.ocrs, CNT, d.ev))
check("　一場結束（finally）寫看畫面計時總結", any("看畫面計時（這一場" in x for x in lg), lg[-3:])
d, why, lg = solo([(IMG, "battle", IDLE)] * 14, delay=0.12)
check(f"單人 loop：每張截圖 0.12 秒、14 張 → 至少每 {BE.HUD_SKIP_MAX + 1} 張一次全文辨識、也有跳過",
      d.ocrs >= 14 // (BE.HUD_SKIP_MAX + 1) and d.shots - d.ocrs > 0, (d.shots, d.ocrs))
# iPhone 8 實測重現（loop 層）：假時鐘，截圖一張 +0.971 秒、OCR 一次 +0.283 秒（不真的睡）
FAKE_NOW = [0.0]


class SlowGDev(GDev):
    def _shot(self, png):
        super()._shot(png)
        FAKE_NOW[0] += 0.971


class FakeClockGate(BE.HudGate):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.clock = lambda: FAKE_NOW[0]


_gate_cls, _ocr = BE.HudGate, D.vision_ocr


def slow_ocr(png):
    FAKE_NOW[0] += 0.283
    return _ocr(png)


BE.HudGate, D.vision_ocr = FakeClockGate, slow_ocr
try:
    _d = SlowGDev([(IMG, "battle", IDLE)] * 12)
    GDEV[0] = _d
    for k in CNT:
        CNT[k] = 0
    BE.Eyes.see = see_count
    n0 = len(LOGS)
    try:
        LP.play_stage(_d, {"target": {"id": "hudtest"}}, "", screens=Scr, timeout_s=600, stopped_fn=lambda: False, log_fn=LOGS.append)
    except Done:
        pass
    finally:
        BE.Eyes.see = _see
finally:
    BE.HudGate, D.vision_ocr = _gate_cls, _ocr
check("單人 loop、模擬 iPhone 8（截圖 0.971 秒＋OCR 0.283 秒）12 張：有跳過（舊規則 0 張）、全文辨識 ≤ 2＋10/3 張、"
      "判畫面／step／eyes.see 次數＝全文辨識張數、沒點沒拉",
      _d.shots == 12 and 0 < _d.shots - _d.ocrs and _d.ocrs <= 2 + -(-10 // (BE.HUD_SKIP_MAX + 1))
      and CNT["cls"] == CNT["step"] == CNT["see"] == _d.ocrs and not _d.ev, (_d.shots, _d.ocrs, CNT, _d.ev))
check("　總結那一行：跳過比例 > 0、全文辨識原因有「連續跳過 2 張」",
      any("看畫面計時（這一場" in x and "跳過 OCR 0%" not in x and f"連續跳過 {BE.HUD_SKIP_MAX} 張" in x for x in LOGS[n0:]), LOGS[n0:])
os.environ["MS_USE_HUD_ONNX"] = "0"
d, why, lg = solo([(IMG, "battle", IDLE)] * 12)
check("單人 loop、MS_USE_HUD_ONNX=0：每張都全文辨識（和以前一樣）", d.ocrs == d.shots == 12 and CNT["cls"] == 12, (d.shots, d.ocrs, CNT))
del os.environ["MS_USE_HUD_ONNX"]
d, why, lg = solo([(IMG, "battle", IDLE)] * 3 + [(IMG, "unknown", LOWC)] * 25)
check("單人 loop：戰鬥後連續認不出畫面（hud 沒把握）→ 每張全文辨識，unknown 照樣數到 20 張就停",
      "RoundFailed 連續 20 次認不出畫面" == why, (why, d.shots, d.ocrs))
d, why, lg = solo([(IMG, "battle", IDLE)] * 6 + [(IMG, "battle", ACT1)] * 3)
check("單人 loop：輪到出手（hud 有 active）那幾張一定全文辨識（eyes.see 有跑）", CNT["see"] >= 3 + 1 and d.ocrs >= 4, (CNT, d.ocrs))

# 連線：farm_coop._play_round（同 tools/test_coop_think.py 的 run；真實 iPhone 8 畫面 bond/20261104-224806/iphone8/096：第 1 格思考中）
B96 = os.path.join(FX, "bond", "20261104-224806", "iphone8", "096.png")
B96_ITEMS = json.load(open(B96.replace(".png", ".vision.json"), encoding="utf-8"))
TGT = dict(P.E.load_stage("roa"), aim="ally", ss=False)


def coop_ocr(png):
    dev = GDEV[0]
    dev.ocrs += 1
    return B96_ITEMS


class Rec:
    def __init__(self):
        self.fires, self.counts = [], {}

    def fire(self, *a):
        self.fires.append(a)

    def fired(self, *a):
        pass

    observe = close = fired


def coop(frames):
    d = GDev(frames)
    GDEV[0] = d
    P.new_room()
    saved = (P.my_slots, P.show_route, P.save_board, C.classify, D.vision_ocr)
    P.my_slots = lambda name, its: [2]
    P.show_route = P.save_board = lambda *a, **k: None
    calls = [0]

    def cls(items, _c=C.classify):
        calls[0] += 1
        return _c(items)
    C.classify = P.C.classify = cls
    D.vision_ocr = coop_ocr
    try:
        acc = {"target": TGT, "role": "join", "host_name": "K2", "joiners": 3}
        P._play_round(d, acc, "device:hud_test", {"acc": acc}, Rec())
    except Done:
        pass
    finally:
        P.my_slots, P.show_route, P.save_board, C.classify, D.vision_ocr = saved
        P.C.classify = C.classify
    return d, calls[0], list(P.TEAM["think"].get("iphone8") or [])


T1 = hframe("tiii")                  # hud：第 1 格思考中（四張有把握）
check("（前提）真實 096 的 OCR：coop_screens 判成戰鬥畫面",
      C.classify(D.Device.to_game(GDev([]), B96_ITEMS)) == "battle")
d, ncls, th = coop([(B96, "battle", T1)] * 12)
check("連線（隊友第 1 格思考中、沒變）：有跳過；判畫面次數＝全文辨識張數；沒點沒拉",
      d.shots - d.ocrs > 0 and ncls == d.ocrs and not d.ev, (d.shots, d.ocrs, ncls, d.ev))
check("　每一張（全文辨識的、跳過的）都記第 1 格思考中，沒有任何一筆 None",
      len(th) == min(d.shots, 20) and all(s == 1 for _, s in th), th)
d, ncls, th = coop([(B96, "battle", T1)] + [(B96, "battle", IDLE)] * 11)
check("連線：hud 看不到思考中的跳過張不記（絕不寫 None）；記的筆數＝全文辨識張數",
      d.shots - d.ocrs > 0 and len(th) == d.ocrs, (d.shots, d.ocrs, th))
check("　hud 說「沒有人思考中」不蓋掉 OCR 的第 1 格（全文辨識那幾張都記 1，沒有任何一筆 None）",
      len(th) == d.ocrs and all(s == 1 for _, s in th), th)
check("　全文辨識那幾張讀到 OCR 的第 1 格（hud 說沒有）、同台連續兩張 → 照樣寫 excl（佐證來自全文辨識）",
      P.TEAM["excl"].get("iphone8") == {1}, P.TEAM["excl"])
os.environ["MS_USE_HUD_ONNX"] = "0"
d, ncls, th = coop([(B96, "battle", T1)] * 8)
check("連線、MS_USE_HUD_ONNX=0：每張全文辨識，思考中照舊用 OCR（第 1 格）", d.ocrs == d.shots == 8 and all(s == 1 for _, s in th) and len(th) == 8,
      (d.shots, d.ocrs, th))
del os.environ["MS_USE_HUD_ONNX"]
d, ncls, th = coop([(B96, "battle", hframe("aiii"))] * 6)
check("連線：hud 看到 active（可能輪到自己）→ 每張全文辨識", d.ocrs == d.shots == 6, (d.shots, d.ocrs))

# 2026-12-13 審查修正（先寫會失敗的測試）：跳過的那幾張（只看隊伍列）不能當 excl 的佐證；兩人房「連續兩張」至少相隔 0.5 秒
class _Ey:
    slot, n, all_down = None, 0, False


T0 = 5000.0
P.new_room()
P.note_think("iphone8", T0, 1, T0, full=False)
P.note_think("iphone8", T0 + 0.2, 1, T0 + 0.2, full=False)
P.note_think("ipad", T0 + 0.3, 1, T0 + 0.3, full=False)
check("連線 excl：跳過那幾張（full=False）讀到第 1 格，同台連續兩張、別台也讀到 → 都不寫 excl",
      not P.TEAM["excl"].get("iphone8") and not P.TEAM["excl"].get("ipad"), P.TEAM["excl"])
P.note_think("iphone8", T0 + 0.5, 1, T0 + 0.5)
check("　接著一張全文辨識讀到第 1 格：上一張全文辨識沒有、別台只有跳過的讀數 → 還是不寫", not P.TEAM["excl"].get("iphone8"), P.TEAM["excl"])
P.note_think("iphone8", T0 + 1.3, 1, T0 + 1.3)
check("　同台第二張全文辨識也讀到第 1 格 → 寫 excl（佐證只看全文辨識的讀數）", P.TEAM["excl"].get("iphone8") == {1}, P.TEAM["excl"])
check("　跳過的讀數照樣記進 think（互報、診斷用）", len(P.TEAM["think"]["iphone8"]) == 4, P.TEAM["think"]["iphone8"])
_party = list(P.PARTY)
P.PARTY[:] = ["iphone8", "ipad"]
P.new_room()
P.note_think("ipad", T0 - 0.3, 2, T0 - 0.3, full=False)
P.note_think("ipad", T0 - 0.1, 2, T0 - 0.1, full=False)
check("兩人房：對方兩張都讀到第 2 格但只隔 0.2 秒（hud 省 OCR 一秒好幾張）→ 不算連續兩張，不確認",
      P.think_turn("iphone8", [2], _Ey(), False, T0, None, 0.0) is None)
P.note_think("ipad", T0 - 1.0, 2, T0 - 1.0)
P.TEAM["think"]["ipad"].sort()
check("　再早 1 秒也讀到第 2 格（頭尾隔 0.9 秒、中間都是 2）→ 確認第 2 格，依據時間是這段連續讀數最早那一張",
      (P.think_turn("iphone8", [2], _Ey(), False, T0, None, 0.0) or (None,))[0] == 2
      and P.think_turn("iphone8", [2], _Ey(), False, T0, None, 0.0)[1] == T0 - 1.0, P.TEAM["think"]["ipad"])
P.note_think("ipad", T0 - 2.0, 2, T0 - 2.0)
P.TEAM["think"]["ipad"].sort()
check("　連續讀數再往前一張（T0-2.0、T0-1.0、T0-0.3、T0-0.1）→ 依據時間是最早的 T0-2.0（turn_balls 的時間窗不縮小）",
      (P.think_turn("iphone8", [2], _Ey(), False, T0, None, 0.0) or (None, None))[1] == T0 - 2.0, P.TEAM["think"]["ipad"])
P.new_room()
P.note_think("ipad", T0 - 0.4, 3, T0 - 0.4)
P.note_think("ipad", T0 - 0.2, 2, T0 - 0.2)
P.note_think("ipad", T0 - 0.1, 2, T0 - 0.1)
check("　中間換過格（較早一張是第 3 格）、第 2 格的連續段只隔 0.1 秒 → 不確認（0.5 秒門檻照舊）",
      P.think_turn("iphone8", [2], _Ey(), False, T0, None, 0.0) is None, P.TEAM["think"]["ipad"])
P.PARTY[:] = _party
P.new_room()

# 原始碼：跳過的那一張在 farm_coop 只記 hud 思考中（非 None），在 loop 直接 continue
_cs = open(os.path.join(ROOT, "farm_coop.py"), encoding="utf-8").read()
_i = _cs.find("if items is None and gate.skipped:")
_blk = _cs[_i:_cs.find("continue", _i)]
check("farm_coop 原始碼：跳過那一段只有 note_think(…hth…, full=False)，而且要 hok and hth",
      _i > 0 and "if hok and hth:" in _blk and _blk.count("note_think(") == 1 and "full=False" in _blk, _blk)
_i = _cs.find("SSM.hold(")
_blk = _cs[_i:_cs.find("continue", _i)]
check("farm_coop 原始碼：SS 等 2 段 hold 之後 continue 前，主手機／iPad（不 cheap_look）先睡 0.4 秒（不連續截圖）",
      _i > 0 and "if not dev.cheap_look:" in _blk and "time.sleep(0.4)" in _blk, _blk)
_ls = open(os.path.join(ROOT, "ms", "battle", "loop.py"), encoding="utf-8").read()
check("loop 原始碼：gate.look 回 None 就 continue，在 screens.classify 之前",
      0 < _ls.find("items = gate.look(t_cap)") < _ls.find("continue                       # 這一張只看了隊伍列") < _ls.find("screen = screens.classify(items)"))

# ======================================================================= 4. 離線計時：Mac Vision OCR vs hud
D.vision_ocr = REAL_OCR
HUD.classify, HUD.enabled = REAL_CLASSIFY, REAL_ENABLED
SHOTS = [os.path.join(FX, p) for p in ("ss_1211/iphone8_unlit_12_0919.jpg", "ss_1211/iphone8_lit_ok10_0921.jpg",
                                       "training/live1125/iphone8_timeout_1124-094055.png",
                                       "training/live1125/iphone8_timeout_1125-102624.png",
                                       "bond/20261104-224806/iphone8/096.png")]
SHOTS = [p for p in SHOTS if os.path.exists(p)]
if not os.path.exists(D.OCR_BIN):
    print(f"（沒有 OCR 執行檔 {D.OCR_BIN}：跳過離線計時）")
elif not HUD.enabled():
    print(f"（hud 模型載不起來（{HUD.default().why}）：跳過離線計時）")
else:
    try:
        HUD.classify(SHOTS[0], "iphone8")              # 先載入模型
        ocr_ms, hud_ms = [], []
        for p in SHOTS:
            for _ in range(2):
                t0 = time.perf_counter()
                REAL_OCR(p)
                ocr_ms.append((time.perf_counter() - t0) * 1000)
                t0 = time.perf_counter()
                HUD.classify(p, "iphone8")
                hud_ms.append((time.perf_counter() - t0) * 1000)
        mo, mh = statistics.median(ocr_ms), statistics.median(hud_ms)
        print(f"⏱ 離線計時（iPhone 8 真實戰鬥截圖 {len(SHOTS)} 張×2 次）：全畫面 OCR（devices.vision_ocr）中位 {mo:.0f} ms、"
              f"hud.classify 中位 {mh:.1f} ms（約 {mo / max(mh, 0.01):.0f} 倍）")
        check("離線計時跑得完（只印數字，不設門檻）", mo > 0 and mh > 0)
    except Exception as ex:
        print(f"（離線計時失敗，跳過：{type(ex).__name__}: {ex}）")

shutil.rmtree(_TMP, ignore_errors=True)
print("\n全部通過" if not FAILS else f"\n{len(FAILS)} 項失敗")
sys.exit(1 if FAILS else 0)
