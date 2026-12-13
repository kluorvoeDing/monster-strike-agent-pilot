"""
下方 HUD 卡片小圖（ml_work/hud/crops，128x128）→ Gemini「5x5 編號聯絡表」標註 turn／ss。只讀寫 ml_work/hud/，不碰手機。
**label 會花 API 費用**（一張聯絡表＝一次請求，不是每張小圖一次）；select／build／merge 不花錢。

子命令：
  select  依桶挑小圖 → ml_work/hud/gemini_select.json（各桶原始數與去重後數）
          python3 tools/vision/hud_gemini_mosaic.py select
  build   每 25 張一張聯絡表（同一台裝置、固定種子打亂）→ ml_work/hud/mosaics/mNNN.jpg＋mNNN.json（# → crop），
          另產生 legend.jpg（參考範例，和聯絡表一起送）
          python3 tools/vision/hud_gemini_mosaic.py build
  label   送 legend＋聯絡表給 Gemini，結果快取到 ml_work/hud/gemini_mosaic_labels.jsonl
          （鍵＝mosaic id＋prompt 版本＋模型＋mapping 雜湊；已有就跳過）
          python3 tools/vision/hud_gemini_mosaic.py label --only m001
          python3 tools/vision/hud_gemini_mosaic.py label --limit 5
  merge   把 gemini_turn／gemini_ss／gemini_mosaic 寫回 manifest.jsonl（先備份 manifest.pre_gemini.jsonl），印一致率
          python3 tools/vision/hud_gemini_mosaic.py merge

參考線（每台裝置一條，畫在每格上）：
  小圖上緣 y≈9～13 是卡片列上方面板的橘色橫條，不論卡片有沒有浮起都看得到；平躺（idle）的卡片之上，
  橘色會一路延伸到卡片上緣（y≈18～19），浮起（active／thinking）的卡片會蓋住這段，橘色在 y≈14 就斷掉。
  所以參考線＝「平躺卡片的上緣」：取該裝置 turn=idle 且 turn_conf>=0.9 的小圖（最多 300 張，種子 0），
  中間 x=20..110 每列算橘色像素比例（R>190、110<G<220、B<90），從 y=5 往下找第一段比例>0.5 的連續列，
  這段最後一列＋1＝卡片上緣，取中位數（128 px 小圖座標）。實際值寫在每個 mNNN.json 的 ref_line。
  浮起的卡片會越過這條線約 5 px（128 px 尺度）。

金鑰從 .env 的 GEMINI_API_KEY 讀（同 auto_label_gemini.py），任何輸出都不會出現金鑰原文。
"""
import argparse
import hashlib
import json
import os
import random
import re
import shutil
import sys
import time
from collections import Counter, defaultdict
from typing import Any, Dict, List, Optional

HERE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(HERE, "tools", "vision"))
import auto_label_gemini as alg  # noqa: E402  只借用 read_env／mask／DEFAULT_MODEL，不改它的狀態

HUD = os.path.join(HERE, "ml_work", "hud")
MANIFEST = os.path.join(HUD, "manifest.jsonl")
MANIFEST_BAK = os.path.join(HUD, "manifest.pre_gemini.jsonl")
SELECT = os.path.join(HUD, "gemini_select.json")
MOS_DIR = os.path.join(HUD, "mosaics")
LABELS = os.path.join(HUD, "gemini_mosaic_labels.jsonl")
ERRLOG = os.path.join(HUD, "gemini_errors.log")
LEGEND = os.path.join(MOS_DIR, "legend.jpg")

PROMPT_VERSION = 1
TILES = 25
COLS = 5
TILE_W, TILE_H = 164, 200          # 小圖原框 146x178（遊戲座標）→ 還原比例
STRIP_H = 30                       # 編號條（在圖片外面）
FRAME = 6                          # 灰框；參考線的刻度畫在框上（圖外）
GAP = 8
FONT_PATH = "/System/Library/Fonts/Supplemental/Arial Bold.ttf"
TURNS = ["active", "thinking", "idle", "unclear"]
SSES = ["none", "ok1", "ok2", "armed", "unclear"]


def log(*a: Any) -> None:
    print(alg.mask(" ".join(str(x) for x in a)), flush=True)


def load_rows() -> List[Dict[str, Any]]:
    with open(MANIFEST, encoding="utf-8") as fh:
        return [json.loads(l) for l in fh if l.strip()]


def atomic_write(path: str, text: str) -> None:
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(tmp, path)


def has_go(r: Dict[str, Any]) -> bool:
    return any("GO" in str(t).upper() for t in (r.get("ocr_texts") or []))


# ---------------- select ----------------
def cmd_select(args: Any) -> None:
    rows = load_rows()
    rng = random.Random(args.seed)
    buckets: Dict[str, List[Dict[str, Any]]] = {
        "unknown_ok": [r for r in rows if r["turn"] == "unknown" and r["ss"] == "ok"],
        "active_ok2": [r for r in rows if r["turn"] == "active" and r.get("ss_guess") == "ok2"],
        "thinking_ok2": [r for r in rows if r["turn"] == "thinking" and r.get("ss_guess") == "ok2"],
        "armed_or_go": [r for r in rows if r["ss"] == "armed" or has_go(r)],
    }
    pool = [r for r in rows if r["turn"] == "active" and r.get("ss_guess") == "ok1"]
    buckets["active_ok1_sample"] = rng.sample(pool, min(args.n_active_ok1, len(pool)))
    pool = [r for r in rows if r.get("ok_variant") == "white" and r.get("ok_digit") is None]
    buckets["white_nodigit_sample"] = rng.sample(pool, min(args.n_white_nodigit, len(pool)))
    sel: Dict[str, Dict[str, Any]] = {}
    for b, rs in buckets.items():
        for r in rs:
            e = sel.setdefault(r["crop"], {"crop": r["crop"], "device": r["device"], "buckets": []})
            e["buckets"].append(b)
    items = sorted(sel.values(), key=lambda e: e["crop"])
    dev = Counter(e["device"] for e in items)
    n_mos = sum(-(-n // TILES) for n in dev.values())
    out = {"seed": args.seed, "created": time.strftime("%Y-%m-%dT%H:%M:%S"),
           "bucket_counts_raw": {b: len(rs) for b, rs in buckets.items()},
           "bucket_counts_first": dict(Counter(e["buckets"][0] for e in items)),
           "unique": len(items), "per_device": dict(dev), "mosaics_planned": n_mos, "items": items}
    atomic_write(SELECT, json.dumps(out, ensure_ascii=False, indent=1))
    log("各桶（原始）：", out["bucket_counts_raw"])
    log("去重後", len(items), "張；各裝置", dict(dev), "；預計聯絡表", n_mos, "張")
    if n_mos > 30:
        log("!! 超過 30 張聯絡表，先回報再決定")


# ---------------- build ----------------
def orange_profile(path: str) -> Any:
    import numpy as np
    from PIL import Image
    a = np.asarray(Image.open(path).convert("RGB")).astype(int)[:, 20:110]
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    return ((r > 190) & (g > 110) & (g < 220) & (b < 90)).mean(1)


def card_top(path: str) -> Optional[int]:
    p = orange_profile(path)
    y = 5
    while y < 45 and p[y] <= 0.5:
        y += 1
    if y >= 45:
        return None
    while y < 60 and p[y] > 0.5:
        y += 1
    return y


def ref_lines(rows: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    import numpy as np
    out = {}
    for dev in sorted({r["device"] for r in rows}):
        c = [r for r in rows if r["device"] == dev and r["turn"] == "idle" and (r.get("turn_conf") or 0) >= 0.9]
        c = random.Random(0).sample(c, min(300, len(c)))
        tops = [t for t in (card_top(os.path.join(HERE, r["crop"])) for r in c) if t is not None]
        out[dev] = {"y128": float(np.median(tops)) if tops else None, "n": len(tops),
                    "p10": float(np.percentile(tops, 10)) if tops else None,
                    "p90": float(np.percentile(tops, 90)) if tops else None}
    return out


def font(size: int) -> Any:
    from PIL import ImageFont
    try:
        return ImageFont.truetype(FONT_PATH, size)
    except OSError:
        return ImageFont.load_default()


def render_tile(crop_path: str, label: str, ref_y128: Optional[float], label_size: int = 24) -> Any:
    """一格：上方編號條（白底黑字，在圖外）＋灰色細框＋還原比例的小圖＋參考線（青色虛線，框外兩側有刻度）。"""
    from PIL import Image, ImageDraw
    W, H = TILE_W + 2 * FRAME, STRIP_H + TILE_H + 2 * FRAME
    t = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(t)
    f = font(label_size)
    tw = d.textlength(label, font=f)
    d.text(((W - tw) / 2, 2), label, fill="black", font=f)
    d.rectangle([0, STRIP_H, W - 1, H - 1], fill=(110, 110, 110))
    im = Image.open(crop_path).convert("RGB").resize((TILE_W, TILE_H), Image.LANCZOS)
    t.paste(im, (FRAME, STRIP_H + FRAME))
    if ref_y128 is not None:
        y = STRIP_H + FRAME + round(ref_y128 * TILE_H / 128)
        for x in range(FRAME, FRAME + TILE_W, 10):
            x1 = min(x + 6, FRAME + TILE_W - 1)
            d.line([x, y + 1, x1, y + 1], fill=(0, 0, 0), width=1)
            d.line([x, y, x1, y], fill=(0, 255, 255), width=1)
        d.rectangle([0, y - 1, FRAME - 1, y + 1], fill=(0, 255, 255))
        d.rectangle([W - FRAME, y - 1, W - 1, y + 1], fill=(0, 255, 255))
    return t


def sheet(tiles: List[Any], cols: int, title: str) -> Any:
    from PIL import Image, ImageDraw
    tw, th = tiles[0].size
    rows_n = -(-len(tiles) // cols)
    TH = 34
    S = Image.new("RGB", (GAP + cols * (tw + GAP), TH + GAP + rows_n * (th + GAP)), (235, 235, 235))
    ImageDraw.Draw(S).text((GAP, 4), title, fill="black", font=font(22))
    for i, t in enumerate(tiles):
        S.paste(t, (GAP + (i % cols) * (tw + GAP), TH + GAP + (i // cols) * (th + GAP)))
    return S


def legend_rows(rows: List[Dict[str, Any]], selected: set) -> List[Dict[str, Any]]:
    """legend 的參考格：盡量用不在選取集裡、turn_conf>=0.9 的行。用固定種子挑。"""
    rng = random.Random(7)
    # turn_conf：idle＋OK 的行全是 0.8、armed 最高 0.85，所以門檻 0.8（turn 範例本身多半 0.9 以上）
    hi = [r for r in rows if (r.get("turn_conf") or 0) >= 0.8 and r["ss"] in ("none", "ok", "armed")
          and r["device"] in ("iphone8", "iphone7")]

    def pick(name: str, cond: Any, allow_selected: bool = False) -> Optional[Dict[str, Any]]:
        c = [r for r in hi if cond(r) and (allow_selected or r["crop"] not in selected)]
        if not c:
            return None
        r = dict(rng.choice(c))
        r["legend"] = name
        return r

    want = [
        ("ACTIVE (raised) / ss none", lambda r: r["turn"] == "active" and r["ss"] == "none" and r["turn_conf"] >= 0.9),
        ("IDLE / ss none (red number circle, no OK)", lambda r: r["turn"] == "idle" and r["ss"] == "none" and r["turn_conf"] >= 0.9),
        ("THINKING / ss none", lambda r: r["turn"] == "thinking" and r["ss"] == "none" and r["turn_conf"] >= 0.9),
        ("IDLE / ok1 (white OK + red digit badge)", lambda r: r["turn"] == "idle" and r.get("ss_guess") == "ok1"
         and r.get("ok_variant") == "white" and r.get("ok_digit") is not None),
        ("ACTIVE / ok1", lambda r: r["turn"] == "active" and r.get("ss_guess") == "ok1" and r.get("ok_digit") is not None),
        ("IDLE / ok2 (yellow OK)", lambda r: r["turn"] == "idle" and r.get("ok_variant") == "yellow"),
        ("THINKING / ok1", lambda r: r["turn"] == "thinking" and r.get("ss_guess") == "ok1" and r.get("ok_digit") is not None),
    ]
    out = [p for p in (pick(n, c) for n, c in want) if p]
    g = pick("ACTIVE / armed (GO!)", lambda r: r["ss"] == "armed", allow_selected=True)
    if g:
        out.append(g)
    return out


def cmd_build(args: Any) -> None:
    if not os.path.exists(SELECT):
        sys.exit("先跑 select")
    with open(SELECT, encoding="utf-8") as fh:
        sel = json.load(fh)
    rows = load_rows()
    os.makedirs(MOS_DIR, exist_ok=True)
    refs = ref_lines(rows)
    log("參考線（128 px 小圖的 y）：", {d: (v["y128"], v["n"], v["p10"], v["p90"]) for d, v in refs.items()})
    for f_ in os.listdir(MOS_DIR):
        if re.fullmatch(r"m\d{3}\.(jpg|json)", f_):
            os.remove(os.path.join(MOS_DIR, f_))
    by_dev: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for e in sel["items"]:
        by_dev[e["device"]].append(e)
    rng = random.Random(args.seed)
    k = 0
    index = []
    for dev in sorted(by_dev):
        items = sorted(by_dev[dev], key=lambda e: e["crop"])
        rng.shuffle(items)
        n_ch = -(-len(items) // TILES)                 # 平均分（避免最後一張只有 1～2 格）
        bounds = [round(j * len(items) / n_ch) for j in range(n_ch + 1)]
        for j0 in range(n_ch):
            k += 1
            chunk = items[bounds[j0]:bounds[j0 + 1]]
            mid = f"m{k:03d}"
            ref = refs[dev]["y128"]
            tiles = [render_tile(os.path.join(HERE, e["crop"]), f"#{j + 1:02d}", ref) for j, e in enumerate(chunk)]
            S = sheet(tiles, COLS, f"SHEET {mid}  ({len(chunk)} tiles)  cyan dashed line = top edge of a resting card")
            S.save(os.path.join(MOS_DIR, mid + ".jpg"), quality=92)
            mapping = {f"{j + 1}": e["crop"] for j, e in enumerate(chunk)}
            meta = {"id": mid, "device": dev, "n_tiles": len(chunk), "ref_line": {"y128": ref, "tile_y": round(ref * TILE_H / 128)
                    if ref is not None else None, "from": refs[dev]}, "tile_px": [TILE_W, TILE_H],
                    "map": mapping, "buckets": {f"{j + 1}": e["buckets"] for j, e in enumerate(chunk)},
                    "map_hash": hashlib.sha1(json.dumps(mapping, sort_keys=True).encode()).hexdigest()[:12]}
            atomic_write(os.path.join(MOS_DIR, mid + ".json"), json.dumps(meta, ensure_ascii=False, indent=1))
            index.append((mid, dev, len(chunk)))
    # legend（iPhone 7/8 的範例；參考線用該裝置的）
    sel_set = {e["crop"] for e in sel["items"]}
    L = legend_rows(rows, sel_set)
    ltiles = [render_tile(os.path.join(HERE, r["crop"]), f"{chr(65 + i)}", refs[r["device"]]["y128"]) for i, r in enumerate(L)]
    LS = sheet(ltiles, 4, "LEGEND (examples, do not label)")
    LS.save(LEGEND, quality=92)
    leg = [{"tile": chr(65 + i), "legend": r["legend"], "crop": r["crop"], "device": r["device"], "turn": r["turn"],
            "ss": r["ss"], "ss_guess": r.get("ss_guess"), "ok_digit": r.get("ok_digit"),
            "in_selection": r["crop"] in sel_set} for i, r in enumerate(L)]
    atomic_write(os.path.join(MOS_DIR, "legend.json"), json.dumps(leg, ensure_ascii=False, indent=1))
    log(f"聯絡表 {len(index)} 張：", ", ".join(f"{m}({d},{n})" for m, d, n in index))
    log("legend：", os.path.relpath(LEGEND, HERE), [l["legend"] for l in leg])


# ---------------- label ----------------
def legend_text() -> str:
    p = os.path.join(MOS_DIR, "legend.json")
    with open(p, encoding="utf-8") as fh:
        leg = json.load(fh)
    return "\n".join(f"  {l['tile']}: {l['legend']}" for l in leg)


PROMPT = """You are labeling training data for the mobile game Monster Strike (モンスト).
Each tile is a crop of ONE character card from the bottom team panel during battle. Tiles are numbered by the
"#NN" text in the white strip ABOVE each tile; that number is the tile index, it is NOT part of the game UI.
The thin cyan dashed line drawn across each tile marks where the TOP EDGE of a card sits when the card is resting.
Above the card there is an orange/gold panel bar.

First image = LEGEND with reference examples (tiles A, B, C, ...); do NOT label the legend:
{legend}

Second image = SHEET {mid} with {n} tiles (#01 .. #{n:02d}). Label EVERY tile on the SHEET.

Field "turn":
- "active": the card is RAISED / floating up: its top edge is clearly ABOVE the cyan line (the orange bar between
  the line and the card top is covered), often with a bright/glowing frame. It is this slot's turn to shoot.
- "thinking": a blue/cyan "思考中" (thinking) text overlay is on the card (a co-op teammate is deciding).
  If "思考中" is visible, answer "thinking" even when the card is also raised.
- "idle": the card rests normally: its top edge is at the cyan line, orange bar visible right down to the card.
- "unclear": you truly cannot tell.

Field "ss" (strike-shot state, shown at the card's top-left):
- EVERY card always has a red circle with a white number at its top-left (the strike-shot countdown). A red number
  circle WITHOUT any "OK" text means ss = "none".
- "ok1": a WHITE "OK" glyph at the top-left WITH a small red circular badge containing a number attached to the OK
  (usually at its upper right). Stage 1 of a two-stage strike shot.
- "ok2": a YELLOW "OK" (often on a red/yellow glowing frame) with NO number badge; ALSO a WHITE "OK" that has NO red
  number badge next to it. Strike shot at max.
- "armed": "GO!" is shown on the card (strike shot already activated).
- "none": no OK and no GO! on the card (just the normal red number circle).
- "unclear": the top-left is covered or too blurry to decide.

Return strictly a JSON array with exactly {n} objects, one per tile, ordered by n:
[{{"n":1,"turn":"active|thinking|idle|unclear","ss":"none|ok1|ok2|armed|unclear"}}, ...]
"""


def schema(types: Any) -> Any:
    return types.Schema(
        type=types.Type.ARRAY,
        items=types.Schema(
            type=types.Type.OBJECT,
            properties={"n": types.Schema(type=types.Type.INTEGER),
                        "turn": types.Schema(type=types.Type.STRING, enum=TURNS),
                        "ss": types.Schema(type=types.Type.STRING, enum=SSES)},
            required=["n", "turn", "ss"], property_ordering=["n", "turn", "ss"]))


def load_cache() -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    if os.path.exists(LABELS):
        with open(LABELS, encoding="utf-8") as fh:
            for l in fh:
                try:
                    r = json.loads(l)
                except ValueError:
                    continue
                out[r["key"]] = r
    return out


def cache_key(meta: Dict[str, Any], model: str) -> str:
    return f"{meta['id']}|p{PROMPT_VERSION}|{model}|{meta['map_hash']}"


def check_labels(objs: Any, n: int) -> Optional[str]:
    if not isinstance(objs, list):
        return "不是 list"
    ns = []
    for o in objs:
        if not isinstance(o, dict) or o.get("turn") not in TURNS or o.get("ss") not in SSES:
            return f"欄位不合法：{str(o)[:80]}"
        ns.append(o.get("n"))
    if sorted(ns) != list(range(1, n + 1)):
        return f"n 不是 1..{n}：{ns}"
    return None


def cmd_label(args: Any) -> None:
    env = alg.read_env()
    key = os.environ.get("GEMINI_API_KEY") or env.get("GEMINI_API_KEY")
    if not key:
        sys.exit(".env 沒有 GEMINI_API_KEY")
    alg._SECRETS.append(key)
    model = args.model or os.environ.get("GEMINI_VISION_MODEL") or env.get("GEMINI_VISION_MODEL") or alg.DEFAULT_MODEL
    metas = []
    for f_ in sorted(os.listdir(MOS_DIR)):
        if re.fullmatch(r"m\d{3}\.json", f_):
            with open(os.path.join(MOS_DIR, f_), encoding="utf-8") as fh:
                metas.append(json.load(fh))
    if args.only:
        want = {s.strip() for s in args.only.split(",")}
        metas = [m for m in metas if m["id"] in want]
    cache = load_cache()
    todo = [m for m in metas if args.force or cache_key(m, model) not in cache]
    if args.limit:
        todo = todo[:args.limit]
    log(f"模型 {model}　prompt v{PROMPT_VERSION}　聯絡表 {len(metas)}　已快取 {len(metas) - len([m for m in metas if cache_key(m, model) not in cache])}"
        f"　這次送 {len(todo)}")
    if not todo:
        return
    from google import genai
    from google.genai import errors, types
    client = genai.Client(api_key=key, http_options=types.HttpOptions(timeout=args.timeout * 1000))
    cfg_kw: Dict[str, Any] = dict(response_mime_type="application/json", response_schema=schema(types),
                                  temperature=args.temperature, max_output_tokens=8192)
    level = args.thinking_level or (None if re.match(r"(models/)?gemini-[12]", model) else "low")
    if level and level != "none":
        cfg_kw["thinking_config"] = types.ThinkingConfig(thinking_level=level.upper())
    elif re.match(r"(models/)?gemini-2", model):
        cfg_kw["thinking_config"] = types.ThinkingConfig(thinking_budget=0)
    if args.media_resolution:
        cfg_kw["media_resolution"] = getattr(types.MediaResolution, "MEDIA_RESOLUTION_" + args.media_resolution.upper())
    cfg = types.GenerateContentConfig(**cfg_kw)
    with open(LEGEND, "rb") as fh:
        legend_bytes = fh.read()
    ltxt = legend_text()
    usage_tot: Counter = Counter()
    first = True
    for m in todo:
        if not first:
            time.sleep(args.sleep)
        first = False
        with open(os.path.join(MOS_DIR, m["id"] + ".jpg"), "rb") as fh:
            mos = fh.read()
        prompt = PROMPT.format(legend=ltxt, mid=m["id"], n=m["n_tiles"])
        parts = ["LEGEND (reference examples, do not label):",
                 types.Part.from_bytes(data=legend_bytes, mime_type="image/jpeg"),
                 f"SHEET {m['id']} ({m['n_tiles']} tiles, label all of them):",
                 types.Part.from_bytes(data=mos, mime_type="image/jpeg"),
                 prompt]
        last, ok = "", False
        for attempt in range(args.tries):
            t0 = time.time()
            try:
                resp = client.models.generate_content(model=model, contents=parts, config=cfg)
            except errors.APIError as e:
                code = getattr(e, "code", None)
                last = f"HTTP {code}: {alg.mask(e)}"
                if code == 429:
                    with open(ERRLOG, "a", encoding="utf-8") as fh:
                        fh.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S')} {m['id']} try {attempt + 1}: {last}\n")
                if code not in (429, 500, 502, 503, 504) and code is not None:
                    log(f"!! {m['id']} 不可重試：{last}")
                    sys.exit(2)
            except Exception as e:  # noqa: BLE001
                last = f"{type(e).__name__}: {alg.mask(e)}"
            else:
                lat = round(time.time() - t0, 2)
                text = resp.text or ""
                try:
                    objs = json.loads(text)
                    err = check_labels(objs, m["n_tiles"])
                except ValueError:
                    objs, err = None, f"JSON 解析失敗：{alg.mask(text[:200])}"
                if err is None:
                    um = getattr(resp, "usage_metadata", None)
                    u = {k: getattr(um, k, None) for k in ("prompt_token_count", "candidates_token_count",
                                                          "thoughts_token_count", "total_token_count")} if um else {}
                    for k, v in u.items():
                        usage_tot[k] += v or 0
                    rec = {"key": cache_key(m, model), "id": m["id"], "prompt_version": PROMPT_VERSION, "model": model,
                           "map_hash": m["map_hash"], "device": m["device"], "n_tiles": m["n_tiles"],
                           "created": time.strftime("%Y-%m-%dT%H:%M:%S"), "latency_s": lat, "attempts": attempt + 1,
                           "usage": u, "labels": sorted(objs, key=lambda o: o["n"]), "raw_text": text}
                    with open(LABELS, "a", encoding="utf-8") as fh:
                        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
                    log(f"{m['id']} ok　{lat}s　嘗試 {attempt + 1}　token {u}")
                    log(f"{m['id']} 回傳：{text}")
                    ok = True
                    break
                last = err
            if attempt < args.tries - 1:
                delay = min(64.0, 2.0 * 2 ** attempt) + random.uniform(0, 1.0)
                log(f"  {m['id']} 第 {attempt + 1} 次失敗，{delay:.1f}s 後重試：{last}")
                time.sleep(delay)
        if not ok:
            log(f"!! {m['id']} 放棄：{last}")
            if "HTTP 429" in last:
                log("!! 429 重試用完，停止（完整錯誤在 ml_work/hud/gemini_errors.log）")
                sys.exit(3)
    log(f"token 合計：{dict(usage_tot)}")


# ---------------- merge ----------------
GEM_FIELDS = ("gemini_turn", "gemini_ss", "gemini_mosaic", "gem_turn_ok", "gem_ss_ok", "gem_turn_why")
CONF = 0.8          # 現有 turn 標籤算「有把握」的門檻


def existing_ss(r: Dict[str, Any]) -> str:
    return (r.get("ss_guess") or "ok?") if r["ss"] == "ok" else r["ss"]


def derive_turn(r: Dict[str, Any], frame_rows: List[Dict[str, Any]]) -> Any:
    """一列的 gem_turn_ok 與理由（同一 frame 最多一個 active）。順序：
    1) Gemini thinking → 收（看得到字）；2) 現有有把握（turn_conf>=0.8、非 unknown）→ 保留現有；
    3) 同 frame 別的 slot 有有把握的 active → idle；4) Gemini active：同 frame Gemini 標 >=2 個 active → None，否則收；
    5) Gemini idle → 收；6) unclear → None。"""
    g = r.get("gemini_turn")
    others = [o for o in frame_rows if o["slot"] != r["slot"]]
    if g == "thinking":
        return "thinking", "gem_thinking"
    if r["turn"] != "unknown" and (r.get("turn_conf") or 0) >= CONF:
        return r["turn"], ("existing_agree" if g == r["turn"] else "existing_kept")
    if any(o["turn"] == "active" and (o.get("turn_conf") or 0) >= CONF for o in others):
        return "idle", ("other_conf_active_agree" if g == "idle" else "other_conf_active_forced_idle")
    if g == "active":
        if any(o.get("gemini_turn") == "active" for o in others):
            return None, "gem_multi_active"
        return "active", "gem_active"
    if g == "idle":
        return "idle", "gem_idle"
    return None, "gem_unclear"


def disagree_sheet(rows: List[Dict[str, Any]], out: str, n: int, seed: int) -> int:
    dis = [r for r in rows if r.get("gem_ss_ok") and r["gem_ss_ok"] != existing_ss(r)]
    pick = random.Random(seed).sample(dis, min(n, len(dis)))
    if not pick:
        return 0
    tiles = [render_tile(os.path.join(HERE, r["crop"]), f"{i + 1:02d} G:{r['gemini_ss']} E:{existing_ss(r)}", None, 18)
             for i, r in enumerate(pick)]
    sheet(tiles, 6, f"Gemini ss (G) != existing ss/ss_guess (E): {len(pick)} of {len(dis)}").save(out, quality=92)
    atomic_write(os.path.splitext(out)[0] + ".json", json.dumps(
        [{"i": i + 1, "crop": r["crop"], "frame": r["frame"], "device": r["device"], "gemini_ss": r["gemini_ss"],
          "existing": existing_ss(r), "ok_variant": r.get("ok_variant"), "ok_digit": r.get("ok_digit"),
          "gemini_mosaic": r["gemini_mosaic"]} for i, r in enumerate(pick)], ensure_ascii=False, indent=1))
    return len(dis)


def cmd_merge(args: Any) -> None:
    cache = load_cache()
    env = alg.read_env()
    model = args.model or os.environ.get("GEMINI_VISION_MODEL") or env.get("GEMINI_VISION_MODEL") or alg.DEFAULT_MODEL
    lab: Dict[str, Dict[str, Any]] = {}
    n_mos = 0
    for f_ in sorted(os.listdir(MOS_DIR)):
        if not re.fullmatch(r"m\d{3}\.json", f_):
            continue
        with open(os.path.join(MOS_DIR, f_), encoding="utf-8") as fh:
            m = json.load(fh)
        rec = cache.get(cache_key(m, model))
        if not rec:
            log(f"  {m['id']} 沒有快取，略過")
            continue
        n_mos += 1
        for o in rec["labels"]:
            crop = m["map"].get(str(o["n"]))
            if crop:
                lab[crop] = {"gemini_turn": o["turn"], "gemini_ss": o["ss"], "gemini_mosaic": m["id"]}
    if not lab:
        sys.exit("沒有可合併的標註")
    rows = load_rows()
    if not os.path.exists(MANIFEST_BAK):
        shutil.copy2(MANIFEST, MANIFEST_BAK)
        log("備份 →", os.path.relpath(MANIFEST_BAK, HERE))
    else:
        log("備份已存在，保留原備份：", os.path.relpath(MANIFEST_BAK, HERE))
    keep_split = [(r.get("split"), r.get("split_group")) for r in rows]
    for r in rows:                                   # 重跑時先清掉舊的 gemini 欄位
        for k in GEM_FIELDS:
            r.pop(k, None)
        g = lab.get(r["crop"])
        if g:
            r.update(g)
            r["gem_ss_ok"] = g["gemini_ss"] if g["gemini_ss"] != "unclear" else None
    by_frame: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for r in rows:
        by_frame[r["frame"]].append(r)
    for r in rows:
        if "gemini_turn" in r:
            r["gem_turn_ok"], r["gem_turn_why"] = derive_turn(r, by_frame[r["frame"]])
    assert keep_split == [(r.get("split"), r.get("split_group")) for r in rows]
    atomic_write(MANIFEST, "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
    mr = [r for r in rows if "gemini_turn" in r]
    log(f"聯絡表 {n_mos} 張　合併 {len(mr)} 行（manifest 共 {len(rows)} 行，split/split_group 未動）")

    def table(name: str, c: Counter) -> None:
        log(name)
        for (x, y), n in sorted(c.items(), key=lambda kv: (str(kv[0][0]), -kv[1])):
            log(f"  {str(x):>9} → {str(y):<9} {n}")

    table("ss：現有 ss/ss_guess → gemini_ss", Counter((existing_ss(r), r["gemini_ss"]) for r in mr))
    comp = [r for r in mr if existing_ss(r) in ("none", "ok1", "ok2", "armed")]
    log(f"  ss 一致（現有有明確值的 {len(comp)} 行）：{sum(existing_ss(r) == r['gemini_ss'] for r in comp)}")
    table("turn：現有 turn → gemini_turn", Counter((r["turn"], r["gemini_turn"]) for r in mr))
    log("gem_turn_ok 理由：", dict(Counter(r["gem_turn_why"] for r in mr)))
    unk = [r for r in mr if r["turn"] == "unknown"]
    log(f"turn=unknown {len(unk)} 行：可用 turn {sum(r['gem_turn_ok'] is not None for r in unk)}"
        f"（{dict(Counter(r['gem_turn_ok'] for r in unk))}）；可用 ss {sum(r['gem_ss_ok'] is not None for r in unk)}"
        f"（{dict(Counter(r['gem_ss_ok'] for r in unk))}）")
    with open(SELECT, encoding="utf-8") as fh:
        sel = {e["crop"]: e["buckets"] for e in json.load(fh)["items"]}
    for b in ("white_nodigit_sample", "active_ok1_sample", "active_ok2", "thinking_ok2", "armed_or_go"):
        rs = [r for r in mr if b in sel.get(r["crop"], [])]
        log(f"桶 {b}（{len(rs)}）gemini_ss：{dict(Counter(r['gemini_ss'] for r in rs))}　gemini_turn：{dict(Counter(r['gemini_turn'] for r in rs))}")
    log(f"gemini_ss=armed：{sum(r['gemini_ss'] == 'armed' for r in mr)}（現有 ss=armed {sum(r['ss'] == 'armed' for r in rows)}）")
    multi = [f for f, fr in by_frame.items() if sum(o.get("gemini_turn") == "active" for o in fr) >= 2]
    log(f"frame 衝突：Gemini 同 frame 標 >=2 個 active 的 frame {len(multi)} 個；"
        f"因此設 None 的 slot {sum(r['gem_turn_why'] == 'gem_multi_active' for r in mr)}；"
        f"別 slot 有把握 active 而強制 idle {sum(r['gem_turn_why'] == 'other_conf_active_forced_idle' for r in mr)}；"
        f"現有有把握且和 Gemini 不同（保留現有）{sum(r['gem_turn_why'] == 'existing_kept' for r in mr)}；"
        f"Gemini thinking 但現有有把握是別的 {sum(r['gem_turn_why'] == 'gem_thinking' and r['turn'] != 'thinking' and (r.get('turn_conf') or 0) >= CONF for r in mr)}")
    out = os.path.join(HUD, "gemini_disagree.jpg")
    nd = disagree_sheet(mr, out, args.n_disagree, args.seed)
    log(f"ss 不一致 {nd} 行；抽查圖 → {os.path.relpath(out, HERE)}（對照 gemini_disagree.json）")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("select")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--n-active-ok1", type=int, default=60)
    p.add_argument("--n-white-nodigit", type=int, default=100)
    p = sub.add_parser("build")
    p.add_argument("--seed", type=int, default=0)
    p = sub.add_parser("label")
    p.add_argument("--only", help="逗號分隔的 mosaic id，例如 m001")
    p.add_argument("--limit", type=int, default=0)
    p.add_argument("--force", action="store_true")
    p.add_argument("--model")
    p.add_argument("--thinking-level", help="minimal/low/medium/high/none；不給時 3.x 用 low")
    p.add_argument("--temperature", type=float, default=0.1)
    p.add_argument("--media-resolution", choices=["low", "medium", "high"])
    p.add_argument("--tries", type=int, default=5)
    p.add_argument("--sleep", type=float, default=1.8, help="兩次請求之間的間隔秒數")
    p.add_argument("--timeout", type=int, default=180)
    p = sub.add_parser("merge")
    p.add_argument("--model")
    p.add_argument("--n-disagree", type=int, default=24)
    p.add_argument("--seed", type=int, default=0)
    a = ap.parse_args()
    {"select": cmd_select, "build": cmd_build, "label": cmd_label, "merge": cmd_merge}[a.cmd](a)


if __name__ == "__main__":
    main()
