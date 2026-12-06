#!/usr/bin/env python3
"""訓練 board_v1 偵測模型（YOLO 8 類），驗證、匯出 ONNX 並寫說明檔。

用法（必須用隔離環境）：
    .venv-ml/bin/python tools/vision/train_yolo.py [--epochs 60] [--skip-train]

輸出：
    ml_work/runs/board_v1/weights/best.pt   訓練權重（不進版控）
    ml_work/metrics.json                    驗證指標
    assets/vision/board_v1.onnx             推論模型
    assets/vision/board_v1.json             模型說明（類別、前處理、輸出格式、門檻、指標）
"""
import argparse
import datetime
import json
import os
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
WORK = os.path.join(ROOT, "ml_work")
DATASET = os.path.join(WORK, "dataset")
DATA_YAML = os.path.join(DATASET, "data.yaml")
RUNS = os.path.join(WORK, "runs")
NAME = "board_v1"
OUT_DIR = os.path.join(ROOT, "assets", "vision")
CLASSES = ["boss", "enemy", "weakpoint", "move_panel", "warp", "block", "mine", "gravity"]
IMGSZ = 640
SEED = 0
IOU_NMS = 0.5
ONNX_OPSET = 17
DEFAULT_CONF = 0.25


def jdump(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=1)
        fh.write("\n")
    os.replace(tmp, path)


def count_val_instances():
    cnt = [0] * len(CLASSES)
    d = os.path.join(DATASET, "labels", "val")
    for f in os.listdir(d):
        if not f.endswith(".txt"):
            continue
        with open(os.path.join(d, f)) as fh:
            for ln in fh:
                p = ln.split()
                if p:
                    cnt[int(p[0])] += 1
    return cnt


def fit(YOLO, base, device, epochs):
    model = YOLO(base)
    model.train(data=DATA_YAML, imgsz=IMGSZ, epochs=epochs, patience=15, batch=16, device=device,
                project=RUNS, name=NAME, exist_ok=True, seed=SEED, deterministic=True, workers=2,
                fliplr=0.0, flipud=0.0, degrees=0.0, mosaic=1.0, plots=False, verbose=True)
    return model


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--epochs", type=int, default=60)
    ap.add_argument("--skip-train", action="store_true", help="只重做驗證／匯出（用現有 best.pt）")
    args = ap.parse_args()

    os.makedirs(WORK, exist_ok=True)
    os.chdir(WORK)                                   # 預訓練權重下載到 ml_work/，不污染 repo 根目錄
    from ultralytics import YOLO
    import torch

    best = os.path.join(RUNS, NAME, "weights", "best.pt")
    info = {"base": None, "device": None, "epochs_planned": None}
    t0 = datetime.datetime.now()
    if not args.skip_train:
        base = None
        for cand in ("yolo11n.pt", "yolov8n.pt"):
            try:
                YOLO(cand)
                base = cand
                break
            except Exception as e:                   # 下載失敗退回下一個
                print(f"!! 載入 {cand} 失敗：{e}", flush=True)
        if base is None:
            sys.exit("兩個預訓練權重都載不到")
        device, epochs = "mps", args.epochs
        if not torch.backends.mps.is_available():
            device, epochs = "cpu", 40
        try:
            fit(YOLO, base, device, epochs)
        except Exception as e:
            if device != "mps":
                raise
            print(f"!! MPS 訓練失敗（{type(e).__name__}: {e}），退回 cpu／40 epochs", flush=True)
            device, epochs = "cpu", 40
            fit(YOLO, base, device, epochs)
        info.update(base=base, device=device, epochs_planned=epochs)
        info["train_seconds"] = round((datetime.datetime.now() - t0).total_seconds(), 1)
        jdump(os.path.join(WORK, "train_info.json"), info)
    else:
        with open(os.path.join(WORK, "train_info.json"), encoding="utf-8") as fh:
            info = json.load(fh)
    if not os.path.exists(best):
        sys.exit(f"找不到 {best}")

    # ---- 驗證 ----
    model = YOLO(best)
    vdev = info.get("device") or "cpu"
    res = model.val(data=DATA_YAML, imgsz=IMGSZ, batch=16, device=vdev, plots=False, verbose=False,
                    project=RUNS, name=NAME + "_val", exist_ok=True)
    box = res.box
    nval = count_val_instances()
    idx = list(box.ap_class_index)
    per = {}
    for i, c in enumerate(CLASSES):
        if nval[i] == 0 or i not in idx:
            per[c] = {"instances": nval[i], "precision": None, "recall": None, "mAP50": None, "mAP50-95": None}
            continue
        k = idx.index(i)
        per[c] = {"instances": nval[i], "precision": round(float(box.p[k]), 4), "recall": round(float(box.r[k]), 4),
                  "mAP50": round(float(box.ap50[k]), 4), "mAP50-95": round(float(box.ap[k]), 4)}
    # F1 最佳信心門檻（分類別；沒有 val 樣本的類別用預設）
    conf_by_class = {}
    try:
        import numpy as np
        px = np.asarray(box.px)
        f1 = np.asarray(box.f1_curve)
        for i, c in enumerate(CLASSES):
            if nval[i] > 0 and i in idx:
                row = f1[idx.index(i)]
                conf_by_class[c] = round(float(px[int(row.argmax())]), 3) if row.max() > 0 else DEFAULT_CONF
            else:
                conf_by_class[c] = DEFAULT_CONF
        conf_all = round(float(px[int(f1.mean(0).argmax())]), 3)
    except Exception as e:
        print(f"!! F1 曲線取不到（{e}），門檻用預設 {DEFAULT_CONF}", flush=True)
        conf_all = DEFAULT_CONF
        conf_by_class = {c: DEFAULT_CONF for c in CLASSES}
    metrics = {"mAP50": round(float(box.map50), 4), "mAP50-95": round(float(box.map), 4),
               "val_images": len(os.listdir(os.path.join(DATASET, "images", "val"))), "per_class": per}
    jdump(os.path.join(WORK, "metrics.json"), metrics)
    print(json.dumps(metrics, ensure_ascii=False, indent=1), flush=True)

    # ---- 匯出 ONNX ----
    onnx_path = model.export(format="onnx", imgsz=IMGSZ, opset=ONNX_OPSET, simplify=True, dynamic=False,
                             nms=False, half=False, device="cpu")
    os.makedirs(OUT_DIR, exist_ok=True)
    shutil.copyfile(onnx_path, os.path.join(OUT_DIR, NAME + ".onnx"))

    # ---- 說明檔 ----
    with open(os.path.join(WORK, "meta.json"), encoding="utf-8") as fh:
        meta = json.load(fh)
    with open(os.path.join(DATASET, "split.json"), encoding="utf-8") as fh:
        split = json.load(fh)
    nimg = {sp: len(os.listdir(os.path.join(DATASET, "images", sp))) for sp in ("train", "val")}
    sys.path.insert(0, os.path.join(ROOT, "tools", "vision"))
    try:
        import auto_label_gemini as agl
        pv = agl.PROMPT_VERSION
    except Exception:
        pv = None
    crop_spec = dict(meta["crop_spec"])
    crop_spec["letterbox"] = ("等比縮放（長邊到 640）後以灰 114 置中補邊成 640x640；"
                              "輸出框座標為 640 letterbox 像素，回原圖要先扣補邊再除縮放比")
    nc = len(CLASSES)
    doc = {
        "name": NAME,
        "classes": CLASSES,
        "imgsz": IMGSZ,
        "crop_spec": crop_spec,
        "input": {"name": "images", "shape": [1, 3, IMGSZ, IMGSZ], "dtype": "float32", "color": "RGB",
                  "scale": "/255（0～1）", "layout": "NCHW"},
        "output": {"name": "output0", "shape": [1, 4 + nc, 8400], "format":
                   "(1, 4+nc, 8400)：前 4 列是 cx, cy, w, h（640 letterbox 像素），後 nc 列是各類別分數（已 sigmoid，沒有 objectness）；"
                   "未做 NMS，推論端自行 conf 篩選＋NMS"},
        "conf_threshold": {"default": conf_all, "per_class": conf_by_class,
                           "note": "取自 val 的 F1 最佳點；val 沒有樣本的類別用 0.25。val 樣本少，僅供參考"},
        "iou_nms": IOU_NMS,
        "trained": t0.strftime("%Y-%m-%d"),
        "base_model": info.get("base"),
        "device": info.get("device"),
        "epochs_planned": info.get("epochs_planned"),
        "train_seconds": info.get("train_seconds"),
        "onnx_opset": ONNX_OPSET,
        "split_seed": split.get("seed"),
        "dataset": {"train_images": nimg["train"], "val_images": nimg["val"]},
        "metrics": metrics,
        "label_source": {"tool": "Gemini 自動標註（tools/vision/auto_label_gemini.py）",
                         "model": "gemini-3.5-flash", "prompt_version": pv,
                         "note": "標註未經人工逐框校正，指標是對自動標註的一致度"},
    }
    jdump(os.path.join(OUT_DIR, NAME + ".json"), doc)
    print("完成：", os.path.join(OUT_DIR, NAME + ".onnx"), flush=True)


if __name__ == "__main__":
    main()
