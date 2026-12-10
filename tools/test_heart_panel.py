"""愛心板（方形發光愛心板）偵測：terrain.find_heart_panels 與 find_universal 把它併進 hearts（kind="panel"）。
全部離線（硬碟上的真實截圖，q85 JPG），不碰手機、不跑 ONNX 以外的模型。

圖：tools/fixtures/heart_panel_1210/（每張都有 Mac Vision 的 .vision.json）
- p_*：有愛心板。2026-12-10 xmas_santathese 四台（灰框、紫框、BOSS 戰 2×2、左右兩塊），加上書庫 lib_notrap 的白心版
  （iphone8 20261205-215232_003）。p_iphone8_occluded：兩塊都被球／特效擋住一半（分數 0.64／0.74），認不到是已知的漏網。
- n_*：沒有愛心板、但舊版比對分數最高的幾張：聖夜之王的白光（0.726）、聖誕女王（0.716）、訓練冒險的粉紅石頭、
  刷羈絆的浮空愛心、書庫、A01 標題畫面；一張都不能認成愛心板。
"""
import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tools")]
os.environ.setdefault("MS_SHOTS_DIR", tempfile.mkdtemp(prefix="ms_shots_"))
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from ms.battle import terrain as TR  # noqa: E402
from ms.battle import view as V  # noqa: E402
from ms.core.devices import PROFILES  # noqa: E402

FX = os.path.join(ROOT, "tools", "fixtures", "heart_panel_1210")
SIZE_DEV = {(750, 1334): "iphone8", (552, 1200): "main16pm", (1200, 838): "ipad"}
NEAR = 12.0                      # 認到的中心離人工標的中心這麼近才算對
bad = 0


def check(name, ok, info=""):
    global bad
    bad += not ok
    print(("✅ " if ok else "❌ ") + name + ("" if ok else f"：{info}"))


def load(f):
    dev = SIZE_DEV[Image.open(os.path.join(FX, f)).size]
    return V.load(os.path.join(FX, f), PROFILES[dev]["rect"])


# 人工看圖標的板子中心（寬 750 的像素，view.load 之後）。must：沒擋住、一定要認到；may：被擋住一半，認不到也行，認到要在這裡。
POS = {
    "p_iphone8_purple.jpg": dict(must=[(422, 246), (422, 880)], may=[(722, 576)]),       # 右邊那塊被牆和球擋住大半
    "p_main16pm_grey.jpg": dict(must=[(210, 424), (550, 1010)], may=[]),
    "p_iphone8_cluster.jpg": dict(must=[(516, 738), (610, 738), (516, 832), (610, 832)], may=[]),
    "p_ipad_grey.jpg": dict(must=[(210, 228), (550, 814)], may=[]),
    "p_iphone7_sides.jpg": dict(must=[(92, 606), (656, 606)], may=[]),
    "p_main16pm_cluster.jpg": dict(must=[(516, 884), (610, 884), (516, 978), (610, 978)], may=[]),
    "p_iphone8_lib_white.jpg": dict(must=[(46, 220), (174, 220), (316, 220), (174, 584)], may=[(566, 575)]),
    "p_iphone8_occluded.jpg": dict(must=[], may=[(422, 246), (422, 878), (722, 576)]),
}
NEG = sorted(f for f in os.listdir(FX) if f.startswith("n_") and f.endswith(".jpg"))

# ================================================================ 1. 樣板檔
import build_heart_panel_template as BH  # noqa: E402
tpl, names = BH.build()
with np.load(TR.HEART_PANEL_FILE) as z:
    saved, saved_names = z["tpl"], z["names"]
check("assets/terrain/heart_panel_w750.npz 和 fixture 重做的一樣（可重現）",
      saved.shape == tpl.shape and np.allclose(saved, tpl, atol=1e-3) and list(saved_names) == list(names),
      (saved.shape, tpl.shape))

# ================================================================ 2. 有愛心板的圖
cost = []
found_must = need_must = 0
for f, gt in POS.items():
    a = load(f)
    t = time.perf_counter()
    got = TR.find_heart_panels(a)
    cost.append(time.perf_counter() - t)
    allowed = gt["must"] + gt["may"]
    stray = [g for g in got if not any(np.hypot(g["x"] - x, g["y"] - y) <= NEAR for x, y in allowed)]
    miss = [p for p in gt["must"] if not any(np.hypot(g["x"] - p[0], g["y"] - p[1]) <= NEAR for g in got)]
    found_must += len(gt["must"]) - len(miss)
    need_must += len(gt["must"])
    check(f"{f}：沒擋住的 {len(gt['must'])} 塊都認到、沒有多認（認到 {len(got)} 塊）", not stray and not miss,
          dict(stray=stray, miss=miss, got=[(g['x'], g['y'], g['v']) for g in got]))
    check(f"{f}：每塊的格式 {{x, y, r, v, kind='panel'}}、分數 >= 門檻",
          all(set(g) == {"x", "y", "r", "v", "kind"} and g["kind"] == "panel" and g["r"] == TR.HEART_PANEL_R
              and g["v"] >= TR.HEART_PANEL_MIN for g in got), got)
    check(f"{f}：同一塊只回一次（彼此相距 > {TR.HPANEL_SAME}u）",
          all(np.hypot(p["x"] - q["x"], p["y"] - q["y"]) > TR.HPANEL_SAME for i, p in enumerate(got) for q in got[i + 1:]), got)

# ================================================================ 3. 沒有愛心板的圖（零誤報）
for f in NEG:
    a = load(f)
    t = time.perf_counter()
    got = TR.find_heart_panels(a)
    cost.append(time.perf_counter() - t)
    check(f"{f}：沒有愛心板 → 一塊都不能認", got == [], got)

# ================================================================ 4. 併進 find_universal 的 hearts
os.environ["MS_USE_ONNX"] = "0"
a = load("p_iphone8_purple.jpg")
land = TR.find_universal(a, "xmas_santathese")
hp = [h for h in land["hearts"] if h.get("kind") == "panel"]
check("MS_USE_ONNX=0 也會回愛心板（不靠 ONNX）", len(hp) == 2 and len(land["hearts"]) == 2, land["hearts"])
land_n = TR.find_universal(load("n_iphone8_bond_float_heart.jpg"), "")
check("沒有愛心板的圖：MS_USE_ONNX=0 時 hearts 仍是空的（行為和以前一樣）", land_n["hearts"] == [], land_n["hearts"])
os.environ["MS_USE_ONNX"] = "1"


class FakeDet:
    ok = True
    model = "fake.onnx"

    def __init__(self, by_class):
        self.by_class = by_class


h, w = float(a.shape[0]), float(a.shape[1])
box = lambda x, y, c: {"x": x / w, "y": y / h, "w": 60 / w, "h": 56 / h, "x0": (x - 30) / w, "x1": (x + 30) / w,
                       "y0": (y - 28) / h, "y1": (y + 28) / h, "conf": c}
det = FakeDet({"heart": [box(424, 240, 0.8), box(150, 600, 0.7)]})        # 第一個就是上面那塊愛心板（ONNX 把板子當愛心）、第二個是浮空愛心
land = TR.find_universal(a, "xmas_santathese", det=det)
kinds = sorted((h_.get("kind", "onnx"), round(h_["x"]), round(h_["y"])) for h_ in land["hearts"])
check("ONNX 愛心落在愛心板上 → 只留愛心板一筆（kind=panel），別的 ONNX 愛心照舊",
      kinds == [("onnx", 150, 600), ("panel", 422, 246), ("panel", 422, 880)], kinds)
det = FakeDet({"warp": [box(422, 250, 0.55), box(150, 600, 0.9)], "block": [box(420, 876, 0.7)]})
land = TR.find_universal(a, "xmas_santathese", det=det)
onnx = lambda k: sorted((round(o["x"]), round(o["y"])) for o in land[k] if o.get("src") == "onnx")
check("ONNX 把愛心板認成 warp／block（board_v3 在 16PM 灰框板上給 warp 0.55）→ 不加成洞／方塊；別處的照舊",
      onnx("holes") == [(150, 600)] and onnx("blocks") == [], (land["holes"], land["blocks"]))
land = TR.find_universal(a, "xmas_santathese", det=FakeDet({}))
check("ONNX 沒有愛心：hearts 只有兩塊愛心板", [h_.get("kind") for h_ in land["hearts"]] == ["panel", "panel"], land["hearts"])


class BoomDet:
    ok = True
    model = "boom.onnx"

    @property
    def by_class(self):
        raise RuntimeError("boom")


land = TR.find_universal(a, "xmas_santathese", det=BoomDet())
check("ONNX 那段出錯（except 分支）也照樣回愛心板", [h_.get("kind") for h_ in land["hearts"]] == ["panel", "panel"], land["hearts"])

# ================================================================ 4b. 樣板載入失敗：不留半套快取、只警告一次、下次還能載入
import contextlib  # noqa: E402
import io  # noqa: E402
saved_cache, saved_file, saved_pool = dict(TR._hpanel), TR.HEART_PANEL_FILE, TR._pool2
TR._hpanel.clear()
TR._hpanel_warned = False
calls = {"n": 0}


def boom_pool(x):                       # 做到 quarter 那一步才失敗（half 已經算好）
    calls["n"] += 1
    raise RuntimeError("quarter 失敗")


err = io.StringIO()
os.environ["MS_USE_ONNX"] = "0"
try:
    with contextlib.redirect_stderr(err):
        TR._pool2 = boom_pool
        r1 = TR.find_universal(load("p_iphone8_purple.jpg"), "xmas_santathese")
        r2 = TR.find_universal(load("p_iphone8_purple.jpg"), "xmas_santathese")
finally:
    TR._pool2 = saved_pool
    os.environ["MS_USE_ONNX"] = "1"
check("quarter 那步失敗：快取不留半套（空的）、這兩回合 hearts 沒有愛心板、不丟例外",
      TR._hpanel == {} and calls["n"] >= 2 and r1["hearts"] == [] and r2["hearts"] == [], (list(TR._hpanel), calls))
check("失敗只印一行警告（兩次失敗也只一行）", err.getvalue().count("愛心板樣板載入失敗") == 1 and err.getvalue().count("\n") == 1,
      err.getvalue())
r3 = TR.find_heart_panels(load("p_iphone8_purple.jpg"))
check("恢復後下一次會重新載入、照常認到", len(r3) == 2 and set(TR._hpanel) == {"half", "quarter"}, r3)
TR._hpanel.clear()
TR._hpanel.update(saved_cache)

# ================================================================ 5. 成本
cost.sort()
mean = sum(cost) / len(cost) * 1000
check(f"每張平均 {mean:.1f} ms、最慢 {cost[-1] * 1000:.1f} ms（上限：平均 25 ms）", mean < 25, cost)
print(f"沒擋住的板子認到 {found_must}/{need_must}")

print("全部通過" if not bad else f"{bad} 項失敗")
sys.exit(1 if bad else 0)
