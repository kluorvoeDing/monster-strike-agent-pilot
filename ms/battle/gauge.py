"""
聚能（Gauge Shot）：每台的總按壓時間、每一發放手後的成功驗證、自動校正（2026-12-11；結論見 docs/GAUGE_TIMING_GUIDE.md）。

只給要聚能的流程用：連線 farm_coop、單人活動／書庫 farm_event（loop.play_stage 的 mem_acc["gauge"]＝True）。
刷羈絆、訓練冒險不經過這裡，拉弓照舊。

- pull(dev, fallback_ms)：這台要傳給 dev.drag 的 ms 和估計的實際總按壓（devices.GAUGE、Device.gauge_pull）。
  沒有 gauge_pull 的物件（測試用的假裝置）照舊用 fallback_ms。
- snap() → finish()：放手後只截一張（越獄機 ~/bin/grab 一張、主手機／iPad phone_screenshot 一次；不重試、不蓋 last_png），
  Mac 上判讀。結果 ok／miss／unknown／na 寫進這一發的紀錄（shot_log.Recorder.gauge）和日誌。
  主要看畫面最上方的聚能條像素（bar_state，2026-12-11 起）；FANTASTIC 的 OCR 是第二訊號（像素看不清才靠它）：
  - 聚能條滿格 → ok。條空或停在半路 → miss（仍要：不是同一回合重拉、沒點 SS、畫面讀得到 HP／BATTLE、截圖時間在 win 內）；
    看得到條就證明這一顆有聚能能力，不再要求「這一顆這一場成功過」。
  - 沒有聚能條（最上方是 BOSS 血條或什麼都沒有）→ na：這一顆沒有聚能能力，不需要聚能；不算失敗、不拿去校正。
    （畫面健康、時間在 win 內、這一顆這一場沒成功過才算 na，否則 unknown；OCR 讀到 FANTASTIC 時照樣 ok。）
  - 像素看不清（特效蓋住等）→ 照舊用 OCR：miss 要全部成立才算：拉弓確定有送出、不是同一回合重拉、沒點 SS、
    畫面讀得到 HP／BATTLE（不是過場）、截圖時間落在 FANTASTIC 一定還在的那段（devices.GAUGE[...]["win"]）、
    這一顆這一場成功過（沒有聚能能力的角色永遠看不到）。
  其他情況一律 unknown，不當證據。截圖、辨識失敗也是 unknown，只寫日誌，不影響戰鬥。
  每一發另存一張 JPEG（q85）到 SHOT_DIR/<裝置>/gauge/，每台只留最新 KEEP_JPG 張（Mac 上做，不多截手機）。
- Tuner：每台依每一發的 ok／miss 微調總按壓（上下限 devices.GAUGE_LIMITS；越獄機一步 16 ms、其他 10 ms）。
  預設只寫建議到日誌（GAUGE[...]["auto"]＝False）；unknown 不算。
"""
import json
import os
import re
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from ms.core import devices as D

# 正規化後（見 _norm）：FANTASTIC！、#FANTASTICH、FANTASTICIE、FANTASTTIC、FANTASTlC；
# 2026-12-11 主手機實際讀成 FEANTTASTICO（畫面明明是 FANTASTIC）→ 另收含 TASTI 的（其他評價字和戰鬥畫面上的字都沒有這串；
# 不收 FANTAS，免得 FANTASY 合作關卡的字被當成 FANTASTIC）
FANTASTIC_RE = re.compile(r"FAN?T+A?S?T+I?C|T+ASTI")
GRADE_RE = re.compile(r"GOOD|GREAT|GREGT|EXCELLENT|PERFE[CG]T|AMAZING|NICE")   # 其他評價字（PERFEGT 是實際讀到的）：記下來，不算成功
HEALTHY = ("HP", "BATTLE")                                  # 這張是戰鬥畫面（不是過場、SS 動畫全蓋住）
ZOOM_BAND = (0.50, 0.82)                                    # 沒讀到時，這段放大 2 倍再讀一次（只花 Mac 的時間）
STEP_MS = {"iphone8": D.JB_STEP_MS, "iphone7": D.JB_STEP_MS,   # 校正一步多少：越獄機 16（touch swipe 一格），其他 10
           # XS：一格 touch swipe＝16＋step_extra_ms 2.65 ≈ 18.65 的目標 ms，用 19 一步才會真的換一格：
           # 485 → 466／504 各自傳 400／432（devices.GAUGE["iphonexs"]），從 485 出發只走得到 466／485／504，都在 2026-12-16 實測滿格的 400～432
           "iphonexs": 19}
STEP_DEFAULT = 10
TUNE_FILE = "gauge_tune_{}.json"                            # 每台一個（只有拿著這台裝置鎖的行程會寫），放在 shot_log.DIR（測試會改到暫存資料夾）
TUNE_N = 3                                                  # 同一個值最近 3 發有 2 發失敗就換
_lock = threading.Lock()


def _norm(text: str) -> str:
    t = re.sub(r"[^A-Z0-9|!]", "", (text or "").upper())
    return t.translate(str.maketrans({"L": "I", "1": "I", "|": "I", "!": "I", "4": "A", "7": "T", "0": "O"}))


def is_fantastic(text: str) -> bool:
    return bool(FANTASTIC_RE.search(_norm(text)))


def read(items: List[Dict[str, Any]]) -> Dict[str, Any]:
    """一張畫面（遊戲座標的 OCR）→ {fantastic, words（評價字和位置）, healthy}。"""
    words, fan = [], False
    for i in items:
        t = str(i.get("text") or "")
        if is_fantastic(t):
            fan = True
            words.append([t, round(float(i.get("x", 0)), 3), round(float(i.get("y", 0)), 3)])
        elif GRADE_RE.search(re.sub(r"[^A-Z]", "", t.upper())):
            words.append([t, round(float(i.get("x", 0)), 3), round(float(i.get("y", 0)), 3)])
    healthy = any(re.sub(r"\s", "", str(i.get("text") or "")).upper() in HEALTHY for i in items)
    return {"fantastic": fan, "words": words, "healthy": healthy}


# ---------------------------------------------------------------- 聚能條像素（主要訊號）
# 有聚能能力的角色拉弓時，畫面最上方（BOSS 血條的位置，蓋在它上面）出現聚能條：上緣金色細邊、下緣橘色細邊、
# 軌道從左往右填（藍→綠→橘→紅）、右端一顆寶石。放手後條停住：滿格＝成功、空（或停在半路）＝失敗。
# 沒有聚能能力的角色放手後最上方是 BOSS／ENEMY 紫色血條或什麼都沒有。
# 位置都是 iPhone 7／8（寬 750、高 1334）的 u，別台用 view.y_shift 上下平移（同 boss_hp；圖照 PROFILES rect 裁切、縮成寬 750）。
# 量測（2026-12-11 實戰放手後的 gauge.png 17 張，fixtures 在 tools/fixtures/gauge/，數字見那裡的 README）：
#   主手機 5 張成功：金邊 1.00、橘邊 1.00、軌道 0 欄暗、寶石粉紅（中位數約 251,48,171）
#   iPhone 7 5 張失敗：金邊 1.00、橘邊 1.00、軌道全暗（只有最左邊 x<45 一點藍，不在 BAR_X 內）、寶石紅（約 237,37,34）
#   iPhone 8 3 張、iPad 4 張（角色沒有聚能能力）：橘邊 0.00～0.002、寶石位置是紫色血條或背景
# 另外整批跑過 .debug_captures/shots 1,400 多張：寶石不能當成敗——滿格配紅寶石的成功畫面存在
# （tools/fixtures/bond/20261104-224806/iphone8/095 有 FANTASTIC、條滿、寶石紅；iPad 20261210-023010_001_after 同），
# 寶石大概在放手後才慢慢變粉紅。所以由軌道決定；寶石只用來擋矛盾（條空／半路卻是粉紅寶石 → 看不清）。
BAR_X = (60, 600)              # 軌道取的欄（u）：左端那一點藍、右端分隔線和寶石都不取
BAR_Y = (100, 110)             # 軌道取的列（u；iPhone 7／8 軌道 96～116、主手機 98～112）
GOLD_Y = (86, 96)              # 上緣金色細邊（約 255,219,111；JPEG 後淡成約 255,253,205）所在範圍，取最像的一列；BOSS 黃血條 B<90 不算
ORANGE_Y = (114, 124)          # 下緣橘色細邊（約 255,108,0）所在範圍，取最像的一列；BOSS 血條這一帶是黃／紫，不是橘
GEM_X, GEM_Y = (668, 692), (98, 114)
RAIL_ON = 0.6                  # 金邊、橘邊都有這麼多欄對得上才算「有聚能條」
RAIL_OFF = 0.2                 # 橘邊低於這個、寶石位置又不是紅／粉紅 → 沒有聚能條
FIT_MIN = 0.95                 # 軌道每欄要符合「左邊亮、右邊暗」（從左往右填）的比例；不到就是被擋住
FULL_MIN, EMPTY_MAX = 0.95, 0.05   # 填的比例：≥0.95 滿格、≤0.05 空，中間是停在半路
GEM_ON = 0.3                   # 寶石框內粉紅／紅像素的比例
DARK_MAX, LIT_MIN, LIT_SAT = 45, 100, 70   # 暗：最大通道 <45；亮：最大通道 ≥100 且（最大−最小）≥70


def bar_state(png: Any, rect: Tuple[float, float, float, float]) -> Dict[str, Any]:
    """放手後那一張的聚能條 → {"state": "full"|"empty"|"partial"|"none"|"unclear", "why", 量到的數字}。
    full＝滿格（成功）；empty／partial＝空／停在半路（失敗）；none＝畫面上沒有聚能條（這一顆沒有聚能能力）；
    unclear＝看不清（特效蓋住、圖讀不到、認不得圖高）。png：截圖檔名或 view.load 的陣列。不丟例外。"""
    try:
        import numpy as np
        from ms.battle import view as V
        a = png if hasattr(png, "shape") else V.load(os.fspath(png), rect)
        a = np.asarray(a, dtype=np.int32)
        h, w = int(a.shape[0]), int(a.shape[1])
        sh = V.y_shift(h)
        if w != V.W0 or sh is None:
            return {"state": "unclear", "why": f"認不得圖的大小 {w}x{h}"}
        band = lambda y, x: a[int(round(y[0] + sh)): int(round(y[1] + sh)) + 1, x[0]: x[1] + 1]
        gy = band(GOLD_Y, BAR_X)
        r, g, b = gy[..., 0], gy[..., 1], gy[..., 2]
        gold = float(((r >= 190) & (g >= 140) & (b >= 95) & (b <= 215) & (r - b >= 40) & (r - g <= 80)).mean(axis=1).max())
        oy = band(ORANGE_Y, BAR_X)
        r, g, b = oy[..., 0], oy[..., 1], oy[..., 2]
        orange = float(((r >= 170) & (g >= 70) & (g <= 140) & (b <= 80) & (r - g >= 80)).mean(axis=1).max())
        gm = band(GEM_Y, GEM_X)
        r, g, b = gm[..., 0], gm[..., 1], gm[..., 2]
        pink = float(((r >= 200) & (b >= 100) & (g <= 110) & (b - g >= 60)).mean())
        red = float(((r >= 150) & (g <= 80) & (b <= 80)).mean())
        gem = "pink" if pink >= GEM_ON and red < 0.1 else ("red" if red >= GEM_ON and pink < 0.1 else "other")
        out: Dict[str, Any] = {"gold": round(gold, 3), "orange": round(orange, 3), "gem": gem, "pink": round(pink, 3),
                               "red": round(red, 3), "gem_rgb": [int(v) for v in np.median(gm.reshape(-1, 3), axis=0)]}
        if gold >= RAIL_ON and orange >= RAIL_ON:
            tr = band(BAR_Y, BAR_X)
            hi, lo = np.median(tr.max(-1), axis=0), np.median(tr.min(-1), axis=0)     # 每欄的中位數
            dark, lit = hi < DARK_MAX, (hi >= LIT_MIN) & (hi - lo >= LIT_SAT)
            n = len(hi)
            # 最好的分界 k：左邊 k 欄亮、右邊暗（從左往右填）；符合的比例就是 fit
            score = np.concatenate([[0], np.cumsum(lit)]) + np.concatenate([np.cumsum(dark[::-1])[::-1], [0]])
            k = int(np.argmax(score))
            fit, fill = float(score[k]) / n, k / n
            out.update(fill=round(fill, 3), fit=round(fit, 3))
            if fit < FIT_MIN:
                return dict(out, state="unclear", why=f"有聚能條，但軌道不像從左往右填（{fit:.0%}）：被擋住或特效")
            if fill >= FULL_MIN:
                return dict(out, state="full", why="聚能條滿格")
            if gem == "pink":
                return dict(out, state="unclear", why=f"聚能條 {fill:.0%} 卻是粉紅寶石（矛盾）")
            if fill <= EMPTY_MAX:
                return dict(out, state="empty", why="聚能條是空的")
            return dict(out, state="partial", why=f"聚能條停在 {fill:.0%}")
        if orange < RAIL_OFF and gem == "other":
            return dict(out, state="none", why="沒有聚能條")
        return dict(out, state="unclear", why=f"聚能條外框不完整（金 {gold:.0%}、橘 {orange:.0%}）")
    except Exception as e:
        return {"state": "unclear", "why": f"讀不到圖：{type(e).__name__}: {str(e)[:80]}"}


def _fresh(sh: Dict[str, Any]) -> bool:
    """截圖檔是這一次拍的（修改時間在 t0～t1 附近）：舊檔（這次沒寫成、測試用的假截圖）不拿來看像素、不另存。"""
    try:
        m = os.path.getmtime(sh["png"])
        return sh["t0"] - 2 <= m <= sh["t1"] + 2
    except (OSError, KeyError, TypeError):
        return False


KEEP_JPG = 200                 # 每台留最新幾張每一發的驗證圖


def _keep_jpg(dev_name: str, sh: Dict[str, Any], slot: Any, state: str) -> str:
    """這一發的驗證圖另存 JPEG（q85）到 SHOT_DIR/<裝置>/gauge/<拍攝時間>_<格>_<結果>.jpg，每台只留最新 KEEP_JPG 張。
    只在 Mac 上轉檔（不多截手機）；任何錯誤都不丟出去，回 ""。"""
    try:
        from PIL import Image
        d = os.path.join(D.SHOT_DIR, dev_name, "gauge")
        os.makedirs(d, exist_ok=True)
        t = float(sh.get("t1") or time.time())
        tag = re.sub(r"[^0-9A-Za-z]", "", str(slot)) or "x"
        dst = os.path.join(d, f"{time.strftime('%Y%m%d-%H%M%S', time.localtime(t))}-{int(t * 1000) % 1000:03d}_{tag}_{state}.jpg")
        with Image.open(sh["png"]) as im:
            im.convert("RGB").save(dst, "JPEG", quality=85)
        old = sorted(f for f in os.listdir(d) if f.endswith(".jpg"))
        for f in old[:-KEEP_JPG]:
            try:
                os.remove(os.path.join(d, f))
            except OSError:
                pass
        return dst
    except Exception:
        return ""


# ---------------------------------------------------------------- 總按壓

def target_ms(dev: Any) -> int:
    """這台的聚能總按壓目標：devices.GAUGE；auto 開著才用校正過的值。都夾在 GAUGE_LIMITS 內。"""
    g = D.GAUGE.get(getattr(dev, "name", ""), {})
    ms = int(g.get("ms") or D.GAUGE_MS)
    if g.get("auto"):
        ms = Tuner.current(dev.name, ms)
    lo, hi = D.GAUGE_LIMITS
    return min(hi, max(lo, ms))


def pull(dev: Any, fallback_ms: int) -> Tuple[int, int, Optional[int]]:
    """(要傳給 dev.drag 的 ms, 估計的實際總按壓 ms, 目標 ms)。裝置不支援（假裝置）就 (fallback, fallback, None)。"""
    fn = getattr(dev, "gauge_pull", None)
    if fn is None:
        return int(fallback_ms), int(fallback_ms), None
    t = target_ms(dev)
    arg, est = fn(t)
    return int(arg), int(est), t


# ---------------------------------------------------------------- 每一發的驗證

def snap(dev: Any, t_end: float, *, sent: bool = True, again: bool = False, ss: bool = False,
         busy: str = "") -> Dict[str, Any]:
    """放手後截那一張（只有這一步碰手機）。t_end：拉弓指令回來的時間。回傳給 finish() 的資料；任何錯誤都不丟出去。
    busy：這台正在做別的會搶畫面的事（例如背景錄影）就不拍，記 unknown。"""
    p: Dict[str, Any] = {"dev": dev, "t_end": t_end, "again": again, "ss": ss, "why": ""}
    if not sent:
        p["why"] = "拉弓沒送出"
        return p
    if busy:
        p["why"] = busy
        return p
    fn = getattr(dev, "gauge_snap", None)
    if fn is None:
        p["why"] = "這台不能截驗證圖"
        return p
    g = D.GAUGE.get(dev.name, {})
    try:
        wait = float(g.get("wait") or 0.0) - (time.time() - t_end)
        if wait > 0:
            time.sleep(wait)
        png = os.path.join(D.SHOT_DIR, dev.name, "gauge.png")
        p["shot"] = fn(png)
    except Exception as e:
        p["why"] = f"截圖失敗：{type(e).__name__}: {str(e)[:120]}"
    return p


def _timing(p: Dict[str, Any]) -> Tuple[Any, bool]:
    """(記錄用的截圖時間（拉弓指令回來後幾秒；只知道範圍時是 [開始, 回來]）, 有沒有落在 win 內)。"""
    sh, t_end = p["shot"], p["t_end"]
    lo, hi = D.GAUGE.get(p["dev"].name, {}).get("win", (0.1, 0.4))
    cap = sh.get("cap")
    if cap is not None and sh["t0"] - 0.3 <= cap <= sh["t1"] + 0.1:      # 手機和 Mac 的時鐘差太多就不信手機的時間
        dt = round(cap - t_end, 3)
        return dt, lo <= dt <= hi
    a, b = round(sh["t0"] - t_end, 3), round(sh["t1"] - t_end, 3)
    return [a, b], lo <= a and b <= hi


def _decide(p: Dict[str, Any], bar: Dict[str, Any], r: Dict[str, Any], in_win: bool, dt: Any,
            ok_slots: Any, slot: Any, bar_slots: Any = ()) -> Dict[str, Any]:
    """像素（bar_state）優先、OCR（read）其次 → {gauge, gauge_why[, gauge_absent]}。
    bar_slots：這一場畫面上出現過聚能條（滿／空／半路）的格＝確定有聚能能力，之後沒看到條也不算 na。"""
    dev, st, fan = p["dev"], bar.get("state"), r["fantastic"]
    win = D.GAUGE.get(dev.name, {}).get("win")
    ocr = "OCR 也讀到 FANTASTIC" if fan else "OCR 沒讀到 FANTASTIC"
    frame = st in ("full", "empty", "partial")       # bar_state 只有金邊、橘邊都 ≥ RAIL_ON 時才會給這三種

    def guard(again: bool = True) -> str:
        if again and p["again"]:
            return "同一回合重拉（不確定哪一次射出去）"
        if p["ss"]:
            return "這一發點了 SS（動畫可能蓋住）"
        if not (r["healthy"] or frame):
            # 看得到完整的聚能條（金邊、橘邊都 ≥ RAIL_ON；full／empty／partial 一定是）就是戰鬥畫面，OCR 讀不到 HP／BATTLE 也算
            return "這張讀不到 HP／BATTLE（過場或被特效蓋住）"
        if not in_win:
            return f"截圖時間 {dt} 秒不在一定看得到的範圍 {win}"
        return ""

    if st == "full":
        return {"gauge": "ok", "gauge_why": f"{bar['why']}（{ocr}）"}
    if st in ("empty", "partial"):
        g = guard()
        if g:
            return {"gauge": "unknown", "gauge_why": f"{bar['why']}，但{g}"}
        return {"gauge": "miss", "gauge_why": bar["why"] + ("（OCR 讀到 FANTASTIC，以聚能條為準）" if fan else "")}
    if st == "none":
        if fan:
            return {"gauge": "ok", "gauge_why": "OCR 讀到 FANTASTIC（畫面上沒認出聚能條）"}
        g = guard(again=False)                  # 重拉不影響「這一顆有沒有聚能能力」，其他守門照舊
        if g:
            return {"gauge": "unknown", "gauge_why": f"沒看到聚能條，但{g}"}
        if slot in ok_slots or slot in bar_slots:
            return {"gauge": "unknown", "gauge_why": "沒看到聚能條，但這一顆這一場出現過聚能條（有聚能能力；可能被擋住或條已經消失）"}
        return {"gauge": "na", "gauge_why": "沒有聚能條：這一顆沒有聚能能力，不需要聚能"}
    # 像素看不清：照舊用 OCR
    pre = f"聚能條看不清（{bar.get('why') or '?'}），改看 OCR："
    if fan:
        return {"gauge": "ok", "gauge_why": pre + "FANTASTIC"}
    g = guard()
    if g:
        return {"gauge": "unknown", "gauge_why": pre + g}
    if bar.get("fill") is not None and bar["fill"] >= FULL_MIN:
        return {"gauge": "unknown", "gauge_why": pre + "沒看到 FANTASTIC，但聚能條看起來是滿的，不算失敗"}
    if slot not in ok_slots:
        return {"gauge": "unknown", "gauge_absent": True,
                "gauge_why": pre + "沒看到 FANTASTIC，但這一顆這一場還沒成功過（可能沒有聚能能力），不算失敗"}
    return {"gauge": "miss", "gauge_why": pre + "沒看到 FANTASTIC"}


def _bar_text(bar: Dict[str, Any]) -> str:
    """日誌用的像素摘要。"""
    if not bar:
        return ""
    st = {"full": "滿", "empty": "空", "none": "沒有", "unclear": "看不清"}.get(bar.get("state"), "")
    if bar.get("state") == "partial":
        st = f"停在 {bar.get('fill', 0):.0%}"
    gem = {"pink": "粉紅", "red": "紅"}.get(bar.get("gem"), "其他")
    return f"；聚能條 {st}" + (f"、寶石{gem} {tuple(bar['gem_rgb'])}" if bar.get("gem_rgb") else "")


def finish(p: Dict[str, Any], rec: Any, slot: Any, log: Any) -> Dict[str, Any]:
    """看那一張（聚能條像素＋OCR）、判斷、寫進紀錄和日誌、另存 JPEG。
    回傳結果（gauge：ok／miss／unknown／na；na＝沒有聚能條，這一顆不需要聚能，不算失敗也不校正）。不丟例外。"""
    dev = p["dev"]
    res: Dict[str, Any] = {"gauge": "unknown", "gauge_why": p.get("why") or ""}
    bar: Dict[str, Any] = {}
    try:
        if "shot" in p:
            sh = p["shot"]
            fresh = _fresh(sh)
            bar = bar_state(sh["png"], dev.rect) if fresh else {"state": "unclear", "why": "截圖檔不是這一次拍的"}
            items = dev.to_game(D.vision_ocr(sh["png"]))
            r = read(items)
            if not r["fantastic"] and r["healthy"] and bar["state"] not in ("full", "empty", "partial"):
                r2 = read(D.zoom_items(sh["png"], dev.rect, *ZOOM_BAND))
                r["fantastic"], r["words"] = r2["fantastic"], r["words"] + r2["words"]
            dt, in_win = _timing(p)
            res.update(gauge_dt=dt, gauge_words=r["words"], gauge_ocr=bool(r["fantastic"]),
                       gauge_bar={k: v for k, v in bar.items() if k != "why"})
            bar_slots = getattr(rec, "gauge_bar_slots", None)
            if bar_slots is None:
                bar_slots = set()
                try:
                    rec.gauge_bar_slots = bar_slots       # 掛在這一場的紀錄器上（shot_log 不用改；一場一個）
                except Exception:
                    pass
            res.update(_decide(p, bar, r, in_win, dt, getattr(rec, "gauge_ok_slots", set()), slot, bar_slots))
            if bar["state"] in ("full", "empty", "partial"):
                bar_slots.add(slot)
            if fresh:
                jpg = _keep_jpg(dev.name, sh, slot, res["gauge"])
                if jpg:
                    res["gauge_jpg"] = jpg
    except Exception as e:
        res["gauge"], res["gauge_why"] = "unknown", f"辨識失敗：{type(e).__name__}: {str(e)[:120]}"
        res.pop("gauge_absent", None)
    fn = getattr(rec, "gauge", None)
    if fn:
        fn(slot, res)
    word = {"ok": "成功", "miss": "失敗", "unknown": "看不到", "na": "不需要聚能"}.get(res["gauge"], res["gauge"])
    dt = res.get("gauge_dt")
    when = "" if dt is None else (f"，放手後約 {dt} 秒的畫面" if not isinstance(dt, list) else f"，截圖在指令回來後 {dt[0]}～{dt[1]} 秒")
    other = [w[0] for w in res.get("gauge_words") or [] if not is_fantastic(w[0])]
    try:
        log(f"[{dev.name}] 聚能：{word}（{res['gauge_why']}{when}{_bar_text(bar) if 'shot' in p else ''}"
            + (f"；其他評價字：{'、'.join(other)}" if other else "") + "）")
    except Exception:
        pass
    return res


def check(dev: Any, rec: Any, slot: Any, t_end: float, log: Any, **kw: Any) -> Dict[str, Any]:
    """snap＋finish（單人用；連線為了不延後連拍，兩步分開呼叫）。"""
    return finish(snap(dev, t_end, **kw), rec, slot, log)


# ---------------------------------------------------------------- 自動校正

class Tuner:
    """每台一份：{"cur": 目前目標, "stats": {"485": [成功, 次數]}, "recent": [[目標, 1/0], ...]}，存在 shot_log.DIR/gauge_tune_<裝置>.json
    （連線和單人可以同時跑在不同裝置上；一台一個檔，不會互相蓋掉）。
    規則（feed）：同一個目標最近 TUNE_N 發（只算 ok／miss）有 2 發以上失敗 → 往旁邊一步（±step，夾在上下限內）；
    兩邊選成功率（(成功+1)/(次數+2)，沒試過算 0.5）高的，一樣就選離預設 485 近的，再一樣往上（以前的問題是太短）。
    另一個試過 ≥4 次的值比目前好 0.2 以上（目前也 ≥4 次）→ 回到那個值。"""

    @staticmethod
    def _path(dev_name: str) -> str:
        from ms.battle import shot_log
        return os.path.join(shot_log.DIR, TUNE_FILE.format(dev_name))

    @classmethod
    def _load(cls, dev_name: str) -> Dict[str, Any]:
        try:
            with open(cls._path(dev_name), encoding="utf-8") as f:
                d = json.load(f)
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    @classmethod
    def current(cls, dev_name: str, default: int) -> int:
        with _lock:
            st = cls._load(dev_name)
        try:
            return int(st.get("cur") or default)
        except (TypeError, ValueError):
            return default

    @staticmethod
    def decide(st: Dict[str, Any], used: int, step: int, base: int = D.GAUGE_MS,
               limits: Tuple[int, int] = D.GAUGE_LIMITS) -> int:
        """純判斷（不讀寫檔）：用過 used 之後的下一個目標。"""
        stats = st.get("stats") or {}
        score = lambda v: (stats.get(str(v), [0, 0])[0] + 1) / (stats.get(str(v), [0, 0])[1] + 2)
        n = lambda v: stats.get(str(v), [0, 0])[1]
        last = [ok for v, ok in (st.get("recent") or []) if v == used][-TUNE_N:]
        lo, hi = limits
        if len(last) >= TUNE_N and last.count(0) >= 2:
            cands = [v for v in (used - step, used + step) if lo <= v <= hi]
            if cands:
                return max(cands, key=lambda v: (round(score(v), 6), -abs(v - base), v))
        if n(used) >= 4:
            better = [v for v in stats if n(int(v)) >= 4 and score(int(v)) > score(used) + 0.2 and lo <= int(v) <= hi]
            if better:
                return int(max(better, key=lambda v: score(int(v))))
        return used

    @classmethod
    def feed(cls, dev_name: str, used: int, ok: bool, log: Any = None) -> int:
        """記一發（只給 ok／miss），回傳下一個目標（auto 關著時只是建議）。"""
        step = STEP_MS.get(dev_name, STEP_DEFAULT)
        with _lock:
            st = cls._load(dev_name)
            s = st.setdefault("stats", {}).setdefault(str(used), [0, 0])
            s[0] += int(bool(ok))
            s[1] += 1
            st["recent"] = (st.get("recent") or [])[-39:] + [[used, int(bool(ok))]]
            nxt = cls.decide(st, used, step)
            auto = bool(D.GAUGE.get(dev_name, {}).get("auto"))
            changed = nxt != used and nxt != st.get("said")
            if auto:
                st["cur"] = nxt
            st["said"] = nxt if nxt != used else st.get("said")
            path = cls._path(dev_name)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path + ".tmp", "w", encoding="utf-8") as f:
                json.dump(st, f, ensure_ascii=False)
            os.replace(path + ".tmp", path)
        if changed and log:
            try:
                ok_n, all_n = s
                log(f"[{dev_name}] 聚能校正：{used} ms 成功 {ok_n}/{all_n}，" +
                    (f"改成 {nxt} ms" if auto else f"建議改成 {nxt} ms（自動校正沒開，未套用）"))
            except Exception:
                pass
        return nxt
