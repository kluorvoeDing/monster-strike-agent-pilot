"""SS 等 2 段（stage2）的截圖時機（2026-12-15）：離線、假時鐘，不碰手機、不寫正式檔。

問題（離線重播健檢）：stage2 要 hud 連續兩張（同一回合、相隔 STAGE2_GAP_S～STAGE2_MAX_GAP_S）這一格都是 ok2 才放。
單人 loop 原本的「多看一張」（ss.hold）要回到迴圈頂端重拍、再算一次路線，兩張一定隔超過 1.5 秒；
iPhone 8 光是「截圖＋OCR＋eyes.see」就要約 1.5 秒以上，連前後兩張自然截圖也常配不上 → 幾乎不可能放。
修法：單人 loop 在算路線之前呼叫 ss.confirm，同一格同一輪最多多拍 CONFIRM_MAX 張（越獄機 glance）。

模擬（重建，註明）：替身 iPhone 8（look／glance 只複製 fixture，時鐘往前走）、真的 loop._play_stage 與 eyes.Eyes、
假的 hud（hud.HudSlot／HudFrame 直接造機率）、假的畫面模組（第一張隊伍頁→出擊、之後戰鬥、拉弓後結束）。
iPhone 8 的時間：截圖 0.971 秒＋OCR 0.283 秒（tools/test_hud_integration.py 的實測值）、eyes.see 0.40～0.60 秒（假設）、
算路線 1.2～1.8 秒、glance 0.7～1.3 秒（devices.glance 註解：平常 0.6～2.6 秒）。真實閃屏：tools/fixtures/ss_flash_1210。

KPI：
  1. 真的 2 段（每一張都是 ok2、輪到第 1 顆）：放 SS 的比例。修前 0%、修後 100%。
  2. 閃屏（含一秒內連拍兩張都 ok2 的長閃屏、真實閃屏幀）：放 0 次。
  3. 多拍失敗／逾時／不是戰鬥／輪到別顆：放 0 次、照常拉弓、不卡死（假時鐘上限）。
  4. 1 段關卡、SS 關掉、stage2 但只有 ok1、本來就配得上的那幾張：多拍 0 張。
"""
import atexit
import glob
import json
import os
import random
import shutil
import signal
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tools")]
_TMP = tempfile.mkdtemp(prefix="ms_ss2_timing_")


def _cleanup():
    shutil.rmtree(_TMP, ignore_errors=True)


atexit.register(_cleanup)                            # 正常結束、失敗、例外、sys.exit 都會刪自己的暫存資料夾
for _sig in (signal.SIGTERM, signal.SIGHUP):         # 被終止（變異測試逾時、Ctrl-C 以外的中斷）也走 atexit
    signal.signal(_sig, lambda n, f: sys.exit(128 + n))
for _old in glob.glob(os.path.join(os.path.dirname(_TMP), "ms_ss2_timing_*")):     # 被 SIGKILL 留下的：超過 2 小時的才清（並行的不碰）
    try:
        if _old != _TMP and time.time() - os.path.getmtime(_old) > 7200:
            shutil.rmtree(_old, ignore_errors=True)
    except OSError:
        pass
for _k in ("MS_SHOTS_DIR", "MS_LOCK_DIR"):           # 一律暫存：不寫正式的截圖、鎖、出手紀錄（要在 import 專案模組之前）
    os.environ[_k] = os.path.join(_TMP, _k.lower())
    os.makedirs(os.environ[_k], exist_ok=True)
os.environ["MS_USE_HUD_ONNX"] = "1"                  # 假的 hud 也要「開著」
os.environ["MS_USE_ONNX"] = "0"                      # 盤面 ONNX 不用（選線被換成計時的替身，只看 SS 時機）
import no_phone  # noqa: E402
no_phone.install()

from ms.core import devices as D  # noqa: E402
from ms.battle import hud as HUD  # noqa: E402
from ms.battle import eyes as BE  # noqa: E402
from ms.battle import loop as LP  # noqa: E402
from ms.battle import shot_log  # noqa: E402
from ms.battle import ss as SSM  # noqa: E402
from ms.screens import event as E  # noqa: E402

shot_log.DIR = os.path.join(_TMP, "shots_log")
LP.EYES_DIR = os.path.join(_TMP, "eyes")
D.SHOT_DIR = os.path.join(_TMP, "devshots")
LP.D.zoom_items = lambda *a, **k: []                 # 不在 fixtures 旁邊寫 *_zoom.png
LP.deck_slot = lambda png, dev: None
assert all(os.environ[k].startswith(_TMP) for k in ("MS_SHOTS_DIR", "MS_LOCK_DIR")) and shot_log.DIR.startswith(_TMP), "沒隔離，不跑"

FX = os.path.join(ROOT, "tools", "fixtures")
IMG = os.path.join(FX, "training", "live1111", "iphone8_timeout_slot1.png")      # 真實 iPhone 8：輪到第 1 顆、有球號
FLASH_DIR = os.path.join(FX, "ss_flash_1210")
REAL_CLASSIFY = HUD.classify
FAILS = []


def check(name, ok, info=""):
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"：{info}"))
    if not ok:
        FAILS.append(name)


NOW = [1000.0]
time.time = lambda: NOW[0]                           # 全部模組同一個假時鐘（ss.time、loop.time 都是同一個 time 模組）
time.sleep = lambda s: NOW.__setitem__(0, NOW[0] + max(0.0, s))

TH = {"active_min_prob": 0.6, "active_min_margin": 0.3, "thinking_min_prob": 0.6, "ss_min_prob": 0.7, "ss_min_margin": 0.3,
      "armed_guard": 0.1}
_SSC = ("none", "ok1", "ok2", "armed")


def hf(ss, active=1):
    """假的 HudFrame（重建）：ss＝四格標籤；active＝浮起的那格（None＝四張都在原位）。"""
    slots = []
    for k in (1, 2, 3, 4):
        tp = [0.97, 0.015, 0.015] if k == active else [0.015, 0.015, 0.97]
        sp = [0.01] * 4
        sp[_SSC.index(ss[k - 1])] = 0.97
        slots.append(HUD.HudSlot(k, tp, sp))
    return HUD.HudFrame(slots, "iphone8", dict(TH), 1.0)


OK2 = ["ok2", "none", "none", "none"]
OK1 = ["ok1", "none", "none", "none"]
BATTLE = [{"text": "BATTLE", "x": 0.05, "y": 0.91}, {"text": "1", "x": 0.05, "y": 0.93}, {"text": "HP", "x": 0.08, "y": 0.757},
          {"text": "BOSS", "x": 0.5, "y": 0.06}]          # BOSS 戰（ss.want 要；重建）
TEAM = [{"screen": "team", "text": "", "x": 0, "y": 0}]
END = [{"screen": "end", "text": "", "x": 0, "y": 0}]
NOT_BATTLE = [{"screen": "unknown", "text": "", "x": 0, "y": 0}]
HUDMAP, CUR = {}, {"hud": None, "ocr": BATTLE}


def fake_classify(png, device):
    """look 的圖用路徑找；glance 另存的圖（ss2_*.png）用最近一次 glance 排好的 hud。"""
    if not HUD._switch_on():
        return None
    return HUDMAP.get(png, CUR["hud"])


HUD.classify = fake_classify
D.vision_ocr = lambda png: list(CUR["ocr"])          # 只有多拍那張的「是不是戰鬥」會用到


class Screens:
    @staticmethod
    def classify(items):
        return items[0]["screen"] if items and "screen" in items[0] else "battle"

    @staticmethod
    def step(screen, items, mem):
        return {"team": {"kind": "tap", "x": .5, "y": .7, "why": "選擇隊伍：出擊"},
                "end": {"kind": "done", "why": "打完"}}.get(screen, {"kind": "shoot", "why": ""})


class NoPacer:
    def __init__(self, *a, **k):
        pass

    def looked(self, key):
        pass

    def tapped(self, why, key):
        return 0.0


LP.R.Pacer = NoPacer


class Scenario:
    """looks：第 n 張戰鬥截圖的 hud（超過就用最後一個）；glances：第 n 次多拍 → ("ok", hud, 是不是戰鬥) ／ ("fail",) ／ ("timeout",)。
    m：時間（snap、ocr、see、route、glance）；no_pick：前幾次選線沒結果。"""
    def __init__(self, looks, glances=(), m=None, no_pick=0, after=None, drags=1):
        self.looks, self.glances, self.no_pick = list(looks), list(glances), no_pick
        self.after, self.max_drags = after, drags          # after：拉過一發之後每張的 hud（重拉測試）；drags：拉幾發才結束
        self.m = dict(snap=0.971, ocr=0.283, see=0.45, route=1.5, glance=0.971)
        self.m.update(m or {})


class Dev:
    """替身 iPhone 8（重建）：越獄機（cheap_look、有 glance）；look／glance 只複製 fixture、時鐘往前走。"""
    name, cheap_look, can_switch, settle = "iphone8", True, False, 0.0

    def __init__(self, sc, with_glance=True):
        self.sc, self.n, self.taps, self.drags, self.kept, self.last_png = sc, 0, [], [], [], ""
        self.profile, self.rect = D.PROFILES["iphone8"], D.GAME_RECTS["iphone8"]
        self.glances, self.glance_t, self.look_t, self.battle_looks = 0, [], [], 0
        self.dir = tempfile.mkdtemp(dir=_TMP, prefix="run_")     # 這一場的截圖；run() 結束就刪
        if not with_glance:
            self.glance = None

    def ss(self):
        return D.PROFILES["iphone8"]["ss"]

    def aspect(self):
        return self.profile["aspect"]

    def to_game(self, items):
        return items

    def look(self):
        self.look_t.append(NOW[0])
        NOW[0] += self.sc.m["snap"] + self.sc.m["ocr"]
        self.n += 1
        if self.n == 1:
            return TEAM
        if len(self.drags) >= self.sc.max_drags or self.n > 60:
            return END
        self.battle_looks += 1
        p = os.path.join(self.dir, f"look_{self.n}.png")
        os.symlink(IMG, p)                           # 符號連結（不複製 2 MB）：路徑不同＝ss.png_key 不同張
        HUDMAP[p] = self.sc.after if self.drags and self.sc.after is not None else \
            self.sc.looks[min(self.battle_looks, len(self.sc.looks)) - 1]
        self.last_png = p
        return list(BATTLE)

    def glance(self, timeout=4.0):
        self.glances += 1
        self.glance_t.append(NOW[0])
        g = self.sc.glances[min(self.glances, len(self.sc.glances)) - 1] if self.sc.glances else ("ok", hf(OK2), True)
        if g[0] == "timeout":
            NOW[0] += timeout
            raise subprocess.TimeoutExpired(["idevicescreenshot"], timeout)
        if g[0] == "fail":
            NOW[0] += 0.2
            raise subprocess.CalledProcessError(1, ["idevicescreenshot"])
        NOW[0] += g[3] if len(g) > 3 else self.sc.m["glance"]
        p = os.path.join(self.dir, "fast.png")
        _link(g[4] if len(g) > 4 else IMG, p)        # ss.confirm 會另存 ss2_N.png（真的複製，跟著這一場的資料夾刪）
        CUR["hud"], CUR["ocr"] = g[1], (BATTLE if g[2] else NOT_BATTLE)
        return p

    def keep(self, tag):
        self.kept.append(tag)
        return ""

    def tap(self, x, y, why):
        self.taps.append(why)

    def drag(self, a, b, ms, why, **kw):
        self.drags.append((NOW[0], why))


def _link(src, dst):
    """dst 指到 src 的符號連結（已存在就換掉）；照 glance 的樣子每次蓋同一個檔名。"""
    if os.path.lexists(dst):
        os.remove(dst)
    os.symlink(src, dst)


_see, _choose = BE.Eyes.see, LP.TC.choose


def run(sc, ss="stage2", with_glance=True, semi_fn=None):
    """跑一場（真的 loop._play_stage）。回 (放了 SS 沒, dev, 結果, 日誌, 第一張戰鬥截圖到拉弓的秒數)。"""
    SSM.reset()
    d = Dev(sc, with_glance)
    picks = [0]

    def see(self, *a, **k):
        r = _see(self, *a, **k)
        NOW[0] += sc.m["see"]
        return r

    def choose(*a, **k):
        NOW[0] += sc.m["route"]
        picks[0] += 1
        if picks[0] <= sc.no_pick:
            return None, "（替身）這一張沒有目標"
        return _choose(*a, **k)

    BE.Eyes.see, LP.TC.choose = see, choose
    logs = []
    t0 = NOW[0]
    try:
        r = LP.play_stage(d, {"target": {"id": "t"}, "ss": ss}, "", screens=Screens, timeout_s=600,
                          stopped_fn=lambda: NOW[0] - t0 > 900, log_fn=logs.append, semi_fn=semi_fn)
    except LP.RoundFailed as e:
        r = f"RoundFailed {e}"
    finally:
        BE.Eyes.see, LP.TC.choose = _see, _choose
        shutil.rmtree(d.dir, ignore_errors=True)
    fired = any(w.startswith("SS：第 1 顆") for w in d.taps)
    took = (d.drags[0][0] - d.look_t[1]) if d.drags and len(d.look_t) > 1 else None
    return fired, d, r, logs, took


def jitter(rng, **fix):
    m = dict(snap=rng.uniform(0.90, 1.10), ocr=rng.uniform(0.25, 0.32), see=rng.uniform(0.40, 0.60),
             route=rng.uniform(1.2, 1.8), glance=rng.uniform(0.70, 1.30))
    m.update(fix)
    return m


HAS_CONFIRM = hasattr(SSM, "confirm")
print(f"（ss.confirm {'有' if HAS_CONFIRM else '沒有（修前的程式）'}）")

# ======================================================================= KPI 1：真的 2 段
rng = random.Random(1215)
N = 20
res = [run(Scenario([hf(OK2)], m=jitter(rng))) for _ in range(N)]
rate = sum(f for f, *_ in res) / N
extra = [d.glances for _, d, *_ in res]
print(f"KPI 真的 2 段（iPhone 8 模擬 {N} 場）：放 SS {rate:.0%}；多拍張數 {sorted(set(extra))}；"
      f"第一張戰鬥截圖到拉弓 中位 {sorted(x[4] for x in res)[N // 2]:.2f} 秒")
check(f"真的 2 段（每張 ok2、截圖＋OCR＋看盤 ≥1.55 秒）：{N} 場都放 SS（修前 0%）", rate == 1.0, [(r[2], r[1].taps, r[3][-3:]) for r in res if not r[0]][:2])
check("　每場都照常拉 1 發、打完", all(r[2] == "done" and len(r[1].drags) == 1 for r in res), [(r[2], r[1].drags) for r in res][:3])
check(f"　多拍張數 ≤ CONFIRM_MAX（{getattr(SSM, 'CONFIRM_MAX', '?')}）", all(0 < x <= getattr(SSM, "CONFIRM_MAX", 0) for x in extra), extra)
f, d, r, lg, _ = run(Scenario([hf(OK2)], m=dict(see=0.45, glance=0.971)))
check("　SS 點在拉弓之前、點擊日誌寫「多拍 2 張確認」（第一張和上一張隔 1.70 秒配不上，多拍的兩張相隔 0.97 秒）",
      f and d.taps and "多拍 2 張確認" in d.taps[-1] and d.glances == 2, (d.taps, lg[-4:]))
# 本來就配得上（截圖＋OCR＋看盤 1.35 秒 ≤ 1.5）：前後兩張自然截圖就確認，不多拍
f, d, r, lg, _ = run(Scenario([hf(OK2)], m=dict(see=0.10)))
check("前後兩張自然截圖就配得上（1.35 秒）→ 放 SS、多拍 0 張", f and d.glances == 0, (d.glances, d.taps, lg[-3:]))
f, d, r, lg, _ = run(Scenario([hf(OK2)], m=dict(see=0.45, glance=0.971)), with_glance=False)
check("沒有 glance 的裝置（主手機／iPad 走 iphone-use，紅線 4）：不多拍、照常拉（不放 SS，和以前一樣）",
      not f and r == "done" and len(d.drags) == 1, (r, d.taps))

# ======================================================================= KPI 2：閃屏
FLIP0, FLIP = ["ok1", "ok1", "none", "none"], ["ok2", "ok2", "none", "none"]
bad = []
for see in (0.0, 0.05, 0.10, 0.20, 0.45):
    for gl in (0.90, 1.00, 1.10, 1.30):
        # 第 1 張 ok1／ok1（輪到第 1 顆）→ 第 2 張全畫面黃光：第 1、2 格一起 ok2 → 多拍的也都還在閃（ok2／ok2、輪到第 1 顆）
        f, d, r, lg, _ = run(Scenario([hf(FLIP0), hf(FLIP)], glances=[("ok", hf(FLIP), True)] * 3, m=dict(see=see, glance=gl)))
        if f or r != "done" or len(d.drags) != 1:
            bad.append((see, gl, f, r, d.glances, lg[-3:]))
check("閃屏（第 1、2 格同一張 ok1→ok2，之後多拍的都還在閃、輪到第 1 顆；看盤 0～0.45 秒 × glance 0.9～1.3 秒，含一秒內連拍兩張）："
      "20 種都不放、照常拉 1 發", not bad, bad[:3])
# 閃屏開始在前一張（自然截圖就在閃），第一張已經在閃：多拍兩張都還在閃
bad = []
for gl in (0.90, 1.05, 1.30):
    f, d, r, lg, _ = run(Scenario([hf(FLIP0), hf(FLIP), hf(FLIP)], glances=[("ok", hf(FLIP), True)] * 3, m=dict(see=0.45, glance=gl)))
    if f or len(d.drags) != 1:
        bad.append((gl, f, d.glances, lg[-3:]))
check("閃屏從前一張就開始、連三張以上都在閃（2.5 秒以上）：不放", not bad, bad)
# 真實閃屏幀（12/10 ATTENTION 全黃，hud 四格 ok2、四張都在原位）當成多拍的那張
FLASH_FR = []
if HUD._switch_on() and HUD.default()._load():
    for fn in sorted(os.listdir(FLASH_DIR)):
        if fn.endswith(".jpg"):
            FLASH_FR.append((fn, REAL_CLASSIFY(os.path.join(FLASH_DIR, fn), fn.split("_")[0]), os.path.join(FLASH_DIR, fn)))
    check("真實閃屏 5 張：hud 四格都 ok2、沒有輪到誰", len(FLASH_FR) == 5 and all(
        fr is not None and [fr.ss(k) for k in (1, 2, 3, 4)] == ["ok2"] * 4 and fr.active_slot() is None for _, fr, _ in FLASH_FR),
        [(n, fr and [fr.ss(k) for k in (1, 2, 3, 4)]) for n, fr, _ in FLASH_FR])
    bad = []
    for fn, fr, p in FLASH_FR:
        for ok_screen in (False, True):            # 文字辨識照實（不是戰鬥）、或假設被看成戰鬥
            f, d, r, lg, _ = run(Scenario([hf(OK2)], glances=[("ok", fr, ok_screen, 0.971, p)] * 3, m=dict(see=0.45)))
            if f or len(d.drags) != 1:
                bad.append((fn, ok_screen, f, lg[-2:]))
    check("真實閃屏幀當成多拍的那張（就算被看成戰鬥畫面）：不放、照常拉", not bad, bad[:3])
else:
    print("（hud 模型不在：跳過真實閃屏幀）")

# ======================================================================= KPI 3：多拍失敗
for name, gl in (("拍失敗（idevicescreenshot 出錯）", [("fail",)]), ("逾時", [("timeout",)]),
                 ("不是戰鬥畫面", [("ok", hf(OK2), False)]),
                 ("輪到第 2 顆（turn 變了）", [("ok", hf(["ok2", "ok2", "none", "none"], active=2), True)]),
                 ("看不出輪到誰（四張都在原位）", [("ok", hf(OK2, active=None), True)]),
                 ("hud 讀不到", [("ok", None, True)]),
                 ("變成 armed（GO!）", [("ok", hf(["armed", "none", "none", "none"]), True)]),
                 ("回到 ok1", [("ok", hf(OK1), True)]),
                 ("第二張逾時", [("ok", hf(OK2), True), ("timeout",)])):
    t0 = NOW[0]
    f, d, r, lg, took = run(Scenario([hf(OK2)], glances=gl, m=dict(see=0.45)))
    seen_after = [x for x in d.look_t if d.glance_t and d.drags and d.glance_t[0] < x < d.drags[0][0]]
    check(f"多拍{name}：不放 SS、照常拉 1 發、打完、多拍之後沒再多看一張就拉（{took and round(took, 1)} 秒拉弓）",
          not f and r == "done" and len(d.drags) == 1 and d.glance_t and not seen_after and NOW[0] - t0 < 60
          and d.glances <= getattr(SSM, "CONFIRM_MAX", 0), (r, d.taps, d.glances, seen_after, lg[-3:]))
# 時間界線：多拍太快（< STAGE2_GAP_S）、太慢（> STAGE2_MAX_GAP_S）都不配
f, d, r, lg, _ = run(Scenario([hf(OK2)], m=dict(see=0.45, glance=0.10)))
check("多拍兩張只隔 0.10 秒（< 0.25，同一刻）：不放、照常拉", not f and len(d.drags) == 1 and d.glances == 2, (d.taps, lg[-2:]))
f, d, r, lg, _ = run(Scenario([hf(OK2)], m=dict(see=0.45, glance=1.70)))
check("多拍每張 1.70 秒（> 1.5，太舊）：不放、照常拉", not f and len(d.drags) == 1 and d.glances == 2, (d.taps, lg[-2:]))
# 每輪上限：選線沒結果、同一輪又回到迴圈頂端好幾次 → 這一輪總共還是最多 CONFIRM_MAX 張
f, d, r, lg, _ = run(Scenario([hf(OK2)], glances=[("ok", hf(OK1), True)], m=dict(see=0.45), no_pick=3))
check("同一輪選線 3 次沒結果（迴圈回頂端 3 次）、確認不了：多拍只做一次（1 張就停），之後不再多看、照常拉",
      not f and d.glances == 1 and len(d.drags) == 1, (d.glances, d.battle_looks, lg[-3:]))
f, d, r, lg, _ = run(Scenario([hf(OK2)], m=dict(see=0.45, glance=1.70), no_pick=3))
check("同一輪多拍一直配不上（每張 1.7 秒）＋選線 3 次沒結果：這一輪總共 ≤ CONFIRM_MAX 張",
      not f and d.glances <= getattr(SSM, "CONFIRM_MAX", 0) and len(d.drags) == 1, (d.glances, lg[-3:]))
f, d, r, lg, _ = run(Scenario([hf(OK2)], m=dict(see=0.45), no_pick=2))
check("確認了但選線先沒結果、下一張才有：不放（確認的是前一張，換了截圖不能拿來用）、這一輪不再多拍（≤ CONFIRM_MAX 張）、照常拉",
      not f and d.glances <= getattr(SSM, "CONFIRM_MAX", 0) and len(d.drags) == 1, (d.glances, d.taps))
# 2026-12-15 審查補：拍失敗／hud 讀不到之後就不再拍；半自動、重拉都不多拍；自然截圖是同一回合 ok1→ok2 互換時不多拍、這一輪不放
f, d, r, lg, _ = run(Scenario([hf(OK2)], glances=[("fail",), ("ok", hf(OK2), True)], m=dict(see=0.45)))
check("多拍第 1 張失敗、第 2 張本來會成功：只拍 1 張就停、不放", not f and d.glances == 1 and len(d.drags) == 1, (d.glances, d.taps))
f, d, r, lg, _ = run(Scenario([hf(OK2)], glances=[("ok", None, True), ("ok", hf(OK2), True)], m=dict(see=0.45)))
check("多拍第 1 張 hud 讀不到、第 2 張本來會成功：只拍 1 張就停、不放", not f and d.glances == 1 and len(d.drags) == 1, (d.glances, d.taps))
f, d, r, lg, _ = run(Scenario([hf(OK2)], m=dict(see=0.45)), semi_fn=lambda info: {"deg": 45.0, "ss": False})
check("半自動（每張 ok2、stage2）：多拍 0 張、照常拉", d.glances == 0 and len(d.drags) == 1 and r == "done", (d.glances, r, lg[-2:]))
f, d, r, lg, _ = run(Scenario([hf(["none"] * 4)], after=hf(OK2), drags=2, m=dict(see=0.45)))
check("重拉（第 1 發時 none 沒多拍；沒射出去、同一顆 8 秒後再拉時變 ok2，同一回合前面沒有 ok1）：重拉那一發多拍 0 張、不放",
      d.glances == 0 and len(d.drags) == 2 and not f and any("再拉一次" in w for _, w in d.drags), (d.glances, d.drags, lg[-3:]))
_cfm = getattr(SSM, "confirm", None)
SSM.confirm = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("替身：多拍出錯"))
try:
    f, d, r, lg, _ = run(Scenario([hf(OK2)], m=dict(see=0.45)))
finally:
    if _cfm is None:
        del SSM.confirm
    else:
        SSM.confirm = _cfm
check("ss.confirm 丟例外：loop 不中斷、當成確認不了（不放）、照常拉 1 發、日誌寫出錯",
      r == "done" and not f and len(d.drags) == 1 and any("多拍出錯" in x for x in lg), (r, d.taps, lg[-3:]))
f, d, r, lg, _ = run(Scenario([hf(OK1), hf(OK2)], m=dict(see=0.45)))
check("自然截圖同一回合先 ok1 後 ok2（互換，可能是只蓋到這一格的閃光；多拍前那張已是第二張 ok2）：不多拍（0 張）、這一輪不放、照常拉，日誌寫原因",
      not f and d.glances == 0 and len(d.drags) == 1 and any("前面有一張 ok1" in x for x in lg), (d.glances, d.taps, lg[-4:]))

# ======================================================================= KPI 4：不需要 2 段的回合不多拍
for name, ss, looks in (("1 段（True）、hud ok2", True, [hf(OK2)]), ("1 段（\"stage1\"）、hud ok1", "stage1", [hf(OK1)]),
                        ("1 段、hud ok2", "stage1", [hf(OK2)]), ("SS 關掉（False）", False, [hf(OK2)]), ("SS 關掉（\"off\"）", "off", [hf(OK2)]),
                        ("stage2 但只有 ok1", "stage2", [hf(OK1)]), ("stage2 但 none", "stage2", [hf(["none"] * 4)]),
                        ("stage2 但 armed", "stage2", [hf(["armed", "none", "none", "none"])])):
    f, d, r, lg, _ = run(Scenario(looks, m=dict(see=0.45)), ss=ss)
    check(f"{name}：多拍 0 張、照常拉", d.glances == 0 and len(d.drags) == 1 and r == "done", (d.glances, r, lg[-2:]))

# ======================================================================= ss.confirm 本身（模組層）
if HAS_CONFIRM:
    class Stub:
        name, cheap_look, last_png, rect = "iphone8", True, "", D.GAME_RECTS["iphone8"]

        def __init__(self, glances=(), measured=True):
            self.q, self.n, self.measured = list(glances), 0, measured

        def ss(self):
            return D.PROFILES["iphone8"]["ss"] if self.measured else None

        adv = 0.0                                    # 每拍一張時鐘往前走幾秒（預設不走）

        def glance(self, timeout=4.0):
            self.n += 1
            NOW[0] += self.adv
            p = os.path.join(_TMP, "stub", "fast.png")
            os.makedirs(os.path.dirname(p), exist_ok=True)
            fr, src = self.q.pop(0)
            _link(src, p)
            CUR["hud"] = fr
            return p

    def first(dev, labs, t=500.0, tid=7, rnd=3, act=1):  # noqa: E306
        p = os.path.join(_TMP, f"stub_first_{t}.png")
        _link(IMG, p)
        SSM.note(dev.name, t, p, hf(labs, act), tid, rnd)
        dev.last_png = p

    SSM.reset()
    s = Stub()
    first(s, OK2)
    s.cheap_look = False
    check("confirm：不便宜的裝置 → None、不拍", SSM.confirm(s, 1, "stage2", lambda p: True) is None and s.n == 0)
    for en in (True, "stage1", False, "off", None):
        SSM.reset()
        s = Stub()
        first(s, OK2)
        check(f"confirm：開關 {en!r} → None、不拍", SSM.confirm(s, 1, en, lambda p: True) is None and s.n == 0)
    SSM.reset()
    s = Stub(measured=False)
    first(s, OK2)
    check("confirm：沒量過 SS 位置 → None、不拍", SSM.confirm(s, 1, "stage2", lambda p: True) is None and s.n == 0)
    # 真實閃屏幀＋真實文字辨識（E.classify 認不得）：多拍那張不是戰鬥、也不是輪到第 1 顆 → False
    for fn, fr, p in FLASH_FR:
        SSM.reset()
        s = Stub([(fr, p)] * 2)
        first(s, OK2, t=NOW[0])
        items = json.load(open(p[:-4] + ".vision.json", encoding="utf-8"))
        r_ = SSM.confirm(s, 1, "stage2", lambda q: E.classify(items) == "battle")
        check(f"confirm：真實閃屏 {fn} 當成多拍的那張 → False（確認不了）", r_ is False and s.n == 1, (r_, s.n, SSM._cf.get("iphone8")))
    # 審查重現（M5）：截圖 A confirm 確認了 → 同一輪同一格換成截圖 B（上一張 ok1、B ok2，自然判斷是 wait）→ auto 不可以拿 A 的確認來點
    SSM.reset()
    s = Stub([(hf(OK2), IMG)] * 2)
    s.taps = []
    s.tap = lambda x, y, why: s.taps.append(why)
    first(s, OK2, t=NOW[0] - 1.0)
    a_png = s.last_png
    ok_a = SSM.confirm(s, 1, "stage2", lambda q: True)
    BOSS_ITEMS = [{"text": "BOSS", "x": 0.5, "y": 0.06}]
    first(s, OK1, t=NOW[0] + 0.5)
    first(s, OK2, t=NOW[0] + 1.0)
    nat = SSM._stage2("iphone8", len(SSM._hist["iphone8"]) - 1, 1)[0]
    hit_b = SSM.auto(s, BOSS_ITEMS, {"kind": "route"}, 1, "stage2")
    s.last_png = a_png
    hit_a = SSM.auto(s, BOSS_ITEMS, {"kind": "route"}, 1, "stage2")
    check("審查重現：A 確認了、同輪同格換成 B（上一張 ok1、B ok2，自然判斷 wait）→ auto 對 B 不點；換回 A 才點",
          ok_a is True and nat == "wait" and hit_b is False and hit_a is True and len(s.taps) == 1, (ok_a, nat, hit_b, hit_a, s.taps))
    # 2026-12-15 複審：「這一回合前面有 ok1」往回看要跨過看不出輪到誰的那張（turn_id 會跳號），到 hud 明確說輪到別格為止
    UNSURE = hf(OK2, active=None)

    def seq_confirm(frames):
        """frames：[(四格標籤 或 HudFrame, turn_id)]，每張隔 1.7 秒（自然截圖配不上）；最後一張是現在。多拍兩張 ok2、輪到第 1 顆、隔 1.0 秒。"""
        SSM.reset()
        s_ = Stub([(hf(OK2), IMG)] * 2)
        s_.adv = 1.0
        t_ = NOW[0]
        for labs, tid_ in frames:
            p_ = os.path.join(_TMP, f"seq_{t_}.png")
            _link(IMG, p_)
            SSM.note("iphone8", t_, p_, labs if isinstance(labs, HUD.HudFrame) else hf(labs), tid_, 3)
            s_.last_png = p_
            t_ += 1.7
        NOW[0] = t_                                  # 第一張多拍：離現在這張 1.7 秒（配不上），第二張再 +1.0（配得上）
        return SSM.confirm(s_, 1, "stage2", lambda q: True), s_.n

    for what, frames, want, n_want in (
            ("ok1(5) → 看不出輪到誰(6) → ok2(7) → ok2(7)", [(OK1, 5), (UNSURE, 6), (OK2, 7), (OK2, 7)], False, 0),
            ("ok1(7) → ok2(7) → ok2(7)（turn_id 沒跳號）", [(OK1, 7), (OK2, 7), (OK2, 7)], False, 0),
            ("ok1(5) → 看不出(6) → 看不出(7) → ok2(8) → ok2(8)", [(OK1, 5), (UNSURE, 6), (UNSURE, 7), (OK2, 8), (OK2, 8)], False, 0),
            ("N2：前一顆的回合第 1 格 ok1（輪到第 2 顆）→ 這顆回合一開始就 ok2", [(hf(OK1, active=2), 4), (OK2, 5), (OK2, 5)], True, 2),
            ("N2：上一輪第 1 顆 ok1 → 第 2、3、4 顆的回合 → 這一輪一開始就 ok2",
             [(OK1, 1), (hf(OK1, active=2), 2), (hf(OK1, active=3), 3), (hf(OK1, active=4), 4), (OK2, 5), (OK2, 5)], True, 2),
            ("N2：前一顆的回合 ok1 → 看不出輪到誰 → 這顆 ok2", [(hf(OK1, active=2), 4), (UNSURE, 5), (OK2, 6), (OK2, 6)], True, 2)):
        got, n_ = seq_confirm(frames)
        check(f"confirm 往回看 ok1：{what} → {got}、多拍 {n_} 張", got is want and n_ == n_want, (got, n_, SSM._cf.get("iphone8")))
    # 2026-12-15 補審：多拍那張被拒（不是戰鬥畫面）→ 紀錄裡改成 turn_id=None；下一張自然截圖 1 秒後（同一回合 ok2）不可拿它配對
    for rej, ok_screen in (("不是戰鬥畫面", False), ("（對照：是戰鬥、確認了）", True)):
        SSM.reset()
        s = Stub([(hf(OK2), IMG)] * 2)
        s.adv, s.taps = 1.0, []
        s.tap = lambda x, y, why, _s=s: _s.taps.append(why)
        first(s, OK2, t=NOW[0] - 1.0, tid=21, rnd=8)
        got = SSM.confirm(s, 1, "stage2", lambda q, _o=ok_screen: _o)
        g_tid = [e[2] for e in SSM._hist["iphone8"]][-1]
        first(s, OK2, t=NOW[0], tid=21, rnd=8)                   # 多拍那張之後 1.0 秒的自然截圖（auto 走一般 _stage2）
        nat = SSM._stage2("iphone8", len(SSM._hist["iphone8"]) - 1, 1)[0]
        hit = SSM.auto(s, [{"text": "BOSS", "x": 0.5, "y": 0.06}], {"kind": "route"}, 1, "stage2")
        if not ok_screen:
            check("多拍那張被拒（不是戰鬥）：confirm False、那張的 turn_id 改成 None、1 秒後的自然截圖不拿它配對（wait、auto 不點）",
                  got is False and s.n == 1 and g_tid is None and nat == "wait" and hit is False and not s.taps, (got, s.n, g_tid, nat, hit, s.taps))
        else:
            check("　對照：多拍那張確認了 → turn_id 保留（21）；之後的自然截圖可以和它配對",
                  got is True and g_tid == 21 and nat == "fire", (got, g_tid, nat))
    # 同一輪只做一次
    SSM.reset()
    s = Stub([(hf(OK1), IMG)] * 4)
    first(s, OK2, t=NOW[0])
    a1 = SSM.confirm(s, 1, "stage2", lambda q: True)
    a2 = SSM.confirm(s, 1, "stage2", lambda q: True)
    check("confirm：同一格同一輪第二次呼叫 → None、不再拍", a1 is False and a2 is None and s.n == 1, (a1, a2, s.n))
    # 上一張不同回合（turn_id 不同）時，第一張自己不能直接配
    SSM.reset()
    s = Stub()
    p0 = os.path.join(_TMP, "stub_prev.png")
    _link(IMG, p0)
    SSM.note("iphone8", 499.0, p0, hf(OK2), 6, 3)
    first(s, OK2, t=500.0, tid=7)
    check("上一張 ok2 但不同回合（turn_id 6→7）：第一張不放（auto 不點）", SSM._stage2("iphone8", len(SSM._hist["iphone8"]) - 1, 1)[0] == "wait")
    # 閃光：配對的上一張在閃光期間也不算（長閃屏），而且閃光那幾格一直 ok2 就一路延長到 FLASH_CHAIN_S
    for gaps, want in (((1.05,), "wait"), ((0.9, 1.0), "wait"), ((1.1, 1.1), "wait"), ((1.3, 1.3), "wait"), ((2.0, 2.0, 1.2), "wait"), ((6.2, 0.5), "fire")):
        SSM.reset()
        t = 600.0
        for labs in (FLIP0, FLIP):
            pp = os.path.join(_TMP, f"fl_{t}.png")
            _link(IMG, pp)
            SSM.note("iphone8", t, pp, hf(labs), 9, 4)
            t += 0.5
        t -= 0.5
        for g in gaps:
            t += g
            pp = os.path.join(_TMP, f"fl_{t}.png")
            _link(IMG, pp)
            SSM.note("iphone8", t, pp, hf(FLIP), 9, 4)
        got = SSM._stage2("iphone8", len(SSM._hist["iphone8"]) - 1, 1)[0]
        check(f"閃光後每張間隔 {gaps}（閃光的格一直 ok2）→ {want}", got == want, (got, SSM._stage2("iphone8", len(SSM._hist["iphone8"]) - 1, 1)[1]))
    # 閃光後另一格退回 ok1（不會一路延長）：只靠 FLASH_TAINT_S 本身、和「上一張在閃光期間」擋
    HALF = ["ok2", "ok1", "none", "none"]
    for after, want, what in (((0.4, 0.8), "wait", "閃光後 0.4、0.8 秒兩張（1 秒內都不算）"),
                              ((1.05,), "wait", "閃光後 1.05 秒一張，配的上一張就是閃光那張（上一張在閃光期間）"),
                              ((1.05, 1.5), "fire", "閃光後 1.05、1.5 秒兩張（都在 1 秒外）")):
        SSM.reset()
        for k, (t, labs) in enumerate([(700.0, FLIP0), (700.5, FLIP)] + [(700.5 + a, HALF) for a in after]):
            pp = os.path.join(_TMP, f"half_{t}.png")
            _link(IMG, pp)
            SSM.note("iphone8", t, pp, hf(labs), 11, 5)
        got = SSM._stage2("iphone8", len(SSM._hist["iphone8"]) - 1, 1)
        check(f"閃光後另一格退回 ok1（不延長）：{what} → {want}", got[0] == want, got[:2])

check("沒有任何碰手機的呼叫（no_phone）", not no_phone.HITS, no_phone.HITS)
print(f"\n{len(FAILS)} 項失敗" if FAILS else "\n全部通過")
sys.exit(1 if FAILS else 0)
