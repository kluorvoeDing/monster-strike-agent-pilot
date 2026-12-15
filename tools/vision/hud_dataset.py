"""
戰鬥隊伍列（HUD）四張卡的小分類器資料集（hud_v1 的第一步：只收資料、不訓練、不改執行期程式；2026-12-11）。

只讀圖、不碰手機、零 Gemini／LLM／網路呼叫。本機 Apple Vision OCR（ms.core.devices.vision_ocr）只跑隊伍列那一條、有上限、有快取。

流程（每一步的結果都寫進 ml_work/hud/，後一步只讀前一步的檔）：
  scan   掃 .debug_captures/shots、.debug_captures/bond（含 */gauge）、ml_work/curated_pool、tools/fixtures、recordings 的截圖
         → 裝置（看路徑，再看尺寸）＋遊戲範圍 rect → ms.battle.view.load 成寬 750 → 戰鬥判斷（build_dataset.battle_signal＋
         至少 2 格圓牌／果實欄認得出，或任一格 OK 圖形 ≥ 亮的門檻）→ 四格各裁一張 128x128 JPG q85（ml_work/hud/crops/）
         → 每張圖的原始訊號寫進 ml_work/hud/frames.jsonl（圓牌、果實欄、OK 白字／黃字兩張樣板各自的分數、既有 OCR）。
         重複的圖（檔案位元組相同或解碼後像素相同；curated_pool 的 src 指回原圖）只留一張，其餘記在 aliases。
  ocr    對戰鬥圖的隊伍列那一條（寬 750 座標 BADGE_Y−80～+135）跑本機 OCR，快取在 ml_work/hud/ocr_cache.jsonl（key＝像素 sha1）。
  label  弱標籤（每一格兩個頭：turn＝active／thinking／idle／unknown；ss＝none／ok／armed／unknown，ok 另記 ok_variant 與
         ss_guess＝ok1／ok2 的猜測，要使用者確認）→ split_group（同一段遊玩：有時間的圖照時間排、隔 >10 分鐘換組，跨裝置同組；
         沒有時間的照資料夾，裝置名的那一層拿掉）→ 70/15/15 依組切（12/11 09:17～09:23 那一段一律 TEST）
         → ml_work/hud/manifest.jsonl、ml_work/hud/split.json，並印出各裝置／各 split 的類別數。
  mosaic 真實裁切的聯絡表 ml_work/hud_ss_samples.jpg ＋ ml_work/hud_ss_samples.md（每格的來源）。
  all    依序跑全部。

用法：
  .venv-ml/bin/python tools/vision/hud_dataset.py all
  .venv-ml/bin/python tools/vision/hud_dataset.py scan --workers 8
  .venv-ml/bin/python tools/vision/hud_dataset.py ocr --ocr-cap 6000 --workers 4
  .venv-ml/bin/python tools/vision/hud_dataset.py label
  .venv-ml/bin/python tools/vision/hud_dataset.py mosaic

裁切規格（ml_work/hud/crop_spec.json）：寬 750 的遊戲畫面上，第 k 格以 turn.BADGE_X[k]、turn.BADGE_Y[裝置]（圓牌原位中心）為原點，
取 x −44～+102、y −58～+120（含浮起 12 px、OK 字、果實欄、名字），不等比縮成 128x128。只有 BADGE_Y 每台不同。
"""
import argparse
import datetime
import hashlib
import json
import os
import re
import sys
import tempfile
import unicodedata
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from typing import Any, Dict, List, Optional, Tuple

HERE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tools", "vision"))

import numpy as np  # noqa: E402
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

from ms.battle import ss as SSM  # noqa: E402
from ms.battle import turn as TV  # noqa: E402
from ms.battle import view as V  # noqa: E402
from ms.core.devices import PROFILES  # noqa: E402

OUT = os.path.join(HERE, "ml_work", "hud")
CROPS = os.path.join(OUT, "crops")
FRAMES = os.path.join(OUT, "frames.jsonl")
OCR_CACHE = os.path.join(OUT, "ocr_cache.jsonl")
MANIFEST = os.path.join(OUT, "manifest.jsonl")
SPLIT = os.path.join(OUT, "split.json")
SPEC = os.path.join(OUT, "crop_spec.json")
MOSAIC = os.path.join(HERE, "ml_work", "hud_ss_samples.jpg")
MOSAIC_MD = os.path.join(HERE, "ml_work", "hud_ss_samples.md")

# 掃描順序＝重複圖保留的優先序（fixtures 在前：ss_1211 這些測試用圖要以 fixture 路徑留下）
ROOTS = [("fixtures", "tools/fixtures"), ("shots", ".debug_captures/shots"), ("bond", ".debug_captures/bond"),
         ("recordings", "recordings"), ("curated", "ml_work/curated_pool")]
EXTS = (".png", ".jpg", ".jpeg")

# ---- 裁切規格（寬 750 遊戲座標，相對圓牌原位中心）----
BOX_DX = (-44, 102)      # 左邊含 OK 字（第 1 格的 OK 從 x≈15 開始）；右邊到下一張卡左緣（+100）前一點
BOX_DY = (-58, 120)      # 上面含浮起 12 px＋圓牌半徑 27＋OK 光暈；下面到果實欄下緣（+95+22）
CROP_PX = 128
JPEG_Q = 85
BAND_DY = (-80, 135)     # OCR 那一條（隊伍列）

# 原始截圖尺寸 → (預設裝置, 是否已是寬 750 的遊戲畫面)。iPhone 7／8 同尺寸同版面，路徑沒寫就記 iphone8（device_src＝size）
SIZES = {(750, 1334): ("iphone8", False), (375, 667): ("iphone8", False), (552, 1200): ("main16pm", False),
         (1200, 838): ("ipad", False), (750, 1630): ("main16pm", True), (750, 1631): ("main16pm", True),
         (750, 1282): ("ipad", True), (750, 1281): ("ipad", True)}
DEV_SIZES = {"iphone7": {(750, 1334), (375, 667)}, "iphone8": {(750, 1334), (375, 667)},
             "main16pm": {(552, 1200), (750, 1630), (750, 1631)}, "ipad": {(1200, 838), (750, 1282), (750, 1281)}}

# ---- 弱標籤門檻 ----
OK_LIT = 0.69            # OK 樣板最高分 ≥ 這個：亮（BATTLE_SPEC：亮的 OK 最低 0.686～0.690）
OK_DARK = 0.58           # ≤ 這個才可能是「只有倒數紅圈」（沒亮最高 0.561～0.583）；中間＝unknown
GLYPH_WHITE_Q = 0.70     # OK 字（樣板亮處）平均 B／R ≥ 這個：白字；≤ GLYPH_YELLOW_Q：黃字（實測白字約 0.9、黃字 0.2～0.35）
GLYPH_YELLOW_Q = 0.58     # 亮的 OK 的 B／R 分布：0～0.55 一群、0.75～1.0 一群，中間只有 4 個
TINT_CROP_BR = 0.30      # 黃字 OK 的裁切整體 B／R 低於這個＝整張染黃（678 個黃字：低於 0.15 的 12 個全是染黃，2% 分位 0.40）
TINT_GLYPH_GR = 0.80     # 黃字 OK 的字 G／R 低於這個＝紅色濾鏡（真的黃字 0.87～0.94）
GLYPH_DIM = 170          # 字的 RGB 最大值低於這個：畫面變暗（思考中、紅色濾鏡等）
TAP_ARMED_S = (0.0, 5.0) # 「SS：第 k 顆」點擊日誌之後幾秒內的圖，第 k 格算「剛點了 SS」的候選
GROUP_GAP_S = 600        # 同一段遊玩：相鄰兩張圖隔超過 10 分鐘就換組
TEST_WINDOW = ("2026-12-11 09:15:00", "2026-12-11 09:25:00")   # 12/11 OCR 漏讀 OK（tools/fixtures/ss_1211）那一段，整段進 TEST
SPLIT_RATIO = {"train": 0.70, "val": 0.15, "test": 0.15}
SOLO_HINTS = ("training", "library", "reizetsu", "zen", "fujin", "a01_label", "hitbox", "countdown", "route_film",
              "label_hidden", "eyes_part", "terrain", "board", "smart_120", "top_ball", "boss_hp", "trap_collect",
              "heart_panel", "friend_trial", "event_main", "extra_chance")
COOP_HINTS = ("coop", "bond", "4p", "think", "event_xmas", "event_santathese", "live_")


# ============================================================================ 共用
def rel(p: str) -> str:
    return os.path.relpath(p, HERE)


def path_device(rp: str) -> Optional[str]:
    s = rp.lower()
    for tok, dev in (("iphone7", "iphone7"), ("iphone8", "iphone8"), ("main16pm", "main16pm"), ("ipad", "ipad"),
                     ("jb7", "iphone7"), ("jb8", "iphone8"), ("16pm", "main16pm"), ("main", "main16pm"),
                     ("i7", "iphone7"), ("i8", "iphone8")):
        if re.search(r"(^|[^a-z0-9])" + tok + r"([^a-z]|$)", s) or tok in ("iphone7", "iphone8", "main16pm", "ipad") and tok in s:
            return dev
    return None


def resolve_device(rp: str, size: Tuple[int, int]) -> Optional[Tuple[str, str, Tuple[float, float, float, float]]]:
    """(裝置, 依據, rect)；尺寸不認得回 None。"""
    if size not in SIZES:
        return None
    dev0, game = SIZES[size]
    dev, src = path_device(rp), "path"
    if dev is None or size not in DEV_SIZES[dev]:
        dev, src = dev0, "size"
    rect = (0.0, 0.0, 1.0, 1.0) if game else PROFILES[dev]["rect"]
    return dev, src, rect


def badge_y(dev: str) -> int:
    return TV.BADGE_Y[dev]


def slot_box(dev: str, k: int) -> Tuple[int, int, int, int]:
    """寬 750 遊戲座標的第 k 格裁切框 (x0, y0, x1, y1)。"""
    bx, by = TV.BADGE_X[k - 1], badge_y(dev)
    return bx + BOX_DX[0], by + BOX_DY[0], bx + BOX_DX[1], by + BOX_DY[1]


def crop_slot(a: Any, dev: str, k: int) -> Image.Image:
    x0, y0, x1, y1 = slot_box(dev, k)
    h, w = a.shape[:2]
    out = np.zeros((y1 - y0, x1 - x0, 3), dtype=np.uint8)
    sx0, sy0, sx1, sy1 = max(0, x0), max(0, y0), min(w, x1), min(h, y1)
    if sx1 > sx0 and sy1 > sy0:
        out[sy0 - y0:sy1 - y0, sx0 - x0:sx1 - x0] = np.clip(a[sy0:sy1, sx0:sx1], 0, 255).astype(np.uint8)
    return Image.fromarray(out).resize((CROP_PX, CROP_PX), Image.BILINEAR)


def write_spec() -> Dict[str, Any]:
    spec: Dict[str, Any] = {
        "version": 1,
        "note": "寬 750 的遊戲畫面（ms.battle.view.load：裁 PROFILES[裝置].rect、LANCZOS 等比縮成寬 750）上的框；"
                "原點＝turn.BADGE_X[k]、turn.BADGE_Y[裝置]（圓牌原位中心）；不等比縮成 128x128（BILINEAR）；超出畫面補黑",
        "crop_px": CROP_PX, "box_dx": list(BOX_DX), "box_dy": list(BOX_DY), "badge_x": list(TV.BADGE_X),
        "jpeg_q": JPEG_Q, "devices": {}}
    for dev in ("iphone8", "iphone7", "ipad", "main16pm"):
        r = PROFILES[dev]["rect"]
        d: Dict[str, Any] = {"badge_y": badge_y(dev), "rect": list(r),
                             "w750_boxes": {str(k): list(slot_box(dev, k)) for k in (1, 2, 3, 4)}, "native_boxes": {}}
        for size, (d0, game) in SIZES.items():
            if size not in DEV_SIZES[dev]:
                continue
            rr = (0.0, 0.0, 1.0, 1.0) if game else r
            W, H = size
            gx0, gy0, gw = rr[0] * W, rr[1] * H, (rr[2] - rr[0]) * W
            s = gw / 750.0
            d["native_boxes"][f"{W}x{H}"] = {
                "rect": list(rr),
                "boxes": {str(k): [round(gx0 + v * s, 1) if i % 2 == 0 else round(gy0 + v * s, 1)
                                   for i, v in enumerate(slot_box(dev, k))] for k in (1, 2, 3, 4)}}
        spec["devices"][dev] = d
    os.makedirs(OUT, exist_ok=True)
    with open(SPEC, "w", encoding="utf-8") as f:
        json.dump(spec, f, ensure_ascii=False, indent=1)
    return spec


# ---- 時間 ----
def _ts(s: str) -> Optional[float]:
    try:
        return datetime.datetime.strptime(s, "%Y%m%d%H%M%S").timestamp()
    except ValueError:
        return None


def path_time(rp: str) -> Tuple[Optional[float], str]:
    m = re.search(r"(20\d{6})-(\d{6})(?:-(\d{3}))?", rp)
    if m:
        t = _ts(m.group(1) + m.group(2))
        if t:
            return t + (int(m.group(3)) / 1000.0 if m.group(3) else 0.0), "name"
    m = re.search(r"(?<![\d])(1[0-2][0-3]\d)-(\d{6})(?!\d)", rp)
    if m:
        t = _ts("2026" + m.group(1) + m.group(2))
        if t:
            return t, "name_mmdd"
    m = re.search(r"(?<!\d)(17\d{8})(?:\.\d+)?(?=[._])", os.path.basename(rp))   # tools/fixtures/gauge/iphone7_1796937539.jpg（epoch 秒）
    if m:
        return float(m.group(1)), "name_epoch"
    m = re.search(r"_(1[0-2][0-3]\d)/[^/]*_([0-2]\d[0-5]\d)\.\w+$", rp)     # ss_1211/xxx_0921.jpg
    if m:
        t = _ts("2026" + m.group(1) + m.group(2) + "00")
        if t:
            return t, "name_hhmm"
    return None, ""


def load_shots_index() -> Dict[str, Dict[str, Any]]:
    """shots.jsonl：'裝置/檔名' → {t, kind(before/after), turn, ss, party, run, stage}。"""
    idx: Dict[str, Dict[str, Any]] = {}
    p = os.path.join(HERE, ".debug_captures", "shots", "shots.jsonl")
    if not os.path.exists(p):
        return idx
    for line in open(p, encoding="utf-8"):
        try:
            r = json.loads(line)
        except ValueError:
            continue
        base = dict(turn=r.get("turn"), ss=r.get("ss"), party=r.get("party"), run=r.get("run"), stage=r.get("stage"),
                    dev=r.get("dev"), n=r.get("n"))
        if r.get("before_jpg"):
            idx[r["before_jpg"]] = dict(base, t=r.get("t"), kind="before")
        if r.get("after_jpg"):
            idx[r["after_jpg"]] = dict(base, t=r.get("t_end") or r.get("t"), kind="after")
    return idx


def load_ss_taps() -> List[Dict[str, Any]]:
    """根目錄 *.log／*.out 的「SS：第 k 顆（…OK 亮了」點擊行。"""
    rx = re.compile(r"^\[(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\] \[(\w+)\] -> tap \([^)]*\) SS：第 (\d) 顆（([^）]*)）")
    out, seen = [], set()
    for f in sorted(os.listdir(HERE)):
        if not (f.endswith(".log") or f.endswith(".out")):
            continue
        try:
            lines = open(os.path.join(HERE, f), encoding="utf-8", errors="replace").read().splitlines()
        except OSError:
            continue
        for ln in lines:
            m = rx.match(ln)
            if m and "OK 亮了" in m.group(4):
                key = (m.group(1), m.group(2), m.group(3))
                if key in seen:
                    continue
                seen.add(key)
                t = datetime.datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S").timestamp()
                out.append(dict(t=t, dev=m.group(2), slot=int(m.group(3)), line=ln.strip(), file=f))
    return out


# ---- OCR 項目 → 寬 750 像素座標 ----
def existing_ocr(path: str, rect: Tuple[float, ...], h750: int, dev: str) -> Optional[List[Dict[str, Any]]]:
    stem = os.path.splitext(path)[0]
    items = None
    for p in (stem + ".vision.json", stem + ".json"):
        if os.path.exists(p):
            try:
                d = json.load(open(p, encoding="utf-8"))
            except (ValueError, OSError):
                continue
            items = d if isinstance(d, list) else d.get("items") if isinstance(d, dict) else None
            if isinstance(items, list) and (not items or isinstance(items[0], dict) and "text" in items[0]):
                break
            items = None
    if items is None:
        return None
    x0, y0, x1, y1 = rect
    by = badge_y(dev)
    out = []
    for i in items:
        try:
            gx = (float(i["x"]) - x0) / (x1 - x0) * 750
            gy = (float(i["y"]) - y0) / (y1 - y0) * h750
        except (KeyError, TypeError, ValueError):
            continue
        if by + BAND_DY[0] <= gy <= by + BAND_DY[1]:
            out.append({"text": str(i.get("text", "")), "x": round(gx, 1), "y": round(gy, 1)})
    return out


# ---- OK 樣板（ss.py 的兩張樣板各自的分數；窗口同 ss.ok_pixel，在寬 750 陣列上算）----
def ok_scores(a: Any, dev: str) -> Tuple[List[float], List[float], List[Optional[List[float]]]]:
    """四格：白字樣板分數、黃字樣板分數、最高分那張樣板對到的位置上「字」（樣板值 ≥7 的像素）的平均 RGB＋位置（寬 750 像素）。
    字的顏色用來分白字 OK（B 高）和黃字 OK（B 低）：兩張樣板的分數本身分不開（亮的格裡約 1/4 黃字樣板分數較高但其實是白字）。"""
    from numpy.lib.stride_tricks import sliding_window_view
    ss = PROFILES[dev]["ss"]
    h = a.shape[0]
    g = a[..., 1].astype(np.float32)
    dl, dr, du, dd = SSM.OK_PIX_WIN
    ws, ys, cols = [], [], []
    for k in (1, 2, 3, 4):
        gx = ss["x"][k - 1]
        x0, x1 = max(0, int(round((gx - dl) * 750))), min(750, int(round((gx + dr) * 750)))
        y0, y1 = max(0, int(round((ss["ok_y"][0] - du) * h))), min(h, int(round((ss["ok_y"][1] + dd) * h)))
        win = g[y0:y1, x0:x1]
        res, pos = [], []
        for t in SSM._glyphs():
            if win.shape[0] < t.shape[0] or win.shape[1] < t.shape[1]:
                res.append(-1.0)
                pos.append(None)
                continue
            w = sliding_window_view(win, t.shape)
            wz = w - w.mean(axis=(2, 3), keepdims=True)
            r = (wz * t).sum(axis=(2, 3)) / (np.sqrt((wz * wz).sum(axis=(2, 3))) + 1e-6)
            res.append(round(float(r.max()), 4))
            pos.append(np.unravel_index(int(r.argmax()), r.shape))
        ws.append(res[0])
        ys.append(res[1])
        bi = 0 if res[0] >= res[1] else 1
        if pos[bi] is None:
            cols.append(None)
            continue
        t = _GLYPH_RAW[bi]
        py, px = pos[bi]
        patch = a[y0 + py:y0 + py + t.shape[0], x0 + px:x0 + px + t.shape[1]].astype(np.float32)
        m = t >= 7
        rgb = patch[m].mean(axis=0) if m.any() else np.zeros(3)
        cols.append([round(float(v), 1) for v in rgb] + [x0 + px + t.shape[1] / 2, y0 + py + t.shape[0] / 2])
    return ws, ys, cols


_GLYPH_RAW = [np.array([[int(c) for c in r] for r in rows]) for rows in (SSM.OK_GLYPH_WHITE, SSM.OK_GLYPH_YELLOW)]


# ============================================================================ scan
def list_files() -> List[Tuple[str, str]]:
    out = []
    for kind, r in ROOTS:
        base = os.path.join(HERE, r)
        for dp, dn, fn in os.walk(base):
            dn[:] = sorted(d for d in dn if not d.startswith("."))
            for f in sorted(fn):
                if kind == "bond" and f.lower().endswith(".jpg") and f[:-4] + ".png" in fn:
                    continue        # 舊圖轉 JPG（ms/core/capture_retention）途中同名兩種都在：只收 png
                if f.lower().endswith(EXTS) and "_zoom" not in f:
                    out.append((kind, os.path.join(dp, f)))
    return out


def scan_one(args: Tuple[str, str]) -> Optional[Dict[str, Any]]:
    kind, path = args
    rp = rel(path)
    try:
        raw = open(path, "rb").read()
        im = Image.open(path)
        size = im.size
    except Exception:
        return None
    r = resolve_device(rp, size)
    if r is None:
        return {"path": rp, "kind": kind, "skip": f"size {size[0]}x{size[1]}"}
    dev, dsrc, rect = r
    try:
        imr = im.convert("RGB")
        pix_sha = hashlib.sha1(np.asarray(imr).tobytes()).hexdigest()
        a = V.load(path, rect)
    except Exception as e:
        return {"path": rp, "kind": kind, "skip": f"load {type(e).__name__}"}
    from build_dataset import battle_signal
    rec: Dict[str, Any] = {"path": rp, "kind": kind, "device": dev, "device_src": dsrc, "size": list(size),
                           "rect": list(rect), "sha_bytes": hashlib.sha1(raw).hexdigest(), "sha_pix": pix_sha,
                           "h750": int(a.shape[0])}
    try:
        bs = battle_signal(a)
        badges = TV.badge_states(a, dev)
        fruit = TV.fruit_states(a, dev)
        okw, oky, okc = ok_scores(a, dev)
    except Exception as e:
        rec["skip"] = f"signal {type(e).__name__}: {e}"
        return rec
    known = sum(1 for k in (1, 2, 3, 4) if badges[k - 1][0] != "?" or fruit[k][0] != "?")
    lit_any = any(max(w, y) >= OK_LIT for w, y in zip(okw, oky))
    battle = bool(bs["ok"]) and (known >= 2 or lit_any)
    rec.update(battle=battle, battle_sig=bs, known_slots=known, badges=[list(b) for b in badges],
               fruit={str(k): list(v) for k, v in fruit.items()}, ok_white=okw, ok_yellow=oky, ok_glyph=okc)
    rec["ocr_file"] = existing_ocr(path, rect, a.shape[0], dev)
    if battle:
        os.makedirs(CROPS, exist_ok=True)
        crops = []
        for k in (1, 2, 3, 4):
            cp = os.path.join(CROPS, f"{pix_sha[:16]}_s{k}.jpg")
            if not os.path.exists(cp):
                crop_slot(a, dev, k).save(cp, quality=JPEG_Q)
            crops.append(rel(cp))
        rec["crops"] = crops
    return rec


def cmd_scan(workers: int) -> None:
    os.makedirs(OUT, exist_ok=True)
    write_spec()
    files = list_files()
    # curated_pool：src 原圖還在而且在掃描範圍內 → 不另外收（manifest 的 src 指回原圖）
    cur_src: Dict[str, str] = {}
    mp = os.path.join(HERE, "ml_work", "curated_pool", "manifest.json")
    if os.path.exists(mp):
        for e in json.load(open(mp, encoding="utf-8")).get("entries", []):
            cur_src[e["dst"]] = e.get("src", "")
    roots = tuple(r + "/" for _, r in ROOTS)
    todo, skipped_cur = [], []
    for kind, p in files:
        rp = rel(p)
        if kind == "curated":
            src = cur_src.get(rp, "")
            if src and src.startswith(roots) and not src.startswith("ml_work/curated_pool") and os.path.exists(os.path.join(HERE, src)):
                skipped_cur.append((rp, src))
                continue
        todo.append((kind, p))
    print(f"[scan] 候選 {len(files)} 張；curated_pool 指回原圖略過 {len(skipped_cur)} 張；要看 {len(todo)} 張（{workers} 個行程）", flush=True)
    recs: List[Dict[str, Any]] = []
    with ProcessPoolExecutor(max_workers=workers) as ex:
        for i, r in enumerate(ex.map(scan_one, todo, chunksize=8), 1):
            if r is not None:
                recs.append(r)
            if i % 500 == 0:
                print(f"[scan] {i}/{len(todo)}", flush=True)
    # 去重：位元組或像素 sha 相同 → 留第一張（ROOTS 順序），其餘記 aliases
    by_b: Dict[str, Dict[str, Any]] = {}
    by_p: Dict[str, Dict[str, Any]] = {}
    keep: List[Dict[str, Any]] = []
    dup = 0
    for r in recs:
        if r.get("skip"):
            keep.append(r)
            continue
        first = by_b.get(r["sha_bytes"]) or by_p.get(r["sha_pix"])
        if first is not None:
            first.setdefault("aliases", []).append(r["path"])
            if first.get("ocr_file") is None and r.get("ocr_file") is not None:
                first["ocr_file"] = r["ocr_file"]
            dup += 1
            continue
        by_b[r["sha_bytes"]] = r
        by_p[r["sha_pix"]] = r
        keep.append(r)
    for rp, src in skipped_cur:
        for r in keep:
            if r.get("path") == src:
                r.setdefault("aliases", []).append(rp)
                break
    with open(FRAMES, "w", encoding="utf-8") as f:
        for r in keep:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    nb = sum(1 for r in keep if r.get("battle"))
    sk = Counter((r.get("skip") or "").split(" ")[0] for r in keep if r.get("skip"))
    print(f"[scan] 寫 {len(keep)} 筆（重複併掉 {dup}）；戰鬥 {nb} 張；略過 {dict(sk)} → {rel(FRAMES)}")


# ============================================================================ ocr
def read_frames() -> List[Dict[str, Any]]:
    return [json.loads(l) for l in open(FRAMES, encoding="utf-8")]


def read_ocr_cache() -> Dict[str, Any]:
    c: Dict[str, Any] = {}
    if os.path.exists(OCR_CACHE):
        for l in open(OCR_CACHE, encoding="utf-8"):
            try:
                d = json.loads(l)
                c[d["key"]] = d["items"]
            except (ValueError, KeyError):
                pass
    return c


def ocr_one(args: Tuple[str, str, str, List[float]]) -> Tuple[str, Optional[List[Dict[str, Any]]]]:
    key, path, dev, rect = args
    from ms.core.devices import vision_ocr
    try:
        a = V.load(os.path.join(HERE, path), tuple(rect))
        by = badge_y(dev)
        y0, y1 = max(0, by + BAND_DY[0]), min(a.shape[0], by + BAND_DY[1])
        band = np.clip(a[y0:y1], 0, 255).astype(np.uint8)
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tf:
            tmp = tf.name
        Image.fromarray(band).save(tmp)
        try:
            items = vision_ocr(tmp)
        finally:
            os.remove(tmp)
        bh = y1 - y0
        return key, [{"text": str(i.get("text", "")), "x": round(float(i["x"]) * 750, 1), "y": round(y0 + float(i["y"]) * bh, 1)}
                     for i in items]
    except Exception:
        return key, None


def cmd_ocr(cap: int, workers: int) -> None:
    frames = [r for r in read_frames() if r.get("battle")]
    cache = read_ocr_cache()
    todo = [(r["sha_pix"], r["path"], r["device"], r["rect"]) for r in frames if r["sha_pix"] not in cache]
    # 上限：ss_1211、SS 點擊附近、shots（有出手紀錄）先跑
    def pri(t):
        p = t[1]
        return (0 if "ss_1211" in p else 1 if "/gauge/" in p else 2 if "shots" in p else 3, p)
    todo.sort(key=pri)
    todo = todo[:max(0, cap - 0)]
    print(f"[ocr] 戰鬥圖 {len(frames)}；快取已有 {len(cache)}；這次跑 {len(todo)}（上限 {cap}、{workers} 個行程）", flush=True)
    n = 0
    with open(OCR_CACHE, "a", encoding="utf-8") as f, ProcessPoolExecutor(max_workers=workers) as ex:
        for key, items in ex.map(ocr_one, todo, chunksize=4):
            if items is not None:
                f.write(json.dumps({"key": key, "items": items}, ensure_ascii=False) + "\n")
                n += 1
            if n and n % 500 == 0:
                f.flush()
                print(f"[ocr] {n}/{len(todo)}", flush=True)
    print(f"[ocr] 完成 {n} 張 → {rel(OCR_CACHE)}")


# ============================================================================ label
def norm_text(t: str) -> str:
    return re.sub(r"\W", "", unicodedata.normalize("NFKC", str(t or ""))).upper()


def slot_of(x: float, y: float, dev: str) -> Optional[int]:
    by = badge_y(dev)
    if not (by + BOX_DY[0] - 10 <= y <= by + BOX_DY[1]):
        return None
    for k in (1, 2, 3, 4):
        bx = TV.BADGE_X[k - 1]
        if bx + BOX_DX[0] <= x < bx + BOX_DX[0] + 141:
            return k
    return None


def ocr_slot_info(items: Optional[List[Dict[str, Any]]], dev: str, h750: int) -> Dict[int, Dict[str, Any]]:
    """每一格 OCR 看到什麼：think（思考中）、go（GO!）、ok_text（像 OK 的字落在 OK 列）、texts。"""
    out: Dict[int, Dict[str, Any]] = {k: {"think": False, "go": False, "ok_text": False, "digit": None, "texts": []}
                                      for k in (1, 2, 3, 4)}
    if items is None:
        return out
    ss = PROFILES[dev]["ss"]
    oy0, oy1 = (ss["ok_y"][0] - SSM.OK_PAD_Y) * h750, (ss["ok_y"][1] + SSM.OK_PAD_Y) * h750
    by = badge_y(dev)
    for it in items:
        k = slot_of(it["x"], it["y"], dev)
        if not k:
            continue
        raw = str(it["text"])
        t = norm_text(raw)
        out[k]["texts"].append(raw)
        if "思" in raw or "考中" in raw:
            out[k]["think"] = True
        if ("GO" in t or t in ("G0", "6O", "C0", "CO!")) and it["y"] <= by + 60:
            out[k]["go"] = True
        if SSM.ok_like(raw) and oy0 <= it["y"] <= oy1 and abs(it["x"] - ss["x"][k - 1] * 750) < ss.get("x_tol", 0.1) * 750:
            out[k]["ok_text"] = True
        m = re.fullmatch(r"(?:OK|ON|OR)?(\d{1,2})", t)
        if m and by - 50 <= it["y"] <= by + 20:
            out[k]["digit"] = int(m.group(1))     # 紅圈數字（OK 右上角或單獨的倒數圓牌）
    return out


def own_index(shots: Dict[str, Dict[str, Any]]) -> Dict[str, List[Tuple[float, float, set]]]:
    """連線 run：裝置 → [(開始, 結束, 本機出手過的格)]（shots.jsonl 的 turn）。"""
    runs: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for v in shots.values():
        if not v.get("t") or not v.get("turn") or not v.get("party") or int(v["party"]) <= 1:
            continue
        d = runs.setdefault((v["dev"], v["run"]), {"t0": v["t"], "t1": v["t"], "slots": set()})
        d["t0"], d["t1"] = min(d["t0"], v["t"]), max(d["t1"], v["t"])
        d["slots"].add(int(v["turn"]))
    out: Dict[str, List[Tuple[float, float, set]]] = defaultdict(list)
    for (dev, _), d in runs.items():
        out[dev].append((d["t0"], d["t1"], d["slots"]))
    return out


def own_slots(idx: Dict[str, List[Tuple[float, float, set]]], dev: str, t: Optional[float]) -> Optional[set]:
    """這台在時間 t 的連線 run 裡出手過的格（run 前後各放 60 秒）；不在任何 run 裡回 None。"""
    if not t:
        return None
    for t0, t1, slots in idx.get(dev, []):
        if t0 - 60 <= t <= t1 + 60:
            return slots
    return None


def solo_or_coop(r: Dict[str, Any], shot: Optional[Dict[str, Any]]) -> str:
    if shot and shot.get("party"):
        return "coop" if int(shot["party"]) > 1 else "solo"
    s = r["path"].lower() + " " + " ".join(r.get("aliases", [])).lower()
    if any(h in s for h in COOP_HINTS):
        return "coop"
    if any(h in s for h in SOLO_HINTS):
        return "solo"
    return "?"


def frame_time(r: Dict[str, Any], shots: Dict[str, Dict[str, Any]]) -> Tuple[Optional[float], str, Optional[Dict[str, Any]]]:
    shot = None
    for p in [r["path"]] + r.get("aliases", []):
        m = re.search(r"(iphone7|iphone8|ipad|main16pm)/([^/]+_(?:before|after)\.jpg)$", p)
        if m and f"{m.group(1)}/{m.group(2)}" in shots:
            shot = shots[f"{m.group(1)}/{m.group(2)}"]
            break
    if shot and shot.get("t"):
        return float(shot["t"]), "shots.jsonl", shot
    for p in [r["path"]] + r.get("aliases", []):
        t, how = path_time(p)
        if t:
            return t, how, shot
    return None, "", shot


def folder_group(rp: str) -> str:
    parts = rp.split("/")[:-1]
    devs = {"iphone7", "iphone8", "ipad", "main16pm", "gauge"}
    parts = [p for p in parts if p.lower() not in devs]
    if parts[:2] == ["ml_work", "curated_pool"]:
        parts = parts[:2] + parts[3:] if len(parts) > 2 else parts
    return "f:" + "/".join(parts)


def ok_variant(glyph: Optional[List[float]]) -> str:
    """OK 字的顏色：白字（B／R 高）＝white、黃字（B／R 低）＝yellow；整體偏暗另標 _dim。"""
    if not glyph:
        return "ambiguous"
    r, g, b = glyph[:3]
    q = b / max(r, 1.0)
    v = "white" if q >= GLYPH_WHITE_Q else "yellow" if q <= GLYPH_YELLOW_Q else "ambiguous"
    return v + ("_dim" if max(r, g, b) < GLYPH_DIM else "")


THINK_BOX = (58, 88, 36, 114)   # 128x128 裁切上「思考中」三個字的範圍（y0, y1, x0, x1；浮起的卡，±3 px 搜尋）
THINK_PIX_YES = 0.45            # 樣板相關 ≥ 這個：思考中（OCR 讀到的 val／test 100 格：5% 分位 0.446、中位數 0.79）
THINK_PIX_NO = 0.30             # ≤ 這個：沒有思考中（單人／出手前的浮起卡 943 格最高 0.27）
THINK_T_FILE = os.path.join(OUT, "think_template.npy")


def crop_br(crop: str) -> float:
    a = np.asarray(Image.open(os.path.join(HERE, crop)), dtype=np.float32)
    return round(float(a[..., 2].mean() / max(a[..., 0].mean(), 1.0)), 4)


def think_template(crops: List[str]) -> Optional[Any]:
    if not crops:
        return None
    y0, y1, x0, x1 = THINK_BOX
    t = np.stack([np.asarray(Image.open(os.path.join(HERE, c)), dtype=np.float32)[y0:y1, x0:x1] for c in crops]).mean(0)
    t -= t.mean()
    t /= np.sqrt((t * t).sum()) + 1e-6
    np.save(THINK_T_FILE, t)
    return t


def think_score(crop: str, t: Optional[Any]) -> Optional[float]:
    if t is None:
        return None
    a = np.asarray(Image.open(os.path.join(HERE, crop)), dtype=np.float32)
    y0, y1, x0, x1 = THINK_BOX
    best = -1.0
    for dy in range(-3, 4):
        for dx in range(-3, 4):
            p = a[y0 + dy:y1 + dy, x0 + dx:x1 + dx]
            p = p - p.mean()
            best = max(best, float((p * t).sum() / (np.sqrt((p * p).sum()) + 1e-6)))
    return round(best, 4)


def label_slot(r: Dict[str, Any], k: int, info: Dict[str, Any], ctx: Dict[str, Any]) -> Dict[str, Any]:
    b_st, b_sc = r["badges"][k - 1]
    f_st, f_sc = r["fruit"][str(k)]
    pos, pos_src = (b_st, "badge") if b_st != "?" else (f_st, "fruit") if f_st != "?" else ("?", "")
    w, y = r["ok_white"][k - 1], r["ok_yellow"][k - 1]
    glyph = (r.get("ok_glyph") or [None] * 4)[k - 1]
    okmax = max(w, y)
    lab: Dict[str, Any] = {"pos": pos, "pos_src": pos_src, "think_pix": ctx.get("think_pix"), "badge": [b_st, b_sc], "fruit": [f_st, f_sc],
                           "ok_white": w, "ok_yellow": y, "ok_glyph_rgb": glyph[:3] if glyph else None, "crop_br": ctx.get("crop_br"),
                           "ocr_texts": info["texts"], "ocr_src": ctx["ocr_src"]}
    # ---------------- turn 頭 ----------------
    tp = ctx.get("think_pix")
    if info["think"]:
        turn, tsrc, tconf = "thinking", "ocr:思考中", 0.9 if pos == "up" else 0.7
    elif pos == "up" and tp is not None and tp >= THINK_PIX_YES:
        turn, tsrc, tconf = "thinking", f"pix:思考中樣板 {tp:.2f}（OCR 沒讀到）", 0.8
    elif pos == "down":
        turn, tsrc, tconf = "idle", f"{pos_src}:down", 0.9 if pos_src == "badge" else 0.8
    elif pos == "up":
        if ctx["shot_turn"] == k and ctx["shot_kind"] == "before":
            turn, tsrc, tconf = "active", "shots.jsonl:before+turn", 0.95
        elif ctx["mode"] == "solo":
            turn, tsrc, tconf = "active", f"{pos_src}:up+solo", 0.85
        elif ctx["own"] and k in ctx["own"] and info["texts"] is not None and ctx["ocr_src"] != "none":
            # 連線：自己的回合自己的畫面不顯示思考中（BATTLE_SPEC §2；12/9～12/11 413 張出手前畫面 0 張有思考中）
            turn, tsrc, tconf = "active", f"{pos_src}:up+本機的格（同 run 出手紀錄 {sorted(ctx['own'])}）+沒有思考中", 0.85
        elif ctx["shot_turn"] is not None and ctx["shot_turn"] != k and ctx["shot_kind"] == "before":
            turn, tsrc, tconf = "unknown", f"{pos_src}:up；本機這發是第 {ctx['shot_turn']} 顆（球在飛？）", 0.0
        elif tp is not None and tp <= THINK_PIX_NO:
            # 純看卡面：浮起而且沒有「思考中」字樣。連線時可能是隊友的球正在飛（隊友那格也浮著），要不要拉弓由執行期另外判斷本機格號
            turn, tsrc, tconf = "active", f"{pos_src}:up+沒有思考中（OCR 沒讀到、樣板 {tp:.2f}；連線、本機格號不明）", 0.7
        else:
            turn, tsrc, tconf = "unknown", f"{pos_src}:up、思考中樣板 {tp if tp is None else round(tp, 2)} 介於中間", 0.0
    else:
        turn, tsrc, tconf = "unknown", "圓牌果實欄都認不出", 0.0
    # ---------------- ss 頭 ----------------
    tapped = ctx["tap_slot"] == k
    variant = None
    if info["go"]:
        ss, ssrc, sconf = "armed", "ocr:GO" + ("+SS點擊日誌" if tapped else ""), 0.95 if tapped else 0.8
    elif okmax >= OK_LIT or info["ok_text"]:
        variant = ok_variant(glyph)
        ss = "ok"
        ssrc = ("pix" if okmax >= OK_LIT else "") + ("+" if okmax >= OK_LIT and info["ok_text"] else "") + ("ocr:OK" if info["ok_text"] else "")
        sconf = 0.9 if okmax >= OK_LIT and info["ok_text"] else 0.8 if okmax >= OK_LIT else 0.6
        if tapped:
            ssrc += "；SS 點擊後 5 秒內但沒讀到 GO"
    elif okmax <= OK_DARK and b_st != "?":
        ss, ssrc, sconf = "none", "pix低+圓牌在", 0.9
    elif tapped:
        ss, ssrc, sconf = "unknown", "SS 點擊後 5 秒內、沒讀到 GO 也沒 OK", 0.0
    elif okmax <= OK_DARK and ctx["ocr_src"] != "none":
        ss, ssrc, sconf = "none", "pix低+圓牌認不出（多半是倒數翻牌動畫）+OCR 沒 GO", 0.6
    else:
        ss, ssrc, sconf = "unknown", f"OK 分數 {okmax:.2f} 介於門檻之間或圓牌認不出", 0.0
    guess = None
    if ss == "ok" and variant.startswith("yellow") and glyph:
        # 整張卡被特效染黃（裁切整體 B／R 很低）或紅色濾鏡（字的 G／R 低）：白字 OK 也會變成「黃字」，不猜階段
        crop_br = ctx.get("crop_br") or 1.0
        if crop_br < TINT_CROP_BR or glyph[1] / max(glyph[0], 1.0) < TINT_GLYPH_GR:
            variant = "tinted"
            ssrc += f"；整張卡染色（裁切 B／R {crop_br:.2f}、字 G／R {glyph[1] / max(glyph[0], 1.0):.2f}），不猜階段"
            sconf = min(sconf, 0.6)
    if ss == "ok":
        guess = {"white": "ok1", "yellow": "ok2"}.get(variant.split("_")[0])
        if guess == "ok2" and info["digit"] is not None:      # 黃字卻有紅圈數字：多半是整張卡被染黃的白字 OK，不猜
            guess, ssrc, sconf = None, ssrc + "；黃字但讀到紅圈數字，不猜階段", min(sconf, 0.5)
    lab.update(turn=turn, turn_src=tsrc, turn_conf=tconf, ss=ss, ss_src=ssrc, ss_conf=sconf, ok_variant=variant,
               ss_guess=guess, ok_digit=info["digit"], near_ss_tap=tapped)
    return lab


def assign_split(groups: Dict[str, Dict[str, Any]], forced: Dict[str, str]) -> Dict[str, str]:
    """依組切（組不拆開）：大組先放，每組放到「放進去之後各類別比例最接近 70/15/15」的 split。
    目標函數＝Σ 權重 ×（該 split 這一類佔全部的比例 − 目標比例）²；總數權重 3、稀有類別（armed、黃字 OK、思考中）權重 2。
    同樣大小的組照組名 sha1 排（固定、可重現）。forced（12/11 09:15～09:25 那段）先放 test。"""
    keys = {"crops": 3.0, "ss:armed": 2.0, "ok:yellow": 2.0, "turn:thinking": 2.0, "ok:white": 1.0,
            "turn:active": 1.0, "ss:none": 1.0, "turn:idle": 1.0}
    tot = Counter()
    for g in groups.values():
        tot.update(g["cnt"])
    have = {sp: Counter() for sp in SPLIT_RATIO}
    split: Dict[str, str] = {}
    for g, sp in forced.items():
        if g in groups:
            split[g] = sp
            have[sp].update(groups[g]["cnt"])

    def cost(h: Dict[str, Counter]) -> float:
        return sum(w * (h[sp][k] / tot[k] - SPLIT_RATIO[sp]) ** 2
                   for k, w in keys.items() if tot[k] for sp in SPLIT_RATIO)

    order = sorted((g for g in groups if g not in split),
                   key=lambda g: (-groups[g]["cnt"]["crops"], hashlib.sha1(g.encode()).hexdigest()))
    for g in order:
        best, best_c = None, None
        for sp in SPLIT_RATIO:
            h = {s2: (have[s2] + groups[g]["cnt"]) if s2 == sp else have[s2] for s2 in SPLIT_RATIO}
            c = cost(h)
            if best_c is None or c < best_c - 1e-12:
                best, best_c = sp, c
        split[g] = best
        have[best].update(groups[g]["cnt"])
    return split


def cmd_label() -> None:
    frames = read_frames()
    cache = read_ocr_cache()
    shots = load_shots_index()
    taps = load_ss_taps()
    own_idx = own_index(shots)
    t_lo = datetime.datetime.strptime(TEST_WINDOW[0], "%Y-%m-%d %H:%M:%S").timestamp()
    t_hi = datetime.datetime.strptime(TEST_WINDOW[1], "%Y-%m-%d %H:%M:%S").timestamp()
    bat = [r for r in frames if r.get("battle")]
    # ---- 時間與組 ----
    timed, untimed = [], []
    for r in bat:
        t, how, shot = frame_time(r, shots)
        r["_t"], r["_t_src"], r["_shot"] = t, how, shot
        (timed if t else untimed).append(r)
    timed.sort(key=lambda r: r["_t"])
    gid, last = None, None
    for r in timed:
        if last is None or r["_t"] - last > GROUP_GAP_S:
            gid = "t:" + datetime.datetime.fromtimestamp(r["_t"]).strftime("%Y%m%d-%H%M")
        r["_group"] = gid
        last = r["_t"]
    for r in untimed:
        r["_group"] = folder_group(r["path"])
    forced = {r["_group"]: "test" for r in timed if t_lo <= r["_t"] <= t_hi}
    forced.update({r["_group"]: "test" for r in bat if "ss_1211" in r["path"] or any("ss_1211" in a for a in r.get("aliases", []))})
    # ---- 「思考中」圖形樣板：OCR 讀到思考中的格（都是浮起的卡）裁切的平均，之後給所有浮起的卡打分數 ----
    infos = {}
    for r in bat:
        ocr_c = cache.get(r["sha_pix"])
        items = (ocr_c or []) + (r.get("ocr_file") or [])
        has = ocr_c is not None or r.get("ocr_file") is not None
        infos[r["path"]] = ocr_slot_info(items if has else None, r["device"], r["h750"])
    think_t = think_template([r["crops"][k - 1] for r in bat for k in (1, 2, 3, 4) if infos[r["path"]][k]["think"]])
    # ---- 標籤 ----
    rows: List[Dict[str, Any]] = []
    for r in bat:
        dev = r["device"]
        ocr_c = cache.get(r["sha_pix"])
        items = (ocr_c or []) + (r.get("ocr_file") or [])
        ocr_src = "+".join(s for s, v in (("band", ocr_c), ("file", r.get("ocr_file"))) if v is not None) or "none"
        info = infos[r["path"]]
        shot = r["_shot"]
        tap_slot = None
        if r["_t"]:
            for tp in taps:
                if tp["dev"] == dev and TAP_ARMED_S[0] <= r["_t"] - tp["t"] <= TAP_ARMED_S[1] \
                        and not (shot and shot.get("kind") == "before"):      # before 圖是點 SS 之前拍的（t 是出手時間）
                    tap_slot = tp["slot"]
        ctx = {"ocr_src": ocr_src, "mode": solo_or_coop(r, shot), "tap_slot": tap_slot,
               "shot_turn": shot.get("turn") if shot else None, "shot_kind": shot.get("kind") if shot else None,
               "own": own_slots(own_idx, dev, r["_t"])}
        for k in (1, 2, 3, 4):
            up = (r["badges"][k - 1][0] if r["badges"][k - 1][0] != "?" else r["fruit"][str(k)][0]) == "up"
            ctx["think_pix"] = think_score(r["crops"][k - 1], think_t) if up or info[k]["think"] else None
            ctx["crop_br"] = crop_br(r["crops"][k - 1]) if max(r["ok_white"][k - 1], r["ok_yellow"][k - 1]) >= OK_LIT else None
            lab = label_slot(r, k, info[k], ctx)
            rows.append({"frame": r["path"], "aliases": r.get("aliases", []), "device": dev, "device_src": r["device_src"],
                         "slot": k, "crop": r["crops"][k - 1], "split_group": r["_group"],
                         "t": r["_t"], "t_src": r["_t_src"], "mode": ctx["mode"],
                         "shot": {kk: shot.get(kk) for kk in ("run", "n", "turn", "ss", "kind", "stage", "party")} if shot else None,
                         **lab})
    # ---- split ----
    groups: Dict[str, Dict[str, Any]] = defaultdict(lambda: {"cnt": Counter()})
    for x in rows:
        c = groups[x["split_group"]]["cnt"]
        c["crops"] += 1
        c["turn:" + x["turn"]] += 1
        c["ss:" + x["ss"]] += 1
        if x["ok_variant"]:
            c["ok:" + x["ok_variant"].split("_")[0]] += 1
    split = assign_split(groups, forced)
    for x in rows:
        x["split"] = split[x["split_group"]]
    # 先寫暫存檔再換上（原子）：ms/core/capture_retention 隨時會讀 manifest 當保護清單，不能讓它讀到寫一半的檔
    with open(MANIFEST + ".tmp", "w", encoding="utf-8") as f:
        for x in rows:
            f.write(json.dumps(x, ensure_ascii=False) + "\n")
    os.replace(MANIFEST + ".tmp", MANIFEST)
    with open(SPLIT + ".tmp", "w", encoding="utf-8") as f:
        json.dump({"ratio": SPLIT_RATIO, "forced_test": sorted(forced), "test_window": TEST_WINDOW,
                   "groups": {g: {"split": split[g], **dict(groups[g]["cnt"])} for g in sorted(groups)},
                   "ss_taps": taps}, f, ensure_ascii=False, indent=1)
    os.replace(SPLIT + ".tmp", SPLIT)
    report(rows)


def report(rows: List[Dict[str, Any]]) -> None:
    def table(title: str, key: str) -> None:
        print(f"\n== {title} ==")
        for head in ("turn", "ss"):
            cls = sorted({x[head] for x in rows})
            print(f"  [{head}] " + " | ".join(f"{c}" for c in cls))
            for v in sorted({x[key] for x in rows}):
                c = Counter(x[head] for x in rows if x[key] == v)
                print(f"    {v:<9}" + "".join(f"{c.get(cl, 0):>9}" for cl in cls) + f"   (共 {sum(c.values())})")
        cv = Counter((x[key], x["ok_variant"]) for x in rows if x["ss"] == "ok")
        print("  [ok_variant] " + "；".join(f"{a}/{b}={n}" for (a, b), n in sorted(cv.items(), key=lambda z: (str(z[0][0]), str(z[0][1])))))
    table("各裝置", "device")
    table("各 split", "split")
    unk_t = sum(1 for x in rows if x["turn"] == "unknown")
    unk_s = sum(1 for x in rows if x["ss"] == "unknown")
    both = sum(1 for x in rows if x["turn"] == "unknown" and x["ss"] == "unknown")
    ng = Counter(x["split"] for x in {x["split_group"]: x for x in rows}.values())
    print(f"\n裁切共 {len(rows)} 張（{len(rows) // 4} 張畫面）；turn unknown {unk_t}、ss unknown {unk_s}、兩頭都 unknown {both}；"
          f"組數 {dict(ng)}")


# ============================================================================ mosaic
def _font(sz: int) -> Any:
    for p in ("/System/Library/Fonts/PingFang.ttc", "/System/Library/Fonts/STHeiti Light.ttc",
              "/System/Library/Fonts/Hiragino Sans GB.ttc", "/Library/Fonts/Arial Unicode.ttf"):
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, sz)
            except OSError:
                pass
    return ImageFont.load_default()


def cmd_mosaic(rows_spec: Optional[List[Tuple[str, List[Dict[str, Any]]]]] = None) -> None:
    rows = [json.loads(l) for l in open(MANIFEST, encoding="utf-8")]
    if rows_spec is None:
        rows_spec = pick_tiles(rows)
    T, CAP, PADX = 128, 34, 6
    ncol = max(len(t) for _, t in rows_spec)
    LBL = 150
    W = LBL + ncol * (T + PADX)
    H = sum(T + CAP + 10 for _ in rows_spec) + 10
    sheet = Image.new("RGB", (W, H), (24, 24, 28))
    d = ImageDraw.Draw(sheet)
    f1, f2 = _font(14), _font(11)
    md = ["# hud_ss_samples.jpg 每格來源", "", "由 `tools/vision/hud_dataset.py mosaic` 產生；列＝視覺群組，格＝真實 128x128 裁切。", ""]
    y = 10
    n = 0
    for title, tiles in rows_spec:
        d.multiline_text((6, y + 4), title, font=f1, fill=(255, 230, 120))
        md += [f"## {title.replace(chr(10), ' ')}", ""]
        for i, x in enumerate(tiles):
            n += 1
            im = Image.open(os.path.join(HERE, x["crop"])).convert("RGB")
            xx = LBL + i * (T + PADX)
            sheet.paste(im, (xx, y))
            cap1 = f"#{n} {x.get('_cap', x['ss'])}"
            cap2 = f"{x['device'].replace('iphone', 'i').replace('main16pm', 'm16')} s{x['slot']} {short_src(x)}"
            d.text((xx, y + T + 2), cap1, font=f2, fill=(255, 255, 255))
            d.text((xx, y + T + 16), cap2, font=f2, fill=(180, 200, 255))
            md.append(f"- #{n}：{x.get('_cap', x['ss'])}｜{x['device']} 第 {x['slot']} 格｜`{x['frame']}`｜turn={x['turn']}（{x['turn_src']}）"
                      f"｜ss={x['ss']}（{x['ss_src']}）｜OK 白 {x['ok_white']:.2f}／黃 {x['ok_yellow']:.2f}｜OCR {x['ocr_texts']}｜split={x['split']}")
        md.append("")
        y += T + CAP + 10
    sheet.save(MOSAIC, quality=90)
    with open(MOSAIC_MD, "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")
    print(f"[mosaic] {n} 格 → {rel(MOSAIC)}、{rel(MOSAIC_MD)}")


def short_src(x: Dict[str, Any]) -> str:
    """格子第二行的短來源：來源資料夾縮寫＋檔名尾巴（完整路徑在 .md）。"""
    p = x["frame"]
    head = {"tools": "fx", ".debug_captures": "dc", "ml_work": "cp", "recordings": "rec"}.get(p.split("/")[0], "?")
    b = os.path.splitext(os.path.basename(p))[0]
    return f"{head}:{b[-11:]}"


# 聯絡表裡「看過才挑」的格（2026-12-11 逐張看過裁切）：(畫面, 第幾格, 說明)
SEQ_OK_STAGE = [   # iPhone 8 第 3 格（同一張卡 K.L），12/11 02:08～02:14 同一間連線房：倒數紅圈每一發（任何人出手）減 1，
    # 到 0 變成白字 OK＋新的紅圈數字（8），數字繼續減到 0 變成黃字 OK、沒有數字
    (".debug_captures/shots/iphone8/20261211-020723_001_before.jpg", 3, "倒數 12"),
    (".debug_captures/shots/iphone8/20261211-020723_002_before.jpg", 3, "倒數 8"),
    (".debug_captures/shots/iphone8/20261211-020723_002_after.jpg", 3, "倒數 7"),
    (".debug_captures/shots/iphone8/20261211-020723_003_before.jpg", 3, "倒數 1"),
    (".debug_captures/shots/iphone8/20261211-020723_003_after.jpg", 3, "白 OK8"),
    (".debug_captures/shots/iphone8/20261211-020723_004_before.jpg", 3, "白 OK2"),
    (".debug_captures/shots/iphone8/20261211-020723_005_before.jpg", 3, "黃 OK"),
    (".debug_captures/shots/iphone8/20261211-020723_006_after.jpg", 3, "黃 OK"),
]
SEQ_SS_USE = [     # 點 SS 前後：出手前（點之前拍）→ 放手後驗證圖（GO!）→ 這一發結束（紅圈重設）
    (".debug_captures/shots/iphone8/20261211-101141_006_before.jpg", 4, "點前 OK10"),
    (".debug_captures/bond/iphone8/gauge/20261211-101638-346_4_ok.jpg", 4, "放手後 GO!"),
    (".debug_captures/shots/iphone8/20261211-101141_006_after.jpg", 4, "結束 11"),
    (".debug_captures/shots/ipad/20261211-101139_003_before.jpg", 2, "點前 OK6"),
    (".debug_captures/bond/ipad/gauge/20261211-101803-344_2_unknown.jpg", 2, "放手後 GO!"),
    (".debug_captures/shots/ipad/20261211-101139_003_after.jpg", 2, "結束 11"),
]
WHITE_NO_DIGIT = [  # 白字 OK 但沒有紅圈數字（紅色小龍，都在第 4 格）
    ("tools/fixtures/boss_hp_1208/iphone7_20261204-090204_020_end.jpg", 4, "白 OK 無數字"),
    ("tools/fixtures/countdown/iphone7/20261204-085533_020_before.jpg", 4, "白 OK 無數字"),
    ("tools/fixtures/training/live1111/iphone8_timeout_slot1b.png", 4, "白 OK 無數字"),
    ("tools/fixtures/trap_collect_1208/20261208-131416_006_before.jpg", 4, "白 OK 無數字"),
]


def pick_tiles(rows: List[Dict[str, Any]]) -> List[Tuple[str, List[Dict[str, Any]]]]:
    """聯絡表的列：自動挑（跨裝置輪流、同一張畫面最多一格、順序照裁切檔名 sha1 固定）＋上面看過才挑的序列。"""
    idx = {(p, x["slot"]): x for x in rows for p in [x["frame"]] + x.get("aliases", [])}

    def fixed(lst: List[Tuple[str, int, str]]) -> List[Dict[str, Any]]:
        return [dict(idx[(p, k)], _cap=c) for p, k, c in lst if (p, k) in idx]

    def take(cands: List[Dict[str, Any]], n: int, cap: str) -> List[Dict[str, Any]]:
        cands = sorted(cands, key=lambda x: hashlib.sha1((x["crop"]).encode()).hexdigest())
        by_dev: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        for x in cands:
            by_dev[x["device"]].append(x)
        out, used = [], set()
        while len(out) < n and any(by_dev.values()):
            for dv in sorted(by_dev):
                while by_dev[dv]:
                    x = by_dev[dv].pop(0)
                    if x["frame"] in used:
                        continue
                    used.add(x["frame"])
                    out.append(dict(x, _cap=cap))
                    break
                if len(out) >= n:
                    break
        return out

    ok = [x for x in rows if x["ss"] == "ok"]
    dim = lambda x: (x.get("ok_variant") or "").endswith("_dim") or x["turn"] == "thinking"
    spec = [
        ("SS none\n只有倒數紅圈", take([x for x in rows if x["ss"] == "none" and x["turn"] == "idle"], 5, "none")),
        ("白字 OK＋紅圈數字\n（猜 ok1：還差 N\n回合到第 2 段）",
         take([x for x in ok if x["ok_variant"] == "white" and x["ok_digit"] is not None and not dim(x)], 5, "白OK+數字")
         + take([x for x in ok if x["ok_variant"] == "white" and x["ok_digit"] is not None and dim(x)], 2, "白OK 變暗")),
        ("白字 OK、沒有數字\n（第 3 種？）", fixed(WHITE_NO_DIGIT)),
        ("黃字 OK 紅底黃框\n沒有數字\n（猜 ok2：第 2 段）",
         take([x for x in ok if x["ss_guess"] == "ok2" and not dim(x)], 5, "黃OK")
         + take([x for x in ok if x["ss_guess"] == "ok2" and dim(x)], 2, "黃OK 變暗")),
        ("整張卡染色\n（染黃／紅色濾鏡）\n不猜階段", take([x for x in ok if x["ok_variant"] == "tinted"], 4, "染色 OK")),
        ("時間序列\n同一張卡 K.L\niPhone8 第 3 格\n12/11 02:08～02:14", fixed(SEQ_OK_STAGE)),
        ("點 SS 前後\n（日誌有 SS 點擊）", fixed(SEQ_SS_USE)),
        ("armed?\nGO!（放手後拍到）", take([x for x in rows if x["ss"] == "armed"], 6, "GO!")),
        ("turn active\n浮起、沒有思考中", take([x for x in rows if x["turn"] == "active" and x["turn_conf"] >= 0.85], 5, "active")),
        ("turn thinking\n思考中", take([x for x in rows if x["turn"] == "thinking"], 5, "thinking")),
        ("turn idle", take([x for x in rows if x["turn"] == "idle"], 3, "idle")),
    ]
    return [(t, v) for t, v in spec if v]


# ============================================================================
def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["scan", "ocr", "label", "mosaic", "all", "spec"])
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--ocr-workers", type=int, default=4)
    ap.add_argument("--ocr-cap", type=int, default=6000, help="這次最多跑幾張本機 OCR（快取過的不算）")
    a = ap.parse_args()
    if a.cmd == "spec":
        write_spec()
        print(f"[spec] → {rel(SPEC)}")
    if a.cmd in ("scan", "all"):
        cmd_scan(a.workers)
    if a.cmd in ("ocr", "all"):
        cmd_ocr(a.ocr_cap, a.ocr_workers)
    if a.cmd in ("label", "all"):
        cmd_label()
    if a.cmd in ("mosaic", "all"):
        cmd_mosaic()


if __name__ == "__main__":
    main()
