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
    另外分「擠在一起」（k 的球心離某顆已知球 <80u）與其中「最上排」（k 離 field 上緣 <150u）各救回幾例。
(c) 12/10 晚最上排擠球（tools/fixtures/top_ball_crowd_1210/index.json）：已知球、答案在各自的 .vision.json（框在這裡重新偵測 JPG），
    看判定和 expected（rescue_crowd 要救到、abstain_* 要不用）合不合。

判定（2026-12-10 晚起分四種）：≤20u 對（correct／rescued）；20～40u 而且離答案最近的球就是 k＝偏（offset，同一顆球、框中心偏）；
其他＝認錯（wrong_ball：挑到別顆球或不是球的框，紅線 5，必須是 0）；不用（abstain）。
--legacy 同時用舊規則（離任何已知球 80u 內的框全部扣掉，2026-12-10 晚以前）算一次，做前後比較。

用法：python3 tools/eval_ally_elim.py [--model assets/vision/board_v3.onnx] [--since 20261209-200000] [--until 20261210-024800]
      [--glob 'path/*.jpg' ...] [--limit N] [--legacy] [--out .debug_captures/vision_audit/ally_elim_eval.json]
      （--until 20261210-024800 是 12/10 第一版評估時的 453 張＝留一法 1524 例）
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
FX_CROWD = os.path.join(ROOT, "tools", "fixtures", "top_ball_crowd_1210")
SHOTS = os.path.join(ROOT, ".debug_captures", "shots")
OK_U = 20.0                 # 和答案差這麼多以內算對
SAME_U = 40.0               # 20～此值、而且離答案最近的球是 k：偏（同一顆球），不是認錯
OFFSET_U = 40.0             # 量系統偏差：已知球最近的框要在這麼近以內
CROWD_U = 80.0              # k 的球心離某顆已知球這麼近＝擠在一起（舊規則會把 k 的框一起扣掉的距離）
TOP_U = 150.0               # 擠在一起而且 k 離 field 上緣這麼近＝最上排
LEGACY = False              # --legacy：用舊規則（離已知球 80u 內全扣）
LEGACY_NEAR_U = 80.0


def dist_u(p, q, h):
    return math.hypot((p[0] - q[0]) * 750, (p[1] - q[1]) * h)


def boxes_of(det, a):
    r = det.detect(a, {BE.ALLY: BE.ALLY_FLOOR})
    if not r.ok:
        raise RuntimeError(f"偵測失敗：{r.why}")
    return list(r.by_class.get(BE.ALLY) or [])


def legacy_candidates(boxes, known, dev, h):
    """舊規則（2026-12-10 晚以前的 elim_candidates）：信心 < ALLY_FLOOR 不看、場外扣掉、離任何已知球 80u 內的框全部扣掉。只給 --legacy 比較用。"""
    fld = PROFILES[dev]["field"]
    x0, x1, y0, y1 = fld[0] * 750, fld[1] * 750, fld[2] * h, fld[3] * h
    pad, out = BE.ELIM_FIELD_PAD_U, []
    for b in boxes:
        bx, by = float(b["x"]) * 750, float(b["y"]) * h
        if float(b["conf"]) < BE.ALLY_FLOOR or not (x0 - pad <= bx <= x1 + pad and y0 - pad <= by <= y1 + pad):
            continue
        if any(math.hypot(bx - kx * 750, by - ky * h) < LEGACY_NEAR_U for kx, ky in known.values()):
            continue
        out.append(b)
    return out, f"（舊規則）剩 {len(out)}"


def decide(boxes, known, dev, h):
    """單張：（用的那個框或 None, 說明）。和 Eyes._eliminate 第 4 步一樣。"""
    c, note = (legacy_candidates if LEGACY else BE.elim_candidates)(boxes, known, dev, h)
    if len(c) == 1 and float(c[0]["conf"]) >= BE.ALLY_MIN:
        return c[0], note
    return None, note


def same_box(b1, b2, h):
    return abs(b1["x"] - b2["x"]) * 750 <= BE.ELIM_STILL_U and abs(b1["y"] - b2["y"]) * h <= BE.ELIM_STILL_U


def grade(pick, truth, h, others=()):
    """rescued（≤OK_U）／offset（OK_U～SAME_U，而且 others＝另外幾顆的球心裡沒有比答案更近的：同一顆球）／wrong（認錯）／abstained。"""
    if pick is None:
        return "abstained"
    p = (pick["x"], pick["y"])
    e = dist_u(p, truth, h)
    if e <= OK_U:
        return "rescued"
    if e <= SAME_U and all(dist_u(p, q, h) > e for q in others):
        return "offset"
    return "wrong"


KEY = {"rescued": "correct", "abstained": "abstain", "offset": "offset", "wrong": "wrong"}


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
            row.update(result=grade(pick, truth, h, known.values()), why=note, n_boxes=len(boxes),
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


def crowd_fixtures(det):
    """(c) 12/10 晚最上排擠球（top_ball_crowd_1210）：框在這裡重新偵測 JPG；已知球、答案讀 .vision.json。
    回（每張一列, 205744→205752 同一盤面兩張的兩張模式結果）。ok：判定和 expected 合（rescue_crowd 要救到；abstain_* 要不用）。"""
    idx = json.load(open(os.path.join(FX_CROWD, "index.json"), encoding="utf-8"))["cases"]
    out, per = [], {}
    for c in idx:
        vj = json.load(open(os.path.join(FX_CROWD, c["vision"]), encoding="utf-8"))
        dev, k, h = vj["dev"], vj["k"], vj["game_h"]
        a = V.load(os.path.join(FX_CROWD, c["file"]), PROFILES[dev]["rect"])
        known = {int(n): (v[0], v[1]) for n, v in vj["known"].items()}
        truth = tuple(vj["truth"])
        boxes = boxes_of(det, a) if det.usable(BE.ALLY, dev) else []
        pick, note = decide(boxes, known, dev, h)
        per[c["file"]] = (pick, h)
        g = grade(pick, truth, h, known.values())
        out.append({"file": c["file"], "dev": dev, "k": k, "expected": c["expected"], "result": g, "why": note,
                    "ok": (g == "rescued") if c["expected"] == "rescue_crowd" else (g == "abstained"),
                    "pick": None if pick is None else [pick["x"], pick["y"], pick["conf"]],
                    "err_u": None if pick is None else round(dist_u((pick["x"], pick["y"]), truth, h), 1),
                    "boxes": [[b["x"], b["y"], b["conf"]] for b in boxes]})
    p1, p2 = per.get("205744_iphone7_k4.jpg"), per.get("205752_iphone7_k4.jpg")
    pair = None
    if p1 and p2:
        vj = json.load(open(os.path.join(FX_CROWD, "205752_iphone7_k4.vision.json"), encoding="utf-8"))
        ok = p1[0] is not None and p2[0] is not None and same_box(p1[0], p2[0], p2[1])
        pair = {"frames": ["205744_iphone7_k4.jpg", "205752_iphone7_k4.jpg"],
                "result": grade(p2[0] if ok else None, tuple(vj["truth"]), p2[1])}
    return out, pair


def shot_frames(since, globs, limit, until="99999999-999999"):
    """[(run, n, 前後, 裝置, 路徑)]：shots/<裝置>/<run>_<nnn>_<before|after>.jpg（since <= run <= until）＋ --glob（裝置從圖高認）。"""
    fr = []
    for p in sorted(glob.glob(os.path.join(SHOTS, "*", "*.jpg"))):
        m = re.match(r"(\d{8}-\d{6})_(\d+)_(before|after)\.jpg$", os.path.basename(p))
        dev = os.path.basename(os.path.dirname(p))
        if m and since <= m.group(1) <= until and dev in PROFILES:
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
    single = {"correct": 0, "abstain": 0, "offset": 0, "wrong": 0}
    double = {"correct": 0, "abstain": 0, "offset": 0, "wrong": 0, "pairs": 0}
    crowd = {"cases": 0, "correct": 0, "top_cases": 0, "top_correct": 0}   # 單張：k 離已知球 <CROWD_U；其中最上排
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
        y_top = PROFILES[dev]["field"][2] * h
        for k in range(1, 5):
            known = {m: q for m, q in balls.items() if m != k}
            pick, note = decide(boxes, known, dev, h)
            picks[k] = pick
            g = grade(pick, balls[k], h, known.values())
            single[KEY[g]] += 1
            if min(dist_u(balls[k], q, h) for q in known.values()) < CROWD_U:
                top = balls[k][1] * h - y_top < TOP_U
                crowd["cases"] += 1
                crowd["top_cases"] += top
                crowd["correct"] += g == "rescued"
                crowd["top_correct"] += top and g == "rescued"
            if g in ("wrong", "offset") and len(wrongs) < 50:
                wrongs.append({"file": os.path.relpath(p, ROOT), "k": k, "grade": g, "truth": balls[k], "pick": [pick["x"], pick["y"], pick["conf"]],
                               "err_u": round(dist_u((pick["x"], pick["y"]), balls[k], h), 1), "why": note})
        if prev and prev[0] == run and prev[1] == dev and prev[4] == h and all(
                abs(prev[2][k][0] - balls[k][0]) * 750 <= BE.ELIM_STILL_U and abs(prev[2][k][1] - balls[k][1]) * h <= BE.ELIM_STILL_U
                for k in balls):
            double["pairs"] += 1
            for k in range(1, 5):
                b0, b1 = prev[3][k], picks[k]
                pick = b1 if (b0 is not None and b1 is not None and same_box(b0, b1, h)) else None
                double[KEY[grade(pick, balls[k], h, [q for m, q in balls.items() if m != k])]] += 1
        prev = (run, dev, balls, picks, h)
    return seen, single, double, crowd, wrongs


def main():
    global LEGACY
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", help="模型檔（預設 detector.pick_model()）")
    ap.add_argument("--since", default="20261209-200000")
    ap.add_argument("--until", default="99999999-999999", help="只看 run <= 這個（20261210-024800＝第一版評估的 453 張）")
    ap.add_argument("--glob", action="append", default=[])
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--legacy", action="store_true", help="另外用舊規則（80u 內全扣）算一次做比較")
    ap.add_argument("--out", default=os.path.join(ROOT, ".debug_captures", "vision_audit", "ally_elim_eval.json"))
    args = ap.parse_args()
    det = DT.BoardDetector(args.model) if args.model else DT.BoardDetector()
    res = {"t": time.strftime("%Y-%m-%d %H:%M:%S"), "model": os.path.basename(det.model_path),
           "since": args.since, "until": args.until,
           "consts": {"ALLY_MIN": BE.ALLY_MIN, "ALLY_FLOOR": BE.ALLY_FLOOR, "ELIM_MATCH_U": BE.ELIM_MATCH_U,
                      "ELIM_SEP_U": BE.ELIM_SEP_U, "ELIM_TWIN_U": BE.ELIM_TWIN_U,
                      "ELIM_STILL_U": BE.ELIM_STILL_U, "ELIM_FIELD_PAD_U": BE.ELIM_FIELD_PAD_U, "OK_U": OK_U, "SAME_U": SAME_U}}
    if BE.ALLY not in tuple(det.info().get("classes") or ()):
        res["status"] = "ally class unavailable"
        print(f"ally class unavailable：{res['model']} 的類別表沒有 ally（要 board_v3），不評估")
    else:
        print(f"模型 {res['model']}")
        frames = shot_frames(args.since, args.glob, args.limit, args.until)
        res["status"] = "ok"
        for rule in ((False, True) if args.legacy else (False,)):
            LEGACY = rule
            tag = "legacy" if rule else "new"
            off = []
            fx, pair = fixtures(det, off)
            cfx, cpair = crowd_fixtures(det)
            seen, single, double, crowd, wrongs = loo(det, frames, off)
            res[tag] = {"fixtures": fx, "fixture_pair_0343": pair, "crowd_fixtures": cfx, "crowd_pair_2057": cpair,
                        "loo": {"seen": seen, "single": single, "double": double, "crowd": crowd, "wrong_examples": wrongs}}
            if off:
                res[tag]["box_offset_u"] = {"n": len(off), "dx_median": round(statistics.median(d[0] for d in off), 1),
                                            "dy_median": round(statistics.median(d[1] for d in off), 1),
                                            "abs_median": round(statistics.median(math.hypot(*d) for d in off), 1)}
            cnt = {}
            for r in fx:
                cnt[r["result"]] = cnt.get(r["result"], 0) + 1
            print(f"===== {'舊規則（80u 內全扣）' if rule else '新規則（一對一認領）'} =====")
            print(f"(a) 12/10 fixture：{cnt}；03:43 兩張模式：{pair and pair['result']}")
            for r in fx:
                print(f"    {r.get('file') or r['event']}: k={r['k']} {r['result']} {r.get('err_u', '')} {r.get('why', '')}")
            print(f"(c) 12/10 晚最上排擠球 fixture：合預期 {sum(r['ok'] for r in cfx)}/{len(cfx)}；20:57:44→52 兩張模式：{cpair and cpair['result']}")
            for r in cfx:
                print(f"    {r['file']}: k={r['k']} {r['expected']} → {r['result']} {'' if r['ok'] else '（不合預期）'}{r['err_u'] or ''} {r['why']}")
            print(f"(b) 留一法：{seen}")
            print(f"    單張：{single}")
            print(f"    擠在一起（k 離已知球 <{CROWD_U:.0f}u）：{crowd}")
            print(f"    兩張（盤面沒動的相鄰兩張，近似同一回合）：{double}")
            if off:
                print(f"    ally 框中心 − 球號推算球心（u）：{res[tag]['box_offset_u']}")
        LEGACY = False
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(res, fh, ensure_ascii=False, indent=1)
    print(f"寫到 {os.path.relpath(args.out, ROOT)}")


if __name__ == "__main__":
    main()
