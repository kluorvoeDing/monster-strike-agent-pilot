"""
訓練 hud_v1（戰鬥隊伍列四張卡的雙頭小 CNN）→ 匯出 assets/vision/hud_v1.onnx＋hud_v1.json（2026-12-13）。只讀圖、不碰手機、不呼叫 API。

資料：ml_work/hud/manifest.jsonl（128x128 裁切、split 已依 split_group 切好，這裡不重切）；標籤一律走
tools/vision/hud_labels.final_labels（有 gemini_turn／gemini_ss 就優先用；None＝那個頭不算 loss）。
manifest 之後併入 Gemini 標籤時，同一支直接重跑即可。

用法：
  .venv-ml/bin/python tools/vision/train_hud.py                 # 預設：最多 5 分鐘／60 epoch，MPS
  .venv-ml/bin/python tools/vision/train_hud.py --minutes 3 --epochs 40
  .venv-ml/bin/python tools/vision/train_hud.py --out /tmp/hud_try   # 輸出到別處（不蓋 assets/vision）

做法：
- 輸入：裁切 BILINEAR 縮成 SIZE（96）x96 RGB；(x/255−MEAN)/STD。執行期（ms/battle/hud.py）同樣路徑（含 JPEG q85 重存）。
- 增強（全在裝置上做張量運算）：整數平移 x ±2、y ±1 px（96 尺度；浮起 12 遊戲 px≈6.5 px，垂直位置就是訊號）、亮度／對比／
  飽和度、每個色版 ±4% 增益（相當於很小的色相偏移；白字／黃字 OK、紅圈的顏色就是 ss 的訊號，不能強）、少量雜訊。不水平翻轉。
- 抽樣：依 (turn, ss) 組合加權（權重＝組合數^−POW），7000 多張 idle+none 不會蓋掉 active+ok2、thinking+ok2、armed。
- 模型選擇與門檻校準只看 val；test 只報告。
"""
import argparse
import datetime
import io
import json
import os
import subprocess
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, Optional, Tuple

HERE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path[:0] = [HERE, os.path.join(HERE, "tools", "vision")]

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

import hud_labels as L  # noqa: E402

SIZE = 96
MEAN = (0.5, 0.5, 0.5)
STD = (0.25, 0.25, 0.25)
POW = 0.7
JPEG_Q = 85
TURNS, SSS = L.TURNS, L.SSS
FX = os.path.join(HERE, "tools", "fixtures")
STRAT = (("active", "ok1"), ("active", "ok2"), ("thinking", "ok1"), ("thinking", "ok2"), (None, "armed"))


# ---------------- 資料 ----------------
def load_img(crop: str) -> Any:
    im = Image.open(os.path.join(HERE, crop)).convert("RGB")
    return np.asarray(im.resize((SIZE, SIZE), Image.BILINEAR), dtype=np.uint8)


def load_data(rows: List[Dict[str, Any]]) -> Tuple[Any, Any, Any]:
    with ThreadPoolExecutor(8) as ex:
        imgs = np.stack(list(ex.map(load_img, [r["crop"] for r in rows], chunksize=64)))
    labs = [L.final_labels(r) for r in rows]
    yt = np.array([TURNS.index(t) if t else -1 for t, _ in labs], dtype=np.int64)
    ys = np.array([SSS.index(s) if s else -1 for _, s in labs], dtype=np.int64)
    return imgs, yt, ys


# ---------------- 模型 ----------------
def build_model() -> Any:
    import torch.nn as nn

    def blk(i: int, o: int) -> List[Any]:
        return [nn.Conv2d(i, o, 3, padding=1, bias=False), nn.BatchNorm2d(o), nn.ReLU(inplace=True)]

    class HudNet(nn.Module):
        def __init__(self) -> None:
            super().__init__()
            self.features = nn.Sequential(
                nn.Conv2d(3, 16, 3, stride=2, padding=1, bias=False), nn.BatchNorm2d(16), nn.ReLU(inplace=True),   # 48
                *blk(16, 24), nn.MaxPool2d(2),           # 24
                *blk(24, 48), nn.MaxPool2d(2),           # 12
                *blk(48, 64), nn.MaxPool2d(2))           # 6（保留空間位置：浮起是「在哪個高度」）
            self.fc = nn.Sequential(nn.Flatten(), nn.Dropout(0.2), nn.Linear(64 * (SIZE // 16) ** 2, 128), nn.ReLU(inplace=True))
            self.turn = nn.Linear(128, len(TURNS))
            self.ss = nn.Linear(128, len(SSS))

        def forward(self, x: Any) -> Tuple[Any, Any]:
            h = self.fc(self.features(x))
            return self.turn(h), self.ss(h)

    return HudNet()


def augment(x: Any, torch: Any, F: Any) -> Any:
    """x：B×3×N×N，0～1。"""
    B, N = x.shape[0], x.shape[-1]
    dev = x.device
    dx = torch.randint(-2, 3, (B,), device=dev).float()
    dy = torch.randint(-1, 2, (B,), device=dev).float()
    theta = torch.zeros(B, 2, 3, device=dev)
    theta[:, 0, 0] = 1
    theta[:, 1, 1] = 1
    theta[:, 0, 2] = -2 * dx / N
    theta[:, 1, 2] = -2 * dy / N
    grid = F.affine_grid(theta, list(x.shape), align_corners=False)
    x = F.grid_sample(x, grid, mode="nearest", padding_mode="border", align_corners=False)
    r = lambda lo, hi, *s: torch.empty(B, *s, device=dev).uniform_(lo, hi)
    x = x * r(0.75, 1.25, 1, 1, 1)
    m = x.mean(dim=(1, 2, 3), keepdim=True)
    x = (x - m) * r(0.8, 1.2, 1, 1, 1) + m
    g = x.mean(dim=1, keepdim=True)
    x = (x - g) * r(0.85, 1.15, 1, 1, 1) + g
    x = x * r(0.96, 1.04, 3, 1, 1)
    noise = (torch.rand(B, 1, 1, 1, device=dev) < 0.5).float() * 0.015
    x = x + torch.randn_like(x) * noise
    return x.clamp(0, 1)


# ---------------- 評估 ----------------
def softmax(z: Any) -> Any:
    z = z - z.max(axis=1, keepdims=True)
    e = np.exp(z)
    return e / e.sum(axis=1, keepdims=True)


def head_metrics(y: Any, p: Any, classes: Tuple[str, ...]) -> Dict[str, Any]:
    m = y >= 0
    y, pr = y[m], p[m].argmax(1)
    K = len(classes)
    cm = np.zeros((K, K), dtype=int)
    for a, b in zip(y, pr):
        cm[a, b] += 1
    f1s, per = [], {}
    for k in range(K):
        tp, fp, fn = cm[k, k], cm[:, k].sum() - cm[k, k], cm[k, :].sum() - cm[k, k]
        prec = tp / (tp + fp) if tp + fp else 0.0
        rec = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
        if cm[k, :].sum():
            f1s.append(f1)
        per[classes[k]] = {"n": int(cm[k, :].sum()), "precision": round(prec, 4), "recall": round(rec, 4), "f1": round(f1, 4)}
    return {"n": int(m.sum()), "accuracy": round(float((y == pr).mean()) if len(y) else 0.0, 4),
            "macro_f1": round(float(np.mean(f1s)) if f1s else 0.0, 4), "per_class": per,
            "confusion": {"rows_true_cols_pred": list(classes), "matrix": cm.tolist()}}


def strat_metrics(yt: Any, ys: Any, pt: Any, ps: Any) -> Dict[str, Any]:
    """組合的 precision／recall（兩個頭都用 argmax；兩個頭都有標籤的列才算；armed 只看 ss 頭）。"""
    out = {}
    at, as_ = pt.argmax(1), ps.argmax(1)
    for t, s in STRAT:
        si = SSS.index(s)
        if t is None:
            m = ys >= 0
            truth, pred = (ys == si) & m, (as_ == si) & m
        else:
            ti = TURNS.index(t)
            m = (yt >= 0) & (ys >= 0)
            truth, pred = (yt == ti) & (ys == si) & m, (at == ti) & (as_ == si) & m
        tp = int((truth & pred).sum())
        out[f"{t or 'any'}+{s}"] = {"n_true": int(truth.sum()), "n_pred": int(pred.sum()),
                                     "precision": round(tp / pred.sum(), 4) if pred.sum() else None,
                                     "recall": round(tp / truth.sum(), 4) if truth.sum() else None}
    arm = ys == SSS.index("armed")
    out["armed_argmax_ok"] = int(np.isin(as_[arm], [SSS.index("ok1"), SSS.index("ok2")]).sum())
    return out


def ss_gate(p: Any, th: Dict[str, float]) -> Any:
    """執行期 HudFrame.ss 的同一套規則（向量版）：回類別索引，−1＝None（信心不夠）。"""
    out = np.full(len(p), -1)
    arm = p[:, 3] >= th["armed_guard"]
    srt = np.sort(p, axis=1)
    ok = (srt[:, -1] >= th["ss_min_prob"]) & (srt[:, -1] - srt[:, -2] >= th["ss_min_margin"])
    out[ok] = p[ok].argmax(1)
    out[arm] = 3
    return out


def ss_gate_stats(ys: Any, p: Any, th: Dict[str, float]) -> Dict[str, Any]:
    m = ys >= 0
    g = ss_gate(p[m], th)
    y = ys[m]
    okc = np.isin(g, [1, 2])
    return {"n": int(m.sum()), "abstain": int((g == -1).sum()), "wrong": int(((g != -1) & (g != y)).sum()),
            "fire_wrong": int((okc & (g != y)).sum()),        # 回了 ok1／ok2 但不對（含 none／armed 被說成 ok）
            "armed_as_ok": int((okc & (y == 3)).sum())}


def frames_of(rows: List[Dict[str, Any]], idx: List[int]) -> Dict[str, List[int]]:
    fr: Dict[str, List[int]] = defaultdict(list)
    for i in idx:
        fr[rows[i]["frame"]].append(i)
    return {f: sorted(v, key=lambda i: rows[i]["slot"]) for f, v in fr.items() if len(v) == 4}


def active_eval(rows: List[Dict[str, Any]], idx: List[int], yt: Any, pt: Any, pmin: float, marg: float) -> Dict[str, int]:
    """一張截圖四張卡：真值＝剛好一張 active 的那張／四張都有標籤且沒有 active＝None；預測＝HudFrame.active_slot 的規則。"""
    res = Counter()
    pos = {i: j for j, i in enumerate(idx)}
    for f, ii in frames_of(rows, idx).items():
        labs = [yt[pos[i]] for i in ii]
        act = [k for k, t in enumerate(labs, 1) if t == 0]
        if len(act) == 1:
            truth = act[0]
        elif not act and all(t >= 0 for t in labs):
            truth = None
        else:
            continue
        pa = sorted(((pt[pos[i]][0], k) for k, i in enumerate(ii, 1)), reverse=True)
        pred = pa[0][1] if pa[0][0] >= pmin and pa[0][0] - pa[1][0] >= marg else None
        res["frames"] += 1
        if truth is None:
            res["none_frames"] += 1
            res["false_active" if pred else "ok_none"] += 1
        else:
            res["active_frames"] += 1
            res["correct" if pred == truth else "missed" if pred is None else "wrong_slot"] += 1
    return dict(res)


# ---------------- 匯出、執行期檢查 ----------------
def export_onnx(model: Any, path: str, torch: Any) -> None:
    m = model.to("cpu").eval()
    x = torch.zeros(1, 3, SIZE, SIZE)
    torch.onnx.export(m, (x,), path, input_names=["input"], output_names=["turn", "ss"], opset_version=17,
                      dynamic_axes={"input": {0: "batch"}, "turn": {0: "batch"}, "ss": {0: "batch"}}, dynamo=False)
    import onnx
    mo = onnx.load(path)
    if mo.ir_version > 8:            # 讓舊一點的 onnxruntime（系統 python3 的 1.26）也讀得了
        mo.ir_version = 8
        onnx.save(mo, path)
    onnx.checker.check_model(onnx.load(path))


def fixture_eval(model_path: str, info_path: str) -> Dict[str, Any]:
    from ms.battle import hud as H
    c = H.HudClassifier(model_path, info_path)
    out: Dict[str, Any] = {"ss_1211": {}, "ss_extra": {}, "turn": {}}
    for key, table in (("ss_1211", L.FIXTURE_SS), ("ss_extra", L.FIXTURE_SS_EXTRA)):
        for rel, (dev, want) in table.items():
            fr = c.classify(os.path.join(FX, rel), dev)
            got = [fr.ss(k) for k in (1, 2, 3, 4)] if fr else None
            ok = bool(got) and all((g not in ("ok1", "ok2")) if w == "go" else g == w for g, w in zip(got, want))
            out[key][rel] = {"want": list(want), "got": got, "pass": ok,
                             "probs": [fr.slot(k).ss_probs for k in (1, 2, 3, 4)] if fr else None}
    for rel, (dev, want) in L.FIXTURE_TURN.items():
        fr = c.classify(os.path.join(FX, rel), dev)
        got = [fr.turn(k) for k in (1, 2, 3, 4)] if fr else None
        exp_act = want.index("active") + 1 if "active" in want else None
        out["turn"][rel] = {"want": list(want), "got": got, "pass": got == list(want),
                            "active_slot": fr.active_slot() if fr else None, "active_slot_want": exp_act}
    for key in ("ss_1211", "ss_extra", "turn"):
        out[key + "_pass"] = f"{sum(v['pass'] for v in out[key].values())}/{len(out[key])}"
    return out


BENCH = r"""
import json, os, statistics, sys, time
sys.path.insert(0, sys.argv[1])
os.environ["MS_USE_HUD_ONNX"] = "1"
from PIL import Image
from ms.battle import hud as H
c = H.HudClassifier(sys.argv[2], sys.argv[3])
res = {}
for dev, rel in json.loads(sys.argv[4]):
    im = Image.open(os.path.join(sys.argv[1], "tools", "fixtures", rel)).convert("RGB")
    for _ in range(20):
        c.classify(im, dev)
    ts = []
    for _ in range(200):
        t0 = time.perf_counter(); c.classify(im, dev); ts.append((time.perf_counter() - t0) * 1000)
    res[f"{dev} {im.size[0]}x{im.size[1]}"] = round(statistics.median(ts), 3)
import onnxruntime
print(json.dumps({"onnxruntime": onnxruntime.__version__, "python": sys.version.split()[0], "median_ms": res}))
"""
BENCH_FILES = [("iphone8", "ss_1211/iphone8_lit_ok10_0921.jpg"), ("iphone8", "coop/iphone8_battle_ss_badge.jpg"),
               ("ipad", "ss_1211/ipad_lit_ok7_0922.jpg"), ("main16pm", "turn/fruit_1211/main16pm_ok_active_slot4.jpg")]


def bench(model_path: str, info_path: str, python: str = "python3") -> Dict[str, Any]:
    try:
        r = subprocess.run([python, "-c", BENCH, HERE, model_path, info_path, json.dumps(BENCH_FILES)],
                           capture_output=True, text=True, timeout=300)
        return json.loads(r.stdout.strip().splitlines()[-1]) if r.returncode == 0 else {"error": r.stderr[-500:]}
    except Exception as e:
        return {"error": f"{type(e).__name__}: {e}"}


def git_head() -> str:
    try:
        return subprocess.run(["git", "-C", HERE, "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
    except Exception:
        return ""


def crop_spec() -> Dict[str, Any]:
    """執行期要的裁切規格（不讓 hud.py import ms.core.devices）：turn.BADGE_X／BADGE_Y＋devices.PROFILES 的 rect／aspect。"""
    from ms.battle import turn as TV
    from ms.core.devices import PROFILES
    spec = json.load(open(os.path.join(HERE, "ml_work", "hud", "crop_spec.json"), encoding="utf-8"))
    assert list(spec["badge_x"]) == list(TV.BADGE_X)
    return {"note": "寬 750 的遊戲畫面座標（ms.battle.view.load）；第 k 格框＝badge_x[k-1]+box_dx、devices[裝置].badge_y+box_dy；"
                    "超出畫面補黑；BILINEAR 縮成 crop_px；截圖寬高比等於 aspect 時 rect 用整張",
            "crop_px": spec["crop_px"], "box_dx": spec["box_dx"], "box_dy": spec["box_dy"], "badge_x": list(TV.BADGE_X),
            "devices": {d: {"badge_y": TV.BADGE_Y[d], "rect": list(PROFILES[d]["rect"]), "aspect": PROFILES[d]["aspect"]}
                        for d in TV.BADGE_Y}}


# ---------------- 主程式 ----------------
def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--epochs", type=int, default=60)
    ap.add_argument("--minutes", type=float, default=5.0)
    ap.add_argument("--batch", type=int, default=128)
    ap.add_argument("--lr", type=float, default=3e-3)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--out", default=os.path.join(HERE, "assets", "vision", "hud_v1"), help="輸出檔名（不含副檔名）")
    ap.add_argument("--manifest", default=L.MANIFEST)
    args = ap.parse_args()

    import torch
    import torch.nn.functional as F
    torch.manual_seed(args.seed)
    np.random.seed(args.seed)
    dev = "mps" if torch.backends.mps.is_available() else "cpu"
    t_start = time.time()

    rows = L.read_manifest(args.manifest)
    L.build_cache(rows)
    keep = [i for i, r in enumerate(rows) if any(x is not None for x in L.final_labels(r))]
    rows = [rows[i] for i in keep]
    imgs, yt, ys = load_data(rows)
    split = np.array([r["split"] for r in rows])
    idx = {s: np.flatnonzero(split == s) for s in ("train", "val", "test")}
    print(f"資料 {len(rows)} 列（兩個頭都 masked 的不算）：" + "、".join(f"{s} {len(v)}" for s, v in idx.items()))

    X = torch.from_numpy(imgs).permute(0, 3, 1, 2).contiguous()      # uint8 N×3×S×S
    mean = torch.tensor(MEAN).view(1, 3, 1, 1).to(dev)
    std = torch.tensor(STD).view(1, 3, 1, 1).to(dev)
    tr = idx["train"]
    combo = [f"{yt[i]}|{ys[i]}" for i in tr]
    cnt = Counter(combo)
    w = np.array([cnt[c] ** -POW for c in combo], dtype=np.float64)
    w /= w.sum()
    Xd = X.to(dev)
    YT, YS = torch.from_numpy(yt).to(dev), torch.from_numpy(ys).to(dev)

    model = build_model().to(dev)
    opt = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=1e-4)
    steps_per_epoch = max(1, len(tr) // args.batch)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, max_lr=args.lr, total_steps=args.epochs * steps_per_epoch, pct_start=0.15)
    ce = torch.nn.CrossEntropyLoss(ignore_index=-1, label_smoothing=0.05)

    def predict(ii: Any) -> Tuple[Any, Any]:
        model.eval()
        outs_t, outs_s = [], []
        with torch.no_grad():
            for b in range(0, len(ii), 512):
                j = torch.from_numpy(ii[b:b + 512]).to(dev)
                x = (Xd[j].float() / 255 - mean) / std
                a, c = model(x)
                outs_t.append(a.float().cpu().numpy())
                outs_s.append(c.float().cpu().numpy())
        return softmax(np.concatenate(outs_t)), softmax(np.concatenate(outs_s))

    best, best_state, hist = -1.0, None, []
    rng = np.random.default_rng(args.seed)
    for ep in range(args.epochs):
        model.train()
        samp = rng.choice(tr, size=steps_per_epoch * args.batch, replace=True, p=w)
        tl = 0.0
        for b in range(steps_per_epoch):
            j = torch.from_numpy(samp[b * args.batch:(b + 1) * args.batch]).to(dev)
            x = augment(Xd[j].float() / 255, torch, F)
            x = (x - mean) / std
            lt, ls = model(x)
            loss = ce(lt, YT[j]) + ce(ls, YS[j])
            opt.zero_grad(set_to_none=True)
            loss.backward()
            opt.step()
            sched.step()
            tl += loss.item()
        pt, ps = predict(idx["val"])
        mt, ms_ = head_metrics(yt[idx["val"]], pt, TURNS), head_metrics(ys[idx["val"]], ps, SSS)
        score = (mt["macro_f1"] + ms_["macro_f1"]) / 2
        hist.append({"epoch": ep + 1, "loss": round(tl / steps_per_epoch, 4), "val_turn_f1": mt["macro_f1"], "val_ss_f1": ms_["macro_f1"],
                     "val_turn_acc": mt["accuracy"], "val_ss_acc": ms_["accuracy"]})
        print(f"ep {ep + 1:3d} loss {tl / steps_per_epoch:.4f}  val turn acc {mt['accuracy']:.4f} F1 {mt['macro_f1']:.4f}  "
              f"ss acc {ms_['accuracy']:.4f} F1 {ms_['macro_f1']:.4f}  {time.time() - t_start:.0f}s", flush=True)
        if score >= best:
            best, best_state = score, {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}
            best_ep = ep + 1
        if time.time() - t_start > args.minutes * 60:
            print(f"時間到（{args.minutes} 分鐘），停在第 {ep + 1} epoch")
            break
    model.load_state_dict(best_state)
    train_sec = time.time() - t_start

    # ---- 評估（torch，argmax）----
    P = {s: predict(idx[s]) for s in ("train", "val", "test")}
    metrics = {}
    tsrc = np.array([L.turn_label(r)[1] for r in rows])
    for s in ("train", "val", "test"):
        pt, ps = P[s]
        ver = np.isin(tsrc[idx[s]], L.VERIFIED_TURN_SRC)
        metrics[s] = {"turn": head_metrics(yt[idx[s]], pt, TURNS), "ss": head_metrics(ys[idx[s]], ps, SSS),
                      "turn_verified": head_metrics(np.where(ver, yt[idx[s]], -1), pt, TURNS),
                      "stratified": strat_metrics(yt[idx[s]], ys[idx[s]], pt, ps)}

    # ---- 門檻（只看 val）----
    vt, vs = P["val"]
    best_a = None
    for pmin in (0.6, 0.7, 0.8, 0.9):
        for marg in (0.3, 0.4, 0.5, 0.6):
            r = active_eval(rows, list(idx["val"]), yt[idx["val"]], vt, pmin, marg)
            cost = 10 * (r.get("wrong_slot", 0) + r.get("false_active", 0)) + r.get("missed", 0)
            if best_a is None or cost < best_a[0]:
                best_a = (cost, pmin, marg)
    best_s = None
    for pmin in (0.7, 0.8, 0.9, 0.95):             # 下限 0.7：val 錯太少，校準會一路放寬到 0.5
        for marg in (0.3, 0.5):
            st = ss_gate_stats(ys[idx["val"]], vs, {"ss_min_prob": pmin, "ss_min_margin": marg, "armed_guard": 0.1})
            cost = 20 * st["fire_wrong"] + 10 * (st["wrong"] - st["fire_wrong"]) + st["abstain"]
            if best_s is None or cost < best_s[0]:
                best_s = (cost, pmin, marg)
    th = {"active_min_prob": best_a[1], "active_min_margin": best_a[2], "thinking_min_prob": 0.6,
          "ss_min_prob": best_s[1], "ss_min_margin": best_s[2], "armed_guard": 0.1}
    for s in ("val", "test"):
        pt, ps = P[s]
        metrics[s]["active_slot"] = active_eval(rows, list(idx[s]), yt[idx[s]], pt, th["active_min_prob"], th["active_min_margin"])
        metrics[s]["ss_gated"] = ss_gate_stats(ys[idx[s]], ps, th)

    # ---- 錯誤樣本（val／test 各頭最多 10 張）----
    errors: Dict[str, Any] = {}
    for s in ("val", "test"):
        pt, ps = P[s]
        for head, y, p, cls in (("turn", yt, pt, TURNS), ("ss", ys, ps, SSS)):
            e = [(rows[i]["crop"], cls[y[i]], cls[int(p[j].argmax())], round(float(p[j].max()), 3))
                 for j, i in enumerate(idx[s]) if y[i] >= 0 and y[i] != p[j].argmax()]
            errors[f"{s}_{head}"] = {"count": len(e), "samples": e[:10]}

    # ---- 匯出 ----
    out = args.out
    os.makedirs(os.path.dirname(out), exist_ok=True)
    onnx_path, json_path = out + ".onnx", out + ".json"
    export_onnx(model, onnx_path, torch)
    import onnxruntime as ort
    sess = ort.InferenceSession(onnx_path, providers=["CPUExecutionProvider"])
    xv = ((imgs[idx["val"]].astype(np.float32) / 255).transpose(0, 3, 1, 2) - np.array(MEAN, dtype=np.float32).reshape(1, 3, 1, 1)) \
        / np.array(STD, dtype=np.float32).reshape(1, 3, 1, 1)
    ot, os_ = sess.run(["turn", "ss"], {"input": xv.astype(np.float32)})
    parity = {"max_abs_prob_diff_turn": round(float(np.abs(softmax(ot) - vt).max()), 6),
              "max_abs_prob_diff_ss": round(float(np.abs(softmax(os_) - vs).max()), 6),
              "argmax_mismatch": int((softmax(ot).argmax(1) != vt.argmax(1)).sum() + (softmax(os_).argmax(1) != vs.argmax(1)).sum())}

    labs_all = [L.final_labels(r) for r in rows]
    src = [L.label_source(r) for r in L.read_manifest(args.manifest)]
    info: Dict[str, Any] = {
        "name": "hud_v1", "version": 0, "date": datetime.datetime.now().isoformat(timespec="seconds"), "git_head": git_head(),
        "classes": {"turn": list(TURNS), "ss": list(SSS)},
        "class_meaning": {"active": "浮起、沒有思考中（輪到它）", "thinking": "浮起＋思考中（連線隊友）", "idle": "原位",
                          "none": "沒有 OK／GO", "ok1": "白字 OK＋紅圈數字", "ok2": "黃字 OK，或白字 OK 沒紅圈（一段 SS 已滿）",
                          "armed": "GO!（SS 已啟動，不准再點）"},
        "input": {"size": SIZE, "channels": "RGB", "layout": "NCHW", "mean": list(MEAN), "std": list(STD), "scale": "x/255",
                  "resize_from_crop": "PIL BILINEAR 128→size", "jpeg_q": JPEG_Q, "outputs": ["turn", "ss"], "output_kind": "logits"},
        "crop_spec": crop_spec(),
        "thresholds": th,
        "threshold_note": "只用 val 校準：active_slot＝最高 active 機率 ≥ active_min_prob 且贏第二名 ≥ active_min_margin；"
                          "ss(k)：armed 機率 ≥ armed_guard → armed；否則最高類別機率 ≥ ss_min_prob 且贏第二名 ≥ ss_min_margin，不然 None",
        "metrics": metrics, "errors": errors, "onnx_parity_val": parity,
        "training": {"epochs_run": len(hist), "best_epoch": best_ep, "seconds": round(train_sec, 1), "device": dev, "batch": args.batch,
                     "lr": args.lr, "sampler_pow": POW, "seed": args.seed, "history": hist,
                     "params": int(sum(p.numel() for p in model.parameters())),
                     "augment": "平移 x±2 y±1（96 px）、亮度 0.75～1.25、對比 0.8～1.2、飽和 0.85～1.15、色版增益 ±4%、雜訊 σ0.015（半數）"},
        "data_counts": {s: {"rows": int(len(idx[s])),
                            "turn": dict(Counter(str(labs_all[i][0]) for i in idx[s])),
                            "ss": dict(Counter(str(labs_all[i][1]) for i in idx[s])),
                            "combo": dict(Counter(f"{labs_all[i][0]}+{labs_all[i][1]}" for i in idx[s]))} for s in idx},
        "label_sources": {"turn": dict(Counter(t for t, _ in src)), "ss": dict(Counter(s for _, s in src))},
        "label_rules": {"turn": "weak conf>=WEAK_CONF_MIN（Gemini 原始 gemini_turn 不同就 masked）；否則 gem_turn_why∈GEM_TURN_OK_WHY 用 gem_turn_ok；其餘 masked",
                        "WEAK_CONF_MIN": L.WEAK_CONF_MIN, "GEM_TURN_OK_WHY": list(L.GEM_TURN_OK_WHY),
                        "turn_verified_sources": list(L.VERIFIED_TURN_SRC), "ss_gemini_field": "gem_ss_ok", "OK1_MIN": L.OK1_MIN, "OK2_MAX": L.OK2_MAX, "OK2_MIN": L.OK2_MIN, "LOW_RED_MIN": L.LOW_RED_MIN,
                        "YELLOW_BADGE_MAX": L.YELLOW_BADGE_MAX, "see": "tools/vision/hud_labels.py"},
        "manifest": os.path.relpath(args.manifest, HERE),
    }
    with open(json_path, "w", encoding="utf-8") as fh:
        json.dump(info, fh, ensure_ascii=False, indent=1)
    info["fixtures"] = fixture_eval(onnx_path, json_path)
    info["timing"] = {"system_python3": bench(onnx_path, json_path), "train_python": bench(onnx_path, json_path, sys.executable),
                      "what": "classify(PIL 圖, 裝置)：四格裁切＋JPEG 重存＋縮放＋batch-4 推論，200 次中位數（ms）"}
    with open(json_path, "w", encoding="utf-8") as fh:
        json.dump(info, fh, ensure_ascii=False, indent=1)

    # ---- 印摘要 ----
    print(f"\n最佳 epoch {best_ep}／{len(hist)}，訓練 {train_sec:.0f} 秒；門檻 {th}")
    for s in ("val", "test"):
        m = metrics[s]
        print(f"[{s}] turn(verified n={m['turn_verified']['n']}) acc {m['turn_verified']['accuracy']:.4f} F1 {m['turn_verified']['macro_f1']:.4f}")
        print(f"[{s}] turn acc {m['turn']['accuracy']:.4f} F1 {m['turn']['macro_f1']:.4f} | ss acc {m['ss']['accuracy']:.4f} "
              f"F1 {m['ss']['macro_f1']:.4f} | active_slot {m['active_slot']} | ss_gated {m['ss_gated']}")
        print("   stratified", json.dumps(m["stratified"], ensure_ascii=False))
        print("   turn cm", m["turn"]["confusion"]["matrix"], " ss cm", m["ss"]["confusion"]["matrix"])
    print("ONNX parity", parity)
    print("fixtures", {k: v for k, v in info["fixtures"].items() if k.endswith("_pass")})
    print("timing", json.dumps(info["timing"], ensure_ascii=False))
    print(f"→ {onnx_path}\n→ {json_path}")


if __name__ == "__main__":
    main()
