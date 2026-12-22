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
BOSS 戰判定（2026-12-22 改）：「BOSS」字常被 OCR 讀成亂字（12/22 iPad 第 9 發讀成「一$6033」，SS 亮著卻沒放），所以文字沒讀到時
再看上方大血條的條種（boss_hp.label，讀像素）：BOSS 條 → 是；ENEMY 條（中頭目波）→ 不是，smart 的盤面說有 boss 也不算
（12/11 iPad 真的在中頭目波放掉過）；看了圖卻沒有大血條或被蓋住 → 也不是（smart 的盤面會把中頭目當 BOSS；重播裡只靠它認成
BOSS 的 2 張都不是 BOSS 波）。只有沒截圖、或這台沒驗證過血條時才照舊看 smart 的盤面。每張圖都重新看，不沿用上一張或同一波的結果
（BATTLE 數字會讀錯，見 eyes.wave_step：主手機開場的 1 讀成過 7）。OK 亮了但不是 BOSS 戰：寫一行日誌，同一輪同一格只寫一次。
半自動（使用者這一發勾了 SS）只看 OK 亮不亮，判斷留在 loop.py，點擊共用 lit_tap()。
這個模組不可 import ms.battle.loop（loop import 這裡；loop.ss_boss 是這裡的同一個函式）。

隊伍列 hud（ms/battle/hud.py，2026-12-13）＋三段設定（ms/battle/ss_mode.py；off／stage1／stage2）：
  - hud 說這一格是 armed（「GO!」，SS 已啟動）：全自動、半自動都絕不點（再點會把 SS 取消）。
  - stage1：hud 說 ok1 或 ok2、舊規則（文字／圖形）也說亮 → 放；舊規則說沒亮時要 hud 連續兩張都是 ok1／ok2 才放；
    hud 說 none → 不放；hud 看不清楚（None）或關掉（MS_USE_HUD_ONNX=0）→ 照上面舊規則（文字／圖形）。
  - stage2：只在 hud 連續兩張（不同截圖、相隔 STAGE2_GAP_S～STAGE2_MAX_GAP_S、同一回合）這一格都是 ok2 才放；
    兩張之間 ok1／ok2 互換、或 FLASH_TAINT_S 內有一張多格同時 ok1→ok2（黃色全畫面閃光會讓白字 OK 被看成 ok2）這一張不放；
    hud 看不清楚或關掉 → 不放（舊規則分不出段數），寫原因。
    剛看到 ok2、還沒第二張確認時，呼叫端用 hold() 多看一張再拉（同一格同一輪最多 STAGE2_HOLD_S 秒，過了就這一發不放 SS 照常拉）。
    單人 loop（2026-12-15）：hold 的「多看一張」要再算一次路線，兩張一定隔超過 STAGE2_MAX_GAP_S，iPhone 8 幾乎確認不到。
    所以單人 loop 在算路線之前先呼叫 confirm()：同一格同一輪只做一次、最多多拍 CONFIRM_MAX 張（越獄機 glance，不動 last_png），
    確認了 auto 才放；確認不了這一發照常拉、不放 SS（hold 也不再擋）。連線、刷羈絆還是只有 hold。
    閃光：多格同時 ok1→ok2 的那一張起 FLASH_TAINT_S 內不算；那幾格之後每一張都還是 ok2 就一路延長（最多到閃光後 FLASH_CHAIN_S）；
    配對的前後兩張都要在閃光期間之外。
  - 「連續兩張」的紀錄每一場開打時清掉（reset，loop／farm_coop／farm_bond 建 Eyes 時呼叫）。
  - hud 說輪到的是別格（active_slot 不是這一格）：這一格的 hud SS 判斷不採用（當成看不清楚），armed 照樣擋。
  連續兩張的紀錄由 eyes.see 每張戰鬥畫面呼叫 note() 記（截圖時間、eyes.turn_id）；auto() 用 dev.last_png 找到同一張。
"""
import os
import re
import shutil
import threading
import time
import unicodedata
from typing import Any, Dict, List, Optional, Tuple

from ms.battle import hud as HUD
from ms.battle import ss_mode as SSMODE
from ms.screens import common as S


def _ocr_boss(items: List[Dict[str, Any]]) -> bool:
    return any("BOSS" in S.norm(i["text"]).upper() for i in items)


def ss_boss(items: List[Dict[str, Any]], pick: Any, bar: Optional[str] = None) -> bool:
    """全自動 SS 的「BOSS 戰」判定，依序：
    1. 畫面文字有 BOSS → 是。
    2. bar（boss_bar 看上方大血條的結果）："BOSS" → 是；"ENEMY"（中頭目波）、"none"（看了圖，沒有大血條或被蓋住）→ 不是，後面不看。
    3. bar 是 None（沒看：沒有截圖、這台沒驗證過）→ 這一發是智慧戰術（kind＝smart）而且它看的盤面 targets 裡有 boss=True（含沒有樣板、用 ONNX 找到的
       書庫／活動 BOSS；ONNX 分不出 BOSS 和中頭目，所以排在血條後面）。smart 回的 boss 欄位是「預計碰 BOSS 幾次」，
       不是有沒有 BOSS，所以不看它；smart 沒路線退回最近隊友時 route 不是 smart 的結果，也不看。"""
    if _ocr_boss(items):
        return True
    if bar is not None:
        return bar == "BOSS"
    route = pick.get("route") if isinstance(pick, dict) and pick.get("kind") == "smart" else None
    return isinstance(route, dict) and any(isinstance(t, dict) and t.get("boss") is True for t in route.get("targets") or ())


def boss_bar(dev: Any) -> Tuple[Optional[str], str]:
    """dev.last_png（items 就是從這張讀的）上方大血條的條種 → ("BOSS"／"ENEMY"／"none"／None, 原因)。
    "none"：看了圖，沒有大血條或讀不到（不猜）；None：沒有截圖、或這台沒驗證過，等於沒看。同一張圖只讀一次（約 15～50 ms）。"""
    png, name = getattr(dev, "last_png", "") or "", getattr(dev, "name", "?")
    key = png_key(png)
    if key is None:
        return None, "沒有截圖"
    got = _bar.get(name)
    if got and got[0] == key:
        return got[1]
    from ms.battle import boss_hp as BH
    if name not in BH.LABEL_DEVS:
        return None, f"{name} 沒驗證過血條"
    try:
        lab, why = BH.label(png, name)
    except Exception as e:
        lab, why = None, f"讀血條失敗（{type(e).__name__}）"
    res = (lab or "none", why)
    _bar[name] = (key, res)
    return res


def _may(pick: Any, enabled: Any) -> bool:
    """BOSS 戰以外的條件：開關開著、不是收圖、不是友情試打。"""
    p = pick if isinstance(pick, dict) else {}
    # 開關：ss_mode.normalize（False／None／0／"off"→off；True／1／"stage1"→stage1；"stage2"→stage2；2026-12-13 起不再用 bool()）
    return SSMODE.normalize(enabled, default="off") != "off" and p.get("kind") != "collect" \
        and (p.get("friend") or {}).get("phase") != "trial"


def want(items: List[Dict[str, Any]], pick: Any, enabled: Any, dev: Any = None) -> bool:
    """全自動這一發要不要試著放 SS（還沒看 OK 燈）：開關開著、不是收圖、不是友情試打、BOSS 戰。
    友情試打那一發不放：要量的是友情本身的傷害。pick 是 None（沒選到目標）時只看開關和 BOSS 戰（呼叫端本來就不會拉弓）。
    dev：給了就在文字沒讀到 BOSS 時看它最後一張截圖的上方血條（boss_bar），以血條為準；沒給＝只看文字和 smart。"""
    if not _may(pick, enabled):
        return False
    return ss_boss(items, pick, None if dev is None or _ocr_boss(items) else boss_bar(dev)[0])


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


def _tap(dev: Any, ss: Dict[str, Any], slot: int, pix: Optional[float] = None, hud: str = "") -> None:
    """pix：文字沒認出、靠圖形比對才算亮時的分數（寫進點擊日誌）。hud：隊伍列 hud 的判斷（例如「hud ok2 0.95」）。"""
    how = ("" if pix is None else f"；文字沒認出，OK 圖形比對 {pix:.2f}") + (f"；{hud}" if hud else "")
    dev.tap(ss["x"][slot - 1], ss["tap_y"], f"SS：第 {slot} 顆（BOSS 戰，OK 亮了{how}）")
    time.sleep(0.3)


# ---- 隊伍列 hud（2026-12-13）--------------------------------------------------------------------------------------------
STAGE2_GAP_S = 0.25      # 連續兩張 hud 確認（stage2 的 ok2；stage1 文字／圖形沒亮時的 ok1／ok2）：兩張截圖至少相隔這麼久（同一張重看不算兩張）
STAGE2_MAX_GAP_S = 1.5   # ……也最多相隔這麼久（2026-12-13 審查：太舊的上一張不能拿來配對）
STAGE2_HOLD_S = 2.0      # stage2：同一格同一輪（eyes.round）為了等第二張 ok2，最多多看這麼久（用截圖時間算）；過了這一發不放 SS 照常拉
FLASH_MIN_SLOTS = 2      # 同一張有這麼多格從 ok1 變 ok2：當成全畫面黃色閃光（會把白字 OK 看成 ok2）
FLASH_TAINT_S = 1.0      # 閃光那一張起這麼久（截圖時間）內的 hud 都不算確認
FLASH_CHAIN_S = 6.0      # 閃光變 ok2 的那幾格之後每一張都還是 ok2：不算確認的期間一路延長，最多到閃光那一張後這麼久（長閃屏；一輪的自然截圖＋多拍約 5 秒；2026-12-15）
HIST_N = 8               # 每台留最近幾張的 hud 結果
CONFIRM_MAX = 2          # confirm()：同一格同一輪最多多拍幾張（第一張和上一張配不上時，第二張和第三張配）
CONFIRM_TIMEOUT_S = 3.0  # confirm()：多拍一張最多等這麼久（glance 的逾時，平常 0.6～2.6 秒）
_hist: Dict[str, List[tuple]] = {}      # 裝置 → [(截圖時間, 圖的指紋, eyes.turn_id, HudFrame, eyes.round)]
_held: Dict[str, list] = {}             # 裝置 → [(round, slot), 第一次 hold 的截圖時間, 已寫過放棄日誌]
_flash: Dict[str, float] = {}           # 裝置 → 最近一次看到閃光的截圖時間
_chain: Dict[str, list] = {}            # 裝置 → [閃光變 ok2 的格, 不算確認的期間延長到哪一張（截圖時間）]
_cf: Dict[str, list] = {}               # 裝置 → [(round, slot), 第一張的指紋, 確認了沒, 原因]（confirm 的結果；每格每輪只做一次）
_hlock = threading.Lock()
_bar: Dict[str, tuple] = {}             # 裝置 → (截圖指紋, (條種, 原因))：boss_bar 看過的最後一張
_noboss: Dict[str, tuple] = {}          # 裝置 → (哪一輪, 第幾格, 截圖時間)：「OK 亮了但不是 BOSS 戰」最近寫過的那一行
NOBOSS_GAP_S = 20.0                     # 不知道是哪一輪時（hud 關掉），同一格這麼久內不重寫


def png_key(png: Any) -> Optional[tuple]:
    """截圖的指紋（路徑＋修改時間＋大小）：now.png 每張都蓋同一個檔，要靠這個分出是不是同一張。讀不到回 None。"""
    if not png or not isinstance(png, str):
        return None
    try:
        st = os.stat(png)
        return (png, st.st_mtime_ns, st.st_size)
    except OSError:
        return None


def _flips(prev: Any, cur: Any) -> List[int]:
    """前一張 ok1、這一張 ok2 的格（hud 自己的門檻；看不清楚的不算）。"""
    out = []
    try:
        for k in (1, 2, 3, 4):
            if prev.ss(k) == "ok1" and cur.ss(k) == "ok2":
                out.append(k)
    except Exception:
        return []
    return out


def note(dev_name: str, t: float, png: Any, fr: Any, turn_id: Any, rnd: Any = None, log: Any = None) -> None:
    """eyes.see 每張戰鬥畫面呼叫（有 hud 結果才記）：連續兩張的確認要靠前後兩張。同一張圖重記只更新，不算兩張。
    閃光：這一張和上一張比，有 FLASH_MIN_SLOTS 格以上從 ok1 變 ok2 → 記下時間（FLASH_TAINT_S 內的 hud 都不算確認），寫一行日誌。"""
    if fr is None:
        return
    key = png_key(png)
    flash = []
    with _hlock:
        h = _hist.setdefault(dev_name, [])
        if h and key is not None and h[-1][1] == key:
            h[-1] = (t, key, turn_id, fr, rnd)
        else:
            prev_t = h[-1][0] if h else None
            if h:
                flash = _flips(h[-1][3], fr)
            h.append((t, key, turn_id, fr, rnd))
            ch, fl = _chain.get(dev_name), _flash.get(dev_name)
            if len(flash) < FLASH_MIN_SLOTS and ch and fl is not None and prev_t == ch[1] and 0 <= t - fl <= FLASH_CHAIN_S:
                try:
                    if all(fr.ss(k) == "ok2" for k in ch[0]):
                        ch[1] = t                    # 長閃屏：上一張還在閃光期間、那幾格還是 ok2 → 這一張也不算
                except Exception:
                    pass
        del h[:-HIST_N]
        if len(flash) >= FLASH_MIN_SLOTS:
            _flash[dev_name] = t
            _chain[dev_name] = [tuple(flash), t]
    if len(flash) >= FLASH_MIN_SLOTS and log:
        try:
            log(f"[{dev_name}] SS：第 {'、'.join(map(str, flash))} 格同一張從 ok1 變 ok2，當成全畫面閃光，{FLASH_TAINT_S:.0f} 秒內的 hud 不算確認")
        except Exception:
            pass


def reset(dev_name: Optional[str] = None) -> None:
    """清掉 hud 紀錄：每一場開打時（loop／farm_coop／farm_bond 建 Eyes 的地方）呼叫，上一場的不能拿來配對；dev_name 沒給＝全部（測試用）。"""
    with _hlock:
        for d in ([dev_name] if dev_name else list(_hist) + list(_held) + list(_flash) + list(_chain) + list(_cf) + list(_bar) + list(_noboss)):
            _hist.pop(d, None)
            _held.pop(d, None)
            _flash.pop(d, None)
            _chain.pop(d, None)
            _cf.pop(d, None)
            _bar.pop(d, None)
            _noboss.pop(d, None)


def _frame(dev: Any) -> Tuple[Any, Optional[int]]:
    """dev.last_png（items 就是從這張讀的）的 hud 結果 → (HudFrame 或 None, 這張在紀錄裡的位置或 None)。
    eyes.see 記過同一張就直接用；沒記過才自己看一次（不會記進紀錄：不知道 turn_id）。MS_USE_HUD_ONNX=0 一律 (None, None)。"""
    if not HUD._switch_on():
        return None, None
    png = getattr(dev, "last_png", "") or ""
    key = png_key(png)
    if key is not None:
        with _hlock:
            h = _hist.get(getattr(dev, "name", "?")) or []
            for i in range(len(h) - 1, -1, -1):
                if h[i][1] == key:
                    return h[i][3], i
    if not key:
        return None, None
    return HUD.classify(png, getattr(dev, "name", "?")), None


def _hud_ss(fr: Any, slot: int) -> Tuple[Optional[str], str]:
    """這一格的 hud SS 判斷 → (none／ok1／ok2／armed 或 None, 日誌用文字)。armed 一律照報；
    hud 說輪到的是別格（active_slot 不是這一格）時其他判斷不採用（None）。"""
    if fr is None:
        return None, ""
    try:
        lab = fr.ss(slot)
        probs = fr.slot(slot).ss_probs
        top = max(probs, key=lambda c: probs[c])
        txt = f"hud {lab or '看不清楚'} {probs[lab or top]:.2f}" + ("" if lab else f"（最像 {top}）")
        if lab == "armed":
            return lab, txt
        k = fr.active_slot()
        if k is not None and k != slot:
            return None, f"{txt}，但 hud 說輪到第 {k} 顆，不採用"
        return lab, txt
    except Exception as e:
        return None, f"hud 出錯：{type(e).__name__}"


def _confirm(dev_name: str, idx: Optional[int], slot: int, ok: Tuple[str, ...], flash: bool) -> Tuple[str, str, Any]:
    """連續兩張確認 → ("fire"／"wait"／"no", 原因, 這張的 (turn_id, 截圖時間, eyes.round) 或 None)。
    ok：這一格要是哪些標籤（stage2＝("ok2",)；stage1 文字沒亮時＝("ok1", "ok2")）。這一張和上一張（紀錄裡緊接著的前一張）都要是 ok 裡的、
    不同截圖、相隔 STAGE2_GAP_S～STAGE2_MAX_GAP_S 秒、同一個 turn_id。flash：閃光那一張起 FLASH_TAINT_S 內不算、ok1→ok2 互換這一張不放。"""
    if idx is None:
        return "no", "這一張沒有 hud 紀錄（hud 關掉或看不到）", None
    with _hlock:
        h = list(_hist.get(dev_name) or [])
        fl = _flash.get(dev_name)
        ch = _chain.get(dev_name)
    if idx >= len(h):
        return "no", "hud 紀錄對不上這一張", None
    # 閃光期間：閃光那一張起 FLASH_TAINT_S 內，或長閃屏一路延長到的那一張（_chain，最多 FLASH_CHAIN_S）
    tainted = lambda x: fl is not None and 0 <= x - fl <= max(FLASH_TAINT_S, (ch[1] - fl) if ch else 0.0)
    t, key, tid, fr, rnd = h[idx]
    cur, ctxt = _hud_ss(fr, slot)
    me = (tid, t, rnd)
    if cur == "armed":
        return "no", f"{ctxt}（SS 已啟動）", me
    if cur not in ok:
        return "no", ("還在第 1 段（" + ctxt + "）") if cur == "ok1" else (ctxt or "hud 看不清楚"), me
    if flash and tainted(t):
        return "wait", f"{ctxt}，{t - fl:.1f} 秒前有全畫面閃光（多格 ok1 變 ok2），這一張不算", me
    if idx == 0:
        return "wait", f"{ctxt}，等下一張確認", me
    pt, pkey, ptid, pfr, _ = h[idx - 1]
    prev, ptxt = _hud_ss(pfr, slot)
    if tid is None or ptid != tid:
        return "wait", f"{ctxt}，上一張不是同一回合，等下一張確認", me
    if flash and prev == "ok1":
        return "wait", f"上一張 {ptxt}、這一張 {ctxt}：ok1／ok2 互換（可能是全畫面閃光），這一張不放", me
    if flash and tainted(pt):
        return "wait", f"{ctxt}，上一張在全畫面閃光期間（閃光後 {pt - fl:.1f} 秒），不拿來配對", me
    if prev not in ok:
        return "wait", f"{ctxt}，上一張 {ptxt or 'hud 看不清楚'}，等下一張確認", me
    if pkey == key or t - pt < STAGE2_GAP_S:
        return "wait", f"{ctxt}，兩張相隔 {t - pt:.2f} 秒（< {STAGE2_GAP_S}），等下一張確認", me
    if t - pt > STAGE2_MAX_GAP_S:
        return "wait", f"{ctxt}，上一張是 {t - pt:.1f} 秒前（> {STAGE2_MAX_GAP_S}），太舊不配對，等下一張確認", me
    return "fire", f"連續兩張 {'／'.join(ok)}（上一張 {ptxt}、這一張 {ctxt}，相隔 {t - pt:.2f} 秒）", me


def _stage2(dev_name: str, idx: Optional[int], slot: int) -> Tuple[str, str, Any]:
    """stage2：連續兩張都 ok2 才 fire（含閃光保護）。"""
    dec, why, me = _confirm(dev_name, idx, slot, ("ok2",), True)
    if idx is None:
        why += "，分不出第 2 段"
    return dec, why, me


def hold(dev: Any, items: List[Dict[str, Any]], pick: Any, slot: Optional[int], enabled: Any, log: Any = None) -> bool:
    """stage2 剛看到 ok2、還沒連續兩張確認（或兩張 ok1／ok2 互換、閃光）：回 True＝這一張先不拉，呼叫端多看一張再決定。
    同一格同一輪（eyes.round＋slot；turn_id 會因為一張看不清楚就換，不用它）最多 STAGE2_HOLD_S 秒（截圖時間），過了回 False
    （這一發照常拉；auto 會寫為什麼沒放）。不是 stage2、不想放（want）、這一格不是 1～4、這台沒量過 SS 位置：回 False，什麼都不做。不點、不截圖。"""
    name = getattr(dev, "name", "?")
    if SSMODE.normalize(enabled, default="off") != "stage2" or not want(items, pick, enabled, dev) \
            or type(slot) is not int or not 1 <= slot <= 4:
        return False
    fr, idx = _frame(dev)
    dec, why, me = _stage2(name, idx, slot)
    if dec != "wait" or me is None:
        return False
    if not dev.ss():
        return False                         # 沒量過 SS 位置：本來就不會放，不必為它多等
    tid, t, rnd = me
    cap = (rnd if rnd is not None else ("turn", tid), slot)
    with _hlock:
        cf = _cf.get(name)
    if cf and cf[0] == cap:
        return False                         # 這一格這一輪已經用 confirm() 多拍過（確認了 auto 會放；沒確認就照常拉），不再多看
    with _hlock:
        st = _held.get(name)
        if not st or st[0] != cap:
            st = _held[name] = [cap, t, False]
            first = True
        else:
            first = False
        over = t - st[1] > STAGE2_HOLD_S
        said = st[2]
        if over:
            st[2] = True
    if over:
        if log and not said:
            log(f"[{name}] SS：第 {slot} 顆等 2 段，{STAGE2_HOLD_S:.0f} 秒內沒有連續兩張確認（{why}），這一發不放 SS")
        return False
    if log and first:
        log(f"[{name}] SS：第 {slot} 顆等 2 段，{why}，先多看一張再拉")
    return True


def confirm(dev: Any, slot: Optional[int], enabled: Any, screen_ok: Any = None, log: Any = None) -> Optional[bool]:
    """stage2、單人 loop 在算路線之前呼叫（2026-12-15）：這一張（dev.last_png，eyes.see 記過）這一格是 ok2、還沒連續兩張確認時，
    馬上多拍（dev.glance，不動 last_png），每拍一張就看 hud、記進紀錄、再判一次 stage2；最多 CONFIRM_MAX 張。
    回 None＝沒做（不是 stage2、這一格不是 1～4、沒量過 SS 位置、不是越獄機（沒有 glance／不便宜，紅線 4 不加 iphone-use 截圖）、
    hud 關掉、這一張不是「ok2 等確認」、這一格這一輪已經做過）；True＝確認了（auto 會放）；False＝確認不了（這一發照常拉、不放 SS）。
    多拍的那幾張：hud 要說輪到的就是這一格才算同一回合（不然記成別的回合）；配成功的那兩張裡多拍的要 screen_ok(圖) 為真（戰鬥畫面）。
    拍失敗、逾時、hud 讀不到、輪到別格、不是戰鬥、armed、回到 ok1 → False。
    這一張 ok2、這一顆這一回合前面有一張 ok1（往回看到 hud 明確說輪到別格為止，看不出輪到誰的跨過；互換，可能是只蓋到這一格的閃光）
    → 不多拍、直接 False（這一輪不放）。這裡不點、不看 BOSS（還沒算路線；auto 照舊看 want）。"""
    name = getattr(dev, "name", "?")
    if SSMODE.normalize(enabled, default="off") != "stage2" or type(slot) is not int or not 1 <= slot <= 4:
        return None
    glance = getattr(dev, "glance", None)
    if not getattr(dev, "cheap_look", False) or not callable(glance) or not HUD._switch_on():
        return None
    _fr, idx = _frame(dev)
    dec, why, me = _stage2(name, idx, slot)
    if dec != "wait" or me is None or not dev.ss():
        return None
    tid, _t, rnd = me
    cap = (rnd if rnd is not None else ("turn", tid), slot)
    first = png_key(getattr(dev, "last_png", "") or "")
    with _hlock:
        cf = _cf.get(name)
        if cf and cf[0] == cap:
            return None                      # 這一格這一輪已經多拍過：每輪只做一次
        _cf[name] = cf = [cap, first, False, ""]
        h = list(_hist.get(name) or [])
    swap = False
    k = idx - 1 if idx is not None and idx < len(h) else -1
    while k >= 0:
        # 這一顆這一回合往回看：hud 明確說輪到別格的那張才是邊界（前一顆的回合、上一輪）；看不出輪到誰的跨過去
        # （不用 turn_id：中間夾一張看不出輪到誰 turn_id 就跳號，會看不到更早的 ok1；也不用 eyes.round：它要「有人射過、連兩張同一顆」才加，邊界會晚一兩張）
        try:
            act_k = h[k][3].active_slot()
        except Exception:
            act_k = None
        if act_k is not None and act_k != slot:
            break
        if _hud_ss(h[k][3], slot)[0] == "ok1":
            swap = True
            break
        k -= 1
    if swap:
        # 這一顆這一回合前面有一張 ok1、這一張 ok2（ok1／ok2 互換，可能是只蓋到這一格的閃光）：不多拍，這一輪不放（真的 2 段晚一輪放）
        cf[3] = f"這一回合前面有一張 ok1、這一張 ok2（{why}），這一輪不多拍、不放"
        if log:
            log(f"[{name}] SS：第 {slot} 顆等 2 段，確認不了，這一發不放 SS（{cf[3]}）")
        return False
    pngs: Dict[Any, str] = {}
    ok, res = False, why
    for i in range(CONFIRM_MAX):
        t = time.time()
        try:
            src = glance(timeout=CONFIRM_TIMEOUT_S)
            png = os.path.join(os.path.dirname(src), f"ss2_{i + 1}.png")
            shutil.copyfile(src, png)        # glance 每次蓋同一個檔：每張另存，配對兩張都要能再看
        except Exception as e:
            res = f"多拍第 {i + 1} 張失敗（{type(e).__name__}）"
            break
        fr2 = HUD.classify(png, name)
        if fr2 is None:
            res = f"多拍第 {i + 1} 張 hud 讀不到"
            break
        try:
            act = fr2.active_slot()
        except Exception:
            act = None
        note(name, t, png, fr2, tid if act == slot else None, rnd, log)
        pngs[png_key(png)] = png
        with _hlock:
            j = len(_hist.get(name) or []) - 1
        dec2, why2, _ = _stage2(name, j, slot)
        if act != slot:
            res = f"多拍第 {i + 1} 張 hud 說輪到{f'第 {act} 顆' if act else '誰看不出來'}，不是第 {slot} 顆"
            break
        if dec2 == "fire":
            with _hlock:
                h = _hist.get(name) or []
                pair = [h[k][1] for k in (j - 1, j) if 0 <= k < len(h)]
            bad = [k for k in pair if k in pngs and not _is_battle(screen_ok, pngs[k])]
            if bad:
                res = f"多拍的那張不是戰鬥畫面（{why2}）"
                break
            ok, res = True, f"多拍 {i + 1} 張確認：{why2}"
            break
        res = why2
        if dec2 != "wait":
            break
    with _hlock:
        cf[2], cf[3] = ok, res
        if not ok:
            # 確認不了：這次多拍記進紀錄的那幾張改成 turn_id=None（不刪：閃光的 ok1→ok2 偵測、長閃屏延長還要看前後張），
            # 之後的自然截圖拿它當「上一張」時就是「不是同一回合」，不會在 auto 一般的 _stage2 被配成兩張 ok2
            h = _hist.get(name) or []
            for k, e in enumerate(h):
                if e[1] in pngs:
                    h[k] = (e[0], e[1], None, e[3], e[4])
    if log:
        log(f"[{name}] SS：第 {slot} 顆等 2 段，{'確認了' if ok else '確認不了，這一發不放 SS'}（{res}）")
    return ok


def _is_battle(screen_ok: Any, png: str) -> bool:
    """多拍的那張是不是戰鬥畫面：沒給判斷就不算（不放）；判斷出錯也不算。"""
    try:
        return bool(screen_ok and screen_ok(png))
    except Exception:
        return False


def lit_tap(dev: Any, items: List[Dict[str, Any]], slot: int) -> bool:
    """這台量過 SS 位置、第 slot 張卡的 OK 亮了：點那張卡、等 0.3 秒，回 True；否則什麼都不做回 False。
    hud 說這一格是 armed（GO!，SS 已啟動）就絕不點（2026-12-13）。"""
    ss = dev.ss()
    if ss:
        fr, _ = _frame(dev)
        if _hud_ss(fr, slot)[0] == "armed":
            return False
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


def _note_noboss(dev: Any, items: List[Dict[str, Any]], pick: Any, slot: Any, enabled: Any, log: Any) -> None:
    """這一格的 SS 亮了（stage2 要第 2 段），只因為判定不是 BOSS 戰才不放：寫一行，同一輪同一格只寫一次。
    只寫日誌：不點、不截圖、不呼叫 dev.ss()，也不跑圖形比對（hud 看不清楚時只看文字）。"""
    if not log or not _may(pick, enabled) or type(slot) is not int or not 1 <= slot <= 4:
        return
    name = getattr(dev, "name", "?")
    fr, idx = _frame(dev)
    lab, htxt = _hud_ss(fr, slot)
    if SSMODE.normalize(enabled, default="off") == "stage2":
        on = lab == "ok2"
    elif lab is None:
        from ms.core.devices import PROFILES
        ss = (PROFILES.get(name) or {}).get("ss")
        on = bool(ss) and _lit_ocr(items, ss, slot)
    else:
        on = lab in ("ok1", "ok2")
    if not on:
        return
    key = png_key(getattr(dev, "last_png", "") or "")
    t = key[1] / 1e9 if key else 0.0
    with _hlock:
        h = _hist.get(name) or []
        e = h[idx] if idx is not None and idx < len(h) else None
        rnd = None if e is None else ("round", e[4]) if e[4] is not None else ("turn", e[2])
        old = _noboss.get(name)
        if old and old[1] == slot and old[0] == rnd and (rnd is not None or t - old[2] < NOBOSS_GAP_S):
            return
        _noboss[name] = (rnd, slot, t)
    bar, why = boss_bar(dev)
    if bar == "none" and ss_boss([], pick):
        why += "；智慧戰術的盤面有 boss，但只有它說的不算"
    log(f"[{name}] SS：第 {slot} 顆 OK 亮了（{htxt or '文字'}），但判定不是 BOSS 戰，不放"
        f"（{'上方血條是 ENEMY＝中頭目波' if bar == 'ENEMY' else '沒讀到「BOSS」字，也沒有 BOSS 血條'}；{why}）")


def auto(dev: Any, items: List[Dict[str, Any]], pick: Any, slot: Optional[int], enabled: Any, log: Any = None) -> bool:
    """全自動 SS（拉弓之前呼叫）：want() 成立才看裝置和 OK 燈。回傳這一發有沒有放 SS（寫進 shots.jsonl 的 ss）。
    slot：戰鬥隊伍列第幾張卡（1～4，輪到的那顆）；不是 1～4 就不放。
    log：想放卻沒放時寫一行（unlit_why／hud 原因；None 就不寫）；點擊由 dev.tap 寫日誌。dev.ss() 只呼叫一次。
    段數（ss_mode）與 hud 的規則見檔頭：armed 絕不點；stage1 hud ok1／ok2 放、none 不放、看不清楚照舊規則；
    stage2 只在連續兩張 ok2 才放。圖形比對用 dev.last_png（items 就是從這張讀的）＋dev.rect；沒有就只看文字。"""
    if not want(items, pick, enabled, dev):
        try:
            _note_noboss(dev, items, pick, slot, enabled, log)
        except Exception:
            pass                             # 只是日誌：出錯不影響出手
        return False
    if type(slot) is not int or not 1 <= slot <= 4:
        return False
    ss = dev.ss()
    name = getattr(dev, "name", "?")
    say = (lambda m: log(f"[{name}] {m}")) if log else (lambda m: None)
    if not ss:
        say(unlit_why(items, ss, slot))
        return False
    fr, idx = _frame(dev)
    lab, htxt = _hud_ss(fr, slot)
    # 文字沒讀到 BOSS、靠血條認的：寫進點擊日誌（bs）
    bs = "" if _ocr_boss(items) or boss_bar(dev)[0] != "BOSS" else "；BOSS 字沒讀到，看上方血條認的"
    if lab == "armed":
        say(f"SS：第 {slot} 顆 {htxt}：GO! 已經出來（SS 已啟動），再點會取消，不點")
        return False
    if SSMODE.normalize(enabled, default="off") == "stage2":
        dec, why, _ = _stage2(name, idx, slot)
        with _hlock:
            cf = list(_cf.get(name) or ())
        if dec == "wait" and cf and cf[2] and cf[0][1] == slot and cf[1] is not None and cf[1] == png_key(getattr(dev, "last_png", "") or ""):
            dec, why = "fire", cf[3]             # 這一張算路線前 confirm() 多拍確認過（同一張、同一格）
        if dec == "fire":
            _tap(dev, ss, slot, None, f"等 2 段：{why}{bs}")
            return True
        say(f"SS：第 {slot} 顆設定等 2 段，{why}，不放")
        return False
    ok, pix = _lit_how(items, ss, slot, *_shot(dev))
    if lab in ("ok1", "ok2"):
        if ok:                               # hud 和舊規則（文字／圖形）都說亮
            _tap(dev, ss, slot, pix, (htxt + bs).lstrip("；"))
            return True
        # 舊規則說沒亮、只有 hud 說亮（2026-12-13 審查）：要 hud 連續兩張（不同截圖、0.25～1.5 秒、同一回合）都是 ok1／ok2 才放
        dec, why, _ = _confirm(name, idx, slot, ("ok1", "ok2"), False)
        if dec == "fire":
            _tap(dev, ss, slot, pix, f"文字／圖形沒認出，hud {why}{bs}")
            return True
        say(unlit_why(items, ss, slot, pix) + f"；{htxt}，只有 hud 說亮、還沒連續兩張確認（{why}），這一張不放")
        return False
    if lab == "none":
        say(unlit_why(items, ss, slot, pix) + f"；{htxt}，不放")
        return False
    if ok:
        _tap(dev, ss, slot, pix, (htxt + bs).lstrip("；"))
        return True
    say(unlit_why(items, ss, slot, pix) + (f"；{htxt}" if htxt else ""))
    return False
