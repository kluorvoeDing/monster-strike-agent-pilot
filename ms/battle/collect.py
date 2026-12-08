"""
收圖模式：拖回合（2026-12-08）。**預設關閉**，只為替 ONNX 模型收書庫陷阱關（傷害壁、地雷、傳送洞）的真實戰鬥截圖。

為什麼有這個例外：友情技 1 發就清場，敵人來不及放陷阱，上一輪拍到 0 張。使用者 2026-12-08 **僅為這一輪收圖**明確授權：
在這個隔離的模式裡，刻意朝正上（90°）或正下（270°）拉弓、避開隊友不觸發友情，拖幾個回合讓敵人行動把陷阱放出來。
AGENTS.md 紅線 5「禁止固定角度、盲射」對一般情況完全有效：這裡的東西**不可**接到 aim="smart" 或任何預設行為，
不寫進關卡檔、config.json、指揮艙。

開關（只看環境變數，每次呼叫都重讀）：
- MS_TRAP_COLLECT＝damage_wall｜mine｜warp（目標類別；沒設＝關閉，loop.py 的掛點直接略過、不 import 本模組；設了其他值時掛點會呼叫 stall，但 stall 一開始就回 None、什麼都不做）。
- MS_TRAP_COLLECT_MAX：每一波最多拖幾發（預設 PER_WAVE_DEFAULT＝3，硬上限 PER_WAVE_HARD＝4；不是整數當預設）。
- 整場（一次 play_stage）另有總上限 TOTAL_MAX＝12，不能用環境變數放寬。
只在單人主迴圈（ms/battle/loop.py）、aim=="smart"、全自動（非半自動）、而且是**書庫關**時才會被呼叫（條件在 loop.py 的掛點）：
書庫白名單＝畫面模組是 ms.screens.library（farm_event 對書庫關傳 screens=L，活動關傳 E）**而且**關卡的 source＝"library_sweep"
（event.load_stage 寫入）；stall() 自己再檢查一次 source，不是書庫就回 None、不碰裝置、不寫 mem。
活動關、訓練冒險設了環境變數也不拖；連線（farm_coop）、刷羈絆（farm_bond）根本不走 loop.play_stage。

每一發出手前（loop 已經有這一回合的截圖、球位、輪到誰；*_before.jpg 照常由 shot_log 存）依序判斷，任一條不過就「不拖」，
交回正常 smart（tactics.choose）：
1. 整場已拖 < TOTAL_MAX、當波已拖 < 每波上限。波次＝loop 換算過的 BATTLE 數字（eyes.wave_read，每張戰鬥畫面都算：
   自己按出擊的新一場從 1 開始、只收 +1／+2，開場 1 讀成 7 這種誤讀換成目前這一波；讀不到是 None）；
   數字**變大**才算換波、當波計數歸零；變小或讀不到（None）一律沿用上一個（不歸零也不換波），
   誤讀不能繞過每波上限（wave_step；ms/battle/friend_trial.py 的弱關 BOSS 友情試打共用同一個規則）。
2. 當波還沒拍夠：ONNX（detector.detect(include_unreliable=True)，目標類別門檻 DET_CONF＝0.35）在當波 ≥SEEN_ENOUGH（3）個回合的
   出手前畫面認到目標類別就不再拖。只是提早停的提示（這幾類模型不可靠），主要煞車是上限。
3. HP 鎖存：這一場（mem["trap_collect"]）只要讀到過一次「讀得出比例、但不是 at_least」（hp.read 這種讀法一定 <約 52%），
   之後整場不再拖（不再跑 ONNX／HP，換波也不解除）。
   HP 安全（hp_ok）：hp.read 讀得出來，而且 ratio ≥ HP_MIN（0.60）**或** at_least（填色超過 HP 數字開始的地方＝至少 52%）；
   鎖存先看，不是 at_least 的讀數到不了 hp_ok，所以實際上只有 at_least 會過。
   hp.read 在填色超過 XT（x 345）時只能說「至少 52%」，滿血也一樣（iPhone 7／8 出手前 590 張有 565 張、iPad 13/13 張都是），
   所以「≥0.60」字面上永遠不會成立；這裡把 at_least 當成過關（實際保證只有 ≥52%）。讀不到（None）就不拖。
4. BOSS 攻擊倒數：盤面敵人用 countdown.attach_countdowns 寫入 cd；任何 boss=True 的目標 cd==1（下一回合就攻擊）就不拖。
   小怪 cd==1 不擋（要靠小怪行動放陷阱）；倒數讀不到（None）不擋。
   另外要看得到自己的球和另外 3 顆隊友（少一顆就不能保證不撞到）。
5. 方向（choose_dir）：只看正上 90°、正下 270° 各自 0、±2°～±10°（不會擴大到別的方向）。每個方向的前後 1°（JITTER）、
   球型已知照球型、未知兩種都算（反射的會被敵人框、盾彈開；貫通只看牆、方塊），planner.trace 畫 AVOID_U（1500u，約上下來回一趟多）
   長的路線。2026-12-08 改：原本要整條 3637u 都離隊友 >95u，實機 iPhone 7 lib_dw 6 發全擋、45 張真圖只 22% 拖得成；
   一發實際走多遠本來就說不準（planner.PATHS 604～3637u），所以只管前 AVOID_U。分兩層：
   - clean：所有變體（前後 1° × 球型）前 AVOID_U 內每顆隊友球心離路線 > CLEAR_U（2×BALL_R＋5＝85u），而且路線沒有提早停
     （碰到傳送洞、轉送牆＝之後去哪算不出來，當成不安全）。每個基準方向取最小偏角；兩個都可以時，優先經過敵人少的，再偏角小的，再 90°。
   - best-effort（clean 都找不到時）：同一批候選方向裡，所有變體前 AVOID_U 內會碰到的「不同隊友」取聯集，聯集 ≤1 顆才可用
     （碰 ≥2 顆＝combo 友情、會清場，一律不用）；任一變體在 AVOID_U 內提早停也不可用。排序：碰到的隊友少 → 第一次碰到的路程遠
     （各變體取最近的）→ 經過敵人少 → 偏角小 → 90°。why 寫「best-effort：可能碰到第 N 顆隊友（約 Xu 處）」。
   兩層都找不到就不拖。
6. 拖回合那一發：kind＝"collect"（loop 看到就不放 SS），why 明寫「收圖模式：拖回合（第 k/上限 發，目標 <類別>，方向 <角度>°）」；
   拉弓照 loop 原本的 pull_deg＋dev.drag（寫日誌的包裝）。同一回合重拉（球沒射出去）回同一發、不重算次數。
7. 模組內任何例外都接住、回 None（交回正常 smart），loop.py 的掛點另外再包一層。

純判斷在 decide()（不碰手機、不讀圖，測試直接呼叫）；stall() 是 loop 用的薄包裝（讀圖、ONNX、HP、球型）。
"""
import math
import os
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

ENV = "MS_TRAP_COLLECT"
ENV_MAX = "MS_TRAP_COLLECT_MAX"
CLASSES = ("damage_wall", "mine", "warp")
CLASS_ZH = {"damage_wall": "傷害壁", "mine": "地雷", "warp": "傳送洞"}
KIND = "collect"                # 出手紀錄的 kind（loop 看到就不放 SS）

PER_WAVE_DEFAULT = 3
PER_WAVE_HARD = 4
TOTAL_MAX = 12
HP_MIN = 0.60
SEEN_ENOUGH = 3
DET_CONF = 0.35
BASES = (90.0, 270.0)           # 正上、正下
OFFSETS = (0, 2, 3, 4, 5, 6, 7, 8, 9, 10)     # 偏角（度）：先正的，再 ±2～±10
JITTER = (-1.0, 0.0, 1.0)       # 出手方向實測誤差約 1 度（同 planner.COMBO_JITTER）：前後 1 度都要不碰隊友
CLEAR_MARGIN_U = 5.0            # 門檻＝2×BALL_R＋5＝85u（球心距；兩顆球碰得到是 2×BALL_R）
AVOID_U = 1500.0                # 只檢查路線前這麼長（u）：約上下來回一趟多
BE_MAX_ALLIES = 1               # best-effort 最多可能碰到幾顆不同隊友（≥2 顆＝combo 友情，不用）
MAX_SEG = 120                   # trace 最多幾段（偏角撞側牆會多很多）


def target_class(environ: Optional[Dict[str, str]] = None) -> Optional[str]:
    """MS_TRAP_COLLECT 的目標類別；沒設、不合法回 None（＝關閉）。"""
    v = (os.environ if environ is None else environ).get(ENV, "")
    v = str(v).strip()
    return v if v in CLASSES else None


def per_wave_max(environ: Optional[Dict[str, str]] = None) -> int:
    """MS_TRAP_COLLECT_MAX：1～PER_WAVE_HARD；沒設、不是整數當 PER_WAVE_DEFAULT。"""
    v = (os.environ if environ is None else environ).get(ENV_MAX, "")
    try:
        n = int(str(v).strip())
    except ValueError:
        return PER_WAVE_DEFAULT
    return max(1, min(PER_WAVE_HARD, n))


def clear_u() -> float:
    from ms.battle import planner as RP
    return 2 * RP.BALL_R + CLEAR_MARGIN_U


def check_u() -> float:
    """方向檢查畫多長的路線（u）＝AVOID_U。"""
    return float(AVOID_U)


def hp_ok(hp: Any) -> Tuple[bool, str]:
    """hp.read 的結果 →（可以拖, 說明）。讀不到（None）不拖；at_least（至少 52%）當成過關（見模組說明第 3 條）。"""
    if not isinstance(hp, dict) or not isinstance(hp.get("ratio"), (int, float)) or not math.isfinite(float(hp["ratio"])):
        return False, "HP 讀不到（" + (str(hp.get("why") or "") if isinstance(hp, dict) else "沒有讀") + "），不拖"
    r = float(hp["ratio"])
    if hp.get("at_least") is True:
        return True, f"HP 至少 {r:.0%}（填色超過數字開始的地方）"
    if r >= HP_MIN:
        return True, f"HP 約 {r:.0%}"
    return False, f"HP 約 {r:.0%}（< {HP_MIN:.0%}），不拖"


def det_has(det: Any, cls: str, conf: float = DET_CONF) -> bool:
    """detector.detect(include_unreliable=True) 的結果裡，cls 有沒有信心 ≥ conf 的框（by_class 和 unreliable 都看：
    warp 在 iPhone 是可靠類別、在 iPad 是不可靠類別）。"""
    if not getattr(det, "ok", False):
        return False
    for src in (getattr(det, "by_class", None) or {}, getattr(det, "unreliable", None) or {}):
        for b in src.get(cls) or ():
            try:
                if float(b["conf"]) >= conf:
                    return True
            except (KeyError, TypeError, ValueError):
                continue
    return False


def _first_hits(pts: List[Tuple[float, float]], allies: Dict[int, Tuple[float, float]], aspect: float,
                thr: float) -> Tuple[Dict[int, float], float, Optional[int]]:
    """路線（u 座標的轉折點）→（{隊友號: 第一次進入 thr 的路程 u}, 離最近隊友的球心距, 最近的是第幾顆）。"""
    from ms.battle import planner as RP
    hits: Dict[int, float] = {}
    clear, near = math.inf, None
    for n, b in allies.items():
        au = RP.to_u(b[0], b[1], aspect)
        cum = 0.0
        for p, q in zip(pts, pts[1:]):
            seg = math.dist(p, q)
            d, t = RP._seg_d(au, p, q)
            if d < clear:
                clear, near = d, n
            if n not in hits and d <= thr:
                back = math.sqrt(max(0.0, thr * thr - d * d))
                hits[n] = round(cum + max(0.0, t * seg - back), 1)
            cum += seg
    return hits, clear, near


def _path_check(start: Tuple[float, float], deg: float, allies: Dict[int, Tuple[float, float]], targets: List[Dict[str, Any]],
                kind: str, aspect: float, field: Sequence[float], land: Dict[str, Any], skills: Sequence[str]) -> Dict[str, Any]:
    """一個方向、一種球型，只看前 AVOID_U：{ok, stop（提早停）, clear（離最近隊友幾 u）, near（最近的是第幾顆）,
    hits（{隊友號: 第一次進入 CLEAR_U 的路程}）, foes（經過幾隻敵人）, path, why}。"""
    from ms.battle import planner as RP
    want = check_u()
    path = RP.trace(start, deg, targets, kind, aspect, max_hits=MAX_SEG, field=field, path_u=want, land=land, skills=skills)
    pts = [RP.to_u(x, y, aspect) for x, y in path]
    L = sum(math.dist(p, q) for p, q in zip(pts, pts[1:]))
    out: Dict[str, Any] = {"ok": False, "stop": False, "clear": 0.0, "near": None, "hits": {}, "foes": 0, "path": path, "why": ""}
    if len(pts) < 2 or L < want - 5.0:
        out["stop"] = True
        out["why"] = f"{deg:g}° 路線只算得到 {L:.0f}u（碰到傳送洞／轉送牆或卡住），之後去哪算不出來"
        return out
    hits, clear, near = _first_hits(pts, allies, aspect, clear_u())
    out["hits"] = hits
    out["clear"], out["near"] = (round(clear, 1) if math.isfinite(clear) else 9999.0), near
    foes = 0
    for e in targets:
        cx, cy, hw, hh = RP.box_of(e, aspect)
        if min(RP._seg_d((cx, cy), p, q)[0] for p, q in zip(pts, pts[1:])) <= max(hw, hh) + RP.BALL_R:
            foes += 1
    out["foes"] = foes
    if hits:
        out["why"] = f"{deg:g}° 會經過第 {near} 顆隊友（球心距 {clear:.0f}u ≤ {clear_u():g}u）"
        return out
    out["ok"] = True
    return out


def dir_check(start: Tuple[float, float], deg: float, allies: Dict[int, Tuple[float, float]], targets: List[Dict[str, Any]],
              kinds: Sequence[str], aspect: float, field: Sequence[float], land: Dict[str, Any], skills: Sequence[str]) -> Dict[str, Any]:
    """一個方向：前後 JITTER 度 × 每一種可能的球型（全部都算，不提早結束）。
    回 {ok（全部 clean）, stop（任一提早停）, clear（最小）, hits（各變體碰到的隊友聯集，路程取最近）, foes（最多）,
    path（正中、第一種球型）, why（第一個不 clean 的變體為什麼）}。"""
    agg: Dict[str, Any] = {"ok": True, "stop": False, "clear": math.inf, "hits": {}, "foes": 0, "path": [], "why": ""}
    for kd in kinds:
        for j in JITTER:
            r = _path_check(start, (deg + j) % 360, allies, targets, kd, aspect, field, land, skills)
            if j == 0 and not agg["path"]:
                agg["path"] = r["path"]
            if not r["ok"]:
                if agg["ok"]:
                    agg["why"] = (f"{'反射' if kd == 'bounce' else '貫通'}時" if len(kinds) > 1 else "") + r["why"]
                agg["ok"] = False
            if r["stop"]:
                agg["stop"] = True
                continue
            agg["clear"] = min(agg["clear"], r["clear"])
            agg["foes"] = max(agg["foes"], r["foes"])
            for n, u in r["hits"].items():
                agg["hits"][n] = min(u, agg["hits"].get(n, math.inf))
    if not math.isfinite(agg["clear"]):
        agg["clear"] = 0.0
    return agg


def choose_dir(start: Tuple[float, float], allies: Dict[int, Tuple[float, float]], targets: List[Dict[str, Any]],
               kinds: Sequence[str], aspect: float, field: Sequence[float], land: Optional[Dict[str, Any]] = None,
               skills: Sequence[str] = ()) -> Tuple[Optional[Dict[str, Any]], str]:
    """正上／正下 ±10° 找方向（見模組說明第 5 條）→（{deg, base, off, tier, clear, foes, hits, path[, ally, at]}, ""），
    都不行回 (None, 原因)。tier：clean＝前 AVOID_U 內不碰隊友；best_effort＝可能碰到 1 顆（ally 第幾顆、at 約幾 u 處）。"""
    land = land or {}
    clean: List[Tuple[int, int, int, Dict[str, Any]]] = []
    be: List[Tuple[int, float, int, int, int, int, Dict[str, Any]]] = []
    fails: List[str] = []
    k = 0
    for bi, base in enumerate(BASES):
        last = ""
        found = None
        for off in OFFSETS:
            for sgn in ((1,) if off == 0 else (1, -1)):
                deg = (base + sgn * off) % 360
                r = dir_check(start, deg, allies, targets, kinds, aspect, field, land, skills)
                cand = dict(r, deg=deg, base=base, off=sgn * off)
                k += 1
                if r["ok"]:
                    if found is None:
                        found = cand
                    continue
                last = last or r["why"]          # 寫進原因的是正的那個方向為什麼不行
                if not r["stop"] and 1 <= len(r["hits"]) <= BE_MAX_ALLIES:
                    n, at = min(r["hits"].items(), key=lambda t: t[1])
                    be.append((len(r["hits"]), -at, r["foes"], off, bi, k, dict(cand, ally=n, at=at)))
        if found:
            clean.append((found["foes"], abs(found["off"]), bi, found))
        else:
            fails.append(f"{base:g}°±10° 都不行（例：{last}）")
    if clean:
        clean.sort(key=lambda t: t[:3])
        return dict(clean[0][3], tier="clean"), ""
    if be:
        be.sort(key=lambda t: t[:6])
        return dict(be[0][6], tier="best_effort"), ""
    return None, "；".join(fails) + f"；best-effort 也沒有：每個方向都會碰到至少 {BE_MAX_ALLIES + 1} 顆隊友或路線提早停"


def wave_step(cur: Optional[int], seen: Optional[int]) -> Tuple[Optional[int], bool]:
    """換波規則（收圖模式和弱關 BOSS 友情試打 friend_trial 共用）：(目前這一波, 這張的波次) →（這一波, 是不是換波）。
    這張的波次是 loop 換算過的（eyes.wave_read：+1／+2 合理性在那裡，只會變大），不是單張 OCR；
    數字**變大**（或還沒有目前這一波）才算換波；變小或讀不到（None）沿用上一個、不換波。
    這裡不再限制 +1／+2：收圖、試打不是每張都會被呼叫（中間幾波可能都沒輪到），限制了會漏掉真的換波。"""
    if seen is not None and (cur is None or seen > cur):
        return seen, True
    return cur, False


def wave_open(mem: Dict[str, Any], wave: Optional[int], environ: Optional[Dict[str, str]] = None) -> Tuple[bool, str]:
    """唯讀查詢（給 friend_trial 用；不改 mem、不影響出手）：收圖模式對這一波還沒結束？→（還沒結束, 說明）。
    結束＝開關沒開（MS_TRAP_COLLECT 沒設或不合法）、整場已拖到 TOTAL_MAX、HP 鎖存、當波已拖到每波上限、當波已認到目標類別
    SEEN_ENOUGH 個回合（拍夠了）。其他「這一發不拖」（BOSS 倒數 1、HP 讀不到、看不到隊友、方向都擋住…）都是暫時的＝還沒結束。
    這一場還沒有收圖狀態（stall 還沒判斷過）當成還沒結束；wave 比狀態裡的大＝下一次 decide 會換波、計數歸零＝還沒結束。"""
    if not target_class(environ):
        return False, "收圖模式沒開"
    st = mem.get("trap_collect")
    if not isinstance(st, dict):
        return True, "收圖模式開著，這一場還沒有收圖狀態"
    if st.get("total", 0) >= TOTAL_MAX:
        return False, f"整場已拖 {st.get('total', 0)}/{TOTAL_MAX} 發"
    if st.get("hp_latch"):
        return False, f"HP 鎖存（{st['hp_latch']}），整場不再拖"
    _, changed = wave_step(st.get("wave"), wave)
    if changed:
        return True, f"BATTLE {wave} 是新的一波，收圖計數會歸零"
    cap = per_wave_max(environ)
    if st.get("wave_n", 0) >= cap:
        return False, f"這一波已拖 {st.get('wave_n', 0)}/{cap} 發"
    if st.get("wave_seen", 0) >= SEEN_ENOUGH:
        return False, f"這一波已有 {st.get('wave_seen', 0)} 個回合認到目標類別，拍夠了"
    return True, f"這一波已拖 {st.get('wave_n', 0)}/{cap} 發、認到 {st.get('wave_seen', 0)}/{SEEN_ENOUGH} 個回合，還沒結束"


def new_state() -> Dict[str, Any]:
    return {"wave": None, "wave_n": 0, "wave_seen": 0, "total": 0, "turn": None, "pick": None, "counted": None, "last_why": "",
            "hp_latch": ""}


def hp_latches(hp: Any) -> bool:
    """這一次 HP 讀數要不要鎖存「整場不再拖」：讀得出比例（有限數字）、但不是 at_least（hp.read 這種讀法一定 <約 52%）。"""
    if not isinstance(hp, dict) or hp.get("at_least") is True:
        return False
    r = hp.get("ratio")
    return isinstance(r, (int, float)) and not isinstance(r, bool) and math.isfinite(float(r))


def boss_urgent(targets: Any) -> List[Dict[str, Any]]:
    """盤面裡 boss=True 而且攻擊倒數 cd==1 的目標（countdown.attach_countdowns 寫的 cd；None＝讀不到，不算）。"""
    out = []
    for e in targets or ():
        if isinstance(e, dict) and e.get("boss") is True and e.get("cd") == 1 and not isinstance(e.get("cd"), bool):
            out.append(e)
    return out


def is_library(target: Any) -> bool:
    """書庫白名單（第二層；第一層在 loop.py 的掛點看 screens 是不是 ms.screens.library）：關卡 source＝"library_sweep"。"""
    return isinstance(target, dict) and target.get("source") == "library_sweep"


def decide(state: Dict[str, Any], cls: str, cap: int, *, wave: Optional[int], turn: Any, me: Optional[int],
           balls: Dict[int, Any], look: Callable[[], Dict[str, Any]], aspect: float, field: Optional[Sequence[float]],
           kind: str = "", skills: Sequence[str] = ()) -> Tuple[Optional[Dict[str, Any]], str]:
    """純判斷（不碰手機）。state：new_state()（一場一份，loop 放在 mem）；cls：目標類別；cap：每波上限（per_wave_max）。
    wave：BATTLE 數字（None＝讀不到，沿用上一個）；turn：這一回合的編號（eyes.turn_id；同一回合重拉回同一發、不重算次數）。
    look()：用到才呼叫，回 {seen（這張認到目標類別）, hp（hp.read）, targets, land}。
    回 (pick, "")：pick 的格式同 tactics.choose（deg, kind="collect", target, why, fallback, route）；或 (None, 不拖的原因)。"""
    st = state
    cap = max(1, min(PER_WAVE_HARD, int(cap)))
    w, changed = wave_step(st["wave"], wave)
    if changed:
        st.update(wave=w, wave_n=0, wave_seen=0)           # 只有變大才換波；變小（誤讀跳動）沿用，不能繞過每波上限
    if turn is not None and st.get("turn") == turn and st.get("pick"):
        p = dict(st["pick"])
        p["why"] = p["why"] + "（同一回合重拉，不重算次數）"
        return p, ""
    wtxt = f"BATTLE {st['wave']}" if st["wave"] is not None else "波次讀不到"
    if st["total"] >= TOTAL_MAX:
        return None, f"整場已拖 {st['total']}/{TOTAL_MAX} 發"
    if st["wave_n"] >= cap:
        return None, f"這一波（{wtxt}）已拖 {st['wave_n']}/{cap} 發"
    if st.get("hp_latch"):
        return None, f"這一場已經讀到過 HP 低於約 52%（{st['hp_latch']}），整場不再拖"
    sc = look() or {}
    if st.get("counted") != turn:
        st["counted"] = turn
        if sc.get("seen"):
            st["wave_seen"] += 1
    if hp_latches(sc.get("hp")):         # 比「拍夠了」先看：這一張讀到低 HP 也要鎖住
        st["hp_latch"] = f"約 {float(sc['hp']['ratio']):.0%}"
        return None, f"HP 讀到約 {float(sc['hp']['ratio']):.0%}（不是「至少 52%」的讀法＝低於約 52%），這一場之後整場不再拖"
    if st["wave_seen"] >= SEEN_ENOUGH:
        return None, f"這一波（{wtxt}）已有 {st['wave_seen']} 個回合的出手前畫面認到{CLASS_ZH.get(cls, cls)}，夠了"
    ok, hp_txt = hp_ok(sc.get("hp"))
    if not ok:
        return None, hp_txt
    bu = boss_urgent(sc.get("targets"))
    if bu:
        return None, f"BOSS 攻擊倒數 1（{len(bu)} 隻，下一回合就攻擊），這一發不拖、照智慧戰術打"
    if me is None or me not in balls:
        return None, "看不到自己的球，不拖"
    miss = [n for n in (1, 2, 3, 4) if n != me and n not in balls]
    if miss:
        return None, f"看不到第 {'、'.join(map(str, miss))} 顆隊友，不能確定不會撞到，不拖"
    try:
        start = (float(balls[me][0]), float(balls[me][1]))
        allies = {n: (float(b[0]), float(b[1])) for n, b in balls.items() if n != me}
    except (TypeError, ValueError, IndexError):
        return None, "球位不是數字，不拖"
    if not all(math.isfinite(v) for p in [start, *allies.values()] for v in p):
        return None, "球位不是有限數字，不拖"
    if not field:
        return None, "這台還沒量過牆的位置，不拖"
    kinds = (kind,) if kind in ("pierce", "bounce") else ("pierce", "bounce")
    best, why = choose_dir(start, allies, list(sc.get("targets") or ()), kinds, aspect, field, sc.get("land") or {}, skills)
    if not best:
        return None, f"正上、正下都會碰到隊友（{why}），不拖"
    deg = float(best["deg"])
    if not math.isfinite(deg):
        return None, "算出來的方向不是數字，不拖"
    st["wave_n"] += 1
    st["total"] += 1
    head = f"收圖模式：拖回合（第 {st['wave_n']}/{cap} 發，目標 {cls}，方向 {deg:g}°）"
    kt = {"pierce": "貫通", "bounce": "反射"}.get(kind, "球型未知，貫通、反射都算")
    side = "上" if best["base"] == 90 else "下"
    off_txt = f"正{side}" if best["off"] == 0 else f"偏{side} {best['off']:+d}°"
    if best.get("tier") == "best_effort":
        near_txt = (f"best-effort：可能碰到第 {best['ally']} 顆隊友（約 {best['at']:.0f}u 處），"
                    f"前 {AVOID_U:g}u 內不會碰到別顆隊友（正上正下都找不到完全不碰的方向）")
    else:
        near_txt = f"前後 1°、前 {AVOID_U:g}u 內離隊友最近 {best['clear']:.0f}u（> {clear_u():g}u）"
    detail = (f"{wtxt}；整場第 {st['total']}/{TOTAL_MAX} 發；{hp_txt}；{off_txt}，"
              f"{near_txt}、經過敵人 {best['foes']} 隻（{kt}）；"
              f"當波已認到{CLASS_ZH.get(cls, cls)} {st['wave_seen']} 個回合")
    pick = {"deg": deg, "kind": KIND, "target": None, "why": f"第 {me} 顆 {head}；{detail}", "fallback": "", "route": None,
            "collect": {"cls": cls, "wave": st["wave"], "n": st["wave_n"], "cap": cap, "total": st["total"], "head": head,
                        "tier": best.get("tier", "clean")}}
    st["turn"], st["pick"] = turn, pick
    return dict(pick), ""


def stall(dev: Any, mem: Dict[str, Any], mem_acc: Dict[str, Any], me: Optional[int], balls: Dict[int, Any],
          battle: Optional[int], turn: Any, log: Callable[[str], Any]) -> Optional[Dict[str, Any]]:
    """loop.py 的掛點：回 pick（照它拉）或 None（交回正常 smart）。開關沒開回 None、什麼都不做；任何例外都接住回 None。"""
    cls = target_class()
    if not cls:
        return None
    try:
        target = mem_acc.get("target") or {}
        if not is_library(target):
            return None                  # 不是書庫關（活動、訓練…）：不拖、不碰裝置、不寫 mem
        st = mem.setdefault("trap_collect", new_state())

        def look() -> Dict[str, Any]:
            from ms.battle import detector as DT
            from ms.battle import hp as HP
            from ms.battle import smart as SM
            from ms.battle import view as V
            a = V.load(dev.last_png, dev.rect)
            det = DT.detect(a, {cls: DET_CONF}, include_unreliable=True)
            try:
                hp = HP.read(a)
            except Exception:
                hp = None
            targets, land = SM.scene(a, target.get("id", ""), balls=balls)
            try:
                from ms.battle import countdown as CD
                CD.attach_countdowns(a, targets)          # 寫入 cd：BOSS 倒數 1 就不拖；讀不到（None）不擋
            except Exception:
                pass
            return {"seen": det_has(det, cls), "hp": hp, "targets": targets, "land": land}

        from ms.battle import tactics as TC
        kind, skills = TC.ball_kind(target, me or 0, mem_acc.get("key") or "", mem.get("helper_kind") or "")
        pick, why = decide(st, cls, per_wave_max(), wave=battle, turn=turn, me=me, balls=balls, look=look,
                           aspect=dev.aspect(), field=dev.profile.get("field"), kind=kind, skills=skills)
        if pick:
            log(f"[{dev.name}] {pick['why']}")
            st["last_why"] = ""
            return pick
        if why != st.get("last_why"):
            st["last_why"] = why
            log(f"[{dev.name}] 收圖模式（目標 {cls}）：這一發不拖，照智慧戰術：{why}")
        return None
    except Exception as e:
        try:
            log(f"[{getattr(dev, 'name', '?')}] 收圖模式出錯，這一發照智慧戰術：{type(e).__name__}: {e}")
        except Exception:
            pass
        return None
