"""
hud_v1 的最終標籤（2026-12-13）：manifest 一列 → (turn, ss)，None＝這個頭不算 loss（masked）。只讀圖、不碰手機、不呼叫任何 API。

規則（使用者確認過）：
- ss：有合併後的 gem_ss_ok（不是原始 gemini_ss）就用它；唯一例外：Gemini 的 ok1／ok2 和下面的硬證據
  （讀到紅圈數字、紅圈分數高、黃字、紅色小龍規則）相反時兩邊都不信（masked，見 gemini_conflict；協調者 12/13 同意）。
- turn（協調者 12/13 決定，見 turn_label）：weak 有把握（conf ≥ 0.8）就用 weak，Gemini 說不一樣就 masked；
  其餘只在 gem_turn_why 是 gem_thinking／other_conf_active_forced_idle／other_conf_active_agree／existing_agree 時用 gem_turn_ok，
  否則 masked。
- ss：none／ok1／ok2／armed。
  ok1＝白字 OK＋紅圈數字（SS 還能再升一段）；ok2＝黃字 OK，或白字 OK 但沒有紅圈（只有一段的 SS 已經滿了）；armed＝「GO!」。
  - 白字 OK、OCR 讀到紅圈數字（ok_digit）→ ok1。
  - 白字 OK、沒讀到數字（數字讀取常漏）：看裁切圖上 K 右上角的紅圈（badge_score，像素規則，結果快取在 BADGE_CACHE）：
      分數 ≥ OK1_MIN（0.45）→ ok1；
      OK2_MIN（-0.15）≤ 分數 < OK2_MAX（0.30）、OCR 正好讀到「OK」或「ON」（後面沒有紅圈被讀成的 ®？！E 等字）、不是染色卡，
      而且卡面下半紅色比例（low_red）≥ LOW_RED_MIN（0.20）→ ok2。2026-12-13 看圖：符合的 52 格裡 49 格是紅色小龍（一段 SS），
      另外 3 格是紅圈被「ﾘﾌ」特效蓋住的 ok1（卡面不紅），所以加 low_red 擋掉。目前資料裡白字無紅圈的 ok2 只有這隻小龍；
      其餘（0.30～0.45、染色、OCR 沒讀到 OK、被「ﾘﾌ」特效蓋住）→ None。
  - 黃字 OK → ok2；但讀到紅圈數字、或紅圈分數 ≥ YELLOW_BADGE_MAX（0.60；整張卡被染黃的白字 OK）→ None。
  - tinted／ambiguous（染色、顏色分不出）沒讀到數字 → None。
  - armed（OCR 讀到 GO）→ armed；unknown → None。

用法：
  .venv-ml/bin/python tools/vision/hud_labels.py cache     算（或補算）紅圈分數快取
  .venv-ml/bin/python tools/vision/hud_labels.py counts    印各來源／各桶的數量
  .venv-ml/bin/python tools/vision/hud_labels.py mosaic ok2_white   把某一桶的裁切拼成一張圖看
"""
import json
import os
import re
import sys
from collections import Counter
from typing import Any, Dict, List, Optional, Tuple

HERE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT = os.path.join(HERE, "ml_work", "hud")
MANIFEST = os.path.join(OUT, "manifest.jsonl")
BADGE_CACHE = os.path.join(OUT, "badge_cache.json")

TURNS = ("active", "thinking", "idle")
SSS = ("none", "ok1", "ok2", "armed")
OK1_MIN = 0.45
OK2_MAX = 0.30
OK2_MIN = -0.15           # 比這更低多半是整張卡被染色或紅圈被蓋住，不當 ok2
LOW_RED_MIN = 0.20        # ok2_white 要卡面下半夠紅（紅色小龍；被特效蓋住紅圈的一般卡 ≤ 0.08）
YELLOW_BADGE_MAX = 0.60

# ---------------- 人工確認過的固定測試圖（tools/fixtures 下的相對路徑）----------------
# SS：tools/test_ss_all.SS_TRUTH 的同一批圖（亮＝白字 OK＋紅圈數字＝ok1；黃字 OK＝ok2；沒亮＝none；GO!＝不准是 ok1／ok2）。
# 都在 manifest 的 test／val split（ss_1211 全部 test；coop 兩張 test；bond 130 val），模型沒訓練過。
FIXTURE_SS = {
    "ss_1211/iphone8_lit_ok10_0921.jpg": ("iphone8", ("ok1", "ok1", "none", "none")),      # OK10 OK10 4 11
    "ss_1211/iphone8_slot4_ok12_0920.jpg": ("iphone8", ("none", "none", "none", "ok1")),   # 6 6 8 OK12
    "ss_1211/iphone8_unlit_12_0919.jpg": ("iphone8", ("none", "none", "none", "none")),    # 12 12 12 12
    "ss_1211/iphone8_go_overlay_0921.jpg": ("iphone8", ("none", "none", "none", "go")),    # 1 1 5 GO!
    "ss_1211/iphone7_lit_ok4_0922.jpg": ("iphone7", ("ok1", "ok1", "none", "none")),       # OK4 OK4 2 9
    "ss_1211/iphone7_slot4_ok10_0921.jpg": ("iphone7", ("none", "none", "none", "ok1")),   # 4 4 6 OK10
    "ss_1211/iphone7_unlit_10_0919.jpg": ("iphone7", ("none", "none", "none", "none")),    # 10 10 10 10
    "ss_1211/ipad_lit_ok7_0922.jpg": ("ipad", ("ok1", "ok1", "none", "none")),             # OK7 OK7 3 10
    "ss_1211/ipad_slot4_ok11_0920.jpg": ("ipad", ("none", "none", "none", "ok1")),         # 5 5 7 OK11
    "ss_1211/ipad_unlit_11_0919.jpg": ("ipad", ("none", "none", "none", "none")),          # 11 11 11 11
}
FIXTURE_SS_EXTRA = {
    "coop/iphone8_battle_ss_badge.jpg": ("iphone8", ("ok1", "ok1", "none", "none")),       # OK12 OK8 4 1
    "coop/iphone8_battle_ss_ready.png": ("iphone8", ("ok2", "ok1", "ok1", "ok2")),         # 黃 OK、OK5、OK4、黃 OK
    "coop/ipad_battle_ss_ready.png": ("ipad", ("ok2", "ok1", "ok1", "ok2")),               # 黃 OK、OK5、OK4、黃 OK
    "bond/20261104-224806/ipad/130.png": ("ipad", ("ok1", "ok1", "ok1", "ok1")),           # OK4 OK8 OK6 OK8
}
# turn：tools/test_battle_rules.py 用的真實圖。浮起的那張：OCR 有「思考中」＝thinking，否則 active；其他張 idle。
# split：fruit_1211 全部 test；live1125 094055 val、102624 test、103923 train；demo 121814 train（train 的只算健全檢查）。
FIXTURE_TURN = {
    "turn/fruit_1211/ipad_ok_active_slot2.jpg": ("ipad", ("idle", "active", "idle", "idle")),
    "turn/fruit_1211/iphone7_ok_active_slot4.jpg": ("iphone7", ("idle", "idle", "idle", "active")),
    "turn/fruit_1211/iphone8_ok_active_slot2.jpg": ("iphone8", ("idle", "thinking", "idle", "idle")),
    "turn/fruit_1211/main16pm_ok_active_slot4.jpg": ("main16pm", ("idle", "idle", "idle", "thinking")),
    "turn/fruit_1211/ipad_ok_idle_slot4_turn2.jpg": ("ipad", ("idle", "thinking", "idle", "idle")),
    "turn/fruit_1211/iphone8_ok_idle_slot2_turn1.jpg": ("iphone8", ("active", "idle", "idle", "idle")),
    "turn/fruit_1211/main16pm_ok_idle_slot3_turn2.jpg": ("main16pm", ("idle", "active", "idle", "idle")),
    "training/live1125/iphone8_timeout_1124-094055.png": ("iphone8", ("active", "idle", "idle", "idle")),
    "training/live1125/iphone8_timeout_1125-102624.png": ("iphone8", ("active", "idle", "idle", "idle")),
    "training/live1125/iphone8_timeout_1125-103923.png": ("iphone8", ("idle", "idle", "idle", "active")),
    "training/demo/iphone8/121814.png": ("iphone8", ("idle", "idle", "idle", "idle")),
}


# ---------------- 紅圈分數（128x128 裁切上 K 右上角的紅色圓牌）----------------
# 位置（2026-12-13 用 550 張「白字 OK＋讀到數字」的平均紅色遮罩量）：原位圓心約 (65, 33)、浮起時往上約 9 px；
# 橢圓半徑 12x9（裁切不等比：x 0.877、y 0.719）。分數＝內圈（紅＋白字）比例 − 外圈紅色比例（只看右／上／下，左邊貼著 OK 的紅框）；
# 內圈紅色太少或中心沒有白字（數字）再扣 1。紅色小龍等紅色卡面：外圈也紅，分數低。
_B_CX = range(59, 72)
_B_CY = range(19, 38)
_B_RX, _B_RY = 12.0, 9.0
_masks: List[Tuple[Any, Any, Any]] = []


def _badge_masks() -> List[Tuple[Any, Any, Any]]:
    if not _masks:
        import numpy as np
        yy, xx = np.mgrid[0:128, 0:128]
        for cy in _B_CY:
            for cx in _B_CX:
                d = ((xx - cx) / _B_RX) ** 2 + ((yy - cy) / _B_RY) ** 2
                inner = d <= 1.0
                ring = (d > 1.6) & (d <= 3.2) & (xx >= cx - 4)
                core = ((xx - cx) / 7.0) ** 2 + ((yy - cy) / 6.0) ** 2 <= 1.0
                _masks.append((np.flatnonzero(inner), np.flatnonzero(ring), np.flatnonzero(core)))
    return _masks


def badge_score(img: Any) -> float:
    """128x128 RGB（PIL 或 uint8 陣列）→ 紅圈分數（約 -1～1，越高越像有紅圈數字）。"""
    import numpy as np
    a = np.asarray(img.convert("RGB") if hasattr(img, "convert") else img).astype(np.int16)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    red = ((r > 130) & (r - g > 80) & (r - b > 60)).astype(np.float32).ravel()
    wht = (a.min(-1) > 190).astype(np.float32).ravel()
    rw = np.minimum(red + wht, 1.0)
    best = -9.0
    for inner, ring, core in _badge_masks():
        rin = float(rw[inner].mean())
        s = min(rin, 1.0) - float(red[ring].mean())
        if float(wht[core].mean()) < 0.03 or float(red[inner].mean()) < 0.35:
            s -= 1.0
        best = max(best, s)
    return round(best, 4)


def low_red(img: Any) -> float:
    """128x128 裁切下半（y 50～110、x 20～110，卡面中下段）紅色像素比例。"""
    import numpy as np
    a = np.asarray(img.convert("RGB") if hasattr(img, "convert") else img).astype(np.int16)[50:110, 20:110]
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    return round(float(((r > 130) & (r - g > 80) & (r - b > 60)).mean()), 4)


def _score_path(crop: str) -> Tuple[str, List[float]]:
    from PIL import Image
    im = Image.open(os.path.join(HERE, crop))
    return crop, [badge_score(im), low_red(im)]


def needs_badge(row: Dict[str, Any]) -> bool:
    return row.get("ss") == "ok" and row.get("ok_digit") is None


_cache: Optional[Dict[str, List[float]]] = None


def load_cache() -> Dict[str, List[float]]:
    global _cache
    if _cache is None:
        try:
            with open(BADGE_CACHE, encoding="utf-8") as fh:
                _cache = json.load(fh)
        except Exception:
            _cache = {}
    return _cache


def build_cache(rows: List[Dict[str, Any]], workers: int = 8) -> Dict[str, List[float]]:
    from concurrent.futures import ProcessPoolExecutor
    c = load_cache()
    todo = sorted({r["crop"] for r in rows if needs_badge(r) and r["crop"] not in c})
    if todo:
        with ProcessPoolExecutor(workers) as ex:
            for crop, s in ex.map(_score_path, todo, chunksize=16):
                c[crop] = s
        tmp = BADGE_CACHE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(c, fh, ensure_ascii=False, sort_keys=True)
        os.replace(tmp, BADGE_CACHE)
    return c


# ---------------- OCR：紅圈被讀成 OK 後面的字 ----------------
def ocr_ok_kind(texts: Optional[List[str]]) -> str:
    """這一格 OCR 讀到的 OK："suffix"（OK／ON 後面還有字或符號，多半是紅圈）、"exact"（正好 OK／ON）、"none"（沒讀到 OK）。"""
    oks = [t for t in (texts or []) if re.match(r"^\W*O[KN]", str(t).upper())]
    if not oks:
        return "none"
    if any(len(re.sub(r"\W", "", t)) > 2 or re.search(r"[®？！?!]", t) for t in oks):
        return "suffix"
    return "exact"


# ---------------- 最終標籤 ----------------
def ss_bucket(row: Dict[str, Any], score: Optional[List[float]] = None) -> Tuple[Optional[str], str]:
    """(ss 標籤或 None, 桶名)；不看 gemini_*。score＝[紅圈分數, low_red]（None 就查快取）。"""
    ss = row.get("ss")
    if ss == "none":
        return "none", "none"
    if ss == "armed":
        return "armed", "armed"
    if ss != "ok":
        return None, "ss_unknown"
    v = str(row.get("ok_variant") or "").split("_")[0]
    digit = row.get("ok_digit") is not None
    if score is None and not digit:
        score = load_cache().get(row["crop"])
    bs, lr = (score[0], score[1]) if score else (None, None)
    if v == "yellow":
        if digit:
            return None, "yellow_digit"
        if bs is not None and bs >= YELLOW_BADGE_MAX:
            return None, "yellow_badge"
        return "ok2", "ok2_yellow"
    if digit:
        return "ok1", "ok1_digit"
    if v != "white":
        return None, f"{v or 'novariant'}_nodigit"
    if bs is None:
        return None, "white_noscore"
    if bs >= OK1_MIN:
        return "ok1", "ok1_badgepix"
    if OK2_MIN <= bs < OK2_MAX and lr >= LOW_RED_MIN and ocr_ok_kind(row.get("ocr_texts")) == "exact":
        return "ok2", "ok2_white"
    return None, "white_unsure"


# Gemini 說 ok1／ok2、但像素／OCR 有硬證據說是另一個（讀到紅圈數字、紅圈分數 ≥ OK1_MIN；黃字、紅色小龍規則）→ 兩邊衝突，masked。
# 2026-12-13 第一批 649 列 Gemini：ok1_badgepix 210/215、ok2_white 49/49、ok2_yellow 312/312 一致；衝突 5 列都是紅圈被「ﾘﾌ」特效
# 蓋住一半、Gemini 說 ok2 的卡（其中至少一張看得到紅圈數字），所以兩邊都不信。
_HARD = {"ok1": ("ok1_digit", "ok1_badgepix"), "ok2": ("ok2_white", "ok2_yellow")}


def _gem_ss(row: Dict[str, Any]) -> Optional[str]:
    """Gemini 的 ss：只用合併後的 gem_ss_ok（不用原始 gemini_ss）；沒有、unclear → None。"""
    g = row.get("gem_ss_ok")
    return g if g in SSS else None


def gemini_conflict(row: Dict[str, Any], score: Optional[List[float]] = None) -> bool:
    gs = _gem_ss(row)
    if gs not in ("ok1", "ok2"):
        return False
    other = "ok2" if gs == "ok1" else "ok1"
    return ss_bucket(row, score)[1] in _HARD[other]


# ---------------- turn（2026-12-13 協調者決定）----------------
# Gemini 會多標 active（57 張圖有 ≥2 張 active），所以不用原始 gemini_turn：
# 1. weak 有把握（turn 是 active／thinking／idle、turn_conf ≥ 0.8；證據是圓牌、果實欄、shots.jsonl 出手紀錄，或 OCR／樣板讀到「思考中」）
#    → 用 weak；但 Gemini（原始 gemini_turn；沒有就看 gem_turn_ok）說的不一樣 → masked（12/13 有 23 列，合併時標 existing_kept）。
# 2. 其他：gem_turn_why 在 GEM_TURN_OK_WHY 才用 gem_turn_ok；gem_active／gem_idle／gem_multi_active／existing_kept／unclear／沒有 Gemini → masked。
WEAK_CONF_MIN = 0.8
GEM_TURN_OK_WHY = ("gem_thinking", "other_conf_active_forced_idle", "other_conf_active_agree", "existing_agree")
VERIFIED_TURN_SRC = ("weak_conf", "gem:gem_thinking", "gem:other_conf_active_forced_idle")


def turn_label(row: Dict[str, Any]) -> Tuple[Optional[str], str]:
    """(turn 或 None, 來源)。"""
    w, conf = row.get("turn"), float(row.get("turn_conf") or 0.0)
    # 有沒有和 Gemini 衝突看原始 gemini_turn（合併時 existing_kept 會把 gem_turn_ok 改回 weak，看它就找不到衝突）
    gem = row.get("gemini_turn") if row.get("gemini_turn") in TURNS else row.get("gem_turn_ok")
    gem = gem if gem in TURNS else None
    why = row.get("gem_turn_why")
    if w in TURNS and conf >= WEAK_CONF_MIN:
        if gem is not None and gem != w:
            return None, "masked:weak_conf_vs_gemini"
        return w, "weak_conf"
    if why in GEM_TURN_OK_WHY and row.get("gem_turn_ok") in TURNS:
        return row["gem_turn_ok"], f"gem:{why}"
    if why:
        return None, f"masked:gem:{why}"
    return None, "masked:weak_unknown" if w not in TURNS else f"masked:weak_lowconf_{w}"


def final_labels(row: Dict[str, Any], score: Optional[List[float]] = None) -> Tuple[Optional[str], Optional[str]]:
    """manifest 一列 → (turn 或 None, ss 或 None)。None＝這個頭不算 loss。"""
    turn = turn_label(row)[0]
    gs = _gem_ss(row)
    if gs is not None:
        ss = None if gemini_conflict(row, score) else gs
    else:
        ss = ss_bucket(row, score)[0]
    return turn, ss


def label_source(row: Dict[str, Any]) -> Tuple[str, str]:
    if _gem_ss(row) is not None:
        ss = "gemini_conflict_masked" if gemini_conflict(row) else "gem_ss_ok"
    else:
        ss = ss_bucket(row)[1]
    return turn_label(row)[1], ss


def read_manifest(path: str = MANIFEST) -> List[Dict[str, Any]]:
    with open(path, encoding="utf-8") as fh:
        return [json.loads(l) for l in fh if l.strip()]


def counts(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    out: Dict[str, Any] = {"rows": len(rows), "turn": {}, "ss": {}, "combo": {}, "turn_src": {}, "ss_src": {}}
    for sp in ("train", "val", "test"):
        rs = [r for r in rows if r.get("split") == sp]
        labs = [final_labels(r) for r in rs]
        out["turn"][sp] = dict(Counter(str(t) for t, _ in labs))
        out["ss"][sp] = dict(Counter(str(s) for _, s in labs))
        out["combo"][sp] = dict(Counter(f"{t}+{s}" for t, s in labs))
    src = [label_source(r) for r in rows]
    out["turn_src"] = dict(Counter(t for t, _ in src))
    out["ss_src"] = dict(Counter(s for _, s in src))
    return out


def mosaic(rows: List[Dict[str, Any]], bucket: str, path: str, n: int = 120) -> int:
    from PIL import Image, ImageDraw
    sel = [r for r in rows if ss_bucket(r)[1] == bucket][:n]
    if not sel:
        return 0
    W = 12
    im = Image.new("RGB", (W * 96, ((len(sel) + W - 1) // W) * 108), "white")
    d = ImageDraw.Draw(im)
    for i, r in enumerate(sel):
        x, y = (i % W) * 96, (i // W) * 108
        im.paste(Image.open(os.path.join(HERE, r["crop"])).resize((96, 96)), (x, y))
        sc = load_cache().get(r["crop"]) or [0, 0]
        d.text((x + 2, y + 96), f"{sc[0]:.2f}/{sc[1]:.2f} {r['split'][:2]}", fill="black")
    im.save(path)
    return len(sel)


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "counts"
    rows = read_manifest()
    if cmd == "cache":
        c = build_cache(rows)
        print(f"紅圈分數快取 {len(c)} 筆 → {BADGE_CACHE}")
    if cmd in ("cache", "counts"):
        print(json.dumps(counts(rows), ensure_ascii=False, indent=1))
    elif cmd == "mosaic":
        b = sys.argv[2]
        p = sys.argv[3] if len(sys.argv) > 3 else os.path.join(HERE, "ml_work", f"hud_bucket_{b}.jpg")
        print(mosaic(rows, b, p, int(sys.argv[4]) if len(sys.argv) > 4 else 120), "→", p)


if __name__ == "__main__":
    main()
