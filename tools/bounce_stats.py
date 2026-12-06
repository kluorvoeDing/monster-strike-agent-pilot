"""
讀 track_film.py 追出的路線，切成直線段，量每次轉彎：在哪裡、入射角、反射角、速度。只讀檔，不碰手機。

  python3 tools/bounce_stats.py            每一段、每一個轉彎，和撞四面牆的統計

全部看真正的拍照時間，不看影格編號（film_frames）。每秒 60 張時，移動不到 MIN_MOVE 又不到 1/30 秒的點先拿掉（thin）：
球慢的時候一張只動幾 px，追蹤誤差就會變成假的轉彎；球快的時候 60 張都會留下來。
直線段：連續看得到（中間最多缺 1 張）、每張都有移動、點到直線最多差 RES px，至少 3 個點、SPAN 秒、LONG px。
轉彎：前後兩段中間的空檔 ≤ GAP 張（每秒 30 張），用兩條線的交點當碰撞位置（不是直接用看到的點）。單位：寬 750 的像素、度。
"""
import glob
import json
import math
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tools"))
import film_frames as FF  # noqa: E402
import route_planner as P  # noqa: E402
import shot_log as L  # noqa: E402

RES, GAP, MIN_MOVE = 5.0, 4, 10.0
SPAN, LONG = 0.030, 24.0            # 一段直線至少這麼久、這麼長
SLOW = 280.0                        # 比這慢（u/s）就當成看不清楚：一張只動幾 px，分不出是轉彎還是追蹤誤差
BOX = P.bounds(750 / 1334)


def fit(pts):
    a = np.array([(p[2], p[3]) for p in pts], float)
    c = a.mean(0)
    d = np.linalg.svd(a - c)[2][0]
    if (a[-1] - a[0]) @ d < 0:
        d = -d
    res = np.abs((a - c) @ np.array([-d[1], d[0]])).max()
    return c, d, float(res)


def thin(pts):
    """每秒 60 張：離上一個留下的點不到 MIN_MOVE、又不到 1/30 秒的拿掉。每秒 30 張的不會變。"""
    out = []
    for p in pts:
        if not out or p[1] - out[-1][1] >= FF.FR - FF.EPS or math.hypot(p[2] - out[-1][2], p[3] - out[-1][3]) >= MIN_MOVE:
            out.append(p)
    return out


def solid(s):
    return len(s) >= 3 and s[-1][1] - s[0][1] >= SPAN and math.hypot(s[-1][2] - s[0][2], s[-1][3] - s[0][3]) >= LONG


def segments(pts):
    """pts：[[張, 秒, x, y, 相似度]]"""
    out, cur = [], []
    for p in thin(pts):
        if cur:
            q = cur[-1]
            mv = math.hypot(p[2] - q[2], p[3] - q[3])
            ok = not FF.far(q, p, 2) and mv >= max(MIN_MOVE, SLOW * (p[1] - q[1]))
            if ok and len(cur) >= 2:
                c, d, res = fit(cur + [p])
                v = np.array([p[2] - q[2], p[3] - q[3]]) @ d
                ok = res <= RES and v > 0.9 * mv
            if not ok:
                if solid(cur):
                    out.append(cur)
                # 轉彎那一點也可能是下一段的第一點
                cur = [q] if not FF.far(q, p, 2) and mv >= MIN_MOVE else []
        cur.append(p)
    if solid(cur):
        out.append(cur)
    return out


def trim(s, last, off=2.5):
    """轉彎旁邊那一點可能已經彈開了（2026-12-01：172055_003 第 88 張）：拿掉它再配直線，它離線太遠就不用。"""
    while len(s) > 3:
        rest, p = (s[:-1], s[-1]) if last else (s[1:], s[0])
        c, d, _ = fit(rest)
        if abs((p[2] - c[0]) * -d[1] + (p[3] - c[1]) * d[0]) <= off:
            break
        s = rest
    return s


def cross(s1, s2):
    """兩條線的交點：(位置, 進來的方向, 出去的方向, 兩個方向夾角的 sin)；快要平行（|sin| < 0.05）時位置是 None。"""
    (c1, d1, _), (c2, d2, _) = fit(s1), fit(s2)
    den = float(d1[0] * d2[1] - d1[1] * d2[0])
    t = ((c2[0] - c1[0]) * d2[1] - (c2[1] - c1[1]) * d2[0]) / den if abs(den) >= 0.05 else None
    return None if t is None else c1 + t * d1, d1, d2, den


def turns(segs, missed=None):
    """missed（清單）：量不到的也放進去，不會直接消失：{"f", "a", "b", "d1", "d2", "why"}（a、b＝前一段最後、後一段最前的點）。
    raw＝沒有 trim 的位置和方向；shaky＝兩條線快要平行時，線差 1 px，交點會差幾 px。"""
    res = []
    for o1, o2 in zip(segs, segs[1:]):
        s1, s2 = trim(o1, True), trim(o2, False)
        at, d1, d2, den = cross(s1, s2)
        why = ""
        if FF.far(o1[-1], o2[0], GAP):
            why = f"中間 {o2[0][1] - o1[-1][1]:.2f} 秒看不清楚"
        elif at is None:
            why = "正面彈回，交點算不準" if d1 @ d2 < 0 else "方向幾乎沒變"
        if why:
            if missed is not None:
                missed.append({"f": (o1[-1][0], o2[0][0]), "a": tuple(o1[-1][2:4]), "b": tuple(o2[0][2:4]), "d1": d1, "d2": d2, "why": why})
            continue
        raw = cross(o1, o2)
        res.append({"at": at, "d1": d1, "d2": d2, "f": (s1[-1][0], s2[0][0]), "n": (len(s1), len(s2)), "shaky": 1 / abs(den),
                    "cut": (len(o1) - len(s1), len(o2) - len(s2)), "raw": {"at": raw[0], "d1": raw[1], "d2": raw[2]}})
    return res


def deg(d):
    return math.degrees(math.atan2(-d[1], d[0])) % 360


def speed(s):
    return math.hypot(s[-1][2] - s[0][2], s[-1][3] - s[0][3]) / (s[-1][1] - s[0][1])


def wall(at, tol=14):
    x, y = at
    for name, v, e in (("左", x, BOX[0]), ("右", x, BOX[1]), ("上", y, BOX[2]), ("下", y, BOX[3])):
        if abs(v - e) <= tol:
            return name
    return ""


def main():
    rows = [r for r in (L.fixed(json.loads(x)) for x in open(os.path.join(L.DIR, L.FILE), encoding="utf-8")) if r.get("film")]
    errs, errs0, pos = [], [], {}
    print("牆（程式目前的值）：左 %.0f 右 %.0f 上 %.0f 下 %.0f" % BOX)
    for q, r in enumerate(rows):
        fn = os.path.join(L.DIR, r["film"])[:-4] + ".track.json"
        if not os.path.exists(fn):
            continue
        track = FF.read(fn)
        if (track.get("quality") or {}).get("bad"):
            print(f"#{q} 錄影時間有問題，不量：{track['quality']['bad']}")
            continue
        segs = segments(track["pts"])
        ts = turns(segs)
        first = segs[0] if segs else None
        print(f"#{q} {r['dev']} {r['n']} 球{r['me']} B{r.get('battle')}：拉弓 {r['deg']:.1f}°，直線 {len(segs)} 段"
              + (f"，第一段 {deg(fit(first)[1]):.1f}°（第 {first[0][0]}～{first[-1][0]} 張），速度 {'、'.join(f'{speed(s):.0f}' for s in segs[:6])} u/s" if first else ""))
        for t in ts:
            w = wall(t["at"])
            d1, d2 = t["d1"], t["d2"]
            if w:
                m = np.array([-d1[0], d1[1]]) if w in "左右" else np.array([d1[0], -d1[1]])
                e = (deg(d2) - deg(m) + 180) % 360 - 180
                errs.append(e)
                r0 = t["raw"]
                m0 = np.array([-r0["d1"][0], r0["d1"][1]]) if w in "左右" else np.array([r0["d1"][0], -r0["d1"][1]])
                errs0.append((deg(r0["d2"]) - deg(m0) + 180) % 360 - 180)
                pos.setdefault(w, []).append(float(t["at"][0] if w in "左右" else t["at"][1]))
                extra = f"，鏡射應該是 {deg(m):.1f}°，差 {e:+.1f}°"
            else:
                extra = f"，轉了 {(deg(d2) - deg(d1) + 180) % 360 - 180:+.0f}°"
            print(f"    第 {t['f'][0]}～{t['f'][1]} 張 ({t['at'][0]:.0f},{t['at'][1]:.0f}) {w + '牆' if w else '不是牆'} {deg(d1):.1f}°→{deg(d2):.1f}°{extra}（點數 {t['n']}）")
    if errs:
        for zh, v in (("沒有拿掉轉彎旁邊的點", errs0), ("拿掉離線的點", errs)):
            a = np.abs(v)
            print(f"撞牆 {len(a)} 次（{zh}）：反射角和鏡射差 中位數 {np.median(a):.2f}°、平均 {a.mean():.2f}°、最大 {a.max():.1f}°、{(a <= 2).sum()} 次在 2° 內")
        for w, v in pos.items():
            print(f"  {w}牆 {len(v)} 次：位置中位數 {np.median(v):.1f}（{min(v):.0f}～{max(v):.0f}）")


if __name__ == "__main__":
    main()
