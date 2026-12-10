#!/usr/bin/env python3
"""
v3 標註抽檢聯絡表（只讀 dataset_v3/pool、labels_raw_v3、label_overrides.json，不呼叫 API）。
框是 convert 會用的版本（validate → postfilter → postfilter_v3）；後處理丟掉的畫灰框加「x 類別」。每個類別固定顏色＋類別名。

  python3 tools/vision/audit_v3.py            → ml_work/audit_v3_{damage_wall,mine,shield,gravity,ally_top,ally,random}.jpg
各張挑法（固定種子、盡量不同房間／裝置）：
  damage_wall／mine／shield／gravity：含該類別的圖；gravity 另含髒標 bond__20261104-224806__iphone8-162（看 r≈335 的大白圈有被丟掉）
  ally_top：ally 框中心離 field 上緣 < 60 u（球貼著上牆／BOSS 血條下），優先保留房間（holdout）的圖
  ally：舊圖（含 1P～4P 球號、bond、書庫）看 ally 有沒有框到卡片頭像／敵人
  random：全部隨機
"""
import argparse
import json
import os
import random
import sys
from collections import Counter
from typing import Any, Dict, List

HERE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PIL import Image, ImageDraw  # noqa: E402

import auto_label_gemini as AL  # noqa: E402

AL.apply_version("v3")
POOL = os.path.join(AL.V3_DIR, "pool")
DIRTY = "bond__20261104-224806__iphone8-162"


def boxes(stem: str, mi: Dict[str, Any]) -> Any:
    with open(os.path.join(AL.RAW_DIR, stem + ".json"), encoding="utf-8") as fh:
        rec = json.load(fh)
    W, H = mi["out_size"]
    objs, _ = AL.validate(rec.get("objects", []))
    objs, pf = AL.postfilter(objs, os.path.join(POOL, stem + ".jpg"))
    objs, pf3 = AL.postfilter_v3(objs, stem, mi, W, H)
    return objs, pf + pf3


def tile(stem: str, mi: Dict[str, Any], tw: int) -> Image.Image:
    objs, pf = boxes(stem, mi)
    im = Image.open(os.path.join(POOL, stem + ".jpg")).convert("RGB")
    W, H = im.size
    im = im.resize((tw, round(H * tw / W)), Image.LANCZOS)
    dr = ImageDraw.Draw(im)
    f = AL.font(13)
    for o in pf:
        y0, x0, y1, x1 = o["box_2d"]
        b = (x0 / 1000 * tw, y0 / 1000 * im.height, x1 / 1000 * tw, y1 / 1000 * im.height)
        dr.rectangle(b, outline=(150, 150, 150), width=1)
        dr.text((b[0] + 2, b[1] + 1), "x " + o["label"], fill=(190, 190, 190), font=f)
    for o in objs:
        y0, x0, y1, x1 = o["box_2d"]
        b = (x0 / 1000 * tw, y0 / 1000 * im.height, x1 / 1000 * tw, y1 / 1000 * im.height)
        col = AL.COLORS[o["label"]]
        dr.rectangle(b, outline=col, width=2)
        tx, ty = b[0] + 1, max(0, b[1] - 14)
        dr.rectangle((tx - 1, ty, tx + 7 * len(o["label"]) + 3, ty + 14), fill=(0, 0, 0))
        dr.text((tx + 1, ty), o["label"], fill=col, font=f)
    cnt = Counter(o["label"] for o in objs)
    title = f"{stem[:58]}\n[{mi.get('dev')} {mi['split']}] " + " ".join(f"{k}:{v}" for k, v in sorted(cnt.items())) + \
        (f" | dropped:{len(pf)}" if pf else "")
    out = Image.new("RGB", (tw, im.height + 34), (20, 20, 20))
    out.paste(im, (0, 0))
    ImageDraw.Draw(out).multiline_text((3, im.height + 2), title, fill=(255, 255, 0), font=AL.font(12), spacing=2)
    return out


def sheet(stems: List[str], man: Dict[str, Any], out: str, title: str, cols: int = 4, tw: int = 360) -> None:
    tiles = [tile(s, man[s], tw) for s in stems]
    th = max(t.height for t in tiles)
    rows = (len(tiles) + cols - 1) // cols
    f = AL.font(14)
    pos, x, y = [], 6, 26
    for i, n in enumerate(AL.CLASSES):
        wd = 22 + 9 * len(f"{i} {n}")
        if x + wd > cols * tw and x > 6:
            x, y = 6, y + 20
        pos.append((x, y, i, n))
        x += wd
    lh = y + 22
    S = Image.new("RGB", (cols * tw, lh + rows * th), (20, 20, 20))
    dr = ImageDraw.Draw(S)
    dr.text((6, 4), title, fill=(255, 255, 255), font=f)
    for x, y, i, n in pos:
        dr.rectangle((x, y, x + 14, y + 14), fill=AL.COLORS[n])
        dr.text((x + 18, y), f"{i} {n}", fill=(255, 255, 255), font=f)
    for i, t in enumerate(tiles):
        S.paste(t, ((i % cols) * tw, lh + (i // cols) * th))
    S.save(out, quality=88)
    print(f"{len(tiles)} 張 → {os.path.relpath(out, HERE)}")


def spread(cands: List[str], man: Dict[str, Any], n: int, rng: random.Random, first: List[str] = ()) -> List[str]:
    """盡量不同房間（split_group）、輪流裝置。"""
    cands = sorted(set(cands))
    rng.shuffle(cands)
    out = [s for s in first if s in man][:n]
    used = {man[s]["split_group"] for s in out}
    devs = ["main16pm", "ipad", "iphone8", "iphone7"]
    k = 0
    for _round in range(3):
        for s in cands:
            if len(out) >= n:
                return out
            if s in out:
                continue
            if _round == 0 and (man[s]["split_group"] in used or man[s].get("dev") != devs[k % 4]):
                continue
            if _round == 1 and man[s]["split_group"] in used:
                continue
            out.append(s)
            used.add(man[s]["split_group"])
            k += 1
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--n", type=int, default=8, help="每張聯絡表幾格")
    ap.add_argument("--seed", type=int, default=20261210)
    args = ap.parse_args()
    with open(AL.MANIFEST_V3, encoding="utf-8") as fh:
        man = {i["stem"]: i for i in json.load(fh)["images"]}
    with open(AL.HOLDOUT_V3, encoding="utf-8") as fh:
        hold = set(json.load(fh)["groups"])
    have = [s for s in sorted(man) if os.path.exists(os.path.join(AL.RAW_DIR, s + ".json"))]
    info: Dict[str, Any] = {}
    for s in have:
        objs, _pf = boxes(s, man[s])
        W, H = man[s]["out_size"]
        field, _sh = AL._shift_u(man[s].get("dev"), H)
        top = field is not None and any(o["label"] == "ally" and (o["box_2d"][0] + o["box_2d"][2]) / 2000 * H < field[2] + 60
                                        for o in objs)
        info[s] = {"cls": Counter(o["label"] for o in objs), "top": top}
    rng = random.Random(args.seed)
    W = os.path.join(HERE, "ml_work")
    used: set = set()

    def pick(cands: List[str], first: List[str] = ()) -> List[str]:
        got = spread([c for c in cands if c not in used], man, args.n, rng, first)
        used.update(got)
        return got
    for cls in ("damage_wall", "mine", "shield"):
        c = [s for s in have if info[s]["cls"].get(cls)]
        sheet(pick(c), man, os.path.join(W, f"audit_v3_{cls}.jpg"), f"v3 audit: {cls} ({len(c)} images contain it)")
    c = [s for s in have if info[s]["cls"].get("gravity")]
    sheet(pick(c, [DIRTY]), man, os.path.join(W, "audit_v3_gravity.jpg"),
          f"v3 audit: gravity ({len(c)} images) + dirty {DIRTY} (big white circle must be grey 'x gravity')")
    c = [s for s in have if info[s]["top"]]
    first = sorted(s for s in c if man[s]["split_group"] in hold)[:3]
    sheet(pick(c, first), man, os.path.join(W, "audit_v3_ally_top.jpg"),
          f"v3 audit: ally near top wall / under BOSS bar ({len(c)} images)")
    old = [s for s in have if man[s]["origin"] != "new" and info[s]["cls"].get("ally")]
    sheet(pick(old), man, os.path.join(W, "audit_v3_ally.jpg"), "v3 audit: ally on old (v1/v2) images - no cards / enemies boxed")
    sheet(pick(have), man, os.path.join(W, "audit_v3_random.jpg"), "v3 audit: random")
    print("不同圖合計：", len(used))


if __name__ == "__main__":
    main()
