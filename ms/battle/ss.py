"""
全自動 Strike Shot（SS）：所有戰鬥腳本共用（2026-12-11 從 loop.py 抽出；判斷式逐字不變）。

單人主迴圈（loop._play_stage，訓練冒險／活動冒險／書庫）、連線（farm_coop._play_round）、刷羈絆（farm_bond.shoot）
都在拉弓之前呼叫 auto()（同一回合重拉、這顆已點過 SS 時改呼叫端先用 repeat() 擋掉，不再點）：
  - enabled（關卡的 ss；刷羈絆、訓練冒險沒有關卡檔，預設開）
  - 而且是 BOSS 戰（ss_boss）、這一發不是收圖（kind＝collect）、不是友情試打（friend.phase＝trial）
  - 而且這台量過 SS 位置（dev.ss()；沒量過回 None 就不放）
  - 而且這一格（slot＝戰鬥隊伍列第幾張卡，1～4）有「像 OK」的字（ok_like）落在 ok_y 上下各放寬 OK_PAD_Y 的範圍、
    x 離該格 < x_tol（預設 0.10）
才點那張卡（dev.tap 寫日誌；不准直接 dev.m.sh），等 0.3 秒，回傳 True。想放卻沒找到亮的格：寫一行日誌（列出 SS 列讀到的字）。
OK 判斷（2026-12-11 晚改）：越獄機上亮著的 OK 右邊常疊著回合數紅圈（12、8、5），OCR 讀成「OK3」「OKE」「OK！」「OK®」，
舊的「正好等於 OK」全部漏掉、iPhone 7／8 整場沒放過 SS（.debug_captures/bond/iphone8/1211-051410_coop_no_target）。
現在：NFKC、去掉非文字字元、轉大寫後「OK 開頭、總長 ≤4」（OK＋最多 2 個字的紅圈數字）就算。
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


def lit(items: List[Dict[str, Any]], ss: Dict[str, Any], slot: int) -> bool:
    """第 slot 格的 OK 亮了沒：像 OK 的字落在 ok_band、x 離 ss.x[slot-1] < x_tol。對話框 OK（x≈0.50）靠 x_tol 擋
    （tools/test_ss_all：各裝置 x 0.50 離每一格都 ≥ x_tol）。"""
    y0, y1 = ok_band(ss)
    x, tol = ss["x"][slot - 1], ss.get("x_tol", 0.10)
    return any(ok_like(i["text"]) and y0 <= i["y"] <= y1 and abs(i["x"] - x) < tol for i in items)


def _tap(dev: Any, ss: Dict[str, Any], slot: int) -> None:
    dev.tap(ss["x"][slot - 1], ss["tap_y"], f"SS：第 {slot} 顆（BOSS 戰，OK 亮了）")
    time.sleep(0.3)


def lit_tap(dev: Any, items: List[Dict[str, Any]], slot: int) -> bool:
    """這台量過 SS 位置、第 slot 張卡的 OK 亮了：點那張卡、等 0.3 秒，回 True；否則什麼都不做回 False。"""
    ss = dev.ss()
    if ss and lit(items, ss, slot):
        _tap(dev, ss, slot)
        return True
    return False


def unlit_why(items: List[Dict[str, Any]], ss: Optional[Dict[str, Any]], slot: int) -> str:
    """想放 SS 卻沒找到亮的格：日誌那一行（SS 列 y 範圍內像 OK 的字、這一格範圍內的所有字，各附 x,y）。"""
    if not ss:
        return f"SS：第 {slot} 顆想放，但這台沒量過 SS 位置，不放"
    y0, y1 = ok_band(ss)
    x, tol = ss["x"][slot - 1], ss.get("x_tol", 0.10)
    row = [i for i in items if y0 <= i["y"] <= y1]
    fmt = lambda its: "、".join(f"「{i['text']}」({i['x']:.3f},{i['y']:.3f})" for i in its[:8]) or "沒有"
    oks = [i for i in row if ok_like(i["text"]) or re.search(r"[OK0]", str(i["text"]).upper())]
    mine = [i for i in row if abs(i["x"] - x) < tol]
    return (f"SS：第 {slot} 顆想放但 OK 沒亮（y {y0:.3f}～{y1:.3f}、x {x:.3f}±{tol}）；SS 列像 OK 的字：{fmt(oks)}；"
            f"這一格的字：{fmt(mine)}")


def auto(dev: Any, items: List[Dict[str, Any]], pick: Any, slot: Optional[int], enabled: Any, log: Any = None) -> bool:
    """全自動 SS（拉弓之前呼叫）：want() 成立才看裝置和 OK 燈（lit）。回傳這一發有沒有放 SS（寫進 shots.jsonl 的 ss）。
    slot：戰鬥隊伍列第幾張卡（1～4，輪到的那顆）；不是 1～4 就不放。
    log：想放卻沒找到亮的格時寫一行（unlit_why；None 就不寫）；點擊由 dev.tap 寫日誌。dev.ss() 只呼叫一次。"""
    if not want(items, pick, enabled):
        return False
    if type(slot) is not int or not 1 <= slot <= 4:
        return False
    ss = dev.ss()
    if ss and lit(items, ss, slot):
        _tap(dev, ss, slot)
        return True
    if log:
        log(f"[{getattr(dev, 'name', '?')}] {unlit_why(items, ss, slot)}")
    return False
