"""截目前畫面、偵測光子，對指定的球與怪物跑 photon_plan。用法見 main。"""
import json, sys, os
import numpy as np
from PIL import Image
from scipy import ndimage
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import photon_plan as P


def detect_photons(path, exclude=()):
    im = np.asarray(Image.open(path).convert("RGB")).astype(int)
    r, g, b = im[..., 0], im[..., 1], im[..., 2]
    m = (r > 235) & (g > 215) & (b < 150)
    m[:225] = 0; m[810:] = 0
    lab, n = ndimage.label(m)
    pts, big = [], []
    for i in range(1, n + 1):
        ys, xs = np.where(lab == i)
        cx, cy = round(xs.mean()), round(ys.mean())
        if len(ys) > 300:
            # 大顆光子（中心全白，算 4 顆）；中心灰色的是怪物的光子需求數字圈，不算
            core = im[cy - 5:cy + 6, cx - 5:cx + 6].mean()
            if core > 230:
                big.append((cx, cy))
            continue
        if 6 <= len(ys) < 60 and xs.max() - xs.min() < 14:
            p = (cx, cy)
            if any(abs(p[0] - q[0]) < 14 and abs(p[1] - q[1]) < 14 for q in pts):
                continue
            if any(abs(p[0] - e[0]) < e[2] and abs(p[1] - e[1]) < e[2] for e in exclude):
                continue
            pts.append(p)
    for b in big:
        pts.extend([b] * 4)
    return pts


if __name__ == "__main__":
    cfg = json.loads(sys.argv[1])  # {"img":..., "start":[x,y], "monsters":{name:[x,y,r]}, "targets":{name:need}, "warps":[[x,y,r]], "exclude":[[x,y,r]]}
    ph = detect_photons(cfg["img"], cfg.get("exclude", []))
    print("photons", ph)
    mons = {k: tuple(v) for k, v in cfg["monsters"].items()}
    for tgt, need in cfg["targets"].items():
        res = P.search(tuple(cfg["start"]), ph, mons, tgt, need, avoid=[tuple(w) for w in cfg.get("warps", [])])
        print(tgt, need, [(f"{lo:.2f}-{hi:.2f}", f"mid {mid:.2f}", r) for lo, hi, mid, r in res[:3]])
