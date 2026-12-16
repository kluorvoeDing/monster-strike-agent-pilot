"""
看隊伍列判斷「輪到第幾顆」（2026-12-01）。只讀圖，不碰手機。

輪到的那張卡會往上浮 12 px（圖寬 750；四種裝置都一樣）。看四種線索，前面的優先：
1. 圓牌：每張卡左上角的紅色圓牌（SS 還要幾回合）會跟著上移。和卡片外框、角色無關，畫面變暗也看得到。
   2026-12-01 用 1422 張真實戰鬥畫面量：相似度 0.85 以上的圓牌只出現在「原位」和「上移 12 px」兩個位置（誤差 1 px）。
2. 果實欄（2026-12-11）：每張卡左下角、暱稱上面的小圓圖示（果實／能力），外圈是水藍色波浪框，也會跟著上移 12 px；OK／GO! 蓋不到它。
   只比外圈（tools/build_fruit_template.py，樣板只用 repo 內的訓練示範圖），和角色、果實種類無關，也不用先記住什麼。
   圓心在圓牌中心 (x−4, y+95)，四台都一樣。只看圓牌認不出的卡。
   用 .debug_captures 四台（沒拿來做樣板）圓牌認得出的 5423 張卡核對：0 張說反、25 張判不出（多半是左邊那張浮起來時壓到它的框）；
   圓牌認不出的 605 張卡判得出 600 張；併上圓牌後沒有一張畫面出現兩張浮起。和卡面都判得出的 592 張全部一致，
   但卡面在圓牌認得出的卡上約 3 成判不出、還要這一場先記住，所以果實欄排在卡面前面。有些卡（例如紅色小龍）沒有這個圖示，交給卡面。
3. 卡面：圓牌變成 OK（會忽大忽小）、GO!，或數字正在放大時認不出來。同一場裡認得出圓牌時，先記住每張卡在原位的圖案，
   之後看圖案有沒有上移。
4. 橘色條（farm_training.deck_slot，原本的方法）：只在那張卡的前三種線索都認不出時補上，而且這一場要看過它原位的樣子。
   有特殊外框（金框）的卡會被它當成浮起來：2026-11-30 開場 102 張有 19 張認錯，所以圓牌說在原位的卡，它不能推翻。

分不出來就回 None，不猜。
"""
import os
import sys
import threading
from typing import Any, Dict, List, Optional, Tuple

from ms import ROOT as HERE
sys.path.insert(0, HERE)
from ms.battle import view as V  # noqa: E402

TPL_FILE = os.path.join(HERE, "assets", "labels", "badge_w750.npz")
BADGE_X = (41, 182, 322, 463)        # 四張卡圓牌的中心 x（寬 750）
# 圓牌在原位時的中心 y（寬 750 的像素）。從畫面底部往上的距離每台不同，直接記每台的值
BADGE_Y = {"iphone7": 1073, "iphone8": 1073, "ipad": 1023, "main16pm": 1220,
           "iphonexs": 1216}   # 2026-12-16 XS 實機 12 張戰鬥截圖掃 1210～1223：1215～1217 最高（四張 0.958/0.899/0.945/0.958），1220 只剩一半
PANEL_UP = 96            # 血條面板的黃線在圓牌上面 87～89 px（四台 323 張都一樣），再往上留一點黑邊
RAISE = 12                           # 浮起來往上移幾 px
R = 27                               # 圓牌樣板半徑
BADGE_MIN = 0.85
ART_MIN = 0.85                       # 卡面對得上的最低相似度
ART_GAP = 0.10                       # 兩個位置都像時，至少要贏這麼多
ART_X, ART_Y = (72, 128), (-8, 62)   # 卡面取圓牌右邊、避開圓牌和下方屬性圖示的範圍（相對圓牌中心 x-41、y）
FRUIT_FILE = os.path.join(HERE, "assets", "labels", "fruit_w750.npz")
FRUIT_DX, FRUIT_DY = -4, 95          # 果實欄圓心相對圓牌中心（原位）；四台 6482 張卡量的最佳位置都一樣（iPad 94、95 幾乎一樣，靠 ±1 px 搜尋）
FR = 22                              # 果實欄樣板半徑（只用外圈 14.5～22 px）
FRUIT_MIN = 0.45                     # 果實欄對得上的最低相似度（2026-12-11 沒拿來做樣板的圖：真的位置中位數 0.67～0.87、最低 1% 0.46～0.65；另一個位置 99% 在 0.23 以下）
FRUIT_GAP = 0.30                     # 兩個位置至少要差這麼多（2026-12-11：0.40／0.25 也是 0 張說反）
_tpl: Dict[str, Any] = {}
_ftpl: Dict[str, Any] = {}
_lock = threading.Lock()


def _template() -> Tuple[Any, Any]:
    with _lock:
        if not _tpl:
            import numpy as np
            with np.load(TPL_FILE) as z:
                _tpl.update(t=z["t"].astype(np.float32), w=z["w"].astype(np.float32))
        return _tpl["t"], _tpl["w"]


def _ncc(p: Any, t: Any, w: Any = None) -> float:
    import numpy as np
    w = np.ones(p.shape[:2], dtype=np.float32) if w is None else w
    w = w[..., None]
    k = float(w.sum()) * p.shape[2]
    a, b = (p - (p * w).sum() / k) * w, (t - (t * w).sum() / k) * w
    return float((a * b).sum() / np.sqrt((a * a).sum() * (b * b).sum() + 1e-6))


def badge_states(a: Any, dev_name: str) -> List[Tuple[str, float]]:
    """四張卡的圓牌：[(狀態, 相似度)]。up＝浮起來、down＝在原位、?＝認不出。a 是 battle_view.load 的圖。"""
    t, w = _template()
    y0 = BADGE_Y[dev_name]
    out = []
    for x in BADGE_X:
        best = {"up": -1.0, "down": -1.0}
        for name, y in (("down", y0), ("up", y0 - RAISE)):
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    p = a[y + dy - R:y + dy + R + 1, x + dx - R:x + dx + R + 1]
                    if p.shape[:2] == t.shape[:2]:
                        best[name] = max(best[name], _ncc(p.astype("float32"), t, w))
        name = max(best, key=lambda k: best[k])
        out.append((name if best[name] >= BADGE_MIN else "?", round(best[name], 3)))
    return out


def _fruit_template() -> Tuple[Any, Any]:
    with _lock:
        if not _ftpl:
            import numpy as np
            with np.load(FRUIT_FILE) as z:
                _ftpl.update(t=z["t"].astype(np.float32), w=z["w"].astype(np.float32))
        return _ftpl["t"], _ftpl["w"]


def fruit_states(a: Any, dev_name: str, slots: Tuple[int, ...] = (1, 2, 3, 4)) -> Dict[int, Tuple[str, float]]:
    """果實欄：{第幾張: (up／down／?, 相似度)}，只看 slots 這幾張。兩個位置（原位、上移 12 px）各在 ±1 px 內找最像的，
    最像的那個要 ≥ FRUIT_MIN，而且要贏另一個 FRUIT_GAP，否則「?」（沒有果實欄的卡、被別張壓住、動畫中）。"""
    t, w = _fruit_template()
    y0 = BADGE_Y[dev_name] + FRUIT_DY
    out = {}
    for k in slots:
        x = BADGE_X[k - 1] + FRUIT_DX
        best = {"up": -1.0, "down": -1.0}
        for name, y in (("down", y0), ("up", y0 - RAISE)):
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    p = a[y + dy - FR:y + dy + FR + 1, x + dx - FR:x + dx + FR + 1]
                    if p.shape[:2] == t.shape[:2]:
                        best[name] = max(best[name], _ncc(p.astype("float32"), t, w))
        name = max(best, key=lambda n: best[n])
        other = best["up" if name == "down" else "down"]
        ok = best[name] >= FRUIT_MIN and best[name] - other >= FRUIT_GAP
        out[k] = (name if ok else "?", round(best[name], 3))
    return out


_fruit_warned = False


def _fruit_safe(a: Any, dev_name: str, slots: Tuple[int, ...]) -> Dict[int, Tuple[str, float]]:
    """fruit_states 出任何錯（樣板檔不見或壞掉等）→ 這幾張的果實欄都當「?」，不影響圓牌和卡面。每個行程最多警告一次。"""
    global _fruit_warned
    try:
        return fruit_states(a, dev_name, slots)
    except Exception as e:
        if not _fruit_warned:
            _fruit_warned = True
            print(f"[turn] 果實欄停用（之後不再提示）：{type(e).__name__}: {e}", file=sys.stderr)
        return {}


class TurnReader:
    """一場戰鬥一個。states() 看四張卡，decide() 決定輪到誰；read() 兩個一起做（工具和測試用）。"""

    def __init__(self, dev_name: str) -> None:
        self.dev = dev_name
        self.art: Dict[int, Any] = {}            # 每張卡在原位時的圖案（圓牌認得出來時記下來）
        self.strip_bad: set = set()              # 明明在原位、橘色條卻說輪到它的卡（金框）：這一場不再聽它的

    def _patch(self, a: Any, k: int, up: bool) -> Any:
        y = BADGE_Y[self.dev] - (RAISE if up else 0)
        x = BADGE_X[k - 1] - 41
        return a[y + ART_Y[0]:y + ART_Y[1], x + ART_X[0]:x + ART_X[1]].astype("float32")

    def states(self, a: Any, strip_slot: Optional[int] = None) -> List[Tuple[str, float, str]]:
        """四張卡：[(up／down／?, 相似度, 依據)]，同時記下認得出圓牌的卡面，和橘色條認錯的卡。
        順序：圓牌 → 果實欄（只看圓牌認不出的卡）→ 卡面。"""
        out = []
        badges = badge_states(a, self.dev)
        miss = tuple(k for k, (st, _) in enumerate(badges, 1) if st == "?")
        fruit = _fruit_safe(a, self.dev, miss) if miss else {}
        for k, (st, score) in enumerate(badges, 1):
            if st != "?":
                self.art[k] = self._patch(a, k, st == "up")
                out.append((st, score, "圓牌"))
                continue
            fst, fscore = fruit.get(k, ("?", 0.0))
            if fst != "?":
                out.append((fst, fscore, "果實欄"))
                continue
            ref = self.art.get(k)
            if ref is not None:
                up, down = _ncc(self._patch(a, k, True), ref), _ncc(self._patch(a, k, False), ref)
                if max(up, down) >= ART_MIN and abs(up - down) >= ART_GAP:
                    out.append(("up" if up > down else "down", round(max(up, down), 3), "卡面"))
                    continue
            out.append(("?", score, ""))
        if strip_slot and out[strip_slot - 1][0] == "down":
            self.strip_bad.add(strip_slot)
        return out

    def decide(self, st: List[Tuple[str, float, str]], strip_slot: Optional[int] = None) -> Tuple[Optional[int], str]:
        """四張卡的狀態 → (輪到第幾顆, 依據)。剛好一張浮起來才算。
        橘色條只能補三種線索都認不出的卡，而且這一場要已經看過它原位的樣子、橘色條也沒有在它原位時認錯過
        （2026-12-01 審查：金框加 OK 的卡在原位，橘色條也說輪到它；一開始就是 OK 的話沒有別的線索可以推翻）。"""
        up = [k for k, s in enumerate(st, 1) if s[0] == "up"]
        if len(up) == 1:
            return up[0], st[up[0] - 1][2]
        if not up and strip_slot and st[strip_slot - 1][0] == "?" and strip_slot in self.art and strip_slot not in self.strip_bad:
            return strip_slot, "橘色條"
        return None, ""

    def read(self, png: str, rect: Tuple[float, float, float, float], strip_slot: Optional[int] = None) -> Tuple[Optional[int], str]:
        return self.decide(self.states(V.load(png, rect), strip_slot), strip_slot)
