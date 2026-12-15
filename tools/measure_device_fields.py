"""
量主手機（main16pm）、iPad 的球心可到範圍 field（x0, x1, y0, y1，遊戲座標 0～1）。只讀硬碟上的截圖，不碰手機。

  python3 tools/measure_device_fields.py [--dev ipad|main16pm] [--limit N] [--check]

依據：iPhone 8 的 field 是用錄影反彈點量的（devices.PROFILES["iphone8"]["field"]）。戰場左右、上方沒有畫出來的牆線，
不能直接在截圖上找牆，所以把 iPhone 8 的 field 平移過去：
1. 配準：刷羈絆四人房三台同時在同一場（.debug_captures/bond/{iphone8,ipad,main16pm}/，檔名時間差 ≤1 秒）。
   三台都先用 battle_view.load 縮成寬 750，拿戰場背景（高通濾波後）和同時間的 iPhone 8 比，
   掃垂直位移 dy、水平位移 dx、縮放 s，取相關係數最高的一組（再用拋物線補到小數）。
   只用兩張都認得出隊伍列圓牌（turn.badge_states ≥3 張）的戰鬥畫面，而且最佳峰要明顯贏第二個峰。
2. 換算：dx＝0、s＝1 時，x0、x1 照用；y0＝(iPhone 8 的 y0×1334＋dy)／H，H＝750／aspect（遊戲畫面高，單位 u＝寬 750 的像素）。
3. 交叉驗證（都不拿來算 field）：
   - 血條面板黃線的 y 和 turn.BADGE_Y 的差，要和 dy 一致；
   - 開場四顆球號的 x 要等於 ball_tracker.OPEN_X，y（換成 u）要等於 iPhone 8 開場的 y＋dy；
   - 所有戰鬥畫面上找到的球心（find_labels，y 換回 u 再加 iPhone 8 的 39 u）不能跑出新的 field；
   - turn.badge_states 在 BADGE_Y 上下 ±4 px 掃，相似度最高要落在 BADGE_Y。
--check：算出的 field 和 devices.PROFILES 差超過 0.002 就回傳 1。
"""
import datetime
import glob
import os
import re
import statistics
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

from ms.battle import tracker as T  # noqa: E402
from ms.battle import turn as TV  # noqa: E402
from ms.battle import view as V  # noqa: E402
from ms.core.devices import PROFILES  # noqa: E402

REF = "iphone8"
BOND = os.path.join(HERE, ".debug_captures", "bond")
W = 750
REF_H = W / PROFILES[REF]["aspect"]              # 1334
MAX_DT = 1.0                                    # 兩台截圖時間差（秒）
ROWS = (220, 900)                               # iPhone 8 拿來比的戰場範圍（u；避開狀態列和血條面板）
COLS = (20, 730)
NCC_MIN, NCC_GAP = 0.35, 0.15                   # 最佳峰至少多少、要贏第二個峰（離 20 u 以外）多少
SCALES = (0.98, 0.99, 0.995, 1.0, 1.005, 1.01, 1.02)
LABEL_U = 39.0                                  # 球心在球號下方多少 u（battle_view.LABEL_DY＝0.030 是 iPhone 8 高度比例：0.030×1334≈40；
                                                # 實測 38～40，取 39；其他台高度不同，不能直接用 0.030）
TOL = 0.002


FIX = os.path.join(HERE, "tools", "fixtures")
# 三台同一時間在同一場的截圖：(資料夾樣式（{dev} 換成裝置）, 時間怎麼讀)
SOURCES = (
    (os.path.join(BOND, "{dev}"), "name"),                                    # 12/03 起刷羈絆四人房（檔名 MMDD-HHMMSS_*）
    (os.path.join(FIX, "bond", "20261104-224806", "{dev}"), "json"),          # 11/04 刷羈絆示範（NNN.json 的 "t"）
    (os.path.join(FIX, "training", "demo", "{dev}"), "hhmmss"),               # 訓練冒險示範（檔名 HHMMSS.png，只有 iPad／iPhone 8）
)


def stamp(p, how):
    """截圖時間（秒）。讀不到回 None。"""
    b = os.path.basename(p)
    if how == "name":
        m = re.search(r"(\d{4})-(\d{6})_(battle4p|unknown|noaim)", b)
        return datetime.datetime.strptime("2026" + m.group(1) + m.group(2), "%Y%m%d%H%M%S").timestamp() if m else None
    if how == "hhmmss":
        m = re.fullmatch(r"(\d{2})(\d{2})(\d{2})\.png", b)
        return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3)) if m else None
    j = p[:-4] + ".json"
    if not re.fullmatch(r"\d{3}\.png", b) or not os.path.exists(j):
        return None
    import json
    t = json.load(open(j)).get("t") or ""
    m = re.fullmatch(r"(\d{2}):(\d{2}):(\d{2})", t)
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3)) if m else None


def frames(dev, src):
    """(時間, 檔名)，照時間排。"""
    d, how = src
    out = []
    files = glob.glob(os.path.join(d.format(dev=dev), "*.png"))
    if how == "name":   # bond 超過幾小時的會被轉成同名 .jpg（ms/core/capture_retention）；同名兩種都在只取 png
        pngs = {p[:-4] for p in files}
        files += [p for p in glob.glob(os.path.join(d.format(dev=dev), "*.jpg")) if p[:-4] not in pngs]
    for p in sorted(files):
        t = stamp(p, how)
        if t is not None:
            out.append((t, p))
    return sorted(out)


def all_frames(dev):
    return [p for src in SOURCES for _t, p in frames(dev, src)]


def battle(a, dev):
    """隊伍列圓牌認得出幾張（戰鬥畫面才有）。"""
    return sum(s != "?" for s, _ in TV.badge_states(a, dev))


def _hp(g):
    from scipy.ndimage import uniform_filter
    return g - uniform_filter(g, 9)


def _z(x):
    return (x - x.mean()) / (x.std() + 1e-6)


def register(ref, img, dys, dxs=(0,), scales=(1.0,)):
    """ref（iPhone 8，寬 750 灰階）的 ROWS×COLS 在 img 裡的位置：[(相關係數, s, dx, dy)]，高到低。
    img 先縮放 s 倍（以中心為準），dy、dx 是 iPhone 8 的 u 座標要加多少才是 img 的 u 座標。"""
    r = _z(_hp(ref)[ROWS[0]:ROWS[1], COLS[0]:COLS[1]])
    out = []
    for s in scales:
        im = img if s == 1.0 else np.asarray(Image.fromarray(img).resize((round(W * s), round(img.shape[0] * s)), Image.BILINEAR),
                                                dtype=np.float32)
        h = _hp(im)
        off = (im.shape[1] - W) // 2
        for dx in dxs:
            for dy in dys:
                # 以比對範圍的中心為準縮放：iPhone 8 的中心列 c 在 img 是 c＋dy，縮放後是 (c＋dy)×s
                y0 = int(round((sum(ROWS) / 2 + dy) * s - r.shape[0] / 2))
                x0 = COLS[0] + dx + off
                if y0 < 0 or y0 + r.shape[0] > h.shape[0] or x0 < 0 or x0 + r.shape[1] > h.shape[1]:
                    continue
                out.append((float((r * _z(h[y0:y0 + r.shape[0], x0:x0 + r.shape[1]])).mean()), s, dx, dy))
    return sorted(out, reverse=True)


def gray(a):
    return a.astype(np.float32).mean(2)


def sub_dy(ref, img, dy):
    """dy 附近三點拋物線補到小數。"""
    c = {d: register(ref, img, (d,))[0][0] for d in (dy - 1, dy, dy + 1)}
    den = c[dy - 1] - 2 * c[dy] + c[dy + 1]
    return dy + (0.5 * (c[dy - 1] - c[dy + 1]) / den if den < 0 else 0.0)


def panel_line(a):
    """血條面板上緣：黑邊下面變亮的那一列（每列取 x 100～650 的中位亮度，往下一列亮度增加最多的地方）。
    只在 turn.BADGE_Y 上面 70～110 px 找（面板黃線在圓牌上面 87～89 px），畫面整個變暗也找得到。回傳 y（u）。"""
    g = np.median(a[:, 100:650].astype(np.float32).mean(2), axis=1)
    return g


def badge_peak(a, dev):
    """BADGE_Y 上下 ±4 px 掃，四張卡在原位的圓牌相似度（平均）最高的位移。"""
    t, w = TV._template()
    best = []
    for sh in range(-4, 5):
        vals = []
        for x in TV.BADGE_X:
            y = TV.BADGE_Y[dev] + sh
            p = a[y - TV.R:y + TV.R + 1, x - TV.R:x + TV.R + 1]
            if p.shape[:2] == t.shape[:2]:
                vals.append(TV._ncc(p.astype("float32"), t, w))
        best.append((float(np.mean(vals)) if vals else -1.0, sh))
    return max(best)


def stats(xs):
    if not xs:
        return dict(n=0)
    med = statistics.median(xs)
    return dict(n=len(xs), median=round(med, 3), std=round(statistics.pstdev(xs), 3), maxdev=round(max(abs(x - med) for x in xs), 3))


def edge_row(g, y_badge):
    y0, y1 = y_badge - 110, y_badge - 70
    d = np.diff(g[y0:y1 + 1])
    return y0 + int(np.argmax(d)) + 1


def measure(dev, limit=10 ** 9, log=print):
    """每組同時間的 (dev, iPhone 8) 戰鬥畫面配準一次。回傳 (成功的組, 被擋掉的原因計數, H)。"""
    H = W / PROFILES[dev]["aspect"]
    rows, skip = [], {}
    for src in SOURCES:
        ref_frames = frames(REF, src)
        if not ref_frames:
            continue
        ts = np.array([t for t, _ in ref_frames])
        for t, p in frames(dev, src)[:limit]:
            j = int(np.argmin(np.abs(ts - t)))
            if abs(ts[j] - t) > MAX_DT:
                skip["時間對不上"] = skip.get("時間對不上", 0) + 1
                continue
            pr = ref_frames[j][1]
            a, ar = V.load(p, PROFILES[dev]["rect"]), V.load(pr, PROFILES[REF]["rect"])
            if battle(a, dev) < 3 or battle(ar, REF) < 3:
                skip["不是戰鬥畫面"] = skip.get("不是戰鬥畫面", 0) + 1
                continue
            g, gr = gray(a), gray(ar)
            coarse = register(gr, g, range(-300, 300, 2))
            top = coarse[0]
            sec = next((c for c in coarse if abs(c[3] - top[3]) > 20), (0.0,))
            if top[0] < NCC_MIN or top[0] - sec[0] < NCC_GAP:
                skip["背景對不準"] = skip.get("背景對不準", 0) + 1
                continue
            fine = register(gr, g, range(top[3] - 3, top[3] + 4), range(-4, 5), SCALES)
            ncc, s, dx, dy = fine[0]
            ys = sub_dy(gr, g, dy) if (s, dx) == (1.0, 0) else float(dy)
            pdy = edge_row(panel_line(a), TV.BADGE_Y[dev]) - edge_row(panel_line(ar), TV.BADGE_Y[REF])
            # 同一場、同一時間：同一顆球在兩台的遊戲位置一樣，球號位置差（u）應該是 (0, dy)。球在飛的會差很多，取中位數看
            lb, lbr = V.find_labels(a), V.find_labels(ar)
            ball = {n: (round((lb[n][0] - lbr[n][0]) * W, 1),
                        round(label_u(dev, lb[n][1]) - label_u(REF, lbr[n][1]), 1))
                    for n in lb if n in lbr and lb[n][2] >= 0.85 and lbr[n][2] >= 0.85}
            rows.append(dict(file=os.path.relpath(p, HERE), ref=os.path.relpath(pr, HERE), ncc=round(ncc, 3), second=round(sec[0], 3),
                             s=s, dx=dx, dy=round(ys, 2), panel_dy=pdy, badge=badge_peak(a, dev), dt=round(float(ts[j] - t), 1),
                             ball=ball))
            r = rows[-1]
            log(f"  {r['file']} ↔ {os.path.basename(pr)}（差 {r['dt']:+.0f}s）  ncc {r['ncc']:.3f}（次峰 {r['second']:.3f}） s={s} dx={dx} "
                f"dy={r['dy']:+.2f}  面板上緣差 {pdy:+d}  圓牌峰 {r['badge'][1]:+d}px（{r['badge'][0]:.3f}）  同號球位差 {ball}")
    return rows, skip, H


def field_from(dy, H):
    x0, x1, y0, y1 = PROFILES[REF]["field"]
    return (x0, x1, round((y0 * REF_H + dy) / H, 5), round((y1 * REF_H + dy) / H, 5))


def label_u(dev, y):
    """find_labels 的球心 y（遊戲座標，含 view.label_dy(h)）→ 球心 y（u）：先扣回 label_dy(h) 得球號中心，再往下 LABEL_U。
    扣的量要和 view 同一套（iPhone 7／8 是 LABEL_DY 比例、別台是固定 LABEL_DY_U），不然 16PM 差 −8.9 u、iPad 差 +1.56 u。
    LABEL_U（實測 39 u）和 view.LABEL_DY_U（40.02 u）差 1 u：量測工具用實測值；執行期沿用 iPhone 8 原值，iPhone 8 行為才不變。"""
    H = W / PROFILES[dev]["aspect"]
    return (y - V.label_dy(round(H))) * H + LABEL_U


def labels(dev, limit=10 ** 9):
    """所有來源的戰鬥畫面（隊伍列圓牌 ≥3 張）上找到的球號：[(檔名, {n: (x, y, 相似度)})]。"""
    out = []
    for p in all_frames(dev)[:limit]:
        a = V.load(p, PROFILES[dev]["rect"])
        if battle(a, dev) < 3:
            continue
        out.append((os.path.relpath(p, HERE), V.find_labels(a)))
    return out


OPEN_FIXED = (0.200, 0.399, 0.600, 0.800)        # 開場球位補 LABEL_DX 後（docs/BATTLE_SPEC.md）


def opening(dev, found):
    """開場隊形：四顆都找到（相似度 ≥0.85）、x 都在 ball_tracker.OPEN_X 的 0.012 內（開場 y 每關不同，不比）。
    [(檔名, 原始 x×4, 補 LABEL_DX 後 x×4, 球號中心 y（u）×4)]"""
    out = []
    for f, lb in found:
        if len(lb) == 4 and all(lb[n][2] >= 0.85 and abs(lb[n][0] - T.OPEN_X[n - 1]) < 0.012 for n in lb):
            out.append((f, [round(lb[n][0], 4) for n in (1, 2, 3, 4)], [round(V.ball_x(n, lb[n][0]), 4) for n in (1, 2, 3, 4)],
                        [round(label_u(dev, lb[n][1]) - LABEL_U, 1) for n in (1, 2, 3, 4)]))
    return out


def range_check(dev, found, fld):
    """球心（x 補 LABEL_DX、y 換成 u）要在 field 裡（容許 3 u）。回傳 (球心清單, 超出的)。"""
    H = W / PROFILES[dev]["aspect"]
    bx0, bx1, by0, by1 = fld[0] * W, fld[1] * W, fld[2] * H, fld[3] * H
    pts, bad = [], []
    for f, lb in found:
        for n, (x, y, sc) in lb.items():
            if sc < 0.85:
                continue
            cx, cy = V.ball_x(n, x) * W, label_u(dev, y)
            pts.append((cx, cy, n, f))
            if not (bx0 - 3 <= cx <= bx1 + 3 and by0 - 3 <= cy <= by1 + 3):
                bad.append((f, n, round(cx, 1), round(cy, 1)))
    return pts, bad


def walls_report(dev, pts, fld):
    H = W / PROFILES[dev]["aspect"]
    xs, ys = [q[0] for q in pts], [q[1] for q in pts]
    print(f"  球心 {len(pts)} 個（相似度 ≥0.85）：x {min(xs):.1f}～{max(xs):.1f}（牆 {fld[0] * W:.1f}～{fld[1] * W:.1f}），"
          f"y {min(ys):.1f}～{max(ys):.1f}（牆 {fld[2] * H:.1f}～{fld[3] * H:.1f}）")
    for k, side, v, wall in ((0, "左", min(xs), fld[0] * W), (0, "右", max(xs), fld[1] * W),
                             (1, "上", min(ys), fld[2] * H), (1, "下", max(ys), fld[3] * H)):
        near = [q for q in pts if abs(q[k] - wall) <= 8]
        print(f"    {side}牆：最近 {abs(v - wall):.1f} u；8 u 內 {len(near)} 個 {[(q[3], q[2], round(q[k] - wall, 1)) for q in near[:4]]}")


def main():
    args = sys.argv[1:]
    devs = [args[args.index("--dev") + 1]] if "--dev" in args else ["ipad", "main16pm"]
    limit = int(args[args.index("--limit") + 1]) if "--limit" in args else 10 ** 9
    bad = 0
    ref_found = labels(REF, limit)
    ref_open = opening(REF, ref_found)
    print(f"== {REF}（參考）開場隊形 {len(ref_open)} 張")
    for o in ref_open:
        print(f"    {o[0]} 原始 x={o[1]} 補後 x={o[2]} 球號 y（u）={o[3]}")
    pts, out_of = range_check(REF, ref_found, PROFILES[REF]["field"])
    if pts:
        walls_report(REF, pts, PROFILES[REF]["field"])
    print(f"  超出 field（容許 3 u）：{len(out_of)} 個 {out_of[:8]}（換關時球跟著背景捲動，會短暫超出）")
    for dev in devs:
        print(f"\n== {dev}（rect {PROFILES[dev]['rect']}，aspect {PROFILES[dev]['aspect']:.4f}）")
        rows, skip, H = measure(dev, limit)
        print(f"  配對成功 {len(rows)} 組，擋掉 {skip}")
        if not rows:
            bad = 1
            continue
        print(f"  縮放 {sorted(set(r['s'] for r in rows))}，dx {sorted(set(r['dx'] for r in rows))}")
        st = stats([r["dy"] for r in rows])
        print(f"  dy（u）：{st}；ncc≥0.8 的組 {stats([r['dy'] for r in rows if r['ncc'] >= 0.8])}")
        print(f"  面板上緣差（u）：{stats([r['panel_dy'] for r in rows])}；turn.BADGE_Y 差 {TV.BADGE_Y[dev] - TV.BADGE_Y[REF]}")
        print(f"  圓牌峰位移（px）：{stats([r['badge'][1] for r in rows])}，相似度 {stats([r['badge'][0] for r in rows])}")
        bx = [v[0] for r in rows for v in r["ball"].values()]
        by = [v[1] for r in rows for v in r["ball"].values()]
        print(f"  同時間同號球（find_labels，相似度 ≥0.85）位置差：x（u）{stats(bx)}；y（u）{stats(by)}（應約等於 dy）")
        fld = field_from(st["median"], H)
        print(f"  field＝{fld}（H＝{H:.2f} u；上下牆 {fld[2] * H:.1f}～{fld[3] * H:.1f} u）")
        found = labels(dev, limit)
        op = opening(dev, found)
        print(f"  開場隊形 {len(op)} 張（OPEN_X 原始值 {T.OPEN_X}，補後預期 {OPEN_FIXED}）")
        for o in op:
            print(f"    {o[0]} 原始 x={o[1]} 補後 x={o[2]} 球號 y（u）={o[3]}")
        ox = [abs(o[2][k] - OPEN_FIXED[k]) for o in op for k in range(4)]
        if ox:
            print(f"    補後 x 和 0.200/0.399/0.600/0.800 的最大差 {max(ox):.4f}")
        pts, out_of = range_check(dev, found, fld)
        if pts:
            walls_report(dev, pts, fld)
        print(f"  超出 field（容許 3 u）：{len(out_of)} 個 {out_of[:8]}")
        if out_of:
            bad = 1
        if "--check" in args:
            have = PROFILES[dev].get("field")
            if not have or max(abs(a - b) for a, b in zip(have, fld)) > TOL:
                print(f"  NG devices.PROFILES 的 field {have} 和量測差超過 {TOL}")
                bad = 1
            else:
                print(f"  OK devices.PROFILES 的 field {have} 和量測一致（≤{TOL}）")
    return bad


if __name__ == "__main__":
    sys.exit(main())
