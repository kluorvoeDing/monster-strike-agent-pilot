"""
球速模型（ms/battle/motion.py）的擬合和 Gate 0 評估。只讀 .debug_captures/shots，不碰手機。
  python3 tools/eval_motion.py                 評估（依場次分 5 折，全部參數都只用訓練折）
  python3 tools/eval_motion.py --write         評估後用全部資料重新擬合，寫 assets/motion/motion.json
  python3 tools/eval_motion.py --no-pierce     只印曲線和反射型（除錯用，不看貫通分數）
  python3 tools/eval_motion.py --json 檔案      另存每一發的結果

===== 看貫通分數之前就寫死的規則（2027-01-01；看過之後不准改門檻、不准改這一段） =====
Gate 0（兩條都要過）：
  A. 貫通整發路程的相對誤差，中位數 <= 15%。已知「實際碰撞」的第幾張和次數（次數取整數，不把速度重新對齊到觀測值）。
     對象：貫通、停球位置有確認、追蹤缺口加起來 <= 40 張、球有 V0（critic-physics 的同一批，43 發）。
     「實際路程」＝看得到的位置一張一張的弦長加總（和 critic 一樣；轉角、缺口會少算，補上之後的數字另外列，不算過關條件）。
     中途加速沒有模型，照 critic 的做法把觀測到的倍率給進去（才能和它的 25% 比）；不給加速的數字另外列。
  B. 沒有碰撞的速度曲線：出手約 78 u／張 的球，第一次變慢或變快之前，第 105／135／165／195／225 張（各 ±15）
     「預測中位數 － 觀測中位數」每一格都 <= 0.05（速度除以出手速度）。其他速度帶另外列，不算過關條件。
折：場次依 md5 排序後輪流分 5 折；V0、loss、g、時間軸、爬行、停止門檻、常數基準、分布寬度都只用訓練折。
信賴區間：以場次為單位重抽 2000 次；和基準的差用同一發配對。
停損：g 最多兩個版本（v1、v2），v2 之後不管過不過都停。
基準（PATHS、常數）是出手前就有的，模型這裡拿到了實際碰撞：贏過它們**不代表**出手前能預測。
===== 以上是寫死的規則 =====

更正（2027-01-01 審查後補的，門檻和過關算法都沒動）：
- A 寫「不把速度重新對齊到觀測值」，實際上只有「碰撞」做到。「加速」會乘上觀測和模型的差，等於在那一點把速度對齊到觀測值。
- 碰撞的次數是從「模型預測和觀測速度的差」推出來的，模型自己的誤差會被當成碰撞或加速吸收掉，所以 A 的數字偏樂觀。
  對照 events(blind=True)：只看相鄰兩小段自己的斜率，不看模型。它仍然拿到觀測的加速倍率，本身也有雜訊，同樣不是真值。
- B 只看約 78 的反射球，是看分數前自己選的；需求原本沒有限定速度帶。其他速度帶的結果要一起報，「B 過」不能套到貫通球。
"""
import argparse
import collections
import hashlib
import json
import math
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [HERE, os.path.join(HERE, "tools")]
from ms.battle import motion as M  # noqa: E402
from ms.battle.planner import PATHS, PATH_U  # noqa: E402

FOLDS, BOOT = 5, 2000
GATE_PIERCE, GATE_CURVE, BINS = 0.15, 0.05, (105, 135, 165, 195, 225)
T1, VR = 250.0, 75.0                 # 時間軸的單位，只是固定尺度（和 g 一起定義，不是另外的參數）
KNOT, X_TOP, X_ALL = 0.05, 1.1, 1.4              # g 的查表間隔、有足夠資料的上限（再後面多半已經在爬行，照冪次往外推）
V_MIN = 4.0                          # 低於這個（接近爬行）的速度不拿來學 g
E0, E1 = 0.015, 0.2                  # 擬合的容許誤差（對數）＝E0＋E1×x^5：時間軸差 4%，在快停的尾巴就會差很多，不能和前段用同一把尺；
                                     # 超過的（抓錯的段、畫面上看不到的加速）權重變小
P0 = (1.1, .15, .8, 0.0)             # 起點：gamma、q、r、iPhone 7 修正（對數）
TK, TK_SD = np.exp(np.linspace(-.3, .3, 31)), 0.1    # 每顆球的時間軸修正：試的範圍、預期的標準差
KIND = {"bounce": "反射", "pierce": "貫通"}
USABLE = {                           # 路程分布（resid）能不能用。手動決定，--write 不會自己翻過來；要改成 True 先查清楚壞掉的發
    "bounce": dict(ok=False, why="殘差混進追蹤或停球判定失敗的發（碰 0～1 次的留出覆蓋率只有約一成），整體的 80% 是湊出來的"),
    "pierce": dict(ok=True, why="只能當很寬的路程範圍；Gate 0 沒過，不准拿來瞄準停球點")}
DROP, RISE = 0.5, 1.12               # 掉的對數超過半次 loss 才算一次；超過 1.12 倍算加速


# ---------- 從追好的路線算速度（沿用 critic-physics/b.py 的做法，重新寫在這裡，不依賴暫存檔） ----------
def pieces(track, start, rest):
    """一發 → {"runs": [每一小段直線的速度], "dist", "stop", "freeze", "gap"}；出手看不到回 None。
    時間都從出手算起（張）。runs 的 f＝到那一段之前累積停頓幾張。"""
    D = []                                                     # 位置沒變的合成一格：[第一次看到, 最後看到, x, y]
    for p in track["pts"]:
        if D and math.dist(p[2:4], D[-1][2:]) < 1.2:
            D[-1][1] = p[1]
        else:
            D.append([p[1], p[1], p[2], p[3]])
    st = [(math.dist(a[2:], c[2:]), math.atan2(c[3] - a[3], c[2] - a[2]), a[1] - a[0], c[0] - a[1], a[1], c[0], a[2:], c[2:])
          for a, c in zip(D, D[1:])]
    k = next((i for i, x in enumerate(st) if x[0] > 10 and math.dist(x[6], start) < 90 and x[4] > track["ts0"] + .15), None)
    if k is None:
        return None
    st = st[k:]
    tl, fz, nfz, runs, cur, stops = st[0][4], 0.0, 0, [], [], []

    def close():
        c = list(cur)
        cur.clear()
        if len(c) < 4:
            return
        d = np.array([x[0] for x in c])
        m = np.median(np.sort(d)[:max(2, len(d) // 2 + 1)])
        n = np.maximum(1, np.round(d / m))
        v = d.sum() / n.sum()
        u = d / n                                            # 快停的時候一小段裡就會慢 20% 以上，先拿掉直線趨勢再看穩不穩（不然尾巴會整段不見）
        z = np.cumsum(n) - n / 2
        sl = np.median([(u[j] - u[i]) / (z[j] - z[i]) for i in range(len(u)) for j in range(i + 1, len(u))])
        good = np.abs(u - np.median(u - sl * z) - sl * z) / v < max(.08, 1.2 / v)
        if good.mean() < .75 or v < 1.5:
            return
        s = d / n
        runs.append(dict(v=float(v), a=float(np.median(s[:3])), b=float(np.median(s[-3:])), t0=(c[0][4] - tl) * 60 - c[0][8],
                         t1=(c[-1][5] - tl) * 60 - c[0][8], f=c[0][8], nf=c[0][9]))

    for i, x in enumerate(st):
        if i > 0 and x[2] > .01 and max(x[0], st[i - 1][0]) > 4:       # 位置沒動的張數都不算時間：碰撞停頓、也包括手機慢了重複的那一張
            fz += x[2] * 60
            if x[2] > .045:                                            # 超過 2.7 張才當成碰撞停頓，把區段斷開
                nfz += 1
                stops.append((x[4] - tl) * 60 - fz)
                close()
        if x[3] > .055:
            close()
        if cur and abs(math.remainder(x[1] - cur[-1][1], 2 * math.pi)) > math.radians(4 if x[0] > 12 else 12):
            close()
        if len(cur) >= 12:
            close()
        cur.append(x + (fz, nfz))
    close()
    e, i = D[-1], len(D) - 1
    while i > 0 and math.dist(D[i - 1][2:], e[2:]) < 5:
        i -= 1
    ok = e[1] - D[i][0] > .4 and rest is not None and math.dist(rest, e[2:]) < 20
    return dict(runs=runs, stops=stops, dist=sum(x[0] for x in st), dist2=full_length(st), stop=(D[i][0] - tl) * 60 - fz if ok else None, freeze=fz,
                gap=sum(max(0, x[3] - .035) for x in st) * 60,
                tail=[x[0] for x in st if ok and x[4] > D[i][0] - .25 and x[3] < .03])


def full_length(st):
    """校正過的路程：弦長加總會漏掉兩種路——轉彎那一張切了角、追蹤缺口裡的反彈。
    轉彎：用前後方向解出「先走 L1 再走 L2」的真正長度（純幾何）；解不出來或缺口裡不只轉一次，就用前後的速度 × 張數。"""
    out = 0.0
    sp = lambda i: st[i][0] / max(1, round(st[i][3] * 60)) if 0 <= i < len(st) else 0.0
    for i, x in enumerate(st):
        n = max(1, round(x[3] * 60))
        near = [sp(j) for j in (i - 2, i - 1, i + 1, i + 2) if 0 <= j < len(st) and st[j][3] < .025]
        a, c = (st[i - 1] if i else None), (st[i + 1] if i + 1 < len(st) else None)
        if not near or not a or not c or x[0] < 4:
            out += x[0]
            continue
        v, turn = float(np.median(near)), abs(math.remainder(c[1] - a[1], 2 * math.pi))
        if turn < .1 and n <= 2:
            out += x[0]
            continue
        L = None
        if .1 < turn < math.pi - .1:                                   # L1·u1 ＋ L2·u2 ＝ 這一步的位移
            dx, dy = x[7][0] - x[6][0], x[7][1] - x[6][1]
            k = math.sin(c[1] - a[1])
            l1, l2 = (dx * math.sin(c[1]) - dy * math.cos(c[1])) / k, (dy * math.cos(a[1]) - dx * math.sin(a[1])) / k
            if min(l1, l2) > -.15 * v and l1 + l2 < 1.15 * v * n + 3:
                L = l1 + l2
        out += max(x[0], L if L is not None else min(v * n, x[0] + v * n * .99))
    return out


def read_shots():
    """所有能用的發：iPhone 7／8、追蹤沒有標成壞掉、每秒 50 張以上、球型確認過。"""
    import compare_film as C
    import shot_log as L
    acc, out, n = C.run_accounts(), [], collections.Counter()
    for r in L.read_jsonl(os.path.join(L.DIR, L.FILE))[0]:
        if not r.get("film"):
            continue
        n["有錄影"] += 1
        r = L.fixed(r)
        f, b = os.path.join(L.DIR, r["film"][:-4] + ".track.json"), C.ball_of(r, acc)
        if not os.path.exists(f) or not b or r["dev"] not in ("iphone7", "iphone8"):
            continue
        with open(f, encoding="utf-8") as h:
            t = json.load(h)
        q, s = t["quality"], r["seen"].get(str(r["me"]))
        if q.get("bad") or q["fps"] < 50 or not t["pts"] or not s:
            continue
        rest = next((y for y in ((r.get(z) or {}).get("balls", {}).get(str(r["me"])) for z in ("end", "after")) if y), None)
        o = pieces(t, (s[0] * 750, s[1] * 1334), (rest[0] * 750, rest[1] * 1334) if rest else None)
        if o:
            a = acc.get(r["run"], C.OLD_DEV_ACCOUNT[r["dev"]])
            out.append(dict(o, kind=b[0], dev=r["dev"], key=f"{a}/{r['me']}", run=r["run"], film=r["film"]))
    n["能用"] = len(out)
    return out, n


# ---------- 擬合 ----------
def mode(v, w, rel=.02):
    """最密（權重加總最大）的那一群：回 (中位數, 權重)。一樣多就取快的：碰撞只會變慢。"""
    v, w = np.asarray(v, float), np.asarray(w, float)
    c = np.array([w[np.abs(v / x - 1) < rel].sum() + 1e-6 * x for x in v])
    i = int(np.argmax(c))
    return float(np.median(v[np.abs(v / v[i] - 1) < rel])), float(int(c[i]))


def fit_v0(shots):
    """每顆球的出手速度：20 張以內的第一小段，取最密的那一群；還沒停頓過的算兩份（一定還沒撞到東西）。
    同一群不到 3 份就不給（不猜）。"""
    g = collections.defaultdict(list)
    for o in shots:
        if o["runs"] and o["runs"][0]["t0"] < 20:
            g[o["key"], o["kind"]].append((o["runs"][0]["a"], 2 if o["runs"][0]["nf"] == 0 else 1))
    out = {}
    for (k, kd), v in g.items():
        x, n = mode(*zip(*v))
        if n >= 3:
            out[k] = dict(v0=round(x, 2), kind=kd, n_v0=sum(abs(a / x - 1) < .02 for a, _ in v), tk=1.0)
    return out


def fit_loss(shots, balls):
    """每顆球的損失：只有 0.5（貫通）／0.7（反射）的次數明顯比預設多，才蓋掉預設（至少 3 次而且過半）。"""
    c = collections.defaultdict(collections.Counter)
    for o in shots:
        for a, b in zip(o["runs"], o["runs"][1:]):
            x = b["a"] / a["b"]
            if b["t0"] < 90 and a["b"] > 12:
                base = M.DEFAULT_LOSS[o["kind"]]
                for z in (base, base - .1):
                    c[o["key"]][round(z, 1)] += abs(x - z) < .04
    for k, b in balls.items():
        base = M.DEFAULT_LOSS[b["kind"]]
        alt = round(base - .1, 1)
        b["loss"] = alt if c[k][alt] >= 3 and c[k][alt] > c[k][base] else base
        b["n_loss"] = {str(z): int(n) for z, n in sorted(c[k].items())}


def slope(q):
    """一小段自己的衰減（每張掉多少對數）。"""
    return math.log(q["a"] / q["b"]) / max(q["t1"] - q["t0"] - 3, 1)


def events(o, m, b, blind=False):
    """推出來的碰撞：[(第幾張, 倍率, 是不是加速)]，和每一小段屬於第幾個區段。
    先扣掉自然衰減，再把剩下的掉速取整數次 loss（不到半次＝沒碰），所以碰撞不會把速度對齊到觀測值；
    **加速會**：直接乘上剩下的差。自然衰減預設用模型算，模型的誤差會被當成碰撞或加速吸收掉；
    blind=True 改用相鄰兩小段自己的斜率外推，不看模型（只給評估對照，擬合不用）。"""
    ev, seg, A, S, v, t = [], [], b["v0"], b["v0"], b["v0"], 0.0
    ll, last = math.log(b["loss"]), None
    for r in o["runs"]:
        T = float(m.scale(b, A / S, S / b["v0"]))
        if blind:
            x = math.log(r["a"] / v) + max(0.0, slope(r) if last is None else (slope(last) + slope(r)) / 2) * (r["t0"] - t + 3)
        else:
            x = math.log(r["a"] / v) + float(m.H(r["t0"] / T) - m.H(t / T))
        last = r
        if v > 6 or r["a"] > 6 and x > math.log(1.5):           # 很慢的時候只認很明顯的加速
            when = [z for z in o["stops"] if t - 1 <= z <= r["t0"] + 1] or [(t + r["t0"]) / 2]     # 碰撞停頓的時刻；沒看到停頓才取中間
            if x > math.log(RISE):
                ev.append((when[-1], math.exp(x), True))
                A, S = A * math.exp(x), S + r["a"] * (1 - math.exp(-x))
            elif x / ll > DROP:
                n = max(1, round(x / ll))
                part = np.array_split(np.arange(n), len(when)) if n > len(when) else [[0]] * n
                pick = when if n >= len(when) else [when[i] for i in np.linspace(0, len(when) - 1, n).round().astype(int)]
                ev += [(z, b["loss"] ** len(q), False) for z, q in zip(pick, part)]                # 次數是整數，分到看得到的停頓上
                A *= b["loss"] ** n
        seg.append((len(ev), A / S, S / b["v0"]))
        v, t = r["b"], r["t1"]
    return ev, seg


def broken(p, r):
    """相鄰兩小段之間有沒有出事（碰撞、加速）：用兩段自己的斜率外推，不靠模型。
    不能只看「差超過幾 %」：快停的時候幾張就自然掉 8%，那樣會把所有掉得快的區段丟掉，只剩下平的（第一次就是這樣弄歪的）。"""
    gap = r["t0"] - p["t1"]
    e = math.log(r["a"] / p["b"]) + max(0.0, (slope(p) + slope(r)) / 2) * (gap + 3)
    return gap > 15 or abs(e) > max(.1, .6 / r["a"])


def fit_g(shots, m):
    """一個共用的單調 g＋時間軸的三個次方。每個沒有碰撞的區段有自己的高度，所以 loss 和加速量得不準不會弄歪 g。"""
    from scipy.optimize import minimize, nnls
    rows, ids, grp, who = [], [], [], []
    for i, o in enumerate(shots):
        b = m.ball(o["key"])
        if not b:
            continue
        s, last = 0, None
        for r, (_, L, B) in zip(o["runs"], events(o, m, b)[1]):
            s += last is not None and broken(last, r)
            last = r
            if r["v"] >= V_MIN:
                rows.append(((r["t0"] + r["t1"]) / 2, math.log(r["v"]), b["v0"], L, B, o["dev"] == "iphone7"))
                ids.append((i, s))
                who.append(o["key"])
                grp.append((round(b["v0"] / 15), 9 if B > 1 else min(3, int(-math.log(min(L, 1)) / .55))))    # 速度帶 × 慢了多少（加速過的自成一組）
    R, sid = np.array(rows), np.unique(np.array(ids), axis=0, return_inverse=True)[1].ravel()
    cnt = np.bincount(sid)
    use = (cnt[sid] >= 2) & (R[:, 0] < X_TOP * T1 * (R[:, 2] / VR) ** P0[0] * R[:, 3] ** P0[1] * R[:, 4] ** P0[2])      # 用固定的起點決定誰算數，調次方不能把點踢掉
    who, tk = np.array(who)[use], np.ones(int(use.sum()))
    R, sid = R[use], np.unique(sid[use], return_inverse=True)[1]
    gid = np.unique(np.array(grp)[use], axis=0, return_inverse=True)[1].ravel()
    w0 = 1 / np.bincount(gid)[gid]                                      # 各速度帶總權重一樣
    w0 *= len(w0) / w0.sum()
    kn = np.arange(0, X_ALL + KNOT / 2, KNOT)
    axis = lambda p: T1 * (R[:, 2] / VR) ** p[0] * R[:, 3] ** p[1] * R[:, 4] ** p[2] * np.exp(p[3] * R[:, 5])
    tol = E0 + E1 * np.minimum(R[:, 0] / axis(P0), X_TOP) ** 5            # 用固定的起點算，免得靠改時間軸來放寬容許誤差
    w0 = w0 / tol ** 2

    def solve(p, full=False):
        x = np.minimum(R[:, 0] / axis(p) / tk, X_ALL)
        A = -np.clip((x[:, None] - kn[None, :-1]) / KNOT, 0, 1)         # ln g = －Σ 增量（都 >= 0）
        y, w = R[:, 1], w0.copy()
        for _ in range(15 if full else 6):                               # 重新加權：抓錯的幾段不要帶歪
            sw = np.bincount(sid, w)
            dm = lambda z: z - (np.bincount(sid, w * z) / sw)[sid]
            q = np.sqrt(w)
            Ad = np.stack([dm(A[:, j]) for j in range(A.shape[1])], 1)
            inc = nnls(Ad * q[:, None], dm(y) * q)[0]
            e = dm(y) - Ad @ inc
            w = w0 / np.maximum(1, np.abs(e) / tol)                     # Huber：只有一個最低點，不會把整段尾巴當成抓錯丟掉
        each = np.where(np.abs(e) < tol, (e / tol) ** 2 / 2, np.abs(e) / tol - .5)
        loss = np.average(each, weights=w0 * tol ** 2)
        return (inc, e, each) if full else loss

    best = np.array(P0)
    best = minimize(solve, best, method="Nelder-Mead", options=dict(maxiter=200, initial_simplex=np.array([P0] + [[z + (i == j) * (.2 if j != 3 else .1) for j, z in enumerate(P0)] for i in range(4)]), xatol=.005, fatol=1e-5)).x
    for _ in range(3):                                                  # 次方先定好（每顆球的修正還是 1），再輪流：g → 每顆球自己的修正。
        inc = solve(best, True)[0]                                      # 一起調的話兩邊會互相抵銷，次方會亂跑
        for k in np.unique(who):                                        # 固定 g，一顆一顆試；偏離 1 要扣分（發數少就不動）
            f, score = who == k, []
            for z in TK:
                x = np.minimum(R[f, 0] / axis(best)[f] / z, X_ALL)
                y = R[f, 1] + np.interp(x, kn, np.concatenate([[0], np.cumsum(inc)]))
                u = np.unique(sid[f], return_inverse=True)[1]
                y = y - np.array([np.median(y[u == j]) for j in range(u.max() + 1)])[u]
                a = np.abs(y) / tol[f]
                score.append(np.where(a < 1, a * a / 2, a - .5).mean() * (u.max() + 1) + (math.log(z) / TK_SD) ** 2 / 2)
            tk[f] = TK[int(np.argmin(score))]
    inc, e, each = solve(best, True)
    for k in np.unique(who):
        m.d["balls"][k]["tk"] = round(float(tk[who == k][0] * np.exp(best[3] * R[who == k, 5]).mean()), 3)      # iPhone 7 的修正併進球自己的
    kn = kn[kn <= X_TOP + 1e-9]
    h = np.concatenate([[0], np.cumsum(inc)])[:len(kn)]
    k = int(np.searchsorted(kn, .8))
    tail = math.log(h[-1] / h[k]) / math.log(kn[-1] / kn[k])
    g = dict(x=[round(float(z), 3) for z in kn], h=[round(float(z), 5) for z in h], tail_p=round(float(np.clip(tail, 4, 8)), 2))
    return g, dict(T1=T1, VR=VR, gamma=round(float(best[0]), 3), q=round(float(best[1]), 3), r=round(float(best[2]), 3)), dict(
        n=len(R), segments=int(sid.max() + 1), resid=round(float(np.median(np.abs(e))), 4), iphone7=round(float(best[3]), 3))


def fit(shots):
    """一份完整的表（不含分布寬度）。先用冪次 5 的形狀認碰撞，再用學到的 g 重認，來回 3 次。"""
    balls = fit_v0(shots)
    fit_loss(shots, balls)
    kn = np.arange(0, X_TOP + KNOT / 2, KNOT)
    d = dict(balls=balls, g=dict(x=kn.tolist(), h=(kn ** 5).tolist(), tail_p=5.0), v_floor=2.0, v_stop=.65,
             clock=dict(T1=T1, VR=VR, gamma=P0[0], q=P0[1], r=P0[2]), resid={k: [1.0, 1.0] for k in M.DEFAULT_LOSS})
    tail = [x for o in shots for x in o["tail"]]
    d["v_floor"] = round(float(np.median(tail)), 2) if tail else 2.0
    for _ in range(3):
        d["g"], d["clock"], d["fit"] = fit_g(shots, M.Motion(d))
    d["v_stop"] = fit_stop(shots, M.Motion(d))
    return d


def fit_stop(shots, m):
    """停下的門檻：確認停球的發，最後一個區段照 g 走到停下那一張時的速度，取中位數。"""
    out = []
    for o in shots:
        b = m.ball(o["key"])
        if not b or o["stop"] is None or o["gap"] > 40 or not o["runs"]:
            continue
        _, seg = events(o, m, b)
        i = next((i for i in range(len(seg) - 1, -1, -1) if o["runs"][i]["v"] >= 4), None)
        if i is None:
            continue
        T, r = float(m.scale(b, *seg[i][1:])), o["runs"][i]
        out.append(math.log(r["v"]) + float(m.H((r["t0"] + r["t1"]) / 2 / T) - m.H(o["stop"] / T)))
    return round(float(np.clip(math.exp(np.median(out)), .05, 1.9)), 3) if out else .65


# ---------- 評估 ----------
def folds(shots):
    runs = sorted({o["run"] for o in shots}, key=lambda r: hashlib.md5(r.encode()).hexdigest())
    f = {r: i % FOLDS for i, r in enumerate(runs)}
    return np.array([f[o["run"]] for o in shots])


def old_law(v, ev, p=(-.0091, .4676, .0124, .0244)):
    """physics-data 的舊公式（critic 重新擬合的參數），用同一份碰撞，當對照：看進步是 g 還是碰撞認得比較好。"""
    t = d = 0.0
    h = 0
    while v > .6 and t < 700:
        while h < len(ev) and ev[h][0] <= t:
            v *= ev[h][1]
            h += 1
        d += v
        v -= max(0, (t - p[0]) / 100) ** abs(p[1]) * (p[2] * v + p[3])
        t += 1
    return d


def clean(o, b):
    """第一次變慢、變快之前的點：[(第幾張, 速度／出手速度)]。相鄰兩小段差超過 8% 就算有事，從那裡截掉（不看模型）。"""
    out, last = [], b["v0"]
    for r in o["runs"]:
        if not .92 < r["a"] / last < 1.08:
            break
        out.append(((r["t0"] + r["t1"]) / 2, r["v"] / b["v0"]))
        last = r["b"]
    return out


def measured(o, b):
    """直接把量到的速度乘上張數加起來（不用模型）。和「實際路程」還差多少＝量測本身的誤差，模型再準也低不過它。"""
    if not o["runs"]:
        return math.nan
    t, v = [z for r in o["runs"] for z in (r["t0"], r["t1"])], [z for r in o["runs"] for z in (r["a"], r["b"])]
    x = np.arange(0, o["stop"] or 0)
    return float(np.interp(x, t, v, left=b["v0"]).sum())


def predict(o, m):
    b = m.ball(o["key"])
    if b is None:
        return None
    ev, bl = events(o, m, b)[0], events(o, m, b, blind=True)[0]
    nb = [e for e in ev if not e[2]]
    go = lambda z: float(m.reach_by_time(o["key"], [[e[0] for e in z] or [np.inf]], [[e[1] for e in z] or [1.0]])[0])
    return dict(pred=go(ev), blind=go(bl), segs=len(o["runs"]), obs=measured(o, b), noboost=go(nb), nocontact=go([]), old=old_law(b["v0"], ev), hits=sum(round(math.log(e[1]) / math.log(b["loss"])) for e in nb),
                boosts=len(ev) - len(nb), curve=[(t, y, float(m.curve(b, t))) for t, y in clean(o, b)], v0=b["v0"])


def cross(shots):
    """每一發都用「沒看過那一場」的表算。回 (每發結果, 每折的表)。"""
    F, out, tabs = folds(shots), [None] * len(shots), []
    for k in range(FOLDS):
        tr = [o for o, f in zip(shots, F) if f != k]
        d = fit(tr)
        m = M.Motion(d)
        tabs.append(d)
        con = {kd: best_const([o["dist"] for o in tr if o["kind"] == kd and good(o)]) for kd in M.DEFAULT_LOSS}
        for i in np.flatnonzero(F == k):
            o = shots[i]
            p = predict(o, m)
            if p:
                out[i] = dict(p, true=o["dist"], true2=o["dist2"], kind=o["kind"], key=o["key"], run=o["run"], film=o["film"], ok=good(o), gap=o["gap"], fold=k, const=con[o["kind"]])
    return [q for q in out if q], tabs


def good(o):
    return o["stop"] is not None and o["gap"] <= 40


def best_const(x):
    """中位相對誤差最小的常數。"""
    x = np.asarray(x, float)
    c = np.linspace(200, 12000, 591)
    return float(c[np.median(np.abs(c[:, None] / x[None] - 1), axis=1).argmin()]) if len(x) else PATH_U


def boot(runs, *err, seed=0):
    """以場次重抽：每一組誤差的中位數、第一組減其他組的差，都給 95% 區間。"""
    rng, u = np.random.default_rng(seed), sorted(set(runs))
    ix = [np.flatnonzero(np.array(runs) == r) for r in u]
    B = np.array([[np.median(e[j]) for e in err] for j in (np.concatenate([ix[a] for a in rng.integers(0, len(u), len(u))]) for _ in range(BOOT))])
    ci = lambda z: tuple(np.percentile(z, [2.5, 97.5]))
    return [ci(B[:, i]) for i in range(len(err))], [ci(B[:, 0] - B[:, i]) for i in range(1, len(err))]


def quant(res, kind):
    """分布寬度：留出場次的 真實（補上轉角和缺口的路程，才和規劃器算的路線同一種長度）／預測（沒給加速，因為出手前不會知道），
    21 個等距分位數。"""
    x = [q["true2"] / q["noboost"] for q in res if q["ok"] and q["kind"] == kind]
    return [round(float(z), 3) for z in np.quantile(x, np.linspace(0, 1, 21))]


def cover(Q):
    """80% 區間有沒有蓋到，一發一個：寬度只用別折的殘差（給碰撞、不給加速，對補上轉角和缺口之後的路程）。"""
    out = np.zeros(len(Q), bool)
    for k in {q["fold"] for q in Q}:
        o = [z["true2"] / z["noboost"] for z in Q if z["fold"] != k]
        if o:
            lo, hi = np.quantile(o, [.1, .9])
            out |= [q["fold"] == k and q["noboost"] * lo <= q["true2"] <= q["noboost"] * hi for q in Q]
    return out


def report_kind(res, kind):
    Q = [q for q in res if q["ok"] and q["kind"] == kind]
    runs, tr = [q["run"] for q in Q], np.array([q["true"] for q in Q])
    col = lambda k: np.array([q[k] for q in Q])
    rel = lambda p: np.abs(p / tr - 1)
    err = [("模型（給碰撞＋加速，從模型殘差推；過關條件看這個）", rel(col("pred"))), ("模型（碰撞換成不看模型的認法，仍給加速）", rel(col("blind"))), ("模型（不給加速）", rel(col("noboost"))), ("模型（不給碰撞）", rel(col("nocontact"))),
           ("舊衰減公式＋同一份碰撞", rel(col("old"))), ("最佳常數（訓練折）", rel(col("const"))), (f"PATH_U {PATH_U:.0f}", rel(np.full(len(Q), PATH_U))),
           ("PATHS 隨機抽（期望值）", np.abs(np.array(PATHS, float)[None] / tr[:, None] - 1).mean(1))]
    ci, df = boot(runs, *[e for _, e in err])
    print(f"\n【{'貫通' if kind == 'pierce' else '反射'}】{len(Q)} 發、{len(set(runs))} 場；實際路程中位 {np.median(tr):.0f} u")
    for i, (name, e) in enumerate(err):
        d = f"；模型減它 [{df[i - 1][0]:+.2f}, {df[i - 1][1]:+.2f}]" if i else f"；中位差 {np.median(np.abs(col('pred') - tr)):.0f} u、預測／實際中位 {np.median(col('pred') / tr):.2f}"
        print(f"  {name}：中位誤差 {np.median(e):.1%} [{ci[i][0]:.1%}, {ci[i][1]:.1%}]、75% {np.percentile(e, 75):.1%}{d}")
    for name, f in (("沒有加速", col("boosts") == 0), ("有加速", col("boosts") > 0), ("缺口 <= 5 張", col("gap") <= 5), ("缺口 > 5 張", col("gap") > 5),
                    ("碰 0～1 次", col("hits") <= 1), ("碰 2～3 次", (col("hits") > 1) & (col("hits") < 4)), ("碰 4 次以上", col("hits") >= 4)):
        if f.any():
            print(f"    {name}：{f.sum()} 發，中位誤差 {np.median(err[0][1][f]):.1%}、預測／實際 {np.median((col('pred') / tr)[f]):.2f}")
    e2 = np.abs(col("pred") / col("true2") - 1)
    c2 = boot(runs, e2)[0][0]
    print(f"  對照「補上轉角和缺口的路程」（中位 {np.median(col('true2')):.0f} u，不是過關條件）：模型中位誤差 {np.median(e2):.1%} [{c2[0]:.1%}, {c2[1]:.1%}]、"
          f"預測／實際中位 {np.median(col('pred') / col('true2')):.2f}、缺口 <= 5 張的 {np.median(e2[col('gap') <= 5]):.1%}")
    ob = col("obs")
    has = np.isfinite(ob)
    print(f"  量測本身的誤差（量到的速度 × 張數，不用模型）：對弦長加總 {np.median(np.abs(ob / tr - 1)[has]):.1%}、對補上之後的 {np.median(np.abs(ob / col('true2') - 1)[has]):.1%}")
    hit = cover(Q)
    a, b = np.quantile(col("true2") / col("noboost"), [.1, .9])
    print(f"  80% 區間（給實際碰撞、不給加速，對補上之後的路程）＝預測 × {a:.2f}～{b:.2f}；留出覆蓋率 {np.mean(hit):.0%}；"
          + "、".join(f"碰 {lo}～{hi} 次 {hit[f].mean():.0%}（{f.sum()} 發）" for lo, hi in ((0, 1), (2, 3), (4, 7), (8, 99)) for f in [(col("hits") >= lo) & (col("hits") <= hi)] if f.any()))
    print("  如果另外要求「至少要抓到幾小段速度」（只是對照；過關的對象不變，也不挑好看的那個）："
          + "、".join(f"{k} 段 {len(z)} 發、誤差 {np.median([abs(q['pred'] / q['true'] - 1) for q in z]):.1%}、覆蓋 {cover(z).mean():.0%}" for k in range(4) for z in [[q for q in Q if q["segs"] >= k]] if z))
    return dict(n=len(Q), **{k: (float(np.median(err[i][1])), [round(float(z), 3) for z in ci[i]]) for i, k in enumerate(("pred", "blind", "noboost"))})


def curve_ok(band):
    """過關條件 B：每一格都有資料，而且都在門檻內（發數少也照算，這是原本的規則）。"""
    return not band["missing"] and band["max"] is not None and band["max"] <= GATE_CURVE


def report_curve(res):
    """每個速度帶：{"max": 有資料的格子裡最大的差, "shots": 每格幾發, "missing": 沒資料的格, "kinds": 球型, "result": 過／沒過／資料不足}。
    缺格不會把其他格的超標蓋掉。result：有一格超標＝沒過；缺格或有一格不到 3 發＝資料不足（只是說明，不是過關條件）。"""
    out = {}
    print("\n【沒碰敵人的曲線】速度／出手速度（每格 ±15 張；括號＝發數）")
    for name, lo, hi in (("約 78（過關條件）", 74, 82), ("約 62～66", 60, 68), ("約 71", 69, 73), ("約 42～47", 40, 50)):
        row, bad, shots, kinds = [], [], {}, set()
        for c in BINS:
            z = [(y, p, i) for i, q in enumerate(res) if lo <= q["v0"] < hi for t, y, p in q["curve"] if abs(t - c) <= 15]
            shots[str(c)] = len({a[2] for a in z})
            kinds |= {res[a[2]]["kind"] for a in z}
            if not z:
                row.append(f"{c}: 無")
                continue
            y, p = np.median([a[0] for a in z]), np.median([a[1] for a in z])
            bad.append(float(abs(y - p)))
            row.append(f"{c}: {y:.2f}→{p:.2f}（{shots[str(c)]}）")
        top, miss = max(bad) if bad else None, [c for c in BINS if not shots[str(c)]]
        say = "沒過" if bad and top > GATE_CURVE else "資料不足" if miss or min(shots.values()) < 3 else "過"
        out[name] = dict(max=top, shots=shots, missing=miss, kinds=sorted(kinds), result=say)
        print(f"  {name}：" + "、".join(row) + f"；最大差 {'無' if top is None else format(top, '.3f')}；{'＋'.join(KIND[k] for k in sorted(kinds)) or '沒有可用的點'}；{say}")
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--no-pierce", action="store_true")
    ap.add_argument("--json", default="")
    a = ap.parse_args()
    t0 = time.time()
    shots, n = read_shots()
    print(f"資料：{dict(n)}；貫通可評 {sum(good(o) and o['kind'] == 'pierce' for o in shots)}、反射可評 {sum(good(o) and o['kind'] == 'bounce' for o in shots)}")
    res, tabs = cross(shots)
    for k, d in enumerate(tabs):
        print(f"  第 {k + 1} 折：時間軸 {d['clock']}、爬行 {d['v_floor']}、停 {d['v_stop']}、{d['fit']}；loss 不是預設的 {[b for b, v in d['balls'].items() if v['loss'] != M.DEFAULT_LOSS[v['kind']]]}")
    bands = report_curve(res)
    main_band = bands["約 78（過關條件）"]
    b = report_kind(res, "bounce")
    if a.no_pierce:
        return 0
    p = report_kind(res, "pierce")
    miss = sum(good(o) and o["kind"] == "pierce" for o in shots) - p["n"]
    ok, curve = (p["pred"][0] <= GATE_PIERCE, curve_ok(main_band)), main_band["max"]
    scope = f"只有出手約 78 u／張 的{'＋'.join(KIND[k] for k in main_band['kinds'])}球，每格 {min(main_band['shots'].values())}～{max(main_band['shots'].values())} 發；其他速度帶看 curve_bands，不能套用到別的球"
    print(f"\nGate 0：A 貫通路程 {p['pred'][0]:.1%}（門檻 {GATE_PIERCE:.0%}）{'過' if ok[0] else '沒過'}，不看模型的碰撞認法 {p['blind'][0]:.1%}、不給加速 {p['noboost'][0]:.1%}；B 約 78 的曲線最大差 {'無' if curve is None else format(curve, '.3f')}（門檻 {GATE_CURVE}）{'過' if ok[1] else '沒過'}"
          f" → {'通過' if all(ok) else '沒通過'}（{p['n']} 發，另有 {miss} 發的球在訓練折沒有出手速度）；{time.time() - t0:.0f} 秒")
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(res, f, ensure_ascii=False)
    if a.write:
        d = fit(shots)
        d["resid"] = {k: quant(res, k) for k in M.DEFAULT_LOSS}
        d = dict(about="球速模型：ms/battle/motion.py 讀；tools/eval_motion.py --write 產生，不要手改。單位 u／張", data=f"{len(shots)} 發錄影，{min(o['run'] for o in shots)[:8]}～{max(o['run'] for o in shots)[:8]}，iPhone 7／8",
                 gate=dict(passed=all(ok), pierce_rel_median=round(p["pred"][0], 3), pierce_ci=p["pred"][1], curve_max=None if curve is None else round(curve, 3), bounce_rel_median=round(b["pred"][0], 3), pierce_n=p["n"],
                           pierce_note="偏樂觀：碰撞從模型自己的殘差推、加速處對齊觀測值。blind＝碰撞換成不看模型的認法（仍給觀測到的加速）；noboost＝不給加速（出手前不會知道）",
                           pierce_blind=round(p["blind"][0], 3), pierce_blind_ci=p["blind"][1], pierce_noboost=round(p["noboost"][0], 3), pierce_noboost_ci=p["noboost"][1], bounce_blind=round(b["blind"][0], 3),
                           curve_scope=scope, curve_bands={k: dict(v, max=None if v["max"] is None else round(v["max"], 3)) for k, v in bands.items()}),
                 usable=USABLE, **d)
        os.makedirs(os.path.dirname(M.TABLE), exist_ok=True)
        with open(M.TABLE, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1, allow_nan=False)
            f.write("\n")
        print("寫好", os.path.relpath(M.TABLE, HERE))
    return 0 if all(ok) else 1


if __name__ == "__main__":
    sys.exit(main())
