"""
iPhone 8、iPad 幫手頁新版（2026-12-22）：上面多了「小幫手角色」「自動編組隊伍」，「大家的過關怪物」被推出第一屏，要先往下捲；
頁面下方有浮動的「已過關怪物」鈕，點幫手不能壓到它。只重播畫面，不碰手機。

樣本 tools/fixtures/helper_fold_1222/（12/22 實機，「於絕望之闇睜開的咒眼」超究極•兵）：
- <裝置>_first：剛進幫手頁；<裝置>_fold1：捲 (0.5,0.80)->(0.5,0.50) 一次後。iPhone 8 實點 (0.45,0.763) 進了隊伍頁。
- iPad 是直放截圖用 devices.ipad_landscape 換成橫放規格後存的（腳本實際看到的圖）；.vision.json 是截圖座標，要套 rect。
  ipad_fold1 的 OCR 把「階級：780」讀成「階級：：780」（JPG 才會；原本的 PNG 讀對），留著當測試。
- ipad_kept／ipad_kept_stop：遊戲記住上次的捲動位置，換一關打開停在清單下面、一個標題都沒有（kept_stop 是實機驗收停下的那張）；
  ipad_kept_up：ipad_kept 往上拖 (0.5,0.50)->(0.5,0.80) 一次後。
舊版幫手頁：tools/fixtures 裡其他沒有這顆鈕的真實畫面。

用法：python3 tools/test_helper_fold_1222.py
"""
import glob
import json
import os
import re
import sys
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from ms.core import devices as D  # noqa: E402
from ms.screens import common as S, event as E, library as L, training as T  # noqa: E402

FX = os.path.join(HERE, "fixtures")
# 「已過關怪物」鈕（遊戲座標 x0, y0, x1, y1），下面從圖重量一次核對
BTN = {"iphone8": (0.2453, 0.8621, 0.7533, 0.9048), "ipad": (0.2447, 0.8568, 0.7532, 0.9000)}
FIRST = {"iphone8": ("781", 0.763), "ipad": ("780", 0.813)}      # 捲一次後該點的那一位、點擊 y
NEW = ("iphone8", "ipad")
FAILS = []


def check(name, ok, info=""):
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  -> {str(info)[:400]}"))
    if not ok:
        FAILS.append(name)


def load(rel, dev=None):
    with open(os.path.join(FX, rel), encoding="utf-8") as f:
        it = json.load(f)
    return D.Device.to_game(SimpleNamespace(rect=D.PROFILES[dev]["rect"]), it) if dev else it


def at(a, x, y, tol=0.001):
    return a["kind"] == "tap" and abs(a["x"] - x) <= tol and abs(a["y"] - y) <= tol


brief = lambda acts: [(a["kind"], a.get("y"), a["why"]) for a in acts]
is_rank = lambda i: re.match(r"^階級[:：]*\d", S.norm(i["text"]))
mem = lambda dev: {"dev": dev, "acc": {}}
PAGE = {(d, n): load(f"helper_fold_1222/{d}_{n}.vision.json", d) for d in NEW for n in ("first", "fold1")}

for d in NEW:
    F0, F1, btn = PAGE[d, "first"], PAGE[d, "fold1"], BTN[d]
    # ---------- 鈕的位置（從圖量） ----------
    x0, y0, x1, y1 = D.PROFILES[d]["rect"]
    for n in ("first", "fold1"):
        a = np.asarray(Image.open(os.path.join(FX, "helper_fold_1222", f"{d}_{n}.jpg")).convert("RGB")).astype(int)
        H, W = a.shape[:2]
        g = a[round(y0 * H):round(y1 * H), round(x0 * W):round(x1 * W)]
        h, w = g.shape[:2]
        blue = (g[..., 2] > 110) & (g[..., 2] - g[..., 0] > 70)
        ys = np.where(blue[int(0.84 * h):int(0.915 * h), int(0.3 * w):int(0.7 * w)].mean(1) > 0.5)[0] + int(0.84 * h)
        xs = np.where(blue[int(0.873 * h):int(0.888 * h)].mean(0) > 0.5)[0]
        got = (xs.min() / w, ys.min() / h, (xs.max() + 1) / w, (ys.max() + 1) / h)
        check(f"{d} {n}：「已過關怪物」鈕的範圍和 BTN 一樣（差 ≤ 0.003）", all(abs(p - q) <= 0.003 for p, q in zip(got, btn)), got)

    # ---------- 先捲一次，再選「大家的過關怪物」第一位 ----------
    check(f"{d}：兩張都認成選擇幫手（訓練、活動、書庫）", all(m.classify(x) == "helper" for m in (T, E, L) for x in (F0, F1)))
    m = mem(d)
    acts = [T.helper_step(F0, m) for _ in range(4)]
    check(f"{d}：第一屏看不到「大家的過關怪物」-> 等 3 張後往下捲 (0.5,0.80)->(0.5,0.50)",
          [a["kind"] for a in acts] == ["wait"] * 3 + ["swipe"] and acts[3]["from"] == (0.5, 0.80) and acts[3]["to"] == (0.5, 0.50), brief(acts))
    acts = [T.helper_step(F1, m) for _ in range(2)]
    who, y = FIRST[d]
    check(f"{d}：捲完先等一張，再點第一位別人的幫手（階級 {who}）(0.45, {y})",
          acts[0]["kind"] == "wait" and at(acts[1], 0.45, y, 0.0015) and who in acts[1]["why"], brief(acts))
    m = {"acc": {"dev": d}}
    acts = [T.helper_step(F0, m) for _ in range(4)]
    check(f"{d}：書庫（裝置名在 acc 裡）也一樣會捲", acts[3]["kind"] == "swipe", brief(acts))
    m = mem(d)
    kinds = [T.helper_step(F0, m)["kind"] for _ in range(14)]
    check(f"{d}：捲 2 次還是看不到 -> 停，不會一直捲", kinds == ["wait", "wait", "wait", "swipe", "wait"] * 2 + ["wait"] * 3 + ["stop"], kinds)

    # ---------- 不壓到「已過關怪物」鈕（改過數字：把別人那幾位上下移，其他照真實畫面） ----------
    head = S.find(F1, "大家的過關怪物")["y"]
    bad, taps = [], []
    for k in range(int(head * 1000) + 31, 990):
        page = [dict(i, y=k / 1000) if is_rank(i) else i for i in F1]
        for opts in ({}, {"helper_fold": 1}):
            a = T.helper_step(page, dict(mem(d), **opts))
            if a["kind"] == "tap":
                taps.append(a["y"])
                if a["y"] >= btn[1]:
                    bad.append((k / 1000, a["y"]))
    top = max(taps, default=0)
    check(f"{d}：幫手在標題下面～y 0.99 逐格移動，沒有一次點到鈕上或鈕下面", taps and not bad, bad[:5])
    check(f"{d}：最低的點擊離鈕的上緣 ≥ 0.01，而且 0.84 以上照點", btn[1] - top >= 0.01 and top >= 0.84, top)
    page = [dict(i, y=0.835) if is_rank(i) else i for i in F1]
    a = T.helper_step(page, mem(d))
    check(f"{d}：只剩會壓到鈕的那一位 -> 停、不點，原因有寫「已過關怪物」鈕", a["kind"] == "stop" and "「已過關怪物」鈕" in a["why"], a)
    a = T.helper_step([i for i in page if S.norm(i["text"]) != "已過關怪物"], dict(mem(d), helper_fold=1))
    check(f"{d}：改過文字，這一張沒讀到鈕、但已經捲過（知道是新版頁）-> 一樣不點", a["kind"] == "stop", a)

# ---------- iPhone XS（12/16 樣本 xs_1216，頁面已經有這顆鈕）：同一套規則 ----------
XS_BTN = (0.8415, 0.8760)
_a = np.asarray(Image.open(os.path.join(FX, "xs_1216", "event_helper_scrolled.jpg")).convert("RGB")).astype(int)
_h, _w = _a.shape[:2]
_b = (_a[..., 2] > 110) & (_a[..., 2] - _a[..., 0] > 70)
_ys = np.where(_b[int(0.8 * _h):int(0.9 * _h), int(0.3 * _w):int(0.7 * _w)].mean(1) > 0.5)[0] + int(0.8 * _h)
check("XS：「已過關怪物」鈕的 y 範圍和量的一樣（差 ≤ 0.003）", abs(_ys.min() / _h - XS_BTN[0]) <= 0.003 and abs((_ys.max() + 1) / _h - XS_BTN[1]) <= 0.003,
      (_ys.min() / _h, (_ys.max() + 1) / _h))
X0, X1 = load("xs_1216/event_helper.vision.json"), load("xs_1216/event_helper_scrolled.vision.json")
m = mem("iphonexs")
acts = [T.helper_step(X0, m) for _ in range(4)] + [T.helper_step(X1, m) for _ in range(2)]
check("XS：捲一次、等一張後照舊點第一位（階級：781）(0.45, 0.644)", [a["kind"] for a in acts] == ["wait"] * 3 + ["swipe", "wait", "tap"]
      and at(acts[5], 0.45, 0.644) and "781" in acts[5]["why"], brief(acts))


def xs_tap(y, items=X1, **opts):
    """別人的幫手都在 y 的時候會怎麼做（改過數字，其他照真實畫面）。"""
    return T.helper_step([dict(i, y=y) if is_rank(i) else i for i in items], dict(mem("iphonexs"), **opts))


taps = [a["y"] for a in (xs_tap(k / 1000, **o) for k in range(570, 990) for o in ({}, {"helper_fold": 1})) if a["kind"] == "tap"]
check("XS 有鈕的頁：逐格移動沒有一次點到鈕上或鈕下面，最低的離鈕上緣 0.01～0.015", taps and 0.01 <= XS_BTN[0] - max(taps) <= 0.015, max(taps, default=0))
a = xs_tap(0.815)
check("XS：要點 0.850（在鈕上）-> 停、不點", a["kind"] == "stop" and "「已過關怪物」鈕" in a["why"], a)
xs_old = [i for i in X1 if S.norm(i["text"]) != "已過關怪物"]           # 改過文字：沒有鈕＝舊版頁
check("XS 沒有鈕、也沒捲過（舊版頁）：門檻維持 0.88——0.850／0.879 照點、0.881 停",
      at(xs_tap(0.815, xs_old), 0.45, 0.850) and at(xs_tap(0.844, xs_old), 0.45, 0.879) and xs_tap(0.846, xs_old)["kind"] == "stop",
      [xs_tap(y, xs_old) for y in (0.815, 0.844, 0.846)])
check("XS 沒讀到鈕、但已經捲過（新版頁）：要點 0.850 -> 停", xs_tap(0.815, xs_old, helper_fold=1)["kind"] == "stop", xs_tap(0.815, xs_old, helper_fold=1))
a = T.helper_step(load("xs_1216/helper.vision.json"), mem("iphonexs"))
check("XS 舊版幫手頁真實畫面（xs_1216/helper，沒有鈕）-> 照舊點第一位（階級：83）(0.45, 0.701)", at(a, 0.45, 0.701) and "83" in a["why"], a)

# ---------- 「已過關怪物」鈕讀錯字也要認得；標題和別的字不能當成鈕（審查者重壓 72 次有 2 次讀錯） ----------
YS = {"iphone8": (0.862, 0.905), "ipad": (0.857, 0.900), "iphonexs": (0.8415, 0.876)}      # 鈕的 y 範圍
BASE = {"iphone8": PAGE["iphone8", "fold1"], "ipad": PAGE["ipad", "fold1"], "iphonexs": X1}


def blocks(d, **btn):
    """鈕那一項改成 btn（文字／位置），幫手放在會壓到鈕的位置（要點 y＝鈕的上緣＋0.005）：會不會停下不點。沒捲過，只靠畫面上的鈕判斷。"""
    y = YS[d][0] + 0.005 - 0.035
    page = [dict(i, y=y) if is_rank(i) else dict(i, **btn) if S.norm(i["text"]) == "已過關怪物" else i for i in BASE[d]]
    a = T.helper_step(page, mem(d))
    return a["kind"] == "stop" and "「已過關怪物」鈕" in a["why"]


for d in YS:
    miss = [t for t in ("已過關怪物", "已過閘怪物", "已遏關怪物", "己過關怪物", "已過關怪物.", "已 過關怪物", "已過關 怪物", "已關怪物", "已過關關怪物") if not blocks(d, text=t)]
    check(f"{d}：鈕讀錯一兩個字（已過閘怪物、已遏關怪物、己過關怪物…）照樣認得", not miss, miss)
    wrong = [t for t in ("大家的過關怪物", "對應關卡怪物", "過關怪物", "怪物", "已過關", "已經看過的那些怪物", "已過關怪物一覽", "其他") if blocks(d, text=t)]
    check(f"{d}：「大家的過關怪物」「對應關卡怪物」等在鈕的位置也不當成鈕", not wrong, wrong)
    y0, y1 = YS[d]
    far = [(k, v) for k, v in (("y", y0 - 0.01), ("y", y1 + 0.01), ("y", 0.633), ("x", 0.25), ("x", 0.75), ("x", 0.42), ("x", 0.58)) if blocks(d, **{k: v})]
    check(f"{d}：同樣的字在鈕的範圍外（上下、左右）不當成鈕", not far, far)
    check(f"{d}：鈕的字在範圍內上下偏一點照樣認得", all(blocks(d, y=v) for v in (y0 + 0.008, (y0 + y1) / 2, y1 - 0.008)))

# ---------- 遊戲記住上次的捲動位置：打開就停在清單下面，先往上捲回頁首（12/22 iPad 第二次驗收停下） ----------
K0, KS, KU = (load(f"helper_fold_1222/ipad_{n}.vision.json", "ipad") for n in ("kept", "kept_stop", "kept_up"))
K8 = load("training/demo/iphone8/121736.vision.json")        # iPhone 8 實機：手動捲到清單下面，一樣沒有標題
UP = ((0.5, 0.50), (0.5, 0.80))
is_up = lambda a: a["kind"] == "swipe" and (a["from"], a["to"]) == UP
is_down = lambda a: a["kind"] == "swipe" and (a["from"], a["to"]) == UP[::-1]


def seq(acts):
    return "".join("U" if is_up(a) else "D" if is_down(a) else {"wait": "w", "tap": "T", "stop": "S"}[a["kind"]] for a in acts)


for n, page in (("ipad_kept", K0), ("ipad_kept_stop", KS)):
    m = mem("ipad")
    acts = [T.helper_step(page, m) for _ in range(2)] + [T.helper_step(KU, m) for _ in range(2)]
    check(f"iPad {n}：連看兩張都沒有標題 -> 往上捲一次、等一張、點「大家的過關怪物」第一位（階級 961）(0.45, 0.795)",
          seq(acts) == "wUwT" and at(acts[3], 0.45, 0.795, 0.0015) and "961" in acts[3]["why"] and "大家的過關怪物" in acts[3]["why"], brief(acts))
for d, page, first, fold1, who in (("iphone8", K8, PAGE["iphone8", "first"], PAGE["iphone8", "fold1"], "781"),
                                   ("ipad", K0, PAGE["ipad", "first"], PAGE["ipad", "fold1"], "780"), ("iphonexs", K8, X0, X1, "781")):
    m = mem(d)
    acts = [T.helper_step(page, m) for _ in range(2)] + [T.helper_step(first, m) for _ in range(5)] + [T.helper_step(fold1, m) for _ in range(2)]
    check(f"{d}：捲回頁首後照原流程（等標題 3 張、往下捲、等一張、點第一位 {who}）", seq(acts) == "wUwwwwDwT" and who in acts[-1]["why"], (seq(acts), brief(acts)[-2:]))
    m = mem(d)
    acts = [T.helper_step(page, m) for _ in range(20)]
    check(f"{d}：一直找不回標題 -> 最多往上捲 3 次，照舊停、一次都不點", seq(acts).rstrip("S") == "wUwUwUwwww"[:len(seq(acts).rstrip("S"))]
          and seq(acts).count("U") == 3 and "T" not in seq(acts) and "D" not in seq(acts) and acts[-1]["kind"] == "stop", seq(acts))
    # 自己往下捲過之後看到一樣的畫面：不可以再往上拉（會上下來回）
    m = mem(d)
    acts = [T.helper_step(first, m) for _ in range(4)] + [T.helper_step(page, m) for _ in range(12)]
    check(f"{d}：自己往下捲過（helper_fold）-> 不往上拉，照舊等、停", "U" not in seq(acts) and seq(acts)[:4] == "wwwD" and acts[-1]["kind"] == "stop", seq(acts))
    a = T.helper_step(page, dict(mem(d), helper_scrolls=1))
    check(f"{d}：自己往下捲過（helper_scrolls）-> 照舊選畫面上第一位別人的，不往上拉", a["kind"] == "tap" and "往下捲後第一位" in a["why"], a)
    # 最壞情況：上下各捲到上限就停
    m, acts, page_i = mem(d), [], page
    for _ in range(40):
        acts.append(T.helper_step(page_i, m))
        page_i = first if is_up(acts[-1]) else page if is_down(acts[-1]) else page_i
    check(f"{d}：往上回到頁首、往下又只剩清單 -> 不會上下來回，捲動總數 ≤ 5 就停", seq(acts).count("U") <= 3 and seq(acts).count("D") <= 2
          and "UD" not in seq(acts).replace("w", "")[2:] and acts[-1]["kind"] == "stop" and "T" not in seq(acts), seq(acts))
m = mem("ipad")
acts = [T.helper_step(K0, m), T.helper_step(KU, m)]
check("只有一張沒讀到標題、下一張就讀到 -> 不捲，直接點", seq(acts) == "wT", seq(acts))
m = mem("ipad")
load_ = [i for i in K0 if not is_rank(i)]
check("改過文字：沒有「階級」（清單還沒載入）-> 不捲，照舊等 3 張後停", seq([T.helper_step(load_, m) for _ in range(4)]) == "wwwS")
m = mem("ipad")
notitle = [i for i in K0 if S.norm(i["text"]) != "選擇幫手"]
check("改過文字：標題列沒有「選擇幫手」-> 不捲，照舊停", seq([T.helper_step(notitle, m) for _ in range(4)]) == "wwwS")
# 記住的位置剛好看得到下面幾區的標題，但「大家的過關怪物」在更上面：只從「大家的過關怪物」挑，所以也要先往上捲
# 改過文字（ipad_kept／iPhone 8 清單圖為底）：在第二位上面加一個下面分區的標題
def with_head(page, word):
    ys = sorted(i["y"] for i in page if is_rank(i))
    return page + [{"text": word, "x": 0.495, "y": round(ys[1] - 0.04, 3)}]


for d, page, top, y in (("ipad", K0, KU, 0.795), ("iphone8", K8, PAGE["iphone8", "fold1"], 0.763), ("iphonexs", K8, X1, 0.644)):
    for word in ("對應關卡怪物", "其他"):
        low = with_head(page, word)
        m = mem(d)
        acts = [T.helper_step(low, m) for _ in range(3)] + [T.helper_step(top, m)]
        check(f"{d}：停在看得到「{word}」的位置 -> 先往上捲，點「大家的過關怪物」第一位", seq(acts) == "wUwT" and "大家的過關怪物" in acts[3]["why"]
              and at(acts[3], 0.45, y, 0.0015), (seq(acts), brief(acts)[-1:]))
        # 三次都捲不到頁首：和之前一樣選看得到的那一區第一位
        m = mem(d)
        acts = [T.helper_step(low, m) for _ in range(11)]
        a = T._helper_scroll_up
        T._helper_scroll_up = lambda items, mem_: None
        try:
            m = mem(d)
            was = [T.helper_step(low, m) for _ in range(4)]
        finally:
            T._helper_scroll_up = a
        check(f"{d}：往上捲 3 次還是這樣 -> 照舊處理「{word}」（動作和沒有往上捲時相同）", seq(acts) == "wUwUwUwwwwT" and acts[-1] == was[-1], (seq(acts), acts[-1], was[-1]))
        m = mem(d)
        acts = [T.helper_step(PAGE["iphone8", "first"] if d != "ipad" else PAGE["ipad", "first"], m) for _ in range(4)] + [T.helper_step(low, m) for _ in range(5)]
        check(f"{d}：自己往下捲過才看到「{word}」-> 不往上拉", "U" not in seq(acts) and seq(acts)[3] == "D" and acts[-1]["kind"] == "tap", seq(acts))
        # 回到頁首，頁首標記看得到、真的沒有「大家的過關怪物」-> 照原規則退到下一區，不再捲
        mark = [i for i in low if i["y"] > 0.40] + [i for i in PAGE["ipad", "first"] if i["y"] < 0.30] + [{"text": "現在的好友幫手角色", "x": 0.185, "y": 0.405}]
        m = mem(d)
        acts = [T.helper_step(low, m) for _ in range(3)] + [T.helper_step(mark, m) for _ in range(4)]
        check(f"{d}：捲回頁首仍沒有「大家的過關怪物」-> 照原規則選「{word}」第一位，沒有再捲", seq(acts) == "wUwwwwT" and word in acts[-1]["why"], (seq(acts), acts[-1]))
for rel in ("training/live1109/iphone8_helper_no_everyone.vision.json", "training/live1109/iphone8_helper_only_other.vision.json"):
    page = load(rel)
    m = mem("iphone8")
    acts = [T.helper_step(page, m) for _ in range(4)]
    check(f"真的沒有「大家的過關怪物」的舊頁 {os.path.basename(rel)[:-12]}（頁首標記看得到）-> 不捲，照舊第 4 張選下一區", seq(acts) == "wwwT", brief(acts))
for d in ("main16pm", "iphone7", None):
    m = mem(d)
    check(f"{d or '沒給裝置'}：不往上捲，照舊等 3 張後停", seq([T.helper_step(K0, m) for _ in range(4)]) == "wwwS")

# ---------- 舊版幫手頁（沒有這顆鈕）：完全不變 ----------
_o, m = load("training/live1109/iphone8_helper_only_other.vision.json"), mem("iphone8")
a = [T.helper_step(_o, m) for _ in range(4)][-1]
check("iPhone 8 舊版只有「其他」、第一位在 y 0.855（11/09 A02 實機）-> 照舊點 (0.45, 0.890)", at(a, 0.45, 0.890), a)
old = []
for p in sorted(glob.glob(os.path.join(FX, "**", "*.json"), recursive=True)):
    rel = os.path.relpath(p, FX)
    if rel.startswith(("helper_fold_1222", "xs_1216", "ipad_portrait", "bond/ui_1222")):
        continue
    try:
        with open(p, encoding="utf-8") as f:
            it = json.load(f)
    except ValueError:
        continue
    if not (isinstance(it, list) and it and all(isinstance(i, dict) and {"text", "x", "y"} <= set(i) for i in it)):
        continue
    if "/ipad/" in rel:
        it = D.Device.to_game(SimpleNamespace(rect=D.PROFILES["ipad"]["rect"]), it)
    if T.classify(it) == "helper":
        old.append((rel, it))


def run(items, dev):
    m2 = mem(dev)
    return [T.helper_step(items, m2) for _ in range(12)]


now = {(rel, d): run(it, d) for rel, it in old for d in NEW}
keep = (T.HELPER_FOLD_DEVICES, dict(T.HELPER_BTN_MAX))
T.HELPER_FOLD_DEVICES = tuple(d for d in keep[0] if d not in NEW)
for d in NEW:
    T.HELPER_BTN_MAX.pop(d, None)
diff = [(rel, d) for rel, it in old for d in NEW if run(it, d) != now[rel, d]]
# 沒有「大家的過關怪物」、也沒有頁首標記的圖（手動捲過的）現在會先往上捲：原本是等 3 張後停
_mark = lambda it: any(S.find(it, w) for w in ("大家的過關怪物",) + T.HELPER_TOP_MARKS)
bare_ = {rel for rel, it in old if not _mark(it)}
_was = {rel: seq(run(it, d))[:4] for rel, it in old if rel in bare_ for d in NEW}
T.HELPER_FOLD_DEVICES = keep[0]
T.HELPER_BTN_MAX.update(keep[1])
check(f"舊版幫手頁 {len(old)} 張（iPad 的有 {sum('/ipad/' in r for r, _ in old)} 張）× iPhone 8／iPad：看得到「大家的過關怪物」或頁首標記的，動作和加設定之前完全一樣",
      len(old) >= 20 and sum("/ipad/" in r for r, _ in old) >= 3 and not [x for x in diff if x[0] not in bare_], (len(old), diff))
check(f"兩種標題都沒有的 {len(bare_)} 張：原本一律等 3 張後停，現在先往上捲（最多 3 次）、都不點",
      bare_ and set(_was.values()) == {"wwwS"} and all(seq(now[r, d]).startswith("wU") and "T" not in seq(now[r, d]) for r in bare_ for d in NEW),
      (_was, {k: seq(v) for k, v in now.items() if k[0] in bare_}))
for d in ("iphone7", "main16pm", None):
    m = mem(d)
    acts = [T.helper_step(PAGE["iphone8", "first"], m) for _ in range(4)]
    check(f"{d or '沒給裝置'}：照舊等 3 張後停（主手機還沒有新版實機證據，不改）", [a["kind"] for a in acts] == ["wait"] * 3 + ["stop"], brief(acts))

print("\nALL TESTS PASSED" if not FAILS else f"\n{len(FAILS)} FAILED")
sys.exit(1 if FAILS else 0)
