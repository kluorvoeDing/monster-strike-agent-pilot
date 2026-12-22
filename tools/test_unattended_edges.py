"""無人看著跑的時候的邊角情況（2026-12-14）：會不會無限等、會不會亂點。離線重播，不碰手機、不寫正式檔、不做即時文字辨識。

1. 單人主迴圈（ms/battle/loop.py）：iOS 主畫面和別的畫面交替出現時，總時限一定要會到；正常的「停在主畫面→uiopen 重開→接著打」照舊。
2. 中斷彈窗完整順序：MS_DECLINE_RESUME=1 放棄舊中斷局 → 出擊 → 又中斷 → 一定接回（點「是」）、絕不點「否」。
3. 12/10 刷羈絆的「ATTENTION」全黃閃屏（真實幀，tools/fixtures/ss_flash_1210）：hud 四格都看成 ok2，但分類認不得，走不到 SS。
4. 連線的等待上限：PRE_TIMEOUT_S、BATTLE_TIMEOUT_S 到了會停、放帳號鎖、通知其他台。
5. 體力罐 0 個、寶珠視窗、怪物箱滿、04:00「日期已改變」：走完整個主迴圈（單張的判斷已在 test_event_nav、test_bond_nav、test_coop_nav）。

畫面文字都是真實截圖的 .vision.json；標「改過文字」「手動重建」的另外註明。時鐘是假的（每看一張、每次 sleep 往前走）。
"""
import json
import os
import sys
import tempfile
import time
import types

import atexit, shutil, signal  # noqa: E401  2026-12-15：結束（含失敗、例外、被終止）一定刪自己建的暫存
for _sig in (signal.SIGTERM, signal.SIGHUP):
    signal.signal(_sig, lambda n, f: sys.exit(128 + n))
for _k in ("MS_LOCK_DIR", "MS_SHOTS_DIR"):       # 直接執行也不寫進正式的鎖和出手紀錄；要在 import 專案模組之前
    if _k not in os.environ:
        os.environ[_k] = tempfile.mkdtemp(prefix="ms_edges_")
        atexit.register(shutil.rmtree, os.environ[_k], True)
os.environ.pop("MS_DECLINE_RESUME", None)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tools")]
import no_phone  # noqa: E402
no_phone.install()
from ms.battle import hud as HUD  # noqa: E402
from ms.battle import loop as BL  # noqa: E402
from ms.battle import shot_log  # noqa: E402
from ms.battle import ss as SS  # noqa: E402
from ms.core import devices as D  # noqa: E402
from ms.core import runner as R  # noqa: E402
from ms.screens import common as S  # noqa: E402
from ms.screens import coop as C  # noqa: E402
from ms.screens import event as E  # noqa: E402
from ms.screens import library as L  # noqa: E402
from ms.screens import training as T  # noqa: E402
import farm_event as FE  # noqa: E402

TMP = tempfile.mkdtemp(prefix="ms_edges_")
atexit.register(shutil.rmtree, TMP, True)
for k, n in (("LEDGER", "ledger.json"), ("STATUS", "status.json"), ("STOPFILE", "x.stop"), ("PAUSEFILE", "x.pause"), ("BOARD_DIR", "boards"), ("LOG", "event.log")):
    setattr(FE, k, os.path.join(TMP, n))         # 不碰正式的帳本、狀態檔、停止檔、日誌
LOGS = []
FE.log = LOGS.append
import farm_coop as P  # noqa: E402
P.log = LOGS.append
shot_log.DIR = tempfile.mkdtemp()
atexit.register(shutil.rmtree, shot_log.DIR, True)
BL.EYES_DIR = os.path.join(TMP, "eyes")

FX = os.path.join(ROOT, "tools", "fixtures")
FAILS = []
NOW = [1_000_000.0]
time.time = lambda: NOW[0]
time.sleep = lambda s: NOW.__setitem__(0, NOW[0] + s)


def check(name, ok, info=""):
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"：{info}"))
    if not ok:
        FAILS.append(name)


def load(rel, dev=""):
    it = json.load(open(os.path.join(FX, rel), encoding="utf-8"))
    it = it["items"] if isinstance(it, dict) else it
    if not dev:
        return it
    x0, y0, x1, y1 = D.PROFILES[dev]["rect"]
    return [dict(i, x=(i["x"] - x0) / (x1 - x0), y=(i["y"] - y0) / (y1 - y0)) for i in it if x0 <= i["x"] <= x1]


ev = lambda n: load(f"event/{n}.json")
demo = lambda n: load(f"training/demo/iphone8/{n}.vision.json")


class NoPacer:
    def __init__(self, *a, **k):
        pass

    def looked(self, key):
        pass

    def tapped(self, why, key):
        return 0.0


R.Pacer = NoPacer


class Dev:
    """假裝置：依序給畫面文字；最後一張重複給。dt＝每看一張過幾秒。"""
    cheap_look, guard_app, settle, last_png, drag_hold_ms = True, False, 0.0, "", 30
    in_game = lambda self: True
    ss = lambda self: D.PROFILES[self.name]["ss"]
    aspect = lambda self: D.PROFILES[self.name]["aspect"]
    mean_rgb = lambda self, *a: (130, 117, 72)

    def __init__(self, frames, name="iphone8", can_switch=False, dt=1.0, loop=False):
        self.frames, self.name, self.can_switch, self.dt, self.loop = frames, name, can_switch, dt, loop
        self.i, self.taps, self.drags, self.kept, self.launched, self.killed = 0, [], [], [], 0, 0
        self.profile, self.rect = D.PROFILES[name], D.PROFILES[name]["rect"]

    def look(self):
        it = self.frames[self.i % len(self.frames) if self.loop else min(self.i, len(self.frames) - 1)]
        self.i += 1
        NOW[0] += self.dt
        if isinstance(it, tuple):                   # (文字, 圖檔)
            it, self.last_png = it
        return it

    def tap(self, x, y, why):
        self.taps.append((round(x, 3), round(y, 3), why))

    def drag(self, a, b, ms, why, **kw):
        self.drags.append(why)

    def keep(self, tag):
        self.kept.append(tag)
        return ""

    def launch_game(self):
        self.launched += 1

    def kill_game(self):
        self.killed += 1


ROA = E.STAGES["roa"]
LIB = E.load_stage("lib_notrap")                    # 書庫要用書庫的關卡檔


A28 = "1 羈絆主力/A28 (010160767)"
LAY = {"lib_layout": D.PROFILES["iphone8"]["library"], "dev": "iphone8", "key": A28}      # 同 farm_event.play_plan 放的（lib_notrap 是重打，只限 A28）
NO_KEY = {k: v for k, v in LAY.items() if k != "key"}


def solo(dev, scr=E, timeout=900, tgt=ROA, give_up=20, acc=None):
    """跑 loop.play_stage。give_up：假時鐘走超過這麼多倍時限還沒結束就當成無限等（回「沒有停」）。"""
    t0 = NOW[0]
    try:
        r = BL.play_stage(dev, {"target": dict(tgt), **(acc or {})}, "", screens=scr, timeout_s=timeout,
                          stopped_fn=lambda: NOW[0] - t0 > give_up * timeout, log_fn=LOGS.append)
    except BL.RoundFailed as e:
        r = "沒有停" if str(e) == "已停止" else str(e)
    return r, round(NOW[0] - t0)


# 一場活動冒險：主選單 → 冒險 → 活動冒險 → 羅亞 → 究極 → 單人 → 幫手 → 出擊 → 戰鬥 → 過關 → 結算 → 回清單（真實畫面，同 test_event_nav）
NAV = [ev("02"), ev("04_adv_menu"), ev("04_adv_menu"), ev("06_list_scrolled"), ev("06_list_scrolled"), ev("07_roa_open"), ev("07_roa_open"),
       ev("08_roa_kyuukyoku"), ev("10_helper"), ev("11_team")]
BATTLE, CLEAR, RESULT, BACK = demo("121757"), demo("121902"), demo("121912"), ev("16_event_list2")
STAGE = NAV + [BATTLE, CLEAR, RESULT, BACK]
whys = lambda d: [t[2] for t in d.taps]

# ================================================================ 1. iOS 主畫面
HOME = demo("121547")                               # 真實：iPhone 8 換帳號後停在 iOS 主畫面
OTHERS = {"黑畫面": [], "主選單": ev("02"), "戰鬥": BATTLE}
check("iOS 主畫面（真實）分類", E.classify(HOME) == "ios_home", E.classify(HOME))
for what, other in OTHERS.items():
    for seq, how in (([HOME, other], "一張主畫面、一張"), ([HOME] * 5 + [other], "五張主畫面（重開一次遊戲）、一張")):
        d = Dev(seq, can_switch=True, loop=True)
        r, sec = solo(d)
        check(f"{how}{what}一直輪流：不會無限等（{r[:24]}，{sec} 秒）", r != "沒有停" and sec <= 3 * 900, (r, sec, d.launched, len(d.taps)))
d = Dev([HOME, []], name="main16pm", loop=True)
r, sec = solo(d, acc={"no_open_tap": True})
check(f"主手機（不能自己開遊戲）主畫面和黑畫面輪流：也會停、不點（{sec} 秒）", r != "沒有停" and sec <= 3 * 900 and not d.taps and not d.launched, (r, sec, d.taps[:2]))
d = Dev([HOME], can_switch=True)
r, sec = solo(d)
check("一直停在主畫面：照舊第 35 張停、重開過 6 次", "還是停在 iOS 主畫面" in r and d.i == 35 and d.launched == 6, (r, d.i, d.launched))
d = Dev([HOME] * 5 + STAGE, can_switch=True)
r, sec = solo(d)
check("主畫面 5 張 → uiopen 重開 1 次 → 照常打完（12/08 09:49 的情形）", r == "done" and d.launched == 1 and any("出擊" in w for w in whys(d)), (r, d.launched, whys(d)))
d = Dev([HOME] * 34 + STAGE, can_switch=True, dt=40.0)
r, sec = solo(d)
check(f"在主畫面等的時間照舊不算進這一關（等了 {34 * 40} 秒，時限 900 秒，還是打完）", r == "done" and sec > 900, (r, sec))
d = Dev(([HOME] * 5 + [ev("02")]) * 8 + STAGE, can_switch=True)
r, sec = solo(d)
check("出擊前重開 8 次（共 40 張主畫面，11/20 19:20 iPhone 7 的情形）之後正常：沒有被誤停，照樣打完", r == "done" and d.launched == 8, (r, sec, d.launched))
d = Dev(NAV + [BATTLE] * 3 + [HOME] * 6 + [load("training/live1108/iphone8_resume_quest.vision.json"), BATTLE, CLEAR, RESULT, BACK], can_switch=True)
r, sec = solo(d)
check("打到一半閃退一次：重開、按「是」接回、打完", r == "done" and d.launched == 1 and sum("（是）" in w for w in whys(d)) == 1, (r, d.launched, whys(d)))

# ================================================================ 2. 中斷彈窗：放棄舊局 → 出擊 → 又中斷 → 接回
ASK, CONFIRM = load("training/live1108/iphone8_resume_quest.vision.json"), load("training/live1201/iphone8_resume_confirm.vision.json")
is_no = lambda t: t[2].endswith(("：否", "：不重開")) or (t[0] > 0.5 and 0.60 < t[1] < 0.68 and "冒險：" in t[2])


def resume_run(frames, scr=E, env="1"):
    if env is None:
        os.environ.pop("MS_DECLINE_RESUME", None)
    else:
        os.environ["MS_DECLINE_RESUME"] = env
    try:
        d_ = Dev(frames)
        return solo(d_, scr)[0], d_
    finally:
        os.environ.pop("MS_DECLINE_RESUME", None)


r, d = resume_run([ASK, CONFIRM] + NAV + [BATTLE, ASK, BATTLE, CLEAR, RESULT, BACK])
w = whys(d)
no_at, go_at, yes_at = [[i for i, t in enumerate(d.taps) if f(t)] for f in (is_no, lambda t: t[2].startswith("選擇隊伍：出擊"), lambda t: "（是）" in t[2])]
check("MS_DECLINE_RESUME=1：先放棄舊中斷局（否→不重開各 1 下）、出擊後又中斷 → 點「是」接回，出擊之後沒有再點「否」",
      r == "done" and len(no_at) == 2 and len(go_at) == 1 and len(yes_at) == 1 and max(no_at) < go_at[0] < yes_at[0], (r, w))
r, d = resume_run([ASK, CONFIRM] + NAV + [ASK, BATTLE, CLEAR, RESULT, BACK])
check("　按下出擊、還沒看到戰鬥就中斷：一樣接回", r == "done" and sum(map(is_no, d.taps)) == 2 and "（是）" in "".join(whys(d)[-3:]), (r, whys(d)))
r, d = resume_run(NAV + [BATTLE, ASK] + [BATTLE] * 3 + [ASK, BATTLE, CLEAR, RESULT, BACK])
check("MS_DECLINE_RESUME=1：同一場中斷兩次，兩次都接回、一次都沒點「否」", r == "done" and not any(map(is_no, d.taps)) and sum("（是）" in x for x in whys(d)) == 2, (r, whys(d)))
for env in (None, "0", "true"):
    r, d = resume_run([ASK] + [BATTLE] * 3 + [ASK, BATTLE, CLEAR, RESULT, BACK], env=env)      # 同一點 2.5 秒內不重點，所以中間隔 3 張
    check(f"MS_DECLINE_RESUME {'沒設' if env is None else repr(env)}：一開始、打到一半的中斷都接回", r == "done" and not any(map(is_no, d.taps))
          and sum("（是）" in x for x in whys(d)) == 2, (r, whys(d)))
os.environ["MS_DECLINE_RESUME"] = "1"
try:
    for name, scr in (("訓練冒險", T), ("活動", E), ("書庫", L)):
        m = {"tried": [], "acc": {"target": dict(LIB if scr is L else ROA), **LAY}}
        a1, a2 = scr.step(scr.classify(ASK), ASK, m), scr.step(scr.classify(CONFIRM), CONFIRM, m)
        m["sortie"] = True
        a3 = scr.step(scr.classify(ASK), ASK, m)
        check(f"　{name}：剛按過「否」「不重開」、接著出擊，再問一次 → 點左邊的「是」", a1["why"].endswith("：否") and a2["why"].endswith("：不重開")
              and a3["kind"] == "tap" and a3["x"] < 0.5 and "（是）" in a3["why"], (a1, a2, a3))
    acts = [L.step(L.classify(p), p, {"tried": [], "acc": {"target": dict(LIB), **NO_KEY}}) for p in (ASK, CONFIRM)]
    check("　書庫重打、不知道帳號：中斷彈窗也停，不點", all(a["kind"] == "stop" and "A28" in a["why"] for a in acts), acts)
finally:
    os.environ.pop("MS_DECLINE_RESUME", None)

# ================================================================ 3. 全黃閃屏（真實幀）
FLASH = []
for f in sorted(os.listdir(os.path.join(FX, "ss_flash_1210"))):
    if f.endswith(".jpg"):
        dev = f.split("_")[0]
        FLASH.append((f[:-4], dev, load(f"ss_flash_1210/{f[:-4]}.vision.json", dev), os.path.join(FX, "ss_flash_1210", f)))
check("閃屏 5 張都在（iPad 4、主手機 1）", sorted(x[1] for x in FLASH) == ["ipad"] * 4 + ["main16pm"], [x[0] for x in FLASH])
SS_CALLS = []
_auto, _hold = SS.auto, SS.hold
SS.auto = lambda *a, **k: SS_CALLS.append("auto") or _auto(*a, **k)
SS.hold = lambda *a, **k: SS_CALLS.append("hold") or _hold(*a, **k)
for name, dev, items, png in FLASH:
    hud = HUD.classify(png, dev)
    check(f"{name}：hud 四格都看成 ok2（所以不能讓它走到 SS）", hud is not None and [hud.ss(k) for k in (1, 2, 3, 4)] == ["ok2"] * 4, hud and [hud.ss(k) for k in (1, 2, 3, 4)])
    got = {n: m.classify(items) for n, m in (("羈絆", S), ("連線", C), ("活動", E), ("書庫", L), ("訓練", T))}
    check(f"{name}：五種畫面判斷都認不得（不是戰鬥）", set(got.values()) == {"unknown"}, got)
    acts = []
    for n, st in (("羈絆房主", lambda m: S.host_step("unknown", items, m, 2)), ("羈絆加入者", lambda m: S.joiner_step("unknown", items, m)),
                  ("連線", lambda m: C.step("unknown", items, m)), ("活動", lambda m: E.step("unknown", items, m))):
        m = {"tried": [], "battled": True, "seen_home": True, "sortie": True,
             "acc": {"target": dict(ROA), "role": "join", "host_name": "K2", "joiners": 3, "no_open_tap": True}}
        acts += [(n, st(m)) for _ in range(2)]
    check(f"{name}：戰鬥中看到它、連看兩張，四種流程都不點、不拉", all(a["kind"] == "wait" for _, a in acts), acts)
    for mode in ("stage1", "stage2"):
        SS_CALLS.clear()
        d = Dev([BATTLE, (items, png), (items, png), BATTLE, CLEAR, RESULT, BACK], name=dev)
        r, _ = solo(d, acc={"ss": mode, "no_open_tap": True})
        check(f"　{name} 夾在戰鬥中連兩張（單人、SS {mode}）：沒問過 SS、沒點 SS、沒拉，照常打完", r == "done" and not SS_CALLS and not d.drags
              and not any("SS" in x for x in whys(d)), (r, SS_CALLS, whys(d), d.drags))
SS.auto, SS.hold = _auto, _hold

# ================================================================ 4. 連線的等待上限
P.NAMES.update(ipad="K2", main16pm="K.L", iphone8="A01", iphone7="A28")
P.PARTY[:] = list(P.DEVS)
P.set_status = lambda *a, **k: None
CALLS = []


class Phone:
    """msctl.Phone 的替身：只記呼叫順序（同 tools/test_coop_nav.py）。"""
    state = os.path.join(TMP, "state")
    switch = lambda self, p, save_current=True, if_changed=None: CALLS.append("switch")
    mark_left = lambda self, p: CALLS.append("left")
    kill_game = lambda self: CALLS.append("kill")
    saveback = lambda self, p: CALLS.append("save")
    resume = lambda self, p: False
    game_proc = lambda self: "1 x"
    stale_here = lambda self, p: False
    mark_pending = lambda self, p: None
    backup_unsure = lambda self, p: None
    save_live = lambda self, p, proc, backup=True: CALLS.append("live") or True
    keep_open = lambda self, p, proc: CALLS.append("keep") or True


R.orb_ledger = types.SimpleNamespace(begin=lambda *a: None, end=lambda *a: None, script_name=lambda: "t")
D.devlock = lambda: types.SimpleNamespace(lock_account=lambda *a: CALLS.append("lock") or True, unlock_account=lambda *a: CALLS.append("unlock"),
                                          account_owner=lambda p: {})
sys.modules["msctl"] = types.SimpleNamespace(sync_after_saveback=lambda *a, **k: CALLS.append("sync"))
OPTS = {"host": "ipad", "dry": False}
LIMIT_S = max(P.PRE_TIMEOUT_S, P.BATTLE_TIMEOUT_S)


_P_STOPPED = P.stopped


def coop(frames, fixed=False, dt=20.0, name="iphone8", give_up=5):
    """一台加入者從 run_worker 開始跑（和正式一樣）。回 (日誌, 假裝置, 走了幾秒)。
    give_up：假時鐘走超過這麼多倍時限還沒結束就當成無限等，用停止旗標收掉（同 solo）；那時日誌沒有逾時的字，檢查會失敗、不會卡死。"""
    P.NAMES["iphone8"] = S.header_name(EMPTY)       # 畫面上登入的就是這個帳號
    CALLS.clear()
    P.HALT.clear()
    P.DONE.clear()
    P.DRY_DONE.clear()
    P.SEEN.pop(name, None)
    P.new_room()
    del LOGS[:]
    d_ = Dev(frames, name=name, can_switch=not fixed, dt=dt)
    d_.m = Phone()
    t = NOW[0]
    P.stopped = lambda: _P_STOPPED() or NOW[0] - t > give_up * LIMIT_S
    try:
        if fixed:
            P.run_worker(d_, P.fixed_worker, 2, "join", ["roa", "roa"], OPTS)
        else:
            P.run_worker(d_, P.small_worker, 2, "帳號", "join", ["roa", "roa"], OPTS)
    finally:
        P.stopped = _P_STOPPED
        sec_ = NOW[0] - t
    return "\n".join(LOGS), d_, sec_


# 還沒有房間的募集名單（真實畫面拿掉房間那一列，同 test_coop_nav）；戰鬥是真實的 iPhone 8 戰鬥畫面（沒有截圖檔＝認不出輪到誰，不會拉）
EMPTY = [i for i in load("bond/20261104-224806/iphone8/137.vision.json") if not (0.24 < i["y"] < 0.33)]
for what, frames, limit, text in (("進房開打前", [EMPTY], P.PRE_TIMEOUT_S, "還沒開打"), ("開打後", [BATTLE], P.BATTLE_TIMEOUT_S, "還沒打完")):
    log, d, sec = coop(frames)
    check(f"連線{what}超過 {limit} 秒：停（{sec:.0f} 秒）、存圖", text in log and "coop_timeout" in d.kept and limit < sec < limit + 120, (log[-300:], d.kept, sec))
    check("　放帳號鎖、關遊戲、不存回；通知其他台不再開新的一場", CALLS.count("lock") == CALLS.count("unlock") == 1 and "kill" in CALLS
          and not {"save", "live", "sync"} & set(CALLS) and P.HALT.is_set() and "其他台打完手上這一場就停" in log, (CALLS, P.HALT.is_set()))
    log, d, sec = coop(frames, fixed=True, name="main16pm")
    check("　主手機這種不換帳號的也一樣：停、通知其他台", text in log and "coop_timeout" in d.kept and P.HALT.is_set() and not d.drags, (log[-300:], d.kept, sec))
    other = Dev([ev("33_home")], name="iphone7")
    try:
        P.play_all(other, "join", ["roa"], "device:x", "", OPTS)
        r = "沒有停"
    except P.F.RoundFailed as e:
        r = str(e)
    check("　另一台要開下一場時：看到通知就停、一下都沒點", r == "已停止" and not other.taps and other.i == 0, (r, other.taps))
P.HALT.clear()

# ================================================================ 5. 體力、怪物箱、換日：走完整個主迴圈
ST_IPAD, ST_IP, ORB = load("bond/ipad_stamina.vision.json", "ipad"), load("stamina_1208/iphone_stamina.rebuilt.json"), load("stamina_1208/orb_stamina.rebuilt.json")
zero = lambda items: [dict(i, text="體力罐持有數：0個") if "持有數" in i["text"] else i for i in items]       # 改過文字
CANS = dict(ROA, stamina_cans=True)
for name, scr in (("活動", E), ("訓練冒險", T)):
    for what, items in (("iPad 真圖，改過文字：持有數 0", zero(ST_IPAD)), ("iPhone 手動重建，持有數 0", zero(ST_IP)), ("手動重建：只有寶珠的回體力視窗", ORB)):
        d = Dev([items])
        r, _ = solo(d, scr, tgt=CANS)
        check(f"{name} 體力不夠（{what}）：第一張就停、一下都沒點", r not in ("沒有停", "done") and d.i == 1 and not d.taps and not d.drags, (r, d.i, d.taps))
BL.STOP.clear()
for name, items in (("主手機（真實）", load("event_main/10_after_boxfull.json")), ("iPhone 7（真實）", load("coop/iphone7_box_full.vision.json")),
                    ("iPad（真實）", load("coop/ipad_box_full.vision.json", "ipad"))):
    for n, scr in (("活動", E), ("訓練冒險", T), ("書庫", L)):
        d = Dev([ev("02"), items])
        r, _ = solo(d, scr, tgt=LIB if scr is L else ROA, acc=LAY)
        bad = [t for t in whys(d) if not t.startswith("主選單：")]
        check(f"怪物箱滿（{name}，{n}）：停，擴充／合成／出售都沒點", "怪物箱已滿" in r and not bad, (r, whys(d)))
    d = Dev([ev("02"), items])
    r, _ = solo(d, L, tgt=LIB, acc=NO_KEY)
    check(f"怪物箱滿（{name}，書庫重打、不知道帳號）：第一步就停，一下都沒點", "A28" in r and not d.taps and not d.drags, (r, d.taps))

# ================================================================ 書庫的帳號：正式流程（play_plan → play_stage → 導航每一步）都帶得到
NO_PTS = load("library_jb8/no_points_popup.vision.json")
SEEN_KEYS, _lstep = [], L.step
L.step = lambda sc, it, m: SEEN_KEYS.append((m["acc"].get("dev"), m["acc"].get("key"))) or _lstep(sc, it, m)


def lib_plan(dev_name, sid, key, frames):
    """走真的 farm_event.play_plan；回（結果或停的原因, 假裝置, 導航每一步看到的 (裝置, 帳號)）。"""
    SEEN_KEYS.clear()
    d_ = Dev(frames, name=dev_name)
    d_.pixel = lambda x, y: None
    try:
        r_ = FE.play_plan(d_, [(sid, 1)], key, "")
    except FE.RoundFailed as e:
        r_ = str(e)
    return r_, d_, list(SEEN_KEYS)


_cfg = E._config
E._config = lambda: dict(_cfg(), library_filter_traps=["無陷阱"])
try:
    for dn in ("iphone8", "iphonexs"):
        r, d, ks = lib_plan(dn, "lib_notrap", A28, [BATTLE, CLEAR, RESULT, ev("33_home")])
        check(f"書庫重打 {dn}＋A28：從戰鬥打到結算、回主選單都沒停，每一步都帶著帳號（{len(ks)} 步）", r == (1, 1) and len(ks) >= 3 and set(ks) == {(dn, A28)}, (r, ks))
        r, d, ks = lib_plan(dn, "lib_notrap", A28, [ev("02"), ev("04_adv_menu"), ev("04_adv_menu"), NO_PTS])
        check(f"書庫重打 {dn}＋A28：主選單 → 冒險分類 → 書庫（點數不足）正常結束，每一步都帶著帳號", r == (0, 1) and len(d.taps) == 2 and set(ks) == {(dn, A28)}, (r, d.taps, ks))
        for key in ("1 羈絆主力/A01 (418615927)", f"device:{dn}"):
            r, d, ks = lib_plan(dn, "lib_notrap", key, [ev("02")])
            check(f"書庫重打 {dn}＋{key}：開始前就停，沒看畫面、沒點", "A28" in str(r) and d.i == 0 and not d.taps and not ks, (r, d.i, d.taps))
    for dn in ("main16pm", "ipad"):              # 只打目前登入的帳號（device:…）：重打不准，掃「獎勵未領取」照常
        r, d, ks = lib_plan(dn, "lib_notrap", f"device:{dn}", [ev("02")])
        check(f"書庫重打 {dn}：開始前就停，沒看畫面、沒點", "A28" in str(r) and d.i == 0 and not d.taps and not ks, (r, d.i, d.taps))
        for sid in ("lib_sweep", "lib_warp"):
            r, d, ks = lib_plan(dn, sid, f"device:{dn}", [ev("02"), ev("04_adv_menu"), ev("04_adv_menu"), NO_PTS])
            check(f"掃未領取獎勵 {dn} {sid}：主選單 → 冒險分類 → 書庫，照常走完", r == (0, 1) and len(d.taps) == 2, (r, d.taps))
            r, d, ks = lib_plan(dn, sid, f"device:{dn}", [BATTLE, CLEAR, RESULT, ev("33_home")])
            check(f"掃未領取獎勵 {dn} {sid}：戰鬥到結算照常", r == (1, 1), r)
finally:
    E._config, L.step = _cfg, _lstep
DATE = load("bond/live1106/ipad_date_changed.vision.json", "ipad")             # 真實：2026-11-06 04:02
for name, m in (("活動", E), ("書庫", L), ("訓練", T), ("連線", C), ("羈絆", S)):
    check(f"04:00「日期已改變」（真實，{name}）：認成要按 OK 的視窗", m.classify(DATE) == "info_popup", m.classify(DATE))
ok = next(i for i in DATE if S.norm(i["text"]).upper() == "OK")
for at, what in ((3, "冒險選單"), (8, "遊玩類型")):
    d = Dev(STAGE[:at] + [DATE, ev("33_home")] + STAGE)
    r, _ = solo(d)
    t = [x for x in d.taps if x[2].startswith("info_popup")]
    check(f"換日彈窗蓋在「{what}」上：只點一下 OK，回主選單重新走完一場", r == "done" and len(t) == 1 and abs(t[0][0] - ok["x"]) < 0.01 and abs(t[0][1] - ok["y"]) < 0.01
          and sum(w.startswith("選擇隊伍：出擊") for w in whys(d)) == 1, (r, t, whys(d)))

check("全程沒有碰手機", not no_phone.HITS, no_phone.HITS)
print("全部通過" if not FAILS else f"{len(FAILS)} 項失敗")
sys.exit(1 if FAILS else 0)
