"""
球速模型（ms/battle/motion.py）和擬合工具（tools/eval_motion.py）的測試。全部用人造資料，不讀錄影、不碰手機。
  python3 tools/test_motion.py
"""
import contextlib
import io
import json
import math
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [HERE, os.path.join(HERE, "tools")]
import eval_motion as E  # noqa: E402
from ms.battle import motion as M  # noqa: E402

FAILS = []
INF = np.inf


def check(name, ok, got=""):
    print(("  ok  " if ok else "  失敗 ") + name + (f"：{got}" if not ok else ""))
    if not ok:
        FAILS.append(name)


def table(**k):
    x = np.linspace(0, 1.1, 23)
    d = dict(g=dict(x=x.tolist(), h=(x ** 5).tolist(), tail_p=5.0), clock=dict(T1=250.0, VR=75.0, gamma=.6, q=.13, r=.7), v_floor=2.0, v_stop=.65,
             balls={"甲/1": dict(v0=60.0, kind="pierce"), "甲/2": dict(v0=78.0, kind="bounce", tk=.95), "甲/3": dict(v0=45.0, kind="pierce", loss=.5)},
             resid=dict(pierce=[.5, .9, 1.0, 1.2, 2.0], bounce=[.6, .95, 1.0, 1.1, 1.5]),
             usable=dict(pierce=dict(ok=True, why=""), bounce=dict(ok=False, why="測試")))
    d.update(k)
    return d


def brute(m, b, ev, by, dt=.05):
    """照定義一小步一小步走，和查表的算法對答案。"""
    v = A = S = b["v0"]
    t = d = 0.0
    h = 0
    while True:
        while h < len(ev) and ev[h][0] <= (d if by == "dist" else t):
            S += v * max(ev[h][1] - 1, 0)
            v, A, h = v * ev[h][1], A * ev[h][1], h + 1
        T = float(m.scale(b, A / S, S / b["v0"]))
        if v < m.vstop:
            return d, t
        d += max(v, m.floor) * dt
        v *= math.exp(-float(m.H((t + dt) / T) - m.H(t / T)))
        t += dt


def test_model():
    m = M.Motion(table())
    b = m.ball("甲/1")
    t = np.arange(0, 400)
    c = m.curve("甲/1", t)
    check("沒碰東西的曲線從 1 開始、只會變慢", c[0] == 1 and (np.diff(c) <= 1e-12).all() and c[-1] < .01)
    for name, ev in (("沒碰", []), ("碰 1 次", [(500, .6)]), ("碰 3 次", [(500, .6), (2500, .6), (3500, .6)]), ("碰完又加速", [(500, .6), (900, 1.5)])):
        for by in ("dist", "time"):
            e = [(k if by == "dist" else k / 40, f) for k, f in ev]
            got = m._walk(b, [[k for k, _ in e] or [INF]], [[f for _, f in e] or [1.0]], by)
            want = brute(m, b, e, by)
            check(f"{name}（{by}）和一步一步走的答案一樣", abs(got[0][0] / want[0] - 1) < .003 and abs(got[1][0] - want[1]) < 1, (got, want))
    r = m.reach("甲/1", [[INF, INF, INF], [800, INF, INF], [800, 2000, INF], [800, 2000, 2600]])
    check("多碰一次只會更短", (np.diff(r) < 0).all(), r)
    r = m.reach("甲/1", [[x] for x in np.linspace(0, 10000, 60)])
    check("越晚碰走得越遠", (np.diff(r) >= -1e-6).all(), r)
    far = m.reach("甲/1", [INF])[0]
    check("走不到的碰撞不算", m.reach("甲/1", [far + 1])[0] == far and m.reach("甲/1", [far - 1])[0] <= far)
    rng = np.random.default_rng(1)
    k = np.sort(rng.uniform(0, 9000, (200, 5)), 1)
    k[rng.random(200) < .3, 3:] = INF
    one = np.array([m.reach("甲/2", q)[0] for q in k])
    check("一次算很多條和一條一條算一樣", np.allclose(m.reach("甲/2", k), one))
    check("掉得比較多的球（自己的 loss）走得比較短", m.reach(dict(v0=60, kind="pierce", loss=.5), [800])[0] < m.reach("甲/1", [800])[0])
    check("預設 loss：反射 0.8、貫通 0.6", m.ball("甲/1")["loss"] == .6 and m.ball("甲/2")["loss"] == .8 and m.ball("甲/3")["loss"] == .5)


def test_unknown():
    m = M.Motion(table())
    check("沒量過的球回 None，不猜", m.reach("乙/1", [INF]) is None and m.curve("乙/1", 3) is None and m.reach_samples("乙/1", [INF], np.random.default_rng(0)) is None)
    for name, bad in (("沒有由小到大", [900, 800]), ("inf 後面又有數字", [INF, 800]), ("負的", [-1]), ("nan", [math.nan])):
        try:
            m.reach("甲/1", bad)
            check("碰撞位置" + name + "要擋下", False)
        except ValueError:
            check("碰撞位置" + name + "要擋下", True)
    try:
        M.Motion(table(g=dict(x=[0, .5, 1], h=[0, .5, .4])))
        check("g 變快的表要擋下", False)
    except ValueError:
        check("g 變快的表要擋下", True)


def test_region():
    m = M.Motion(table())
    s = m.reach_samples("甲/1", [[800, INF], [800, 2000]], np.random.default_rng(0), per=400)
    c = m.reach("甲/1", [[800, INF], [800, 2000]])
    check("分布的中位數＝中心估計、寬度照表", s.shape == (2, 400) and np.allclose(np.median(s, 1), c, rtol=.05) and s.min() >= .5 * c.min() and s.max() <= 2 * c.max())
    path = [(100, 300), (700, 300), (700, 900), (100, 900)]
    r = M.stop_region(path, [100, 300, 700, 5000])
    check("停球區域：點在路線上", np.allclose(r["points"], [(200, 300), (400, 300), (700, 400), (100, 900)]), r["points"])
    check("路線不夠長要講、不能說是確定的", r["past_end"] == .25 and r["certain"] is False and r["within"] < 1)
    for name, u in (("標成不能用", dict(bounce=dict(ok=False, why="壞"))), ("沒寫能不能用", {}), ("整個 usable 都沒有", None), ("寫的不是 true", dict(bounce=dict(ok=1)))):
        x = M.Motion(table(usable=u)).reach_samples("甲/2", [INF], np.random.default_rng(0))
        check(f"分布{name}就回 None，不給數字", x is None, x)
    check("標成不能用的球，中心估計照給；自己給的球也照球型擋", m.reach("甲/2", [INF]) is not None
          and m.reach_samples(dict(v0=70, kind="bounce"), [INF], np.random.default_rng(0)) is None)
    check("沒有分布就沒有停球區域（不能把 None 算成 nan）", M.stop_region(path, None) is None)
    check("球的鍵", M.ball_key("A28", "隊伍3", 1) == "A28/隊伍3/1" and M.ball_key("A28", "", 2) == "A28/2")


def fake(m, b, hits, run, key, deg=35.0):
    """照模型造一發的每張位置（斜著走、碰四面牆反彈），再丟給 pieces。碰撞時停 6 張。"""
    p, u, pts, clock = [100.0, 500.0], [math.cos(math.radians(deg)), math.sin(math.radians(deg))], [], 0
    put = lambda: pts.append([len(pts), len(pts) / 60, p[0], p[1], .9])
    for _ in range(20):
        put()
    v = A = b["v0"]
    while v >= m.vstop:
        if hits and clock >= hits[0]:
            for _ in range(6):
                put()
            hits = hits[1:]
            v, A = v * b["loss"], A * b["loss"]
        for i, (lo, hi) in enumerate(((35, 715), (170, 944.5))):
            p[i] += u[i] * max(v, m.floor)
            if not lo < p[i] < hi:
                p[i], u[i] = (2 * lo if p[i] < lo else 2 * hi) - p[i], -u[i]
        T = float(m.scale(b, A / b["v0"]))
        v *= math.exp(-float(m.H((clock + 1) / T) - m.H(clock / T)))
        put()
        clock += 1
    for _ in range(40):
        put()
    o = E.pieces(dict(ts0=0.0, pts=pts), (100.0, 500.0), tuple(p))
    return o and dict(o, kind=b["kind"], dev="iphone8", key=key, run=run)


def test_fit():
    m = M.Motion(table())
    rng, shots = np.random.default_rng(3), []
    for j in range(36):
        key = ("甲/1", "甲/2", "甲/3")[j % 3]
        hits = sorted(rng.uniform(15, 180, rng.integers(0, 4)).tolist())
        if any(b - a < 15 for a, b in zip(hits, hits[1:])):
            hits = hits[:1]
        o = fake(m, m.ball(key), hits, f"r{j // 4}", key, 20 + 7 * (j % 8))
        check(f"第 {j + 1} 發認得出手和停球", bool(o) and o["stop"] is not None) if not o or o["stop"] is None else None
        if o:
            shots.append(dict(o, hits=hits))
    d = E.fit(shots)
    got = {k: (round(v["v0"], 1), v["loss"]) for k, v in d["balls"].items()}
    check("學回出手速度和 loss（0.5 的那顆要認出來）", all(k in got and abs(got[k][0] / b["v0"] - 1) < .02 for k, b in table()["balls"].items())
          and got["甲/3"][1] == .5 and got["甲/1"][1] == .6 and got["甲/2"][1] == .8, got)
    f = M.Motion(d)
    e = max(abs(float(f.curve(k, t) - m.curve(k, t))) for k in got for t in (105, 135, 165))
    check("學回的曲線差不到 0.02", e < .02, e)
    n = [(sum(h < 150 for h in o["hits"]), sum(round(math.log(x[1]) / math.log(f.ball(o["key"])["loss"])) for x in E.events(o, f, f.ball(o["key"]))[0] if x[0] < 151)) for o in shots]
    check("前 150 張的碰撞次數認得對（自然變慢不能當成碰撞；快停的尾巴本來就容易多算一次，不在這裡檢查）", np.mean([a == b for a, b in n]) >= .9, n)
    rel = [abs(E.predict(o, f)["pred"] / o["dist2"] - 1) for o in shots]
    check("知道碰撞時整發路程差不到 5%（中位數）", np.median(rel) < .05, np.median(rel))
    F = E.folds(shots)
    check("同一場一定在同一折", all(len({F[i] for i, o in enumerate(shots) if o["run"] == r}) == 1 for r in {o["run"] for o in shots}))


def test_blind():
    """碰撞認法：預設那種用模型的殘差認（模型錯，認出來的碰撞也跟著變），blind 只看相鄰兩小段，不看模型。"""
    run = lambda t, a, b: dict(v=(a + b) / 2, a=a, b=b, t0=t, t1=t + 12.0, f=0, nf=0)
    o = dict(runs=[run(0, 60, 60), run(15, 60, 59), run(40, 35, 34), run(60, 33, 31), run(90, 45, 43), run(120, 20, 15), run(135, 14, 9)], stops=[30.0],
             stop=170.0, dist=5000.0, kind="pierce", key="甲/1")
    a, b = M.Motion(table()), M.Motion(table(clock=dict(T1=140.0, VR=75.0, gamma=.6, q=.13, r=.7)))
    ev = lambda m, **k: E.events(o, m, m.ball("甲/1"), **k)[0]
    check("預設的認法會跟著模型變（所以不能當成「和模型無關的實際碰撞」）", ev(a) != ev(b))
    x, y = ev(a, blind=True), ev(b, blind=True)
    check("blind 的認法換模型也一樣，而且認得出碰撞和加速", x == y and any(e[2] for e in x) and any(not e[2] for e in x), (x, y))
    p = E.predict(o, a)
    go = lambda z: float(a.reach_by_time("甲/1", [[e[0] for e in z]], [[e[1] for e in z]])[0])
    check("每發結果並列兩種認法", p["pred"] == go(ev(a)) and p["blind"] == go(x), p)


def test_curve():
    """曲線要報每一帶、每一格；缺一格不能把別格的超標蓋掉。"""
    q = lambda v0, kind, n, d, skip=(): [dict(v0=v0, kind=kind, film=f"{v0}{i}", curve=[(c, .5, .5 + d) for c in E.BINS if c not in skip]) for i in range(n)]
    with contextlib.redirect_stdout(io.StringIO()):
        z = E.report_curve(q(78.0, "bounce", 5, .01) + q(65.0, "pierce", 1, .1, (225,)) + q(45.0, "pierce", 1, .01, (195, 225)))
    get = lambda s: next(v for k, v in z.items() if s in k)
    b = get("62")
    check("缺一格也要報出其他格的最大差和缺哪一格", abs(b["max"] - .1) < 1e-9 and b["missing"] == [225] and b["shots"] == {"105": 1, "135": 1, "165": 1, "195": 1, "225": 0}, b)
    check("超過門檻＝沒過、缺格＝資料不足、都在門檻內才是過", (get("78")["result"], b["result"], get("42")["result"]) == ("過", "沒過", "資料不足"), z)
    check("球型照資料寫", get("78")["kinds"] == ["bounce"] and b["kinds"] == ["pierce"])
    check("過關條件：缺格或超標都不算過", E.curve_ok(get("78")) and not E.curve_ok(b) and not E.curve_ok(get("42")) and not E.curve_ok(get("71")))
    json.dumps(z, allow_nan=False)


def test_table():
    if not os.path.exists(M.TABLE):
        return check("assets/motion/motion.json 存在", False)
    m = M.load()
    d = m.d
    check("表讀得進來、每顆球的數字合理", bool(d["balls"]) and all(20 < b["v0"] < 130 and .4 < b["loss"] < .9 and .7 < b["tk"] < 1.4 for b in d["balls"].values()))
    check("表裡寫明 Gate 0 有沒有過", isinstance(d["gate"]["passed"], bool) and d["gate"]["passed"] == (d["gate"]["pierce_rel_median"] <= E.GATE_PIERCE and d["gate"]["curve_max"] <= E.GATE_CURVE))
    check("門檻沒被改過（15%、0.05）", (E.GATE_PIERCE, E.GATE_CURVE, E.BINS) == (.15, .05, (105, 135, 165, 195, 225)))
    with open(M.TABLE, encoding="utf-8") as f:
        json.load(f, parse_constant=lambda c: check("json 裡不能有 " + c, False))
    g = d["gate"]
    check("曲線有寫適用範圍和每一帶", "78" in g.get("curve_scope", "") and len(g.get("curve_bands", {})) == 4 and all(
        {"max", "shots", "missing", "kinds", "result"} <= set(v) for v in g["curve_bands"].values()))
    check("並列不看模型的碰撞認法、不給加速", {"pierce_blind", "pierce_blind_ci", "pierce_noboost", "pierce_noboost_ci"} <= set(g))
    kb = next(k for k, b in d["balls"].items() if b["kind"] == "bounce")
    check("反射的分布被壞資料污染，不能用，要寫原因", m.reach_samples(kb, [INF], np.random.default_rng(0)) is None and bool(d.get("usable", {}).get("bounce", {}).get("why")))
    k = next(k for k, b in d["balls"].items() if b["kind"] == "pierce")
    r = M.reach(k, [[INF], [500]])
    check("捷徑可以用", r.shape == (2,) and r[1] < r[0])


if __name__ == "__main__":
    for f in (test_model, test_unknown, test_region, test_blind, test_curve, test_fit, test_table):
        print(f.__name__)
        try:
            f()
        except Exception as e:                       # 一組壞掉，其他組照跑
            check(f"{f.__name__} 跑得完", False, repr(e))
    print("全部通過" if not FAILS else f"失敗 {len(FAILS)} 項：{FAILS}")
    sys.exit(1 if FAILS else 0)
