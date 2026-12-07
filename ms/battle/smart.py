"""
智慧戰術（aim="smart"，2026-12-07）：看當下這張截圖的盤面，自動決定這一發要「撞兩個隊友」、「清小怪」、
「貫通刷弱點」、「反射卡點」還是安全退回。純計算，不碰手機。

使用者規定（AGENTS.md）：每一發都要有畫面依據，不能盲射、不能輪流角度。這裡採用的每一條路線都來自對當下截圖的模擬
（planner.combo／planner.plan）；全部沒有穩健的解就回 (None, 原因)，由 tactics.choose 走既有的安全退路（最近隊友 → 最近敵人 → 不射）。

分層：
- decide(targets, land, kind, skills, me, balls, field, aspect)：拿到盤面之後的純決策（不需要裝置，測試和抽檢圖直接呼叫）。
- scene(a, stage)：一張 view.load 的陣列 → (targets, land)。ONNX 只跑一次（view.detect_board(a, DET_CONF)），同一份結果給
  view.targets（targets_in）和 terrain.find_universal（固定盤面＋ONNX 通用地形）。
- plan_smart(dev, stage, me, balls, account, helper)：取畫面、取 field、取球型，組起來呼叫 decide。回傳慣例和 tactics.plan_combo 一樣。

情境（mode）：
- 小怪波（盤面沒有 BOSS）：combo（撞 ≥2 隊友）→ clear_balance（清怪＋帶隊友的穩健線）→ 無解。
- BOSS 戰＋貫通：pierce_weakpoint（穿弱點）→ pierce_boss（打 BOSS 本體＋帶隊友）→ combo → 無解。
- BOSS 戰＋反射：bounce_pin（卡 BOSS／弱點側，平均碰 BOSS ≥ PIN_BOSS_MIN，25 百分位也要成立）→ combo → 無解
  （沒有穩健卡點就不硬賭針孔反射；把小怪打很多下不算卡點：小怪常一擊就死、球直接穿過）。
- BOSS 戰＋球型未知：combo → unknown_balance（貫通、反射「各自」都要過門檻）→ 無解。
- 小怪波＋球型未知：combo → clear_balance（貫通、反射各自都要過門檻）→ 無解。
plan 來的路線（clear_balance／pierce_*／bounce_pin／unknown_balance）畫出的 path 退化（總長太短、或每段平均不到球半徑＝卡在原地鋸齒）
就不採用，換下一個候選。球型未知時畫的是反射的路線（貫通的另外檢查不退化）。
標稱線一致性：選中的方向零誤差重跑（nominal，路程＝畫出的線長），必須真的碰到 why 主張的目標——BOSS 戰的 unknown_balance／pierce_boss
碰 BOSS、bounce_pin 碰卡點那隻 BOSS、pierce_weakpoint 球心進弱點 WP_R、clear_balance 碰任一敵人；球型未知時貫通、反射兩條都要碰到。
不成立就換下一個候選（誤差平均夠、但畫出的那條線打不到的方向不用）；結果多一個 nominal 欄位，why 寫明標稱線碰幾下。
門檻都是暫定值（沒有實測），集中在下面。
"""
import json
import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

# ---------- 門檻（暫定，沒有實測） ----------
WP_PIERCE_MIN = 0.6         # 貫通刷弱點：平均弱點命中次數（plan 的 wp_hits）至少這麼多才採用 pierce_weakpoint
PIN_HITS_MIN = 2.5          # 反射卡點：同一隻敵人平均命中次數（plan 的 best_hits）至少這麼多
PIN_WP_MIN = 0.7            # 反射卡點：或平均弱點命中次數（wp_hits）至少這麼多
PIN_REACH_MIN = 0.8         # 反射卡點：而且碰到敵人的機率（plan 的 reach）至少這麼多
BOSS_HITS_MIN = 1.0         # pierce_boss／unknown_balance：平均碰 BOSS 次數（plan 的 boss）至少這麼多
BOSS_REACH_MIN = 0.8        # pierce_boss／unknown_balance：碰到敵人的機率至少這麼多
CLEAR_HITS_MIN = 1.0        # clear_balance：平均碰敵人次數（plan 的 hits）至少這麼多
CLEAR_REACH_MIN = 0.8       # clear_balance：碰到敵人的機率至少這麼多
# 2026-12-07 抽檢圖修正：
PIN_BOSS_MIN = 2.0          # 反射卡點：平均碰 BOSS 次數（plan 的 boss）至少這麼多（卡的必須是 BOSS）
# 25 百分位（plan(robust=True) 的 p25_*：這個方向前後 1 度＋角度／敵人位置誤差的模擬，最差的四分之一）下仍要成立。
# 取值：卡點的定義是「同一個 BOSS 打 2 下以上」，所以 p25_boss 也要 ≥2（抽檢圖：lib_boss_val_004909_003 第 2 顆 5° 的 p25_boss 5、
# 175404_002 第 2 顆 303° 平均 3.1 但 p25 只有 1＝四條有一條只碰 1 下）。清怪線的定義是「碰得到敵人」，p25_hits ≥1＝差 1 度、
# 敵人位置差一點，四條裡也有三條以上碰得到（reach 只看正中間的方向，這條多看前後 1 度）。
PIN_P25_BOSS_MIN = 2.0
CLEAR_P25_HITS_MIN = 1.0
PATH_MIN_U = 160.0          # 畫出的路線總長（u）少於這個＝退化（球幾乎沒離開原地；兩顆球直徑）
PLAN_TOP = 6                # 從 plan 拿幾個候選（前面的不穩或路線退化時往後找）
# 標稱線一致性（2026-12-07）：選中的方向、零誤差重跑 planner._simulate，路程＝畫出的線的總長＋這麼多（u；trace 把轉折點
# 四捨五入到 4 位小數，最後一個接觸點差不到 0.1u，加 1u 免得剛好算不到；遠小於球半徑，不會多算到畫面上沒碰到的東西）。
NOMINAL_SLACK_U = 1.0

MODES = ("combo", "clear_balance", "pierce_weakpoint", "pierce_boss", "bounce_pin", "unknown_balance")
KIND_ZH = {"pierce": "貫通", "bounce": "反射", "": "球型未知"}
TIER_ZH = {"short": "路線開頭", "long": "貫通延長到 1200u", "bounce": "碰敵人反彈後"}


def det_conf() -> Dict[str, float]:
    """smart 每一發唯一一次 ONNX 推論用的門檻：terrain.ONNX_CONF（通用地形）＋ view.ONNX_TARGETS_CONF（BOSS 候選）。
    每一類都 <= 兩邊各自原本用的門檻，兩邊再各自事後篩選，所以結果和各自單獨呼叫 detect_board 完全一樣。"""
    from ms.battle import terrain as TR
    from ms.battle import view as V
    out = dict(TR.ONNX_CONF)
    for k, v in V.ONNX_TARGETS_CONF.items():      # 兩邊都有的類別（boss：BOSS 候選＋弱點宿主框）取較寬的
        out[k] = min(v, out.get(k, v))
    return out


def targets_in(a: Any, stage: str, det: Any = None) -> List[Dict[str, Any]]:
    """view.targets 吃陣列的版本（直接呼叫 view.targets，不另外複製邏輯）。det：同一張圖的 detect_board 結果（見 det_conf）。"""
    from ms.battle import view as V
    return V.targets(a, None, stage, det=det)


def scene(a: Any, stage: str = "", balls: Any = None) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """一張 view.load 的陣列（寬 750）→ (targets, land)。land 是 terrain.find_universal（MS_USE_ONNX=0 時新鍵是空的）。
    ONNX 只推論一次：view.detect_board(a, det_conf()) 的結果同時給 targets 和 find_universal
    （MS_USE_ONNX=0 時 detect_board 直接回空結果、不推論）。
    balls：這一回合我方的球（{第幾顆: (x, y, …)}，遊戲座標）；給 find_universal 擋掉球身上特效認成的傳送洞（None＝不擋）。"""
    from ms.battle import terrain as TR
    from ms.battle import view as V
    det = V.detect_board(a, det_conf())
    return targets_in(a, stage, det), TR.find_universal(a, stage, det=det, balls=balls)


def _r(v: Any, n: int = 2) -> float:
    return round(float(v), n)


def _land_note(land: Dict[str, Any], skills: Sequence[str]) -> str:
    """模擬有算進去／沒算進去的地形，寫進 why。"""
    out: List[str] = []
    g = len(land.get("gravities") or ())
    if g:
        out.append(f"重力護罩 {g} 個" + ("（有反重力，不算）" if "gravity" in skills else "已算進路程"))
    m = len(land.get("move_panels") or ())
    if m:
        out.append(f"移動板 {m} 個沒有模擬，路線經過會不準")
    return "；".join(out)


def _plan_path(start: Tuple[float, float], deg: float, targets: List[Dict[str, Any]], kind: str, aspect: float,
               field: Sequence[float], land: Dict[str, Any], skills: Sequence[str]) -> List[Tuple[float, float]]:
    """plan 選出的方向 → 指揮艙畫的線（和 tactics.plan_route 一樣，另外把重力護罩算進去）。球型未知時畫反射的。"""
    from ms.battle import planner as RP
    return RP.trace(start, deg, targets, "pierce" if kind == "pierce" else "bounce", aspect, field=field, land=land,
                    skills=skills, gravities=RP.land_extra(land, skills)[0])


def path_len(path: Sequence[Tuple[float, float]], aspect: float) -> float:
    """畫出的路線（遊戲座標）總長，單位 u。"""
    from ms.battle import planner as RP
    pts = [RP.to_u(x, y, aspect) for x, y in path]
    return sum(math.dist(p, q) for p, q in zip(pts, pts[1:]))


def degenerate(path: Sequence[Tuple[float, float]], aspect: float) -> str:
    """路線退化（卡在原地）就回原因，正常回 ""：總長 < PATH_MIN_U，或 4 段以上而每段平均不到球半徑（牆和敵人框之間的窄縫裡鋸齒）。"""
    from ms.battle import planner as RP
    n = len(path) - 1
    if n < 1:
        return "路線只有起點"
    L = path_len(path, aspect)
    if L < PATH_MIN_U:
        return f"畫出的路線總長只有 {L:.0f}u（<{PATH_MIN_U:g}u），球幾乎沒離開原地"
    if n >= 4 and L / n < RP.BALL_R:
        return f"畫出的路線 {n} 段平均只有 {L / n:.0f}u（<球半徑 {RP.BALL_R:g}u），在窄縫裡鋸齒"
    return ""


def nominal(start: Tuple[float, float], deg: float, targets: List[Dict[str, Any]], kind: str, aspect: float,
            field: Sequence[float], land: Dict[str, Any], skills: Sequence[str],
            path: Sequence[Tuple[float, float]]) -> Dict[str, Any]:
    """標稱線（這個方向、零誤差）實際碰到什麼。重用 planner._simulate（per=1、角度／位置／大小誤差全 0），其他輸入和 planner.plan
    完全一樣（起點夾進牆內、方塊／洞／弱點板／轉送牆／弱點）；路程＝畫出的這條線（_plan_path）的幾何總長＋NOMINAL_SLACK_U，
    所以只算畫面上那條線上的碰撞（trace 最多 6 段，模擬不會算到畫出的線之後）。kind：pierce／bounce（球型未知時兩種各呼叫一次）。
    重力護罩**不再傳**：它只影響路程怎麼扣、不改方向，畫出的線已經停在重力扣完的地方；路程給的是幾何長度，再扣一次重力會比畫的線
    先停（kemono_boss1 第 3 顆 61°：畫的線離弱點 35u，帶重力重跑卻算 0 下）。
    回 {hits（碰敵人次數）, boss（碰 BOSS 次數）, wp（弱點命中次數）, per（每隻敵人的碰撞次數，和 targets 同順序）}，全是 Python 數字。"""
    import numpy as np
    from ms.battle import planner as RP
    box = RP.bounds(aspect, field)
    sx, sy = RP.to_u(*start, aspect)
    st = (min(max(sx, box[0]), box[1]), min(max(sy, box[2]), box[3]))
    boxes = [RP.box_of(e, aspect) for e in targets]
    isb = np.array([bool(e.get("boss")) for e in targets], bool)
    blocks, holes, panels = RP.land_of(land, skills)
    wv = RP.land_extra(land, skills)[1]
    r = RP._simulate(st, np.array([float(deg)]), 1, boxes, kind, box, path_len(path, aspect) + NOMINAL_SLACK_U,
                     np.random.default_rng(0), dict(deg=0.0, pos=0.0, r=0.0), [], blocks, holes, panels,
                     RP.gates_of(land, skills), (), wv, isb)
    per = [int(round(float(h))) for h in r[0][0]]
    return {"hits": int(sum(per)), "boss": int(sum(h for h, b in zip(per, isb) if b)), "wp": int(round(float(r[7][0]))), "per": per}


CLAIM_ZH = {"boss": "BOSS", "pin": "卡點的那隻 BOSS", "wp": "弱點", "enemy": "敵人"}


def nom_count(nom: Dict[str, Any], claim: str, p: Dict[str, Any]) -> int:
    """nominal() 的結果裡，why 主張的目標被碰幾下（claim 見 decide 的 first_ok）。"""
    if claim == "pin":
        b = int(p.get("best_boss", -1))
        return nom["per"][b] if 0 <= b < len(nom["per"]) else 0
    return int(nom[{"boss": "boss", "wp": "wp", "enemy": "hits"}[claim]])


def nom_text(p: Dict[str, Any]) -> str:
    """寫進 why：畫出的線（零誤差）碰到主張的目標幾下；球型未知時兩種各寫。"""
    nm = p.get("nominal")
    if not nm:
        return ""
    bk = nm["by_kind"]
    s = "／".join((f"{KIND_ZH[k]} " if len(bk) > 1 else "") + f"{nom_count(v, nm['claim'], p)} 下" for k, v in bk.items())
    two = "貫通、反射兩條標稱線都碰到；指揮艙畫的是反射那條" if len(bk) > 1 else "畫出的就是這條"
    return f"；標稱線（{p['deg']:.0f}°、零誤差）碰 {CLAIM_ZH[nm['claim']]}：{s}（{two}）"


def _plan(start, allies, targets, kind, aspect, focus, field, land, skills) -> List[Dict[str, Any]]:
    from ms.battle import planner as RP
    got = RP.plan(start, allies, targets, kind, aspect, focus, field=field, land=land, skills=skills, robust=True, top=PLAN_TOP)
    return [g for g in got if all(math.isfinite(g[k]) for k in ("deg", "score")) and g["score"] > 0]


def _combo(start, allies_d, targets, kind, aspect, field, land, skills) -> Optional[Dict[str, Any]]:
    from ms.battle import planner as RP
    from ms.battle import tactics as TC
    if len(allies_d) < 2:
        return None
    best = RP.combo(start, allies_d, targets, kind, aspect, field=field, land=land, skills=skills)
    if not best:
        return None
    return dict(best, path=TC.combo_path(start, best, targets, aspect, field, land, skills))


def _stats(p: Dict[str, Any]) -> str:
    s = f"預計碰敵人 {p['hits']:.1f} 次"
    if p.get("boss", 0) >= 0.1:
        s += f"（BOSS {p['boss']:.1f}）"
    if "wp_hits" in p:
        s += f"、刷弱點 {p['wp_hits']:.2f} 次"
    if p.get("best_hits", 0) >= 2:
        s += f"、同一隻最多 {p['best_hits']:.1f} 次"
    s += f"、經過隊友 {p['allies']:.1f} 顆、碰到敵人機率 {p['reach']:.0%}"
    if "p25_hits" in p:
        s += f"、最差四分之一 碰敵人 {p['p25_hits']:.0f}／BOSS {p.get('p25_boss', 0.0):.0f} 次"
    bk = p.get("by_kind")
    if bk:
        s += "、" + "／".join(f"{KIND_ZH[k]}時碰敵人 {v['hits']:.1f}（BOSS {v['boss']:.1f}、機率 {v['reach']:.0%}）" for k, v in bk.items())
    return s


def decide(targets: List[Dict[str, Any]], land: Optional[Dict[str, Any]], kind: str, skills: Sequence[str], me: int,
           balls: Dict[int, Any], field: Sequence[float], aspect: float) -> Tuple[Optional[Dict[str, Any]], str]:
    """拿到盤面之後的純決策。
    targets：view.targets 格式（遊戲座標，BOSS 有 boss=True）；land：terrain.find_universal 的結果（像素＝u）；
    kind：pierce／bounce／""（不知道）；skills：tactics.ball_kind 的能力；me：第幾顆；balls：{第幾顆: (x, y, …)}（遊戲座標、球心）；
    field：裝置量過的牆（devices.PROFILES[...]["field"]）；aspect：遊戲畫面寬/高。
    回 ({deg, mode, why, path, kind, me, targets, target, others, …}, "")，或 (None, 為什麼沒有穩健的路線)。
    plan 來的模式另外帶 planner.plan(robust=True) 的 p25_hits／p25_boss／p25_score／best_boss／best_boss_hits（球型未知再加 by_kind）。"""
    land = land or {}
    if me not in balls:
        return None, "這一回合還沒看到自己的球"
    if not field:
        return None, "這台還沒量過牆的位置"
    kind = kind if kind in ("pierce", "bounce") else ""
    start = (float(balls[me][0]), float(balls[me][1]))
    allies_d = {n: (float(b[0]), float(b[1])) for n, b in balls.items() if n != me}
    allies = list(allies_d.values())
    targets = list(targets or ())
    boss = any(e.get("boss") for e in targets)
    wps = land.get("weakpoints") or []
    tried: List[str] = []           # 沒採用的層和原因，寫進 why
    note = _land_note(land, skills)
    head = f"{'BOSS 戰' if boss else '小怪波'}（{KIND_ZH[kind]}）"

    def done(mode: str, p: Dict[str, Any], why: str, path: List[Tuple[float, float]], target: Any = None,
             others: Sequence[Dict[str, Any]] = ()) -> Tuple[Optional[Dict[str, Any]], str]:
        text = f"{head}：{'；'.join(tried) + '；' if tried else ''}{why}{nom_text(p)}" + (f"（{note}）" if note else "")
        out = dict(p, mode=mode, why=text, path=path, kind=kind or "unknown", me=me, targets=targets, target=target,
                   others=list(others), wps=list(wps), hits=p.get("hits", 0.0), boss=p.get("boss", 0.0))
        if not math.isfinite(out["deg"]):
            return None, "算出來的方向不是數字"
        try:
            json.dumps(out, allow_nan=False)        # 要寫進紀錄和狀態檔：轉不成 JSON 的就不用
        except (TypeError, ValueError) as e:
            return None, f"結果轉不成紀錄（{e}）"
        return out, ""

    def try_combo(prefix: str) -> Optional[Tuple[Optional[Dict[str, Any]], str]]:
        c = _combo(start, allies_d, targets, kind, aspect, field, land, skills)
        if not c:
            tried.append("撞兩個隊友找不到前後 1 度都穩的方向" if len(allies_d) >= 2 else "看到的隊友不到 2 顆，不能撞兩個")
            return None
        who = "、".join(map(str, c["allies"]))
        return done("combo", c, f"{prefix}撞第 {who} 顆隊友觸發友情，{c['deg']:.1f}°（{TIER_ZH.get(c.get('tier'), '')}，"
                                f"離碰不到還有 {c['margin']:.0f}u，{c['reach']:.0f}u 內撞到）", c["path"], target=list(c["allies"]))

    def fmt(p: Dict[str, Any]) -> str:
        return f"{p['deg']:.0f}°，{_stats(p)}"

    def first_ok(ok: List[Dict[str, Any]], claim: str) -> Tuple[Optional[Dict[str, Any]], List[Tuple[float, float]], List[Dict[str, Any]]]:
        """門檻都過的候選裡，第一個「畫出的路線不退化、標稱線也真的碰到 why 主張的目標」的 → (候選＋nominal 欄位, path, 其他過門檻的)。
        球型未知時貫通、反射兩條線都要不退化、標稱線都要碰到（不知道實際是哪一種）；path 畫的是反射的。
        claim：boss（碰到任一 BOSS）／pin（碰到 best_boss 那一隻）／wp（貫通球心進到弱點 WP_R）／enemy（碰到任一敵人）。"""
        bad: List[str] = []
        miss: List[str] = []
        for p in ok:
            path = _plan_path(start, p["deg"], targets, kind, aspect, field, land, skills)
            paths = {kind or "bounce": path}
            why = degenerate(path, aspect)
            if not why and not kind:
                paths["pierce"] = _plan_path(start, p["deg"], targets, "pierce", aspect, field, land, skills)
                why = degenerate(paths["pierce"], aspect)
                why = f"貫通時{why}" if why else ""
            if why:
                bad.append(f"{p['deg']:.0f}° {why}")
                continue
            nom = {k: nominal(start, p["deg"], targets, k, aspect, field, land, skills, paths[k]) for k in sorted(paths)}
            got = {k: nom_count(v, claim, p) for k, v in nom.items()}
            if not all(c >= 1 for c in got.values()):
                miss.append(f"{p['deg']:.0f}°（" + "／".join(f"{KIND_ZH[k]} {c} 下" for k, c in got.items()) + "）")
                continue
            if bad:
                tried.append("路線退化不用：" + "、".join(bad))
            if miss:
                tried.append(f"畫出的線（零誤差）沒碰到 {CLAIM_ZH[claim]} 不用：" + "、".join(miss))
            return dict(p, nominal=dict(claim=claim, by_kind=nom)), path, [q for q in ok if q is not p]
        if bad:
            tried.append("路線退化不用：" + "、".join(bad))
        if miss:
            tried.append(f"畫出的線（零誤差）沒碰到 {CLAIM_ZH[claim]} 不用：" + "、".join(miss))
        return None, [], []

    def both_kinds(p: Dict[str, Any], key: str, mn: float, reach: float) -> bool:
        """球型未知：貫通、反射各自都要過同樣的門檻（只有一半打得到就是矛盾的線）。球型已知時不看。"""
        bk = p.get("by_kind")
        if kind or not bk:
            return True
        return all(v[key] >= mn and v["reach"] >= reach for v in bk.values())

    unknown_note = "（球型未知：貫通、反射各自都過門檻，兩種的標稱線也都要碰到目標；畫的是反射的路線）" if not kind else ""

    # ---------- 小怪波 ----------
    if not boss:
        got = try_combo("小怪清場：")
        if got:
            return got
        ps = _plan(start, allies, targets, kind, aspect, "balance", field, land, skills) if targets else []
        ok = [p for p in ps if p["reach"] >= CLEAR_REACH_MIN and p["hits"] >= CLEAR_HITS_MIN
              and p.get("p25_hits", 0.0) >= CLEAR_P25_HITS_MIN and both_kinds(p, "hits", CLEAR_HITS_MIN, CLEAR_REACH_MIN)]
        p, path, others = first_ok(ok, "enemy")
        if p:
            return done("clear_balance", p, f"清怪＋帶隊友的穩健線 {fmt(p)}{unknown_note}"
                        f"（門檻：碰敵人 ≥{CLEAR_HITS_MIN:g} 次、機率 ≥{CLEAR_REACH_MIN:.0%}、最差四分之一 ≥{CLEAR_P25_HITS_MIN:g} 次）",
                        path, others=others)
        tried.append("清怪線不夠穩" + (f"（最好的 {fmt(ps[0])}）" if ps else "（畫面上沒有敵人）" if not targets else "（算不出路線）"))
        return None, head + "：" + "；".join(tried)

    # ---------- BOSS 戰＋貫通 ----------
    if kind == "pierce":
        if wps:
            ps = _plan(start, allies, targets, kind, aspect, "weakpoint", field, land, skills)
            ok = [p for p in ps if p.get("wp_hits", 0.0) >= WP_PIERCE_MIN]
            p, path, others = first_ok(ok, "wp")
            if p:
                return done("pierce_weakpoint", p, f"貫通穿弱點（看到弱點 {len(wps)} 個）{fmt(p)}（門檻：刷弱點 ≥{WP_PIERCE_MIN:g} 次）",
                            path, others=others)
            tried.append("穿弱點線過門檻的都不能用（原因見前面）" if ok else
                         f"穿弱點線刷不夠（最好 {max((p.get('wp_hits', 0.0) for p in ps), default=0.0):.2f} 次＜{WP_PIERCE_MIN:g}）")
        else:
            tried.append("沒看到弱點")
        ps = _plan(start, allies, targets, kind, aspect, "balance", field, land, skills)
        ok = [p for p in ps if p["boss"] >= BOSS_HITS_MIN and p["reach"] >= BOSS_REACH_MIN]
        p, path, others = first_ok(ok, "boss")
        if p:
            return done("pierce_boss", p, f"貫通打 BOSS 本體＋帶隊友 {fmt(p)}"
                        f"（門檻：BOSS ≥{BOSS_HITS_MIN:g} 次、機率 ≥{BOSS_REACH_MIN:.0%}）", path, others=others)
        tried.append("BOSS 本體線不夠穩" + (f"（最好的 {fmt(ps[0])}）" if ps else ""))
        got = try_combo("改")
        return got if got else (None, head + "：" + "；".join(tried))

    # ---------- BOSS 戰＋反射 ----------
    if kind == "bounce":
        ps = _plan(start, allies, targets, kind, aspect, "pin", field, land, skills)
        ok = [p for p in ps if p["reach"] >= PIN_REACH_MIN and p["boss"] >= PIN_BOSS_MIN
              and p.get("p25_boss", 0.0) >= PIN_P25_BOSS_MIN and p.get("best_boss", -1) >= 0
              and (p["best_boss_hits"] >= PIN_HITS_MIN or p.get("wp_hits", 0.0) >= PIN_WP_MIN)]
        p, path, others = first_ok(ok, "pin")
        if p:
            tgt = targets[p["best_boss"]]
            return done("bounce_pin", p, f"反射卡點（連打 BOSS，最多的那隻 {p['best_boss_hits']:.1f} 次）{fmt(p)}"
                        f"（門檻：BOSS ≥{PIN_BOSS_MIN:g} 次、同一隻 BOSS ≥{PIN_HITS_MIN:g} 次或弱點 ≥{PIN_WP_MIN:g} 次、"
                        f"機率 ≥{PIN_REACH_MIN:.0%}、最差四分之一 BOSS ≥{PIN_P25_BOSS_MIN:g} 次）",
                        path, target=[tgt.get("x"), tgt.get("y")], others=others)
        tried.append("沒有穩健的 BOSS 卡點，不賭針孔反射" + (f"（最好的 {fmt(ps[0])}）" if ps else ""))
        got = try_combo("改")
        return got if got else (None, head + "：" + "；".join(tried))

    # ---------- BOSS 戰＋球型未知：先撞兩個隊友，找不到才找兩種球型都過門檻的線 ----------
    got = try_combo("球型未知先找友情：")
    if got:
        return got
    ps = _plan(start, allies, targets, "", aspect, "balance", field, land, skills)
    ok = [p for p in ps if p["boss"] >= BOSS_HITS_MIN and p["reach"] >= BOSS_REACH_MIN
          and both_kinds(p, "boss", BOSS_HITS_MIN, BOSS_REACH_MIN)]
    p, path, others = first_ok(ok, "boss")
    if p:
        return done("unknown_balance", p, f"貫通、反射都打得到 BOSS 的線 {fmt(p)}{unknown_note}"
                    f"（門檻：BOSS ≥{BOSS_HITS_MIN:g} 次、機率 ≥{BOSS_REACH_MIN:.0%}，兩種球型各自都要過）", path, others=others)
    tried.append("兩種球型都打得到 BOSS 的線找不到" + (f"（最好的 {fmt(ps[0])}）" if ps else ""))
    return None, head + "：" + "；".join(tried)


def decide_image(a: Any, stage: str, me: int, balls: Dict[int, Any], kind: str = "", skills: Sequence[str] = (),
                 field: Optional[Sequence[float]] = None) -> Tuple[Optional[Dict[str, Any]], str]:
    """離線用：一張 view.load 的陣列直接決策（測試、抽檢圖）。field 沒給就用 iPhone 8 量過的；aspect＝陣列寬/高。"""
    from ms.core.devices import PROFILES
    targets, land = scene(a, stage, balls=balls)          # ONNX 一次
    return decide(targets, land, kind, skills, me, balls, field or PROFILES["iphone8"]["field"], a.shape[1] / a.shape[0])


def plan_smart(dev: Any, stage: Dict[str, Any], me: int, balls: Dict[int, Any], account: str = "",
               helper: str = "") -> Tuple[Optional[Dict[str, Any]], str]:
    """智慧戰術：回 ({deg, mode, why, path, …}, "")；沒有穩健的路線回 (None, 原因)，tactics.choose 會走安全退路。
    只用在量過牆的裝置（devices 的 field）。單人主迴圈（loop.py）用。"""
    from ms.battle import view as V
    from ms.battle import tactics as TC
    field = dev.profile.get("field")
    if not field:
        return None, "這台還沒量過牆的位置"
    if me not in balls:
        return None, "這一回合還沒看到自己的球"
    try:
        targets, land = scene(V.load(dev.last_png, dev.rect), stage.get("id", ""), balls=balls)
        kind, skills = TC.ball_kind(stage, me, account, helper)
        return decide(targets, land, kind, skills, me, balls, field, dev.aspect())
    except Exception as e:
        return None, f"計算失敗（{type(e).__name__}: {e}）"
