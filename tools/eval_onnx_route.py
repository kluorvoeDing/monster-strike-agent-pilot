"""
離線評測：BOSS 來源 MS_USE_ONNX=0／1 對路線預測準度的影響，並掃 view.ONNX_BOSS_K。只讀檔，不碰手機、不連網、不寫 shots 資料夾。

  python3 tools/eval_onnx_route.py [--json 輸出.json] [--k 0.45,0.50,0.55,0.60,0.65] [--boot 2000]

資料：shots.jsonl 裡有錄影路線（*_film.track.json）、出手前截圖（before_jpg）還在、球型已確認（compare_film.ball_of）的每一發。
每一發都真的呼叫 view.targets(出手前截圖)：
  - 模式 0：MS_USE_ONNX=0（detector.enabled() 每次呼叫都重讀環境變數，同一個行程切換就生效）
  - 模式 1：MS_USE_ONNX=1，ONNX_BOSS_K 用 monkeypatch 覆寫 view 模組的常數（onnx_bosses 每次呼叫才讀），不改檔
  啟動時先確認 ONNX 真的能跑（detect().ok）；不能跑就報錯結束，不會默默當成模式 0。模式 1 每一發的 detect 也記下 ok，
  有任何一發失敗同樣報錯。
結果餵 planner.trace（和 compare_film 一樣：60 次碰撞、path_u=6000、地形 land、球的能力 skills）。

量法沿用既有工具，不另外發明：
  - 路線吻合：compare_film 的整套前處理（錄影時間有問題不比、起點不對不比、between(5,190)、中間看不到 3 張且跳 60 u 截斷、
    被洞吸住／碰到轉送牆截斷、路程不到 SHORT 不比）＋ compare_film.along（TOL=30 u，沿預測路線往前找，第一次差超過 30 u 之前走了多遠）。
    L=300／600：只算能比的路程 >= L 的發；每發分數＝min(準的路程, L)／L；報平均、中位數、發數，和整段 L 都準的比例。
  - 真實碰撞：enemy_contacts.contacts（bounce_stats 切直線段、兩線交點＝碰撞時的球心、牆另外排除、離小怪框 40 u 內算小怪）。
    無樣板 BOSS 的真值（和 K 無關）：被標成「不明」、而且球心落在 ONNX BOSS 原始框（整張立繪）外擴球半徑 40 u 以內的碰撞。
    第一個非牆碰撞之前有「中間看不清楚／正面彈回／交點在場外／在牆旁邊但角度不像撞牆」的發不判（可能漏了一次碰撞）。
  - 模擬的第一個碰撞：trace 轉折點中不在牆上的第一點，看離哪個碰撞框最近（|gap| < 2 u）。
  - BOSS 命中：真實第一個碰到的是 BOSS 的發，模擬第一個碰到的是不是也是 BOSS；是的話量碰撞位置差（u）和反彈方向差（度）。
  - 第一碰撞一致率：模式 1 有 ONNX BOSS、真實第一碰撞是 BOSS 或小怪的反射發，模擬第一碰撞的種類相同的比例。

貫通球在 trace 裡不和敵人碰撞，所以兩種模式的路線必須逐發相同（自我檢查，印出來）；
比較與 K 掃描的分母只用「受影響的發」＝反射球、而且模式 1 找到 ONNX BOSS（全部反射發另外列一行）。

K 的採用規則（寫死在程式裡，跑之前就訂好）：候選 K 要同時滿足
  1. 兩半（依場次排序，奇偶場次分兩半；同一場同一隻 BOSS，不拆開）的主要指標（受影響發 600 u 吻合平均）都比 0.55 好；
  2. 依場次重抽（bootstrap）的全體差值 95% 信賴區間不含 0；
  3. 全體相對改善 >= 10%（AGENTS.md §2「≥10% 實質增益」）；
  4. BOSS 第一碰撞一致率不比 0.55 差。
都符合的取全體最好的；沒有就維持 0.55。
"""
import argparse
import json
import math
import os
import random
import statistics
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tools"))
import compare_film as C  # noqa: E402
import enemy_contacts as EC  # noqa: E402
import film_frames as FF  # noqa: E402
import shot_log as L  # noqa: E402
from ms.battle import detector as DT  # noqa: E402
from ms.battle import planner as P  # noqa: E402
from ms.battle import terrain as T  # noqa: E402
from ms.battle import view as V  # noqa: E402

A = C.A
KS = (0.45, 0.50, 0.55, 0.60, 0.65)
BASE_K = 0.55
LENS = (300.0, 600.0)
KPI_L = 600.0
GAIN_MIN = 0.10
BAD_MISS = ("看不清楚", "正面彈回", "場外", "角度不像撞牆")   # 這些「沒有量」在第一碰撞之前：可能漏了一次碰撞


class OnnxUnavailable(RuntimeError):
    pass


# ---------- 模式切換 ----------
def set_mode(onnx, k=None):
    os.environ["MS_USE_ONNX"] = "1" if onnx else "0"
    if k is not None:
        V.ONNX_BOSS_K = k


_det_log = []
_orig_detect_board = V.detect_board


def _logged_detect_board(a, conf=None):
    det = _orig_detect_board(a, conf)
    _det_log.append((det.ok, det.why))
    return det


def check_onnx(img_path):
    """ONNX 真的能跑才回；不能跑丟 OnnxUnavailable（附原因）。"""
    try:
        import onnxruntime  # noqa: F401
    except Exception as e:
        raise OnnxUnavailable(f"onnxruntime 不能 import：{type(e).__name__}: {e}")
    if not os.path.exists(DT.MODEL_PATH):
        raise OnnxUnavailable(f"沒有模型檔 {DT.MODEL_PATH}")
    set_mode(True)
    det = DT.detect(V.load(img_path, (0, 0, 1, 1)))
    if not det.ok:
        raise OnnxUnavailable(f"ONNX 偵測失敗：{det.why}")
    set_mode(False)
    off = DT.detect(V.load(img_path, (0, 0, 1, 1)))
    if off.ok:
        raise OnnxUnavailable("MS_USE_ONNX=0 時 detect 還是有跑：模式切換沒生效")


def call_targets(r, onnx, k=None):
    set_mode(onnx, k)
    n0 = len(_det_log)
    ts = V.targets(os.path.join(L.DIR, r["before_jpg"]), (0, 0, 1, 1), r["stage"])
    calls = _det_log[n0:]
    if onnx and calls and not all(ok for ok, _ in calls):
        raise OnnxUnavailable(f"{r['before_jpg']}：模式 1 的 ONNX 偵測失敗：{[w for ok, w in calls if not ok]}")
    if not onnx and any(ok for ok, _ in calls):
        raise OnnxUnavailable(f"{r['before_jpg']}：模式 0 的 ONNX 還在跑")
    return ts


# ---------- 模擬路線 ----------
def sim_path(r, foes, kind, skills, land):
    x0, y0 = r["seen"][str(r["me"])][:2]
    return [P.to_u(x, y, A) for x, y in P.trace((x0, y0), r["deg"], foes, kind, A, 60, path_u=6000, land=land, skills=skills)]


def sim_first(path, foes, land, skills):
    """模擬路線第一個不在牆上的碰撞：(種類 boss／enemy／block／None, 位置, 離開方向（單位向量）)。"""
    bx0, bx1, by0, by1 = P.bounds(A)
    boxes = [("boss" if e.get("boss") else "enemy", P.box_of(e, A)) for e in foes]
    blocks, _, _ = P.land_of(land, skills)
    boxes += [("block", b) for b in blocks]
    import numpy as np
    for i in range(1, len(path) - 1):            # 最後一點是路程用完（或進洞、碰轉送牆），不是碰撞
        x, y = path[i]
        if min(abs(x - bx0), abs(x - bx1), abs(y - by0), abs(y - by1)) <= 1.0:
            continue
        best = None
        for nm, b in boxes:
            g = abs(float(P._gap(np.array([x - b[0], y - b[1]]), np.array(b[2:]))))
            if best is None or g < best[0]:
                best = (g, nm)
        nx, ny = path[i + 1][0] - x, path[i + 1][1] - y
        m = math.hypot(nx, ny) or 1.0
        return (best[1] if best and best[0] < 2.0 else "?"), (x, y), (nx / m, ny / m)
    return None, None, None


def route_scores(path, pts):
    """compare_film.along 的結果 → {L: 分數 或 None（能比的路程不到 L）}，和 (準的路程, 能比的路程)。"""
    ok, total = C.along(path, pts)
    return {int(Ln): (min(ok, Ln) / Ln if total >= Ln else None) for Ln in LENS}, (ok, total)


# ---------- 真實碰撞（和 K 無關） ----------
def onnx_box_u(b):
    x0, y0, x1, y1 = b["box"]
    return x0 * P.W, y0 * P.W / A, x1 * P.W, y1 * P.W / A


def _in_boss(at, bosses):
    for b in bosses:
        x0, y0, x1, y1 = onnx_box_u(b)
        if x0 - P.BALL_R <= at[0] <= x1 + P.BALL_R and y0 - P.BALL_R <= at[1] <= y1 + P.BALL_R:
            return True
    return False


def _near_enemy(at, r):
    import numpy as np
    for e in r["enemies"]:
        if not e.get("boss"):
            b = P.box_of(e, A)
            if abs(float(P._gap(np.array([at[0] - b[0], at[1] - b[1]]), np.array(b[2:])))) <= EC.FAR:
                return True
    return False


def real_first(q, r, bosses):
    """回 {"strict": (...), "loose": (...)}；每個是 (種類 boss／enemy／block／unknown／None, 位置, 離開方向, 說明)，None＝不能判。
    strict：只用 enemy_contacts 量得到的碰撞，第一碰撞之前有量不到的轉彎就不判（見檔頭）。
    loose（寬鬆，另外列）：中間看不清楚的轉彎也用兩條線的交點當碰撞位置（交點在牆上當撞牆、往後找）；
    看不清楚的那段裡可能撞了不只一次，所以位置不一定準。"""
    res = EC.contacts(q, r)
    if res is None:
        x = (None, None, None, "不是反射或沒有路線")
        return {"strict": x, "loose": x}
    got, missed, seen = res
    if isinstance(seen, str):
        x = (None, None, None, seen)
        return {"strict": x, "loose": x}

    def judge(at, what0):
        what = {"小怪": "enemy", "方塊": "block", "BOSS": "boss"}.get(what0, "unknown")
        return "boss" if what == "unknown" and _in_boss(at, bosses) else what

    def vec(deg):
        a = math.radians(deg)
        return (math.cos(a), -math.sin(a))

    out = {}
    if not got:
        out["strict"] = (None, None, None, "沒有量到非牆碰撞")
    else:
        c = got[0]
        bad = [m for m in missed if m["f"][0] <= c["f"][0] and any(w in m["why"] for w in BAD_MISS)]
        at = tuple(float(v) for v in c["at"])
        out["strict"] = ((None, None, None, "第一碰撞之前有量不到的轉彎：" + bad[0]["why"]) if bad
                         else (judge(at, c["what"]), at, vec(c["turn"][1]), c["what"]))
    ev = sorted([(c["f"][0], 0, c) for c in got] + [(m["f"][0], 1, m) for m in missed], key=lambda v: (v[0], v[1]))
    out["loose"] = (None, None, None, "沒有量到非牆碰撞")
    for _f, kind, c in ev:
        if kind == 0:
            at = tuple(float(v) for v in c["at"])
            out["loose"] = (judge(at, c["what"]), at, vec(c["turn"][1]), c["what"])
            break
        why = c["why"]
        if "轉不到" in why or "方向幾乎沒變" in why:
            continue
        if "看不清楚" not in why:
            out["loose"] = (None, None, None, "第一碰撞之前有量不到的轉彎：" + why)
            break
        (ax, ay), (bx, by) = c["a"], c["b"]
        d1, d2 = (float(c["d1"][0]), float(c["d1"][1])), (float(c["d2"][0]), float(c["d2"][1]))
        den = d1[0] * d2[1] - d1[1] * d2[0]
        if abs(den) < 0.05:
            out["loose"] = (None, None, None, "看不清楚的轉彎，兩條線快要平行")
            break
        t = ((bx - ax) * d2[1] - (by - ay) * d2[0]) / den
        at = (ax + t * d1[0], ay + t * d1[1])
        if EC.B.wall(at):
            continue
        if not (0 < at[0] < 750 and 120 < at[1] < 1000):
            out["loose"] = (None, None, None, "看不清楚的轉彎，交點在場外")
            break
        what = "enemy" if _near_enemy(at, r) else "boss" if _in_boss(at, bosses) else "unknown"
        out["loose"] = (what, at, d2, "看不清楚的轉彎（交點）")
        break
    return out


def ang(a, b):
    return abs((math.degrees(math.atan2(-a[1], a[0]) - math.atan2(-b[1], b[0])) + 180) % 360 - 180)


# ---------- 主流程 ----------
def collect(ks):
    rows = [L.fixed(r) for r in L.read_jsonl(os.path.join(L.DIR, L.FILE))[0] if r.get("film")]
    accts = C.run_accounts()
    skip, shots = {}, []
    note = lambda why: skip.__setitem__(why, skip.get(why, 0) + 1)
    for q, r in enumerate(rows):
        fn = os.path.join(L.DIR, r["film"])[:-4] + ".track.json"
        me = C.ball_of(r, accts)
        if not os.path.exists(fn):
            note("沒有路線資料")
            continue
        if not r.get("before_jpg") or not os.path.exists(os.path.join(L.DIR, r["before_jpg"])):
            note(f"出手前截圖已清掉（{r['dev']} {r['stage']}）")
            continue
        if not me:
            note("不知道球型")
            continue
        if str(r["me"]) not in (r.get("seen") or {}):
            note("起點不明")
            continue
        track = FF.read(fn)
        if (track.get("quality") or {}).get("bad"):
            note("錄影時間有問題")
            continue
        shots.append((q, r, me, track))
    if not shots:
        raise SystemExit("沒有可用的發")
    check_onnx(os.path.join(L.DIR, shots[0][1]["before_jpg"]))
    V.detect_board = _logged_detect_board
    out = []
    try:
        for i, (q, r, (kind, skills), track) in enumerate(shots):
            x0, y0 = r["seen"][str(r["me"])][:2]
            st = (x0 * 750, y0 * 1334)
            img = V.load(os.path.join(L.DIR, r["before_jpg"]), (0, 0, 1, 1))
            land = T.complete(T.find(img), r["stage"])
            # ---- compare_film 的前處理（同一套規則） ----
            raw = FF.between(track, 5, 190)
            k = next((j for j, p in enumerate(raw) if math.dist(p[2:4], st) > 25), None)
            why, pts = "", None
            if not C.in_start(track, st):
                why = "錄影開頭球不在起點"
            elif k is None:
                why = "沒有追到飛行"
            else:
                part = [raw[k]]
                for a, b in zip(raw[k:], raw[k + 1:]):
                    if FF.far(a, b, 3) and math.dist(a[2:4], b[2:4]) > 60:
                        break
                    part.append(b)
                hole = None if "warp" in skills else C.sucked(raw[k:], land["holes"])[0]
                gate = None if "wall" in skills else C.gated(raw[k:], land.get("walls", ()), land.get("discs", ()))[0]
                stop = min((x for x in (hole, gate) if x is not None and x < len(part)), default=None)
                cut = part if stop is None else part[:stop + 1]
                pts = [st] + [tuple(p[2:4]) for p in cut]
                if len(pts) - 1 < 5 or C.length(pts) < C.SHORT:
                    why, pts = C.SHORT_TEXT, None
            # ---- 每種模式真的呼叫 targets ----
            tg = {"0": call_targets(r, False)}
            for kk in ks:
                tg[f"1@{kk:.2f}"] = call_targets(r, True, kk)
            bosses = [e for e in tg[f"1@{BASE_K:.2f}"] if e.get("src") == "onnx"]
            rec = {"q": q, "run": r["run"], "n": r["n"], "dev": r["dev"], "stage": r["stage"], "kind": kind, "why": why,
                   "n_targets": {m: len(v) for m, v in tg.items()},
                   "n_boss": {m: sum(1 for e in v if e.get("boss")) for m, v in tg.items()},
                   "boss_r": {m: [e["r"] for e in v if e.get("src") == "onnx"] for m, v in tg.items()},
                   "onnx_boss": bool(bosses), "modes": {}}
            for m, foes in tg.items():
                path = sim_path(r, foes, kind, skills, land)
                sc, (ok, total) = route_scores(path, pts) if pts else ({int(Ln): None for Ln in LENS}, (None, None))
                first = sim_first(path, foes, land, skills) if kind == "bounce" else (None, None, None)
                rec["modes"][m] = {"route": sc, "ok_u": ok, "seen_u": total, "path": [(round(x, 1), round(y, 1)) for x, y in path[:12]],
                                   "first": first[0], "first_at": first[1], "first_dir": first[2]}
            if kind == "bounce":
                rf = real_first(q, r, bosses) if why != "錄影開頭球不在起點" else {"strict": (None, None, None, why), "loose": (None, None, None, why)}
                rec["real_first"], rec["real_at"], rec["real_dir"], rec["real_note"] = rf["strict"]
                rec["loose_first"], rec["loose_at"], rec["loose_dir"], rec["loose_note"] = rf["loose"]
            out.append(rec)
            if (i + 1) % 50 == 0:
                print(f"  …已處理 {i + 1}/{len(shots)} 發", file=sys.stderr)
    finally:
        V.detect_board = _orig_detect_board
        V.ONNX_BOSS_K = BASE_K_ORIG
    return out, skip


BASE_K_ORIG = V.ONNX_BOSS_K


def stats(vals):
    v = [x for x in vals if x is not None]
    if not v:
        return {"n": 0, "mean": None, "median": None, "full": None}
    return {"n": len(v), "mean": statistics.fmean(v), "median": statistics.median(v), "full": sum(1 for x in v if x >= 0.999) / len(v)}


def boss_stats(recs, m, pre="real"):
    """BOSS 命中（真實第一碰撞＝BOSS 的發）與第一碰撞一致率。pre："real"＝嚴格、"loose"＝寬鬆（見 real_first）。"""
    F, AT, D = pre + "_first", pre + "_at", pre + "_dir"
    hit = [x for x in recs if x["kind"] == "bounce" and x.get(F) == "boss"]
    h = [x for x in hit if x["modes"][m]["first"] == "boss"]
    pos = [math.dist(x["modes"][m]["first_at"], x[AT]) for x in h]
    dire = [ang(x["modes"][m]["first_dir"], x[D]) for x in h]
    agree_set = [x for x in recs if x["kind"] == "bounce" and x["onnx_boss"] and x.get(F) in ("boss", "enemy")]
    agree = [x["modes"][m]["first"] == x[F] for x in agree_set]
    fp_set = [x for x in agree_set if x[F] == "enemy"]
    return {"boss_shots": len(hit), "sim_hit": len(h), "hit_rate": len(h) / len(hit) if hit else None,
            "pos_err_mean": statistics.fmean(pos) if pos else None, "pos_err_median": statistics.median(pos) if pos else None,
            "dir_err_mean": statistics.fmean(dire) if dire else None, "dir_err_median": statistics.median(dire) if dire else None,
            "agree_n": len(agree), "agree": sum(agree) / len(agree) if agree else None,
            "false_boss_n": len(fp_set), "false_boss": (sum(x["modes"][m]["first"] == "boss" for x in fp_set) / len(fp_set)) if fp_set else None}


def kpi(recs, m):
    v = [x["modes"][m]["route"][int(KPI_L)] for x in recs]
    v = [y for y in v if y is not None]
    return statistics.fmean(v) if v else None


def boot_ci(recs, m, base, n, seed=12345):
    """依場次重抽，(m 的 KPI − base 的 KPI) 的 95% 信賴區間。"""
    by = {}
    for x in recs:
        if x["modes"][m]["route"][int(KPI_L)] is not None:
            by.setdefault(x["run"], []).append(x["modes"][m]["route"][int(KPI_L)] - x["modes"][base]["route"][int(KPI_L)])
    runs = sorted(by)
    if len(runs) < 2:
        return None
    rnd, ds = random.Random(seed), []
    for _ in range(n):
        d = [v for _ in runs for v in by[rnd.choice(runs)]]
        ds.append(statistics.fmean(d))
    ds.sort()
    return ds[int(0.025 * n)], ds[int(0.975 * n) - 1]


def fmt(v, pct=False, d=1):
    if v is None:
        return "—"
    return f"{v * 100:.{d}f}%" if pct else f"{v:.{d}f}"


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("--json", help="把結果寫到這個路徑")
    ap.add_argument("--k", default=",".join(f"{k:.2f}" for k in KS))
    ap.add_argument("--boot", type=int, default=2000)
    args = ap.parse_args()
    ks = tuple(float(v) for v in args.k.split(","))
    if BASE_K not in ks:
        ks = tuple(sorted(ks + (BASE_K,)))
    if abs(BASE_K_ORIG - BASE_K) > 1e-9:
        print(f"注意：view.ONNX_BOSS_K 現在是 {BASE_K_ORIG}，比較基準仍是 {BASE_K}")
    t0 = time.time()
    try:
        recs, skip = collect(ks)
    except OnnxUnavailable as e:
        print(f"錯誤：ONNX 不能用，無法評測模式 1。{e}", file=sys.stderr)
        sys.exit(2)
    base = f"1@{BASE_K:.2f}"
    modes = ["0"] + [f"1@{k:.2f}" for k in ks]
    print(f"資料夾 {L.DIR}；耗時 {time.time() - t0:.0f} 秒")
    print("沒有算進來的發：" + ("、".join(f"{k} {v}" for k, v in sorted(skip.items())) or "沒有"))
    by_stage = {}
    for x in recs:
        by_stage[x["dev"], x["stage"], x["kind"]] = by_stage.get((x["dev"], x["stage"], x["kind"]), 0) + 1
    print("可用的發（有出手前截圖、路線、球型）：" + "、".join(f"{d} {s} {'反射' if k == 'bounce' else '貫通'} {n}" for (d, s, k), n in sorted(by_stage.items())))
    no_tpl = sorted({x["stage"] for x in recs if not V.has_boss_templates(x["stage"])})
    print(f"沒有 BOSS 樣板的關卡（BOSS 只能靠 ONNX）：{', '.join(no_tpl) or '沒有'}")

    # ---- 模式真的切換的證據 ----
    print("\n[模式佐證] 每種模式 targets 回傳的目標數（全部發加總）")
    for m in modes:
        nt = sum(x["n_targets"][m] for x in recs)
        nb = sum(x["n_boss"][m] for x in recs)
        sb = sum(1 for x in recs if x["n_boss"][m])
        print(f"  {'MS_USE_ONNX=0' if m == '0' else 'MS_USE_ONNX=1 K=' + m[2:]:<22} 目標 {nt:5d}、BOSS {nb:4d}（{sb} 發有 BOSS）")
    ex = next((x for x in recs if x["onnx_boss"]), None)
    if ex:
        print(f"  K 覆寫生效（{ex['run']}-{ex['n']} 第一隻 ONNX BOSS 的 r）：" + "、".join(f"K={m[2:]} r={ex['boss_r'][m][0]}" for m in modes[1:]))
    pierce = [x for x in recs if x["kind"] == "pierce"]
    same = sum(all(x["modes"][m]["path"] == x["modes"]["0"]["path"] for m in modes) for x in pierce)
    print(f"  自我檢查：貫通球 {len(pierce)} 發中 {same} 發在每種模式的路線完全相同（應該全部相同）")
    if same != len(pierce):
        print("  ！！貫通球的路線因模式而不同：流程有錯，下面的數字不可信")

    bounce = [x for x in recs if x["kind"] == "bounce"]
    aff = [x for x in bounce if x["onnx_boss"]]
    real_boss = [x for x in bounce if x.get("real_first") == "boss"]
    why_cnt = {}
    for x in recs:
        if x["why"]:
            why_cnt[x["why"]] = why_cnt.get(x["why"], 0) + 1
    print(f"\n路線吻合不比的發：" + ("、".join(f"{k} {v}" for k, v in why_cnt.items()) or "沒有"))
    print(f"反射 {len(bounce)} 發；其中模式 1（K={BASE_K}）找到 ONNX BOSS 的（受影響）{len(aff)} 發、{len({x['run'] for x in aff})} 場；"
          f"真實第一個非牆碰撞是無樣板 BOSS 的 {len(real_boss)} 發、{len({x['run'] for x in real_boss})} 場")
    loose_boss = [x for x in bounce if x.get("loose_first") == "boss"]
    print(f"  寬鬆（看不清楚的轉彎也用交點）：真實第一碰撞是無樣板 BOSS 的 {len(loose_boss)} 發、{len({x['run'] for x in loose_boss})} 場")
    for pre, zh in (("real", "嚴格"), ("loose", "寬鬆")):
        rf = {}
        for x in bounce:
            k = x.get(pre + "_first") or "不能判"
            rf[k] = rf.get(k, 0) + 1
        print(f"  反射發的真實第一碰撞（{zh}）：" + "、".join(f"{k} {v}" for k, v in sorted(rf.items())))

    # ---- 模式 0 vs 1 ----
    print("\n[MS_USE_ONNX=0 vs 1]（路線吻合＝compare_film.along，TOL 30 u；分數＝min(準的路程, L)/L）")
    head = f"  {'資料集':<16}{'模式':<14}" + "".join(f"{int(Ln)}u 平均  中位   整段準  發數  " for Ln in LENS)
    print(head)
    for name, sub in (("受影響反射", aff), ("全部反射", bounce), ("貫通", pierce)):
        for m in ("0", base):
            row = f"  {name:<14}{('ONNX=0' if m == '0' else 'ONNX=1'):<14}"
            for Ln in LENS:
                s = stats([x["modes"][m]["route"][int(Ln)] for x in sub])
                row += f"{fmt(s['mean'], True):>7} {fmt(s['median'], True):>6} {fmt(s['full'], True):>7} {s['n']:>5}  "
            print(row)
    for Ln in LENS:
        pr = [(x["modes"][base]["route"][int(Ln)], x["modes"]["0"]["route"][int(Ln)]) for x in aff if x["modes"]["0"]["route"][int(Ln)] is not None]
        up, down = sum(a > b + 1e-9 for a, b in pr), sum(a < b - 1e-9 for a, b in pr)
        line = f"  受影響反射 {int(Ln)}u 逐發：ONNX=1 比 0 好 {up} 發、差 {down} 發、一樣 {len(pr) - up - down} 發"
        if int(Ln) == int(KPI_L):
            ci = boot_ci(aff, base, "0", args.boot)
            line += f"；依場次重抽（1 − 0）95% 信賴區間 [{fmt(ci[0] * 100, d=2)}, {fmt(ci[1] * 100, d=2)}] 百分點" if ci else ""
        print(line)
    print("\n[無樣板 BOSS 命中]（真實第一碰撞＝BOSS 的發；位置差 u、反彈方向差 度）")
    for pre, zh in (("real", "嚴格"), ("loose", "寬鬆")):
        for m in ("0", base):
            b = boss_stats(recs, m, pre)
            print(f"  {zh} {('ONNX=0' if m == '0' else 'ONNX=1'):<8} 模擬也先撞 BOSS {b['sim_hit']}/{b['boss_shots']}（{fmt(b['hit_rate'], True)}）；"
                  f"位置差 平均 {fmt(b['pos_err_mean'])}、中位 {fmt(b['pos_err_median'])}；方向差 平均 {fmt(b['dir_err_mean'])}°、中位 {fmt(b['dir_err_median'])}°；"
                  f"第一碰撞種類一致 {fmt(b['agree'], True)}（{b['agree_n']} 發）；真實先撞小怪卻預測先撞 BOSS {fmt(b['false_boss'], True)}（{b['false_boss_n']} 發）")

    # ---- K 掃描 ----
    runs = sorted({x["run"] for x in recs})
    half = {r: i % 2 for i, r in enumerate(runs)}
    parts = (("全體", aff), ("半 A（偶數場）", [x for x in aff if half[x["run"]] == 0]), ("半 B（奇數場）", [x for x in aff if half[x["run"]] == 1]))
    print(f"\n[ONNX_BOSS_K 掃描] 主要指標＝受影響反射發的 {int(KPI_L)}u 吻合平均（越高越好）")
    for nm, sub in parts:
        print(f"  {nm}：{len({x['run'] for x in sub})} 場、{len(sub)} 發（{KPI_L:.0f}u 可比 {sum(1 for x in sub if x['modes'][base]['route'][int(KPI_L)] is not None)} 發）")
    print(f"  {'K':<6}" + "".join(f"{nm:<16}" for nm, _ in parts) + f"{'300u 全體':<11}{'BOSS 命中':<12}{'位置差中位':<11}{'方向差中位':<11}{'一致率':<8}{'誤判BOSS':<9}"
          + "｜寬鬆：BOSS 命中、位置差中位、方向差中位、一致率、誤判BOSS")
    sweep = {}
    for k in ks:
        m = f"1@{k:.2f}"
        vals = [kpi(sub, m) for _, sub in parts]
        b, bl = boss_stats(recs, m), boss_stats(recs, m, "loose")
        s300 = stats([x["modes"][m]["route"][300] for x in aff])
        sweep[k] = {"kpi": vals, "boss": b, "boss_loose": bl, "s300": s300["mean"], "ci": boot_ci(aff, m, base, args.boot) if m != base else None}
        print(f"  {k:<6.2f}" + "".join(f"{fmt(v, True, 2):<16}" for v in vals) + f"{fmt(s300['mean'], True):<11}"
              f"{str(b['sim_hit']) + '/' + str(b['boss_shots']):<12}{fmt(b['pos_err_median']):<11}{fmt(b['dir_err_median']):<11}"
              f"{fmt(b['agree'], True):<8}{fmt(b['false_boss'], True):<9}"
              f"｜{bl['sim_hit']}/{bl['boss_shots']}、{fmt(bl['pos_err_median'])}、{fmt(bl['dir_err_median'])}、{fmt(bl['agree'], True)}、{fmt(bl['false_boss'], True)}")
    print("  依場次重抽的全體差值（K − 0.55）95% 信賴區間：" + "、".join(
        f"K={k:.2f} [{fmt(v['ci'][0] * 100, d=2)}, {fmt(v['ci'][1] * 100, d=2)}] 百分點" for k, v in sweep.items() if v["ci"]))

    # ---- 決定 ----
    b0 = sweep[BASE_K]
    ok_k, reasons = [], {}
    for k, v in sweep.items():
        if k == BASE_K:
            continue
        why = []
        if not all(a is not None and c is not None and a > c for a, c in zip(v["kpi"][1:], b0["kpi"][1:])):
            why.append("兩半沒有都比 0.55 好")
        if not v["ci"] or v["ci"][0] <= 0:
            why.append("信賴區間含 0 或更差")
        if not (v["kpi"][0] and b0["kpi"][0] and (v["kpi"][0] - b0["kpi"][0]) / b0["kpi"][0] >= GAIN_MIN):
            why.append(f"全體改善不到 {GAIN_MIN:.0%}")
        if (v["boss"]["agree"] or 0) < (b0["boss"]["agree"] or 0):
            why.append("第一碰撞一致率變差")
        reasons[k] = why
        if not why:
            ok_k.append(k)
    pick = max(ok_k, key=lambda k: sweep[k]["kpi"][0]) if ok_k else BASE_K
    print("\n[採用規則] 兩半都 > 0.55、bootstrap 95% CI 不含 0、全體相對改善 >= 10%、BOSS 第一碰撞一致率不變差")
    for k, why in reasons.items():
        print(f"  K={k:.2f}：{'符合' if not why else '、'.join(why)}")
    print(f"結論：ONNX_BOSS_K {'改成 ' + str(pick) if pick != BASE_K else '維持 0.55'}")

    if args.json:
        js = {"ks": ks, "pick": pick, "skip": skip, "sweep": {str(k): v for k, v in sweep.items()},
              "mode_compare": {m: {"boss": boss_stats(recs, m), "boss_loose": boss_stats(recs, m, "loose"), **{f"{nm}_{int(Ln)}": stats([x["modes"][m]["route"][int(Ln)] for x in sub])
                                                             for nm, sub in (("affected", aff), ("bounce", bounce), ("pierce", pierce)) for Ln in LENS}}
                               for m in ("0", base)},
              "half_runs": half, "shots": recs}
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(js, f, ensure_ascii=False, indent=1, default=str)
        print(f"結果寫到 {args.json}")


if __name__ == "__main__":
    main()
