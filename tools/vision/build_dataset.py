"""
戰鬥畫面偵測器的訓練圖庫（只讀圖、不花錢、不碰手機）：彙整候選 → 過濾非戰鬥 → 統一裁切成寬 750 → 去重 → 分層抽樣
→ ml_work/images/<stem>.jpg ＋ ml_work/meta.json。

統一空間座標：完全照 ms.battle.view.load（裁 PROFILES[裝置].rect、LANCZOS 等比縮成寬 750），推論端要照 meta.json 的 crop_spec。

stem 格式（group 前綴用來做 group split）：
  shots     <stage>__<dev>-<run>__<NNN>              例：lib_notrap__iphone8-20261205-203458__002
  fixtures  <資料夾>__<第一層子資料夾或 root>__<其餘路徑-檔名>   例：bond__20261104-224806__ipad-156
同一場的不同裝置（bond/20261104-224806/{ipad,iphone8,main16pm}）是同一個 group。
meta.json 另外記 split_group：同一個 run（含 fixture 檔名時間戳對得上的 shots run）合成一組，convert 優先用它。

用法：
  python3 tools/vision/build_dataset.py                 預設目標 560 張
  python3 tools/vision/build_dataset.py --target 500
  python3 tools/vision/build_dataset.py --with-extra    另外收 a01_label、library、library_jb7（預設不收）
  python3 tools/vision/build_dataset.py --audit 60      另存過濾抽查聯絡表 ml_work/filter_audit_{keep,drop}.jpg
重跑只清 ml_work/images/ 和 meta.json，不動 labels_raw/（付費標註的快取）。
"""
import argparse
import glob
import json
import os
import random
import re
import shutil
import sys
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from typing import Any, Dict, List, Optional, Tuple

HERE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, HERE)

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

from ms.battle import view as V  # noqa: E402
from ms.core.devices import PROFILES  # noqa: E402

WORK = os.path.join(HERE, "ml_work")
IMG_DIR = os.path.join(WORK, "images")
META = os.path.join(WORK, "meta.json")
SHOTS = os.path.join(HERE, ".debug_captures", "shots")
FIX = os.path.join(HERE, "tools", "fixtures")

# 原始截圖尺寸 → 用哪一台的 rect（iPhone 7／8 同尺寸同 rect）
SIZE_PROFILE = {(750, 1334): "iphone8", (552, 1200): "main16pm", (1200, 838): "ipad"}
RARE = ["coop", "coop_kyoku", "reizetsu", "zen", "fujin_raijin", "terrain", "board", "turn", "bond",
        "label_hidden", "eyes_part", "route_film", "library_jb8", "event", "event_main"]
COMMON_FIXTURES = ["training"]
EXTRA = ["a01_label", "library", "library_jb7"]          # --with-extra 才收
EXTS = (".png", ".jpg", ".jpeg")
JPEG_Q = 95
TRAIN_IMGSZ = 640

# ---- 過濾器參數（2026-12-07 用 1,897 張候選＋OCR「BATTLE」弱標籤校正，見 docstring of battle_signal） ----
GOLD_LOW = 0.60       # 只看畫面下面 40%
GOLD_ROW = 0.25       # 一列裡金橘色像素超過這個比例才算金色列
GOLD_MIN = 0.032      # 金色列佔整張高度的比例：戰鬥 0.034～0.16；主選單／結算／載入最高 0.026
POPUP_Y = (0.10, 0.72)
POPUP_MAX = 0.03      # 彈窗（深藍底）列佔整張高度：沒有彈窗最高 0.004；有彈窗 0.064 以上
# ---- 去重 ----
FIELD_Y = (0.10, 0.74)   # 縮圖只取戰場（下面隊伍列幾乎不變，整張比會把不同盤面當重複）
THUMB = 16
DEDUP_MSE = 40.0         # 16x16 RGB 縮圖平均平方差（0～255 尺度）低於這個算重複


def gid_safe(s: str) -> str:
    s = re.sub(r"[^0-9A-Za-z\-]+", "_", s)
    s = re.sub(r"_+", "_", s).strip("_-")
    return s or "x"


def crop_box(W: int, H: int, rect: Tuple[float, float, float, float]) -> Tuple[int, int, int, int]:
    """和 view.load 同一個算法（round）。"""
    x0, y0, x1, y1 = rect
    return (round(x0 * W), round(y0 * H), round(x1 * W), round(y1 * H))


def out_size(W: int, H: int, rect: Tuple[float, float, float, float]) -> Tuple[int, int]:
    x0, y0, x1, y1 = crop_box(W, H, rect)
    w, h = x1 - x0, y1 - y0
    return (V.W0, round(h * V.W0 / w)) if w != V.W0 else (w, h)


def crop_spec() -> Dict[str, Any]:
    spec: Dict[str, Any] = {
        "out_width": V.W0,
        "method": "ms.battle.view.load：PIL 開圖 convert('RGB') → crop(round(x0*W), round(y0*H), round(x1*W), round(y1*H)) "
                  "→ 寬不是 750 才 resize((750, round(h*750/w)), LANCZOS)；view.load 回傳 int16，存檔前 clip 0～255 轉 uint8",
        "saved_as": f"JPEG quality {JPEG_Q}（RGB）",
        "train": {"imgsz": TRAIN_IMGSZ, "letterbox": True, "pad_value": 114,
                  "note": "長邊縮到 640、等比、短邊補灰 114（ultralytics 預設）；推論端同樣先 view.load 再 letterbox"},
        "box_coords": "YOLO 標註以 750 寬輸出圖為準（0～1 正規化）；要回遊戲座標直接用 0～1 值（遊戲座標＝裁切後畫面）",
        "sizes": {},
        "other_sizes": "略過（計數在 stats.skipped_size）",
    }
    for (W, H), prof in SIZE_PROFILE.items():
        rect = tuple(PROFILES[prof]["rect"])
        spec["sizes"][f"{W}x{H}"] = {"profile": prof, "rect": list(rect), "crop_px": list(crop_box(W, H, rect)),
                                     "out_size": list(out_size(W, H, rect))}
    spec["sizes"]["750x1334"]["profile"] = "iphone8/iphone7"
    return spec


def battle_signal(a: Any) -> Dict[str, Any]:
    """寬 750 的遊戲畫面 → 是不是可標註的戰鬥畫面。
    - 戰鬥牌組：畫面下方有金橘色的隊伍列（參考 web_console.looks_like_battle 的金色判斷；那支是指揮艙伺服器模組、
      而且在 552x1200 原圖固定 y 取樣，所以這裡改成在裁切後的遊戲畫面上、不依賴裝置的版本：數金色列）。
      主選單底部也有一點橘色（最高 0.026），戰鬥最低 0.034。紅色警告／關卡開場／Cut-in 這種整片蓋住的過場會變暗，自然被擋掉。
    - 彈窗：戰場中間一大片顏色均勻的深藍底（攻略提示、連線中、再次挑戰、奇蹟罐…）。紫色地板關（62,59,106）不算：彈窗 G 比 R 高。
    """
    h = a.shape[0]
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    lo = int(GOLD_LOW * h)
    gold = (r[lo:] > 190) & (g[lo:] > 110) & (g[lo:] < 215) & (b[lo:] < 90)
    gold_rows = float((gold.mean(axis=1) > GOLD_ROW).sum()) / h
    y0, y1 = int(POPUP_Y[0] * h), int(POPUP_Y[1] * h)
    f = a[y0:y1]
    rr, gg, bb = f[..., 0], f[..., 1], f[..., 2]
    navy = (rr < 56) & (gg >= rr + 5) & (bb > gg + 20) & (bb < 115)
    cnt = 0
    for y in np.flatnonzero(navy.mean(axis=1) >= 0.45):
        px = f[y][navy[y]]
        if px.std(axis=0).max() < 8:
            cnt += 1
    popup = cnt / h
    ok = gold_rows >= GOLD_MIN and popup < POPUP_MAX
    why = "ok" if ok else ("no_deck" if gold_rows < GOLD_MIN else "popup")
    return {"ok": ok, "why": why, "gold": round(gold_rows, 4), "popup": round(popup, 4)}


def thumb(a: Any) -> Any:
    h = a.shape[0]
    f = np.clip(a[int(FIELD_Y[0] * h):int(FIELD_Y[1] * h)], 0, 255).astype(np.uint8)
    return np.asarray(Image.fromarray(f).resize((THUMB, THUMB), Image.BILINEAR), dtype=np.float32)


# ---------------- 候選 ----------------
def load_shot_index() -> Dict[str, Dict[str, Any]]:
    idx: Dict[str, Dict[str, Any]] = {}
    p = os.path.join(SHOTS, "shots.jsonl")
    if os.path.exists(p):
        for line in open(p, encoding="utf-8"):
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if r.get("before_jpg"):
                idx[r["before_jpg"]] = {"stage": r.get("stage"), "dev": r.get("dev"), "run": r.get("run")}
    runs: Dict[str, Dict[str, Any]] = {}
    p = os.path.join(SHOTS, "runs.jsonl")
    if os.path.exists(p):
        for line in open(p, encoding="utf-8"):
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if r.get("run") and r.get("stage") and r["run"] not in runs:
                runs[r["run"]] = {"stage": r.get("stage"), "dev": r.get("dev")}
    idx["__runs__"] = runs  # type: ignore[assignment]
    return idx


def candidates(with_extra: bool) -> Tuple[List[Dict[str, Any]], Counter]:
    out: List[Dict[str, Any]] = []
    skipped: Counter = Counter()
    idx = load_shot_index()
    runs = idx.pop("__runs__")  # type: ignore[arg-type]
    for dev in ("iphone7", "iphone8"):
        for p in sorted(glob.glob(os.path.join(SHOTS, dev, "*_before.*"))):
            rel = os.path.relpath(p, SHOTS)
            m = re.match(r"(\d{8}-\d{6})_(\d+)_before", os.path.basename(p))
            if not m:
                skipped["shots_name"] += 1
                continue
            run, nnn = m.group(1), m.group(2)
            info = idx.get(rel)
            how = "shots.jsonl"
            if not info:
                info = dict(runs.get(run) or {}, run=run)
                how = "runs.jsonl" if info.get("stage") else "unknown"
                if not info.get("stage"):
                    sib = [v for k, v in idx.items() if v.get("run") == run and v.get("stage")]
                    info["stage"] = sib[0]["stage"] if sib else "unknown"
                    how = "same_run" if sib else "unknown"
            stage = gid_safe(str(info.get("stage") or "unknown"))
            grp = f"{stage}__{dev}-{run}"
            out.append({"path": p, "kind": "shots", "category": stage, "dev": dev, "stage": stage, "run": run,
                        "group": grp, "split_group": f"run:{run}", "stem": f"{grp}__{nnn}", "stage_from": how})
    folders = RARE + COMMON_FIXTURES + (EXTRA if with_extra else [])
    for folder in folders:
        base = os.path.join(FIX, folder)
        for root, dirs, files in os.walk(base):
            dirs.sort()
            for fn in sorted(files):
                if not fn.lower().endswith(EXTS):
                    continue
                p = os.path.join(root, fn)
                parts = os.path.relpath(p, base).split(os.sep)
                name = os.path.splitext(parts[-1])[0]
                if len(parts) == 1:
                    sub, rest = "root", [name]
                else:
                    sub, rest = parts[0], parts[1:-1] + [name]
                grp = f"{gid_safe(folder)}__{gid_safe(sub)}"
                out.append({"path": p, "kind": "fixture", "category": folder, "dev": None, "stage": folder,
                            "run": None, "group": grp, "split_group": f"fx:{grp}",
                            "stem": f"{grp}__{gid_safe('-'.join(rest))}", "ext": os.path.splitext(fn)[1].lower()})
    # stem 撞名（同名 png／jpg）：加副檔名區分；仍撞就停
    cnt = Counter(c["stem"] for c in out)
    for c in out:
        if cnt[c["stem"]] > 1:
            c["stem"] += "-" + c.get("ext", ".x").lstrip(".")
    dup = [s for s, n in Counter(c["stem"] for c in out).items() if n > 1]
    assert not dup, f"stem 撞名：{dup[:5]}"
    return out, skipped


def link_runs(cands: List[Dict[str, Any]]) -> None:
    """fixture 檔名裡的完整 run id 或 6 位時間（HHMMSS，唯一）對得上某個 shots run，就併進那個 run 的 split_group。
    只有 4 位（HHMM）的不算：a01_0016 實際是 001407 那場（縮圖幾乎一樣），不是 HHMM 唯一對上的 001644。
    其餘跨來源的同一場靠 merge_split_groups（縮圖相似）合併。"""
    runs = sorted({c["run"] for c in cands if c["kind"] == "shots"})
    by6: Dict[str, List[str]] = defaultdict(list)
    for r in runs:
        by6[r[9:15]].append(r)
    for c in cands:
        if c["kind"] != "fixture":
            continue
        rel = os.path.relpath(c["path"], FIX)
        hit = None
        full = re.findall(r"\d{8}-\d{6}", rel)
        for t in full:
            if t in runs:
                hit = t
        if not hit:
            for t in re.findall(r"(?<!\d)(\d{6})(?!\d)", os.path.basename(rel)):
                if len(by6.get(t, [])) == 1:
                    hit = by6[t][0]
        if hit:
            c["split_group"] = f"run:{hit}"
            c["linked_run"] = hit


# ---------------- 每張圖的特徵（平行） ----------------
def feature(c: Dict[str, Any]) -> Dict[str, Any]:
    try:
        with Image.open(c["path"]) as im:
            W, H = im.size
    except Exception as e:  # noqa: BLE001
        return {"stem": c["stem"], "err": f"open:{type(e).__name__}"}
    prof = SIZE_PROFILE.get((W, H))
    if c["kind"] == "shots" and c["dev"] in PROFILES and (W, H) == (750, 1334):
        prof = c["dev"]
    if not prof:
        return {"stem": c["stem"], "err": f"size:{W}x{H}"}
    rect = tuple(PROFILES[prof]["rect"])
    a = V.load(c["path"], rect)
    sig = battle_signal(a)
    res = {"stem": c["stem"], "src_size": [W, H], "profile": prof, "rect": list(rect),
           "out_size": [a.shape[1], a.shape[0]], **sig}
    if sig["ok"]:
        res["thumb"] = thumb(a).tolist()
        res["bars"] = len(V.bar_frames(a))
    return res


def save_one(c: Dict[str, Any]) -> Dict[str, Any]:
    a = V.load(c["path"], tuple(c["rect"]))
    Image.fromarray(np.clip(a, 0, 255).astype(np.uint8)).save(os.path.join(IMG_DIR, c["stem"] + ".jpg"), quality=JPEG_Q)
    boss = {}
    for st in ("roa", "kemono"):
        b = V.find_boss(a, st)
        if b:
            boss[st] = {"name": b["name"], "score": b["score"], "x": b["x"], "y": b["y"]}
    return {"stem": c["stem"], "boss_tpl": boss}


# ---------------- split group 合併、去重與抽樣 ----------------
LINK_MSE = DEDUP_MSE     # 不同 split_group 之間有縮圖這麼像的圖 → 視為同一場（或同關重打），合成一組


def thumbs_matrix(items: List[Dict[str, Any]]) -> Any:
    T = np.array([np.asarray(c["thumb"], dtype=np.float32).ravel() for c in items])
    sq = (T * T).sum(1)
    D = (sq[:, None] + sq[None, :] - 2 * T @ T.T) / T.shape[1]
    np.fill_diagonal(D, np.inf)
    return D


def merge_split_groups(items: List[Dict[str, Any]], D: Any) -> int:
    """union-find：跨 split_group 的近重複配對（例如 reizetsu 根目錄和 manual_1028 是同幾場、label_hidden 的圖來自 shots
    的 run、同一關不同場的開場盤面）合成同一個 split_group，convert 才不會讓同一場同時出現在 train 和 val。"""
    par: Dict[str, str] = {c["split_group"]: c["split_group"] for c in items}

    def find(a: str) -> str:
        while par[a] != a:
            par[a] = par[par[a]]
            a = par[a]
        return a
    def union(x: str, y: str) -> None:
        a, b = find(x), find(y)
        if a != b:
            par[max(a, b)] = min(a, b)
    first: Dict[str, str] = {}
    for c in items:                         # 同一個 stem 前綴 group 一定同一組（convert 以 group 前綴為最小單位）
        union(first.setdefault(c["group"], c["split_group"]), c["split_group"])
    ii, jj = np.nonzero(D < LINK_MSE)
    for i, j in zip(ii.tolist(), jj.tolist()):
        union(items[i]["split_group"], items[j]["split_group"])
    merged = 0
    for c in items:
        root = find(c["split_group"])
        if root != c["split_group"]:
            c["split_group_orig"], c["split_group"] = c["split_group"], root
            merged += 1
    return merged


# ---------------- 去重與抽樣 ----------------
def dedupe(items: List[Dict[str, Any]], D: Any) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """全域去重：罕見來源優先保留（同一張圖出現在 fixture 和 shots 時留罕見那張）。D＝thumbs_matrix(items)。"""
    order = sorted(range(len(items)), key=lambda i: (0 if items[i]["category"] in RARE else 1 if items[i]["kind"] == "fixture" else 2,
                                                     items[i]["stem"]))
    kept_i: List[int] = []
    dropped = []
    for i in order:
        if kept_i:
            d = D[i, kept_i]
            j = int(d.argmin())
            if d[j] < DEDUP_MSE:
                items[i]["dup_of"], items[i]["dup_mse"] = items[kept_i[j]]["stem"], round(float(d[j]), 1)
                dropped.append(items[i])
                continue
        kept_i.append(i)
    return [items[i] for i in kept_i], dropped


def round_robin(pool: List[Dict[str, Any]], n: int, seed: int) -> List[Dict[str, Any]]:
    """各 group 平均取：每輪每個 group 拿一張（group 內順序用固定種子打亂）。"""
    rng = random.Random(seed)
    groups: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for c in sorted(pool, key=lambda c: c["stem"]):
        groups[c["group"]].append(c)
    for g in groups.values():
        rng.shuffle(g)
    names = sorted(groups)
    out: List[Dict[str, Any]] = []
    while len(out) < n and any(groups.values()):
        for g in names:
            if groups[g] and len(out) < n:
                out.append(groups[g].pop())
    return out


def balanced(pool: List[Dict[str, Any]], n: int, seed: int) -> List[Dict[str, Any]]:
    """lib_notrap／training 各拿一半名額（某一類不夠就讓給另一類），類別內各場次平均取（round_robin）。
    不直接全部一起 round_robin：lib_notrap 有 65 場、training 只有 20 多組，會變成 3:1。"""
    cats: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for c in pool:
        cats[c["category"]].append(c)
    quota = {k: 0 for k in cats}
    left = n
    while left > 0:
        open_ = [k for k in sorted(cats) if quota[k] < len(cats[k])]
        if not open_:
            break
        share = max(1, left // len(open_))
        for k in open_:
            add = min(share, len(cats[k]) - quota[k], left)
            quota[k] += add
            left -= add
            if left <= 0:
                break
    out: List[Dict[str, Any]] = []
    for k in sorted(cats):
        out += round_robin(cats[k], quota[k], seed)
    return out


def contact(paths: List[str], out: str, cols: int = 10, tw: int = 150) -> None:
    from PIL import ImageDraw
    th = int(tw * 1.9)
    rows = max(1, (len(paths) + cols - 1) // cols)
    S = Image.new("RGB", (cols * tw, rows * (th + 12)), "black")
    dr = ImageDraw.Draw(S)
    for i, p in enumerate(paths):
        im = Image.open(p).convert("RGB")
        im.thumbnail((tw, th))
        x, y = (i % cols) * tw, (i // cols) * (th + 12)
        S.paste(im, (x, y))
        dr.text((x + 2, y + th), f"{i} {os.path.basename(p)[-20:]}", fill="yellow")
    S.save(out, quality=80)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--target", type=int, default=560, help="總張數（450～600）")
    ap.add_argument("--min-common", type=int, default=150, help="罕見來源太多時，至少留給 lib_notrap／training 的名額")
    ap.add_argument("--seed", type=int, default=20261207)
    ap.add_argument("--with-extra", action="store_true", help="另外收 " + "、".join(EXTRA))
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--audit", type=int, default=0, help="各抽 N 張收／丟的圖做聯絡表（看過濾準不準）")
    args = ap.parse_args()
    target = max(450, min(600, args.target))

    cands, skipped = candidates(args.with_extra)
    link_runs(cands)
    by_stem = {c["stem"]: c for c in cands}
    with ProcessPoolExecutor(args.workers) as ex:
        feats = list(ex.map(feature, cands, chunksize=8))
    stats: Dict[str, Any] = {"skipped": dict(skipped), "per_category": {}}
    for f in feats:
        c = by_stem[f["stem"]]
        c.update({k: v for k, v in f.items() if k != "stem"})
    cat_stat: Dict[str, Counter] = defaultdict(Counter)
    battle = []
    for c in cands:
        cs = cat_stat[c["category"]]
        cs["candidates"] += 1
        if c.get("err"):
            cs["skip_" + c["err"].split(":")[0]] += 1
            if c["err"].startswith("size:"):
                skipped[c["err"]] += 1
            continue
        cs[c["why"]] += 1
        if c["ok"]:
            battle.append(c)
    D = thumbs_matrix(battle)
    n_merged = merge_split_groups(battle, D)
    kept, dropped = dedupe(battle, D)
    for c in dropped:
        cat_stat[c["category"]]["dedup_drop"] += 1
    rare = [c for c in kept if c["category"] in RARE or c["category"] in EXTRA]
    common = [c for c in kept if c not in rare]
    if len(rare) > target - args.min_common:
        print(f"!! 罕見來源 {len(rare)} 張超過 {target - args.min_common}，改成各 group 平均取")
        rare = round_robin(rare, target - args.min_common, args.seed)
    chosen = rare + balanced(common, target - len(rare), args.seed)
    if len(chosen) < 450:
        print(f"!! 只有 {len(chosen)} 張（少於 450），全部收")
    for c in chosen:
        cat_stat[c["category"]]["selected"] += 1

    # 輸出（只清 images/ 和 meta.json；labels_raw/ 不動）
    os.makedirs(WORK, exist_ok=True)
    if os.path.isdir(IMG_DIR):
        shutil.rmtree(IMG_DIR)
    os.makedirs(IMG_DIR)
    with ProcessPoolExecutor(args.workers) as ex:
        extra = {r["stem"]: r for r in ex.map(save_one, chosen, chunksize=4)}
    images = []
    for c in sorted(chosen, key=lambda c: c["stem"]):
        images.append({"stem": c["stem"], "file": f"images/{c['stem']}.jpg", "src": os.path.relpath(c["path"], HERE),
                       "kind": c["kind"], "category": c["category"], "dev": c["dev"] or c["profile"],
                       "stage": c["stage"], "group": c["group"], "split_group": c["split_group"],
                       "src_size": c["src_size"], "profile": c["profile"], "rect": c["rect"], "out_size": c["out_size"],
                       "gold": c["gold"], "popup": c["popup"], "bars": c.get("bars", 0),
                       "boss_tpl": extra[c["stem"]]["boss_tpl"],
                       **({"linked_run": c["linked_run"]} if c.get("linked_run") else {}),
                       **({"split_group_orig": c["split_group_orig"]} if c.get("split_group_orig") else {}),
                       **({"stage_from": c["stage_from"]} if c.get("stage_from") else {})})
    stats["per_category"] = {k: dict(v) for k, v in sorted(cat_stat.items())}
    stats["totals"] = {"candidates": len(cands), "battle": len(battle), "after_dedup": len(kept),
                       "dedup_dropped": len(dropped), "selected": len(chosen), "rare_selected": len(rare),
                       "groups": len({c["group"] for c in chosen}), "split_groups": len({c["split_group"] for c in chosen}),
                       "split_group_merged_images": n_merged}
    stats["skipped"] = dict(skipped)
    stats["by_stage"] = dict(Counter(c["stage"] for c in chosen))
    stats["by_out_size"] = dict(Counter(f"{c['out_size'][0]}x{c['out_size'][1]}" for c in chosen))
    meta = {"version": 1, "crop_spec": crop_spec(),
            "classes": ["boss", "enemy", "weakpoint", "move_panel", "warp", "block", "mine", "gravity"],
            "filter": {"GOLD_LOW": GOLD_LOW, "GOLD_ROW": GOLD_ROW, "GOLD_MIN": GOLD_MIN, "POPUP_Y": POPUP_Y,
                       "POPUP_MAX": POPUP_MAX, "dedup": {"field_y": FIELD_Y, "thumb": THUMB, "mse_max": DEDUP_MSE},
                       "split_link_mse": LINK_MSE},
            "stats": stats, "images": images,
            "dedup_dropped": [{"src": os.path.relpath(c["path"], HERE), "dup_of": c["dup_of"], "mse": c["dup_mse"]}
                              for c in dropped]}
    tmp = META + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(meta, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, META)

    print(f"候選 {len(cands)}　戰鬥 {len(battle)}　去重後 {len(kept)}（丟 {len(dropped)}）　選 {len(chosen)}"
          f"（罕見 {len(rare)}）　group {stats['totals']['groups']}　split_group {stats['totals']['split_groups']}")
    print("略過尺寸：", dict(skipped))
    print(f"{'來源':<14}{'候選':>6}{'戰鬥':>6}{'無牌組':>7}{'彈窗':>6}{'重複':>6}{'選':>6}")
    for k, v in sorted(cat_stat.items()):
        print(f"{k:<14}{v['candidates']:>6}{v['ok']:>6}{v['no_deck']:>7}{v['popup']:>6}{v['dedup_drop']:>6}{v['selected']:>6}")
    print("stage：", stats["by_stage"])
    print("輸出尺寸：", stats["by_out_size"])
    boss = [i["stem"] for i in images if i["boss_tpl"]]
    print(f"find_boss 有命中 {len(boss)} 張：", Counter(next(iter(i['boss_tpl'])) for i in images if i["boss_tpl"]))
    if args.audit:
        rng = random.Random(args.seed)
        keep = [c["path"] for c in battle]
        drop = [c["path"] for c in cands if not c.get("err") and not c.get("ok")]
        contact(rng.sample(keep, min(args.audit, len(keep))), os.path.join(WORK, "filter_audit_keep.jpg"))
        contact(rng.sample(drop, min(args.audit, len(drop))), os.path.join(WORK, "filter_audit_drop.jpg"))
        print("抽查聯絡表：ml_work/filter_audit_keep.jpg、filter_audit_drop.jpg")


if __name__ == "__main__":
    main()
