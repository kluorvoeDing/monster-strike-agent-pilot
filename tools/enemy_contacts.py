"""
列出反射型的球在飛行中撞到東西的資料，拿來檢查、調整敵人的碰撞範圍。只讀檔，不碰手機。

  python3 tools/enemy_contacts.py [--run 開頭,開頭]      只看這幾場（run 的開頭）

量得到的：碰撞位置（前後兩條直線的交點）、碰撞面的方向、撞到前一張敵人真正在哪裡（會上下晃、被打會移動約 25 px），
再和引擎的碰撞範圍比：「位置差」＝球心離碰撞範圍多遠（正的＝還沒碰到就彈開，負的＝框太大），「方向差」＝碰撞面差幾度。
標記（有標記的另外統計，不能拿來定框）：
  位置 ±n   兩條線快要平行，交點不準
  方向不合  碰撞面差超過 30°：可能是模型錯，也可能撞到別的東西，一定要看影片
  兩個都近  第二近的東西只差不到 15 px
  看不清楚  小怪的血條看不清楚，可能已經被打倒；BOSS 用的是出手前的位置
離每個東西都超過 FAR：不明。
量不到的也全部印出來：中間看不清楚的、正面彈回的、在牆邊但角度不像撞牆的、在洞旁邊的。
線段太短（不到 3 個點）、出手 6 秒以後的不在這份資料裡，所以最後會印「看得清楚的秒數」。
"""
import json
import math
import os
import sys

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tools"))
import battle_view as V  # noqa: E402
import bounce_stats as B  # noqa: E402
import compare_film as C  # noqa: E402
import film_frames as FF  # noqa: E402
import route_planner as R  # noqa: E402
import shot_log as L  # noqa: E402
import terrain as T  # noqa: E402

FAR = 40.0            # 球心離碰撞範圍超過這麼多：不能說撞到它
SWIRL = 75.0          # 沒有反傳送的球，離洞中心這麼近是在繞圈
TURN = 8.0
SHAKY = 2.5           # 兩條線差 1 px，交點差超過這麼多：位置不準
LAST = 190            # 每秒 30 張時的第幾張：之後可能是換關或敵人行動


def frame(f, i):
    return np.asarray(Image.fromarray(f(i)).resize((750, 1334), Image.BILINEAR)).astype("float32")


def moved(a0, a1, e):
    """小怪的血條（連屬性圖示）從 a0 到 a1 移動多少；看不清楚回 None。"""
    x, y = round(e["bar_x"] * 750), round(e["bar_y"] * 1334)
    x0, x1, y0, y1 = max(0, x - 70), min(750, x + 35), y - 24, y + 18
    t = a0[y0:y1, x0:x1]
    u0, v0 = max(0, x0 - 40), y0 - 40
    s = T._match(a1[v0:y1 + 40, u0:min(750, x1 + 40)], t, np.ones(t.shape[:2], "float32"))
    j, i = np.unravel_index(int(s.argmax()), s.shape)
    return (int(i) + u0 - x0, int(j) + v0 - y0) if s[j, i] >= 0.6 else None


def normal(at, b):
    """引擎算的碰撞面方向（度）和球心離碰撞範圍多遠。"""
    d, h = np.array([at[0] - b[0], at[1] - b[1]]), np.array(b[2:])
    n = d - np.clip(d, -h, h)
    if not n.any():                            # 球心在框裡：算最近的一邊
        k = int((np.abs(d) - h).argmax())
        n = np.eye(2)[k] * (np.sign(d[k]) or 1)
    return B.deg(n), float(R._gap(d, h))


def wall_miss(t, w):
    d1, d2 = t["d1"], t["d2"]
    m = np.array([-d1[0], d1[1]]) if w in "左右" else np.array([d1[0], -d1[1]])
    return abs((B.deg(d2) - B.deg(m) + 180) % 360 - 180)


def contacts(q, r):
    """回 (量得到的碰撞, 量不到的, (看得清楚的秒數, 全部秒數)；時間有問題就是說明文字)；不是反射型、沒有路線就回 None。"""
    raw = os.path.join(L.DIR, r["film"])
    fn = raw[:-4] + ".track.json"
    kind, skills = C.ball_of(r, C.run_accounts()) or ("", ())
    if kind != "bounce" or not os.path.exists(fn):
        return None
    track = FF.read(fn)
    if (track.get("quality") or {}).get("bad"):
        return [], [], track["quality"]["bad"]
    pts = FF.between(track, 5, LAST)
    img = V.load(os.path.join(L.DIR, r["before_jpg"]), (0, 0, 1, 1))
    land = T.complete(T.find(img), r["stage"])
    holes = [] if "warp" in skills else [(h["x"], h["y"]) for h in land["holes"]]
    segs, missed, out = B.segments(pts), [], []
    film = FF.load(raw) if os.path.exists(raw) else None
    a0 = frame(film[1], 0) if film else None
    for t in B.turns(segs, missed):
        x, y = map(float, t["at"])
        odd = {"f": t["f"], "a": (x, y), "b": (x, y), "d1": t["d1"], "d2": t["d2"]}
        w = B.wall(t["at"])
        if w:
            if wall_miss(t, w) > 5:
                missed.append(dict(odd, why=f"在{w}牆旁邊，但角度不像撞牆"))
            continue
        if not (0 < x < 750 and 120 < y < 1000):
            missed.append(dict(odd, why="交點在場外，前後不是同一次碰撞"))
            continue
        if any(math.dist((x, y), h) < SWIRL for h in holes):
            missed.append(dict(odd, why="在洞旁邊（沒有反傳送，可能在繞圈）"))
            continue
        if abs((B.deg(t["d2"]) - B.deg(t["d1"]) + 180) % 360 - 180) < TURN:
            missed.append(dict(odd, why=f"轉不到 {TURN:.0f}°，可能是追蹤誤差"))
            continue
        row = {"q": q, "f": t["f"], "at": (round(x), round(y)), "n": t["n"], "cut": t["cut"], "face": B.deg(t["d2"] - t["d1"]), "what": "不明",
               "turn": (B.deg(t["d1"]), B.deg(t["d2"])), "raw_at": t["raw"]["at"], "marks": []}
        if t["shaky"] > SHAKY:
            row["marks"].append(f"位置 ±{2 * t['shaky']:.0f}")
        # 撞到前最後一張。前後兩段共用同一張＝那一張已經撞到、敵人已經被打動了，要再往前一張
        a1 = frame(film[1], min(t["f"][0] - (t["f"][0] >= t["f"][1]), film[2] - 1)) if film else None
        things = [("方塊", (b["x"], b["y"], T.BLOCK_H, T.BLOCK_H), None, "") for b in ([] if "block" in skills else land["blocks"])]
        for e in r["enemies"]:
            if not e.get("boss"):
                mv = moved(a0, a1, e) if film else None
                b = R.box_of(e, C.A)
                dx, dy = mv or (0, 0)
                things.append(("小怪", (b[0] + dx, b[1] + dy, *b[2:]), mv, "" if mv else "看不清楚"))
        now = V.find_boss(a1, r["stage"]) if film else None
        boss = now or V.find_boss(img, r["stage"])
        if boss:
            b = R.box_of(dict(boss, boss=True), C.A)
            base = boss.get("base") or [boss["x"], boss["y"]]
            dx, dy = (boss["x"] - base[0]) * 750, (boss["y"] - base[1]) * 1334
            things.append(("BOSS", (b[0] + dx, b[1] + dy, *b[2:]), (round(dx), round(dy)) if now else None, "" if now else "看不清楚"))
        rank = sorted(((abs(normal((x, y), b)[1]), nm, b, mv, mk) for nm, b, mv, mk in things), key=lambda v: v[0])
        if rank and rank[0][0] <= FAR:
            _, nm, b, mv, mk = rank[0]
            ang, gap = normal((x, y), b)
            row.update(what=nm, gap=gap, off=(round(x - b[0]), round(y - b[1])), moved=mv, err=(row["face"] - ang + 180) % 360 - 180)
            row["marks"] += ([mk] if mk else []) + (["方向不合"] if abs(row["err"]) > 30 else [])
            if len(rank) > 1 and rank[1][0] - rank[0][0] < 15:
                row["marks"].append(f"兩個都近（{rank[1][1]}）")
        out.append(row)
    return out, missed, (sum(s[-1][1] - s[0][1] for s in segs), (LAST - 5) * FF.FR)


def main():
    args, only = sys.argv[1:], None
    if "--run" in args:
        only = tuple(args[args.index("--run") + 1].split(","))
    rows = [r for r in (L.fixed(json.loads(x)) for x in open(os.path.join(L.DIR, L.FILE), encoding="utf-8")) if r.get("film")]
    every, lost = [], 0
    for q, r in enumerate(rows):
        res = contacts(q, r) if not only or r["run"].startswith(only) else None
        if res is None:
            continue
        got, missed, seen = res
        if isinstance(seen, str):
            print(f"\n#{q} 錄影時間有問題，不量：{seen}")
            continue
        seen, total = seen
        print(f"\n#{q} {r['dev']} {r['run'][-6:]}-{r['n']} 球{r['me']}：看得清楚的直線有 {seen:.2f}/{total:.2f} 秒"
              + ("" if os.path.exists(os.path.join(L.DIR, r["film"])) else "；原始錄影已經刪掉，敵人位置用出手前的"))
        for c in got:
            print(f"  第 {c['f'][0]}～{c['f'][1]} 張 {c['at']} {c['turn'][0]:.0f}°→{c['turn'][1]:.0f}°，面向 {c['face']:.0f}° {c['what']}"
                  + (f"：離框中心 {c['off']}，位置差 {c['gap']:+.0f}，方向差 {c['err']:+.0f}°" + (f"，撞到前移動 {c['moved']}" if c["moved"] else "")
                     if c["what"] != "不明" else "") + f"（點數 {c['n']}"
                  + (f"，拿掉 {c['cut']} 點，不拿掉時在 " + (f"({c['raw_at'][0]:.0f},{c['raw_at'][1]:.0f})" if c["raw_at"] is not None else "算不出來的地方") if any(c["cut"]) else "")
                  + "）" + (f" ⚠️{'、'.join(c['marks'])}" if c["marks"] else ""))
        for m in missed:
            print(f"  〔沒有量〕第 {m['f'][0]}～{m['f'][1]} 張 ({m['a'][0]:.0f},{m['a'][1]:.0f})→({m['b'][0]:.0f},{m['b'][1]:.0f}) "
                  f"{B.deg(m['d1']):.0f}°→{B.deg(m['d2']):.0f}°：{m['why']}")
        every += got
        lost += len(missed)
    print(f"\n量得到 {len(every)} 次（不明 {sum(c['what'] == '不明' for c in every)} 次）；沒有量的 {lost} 處")
    for nm in ("BOSS", "小怪", "方塊"):
        for zh, v in (("全部", [c for c in every if c["what"] == nm]), ("沒有標記", [c for c in every if c["what"] == nm and not c["marks"]])):
            if v:
                g, e = np.abs([c["gap"] for c in v]), np.abs([c["err"] for c in v])
                print(f"{nm}（{zh}）{len(v)} 次：位置差 中位數 {np.median(g):.0f} px、最大 {g.max():.0f}；方向差 中位數 {np.median(e):.0f}°、最大 {e.max():.0f}°、{int((e <= 5).sum())} 次在 5° 內")


if __name__ == "__main__":
    main()
