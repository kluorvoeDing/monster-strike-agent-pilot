"""
畫面最上方紫色大血條（BOSS／ENEMY）讀剩餘比例（2026-12-08）。只讀圖，不碰手機。

給「弱關 BOSS 先試友情」用：出手前（before）和停球後（end，敵人還沒動）各讀一次，damage() 算這一發扣了多少。
view.top_bar() 只判紫色外框在不在；這裡讀外框裡的填色。

輸入：view.load 的陣列（寬 750 的遊戲畫面），或截圖檔名（照 devices.PROFILES[dev]["rect"] 裁切縮放，同 view.targets）。
位置都是 iPhone 7／8（750x1334）的 u，別台用 view.y_shift 上下平移（同 view「別台的 y」）。

量測依據（只讀 .debug_captures/shots 的真實截圖，2026-12-08；量法：每張有紫色血條的圖找最長的白色橫線）：
- 血條外框裡的軌道上緣有一條 3 列的白線（iPhone 7／8 y 112～114；iPad 縮成寬 750 後 63～66，等於 114＋y_shift −49.3；
  main16pm 縮成寬 750（高 1630）後 259～261，等於 114＋y_shift +146.8）。軌道下緣另有一條 2 列的淡白線，在上緣下方 22～23 列
  （iPhone 7／8 136～137、iPad 88、main16pm 283～284）；只檢查上緣那條。
  白線左端都在 x 82～84；右端分兩種：BOSS 條 592（iPad 590、main16pm 590～592），ENEMY 條 601～602（iPad、main16pm 600）——ENEMY 條的軌道長一截。
  iPhone 8 555 張、iPhone 7 228 張、iPad 27 張、main16pm 22 張（552x1200，見下面「裝置」）有紫色血條的截圖，
  白線所在列和左右端全部落在上面這幾個值。
- 填色在白線下方 4～17 列（iPhone 8 y 118～131，上亮下暗的漸層）；只取上面 ROWS（白線＋5～＋10 列）每欄的中位數。
  滿條時填色左端 x 85～86、右端 BOSS 588～589、ENEMY 598（iPhone 7／8 各數百張）；iPad BOSS 86～588；
  main16pm 填色在 y 265～278（＝iPhone 118～131 ＋147）、BOSS 86～589、ENEMY 86～598。
- 顏色（.debug_captures/shots 三台所有血條圖逐欄統計，再逐張看圖、逐場追前後發確認）：
  - **一種顏色＝BOSS 的一段（一個 BATTLE）**：例 iphone7 20261204-090204 第 3 波青 1.00→0.03、第 4 波綠 1.00→0.23、
    第 5 波黃 0.61→0。順序看到的是 藍？→青→綠→黃（藍只看過滿條）。目前這一段剩下的血從左邊畫起；右邊露出來的是下一段的顏色
    （青底下綠、綠底下黃），最後一段（黃）底下是黑。
    黃（約 233,233,88；main16pm 約 227,225,51）、綠（iPhone 約 80,176,48；iPad 約 17,168,15；main16pm 約 5,168,7）、
    青（iPhone 約 144,208,240；iPad 約 144,240,240；main16pm 約 137,219,227）、藍（約 81,154,226；main16pm 沒看過）。
    layer 回的就是這個顏色代號。
  - 黑＝扣掉的血。殘血時扣掉的部分會一明一暗閃暗紅（約 36,2,1～110,18,10；090204 第 18～21 發同一段黃 0.008 時，
    暗紅亮度在 36～88 之間跳），也當成扣掉的血（一開始誤當成一層，20261205-234959_007_after 等整條暗紅讀成「不認得」）。
  - 亮紅（約 213,45,30）：剛扣掉、動畫中的血（例：iphone8/20261205-153429_005_end 黃 → 亮紅 → 暗紅）。當成已扣掉
    （同 view.bar_fill），conf 降為 low。
  - 一段打光時整條血條消失（停球後畫面上沒有紫色外框），下一張出現的是下一段顏色的滿條或下一波：見 cleared()。
    所以 damage() 的 layer_change 實際上很少出現（12/8 前的書庫資料 0 次）。
- ENEMY 條（中頭目波；白線比 BOSS 條長一截）：read() 回 None（介面約定「沒 BOSS 血條回 None」）；
  要讀用 read(..., allow_enemy=True) 或 explain()，回傳多一個 "label"。
- 讀不到（回 None）：白線不完整（特效擋住，例 iphone7/20261208-140846_008_end 紫色漩渦）、軌道裡有太多不認得的顏色、
  顏色順序不合理（同一色斷成兩段、層色右邊又出現別的層色）、圖高和裝置不符、沒驗證過的裝置。
  iPad 開場血條外框放大動畫（ipad/20261208-120715_004_after）只有外框變大，軌道位置不變，照常讀得到（逐張看過是對的）。

整批結果（2026-12-08，.debug_captures/shots 三台全部 1,600 張）：沒有紫色外框的 789 張全部 None；有外框的 811 張只有 1 張
None（上面的漩渦），其他都讀得到；隨機 30 張（iPhone 22、iPad 8）把讀值畫成直線疊在圖上逐張看過，BOSS／ENEMY 分類和比例都對。

裝置：VERIFIED 的四台有真圖驗證，常數都是 iPhone 7／8 的值加 view.y_shift，沒有各台另訂。
main16pm（2026-12-08 量）：.debug_captures/shots/main16pm 單人書庫極 1 場 23 張（20261208-213205）＋.debug_captures/bond/main16pm
570 張與 tools/fixtures 裡的 main16pm 圖（四人羈絆），截圖都是 552x1200。有紫色外框的 22 張上緣白線全部在 259～261
（round(114＋146.79)＝261），BOSS 右端 590～592、ENEMY 600。以前量到「283」的 2 張（tools/fixtures/bond/20261104-224806/main16pm/106、169）
是量法挑錯線：那兩張上緣白線被剛扣血的亮紅動畫染色，第 260 列只有 96% 夠白，下緣那條 99%，「找最長白線」就挑到下緣 283；
版面和其他張相同（不是 BOSS／ENEMY、單人／四人或解析度的差別）。這兩張因為上緣不到 RIM_MIN 回 None（偏保守）。
讀值：單人那場 11 張有外框的全部讀得到（ENEMY 黃 1.0；BOSS 青 0.827、綠 0.239、黃 0.182→0.053），逐張畫線疊圖看過；
沒有外框的 12 張（小怪波、BOSS 段打完、STAGE CLEAR）全部 None。四人羈絆 11 張有外框：讀到 8 張、None 3 張
（上面 2 張＋170 整條淡青灰色認不得；同一秒 iPhone 8／iPad 也讀不到）；讀到的 8 張逐張看過比例和層色都對
（107 青 1.0 和同一秒 iPhone 8／iPad 一致；bond 1203-063439 左邊亮紅蓋在黃上＝綠段剛打光，回黃 1.0 low）。
藍層在 main16pm 沒有樣本；顏色落在範圍外會回 None。
"""
import os
from typing import Any, Dict, List, Optional, Tuple

RIM_Y = 114                    # iPhone 7／8 白線最下面那列（u）；別台加 view.y_shift
RIM_ROWS = (-2, 0)             # 白線列的檢查範圍（相對 RIM_Y，含）：三列裡任一列夠白就算
ROWS = (5, 10)                 # 填色取這幾列（相對 RIM_Y，含）：iPhone 119～124、iPad 70～75
RIM_X = (85, 588)              # 這一段白線要幾乎全白（兩種條共有的部分）
RIM_MIN = 0.97
RIM_TAIL = (594, 598)          # ENEMY 條白線延伸到 600～602，BOSS 條在 590～592 就結束
XL = 85.0                      # 填色左端（u；第一個填色欄）
XR = {"BOSS": 590.0, "ENEMY": 599.0}   # 填色右端（u；最後一個填色欄＋1）
TRANS = 4                      # 兩段顏色之間容許的過渡欄（反鋸齒、iPad 放大模糊）
OTHER_MAX = 6                  # 扣掉過渡欄後，軌道裡最多幾欄不認得的顏色
LAYERS = ("yellow", "green", "cyan", "blue")
VERIFIED = ("iphone7", "iphone8", "ipad", "main16pm")
# label()（只看條種 BOSS／ENEMY，給全自動 SS 用；不看填色）。2026-12-22 用五台真圖量（BOSS 903 張、ENEMY 340 張）：
# 白線右端 RIM_TAIL 的中位色 BOSS ≤(66,21,58) 的暗紫、ENEMY 三色都 ≥238；填色那幾列的白色端帽 BOSS 在 x 593～597（≥166，ENEMY 同一處 ≤113）、
# ENEMY 在 603～606（≥209，BOSS 同一處 ≤51）。端帽是第二個依據：只看右端顏色時，ENEMY 右端被暗色蓋住就會變成 BOSS。
# 裝置多開放 iPhone XS（條種逐張看圖驗過）。沒放進 VERIFIED：read／cleared 是友情試打在用的，放進去 XS 的書庫「極」會開始試打（沒驗過）。
LABEL_DEVS = VERIFIED + ("iphonexs",)
TAIL_DARK = (80, 36, 70)       # BOSS：白線右端每一色最多這麼亮
TAIL_WHITE = 200               # ENEMY：白線右端每一色至少這麼亮
CAP = {"BOSS": (593, 597), "ENEMY": (603, 606)}    # 填色那幾列（ROWS）的白色端帽 x 範圍（含）
CAP_MIN = 140                  # 端帽最暗的一色至少這麼亮；另一種的端帽位置要比這暗
H_TOL = 6                      # 圖高和 750／aspect 差這麼多以內算這台

# damage() 的容差：同一場第 n 發的停球後（end）和第 n+1 發的出手前（before）中間沒有我方出手，血條應該一樣。
# 2026-12-08 量（書庫三台、同一波、兩張都讀得到同層）：20 對（BOSS 條 14、ENEMY 條 6），差值全部 0.000（最大 |Δ| 0）。容差取 0.01（約 5 欄）當餘裕。
TOL = 0.01

# ---------- 「一發友情對 BOSS 算有效」的門檻：**PROVISIONAL（暫定，友情部分扣血 n=0）** ----------
# 用法（下一步）：cleared(end)＝True 或 damage().state＝"layer_change" → 一律算有效，和門檻無關；
# 只有 state＝"ok"（同一段、沒打光）才比 drop >= FRIEND_EFFECTIVE_DROP。
# 資料（.debug_captures/shots，書庫 lib_*、出手前讀到 BOSS 條；一次性校準腳本不進版控）：
# - 友情（kind=combo，撞 ≥2 隊友）：43 發，全是 iPhone 8 lib_notrap；有停球後截圖的 31 發 **31 發全部打光這一段**（cleared），
#   出手前剩 0.111～1.000（中位 0.840）；部分扣血（ok）0 發 → 沒有任何資料能直接校準「友情扣多少算有效」。另 12 發沒有停球後截圖。
#   iPhone 7、iPad 沒有 BOSS 條上的友情樣本。
# - 非友情（ally／smart／semi／collect）：160 發，有停球後截圖 106 發：打光 91（86%）、部分扣血 15
#   （0 有 8 發＝沒碰到 BOSS；不是 0 的 7 發：0.036、0.155、0.188、0.216、0.307、0.556、0.810）。
# 取「非友情、有碰到但沒打光的單發扣血」7 發的中位數 0.216：友情這一發至少要和一般直接打一下差不多，才算有效。
# 雜訊底線：讀值抖動 0（上面 20 對）、沒碰到 BOSS 是精確的 0.000，所以任何 >0.01 的門檻都不會被讀值抖動誤觸發。
# 想放寬可以改成 7 發的最小值 0.036（只要有扣到就算有效）；n 很小，等有友情部分扣血的實測再重訂。
FRIEND_EFFECTIVE_DROP = 0.216   # PROVISIONAL：友情部分扣血 n=0；由非友情 n=7 推得；只有 iPhone 8／iPhone 7／iPad 書庫資料


def _classify(m: Any) -> List[str]:
    """每欄（中位數 RGB，int）→ 顏色代號；認不得是 "other"。"""
    out = []
    for r, g, b in m.tolist():
        mx = max(r, g, b)
        if mx < 45:
            c = "black"
        elif r >= 170 and g >= 170 and b <= 150 and abs(r - g) <= 45:
            c = "yellow"
        elif r >= 170 and g < 110 and b < 90 and r - g > 100:
            c = "red"
        elif r <= 150 and g < 45 and b < 45 and r - g >= 25:
            c = "black"                 # 殘血時扣掉的部分一明一暗閃暗紅（約 36,2,1～110,18,10），當成扣掉的血
        elif g >= 110 and g - r >= 50 and g - b >= 60:
            c = "green"
        elif b >= 190 and g >= 180 and 90 <= r <= 200 and b - r >= 40:
            c = "cyan"
        elif b >= 180 and 120 <= g < 180 and r <= 130 and b - g >= 40:
            c = "blue"
        else:
            c = "other"
        out.append(c)
    return out


def _runs(cls: List[str]) -> List[List[Any]]:
    """[[代號, 起, 迄(不含)]]。"""
    out: List[List[Any]] = []
    for i, c in enumerate(cls):
        if out and out[-1][0] == c:
            out[-1][2] = i + 1
        else:
            out.append([c, i, i + 1])
    return out


def _parse(cls: List[str]) -> Tuple[Optional[Dict[str, Any]], str]:
    """軌道每欄的顏色 → ({top, edge(欄，相對 XL), red, under, other}, 原因)；不合理回 (None, 原因)。"""
    runs = _runs(cls)
    n = len(cls)
    # 頭尾、兩段之間的短 "other" 是過渡欄，不算
    known: List[List[Any]] = []
    other = 0
    for i, (c, s, e) in enumerate(runs):
        if c != "other":
            if known and known[-1][0] == c:
                known[-1][2] = e
            else:
                known.append([c, s, e])
            continue
        trans = i == 0 or i == len(runs) - 1 or runs[i - 1][0] != runs[i + 1][0]
        if e - s > TRANS or not trans:
            other += e - s
    if other > OTHER_MAX:
        return None, f"軌道裡有 {other} 欄不認得的顏色（被擋住或特效）"
    # 1～2 欄的雜色段（過渡色剛好落進別的顏色範圍）併到旁邊
    known = [k for k in known if k[2] - k[1] > 2] or known
    merged: List[List[Any]] = []
    for k in known:
        if merged and merged[-1][0] == k[0]:
            merged[-1][2] = k[2]
        else:
            merged.append(list(k))
    seq = [k[0] for k in merged]
    if not seq:
        return None, "軌道裡沒有認得的顏色"
    if merged[0][1] > TRANS:
        return None, f"軌道最左邊 {merged[0][1]} 欄認不得"
    if merged[-1][2] < n - TRANS:
        return None, f"軌道最右邊 {n - merged[-1][2]} 欄認不得"
    top = seq[0]
    rest = seq[1:]
    if top in LAYERS:
        red = bool(rest) and rest[0] == "red"
        if red:
            rest = rest[1:]
        if len(rest) > 1 or (rest and rest[0] not in LAYERS + ("black",)) or (rest and rest[0] == top):
            return None, f"顏色順序不合理：{'→'.join(seq)}"
        # 層色右緣：下一段的起點和這段終點的中間（過渡欄各算一半）
        nxt = merged[1][1] if len(merged) > 1 else merged[0][2]
        edge = (merged[0][2] + nxt) / 2.0 if len(merged) > 1 else float(n)     # 只有一段：滿條（右端圓角的過渡欄不扣）
        return {"top": top, "edge": edge, "red": red, "under": rest[0] if rest else None, "other": other,
                "seq": seq}, ""
    if top == "red":
        rest = rest[:]
        if len(rest) > 1 or (rest and rest[0] not in LAYERS + ("black",)):
            return None, f"顏色順序不合理：{'→'.join(seq)}"
        return {"top": None, "edge": 0.0, "red": True, "under": rest[0] if rest else None, "other": other,
                "seq": seq}, ""
    if top == "black" and not rest:
        return {"top": None, "edge": 0.0, "red": False, "under": "black", "other": other, "seq": seq}, ""
    return None, f"顏色順序不合理：{'→'.join(seq)}"


def _load(img: Any, dev_name: str) -> Any:
    if hasattr(img, "shape"):
        return img
    from ms.battle import view as V
    from ms.core.devices import PROFILES
    return V.load(os.fspath(img), PROFILES[dev_name]["rect"])


def read(img: Any, dev_name: str, allow_enemy: bool = False) -> Optional[Dict[str, Any]]:
    """上方大血條目前這一層剩多少。
    img：view.load 的陣列（寬 750），或截圖檔名。dev_name：devices.PROFILES 的鍵（iphone7／iphone8／ipad／main16pm）。
    回 {"ratio": 0～1, "layer": 層色代號或 None, "conf": "high"|"low", "why": str,
        "label": "BOSS"|"ENEMY"（白線長度分的條種；ENEMY 是中頭目波）}；讀不到回 None（絕不用 0.0 代表讀不到）。
    layer：yellow／green／cyan／blue（一種顏色＝BOSS 的一段）；整條黑（這一段已打光、條還沒消失）時是 None、ratio 0.0。
    ratio 0.0 **不等於 BOSS 已死**：1～2 欄（約 0.4%）的殘血會被當成雜色丟掉（例 iphone7 20261204-090204_021_before
    讀 0.0，但同一波還打了第 21 發）；判斷打完用 cleared()。
    這一段剛打光、亮紅動畫蓋在下一段顏色上時，回下一段、ratio 1.0、conf low。
    ENEMY 條（中頭目）預設回 None；allow_enemy=True 才回（label="ENEMY"）。讀不到的原因用 explain() 看。"""
    r = explain(img, dev_name)[0]
    if r is not None and r.get("label") == "ENEMY" and not allow_enemy:
        return None
    return r


def label(img: Any, dev_name: str) -> Tuple[Optional[str], str]:
    """上方大血條是哪一種 → ("BOSS"／"ENEMY"／None, 原因)。讀不到（沒有大血條、被擋住、沒驗證的裝置）是 None，不猜。
    不看填色（XS 有些 BOSS 條填色偏紫、偏灰，explain 認不得），看四件事，全部符合才算：紫色外框在、共有的那段白線完整、
    白線右端（RIM_TAIL）的中位色（BOSS 是外框的暗紫、ENEMY 是白）、填色那幾列的白色端帽在該在的位置（CAP）。
    兩種都要正面符合：ENEMY 右端被塗暗、BOSS 右端被白光蓋住都是讀不到，不會變成另一種。"""
    try:
        if dev_name not in LABEL_DEVS:
            return None, f"{dev_name} 沒有真圖驗證過血條版面"
        import numpy as np
        from ms.battle import view as V
        from ms.core.devices import PROFILES
        a = _load(img, dev_name)
        h, w = int(a.shape[0]), int(a.shape[1])
        if w != 750 or abs(h - 750 / PROFILES[dev_name]["aspect"]) > H_TOL:
            return None, f"圖的大小 {w}x{h} 和 {dev_name} 不符"
        sh = V.y_shift(h)
        if sh is None:
            return None, f"認不得圖高 {h}"
        ry = int(round(RIM_Y + sh))
        if ry + ROWS[1] >= h or ry + RIM_ROWS[0] < 0:
            return None, "血條超出畫面"
        rim = np.asarray(a[ry + RIM_ROWS[0]: ry + RIM_ROWS[1] + 1], dtype=np.int32)
        white = (rim.min(-1) > 190) & (rim.max(-1) - rim.min(-1) < 35)
        full = white[:, RIM_X[0]:RIM_X[1] + 1].mean(axis=1)
        best = int(np.argmax(full))
        if float(full[best]) < RIM_MIN:
            return None, f"沒有完整的血條白線（{float(full[best]):.0%}）：沒有大血條、被擋住或動畫中"
        if not V.top_bar(a):
            return None, "有白線但沒有紫色外框：不是大血條"
        tail = np.median(rim[best, RIM_TAIL[0]:RIM_TAIL[1] + 1], axis=0)
        band = np.median(np.asarray(a[ry + ROWS[0]: ry + ROWS[1] + 1], dtype=np.int32), axis=0)
        cap = {k: int(band[x0:x1 + 1].min()) for k, (x0, x1) in CAP.items()}
        info = f"白線右端 {tuple(int(v) for v in tail)}、端帽 BOSS {cap['BOSS']}／ENEMY {cap['ENEMY']}"
        if all(t <= m for t, m in zip(tail, TAIL_DARK)) and cap["BOSS"] >= CAP_MIN > cap["ENEMY"]:
            return "BOSS", f"BOSS 條（{info}）"
        if min(tail) >= TAIL_WHITE and cap["ENEMY"] >= CAP_MIN > cap["BOSS"]:
            return "ENEMY", f"ENEMY 條（{info}）"
        return None, f"血條右端兩種都不像（{info}）：被擋住或特效"
    except Exception as e:              # 讀不到就是未知
        return None, f"讀血條失敗（{type(e).__name__}: {e}）"


def cleared(img: Any, dev_name: str) -> Optional[bool]:
    """停球後畫面上完全沒有紫色大血條外框（view.top_bar 是 False）→ True：這一段 BOSS 打完／換波了。
    有外框 → False（讀不到填色是被擋住，不是打完）。沒驗證的裝置、圖的大小不對、讀圖失敗 → None。
    **前提：出手前 read() 是 BOSS 條（不是 None）、停球後 read() 是 None** 時才有意義：友情把這一段打光時，
    停球後的圖上血條已經消失，damage() 回 unknown，要再問這個。出手前就沒有 BOSS 條時不要用（小怪波、暫停／對話框變暗、
    結算畫面也都沒有紫色外框，會回 True）；畫面整個變暗而 BOSS 還活著也可能誤回 True（12/8 樣本 0 次，hp.py 記錄過變暗畫面）。
    依據（2026-12-08，.debug_captures/shots 書庫、出手前讀到 BOSS 條、有停球後截圖的 137 發）：停球後沒有外框的 122 發，
    拿同一場下一發的出手前比對，89 發是另一段顏色的新條、33 發沒有大血條（換成小怪波等），沒有一發是「同一段同一個比例還在」；
    有外框卻讀不到的 0 發。逐張看過的例子：iphone8/20261206-000348_006、20261206-001931_006（停球後畫面 BATTLE 6→7）。"""
    try:
        if dev_name not in VERIFIED:
            return None
        from ms.battle import view as V
        from ms.core.devices import PROFILES
        a = _load(img, dev_name)
        h, w = int(a.shape[0]), int(a.shape[1])
        if w != 750 or abs(h - 750 / PROFILES[dev_name]["aspect"]) > H_TOL:
            return None
        return not V.top_bar(a)
    except Exception:
        return None


def explain(img: Any, dev_name: str, devices: Optional[Tuple[str, ...]] = None) -> Tuple[Optional[Dict[str, Any]], str]:
    """同 read，另外回讀不到的原因（讀得到時是 why）。devices：接受哪些裝置（預設 VERIFIED；label 用 LABEL_DEVS）。"""
    try:
        if dev_name not in (VERIFIED if devices is None else devices):
            return None, f"{dev_name} 沒有真圖驗證過血條版面"
        import numpy as np
        from ms.battle import view as V
        from ms.core.devices import PROFILES
        a = _load(img, dev_name)
        h, w = int(a.shape[0]), int(a.shape[1])
        H = 750 / PROFILES[dev_name]["aspect"]
        if w != 750 or abs(h - H) > H_TOL:
            return None, f"圖的大小 {w}x{h} 和 {dev_name} 不符"
        sh = V.y_shift(h)
        if sh is None:
            return None, f"認不得圖高 {h}"
        ry = int(round(RIM_Y + sh))
        if ry + ROWS[1] >= h or ry + RIM_ROWS[0] < 0:
            return None, "血條超出畫面"
        rim = np.asarray(a[ry + RIM_ROWS[0]: ry + RIM_ROWS[1] + 1], dtype=np.int32)
        white = (rim.min(-1) > 190) & (rim.max(-1) - rim.min(-1) < 35)
        best = int(np.argmax(white[:, RIM_X[0]:RIM_X[1] + 1].mean(axis=1)))
        wf = float(white[best, RIM_X[0]:RIM_X[1] + 1].mean())
        if wf < RIM_MIN:
            return None, f"沒有完整的血條白線（{wf:.0%}）：沒有大血條、被擋住或動畫中"
        tail = int(white[:, RIM_TAIL[0]:RIM_TAIL[1] + 1].any(axis=0).sum())
        n_tail = RIM_TAIL[1] - RIM_TAIL[0] + 1
        if tail >= n_tail - 1:
            label = "ENEMY"
        elif tail <= 1:
            label = "BOSS"
        else:
            return None, f"白線右端認不出是 BOSS 還是 ENEMY 條（{tail}/{n_tail}）"
        xr = XR[label]
        x0, x1 = int(XL), int(xr)
        band = np.asarray(a[ry + ROWS[0]: ry + ROWS[1] + 1, x0:x1], dtype=np.int32)
        m = np.median(band, axis=0).astype(np.int32)
        p, why = _parse(_classify(m))
        if p is None:
            return None, why
        ratio = max(0.0, min(1.0, p["edge"] / (xr - XL)))
        conf = "low" if (p["red"] or p["other"] > 0 or p["top"] is None) else "high"
        under = f"，右邊是 {p['under']}" if p["under"] else ""
        if p["top"] is None and p["under"] in LAYERS:
            # 這一層剛打光、亮紅動畫蓋在下一層上：動畫跑完就是下一層全滿
            why = f"{label} 條上一層剛打光（亮紅動畫中），下一層 {p['under']} 全滿"
            return {"ratio": 1.0, "layer": p["under"], "conf": "low", "why": why, "label": label}, why
        if p["top"] is None:
            why = f"{label} 條這一段已打光（{'剛扣血的亮紅後面是黑' if p['red'] else '整條黑'}）"
        else:
            why = f"{label} 條 {p['top']} 層剩 {ratio:.0%}{under}{'；有剛扣血的亮紅（動畫中）' if p['red'] else ''}"
        return {"ratio": round(ratio, 4), "layer": p["top"], "conf": conf, "why": why, "label": label}, why
    except Exception as e:              # 讀不到就是未知
        return None, f"讀血條失敗（{type(e).__name__}: {e}）"


def damage(before: Optional[Dict[str, Any]], after: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """一發前後的血條 → {"state": "ok"|"unknown"|"layer_change", "drop": float|None, "why": str}。
    - 任一讀不到（None）、兩張條種（BOSS／ENEMY）不同 → unknown。
    - 層色不同（兩邊都認得層色）、或 after 比 before 多超過 TOL → layer_change（至少打穿了一層；呼叫端當成有效，
      不能當成零傷或負傷）。
    - 否則 ok，drop＝before−after（在 ±TOL 內的小負值夾成 0）。after 的層色是 None（整條黑、條還沒消失）時 drop＝before。
    注意：這一段被打光時停球後的圖上血條已經消失，after 是 None → 這裡回 unknown；呼叫端要再用 cleared(停球後的圖) 判斷。"""
    if before is None or after is None:
        return {"state": "unknown", "drop": None, "why": "前後有一張讀不到血條"}
    lb, la = before.get("label"), after.get("label")
    if lb and la and lb != la:
        return {"state": "unknown", "drop": None, "why": f"前後條種不同（{lb}→{la}），可能換波"}
    rb, ra = float(before["ratio"]), float(after["ratio"])
    yb, ya = before.get("layer"), after.get("layer")
    if yb and ya and yb != ya:
        return {"state": "layer_change", "drop": None, "why": f"層色 {yb}→{ya}：至少打穿一層（前 {rb:.0%}）"}
    if yb is None and ya is not None:
        return {"state": "layer_change", "drop": None, "why": f"前一張這層已打光、後一張出現 {ya} 層"}
    if ra > rb + TOL:
        return {"state": "layer_change", "drop": None, "why": f"血條變多（{rb:.0%}→{ra:.0%}）：換層或回血，不當成零傷"}
    d = max(0.0, rb - ra)
    return {"state": "ok", "drop": round(d, 4), "why": f"{yb or '—'} 層 {rb:.0%}→{ra:.0%}，扣 {d:.1%}"}
