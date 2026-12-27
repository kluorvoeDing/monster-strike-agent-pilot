"""
從每發的飛行錄影（shot_log 的 film，每秒 30 張）追出球的路線，量撞牆、撞敵人前後的角度。只讀檔，不碰手機。

  python3 tools/track_film.py [第幾段…]      結果印出來，並存 <錄影>.track.json 和 <錄影>.track.png

做法：樣板＝出手前那顆球的身體（球飛行時不會轉）。每張圖算相似度，只留夠像的位置；
再用動態規劃選一條最順的（每張最多移動 MAX_STEP）。夠像的位置太少就算「看不到」，不補、不猜。
座標一律是「寬 750」的像素：iPhone 7／8 高 1334、iPhone XS 高 1624（存在 size；2026-12-28 以前一律當 1334，XS 的圖被壓扁、球號認不出來）。
"""
import json
import os
import sys

import numpy as np
from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tools"))
import film_frames as FF  # noqa: E402
import shot_log as L  # noqa: E402

BODY = (15, 15)          # 身體樣板半寬、半高（一半解析度的像素）
MIN = 0.55               # 相似度門檻
MAX_STEP = 75            # 1/30 秒最多移動幾 px（一半解析度；大約 4500 u/s）。照真正的時間算，60 張時一張只能移動一半
STEP_PAD = 4             # 位置的誤差（一半解析度的 px）
MISS = 0.35              # 1/30 秒看不到扣的分數
TOP, BOT = 80, 486       # 找球的範圍（一半解析度的 y；iPhone 7／8）
FIELD8 = (0.12766, 0.708)      # 上面兩個數字對應的盤面上下緣（比例）；別台照自己的盤面換算


def height(f0):
    """錄影的一張圖 → 寬 750 時的高度。"""
    return int(round(750 * f0.shape[0] / f0.shape[1]))


def rows_of(dev, h):
    """這台找球的上下範圍（一半解析度的 y）。"""
    import bond_devices as BD
    field = (BD.PROFILES.get(dev) or {}).get("field")
    if not field or h == 1334:
        return TOP, BOT
    return int(field[2] * h / 2 - (FIELD8[0] * 667 - TOP)), int(field[3] * h / 2 + (BOT - FIELD8[1] * 667))


def ncc_map(img, t):
    """img、t：灰階或彩色 float 陣列 → 每個位置的相似度（和樣板同樣中心）。"""
    h, w = t.shape[:2]
    H, W = img.shape[:2]
    n = h * w * t.shape[2]
    t0 = t - t.mean()
    fs = (H + h, W + w)
    F = np.fft.rfft2
    num = np.zeros(fs)
    s1 = np.zeros(fs)
    s2 = np.zeros(fs)
    box = F(np.ones((h, w)), fs)
    for c in range(t.shape[2]):
        I = F(img[..., c], fs)
        num += np.fft.irfft2(I * np.conj(F(t0[..., c], fs)), fs)
        s1 += np.fft.irfft2(I * np.conj(box), fs)
        s2 += np.fft.irfft2(F(img[..., c] ** 2, fs) * np.conj(box), fs)
    var = np.maximum(s2 - s1 ** 2 / n, 1e-3)
    r = num / np.sqrt(var * (t0 ** 2).sum())
    return np.where(var / n > 60, r, -1)[:H - h + 1, :W - w + 1]


def peaks(m, k=6, r=8):
    m = m.copy()
    out = []
    for _ in range(k):
        y, x = np.unravel_index(int(m.argmax()), m.shape)
        v = float(m[y, x])
        if v < MIN:
            break
        out.append((int(x), int(y), v))
        m[max(0, y - r):y + r + 1, max(0, x - r):x + r + 1] = -1
    return out


def track(r, body=None):
    ts, f, k = FF.load(os.path.join(L.DIR, r["film"]))
    top, bot = rows_of(r.get("dev"), height(f(0)))
    if body:
        cx, cy = body
    else:
        x, y = r["seen"][str(r["me"])][:2]
        cx, cy = x * 375, y * height(f(0)) / 2
    bw, bh = BODY
    x0, y0 = int(round(cx)) - bw, int(round(cy)) - bh
    tpl = f(0)[y0:y0 + 2 * bh + 1, x0:x0 + 2 * bw + 1].astype(float)
    cands = []
    for i in range(k):
        a = f(i)[top:bot].astype(float)
        cands.append([(u + bw, v + bh + top, s) for u, v, s in peaks(ncc_map(a, tpl))])
    # 動態規劃：每張選一個候選或「看不到」
    best = [{None: (0.0, None, (cx, cy), 0)}]
    back = []
    states = [(0.0, (cx, cy), 0)]        # (分數, 上一個看到的位置, 上一個看到的張數)
    paths = [[None] * 0]
    cur = [(0.0, (cx, cy), -1, ())]
    for i in range(k):
        dt = (ts[i] - ts[i - 1]) / FF.FR if i else 1.0
        nxt = [(sc - MISS * min(dt, 6), p, j, h) for sc, p, j, h in cur]
        for (u, v, s) in cands[i]:
            opts = [(sc + s, h) for sc, p, j, h in cur
                    if np.hypot(u - p[0], v - p[1]) <= STEP_PAD + MAX_STEP * min((ts[i] - (ts[j] if j >= 0 else ts[0] - FF.FR)) / FF.FR, 6)]
            if opts:
                sc, h = max(opts, key=lambda o: o[0])
                nxt.append((sc, (u, v), i, (h, (i, u, v, s))))
        nxt.sort(key=lambda o: -o[0])
        cur = nxt[:40]
    h = cur[0][3]
    out = []
    while h:
        h, p = h
        out.append(p)
    return ts, f, k, out[::-1], tpl


def track_label(r):
    """有球號的帳號：球號在飛行中、特效蓋住球身時也看得到，直接用球號樣板（誤差約 1 px）。"""
    import battle_view as V
    ts, f, k = FF.load(os.path.join(L.DIR, r["film"]))
    out = []
    for i in range(k):
        a0 = f(i)
        h = height(a0)
        a = np.asarray(Image.fromarray(a0).resize((750, h), Image.BILINEAR))
        v = V.find_labels(a).get(r["me"])
        if v:
            out.append((i, V.ball_x(r["me"], v[0]) * 375, v[1] * h / 2, float(v[2])))
    return ts, f, k, out, None


def main():
    rows = [r for r in map(L.fixed, L.read_jsonl(os.path.join(L.DIR, L.FILE))[0]) if r.get("film")]   # 讀到正在寫的半行不會當掉
    pick = [int(a) for a in sys.argv[1:] if a.lstrip("-").isdigit()] or range(len(rows))
    for q in pick:
        r = rows[q]
        if not os.path.exists(os.path.join(L.DIR, r["film"])):
            continue
        dst = os.path.join(L.DIR, r["film"])[:-4]
        ts, f, k = FF.load(dst + ".raw")
        bad = FF.quality(ts)["bad"]
        if bad:                          # 這一段不能用，記下原因，其他段照做
            bad = f"錄影壞掉（{bad}）：{FF.why(dst + '.raw')}"
            json.dump({"lab": L.LAB, "t0": r["t"], "ts0": 0.0, "quality": dict(FF.quality(ts), bad=bad), "pts": []}, open(dst + ".track.json", "w"))
            print(f"{q} {r['dev']} {r['n']} 球{r['me']}：{bad}")
            continue
        lost = str(r["me"]) not in (r.get("seen") or {})       # 出手前沒看到球號：飛行中看得到的照樣存，但起點不明，分析工具不會拿去比
        ts, f, k, pts, tpl = (track_label if lost or (r.get("src") or {}).get(str(r["me"])) == "球號" else track)(r)
        qa = dict(FF.quality(ts), **({"bad": "起點不明"} if lost else {}))
        H = height(f(0))
        json.dump({"lab": L.LAB, "size": [750, H], "t0": r["t"], "ts0": round(float(ts[0] - r["t"]), 4) if k else 0.0, "quality": qa, "pts": [[i, round(float(ts[i] - r["t"]), 4), round(u * 2, 1), round(v * 2, 1), round(s, 3)] for i, u, v, s in pts]},
                  open(dst + ".track.json", "w"))
        im = Image.fromarray(f(0)).resize((750, H))
        d = ImageDraw.Draw(im)
        last = None
        for i, u, v, s in pts:
            c = (0, 255, 0) if s > 0.75 else (255, 255, 0)
            if last and i - last[0] <= 2:
                d.line((last[1] * 2, last[2] * 2, u * 2, v * 2), fill=(0, 200, 255), width=3)
            d.ellipse((u * 2 - 5, v * 2 - 5, u * 2 + 5, v * 2 + 5), outline=c, width=2)
            last = (i, u, v)
        top, bot = rows_of(r["dev"], H)
        im.crop((0, 2 * top - 40, 750, 2 * bot + 8)).save(dst + ".track.png")
        try:      # 原始錄影之後會被 prune 刪掉：反彈點那一刻的小圖先存到 fixtures（學通用碰撞框用，2026-12-03）
            import bond_devices as BD
            import hitbox_points as HP
            field = BD.PROFILES.get(r["dev"], {}).get("field")
            if field and r.get("enemies") is not None and r.get("aspect"):
                got, _ = HP.points_of(r, field)
                if got:
                    print(f"  反彈點小圖 {HP.save_crops(r, got)} 個")
        except Exception as e:                       # 存小圖失敗不影響路線追蹤
            print(f"  反彈點小圖沒存成：{type(e).__name__}: {e}")
        print(f"{q} {r['dev']} {r['n']} 球{r['me']} B{r.get('battle')} {r['deg']:.1f}°：{len(pts)}/{k} 張看得到；{qa}")


if __name__ == "__main__":
    main()
