"""
做「隊伍列紅色圓牌」的樣板（assets/labels/badge_w750.npz）。只讀圖。
  python3 tools/build_badge_template.py
圓牌在每張卡的左上角（SS 還要幾回合）。卡片浮起來時，圓牌跟著上移 12 px（寬 750）。
樣本：2026-11-08 訓練冒險 iPhone 8 示範畫面。只留每張都差不多的像素（外圈和紅底），數字不算。
"""
import glob
import os
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import battle_view as V  # noqa: E402
import bond_devices as D  # noqa: E402
import farm_training as F  # noqa: E402
import turn_view as TV  # noqa: E402

if __name__ == "__main__":
    R, pics = TV.R, []
    for f in sorted(glob.glob(os.path.join(ROOT, "tools/fixtures/training/demo/iphone8/*.png"))):
        s = F.deck_slot(f, "iphone8")            # 只用原方法確定浮起來的畫面；這個隊伍沒有金框卡
        if not s:
            continue
        a = V.load(f, D.GAME_RECTS["iphone8"]).astype("float32")
        for k, x in enumerate(TV.BADGE_X, 1):
            y = 1073 - (TV.RAISE if k == s else 0)
            pics.append(a[y - R:y + R + 1, x - R:x + R + 1])
    A = np.array(pics)
    yy, xx = np.mgrid[-R:R + 1, -R:R + 1]
    w = ((A.std(0).mean(2) < 45) & (np.hypot(xx, yy) < R - 1)).astype("float32")
    np.savez_compressed(TV.TPL_FILE, t=A.mean(0).astype("float32"), w=w)
    print(f"{len(pics)} 個圓牌，用到 {w.mean():.0%} 的像素 → {TV.TPL_FILE}")
