"""iPad／主手機「拉弓看箭頭」：錄影＋一次多點拖曳（ms/battle/aim_film.py、devices.IphoneUseDevice.aim_probe、ms/core/film_guard.py，2026-12-22）。
離線、不碰手機、不連 iphone-use。

1. 挑圖：實機錄影的按下前／按住（tools/fixtures/aim_arrow_1222）排成一次探測，搬到 iPad 橫放／直放／沒轉正、主手機版面，重壓成 28 fps、
   1.5 Mbps 的 H.264，再走 open_strip → pick → arrow.find。大量的量測在 tools/eval_aim_film.py。BOSS 會動的那次在 tools/fixtures/aim_film_1223。
2. 裝置：假的 iphone-use（會吐真的 mp4）：送出的手勢、座標、每一種失敗都有停錄影、什麼時候算沒碰螢幕。
3. 保險程式：腳本被 kill -9 也會停錄影（真的開子程序，對假的 mcp）。
4. 開關：預設關、只設 MS_AIM_PROBE 不會打開 iPad／主手機、關著時一個呼叫都不多。5. Prober 接得上。"""
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tools")]
os.environ.setdefault("MS_SHOTS_DIR", tempfile.mkdtemp(prefix="ms_shots_"))
os.environ.setdefault("MS_LOCK_DIR", tempfile.mkdtemp(prefix="ms_lock_"))
for _k in ("MS_AIM_PROBE", "MS_AIM_PROBE_DEV", "MS_KEEP_IPAD"):
    os.environ.pop(_k, None)

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

import eval_aim_film as EV  # noqa: E402
from ms.battle import aim_film as F  # noqa: E402
from ms.battle import aim_probe as AP  # noqa: E402
from ms.battle import arrow as A  # noqa: E402
from ms.battle.loop import pull_deg  # noqa: E402
from ms.core import devices as D  # noqa: E402
from ms.core import film_guard as G  # noqa: E402

TMP = tempfile.mkdtemp(prefix="ms_film_")
D.SHOT_DIR = os.path.join(TMP, "shots")
FX = os.path.join(ROOT, "tools", "fixtures", "aim_arrow_1222")
META = {m["id"]: m for m in json.load(open(os.path.join(FX, "index.json"), encoding="utf-8"))}
FAILS = []


def check(name, ok, info=""):
    print(("✅ " if ok else "❌ ") + name + ("" if ok else f"：{str(info)[:600]}"))
    if not ok:
        FAILS.append(name)


img = lambda n: np.asarray(Image.open(os.path.join(FX, n + ".jpg")).convert("RGB"))


def film(i, lay, lead=13, hold=20, tail=10, arrow=True, back=True, again=False):
    """一次探測的影片（張數照 28 fps）。回 (路徑, 探測前的遊戲直條, p1, p2, 球心)。"""
    m, dst = META[i], EV.LAYOUT[lay][0]
    b, h1, h2 = (EV.relayout(img(i + s), m["dev"], dst) for s in ("_base", "_hold1", "_hold2"))
    mid = [h1, h1, h2, h2] * 40 if arrow else [b] * 160
    fr = [b] * lead + mid[:hold] + ([b] * tail if back else []) + ([h1] * 5 if again else [])
    path = os.path.join(TMP, f"{i}_{lay}_{len(os.listdir(TMP))}.mp4")
    EV.encode(fr, lay, path)
    P, S = D.PROFILES[dst], D.PROFILES[m["dev"]]
    p1, p2 = pull_deg(m["deg"], P["aspect"])
    H, h = b.shape[0], img(i + "_base").shape[0]
    k = A.pull_vec(*pull_deg(m["deg"], S["aspect"]), 375, h)[1] / A.pull_vec(p1, p2, 375, H)[1]      # 拉的距離照錄影的那台
    p2 = tuple(p1[j] + (p2[j] - p1[j]) * k for j in (0, 1))
    return path, b, p1, p2, (m["ball"][0], (m["ball"][1] * h + P["field"][2] * H - S["field"][2] * h) / H)


def read(lay, path, ref, p1, p2, call_s=0):
    dst = EV.LAYOUT[lay][0]
    f, t, how = F.open_strip(path, ref, D.film_views(dst))
    four, say = F.pick(f, t, p1, p2, D.PROFILES[dst]["field"], D.FILM["hold_ms"] / 1000, D.film_most(call_s))
    return (A.find(four[0], four[1:3], four[3], p1, p2, D.PROFILES[dst]["field"]) if four else (None, "capture")) + (say, how)


print("— 1. 挑圖（實機畫面重壓成影片）—")
for lay in EV.LAYOUT:
    for i in ("134538_010", "103615_005"):
        path, ref, p1, p2, ball = film(i, lay)
        got, why, say, how = read(lay, path, ref, p1, p2)
        H = ref.shape[0]
        e = np.hypot((got["x"] - ball[0]) * 750, (got["y"] - ball[1]) * 2 * H) if got else None
        check(f"{lay} {i}：球心誤差 ≤15 u" + (f"（{e:.1f}；{how}）" if got else ""), got is not None and e <= 15, (e, why, say, how))
LAY, I = "ipad橫放", "134538_010"
path, ref, p1, p2, _ = film(I, LAY, arrow=False)
check("沒有箭頭 → 不用", read(LAY, path, ref, p1, p2)[:2][0] is None and "沒看到箭頭" in read(LAY, path, ref, p1, p2)[1])
path, ref, p1, p2, _ = film(I, LAY, hold=40, back=False)
check("手指早該回起點了、箭頭還在 → STAYED（當成可能射出去）", read(LAY, path, ref, p1, p2)[1] == A.STAYED, read(LAY, path, ref, p1, p2))
path, ref, p1, p2, _ = film(I, LAY, hold=20, back=False)
check("影片在回起點之前就斷了 → 不能判斷（不是 STAYED）", read(LAY, path, ref, p1, p2)[1] == "capture", read(LAY, path, ref, p1, p2))
path, ref, p1, p2, _ = film(I, LAY, tail=5, again=True)
check("箭頭消失後又出現 → 不用", read(LAY, path, ref, p1, p2)[1] == "capture", read(LAY, path, ref, p1, p2))
path, ref, p1, p2, _ = film(I, LAY, hold=9)
check("箭頭只出現 0.3 秒（沒有停住那麼久）→ 不用", read(LAY, path, ref, p1, p2)[1] == "capture", read(LAY, path, ref, p1, p2))
path, ref, p1, p2, _ = film(I, "ipad橫放沒轉正")
for _d in (90, -90):
    _p = os.path.join(TMP, f"tag{_d}.mp4")
    subprocess.run([F.tool("ffmpeg"), "-v", "error", "-y", "-display_rotation", str(_d), "-i", path, "-c", "copy", _p], check=True)
    _r = read("ipad橫放沒轉正", _p, ref, p1, p2)
    check(f"影片帶旋轉標記（{_d} 度）也讀得到", _r[0] is not None, _r)
path, ref, p1, p2, _ = film(I, LAY, lead=1)
check("沒錄到按下前 → 不用", read(LAY, path, ref, p1, p2)[0] is None, read(LAY, path, ref, p1, p2))

# 2026-12-23 03:07 iPad 實戰：第 1 顆和第 3 顆完全疊在一起，箭形裡有會動的 BOSS。四張是當時存下來的真圖（影片已刪；戰場以下塗黑），2hold、3back 其實箭頭已經消失。
# 下面用它們重排成影片（BOSS 的姿勢都是真的，先後是排的）；「合成」＝按住時箭頭後面的 BOSS 也在動（箭頭顏色取自 1hold、不透明度 0.6）
B0, HOLD, B2, B3 = (np.asarray(Image.open(os.path.join(ROOT, "tools", "fixtures", "aim_film_1223", q + ".jpg")).convert("RGB")) for q in ("0base", "1hold", "2hold", "3back"))
BALL3, P_IPAD = (341.7, 135.5), D.PROFILES["ipad"]                  # 第 3 顆的球心：同一回合 5 張截圖的球號（view.find_labels，寬 375 的點）
B1, B2_ = pull_deg(180, P_IPAD["aspect"])                           # 往右拉、箭頭朝左
_yy, _xx = np.mgrid[:B0.shape[0], :375]
_deg, _L = A.pull_vec(B1, B2_, 375, B0.shape[0])
IN = np.abs(_yy - BALL3[1])[..., None] <= np.vectorize(lambda s: A.halfwidth(s, _L))(BALL3[0] - _xx)[..., None]
RED = np.median((HOLD - 0.4 * B0)[IN[..., 0]] / 0.6, 0)


def moving(hold, tail, real=False):
    """按下前 13 張 → 箭頭 hold 張 → 箭頭消失後 tail 張（BOSS 換到別的姿勢約 0.9 秒才回來）。"""
    mix = lambda a, b, r: (1 - r) * a + r * b
    bg = [mix(B0, B2, i / 26) for i in range(13)] + [mix(B2, B3, abs(i % 16 - 8) / 8) for i in range(hold)]
    bg += [mix(B3, B2, (i % 4) / 12) if i < 26 else B0 for i in range(tail)]
    bg = [b.astype("u1") for b in bg]
    arrow = lambda b: HOLD if real else np.where(IN, 0.4 * b + 0.6 * RED, b).clip(0, 255).astype("u1")
    path = os.path.join(TMP, f"boss_{len(os.listdir(TMP))}.mp4")
    EV.encode([arrow(b) if 13 <= i < 13 + hold else b for i, b in enumerate(bg)], "ipad橫放", path)
    return path


for name, real in (("真圖", True), ("合成", False)):
    path = moving(22, 38, real)
    for call_s in (0, 2.6):                                         # 當時兩種結果：時間太長；放寬後挑到沒有箭頭的那張（分數不到 1000）
        got, why, say, how = read("ipad橫放", path, B0, B1, B2_, call_s)
        e = np.hypot(got["x"] * 375 - BALL3[0], got["y"] * B0.shape[0] - BALL3[1]) * 2 if got else None
        check(f"箭頭後面的 BOSS 一直在動（{name}、上限 {D.film_most(call_s):.2f} 秒）：讀得到，球心離第 3 顆 ≤30 u" + (f"（{e:.1f}）" if got else ""), got is not None and e <= 30, (e, why, say))
_r = read("ipad橫放", moving(45, 20), B0, B1, B2_)
check("BOSS 在動、箭頭真的拉住太久才消失 → 照樣不用（時間太長）", _r[1] == "capture" and "太長" in _r[2], _r)
_r = read("ipad橫放", moving(45, 0), B0, B1, B2_)
check("BOSS 在動、箭頭到最後都沒消失 → STAYED", _r[1] == A.STAYED, _r)
_r = read("ipad橫放", moving(0, 60), B0, B1, B2_)
check("只有 BOSS 在動、沒有箭頭 → 不用", _r[0] is None and _r[1] != A.STAYED, _r)


def two(frames, x):
    """同一顆連續探測兩次（之前回合看過的位置 x），每次都拿到 frames；回兩次箭頭朝哪邊。"""
    went = []
    d = types.SimpleNamespace(name="ipad", profile=P_IPAD, aspect=lambda: P_IPAD["aspect"], keep=lambda *a: None,
                              aim_probe=lambda p1, p2, why: (went.append("右" if p2[0] < p1[0] else "左"), (frames, {"mode": "ok"}))[1])
    pr = AP.Prober()
    pr._keep = lambda *a: None
    for _ in range(2):
        pr._probe(d, types.SimpleNamespace(pos={1: (x, 0.2, 0, "球號", 1)}, dev="ipad"), 1, {}, None, lambda m: None)
    return "".join(went)


BAD = [B0, HOLD, B2, B3]                                            # 當時挑錯的四張：沒有結果，但第一張看得出箭頭在右牆邊
check("球靠右牆、第一次朝左沒結果 → 第二次還是朝左（朝右箭尖一定頂到牆）", two(BAD, 0.91) == "左左", two(BAD, 0.91))
check("完全沒看到箭頭 → 照舊換邊", two([B0] * 4, 0.91) == "左右" and two([B0] * 4, 0.3) == "右左", (two([B0] * 4, 0.91), two([B0] * 4, 0.3)))


def refuse(name, fn):
    try:
        r = fn()
    except ValueError as e:
        check(name, True)
        return str(e)
    check(name, False, r[2:])


path, ref, p1, p2, _ = film(I, LAY)
refuse("影片和探測前的截圖不是同一個畫面 → 不用", lambda: F.open_strip(path, EV.relayout(img("103615_005_base"), "iphone8", "ipad"), D.film_views("ipad")))
refuse("影片比例不對（有黑邊）→ 不用", lambda: F.open_strip(path, ref, D.film_views("main16pm")))
refuse("上下顛倒的截圖對不起來時不會硬選", lambda: F.open_strip(path, np.full_like(ref, 90), D.film_views("ipad")))
_n = np.kron(np.random.default_rng(3).normal(0, 1, (ref.shape[0] // 25 + 1, 15, 1)), np.ones((25, 25, 1)))[:ref.shape[0]] * 75
_far = np.clip(ref + _n, 0, 255).astype("u1")
_msg = refuse("只有一個方向比較像、但不夠像 → 不用", lambda: F.open_strip(path, _far, D.film_views("ipad"))) or ""
_v = sorted((float(x) for x in re.findall(r"度 (-?[\d.]+)", _msg)), reverse=True)
check("　（這一題真的只靠相似度下限擋：第一名領先夠多）", len(_v) > 1 and _v[0] < F.NCC_MIN and _v[0] - _v[1] >= F.NCC_GAP, _msg)
bad = os.path.join(TMP, "bad.mp4")
open(bad, "wb").write(b"x" * 100)
refuse("影片檔壞掉 → ValueError", lambda: F.open_strip(bad, ref, D.film_views("ipad")))

print("— 2. 裝置（假的 iphone-use）—")


class Client:
    """假的 iphone-use 客戶端：照順序記每個呼叫；stop 吐一份真的 mp4。"""
    mcp_path, owner, stale, phone = "/nonexistent", "test", False, "ipad"

    def __init__(self, mp4, **bad):
        self.mp4, self.bad, self.calls, self.on, self.polls = mp4, bad, [], False, 0
        self.app = D.GAME_APP
        self.hook = None

    def status(self):
        self.calls.append("status")
        return {"drivable": not self.bad.get("released"), "released": bool(self.bad.get("released"))}

    def call_tool(self, name, arg=None):
        if name == "phone_elements":
            return f'#0 [Application] "{self.app}" x=0'
        self.calls.append((name, (arg or {}).get("action")))
        assert name == "phone_record", name
        act = arg["action"]
        if act == "start":
            LAG[0] += self.bad.get("start_s", 0)
            if isinstance(self.bad.get("start"), Exception):
                raise self.bad["start"]
            if "start" in self.bad:
                return self.bad["start"]
            self.on = True
            return '{"ok":true,"summary":"recording %s · 0.0 s · 0 frames · 0 bytes"}' % self.mp4      # iPad 2026-12-23 的原文
        if act == "status":
            if not self.on:
                return self.bad.get("before", '{"ok":true,"recording":null,"summary":"not recording"}')
            self.polls += 1
            if self.hook:
                self.hook(self)
            return '{"ok":true,"summary":"recording %s · 0.1 s · %d frames · 9 bytes"}' % (self.mp4, 0 if self.bad.get("noframes") else self.polls * 2)
        if self.bad.get("stop"):
            raise RuntimeError("stop broke")
        was, self.on = self.on, False
        if not was:
            return self.bad.get("ended", "nothing was recording")
        self.out = os.path.join(TMP, "rec", os.path.basename(self.mp4))
        os.makedirs(os.path.dirname(self.out), exist_ok=True)
        shutil.copy(self.mp4, self.out)
        return '{"ok":true,"summary":"saved recording %s · 1.8 s · 50 frames · 1 bytes · 1194x834"}' % self.out

    def run_steps(self, steps, observe=False):
        self.calls.append(("run_steps", steps, observe))
        assert self.on, "沒有在錄影就拉了"
        r = self.bad.get("drag", "ok")
        LAG[0] += self.bad.get("call_s", 1.4)                    # 同步呼叫：做完才回來（實機一次拖曳＝按壓＋約 0.25 秒）
        self.up = clock()
        if isinstance(r, BaseException):
            raise r
        return r

    def close(self, release=True):
        self.calls.append(("close", release))


class Guard:
    """假的保險程式：記有沒有收到 done。"""
    def __init__(self):
        self.got, self.closed = b"", False
        self.stdin = types.SimpleNamespace(write=lambda b: setattr(self, "got", self.got + b), close=lambda: setattr(self, "closed", True))

    def wait(self, timeout=None):
        return 0


SLEPT, LAG = [], [0.0]                                    # LAG：假的 iphone-use 花掉的時間
clock = lambda: time.time() + LAG[0]
D.time = types.SimpleNamespace(time=clock, sleep=lambda s: SLEPT.append(s), strftime=time.strftime, localtime=time.localtime)


def dev(lay="ipad橫放", i=I, name=None, **bad):
    path, ref, p1, p2, ball = film(i, lay)
    name = name or EV.LAYOUT[lay][0]
    d = object.__new__(D.IphoneUseDevice)
    d.logs = []
    D.Device.__init__(d, name, d.logs.append)
    d.guard_app, d.lock, d.c = name == "ipad", threading.Lock(), Client(path, **bad)
    d._portrait = "直放" in lay
    d.guards = []
    d._film_guard = lambda since: (d.guards.append(Guard()), d.guards[-1])[1]
    x0, y0, x1, y1 = D.PROFILES[name]["rect"]                          # 探測前的截圖：橫放規格（_upright 之後的樣子）
    W, H = (1200, 838) if name == "ipad" else (552, 1200)
    im = Image.new("RGB", (W, H))
    a, b = round(x0 * W), round(y0 * H)
    im.paste(Image.fromarray(ref).resize((round(x1 * W) - a, round(y1 * H) - b)), (a, b))
    d.last_png = os.path.join(TMP, "now.png")
    im.save(d.last_png)
    return d, p1, p2, ball


acts = lambda d: [c[1] if c[0] == "phone_record" else c[0] for c in d.c.calls if c != "status"]
drags = lambda d: [c for c in d.c.calls if c[0] == "run_steps"]
for lay in ("ipad橫放", "ipad直放", "main16pm"):
    d, p1, p2, ball = dev(lay)
    fr, info = d.aim_probe(p1, p2, "測試")
    got, why = A.find(fr[0], fr[1:-1], fr[-1], p1, p2, d.profile["field"]) if fr else (None, info)
    check(f"{lay}：錄影 → 拉 → 停，拿到四張、球心對", info["mode"] == "ok" and len(fr) == 4 and got is not None and abs(got["x"] - ball[0]) < 0.02
          and abs(got["y"] - ball[1]) < 0.02, (info, why, d.logs))
    check(f"{lay}：up_t 是拖曳回來那一刻，不是挑完圖", abs(info.get("up_t", 0) - d.c.up) < 0.3, (info, d.c.up))
    (_, steps, obs), = drags(d)
    pts, rect = steps[0]["points"], EV.LAYOUT[lay][2]
    at = lambda g: (round(rect[0] + g[0] * (rect[2] - rect[0]), 4), round(rect[1] + g[1] * (rect[3] - rect[1]), 4))
    check(f"{lay}：一次呼叫、一段手勢：起點 → 終點停 {D.FILM['hold_ms']}ms → **回到起點**停住才放手，座標照螢幕方向",
          len(steps) == 1 and obs is False and [(p["x"], p["y"]) for p in pts] == [at(p1), at(p2), at(p1)]
          and [p.get("dwell_ms", 0) for p in pts] == [0, D.FILM["hold_ms"], D.FILM["back_ms"]], steps)
    a = acts(d)
    check(f"{lay}：順序 先看有沒有人在錄 → start → 有畫面 → 拉 → stop，只錄一次、停一次", a[:2] == ["status", "start"] and a[-1] == "stop" and a.count("start") == a.count("stop") == 1
          and a.index("run_steps") == len(a) - 2, a)
    check(f"{lay}：保險程式收到 done、錄影檔刪掉（日常用機不留錄影）", d.guards[0].got == b"done\n" and d.guards[0].closed and not os.path.exists(d.c.out), d.c.out)
check("按下前至少再錄 0.45 秒、放手後再錄 0.25 秒", D.FILM_LEAD_S in SLEPT and D.FILM_TAIL_S in SLEPT)
F_ = D.FILM
check("拖曳的回應寫進日誌", any("拖曳回應" in x for x in d.logs), d.logs)
check("箭頭最多出現多久：照排的手勢 1.27 秒；手機端比較慢時跟著放寬", abs(D.film_most(1.4) - 1.27) < 1e-6 and abs(D.film_most(2.0) - 1.8) < 1e-6)
press = F_["press_ms"] + 2 * F_["move_ms"] + F_["hold_ms"] + F_["back_ms"]
check(f"整段按壓 {press} ms：短於「沒有回應」時多等的時間（CONFIRM_S＋1 秒）、符合 iphone-use 上限（每段 ≥80 ms、總長 ≤10 秒）",
      press <= 1500 and F_["move_ms"] >= 80)

os.environ["MS_AIM_PROBE"], os.environ["MS_AIM_PROBE_DEV"] = "verify", "ipad"
d, p1, p2, _ = dev()
fr, info = d.aim_probe(p1, p2, "")
kept = [f for f in os.listdir(os.path.join(D.SHOT_DIR, "ipad")) if f.endswith("_probe.mp4")]
check("verify：錄影檔留到 .debug_captures/bond/ipad/*_probe.mp4", info["mode"] == "ok" and len(kept) == 1 and not os.path.exists(d.c.out), kept)
for k in ("MS_AIM_PROBE", "MS_AIM_PROBE_DEV"):
    os.environ.pop(k)


d, p1, p2, _ = dev()
n0 = len([f for f in os.listdir(os.path.join(D.SHOT_DIR, "ipad")) if f.endswith("_probe.mp4")])
fr, info = d.aim_probe(p1, p2, "")
check("平常（沒設 MS_AIM_PROBE）讀到箭頭：錄影檔刪掉、不留", info["mode"] == "ok" and not os.path.exists(d.c.out)
      and len([f for f in os.listdir(os.path.join(D.SHOT_DIR, "ipad")) if f.endswith("_probe.mp4")]) == n0, info)

films = lambda: [f for x in ("ipad", "main16pm") if os.path.isdir(os.path.join(D.SHOT_DIR, x)) for f in os.listdir(os.path.join(D.SHOT_DIR, x)) if f.endswith("_probe.mp4")]


def fail(name, mode, pulled, stops=1, prep=None, lay="ipad橫放", **bad):
    d, p1, p2, _ = dev(lay, **bad)
    n = len(films())
    if prep:
        prep(d)
    fr, info = d.aim_probe(p1, p2, "")
    a = acts(d)
    check(f"{name} → {mode}、{'有' if pulled else '沒'}送拖曳、錄影停掉", fr == [] and info["mode"] == mode and len(drags(d)) == pulled
          and a.count("stop") == stops and not d.c.on, (info, a, d.logs))
    out = getattr(d.c, "out", "")
    if out and mode in ("skip", "nodown", "missing"):
        check("　沒拉成：錄影檔刪掉、也沒有留到 .debug_captures（可能錄到別的 App）", not os.path.exists(out) and len(films()) == n, (out, films()))
    return d, info


fail("開始錄影失敗（503）", "nodown", 0, start="record failed: 503 video_unavailable")
fail("回傳看不懂", "nodown", 0, start="hello")
d, _ = fail("已經有別人的錄影在跑：不停它", "nodown", 0, stops=0, start='record failed: 409 {"error":"already_recording"}')
check("　沒有請保險程式去停別人的", d.guards[0].got == b"done\n")
d, _ = fail("同上，但 iphone-use 用丟例外的方式回報", "nodown", 0, stops=0, start=RuntimeError("MCP tool error (phone_record): 409 already_recording"))
check("　沒有請保險程式去停別人的", d.guards[0].got == b"done\n")
d, _ = fail("開始前就看到別人在錄：連開始都不送、不開保險程式", "nodown", 0, stops=0, before='recording {"path":"/x/a.mp4","frames":90}')
check("　只看過一次狀態", acts(d) == ["status"] and not d.guards, acts(d))
fail("開始錄影時被別的工作階段佔用：不去停", "nodown", 0, stops=0, start='{"error":"phone_owned"}')
_old = os.path.join(TMP, "someone.mp4")
open(_old, "wb").write(b"x")
os.utime(_old, (1000, 1000))                                       # macOS：mtime 早於建立時間時，建立時間跟著往前
for _s in ("record failed: 503 video_unavailable", RuntimeError("timed out")):
    _n = len(films())
    fail(f"開始失敗（{type(_s).__name__}），停的時候拿到別人已經自己停掉的錄影", "nodown" if isinstance(_s, str) else "skip", 0, start=_s, ended={"path": _old, "ended": "10 minutes"})
    check("　別人的檔不搬、不刪", os.path.exists(_old) and len(films()) == _n)
fail("開始錄影的結果不明（逾時）：停掉", "skip", 0, start=RuntimeError("timed out"))
fail("開始錄影花了 60 秒（iphone-use 自己重連）：可能已經換人，不拉", "skip", 0, start_s=60)
_t = [0.0]
D.time.time = lambda: _t.__setitem__(0, _t[0] + 0.3) or _t[0]
fail("一直沒有畫面進來", "nodown", 0, noframes=True)
D.time.time = clock
fail("not_sent", "skip", 1, drag="outcome=not_sent retry_safe=true")
fail("被別的工作階段佔用", "nodown", 1, drag='{"error":"phone_owned"}')
fail("拉的時候斷線：可能碰過螢幕", "unknown", 1, drag=RuntimeError("iphone-use-mcp process terminated unexpectedly"))
fail("結果不明", "unknown", 1, drag='{"ok":false,"outcome":"unknown","retry_safe":false}')
for _r in ('{"ok":false,"error":"outcome_unknown","retry_safe":false}', "error=control_scope_changed retry_safe=false", "failed step 0: runner timed out", '{"ok":false}'):
    fail(f"沒看過的失敗回應（{_r[:36]}…）：不當成做完", "unknown", 1, drag=_r)
fail("比按壓還快就回來（不是做完才回）：不知道什麼時候放手", "unknown", 1, call_s=0.3)
fail("手機還沒準備好", "skip", 1, drag='{"ok":false,"error":"phone_not_ready","outcome":"not_sent"}')
check("看得懂的成功回應", all(D.film_reply(t) == "ok" for t in ("ok", '{"ok":true,"completed":true,"applied_actions":1,"error":null,"failed_step":null}', "outcome=applied retry_safe=false")))
for _e in (SystemExit(0), KeyboardInterrupt()):
    d, p1, p2, _ = dev(drag=_e)
    _n = len(films())
    try:
        d.aim_probe(p1, p2, "")
        _got = "沒有往外丟"
    except BaseException as e:
        _got = type(e)
    check(f"拉的時候按停止（{type(_e).__name__}）：往外丟、錄影停掉、檔刪掉、鎖放開", _got is type(_e) and not d.c.on and not os.path.exists(d.c.out)
          and len(films()) == _n and d.guards[0].got == b"done\n" and not d.lock.locked(), (_got, acts(d)))
d, info = fail("前景不是怪物彈珠", "skip", 0, stops=0, prep=lambda d: setattr(d.c, "app", "Safari"))
check("　連錄影都沒開", acts(d) == [] and not d.guards, acts(d))
fail("主手機（平常不開前景檢查）前景不是遊戲：也不錄、不拉", "skip", 0, stops=0, lay="main16pm", prep=lambda d: setattr(d.c, "app", "Safari"))
fail("主手機錄影開始後才切走 App", "skip", 0, lay="main16pm", prep=lambda d: setattr(d.c, "hook", lambda c: setattr(c, "app", "Safari")))
fail("錄影開始後才切走 App", "skip", 0, prep=lambda d: setattr(d.c, "hook", lambda c: setattr(c, "app", "Safari")))
fail("螢幕剛轉方向、還沒重新截圖", "skip", 0, stops=0, prep=lambda d: setattr(d, "_turned", True))
fail("錄影期間轉了方向（座標是舊的）", "skip", 0, prep=lambda d: setattr(d.c, "hook", lambda c: setattr(d, "_turned", True)))
fail("沒有截圖可以對", "skip", 0, stops=0, prep=lambda d: setattr(d, "last_png", os.path.join(TMP, "nope.png")))
d, info = fail("影片和截圖對不起來（方向不明）：碰過螢幕、只是沒有結果", "capture", 1,
               prep=lambda d: Image.fromarray(np.random.default_rng(1).integers(0, 255, (838, 1200, 3), "u1")).save(d.last_png))
check("　平常：看不懂的錄影也刪掉（可能錄到別的 App）", not os.path.exists(d.c.out) and len(films()) == 1 and info.get("up_t"), films())
os.environ["MS_AIM_PROBE"], os.environ["MS_AIM_PROBE_DEV"] = "verify", "iphone8"
check("只點名 iPhone 8 驗證：iPad 照平常，不留檔、不驗滿 4 次", not D.aim_probe_test("ipad") and D.aim_probe_test("iphone8") and D.aim_probe_mode("ipad") == "verify")
os.environ["MS_AIM_PROBE_DEV"] = "ipad"
d, info = fail("實機驗證時看不懂", "capture", 1, prep=lambda d: Image.fromarray(np.random.default_rng(1).integers(0, 255, (838, 1200, 3), "u1")).save(d.last_png))
check("　實機驗證：看不懂的錄影留著查", not os.path.exists(d.c.out) and len(films()) == 2, films())
os.environ.pop("MS_AIM_PROBE"), os.environ.pop("MS_AIM_PROBE_DEV")
d, p1, p2, _ = dev(stop=True)
fr, info = d.aim_probe(p1, p2, "")
check("停錄影失敗 → 保險程式沒有收到 done（管線關掉，它會去停）、沒有圖", info["mode"] == "capture" and d.guards[0].got == b"" and d.guards[0].closed, (info, d.guards[0].got))
_tool = F.tool
fail("沒有 ffmpeg", "missing", 0, stops=0, prep=lambda d: setattr(F, "tool", lambda n: ""))
F.tool = _tool
os.environ["MS_KEEP_IPAD"] = "1"
d, info = fail("MS_KEEP_IPAD=1、iPad 已釋放：不重連、不釋放、不錄", "skip", 0, stops=0, released=True)
check("　只讀過狀態", set(map(str, d.c.calls)) == {"status"}, d.c.calls)
d, p1, p2, _ = dev()
fr, info = d.aim_probe(p1, p2, "")
check("MS_KEEP_IPAD=1、可以操作：照做，沒有釋放或重連", info["mode"] == "ok" and not any(c[0] in ("close", "phone_release_owner", "phone_reconnect") for c in d.c.calls), d.c.calls)
os.environ.pop("MS_KEEP_IPAD")

d, *_r = dev()
for n in range(D.FILM_KEEP_N + 3):
    _f = os.path.join(TMP, "z.mp4")
    open(_f, "wb").write(b"x")
    os.utime(_f, (n + 1, n + 1))
    D.time.strftime = lambda *a, _n=n: f"0101-{_n:06d}"
    d._drop_film(_f, keep=True)
D.time.strftime = time.strftime
check("留下來查的錄影每台有上限", len([f for f in os.listdir(os.path.join(D.SHOT_DIR, "ipad")) if f.endswith("_probe.mp4")]) == D.FILM_KEEP_N)

print("— 3. 保險程式 —")
r, w = os.pipe()
os.write(w, b"done\n")
check("收到 done → 不用停", G.finished(r, 1) is True)
os.close(w)
check("對方死了（管線關閉）→ 要停", G.finished(r, 5) is False)
r, w = os.pipe()
check("逾時 → 要停", G.finished(r, 0.05) is False)
_gone = os.path.join(TMP, "gone.mp4")
open(_gone, "wb").write(b"x")
c = Client(_gone)
c.on = True
_t0 = time.time()
check("保險程式停下來的錄影：檔也刪掉", G.stop(c, _t0) is True and os.path.exists(_gone) and not os.path.exists(c.out), c.calls)
c = Client("x", ended={"path": _old})
check("保險程式拿到別人更早的錄影：不刪", G.stop(c, time.time()) is True and os.path.exists(_old))
c = Client("x", released=True)
check("手機已釋放 → 什麼都不送", G.stop(c, time.time()) is False and c.calls == ["status"], c.calls)
MCP, REC = os.path.join(TMP, "mcp"), os.path.join(TMP, "mcp.log")
open(MCP, "w").write(f"""#!{sys.executable}
import sys, json, os
for line in sys.stdin:
    m = json.loads(line)
    if "id" not in m: continue
    p = m.get("params", {{}})
    if m["method"] == "tools/call":
        open({REC!r}, "a").write(p["name"] + ":" + str(p["arguments"].get("action")) + ":" + os.environ["IPHONE_USE_OWNER"] + ":" + os.environ["IPHONE_USE_INSTANCE"] + "\\n")
    r = {{"content": [{{"type": "text", "text": json.dumps({{"drivable": True}})}}]}}
    print(json.dumps({{"jsonrpc": "2.0", "id": m["id"], "result": r}}), flush=True)
""")
os.chmod(MCP, 0o755)
CHILD = f"""
import sys, types, time
sys.path.insert(0, {ROOT!r})
from ms.core import devices as D
d = types.SimpleNamespace(name="ipad", c=types.SimpleNamespace(mcp_path={MCP!r}, owner="own-1"))
g = D.IphoneUseDevice._film_guard(d, time.time())
print(g.pid, flush=True)
if sys.argv[1] == "done": D.IphoneUseDevice._end_guard(g, True)
else: time.sleep(30)
"""


def child(how):
    if os.path.exists(REC):
        os.remove(REC)
    p = subprocess.Popen([sys.executable, "-c", CHILD, how], stdout=subprocess.PIPE, text=True)
    g = int(p.stdout.readline())
    if how == "kill":
        time.sleep(2.0)                                # 等保險程式設好忽略 TERM（check_nav 並行跑時開得慢）
        os.kill(g, signal.SIGTERM)                     # 指揮艙強制停止：先收子程序，再 kill -9 腳本
        p.kill()
    p.wait(10)
    for _ in range(60):                                # 最多等 6 秒
        try:
            os.kill(g, 0)
        except ProcessLookupError:
            break
        time.sleep(0.1)
    else:
        os.kill(g, signal.SIGKILL)
        return "沒有結束"
    return open(REC).read().split() if os.path.exists(REC) else []


got = child("kill")
check("腳本被 kill -9（子程序先收到 TERM）→ 保險程式用同一個擁有者停錄影，只讀狀態＋停，不釋放",
      got == ["phone_status:None:own-1:ipad", "phone_record:stop:own-1:ipad"], got)
got = child("done")
check("正常停好 → 保險程式什麼都不送就結束", got == [], got)

print("— 4. 開關 —")
modes = lambda **env: (os.environ.update(env), {n: D.aim_probe_mode(n) for n in ("iphone8", "iphonexs", "ipad", "main16pm")},
                       [os.environ.pop(k, None) for k in ("MS_AIM_PROBE", "MS_AIM_PROBE_DEV")])[1]
DEF = modes()
check("預設：四台都開；iPad、主手機一律先驗", DEF == {"iphone8": "1", "iphonexs": "1", "ipad": "verify", "main16pm": "verify"}, DEF)
D.AIM_PROBE.update(ipad=False, main16pm=False)                    # 以下測「關著」的時候
DEF = modes()
check("表裡關掉就是關", DEF["ipad"] == DEF["main16pm"] == "", DEF)
check("只設 MS_AIM_PROBE：越獄機照舊；iPad、主手機不會跟著開", modes(MS_AIM_PROBE="verify") == {"iphone8": "verify", "iphonexs": "verify", "ipad": "", "main16pm": ""})
check("MS_AIM_PROBE_DEV=ipad：只有 iPad 驗證，其他照預設", modes(MS_AIM_PROBE="verify", MS_AIM_PROBE_DEV="ipad") == dict(DEF, ipad="verify"))
_on = D.AIM_PROBE["iphone8"]
D.AIM_PROBE["iphone8"] = True
check("iPhone 8 預設開著時，iPad 的 verify 不會把它也變成 verify", modes(MS_AIM_PROBE="verify", MS_AIM_PROBE_DEV="ipad")["iphone8"] == "1")
D.AIM_PROBE["iphone8"] = _on
check("只寫 MS_AIM_PROBE_DEV、沒寫 MS_AIM_PROBE → 不開", modes(MS_AIM_PROBE_DEV="ipad") == DEF)
check("名單可以寫好幾台", modes(MS_AIM_PROBE="1", MS_AIM_PROBE_DEV="ipad, main16pm") == dict(DEF, ipad="verify", main16pm="verify"))
D.AIM_PROBE["ipad"] = True
check("iPad 以後預設打開，也要每次先驗過一次（錄影看不出有沒有回起點）", modes()["ipad"] == "verify" and modes()["iphone8"] == "1")
D.AIM_PROBE["ipad"] = False
d, *_r = dev()
LOG = []
eyes = types.SimpleNamespace(prober=None)
os.environ["MS_AIM_PROBE"] = "1"
check("關著（iPad 沒點名）：step 回空字串、不建 Prober、不呼叫 iphone-use", AP.step(d, eyes, 1, False, LOG.append) == "" and eyes.prober is None and d.c.calls == [] and not LOG)
os.environ.pop("MS_AIM_PROBE")
check("底層 Device 沒有 aim_probe（沒實作的裝置不會被打開）", not hasattr(D.Device, "aim_probe"))

print("— 5. Prober 接 iPad —")
from ms.battle import eyes as BE  # noqa: E402


class Eyes:
    """只有 Prober 用到的欄位：輪到第 k 顆，另外兩顆看得到、沒動。"""
    def __init__(self, k=1):
        self.dev, self.slot, self.turn_id, self.fired_id, self.hud, self.game_h, self.prober = "ipad", k, 1, None, None, 1282, None
        self.now = time.time()
        self.turn_t, self.seen_t, self.last_t, self.pos, self.prev, self.added = self.now - 5, 0, 0, {}, {}, []

    def _say(self, m):
        LOG.append(m)

    def look(self, t, **me):
        self.last_t, self.prev, self.seen_t = self.seen_t, dict(self.pos), t
        self.pos = {n: (x, 0.6, t, "球號", 1) for n, x in ((2, 0.3), (3, 0.7))}

    def add(self, k, x, y, t, src):
        self.added.append((k, x, y, src))


def play(d, looks=8, dt=1.6, turn=5.0, mode="1", passed=True):
    """每 dt 秒看一張；回每一張 step 的結果。passed＝這次執行已經驗過一次（mode="1" 才有意義）。"""
    AP.PASSED.discard("ipad")
    if passed and mode == "1":
        AP.PASSED.add("ipad")
    os.environ["MS_AIM_PROBE"], os.environ["MS_AIM_PROBE_DEV"] = mode, "ipad"
    AP.OFF.clear()
    del LOG[:]
    e, clock, out = Eyes(), [1000.0], []
    e.turn_t = 1000.0 - turn
    AP.time = types.SimpleNamespace(time=lambda: clock[0], strftime=time.strftime)
    real = d.aim_probe

    def probe(p1, p2, why):
        clock[0] += 5.0
        fr, info = real(p1, p2, why)
        if "up_t" in info:
            info["up_t"] = clock[0] - 2.0              # 放手後又花 2 秒停錄影、挑圖
        return fr, info
    d.aim_probe = probe
    try:
        for _ in range(looks):
            e.look(clock[0])
            out.append((AP.step(d, e, 1, 1 in e.pos or bool(e.added), LOG.append), clock[0]))
            if e.added:
                break
            clock[0] += dt
    finally:
        AP.time = time
        for k in ("MS_AIM_PROBE", "MS_AIM_PROBE_DEV"):
            os.environ.pop(k, None)
    return e, out


d, p1, p2, ball = dev("ipad直放", "134538_006")
i6 = META["134538_006"]
_pull, AP_loop = pull_deg, sys.modules["ms.battle.loop"]
AP_loop.pull_deg = lambda deg, asp: (p1, p2)           # 影片裡的箭頭是 i6 的角度；探測固定往左右拉，這裡讓它照影片的方向
e, out = play(d)
check("找不到自己的球 → 錄影探測一次 → 確認盤面沒動 → 記成「箭頭」的球心", [s for s, _ in out][-1] == "found" and len(drags(d)) == 1 and len(e.added) == 1
      and e.added[0][3] == BE.ARROW_SRC and abs(e.added[0][1] - ball[0]) < 0.02 and abs(e.added[0][2] - ball[1]) < 0.02, (out, LOG, d.logs))
check("CONFIRM_S 從放手算（up_t），不從挑完圖算", out[-1][1] - out[2][1] < 5.0 + 2 * 1.6 + 0.1, out)
d, *_r = dev("ipad直放", "134538_006")
e, out = play(d, passed=False)
check("這次執行還沒驗過 → 找不到球也不拉、不用箭頭的位置", not drags(d) and not e.added and any("還沒驗證通過" in x for x in LOG), (LOG, out))
d, *_r = dev("ipad直放", "134538_006")
d.c.app = "Safari"
e, out = play(d)
check("前景不是遊戲 → 不拉、不關掉（之後回到遊戲還能用）", not drags(d) and "ipad" not in AP.OFF and any("沒有送出" in x for x in LOG), (LOG, AP.OFF))
d, *_r = dev("ipad直放", "134538_006")
d.c.app = "Safari"
_look = Eyes.look
Eyes.look = lambda self, t: (_look(self, t), self.pos.__setitem__(1, (0.5, 0.5, t, "球號", 1)))[0]        # 看得到自己的球
e, out = play(d, looks=4, mode="verify")
_v = (len(drags(d)), [s for s, _ in out], list(LOG))
AP.VERIFIED.clear()
d2, *_r = dev("ipad直放", "134538_006")
play(d2, looks=4, mode="1")
check("平常：這次執行驗過一次之後，看得到球就不再探測", not drags(d2) and not d2.c.calls, (d2.c.calls, LOG))
AP.VERIFIED.clear()
d3, *_r = dev("ipad直放", "134538_006")
play(d3, looks=4, mode="1", passed=False)
check("平常：還沒驗過，看得到球時先探測一次來驗", len(drags(d3)) == 1, (d3.c.calls, LOG))
LOG[:] = _v[2]
Eyes.look = _look
check("verify 沒送出：先看新的一張（wait），下一張才照一般流程發射", not drags(d) and [s for s, _ in out] == ["wait", "wait", "", ""] and any("沒有送出" in m for m in LOG), (out, LOG))
d, *_r = dev("ipad直放", "134538_006", drag=RuntimeError("x"))
e, out = play(d)
check("拉的時候斷線 → 這次執行不再探測", len(drags(d)) == 1 and "ipad" in AP.OFF, (LOG, AP.OFF))
d, *_r = dev("ipad直放", "134538_006")
e, out = play(d, turn=12.0)
check("回合開始超過 14 秒就不探測（越獄機 18 秒）", d.aim_probe_late_s == 14.0 and AP.LATE_S == 18.0 and not drags(d), (out, LOG))
AP_loop.pull_deg = _pull

shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{'全部通過' if not FAILS else f'失敗 {len(FAILS)} 項：' + '、'.join(FAILS)}")
sys.exit(bool(FAILS))
