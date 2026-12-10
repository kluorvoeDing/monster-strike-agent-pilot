#!/usr/bin/env python3
"""訓練 board_v1 偵測模型（YOLO 8 類），驗證、匯出 ONNX 並寫說明檔。

用法（必須用隔離環境）：
    .venv-ml/bin/python tools/vision/train_yolo.py [--epochs 60] [--skip-train]

輸出：
    ml_work/runs/board_v1/weights/best.pt   訓練權重（不進版控）
    ml_work/metrics.json                    驗證指標
    assets/vision/board_v1.onnx             推論模型
    assets/vision/board_v1.json             模型說明（類別、前處理、輸出格式、門檻、指標）

v2（11 類；先 python3 tools/vision/auto_label_gemini.py convert --version v2 產生 ml_work/dataset_v2）：
    .venv-ml/bin/python tools/vision/train_yolo.py --version v2                 訓練（yolo11n.pt、imgsz 640、65 epochs、patience 15、MPS）＋驗證＋匯出
    .venv-ml/bin/python tools/vision/train_yolo.py --version v2 --skip-train    只重做驗證／匯出（用現有 best.pt）
    .venv-ml/bin/python tools/vision/train_yolo.py --version v2 --eval-only     只在 v2 驗證集上評估 v2（含 main16pm／ipad 子集）與 board_v1，不匯出
  輸出：ml_work/runs/board_v2/、ml_work/metrics_v2.json、assets/vision/board_v2.onnx、assets/vision/board_v2.json
  board_v1 比較：v2 驗證集（沿用 v1 的 val）濾成只剩 0～7 類的 8 類視圖（ml_work/dataset_v2/_views/v1cmp），v1、v2 各比一次；
  v2 的 0～7 類指標取自它自己 11 類驗證的同類別 AP（逐類別，不受新增類別影響），平均只算 val 有樣本的類別。
  裝置子集：依 split.json 的 dev 欄寫 val_main16pm.txt／val_ipad.txt 影像清單與 yaml，各出一份指標。

v3（12 類＝v2＋ally；先 python3 tools/vision/auto_label_gemini.py convert --version v3 產生 ml_work/dataset_v3）：
    .venv-ml/bin/python tools/vision/train_yolo.py --version v3                 訓練（同 v2 參數）＋驗證＋匯出
    .venv-ml/bin/python tools/vision/train_yolo.py --version v3 --eval-only     只驗證
  輸出：ml_work/runs/board_v3/、ml_work/metrics_v3.json、ml_work/board_v3.onnx、ml_work/board_v3.json（不寫 assets/）。
  開訓前會檢查：12 類、每張圖都有 label、holdout_groups.json 的房間全部在 val。
  v2 vs v3 同一份 v3 val 比較：python3 tools/vision/eval_onnx_v3.py --onnx assets/vision/board_v2.onnx ml_work/board_v3.onnx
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


def main_v1(args):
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


# =====================================================================================================================
# v2（11 類）。上面 v1 的流程不動。
# =====================================================================================================================
CLASSES_V2 = CLASSES + ["shield", "damage_wall", "heart"]
NAME_V2 = "board_v2"
DATASET_V2 = os.path.join(WORK, "dataset_v2")
VIEWS = os.path.join(DATASET_V2, "_views")
RAW_V2 = os.path.join(WORK, "labels_raw_v2")
MIN_VAL_INST = 10          # unreliable 規則：val 樣本數少於這個，指標不可信
MIN_RECALL = 0.30          # unreliable 規則：樣本夠但召回率低於這個（模型實質看不到）
MIN_AP50 = 0.50            # unreliable 規則：樣本夠但 mAP50 低於這個
DEVICES = ("main16pm", "ipad")
V1_WEIGHTS = os.path.join(RUNS, "board_v1", "weights", "best.pt")


def label_path(img):
    d, f = os.path.split(img)
    return os.path.join(d.replace(os.sep + "images" + os.sep, os.sep + "labels" + os.sep), os.path.splitext(f)[0] + ".txt")


def count_instances(imgs, nc):
    cnt = [0] * nc
    for im in imgs:
        lp = label_path(im)
        if not os.path.exists(lp):
            continue
        with open(lp) as fh:
            for ln in fh:
                t = ln.split()
                if t:
                    cnt[int(t[0])] += 1
    return cnt


def check_dataset_v2():
    """沒標註的圖會被 ultralytics 當背景（不會報錯）→ 圖和 label 檔數不一致就停。"""
    for sp in ("train", "val"):
        di, dl = os.path.join(DATASET_V2, "images", sp), os.path.join(DATASET_V2, "labels", sp)
        if not os.path.isdir(di) or not os.path.isdir(dl):
            sys.exit(f"找不到 {di}：先跑 python3 tools/vision/auto_label_gemini.py convert --version v2")
        ni = len([f for f in os.listdir(di) if f.lower().endswith((".jpg", ".png"))])
        nl = len([f for f in os.listdir(dl) if f.endswith(".txt")])
        if nl < ni:
            sys.exit(f"{sp}：圖 {ni} 張但 label 檔只有 {nl} 個（有圖沒標註）。先把全部標完再 convert，否則未標的圖會被當成背景")
    with open(os.path.join(DATASET_V2, "data.yaml"), encoding="utf-8") as fh:
        if "nc: 11" not in fh.read():
            sys.exit("data.yaml 不是 11 類")


def val_lists():
    """依 split.json 的 dev 欄：全部 val、各裝置 val 的影像清單（絕對路徑）。"""
    with open(os.path.join(DATASET_V2, "split.json"), encoding="utf-8") as fh:
        sp = json.load(fh)["images"]
    out = {"full": [], **{d: [] for d in DEVICES}}
    for stem, r in sorted(sp.items()):
        if r["split"] != "val":
            continue
        img = os.path.join(DATASET_V2, "images", "val", stem + ".jpg")
        out["full"].append(img)
        if r.get("dev") in DEVICES:
            out[r["dev"]].append(img)
    return out


def write_yaml(path, names, val_ref, train_ref="images/train", root=DATASET_V2):
    body = "\n".join(f"  {i}: {n}" for i, n in enumerate(names))
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(f'path: "{root}"\ntrain: {train_ref}\nval: {val_ref}\nnc: {len(names)}\nnames:\n{body}\n')


def build_views(lists):
    """v2 11 類各裝置 yaml（txt 清單）＋ v1 比較用 8 類視圖（label 濾掉 8～10；圖複製一份，label 路徑才對得上）。回 {名稱: (yaml, 影像清單, nc)}。"""
    os.makedirs(VIEWS, exist_ok=True)
    views = {}
    for key, imgs in lists.items():
        if not imgs:
            continue
        txt = os.path.join(VIEWS, f"val_{key}.txt")
        with open(txt, "w") as fh:
            fh.write("\n".join(imgs) + "\n")
        y = os.path.join(VIEWS, f"v2_{key}.yaml")
        write_yaml(y, CLASSES_V2, txt)
        views[f"v2:{key}"] = (y, imgs, 11)
    v1d = os.path.join(VIEWS, "v1cmp")
    shutil.rmtree(v1d, ignore_errors=True)
    for sub in ("images/val", "labels/val"):
        os.makedirs(os.path.join(v1d, sub))
    cmp_imgs = {}
    for key, imgs in lists.items():
        cmp_imgs[key] = []
        for im in imgs:
            stem = os.path.splitext(os.path.basename(im))[0]
            dst = os.path.join(v1d, "images", "val", stem + ".jpg")
            if not os.path.exists(dst):
                shutil.copyfile(im, dst)
                lp = label_path(im)
                keep = []
                if os.path.exists(lp):
                    with open(lp) as fh:
                        keep = [ln for ln in fh.read().splitlines() if ln.strip() and int(ln.split()[0]) < 8]
                with open(os.path.join(v1d, "labels", "val", stem + ".txt"), "w") as fh:
                    fh.write("\n".join(keep) + ("\n" if keep else ""))
            cmp_imgs[key].append(dst)
    for key, imgs in cmp_imgs.items():
        if not imgs:
            continue
        txt = os.path.join(VIEWS, f"v1cmp_{key}.txt")
        with open(txt, "w") as fh:
            fh.write("\n".join(imgs) + "\n")
        y = os.path.join(VIEWS, f"v1cmp_{key}.yaml")
        write_yaml(y, CLASSES, txt, train_ref=txt, root=v1d)
        views[f"v1cmp:{key}"] = (y, imgs, 8)
    return views


def evaluate(YOLO, weights, yaml, imgs, names, device):
    """回 {mAP50, mAP50-95, images, per_class{instances, precision, recall, mAP50, mAP50-95}, conf（F1 最佳）}。"""
    import numpy as np
    model = YOLO(weights)
    res = model.val(data=yaml, imgsz=IMGSZ, batch=16, device=device, plots=False, verbose=False,
                    project=RUNS, name="_eval_tmp", exist_ok=True)
    box = res.box
    nval = count_instances(imgs, len(names))
    idx = list(box.ap_class_index)
    per, conf = {}, {}
    try:
        px, f1 = np.asarray(box.px), np.asarray(box.f1_curve)
    except Exception:
        px = f1 = None
    for i, c in enumerate(names):
        if nval[i] == 0 or i not in idx:
            per[c] = {"instances": nval[i], "precision": None, "recall": None, "mAP50": None, "mAP50-95": None}
            conf[c] = DEFAULT_CONF
            continue
        k = idx.index(i)
        per[c] = {"instances": nval[i], "precision": round(float(box.p[k]), 4), "recall": round(float(box.r[k]), 4),
                  "mAP50": round(float(box.ap50[k]), 4), "mAP50-95": round(float(box.ap[k]), 4)}
        conf[c] = round(float(px[int(f1[k].argmax())]), 3) if px is not None and f1[k].max() > 0 else DEFAULT_CONF
    have = [v for v in per.values() if v["mAP50"] is not None]
    mean = lambda key: round(sum(v[key] for v in have) / len(have), 4) if have else None   # noqa: E731
    return {"images": len(imgs), "classes_with_val": len(have), "mAP50": mean("mAP50"), "mAP50-95": mean("mAP50-95"),
            "per_class": per, "conf": conf,
            "conf_all": (round(float(px[int(f1.mean(0).argmax())]), 3) if px is not None else DEFAULT_CONF) or DEFAULT_CONF}


def unreliable_rule(per):
    """val 樣本 <MIN_VAL_INST、或樣本夠但召回 <MIN_RECALL／mAP50 <MIN_AP50 的類別；mine 沿用 v1 結論一律列入（v1 召回 0）。"""
    out = {}
    for c, v in per.items():
        n = v["instances"]
        if n < MIN_VAL_INST:
            out[c] = f"val 只有 {n} 個框（< {MIN_VAL_INST}），指標不可信"
        elif v["recall"] is not None and v["recall"] < MIN_RECALL:
            out[c] = f"val 召回率 {v['recall']}（< {MIN_RECALL}），模型幾乎看不到"
        elif v["mAP50"] is not None and v["mAP50"] < MIN_AP50:
            out[c] = f"val mAP50 {v['mAP50']}（< {MIN_AP50}）"
        elif v["recall"] is None or v["mAP50"] is None:
            out[c] = "val 有樣本但模型沒有對這個類別產生可評估的結果（召回／mAP50 為 None）"
    if "mine" not in out:
        out["mine"] = "board_v1 時召回率 0、Gemini 自動標註多為誤標；v2 沿用保守處理，預設不輸出（要用先看 val 指標）"
    return out


def main_v2(args):
    os.makedirs(WORK, exist_ok=True)
    os.chdir(WORK)
    check_dataset_v2()
    from ultralytics import YOLO
    import torch

    best = os.path.join(RUNS, NAME_V2, "weights", "best.pt")
    info_path = os.path.join(WORK, "train_info_v2.json")
    t0 = datetime.datetime.now()
    info = {"base": "yolo11n.pt", "device": None, "epochs_planned": args.epochs}
    if not (args.skip_train or args.eval_only):
        device = "mps" if torch.backends.mps.is_available() else "cpu"
        epochs = args.epochs if device == "mps" else min(args.epochs, 40)
        for dev_try in (device, "cpu"):
            try:
                model = YOLO("yolo11n.pt")
                model.train(data=os.path.join(DATASET_V2, "data.yaml"), imgsz=IMGSZ, epochs=epochs, patience=15, batch=16,
                            device=dev_try, project=RUNS, name=NAME_V2, exist_ok=True, seed=SEED, deterministic=True,
                            workers=2, fliplr=0.0, flipud=0.0, degrees=0.0, mosaic=1.0, plots=False, verbose=True)
                device = dev_try
                break
            except Exception as e:
                if dev_try == "cpu":
                    raise
                print(f"!! MPS 訓練失敗（{type(e).__name__}: {e}），退回 cpu", flush=True)
                epochs = min(epochs, 40)
        info.update(device=device, epochs_planned=epochs,
                    train_seconds=round((datetime.datetime.now() - t0).total_seconds(), 1))
        jdump(info_path, info)
    elif os.path.exists(info_path):
        with open(info_path, encoding="utf-8") as fh:
            info = json.load(fh)
    if not os.path.exists(best):
        sys.exit(f"找不到 {best}")
    vdev = info.get("device") or "cpu"

    lists = val_lists()
    views = build_views(lists)
    report = {"dataset": {k: len(v) for k, v in lists.items()}}
    # ---- v2（11 類）：全部 val、各裝置 ----
    v2m = {}
    for key in ("full",) + DEVICES:
        if f"v2:{key}" in views:
            y, imgs, _ = views[f"v2:{key}"]
            v2m[key] = evaluate(YOLO, best, y, imgs, CLASSES_V2, vdev)
            print(f"[v2 {key}] images={v2m[key]['images']} mAP50={v2m[key]['mAP50']}", flush=True)
    report["v2"] = v2m
    # v2 的 0～7 類（逐類別 AP 取自 11 類驗證）
    report["v2_first8"] = {k: {"mAP50": _mean_first8(v, "mAP50"), "mAP50-95": _mean_first8(v, "mAP50-95")} for k, v in v2m.items()}
    # ---- board_v1 在同一驗證集（8 類視圖）----
    v1w = V1_WEIGHTS if os.path.exists(V1_WEIGHTS) else os.path.join(OUT_DIR, "board_v1.onnx")
    v1m = {}
    for key in ("full",) + DEVICES:
        if f"v1cmp:{key}" in views:
            y, imgs, _ = views[f"v1cmp:{key}"]
            v1m[key] = evaluate(YOLO, v1w, y, imgs, CLASSES, vdev)
            print(f"[v1 {key}] images={v1m[key]['images']} mAP50={v1m[key]['mAP50']}", flush=True)
    report["v1_on_v2_val"] = v1m
    jdump(os.path.join(WORK, "metrics_v2.json"), report)
    if args.eval_only:
        print("（--eval-only：不匯出）", flush=True)
        return

    # ---- 匯出 ONNX ----
    model = YOLO(best)
    onnx_path = model.export(format="onnx", imgsz=IMGSZ, opset=ONNX_OPSET, simplify=True, dynamic=False,
                             nms=False, half=False, device="cpu")
    os.makedirs(OUT_DIR, exist_ok=True)
    shutil.copyfile(onnx_path, os.path.join(OUT_DIR, NAME_V2 + ".onnx"))

    # ---- 說明檔 ----
    with open(os.path.join(DATASET_V2, "manifest.json"), encoding="utf-8") as fh:
        man = json.load(fh)
    models = {}
    pv = None
    if os.path.isdir(RAW_V2):
        for f in os.listdir(RAW_V2):
            if f.endswith(".json"):
                try:
                    with open(os.path.join(RAW_V2, f), encoding="utf-8") as fh:
                        r = json.load(fh)
                except ValueError:
                    continue
                models[r.get("model")] = models.get(r.get("model"), 0) + 1
                pv = r.get("prompt_version", pv)
    nimg = {sp: len(os.listdir(os.path.join(DATASET_V2, "images", sp))) for sp in ("train", "val")}
    full = v2m["full"]
    nc = len(CLASSES_V2)
    crop_spec = dict(man["crop_spec"])
    crop_spec["letterbox"] = ("等比縮放（長邊到 640）後以灰 114 置中補邊成 640x640；"
                              "輸出框座標為 640 letterbox 像素，回原圖要先扣補邊再除縮放比")
    doc = {
        "name": NAME_V2, "classes": CLASSES_V2, "imgsz": IMGSZ, "crop_spec": crop_spec,
        "input": {"name": "images", "shape": [1, 3, IMGSZ, IMGSZ], "dtype": "float32", "color": "RGB",
                  "scale": "/255（0～1）", "layout": "NCHW"},
        "output": {"name": "output0", "shape": [1, 4 + nc, 8400], "format":
                   f"(1, 4+nc, 8400)：前 4 列是 cx, cy, w, h（640 letterbox 像素），後 {nc} 列是各類別分數（已 sigmoid，沒有 objectness）；"
                   "未做 NMS，推論端自行 conf 篩選＋NMS"},
        "conf_threshold": {"default": full["conf_all"], "per_class": full["conf"],
                           "note": "取自 val 的 F1 最佳點；val 沒有樣本的類別用 0.25。val 樣本少，僅供參考"},
        "iou_nms": IOU_NMS, "trained": t0.strftime("%Y-%m-%d"), "base_model": info.get("base"), "device": info.get("device"),
        "epochs_planned": info.get("epochs_planned"), "train_seconds": info.get("train_seconds"), "onnx_opset": ONNX_OPSET,
        "split_seed": man.get("seed"),
        "dataset": {"train_images": nimg["train"], "val_images": nimg["val"], "by_dev_val": report["dataset"],
                    "manifest_split_rule": man.get("split_rule")},
        "metrics": {"mAP50": full["mAP50"], "mAP50-95": full["mAP50-95"], "val_images": full["images"],
                    "classes_with_val_samples": full["classes_with_val"], "per_class": full["per_class"],
                    "by_device": {d: {"val_images": v2m[d]["images"], "mAP50": v2m[d]["mAP50"], "mAP50-95": v2m[d]["mAP50-95"],
                                      "per_class": v2m[d]["per_class"]} for d in DEVICES if d in v2m}},
        "vs_board_v1": {"note": "同一個 v2 驗證集（濾成 0～7 類）；v2 數字取自 11 類驗證的前 8 類，平均只算 val 有樣本的類別。注意：v2 的 gravity 標註定義比 v1 嚴，v1 在 v2 標註上的 gravity 分數可能偏低，照實列出未調整",
                        "v1": {k: {"val_images": v["images"], "mAP50": v["mAP50"], "mAP50-95": v["mAP50-95"],
                                   "per_class": v["per_class"]} for k, v in v1m.items()},
                        "v2_first8": report["v2_first8"]},
        "unreliable_classes": unreliable_rule(full["per_class"]),
        "label_source": {"tool": "Gemini 自動標註（tools/vision/auto_label_gemini.py --version v2）",
                         "model": sorted(m for m in models if m) if models else None, "images_per_model": models,
                         "prompt_version": pv,
                         "note": "標註未經人工逐框校正，指標是對自動標註的一致度"},
    }
    jdump(os.path.join(OUT_DIR, NAME_V2 + ".json"), doc)
    print("完成：", os.path.join(OUT_DIR, NAME_V2 + ".onnx"), flush=True)


def _mean_first8(m, key):
    vals = [v[key] for c, v in m["per_class"].items() if c in CLASSES and v[key] is not None]
    return round(sum(vals) / len(vals), 4) if vals else None


# =====================================================================================================================
# v3（12 類＝v2＋ally，2026-12-10）。上面 v1／v2 的流程不動。輸出只寫 ml_work/（不寫 assets/：要上線由人工審過再複製）。
# =====================================================================================================================
CLASSES_V3 = CLASSES_V2 + ["ally"]
NAME_V3 = "board_v3"
DATASET_V3 = os.path.join(WORK, "dataset_v3")
RAW_V3 = os.path.join(WORK, "labels_raw_v3")
OUT_V3 = WORK                       # ml_work/board_v3.onnx、ml_work/board_v3.json


def check_dataset_v3():
    for sp in ("train", "val"):
        di, dl = os.path.join(DATASET_V3, "images", sp), os.path.join(DATASET_V3, "labels", sp)
        if not os.path.isdir(di) or not os.path.isdir(dl):
            sys.exit(f"找不到 {di}：先跑 python3 tools/vision/auto_label_gemini.py convert --version v3")
        ni = len([f for f in os.listdir(di) if f.lower().endswith((".jpg", ".png"))])
        nl = len([f for f in os.listdir(dl) if f.endswith(".txt")])
        if nl < ni:
            sys.exit(f"{sp}：圖 {ni} 張但 label 檔只有 {nl} 個（有圖沒標註）")
    with open(os.path.join(DATASET_V3, "data.yaml"), encoding="utf-8") as fh:
        if "nc: 12" not in fh.read():
            sys.exit("data.yaml 不是 12 類")
    hp = os.path.join(DATASET_V3, "holdout_groups.json")
    with open(hp, encoding="utf-8") as fh:
        hold = set(json.load(fh)["groups"])
    with open(os.path.join(DATASET_V3, "split.json"), encoding="utf-8") as fh:
        sp = json.load(fh)["images"]
    bad = [k for k, v in sp.items() if v["group"] in hold and v["split"] != "val"]
    if bad:
        sys.exit(f"保留房間的圖在 train（洩漏）：{bad[:5]}")


def _unreliable_v3(per):
    """同 unreliable_rule，但 v3 的 mine 有實際標註（聖誕女王關綠色地雷），不再無條件列入；只照樣本數／召回／mAP50 判斷。"""
    out = unreliable_rule(per)
    if out.get("mine", "").startswith("board_v1"):
        del out["mine"]
    return out


def main_v3(args):
    """v3 訓練＋驗證＋匯出到 ml_work/（不碰 assets/）。v2 vs v3 同一份 val 比較用 tools/vision/eval_onnx_v3.py。"""
    os.makedirs(WORK, exist_ok=True)
    os.chdir(WORK)
    check_dataset_v3()
    from ultralytics import YOLO
    import torch

    best = os.path.join(RUNS, NAME_V3, "weights", "best.pt")
    info_path = os.path.join(WORK, "train_info_v3.json")
    t0 = datetime.datetime.now()
    info = {"base": "yolo11n.pt", "device": None, "epochs_planned": args.epochs}
    if not (args.skip_train or args.eval_only):
        device = "mps" if torch.backends.mps.is_available() else "cpu"
        epochs = args.epochs if device == "mps" else min(args.epochs, 40)
        for dev_try in (device, "cpu"):
            try:
                model = YOLO("yolo11n.pt")
                model.train(data=os.path.join(DATASET_V3, "data.yaml"), imgsz=IMGSZ, epochs=epochs, patience=15, batch=16,
                            device=dev_try, project=RUNS, name=NAME_V3, exist_ok=True, seed=SEED, deterministic=True,
                            workers=2, fliplr=0.0, flipud=0.0, degrees=0.0, mosaic=1.0, plots=False, verbose=True)
                device = dev_try
                break
            except Exception as e:
                if dev_try == "cpu":
                    raise
                print(f"!! MPS 訓練失敗（{type(e).__name__}: {e}），退回 cpu", flush=True)
                epochs = min(epochs, 40)
        info.update(device=device, epochs_planned=epochs,
                    train_seconds=round((datetime.datetime.now() - t0).total_seconds(), 1))
        jdump(info_path, info)
    elif os.path.exists(info_path):
        with open(info_path, encoding="utf-8") as fh:
            info = json.load(fh)
    if not os.path.exists(best):
        sys.exit(f"找不到 {best}")
    vdev = info.get("device") or "cpu"
    full = evaluate(YOLO, best, os.path.join(DATASET_V3, "data.yaml"),
                    [os.path.join(DATASET_V3, "images", "val", f) for f in sorted(os.listdir(os.path.join(DATASET_V3, "images", "val")))],
                    CLASSES_V3, vdev)
    print(f"[v3 full] images={full['images']} mAP50={full['mAP50']}", flush=True)
    jdump(os.path.join(WORK, "metrics_v3.json"), {"v3": {"full": full}})
    if args.eval_only:
        print("（--eval-only：不匯出）", flush=True)
        return
    model = YOLO(best)
    onnx_path = model.export(format="onnx", imgsz=IMGSZ, opset=ONNX_OPSET, simplify=True, dynamic=False,
                             nms=False, half=False, device="cpu")
    shutil.copyfile(onnx_path, os.path.join(OUT_V3, NAME_V3 + ".onnx"))
    with open(os.path.join(DATASET_V3, "manifest.json"), encoding="utf-8") as fh:
        man = json.load(fh)
    models, pv = {}, None
    if os.path.isdir(RAW_V3):
        for f in os.listdir(RAW_V3):
            if f.endswith(".json"):
                try:
                    with open(os.path.join(RAW_V3, f), encoding="utf-8") as fh:
                        r = json.load(fh)
                except ValueError:
                    continue
                models[r.get("model")] = models.get(r.get("model"), 0) + 1
                pv = r.get("prompt_version", pv)
    nimg = {sp: len(os.listdir(os.path.join(DATASET_V3, "images", sp))) for sp in ("train", "val")}
    nc = len(CLASSES_V3)
    crop_spec = dict(man["crop_spec"])
    crop_spec["letterbox"] = ("等比縮放（長邊到 640）後以灰 114 置中補邊成 640x640；"
                              "輸出框座標為 640 letterbox 像素，回原圖要先扣補邊再除縮放比")
    doc = {
        "name": NAME_V3, "classes": CLASSES_V3, "imgsz": IMGSZ, "crop_spec": crop_spec,
        "input": {"name": "images", "shape": [1, 3, IMGSZ, IMGSZ], "dtype": "float32", "color": "RGB",
                  "scale": "/255（0～1）", "layout": "NCHW"},
        "output": {"name": "output0", "shape": [1, 4 + nc, 8400], "format":
                   f"(1, 4+nc, 8400)：前 4 列是 cx, cy, w, h（640 letterbox 像素），後 {nc} 列是各類別分數（已 sigmoid，沒有 objectness）；"
                   "未做 NMS，推論端自行 conf 篩選＋NMS"},
        "conf_threshold": {"default": full["conf_all"], "per_class": full["conf"],
                           "note": "取自 val 的 F1 最佳點；val 沒有樣本的類別用 0.25"},
        "iou_nms": IOU_NMS, "trained": t0.strftime("%Y-%m-%d"), "base_model": info.get("base"), "device": info.get("device"),
        "epochs_planned": info.get("epochs_planned"), "train_seconds": info.get("train_seconds"), "onnx_opset": ONNX_OPSET,
        "dataset": {"train_images": nimg["train"], "val_images": nimg["val"], "manifest_split_rule": man.get("split_rule"),
                    "holdout_groups": "ml_work/dataset_v3/holdout_groups.json（全部在 val）"},
        "metrics": {"mAP50": full["mAP50"], "mAP50-95": full["mAP50-95"], "val_images": full["images"],
                    "classes_with_val_samples": full["classes_with_val"], "per_class": full["per_class"]},
        "unreliable_classes": _unreliable_v3(full["per_class"]),
        "label_source": {"tool": "Gemini 自動標註（tools/vision/auto_label_gemini.py --version v3）",
                         "model": sorted(m for m in models if m) if models else None, "images_per_model": models,
                         "prompt_version": pv, "note": "標註未經人工逐框校正，指標是對自動標註的一致度"},
        "note": "只輸出到 ml_work/；上線（複製到 assets/vision/、改 detector 預設）要另外審",
    }
    jdump(os.path.join(OUT_V3, NAME_V3 + ".json"), doc)
    print("完成：", os.path.join(OUT_V3, NAME_V3 + ".onnx"), flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--version", choices=["v1", "v2", "v3"], default="v1",
                    help="v2＝11 類；v3＝12 類（ally，輸出只到 ml_work/）（見檔頭說明）；預設 v1，行為不變")
    ap.add_argument("--epochs", type=int, default=None, help="預設 v1 60、v2 65")
    ap.add_argument("--skip-train", action="store_true", help="只重做驗證／匯出（用現有 best.pt）")
    ap.add_argument("--eval-only", action="store_true", help="v2：只評估 v2 與 board_v1（含裝置子集），不匯出")
    args = ap.parse_args()
    if args.version == "v3":
        args.epochs = args.epochs or 65
        main_v3(args)
    elif args.version == "v2":
        args.epochs = args.epochs or 65
        main_v2(args)
    else:
        args.epochs = args.epochs or 60
        main_v1(args)


if __name__ == "__main__":
    main()
