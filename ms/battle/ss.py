"""
全自動 Strike Shot（SS）：所有戰鬥腳本共用（2026-12-11 從 loop.py 抽出；OK 判斷之後改過兩次，見下）。

單人主迴圈（loop._play_stage，訓練冒險／活動冒險／書庫）、連線（farm_coop._play_round）、刷羈絆（farm_bond.shoot）
都在拉弓之前呼叫 auto()（同一回合重拉、這顆已點過 SS 時改呼叫端先用 repeat() 擋掉，不再點）：
  - enabled（關卡的 ss；刷羈絆、訓練冒險沒有關卡檔，預設開）
  - 而且是 BOSS 戰（ss_boss）、這一發不是收圖（kind＝collect）、不是友情試打（friend.phase＝trial）
  - 而且這台量過 SS 位置（dev.ss()；沒量過回 None 就不放）
  - 而且這一格（slot＝戰鬥隊伍列第幾張卡，1～4）的 OK 亮了（lit）：「像 OK」的字（ok_like）落在 ok_y 上下各放寬 OK_PAD_Y 的範圍、
    x 離該格 < x_tol（預設 0.10）；或是截圖上這一格左上角的「OK」圖形比對（ok_pixel）≥ OK_PIX_MIN
才點那張卡（dev.tap 寫日誌；不准直接 dev.m.sh），等 0.3 秒，回傳 True。想放卻沒找到亮的格：寫一行日誌（列出 SS 列讀到的字）。
OK 判斷（2026-12-11 晚改）：越獄機上亮著的 OK 右邊常疊著回合數紅圈（12、8、5），OCR 讀成「OK3」「OKE」「OK！」「OK®」，
舊的「正好等於 OK」全部漏掉、iPhone 7／8 整場沒放過 SS（.debug_captures/bond/iphone8/1211-051410_coop_no_target）。
現在：NFKC、去掉非文字字元、轉大寫後「OK 開頭、總長 ≤4」（OK＋最多 2 個字的紅圈數字）就算。
圖形比對（2026-12-11 09:2x 實測後加）：紅圈壓在 K 上時 OCR 還會讀成「ONO」「O1」「ON®」「ON2」，或只讀到紅圈數字「8」、甚至什麼都沒讀到，
放寬文字規則一定會碰到只有倒數紅圈（12、10、1）的卡。所以另外看截圖：這一格左上角（ss.x 往左 0.06～往右 0.08、ok_y 往上 0.03～往下 0.02）
縮放成遊戲寬 750 後取綠色通道（白字、黃字的 G 高，紅底的 G 低），和兩張「OK」樣板（白字 OK、黃字 OK，真實畫面對齊平均）做正規化相關，
最高分 ≥ OK_PIX_MIN 就算亮。只有倒數紅圈的卡最高 0.57、亮的 OK 最低 0.69（tools/fixtures 與 .debug_captures 6312 張、25248 格，
見 docs/BATTLE_SPEC.md）。沒有截圖（dev.last_png 空）就只看文字，和以前一樣。
半自動（使用者這一發勾了 SS）只看 OK 亮不亮，判斷留在 loop.py，點擊共用 lit_tap()。
這個模組不可 import ms.battle.loop（loop import 這裡；loop.ss_boss 是這裡的同一個函式）。
"""
import re
import time
import unicodedata
from typing import Any, Dict, List, Optional

from ms.screens import common as S


def ss_boss(items: List[Dict[str, Any]], pick: Any) -> bool:
    """全自動 SS 的「BOSS 戰」判定：畫面文字有 BOSS，或這一發是智慧戰術（kind＝smart）而且它看的盤面 targets 裡有 boss=True
    （含沒有樣板、用 ONNX 找到的書庫／活動 BOSS）。smart 回的 boss 欄位是「預計碰 BOSS 幾次」，不是有沒有 BOSS，所以不看它；
    smart 沒路線退回最近隊友時 route 不是 smart 的結果，也不看。"""
    if any("BOSS" in S.norm(i["text"]).upper() for i in items):
        return True
    route = pick.get("route") if isinstance(pick, dict) and pick.get("kind") == "smart" else None
    return isinstance(route, dict) and any(isinstance(t, dict) and t.get("boss") is True for t in route.get("targets") or ())


def want(items: List[Dict[str, Any]], pick: Any, enabled: Any) -> bool:
    """全自動這一發要不要試著放 SS（還沒看裝置、OK 燈）：開關開著、BOSS 戰、不是收圖、不是友情試打。
    友情試打那一發不放：要量的是友情本身的傷害。pick 是 None（沒選到目標）時只看前兩項（呼叫端本來就不會拉弓）。"""
    p = pick if isinstance(pick, dict) else {}
    return bool(enabled) and ss_boss(items, pick) and p.get("kind") != "collect" \
        and (p.get("friend") or {}).get("phase") != "trial"


def repeat(again: Any, ss_slot: Optional[int], slot: Optional[int]) -> bool:
    """同一回合重拉（again：上一發也是這一顆，中間沒確定輪到別顆）而且這一顆這一回合已經點過 SS（ss_slot＝點過 SS 的那顆）：
    不再點（OK 可能還亮著，再點一次可能把已經啟動的 SS 取消；遊戲行為沒實機驗證過，保守不點）。
    呼叫端的 ss_slot：放了 SS 就記這一顆；不是重拉（新的回合）就清掉。邊界和各自的重拉判斷相同（確定輪到別顆時清 fired／shot_slot）。"""
    return bool(again) and ss_slot is not None and ss_slot == slot


OK_PAD_Y = 0.008      # ok_y 上下各放寬（devices.py 的 ok_y 不動）：12/11 iPhone 8 第 1 格 OK 的 y 0.7939～0.7949，只比下緣 0.793 高 0.001～0.002
OK_MAX_LEN = 4        # 「OK」＋紅圈數字最多 2 個字（12）；更長的不算


def ok_like(text: Any) -> bool:
    """這段字是不是亮著的 SS「OK」（含紅圈數字疊上去的讀法：OK3、OKE、OK！、OK®、OK12）。"""
    t = re.sub(r"\W", "", unicodedata.normalize("NFKC", str(text or ""))).upper()
    return t.startswith("OK") and len(t) <= OK_MAX_LEN


def ok_band(ss: Dict[str, Any]) -> tuple:
    """OK 的 y 範圍（ok_y 上下各放寬 OK_PAD_Y）。"""
    return ss["ok_y"][0] - OK_PAD_Y, ss["ok_y"][1] + OK_PAD_Y


def _lit_ocr(items: List[Dict[str, Any]], ss: Dict[str, Any], slot: int) -> bool:
    y0, y1 = ok_band(ss)
    x, tol = ss["x"][slot - 1], ss.get("x_tol", 0.10)
    return any(ok_like(i["text"]) and y0 <= i["y"] <= y1 and abs(i["x"] - x) < tol for i in items)


# ---- 圖形比對（2026-12-11）：卡片左上角的「OK」------------------------------------------------------------------------------
# 樣板：遊戲寬 750 時的綠色通道（0＝最暗～9＝最亮）。白字 OK：15 格 OK＋紅圈對齊後平均
# （12/11 實測 gauge 圖 iPhone 7／8、iPad 9 格，coop/*_ss_ready、coop/iphone8_battle_ss_badge 6 格）；
# 黃字 OK（星形底）：coop/iphone8_battle_ss_ready、coop/ipad_battle_ss_ready 的第 1、4 格。K 右上角常被紅圈蓋住，樣板裡就是糊的。
OK_GLYPH_WHITE = (
    "4567876432222222222222222222222222234652",
    "4567865322333322222222222212222222224652",
    "4678754345667665421112221123454322224652",
    "4677655567888887653111211125776422223653",
    "5676556788998998875311111136887522224664",
    "5776678898877788987531111136898521235764",
    "5766688987654567898752111137898522257775",
    "6766789875321235789863111137998533478886",
    "6667899863100113689974211137998645688887",
    "6667898741000012479986311137998767888766",
    "6667898631001111368987311137999888998644",
    "6567898521011111368987411137999999997533",
    "6568887521000011258987421137999999998532",
    "6568887521000001258998421137999999998642",
    "6568887521000001258998421137999999999863",
    "6568887521000001268997411137999877899874",
    "6667888531000001368987411137998754689986",
    "6667888641000011478986311137998632478987",
    "6767888752110013589985211137898521257898",
    "6766788864221125789874101137998521135899",
    "6776688876543357899862001137998521113789",
    "6776578888766678998741001137998521112578",
    "6776556788888889887420001136898521101368",
    "6777544678888888764200000136887521001146",
    "5787643455667766532000000024555311000123",
)
OK_GLYPH_YELLOW = (
    "67887777643233443333322222222222222222233334443333",
    "67888777643234443222222222222222222222222233444323",
    "66888877654455443332222222222222222222222222344433",
    "67888777665665544443322222222222334332222222245555",
    "77887777776665556655432222222223444443122222345556",
    "77877777777666677777654211222223566653122224566666",
    "88877778877667778888876421122124677763112246777765",
    "88876788776777777888887642112124688863112367887644",
    "88877788767665555667888763111124688863113578886432",
    "88877887766655433346788875211124788873235788875312",
    "88788887666544321124678876311124788873357888753112",
    "77778887666543211113467886421124688875578887531111",
    "77777876665443201112457887521124688886788876311011",
    "76677876665442101112357887631124788888888764210011",
    "66667876655442111112356887631124688888888764211111",
    "66667876655432111112346887642124688888888864321111",
    "66667876655432111112346887641124688888888876421111",
    "76677876655432111112356887631124788888888887532111",
    "76677876655442111112356887631124788887677887643111",
    "77677876665442111112357887531124788875446788754211",
    "77777876665543211113467887521124788873225788875321",
    "87777887665544211123578886420124688873113678886432",
    "88777887666554321234678876311124688863112478887543",
    "88777888766655443456788875211124688863111357888654",
    "88877888766766666678888753101124688863111236788765",
    "99987788876677777788887641001124688863111124688876",
    "89987778876667788888876420011123677763111113577776",
    "89998667777655667776653100011113566552111111345666",
    "88998766777655455554321000011112344432001111123444",
    "78998766655654443332110000100011222221000111113333",
    "77898876543454322211000000000011100000000011122322",
)
OK_PIX_W = 750                       # 比對前把截圖縮放成遊戲寬 750（iPhone 7／8 原圖 750、gauge 小圖 375、iPad 遊戲區 474、主手機 552）
OK_PIX_WIN = (0.06, 0.08, 0.03, 0.02)   # 找 OK 的範圍：ss.x 往左、往右；ok_y 上緣往上、下緣往下（遊戲座標；輪到的卡會浮起來）
OK_PIX_MIN = 0.63                    # 最高相關 ≥ 這個才算亮：沒亮最高 0.561、亮的 OK 最低 0.690（存 JPG／縮成 375 後 0.583／0.686；docs/BATTLE_SPEC.md）
_GLYPHS: list = []


def _glyphs() -> list:
    if not _GLYPHS:
        import numpy as np
        for rows in (OK_GLYPH_WHITE, OK_GLYPH_YELLOW):
            t = np.array([[int(c) for c in r] for r in rows], dtype=np.float32)
            t -= t.mean()
            _GLYPHS.append(t / float(np.sqrt((t * t).sum())))
    return _GLYPHS


def ok_pixel(png: Any, rect: Any, ss: Dict[str, Any], slot: int) -> Optional[float]:
    """截圖 png（rect＝遊戲範圍）第 slot 格左上角和「OK」樣板的最高正規化相關（-1～1）；沒有圖、讀不到圖回 None（只看文字）。"""
    if not png or not rect:
        return None
    try:
        import numpy as np
        from numpy.lib.stride_tricks import sliding_window_view
        from PIL import Image
        im = Image.open(png).convert("RGB")
        W, H = im.size
        x0, y0, x1, y1 = rect
        gw, gh = (x1 - x0) * W, (y1 - y0) * H
        gx, k = ss["x"][slot - 1], OK_PIX_W / gw
        dl, dr, du, dd = OK_PIX_WIN
        box = tuple(int(round(v)) for v in (x0 * W + (gx - dl) * gw, y0 * H + (ss["ok_y"][0] - du) * gh,
                                             x0 * W + (gx + dr) * gw, y0 * H + (ss["ok_y"][1] + dd) * gh))
        c = im.crop(box)
        c = c.resize((max(1, round(c.size[0] * k)), max(1, round(c.size[1] * k))), Image.BILINEAR)
        g = np.asarray(c, dtype=np.float32)[..., 1]
        best = -1.0
        for t in _glyphs():
            if g.shape[0] < t.shape[0] or g.shape[1] < t.shape[1]:
                continue
            w = sliding_window_view(g, t.shape)
            wz = w - w.mean(axis=(2, 3), keepdims=True)
            r = (wz * t).sum(axis=(2, 3)) / (np.sqrt((wz * wz).sum(axis=(2, 3))) + 1e-6)
            best = max(best, float(r.max()))
        return best
    except Exception:
        return None


def _shot(dev: Any) -> tuple:
    """dev 最後一張截圖（items 就是從這張讀的）和遊戲範圍；替身沒有就回空。"""
    return getattr(dev, "last_png", "") or "", getattr(dev, "rect", None)


def _lit_how(items: List[Dict[str, Any]], ss: Dict[str, Any], slot: int, png: Any = "", rect: Any = None) -> tuple:
    """(亮了沒, 圖形比對分數或 None)。文字認得出 OK 就不看圖（分數 None）。"""
    if _lit_ocr(items, ss, slot):
        return True, None
    pix = ok_pixel(png, rect, ss, slot)
    return pix is not None and pix >= OK_PIX_MIN, pix


def lit(items: List[Dict[str, Any]], ss: Dict[str, Any], slot: int, png: Any = "", rect: Any = None) -> bool:
    """第 slot 格的 OK 亮了沒：像 OK 的字落在 ok_band、x 離 ss.x[slot-1] < x_tol；或（給了截圖 png＋rect）圖形比對 ≥ OK_PIX_MIN。
    對話框 OK（x≈0.50）靠 x_tol 擋（tools/test_ss_all：各裝置 x 0.50 離每一格都 ≥ x_tol）；圖形只看這一格左上角。"""
    return _lit_how(items, ss, slot, png, rect)[0]


def _tap(dev: Any, ss: Dict[str, Any], slot: int, pix: Optional[float] = None) -> None:
    """pix：文字沒認出、靠圖形比對才算亮時的分數（寫進點擊日誌）。"""
    how = "" if pix is None else f"；文字沒認出，OK 圖形比對 {pix:.2f}"
    dev.tap(ss["x"][slot - 1], ss["tap_y"], f"SS：第 {slot} 顆（BOSS 戰，OK 亮了{how}）")
    time.sleep(0.3)


def lit_tap(dev: Any, items: List[Dict[str, Any]], slot: int) -> bool:
    """這台量過 SS 位置、第 slot 張卡的 OK 亮了：點那張卡、等 0.3 秒，回 True；否則什麼都不做回 False。"""
    ss = dev.ss()
    if ss:
        ok, pix = _lit_how(items, ss, slot, *_shot(dev))
        if ok:
            _tap(dev, ss, slot, pix)
            return True
    return False


def unlit_why(items: List[Dict[str, Any]], ss: Optional[Dict[str, Any]], slot: int, pix: Optional[float] = None) -> str:
    """想放 SS 卻沒找到亮的格：日誌那一行（SS 列 y 範圍內像 OK 的字、這一格範圍內的所有字，各附 x,y；有比對圖形就附分數）。"""
    if not ss:
        return f"SS：第 {slot} 顆想放，但這台沒量過 SS 位置，不放"
    y0, y1 = ok_band(ss)
    x, tol = ss["x"][slot - 1], ss.get("x_tol", 0.10)
    row = [i for i in items if y0 <= i["y"] <= y1]
    fmt = lambda its: "、".join(f"「{i['text']}」({i['x']:.3f},{i['y']:.3f})" for i in its[:8]) or "沒有"
    oks = [i for i in row if ok_like(i["text"]) or re.search(r"[OK0]", str(i["text"]).upper())]
    mine = [i for i in row if abs(i["x"] - x) < tol]
    return (f"SS：第 {slot} 顆想放但 OK 沒亮（y {y0:.3f}～{y1:.3f}、x {x:.3f}±{tol}）；SS 列像 OK 的字：{fmt(oks)}；"
            f"這一格的字：{fmt(mine)}" + ("" if pix is None else f"；OK 圖形比對 {pix:.2f}（門檻 {OK_PIX_MIN}）"))


def auto(dev: Any, items: List[Dict[str, Any]], pick: Any, slot: Optional[int], enabled: Any, log: Any = None) -> bool:
    """全自動 SS（拉弓之前呼叫）：want() 成立才看裝置和 OK 燈（lit）。回傳這一發有沒有放 SS（寫進 shots.jsonl 的 ss）。
    slot：戰鬥隊伍列第幾張卡（1～4，輪到的那顆）；不是 1～4 就不放。
    log：想放卻沒找到亮的格時寫一行（unlit_why；None 就不寫）；點擊由 dev.tap 寫日誌。dev.ss() 只呼叫一次。
    圖形比對用 dev.last_png（items 就是從這張讀的）＋dev.rect；沒有就只看文字。"""
    if not want(items, pick, enabled):
        return False
    if type(slot) is not int or not 1 <= slot <= 4:
        return False
    ss = dev.ss()
    ok, pix = _lit_how(items, ss, slot, *_shot(dev)) if ss else (False, None)
    if ok:
        _tap(dev, ss, slot, pix)
        return True
    if log:
        log(f"[{getattr(dev, 'name', '?')}] {unlit_why(items, ss, slot, pix)}")
    return False
