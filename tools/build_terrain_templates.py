"""
做地形樣板（方塊、傳送洞、弱點板）：從真實盤面裁下來，存成 assets/terrain/w750.npz。只讀檔，不碰手機。
  python3 tools/build_terrain_templates.py
"""
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import battle_view as V  # noqa: E402

FX = os.path.join(HERE, "tools", "fixtures", "terrain")
FULL = (0.0, 0.0, 1.0, 1.0)


def small(a):
    h, w = a.shape[0] // 2 * 2, a.shape[1] // 2 * 2
    return a[:h, :w].astype("float32").reshape(h // 2, 2, w // 2, 2, 3).mean((1, 3))


def main():
    a = V.load(os.path.join(FX, "a01_b5.jpg"), FULL)
    g = V.load(os.path.join(FX, "panel_grey.jpg"), FULL).astype("float32").mean(2)
    block = small(a[345:425, 336:416])                    # 上面那塊方塊的正面（中心 375, 385）
    hole = small(a[452 - 40:452 + 40, 621 - 40:621 + 40])   # 洞的中間（中心 621, 452）
    yy, xx = np.mgrid[:40, :40] - 19.5
    disc = (yy ** 2 + xx ** 2 < 19.5 ** 2).astype("float32")
    x0, y0 = 678 - 45, 400 - 43                            # 弱點板外框（中間會變色、會發光，不比）
    panel = g[y0:y0 + 90, x0:x0 + 92]
    m = np.ones_like(panel)
    m[16:74, 16:76] = 0
    m[:4] = m[-3:] = 0
    m[:, :3] = m[:, -3:] = 0
    os.makedirs(os.path.join(HERE, "assets", "terrain"), exist_ok=True)
    np.savez_compressed(os.path.join(HERE, "assets", "terrain", "w750.npz"), block=block, hole=hole, disc=disc, panel=panel, panel_mask=m)
    print(block.shape, hole.shape, panel.shape)


if __name__ == "__main__":
    main()
