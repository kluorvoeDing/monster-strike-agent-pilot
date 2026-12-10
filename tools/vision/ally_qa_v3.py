#!/usr/bin/env python3
"""
v3 的 ally（我方彈珠）自動標註品質檢查：只讀 ml_work/dataset_v3/pool 與 labels_raw_v3，不呼叫 API、不碰手機。

參考答案：現有找球的球號樣板（ms.battle.view.find_labels，只讀 import）。四顆都找到的圖才拿來算：
  球心 x＝view.ball_x(n, 樣板中心 x)，球心 y＝find_labels 回傳的 y（裡面已經加過 label_dy，不能再加一次）。
比對：Gemini ally 框中心和球心距離 ≤ --radius（預設 40 u）算對上（一顆球最多配一個框，貪婪最近）。
另外對全部有標註的圖算：ally 框中心在裝置 field（devices.PROFILES[dev]["field"]，球心可到範圍）外超過 25 u 的數量、
落在下方隊伍卡片列（iPhone 8 的 985 u，別台依 field 平移）的數量、每張 ally 框數分佈。
「漏掉的上牆球」：沒被任何 ally 框對上、球心離 field 上緣 < 60 u 的球（貼著上牆／BOSS 血條下）。
兩種口徑：raw（Gemini 原始，只過 validate）、post（再過 convert 用的 postfilter／postfilter_v3）。

  python3 tools/vision/ally_qa_v3.py            → ml_work/ally_qa_v3.json ＋ 摘要
"""
import argparse
import json
import os
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from typing import Any, Dict, List, Tuple

HERE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import auto_label_gemini as AL  # noqa: E402

AL.apply_version("v3")
POOL = os.path.join(AL.V3_DIR, "pool")
RAW = AL.RAW_DIR
TOP_U = 60.0


def find_balls(path: str) -> Tuple[Dict[int, Tuple[float, float, float]], int]:
    from ms.battle import view as V
    a = V.load(path, (0.0, 0.0, 1.0, 1.0))                 # pool 圖已經是寬 750 的遊戲畫面
    h = a.shape[0]
    labs = V.find_labels(a)
    return {int(n): (float(V.ball_x(n, v[0]) * 750), float(v[1] * h), float(v[2])) for n, v in labs.items()}, h


def one(args: Tuple[str, Dict[str, Any]]) -> Dict[str, Any]:
    stem, mi = args
    img = os.path.join(POOL, stem + ".jpg")
    with open(os.path.join(RAW, stem + ".json"), encoding="utf-8") as fh:
        rec = json.load(fh)
    W, H = mi["out_size"]
    raw, _ = AL.validate(rec.get("objects", []))
    post, _ = AL.postfilter(raw, img)
    post, _ = AL.postfilter_v3(post, stem, mi, W, H)
    try:
        balls, _h = find_balls(img)
    except Exception as e:  # noqa: BLE001
        return {"stem": stem, "err": f"{type(e).__name__}: {e}"}
    field, shift = AL._shift_u(mi.get("dev"), H)

    def centers(objs: List[Dict[str, Any]]) -> List[Tuple[float, float]]:
        return [((o["box_2d"][1] + o["box_2d"][3]) / 2000 * W, (o["box_2d"][0] + o["box_2d"][2]) / 2000 * H)
                for o in objs if o["label"] == "ally"]
    return {"stem": stem, "dev": mi.get("dev"), "origin": mi.get("origin"), "H": H, "field": field, "shift": shift,
            "balls": {str(n): [round(v[0], 1), round(v[1], 1), round(v[2], 3)] for n, v in balls.items()},
            "ally_raw": [[round(x, 1), round(y, 1)] for x, y in centers(raw)],
            "ally_post": [[round(x, 1), round(y, 1)] for x, y in centers(post)]}


def match(balls: Dict[str, List[float]], ally: List[List[float]], radius: float) -> Tuple[Dict[str, int], List[int]]:
    """貪婪最近配對 → ({球號: 框索引}, 沒配到的框索引)。"""
    pairs = sorted(((((b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2) ** 0.5, n, j) for n, b in balls.items() for j, a in enumerate(ally)))
    got: Dict[str, int] = {}
    used = set()
    for d, n, j in pairs:
        if d > radius or n in got or j in used:
            continue
        got[n] = j
        used.add(j)
    return got, [j for j in range(len(ally)) if j not in used]


def summarize(rows: List[Dict[str, Any]], key: str, radius: float) -> Dict[str, Any]:
    full = [r for r in rows if len(r["balls"]) == 4]
    n_balls = n_hit = n_box = n_box_hit = 0
    top_miss, miss_list, fp_list, dists = 0, [], [], []
    by_dev: Dict[str, Counter] = {}
    for r in full:
        got, extra = match(r["balls"], r[key], radius)
        n_balls += 4
        n_hit += len(got)
        n_box += len(r[key])
        n_box_hit += len(got)
        c = by_dev.setdefault(str(r["dev"]), Counter())
        c["images"] += 1
        c["balls"] += 4
        c["hit"] += len(got)
        c["boxes"] += len(r[key])
        for n, j in got.items():
            b, a = r["balls"][n], r[key][j]
            dists.append(((b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2) ** 0.5)
        for n, b in r["balls"].items():
            if n not in got:
                fy0 = r["field"][2] if r["field"] else 0
                top = b[1] < fy0 + TOP_U
                top_miss += int(top)
                c["miss_top"] += int(top)
                miss_list.append({"stem": r["stem"], "ball": int(n), "x": b[0], "y": b[1], "top": bool(top)})
        for j in extra:
            fp_list.append({"stem": r["stem"], "x": r[key][j][0], "y": r[key][j][1]})
    out_field = in_strip = 0
    out_list = []
    per_img = Counter()
    for r in rows:
        per_img[len(r[key])] += 1
        f = r["field"]
        if not f:
            continue
        for x, y in r[key]:
            m = AL.ALLY_FIELD_MARGIN
            if y > AL.CARD_STRIP_Y_IP8 + r["shift"]:
                in_strip += 1
                out_list.append({"stem": r["stem"], "x": x, "y": y, "why": "card_strip"})
            elif not (f[0] - m <= x <= f[1] + m and f[2] - m <= y <= f[3] + m):
                out_field += 1
                out_list.append({"stem": r["stem"], "x": x, "y": y, "why": "outside_field"})
    dists.sort()
    return {"images_all": len(rows), "images_4_balls": len(full), "balls": n_balls,
            "recall": round(n_hit / n_balls, 4) if n_balls else None,
            "precision": round(n_box_hit / n_box, 4) if n_box else None,
            "ally_boxes_on_4ball_images": n_box, "missed_balls": n_balls - n_hit, "missed_balls_near_top": top_miss,
            "extra_boxes": len(fp_list), "center_dist_median_u": round(dists[len(dists) // 2], 1) if dists else None,
            "center_dist_p90_u": round(dists[int(len(dists) * 0.9)], 1) if dists else None,
            "ally_boxes_all_images": sum(len(r[key]) for r in rows),
            "ally_outside_field": out_field, "ally_in_card_strip": in_strip, "ally_count_per_image": dict(sorted(per_img.items())),
            "by_device": {d: dict(c) for d, c in sorted(by_dev.items())},
            "missed": miss_list, "extra": fp_list, "outside": out_list}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--radius", type=float, default=40.0, help="球心和框中心距離門檻（u）")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--out", default=os.path.join(HERE, "ml_work", "ally_qa_v3.json"))
    args = ap.parse_args()
    with open(AL.MANIFEST_V3, encoding="utf-8") as fh:
        man = {i["stem"]: i for i in json.load(fh)["images"]}
    todo = [(s, man[s]) for s in sorted(man) if os.path.exists(os.path.join(RAW, s + ".json"))]
    with ProcessPoolExecutor(args.workers) as ex:
        rows = list(ex.map(one, todo, chunksize=4))
    errs = [r for r in rows if r.get("err")]
    rows = [r for r in rows if not r.get("err")]
    res = {"radius_u": args.radius, "top_u": TOP_U, "errors": errs,
           "raw": summarize(rows, "ally_raw", args.radius), "post": summarize(rows, "ally_post", args.radius),
           "by_origin": {o: {k: summarize([r for r in rows if (r["origin"] == "new") == (o == "new")], k, args.radius)
                             for k in ("ally_raw", "ally_post")} for o in ("new", "old")},
           "rows": rows}
    for o in res["by_origin"].values():
        for v in o.values():
            for k in ("missed", "extra", "outside"):
                v.pop(k, None)
    tmp = args.out + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(res, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, args.out)
    for key in ("raw", "post"):
        s = res[key]
        print(f"[{key}] 圖 {s['images_all']}（四顆都找到 {s['images_4_balls']}）　recall {s['recall']}　precision {s['precision']}"
              f"　漏球 {s['missed_balls']}（貼上牆 {s['missed_balls_near_top']}）　多框 {s['extra_boxes']}"
              f"　中心距中位數 {s['center_dist_median_u']} u／p90 {s['center_dist_p90_u']} u"
              f"　ally 框 {s['ally_boxes_all_images']}：field 外 {s['ally_outside_field']}、卡片列 {s['ally_in_card_strip']}")
        print("   每張 ally 框數：", s["ally_count_per_image"], "　各裝置：", s["by_device"])
    for o, v in res["by_origin"].items():
        print(f"   {o}: raw recall {v['ally_raw']['recall']} precision {v['ally_raw']['precision']}（{v['ally_raw']['images_4_balls']} 張）")
    if errs:
        print("!! 讀圖／找球失敗：", len(errs), errs[:3])
    print("→", os.path.relpath(args.out, HERE))


if __name__ == "__main__":
    main()
