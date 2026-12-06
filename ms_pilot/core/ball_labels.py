"""
盤面上球的位置：每顆球左上方有深紅色的 1st/2nd/3rd/4th 標籤。
偵測深紅色字塊 → 和範本比對決定幾號位 → 球心約在標籤中心偏左 5px、標籤底下 20px（552x1200 座標）。
範本由 tools/fixtures/reizetsu/15_b4_t5.png 產生（四個標籤都在）。
"""
import json
import os
from typing import Dict, List, Optional, Tuple

import numpy as np
from PIL import Image
from scipy import ndimage

W, H = 552, 1200
TPL_PATH = os.path.join(os.path.dirname(__file__), "..", "..", "assets", "labels", "slot_labels.json")
TW, TH = 24, 10


def _red_mask(a: np.ndarray) -> np.ndarray:
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    m = (r > 85) & (g < 35) & (b < 35) & (r > 2 * g + 60)
    m[:230] = 0
    m[800:] = 0
    return m


def find_labels(im) -> List[Tuple[int, int, int, int, np.ndarray]]:
    a = np.asarray(im.convert("RGB").resize((W, H))).astype(int)
    m = _red_mask(a)
    lab, n = ndimage.label(ndimage.binary_dilation(m, structure=np.ones((5, 9))))
    out = []
    for i in range(1, n + 1):
        ys, xs = np.where((lab == i) & m)
        if len(ys) < 60:
            continue
        x0, x1, y0, y1 = xs.min(), xs.max(), ys.min(), ys.max()
        w, h = x1 - x0, y1 - y0
        if 18 <= w <= 80 and 8 <= h <= 30:
            crop = Image.fromarray((m[y0:y1 + 1, x0:x1 + 1] * 255).astype(np.uint8)).resize((TW, TH))
            out.append((int(x0), int(y0), int(w), int(h), np.asarray(crop) / 255.0))
    return out


def _load_tpl() -> Dict[str, np.ndarray]:
    with open(TPL_PATH, encoding="utf-8") as f:
        return {k: np.array(v) for k, v in json.load(f).items()}


def detect_balls(im) -> Dict[int, Dict[str, float]]:
    """回傳 {號位: {x, y(正規化球心), score}}；同號位多個候選取最像的。"""
    tpl = _load_tpl()
    best: Dict[int, Dict[str, float]] = {}
    for x0, y0, w, h, crop in find_labels(im):
        scores = {int(k): float(1 - np.abs(crop - t).mean()) for k, t in tpl.items()}
        slot = max(scores, key=scores.get)
        s = scores[slot]
        if s < 0.75:
            continue
        cx, cy = x0 + w / 2 - 5, y0 + h + 20
        if slot not in best or s > best[slot]["score"]:
            best[slot] = {"x": round(cx / W, 4), "y": round(cy / H, 4), "score": round(s, 3)}
    return best


def build_templates(path: str, boxes: Dict[int, Tuple[int, int]]) -> None:
    """boxes: {號位: (標籤左上 x, y)}，從 find_labels 的結果挑。"""
    found = find_labels(Image.open(path))
    tpl = {}
    for slot, (bx, by) in boxes.items():
        c = min(found, key=lambda f: abs(f[0] - bx) + abs(f[1] - by))
        tpl[str(slot)] = c[4].round(3).tolist()
    os.makedirs(os.path.dirname(TPL_PATH), exist_ok=True)
    with open(TPL_PATH, "w", encoding="utf-8") as f:
        json.dump(tpl, f)
