"""
看懂戰鬥盤面（2026-11-30，自動選路線用；設計見 docs/ROUTE_PLAN.md）。只讀圖，不碰手機。

- 敵人：用小血條的外框找（黑框、上下兩條灰白線，中間是血量）。這個外框和屬性、關卡背景無關。
  舊的 ms_pilot.core.vision.detect_enemies 還要求血條左邊是火屬性圖示，換一關就全部找不到。
- BOSS 的血條在畫面最上面，身體附近沒有小血條：用每一關的位置樣板找（find_boss）；沒做樣板的關卡在 targets 裡改用
  ONNX 盤面偵測（detect_board／onnx_bosses，ms/battle/detector.py；MS_USE_ONNX=0 關掉就找不到 BOSS）。
- 球：1st～4th 標籤。會不會標是每個帳號自己的遊戲設定，單人也一樣（2026-12-01 更正：原本寫「單人沒有標籤」是錯的）；
  沒有標的帳號用球自己的樣子找（ball_tracker.py）。先用樣板比對（see_balls），四種裝置都驗證過：
  2026-11-30 有標的 333 個全部對上（最低 0.88），沒標的最高 0.54；OCR 在 29 張戰鬥圖只讀到 47 個，樣板讀到 109 個。不用 1P～4P：那是玩家編號，
  三人房的房主、兩人房的每個人都有兩顆球，會配錯。

座標一律是遊戲座標（0～1）。圖先縮放到寬 750（兩台小帳的原始寬度）再找。
"""
import os
import sys
import threading
from typing import Any, Dict, List, Optional, Tuple

from ms import ROOT as HERE
sys.path.insert(0, HERE)
from ms.screens import common as S  # noqa: E402

W0 = 750                       # 找血條用的圖寬
FIELD_Y = (0.12, 0.735)        # 戰場在畫面上的 y 範圍（iPhone 7／8 的比例：160～980 u，下緣在血條面板上緣 985 上面；別台用 ref_y 換算）
BAR_MIN, BAR_MAX = 28, 130     # 血條外框中段（直線部分）的寬度。一般約 46，大隻約 64
# 球號樣板、開場位置（ball_tracker.OPEN_X）和球心的左右差（750 寬的 px，加上去才是球心）。樣板是照 OCR 讀到的位置裁的，
# 每個球號歪得不一樣，「3rd」最多；球圖照同樣的位置裁，所以沒有球號的帳號也一樣歪。2026-12-01 用錄影量：
# - 第 1、2 顆撞左右牆，第 3 顆撞右牆＋撞左牆的最低點：三顆的左右牆都相距 680，中心當成 375。第 4 顆只量到停在右轉送牆的位置。
# 沒拿來量、可以核對的：
# - 從圓盤出來時停在圓盤中心：第 1、3、4 顆修正後左右差大多在 1 px 內。
# - 開場位置 62 場都一樣：修正後是 0.200、0.399、0.600、0.800（等距）。
# - 11/30 另一關 26 發（連同修正後的牆）：平均差 5.0 → 3.6 px。
# **找球和比對用原本的位置（門檻都是照它量的），只在 battle_eyes.Eyes.add 記下位置時補上**；
# 直接用 find_labels、Tracker.see 的地方拿到的是沒補的。OCR 讀到的位置偏差不一樣，不補。
LABEL_DX = {1: 0.75, 2: 2.35, 3: -5.5, 4: -3.0}
DX_SRC = ("球號", "球圖", "部分球圖")
LABEL_DY = 0.030               # 球心在標籤下方多少（2026-11-30 在 750x1334 的 16 張裁圖上量：38～40 px）。iPhone 7／8 的高度比例，
                               # 別台用 label_dy(h)（固定 LABEL_DY_U）；名字和值保留給 tools/measure_device_fields.py 等用


# ---------- 別台的 y（2026-12-08） ----------
# 本檔的 y 常數（FIELD_Y、LABEL_Y、TOP_Y、球心 y 上限 BALL_Y_MAX、LABEL_DY）都是在 iPhone 7／8（寬 750、高 1334）量的高度比例。
# 主手機（main16pm）、iPad 的遊戲畫面縮成寬 750 後，所有東西大小一樣（配準縮放 1），只是整個上下平移、高度不同：
# 16PM 往下 146.8 u（高 1630）、iPad 往上 49.3 u（高 1282）（tools/measure_device_fields.py；devices.PROFILES 的 field 就是這樣平移來的）。
# 所以位置＝(iPhone 8 的比例×1334＋平移)／這張圖的高；長度（球心在球號下方）＝固定 u。
# 依據（只讀截圖）：同一場同一秒、球號 x 相同的同號球，球號中心 y 換成 u 扣掉平移後和 iPhone 8 差：16PM 中位數 +0.21 u（112 組）、
# iPad −0.69 u（96 組；兩台都有球在飛的組，差很多的是那些）→ 球心在球號下方是固定 u。原本 0.030 在 16PM 是 48.9 u，球心偏下約 9 u
# （tools/fixtures/bond/20261104-224806/main16pm/157 第 3 顆 smart 算成 187°，同一秒 iPhone 8／iPad 都是 174°）。
# 平移從 PROFILES 的 field 推（y0×H − iPhone 8 的 y0×1334，H＝750／aspect）；用圖高認裝置（差 SHIFT_TOL 以內）。
# iPhone 7／8（平移 0）和認不得的高度一律照用原本的比例，結果逐位元不變。
REF_H = 1334                   # iPhone 7／8 縮成寬 750 的高
LABEL_DY_U = LABEL_DY * REF_H  # 40.02 u（iPhone 8 原值換成 u；別台用這個，iPhone 8 不變）
BALL_Y_MAX = 0.72              # 球心 y 上限（iPhone 8 的比例，960 u：在下牆 944.5 下面一點）
SHIFT_TOL = 6                  # 圖高和 750／aspect 差這麼多以內算同一種裝置（16PM 有 552x1200 →1630、588x1280 →1633 兩種截圖）


def y_shift(h: int, device: Optional[str] = None) -> Optional[float]:
    """寬 750、高 h 的遊戲畫面比 iPhone 7／8 往下平移多少 u；iPhone 7／8 是 0.0，認不得的高度（或那台沒量過 field）回 None。
    每次都照 PROFILES 現在的值算（只有幾台，很快；不快取，測試暫時拿掉 field 時才不會留下舊結果）。
    device：呼叫端知道是哪一台就傳 PROFILES 的名字，直接用那台（圖高還是要在 SHIFT_TOL 內，不然回 None）。
    沒傳就用圖高認：取最接近的一台（2026-12-16 加 iPhone XS：XS 1624 和 16PM 1630.4 只差 6.4，「第一個在範圍內」會靠順序決定）。"""
    from ms.core.devices import PROFILES
    if abs(h - REF_H) <= SHIFT_TOL and (not device or device in ("iphone8", "iphone7")):
        return 0.0
    ref = PROFILES["iphone8"]["field"][2] * REF_H
    best = None
    for name, p in PROFILES.items():
        if device and name != device:
            continue
        H = W0 / p["aspect"] if p.get("aspect") else 0
        if p.get("field") and abs(h - H) <= SHIFT_TOL and (best is None or abs(h - H) < best[0]):
            best = (abs(h - H), p["field"][2] * H - ref)
    return best[1] if best else None


def ref_y(f: float, h: int) -> float:
    """iPhone 7／8 量的高度比例 f → 這張圖（高 h）上同一個位置的比例。iPhone 7／8、認不得的高度：原值。"""
    s = y_shift(h)
    return f if not s else (f * REF_H + s) / h


def label_dy(h: int) -> float:
    """球心在球號下方多少（這張圖的高度比例）。iPhone 7／8、認不得的高度：原本的 LABEL_DY。"""
    return LABEL_DY if not y_shift(h) else LABEL_DY_U / h


def ball_y(y: float, h: int) -> float:
    """球號中心 y（比例）→ 球心 y（比例，封頂 BALL_Y_MAX 換到這台）。"""
    return min(y + label_dy(h), ref_y(BALL_Y_MAX, h))


def load(png: str, rect: Tuple[float, float, float, float]) -> Any:
    """遊戲畫面 → 寬 750 的陣列（int16，RGB）。"""
    import numpy as np
    from PIL import Image
    im = Image.open(png).convert("RGB")
    W, H = im.size
    x0, y0, x1, y1 = rect
    im = im.crop((round(x0 * W), round(y0 * H), round(x1 * W), round(y1 * H)))
    if im.width != W0:
        im = im.resize((W0, round(im.height * W0 / im.width)), Image.LANCZOS)
    return np.asarray(im, dtype=np.int16)


def bar_frames(a: Any) -> List[Tuple[int, int, int]]:
    """小血條的外框：[(中心 x, 中心 y, 直線部分寬)]，單位是寬 750 的像素。"""
    import numpy as np
    h, w = a.shape[:2]
    hi, lo = a.max(axis=2), a.min(axis=2)
    black = hi < 60
    white = (lo > 175) & (hi - lo < 30)
    pale = (lo > 135) & (hi - lo < 30)      # 戰場最下面一排有陰影：血條下緣的白邊只有 150 左右（2026-12-05：458 張出手前截圖漏了 65 隻，多半在最下面一排）
    dark = hi < 150

    def near(m: Any, d0: int, d1: int) -> Any:
        """這一點往下 d0～d1 px 裡有沒有任何一點是 True。"""
        out = np.zeros_like(m)
        for d in range(d0, d1 + 1):
            out |= np.roll(m, -d, axis=0)
        return out

    hit = (near(black, -9, -7) & near(white, -7, -5) & near(dark, -4, -3) &
           near(dark, 2, 4) & near(pale, 4, 6) & near(black, 6, 9) & ~white)
    y0, y1 = int(ref_y(FIELD_Y[0], h) * h), min(int(ref_y(FIELD_Y[1], h) * h), h - 10)
    out: List[Tuple[int, int, int]] = []
    for y in range(max(y0, 10), y1):
        xs = np.flatnonzero(hit[y])
        if len(xs) < BAR_MIN:
            continue
        for seg in np.split(xs, np.flatnonzero(np.diff(xs) > 2) + 1):
            n = int(seg[-1] - seg[0] + 1)
            if BAR_MIN <= n <= BAR_MAX and len(seg) >= 0.9 * n:
                out.append((int(seg[0] + seg[-1]) // 2, y, n))
    best: List[Tuple[int, int, int]] = []
    for x, y, n in sorted(out, key=lambda b: -b[2]):
        if not any(abs(x - bx) < 40 and abs(y - by) < 10 for bx, by, _ in best):
            best.append((x, y, n))
    return best


def bar_fill(a: Any, x: int, y: int, n: int) -> float:
    """血量比例（0～1）：直線部分裡黃色或綠色的欄位佔多少。紅色是剛扣掉的血（真實：152.png 整排敵人同時變紅），不算。"""
    seg = a[y - 1:y + 2, max(0, x - n // 2):x + n // 2 + 1].mean(axis=0)
    if not len(seg):
        return 0.0
    return float(((seg[:, 1] > 110) & (seg[:, 1] - seg[:, 2] > 60)).mean())


# 身體中心在血條上方多少、碰撞半徑多少（寬 750 的像素）。2026-11-30 在 4 隻敵人的裁圖上目測 62～92 px，
# 取中間值，只是粗估；選路線時要把這個誤差算進去。
BODY_DY, BODY_R = 74, 55


def targets(png: Any, rect: Any, stage: str, det: Any = None) -> List[Dict[str, Any]]:
    """這張畫面的小怪＋BOSS（boss=True），給選路線用。
    小怪一律用血條（bar_frames）；BOSS 有手做樣板的關卡（assets/boss/<關卡>.npz）只用樣板，行為和以前一樣。
    **沒有樣板的關卡**（包括 stage=""）才用 ONNX 偵測（onnx_bosses；MS_USE_ONNX=0 關掉），回來的 BOSS 帶 src="onnx"、conf。
    png：檔名（照 rect 裁切、縮到寬 750），或已經是 load() 的陣列（這時 rect 不用）。
    det：同一張圖已經跑過的 detect_board 結果（給了就不再推論；boss 門檻要 <= ONNX_BOSS_FLOOR，見 ONNX_TARGETS_CONF）。"""
    a = png if hasattr(png, "shape") else load(png, rect)
    es = enemies_in(a)
    if has_boss_templates(stage):
        b = find_boss(a, stage)
        return es + ([dict(b, boss=True)] if b else [])
    return es + onnx_bosses(a, es, det)


def detect_board(a: Any, conf: Any = None) -> Any:
    """通用盤面偵測（ms/battle/detector.py，board_v1.onnx）。a：load() 的陣列。
    回 BoardDetections：by_class["boss"／"enemy"／...] = [{x, y, x0, y0, x1, y1, w, h, conf}]，座標慣例同本檔
    （x、w 除以寬，y、h 除以高）。MS_USE_ONNX=0、模型不存在或載入失敗時回空結果（ok=False），不丟例外。
    conf：{類別: 門檻} 覆寫 board_v1.json 的預設門檻。"""
    from ms.battle import detector as DT
    return DT.detect(a, conf)


# ---------- 沒有樣板的關卡：用 ONNX 找 BOSS（2026-12-07） ----------
# 採用條件（board_v1.json 的 boss 預設門檻 0.766 是 val F1 最佳點；這裡另外用較低的底線取候選，再分兩段）：
# - 信心 >= ONNX_BOSS_MIN：直接採用。
# - ONNX_BOSS_FLOOR <= 信心 < ONNX_BOSS_MIN：要畫面上方有紫色大血條（top_bar）才採用。
#   依據：2026-12-07 用 589 張 iPhone 7／8 出手前截圖（書庫、訓練）：有 >=0.766 BOSS 框的 382 張有 381 張看得到紫色血條，
#   ONNX 什麼 BOSS 都沒找到的 187 張有 186 張看不到。紫色血條在「ENEMY」波也會出現（那時場上是中頭目，模型也標成 boss），
#   所以它是「場上有大隻的」的證據，不是「這一波是 BOSS 戰」的證據；只拿來撐低信心的框，不單獨成立。
#   val（93 張）0.30～0.50 的 BOSS 框 2 個都是誤認（特效、紅色徽章），0.50～0.766 3 個對 1 個；樣本很少，只能當參考。
# - 框裡（水平中間、下半部到框下緣再往下 ONNX_BAR_DY）有小血條的不算：那是已經用血條找到的大隻小怪（龍騎士、蝸牛等）。
#   2026-12-07 同一批 589 張：這條拿掉 20 個框（其中 >=0.766 的 8 個），20 個逐張看圖都是腳下有小血條的小怪，沒有真 BOSS。
ONNX_BOSS_MIN = 0.50
ONNX_BOSS_FLOOR = 0.30
ONNX_BOSS_MAX = 3                # 一張最多幾隻（信心高到低）
ONNX_BAR_DX, ONNX_BAR_DY = 0.30, 0.03     # 血條離框中心的水平距離（框寬的比例）、框下緣往下多少（畫面高的比例）
# ONNX 的 BOSS 框是整張立繪，物理碰撞範圍小得多。碰撞框半寬＝ONNX_BOSS_K ×（框半寬＋框半高）／2（u），中心＝框中心。
# 校準（2026-12-07，一次性分析腳本沒進版控；資料都是真實紀錄）：
# - 羅亞（assets/boss/roa.npz 的 hit＝錄影量過的碰撞框，半寬 108.5、半高 105 u）：tools/fixtures/terrain/roa_{left,top,bottom}.jpg
#   3 張（同一隻 BOSS，N≈1）ONNX 框半寬 184～186 u → 半寬比 0.582～0.590；半高比 0.576～0.723（中位 0.599）；
#   框中心比碰撞框中心偏右 10～12 u、y 差 -34～+3 u（中位 -9）。
# - 書庫無陷阱（iPhone 8，tools/hitbox_points.collect 的反彈點，317 發錄影）：撞到「不是小怪、也不是隊友」的反彈點、
#   最靠近 ONNX BOSS 框（>=0.50）而且面對得上的 33 點（17 場、多隻不同 BOSS）：（球心到框中心距離－球半徑 40）／框半寬或半高
#   中位數 0.586（左右面 11 點中位 0.446、上下面 22 點中位 0.633），四分位 0.38～0.74。取 0.58 時平均絕對誤差 28.8 u、
#   取 0.55 時 28.8 u（實際比預測大，中位 5 u）。
# 兩組中位數都約 0.585；誤差很大（約 29 u，比 planner.NOISE 的位置誤差 14 u 大一倍），所以取稍小的 0.55
# （寧可少算碰到，也不要規劃出擦不到的路線）。kemono 的 r 是目測，沒拿來校準。
ONNX_BOSS_K = 0.55
# targets／onnx_bosses 需要的 detect_board 門檻（其他類別用模型預設）。和別的用途共用同一次推論時，要用「各類取較寬」合併後的門檻
# 跑一次（smart.scene），onnx_bosses 會自己用 ONNX_BOSS_FLOOR 事後篩選：同一類別的框，門檻放寬只會多出更低分的框，
# 原本門檻以上的框（含 NMS 結果）完全一樣（detector._run 的 NMS 是每類別各自、高分先留）。
ONNX_TARGETS_CONF = {"boss": ONNX_BOSS_FLOOR}


def top_bar(a: Any) -> bool:
    """畫面上方（高度 3%～20%）有沒有紫色的 BOSS／ENEMY 大血條外框：某一列有 >=30% 是紫色。
    2026-12-07 量：iPhone 7／8 在 7.8%（589 張出手前截圖）；main16pm 的遊戲畫面上下有黑邊，在 16% 左右（只到 14% 時全部漏掉）。
    訓練資料的 750 寬裁圖：main16pm reizetsu 有 BOSS 標註 42/42 張是 True、沒標註 2/23；羈絆 有標註 5/8、沒標註 0/28；
    iPad 有標註 7/10、沒標註 1/41。iPhone 7／8 的結果和只看 3%～14% 時完全一樣。"""
    import numpy as np
    h = a.shape[0]
    t = np.asarray(a[int(0.03 * h): int(0.20 * h)], dtype=np.int32)
    if not t.size:
        return False
    p = (t[..., 0] - t[..., 1] > 40) & (t[..., 2] - t[..., 1] > 60) & (t[..., 2] > 120)
    return bool(p.mean(axis=1).max() >= 0.30)


def onnx_bosses(a: Any, es: List[Dict[str, Any]], det: Any = None) -> List[Dict[str, Any]]:
    """沒有樣板的關卡：ONNX 找到的 BOSS → 和 find_boss 相容的 dict（boss=True、x、y、r），多帶 src="onnx"、conf、
    box=[x0, y0, x1, y1]。沒有 hit／base（沒量過，planner.box_of 會套 scale 穩健倍數）、沒有 bar_x（hitbox_points、
    enemy_contacts 靠這個略過 BOSS）。es：同一張圖的 enemies_in（去掉已經用血條找到的大隻小怪）。
    det：同一張圖的 detect_board 結果（沒給就自己用 ONNX_TARGETS_CONF 跑一次）；信心低於 ONNX_BOSS_FLOOR 的框一律不看。
    MS_USE_ONNX=0 或模型不能用就回 []。"""
    if det is None:
        det = detect_board(a, dict(ONNX_TARGETS_CONF))
    if not getattr(det, "ok", False):
        return []
    h, w = a.shape[:2]
    bar = None
    out: List[Dict[str, Any]] = []
    for b in det.by_class.get("boss", []):
        if len(out) >= ONNX_BOSS_MAX:
            break
        if b["conf"] < ONNX_BOSS_FLOOR:          # 外面給的 det 可能用更寬的門檻跑
            continue
        if b["conf"] < ONNX_BOSS_MIN:
            if bar is None:
                bar = top_bar(a)
            if not bar:
                continue
        if any(abs(e["bar_x"] - b["x"]) < ONNX_BAR_DX * b["w"] and b["y"] <= e["bar_y"] <= b["y1"] + ONNX_BAR_DY
               for e in es if "bar_x" in e):
            continue
        r = ONNX_BOSS_K * (b["w"] * w + b["h"] * h) / 4 / w
        out.append({"name": "onnx", "x": float(b["x"]), "y": float(b["y"]), "r": round(float(r), 4),
                    "score": float(b["conf"]), "conf": float(b["conf"]), "src": "onnx",
                    "box": [float(b["x0"]), float(b["y0"]), float(b["x1"]), float(b["y1"])], "boss": True})
    return out


def enemies(png: str, rect: Tuple[float, float, float, float]) -> List[Dict[str, float]]:
    return enemies_in(load(png, rect))


def enemies_in(a: Any) -> List[Dict[str, float]]:
    """[{x, y, r, hp, bar_x, bar_y}]：x、y 是身體中心的估計（遊戲座標）；r 是佔畫面寬的比例。"""
    h, w = a.shape[:2]
    out = []
    for x, y, n in bar_frames(a):
        k = max(1.0, n / 46)                                  # 血條比較長的體型比較大
        out.append({"x": round(x / w, 4), "y": round((y - BODY_DY * k) / h, 4), "r": round(BODY_R * k / w, 4),
                    "hp": round(bar_fill(a, x, y, n), 2), "bar_x": round(x / w, 4), "bar_y": round(y / h, 4)})
    return sorted(out, key=lambda e: (e["bar_y"], e["bar_x"]))


# ---------- BOSS：每一關固定的幾個位置，看那裡的圖像不像（tools/build_boss_templates.py） ----------
BOSS_DIR = os.path.join(HERE, "assets", "boss")
BOSS_MIN = 0.55              # 2026-11-30 獸族大小姐 4 個位置：74 張找到的最低 0.756，別關的畫面最高 0.33（全白特效蓋住時找不到）
BOSS_N = 48
_boss: Dict[str, Any] = {}


def boss_patch(a: Any, x: float, y: float, r: float) -> Any:
    import numpy as np
    from PIL import Image
    h, w = a.shape[:2]
    R, X, Y = int(r * w), int(x * w), int(y * h)
    p = a[max(0, Y - R):Y + R, max(0, X - R):X + R].astype("uint8")
    return np.asarray(Image.fromarray(p).resize((BOSS_N, BOSS_N), Image.BILINEAR), dtype=np.float32)


def ncc(p: Any, t: Any) -> float:
    import numpy as np
    p, t = p - p.mean((0, 1)), t - t.mean((0, 1))
    return float((p * t).sum() / np.sqrt((p * p).sum() * (t * t).sum() + 1e-6))


def _boss_templates(stage: str) -> Dict[str, Any]:
    """這一關的 BOSS 樣板（第一次讀檔後快取）；沒有就是空的。"""
    import numpy as np
    with _tpl_lock:
        if stage not in _boss:
            f = os.path.join(BOSS_DIR, stage + ".npz")
            got = {}
            if os.path.exists(f):
                with np.load(f) as z:
                    got = {k[2:]: (z[k], [float(v) for v in z["p_" + k[2:]]],
                                   [float(v) for v in z["h_" + k[2:]]] if "h_" + k[2:] in z.files else None)
                           for k in z.files if k.startswith("t_")}
            _boss[stage] = got
        return _boss[stage]


def has_boss_templates(stage: str) -> bool:
    """這一關有沒有手做的 BOSS 樣板（有的話 targets 只用樣板，不跑 ONNX）。"""
    return bool(_boss_templates(stage))


def find_boss(a: Any, stage: str) -> Any:
    """這一關的 BOSS 現在在哪：{name, x, y, r, score}；沒有樣板或都不像就回 None。
    量過碰撞範圍的多回 base（平常的位置）、hit（中心偏右、偏下、半寬、半高，單位 u）：BOSS 會上下晃，
    碰撞範圍跟著晃，但撞到時晃到哪裡沒辦法先知道，所以用平常的位置（2026-12-01 羅亞影片）。"""
    tpl = _boss_templates(stage)
    if not tpl:
        return None
    h, w = a.shape[:2]
    best = None
    for name, (t, (x, y, r), hit) in tpl.items():
        # BOSS 的位置每次會差一點（2026-11-30 B6 偏了十幾 px 就認不出）：先每 12 px 找，再每 4 px 細找
        cand, step = (0, 0), 12
        score = -1.0
        for rng in (range(-3, 4), range(-2, 3)):
            cx, cy = cand
            for i in rng:
                for j in rng:
                    dx, dy = cx + i * step, cy + j * step
                    s = ncc(boss_patch(a, x + dx / w, y + dy / h, r), t)
                    if s > score:
                        score, cand = s, (dx, dy)
            step = 4
        if score >= BOSS_MIN and (not best or score > best["score"]):
            best = {"name": name, "x": round(x + cand[0] / w, 4), "y": round(y + cand[1] / h, 4), "r": round(r, 4), "score": round(score, 3)}
            if hit:
                best.update(base=[round(x, 4), round(y, 4)], hit=list(hit))
    return best


def balls(items: List[Dict[str, Any]], h: Optional[int] = None) -> Dict[int, Tuple[float, float]]:
    """1st～4th 標籤 → {第幾顆: 球心}。h：遊戲畫面縮成寬 750 的高（game_h；沒給＝iPhone 7／8 的比例，原本的行為）。"""
    if h is None:
        return {n: (it["x"], min(it["y"] + LABEL_DY, BALL_Y_MAX)) for n, it in S.ball_labels(items).items()}
    return {n: (it["x"], ball_y(it["y"], h)) for n, it in S.ball_labels(items).items()}


def game_h(aspect: float) -> int:
    """這台遊戲畫面縮成寬 750 的高（aspect＝devices.PROFILES 的寬/高；和 load() 出來的陣列一樣高，不用讀圖）。"""
    return round(W0 / aspect)


# ---------- 球號的樣板比對（OCR 在戰鬥畫面上四個球號平均只讀到兩個） ----------
TPL_FILE = os.path.join(HERE, "assets", "labels", "ordinal_w750.npz")
TPL_MIN = 0.68               # 最低相似度。2026-11-30：看得到的 0.84 以上、被遮住一半的 0.73～0.88、沒有球號的畫面最高 0.49
TPL_GAP = 0.06               # 同一個位置有兩種球號都像時，至少要贏這麼多
# 球號可能出現的 y（樣板高度的關係，從 0.065 找起大約能找到球心 0.094 以下的球）。2026-12-01 13:35 iPhone 7 從 0.13 找起，
# 第 2 顆停在左上角就讀不到、整場停下。放寬到 0.095 後，8,576 張真實截圖多找到 94 個，逐一看圖都是真的；
# 審查又看到 0.095 上面還漏 80 個真的球號（球心最高約 0.094），不是球號的最高約 0.53（門檻 0.68），所以改成 0.065。
# 原本找到的都沒有少，位置差不到 0.002
LABEL_Y = (0.065, 0.70)        # iPhone 7／8 的比例；別台用 ref_y 換算（見上面「別台的 y」）
_tpl: Dict[int, Any] = {}
_tpl_lock = threading.Lock()


# 1P～4P 玩家編號（沒有標第幾顆的帳號，例如 A01，球上顯示這個）。樣板用大廳左邊的編號和戰場上的編號做
# （tools/build_label_templates.py --player），字型、大小和戰場上一樣。
PLAYER_FILE = os.path.join(HERE, "assets", "labels", "player_w750.npz")
_ptpl: Dict[int, Any] = {}


def _load_tpl(path: str, into: Dict[int, Any]) -> Dict[int, Any]:
    with _tpl_lock:                  # 兩台同時第一次載入時，不能讓另一台拿到只有一半的樣板
        if len(into) != 4:
            import numpy as np
            with np.load(path) as z:
                got = {n: (z[f"t{n}"].astype(np.float32), z[f"m{n}"].astype(np.float32)) for n in (1, 2, 3, 4)}
            into.update(got)
    return into


def _templates() -> Dict[int, Any]:
    return _load_tpl(TPL_FILE, _tpl)


def _player_templates() -> Dict[int, Any]:
    return _load_tpl(PLAYER_FILE, _ptpl)


def see_balls(png: str, rect: Tuple[float, float, float, float], items: List[Dict[str, Any]],
              on_error: Any = None) -> Dict[int, Tuple[float, float]]:
    """這張畫面看得到的球：樣板比對為主，樣板沒找到的才用 OCR。讀圖失敗就只用 OCR（iPhone 7／8 的比例），原因交給 on_error(文字)。"""
    try:
        a = load(png, rect)
    except Exception as e:
        if on_error:
            on_error(f"{type(e).__name__}: {e}")
        return balls(items)
    out = balls(items, a.shape[0])
    try:
        out.update({n: (float(v[0]), float(v[1])) for n, v in find_labels(a).items()})
    except Exception as e:
        if on_error:
            on_error(f"{type(e).__name__}: {e}")
    return out


def label_scores(g: Any, n: int, tpl: Any = None) -> Any:
    """整張圖每個位置和第 n 個樣板的相似度（只比字和外框的像素；-1～1，左上角對齊）。g＝min(R,G,B)。
    tpl：用哪一組樣板（預設 1st～4th）。"""
    import numpy as np
    t, m = (tpl or _templates())[n]
    H, W = g.shape[0] + t.shape[0], g.shape[1] + t.shape[1]
    k = m.sum()
    t0 = (t - (t * m).sum() / k) * m
    F = np.fft.rfft2(g, (H, W))
    F2 = np.fft.rfft2(g * g, (H, W))
    Mf = np.conj(np.fft.rfft2(m, (H, W)))
    h, w = g.shape[0] - t.shape[0] + 1, g.shape[1] - t.shape[1] + 1
    inv = lambda X: np.fft.irfft2(X, (H, W))[:h, :w]
    s1, s2 = inv(F * Mf), inv(F2 * Mf)
    num = inv(F * np.conj(np.fft.rfft2(t0, (H, W))))
    var = np.maximum(s2 - s1 * s1 / k, 1.0)
    return num / np.sqrt(var * (t0 * t0).sum()) * (var / k > 20 ** 2)      # 太平的地方（全白特效）不算


def label_peaks(a: Any, top: int = 3, tpl: Any = None) -> List[Tuple[float, int, float, float]]:
    """寬 750 的圖 → [(相似度, 第幾顆, 標籤中心 x, y（遊戲座標）)]，每個球號最多 top 個。tpl：用哪一組樣板（預設 1st～4th）。"""
    import numpy as np
    tpl = tpl or _templates()
    h, w = a.shape[:2]
    y0, y1 = int(ref_y(LABEL_Y[0], h) * h) - 22, int(ref_y(LABEL_Y[1], h) * h) + 22
    g = np.pad(a[y0:y1].min(axis=2).astype(np.float32), ((0, 0), (24, 24)), mode="edge")     # 貼著左右邊的球號可能被切掉一點
    out = []
    for n, (t, _) in tpl.items():
        sc = label_scores(g, n, tpl)
        for _i in range(top):
            y, x = np.unravel_index(int(sc.argmax()), sc.shape)
            v = float(sc[y, x])
            out.append((v, n, (x + t.shape[1] / 2 - 24) / w, (y + t.shape[0] / 2 + y0) / h))
            sc[max(0, y - 12):y + 13, max(0, x - 20):x + 21] = -1
    return sorted(out, reverse=True)


def ball_x(n: int, x: float, src: str = "球號") -> float:
    """球號／球圖比對到的 x → 球心的 x（遊戲座標）。"""
    return x + LABEL_DX.get(n, 0.0) / 750 if src in DX_SRC else x


PLAYER_MIN = 0.62           # 1P～4P 的最低相似度。2026-12-04：2,003 張真實截圖，看得到的 0.63～0.94；沒有編號的地方最高 0.60，
                            # 都是「3rd」被當成「3P」——所以同一個位置序數樣板比較像的一律不算（見 find_player_labels）


def find_player_labels(a: Any, ord_peaks: Any = None) -> Dict[int, Tuple[float, float, float]]:
    """樣板比對找 1P～4P：{第幾顆: (x, 球心 y, 相似度)}，格式和 find_labels 一樣。
    ord_peaks：同一張圖的 label_peaks(a)（序數），沒給就自己算。同一個位置序數樣板（1st～4th）差不多像或更像，就不算：
    「3rd」的「3」和「3P」很像（最高 0.60）。"""
    pk = label_peaks(a, 3, _player_templates())
    h = a.shape[0]
    op = label_peaks(a) if ord_peaks is None else ord_peaks
    near = lambda x, y, x2, y2: abs(x - x2) < 0.03 and abs(y - y2) < 0.012
    out: Dict[int, Tuple[float, float, float]] = {}
    for v, n, x, y in pk:
        if v < PLAYER_MIN or n in out:
            continue
        if any(m != n and u > v - TPL_GAP and near(x, y, x2, y2) for u, m, x2, y2 in pk):
            continue
        if any(u > v - TPL_GAP and abs(x - x2) < 0.06 and abs(y - y2) < 0.02 for u, _m, x2, y2 in op):
            continue
        out[n] = (x, ball_y(y, h), v)
    return out


def find_labels(a: Any) -> Dict[int, Tuple[float, float, float]]:
    """樣板比對找 1st～4th：{第幾顆: (x, 球心 y, 相似度)}。x 是樣板中心，還沒補左右偏差（ball_x）。
    相似度不夠，或同一個位置分不出是哪一號，就不算。最上排被 BOSS 血條蓋住上半部的，另外用下半部樣板補（find_top_labels）。"""
    pk = label_peaks(a)
    h = a.shape[0]
    out: Dict[int, Tuple[float, float, float]] = {}
    for v, n, x, y in pk:
        if v < TPL_MIN or n in out:
            continue
        if any(m != n and u > v - TPL_GAP and abs(x - x2) < 0.03 and abs(y - y2) < 0.012 for u, m, x2, y2 in pk):
            continue
        out[n] = (x, ball_y(y, h), v)
    if len(out) < 4:
        out.update(find_top_labels(a, out))
    return out


# 最上排的球：球號上半部被上方 BOSS／ENEMY 血條蓋住，整個樣板只有 0.6 左右（2026-12-05 21:55 iPhone 8「1st」0.636，
# 第 1、3 顆又是同一隻角色，40 秒找不到球停下）。只比樣板下半部，而且只在標籤中心 y 在 TOP_Y 之間、整個樣板沒找到的球號才用。
# 依據：iPhone 7／8 的 497 張出手前截圖，頂端整個樣板沒找到、下半部 ≥0.60 又不衝突的 19 個，逐張裁圖看都是真的球號、號碼也對；
# 其他位置的雜訊最高約 0.56。
TOP_Y = (0.095, 0.135)        # iPhone 7／8 的比例（127～180 u）；別台用 ref_y 換算
TOP_MIN = 0.70
TOP_CUT = 0.5               # 樣板上面這個比例不比
TOP_SCORE_CAP = 0.84        # 回報的相似度上限：低於 ball_tracker.SURE（0.85），只拿來找球、不拿來記球的樣子（半個球號比較可能認錯號碼，記錯會影響之後好幾回合；2026-12-05 審查）
_half: Dict[int, Any] = {}


def _half_templates() -> Dict[int, Any]:
    full = _templates()                       # 自己會拿鎖；鎖不能重入，所以先在外面載好
    with _tpl_lock:
        if len(_half) != 4:
            got = {}
            for n, (t, m) in full.items():
                m2 = m.copy()
                m2[: int(m.shape[0] * TOP_CUT)] = 0
                got[n] = (t, m2)
            _half.update(got)
    return _half


def find_top_labels(a: Any, have: Any = ()) -> Dict[int, Tuple[float, float, float]]:
    """最上排、上半部被蓋住的球號（格式同 find_labels）。have：已經找到的球號，不再找。"""
    import numpy as np
    h, w = a.shape[:2]
    tpl = _half_templates()
    th = max(t.shape[0] for t, _ in tpl.values())
    ty0, ty1 = ref_y(TOP_Y[0], h), ref_y(TOP_Y[1], h)            # 別台換算（16PM 約 0.168～0.200、iPad 約 0.060～0.102）
    dy = label_dy(h)
    y0, y1 = max(0, int(ty0 * h) - th // 2 - 14), int(ty1 * h) + th // 2 + 14     # 只算最上排那一條（比較快）
    g = np.pad(a[y0:y1].min(axis=2).astype(np.float32), ((0, 0), (24, 24)), mode="edge")
    pk = []
    for n, (t, _) in tpl.items():
        sc = label_scores(g, n, tpl)
        for _i in range(3):
            y, x = np.unravel_index(int(sc.argmax()), sc.shape)
            pk.append((float(sc[y, x]), n, (x + t.shape[1] / 2 - 24) / w, (y + t.shape[0] / 2 + y0) / h))
            sc[max(0, y - 12):y + 13, max(0, x - 20):x + 21] = -1
    pk.sort(reverse=True)
    out: Dict[int, Tuple[float, float, float]] = {}
    for v, n, x, y in pk:
        if v < TOP_MIN or n in have or n in out or not ty0 <= y <= ty1:
            continue
        if any(m != n and u > v - TPL_GAP and abs(x - x2) < 0.03 and abs(y - y2) < 0.012 for u, m, x2, y2 in pk):
            continue
        taken = list(out.values()) + (list(have.values()) if isinstance(have, dict) else [])
        if any(abs(x - q[0]) < 0.06 and abs(y + dy - q[1]) < 0.03 for q in taken):
            continue          # 和已經找到的球號同一個位置：不會是另一顆
        out[n] = (x, ball_y(y, h), min(v, TOP_SCORE_CAP))
    return out
