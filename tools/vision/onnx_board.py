"""
board_v*.onnx 的離線推論小工具（只給 tools/vision 的建資料集與評估用；執行期請用 ms/battle/detector.py）。
前處理照 ms/battle/detector.py 的 _run：寬 750 的遊戲圖 → 長邊等比縮到 640（BILINEAR）→ 置中補灰 114 → /255。
輸出 (1, 4+nc, 8400)：cx, cy, w, h（640 letterbox 像素）＋各類別分數（已 sigmoid）；這裡用 argmax 類別＋分類別貪婪 NMS（和 detector 一樣）。
不 import ms.battle.detector（別人正在改），常數在這裡各寫一份。
"""
import json
import os
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image

IMGSZ = 640
PAD = 114


def nms(boxes: Any, scores: Any, cls: Any, iou_thr: float) -> List[int]:
    """分類別貪婪 NMS（和 detector._nms 同一個算法）。boxes：(N,4) xyxy。"""
    keep: List[int] = []
    for c in np.unique(cls):
        idx = np.flatnonzero(cls == c)
        idx = idx[np.argsort(-scores[idx], kind="stable")]
        while idx.size:
            i = int(idx[0])
            keep.append(i)
            if idx.size == 1:
                break
            rest = idx[1:]
            xx1 = np.maximum(boxes[i, 0], boxes[rest, 0])
            yy1 = np.maximum(boxes[i, 1], boxes[rest, 1])
            xx2 = np.minimum(boxes[i, 2], boxes[rest, 2])
            yy2 = np.minimum(boxes[i, 3], boxes[rest, 3])
            inter = np.clip(xx2 - xx1, 0, None) * np.clip(yy2 - yy1, 0, None)
            a = (boxes[i, 2] - boxes[i, 0]) * (boxes[i, 3] - boxes[i, 1])
            b = (boxes[rest, 2] - boxes[rest, 0]) * (boxes[rest, 3] - boxes[rest, 1])
            idx = rest[inter / (a + b - inter + 1e-9) <= iou_thr]
    return keep


class OnnxBoard:
    """onnx 路徑 → 推論器。classes：類別名單（沒給就讀同名 .json 的 classes；再沒有就照輸出列數報錯）。"""

    def __init__(self, path: str, classes: Optional[List[str]] = None, threads: int = 2):
        import onnxruntime as ort
        so = ort.SessionOptions()
        so.intra_op_num_threads = threads
        so.inter_op_num_threads = 1
        self.sess = ort.InferenceSession(path, so, providers=["CPUExecutionProvider"])
        self.inp = self.sess.get_inputs()[0].name
        info_p = os.path.splitext(path)[0] + ".json"
        self.info: Dict[str, Any] = {}
        if os.path.exists(info_p):
            with open(info_p, encoding="utf-8") as fh:
                self.info = json.load(fh)
        self.classes = list(classes or self.info.get("classes") or [])
        self.iou = float(self.info.get("iou_nms", 0.5))
        nc = int(self.sess.get_outputs()[0].shape[1]) - 4
        if not self.classes:
            raise ValueError(f"{path}：沒有類別名單（輸出 {nc} 類）")
        if len(self.classes) != nc:
            raise ValueError(f"{path}：類別名單 {len(self.classes)} 個，但模型輸出 {nc} 類")

    def raw(self, a: Any) -> Tuple[Any, float, int, int, int, int]:
        """寬 750 的 RGB 陣列 → (輸出 (4+nc, 8400), 縮放比 r, 補邊 px, py, 圖寬 w, 圖高 h)。"""
        h, w = int(a.shape[0]), int(a.shape[1])
        r = IMGSZ / max(w, h)
        nw, nh = round(w * r), round(h * r)
        px, py = (IMGSZ - nw) // 2, (IMGSZ - nh) // 2
        u8 = a if a.dtype == np.uint8 else np.clip(a, 0, 255).astype(np.uint8)
        im = np.asarray(Image.fromarray(u8, "RGB").resize((nw, nh), Image.BILINEAR), dtype=np.float32)
        buf = np.full((1, 3, IMGSZ, IMGSZ), PAD / 255.0, dtype=np.float32)
        buf[0, :, py:py + nh, px:px + nw] = im.transpose(2, 0, 1) / 255.0
        out = self.sess.run(None, {self.inp: buf})[0][0]
        return out, r, px, py, w, h

    def detect(self, a: Any, conf: float = 0.25) -> List[Dict[str, Any]]:
        """→ [{cls, conf, x0, y0, x1, y1}]（0～1，對寬 750 的輸入圖）。conf：最低信心（全類別同一個）。"""
        out, r, px, py, w, h = self.raw(a)
        sc = out[4:]
        best = sc.max(0)
        cand = np.flatnonzero(best >= conf)
        if not cand.size:
            return []
        cls = sc[:, cand].argmax(0)
        score = best[cand]
        cx, cy, bw, bh = out[0, cand], out[1, cand], out[2, cand], out[3, cand]
        xyxy = np.stack([cx - bw / 2, cy - bh / 2, cx + bw / 2, cy + bh / 2], 1)
        res = []
        for i in nms(xyxy, score, cls, self.iou):
            x0 = max(0.0, (float(xyxy[i, 0]) - px) / r / w)
            x1 = min(1.0, (float(xyxy[i, 2]) - px) / r / w)
            y0 = max(0.0, (float(xyxy[i, 1]) - py) / r / h)
            y1 = min(1.0, (float(xyxy[i, 3]) - py) / r / h)
            if x1 <= x0 or y1 <= y0:
                continue
            res.append({"cls": self.classes[int(cls[i])], "conf": float(score[i]), "x0": x0, "y0": y0, "x1": x1, "y1": y1})
        res.sort(key=lambda d: -d["conf"])
        return res
