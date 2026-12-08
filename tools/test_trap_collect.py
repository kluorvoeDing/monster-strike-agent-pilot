"""收圖模式（拖回合，ms/battle/collect.py，2026-12-08）的離線測試。不碰手機、不啟動伺服器、不執行任何 farm_*.py。

1. 開關沒開（MS_TRAP_COLLECT 沒設或不合法）：stall() 什麼都不做（不碰裝置、不寫 mem）；loop.py 沒有在模組層 import collect；
   智慧戰術對真實出手前截圖（tools/fixtures/smart_1208、smart_1207）的決定和有沒有設環境變數無關（smart.py 不看這個開關）。
2. 開啟時：方向避開隊友（真實截圖＋合成球位，獨立重算路線離隊友的距離）、兩個方向都擋住不拖、每波上限、換波歸零
   （只有 BATTLE 數字變大才換波，2↔3 誤讀跳動不能繞過上限）、整場上限、HP 低／讀不到不拖、HP 鎖存（讀到一次 <52% 整場不拖）、
   BOSS 攻擊倒數 1 不拖（小怪倒數 1、讀不到不擋）、當波認到目標類別 3 個回合後不拖、同一回合重拉不重算、少一顆隊友不拖、
   只限書庫關（source＝library_sweep）、例外接住。
3. 掛點整合（子行程，--loop-harness）：用 tools/test_battle_flow.py 的假裝置真的跑 play_stage，看拉弓、SS、有沒有呼叫 stall。
   放在子行程是因為那套假裝置會整個 patch 掉 time、view.load、Tracker 等全域，不能和上面的真實截圖測試混在同一個行程。
"""
import json
import math
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tools")]
os.environ.setdefault("MS_SHOTS_DIR", tempfile.mkdtemp(prefix="ms_shots_"))       # 不寫進真正的 shots.jsonl／runs.jsonl
os.environ["MS_USE_ONNX"] = "1"
for _k in ("MS_TRAP_COLLECT", "MS_TRAP_COLLECT_MAX"):
    os.environ.pop(_k, None)


def _loop_harness() -> int:
    """子行程：借 tools/test_battle_flow.py 開頭的假裝置（迴圈、Eyes、tactics、紀錄都跑真的，只換掉「從圖讀到什麼」），
    真的跑 play_stage，看掛點：拉弓角度、SS 有沒有呼叫、stall 有沒有被呼叫。回傳失敗數。"""
    path = os.path.join(ROOT, "tools", "test_battle_flow.py")
    src = open(path, encoding="utf-8").read()
    marker = "# ---------- 正常情況一定會拉"
    if marker not in src:
        print(f"❌ test_battle_flow.py 找不到「{marker}」：假裝置那一段改過了，整合測試要跟著改")
        return 1
    g = {"__file__": path, "__name__": "trap_collect_harness"}
    exec(compile(src[:src.index(marker)], path, "exec"), g)
    F, Dev, scr, act, b, A, B_, C_ = (g[k] for k in ("F", "Dev", "scr", "act", "b", "A", "B_", "C_"))
    fails = []

    def ok(name, cond, info=""):
        fails.extend([] if cond else [name])
        print(("✅ " if cond else "❌ ") + "［整合］" + name + ("" if cond else f"：{info}"))

    from ms.battle import loop as LPX
    from ms.battle import smart as SMX
    from ms.screens import event as E
    from ms.screens import library as L
    from ms.screens import training as T
    SMX.plan_smart = lambda *a, **k: ({"deg": 45.0, "mode": "x", "why": "smart"}, "")     # 智慧戰術固定 45°（看得出是不是它出手）
    SSC: list = []
    Dev.ss = lambda self: SSC.append(1) or None          # 記有沒有問 SS 位置（回 None＝不真的點）
    four = {1: A, 2: B_, 3: C_, 4: (0.6, 0.3)}
    boss = [{"text": "BOSS", "x": 0.5, "y": 0.3, "w": 0, "h": 0}]       # 畫面有 BOSS：全自動、關卡開 ss 時會放 SS
    calls: list = []
    LIB, EVT = {"id": "lib_mine", "source": "library_sweep"}, {"id": "roa", "source": "event"}

    def play(screens, target, env, aim="smart", semi=None, stall=None):
        calls.clear()
        SSC.clear()
        if env is None:
            os.environ.pop("MS_TRAP_COLLECT", None)
        else:
            os.environ["MS_TRAP_COLLECT"] = env
        if stall is not None:
            from ms.battle import collect as CLX
            CLX.stall = stall
        dev = Dev("iphone8", [{"screen": "team"}] + [b(1, four, items=boss)] * 3 + [{"screen": "end"}])
        real = getattr(screens, "classify", None), getattr(screens, "step", None)
        mod = screens in (L, E, T)
        if mod:                                  # 真的畫面模組物件（掛點要認它是不是 library），只換掉判讀畫面的兩個函式
            screens.classify, screens.step = scr, act
        logs: list = []
        try:
            r = F.play_stage(dev, {"target": dict(target), "aim": aim, "ss": True}, "", screens=screens, timeout_s=9999,
                             stopped_fn=lambda: False, log_fn=logs.append, semi_fn=semi)
        except F.RoundFailed as e:
            r = e
        finally:
            if mod:
                screens.classify, screens.step = real
        dev.logs, dev.result = logs, r
        return dev

    def ends(d):
        return [(x[3], x[4]) for x in d.drags]

    def fake(me_, *a, **k):
        calls.append(1)
        return {"deg": 90.0, "kind": "collect", "target": None, "why": "收圖模式：拖回合（測試）", "fallback": "", "route": None}

    asp = Dev("iphone8", []).aspect()
    P45, P90 = LPX.pull_deg(45.0, asp), LPX.pull_deg(90.0, asp)
    # 1. 環境變數沒設：書庫關照智慧戰術、照放 SS，而且根本沒 import collect
    d0 = play(L, LIB, None)
    ok("沒設 MS_TRAP_COLLECT：書庫關整場跑完都沒 import ms.battle.collect", "ms.battle.collect" not in sys.modules)
    ok("沒設：書庫關拉弓＝智慧戰術 45°、SS 照常問、過關", ends(d0) == [P45] and len(SSC) == 1 and d0.result == "done",
       (ends(d0), SSC, d0.result))
    d0b = play(g["Screens"], {"id": "t"}, None)
    ok("沒設：和一般單人（假畫面模組）拉弓完全一樣", ends(d0b) == ends(d0) and [x[1] for x in d0b.drags] == [x[1] for x in d0.drags],
       (d0b.drags, d0.drags))
    from ms.battle import collect as CLX
    real_stall = CLX.stall
    d0c = play(L, LIB, None, stall=fake)
    ok("沒設：就算 collect 已載入，stall 也不會被呼叫", not calls and ends(d0c) == [P45] and len(SSC) == 1, (calls, ends(d0c)))
    # 2. 設了、書庫關：照 stall 拉 90°，那一發不放 SS
    d1 = play(L, LIB, "mine", stall=fake)
    ok("設了、書庫關（screens＝library、source＝library_sweep）：呼叫 stall、拉 90°", calls and ends(d1) == [P90] and d1.result == "done",
       (calls, ends(d1), d1.result))
    ok("設了、書庫關：收圖那一發不放 SS（BOSS 戰、關卡開 ss 也不問 SS 位置）", SSC == [] and "收圖模式" in d1.drags[0][1], (SSC, d1.drags))
    d1n = play(L, LIB, "mine", stall=lambda *a, **k: calls.append(1) and None)
    ok("設了、書庫關但 stall 回 None（這一發不拖）：照智慧戰術 45°、照放 SS", calls and ends(d1n) == [P45] and len(SSC) == 1,
       (calls, ends(d1n), SSC))
    # 3. 不該介入的情況：stall 一次都不呼叫，拉弓照智慧戰術（或最近隊友）
    for name, scr_, tgt, aim, semi in (("aim＝ally（不是 smart）", L, LIB, "ally", None),
                                       ("訓練冒險（screens＝training）", T, LIB, "smart", None),
                                       ("活動關（screens＝event、source＝event）", E, EVT, "smart", None),
                                       ("畫面模組是 library 但 source＝event", L, EVT, "smart", None),
                                       ("source＝library_sweep 但畫面模組不是 library", g["Screens"], LIB, "smart", None),
                                       ("半自動", L, LIB, "smart", lambda i: None if i.get("peek") else {"deg": 10.0})):
        d = play(scr_, tgt, "mine", aim=aim, semi=semi, stall=fake)
        ok(f"設了 MS_TRAP_COLLECT，{name}：stall 沒被呼叫、有照原本方式出手、沒有收圖字樣",
           not calls and len(d.drags) >= 1 and not any("收圖" in x[1] for x in d.drags), (calls, d.drags, d.result))
        if aim == "smart" and not semi:
            ok(f"{name}：拉弓＝智慧戰術 45°、SS 照常", ends(d)[:1] == [P45] and len(SSC) >= 1, (ends(d), SSC))
    # 4. stall 丟例外：照智慧戰術出手，不中斷
    d4 = play(L, LIB, "mine", stall=lambda *a, **k: 1 / 0)
    ok("stall 丟例外：照智慧戰術 45° 出手、SS 照常、過關、日誌寫「收圖模式載入失敗」",
       ends(d4) == [P45] and len(SSC) == 1 and d4.result == "done" and any("收圖模式載入失敗" in s for s in d4.logs), (ends(d4), d4.logs))
    # 5. 真的 stall（不換掉）：活動關設了環境變數也不碰
    d5 = play(E, EVT, "mine", stall=real_stall)
    ok("真的 stall、活動關：照智慧戰術 45°、沒有收圖日誌", ends(d5) == [P45] and not any("收圖" in s for s in d5.logs), (ends(d5), d5.logs))
    os.environ.pop("MS_TRAP_COLLECT", None)
    return len(fails)


if "--loop-harness" in sys.argv:
    sys.exit(1 if _loop_harness() else 0)

from ms.battle import loop as LP  # noqa: E402,F401   先載入主迴圈：確認它沒有順便 import collect
_LOOP_IMPORTED_COLLECT = "ms.battle.collect" in sys.modules
from ms.battle import collect as CL  # noqa: E402
from ms.battle import planner as RP  # noqa: E402
from ms.battle import smart as SM  # noqa: E402
from ms.battle import view as V  # noqa: E402
from ms.core.devices import PROFILES  # noqa: E402

FX = os.path.join(ROOT, "tools", "fixtures")
D1208 = os.path.join(FX, "smart_1208")
D1207 = os.path.join(FX, "smart_1207")
FULL = (0.0, 0.0, 1.0, 1.0)
FIELD = PROFILES["iphone8"]["field"]
ASP = 750 / 1334
bad = 0


def check(name, ok, info=""):
    global bad
    bad += not ok
    print(("✅ " if ok else "❌ ") + name + ("" if ok else f"：{info}"))


class Env:
    """暫時設環境變數（離開時還原）。"""

    def __init__(self, **kw):
        self.kw, self.old = kw, {}

    def __enter__(self):
        for k, v in self.kw.items():
            self.old[k] = os.environ.get(k)
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def __exit__(self, *a):
        for k, v in self.old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


class Untouchable:
    """碰到任何屬性就丟錯：證明開關沒開時 stall() 完全不碰裝置。"""

    def __getattr__(self, k):
        raise AssertionError(f"開關沒開卻碰了裝置的 {k}")


class FakeDev:
    def __init__(self, png, name="iphone8"):
        self.name, self.last_png, self.rect = name, png, FULL
        self.profile = PROFILES[name]

    def aspect(self):
        return PROFILES[self.name]["aspect"]


def rows1208():
    out = []
    for line in open(os.path.join(D1208, "shots.jsonl"), encoding="utf-8"):
        d = json.loads(line)
        out.append(dict(d, balls={int(k): tuple(v) for k, v in d["balls"].items()},
                        png=os.path.join(D1208, f"20261208-095938_{d['n']:03d}_before.jpg")))
    return out


ROWS = rows1208()


def min_clear(start, deg, allies, targets, kind, land=None):
    """獨立重算：這個方向（CHECK_U 長的路線）離每顆隊友最近的球心距（u）。"""
    path = RP.trace(start, deg, targets, kind, ASP, max_hits=CL.MAX_SEG, field=FIELD, path_u=CL.check_u(), land=land or {})
    pts = [RP.to_u(x, y, ASP) for x, y in path]
    return min(min(RP._seg_d(RP.to_u(a[0], a[1], ASP), p, q)[0] for p, q in zip(pts, pts[1:])) for a in allies.values())


FULL_HP = {"ratio": 0.518, "at_least": True, "low": None, "why": "HP 至少 52%"}


def look_fn(seen=False, hp=FULL_HP, targets=(), land=None):
    calls = []

    def f():
        calls.append(1)
        return {"seen": seen, "hp": hp, "targets": list(targets), "land": land or {}}
    f.calls = calls
    return f


# 合成球位：自己在中間偏左，三顆隊友都在右邊，正上／正下的垂直走廊空著
SYN = {1: (0.15, 0.55), 2: (0.55, 0.62), 3: (0.75, 0.50), 4: (0.90, 0.40)}


def run(state, turn, wave=1, me=1, balls=SYN, look=None, cap=3, kind="bounce"):
    return CL.decide(state, "mine", cap, wave=wave, turn=turn, me=me, balls=balls, look=look or look_fn(),
                     aspect=ASP, field=FIELD, kind=kind)


# ================= 1. 開關沒開 =================
print("— 開關沒開 —")
check("loop.py 載入時沒有 import collect（只在設了環境變數的分支裡才 import）", not _LOOP_IMPORTED_COLLECT)
for v in (None, "", "foo", "Mine", "damage", "warp ", "1"):
    env = {} if v is None else {"MS_TRAP_COLLECT": v}
    got = CL.target_class(env)
    want = "warp" if v == "warp " else None          # 前後空白容許；大小寫、別的字都不行
    check(f"MS_TRAP_COLLECT={v!r} → {want}", got == want, got)
for v in ("damage_wall", "mine", "warp"):
    check(f"MS_TRAP_COLLECT={v} → 開", CL.target_class({"MS_TRAP_COLLECT": v}) == v)
for v, want in ((None, 3), ("2", 2), ("4", 4), ("9", 4), ("0", 1), ("-3", 1), ("x", 3), ("", 3)):
    env = {} if v is None else {"MS_TRAP_COLLECT_MAX": v}
    check(f"MS_TRAP_COLLECT_MAX={v!r} → 每波 {want} 發", CL.per_wave_max(env) == want, CL.per_wave_max(env))

for v in (None, "foo", "MINE"):
    with Env(MS_TRAP_COLLECT=v):
        mem: dict = {}
        logs: list = []
        r = CL.stall(Untouchable(), mem, {"target": {"id": "lib_mine"}}, 1, dict(SYN), 3, 7, logs.append)
        check(f"MS_TRAP_COLLECT={v!r}：stall 回 None、不碰裝置、不寫 mem、不寫日誌", r is None and mem == {} and logs == [], (r, mem, logs))

for v in ("mine", "warp"):
    for tgt in ({"id": "roa", "source": "event"}, {"id": "lib_mine"}, {"id": "t", "source": "LIBRARY_SWEEP"}, None):
        with Env(MS_TRAP_COLLECT=v):
            mem, logs = {}, []
            r = CL.stall(Untouchable(), mem, {"target": tgt} if tgt is not None else {}, 1, dict(SYN), 3, 7, logs.append)
            check(f"MS_TRAP_COLLECT={v}、關卡 {tgt}（不是書庫）：stall 回 None、不碰裝置、不寫 mem、不寫日誌",
                  r is None and mem == {} and logs == [], (r, mem, logs))
check("書庫白名單：只認 source＝library_sweep", CL.is_library({"source": "library_sweep"}) and not CL.is_library({"source": "event"})
      and not CL.is_library({}) and not CL.is_library(None))


def smart_sig(a, me, balls, kind):
    p, why = SM.decide_image(a, "lib_notrap", me, balls, kind=kind, field=FIELD)
    return json.dumps([p and {k: p[k] for k in ("deg", "mode", "why")}, why], ensure_ascii=False, sort_keys=True)


n_same = 0
cases = [(r["png"], r["me"], r["balls"], "bounce") for r in ROWS[:4]]
s1207 = json.load(open(os.path.join(D1207, "shots.json"), encoding="utf-8"))
for r in s1207[:3]:
    cases.append((os.path.join(D1207, r["key"] + "_before.jpg"), r["me"], {int(k): tuple(v) for k, v in r["balls"].items()},
                  r.get("kind") if r.get("kind") in ("pierce", "bounce") else ""))
for png, me, balls, kind in cases:
    a = V.load(png, FULL)
    with Env(MS_TRAP_COLLECT=None):
        off = smart_sig(a, me, balls, kind)
    with Env(MS_TRAP_COLLECT="mine", MS_TRAP_COLLECT_MAX="4"):
        on = smart_sig(a, me, balls, kind)
    n_same += off == on
check(f"智慧戰術在 {len(cases)} 張真實出手前截圖上的決定和開關無關（smart.py 不看 MS_TRAP_COLLECT）", n_same == len(cases),
      f"{n_same}/{len(cases)}")

# ================= 2. 開啟時：方向 =================
print("— 方向 —")
st = CL.new_state()
p, why = run(st, 1)
check("合成球位：正上的垂直走廊空著 → 拖，方向 90°", p is not None and p["deg"] == 90.0, (p and p["deg"], why))
if p:
    allies = {n: b for n, b in SYN.items() if n != 1}
    cl = min(min_clear(SYN[1], (p["deg"] + j) % 360, allies, [], k) for j in (-1, 0, 1) for k in ("bounce", "pierce"))
    check(f"獨立重算：前後 1° 離隊友最近 {cl:.0f}u > {CL.clear_u():g}u", cl > CL.clear_u(), cl)
    check("pick 格式同 tactics.choose、kind＝collect、可轉 JSON",
          set(p) >= {"deg", "kind", "target", "why", "fallback", "route"} and p["kind"] == "collect"
          and p["fallback"] == "" and json.dumps(p, allow_nan=False) is not None, p)
    check("why 明寫「收圖模式：拖回合（第 1/3 發，目標 mine，方向 90°）」",
          "收圖模式：拖回合（第 1/3 發，目標 mine，方向 90°）" in p["why"], p["why"])

# 隊友擋在自己正上方的走廊（同一直行）：正上正下來回都會經過它，±10° 也會掃到 → 不拖
SYN2 = {1: (0.15, 0.55), 2: (0.15, 0.30), 3: (0.75, 0.50), 4: (0.90, 0.40)}
p2, why2 = run(CL.new_state(), 1, balls=SYN2)
check("隊友在同一直行：兩個方向都不行 → 不拖（原因寫明第 2 顆）", p2 is None and "都會碰到隊友" in why2 and "第 2 顆" in why2, why2)

# 真實截圖（smart_1208，iPhone 8 A28 反射隊）：每一張，選到的方向獨立重算都不碰隊友；擋住的回 None
n_pick = n_none = 0
for r in ROWS:
    a = V.load(r["png"], FULL)
    targets, land = SM.scene(a, "lib_notrap", balls=r["balls"])
    look = look_fn(targets=targets, land=land)
    p, why = CL.decide(CL.new_state(), "mine", 3, wave=r["battle"], turn=1, me=r["me"], balls=r["balls"], look=look,
                       aspect=ASP, field=FIELD, kind="bounce")
    allies = {n: b for n, b in r["balls"].items() if n != r["me"]}
    if p:
        n_pick += 1
        cl = min(min_clear(r["balls"][r["me"]], (p["deg"] + j) % 360, allies, targets, "bounce", land) for j in (-1, 0, 1))
        check(f"真實截圖第 {r['n']} 發（第 {r['me']} 顆）：選 {p['deg']:g}°，獨立重算離隊友 {cl:.0f}u > {CL.clear_u():g}u",
              cl > CL.clear_u() and min(abs(p["deg"] - 90), abs(p["deg"] - 270)) <= 10, (p["deg"], cl))
    else:
        n_none += 1
        check(f"真實截圖第 {r['n']} 發（第 {r['me']} 顆）：正上正下都會碰到隊友 → 不拖", "都會碰到隊友" in why, why)
check(f"真實截圖 8 張：有拖得了的（{n_pick}），也有兩個方向都擋住的（{n_none}）", n_pick >= 1 and n_none >= 1, (n_pick, n_none))
# 第 3 發（第 3 顆）已知兩個方向都擋住：固定成回歸
r3 = ROWS[2]
a3 = V.load(r3["png"], FULL)
t3, l3 = SM.scene(a3, "lib_notrap", balls=r3["balls"])
p3, why3 = CL.decide(CL.new_state(), "mine", 3, wave=3, turn=1, me=3, balls=r3["balls"], look=look_fn(targets=t3, land=l3),
                     aspect=ASP, field=FIELD, kind="bounce")
check("真實截圖第 3 發：兩個方向都擋住 → 不拖、不計次數", p3 is None and "都會碰到隊友" in why3, why3)
# 真實截圖第 1 發（第 1 顆）：正 90° 前後 1° 會碰到隊友，偏 +2° 才安全 → 選最小偏角 92°
r1 = ROWS[0]
a1 = V.load(r1["png"], FULL)
t1, l1 = SM.scene(a1, "lib_notrap", balls=r1["balls"])
al1 = {n: b for n, b in r1["balls"].items() if n != 1}
c90 = CL.dir_check(r1["balls"][1], 90.0, al1, t1, ("bounce",), ASP, FIELD, l1, ())
p1r, _ = CL.decide(CL.new_state(), "mine", 3, wave=1, turn=1, me=1, balls=r1["balls"], look=look_fn(targets=t1, land=l1),
                   aspect=ASP, field=FIELD, kind="bounce")
check("真實截圖第 1 發：正 90° 不安全、改選最小偏角 92°（why 寫「偏上 +2°」）",
      not c90["ok"] and p1r is not None and p1r["deg"] == 92.0 and "偏上 +2°" in p1r["why"], (c90["why"], p1r and p1r["why"]))

# 傳送洞擋在路上：路線提早停 → 之後去哪算不出來，當成不安全
hole_land = {"holes": [{"x": 0.15 * 750, "y": 0.30 * 1334}, {"x": 0.15 * 750, "y": 0.68 * 1334}]}     # land 的座標是 u
p_h, why_h = run(CL.new_state(), 1, look=look_fn(land=hole_land))
check("正上、正下的走廊都有傳送洞：路線算不完 → 不拖", p_h is None and "傳送洞" in why_h, why_h)

# ================= 3. 上限、波次、HP、提示 =================
print("— 上限與條件 —")
st = CL.new_state()
got = [run(st, t, wave=2)[0] is not None for t in range(1, 6)]
check("每波上限 3：同一波第 4、5 回合不拖", got == [True, True, True, False, False], got)
p, why = run(st, 6, wave=2)
check("不拖的原因寫明這一波已拖 3/3", p is None and "已拖 3/3" in why, why)
p, _ = run(st, 7, wave=3)
check("換波（BATTLE 2 → 3）歸零：又可以拖，寫第 1/3 發", p is not None and "第 1/3 發" in p["why"], p and p["why"])
p, why = run(st, 8, wave=None)
check("讀不到波次（None）沿用 BATTLE 3、不歸零：第 2/3 發", p is not None and "第 2/3 發" in p["why"] and "BATTLE 3" in p["why"], p and p["why"])
# BATTLE 數字誤讀在 2↔3 間跳動：只有變大才換波，變小沿用 → 每波上限照守（2026-12-08 審查）
st = CL.new_state()
seq = [2, 3, 2, 3, None, 2, 3, 2, 3, 2, 3, 2]
got = [run(st, 100 + k, wave=w, cap=3)[0] is not None for k, w in enumerate(seq)]
check(f"波次 {seq}：BATTLE 2 拖 1 發、換到 3 後（跳回 2 也算 3）拖滿 3 發就停（共 4 發），誤讀跳回 2 不會歸零",
      got == [True] * 4 + [False] * 8 and st["wave"] == 3 and st["wave_n"] == 3 and st["total"] == 4, (got, st))
p, why = run(st, 200, wave=2, cap=3)
check("跳回 BATTLE 2：還是 BATTLE 3 的計數（已拖 3/3），不拖", p is None and "BATTLE 3" in why and "3/3" in why, why)
p, _ = run(st, 201, wave=4, cap=3)
check("真的換到 BATTLE 4（變大）才歸零：又可以拖，第 1/3 發", p is not None and "第 1/3 發" in p["why"] and st["wave"] == 4, p and p["why"])
st = CL.new_state()
for k, w in enumerate([2, 3, 2, 3]):
    run(st, 300 + k, wave=w, look=look_fn(seen=True), cap=4)
check("2↔3 跳動時當波認到的張數也不歸零（3 個回合就夠了）", st["wave"] == 3 and st["wave_seen"] == 3, st)
with Env(MS_TRAP_COLLECT_MAX="2"):
    cap = CL.per_wave_max()
st2 = CL.new_state()
got = [run(st2, t, wave=1, cap=cap)[0] is not None for t in range(1, 5)]
check("MS_TRAP_COLLECT_MAX=2：每波 2 發", got == [True, True, False, False], got)
got = [run(CL.new_state(), 1, cap=99)[0]["why"]]
check("cap 傳超過硬上限也只到 4", "/4 發" in got[0], got)

st = CL.new_state()
n = 0
for w in range(1, 10):
    for t in range(4):
        n += run(st, w * 10 + t, wave=w, cap=4)[0] is not None
check(f"整場上限 {CL.TOTAL_MAX}：9 波 × 每波 4 回合，只拖 {n} 發", n == CL.TOTAL_MAX, n)
p, why = run(st, 999, wave=20, cap=4)
check("整場滿了以後換波也不拖", p is None and f"{CL.TOTAL_MAX}/{CL.TOTAL_MAX}" in why, why)

st = CL.new_state()
p1, _ = run(st, 5)
p2, _ = run(st, 5)
check("同一回合重拉（球沒射出去）：回同一個方向、不重算次數", p1 and p2 and p1["deg"] == p2["deg"] and st["wave_n"] == 1 and st["total"] == 1
      and "重拉" in p2["why"], (st, p2 and p2["why"]))

for hp, ok, name in ((None, False, "hp.read 沒結果"), ({"ratio": None, "why": "畫面變暗"}, False, "HP 讀不到（None）"),
                     ({"ratio": 0.40, "at_least": False}, False, "HP 40%"), ({"ratio": 0.30, "at_least": False, "low": True}, False, "殘血"),
                     ({"ratio": float("nan")}, False, "HP 是 NaN"), ({"ratio": 0.518, "at_least": True}, True, "至少 52%（滿血的讀法）"),
                     ({"ratio": 0.65, "at_least": False}, False, "65% 但不是「至少」的讀法（hp.read 不會這樣回；照鎖存規則不拖）")):
    st = CL.new_state()
    p, why = run(st, 1, look=look_fn(hp=hp))
    check(f"HP {name} → {'拖' if ok else '不拖'}", (p is not None) == ok and (ok or "HP" in why), why)
    if not ok:
        check(f"HP {name}：不拖時不計次數", st["wave_n"] == 0 and st["total"] == 0, st)

# HP 鎖存：這一場讀到過一次「讀得出比例、但不是至少」→ 整場不拖（換波、之後讀到滿血都一樣）
st = CL.new_state()
p0, _ = run(st, 1, wave=1, cap=4)
p1, why1 = run(st, 2, wave=1, look=look_fn(hp={"ratio": 0.40, "at_least": False}), cap=4)
check("HP 鎖存：先拖 1 發，讀到 40% → 不拖、原因寫整場不再拖", p0 is not None and p1 is None and "整場不再拖" in why1 and st["hp_latch"], (why1, st))
lk = look_fn()
p2, why2 = run(st, 3, wave=1, look=lk, cap=4)
check("HP 鎖存：之後讀到「至少 52%」也不拖，而且不再跑 ONNX／HP（look 沒被呼叫）", p2 is None and "整場不再拖" in why2 and lk.calls == [], why2)
p3, why3 = run(st, 4, wave=2, cap=4)
check("HP 鎖存：換波（BATTLE 1 → 2）也不解除", p3 is None and "整場不再拖" in why3 and st["wave"] == 2 and st["total"] == 1, (why3, st))
p4, _ = run(CL.new_state(), 5, wave=2, cap=4)
check("HP 鎖存只在這一場：新的一場（new_state）照常拖", p4 is not None)
for hp in (None, {"ratio": None, "why": "畫面變暗"}, {"ratio": float("nan")}, {"ratio": 0.518, "at_least": True}, {"ratio": True}):
    st = CL.new_state()
    run(st, 1, look=look_fn(hp=hp))
    check(f"HP {hp}：讀不到或「至少」不鎖存", not st["hp_latch"], st)
st = CL.new_state()
st["wave_seen"] = CL.SEEN_ENOUGH
run(st, 1, look=look_fn(hp={"ratio": 0.30, "at_least": False}))
check("當波已經拍夠時讀到低 HP 也照樣鎖存", st["hp_latch"], st)

# BOSS 攻擊倒數 1：不拖（why 寫明）；小怪倒數 1、讀不到（None）、BOSS 倒數 2 不擋
B1 = {"x": 0.5, "y": 0.2, "r": 0.1, "boss": True, "cd": 1}
for tg, want, name in (([B1], False, "BOSS cd 1"), ([dict(B1, cd=None)], True, "BOSS cd None"), ([dict(B1, cd=2)], True, "BOSS cd 2"),
                       ([dict(B1, boss=False)], True, "小怪 cd 1"), ([dict(B1, boss=None)], True, "沒標 boss 的 cd 1"),
                       ([dict(B1, cd=True)], True, "cd 是 True（不是數字 1）")):
    check(f"boss_urgent：{name} → {'擋' if not want else '不擋'}", bool(CL.boss_urgent(tg)) != want, tg)
st = CL.new_state()
p, why = run(st, 1, look=look_fn(targets=[B1]))
check("BOSS 攻擊倒數 1 → 不拖，why 寫「BOSS 攻擊倒數 1」，不計次數",
      p is None and "BOSS 攻擊倒數 1" in why and st["wave_n"] == 0 and st["total"] == 0, (why, st))
t1b = [dict(e) for e in t1]
for e in t1b:
    e["cd"] = 1 if not e.get("boss") else None
p, why = CL.decide(CL.new_state(), "mine", 3, wave=1, turn=1, me=1, balls=r1["balls"], look=look_fn(targets=t1b, land=l1),
                   aspect=ASP, field=FIELD, kind="bounce")
check(f"真實截圖第 1 發：小怪全部倒數 1（{sum(1 for e in t1b if not e.get('boss'))} 隻）、BOSS 讀不到 → 照拖", p is not None, why)
t1c = [dict(e, cd=2) for e in t1]
p, why = CL.decide(CL.new_state(), "mine", 3, wave=1, turn=1, me=1, balls=r1["balls"], look=look_fn(targets=t1c, land=l1),
                   aspect=ASP, field=FIELD, kind="bounce")
check("真實截圖第 1 發：全部倒數 2 → 照拖", p is not None, why)
# 真圖（tools/fixtures/countdown，test_countdown 人工標過）：讀盤面＋attach_countdowns
from ms.battle import countdown as CD  # noqa: E402
CDX = os.path.join(FX, "countdown")
for f, want, name in (("iphone7/20261203-234611_009_before.jpg", True, "只有 BOSS 5、2、3、1"),
                      ("iphone8/20261206-054901_001_before.jpg", True, "烤豬 BOSS 2、5、1"),
                      ("iphone8/20261204-084756_004_before.jpg", False, "小怪 2、1、1、1；BOSS 3、2、5、8")):
    a = V.load(os.path.join(CDX, f), FULL)
    tg, ld = SM.scene(a, "", balls=None)
    CD.attach_countdowns(a, tg)
    p, why = run(CL.new_state(), 1, look=look_fn(targets=tg, land=ld))
    check(f"真圖 {f}（{name}）：{'BOSS 倒數 1 → 不拖' if want else '只有小怪倒數 1 → 不因倒數擋'}",
          bool(CL.boss_urgent(tg)) == want and (("BOSS 攻擊倒數 1" in why) == want) and (want or "倒數" not in why), (why, [(e.get("boss"), e.get("cd")) for e in tg]))

st = CL.new_state()
got = [run(st, t, look=look_fn(seen=True), cap=4) for t in range(1, 5)]
check("當波第 1、2 回合認到目標類別照拖，第 3 回合（已 3 張）起不拖",
      [g[0] is not None for g in got] == [True, True, False, False] and "夠了" in got[2][1], [g[1] for g in got])
p, _ = run(st, 9, wave=5, look=look_fn(seen=False), cap=4)
check("換波後認到的張數歸零：又可以拖", p is not None, st)
st = CL.new_state()
seen_turns = []
for t in (1, 1, 1, 2):
    run(st, t, look=look_fn(seen=True), cap=4)
    seen_turns.append(st["wave_seen"])
check("同一回合看很多張只算一次認到", seen_turns == [1, 1, 1, 2], seen_turns)

p, why = run(CL.new_state(), 1, balls={k: v for k, v in SYN.items() if k != 3})
check("看不到第 3 顆隊友 → 不拖", p is None and "第 3 顆" in why, why)
p, why = run(CL.new_state(), 1, me=1, balls={k: v for k, v in SYN.items() if k != 1})
check("看不到自己的球 → 不拖", p is None and "自己的球" in why, why)
p, why = CL.decide(CL.new_state(), "mine", 3, wave=1, turn=1, me=1, balls=SYN, look=look_fn(), aspect=ASP, field=None)
check("沒量過牆 → 不拖", p is None and "牆" in why, why)
lk = look_fn()
st = CL.new_state()
st.update(total=CL.TOTAL_MAX)
run(st, 1, look=lk)
check("上限已滿時不跑 ONNX／HP（look 沒被呼叫）", lk.calls == [], lk.calls)


# det_has：by_class 和 unreliable 都看，門檻 0.35
class Det:
    def __init__(self, ok=True, by=None, un=None):
        self.ok, self.by_class, self.unreliable = ok, by or {}, un or {}


check("det_has：warp 在 by_class（iPhone 可靠類別）0.50 → 有", CL.det_has(Det(by={"warp": [{"conf": 0.5}]}), "warp"))
check("det_has：mine 在 unreliable 0.36 → 有", CL.det_has(Det(un={"mine": [{"conf": 0.36}]}), "mine"))
check("det_has：mine 0.30 → 沒有", not CL.det_has(Det(un={"mine": [{"conf": 0.30}]}), "mine"))
check("det_has：別的類別不算", not CL.det_has(Det(un={"mine": [{"conf": 0.9}]}), "damage_wall"))
check("det_has：沒跑（ok=False）→ 沒有", not CL.det_has(Det(ok=False, un={"mine": [{"conf": 0.9}]}), "mine"))

# ================= 4. stall() 包裝（真實截圖、真的 ONNX；不碰手機） =================
print("— stall 包裝 —")
r7 = ROWS[6]                    # 第 7 發（第 3 顆）：正上 90° 可以
with Env(MS_TRAP_COLLECT="damage_wall", MS_TRAP_COLLECT_MAX=None):
    mem, logs = {}, []
    p = CL.stall(FakeDev(r7["png"]), mem, {"target": {"id": "lib_dw", "source": "library_sweep"}, "key": ""}, r7["me"], r7["balls"],
                 r7["battle"], 41, logs.append)
    check("真實截圖走完整流程（讀圖、ONNX include_unreliable、HP、盤面）：拖、日誌寫收圖模式，沒有出錯",
          p is not None and p["kind"] == "collect" and any("收圖模式：拖回合" in s for s in logs) and not any("出錯" in s for s in logs),
          (p and p["why"], logs))
    check("state 放在 mem['trap_collect']（一場一份）", mem.get("trap_collect", {}).get("total") == 1, mem)
    # 讀盤面處有接 attach_countdowns：把它換成「BOSS 倒數 1」→ stall 不拖、日誌寫倒數
    _att = CD.attach_countdowns
    try:
        CD.attach_countdowns = lambda a, ts: ts.append({"x": 0.5, "y": 0.15, "r": 0.08, "boss": True, "cd": 1}) or ts
        mem, logs = {}, []
        p = CL.stall(FakeDev(r7["png"]), mem, {"target": {"id": "lib_dw", "source": "library_sweep"}, "key": ""}, r7["me"], r7["balls"],
                     r7["battle"], 41, logs.append)
        check("stall 讀盤面時會呼叫 attach_countdowns：BOSS 倒數 1 → 不拖，日誌寫明", p is None and any("BOSS 攻擊倒數 1" in s for s in logs), logs)
        CD.attach_countdowns = lambda a, ts: 1 / 0
        mem, logs = {}, []
        p = CL.stall(FakeDev(r7["png"]), mem, {"target": {"id": "lib_dw", "source": "library_sweep"}, "key": ""}, r7["me"], r7["balls"],
                     r7["battle"], 41, logs.append)
        check("attach_countdowns 丟錯 → 當成讀不到倒數，照拖（不擋）", p is not None and p["kind"] == "collect", logs)
    finally:
        CD.attach_countdowns = _att


class BadDev(FakeDev):
    def aspect(self):
        raise RuntimeError("壞掉的裝置")


with Env(MS_TRAP_COLLECT="mine"):
    logs = []
    p = CL.stall(BadDev(r7["png"]), {}, {"target": {"id": "lib_mine", "source": "library_sweep"}}, r7["me"], r7["balls"], 7, 1, logs.append)
    check("模組內丟錯 → 接住回 None（交回智慧戰術），日誌寫明", p is None and any("出錯" in s for s in logs), logs)
    logs = []
    p = CL.stall(FakeDev(os.path.join(D1208, "沒有這張.jpg")), {}, {"target": {"id": "lib_mine", "source": "library_sweep"}}, r7["me"],
                 r7["balls"], 7, 1, logs.append)
    check("截圖讀不到 → 接住回 None", p is None and any("出錯" in s for s in logs), logs)

# ================= 5. 掛點整合（子行程：假裝置會 patch 全域，不和上面的真實截圖測試混在一起） =================
print("— 掛點整合（loop.play_stage，子行程） —")
import subprocess  # noqa: E402
_env = {k: v for k, v in os.environ.items() if k not in ("MS_TRAP_COLLECT", "MS_TRAP_COLLECT_MAX")}
_pr = subprocess.run([sys.executable, os.path.abspath(__file__), "--loop-harness"], env=_env, capture_output=True, text=True, timeout=300)
print(_pr.stdout.rstrip())
check("掛點整合測試（子行程）全過", _pr.returncode == 0 and "［整合］" in _pr.stdout, _pr.stderr[-2000:])

print("\nALL TESTS PASSED" if not bad else f"\n{bad} FAILED")
sys.exit(1 if bad else 0)
