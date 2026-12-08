"""主手機（main16pm）、iPad 的 y 換算（ms/battle/view.py 的「別台的 y」）。全部用硬碟上的真實截圖，不碰手機。

view 的 y 常數（FIELD_Y、LABEL_Y、TOP_Y、LABEL_DY、球心上限）是在 iPhone 7／8（寬 750、高 1334）量的高度比例；
別台縮成寬 750 後只是整個上下平移（16PM +146.8 u、iPad −49.3 u，和 devices.PROFILES 的 field 同一個量法）。
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from ms.battle import smart as SM  # noqa: E402
from ms.battle import turn as TV  # noqa: E402
from ms.battle import view as V  # noqa: E402
from ms.core.devices import PROFILES  # noqa: E402

FX = os.path.join(ROOT, "tools", "fixtures")
SYNC = os.path.join(FX, "bond", "20261104-224806")
bad = 0


def check(name, ok, info=""):
    global bad
    bad += not ok
    print(("✅ " if ok else "❌ ") + name + ("" if ok else f"：{info}"))


def arr(dev, path):
    return V.load(path, PROFILES[dev]["rect"])


H = {d: V.game_h(PROFILES[d]["aspect"]) for d in ("iphone8", "iphone7", "ipad", "main16pm")}
SH = {d: V.y_shift(h) for d, h in H.items()}

# ---------- 平移量（從 field 推）----------
check("iPhone 7／8 的平移是 0（照用原本的比例）", SH["iphone8"] == 0.0 and SH["iphone7"] == 0.0, SH)
check("主手機往下 146.8 u（和配準 +146.79 一致）", abs(SH["main16pm"] - 146.79) < 0.1, SH)
check("iPad 往上 49.3 u（和配準 −49.31 一致）", abs(SH["ipad"] + 49.31) < 0.1, SH)
check("認不得的高度回 None（照用原本的比例）", V.y_shift(1000) is None and V.ref_y(0.3, 1000) == 0.3 and V.label_dy(1000) == V.LABEL_DY)
check("16PM 另一種截圖（588x1280 → 高 1633）也認得", V.y_shift(1633) == SH["main16pm"])

# ---------- iPhone 7／8 逐位元不變 ----------
check("iPhone 8：ref_y 原值、label_dy＝LABEL_DY（不是重算的 40.02/1334）",
      all(V.ref_y(f, 1334) is f for f in (*V.FIELD_Y, *V.LABEL_Y, *V.TOP_Y, V.BALL_Y_MAX)) and V.label_dy(1334) is V.LABEL_DY)
items = [{"text": "1st", "x": 0.3, "y": 0.4}, {"text": "2nd", "x": 0.6, "y": 0.71}]
check("OCR 球號：iPhone 8 給高度和沒給一樣（含 0.72 上限）", V.balls(items, 1334) == V.balls(items), (V.balls(items, 1334), V.balls(items)))
b16 = V.balls(items, H["main16pm"])
check("OCR 球號：16PM 球心在球號下方 40.02 u（不是 0.030×1630＝48.9 u）",
      abs((b16[1][1] - 0.4) * H["main16pm"] - V.LABEL_DY_U) < 1e-6, b16)
check("OCR 球號：16PM 的上限換成 iPhone 8 的 960 u＋平移", abs(b16[2][1] * H["main16pm"] - (0.72 * 1334 + SH["main16pm"])) < 1e-6, b16)

# ---------- 三台同一秒（刷羈絆示範 22:54:37：iPhone 8 151、iPad 130、16PM 157）：球心換成 iPhone 8 的 u 要一致 ----------
SYNC_FR = {"iphone8": "151", "ipad": "130", "main16pm": "157"}
lab = {d: V.find_labels(arr(d, os.path.join(SYNC, d, n + ".png"))) for d, n in SYNC_FR.items()}
u8 = {n: v[1] * 1334 for n, v in lab["iphone8"].items()}
for d in ("ipad", "main16pm"):
    a_h = arr(d, os.path.join(SYNC, d, SYNC_FR[d] + ".png")).shape[0]
    res = {n: round(v[1] * a_h - SH[d] - u8[n], 2) for n, v in lab[d].items() if n in u8}
    check(f"{d} 同一秒四顆球心（扣平移）和 iPhone 8 差 ≤2 u", len(res) == 4 and all(abs(r) <= 2 for r in res.values()), res)
    check(f"{d} 球號 x 和 iPhone 8 相同（≤2 u）", all(abs(lab[d][n][0] - lab["iphone8"][n][0]) * 750 <= 2 for n in res), lab[d])


class Dev:
    def __init__(self, name, png):
        self.name, self.profile, self.rect, self.last_png = name, PROFILES[name], PROFILES[name]["rect"], png

    def aspect(self):
        return self.profile["aspect"]


degs = {}
for d, n in SYNC_FR.items():
    png = os.path.join(SYNC, d, n + ".png")
    balls = {k: (V.ball_x(k, x), y) for k, (x, y, _v) in lab[d].items()}
    p, why = SM.plan_smart(Dev(d, png), {}, 3, balls)
    degs[d] = (p or {}).get("deg"), why
# 修正前 16PM 的球心偏下 9 u，第 3 顆算成 187°（iPhone 8、iPad 是 174°）
check("同一秒第 3 顆 smart：三台都算出同一個方向（約 174°）",
      all(v[0] is not None and abs(v[0] - 174) <= 1 for v in degs.values()), degs)

# ---------- 最上排半個球號（find_top_labels）----------
# 舊的 TOP_Y 0.095～0.135 在 16PM 是 155～220 u（球號中心），還在畫面上方的黑邊／HUD，最上排的球（球號中心約 277 u 起）永遠找不到
h16 = H["main16pm"]
check("16PM 換算後的最上排範圍是 iPhone 8 的 127～180 u＋平移（約 273～327 u）",
      abs(V.ref_y(V.TOP_Y[0], h16) * h16 - (0.095 * 1334 + SH["main16pm"])) < 1e-6 and 0.16 < V.ref_y(V.TOP_Y[0], h16) < V.ref_y(V.TOP_Y[1], h16) < 0.21)
a = arr("main16pm", os.path.join(FX, "reizetsu", "44_boss2_wipe3.png"))     # 「1st」上半部被 BOSS 血條蓋住（逐張看過圖，號碼也對）
tl = V.find_top_labels(a, {})
check("16PM BOSS 血條下面的「1st」：下半部樣板找得到、位置對（x≈0.925、球心≈361 u）",
      set(tl) == {1} and abs(tl[1][0] - 0.925) < 0.01 and abs(tl[1][1] * a.shape[0] - 361) < 4 and tl[1][2] <= V.TOP_SCORE_CAP, tl)
for d, n in SYNC_FR.items():                         # 這一秒四顆都在下面：最上排不能亂找
    tl = V.find_top_labels(arr(d, os.path.join(SYNC, d, n + ".png")), {})
    check(f"{d} {n}：最上排沒有球 → 下半部樣板不亂找", tl == {}, tl)

# ---------- 血條：找的範圍下緣在血條面板上緣之上 ----------
for d in ("iphone8", "ipad", "main16pm"):
    h = H[d]
    y1 = min(int(V.ref_y(V.FIELD_Y[1], h) * h), h - 10)
    panel = TV.BADGE_Y[d] - 88                       # 面板黃線在圓牌上面 87～89 px（turn.PANEL_UP 的註解）
    check(f"{d}：血條找到 {y1} u，在面板黃線（約 {panel} u）上面", y1 < panel, (y1, panel))
old = int(0.735 * H["main16pm"])
check(f"16PM 舊的下緣 0.735（{old} u）會蓋到面板；換算後不會", old > TV.BADGE_Y["main16pm"] - 88, old)
# 同一秒找到的血條：16PM 扣平移後和 iPhone 8 的同一條差 ≤6 u（16PM 截圖只有 552 寬，找到的條數比 iPhone 8 少，這裡只比找到的）
for n16, n8 in (("097", "094"), ("157", "151")):
    b16 = V.bar_frames(arr("main16pm", os.path.join(SYNC, "main16pm", n16 + ".png")))
    b8 = V.bar_frames(arr("iphone8", os.path.join(SYNC, "iphone8", n8 + ".png")))
    d = [min(abs(x - x8) + abs(y - SH["main16pm"] - y8) for x8, y8, _ in b8) for x, y, _n in b16]
    check(f"16PM {n16}／iPhone 8 {n8} 同一秒：16PM 的血條扣平移後都對得上 iPhone 8（≤6 u）", b16 and all(v <= 6 for v in d), (b16, b8, d))

print("全部通過" if not bad else f"{bad} 項失敗")
sys.exit(1 if bad else 0)
