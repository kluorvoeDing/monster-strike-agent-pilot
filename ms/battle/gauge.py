"""
聚能（Gauge Shot）：每台的總按壓時間、每一發放手後的成功驗證、自動校正（2026-12-11；結論見 docs/GAUGE_TIMING_GUIDE.md）。

只給要聚能的流程用：連線 farm_coop、單人活動／書庫 farm_event（loop.play_stage 的 mem_acc["gauge"]＝True）。
刷羈絆、訓練冒險不經過這裡，拉弓照舊。

- pull(dev, fallback_ms)：這台要傳給 dev.drag 的 ms 和估計的實際總按壓（devices.GAUGE、Device.gauge_pull）。
  沒有 gauge_pull 的物件（測試用的假裝置）照舊用 fallback_ms。
- snap() → finish()：放手後只截一張（越獄機 ~/bin/grab 一張、主手機／iPad phone_screenshot 一次；不重試、不蓋 last_png），
  Mac 上 OCR 找 FANTASTIC。結果 ok／miss／unknown 寫進這一發的紀錄（shot_log.Recorder.gauge）和日誌。
  miss 要全部成立才算：拉弓確定有送出、不是同一回合重拉、沒點 SS、畫面讀得到 HP／BATTLE（不是過場）、
  截圖時間落在 FANTASTIC 一定還在的那段（devices.GAUGE[...]["win"]）、這一顆這一場成功過（沒有聚能能力的角色永遠看不到）。
  其他情況一律 unknown，不當證據。截圖、辨識失敗也是 unknown，只寫日誌，不影響戰鬥。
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

FANTASTIC_RE = re.compile(r"FAN?T+A?S?T+I?C")          # 正規化後（見 _norm）：FANTASTIC！、#FANTASTICH、FANTASTICIE、FANTASTTIC、FANTASTlC
GRADE_RE = re.compile(r"GOOD|GREAT|GREGT|EXCELLENT|PERFE[CG]T|AMAZING|NICE")   # 其他評價字（PERFEGT 是實際讀到的）：記下來，不算成功
HEALTHY = ("HP", "BATTLE")                                  # 這張是戰鬥畫面（不是過場、SS 動畫全蓋住）
ZOOM_BAND = (0.50, 0.82)                                    # 沒讀到時，這段放大 2 倍再讀一次（只花 Mac 的時間）
STEP_MS = {"iphone8": D.JB_STEP_MS, "iphone7": D.JB_STEP_MS}  # 校正一步多少：越獄機 16（touch swipe 一格），其他 10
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


def finish(p: Dict[str, Any], rec: Any, slot: Any, log: Any) -> Dict[str, Any]:
    """OCR 那一張、判斷、寫進紀錄和日誌。回傳結果（gauge：ok／miss／unknown）。不丟例外。"""
    dev = p["dev"]
    res: Dict[str, Any] = {"gauge": "unknown", "gauge_why": p.get("why") or ""}
    try:
        if "shot" in p:
            sh = p["shot"]
            items = dev.to_game(D.vision_ocr(sh["png"]))
            r = read(items)
            if not r["fantastic"] and r["healthy"]:
                r2 = read(D.zoom_items(sh["png"], dev.rect, *ZOOM_BAND))
                r["fantastic"], r["words"] = r2["fantastic"], r["words"] + r2["words"]
            dt, in_win = _timing(p)
            res.update(gauge_dt=dt, gauge_words=r["words"])
            ok_slots = getattr(rec, "gauge_ok_slots", set())
            if r["fantastic"]:
                res["gauge"], res["gauge_why"] = "ok", "FANTASTIC"
            elif p["again"]:
                res["gauge_why"] = "同一回合重拉（不確定哪一次射出去）"
            elif p["ss"]:
                res["gauge_why"] = "這一發點了 SS（動畫可能蓋住字）"
            elif not r["healthy"]:
                res["gauge_why"] = "這張讀不到 HP／BATTLE（過場或被特效蓋住）"
            elif not in_win:
                res["gauge_why"] = f"截圖時間 {dt} 秒不在一定看得到的範圍 {D.GAUGE.get(dev.name, {}).get('win')}"
            elif slot not in ok_slots:
                res["gauge_why"] = "沒看到 FANTASTIC，但這一顆這一場還沒成功過（可能沒有聚能能力），不算失敗"
                res["gauge_absent"] = True
            else:
                res["gauge"], res["gauge_why"] = "miss", "沒看到 FANTASTIC"
    except Exception as e:
        res["gauge"], res["gauge_why"] = "unknown", f"辨識失敗：{type(e).__name__}: {str(e)[:120]}"
    fn = getattr(rec, "gauge", None)
    if fn:
        fn(slot, res)
    word = {"ok": "成功", "miss": "失敗", "unknown": "看不到"}[res["gauge"]]
    dt = res.get("gauge_dt")
    when = "" if dt is None else (f"，放手後約 {dt} 秒的畫面" if not isinstance(dt, list) else f"，截圖在指令回來後 {dt[0]}～{dt[1]} 秒")
    other = [w[0] for w in res.get("gauge_words") or [] if not is_fantastic(w[0])]
    try:
        log(f"[{dev.name}] 聚能：{word}（{res['gauge_why']}{when}" + (f"；其他評價字：{'、'.join(other)}" if other else "") + "）")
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
