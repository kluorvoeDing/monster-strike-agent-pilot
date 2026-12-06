"""battle_view（找敵人血條、球）與 shot_log（每發紀錄）的離線測試。全部用小手機的真實畫面，不碰手機。"""
import json
import os
import sys
import tempfile
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import tempfile as _tf  # noqa: E402
os.environ.setdefault("MS_SHOTS_DIR", _tf.mkdtemp(prefix="ms_shots_"))   # 不寫進真正的 shots.jsonl／runs.jsonl
import battle_view as V  # noqa: E402
import bond_devices as D  # noqa: E402
import bond_screens as S  # noqa: E402
import shot_log as L  # noqa: E402

FX = os.path.join(ROOT, "tools", "fixtures")
TR, BD = os.path.join(FX, "training", "demo", "iphone8"), os.path.join(FX, "bond", "20261104-224806", "iphone8")
FULL = (0.0, 0.0, 1.0, 1.0)
bad = 0


def check(name, ok, info=""):
    global bad
    bad += not ok
    print(("✅ " if ok else "❌ ") + name + ("" if ok else f"：{info}"))


def near(got, want, tol=0.012):
    return len(got) == len(want) and all(any(abs(g[0] - x) < tol and abs(g[1] - y) < tol for g in got) for x, y in want)


# 2026-11-30 逐張看過圖：血條中心（每張圖上看得到的全部）
BARS = {
    os.path.join(TR, "121816.png"): [(0.233, 0.295), (0.765, 0.486), (0.233, 0.498), (0.499, 0.661)],          # 水，有「TURN」大字
    os.path.join(TR, "122018.png"): [(0.203, 0.266), (0.725, 0.355), (0.733, 0.656), (0.203, 0.681)],          # 木，一隻在護罩裡
    os.path.join(BD, "101.png"): [(0.875, 0.268), (0.608, 0.351), (0.140, 0.517), (0.875, 0.550), (0.156, 0.686)],   # 光，有 BOSS
    os.path.join(BD, "152.png"): [(0.103, 0.227), (0.852, 0.281), (0.493, 0.375), (0.868, 0.434), (0.099, 0.440), (0.520, 0.553)],  # 粉紅特效
    os.path.join(TR, "121840.png"): [],                                                                         # 沒有敵人
}
for f, want in BARS.items():
    es = V.enemies(f, FULL)
    check(f"血條（真實）{os.path.basename(f)}：{len(want)} 隻", near([(e["bar_x"], e["bar_y"]) for e in es], want), es)
    check(f"　身體在血條上方、在畫面內 {os.path.basename(f)}", all(0.04 < e["bar_y"] - e["y"] < 0.09 and 0.05 < e["r"] < 0.13 and e["y"] > 0.1 for e in es), es)
check("血量：滿血約 1，整條變紅是 0", V.enemies(os.path.join(TR, "122018.png"), FULL)[0]["hp"] > 0.85 and
      all(e["hp"] < 0.1 for e in V.enemies(os.path.join(BD, "152.png"), FULL)), V.enemies(os.path.join(BD, "152.png"), FULL))

items = [{"text": "3rd", "x": 0.724, "y": 0.672}, {"text": "1P", "x": 0.3, "y": 0.4}, {"text": "4th", "x": 0.9, "y": 0.67}]
b = V.balls(items)
check("球：只用 1st～4th，1P 是玩家編號不用；球心在標籤下方 0.03", set(b) == {3, 4} and abs(b[3][1] - 0.702) < 1e-6, b)

# ---------- 球號樣板（真實畫面；答案是 OCR 讀到的位置，各裝置都驗證） ----------
import glob  # noqa: E402
tot = hit = 0
low, neg, wrong = 1.0, 0.0, []
for d in ("iphone8", "ipad", "main16pm"):
    rect = D.PROFILES[d]["rect"]
    x0, y0, x1, y1 = rect
    for f in sorted(glob.glob(os.path.join(FX, "bond", "20261104-224806", d, "*.png"))):
        it = json.load(open(f[:-4] + ".vision.json"))
        it = [dict(i, x=(i["x"] - x0) / (x1 - x0), y=(i["y"] - y0) / (y1 - y0)) for i in (it if isinstance(it, list) else it["items"]) if x0 <= i["x"] <= x1]
        o = S.ball_labels(it)
        battle = any("BATTLE" in i["text"].upper() for i in it)
        if not o and (battle or tot % 1 or int(os.path.basename(f)[:3]) % 9 or f.endswith("ipad/136.png")):
            continue                     # 沒有球號的每 9 張抽 1 張；ipad/136 其實有球號（紅色 ATTENTION 畫面，OCR 漏讀）
        got = V.find_labels(V.load(f, rect))
        if not o:
            neg = max(neg, V.label_peaks(V.load(f, rect), 1)[0][0])
            wrong += [(d, os.path.basename(f), got)] if got else []
        for n, v in o.items():
            tot += 1
            if n in got and abs(got[n][0] - v["x"]) < 0.03 and abs(got[n][1] - V.LABEL_DY - v["y"]) < 0.02:
                hit += 1
                low = min(low, got[n][2])
            else:
                print("   沒對上", d, os.path.basename(f), n, v["x"], v["y"], got)
check(f"球號樣板：三種裝置的真實畫面，OCR 讀到的 {tot} 個全部對上（最低 {low:.2f}）", tot >= 200 and hit == tot and low > V.TPL_MIN + 0.1, (hit, tot))
check(f"球號樣板：沒有球號的畫面不會誤抓（最高 {neg:.2f}）", not wrong and neg < V.TPL_MIN - 0.08, wrong)
f = os.path.join(FX, "bond", "20261104-224806", "ipad", "136.png")
got = V.find_labels(V.load(f, D.PROFILES["ipad"]["rect"]))
check("紅色 ATTENTION 畫面（OCR 一個都沒讀到）：3rd、4th 都找得到", {3, 4} <= set(got), got)
import threading  # noqa: E402
V._tpl.clear()
res = []
th = [threading.Thread(target=lambda: res.append(len(V._templates()))) for _ in range(8)]
[x.start() for x in th] and [x.join() for x in th]
check("多條執行緒同時第一次載入樣板：每條都拿到完整 4 個", res == [4] * 8, res)
_tf, V.TPL_FILE = V.TPL_FILE, "/沒有.npz"
V._tpl.clear()
err = []
got = V.see_balls(f, D.PROFILES["ipad"]["rect"], items, err.append)
check("樣板檔不見：退回 OCR，並留下原因給日誌", set(got) == {3, 4} and len(err) == 1, err)
V.TPL_FILE = _tf
check("之後樣板檔恢復：照樣載入完整 4 個", len(V._templates()) == 4)
check("讀不到圖：只用 OCR，不會丟例外", V.see_balls("/沒有.png", FULL, items).keys() == {3, 4})
for nm, want in (("half_hidden", {1, 2, 3, 4}), ("overlap_1st_2nd", {1, 2, 3, 4})):
    got = V.find_labels(V.load(os.path.join(FX, "board", nm + ".jpg"), FULL))
    check(f"球號被遮住一半或疊在一起（真實 {nm}）：四個都認對", set(got) == want, got)

class FakePhone:
    udid = "x"


calls = []
_run = D.subprocess.run
jb = object.__new__(D.JailbreakDevice)
jb.name, jb.m, jb.last_png = "iphone7", FakePhone(), "原本的圖"
D.subprocess.run = lambda cmd, **k: calls.append((cmd, k))
png = jb.glance()
check("連拍截圖：有逾時、存另一張、不動 last_png", calls[0][1]["timeout"] <= 5 and png.endswith("fast.png") and jb.last_png == "原本的圖" and not hasattr(D.Device, "glance"), calls)
D.subprocess.run = _run

# ---------- 每發紀錄 ----------
L.DIR = tempfile.mkdtemp()
asp = 750 / 1334
for p, q, want in (((.5, .45), (.3, .45), 0), ((.5, .45), (.7, .45), 180), ((.5, .45), (.5, .63), 90), ((.5, .45), (.5 - .1 / asp, .55), 45)):
    check(f"發射角度 {want}°（往拉的反方向）", abs((L.launch_deg(p, q, asp) - want + 180) % 360 - 180) < 0.01, L.launch_deg(p, q, asp))
dev = types.SimpleNamespace(name="iphone8", rect=FULL, last_png=os.path.join(TR, "122018.png"), aspect=lambda: asp)
logs = []
CLK = [1000.0]
L.time = types.SimpleNamespace(time=lambda: CLK[0], strftime=lambda f: "20261130-170000")
read = lambda: [json.loads(x) for x in open(os.path.join(L.DIR, L.FILE), encoding="utf-8")] if os.path.exists(os.path.join(L.DIR, L.FILE)) else []
def ob(items, turn, battle=2):
    b = V.balls([{"text": n, "x": x, "y": y} for n, x, y in items])
    if not turn:
        L.sight("iphone7", b, CLK[0])
    r.observe({n: (*v, CLK[0], "iphone7") for n, v in b.items()}, turn, battle)


def fire(me, q=(.5, .63), seen=None, sure=True, battle=2):
    r.fire(me, (.5, .45), q, 440, "測試", {1: (.2, .6), 2: (.8, .6)}, me, {me: (.2, .6, CLK[0] - .5, "iphone7")} if seen is None else seen, sure, {"battle": battle})


def step(to, items, turn, battle=2):
    CLK[0] = to
    ob(items, turn, battle)


r = L.Recorder(dev, "kemono", 2, logs.append)
fire(1)
L.sight("iphone7", {1: (.9, .9)}, 1000.5)
check("手指還沒放開：不算飛行中的位置", r.pend["mid"] == [])
r.fired()
r2 = L.Recorder(dev, "kemono", 2, logs.append)
r2.pend = {"me": 2, "t_end": 1000.0, "mid": [], "passed": False, "dev": "iphone8", "party": 2}
r3 = L.Recorder(dev, "kemono", 3, logs.append)
r3.pend = {"me": 1, "t_end": 1000.0, "mid": [], "passed": False, "dev": "iphone8", "party": 3}
L.sight("main16pm", {1: (.5, .5)}, 1000.5)
check("三台、四台：別台（畫面比例不同）看到的位置不混進來", r3.pend["mid"] == [])
r.pend["mid"].clear()
r3.pend = None
r3.close("過關")
step(1001.0, [("1st", .3, .4)], None)
check("另一台看到的球：補到射那顆球的那一發，不會補錯", r2.pend["mid"] == [] and len(r.pend["mid"]) == 1)
r2.pend = None
r2.close("過關")
check("打完就不再收", r2 not in L._active and r in L._active)
step(1001.5, [("1st", .9, .6)], 2)
check("拉完 2 秒內不當成停球", read() == [])
step(1006.0, [("2nd", .8, .57)], 2)
check("輪到別人、但沒讀到自己的球：再等，不猜", read() == [])
step(1007.0, [("1st", .6, .5)], 2)
step(1008.0, [("1st", .4, .5), ("2nd", .8, .57)], 2)
check("兩張位置不一樣（還在動）：不當成停球", read() == [])
ob([("1st", .4, .5)], 2)
check("同一張截圖看兩次：不算兩張", read() == [])
step(1009.0, [("1st", .402, .5), ("2nd", .8, .57)], 2)
got = read()
check("兩張不同的截圖都在同一個地方：寫一行，有前後位置、敵人、圖", len(got) == 1 and got[0]["after"]["balls"]["1"][:2] == [.402, .53] and got[0]["deg"] == 90
      and len(got[0]["enemies"]) == 4 and got[0]["mid"] == [[1.0, .3, .43, "iphone7", 1.0]] and os.path.exists(os.path.join(L.DIR, got[0]["before_jpg"]))
      and os.path.exists(os.path.join(L.DIR, got[0]["after_jpg"])), got)
check("每顆球記下幾秒前、哪一台看到的", got[0]["seen"]["1"][2:] == [.5, "iphone7"], got[0]["seen"])
g = got[0]
check("確定輪到自己、只拉一次、同一關、下一顆接著打 → 可以算準度", L.usable(g))
for what, d in (("保底拉的", dict(sure=False)), ("中間有保底", dict(blind=1)), ("沒看到自己的球", dict(seen={})), ("沒有停球位置", dict(after=None)),
                ("拉了兩次", dict(pulls=[[0, 90], [9, 0]])), ("換了關卡", dict(battle=1)), ("讀不到關卡", dict(battle=None, after=dict(g["after"], battle=None))),
                ("隔了好幾顆球才看到", dict(after=dict(g["after"], turn=3)))):
    check(f"不能算準度：{what}", not L.usable({**g, **d}))
es = V.enemies(os.path.join(L.DIR, g["before_jpg"]), FULL)
check("存成 JPG 後血條還是找得到", len(es) == 4, es)

fire(1)
CLK[0] = 1020.0
fire(1, (.3, .45))
check("還沒輪到別人又拉：記在同一發", [x[1] for x in r.pend["pulls"]] == [90.0, 0.0] and len(read()) == 1, r.pend["pulls"])
fire(None, sure=False)
check("保底拉不會蓋掉還在等停球的上一發", r.pend["me"] == 1 and r.pend["blind"] == 1, r.pend)
step(1030.0, [], 2)
step(1040.0, [], None)
fire(3)
check("換人後的新一發可以算", r.pend["me"] == 3 and r.pend["sure"])
r.flush()
step(1050.0, [], 4)
fire(None, sure=False)
CLK[0] = 1060.0
fire(1)
check("同一回合保底後又重拉（審查重現：球已經被保底射出去）→ 不能當成乾淨的一發", r.pend["sure"] is False or r.pend["blind"], r.pend)
r.close("過關")
step(1070.0, [], 2)
fire(1)
check("輪到別人之後重新算", r.pend["sure"] is True, r.pend)
r.close("過關")
n0 = len(read())
check("沒看到停球：after 是空的，不猜", all(x["after"] is None for x in read()[1:]) and n0 >= 4, n0)
dev.last_png = "/沒有這張圖.png"
r = L.Recorder(dev, "kemono", 2, logs.append)
fire(1)
ob([], 2)
r.close("沒有打完")
check("讀圖失敗只寫日誌，不會中斷戰鬥", any("不影響戰鬥" in x for x in logs) and len(read()) == n0, logs)
n = len([f for d, _, fs in os.walk(L.DIR) for f in fs if f.endswith(".jpg")])
check("圖太多時刪最舊的", L.prune(1) == n - 1 and L.prune(1) == 0, n)
os.makedirs(os.path.join(L.DIR, "fx"), exist_ok=True)
for k_ in range(5):
    fn_ = os.path.join(L.DIR, "fx", f"{k_}_film.raw")
    open(fn_, "wb").write(b"x" * 100); open(fn_[:-4] + ".log", "w").write("")
    open(fn_[:-4] + ".track.json", "w").write("{}"); os.utime(fn_, (k_ + 1, k_ + 1))
L.MAX_FILM_BYTES, L.MAX_FILMS = 250, 100
L.prune()
left_ = sorted(f for f in os.listdir(os.path.join(L.DIR, "fx")))
check("錄影超過總量時刪最舊的，追好的路線留著", left_ == sorted(["3_film.raw", "4_film.raw", "3_film.log", "4_film.log"] + [f"{k_}_film.track.json" for k_ in range(5)]), left_)
L.MAX_FILM_BYTES, L.MAX_FILMS = 1e12, 2
L.prune()
check("錄影段數超過上限也刪最舊的", sorted(f for f in os.listdir(os.path.join(L.DIR, "fx")) if f.endswith(".raw")) == ["3_film.raw", "4_film.raw"])
L.MAX_FILMS = 1
L.prune()
check("段數上限 1 只留最新一段", [f for f in os.listdir(os.path.join(L.DIR, "fx")) if f.endswith(".raw")] == ["4_film.raw"])
open(os.path.join(L.DIR, "fx", "5_film.raw"), "wb").write(b"x" * 100); os.utime(os.path.join(L.DIR, "fx", "5_film.raw"), (0, 0))
L.MAX_FILMS, L.MAX_FILM_BYTES = 100, 150
L.prune()
check("還沒追路線的錄影不刪（就算最舊、超過上限），先刪追好的", sorted(f for f in os.listdir(os.path.join(L.DIR, "fx")) if f.endswith(".raw")) == ["5_film.raw"])
# 2026-12-05 戰場最下面一排有陰影：血條下緣白邊只有 150 左右，以前漏掉（458 張漏 65 隻）
_fx8 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "library_jb8")
_b = V.bar_frames(V.load(os.path.join(_fx8, "bottom_row_bars.jpg"), (0, 0, 1, 1)))
check("最下面一排的兩隻紫龍（y≈965）都找得到血條", all(any(abs(x - X) < 10 and abs(y - 965) < 6 for x, y, _ in _b) for X in (187, 562)), _b)
check("同一張上面原本的 4 條血條還在、沒有多出別的", len(_b) == 6, _b)
_b = V.bar_frames(V.load(os.path.join(_fx8, "bottom_left_bar.jpg"), (0, 0, 1, 1)))
check("左下角弓箭手（x≈70, y≈965）找得到血條", any(abs(x - 70) < 10 and abs(y - 965) < 6 for x, y, _ in _b), _b)
# 2026-12-05 21:55 最上排的「1st」上半部被 BOSS 血條蓋住，整個樣板只有 0.64，第 1、3 顆又同角色 → 找不到球停下
_lb = V.find_labels(V.load(os.path.join(_fx8, "top_row_1st_under_bar.png"), (0, 0, 1, 1)))
check("被 BOSS 血條蓋住上半部的「1st」用下半部樣板找得到", 1 in _lb and abs(_lb[1][0] - 0.617) < 0.01 and abs(_lb[1][1] - 0.145) < 0.01, _lb)
check("同一張的 2nd、3rd、4th 照舊、號碼沒換", set(_lb) == {1, 2, 3, 4} and abs(_lb[3][0] - 0.888) < 0.01 and abs(_lb[4][0] - 0.455) < 0.01, _lb)
check("下半部樣板找到的球號：相似度報在記樣子的門檻以下（不拿來記球的樣子）", _lb[1][2] < __import__("ball_tracker").SURE, _lb[1])
_lb = V.find_labels(V.load(os.path.join(_fx8, "top_row_label_2nd.png"), (0, 0, 1, 1)))
check("沒被蓋住的最上排「2nd」照舊（0.94），不重複", set(_lb) == {1, 2, 3, 4} and abs(_lb[2][1] - 0.172) < 0.01, _lb)
_lb = V.find_top_labels(V.load(os.path.join(_fx8, "bottom_row_bars.jpg"), (0, 0, 1, 1)), {})
check("最上排沒有球的畫面：下半部樣板不亂找", all(v[2] >= V.TOP_MIN for v in _lb.values()) and len(_lb) <= 1, _lb)
# 2026-12-06 02:49 A28 隊伍 3：第 1 顆整顆疊在第 3 顆（同角色）底下，「1st」被「3rd」蓋住 → 不能猜成第 1 顆（停下是對的）
_fxh = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "label_hidden")
_lb = V.find_labels(V.load(os.path.join(_fxh, "a28_0249_1st_stacked_under_3rd.png"), (0, 0, 1, 1)))
check("1st 疊在 3rd 底下：找到 2nd、3rd、4th，不會猜出 1st", set(_lb) == {2, 3, 4} and abs(_lb[3][0] - 0.293) < 0.01, _lb)
_lb = V.find_labels(V.load(os.path.join(_fxh, "a28_0249_1st_on_skull_found.png"), (0, 0, 1, 1)))
check("1st 疊在骷髏圖示上（沒被別的球擋）：照樣找得到", set(_lb) == {1, 2, 3, 4} and abs(_lb[1][0] - 0.58) < 0.01 and _lb[1][2] >= V.TPL_MIN, _lb)
print("全部通過" if not bad else f"{bad} 項失敗")
sys.exit(1 if bad else 0)
