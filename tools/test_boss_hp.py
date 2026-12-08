"""上方紫色大血條讀值（ms/battle/boss_hp.py，2026-12-08）的離線測試。不碰手機、不啟動伺服器、不讀 .debug_captures。

只用 tools/fixtures/boss_hp_1208/ 的真實截圖（來源見該目錄 README）和已版控的 tools/fixtures/bond/20261104-224806/main16pm/170.png，
外加在真圖陣列上畫的合成遮擋：
1. 正常讀值：iPhone 8、iPhone 7、iPad 各至少 1 張（檔名、陣列兩種輸入）；殘血閃暗紅、剛扣血亮紅、整條打光、iPad 外框放大動畫。
2. 讀不到一律 None（不是 0.0）：沒有大血條、真實特效遮擋、合成遮擋、ENEMY 條（預設）、沒驗證的裝置、圖的大小不對。
3. cleared()：打完的停球後畫面 True、遮擋 False、沒驗證的裝置 None。
4. damage()：真實部分扣血 ok、任一 None → unknown、after 比 before 多 → layer_change、層色不同 → layer_change、條種不同 → unknown。
6. main16pm（552x1200，2026-12-08 單人書庫極真圖）：青／綠／黃各層、ENEMY 條、沒有大血條、STAGE CLEAR、真實部分扣血、
   end→下一發 before 差 0；四人羈絆有外框但顏色認不得 → None；合成遮擋與整張變暗 → None。
5. 常數：FRIEND_EFFECTIVE_DROP 是 (TOL, 1) 之間的數字。
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT]

from ms.battle import boss_hp as B  # noqa: E402
from ms.battle import view as V  # noqa: E402
from ms.core.devices import PROFILES  # noqa: E402

FX = os.path.join(ROOT, "tools", "fixtures", "boss_hp_1208")
fails = []


def fx(name: str) -> str:
    return os.path.join(FX, name + ".jpg")


def dev_of(name: str) -> str:
    return name.split("_", 1)[0]


def check(ok: bool, msg: str) -> None:
    print(("✅ " if ok else "❌ ") + msg)
    if not ok:
        fails.append(msg)


def expect_read(name: str, layer, ratio: float, conf=None, label="BOSS", **kw) -> dict:
    r = B.read(fx(name), dev_of(name), **kw)
    ok = (r is not None and r["layer"] == layer and abs(r["ratio"] - ratio) <= 0.01 and r["label"] == label
          and (conf is None or r["conf"] == conf) and set(r) >= {"ratio", "layer", "conf", "why"})
    check(ok, f"{name}：期望 {label} {layer} {ratio:.3f}{' ' + conf if conf else ''}，讀到 {r}")
    return r or {}


# ---------- 1. 正常讀值 ----------
expect_read("iphone8_20261205-173600_007_before", "yellow", 0.790, "high")
expect_read("iphone7_20261204-090204_006_end", "cyan", 0.792, "high")
expect_read("ipad_20261208-140422_008_before", "green", 0.360, "high")
expect_read("ipad_20261208-140852_017_end", "cyan", 0.812, "high")
expect_read("ipad_20261208-120715_004_after", "yellow", 0.566, "high")          # 外框放大動畫，軌道沒動
expect_read("iphone8_20261205-234959_007_after", "yellow", 0.193)               # 殘血閃暗紅（回歸：曾讀不到）
expect_read("iphone8_20261205-153429_005_end", "yellow", 0.036, "low")          # 亮紅剛扣血動畫 → low
expect_read("iphone7_20261204-090204_020_end", None, 0.0)                        # 整條打光（條還在）：0.0 是真讀值
expect_read("iphone8_20261205-201012_007_before", "cyan", 1.0, "high")          # 滿條

# 陣列輸入（view.load 的結果）和檔名輸入一樣
for name in ("iphone8_20261205-173600_007_before", "ipad_20261208-140422_008_before"):
    a = V.load(fx(name), PROFILES[dev_of(name)]["rect"])
    check(B.read(a, dev_of(name)) == B.read(fx(name), dev_of(name)), f"{name}：陣列輸入和檔名輸入結果一樣")
check(B.read(fx("iphone8_20261205-173600_007_before"), "iphone7") is not None, "iPhone 7 和 iPhone 8 版面相同，dev 填 iphone7 也讀得到")

# ---------- 2. 讀不到一律 None ----------
for name, why in (("iphone7_20261204-090204_011_end", "沒有大血條"),
                  ("iphone8_20261206-000348_006_end", "沒有大血條（打完）"),
                  ("iphone7_20261208-140846_008_end", "真實特效遮擋（紫色漩渦）"),
                  ("iphone8_20261206-053200_002_after", "ENEMY 條（預設不算 BOSS）")):
    r = B.read(fx(name), dev_of(name))
    check(r is None, f"{name}：{why} → None（讀到 {r}）")
expect_read("iphone8_20261206-053200_002_after", "yellow", 0.840, "high", label="ENEMY", allow_enemy=True)
r, why = B.explain(fx("iphone7_20261208-140846_008_end"), "iphone7")
check(r is None and "白線" in why, f"explain 給出讀不到的原因：{why}")

base = V.load(fx("iphone8_20261205-173600_007_before"), PROFILES["iphone8"]["rect"])
a = base.copy()
a[116:134, 300:340] = 255                       # 合成：白色方塊（像傷害數字）蓋住填色中段
check(B.read(a, "iphone8") is None, "合成遮擋：白色方塊蓋住填色中段 → None")
a = base.copy()
a[105:135, 200:260] = (200, 60, 200)            # 合成：彩色方塊（像球／特效）蓋住白線和填色
check(B.read(a, "iphone8") is None, "合成遮擋：彩色方塊蓋住白線 → None")
a = base.copy()
a[116:134, 120:124] = (30, 160, 230)            # 合成：黃色中間插一段別的顏色（同層斷成兩段）
check(B.read(a, "iphone8") is None, "合成：黃色斷成兩段（中間夾別色）→ None")
check(B.read(base, "nodev") is None and B.explain(base, "nodev")[0] is None, "沒驗證過的裝置（不在 VERIFIED）→ None")
check(B.read(base, "ipad") is None, "iPhone 的圖當成 iPad（圖高不符）→ None")
check(B.read(base, "main16pm") is None, "iPhone 的圖當成 main16pm（圖高不符）→ None")
check(B.read(base[:, :700], "iphone8") is None, "寬不是 750 → None")
check(B.read(os.path.join(FX, "沒有這張.jpg"), "iphone8") is None, "檔案不存在 → None（不丟例外）")

# ---------- 3. cleared ----------
check(B.cleared(fx("iphone8_20261206-000348_006_end"), "iphone8") is True, "友情把這一段打光、停球後血條消失 → cleared True")
check(B.cleared(fx("iphone7_20261204-090204_011_end"), "iphone7") is True, "BOSS 段打完的停球後畫面 → cleared True")
check(B.cleared(fx("iphone7_20261208-140846_008_end"), "iphone7") is False, "有外框但被特效擋住 → cleared False（不是打完）")
check(B.cleared(fx("iphone8_20261205-173600_007_before"), "iphone8") is False, "血條還在 → cleared False")
check(B.cleared(base, "nodev") is None, "沒驗證過的裝置 → cleared None")
check(B.cleared(base, "main16pm") is None, "iPhone 的圖當成 main16pm（圖高不符）→ cleared None")

# ---------- 4. damage ----------
b0 = B.read(fx("iphone8_20261205-201012_007_before"), "iphone8")
e0 = B.read(fx("iphone8_20261205-201012_007_end"), "iphone8")
d = B.damage(b0, e0)
check(d["state"] == "ok" and d["drop"] is not None and abs(d["drop"] - 0.1545) <= 0.01,
      f"真實部分扣血（青 1.0 → 0.8455）→ ok、drop≈0.1545：{d}")
b1 = B.read(fx("iphone8_20261206-000348_006_before"), "iphone8")
e1 = B.read(fx("iphone8_20261206-000348_006_end"), "iphone8")
d = B.damage(b1, e1)
check(b1 is not None and e1 is None and d["state"] == "unknown" and d["drop"] is None,
      f"真實友情打光：停球後讀不到 → unknown（要靠 cleared 判）：{d}")
check(B.damage(None, b0)["state"] == "unknown" and B.damage(None, None)["state"] == "unknown", "before 是 None → unknown")
mk = lambda r, layer="yellow", label="BOSS": {"ratio": r, "layer": layer, "conf": "high", "why": "合成", "label": label}  # noqa: E731
d = B.damage(mk(0.30), mk(0.95))
check(d["state"] == "layer_change" and d["drop"] is None, f"合成 after 0.95 > before 0.30 → layer_change（不能算負傷）：{d}")
d = B.damage(mk(0.30, "cyan"), mk(0.90, "green"))
check(d["state"] == "layer_change", f"合成 層色 cyan→green → layer_change：{d}")
d = B.damage(mk(0.30, "cyan"), mk(0.20, "green"))
check(d["state"] == "layer_change", f"合成 層色不同即使比例變小也是 layer_change：{d}")
d = B.damage(mk(0.50), mk(0.505))
check(d["state"] == "ok" and d["drop"] == 0.0, f"合成 差在容差內（+0.005）→ ok、drop 0：{d}")
d = B.damage(mk(0.50), mk(0.0, None))
check(d["state"] == "ok" and abs(d["drop"] - 0.50) < 1e-9, f"合成 after 整條打光（layer None、0.0）→ ok、drop＝before：{d}")
d = B.damage(mk(0.50), mk(0.40, label="ENEMY"))
check(d["state"] == "unknown", f"合成 條種 BOSS→ENEMY → unknown：{d}")
for k in ("state", "drop", "why"):
    check(k in B.damage(b0, e0), f"damage 回傳有 {k}")

# ---------- 6. main16pm（552x1200 真圖；版面同 iPhone 8 平移 view.y_shift +146.8） ----------
M = "main16pm_20261208-213205_"
check("main16pm" in B.VERIFIED, "main16pm 在 VERIFIED")
expect_read(M + "004_before", "cyan", 0.827, "high")                           # 青、右邊露出綠
expect_read(M + "005_before", "green", 0.239, "high")                          # 綠、右邊露出黃
expect_read(M + "007_before", "yellow", 0.182, "high")                         # 黃、右邊暗紅／黑（扣掉的血）
expect_read(M + "007_end", "yellow", 0.053, "high")
expect_read(M + "008_before", "yellow", 0.053, "high")
check(B.read(fx(M + "002_before"), "main16pm") is None, "main16pm ENEMY 條（中頭目）→ read 預設 None")
expect_read(M + "002_before", "yellow", 1.0, "high", label="ENEMY", allow_enemy=True)
for n, why in (("004_end", "青段打光、停球後血條消失"), ("005_end", "綠段打光、停球後血條消失"),
               ("006_before", "BATTLE 5、BOSS 離場沒有大血條"), ("008_end", "STAGE CLEAR")):
    r = B.read(fx(M + n), "main16pm")
    check(r is None, f"main16pm {n}：{why} → None（讀到 {r}）")
for n in ("004_end", "005_end", "006_before"):
    check(B.cleared(fx(M + n), "main16pm") is True, f"main16pm {n}：沒有紫色外框 → cleared True")
check(B.cleared(fx(M + "007_end"), "main16pm") is False, "main16pm 007_end：血條還在 → cleared False")
d = B.damage(B.read(fx(M + "007_before"), "main16pm"), B.read(fx(M + "007_end"), "main16pm"))
check(d["state"] == "ok" and d["drop"] is not None and abs(d["drop"] - 0.130) <= 0.01,
      f"main16pm 真實部分扣血（黃 0.182 → 0.053）→ ok、drop≈0.130：{d}")
d = B.damage(B.read(fx(M + "007_end"), "main16pm"), B.read(fx(M + "008_before"), "main16pm"))
check(d["state"] == "ok" and d["drop"] == 0.0, f"main16pm 停球後 → 下一發出手前（中間沒有我方出手）差 0：{d}")
d = B.damage(B.read(fx(M + "004_before"), "main16pm"), B.read(fx(M + "004_end"), "main16pm"))
check(d["state"] == "unknown", f"main16pm 青段打光：停球後讀不到 → unknown（要靠 cleared 判）：{d}")
B170 = os.path.join(ROOT, "tools", "fixtures", "bond", "20261104-224806", "main16pm", "170.png")
r, why = B.explain(B170, "main16pm")
check(r is None and "不認得" in why, f"main16pm 四人羈絆 170：有外框、整條淡青灰色認不得 → None（{why}）")
check(B.cleared(B170, "main16pm") is False, "main16pm 170：有外框讀不到 → cleared False（不是打完）")
m16 = V.load(fx(M + "007_before"), PROFILES["main16pm"]["rect"])
check(m16.shape[:2] == (1630, 750) and B.read(m16, "main16pm") == B.read(fx(M + "007_before"), "main16pm"),
      "main16pm 陣列輸入（750x1630）和檔名輸入結果一樣")
a = m16.copy()
a[263:281, 300:340] = 255                       # 合成：白色方塊蓋住填色中段（iPhone 8 的 116～134 ＋147）
check(B.read(a, "main16pm") is None, "main16pm 合成遮擋：白色方塊蓋住填色中段 → None")
a = m16.copy()
a[252:282, 200:260] = (200, 60, 200)            # 合成：彩色方塊蓋住白線和填色
check(B.read(a, "main16pm") is None, "main16pm 合成遮擋：彩色方塊蓋住白線 → None")
a = (m16 * 0.5).astype(m16.dtype)               # 合成：整張變暗（暫停、對話框）
check(B.read(a, "main16pm") is None, "main16pm 合成：整張變暗 ×0.5 → None")
check(B.read(fx(M + "007_before"), "iphone8") is None, "main16pm 的圖當成 iPhone 8（圖高不符）→ None")

# ---------- 5. 常數 ----------
x = B.FRIEND_EFFECTIVE_DROP
check(isinstance(x, float) and B.TOL < x < 1.0, f"FRIEND_EFFECTIVE_DROP＝{x} 在 (TOL, 1) 之間")

print()
if fails:
    print(f"❌ test_boss_hp：{len(fails)} 項失敗")
    sys.exit(1)
print("✅ test_boss_hp：全部通過")
