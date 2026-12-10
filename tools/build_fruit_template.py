"""
做「隊伍列果實欄圓框」的樣板（assets/labels/fruit_w750.npz）。只讀圖。
  python3 tools/build_fruit_template.py
每張卡左下角、暱稱上面有一個小圓圖示（果實／能力），外面是一圈水藍色、上緣波浪狀的框。卡片浮起來時跟著上移 12 px（寬 750）。
圓心在圓牌中心的 (x−4, y+95)（turn.FRUIT_DX／FRUIT_DY；2026-12-11 四台 6482 張卡量的都一樣）。
樣本：tools/fixtures/training/demo/iphone8（只用圓牌認得出 up／down 的卡；用 repo 內的圖，才能重做）。
只用外圈（半徑 14.5～22 px）：裡面的圖案每個角色、每種果實都不一樣，不算。
"""
import glob
import os
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from ms.battle import turn as TV  # noqa: E402
from ms.battle import view as V  # noqa: E402
from ms.core.devices import GAME_RECTS  # noqa: E402

RING = (14.5, 22.0)

if __name__ == "__main__":
    R, pics = TV.FR, []
    for f in sorted(glob.glob(os.path.join(ROOT, "tools/fixtures/training/demo/iphone8/*.png"))):
        a = V.load(f, GAME_RECTS["iphone8"])
        for (st, _), x in zip(TV.badge_states(a, "iphone8"), TV.BADGE_X):
            if st == "?":
                continue
            y = TV.BADGE_Y["iphone8"] + TV.FRUIT_DY - (TV.RAISE if st == "up" else 0)
            x += TV.FRUIT_DX
            pics.append(a[y - R:y + R + 1, x - R:x + R + 1].astype("float32"))
    A = np.array(pics)
    yy, xx = np.mgrid[-R:R + 1, -R:R + 1]
    r = np.hypot(xx, yy)
    w = ((r >= RING[0]) & (r <= RING[1])).astype("float32")
    np.savez_compressed(TV.FRUIT_FILE, t=A.mean(0).astype("float32"), w=w)
    print(f"{len(pics)} 個果實欄，用到 {w.mean():.0%} 的像素 → {TV.FRUIT_FILE}")
