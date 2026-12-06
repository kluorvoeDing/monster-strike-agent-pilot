"""
共用戰鬥 helper（2026-12-06 從 farm_training.py 抽出，函式本體與常數逐字不變）。

單人（farm_training／farm_event）、連線（farm_coop）、刷羈絆（farm_bond）共用：
輪到誰的橘色條（deck_slot）、拉法（pull_points／pull_deg）、半自動候選（semi_candidates／semi_shot）、
一關失敗的例外（RoundFailed）、出手後多久的球位置才算數（AIM_FRESH_S）。

主迴圈 play_stage 仍在 farm_training.py：它綁著訓練冒險的停止檔、日誌、STOP、接回用的 eyes 檔，
而且 tools/test_battle_rules.py 直接檢查 farm_training.py 的原始碼、tools/mutate_battle.py 對它做突變測試。
這個模組不可 import farm_training（不能有循環依賴）。
"""
import math
from typing import Any, Dict, List, Optional, Tuple

import tactics as TC
from bond_devices import DECK_STRIP_Y, GAME_RECTS, TEAM_SLOTS_X

PULL = 0.18                # 拉彈弓的長度（和刷羈絆相同）

# 底部隊伍列「輪到誰」：輪到的那張卡會變大、蓋住上面那條橘色。每台的偵測帶在 bond_devices.PROFILES["deck_y"]。
# 2026-11-08 用示範的戰鬥畫面校正：iPhone 8 71 張、iPad 60 張，都依 1→2→3→4 正確輪替。


class RoundFailed(Exception):
    def __init__(self, why: str, kind: str = "failed", safe: bool = False) -> None:
        super().__init__(why)
        self.kind = kind
        self.safe = safe         # 確定輪到自己、只是找不到目標而停：沒有打輸，下次可以接著打


# ---------- 輪到誰 ----------
def deck_fractions(png: str, dev_name: str) -> List[float]:
    import numpy as np
    from PIL import Image
    a = np.asarray(Image.open(png).convert("RGB")).astype(int)
    H, W = a.shape[:2]
    x0, y0, x1, y1 = GAME_RECTS[dev_name]
    out = []
    for p, q in TEAM_SLOTS_X:
        xa, xb = int((x0 + (p + 0.04) * (x1 - x0)) * W), int((x0 + (q - 0.04) * (x1 - x0)) * W)
        m = np.concatenate([a[int((y0 + yy * (y1 - y0)) * H), xa:xb] for yy in DECK_STRIP_Y[dev_name]])
        ok = (m[:, 0] > 185) & (m[:, 1] > 150) & (m[:, 1] < 222) & (m[:, 2] < 110)
        out.append(float(ok.mean()))
    return out


def deck_slot(png: str, dev_name: str) -> Optional[int]:
    """輪到第幾張卡（1～4）；沒有卡浮起來（敵人回合、過場、球還在飛）回傳 None。"""
    fr = deck_fractions(png, dev_name)
    order = sorted(range(4), key=lambda i: fr[i])
    lo, second = fr[order[0]], fr[order[1]]
    # 差距門檻 0.35 → 0.28：2026-11-11 有 3 關卡片明明浮起來卻差 0.30～0.33，整關 10 分鐘沒出手
    # （例 [0.164, 0.627, 0.468, 0.649]）；3121 張留存畫面裡放寬後只多認出這 3 張
    if lo < 0.35 and second - lo >= 0.28:
        return order[0] + 1
    # 金框的卡（例如高階幫手）本來就只露出約三成橘色（2026-11-08 iPhone 8 卡在 [0.6, 0.67, 0.05, 0.28]）：
    # 浮起來的卡幾乎全被蓋住（< 0.11），就算第二低的只差 0.2 也算
    return order[0] + 1 if lo < 0.11 and second - lo >= 0.2 else None


# ---------- 拉法 ----------
AIM_FRESH_S = 2.5          # 上一發拉完這麼久之後看到的球位置才算數（之前球還在飛）


def pull_points(ux: float, uy: float, aspect: float) -> Tuple[Tuple[float, float], Tuple[float, float]]:
    """往畫面方向 (ux, uy)（單位向量，像素空間，y 往下）發射：從中間往反方向拉 PULL。出界就整條等比例縮短（方向不變）。"""
    ax, ay = 0.50, 0.45
    dx, dy = -ux * PULL / aspect, -uy * PULL
    k = 1.0
    for d, a in ((dx, ax), (dy, ay)):
        if d > 0:
            k = min(k, (0.94 - a) / d)
        elif d < 0:
            k = min(k, (0.06 - a) / d)
    return (ax, ay), (ax + dx * k, ay + dy * k)


def pull_deg(deg: float, aspect: float) -> Tuple[Tuple[float, float], Tuple[float, float]]:
    """畫面角度（0＝右、90＝正上）→ 拉弓的起點、終點。"""
    r = math.radians(deg)
    return pull_points(math.cos(r), -math.sin(r), aspect)


def semi_candidates(balls: Dict[int, Any], slot: int, aspect: float, enemies: Any = (),
                    route: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    """半自動的候選路線：每一條都有目標（這一回合看得到的隊友、最近的 3 個敵人、算得出來的反彈路線）。
    看不到自己的球就沒有候選，由使用者自己給角度。回傳 [{id, label, deg}]，角度是畫面角度；角度相同的只留第一個。"""
    out: List[Dict[str, Any]] = []
    if route:
        out.append({"id": "route", "label": "自動選路線", "deg": round(route["deg"]) % 360})
    if slot in balls:
        me = balls[slot]
        near = lambda q: ((q[0] - me[0]) * aspect) ** 2 + (q[1] - me[1]) ** 2
        for n in sorted((n for n in balls if n != slot), key=lambda n: near(balls[n])):
            deg = TC.direction(me, balls[n], aspect)
            if deg is not None:
                out.append({"id": f"ally{n}", "label": f"撞第 {n} 顆", "deg": round(deg) % 360})
        for k, e in enumerate(sorted(enemies, key=lambda e: near((e["x"], e["y"])))[:3], 1):
            deg = TC.direction(me, (e["x"], e["y"]), aspect)
            if deg is not None:
                out.append({"id": f"foe{k}", "label": "撞 BOSS" if e.get("boss") else f"撞第 {k} 近的小怪", "deg": round(deg) % 360})
    seen, uniq = set(), []
    for c in out:
        if c["deg"] not in seen:
            seen.add(c["deg"])
            uniq.append(c)
    return uniq


def semi_shot(dec: Any, aspect: float) -> Optional[Tuple[Tuple[float, float], Tuple[float, float], int]]:
    """半自動的決定 → 拉法（起點、終點、角度）。角度不是有限數字就回 None（不拉）。"""
    deg = dec.get("deg") if isinstance(dec, dict) else None
    if type(deg) not in (int, float) or not math.isfinite(deg):
        return None
    a, b = pull_deg(deg % 360, aspect)
    return a, b, round(deg % 360)
