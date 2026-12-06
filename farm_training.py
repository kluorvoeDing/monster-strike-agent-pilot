"""
訓練冒險：單人打「NEW」的關卡（首次通關有寶珠），iPad／iPhone 8／iPhone 7／主手機 16 Pro Max 共用。

  python3 farm_training.py                         預設 iPad + iPhone 8
  python3 farm_training.py --devices iphone8       只用 iPhone 8（輪流刷小帳）
  python3 farm_training.py --devices ipad --once   只打一關（實測用）
  python3 farm_training.py --max 3                 每個帳號最多打 3 關
  python3 farm_training.py --devices iphone8 --accounts 1   小帳只刷 1 個帳號（實測用）
  python3 farm_training.py --recheck               連「已經沒有 NEW」的帳號也重新看一次
  python3 farm_training.py --devices iphone8 --only B43   只刷指定帳號（暱稱，逗號分隔）
  停止：touch training.stop

- 越獄小帳（iPhone 8／7）：輪流切換「1 羈絆主力」「2 羈絆養成」的帳號；打到沒有 NEW、或第一次打輸就換下一個。
  打完存回並同步到另一台；打輸、出錯就關遊戲、不存回。
- iPad、主手機：只打目前登入的帳號；打輸就停（不點接關，請手動處理）。
- **iPad 打完訓練冒險後，主選單的 SHORT CUT 會指到訓練冒險**，刷羈絆的房主靠 SHORT CUT 開時之間 壹：
  刷羈絆前要先在 iPad 手動開一次時之間 壹的房間（腳本結束時也會提醒）。
- 體力不夠：用體力罐（使用者 2026-11-08 同意），一場最多 3 罐；沒有體力罐就換下一個帳號。
- 規則：AGENTS.md（不花寶珠、不點獎勵關卡、每次點擊寫日誌、認不出就停）。
"""
import datetime
import hashlib
import json
import math
import os
import subprocess
import sys
import threading
import time
import traceback
from typing import Any, Dict, List, Optional, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import battle_eyes as BE  # noqa: E402
import battle_view as V  # noqa: E402
import bond_devices as D  # noqa: E402
import bond_screens as S  # noqa: E402
import shot_log  # noqa: E402
import tactics as TC  # noqa: E402
import training_screens as T  # noqa: E402
import account_runner as R  # noqa: E402
import battle_review  # noqa: E402
from account_runner import jload, jsave  # noqa: E402
from bond_devices import DECK_STRIP_Y, GAME_RECTS, MSCTL_DIR, TEAM_SLOTS_X, Device, open_device  # noqa: E402

LEDGER = os.path.join(HERE, "training_ledger.json")
LOG = os.path.join(HERE, "training.log")
STOPFILE = os.path.join(HERE, "training.stop")
ACCOUNTS_LIMIT = 0     # 小帳每台最多刷幾個帳號（0＝不限；--accounts）
ONLY: List[str] = []   # 只刷這些帳號（暱稱完全相同，例：B43；--only B43,B13）。2026-12-05 使用者要先讓 B43 拿到神殿資格
ACCOUNTS_JSON = os.path.join(MSCTL_DIR, "accounts.json")
EYES_DIR = os.path.join(HERE, ".debug_captures", "eyes")      # 打到一半時記住的卡面和球的樣子（接回用）
GROUPS = ("1 羈絆主力", "2 羈絆養成")
TW = datetime.timezone(datetime.timedelta(hours=8))

PULL = 0.18                # 拉彈弓的長度（和刷羈絆相同）
SHOT_MS = 160
RESHOOT_S = 8.0            # 拉完這麼久還是同一顆球的回合：當作沒射出去，再拉一次
NO_BASIS_S = 40.0          # 確定輪到自己，卻這麼久都找不到有依據的目標：停下來（不亂射，也不等到逾時）
NO_TURN_S = 90.0           # 戰鬥中這麼久都認不出輪到誰（或出手後一直確定不了球停了沒）：停下來。友情技、SS 動畫可能要三、四十秒，所以留長一點
LOOK_MAX_S = 5.0           # 兩張戰鬥畫面之間最多算這麼多秒到上面兩個時間（中間可能在處理別的事）
ZOOM_S = 2.5               # 讀不到自己的球時，隔多久放大再辨識一次
ROUND_TIMEOUT_S = 600
# 每一發打什麼由 tactics.choose 決定：一定要有畫面上看得到的目標。2026-12-01 移除輪流角度和盲射
# （training.log 共 22,348 次拉弓：22,013 次照輪流角度，另外 335 次是認不出輪到誰就拉；裡面包含重拉，不等於實際發射數）。

# 底部隊伍列「輪到誰」：輪到的那張卡會變大、蓋住上面那條橘色。每台的偵測帶在 bond_devices.PROFILES["deck_y"]。
# 2026-11-08 用示範的戰鬥畫面校正：iPhone 8 71 張、iPad 60 張，都依 1→2→3→4 正確輪替。

STOP = threading.Event()
_lock = threading.RLock()
CLAIMED: set = set()


class RoundFailed(Exception):
    def __init__(self, why: str, kind: str = "failed", safe: bool = False) -> None:
        super().__init__(why)
        self.kind = kind
        self.safe = safe         # 確定輪到自己、只是找不到目標而停：沒有打輸，下次可以接著打


log = R.make_log(LOG, _lock)


def today() -> str:
    return datetime.datetime.now(TW).strftime("%Y-%m-%d")


def mark(key: str, **kw: Any) -> None:
    with _lock:
        led = jload(LEDGER, {})
        rec = led.setdefault(key, {})
        rec.update(kw, date=today(), time=datetime.datetime.now(TW).strftime("%m-%d %H:%M"))
        jsave(LEDGER, led)


def stopped() -> bool:
    return STOP.is_set() or os.path.exists(STOPFILE)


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


def play_stage(dev: Device, mem_acc: Dict[str, Any], my_name: str = "", screens: Any = T,
               timeout_s: float = ROUND_TIMEOUT_S, stopped_fn: Any = None, log_fn: Any = None,
               paused_fn: Any = None, on_shot: Any = None, semi_fn: Any = None) -> str:
    """從目前畫面打一關到回主選單。回傳 done / no_new；打輸、出錯丟 RoundFailed。
    screens：畫面模組（classify(items)、step(screen, items, mem)），預設訓練冒險；活動冒險（farm_event.py）傳 event_screens。
    stopped_fn：停止判斷（預設訓練冒險的 training.stop）；log_fn：日誌（預設 training.log）。
    mem_acc 的打法設定（沒有就是撞最近的隊友）：aim（見 tactics.AIMS）、aim_slot、lucifer_slots、
    shot_ms（拉多久＝聚能時間）、ss（BOSS 戰自動放 SS，只有量過位置的裝置會放）。
    每一發都由 tactics.choose 決定：沒有有依據的目標就不射；確定輪到自己卻 NO_BASIS_S 秒都找不到目標、
    或 NO_TURN_S 秒都認不出輪到誰，就停下來寫明原因（2026-12-01 移除輪流角度和盲射）。
    paused_fn：回 True 就暫停（只在出手前檢查）；on_shot(info)：每一發出手前呼叫（指揮艙進度用）。
    semi_fn：半自動。輪到出手時每張畫面呼叫 semi_fn({turn, slot, cands, balls, labels, png})：回 None＝還在等（不拉、
    等的時間不算進這一關）；回 {"deg": 角度}＝照這個角度拉；回 {"skip": True}＝使用者自己在手機上打了，這一回合不拉。
    turn 在「輪到的球換了」時才會變，所以舊回合的決定對不上號就不會被用到（出手前一定是剛看過畫面、還是同一顆球）。"""
    log_ = log_fn or log
    target = mem_acc.get("target") or {}
    rec = shot_log.Recorder(dev, target.get("id") or "training", 1, log_,
                            meta={"mode": "semi" if semi_fn else "auto", "aim": TC.normalize_aim(mem_acc.get("aim"))[0],
                                  "account": mem_acc.get("key") or "",        # 帳號：球型跟著帳號的隊伍走（compare_film 用）
                                  "team": str(target.get("team") or "").strip()})   # 關卡指定的隊伍（隊伍頁核對過才會出擊）
    mem: Dict[str, Any] = {"tried": mem_acc.setdefault("tried", []), "acc": mem_acc,
                           "resume_risk": mem_acc.get("resume_risk", False)}
    try:
        return _play_stage(dev, mem_acc, mem, rec, my_name, screens, timeout_s, stopped_fn or stopped, log_, paused_fn, on_shot, semi_fn)
    finally:
        rec.close("過關" if mem.get("cleared") else "打輸" if mem.get("defeated") else "沒有打完", quest=mem.get("stage") or "")
        if (mem.get("cleared") or mem.get("defeated")) and os.path.exists(eyes_file(dev, mem_acc)):
            # 打完了：不能拿去接回下一場；改名留給下一場開打時，卡面對上的格沿用球的樣子（2026-12-06）
            os.replace(eyes_file(dev, mem_acc), last_eyes_file(dev, mem_acc))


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
    fired_slot, fired_t = None, 0.0
    eyes = BE.Eyes(dev.name, GAME_RECTS[dev.name])
    eyes.solo = True
    # 「在戰鬥中、可以出手卻沒出手」累計了幾秒：認不出輪到誰（lost_s）、找不到有依據的目標（stuck_s）。
    # 真的出手或確定換人才歸零，偶爾認不出一張不會歸零；暫停、載入、過場、等使用者選擇都不算（2026-12-01 審查）。
    lost_s = stuck_s = zoom_t = battle_prev = 0.0
    idle_slot = None                    # 這段累計是哪一顆的
    settle = dev.settle
    pacer = R.Pacer(dev.name, dev.settle, adaptive=dev.cheap_look)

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
        items = dev.look()
        screen = screens.classify(items)
        if screen != "battle":
            eyes.away()            # 位置和輪次重新看，不能沿用離開前的
            battle_prev = 0.0
        if screen == "home" and my_name and not mem_acc.get("name_ok"):
            shown = S.header_name(items)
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
            t0 = time.time()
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
            dev.tap(act["x"], act["y"], act["why"])
            last_tap_t = time.time()
            T.note_forward(act["why"], mem, last_tap_t)
            if "重開中斷" in act["why"]:
                got = eyes.load(eyes_file(dev, mem_acc), last_tap_t)    # 接回打到一半的關卡：位置和輪次都重新看
                log_(f"[{dev.name}] 接回中斷的關卡：{got or '沒有上次記住的樣子'}")
            if act["why"].startswith("選擇隊伍：出擊"):
                eyes.start(last_tap_t)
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
                save_eyes()
                battle_prev = 0.0
                continue
            if "pause_t" in mem:
                t0 += time.time() - mem.pop("pause_t")       # 最後一次看畫面的時間
            strip = None
            try:
                strip = deck_slot(dev.last_png, dev.name) if dev.last_png else None
            except Exception as e:
                mem.setdefault("strip_err", log_(f"[{dev.name}] 橘色條讀不到：{e}") or True)
            battle = BE.battle_no(items)
            slot = eyes.see(dev.last_png, items, t_cap, strip)
            save_eyes()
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
            other = slot if slot and slot != fired_slot else None
            rec.observe({n: (p[0], p[1], p[2], dev.name) for n, p in eyes.balls().items()} if other else {}, other, battle)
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
            if slot not in balls and now - zoom_t > ZOOM_S and dev.last_png:
                zoom_t = now
                try:
                    if eyes.add_text(D.zoom_items(dev.last_png, GAME_RECTS[dev.name]), t_cap):
                        balls = eyes.ready(fired_t, AIM_FRESH_S, again)
                except Exception as e:
                    log_(f"[{dev.name}] 放大辨識失敗：{e}")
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
                pick, why = TC.choose(slot, balls, aim, dev.aspect(), foes, int(mem_acc.get("aim_slot") or 3),
                                      mem_acc.get("lucifer_slots") or (), lambda: TC.plan_route(dev, target, slot, balls),
                                      lambda: TC.plan_combo(dev, target, slot, balls, mem_acc.get("key") or "",
                                                                         mem.get("helper_kind") or ""))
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
            lost_s = stuck_s = 0.0
            mem.pop("no_basis_why", None)
            src = balls[slot][3] if slot in balls else ""
            ss_done = False
            # 半自動：只有使用者這一發勾了 SS 才放（不看關卡的自動 SS 設定）；全自動：關卡開了 ss 而且是 BOSS 戰
            want_ss = bool(semi_dec.get("ss")) if semi_dec else bool(mem_acc.get("ss")) and any("BOSS" in S.norm(i["text"]).upper() for i in items)
            ss = dev.ss() if want_ss else None
            if ss and any(
                    S.norm(i["text"]).upper() == "OK" and ss["ok_y"][0] <= i["y"] <= ss["ok_y"][1]
                    and abs(i["x"] - ss["x"][slot - 1]) < 0.10 for i in items):
                dev.tap(ss["x"][slot - 1], ss["tap_y"], f"SS：第 {slot} 顆（BOSS 戰，OK 亮了）")
                time.sleep(0.3)
                ss_done = True
            if on_shot:
                try:
                    on_shot({"slot": slot, "deg": deg, "how": how, "from": a, "to": b, "labels": n_labels, "ss": ss_done,
                             "kind": pick["kind"], "src": src, "aimed": True, "shots": mem.get("shots", 0) + 1, "png": dev.last_png,
                             "balls": {str(k): [v[0], v[1]] for k, v in balls.items()}})
                except Exception:
                    pass
            retry = "（上一發沒射出去，再拉一次）" if again else ""
            seen = {n: (p[0], p[1], p[2], dev.name) for n, p in balls.items()}
            rec.fire(slot, a, b, shot_ms, how, seen, slot, seen, True,
                     {"battle": battle, "aim": aim, "kind": pick["kind"], "target": pick["target"], "fallback": pick["fallback"],
                      "route": pick["route"], "turn_how": eyes.how, "src": {str(n): p[3] for n, p in balls.items()}, "ss": ss_done})
            eyes.opening = eyes.fresh = False
            save_eyes()                      # 拉之前就存：拉完馬上當掉，也不會再當成開場
            film = mem_acc.get("film")           # True＝每一發；清單＝只錄這幾顆
            if film and dev.can_switch and (film is True or slot in film):
                rec.film(dev)                # 錄這一發的飛行（驗證反射路線用；失敗不影響戰鬥）
            dev.drag(a, b, shot_ms, f"發射：第 {slot} 顆，{deg}°，{how}，位置看{src or '不到'}，輪到誰看{eyes.how}{retry}")
            eyes.fired(slot, balls.get(slot))
            rec.fired()
            fired_slot, fired_t = slot, time.time()
            mem["shots"] = mem.get("shots", 0) + 1
        else:
            time.sleep(0.3 if dev.cheap_look else 1.0)   # 等待／過場：每看一張本來就要約 1 秒（2026-11-28 由 0.8 縮短）
    raise RoundFailed("已停止")


# ---------- 帳號 ----------
def accounts_todo(recheck: bool) -> List[Dict[str, Any]]:
    acc = jload(ACCOUNTS_JSON, {})
    led = jload(LEDGER, {})
    out, lost, failed = [], [], []
    for path in sorted(acc):
        if not path.startswith(GROUPS):
            continue
        if ONLY and (acc[path].get("name") or "") not in ONLY:
            continue
        r = led.get(path, {})
        if r.get("status") == "no_new" and not recheck:
            continue
        if r.get("status") in ("lost", "no_stamina", "failed") and r.get("date") == today():
            continue
        # 打輸過的排後面：先掃完沒打過的，使用者再統一換輸隊的隊伍（2026-11-24）
        # 之前出錯（逾時等）的排最後：2026-11-25 B03、B13、B27 逾時排最前面，連 3 個出錯整台停，
        # 換過隊伍的打輸帳號一直輪不到（2026-11-27）
        st = r.get("status")
        (lost if st == "lost" else failed if st in ("failed", "fatal") else out).append(
            {"path": path, "name": acc[path].get("name") or ""})
    return out + lost + failed


def claim(recheck: bool) -> Optional[Dict[str, Any]]:
    with _lock:
        for r in accounts_todo(recheck):
            if r["path"] not in CLAIMED:
                CLAIMED.add(r["path"])
                return r
    return None


def play_account(dev: Device, key: str, name: str, max_n: int, once: bool) -> Tuple[str, int, Dict[str, Any]]:
    """同一個帳號一直打到沒有 NEW（或到上限）。回傳（狀態、打了幾關、帳號記憶）。打輸、出錯丟 RoundFailed。"""
    last = jload(LEDGER, {}).get(key, {})
    mem_acc: Dict[str, Any] = {"key": key, "resume_risk": last.get("status") in ("lost", "failed", "fatal") and last.get("safe") is not True}
    clears = 0
    while not stopped():
        r = play_stage(dev, mem_acc, name)
        if r == "no_new":
            return "no_new", clears, mem_acc
        clears += 1
        mem_acc["tried"] = []           # 打完一關，清單會解鎖新的區域
        mem_acc["resume_risk"] = False
        mem_acc.pop("no_new_once", None)
        mark(key, clears_total=jload(LEDGER, {}).get(key, {}).get("clears_total", 0) + 1, last="cleared")
        if once or (max_n and clears >= max_n):
            return "partial", clears, mem_acc
    return "partial", clears, mem_acc


def small_loop(dev: Device, max_n: int, once: bool, recheck: bool) -> None:
    """越獄小帳：輪流換帳號。換帳號、存回、同步、失敗處理都在 account_runner.run_small_accounts。"""
    def release(rec: Dict[str, Any], ok: bool) -> None:
        with _lock:
            CLAIMED.discard(rec["path"])

    def play(dev: Device, rec: Dict[str, Any]) -> Tuple[str, int]:
        status, clears, mem_acc = play_account(dev, rec["path"], rec["name"], max_n, once)
        if stopped():
            raise RoundFailed("已停止")      # 停止時還沒核對到暱稱，不算這個帳號失敗（2026-11-08 A03 被誤記失敗）
        if not mem_acc.get("name_ok"):
            raise RoundFailed("沒有核對到遊戲裡登入的暱稱，不存回")
        return status, clears

    def on_ok(rec: Dict[str, Any], result: Tuple[str, int]) -> None:
        status, clears = result
        mark(rec["path"], status=status, clears=clears)
        log(f"[{dev.name}] 帳號 {rec['path']} 完成：打了 {clears} 關（{'已經沒有 NEW' if status == 'no_new' else '到上限'}）")

    def on_fail(rec: Dict[str, Any], e: Exception) -> str:
        kind = "no_stamina" if "體力罐" in str(e) else getattr(e, "kind", "failed")
        log(f"[{dev.name}] {'打輸了' if kind == 'lost' else '失敗'}：{e}（關遊戲、不存回）")
        mark(rec["path"], status="lost" if kind == "lost" else kind, reason=str(e), safe=getattr(e, "safe", False))
        return "fatal" if kind == "fatal" else "reset" if kind in ("lost", "no_stamina") else "count"

    R.run_small_accounts(dev, claim=lambda: claim(recheck), release=release, play=play, on_ok=on_ok, on_fail=on_fail,
                         log=log, stopped=stopped, stop_all=STOP.set, once=once, limit=ACCOUNTS_LIMIT,
                         expected=(RoundFailed,), fail_stop_device_only=True)


def single_loop(dev: Device, max_n: int, once: bool) -> None:
    """iPad、主手機：不切帳號，只打目前登入的帳號。"""
    key = f"device:{dev.name}"
    try:
        status, clears, _ = play_account(dev, key, "", max_n, once)
    except RoundFailed as e:
        if str(e) == "已停止":
            log(f"[{dev.name}] 收到停止")
            return
        log(f"[{dev.name}] {'打輸了，停在這裡（不點接關，請手動處理）' if e.kind == 'lost' else '失敗'}：{e}")
        mark(key, status=e.kind, reason=str(e), safe=e.safe)
        return
    mark(key, status=status, clears=clears)
    log(f"[{dev.name}] 完成：打了 {clears} 關（{'已經沒有 NEW' if status == 'no_new' else '到上限'}）")
    if dev.name == "ipad" and clears:
        log("[ipad] 提醒：SHORT CUT 現在指到訓練冒險；刷羈絆前請先在 iPad 手動開一次時之間 壹的房間")


def main() -> None:
    args = sys.argv[1:]
    devs = args[args.index("--devices") + 1].split(",") if "--devices" in args else ["ipad", "iphone8"]
    max_n = int(args[args.index("--max") + 1]) if "--max" in args else 0
    once, recheck = "--once" in args, "--recheck" in args
    global ACCOUNTS_LIMIT
    ACCOUNTS_LIMIT = int(args[args.index("--accounts") + 1]) if "--accounts" in args else 0
    if "--only" in args:
        ONLY[:] = [x for x in args[args.index("--only") + 1].split(",") if x]
        acc = jload(ACCOUNTS_JSON, {})
        names = {(v.get("name") or "") for v in acc.values()}
        bad = [x for x in ONLY if x not in names]
        if not ONLY or bad:
            log(f"--only 找不到這些帳號：{'、'.join(bad) or '（空的）'}，不啟動")
            return
    if os.path.exists(STOPFILE):
        os.remove(STOPFILE)
    began = time.time()
    log(f"===== 訓練冒險開始：{'、'.join(devs)}" + (f"，每個帳號最多 {max_n} 關" if max_n else "") + (" ，只打一關" if once else "") + " =====")
    threads = []
    for n in devs:
        if n not in GAME_RECTS:
            log(f"不認得的裝置：{n}")
            continue
        got = R.open_devices([n], log)     # 別的腳本正在用這台就略過（裝置鎖）
        if not got:
            continue
        dev = got[0]
        target = R.guarded(small_loop if dev.can_switch else single_loop, log)
        extra = (max_n, once, recheck) if dev.can_switch else (max_n, once)
        th = threading.Thread(target=target, args=(dev, *extra), daemon=True)
        th.start()
        threads.append((th, dev))
    try:
        while any(th.is_alive() for th, _ in threads):
            if os.path.exists(STOPFILE):
                STOP.set()
            time.sleep(1)
    except KeyboardInterrupt:
        STOP.set()
    for th, dev in threads:
        th.join(15)
        try:
            dev.close()
        except Exception:
            pass
    battle_review.log_batch(began, log)
    log("===== 訓練冒險結束 =====")


if __name__ == "__main__":
    main()
