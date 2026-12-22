"""全自動 Strike Shot（ms/battle/ss.py）接到所有戰鬥腳本的離線測試（2026-12-11）。不碰手機、不啟動伺服器、不寫正式檔。

涵蓋：
- 單人 loop：loop.py 裡呼叫 ss 的那段（從原始碼抽出來執行）和 2026-12-11 抽出前的原文（逐字抄在下面 OLD_BLOCK）
  對所有組合（半自動／全自動、開關、BOSS、收圖、友情試打、裝置量過與否、四格 OK 燈）點擊次數、位置、dev.ss() 呼叫次數完全一樣
  （2026-12-11 晚 OK 判斷改成 ss.ok_like 後，對照組讀到的字先換成新規則，見 run_block）。
- 連線 farm_coop._play_round：真實畫面 OCR（coop/iphone8_battle_ss_ready、coop/ipad_battle_ss_ready）走真的 coop_screens 判斷到出手；
  BOSS 戰＋OK 亮才點、點在該格 x、點在拉弓之前、shots 紀錄 ss 欄位；非 BOSS、OK 沒亮、collect、友情試打、沒量過、關卡 ss:false 都不點。
- 刷羈絆 farm_bond.shoot、訓練冒險 farm_training：沒有關卡檔，預設開（bond_config 寫 ss:false 才關）。
- 關卡檔：沒寫 ss＝開、寫 false＝關；指揮艙新關卡預設開。

**重建／合成（註明）**：
- 兩張真實 SS 畫面的 OCR 沒有「BOSS」字樣：BOSS 戰用兩種方式造——加一個合成的「BOSS」文字框，或 smart 的盤面 targets 有 boss=True（假的 plan 結果）。
- 看盤（輪到誰、球在哪）用假的 Eyes 直接給（同 tools/test_coop_nav.py 的 SmartEyes），只驗 SS 接線，不驗看盤。
"""
import json
import os
import sys
import tempfile
import textwrap

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tools")]
_TMP = tempfile.mkdtemp(prefix="ms_ss_all_")
import atexit, glob, shutil, signal, time as _time  # noqa: E401,E402  2026-12-15：結束（含失敗、例外、被終止）一定刪暫存（每跑一次約 11 MB）
atexit.register(shutil.rmtree, _TMP, True)
for _sig in (signal.SIGTERM, signal.SIGHUP):
    signal.signal(_sig, lambda n, f: sys.exit(128 + n))
for _old in glob.glob(os.path.join(os.path.dirname(_TMP), "ms_ss_all_*")):     # 被 SIGKILL 留下的：超過 2 小時才清（並行的不碰）
    try:
        if _old != _TMP and _time.time() - os.path.getmtime(_old) > 7200:
            shutil.rmtree(_old, ignore_errors=True)
    except OSError:
        pass
os.environ.setdefault("MS_SHOTS_DIR", os.path.join(_TMP, "shots"))      # 不寫進真正的 shots.jsonl／runs.jsonl
os.environ["MS_CONSOLE_DATA"] = os.path.join(_TMP, "console")            # farm_bond／web_console 的資料夾指到暫存
os.makedirs(os.environ["MS_CONSOLE_DATA"], exist_ok=True)

from ms.battle import ss as SSM  # noqa: E402
from ms.battle import loop as LP  # noqa: E402
from ms.core.devices import PROFILES, GAME_RECTS  # noqa: E402
from ms.screens import common as SC  # noqa: E402
import farm_event as FE  # noqa: E402

for k, n in (("LEDGER", "ledger.json"), ("STATUS", "status.json"), ("STOPFILE", "x.stop"), ("PAUSEFILE", "x.pause"),
             ("BOARD_DIR", "boards"), ("LOG", "event.log")):
    setattr(FE, k, os.path.join(_TMP, n))            # 不碰正式的帳本、狀態檔、停止檔、日誌（使用者可能正在用指揮艙跑）
LOGS = []
FE.log = LOGS.append
import farm_coop as P  # noqa: E402
P.log = LOGS.append
import farm_bond as FB  # noqa: E402
FB.log = LOGS.append
import farm_training as FT  # noqa: E402
import web_console as W  # noqa: E402
from ms.screens import event as E  # noqa: E402

FX = os.path.join(ROOT, "tools", "fixtures")
bad = 0


def check(name, ok, info=""):
    global bad
    bad += not ok
    print(("✅ " if ok else "❌ ") + name + ("" if ok else f"：{info}"))


assert FB.CONFIG.startswith(_TMP) and FE.LEDGER.startswith(_TMP) and FE.STOPFILE.startswith(_TMP), "沒隔離，不跑"


class Clock:
    """取代 ss.time：sleep 只記下來（不真的等）。"""
    def __init__(self):
        self.sleeps = []

    def sleep(self, s):
        self.sleeps.append(s)


CLK = Clock()
SSM.time = CLK


def items_of(rel, dev):
    """vision.json → 遊戲座標（同 tools/test_smart_tactics.py 的 ss_items：用 rect 換算、rect 外的字丟掉）。"""
    it = json.load(open(os.path.join(FX, rel), encoding="utf-8"))
    it = it if isinstance(it, list) else it["items"]
    x0, y0, x1, y1 = PROFILES[dev]["rect"]
    return [dict(i, x=(i["x"] - x0) / (x1 - x0), y=(i["y"] - y0) / (y1 - y0)) for i in it if x0 <= i["x"] <= x1]


IT8 = items_of("coop/iphone8_battle_ss_ready.vision.json", "iphone8")     # 真實：四格 OK 都亮（第 2 格是 OK＋紅圈 5，讀成「OK®」）
# 真實（2026-12-11 05:14 連線，.debug_captures/bond/iphone8/1211-051410_coop_no_target.png 原圖 OCR）：第 1、2 格 OK＋紅圈 12、8，
# OCR 讀成「OK3」(x0.0693,y0.7939)、「OKE」(x0.252,y0.8028)；第 3、4 格沒亮（只有紅圈 4、1）。舊的「正好等於 OK」整場沒放 SS
IT8B = items_of("coop/iphone8_battle_ss_badge.vision.json", "iphone8")
ITP = items_of("coop/ipad_battle_ss_ready.vision.json", "ipad")           # 真實：四格 OK 都亮
BOSS = {"text": "BOSS", "x": 0.5, "y": 0.12, "w": 0.1, "h": 0.03}          # 合成（真實這兩張沒有 BOSS 字）


class Dev:
    """替身裝置：記下 dev.ss() 呼叫次數、點擊、拉弓（同一條時間線 ev），不碰手機。measured=False＝沒量過（ss() 回 None）。"""
    can_switch, cheap_look, settle, last_png, guard_app, drag_hold_ms = False, True, 0, "", False, 120

    def __init__(self, name, measured=True, frames=None):
        self.name, self.measured, self.rect = name, measured, GAME_RECTS[name]
        self.ss_calls, self.ev, self.kept = 0, [], []
        self.frames = list(frames or [])

    def ss(self):
        self.ss_calls += 1
        return PROFILES[self.name].get("ss") if self.measured else None

    def tap(self, x, y, why):
        self.ev.append(("tap", round(x, 6), round(y, 6), why))

    def drag(self, a, b, ms, why):
        self.ev.append(("drag", why))

    def keep(self, tag):
        self.kept.append(tag)

    def aspect(self):
        return PROFILES[self.name]["aspect"]

    def in_game(self):
        return True

    def mean_rgb(self, *a):
        return (130, 117, 72)

    def look(self):
        if not self.frames:
            raise Done()
        return self.frames.pop(0)

    def taps(self):
        return [e for e in self.ev if e[0] == "tap"]


class Done(Exception):
    pass


def ss_tap(dev, slot):
    s = PROFILES[dev]["ss"]
    return ("tap", round(s["x"][slot - 1], 6), round(s["tap_y"], 6), f"SS：第 {slot} 顆（BOSS 戰，OK 亮了）")


# ======================================================================= ① 單人 loop：和抽出前逐字等價
# 2026-12-11 抽出前 ms/battle/loop.py 的原文（ss_boss 與 _play_stage 裡那一段），逐字抄來當對照組
def old_ss_boss(items, pick):
    if any("BOSS" in SC.norm(i["text"]).upper() for i in items):
        return True
    route = pick.get("route") if isinstance(pick, dict) and pick.get("kind") == "smart" else None
    return isinstance(route, dict) and any(isinstance(t, dict) and t.get("boss") is True for t in route.get("targets") or ())


OLD_BLOCK = '''
ss_done = False
want_ss = bool(semi_dec.get("ss")) if semi_dec else bool(mem_acc.get("ss")) and ss_boss(items, pick) and pick["kind"] != "collect" \\
    and (pick.get("friend") or {}).get("phase") != "trial"
ss = dev.ss() if want_ss else None
if ss and any(
        S.norm(i["text"]).upper() == "OK" and ss["ok_y"][0] <= i["y"] <= ss["ok_y"][1]
        and abs(i["x"] - ss["x"][slot - 1]) < ss.get("x_tol", 0.10) for i in items):
    dev.tap(ss["x"][slot - 1], ss["tap_y"], f"SS：第 {slot} 顆（BOSS 戰，OK 亮了）")
    time.sleep(0.3)
    ss_done = True
'''

_src = open(os.path.join(ROOT, "ms", "battle", "loop.py"), encoding="utf-8").read().splitlines()
_a = next(i for i, l in enumerate(_src) if "# 半自動：只有使用者這一發勾了 SS 才放" in l)
_b = next(i for i in range(_a, len(_src)) if _src[i].strip() == "if on_shot:")
NEW_BLOCK = textwrap.dedent("\n".join(_src[_a:_b]))
check("loop.py 呼叫 ss 的那一段找得到（從原始碼抽出來執行，不是另抄一份）", "SSM.auto(" in NEW_BLOCK and "SSM.lit_tap(" in NEW_BLOCK, NEW_BLOCK)
check("loop.ss_boss 就是 ss.ss_boss（舊名保留）", LP.ss_boss is SSM.ss_boss)
_sx = {d: [SC.slot_of_x(x) for x in PROFILES[d]["ss"]["x"]] for d in ("iphone7", "iphone8", "ipad", "main16pm")}
check("各裝置 ss.x 第 k 個落在隊伍列第 k 格（slot_of_x，和 team_bar／my_slots 同一套由左到右的格位）",
      all(v == [1, 2, 3, 4] for v in _sx.values()), _sx)


OLD_CODE, NEW_CODE = compile(OLD_BLOCK, "OLD_BLOCK", "exec"), compile(NEW_BLOCK, "loop.py 抽出段", "exec")


def run_block(code, dev, items, pick, slot, semi_dec, mem_acc, old, again=False, ss_slot=None, out=None):
    """again／ss_slot：loop 的「同一回合重拉」與「這一回合點過 SS 的那顆」（2026-12-11 新增；舊原文不看這兩個）。"""
    code = {OLD_BLOCK: OLD_CODE, NEW_BLOCK: NEW_CODE}.get(code, code)
    ns = dict(dev=dev, items=items, pick=pick, slot=slot, semi_dec=semi_dec, mem_acc=mem_acc, log_=LOGS.append, SSM=SSM,
              again=again, ss_slot=ss_slot)
    if old:
        ns.update(ss_boss=old_ss_boss, S=SC, time=CLK)
        # 2026-12-11 晚 OK 判斷改成 ss.lit（ok_like：OK＋紅圈數字的讀法也算；y 帶 ok_y 上下各放寬 OK_PAD_Y）：對照組的原文照舊
        # 「正好等於 OK、落在 ok_y」，所以餵給它的字先把 ok_like 的改寫成「OK」（只改字，位置不變），dev.ss() 回放寬後的 ok_y
        # （呼叫次數照算）。其餘逐字照舊，比的是抽出前後的接線（want／repeat／點擊／sleep）
        ns["items"] = [dict(i, text="OK") if SSM.ok_like(i["text"]) else i for i in items]
        _ss = dev.ss
        dev.ss = lambda: (lambda s_: dict(s_, ok_y=SSM.ok_band(s_)) if s_ else s_)(_ss())
    n0 = len(CLK.sleeps)
    exec(code, ns)
    if out is not None:
        out["ss_slot"] = ns["ss_slot"]
    return ns["ss_done"], dev.ss_calls, list(dev.ev), CLK.sleeps[n0:]


DIALOG = {"text": "OK", "x": 0.50, "y": 0.80, "w": 0.06, "h": 0.03}      # 合成：畫面中間的對話框 OK
MAIN_OK = [{"text": "OK", "x": x, "y": 0.746, "w": 0.05, "h": 0.02} for x in (0.065, 0.440)]   # 合成：主手機第 1、3 格 OK
ITEMS = {"iphone8 真實＋BOSS": IT8 + [BOSS], "iphone8 真實、沒 BOSS": IT8, "只有 BOSS": [BOSS], "空": [],
         "ipad 真實＋BOSS": ITP + [BOSS], "對話框 OK＋BOSS": [DIALOG, BOSS], "主手機 OK＋對話框＋BOSS": MAIN_OK + [dict(DIALOG, y=0.746), BOSS]}
SMART_B = {"kind": "smart", "target": None, "fallback": "", "route": {"targets": [{"boss": False}, {"boss": True}]}}
PICKS = {"ally": {"kind": "ally", "target": 2, "fallback": "", "route": None},
         "smart＋boss": SMART_B,
         "smart 沒 boss": {"kind": "smart", "target": None, "fallback": "", "route": {"targets": [{"boss": False}]}},
         "collect": {"kind": "collect", "target": None, "fallback": "", "route": None},
         "友情試打": dict(SMART_B, friend={"phase": "trial"}),
         "友情 follow": dict(SMART_B, friend={"phase": "follow"}),
         "semi": {"kind": "semi", "target": None, "fallback": "", "route": None}}
SEMIS = {"全自動": None, "空 dict": {}, "勾 SS": {"deg": 90, "ss": True}, "沒勾": {"deg": 90, "ss": False}, "只有角度": {"deg": 90}}
FLAGS = (None, False, True, 1, 0)
DEVS = (("iphone8", True), ("ipad", True), ("main16pm", True), ("iphone7", False))
n_case, diff, fired = 0, [], 0
for iname, items in ITEMS.items():
    for pname, pick in PICKS.items():
        for sname, semi in SEMIS.items():
            for flag in FLAGS:
                for dname, meas in DEVS:
                    for slot in (1, 2, 3, 4):
                        mem_acc = {} if flag is None else {"ss": flag}
                        r_old = run_block(OLD_BLOCK, Dev(dname, meas), items, pick, slot, semi, mem_acc, True)
                        # 首次出手（不是重拉；ss_slot 是舊回合留下的也一樣）、重拉但這顆這回合沒點過 SS：都要和抽出前逐字一樣
                        for again, ss_slot in ((False, None), (False, slot), (True, None), (True, slot % 4 + 1)):
                            r_new = run_block(NEW_BLOCK, Dev(dname, meas), items, pick, slot, semi, mem_acc, False, again, ss_slot)
                            n_case += 1
                            fired += bool(r_old[0])
                            if r_old != r_new:
                                diff.append((iname, pname, sname, flag, dname, slot, again, ss_slot, r_old, r_new))
check(f"loop 等價：{n_case} 組（{fired} 組有放 SS；含首次出手與「重拉但這回合沒點過 SS」）的 ss_done、dev.ss() 呼叫次數、點擊（位置、文字）、sleep 和抽出前完全一樣",
      not diff and fired > 100, diff[:3])

# 幾個關鍵組合寫明（同一套 run_block，對 NEW_BLOCK）
r = run_block(NEW_BLOCK, Dev("iphone8"), IT8 + [BOSS], PICKS["ally"], 1, None, {"ss": True}, False)
check("loop 全自動：BOSS 戰、第 1 格 OK 亮 → 點第 1 格、sleep 0.3", r[0] is True and r[2] == [ss_tap("iphone8", 1)] and r[3] == [0.3], r)
r = run_block(NEW_BLOCK, Dev("iphone8"), IT8 + [BOSS], PICKS["ally"], 2, None, {"ss": True}, False)
check("loop 全自動：第 2 格 OK＋紅圈讀成「OK®」（算亮）→ 點第 2 格", r[0] is True and r[2] == [ss_tap("iphone8", 2)] and r[1] == 1, r)
r = run_block(NEW_BLOCK, Dev("iphone8"), IT8B, PICKS["ally"], 2, {"deg": 90, "ss": True}, {}, False)
check("loop 半自動勾 SS（lit_tap）：真實「OKE」也算亮 → 點第 2 格", r[0] is True and r[2] == [ss_tap("iphone8", 2)], r)
r = run_block(NEW_BLOCK, Dev("iphone8"), IT8, PICKS["ally"], 1, {"deg": 90, "ss": True}, {}, False)
check("loop 半自動勾 SS：不看 BOSS、不看關卡開關，OK 亮就點", r[0] is True and r[2] == [ss_tap("iphone8", 1)], r)
r = run_block(NEW_BLOCK, Dev("iphone8"), IT8 + [BOSS], PICKS["ally"], 1, {"deg": 90}, {"ss": True}, False)
check("loop 半自動沒勾：關卡開了也不放、不呼叫 dev.ss()", r[0] is False and r[1] == 0 and r[2] == [], r)

# 同一回合重拉不重複點 SS（2026-12-11 刻意的行為改變，抽出前的原文會再點一次；上面的等價只涵蓋首次出手與「重拉但這回合沒點過」）
o = {}
r = run_block(NEW_BLOCK, Dev("iphone8"), IT8 + [BOSS], PICKS["ally"], 1, None, {"ss": True}, False, False, None, o)
check("loop 首次出手放了 SS → 記下 ss_slot＝這顆", r[0] is True and o["ss_slot"] == 1, (r, o))
r = run_block(NEW_BLOCK, Dev("iphone8"), IT8 + [BOSS], PICKS["ally"], 1, None, {"ss": True}, False, True, 1, o)
check("loop 同一回合重拉（again）、這顆已點過 SS：OK 還亮也不點、不呼叫 dev.ss()，ss_slot 保留",
      r[0] is False and r[1] == 0 and r[2] == [] and o["ss_slot"] == 1 and "重拉不再點" in LOGS[-1], (r, o, LOGS[-1:]))
r = run_block(NEW_BLOCK, Dev("iphone8"), IT8, PICKS["ally"], 1, {"deg": 90, "ss": True}, {}, False, True, 1, o)
check("loop 半自動勾 SS 的重拉也不重複點", r[0] is False and r[2] == [], r)
r = run_block(NEW_BLOCK, Dev("iphone8"), IT8 + [BOSS], PICKS["ally"], 1, None, {"ss": True}, False, False, 1, o)
check("loop 下一回合（不是 again）：照常點", r[0] is True and r[2] == [ss_tap("iphone8", 1)] and o["ss_slot"] == 1, (r, o))
r = run_block(NEW_BLOCK, Dev("iphone8"), IT8, PICKS["ally"], 1, None, {"ss": True}, False, False, 1, o)
check("loop 新的回合沒放 SS → ss_slot 清掉", r[0] is False and o["ss_slot"] is None, o)
check("ss.repeat 真值表", [SSM.repeat(a, s_, 2) for a, s_ in ((True, 2), (True, 1), (True, None), (False, 2), (1, 2))] == [True, False, False, False, True])

# ======================================================================= ② ss.auto 本身
def auto(dev, items, pick, slot, enabled=True):
    d = Dev(dev) if isinstance(dev, str) else dev
    return SSM.auto(d, items, pick, slot, enabled, LOGS.append), d


for slot, want in ((1, True), (2, True), (3, True), (4, True)):
    r, d = auto("iphone8", IT8 + [BOSS], PICKS["ally"], slot)
    check(f"真實 iphone8 畫面＋BOSS：第 {slot} 格 → {'點' if want else '不點'}", r is want and d.taps() == ([ss_tap("iphone8", slot)] if want else []), d.ev)
for slot in (1, 2, 3, 4):
    r, d = auto("ipad", ITP + [BOSS], PICKS["ally"], slot)
    check(f"真實 ipad 畫面（rect 換算）＋BOSS：第 {slot} 格點在 ss.x[{slot - 1}]", r is True and d.taps() == [ss_tap("ipad", slot)], d.ev)
r, d = auto("iphone8", IT8, PICKS["smart＋boss"], 1)
check("沒有 BOSS 字、smart 盤面 targets 有 boss=True → 算 BOSS 戰，點", r is True and d.taps() == [ss_tap("iphone8", 1)], d.ev)
r, d = auto("iphone8", IT8, PICKS["ally"], 1)
check("非 BOSS 戰（沒 BOSS 字、不是 smart）→ 不點、不呼叫 dev.ss()", r is False and not d.ev and d.ss_calls == 0, (d.ev, d.ss_calls))
r, d = auto("iphone8", [BOSS], PICKS["ally"], 1)
check("BOSS 戰但 OK 沒亮 → 不點", r is False and not d.ev and d.ss_calls == 1, d.ev)
# ---- 2026-12-11 晚：OK＋紅圈數字（真實 fixture coop/iphone8_battle_ss_badge）
check("真實 iphone8_battle_ss_badge：coop 認成 battle", P.C.classify(IT8B + [BOSS]) == "battle", P.C.classify(IT8B))
for slot, want in ((1, True), (2, True), (3, False), (4, False)):
    n0 = len(LOGS)
    r, d = auto("iphone8", IT8B + [BOSS], PICKS["ally"], slot)
    lg = LOGS[n0:]
    if want:
        check(f"真實 OK3／OKE：第 {slot} 格亮 → 點 ss.x[{slot - 1}]、不寫沒亮日誌", r is True and d.taps() == [ss_tap("iphone8", slot)] and not lg, (d.ev, lg))
    else:
        check(f"真實 OK3／OKE：第 {slot} 格沒亮 → 不點，寫一行日誌列出 SS 列讀到的 OK3、OKE（含 x,y）",
              r is False and not d.ev and len(lg) == 1 and "OK 沒亮" in lg[0] and "「OK3」(0.069,0.794)" in lg[0] and "「OKE」(0.252,0.803)" in lg[0]
              and lg[0].startswith("[iphone8] SS：第"), (d.ev, lg))
check("ok_like：OK＋紅圈的真實讀法都算（OK3 OKE OK！ OK® OK？ OK12 oKe 「OK ®」）",
      all(SSM.ok_like(t) for t in ("OK", "OK3", "OKE", "OK！", "OK®", "OK？", "OK12", "oKe", "OK ®", "OK.", "ＯＫ")))
check("ok_like：不像的不算（ON？ 0K OKAY12 K OK.L12 空字串 None BOOK）",
      not any(SSM.ok_like(t) for t in ("ON？", "0K", "OKAY12", "K", "OK.L12", "", None, "BOOK", "HP")))
_s8 = PROFILES["iphone8"]["ss"]
for dy, want in ((-0.005, True), (-0.012, False), (+0.005, True), (+0.012, False)):
    y_ = (_s8["ok_y"][0] if dy < 0 else _s8["ok_y"][1]) + dy
    r, d = auto("iphone8", [{"text": "OK3", "x": _s8["x"][0], "y": y_}, BOSS], PICKS["ally"], 1)
    check(f"y 帶放寬 {SSM.OK_PAD_Y}：OK 在 ok_y {'下' if dy < 0 else '上'}緣外 {abs(dy)}（y {y_:.3f}）→ {'點' if want else '不點'}", r is want, d.ev)
for x_ in (_s8["x"][1] + 0.034, _s8["x"][1] + 0.036):
    r, d = auto("iphone8", [{"text": "OKE", "x": x_, "y": 0.803}, BOSS], PICKS["ally"], 2)
    check(f"x 離第 2 格 {x_ - _s8['x'][1]:.3f}（x_tol 0.035）→ {'點' if x_ - _s8['x'][1] < 0.035 else '不點'}", r is (x_ - _s8["x"][1] < 0.035), d.ev)
r, d = auto("iphone8", [{"text": "OK.L", "x": 0.30, "y": 0.884}, {"text": "OK3", "x": 0.30, "y": 0.70}, BOSS], PICKS["ally"], 2)
check("名字列的「OK.L」（iPad 把 K.L 讀成 OK.L）、戰場上的 OK3：都不在 OK 帶 → 不點", r is False and not d.ev, d.ev)
r, d = auto("iphone8", [{"text": "ON？", "x": _s8["x"][0], "y": 0.80}, BOSS], PICKS["ally"], 1)
check("「ON？」（沒有真實截圖，不收）→ 不點，但寫進日誌「這一格的字」", r is False and not d.ev and "「ON？」" in LOGS[-1], LOGS[-1:])
n0 = len(LOGS)
r, d = auto(Dev("iphone8", measured=False), IT8B + [BOSS], PICKS["ally"], 1)
check("沒量過的裝置：不點，寫一行「沒量過 SS 位置」", r is False and len(LOGS) == n0 + 1 and "沒量過" in LOGS[-1], LOGS[n0:])
n0 = len(LOGS)
auto("iphone8", IT8B, PICKS["ally"], 3)
auto("iphone8", IT8B + [BOSS], PICKS["collect"], 3)
check("want() 不成立（非 BOSS 戰、收圖）：不寫沒亮日誌", len(LOGS) == n0, LOGS[n0:])
_d = Dev("iphone8")
SSM.lit_tap(_d, IT8B, 3)
check("lit_tap（半自動）沒亮：不寫日誌、dev.ss() 呼叫 1 次", _d.ss_calls == 1 and not _d.ev)
# 非戰鬥畫面不受影響：卡片 OK（新規則算亮）壓在對話框下面的真實畫面，各模式都不認成 battle（SS 只在 battle 的出手分支呼叫）
for f_ in ("zen/defeat_retry_dialog.vision.json", "fujin_raijin/defeat_retry_dialog.vision.json", "library/defeat_exit_result.vision.json"):
    it_ = items_of(f_, "main16pm")
    got_ = {SC.classify(it_), P.C.classify(it_), E.classify(it_)}
    check(f"真實 {f_}（卡片 OK＋紅圈算亮）：不是 battle（{'、'.join(sorted(got_))}），SS 不會被叫到",
          "battle" not in got_ and any(SSM.lit(it_, PROFILES["main16pm"]["ss"], k) for k in (1, 2, 3, 4)), got_)
r, d = auto("iphone8", [DIALOG, BOSS], PICKS["ally"], 3)
check("iphone8：畫面中間 x 0.50 的對話框 OK 不算第 3 格（x_tol 0.035）", r is False and not d.ev, d.ev)
# 主手機 x_tol 0.035（2026-12-11 量）：真實 fixture（bond/20261104-224806/main16pm，主手機 rect＝全畫面）
# 160：四格都是 OK＋紅圈（4、8、6、8），第 3、4 格讀成「OK®」「OK8」，2026-12-11 晚起算亮（舊規則只認第 1、2 格）
for fx, want in (("175", [True, False, True, True]), ("160", [True, True, True, True]), ("178", [True, False, True, True])):
    its = items_of(f"bond/20261104-224806/main16pm/{fx}.vision.json", "main16pm") + [BOSS]
    got = [auto("main16pm", its, PICKS["ally"], k)[0] for k in (1, 2, 3, 4)]
    check(f"真實主手機 main16pm/{fx}：四格 OK 燈 {want}（178 另有 x 0.50、y 0.605 的對話框 OK 不算）", got == want, got)
r, d = auto("main16pm", [dict(DIALOG, y=0.746), BOSS], PICKS["ally"], 3)
check("main16pm：x 0.50 的 OK 就算落在 ok_y 也不算第 3 格（x_tol 0.035；舊的 0.10 會點）", r is False and not d.ev and PROFILES["main16pm"]["ss"].get("x_tol") == 0.035, d.ev)
for dv in ("iphone7", "iphone8", "ipad", "main16pm"):
    s_ = PROFILES[dv]["ss"]
    check(f"{dv}：x 0.50 離每一格都 ≥ x_tol（對話框 OK 不會落進任何格）", all(abs(0.50 - x) >= s_.get("x_tol", 0.10) for x in s_["x"]), s_)
for pname in ("collect", "友情試打"):
    r, d = auto("iphone8", IT8 + [BOSS], PICKS[pname], 1)
    check(f"{pname} 那一發不放", r is False and not d.ev and d.ss_calls == 0, d.ev)
r, d = auto("iphone8", IT8 + [BOSS], PICKS["友情 follow"], 1)
check("友情 follow（不是試打）照放", r is True and d.taps() == [ss_tap("iphone8", 1)], d.ev)
r, d = auto(Dev("iphone8", measured=False), IT8 + [BOSS], PICKS["ally"], 1)
check("沒量過的裝置（ss() 回 None）不點", r is False and not d.ev and d.ss_calls == 1, d.ev)


class NoSS:
    name = "x"
    tap = drag = None


try:
    SSM.auto(NoSS(), IT8 + [BOSS], PICKS["ally"], 1, True)
    _nss = "沒丟例外"
except AttributeError:
    _nss = "AttributeError"
check("沒有 ss() 的裝置物件：和抽出前的 loop 一樣丟 AttributeError（不偷偷當成沒量過；替身要自己補 ss()）", _nss == "AttributeError", _nss)
for en in (False, None, 0):
    r, d = auto("iphone8", IT8 + [BOSS], PICKS["ally"], 1, en)
    check(f"開關 {en!r} → 不點、不呼叫 dev.ss()", r is False and not d.ev and d.ss_calls == 0, d.ev)
for sl in (None, 0, 5, "1"):
    r, d = auto("iphone8", IT8 + [BOSS], PICKS["ally"], sl)
    check(f"slot {sl!r}（不是 1～4）→ 不點", r is False and not d.ev, d.ev)
r, d = auto("iphone8", IT8 + [BOSS], None, 1)
check("pick 是 None：只看 BOSS／開關，照樣只在 OK 亮時點（不會因為 None 出錯）", r is True and d.taps() == [ss_tap("iphone8", 1)], d.ev)

# ======================================================================= ③ 連線 farm_coop._play_round（真實 OCR 走真的 coop_screens）
class CoopEyes:
    """假的看盤（重建，註明）：輪到第 SLOT 顆、連兩張，四顆球固定位置（同 tools/test_coop_nav.py 的 SmartEyes）。"""
    SLOT = 1
    SEQ = []             # 有給就每看一張換成清單裡的下一個（模擬輪到別人、再輪回來）
    POS = {1: (0.5, 0.62), 2: (0.3, 0.55), 3: (0.7, 0.55), 4: (0.5, 0.4)}

    def __init__(self, name, rect):
        self.slot, self.n, self.err, self.how, self.turn_t, self.pos, self.turn_id = self.SLOT, 2, "", "測試", 0.0, {}, 1

    def see(self, png, items, t, strip):
        if CoopEyes.SEQ:
            self.slot = CoopEyes.SEQ.pop(0)
        self.pos = {n: (x, y, t, "測試") for n, (x, y) in self.POS.items()}
        return self.slot

    def balls(self):
        return {n: (b[0], b[1], b[2]) for n, b in self.pos.items()}

    def ready(self, *a):
        return self.balls()

    def add(self, *a, **k):
        pass

    add_text = fired = away = interrupt = add


class Rec:
    def __init__(self):
        self.fires, self.counts = [], {}

    def fire(self, *a):
        self.fires.append(a)

    def fired(self, *a):
        pass

    observe = close = fired


class FakeTime:
    """取代 farm_coop.time（重拉測試用）：每呼叫一次 time() 前進 step 秒，sleep 不真的等。"""
    def __init__(self, step):
        self.t, self.step = 1_000_000.0, step

    def time(self):
        self.t += self.step
        return self.t

    def sleep(self, s):
        pass


def coop(dev_name, items, slot=1, ss=True, aim="ally", smart_ret=None, measured=True, pick_kind=None, frames=None, seq=(), step=0.0):
    """跑戰鬥畫面的 _play_round（frames 看完就結束；沒給就只看 items 一張）：回傳 (dev, rec)。
    seq：每一張輪到第幾顆（CoopEyes.SEQ）；step>0：換成假時鐘（每次 time() 前進 step 秒），才走得到重拉。"""
    tgt = dict(E.load_stage("roa"), aim=aim, ss=ss)
    dev = Dev(dev_name, measured, frames=frames or [items])
    CoopEyes.SEQ = list(seq)
    saved = (P.BE.Eyes, P.my_slots, P.SM.plan_smart, P.TC.choose, P.show_route, P.burst, P.save_board, P.set_status, P.FE.mark_status, P.time)
    if step:
        P.time = FakeTime(step)
    CoopEyes.SLOT = slot
    P.BE.Eyes, P.my_slots = CoopEyes, (lambda name, its: [slot])
    P.SM.plan_smart = lambda *a, **k: (smart_ret, "" if smart_ret else "測試：沒有路線")
    if pick_kind:
        _ch = P.TC.choose
        P.TC.choose = lambda *a, **k: (lambda r: (dict(r[0], **pick_kind), r[1]) if r[0] else r)(_ch(*a, **k))
    P.show_route = P.burst = P.save_board = P.set_status = P.FE.mark_status = lambda *a, **k: None
    rec = Rec()
    try:
        P.new_room()
        acc = {"target": tgt, "role": "join", "host_name": "K2", "joiners": 3}
        P._play_round(dev, acc, "device:ss_test", {"acc": acc}, rec)
    except Done:
        pass
    finally:
        (P.BE.Eyes, P.my_slots, P.SM.plan_smart, P.TC.choose, P.show_route, P.burst, P.save_board, P.set_status, P.FE.mark_status, P.time) = saved
        CoopEyes.SEQ = []
    return dev, rec


check("真實畫面 coop/iphone8_battle_ss_ready、ipad_battle_ss_ready：coop_screens 認成 battle",
      P.C.classify(IT8 + [BOSS]) == "battle" and P.C.classify(ITP + [BOSS]) == "battle", (P.C.classify(IT8), P.C.classify(ITP)))
# 主手機沒有連線 SS 的真實畫面（合成，註明）：iPhone 8 真實戰鬥畫面拿掉 OK，換上主手機 ss 位置的第 1、3 格 OK
MAIN_BATTLE = [i for i in IT8 if not SSM.ok_like(i["text"])] + MAIN_OK
for dn, its, slot in (("iphone8", IT8, 1), ("iphone8", IT8, 2), ("iphone8", IT8, 3), ("iphone8", IT8, 4), ("ipad", ITP, 2),
                      ("main16pm", MAIN_BATTLE, 3), ("iphone8", IT8B, 1), ("iphone8", IT8B, 2)):
    d, rc = coop(dn, its + [BOSS], slot)
    kinds = [e[0] for e in d.ev]
    check(f"連線 {dn} 第 {slot} 顆：BOSS 戰＋OK 亮 → 先點 SS（x＝ss.x[{slot - 1}]）再拉弓，shots 紀錄 ss=True",
          kinds == ["tap", "drag"] and d.ev[0] == ss_tap(dn, slot) and rc.fires and rc.fires[0][-1].get("ss") is True, (d.ev, rc.fires[:1]))
n0 = len(LOGS)
d, rc = coop("iphone8", IT8B + [BOSS], 3)
check("連線真實 OK3／OKE 畫面第 3 顆（沒亮）→ 不點，照樣拉弓，ss=False，日誌有一行 SS 沒亮",
      [e[0] for e in d.ev] == ["drag"] and rc.fires[0][-1].get("ss") is False and sum("OK 沒亮" in x for x in LOGS[n0:]) == 1, (d.ev, LOGS[n0:]))
d, rc = coop("iphone8", IT8, 1)
check("連線非 BOSS 戰（沒 BOSS 字、ally）→ 不點、不呼叫 dev.ss()", [e[0] for e in d.ev] == ["drag"] and d.ss_calls == 0 and rc.fires[0][-1].get("ss") is False, d.ev)
d, rc = coop("iphone8", [e for e in IT8 if not SSM.ok_like(e["text"])] + [BOSS], 1)
check("連線 BOSS 戰但 OK 沒亮 → 不點", [e[0] for e in d.ev] == ["drag"], d.ev)
d, rc = coop("iphone8", IT8 + [BOSS], 1, ss=False)
check("連線關卡 ss:false → 不點、不呼叫 dev.ss()", [e[0] for e in d.ev] == ["drag"] and d.ss_calls == 0, d.ev)
d, rc = coop("iphone8", IT8 + [BOSS], 1, measured=False)
check("連線沒量過的裝置 → 不點", [e[0] for e in d.ev] == ["drag"] and d.ss_calls == 1, d.ev)
for pk in ({"kind": "collect"}, {"friend": {"phase": "trial"}}):
    d, rc = coop("iphone8", IT8 + [BOSS], 1, pick_kind=pk)
    check(f"連線 pick {pk} → 不點", [e[0] for e in d.ev] == ["drag"] and d.ss_calls == 0, d.ev)
SMART_OK = {"deg": 80.0, "mode": "clear_balance", "why": "測試用的智慧戰術結果", "path": [[0.5, 0.6], [0.6, 0.2]],
            "targets": [{"x": 0.5, "y": 0.3, "r": 0.06, "boss": True}], "kind": "pierce"}
d, rc = coop("iphone8", IT8, 3, aim="smart", smart_ret=SMART_OK)
check("連線 smart：沒 BOSS 字、盤面 targets 有 boss=True → 算 BOSS 戰，點第 3 格", [e[0] for e in d.ev] == ["tap", "drag"] and d.ev[0] == ss_tap("iphone8", 3), d.ev)
# 同一回合重拉不重複點 SS（刻意的行為改變；假時鐘讓重拉的等待時間過去）
d, rc = coop("iphone8", None, 1, frames=[IT8 + [BOSS]] * 4, step=3.0)
k_ = [e[0] for e in d.ev]
check("連線同一回合重拉：第一發點 SS＋拉弓，之後重拉只拉弓、不再點（OK 還亮著），紀錄 ss=False",
      k_[:2] == ["tap", "drag"] and k_.count("tap") == 1 and k_.count("drag") >= 2 and all(f[-1].get("ss") is False for f in rc.fires[1:]),
      (k_, [f[-1].get("ss") for f in rc.fires]))
d, rc = coop("iphone8", None, 1, frames=[IT8 + [BOSS], IT8 + [BOSS], IT8 + [BOSS]], seq=[1, 2, 1], step=3.0)
k_ = [e[0] for e in d.ev]
check("連線確定輪到別顆（第 2 顆）後再輪回第 1 顆：新的回合，OK 亮就再點", k_ == ["tap", "drag", "tap", "drag"], k_)
_cs = open(os.path.join(ROOT, "farm_coop.py"), encoding="utf-8").read()
_i_gap, _i_ss = _cs.find("elif now - last_shot >= gap:"), _cs.find("ss_done = SSM.auto(dev, items, pick, turn, tgt.get(\"ss\"), log)")
_i_fire, _i_drag = _cs.find("rec.fire(turn, p_, q_"), _cs.find('dev.drag(p_, q_, pull_ms')
check("farm_coop 原始碼：SS 在出手間隔判斷之內、rec.fire 與拉弓之前，用 turn 當格位、關卡 ss 當開關", 0 < _i_gap < _i_ss < _i_fire < _i_drag, (_i_gap, _i_ss, _i_fire, _i_drag))

# ======================================================================= ④ 刷羈絆 farm_bond.shoot（預設開）
class BondEyes:
    """假的看盤（重建，註明）：輪到第 slot 顆（圓牌，看一張就算），四顆球固定位置。"""
    def __init__(self, slot):
        self.slot, self.how, self.n, self.turn_id, self.seen_t, self.pos = slot, "圓牌", 3, 1, 100.0, {}

    def ready(self, *a):
        return {n: (x, y, 100.0, "測試") for n, (x, y) in CoopEyes.POS.items()}

    def add(self, *a, **k):
        pass

    add_text = fired = add


def bond(dev_name, items, slot=1, cfg=None, measured=True):
    if os.path.exists(FB.CONFIG):
        os.remove(FB.CONFIG)
    if cfg is not None:
        json.dump(cfg, open(FB.CONFIG, "w", encoding="utf-8"))
    FB.ROOM["players"] = 4
    dev = Dev(dev_name, measured)
    mem = {"my_slots": [slot], "eyes": BondEyes(slot), "lucifers": (4 if slot != 4 else 1,), "rec": Rec()}
    ok = FB.shoot(dev, items, mem, [slot])
    return ok, dev, mem["rec"]


ok, d, rc = bond("iphone8", IT8 + [BOSS], 1)
check("刷羈絆（沒有設定）：BOSS 戰＋OK 亮 → 先點 SS 再拉弓，紀錄 ss=True",
      ok and [e[0] for e in d.ev] == ["tap", "drag"] and d.ev[0] == ss_tap("iphone8", 1) and rc.fires[0][-1].get("ss") is True, (d.ev, rc.fires[:1]))
# 同一回合重拉不重複點 SS（刻意的行為改變）
FB.ROOM["players"] = 4
d = Dev("iphone8")
m_ = {"my_slots": [1], "eyes": BondEyes(1), "lucifers": (4,), "rec": Rec()}
o1 = FB.shoot(d, IT8 + [BOSS], m_, [1])
m_["shot_t"] -= FB.RESHOOT_S + 1           # 重拉的等待時間過去（同一顆、中間沒確定輪到別人＝同一回合）
o2 = FB.shoot(d, IT8 + [BOSS], m_, [1])
k_ = [e[0] for e in d.ev]
check("刷羈絆同一回合重拉：第一發點 SS＋拉弓，重拉只拉弓、不再點", o1 and o2 and k_ == ["tap", "drag", "drag"]
      and m_["rec"].fires[1][-1].get("ss") is False, (k_, [f[-1].get("ss") for f in m_["rec"].fires]))
m_["shot_slot"] = None                     # 戰鬥迴圈確定輪到別人時做的事（farm_bond 的 other）：再輪回來是新的回合
o3 = FB.shoot(d, IT8 + [BOSS], m_, [1])
check("刷羈絆輪到別人後再輪回來：新的回合，OK 亮就再點", o3 and [e[0] for e in d.ev] == ["tap", "drag", "drag", "tap", "drag"], d.ev)
ok, d, rc = bond("ipad", ITP + [BOSS], 4)
check("刷羈絆 iPad 第 4 顆：點 ss.x[3]", ok and d.ev[0] == ss_tap("ipad", 4), d.ev)
ok, d, rc = bond("iphone8", IT8, 1)
check("刷羈絆非 BOSS 戰 → 不點，照樣拉弓", ok and [e[0] for e in d.ev] == ["drag"] and d.ss_calls == 0 and rc.fires[0][-1].get("ss") is False, d.ev)
ok, d, rc = bond("iphone8", IT8 + [BOSS], 2)
check("刷羈絆第 2 格 OK＋紅圈（OK®）→ 先點 SS 再拉弓", ok and [e[0] for e in d.ev] == ["tap", "drag"] and d.ev[0] == ss_tap("iphone8", 2), d.ev)
ok, d, rc = bond("iphone8", IT8B + [BOSS], 3)
check("刷羈絆真實 OK3／OKE 畫面第 3 格沒亮 → 不點，照樣拉弓", ok and [e[0] for e in d.ev] == ["drag"], d.ev)
ok, d, rc = bond("iphone8", IT8 + [BOSS], 1, measured=False)
check("刷羈絆沒量過的裝置 → 不點", ok and [e[0] for e in d.ev] == ["drag"], d.ev)
ok, d, rc = bond("iphone8", IT8 + [BOSS], 1, cfg={"ss": False})
check("刷羈絆設定 ss:false（bond_config.json）→ 不點", ok and [e[0] for e in d.ev] == ["drag"] and d.ss_calls == 0, d.ev)
if os.path.exists(FB.CONFIG):
    os.remove(FB.CONFIG)

# ======================================================================= ⑤ 訓練冒險 farm_training（mem_acc 帶 ss=True）
_ps, GOT = FT.play_stage, {}
FT.play_stage = lambda dev, mem_acc, name, **k: GOT.update(mem_acc) or "no_new"
try:
    FT.play_account(None, "acc:ss_test", "", 1, True)
finally:
    FT.play_stage = _ps
check("訓練冒險：play_account 傳給 loop 的 mem_acc 帶 ss=True", GOT.get("ss") is True, GOT)
r = run_block(NEW_BLOCK, Dev("iphone8"), IT8 + [BOSS], PICKS["ally"], 3, None, GOT, False)
check("訓練冒險：同一份 mem_acc 走 loop 那一段，BOSS 戰＋OK 亮就點", r[0] is True and r[2] == [ss_tap("iphone8", 3)], r)
_ps, _ss, GOT2 = FT.play_stage, FT.AUTO_SS, {}
FT.play_stage = lambda dev, mem_acc, name, **k: GOT2.update(mem_acc) or "no_new"
FT.AUTO_SS = False                          # 指揮艙「自動 SS」關掉 → farm_training --no-ss
try:
    FT.play_account(None, "acc:ss_test", "", 1, True)
finally:
    FT.play_stage, FT.AUTO_SS = _ps, _ss
check("訓練冒險 --no-ss：mem_acc 帶 ss=False", GOT2.get("ss") is False, GOT2)
r = run_block(NEW_BLOCK, Dev("iphone8"), IT8 + [BOSS], PICKS["ally"], 3, None, GOT2, False)
check("訓練冒險 --no-ss：BOSS 戰＋OK 亮也不點", r[0] is False and r[2] == [], r)

# ======================================================================= ⑥ 關卡檔預設、指揮艙新關卡預設
_sd = E.STAGES_DIR
E.STAGES_DIR = os.path.join(_TMP, "stages")
os.makedirs(E.STAGES_DIR, exist_ok=True)
base = {"engine": "unified", "quest_name": "測試", "nav": {"source": "event", "list_kw": ["測試"], "title_kw": "測試"}}
for sid, extra in (("no_key", {}), ("off", {"ss": False}), ("on", {"ss": True})):
    json.dump(dict(base, id=sid, **extra), open(os.path.join(E.STAGES_DIR, sid + ".json"), "w", encoding="utf-8"))
try:
    got = {s: (E.load_stage(s) or {}).get("ss") for s in ("no_key", "off", "on")}
finally:
    E.STAGES_DIR = _sd
check("關卡檔：沒寫 ss＝開、寫 false＝關、寫 true＝開", got == {"no_key": True, "off": False, "on": True}, got)
UNI = ("fushi", "kemono", "lib_dw", "lib_mine", "lib_notrap", "lib_sweep", "lib_warp", "maou", "roa",
       "xmas_beast", "xmas_king", "xmas_queen", "xmas_santathese")
st_ss = {s: json.load(open(os.path.join(ROOT, "stages", s + ".json"), encoding="utf-8")).get("ss") for s in UNI}
check("13 個統一引擎關卡檔的 ss 都是 true", all(v is True for v in st_ss.values()), st_ss)
pre, msg = W.validate_new_stage({"id": "t1", "quest_name": "測試關卡", "quest_keywords": ["測試關卡"], "title_kw": "測試關卡", "difficulty": "究極"}, set())
check("指揮艙新關卡預設 ss=True", pre is not None and pre.get("ss") is True, (pre, msg))
_html = open(os.path.join(ROOT, "console.html"), encoding="utf-8").read()
check("console.html：拿掉「連線時不會放 SS」", "連線時不會放 SS" not in _html and "連線也放" in _html)

# ======================================================================= ⑦ OK 圖形比對（2026-12-11 09:19～09:23 實測後加）
# 真實：tools/fixtures/ss_1211/（.debug_captures/bond/<裝置>/gauge/20261211-0919～0922 放手後的驗證圖，JPG q85；iPhone 7／8 是 375x667 小圖、
# iPad 1200x838 有黑邊）；.vision.json＝同一張圖的 Mac Vision OCR（ms.core.devices.vision_ocr）。每一格亮不亮是看圖逐格標的（不是看 OCR）：
#   OK＝白字 OK＋右上角回合數紅圈；數字＝只有倒數紅圈；GO＝「GO!」特效蓋住（剛放完 SS 的那顆，沒亮）
# 實測時 OCR 把亮著的 OK＋紅圈讀成「ONO」(iPhone 8 第 1 格)、「O1」(iPad 第 2 格)，這幾張圖的 OCR 則是第 2 格什麼都沒讀到；
# 舊規則（只看文字）兩台都沒放 SS。bond/20261104-224806/ipad/130 第 2 格讀成「◎1」也是同一種漏。
SS_TRUTH = {  # 檔名 → (裝置, 四格亮不亮)；註解是看圖的內容
    "ss_1211/iphone8_lit_ok10_0921.jpg": ("iphone8", [True, True, False, False]),     # OK10 OK10 4 11
    "ss_1211/iphone8_slot4_ok12_0920.jpg": ("iphone8", [False, False, False, True]),  # 6 6 8 OK12
    "ss_1211/iphone8_unlit_12_0919.jpg": ("iphone8", [False, False, False, False]),   # 12 12 12 12
    "ss_1211/iphone8_go_overlay_0921.jpg": ("iphone8", [False, False, False, False]), # 1 1 5 GO!
    "ss_1211/iphone7_lit_ok4_0922.jpg": ("iphone7", [True, True, False, False]),      # OK4 OK4 2 9
    "ss_1211/iphone7_slot4_ok10_0921.jpg": ("iphone7", [False, False, False, True]),  # 4 4 6 OK10
    "ss_1211/iphone7_unlit_10_0919.jpg": ("iphone7", [False, False, False, False]),   # 10 10 10 10
    "ss_1211/ipad_lit_ok7_0922.jpg": ("ipad", [True, True, False, False]),            # OK7 OK7 3 10
    "ss_1211/ipad_slot4_ok11_0920.jpg": ("ipad", [False, False, False, True]),        # 5 5 7 OK11
    "ss_1211/ipad_unlit_11_0919.jpg": ("ipad", [False, False, False, False]),         # 11 11 11 11
    "coop/iphone8_battle_ss_badge.jpg": ("iphone8", [True, True, False, False]),      # OK12 OK8 4 1（750x1334）
    "coop/iphone8_battle_ss_ready.png": ("iphone8", [True, True, True, True]),        # 黃 OK、OK5、OK4、黃 OK
    "coop/ipad_battle_ss_ready.png": ("ipad", [True, True, True, True]),              # 黃 OK、OK5、OK4、黃 OK
    "bond/20261104-224806/ipad/130.png": ("ipad", [True, True, True, True]),          # OK4 OK8（OCR「◎1」）OK6 OK8
}


def fx_items(rel, dev):
    return items_of(rel.rsplit(".", 1)[0] + ".vision.json", dev)


def lit_all(rel, dev, png=None):
    its, ss_ = fx_items(rel, dev), PROFILES[dev]["ss"]
    png = os.path.join(FX, rel) if png is None else png
    return [SSM.lit(its, ss_, k, png, GAME_RECTS[dev]) for k in (1, 2, 3, 4)]


for rel, (dv, want) in SS_TRUTH.items():
    got = lit_all(rel, dv)
    check(f"圖形比對 {rel}（{dv}）：四格 {want}", got == want, (got, [round(SSM.ok_pixel(os.path.join(FX, rel), GAME_RECTS[dv], PROFILES[dv]["ss"], k) or -9, 3) for k in (1, 2, 3, 4)]))
# 分數離門檻要有餘裕（防止樣板／門檻微調後剛好擦邊）
_marg = []
for rel, (dv, want) in SS_TRUTH.items():
    for k in (1, 2, 3, 4):
        sc = SSM.ok_pixel(os.path.join(FX, rel), GAME_RECTS[dv], PROFILES[dv]["ss"], k)
        if sc is None or (sc < SSM.OK_PIX_MIN + 0.04 if want[k - 1] else sc > SSM.OK_PIX_MIN - 0.04):
            _marg.append((rel, k, sc))
check(f"圖形比對：亮的格 ≥ 門檻＋0.04、沒亮的格 ≤ 門檻−0.04（門檻 {SSM.OK_PIX_MIN}）", not _marg, _marg)

# 舊規則（只看文字）在實測畫面確實漏掉：沒給截圖時第 2 格不算亮（這就是 09:21／09:22 沒放 SS 的原因）
for rel in ("ss_1211/iphone8_lit_ok10_0921.jpg", "ss_1211/ipad_lit_ok7_0922.jpg", "bond/20261104-224806/ipad/130.png"):
    dv = SS_TRUTH[rel][0]
    check(f"只看文字：{rel} 第 2 格認不出（要靠圖形比對）", SSM.lit(fx_items(rel, dv), PROFILES[dv]["ss"], 2) is False)

# 解析度／壓縮：同一張圖縮成一半（750→375）、存成 JPG q85，結果不變（越獄機 look() 是 750 PNG，gauge 驗證圖是 375 JPG）
from PIL import Image  # noqa: E402
_rs = []
for rel in ("coop/iphone8_battle_ss_badge.jpg", "coop/iphone8_battle_ss_ready.png", "ss_1211/iphone8_lit_ok10_0921.jpg",
            "ss_1211/iphone8_unlit_12_0919.jpg", "coop/ipad_battle_ss_ready.png", "ss_1211/ipad_lit_ok7_0922.jpg"):
    dv, want = SS_TRUTH[rel]
    im_ = Image.open(os.path.join(FX, rel)).convert("RGB")
    for tag, im2 in (("png", im_), ("half", im_.resize((im_.size[0] // 2, im_.size[1] // 2), Image.LANCZOS)),
                     ("double", im_.resize((im_.size[0] * 2, im_.size[1] * 2), Image.BICUBIC))):
        for ext in ("png", "jpg"):
            p_ = os.path.join(_TMP, f"rs_{tag}.{ext}")
            im2.save(p_, **({"quality": 85} if ext == "jpg" else {}))
            got = lit_all(rel, dv, p_)
            if got != want:
                _rs.append((rel, tag, ext, got))
check("圖形比對：原圖、縮一半、放大兩倍 × PNG／JPG q85，四格結果都不變", not _rs, _rs)

# 實測 OCR 的亂碼（重建：照 live log 的字與座標手造文字框）：文字規則本身仍不收，亮不亮交給圖形比對
GARBLE = {"ONO": (0.071, 0.794), "O1": (0.232, 0.789), "ON®": (0.633, 0.802), "ON2": (0.635, 0.801), "◎1": (0.232, 0.80)}
check("ok_like：實測亂碼「ONO」「O1」「ON®」「ON2」「◎1」文字規則不收（不放寬 OCR）", not any(SSM.ok_like(t) for t in GARBLE))
_g8 = [{"text": "ONO", "x": 0.071, "y": 0.794}, BOSS]
check("重建「ONO」＋沒有截圖：不算亮（和以前一樣）", SSM.lit(_g8, PROFILES["iphone8"]["ss"], 1) is False)
check("重建「ONO」＋只有倒數紅圈的真實截圖（12）：不算亮（不靠字的 O 開頭放行）",
      SSM.lit(_g8, PROFILES["iphone8"]["ss"], 1, os.path.join(FX, "ss_1211/iphone8_unlit_12_0919.jpg"), GAME_RECTS["iphone8"]) is False)
check("重建「ONO」＋OK 亮著的真實截圖：算亮",
      SSM.lit(_g8, PROFILES["iphone8"]["ss"], 1, os.path.join(FX, "ss_1211/iphone8_lit_ok10_0921.jpg"), GAME_RECTS["iphone8"]) is True)
check("ok_pixel：沒有圖、圖不存在、沒有 rect → None（只看文字）",
      [SSM.ok_pixel(a, b, PROFILES["iphone8"]["ss"], 1) for a, b in (("", GAME_RECTS["iphone8"]), (None, GAME_RECTS["iphone8"]),
                                                                       (os.path.join(_TMP, "nope.png"), GAME_RECTS["iphone8"]),
                                                                       (os.path.join(FX, "ss_1211/iphone8_lit_ok10_0921.jpg"), None))] == [None] * 4)


class ShotDev(Dev):
    """替身裝置＋最後一張截圖（dev.last_png；items 就是從這張讀的）。"""
    def __init__(self, name, png):
        super().__init__(name)
        self.last_png = os.path.join(FX, png)


for rel, slot in (("ss_1211/iphone8_lit_ok10_0921.jpg", 2), ("ss_1211/ipad_lit_ok7_0922.jpg", 2), ("ss_1211/iphone7_lit_ok4_0922.jpg", 1)):
    dv = SS_TRUTH[rel][0]
    n0 = len(LOGS)
    d = ShotDev(dv, rel)
    r = SSM.auto(d, fx_items(rel, dv) + [BOSS], PICKS["ally"], slot, True, LOGS.append)
    t_ = d.taps()
    check(f"auto（{dv}，{rel}）：第 {slot} 格文字沒認出、圖形比對亮 → 點 ss.x[{slot - 1}]，日誌註明圖形比對、不寫沒亮日誌",
          r is True and len(t_) == 1 and t_[0][1:3] == ss_tap(dv, slot)[1:3] and "文字沒認出，OK 圖形比對" in t_[0][3]
          and t_[0][3].startswith(f"SS：第 {slot} 顆（BOSS 戰，OK 亮了") and len(LOGS) == n0 and CLK.sleeps[-1] == 0.3, (d.ev, LOGS[n0:]))
# 2026-12-13：iphone8_go_overlay 第 4 格（GO!）改由 hud 判成 armed，另外在 ⑧ 測（日誌改寫「GO! 已經出來」）
for rel, slot in (("ss_1211/iphone8_unlit_12_0919.jpg", 1), ("ss_1211/ipad_unlit_11_0919.jpg", 2),
                  ("ss_1211/iphone7_unlit_10_0919.jpg", 3), ("ss_1211/iphone8_lit_ok10_0921.jpg", 3)):
    dv = SS_TRUTH[rel][0]
    n0 = len(LOGS)
    d = ShotDev(dv, rel)
    r = SSM.auto(d, fx_items(rel, dv) + [BOSS], PICKS["ally"], slot, True, LOGS.append)
    lg = LOGS[n0:]
    check(f"auto（{dv}，{rel}）：第 {slot} 格只有倒數紅圈／GO → 不點，沒亮日誌照舊並附圖形比對分數",
          r is False and not d.ev and len(lg) == 1 and "想放但 OK 沒亮" in lg[0] and f"OK 圖形比對 " in lg[0] and f"（門檻 {SSM.OK_PIX_MIN}）" in lg[0], (d.ev, lg))
d = ShotDev("iphone8", "ss_1211/iphone8_lit_ok10_0921.jpg")
check("lit_tap（半自動勾 SS）也看圖形：第 2 格亮 → 點",
      SSM.lit_tap(d, fx_items("ss_1211/iphone8_lit_ok10_0921.jpg", "iphone8"), 2) is True and d.taps()[0][1:3] == ss_tap("iphone8", 2)[1:3], d.ev)
# 2026-12-13：hud 看得到時點擊日誌多附「hud ok1 0.xx」；文字認得出就不附圖形比對（hud 關掉時和以前逐字一樣，見 ⑧）。
# 這一項固定 MS_USE_HUD_ONNX=1（整支用 =0 跑時也一樣測 hud 那條；模型載不起來就改測舊日誌）
_env = os.environ.get("MS_USE_HUD_ONNX")
os.environ["MS_USE_HUD_ONNX"] = "1"
SSM.reset()
d = ShotDev("iphone8", "coop/iphone8_battle_ss_badge.jpg")
r = SSM.auto(d, IT8B + [BOSS], PICKS["ally"], 1, True, LOGS.append)
from ms.battle import hud as _HUD  # noqa: E402
if _HUD.enabled():
    check("文字已認出 OK（OK3）：點第 1 格，日誌開頭照舊、附 hud 判斷、不附圖形比對",
          r is True and len(d.taps()) == 1 and d.taps()[0][1:3] == ss_tap("iphone8", 1)[1:3]
          and d.taps()[0][3].startswith("SS：第 1 顆（BOSS 戰，OK 亮了") and "hud ok" in d.taps()[0][3] and "圖形比對" not in d.taps()[0][3], d.ev)
else:
    check("文字已認出 OK（OK3）（hud 模型載不起來）：點擊日誌和以前逐字一樣", r is True and d.taps() == [ss_tap("iphone8", 1)], d.ev)
if _env is None:
    os.environ.pop("MS_USE_HUD_ONNX", None)
else:
    os.environ["MS_USE_HUD_ONNX"] = _env
# 2026-12-22 改用真的不是 BOSS 戰的圖（小怪波，沒有大血條）：原本用的 iphone8_lit_ok10_0921 其實是 BOSS 戰，只是 BOSS 字讀不到，
# 現在看上方血條認得出來，會放（下面另測；中頭目波在 tools/test_ss_boss_bar.py）
d = ShotDev("iphone8", "ss_1211/iphone8_lit_ok10_0921.jpg")
r = SSM.auto(d, fx_items("ss_1211/iphone8_lit_ok10_0921.jpg", "iphone8"), PICKS["ally"], 2, True, LOGS.append)
check("BOSS 字讀不到、上方血條是 BOSS 條：放，日誌註明看血條", r is True and len(d.taps()) == 1 and "看上方血條認的" in d.taps()[0][3], d.ev)
d = ShotDev("iphone7", "ss_1211/iphone7_lit_ok4_0922.jpg")
r = SSM.auto(d, fx_items("ss_1211/iphone7_lit_ok4_0922.jpg", "iphone7"), PICKS["ally"], 1, True, LOGS.append)
check("圖形比對亮但不是 BOSS 戰：照樣不點、不呼叫 dev.ss()", r is False and not d.ev and d.ss_calls == 0, d.ev)


# ======================================================================= ⑧ 隊伍列 hud＋三段（2026-12-13）
# 這一段固定 MS_USE_HUD_ONNX=1（假的 HudFrame 不需要模型檔；整支用 =0 跑時也要測到），段尾還原
_ENV8 = os.environ.get("MS_USE_HUD_ONNX")
os.environ["MS_USE_HUD_ONNX"] = "1"
# 假的 HudFrame（重建，註明）：用 hud.HudSlot／HudFrame 直接造機率；門檻用 assets/vision/hud_v1.json 的（模型檔不在時用固定值）。
# 紀錄靠 ss.note(裝置, 截圖時間, png, frame, turn_id)，png 是暫存資料夾裡不同的小檔（只用來分「是不是同一張」）。
from ms.battle import hud as HUD  # noqa: E402
_TH = dict(HUD.default().th) if HUD.default()._load() else {"active_min_prob": 0.6, "active_min_margin": 0.3, "thinking_min_prob": 0.6,
                                                              "ss_min_prob": 0.7, "ss_min_margin": 0.3, "armed_guard": 0.1}
_SSC = ("none", "ok1", "ok2", "armed")


def hframe(ss, active=None, dev="iphone8", low=()):
    """ss：四格 'none'／'ok1'／'ok2'／'armed'；active：浮起的那格；low：這幾格 SS 機率壓低（hud 看不清楚 → ss(k) 是 None）。"""
    slots = []
    for k in (1, 2, 3, 4):
        tp = [0.97, 0.015, 0.015] if k == active else [0.015, 0.015, 0.97]
        sp = [0.01] * 4
        if k in low:
            sp = [0.05, 0.47, 0.46, 0.02]
        else:
            sp[_SSC.index(ss[k - 1])] = 0.97
        slots.append(HUD.HudSlot(k, tp, sp))
    return HUD.HudFrame(slots, dev, _TH, 1.0)


_NPNG = [0]


def hshot(dev, t, fr, turn=1, rnd=None):
    """造一張「截圖」（暫存小檔）＋記進 ss 的 hud 紀錄（turn＝eyes.turn_id、rnd＝eyes.round），dev.last_png 指到它。"""
    _NPNG[0] += 1
    p_ = os.path.join(_TMP, f"hud_{_NPNG[0]}.png")
    with open(p_, "wb") as f_:
        f_.write(b"x" * _NPNG[0])
    SSM.note(dev.name, t, p_, fr, turn, rnd, LOGS.append)
    dev.last_png = p_
    return p_


def hdev(name="iphone8"):
    d = Dev(name)
    SSM.reset(name)
    return d


OKI = IT8 + [BOSS]          # 真實 OCR：四格 OK 都讀得到（文字規則四格都亮）
UNLIT = [BOSS]              # 沒有 OK 的字（文字規則不亮；沒有真截圖，圖形比對也不看）
# --- stage1 矩陣：hud 標籤 × 文字規則
_bad = []
for lab, low in (("ok1", ()), ("ok2", ()), ("none", ()), ("armed", ()), ("看不清楚", (1,))):
    for items, ocr_lit in ((OKI, True), (UNLIT, False)):
        for enabled in (True, "stage1", 1):
            d = hdev()
            hshot(d, 10.0, hframe([lab if lab in _SSC else "none", "none", "none", "none"], active=1, low=low))
            n0 = len(LOGS)
            r = SSM.auto(d, items, PICKS["ally"], 1, enabled, LOGS.append)
            # 只有一張：hud ok1／ok2 要舊規則（文字）也亮才放；舊規則沒亮的要連續兩張（下面另測）
            want_ = {"ok1": ocr_lit, "ok2": ocr_lit, "none": False, "armed": False}.get(lab, ocr_lit)
            if r is not want_ or len(d.taps()) != int(want_) or (not want_ and len(LOGS) != n0 + 1):
                _bad.append((lab, ocr_lit, enabled, r, d.ev, LOGS[n0:]))
            elif want_ and lab in ("ok1", "ok2") and f"hud {lab} 0.97" not in d.taps()[0][3]:
                _bad.append(("日誌沒寫 hud", lab, d.ev))
check("stage1（True／\"stage1\"／1）：hud ok1、ok2＋文字也亮 → 放；只有 hud 亮（一張）、none、armed → 不放並寫一行；hud 看不清楚 → 照舊文字規則",
      not _bad, _bad[:3])


def s1(seq, items=UNLIT):
    """stage1、文字沒亮：seq＝[(截圖時間, 四格標籤, turn_id)]（第 1 格輪到），最後一張是現在。回 (放了沒, dev, 日誌)。"""
    d = hdev()
    for t, labs, tid in seq:
        hshot(d, t, hframe(labs, active=1), tid)
    n0 = len(LOGS)
    return SSM.auto(d, items, PICKS["ally"], 1, True, LOGS.append), d, LOGS[n0:]


r, d, lg = s1([(10.0, ["ok1", "none", "none", "none"], 1), (10.4, ["ok2", "none", "none", "none"], 1)])
check("stage1、文字／圖形沒亮：hud 連續兩張 ok1／ok2（0.4 秒、同一回合）→ 放，點擊日誌寫「文字／圖形沒認出，hud 連續兩張」",
      r is True and len(d.taps()) == 1 and "文字／圖形沒認出，hud 連續兩張" in d.taps()[0][3], (d.ev, lg))
for name_, seq_ in (("只差 0.1 秒", [(10.0, ["ok1"] + ["none"] * 3, 1), (10.1, ["ok1"] + ["none"] * 3, 1)]),
                    ("上一張是 1.8 秒前（> 1.5，太舊）", [(10.0, ["ok1"] + ["none"] * 3, 1), (11.8, ["ok1"] + ["none"] * 3, 1)]),
                    ("上一張是別的回合", [(10.0, ["ok1"] + ["none"] * 3, 1), (10.4, ["ok1"] + ["none"] * 3, 2)]),
                    ("上一張 none", [(10.0, ["none"] * 4, 1), (10.4, ["ok1"] + ["none"] * 3, 1)])):
    r, d, lg = s1(seq_)
    check(f"stage1、文字沒亮、hud ok：{name_} → 不放（寫一行）", r is False and not d.ev and len(lg) == 1 and "只有 hud 說亮" in lg[0], (d.ev, lg))
d = hdev()
hshot(d, 10.0, hframe(["armed", "none", "none", "none"], active=1))
n0 = len(LOGS)
check("armed（GO!）：OCR 讀到 OK 也絕不點，日誌寫「GO! 已經出來…不點」",
      SSM.auto(d, OKI, PICKS["ally"], 1, True, LOGS.append) is False and not d.ev and "GO! 已經出來" in LOGS[-1] and len(LOGS) == n0 + 1, (d.ev, LOGS[n0:]))
d = hdev()
hshot(d, 10.0, hframe(["armed", "none", "none", "none"], active=1))
check("armed：半自動 lit_tap 也不點", SSM.lit_tap(d, OKI, 1) is False and not d.ev, d.ev)
d = hdev()
hshot(d, 10.0, hframe(["ok1", "none", "none", "none"], active=2))
check("hud 說輪到第 2 顆、第 1 格 ok1：hud 的 SS 判斷不採用 → 照舊文字規則（沒字就不放）",
      SSM.auto(d, UNLIT, PICKS["ally"], 1, True, LOGS.append) is False and not d.ev and "不採用" in LOGS[-1], (d.ev, LOGS[-1:]))
d = hdev()
hshot(d, 10.0, hframe(["armed", "none", "none", "none"], active=2))
check("hud 說輪到別顆、但這格是 armed：照樣不點", SSM.auto(d, OKI, PICKS["ally"], 1, True, LOGS.append) is False and not d.ev, d.ev)
for off in (False, None, 0, "off"):
    d = hdev()
    hshot(d, 10.0, hframe(["ok2", "none", "none", "none"], active=1))
    check(f"開關 {off!r} → off：hud ok2 也不放、不呼叫 dev.ss()", SSM.auto(d, OKI, PICKS["ally"], 1, off, LOGS.append) is False
          and not d.ev and d.ss_calls == 0, d.ev)


# --- stage2：連續兩張（不同截圖、≥0.25 秒、同一回合）都 ok2 才放
def s2(seq, slot=1, items=OKI, last_turn=None):
    """seq：[(截圖時間, 四格標籤, turn_id, active)]；最後一張是現在這張。回 (放了沒, dev, 這次的日誌, hold 結果)。"""
    d = hdev()
    for t, labs, tid, act in seq:
        hshot(d, t, hframe(labs, active=act), tid)
    n0 = len(LOGS)
    h = SSM.hold(d, items, PICKS["ally"], slot, "stage2", LOGS.append)
    r = SSM.auto(d, items, PICKS["ally"], slot, "stage2", LOGS.append)
    return r, d, LOGS[n0:], h


OK2, OK1, NO = ["ok2", "none", "none", "none"], ["ok1", "none", "none", "none"], ["none"] * 4
r, d, lg, h = s2([(10.0, OK2, 1, 1), (10.3, OK2, 1, 1)])
check("stage2：連續兩張 ok2（相隔 0.3 秒、同一回合）→ 放，hold 不擋，點擊日誌寫「連續兩張 ok2」",
      r is True and h is False and len(d.taps()) == 1 and "等 2 段：連續兩張 ok2" in d.taps()[0][3], (d.ev, lg))
r, d, lg, h = s2([(10.3, OK2, 1, 1)])
check("stage2：只有一張 ok2 → 不放；hold 回 True（多看一張），日誌寫原因",
      r is False and h is True and not d.ev and any("等下一張確認" in x for x in lg), lg)
r, d, lg, h = s2([(10.0, OK2, 1, 1), (10.1, OK2, 1, 1)])
check("stage2：兩張只差 0.1 秒（< 0.25）→ 不放、hold", r is False and h is True and not d.ev, lg)
r, d, lg, h = s2([(10.0, OK2, 1, 1), (10.4, OK2, 2, 1)])
check("stage2：上一張是別的回合（turn_id 不同）→ 不放、hold", r is False and h is True and not d.ev, lg)
r, d, lg, h = s2([(10.0, OK1, 1, 1), (10.4, OK2, 1, 1)])
check("stage2：ok1 → ok2 互換（全畫面黃色閃光會把白字 OK 看成 ok2）→ 這一張不放、hold，日誌寫互換",
      r is False and h is True and not d.ev and any("互換" in x for x in lg), lg)
r, d, lg, h = s2([(10.0, OK2, 1, 1), (10.4, OK1, 1, 1)])
check("stage2：ok2 → ok1 → 不放（還在第 1 段），不 hold", r is False and h is False and not d.ev and any("第 1 段" in x for x in lg), lg)
r, d, lg, h = s2([(10.0, OK1, 1, 1), (10.4, OK1, 1, 1)])
check("stage2：一直 ok1 → 不放、不 hold", r is False and h is False and not d.ev, lg)
r, d, lg, h = s2([(10.0, OK2, 1, 1), (10.4, ["armed", "none", "none", "none"], 1, 1)])
check("stage2：這一張 armed → 不放、不 hold", r is False and h is False and not d.ev and "GO!" in lg[-1], lg)
r, d, lg, h = s2([(10.0, NO, 1, 1), (10.4, NO, 1, 1)])
check("stage2：none → 不放、不 hold", r is False and h is False and not d.ev, lg)
d = hdev()
d.last_png = ""
n0 = len(LOGS)
check("stage2：沒有 hud（沒截圖／hud 關掉）→ OCR 讀到 OK 也不放（舊規則分不出段數），日誌寫原因、hold 不擋",
      SSM.hold(d, OKI, PICKS["ally"], 1, "stage2", LOGS.append) is False and SSM.auto(d, OKI, PICKS["ally"], 1, "stage2", LOGS.append) is False
      and not d.ev and "分不出第 2 段" in LOGS[-1], LOGS[n0:])
# hold 最多 STAGE2_HOLD_S 秒（截圖時間）：第一次 hold 起過了就放棄等、這一發照常拉，日誌只寫一次
d = hdev()
holds = []
for i, t in enumerate((10.0, 10.5, 11.0, 11.5, 12.0, 12.6, 13.0)):
    labs = OK1 if i % 2 == 0 else OK2                      # 一直互換：永遠不會確認
    hshot(d, t, hframe(labs, active=1), 1)
    holds.append(SSM.hold(d, OKI, PICKS["ally"], 1, "stage2", LOGS.append))
check("stage2 一直 ok1／ok2 互換：hold 最多 2 秒（之後回 False＝照常拉、不放 SS），放棄的日誌只寫一次",
      holds[1] is True and holds[-1] is False and sum("這一發不放 SS" in x for x in LOGS[-6:]) == 1, (holds, LOGS[-4:]))
# 2026-12-13 審查修正（先寫會失敗的測試）
r, d, lg, h = s2([(10.0, OK2, 1, 1), (11.8, OK2, 1, 1)])
check("stage2：上一張 ok2 是 1.8 秒前（> STAGE2_MAX_GAP_S 1.5）→ 太舊不配對：不放、hold", r is False and h is True and not d.ev
      and any("太舊" in x for x in lg), lg)
n0 = len(LOGS)
r, d, lg, h = s2([(10.0, ["ok1", "ok1", "none", "none"], 1, 1), (10.4, ["ok2", "ok2", "none", "none"], 1, 1),
                  (10.8, ["ok2", "ok2", "none", "none"], 1, 1)])
check("stage2 閃光：同一張第 1、2 格一起 ok1→ok2（全畫面黃色閃光）→ 1 秒內的 ok2 都不算：不放、hold，日誌寫閃光",
      r is False and h is True and not d.ev and any("閃光" in x for x in LOGS[n0:]), LOGS[n0:])
r, d, lg, h = s2([(10.0, ["ok1", "ok1", "none", "none"], 1, 1), (10.4, ["ok2", "ok2", "none", "none"], 1, 1),
                  (16.5, ["ok2", "ok2", "none", "none"], 1, 1), (16.9, ["ok2", "ok2", "none", "none"], 1, 1)])
check(f"stage2 閃光過了 FLASH_CHAIN_S（{SSM.FLASH_CHAIN_S:.0f} 秒）、之後連續兩張 ok2 → 放", r is True and len(d.taps()) == 1, (d.ev, lg))
# 2026-12-15 改：閃光那幾格之後每一張都還是 ok2（中間沒有間斷）→ 不算確認的期間一路延長到最多 FLASH_CHAIN_S（長閃屏）。
# 以前這組（10.4 閃光、11.5／11.9 連續 ok2）會放；現在 11.5、11.9 都接著閃光那一張、還是 ok2 → 當成閃光還沒結束，不放
r, d, lg, h = s2([(10.0, ["ok1", "ok1", "none", "none"], 1, 1), (10.4, ["ok2", "ok2", "none", "none"], 1, 1),
                  (11.5, ["ok2", "ok2", "none", "none"], 1, 1), (11.9, ["ok2", "ok2", "none", "none"], 1, 1)])
check("stage2 閃光後 1.1、1.5 秒連續兩張 ok2（閃光的格一直 ok2，可能是長閃屏）→ 不放、hold", r is False and h is True and not d.ev, (d.ev, lg))
r, d, lg, h = s2([(10.0, ["ok1", "none", "none", "none"], 1, 1), (10.4, ["ok2", "ok1", "none", "none"], 1, 1),
                  (10.8, ["ok2", "ok1", "none", "none"], 1, 1)])
check("stage2：只有自己這一格 ok1→ok2（別格沒跟著變，不是閃光）、之後連續兩張 ok2 → 放", r is True and len(d.taps()) == 1, (d.ev, lg))
# hold 上限用 eyes.round＋格（turn_id 因為一張看不清楚就換，不能讓它重算）
d = hdev()
holds = []
for i, t in enumerate((10.0, 10.5, 11.0, 11.5, 12.0, 12.6)):
    hshot(d, t, hframe(OK2, active=1), 100 + i, 3)          # 每一張 turn_id 都不同（輪次閃動），round 都是 3
    holds.append(SSM.hold(d, OKI, PICKS["ally"], 1, "stage2", LOGS.append))
check("hold 上限照 eyes.round＋格算：turn_id 每張都換也不會重算，2 秒後回 False", holds[0] is True and holds[-1] is False, holds)
d = hdev()
hshot(d, 10.0, hframe(OK2, active=1), 1, 1)
check("hold：量過 SS 位置的裝置、剛看到一張 ok2 → 擋（多看一張）",
      SSM.hold(d, OKI, PICKS["ally"], 1, "stage2", LOGS.append) is True)
d2 = Dev("iphone8", measured=False)
d2.last_png = d.last_png
check("　同一張、沒量過的裝置 → hold 回 False", SSM.hold(d2, OKI, PICKS["ally"], 1, "stage2", LOGS.append) is False)
d = hdev()
hshot(d, 10.0, hframe(OK2, active=1), 1, 1)
SSM.reset("iphone8")
hshot(d, 10.4, hframe(OK2, active=1), 1, 1)
check("SSM.reset（每一場開打）之後，上一場的那張不能拿來配對", SSM.auto(d, OKI, PICKS["ally"], 1, "stage2", LOGS.append) is False and not d.ev, d.ev)
for f_, pat in (("ms/battle/loop.py", "SSM.reset(dev.name)"), ("farm_coop.py", "SSM.reset(dev.name)"), ("farm_bond.py", "SSM.reset(dev_name)")):
    check(f"{f_}：每一場建 Eyes 時呼叫 {pat}", pat in open(os.path.join(ROOT, f_), encoding="utf-8").read())
_ls0 = open(os.path.join(ROOT, "ms", "battle", "loop.py"), encoding="utf-8").read()
check("loop.py：hold 在歸零 lost_s／stuck_s 之前（等的那幾張不算出手）",
      0 < _ls0.find("SSM.hold(dev, items, pick, slot, mem_acc.get(\"ss\"), log_)") < _ls0.find("            lost_s = stuck_s = 0.0\n            mem.pop(\"no_basis_why\""))
check("stage2：hold 只在 stage2 才擋（stage1／off 一律 False）",
      SSM.hold(hdev(), OKI, PICKS["ally"], 1, True, LOGS.append) is False and SSM.hold(hdev(), OKI, PICKS["ally"], 1, False, LOGS.append) is False)
# 原始碼：loop／farm_coop 在 SS 那一段之前呼叫 hold（重拉、半自動不呼叫）
_ls = open(os.path.join(ROOT, "ms", "battle", "loop.py"), encoding="utf-8").read()
check("loop.py：hold 在「半自動：只有使用者…」那一段之前、不是重拉、不是半自動",
      0 < _ls.find("if not semi_dec and not again and SSM.hold(dev, items, pick, slot, mem_acc.get(\"ss\"), log_):") < _ls.find("# 半自動：只有使用者這一發勾了 SS 才放"))
check("farm_coop.py：hold 在出手間隔之內、ss.auto 之前",
      _cs.find("elif now - last_shot >= gap:") < _cs.find("if not again and SSM.hold(dev, items, pick, turn, tgt.get(\"ss\"), log):") < _cs.find("ss_done = SSM.auto(dev, items, pick, turn, tgt.get(\"ss\"), log)"))
# MS_USE_HUD_ONNX=0：真截圖也不看 hud → stage1 和以前一樣（點擊日誌逐字一樣）
os.environ["MS_USE_HUD_ONNX"] = "0"
SSM.reset()
d = ShotDev("iphone8", "coop/iphone8_battle_ss_badge.jpg")
r = SSM.auto(d, IT8B + [BOSS], PICKS["ally"], 1, True, LOGS.append)
check("MS_USE_HUD_ONNX=0：文字已認出 OK（OK3）→ 點擊日誌和以前逐字一樣", r is True and d.taps() == [ss_tap("iphone8", 1)], d.ev)
d = ShotDev("iphone8", "ss_1211/iphone8_go_overlay_0921.jpg")
n0 = len(LOGS)
r = SSM.auto(d, fx_items("ss_1211/iphone8_go_overlay_0921.jpg", "iphone8") + [BOSS], PICKS["ally"], 4, True, LOGS.append)
check("MS_USE_HUD_ONNX=0：GO! 那格照舊（文字＋圖形都不亮）不點，沒亮日誌照舊", r is False and not d.ev and "想放但 OK 沒亮" in LOGS[-1], LOGS[n0:])
os.environ["MS_USE_HUD_ONNX"] = "1"

# --- 真實畫面＋真的 hud 模型（模型檔不在就跳過）
if HUD.enabled():
    SSM.reset()
    d = ShotDev("iphone8", "ss_1211/iphone8_go_overlay_0921.jpg")
    n0 = len(LOGS)
    r = SSM.auto(d, fx_items("ss_1211/iphone8_go_overlay_0921.jpg", "iphone8") + [BOSS], PICKS["ally"], 4, True, LOGS.append)
    check("真實 GO! 畫面（iphone8_go_overlay 第 4 格）：hud armed → 不點、日誌寫 GO!", r is False and not d.ev and "GO!" in LOGS[-1], LOGS[n0:])
    # 全部找得到的 GO!（armed）真實畫面（tools/fixtures；2026-12-13 另把 ml_work/hud manifest 的 9 列 armed 全部重播過：9／9 判在對的格、機率 0.97～0.98）
    for rel, dv, k_go in (("ss_1211/iphone8_go_overlay_0921.jpg", "iphone8", 4), ("gauge/main16pm_1796937466.jpg", "main16pm", 4)):
        fr_ = HUD.classify(os.path.join(FX, rel), dv)
        got_ = [fr_.ss(k) for k in (1, 2, 3, 4)] if fr_ else None
        d = ShotDev(dv, rel)
        SSM.reset(dv)
        taps_ = [SSM.auto(d, [BOSS, {"text": "OK", "x": PROFILES[dv]["ss"]["x"][k_go - 1], "y": PROFILES[dv]["ss"]["ok_y"][0], "w": 0.05, "h": 0.02}],
                          PICKS["ally"], k_go, m_, LOGS.append) for m_ in (True, "stage2")] + [SSM.lit_tap(d, [], k_go)]
        check(f"真實 GO! {rel}：hud 只有第 {k_go} 格是 armed；1 段（連重建的 OK 字也給）、2 段、半自動都不點",
              got_ is not None and got_[k_go - 1] == "armed" and got_.count("armed") == 1 and taps_ == [False, False, False] and not d.ev,
              (got_, taps_, d.ev))
    for rel, dv in (("coop/iphone8_battle_ss_ready.png", "iphone8"), ("coop/ipad_battle_ss_ready.png", "ipad")):
        fr_ = HUD.classify(os.path.join(FX, rel), dv)
        act_ = fr_.active_slot() if fr_ else None
        k2 = next((k for k in (1, 2, 3, 4) if fr_ and fr_.ss(k) == "ok2" and act_ in (None, k)), None)
        k1 = next((k for k in (1, 2, 3, 4) if fr_ and fr_.ss(k) == "ok1" and act_ in (None, k)), None)
        if not (k1 and k2):
            check(f"真實 {rel}：hud 有 ok1 與 ok2 的格（跳過：{fr_}）", True)
            continue
        its = items_of(rel.replace(".png", ".vision.json"), dv) + [BOSS]
        for k, lab in ((k1, "ok1"), (k2, "ok2")):
            d = Dev(dv)
            SSM.reset(dv)
            for i, t in enumerate((20.0, 20.4)):         # 同一張真圖複製成兩張「截圖」（不同檔）、相隔 0.4 秒、同一回合
                p_ = os.path.join(_TMP, f"real_{dv}_{k}_{i}.png")
                with open(os.path.join(FX, rel), "rb") as a_, open(p_, "wb") as b_:
                    b_.write(a_.read())
                SSM.note(dv, t, p_, HUD.classify(p_, dv), 7)
                d.last_png = p_
            r1 = SSM.auto(d, its, PICKS["ally"], k, True, LOGS.append)
            r2 = SSM.auto(d, its, PICKS["ally"], k, "stage2", LOGS.append)
            check(f"真實 {rel} 第 {k} 格（hud {lab}）：stage1 放；stage2 {'連續兩張 ok2 才放' if lab == 'ok2' else '是 ok1 不放'}",
                  r1 is True and r2 is (lab == "ok2"), (r1, r2, d.ev, LOGS[-2:]))
else:
    print("（hud 模型檔不在或 onnxruntime 載不起來：跳過真實畫面＋真模型的 hud 檢查）")
SSM.reset()

if _ENV8 is None:
    os.environ.pop("MS_USE_HUD_ONNX", None)
else:
    os.environ["MS_USE_HUD_ONNX"] = _ENV8

print("全部通過" if not bad else f"{bad} 項失敗")
sys.exit(1 if bad else 0)
