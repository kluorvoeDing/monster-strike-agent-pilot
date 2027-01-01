"""攻擊倒數（ms/battle/countdown.py）的離線測試。全部用真實截圖（只讀），不碰手機、不啟動伺服器。

正解（GROUND_TRUTH）是 2026-12-07 逐張看圖人工標的：每隻敵人用 view.targets 找到的血條中心（750 寬的 px）當鍵，
值是畫面上屬於牠的倒數裡最小的那個；看不到倒數是 None；被球或畫面邊緣擋住、看不清楚的寫成 (值, None)，兩個都算對。
BOSS（boss=True，ONNX 或手做樣板）另外比：所有 BOSS 目標的 cd 取最小值。
圖的來源：tools/fixtures/smart_1207、board，以及 tools/fixtures/countdown/（從 .debug_captures/shots/ 複製的出手前截圖，iphone7、iphone8，保留原檔名與子目錄）。
countdown.py 的樣板（TEMPLATE_SRC）是用別的場次做的；20261204-090748_005 雖然在量門檻的 160 張裡，但沒有被拿來做樣板。
這些圖都已進版控（tools/fixtures/countdown/）：沒有 .debug_captures/ 也完整跑；真的缺檔時才會印「略過」。

負樣本：
- tools/fixtures/hitbox/*_hit.png（出手中的 300x300 裁圖）：連擊數「NHits」、傷害數字、球號 1st～4th、「縮時!」、Strike Shot 字樣，
  逐張看過沒有倒數；整張都不能找到任何數字。
- 沒有敵人的整張畫面（過場、開場）：整個戰場都不能找到任何數字。
"""
import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tools")]
os.environ.setdefault("MS_SHOTS_DIR", tempfile.mkdtemp(prefix="ms_shots_"))       # 不寫進真正的 shots.jsonl／runs.jsonl
os.environ.setdefault("MS_CONSOLE_DATA", tempfile.mkdtemp(prefix="ms_console_"))
os.environ["MS_USE_ONNX"] = "1"
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

from ms.battle import countdown as C  # noqa: E402
from ms.battle import view as V  # noqa: E402

FX = os.path.join(ROOT, "tools", "fixtures")
SHOTS = os.path.join(FX, "countdown")
FULL = (0.0, 0.0, 1.0, 1.0)
bad = 0


def check(name, ok, info=""):
    global bad
    bad += not ok
    print(("✅ " if ok else "❌ ") + name + ("" if ok else f"：{info}"))


# (檔案, 關卡（手做 BOSS 樣板用；"" 走 ONNX）, {(血條 x, 血條 y): 倒數}, BOSS 的最小倒數（沒有 BOSS 不寫）)
GROUND_TRUTH = [
    # 藍騎士 4／3、藍恐龍 2、綠青蛙 2
    ("tools/fixtures/smart_1207/195621_001_before.jpg", "",
     {(93, 364): 3, (656, 370): 3, (281, 633): 2, (468, 633): 2}, None),
    # 上排青蛙／恐龍 2；香菇頭上 2（右下 3）；左下騎士 4／3
    ("tools/fixtures/smart_1207/195621_002_before.jpg", "",
     {(281, 258): 2, (468, 262): 2, (656, 349): 2, (93, 357): 2, (656, 731): 2, (281, 735): 2, (468, 738): 2,
      (93, 744): 3}, None),
    # 紅龍 2（右上那隻被 3rd 球擋住一半）；下排 5／2；BOSS 5、7、3
    ("tools/fixtures/smart_1207/195621_004_before.jpg", "",
     {(374, 358): 2, (656, 404): (2, None), (93, 409): 2, (93, 886): 2, (656, 892): 2}, 3),
    # BOSS 5、7、11、2（兩位數 11）
    ("tools/fixtures/smart_1207/195621_007_before.jpg", "",
     {(656, 328): 2, (374, 361): 2, (93, 596): 2, (374, 844): 2, (656, 919): 2}, 2),
    # 上面兩隻 3；BOSS 2、7、5。右下兩隻的血條被球蓋住（不在 targets 裡），牠們的 3、2 不能算給別人
    ("tools/fixtures/smart_1207/200037_002_before.jpg", "",
     {(363, 309): 3, (327, 459): 3}, 2),
    # 烏龜 3／5、中頭目 4／7／11／3；畫面上有很多粉紅的「10,108」
    ("tools/fixtures/smart_1207/200037_004_before.jpg", "",
     {(257, 328): 3, (163, 524): 3, (527, 587): 3, (210, 716): 3, (374, 863): 3, (585, 922): 3}, None),
    # 紅字 1（蛇壺）；BOSS 3、2、6
    ("tools/fixtures/smart_1207/200037_006_before.jpg", "",
     {(210, 318): 1, (173, 466): 2, (374, 592): 2, (574, 721): 2}, 2),
    # 三隻紅字 1（中間那隻的 1 有一半在 4th 球後面）
    ("tools/fixtures/smart_1207/200037_007_before.jpg", "",
     {(210, 313): 2, (171, 471): 1, (374, 585): 1, (574, 727): 1}, None),
    # 兔子 2／5、2／4；左邊鳥 3；中間那隻鳥看不到倒數；BOSS 7、11、5、2
    ("tools/fixtures/smart_1207/200037_010_before.jpg", "",
     {(281, 336): 2, (140, 377): 2, (70, 739): None, (503, 850): 2, (128, 885): 3, (644, 893): 2}, 2),
    # 疊成兩排的兔子，每隻都是紅字 1（球號 1st～4th 在下面）
    ("tools/fixtures/board/kemono_none.jpg", "kemono",
     {(210, 455): 1, (538, 458): 1, (538, 558): 1, (210, 566): 1, (539, 688): 1, (210, 692): 1, (210, 796): 1,
      (538, 809): 1}, None),
    # 手做樣板的 BOSS（只有 x、y、r，沒有 box）1、2、3、6；4th 球號是金黃色字；29 是白色連擊數
    ("tools/fixtures/board/kemono_boss1.jpg", "kemono",
     {(151, 455): 1, (234, 470): 1, (492, 831): 1}, 1),
    # 同一關 BOSS 2、3、7、1，BOSS 右邊的紅 1 緊貼著右下兔子（兔子自己的 1 在牠右邊）；上排五隻、下排兩隻都是 1
    ("tools/fixtures/board/kemono_boss3.jpg", "kemono",
     {(384, 428): 1, (281, 459): 1, (491, 459): 1, (175, 474): 1, (574, 480): 1, (210, 803): 1, (538, 807): 1}, 1),
    # 烤豬 BOSS 2、5、1（1 在盤子下面）；小怪 1、2、1
    ("tools/fixtures/countdown/iphone8/20261206-054901_001_before.jpg", "",
     {(187, 679): 1, (562, 689): 2, (374, 692): 1}, 1),
    # iPhone 7：鯨魚 BOSS 1、2、1、6；史萊姆紅字 1（上面那隻疊在 2nd 球號上）；齒輪機關的青色小數字不是敵人
    ("tools/fixtures/countdown/iphone7/20261204-090748_005_before.jpg", "",
     {(187, 310): 1, (503, 349): 2, (609, 550): 1}, 1),
    # iPhone 7：整個畫面泛綠（特效），兩隻紅字 1（右邊那隻貼著畫面邊緣）
    ("tools/fixtures/countdown/iphone7/20261204-084052_003_before.jpg", "",
     {(70, 798): 1, (691, 804): (1, None)}, None),
    # iPhone 7：只有 BOSS 5、2、3、1
    ("tools/fixtures/countdown/iphone7/20261203-234611_009_before.jpg", "", {}, 1),
    # 火山背景（整個畫面偏黃）：小怪 2／4、2／3；BOSS 4、6、1、2
    ("tools/fixtures/countdown/iphone8/20261206-055136_004_before.jpg", "",
     {(128, 868): 2, (620, 873): 2}, 1),
    # 紫色背景：小怪 2、1、1、1；BOSS 3、2、5、8（ONNX 給了兩個框）
    ("tools/fixtures/countdown/iphone8/20261204-084756_004_before.jpg", "",
     {(70, 317): 2, (492, 471): 1, (492, 816): 1, (70, 965): 1}, 2),
]

# 出手中的裁圖：逐張看過，都沒有倒數（有連擊數、傷害數字、球號、縮時、Strike Shot）
NEG_CROPS = [
    "20261203-003632_003_film_135_hit.png",     # 396,34x 傷害、3rd 球號、紅心
    "20261205-173155_001_film_168_hit.png",     # Strike Shot、縮時!、1st
    "20261205-173155_003_film_233_hit.png",     # 1,181,250 傷害、3rd、Hits
    "20261205-174038_002_film_156_hit.png",     # 2,135,734 傷害、2nd、爆炸特效
    "20261205-205335_001_film_233_hit.png",     # 4Hits（黃字）、縮時!、1st
    # 20261205-210053_005_film_222_hit.png 本來也放這裡，放大看左下傷害數字底下其實有一個被蓋住的黃 2（門檻放寬後認得出來），已拿掉
    "20261205-234340_002_film_117_hit.png",     # 78,199 傷害、2nd、4th
    "20261205-234711_001_film_322_hit.png",     # 4Hits、1st
    "20261205-235332_001_film_261_hit.png",     # 3Hits（橘字）、1st
    "20261206-001038_001_film_134_hit.png",     # 14Hits（橘黃大字）、891,841 傷害
    "20261206-053907_007_film_148_hit.png",     # 103,888 傷害、3rd、紅心
    "20261206-054521_001_film_194_hit.png",     # 32Hits（橘黃大字）、2,469,513 傷害、Strike Shot
    "20261206-060456_002_film_154_hit.png",     # 43Hits、2nd、紅心
    "20261206-060723_001_film_194_hit.png",     # 640,998 傷害、1st
    "20261206-061412_001_film_167_hit.png",     # Strike Shot、1st
]
NEG_FRAMES = [
    "tools/fixtures/eyes_part/cutin.jpg",              # 角色過場（10 回合以內擊破…）
    "tools/fixtures/turn/goldframe_ok_clear.png",
    "tools/fixtures/turn/goldframe_ok_opening.png",
]


def rel(p):
    return os.path.join(ROOT, p)


def have(p):
    if os.path.exists(rel(p)):
        return True
    print(f"⚠️  略過（沒有這個檔）：{p}")
    return False


def accept(want, got):
    return got in want if isinstance(want, tuple) else got == want


# ---------- 1. 樣板來源：照 TEMPLATE_SRC 重算，要和內嵌的樣板一樣 ----------
for d, src in C.TEMPLATE_SRC.items():
    if not all(have(os.path.join("tools", "fixtures", "countdown", f)) for f, _, _ in src):
        continue
    color = {"2": "yel", "r1": "red"}.get(d, "cya")
    vs, miss = [], []
    for f, x, y in src:
        a = V.load(os.path.join(SHOTS, f), FULL)
        g = None
        for gg in C.glyphs(a):
            if gg["color"] == color and gg["x"] == x and gg["y"] == y:
                g = gg
                break
        if g is None:
            miss.append(f)
        else:
            vs.append(g["v"])
    if miss or not vs:
        check(f"樣板 {d}：來源 {len(src)} 個字都找得到", False, miss)
        continue
    t = "".join(str(int(round(float(v) * 9))) for v in np.mean(vs, axis=0).flatten())
    diff = sum(abs(int(p) - int(q)) for p, q in zip(t, C._TPL[d]))
    check(f"樣板 {d}：{len(src)} 個來源字重算和內嵌的一樣", diff == 0, f"差 {diff}")

# ---------- 2. 正解 ----------
tot = right = false_rep = miss_n = 0
boss_tot = boss_right = 0
details = []
for f, stage, want, boss_want in GROUND_TRUTH:
    if not have(f):
        continue
    a = V.load(rel(f), FULL)
    ts = V.targets(a, None, stage)
    W, H = a.shape[1], a.shape[0]
    out = C.attach_countdowns(a, ts)
    check(f"{os.path.basename(f)}：回傳同一個 list、每隻都有 cd／cds／urgent",
          out is ts and all("cd" in e and "cds" in e and "urgent" in e for e in ts))
    for (bx, by), w in want.items():
        e = min((e for e in ts if "bar_x" in e), key=lambda e: abs(e["bar_x"] * W - bx) + abs(e["bar_y"] * H - by),
                default=None)
        if e is None or abs(e["bar_x"] * W - bx) + abs(e["bar_y"] * H - by) > 12:
            check(f"{os.path.basename(f)} ({bx},{by})：血條還找得到", False, "view.targets 沒找到這隻（正解要重標）")
            continue
        got = e["cd"]
        tot += 1
        ok = accept(w, got)
        right += ok
        if not ok:
            if got is None:
                miss_n += 1
            else:
                false_rep += 1
            details.append(f"{os.path.basename(f)} ({bx},{by}) 正解 {w} 讀到 {got} {e['cds']}")
        if ok and got is not None:
            check(f"{os.path.basename(f)} ({bx},{by})：urgent 跟 cd == 1 一致", e["urgent"] == (got == 1))
    if boss_want is not None:
        bs = [e for e in ts if e.get("boss")]
        boss_tot += 1
        got = min((e["cd"] for e in bs if e["cd"] is not None), default=None)
        ok = got == boss_want
        boss_right += ok
        if not ok:
            if got is not None:
                false_rep += 1
            details.append(f"{os.path.basename(f)} BOSS 正解 {boss_want} 讀到 {got} {[e['cds'] for e in bs]}（BOSS 目標 {len(bs)} 個）")

print(f"正解：小怪 {right}/{tot} 對，BOSS {boss_right}/{boss_tot} 對；讀錯（誤報）{false_rep}、沒讀到 {miss_n}")
for d in details:
    print("   ", d)
check(f"小怪正確率 >= 90%（{right}/{tot}）", tot >= 40 and right >= 0.9 * tot)
check(f"BOSS 正確率 >= 75%（{boss_right}/{boss_tot}）", boss_tot >= 5 and boss_right >= 0.75 * boss_tot)
check("正解裡沒有讀錯的值（寧可 None，不可誤報）", false_rep == 0, false_rep)
check(f"正解 {len(GROUND_TRUTH)} 張 >= 12", len(GROUND_TRUTH) >= 12)
# 紅字 1 一定要認得：正解裡所有 1 都要讀到（kemono_none 疊兩排、泛綠畫面、球號旁邊）
ones = [(f, k) for f, _, want, _ in GROUND_TRUTH for k, w in want.items() if w == 1]
check(f"正解裡 {len(ones)} 個確定是 1 的小怪全部讀成 1",
      not [d for d in details if "正解 1 " in d], [d for d in details if "正解 1 " in d])

# ---------- 3. 負樣本 ----------
neg_hits = []
neg_n = 0
for name in NEG_CROPS:
    p = os.path.join(FX, "hitbox", name)
    a = np.asarray(Image.open(p).convert("RGB"), dtype=np.int16)
    ns = C.numbers(C.glyphs(a, (0.0, 1.0)))
    neg_n += 1
    if ns:
        neg_hits.append((name, [(n["cd"], int(n["cx"]), int(n["cy"])) for n in ns]))
for f in NEG_FRAMES:
    a = V.load(rel(f), FULL)
    ns = C.numbers(C.glyphs(a))
    neg_n += 1
    if ns:
        neg_hits.append((f, [(n["cd"], int(n["cx"]), int(n["cy"])) for n in ns]))
print(f"負樣本：{neg_n} 張，誤報 {len(neg_hits)} 張")
check(f"負樣本 {neg_n} 張（連擊數、傷害數字、球號、過場）都沒有找到數字", not neg_hits, neg_hits)

# 齒輪機關上的青色小數字（高 16～17 px）不是敵人倒數：090748_005 的 4、4、6、6、5 都不能出現在 numbers 裡
GEAR = "tools/fixtures/countdown/iphone7/20261204-090748_005_before.jpg"
if have(GEAR):
    a = V.load(rel(GEAR), FULL)
    gear = [(398, 243), (269, 349), (621, 372), (70, 489), (539, 665), (376, 876)]   # 外接框左上角（量自同一張圖）
    ns = C.numbers(C.glyphs(a))
    near = [n for n in ns for gx, gy in gear if abs(n["cx"] - gx - 6) < 15 and abs(n["cy"] - gy - 8) < 15]
    check("齒輪機關的小數字不算倒數", not near, near)
a = V.load(rel("tools/fixtures/board/kemono_none.jpg"), FULL)

# ---------- 4. 不能讓戰鬥迴圈當掉 ----------
try:
    r1 = C.attach_countdowns(None, [{"x": 0.5, "y": 0.5, "r": 0.07, "bar_x": 0.5, "bar_y": 0.6}])
    r2 = C.attach_countdowns(np.zeros((10, 10, 3), np.int16), [{"boss": True}])
    r3 = C.attach_countdowns(a, [])
    r4 = C.attach_countdowns(a, None)
    ok = (r1[0]["cd"] is None and r1[0]["urgent"] is False and r2[0]["cd"] is None and r3 == [] and r4 is None)
    check("壞輸入（None 圖、空 targets、缺欄位）不丟例外、cd=None", ok, (r1, r2, r3, r4))
except Exception as ex:          # noqa: BLE001
    check("壞輸入不丟例外", False, repr(ex))

# ---------- 5. 耗時 ----------
# 每張盤面跑 3 次取最快的一次當這張的耗時（check_nav 會並行跑別的測試，單次可能被搶 CPU），量的是 CPU 時間，不算等別的程式的時間；原始的最大值也印出來。
best, raw = [], []
for f, stage, _, _ in GROUND_TRUTH:
    if not os.path.exists(rel(f)):
        continue
    a = V.load(rel(f), FULL)
    ts = V.targets(a, None, stage)
    one = []
    for _ in range(3):
        t0 = time.process_time()
        C.attach_countdowns(a, ts)
        one.append((time.process_time() - t0) * 1000)
    best.append(min(one))
    raw += one
mean_ms, max_ms = float(np.mean(best)), float(np.max(best))
print(f"耗時（單張盤面全部敵人，{len(best)} 張各取 3 次最快）：平均 {mean_ms:.1f} ms、最大 {max_ms:.1f} ms；"
      f"原始 {len(raw)} 次最大 {max(raw):.1f} ms")
check("平均耗時 < 15 ms", mean_ms < 15, f"{mean_ms:.1f}")
check("最大耗時 < 20 ms", max_ms < 20, f"{max_ms:.1f}")

print("全部通過" if not bad else f"{bad} 項失敗")
sys.exit(1 if bad else 0)
