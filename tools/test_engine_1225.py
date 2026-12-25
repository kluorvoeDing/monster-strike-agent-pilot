"""
2026-12-25 審查修的三件事（離線，不碰手機）：
1. 暫停、接回之後，同一顆還是找不到球 → 要能再拉弓看箭頭（aim_probe.Prober.interrupted）。
2. 原始錄影滿了（而且都沒追過路線）→ 先不錄，不刪任何沒追過的（shot_log.Recorder.film）。
3. iPhone XS 的 BATTLE 數字讀不到「1」「4」→ 只在紀錄裡補，不影響出手（loop.battle_rec、eyes.battle_zoom）。
tools/fixtures/battle_no_xs/：iPhone XS 真實畫面只裁左下角 BATTLE 那一小塊（原尺寸 1125×2436，貼回原位置用）。
"""
import glob
import os
import sys
import tempfile
import time
import traceback
import types

os.environ["MS_SHOTS_DIR"] = tempfile.mkdtemp(prefix="ms_shots_")      # 一定用自己的：這裡會造假的錄影檔
os.environ.setdefault("MS_LOCK_DIR", tempfile.mkdtemp(prefix="ms_lock_"))
os.environ["MS_USE_HUD_ONNX"] = "0"
os.environ["MS_AIM_PROBE"] = "1"
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from PIL import Image  # noqa: E402
from ms.battle import aim_probe as AP  # noqa: E402
from ms.battle import eyes as BE  # noqa: E402
from ms.battle import loop as L  # noqa: E402
from ms.battle import review as RV  # noqa: E402
from ms.battle import shot_log as SL  # noqa: E402
from ms.core import devices as D  # noqa: E402

FAILS = []


def check(name, ok, info=""):
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  <- {info}"))
    if not ok:
        FAILS.append(name)


def section(fn):
    try:
        fn()
    except Exception:
        check(fn.__name__ + " 跑完", False, traceback.format_exc()[-600:])


T = [1000.0]
CLOCK = types.SimpleNamespace(**{k: getattr(time, k) for k in ("strftime", "localtime", "perf_counter", "monotonic")},
                              time=lambda: T[0], sleep=lambda s: T.__setitem__(0, T[0] + s))
BALLS = {1: (.2, .6), 2: (.4, .6), 3: (.6, .6), 4: (.8, .6)}


# ---------- 1. 暫停之後再探測 ----------
def probe_run(pre, pause, post, mode="skip", find=None, solo=True):
    """輪到第 1 顆、一直看不到它：先看 pre 張，中斷 pause 秒（0＝不中斷），再看 post 張。回 (每次探測的秒數, 每張 step 的結果, Eyes)。"""
    T[0] = 1000.0
    AP.OFF.clear(), AP.VERIFIED.clear()
    sent, out = [], []

    class Dev:
        name, profile, last_png = "iphone8", D.PROFILES["iphone8"], ""
        aspect = lambda s: 0.5622
        keep = lambda s, n: None

        def aim_probe(s, *a):
            sent.append(T[0] - 1000)
            return ([None] * 4 if mode == "ok" else []), {"mode": mode, "err": "測試"}
    e = BE.Eyes("iphone8", (0, 0, 1, 1))
    e.solo, e.log = solo, lambda m: None

    def look():
        T[0] += 1.0
        e.last_t, e.seen_t = e.seen_t, T[0]
        if e.slot != 1:
            e.slot, e.n, e.turn_t = 1, 0, T[0]
            e.turn_id += 1
        for n in (2, 3, 4):
            e.add(n, *BALLS[n], T[0], "球號")
        if e.prober:
            e.prober.observe(e)
        out.append(AP.step(Dev(), e, 1, False, lambda m: None))
    old = AP.time, BE.time, AP.AR.find
    AP.time = BE.time = CLOCK
    if find:
        AP.AR.find = find
    try:
        for _ in range(pre):
            look()
        if pause:
            for _ in range(int(pause)):              # 暫停時每張都 interrupt（loop.py）
                T[0] += 1.0
                e.interrupt()
        for _ in range(post):
            look()
    finally:
        AP.time, BE.time, AP.AR.find = old
    return sent, out, e


def t_probe():
    sent, _, _ = probe_run(1, 25, 30)
    check("暫停 25 秒再繼續、還是看不到球 → 會再探測", bool(sent) and sent[0] > 26, sent)
    check("接回後照舊最多 2 次", len(sent) <= 2, sent)
    sent, _, _ = probe_run(8, 25, 30)
    check("暫停前用完 2 次 → 接回後重新算次數（2＋2）", len(sent) == 4, sent)
    sent, _, _ = probe_run(35, 0, 0)
    check("沒有中斷：一回合仍最多 2 次", len(sent) == 2, sent)
    sent, _, _ = probe_run(1, 25, 30, solo=False)
    check("連線、刷羈絆（一回合 30 秒）：中斷後不重算時間，太晚照舊不探測", not sent, sent)
    got = lambda *a: ({"x": .2, "y": .6, "score": 2000.0}, "測試")
    n = next(i for i, x in enumerate(probe_run(8, 0, 0, "ok", got)[1], 1) if x == "wait")       # 第幾張送出探測
    sent, out, e = probe_run(n, 1, 0, "ok", got)
    check("探測還沒確認就中斷 → 不清掉（k、sent、球心都留著）", e.prober.sent and e.prober.k == 1 and e.prober.pend, vars(e.prober))
    sent, out, e = probe_run(n, 1, 1, "ok", got)
    check("探測還沒確認就中斷 → 接回第一張先等、不再探測、不出手", len(sent) == 1 and out[-1] == "wait", (sent, out))


# ---------- 2. 錄影滿了先不錄 ----------
def t_film():
    SL.FILM_FREE = 0                                 # 不看這台 Mac 剩多少空間
    logs, films, busy = [], [], []
    dev = types.SimpleNamespace(name="iphonexs", film=lambda dst, s, f: films.append(dst), aspect=lambda: 0.4618)
    folder = os.path.join(SL.DIR, "iphonexs")
    os.makedirs(folder)

    def raw(name, t, size, track=False):
        p = os.path.join(folder, name + "_film.raw")
        with open(p, "wb") as f:
            f.truncate(size)                         # 稀疏檔，不佔空間
        os.utime(p, (t, t))
        if track:
            open(p[:-4] + ".track.json", "w").close()
        return p
    names = lambda: sorted(os.path.basename(p) for p in glob.glob(folder + "/*.raw"))

    def shoot():
        r = SL.Recorder(dev, "測試關", 1, logs.append)
        r.pend = {"pulls": [[0.0, 0.0]], "me": 1}
        busy.append(r.film(dev))
        p, r.pend = r.pend, None
        SL._active.remove(r)
        return p
    for i in range(30):
        raw(f"u{i:02d}", i + 1, 300_000_000)         # 9 GB，都沒追過
    before = names()
    ps = [shoot() for _ in range(3)]
    check("超過 8 GB、都沒追過 → 不開始錄", not films, films)
    check("一個都沒刪", names() == before, len(names()))
    check("只寫一行日誌", len(logs) == 1 and "錄影已滿" in logs[0], logs)
    check("這一發照樣記錄，註明沒錄", all(p and p.get("film_want") and p.get("film_err") for p in ps), ps)
    for i in range(5):
        os.remove(os.path.join(folder, f"u{i:02d}_film.raw"))       # 使用者清到 7.5 GB
    shoot()
    check("清到低於上限 → 又會錄", len(films) == 1, films)
    raw("a_track", 0, 600_000_000, True)             # 追過的：8.1 GB，刪了就有空間
    old = names()
    shoot()
    check("有追過的 → 先刪它再錄，沒追過的都還在", len(films) == 2 and names() == [x for x in old if x != "a_track_film.raw"], (len(films), names()))
    SL.MAX_FILMS = 25
    shoot()
    check("段數到上限（都沒追過）→ 也不錄、不刪", len(films) == 2 and len(names()) == 25, (len(films), len(names())))
    raw("b_track", 0, 1, True)
    os.remove(os.path.join(folder, "u29_film.raw"))
    shoot()
    check("段數剛好到上限、有追過的 → 刪一段再錄（不會永遠停在上限）", len(films) == 3 and "b_track_film.raw" not in names(), (len(films), names()))
    check("從頭到尾還是只有一行", len(logs) == 1, logs)
    check("回傳：沒錄＝沒佔用畫面（聚能照常驗證），有錄＝佔用", busy == [False] * 3 + [True, True, False, True], busy)
    dev.film = lambda *a: (_ for _ in ()).throw(RuntimeError("上一段錄影還沒結束"))
    os.remove(os.path.join(folder, "u28_film.raw"))
    shoot()
    check("上一段還在錄（或不確定有沒有開始）→ 仍算佔用，不去搶畫面", busy[-1] is True, busy)
    SL.MAX_FILMS = 1                                 # 已滿，而且上一段還在錄
    dev._film = types.SimpleNamespace(poll=lambda: None)
    shoot()
    check("錄影已滿、但上一段還在錄 → 算佔用", busy[-1] is True, busy)
    dev._film = types.SimpleNamespace(poll=lambda: 0)
    shoot()
    check("上一段錄完了、已滿 → 沒佔用", busy[-1] is False, busy)
    SL.FILM_FREE = 10 ** 18
    p = shoot()
    check("Mac 空間不夠 → 沒佔用，註明原因", busy[-1] is False and "不錄" in p["film_err"], (busy, p))


# ---------- 3. BATTLE 數字 ----------
LABEL = {"text": "BATTLE", "x": .0519, "y": .8350, "w": .1038, "h": .0126}


def canvas(k):
    """真實裁圖貼回 iPhone XS 全螢幕的原位置。"""
    im = Image.new("RGB", (1125, 2436))
    im.paste(Image.open(os.path.join(HERE, "fixtures", "battle_no_xs", f"b{k}.png")), (0, {1: 1980, 4: 1982}[k]))
    p = os.path.join(tempfile.mkdtemp(prefix="ms_b_"), "a.png")
    im.save(p)
    return p


def fake_eyes(slot, n, fresh, rnd=1):
    return types.SimpleNamespace(slot=slot, n=n, fresh=fresh, round=rnd)


def t_battle():
    b1, b4 = canvas(1), canvas(4)
    dev = lambda p: types.SimpleNamespace(name="iphonexs", last_png=p)
    real, calls = D.vision_ocr, []
    D.vision_ocr = lambda p: (calls.append(p), real(p))[1]
    try:
        new = {"wave_fresh": True}
        check("新的一場第 1 張讀不到 → 1", L.battle_rec(dev(b1), fake_eyes(1, 1, True), [LABEL], new, None) == 1)
        check("新的一場、沒有 BATTLE 字 → 還是空的", L.battle_rec(dev(b1), fake_eyes(1, 1, True), [], new, None) is None)
        check("接回中斷的場次不當成 1", L.battle_rec(dev(b1), fake_eyes(1, 2, True), [LABEL], {}, None) is None)
        check("射過以後不當成 1", L.battle_rec(dev(b1), fake_eyes(2, 2, False), [LABEL], {"wave_fresh": True}, None) is None)
        calls.clear()
        mem = {}
        got = [L.battle_rec(dev(b4), fake_eyes(2, n, False), [LABEL], mem, None) for n in (1, 2, 3, 4)]
        check("「4」放大後讀得到；一回合只多辨識一次", got == [None, 4, 4, 4] and len(calls) == 1, (got, len(calls)))
        L.battle_rec(dev(b1), fake_eyes(3, 2, False, 2), [LABEL], mem, None)
        check("下一回合重新辨識，不沿用上一回合的", len(calls) == 2 and mem["battle_zoom"] == ((2, 3), None), mem)
        check("沒有 BATTLE 字 → 空的、不辨識", L.battle_rec(dev(b4), fake_eyes(4, 2, False, 3), [], mem, None) is None and len(calls) == 2)
        check("讀得到就照原樣、不辨識", L.battle_rec(dev(b4), fake_eyes(4, 2, False, 3), [LABEL], mem, 7) == 7 and len(calls) == 2)
        check("放大用的暫存圖有刪掉", not any(os.path.exists(p) for p in calls), calls)
    finally:
        D.vision_ocr = real


def play(script, numbers, zoom, acc=None, film=None, checks=None):
    """真的主迴圈：script＝每張 (輪到第幾顆, 真正的關卡, "pause" 或 "")；numbers＝OCR 讀得到的數字。
    回 (每發紀錄的 battle, 停球紀錄的 [(輪到, battle)], 傳給 eyes.see 的 wave, 放大辨識次數)。"""
    T[0] = 1000.0
    st, fires, obs, waves, zooms = {"i": -1}, [], [], [], []
    cur = lambda: script[min(st["i"], len(script) - 1)]

    def see(self, png, items, t, strip=None, wave=None, hud=None):
        waves.append(wave)
        self.last_t, self.seen_t, self.hud, self.err, self.all_down, self.how = self.seen_t, t, None, "", False, "圓牌"
        k = cur()[0]
        if self.slot != k:
            self.slot, self.n, self.turn_t = k, 0, t
            self.turn_id += 1
            self.round += 1
        self.n += 1
        for n, (x, y) in BALLS.items():
            self.add(n, x, y, t, "文字")
        return k

    class Dev:
        name, can_switch, cheap_look, settle, last_png, rect, profile = "iphonexs", True, True, .1, "", (0, 0, 1, 1), {"field": None}
        aspect = lambda s: 0.4618
        keep = lambda s, n: None
        ss = lambda s: None

        def look(s):
            T[0] += 3.0
            st["i"] += 1
            b = cur()[1]
            return [dict(LABEL)] + ([{"text": str(b), "x": .05, "y": .855}] if b in numbers else [])

        def tap(s, *a):
            pass

        def drag(s, *a, **k):
            pass
    rec = types.SimpleNamespace(fire=lambda *a: fires.append(a[-1]["battle"]), observe=lambda b, o, n: obs.append((o, n)) if o else None,
                                counts={}, **{k: (lambda *a, **kw: None) for k in ("fired", "settled", "close", "gauge")}, film=lambda dev: film)
    sortie = {"kind": "tap", "x": .5, "y": .7, "why": "選擇隊伍：出擊"}
    first = [True]

    def step(screen, items, mem):
        if first.pop() if first else False:
            return sortie
        return {"kind": "shoot", "why": "戰鬥"}
    scr = types.SimpleNamespace(classify=lambda i: "team" if first else "battle", step=step)
    keep = {(o, k): getattr(o, k) for o, k in ((L, "time"), (BE, "time"), (AP, "time"), (BE.Eyes, "see"), (BE.Eyes, "learn_pending"),
                                               (BE.Eyes, "save"), (L.GA, "pull"), (L.GA, "check"), (L, "eyes_file"), (L, "last_eyes_file"), (L.AP, "step"))}
    zoom0 = getattr(BE, "battle_zoom", None)
    L.time = BE.time = AP.time = CLOCK
    BE.Eyes.see, BE.Eyes.learn_pending, BE.Eyes.save = see, lambda s: False, lambda s, p: None
    L.GA.pull, L.eyes_file, L.last_eyes_file, L.AP.step = lambda d, m: (m, m, None), lambda *a: "", lambda *a: "", lambda *a, **k: ""
    L.GA.check = lambda *a, **k: checks.append(k["busy"]) if checks is not None else None
    BE.battle_zoom = lambda png, items, rect: (zooms.append(cur()[1]), zoom(cur()[1]))[1]
    try:
        L._play_stage(Dev(), {"aim": "ally", **(acc or {})}, {"tried": []}, rec, "", scr, 9999, lambda: st["i"] >= len(script), lambda m: None,
                      lambda: 0 <= st["i"] < len(script) and cur()[2] == "pause", None, None)
    except L.RoundFailed as e:                       # 腳本看完就叫停（stopped_fn），其他原因照樣算失敗
        if str(e) != "已停止":
            raise
    finally:
        for (o, k), v in keep.items():
            setattr(o, k, v)
        if zoom0:
            BE.battle_zoom = zoom0
        else:
            del BE.battle_zoom
    return fires, obs, waves, zooms


def t_loop():
    # 第 1 顆打完換到 2，第 2 顆打完換到 3，第 3 顆打完換到 4，第 4 顆打完換到 5。和實機一樣：1、4 讀不到，4 放大後讀得到
    turns = [(1, 1, "")] * 3 + [(2, 2, "")] * 3 + [(3, 3, "")] * 3 + [(4, 4, "")] * 3 + [(1, 5, "")] * 3
    fires, obs, waves, zooms = play(turns, {2, 3, 5}, lambda b: b if b == 4 else None)
    check("主迴圈：出手紀錄的關卡 1→2→3→4→5 都有", fires == [1, 2, 3, 4, 5], fires)
    check("主迴圈：放大辨識一回合最多一次", zooms == [4], zooms)
    check("主迴圈：給出手判斷用的波次沒有補（1、4 照舊是讀不到）", waves and set(waves) == {None, 2, 3, 5}, waves)
    after = {k: [n for o, n in obs if o == k][-1] for k in (2, 3, 4)}
    rows = [dict(me=k, sure=True, blind=0, pulls=[[0, 0]], battle=fires[k - 1], end={"enemies": []},
                 after={"turn": k + 1, "battle": after[k + 1]}) for k in (1, 2, 3)]
    rows.append(dict(rows[0], me=4, battle=fires[3], after={"turn": 1, "battle": fires[4]}))
    check("收工檢討：1→2、2→3、3→4、4→5 都算換關", [RV.cleared(r) for r in rows] == [True] * 4, [(r["battle"], r["after"]) for r in rows])
    # 開打前先暫停過：可能自己打過，不能當成 1
    fires, _, _, _ = play([(1, 1, ""), (1, 1, "pause")] + [(1, 1, "")] * 3, set(), lambda b: None)
    check("主迴圈：暫停過之後讀不到就是空的，不當成 1", fires == [None], fires)
    for film, want in ((False, ""), (True, "這一發在錄影")):     # 沒錄成卻當成在錄，那一發的聚能就沒有驗證
        busy = []
        play([(1, 1, "")] * 4, {1}, lambda b: None, {"film": True, "gauge": True}, film, busy)
        check(f"主迴圈：錄影{'開始了' if film else '沒開始'} → 聚能驗證的忙碌標記", busy == [want], busy)


for f in (t_probe, t_film, t_battle, t_loop):
    section(f)
print("\nALL TESTS PASSED" if not FAILS else f"\n{len(FAILS)} FAILED")
sys.exit(1 if FAILS else 0)
