"""
聚能（ms/battle/gauge.py、devices.GAUGE／gauge_pull／gauge_snap／decode_grab、shot_log.Recorder.gauge）離線測試。不碰手機。

1. 各裝置換算：越獄機 touch swipe 的整數除法（照 msctl/src/touch.c 重算）、iphone-use 的 hold＋duration
2. FANTASTIC 判讀：真實 fixture（tools/fixtures/bond/20261104-224806/iphone8/095、training/demo/ipad/121533 有；094、096、170 沒有）
3. ~/bin/grab 一張的格式解碼：用 095.png 做成 RGB565 半解析度（同 grab.c），有 OCR 執行檔時真的辨識一次
4. 結果寫進紀錄：ok／miss／unknown 的每一個條件、截圖失敗記 unknown、重拉、只拉一次的才拿去校正
5. 校正：上下限、一步多少、unknown 不算、模擬收斂（固定亂數種子）
"""
import json
import os
import random
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("MS_SHOTS_DIR", tempfile.mkdtemp(prefix="ms_shots_"))
from ms.core import devices as D  # noqa: E402
from ms.battle import gauge as GA  # noqa: E402
from ms.battle import shot_log  # noqa: E402

shot_log.DIR = tempfile.mkdtemp(prefix="ms_gauge_")
D.SHOT_DIR = tempfile.mkdtemp(prefix="ms_gauge_dbg_")
FX = os.path.join(ROOT, "tools", "fixtures")
BOND = os.path.join(FX, "bond", "20261104-224806")
FAILS = []


def check(name, ok, extra=""):
    print(("ok  " if ok else "FAIL"), name, "" if ok else extra)
    if not ok:
        FAILS.append(name)


def vj(rel):
    with open(os.path.join(FX, rel), encoding="utf-8") as f:
        return json.load(f)


def bare(cls, name, **kw):
    """不連線的裝置物件（只用換算、座標）。"""
    d = object.__new__(cls)
    d.name, d.profile, d.rect, d.log = name, D.PROFILES[name], D.PROFILES[name]["rect"], (lambda m: None)
    d.__dict__.update(kw)
    return d


# ======================================================================= 1. 換算
def touch_c_sleep(ms):
    """msctl/src/touch.c swipe()：steps = ms / 16（至少 1）；每步 msleep(ms / steps)；都是整數除法。"""
    steps = max(1, ms // 16)
    return steps * (ms // steps), steps


for ms in range(300, 621):
    s, k = touch_c_sleep(ms)
    if s != 16 * (ms // 16) and ms >= 16:
        check(f"touch.c 換算：{ms} → 睡 {s}（應是 16 的倍數）", False)
        break
else:
    check("touch.c 換算：300～620 ms 實際睡眠都是 16×floor(ms/16)（485 做不到，只有 464／480／496）", True)
s440, k440 = touch_c_sleep(440)
check("舊值 440：睡 432 ms、27 步；加每步 0.35 ms ≈ 441 ms（實測 0.435～0.45 s）",
      (s440, k440) == (432, 27) and 435 <= s440 + k440 * D.JB_STEP_EXTRA_MS <= 450, (s440, k440))

for name in ("iphone8", "iphone7"):
    jb = bare(D.JailbreakDevice, name)
    arg, est = jb.gauge_pull(485)
    sl, k = touch_c_sleep(arg)
    lo_, hi_ = sl + k * (435 - 432) / 27, sl + k * (450 - 432) / 27     # 每步誤差照 440 的實測 0.435～0.45 s 反推
    check(f"{name}：目標 485 → 傳 480（30 步），估計約 490，誤差範圍 {lo_:.1f}～{hi_:.1f} 在 470～500 內（上緣剛好貼 500）",
          arg == 480 and est in (490, 491) and 470 <= lo_ and hi_ <= 500 + 1e-9, (arg, est, lo_, hi_))
    check(f"{name}：±16 一步 → 469 傳 464、501 傳 496", jb.gauge_pull(469)[0] == 464 and jb.gauge_pull(501)[0] == 496,
          (jb.gauge_pull(469), jb.gauge_pull(501)))
    check(f"{name}：gauge.pull 用裝置設定（不管關卡 shot_ms 440）", GA.pull(jb, 440)[0::2] == (480, 485), GA.pull(jb, 440))
for name in ("main16pm", "ipad"):
    iu = bare(D.IphoneUseDevice, name, drag_hold_ms=30)
    check(f"{name}：按住 30＋拉 455＝485", iu.gauge_pull(485) == (455, 485) and GA.pull(iu, 440) == (455, 485, 485), iu.gauge_pull(485))
    iu.drag_hold_ms = 120
    check(f"{name}：按住改 120 時拉 365，總和照樣 485", iu.gauge_pull(485) == (365, 485), iu.gauge_pull(485))


class NoGauge:
    name = "iphone8"


check("沒有 gauge_pull 的物件（測試用假裝置）：照舊用 shot_ms", GA.pull(NoGauge(), 440) == (440, 440, None))
for k, g in D.GAUGE.items():
    lo, hi = D.GAUGE_LIMITS
    check(f"{k}：裝置設定在上下限內、預設 485、自動校正預設關", lo <= g["ms"] <= hi and g["ms"] == 485 and g["auto"] is False
          and D.PROFILES[k]["gauge"] is g, g)
_old = dict(D.GAUGE["iphone8"])
D.GAUGE["iphone8"]["ms"] = 999
check("設定超過上限 → 夾到 510", GA.target_ms(NoGauge()) == D.GAUGE_LIMITS[1])
D.GAUGE["iphone8"].update(_old)

# ======================================================================= 2. 判讀（真實 fixture）
r95 = GA.read(vj("bond/20261104-224806/iphone8/095.vision.json"))
check("iphone8/095（真實，放手後的畫面）：讀到 FANTASTIC、是戰鬥畫面", r95["fantastic"] and r95["healthy"], r95)
r_ip = GA.read(vj("training/demo/ipad/121533.vision.json"))
check("ipad training/121533（真實，OCR 讀成 FANTASTTIC！）：算成功", r_ip["fantastic"] and r_ip["healthy"], r_ip)
for rel in ("bond/20261104-224806/iphone8/094.vision.json", "bond/20261104-224806/iphone8/096.vision.json"):
    r = GA.read(vj(rel))
    check(f"{rel.split('/')[-2]}/{rel.split('/')[-1][:3]}（真實，沒有 FANTASTIC）：不算成功、是戰鬥畫面", not r["fantastic"] and r["healthy"], r)
r170 = GA.read(vj("bond/20261104-224806/main16pm/170.vision.json"))
check("main16pm/170（真實，GREAT！）：不算成功，GREAT 記成其他評價字", not r170["fantastic"] and [w[0] for w in r170["words"]] == ["GREAT！"], r170)
for t, want in (("FANTASTIC！", True), ("FANTASTlC", True), ("#FANTASTICH", True), ("FANTASTICIE", True), ("FANTASTTIC！", True),
                ("FANTASTIC!", True), ("FANTA", False), ("PERFECT！", False), ("PERFEGT！", False), ("GREATI", False), ("HP", False)):
    check(f"文字容錯：{t} → {'算' if want else '不算'} FANTASTIC", GA.is_fantastic(t) == want)
rp = GA.read([{"text": "PERFEGT！", "x": .5, "y": .63}, {"text": "BATTLE", "x": .05, "y": .91}])
check("PERFECT（OCR 讀成 PERFEGT）：記下、不算成功", not rp["fantastic"] and rp["words"] and rp["healthy"], rp)
check("讀不到 HP／BATTLE：不是健康的戰鬥畫面", not GA.read([{"text": "Loading", "x": .5, "y": .5}])["healthy"])

# ======================================================================= 3. grab 一張的格式
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

im = Image.open(os.path.join(BOND, "iphone8", "095.png")).convert("RGB")
half = np.asarray(im.resize((375, 667)), dtype=np.uint16)
px = ((half[..., 0] >> 3) << 11 | (half[..., 1] >> 2) << 5 | half[..., 2] >> 3).astype("<u2")
raw = b"MSG1" + np.array([375, 667], "<u4").tobytes() + np.array([1234.5], "<f8").tobytes() + px.tobytes()
cap, img = D.decode_grab(raw)
check("grab 格式：時間、尺寸、顏色（RGB565 回到 8 位元）", cap == 1234.5 and img.shape == (667, 375, 3)
      and int(np.abs(img.astype(int) - np.asarray(im.resize((375, 667))).astype(int)).max()) <= 7, (cap, img.shape))
for bad in (b"", b"XXXX" + raw[4:], raw[:12], raw[:-1]):
    try:
        D.decode_grab(bad)
        check(f"grab 格式壞掉（{len(bad)} bytes）要丟例外", False)
    except ValueError:
        pass
check("grab 格式壞掉（空、檔頭錯、只有檔頭、少一個 byte）都丟 ValueError", True)
if os.path.exists(D.OCR_BIN):
    tmp = os.path.join(tempfile.mkdtemp(), "g.png")
    Image.fromarray(img).save(tmp)
    rr = GA.read(D.vision_ocr(tmp))
    check("grab 半解析度＋RGB565 的 095：真的 OCR 也讀得到 FANTASTIC", rr["fantastic"] and rr["healthy"], rr)
else:
    print("skip OCR 執行檔不在（只在 Mac 上跑）")

# ======================================================================= 4. 寫進紀錄
T_END = 1000.0
LOGS = []
OCR = {}                                       # png → 這張要回的 OCR（真實 fixture）
D.vision_ocr = lambda png: OCR[png]
D.zoom_items = lambda png, rect, gy0=0.08, gy1=0.74, scale=2: []
GA.time.sleep = lambda s: None


class GDev:
    """假裝置：gauge_snap 回固定的截圖時間；png 對到哪一個 fixture 由 OCR 決定。"""
    can_switch, rect = True, (0.0, 0.0, 1.0, 1.0)

    def __init__(self, name="iphone8", fx="bond/20261104-224806/iphone8/095.vision.json", t=(0.12, 0.30), cap=None, fail=None):
        self.name, self.fx, self.t, self.cap, self.fail, self.snaps, self.last_png = name, fx, t, cap, fail, 0, "now.png"

    def gauge_snap(self, png):
        self.snaps += 1
        if self.fail:
            raise self.fail
        OCR[png] = vj(self.fx)
        return {"png": png, "t0": T_END + self.t[0], "t1": T_END + self.t[1], "cap": None if self.cap is None else T_END + self.cap}

    def to_game(self, items):
        return items

    def aspect(self):
        return 750 / 1334


def new_rec(dev):
    return shot_log.Recorder(dev, "t", 1, LOGS.append, images=False)


def fire(rec, slot=1, gauge_ms=485):
    rec.fire(slot, (0.5, 0.6), (0.5, 0.7), 480, "測試", {}, slot, {}, True, {"press_ms": 490, "gauge_ms": gauge_ms})


def rows():
    p = os.path.join(shot_log.DIR, shot_log.FILE)
    return [json.loads(x) for x in open(p, encoding="utf-8")] if os.path.exists(p) else []


def tune():
    """各台的校正檔 → {裝置: 內容}（一台一個檔）。"""
    out = {}
    for k in D.GAUGE:
        p = os.path.join(shot_log.DIR, GA.TUNE_FILE.format(k))
        if os.path.exists(p):
            out[k] = json.load(open(p, encoding="utf-8"))
    return out


def reset():
    for f in [shot_log.FILE] + [GA.TUNE_FILE.format(k) for k in D.GAUGE]:
        p = os.path.join(shot_log.DIR, f)
        if os.path.exists(p):
            os.remove(p)
    LOGS.clear()


reset()
dev = GDev(cap=0.25)
rec = new_rec(dev)
fire(rec)
res = GA.check(dev, rec, 1, T_END, LOGS.append)
check("成功：紀錄 gauge=ok、dt 用手機拍攝時間（0.25）、日誌寫「聚能：成功」",
      res["gauge"] == "ok" and rec.pend["gauge"] == "ok" and rec.pend["gauge_dt"] == 0.25 and any("聚能：成功" in x for x in LOGS), (res, LOGS))
check("成功後這一格記成看過聚能成功", 1 in rec.gauge_ok_slots)
rec.flush()
check("寫檔：shots.jsonl 有 gauge／press_ms／gauge_ms／gauges，ms 是實際傳給 drag 的 480",
      rows()[-1]["gauge"] == "ok" and rows()[-1]["press_ms"] == 490 and rows()[-1]["gauge_ms"] == 485 and rows()[-1]["ms"] == 480
      and len(rows()[-1]["gauges"]) == 1, rows()[-1])
check("ok 而且只拉一次：拿去校正（gauge_tune.json）", tune().get("iphone8", {}).get("stats", {}).get("485") == [1, 1], tune())

# miss：這一格成功過、時間在範圍內、健康畫面、沒有重拉／SS、拉弓有送出
dev.fx = "bond/20261104-224806/iphone8/094.vision.json"
fire(rec)
res = GA.check(dev, rec, 1, T_END, LOGS.append)
check("失敗：094（真實，沒有 FANTASTIC）、這格成功過、時間 0.25 在 0.07～0.6 → miss，日誌「聚能：失敗」",
      res["gauge"] == "miss" and any("聚能：失敗" in x for x in LOGS), res)
rec.flush()
check("miss 也拿去校正", tune()["iphone8"]["stats"]["485"] == [1, 2], tune())

CASES = [
    ("拉弓沒送出 → 不截圖、unknown", dict(sent=False), {}, "拉弓沒送出", 0),
    ("同一回合重拉 → unknown", dict(again=True), {}, "重拉", 1),
    ("這一發點了 SS → unknown", dict(ss=True), {}, "SS", 1),
    ("錄影中 → 不截圖、unknown", dict(busy="這一發在錄影"), {}, "錄影", 0),
    ("截圖失敗 → unknown（不丟例外）", {}, dict(fail=RuntimeError("ssh 斷了")), "截圖失敗", 1),
    ("手機時間 0.8 秒（太晚）→ unknown", {}, dict(cap=0.8, t=(0.5, 0.9)), "不在", 1),
    ("手機時鐘差太多（不信）→ 改用開始～回來 0.12～0.30：iPhone 8 的 0.07～0.6 內 → miss", {}, dict(cap=50.0), None, 1),
    ("過場（讀不到 HP／BATTLE）→ unknown", {}, dict(fx="bond/20261104-224806/main16pm/001.vision.json"), "HP", 1),
]
for title, kw, dk, why, snaps in CASES:
    d = GDev(fx="bond/20261104-224806/iphone8/094.vision.json", cap=0.25)
    d.__dict__.update(dk)
    if not os.path.exists(os.path.join(FX, d.fx)):
        check(f"{title}：fixture 不存在 {d.fx}", False)
        continue
    r_ = new_rec(d)
    r_.gauge_ok_slots.add(1)
    fire(r_)
    res = GA.check(d, r_, 1, T_END, LOGS.append, **kw)
    if why is None:
        ok_ = res["gauge"] == "miss" and res["gauge_dt"] == [0.12, 0.3]
    else:
        ok_ = res["gauge"] == "unknown" and why in res["gauge_why"] and r_.pend["gauge"] == "unknown"
    check(title, ok_ and d.snaps == snaps, (res, d.snaps))
    r_.pend = None

d = GDev(fx="bond/20261104-224806/iphone8/094.vision.json", cap=0.25)
r_ = new_rec(d)
fire(r_)
res = GA.check(d, r_, 2, T_END, LOGS.append)
check("這一格這一場還沒成功過（可能沒有聚能能力）：沒看到也只算 unknown、標 gauge_absent", res["gauge"] == "unknown" and res.get("gauge_absent"), res)
LOGS.clear()
r_.close("測試")
check("一場結束：這種「沒看到但不算失敗」另外數（不會和截圖太晚混在一起）",
      any("看不到 1（其中 1 發畫面和時間都對、沒看到 FANTASTIC" in x for x in LOGS), LOGS)
D.GAUGE["iphone7"]["auto"] = False
GA.Tuner.feed("iphone8", 485, True)
GA.Tuner.feed("iphone7", 485, False)
check("校正檔一台一個（連線、單人同時跑在不同裝置也不互蓋）", set(tune()) >= {"iphone8", "iphone7"}
      and tune()["iphone8"]["stats"]["485"][1] >= 1 and tune()["iphone7"]["stats"]["485"] == [0, 1], tune())
for name, t, want in (("main16pm", (0.12, 0.35), "miss"), ("main16pm", (0.05, 0.35), "unknown"), ("ipad", (0.15, 0.55), "unknown")):
    d = GDev(name=name, fx="bond/20261104-224806/iphone8/094.vision.json", t=t)
    r_ = new_rec(d)
    r_.gauge_ok_slots.add(1)
    fire(r_)
    res = GA.check(d, r_, 1, T_END, LOGS.append)
    check(f"{name}（沒有手機時間）：截圖 {t[0]}～{t[1]} 秒 → {want}（整段要在 0.1～0.4 內）", res["gauge"] == want, res)
    r_.pend = None

# 重拉：第一拉沒看到、第二拉也沒看到 → 寫檔時 unknown、不校正；第二拉看到 → ok
reset()
d = GDev(fx="bond/20261104-224806/iphone8/094.vision.json", cap=0.25)
r_ = new_rec(d)
r_.gauge_ok_slots.add(1)
fire(r_)
GA.check(d, r_, 1, T_END, LOGS.append)
fire(r_)                                        # 同一顆又拉一次（pulls 變 2）
GA.check(d, r_, 1, T_END, LOGS.append, again=True)
r_.flush()
check("重拉兩次都沒看到：寫檔是 unknown、不拿去校正", rows()[-1]["gauge"] == "unknown" and len(rows()[-1]["gauges"]) == 2 and not tune(), (rows()[-1], tune()))
d.fx = "bond/20261104-224806/iphone8/094.vision.json"
fire(r_)
GA.check(d, r_, 1, T_END, LOGS.append)
d.fx = "bond/20261104-224806/iphone8/095.vision.json"
fire(r_)
GA.check(d, r_, 1, T_END, LOGS.append, again=True)
r_.flush()
check("重拉時第二拉看到 FANTASTIC：這一發算 ok（重拉不拿去校正）", rows()[-1]["gauge"] == "ok" and not tune(), (rows()[-1], tune()))
r_.close("測試")
check("一場結束：日誌寫這一場聚能幾發成功／失敗／看不到", any("這一場聚能：成功 1、失敗 0、看不到 1" in x for x in LOGS), LOGS[-3:])
check("沒有 gauge 方法的紀錄器（測試用假紀錄）：finish 不會出錯", GA.finish({"dev": d, "why": "x", "again": False, "ss": False, "t_end": 0}, object(), 1, LOGS.append)["gauge"] == "unknown")

# ======================================================================= 5. 校正
reset()
st = {"stats": {"485": [0, 3]}, "recent": [[485, 0]] * 3}
check("最近 3 發 2 發以上失敗：往旁邊一步（兩邊沒試過、一樣遠 → 往上）", GA.Tuner.decide(st, 485, 10) == 495)
st = {"stats": {"485": [0, 3], "495": [0, 4], "475": [3, 4]}, "recent": [[485, 0]] * 3}
check("兩邊選成功率高的", GA.Tuner.decide(st, 485, 10) == 475)
st = {"stats": {"505": [0, 3]}, "recent": [[505, 0]] * 3}
check("上限 510：505 不會往 515", GA.Tuner.decide(st, 505, 10) == 495)
st = {"stats": {"461": [0, 3]}, "recent": [[461, 0]] * 3}
check("下限 460：461 不會往 445（越獄機一步 16）", GA.Tuner.decide(st, 461, 16) == 477)
st = {"stats": {"485": [4, 4]}, "recent": [[485, 1]] * 4}
check("一直成功就不動", GA.Tuner.decide(st, 485, 10) == 485)
st = {"stats": {"485": [3, 4]}, "recent": [[485, 1], [485, 1], [485, 0], [485, 1]]}
check("偶爾一發失敗不動", GA.Tuner.decide(st, 485, 10) == 485)
st = {"stats": {"485": [2, 6], "475": [5, 5]}, "recent": [[485, 1], [485, 0], [485, 1]]}
check("另一個值明顯比較好（都 ≥4 發）→ 回到那個值", GA.Tuner.decide(st, 485, 10) == 475)

LOGS.clear()
for ok in (0, 0, 0):
    nxt = GA.Tuner.feed("iphone8", 485, bool(ok), LOGS.append)
check("auto 關著：只寫建議（一次），目前值不變", nxt == 501 and GA.target_ms(bare(D.JailbreakDevice, "iphone8")) == 485
      and sum("建議改成 501" in x for x in LOGS) == 1 and "cur" not in tune()["iphone8"], (nxt, LOGS, tune()))
D.GAUGE["iphone8"]["auto"] = True
GA.Tuner.feed("iphone8", 485, False, LOGS.append)
check("auto 開：目前值改成建議值，pull 跟著變（501 → 傳 496）", GA.target_ms(bare(D.JailbreakDevice, "iphone8")) == 501
      and GA.pull(bare(D.JailbreakDevice, "iphone8"), 440)[0] == 496, tune())
D.GAUGE["iphone8"]["auto"] = False
reset()
d = GDev(fx="bond/20261104-224806/iphone8/094.vision.json", cap=0.9, t=(0.5, 1.0))
r_ = new_rec(d)
fire(r_)
GA.check(d, r_, 1, T_END, LOGS.append)
r_.flush()
check("unknown 不拿去校正", not tune(), tune())


def simulate(window, name, start=485, shots=300, noise=5.0, seed=1, false_miss=0.0):
    """模擬：實際總按壓（裝置換算＋常態誤差）落在 window 內才成功。auto 照 decide 走。回傳 (最後 100 發成功率, 用過的目標)。"""
    rnd = random.Random(seed)
    dev = bare(D.JailbreakDevice, name) if name.startswith("iphone") else bare(D.IphoneUseDevice, name, drag_hold_ms=30)
    st, cur, oks, used = {"stats": {}, "recent": []}, start, [], set()
    step = GA.STEP_MS.get(name, GA.STEP_DEFAULT)
    for i in range(shots):
        used.add(cur)
        press = dev.gauge_pull(cur)[1] + rnd.gauss(0, noise)
        real = window[0] <= press <= window[1]
        ok = real and rnd.random() >= false_miss          # false_miss：成功了卻判成失敗（截圖時間不準等）
        s = st["stats"].setdefault(str(cur), [0, 0])
        s[0] += ok
        s[1] += 1
        st["recent"] = st["recent"][-39:] + [[cur, int(ok)]]
        oks.append(real)
        cur = GA.Tuner.decide(st, cur, step)
    return sum(oks[-100:]) / 100, used


lo, hi = D.GAUGE_LIMITS
for name in ("iphone8", "main16pm"):
    for w in ((455, 485), (465, 495), (470, 500), (480, 510), (490, 520)):
        rate, used = simulate(w, name)
        check(f"模擬 {name}：成功區 {w}、誤差 5 ms → 最後 100 發成功率 {rate:.2f} ≥ 0.8，用過的值都在 {lo}～{hi}",
              rate >= 0.8 and all(lo <= u <= hi for u in used), (rate, sorted(used)))
for fm in (0.1, 0.2):
    rate, used = simulate((470, 500), "iphone8", false_miss=fm)
    check(f"模擬：{fm:.0%} 的成功被誤判成失敗 → 真實成功率 {rate:.2f} 仍 ≥ 0.7（誤判越多越會亂跳，所以 auto 預設關）", rate >= 0.7, (rate, sorted(used)))
rate, used = simulate((420, 450), "main16pm")
check(f"模擬：成功區在下限外（420～450）→ 不會跑出上下限（用過 {sorted(used)}）", all(lo <= u <= hi for u in used))

# ======================================================================= 6. 呼叫端的順序（原始碼）
src = lambda f: open(os.path.join(ROOT, f), encoding="utf-8").read()
lp = src("ms/battle/loop.py")
i_fired = lp.find("rec.fired()\n            fired_slot, fired_t")
i_t, i_check = lp.find("fired_slot, fired_t = slot, time.time()", i_fired), lp.find("GA.check(dev, rec, slot, t_end")
check("loop：驗證截圖在 rec.fired／fired_t 記好之後（不影響出手時序）", 0 < i_fired < i_t < i_check, (i_fired, i_t, i_check))
check("loop：只有 mem_acc['gauge'] 開著才換總按壓、才驗證（訓練冒險不變）", lp.count('if mem_acc.get("gauge"):') == 2)
cp = src("farm_coop.py")
i_note, i_rf, i_snap, i_burst, i_fin = (cp.find("note_fire(dev.name, turn, last_shot)"), cp.find("rec.fired()\n                show_route"),
                                         cp.find("g_snap = GA.snap("), cp.find("burst(dev, bool(seen_now))"), cp.find("GA.finish(g_snap"))
check("farm_coop：截圖在通知別台（note_fire）、rec.fired 之後，辨識在連拍之後", 0 < i_note < i_rf < i_snap < i_burst < i_fin,
      (i_note, i_rf, i_snap, i_burst, i_fin))
check("farm_event：mem_acc 打開 gauge", '"gauge": True}' in src("farm_event.py"))

shutil.rmtree(shot_log.DIR, ignore_errors=True)
print("\n全部通過" if not FAILS else f"\n{len(FAILS)} 個失敗：{FAILS}")
sys.exit(1 if FAILS else 0)
