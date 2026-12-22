"""
iPad 直放（2026-12-22）：直放截圖正規化成橫放規格、點擊／拖曳換回直放螢幕座標。用假的 client，不連任何手機。

- tools/fixtures/ipad_portrait_1222/：iPad 直放實機截圖（JPG）；.vision.json＝**原始直放圖**的 Mac Vision OCR（直放螢幕座標），
  當按鈕位置的獨立真值（不經過我們量的 rect）。分類用的文字是對正規化後的圖現場辨識（devices.vision_ocr）。
- 07／08（PNG，12/22 實機驗收停下的畫面）：書庫篩選的難度選單開著／關著，已選「極」。一定要用 PNG，轉 JPG 會剛好讀得到。
- 橫放對照：tools/fixtures/library_ipad/（12/08 實機）。
- 沒有直放的戰鬥圖：最後一段是把橫放戰鬥圖的遊戲直條放大貼成 838x1200 **手動合成**的。

用法：python3 tools/test_ipad_portrait.py
"""
import io
import json
import math
import os
import sys
import tempfile
import threading
import types

TMP = tempfile.mkdtemp(prefix="ipad_portrait_")
os.environ["MS_LOCK_DIR"] = os.path.join(TMP, "locks")
os.environ["MS_SHOTS_DIR"] = os.path.join(TMP, "shots")
os.environ["MS_ORB_LEDGER"] = os.path.join(TMP, "orbs.json")      # 會跑 farm_bond／farm_training 的 main（裝置、迴圈都是假的）
os.environ["MS_RANK_FILE"] = os.path.join(TMP, "ranks.json")
os.environ["MS_TEAM_DIR"] = os.path.join(TMP, "team")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from ms.battle import loop as BL, view as V  # noqa: E402
from ms.core import devices as D  # noqa: E402
from ms.screens import common as S, event as E, library as L, training as T  # noqa: E402

D.SHOT_DIR = os.path.join(TMP, "shots", "bond")
FX = os.path.join(ROOT, "tools", "fixtures")
PT, LS = os.path.join(FX, "ipad_portrait_1222"), os.path.join(FX, "library_ipad")
RECT = D.PROFILES["ipad"]["rect"]
FAILS = []


def check(name, ok, info=""):
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  -> {str(info)[:400]}"))
    if not ok:
        FAILS.append(name)


def section(fn):
    """一段出錯（例如改之前直放就丟例外）記成失敗，繼續跑下一段。"""
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        check(f"{fn.__name__} 跑得完", False, f"{type(e).__name__}: {e}")


class FakeClient:
    def __init__(self, *imgs):
        self.imgs, self.sent = list(imgs), []

    def get_screenshot_image(self):
        return self.imgs.pop(0) if len(self.imgs) > 1 else self.imgs[0]

    def tap(self, x, y):
        self.sent.append(("tap", x, y))
        return "ok"

    def drag(self, x1, y1, x2, y2, hold_ms=0, duration_ms=0):
        self.sent.append(("drag", x1, y1, x2, y2, hold_ms, duration_ms))
        return "ok"


def dev(*imgs, name="ipad"):
    d = object.__new__(D.IphoneUseDevice)
    d.logs = []
    D.Device.__init__(d, name, d.logs.append)
    d.c, d.lock = FakeClient(*imgs), threading.Lock()
    return d


def img(path):
    im = Image.open(path)
    im.load()
    return im


def truth(n):
    """原始直放圖的 OCR（直放螢幕座標）。"""
    with open(os.path.join(PT, n + ".vision.json"), encoding="utf-8") as f:
        return json.load(f)


def one(items, text, y0=0.0):
    hit = [i for i in items if i["text"] == text and i["y"] >= y0]
    assert len(hit) == 1, (text, [(i["x"], i["y"]) for i in hit])
    return hit[0]


def near(a, b, tol):
    return all(abs(x - y) <= tol for x, y in zip(a, b))


p_img = lambda n: img(os.path.join(PT, n + ".jpg"))
l_img = lambda n: img(os.path.join(LS, n + ".png"))
LAND = l_img("04_filter")


# ---------- 直放：存下來的是橫放規格，分類和橫放同畫面一樣 ----------
def classify_same():
    for n, cls, want, land in (("01_home", E, "home", "00_home"), ("02_quest_grid", E, "quest_grid", "01_quest_grid"),
                               ("03_lib_filter", L, "lib_filter", "04_filter"), ("04_event_list", E, "event_list", "coop/ipad_event_list_badge_a"),
                               ("05_helper", E, "helper", None),      # 沒有 iPad 橫放的選擇幫手圖，只驗認成什麼
                               ("06_team", E, "team", "bond/ipad_team_after_cancel")):
        d = dev(p_img(n))
        items = d.look()
        w, h = img(d.last_png).size
        check(f"{n}：存下來是橫放比例（1200:838）、比直放原圖不小", abs(w / h - 1200 / 838) < 0.001 and h >= 1200, (w, h))
        check(f"{n}：認成 {want}", cls.classify(items) == want, (cls.classify(items), [i["text"] for i in items][:30]))
        if cls is E:
            check(f"{n}：訓練、書庫的分類也沒有走樣", T.classify(items) in (want, "menu_other") and L.classify(items) == want,
                  (T.classify(items), L.classify(items)))
        if land:
            other = "/" in land             # 別的關卡的同一種畫面：只比分類，不比座標
            ref = dev(img(os.path.join(FX, land + ".png")) if other else l_img(land)).look()
            check(f"{n}：和橫放同一個畫面（{land}）三種分類都一樣", [m.classify(items) for m in (T, E, L)] == [m.classify(ref) for m in (T, E, L)])
            if other:
                continue
            pairs = [(a, b) for a in items for b in ref if a["text"] == b["text"] and a["y"] > 0.90 and b["y"] > 0.90 and abs(a["x"] - b["x"]) < 0.05]
            off = max((max(abs(a["x"] - b["x"]), abs(a["y"] - b["y"])) for a, b in pairs), default=9)
            check(f"{n}：底部分頁的遊戲座標和橫放差 < 0.004（{len(pairs)} 個字）", len(pairs) >= 4 and off < 0.004, (len(pairs), off))


# ---------- 直放：小字也讀得到（12/22 實機：縮成 474x810 後「極」讀成「楹」或讀不到，書庫篩選停下） ----------
def small_canvas(im):
    """修正前的做法：直條縮成 474x810 貼到 1200x838。"""
    W, H = im.size
    x0, y0, x1, y1 = D.IPAD_PORTRAIT_RECT
    out = Image.new("RGB", (1200, 838))
    out.paste(im.convert("RGB").resize((474, 810), Image.LANCZOS, box=(x0 * W, y0 * H, x1 * W, y1 * H)), (363, 28))
    return out


def small_text():
    opened, closed = img(os.path.join(PT, "07_diff_menu_open.png")), img(os.path.join(PT, "08_diff_menu_closed.png"))
    lay = D.PROFILES["ipad"]["library"]
    kiwami = lambda items, y: any(S.norm(i["text"]) == "極" and abs(i["x"] - lay["diff_dd"][0]) < 0.03 and abs(i["y"] - y) < 0.012 for i in items)
    base = {"name": "書庫", "difficulty": "極", "filter_traps": ["無陷阱"], "source": "library", "allow_traps": [], "check_traps": True,
            "title_kw": "", "list_kw": []}

    def flow(items, d, **kw):
        m = {"acc": {"target": dict(base, **kw), "rgb": lambda x, y: d.mean_rgb(x, y, 0.006, 0.004), "lib_layout": lay, "dev": "ipad"}}
        return L.filter_step(items, m, m["acc"]["target"], lay)

    # 重現：同一張圖用修正前的縮法，選項讀不到「極」，流程停在同一句話；關著時欄位也讀不到，會一直重開選單
    o, c = dev(small_canvas(opened)), dev(small_canvas(closed))
    io_, ic = o.look(), c.look()
    a, b = flow(io_, o), flow(ic, c)
    check("重現實機：縮成 474x810 時難度選單讀不到「極」-> 停", not kiwami(io_, 0.556) and a["kind"] == "stop" and "找不到「極」" in a["why"], a)
    check("重現實機：關著時欄位讀不到「極」-> 又去打開難度選單", not kiwami(ic, 0.654) and "打開難度選單" in b["why"], b)
    o, c = dev(opened), dev(closed)
    io_, ic = o.look(), c.look()
    a = flow(io_, o)
    check("現在：難度選單點「極」(0.471, 0.555)", a["kind"] == "tap" and "難度選「極」" in a["why"] and near((a["x"], a["y"]), (0.471, 0.555), 0.006), a)
    o.tap(a["x"], a["y"], a["why"])
    check("現在：點擊落在直放原圖的「極」選項框裡（x 326～478、y 660～709 px）", 326 < o.c.sent[-1][1] * 838 < 478 and 660 < o.c.sent[-1][2] * 1200 < 709, o.c.sent)
    a = flow(ic, c)
    check("現在：關著時認得難度已是「極」-> 往下設定初次過關獎勵", a["kind"] == "tap" and "打開初次過關獎勵選單" in a["why"], a)
    a = flow(ic, c, reward_any=True)
    check("現在：獎勵設「全部」時 -> 直接走到「決定」，點在表上的位置", a["kind"] == "tap" and a["why"].endswith("決定")
          and near((a["x"], a["y"]), lay["decide"], 0.01), a)


# ---------- 直放：像素（顏色判斷）也對得上橫放 ----------
def pixels_same():
    d, r = dev(p_img("03_lib_filter")), dev(LAND)
    d.snap(), r.snap()
    a, b = V.load(d.last_png, d.rect), V.load(r.last_png, r.rect)
    check("篩選面板：view.load 尺寸相同、遊戲畫面中位數差 ≤ 4", a.shape == b.shape and float(np.median(abs(a.astype(int) - b.astype(int)))) <= 4,
          (a.shape, b.shape))
    lib = D.PROFILES["ipad"]["library"]
    for k in ("decide", "diff_dd", "rarity"):
        ca, cb = d.mean_rgb(*lib[k]), r.mean_rgb(*lib[k])
        check(f"篩選面板 {k}：mean_rgb 和橫放差 ≤ 12", max(abs(x - y) for x, y in zip(ca, cb)) <= 12, (ca, cb))


# ---------- 直放：點擊落在原始直放圖的真實按鈕上 ----------
def taps_land_on_buttons():
    d, raw, lib = dev(p_img("03_lib_filter")), truth("03_lib_filter"), D.PROFILES["ipad"]["library"]
    d.look()
    want = [("無陷阱", lib["no_trap"]), ("決定", lib["decide"])] + [(k, lib["traps"][k]) for k in ("傷害壁", "地雷", "減速壁")]
    for text, g in want:
        d.tap(*g, "測試")
        t = one(raw, text)
        check(f"書庫篩選「{text}」：送出的點落在直放圖的字上（差 ≤ 0.006）", near(d.c.sent[-1][1:], (t["x"], t["y"]), 0.006), (d.c.sent[-1], t))
    # 底部分頁：遊戲座標取自橫放圖（和直放的 rect 無關）
    land, h, home = dev(l_img("00_home")).look(), dev(p_img("01_home")), truth("01_home")
    h.look()
    for text in ("主選單", "怪物", "轉蛋"):
        g, t = one(land, text, 0.9), one(home, text, 0.9)
        h.tap(g["x"], g["y"], "測試")
        check(f"底部分頁「{text}」：落在直放圖的字上（差 ≤ 0.004）", near(h.c.sent[-1][1:], (t["x"], t["y"]), 0.004), (h.c.sent[-1], t))
    # 12/22 協調者在直放 iPad 實際點過的位置：書庫「變更排序／篩選」(0.688, 0.205) 打開了篩選面板
    d.tap(*lib["filter_icon"], "測試")
    check("書庫篩選入口：和 12/22 直放實點有效的位置差 ≤ 0.01", near(d.c.sent[-1][1:], (0.688, 0.205), 0.01), d.c.sent[-1])


# ---------- 直放：拉弓的角度、長度 ----------
def drag_geometry():
    im = p_img("01_home")
    W, H = im.size
    p, l = dev(im), dev(LAND)
    p.snap(), l.snap()
    pr = getattr(D, "IPAD_PORTRAIT_RECT", None) or RECT
    for deg in (0, 17, 45, 90, 133, 180, 222, 300, 345):
        a, b = BL.pull_deg(deg, p.aspect())
        for d in (p, l):
            d.drag_hold_ms = 30
            d.drag(a, b, d.gauge_pull(485)[0], "測試", gauge=True)
        out = []
        for d, (w, h), r in ((p, (W, H), pr), (l, LAND.size, RECT)):
            _, x1, y1, x2, y2, hold, dur = d.c.sent[-1]
            dx, dy = (x2 - x1) * w, (y2 - y1) * h
            # 發射方向和拉的方向相反；長度除以遊戲直條的高
            out.append((math.degrees(math.atan2(dy, -dx)) % 360, math.hypot(dx, dy) / ((r[3] - r[1]) * h), hold, dur))
        (dp, lp, hp, tp), (dl, ll, hl, tl) = out
        err = abs((dp - deg + 180) % 360 - 180)
        check(f"拉弓 {deg}°：直放螢幕上角度差 ≤ 0.1°、長度和橫放差 ≤ 0.2%、按住與拉的時間一樣",
              err <= 0.1 and abs(lp / ll - 1) <= 0.002 and (hp, tp) == (hl, tl) == (30, 455), out)
    x1, y1 = p.c.sent[-1][1:3]
    check("拉弓起點在直放的遊戲直條中間", near((x1, y1), (0.50, 0.0334 + 0.45 * 0.9666), 0.001), (x1, y1))


# ---------- 橫放：完全不變 ----------
def landscape_same():
    d = dev(LAND)
    d.snap()
    buf = io.BytesIO()
    LAND.save(buf, "PNG")
    with open(d.last_png, "rb") as f:
        check("橫放：存下來的檔案逐位元等於原圖直接存檔", f.read() == buf.getvalue())
    png = os.path.join(TMP, "g_land.png")
    d.gauge_snap(png)
    with open(png, "rb") as f:
        check("橫放 gauge_snap：逐位元不變", f.read() == buf.getvalue())
    x0, y0, x1, y1 = 0.3025, 0.0334, 0.6975, 1.0
    for g in ((0.0, 0.0), (0.5, 0.45), (0.181, 0.572), (0.743, 0.816), (1.0, 1.0)):
        d.tap(*g, "測試")
        check(f"橫放點 {g}：螢幕座標和原本的算式完全相等", d.c.sent[-1] == ("tap", x0 + g[0] * (x1 - x0), y0 + g[1] * (y1 - y0)), d.c.sent[-1])
    n = dev(LAND)
    check("還沒截過圖：照原本（橫放）", n.to_screen(0.5, 0.5) == (x0 + 0.5 * (x1 - x0), y0 + 0.5 * (y1 - y0)))
    check("PROFILES／rect／aspect 沒有動", d.rect == RECT == (x0, y0, x1, y1) and d.aspect() == 474 / 810)
    # 主手機本來就是直的：不能被當成 iPad 直放
    im = Image.new("RGB", (552, 1200), (10, 20, 30))
    m = dev(im, name="main16pm")
    m.snap()
    buf = io.BytesIO()
    im.save(buf, "PNG")
    with open(m.last_png, "rb") as f:
        check("主手機（直的）：截圖逐位元不變、座標不變", f.read() == buf.getvalue() and m.to_screen(0.3, 0.7) == (0.3, 0.7))


# ---------- 截到一半轉方向 ----------
def turned():
    g = (0.5, 0.5)
    pim = p_img("03_lib_filter")
    for a, b, name in ((LAND, pim, "橫→直"), (pim, LAND, "直→橫")):
        d = dev(a, b, b)
        d.snap()
        d.tap(*g, "測試")
        old = d.c.sent[-1][1:]
        d.snap()
        n = len(d.c.sent)
        d.tap(*g, "測試")
        sent = d.drag(g, (0.6, 0.6), 100, "測試")
        check(f"{name}：剛發現轉方向的那一張，點擊、拉弓都不送出（drag 回 False）", len(d.c.sent) == n and sent is False, d.c.sent)
        check(f"{name}：有寫日誌", any("轉" in s and "沒有送出" in s for s in d.logs), d.logs)
        d.snap()
        d.tap(*g, "測試")
        ok = len(d.c.sent) == n + 1
        check(f"{name}：下一張方向一樣就照新的方向送", ok and near(d.c.sent[-1][1:], fresh(b, g), 1e-9), (d.c.sent, old))


def fresh(im, g):
    d = dev(im)
    d.snap()
    return d.to_screen(*g)


# ---------- gauge_snap ----------
def gauge_snap():
    d = dev(LAND, p_img("01_home"))
    now = d.snap()
    with open(now, "rb") as f:
        before = f.read()
    png = os.path.join(TMP, "g.png")
    r = d.gauge_snap(png)
    with open(now, "rb") as f:
        check("gauge_snap：直放圖存成橫放規格、不動 last_png", img(png).size == D.IPAD_CANVAS and d.last_png == now and f.read() == before, img(png).size)
    check("gauge_snap：回傳欄位不變", set(r) == {"png", "t0", "t1", "cap"} and r["png"] == png and r["cap"] is None and r["t1"] >= r["t0"], r)
    n = dev(p_img("01_home"))
    n.gauge_snap(png)
    d2 = dev(p_img("01_home"))
    d2.snap()
    check("gauge_snap 和 look 走同一個正規化（圖一樣、座標方向也跟著更新）",
          np.array_equal(np.asarray(img(png)), np.asarray(img(d2.last_png))) and n.to_screen(0.5, 0.45) == d2.to_screen(0.5, 0.45) != dev(LAND).to_screen(0.1, 0.45))


# ---------- 不是 iPad 直放畫面的尺寸：停，不要硬裁 ----------
def odd_size():
    d = dev(Image.new("RGB", (552, 1200)))
    try:
        d.snap()
        check("比例不對的直放圖：丟例外", False, "沒有丟")
    except RuntimeError as e:
        check("比例不對的直放圖：丟例外、訊息說明是比例不對", "比例" in str(e), e)


# ---------- 戰鬥畫面（手動合成：橫放戰鬥圖的直條放大成直放；直放戰鬥沒有實機圖） ----------
def battle_synth():
    for f in ("bond/20261104-224806/ipad/137.png", "coop/ipad_battle_ss_ready.png"):
        src = img(os.path.join(FX, f)).convert("RGB")
        x0, y0, x1, y1 = D.IPAD_PORTRAIT_RECT
        box = (round(x0 * 838), round(y0 * 1200), round(x1 * 838), 1200)
        big = Image.new("RGB", (838, 1200), (40, 44, 46))
        big.paste(src.resize((box[2] - box[0], box[3] - box[1]), Image.LANCZOS, box=(363, 28, 837, 838)), box[:2])
        d, r = dev(big), dev(src)
        ia, ib = d.look(), r.look()
        a, b = V.load(d.last_png, d.rect), V.load(r.last_png, r.rect)
        la, lb = V.find_labels(a), V.find_labels(b)
        check(f"合成直放 {f}：球號一樣、位置差 < 0.004", bool(lb) and set(la) == set(lb) and all(near(la[k][:2], lb[k][:2], 0.004) for k in lb), (la, lb))
        check(f"合成直放 {f}：路西法槽位一樣", d.lucifer_slots() == r.lucifer_slots(), (d.lucifer_slots(), r.lucifer_slots()))
        check(f"合成直放 {f}：分類一樣", T.classify(ia) == T.classify(ib) == "battle", (T.classify(ia), T.classify(ib)))


# ---------- 查前景時重連過：這一下不送，等下一張截圖（12/22 審查 B） ----------
APP = lambda n: f'snapshot abc · 1 rows (tap: element=#N + snapshot)\n#0 [Application] "{n}"\nfilter: {{}}'


class LiveClient(FakeClient):
    """app＝前景 App；up＝連線在不在；重連後的畫面是 after。hook：查前景時先做的事。"""

    def __init__(self, *imgs, app="怪物彈珠", after=None):
        super().__init__(*imgs)
        self.app, self.after, self.up, self.recs, self.hook, self.asked = app, after, True, 0, None, 0

    def call_tool(self, name, args=None):
        self.asked += 1
        if self.hook:
            h, self.hook = self.hook, None
            h()
        if not self.up:
            raise RuntimeError("released")
        return APP(self.app)

    def status(self):
        return {"drivable": self.up}

    def ensure_drivable(self):
        self.up, self.recs = True, self.recs + 1
        if self.after is not None:
            self.imgs = [self.after]
        return {"drivable": True}


def live(*imgs, name="ipad", **kw):
    d = dev(*imgs, name=name)
    d.c, d.guard_app = LiveClient(*imgs, **kw), True
    return d


def reconnect_blocks():
    pim, phone = p_img("03_lib_filter"), Image.new("RGB", (552, 1200))
    acts = {"點擊": lambda d: d.tap(0.3, 0.6, "測試"), "拉弓": lambda d: d.drag((0.5, 0.45), (0.7, 0.6), 455, "測試")}
    for what, act in acts.items():
        d = live(LAND, after=pim)
        d.snap()
        d.c.up = False
        r = act(d)
        check(f"iPad {what}：查前景時重連過 -> 這一下不送（重連中可能已經轉方向）", d.c.recs == 1 and d.c.sent == [] and r in (None, False), (d.c.recs, d.c.sent, r))
        check(f"iPad {what}：有寫日誌", any("重連" in m and "沒有送出" in m for m in d.logs), d.logs)
        act(d)
        check(f"iPad {what}：還沒重新截圖，再叫一次也不送", d.c.sent == [], d.c.sent)
        d.snap(), d.snap()                 # 第一張發現轉方向（照規則不送），第二張方向一樣
        act(d)
        want = fresh(pim, (0.3, 0.6) if what == "點擊" else (0.5, 0.45))
        check(f"iPad {what}：重新截圖後照新的方向送", len(d.c.sent) == 1 and near(d.c.sent[0][1:3], want, 1e-9), (d.c.sent, want))
    d = live(LAND)
    d.snap()
    d.c.up = False
    d.tap(0.3, 0.6, "測試")
    d.snap()
    d.tap(0.3, 0.6, "測試")
    check("重連後方向沒變：下一張截圖後就照常送", d.c.recs == 1 and len(d.c.sent) == 1, d.c.sent)
    d = live(phone, name="main16pm")
    d.snap()
    d.c.up = False
    d.tap(0.3, 0.6, "測試")
    n = len(d.c.sent)
    d.snap()
    d.tap(0.3, 0.6, "測試")
    check("主手機開著前景檢查時也一樣（重連後畫面是舊的）", n == 0 and d.c.sent == [("tap", 0.3, 0.6)], (n, d.c.sent))
    # 點擊本身失敗而重連：看過下一張畫面之前不再送
    d = live(LAND)
    d.snap()
    d.c.tap = lambda x, y: (_ for _ in ()).throw(RuntimeError("斷線"))
    d.tap(0.3, 0.6, "測試")
    del d.c.tap
    d.tap(0.3, 0.6, "測試")
    n = len(d.c.sent)
    d.snap()
    d.tap(0.3, 0.6, "測試")
    check("點擊失敗而重連：重新截圖前不再送、截圖後照常", n == 0 and len(d.c.sent) == 1, (n, d.c.sent))


# ---------- 查前景的途中才發現轉方向（12/22 審查 C） ----------
def turned_during_check():
    pim = p_img("03_lib_filter")
    png = os.path.join(TMP, "g_turn.png")
    for what, act in (("點擊", lambda d: d.tap(0.2, 0.5, "測試")), ("拉弓", lambda d: d.drag((0.2, 0.5), (0.5, 0.6), 455, "測試"))):
        for n, more in ((1, "一張"), (2, "兩張（方向已經穩定，但這一下的座標是照舊方向算的）")):
            d = live(LAND, pim)
            d.snap()
            real = d.in_game

            def in_game(d=d, real=real, n=n):       # 查完前景、送出之前，別處（例如驗證圖）截到了直放的圖
                ok = real()
                d.guard_app = False
                for _ in range(n):
                    d.gauge_snap(png)
                d.guard_app = True
                return ok

            d.in_game = in_game
            r = act(d)
            check(f"{what}：查前景的途中多了{more}直放的圖 -> 不送", d.c.sent == [] and r in (None, False), (d.c.sent, r))
    # 方向狀態在 lock 裡更新：別人握著 lock 時，截圖不能偷改；也不會死鎖
    for how in ("snap", "gauge_snap"):
        d = live(LAND, pim)
        d.snap()
        seen = []
        real = d._note_shot if hasattr(d, "_note_shot") else None
        if real:
            d._note_shot = lambda im, d=d, real=real, seen=seen: (seen.append(d.lock.locked()), real(im))[1]
        t = threading.Thread(target=(d.snap if how == "snap" else lambda: d.gauge_snap(png)), daemon=True)
        t.start()
        t.join(10)
        check(f"{how}：方向在 lock 裡更新，而且沒有死鎖", not t.is_alive() and seen == [True] and d._portrait is True, (t.is_alive(), seen))
    # 截圖失敗重連再截（_retry 在 lock 裡）也不會死鎖
    d = live(LAND, after=pim)
    d.snap()
    bad = [1]
    real_get = d.c.get_screenshot_image
    d.c.get_screenshot_image = lambda: (_ for _ in ()).throw(RuntimeError("x")) if bad and bad.pop() else real_get()
    t = threading.Thread(target=d.snap, daemon=True)
    t.start()
    t.join(10)
    n = len(d.c.sent)
    d.tap(0.2, 0.5, "測試")
    blocked = len(d.c.sent) == n
    d.snap()
    d.tap(0.2, 0.5, "測試")
    check("截圖重連後發現轉方向：不死鎖、那一張不送、下一張照新方向送", not t.is_alive() and blocked and len(d.c.sent) == 1
          and near(d.c.sent[0][1:], fresh(pim, (0.2, 0.5)), 1e-9), (t.is_alive(), blocked, d.c.sent))


# ---------- 訓練冒險、刷羈絆的 iPad 也開前景檢查（12/22 審查 A） ----------
class Clock:
    """假時鐘：sleep 只把時間往前撥。"""

    def __init__(self):
        self.t = 1_000_000.0

    def time(self):
        self.t += 0.05
        return self.t

    def sleep(self, s):
        self.t += s

    def __getattr__(self, k):
        return getattr(__import__("time"), k)


def guard_on():
    import farm_bond as FB
    import farm_training as FT
    import msctl
    from ms.core import runner as R
    names = ("ipad", "main16pm", "iphone8")
    want = {"ipad": True, "main16pm": False, "iphone8": False}

    def fakes():
        return {n: types.SimpleNamespace(name=n, guard_app=False, can_switch=n == "iphone8", close=lambda: None,
                                         front_app=lambda **k: D.GAME_APP) for n in names}      # farm_bond 開主手機後先看前景是不是遊戲

    old, argv = {}, sys.argv

    def patch(mod, **kw):
        for k, v in kw.items():
            old[(mod, k)] = getattr(mod, k)
            setattr(mod, k, v)

    seen = {}
    grab = lambda dev, *a: seen.__setitem__(dev.name, dev.guard_app)
    nolog = lambda *a, **k: None
    try:
        devs = fakes()
        patch(R, open_devices=lambda ns, log, task="": [devs[n] for n in ns], sync_before=nolog)
        patch(FT, log=nolog, STOPFILE=os.path.join(TMP, "t.stop"), small_loop=grab, single_loop=grab,
              battle_review=types.SimpleNamespace(log_batch=nolog))
        sys.argv = ["farm_training.py", "--devices", ",".join(names), "--once"]
        FT.main()
        check("farm_training：只有 iPad 打開前景檢查，主手機、小帳不變", seen == want, seen)
        seen.clear()
        devs2 = fakes()
        c = dict(FB.cfg(), mode="auto", small_devices=["iphone8"])
        c["devices"] = {"ipad": {"role": "host", "slots": [1]}, "main16pm": {"role": "main", "slots": [2]}, "iphone8": {"role": "small", "slots": [3]}}
        patch(FB, log=nolog, STOPFILE=os.path.join(TMP, "b.stop"), STATUS=os.path.join(TMP, "status.json"), set_status=nolog, cfg=lambda: c,
              small_reachable=lambda n: True, open_device=lambda n, log, task="", **k: devs2[n], small_loop=grab, host_loop=grab, main_loop=grab,
              battle_review=types.SimpleNamespace(log_batch=nolog),
              subprocess=types.SimpleNamespace(run=lambda *a, **k: types.SimpleNamespace(returncode=1, stdout="")))
        patch(msctl, sync_pending=lambda **k: 0)
        sys.argv = ["farm_bond.py"]
        FB.main()
        check("farm_bond：iPad、主手機都打開前景檢查，小帳不變", seen == dict(want, main16pm=True), seen)
    finally:
        sys.argv = argv
        FB.STOP.set()                      # 收掉 main 開的看門執行緒
        for (mod, k), v in old.items():
            setattr(mod, k, v)


def away_stops():
    """iPad 停在別的 App：兩條流程都要在有限的時間內停下（或只等），一下都不送。"""
    import farm_bond as FB
    import farm_training as FT
    from ms.battle import loop as BL2
    I = lambda t, x, y: {"text": t, "x": x, "y": y}
    other = [I("購物清單", 0.3, 0.1), I("牛奶", 0.2, 0.3), I("雞蛋", 0.2, 0.4)]
    pages = {"別的 App": lambda k: other, "別的 App 有「OK」": lambda k: other + [I("OK", 0.5, 0.6)],
             "內容一直變的 App 有「OK」": lambda k: other + [I("OK", 0.5, 0.6), I(f"第 {k} 則", 0.3, 0.5)],
             "內容一直變、像選單頁的 App": lambda k: [I("主選單", 0.09, 0.97), I("商店", 0.42, 0.97), I(f"第 {k} 則", 0.3, 0.5)],
             "iOS 主畫面": lambda k: [I("App Store", 0.3, 0.3), I("相機", 0.6, 0.3), I("設定", 0.3, 0.5)]}
    blank = Image.new("RGB", (1200, 838))
    old = (BL2.time, FB.time, FB.log, FB.set_status)
    FB.log = FB.set_status = lambda *a, **k: None
    stop0 = (FB.STOP, FT.STOP.is_set())
    FB.STOP = threading.Event()
    keep = D.Device.keep
    D.Device.keep = lambda self, tag: ""
    try:
        for what, page in pages.items():
            for flow in ("訓練冒險", "刷羈絆房主"):
                d = live(blank, app="備忘錄")
                d.look = lambda d=d, page=page, n=[0]: (n.__setitem__(0, n[0] + 1), setattr(d, "looks", n[0]), page(n[0]))[2]
                ck = Clock()
                BL2.time = FB.time = ck
                t0, FB.STOP = ck.t, threading.Event()
                FT.STOP.clear()
                try:
                    if flow == "訓練冒險":
                        FT.play_stage(d, {"key": "device:ipad"}, "", stopped_fn=lambda: d.looks > 20000 if hasattr(d, "looks") else False, log_fn=lambda *_: None)
                    else:
                        FB.play_round(d, "host", [1, 2], 2, my_name="K2")
                    why = "沒有停"
                except BL2.RoundFailed as e:
                    why = str(e)
                except FB.RoundFailed as e:
                    why = str(e)
                check(f"{flow}、{what}：一下都不送、{round(ck.t - t0)} 秒（看 {d.looks} 張）後停下（{why[:28]}）",
                      d.c.sent == [] and why not in ("沒有停", "已停止") and ck.t - t0 <= 1900 and d.looks < 20000, (d.c.sent[:3], why, ck.t - t0, d.looks))
    finally:
        BL2.time, FB.time, FB.log, FB.set_status = old
        FB.STOP = stop0[0]
        FT.STOP.set() if stop0[1] else FT.STOP.clear()
        D.Device.keep = keep


# guard_on 放最後：farm_bond.main 開的看門執行緒會讀 FB.STOP／FB.time，不能和換掉它們的 away_stops 重疊
for fn in (classify_same, small_text, pixels_same, taps_land_on_buttons, drag_geometry, landscape_same, turned, gauge_snap, odd_size, battle_synth,
           reconnect_blocks, turned_during_check, away_stops, guard_on):
    print(f"— {fn.__name__} —")
    section(fn)
print("\nALL TESTS PASSED" if not FAILS else f"\n{len(FAILS)} FAILED")
sys.exit(1 if FAILS else 0)
