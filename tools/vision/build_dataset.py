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

v2（2026-12-08，11 類跨機混合資料集；v1 流程與輸出完全不動）：
  python3 tools/vision/build_dataset.py --version v2 --dry-run      只統計（不寫任何檔）
  python3 tools/vision/build_dataset.py --version v2                建 ml_work/dataset_v2/pool/*.jpg ＋ manifest.json
  python3 tools/vision/build_dataset.py --version v2 --pilot 12     另寫 ml_work/dataset_v2/pilot.json（先導 12 張）
  （只動 ml_work/dataset_v2/；不碰 ml_work/images、meta.json、dataset/、labels_raw/。）

v3（2026-12-10，12 類＝v2＋ally；v1／v2 流程與輸出完全不動）：
  python3 tools/vision/build_dataset.py --version v3 --dry-run      只統計
  python3 tools/vision/build_dataset.py --version v3 --pilot 12     建 ml_work/dataset_v3/pool＋manifest.json＋holdout_groups.json＋pilot.json，
                                                                    並把新選的原圖追加進 ml_work/curated_pool（manifest 同格式）
  v3 = v2 的 729 張（pool 逐位元組複製、沿用 v2 train/val）＋ 12/9 20:00 起聖誕活動四台連線的新圖（每台 --quota-per-dev，預設 60）
     ＋ bond 保留房間的圖。split_group＝連線房間；13 個「找不到自己的球」所在房間一律 val。
  v2 = v1 的 560 張（沿用 v1 的 train/val）＋ 新抽的 main16pm／ipad／補挑稀有類戰鬥圖；所有圖一律用該裝置 rect 重新裁成寬 750。
  還沒標註的圖放在 pool/，不放進 images/{train,val}（沒標註的圖會被 ultralytics 當背景）；images/labels 由 convert 產生。
"""
import argparse
import datetime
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


# =====================================================================================================================
# v2（11 類跨機混合資料集）。只新增，不動上面 v1 的函式與輸出。
# =====================================================================================================================
CLASSES_V2 = ["boss", "enemy", "weakpoint", "move_panel", "warp", "block", "mine", "gravity",
              "shield", "damage_wall", "heart"]                      # 0～7 與 v1 相同，8～10 新增
V2_DIR = os.path.join(WORK, "dataset_v2")
V2_POOL = os.path.join(V2_DIR, "pool")
V2_MANIFEST = os.path.join(V2_DIR, "manifest.json")
V2_PILOT = os.path.join(V2_DIR, "pilot.json")
V1_SPLIT = os.path.join(WORK, "dataset", "split.json")
BOND = os.path.join(HERE, ".debug_captures", "bond")
# 裝置 → 該裝置截圖的原始尺寸（路徑說了是哪台就必須是這個尺寸，否則不收）；iphone78＝750x1334 但分不出 7 或 8（rect 相同）
DEV_SIZE = {"main16pm": (552, 1200), "ipad": (1200, 838), "iphone7": (750, 1334), "iphone8": (750, 1334),
            "iphone78": (750, 1334)}
DEV_PROFILE = {"iphone78": "iphone8"}
SIZE_DEV = {(552, 1200): "main16pm", (1200, 838): "ipad", (750, 1334): "iphone78"}
# 指揮艙刷羈絆時存的圖，檔名尾巴是當時的畫面判斷；這些一定不是戰鬥盤面
BOND_TAG_DENY = {"lobby4p", "menu_other", "stop", "hero_timeout", "timeout", "lost", "team_swipe_before1", "team_swipe_after"}
# fixture 檔名一看就是選單／結算／組隊的圖（只對 v2 新收的來源套用；之後還是要過 battle_signal）
NAME_DENY = re.compile(r"(lobby|menu|result|room_list|team|recruit|box_full|event_list|start_confirm|badge|luckmax|rare_anim|"
                       r"helper|help|adv|stamina|dialog|library_list|home|filter|dropdown|detail|banner|"
                       r"after_clear|batch|reward|tip_|^\d+_start|defeat|retry|continue)", re.I)
NAME_DENY_FOLDERS = {"coop", "event_main", "library", "bond"}      # 這幾個資料夾多半是選單；reizetsu 等戰鬥資料夾只靠 battle_signal
V2_QUOTA = {"main16pm": 120, "ipad": 100, "supp": 120}
V2_STRATUM_NOTE = {"main16pm": "main16pm 新增", "ipad": "ipad 新增", "supp": "補挑稀有類（reizetsu／zen／fujin_raijin／coop_kyoku／bond iphone）"}
V2_SUPP_FIX = ["reizetsu", "zen", "fujin_raijin", "coop_kyoku"]
V2_VAL_FRAC = 0.15
V2_FALLBACK = {"training", "bond"}   # 後備來源（只在 main16pm／ipad 主要來源不夠時補）
V2_DEDUP = 15.0                      # v2 新圖對 v1／新圖的縮圖 MSE 去重門檻（同關連刷的 bond 圖最近鄰 MSE 中位數約 19，用 v1 的 40 會砍掉一半以上）
SESSION_BOUND_GAP = 60      # 秒：各裝置的 lobby4p 時間相距不到這個算同一個場次分界
V1_RUN_LINK_S = 600         # 秒：新的 bond iphone 圖在 v1 shots 的某個 run 開始後這麼久內，併進那個 run 的 split 組


def _ts_from_name(name: str) -> Optional[datetime.datetime]:
    m = re.match(r"(\d{2})(\d{2})-(\d{2})(\d{2})(\d{2})", name)
    if not m:
        return None
    mo, d, hh, mm, ss = map(int, m.groups())
    try:
        return datetime.datetime(2026, mo, d, hh, mm, ss)
    except ValueError:
        return None


def _bond_jpg_dup(p: str) -> bool:
    """bond 舊圖會被 ms/core/capture_retention 轉成同名 .jpg（內容同一張）；轉檔中或中斷時 png、jpg 同時在，只收 png。"""
    return p.lower().endswith(".jpg") and os.path.exists(p[:-4] + ".png")


def _bond_tag(fn: str) -> str:
    m = re.match(r"\d{4}-\d{6}_(.+)\.[A-Za-z]+$", fn)
    return re.sub(r"\[\d+\]", "", m.group(1)) if m else ""


def v2_candidates(v1_src: set) -> Tuple[List[Dict[str, Any]], Counter, Dict[str, List[datetime.datetime]]]:
    """新增來源的候選。裝置一律由路徑／檔名前綴決定；v1 已收的 src 不再列入。回 (候選, 檔名階段就丟掉的計數, bond 各裝置 lobby4p 時間)。"""
    out: List[Dict[str, Any]] = []
    pre: Counter = Counter()
    lobby: Dict[str, List[datetime.datetime]] = defaultdict(list)

    def add(path: str, source: str, stratum: str, dev: Optional[str], group: str, stem: str, ts: Any = None,
            fallback: bool = False) -> None:
        rel = os.path.relpath(path, HERE)
        if rel in v1_src:
            pre[(source, "in_v1")] += 1
            return
        out.append({"path": path, "src": rel, "source": source, "stratum": stratum, "dev": dev, "group": group,
                    "stem": stem, "ts": ts, "fallback": fallback})

    for dev in ("main16pm", "ipad", "iphone7", "iphone8"):
        stratum = dev if dev in ("main16pm", "ipad") else "supp"
        for p in sorted(glob.glob(os.path.join(BOND, dev, "*"))):
            fn = os.path.basename(p)
            if not fn.lower().endswith(EXTS) or _bond_jpg_dup(p):
                continue
            tag, ts = _bond_tag(fn), _ts_from_name(fn)
            if tag == "lobby4p" and ts:
                lobby[dev].append(ts)
            if ts is None:
                pre[("bond_" + dev, "name")] += 1
                continue
            if tag in BOND_TAG_DENY:
                pre[("bond_" + dev, "tag_" + tag)] += 1
                continue
            add(p, "bond_" + dev, stratum, dev, "bond__" + dev, f"bond__{dev}__{gid_safe(os.path.splitext(fn)[0])}", ts)
    # 其餘 fixture：main16pm（event_main、library、coop/main16pm_*）、ipad（coop/ipad_*）、補挑（V2_SUPP_FIX）
    spec = [("event_main", "main16pm", "main16pm"), ("library", "main16pm", "main16pm"),
            ("coop", None, None), ("training", "ipad", None), ("bond", None, None)] + [(f, "supp", None) for f in V2_SUPP_FIX]
    for folder, stratum, dev in spec:
        base = os.path.join(FIX, folder)
        for root, dirs, files in os.walk(base):
            dirs.sort()
            for fn in sorted(files):
                if not fn.lower().endswith(EXTS):
                    continue
                p = os.path.join(root, fn)
                parts = os.path.relpath(p, base).split(os.sep)
                name = os.path.splitext(parts[-1])[0]
                sub, rest = ("root", [name]) if len(parts) == 1 else (parts[0], parts[1:-1] + [name])
                src_name = f"{folder}" + ("" if folder not in V2_SUPP_FIX else "")
                fallback = folder in V2_FALLBACK
                if folder in ("training", "bond"):       # 後備來源：照尺寸判裝置，只補 main16pm／ipad 主要來源不夠的缺口
                    try:
                        with Image.open(p) as _im:
                            sz = _im.size
                    except Exception:  # noqa: BLE001
                        continue
                    dv = SIZE_DEV.get(sz)
                    if dv not in ("main16pm", "ipad"):
                        continue
                    st = dv
                elif folder == "coop":
                    low = fn.lower()
                    if low.startswith("main16pm_") or low.startswith("main"):
                        st, dv = "main16pm", "main16pm"
                    elif low.startswith("ipad"):
                        st, dv = "ipad", "ipad"
                    else:
                        pre[("coop", "not_main_ipad")] += 1
                        continue
                else:
                    st, dv = stratum, dev
                if folder in NAME_DENY_FOLDERS and NAME_DENY.search(name):
                    pre[(src_name, "name_deny")] += 1
                    continue
                grp = f"{gid_safe(folder)}__{gid_safe(sub)}"
                add(p, src_name, st, dv, grp, f"{grp}__{gid_safe('-'.join(rest))}", fallback=fallback)
    # 後備（補挑稀有類用）：.debug_captures/shots 裡 v1 沒選上的 iPhone 7／8 出手前截圖，沿用 v1 的 stem／group／run 命名
    v1c, _ = candidates(False)
    for c in v1c:
        rel = os.path.relpath(c["path"], HERE)
        if c["kind"] != "shots" or rel in v1_src:
            continue
        out.append({"path": c["path"], "src": rel, "source": "shots", "stratum": "supp", "dev": c["dev"],
                    "group": c["group"], "stem": c["stem"], "ts": None, "fallback": True, "split_group": c["split_group"]})
    cnt = Counter(c["stem"] for c in out)
    for c in out:
        if cnt[c["stem"]] > 1:
            c["stem"] += "-" + os.path.splitext(c["path"])[1].lstrip(".").lower()
    dup = [s for s, n in Counter(c["stem"] for c in out).items() if n > 1]
    assert not dup, f"stem 撞名：{dup[:5]}"
    return out, pre, lobby


EMPTY_GRAD = 6.0


def field_grad(a: Any) -> float:
    """戰場中央（高度 20%～70%）灰階的水平梯度平均：空的開場畫面（只有地板花紋＋關卡名）很低，有怪物／特效的很高。"""
    h = a.shape[0]
    g = np.asarray(a[int(.2 * h):int(.7 * h)], dtype=np.float32).mean(2)
    return float(np.abs(np.diff(g, axis=1)).mean())


def _box_max(m: Any, k: int) -> float:
    """布林遮罩 m 的 k×k 視窗內最大佔比（積分圖）。"""
    ii = np.pad(m.astype(np.float32).cumsum(0).cumsum(1), ((1, 0), (1, 0)))
    win = ii[k:, k:] - ii[:-k, k:] - ii[k:, :-k] + ii[:-k, :-k]
    return float(win.max() / (k * k)) if win.size else 0.0


def rare_scores(a: Any) -> Dict[str, float]:
    """稀有類的「疑似」分數 0～1（只用來排序／挑先導，不是標註；沒有人工驗證過的精準度）。a：寬 750 的遊戲畫面（int16）。
    - heart：戰場上 20 px 視窗內粉紅偏紅（R>210、G<90、80<B<150）佔比 ≥ 0.45 且整張佔比 <1%（排除紅色怪物與火焰背景）。精準度很低、只用來排序。
    damage_wall、shield 沒有可靠的顏色特徵（試過邊緣橘紅條：只抓到熔岩背景，已移除），這裡不給分；先導裡的「疑似」只剩 heart，
    其餘靠之後 Gemini 標註再看。"""
    h, w = a.shape[:2]
    y0, y1 = int(0.12 * h), int(0.72 * h)
    f = np.asarray(a[y0:y1], dtype=np.int16)
    r, g, b = f[..., 0], f[..., 1], f[..., 2]
    out: Dict[str, float] = {}
    heart = (r > 210) & (g < 90) & (b > 80) & (b < 150) & (r - b > 90)
    hs = _box_max(heart, 20)
    if hs >= 0.45 and heart.mean() < 0.01:             # 整體紅粉色太多＝紅色怪物／火焰背景，不是補血愛心
        out["heart"] = round(hs, 3)
    return out


def v2_feature(c: Dict[str, Any]) -> Dict[str, Any]:
    try:
        with Image.open(c["path"]) as im:
            W, H = im.size
    except Exception as e:  # noqa: BLE001
        return {"stem": c["stem"], "err": f"open:{type(e).__name__}"}
    dev = c.get("dev") or SIZE_DEV.get((W, H))
    if not dev:
        return {"stem": c["stem"], "err": f"size:{W}x{H}"}
    if DEV_SIZE.get(dev) != (W, H):
        return {"stem": c["stem"], "err": f"size_vs_dev:{dev}:{W}x{H}"}
    prof = DEV_PROFILE.get(dev, dev)
    rect = tuple(PROFILES[prof]["rect"])
    a = V.load(c["path"], rect)
    sig = battle_signal(a)
    res = {"stem": c["stem"], "dev": dev, "profile": prof, "src_size": [W, H], "rect": list(rect),
           "out_size": [a.shape[1], a.shape[0]], **sig}
    if sig["ok"]:
        res["bars"] = len(V.bar_frames(a))
        # 關卡開場畫面（只有我方 4 顆球和關卡名稱）：沒有任何小血條、上方也沒有 BOSS／ENEMY 大血條 → 戰場上沒有可標的東西
        # 2026-12-08 量（bond 四台 hold-out）：開場畫面中央的水平梯度平均 1.4～5.1，有東西的戰鬥圖 ≥ 6.5；兩個條件都成立才丟
        if c.get("origin") != "v1" and res["bars"] == 0 and not V.top_bar(a) and field_grad(a) < EMPTY_GRAD:
            res["ok"], res["why"] = False, "empty_field"
        else:
            res["thumb"] = thumb(a)
            res["rare"] = rare_scores(a)
    return res


def load_v1_base() -> Tuple[List[Dict[str, Any]], Dict[str, str]]:
    """v1 的 560 張（ml_work/meta.json）＋ v1 的 train/val（ml_work/dataset/split.json）。split 沿用 v1，board_v1 才能在同一驗證集上比。"""
    if not (os.path.exists(META) and os.path.exists(V1_SPLIT)):
        sys.exit("找不到 v1 的 ml_work/meta.json 或 ml_work/dataset/split.json：v2 要沿用 v1 的 560 張與 train/val 切法")
    meta = json.load(open(META, encoding="utf-8"))
    split = json.load(open(V1_SPLIT, encoding="utf-8"))["images"]
    items = []
    for i in meta["images"]:
        sp = split.get(i["stem"], {}).get("split")
        if sp not in ("train", "val"):
            sys.exit(f"v1 split.json 沒有 {i['stem']}")
        items.append({"path": os.path.join(HERE, i["src"]), "src": i["src"], "source": "v1:" + i["category"],
                      "stratum": "v1", "dev": i["dev"], "group": i["group"], "stem": i["stem"], "ts": None,
                      "split_group": i["split_group"], "split": sp, "origin": "v1", "v1_category": i["category"],
                      "v1_kind": i["kind"], "v1_run": i.get("linked_run") or (i["split_group"][4:] if i["split_group"].startswith("run:") else None)})
    return items, {i["stem"]: split[i["stem"]]["split"] for i in meta["images"]}


def sessions_for_bond(new: List[Dict[str, Any]], lobby: Dict[str, List[datetime.datetime]], v1: List[Dict[str, Any]]) -> None:
    """bond 的場次分組：各裝置同一場是同時截的，所以用「各裝置 lobby4p 時間聚成的分界」跨裝置切場次。
    iphone7／8 的圖若落在 v1 shots 某個 run 開始後 V1_RUN_LINK_S 秒內，改併進那個 run 的 split 組（跟 v1 同 train／val，不洩漏）。"""
    allt = sorted(t for ts in lobby.values() for t in ts)
    bounds: List[datetime.datetime] = []
    for t in allt:
        if not bounds or (t - last).total_seconds() > SESSION_BOUND_GAP:
            bounds.append(t)
        last = t
    import bisect
    runs: Dict[str, List[Tuple[datetime.datetime, str]]] = defaultdict(list)
    for it in v1:
        r = it.get("v1_run")
        if it["v1_kind"] == "shots" and r and it["dev"] in ("iphone7", "iphone8"):
            try:
                runs[it["dev"]].append((datetime.datetime.strptime(r, "%Y%m%d-%H%M%S"), it["split_group"]))
            except ValueError:
                pass
    for dev in runs:
        runs[dev] = sorted(set(runs[dev]))
    for c in new:
        ts = c.get("ts")
        if not ts:
            continue
        k = bisect.bisect_right(bounds, ts) - 1
        c["session"] = f"bond_s{k:03d}_{bounds[k].strftime('%m%d-%H%M%S')}" if k >= 0 else "bond_s_pre"
        c["split_group"] = c["session"]
        for t0, grp in reversed(runs.get(c["dev"], [])):
            if 0 <= (ts - t0).total_seconds() <= V1_RUN_LINK_S:
                c["split_group"], c["linked_v1_group"] = grp, grp
                break


def thumbs_mat(items: List[Dict[str, Any]]) -> Any:
    return np.array([np.asarray(c["thumb"], dtype=np.float32).ravel() for c in items])


def mse_to(T: Any, M: Any) -> Any:
    """T（n×d）對 M（m×d）的平均平方差矩陣。"""
    return ((T * T).sum(1)[:, None] + (M * M).sum(1)[None, :] - 2 * T @ M.T) / T.shape[1]


def fps_select(pool: List[Dict[str, Any]], T_pool: Any, T_ref: Any, n: int, score: Optional[Any] = None) -> List[int]:
    """farthest-point sampling：每次挑「離已有圖（v1＋已選）最遠」的，同一場次有張數上限（不夠就放寬）。
    score（可省略）：先挑分數高的前半名額（仍要和已選的相距至少 2 倍去重門檻）。回 pool 的索引。"""
    if n <= 0 or not pool:
        return []
    sess = [c.get("split_group") or c["group"] for c in pool]
    cap = 2
    cnt = Counter(sess)
    while sum(min(v, cap) for v in cnt.values()) < min(n, len(pool)):
        cap += 1
    mind = mse_to(T_pool, T_ref).min(1) if len(T_ref) else np.full(len(pool), 1e9, dtype=np.float32)
    chosen: List[int] = []
    used: Counter = Counter()
    avail = np.ones(len(pool), dtype=bool)
    def take(i: int) -> None:
        chosen.append(i)
        used[sess[i]] += 1
        avail[i] = False
        np.minimum(mind, mse_to(T_pool, T_pool[i:i + 1])[:, 0], out=mind)
        for j in range(len(pool)):
            if avail[j] and used[sess[j]] >= cap:
                avail[j] = False
    if score is not None:
        want = n // 2
        order = np.argsort(-np.asarray(score), kind="stable")
        for i in order:
            if len(chosen) >= want or score[i] <= 0:
                break
            if avail[i] and mind[i] >= 2 * V2_DEDUP:
                take(int(i))
    while len(chosen) < n and avail.any():
        i = int(np.argmax(np.where(avail, mind, -1.0)))
        take(i)
    return chosen


def assign_val(new: List[Dict[str, Any]], seed: int, base: List[Dict[str, Any]]) -> None:
    """新圖的 train／val：以 split_group 為單位（同一場不拆開，四台同時截的 bond 圖也是同一組）。
    被併進 v1 組的繼承 v1 的 split；其餘依「裝置」補到各裝置（含 v1）總張數的約 15% 進 val（main16pm／ipad 優先，
    因為 v1 的 val 幾乎沒有這兩台，裝置子集指標才算得出來）。"""
    rng = random.Random(seed)
    free: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for c in new:
        if c.get("inherit_split"):
            c["split"] = c["inherit_split"]
        else:
            free[c["split_group"]].append(c)
    allc = base + new
    # 繼承的 group 決定後，同 split_group 的 free 圖也要跟（不會發生：inherit 以 split_group 為鍵，但保險）
    decided: Dict[str, str] = {}
    for dev in ("main16pm", "ipad", "iphone7", "iphone8"):
        tot = sum(1 for c in allc if c["dev"] == dev)
        target = V2_VAL_FRAC * tot
        nval = sum(1 for c in base if c["dev"] == dev and c["split"] == "val") + \
            sum(1 for c in new if c["dev"] == dev and c.get("inherit_split") == "val") + \
            sum(1 for g, v in decided.items() if v == "val" for c in free[g] if c["dev"] == dev)
        names = sorted(g for g, items in free.items() if g not in decided and any(c["dev"] == dev for c in items))
        rng.shuffle(names)
        for g in names:
            n_dev = sum(1 for c in free[g] if c["dev"] == dev)
            if nval >= target or (nval + n_dev > target * 1.4 and nval > 0):
                continue
            decided[g] = "val"
            nval += n_dev
    for g, items in free.items():
        for c in items:
            c["split"] = decided.get(g, "train")


def v2_save(c: Dict[str, Any]) -> str:
    a = V.load(c["path"], tuple(c["rect"]))
    Image.fromarray(np.clip(a, 0, 255).astype(np.uint8)).save(os.path.join(V2_POOL, c["stem"] + ".jpg"), quality=JPEG_Q)
    return c["stem"]


def build_v2(args: Any) -> None:
    base, v1_split = load_v1_base()
    v1_src = {c["src"] for c in base}
    new, pre, lobby = v2_candidates(v1_src)
    sessions_for_bond(new, lobby, base)
    v1_sg = {c["split_group"]: c for c in base}
    for c in new:
        c.setdefault("split_group", f"fx:{c['group']}")
        c["origin"] = "new"
        if c["source"] == "shots" and c["split_group"] in v1_sg:       # 同一個 shots run 在 v1 有圖 → 沿用 v1 的 train／val
            c["inherit_split"], c["linked_v1_group"] = v1_sg[c["split_group"]]["split"], c["split_group"]
    # 同一個 fixture 資料夾群組在 v1 已有 → 沿用 v1 的 split_group／split（同資料夾同一組，不洩漏）
    v1_by_group = {c["group"]: c for c in base}
    for c in new:
        if c["group"] in v1_by_group and c["group"] != "bond__" + str(c["dev"]):
            h = v1_by_group[c["group"]]
            c["split_group"], c["inherit_split"], c["linked_v1_group"] = h["split_group"], h["split"], h["split_group"]
        elif c.get("linked_v1_group"):
            h = next(b for b in base if b["split_group"] == c["linked_v1_group"])
            c["inherit_split"] = h["split"]
    allc = base + new
    with ProcessPoolExecutor(args.workers) as ex:
        feats = list(ex.map(v2_feature, allc, chunksize=8))
    by_stem = {c["stem"]: c for c in allc}
    for f in feats:
        by_stem[f["stem"]].update({k: v for k, v in f.items() if k != "stem"})
    stat: Dict[str, Counter] = defaultdict(Counter)       # source → 計數
    for (src, why), n in pre.items():
        stat[src]["cand"] += n
        stat[src]["pre_" + why] += n
    ok_new = []
    for c in new:
        st = stat[c["source"]]
        st["cand"] += 1
        if c.get("err"):
            st["err_" + c["err"].split(":")[0]] += 1
        elif not c["ok"]:
            st["not_battle_" + c["why"]] += 1
        else:
            st["battle"] += 1
            ok_new.append(c)
    T_v1 = thumbs_mat(base)
    # 新圖去重：先對 v1，再對已留下的新圖（依 stem 排序；全域一次）
    kept: List[Dict[str, Any]] = []
    if ok_new:
        T_new = thumbs_mat(ok_new)
        d_v1 = mse_to(T_new, T_v1).min(1)
        D = mse_to(T_new, T_new)
        order = sorted(range(len(ok_new)), key=lambda i: ok_new[i]["stem"])
        kept_i: List[int] = []
        for i in order:
            c = ok_new[i]
            if d_v1[i] < V2_DEDUP:
                stat[c["source"]]["dup_v1"] += 1
            elif kept_i and D[i, kept_i].min() < V2_DEDUP:
                stat[c["source"]]["dup_new"] += 1
            else:
                kept_i.append(i)
        kept = [ok_new[i] for i in kept_i]
    chosen: List[Dict[str, Any]] = []
    quota = {"main16pm": args.quota_main16pm, "ipad": args.quota_ipad, "supp": args.quota_supp}
    for st in ("main16pm", "ipad", "supp"):
        for fb in (False, True):                       # 先主要來源，不夠的缺口才用後備來源補
            need = quota[st] - sum(1 for c in chosen if c["stratum"] == st)
            pool = [c for c in kept if c["stratum"] == st and bool(c.get("fallback")) == fb]
            if need <= 0 or not pool:
                continue
            T_pool = thumbs_mat(pool)
            ref = np.vstack([T_v1] + ([thumbs_mat(chosen)] if chosen else []))
            sc = [sum(c.get("rare", {}).values()) for c in pool] if st == "supp" else None
            pick = fps_select(pool, T_pool, ref, need, sc)
            chosen += [pool[i] for i in pick]
    for c in chosen:
        stat[c["source"]]["selected"] += 1
    assign_val(chosen, args.seed, base)
    for c in base:
        c["split_group"] = c["split_group"]
    final = base + chosen
    # ---- 報表 ----
    n_by = Counter((c["origin"], c["stratum"]) for c in final)
    print(f"v1 底 {len(base)} 張（沿用 v1 的 train {sum(1 for c in base if c['split'] == 'train')}／val "
          f"{sum(1 for c in base if c['split'] == 'val')}）　新候選 {len(new)}　戰鬥圖 {len(ok_new)}　去重後 {len(kept)}　"
          f"新選 {len(chosen)}　v2 合計 {len(final)}")
    print(f"{'來源':<18}{'候選':>6}{'檔名丟':>7}{'尺寸錯':>7}{'非戰鬥':>7}{'戰鬥':>6}{'對v1重':>7}{'對新重':>7}{'選':>5}")
    for src, v in sorted(stat.items()):
        pre_n = sum(n for k, n in v.items() if k.startswith("pre_"))
        err_n = sum(n for k, n in v.items() if k.startswith("err_"))
        nb = sum(n for k, n in v.items() if k.startswith("not_battle_"))
        print(f"{src:<18}{v['cand']:>6}{pre_n:>7}{err_n:>7}{nb:>7}{v['battle']:>6}{v['dup_v1']:>7}{v['dup_new']:>7}{v['selected']:>5}")
    print("各裝置張數（含 v1）：", dict(Counter(c["dev"] for c in final)))
    print("各 stratum：", {f"{o}/{s}": n for (o, s), n in sorted(n_by.items())})
    print("train/val：", dict(Counter(c["split"] for c in final)),
          "　新增部分：", dict(Counter(c["split"] for c in chosen)),
          "　split_group 數：", len({c["split_group"] for c in final}))
    print("新圖 by 裝置：", dict(Counter(c["dev"] for c in chosen)), "　by 來源：", dict(Counter(c["source"] for c in chosen)))
    print("目標：main16pm 新增", args.quota_main16pm, "ipad 新增", args.quota_ipad, "補挑", args.quota_supp,
          "→ 實際", {s: sum(1 for c in chosen if c["stratum"] == s) for s in ("main16pm", "ipad", "supp")})
    if args.dry_run:
        print("（dry-run：沒寫任何檔）")
        return
    os.makedirs(V2_DIR, exist_ok=True)
    if os.path.isdir(V2_POOL):
        shutil.rmtree(V2_POOL)
    os.makedirs(V2_POOL)
    with ProcessPoolExecutor(args.workers) as ex:
        list(ex.map(v2_save, final, chunksize=4))
    images = []
    for c in sorted(final, key=lambda c: c["stem"]):
        images.append({"stem": c["stem"], "file": f"pool/{c['stem']}.jpg", "src": c["src"], "origin": c["origin"],
                       "stratum": c["stratum"], "source": c["source"], "dev": c["dev"], "profile": c["profile"],
                       "group": c["group"], "split_group": c["split_group"], "split": c["split"],
                       "src_size": c["src_size"], "rect": c["rect"], "out_size": c["out_size"],
                       "gold": c["gold"], "popup": c["popup"], "bars": c.get("bars", 0),
                       "rare": {k: round(float(v), 4) for k, v in c.get("rare", {}).items()},
                       **({"session": c["session"]} if c.get("session") else {}),
                       **({"linked_v1_group": c["linked_v1_group"]} if c.get("linked_v1_group") else {}),
                       **({"v1_category": c["v1_category"]} if c.get("v1_category") else {})})
    man = {"version": 2, "classes": CLASSES_V2, "crop_spec": crop_spec(), "val_frac": V2_VAL_FRAC, "seed": args.seed,
           "split_rule": "以 split_group（場次）為單位 group split：v1 的 560 張沿用 v1 split.json；新圖在各 stratum 約 15% 進 val；"
                         "同場次（bond 跨裝置同一個 lobby 分界）、同 fixture 資料夾、併進 v1 run 的圖一定同一邊",
           "quota": quota, "dedup": {"field_y": FIELD_Y, "thumb": THUMB, "mse_max": DEDUP_MSE},
           "stats": {"per_source": {k: dict(v) for k, v in sorted(stat.items())},
                     "by_dev": dict(Counter(c["dev"] for c in final)),
                     "by_stratum": {f"{o}/{s}": n for (o, s), n in sorted(n_by.items())},
                     "split": dict(Counter(c["split"] for c in final))},
           "images": images}
    tmp = V2_MANIFEST + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(man, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, V2_MANIFEST)
    print(f"輸出 {len(images)} 張 → {V2_POOL}／manifest：{V2_MANIFEST}")
    if args.pilot:
        pick_pilot(args.pilot, images, kept_pool=chosen)
    if args.audit:
        rng = random.Random(args.seed)
        paths = [os.path.join(V2_DIR, i["file"]) for i in images if i["origin"] == "new"]
        contact(rng.sample(paths, min(args.audit, len(paths))), os.path.join(WORK, "audit_v2_new.jpg"))
        print("抽查聯絡表：ml_work/audit_v2_new.jpg")


def pick_pilot(n: int, images: List[Dict[str, Any]], kept_pool: Any = None) -> None:
    """先導子集：main16pm 新增 n//3、ipad 新增 n//3、其餘為疑似含盾牌／火牆／愛心／移動板／地雷的圖（依 rare 分數）。各挑不同場次。"""
    new = [i for i in images if i["origin"] == "new"]
    k = n // 3
    rest = n - 2 * k
    sel: List[Dict[str, Any]] = []
    used_sess = set()

    def grab(cands: List[Dict[str, Any]], m: int) -> None:
        got = 0
        for i in cands:
            if got >= m:
                break
            if i in sel or i["split_group"] in used_sess:
                continue
            sel.append(i)
            used_sess.add(i["split_group"])
            got += 1
    rng = random.Random(1)
    for st in ("main16pm", "ipad"):
        c = sorted([i for i in new if i["stratum"] == st], key=lambda i: i["stem"])
        rng.shuffle(c)
        grab(c, k)
    sus = sorted(new, key=lambda i: -sum(i["rare"].values()))
    grab([i for i in sus if sum(i["rare"].values()) > 0], rest)
    atomic_write(V2_PILOT, {"n": len(sel), "stems": [i["stem"] for i in sel],
                            "detail": [{"stem": i["stem"], "stratum": i["stratum"], "dev": i["dev"], "rare": i["rare"]} for i in sel]})
    print(f"先導子集 {len(sel)} 張 → {V2_PILOT}：", Counter(i["stratum"] for i in sel))


def atomic_write(path: str, obj: Any) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


# =====================================================================================================================
# v3（2026-12-10，12 類＝v2 的 11 類＋ally）。只新增，不動上面 v1／v2 的函式與輸出。
# v3 = v2 的 729 張（pool jpg 逐位元組複製、沿用 v2 的 train/val）＋ 12/9 20:00 起聖誕活動（xmas_king／xmas_queen）四台連線的新圖
#      ＋ 2 個 bond 保留場次的圖。新圖照 v2 同一條路（view.load、各裝置 rect、寬 750、JPEG 95）裁切。
# 防洩漏：四台連線同一場的 run id 不同（開始時間差最多約 80 秒），所以 split_group 以「連線房間」為單位（開始時間相距 >COOP_GAP_S 才算下一場）；
#        13 個「找不到自己的球」失敗所在的房間一律進 val（holdout_groups.json），convert v3 也會再檢查一次。
# =====================================================================================================================
CLASSES_V3 = CLASSES_V2 + ["ally"]                                   # 0～10 與 v2 相同，11 新增
V3_DIR = os.path.join(WORK, "dataset_v3")
V3_POOL = os.path.join(V3_DIR, "pool")
V3_MANIFEST = os.path.join(V3_DIR, "manifest.json")
V3_PILOT = os.path.join(V3_DIR, "pilot.json")
V3_HOLDOUT = os.path.join(V3_DIR, "holdout_groups.json")
V2_DIR_POOL = V2_POOL
CURATED = os.path.join(WORK, "curated_pool")
V3_SINCE = "20261209-200000"
V3_UNTIL = "20261210-060000"   # 上限：聖誕活動到 12/18 還會繼續跑，重建 v3 時不能把之後的 run 也收進來（選圖會變）
V3_STAGES = ("xmas_king", "xmas_queen")
V3_QUOTA_PER_DEV = 60
COOP_GAP_S = 120          # 秒：連線開始時間（ev:start）和前一筆相距超過這個，算下一個房間（同房四台最多差約 80 秒，房間之間 3～4 分鐘）
BOND_V3_TAGS = re.compile(r"^(battle4p|unknown|noaim.*|no_target.*)$")
BOND_SESSION_LEAD_S = 15   # 秒：bond 保留房間的圖＝[該房最早 run id 時間－15 秒, 下一房最早 run id 時間－15 秒)（run id 約在進大廳時，四台差 <20 秒）
TOP_BALL_U = 60.0          # 球心離 field 上緣（球心可到的最高處）這麼近（u）算「貼著上牆／BOSS 血條下」
BOARD_V2_ONNX = os.path.join(HERE, "assets", "vision", "board_v2.onnx")
PRESCORE_CONF = 0.30
# 13 個「找不到自己的球」失敗（2026-12-10，event.log／bond.log）。之後要拿來驗證引擎功能，所在房間一律進 val。
V3_HOLDOUTS = [("event.log", "2026-12-10 00:15:59", "iphone7"), ("event.log", "2026-12-10 00:28:57", "iphone7"),
               ("event.log", "2026-12-10 00:56:32", "main16pm"), ("event.log", "2026-12-10 01:03:17", "main16pm"),
               ("event.log", "2026-12-10 01:08:01", "ipad"), ("event.log", "2026-12-10 01:17:52", "ipad"),
               ("event.log", "2026-12-10 01:46:45", "ipad"), ("event.log", "2026-12-10 01:57:09", "iphone8"),
               ("event.log", "2026-12-10 02:04:35", "iphone8"), ("event.log", "2026-12-10 02:05:10", "ipad"),
               ("event.log", "2026-12-10 02:09:05", "iphone8"),
               ("bond.log", "2026-12-10 03:43:11", "ipad"), ("bond.log", "2026-12-10 05:08:14", "iphone8")]


def _jsonl(path: str) -> List[Dict[str, Any]]:
    out = []
    if os.path.exists(path):
        for line in open(path, encoding="utf-8"):
            try:
                out.append(json.loads(line))
            except ValueError:
                continue
    return out


def _run_epoch(run: str) -> float:
    import time
    return time.mktime(time.strptime(run, "%Y%m%d-%H%M%S"))


def _cluster(items: List[Tuple[float, str, str]], gap: float) -> Dict[str, str]:
    """[(時間, run, 裝置)] → {run: 房間名（最早的 run）}。依時間排序，和前一筆相距 > gap 就開新房間。"""
    rooms: Dict[str, str] = {}
    cur: Optional[str] = None
    last = -1e18
    members: Dict[str, List[Tuple[str, str]]] = defaultdict(list)
    for t, run, dev in sorted(items):
        if cur is None or t - last > gap:
            cur = run
        last = t
        rooms[run] = cur
        members[cur].append((run, dev))
    for room, mem in members.items():
        devs = Counter(d for _r, d in mem)
        if any(n > 1 for n in devs.values()):
            # 同一台在一個房間出現兩次：分群太寬（保守：仍合成一組，不會洩漏，只是組比較大）
            print(f"!! 房間 {room} 同一台出現多次：{dict(devs)}（仍視為同一組）")
    return rooms


def v3_event_rooms() -> Tuple[Dict[Tuple[str, str], Dict[str, Any]], Dict[str, str]]:
    """runs.jsonl → ({(run, 裝置): {stage, start, end}}, {run: 房間})；只收 V3_SINCE 之後、聖誕兩關。"""
    runs: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for r in _jsonl(os.path.join(SHOTS, "runs.jsonl")):
        run, dev = r.get("run") or "", r.get("dev")
        if run < V3_SINCE or run >= V3_UNTIL or r.get("stage") not in V3_STAGES or dev not in DEV_SIZE:
            continue
        d = runs.setdefault((run, dev), {"stage": r["stage"], "start": None, "end": None, "result": None})
        if r.get("ev") == "start":
            d["start"] = r["t"] if d["start"] is None else min(d["start"], r["t"])
        elif r.get("ev") == "end":
            d["end"] = r["t"] if d["end"] is None else max(d["end"], r["t"])
            d["result"] = r.get("result")
    items = [(d["start"] if d["start"] is not None else _run_epoch(run), run, dev) for (run, dev), d in runs.items()]
    return runs, _cluster(items, COOP_GAP_S)


def v3_bond_rooms() -> Tuple[Dict[Tuple[str, str], Dict[str, Any]], Dict[str, str]]:
    """bond 的 run 只在 shots.jsonl（每發一筆）→ ({(run, 裝置): {first, last}}, {run: 房間})；只收 12/10。"""
    runs: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for r in _jsonl(os.path.join(SHOTS, "shots.jsonl")):
        run, dev = r.get("run") or "", r.get("dev")
        if r.get("stage") != "bond" or not run.startswith("20261210") or dev not in DEV_SIZE:
            continue
        d = runs.setdefault((run, dev), {"first": r["t"], "last": r.get("t_end") or r["t"]})
        d["first"] = min(d["first"], r["t"])
        d["last"] = max(d["last"], r.get("t_end") or r["t"])
    items = [(_run_epoch(run), run, dev) for (run, dev) in runs]
    return runs, _cluster(items, COOP_GAP_S)


def v3_holdouts(ev_runs: Dict[Tuple[str, str], Dict[str, Any]], ev_rooms: Dict[str, str],
                bd_runs: Dict[Tuple[str, str], Dict[str, Any]], bd_rooms: Dict[str, str]) -> List[Dict[str, Any]]:
    """每個失敗時間＋裝置 → 所在 run 與房間（split_group）。event：該台 start ≤ t ≤ end+5 秒、run 在 12/10；
    bond：該台 shots.jsonl 裡 run id 時間 ≤ t 的最後一場（10 分鐘內）。對不上就停。"""
    import time
    out = []
    for log, ts, dev in V3_HOLDOUTS:
        t = time.mktime(time.strptime(ts, "%Y-%m-%d %H:%M:%S"))
        hit = None
        if log == "event.log":
            for (run, d), v in ev_runs.items():
                if d == dev and run.startswith("20261210") and v["start"] is not None and v["start"] <= t \
                        and (v["end"] is None or t <= v["end"] + 5):
                    hit = (run, v["stage"], "coop:" + ev_rooms[run])
        else:
            best = None                      # 該台 run id 時間（開場）≤ t 的最後一場，且 10 分鐘內
            for (run, d), v in bd_runs.items():
                t0 = _run_epoch(run)
                if d == dev and t0 <= t and t - t0 <= 600:
                    if best is None or t0 > best[1]:
                        best = (run, t0)
            if best:
                hit = (best[0], "bond", "bond:" + bd_rooms[best[0]])
        if not hit:
            sys.exit(f"保留場次對不上：{log} {ts} {dev}")
        out.append({"log": log, "time": ts, "dev": dev, "run": hit[0], "stage": hit[1], "split_group": hit[2]})
    return out


def v3_candidates(ev_runs: Dict[Tuple[str, str], Dict[str, Any]], ev_rooms: Dict[str, str],
                  bd_rooms: Dict[str, str], hold: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """新圖候選：聖誕兩關的 shots before／after（四台）＋ bond 保留房間的戰鬥圖（四台）。"""
    out: List[Dict[str, Any]] = []
    hold_runs = {(h["run"], h["dev"]) for h in hold}
    for dev in ("main16pm", "ipad", "iphone8", "iphone7"):
        for p in sorted(glob.glob(os.path.join(SHOTS, dev, "*.jpg"))):
            m = re.match(r"(\d{8}-\d{6})_(\d+)_(before|after)\.jpg$", os.path.basename(p))
            if not m or (m.group(1), dev) not in ev_runs:
                continue
            run, nnn, kind = m.groups()
            stage = ev_runs[(run, dev)]["stage"]
            grp = f"{stage}__{dev}-{run}"
            out.append({"path": p, "src": os.path.relpath(p, HERE), "source": "shots_" + stage, "stratum": dev, "dev": dev,
                        "group": grp, "stem": f"{grp}__{nnn}" + ("" if kind == "before" else "-after"), "run": run,
                        "kind": kind, "stage": stage, "split_group": "coop:" + ev_rooms[run],
                        "forced": (run, dev) in hold_runs})
    # bond 保留房間：該房間最早 run id 時間往前 BOND_SESSION_LEAD_S 秒，到下一個房間最早 run id 往前同樣秒數為止
    rooms = sorted({(_run_epoch(r), r) for r in set(bd_rooms.values())})
    hold_bond = {h["split_group"][5:]: h for h in hold if h["split_group"].startswith("bond:")}
    for i, (t0, room) in enumerate(rooms):
        if room not in hold_bond:
            continue
        lo = t0 - BOND_SESSION_LEAD_S
        hi = rooms[i + 1][0] - BOND_SESSION_LEAD_S if i + 1 < len(rooms) else t0 + 600
        for dev in ("main16pm", "ipad", "iphone8", "iphone7"):
            for p in sorted(glob.glob(os.path.join(BOND, dev, "1210-*"))):
                fn = os.path.basename(p)
                ts = _ts_from_name(fn)
                if not ts or not fn.lower().endswith(EXTS) or _bond_jpg_dup(p) or not BOND_V3_TAGS.match(_bond_tag(fn)):
                    continue
                if lo <= ts.timestamp() < hi:
                    out.append({"path": p, "src": os.path.relpath(p, HERE), "source": "bond_" + dev, "stratum": dev, "dev": dev,
                                "group": "bond__" + dev, "stem": f"bond__{dev}__{gid_safe(os.path.splitext(fn)[0])}",
                                "run": room, "kind": "bond", "stage": "bond", "split_group": "bond:" + room, "forced": True})
    dup = [s for s, n in Counter(c["stem"] for c in out).items() if n > 1]
    assert not dup, f"stem 撞名：{dup[:5]}"
    return out


_PRESCORE: Dict[str, Any] = {}


def v3_feature(c: Dict[str, Any]) -> Dict[str, Any]:
    """v2_feature（戰鬥判斷、空盤面、縮圖）＋ 球號（找到幾顆、有沒有貼著上牆）＋ board_v2.onnx 預掃（只拿來排序挑圖，不是標註）。"""
    res = v2_feature(c)
    if res.get("err") or not res.get("ok"):
        return res
    a = V.load(c["path"], tuple(res["rect"]))
    h = a.shape[0]
    try:
        labs = V.find_labels(a)
    except Exception as e:  # noqa: BLE001
        labs = {}
        res["label_err"] = f"{type(e).__name__}"
    fy0 = PROFILES[res["profile"]]["field"][2] * h
    res["n_balls"] = len(labs)
    res["top_ball"] = any(v[1] * h < fy0 + TOP_BALL_U for v in labs.values())
    pre: Dict[str, int] = {}
    if os.path.exists(BOARD_V2_ONNX):
        if "m" not in _PRESCORE:
            sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
            from onnx_board import OnnxBoard
            _PRESCORE["m"] = OnnxBoard(BOARD_V2_ONNX, threads=1)
        for d in _PRESCORE["m"].detect(a, PRESCORE_CONF):
            pre[d["cls"]] = pre.get(d["cls"], 0) + 1
    res["prescore"] = pre
    return res


def v3_priority(c: Dict[str, Any]) -> float:
    """挑圖優先分數：傷害壁／地雷／盾牌（board_v2 預掃）、球貼著上牆或四顆沒找齊（球號被 BOSS 血條蓋住）。"""
    p = c.get("prescore") or {}
    s = 1.5 * min(2, p.get("damage_wall", 0)) + 1.0 * min(3, p.get("mine", 0)) + 1.0 * min(2, p.get("shield", 0))
    s += 0.3 * min(2, p.get("gravity", 0)) + 0.3 * min(2, p.get("heart", 0))
    s += 1.5 if c.get("top_ball") else 0.0
    s += 1.0 if c.get("n_balls", 4) < 4 else 0.0
    return s


def v3_save(c: Dict[str, Any]) -> str:
    a = V.load(c["path"], tuple(c["rect"]))
    Image.fromarray(np.clip(a, 0, 255).astype(np.uint8)).save(os.path.join(V3_POOL, c["stem"] + ".jpg"), quality=JPEG_Q)
    return c["stem"]


def _sha1(p: str) -> str:
    import hashlib
    h = hashlib.sha1()
    with open(p, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def v3_curated_copy(new: List[Dict[str, Any]]) -> Tuple[int, int]:
    """新選的原圖複製到 ml_work/curated_pool/<裝置>/<類別>/（shots → event_xmas/shots_<檔名>；bond → battle/bond_<檔名>），
    manifest.json 用現有格式追加（entries 同欄位；summary.by_device_category／total_files／total_bytes 重算；note 保留）。
    不重跑 ml_work/curate_pool.py（它會改寫 manifest 格式、把 12/8 手動刪掉的 22 張 main16pm _end 加回來）。"""
    mp = os.path.join(CURATED, "manifest.json")
    man = json.load(open(mp, encoding="utf-8")) if os.path.exists(mp) else {"summary": {}, "entries": []}
    ent = {e["dst"]: e for e in man.get("entries", [])}
    copied = skipped = 0
    for c in new:
        fn = os.path.basename(c["path"])
        if c["kind"] == "bond":
            cat, name, kind = "battle", "bond_" + re.sub(r"\[(\d+)\]", r"_\1", fn), "bond"
        else:
            cat, name, kind = "event_xmas", "shots_" + fn, "shots"
        dst_abs = os.path.join(CURATED, c["dev"], cat, name)
        dst = os.path.relpath(dst_abs, HERE)
        sha = _sha1(c["path"])
        if os.path.isfile(dst_abs) and _sha1(dst_abs) == sha:
            skipped += 1
        else:
            os.makedirs(os.path.dirname(dst_abs), exist_ok=True)
            shutil.copyfile(c["path"], dst_abs + ".part")
            os.replace(dst_abs + ".part", dst_abs)
            copied += 1
        W, H = c["src_size"]
        ent[dst] = {"dst": dst, "src": c["src"], "sha1": sha, "device": c["dev"], "category": cat, "classes": [],
                    "source_kind": kind, "width": W, "height": H, "v3_stem": c["stem"], "stage": c["stage"]}
    out = sorted((e for e in ent.values() if os.path.isfile(os.path.join(HERE, e["dst"]))), key=lambda e: e["dst"])
    summ: Dict[str, Dict[str, int]] = defaultdict(lambda: {"files": 0, "bytes": 0})
    for e in out:
        k = f"{e['device']}/{e['category']}"
        summ[k]["files"] += 1
        summ[k]["bytes"] += os.path.getsize(os.path.join(HERE, e["dst"]))
    s = dict(man.get("summary") or {})
    s["by_device_category"] = dict(sorted(summ.items()))
    s["total_files"] = len(out)
    s["total_bytes"] = sum(v["bytes"] for v in summ.values())
    s["note_v3"] = "2026-12-10: build_dataset.py --version v3 追加聖誕活動（event_xmas）與 bond 保留場次（battle/bond_1210-*）原圖"
    man.update(generated=datetime.datetime.now().isoformat(timespec="seconds"), count=len(out), summary=s, entries=out)
    atomic_write(mp, man)
    return copied, skipped


def v3_pick_pilot(n: int, images: List[Dict[str, Any]]) -> None:
    """先導：亮色／火傷害壁、地雷多、球貼上牆、盾牌、舊圖 2 張、髒標 bond__20261104-224806__iphone8-162。各挑不同房間。"""
    sel: List[Dict[str, Any]] = []
    used = set()
    new = sorted([i for i in images if i["origin"] == "new"], key=lambda i: i["stem"])
    rng = random.Random(7)
    rng.shuffle(new)

    def grab(cands: List[Dict[str, Any]], m: int, tag: str) -> None:
        got = 0
        for i in cands:
            if got >= m:
                break
            if i in sel or (i["split_group"], i["dev"]) in used:
                continue
            sel.append(dict(i, pilot_why=tag))
            used.add((i["split_group"], i["dev"]))
            got += 1
    pre = lambda i, k: (i.get("prescore") or {}).get(k, 0)   # noqa: E731
    grab([i for i in new if i.get("stage") == "xmas_queen" and pre(i, "damage_wall")] +
         [i for i in new if i.get("stage") == "xmas_queen"], 3, "亮色傷害壁（queen）")
    grab([i for i in new if i["dev"] == "ipad" and i.get("stage") == "xmas_king"], 2, "iPad king（火牆／重力）")
    grab(sorted(new, key=lambda i: -pre(i, "mine")), 2, "地雷多")
    grab([i for i in new if i.get("top_ball")] + [i for i in new if i.get("n_balls", 4) < 4], 2, "球貼上牆")
    grab(sorted(new, key=lambda i: -pre(i, "shield")), 1, "盾牌")
    old = sorted([i for i in images if i["origin"] != "new"], key=lambda i: i["stem"])
    dirty = [i for i in old if i["stem"] == "bond__20261104-224806__iphone8-162"]
    grab(dirty, 1, "髒標 gravity r≈335")
    grab([i for i in old if "warp" in i["stem"] or i.get("v1_category") == "reizetsu"], 1, "舊圖 warp")
    grab([i for i in old if i.get("dev") == "main16pm"], max(0, n - len(sel)), "舊圖 main16pm")
    atomic_write(V3_PILOT, {"n": len(sel), "stems": [i["stem"] for i in sel],
                            "detail": [{"stem": i["stem"], "why": i["pilot_why"], "dev": i["dev"]} for i in sel]})
    print(f"先導 {len(sel)} 張 → {V3_PILOT}：", [i["pilot_why"] for i in sel])


def build_v3(args: Any) -> None:
    if not os.path.exists(V2_MANIFEST):
        sys.exit("找不到 ml_work/dataset_v2/manifest.json：v3 要沿用 v2 的 729 張與 train/val")
    ref = json.load(open(os.path.join(HERE, "assets", "vision", "board_v2.json"), encoding="utf-8"))["crop_spec"]["sizes"]
    if crop_spec()["sizes"] != ref:
        sys.exit("crop_spec 和 assets/vision/board_v2.json 不一致，停止")
    v2m = json.load(open(V2_MANIFEST, encoding="utf-8"))
    base = []
    for i in v2m["images"]:
        p = os.path.join(V2_DIR, i["file"])
        if not os.path.exists(p):
            sys.exit(f"v2 pool 缺圖：{p}")
        base.append(dict(i, origin="v2" if i["origin"] == "new" else i["origin"], v2_origin=i["origin"], pool_src=p))
    ev_runs, ev_rooms = v3_event_rooms()
    bd_runs, bd_rooms = v3_bond_rooms()
    hold = v3_holdouts(ev_runs, ev_rooms, bd_runs, bd_rooms)
    hold_groups = sorted({h["split_group"] for h in hold})
    new = v3_candidates(ev_runs, ev_rooms, bd_rooms, hold)
    print(f"聖誕 run {len(ev_runs)}（房間 {len(set(ev_rooms.values()))}）　bond 12/10 run {len(bd_runs)}（房間 {len(set(bd_rooms.values()))}）"
          f"　保留失敗 {len(hold)} 個 → 房間 {len(hold_groups)} 個　新候選 {len(new)}")
    with ProcessPoolExecutor(args.workers) as ex:
        feats = list(ex.map(v3_feature, new, chunksize=4))
    by = {c["stem"]: c for c in new}
    for f in feats:
        by[f["stem"]].update({k: v for k, v in f.items() if k != "stem"})
    stat: Dict[str, Counter] = defaultdict(Counter)
    ok = []
    for c in new:
        st = stat[c["dev"]]
        st["cand"] += 1
        if c.get("err"):
            st["err"] += 1
        elif not c["ok"]:
            st["not_battle_" + c["why"]] += 1
        else:
            st["battle"] += 1
            ok.append(c)
    T_v2 = np.array([thumb(np.asarray(Image.open(c["pool_src"]).convert("RGB"), dtype=np.int16)).ravel() for c in base],
                    dtype=np.float32)
    # 去重（對 v2、對已留的新圖；保留失敗那台那一場的圖一律留，不去重）
    forced = [c for c in ok if c["forced"]]          # 失敗那台那一場的 shots 圖、bond 保留房間的圖
    rest = sorted([c for c in ok if c not in forced], key=lambda c: c["stem"])
    kept = list(forced)
    if rest:
        T_rest = thumbs_mat(rest)
        d_v2 = mse_to(T_rest, T_v2).min(1)
        kept_T = [np.asarray(c["thumb"], dtype=np.float32).ravel() for c in kept]
        for i, c in enumerate(rest):
            if d_v2[i] < args.dedup_mse:
                stat[c["dev"]]["dup_v2"] += 1
                continue
            t = T_rest[i]
            if kept_T and float(mse_to(t[None], np.array(kept_T)).min()) < args.dedup_mse:
                stat[c["dev"]]["dup_new"] += 1
                continue
            kept.append(c)
            kept_T.append(t)
    chosen: List[Dict[str, Any]] = []
    for dev in ("main16pm", "ipad", "iphone8", "iphone7"):
        f_dev = [c for c in kept if c["dev"] == dev and c in forced]
        chosen += f_dev
        need = args.quota_per_dev - len(f_dev)
        pool = [c for c in kept if c["dev"] == dev and c not in forced]
        if need > 0 and pool:
            refT = np.vstack([T_v2] + ([thumbs_mat(chosen)] if chosen else []))
            pick = fps_select(pool, thumbs_mat(pool), refT, need, [v3_priority(c) for c in pool])
            chosen += [pool[i] for i in pick]
    # 同一個保留房間的其他台、其他圖：照常挑，但 split 一律 val
    for c in chosen:
        c["split"] = "val" if c["split_group"] in hold_groups else "train"
        c["origin"] = "new"
        stat[c["dev"]]["selected"] += 1
    final = base + chosen
    clash = {c["split_group"] for c in final if c["split"] == "train"} & {c["split_group"] for c in final if c["split"] == "val"}
    if clash:
        sys.exit(f"同一個 split_group 同時在 train 和 val：{sorted(clash)[:5]}")
    print(f"{'裝置':<10}{'候選':>6}{'戰鬥':>6}{'對v2重':>7}{'對新重':>7}{'選':>5}")
    for dev, v in sorted(stat.items()):
        print(f"{dev:<10}{v['cand']:>6}{v['battle']:>6}{v['dup_v2']:>7}{v['dup_new']:>7}{v['selected']:>5}  "
              + str({k: n for k, n in v.items() if k.startswith("not_battle") or k == "err"}))
    print("新選：", dict(Counter(c["dev"] for c in chosen)), " stage：", dict(Counter(c["stage"] for c in chosen)),
          " before/after/bond：", dict(Counter(c["kind"] for c in chosen)))
    print("新選 train/val：", dict(Counter(c["split"] for c in chosen)), " 房間數：", len({c["split_group"] for c in chosen}),
          " 保留房間有圖：", sorted({c["split_group"] for c in chosen if c["split_group"] in hold_groups}))
    print("新選 球貼上牆：", sum(1 for c in chosen if c.get("top_ball")), " 四顆沒找齊：", sum(1 for c in chosen if c.get("n_balls", 4) < 4),
          " 預掃：", dict(sum((Counter(c.get("prescore") or {}) for c in chosen), Counter())))
    print("v3 合計", len(final), "train/val：", dict(Counter(c["split"] for c in final)), " by dev：", dict(Counter(c["dev"] for c in final)))
    if args.dry_run:
        print("（dry-run：沒寫任何檔）")
        return
    os.makedirs(V3_DIR, exist_ok=True)
    if os.path.isdir(V3_POOL):
        shutil.rmtree(V3_POOL)
    os.makedirs(V3_POOL)
    for c in base:                                   # 舊圖：v2 pool 逐位元組複製（不重新裁切）
        shutil.copyfile(c["pool_src"], os.path.join(V3_POOL, c["stem"] + ".jpg"))
    with ProcessPoolExecutor(args.workers) as ex:
        list(ex.map(v3_save, chosen, chunksize=4))
    images = []
    keep_keys = ("stem", "src", "origin", "stratum", "source", "dev", "profile", "group", "split_group", "split", "src_size",
                 "rect", "out_size", "gold", "popup", "bars", "rare", "session", "linked_v1_group", "v1_category", "v2_origin",
                 "stage", "run", "kind", "n_balls", "top_ball", "prescore")
    for c in sorted(final, key=lambda c: c["stem"]):
        d = {k: c[k] for k in keep_keys if k in c and c[k] is not None}
        d["file"] = f"pool/{c['stem']}.jpg"
        if "rare" in d:
            d["rare"] = {k: round(float(v), 4) for k, v in d["rare"].items()}
        images.append(d)
    man = {"version": 3, "classes": CLASSES_V3, "crop_spec": crop_spec(), "seed": args.seed,
           "split_rule": "v2 的 729 張沿用 v2 manifest 的 train/val；新圖（聖誕活動四台連線、bond 保留場次）以連線房間為 split_group，"
                         "holdout_groups.json 的房間一律 val，其餘 train",
           "coop_gap_s": COOP_GAP_S, "quota_per_dev": args.quota_per_dev,
           "dedup": {"field_y": FIELD_Y, "thumb": THUMB, "mse_max": args.dedup_mse},
           "stats": {"per_dev": {k: dict(v) for k, v in sorted(stat.items())}, "by_dev": dict(Counter(c["dev"] for c in final)),
                     "split": dict(Counter(c["split"] for c in final)), "new_split": dict(Counter(c["split"] for c in chosen))},
           "images": images}
    atomic_write(V3_MANIFEST, man)
    atomic_write(V3_HOLDOUT, {"note": "2026-12-10「找不到自己的球」13 次失敗所在的房間（split_group）；之後拿來驗證引擎功能，"
                                      "這些房間的圖一律只能在 val，convert --version v3 會檢查",
                              "groups": hold_groups, "failures": hold,
                              "stems_in_dataset": {g: sorted(c["stem"] for c in chosen if c["split_group"] == g) for g in hold_groups}})
    print(f"輸出 {len(images)} 張 → {V3_POOL}／manifest：{V3_MANIFEST}／保留：{V3_HOLDOUT}")
    cp, sk = v3_curated_copy(chosen)
    print(f"curated_pool：複製 {cp}、已存在 {sk}")
    if args.pilot:
        v3_pick_pilot(args.pilot, images)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--target", type=int, default=560, help="總張數（450～600）")
    ap.add_argument("--min-common", type=int, default=150, help="罕見來源太多時，至少留給 lib_notrap／training 的名額")
    ap.add_argument("--seed", type=int, default=20261207)
    ap.add_argument("--with-extra", action="store_true", help="另外收 " + "、".join(EXTRA))
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--audit", type=int, default=0, help="各抽 N 張收／丟的圖做聯絡表（看過濾準不準）")
    ap.add_argument("--version", choices=["v1", "v2", "v3"], default="v1",
                    help="v2＝11 類跨機混合資料集；v3＝12 類（v2＋聖誕活動新圖＋ally，見檔頭說明）；預設 v1，行為不變")
    ap.add_argument("--dry-run", action="store_true", help="v2：只統計不寫檔")
    ap.add_argument("--pilot", type=int, default=0, help="v2：另寫先導子集 ml_work/dataset_v2/pilot.json（N 張；預設拆 N/3 main16pm、N/3 ipad、其餘疑似稀有類）")
    ap.add_argument("--dedup-mse", type=float, default=V2_DEDUP, help="v2：新圖去重的縮圖 MSE 門檻（越小留越多）")
    ap.add_argument("--quota-main16pm", type=int, default=V2_QUOTA["main16pm"], help="v2：main16pm 新增張數")
    ap.add_argument("--quota-ipad", type=int, default=V2_QUOTA["ipad"], help="v2：ipad 新增張數")
    ap.add_argument("--quota-supp", type=int, default=V2_QUOTA["supp"], help="v2：補挑稀有類張數")
    ap.add_argument("--quota-per-dev", type=int, default=V3_QUOTA_PER_DEV, help="v3：每台新增張數（含保留場次強制收的圖）")
    args = ap.parse_args()
    if args.version == "v3":
        build_v3(args)
        return
    if args.version == "v2":
        globals()["V2_DEDUP"] = args.dedup_mse
        build_v2(args)
        return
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
