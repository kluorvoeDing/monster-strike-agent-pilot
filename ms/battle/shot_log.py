"""
每一發的紀錄（2026-11-30，設計見 docs/ROUTE_PLAN.md）：出手前的盤面、方向，和球停下來之後的位置。
用來算預測準不準，也用來量牆、敵人大小。只用戰鬥迴圈本來就會看的畫面，不多截圖、不碰手機。

- 資料：.debug_captures/shots/shots.jsonl，一發一行（只追加）。圖：同資料夾的 <裝置>/<時間>_<第幾發>_{before,after}.jpg。
- 停下來的位置：這台看到「已經輪到別人」（隊伍列有別人的思考中，或浮起來的是別格）時，自己那顆球的標籤位置。
  別人的回合裡，自己的球不會動。沒看到就記 after=null，不猜。
- 算準度只能用 usable() 選出來的：確定輪到自己（sure）、只拉一次、沒有保底夾在中間、出手那一回合真的看到自己的球、
  停球位置是緊接著的下一顆回合看到的、還在同一關（讀不到 BATTLE 就不用）。敵人攻擊或機關也可能推動球，所以停球位置還是可能有錯。
- 任何錯誤只寫日誌，不會影響戰鬥。
"""
import glob
import json
import math
import os
import shutil
import sys
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from ms import ROOT as HERE
sys.path.insert(0, HERE)
from ms.battle import view as V  # noqa: E402

DIR = os.environ.get("MS_SHOTS_DIR") or os.path.join(HERE, ".debug_captures", "shots")   # 測試一律改到暫存資料夾（check_nav 會設）
FILE = "shots.jsonl"
SETTLE_MIN_S = 2.0          # 拉完至少這麼久才看停球位置
REST_TOL = 0.012            # 兩張截圖的球位置差這麼少，才算停住
MAX_IMAGES = 1600           # 全部裝置加起來最多留幾張圖（約 0.5 GB），超過刪最舊的
_lock = threading.Lock()
_full_said = False           # 「錄影已滿」一次執行只寫一行
_active: List["Recorder"] = []          # 正在打的這一場，各台的記錄器（互相補飛行中的位置）
MAX_SIGHT = 40
FILM_S, FILM_FPS = 8.0, 60   # 每一發錄幾秒、每秒幾張（球最快每秒 3400 u，每秒 30 張時一張就飛 110 u；60 張每一發約 240 MB）
FILM_FREE = 20e9             # Mac 剩不到這麼多就不錄
MAX_FILMS = 100              # 最多留幾段原始錄影，超過刪最舊的
MAX_FILM_BYTES = 8e9         # 原始錄影全部加起來最多 8 GB（約 35 段），超過刪最舊的；追好的路線 .track.json 留著（2026-12-02 使用者要求別塞爆硬碟）


def launch_deg(p: Tuple[float, float], q: Tuple[float, float], aspect: float) -> float:
    """拉弓起點 p、終點 q → 發射角度（0＝右、90＝正上；畫面上的真角度）。"""
    return math.degrees(math.atan2(q[1] - p[1], (p[0] - q[0]) * aspect)) % 360


def _ball(v: Any, now: float) -> List[Any]:
    """(x, y, 截圖時間, 哪一台) → [x, y, 幾秒前看到, 哪一台]。"""
    return [round(v[0], 4), round(v[1], 4)] + ([round(now - v[2], 2), v[3]] if len(v) >= 4 else [])


def _jpg(png: str, dst: str) -> str:
    from PIL import Image
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    Image.open(png).convert("RGB").save(dst, quality=92, subsampling=0)
    return os.path.relpath(dst, DIR)


def prune(limit: int = MAX_IMAGES) -> int:
    fs = sorted(glob.glob(os.path.join(DIR, "*", "*.jpg")), key=os.path.getmtime)
    for f in fs[:max(0, len(fs) - limit)]:
        os.remove(f)
    _prune_films()
    return max(0, len(fs) - limit)


def _prune_films(more: int = 0) -> bool:
    """原始錄影超過上限時，從最舊的刪起（只刪追過路線的）。more=1：騰出再錄一段的空間。回傳：刪完有沒有在上限內。"""
    raws = sorted(glob.glob(os.path.join(DIR, "*", "*.raw")), key=os.path.getmtime)
    total, left = sum(os.path.getsize(f) for f in raws), len(raws)
    ok = lambda: left + more <= MAX_FILMS and total + more <= MAX_FILM_BYTES
    for f in raws:
        if ok():
            break
        if not os.path.exists(f[:-4] + ".track.json"):
            continue          # 還沒追路線的不刪（追完下一次再刪）；都沒追又滿了，film() 就先不錄
        total -= os.path.getsize(f)
        left -= 1
        os.remove(f)
        if os.path.exists(f[:-4] + ".log"):
            os.remove(f[:-4] + ".log")
    return ok()


KIND_NAME = {"ally": "撞隊友", "enemy": "撞小怪", "boss": "撞 BOSS", "route": "自動選路線", "combo": "撞兩個隊友", "semi": "半自動"}


def summary_text(counts: Dict[str, int]) -> str:
    """{"ally": 8, "fallback": 1} → 「撞隊友 8 發；其中 1 發改用備用目標」"""
    t = "、".join(f"{KIND_NAME.get(k, k)} {n} 發" for k, n in counts.items() if k != "fallback")
    return t + (f"；其中 {counts['fallback']} 發改用備用目標" if counts.get("fallback") else "")


RUNS = "runs.jsonl"            # 每一場的開始和結束：只有開始沒有結束＝當掉了
LAB = 1                        # 球號位置的版本：1＝已經用 battle_view.LABEL_DX 修過左右偏差（2026-12-01）


def fixed(r: Dict[str, Any]) -> Dict[str, Any]:
    """舊紀錄的球位置沒有修過左右偏差：補上去，讓新舊位置可以一起用（不改檔案）。
    出手時的位置照每一顆自己的來源補（沒有寫來源的不動）。停球和飛行中的位置沒有記來源，用球號或球圖的場次才補。"""
    src = r.get("src") or {}
    if r.get("lab") == LAB or not src:
        return r
    mv = lambda bs: {k: [V.ball_x(int(k), v[0], src.get(str(k), "")), *v[1:]] for k, v in (bs or {}).items()}
    any_ = next((x for x in V.DX_SRC if x in src.values()), "")
    later = lambda bs: {k: [V.ball_x(int(k), v[0], any_), *v[1:]] for k, v in (bs or {}).items()}
    out = dict(r, lab=LAB, balls=mv(r.get("balls")), seen=mv(r.get("seen")))
    for k in ("after", "end"):
        if r.get(k):
            out[k] = dict(r[k], balls=later(r[k].get("balls")))
    out["mid"] = [[m[0], V.ball_x(r["me"], m[1], any_), *m[2:]] for m in r.get("mid") or []]
    return out


def read_jsonl(path: str) -> Tuple[List[Dict[str, Any]], List[str]]:
    """一行一筆的紀錄檔：(讀得到的, 壞掉的行)。壞掉的寫成「檔名 第幾行」；檔案不存在就是兩個都空。"""
    rows: List[Dict[str, Any]] = []
    errs: List[str] = []
    if not os.path.exists(path):
        return rows, errs
    with open(path, encoding="utf-8", errors="replace") as f:
        for i, x in enumerate(f, 1):
            if not x.strip():
                continue
            try:
                r = json.loads(x)
            except ValueError:
                errs.append(f"{os.path.basename(path)} 第 {i} 行")
                continue
            if isinstance(r, dict):
                rows.append(r)
            else:
                errs.append(f"{os.path.basename(path)} 第 {i} 行")
    return rows, errs


def usable(s: Dict[str, Any]) -> bool:
    """這一發能不能拿來算準度。"""
    me, after = str(s.get("me")), s.get("after") or {}
    return bool(s.get("sure") and not s.get("blind") and len(s.get("pulls") or []) == 1 and me in (s.get("seen") or {})
                and me in (after.get("balls") or {}) and s["me"] % 4 + 1 == after.get("turn")
                and s.get("battle") and s["battle"] == after.get("battle"))


def sight(dev: str, balls: Dict[int, Any], t_cap: float, t_done: float = 0.0) -> None:
    """某一台在 t_cap 開始、t_done 完成的截圖看到的球：補到「那顆球剛射出去、還沒輪到別人」的那一發。
    畫面比例不同的裝置不能混用，所以只有兩人房（兩台小帳）才補別台看到的；其他情況只收自己看到的。
    t_end 是拉弓指令回來的時間（比手指放開晚），t_cap 比畫面真正截下的時間早：時間只能排先後，不能算球速。"""
    try:
        for r in list(_active):
            s = r.pend
            if not s or s["me"] not in balls or s["passed"] or t_cap <= s.get("t_end", 1e12) or len(s["mid"]) >= MAX_SIGHT:
                continue
            if dev != s["dev"] and s["party"] != 2:
                continue
            x, y = balls[s["me"]][:2]
            s["mid"].append([round(t_cap - s["t_end"], 2), round(x, 4), round(y, 4), dev, round((t_done or t_cap) - s["t_end"], 2)])
    except Exception:
        pass                             # 另一條執行緒剛好把這一發寫完：少一個點而已


class Recorder:
    """一台裝置一場一個。fire() 在拉弓之前呼叫，observe() 每看到一張戰鬥畫面呼叫一次，close() 在這一場結束時呼叫。"""

    def __init__(self, dev: Any, stage: str, party: int, log: Any, images: bool = True,
                 meta: Optional[Dict[str, Any]] = None, late: Any = None) -> None:
        """meta：這一場怎麼打的，寫進場次的開始紀錄（mode：auto 自動、semi 半自動、coop 連線；aim：打法）。驗證只收單人自動、指定打法的場次。
        late：開打後才知道的欄位（神殿的隊伍，走到隊伍頁才讀到）。有給就等第一發（或這一場結束）才寫開始紀錄、那時再問一次；時間照樣是這一場開始的時間。"""
        self.dev, self.stage, self.party, self.log = dev, stage, party, log
        self.images = images                         # 刷羈絆一天上千發，只記數字不存圖（不然會把其他關卡的圖擠掉）
        self.run = time.strftime("%Y%m%d-%H%M%S")
        self.pend: Optional[Dict[str, Any]] = None
        self.n = 0
        self.blind_turn = False                      # 這一回合保底拉過：之後到換人之前的都不能算準度
        self.last_rest: Optional[Tuple[float, float, float]] = None
        self.counts: Dict[str, int] = {}             # 這一場打了什麼目標各幾發（fallback＝改用備用目標）
        _active.append(self)
        self.films: List[str] = []
        self.gauge_ok_slots: set = set()             # 這一場看過聚能成功（FANTASTIC）的格：之後沒看到才算失敗（ms/battle/gauge.py）
        self.gauge_counts: Dict[str, int] = {}       # 這一場每一發的聚能結果（一發算一次；同一發重拉看最後的摘要）
        self._late, self._start = late, dict(meta or {}, party=party, **({"t": round(time.time(), 1)} if late else {}))
        if not late:
            self._safe(self._begin)

    def _begin(self) -> None:
        """寫開始紀錄（一場一次）。"""
        if self._start is not None:
            more, self._start = self._start, None
            self._mark("start", **more, **(self._late() if self._late else {}))

    def _mark(self, ev: str, **more: Any) -> None:
        if not self.images:                          # 刷羈絆不記
            return
        os.makedirs(DIR, exist_ok=True)
        with _lock, open(os.path.join(DIR, RUNS), "a", encoding="utf-8") as f:
            f.write(json.dumps({"ev": ev, "run": self.run, "dev": self.dev.name, "stage": self.stage, "t": round(time.time(), 1), **more}, ensure_ascii=False) + "\n")

    def _film_state(self) -> Dict[str, str]:
        """這一場每段錄影：檔案多大；背景錄影的訊息（開始之後才失敗的原因在這裡）。"""
        out = {}
        for f in self.films:
            p = os.path.join(DIR, f)
            try:
                with open(p[:-4] + ".log", encoding="utf-8", errors="replace") as g:
                    say = " ".join(g.read().split())[-160:]
            except OSError:
                say = "沒有訊息檔"
            out[f] = f"{os.path.getsize(p) if os.path.exists(p) else '沒有檔案'} bytes；{say}"
        return out

    def fired(self) -> None:
        """拉弓動作做完（手指放開）的時間：飛行中的位置從這裡開始算。"""
        if self.pend and "t_end" not in self.pend:
            self.pend["t_end"] = round(time.time(), 2)

    def film(self, dev: Any) -> bool:
        """拉弓前開始錄這一發（背景執行）：每秒 FILM_FPS 張，存成 <裝置>/<時間>_<第幾發>_film.raw（格式見 msctl/src/grab.c）。
        回傳：畫面是不是（可能）正被錄影佔用。確定沒有開始錄（空間不夠、錄影已滿）才回 False，那一發的聚能照常驗證。"""
        s = self.pend
        if not s or len(s["pulls"]) != 1:
            return True                              # 同一顆又拉一次：上一次的錄影可能還在跑
        dst = self._img("film")[:-4] + ".raw"
        s["film_want"] = True                        # 這一發應該要錄：錄不成也要留下紀錄，不能從資料裡消失
        last = getattr(dev, "_film", None)
        if last is not None and last.poll() is None:  # 要排在「錄影已滿」前面：上一段還在用畫面，不能說沒佔用
            s["film_err"] = "上一段錄影還沒結束"
            self.log(f"[{self.dev.name}] 這一發沒錄到（不影響戰鬥）：{s['film_err']}")
            return True
        try:                                         # 錄不了只少一段錄影，這一發照樣記錄
            if shutil.disk_usage(DIR).free < FILM_FREE:
                s["film_err"] = f"Mac 剩不到 {FILM_FREE / 1e9:.0f} GB，不錄"
                self.log(f"[{self.dev.name}] 這一發沒錄到（不影響戰鬥）：{s['film_err']}")
                return False
            if not _prune_films(1):                  # 沒追過的不能刪，只好先不錄
                global _full_said
                s["film_err"] = "錄影已滿，先不錄"
                if not _full_said:
                    _full_said = True
                    self.log(f"[{self.dev.name}] 錄影已滿（上限 {MAX_FILM_BYTES / 1e9:.0f} GB／{MAX_FILMS} 段），先不錄；用 tools/track_film.py 追完路線或手動清掉才會再錄")
                return False
            dev.film(dst, FILM_S, FILM_FPS)
            s["film"], s["film_t"] = os.path.relpath(dst, DIR), round(time.time(), 3)
            self.films.append(s["film"])
        except Exception as e:
            s["film_err"] = str(e)[:200]
            self.log(f"[{self.dev.name}] 這一發沒錄到（不影響戰鬥）：{e}")
        return True

    def _safe(self, fn: Any, *a: Any) -> None:
        try:
            fn(*a)
        except Exception as e:
            self.log(f"[{self.dev.name}] 記錄這一發失敗（不影響戰鬥）：{e}")
            self.pend = None

    def fire(self, me: Optional[int], p: Tuple[float, float], q: Tuple[float, float], ms: int, why: str,
             balls: Dict[int, Any], turn: Optional[int], seen: Dict[int, Any], sure: bool = True,
             extra: Optional[Dict[str, Any]] = None) -> None:
        """balls：記得的球位置（可能是舊的）；seen：這一回合真的看到的球（兩台小帳會共用）。
        sure=False（保底、盲拉）：不確定會射出去，只有沒有上一發在等的時候才記，不會蓋掉上一發的停球位置。"""
        self._safe(self._fire, me, p, q, ms, why, balls, turn, seen, sure, extra)

    def _fire(self, me, p, q, ms, why, balls, turn, seen, sure, extra) -> None:
        self._begin()
        now = time.time()
        sure = sure and not self.blind_turn
        self.blind_turn = self.blind_turn or not sure
        deg = round(launch_deg(p, q, self.dev.aspect()), 2)
        if self.pend and not sure:
            self.pend["blind"] += 1
            return
        if self.pend and self.pend["me"] == me and not self.pend["passed"]:
            self.pend["pulls"].append([round(now - self.pend["t"], 2), deg])   # 還沒輪到別人：同一顆球又拉一次，分不出是哪一次射出去的
            return
        self.flush()
        self.n += 1
        kind = (extra or {}).get("kind")
        if kind:                                     # 同一發重拉不算第二發
            self.counts[kind] = self.counts.get(kind, 0) + 1
            if (extra or {}).get("fallback"):
                self.counts["fallback"] = self.counts.get("fallback", 0) + 1
        d = self.dev
        self.pend = {"t": round(now, 2), "lab": LAB, "run": self.run, "pid": os.getpid(), "dev": d.name, "stage": self.stage, "party": self.party,
                     "n": self.n, "me": me, "turn": turn, "deg": deg,
                     "ms": ms, "why": why, "pulls": [[0.0, deg]], "passed": False, "aspect": round(d.aspect(), 5),
                     "balls": {str(k): [round(v[0], 4), round(v[1], 4)] for k, v in balls.items()},
                     "seen": {str(k): _ball(v, now) for k, v in seen.items()},
                     "sure": sure, "blind": 0, "enemies": V.enemies(d.last_png, d.rect) if self.images else [], "mid": [], "after": None, **(extra or {})}
        self.last_rest = None
        if self.images:
            self.pend["before_jpg"] = _jpg(d.last_png, self._img("before"))

    def _img(self, kind: str) -> str:
        return os.path.join(DIR, self.dev.name, f"{self.run}_{self.n:03d}_{kind}.jpg")

    def observe(self, balls: Dict[int, Any], others_turn: Optional[int], battle: Optional[int] = None) -> None:
        """balls：確定輪到別人之後才截圖看到的球（兩台共用，停球位置用這個）。飛行中的位置由 sight() 補。
        others_turn：確定輪到別人的第幾顆（不確定就是 None）。"""
        if others_turn:
            self.blind_turn = False
        if self.pend:
            self._safe(self._observe, balls, others_turn, battle)

    def _observe(self, balls, others_turn, battle) -> None:
        s, dt = self.pend, time.time() - self.pend["t"]
        s["passed"] = s["passed"] or bool(others_turn)
        me = balls.get(s["me"])
        if others_turn and dt >= SETTLE_MIN_S and me:
            cap = me[2] if len(me) >= 4 else time.time()
            prev, self.last_rest = self.last_rest, (me[0], me[1], cap)
            if not prev or prev[2] == cap or abs(prev[0] - me[0]) > REST_TOL or abs(prev[1] - me[1]) > REST_TOL:
                return                         # 要兩張不同的截圖都在同一個地方，才算停下來
            s["after"] = {"turn": others_turn, "battle": battle, "dt": round(dt, 1),
                          "balls": {str(k): _ball(v, time.time()) for k, v in balls.items()},
                          "enemies": V.enemies(self.dev.last_png, self.dev.rect)}
            s["after_jpg"] = _jpg(self.dev.last_png, self._img("after"))
            self.flush()

    def settled(self, balls: Dict[int, Any]) -> None:
        """四張卡都回到原位（這一顆的動作結束、敵人還沒動）：記下這一刻的敵人和球。只記第一張。
        和出手前的敵人比，才是這一發的效果；after 是敵人行動後，不能拿來算。"""
        if self.pend and "end" not in self.pend and not self.pend["passed"]:      # 已經輪到別人：那是別顆的結果
            self._safe(self._settled, balls)

    def _settled(self, balls: Dict[int, Any]) -> None:
        s = self.pend
        s["end"] = {"dt": round(time.time() - s["t"], 1), "balls": {str(k): [round(v[0], 4), round(v[1], 4)] for k, v in balls.items()},
                    "enemies": V.enemies(self.dev.last_png, self.dev.rect)}
        s["end_jpg"] = _jpg(self.dev.last_png, self._img("end"))

    def gauge(self, slot: Any, res: Dict[str, Any]) -> None:
        """放手後那一張驗證圖的結果（ms/battle/gauge.finish）。同一發重拉時每一拉一筆（gauges），
        摘要 gauge：有一拉成功就是 ok；拉了不只一次又沒成功是 unknown（分不出哪一拉射出去）。"""
        self._safe(self._gauge, slot, res)

    def _gauge(self, slot: Any, res: Dict[str, Any]) -> None:
        if res.get("gauge") == "ok":
            self.gauge_ok_slots.add(slot)
        s = self.pend
        if not s:
            return
        s.setdefault("gauges", []).append({k: v for k, v in res.items()})
        st = [g.get("gauge") for g in s["gauges"]]
        s["gauge"] = "ok" if "ok" in st else (st[-1] if len(s.get("pulls") or []) <= 1 else "unknown")
        s["gauge_why"] = res.get("gauge_why", "")
        for k in ("gauge_dt", "gauge_words"):
            if k in res:
                s[k] = res[k]

    def _gauge_done(self, s: Dict[str, Any]) -> None:
        """這一發寫檔前：重拉過的失敗改成 unknown；ok／miss 而且只拉一次的才拿去校正（gauge.Tuner）。"""
        if "gauge" not in s:
            return
        if len(s.get("pulls") or []) > 1 and s["gauge"] == "miss":
            s["gauge"], s["gauge_why"] = "unknown", "同一顆又拉了一次，分不出哪一拉射出去"
        self.gauge_counts[s["gauge"]] = self.gauge_counts.get(s["gauge"], 0) + 1
        if s["gauge"] == "unknown" and any(g.get("gauge_absent") for g in s.get("gauges") or ()):
            # 時間、畫面都對，只是這一格這一場還沒成功過才不算失敗：分開數，「每一發都沒成功」才不會和「截圖太晚」混在一起
            self.gauge_counts["absent"] = self.gauge_counts.get("absent", 0) + 1
        if s["gauge"] in ("ok", "miss") and len(s.get("pulls") or []) == 1 and s.get("gauge_ms"):
            from ms.battle import gauge as GA
            GA.Tuner.feed(s["dev"], int(s["gauge_ms"]), s["gauge"] == "ok", self.log)

    def flush(self) -> None:
        s, self.pend = self.pend, None
        if not s:
            return
        try:
            self._gauge_done(s)
        except Exception as e:
            self.log(f"[{self.dev.name}] 聚能校正失敗（不影響戰鬥）：{e}")
        os.makedirs(DIR, exist_ok=True)
        with _lock, open(os.path.join(DIR, FILE), "a", encoding="utf-8") as f:
            f.write(json.dumps(s, ensure_ascii=False) + "\n")

    def close(self, result: str, **more: Any) -> None:
        """more：這一場另外要記的（例：書庫的關卡名稱 quest，同一個關卡檔會打到很多不同的書庫關）。"""
        self._safe(self.flush)
        if self in _active:
            _active.remove(self)
        self._safe(self._begin)
        self._safe(lambda: self._mark("end", n=self.n, result=result, films=self._film_state(), **more))
        self._safe(lambda: prune())
        if self.n:
            self.log(f"[{self.dev.name}] 這一場記錄了 {self.n} 發（{result}）")
        if self.gauge_counts:
            c = self.gauge_counts
            self.log(f"[{self.dev.name}] 這一場聚能：成功 {c.get('ok', 0)}、失敗 {c.get('miss', 0)}、看不到 {c.get('unknown', 0)}"
                     + (f"（其中 {c['absent']} 發畫面和時間都對、沒看到 FANTASTIC，只因該格本場還沒成功過才不算失敗）" if c.get("absent") else "")
                     + f"、不需要聚能 {c.get('na', 0)}")      # na：沒有聚能條＝這一顆沒有聚能能力（ms/battle/gauge.py）
