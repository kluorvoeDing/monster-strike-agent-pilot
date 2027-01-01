"""
球能跑多遠（reach）：出手速度 × 每次碰敵人的損失 × 隨時間衰減的曲線。純計算，不碰手機，執行時只用 numpy。

    v(t) = V0[球] × Π loss（每碰一次敵人） × g(t)
    t＝出手後的張數（1/60 秒），扣掉碰撞停頓，**不重設**；g 是從錄影的「沒有碰撞的區段」學來的單調查表（assets/motion/motion.json）。

- g 的時間軸依速度帶伸縮：T = tk[球] × T1 × (V0/VR)^gamma × (S/V0)^r × (A/S)^q。S＝V0＋途中加上去的速度，A＝現在的振幅（扣掉衰減之後的速度），
  tk＝這顆球自己的修正（平常 0.9～1.1，發數少就往 1 靠）。所以 A/S 就是碰敵人剩下的比例（已經變慢的球停得稍早）、S/V0 是加速的比例（沒加速＝1）。
- 慢到 v_floor 之後用 v_floor 爬行，算出來的速度低於 v_stop 就停。
- 輸出是「路程的分布」和「停球區域」，不是一個確定的點。分布的寬度來自留出場次的實際誤差（「已知實際碰撞」的條件下），
  出手前還不知道會碰幾次，實際誤差會更大：呼叫端要用自己的模擬（很多條線）把碰撞次數的不確定加進來。
- 適用範圍只有 iPhone 7／8 的 lib_notrap 和羅亞錄影；重力、傳送、減速壁、加速板沒有資料。沒量過的球回 None，不猜速度。
- **Gate 0 沒過**（2027-01-01：貫通整發路程誤差 25.5%，門檻 15%）。25.5% 還偏樂觀：碰撞是從模型自己的殘差推的、加速處會對齊觀測值；
  換成不看模型的碰撞認法是 35.5%，不給加速（出手前不會知道）是 37.3%。
- 沒碰撞的曲線**只有約 78 u／張 的反射球過**；62～66 沒過（也都是反射球，每格只有 1～2 發）、
  42～47（貫通球）資料不足。貫通球的出手速度是 41～67，所以這條曲線對貫通球沒有保證。
- g 的兩個版本已經用完，不要再調 g；現在只能當「大概能跑多遠」的估計，不准拿來瞄準停球點。最新結果看 json 的 "gate"，評估：tools/eval_motion.py。
- 路程分布照球型有開關（json 的 "usable"）：反射的殘差混進追蹤或停球判定失敗的發，關掉，reach_samples 一律回 None。

單位：u＝寬 750 的像素；速度 u／張。球的鍵：「帳號代號/隊伍/第幾顆」，舊紀錄沒有隊伍的是「帳號代號/第幾顆」。
"""
import json
import os
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TABLE = os.path.join(HERE, "assets", "motion", "motion.json")
DEFAULT_LOSS = {"bounce": 0.8, "pierce": 0.6}     # 反射／貫通每碰一次敵人剩下的比例；牆和隊友是 1.0
X_MAX, X_N = 4.0, 4001                            # 查表的細格
QS = (10, 25, 50, 75, 90)


def ball_key(account: str, team: str, slot: int) -> str:
    """「A28」「隊伍3」1 → 「A28/隊伍3/1」；沒有隊伍就是「A28/1」。"""
    return "/".join([p for p in (account, team) if p] + [str(int(slot))])


class Motion:
    """一組表。d：motion.json 的內容（eval_motion 每一折也用同樣的格式）。"""

    def __init__(self, d: Dict[str, Any]) -> None:
        self.d = d
        g = d["g"]
        x, h = np.asarray(g["x"], float), np.asarray(g["h"], float)
        if len(x) < 3 or x[0] != 0 or h[0] != 0 or (np.diff(x) <= 0).any() or (np.diff(h) < 0).any():
            raise ValueError("g 的表要從 0 開始、x 遞增、h 不能變小")
        self.x = np.linspace(0, X_MAX, X_N)
        # 表的最後一格之後沒有資料：照冪次往外推（只影響已經很慢的尾巴）
        self.h = np.where(self.x <= x[-1], np.interp(self.x, x, h), max(h[-1], 1e-6) * (self.x / x[-1]) ** g.get("tail_p", 5.0))
        self.h = self.h + 1e-9 * self.x                         # 嚴格遞增，才能反查
        y = np.exp(-self.h)
        self.a = np.concatenate([[0], np.cumsum((y[1:] + y[:-1]) / 2)]) * (self.x[1] - self.x[0])
        self.p = d["clock"]
        self.floor, self.vstop = float(d["v_floor"]), float(d["v_stop"])

    # ---------- 查表 ----------
    def ball(self, ball: Any) -> Optional[Dict[str, Any]]:
        """ball：表上的鍵，或直接給 {"v0":…, "kind":…, "loss":…}。沒量過的回 None。"""
        b = self.d["balls"].get(ball) if isinstance(ball, str) else dict(ball)
        if not b or not b.get("v0"):
            return None
        loss = b.get("loss") or DEFAULT_LOSS[b["kind"]]
        return dict(b, loss=float(loss), v0=float(b["v0"]), tk=float(b.get("tk") or 1.0))

    def scale(self, b: Dict[str, Any], left: Any = 1.0, boost: Any = 1.0) -> Any:
        """這顆球（self.ball 的結果）的時間軸長度 T（張）。left＝A/S（碰敵人剩下的比例）、boost＝S/V0。"""
        p = self.p
        return b["tk"] * p["T1"] * (b["v0"] / p["VR"]) ** p["gamma"] * np.asarray(left, float) ** p["q"] * np.asarray(boost, float) ** p["r"]

    def H(self, x: Any) -> Any:
        return np.interp(x, self.x, self.h)

    def curve(self, ball: Any, t: Any) -> Any:
        """完全沒碰敵人時，第 t 張的速度是出手速度的幾倍。沒量過的球回 None。"""
        b = self.ball(ball)
        return None if b is None else np.exp(-self.H(np.asarray(t, float) / self.scale(b)))

    # ---------- 走一段 ----------
    def _leg(self, v: Any, t: Any, T: Any) -> Tuple[Any, ...]:
        """從速度 v、第 t 張開始，都不再碰東西：回 (振幅, 開始的 x, 開始爬行的 x, 停下的 x, 爬行前走多遠, 總共走多遠)。"""
        x1 = np.minimum(t / T, X_MAX)
        h1 = self.H(x1)
        lk = np.log(np.maximum(v, 1e-9)) + h1                     # 振幅的對數；振幅可能很大，用對數算
        xs = np.maximum(np.interp(lk - np.log(self.vstop), self.h, self.x), x1)
        xf = np.clip(np.interp(lk - np.log(self.floor), self.h, self.x), x1, xs)
        d1 = np.exp(lk) * T * (np.interp(xf, self.x, self.a) - np.interp(x1, self.x, self.a))
        return lk, x1, xf, xs, d1, d1 + self.floor * T * (xs - xf)

    def _walk(self, b: Dict[str, Any], marks: Any, factors: Any, by: str) -> Tuple[Any, Any]:
        """marks：(n, m) 每次碰撞的位置（by="dist" 累積路程、"time" 第幾張），由小到大、inf 補滿。factors：同形狀的速度倍率。
        回 (n,) 的總路程和停下的張數。停下之後的碰撞不算。"""
        marks, factors = np.asarray(marks, float), np.asarray(factors, float)
        n, m = marks.shape
        v0 = np.full(n, b["v0"])
        v, t, d = v0.copy(), np.zeros(n), np.zeros(n)
        A, S, live = v0.copy(), v0.copy(), np.ones(n, bool)
        for j in range(m + 1):
            T = self.scale(b, A / S, S / v0)
            lk, x1, xf, xs, d1, full = self._leg(v, t, T)
            k = marks[:, j] if j < m else np.full(n, np.inf)
            if by == "dist":
                go = np.maximum(k - d, 0.0)
                hit = live & (go < full)
                a = np.interp(x1, self.x, self.a) + np.where(hit, np.minimum(go, d1), 0) * np.exp(-lk) / T
                x = np.where(go <= d1, np.interp(a, self.a, self.x), xf + np.where(hit, go - d1, 0) / (self.floor * T))
            else:
                x = np.maximum(np.where(np.isfinite(k), k, 0) / T, x1)
                hit = live & (k / T < xs)
                xc = np.minimum(x, xf)
                go = np.exp(lk) * T * (np.interp(xc, self.x, self.a) - np.interp(x1, self.x, self.a)) + self.floor * T * np.maximum(x - xf, 0)
            end = live & ~hit
            d = np.where(end, d + full, np.where(hit, d + np.where(hit, go, 0), d))
            t = np.where(end, np.maximum(xs * T, t), np.where(hit, x * T, t))
            if j < m:
                f = np.where(hit, factors[:, j], 1.0)
                u = np.where(hit, np.exp(lk - self.H(x)), v)                # 爬行中也用算出來的速度，不會因為碰一下反而走更遠
                v, A, S = u * f, A * f, S + u * np.maximum(f - 1, 0)
            live = hit
            if not live.any():
                break
        return d, t

    def _args(self, b: Dict[str, Any], marks: Any, factors: Any) -> Tuple[Any, Any]:
        k = np.asarray(marks, float)
        k = k[None] if k.ndim == 1 else k
        f = np.full(k.shape, b["loss"]) if factors is None else np.broadcast_to(np.asarray(factors, float), k.shape)
        if np.isnan(k).any() or (k < 0).any() or (np.isfinite(k[:, 1:]) & (k[:, 1:] < k[:, :-1])).any() or (np.isinf(k[:, :-1]) & np.isfinite(k[:, 1:])).any():
            raise ValueError("碰撞位置要由小到大、不能是負的，後面用 inf 補滿")
        if not (f > 0).all():
            raise ValueError("速度倍率要大於 0")
        return k, f

    # ---------- 給外面用的 ----------
    def reach(self, ball: Any, contact_distances: Any, factors: Any = None) -> Optional[Any]:
        """每條線的中心估計路程 (n,)。contact_distances：(n, m) 或 (m,)，每次碰敵人時已經走了多遠，由小到大、inf 補滿。
        factors：每次的速度倍率（預設用這顆球的 loss；加速可以給大於 1）。沒量過的球回 None。
        **不是分布的中位數**：沒算途中的加速，貫通型實際的中位數長約兩成（json 的 resid）。要分布請用 reach_samples（目前只有貫通型有）。"""
        b = self.ball(ball)
        if b is None:
            return None
        return self._walk(b, *self._args(b, contact_distances, factors), "dist")[0]

    def reach_by_time(self, ball: Any, contact_frames: Any, factors: Any = None) -> Optional[Any]:
        """同 reach，但碰撞給的是第幾張（扣掉停頓）。評估錄影用。"""
        b = self.ball(ball)
        if b is None:
            return None
        return self._walk(b, *self._args(b, contact_frames, factors), "time")[0]

    def usable(self, kind: str) -> bool:
        """這種球型的路程分布能不能用：要明確寫 true 才算，沒寫就是不能用。能用也只是很寬的範圍，不是瞄準用的。"""
        return ((self.d.get("usable") or {}).get(kind) or {}).get("ok") is True

    def reach_samples(self, ball: Any, contact_distances: Any, rng: Any, per: int = 32, factors: Any = None) -> Optional[Any]:
        """(n, per)：路程的分布＝中心估計 × 從「留出場次的 真實／預測」抽的倍率。
        沒量過的球、或 json 的 usable 沒有明確寫這種球型可以用（現在反射是關的）→ 回 None，呼叫端不能自己補一個分布。"""
        b = self.ball(ball)
        if b is None or not self.usable(b["kind"]):
            return None
        c = self.reach(ball, contact_distances, factors)
        r = np.asarray(self.d["resid"][b["kind"]], float)      # 等距分位數
        return c[:, None] * np.interp(rng.random((len(c), per)), np.linspace(0, 1, len(r)), r)


def at(path: Sequence[Sequence[float]], s: Any) -> Any:
    """折線 path 上走了 s 的位置 (…, 2)；超過就是終點。"""
    p = np.asarray(path, float)
    c = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(p, axis=0).T))])
    return np.stack([np.interp(s, c, p[:, 0]), np.interp(s, c, p[:, 1])], -1)


def stop_region(path: Sequence[Sequence[float]], samples: Any, r: float = 80.0) -> Optional[Dict[str, Any]]:
    """停球區域：把路程分布放到路線上。回 {"reach": {分位數: 路程}, "points": 每個樣本的位置, "box80": (x0, y0, x1, y1),
    "within": 離「最密的樣本」r 以內的比例, "past_end": 比路線還長的比例, "certain": False}。
    past_end 大代表路線給得不夠長，這些樣本都堆在終點，不能當成會停在那裡。samples 是 None（沒有分布）就回 None。"""
    if samples is None:
        return None
    s = np.asarray(samples, float).ravel()
    pts = at(path, s)
    p = np.asarray(path, float)
    total = float(np.hypot(*np.diff(p, axis=0).T).sum())
    q = pts if len(pts) <= 400 else pts[np.linspace(0, len(pts) - 1, 400).astype(int)]
    near = (np.hypot(*(q[:, None] - q[None]).transpose(2, 0, 1)) <= r).mean(1)
    lo, hi = np.percentile(pts, [10, 90], axis=0)
    return {"reach": {k: float(np.percentile(s, k)) for k in QS}, "points": pts, "box80": (float(lo[0]), float(lo[1]), float(hi[0]), float(hi[1])),
            "within": float(near.max()), "past_end": float((s > total).mean()), "certain": False}


_CACHE: List[Any] = []


def load(path: str = TABLE) -> Motion:
    """讀表（預設的那份只讀一次）。"""
    if path == TABLE and _CACHE:
        return _CACHE[0]
    with open(path, encoding="utf-8") as f:
        m = Motion(json.load(f))
    if path == TABLE:
        _CACHE.append(m)
    return m


def reach(ball: Any, contact_distances: Any, factors: Any = None) -> Optional[Any]:
    """load().reach(…) 的捷徑（同樣不是分布的中位數，見 Motion.reach）。"""
    return load().reach(ball, contact_distances, factors)
