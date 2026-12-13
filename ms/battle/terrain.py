"""
看懂地形：方塊、傳送洞、弱點板（2026-12-01，羅亞）。只讀圖，不碰手機。

樣板在 assets/terrain/w750.npz（tools/build_terrain_templates.py）。位置是寬 750 的像素。
只有羅亞的資料；被球、敵人、特效蓋住的會漏掉，所以「沒找到」不代表沒有。
固定地形記在 assets/terrain/<關卡>.json：認得是哪一種盤面，就補上被擋住的方塊和洞（complete）。
"""
import json
import math
import os
import sys
import threading
from typing import Any, Dict, List, Tuple

from ms import ROOT as HERE
sys.path.insert(0, HERE)

FILE = os.path.join(HERE, "assets", "terrain", "w750.npz")
TOP, BOTTOM = 0.10, 0.735        # 找的範圍（佔畫面高）
BLOCK_MIN, HOLE_MIN, PANEL_MIN = 0.87, 0.85, 0.75      # 真的 0.9／0.9／0.8 以上；假的多半 0.71 以下、0.53、0.61（見 ROUTE_PLAN）
BLOCK_H = 46.0                   # 方塊半寬、半高
HOLE_R = 40.0                    # 球心離洞中心這麼近就算碰到（還沒量準）
PANEL_H = 46.0                   # 弱點板半寬、半高
LIT = 35.0                       # 板子中間的飽和度：亮 65～82、灰約 3、過渡最高 16
SAME = 8.0                       # 固定地形：同一個洞最多差這麼多
NEED = 3                         # 至少要有這麼多個洞對上，才算認得這個盤面
_tpl: Dict[str, Any] = {}
_boards: Dict[str, Any] = {}
_lock = threading.Lock()


def _load() -> Dict[str, Any]:
    import numpy as np
    with _lock:
        if not _tpl:
            with np.load(FILE) as z:
                _tpl.update({k: z[k].astype("float32") for k in z.files})
    return _tpl


def _match(f: Any, t: Any, m: Any) -> Any:
    """f：(高, 寬, 色)；t：樣板；m：要比的地方。回每個位置的相似度（左上角對齊）。"""
    import numpy as np
    th, tw, c = t.shape
    sz = (f.shape[0] + th, f.shape[1] + tw)
    w = m[..., None]
    n = float(m.sum()) * c
    t0 = (t - (t * w).sum() / n) * w
    inv = lambda X: np.fft.irfft2(X, sz)[:f.shape[0] - th + 1, :f.shape[1] - tw + 1]
    mf = np.conj(np.fft.rfft2(m, sz))
    num = s1 = s2 = 0
    for k in range(c):
        F = np.fft.rfft2(f[..., k], sz)
        num = num + F * np.conj(np.fft.rfft2(t0[..., k], sz))
        s1 = s1 + F * mf
        s2 = s2 + np.fft.rfft2(f[..., k] ** 2, sz) * mf
    var = np.maximum(inv(s2) - inv(s1) ** 2 / n, 1.0)
    return inv(num) / np.sqrt(var * float((t0 ** 2).sum())) * (var / n > 100)


def _peaks(s: Any, low: float, apart: int, top: int = 12) -> List[Tuple[float, int, int]]:
    import numpy as np
    s, out = s.copy(), []
    for _ in range(top):
        y, x = np.unravel_index(int(s.argmax()), s.shape)
        v = float(s[y, x])
        if v < low:
            break
        out.append((v, int(x), int(y)))
        s[max(0, y - apart):y + apart + 1, max(0, x - apart):x + apart + 1] = -1
    return out


def find(a: Any, low: float = 0.0) -> Dict[str, List[Dict[str, float]]]:
    """a：battle_view.load 的圖（寬 750）。回 {"blocks": [{x, y, v}], "holes": [...], "panels": [{x, y, v, lit}]}（像素）。
    low＞0 時連不夠像的候選也回（只給檢查用）。"""
    import numpy as np
    T = _load()
    h = a.shape[0]
    ya, yb = int(TOP * h) // 2 * 2, int(BOTTOM * h) // 2 * 2
    f = a[ya:yb, :a.shape[1] // 2 * 2].astype("float32")
    half = f.reshape(f.shape[0] // 2, 2, f.shape[1] // 2, 2, 3).mean((1, 3))
    out: Dict[str, List[Dict[str, float]]] = {}
    for name, key, mask, mn in (("blocks", "block", None, BLOCK_MIN), ("holes", "hole", "disc", HOLE_MIN)):
        t = T[key]
        m = T[mask] if mask else np.ones(t.shape[:2], "float32")
        out[name] = [{"x": x * 2.0 + t.shape[1], "y": y * 2.0 + t.shape[0] + ya, "v": round(v, 3)}
                     for v, x, y in _peaks(_match(half, t, m), low or mn, 18)]
    t = T["panel"][..., None]
    out["panels"] = []
    for v, x, y in _peaks(_match(f.mean(2, keepdims=True), t, T["panel_mask"]), low or PANEL_MIN, 40):
        cx, cy = x + t.shape[1] // 2, y + t.shape[0] // 2 + ya
        c = a[cy - 22:cy + 22, cx - 24:cx + 24].astype("float32")
        out["panels"].append({"x": float(cx), "y": float(cy), "v": round(v, 3), "lit": bool((c.max(2) - c.min(2)).mean() > LIT)})
    return out


def complete(land: Dict[str, List[Dict[str, float]]], stage: str) -> Dict[str, Any]:
    """認得是這一關的哪一種盤面，就補上被擋住的方塊和洞（v＝0），並多回 board（盤面名稱）、
    walls（轉送牆）、discs（轉送牆的出口）；不認得就原樣回去。
    至少 NEED 個洞對上、看到的洞全部對上，而且只有一種盤面符合才算。弱點板亮不亮會變，不補。"""
    with _lock:
        if stage not in _boards:
            f = os.path.join(HERE, "assets", "terrain", os.path.basename(stage or "") + ".json")
            got: List[Any] = []
            if os.path.exists(f):
                with open(f, encoding="utf-8") as fp:
                    got = json.load(fp)["boards"]
            _boards[stage] = got
        boards = _boards[stage]
    seen = [(h["x"], h["y"]) for h in land.get("holes", ())]
    ok = [b for b in boards if len(seen) >= NEED and all(any(math.dist(s, h) <= SAME for h in b["holes"]) for s in seen)]
    if len(ok) != 1:
        return land
    out: Dict[str, Any] = dict(land, board=ok[0]["name"], walls=[list(w) for w in ok[0].get("walls", ())],
                               discs=[{"x": float(x), "y": float(y)} for x, y in ok[0].get("discs", ())])
    for key in ("holes", "blocks"):
        have = list(land.get(key, ()))
        out[key] = have + [{"x": float(x), "y": float(y), "v": 0.0} for x, y in ok[0][key]
                           if not any(math.dist((x, y), (o["x"], o["y"])) <= 2 * SAME for o in have)]
    return out


# ---------- 通用地形：ONNX 盤面偵測補進來（2026-12-07） ----------
# 門檻（ONNX 信心）。board_v1.json 的預設門檻 warp 0.704、gravity 0.589、move_panel 0.945 比這裡嚴，所以呼叫 detect_board 時要往下傳。
ONNX_WARP_MIN = 0.50
ONNX_BLOCK_MIN = 0.50
ONNX_GRAVITY_MIN = 0.55
# 重力護罩半徑上限（u，r＝框半寬、半高平均，和 find_universal 的 gravities 同一個算法）：超過就丟掉，不當重力圈。
# 依據（2026-12-08，只讀硬碟截圖：tools/fixtures、.debug_captures/shots、ml_work/dataset_v2，信心 >=ONNX_GRAVITY_MIN）：
# 真實重力圈 v2 236 框（同圖不同檔有重複；大圈只來自訓練冒險 BOSS 與 kemono 等約 14 場）最小 67.3、中位數 230.0、最大 267.6；
# 退回用的 v1 最大 280.7（countdown/iphone7/20261204-090204_019_before）。誤判：bond/20261104-224806/iphone8/162.png
# （BOSS 招式特效的白色大圓，前後張都沒有）v2 信心 0.849、r 336.9；主手機 127／191／193 等同類特效 r≈333（信心 <0.55）。
# 取 310：比 v1 真實最大多 29u、比 v2 真實最大多 42u，比 162 的誤判框小 27u。已知漏網：.debug_captures/shots/iphone7/
# 20261204-083320_020_end.jpg 的特效圓 r 283.1（信心 0.749，前後張沒有圈），和真實圈分不開，不擋。
GRAVITY_MAX_R = 310.0
# 弱點 0.45→0.30（2026-12-07 實機複盤）：val 93 張（Gemini 標註、IoU≥0.5）0.45 時 P 1.000／R 0.819（59/72）、0.30 時 P 0.955／R 0.875
# （63/72；多出的 3 個誤報都在 BOSS 身上：爪子 2 個、真弱點旁 30u 的重複框 1 個）。P≥0.95 的最低門檻落在 0.26～0.30 之間
# （0.25 時多一個誤報、P 0.940），這一段和 0.30 的結果完全一樣，取使用者建議的 0.30。實機 10 張 BOSS／中頭目畫面：0.45 認到 5 張
# → 0.30 認到 8 張（多 1-4、2-2、2-5），誤報 0；仍漏 1-7（0.16）、2-9（0.25，被傷害數字遮住）。
ONNX_WEAKPOINT_MIN = 0.30
# 弱點的幾何驗證：中心要落在某個 ONNX boss／enemy 框（信心 >= WP_HOST_MIN）外擴 WP_HOST_PAD 以內，不然不算（離任何怪物都遠的不是弱點）。
# 上面兩組資料裡被它擋掉的都是 0 個（誤報都長在 BOSS 身上）；這是新關卡的保險，實機誤報 0 是靠門檻。宿主門檻＝view.ONNX_BOSS_FLOOR。
WP_HOST_MIN = 0.30
WP_HOST_PAD = 20.0
# 我方球身上的紫色狀態特效會被認成 warp（2026-12-07 第 2 場第 10 發第 4 顆，信心 0.579）：中心離任一我方球心 < WARP_BALL_D
# 而且信心 < WARP_BALL_CONF 的 ONNX warp 不當傳送洞（要呼叫端給 balls）。真傳送洞：羅亞等 terrain fixture 信心都 ≥0.81、離球 ≥108u；
# 訓練＋val 有 ONNX warp（≥0.50）的 116 張：find_universal 的洞只變 1 張（training 圖第 4 顆球身上同樣的紫光，不是傳送洞）；
# 原始框 561 個裡會被擋 2 個，另一個是 reizetsu 傳送洞的重複低分框（0.512，同一個洞 0.755 的框離球 66u 留著，本來就被 ONNX_DEDUP 去掉）。
# 已知風險：球停在真傳送洞正上方、而且那個洞信心 <0.72 時會漏掉這個洞（目前資料沒看到）。
WARP_BALL_D = 45.0
WARP_BALL_CONF = 0.72
ONNX_MOVE_PANEL_MIN = 0.70          # val 只有 3 個框，保守啟用（board_v2 把 move_panel 列為不可靠：v2 預設不輸出，move_panels 一律是空的）
ONNX_DEDUP = 46.0                   # 和已有的洞／方塊（或弱點板）中心距離這麼近就算同一個；相鄰方塊約差 94
# 弱點門檻依模型（det.model＝模型檔名；合成的 BoardDetections 沒有 model，用 ONNX_WEAKPOINT_MIN）。
# board_v2（2026-12-08）：v2 的弱點分數整體偏高，0.30 在 12/7 實機 19 張多出 3 個誤報（0.302／0.394／0.479，都不在弱點上）。
# 取 0.50：v2 val 146 張（Gemini 標註、IoU≥0.5）0.40 時 P 0.958／R 0.938、0.50 時 P 0.968／R 0.928（0.45～0.55 一樣）；
# 12/7 實機 10 張 BOSS／中頭目畫面真弱點 v2 信心 0.578～0.898（10 張全中，v1 0.30 只中 8 張）、誤報最高 0.479。
# 注意：0.50 是看過這 19 張實機圖才定的（val 的 P≥0.95 最低門檻是 0.40），實機圖不算獨立驗證。
# board_v3（2026-12-10，v2 的 11 類＋ally）：暫定沿用 v2 的 0.50，等 v3 的指標出來再看（沒有獨立驗證）。
ONNX_WEAKPOINT_MIN_BY_MODEL = {"board_v1.onnx": ONNX_WEAKPOINT_MIN, "board_v2.onnx": 0.50, "board_v3.onnx": 0.50}
# ---------- board_v2 新類別（2026-12-08） ----------
# 盾（shield）：有翅膀、底下有影子的盾牌（BOSS／敵人身旁浮著，上面常有數字）。2026-12-08 抽 24 個 v2 標註框逐一看圖，都是這種
# 會擋球的盾，沒有平貼地面的盾徽道具。反射球碰到會彈開、貫通球穿過（planner.shields_of）；碰撞框＝ONNX 框（半寬、半高，u），
# 沒有錄影校準。盾會被打掉（有血量），當成一直在的障礙物是保守近似。
# 門檻 0.45（任務指定）：v2 val（32 框，多半是同幾關）0.45 時 P 0.800／R 1.000、0.65 時 P 0.914（Gemini 標註可能漏標，P 偏低估）。
ONNX_SHIELD_MIN = 0.45
# 傷害壁（damage_wall）：board_v2.json 列為不可靠（val 0 框、訓練 4 張），detector 預設不輸出，所以平常 damage_walls 是空的；
# 要用得 detect(..., include_unreliable=True) 自己把 det.unreliable 的框放進 by_class（邏輯先寫好、只用合成輸入測過）。
# 框中心離某一面牆（球心可到範圍外擴 BALL_R＝牆面）DW_EDGE_U 以內、而且框沿著那面牆比較長，才算那面牆的一段 {side, lo, hi, v}；
# lo／hi 是沿著牆的範圍（u，左右牆是 y、上下牆是 x）。認不得裝置（沒有 field）就不輸出。
ONNX_DAMAGE_WALL_MIN = 0.45
DW_EDGE_U = 80.0
# 傷害壁同一面牆的區段：YOLO 常把一條長火牆切成好幾個重疊的框，每段各算一次會讓一次撞牆扣好幾次分。
# 同一面牆、沿牆範圍重疊或相距 <= DW_MERGE_U 的區段合併成一段（信心取最高）；順序照那面牆第一次出現的順序。
# 一個框同時跨兩面牆（L 形角落的大框）中心離兩面牆都遠，不算（已知漏掉）。
DW_MERGE_U = 10.0
# 漏掉的牆用顏色補（2026-12-13，complete_walls）：上、下牆的火牆很細，BOSS 戰時又被 BOSS 血條、球遮掉一部分，board_v3 的框橫跨整面、
# 位置也對，但信心常只有 0.06～0.45（例 iphone8 20261213-234007_006：左 0.755、上 0.231），有些完全沒框；直接降門檻不行——聖夜之王
# 上方的雪簷假框到 0.18，真牆卻低到 0.08。同一張圖的傷害壁是同一種屬性、長得一樣，所以拿過門檻（>= ONNX_DAMAGE_WALL_MIN）的
# 那一面當顏色參考，去量其他牆邊的亮帶，夠像就補一整面。**沒有任何一面過門檻時完全不動**（沒有傷害壁的關卡輸出逐位元不變）。
#   參考色：參考牆往場內 10～40u 之間最亮的那一條（寬 5u），R、G、B、R−B、R−G、G−B 各取第 DW_REF_PCT～100−DW_REF_PCT 百分位，外加 DW_REF_PAD；
#         過門檻的牆不只一面時用顏色最集中的那面。參考牆常被球、敵人擋掉兩三成，百分位取太寬會混進遮擋物的顏色、把沒有火的牆也認成有
#         （第一版取 20 就多認 2 面：iphone8 20261210-004742_002 的上、20261210-022706_002 的右）。
#   分數：往場內 14～36u、寬 DW_BAND_W 的窄帶裡，沿牆有幾成位置看得到參考色（取最高的一條；兩端 50u 是牆角，另一面牆的火會照過來，不算）。
#   對比：同一個量法再往場內 64～108u 量一次，牆邊要比場內高 DW_BAND_EDGE 以上。沒有這條時，火牆和地板同色（訓練關的綠火牆＋草地，
#         iphone7 20261204-084052_003）會把地板認成上牆；ONNX 的那面本身是誤報時，背景色會讓四面都「像」。
# DW_BAND_MIN 0.42：調參的 126 張（四台，逐面看圖標註）真牆最低 0.53、假牆最高 0.26，取中間偏嚴。驗證組見 docs/BATTLE_SPEC.md。
# DW_BAND_EDGE 0.15：同 126 張要補的 41 面真牆留 40 面（奶油色地毯貼著牆的那種會漏）；拿沒有傷害壁的牆硬當參考的 852 面只剩 1 面會多認。
# 參考牆的位置（2026-12-14，DW_REF_IN_U）：參考色取的是「量過的牆面往場內 10～40u」，轉場時牆正滑出畫面，那裡取到的是地板。
# 980 張 xmas 截圖（四台，過 ONNX 門檻的傷害壁框 910 個）的框中心離牆面（正＝往場內）：正常的 907 個在 17.0～40.4u
#（166 面補對的牆用的參考牆 17.2～37.6u）；轉場停球圖 3 個是 −13.9、−20.6、−30.9u，最後那張把左邊的地板補成了牆。
# 兩群中間 −13.9～17.0 沒有東西，取 0＝牆面本身（火焰一定畫在場內）。往場內滑太多（>40.4u）沒有看過實例，不另設上限（DW_EDGE_U 80 本來就擋）。
# 補滿：看過的傷害壁都是整面牆（xmas 126 張逐面看圖；v3 訓練標註的羈絆、訓練、零絕關也是），框蓋到那面牆 DW_FULL_MIN 以上就當整面，
# 補掉被球、血條遮出來的缺口；不到的照原樣（可能真的只有一段）。
DW_REF_IN_U = 0.0
DW_REF_PCT = 30
DW_REF_PAD = 70
DW_BAND_W = 8
DW_BAND_MIN = 0.42
DW_BAND_EDGE = 0.15
DW_FULL_MIN = 0.6
# 地雷（mine，board_v3 起才可信）：v3 標的是場上綠色、中間有眼睛的齒輪（機甲的聖誕女王全程、部分羈絆關），框半徑 31～43u（含齒輪的刺）；
# 不含繞著我方球轉的灰色小刺球（已經撿到的地雷，沒有標）。{x, y, r, v}，r＝框半寬、半高平均（u），同 hearts。
# 門檻 0.45 是暫定值（和 shield／heart／damage_wall 一樣的起點；v2 val 0 框、v3 指標還沒出來），等 v3 的 P／R 再調。
# v2 把 mine 列為不可靠類別：by_class 沒有 mine，mines 平常是空的。
ONNX_MINE_MIN = 0.45
# 不依「離我方球多近」過濾（2026-12-10 用 board_v3 看 xmas 出手前截圖：v3 的 mine 框都是綠色齒輪、沒有框到繞著球轉的灰色小刺球；
# 真的綠色地雷常常就貼在停下來的球旁邊，框中心離球心 58～78u、信心 0.7～0.9，例 iphone8/20261209-211143_002、
# main16pm/20261210-024418_001、iphone7/20261210-015457_002）。v3 的地雷框半徑（框半寬、半高平均）31～43u、中位數 38u（含齒輪的刺）。
# 自己的球起點就碰到的地雷，planner.plan 另外不算。
# 愛心（heart）：補血道具。{x, y, r, v}，r＝框半寬、半高平均（u）。門檻 0.45：v2 val（41 框）0.45 時 P 0.897／R 0.854。
ONNX_HEART_MIN = 0.45
NEW_KEYS = ("gravities", "weakpoints", "move_panels", "shields", "damage_walls", "hearts", "mines")
# 呼叫 detect_board 用的門檻。自己傳 det 給 find_universal 時要用 view.detect_board(a, ONNX_CONF) 產生，
# 不然實際生效的是模型較嚴的預設門檻（事後篩選只能更嚴、不能放寬）。boss／enemy 是弱點幾何驗證的宿主框。
# 模型沒有的類別（v1 沒有 shield／damage_wall／heart）detector 會略過，不影響 v1。
ONNX_CONF = {"warp": ONNX_WARP_MIN, "block": ONNX_BLOCK_MIN, "gravity": ONNX_GRAVITY_MIN,
             "weakpoint": ONNX_WEAKPOINT_MIN, "move_panel": ONNX_MOVE_PANEL_MIN, "boss": WP_HOST_MIN, "enemy": WP_HOST_MIN,
             "shield": ONNX_SHIELD_MIN, "damage_wall": ONNX_DAMAGE_WALL_MIN, "heart": ONNX_HEART_MIN, "mine": ONNX_MINE_MIN}
# 認得固定盤面（complete 回 board）時，洞和方塊只用固定盤面、不加 ONNX 的：固定盤面已經把被擋住的都補齊了。
# 依據：tools/fixtures/terrain/panel_grey.jpg（盤面「三隻龍」沒有方塊）ONNX 把灰色弱點板認成 block（0.656、0.587），
# 加進去就會多出會反彈的假方塊；roa_house 的 ONNX 洞、方塊和固定盤面差約 10 px。


def _onnx_on() -> bool:
    return os.environ.get("MS_USE_ONNX", "1").strip() != "0"


def _ball_px(balls: Any, w: float, h: float) -> List[Tuple[float, float]]:
    """balls：{第幾顆: (x, y, …)} 或 [(x, y, …)]（遊戲座標 0～1，和 smart.decide 的 balls 一樣）→ 像素球心；不是有限數的略過。"""
    vals = balls.values() if isinstance(balls, dict) else (balls or ())
    out: List[Tuple[float, float]] = []
    for b in vals:
        try:
            x, y = float(b[0]) * w, float(b[1]) * h
        except (TypeError, ValueError, IndexError):
            continue
        if math.isfinite(x) and math.isfinite(y):
            out.append((x, y))
    return out


def field_of(h: int) -> Any:
    """寬 750、高 h 的遊戲圖是哪一台 → 那台量過的 field（devices.PROFILES）；認不得或沒量過回 None。"""
    from ms.battle import detector as DT
    from ms.core.devices import PROFILES
    dev = DT.device_of(int(h))
    return (PROFILES.get(dev) or {}).get("field") if dev else None


def wall_segments(boxes: Any, w: float, h: float, field: Any) -> List[Dict[str, Any]]:
    """ONNX 傷害壁框（遊戲座標 0～1）→ 四面牆的區段 [{side, lo, hi, v}]（u）。field：那台的球心可到範圍（devices 的 field）。
    牆面＝球心可到範圍外擴 BALL_R。框中心離某一面牆面 <= DW_EDGE_U、框沿著那面牆比較長（左右牆：框高 >= 框寬；上下牆：框寬 >= 框高）
    才算；離兩面都近（角落）取比較近的。lo／hi 夾在那面牆的長度內。
    同一面牆重疊或相距 <= DW_MERGE_U 的區段合併成一段（v 取最高；同一條火牆被切成幾個框時只算一段），
    輸出順序照每面牆第一次出現的順序（同一面牆內照 lo 由小到大）。
    整段都來自中心不在牆面裡側（< DW_REF_IN_U）的框＝牆正滑出畫面：多一個 off=True（complete_walls 不拿它當參考），其他段沒有這個鍵。"""
    from ms.battle import planner as RP
    if not field:
        return []
    aspect = w / h
    x0, x1, y0, y1 = RP.bounds(aspect, field)
    walls = {"left": x0 - RP.BALL_R, "right": x1 + RP.BALL_R, "top": y0 - RP.BALL_R, "bottom": y1 + RP.BALL_R}
    out: List[Dict[str, Any]] = []
    for b in boxes or ():
        try:
            bx0, bx1 = float(b["x0"]) * w, float(b["x1"]) * w
            by0, by1 = float(b["y0"]) * h, float(b["y1"]) * h
            v = float(b["conf"])
        except (TypeError, ValueError, KeyError):
            continue
        cx, cy, bw, bh = (bx0 + bx1) / 2, (by0 + by1) / 2, bx1 - bx0, by1 - by0
        cand = []
        for side, at in walls.items():
            vert = side in ("left", "right")
            d = abs((cx if vert else cy) - at)
            if d <= DW_EDGE_U and ((bh >= bw) if vert else (bw >= bh)):
                cand.append((d, side))
        if not cand:
            continue
        side = min(cand)[1]
        if side in ("left", "right"):
            lo, hi = max(by0, walls["top"]), min(by1, walls["bottom"])
        else:
            lo, hi = max(bx0, walls["left"]), min(bx1, walls["right"])
        if hi > lo:
            out.append({"side": side, "lo": round(lo, 1), "hi": round(hi, 1), "v": round(v, 3)})
            c = cx if side in ("left", "right") else cy
            if (c - walls[side] if side in ("left", "top") else walls[side] - c) < DW_REF_IN_U:
                out[-1]["off"] = True
    merged: List[Dict[str, Any]] = []
    for side in dict.fromkeys(s["side"] for s in out):          # 每面牆第一次出現的順序
        for s in sorted((s for s in out if s["side"] == side), key=lambda s: (s["lo"], s["hi"])):
            last = merged[-1] if merged and merged[-1]["side"] == side else None
            if last and s["lo"] <= last["hi"] + DW_MERGE_U:
                last["hi"], last["v"] = max(last["hi"], s["hi"]), max(last["v"], s["v"])
                if not s.get("off"):
                    last.pop("off", None)
            else:
                merged.append(dict(s))
    return merged


def complete_walls(a: Any, segs: List[Dict[str, Any]], field: Any) -> List[Dict[str, Any]]:
    """wall_segments 的結果 → 補上漏掉的牆、補滿遮擋的缺口（做法和門檻依據見 DW_REF_PCT 上面的說明）。a：view.load 的圖（寬 750）。
    segs 是空的（沒有任何一面過 ONNX 門檻）就原樣回傳，不看圖；標 off 的（正滑出畫面）不當參考色。用顏色補的那幾段 v＝顏色分數、多一個 src="color"，排在最後面。"""
    if not segs or not field:
        return segs
    import numpy as np
    from ms.battle import planner as RP
    h, w = int(a.shape[0]), int(a.shape[1])
    x0, x1, y0, y1 = RP.bounds(w / h, field)
    at = {"left": x0 - RP.BALL_R, "right": x1 + RP.BALL_R, "top": y0 - RP.BALL_R, "bottom": y1 + RP.BALL_R}
    L, R, T, B = (int(round(at[k])) for k in ("left", "right", "top", "bottom"))
    span = lambda side: (at["top"], at["bottom"]) if side in ("left", "right") else (at["left"], at["right"])

    def band(side: str, i0: int, i1: int) -> Any:
        """那面牆往場內 i0～i1 u 的長條 → (沿牆, 離牆面由近到遠, 6 個顏色特徵)。"""
        if side == "left":
            q = a[T + 50:B - 50, L + i0:L + i1]
        elif side == "right":
            q = a[T + 50:B - 50, R - i1:R - i0][:, ::-1]
        elif side == "top":
            q = a[T + i0:T + i1, max(0, L) + 50:R - 50].transpose(1, 0, 2)
        else:
            q = a[B - i1:B - i0, max(0, L) + 50:R - 50][::-1].transpose(1, 0, 2)
        r, g, b = (q[..., i].astype("int16") for i in range(3))
        return np.stack([r, g, b, r - b, r - g, g - b], -1)

    out: List[Dict[str, Any]] = []
    for side in dict.fromkeys(s["side"] for s in segs):
        mine, (lo, hi) = [s for s in segs if s["side"] == side], span(side)
        if sum(s["hi"] - s["lo"] for s in mine) >= DW_FULL_MIN * (hi - lo):
            mine = [dict(max(mine, key=lambda s: s["v"]), lo=round(lo, 1), hi=round(hi, 1))]
        out += mine
    ref = None                       # (顏色分散程度, 下限, 上限)：過門檻的牆裡顏色最集中的那面
    for side in dict.fromkeys(s["side"] for s in segs if not s.get("off")):
        f = band(side, 10, 40)
        k = min(max(int(f[..., :3].mean(0).sum(1).argmax()), 2), f.shape[1] - 3)
        c0, c1 = np.percentile(f[:, k - 2:k + 3].reshape(-1, f.shape[2]), [DW_REF_PCT, 100 - DW_REF_PCT], axis=0)
        if ref is None or float((c1 - c0).sum()) < ref[0]:
            ref = (float((c1 - c0).sum()), c0 - DW_REF_PAD, c1 + DW_REF_PAD)
    if ref is None:                  # 過門檻的牆全都正滑出畫面：沒有可信的參考色，不補
        return out
    _, c0, c1 = ref

    def score(side: str, i0: int) -> float:
        """離牆面 i0～i0＋22u 裡，哪一條 DW_BAND_W 寬的窄帶最像參考色：沿牆有幾成位置看得到。"""
        q = band(side, i0, i0 + 22)
        ok = ((q >= c0) & (q <= c1)).all(2)
        return max(float(ok[:, i:i + DW_BAND_W].any(1).mean()) for i in range(0, ok.shape[1] - DW_BAND_W + 1, 2))

    for side in RP.SIDES:
        if any(s["side"] == side for s in segs):
            continue
        v = score(side, 14)
        if v >= DW_BAND_MIN and v - max(score(side, 64), score(side, 86)) >= DW_BAND_EDGE:
            lo, hi = span(side)
            out.append({"side": side, "lo": round(lo, 1), "hi": round(hi, 1), "v": round(v, 3), "src": "color"})
    return out


# ---------- 愛心板（方形發光愛心板，2026-12-10） ----------
# 灰／紫色方框（約 90u 見方）裡一顆粉紅愛心、上方一道粉紅光柱；球經過會補血。xmas_santathese 全場只有這種（沒有浮空愛心），
# 書庫 lib_notrap／lib_sweep 也有（例 20261205-200702、20261205-215232 白心黑框版、20261208-220459）。ONNX 沒有這一類，
# 不重訓，改用樣板比對：assets/terrain/heart_panel_w750.npz（tools/build_heart_panel_template.py，來源
# tools/fixtures/heart_panel_1210/ 的 3 塊：紫框 iPhone 8 (422, 246)、灰框 16PM (210, 424)、BOSS 戰 2×2 上排 iPhone 8 (516, 738)）。
# 做法（座標和 find 一樣是寬 750 的像素；上下範圍＝那台 field 的 y 外擴 HPANEL_PAD，認不得裝置用 TOP／BOTTOM）：
#   1. 每隔一格取樣找「粉白」（R>=220、B>=165、G>=100）佔 HPANEL_BOX² 方框 >= HPANEL_SEED 的地方當候選，最多 HPANEL_SEEDS 個；
#   2. 候選附近先在 1/4 解析度粗找（±32u），再在 1/2 解析度細找（±4u），和 3 個樣板算 NCC（同 _match：三色一起去平均）；
#   3. 分數 >= HEART_PANEL_MIN、而且愛心中間（板子中心往上 15u～往下 5u、左右 15u）粉白比例 >= HEART_PANEL_CORE 才算。
# 門檻依據（2026-12-10，只讀硬碟截圖；.debug_captures/shots、tools/fixtures、ml_work/curated_pool、ml_work/dataset_v3/pool）：
# - 今晚 xmas_santathese 四台出手前截圖 60 張：沒被擋住的板子 0.81～1.00；被球、特效擋住一半的 0.60～0.79（認不到，已知漏網）。
# - 其他關卡 3976 個檔（像素去重 3562 張；聖夜之王 441、聖誕女王 442、書庫約 850、刷羈絆、訓練冒險…）：不是愛心板的最高分
#   0.726（聖夜之王的白光 iphone7 20261210-002427_001_after），其次 0.724（A01 標題畫面）、0.716（聖誕女王 main16pm
#   20261210-020156_001_after）；認到的 14 個檔 20 塊逐張看過，全是書庫 lib_notrap／lib_sweep 裡真的愛心板（0.84～0.97）。
# 取 0.80：比假的最高分多 0.074；誤報 0（見 tools/test_heart_panel.py）。愛心中間粉白比例：真的板子（分數 >=0.80）最低 0.94。
# 注意：門檻和樣板是看過這些圖才定的（同一批圖，不算獨立驗證）；沒拿來做樣板的書庫白心黑框版也認得到（0.84～0.86），算是一點外推證據。
# 成本：每張平均約 6～7 ms、p95 約 15 ms（2026-12-10 本機負載 ~9 時量；同負載下 find() 約 300 ms）。輸出 {x, y, r＝HEART_PANEL_R, v, kind="panel"}，find_universal 併進 hearts。
HEART_PANEL_FILE = os.path.join(HERE, "assets", "terrain", "heart_panel_w750.npz")
HEART_PANEL_MIN = 0.80
HEART_PANEL_CORE = 0.85
HEART_PANEL_R = 45.0             # 板子半寬（u，實量板寬 89～90u）。planner 算吃到是「球心離板子中心 <= BALL_R(40)＋r」＝85u，
                                 # 也就是球的圓碰到板子內切圓；方板四角離中心約 63u，斜向實際碰得到的距離更遠，所以 85u 偏保守
                                 # （寧可少算吃到）。和 ONNX 愛心 r＝框半寬、半高平均同一個定義。沒有錄影校準。
HPANEL_S = 80                    # 樣板邊長（全解析度 u；存檔是 2×2 平均後的 40×40）
HPANEL_BOX = 20                  # 候選的粉白方框（1/2 取樣的格數，＝40u）
HPANEL_SEED = 0.6
HPANEL_SEEDS = 12
HPANEL_RQ = 8                    # 粗找半徑（1/4 解析度格數，＝32u）
HPANEL_RH = 2                    # 細找半徑（1/2 解析度格數，＝4u）
HPANEL_PAD = 50.0
HPANEL_SAME = 30.0               # 兩個結果相距這麼近算同一塊（三個樣板在同一塊上的峰值差 4～12u；相鄰兩塊差約 94u）
_hpanel: Dict[str, Any] = {}
_hpanel_warned = False


def _pool2(x: Any) -> Any:
    """2×2 平均（float32）。"""
    import numpy as np
    h, w = x.shape[0] // 2 * 2, x.shape[1] // 2 * 2
    x = np.asarray(x[:h, :w], dtype="float32")
    return (x[0::2, 0::2] + x[1::2, 0::2] + x[0::2, 1::2] + x[1::2, 1::2]) * 0.25


def _pinkish(x: Any) -> Any:
    return (x[..., 0] >= 220) & (x[..., 2] >= 165) & (x[..., 1] >= 100)


def _hpanel_load() -> Dict[str, Any]:
    """兩種解析度的樣板一起做好才放進快取（做到一半失敗不留半套）；失敗印一行警告（整個行程只印一次）再丟例外，
    find_universal 那一回合當成沒有愛心板，下一回合會再試著載入。"""
    global _hpanel_warned
    import numpy as np
    with _lock:
        if not _hpanel:
            try:
                with np.load(HEART_PANEL_FILE) as z:
                    t = z["tpl"].astype("float32")
                built: Dict[str, Any] = {}
                for key, v in (("half", t), ("quarter", np.stack([_pool2(x) for x in t]))):
                    v0 = v - v.mean((1, 2, 3), keepdims=True)
                    built[key] = (v0.reshape(len(v), -1), np.sqrt((v0 ** 2).sum((1, 2, 3))), v.shape[1:3])
            except Exception as e:
                if not _hpanel_warned:
                    _hpanel_warned = True
                    print(f"⚠️ 愛心板樣板載入失敗，這次不認愛心板（{HEART_PANEL_FILE}：{type(e).__name__}: {e}）", file=sys.stderr)
                raise
            _hpanel.update(built)
    return _hpanel


def _ncc_local(win: Any, pack: Any) -> Any:
    """win：(高, 寬, 3)；pack：(去平均的樣板 (n, 長), 樣板範數 (n,), (樣板高, 寬))。回 (y, x, 第幾個樣板) 的相似度（左上角對齊）。
    算法同 _match：三色一起去平均；幾乎一片平的（每格變異 <= 100）算 0。"""
    import numpy as np
    t0, tn, (th, tw) = pack
    P = np.lib.stride_tricks.sliding_window_view(win, (th, tw, win.shape[2]))[:, :, 0]
    ny, nx = P.shape[:2]
    P = P.reshape(ny * nx, -1)
    Pm = P - P.mean(1, keepdims=True)
    var = (Pm * Pm).sum(1)
    sc = (Pm @ t0.T) / (np.sqrt(np.maximum(var, 1.0))[:, None] * tn[None])
    sc[var / P.shape[1] <= 100] = 0
    return sc.reshape(ny, nx, -1)


def _crop_pad(a: Any, x0: int, y0: int, w: int, h: int) -> Any:
    """裁 (x0, y0) 起 w×h；超出畫面的地方補 0。"""
    import numpy as np
    H, W = a.shape[:2]
    if x0 >= 0 and y0 >= 0 and x0 + w <= W and y0 + h <= H:
        return a[y0:y0 + h, x0:x0 + w]
    out = np.zeros((h, w, a.shape[2]), a.dtype)
    xa, ya, xb, yb = max(0, x0), max(0, y0), min(W, x0 + w), min(H, y0 + h)
    if xb > xa and yb > ya:
        out[ya - y0:yb - y0, xa - x0:xb - x0] = a[ya:yb, xa:xb]
    return out


def find_heart_panels(a: Any, field: Any = None) -> List[Dict[str, Any]]:
    """a：view.load 的圖（寬 750）。回愛心板 [{x, y, r, v, kind="panel"}]（像素，同 find）。field：那台的 field（沒給從圖高認）。
    被球、特效擋住一半的常認不到（寧可漏、不可錯）。做法和門檻見上面的說明。"""
    import numpy as np
    pk = _hpanel_load()
    h, w = int(a.shape[0]), int(a.shape[1])
    f = field if field is not None else field_of(h)
    lo, hi = (f[2] * h - HPANEL_PAD, f[3] * h + HPANEL_PAD) if f else (TOP * h, BOTTOM * h)
    y0, y1 = max(0, int(lo)) // 2 * 2, min(h, int(hi))
    B, S = HPANEL_BOX, HPANEL_S
    m = _pinkish(a[y0:y1:2, 0:w:2]).astype("int32")
    if m.shape[0] <= B or m.shape[1] <= B:
        return []
    ii = np.zeros((m.shape[0] + 1, m.shape[1] + 1), "int32")
    ii[1:, 1:] = m.cumsum(0).cumsum(1)
    d = (ii[B:, B:] - ii[:-B, B:] - ii[B:, :-B] + ii[:-B, :-B]) / float(B * B)
    out: List[Dict[str, Any]] = []
    for _ in range(HPANEL_SEEDS):
        yy, xx = divmod(int(d.argmax()), d.shape[1])
        if d[yy, xx] < HPANEL_SEED:
            break
        d[max(0, yy - B):yy + B + 1, max(0, xx - B):xx + B + 1] = -1
        fx, fy = (xx + B // 2) * 2, y0 + (yy + B // 2) * 2 + 4          # 粉白中心在板子中心上方約 4u
        m1 = S // 2 + 4 * HPANEL_RQ
        sq = _ncc_local(_pool2(_pool2(_crop_pad(a, fx - m1, fy - m1, 2 * m1, 2 * m1))), pk["quarter"])
        j = np.unravel_index(int(sq.argmax()), sq.shape)
        cx, cy = fx - m1 + int(j[1]) * 4 + S // 2, fy - m1 + int(j[0]) * 4 + S // 2
        m2 = S // 2 + 2 * HPANEL_RH
        sc = _ncc_local(_pool2(_crop_pad(a, cx - m2, cy - m2, 2 * m2, 2 * m2)), pk["half"])
        k = np.unravel_index(int(sc.argmax()), sc.shape)
        v = float(sc[k])
        if v < HEART_PANEL_MIN:
            continue
        px, py = cx - m2 + int(k[1]) * 2 + S // 2, cy - m2 + int(k[0]) * 2 + S // 2
        core = a[max(0, py - 15):max(0, py + 5), max(0, px - 15):max(0, px + 15)]
        if not core.size or float(_pinkish(core).mean()) < HEART_PANEL_CORE:
            continue
        hit = {"x": float(px), "y": float(py), "r": HEART_PANEL_R, "v": round(v, 3), "kind": "panel"}
        same = [i for i, o in enumerate(out) if math.dist((o["x"], o["y"]), (px, py)) <= HPANEL_SAME]
        if not same:
            out.append(hit)
        elif v > out[same[0]]["v"]:
            out[same[0]] = hit
    return out


def _with_panels(out: Dict[str, Any], panels: List[Dict[str, Any]]) -> Dict[str, Any]:
    """把愛心板併進 hearts：中心落在某塊愛心板 HEART_PANEL_R 以內的 ONNX 愛心是同一塊板子，拿掉（只留 kind="panel" 那筆）。"""
    if panels:
        keep = [h for h in out.get("hearts", ()) if not any(math.dist((h["x"], h["y"]), (p["x"], p["y"])) <= HEART_PANEL_R
                                                          for p in panels)]
        out["hearts"] = keep + list(panels)
    return out


def find_universal(a: Any, stage: str = "", det: Any = None, balls: Any = None, field: Any = None) -> Dict[str, Any]:
    """complete(find(a), stage) ＋ ONNX 偵測到的通用地形。座標和 find 一樣是寬 750 的像素（＝planner 的 u）。
    - holes／blocks：沒認出固定盤面時，補上 ONNX 的 warp（>=ONNX_WARP_MIN）／block（>=ONNX_BLOCK_MIN）；離已有的洞／方塊
      或任何弱點板（亮或灰）、愛心板 ONNX_DEDUP 以內的不加。新加的每筆 {x, y, v＝信心, src="onnx"}。認出固定盤面時不加（見上）。
      balls（這一回合我方的球，遊戲座標 0～1，{第幾顆: (x, y, …)} 或串列）：離任一球心 < WARP_BALL_D 而且信心 < WARP_BALL_CONF 的
      ONNX warp 是球身上的特效，不加。沒給 balls（None）行為和以前一樣。
    - gravities：[{x, y, r, v}]，r＝框半寬、半高平均（u），r > GRAVITY_MAX_R 的丟掉（招式特效）；weakpoints：[{x, y, v}]（信心 >= ONNX_WEAKPOINT_MIN，而且中心落在某個
      boss／enemy 框（信心 >= WP_HOST_MIN）外擴 WP_HOST_PAD 以內；門檻依模型 ONNX_WEAKPOINT_MIN_BY_MODEL）；
      move_panels：[{x, y, hw, hh, v}]（hw、hh 半寬半高，u）。
    - board_v2 新類別：shields：[{x, y, hw, hh, v}]（>= ONNX_SHIELD_MIN；反射球的障礙物）；hearts：[{x, y, r, v}]（>= ONNX_HEART_MIN）；
      damage_walls：[{side, lo, hi, v}]（>= ONNX_DAMAGE_WALL_MIN，wall_segments；v3 起可靠）；有任何一面時再用 complete_walls 補漏掉的牆
      （那幾段多 src="color"）、補滿被遮的缺口；一面都沒有就是空的。
      field：那台的 field（傷害壁對牆用；沒給就從圖高認 field_of）。v1 模型沒有這些類別，一律是空的。
    - mines：[{x, y, r, v}]（>= ONNX_MINE_MIN，r＝框半寬、半高平均；v1／v2 的 mine 是不可靠類別，平常是空的；不看 balls）。
    det：同一張圖的 view.detect_board(a, conf) 結果（沒給就自己用 ONNX_CONF 呼叫）。conf 每一類都要 <= ONNX_CONF
    （例如 smart.DET_CONF＝ONNX_CONF 加上 targets 要的 boss 門檻）：這裡每一類都會用自己的門檻事後篩選，結果和單獨呼叫一樣。
    - 愛心板（find_heart_panels，不靠 ONNX）：{x, y, r, v, kind="panel"} 一律併進 hearts（每一條回傳路徑都有，含 MS_USE_ONNX=0、
      ONNX 失敗）；中心落在愛心板 HEART_PANEL_R 以內的 ONNX 愛心是同一塊板子，拿掉。愛心板偵測出錯就當沒有。
    MS_USE_ONNX=0、ONNX 不能用或任何失敗：回傳統結果加上空的新鍵（hearts 只有愛心板），不丟例外。"""
    land: Dict[str, Any] = complete(find(a), stage)
    out: Dict[str, Any] = dict(land, **{k: [] for k in NEW_KEYS})
    try:
        hpanels = find_heart_panels(a, field)
    except Exception:
        hpanels = []
    if not _onnx_on():
        return _with_panels(out, hpanels)
    try:
        if det is None:
            from ms.battle import view as V
            det = V.detect_board(a, dict(ONNX_CONF))
        if not getattr(det, "ok", False):
            return _with_panels(out, hpanels)
        h, w = float(a.shape[0]), float(a.shape[1])
        got = lambda cls, mn: [b for b in (det.by_class.get(cls) or []) if float(b["conf"]) >= mn]
        xy = lambda b: (float(b["x"]) * w, float(b["y"]) * h)
        add: Dict[str, List[Dict[str, Any]]] = {}
        if "board" not in land:
            # 愛心板上也不加：board_v3 把 16PM 灰框愛心板認成 warp（0.55，heart_panel_1210/p_main16pm_grey (212, 428)）
            panels = [(p["x"], p["y"]) for p in land.get("panels", ())] + [(p["x"], p["y"]) for p in hpanels]
            mine = _ball_px(balls, w, h) if balls is not None else []
            for key, cls, mn in (("holes", "warp", ONNX_WARP_MIN), ("blocks", "block", ONNX_BLOCK_MIN)):
                have = [(o["x"], o["y"]) for o in land.get(key, ())] + panels
                new: List[Dict[str, Any]] = []
                for b in got(cls, mn):
                    p = xy(b)
                    if any(math.dist(p, q) <= ONNX_DEDUP for q in have):
                        continue
                    if cls == "warp" and float(b["conf"]) < WARP_BALL_CONF and any(math.dist(p, q) < WARP_BALL_D for q in mine):
                        continue                  # 我方球身上的紫色特效，不是傳送洞（不加進 have）
                    have.append(p)
                    new.append({"x": round(p[0], 1), "y": round(p[1], 1), "v": round(float(b["conf"]), 3), "src": "onnx"})
                add[key] = list(land.get(key, ())) + new
        grav = [g for g in ({"x": round(xy(b)[0], 1), "y": round(xy(b)[1], 1),
                             "r": round((float(b["w"]) * w + float(b["h"]) * h) / 4, 1), "v": round(float(b["conf"]), 3)}
                            for b in got("gravity", ONNX_GRAVITY_MIN))
                if g["r"] <= GRAVITY_MAX_R]          # 罩住大半個戰場的是招式特效，不是重力護罩（見 GRAVITY_MAX_R）
        hosts = [(float(o["x0"]) * w - WP_HOST_PAD, float(o["y0"]) * h - WP_HOST_PAD,
                  float(o["x1"]) * w + WP_HOST_PAD, float(o["y1"]) * h + WP_HOST_PAD)
                 for o in got("boss", WP_HOST_MIN) + got("enemy", WP_HOST_MIN)]
        on_host = lambda p: any(x0 <= p[0] <= x1 and y0 <= p[1] <= y1 for x0, y0, x1, y1 in hosts)
        wp_min = ONNX_WEAKPOINT_MIN_BY_MODEL.get(getattr(det, "model", "") or "", ONNX_WEAKPOINT_MIN)
        wps = [{"x": round(xy(b)[0], 1), "y": round(xy(b)[1], 1), "v": round(float(b["conf"]), 3)}
               for b in got("weakpoint", wp_min) if on_host(xy(b))]
        rect = lambda b: {"x": round(xy(b)[0], 1), "y": round(xy(b)[1], 1), "hw": round(float(b["w"]) * w / 2, 1),
                          "hh": round(float(b["h"]) * h / 2, 1), "v": round(float(b["conf"]), 3)}
        mps = [rect(b) for b in got("move_panel", ONNX_MOVE_PANEL_MIN)]
        shs = [rect(b) for b in got("shield", ONNX_SHIELD_MIN)]
        hts = [{"x": round(xy(b)[0], 1), "y": round(xy(b)[1], 1),
                "r": round((float(b["w"]) * w + float(b["h"]) * h) / 4, 1), "v": round(float(b["conf"]), 3)}
               for b in got("heart", ONNX_HEART_MIN)]
        fld = field if field is not None else field_of(int(h))
        dws = wall_segments(got("damage_wall", ONNX_DAMAGE_WALL_MIN), w, h, fld)
        try:
            dws = complete_walls(a, dws, fld)
        except Exception:            # 補不了就照 ONNX 的，不能連其他地形一起丟
            pass
        mns = [{"x": round(xy(b)[0], 1), "y": round(xy(b)[1], 1),
                "r": round((float(b["w"]) * w + float(b["h"]) * h) / 4, 1), "v": round(float(b["conf"]), 3)}
               for b in got("mine", ONNX_MINE_MIN)]
    except Exception:
        return _with_panels(out, hpanels)
    out.update(add, gravities=grav, weakpoints=wps, move_panels=mps, shields=shs, hearts=hts, damage_walls=dws, mines=mns)
    return _with_panels(out, hpanels)
