"""主選單中間那排圖示裡，找「任選轉蛋市場」的購物車小雞圖示（沒有文字標籤，位置會隨帳號變）。"""
import os
from typing import Optional, Tuple

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view
from PIL import Image

TEMPLATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tools", "fixtures", "gacha_signin", "market_icon_template.png")
BAND = (0.57, 0.71)     # 圖示列的高度範圍（螢幕比例，iPhone 7/8 實機截圖）
MIN_SCORE = 0.75        # 實測：有圖示 0.89～0.95；圖示閃光動畫那一格只有 0.47（再看一張就好）
_tpl = None


def find_market_icon(png: str) -> Optional[Tuple[float, float, float]]:
    """回傳 (x, y, 分數)，x／y 是螢幕比例；找不到夠像的回傳 None。"""
    global _tpl
    if _tpl is None:
        t = np.asarray(Image.open(TEMPLATE).convert("L").resize((40, 40)), dtype=float)
        _tpl = (t - t.mean()) / (t.std() + 1e-6)
    im = Image.open(png).convert("L")
    W, H = im.size
    if H < W:
        return None
    s = W / 750
    y0, y1 = int(BAND[0] * H), int(BAND[1] * H)
    band = np.asarray(im.crop((0, y0, W, y1)).resize((max(41, int(W / s / 2)), max(41, int((y1 - y0) / s / 2)))), dtype=float)
    h, w = _tpl.shape
    win = sliding_window_view(band, (h, w))
    mu = win.mean(axis=(2, 3))
    sd = win.std(axis=(2, 3)) + 1e-6
    ncc = ((win - mu[..., None, None]) * _tpl).mean(axis=(2, 3)) / sd
    iy, ix = np.unravel_index(ncc.argmax(), ncc.shape)
    score = float(ncc.max())
    if score < MIN_SCORE:
        return None
    x = (ix + w / 2) * 2 * s / W
    y = (y0 + (iy + h / 2) * (y1 - y0) / band.shape[0]) / H
    return round(float(x), 3), round(float(y), 3), round(score, 3)


# ---------- 主選單右側的禮物箱圖示（漢堡、鈴鐺下面；沒有文字，位置會隨版本／帳號變） ----------
GIFT_TEMPLATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tools", "fixtures", "rewards", "gift_icon_template.png")
GIFT_BOX = (0.76, 0.27, 1.0, 0.50)   # 找的範圍（螢幕比例）：B22 在 (0.90,0.39)，11/07 的 A 帳號在 (0.94,0.39)
GIFT_MIN_SCORE = 0.70
GIFT_NEAR_SCORE = 0.62
_gtpl = None


def find_gift_icon(png: str) -> Optional[Tuple[float, float, float]]:
    """回傳禮物圖示中心 (x, y, 分數)（螢幕比例）；不夠像回傳 None。右上的紅色數字徽章不影響。"""
    global _gtpl
    if _gtpl is None:
        t = np.asarray(Image.open(GIFT_TEMPLATE).convert("L").resize((36, 36)), dtype=float)
        _gtpl = (t - t.mean()) / (t.std() + 1e-6)
    im = Image.open(png).convert("L")
    W, H = im.size
    if H < W:
        return None
    s = W / 750 * 2          # 縮一半比對（模板 72px → 36px）
    x0, y0, x1, y1 = int(GIFT_BOX[0] * W), int(GIFT_BOX[1] * H), int(GIFT_BOX[2] * W), int(GIFT_BOX[3] * H)
    reg = np.asarray(im.crop((x0, y0, x1, y1)).resize((max(37, int((x1 - x0) / s)), max(37, int((y1 - y0) / s)))), dtype=float)
    h, w = _gtpl.shape
    win = sliding_window_view(reg, (h, w))
    mu = win.mean(axis=(2, 3))
    sd = win.std(axis=(2, 3)) + 1e-6
    ncc = ((win - mu[..., None, None]) * _gtpl).mean(axis=(2, 3)) / sd
    iy, ix = np.unravel_index(ncc.argmax(), ncc.shape)
    score = float(ncc.max())
    x = (x0 + (ix + w / 2) * (x1 - x0) / reg.shape[1]) / W
    y = (y0 + (iy + h / 2) * (y1 - y0) / reg.shape[0]) / H
    # 背後角色很亮時分數會掉（2026-11-29 B24 0.686，整個帳號領獎失敗）：位置剛好在禮物圖示那一格才放寬到 0.62
    near = 0.86 <= x <= 0.97 and 0.37 <= y <= 0.41
    if score < (GIFT_NEAR_SCORE if near else GIFT_MIN_SCORE):
        return None
    return round(float(x), 3), round(float(y), 3), round(score, 3)
