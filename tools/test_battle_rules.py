"""
出手規則（2026-12-01）：每一發都要有依據，沒有輪流角度和盲射。
畫面都是真實截圖（tools/fixtures/training、tools/fixtures/bond）。
"""
import ast
import glob
import json
import math
import os
import sys
import tempfile

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import tempfile as _tf  # noqa: E402
os.environ.setdefault("MS_SHOTS_DIR", _tf.mkdtemp(prefix="ms_shots_"))   # 不寫進真正的 shots.jsonl／runs.jsonl
import ball_tracker as BT  # noqa: E402
import battle_eyes as BE  # noqa: E402
import battle_view as V  # noqa: E402
import bond_devices as D  # noqa: E402
import event_screens as E  # noqa: E402
import farm_training as F  # noqa: E402
import shot_log  # noqa: E402
import tactics as TC  # noqa: E402
import turn_view as TV  # noqa: E402

FX = os.path.join(ROOT, "tools", "fixtures", "training")
shot_log.DIR = tempfile.mkdtemp()             # 測試不寫進真的紀錄
FAILS = []


def check(name, ok, extra=""):
    print(("ok  " if ok else "FAIL"), name, "" if ok else extra)
    if not ok:
        FAILS.append(name)


def img(rel, dev):
    return V.load(os.path.join(FX, rel), D.GAME_RECTS[dev])


# ---------- 輪到誰 ----------
def turn(rel, dev="iphone8", reader=None):      # 單張、沒有前面的畫面
    p = os.path.join(FX, rel)
    return (reader or TV.TurnReader(dev)).read(p, D.GAME_RECTS[dev], F.deck_slot(p, dev))


for rel, want in (("live1125/iphone8_timeout_1124-094055.png", 1), ("live1125/iphone8_timeout_1125-102624.png", 1),
                  ("live1125/iphone8_timeout_1125-103923.png", 4)):
    check(f"{rel[-20:]}：以前整關沒出手的畫面（橘色條認不出）→ 圓牌認得出第 {want} 張",
          F.deck_slot(os.path.join(FX, rel), "iphone8") is None and turn(rel) == (want, "圓牌"), turn(rel))
check("金框卡沒有輪到：不會被當成浮起來（輪到第 3 張）", turn("live1108/iphone8_gold_frame_slot3.png") == (3, "圓牌"))
check("放 SS 時畫面變暗也認得出第 1 張", turn("demo/iphone8/121759.png") == (1, "圓牌"))
check("四張都在原位（敵人回合）→ None", turn("demo/iphone8/121814.png") == (None, ""))
down, q = ("down", 0.95, "圓牌"), ("?", 0.4, "")
rd = TV.TurnReader("iphone8")
check("一開始就認不出的卡（沒看過原位的樣子）→ 橘色條說輪到它也不算", rd.decide([down, q, down, down], 2) == (None, ""))
rd.art[2] = 1
check("看過原位的樣子、這張認不出 → 才用橘色條補", rd.decide([down, q, down, down], 2) == (2, "橘色條") and rd.decide([down, q, down, down], 3) == (None, ""))
check("圓牌說在原位的卡，橘色條不能推翻", rd.decide([down] * 4, 2) == (None, ""))
rd.strip_bad.add(2)
check("這一場橘色條認錯過的卡 → 不再聽它的", rd.decide([down, q, down, down], 2) == (None, ""))
check("兩張都像浮起來 → None，不猜", rd.decide([("up", .9, "圓牌"), ("up", .9, "圓牌"), down, down], 1) == (None, ""))
TF = os.path.join(ROOT, "tools", "fixtures", "turn")
gf, go = os.path.join(TF, "goldframe_ok_clear.png"), os.path.join(TF, "goldframe_ok_opening.png")
check("金框加 OK、四張都在原位（真實）：橘色條說第 2 張，新方法不會聽", F.deck_slot(gf, "iphone8") == 2
      and TV.TurnReader("iphone8").read(gf, D.GAME_RECTS["iphone8"], 2) == (None, ""))
rd = TV.TurnReader("iphone8")
rd.read(go, D.GAME_RECTS["iphone8"], None)
check("同一張，先看過這一場的開場（真實）：還是 None，而且記住橘色條對第 2 張不準",
      rd.read(gf, D.GAME_RECTS["iphone8"], 2) == (None, "") and rd.strip_bad == {2}, rd.strip_bad)
# 果實欄（2026-12-11，tools/fixtures/turn/fruit_1211）：OK 蓋住圓牌時看卡片左下角的果實欄圓框
FF = os.path.join(TF, "fruit_1211")
for name, dev, ok_k, want in (("iphone8_ok_active_slot2", "iphone8", 2, (2, "果實欄")), ("iphone7_ok_active_slot4", "iphone7", 4, (4, "果實欄")),
                              ("main16pm_ok_active_slot4", "main16pm", 4, (4, "果實欄")), ("ipad_ok_active_slot2", "ipad", 2, (2, "果實欄")),
                              ("iphone8_ok_idle_slot2_turn1", "iphone8", 2, (1, "圓牌")), ("main16pm_ok_idle_slot3_turn2", "main16pm", 3, (2, "圓牌")),
                              ("ipad_ok_idle_slot4_turn2", "ipad", 4, (2, "圓牌"))):
    f = os.path.join(FF, name + ".jpg")
    rd = TV.TurnReader(dev)
    st = rd.states(V.load(f, D.GAME_RECTS[dev]))
    got = rd.decide(st)
    what = "輪到它" if want[1] == "果實欄" else f"輪到第 {want[0]} 張（圓牌）"
    check(f"{name}（真實）：第 {ok_k} 張 OK、圓牌認不出，{what}；果實欄說它{'浮起' if want[1] == '果實欄' else '在原位'}",
          got == want and TV.badge_states(V.load(f, D.GAME_RECTS[dev]), dev)[ok_k - 1][0] == "?"
          and st[ok_k - 1][0] == ("up" if want[1] == "果實欄" else "down") and st[ok_k - 1][2] == "果實欄", (got, st))
nf = os.path.join(FX, "live1125", "iphone8_timeout_1124-094055.png")
check("沒有果實欄的卡（真實：第 3 張紅色小龍）→ 果實欄「?」，不猜",
      TV.fruit_states(V.load(nf, D.GAME_RECTS["iphone8"]), "iphone8", (3,))[3][0] == "?")
_ff, _fc = TV.FRUIT_FILE, dict(TV._ftpl)
TV.FRUIT_FILE, _ = os.path.join(tempfile.mkdtemp(), "missing.npz"), TV._ftpl.clear()
_f = os.path.join(FF, "iphone8_ok_idle_slot2_turn1.jpg")
_st = TV.TurnReader("iphone8").states(V.load(_f, D.GAME_RECTS["iphone8"]))
check("果實欄樣板檔不見：不丟例外，圓牌照樣認得出第 1 張、OK 那張變「?」",
      TV.TurnReader("iphone8").read(_f, D.GAME_RECTS["iphone8"]) == (1, "圓牌") and _st[1][0] == "?" and _st[0][2] == "圓牌", _st)
TV.FRUIT_FILE = _ff
TV._ftpl.update(_fc)
_fs = TV.fruit_states
TV.fruit_states = lambda a, dev, slots=(1, 2, 3, 4): {k: ("up", 0.99) for k in slots}
check("圓牌認得出的卡不看果實欄（果實欄全說浮起也推翻不了）",
      turn("live1108/iphone8_gold_frame_slot3.png") == (3, "圓牌"))
TV.fruit_states = _fs
for dev, first in (("iphone8", "121755"), ("ipad", "121437")):
    rd, n, bad = TV.TurnReader(dev), 0, []
    for f in sorted(f for f in glob.glob(os.path.join(FX, "demo", dev, "*.png")) if os.path.basename(f)[:6] >= first):
        k = F.deck_slot(f, dev)
        s, how = rd.read(f, D.GAME_RECTS[dev], k)
        if k:
            n += 1
            if s != k:
                bad.append((os.path.basename(f), k, s))
    check(f"{dev} 整場示範：原方法認得出的 {n} 張，新方法都一樣", n >= 30 and not bad, bad)

# ---------- 沒有球號時找球 ----------
def tracker(dev):
    return BE.Eyes(dev, D.GAME_RECTS[dev]).tracker          # 和實戰一樣帶血條面板的位置


def learn(t, a, labels=None, n=BT.OPEN_N):
    return any([t.learn(a, labels or {}) for _ in range(n)])


# 真實連拍（iPhone 8 羅亞，沒有球號，球都停著但有起伏動畫、光暈、繞著轉的齒輪）
OP = os.path.join(ROOT, "tools", "fixtures", "turn", "roa_open")
roa = [V.load(os.path.join(OP, f"f{k:02d}.jpg"), D.GAME_RECTS["iphone8"]) for k in range(5, 20)]
ROA_Y = {1: 843, 2: 918, 3: 854, 4: 850}
bad = []
for i in range(len(roa) - BT.OPEN_N + 1):
    t = tracker("iphone8")
    got = [t.learn(a, {}) for a in roa[i:i + BT.OPEN_N]]
    if got != [False] * (BT.OPEN_N - 1) + [True]:
        bad.append((i, got, t.why))
        continue
    for k, a in enumerate(roa):
        g = t.see(a, {})
        if set(g) != {1, 2, 3, 4} or any(abs(g[n][0] - BT.OPEN_X[n - 1]) * 750 > 6 or abs(g[n][1] * 1334 - y) > 12 for n, y in ROA_Y.items()):
            bad.append((i, k, g))
check(f"真實連拍：從任何一張開始，剛好第 {BT.OPEN_N} 張記住，四顆在每一張都找得到、位置都對", not bad, bad[:3])
check("真實連拍：這幾張單看時，第 2 顆的高度會跳（所以要用中間值）",
      max(abs(BT.opening_y(a)[2] - 918) for a in roa) > 25 and all(abs(BT.opening_y(a, 977)[2] - 918) <= 12 for a in roa))
t = tracker("iphone8")
check("舊規則剛好會通過的兩張（f16、f17，第 2 顆會記成血條）→ 兩張不夠，不記", not t.learn(roa[11], {}) and not t.learn(roa[12], {}) and not t.tpl, t.why)
moved = [a.copy() for a in roa[:BT.OPEN_N]]
moved[-1][760:980, 250:340] = roa[4][736:956, 250:340]          # 最後一張的第 2 顆往下 24 px
t = tracker("iphone8")
check("五張裡有一張某顆球移開了 24 px → 球還在動，不記", not any(t.learn(a, {}) for a in moved) and "第 2 顆" in t.why, t.why)
changed = [a.copy() for a in roa[:BT.OPEN_N]]
noise = np.random.default_rng(1).integers(0, 256, (16, 18, 3)).repeat(5, 0).repeat(5, 1)
changed[2][895:975, 252:342] = (changed[2][895:975, 252:342] * 0.4 + noise * 0.6).astype("int16")       # 第 2 顆的位置沒變、樣子只剩四成像
t = tracker("iphone8")
check("五張裡有一張某顆球位置一樣、樣子很不同 → 不記（只有相似度擋得住）", not any(t.learn(a, {}) for a in changed) and not t.tpl
      and "最不像 0.5" in t.why and "最多移動 6 px" in t.why, t.why)
covered = [a.copy() for a in roa[:BT.OPEN_N]]
covered[1][800:900, 100:200] = (covered[1][800:900, 100:200] * 0.5 + 120).astype("int16")      # 第 1 顆被白光蓋住
t = tracker("iphone8")
check("五張裡有一張某顆球被白光蓋住 → 不記", BT.solid(covered[1], ROA_Y) < BT.SOLID <= BT.solid(covered[0], ROA_Y)
      and not any(t.learn(a, {}) for a in covered) and "沒有都看到球" in t.why, (BT.solid(covered[1], ROA_Y), t.why))
gear = [a.copy() for a in roa[:BT.OPEN_N]]
gear[-1][904:962, 105:193] = 255 * (np.indices((58, 88)).sum(0)[..., None] // 2 % 2)          # 只有最後一張，第 1 顆下面多了很花的東西
t = tracker("iphone8")
got = any([t.learn(a, {}) for a in gear])
g = t.see(roa[0], {})
check("只有最後一張旁邊有東西 → 高度照中間值，不會被那一張帶走",
      abs(BT.opening_y(gear[-1], 977)[1] - 843) > 30 and got and 1 in g and abs(g[1][1] * 1334 - 843) <= 12, (BT.opening_y(gear[-1], 977)[1], t.why, g))
t = tracker("iphone8")
[t.learn(a, {}) for a in roa[:3]]
check("畫面尺寸變了 → 重新收集", not t.learn(roa[3][:1300], {}) and "1／5" in t.why, t.why)
t = tracker("iphone8")
[t.learn(a, {}) for a in roa[:4]]
t.restart()
check("收集到一半中斷過 → 要重新收集五張", not t.learn(roa[4], {}) and "1／5" in t.why, t.why)
e = BE.Eyes("iphone8", D.GAME_RECTS["iphone8"])
e.tracker.learn(roa[0], {})
e.interrupt()
check("暫停或離開遊戲 → 收集到一半的開場也清掉", e.tracker._open == [])
full = {n: (BT.OPEN_X[n - 1], y / 1334, 1.0) for n, y in ROA_Y.items()}
t = tracker("iphone8")
check("四個球號都看得到 → 兩張就夠", not t.learn(roa[0], full) and t.learn(roa[1], full))
t = tracker("iphone8")
check("只看得到三個球號 → 還是要五張", not any(t.learn(a, {n: full[n] for n in (1, 2, 3)}) for a in roa[:4]) and t.learn(roa[4], {}))
jump = {**full, 2: (BT.OPEN_X[1], (918 - 30) / 1334, 1.0)}
t = tracker("iphone8")
check("球號的高度兩張差很多 → 還在動，不記", not t.learn(roa[0], full) and not t.learn(roa[1], jump) and "球號" in t.why, t.why)

t8 = tracker("iphone8")
a0 = img("demo/iphone8/121755.png", "iphone8")
check("開場張數不夠還不記（怕球還在動）", not learn(t8, a0, n=BT.OPEN_N - 1) and not t8.tpl)
check("張數夠、都一樣才記住四顆球", t8.learn(a0, {}) is True and len(t8.tpl) == 4 and t8.twins == [])
want = {"121801": {1: (0.86, 0.26), 2: (0.51, 0.69), 3: (0.56, 0.64), 4: (0.80, 0.63)},       # 2026-12-01 逐顆看圖核對過
        "121822": {1: (0.89, 0.14), 2: (0.91, 0.28), 4: (0.95, 0.63)},
        "121831": {1: (0.89, 0.14), 2: (0.91, 0.28), 3: (0.14, 0.39), 4: (0.95, 0.63)},
        "121840": {1: (0.52, 0.13), 2: (0.44, 0.34), 4: (0.64, 0.42)}}
for name, w in want.items():
    g = t8.see(img(f"demo/iphone8/{name}.png", "iphone8"), {})
    check(f"沒有球號的帳號 {name}：找到的球都對（換關、換背景也一樣）",
          set(g) == set(w) and all(abs(g[n][0] - x) < 0.02 and abs(g[n][1] - y) < 0.02 for n, (x, y) in w.items()), g)
tp = tracker("ipad")
ai = img("demo/ipad/121437.png", "ipad")
learn(tp, ai)
check("iPad 第 2、4 顆是同一隻角色 → 分不出來，寫明原因", tp.twins == [[2, 4]] and "2、4" in tp.why, (tp.twins, tp.why))
# 記到一半出錯（2026-12-01 審查重現）：不能留下「記好了、但不知道哪幾顆是同角色」的狀態
te, _ncc = tracker("ipad"), BT._ncc
learn(te, ai, n=BT.OPEN_N - 1)
BT._ncc = lambda p, t: 1 / 0
try:
    te.learn(ai, {})
    broke = False
except ZeroDivisionError:
    broke = True
BT._ncc = _ncc
check("分組時出錯 → 一顆都不留，不會當成記好了", broke and not te.tpl and te.twins == [], (broke, list(te.tpl), te.twins))
ok_next = te.learn(ai, {})
g = te.see(img("demo/ipad/121452.png", "ipad"), {})
check("出錯後下一張重新記 → 還是知道第 2、4 顆是同角色，不會認錯第 2、4 顆", ok_next and te.twins == [[2, 4]] and not {2, 4} & set(g), (te.twins, g))
wrong, got_n = [], set()
for f in sorted(glob.glob(os.path.join(FX, "demo", "ipad", "*.png"))):
    n = os.path.basename(f)[:6]
    if "121441" <= n <= "121539":
        b = V.load(f, D.GAME_RECTS["ipad"])
        lab = V.find_labels(b)
        for k, v in tp.see(b, {}).items():          # 找的時候不給球號，再用球號對答案
            got_n.add(k)
            if k in lab and (abs(v[0] - lab[k][0]) > 0.04 or abs(v[1] - lab[k][1]) > 0.04):
                wrong.append((n, k, v, lab[k]))
check("iPad 整場：找到的球和球號都對得上，沒有認成別顆", not wrong, wrong)
check("同角色的兩顆（2、4）從頭到尾都不認，只認 1、3", got_n == {1, 3}, got_n)
lab1 = {1: (0.86, 0.26, 0.9)}
g = t8.see(img("demo/iphone8/121801.png", "iphone8"), lab1)
check("已經有球號的球不再用樣子找，也不會有別顆配到同一個地方", 1 not in g and all(abs(v[0] - .86) > .04 or abs(v[1] - .26) > .04 for v in g.values()), g)
tn = tracker("ipad")
mid = img("demo/ipad/121502.png", "ipad")
check("球已經不在開場位置 → 不記（不會把戰鬥中途當成開場）",
      not learn(tn, mid, V.find_labels(mid)) and not tn.tpl)
tm, ms = tracker("main16pm"), V.load(os.path.join(ROOT, "tools", "fixtures", "reizetsu", "26_boss1_start.png"), D.GAME_RECTS["main16pm"])
check("王戰開始（真實，球號在別的地方）→ 不是開場，不記", not learn(tm, ms, V.find_labels(ms)) and not tm.tpl, tm.why)
tm, ms = tracker("main16pm"), V.load(os.path.join(ROOT, "tools", "fixtures", "bond", "20261104-224806", "main16pm", "157.png"), D.GAME_RECTS["main16pm"])
low = BT.solid(ms, BT.opening_y(ms, tm.panel))
check("隊友正在拉第 1 顆、特效把球蓋住（真實，分數 26 左右）→ 不記", 24 < low < BT.SOLID and not learn(tm, ms) and not tm.tpl, (low, tm.why))
lows = [BT.solid(a, BT.opening_y(a, 977)) for a in roa]
check("球都看得到的開場（真實連拍）都過得了門檻", min(lows) >= BT.SOLID and min(lows) < BT.SOLID + 3, lows)
tm = tracker("iphone8")
check("畫面其他條件都過，只有一個球號不在開場位置 → 不記，之前收集的也不算",
      not any([tm.learn(a, {}) for a in roa[:4]]) and not tm.learn(roa[4], {3: (0.50, 0.64, 1.0)}) and "不在開場位置" in tm.why
      and not tm.learn(roa[5], {}) and "1／5" in tm.why, tm.why)
g = t8.see(img("demo/iphone8/121801.png", "iphone8"), {3: (0.86, 0.26, 0.9)})
check("那個地方已經看到別顆的球號 → 不會再把另一顆配到同一個地方", 1 not in g, g)
for n in ("121820", "121854", "121831", "121846", "121807"):
    tt, im = tracker("iphone8"), img(f"demo/iphone8/{n}.png", "iphone8")
    check(f"打到一半的畫面 {n}（沒有球號，畫面沒動）→ 四個開場位置沒有都看到球，不記", not learn(tt, im) and not tt.tpl, tt.why)
mids = [f for f in sorted(glob.glob(os.path.join(FX, "demo", "iphone8", "*.png"))) if "121801" <= os.path.basename(f)[:6] <= "121900"]
bad = []
for f in mids:
    tt, im = tracker("iphone8"), V.load(f, D.GAME_RECTS["iphone8"])
    if learn(tt, im):
        bad.append(os.path.basename(f))
check(f"同一場開場之後的 {len(mids)} 張，沒有一張會被當成開場", len(mids) > 20 and not bad, bad)
check("沒看過開場 → 找不到球，不猜", BT.Tracker().see(a0, {}) == {})
for n in ("slot1", "slot1b", "slot3"):
    check(f"iPhone 8 單人也有球號的帳號（{n}）→ 樣板讀得到 3 顆以上", len(V.find_labels(img(f"live1111/iphone8_timeout_{n}.png", "iphone8"))) >= 3)

# 球靠近上面的牆（2026-12-01 iPhone 7 停下的那一場，真實）
TOP = lambda n: V.load(os.path.join(ROOT, "tools", "fixtures", "turn", "roa_top", n + ".jpg"), D.GAME_RECTS["iphone7"])
for n, x, y in (("stop_2nd_under_bar", 0.043, 0.145), ("top_clear", 0.216, 0.139), ("corner_clear", 0.045, 0.145)):
    lb = V.find_labels(TOP(n))
    check(f"第 2 顆靠近上面的牆（{n}）→ 球號讀得到，位置對", 2 in lb and abs(lb[2][0] - x) < .006 and abs(lb[2][1] - y) < .006, lb)
for n, k, x, y in (("ipad_1st_top", 1, 0.831, 0.107), ("ipad_2nd_top", 2, 0.705, 0.114)):
    lb = V.find_labels(V.load(os.path.join(ROOT, "tools", "fixtures", "turn", "roa_top", n + ".png"), D.GAME_RECTS["ipad"]))
    check(f"iPad 第 {k} 顆貼著上面的牆（真實）→ 球號讀得到，四顆都在", set(lb) == {1, 2, 3, 4} and abs(lb[k][0] - x) < .006 and abs(lb[k][1] - y) < .006, lb)
tt, ao = tracker("iphone7"), TOP("open")
lo = V.find_labels(ao)
check("開場四個球號都在 → 兩張記住，但只算一個回合，還不能用", len(lo) == 4 and not tt.learn(ao, lo, 1) and tt.learn(ao, lo, 1) and len(tt.looks) == 4 and not tt.tpl, tt.why)
tt.use({n: [dict(x, turns={1, 2}) for x in ls] for n, ls in tt.looks.items()})        # 假設第 2 回合也看過
for n, x, y in (("label_hidden", 0.216, 0.135), ("label_hidden2", 0.173, 0.123)):
    im, lb = TOP(n), V.find_labels(TOP(n))
    if 2 in lb:   # 2026-12-05 起最上排被蓋住上半部的球號用下半部樣板找（battle_view.find_top_labels）：位置要和球的樣子找到的一樣
        check(f"球號被 BOSS 血條蓋住（{n}）→ 下半部樣板找到第 2 顆，位置和球的樣子一致", abs(lb[2][0] - x) < .01 and abs(lb[2][1] - y) < .01, lb[2])
    lb = {k: v for k, v in lb.items() if k != 2}       # 球的樣子這條路照樣要能找到（球號完全看不到時用）
    g = tt.see(im, lb)
    check(f"球移動過、球號被 BOSS 血條蓋住（{n}）→ 靠球的樣子找到第 2 顆", 2 in g and abs(g[2][0] - x) < .01 and abs(g[2][1] - y) < .01, (sorted(lb), g))

# ---------- 2026-12-01 21:02 iPhone 7：球號被血條蓋住、身體又被數字和特效擋住；還記到插播畫面 ----------
import pickle  # noqa: E402
PT = lambda n: os.path.join(ROOT, "tools", "fixtures", "eyes_part", n)
PIM = {n: V.load(PT(n + ".jpg"), (0, 0, 1, 1)) for n in ("stop1", "stop2", "cutin", "normal")}
mem28 = pickle.load(open(PT("a28.pkl"), "rb"))
lk28 = {n: [BT._look(t, b, "old") for t, b in zip(ts, mem28["area"][n])] for n, ts in mem28["tpl"].items()}
tz = BT.Tracker()
tz.use(lk28)
check("真實舊記憶（沒寫怎麼來的）：全部都不能直接用，就算只有一張也一樣", not tz.tpl and not BT._trusted(lk28[3][:1]) and not BT._trusted(lk28[1][1:2]) and tz.why, tz.why)
# 第 1 顆三張：0 是真的，1、2 是插播畫面記錯的（逐張看過）
L1 = lambda k, kind="label", *turns: dict(BT._look(mem28["tpl"][1][k], mem28["area"][1][k], kind), turns=set(turns))
pk = lambda *ls: [next(k for k in range(3) if x["t"] is mem28["tpl"][1][k]) for x in BT._trusted(list(ls))]
import itertools  # noqa: E402
bad = [(o, pk(*(L1(k, "label", 5) for k in o))) for r_ in (1, 2, 3) for o in itertools.permutations(range(3), r_) if pk(*(L1(k, "label", 5) for k in o))]
check("只在一個回合用球號看過：不管哪幾張、什麼順序都不用", not bad, bad)
bad = [(o, pk(*(L1(k, "old") for k in o))) for o in itertools.permutations(range(3), 3) if pk(*(L1(k, "old") for k in o))]
check("舊紀錄有衝突：什麼順序都不用", not bad, bad)
bad = [(o, pk(*(L1(k, "label", 1, 2) if k == 0 else L1(k, "label", 3) for k in o))) for o in itertools.permutations(range(3), 3)
       if pk(*(L1(k, "label", 1, 2) if k == 0 else L1(k, "label", 3) for k in o)) != [0]]
check("真的在兩個回合看過、錯的比較多但都只有一個回合：只用真的，和順序無關", not bad, bad)
check("開場記錯、球號在兩個回合看過真的 → 用球號那一組（兩種順序）", pk(L1(2, "open"), L1(0, "label", 1, 2)) == pk(L1(0, "label", 1, 2), L1(2, "open")) == [0])
check("真的在兩個回合看過、別的也在兩個回合看過 → 衝突，都不用", pk(L1(0, "label", 1, 2), L1(2, "label", 3, 4)) == [])
check("開場記錯、球號只在一個回合看過真的（兩種順序）→ 都不用", pk(L1(2, "open"), L1(0, "label", 1)) == pk(L1(0, "label", 1), L1(2, "open")) == [])
check("有球號的帳號：開場不能直接用；沒有球號的帳號可以", BT._trusted([L1(0, "open")], True) == [] and len(BT._trusted([L1(0, "open")], False)) == 1)
few = BT._fewer([L1(0, "label", 1)] + [L1(0, "label", k) for k in range(2, 12)] + [L1(2, "label", 3)])
check("樣子不會一直變多：同一組最多留幾個，看過的回合不會少，另一組也留著", len(few) <= BT.LOOKS + 1 and BT._rounds(BT._groups(few)[0]) + BT._rounds(BT._groups(few)[1]) == 12
      and len(BT._groups(few)) == 2, len(few))
check("人工逐張看過的可以直接用；和兩個回合確認的衝突就都不用", pk(L1(0, "checked"), L1(2, "label", 3)) == [0] and pk(L1(0, "checked"), L1(2, "label", 3, 4)) == [])


def eyes28(solo=True):
    e = BE.Eyes("iphone7", (0, 0, 1, 1))
    e.solo, e.turns.art = solo, dict(mem28["art"])
    e.tracker.use({n: ls[:1] if n == 1 else ls for n, ls in ((n, [dict(x, kind="checked") for x in ls]) for n, ls in lk28.items())})    # 13 張都逐張看過
    return e


def play28(e, names, gap=1.5, t0=1000.0):
    out = []
    _time, BE.time.time = BE.time.time, lambda: CLK[0]
    try:
        for k, n in enumerate(names):
            CLK[0] = t0 + k * gap
            e.see(PT(n + ".jpg"), [], CLK[0])
            out.append(dict(e.balls()))
    finally:
        BE.time.time = _time
    return out


CLK = [0.0]
tk = eyes28().tracker
o28 = {n: (v[0], v[1], v[2]) for n, v in V.find_labels(PIM["stop1"]).items()}
check("停止畫面：第 2～4 顆有球號，第 1 顆整顆不夠像（舊的找不到）", set(o28) == {2, 3, 4} and 1 not in tk.see(PIM["stop1"], o28))
for n in ("stop1", "stop2"):
    g = tk.faint(PIM[n], 1, {k: v[:2] for k, v in V.find_labels(PIM[n]).items()})
    check(f"沒被擋住的部分找到第 1 顆（{n}）", g and abs(g[0] * 750 - 554) <= 4 and abs(g[1] * 1334 - 184) <= 4, g)
check("另外三顆沒有都找到、或多一顆 → 不用部分比對", tk.faint(PIM["stop2"], 1, {3: o28[3], 4: o28[4]}) is None
      and tk.faint(PIM["stop2"], 1, {**o28, 1: (.5, .5, 1)}) is None)
check("那個地方已經有別顆球 → 不用", tk.faint(PIM["stop2"], 1, {**o28, 4: (554 / 750 + .02, 184 / 1334, 1.0)}) is None)
wr_ = V.load(PT("wrong.jpg"), (0, 0, 1, 1))
check("真實反例（第 2 顆不在那裡，單看分數會認到別顆球的下緣）：旁邊那顆球已經找到就會擋下", tk.faint(wr_, 2, {1: (.2, .5), 3: (.1, .3), 4: (.9, .3)}) is not None
      and tk.faint(wr_, 2, {1: (431 / 750, 903 / 1334), 3: (.1, .3), 4: (.9, .3)}) is None)
off_ = [(dx, dy) for dx in range(-12, 13, 4) for dy in range(-12, 13, 4)]
leak = [o for o in off_ if tk.faint(wr_, 2, {1: ((431 + o[0]) / 750, (903 + o[1]) / 1334), 3: (.1, .3), 4: (.9, .3)})]
check(f"真實反例：旁邊那顆球的位置往各方向差到 12 px（{len(off_)} 種）都要擋下", len(off_) == 49 and not leak, leak)
for n in ("stop1", "stop2"):
    kn = {k: v[:2] for k, v in V.find_labels(PIM[n]).items()}
    lost = [o for o in off_ if not tk.faint(PIM[n], 1, {k: (v[0] + o[0] / 750, v[1] + o[1] / 1334) for k, v in kn.items()})]
    check(f"停止畫面（{n}）：離第 4 顆 102 px，別顆球差到 12 px 還是找得到第 1 顆", not lost, lost)
tw = eyes28().tracker
tw.twins = [[1, 2]]
check("有同角色 → 不用", tw.faint(PIM["stop2"], 1, o28) is None)
cov = PIM["stop2"].copy()
cov[100:260, 470:640] = PIM["stop2"][860:1020, 60:230]
check("第 1 顆被完全蓋掉 → 不會認到別的地方", tk.faint(cov, 1, o28) is None)
mem1202 = pickle.load(open(PT("a28_1202_looks.pkl"), "rb"))
t12 = BT.Tracker()
t12.labelled = True
t12.use({n: [dict(x, turns=set(x["turns"])) for x in ls] for n, ls in mem1202["looks"].items()})
for k_ in ("082218", "082142"):
    im_ = V.load(PT(f"stop1202_{k_}.jpg"), (0, 0, 1, 1))
    lb_ = {k: v[:2] for k, v in V.find_labels(im_).items()}
    g_ = t12.faint(im_, 1, lb_)
    cv_ = im_.copy()
    if g_:
        x_, y_ = int(g_[0] * im_.shape[1]), int(g_[1] * im_.shape[0])
        cv_[y_ - 70:y_ + 60, max(0, x_ - 60):x_ + 60] = cv_[y_ - 70:y_ + 60, max(0, x_ - 60):x_ + 60].mean((0, 1))
    check(f"2026-12-02 停下的畫面（{k_}）：第 3 顆的樣子只確認過一回合，第 1 顆球號被血條蓋住，還是用部分比對找到第 1 顆；蓋掉就找不到",
          set(lb_) == {2, 3, 4} and 3 not in t12.tpl and 1 in t12.tpl and g_ is not None and abs(g_[0] * 750 - 60) <= 8
          and abs(g_[1] * 1334 - 327) <= 8 and t12.faint(cv_, 1, lb_) is None, (sorted(lb_), sorted(t12.tpl), g_))
tw12 = BT.Tracker()
tw12.labelled = True
lk12 = {n: [dict(x, turns=set(x["turns"])) for x in ls] for n, ls in mem1202["looks"].items()}
tw12.use({**lk12, 3: [dict(x, turns={1}) for x in lk12[1][:1]]})          # 第 3 顆只確認過一回合、而且長得和第 1 顆一樣
im12_ = V.load(PT("stop1202_082218.jpg"), (0, 0, 1, 1))
lb12_ = {k: v[:2] for k, v in V.find_labels(im12_).items()}
check("同角色：另一顆只確認過一回合的樣子和這一顆一樣 → 不用部分比對；完全沒有樣子的球也不用",
      3 not in tw12.tpl and tw12.faint(im12_, 1, lb12_) is None and t12.faint(im12_, 1, lb12_) is not None, (sorted(tw12.tpl), tw12.twins))
tn12 = BT.Tracker()
tn12.labelled = True
tn12.use({k: v for k, v in lk12.items() if k != 3})
check("另外有一顆一個樣子都沒有 → 不用部分比對", tn12.faint(im12_, 1, lb12_) is None)
check("這一顆自己的樣子還不能用 → 不用部分比對", t12.faint(V.load(PT("stop1202_082218.jpg"), (0, 0, 1, 1)), 3,
                                               {k: v[:2] for k, v in V.find_labels(V.load(PT("stop1202_082218.jpg"), (0, 0, 1, 1))).items() if k != 3}) is None)
tm_ = BT.Tracker()
lbm_ = {1: (0.30, 0.50, 0.99), 2: (0.32, 0.51, 0.99), 3: (0.60, 0.50, 0.50), 4: (0.60, 0.20, 0.99)}
tm_.learn_labels(PIM["normal"], lbm_, 1)
tm_.learn_labels(PIM["normal"], {**lbm_, 4: (0.64, 0.20, 0.99)}, 1)
mt_ = tm_.miss_text()
check("沒記到球的樣子時寫下原因（每回合第一張、太近、球號不清楚、還在動），不影響找球",
      tm_.miss == {1: {"這回合第一張": 1, "離別顆太近": 1}, 2: {"這回合第一張": 1, "離別顆太近": 1}, 3: {"這回合第一張": 1, "球號不夠清楚": 1},
                   4: {"這回合第一張": 1, "還在動": 1}} and "第 3 顆沒記到：" in mt_ and "球號不夠清楚 1 張" in mt_ and not tm_.tpl, mt_)
lp_ = BE.Eyes("iphone7", (0, 0, 1, 1))
lp_.solo = True
lp_m = lp_.learn_pending()
lp_.solo = False
check("還有球的樣子沒確認（單人）才多看一張；四顆都確認、或不是單人就不等", lp_m and not lp_.learn_pending() and not eyes28().learn_pending())
import time  # noqa: E402
sv_e = eyes28()
sv_e.tracker.miss = {3: {"這回合第一張": 2, "離別顆太近": 1}}
with tempfile.TemporaryDirectory() as td_:
    sv_e.save(os.path.join(td_, "e.pkl"))
    ld_e = BE.Eyes("iphone7", (0, 0, 1, 1))
    ld_e.load(os.path.join(td_, "e.pkl"), time.time())
check("沒記到樣子的原因存進記憶檔，接回後接著累計", ld_e.tracker.miss == {3: {"這回合第一張": 2, "離別顆太近": 1}}, ld_e.tracker.miss)
ln = {n: (v[0], v[1]) for n, v in V.find_labels(PIM["normal"]).items()}
got_ = {n: tk.faint(PIM["normal"], n, {k: v for k, v in ln.items() if k != n}) for n in ln}
check("看得到球號的真實盤面：部分比對找到的位置和球號一樣", len(ln) == 4 and got_[1] is not None
      and all(g is None or math.hypot((g[0] - ln[n][0]) * 750, (g[1] - ln[n][1]) * 1334) < 14 for n, g in got_.items()), (ln, got_))
from ms.battle import detector as DT  # noqa: E402


class pin_v2:
    """這一段釘成 board_v2（沒有 ally 類別 → ONNX消除法完全不做）：換掉共用偵測器（ally_usable 讀它的說明檔），離開時換回。
    只讀說明檔、不載入模型。2026-12-10 起預設是 board_v3（有 ally），下面「部分球圖」這一串原本的期望是在沒有消除法時寫的。"""
    def __enter__(self):
        self.saved = DT._default
        DT._default = DT.BoardDetector(DT.MODEL_V2, DT.INFO_V2)

    def __exit__(self, *a):
        DT._default = self.saved


HAS_V2_ = os.path.exists(DT.MODEL_V2) and os.path.exists(DT.INFO_V2)
if HAS_V2_:
    with pin_v2():
        check("釘成 v2：ally 不可用（ONNX消除法不做）", not BE.ally_usable("iphone7"))
        r28 = play28(eyes28(), ["stop1", "stop1", "stop2"])
        check("v2：連續兩張都在同一個地方才用，而且寫明是部分球圖", 1 not in r28[0] and 1 not in r28[1] and 1 in r28[2] and r28[2][1][3] == "部分球圖", r28)
        check("v2：只看到一張 → 不用", all(1 not in x for x in play28(eyes28(), ["stop1", "stop2"])))
        check("v2：連線、刷羈絆不用部分比對", all(1 not in x for x in play28(eyes28(False), ["stop1", "stop1", "stop2"])))
# 預設模型（v3 有 ally）：stop1 的第 1 顆球號被血條蓋住、另外三顆球號都在 → 照規格 ONNX消除法在「第二張 stop1」就採用
# （ally 框扣掉三顆已知的剛好剩一個、信心 0.80 >= ALLY_MIN、連續兩張同一處；框中心 (558, 198)，和部分比對找到的 (554, 184) 差 15u＝同一顆）。
# stop2 那一個框信心 0.57 < ALLY_MIN → 不用、收回。部分比對（單人才有）找到時記在這張的時間，蓋過消除法。
DEF_V3_ = os.path.basename(DT.default().model_path) == "board_v3.onnx"      # 共用偵測器實際用的（MS_BOARD_MODEL=v2 時就不是 v3）
if DEF_V3_ and BE.ally_usable("iphone7"):
    r3 = play28(eyes28(), ["stop1", "stop1", "stop2"])
    p3 = r3[1].get(1)
    check("v3：第一張 stop1 不用（消除法要連續兩張）；第二張用 ONNX消除法，位置就是那顆球（離部分比對的球心 < 20u）",
          1 not in r3[0] and p3 is not None and p3[3] == BE.ELIM_SRC and math.hypot(p3[0] * 750 - 554, p3[1] * 1334 - 184) < 20, r3)
    check("v3：第三張（stop2）部分球圖蓋過消除法（既有方法優先）", r3[2].get(1, [0] * 4)[3] == "部分球圖", r3)
    check("v3：只看到一張 → 不用", all(1 not in x for x in play28(eyes28(), ["stop1", "stop2"])))
    c3 = play28(eyes28(False), ["stop1", "stop1", "stop2"])
    check("v3：連線、刷羈絆照樣不用部分比對；ONNX消除法照規格三種模式共用（第二張 stop1 採用、stop2 信心不夠就收回）",
          all(x.get(1, [0] * 4)[3] != "部分球圖" for x in c3) and 1 not in c3[0] and c3[1].get(1, [0] * 4)[3] == BE.ELIM_SRC
          and 1 not in c3[2], c3)
else:
    check("預設模型不是 v3（v3 不在或 MS_BOARD_MODEL 指定別版）：沒有可用的 ally，和 v2 一樣不用消除法",
          not DEF_V3_ and not BE.ally_usable("iphone7"), (os.path.basename(DT.default().model_path), BE.ally_usable("iphone7")))
mid28 = play28(eyes28(), ["stop1", "stop2", "cutin", "stop1", "stop2", "stop2"])
check("中間插了別的畫面 → 重新算連續兩張（插播畫面本身看得到球號，但看不出輪到誰；預設模型，消除法也一樣不會用）",
      all(x.get(1, [0] * 4)[3] not in ("部分球圖", BE.ELIM_SRC) for x in mid28[:5])
      and mid28[2][1][3] == "球號" and 1 not in mid28[4] and mid28[5][1][3] == "部分球圖", mid28)
e_ = eyes28()
play28(e_, ["stop1", "stop1"])
e_.interrupt()
check("暫停過 → 之前那一張不能算", 1 not in play28(e_, ["stop1"], t0=1010.0)[0] and 1 not in play28(e_, ["stop2"], t0=1011.5)[0])
e_ = BE.Eyes("iphone7", (0, 0, 1, 1))
e_.solo, e_.turns.art = True, dict(mem28["art"])
play28(e_, ["cutin", "cutin", "cutin"])
check("過關插播（看不出輪到誰、球號還在）→ 一顆都不記", 1 in V.find_labels(PIM["cutin"]) and not e_.tracker.tpl, {n: len(v) for n, v in e_.tracker.tpl.items()})
tb = tracker("iphone7")
tb.use({1: [L1(0, "label", 1, 2)]})
lc = {n: v for n, v in V.find_labels(PIM["cutin"]).items() if n == 1}
for k_ in range(4):
    tb.learn_labels(PIM["cutin"], lc, 7)
check("就算插播畫面在某一回合送進來，也不會拿來用", [x is mem28["tpl"][1][0] for x in tb.tpl[1]] == [True], (len(tb.tpl[1]), {k: len(v) for k, v in tb.looks.items()}))
e_ = eyes28()
play28(e_, ["stop1", "stop1", "cutin", "stop1", "stop1", "cutin", "stop1"])
check("輪次看不清楚又變回同一顆：算同一回合", e_.round == 1 and e_.round_slot == 1, (e_.round, e_.round_slot))


def rounds(seq, acted=()):
    """照 seq 的輪次看畫面（真圖，只換輪次），acted：看第幾張之前射過。回每張之後的 (回合, 這張有沒有拿來記球的樣子)。
    這裡測的是回合計算本身：stop1.jpg 隊伍列 hud 有把握看到第 1 顆，硬塞第 2 顆會被 hud 否決，所以 hud 關掉（MS_USE_HUD_ONNX=0），結束還原。"""
    e, out, calls = eyes28(), [], []
    e.turns.decide = lambda st, strip: (seq[len(out)], "圓牌")
    _ll, BT.Tracker.learn_labels = BT.Tracker.learn_labels, lambda self, a, labels, turn=None: calls.append(turn) or False
    _hud = os.environ.get("MS_USE_HUD_ONNX")
    os.environ["MS_USE_HUD_ONNX"] = "0"
    try:
        for k in range(len(seq)):
            if k in acted:
                e.fired(seq[k - 1], (0.5, 0.5))
            n = len(calls)
            e.see(PT("stop1.jpg"), [], BE.time.time())
            out.append((e.round, calls[-1] if len(calls) > n else None))
    finally:
        BT.Tracker.learn_labels = _ll
        if _hud is None:
            os.environ.pop("MS_USE_HUD_ONNX", None)
        else:
            os.environ["MS_USE_HUD_ONNX"] = _hud
    return out


e_ = eyes28()
e_.turns.decide = lambda st, strip: (2, "圓牌")
s_ = e_.see(PT("stop1.jpg"), [], BE.time.time())
check("hud 開著：既有規則硬說第 2 顆、hud 有把握看到第 1 顆 → 這一張不認輪到誰（否決，不射）",
      s_ is None and e_.hud is not None and e_.hud.active_slot() == 1, (s_, e_.hud and e_.hud.active_slot()))


got = rounds([1, 1, 2, 1, 1], acted=(2,))
check("看錯一張（1、1、2、1、1）：還是同一回合，看錯的那張不記", [x[0] for x in got] == [0, 1, 1, 1, 1] and got[2][1] is None and {x[1] for x in got} <= {None, 1}, got)
got = rounds([1, 1, 2, 2, 2], acted=(2,))
check("射過，連續兩張都是第 2 顆：從第二張開始算下一回合；第一張不記", [x[0] for x in got] == [0, 1, 1, 2, 2] and got[2][1] is None and got[3][1] == 2, got)
got = rounds([1, 1, 2, 2, 1, 1])
check("沒有人射過：連續兩張看錯也不算下一回合，也不記", [x[0] for x in got] == [0, 1, 1, 1, 1, 1] and got[2][1] is got[3][1] is None, got)
got = rounds([1, 1, 2, None, 2, 2], acted=(2,))
check("中間有一張看不出來：要重新連續兩張", [x[0] for x in got] == [0, 1, 1, 1, 1, 2], got)
for seq_ in ([1, 1, 2, 1, 1], [1, 1, None, 1, 1], [1, 1, 2, 2, 1, 1]):
    e_ = BE.Eyes("iphone7", (0, 0, 1, 1))
    e_.solo, e_.turns.art, k_ = True, dict(mem28["art"]), [0]
    e_.turns.decide = lambda st, strip: (seq_[k_[0]], "圓牌")
    for k_[0] in range(len(seq_)):
        e_.see(PT("cutin.jpg"), [], BE.time.time())
    check(f"插播畫面配上看錯的輪次 {seq_}：沒有一顆變成可以用", not e_.tracker.tpl, sorted(e_.tracker.tpl))
with tempfile.TemporaryDirectory() as td_:
    f_ = os.path.join(td_, "m.pkl")
    e_.save(f_)
    e2_ = BE.Eyes("iphone7", (0, 0, 1, 1))
    msg_ = e2_.load(f_, 0.0)
    e2_.turns.decide = lambda st, strip: (1, "圓牌")
    for _ in range(3):
        e2_.see(PT("stop1.jpg"), [], BE.time.time())
    check("接回後第一張就是同一顆：還是同一回合", e2_.round == 1 and e2_.used_old, (e2_.round, e2_.used_old))
    e2_ = BE.Eyes("iphone7", (0, 0, 1, 1))
    msg_ = e2_.load(f_, 0.0)
    check("接回：接著算同一回合，樣子怎麼來的也都留著", msg_ and (e2_.round, e2_.round_slot) == (1, 1)
          and {n: [x["kind"] for x in ls] for n, ls in e2_.old["looks"].items()} == {n: [x["kind"] for x in ls] for n, ls in e_.tracker.looks.items()})
    bad_ = pickle.load(open(f_, "rb"))
    bad_["looks"] = {1: [{"t": 1}]}
    pickle.dump(bad_, open(f_, "wb"))
    check("檔案格式不對 → 當成沒有", BE.Eyes("iphone7", (0, 0, 1, 1)).load(f_, 0.0) == "")

# ---------- 看得到球號就記那一顆的樣子（不用是開場） ----------
lab_ = lambda ns=(1, 2, 3, 4), s=0.95: {n: (BT.OPEN_X[n - 1], ROA_Y[n] / 1334, s) for n in ns}


def first2(a2, l1=None, l2=None, dev="iphone8"):
    t = tracker(dev)
    t.learn_labels(roa[0], l1 or lab_())
    t.learn_labels(a2, l2 or lab_())
    return t


bad = []
for i in range(len(roa) - 1):
    t = tracker("iphone8")
    if t.learn_labels(roa[i], lab_()) or not t.learn_labels(roa[i + 1], lab_()) or set(t.tpl) != {1, 2, 3, 4} or t.twins:
        bad.append((i, sorted(t.tpl), t.twins))
check("真實連拍（有起伏、光暈、齒輪）：任何連續兩張都記得住四顆", not bad, bad)
t = tracker("iphone8")
for a in roa:
    t.learn_labels(a, lab_())
g = [t.see(a, {}) for a in roa]
check("看完整段：每顆最多記 4 種樣子，每一張四顆都找得到、位置都對", all(1 <= len(v) <= BT.LOOKS for v in t.tpl.values())
      and all(set(x) == {1, 2, 3, 4} and all(abs(x[n][1] * 1334 - ROA_Y[n]) <= 12 for n in x) for x in g), {n: len(v) for n, v in t.tpl.items()})
check("和記過的很像 → 不重複記（15 張裡每顆最多 2 種）", max(len(v) for v in t.tpl.values()) <= 2, {n: len(v) for n, v in t.tpl.items()})
_nl, BT.NEW_LOOK = BT.NEW_LOOK, 9.0
t = tracker("iphone8")
for a in roa:
    t.learn_labels(a, lab_())
BT.NEW_LOOK = _nl
check(f"一直有新樣子 → 每顆最多記 {BT.LOOKS} 種", {len(v) for v in t.tpl.values()} == {BT.LOOKS}, {n: len(v) for n, v in t.tpl.items()})
t = first2(roa[1])
t.tpl[2] = [t.tpl[2][0], np.random.default_rng(2).random(t.tpl[2][0].shape).astype("float32") * 255]
check("最後記的樣子在這張找不到 → 用之前記的也找得到", 2 in t.see(roa[4], {}), sorted(t.see(roa[4], {})))
t = tracker("iphone8")
t.learn_labels(roa[0], lab_((1, 2, 3)))
t.learn_labels(roa[1], lab_((1, 2, 3)))
check("只記到三顆 → 還不能用樣子找（不知道第 4 顆是不是同角色），寫明缺哪一顆", set(t.tpl) == {1, 2, 3} and t.see(roa[2], {}) == {} and "第 4 顆" in t.why, (sorted(t.tpl), t.why))
t.learn_labels(roa[2], lab_((4,)))
t.learn_labels(roa[3], lab_((4,)))
check("之後補到第 4 顆 → 四顆都可以找", set(t.see(roa[4], {})) == {1, 2, 3, 4})
t = tracker("iphone8")
t.learn_labels(roa[0], lab_((1, 2, 3)))
t.learn_labels(roa[1], lab_((1, 2, 3)))
for a in roa[:BT.OPEN_N]:
    t.learn(a, {})
check("有球號的帳號：開場記的第 4 顆只算一個回合，還不能用", set(t.looks) == {1, 2, 3, 4} and 4 not in t.tpl, {n: len(v) for n, v in t.looks.items()})
n_ = sum(len(v) for v in t.looks.values())
for a in roa[:BT.OPEN_N] * 3:
    t.learn(a, {})
check("開場一直重複記：樣子不會一直變多", sum(len(v) for v in t.looks.values()) == n_, {n: len(v) for n, v in t.looks.items()})


check("球號不夠清楚（0.80）→ 那一顆不記，其他照記", set(first2(roa[1], l2={**lab_(), 3: (*lab_()[3][:2], 0.80)}).tpl) == {1, 2, 4})
for dx, dy in ((14, 0), (0, 14)):
    mv = {**lab_(), 3: (BT.OPEN_X[2] + dx / 750, (ROA_Y[3] + dy) / 1334, 0.95)}
    check(f"球號兩張差 {max(dx, dy)} px（{'橫' if dx else '縱'}向，球在動）→ 那一顆不記", set(first2(roa[1], l2=mv).tpl) == {1, 2, 4})
mv = roa[1].copy()
mv[770:910, 400:510] = roa[0][770 - 14:910 - 14, 400:510]
check("球號沒動、但球的圖移開 14 px → 那一顆不記", 3 not in first2(mv).tpl)
mv = roa[1].copy()
mv[830:910, 410:500] = (mv[830:910, 410:500] * 0.4 + noise * 0.6).astype("int16")
check("位置一樣、樣子很不同（特效蓋住）→ 那一顆不記", 3 not in first2(mv).tpl and {1, 2, 4} <= set(first2(mv).tpl))
close = {**lab_(), 3: (BT.OPEN_X[3] - 90 / 750, ROA_Y[4] / 1334, 0.95)}
check("兩顆離不到 100 px → 兩顆都不記（會記到別顆的身體）", set(first2(roa[1], close, close).tpl) == {1, 2})
check("下面會切到血條 → 那一顆不記", 2 not in first2(roa[1], {**lab_(), 2: (BT.OPEN_X[1], 941 / 1334, .95)}, {**lab_(), 2: (BT.OPEN_X[1], 941 / 1334, .95)}).tpl)
for n, x in ((1, 40), (4, 730)):
    e_ = {**lab_(), n: (x / 750, ROA_Y[n] / 1334, .95)}
    check(f"貼著{'左' if n == 1 else '右'}邊、樣子會被切掉 → 那一顆不記，也不會出錯", n not in first2(roa[1], e_, e_).tpl)
t = tracker("iphone8")
t.learn_labels(roa[0], lab_())
t.restart()
check("中間中斷過 → 中斷前後兩張不能湊成連續兩張", not t.learn_labels(roa[1], lab_()) and not t.tpl)
t = tracker("iphone8")
t.learn_labels(roa[0][:1300], {n: (v[0], v[1] * 1334 / 1300, v[2]) for n, v in lab_().items()})
check("畫面尺寸變了 → 不能湊成連續兩張", not t.learn_labels(roa[1], lab_()) and not t.tpl)
t, _ncc = first2(roa[1], lab_((1, 2, 3)), lab_((1, 2, 3))), BT._ncc
before = (dict(t.tpl), list(t.twins))
t.learn_labels(roa[2], lab_())
BT._ncc = lambda p, q: 1 / 0
try:
    t.learn_labels(roa[3], lab_())
    broke = False
except ZeroDivisionError:
    broke = True
BT._ncc = _ncc
check("補記時分組出錯 → 保留原本的，不會多出一顆沒分過組的", broke and set(t.tpl) == set(before[0]) and t.see(roa[4], {}) == {}, (broke, sorted(t.tpl)))
# 同角色：第 4 顆換成第 3 顆的樣子
tw = [a.copy() for a in roa[:4]]
for a in tw:
    a[780:930, 545:665] = a[784:934, 397:517]
t = tracker("iphone8")
for a in tw:
    t.learn_labels(a, lab_())
check("同角色的兩顆（合成）→ 分在一組，都不用樣子找", t.twins == [[3, 4]] and set(t.see(tw[0], {})) == {1, 2}, (t.twins, sorted(t.see(tw[0], {}))))
for a in roa[4:]:
    t.learn_labels(a, lab_())
check("分過組之後樣子變了 → 還是同一組，不會拆開", t.twins == [[3, 4]], t.twins)

HID = lambda n: V.load(os.path.join(ROOT, "tools", "fixtures", "turn", "roa_hidden", n), D.GAME_RECTS["iphone7"])
t = tracker("iphone7")
prev_ = None
for n in ("002_end.jpg", "002_after.jpg", "003_end.jpg", "003_after.jpg", "004_end.jpg"):
    a = HID(n)
    check(f"{n} 和前一張不是同一張圖", prev_ is None or float(abs(a - prev_).mean()) > 1)
    t.learn_labels(a, V.find_labels(a))
    prev_ = a
check("15:22 那一場：開場沒記到，之後靠球號把四顆記齊", set(t.tpl) == {1, 2, 3, 4} and not t.twins, (sorted(t.tpl), t.why))
for n, x, y in (("005_before.jpg", .95, .12), ("006_after.jpg", .78, .14), ("007_after.jpg", .80, .145), ("stop_first.png", .80, .145), ("stop_last.png", .80, .145)):
    a = HID(n)
    lb = V.find_labels(a)
    g = t.see(a, lb)
    check(f"第 4 顆的球號被 BOSS 血條蓋住（{n}，真實）→ 靠樣子找到，沒有認成別顆",
          4 not in lb and set(g) == {4} and abs(g[4][0] - x) < .012 and abs(g[4][1] - y) < .012, (sorted(lb), g))

# ---------- 打什麼 ----------
ASP = 750 / 1334
B4 = {1: (0.2, 0.6), 2: (0.6, 0.6), 3: (0.2, 0.3), 4: (0.9, 0.2)}
foe = lambda: [{"x": 0.5, "y": 0.2}]


def why_of(*a, **k):
    c, r = TC.choose(*a, **k)
    return (c["kind"], c["target"]) if c else r


check("最近隊友：照畫面比例算距離", why_of(1, B4, "ally", ASP) == ("ally", 2), why_of(1, B4, "ally", ASP))
check("方向：目標在正右方 0°、正上方 90°", TC.direction((.2, .6), (.6, .6), ASP) == 0 and abs(TC.direction((.2, .6), (.2, .3), ASP) - 90) < 1e-6)
check("指定格看得到就打指定格", why_of(1, B4, "slot", ASP, aim_slot=4) == ("ally", 4))
c, _ = TC.choose(1, {1: (0.2, 0.6), 2: (0.6, 0.6)}, "slot", ASP, aim_slot=4)
check("指定格看不到 → 改最近隊友，並寫明原因", c["target"] == 2 and "第 4 顆看不到" in c["fallback"], c)
check("路西法優先", why_of(1, B4, "lucifer", ASP, lucifers=[4]) == ("ally", 4))
c, _ = TC.choose(1, B4, "lucifer", ASP, lucifers=[1])
check("只有自己是路西法 → 最近隊友，寫明原因", c["target"] == 2 and "路西法" in c["fallback"], c)
check("看不到隊友 → 直接撞最近的敵人", why_of(1, {1: (0.2, 0.6)}, "ally", ASP, foe)[0] == "enemy")
check("BOSS 也算敵人", why_of(1, {1: (0.2, 0.6)}, "ally", ASP, [{"x": .5, "y": .2, "boss": True}])[0] == "boss")
check("隊友和敵人都看不到 → 不出手，寫明原因", "看不到隊友" in why_of(1, {1: (0.2, 0.6)}, "ally", ASP) and "看不到敵人" in why_of(1, {1: (0.2, 0.6)}, "ally", ASP))
check("找不到自己的球 → 不出手（就算看得到隊友和敵人）", "找不到自己的球" in why_of(1, {2: (0.6, 0.6)}, "ally", ASP, foe))
check("不確定輪到誰 → 不出手", "不確定輪到" in why_of(None, B4, "ally", ASP))
check("兩顆球疊在一起 → 不算目標", why_of(1, {1: (0.2, 0.6), 2: (0.201, 0.601), 3: (0.2, 0.3)}, "ally", ASP) == ("ally", 3))
check("敵人辨識出錯 → 不出手，寫明原因", "敵人辨識失敗" in why_of(1, {1: (0.2, 0.6)}, "ally", ASP, lambda: 1 / 0))
c, _ = TC.choose(1, B4, "route", ASP, route=lambda: ({"deg": 33.0}, ""))
check("自動選路線：有路線就用", c["kind"] == "route" and c["deg"] == 33.0 and c["route"], c)
c, _ = TC.choose(1, B4, "route", ASP, route=lambda: (None, "畫面上找不到敵人"))
check("自動選路線不能用 → 最近隊友，寫明原因", c["kind"] == "ally" and "畫面上找不到敵人" in c["fallback"], c)
# 撞兩個隊友（2026-12-02）
import route_planner as RP  # noqa: E402
c, _ = TC.choose(1, B4, "combo", ASP, combo=lambda: ({"deg": 87.5, "allies": [2, 3]}, ""))
check("撞兩個隊友：找得到就用，寫明經過哪幾顆", c["kind"] == "combo" and c["deg"] == 87.5 and c["target"] == [2, 3] and "第 2、3 顆" in c["why"], c)
c, _ = TC.choose(1, B4, "combo", ASP, combo=lambda: (None, "沒有前後 1 度都會經過 2 顆隊友的方向"))
check("撞兩個隊友找不到 → 最近隊友，寫明原因", c["kind"] == "ally" and c["target"] == 2 and "撞兩個隊友找不到方向" in c["fallback"], c)
c, _ = TC.choose(1, B4, "combo", ASP)
check("撞兩個隊友沒有算法可用 → 最近隊友", c["kind"] == "ally" and "還不能用" in c["fallback"], c)
LINE = {2: (0.5, 0.5), 3: (0.5, 0.35), 4: (0.1, 0.66)}
cb = RP.combo((0.5, 0.65), LINE, [], "pierce", ASP)
check("撞兩個隊友：兩顆排成一直線就找得到，前後 1 度都經過", cb and {2, 3} <= set(cb["allies"]) and cb["margin"] >= 0, cb)
hit = RP.combo_at((0.5, 0.65), LINE, [], "pierce", ASP, 90.0)
check("正上方會經過第 2、3 顆，而且第 2 顆比較早碰到", set(hit) >= {2, 3} and hit[2][1] < hit[3][1], hit)
check("和自己疊在一起的「隊友」不算（同一顆被認成兩顆）", 9 not in RP.combo_at((0.5, 0.65), {**LINE, 9: (0.5, 0.65)}, [], "pierce", ASP, 90.0))
check("只看到 1 顆隊友 → 找不到", RP.combo((0.5, 0.65), {2: (0.5, 0.5)}, [], "pierce", ASP) is None)
FOE = [{"x": 0.5, "y": 0.43, "r": 0.06}]
check("反射球：中間有敵人，後面的隊友不算", set(RP.combo_at((0.5, 0.65), LINE, FOE, "bounce", ASP, 90.0)) == {2} and
      set(RP.combo_at((0.5, 0.65), LINE, FOE, "pierce", ASP, 90.0)) >= {2, 3})
check("不知道球型：當成反射球（保守）", set(RP.combo_at((0.5, 0.65), LINE, FOE, "", ASP, 90.0)) == {2})
FAR = {2: (0.5, 0.2)}
check("只算路線開頭：太遠的隊友不算", RP.combo_at((0.5, 0.68), FAR, [], "pierce", ASP, 90.0) == {} or
      RP.combo_at((0.5, 0.68), FAR, [], "pierce", ASP, 90.0)[2][1] <= RP.COMBO_U)
# 第二層（2026-12-03）：貫通球前 700u 找不到才算到 1200u；反射球、不知道球型不延長
LONG = {2: (0.5, 0.14), 3: (0.62, 0.45), 4: (0.1, 0.66)}    # 700u 內沒有哪個方向能穩穩撞到 2 顆；繞牆約 860u 可以
lp = RP.combo((0.5, 0.68), LONG, [], "pierce", ASP)
check("貫通球：前 700u 找不到 → 算到 1200u，標 tier=long", lp is not None and lp["tier"] == "long" and len(lp["allies"]) >= 2
      and RP.COMBO_U < lp["reach"] <= RP.COMBO_LONG_U, lp)
check("反射球、不知道球型不延長", RP.combo((0.5, 0.68), LONG, [], "bounce", ASP) is None and RP.combo((0.5, 0.68), LONG, [], "", ASP) is None)
check("前 700u 找得到就是 tier=short", cb["tier"] == "short", cb)
c, _ = TC.choose(1, B4, "combo", ASP, combo=lambda: ({"deg": 90.0, "allies": [2, 3], "tier": "long"}, ""))
check("第二層的日誌寫明路線較長", "路線較長" in c["why"], c["why"])
# 第三層（2026-12-06）：反射球碰敵人反彈後才撞得到第二顆；框 0.85／1.0／1.15 倍 × 方向 ±1 度都要碰到
BF, BA = [{"x": 0.48, "y": 0.33, "r": 0.07}], {2: (0.51, 0.5), 3: (0.39, 0.67)}   # 往上經過第 2 顆、撞敵人底面彈回來經過第 3 顆
bc = RP.combo((0.5, 0.62), BA, BF, "bounce", ASP)
check("反射球：碰敵人反彈後才撞得到 → tier=bounce", bc is not None and bc["tier"] == "bounce" and bc["allies"] == [2, 3]
      and bc["reach"] <= RP.COMBO_BOUNCE_U, bc)
check("反彈層：9 種變化（框倍數 × 方向 ±1 度）都經過同樣的隊友", bc and all(
    {2, 3} <= set(RP._allies_on(RP._cut([RP.to_u(x, y, ASP) for x, y in RP.trace(
        (0.5, 0.62), bc["deg"] + dj, BF, "bounce", ASP, max_hits=30, path_u=RP.COMBO_BOUNCE_U + 50, box_scale=sc)], RP.COMBO_BOUNCE_U), BA, ASP))
    for sc in RP.COMBO_BOX_SCALES for dj in (-1.0, 0.0, 1.0)))
check("不知道球型、貫通球不用反彈層", RP.combo((0.5, 0.62), BA, BF, "", ASP) is None and
      (RP.combo((0.5, 0.62), BA, BF, "pierce", ASP) or {}).get("tier") != "bounce")
FF, FA = [{"x": 0.78, "y": 0.4, "r": 0.07}], {2: (0.76, 0.22), 3: (0.6, 0.34)}   # 只有框剛好是估計大小時才撞得到
_sc = RP.COMBO_BOX_SCALES
RP.COMBO_BOX_SCALES = (1.0,)
fr1 = RP.combo((0.5, 0.62), FA, FF, "bounce", ASP)
RP.COMBO_BOX_SCALES = _sc
check("反彈層：框大一點或小一點就碰不到的方向不採用", fr1 is not None and fr1["tier"] == "bounce"
      and RP.combo((0.5, 0.62), FA, FF, "bounce", ASP) is None, fr1)
check("box_scale 只放大沒量過的框，量過的 BOSS 框不變",
      RP.box_of({"x": 0.5, "y": 0.4, "r": 0.07}, ASP, 1.15)[2] > RP.box_of({"x": 0.5, "y": 0.4, "r": 0.07}, ASP)[2] and
      RP.box_of({"base": (0.5, 0.4), "hit": (0, 0, 40, 50)}, ASP, 1.15)[2:] == (40, 50))
c, _ = TC.choose(1, B4, "combo", ASP, combo=lambda: ({"deg": 96.0, "allies": [2, 3], "tier": "bounce"}, ""))
check("反彈層的日誌寫明碰敵人反彈後", "碰敵人反彈後" in c["why"], c["why"])
off = lambda dx: RP.combo_at((0.5, 0.65), {2: (0.5 + dx / 750, 0.5)}, [], "pierce", ASP, 90.0)
check("球心離隊友 40u 算、60u 不算", 2 in off(40) and 2 not in off(60), (off(40), off(60)))
ST = {"route": {"kinds": ["bounce", "", "", ""]}, "ball_types": {"A28": {"kinds": ["pierce", "pierce", "bounce", ""], "skills": [["block"], [], [], []]}}}
check("球型照帳號（看影片確認過的），沒有這個帳號用關卡的球型",
      TC.ball_kind(ST, 1, "1 羈絆主力/A28 (010160767)") == ("pierce", ("block",)) and TC.ball_kind(ST, 1, "x/A99 (1)") == ("bounce", ())
      and TC.ball_kind(ST, 4, "1/A28 (2)") == ("", ()) and TC.account_code("2 備用/B07 (123)") == "B07" and TC.account_code("device:iphone7") == "")
check("舊設定 rotate → 最近隊友，並說明", TC.normalize_aim("rotate")[0] == "ally" and "輪流角度已移除" in TC.normalize_aim("rotate")[1])
check("不認得的設定 → 最近隊友，並說明", TC.normalize_aim("xxx")[0] == "ally" and "xxx" in TC.normalize_aim("xxx")[1])
check("關卡的瞄準方式和出手規則是同一份，沒有輪流角度", set(E.AIM_MODES) == set(TC.AIMS) and "rotate" not in E.AIM_MODES)


# ---------- 整場串起來：play_stage ----------
class Dev:
    """照順序播放真實截圖（圖和文字都是真的），每看一張過 1 秒。"""
    can_switch, cheap_look, settle = False, True, 0.0

    def __init__(self, name, frames):
        self.name, self.frames, self.i, self.taps, self.drags, self.kept, self.last_png = name, frames, 0, [], [], [], ""
        self.profile, self.rect = D.PROFILES[name], D.GAME_RECTS[name]

    def look(self):
        NOW[0] += 1.0
        items, png = self.frames[min(self.i, len(self.frames) - 1)]
        self.i, self.last_png = self.i + 1, png
        return items

    def keep(self, tag):
        self.kept.append(tag)
        return ""

    def tap(self, x, y, why):
        self.taps.append(why)

    def drag(self, a, b, ms, why):
        self.drags.append((NOW[0], a, b, why))

    def aspect(self):
        return self.profile["aspect"]


class NoPacer:
    def __init__(self, *a, **k):
        pass

    def looked(self, key):
        pass

    def tapped(self, why, key):
        return 0.0


NOW = [1000.0]
F.R.Pacer = NoPacer


import time  # noqa: E402
time.time = lambda: NOW[0]                       # 全部模組用同一個假時鐘
time.sleep = lambda sec: NOW.__setitem__(0, NOW[0] + sec)
F.D.zoom_items = lambda *a, **k: []              # 不真的再跑文字辨識


def frame(rel, items=None):
    png = os.path.join(FX, rel if rel.endswith(".jpg") else rel + ".png")
    return (items if items is not None else json.load(open(os.path.join(FX, rel + ".json"), encoding="utf-8")), png)


team = (json.load(open(os.path.join(ROOT, "tools", "fixtures", "event", "11_team.json"), encoding="utf-8"))
        if os.path.exists(os.path.join(ROOT, "tools", "fixtures", "event", "11_team.json")) else [])
BATTLE = [{"text": "BATTLE", "x": 0.05, "y": 0.91}, {"text": "1", "x": 0.05, "y": 0.93}, {"text": "HP", "x": 0.08, "y": 0.757}]


class Screens:
    """只管戰鬥：第一張當作隊伍頁（按出擊），最後一張當作回到選單。"""
    @staticmethod
    def classify(items):
        return items[0]["screen"] if items and "screen" in items[0] else "battle"

    @staticmethod
    def step(screen, items, mem):
        return {"team": {"kind": "tap", "x": .5, "y": .7, "why": "選擇隊伍：出擊"},
                "end": {"kind": "done", "why": "打完"}}.get(screen, {"kind": "shoot", "why": ""})


def run(name, rels, acc=None, start=True, **kw):
    frames = ([([{"screen": "team", "text": "", "x": 0, "y": 0}], "")] if start else []) + [frame(r, BATTLE) for r in rels]
    dev = Dev(name, frames + [([{"screen": "end", "text": "", "x": 0, "y": 0}], "")])
    logs = []
    try:
        r = F.play_stage(dev, dict({"target": {"id": "t"}}, **(acc or {})), "", screens=Screens, timeout_s=9999,
                         stopped_fn=lambda: False, log_fn=logs.append, **kw)
    except F.RoundFailed as e:
        r = e
    return dev, r, logs


def deg_of(d):
    (ax, ay), (bx, by) = d[1], d[2]
    return math.degrees(math.atan2(by - ay, (ax - bx) * ASP)) % 360


o = "demo/iphone8/"
dev, r, logs = run("iphone8", [o + "121755"] * 6 + [o + "121814"] * 2)
check("沒有球號的帳號：開場記住球，第 1 發就瞄準最近的隊友（第 2 顆）",
      r == "done" and len(dev.drags) == 1 and "第 1 顆→第 2 顆（最近隊友）" in dev.drags[0][3] and "球圖" in dev.drags[0][3], f"{r} {dev.drags} {logs}")
p1, p2 = t8_pos = (BT.OPEN_X[0], 0.6529), (BT.OPEN_X[1], 0.6889)
check("發射方向就是自己→目標的方向", dev.drags and abs((deg_of(dev.drags[0]) - TC.direction(p1, p2, ASP) + 180) % 360 - 180) < 2,
      dev.drags and (deg_of(dev.drags[0]), TC.direction(p1, p2, ASP)))
dev, r, logs = run("iphone8", ["../turn/roa_open/first_stop.jpg"] + [f"../turn/roa_open/f{k:02d}.jpg" for k in range(5, 12)] + [o + "121814"] * 2)
check("12/1 實測一發都沒射的那一場（真實連拍）→ 第 5 張記住球，瞄準第 2 顆的真正位置",
      len(dev.drags) == 1 and "第 1 顆→第 2 顆" in dev.drags[0][3] and "球圖" in dev.drags[0][3]
      and abs((deg_of(dev.drags[0]) - TC.direction((BT.OPEN_X[0], 843 / 1334), (BT.OPEN_X[1], 918 / 1334), ASP) + 180) % 360 - 180) < 6,
      f"{r} {dev.drags} {logs}")
dev, r, logs = run("iphone8", [o + "121755"] * 6 + [o + "121801"] + [o + "121814"] + [o + "121831"] * 3 + [o + "121842"])
check("整場：第 1 發 → 球停 → 輪到第 4 顆再瞄準看得到的隊友",
      len(dev.drags) == 2 and "第 4 顆→" in dev.drags[1][3] and "輪流" not in str(dev.drags), dev.drags)
dev, r, logs = run("iphone8", [o + "121755"] * 60, start=False)
check("沒有球號、也沒看到自己出擊（不確定是開場）→ 一發都不射，停下來寫明原因、留圖",
      isinstance(r, F.RoundFailed) and not dev.drags and "找不到自己的球" in str(r) and "no_target" in dev.kept, f"{r} {dev.drags} {dev.kept}")
t0 = NOW[0]
dev, r, logs = run("iphone8", [o + "121755"] * 60, start=False)
check("找不到依據：約 40 秒就停，不會等到 10 分鐘逾時", 35 <= NOW[0] - t0 <= 60, NOW[0] - t0)
dev, r, logs = run("iphone8", [o + "121814"] * 400)
check("一直認不出輪到誰 → 不盲射，停下來寫明原因、留圖", isinstance(r, F.RoundFailed) and not dev.drags and "輪到誰" in str(r) and "no_turn" in dev.kept, f"{r} {dev.drags}")
dev, r, logs = run("iphone8", ["live1111/iphone8_timeout_slot1"] * 3 + [o + "121814"])
check("有球號的單人畫面：文字辨識讀不到也能用樣板瞄準", len(dev.drags) == 1 and "球號" in dev.drags[0][3] and "第 1 顆→第 2 顆" in dev.drags[0][3], dev.drags)
dev, r, logs = run("iphone8", [o + "121755"] + [o + "121854"] * 60, paused_fn=lambda n=[0]: n.__setitem__(0, n[0] + 1) or n[0] == 1)
check("按出擊後暫停過，再看到打到一半、沒有球號的畫面 → 不當成開場，一發都不射", not dev.drags and "找不到自己的球" in str(r), f"{r} {dev.drags}")
for rel, me in (("live1125/iphone8_timeout_1124-094055", 1), ("live1125/iphone8_timeout_1125-103923", 4)):
    dev, r, logs = run("iphone8", [rel] * 3 + [o + "121814"])
    check(f"以前整關沒出手的畫面 {rel[-11:]}：現在輪到第 {me} 顆會瞄準出手，不是盲射",
          len(dev.drags) == 1 and f"第 {me} 顆→" in dev.drags[0][3], f"{r} {dev.drags} {logs}")
dev, r, logs = run("ipad", ["demo/ipad/121502"] * 3 + ["demo/ipad/121510"] * 2, {"aim": "rotate"})
check("帳號記憶裡留著舊的 rotate → 照最近隊友打，不會輪流角度", len(dev.drags) == 1 and "最近隊友" in dev.drags[0][3], dev.drags)
dev, r, logs = run("iphone8", ["live1111/iphone8_timeout_slot1"] * 3 + [o + "121814"], {"aim": "route", "target": {"id": "t", "route": {"focus": "enemy", "kinds": ["pierce"] * 4}}})
check("單人選「自動選路線」真的會算路線（以前默默變成最近隊友）", len(dev.drags) == 1 and "自動選路線" in dev.drags[0][3] and "不能用" not in dev.drags[0][3], dev.drags)
# 沒量過牆的裝置：用拿掉 field 的 profile 副本測（2026-12-08 起 iPad、主手機都有 field，見 devices.py）
_ipad_prof = D.PROFILES["ipad"]
D.PROFILES["ipad"] = {k: v for k, v in _ipad_prof.items() if k != "field"}
try:
    dev, r, logs = run("ipad", ["demo/ipad/121502"] * 3 + ["demo/ipad/121510"] * 2, {"aim": "route"})
finally:
    D.PROFILES["ipad"] = _ipad_prof
check("沒量過牆（iPad 拿掉 field 的副本）：自動選路線改撞最近隊友，日誌寫明原因", len(dev.drags) == 1 and "還沒量過牆" in dev.drags[0][3], dev.drags)
dev, r, logs = run("ipad", ["demo/ipad/121502"] * 3 + ["demo/ipad/121510"] * 2, {"aim": "route"})
check("iPad 現在有 field：自動選路線真的會算路線（不是「還沒量過牆」退路）",
      len(dev.drags) == 1 and "自動選路線" in dev.drags[0][3] and "還沒量過牆" not in dev.drags[0][3] and "不能用" not in dev.drags[0][3], dev.drags)

# 每發都有紀錄
recs = [json.loads(x) for x in open(os.path.join(shot_log.DIR, shot_log.FILE), encoding="utf-8")]
solo = [x for x in recs if x["party"] == 1]
check("單人每一發都有紀錄：目標種類、為什麼、怎麼知道輪到誰、球的位置來源",
      solo and all(x["me"] and x["kind"] in ("ally", "enemy", "boss", "route") and x["why"] and x["turn_how"] and x["src"] and x.get("before_jpg") for x in solo), solo[:1])
check("球停下、敵人行動前的畫面有記下來（end）", any(x.get("end") for x in solo), [x.get("end") for x in solo][:3])

# ---------- 每批檢討 ----------
import battle_review as BR  # noqa: E402
foes_n = lambda n: [{"x": .1 * k, "y": .2} for k in range(n)]
row = lambda k=0, **kw: dict({"t": 1000.0 + k, "run": "r1", "dev": "iphone8", "stage": "roa", "party": 1, "me": 1, "sure": True, "blind": 0,
                              "pulls": [[0, 1]], "kind": "ally", "why": "x", "fallback": "", "turn_how": "圓牌", "src": {"1": "球號"},
                              "enemies": foes_n(5), "end": {"enemies": foes_n(3)}}, **kw)
check("出手前 5 隻、敵人行動前 3 隻 → 少 2 隻", BR.effect(row()) == 2)
for what, kw in (("拉了兩次", {"pulls": [[0, 1], [2, 1]]}), ("沒有敵人行動前的畫面", {"end": None}), ("之後一隻都看不到（清關或特效蓋住）", {"end": {"enemies": []}}),
                 ("不確定輪到自己", {"sure": False}), ("只有敵人行動後的畫面（after）", {"end": None, "after": {"enemies": foes_n(1)}})):
    check(f"不能拿來看效果：{what}", BR.effect(row(**kw)) is None)
clear_ = dict(battle=2, end={"enemies": []}, after={"battle": 3, "turn": 2})
check("敵人清空、下一顆出手前關卡剛好加 1 → 這一發清完一關", BR.cleared(row(**clear_)))
for what, kw in (("關卡沒變（可能是特效蓋住）", {"after": {"battle": 2, "turn": 2}}), ("一次跳兩關（中間有別人出手）", {"after": {"battle": 4, "turn": 2}}),
                 ("下一顆不是接著的那一顆（中間有別顆出手）", {"after": {"battle": 3, "turn": 4}}),
                 ("讀不到出手前是第幾關", {"battle": None}), ("讀不到之後是第幾關", {"after": None}), ("沒有球停下時的畫面", {"end": None}),
                 ("球停下時還有敵人", {"end": {"enemies": foes_n(1)}}), ("拉了兩次", {"pulls": [[0, 1], [2, 1]]}), ("不確定輪到自己", {"sure": False})):
    check(f"不能算清關：{what}", not BR.cleared(row(**{**clear_, **kw})))
rv = BR.review([row(**clear_), row(1)])
check("檢討寫出清關的發數", rv["cleared"] == 1 and any("換到下一關：1 發" in t for t in BR.text(rv)), BR.text(rv))
rv = BR.review([row(k) for k in range(12)])
check("12 發都能比：可以看效果，沒有要處理的事", rv["effect"] == {"n": 12, "less": 12, "same": 0, "more": 0, "usable": True} and rv["todo"] == [], rv)
rv = BR.review([row(k, end={"enemies": foes_n(7 if k < 3 else 3)}) for k in range(12)])
check("敵人反而變多的太多 → 寫明不能用，不報效果", not rv["effect"]["usable"] and "變多" in str(rv["todo"]) and "可以看效果的 12" not in "".join(BR.text(rv)), rv["todo"])
check("樣本太少 → 寫明不足", "樣本不足" in str(BR.review([row(k) for k in range(5)])["todo"]))
rv = BR.review([row(k, fallback="指定的第 4 顆看不到") for k in range(4)] + [row(k + 9) for k in range(8)])
check("備用目標太多 → 寫出最常見的原因", any("指定的第 4 顆看不到" in t for t in rv["todo"]), rv["todo"])
check("沒寫打什麼目標的發數會被抓出來", "沒有寫打什麼目標" in str(BR.review([row(kind=None)])["todo"]))
check("只取最近一批（隔 30 分鐘以上就是另一批）", [r["t"] for r in BR.last_batch([row(), row(5000), row(5010)])] == [6000.0, 6010.0])
with open(os.path.join(shot_log.DIR, shot_log.FILE), "w", encoding="utf-8") as fh:
    for pid_, n_ in ((os.getpid(), 2), (1, 5)):
        for k in range(n_):
            fh.write(json.dumps(dict(row(k), pid=pid_), ensure_ascii=False) + "\n")
check("檢討只算這支程式自己打的，不混進同時在跑的別支腳本", BR.batch_text(0)[0].startswith("2 發"), BR.batch_text(0))
check("沒有紀錄也不會出錯", BR.text(BR.review([])) == ["這一批沒有出手紀錄"])

# ---------- 中斷的關卡接回：讀回記住的卡面和球的樣子 ----------
import numpy as np  # noqa: E402
import pickle  # noqa: E402
import tempfile as _tf  # noqa: E402
import battle_eyes as _BE  # noqa: E402
import turn_view as _TV  # noqa: E402
_p = os.path.join(_tf.mkdtemp(), "eyes", "a.pkl")
_full = (0.0, 0.0, 1.0, 1.0)


def board(*seeds, up=()):
    """合成畫面：每張卡放一塊看起來不同的圖案（seeds＝四張卡各是誰，None＝看不清楚）。"""
    a = np.full((1334, 750, 3), 90, np.uint8)
    for k, sd in enumerate(seeds, 1):
        y = _TV.BADGE_Y["iphone7"] - (_TV.RAISE if k in up else 0) + _TV.ART_Y[0]
        x = _TV.BADGE_X[k - 1] - 41 + _TV.ART_X[0]
        if sd is not None:
            a[y:y + 70, x:x + 56] = np.random.default_rng(sd).integers(0, 255, (70, 56, 3))
    return a


def team(seeds, tpl, fresh=False):
    e = _BE.Eyes("iphone7", _full)
    a = board(*seeds)
    e.turns.art = {k: e.turns._patch(a, k, False) for k in range(1, 5)}
    e.turns.strip_bad = {2}
    e.tracker.tpl = {n: [np.full((66, 66, 3), v, np.float32)] for n, v in tpl.items()}
    e.tracker.area = {n: [np.full((98, 98, 3), v, np.float32)] for n, v in tpl.items()}
    e.tracker.looks = {n: [_BE.BT._look(ts[0], e.tracker.area[n][0], "checked")] for n, ts in e.tracker.tpl.items()}
    e.fresh = fresh
    return e


team((1, 2, 3, 4), {}).save(_p)
_real_use = _BE.BT.Tracker.use           # 假的樣子是純色，不能真的比對，只看有沒有交給 use()
_BE.BT.Tracker.use = lambda self, looks, twins=(): (setattr(self, "looks", looks), setattr(self, "tpl", {n: [x["t"] for x in ls] for n, ls in looks.items()}),
                                                    setattr(self, "area", {n: [x["b"] for x in ls] for n, ls in looks.items()}), setattr(self, "twins", self.twins + list(twins)))
old = team((1, 2, 3, 4), {1: 10, 2: 20, 3: 30, 4: 40})
old.tracker.twins = [[1, 2]]
old.save(_p)
e2 = _BE.Eyes("iphone7", _full)
e2.pos, e2.slot, e2.turn_t, e2.opening, e2.fresh = {1: (0.5, 0.5, 1.0, "球號", 1.0)}, 1, 0.0, True, True
msg = e2.load(_p, 100.0)
check("接回：位置和輪次都要重看，射過就不算開場", "4 顆球" in msg and not e2.pos and e2.slot is None and e2.turn_t == _BE.NEVER
      and not e2.opening and not e2.fresh and e2.cut, msg)
check("接回：還沒核對前，讀回來的一律不能用", not e2.turns.art and not e2.turns.strip_bad and not e2.tracker.tpl and not e2.tracker.twins)
e2._check_old(board(1, 2, 3, None))
check("接回：只對上三張卡 → 還不能用", e2.old and e2.matched == {1, 2, 3} and not e2.turns.art and not e2.tracker.tpl, e2.matched)
_before = open(_p, "rb").read()
e2.turns.art = {1: np.zeros((70, 56, 3), np.float32)}
e2.save(_p)
_d = pickle.load(open(_p, "rb"))
check("接回：核對完之前不會蓋掉舊紀錄", len(_d["art"]) == 4 and sorted(_d["tpl"]) == [1, 2, 3, 4] and _d["twins"] == [[1, 2]])
e2._check_old(board(None, None, None, 4, up=(4,)))
check("接回：分幾張圖、浮起來的卡也算，四張都對上才啟用", e2.old is None and e2.used_old and sorted(e2.turns.art) == [1, 2, 3, 4]
      and e2.turns.strip_bad == {2} and sorted(e2.tracker.tpl) == [1, 2, 3, 4] and [1, 2] in e2.tracker.twins, (e2.matched, e2.tracker.twins))
check("接回：這一場自己認到的卡面優先", float(e2.turns.art[1].max()) == 0.0)
for what, now_ in (("換一張卡", (1, 2, 3, 9)), ("換三張卡", (1, 7, 8, 9)), ("同樣的卡換位置", (2, 1, 3, 4))):
    e3 = _BE.Eyes("iphone7", _full)
    e3.load(_p, 100.0)
    for _ in range(_BE.OLD_TRIES * 3):
        e3._check_old(board(*now_))
    check(f"接回：{what} → 怎麼看都不啟用", e3.old and not e3.used_old and not e3.turns.art and not e3.tracker.tpl, e3.matched)
    e3.turns.art = {k: np.zeros((70, 56, 3), np.float32) for k in range(1, 5)}
    for _ in range(_BE.OLD_TRIES):
        if e3.old:
            e3._check_old(board(*now_))
    check(f"接回：{what}，自己已經認得四張卡 → 整份丟掉，之後才存新的", e3.old is None and not e3.used_old and not e3.tracker.tpl)
e3 = _BE.Eyes("iphone7", _full)
e3.load(_p, 100.0)
e3._check_old(board(1, 2, 3, None))
e3.interrupt()
e3._check_old(board(None, None, None, 4))
check("接回：中斷過要重新核對四張", e3.old and not e3.used_old and e3.matched == {4}, e3.matched)

f0 = team((1, 2, 3, 4), {}, fresh=True)
f0.save(_p)
e4 = _BE.Eyes("iphone7", _full)
check("接回：上次一發都沒射 → 卡面還沒對上，先不當開場", "照開場" in e4.load(_p, 100.0) and not e4.opening and e4.waiting and e4.fresh and e4.start_t == 100.0)
e4._check_old(board(1, 2, 3, 4))
check("接回：四張卡面都對上 → 才照開場處理", e4.used_old and e4.opening and not e4.waiting)
e4 = _BE.Eyes("iphone7", _full)
e4.load(_p, 100.0)
e4.interrupt()
e4._check_old(board(1, 2, 3, 4))
check("接回：等卡面時中斷過 → 不再當開場", not e4.opening and not e4.fresh)
e4 = _BE.Eyes("iphone7", _full)
e4.load(_p, 100.0)
e4.fired(1, (0.2, 0.6))
e4.save(_p)
e5 = _BE.Eyes("iphone7", _full)
check("接回：還沒核對完就射了 → 下次不能再當開場", "照開場" not in e5.load(_p, 100.0) and not e5.opening and len(e5.old["art"]) == 4)
for what, fn in (("出手", lambda e: e.fired(1, (0.2, 0.6))), ("中斷", lambda e: e.interrupt())):
    e6 = _BE.Eyes("iphone7", _full)
    e6.start(5.0)
    was = e6.fresh
    fn(e6)
    check(f"開場後{what}過 → 之後存檔都不算開場", was and not e6.fresh)
for what, dev_, change in (("別台裝置", "iphone8", {}), ("超過一天", "iphone7", {"t": time.time() - _BE.KEEP_S - 5}),
                           ("時間在未來", "iphone7", {"t": time.time() + 999}), ("少一張卡面", "iphone7", {"art": {1: 0, 2: 0, 3: 0}}),
                           ("格式不同", "iphone7", {"tpl": 5})):
    d_ = pickle.load(open(_p, "rb"))
    pickle.dump(dict(d_, **change), open(_p + "x", "wb"))
    e7 = _BE.Eyes(dev_, _full)
    check(f"接回：{what}的紀錄不用", e7.load(_p + "x", 1.0) == "" and not e7.old and not e7.opening)
open(_p + "y", "wb").write(b"broken")
open(_p + "z", "wb").write(b"cno_such_module\nX\n.")
for what, path_ in (("壞掉的檔", _p + "y"), ("讀不到的模組", _p + "z"), ("沒有檔", _p + "none"), ("不知道是哪個帳號", "")):
    e8 = _BE.Eyes("iphone7", _full)
    e8.opening = e8.fresh = True
    check(f"接回：{what} → 照沒有紀錄處理，也不算開場", e8.load(path_, 1.0) == "" and not e8.opening and not e8.fresh and not e8.old)
_BE.BT.Tracker.use = _real_use

# ---------- 出手時不知道球在哪：同一顆不能因為球停住了就再拉（2026-12-01 21:59 A28 半自動） ----------
for known_, want_ in ((False, False), (True, True)):
    e9 = _BE.Eyes("iphone7", _full)
    e9.solo, e9.slot, e9.turn_t = True, 1, 0.0
    e9.fired(1, (0.5, 0.3) if known_ else None)
    for t_ in (100.0, 101.0):
        e9.last_t, e9.seen_t = e9.seen_t, t_
        for n_, x_ in ((1, 0.5), (2, 0.2)):
            e9.add(n_, x_, 0.3, t_, "球號")
    got9 = e9.ready(50.0, 5.0, True)
    if not known_:
        e9.shot = (4, 0.8, 0.6, 1.0, 0)                    # 更早的一發留下的紀錄
        e9.own_shot()
        e9.slot, e9.turn_t = 1, 0.0
        for t_ in (200.0, 201.0):
            e9.last_t, e9.seen_t = e9.seen_t, t_
            e9.add(1, 0.5, 0.3, t_, "球號")
        check("使用者自己出手：就算之前有別顆的紀錄，這一顆停住也不能再拉", 1 not in e9.ready(150.0, 5.0, True) and e9.acted)
    check(f"重拉：出手時{'知道' if known_ else '不知道'}球在哪 → {'停在原位可以再拉' if want_ else '不能再拉'}，別顆照樣看得到", (1 in got9) == want_ and 2 in got9, got9)

# ---------- 2026-12-06 開新的一場：上一場同一隊確認過的球樣子，卡面對上的格才沿用（Eyes.carry） ----------
_c = os.path.join(_tf.mkdtemp(), "x_last.pkl")
_eA = _BE.Eyes("iphone7", _full)
_art = {k: _eA.turns._patch(board(1, 2, 3, 4), k, False) for k in range(1, 5)}
_lk = {n: [dict(x, turns=set(x["turns"])) for x in ls] for n, ls in mem1202["looks"].items()}   # 真的樣子：第 3 顆只在一個回合看過
pickle.dump({"t": time.time(), "dev": "iphone7", "art": _art, "looks": _lk, "labelled": True}, open(_c, "wb"))
_ec = _BE.Eyes("iphone7", _full)
_msg = _ec.carry(_c)
check("開新的一場：只帶兩個回合確認過的樣子（第 3 顆只看過一回合，不帶）", sorted(_ec.carry_d) == [1, 2, 4] and "1、2、4" in _msg
      and not _ec.tracker.tpl, (sorted(_ec.carry_d), _msg))
_ec._check_carry(board(1, 2, 3, 99))                      # 第 4 格換了幫手
check("卡面對上的格（1、2）才沿用；第 4 格卡面不同不沿用", _ec.carried == {1, 2} and sorted(_ec.tracker.tpl) == [1, 2]
      and sorted(_ec.carry_d) == [4], (_ec.carried, sorted(_ec.tracker.tpl), sorted(_ec.carry_d)))
check("沿用的樣子和上一場確認過的一樣（12/2 停下的畫面就是靠第 1 顆這些樣子找到的）",
      all(np.array_equal(a_, b_) for a_, b_ in zip(_ec.tracker.tpl[1], t12.tpl[1])) and len(_ec.tracker.tpl[1]) == len(t12.tpl[1]))
for _ in range(_BE.OLD_TRIES):
    _ec._check_carry(board(1, 2, 3, 99))
check("這場四張卡還沒認全（卡片還在進場）→ 不算張數，不丟", sorted(_ec.carry_d) == [4] and _ec.carry_miss == 0, _ec.carry_miss)
_ec.turns.art = dict(_art)
for _ in range(_BE.OLD_TRIES):
    _ec._check_carry(board(1, 2, 3, 99))
check(f"四張卡認全後看了 {_BE.OLD_TRIES} 張還對不上的格就丟掉", not _ec.carry_d and _ec.carried == {1, 2})
check("沿用的樣子有標記（carried）", all(x.get("carried") for x in _ec.tracker.looks[1]))
_tc = _BE.BT.Tracker()
_tc.labelled = True
_mine = [dict(x, turns={7, 8}) for x in _lk[2][:1]]                    # 這一場自己在兩個回合確認的，和沿用的不一樣
_tc.use({1: [dict(x, carried=True) for x in _lk[1]] + _mine})
check("沿用的和這場自己確認的衝突 → 丟掉沿用的、用這場的（不比沒沿用差）", _tc.dropped == {1} and len(_tc.tpl.get(1, [])) == 1
      and np.array_equal(_tc.tpl[1][0], _lk[2][0]["t"]) and not any(x.get("carried") for x in _tc.looks[1]), (_tc.dropped, len(_tc.tpl.get(1, []))))
_tc2 = _BE.BT.Tracker()
_tc2.labelled = True
_tc2.use({1: [dict(x, carried=True) for x in _lk[1]] + [dict(x, turns={7}) for x in _lk[2][:1]]})
check("這場的還只看過一回合 → 先用沿用的", not _tc2.dropped and len(_tc2.tpl.get(1, [])) == len(t12.tpl[1]), (_tc2.dropped, len(_tc2.tpl.get(1, []))))
pickle.dump({"t": time.time(), "dev": "iphone7", "art": _art, "labelled": True,
             "looks": {1: [dict(x, carried=True) for x in _lk[1]], 2: _lk[2]}}, open(_c, "wb"))
_ey = _BE.Eyes("iphone7", _full)
_ey.carry(_c)
check("上一場自己也是沿用來的樣子不再往下傳（不會永遠不過期）", sorted(_ey.carry_d) == [2], sorted(_ey.carry_d))
pickle.dump({"t": time.time(), "dev": "iphone7", "art": _art, "labelled": True,
             "looks": {1: [dict(x, carried=True, own={4, 6}) for x in _lk[1]], 2: _lk[2]}}, open(_c, "wb"))
_ey2 = _BE.Eyes("iphone7", _full)
_ey2.carry(_c)
check("沿用來的、上一場自己又在兩個回合確認過 → 可以再往下傳（不會隔一場才用一次）", sorted(_ey2.carry_d) == [1, 2]
      and all(x["turns"] == {4, 6} and "own" not in x for x in _ey2.carry_d[1][1]), sorted(_ey2.carry_d))
_tl = _BE.BT.Tracker()
_tl.labelled = True
_lb4 = {4: (0.60, 0.20, 0.99)}
_tl.learn_labels(PIM["normal"], _lb4, 5)
_tl.learn_labels(PIM["normal"], _lb4, 5)
_ok4 = bool(_tl.looks.get(4))
if _ok4:
    _tl.looks[4] = [dict(x, carried=True) for x in _tl.looks[4]]
_tl.learn_labels(PIM["normal"], _lb4, 6)
_tl.learn_labels(PIM["normal"], _lb4, 6)
_tl5 = _BE.BT.Tracker()
_tl5.labelled = True
_tl5.learn_labels(PIM["normal"], _lb4, 5)
_tl5.learn_labels(PIM["normal"], _lb4, 5)
_tl5.looks[4] = [dict(x, carried=True) for x in _tl5.looks.get(4, [])]
_tl5.learn_labels(PIM["normal"], _lb4, 5)
_tl5.learn_labels(PIM["normal"], _lb4, 5)
check("回合號和上一場撞號（turns 已經有）：own 也要記到", bool(_tl5.looks.get(4)) and _tl5.looks[4][0].get("own") == {5},
      _tl5.looks.get(4) and _tl5.looks[4][0].get("own"))
_t0 = _lk[1][0]
_gm = [dict(_t0, turns={9}), dict(_t0, turns={1, 2}, carried=True, own={9}), dict(_t0, turns={3}, carried=True)]
_mm = _BE.BT._merged(_gm)
check("合併：這一場的那筆不會混進上一場的回合", not _mm.get("carried") and _mm["turns"] == {9}, _mm["turns"])
_mc = _BE.BT._merged(_gm[1:] + _gm[:1])
check("合併：沿用的那筆 turns 含上一場的，own 只有這一場的", _mc.get("carried") and _mc["turns"] == {1, 2, 3, 9} and _mc["own"] == {9},
      (_mc["turns"], _mc.get("own")))
check("同一場重新看到沿用的樣子：這一場的回合記在 own", _ok4 and _tl.looks[4][0].get("own") == {6} and 6 in _tl.looks[4][0]["turns"],
      _tl.looks.get(4) and (_tl.looks[4][0].get("own"), _tl.looks[4][0]["turns"]))
pickle.dump({"t": time.time(), "dev": "iphone7", "art": _art, "looks": _lk, "labelled": True}, open(_c, "wb"))
_ex = _BE.Eyes("iphone7", _full)
_ex.carry(_c)
_ex._check_carry(board(5, 6, 7, 8))
check("換了隊伍（四張卡都不同）→ 一格都不沿用", not _ex.carried and not _ex.tracker.tpl)
_ex._check_carry(board(2, 1, 3, 4))
check("同樣的角色換了位置 → 換位的格不沿用（第 4 格沒換可以用；第 3 格本來就不帶）", _ex.carried == {4} and 1 not in _ex.tracker.tpl and 2 not in _ex.tracker.tpl, _ex.carried)
check("別台裝置的紀錄 → 不用", _BE.Eyes("iphone8", _full).carry(_c) == "")
pickle.dump({"t": time.time() - _BE.KEEP_S - 1, "dev": "iphone7", "art": _art, "looks": _lk, "labelled": True}, open(_c, "wb"))
check("超過一天的紀錄 → 不用", _BE.Eyes("iphone7", _full).carry(_c) == "")
pickle.dump({"t": time.time(), "dev": "iphone7", "art": _art, "looks": {3: _lk[3]}, "labelled": True}, open(_c, "wb"))
check("沒有確認過的樣子 → 不用", _BE.Eyes("iphone7", _full).carry(_c) == "")
open(_c, "wb").write(b"broken")
check("檔案壞了 → 當成沒有", _BE.Eyes("iphone7", _full).carry(_c) == "" and not _BE.Eyes("iphone7", _full).carry_d)
check("沒有這個檔 → 當成沒有", _BE.Eyes("iphone7", _full).carry(_c + ".none") == "")
import farm_training as _FT  # noqa: E402


class _Dv:
    name = "iphone8"


check("上一場的檔名和接回用的不同（不會被當成接回）", _FT.last_eyes_file(_Dv(), {"key": "A"}).endswith("_last.pkl")
      and _FT.last_eyes_file(_Dv(), {"key": "A"}) != _FT.eyes_file(_Dv(), {"key": "A"}) and _FT.last_eyes_file(_Dv(), {}) == "")
_src = open(os.path.join(ROOT, "ms", "battle", "loop.py"), encoding="utf-8").read()   # 主迴圈 2026-12-07 從 farm_training.py 搬到這裡
check("打完才把接回用的檔改名留給下一場；開新的一場先刪接回用的檔再讀上一場的",
      "os.replace(eyes_file(dev, mem_acc), last_eyes_file(dev, mem_acc))" in _src
      and _src.index("os.remove(eyes_file(dev, mem_acc))      # 開新的一場") < _src.index("eyes.carry(last_eyes_file(dev, mem_acc))"))

# ---------- 2026-12-06 真實畫面：輪到的球在最上排、球號被血條蓋住，靠上一場留下的樣子找到（A01 隊伍 1） ----------
_LH = lambda n: os.path.join(ROOT, "tools", "fixtures", "label_hidden", n)
_dl = pickle.load(open(_LH("a01_team1_last.pkl"), "rb"))
_tr = BT.Tracker()
_tr.labelled = True
_tr.use({n: [dict(x, carried=True) for x in BT._trusted(ls, True)][:BT.LOOKS] for n, ls in _dl["looks"].items() if BT._trusted(ls, True)})
for _f, _n, _eye in (("a01_235648_1st_top.jpg", 1, (0.88, 0.135)), ("a01_001644_3rd_top.jpg", 3, (0.775, 0.13)),
                     ("a01_0016_3rd_under_enemy_bar.png", 3, (0.853, 0.142))):
    _im = V.load(_LH(_f), (0, 0, 1, 1))
    _lb = {k: v[:2] for k, v in V.find_labels(_im).items()}
    _fd = _tr.see(_im, _lb)
    _g = _fd.get(_n) or _tr.faint(_im, _n, {k: v for k, v in {**_lb, **{k: v[:2] for k, v in _fd.items()}}.items() if k != _n})
    _cv = _im.copy()
    if _g:
        _x, _y = int(_g[0] * _im.shape[1]), int(_g[1] * _im.shape[0])
        _cv[max(0, _y - 70):_y + 60, max(0, _x - 60):_x + 60] = _cv[max(0, _y - 70):_y + 60, max(0, _x - 60):_x + 60].mean((0, 1))
    _f2 = _tr.see(_cv, _lb)
    _g2 = _f2.get(_n) or _tr.faint(_cv, _n, {k: v for k, v in {**_lb, **{k: v[:2] for k, v in _f2.items()}}.items() if k != _n})
    check(f"真實停下畫面 {_f}：用上一場的樣子找到第 {_n} 顆（和肉眼位置差 0.015 內），蓋掉就找不到",
          _g is not None and abs(_g[0] - _eye[0]) < 0.015 and abs(_g[1] - _eye[1]) < 0.015 and _g2 is None, (_g, _g2))
_tr3 = BT.Tracker()
_tr3.labelled = True
_tr3.use({n: [dict(x, carried=True) for x in BT._trusted(ls, True)][:BT.LOOKS] for n, ls in _dl["looks"].items() if n != 4 and BT._trusted(ls, True)})
_im = V.load(_LH("a01_235648_1st_top.jpg"), (0, 0, 1, 1))
check("限制：幫手（第 4 格）這一場還沒有樣子 → 還是找不到（see 要四顆都有樣子）", _tr3.see(_im, {k: v[:2] for k, v in V.find_labels(_im).items()}) == {})

# ---------- 程式裡不能再有沒依據的出手 ----------
for name in ("farm_training.py", "farm_coop.py", "farm_event.py", "event_screens.py", "web_console.py", "ms/battle/loop.py"):
    src = open(os.path.join(ROOT, name), encoding="utf-8").read()
    ids = {n.id for n in ast.walk(ast.parse(src)) if isinstance(n, ast.Name)} | {n.name for n in ast.walk(ast.parse(src)) if isinstance(n, ast.FunctionDef)} | \
          {n.attr for n in ast.walk(ast.parse(src)) if isinstance(n, ast.Attribute)}
    check(f"{name} 沒有輪流角度和盲射的程式", not ids & {"ANGLES", "blind_fire", "shot_vector", "BLIND_S", "DUO_FORCE_S"}, ids & {"ANGLES", "blind_fire", "shot_vector", "BLIND_S", "DUO_FORCE_S"})
html = open(os.path.join(ROOT, "console.html"), encoding="utf-8").read()
check("指揮艙沒有「輪流角度」這個選項", 'data-a="rotate"' not in html and "輪流角度" not in html)
for f in glob.glob(os.path.join(ROOT, "stages", "*.json")):
    check(f"關卡設定 {os.path.basename(f)} 沒有輪流角度", json.load(open(f, encoding="utf-8")).get("aim") != "rotate")

print("\nALL TESTS PASSED" if not FAILS else f"\n{len(FAILS)} FAILED")
sys.exit(1 if FAILS else 0)
