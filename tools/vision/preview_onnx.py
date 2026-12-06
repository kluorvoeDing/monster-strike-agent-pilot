#!/usr/bin/env python3
"""用主環境（只需 onnxruntime、numpy、PIL）跑 board_v1.onnx，抽 val 16 張畫成 4x4 聯絡表並量延遲。

用法：python3 tools/vision/preview_onnx.py [--seed 0] [--conf 0.25] [--runs 50]
輸出：.debug_captures/vision_audit/val_preview.jpg
"""
import argparse
import json
import os
import random
import statistics
import time

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ONNX = os.path.join(ROOT, "assets", "vision", "board_v1.onnx")
INFO = os.path.join(ROOT, "assets", "vision", "board_v1.json")
VAL_DIR = os.path.join(ROOT, "ml_work", "dataset", "images", "val")
OUT = os.path.join(ROOT, ".debug_captures", "vision_audit", "val_preview.jpg")
COLORS = [(255, 40, 40), (255, 150, 0), (255, 255, 0), (0, 200, 255),
          (200, 60, 255), (160, 160, 160), (255, 0, 150), (0, 255, 90)]


def letterbox(img, size=640):
    w, h = img.size
    r = size / max(w, h)
    nw, nh = round(w * r), round(h * r)
    im = img.resize((nw, nh), Image.BILINEAR)
    canvas = Image.new("RGB", (size, size), (114, 114, 114))
    px, py = (size - nw) // 2, (size - nh) // 2
    canvas.paste(im, (px, py))
    return canvas, r, px, py


def nms_class_aware(boxes, scores, cls, iou_thr):
    """boxes: (N,4) xyxy。每個類別各自貪婪 NMS，回傳保留的索引。"""
    keep = []
    for c in np.unique(cls):
        idx = np.where(cls == c)[0]
        idx = idx[np.argsort(-scores[idx])]
        while idx.size:
            i = idx[0]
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
            iou = inter / (a + b - inter + 1e-9)
            idx = rest[iou <= iou_thr]
    return np.array(keep, dtype=int)


def detect(sess, in_name, img, conf_per_class, iou_thr):
    """回傳 [(cls, score, x0, y0, x1, y1)]，座標為 img 原像素。"""
    lb, r, px, py = letterbox(img)
    x = np.asarray(lb, dtype=np.float32).transpose(2, 0, 1)[None] / 255.0
    out = sess.run(None, {in_name: x})[0][0]            # (4+nc, 8400)
    pred = out.T
    xywh, sc = pred[:, :4], pred[:, 4:]
    cls = sc.argmax(1)
    score = sc[np.arange(len(sc)), cls]
    ok = score >= conf_per_class[cls]
    xywh, cls, score = xywh[ok], cls[ok], score[ok]
    if not len(score):
        return []
    xyxy = np.stack([xywh[:, 0] - xywh[:, 2] / 2, xywh[:, 1] - xywh[:, 3] / 2,
                     xywh[:, 0] + xywh[:, 2] / 2, xywh[:, 1] + xywh[:, 3] / 2], 1)
    keep = nms_class_aware(xyxy, score, cls, iou_thr)
    res = []
    w, h = img.size
    for i in keep:
        x0, y0, x1, y1 = xyxy[i]
        x0, x1 = (x0 - px) / r, (x1 - px) / r
        y0, y1 = (y0 - py) / r, (y1 - py) / r
        res.append((int(cls[i]), float(score[i]), max(0, x0), max(0, y0), min(w, x1), min(h, y1)))
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--conf", type=float, default=None, help="全類別統一門檻；預設用 board_v1.json 的分類別門檻")
    ap.add_argument("--runs", type=int, default=50)
    args = ap.parse_args()
    import onnxruntime as ort

    with open(INFO, encoding="utf-8") as fh:
        info = json.load(fh)
    classes = info["classes"]
    if args.conf is not None:
        thr = np.full(len(classes), args.conf, dtype=np.float32)
    else:
        thr = np.array([info["conf_threshold"]["per_class"][c] for c in classes], dtype=np.float32)
    iou_thr = info.get("iou_nms", 0.5)

    sess = ort.InferenceSession(ONNX, providers=["CPUExecutionProvider"])
    in_name = sess.get_inputs()[0].name
    files = sorted(f for f in os.listdir(VAL_DIR) if f.endswith(".jpg"))
    pick = random.Random(args.seed).sample(files, min(16, len(files)))

    try:
        font = ImageFont.load_default(size=16)
    except TypeError:
        font = ImageFont.load_default()
    TW, TH = 330, 586
    sheet = Image.new("RGB", (TW * 4, TH * 4), (30, 30, 30))
    for n, f in enumerate(pick):
        img = Image.open(os.path.join(VAL_DIR, f)).convert("RGB")
        dets = detect(sess, in_name, img, thr, iou_thr)
        d = ImageDraw.Draw(img)
        for c, s, x0, y0, x1, y1 in dets:
            col = COLORS[c % len(COLORS)]
            d.rectangle([x0, y0, x1, y1], outline=col, width=4)
            d.text((x0 + 3, max(0, y0 - 20)), f"{classes[c]} {s:.2f}", fill=col, font=font, stroke_width=2, stroke_fill=(0, 0, 0))
        img.thumbnail((TW - 6, TH - 6))
        sheet.paste(img, ((n % 4) * TW + 3, (n // 4) * TH + 3))
        print(f"{f}: {len(dets)} 框 " + " ".join(f"{classes[c]}:{s:.2f}" for c, s, *_ in dets[:12]))
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    sheet.save(OUT, quality=88)
    print("聯絡表：", OUT)

    # 延遲：單幀（開圖後的前處理＋推論＋解碼＋NMS）
    img = Image.open(os.path.join(VAL_DIR, pick[0])).convert("RGB")
    detect(sess, in_name, img, thr, iou_thr)         # 暖機
    ts = []
    for _ in range(args.runs):
        t = time.perf_counter()
        detect(sess, in_name, img, thr, iou_thr)
        ts.append((time.perf_counter() - t) * 1000)
    print(f"延遲中位數 {statistics.median(ts):.1f} ms（{args.runs} 次，min {min(ts):.1f} / max {max(ts):.1f}）")
    print(f"onnx 大小 {os.path.getsize(ONNX) / 1e6:.2f} MB")


if __name__ == "__main__":
    main()
