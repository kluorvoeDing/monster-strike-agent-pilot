"""智慧戰術（aim="smart"）抽檢聯絡表：12 張真實截圖，每格畫 ONNX 偵測框、4 顆球位、smart 選的方向和反彈軌跡。
只讀圖、只算不射，不碰手機。可重跑：

    python3 tools/smart_preview.py [輸出檔，預設 .debug_captures/vision_audit/smart_preview.jpg]

每格：
- 上方文字：mode、deg、球型（強制指定的標「強制」）、精簡中文 why；沒有穩健路線的格子照實標「無穩健路線→退回最近隊友」。
- 圖上：ONNX 偵測框（紅 BOSS／橘 小怪／黃 弱點／青 重力護罩／洋紅 傳送洞／藍 方塊／紫 移動板；預設門檻）、
  固定盤面（terrain.find 認出的洞／方塊，白色虛框）、球（白字編號；出手球是大的黃圈）、smart 的 path（亮綠線，圓點是轉折／反彈點）。
- 球型：用該關卡真實隊伍設定（tactics.ball_kind；A28 的書庫無陷阱關用隊伍 3＝全反射、A01 沒有這隻隊伍的設定＝球型未知、
  kemono 全貫通、roa 沒有設定）。為了讓貫通、反射都出現而改球型的格子標「強制」。
圖源：tools/fixtures/ 的真實截圖，和 .debug_captures/shots/ 的出手前截圖（只讀 shots.jsonl 取球位，不寫入）。
"""
import json
import math
import os
import re
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT]
os.environ.setdefault("MS_SHOTS_DIR", tempfile.mkdtemp(prefix="ms_shots_"))
os.environ["MS_USE_ONNX"] = "1"
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

from ms.battle import smart as SM  # noqa: E402
from ms.battle import tactics as TC  # noqa: E402
from ms.battle import terrain as TR  # noqa: E402
from ms.battle import view as V  # noqa: E402
from ms.core.devices import PROFILES  # noqa: E402

FX = os.path.join(ROOT, "tools", "fixtures")
SHOTS = os.path.join(ROOT, ".debug_captures", "shots")
OUT_DEFAULT = os.path.join(ROOT, ".debug_captures", "vision_audit", "smart_preview.jpg")
FONT = "/System/Library/Fonts/STHeiti Medium.ttc"
FULL = (0.0, 0.0, 1.0, 1.0)
A28 = "1 羈絆主力/A28 (000000000)"      # account_code 只認「/A28」；寫的是格式範例，不是真實帳號
A01 = "1 羈絆主力/A01 (000000000)"
SCALE = 0.55
COLS = 4
HEAD = 118
COLORS = {"boss": (230, 30, 30), "enemy": (255, 150, 0), "weakpoint": (255, 230, 0), "gravity": (0, 220, 230),
          "warp": (240, 40, 220), "block": (60, 90, 255), "move_panel": (160, 90, 230)}
NAMES = {"boss": "BOSS", "enemy": "小怪", "weakpoint": "弱點", "gravity": "重力護罩", "warp": "傳送洞", "block": "方塊",
         "move_panel": "移動板"}

# (圖, 關卡 id, 第幾顆, 帳號, 強制球型 or None, 球位來源)；球位來源 "labels"＝View.find_labels，("shots", 檔名)＝shots.jsonl 那發記錄的球位
CASES = [
    ("fixtures:vision/lib_boss_val_004909_003.jpg", "lib_notrap", 2, A28, None, "labels"),
    ("fixtures:vision/lib_boss_val_175404_001.jpg", "lib_notrap", 3, A28, "pierce", "labels"),
    ("fixtures:label_hidden/a01_235648_1st_top.jpg", "lib_notrap", 2, A01, None, "labels"),
    ("shots:iphone8/20261205-201458_004_before.jpg", "lib_notrap", 4, A28, "pierce", "shots"),
    ("shots:iphone8/20261205-175404_002_before.jpg", "lib_notrap", 2, A28, None, "shots"),
    ("shots:iphone8/20261206-055419_002_before.jpg", "lib_notrap", 2, A28, None, "shots"),
    ("shots:iphone8/20261205-215232_003_before.jpg", "lib_notrap", 3, A28, None, "shots"),
    ("fixtures:board/kemono_boss1.jpg", "kemono", 1, "", None, "labels"),
    ("fixtures:board/kemono_boss1.jpg", "kemono", 3, "", "bounce", "labels"),
    ("fixtures:board/kemono_none.jpg", "kemono", 2, "", None, "labels"),
    ("fixtures:terrain/roa_left.jpg", "roa", 1, "", "bounce", "labels"),
    ("fixtures:terrain/roa_two_rows.jpg", "roa", 2, "", None, "labels"),
]


def font(n):
    return ImageFont.truetype(FONT, n)


def wrap(draw, text, f, width, lines):
    """依像素寬度折行，最多 lines 行，放不下的最後一行以「…」收尾。"""
    out, cur = [], ""
    for ch in text:
        if draw.textlength(cur + ch, font=f) > width:
            out.append(cur)
            cur = ch
        else:
            cur += ch
    out.append(cur)
    if len(out) > lines:
        out = out[:lines]
        out[-1] = out[-1][:-1] + "…"
    return out


def brief(why):
    """why → 精簡版：拿掉門檻、重力備註等括號，保留這一發為什麼這樣打。"""
    s = re.sub(r"（門檻[^）]*）", "", why)
    s = re.sub(r"（(?:重力護罩|移動板)[^）]*）", "", s)
    s = re.sub(r"（球型未知：[^）]*）", "", s)                                   # 球型已寫在標頭
    s = re.sub(r"（(?:畫出的就是這條|貫通、反射兩條標稱線都碰到[^）]*)）", "", s)    # 標稱線結果保留、說明括號拿掉
    s = re.sub(r"路線退化不用：(\d+°)[^；]*", r"路線退化不用 \1", s)
    s = re.sub(r"畫出的線（零誤差）沒碰到 ([^不；]*) 不用：(\d+°)（([^）]*)）", r"標稱線沒碰 \1 不用 \2（\3）", s)
    s = s.replace("撞兩個隊友找不到前後 1 度都穩的方向", "撞兩隊友找不到")
    s = re.sub(r"、?(?:貫通時|反射時)碰敵人 [\d.]+（[^）]*）／?", "", s)             # 兩種球型各自的細項（標稱線結果已寫）
    return s


def load_case(spec, mode):
    kind_, rel = spec.split(":", 1)
    path = os.path.join(FX if kind_ == "fixtures" else SHOTS, rel)
    a = V.load(path, FULL)
    if mode == "labels":
        balls = {n: (V.ball_x(n, x), y) for n, (x, y, v) in V.find_labels(a).items()}
    else:
        base = os.path.basename(rel)
        got = None
        for line in open(os.path.join(SHOTS, "shots.jsonl"), encoding="utf-8"):
            if base in line:
                r = json.loads(line)
                if os.path.basename(r.get("before_jpg", "")) == base:
                    got = r
                    break
        balls = {int(k): (v[0], v[1]) for k, v in got["balls"].items()}
    return a, balls


def render(case):
    spec, sid, me, account, force, src = case
    a, balls = load_case(spec, src)
    h, w = a.shape[0], a.shape[1]
    stage = dict(json.load(open(os.path.join(ROOT, "stages", sid + ".json"), encoding="utf-8")), id=sid)
    real_kind, skills = TC.ball_kind(stage, me, account)
    kind = force if force else real_kind
    targets, land = SM.scene(a, sid, balls=balls)          # 和實機 plan_smart 一樣把球位給 find_universal
    best, why = SM.decide(targets, land, kind, skills, me, balls,
                          PROFILES["iphone8"]["field"], w / h)
    det = V.detect_board(a)
    base = Image.fromarray(a.astype("uint8")).convert("RGB")
    s = SCALE
    img = base.resize((int(w * s), int(h * s)))
    d = ImageDraw.Draw(img)
    # 固定盤面
    for hole in land.get("holes", ()):
        r = TR.HOLE_R * s
        d.ellipse([hole["x"] * s - r, hole["y"] * s - r, hole["x"] * s + r, hole["y"] * s + r], outline=(255, 255, 255), width=1)
    for b in land.get("blocks", ()):
        r = TR.BLOCK_H * s
        d.rectangle([b["x"] * s - r, b["y"] * s - r, b["x"] * s + r, b["y"] * s + r], outline=(255, 255, 255), width=1)
    # ONNX 框
    f12 = font(12)
    for cls, boxes in det.by_class.items():
        for bx in boxes:
            c = COLORS.get(cls, (255, 255, 255))
            x0, y0, x1, y1 = bx["x0"] * w * s, bx["y0"] * h * s, bx["x1"] * w * s, bx["y1"] * h * s
            d.rectangle([x0, y0, x1, y1], outline=c, width=2)
            d.text((x0 + 2, max(y0 - 13, 0)), f"{NAMES.get(cls, cls)}{bx['conf']:.2f}", fill=c, font=f12)
    # 路線
    if best:
        pts = [(x * w * s, y * h * s) for x, y in best["path"]]
        if len(pts) >= 2:
            d.line(pts, fill=(60, 255, 90), width=4)
            for p in pts[1:]:
                d.ellipse([p[0] - 4, p[1] - 4, p[0] + 4, p[1] + 4], fill=(60, 255, 90), outline=(0, 90, 20))
    # 球
    f14, f16 = font(14), font(16)
    for n, (bx, by) in sorted(balls.items()):
        cx, cy = bx * w * s, by * h * s
        if n == me:
            d.ellipse([cx - 17, cy - 17, cx + 17, cy + 17], outline=(255, 235, 0), width=4)
            d.ellipse([cx - 12, cy - 12, cx + 12, cy + 12], fill=(255, 235, 0))
            d.text((cx - 5, cy - 9), str(n), fill=(0, 0, 0), font=f16)
        else:
            d.ellipse([cx - 11, cy - 11, cx + 11, cy + 11], fill=(255, 255, 255), outline=(0, 0, 0), width=2)
            d.text((cx - 4, cy - 8), str(n), fill=(0, 0, 0), font=f14)
    # 標頭
    cell = Image.new("RGB", (img.width, HEAD + img.height), (24, 24, 28))
    cell.paste(img, (0, HEAD))
    dh = ImageDraw.Draw(cell)
    kname = SM.KIND_ZH[kind if kind in ("pierce", "bounce") else ""]
    kmark = f"【強制】{kname}" if force and force != real_kind else kname
    if best:
        line1 = f"{best['mode']}  {best['deg']:.0f}°  第{me}顆 {kmark}"
        body = brief(best["why"])
        col = (120, 255, 150)
    else:
        line1 = f"無解  第{me}顆 {kmark}"
        body = "無穩健路線→退回最近隊友。" + brief(why)
        col = (255, 170, 90)
    stg = f"{os.path.basename(spec.split(':', 1)[1])}｜{sid}"
    dh.text((4, 2), line1, fill=col, font=font(17))
    dh.text((4, 22), stg, fill=(170, 170, 180), font=font(11))
    for i, ln in enumerate(wrap(dh, body, font(12), img.width - 8, 6)):
        dh.text((4, 38 + i * 13), ln, fill=(235, 235, 235), font=font(12))
    return cell, best, why, dict(spec=spec, stage=sid, me=me, forced=bool(force and force != real_kind), kind=kind or "unknown",
                                 mode=(best["mode"] if best else None), deg=(round(best["deg"], 1) if best else None))


def main(out):
    cells, infos = [], []
    for c in CASES:
        kind_, rel = c[0].split(":", 1)
        if not os.path.exists(os.path.join(FX if kind_ == "fixtures" else SHOTS, rel)):
            print(f"略過 {c[0]}：圖已不在（.debug_captures/shots 的出手前截圖會被清掉）", flush=True)
            continue
        cell, best, why, info = render(c)
        cells.append(cell)
        infos.append(info)
        print(json.dumps(info, ensure_ascii=False), flush=True)
    if not cells:
        print("沒有任何一張圖還在，不輸出")
        return
    cw, ch = cells[0].size
    rows = math.ceil(len(cells) / COLS)
    legend_h = 34
    sheet = Image.new("RGB", (cw * COLS, ch * rows + legend_h), (10, 10, 12))
    for i, cell in enumerate(cells):
        sheet.paste(cell, ((i % COLS) * cw, legend_h + (i // COLS) * ch))
    dg = ImageDraw.Draw(sheet)
    x = 6
    for cls in ("boss", "enemy", "weakpoint", "gravity", "warp", "block", "move_panel"):
        dg.rectangle([x, 9, x + 16, 25], outline=COLORS[cls], width=3)
        dg.text((x + 22, 8), NAMES[cls], fill=COLORS[cls], font=font(16))
        x += 22 + int(dg.textlength(NAMES[cls], font=font(16))) + 18
    for label, col in (("固定盤面（認出的洞／方塊）", (255, 255, 255)), ("smart 路線", (60, 255, 90))):
        dg.rectangle([x, 9, x + 16, 25], outline=col, width=3)
        dg.text((x + 22, 8), label, fill=col, font=font(16))
        x += 22 + int(dg.textlength(label, font=font(16))) + 18
    dg.ellipse([x, 8, x + 20, 28], fill=(255, 235, 0))
    dg.text((x + 26, 8), "出手球（白圈＝其他球）", fill=(255, 235, 0), font=font(16))
    os.makedirs(os.path.dirname(out), exist_ok=True)
    sheet.save(out, quality=88)
    modes = {}
    for i in infos:
        modes[i["mode"] or "無解"] = modes.get(i["mode"] or "無解", 0) + 1
    print("mode 分布", json.dumps(modes, ensure_ascii=False))
    print("輸出", out, sheet.size)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else OUT_DEFAULT)
