#!/usr/bin/env python3
"""Milestone 5 抽檢圖：三台（main16pm／ipad／iphone8）各 4 張真實戰鬥盤面，疊畫 board_v2 的 11 類偵測框（類別名＋信心值）、
plan_smart() 的路線和中文 why。只讀圖、只算不射，不碰手機。

用法：python3 tools/vision/milestone5_preview.py [輸出檔，預設 .debug_captures/vision_audit/milestone5_preview.jpg]

圖源：tools/fixtures/bond/20261104-224806/{main16pm,ipad,iphone8}/（刷羈絆三台同一場的真實截圖）。
挑圖：對該資料夾每張圖跑偵測，要看得到 4 顆球號；分數＝愛心 4、盾牌 4、BOSS 1、小怪數（最多 6）；
每台先各挑一張愛心最多、盾牌最多的，再依分數補滿 4 張（不重複）。
框：實線＝可靠類別（plan_smart 會用）；灰色細線加「?」＝不可靠類別（move_panel、mine、damage_wall，以及該裝置另列不可靠的類別），只畫出來看、規劃不用。
"""
import json
import math
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tools")]
os.environ.setdefault("MS_SHOTS_DIR", tempfile.mkdtemp(prefix="ms_shots_"))
os.environ["MS_USE_ONNX"] = "1"
os.environ.pop("MS_BOARD_MODEL", None)
from PIL import Image, ImageDraw  # noqa: E402

from ms.battle import detector as DT  # noqa: E402
from ms.battle import smart as SM  # noqa: E402
from ms.battle import view as V  # noqa: E402
from ms.core.devices import PROFILES  # noqa: E402
from smart_preview import brief, font, wrap  # noqa: E402

SYNC = os.path.join(ROOT, "tools", "fixtures", "bond", "20261104-224806")
OUT_DEFAULT = os.path.join(ROOT, ".debug_captures", "vision_audit", "milestone5_preview.jpg")
DEVICES = ("main16pm", "ipad", "iphone8")
PER_DEV = 4
CW, CH, HEAD = 352, 640, 150
COLORS = {"boss": (230, 30, 30), "enemy": (255, 150, 0), "weakpoint": (255, 230, 0), "move_panel": (160, 90, 230),
          "warp": (240, 40, 220), "block": (60, 90, 255), "mine": (255, 120, 120), "gravity": (0, 220, 230),
          "shield": (120, 255, 120), "damage_wall": (255, 80, 160), "heart": (255, 120, 190)}
NAMES = {"boss": "boss", "enemy": "enemy", "weakpoint": "weakpoint", "move_panel": "move_panel", "warp": "warp",
         "block": "block", "mine": "mine", "gravity": "gravity", "shield": "shield", "damage_wall": "damage_wall",
         "heart": "heart"}


# 刷羈絆那批沒有盾牌畫面；iPhone 8 的第 4 格改放 12/7 實機那張「BOSS 身旁 3 個有翅膀的盾」（整張圖、rect＝全幅）
EXTRA = {"iphone8": [os.path.join(ROOT, "tools", "fixtures", "smart_1207", "200037_002_before.jpg")]}
FULL = (0.0, 0.0, 1.0, 1.0)


class Dev:
    def __init__(self, name, png, rect=None):
        self.name, self.profile, self.rect, self.last_png = name, PROFILES[name], rect or PROFILES[name]["rect"], png

    def aspect(self):
        return self.profile["aspect"]


def balls_of(a):
    return {k: (V.ball_x(k, x), y) for k, (x, y, _v) in V.find_labels(a).items()}


def pick(dev):
    """回 [(檔名, 分數資訊)]：該台挑出的 PER_DEV 張。"""
    d = os.path.join(SYNC, dev)
    rows = []
    for f in sorted(os.listdir(d)):
        if not f.endswith(".png"):
            continue
        a = V.load(os.path.join(d, f), PROFILES[dev]["rect"])
        balls = balls_of(a)
        if len(balls) < 4:
            continue
        det = DT.detect(a, SM.det_conf(), device=dev)
        if not det.ok:
            continue
        n = {c: len(det[c]) for c in ("boss", "enemy", "shield", "heart")}
        if n["enemy"] + n["boss"] == 0:
            continue
        sc = 4 * (n["heart"] > 0) + 4 * (n["shield"] > 0) + n["boss"] + min(n["enemy"], 6)
        rows.append((f, sc, n))
    chosen = []
    for key in ("heart", "shield"):
        c = [r for r in rows if r[2][key] > 0 and r not in chosen]
        if c:
            chosen.append(max(c, key=lambda r: (r[2][key], r[1])))
    for r in sorted(rows, key=lambda r: -r[1]):
        if len(chosen) >= PER_DEV:
            break
        # 同一場連續幀太像：檔號差 < 3 的不重複挑
        if r not in chosen and all(abs(int(r[0][:3]) - int(c[0][:3])) >= 3 for c in chosen):
            chosen.append(r)
    return sorted(chosen[:PER_DEV])


def render(dev, fname):
    path = fname if os.path.isabs(fname) else os.path.join(SYNC, dev, fname)
    rect = FULL if os.path.isabs(fname) else PROFILES[dev]["rect"]
    fname = os.path.basename(fname)
    a = V.load(path, rect)
    h, w = a.shape[0], a.shape[1]
    balls = balls_of(a)
    me = 3 if 3 in balls else sorted(balls)[0]
    best, why = SM.plan_smart(Dev(dev, path, rect), {}, me, balls)
    det = DT.detect(a, SM.det_conf(), include_unreliable=True, device=dev)
    s = min((CW - 4) / w, (CH - 4) / h)
    img = Image.fromarray(a.astype("uint8")).convert("RGB").resize((int(w * s), int(h * s)))
    d = ImageDraw.Draw(img)
    f11 = font(11)
    nbox = {}

    def box(cls, bx, bad):
        x0, y0, x1, y1 = bx["x0"] * w * s, bx["y0"] * h * s, bx["x1"] * w * s, bx["y1"] * h * s
        c = (170, 170, 170) if bad else COLORS[cls]
        d.rectangle([x0, y0, x1, y1], outline=c, width=1 if bad else 2)
        d.text((x0 + 1, max(y0 - 12, 0)), f"{NAMES[cls]}{'?' if bad else ''} {bx['conf']:.2f}", fill=c, font=f11,
               stroke_width=1, stroke_fill=(0, 0, 0))
        nbox[cls] = nbox.get(cls, 0) + 1

    for cls, boxes in det.by_class.items():
        for bx in boxes:
            box(cls, bx, False)
    for cls, boxes in det.unreliable.items():
        for bx in boxes:
            box(cls, bx, True)
    if best:
        pts = [(x * w * s, y * h * s) for x, y in best["path"]]
        if len(pts) >= 2:
            d.line(pts, fill=(60, 255, 90), width=3)
            for p in pts[1:]:
                d.ellipse([p[0] - 3, p[1] - 3, p[0] + 3, p[1] + 3], fill=(60, 255, 90), outline=(0, 90, 20))
    for n, (bx, by) in sorted(balls.items()):
        cx, cy = bx * w * s, by * h * s
        if n == me:
            d.ellipse([cx - 14, cy - 14, cx + 14, cy + 14], outline=(255, 235, 0), width=3)
        else:
            d.ellipse([cx - 9, cy - 9, cx + 9, cy + 9], outline=(255, 255, 255), width=2)
        d.text((cx - 4, cy - 7), str(n), fill=(255, 255, 255), font=font(12), stroke_width=1, stroke_fill=(0, 0, 0))
    cell = Image.new("RGB", (CW, HEAD + CH), (24, 24, 28))
    cell.paste(img, ((CW - img.width) // 2, HEAD))
    dh = ImageDraw.Draw(cell)
    if best:
        line1, col, body = f"{best['mode']}  {best['deg']:.0f}°  第{me}顆", (120, 255, 150), brief(best["why"])
    else:
        line1, col, body = f"無解  第{me}顆", (255, 170, 90), "無穩健路線：" + brief(why)
    dh.text((4, 2), f"{dev} {fname}  {line1}", fill=col, font=font(14))
    dh.text((4, 20), "框：" + " ".join(f"{k}×{v}" for k, v in nbox.items()), fill=(170, 170, 180), font=font(10))
    for i, ln in enumerate(wrap(dh, body, font(11), CW - 8, 9)):
        dh.text((4, 34 + i * 13), ln, fill=(235, 235, 235), font=font(11))
    return cell, dict(dev=dev, frame=fname, me=me, mode=(best or {}).get("mode"), deg=round(best["deg"], 1) if best else None,
                      boxes=nbox, no_wall=("還沒量過牆" in why), why=(best["why"] if best else why))


def main(out):
    cells, infos = [], []
    for dev in DEVICES:
        files = [f for f, _sc, _n in pick(dev)]
        extra = EXTRA.get(dev, [])
        for f in files[:PER_DEV - len(extra)] + extra:
            cell, info = render(dev, f)
            cells.append(cell)
            infos.append(info)
            print(json.dumps(info, ensure_ascii=False)[:420], flush=True)
    cols = PER_DEV
    rows = math.ceil(len(cells) / cols)
    legend = 30
    sheet = Image.new("RGB", (CW * cols, legend + (HEAD + CH) * rows), (10, 10, 12))
    for i, cell in enumerate(cells):
        sheet.paste(cell, ((i % cols) * CW, legend + (i // cols) * (HEAD + CH)))
    dg = ImageDraw.Draw(sheet)
    x = 6
    for cls, c in COLORS.items():
        dg.rectangle([x, 8, x + 12, 20], outline=c, width=2)
        dg.text((x + 16, 7), cls, fill=c, font=font(12))
        x += 16 + int(dg.textlength(cls, font=font(12))) + 10
    dg.text((x, 7), "灰框?＝不可靠類別　綠線＝plan_smart 路線　黃圈＝出手球", fill=(235, 235, 235), font=font(12))
    os.makedirs(os.path.dirname(out), exist_ok=True)
    sheet.save(out, quality=88)
    print("輸出", out, sheet.size, "無牆訊息格數", sum(i["no_wall"] for i in infos))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else OUT_DEFAULT)
