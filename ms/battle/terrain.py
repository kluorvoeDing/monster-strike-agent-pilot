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
    輸出順序照每面牆第一次出現的順序（同一面牆內照 lo 由小到大）。"""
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
    merged: List[Dict[str, Any]] = []
    for side in dict.fromkeys(s["side"] for s in out):          # 每面牆第一次出現的順序
        for s in sorted((s for s in out if s["side"] == side), key=lambda s: (s["lo"], s["hi"])):
            last = merged[-1] if merged and merged[-1]["side"] == side else None
            if last and s["lo"] <= last["hi"] + DW_MERGE_U:
                last["hi"], last["v"] = max(last["hi"], s["hi"]), max(last["v"], s["v"])
            else:
                merged.append(dict(s))
    return merged


def find_universal(a: Any, stage: str = "", det: Any = None, balls: Any = None, field: Any = None) -> Dict[str, Any]:
    """complete(find(a), stage) ＋ ONNX 偵測到的通用地形。座標和 find 一樣是寬 750 的像素（＝planner 的 u）。
    - holes／blocks：沒認出固定盤面時，補上 ONNX 的 warp（>=ONNX_WARP_MIN）／block（>=ONNX_BLOCK_MIN）；離已有的洞／方塊
      或任何弱點板（亮或灰）ONNX_DEDUP 以內的不加。新加的每筆 {x, y, v＝信心, src="onnx"}。認出固定盤面時不加（見上）。
      balls（這一回合我方的球，遊戲座標 0～1，{第幾顆: (x, y, …)} 或串列）：離任一球心 < WARP_BALL_D 而且信心 < WARP_BALL_CONF 的
      ONNX warp 是球身上的特效，不加。沒給 balls（None）行為和以前一樣。
    - gravities：[{x, y, r, v}]，r＝框半寬、半高平均（u），r > GRAVITY_MAX_R 的丟掉（招式特效）；weakpoints：[{x, y, v}]（信心 >= ONNX_WEAKPOINT_MIN，而且中心落在某個
      boss／enemy 框（信心 >= WP_HOST_MIN）外擴 WP_HOST_PAD 以內；門檻依模型 ONNX_WEAKPOINT_MIN_BY_MODEL）；
      move_panels：[{x, y, hw, hh, v}]（hw、hh 半寬半高，u）。
    - board_v2 新類別：shields：[{x, y, hw, hh, v}]（>= ONNX_SHIELD_MIN；反射球的障礙物）；hearts：[{x, y, r, v}]（>= ONNX_HEART_MIN）；
      damage_walls：[{side, lo, hi, v}]（>= ONNX_DAMAGE_WALL_MIN，wall_segments；damage_wall 是不可靠類別，平常是空的）。
      field：那台的 field（傷害壁對牆用；沒給就從圖高認 field_of）。v1 模型沒有這些類別，一律是空的。
    - mines：[{x, y, r, v}]（>= ONNX_MINE_MIN，r＝框半寬、半高平均；v1／v2 的 mine 是不可靠類別，平常是空的；不看 balls）。
    det：同一張圖的 view.detect_board(a, conf) 結果（沒給就自己用 ONNX_CONF 呼叫）。conf 每一類都要 <= ONNX_CONF
    （例如 smart.DET_CONF＝ONNX_CONF 加上 targets 要的 boss 門檻）：這裡每一類都會用自己的門檻事後篩選，結果和單獨呼叫一樣。
    MS_USE_ONNX=0、ONNX 不能用或任何失敗：回傳統結果加上空的新鍵，不丟例外。"""
    land: Dict[str, Any] = complete(find(a), stage)
    out: Dict[str, Any] = dict(land, **{k: [] for k in NEW_KEYS})
    if not _onnx_on():
        return out
    try:
        if det is None:
            from ms.battle import view as V
            det = V.detect_board(a, dict(ONNX_CONF))
        if not getattr(det, "ok", False):
            return out
        h, w = float(a.shape[0]), float(a.shape[1])
        got = lambda cls, mn: [b for b in (det.by_class.get(cls) or []) if float(b["conf"]) >= mn]
        xy = lambda b: (float(b["x"]) * w, float(b["y"]) * h)
        add: Dict[str, List[Dict[str, Any]]] = {}
        if "board" not in land:
            panels = [(p["x"], p["y"]) for p in land.get("panels", ())]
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
        dws = wall_segments(got("damage_wall", ONNX_DAMAGE_WALL_MIN), w, h, field if field is not None else field_of(int(h)))
        mns = [{"x": round(xy(b)[0], 1), "y": round(xy(b)[1], 1),
                "r": round((float(b["w"]) * w + float(b["h"]) * h) / 4, 1), "v": round(float(b["conf"]), 3)}
               for b in got("mine", ONNX_MINE_MIN)]
    except Exception:
        return out
    out.update(add, gravities=grav, weakpoints=wps, move_panels=mps, shields=shs, hearts=hts, damage_walls=dws, mines=mns)
    return out
