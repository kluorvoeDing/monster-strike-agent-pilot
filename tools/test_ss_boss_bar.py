#!/usr/bin/env python3
"""自動 SS 的 BOSS 戰判定加看上方血條（2026-12-22）。不碰手機；真圖在 tools/fixtures/ss_boss_1222（來源見 README）。
1. 「BOSS」字讀成亂字、又退回撞隊友：血條是 BOSS 條 → 放（12/22 iPad 第 9 發漏放）。
2. 血條是 ENEMY 條（中頭目波）→ 不放，就算 smart 的盤面 targets 有 boss=True（12/11 iPad 真的在中頭目波放掉過）。
3. 有截圖、血條卻讀不到 → 不放（smart 的 boss=True 不算數：會把中頭目當 BOSS）；沒有截圖才照舊規則。off／收圖／友情試打不放，也不讀血條。同一張圖只讀一次。
4. OK 亮了但不是 BOSS 戰：寫一行，同一回合不重複。
"""
import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
_TMP = tempfile.mkdtemp(prefix="ms_ss_boss_")
os.environ.setdefault("MS_SHOTS_DIR", os.path.join(_TMP, "shots"))
os.environ.setdefault("MS_LOCK_DIR", os.path.join(_TMP, "locks"))

from ms.battle import boss_hp as BH  # noqa: E402
from ms.battle import hud as HUD  # noqa: E402
from ms.battle import ss as SSM  # noqa: E402
from ms.core.devices import GAME_RECTS, PROFILES  # noqa: E402

FX = os.path.join(ROOT, "tools", "fixtures", "ss_boss_1222")
FX_BH = os.path.join(ROOT, "tools", "fixtures", "boss_hp_1208")
SSM.time = type("T", (), {"sleep": staticmethod(lambda s: None)})
bad = 0


def check(name, ok, info=""):
    global bad
    bad += not ok
    print(("✅ " if ok else "❌ ") + name + ("" if ok else f"：{info}"))


def items_of(name, dev):
    x0, y0, x1, y1 = PROFILES[dev]["rect"]
    return [dict(i, x=(i["x"] - x0) / (x1 - x0), y=(i["y"] - y0) / (y1 - y0))
            for i in json.load(open(os.path.join(FX, name + ".vision.json"), encoding="utf-8")) if x0 <= i["x"] <= x1]


class Dev:
    def __init__(self, name, png):
        self.name, self.rect, self.last_png, self.taps, self.ss_calls = name, GAME_RECTS[name], png, [], 0

    def ss(self):
        self.ss_calls += 1
        return PROFILES[self.name]["ss"]

    def tap(self, x, y, why):
        self.taps.append((x, y, why))


ALLY = {"kind": "ally", "target": 2, "fallback": "", "route": None}
SMART_B = {"kind": "smart", "route": {"targets": [{"boss": True}]}}
SMART_N = {"kind": "smart", "route": {"targets": [{"boss": False}]}}


def run(name, dev, pick, slot, mode=True, items=None, note=None, reset=True):
    """真的 ss.auto。note＝(截圖時間, turn_id, round)：像 eyes.see 一樣先記進 hud 紀錄。回 (放了沒, dev, 日誌)。"""
    if reset:
        SSM.reset(dev)
    png = os.path.join(FX, name + ".jpg")
    d, lg = Dev(dev, png), []
    if note:
        SSM.note(dev, note[0], png, HUD.classify(png, dev), note[1], note[2])
    return SSM.auto(d, items_of(name, dev) if items is None else items, pick, slot, mode, lg.append), d, lg


# ---- 1. BOSS 字讀不到
no_boss = lambda n, dv: not any("BOSS" in i["text"].upper() for i in items_of(n, dv))
check("證據圖 iPad 第 9 發：文字真的沒有 BOSS（不然測不到這個錯）", no_boss("ipad_boss_garbled_ok1", "ipad"))
r, d, lg = run("ipad_boss_garbled_ok1", "ipad", ALLY, 1)
check("iPad 第 9 發（BOSS 字讀不到、撞最近隊友、第 1 顆 OK 亮）→ 血條是 BOSS，放 SS", r is True and len(d.taps) == 1, (r, d.taps, lg))
check("　點擊日誌寫明是看血條", bool(d.taps) and "血條" in d.taps[0][2], d.taps)
r, d, lg = run("iphone8_boss_ok1", "iphone8", ALLY, 1)
check("iPhone 8 同關第 9 發：照樣放", r is True and len(d.taps) == 1, (r, lg))
r, d, lg = run("ipad_boss_garbled_ok1", "ipad", ALLY, 3)
check("同一張第 3 顆 OK 沒亮（10）：是 BOSS 戰也不放", r is False and not d.taps, d.taps)

# ---- 2. 中頭目波
r, d, lg = run("ipad_enemy_ok2", "ipad", SMART_B, 2)
check("12/11 iPad 中頭目波（ENEMY 條、smart targets 有 boss、第 2 顆 OK 亮）→ 不放", r is False and not d.taps, d.taps)
check("　寫一行日誌（第 2 顆、ENEMY）", len(lg) == 1 and "第 2 顆" in lg[0] and "ENEMY" in lg[0], lg)
check("　不是 BOSS 戰就不問 dev.ss()", d.ss_calls == 0, d.ss_calls)
r, d, lg = run("ipad_enemy_ok2", "ipad", ALLY, 2)
check("同一張、撞最近隊友 → 不放", r is False and not d.taps, d.taps)

r, d, lg = run("iphone7_enemy_bar_hidden", "iphone7", SMART_B, 2)
check("中頭目波、血條被聚能條蓋住、smart targets 有 boss → 不是 BOSS 戰、不放", r is False and d.ss_calls == 0, (d.taps, d.ss_calls))

# ---- 3. 血條讀不到；便宜條件先擋
MOB = items_of("ipad_mob_nobar", "ipad")
dm = Dev("ipad", os.path.join(FX, "ipad_mob_nobar.jpg"))
SSM.reset()
got = [SSM.want(MOB, p, True, dm) for p in (ALLY, SMART_N, SMART_B, None)]
check("小怪波、截圖上沒有大血條：都不算 BOSS 戰（smart＋boss target 也不算）", got == [False] * 4, got)
check("　兩個參數的舊呼叫不變", [SSM.ss_boss(MOB, p) for p in (ALLY, SMART_N, SMART_B, None)] == [False, False, True, False])
dn = Dev("ipad", "")
check("沒有截圖：和舊規則一樣", [SSM.want(MOB, p, True, dn) for p in (ALLY, SMART_B)] == [False, True])
dx = Dev("ipad", os.path.join(FX, "ipad_mob_nobar.jpg"))
dx.name = "nodev"
check("沒驗證過血條的裝置：和舊規則一樣", [SSM.want(MOB, p, True, dx) for p in (ALLY, SMART_B)] == [False, True])
dn = Dev("ipad", os.path.join(_TMP, "nope.png"))
check("截圖檔不在：和舊規則一樣", [SSM.want(MOB, p, True, dn) for p in (ALLY, SMART_B)] == [False, True])

READS = []
_label = getattr(BH, "label", lambda *a: (None, ""))
BH.label = lambda *a, **k: READS.append(1) or _label(*a, **k)
G, GI = "ipad_boss_garbled_ok1", items_of("ipad_boss_garbled_ok1", "ipad")
for what, pick, mode in (("off", ALLY, False), ("收圖", {"kind": "collect", "route": None}, True),
                         ("友情試打", {"kind": "combo", "friend": {"phase": "trial"}}, True)):
    READS.clear()
    r, d, lg = run(G, "ipad", pick, 1, mode)
    check(f"{what}：不放、不讀血條、不寫日誌", r is False and not d.taps and not READS and not lg, (r, len(READS), lg))
READS.clear()
r, d, lg = run(G, "ipad", ALLY, 1, items=GI + [{"text": "BOSS", "x": 0.9, "y": 0.06}])
check("文字讀得到 BOSS：照舊放、不讀血條", r is True and not READS and "血條" not in d.taps[0][2], (r, len(READS)))
READS.clear()
SSM.reset()
d = Dev("ipad", os.path.join(FX, G + ".jpg"))
SSM.hold(d, GI, ALLY, 1, "stage2")
SSM.auto(d, GI, ALLY, 1, "stage2")
SSM.want(GI, ALLY, True, d)
check("同一張圖只讀一次血條（hold、auto 共用）", len(READS) == 1, len(READS))
check("　stage2 只有一張 ok2：一樣不放（三段規則不變）", not d.taps, d.taps)
BH.label = _label

# ---- 4. 日誌一回合一行
_env = os.environ.get("MS_USE_HUD_ONNX")
os.environ["MS_USE_HUD_ONNX"] = "1"
SSM.reset()
out = []
for t, tid, rnd in ((10.0, 5, 3), (19.0, 6, 3), (40.0, 9, 4)):
    out.append(len(run("ipad_enemy_ok2", "ipad", SMART_B, 2, note=(t, tid, rnd), reset=False)[2]))
check("OK 亮、不是 BOSS：同一輪重拉不再寫、下一輪再寫一行", out == [1, 0, 1], out)
SSM.reset()
check("　新的一場（reset）重新寫", len(run("ipad_enemy_ok2", "ipad", SMART_B, 2, note=(41.0, 9, 4))[2]) == 1)
lg = run("ipad_boss_garbled_ok1", "ipad", SMART_B, 1, items=[i for i in items_of("ipad_boss_garbled_ok1", "ipad")])[2]
check("　BOSS 戰有放：不寫這一行", lg == [], lg)
check("　OK 沒亮的格不寫", run("ipad_enemy_ok2", "ipad", SMART_B, 3)[2] == [])
check("　stage2、只到第 1 段（白字 OK）不寫", run("ipad_enemy_ok2", "ipad", SMART_B, 2, "stage2")[2] == [])

# hud 關掉：不知道是哪一輪，看截圖時間（隔 9 秒是同一回合重拉、隔 60 秒是下一輪）
os.environ["MS_USE_HUD_ONNX"] = "0"
SSM.reset()
out = []
for i, t in enumerate((1000, 1009, 1069)):
    p_ = os.path.join(_TMP, f"enemy{i}.jpg")
    shutil.copyfile(os.path.join(FX, "ipad_enemy_ok2.jpg"), p_)
    os.utime(p_, (t, t))
    lg = []
    SSM.auto(Dev("ipad", p_), items_of("ipad_enemy_ok2", "ipad"), SMART_B, 2, True, lg.append)
    out.append(len(lg))
check("　hud 關掉：9 秒後重拉不再寫、60 秒後再寫", out == [1, 0, 1], out)
if _env is None:
    os.environ.pop("MS_USE_HUD_ONNX")
else:
    os.environ["MS_USE_HUD_ONNX"] = _env

# ---- 5. 條種：各台真圖；XS 只給 SS 看條種，友情試打用的 read／cleared 不變
TRUTH = [(FX, "ipad_boss_garbled_ok1", "ipad", "BOSS"), (FX, "ipad_enemy_ok2", "ipad", "ENEMY"), (FX, "ipad_mob_nobar", "ipad", None),
         (FX, "iphone8_boss_ok1", "iphone8", "BOSS"), (FX, "iphonexs_boss", "iphonexs", "BOSS"), (FX, "iphonexs_boss2", "iphonexs", "BOSS"),
         (FX, "iphonexs_enemy", "iphonexs", "ENEMY"), (FX, "iphonexs_enemy2", "iphonexs", "ENEMY"),
         (FX_BH, "iphone7_20261204-090204_006_end", "iphone7", "BOSS"), (FX_BH, "iphone8_20261206-053200_002_after", "iphone8", "ENEMY"),
         (FX_BH, "main16pm_20261208-213205_002_before", "main16pm", "ENEMY"), (FX_BH, "main16pm_20261208-213205_004_before", "main16pm", "BOSS"),
         (FX_BH, "iphone7_20261208-140846_008_end", "iphone7", None)]
for base, n, dv, w in TRUTH:
    g = _label(os.path.join(base, n + ".jpg"), dv)
    check(f"條種 {n} → {w}", g[0] == w, g)
xs = os.path.join(FX, "iphonexs_boss.jpg")
for n, w in (("iphonexs_boss_purple", "BOSS"), ("iphonexs_enemy_odd_fill", "ENEMY")):
    p_ = os.path.join(FX, n + ".jpg")
    check(f"填色認不得、條種照讀：{n} → {w}", BH.explain(p_, "iphonexs", BH.LABEL_DEVS)[0] is None and _label(p_, "iphonexs")[0] == w, _label(p_, "iphonexs"))
# 合成遮擋（在真圖陣列上塗色；x、y 是寬 750 的 u）：ENEMY 右端被暗色蓋住不可以變成 BOSS，兩種都不符就讀不到
from ms.battle import view as V  # noqa: E402
for n, dv in (("ipad_enemy_ok2", "ipad"), ("iphonexs_enemy", "iphonexs")):
    a0 = V.load(os.path.join(FX, n + ".jpg"), PROFILES[dv]["rect"])
    ry = int(round(BH.RIM_Y + V.y_shift(a0.shape[0])))
    for what, x0_, x1_, y0_, y1_ in (("只塗白線右端", 592, 603, ry - 4, ry + 3), ("整塊右端", 592, 612, ry - 6, ry + 26), ("右半截", 589, 750, ry - 30, ry + 40)):
        for rgb in ((0, 0, 0), (40, 8, 30), (60, 20, 50)):
            a_ = a0.copy()
            a_[y0_:y1_, x0_:x1_] = rgb
            g = _label(a_, dv)
            check(f"合成：{n} {what}塗 {rgb} → 讀不到（不會變 BOSS）", g[0] is None, g)
for n, dv in (("ipad_boss_garbled_ok1", "ipad"), ("iphonexs_boss", "iphonexs")):
    a_ = V.load(os.path.join(FX, n + ".jpg"), PROFILES[dv]["rect"]).copy()
    ry = int(round(BH.RIM_Y + V.y_shift(a_.shape[0])))
    a_[ry - 6:ry + 26, 588:640] = 255
    g = _label(a_, dv)
    check(f"合成：{n} 右端被白光蓋住 → 讀不到（不會變 ENEMY）", g[0] is None, g)
g = _label(os.path.join(ROOT, "tools", "fixtures", "rename", "demo", "173211.png"), "iphone8")
check("整片白的選單畫面 → 讀不到", g[0] is None, g)
check("XS 的 read／cleared 照舊 None（友情試打在 XS 不會因此啟動）", BH.read(xs, "iphonexs") is None and BH.cleared(xs, "iphonexs") is None
      and "iphonexs" not in BH.VERIFIED)
check("沒驗證過的裝置：條種 None", _label(xs, "nodev")[0] is None)
r, d, lg = run("iphonexs_enemy", "iphonexs", SMART_B, 1)
check("XS 中頭目波＋smart boss target → 不放", r is False and not d.taps, d.taps)

print(f"❌ test_ss_boss_bar：{bad} 項失敗" if bad else "✅ test_ss_boss_bar：全部通過")
sys.exit(bool(bad))
