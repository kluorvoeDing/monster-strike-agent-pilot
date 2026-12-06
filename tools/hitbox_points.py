"""hitbox_points.py [輸出.json]：（同時把還有原始錄影的反彈點小圖存到 tools/fixtures/hitbox/）從錄影還原「撞到小怪」的反彈點，換成相對血條的位置，用來學通用的碰撞框（不分關卡）。只讀錄影和出手紀錄。

做法（2026-12-03，使用者要通用判讀碰撞框，不要每關各學）：
- 錄影有重複格（同一位置連續幾格），先去掉；再在球停下的地方截斷（連續 5 格速度 < 120 px/秒），避免停球後追到別的東西的假來回。
- 轉彎前後各 4 格都要是直線（偏差 ≤ STRAIGHT px），中間不能追丟（> 0.05 秒）也不能瞬移（一步超過附近步長中位數 2.5 倍：傳送、轉送牆）。
- 兩條直線的交點＝反彈時的球心；方向變化＝碰撞面的法線。
- 離牆 25 px 內、法線垂直於牆的算牆；否則找出手前畫面上血條最近的小怪（球心離血條 ≤ 220 px）。
輸出每一點：血條位置、體型係數 k（血條長度 / 46）、球心相對血條 (dx, dy)、法線、哪一面（左右上下，看法線）、球的號碼和球型、關卡。
"""
import sys, os, json, math
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); os.chdir(HERE); sys.path[:0] = [".", "tools"]
import shot_log as L, route_planner as RP, bond_devices as B, battle_view as V

STRAIGHT = 4.0
STOP_V, STOP_N = 120.0, 5
STAGES = ("lib_notrap", "roa")
CROP_DIR = os.path.join(HERE, "tools", "fixtures", "hitbox")


def fit(P):
    (x0, y0), (x1, y1) = P[0], P[-1]
    d = math.dist(P[0], P[-1]) or 1
    return (x0, y0), ((x1 - x0) / d, (y1 - y0) / d)


def cross(a, u, b, v):
    den = u[0] * v[1] - u[1] * v[0]
    if abs(den) < 1e-6:
        return None
    t = ((b[0] - a[0]) * v[1] - (b[1] - a[1]) * v[0]) / den
    return (a[0] + t * u[0], a[1] + t * u[1])


def cut_stop(T, tt):
    """球飛起來之後，停下（連續 STOP_N 格速度 < STOP_V）就截斷；出手前還沒動的那幾格不算。"""
    slow, moved = 0, False
    for i in range(1, len(T)):
        dt = max(tt[i] - tt[i - 1], 1e-3)
        fast = math.dist(T[i], T[i - 1]) / dt >= STOP_V
        moved = moved or fast
        slow = 0 if fast else slow + 1
        if moved and slow >= STOP_N:
            return i - STOP_N + 1
    return len(T)


def turns(T, tt):
    """[(反彈點, 進入方向 u, 離開方向 v, 法線 n, 轉角, 第幾格)]"""
    out, i = [], 4
    steps = [math.dist(a, b) for a, b in zip(T, T[1:])]
    while i < len(T) - 5:
        a, b = T[i - 4:i + 1], T[i:i + 5]
        win = steps[i - 4:i + 4]
        med = sorted(win)[len(win) // 2] or 1.0
        if (max(tt[k + 1] - tt[k] for k in range(i - 4, i + 4)) > 0.06 or max(win) > 2.5 * med
                or math.dist(a[0], a[-1]) < 25 or math.dist(b[0], b[-1]) < 25):
            i += 1
            continue
        (pa, u), (pb, v) = fit(a), fit(b)
        dev = max([abs((q[0] - pa[0]) * u[1] - (q[1] - pa[1]) * u[0]) for q in a] +
                  [abs((q[0] - pb[0]) * v[1] - (q[1] - pb[1]) * v[0]) for q in b])
        ang = math.degrees(math.acos(max(-1, min(1, u[0] * v[0] + u[1] * v[1]))))
        if dev > STRAIGHT or ang < 35:
            i += 1
            continue
        p = cross(pa, u, pb, v)
        if not p or math.dist(p, T[i]) > 40:
            i += 1
            continue
        n = (v[0] - u[0], v[1] - u[1])
        nn = math.hypot(*n) or 1
        out.append((p, u, v, (n[0] / nn, n[1] / nn), ang, i))
        i += 5
    return out


def points_of(r, field):
    """一發 → (撞物體的反彈點, 撞牆幾次)。假來回的錄影回 None。每一點帶 fi（錄影第幾張），存圖用。"""
    tf = os.path.join(L.DIR, r["film"])[:-4] + ".track.json"
    raw = json.load(open(tf))["pts"][3:]
    raw = raw[:1] + [b for a, b in zip(raw, raw[1:]) if math.dist(a[2:4], b[2:4]) > 0.5]   # 錄影有重複格：同一位置只留第一格
    T, tt = [(p[2], p[3]) for p in raw], [p[1] for p in raw]
    n = cut_stop(T, tt)
    T, tt = T[:n], tt[:n]
    asp = r["aspect"]
    x0, x1, y0, y1 = RP.bounds(asp, field)
    sx, sy = 750.0, 750.0 / asp          # 正規化座標 → 錄影像素（錄影是 750 寬）
    pts, wall = [], 0
    for p, u, v, nrm, ang, i in turns(T, tt):
        dw = {"左": p[0] - x0, "右": x1 - p[0], "上": p[1] - y0, "下": y1 - p[1]}
        side = min(dw, key=dw.get)
        if dw[side] < 25 and abs(nrm[0] if side in "左右" else nrm[1]) > 0.8:
            wall += 1
            continue
        q = {"what": "other", "run": r["run"], "stage": r["stage"], "dev": r["dev"], "me": r["me"], "aim": r.get("kind"),
             "p": [round(p[0], 1), round(p[1], 1)], "n": [round(nrm[0], 3), round(nrm[1], 3)], "ang": round(ang),
             "t": round(tt[i], 3), "fi": raw[i][0], "film": r["film"], "before": r.get("before_jpg"),
             "face": ("左" if nrm[0] < 0 else "右") if abs(nrm[0]) >= abs(nrm[1]) else ("上" if nrm[1] < 0 else "下")}
        # 2026-12-05：只配給「面對得上」的小怪（撞左面＝球在血條左邊…），再取最近的。只取最近的血條時，
        # 撞左面的點常被配到左邊那隻，量出來的半寬從 -211 到 +75；改了以後落在 1～97（中位數 49／血條單位）
        foes = []
        for e in r.get("enemies") or []:
            if "bar_x" not in e:
                continue
            k = max(1.0, e["r"] * 750 / V.BODY_R) if e.get("r") else 1.0
            dx, dy = p[0] - e["bar_x"] * sx, p[1] - e["bar_y"] * sy
            f = q["face"]
            if not ((f == "左" and dx < -RP.BALL_R / 2) or (f == "右" and dx > RP.BALL_R / 2)
                    or (f == "上" and dy < -60 * k) or (f == "下" and dy > -60 * k)):
                continue
            if (f in "左右" and not -220 * k < dy < 60 * k) or (f in "上下" and abs(dx) > 120 * k):
                continue
            d = math.hypot(dx, dy + V.BODY_DY * k)
            if d <= 260 * k:
                foes.append((d, e))
        if foes:
            d, e = min(foes, key=lambda f: f[0])
            k = max(1.0, e["r"] * 750 / V.BODY_R) if e.get("r") else 1.0
            q.update(what="foe", k=round(k, 3), bar=[round(e["bar_x"] * sx, 1), round(e["bar_y"] * sy, 1)],
                     dx=round(p[0] - e["bar_x"] * sx, 1), dy=round(p[1] - e["bar_y"] * sy, 1), hp=e.get("hp"))
        pts.append(q)
    # 假來回：同一發在同一高度（±12 px）有 3 次以上、不在牆邊的水平 180° 折返，物理上不可能（中間沒有東西），是追蹤跑到別的球上
    flat = [q for q in pts if q["what"] == "other" and q["ang"] >= 170 and abs(q["n"][0]) > 0.95]
    if any(sum(abs(q["p"][1] - f["p"][1]) <= 12 for q in flat) >= 3 for f in flat):
        return None, wall
    return pts, wall


def save_crops(r, pts, out=CROP_DIR):
    """原始錄影會被 shot_log.prune 刪掉：把每個反彈點那一刻（和 10 張之前、球還沒蓋住時）的 300×300 小圖存到 fixtures，旁邊放 json。
    回傳存了幾張。原始錄影已經不在就回 0。"""
    import film_frames as FF
    from PIL import Image
    src = os.path.join(L.DIR, r["film"])
    if not pts or not os.path.exists(src):
        return 0
    ts, fr, k = FF.load(src)
    if not k:
        return 0
    os.makedirs(out, exist_ok=True)
    stem = os.path.basename(src)[:-4]
    n = 0
    for q in pts:
        x, y = q["p"]
        for tag, fi in (("hit", q["fi"]), ("pre", max(0, q["fi"] - 10))):
            if fi >= k:
                continue
            a = fr(fi)
            im = Image.fromarray(a).resize((750, round(750 * a.shape[0] / a.shape[1])))
            im.crop((round(x) - 150, round(y) - 150, round(x) + 150, round(y) + 150)).save(os.path.join(out, f"{stem}_{q['fi']}_{tag}.png"))
        json.dump(q, open(os.path.join(out, f"{stem}_{q['fi']}.json"), "w"), ensure_ascii=False)
        n += 1
    return n


def collect(dev="iphone7", stages=STAGES, crops=False):
    rows = [L.fixed(r) for r in L.read_jsonl(os.path.join(L.DIR, L.FILE))[0]]
    field = B.PROFILES[dev]["field"]
    pts, stat = [], {"shots": 0, "wall": 0, "bad_film": 0, "crops": 0}
    for r in rows:
        if not (r.get("dev") == dev and r.get("stage") in stages and r.get("film") and r.get("enemies") is not None):
            continue
        if not os.path.exists(os.path.join(L.DIR, r["film"])[:-4] + ".track.json"):
            continue
        stat["shots"] += 1
        got, wall = points_of(r, field)
        stat["wall"] += wall
        if got is None:
            stat["bad_film"] += 1
            continue
        pts += got
        if crops:
            stat["crops"] += save_crops(r, got)
    stat["foe"], stat["other"] = sum(q["what"] == "foe" for q in pts), sum(q["what"] == "other" for q in pts)
    return pts, stat


if __name__ == "__main__":
    pts, stat = collect(crops=True)
    print(stat)
    if len(sys.argv) > 1:
        json.dump(pts, open(sys.argv[1], "w"), ensure_ascii=False, indent=0)
    for p in pts[:5]:
        print(p)
