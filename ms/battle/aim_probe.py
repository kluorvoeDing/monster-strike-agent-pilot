"""
找不到自己的球：拉弓不放手 → 看遊戲畫的瞄準箭頭 → 算出球心（2026-12-22 使用者指定的做法）。單人、連線、刷羈絆共用，呼叫端只用 step()。

一次探測＝手機上的 ~/bin/aimprobe（msctl/src/aimprobe.c）：按住戰場中央、往左或往右拉到底、拍兩張、**移回起點再放手**（遊戲當成取消，不發射），
約 0.5 秒（iPad、主手機沒有 aimprobe：錄影＋一次多點拖曳，約 4～5 秒，見 aim_film.py）；圖傳回 Mac 用 ms/battle/arrow.py 找箭頭。隔 CONFIRM_S 秒再看新畫面，確認還是同一回合、別的球都沒動，才把球心記進 Eyes
（來源 ARROW_SRC），之後照一般流程選目標、另外拉一次才發射。探測本身不發射；找不到箭頭（可能還不能拉）就照舊不射。

**「回起點放手＝取消」2026-12-22 實機驗過**（iPhone 8、XS 各 4 次），這兩台預設開（devices.AIM_PROBE；測試用環境變數 MS_AIM_PROBE）。
**實機驗證：MS_AIM_PROBE=verify**（iPad、主手機另外要 MS_AIM_PROBE_DEV 點名，見 devices.aim_probe_mode）：看得到自己的球時也探測（每回合一次、一次執行最多 VERIFY_MAX 次），日誌寫「驗證：…」＝箭頭算的球心和球號差多少、
探測後四顆球有沒有動；之後照一般流程發射。這台通過一次以前，找不到球也不用箭頭的位置發射。每次探測的四張圖都存在
.debug_captures/bond/<裝置>/*_probe_*.jpg（四張都是放手前拍的），放手後看的每張另存 *_probe_4after.png。

什麼時候才探測（全部成立）：這台有開；自己看畫面確定輪到第 k 顆（呼叫端已確認是自己的回合；連線「隊友互報」推的、刷羈絆還沒認出自己是第幾顆的不算）；
這一回合還沒拉過；連續 MISS_N 張、WAIT_S 秒都找不到；看得到至少 2 顆別的球而且最後兩張都沒動；這一回合開始不超過 LATE_S 秒；這一格的 SS 不是已啟動。
一回合最多 TRIES 次，第二次換反方向（箭尖頂到牆時第一次會算不準）。
任何「可能射出去了」的跡象（箭頭沒消失、別的球動了、馬上換人）→ 這台這次執行不再探測（OFF），這一發當成
已經拉過；只有之後連續兩張看到球停在探測前的原位，才照既有的「沒射出去」規則重拉（fired_at），不停整場。
"""
import math
import os
import time
from typing import Any, Callable, Dict, Optional, Tuple

from ms.battle import arrow as AR
from ms.battle import eyes as BE

WAIT_S, MISS_N = 1.5, 3
TRIES = 2
LATE_S = 18.0            # 一回合 30 秒：太晚就不探測，免得拉到換人之後（探測＋確認＋發射最多約 9 秒）
# iPad／主手機一次探測比較久（錄影、挑圖），看一張也要 1.6～2.5 秒：devices.IphoneUseDevice.aim_probe_late_s 另設
CONFIRM_S = 2.0          # 探測回來後至少隔這麼久拍的畫面才算「確認沒射出去」：聚能滿格放手時，箭頭和球會停在原地約 0.7 秒才飛
                         # （103615_007 錄影：放手 465 ms、球在 1165 ms 才動），太早看會把射出去當成取消。也要大於 aimprobe 最久的按壓 AP_CAP_MS 1.5 秒
FIRED_S = 8.0            # 探測後這麼久以內換人＝可能真的射出去了
STILL_U = 12.0           # 別的球和探測前差這麼多以內＝沒動（同 eyes.STILL 9 u，多留球號比對的抖動）
VERIFY_WAIT = 3
VERIFY_MAX = 4           # MS_AIM_PROBE=verify：一次執行每台最多驗證幾次
SELF_U = 30.0            # 探測後看到自己的球號，和箭頭算的球心差超過這麼多＝已經不在原位（箭頭誤差最大 14 u＋球號 8 u）
CONFIRM_N = 3            # 探測後最多再看幾張來確認
TWIN_U = BE.ELIM_TWIN_U  # 和自己這麼近的隊友＝疊在一起：不能當目標（方向沒有意義，也不是「撞到」）

VERIFIED: Dict[str, int] = {}      # 裝置 → verify 已經用掉幾次（每台各算各的）
PASSED: set = set()                # verify 通過過一次（球沒動、箭頭和球號一致）的裝置：還沒通過，verify 不拿箭頭的位置去發射
OFF: Dict[str, str] = {}  # 這次執行不再探測的裝置 → 原因


def usable(dev: Any) -> bool:
    from ms.core import devices as D
    return dev.name not in OFF and D.aim_probe_on(dev.name) and hasattr(dev, "aim_probe")


def _verify(name: str) -> bool:
    from ms.core import devices as D
    return D.aim_probe_mode(name) == "verify"


def off(name: str, why: str, log: Callable[[str], None]) -> None:
    OFF[name] = why
    log(f"[{name}] 看箭頭找球：{why}，這次執行不再探測")


def apart(me: Optional[int], balls: Dict[int, Any], src: Any, aspect: float) -> Dict[int, Any]:
    """自己的位置是看箭頭得到的：和自己疊在一起的隊友拿掉，不當目標、不算撞到（路線才不會挑出 0 距離的方向）。其他來源原樣回傳。"""
    if src != BE.ARROW_SRC or me not in balls:
        return balls
    x, y = balls[me][:2]
    d = lambda b: math.hypot((b[0] - x) * 750, (b[1] - y) * 750 / aspect)
    return {n: b for n, b in balls.items() if n == me or d(b) >= TWIN_U}


def fired_at(eyes: Any) -> Optional[Tuple[float, float]]:
    """step 回 "fired" 時，給 eyes.fired(k, at) 的「出手前球心」（不知道就 None）。有它，誤判成射出去時才能照既有規則（連續兩張都停在
    原位）再拉一次；沒有的話 eyes.ready 永遠不讓這顆重拉，單人會累計 NO_TURN_S 秒把整場停掉。"""
    p = getattr(eyes, "prober", None)
    return p.at if p else None


class Prober:
    """一個 Eyes 一個（一場）。"""

    def __init__(self) -> None:
        self.k: Any = None               # 這一回合輪到第幾顆（看到別顆才清掉）
        self.start = 0.0                 # 這一回合從哪一張開始
        self.t0, self.seen, self.n = 0.0, 0.0, 0
        self.tries, self.looks, self.said = 0, 0, False
        self.same = False                    # 第二次探測沿用第一次的方向（見 _wall）
        self.pend: Any = None            # 找到、還沒確認的球心 (x, y, 說明)
        self.sent: Any = None            # 還沒確認的那次探測：(放手時間, 第幾顆, 探測前別的球, 探測前自己的球或 None)
        self.at: Any = None              # 判成「可能射出去了」時，探測前的球心（fired_at）

    def _others(self, eyes: Any, k: int) -> Dict[int, Tuple[float, float]]:
        """這一張看到、和上一張比沒動的別的球；有一顆在動就回空的。"""
        out = {}
        for n, p in eyes.pos.items():
            if n == k or p[2] != eyes.seen_t or p[3] in BE.GUESS_SRC:
                continue
            q = eyes.prev.get(n)
            if not q or q[2] != eyes.last_t:
                continue
            if self._far(eyes, p, q) > STILL_U:
                return {}
            out[n] = (p[0], p[1])
        return out

    @staticmethod
    def _far(eyes: Any, p: Any, q: Any) -> float:
        return math.hypot((p[0] - q[0]) * 750, (p[1] - q[1]) * (eyes.game_h or 1334))

    def observe(self, eyes: Any) -> None:
        """Eyes.see 每張都呼叫（別人的回合呼叫端不會叫 step）：探測後很快就換人＝可能真的射出去了。"""
        if self.sent and eyes.slot is not None and eyes.slot != self.sent[1] and eyes.seen_t >= self.sent[0]:
            dt = eyes.seen_t - self.sent[0]
            if dt < FIRED_S:
                off(eyes.dev, f"探測第 {self.sent[1]} 顆後 {dt:.1f} 秒就換成第 {eyes.slot} 顆（可能射出去了）", eyes._say)
            self.sent = self.pend = None
        if eyes.slot is not None and eyes.slot != self.k:
            self.k = None                        # 確定換人：下次輪到（就算又是同一顆）是新的一回合

    def interrupted(self) -> None:
        """Eyes.interrupt（暫停、太久沒看）：下一次 step 當成新的一回合，重新計時、算次數（不然接回後不再探測，單人 40 秒就停整場）。
        還有沒確認的探測（sent）時不清：要先確認沒射出去。"""
        if not self.sent:
            self.k = None

    def step(self, dev: Any, eyes: Any, k: int, have: bool, log: Callable[[str], None], sure: bool) -> str:
        now = time.time()
        if k != self.k:                          # 新的一回合（observe 看到別顆會清掉 k）。只看 turn_id 不行：認不出一張又變回來也會加 1
            self.k, self.start, self.n, self.tries, self.looks, self.pend, self.said = k, eyes.turn_t, 0, 0, 0, None, False
            self.same = False
        if self.sent and self.sent[1] == k and eyes.fired_id != (k, eyes.turn_id):
            # 沒確認過之前不出手、不再探測（剛被關掉、這一張認不出輪到誰也一樣）
            if eyes.seen_t < self.sent[0] or (eyes.slot != k and now - self.sent[0] < FIRED_S):
                return "wait"                    # 還是探測前拍的畫面，或認不出輪到誰
            if eyes.slot == k:
                st = self._after(dev, eyes, k, log)
                if st:
                    return st
        if not usable(dev) or not sure or eyes.slot != k or eyes.fired_id == (k, eyes.turn_id):
            return ""
        verify, late = _verify(dev.name), getattr(dev, "aim_probe_late_s", LATE_S)
        if have:
            self.n = 0
            q = eyes.pos.get(k)
            from ms.core import devices as D
            again = dev.name not in PASSED or D.aim_probe_test(dev.name)      # iPad、主手機平常也要先驗：過一次就夠，不每場多花時間
            if (verify and again and self.tries == 0 and VERIFIED.get(dev.name, 0) < VERIFY_MAX and q and q[2] == eyes.seen_t
                    and q[3] not in BE.GUESS_SRC and now - self.start <= late and not self._armed(eyes, k)):
                others = self._others(eyes, k)
                if len(others) >= 2:
                    VERIFIED[dev.name] = VERIFIED.get(dev.name, 0) + 1
                    return self._probe(dev, eyes, k, others, (q[0], q[1]), log)
                self.looks += 1                  # 別的球要連續兩張沒動才能探測：先不出手，最多多看 VERIFY_WAIT 張
                if self.looks <= VERIFY_WAIT:
                    return "wait"
            return ""
        if not self.n:
            self.t0 = eyes.seen_t
        if eyes.seen_t != self.seen:
            self.seen, self.n = eyes.seen_t, self.n + 1
        if self.n < MISS_N or eyes.seen_t - self.t0 < WAIT_S or self.tries >= TRIES or now - self.start > late:
            return ""
        if verify and dev.name not in PASSED:
            if not self.said:
                self.said = True
                log(f"[{dev.name}] 看箭頭找球：找不到第 {k} 顆，但這台還沒驗證通過，verify 先不用箭頭的位置發射")
            return ""
        others = self._others(eyes, k)
        if len(others) < 2 or self._armed(eyes, k):
            return ""
        return self._probe(dev, eyes, k, others, None, log)

    def _after(self, dev: Any, eyes: Any, k: int, log: Callable[[str], None]) -> str:
        """探測之後的新畫面：確認沒有射出去。回 "wait"／"found"／"fired"，""＝確認沒射出去、但沒有球心（照舊往下找）。
        - 別的球動了，或這一張看到自己的球號、位置和（箭頭算的／探測前的）球心差超過 SELF_U → 射出去了。
        - 探測前看得到自己的球（verify）：一定要再看到它還在原位才算過；CONFIRM_N 張都看不到＝驗證失敗。
        - 沒讀到箭頭、探測前也看不到自己的球，現在卻看到了：要連續兩張在同一處。
        - 探測回來不到 CONFIRM_S 秒的畫面只能拿來判「射出去了」，不能拿來判「沒射出去」。每張都另存 *_probe_4after.png（放手後的證據）。"""
        try:
            dev.keep("probe_4after")
        except Exception:
            pass
        others, before = self.sent[2], self.sent[3]
        now = {n: eyes.pos[n] for n in others if n in eyes.pos and eyes.pos[n][2] == eyes.seen_t}
        me = eyes.pos.get(k)
        me = me if me and me[2] == eyes.seen_t and me[3] not in BE.GUESS_SRC else None       # 這一張真的看到球號
        ref = before or (self.pend[:2] if self.pend else None)
        if any(self._far(eyes, p, others[n]) > STILL_U for n, p in now.items()):
            return self._gone(eyes, "探測後別的球動了", log)
        if me and ref and self._far(eyes, me, ref) > SELF_U:
            return self._gone(eyes, f"探測後第 {k} 顆離原來的位置 {self._far(eyes, me, ref):.0f} u", log)
        if eyes.seen_t < self.sent[0] + CONFIRM_S:
            return "wait"                        # 太早：射出去的球也可能還沒開始動
        self.looks += 1
        q = eyes.prev.get(k)
        settled = me and (ref or q and q[2] == eyes.last_t and q[2] >= self.sent[0] and self._far(eyes, me, q) <= STILL_U)
        if len(now) < 2 or (before and not me) or (me and not settled) or eyes.turn_t >= eyes.seen_t:
            if self.looks < CONFIRM_N:
                return "wait"                    # 看得不夠清楚：再看幾張
            if before and not me:
                return self._gone(eyes, f"驗證失敗：探測後 {CONFIRM_N} 張都看不到第 {k} 顆，不能確認沒射出去", log)
            if me and not settled:
                return self._gone(eyes, f"探測後第 {k} 顆一直在動", log)
            self.pend = self.sent = None
            return ""
        pend, self.pend, self.sent, self.looks = self.pend, None, None, VERIFY_WAIT
        if me:
            log(f"[{eyes.dev}] 看箭頭找球：驗證：第 {k} 顆{me[3]} ({me[0]:.3f}, {me[1]:.3f})，"
                + (f"箭頭 ({pend[0]:.3f}, {pend[1]:.3f})，差 {self._far(eyes, pend, me):.0f} u" if pend else "沒讀到箭頭")
                + "；探測後看得到的球都沒動、還是同一回合")
            if before and pend:
                if self._far(eyes, pend, me) <= SELF_U:
                    PASSED.add(eyes.dev)
                else:
                    off(eyes.dev, f"箭頭算的球心和球號差超過 {SELF_U:.0f} u", log)
            return "found"                       # 這一張看到球號：用球號的
        if not pend:
            return ""
        # 記在這張截圖時間 − 1 ms（同 ONNX消除法）：之後真的看到球號一定蓋過它、不算「這張看到的」、不能拿來重拉
        eyes.add(k, pend[0], pend[1], eyes.seen_t - BE.ELIM_T_EPS, BE.ARROW_SRC)
        return "found"

    def _gone(self, eyes: Any, why: str, log: Callable[[str], None]) -> str:
        off(eyes.dev, f"{why}（可能射出去了）", log)
        self.at = self.sent[3] or (self.pend[:2] if self.pend else None)
        self.pend = self.sent = None
        return "fired"

    @staticmethod
    def _armed(eyes: Any, k: int) -> bool:
        """這一格的 SS 已啟動（GO!）：這時探測、取消會怎樣沒驗過，不探測。"""
        try:
            return eyes.hud is not None and eyes.hud.ss(k) == "armed"
        except Exception:
            return False

    @staticmethod
    def _keep(dev: Any, frames: Any) -> None:
        """四張圖存下來：驗證「回起點放手＝取消」、調門檻用。存不了不影響。"""
        try:
            from PIL import Image
            from ms.core import devices as D
            d = os.path.join(D.SHOT_DIR, dev.name)
            os.makedirs(d, exist_ok=True)
            for n, f in zip(("0base", "1hold", "2hold", "3back"), frames):
                Image.fromarray(f).save(os.path.join(d, f"{time.strftime('%m%d-%H%M%S')}_probe_{n}.jpg"), quality=92)
        except Exception:
            pass

    @staticmethod
    def _spot(dev: Any, frames: Any, p1: Any, p2: Any) -> Any:
        """箭頭有看到、但不能用來發射（STAYED）時的球心：只給 fired_at 判斷「球還在原位」。算不出來就 None（不重拉）。"""
        try:
            h, w = frames[0].shape[:2]
            g = AR.locate(frames[0], frames[1], *AR.pull_vec(p1, p2, w, h), dev.profile["field"])
            return g["x"] / AR.W_PT, g["y"] / (h * AR.W_PT / w)
        except Exception:
            return None

    @staticmethod
    def _wall(dev: Any, frames: Any, p1: Any, p2: Any) -> bool:
        """沒結果、但第一張按住的圖看得出箭頭大概在哪，而且這個方向的箭尖沒頂到邊緣、換邊一定頂到 → 第二次不要換邊
        （2026-12-23 03:07 iPad：球在 x 342／375，朝左可以、朝右箭尖會到 457）。只用來選方向，不當球心。"""
        try:
            h, w = frames[0].shape[:2]
            deg, L = AR.pull_vec(p1, p2, w, h)
            g = AR.locate(frames[0], frames[1], deg, L, dev.profile["field"])
            dx = L * math.cos(math.radians(deg))
            ok = lambda tip: AR.EDGE_PT <= tip <= AR.W_PT - AR.EDGE_PT
            return g["score"] >= AR.SCORE_MIN and ok(g["x"] + dx) and not ok(g["x"] - dx)
        except Exception:
            return False

    def _probe(self, dev: Any, eyes: Any, k: int, others: Dict[int, Any], before: Any,
               log: Callable[[str], None]) -> str:
        from ms.battle.loop import pull_deg
        old = eyes.pos.get(k)                    # 之前回合看過的位置只拿來選先往哪邊拉（箭尖離牆遠的那邊），不當球心
        first = 180 if old and old[0] > 0.6 else 0
        deg = first if self.tries == 0 or self.same else 180 - first
        self.tries, self.same = self.tries + 1, False
        p1, p2 = pull_deg(deg, dev.aspect())
        t = time.time()
        self.sent, self.looks = (t, k, others, before), 0
        frames, info = dev.aim_probe(p1, p2, f"看箭頭找第 {k} 顆（第 {self.tries} 次，箭頭朝{'右' if deg == 0 else '左'}；回起點才放手，不發射）")
        mode = info.get("mode")
        if mode in ("missing", "nodown", "badargs"):          # 沒碰螢幕
            off(dev.name, f"探測不能用（{mode} {info.get('err') or ''}）", log)
            self.sent = None
            return "wait" if before else ""      # verify：這一張已經舊了，看新的一張再照一般流程發射
        if mode == "skip":                       # 也沒碰螢幕，但只是這次不能送（前景不是遊戲、螢幕剛轉方向）：不關掉
            log(f"[{dev.name}] 看箭頭找球：這次沒有送出（{info.get('err') or ''}）")
            self.sent = None
            return "wait" if before else ""
        # ssh 逾時、斷線：手機上可能現在才在拉，最久按 1.6 秒＋滿格停 0.7 秒 → 比 CONFIRM_S 再多等 1 秒
        # iphone-use：拖曳回來就放手了（up_t），之後停錄影、挑圖的時間也算進 CONFIRM_S
        self.sent = (info.get("up_t") or time.time() + (1.0 if mode == "unknown" else 0.0), k, others, before)
        if mode == "unknown":
            off(dev.name, f"探測沒有回應（{info.get('err') or ''}）", log)
            return "wait"
        if mode != "ok" or not frames:
            log(f"[{dev.name}] 看箭頭找球：探測沒做完（{mode} {info.get('err') or ''}），這次沒有結果")
            return "wait"
        self._keep(dev, frames)
        got, why = AR.find(frames[0], frames[1:-1], frames[-1], p1, p2, dev.profile["field"])
        log(f"[{dev.name}] 看箭頭找球：第 {k} 顆 " + (f"球心 ({got['x']:.3f}, {got['y']:.3f})，{why}；再看一張確認沒射出去才用" if got else f"沒有結果（{why}）")
            + f"，共 {time.time() - t:.1f} 秒")
        if why == AR.STAYED:
            off(dev.name, "手指回到起點後箭頭還在，不能保證放手不會射出去", log)
            self.at = before or self._spot(dev, frames, p1, p2)
            return "fired"
        if got:
            self.pend = (got["x"], got["y"], why)
        else:
            self.same = self._wall(dev, frames, p1, p2)
        return "wait"


def step(dev: Any, eyes: Any, k: int, have: bool, log: Callable[[str], None], sure: bool = True) -> str:
    """輪到自己（第 k 顆）、不是重拉時，每張戰鬥畫面在「找球都找完了」之後呼叫一次。have：這一張已經有第 k 顆的位置。sure：確定是自己的回合。
    回 ""（照舊往下）、"wait"（這一張不要出手，看下一張）、"found"（球心記進 eyes 了，重新拿 balls）、
    "fired"（可能射出去了：當成已經拉過這一顆，不重拉）。關著的時候一定回 ""，什麼都不做。"""
    if not usable(dev) and not getattr(eyes, "prober", None):
        return ""
    if not getattr(eyes, "prober", None):
        eyes.prober = Prober()
    try:
        return eyes.prober.step(dev, eyes, k, have, log, sure)
    except Exception as e:
        off(dev.name, f"出錯（{type(e).__name__}: {e}）", log)
        p = eyes.prober
        if not p.sent or p.sent[1] != k:         # 沒有還沒確認的探測（沒碰過螢幕，或已經確認沒射出去）：照舊
            return ""
        p.at, p.sent, p.pend = p.sent[3], None, None
        return "fired"                           # 碰過螢幕、還沒確認：保守當成拉過
