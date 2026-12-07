"""
智慧戰術（aim="smart"，2026-12-07）：看當下這張截圖的盤面，自動決定這一發要「撞兩個隊友」、「清小怪」、
「貫通刷弱點」、「反射卡點」還是安全退回。純計算，不碰手機。

使用者規定（AGENTS.md）：每一發都要有畫面依據，不能盲射、不能輪流角度。這裡採用的每一條路線都來自對當下截圖的模擬
（planner.combo／planner.plan）；全部沒有穩健的解就回 (None, 原因)，由 tactics.choose 走既有的安全退路（最近隊友 → 最近敵人 → 不射）。

分層：
- decide(targets, land, kind, skills, me, balls, field, aspect)：拿到盤面之後的純決策（不需要裝置，測試和抽檢圖直接呼叫）。
- scene(a, stage)：一張 view.load 的陣列 → (targets, land)。targets 和 view.targets 同一套（只是吃陣列、不重讀檔），
  land＝terrain.find_universal（固定盤面＋ONNX 通用地形）。
- plan_smart(dev, stage, me, balls, account, helper)：取畫面、取 field、取球型，組起來呼叫 decide。回傳慣例和 tactics.plan_combo 一樣。

情境（mode）：
- 小怪波（盤面沒有 BOSS）：combo（撞 ≥2 隊友）→ clear_balance（清怪＋帶隊友的穩健線）→ 無解。
- BOSS 戰＋貫通：pierce_weakpoint（穿弱點）→ pierce_boss（打 BOSS 本體＋帶隊友）→ combo → 無解。
- BOSS 戰＋反射：bounce_pin（穩健卡點／弱點側）→ combo → 無解（沒有穩健卡點就不硬賭針孔反射）。
- BOSS 戰＋球型未知：unknown_balance（貫通、反射各算一半都不差）→ combo → 無解。
- 小怪波＋球型未知：同小怪波（clear_balance 用貫通、反射各算一半）。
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

MODES = ("combo", "clear_balance", "pierce_weakpoint", "pierce_boss", "bounce_pin", "unknown_balance")
KIND_ZH = {"pierce": "貫通", "bounce": "反射", "": "球型未知"}
TIER_ZH = {"short": "路線開頭", "long": "貫通延長到 1200u", "bounce": "碰敵人反彈後"}


def targets_in(a: Any, stage: str) -> List[Dict[str, Any]]:
    """和 view.targets 同一套（小怪用血條；有 BOSS 樣板的關卡只用樣板，沒有才用 ONNX），只是直接吃 view.load 的陣列。
    **view.targets 改了這裡要跟著改**（view.targets 只吃檔名，這裡要讓同一張陣列給 targets 和 find_universal 共用）。"""
    from ms.battle import view as V
    es = V.enemies_in(a)
    if V.has_boss_templates(stage):
        b = V.find_boss(a, stage)
        return es + ([dict(b, boss=True)] if b else [])
    return es + V.onnx_bosses(a, es)


def scene(a: Any, stage: str = "") -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """一張 view.load 的陣列（寬 750）→ (targets, land)。land 是 terrain.find_universal（MS_USE_ONNX=0 時新鍵是空的）。
    ONNX：有 BOSS 樣板的關卡整個只跑一次（find_universal 裡）；沒有樣板的關卡 view.onnx_bosses 自己會再跑一次
    （它不收外面給的偵測結果，要共用得改 view.py）。"""
    from ms.battle import terrain as TR
    return targets_in(a, stage), TR.find_universal(a, stage)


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
    """plan 選出的方向 → 指揮艙畫的線（和 tactics.plan_route 一樣，另外把重力護罩算進去）。"""
    from ms.battle import planner as RP
    return RP.trace(start, deg, targets, "pierce" if kind == "pierce" else "bounce", aspect, field=field, land=land,
                    skills=skills, gravities=RP.land_extra(land, skills)[0])


def _plan(start, allies, targets, kind, aspect, focus, field, land, skills) -> List[Dict[str, Any]]:
    from ms.battle import planner as RP
    got = RP.plan(start, allies, targets, kind, aspect, focus, field=field, land=land, skills=skills)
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
    return s + f"、經過隊友 {p['allies']:.1f} 顆、碰到敵人機率 {p['reach']:.0%}"


def decide(targets: List[Dict[str, Any]], land: Optional[Dict[str, Any]], kind: str, skills: Sequence[str], me: int,
           balls: Dict[int, Any], field: Sequence[float], aspect: float) -> Tuple[Optional[Dict[str, Any]], str]:
    """拿到盤面之後的純決策。
    targets：view.targets 格式（遊戲座標，BOSS 有 boss=True）；land：terrain.find_universal 的結果（像素＝u）；
    kind：pierce／bounce／""（不知道）；skills：tactics.ball_kind 的能力；me：第幾顆；balls：{第幾顆: (x, y, …)}（遊戲座標、球心）；
    field：裝置量過的牆（devices.PROFILES[...]["field"]）；aspect：遊戲畫面寬/高。
    回 ({deg, mode, why, path, kind, me, targets, target, others, …}, "")，或 (None, 為什麼沒有穩健的路線)。"""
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
        text = f"{head}：{'；'.join(tried) + '；' if tried else ''}{why}" + (f"（{note}）" if note else "")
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

    # ---------- 小怪波 ----------
    if not boss:
        got = try_combo("小怪清場：")
        if got:
            return got
        ps = _plan(start, allies, targets, kind, aspect, "balance", field, land, skills) if targets else []
        ok = [p for p in ps if p["reach"] >= CLEAR_REACH_MIN and p["hits"] >= CLEAR_HITS_MIN]
        if ok:
            p = ok[0]
            return done("clear_balance", p, f"清怪＋帶隊友的穩健線 {fmt(p)}"
                        f"（門檻：碰敵人 ≥{CLEAR_HITS_MIN:g} 次、機率 ≥{CLEAR_REACH_MIN:.0%}）",
                        _plan_path(start, p["deg"], targets, kind, aspect, field, land, skills), others=ok[1:])
        tried.append("清怪線不夠穩" + (f"（最好的 {fmt(ps[0])}）" if ps else "（畫面上沒有敵人）" if not targets else "（算不出路線）"))
        return None, head + "：" + "；".join(tried)

    # ---------- BOSS 戰＋貫通 ----------
    if kind == "pierce":
        if wps:
            ps = _plan(start, allies, targets, kind, aspect, "weakpoint", field, land, skills)
            ok = [p for p in ps if p.get("wp_hits", 0.0) >= WP_PIERCE_MIN]
            if ok:
                p = ok[0]
                return done("pierce_weakpoint", p, f"貫通穿弱點（看到弱點 {len(wps)} 個）{fmt(p)}（門檻：刷弱點 ≥{WP_PIERCE_MIN:g} 次）",
                            _plan_path(start, p["deg"], targets, kind, aspect, field, land, skills), others=ok[1:])
            tried.append(f"穿弱點線刷不夠（最好 {max((p.get('wp_hits', 0.0) for p in ps), default=0.0):.2f} 次＜{WP_PIERCE_MIN:g}）")
        else:
            tried.append("沒看到弱點")
        ps = _plan(start, allies, targets, kind, aspect, "balance", field, land, skills)
        ok = [p for p in ps if p["boss"] >= BOSS_HITS_MIN and p["reach"] >= BOSS_REACH_MIN]
        if ok:
            p = ok[0]
            return done("pierce_boss", p, f"貫通打 BOSS 本體＋帶隊友 {fmt(p)}"
                        f"（門檻：BOSS ≥{BOSS_HITS_MIN:g} 次、機率 ≥{BOSS_REACH_MIN:.0%}）",
                        _plan_path(start, p["deg"], targets, kind, aspect, field, land, skills), others=ok[1:])
        tried.append("BOSS 本體線不夠穩" + (f"（最好的 {fmt(ps[0])}）" if ps else ""))
        got = try_combo("改")
        return got if got else (None, head + "：" + "；".join(tried))

    # ---------- BOSS 戰＋反射 ----------
    if kind == "bounce":
        ps = _plan(start, allies, targets, kind, aspect, "pin", field, land, skills)
        ok = [p for p in ps if p["reach"] >= PIN_REACH_MIN
              and (p["best_hits"] >= PIN_HITS_MIN or p.get("wp_hits", 0.0) >= PIN_WP_MIN)]
        if ok:
            p = ok[0]
            tgt = targets[p["best"]] if 0 <= p["best"] < len(targets) else {}
            who = "BOSS" if tgt.get("boss") else "小怪"
            return done("bounce_pin", p, f"反射卡點（連打同一隻{who}）{fmt(p)}"
                        f"（門檻：同一隻 ≥{PIN_HITS_MIN:g} 次或弱點 ≥{PIN_WP_MIN:g} 次，且機率 ≥{PIN_REACH_MIN:.0%}）",
                        _plan_path(start, p["deg"], targets, kind, aspect, field, land, skills),
                        target=[tgt.get("x"), tgt.get("y")] if tgt else None, others=ok[1:])
        tried.append("沒有穩健的卡點，不賭針孔反射" + (f"（最好的 {fmt(ps[0])}）" if ps else ""))
        got = try_combo("改")
        return got if got else (None, head + "：" + "；".join(tried))

    # ---------- BOSS 戰＋球型未知 ----------
    ps = _plan(start, allies, targets, "", aspect, "balance", field, land, skills)
    ok = [p for p in ps if p["boss"] >= BOSS_HITS_MIN and p["reach"] >= BOSS_REACH_MIN]
    if ok:
        p = ok[0]
        return done("unknown_balance", p, f"貫通、反射各算一半都不差的線 {fmt(p)}"
                    f"（門檻：BOSS ≥{BOSS_HITS_MIN:g} 次、機率 ≥{BOSS_REACH_MIN:.0%}）",
                    _plan_path(start, p["deg"], targets, "", aspect, field, land, skills), others=ok[1:])
    tried.append("兩種球型都不差的線找不到" + (f"（最好的 {fmt(ps[0])}）" if ps else ""))
    got = try_combo("改")
    return got if got else (None, head + "：" + "；".join(tried))


def decide_image(a: Any, stage: str, me: int, balls: Dict[int, Any], kind: str = "", skills: Sequence[str] = (),
                 field: Optional[Sequence[float]] = None) -> Tuple[Optional[Dict[str, Any]], str]:
    """離線用：一張 view.load 的陣列直接決策（測試、抽檢圖）。field 沒給就用 iPhone 8 量過的；aspect＝陣列寬/高。"""
    from ms.core.devices import PROFILES
    targets, land = scene(a, stage)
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
        targets, land = scene(V.load(dev.last_png, dev.rect), stage.get("id", ""))
        kind, skills = TC.ball_kind(stage, me, account, helper)
        return decide(targets, land, kind, skills, me, balls, field, dev.aspect())
    except Exception as e:
        return None, f"計算失敗（{type(e).__name__}: {e}）"
