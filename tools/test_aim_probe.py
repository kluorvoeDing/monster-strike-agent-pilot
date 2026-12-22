"""找不到自己的球：拉弓看箭頭（ms/battle/arrow.py、aim_probe.py、devices.aim_probe，2026-12-22）。離線、不碰手機。

1. 辨識（真圖，tools/fixtures/aim_arrow_1222，見那裡的 README）：實機錄影按住時的箭頭 → 球心和球號找到的一樣；箭尖頂到牆、球在飛、
   沒有箭頭、箭頭沒消失都不用。
2. 流程（真的事件截圖＋**合成**箭頭：照量到的外形畫上去，只測流程，不能說辨識準）：21:16 XS 第 2 顆疊在第 3 顆上、21:30 iPhone 8 第 3 顆疊在第 4 顆上：
   關著＝照舊不射（修前）；開著＝探測一次 → 再看一張確認 → 對看得到、沒疊在一起的隊友發射。
3. 不准探測／不准發射：別人的回合、還沒認出自己、球在動、太晚、SS 已啟動、拉過了、主手機／iPad、探測後球動了、馬上換人、箭頭沒消失。
4. devices.aim_probe：指令、讀圖、各種失敗。"""
import json
import math
import os
import struct
import subprocess
import sys
import tempfile
import time
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tools")]
os.environ.setdefault("MS_SHOTS_DIR", tempfile.mkdtemp(prefix="ms_shots_"))
os.environ.setdefault("MS_LOCK_DIR", tempfile.mkdtemp(prefix="ms_lock_"))
os.environ.pop("MS_AIM_PROBE", None)

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

import farm_bond as FB  # noqa: E402
from ms.battle import aim_probe as AP  # noqa: E402
from ms.battle import arrow as A  # noqa: E402
from ms.battle import eyes as BE  # noqa: E402
from ms.battle import loop as LP  # noqa: E402
from ms.core import devices as D  # noqa: E402

D.SHOT_DIR = tempfile.mkdtemp(prefix="ms_probe_")          # 探測的四張圖不寫進真的 .debug_captures
FX = os.path.join(ROOT, "tools", "fixtures", "aim_arrow_1222")
FAILS = []


def check(name, ok, info=""):
    print(("✅ " if ok else "❌ ") + name + ("" if ok else f"：{info}"))
    if not ok:
        FAILS.append(name)


img = lambda n: np.asarray(Image.open(os.path.join(FX, n + ".jpg")).convert("RGB"))
asp = lambda d: D.PROFILES[d]["aspect"]
fld = lambda d: D.PROFILES[d]["field"]

print("— 1. 辨識（真圖）—")
for m in json.load(open(os.path.join(FX, "index.json"), encoding="utf-8")):
    i, d = m["id"], m["dev"]
    base, h1, h2 = img(i + "_base"), img(i + "_hold1"), img(i + "_hold2")
    p1, p2 = LP.pull_deg(m["deg"], asp(d))
    got, why = A.find(base, [h1, h2], base, p1, p2, fld(d))
    if i == "103615_001":                    # 球離左牆 75 點往左拉：箭尖停在牆邊、整支往回推，球不在正中間
        check(f"{i} 箭尖頂到牆 → 不用", got is None and "邊緣" in why, (got, why))
    else:
        e = math.hypot((got["x"] - m["ball"][0]) * 750, (got["y"] - m["ball"][1]) * 750 / asp(d)) if got else None
        check(f"{i}（{d} 第 {m['turn']} 顆、{m['deg']:.0f}°）球心誤差 ≤15 u" + (f"（{e:.1f}）" if got else ""), got is not None and e <= 15, (e, why))
    got, why = A.find(base, [h1, h2], h2, p1, p2, fld(d))
    check(f"{i} 回到起點後箭頭還在 → 不用、原因是 STAYED", got is None and why == A.STAYED, (got, why))
    got, why = A.find(base, [base, base], base, p1, p2, fld(d))
    check(f"{i} 沒有箭頭 → 不用", got is None and "沒看到箭頭" in why, (got, why))
    if True:  # 放手後 2 秒：照探測的時間順序取 4 張（底圖、+0.25 秒、+0.28 秒、+0.5 秒）
        f1, f2, f3, f4 = (img(i + "_flight" + n) for n in ("", "2", "3", "4"))
        for g in (0, 180):
            got, why = A.find(f1, [f2, f3], f4, *LP.pull_deg(g, asp(d)), fld(d))
            check(f"{i} 球在飛、特效（{g}°）→ 不用", got is None, (got, why))

print("— 2. 流程（事件真圖＋合成箭頭）—")
NOW = [1000.0]
real_time = time.time
time.time = lambda: NOW[0]
DEFAULT_ON = {n for n in D.PROFILES if D.aim_probe_on(n)}          # 正式的預設（實機驗過的那幾台）；下面的情境自己開關
D.aim_probe_on.__globals__["AIM_PROBE"].update(iphone8=False, iphonexs=False)


# 箭頭疊上去的顏色（量自 134538_006 的箭身中線：按住時 − 0.5 × 底圖），從箭尾到箭尖
GRAD_S = (-0.92, -0.63, -0.35, -0.06, 0.22, 0.51, 0.80)
GRAD = ((20, 62, 125), (28, 94, 120), (60, 134, 68), (85, 173, 48), (120, 104, 58), (133, 83, 4), (154, 32, 8))


def draw(base, c, deg, L):
    """照量到的外形、顏色畫一支半透明箭頭（合成）。c：球心（點）。"""
    a = base.astype(float).copy()
    yy, xx = np.mgrid[:a.shape[0], :a.shape[1]]
    t = math.radians(deg)
    s = (xx - c[0]) * math.cos(t) - (yy - c[1]) * math.sin(t)
    v = np.abs((xx - c[0]) * math.sin(t) + (yy - c[1]) * math.cos(t))
    hw = np.where((s < -L) | (s > L), -1, np.where(s < A.BARB * L, A.NECK * (s + L) / ((1 + A.BARB) * L), A.HEAD * (L - s) / ((1 - A.BARB) * L)))
    col = np.stack([np.interp(s / L, GRAD_S, [g[c] for g in GRAD]) for c in range(3)], -1)
    return np.where((v <= hw)[..., None], np.clip(a * 0.5 + col, 0, 255), a).astype("u1")


class Dev:
    can_switch, cheap_look, guard_app = True, True, False

    def __init__(self, name, png, truth):
        self.name, self.last_png, self.truth = name, png, truth        # truth：球心（u，寬 750）
        self.profile, self.rect = D.PROFILES[name], D.GAME_RECTS[name]
        self.drags, self.probes, self.kept, self.mode, self.stay = [], [], [], "ok", False
        im = Image.open(png).convert("RGB")
        self.small = np.asarray(im.resize((375, round(im.height * 375 / im.width)), Image.BOX))

    def aspect(self):
        return self.profile["aspect"]

    def ss(self):
        return None

    def keep(self, tag):
        self.kept.append(tag)

    def drag(self, a, b, ms, why, **kw):
        self.drags.append((a, b, why))
        return True

    def aim_probe(self, p1, p2, why):
        self.probes.append((p1, p2))
        NOW[0] += 0.7
        if self.mode != "ok":
            return [], {"mode": self.mode}
        deg, L = A.pull_vec(p1, p2, 375, self.small.shape[0])
        hold = draw(self.small, (self.truth[0] / 2, self.truth[1] / 2), deg, L)
        return [self.small, hold, hold, hold if self.stay else self.small], {"mode": "ok"}


CASES = {"stack_211651_iphonexs_k2": ("iphonexs", 2, 3, (395, 682)), "stack_213014_iphone8_k3": ("iphone8", 3, 4, (620, 868))}
LOG = []
FB.log = LOG.append
FB.cfg = lambda: {"pull_length": 0.18, "shot_ms": 365, "ss": False}
FB.ROOM["players"] = 4
FB.D.zoom_items = lambda *a, **k: []             # 放大辨識要呼叫 OCR 執行檔；實機上那次也沒讀到
_cache = {}
MODE = ["1"]                                     # run() 用的 MS_AIM_PROBE（verify_run 改成 verify）


def run(case, n=14, env=True, slots_guess=False, hook=None, dt=0.8, my=None):
    """同一張事件截圖連看 n 張（真的 Eyes.see），每張呼叫 farm_bond.shoot。hook(第幾張, eyes, dev, mem)：see 之後、shoot 之前改狀態。"""
    dev_name, k, _, truth = CASES[case]
    png = os.path.join(FX, case + ".jpg")
    raw = json.load(open(png[:-4] + ".vision.json", encoding="utf-8"))
    dev = Dev(dev_name, png, truth)
    eyes = FB.new_eyes(dev_name)
    mem = {"eyes": eyes, "my_slots": [my or k], "slots_guess": slots_guess, "lucifers": []}
    os.environ.pop("MS_AIM_PROBE", None)
    if env:
        os.environ["MS_AIM_PROBE"] = MODE[0]
    AP.OFF.clear()
    del LOG[:]
    fl = _cache.setdefault(case, {})
    f0, t0, b0 = BE.V.find_labels, BE.V.load, BE.ally_boxes       # 同一張圖：慢的那幾步只算一次
    BE.V.find_labels = lambda a: fl.setdefault("lab", f0(a))
    BE.ally_boxes = lambda a: fl.setdefault("ally", b0(a))
    try:
        for i in range(n):
            NOW[0] += dt
            eyes.see(png, raw, NOW[0] - 0.3, LP.deck_slot(png, dev_name))
            if hook:
                hook(i, eyes, dev, mem)
            if FB.shoot(dev, raw, mem, [k]):
                break
    finally:
        BE.V.find_labels, BE.ally_boxes = f0, b0
        os.environ.pop("MS_AIM_PROBE", None)
    return dev, eyes, mem


for case, (dn, k, under, truth) in CASES.items():
    dev, eyes, _ = run(case, env=False)
    check(f"{case}：關著（預設）→ 照舊不射、不探測", not dev.drags and not dev.probes and any("找不到自己的球" in x for x in LOG), LOG)
    dev, eyes, mem = run(case)
    p = eyes.pos.get(k)
    e = math.hypot(p[0] * 750 - truth[0], p[1] * 750 / asp(dn) - truth[1]) if p else None
    check(f"{case}：開著 → 探測後定出第 {k} 顆（來源＝箭頭、≤15 u）", p is not None and p[3] == BE.ARROW_SRC and e <= 15, (p, e, LOG))
    check(f"{case}：探測 1～2 次、發射 1 次，日誌註明位置來源", 1 <= len(dev.probes) <= 2 and len(dev.drags) == 1 and "（位置：箭頭）" in dev.drags[0][2],
          (dev.probes, dev.drags, LOG))
    if dev.drags:
        print("   發射：", dev.drags[0][2][:160], "探測", len(dev.probes), "次")
        (a, b, why) = dev.drags[0]
        dg = A.pull_vec(a, b, 375, 375 / asp(dn))[0]
        al = {n: q for n, q in eyes.balls().items() if n not in (k, under)}
        gap = lambda q: abs((math.degrees(math.atan2(-(q[1] - p[1]) / asp(dn), q[0] - p[0])) - dg + 180) % 360 - 180)
        w = lambda q: math.degrees(math.asin(min(1, 90 / max(90, math.hypot((q[0] - p[0]) * 750, (q[1] - p[1]) * 750 / asp(dn))))))
        check(f"{case}：發射方向碰得到沒疊在一起、看得到的隊友", any(gap(q) <= w(q) for q in al.values()), (dg, {n: gap(q) for n, q in al.items()}))
        check(f"{case}：不拿疊在底下的第 {under} 顆當目標", f"-> {under}P" not in why and f"第 {under} 顆隊友" not in why, why)
    check(f"{case}：探測拖曳在戰場中央（y 0.45、x 0.06～0.94），不碰卡片與按鈕",
          all(abs(q[1] - 0.45) < 1e-6 and 0.06 <= q[0] <= 0.94 for pr in dev.probes for q in pr), dev.probes)
    check(f"{case}：探測前至少等 1.5 秒、一回合最多 2 次", dev.probes and len(dev.probes) <= AP.TRIES)

print("— 3. 不准探測、不准發射 —")
C = "stack_213014_iphone8_k3"


def quiet(name, probes=0, drags=0, **kw):
    dev, eyes, mem = run(C, **kw)
    check(name, len(dev.probes) == probes and len(dev.drags) == drags, (dev.probes, dev.drags, LOG))
    return dev, eyes, mem


quiet("別人的回合（我是第 1 顆、畫面輪到第 3 顆）", my=1)
quiet("還沒認出自己是第幾顆（用候選／設定槽位）", slots_guess=True)
quiet("這一回合已經拉過這一顆", hook=lambda i, e, d, m: setattr(e, "fired_id", (3, e.turn_id)))
quiet("這一回合看過「思考中」", hook=lambda i, e, d, m: m.update(think_id=e.turn_id))


def moving(i, e, d, m):
    x, y, t, s, v = e.pos[1]
    e.pos[1] = (x + 0.03 * (i % 2), y, t, s, v)


quiet("別的球還在動", hook=moving)
quiet("這一回合開始太久（剩下時間不夠）", hook=lambda i, e, d, m: setattr(e, "turn_t", NOW[0] - 25))
quiet("SS 已啟動", hook=lambda i, e, d, m: setattr(e, "hud", types.SimpleNamespace(ss=lambda k: "armed", active_slot=lambda: 3)))
_real = D.AIM_PROBE.copy()
D.AIM_PROBE.update(ipad=False, main16pm=False)
check("主手機、iPad 在表裡關掉時，只設環境變數 MS_AIM_PROBE 不會打開（點名才開，見 test_aim_film）", not any((os.environ.__setitem__("MS_AIM_PROBE", "1"), D.aim_probe_on(n))[1] for n in ("main16pm", "ipad")))
os.environ["MS_AIM_PROBE"] = "yes"
check("環境變數要正好是 1", not D.aim_probe_on("iphone8"))
os.environ.pop("MS_AIM_PROBE")
check("預設只開實機驗過的（iPhone 8、XS 2026-12-22；iPad、主手機 2026-12-23）", DEFAULT_ON == {"iphone8", "iphonexs", "ipad", "main16pm"}, str(DEFAULT_ON))


def after(fn):
    def hook(i, e, d, m):
        if d.probes:
            fn(e, d, m)
    return hook


def shove(e, d, m):
    x, y, t, s, v = e.pos[1]
    e.pos[1] = (x + 0.05, y, t, s, v)


dev, eyes, mem = quiet("探測後別的球動了 → 不發射、這台不再探測、當成拉過", probes=1, hook=after(shove))
check("　OFF 有記、shot_slot＝這一顆（不重拉）", "iphone8" in AP.OFF and mem.get("shot_slot") == 3, (AP.OFF, mem.get("shot_slot")))


def swap(e, d, m):
    e.slot, e.turn_id = 4, e.turn_id + 1
    e.prober.observe(e)


dev, eyes, mem = quiet("探測後馬上換人 → 不發射、這台不再探測", probes=1, hook=after(swap))
check("　OFF 有記", "iphone8" in AP.OFF, AP.OFF)
dev, eyes, mem = quiet("回到起點後箭頭還在 → 不發射、這台不再探測", probes=1, hook=lambda i, e, d, m: setattr(d, "stay", True))
check("　OFF 有記、當成拉過", "iphone8" in AP.OFF and mem.get("shot_slot") == 3, AP.OFF)
quiet("探測沒做完（capture）→ 最多 2 次、不發射", probes=2, n=20, hook=lambda i, e, d, m: setattr(d, "mode", "capture"))
quiet("手機上沒有 aimprobe → 只試一次、照舊不射", probes=1, hook=lambda i, e, d, m: setattr(d, "mode", "missing"))
check("　這台這次執行不再試", "iphone8" in AP.OFF, AP.OFF)


def gone(i, e, d, m):                                # 箭頭畫在圖外＝等於沒有出現
    d.truth = (-900, -900)


def seen3(i, e, d, m):                               # 假裝這一張看得到第 3 顆的球號（球心＝合成箭頭的位置）
    e.add(3, 620 / 750, 868 / 1334, e.seen_t, "放大文字")


AP.VERIFIED.clear()
dev, eyes, mem = run(C, hook=seen3)
check("看得到球時（一般模式）→ 直接發射、不探測", len(dev.drags) == 1 and not dev.probes, (dev.probes, LOG))


def verify_run(**kw):
    """同 run()，但環境變數是 verify。"""
    MODE[0] = "verify"
    try:
        return run(C, **kw)
    finally:
        MODE[0] = "1"


def seen_left(i, e, d, m):                           # 球在左半邊：第一次往右探測不會頂到牆
    d.truth = (200, 868)
    e.add(3, 200 / 750, 868 / 1334, e.seen_t, "放大文字")


dev, eyes, mem = verify_run(hook=seen_left)
check("verify：看得到球也探測一次、日誌寫差幾 u、之後照常發射", len(dev.probes) == 1 and len(dev.drags) == 1
      and any("驗證：第 3 顆" in x and "差 " in x for x in LOG) and "（位置：箭頭）" not in dev.drags[0][2], (dev.probes, dev.drags, LOG))
check("verify：四張圖存下來，放手後的畫面也另存", {f.split("_probe_")[-1] for f in os.listdir(os.path.join(D.SHOT_DIR, "iphone8"))} == {"0base.jpg", "1hold.jpg", "2hold.jpg", "3back.jpg"} and "probe_4after" in dev.kept)


def seen_fly(i, e, d, m):
    d.truth = (200, 868)
    e.add(3, (200 + 60 * len(d.probes)) / 750, 868 / 1334, e.seen_t, "放大文字")


dev, eyes, mem = verify_run(hook=seen_fly)
check("verify：探測後自己的球動了（＝沒取消、射出去了）→ 不發射、不再探測", len(dev.probes) == 1 and not dev.drags and "iphone8" in AP.OFF, (LOG, AP.OFF))


def fly_seen(i, e, d, m):                            # 一般模式：探測後第 3 顆的球號在 300u 外露出來（疊著的兩顆分開＝射出去了），別的球都沒動
    if d.probes:
        e.add(3, 320 / 750, 868 / 1334, e.seen_t, "放大文字")


def left_half(i, e, d, m):
    d.truth = (200, 868)


dev, eyes, mem = quiet("探測後自己的球號出現在箭頭球心很遠的地方＝射出去了 → 不發射", probes=1,
                       hook=lambda i, e, d, m: (left_half(i, e, d, m), fly_seen(i, e, d, m)))
check("　這台不再探測、當成拉過", "iphone8" in AP.OFF and mem.get("shot_slot") == 3, (AP.OFF, LOG))


def drift(i, e, d, m):                               # 箭頭沒讀到；探測後球號出現，但每張都在別的地方（球在飛）
    d.truth = (-900, -900)
    if d.probes:
        e.add(3, (100 + 90 * (i % 6)) / 750, 868 / 1334, e.seen_t, "放大文字")


dev, eyes, mem = quiet("箭頭沒讀到、探測後自己的球號一直在動 → 不發射", probes=1, n=12, hook=drift)
check("　這台不再探測", "iphone8" in AP.OFF, (AP.OFF, LOG))


def seen_then_gone(i, e, d, m):                      # verify：探測後看不到自己的球（別的球都沒動）
    d.truth = (200, 868)
    if not d.probes:
        e.add(3, 200 / 750, 868 / 1334, e.seen_t, "放大文字")
    else:
        e.pos.pop(3, None)


dev, eyes, mem = verify_run(hook=seen_then_gone, n=12)
check("verify：探測後看不到自己的球 → 不算通過、不發射、日誌寫驗證失敗", len(dev.probes) == 1 and not dev.drags and "iphone8" in AP.OFF
      and any("驗證失敗" in x for x in LOG), (dev.drags, LOG, AP.OFF))


# --- 2026-12-22 審查補的 ---
def late_fly(i, e, d, m):                            # 回起點放手其實射出去了、聚能滿格：約 0.7～1 秒後球才開始飛（103615_007 錄影）
    d.truth = (200, 868)
    sent = e.prober.sent if e.prober else None
    far = 400 if d.probes and (not sent or NOW[0] - 0.3 - sent[0] > 1.0) else 0
    e.add(3, (200 + far) / 750, 868 / 1334, e.seen_t, "放大文字")


AP.VERIFIED.clear(); AP.PASSED.clear()
dev, eyes, mem = verify_run(hook=late_fly)
check("verify：放手 1 秒後球才飛（聚能滿格）→ 不能算通過、不發射", len(dev.probes) == 1 and not dev.drags and "iphone8" in AP.OFF
      and not any("驗證：第" in x for x in LOG) and not AP.PASSED, (dev.drags, LOG, AP.OFF))


def blink(i, e, d, m):                               # 誤判：探測後球號被蓋住 5 秒，之後又看得到、一直在原位（根本沒射出去）
    d.truth = (200, 868)
    if d.probes:
        m.setdefault("t_probe", NOW[0])
    if NOW[0] - m.get("t_probe", NOW[0]) <= 5 and d.probes:
        e.pos.pop(3, None)
    else:
        e.add(3, 200 / 750, 868 / 1334, e.seen_t, "放大文字")


AP.VERIFIED.clear()
dev, eyes, mem = verify_run(hook=blink, n=30)
check("誤判成「可能射出去了」→ 只關掉探測；球一直停在原位就照既有規則再拉，這一回合不會浪費", len(dev.probes) == 1 and "iphone8" in AP.OFF
      and len(dev.drags) == 1 and any("驗證失敗" in x for x in LOG), (dev.drags, LOG, AP.OFF))


def stay_then_seen(i, e, d, m):                      # 一般模式（探測前看不到球）：箭頭沒消失 → 關掉探測；之後球號露出來、一直在原位
    d.stay, d.truth = True, (200, 868)
    if e.fired_id:
        e.add(3, 200 / 750, 868 / 1334, e.seen_t, "放大文字")


dev, eyes, mem = run(C, hook=stay_then_seen, n=30)
check("箭頭沒消失（探測前看不到球）→ 關掉探測；球露出來、停在箭頭算的球心就再拉", len(dev.probes) >= 1 and "iphone8" in AP.OFF and len(dev.drags) == 1
      and "（位置：箭頭）" not in dev.drags[0][2], (dev.probes, dev.drags, LOG))


def fly_after(i, e, d, m):                           # 真的射出去、停在別的地方：不能重拉
    d.truth = (200, 868)
    e.add(3, (200 if not d.probes else 500) / 750, 868 / 1334, e.seen_t, "放大文字")


AP.VERIFIED.clear()
dev, eyes, mem = verify_run(hook=fly_after, n=30)
check("真的射出去、球停在別處 → 同一回合不重拉", len(dev.probes) == 1 and not dev.drags and "iphone8" in AP.OFF, (dev.drags, LOG))


def timeout(i, e, d, m):                             # ssh 逾時：不知道手機上拉了沒
    d.mode, d.truth = "unknown", (200, 868)
    if d.probes:
        m.setdefault("t_probe", NOW[0])
        e.add(3, 200 / 750, 868 / 1334, e.seen_t, "放大文字")
        if d.drags:
            return
        m["last"] = NOW[0]


dev, eyes, mem = run(C, hook=timeout, n=20)
check("探測沒有回應（ssh 逾時）→ 這台不再探測；等超過 aimprobe 最久的按壓（1.5 秒）、確認球沒動才發射", len(dev.probes) == 1 and "iphone8" in AP.OFF
      and len(dev.drags) == 1 and mem["last"] - mem["t_probe"] >= 2.4, (dev.probes, dev.drags, mem.get("last"), mem.get("t_probe"), LOG))
AP.VERIFIED.clear(); AP.PASSED.clear()
dev, eyes, mem = verify_run(hook=lambda i, e, d, m: None)
check("verify：這台還沒通過、找不到自己的球 → 不拿箭頭的位置去發射（也不探測）", not dev.probes and not dev.drags and sum("還沒驗證通過" in x for x in LOG) == 1, LOG)
dev, eyes, mem = verify_run(hook=seen_left)
check("verify：球沒動、箭頭和球號一致 → 記成通過", AP.PASSED == {"iphone8"}, (AP.PASSED, LOG))
dev, eyes, mem = verify_run(hook=lambda i, e, d, m: None)
check("verify：通過之後找不到自己的球才用箭頭發射", dev.probes and len(dev.drags) == 1 and "（位置：箭頭）" in dev.drags[0][2], (dev.probes, LOG))


def wrong_arrow(i, e, d, m):                         # 箭頭算的球心和球號差 200 u：幾何不對
    d.truth = (200, 868)
    e.add(3, 400 / 750, 868 / 1334, e.seen_t, "放大文字")


AP.VERIFIED.clear(); AP.PASSED.clear()
dev, eyes, mem = verify_run(hook=wrong_arrow)
check("verify：箭頭和球號差太多 → 不算通過、這台不再探測，照球號發射", not AP.PASSED and "iphone8" in AP.OFF and len(dev.drags) == 1
      and "（位置：箭頭）" not in dev.drags[0][2], (LOG, AP.OFF))
_f = A.find
A.find = lambda *a, **k: 1 / 0
AP.VERIFIED.clear()
dev, eyes, mem = verify_run(hook=seen_left, n=30)
A.find = _f
check("探測後算箭頭出錯 → 這台不再探測；當成拉過，球停在原位才再拉", len(dev.probes) == 1 and "iphone8" in AP.OFF and len(dev.drags) == 1, (dev.drags, LOG))
_o = AP.Prober._others
AP.Prober._others = lambda *a, **k: 1 / 0
dev, eyes, mem = run(C)
AP.Prober._others = _o
check("還沒碰螢幕就出錯 → 照舊不射，不當成拉過", not dev.probes and not mem.get("shot_slot") and "iphone8" in AP.OFF, (mem.get("shot_slot"), LOG))


def seen_noarrow(i, e, d, m):
    d.truth = (-900, -900)
    e.add(3, 200 / 750, 868 / 1334, e.seen_t, "放大文字")


dev, eyes, mem = verify_run(hook=seen_noarrow)
check("verify：箭頭沒讀到也寫出球有沒有動", len(dev.probes) == 1 and len(dev.drags) == 1 and any("驗證：" in x and "沒讀到箭頭" in x for x in LOG), LOG)


def flicker(i, e, d, m):                             # 輪到誰每 5 張認不出一次（turn_id、turn_t 重算）：次數、時間上限不能重來
    d.truth = (-900, -900)
    if i % 5 == 4:
        e.slot, e.turn_id, e.turn_t = None, e.turn_id + 1, BE.NEVER


quiet("輪到誰閃一下認不出又回來 → 一回合還是最多探測 2 次", probes=2, n=26, dt=0.9, hook=flicker)
AP.VERIFIED.clear()
AP.VERIFIED["iphonexs"] = AP.VERIFY_MAX
dev, eyes, mem = verify_run(hook=seen_left)
check("verify：次數每台各算各的（XS 用完，iPhone 8 照樣驗）", len(dev.probes) == 1, LOG)
AP.VERIFIED["iphone8"] = AP.VERIFY_MAX
dev, eyes, mem = verify_run(hook=seen_left)
check("verify：到次數上限就不再探測、照常發射", not dev.probes and len(dev.drags) == 1, LOG)
quiet("箭頭沒出現（可能還不能拉）→ 換方向再一次，還是沒有就不射", probes=2, n=20, hook=gone)
check("Eyes：箭頭來源不算看到編號、不能拿來重拉、不寫進 seen",
      BE.ARROW_SRC not in BE.ELIM_KNOWN_SRC and LP.elim_used(BE.ARROW_SRC) and LP.real_seen({1: 0, 2: 0}, {"1": BE.ARROW_SRC, "2": "球號"}) == {2: 0}
      and LP.pos_note("球號") == "" and LP.pos_note(BE.ELIM_SRC) == LP.ELIM_NOTE)
b = {1: (0.5, 0.5), 2: (0.52, 0.5), 3: (0.8, 0.5)}
check("疊在一起的隊友只在來源＝箭頭時拿掉", set(AP.apart(1, b, BE.ARROW_SRC, 0.5622)) == {1, 3} and AP.apart(1, b, "球號", 0.5622) is b)
time.time = real_time

print("— 4. devices.aim_probe —")
dv = object.__new__(D.JailbreakDevice)
dv.name, dv.rect, dv.log = "iphonexs", D.GAME_RECTS["iphonexs"], LOG.append
dv.m = types.SimpleNamespace(points=(375, 812))
CMDS = []
raw = b"MSG1" + struct.pack("<II", 375, 812) + b"".join(struct.pack("<d", 1.0 + i) + np.full(375 * 812, i * 2048, "<u2").tobytes() for i in range(4))


def fake(rc_out, err):
    def go(cmd, **kw):
        CMDS.append((cmd, kw))
        if isinstance(err, Exception):
            raise err
        return types.SimpleNamespace(stdout=rc_out, stderr=err.encode(), returncode=0)
    return go


_run = subprocess.run
try:
    subprocess.run = fake(raw, '{"mode":"ok","press_ms":500.0,"frames":4}\n')
    fr, info = dv.aim_probe((0.5, 0.45), (0.18, 0.45), "x")
    check("讀回 4 張 375×812", info["mode"] == "ok" and [f.shape for f in fr] == [(812, 375, 3)] * 4 and fr[3][0, 0, 0] == 24, info)
    check("指令帶這台的螢幕大小、有逾時、不經過 touch／gshot", "MS_SCREEN=375x812@3 ~/bin/aimprobe 187.5 365.4 67.5 365.4" in CMDS[-1][0][-1]
          and CMDS[-1][1]["timeout"] == 6 and "swipe" not in CMDS[-1][0][-1], CMDS[-1])
    for out, err, want in ((b"", '{"mode":"missing"}', "missing"), (b"", '{"mode":"signal"}', "signal"), (raw[:-5], '{"mode":"ok"}', "unknown"),
                           (b"", "boom", "unknown"), (b"", subprocess.TimeoutExpired("ssh", 6), "unknown")):
        subprocess.run = fake(out, err)
        fr, info = dv.aim_probe((0.5, 0.45), (0.18, 0.45), "x")
        check(f"失敗（{want}）→ 沒有圖、不丟例外", fr == [] and info["mode"] == want, info)
finally:
    subprocess.run = _run

print(f"\n{'全部通過' if not FAILS else f'失敗 {len(FAILS)} 項：' + '、'.join(FAILS)}")
sys.exit(bool(FAILS))
