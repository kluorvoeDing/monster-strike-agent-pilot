"""
連點沒進展即停（AGENTS 紅線 5 SAME_TAP_LIMIT）：統一導航引擎 ms/battle/loop._play_stage 的通用保護。純邏輯、不碰裝置，可離線測
（tools/test_tap_guard.py）。

- 點擊 key＝(screen, round(x, 2), round(y, 2))，不含 why（why 可能帶「第 n 次」之類會變的數字）。
- 「有進展」只看畫面分類 screen 名稱有沒有換：任何一張（包含沒點擊、只是等待的畫面）的 screen 和上一張不同，歷史就清空。
  不用 OCR 文字串判斷（下拉選單開關、輪播標籤會讓文字一直跳，2026-12-08 iPad 書庫篩選就是這樣漏掉的）。
- 觸發（在「要點的那一下」送出前判斷；觸發的那一下不送出）：
  1. 同一個 key 連續第 SAME_TAP_LIMIT 次要點（實際送出 SAME_TAP_LIMIT - 1 次）；
  2. 最近的點擊只在兩個 key 之間 A→B→A→B 交替，第 ALT_ROUNDS 輪的最後一下（第 2×ALT_ROUNDS 次）要點時
     （實際送出 2×ALT_ROUNDS - 1 次）。
- 放寬門檻（RELAXED_SCREENS）：自己沒有上限、但同一個 screen 正常會連點好幾下的畫面，同一點第 RELAXED_LIMIT 次、
  交替第 RELAXED_LIMIT 輪（第 2×RELAXED_LIMIT 次）要點時才停。
- 完全豁免（不記入歷史，也不打斷歷史）：各自有更寬上限、而且會在同一個 screen 連點超過門檻的畫面／動作，見 EXEMPT_SCREENS、EXEMPT_WHY。
  被豁免的畫面仍受 loop 原本的 same_tap（同一個 tk 且 OCR 文字完全沒變）與各自的上限保護。
"""
from typing import List, Optional, Tuple

SAME_TAP_LIMIT = 5        # 同一點第 5 次要點就停（AGENTS 紅線 5）
ALT_ROUNDS = 5            # 兩點交替第 5 輪（第 10 次）要點就停
RELAXED_LIMIT = 12        # 放寬的畫面：同一點第 12 次、交替第 12 輪（第 24 次）要點才停

# screen → 放寬理由（自己沒有上限，所以不能完全豁免；但正常會在同一個 screen 連點超過 5 下）
RELAXED_SCREENS = {
    "info_popup": "公告／換日／攻略提示的 OK：連續好幾張內容不同的彈窗，screen 名稱與 OK 位置都一樣，但每一張都是進展",
    "popup": "用完體力罐確認、資料處理中斷等 OK 彈窗：同 info_popup，可能連續跳出",
    "defeat": "打輸流程（奇蹟罐／再次挑戰按否、放棄按是）：太早停會被記成 failed 而不是 lost",
}

# screen → 豁免理由（都有自己的上限，而且同一個 screen 連點次數會超過上面的門檻）
EXEMPT_SCREENS = {
    "conn_error": "連線錯誤：「重試」最多 CONN_RETRY_MAX＝9 次（每 20 秒一次，期間視窗一直在）、只有 OK 的 3 分鐘內最多 CONN_OK_MAX＝12 次（ms/screens/common.py）",
    "badge_full": "徽章滿：只點「關閉」，同一場最多 12 次（common_step）",
    "rank_up": "階級提升：固定點 (0.5, 0.8) 關掉，可能連續升好幾階，最多 8 次（common_step）",
}
# why 開頭 → 豁免（loop 原本 same_tap 就豁免這兩種）
EXEMPT_WHY = ("開場動畫", "結算")      # 「結算後的動畫（運極達成等）」也是「結算」開頭

Key = Tuple[str, float, float]


def tap_key(screen: str, x: float, y: float) -> Key:
    return (screen, round(x, 2), round(y, 2))


def exempt(screen: str, why: str) -> bool:
    return screen in EXEMPT_SCREENS or str(why or "").startswith(EXEMPT_WHY)


def limits(screen: str, limit: int = SAME_TAP_LIMIT, rounds: int = ALT_ROUNDS) -> Tuple[int, int]:
    """這個 screen 的（同一點門檻, 交替輪數門檻）。"""
    return (RELAXED_LIMIT, RELAXED_LIMIT) if screen in RELAXED_SCREENS else (limit, rounds)


class TapGuard:
    """一關（一次 play_stage）一個。每張畫面呼叫 observe(screen)；每次真的要點之前呼叫 check(screen, x, y, why)，
    回傳停止原因字串（要停）或 None（可以點）。"""

    def __init__(self, limit: int = SAME_TAP_LIMIT, rounds: int = ALT_ROUNDS) -> None:
        self.limit, self.rounds = limit, rounds
        self.screen: Optional[str] = None
        self.taps: List[Tuple[Key, str, float, float]] = []   # 這個 screen 沒換以來的點擊（key, why, x, y），只留判斷用得到的筆數

    def observe(self, screen: str) -> None:
        """看到一張畫面：screen 名稱和上一張不同就算有進展，清空歷史。"""
        if screen != self.screen:
            self.screen = screen
            self.taps = []

    def check(self, screen: str, x: float, y: float, why: str) -> Optional[str]:
        self.observe(screen)
        if exempt(screen, why):
            return None
        limit, rounds = limits(screen, self.limit, self.rounds)
        key = tap_key(screen, x, y)
        self.taps = (self.taps + [(key, why, x, y)])[-max(limit, 2 * rounds):]
        keys = [t[0] for t in self.taps]
        run = 1
        while run < len(keys) and keys[-1 - run] == key:
            run += 1
        if run >= limit:
            return (f"同一個位置連點第 {run} 次、畫面（{screen}）都沒換："
                    f"({x:.3f}, {y:.3f})「{why}」，沒有進展，停下來（不送出這一下）")
        # 結尾交替段的長度：最後兩下不同（A、B），往前每一下都要等於兩下之後那一下（…A B A B）
        alt = 0
        if len(keys) >= 2 and keys[-1] != keys[-2]:
            alt = 2
            while alt < len(keys) and keys[-1 - alt] == keys[-1 - alt + 2]:
                alt += 1
        if alt >= 2 * rounds:
            other = self.taps[-2]
            return (f"兩個位置交替點了 {alt // 2} 輪、畫面（{screen}）都沒換："
                    f"({other[2]:.3f}, {other[3]:.3f})「{other[1]}」↔ ({x:.3f}, {y:.3f})「{why}」，沒有進展，停下來（不送出這一下）")
        return None
