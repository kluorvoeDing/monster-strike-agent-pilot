#!/usr/bin/env python3
"""
任意 board_v*.onnx 在 v3 驗證集（ml_work/dataset_v3/{images,labels}/val）上逐類別評分，v2／v3 用同一份標準答案比。
只用 onnxruntime＋numpy（不用 ultralytics：11 類的 v2 模型對 12 類標註，ultralytics val 會對不上類別）。不碰手機、不花錢。

  python3 tools/vision/eval_onnx_v3.py --onnx assets/vision/board_v2.onnx
  python3 tools/vision/eval_onnx_v3.py --onnx assets/vision/board_v2.onnx ml_work/board_v3.onnx --by-device

類別依「名字」對應（模型的類別名單取自同名 .json 的 classes；v2 沒有 ally，ally 一欄記 None）。
每個類別：val 框數、提供這些框的 split_group 數與裝置數、AP50（101 點內插，同 ultralytics）、F1 最佳點的 P／R 與信心、conf 0.25 的 P／R。
平均：mAP50_shared＝v2 的 11 類裡 val 有框的類別；mAP50_all＝這個模型有、val 也有框的類別。
推論：照 ms/battle/detector.py（寬 750 → letterbox 640、灰 114、BILINEAR），argmax 類別＋分類別 NMS（iou 取模型 json 的 iou_nms），
每張最多 300 框、最低信心 0.001。結果寫 ml_work/eval_v3_<模型名>.json。
"""
import argparse
import json
import os
import sys
from collections import defaultdict
from typing import Any, Dict, List, Optional

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from onnx_board import OnnxBoard  # noqa: E402

DS = os.path.join(HERE, "ml_work", "dataset_v3")
CLASSES_V3 = ["boss", "enemy", "weakpoint", "move_panel", "warp", "block", "mine", "gravity", "shield", "damage_wall",
              "heart", "ally"]
SHARED = CLASSES_V3[:11]
IOU_T = 0.5
MAX_DET = 300
MIN_CONF = 0.001


def load_gt(ds: str) -> Dict[str, Any]:
    with open(os.path.join(ds, "split.json"), encoding="utf-8") as fh:
        sp = json.load(fh)["images"]
    out = {}
    d = os.path.join(ds, "labels", "val")
    for f in sorted(os.listdir(d)):
        if not f.endswith(".txt"):
            continue
        stem = f[:-4]
        boxes = []
        for ln in open(os.path.join(d, f)):
            t = ln.split()
            if len(t) == 5:
                c, cx, cy, w, h = int(t[0]), *map(float, t[1:])
                boxes.append((c, cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2))
        meta = sp.get(stem, {})
        out[stem] = {"boxes": boxes, "group": meta.get("group"), "dev": meta.get("dev"),
                     "img": os.path.join(ds, "images", "val", stem + ".jpg")}
    return out


def iou_mat(a: Any, b: Any) -> Any:
    x0 = np.maximum(a[:, None, 0], b[None, :, 0])
    y0 = np.maximum(a[:, None, 1], b[None, :, 1])
    x1 = np.minimum(a[:, None, 2], b[None, :, 2])
    y1 = np.minimum(a[:, None, 3], b[None, :, 3])
    inter = np.clip(x1 - x0, 0, None) * np.clip(y1 - y0, 0, None)
    aa = (a[:, 2] - a[:, 0]) * (a[:, 3] - a[:, 1])
    bb = (b[:, 2] - b[:, 0]) * (b[:, 3] - b[:, 1])
    return inter / (aa[:, None] + bb[None, :] - inter + 1e-12)


def compute_ap(recall: Any, precision: Any) -> float:
    """ultralytics.utils.metrics.compute_ap 同法（101 點內插）。"""
    mrec = np.concatenate(([0.0], recall, [1.0]))
    mpre = np.concatenate(([1.0], precision, [0.0]))
    mpre = np.flip(np.maximum.accumulate(np.flip(mpre)))
    x = np.linspace(0, 1, 101)
    return float(np.trapezoid(np.interp(x, mrec, mpre), x)) if hasattr(np, "trapezoid") else \
        float(np.trapz(np.interp(x, mrec, mpre), x))


def predict_all(model: OnnxBoard, gt: Dict[str, Any]) -> Dict[str, List[Any]]:
    preds: Dict[str, List[Any]] = {}
    for stem, g in gt.items():
        a = np.asarray(Image.open(g["img"]).convert("RGB"), dtype=np.uint8)
        # 照 detector：寬 750 的遊戲圖（val 圖就是 view.load 存的寬 750 JPEG）
        ds = model.detect(a, MIN_CONF)[:MAX_DET]
        preds[stem] = [(CLASSES_V3.index(d["cls"]), d["conf"], (d["x0"] + d["x1"]) / 2, d["y0"], d["x1"], d["y1"], d)
                       for d in ds if d["cls"] in CLASSES_V3]
    return preds


def score(gt: Dict[str, Any], preds: Dict[str, List[Any]], model_classes: List[str], stems: Optional[set] = None) -> Dict[str, Any]:
    per: Dict[str, Any] = {}
    for ci, cname in enumerate(CLASSES_V3):
        n_gt, groups, devs = 0, set(), set()
        recs = []      # (conf, tp)
        for stem, g in gt.items():
            if stems is not None and stem not in stems:
                continue
            gb = np.array([b[1:] for b in g["boxes"] if b[0] == ci], dtype=np.float64).reshape(-1, 4)
            if len(gb):
                n_gt += len(gb)
                groups.add(g["group"])
                devs.add(g["dev"])
            if cname not in model_classes:
                continue
            pp = sorted([p for p in preds[stem] if p[0] == ci], key=lambda p: -p[1])
            if not pp:
                continue
            pb = np.array([[p[6]["x0"], p[6]["y0"], p[6]["x1"], p[6]["y1"]] for p in pp], dtype=np.float64)
            used = np.zeros(len(gb), dtype=bool)
            M = iou_mat(pb, gb) if len(gb) else np.zeros((len(pb), 0))
            for k, p in enumerate(pp):
                tp = 0
                if M.shape[1]:
                    cand = np.where(~used, M[k], -1.0)
                    j = int(cand.argmax())
                    if cand[j] >= IOU_T:
                        used[j] = True
                        tp = 1
                recs.append((p[1], tp))
        row: Dict[str, Any] = {"val_boxes": n_gt, "val_groups": len(groups), "val_devices": len(devs),
                               "devices": sorted(d for d in devs if d)}
        if cname not in model_classes:
            row.update(AP50=None, P=None, R=None, conf_f1=None, P_at_025=None, R_at_025=None, note="模型沒有這個類別")
        elif n_gt == 0:
            row.update(AP50=None, P=None, R=None, conf_f1=None, P_at_025=None, R_at_025=None,
                       n_pred_025=sum(1 for c, _t in recs if c >= 0.25), note="val 沒有框")
        else:
            recs.sort(key=lambda r: -r[0])
            conf = np.array([r[0] for r in recs]) if recs else np.zeros(0)
            tp = np.cumsum([r[1] for r in recs]) if recs else np.zeros(0)
            fp = np.cumsum([1 - r[1] for r in recs]) if recs else np.zeros(0)
            rec = tp / n_gt if len(tp) else np.zeros(0)
            prec = tp / np.maximum(tp + fp, 1e-12) if len(tp) else np.zeros(0)
            ap = compute_ap(rec, prec) if len(rec) else 0.0
            if len(rec):
                f1 = 2 * prec * rec / np.maximum(prec + rec, 1e-12)
                k = int(f1.argmax())
                P, R, cf = float(prec[k]), float(rec[k]), float(conf[k])
                m = conf >= 0.25
                k2 = int(m.sum()) - 1
                P25, R25 = (float(prec[k2]), float(rec[k2])) if k2 >= 0 else (0.0, 0.0)
            else:
                P = R = cf = P25 = R25 = 0.0
            row.update(AP50=round(ap, 4), P=round(P, 4), R=round(R, 4), conf_f1=round(cf, 3),
                       P_at_025=round(P25, 4), R_at_025=round(R25, 4))
        per[cname] = row
    have = lambda names: [per[c]["AP50"] for c in names if per[c]["AP50"] is not None]   # noqa: E731
    sh, al = have(SHARED), have(CLASSES_V3)
    return {"images": len(gt) if stems is None else len(stems), "per_class": per,
            "mAP50_shared": round(sum(sh) / len(sh), 4) if sh else None, "n_shared": len(sh),
            "mAP50_all": round(sum(al) / len(al), 4) if al else None, "n_all": len(al)}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--onnx", nargs="+", required=True, help="一個或多個 onnx（同名 .json 要有 classes）")
    ap.add_argument("--data", default=DS, help="v3 資料集目錄（預設 ml_work/dataset_v3）")
    ap.add_argument("--by-device", action="store_true", help="另外算各裝置子集")
    ap.add_argument("--out-dir", default=os.path.join(HERE, "ml_work"))
    args = ap.parse_args()
    gt = load_gt(args.data)
    if not gt:
        sys.exit("v3 val 沒有標註（先跑 auto_label_gemini.py convert --version v3）")
    for path in args.onnx:
        path = os.path.abspath(path)
        model = OnnxBoard(path, threads=4)
        preds = predict_all(model, gt)
        res = {"onnx": os.path.relpath(path, HERE), "model_classes": model.classes, "iou_nms": model.iou,
               "data": os.path.relpath(args.data, HERE), "full": score(gt, preds, model.classes)}
        if args.by_device:
            by: Dict[str, set] = defaultdict(set)
            for s, g in gt.items():
                by[g["dev"]].add(s)
            res["by_device"] = {d: score(gt, preds, model.classes, ss) for d, ss in sorted(by.items(), key=lambda kv: str(kv[0]))}
        name = os.path.splitext(os.path.basename(path))[0]
        out = os.path.join(args.out_dir, f"eval_v3_{name}.json")
        with open(out, "w", encoding="utf-8") as fh:
            json.dump(res, fh, ensure_ascii=False, indent=1)
        f = res["full"]
        print(f"== {res['onnx']}（{len(model.classes)} 類）val {f['images']} 張　mAP50 共同11類 {f['mAP50_shared']}（{f['n_shared']} 類）"
              f"　全部 {f['mAP50_all']}（{f['n_all']} 類）→ {os.path.relpath(out, HERE)}")
        print(f"{'類別':<12}{'框':>5}{'組':>4}{'機':>3}{'AP50':>8}{'P':>7}{'R':>7}{'conf':>6}{'P@.25':>7}{'R@.25':>7}")
        for c, r in f["per_class"].items():
            fmt = lambda v: "   -" if v is None else f"{v:.3f}"   # noqa: E731
            print(f"{c:<12}{r['val_boxes']:>5}{r['val_groups']:>4}{r['val_devices']:>3}{fmt(r['AP50']):>8}{fmt(r['P']):>7}"
                  f"{fmt(r['R']):>7}{fmt(r['conf_f1']):>6}{fmt(r['P_at_025']):>7}{fmt(r['R_at_025']):>7}")
        if args.by_device:
            print("各裝置 mAP50（共同11類／全部）：",
                  {d: (v["mAP50_shared"], v["mAP50_all"], v["images"]) for d, v in res["by_device"].items()})


if __name__ == "__main__":
    main()
