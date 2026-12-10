"""
做愛心板樣板（方形發光愛心板：灰／紫框裡一顆粉紅愛心，上方有粉紅光柱），存成 assets/terrain/heart_panel_w750.npz。只讀檔，不碰手機。
  python3 tools/build_heart_panel_template.py

來源都是 tools/fixtures/heart_panel_1210/ 的真實截圖（2026-12-10 xmas_santathese，q85 JPG）。座標是寬 750 的像素（view.load 之後），
中心是板子中心；裁 HPANEL_S×HPANEL_S（80）再 2×2 平均成 40×40（和 terrain.find_heart_panels 比對時同一個縮法）。
- purple：iPhone 8 BATTLE 3 上方那塊（框偏紫，光柱打在板子上）
- grey：16PM BATTLE 2 左上那塊（灰框）
- cluster：iPhone 8 BOSS 戰 2×2 上排左邊（下排的光柱蓋住它的下緣）
"""
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
from ms.battle import terrain as TR  # noqa: E402
from ms.battle import view as V  # noqa: E402
from ms.core.devices import PROFILES  # noqa: E402

FX = os.path.join(HERE, "tools", "fixtures", "heart_panel_1210")
SRC = (("purple", "iphone8", "p_iphone8_purple.jpg", 422, 246),
       ("grey", "main16pm", "p_main16pm_grey.jpg", 210, 424),
       ("cluster", "iphone8", "p_iphone8_cluster.jpg", 516, 738))


def build():
    s = TR.HPANEL_S
    out = []
    for _name, dev, f, cx, cy in SRC:
        a = V.load(os.path.join(FX, f), PROFILES[dev]["rect"])
        out.append(TR._pool2(a[cy - s // 2:cy + s // 2, cx - s // 2:cx + s // 2]))
    return np.stack(out).astype("float32"), np.array([n for n, *_ in SRC])


def main():
    tpl, names = build()
    np.savez_compressed(TR.HEART_PANEL_FILE, tpl=tpl, names=names)
    print(TR.HEART_PANEL_FILE, tpl.shape, list(names))


if __name__ == "__main__":
    main()
