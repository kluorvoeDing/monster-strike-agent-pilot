"""弱關 BOSS 先試友情（ms/battle/friend_trial.py，2026-12-08）的離線測試。不碰手機、不啟動伺服器、不執行任何 farm_*.py。

1. 量傷害 judge（真圖：tools/fixtures/friend_trial_1208、boss_hp_1208）：部分扣血 ≥門檻有效、<門檻效果差、打光（cleared）有效、
   layer_change 有效（沒有真實樣本，合成讀值）、血條被擋未知、放了 SS 未知、進入下一波有效、end 的 cleared 下一回合核對（變暗誤判）。
2. 狀態機 step（注入假的 combo／smart）：有效後本波跟著友情、效果差本波改 smart 不再試、未知補試 1 次後走 smart（不無限重試）、
   換波重新待試、BATTLE 讀不到不換波也不開始試打、找不到合理友情不算試打也不記無效、smart 自己選撞兩個隊友不算試打（照原本 smart）、
   同一回合重拉不重算、中間夾了別的出手記未知、沒有大血條（例：main16pm BOSS 離場）＝不介入。
3. 真圖＋真的 plan_combo（FakeDev）：找得到友情的出手前畫面開始試打、找不到的照 smart；end 時刻 on_end 用真的停球後畫面量；
   main16pm 真圖（12/8 起讀得到血條）：BOSS 條 → 試打、停球後血條消失 → 有效。
4. 範圍判斷 in_scope、collect.wave_step 和原本的換波式子逐值相同。
   （loop 傳進來的波次已經用 eyes.wave_read 換算過：新的一場從 1 開始、只收 +1／+2；整合測試第 6 節用 12/8 16PM live 讀值核對）
5. 掛點整合（子行程，--loop-harness）：借 tools/test_battle_flow.py 的假裝置真的跑 loop.play_stage：試打那一發不放 SS、
   end 量測寫進那一發的紀錄、有效後跟著友情、next_turn 量測、收圖模式優先（stall 有 pick 時不試、不消耗狀態，交回後才試）、
   範圍外（非書庫／非極／非 smart／半自動／訓練冒險）完全不介入：不呼叫 friend_trial、紀錄沒有 friend 鍵、拉弓和沒有這個功能時一樣。
"""
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tools")]
os.environ.setdefault("MS_SHOTS_DIR", tempfile.mkdtemp(prefix="ms_shots_"))       # 不寫進真正的 shots.jsonl／runs.jsonl
for _k in ("MS_TRAP_COLLECT", "MS_TRAP_COLLECT_MAX"):
    os.environ.pop(_k, None)


def _loop_harness() -> int:
    """子行程：tools/test_battle_flow.py 開頭的假裝置（迴圈、Eyes、tactics、shot_log 都跑真的，只換掉「從圖讀到什麼」）。
    另外換掉 boss_hp.read／cleared（讀 VIEW[0]["bar"]／["cleared"]）、tactics.plan_combo（VIEW[0]["combo"]）、smart.plan_smart（固定 45°）。"""
    path = os.path.join(ROOT, "tools", "test_battle_flow.py")
    src = open(path, encoding="utf-8").read()
    marker = "# ---------- 正常情況一定會拉"
    if marker not in src:
        print(f"❌ test_battle_flow.py 找不到「{marker}」：假裝置那一段改過了，整合測試要跟著改")
        return 1
    g = {"__file__": path, "__name__": "friend_trial_harness"}
    exec(compile(src[:src.index(marker)], path, "exec"), g)
    F, Dev, scr, act, b, A, B_, C_, VIEW = (g[k] for k in ("F", "Dev", "scr", "act", "b", "A", "B_", "C_", "VIEW"))
    fails = []

    def ok(name, cond, info=""):
        fails.extend([] if cond else [name])
        print(("✅ " if cond else "❌ ") + "［整合］" + name + ("" if cond else f"：{info}"))

    import shot_log
    from ms.battle import boss_hp as BHX
    from ms.battle import friend_trial as FTX
    from ms.battle import loop as LPX
    from ms.battle import smart as SMX
    from ms.battle import tactics as TCX
    from ms.screens import event as E
    from ms.screens import library as L
    from ms.screens import training as T

    SMX.plan_smart = lambda *a, **k: ({"deg": 45.0, "mode": "x", "why": "smart"}, "")
    CMB = []
    TCX.plan_combo = lambda *a, **k: (CMB.append(1) or ({"deg": 30.0, "allies": [2, 3], "tier": "short"}, "")) \
        if VIEW[0].get("combo") else (CMB.append(1) or (None, "沒有前後 1 度都會經過 2 顆隊友的方向"))
    READS = []
    BHX.read = lambda png, name, allow_enemy=False: READS.append(1) or VIEW[0].get("bar")
    BHX.cleared = lambda png, name: VIEW[0].get("cleared")
    SSC: list = []
    Dev.ss = lambda self: SSC.append(1) or None
    STEPS = []
    _step = FTX.step
    FTX.step = lambda st, **k: STEPS.append(1) or _step(st, **k)
    four = {1: A, 2: B_, 3: C_, 4: (0.6, 0.3)}
    boss = [{"text": "BOSS", "x": 0.5, "y": 0.3, "w": 0, "h": 0}]
    G1 = {"ratio": 1.0, "layer": "green", "conf": "high", "why": "", "label": "BOSS"}
    Y1 = {"ratio": 1.0, "layer": "yellow", "conf": "high", "why": "", "label": "BOSS"}
    Y09 = {"ratio": 0.9, "layer": "yellow", "conf": "high", "why": "", "label": "BOSS"}
    LIBX = {"id": "lib_notrap", "source": "library_sweep", "difficulty": "極"}
    asp = Dev("iphone8", []).aspect()
    P30, P45, P90 = LPX.pull_deg(30.0, asp), LPX.pull_deg(45.0, asp), LPX.pull_deg(90.0, asp)

    def turn(slot, n=2, **kw):
        return [b(slot, four, items=boss, **kw)] * n

    def end(**kw):
        return [b(None, four, dt=3.0, **kw)]

    def play(screens, target, views, aim="smart", semi=None, env=None, stall=None):
        CMB.clear(), READS.clear(), SSC.clear(), STEPS.clear()
        if env is None:
            os.environ.pop("MS_TRAP_COLLECT", None)
        else:
            os.environ["MS_TRAP_COLLECT"] = env
        if stall is not None:
            from ms.battle import collect as CLX
            CLX.stall = stall
        shot_log.DIR = tempfile.mkdtemp()
        dev = Dev("iphone8", [{"screen": "team"}] + views + [{"screen": "end"}])
        real = getattr(screens, "classify", None), getattr(screens, "step", None)
        mod = screens in (L, E, T)
        if mod:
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
        p = os.path.join(shot_log.DIR, shot_log.FILE)
        dev.rows = [json.loads(x) for x in open(p, encoding="utf-8")] if os.path.exists(p) else []
        dev.logs, dev.result = logs, r
        dev.steps, dev.reads, dev.combos, dev.ss_asked = len(STEPS), len(READS), len(CMB), len(SSC)
        return dev

    ends = lambda d: [(x[3], x[4]) for x in d.drags]

    # 1. 試打 → end 量到打光（有效）→ 下一顆跟著友情
    d1 = play(L, LIBX, turn(1, bar=G1, combo=True) + end(bar=None, cleared=True) + turn(2, bar=Y1, combo=True))
    ok("書庫極 smart：第一發試打友情 30°、第二發本波跟著友情 30°", ends(d1) == [P30, P30] and d1.result == "done", (ends(d1), d1.result, d1.logs))
    ok("試打那一發不問 SS（BOSS 戰、關卡開 ss）；跟著友情那一發照常問 SS", d1.ss_asked == 1, d1.ss_asked)
    f0 = (d1.rows[0] if d1.rows else {}).get("friend") or {}
    ok("第一發紀錄：kind＝combo、friend phase＝trial、trial_n 1、end 時刻量到 effective（measure＝end）、before 1.0",
       d1.rows and d1.rows[0].get("kind") == "combo" and f0.get("phase") == "trial" and f0.get("trial_n") == 1
       and f0.get("result") == "effective" and f0.get("measure") == "end" and f0.get("before") == 1.0 and f0.get("ss") is False,
       (d1.rows[:1], d1.logs))
    f1 = (d1.rows[1] if len(d1.rows) > 1 else {}).get("friend") or {}
    ok("第二發紀錄：phase＝follow、result＝effective、last 是第一發的結論", f1.get("phase") == "follow" and f1.get("result") == "effective"
       and (f1.get("last") or {}).get("result") == "effective", f1)
    ok("日誌寫了試打、停球後量到、結果", any("友情試打：BATTLE 1 第 1/2 發" in s for s in d1.logs)
       and any("停球後量到" in s for s in d1.logs) and any("友情試打結果" in s and "有效" in s for s in d1.logs), d1.logs)

    # 2. 沒有 end：下一顆出手前量（next_turn），扣 10% → 效果差 → 照 smart
    d2 = play(L, LIBX, turn(1, bar=Y1, combo=True) + turn(2, bar=Y09, combo=True) + turn(3, bar=Y09, combo=True))
    ok("沒有 end 畫面：下一顆出手前量 0.1 < 門檻 → 效果差，第二、三發照智慧戰術 45°", ends(d2) == [P30, P45, P45], (ends(d2), d2.logs))
    f2 = [r.get("friend") or {} for r in d2.rows]
    ok("效果差之後的紀錄：phase＝skip、result＝weak、last.measure＝next_turn", len(f2) == 3 and f2[1].get("phase") == "skip"
       and f2[1].get("result") == "weak" and (f2[1].get("last") or {}).get("measure") == "next_turn", f2)
    ok("效果差之後同一波不再找友情（plan_combo 只在第一發呼叫）", d2.combos == 1, d2.combos)

    # 2a. 試打那一拉沒射出去、中間夾了 slot None 畫面（turn_id 會變）→ 8 秒後同一顆球重拉：仍是同一發試打、不量、不判 weak
    d2a = play(L, LIBX, turn(1, bar=Y1, combo=True) + [b(None, four, items=boss, bar=Y1)] + turn(1, n=12, bar=Y1, combo=True)
               + end(bar=None, cleared=True) + turn(2, bar=G1, combo=True))
    f2a = [r.get("friend") or {} for r in d2a.rows]
    ok("同一顆球重拉（中間夾了認不出輪到誰的畫面）：試打 30° 拉兩次、沒判 weak；停球後打光 → 有效 → 下一顆跟著友情 30°",
       ends(d2a) == [P30, P30, P30] and not any("效果差" in s for s in d2a.logs) and len(f2a) == 2
       and f2a[0].get("phase") == "trial" and f2a[0].get("result") == "effective" and len(d2a.rows[0].get("pulls") or []) == 2
       and f2a[1].get("phase") == "follow", (ends(d2a), d2a.logs, f2a))
    ok("…重拉那一拉也不問 SS（只有跟著友情那一發問）", d2a.ss_asked == 1, d2a.ss_asked)

    # 2b. plan_combo 找不到、smart 自己選了撞兩個隊友：照原本 smart（不算試打、SS 照常問）
    _ps = SMX.plan_smart
    SMX.plan_smart = lambda *a, **k: ({"deg": 45.0, "mode": "combo", "why": "smart combo"}, "")
    d2b = play(L, LIBX, turn(1, bar=Y1, combo=False) + end(bar=None, cleared=True))
    SMX.plan_smart = _ps
    f2b = (d2b.rows[0] if d2b.rows else {}).get("friend") or {}
    ok("找不到合理友情、smart 選了 mode combo：照 smart 45°、SS 照常問、紀錄 phase＝skip、不量（沒有停球後量到）",
       ends(d2b) == [P45] and d2b.ss_asked == 1 and f2b.get("phase") == "skip" and f2b.get("result") == "pending"
       and not any("停球後量到" in s for s in d2b.logs), (ends(d2b), d2b.ss_asked, f2b, d2b.logs))

    # 3. 收圖模式優先：stall 有 pick 時不試、不消耗；收圖對本波還沒結束時（stall 暫時回 None）也不接手；本波結束後才試
    from ms.battle import collect as CLX
    calls = []
    PICK90 = {"deg": 90.0, "kind": "collect", "target": None, "why": "收圖模式：拖回合（測試）", "fallback": "", "route": None}

    def fake_stall(script):
        """照 script 逐次回應：("pick", 狀態更新)＝拖回合；("none", 狀態更新)＝這一發不拖。狀態寫進 mem["trap_collect"]（同真的 decide）。"""
        def f(dev, mem, mem_acc, slot, balls, battle, turn, log):
            calls.append(1)
            kind, upd = script[min(len(calls), len(script)) - 1]
            st = mem.setdefault("trap_collect", CLX.new_state())
            st.update(upd)
            return dict(PICK90) if kind == "pick" else None
        return f
    views3 = turn(1, bar=Y1, combo=True) + end(bar=Y1, cleared=False) + turn(2, bar=Y1, combo=True) \
        + end(bar=Y1, cleared=False) + turn(3, bar=Y1, combo=True)
    # 3a. 第一發拖回合；第二發 BOSS 倒數 1 暫時不拖（本波 1/3 發、還沒拍夠）→ 不試打；第三發本波拍夠了 → 開始試打
    calls.clear()
    d3 = play(L, LIBX, views3, env="mine", stall=fake_stall([("pick", dict(wave=1, wave_n=1, total=1)),
                                                             ("none", {}),
                                                             ("none", dict(wave_seen=3))]))
    ok("收圖中：第一發拖回合 90°、第二發（BOSS 倒數 1 暫時不拖）照智慧戰術 45°、第三發（本波拍夠）才試打 30°",
       ends(d3) == [P90, P45, P30], (ends(d3), d3.logs))
    f3 = [r.get("friend") for r in d3.rows]
    ok("拖回合、暫時不拖那兩發都沒有 friend 紀錄（不算試打、不量）；第三發是 trial_n 1", len(f3) == 3 and f3[0] is None
       and f3[1] is None and (f3[2] or {}).get("phase") == "trial" and (f3[2] or {}).get("trial_n") == 1, f3)
    ok("收圖本波還沒結束那一發：SS 照原本規則問（BOSS 戰、關卡開 ss）；試打那一發不問 → 共問 1 次", d3.ss_asked == 1, d3.ss_asked)
    ok("收圖對本波還沒結束時沒進 step（只有第三發進一次）、日誌寫一次「收圖模式 BATTLE 1 還沒結束」、結束時寫「結束了，開始試打」", d3.steps == 1
       and sum("收圖模式 BATTLE 1 還沒結束" in s for s in d3.logs) == 1
       and any("收圖模式 BATTLE 1 結束了" in s for s in d3.logs), (d3.steps, d3.logs))
    # 3b. 拖滿本波上限（wave_n＝3）後 stall 回 None → 下一發開始試打
    calls.clear()
    d3b = play(L, LIBX, views3[:3] + views3[5:], env="mine",
               stall=fake_stall([("pick", dict(wave=1, wave_n=3, total=3)), ("none", {})]))
    ok("收圖本波拖滿上限（3/3）後：下一發開始試打 30°", ends(d3b) == [P90, P30] and ((d3b.rows[1] if len(d3b.rows) > 1 else {})
       .get("friend") or {}).get("phase") == "trial", (ends(d3b), d3b.logs))
    # 3c. 設了環境變數但值不合法（收圖模式實際沒開）→ 照常試打
    calls.clear()
    d3c = play(L, LIBX, turn(1, bar=Y1, combo=True), env="foo", stall=fake_stall([("none", {})]))
    ok("MS_TRAP_COLLECT 不合法（收圖沒開）：照常試打 30°", ends(d3c) == [P30], (ends(d3c), d3c.logs))
    os.environ.pop("MS_TRAP_COLLECT", None)
    calls.clear()
    d3d = play(L, LIBX, turn(1, bar=Y1, combo=True))
    ok("沒設 MS_TRAP_COLLECT：照常試打 30°、沒呼叫 stall", ends(d3d) == [P30] and not calls and (d3d.rows[0].get("friend") or {})
       .get("phase") == "trial", (ends(d3d), calls, d3d.logs))

    # 4. 範圍外：完全不介入
    base = play(g["Screens"], {"id": "t"}, turn(1, bar=G1, combo=True) + end(bar=None, cleared=True) + turn(2, bar=Y1, combo=True))
    for name, scr_, tgt, aim, semi in (("究極（不是極）", L, dict(LIBX, difficulty="究極"), "smart", None),
                                       ("沒寫難度", L, {"id": "lib_notrap", "source": "library_sweep"}, "smart", None),
                                       ("活動關（screens＝event、source＝event）", E, {"id": "roa", "source": "event", "difficulty": "極"}, "smart", None),
                                       ("畫面模組是 library 但 source＝event", L, dict(LIBX, source="event"), "smart", None),
                                       ("source＝library_sweep 但畫面模組不是 library", g["Screens"], LIBX, "smart", None),
                                       ("訓練冒險（screens＝training）", T, LIBX, "smart", None),
                                       ("aim＝combo", L, LIBX, "combo", None),
                                       ("aim＝ally", L, LIBX, "ally", None),
                                       ("半自動", L, LIBX, "smart", lambda i: None if i.get("peek") else {"deg": 10.0})):
        d = play(scr_, tgt, turn(1, bar=G1, combo=True) + end(bar=None, cleared=True) + turn(2, bar=Y1, combo=True), aim=aim, semi=semi)
        ok(f"範圍外（{name}）：沒進 friend_trial、沒讀 BOSS 血條、紀錄沒有 friend 鍵、日誌沒有友情試打",
           d.steps == 0 and d.reads == 0 and not any("friend" in r for r in d.rows) and not any("友情試打" in s for s in d.logs),
           (d.steps, d.reads, [r.get("friend") for r in d.rows], d.logs))
        if aim == "smart" and not semi:
            ok(f"範圍外（{name}）：拉弓和一般單人完全一樣（智慧戰術 45°）、SS 照常問",
               ends(d) == ends(base) == [P45, P45] and d.ss_asked == base.ss_asked == 2, (ends(d), ends(base), d.ss_asked))
    # 6. 波次（2026-12-08 16PM：BATTLE 1 讀成 7、4 讀不到；tools/fixtures/live_16pm_1208）：loop 把換算過的讀值給友情試打和收圖模式，
    #    每發的波次照真的 BATTLE 走（開場那一發讀不到時下游還是 None）。每一顆：出手前兩張＋停球後一張，三張讀值一樣（N＝None）
    def seq_views(raw):
        vs = []
        for k, r in enumerate(raw):
            vs += turn(k % 4 + 1, bar=Y1, combo=False, battle=r) + end(bar=Y1, battle=r)
        return vs

    N_ = None
    for name, raw, want in (("213205", [7, 2, 3, N_, 5, 5, 6, 6], [1, 2, 3, 3, 5, 5, 6, 6]),
                            ("220005", [N_, 2, 3, N_, 5, 6], [N_, 2, 3, 3, 5, 6])):
        d6 = play(L, LIBX, seq_views(raw))
        fw = [(r.get("friend") or {}).get("wave") for r in d6.rows]
        ok(f"波次（友情試打，{name} 的 live 讀值 {raw}）：每發 friend.wave＝{want}；紀錄的 battle 仍是原始讀值",
           fw == want and [r.get("battle") for r in d6.rows] == raw, (fw, [r.get("battle") for r in d6.rows], d6.logs[-5:]))
        WV = []

        def rec_stall(dev, mem, mem_acc, slot, balls, battle, turn_, log):
            st = mem.setdefault("trap_collect", CLX.new_state())
            CLX.decide(st, "mine", 3, wave=battle, turn=turn_, me=slot, balls=balls,
                       look=lambda: {"seen": False, "hp": None, "targets": [], "land": {}}, aspect=asp, field=None)
            WV.append(st["wave"])
            return None
        d6c = play(L, LIBX, seq_views(raw), env="mine", stall=rec_stall)
        ok(f"波次（收圖模式 collect.decide，{name}）：每發的波次＝{want}", WV == want and len(d6c.rows) == len(raw), (WV, len(d6c.rows)))
    os.environ.pop("MS_TRAP_COLLECT", None)

    # 5. friend_trial 出錯：照智慧戰術、之後不再介入
    FTX.step = lambda st, **k: STEPS.append(1) or 1 / 0
    d5 = play(L, LIBX, turn(1, bar=G1, combo=True) + turn(2, bar=Y1, combo=True))
    ok("friend_trial 丟例外：照智慧戰術 45° 出手、過關、日誌寫「友情試打出錯」、之後不再進 step",
       ends(d5) == [P45, P45] and d5.result == "done" and any("友情試打出錯" in s for s in d5.logs) and d5.steps == 1,
       (ends(d5), d5.logs, d5.steps))
    return len(fails)


if "--loop-harness" in sys.argv:
    sys.exit(1 if _loop_harness() else 0)

from ms.battle import boss_hp as BH  # noqa: E402
from ms.battle import collect as CL  # noqa: E402
from ms.battle import friend_trial as FT  # noqa: E402
from ms.battle import tactics as TC  # noqa: E402
from ms.core.devices import PROFILES  # noqa: E402
from ms.screens import event as E  # noqa: E402
from ms.screens import library as L  # noqa: E402
from ms.screens import training as T  # noqa: E402

FX = os.path.join(ROOT, "tools", "fixtures", "friend_trial_1208")
FX_BH = os.path.join(ROOT, "tools", "fixtures", "boss_hp_1208")
bad = 0


def check(name, ok, info=""):
    global bad
    bad += not ok
    print(("✅ " if ok else "❌ ") + name + ("" if ok else f"：{info}"))


def fx(name):
    return os.path.join(FX, name + ".jpg")


def rd(name, dev=None):
    return BH.read(fx(name), dev or name.split("_")[0])


# ================= 1. 量傷害 judge（真圖） =================
print("— 量傷害（真圖） —")
check("門檻沿用 boss_hp.FRIEND_EFFECTIVE_DROP（0.216，沒有另訂）", BH.FRIEND_EFFECTIVE_DROP == 0.216)
for run, dev, want, drop in (("20261206-000718_006", "iphone8", "effective", 0.5564), ("20261208-135841_011", "iphone7", "effective", 0.3069),
                             ("20261205-201012_011", "iphone8", "weak", 0.2158), ("20261205-200320_002", "iphone8", "weak", 0.0356)):
    bf, af = rd(f"{dev}_{run}_before"), rd(f"{dev}_{run}_end")
    m = FT.judge(bf, af, None, 4, 4)
    check(f"{dev} {run}：部分扣血 {drop} → {want}", m["result"] == want and abs((m["drop"] or -1) - drop) < 0.002 and m["via"] == "drop",
          (bf, af, m))
for run in ("20261206-000348_006", "20261205-174038_004"):
    bf, af = rd(f"iphone8_{run}_before"), rd(f"iphone8_{run}_end")
    clr = BH.cleared(fx(f"iphone8_{run}_end"), "iphone8")
    m = FT.judge(bf, af, clr, 4, 4)
    check(f"iphone8 {run}：友情把這一段打光（停球後 read None、cleared True）→ 有效", bf is not None and af is None and clr is True
          and m["result"] == "effective" and m["via"] == "cleared", (bf, af, clr, m))
bf = BH.read(os.path.join(FX, "iphone7_20261204-090204_006_end.jpg"), "iphone7")     # 真的 iPhone 7 讀值（cyan 0.792）當出手前
af = BH.read(fx("iphone7_20261208-140846_008_end"), "iphone7")
clr = BH.cleared(fx("iphone7_20261208-140846_008_end"), "iphone7")
m = FT.judge(bf, af, clr, 3, 3)
check("停球後紫色漩渦擋住血條（外框在、讀不到，cleared False）→ 未知，不當零傷", bf and af is None and clr is False
      and m["result"] == "unknown" and m["drop"] is None, (bf, af, clr, m))
syn_b = {"ratio": 0.4, "layer": "cyan", "label": "BOSS"}
syn_a = {"ratio": 0.9, "layer": "green", "label": "BOSS"}
check("layer_change（合成讀值：真實資料 0 次）→ 有效", FT.judge(syn_b, syn_a, False, 2, 2)["result"] == "effective")
check("進入下一波（BATTLE 3→4）→ 有效，不看血條", FT.judge(syn_b, None, None, 3, 4)["result"] == "effective")
# 12/8 審查（阻擋 1）：停球後 BOSS 條還在但整條黑（這一段已打光）→ 有效，不比門檻；出手前剩血已低於門檻 → 部分扣血不能判效果差
EMPTY = BH.read(os.path.join(FX_BH, "iphone7_20261204-090204_020_end.jpg"), "iphone7")
m = FT.judge({"ratio": 0.15, "layer": "yellow", "conf": "high", "label": "BOSS"}, EMPTY, False, 5, 5)
check("停球後整條黑（真圖 090204_020_end：ratio 0、layer None）、出手前合成 yellow 0.15 → 有效（via emptied），不比門檻",
      EMPTY and EMPTY["layer"] is None and EMPTY["ratio"] == 0.0 and m["result"] == "effective" and m["via"] == "emptied", (EMPTY, m))
m = FT.judge({"ratio": 0.15, "layer": "yellow", "label": "BOSS"}, {"ratio": 0.10, "layer": "yellow", "label": "BOSS"}, False, 5, 5)
check("出手前只剩 0.15（< 門檻 0.216）、扣到 0.10 → 未知（部分扣血不可能達標），不是效果差", m["result"] == "unknown", m)
m = FT.judge({"ratio": 0.15, "layer": "yellow", "label": "BOSS"}, {"ratio": 0.15, "layer": "yellow", "label": "BOSS"}, False, 5, 5)
check("出手前只剩 0.15、完全沒扣（drop ≤ boss_hp.TOL＝沒碰到 BOSS）→ 效果差、不補試（複審情境 2）", m["result"] == "weak", m)
m = FT.judge({"ratio": 0.15, "layer": "yellow", "label": "BOSS"}, {"ratio": 0.145, "layer": "yellow", "label": "BOSS"}, False, 5, 5)
check("出手前只剩 0.15、扣 0.005（≤ TOL 0.01，讀值雜訊內）→ 效果差", m["result"] == "weak", m)
check("BATTLE 讀不到不算換波（3→None，讀不到血條）→ 未知", FT.judge(syn_b, None, None, 3, None)["result"] == "unknown")
check("試打那一發放了 SS → 未知（就算扣很多）", FT.judge(rd("iphone8_20261206-000718_006_before"), rd("iphone8_20261206-000718_006_end"),
                                              None, 5, 5, ss=True)["result"] == "unknown")
check("出手前讀到、停球後讀不到、cleared 也讀不到（None）→ 未知", FT.judge(syn_b, None, None, 2, 2)["result"] == "unknown")
# end 的 cleared 下一回合核對
m_c = dict(FT.judge(syn_b, None, True, 2, 2), measure="end")
r1 = FT.recheck(m_c, syn_b, 2, {"ratio": 0.35, "layer": "cyan", "label": "BOSS"}, 2)
check("end 量到打光，但下一回合同一波又讀到同一層色（cyan 0.35）→ 改用下一回合重算（扣 0.05 → 效果差，measure next_turn）",
      r1["result"] == "weak" and r1["measure"] == "next_turn" and "畫面變暗" in r1["reason"], r1)
r2 = FT.recheck(m_c, syn_b, 2, {"ratio": 1.0, "layer": "green", "label": "BOSS"}, 2)
check("end 量到打光，下一回合是下一段顏色（green）→ 維持有效", r2 is m_c and r2["result"] == "effective")
check("end 量到打光，下一回合已換波 → 維持有效", FT.recheck(m_c, syn_b, 2, {"ratio": 1.0, "layer": "cyan", "label": "BOSS"}, 3) is m_c)

# ================= 2. 狀態機 step（注入假的 combo／smart） =================
print("— 狀態機 —")
SMART = {"deg": 45.0, "kind": "smart", "target": None, "why": "smart", "fallback": "", "route": {"mode": "bounce_pin"}}
BALLS = {1: (0.2, 0.6), 2: (0.6, 0.6), 3: (0.2, 0.3), 4: (0.6, 0.3)}


def bar(r=1.0, layer="yellow", label="BOSS"):
    return {"ratio": r, "layer": layer, "conf": "high", "why": "", "label": label}


class Sim:
    """一場：每次 shot() 是一次出手決策（turn 每次不同、輪到下一顆球，除非指定），之後假裝拉了。"""

    def __init__(self):
        self.st, self.shots, self.logs, self.n, self.me = FT.new_state(), 0, [], 0, 0
        self.combo_calls, self.smart_calls = 0, 0

    def shot(self, b, wave, combo=True, smart=None, turn=None, cleared=None, fire=True, me=None):
        self.n += 1
        self.me = me if me is not None else self.me % 4 + 1

        def cf():
            self.combo_calls += 1
            return ({"deg": 30.0, "allies": [2, 3], "tier": "short"}, "") if combo else (None, "沒有前後 1 度都會經過 2 顆隊友的方向")

        def sf():
            self.smart_calls += 1
            return (dict(smart or SMART), "")
        p, why = FT.step(self.st, me=self.me, balls=BALLS, aspect=750 / 1334, wave=wave, turn=self.n if turn is None else turn,
                         shots=self.shots, bar=b, cleared_fn=lambda: cleared, combo_fn=cf, smart_fn=sf, log=self.logs.append)
        if fire and p:
            self.shots += 1
        return p


fr = lambda p: (p or {}).get("friend") or {}
s = Sim()
p1 = s.shot(bar(1.0), 2)
check("待試＋BOSS 條＋找得到友情 → 試打（kind combo、phase trial、trial_n 1、before 1.0）",
      p1["kind"] == "combo" and fr(p1)["phase"] == "trial" and fr(p1)["trial_n"] == 1 and fr(p1)["before"] == 1.0 and p1["deg"] == 30.0, p1)
p2 = s.shot(bar(0.7), 2)
check("下一回合量（next_turn）扣 0.3 ≥ 門檻 → 有效 → 本波跟著友情（phase follow）",
      s.st["status"] == "effective" and p2["kind"] == "combo" and fr(p2)["phase"] == "follow" and fr(p1)["result"] == "effective"
      and fr(p1)["measure"] == "next_turn", (s.st, p2))
p3 = s.shot(bar(0.6), 2, combo=False)
check("本波有效但這回合找不到友情 → 照 smart（phase skip、result effective）", p3["kind"] == "smart" and fr(p3)["phase"] == "skip"
      and fr(p3)["result"] == "effective", p3)
check("有效之後不再試打（trials 維持 1）", s.st["trials"] == 1)

s = Sim()
s.shot(bar(1.0), 3)
p = s.shot(bar(0.9), 3)
check("扣 0.1 < 門檻 → 效果差 → 照 smart、本波不再找友情", s.st["status"] == "weak" and p["kind"] == "smart" and fr(p)["result"] == "weak", (s.st, p))
c0 = s.combo_calls
for _ in range(3):
    p = s.shot(bar(0.8), 3)
check("效果差之後同一波每回合都照 smart，不再呼叫 combo、不再試", s.combo_calls == c0 and p["kind"] == "smart" and s.st["trials"] == 1,
      (s.combo_calls, c0, s.st))
p = s.shot(bar(1.0, "cyan"), 4)
check("換波（BATTLE 3→4）→ 新的一波重新待試、又試打", fr(p)["phase"] == "trial" and fr(p)["trial_n"] == 1 and s.st["wave"] == 4, (p, s.st))

s = Sim()
s.shot(bar(0.8), 2)
p = s.shot(None, 2, cleared=False)            # 下一回合血條被擋：未知 → 補試
check("第 1 發未知（血條被擋）→ 維持待試，這回合讀不到 BOSS 條不試、照 smart", s.st["status"] == "pending" and s.st["trials"] == 1
      and p["kind"] == "smart", (s.st, p))
p = s.shot(bar(0.8), 2)
check("補試：第 2 發試打（trial_n 2）", fr(p)["phase"] == "trial" and fr(p)["trial_n"] == 2, p)
s.shot(None, 2, cleared=False)
check("第 2 發也未知 → 本波放棄（status unknown）", s.st["status"] == "unknown", s.st)
c0 = s.combo_calls
for _ in range(3):
    p = s.shot(bar(0.8), 2)
check("兩發都未知之後不再試（不無限重試）：照 smart、combo 不再呼叫", s.st["trials"] == 2 and s.combo_calls == c0 and p["kind"] == "smart"
      and fr(p)["result"] == "unknown", (s.st, s.combo_calls))

s = Sim()
p = s.shot(bar(1.0), 2, combo=False)
check("找不到合理友情 → 照 smart、不算試打（trials 0）、不記無效（status 仍 pending）、phase skip",
      p["kind"] == "smart" and s.st["trials"] == 0 and s.st["status"] == "pending" and fr(p)["phase"] == "skip" and s.st["pending"] is None
      and any("找不到合理友情" in x for x in s.logs), (p, s.st))
p = s.shot(bar(1.0), 2, combo=True)
check("下一回合找得到友情 → 第 1 發試打", fr(p)["trial_n"] == 1 and p["kind"] == "combo", p)

s = Sim()
p = s.shot(bar(1.0), None)
check("BATTLE 讀不到（None）而且還不知道是哪一波 → 不開始試打，照 smart、不呼叫 combo", p["kind"] == "smart" and s.st["trials"] == 0
      and s.combo_calls == 0 and s.st["wave"] is None, (p, s.st))
s.shot(bar(1.0), 2, combo=False)
p = s.shot(bar(1.0), None)
check("已知 BATTLE 2、這張讀不到 → 不換波（wave 仍 2）、也不開始試打", s.st["wave"] == 2 and s.st["trials"] == 0 and s.combo_calls == 1
      and p["kind"] == "smart", (s.st, s.combo_calls))
p = s.shot(bar(1.0), 1)
check("BATTLE 變小（2→1，誤讀）→ 不換波；這張讀得到 → 照常試打", s.st["wave"] == 2 and fr(p)["phase"] == "trial", (s.st, p))

s = Sim()
p = s.shot(None, 2)
check("沒有 BOSS 條（小怪波／中頭目 ENEMY 條 read 回 None）→ 完全照 smart、沒有 friend 欄位、不呼叫 combo",
      p == SMART and "friend" not in p and s.combo_calls == 0, p)
p = s.shot(bar(1.0, None), 2)
check("BOSS 條整條黑（layer None，量不出傷害）→ 不試", "friend" not in p and s.combo_calls == 0, p)

s = Sim()
p = s.shot(bar(1.0), 2, combo=False, smart=dict(SMART, route={"mode": "combo"}))
check("plan_combo 找不到、smart 自己選了撞兩個隊友（mode combo）→ 照原本 smart：不算試打、不登記量測、維持待試",
      p["kind"] == "smart" and fr(p)["phase"] == "skip" and s.st["trials"] == 0 and s.st["pending"] is None
      and s.st["status"] == "pending", (p, s.st))
p = s.shot(bar(0.9), 2, combo=True)
check("…下一回合 plan_combo 找得到 → 才是第 1 發試打（上一發沒被量）", fr(p)["trial_n"] == 1 and s.st["last"] is None, (p, s.st))

s = Sim()
p = s.shot(bar(1.0), 2, turn="T", me=1)
s.shot(bar(1.0), 2, turn="T", me=1)
check("同一回合重拉（turn 不變）：回同一發、trial_n 不加、pending 跟著重拉的那一發", s.st["trials"] == 1 and s.st["pending"]["shot"] == 2
      and s.combo_calls == 1, s.st)
s.shot(bar(0.5), 2, turn="U")
check("…重拉之後下一回合量得到（不被當成「夾了別的出手」）→ 有效", s.st["status"] == "effective" and s.st["last"]["result"] == "effective", s.st)

s = Sim()
s.shot(bar(1.0), 2)
s.shots += 1                                  # 中間拉了別的一發（例如收圖拖回合，friend_trial 沒參與）
p = s.shot(bar(0.5), 2)
check("試打之後夾了別的出手才量 → 未知（不當有效也不當零傷）、補試", s.st["last"]["result"] == "unknown" and fr(p)["trial_n"] == 2, s.st)

s = Sim()
s.shot(bar(1.0), 2)
s.st["pending"]["friend"]["ss"] = True        # loop 記錄 ss_done（任何原因放了 SS）
s.shot(bar(0.2), 2)
check("試打那一發放了 SS → 未知", s.st["last"]["result"] == "unknown", s.st["last"])

class FakeDev:
    def __init__(self, png, name="iphone8"):
        self.name, self.last_png, self.rect = name, png, (0.0, 0.0, 1.0, 1.0)
        self.profile = PROFILES[name]

    def aspect(self):
        return PROFILES[self.name]["aspect"]


class FakeRec:
    def __init__(self, friend):
        self.pend = {"friend": friend, "passed": False}


# ---- 12/8 審查（阻擋 2）：同一顆球重拉，但中間夾了 slot None 畫面讓 turn_id 變了（loop 以 fired_slot 判重拉） ----
Y1S = bar(1.0)
cf_ = lambda: ({"deg": 30.0, "allies": [2, 3], "tier": "short"}, "")
sf_ = lambda: (dict(SMART), "")
st = FT.new_state()
lg = []
pa, _ = FT.step(st, me=1, balls=BALLS, aspect=0.56, wave=2, turn=1, shots=0, bar=Y1S, cleared_fn=lambda: None, combo_fn=cf_,
                smart_fn=sf_, log=lg.append)
pb, _ = FT.step(st, me=1, balls=BALLS, aspect=0.56, wave=2, turn=2, shots=1, bar=Y1S, cleared_fn=lambda: None, combo_fn=cf_,
                smart_fn=sf_, log=lg.append)
check("審查情境 A：turn 變了、同一顆球（me 1）、shots 沒變（球沒射出去）→ 仍是同一發試打（kind combo、phase trial）、不量、不判 weak",
      pb and pb["kind"] == "combo" and fr(pb)["phase"] == "trial" and st["status"] == "pending" and st["last"] is None
      and st["trials"] == 1 and st["pending"] and st["pending"]["shot"] == 2, (pb, st["status"], st["last"]))
pc, _ = FT.step(st, me=2, balls=BALLS, aspect=0.56, wave=2, turn=3, shots=2, bar=bar(0.5), cleared_fn=lambda: None, combo_fn=cf_,
                smart_fn=sf_, log=lg.append)
check("…重拉後輪到下一顆：才量（扣 0.5 → 有效）", st["last"] and st["last"]["result"] == "effective" and st["status"] == "effective", st["last"])
for name, t2 in (("同一回合（turn 不變）", 1), ("turn 也變了", 2)):
    st = FT.new_state()
    mem_b = {FT.KEY: st, "shots": 0}
    pa, _ = FT.step(st, me=1, balls=BALLS, aspect=0.56, wave=2, turn=1, shots=0, bar=Y1S, cleared_fn=lambda: None, combo_fn=cf_,
                    smart_fn=sf_, log=lg.append)
    mem_b["shots"] = 1
    FT.on_end(FakeDev(fx("iphone8_20261205-201012_011_before")), mem_b, FakeRec(fr(pa)), 2, lg.append)   # 球還沒飛的畫面被當成 end
    got_m = st["pending"]["m"] is not None
    pb, _ = FT.step(st, me=1, balls=BALLS, aspect=0.56, wave=2, turn=t2, shots=1, bar=Y1S, cleared_fn=lambda: None, combo_fn=cf_,
                    smart_fn=sf_, log=lg.append)
    check(f"審查變體 B（{name}）：重拉前誤判 all_down、on_end 先存了量測 → 重拉時清掉 m 和 friend 已寫的結果、仍是試打",
          got_m and st["pending"] and st["pending"]["m"] is None and fr(pb)["phase"] == "trial" and fr(pb)["result"] == "pending"
          and fr(pb)["measure"] is None and st["last"] is None, (got_m, st["pending"], fr(pb)))
# （非阻擋 a）end 量到了，但之後又夾了別的出手才到下一次決策 → 未知
st = FT.new_state()
FT.step(st, me=1, balls=BALLS, aspect=0.56, wave=2, turn=1, shots=0, bar=Y1S, cleared_fn=lambda: None, combo_fn=cf_, smart_fn=sf_,
        log=lg.append)
st["pending"]["m"] = dict(FT.judge(Y1S, None, True, 2, 2), measure="end")
FT.step(st, me=2, balls=BALLS, aspect=0.56, wave=2, turn=2, shots=2, bar=bar(1.0, "green"), cleared_fn=lambda: None, combo_fn=cf_,
        smart_fn=sf_, log=lg.append)
check("end 已量到、但試打之後又夾了別的出手 → 未知（不採用 end 的結論）", st["last"]["result"] == "unknown", st["last"])
# ---- 複審（紅線 5）：重拉要核對球位置：同一顆、shots 沒變，但球位置變了 → 不是重拉：用這張量、重新決策 ----
BM = {**BALLS, 1: (0.8, 0.15)}
st = FT.new_state()
FT.step(st, me=1, balls=BALLS, aspect=0.56, wave=2, turn=1, shots=0, bar=Y1S, cleared_fn=lambda: None, combo_fn=cf_, smart_fn=sf_,
        log=lg.append)
cf60 = lambda: ({"deg": 60.0, "allies": [2, 3], "tier": "short"}, "")
pm, _ = FT.step(st, me=1, balls=BM, aspect=0.56, wave=2, turn=3, shots=1, bar=bar(0.6), cleared_fn=lambda: None, combo_fn=cf60,
                smart_fn=sf_, log=lg.append)
check("複審情境 1：同一顆、shots 沒變、球位置變了（0.2,0.6→0.8,0.15）→ 不回快取的 30°；用這張量（扣 0.4 → 有效）、重新決策（60°）",
      pm["deg"] == 60.0 and st["last"] and st["last"]["result"] == "effective" and st["last"]["measure"] == "next_turn"
      and fr(pm)["phase"] == "follow", (pm, st["last"]))
st = FT.new_state()
FT.step(st, me=1, balls=BALLS, aspect=0.56, wave=2, turn=1, shots=0, bar=Y1S, cleared_fn=lambda: None, combo_fn=cf_, smart_fn=sf_,
        log=lg.append)
pm, _ = FT.step(st, me=1, balls=BM, aspect=0.56, wave=2, turn=1, shots=1, bar=bar(0.6), cleared_fn=lambda: None, combo_fn=cf60,
                smart_fn=sf_, log=lg.append)
check("複審情境 1（turn 也沒變）：球位置變了 → 一樣不回快取 30°、要量、重新決策", pm["deg"] == 60.0 and st["last"]
      and st["last"]["result"] == "effective", (pm, st["last"]))
st = FT.new_state()
FT.step(st, me=1, balls=BALLS, aspect=0.56, wave=2, turn=1, shots=0, bar=Y1S, cleared_fn=lambda: None, combo_fn=cf_, smart_fn=sf_,
        log=lg.append)
BJ = {**BALLS, 1: (0.2 + 0.011, 0.6 - 0.011)}          # 在 eyes.STILL（0.012）以內：站著的上下起伏
pj, _ = FT.step(st, me=1, balls=BJ, aspect=0.56, wave=2, turn=3, shots=1, bar=Y1S, cleared_fn=lambda: None, combo_fn=cf60,
                smart_fn=sf_, log=lg.append)
check("球位置只差 eyes.STILL 以內 → 仍是同一發重拉（回 30°、不量）", pj["deg"] == 30.0 and fr(pj)["phase"] == "trial" and st["last"] is None,
      (pj, st["last"]))
# 跟著友情那一發同一回合重拉、但球位置變了 → 不回快取角度
st = FT.new_state()
st.update(wave=2, status="effective", trials=1)
pf, _ = FT.step(st, me=1, balls=BALLS, aspect=0.56, wave=2, turn=7, shots=5, bar=Y1S, cleared_fn=lambda: None, combo_fn=cf_,
                smart_fn=sf_, log=lg.append)
pf2, _ = FT.step(st, me=1, balls=BM, aspect=0.56, wave=2, turn=7, shots=6, bar=Y1S, cleared_fn=lambda: None, combo_fn=cf60,
                 smart_fn=sf_, log=lg.append)
check("跟著友情那一發同一回合、球位置變了 → 重新決策（60°），不回快取的 30°", pf["deg"] == 30.0 and pf2["deg"] == 60.0, (pf, pf2))
# ---- 複審情境 3：end 已量到（不是 cleared、不用核對變暗）→ 之後夾了別的出手也直接用它 ----
st = FT.new_state()
FT.step(st, me=1, balls=BALLS, aspect=0.56, wave=2, turn=1, shots=0, bar=Y1S, cleared_fn=lambda: None, combo_fn=cf_, smart_fn=sf_,
        log=lg.append)
st["pending"]["m"] = dict(FT.judge(Y1S, None, True, 2, 3), measure="end")       # via wave
FT.step(st, me=2, balls=BALLS, aspect=0.56, wave=None, turn=5, shots=2, bar=None, cleared_fn=lambda: True, combo_fn=cf_,
        smart_fn=sf_, log=lg.append)
check("複審情境 3：end 量到有效（進入下一波，via wave），之後夾了別的出手 → 直接用 end 的結論（有效），不改判 mixed",
      st["last"]["result"] == "effective" and st["last"]["measure"] == "end", st["last"])
st = FT.new_state()
FT.step(st, me=1, balls=BALLS, aspect=0.56, wave=2, turn=1, shots=0, bar=Y1S, cleared_fn=lambda: None, combo_fn=cf_, smart_fn=sf_,
        log=lg.append)
st["pending"]["m"] = dict(FT.judge(Y1S, bar(0.9), False, 2, 2), measure="end")    # via drop：效果差
FT.step(st, me=2, balls=BALLS, aspect=0.56, wave=2, turn=5, shots=2, bar=bar(0.5), cleared_fn=lambda: None, combo_fn=cf_,
        smart_fn=sf_, log=lg.append)
check("end 量到效果差（via drop），之後夾了別的出手 → 直接用 end 的結論（效果差）", st["last"]["result"] == "weak" and st["status"] == "weak",
      st["last"])
# （choose 的收圖段出錯）→ 照 smart、不中斷
_co = FT.collect_open
FT.collect_open = lambda *a, **k: (True, "x")
try:
    memx = {"shots": 0, FT.KEY: dict(FT.new_state(), collect_block="壞掉的狀態")}
    px, _ = FT.choose(FakeDev(None), memx, 1, BALLS, 1, 1, lambda: (dict(SMART), ""), lambda: (None, ""), lg.append)
    check("choose 的收圖段出錯（collect_block 壞掉）→ 照智慧戰術、不丟例外", px == SMART, px)
except Exception as e:
    check("choose 的收圖段出錯（collect_block 壞掉）→ 照智慧戰術、不丟例外", False, f"{type(e).__name__}: {e}")
finally:
    FT.collect_open = _co
# （非阻擋 c）換波後才結算：日誌寫「已經換波」，不寫「本波再補試 1 次」
st = FT.new_state()
lg = []
FT.step(st, me=1, balls=BALLS, aspect=0.56, wave=2, turn=1, shots=0, bar=Y1S, cleared_fn=lambda: None, combo_fn=cf_, smart_fn=sf_,
        log=lg.append)
FT.step(st, me=2, balls=BALLS, aspect=0.56, wave=None, turn=2, shots=1, bar=None, cleared_fn=lambda: False, combo_fn=cf_,
        smart_fn=sf_, log=lg.append)            # 未知（血條被擋），同一波：補試
lg2 = []
FT.step(st, me=3, balls=BALLS, aspect=0.56, wave=2, turn=3, shots=1, bar=Y1S, cleared_fn=lambda: None, combo_fn=cf_, smart_fn=sf_,
        log=lg2.append)                         # 補試第 2 發
FT.step(st, me=4, balls=BALLS, aspect=0.56, wave=3, turn=4, shots=2, bar=None, cleared_fn=lambda: False, combo_fn=cf_,
        smart_fn=sf_, log=lg2.append)
check("同一波未知 → 日誌寫「本波再補試 1 次」", any("本波再補試 1 次" in x for x in lg), lg)
check("換波（BATTLE 2→3）後才結算：寫「已經換波」，不寫「本波再補試」也不寫「本波改走」",
      any("已經換波" in x for x in lg2) and not any("本波再補試" in x or "本波改走" in x for x in lg2), lg2)

# ================= 3. 真圖＋真的 plan_combo、on_end =================
print("— 真圖＋真的 plan_combo —")
STAGE = E.load_stage("lib_notrap")
check("stages/lib_notrap.json：source library_sweep、difficulty 極（實機的書庫關真的會進範圍）",
      STAGE and STAGE["source"] == "library_sweep" and STAGE["difficulty"] == "極", STAGE and (STAGE["source"], STAGE["difficulty"]))


def balls_of(d):
    return {int(k): tuple(v) for k, v in d.items()}


SMARTS = []


def smart_spy():
    SMARTS.append(1)
    return dict(SMART), ""


B174 = balls_of({'2': [0.7578, 0.4258], '1': [0.8437, 0.3786], '3': [0.6873, 0.1912], '4': [0.832, 0.6882]})
dev = FakeDev(fx("iphone8_20261205-174038_004_before"))
mem = {"shots": 0}
logs = []
p, _ = FT.choose(dev, mem, 4, B174, 4, "t1", smart_spy, lambda: TC.plan_combo(dev, STAGE, 4, B174, "", ""), logs.append)
check("真圖 174038_004（BATTLE 4、BOSS 條 green 0.92）＋真的 plan_combo：找到撞第 2、3 顆 → 試打（kind combo）、沒有呼叫 smart",
      p and p["kind"] == "combo" and fr(p)["phase"] == "trial" and abs(fr(p)["before"] - 0.9248) < 0.01 and p["target"] == [2, 3]
      and not SMARTS, (p, logs))
mem["shots"] = 1
dev.last_png = fx("iphone8_20261205-174038_004_end")
FT.on_end(dev, mem, FakeRec(fr(p)), 4, logs.append)
check("on_end（真的停球後畫面，血條消失）：量到有效、measure end、寫進那一發的 friend", fr(p)["result"] == "effective"
      and fr(p)["measure"] == "end" and mem[FT.KEY]["pending"]["m"]["via"] == "cleared", (fr(p), logs))
FT.on_end(dev, mem, FakeRec(fr(p)), 4, logs.append)
check("on_end 只量一次（下一張 all_down 畫面不重量）", sum("停球後量到" in x for x in logs) == 1, logs)
rec_other = FakeRec(dict(fr(p)))
mem2 = {"shots": 0, FT.KEY: FT.new_state()}
mem2[FT.KEY]["pending"] = {"turn": "x", "shot": 1, "before": bar(), "wave": 2, "friend": {"trial_n": 1}, "m": None}
mem2["shots"] = 1
FT.on_end(dev, mem2, rec_other, 2, logs.append)
check("on_end：待寫紀錄不是試打那一發（friend 不是同一個物件）→ 不量，留給下一回合", mem2[FT.KEY]["pending"]["m"] is None)

B011 = balls_of({'1': [0.0877, 0.6177], '2': [0.3045, 0.5772], '4': [0.2493, 0.7062], '3': [0.658, 0.2594]})
dev = FakeDev(fx("iphone8_20261205-201012_011_before"))
mem = {"shots": 0}
SMARTS.clear()
p, _ = FT.choose(dev, mem, 3, B011, 7, "t1", smart_spy, lambda: TC.plan_combo(dev, STAGE, 3, B011, "", ""), logs.append)
check("真圖 201012_011（BOSS 條 yellow 1.0）plan_combo 找不到 → 照 smart、不算試打、維持待試",
      p and p["kind"] == "smart" and SMARTS and mem[FT.KEY]["trials"] == 0 and mem[FT.KEY]["status"] == "pending", (p, mem))

B718 = balls_of({'3': [0.1873, 0.6852], '1': [0.2943, 0.2234], '2': [0.5511, 0.3643], '4': [0.8013, 0.3958]})
dev = FakeDev(fx("iphone8_20261206-000718_006_before"))
mem = {"shots": 0}
p, _ = FT.choose(dev, mem, 2, B718, 5, "t1", smart_spy, lambda: ({"deg": 60.0, "allies": [1, 4], "reach": 300.0}, ""), logs.append)
mem["shots"] = 1
dev.last_png = fx("iphone8_20261206-000718_006_end")
FT.on_end(dev, mem, FakeRec(fr(p)), 5, logs.append)
check("真圖 000718_006 before→end（青 1.0→0.444，出手其實是 ally，借它的真實讀值）：on_end 量到扣 0.556 → 有效",
      fr(p)["result"] == "effective" and abs(fr(p)["drop"] - 0.5564) < 0.002 and fr(p)["measure"] == "end", fr(p))

# main16pm（12/8 起 boss_hp 已驗證）：真圖 20261208-213205 第 5 發（BATTLE 5、BOSS 條 green 0.2386）。combo 用假的（撞 2 顆隊友）。
B16 = balls_of({'1': [0.9517, 0.4589], '4': [0.6933, 0.6387], '3': [0.5673, 0.4239], '2': [0.1458, 0.3509]})
M16 = os.path.join(FX_BH, "main16pm_20261208-213205_")
dev = FakeDev(M16 + "005_before.jpg", "main16pm")
mem = {"shots": 0}
CC = []
SMARTS.clear()
p, _ = FT.choose(dev, mem, 1, B16, 5, "t1", smart_spy,
                 lambda: CC.append(1) or ({"deg": 30.0, "allies": [3, 4], "tier": "short"}, ""), logs.append)
check("main16pm 真圖 005_before（BOSS 條 green 0.2386）：讀得到血條 → 試打（kind combo）、有呼叫 combo、沒有呼叫 smart",
      p and p["kind"] == "combo" and fr(p)["phase"] == "trial" and abs(fr(p)["before"] - 0.2386) < 0.01
      and fr(p)["layer"] == "green" and CC and not SMARTS, (p, logs))
mem["shots"] = 1
dev.last_png = M16 + "005_end.jpg"
FT.on_end(dev, mem, FakeRec(fr(p)), 5, logs.append)
check("main16pm on_end（真的停球後畫面，綠段打光、血條消失）：量到有效、measure end、via cleared",
      fr(p)["result"] == "effective" and fr(p)["measure"] == "end" and mem[FT.KEY]["pending"]["m"]["via"] == "cleared", (fr(p), logs))
dev = FakeDev(M16 + "006_before.jpg", "main16pm")
mem = {"shots": 0}
CC = []
SMARTS.clear()
p, _ = FT.choose(dev, mem, 2, B16, 5, "t1", smart_spy, lambda: CC.append(1) or (None, ""), logs.append)
check("main16pm 真圖 006_before（BATTLE 5、BOSS 離場沒有大血條）：不試、照 smart、沒有 friend 欄位、不呼叫 combo",
      BH.read(dev.last_png, "main16pm") is None and p == SMART and not CC and SMARTS, p)

# ================= 4. in_scope、wave_step =================
print("— 範圍、換波 —")
LIBT = {"source": "library_sweep", "difficulty": "極"}
check("in_scope：書庫畫面模組＋library_sweep＋極＋smart → True", FT.in_scope(L, LIBT, "smart"))
for name, args in (("究極", (L, dict(LIBT, difficulty="究極"), "smart")), ("沒寫難度", (L, {"source": "library_sweep"}, "smart")),
                   ("source event", (L, dict(LIBT, source="event"), "smart")), ("活動畫面模組", (E, LIBT, "smart")),
                   ("訓練冒險畫面模組", (T, LIBT, "smart")), ("aim combo", (L, LIBT, "combo")), ("aim ally", (L, LIBT, "ally")),
                   ("target 不是 dict", (L, None, "smart"))):
    check(f"in_scope：{name} → False", FT.in_scope(*args) is False)
check("in_scope：半自動 → False", FT.in_scope(L, LIBT, "smart", semi=True) is False)
same = True
for cur in (None, 1, 2, 3, 5):
    for seen in (None, 1, 2, 3, 4, 6):
        old_changed = seen is not None and (cur is None or seen > cur)
        old = (seen if old_changed else cur, old_changed)
        same = same and CL.wave_step(cur, seen) == old == FT.wave_step(cur, seen)
check("collect.wave_step 和抽出前的式子逐值相同（friend_trial 共用同一個）", same)

# ================= 4b. 收圖模式本波結束了沒（collect.wave_open，用真的 collect.decide 產生狀態） =================
print("— 收圖模式本波結束了沒 —")
import copy  # noqa: E402
ON = {"MS_TRAP_COLLECT": "mine"}
check("wave_open：MS_TRAP_COLLECT 沒設 → 沒開（False）", CL.wave_open({}, 1, environ={})[0] is False)
check("wave_open：值不合法 → 沒開（False）", CL.wave_open({}, 1, environ={"MS_TRAP_COLLECT": "foo"})[0] is False)
check("wave_open：開著、這一場還沒有收圖狀態 → 還沒結束（True）", CL.wave_open({}, 1, environ=ON)[0] is True)
SYN = {1: (0.15, 0.55), 2: (0.55, 0.62), 3: (0.75, 0.50), 4: (0.90, 0.40)}      # 同 test_trap_collect：正上／正下的走廊空著
FULL_HP = {"ratio": 0.518, "at_least": True, "low": None, "why": "HP 至少 52%"}
IP8 = PROFILES["iphone8"]


def cdecide(st, turn, wave=1, seen=False, targets=(), hp=FULL_HP):
    return CL.decide(st, "mine", 3, wave=wave, turn=turn, me=1, balls=SYN,
                     look=lambda: {"seen": seen, "hp": hp, "targets": list(targets), "land": {}},
                     aspect=IP8["aspect"], field=IP8["field"], kind="bounce")


st = CL.new_state()
p, _ = cdecide(st, 1)
check("（前提）真的 decide 第一發拖回合", p and p["kind"] == "collect", p)
boss_cd1 = [{"x": 0.5, "y": 0.3, "boss": True, "cd": 1}]
p, why = cdecide(st, 2, targets=boss_cd1)
mem = {"trap_collect": st}
snap = copy.deepcopy(mem)
o, wo = CL.wave_open(mem, 1, environ=ON)
check("真的 decide：BOSS 倒數 1 這一發不拖（暫時），wave_open → 還沒結束（友情試打不接手）", p is None and "BOSS 攻擊倒數 1" in why and o is True,
      (p, why, o, wo))
check("wave_open 是唯讀（mem 前後一樣）", mem == snap)
check("wave_open：wave 讀不到（None）照目前這一波判斷 → 還沒結束", CL.wave_open(mem, None, environ=ON)[0] is True)
st = CL.new_state()
for t in (1, 2):
    cdecide(st, t, seen=True)
p, why = cdecide(st, 3, seen=True)
check("真的 decide：本波第 3 個回合認到目標類別（拍夠了）→ 不拖；wave_open → 結束（可以開始試打）",
      p is None and "夠了" in why and CL.wave_open({"trap_collect": st}, 1, environ=ON)[0] is False, (p, why, st))
check("…換到下一波（BATTLE 2）→ 收圖計數會歸零，wave_open → 還沒結束", CL.wave_open({"trap_collect": st}, 2, environ=ON)[0] is True)
st = CL.new_state()
for t in (1, 2, 3):
    cdecide(st, t)
check("真的 decide：本波拖滿 3/3 → wave_open 結束", st["wave_n"] == 3 and CL.wave_open({"trap_collect": st}, 1, environ=ON)[0] is False, st)
check("MS_TRAP_COLLECT_MAX＝4 時同一個狀態（3/4）→ 還沒結束", CL.wave_open({"trap_collect": st}, 1,
                                                                     environ=dict(ON, MS_TRAP_COLLECT_MAX="4"))[0] is True)
st = CL.new_state()
cdecide(st, 1, hp={"ratio": 0.3, "at_least": False})
check("真的 decide：讀到 HP 低於約 52%（鎖存）→ wave_open 結束、換波也一樣", st["hp_latch"] and CL.wave_open({"trap_collect": st}, 1, environ=ON)[0] is False
      and CL.wave_open({"trap_collect": st}, 5, environ=ON)[0] is False, st)
check("整場已拖 TOTAL_MAX → wave_open 結束（換波也一樣）", CL.wave_open({"trap_collect": dict(CL.new_state(), wave=1, total=CL.TOTAL_MAX)}, 2,
                                                              environ=ON)[0] is False)

# （非阻擋 b）收圖模式整波都沒結束：日誌明確寫一次
os.environ["MS_TRAP_COLLECT"] = "mine"
try:
    memc = {"trap_collect": dict(CL.new_state(), wave=1, wave_n=1, total=1), "shots": 0}
    lgc = []
    nodev = FakeDev(None)
    for t in range(3):
        pc, _ = FT.choose(nodev, memc, 1, BALLS, 1, t, lambda: (dict(SMART), ""), lambda: (None, ""), lgc.append)
    check("收圖本波還沒結束：連 3 發照 smart、「還沒結束」日誌只寫 1 次、試打狀態沒動",
          pc == SMART and sum("收圖模式 BATTLE 1 還沒結束" in x for x in lgc) == 1 and memc[FT.KEY]["trials"] == 0
          and memc[FT.KEY]["wave"] is None, lgc)
    FT.choose(nodev, memc, 2, BALLS, 2, 9, lambda: (dict(SMART), ""), lambda: (None, ""), lgc.append)
    check("換到 BATTLE 2 收圖還是沒結束：寫一次「BATTLE 1 整波收圖都沒結束（擋了 3 發），那一波沒有友情試打」",
          sum("BATTLE 1 整波收圖都沒結束（擋了 3 發）" in x for x in lgc) == 1 and any("收圖模式 BATTLE 2 還沒結束" in x for x in lgc), lgc)
    memc["trap_collect"].update(wave=2, wave_n=0, wave_seen=3)
    FT.choose(nodev, memc, 3, BALLS, 2, 10, lambda: (dict(SMART), ""), lambda: (None, ""), lgc.append)
    check("收圖對 BATTLE 2 結束（拍夠）：寫「結束了…開始試打」、交給 step（FT 狀態記到 BATTLE 2）",
          any("收圖模式 BATTLE 2 結束了" in x for x in lgc) and memc[FT.KEY]["wave"] == 2, (lgc, memc[FT.KEY]))
finally:
    os.environ.pop("MS_TRAP_COLLECT", None)

# ================= 5. 掛點整合（子行程） =================
print("— 掛點整合（loop.play_stage，子行程） —")
_env = dict(os.environ)
_pr = subprocess.run([sys.executable, os.path.abspath(__file__), "--loop-harness"], env=_env, capture_output=True, text=True, timeout=300)
print(_pr.stdout.rstrip())
if _pr.returncode != 0:
    print(_pr.stderr[-3000:])
check("掛點整合子行程全部通過", _pr.returncode == 0, _pr.returncode)

print()
print("ALL TESTS PASSED" if not bad else f"{bad} 項失敗")
sys.exit(1 if bad else 0)
