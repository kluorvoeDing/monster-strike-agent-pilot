"""
安全紅線判斷（純函式，離線可測）。

接關／購買／寶珠窗的判斷從 farm_373.py 原封不動搬來；本模組不可 import farm_373、
裝置、截圖或點擊層。
"""
import re
from typing import Any, Dict, List


def is_continue_or_purchase(items: List[Dict[str, Any]]) -> bool:
    """
    Continue (接關) or purchase dialog. 「無接關」 is the no-continue bonus on the
    特別獎勵 results screen (2026-10-26 22:00), not a continue dialog.
    """
    # 攻略提示 popup (title + OK) can mention 接關/寶珠 in its body, e.g. 「接關只需消耗1個寶珠！」
    # (2026-10-31 11:22, 60 spins and an aborted run). Only a lone button-like word counts there.
    tip_popup = any(it["text"].strip() == "攻略提示" for it in items) and \
        any(re.sub(r"[^\w]", "", it["text"]).upper() == "OK" and 0.50 <= it["y"] <= 0.65 for it in items)     # 會讀成「OK.」（2026-12-22 XS 過關後被當成接關窗，沒存回）、「oK」
    if tip_popup:
        return any(it["text"].strip().upper() in ("接關", "購買", "付款", "CONTINUE") for it in items)
    for it in items:
        t = it["text"]
        if "購買" in t or "付款" in t or "CONTINUE" in t.upper():
            return True
        # 2026-11-19 改版後的接關窗：「繼續挑戰？／寶珠1個 全員復活！／目前持有寶珠」，沒有「接關」兩字
        if "繼續挑戰" in t or "全員復活" in t or "持有寶珠" in t:
            return True
        # Not a continue dialog: 「無接關」 (results bonus), 「0接關進入EX追加關卡！」 (stage note on
        # the library banner, 2026-10-26 23:02).
        # 神殿列表的說明「無接關獎勵中保證出現2個英雄果實！」的「無」會讀錯（2026-12-01 01:58 iPad 讀成「黑接關獎勵…」，
        # 四台都停）。只拿掉這段固定文字，同一行剩下的字照樣檢查（OCR 可能把兩行併成一行，不能整行放過）。
        t = re.sub(r"[^\s，。！、關]?接關獎勵中保證出現", "", t)
        if "接關" in t and not re.search(r"(?:[0０零無未]|不可)\s*接關", t) and "EX" not in t.upper():
            return True
    return False
