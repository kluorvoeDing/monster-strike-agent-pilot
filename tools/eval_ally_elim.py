"""ONNX消除法（ms/battle/eyes.py elim_candidates）的離線評估。只讀硬碟上的截圖，不碰手機、不執行 farm_*.py。

要有 ally 類別的模型（board_v3）才有數字；現在的模型沒有 ally 時只印「ally class unavailable」、寫 JSON 後結束（exit 0）。

(a) 12/10 的真實停下畫面（tools/fixtures/top_ball_1210/index.json）：已知球＝既有方法在 JPG 上找到的（finder_on_jpg），
    k＝停下那顆；判定照 Eyes：剩剛好一個框、信心 >= ALLY_MIN 才算「用」。和人工球心（manual）比：≤20u 救到（rescued）、
    >20u 用錯（wrong）、不用（abstained）。03:43 iPad 的兩張是同一回合，另外照兩張模式（要兩張都剩一個、每軸差 ≤ ELIM_STILL_U）算。
(b) 留一法：.debug_captures/shots/<裝置>/*.jpg（run 時間 >= --since，預設 20261209-200000；可再用 --glob 加別的有球號的戰鬥圖）
    裡既有方法（球號樣板 view.find_labels）四顆都找到的每一張，輪流把第 k 顆藏起來（k＝1～4），其他三顆當已知，看消除法：
    ≤20u 對、>20u 錯、不用（abstain）。單張模式：每張自己判；兩張模式：同一 run 相鄰兩張、四顆球號位置每軸都差 ≤ ELIM_STILL_U
    （盤面沒動＝模擬同一回合的連續兩張）才配對，兩張都剩一個且框差 ≤ ELIM_STILL_U 才算用。硬碟上沒有真正同一回合連拍，
    所以兩張模式是近似，單張模式另列。另外報 ally 框中心相對球號推算球心的系統偏差（每顆已知球最近、40u 內的框）。

用法：python3 tools/eval_ally_elim.py [--model assets/vision/board_v3.onnx] [--since 20261209-200000] [--glob 'path/*.jpg' ...]
      [--limit N] [--out .debug_captures/vision_audit/ally_elim_eval.json]
"""
import argparse
import glob
import json
import math
import os
import re
import statistics
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tools")]
os.environ.setdefault("MS_SHOTS_DIR", tempfile.mkdtemp(prefix="ms_shots_"))   # AGENTS 紅線 4：評估用 MS_SHOTS_DIR 隔離（讀圖仍讀下面的 SHOTS）

from ms.battle import detector as DT  # noqa: E402
from ms.battle import eyes as BE  # noqa: E402
from ms.battle import view as V  # noqa: E402
from ms.core.devices import PROFILES  # noqa: E402

FX = os.path.join(ROOT, "tools", "fixtures", "top_ball_1210")
SHOTS = os.path.join(ROOT, ".debug_captures", "shots")
OK_U = 20.0                 # 和答案差這麼多以內算對
OFFSET_U = 40.0             # 量系統偏差：已知球最近的框要在這麼近以內


def dist_u(p, q, h):
    return math.hypot((p[0] - q[0]) * 750, (p[1] - q[1]) * h)


def boxes_of(det, a):
    r = det.detect(a, {BE.ALLY: BE.ALLY_FLOOR})
    if not r.ok:
        raise RuntimeError(f"偵測失敗：{r.why}")
    return list(r.by_class.get(BE.ALLY) or [])


def decide(boxes, known, dev, h):
    """單張：（用的那個框或 None, 說明）。和 Eyes._eliminate 第 4 步一樣。"""
    c, note = BE.elim_candidates(boxes, known, dev, h)
    if len(c) == 1 and float(c[0]["conf"]) >= BE.ALLY_MIN:
        return c[0], note
    return None, note


def same_box(b1, b2, h):
    return abs(b1["x"] - b2["x"]) * 750 <= BE.ELIM_STILL_U and abs(b1["y"] - b2["y"]) * h <= BE.ELIM_STILL_U


def grade(pick, truth, h):
    if pick is None:
        return "abstained"
    return "rescued" if dist_u((pick["x"], pick["y"]), truth, h) <= OK_U else "wrong"


def offsets(boxes, known, h, acc):
    for x, y in known.values():
        best = min(boxes, key=lambda b: dist_u((b["x"], b["y"]), (x, y), h), default=None)
        if best and dist_u((best["x"], best["y"]), (x, y), h) <= OFFSET_U:
            acc.append(((best["x"] - x) * 750, (best["y"] - y) * h))


def fixtures(det, acc_off):
    idx = json.load(open(os.path.join(FX, "index.json"), encoding="utf-8"))["events"]
    out, per = [], {}
    for r in idx:
        if not r.get("file"):
            out.append({"event": r["event"], "dev": r["dev"], "k": r["k"], "result": "no_frame"})
            continue
        dev, k, h = r["dev"], r["k"], r["game_h"]
        a = V.load(os.path.join(FX, r["file"]), PROFILES[dev]["rect"])
        fj = r["finder_on_jpg"]
        known = {int(n): (v[0], v[1]) for src in ("文字", "玩家編號樣板", "球號") for n, v in fj[src].items() if int(n) != k}
        truth = (r["manual"]["x"], r["manual"]["y"])
        row = {"event": r["event"], "file": r["file"], "dev": dev, "k": k, "expected": r["expected"], "known": sorted(known)}
        if len(known) < 3:
            row.update(result="abstained", why=f"已知 {len(known)} 顆 <3（不跑 ONNX）")
        elif not det.usable(BE.ALLY, dev):
            row.update(result="abstained", why=f"{dev} 上 ally 不可用（unreliable）")
        else:
            boxes = boxes_of(det, a)
            offsets(boxes, known, h, acc_off)
            pick, note = decide(boxes, known, dev, h)
            per[r["file"]] = (pick, h)
            row.update(result=grade(pick, truth, h), why=note, n_boxes=len(boxes),
                       pick=None if pick is None else [pick["x"], pick["y"], pick["conf"]],
                       err_u=None if pick is None else round(dist_u((pick["x"], pick["y"]), truth, h), 1),
                       boxes=[[b["x"], b["y"], b["conf"]] for b in boxes])
        out.append(row)
    # 03:43 iPad：同一回合的兩張
    p1, p2 = per.get("034322_ipad_k1.jpg"), per.get("034333_ipad_k1.jpg")
    pair = None
    if p1 and p2:
        r2 = next(x for x in idx if x.get("file") == "034333_ipad_k1.jpg")
        ok = p1[0] is not None and p2[0] is not None and same_box(p1[0], p2[0], p2[1])
        pair = {"frames": ["034322_ipad_k1.jpg", "034333_ipad_k1.jpg"],
                "result": grade(p2[0] if ok else None, (r2["manual"]["x"], r2["manual"]["y"]), p2[1])}
    return out, pair


def shot_frames(since, globs, limit):
    """[(run, n, 前後, 裝置, 路徑)]：shots/<裝置>/<run>_<nnn>_<before|after>.jpg（run >= since）＋ --glob（裝置從圖高認）。"""
    fr = []
    for p in sorted(glob.glob(os.path.join(SHOTS, "*", "*.jpg"))):
        m = re.match(r"(\d{8}-\d{6})_(\d+)_(before|after)\.jpg$", os.path.basename(p))
        dev = os.path.basename(os.path.dirname(p))
        if m and m.group(1) >= since and dev in PROFILES:
            fr.append((m.group(1), int(m.group(2)), 0 if m.group(3) == "before" else 1, dev, p))
    for g in globs or ():
        for p in sorted(glob.glob(g)):
            fr.append(("glob", len(fr), 0, "", p))
    fr.sort()
    return fr[:limit] if limit else fr


def device_for(path, dev):
    if dev:
        return dev
    from PIL import Image
    w, h = Image.open(path).size
    for name, p in PROFILES.items():
        if abs(round(750 * h / w) - V.game_h(p["aspect"])) <= V.SHIFT_TOL:
            return name
    return ""


def loo(det, frames, acc_off):
    single = {"correct": 0, "abstain": 0, "wrong": 0}
    double = {"correct": 0, "abstain": 0, "wrong": 0, "pairs": 0}
    seen = {"frames": len(frames), "all4": 0, "skipped_dev": 0}
    wrongs = []
    prev = None                                   # (run, 裝置, 四顆球心, {k: 單張用的框}, h)
    for run, n, ba, dev0, p in frames:
        dev = device_for(p, dev0)
        if not dev or not PROFILES[dev].get("field") or not det.usable(BE.ALLY, dev):
            seen["skipped_dev"] += 1
            prev = None
            continue
        try:
            a = V.load(p, PROFILES[dev]["rect"])
        except Exception:
            prev = None
            continue
        h = int(a.shape[0])
        lab = V.find_labels(a)
        if len(lab) < 4:
            prev = None
            continue
        seen["all4"] += 1
        balls = {k: (V.ball_x(k, float(v[0])), float(v[1])) for k, v in lab.items()}
        boxes = boxes_of(det, a)
        offsets(boxes, balls, h, acc_off)
        picks = {}
        for k in range(1, 5):
            known = {m: q for m, q in balls.items() if m != k}
            pick, note = decide(boxes, known, dev, h)
            picks[k] = pick
            g = grade(pick, balls[k], h)
            key = {"rescued": "correct", "abstained": "abstain", "wrong": "wrong"}[g]
            single[key] += 1
            if g == "wrong" and len(wrongs) < 50:
                wrongs.append({"file": os.path.relpath(p, ROOT), "k": k, "truth": balls[k], "pick": [pick["x"], pick["y"], pick["conf"]],
                               "err_u": round(dist_u((pick["x"], pick["y"]), balls[k], h), 1), "why": note})
        if prev and prev[0] == run and prev[1] == dev and prev[4] == h and all(
                abs(prev[2][k][0] - balls[k][0]) * 750 <= BE.ELIM_STILL_U and abs(prev[2][k][1] - balls[k][1]) * h <= BE.ELIM_STILL_U
                for k in balls):
            double["pairs"] += 1
            for k in range(1, 5):
                b0, b1 = prev[3][k], picks[k]
                pick = b1 if (b0 is not None and b1 is not None and same_box(b0, b1, h)) else None
                g = grade(pick, balls[k], h)
                double[{"rescued": "correct", "abstained": "abstain", "wrong": "wrong"}[g]] += 1
        prev = (run, dev, balls, picks, h)
    return seen, single, double, wrongs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", help="模型檔（預設 detector.pick_model()）")
    ap.add_argument("--since", default="20261209-200000")
    ap.add_argument("--glob", action="append", default=[])
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--out", default=os.path.join(ROOT, ".debug_captures", "vision_audit", "ally_elim_eval.json"))
    args = ap.parse_args()
    det = DT.BoardDetector(args.model) if args.model else DT.BoardDetector()
    res = {"t": time.strftime("%Y-%m-%d %H:%M:%S"), "model": os.path.basename(det.model_path),
           "consts": {"ALLY_MIN": BE.ALLY_MIN, "ALLY_FLOOR": BE.ALLY_FLOOR, "ELIM_NEAR_U": BE.ELIM_NEAR_U,
                      "ELIM_STILL_U": BE.ELIM_STILL_U, "ELIM_FIELD_PAD_U": BE.ELIM_FIELD_PAD_U, "OK_U": OK_U}}
    if BE.ALLY not in tuple(det.info().get("classes") or ()):
        res["status"] = "ally class unavailable"
        print(f"ally class unavailable：{res['model']} 的類別表沒有 ally（要 board_v3），不評估")
    else:
        off = []
        fx, pair = fixtures(det, off)
        frames = shot_frames(args.since, args.glob, args.limit)
        seen, single, double, wrongs = loo(det, frames, off)
        res.update(status="ok", fixtures=fx, fixture_pair_0343=pair, loo={"seen": seen, "single": single, "double": double,
                                                                           "wrong_examples": wrongs})
        if off:
            res["box_offset_u"] = {"n": len(off), "dx_median": round(statistics.median(d[0] for d in off), 1),
                                   "dy_median": round(statistics.median(d[1] for d in off), 1),
                                   "abs_median": round(statistics.median(math.hypot(*d) for d in off), 1)}
        cnt = {}
        for r in fx:
            cnt[r["result"]] = cnt.get(r["result"], 0) + 1
        print(f"模型 {res['model']}")
        print(f"(a) 12/10 fixture：{cnt}；03:43 兩張模式：{pair and pair['result']}")
        for r in fx:
            print(f"    {r.get('file') or r['event']}: k={r['k']} {r['result']} {r.get('err_u', '')} {r.get('why', '')}")
        print(f"(b) 留一法：{seen}")
        print(f"    單張：{single}")
        print(f"    兩張（盤面沒動的相鄰兩張，近似同一回合）：{double}")
        if off:
            print(f"    ally 框中心 − 球號推算球心（u）：{res['box_offset_u']}")
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(res, fh, ensure_ascii=False, indent=1)
    print(f"寫到 {os.path.relpath(args.out, ROOT)}")


if __name__ == "__main__":
    main()
