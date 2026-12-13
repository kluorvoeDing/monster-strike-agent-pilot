"""
每一發要打什麼（2026-12-01）。全部的自動戰鬥共用這一份規則，不碰手機。

使用者規定：每一發都要有畫面上看得到的目標和依據。**不能用輪流角度、固定角度或盲射**，換名字也不行。
choose() 先用關卡設定的瞄準方式；那種目標看不到，才依序改用：最近的隊友 → 最近的小怪或 BOSS（直接撞）。
都看不到就回 (None, 原因)，呼叫端不出手。改用別的目標時，fallback 會寫明原因，日誌和紀錄都看得到。

球的位置一律要是這一回合看到的（呼叫端負責）；自己的球不知道在哪，就什麼都不能打。
"""
import json
import math
import os
import sys
from typing import Any, Callable, Dict, List, Optional, Tuple

from ms import ROOT as HERE
sys.path.insert(0, HERE)

AIMS = ("ally", "slot", "lucifer", "route", "combo", "smart")
AIM_NAME = {"ally": "最近隊友", "slot": "指定格", "lucifer": "路西法優先", "route": "自動選路線", "combo": "撞兩個隊友",
            "smart": "智慧戰術"}
MIN_DIST = 0.02              # 太近（兩顆球疊在一起）方向沒有意義（佔畫面高）


def normalize_aim(v: Any) -> Tuple[str, str]:
    """關卡檔的瞄準方式 →（合法的瞄準方式, 有改的話說明）。輪流角度已經移除，舊設定一律改成最近隊友。"""
    if v in AIMS:
        return v, ""
    if v == "rotate":
        return "ally", "輪流角度已移除，改用最近隊友"
    return "ally", "" if v is None else f"不認得的瞄準方式「{v}」，改用最近隊友"


def direction(me: Tuple[float, float], tgt: Tuple[float, float], aspect: float) -> Optional[float]:
    """自己 → 目標的畫面角度（0＝右、90＝正上）；疊在一起回 None。"""
    vx, vy = (tgt[0] - me[0]) * aspect, tgt[1] - me[1]
    return math.degrees(math.atan2(-vy, vx)) % 360 if math.hypot(vx, vy) >= MIN_DIST else None


def nearest_ally(me: int, balls: Dict[int, Any], aspect: float) -> Optional[int]:
    """choose 的退路「最近隊友」是第幾顆；疊在一起（方向沒有意義）的不算，沒有就回 None。smart 比較這條退路撞幾次傷害壁時也用它。"""
    pos = balls[me]
    near = lambda q: math.hypot((q[0] - pos[0]) * aspect, q[1] - pos[1])
    return min((n for n, b in balls.items() if n != me and direction(pos, b, aspect) is not None), key=lambda n: near(balls[n]), default=None)


def choose(me: Optional[int], balls: Dict[int, Any], aim: str, aspect: float, enemies: Any = (),
           aim_slot: int = 3, lucifers: Any = (), route: Optional[Callable[[], Tuple[Optional[Dict[str, Any]], str]]] = None,
           combo: Optional[Callable[[], Tuple[Optional[Dict[str, Any]], str]]] = None,
           smart: Optional[Callable[[], Tuple[Optional[Dict[str, Any]], str]]] = None,
           ) -> Tuple[Optional[Dict[str, Any]], str]:
    """回 ({deg, kind, target, why, fallback, route}, "")，或 (None, 為什麼不出手)。
    balls：{第幾顆: (x, y, …)}，只放這一回合看到的。enemies：畫面上的敵人，或回傳敵人的函式（用到才算）。
    route：aim＝route 時用來算路線，回 (路線, 不能用的原因)。combo：aim＝combo 時找會撞到 2 顆以上隊友的方向（plan_combo）。
    smart：aim＝smart 時看盤面自動選打法（smart.plan_smart，回 {deg, mode, why, path, …}）；沒給（刷羈絆）就照樣退回最近隊友。
    下面的退路（最近隊友／最近敵人）自己不看傷害壁，由 smart 先比過：關卡有 dw_damage 時 smart 會給看過傷害壁的備用線（mode dw_safe）；
    有傷害壁、沒有 dw_damage 時，撞兩個隊友的線因為撞傷害壁被否決、而最近隊友撞得更多次，smart 會把被否決的那條給出來（smart.decide 的 give_up）。"""
    if me is None:
        return None, "不確定輪到哪一顆"
    if me not in balls:
        return None, f"找不到自己的球（第 {me} 顆）"
    pos = (balls[me][0], balls[me][1])
    near = lambda q: math.hypot((q[0] - pos[0]) * aspect, q[1] - pos[1])
    allies = {n: direction(pos, b, aspect) for n, b in balls.items() if n != me}
    allies = {n: d for n, d in allies.items() if d is not None}
    why: List[str] = []

    def hit(n: int, label: str) -> Dict[str, Any]:
        return {"deg": allies[n], "kind": "ally", "target": n, "why": f"第 {me} 顆→第 {n} 顆（{label}）"}

    got: Optional[Dict[str, Any]] = None
    if aim == "route":
        best, reason = route() if route else (None, "這個模式還不能用")
        if best:
            got = {"deg": best["deg"], "kind": "route", "target": None, "why": f"第 {me} 顆 自動選路線", "route": best}
        else:
            why.append(f"自動選路線不能用：{reason}")
    elif aim == "combo":
        best, reason = combo() if combo else (None, "這個模式還不能用")
        if best:
            got = {"deg": best["deg"], "kind": "combo", "target": best["allies"],
                   "why": f"第 {me} 顆→經過第 {'、'.join(map(str, best['allies']))} 顆隊友（撞兩個隊友{ {'long': '，路線較長', 'bounce': '，碰敵人反彈後'}.get(best.get('tier'), '') }）", "route": best}
        else:
            why.append(f"撞兩個隊友找不到方向：{reason}")
    elif aim == "smart":
        best, reason = smart() if smart else (None, "這個模式還不能用")
        if best:
            got = {"deg": best["deg"], "kind": "smart", "target": best.get("target"),
                   "why": f"第 {me} 顆 智慧戰術［{best.get('mode', '')}］：{best.get('why', '')}", "route": best}
        else:
            why.append(f"智慧戰術沒有穩健的路線：{reason}")
    elif aim == "slot":
        if aim_slot in allies:
            got = hit(aim_slot, "指定格")
        elif aim_slot == me:
            why.append("指定格就是自己")
        else:
            why.append(f"指定的第 {aim_slot} 顆看不到")
    elif aim == "lucifer":
        luc = [n for n in allies if n in set(lucifers or ())]
        if luc:
            got = hit(min(luc, key=lambda n: near(balls[n])), "最近的路西法")
        else:
            why.append("看不到別的路西法")
    if not got and allies:
        got = hit(nearest_ally(me, balls, aspect), "最近隊友")
    if not got:
        why.append("看不到隊友")
        try:
            seen = list(enemies() if callable(enemies) else enemies)
        except Exception as e:
            seen = []
            why.append(f"敵人辨識失敗（{type(e).__name__}: {e}）")
        foes = [(e, direction(pos, (e["x"], e["y"]), aspect)) for e in seen]
        foes = [(e, d) for e, d in foes if d is not None]
        if foes:
            e, d = min(foes, key=lambda f: near((f[0]["x"], f[0]["y"])))
            name = "BOSS" if e.get("boss") else "小怪"
            got = {"deg": d, "kind": "boss" if e.get("boss") else "enemy", "target": [e["x"], e["y"]],
                   "why": f"第 {me} 顆→最近的{name}"}
        else:
            return None, "；".join(why + ["也看不到敵人"])
    got.setdefault("route", None)
    got["fallback"] = "；".join(why)
    if not math.isfinite(got["deg"]):
        return None, "算出來的方向不是數字"
    return got, ""


def plan_route(dev: Any, stage: Dict[str, Any], me: int, balls: Dict[int, Any]) -> Tuple[Optional[Dict[str, Any]], str]:
    """自動選路線：回 (路線, "")；不能用就回 (None, 原因)。單人和連線共用。
    只用在量過牆的裝置（bond_devices 的 field）。反射／貫通沒標明就兩種各算一半。"""
    from ms.battle import view as V
    from ms.battle import planner as RP
    from ms.battle import terrain as TR
    field = dev.profile.get("field")
    if not field:
        return None, "這台還沒量過牆的位置"
    if me not in balls:
        return None, "這一回合還沒看到自己的球"
    try:
        es = V.targets(dev.last_png, dev.rect, stage.get("id", ""))
        if not es:
            return None, "畫面上找不到敵人"
        rt = stage.get("route") or {}
        kind = (rt.get("kinds") or [""] * 4)[me - 1]
        start = tuple(balls[me][:2])
        land = TR.complete(TR.find(V.load(dev.last_png, dev.rect)), stage.get("id", ""))       # 方塊、傳送洞、弱點板；不知道球有沒有反傳送，碰到洞就當成到此為止
        got = RP.plan(start, [tuple(b[:2]) for n, b in balls.items() if n != me], es, kind,
                      dev.aspect(), rt.get("focus") or "balance", field=field, land=land)
        if not got or not all(math.isfinite(got[0][k]) for k in ("deg", "score")) or got[0]["score"] <= 0:
            return None, "算不出路線"
        best = dict(got[0], kind=kind, others=got[1:], targets=es, me=me,
                    path=RP.trace(start, got[0]["deg"], es, "pierce" if kind == "pierce" else "bounce", dev.aspect(), field=field, land=land))
        json.dumps(best, allow_nan=False)           # 要寫進紀錄和狀態檔：轉不成 JSON 的就不用
        return best, ""
    except Exception as e:
        return None, f"計算失敗（{type(e).__name__}: {e}）"


def account_code(account: str) -> str:
    """「1 羈絆主力/A28 (010160767)」→「A28」；認不出回空字串。"""
    import re
    m = re.search(r"/([AB]\d+)\b", account or "")
    return m.group(1) if m else ""


def ball_kind(stage: Dict[str, Any], me: int, account: str = "", helper: str = "") -> Tuple[str, Tuple[str, ...]]:
    """這顆球的球型（pierce／bounce／""＝不知道）和能力（代碼見 ms/battle/skills.py：無視型 gravity／dw／warp／block／wall／fly，
    增益型 ms（舊代碼 mine）／super_ms／super_dw／super_gravity／super_warp；一律 skills.normalize 過，認不得的丟掉並警告一次）。
    關卡檔 ball_types 有這個帳號（看影片確認過的）就用帳號的球型和能力；沒有就用 route.kinds、route.skills（第 me 顆；
    單人和連線共用，連線的 me＝房間第幾顆；沒寫 route.skills＝沒有能力）。
    關卡檔有寫 team 時，ball_types 的鍵是「帳號/隊伍名稱」（例：A28/隊伍3），只寫帳號的那筆不用（那是別的隊伍）。
    helper＝這一場選幫手時讀到的球型（單人第 4 顆是幫手，2026-12-05）：第 4 顆沒有寫球型時才用；能力照關卡檔第 4 格（單人第 4 顆是幫手，關卡檔寫的能力不一定是這位幫手的）。"""
    from ms.battle import skills as SK
    key = account_code(account)
    if key and str(stage.get("team") or "").strip():       # 關卡指定隊伍時只認「帳號/隊伍」（2026-12-05 A28 改用隊伍 3 全反射，舊的 A28 球型是另一隊）
        key = f"{key}/{str(stage.get('team')).strip()}"
    # 離線工具直接讀關卡檔原始 JSON（沒經過 event.load_stage）：格式不對的部分當成沒寫，不會當掉（skills 由 SK.normalize_slots 警告一次）
    bts = stage.get("ball_types")
    bt = (bts.get(key) if isinstance(bts, dict) else None) or {}
    bt = bt if isinstance(bt, dict) else {}
    rt = stage.get("route") if isinstance(stage.get("route"), dict) else {}
    kinds = bt.get("kinds") or rt.get("kinds") or []
    kinds = kinds if isinstance(kinds, (list, tuple)) else []
    skills = SK.normalize_slots(bt.get("skills") if bt else rt.get("skills"))
    kind = kinds[me - 1] if 0 < me <= len(kinds) else ""
    if me == 4 and kind not in ("pierce", "bounce") and helper in ("pierce", "bounce"):
        kind = helper
    sk = skills[me - 1] if 0 < me <= len(skills) else []
    return (kind if kind in ("pierce", "bounce") else ""), SK.normalize(sk)


def plan_combo(dev: Any, stage: Dict[str, Any], me: int, balls: Dict[int, Any], account: str = "",
               helper: str = "") -> Tuple[Optional[Dict[str, Any]], str]:
    """撞兩個隊友：回 ({deg, allies, margin, reach, kind, path, …}, "")；找不到回 (None, 原因)。
    只算路線開頭（route_planner.combo），反射球先算到第一隻看得到的敵人為止，找不到才算碰敵人反彈後（tier＝bounce）。只用在量過牆的裝置。"""
    from ms.battle import view as V
    from ms.battle import planner as RP
    from ms.battle import terrain as TR
    field = dev.profile.get("field")
    if not field:
        return None, "這台還沒量過牆的位置"
    if me not in balls:
        return None, "這一回合還沒看到自己的球"
    allies = {n: (b[0], b[1]) for n, b in balls.items() if n != me}
    if len(allies) < 2:
        return None, "看到的隊友不到 2 顆"
    try:
        es = V.targets(dev.last_png, dev.rect, stage.get("id", ""))
        land = TR.complete(TR.find(V.load(dev.last_png, dev.rect)), stage.get("id", ""))
        kind, skills = ball_kind(stage, me, account, helper)
        start = (balls[me][0], balls[me][1])
        best = RP.combo(start, allies, es, kind, dev.aspect(), field=field, land=land, skills=skills)
        if not best:
            return None, "沒有前後 1 度都會經過 2 顆隊友的方向"
        best = dict(best, kind=kind or "unknown", me=me, targets=es,
                    path=combo_path(start, best, es, dev.aspect(), field, land, skills))
        json.dumps(best, allow_nan=False)
        return best, ""
    except Exception as e:
        return None, f"計算失敗（{type(e).__name__}: {e}）"


def combo_path(start: Tuple[float, float], best: Dict[str, Any], es: List[Dict[str, Any]], aspect: float,
               field: Any, land: Any, skills: Any) -> List[Tuple[float, float]]:
    """planner.combo 的結果 → 指揮艙畫的線（只畫到碰到最後一顆隊友再多 60u）。plan_combo 和 smart 共用。"""
    from ms.battle import planner as RP
    return RP.trace(start, best["deg"], es if best.get("tier") == "bounce" else [],
                    "bounce" if best.get("tier") == "bounce" else "pierce", aspect, max_hits=30,
                    field=field, path_u=best["reach"] + 60, land=land, skills=skills)
