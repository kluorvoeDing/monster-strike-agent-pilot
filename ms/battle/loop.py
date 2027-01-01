"""
共用戰鬥 helper 與單人戰鬥主迴圈（2026-12-06 抽出 helper、2026-12-07 抽出 play_stage；函式本體與常數逐字不變）。

單人（farm_training／farm_event）、連線（farm_coop）、刷羈絆（farm_bond）共用：
輪到誰的橘色條（deck_slot）、拉法（pull_points／pull_deg）、半自動候選（semi_candidates／semi_shot）、
一關失敗的例外（RoundFailed）、出手後多久的球位置才算數（AIM_FRESH_S）。

單人主迴圈 play_stage／_play_stage（訓練冒險、活動冒險、書庫）也在這裡。訓練冒險專屬的東西用參數注入：
停止判斷（stopped_fn）、日誌（log_fn）、畫面模組（screens）、一關上限（timeout_s）都由呼叫端明確傳入，
farm_training.play_stage 是綁上訓練冒險預設值的薄包裝。STOP（危險畫面 fatal 時 set）和接回用的 eyes 檔位置
（EYES_DIR／eyes_file／last_eyes_file）放在這裡，farm_training re-export，兩邊是同一個物件。
tools/test_battle_rules.py 直接檢查這個檔的原始碼、tools/mutate_battle.py 對它做突變測試。
這個模組不可 import farm_training（不能有循環依賴）。
"""
import hashlib
import math
import os
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from ms.core import runner as R
from ms.battle import aim_probe as AP
from ms.battle import eyes as BE
from ms.battle import friend_trial as FT
from ms.battle import gauge as GA
from ms.battle import view as V
from ms.core import devices as D
from ms.screens import common as S
from ms.battle import shot_log
from ms.battle import tactics as TC
from ms.battle import smart as SM
from ms.battle import ss as SSM
from ms.battle import tap_guard as TG
from ms.screens import training as T
from ms.core.devices import DECK_STRIP_Y, GAME_RECTS, TEAM_SLOTS_X, Device

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # 專案根（和 farm_training 的 HERE 相同）
EYES_DIR = os.path.join(_ROOT, ".debug_captures", "eyes")      # 打到一半時記住的卡面和球的樣子（接回用）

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


# 全自動 SS 的「BOSS 戰」判定 ss_boss 搬到 ms/battle/ss.py（所有戰鬥腳本共用）；loop.ss_boss 是同一個函式
ss_boss = SSM.ss_boss


# ---------- 單人主迴圈（2026-12-07 從 farm_training.py 搬來） ----------
SHOT_MS = 160
RESHOOT_S = 8.0            # 拉完這麼久還是同一顆球的回合：當作沒射出去，再拉一次
NO_BASIS_S = 40.0          # 確定輪到自己，卻這麼久都找不到有依據的目標：停下來（不亂射，也不等到逾時）
NO_TURN_S = 90.0           # 戰鬥中這麼久都認不出輪到誰（或出手後一直確定不了球停了沒）：停下來。友情技、SS 動畫可能要三、四十秒，所以留長一點
LOOK_MAX_S = 5.0           # 兩張戰鬥畫面之間最多算這麼多秒到上面兩個時間（中間可能在處理別的事）
ZOOM_S = 2.5               # 讀不到自己的球時，隔多久放大再辨識一次
ELIM_NOTE = f"（位置：{BE.ELIM_SRC}）"   # 出手的球位置是 ONNX消除法 推的：why 加這段（shots.jsonl 的 why／src 都查得到；連線、刷羈絆共用）
ROUND_TIMEOUT_S = 600
# iOS 主畫面：等遊戲開起來的時間不算進這一關（重設計時），但一場累計最多這麼多張；超過就不再重設，讓一關的總時限照常走完。
# 主畫面和別的畫面輪流出現（遊戲一直閃退）時，「連續」張數每次都歸零，沒有這個上限兩邊都不會停（2026-12-14）。
# 35＝「連續一直是主畫面」本來就會停的那一張（下面 home_n > 30 而且是 5 的倍數），所以只有主畫面時行為不變；
# 日誌裡正常的一次重開是 5 張（12/08 09:49、11/24 09:04、11/19 02:38）。training.log 11/20 19:20～19:22 iPhone 7 曾在同一關出擊前
# 重開 8 次（約 40 張主畫面），那種也不會被誤停：超過上限只是不再重設，從最後一次重設起還有一整段總時限，按下出擊又會重新起算。
HOME_RESET_MAX = 35
# 每一發打什麼由 tactics.choose 決定：一定要有畫面上看得到的目標。2026-12-01 移除輪流角度和盲射
# （training.log 共 22,348 次拉弓：22,013 次照輪流角度，另外 335 次是認不出輪到誰就拉；裡面包含重拉，不等於實際發射數）。

STOP = threading.Event()


def solo_eyes(dev_name: str, log_fn: Any) -> Any:
    """單人用的 Eyes：ONNX消除法的日誌（Eyes._say，訊息自己帶 [裝置]）寫進這個流程的日誌 log_fn，不是 print。"""
    e = BE.Eyes(dev_name, GAME_RECTS[dev_name])
    e.solo = True
    e.log = log_fn
    return e


def elim_used(src: Any) -> bool:
    """這顆球的位置是推出來的（ONNX消除法、看箭頭；BE.GUESS_SRC）：出手要在 why 註明（pos_note），也要再放大辨識一次看能不能蓋過它。"""
    return src in BE.GUESS_SRC


def pos_note(src: Any) -> str:
    """出手的球位置是推出來的：why 後面加的說明；直接看到球號的回空字串。"""
    return ELIM_NOTE if src == BE.ELIM_SRC else f"（位置：{src}）" if elim_used(src) else ""


def real_seen(balls: Dict[Any, Any], srcs: Dict[str, Any]) -> Dict[Any, Any]:
    """shots.jsonl 的 seen／after.balls 只放真的看到的球：拿掉 ONNX消除法推出來的（srcs：{"第幾顆": 來源}）。
    出手用的位置照樣寫在 balls，來源寫在 src（單人、連線、刷羈絆共用）。"""
    return {n: v for n, v in balls.items() if not elim_used(srcs.get(str(n)))}


# ---------- 一關 ----------
def same_name(shown: str, name: str) -> bool:
    fix = lambda t: S.norm(t).upper().replace("O", "0").replace("I", "1").replace("L", "1")
    return bool(shown) and bool(name) and fix(shown) == fix(name)


def eyes_file(dev: Device, mem_acc: Dict[str, Any]) -> str:
    """這個帳號打到一半時，記住的卡面和球的樣子（接回時用）。沒有 key（不知道是哪個帳號）就是空字串，不存。"""
    key = mem_acc.get("key")
    return os.path.join(EYES_DIR, f"{dev.name}_{hashlib.sha1(key.encode()).hexdigest()[:10]}.pkl") if key else ""


def last_eyes_file(dev: Device, mem_acc: Dict[str, Any]) -> str:
    """這個帳號上一場打完時記住的卡面和球的樣子（開新的一場時，卡面對上的格沿用；battle_eyes.Eyes.carry）。"""
    p = eyes_file(dev, mem_acc)
    return p[:-4] + "_last.pkl" if p else ""


def play_stage(dev: Device, mem_acc: Dict[str, Any], my_name: str, *, screens: Any,
               timeout_s: float, stopped_fn: Any, log_fn: Any,
               paused_fn: Any = None, on_shot: Any = None, semi_fn: Any = None) -> str:
    """從目前畫面打一關到回主選單。回傳 done / no_new；打輸、出錯丟 RoundFailed。
    screens：畫面模組（classify(items)、step(screen, items, mem)）：訓練冒險 training_screens；活動冒險（farm_event.py）傳 event_screens。
    stopped_fn：停止判斷；log_fn：日誌。這四個都要呼叫端明確傳（訓練冒險的預設值在 farm_training.play_stage 包裝裡）。
    mem_acc 的打法設定（沒有就是撞最近的隊友）：aim（見 tactics.AIMS）、aim_slot、lucifer_slots、
    shot_ms（拉多久；gauge 沒開時用）、gauge（True＝聚能：總按壓照這台的設定、每一發放手後截一張驗證，見 ms/battle/gauge.py；
    farm_event 打開，訓練冒險不開）、ss（BOSS 戰自動放 SS，只有量過位置的裝置會放）。
    每一發都由 tactics.choose 決定：沒有有依據的目標就不射；確定輪到自己卻 NO_BASIS_S 秒都找不到目標、
    或 NO_TURN_S 秒都認不出輪到誰，就停下來寫明原因（2026-12-01 移除輪流角度和盲射）。
    paused_fn：回 True 就暫停（只在出手前檢查）；on_shot(info)：每一發出手前呼叫（指揮艙進度用）。
    semi_fn：半自動。輪到出手時每張畫面呼叫 semi_fn({turn, slot, cands, balls, labels, png})：回 None＝還在等（不拉、
    等的時間不算進這一關）；回 {"deg": 角度}＝照這個角度拉；回 {"skip": True}＝使用者自己在手機上打了，這一回合不拉。
    turn 在「輪到的球換了」時才會變，所以舊回合的決定對不上號就不會被用到（出手前一定是剛看過畫面、還是同一顆球）。"""
    log_ = log_fn
    target = mem_acc.get("target") or {}
    team = lambda: {"team": str(target.get("team") or "").strip()}      # 關卡指定的隊伍（隊伍頁核對過才會出擊）
    late = bool(mem_acc.get("team_late"))         # 神殿用當下選好的隊伍：走到隊伍頁才知道，開始紀錄等第一發才寫
    rec = shot_log.Recorder(dev, target.get("id") or "training", 1, log_, late=team if late else None,
                            meta={"mode": "semi" if semi_fn else "auto", "aim": TC.normalize_aim(mem_acc.get("aim"))[0],
                                  "account": mem_acc.get("key") or "",        # 帳號：球型跟著帳號的隊伍走（compare_film 用）
                                  **({} if late else team())})
    mem: Dict[str, Any] = {"tried": mem_acc.setdefault("tried", []), "acc": mem_acc,
                           "resume_risk": mem_acc.get("resume_risk", False),
                           "dev": dev.name}      # 底部分頁回主選單的點擊位置每台不同（S.home_tab／tab_bar）
    try:
        return _play_stage(dev, mem_acc, mem, rec, my_name, screens, timeout_s, stopped_fn, log_, paused_fn, on_shot, semi_fn)
    finally:
        rec.close("過關" if mem.get("cleared") else "打輸" if mem.get("defeated") else "沒有打完", quest=mem.get("stage") or "")
        if mem.get("hud_gate"):
            mem["hud_gate"].summary()        # 看畫面計時：這一場全文辨識 vs 只看隊伍列的中位 ms、跳過比例（BE.HudGate）
        if (mem.get("cleared") or mem.get("defeated")) and os.path.exists(eyes_file(dev, mem_acc)):
            # 打完了：不能拿去接回下一場；改名留給下一場開打時，卡面對上的格沿用球的樣子（2026-12-06）
            os.replace(eyes_file(dev, mem_acc), last_eyes_file(dev, mem_acc))


def battle_rec(dev: Any, eyes: Any, items: List[Dict[str, Any]], mem: Dict[str, Any], battle: Optional[int]) -> Optional[int]:
    """紀錄用的 BATTLE 數字：看得到 BATTLE 字、數字沒讀到時才補（iPhone XS 讀不到「1」，「4」也常讀不到）。
    自己按出擊、還沒人射過＝1；其他每回合最多把這張截圖那一小塊放大辨識一次。不可以拿來決定怎麼出手。"""
    if battle is not None or not BE.battle_label(items):
        return battle
    if mem.get("wave_fresh") and eyes.fresh:
        return 1
    if eyes.slot is None or eyes.n < 2:
        return None
    key = (eyes.round, eyes.slot)
    if (mem.get("battle_zoom") or (None,))[0] != key:
        mem["battle_zoom"] = (key, None)
        try:
            mem["battle_zoom"] = (key, BE.battle_zoom(dev.last_png, items, GAME_RECTS[dev.name]))
        except Exception:
            pass                             # 只少一個紀錄用的數字
    return mem["battle_zoom"][1]


def _play_stage(dev: Device, mem_acc: Dict[str, Any], mem: Dict[str, Any], rec: Any, my_name: str, screens: Any,
                timeout_s: float, stopped_: Any, log_: Any, paused_fn: Any, on_shot: Any, semi_fn: Any) -> str:
    target = mem_acc.get("target") or {}
    aim, note = TC.normalize_aim(mem_acc.get("aim"))
    if note:
        log_(f"[{dev.name}] {note}")
    mem_acc.setdefault("no_open_tap", not dev.can_switch)   # 不能自己開遊戲的裝置（主手機、iPad）：認不出的畫面不當開場動畫點
    t0 = time.time()
    last_key, same, unknown = None, 0, 0
    last_tap, same_tap, last_tap_t = None, 0, 0.0
    guard = TG.TapGuard()               # 連點沒進展即停：同一點第 5 次、兩點交替第 5 輪（screen 沒換）就停（ms/battle/tap_guard.py）
    fired_slot, fired_t = None, 0.0
    ss_slot = None                      # 這一回合已點過 SS 的那顆（重拉時不再點；新的回合＝不是 again 就清掉，見 ss.repeat）
    eyes = solo_eyes(dev.name, log_)
    SSM.reset(dev.name)                 # SS 連續兩張確認的 hud 紀錄：每一場重來，上一場的不能拿來配對
    # 「在戰鬥中、可以出手卻沒出手」累計了幾秒：認不出輪到誰（lost_s）、找不到有依據的目標（stuck_s）。
    # 真的出手或確定換人才歸零，偶爾認不出一張不會歸零；暫停、載入、過場、等使用者選擇都不算（2026-12-01 審查）。
    lost_s = stuck_s = zoom_t = battle_prev = 0.0
    idle_slot = None                    # 這段累計是哪一顆的
    settle = dev.settle
    pacer = R.Pacer(dev.name, dev.settle, adaptive=dev.cheap_look)
    # 戰鬥中省全文辨識（2026-12-13，BE.HudGate）：只有越獄機、hud 開著才會跳過；MS_USE_HUD_ONNX=0 每張照舊 dev.look()
    gate = mem["hud_gate"] = BE.HudGate(dev, log_, "solo")

    def save_eyes() -> None:
        """多記到東西、射過、暫停過就存一次：中斷、當掉都能接回。存不了不影響戰鬥。"""
        path, now_ = eyes_file(dev, mem_acc), (len(eyes.turns.art), eyes.tracker.seen_key(), eyes.fresh, bool(eyes.old),
                                                eyes.round, eyes.round_slot, eyes.acted)
        gone = sorted(eyes.tracker.dropped - set(mem.get("carry_dropped", ())))
        if gone:
            mem["carry_dropped"] = sorted(eyes.tracker.dropped)
            log_(f"[{dev.name}] 上一場沿用的第 {'、'.join(map(str, gone))} 顆樣子和這一場確認的不一樣，已經丟掉（用這一場的）")
        if path and now_ != mem.get("eyes_saved"):
            mem["eyes_saved"] = now_
            try:
                eyes.save(path)
            except Exception as e:
                log_(f"[{dev.name}] 卡面和球的樣子存不了（不影響戰鬥）：{e}")

    while not stopped_():
        # 已經過關（看到結算）就多給 3 分鐘收尾：結算、升階、回主選單（2026-11-21 19:32 iPhone 8 過關後在
        # 升階畫面剛好滿 10 分鐘，整關被丟掉、不存回）
        if time.time() - t0 > timeout_s + (180 if mem.get("cleared") else 0):
            dev.keep("timeout")
            raise RoundFailed(f"一關超過 {timeout_s / 60:.0f} 分鐘還沒打完")
        t_cap = time.time()
        items = gate.look(t_cap)
        if items is None:
            continue                       # 這一張只看了隊伍列（四張都在原位、沒變、hud 有把握）：什麼都不做，看下一張（BE.HudGate）
        screen = screens.classify(items)
        gate.seen(screen)
        guard.observe(screen)              # screen 名稱換了＝有進展（含等待畫面）：連點歷史清空
        if screen != "battle":
            eyes.away()            # 位置和輪次重新看，不能沿用離開前的
            battle_prev = 0.0
        if screen == "home" and my_name and not mem_acc.get("name_ok"):
            shown = S.header_name(items, dev.name)
            if shown and same_name(shown, my_name):
                mem_acc["name_ok"] = True
            elif shown:
                mem_acc["name_bad"] = mem_acc.get("name_bad", 0) + 1
                if mem_acc["name_bad"] >= 4:
                    dev.keep("wrong_account")
                    raise RoundFailed(f"登入的帳號不是 {my_name}（畫面是 {shown}）")
        if screen == "ios_home":
            # 切換帳號時手機剛好鎖著，遊戲沒開到前景，腳本就一直停在 iOS 主畫面（2026-11-10 A02 等了 9 分鐘）：
            # 等待的時間不算進這一關，每 5 張主畫面就用 uiopen 再開一次遊戲（ssh 指令，不是點擊）
            mem["home_all"] = mem.get("home_all", 0) + 1         # 這一場累計（不歸零）
            if mem["home_all"] <= HOME_RESET_MAX:
                t0 = time.time()
            elif mem["home_all"] == HOME_RESET_MAX + 1:
                log_(f"[{dev.name}] 這一場已經 {HOME_RESET_MAX} 次看到 iOS 主畫面，之後的時間照算，到時限就停")
            mem["home_n"] = mem.get("home_n", 0) + 1
            if mem["home_n"] % 5 == 0 and dev.can_switch:
                if mem["home_n"] > 30:
                    dev.keep("home")
                    raise RoundFailed("遊戲重開了好幾次還是停在 iOS 主畫面")
                log_(f"[{dev.name}] 停在 iOS 主畫面，重新開遊戲（uiopen）")
                dev.launch_game()
            if not dev.can_switch and mem["home_n"] > 10:
                raise RoundFailed("停在 iOS 主畫面：遊戲沒開（這台腳本不會自己開遊戲）")
        else:
            mem["home_n"] = 0
        act = screens.step(screen, items, mem)
        gate.arm(screen == "battle" and act["kind"] == "shoot")    # 下一張可以先只看隊伍列（不是戰鬥、已過關等結算就每張全文辨識）

        key = (screen, "".join(sorted(S.norm(i["text"]) for i in items if i["y"] > 0.15))[:200])
        same = same + 1 if key == last_key else 0
        last_key = key
        pacer.looked(key)
        unknown = unknown + 1 if screen in ("unknown",) else 0
        if screen != "menu_other":
            mem.pop("menu_other_n", None)        # 「其他選單頁停太久」要連續才算（2026-12-02 審查：原本整場累計）
        if screen in ("unknown", "menu_other") and same == 0:
            dev.keep(screen)
        if unknown >= 20:
            dev.keep("unknown")
            raise RoundFailed("連續 20 次認不出畫面")
        if (screen == "blank" and same >= 20 and last_tap is None and dev.can_switch
                and mem.get("blank_relaunch", 0) < 1):
            # 換帳號後遊戲一直黑畫面、一下都還沒點（2026-11-22 19:45 iPhone 7 A32、B01 連續兩個帳號黑屏到判卡住）：
            # 先關掉遊戲重開一次（ssh 指令，不是點擊），還是黑才算失敗
            mem["blank_relaunch"] = mem.get("blank_relaunch", 0) + 1
            dev.keep("blank_relaunch")
            log_(f"[{dev.name}] 開遊戲後一直黑畫面，關掉重開一次")
            dev.kill_game()
            time.sleep(2)
            dev.launch_game()
            same, last_key, t0 = 0, None, time.time()
            time.sleep(5)
            continue
        if same >= 40 and screen not in ("battle", "loading", "ios_home"):
            dev.keep("stuck")
            raise RoundFailed(f"畫面卡住（{screen}）")

        kind = act["kind"]
        if kind in ("stop", "lost"):
            dev.keep(kind)
            if act.get("fatal"):
                STOP.set()
            raise RoundFailed(act["why"], kind="lost" if kind == "lost" else ("fatal" if act.get("fatal") else "failed"))
        if act.get("keep"):
            dev.keep(act["keep"])
        if kind in ("done", "no_new"):
            log_(f"[{dev.name}] {act['why']}" + (f"（{mem.get('stage')}，{mem.get('shots', 0)} 發，{round(time.time() - t0)} 秒"
                                                  + (f"，{shot_log.summary_text(rec.counts)}" if rec.counts else "")
                                                  + "）" if kind == "done" else ""))
            return kind
        if kind == "tap":
            tk = (screen, round(act["x"], 2), round(act["y"], 2), act["why"])
            if tk == last_tap and time.time() - last_tap_t < 2.5:
                time.sleep(0.3)
                continue
            same_tap = same_tap + 1 if (tk == last_tap and same > 0) else 0
            last_tap = tk
            if same_tap >= 5 and not act["why"].startswith(("開場動畫", "結算")):
                dev.keep("same_tap")
                raise RoundFailed(f"同一個位置點了 5 次畫面都沒變（{act['why']}）")
            loop_why = guard.check(screen, act["x"], act["y"], act["why"])
            if loop_why:
                dev.keep("tap_loop")
                raise RoundFailed(loop_why)
            dev.tap(act["x"], act["y"], act["why"])
            last_tap_t = time.time()
            T.note_forward(act["why"], mem, last_tap_t)
            if "重開中斷" in act["why"]:
                got = eyes.load(eyes_file(dev, mem_acc), last_tap_t)    # 接回打到一半的關卡：位置和輪次都重新看
                mem.pop("wave", None)       # 接回：不知道打到第幾關，第一個讀到的 BATTLE 數字照收（BE.wave_step）
                mem.pop("wave_fresh", None)
                log_(f"[{dev.name}] 接回中斷的關卡：{got or '沒有上次記住的樣子'}")
            if act["why"].startswith("選擇隊伍：出擊"):
                eyes.start(last_tap_t)
                mem["wave"], mem["wave_fresh"] = 1, True     # 自己按出擊的新一場從 BATTLE 1 開始：之後只收 +1、+2（BE.wave_step）
                if os.path.exists(eyes_file(dev, mem_acc)):
                    os.remove(eyes_file(dev, mem_acc))      # 開新的一場：上一場記的不能用
                if last_eyes_file(dev, mem_acc) and os.path.exists(last_eyes_file(dev, mem_acc)):
                    got = eyes.carry(last_eyes_file(dev, mem_acc))
                    if got:
                        log_(f"[{dev.name}] {got}")
                t0 = last_tap_t     # 10 分鐘從出擊開始算；之前在選單兜圈的時間不算進這一關（2026-11-09 打 2 分鐘就被判逾時）
            time.sleep(pacer.tapped(act["why"], key))
        elif kind == "swipe":
            dev.drag(act["from"], act["to"], act.get("ms", 500), act["why"])
            time.sleep(settle + 0.8)
        elif kind == "shoot":
            now = time.time()
            if dev.name == "main16pm":
                time.sleep(0.4)          # 主手機走 iphone-use 截圖：戰鬥中不要連續截（會發燙）；其他裝置照原本的節奏
            if paused_fn and paused_fn():
                time.sleep(1.0)
                t0 += time.time() - mem.get("pause_t", now)      # 暫停的時間（含看畫面）不算進這一關，也不算「沒出手」的時間
                mem["pause_t"] = time.time()
                eyes.interrupt()             # 暫停時使用者可能自己打過：之前看到的球和輪次都不能用
                mem.pop("battle_zoom", None)
                save_eyes()
                battle_prev = 0.0
                gate.arm(False)              # 暫停中每張照舊全文辨識（不空轉截圖）
                continue
            if "pause_t" in mem:
                t0 += time.time() - mem.pop("pause_t")       # 最後一次看畫面的時間
            strip = None
            try:
                strip = deck_slot(dev.last_png, dev.name) if dev.last_png else None
            except Exception as e:
                mem.setdefault("strip_err", log_(f"[{dev.name}] 橘色條讀不到：{e}") or True)
            battle = BE.battle_no(items)            # 這張讀到的（紀錄照原樣寫）
            # 換算過的波次：讀不到 None、不合理（變小、跳太多）沿用目前這一波；開場、收圖、友情試打都用這個（BE.wave_read）
            # 新的一場還沒有人射過（eyes.fresh；射過、中斷、兩張不像開場都會關掉）：波次不可能變，目前波次不動
            mem["wave"], wave = BE.wave_read(mem.get("wave"), battle, hold=bool(mem.get("wave_fresh")) and eyes.fresh)
            SM.dw_ctx(target, items, mem, dev, shooting=False)      # 關卡有 dw_damage：記住這張的 HP 數字（沒有就什麼都不做）
            slot = eyes.see(dev.last_png, items, t_cap, strip, wave=wave)
            save_eyes()
            battle = battle_rec(dev, eyes, items, mem, battle)      # 從這裡起只寫進紀錄；出手判斷用上面的 wave（沒有補）
            if eyes.used_old and not mem.get("old_logged"):
                mem["old_logged"] = True
                log_(f"[{dev.name}] 四張卡面都和上次一樣：啟用上次記住的樣子")
            waited = min(now - battle_prev, LOOK_MAX_S) if battle_prev and not semi_fn else 0.0
            battle_prev = now
            if eyes.err and not mem.get("eyes_logged"):
                mem["eyes_logged"] = True
                log_(f"[{dev.name}] 看盤失敗，這張不知道輪到誰：{eyes.err}")
            n_labels = sum(1 for p in eyes.pos.values() if p[2] == t_cap and "球圖" not in p[3])
            if fired_t and eyes.all_down and now - fired_t >= AIM_FRESH_S:
                rec.settled(eyes.balls(t_cap))              # 四張卡都回到原位：球停了，敵人還沒動
                if FT.KEY in mem:
                    FT.on_end(dev, mem, rec, wave, log_)  # 弱關 BOSS 友情試打：這一刻量停球後的 BOSS 血條（只量一次）
            other = slot if slot and slot != fired_slot else None
            rec.observe({n: (p[0], p[1], p[2], dev.name) for n, p in eyes.balls().items() if not elim_used(p[3])} if other else {},
                        other, battle)          # 停球位置只記真的看到的（消除法推的不算）
            if slot is None:
                lost_s += waited
                if lost_s >= NO_TURN_S:               # 半自動的 waited 一直是 0，不會停
                    dev.keep("no_turn")
                    raise RoundFailed(f"戰鬥中累計 {NO_TURN_S:.0f} 秒都認不出輪到誰，不亂射，停下來")
                continue
            shot_ms = int(mem_acc.get("shot_ms") or SHOT_MS)
            if eyes.n < 2:
                continue          # 同一張卡連續兩張畫面都浮起來才算輪到它（避免讀錯白等 8 秒）
            if eyes.n < 3 and not semi_fn and eyes.learn_pending() and mem.get("learn_wait") != (eyes.round, slot):
                mem["learn_wait"] = (eyes.round, slot)      # 每一回合只多等一次：中間夾了認不出的畫面（n 重算）也不會一直等，停止的計時照舊
                continue          # 還有球的樣子沒確認：多看一張再出手，才記得到這一回合的樣子
            if slot != idle_slot:
                idle_slot, lost_s, stuck_s = slot, 0.0, 0.0      # 確定換人了：重新累計
            if slot != fired_slot:
                fired_slot = None
            again = slot == fired_slot            # 上一發也是這一顆：可能沒射出去，也可能球還在飛
            if again and time.time() - fired_t < RESHOOT_S:
                continue
            # 第一次出手：這一回合看到的球。再拉一次：上一發之後，最後兩張都看到而且沒動的球（2026-11-29 主手機一發要打
            # 9 秒以上，卡片在球飛的時候一直浮著，15 發裡 7 發是多拉的；不管等多久都要先確定球停了）
            balls = eyes.ready(fired_t, AIM_FRESH_S, again)
            if again and slot not in balls and not (semi_fn and now - fired_t >= RESHOOT_S * 3):      # 半自動由使用者看畫面決定，久一點就再問
                lost_s += waited
                if lost_s >= NO_TURN_S:
                    dev.keep("no_turn")
                    raise RoundFailed(f"第 {slot} 顆出手後累計 {NO_TURN_S:.0f} 秒都確定不了球停了沒，不亂射，停下來")
                continue
            # SS 等 2 段（關卡 ss＝"stage2"）：這一張這一格 ok2、還沒連續兩張確認 → 算路線之前馬上多拍確認（ss.confirm；每格每輪一次、
            # 最多 ss.CONFIRM_MAX 張、只在越獄機；這一張沒看到自己的球就先不拍）。確認了 ss.auto 才放；確認不了照常出手、不放 SS（之後 hold 也不再擋）
            if not semi_fn and not again and slot in balls:
                try:
                    SSM.confirm(dev, slot, mem_acc.get("ss"), lambda p: screens.classify(dev.to_game(D.vision_ocr(p))) == "battle", log_)
                except Exception as e:           # 出錯當成確認不了：這一發照常拉、不放 SS（auto 只認 confirm 寫好的結果）
                    log_(f"[{dev.name}] SS：第 {slot} 顆等 2 段的多拍出錯（{type(e).__name__}: {e}），這一發不放 SS")
            # 消除法的位置也再放大辨識一次：讀到 1st～4th 就蓋過它（add_text 只收比它新的，消除法記在這張 − 1 ms）
            if (slot not in balls or elim_used(balls[slot][3])) and now - zoom_t > ZOOM_S and dev.last_png:
                zoom_t = now
                try:
                    if eyes.add_text(D.zoom_items(dev.last_png, GAME_RECTS[dev.name]), t_cap):
                        balls = eyes.ready(fired_t, AIM_FRESH_S, again)
                except Exception as e:
                    log_(f"[{dev.name}] 放大辨識失敗：{e}")
            if not semi_fn and not again:            # 還是找不到自己的球：拉弓看箭頭（ms/battle/aim_probe.py；關著時什麼都不做）
                st = AP.step(dev, eyes, slot, slot in balls, log_)
                if st == "fired":                    # 可能射出去了：當成拉過這一顆
                    eyes.fired(slot, AP.fired_at(eyes))
                    fired_slot, fired_t = slot, time.time()
                if st in ("fired", "wait"):
                    continue
                if st == "found":
                    balls = eyes.ready(fired_t, AIM_FRESH_S, again)
                balls = AP.apart(slot, balls, balls[slot][3] if slot in balls else "", dev.aspect())
            foes = lambda: V.targets(dev.last_png, GAME_RECTS[dev.name], target.get("id", ""))
            pick: Optional[Dict[str, Any]] = None
            semi_dec = None
            if semi_fn:
                # 回合編號跟著 eyes.turn_id：只要中間輪到過別人（就算只看到一張、或認不出），舊的候選和決定都作廢
                if mem.get("semi_key") != eyes.turn_id or not mem.get("semi_turn"):
                    mem.pop("semi_wait_t", None)
                    mem["semi_n"] = mem.get("semi_n", 0) + 1
                    mem["semi_key"], mem["semi_turn"] = eyes.turn_id, int(mem_acc.get("semi_base") or 0) + mem["semi_n"]
                    try:
                        seen_foes = foes()
                    except Exception:
                        seen_foes = []
                    best = TC.plan_route(dev, target, slot, balls)[0] if aim == "route" else None
                    mem["semi_cands"] = semi_candidates(balls, slot, dev.aspect(), seen_foes, best)
                semi_dec = semi_fn({"turn": mem["semi_turn"], "slot": slot, "cands": mem["semi_cands"], "labels": n_labels,
                                    "png": dev.last_png, "shots": mem.get("shots", 0) + 1,
                                    "balls": {str(k): [v[0], v[1]] for k, v in balls.items()}})
                info = {"turn": mem["semi_turn"], "slot": slot, "peek": True}
                if not semi_dec:
                    # 等使用者選：不截圖，只看決定檔來了沒（主手機最多 10 秒才再看一次畫面，避免發燙）；
                    # 決定來了先不用，回頭重看一張畫面、確認還是同一顆球，下一圈才真的出手
                    for _ in range(20 if dev.name == "main16pm" else 6):
                        if stopped_() or semi_fn(info):
                            break
                        time.sleep(0.5)
                    t0 += time.time() - mem.get("semi_wait_t", now)         # 等的時間（含看畫面）不算進這一關
                    mem["semi_wait_t"] = time.time()
                    continue
                mem.pop("semi_wait_t", None)
                mem["semi_turn"] = None
                if semi_dec.get("skip"):
                    log_(f"[{dev.name}] 半自動：第 {slot} 顆，使用者自己出手，這一回合不拉")
                    eyes.own_shot()              # 使用者打過了：球會動，也不再是開場；換人以前不再問這一顆
                    save_eyes()
                    fired_slot, fired_t = slot, time.time()
                    continue
                if not semi_shot(semi_dec, dev.aspect()):
                    log_(f"[{dev.name}] 半自動：收到的角度不合格，不拉，重新等")
                    continue
                a, b, deg = semi_shot(semi_dec, dev.aspect())
                how = f"半自動：{semi_dec.get('label') or '自訂角度'}"
                pick = {"kind": "semi", "target": None, "fallback": "", "route": None}
            else:
                stall = None
                if os.environ.get("MS_TRAP_COLLECT") and aim == "smart" and screens is not T:
                    # 收圖模式（預設關；只為 12/8 收陷阱截圖，使用者授權的例外，見 ms/battle/collect.py）：沒設環境變數時不 import、不呼叫。
                    # 只限書庫關：畫面模組是 ms.screens.library（farm_event 書庫傳 L、活動傳 E）而且關卡 source＝library_sweep
                    try:
                        from ms.screens import library as LIB
                        if screens is LIB and target.get("source") == "library_sweep":
                            from ms.battle import collect as CL
                            stall = CL.stall(dev, mem, mem_acc, slot, balls, wave, eyes.turn_id, log_)
                    except Exception as e:
                        log_(f"[{dev.name}] 收圖模式載入失敗，照智慧戰術：{type(e).__name__}: {e}")
                combo = lambda: TC.plan_combo(dev, target, slot, balls, mem_acc.get("key") or "", mem.get("helper_kind") or "")
                choose = lambda: TC.choose(slot, balls, aim, dev.aspect(), foes, int(mem_acc.get("aim_slot") or 3),
                                           mem_acc.get("lucifer_slots") or (), lambda: TC.plan_route(dev, target, slot, balls), combo,
                                           smart=lambda: SM.plan_smart(dev, target, slot, balls, mem_acc.get("key") or "",
                                                                       mem.get("helper_kind") or "",
                                                                       **SM.dw_ctx(target, items, mem, dev)))
                if stall:
                    pick, why = stall, ""
                elif FT.in_scope(screens, target, aim):
                    # 弱關 BOSS 先試友情（只限書庫「極」、smart、全自動；收圖模式接手的那一發不會走到這裡），見 ms/battle/friend_trial.py
                    pick, why = FT.choose(dev, mem, slot, balls, wave, eyes.turn_id, choose, combo, log_)
                else:
                    pick, why = choose()
                if not pick:
                    stuck_s += waited
                    if why != mem.get("no_basis_why"):
                        mem["no_basis_why"] = why
                        mem["no_basis_kept"] = mem.get("no_basis_kept", 0) + 1
                        if mem["no_basis_kept"] <= 3:       # 停下時只有最後一張，不知道一開始是什麼樣子；一場最多多存 3 張（2026-12-01）
                            dev.keep("no_target_first")
                        log_(f"[{dev.name}] 輪到第 {slot} 顆，先不射：{why}" + (f"（球的樣子：{eyes.tracker.why}{'；' + eyes.open_why if eyes.open_why else ''}"
                                                                         f"{'；' + eyes.tracker.miss_text() if eyes.tracker.miss_text() else ''}）" if eyes.tracker.why else ""))
                    if stuck_s >= NO_BASIS_S:
                        dev.keep("no_target")
                        raise RoundFailed(f"輪到第 {slot} 顆，累計 {NO_BASIS_S:.0f} 秒都沒有有依據的目標（{why}"
                                          + (f"；球的樣子：{eyes.tracker.why}" if eyes.tracker.why else "")
                                          + (f"；{eyes.tracker.miss_text()}" if eyes.tracker.miss_text() else "") + "），不亂射，停下來", safe=True)
                    continue
                a, b = pull_deg(pick["deg"], dev.aspect())
                deg, how = round(pick["deg"]) % 360, pick["why"] + (f"（{pick['fallback']}）" if pick["fallback"] else "")
            # SS 等 2 段（關卡 ss＝"stage2"）：hud 剛看到黃字 OK、還沒連續兩張確認（或 ok1／ok2 互換、閃光）→ 這一張先不拉，多看一張
            # （同一格同一輪最多 ss.STAGE2_HOLD_S 秒，過了照常拉、不放 SS；ss.hold 不點、不截圖）。放在歸零 lost_s／stuck_s 之前：等的這幾張不算出手
            if not semi_dec and not again and SSM.hold(dev, items, pick, slot, mem_acc.get("ss"), log_):
                continue
            lost_s = stuck_s = 0.0
            mem.pop("no_basis_why", None)
            src = balls[slot][3] if slot in balls else ""
            how += pos_note(src)             # 離線檢討找得到這一發（src 也寫 ONNX消除法／箭頭）
            # 半自動：只有使用者這一發勾了 SS 才放（不看關卡的自動 SS 設定），OK 亮了才點（ss.lit_tap）；
            # 全自動：關卡開了 ss、BOSS 戰、不是收圖／友情試打（ss.auto，連線、刷羈絆共用同一套）
            # 同一回合重拉、這顆剛才已點過 SS：兩種都不再點（ss.repeat；2026-12-11）
            if SSM.repeat(again, ss_slot, slot):
                ss_done = False
                log_(f"[{dev.name}] SS：第 {slot} 顆這一回合已經點過，重拉不再點")
            elif semi_dec:
                ss_done = SSM.lit_tap(dev, items, slot) if semi_dec.get("ss") else False
            else:
                ss_done = SSM.auto(dev, items, pick, slot, mem_acc.get("ss"), log_)
            if ss_done:
                ss_slot = slot
            elif not again:
                ss_slot = None
            if on_shot:
                try:
                    on_shot({"slot": slot, "deg": deg, "how": how, "from": a, "to": b, "labels": n_labels, "ss": ss_done,
                             "kind": pick["kind"], "src": src, "aimed": True, "shots": mem.get("shots", 0) + 1, "png": dev.last_png,
                             "balls": {str(k): [v[0], v[1]] for k, v in balls.items()}})
                except Exception:
                    pass
            retry = "（上一發沒射出去，再拉一次）" if again else ""
            seen = {n: (p[0], p[1], p[2], dev.name) for n, p in balls.items()}
            fr = {"friend": pick["friend"]} if pick.get("friend") else {}       # 友情試打的紀錄（範圍外沒有這個鍵，紀錄和以前一樣）
            if fr:
                fr["friend"]["ss"] = ss_done
            # 聚能（mem_acc["gauge"]）：總按壓照這台的設定（gauge.pull），紀錄的 ms 是實際傳給 drag 的值，另記 press_ms／gauge_ms
            pull_ms, gx, gtext = shot_ms, {}, ""
            if mem_acc.get("gauge"):
                pull_ms, press_ms, gauge_ms = GA.pull(dev, shot_ms)
                if gauge_ms:
                    gx = {"press_ms": press_ms, "gauge_ms": gauge_ms}
                    gtext = f"，聚能 {gauge_ms}ms（實際約 {press_ms}ms）"
            rec.fire(slot, a, b, pull_ms, how, seen, slot, real_seen(seen, {str(n): p[3] for n, p in balls.items()}), True,
                     {"battle": battle, "aim": aim, "kind": pick["kind"], "target": pick["target"], "fallback": pick["fallback"],
                      "route": pick["route"], "turn_how": eyes.how, "src": {str(n): p[3] for n, p in balls.items()}, "ss": ss_done, **fr, **gx})
            eyes.opening = eyes.fresh = False
            save_eyes()                      # 拉之前就存：拉完馬上當掉，也不會再當成開場
            film = mem_acc.get("film")           # True＝每一發；清單＝只錄這幾顆
            # 錄這一發的飛行（驗證反射路線用；失敗不影響戰鬥）。確定沒開始錄就不算在錄影，聚能照常驗證
            filmed = bool(film and dev.can_switch and (film is True or slot in film)) and rec.film(dev) is not False
            # 聚能那一發才帶 gauge=True（越獄機開 closed_loop 時改走 gshot：看聚能條、滿格就放）；其他拖曳照舊
            sent = dev.drag(a, b, pull_ms, f"發射：第 {slot} 顆，{deg}°，{how}，位置看{src or '不到'}，輪到誰看{eyes.how}{gtext}{retry}",
                            **({"gauge": True} if gx else {}))
            t_end = time.time()
            eyes.fired(slot, balls.get(slot))
            rec.fired()
            fired_slot, fired_t = slot, time.time()
            mem["shots"] = mem.get("shots", 0) + 1
            if mem_acc.get("gauge"):
                # 放手後只截一張看 FANTASTIC（出手的時間點都記好了才做；失敗只記「看不到」）。錄影中不拍（兩個都要畫面）
                GA.check(dev, rec, slot, t_end, log_, sent=sent is not False, again=again, ss=ss_done,
                         busy="這一發在錄影" if filmed else "")
        else:
            time.sleep(0.3 if dev.cheap_look else 1.0)   # 等待／過場：每看一張本來就要約 1 秒（2026-11-28 由 0.8 縮短）
    raise RoundFailed("已停止")
