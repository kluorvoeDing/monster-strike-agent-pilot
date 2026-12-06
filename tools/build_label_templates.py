"""
從真實截圖做 1st～4th 球號的樣板（assets/labels/ordinal_w750.npz）。只讀圖。
  python3 tools/build_label_templates.py 樣本.json [預覽.png] [--player]   樣本＝[[第幾顆, x, y, 圖檔], …]（OCR 讀到的位置）
  --player：做 1P～4P 玩家編號的樣板（assets/labels/player_w750.npz）。字是紅／金／綠／藍、外框白，取 min(R,G,B) 一樣是深字白框。
做法：取 min(R,G,B)（字深、外框白，和顏色無關），對齊後取平均；只留每張都差不多的像素（字和外框）。
"""
import json
import os
import sys

import numpy as np
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "assets", "labels", "ordinal_w750.npz")
OUT_PLAYER = os.path.join(ROOT, "assets", "labels", "player_w750.npz")
HW, HH, M = 38, 22, 8            # 樣板半寬、半高、對齊時可以移動多少


def build(samples, player=False):
    out = {}
    for n in (1, 2, 3, 4):
        pics = []
        for k, x, y, f in samples:
            if k != n:
                continue
            a = np.asarray(Image.open(f).convert("RGB"), dtype=np.float32).min(axis=2)
            h, w = a.shape
            X, Y = round(x * w), round(y * h)
            if w == 750 and HW <= X < w - HW:      # 樣板本身要在圖內；對齊用的邊（M）超出去就補邊緣的顏色（大廳的 1P 貼著左邊）
                a = np.pad(a, M, mode="edge")
                pics.append(a[Y - HH:Y + HH + 2 * M, X - HW:X + HW + 2 * M])
        core = lambda p, dx=0, dy=0: p[M + dy:M + dy + 2 * HH, M + dx:M + dx + 2 * HW]
        ref = np.median([core(p) for p in pics], axis=0)
        for _ in range(4):
            al = []
            for p in pics:
                best = max(((np.corrcoef(core(p, dx, dy).ravel(), ref.ravel())[0, 1], dx, dy)
                            for dx in range(-M, M + 1) for dy in range(-M, M + 1)))
                al.append((best[0], core(p, best[1], best[2])))
            al.sort(key=lambda t: -t[0])
            keep = [c for _, c in al[:max(5, int(len(al) * 0.8))]]
            ref = np.median(keep, axis=0)
        sd = np.percentile(np.abs(np.array(keep) - ref), 75, axis=0)
        # 只留字和白色外框：從邊緣往內填，碰到外框就停，填到的都是背景（角色的頭髮等）
        bar = ref > (110 if player else 165)
        if player:       # 1P～4P 的白框比較細、有些地方只有 130 左右：門檻放低、加粗 1 px，才圍得住字（不然整個被當成背景）
            g = bar.copy()
            g[1:] |= bar[:-1]; g[:-1] |= bar[1:]; g[:, 1:] |= bar[:, :-1]; g[:, :-1] |= bar[:, 1:]
            bar = g
        outside = np.zeros_like(bar)
        outside[0, :] = outside[-1, :] = outside[:, 0] = outside[:, -1] = True
        outside &= ~bar
        while True:
            g = outside.copy()
            g[1:] |= outside[:-1]; g[:-1] |= outside[1:]; g[:, 1:] |= outside[:, :-1]; g[:, :-1] |= outside[:, 1:]
            g &= ~bar
            if (g == outside).all():
                break
            outside = g
        dark = ~outside & (ref < 130) & (sd < 45)
        near = dark.copy()                 # 外框：離字 4 px 以內的亮點
        for _ in range(4):
            g = near.copy()
            g[1:] |= near[:-1]; g[:-1] |= near[1:]; g[:, 1:] |= near[:, :-1]; g[:, :-1] |= near[:, 1:]
            near = g
        mask = dark | (near & (ref > 185) & (sd < 45))
        out[f"t{n}"], out[f"m{n}"] = ref.astype(np.float32), mask
        print(n, len(pics), "張，採用", len(keep), "張；像素", int(mask.sum()), "對齊分數", [round(float(c), 2) for c, _ in al][::5])
    return out


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "--player"]
    t = build(json.load(open(args[0])), "--player" in sys.argv)
    np.savez_compressed(OUT_PLAYER if "--player" in sys.argv else OUT, **t)
    W = Image.new("L", (4 * 76 * 4, 2 * 44 * 4))
    for n in (1, 2, 3, 4):
        W.paste(Image.fromarray(t[f"t{n}"].clip(0, 255).astype("uint8")).resize((76 * 4, 44 * 4)), ((n - 1) * 304, 0))
        W.paste(Image.fromarray((np.where(t[f"m{n}"], t[f"t{n}"], 128)).clip(0, 255).astype("uint8")).resize((304, 176)), ((n - 1) * 304, 176))
    if len(args) > 1:
        W.save(args[1])
