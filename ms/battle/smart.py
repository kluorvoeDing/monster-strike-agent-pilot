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
攻擊倒數（plan_smart）：倒數 1 的非 BOSS 敵人在 plan 的層加權（THREAT_W），層的順序不變；why 寫「優先處理倒數 1 威脅怪」和標稱線碰到幾隻。
殘血吃愛心（2026-12-08，plan_smart 讀 hp.read；decide 的 hp）：HP 確定 < hp.LOW 而且看得到愛心時，最先試 heal_heart（plan 給愛心加分 HEART_W，
吃到愛心的機率 >= HEART_REACH_MIN、標稱線真的吃到），why 寫「殘血優先吃愛心補血」；找不到就照原本的情境。HP 看不清楚（None）時完全照舊。
愛心板（2026-12-10，land["hearts"] 裡 kind＝"panel"，可重複踩）：HP 讀值確定（hp_sure）而且 < HEAL_PANEL_LOW 時也試 heal_heart，只看愛心板。
主手機／iPad 的小怪（2026-12-08，targets_in）：這兩台截圖窄、放大到 750 後小血條細線糊掉，bar_frames 只找得到 0～3 隻（iPhone 8 同一秒 4～6 隻），
所以另外用 ONNX enemy 補（onnx_enemies）；iPhone 7／8 不補（targets 和以前逐位元相同）。
傷害壁血量預算（2026-12-13，關卡檔有 dw_damage 才啟用；decide 的 dw）：每個方向用長球程估「這一發撞幾次傷害壁、扣多少血」（planner.dw_table），
可能扣光血的方向每一層都不用，其餘照扣血比例扣分；原本的層都沒有線時走 dw_safe（撞得少、仍碰得到敵人 → 目標附近幾度 → 都會死就挑撞得最少的），
不退回 tactics 沒看傷害壁的最近隊友／最近敵人。單人、連線都從 plan_smart 進來，同一套。
關卡優先序（stage_priority → decide 的 priority）：auto／mobs_first／boss_first／panels_first／weakpoint_first，見 PRIORITIES 那段。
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
# 多弱點同時打（multi_wp，關卡 smart_rules.priority＝weakpoint_first 才用；2026-12-10，暫定、沒有實測）：
# plan(wp_all_enemies=True, focus="multi_wp") 的 distinct_wp（平均打到幾個不同弱點）。看得到 ≥2 個弱點時要 ≥MWP_MULTI_MIN（平均至少打到 1.5 個
# 不同的＝多數線打到 2 個以上）；只看到 1 個時要 ≥MWP_SINGLE_MIN（同反射卡點的 PIN_WP_MIN）。最差四分之一（p25_distinct_wp）也要 ≥MWP_P25_MIN，
# 碰到敵人的機率 ≥CLEAR_REACH_MIN。
MWP_MULTI_MIN = 1.5
MWP_SINGLE_MIN = 0.7
MWP_P25_MIN = 1.0
# 放寬層（2026-12-10，暫定、沒有實測）：上面的門檻都沒有候選過時，同一份 plan 結果裡再找「已經穩定刷弱點」的線——平均刷弱點（wp_hits）
# ≥MWP_RELAX_WP_HITS、平均不同弱點 ≥MWP_RELAX_DWP、最差四分之一 p25_distinct_wp ≥MWP_P25_MIN、碰到敵人機率 ≥CLEAR_REACH_MIN，
# 標稱線要真的打到弱點（claim＝mwp_side：零誤差重跑的 dwp ≥1，不接受只碰到帶弱點的敵人）。不多跑 plan；過原門檻的候選永遠先用。
# 依據：12/10 20:49 main16pm BATTLE 2 的 224°（刷弱點 1.58、不同弱點 1.32、p25 1、標稱線打到 2 個弱點）因 1.32＜1.5 被丟掉，
# 退回刷弱點只有 0.18 的 143° 清怪線（tools/test_weakpoint_first.py 重建當時的輸入）。
MWP_RELAX_WP_HITS = 1.0
MWP_RELAX_DWP = 1.0

MODES = ("combo", "clear_balance", "pierce_weakpoint", "pierce_boss", "bounce_pin", "unknown_balance", "heal_heart", "multi_wp", "dw_safe")
KIND_ZH = {"pierce": "貫通", "bounce": "反射", "": "球型未知"}
TIER_ZH = {"short": "路線開頭", "long": "貫通延長到 1200u", "bounce": "碰敵人反彈後"}

# ---------- 殘血吃愛心（2026-12-08；暫定值，沒有實測） ----------
HEART_W = 4.0               # plan 每條線吃到任一個愛心加的分（比碰一隻 BOSS 的 2 分高：殘血時補血優先）
HEART_REACH_MIN = 0.6       # heal_heart：吃到愛心的機率（plan 的 heart）至少這麼多才採用
# 愛心板（2026-12-10；terrain 把方形發光的回復板也放進 land["hearts"]，帶 "kind": "panel"；板子踩了還在、可重複補）：
# HP 讀值確定（ratio 是有限數、不是「至少」、這台驗證過＝low 不是 None）而且 < HEAL_PANEL_LOW 時，只拿愛心板當 heal_heart 的目標
# （plan 的 hearts、標稱線的愛心計數、target 都只看板）。一般愛心照舊只在 hp.low（< hp.LOW 0.35）時觸發。暫定值，沒有實測。
HEAL_PANEL_LOW = 0.45

# ---------- 傷害壁血量預算（2026-12-13；球程、扣分的常數在 planner.DW_*） ----------
DW_SAFE_REACH = 0.8         # dw_safe：碰到敵人的機率至少這麼多（同 CLEAR_REACH_MIN，只放掉 BOSS 次數、25 百分位、撞兩個隊友）
DW_AIM_DEG = 5              # dw_safe：直接瞄最近隊友／敵人時，往兩邊各找這麼多度（仍要碰得到那個目標）
DW_DIE_TIE = 0.1            # 扣光血的機率差不到這麼多當作一樣（每個角度只模擬 64～128 條）
DW_LAST_REACH = 0.5         # 每條線都可能扣光血時，碰到敵人機率至少這麼多的方向才列入比較（射出去要有目標）
HP_SRC_ZH = {"ocr": "畫面數字", "bar": "血條", "last": "最近一次讀到的", "bar_min": "血條下限", "guess": "讀不到，當作剩一半"}

# ---------- 主手機／iPad 的 ONNX 小怪（2026-12-08） ----------
# 門檻 0.50：board_v2 val 146 張（Gemini 標註、IoU≥0.5）enemy 0.30 時 P 0.971／R 0.969、0.50 時 P 0.975／R 0.960（取較嚴的）。
# 框 → 和 view.enemies_in 相容的 {x, y, r}：iPhone 8 上同一隻（血條找到的 108 隻，bond 62 張＋smart_1207 19 張，全部對上一個 ONNX 框）
# 血條推的身體中心比 ONNX 框中心 x 差中位數 −1.8 u（四分位 −3.7～1.1）、y 低 6.5 u（−0.1～10.6）；r 幾乎都是 BODY_R 55～56 u，
# 框半寬、半高平均中位數 72.5 u。所以 x＝框中心、y＝框中心＋ONNX_ENEMY_DY、r＝BODY_R × max(1, 框半徑／ONNX_ENEMY_REF)。
ONNX_ENEMY_MIN = 0.50
ONNX_ENEMY_DY = 6.5
ONNX_ENEMY_REF = 72.5
ONNX_ENEMY_DEVICES = ("main16pm", "ipad")

# ---------- 攻擊倒數（countdown.py，2026-12-07；只在 iPhone 7／8 驗證過，別台認不出就是 None、不加權） ----------
# 倒數 1（下回合就攻擊）的非 BOSS 敵人：planner.plan 的威脅權重（e["weight"]，乘在 FOCUS 的 enemy 上）。暫定值，沒有實測。
# 只影響 plan 來的層（清怪／BOSS 線的排序）；撞兩個隊友（combo）那層不看敵人權重，層的順序也不變。
THREAT_W = 2.5

# ---------- 關卡攻略優先序（stage["smart_rules"]["priority"]，或從 stage["guide"]["rules"] 保守推導；2026-12-07） ----------
# auto：照上面的情境（預設；不認得的值也當 auto）。都用既有的 mode 和 planner 的權重（FOCUS × e["weight"]）實作，不另寫選線：
# - mobs_first：BOSS 戰而且場上還有小怪 → 先撞兩個隊友，再「清小怪」（clear_balance；BOSS 權重 × MOBS_FIRST_BOSS_W，
#   門檻多一條平均碰小怪 ≥ CLEAR_HITS_MIN、標稱線要碰到小怪），都不行才照原本的 BOSS 戰情境。
# - boss_first：有 BOSS 時 BOSS 權重 × BOSS_FIRST_W；球型未知時先找打 BOSS 的線（unknown_balance）再找友情（原本反過來）。
# - panels_first：有亮著的弱點板時，plan 的層排在撞兩個隊友前面（plan 本身踩板前打敵人只算 planner.DRY 倍，會偏好先踩板的線）。
# - weakpoint_first（2026-12-10；**只**由 smart_rules.priority 打開，GUIDE_RULES 不會推出它）：
#   · 小怪波、球型已知（反射／貫通）、看得到弱點：multi_wp（planner.plan(wp_all_enemies=True)、FOCUS["multi_wp"]：打到最多不同弱點／不同敵人，
#     反射球撞小怪的弱點側也算）→ clear_balance → combo → 無解。標稱線要真的打到弱點（或帶弱點的敵人）才用（claim＝mwp）。
#     原門檻沒有候選過時，同一份 plan 結果再看放寬層（MWP_RELAX_*，標稱線一定要打到弱點：claim＝mwp_side），還是 multi_wp。
#   · BOSS 戰＋反射：bounce_pin（和 auto 一模一樣；pin 本來就有弱點權重）→ combo → clear_balance → 無解（auto 是 combo 後就無解）。
#   · 其他（BOSS 戰＋貫通／球型未知、小怪波沒看到弱點或球型未知）：不適用，照 auto。
PRIORITIES = ("auto", "mobs_first", "boss_first", "panels_first", "weakpoint_first")
PRIORITY_ZH = {"auto": "自動", "mobs_first": "先清小怪", "boss_first": "先打 BOSS", "panels_first": "先踩弱點板",
               "weakpoint_first": "多弱點同時打"}
MOBS_FIRST_BOSS_W = 0.25    # 先清小怪：BOSS 的權重乘這個（balance 的 boss 2.0 × 0.25＝0.5，低於小怪的 1.0）。暫定
BOSS_FIRST_W = 2.0          # 先打 BOSS：BOSS 的權重乘這個。暫定
# 攻略原句 → 優先序（比對前去掉空白、轉大寫；一句只取第一個對上的）。只收「沒有條件」的明確說法，目前 stages/*.json 的真實句子：
# roa「先踩弱點板，再打弱點。」、maou「清完小怪再集中打 BOSS。」、kemono「每一關先用友情技清小怪和小頭目。」。
GUIDE_RULES = (
    (r"先踩.{0,4}弱點板|踩完弱點板再", "panels_first"),
    (r"清完小怪再|小怪清完再|先.{0,6}清小怪", "mobs_first"),
    (r"(先|優先|直接)(集中)?打BOSS|BOSS優先", "boss_first"),
)
# 帶條件、判斷不了的句子整句不用：指定 BOSS 階段（maou「BOSS3 不用管小怪，直接打 BOSS。」、fushi「BOSS1、BOSS2 用友情技削血。」）、
# 實測紀錄（kemono「實測（…）…先照攻略用友情技。」）。指定怪名的（maou「先打倒魔導師，解除箭頭反轉。」）上面的式子本來就對不上。
GUIDE_SKIP = r"BOSS\d|實測"


def stage_priority(stage: Optional[Dict[str, Any]]) -> Tuple[str, str]:
    """關卡 → (優先序, 來源說明)。純函式。
    stage["smart_rules"]["priority"] 有寫就用（不認得的值當 auto，來源寫明）；沒寫就看 stage["guide"]["rules"] 的原句（GUIDE_RULES），
    同一關推出互相衝突的優先序回 auto；什麼都沒有回 ("auto", "")。"""
    import re
    stage = stage if isinstance(stage, dict) else {}
    sr = stage.get("smart_rules")
    if isinstance(sr, dict) and "priority" in sr:
        p = sr.get("priority")
        if p in PRIORITIES:
            return p, f"關卡設定 smart_rules.priority＝{p}"
        return "auto", f"關卡設定 smart_rules.priority＝{p!r} 不認得，當 auto"
    rules = (stage.get("guide") or {}).get("rules") if isinstance(stage.get("guide"), dict) else None
    got: List[Tuple[str, str]] = []
    for s in rules if isinstance(rules, list) else ():
        t = re.sub(r"\s+", "", str(s)).upper()
        if not t or re.search(GUIDE_SKIP, t):
            continue
        for pat, p in GUIDE_RULES:
            if re.search(pat, t):
                got.append((p, str(s).strip()))
                break
    ps = {p for p, _ in got}
    if len(ps) == 1:
        return got[0][0], "攻略規則" + "、".join(f"「{s}」" for _, s in got)
    if len(ps) > 1:
        return "auto", "攻略規則互相衝突（" + "、".join(f"「{s}」→{PRIORITY_ZH[p]}" for p, s in got) + "），當 auto"
    return "auto", ""


def mark_threats(targets: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """countdown.attach_countdowns 之後：urgent（倒數 1）的非 BOSS 敵人就地設 weight＝THREAT_W（已經有更高的合法 weight 不蓋掉；
    不是數字、NaN、<= 0 的舊值換掉）。BOSS、不 urgent 的不動（不加 weight 鍵）。回傳同一個 list。"""
    for e in targets or ():
        if not isinstance(e, dict) or e.get("urgent") is not True or e.get("boss"):
            continue
        try:
            cur = float(e.get("weight", 0.0))
        except (TypeError, ValueError):
            cur = 0.0
        if not (math.isfinite(cur) and cur >= THREAT_W):
            e["weight"] = THREAT_W
    return targets


def det_conf() -> Dict[str, float]:
    """smart 每一發唯一一次 ONNX 推論用的門檻：terrain.ONNX_CONF（通用地形）＋ view.ONNX_TARGETS_CONF（BOSS 候選）。
    每一類都 <= 兩邊各自原本用的門檻，兩邊再各自事後篩選，所以結果和各自單獨呼叫 detect_board 完全一樣。"""
    from ms.battle import terrain as TR
    from ms.battle import view as V
    out = dict(TR.ONNX_CONF)
    for k, v in V.ONNX_TARGETS_CONF.items():      # 兩邊都有的類別（boss：BOSS 候選＋弱點宿主框）取較寬的
        out[k] = min(v, out.get(k, v))
    return out


def onnx_enemies(a: Any, have: List[Dict[str, Any]], det: Any) -> List[Dict[str, Any]]:
    """ONNX enemy 框（>= ONNX_ENEMY_MIN）→ 小怪 {x, y, r, hp: None, src="onnx", conf}（遊戲座標；換算見 ONNX_ENEMY_* 的註解）。
    have：同一張圖已經有的敵人（view.targets：血條小怪、BOSS）。去重：
    - 框下半部正中間有血條小怪（同 view.onnx_bosses 的 ONNX_BAR_DX／ONNX_BAR_DY）→ 已經找到；
    - 框中心落在某隻 BOSS 的框裡（ONNX BOSS 的 box；樣板 BOSS 用中心 ± r）→ 同一隻被兩類都框到；
    - 框中心落在某個盾（shield >= terrain.ONNX_SHIELD_MIN）的框裡 → 是盾。
    沒有 bar_x／bar_y／box（hitbox_points、countdown 的血條路徑靠 bar_x；這些 ONNX 小怪只在主手機／iPad 才加）。"""
    from ms.battle import terrain as TR
    from ms.battle import view as V
    if not getattr(det, "ok", False):
        return []
    h, w = float(a.shape[0]), float(a.shape[1])
    bars = [e for e in have if "bar_x" in e]
    bosses = [e for e in have if e.get("boss")]
    shields = [s for s in det.by_class.get("shield") or [] if float(s["conf"]) >= TR.ONNX_SHIELD_MIN]

    def in_boss(x: float, y: float) -> bool:
        for e in bosses:
            bx = e.get("box")
            if bx and len(bx) == 4:
                if bx[0] <= x <= bx[2] and bx[1] <= y <= bx[3]:
                    return True
            elif abs(x - float(e["x"])) * w <= float(e["r"]) * w and abs(y - float(e["y"])) * h <= float(e["r"]) * w:
                return True
        return False

    out: List[Dict[str, Any]] = []
    for b in det.by_class.get("enemy") or []:
        if float(b["conf"]) < ONNX_ENEMY_MIN:
            continue
        x, y = float(b["x"]), float(b["y"])
        if any(abs(e["bar_x"] - x) < V.ONNX_BAR_DX * b["w"] and y <= e["bar_y"] <= b["y1"] + V.ONNX_BAR_DY for e in bars):
            continue
        if in_boss(x, y) or any(s["x0"] <= x <= s["x1"] and s["y0"] <= y <= s["y1"] for s in shields):
            continue
        rad = (float(b["w"]) * w + float(b["h"]) * h) / 4
        k = max(1.0, rad / ONNX_ENEMY_REF)
        out.append({"x": round(x, 4), "y": round(y + ONNX_ENEMY_DY / h, 4), "r": round(V.BODY_R * k / w, 4), "hp": None,
                    "src": "onnx", "conf": round(float(b["conf"]), 3)})
    return out


def targets_in(a: Any, stage: str, det: Any = None) -> List[Dict[str, Any]]:
    """view.targets 吃陣列的版本（直接呼叫 view.targets，不另外複製邏輯）。det：同一張圖的 detect_board 結果（見 det_conf）。
    主手機／iPad（detector.device_of 認圖高）另外補 ONNX 小怪（onnx_enemies；det 沒給就自己用 det_conf 推論一次）；iPhone 7／8 照舊。"""
    from ms.battle import detector as DT
    from ms.battle import view as V
    es = V.targets(a, None, stage, det=det)
    if DT.device_of(int(a.shape[0])) in ONNX_ENEMY_DEVICES:
        try:
            if det is None:
                det = V.detect_board(a, det_conf())
            es = es + onnx_enemies(a, es, det)
        except Exception:            # 補不到就照血條的（不能擋出手）
            pass
    return es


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


def stage_dw_damage(stage: Optional[Dict[str, Any]]) -> float:
    """關卡設定「沒有反傷害壁的球每撞一次傷害壁扣多少血」（關卡檔 dw_damage）；沒寫、不是正數回 0（＝不啟用血量預算）。
    event.load_stage 只帶固定的鍵，所以 dict 裡沒有時照 id 讀關卡檔原文。"""
    import os
    from ms import ROOT
    stage = stage if isinstance(stage, dict) else {}
    v = stage.get("dw_damage")
    sid = str(stage.get("id") or "")
    if v is None and sid and os.path.basename(sid) == sid:
        try:
            with open(os.path.join(ROOT, "stages", f"{sid}.json"), encoding="utf-8") as f:
                d = json.load(f)
            v = d.get("dw_damage") if isinstance(d, dict) else None
        except (OSError, ValueError):
            v = None
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v <= 0:
        return 0.0
    return float(v)


def dw_ctx(stage: Dict[str, Any], items: Any, mem: Dict[str, Any], dev: Any, shooting: bool = True) -> Dict[str, Any]:
    """單人 loop、連線 farm_coop 每張戰鬥畫面呼叫：關卡有 dw_damage 時把這張的 HP 數字記進 mem["hp_state"]（這一場最近一次可靠的值），
    出手前（shooting）另外回 plan_smart 要的 {"items", "hp_state"}。沒有 dw_damage 的關卡什麼都不做、回空 dict。不多做文字辨識；
    數字和上一次不一樣時才讀這張圖的血條核對（約 15 ms）。關卡檔一場只讀一次。"""
    if "dw_damage" not in mem:
        mem["dw_damage"] = stage_dw_damage(stage)
    if not mem["dw_damage"]:
        return {}
    st = mem.setdefault("hp_state", {})
    if shooting:
        return {"items": items, "hp_state": st}
    try:
        from ms.battle import hp as HP
        from ms.battle import view as V
        HP.note(st, items, V.game_h(dev.aspect()), lambda: HP.read(V.load(dev.last_png, dev.rect)))
    except Exception:                # 讀不到就沒有新的值，不能擋出手
        pass
    return {}


def _land_note(land: Dict[str, Any], skills: Sequence[str], mode: str = "", applied: bool = True, dw_long: bool = False) -> str:
    """模擬有算進去／沒算進去的地形，寫進 why（照 planner.terrain_policy：hazard／ignore／damage_buff／speed_buff）。
    mode：這一發採用的模式；combo（撞兩個隊友）那層只拿傷害壁、地雷排序（避開沒有對應能力的、有增益的優先撿），不扣分，
    所以那時寫「撞兩個隊友那層只拿來排序」，不寫已算進扣分。applied：這條線的 plan 有沒有真的扣分（planner.plan 有扣分時
    結果帶 gain；沒有＝扣分後沒有能用的線、改用不扣分的選線，或地雷都在起點就碰到），沒有時寫「這條線沒有扣分」。
    dw_long：傷害壁已改用血量預算（長球程），不寫「每撞一次 −3」。"""
    from ms.battle import planner as RP
    from ms.battle import skills as SK
    pol = RP.terrain_policy(skills)
    sup_ms = SK.has(SK.normalize(skills), "super_ms")
    out: List[str] = []
    g = len(land.get("gravities") or ())
    if g:
        out.append(f"重力護罩 {g} 個" + ({RP.IGNORE: "（有反重力，不算）",
                                          RP.SPEED_BUFF: f"（有超反重力：不減速，第一次進圈剩下路程 ×{RP.SUPER_GRAV_DIST_MULT:g}）"}
                                         .get(pol["gravity"], "已算進路程")))
    m = len(land.get("move_panels") or ())
    if m:
        out.append(f"移動板 {m} 個沒有模擬，路線經過會不準")
    sh = len(land.get("shields") or ())
    if sh:
        out.append(f"盾 {sh} 個已算進反射球的反彈（貫通穿過；框沒有校準、盾被打掉也還當成在）")
    dw = len(land.get("damage_walls") or ())
    mn = len(land.get("mines") or ())
    ms_zh = "超掃雷" if sup_ms else "掃雷"
    if dw_long:
        out.append(f"傷害壁 {dw} 段照血量預算")
        dw = 0
    if mode == "combo" or not applied:
        trap = ([f"傷害壁 {dw} 段" + {RP.IGNORE: "（有反傷害壁）", RP.DAMAGE_BUFF: "（有超反傷害壁）"}.get(pol["damage_wall"], "")] if dw else []) + \
               ([f"地雷 {mn} 個" + {RP.IGNORE: "（有飛行）", RP.DAMAGE_BUFF: f"（有{ms_zh}）"}.get(pol["mine"], "")] if mn else [])
        if trap:
            out.append("、".join(trap) + ("：撞兩個隊友那層只拿來排序（避開沒有對應能力的、有增益的優先撿，不扣分）" if mode == "combo"
                                          else "：這條線沒有扣分（不扣分的選線或地雷都在起點）"))
        return "；".join(out)
    if dw:
        out.append(f"傷害壁 {dw} 段" + {RP.IGNORE: "（有反傷害壁，不算）",
                                        RP.DAMAGE_BUFF: f"（有超反傷害壁：不扣分，碰過之後打敵人 ×{RP.SUPER_DW_MULT:g}）"}
                   .get(pol["damage_wall"], f"已算進扣分（每撞一次 −{_dw_pen():g}）"))
    if mn:
        out.append(f"地雷 {mn} 個" + {RP.IGNORE: "（有飛行，不算）",
                                      RP.DAMAGE_BUFF: f"（有{ms_zh}：不扣分，撿起後打敵人 ×{RP.MS_HIT_MULT:g}、最多帶 {RP.MS_MAX} 個）"}
                   .get(pol["mine"], f"已算進扣分（每踩一個 −{RP.MINE_PENALTY:g}、一條路最多算 {RP.MINE_CAP} 個；起點就碰到的不算）"))
    return "；".join(out)


def _dw_pen() -> float:
    from ms.battle import planner as RP
    return RP.DW_PENALTY


def _plan_path(start: Tuple[float, float], deg: float, targets: List[Dict[str, Any]], kind: str, aspect: float,
               field: Sequence[float], land: Dict[str, Any], skills: Sequence[str]) -> List[Tuple[float, float]]:
    """plan 選出的方向 → 指揮艙畫的線（和 tactics.plan_route 一樣，另外把重力護罩算進去）。球型未知時畫反射的。"""
    from ms.battle import planner as RP
    return RP.trace(start, deg, targets, "pierce" if kind == "pierce" else "bounce", aspect, field=field, land=land,
                    skills=skills, gravities=RP._circles((land or {}).get("gravities", ()), None))     # 減速／無視／加速由 trace 照 terrain_policy 決定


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
            path: Sequence[Tuple[float, float]], wp_all_enemies: bool = False) -> Dict[str, Any]:
    """標稱線（這個方向、零誤差）實際碰到什麼。重用 planner._simulate（per=1、角度／位置／大小誤差全 0），其他輸入和 planner.plan
    完全一樣（起點夾進牆內、方塊／洞／弱點板／轉送牆／弱點）；路程＝畫出的這條線（_plan_path）的幾何總長＋NOMINAL_SLACK_U，
    所以只算畫面上那條線上的碰撞（trace 最多 6 段，模擬不會算到畫出的線之後）。kind：pierce／bounce（球型未知時兩種各呼叫一次）。
    重力護罩**不再傳**：它只影響路程怎麼扣、不改方向，畫出的線已經停在重力扣完的地方；路程給的是幾何長度，再扣一次重力會比畫的線
    先停（kemono_boss1 第 3 顆 61°：畫的線離弱點 35u，帶重力重跑卻算 0 下）。
    盾（反射球才彈開）、傷害壁、愛心（land 的 hearts）、地雷（land 的 mines；飛行／掃雷不扣、起點就碰到的不算）也和 plan 一樣算。
    增益型地形（掃雷、超反傷害壁）照路線順序重算，多 ms_buff／ms_picked、sdw_on／sdw_buff（有對應增益才有）。
    回 {hits（碰敵人次數）, boss（碰 BOSS 次數）, wp（弱點命中次數）, per（每隻敵人的碰撞次數，和 targets 同順序）,
    dw（撞傷害壁次數）, heart（吃到幾個愛心）, mine（踩到幾個地雷）}，全是 Python 數字。
    wp_all_enemies（multi_wp 用；預設關＝和以前逐字相同、沒有新鍵）：模擬同 plan(wp_all_enemies=True)，另外回 dwp（打到幾個不同弱點）、
    de（碰到幾隻不同敵人）、dte（碰到幾隻「帶弱點的」敵人，planner.wp_hosts 配對）。"""
    import numpy as np
    from ms.battle import planner as RP
    box = RP.bounds(aspect, field)
    sx, sy = RP.to_u(*start, aspect)
    st = (min(max(sx, box[0]), box[1]), min(max(sy, box[2]), box[3]))
    boxes = [RP.box_of(e, aspect) for e in targets]
    isb = np.array([bool(e.get("boss")) for e in targets], bool)
    si = RP.sim_inputs(land, skills, st)      # 和 plan 同一份輸入（地形對策表）；重力圈不傳（見上），超反重力的加速也不重算
    hv = RP._circles(land.get("hearts", ()), None)
    bf = {k: v for k, v in si["buffs"].items() if k != "grav"}
    dg: Dict[str, Any] = {}
    r = RP._simulate(st, np.array([float(deg)]), 1, boxes, kind, box, path_len(path, aspect) + NOMINAL_SLACK_U,
                     np.random.default_rng(0), dict(deg=0.0, pos=0.0, r=0.0), [], si["blocks"] + RP.shields_of(land, kind), si["holes"],
                     si["panels"], si["gates"], (), si["wv"], isb, (), si["dws"], hv, si["mns"], wp_all_enemies=wp_all_enemies,
                     **({"buffs": bf, "diag": dg} if bf else {}))
    wv = si["wv"]
    per = [int(round(float(h))) for h in r[0][0]]
    out = {"hits": int(sum(per)), "boss": int(sum(h for h, b in zip(per, isb) if b)), "wp": int(round(float(r[7][0]))), "per": per,
           "dw": int(round(float(r[8][0]))), "heart": int(r[9][0].sum()), "mine": int(r[10][0].sum())}
    for k_, nk in (("ms_buff", "ms_buff"), ("ms_picked", "ms_picked"), ("dw_on", "sdw_on"), ("dw_buff", "sdw_buff")):
        if k_ in dg:                          # 增益型地形（有才有這些鍵）：標稱線上掃雷增傷幾下、撿幾個；超反傷害壁有沒有蹭到、增傷幾下
            out[nk] = int(round(float(dg[k_][0])))
    if wp_all_enemies:
        hosts = {j for j in RP.wp_hosts(wv, boxes) if j >= 0}
        out.update(dwp=int(r[11][0].sum()), de=sum(1 for h in per if h > 0), dte=sum(1 for j in hosts if per[j] > 0))
    return out


CLAIM_ZH = {"boss": "BOSS", "pin": "卡點的那隻 BOSS", "wp": "弱點", "enemy": "敵人", "mob": "小怪", "heart": "愛心",
            "mwp": "弱點（或帶弱點的敵人）", "mwp_side": "弱點（反射球撞敵人的弱點側或球心進弱點）",
            "pad": "愛心板"}


def nom_count(nom: Dict[str, Any], claim: str, p: Dict[str, Any]) -> int:
    """nominal() 的結果裡，why 主張的目標被碰幾下（claim 見 decide 的 first_ok；mob＝碰非 BOSS 敵人的次數，關卡規則先清小怪用）。"""
    if claim == "pin":
        b = int(p.get("best_boss", -1))
        return nom["per"][b] if 0 <= b < len(nom["per"]) else 0
    if claim == "mob":
        return int(nom["hits"]) - int(nom["boss"])
    if claim == "mwp":          # 多弱點：打到的不同弱點數；一個都沒打到時看碰到幾隻帶弱點的敵人（兩個都 0 才算沒碰到）
        return int(nom["dwp"]) or int(nom["dte"])
    if claim == "mwp_side":     # 多弱點放寬層：一定要真的打到弱點（只碰到帶弱點的敵人不算）
        return int(nom["dwp"])
    return int(nom[{"boss": "boss", "wp": "wp", "enemy": "hits", "heart": "heart", "pad": "heart"}[claim]])


def nom_text(p: Dict[str, Any]) -> str:
    """寫進 why：畫出的線（零誤差）碰到主張的目標幾下；球型未知時兩種各寫。"""
    nm = p.get("nominal")
    if not nm:
        return ""
    bk = nm["by_kind"]
    if nm["claim"] in ("mwp", "mwp_side"):
        s = "／".join((f"{KIND_ZH[k]} " if len(bk) > 1 else "") + f"打到不同弱點 {v['dwp']} 個、不同敵人 {v['de']} 隻（帶弱點的 {v['dte']} 隻）"
                     for k, v in bk.items())
        return f"；標稱線（{p['deg']:.0f}°、零誤差）{s}（畫出的就是這條）"
    s = "／".join((f"{KIND_ZH[k]} " if len(bk) > 1 else "") + f"{nom_count(v, nm['claim'], p)} 下" for k, v in bk.items())
    two = "貫通、反射兩條標稱線都碰到；指揮艙畫的是反射那條" if len(bk) > 1 else "畫出的就是這條"
    return f"；標稱線（{p['deg']:.0f}°、零誤差）碰 {CLAIM_ZH[nm['claim']]}：{s}（{two}）"


def _plan(start, allies, targets, kind, aspect, focus, field, land, skills, hearts=(), wp_all=False, dw_tab=None) -> List[Dict[str, Any]]:
    from ms.battle import planner as RP
    kw = dict(hearts=hearts, heart_w=HEART_W) if hearts else {}
    if wp_all:
        kw["wp_all_enemies"] = True
    if dw_tab is not None:
        kw["dw_tab"] = dw_tab
    got = RP.plan(start, allies, targets, kind, aspect, focus, field=field, land=land, skills=skills, robust=True, top=PLAN_TOP, **kw)
    # 有傷害壁／地雷扣分時看扣分前的 gain（planner.plan 同）：扣分只影響排序、不擋線；沒有時 gain 鍵不存在，和以前一樣看 score
    return [g for g in got if all(math.isfinite(g[k]) for k in ("deg", "score")) and g.get("gain", g["score"]) > 0]


def _combo(start, allies_d, targets, kind, aspect, field, land, skills, why: Optional[List[str]] = None,
           dw_tab: Optional[Dict[str, Any]] = None, walled: Optional[List[Dict[str, Any]]] = None) -> Optional[Dict[str, Any]]:
    from ms.battle import planner as RP
    from ms.battle import tactics as TC
    if len(allies_d) < 2:
        return None
    best = RP.combo(start, allies_d, targets, kind, aspect, field=field, land=land, skills=skills, why=why, **({} if dw_tab is None else {"dw_tab": dw_tab}),
                    **({} if walled is None else {"walled_out": walled}))
    if not best:
        return None
    return dict(best, path=TC.combo_path(start, best, targets, aspect, field, land, skills))


def _stats(p: Dict[str, Any]) -> str:
    s = f"預計碰敵人 {p['hits']:.1f} 次"
    if p.get("boss", 0) >= 0.1:
        s += f"（BOSS {p['boss']:.1f}）"
    if "wp_hits" in p:
        s += f"、刷弱點 {p['wp_hits']:.2f} 次"
    if "distinct_wp" in p:
        s += f"、不同弱點 {p['distinct_wp']:.2f} 個、不同敵人 {p['distinct_enemies']:.2f} 隻"
    if p.get("best_hits", 0) >= 2:
        s += f"、同一隻最多 {p['best_hits']:.1f} 次"
    s += f"、經過隊友 {p['allies']:.1f} 顆、碰到敵人機率 {p['reach']:.0%}"
    if "p25_hits" in p:
        s += f"、最差四分之一 碰敵人 {p['p25_hits']:.0f}／BOSS {p.get('p25_boss', 0.0):.0f} 次"
    if "heart" in p:
        s += f"、吃到愛心機率 {p['heart']:.0%}"
    if p.get("dw_hits", 0) >= 0.05:
        s += f"、平均撞傷害壁 {p['dw_hits']:.1f} 次"
    if p.get("mine_hits", 0) >= 0.05:
        s += f"、平均踩地雷 {p['mine_hits']:.1f} 個"
    bk = p.get("by_kind")
    if bk:
        s += "、" + "／".join(f"{KIND_ZH[k]}時碰敵人 {v['hits']:.1f}（BOSS {v['boss']:.1f}、機率 {v['reach']:.0%}）" for k, v in bk.items())
    return s


def decide(targets: List[Dict[str, Any]], land: Optional[Dict[str, Any]], kind: str, skills: Sequence[str], me: int,
           balls: Dict[int, Any], field: Sequence[float], aspect: float, priority: str = "auto",
           rule_src: str = "", hp: Optional[Dict[str, Any]] = None,
           dw: Optional[Dict[str, Any]] = None, combo_only: bool = False) -> Tuple[Optional[Dict[str, Any]], str]:
    """拿到盤面之後的純決策。
    targets：view.targets 格式（遊戲座標，BOSS 有 boss=True）；land：terrain.find_universal 的結果（像素＝u）；
    kind：pierce／bounce／""（不知道）；skills：tactics.ball_kind 的能力；me：第幾顆；balls：{第幾顆: (x, y, …)}（遊戲座標、球心）；
    field：裝置量過的牆（devices.PROFILES[...]["field"]）；aspect：遊戲畫面寬/高。
    priority／rule_src：關卡攻略優先序和來源（stage_priority；預設 auto＝和沒有這兩個參數時逐字相同）。
    targets 裡的 urgent（倒數 1，countdown.attach_countdowns）／weight（mark_threats）照原樣傳給 planner.plan，why 會寫明。
    hp：hp.read 的結果（{ratio, low, …}）；low 是 True 而且 land 有 hearts 時最先試 heal_heart。None／low 不是 True：和沒有這個參數時逐字相同，
    除非 land 有愛心板（kind＝"panel"）而且 HP 讀值確定 < HEAL_PANEL_LOW（只看愛心板試 heal_heart）。
    dw：傷害壁血量預算 {damage（撞一次扣多少血）, now（目前血量）, src（血量怎麼來的，hp.now）}。None、盤面沒有傷害壁、或球有 dw／super_dw 時
    整段不啟用、結果逐字相同。啟用時結果多 dw_long（預估平均撞幾次）、dw_p75、dw_dmg（p75 次的傷害）、dw_die（扣光血的機率）、hp_now、hp_src。
    combo_only（刷羈絆用，預設關）：球型未知時「撞兩個隊友」找不到就到此為止，不往下模擬清怪／打 BOSS 的線（1～3 秒；那些線多半碰不到隊友，
    farm_bond 會丟掉）。關著時和沒有這個參數完全相同。
    回 ({deg, mode, why, path, kind, me, targets, target, others, …}, "")，或 (None, 為什麼沒有穩健的路線)。
    plan 來的模式另外帶 planner.plan(robust=True) 的 p25_hits／p25_boss／p25_score／best_boss／best_boss_hits（球型未知再加 by_kind）。"""
    from ms.battle import planner as RP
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
    tab = RP.dw_table(start, targets, kind, aspect, field, land, skills, float(dw["damage"]), float(dw["now"])) if dw else None
    head = f"{'BOSS 戰' if boss else '小怪波'}（{KIND_ZH[kind]}）"
    # 關卡優先序：這一發適不適用（不適用＝照 auto 走，why 寫明）
    pri = priority if priority in PRIORITIES else "auto"
    mobs = any(not e.get("boss") for e in targets)
    lit = any(isinstance(q, dict) and q.get("lit", True) for q in land.get("panels") or ())
    act = pri if ((pri == "mobs_first" and boss and mobs) or (pri == "boss_first" and boss) or (pri == "panels_first" and lit)
                  or (pri == "weakpoint_first" and ((not boss and wps and kind) or (boss and kind == "bounce")))) else "auto"
    pt = targets                    # 給 planner.plan 的敵人（權重）；auto 就是 targets 本身
    if act in ("mobs_first", "boss_first"):
        mul = MOBS_FIRST_BOSS_W if act == "mobs_first" else BOSS_FIRST_W
        pt = [dict(e, weight=RP._threat(e) * mul) if e.get("boss") else e for e in targets]
    if pri != "auto":
        head += f"［關卡優先序：{PRIORITY_ZH[pri]}（{rule_src or '呼叫端指定'}）" + ("" if act != "auto" else "，這一發不適用（" + (
            "沒看到亮著的弱點板" if pri == "panels_first" else _wf_skip(boss, wps, kind) if pri == "weakpoint_first"
            else "沒有 BOSS" if not boss else "場上沒有小怪") + "），照自動") + "］"
    urg = [i for i, e in enumerate(targets) if e.get("urgent") is True and not e.get("boss")]
    if urg:
        ws = sorted({RP._threat(targets[i]) for i in urg})
        head += (f"［優先處理倒數 1 威脅怪 {len(urg)} 隻：模擬選線時權重 ×" + "／".join(f"{w:g}" for w in ws) + "］")

    def threat_text(mode: str, p: Dict[str, Any]) -> str:
        """有倒數 1 威脅怪時，這一發實際對牠們做了什麼（不誇大：combo 不看權重；plan 的層看標稱線有沒有碰到）。"""
        if not urg:
            return ""
        if mode == "combo":
            return "（這一發撞兩個隊友，撞隊友那層不看威脅權重）"
        bk = (p.get("nominal") or {}).get("by_kind") or {}
        got = {k: sum(1 for i in urg if i < len(v["per"]) and v["per"][i] >= 1) for k, v in bk.items()}
        if not got:
            return ""
        return "；標稱線碰到倒數 1 威脅怪 " + "／".join((f"{KIND_ZH[k]} " if len(got) > 1 else "") + f"{c} 隻" for k, c in got.items())

    def buff_tags(mode: str, p: Dict[str, Any], path: List[Tuple[float, float]]) -> str:
        """這一發真的用上的增益（標稱線／撞隊友那段路線上）：「掃雷增傷」「超反傷先蹭牆」「超反重加速」。沒有增益時是空字串。"""
        return _buff_tags(mode, p, path, land, skills, aspect)

    def done(mode: str, p: Dict[str, Any], why: str, path: List[Tuple[float, float]], target: Any = None,
             others: Sequence[Dict[str, Any]] = ()) -> Tuple[Optional[Dict[str, Any]], str]:
        note = _land_note(land, skills, mode, applied="gain" in p or not (RP.mines_of(land, skills) or RP.dwalls_of(land, skills)),
                          **({} if tab is None else {"dw_long": True}))
        if tab is not None:
            i = RP.dw_at(tab, p["deg"])
            dmg = float(tab["p75"][i]) * tab["damage"]
            p = dict(p, dw_long=_r(tab["mean"][i]), dw_p75=int(tab["p75"][i]), dw_dmg=round(dmg), dw_die=_r(tab["die"][i]),
                     hp_now=round(tab["hp"]), hp_src=str(dw.get("src") or ""))
            why += (f"；預估整發撞傷害壁 {p['dw_long']:.1f} 次（偏多時 {p['dw_p75']} 次＝−{p['dw_dmg']}），現有血量 {p['hp_now']}"
                    f"（{HP_SRC_ZH.get(p['hp_src'], p['hp_src'])}）" + ("，可能扣光" if tab["veto"][i] else ""))
        text = (f"{head}：{'；'.join(tried) + '；' if tried else ''}{why}{nom_text(p)}{threat_text(mode, p)}{buff_tags(mode, p, path)}"
                + (f"（{note}）" if note else ""))
        out = dict(p, mode=mode, why=text, path=path, kind=kind or "unknown", me=me, targets=targets, target=target,
                   others=list(others), wps=list(wps), hits=p.get("hits", 0.0), boss=p.get("boss", 0.0))
        if not math.isfinite(out["deg"]):
            return None, "算出來的方向不是數字"
        try:
            json.dumps(out, allow_nan=False)        # 要寫進紀錄和狀態檔：轉不成 JSON 的就不用
        except (TypeError, ValueError) as e:
            return None, f"結果轉不成紀錄（{e}）"
        return out, ""

    # 撞兩個隊友那層因為會撞傷害壁被否決的線，留給 give_up 比；有血量預算、或沒有會扣血的傷害壁時不留
    walled: Optional[List[Dict[str, Any]]] = [] if dw is None and RP.dwalls_of(land, skills) else None
    combo_tried: List[bool] = []    # 撞兩個隊友只算一次（先清小怪已經找過，後面的層不重找、不重寫原因）

    def try_combo(prefix: str) -> Optional[Tuple[Optional[Dict[str, Any]], str]]:
        if combo_tried:
            return None
        combo_tried.append(True)
        cw: List[str] = []
        c = _combo(start, allies_d, targets, kind, aspect, field, land, skills, cw, **({} if tab is None else {"dw_tab": tab}),
                   **({} if walled is None else {"walled": walled}))
        if not c:
            tried.append(cw[0] if cw else "撞兩個隊友找不到前後 1 度都穩的方向" if len(allies_d) >= 2 else "看到的隊友不到 2 顆，不能撞兩個")
            return None
        who = "、".join(map(str, c["allies"]))
        return done("combo", c, f"{prefix}撞第 {who} 顆隊友觸發友情，{c['deg']:.1f}°（{TIER_ZH.get(c.get('tier'), '')}，"
                                f"離碰不到還有 {c['margin']:.0f}u，{c['reach']:.0f}u 內撞到）", c["path"], target=list(c["allies"]))

    def fmt(p: Dict[str, Any]) -> str:
        return f"{p['deg']:.0f}°，{_stats(p)}"

    def first_ok(ok: List[Dict[str, Any]], claim: str) -> Tuple[Optional[Dict[str, Any]], List[Tuple[float, float]], List[Dict[str, Any]]]:
        """門檻都過的候選裡，第一個「畫出的路線不退化、標稱線也真的碰到 why 主張的目標」的 → (候選＋nominal 欄位, path, 其他過門檻的)。
        球型未知時貫通、反射兩條線都要不退化、標稱線都要碰到（不知道實際是哪一種）；path 畫的是反射的。
        claim：boss（碰到任一 BOSS）／pin（碰到 best_boss 那一隻）／wp（貫通球心進到弱點 WP_R）／enemy（碰到任一敵人）／mob（碰到非 BOSS 敵人）／
        mwp（wp_all_enemies 重跑：打到 ≥1 個弱點——反射球撞宿主敵人時在弱點側也算——或碰到 ≥1 隻帶弱點的敵人）／
        mwp_side（同 mwp 重跑，但一定要打到 ≥1 個弱點）／heart（吃到 land 的任一個愛心）／pad（只數 land 裡的愛心板）。"""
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
            # 愛心板觸發的 heal_heart（claim＝pad）：標稱線只數愛心板（一般愛心不算吃到主張的目標）；其他和以前一樣用整份 land
            nl = dict(land, hearts=pads) if claim == "pad" else land
            nom = {k: nominal(start, p["deg"], targets, k, aspect, field, nl, skills, paths[k],
                              **({"wp_all_enemies": True} if claim in ("mwp", "mwp_side") else {}))
                   for k in sorted(paths)}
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

    def layer(kd: str, focus: str, gate: Any, claim: str, tg: Optional[List[Dict[str, Any]]] = None, hearts: Sequence[Any] = (),
              wp_all: bool = False):
        """plan 來的一層：planner.plan（敵人用 tg，預設 pt）→ 門檻 gate → first_ok(claim)。回 (p, path, others, ps, ok)。
        有倒數 1 威脅怪加權、但加權後沒有任何線能用時，拿掉威脅怪的 weight 再找一次（加權只用來排先後，不能讓原本有的穩健線消失：
        小怪加權會把打 BOSS 的候選擠出 PLAN_TOP）；找到時 why 寫明。沒有加權時只跑一次，和原本一樣。
        傷害壁／地雷扣分（2026-12-10）同理：扣分後沒有任何線能用時，改用不扣分的盤面（land 只拿掉對這顆球是 hazard 的 damage_walls／mines，增益的留著）再找一次
        （扣分會把過門檻的候選擠出 PLAN_TOP；扣分只能排先後，不能讓本來有的線消失），找到時 why 寫明。沒有要扣分的傷害壁／地雷時不多跑。"""
        tg = pt if tg is None else tg

        def attempt(tg_: List[Dict[str, Any]], land_: Dict[str, Any]):
            ps_ = _plan(start, allies, tg_, kd, aspect, focus, field, land_, skills, hearts, wp_all,
                        **({} if tab is None else {"dw_tab": tab})) if (targets or hearts) else []
            ok_ = [q for q in ps_ if gate(q)]
            return (*first_ok(ok_, claim), ps_, ok_)

        first = attempt(tg, land)
        if first[0] or not targets:
            return first
        retry: List[Tuple[List[Dict[str, Any]], Dict[str, Any], str]] = []
        tg0 = [{k: v for k, v in e.items() if k != "weight"} if (e.get("urgent") is True and not e.get("boss") and "weight" in e) else e for e in tg]
        weighted = not hearts and not all(a is b for a, b in zip(tg, tg0))
        if weighted:
            retry.append((tg0, land, "倒數 1 威脅怪加權後沒有能用的線，這一層改用不加權的選線"))
        if RP.mines_of(land, skills) or (RP.dwalls_of(land, skills) and tab is None):
            # 有血量預算時傷害壁的扣分和否決看 tab：damage_walls 留著，plan 才會另外算扣分前的 gain（不然變成扣分擋線）。
            # 只拿掉對這顆球是 hazard（會扣分）的那一種：另一種若是增益（掃雷撿地雷、超反傷害壁蹭牆）要留著，
            # 不然重找時 buffs_of 拿不到、排序和 why 的增益標籤對不上
            pol = RP.terrain_policy(skills)
            drop = {k for k, t in (("mines", "mine"), ("damage_walls", "damage_wall")) if pol[t] == RP.HAZARD and (tab is None or k == "mines")}
            nt = {k: v for k, v in land.items() if k not in drop}
            msg = ("傷害壁／地雷" if tab is None else "地雷") + "扣分後沒有能用的線，這一層改用不扣分的選線（線上的" + (
                "傷害壁／地雷" if tab is None else "地雷") + "照樣會碰到" + (
                "；掃雷／超反傷害壁的增益照樣算）" if RP.DAMAGE_BUFF in (pol["mine"], pol["damage_wall"]) else "）")
            retry.append((tg, nt, msg))
            if weighted:
                retry.append((tg0, nt, msg + "，也不加威脅怪權重"))
        for tg_, land_, msg in retry:
            got = attempt(tg_, land_)
            if got[0]:
                tried.append(msg)
                return got
        return first

    unknown_note = "（球型未知：貫通、反射各自都過門檻，兩種的標稱線也都要碰到目標；畫的是反射的路線）" if not kind else ""

    def give_up() -> Tuple[Optional[Dict[str, Any]], str]:
        """上面的層都沒有線。沒有血量預算：回 None（tactics 退回最近隊友／最近敵人，和以前一樣），只有一個例外（2026-12-14）：
        盤面有會扣血的傷害壁、關卡沒有 dw_damage 時，撞兩個隊友的線是因為撞傷害壁被否決的，而「最近隊友」整條標稱線撞得更多次，
        就保留被否決裡撞最少的那條（一樣多或退路比較少時照舊退回最近隊友）。
        有血量預算時那條退路不看傷害壁，所以在這裡自己挑（dw_safe），每一條都有看得到的目標：
        1. 不會扣光血、碰得到敵人（機率 ≥DW_SAFE_REACH、標稱線也碰到）的線裡分數最高的（分數已扣掉撞壁的血）；
        2. 直接瞄每一顆隊友、每一隻敵人，往兩邊各 DW_AIM_DEG 度，不會扣光血的裡面撞得最少的；
        3. 全部都可能扣光血：扣光機率最低的（碰敵人機率 ≥DW_LAST_REACH 而且標稱線碰到敵人的方向，加上第 2 項那些）；
           扣光機率差不到 DW_DIE_TIE 的（模擬誤差內）先選穩定碰得到敵人的，再選撞得最少的。"""
        fail = (None, head + "：" + "；".join(tried))
        if tab is None:
            from ms.battle import tactics as TC
            n_ = TC.nearest_ally(me, balls, aspect) if walled else None
            if n_ is None:
                return fail

            def walls(deg: float) -> int:
                """這個方向的標稱線整條撞幾次傷害壁（球型未知：反射、貫通加起來）。兩條線都用這個數，不拿 dw_touch（只看開頭那段）來比。"""
                return sum(nominal(start, deg, targets, k, aspect, field, land, skills,
                                   _plan_path(start, deg, targets, k, aspect, field, land, skills))["dw"] for k in ([kind] if kind else ["bounce", "pierce"]))
            near = TC.direction(start, allies_d[n_], aspect)
            c = min(walled, key=lambda q: walls(q["deg"]))
            less, more = walls(c["deg"]), walls(near)
            if more <= less:
                return fail
            both = "" if kind else "（反射、貫通合計）"
            return done("combo", c, f"最近隊友（第 {n_} 顆，{near:.1f}°）那條線撞傷害壁 {more} 次，比較多{both}，所以保留撞牆 {less} 次的這條："
                                    f"撞第 {'、'.join(map(str, c['allies']))} 顆隊友觸發友情，{c['deg']:.1f}°（{TIER_ZH.get(c['tier'], '')}）",
                        TC.combo_path(start, c, targets, aspect, field, land, skills), target=list(c["allies"]))
        p, path, others, ps, ok = layer(kind, "balance", lambda q: q["reach"] >= DW_SAFE_REACH and both_kinds(q, "hits", 0.0, DW_SAFE_REACH), "enemy")
        if p:
            return done("dw_safe", p, f"改找撞傷害壁少、仍碰得到敵人的線 {fmt(p)}{unknown_note}", path, others=others)
        kds = [kind] if kind else ["bounce", "pierce"]

        def foe(deg: float, j: Optional[int] = None) -> Optional[Dict[str, Any]]:
            """標稱線（每種球型）都碰到敵人（j：指定那一隻）而且不退化 → 候選；不然 None。"""
            paths = {k: _plan_path(start, deg, targets, k, aspect, field, land, skills) for k in kds}
            if any(degenerate(q, aspect) for q in paths.values()):
                return None
            nom = {k: nominal(start, deg, targets, k, aspect, field, land, skills, paths[k]) for k in kds}
            if not all((v["hits"] if j is None else v["per"][j]) >= 1 for v in nom.values()):
                return None
            return {"p": {"deg": deg, "allies": 0.0, "nominal": dict(claim="enemy", by_kind=nom)}, "path": paths[kds[0]],
                    "target": None if j is None else [targets[j].get("x"), targets[j].get("y")],
                    "txt": "敵人" if j is None else "BOSS" if targets[j].get("boss") else "小怪"}

        def near(q: Tuple[float, float]) -> List[float]:
            """起點 → 目標的方向，往兩邊各 DW_AIM_DEG 度的整數角度。"""
            (ax, ay), (bx, by) = RP.to_u(*start, aspect), RP.to_u(*q, aspect)
            d = round(math.degrees(math.atan2(ay - by, bx - ax)))
            return [float((d + o) % 360) for o in range(-DW_AIM_DEG, DW_AIM_DEG + 1)]

        key = lambda deg: (bool(tab["veto"][int(deg)]), float(tab["die"][int(deg)]), float(tab["mean"][int(deg)]))
        cands: List[Tuple[Tuple, float, Any]] = []          # (排序鍵, 角度, 怎麼確認碰得到目標)
        for n_, q in allies_d.items():
            for deg in near(q):
                if n_ in RP.combo_at(start, allies_d, targets, kind, aspect, deg, field, land, skills):
                    cands.append((key(deg), deg, ("ally", n_)))
        for j, e in enumerate(targets):
            x, y, _hw, _hh = RP.box_of(e, aspect)
            cands += [(key(deg), deg, ("foe", j)) for deg in near((x / RP.W, y * aspect / RP.W))]

        def first(cs: List[Tuple[Tuple, float, Any]]) -> Optional[Dict[str, Any]]:
            for _k, deg, (what, v) in sorted(cs, key=lambda c: c[0]):
                if what == "ally":
                    return {"p": {"deg": deg, "allies": [v]}, "path": _plan_path(start, deg, targets, kind, aspect, field, land, skills), "target": [v],
                            "txt": f"第 {v} 顆隊友"}
                got_ = foe(deg, v)
                if got_:
                    return got_
            return None

        c = first([q for q in cands if not q[0][0]])
        if c:
            return done("dw_safe", c["p"], f"沒有撞壁少又穩定碰得到敵人的線，改瞄{c['txt']}（前後 {DW_AIM_DEG} 度、換目標找撞傷害壁最少的）"
                                           f"{c['p']['deg']:.0f}°", c["path"], target=c["target"])
        reach = RP.reach_map(start, targets, kind, aspect, field, land, skills)
        pool = cands + [(key(float(d)), float(d), ("foe", None)) for d in range(360) if reach[d] >= DW_LAST_REACH]
        least = min((q[0][1] for q in pool), default=0.0)
        # 扣血比例封頂 1：多半會扣光時幾乎都一樣，比不出誰撞得少，直接比平均次數；活下來的機會過半時才先看扣血比例（少撞一點但比較會死的不要）
        alive = least < 0.5
        c = first([((max(q[0][1], least + DW_DIE_TIE), reach[int(q[1])] < DW_SAFE_REACH,
                     float(tab["frac"][int(q[1])]) if alive else 0.0, q[0][2]), *q[1:]) for q in pool])
        if c:
            return done("dw_safe", c["p"], f"每條碰得到目標的線都可能扣光血，挑撞傷害壁最少的：瞄{c['txt']} {c['p']['deg']:.0f}°"
                                           f"（扣光機率 {tab['die'][int(c['p']['deg'])]:.0%}）", c["path"], target=c["target"])
        return fail

    # ---------- 殘血：最先找吃得到愛心的線（HP 看不清楚、沒有愛心時整段跳過，和以前逐字相同） ----------
    hearts = [q for q in land.get("hearts") or () if isinstance(q, dict)]
    pads = [q for q in hearts if q.get("kind") == "panel"]       # 愛心板（可重複踩）
    if isinstance(hp, dict) and hp.get("low") is True:
        hp_txt = f"HP 約 {float(hp['ratio']):.0%}" if isinstance(hp.get("ratio"), (int, float)) else "HP 很低"
        if hearts:
            seen = f"看到愛心 {len(hearts)} 個" + (f"（其中愛心板 {len(pads)} 個）" if pads else "")
            p, path, others, ps, ok = layer(kind, "balance", lambda q: q.get("heart", 0.0) >= HEART_REACH_MIN, "heart", hearts=hearts)
            if p:
                return done("heal_heart", p, f"殘血優先吃愛心補血（{hp_txt}，{seen}）{fmt(p)}{unknown_note}"
                                             f"（愛心加分 {HEART_W:g}；門檻：吃到愛心機率 ≥{HEART_REACH_MIN:.0%}、標稱線要吃到）",
                            path, target=_heart_target(hearts, path, aspect), others=others)
            tried.append(f"殘血（{hp_txt}）但吃愛心的線不夠穩" + (f"（{seen}）" if pads else "") + (f"（最好的 {fmt(ps[0])}）" if ps else ""))
        else:
            tried.append(f"殘血（{hp_txt}）但沒看到愛心或愛心板")
    elif pads and hp_sure(hp) and float(hp["ratio"]) < HEAL_PANEL_LOW:
        # 愛心板可重複踩：HP 確定 < HEAL_PANEL_LOW 就去踩（一般愛心不算：plan、標稱線、target 都只看板）
        hp_txt = f"HP 約 {float(hp['ratio']):.0%}＜{HEAL_PANEL_LOW:.0%}"
        p, path, others, ps, ok = layer(kind, "balance", lambda q: q.get("heart", 0.0) >= HEART_REACH_MIN, "pad", hearts=pads)
        if p:
            return done("heal_heart", p, f"血量偏低踩愛心板補血（{hp_txt}，看到愛心板 {len(pads)} 個，板子踩了還在）{fmt(p)}{unknown_note}"
                                         f"（愛心板加分 {HEART_W:g}；門檻：踩到愛心板機率 ≥{HEART_REACH_MIN:.0%}、標稱線要踩到板）",
                        path, target=_heart_target(pads, path, aspect), others=others)
        tried.append(f"血量偏低（{hp_txt}）但踩愛心板的線不夠穩" + (f"（最好的 {fmt(ps[0])}）" if ps else ""))

    # ---------- 小怪波 ----------
    if not boss:
        def clear() -> Optional[Tuple[Optional[Dict[str, Any]], str]]:
            p, path, others, ps, ok = layer(kind, "balance", lambda q: q["reach"] >= CLEAR_REACH_MIN and q["hits"] >= CLEAR_HITS_MIN
                                            and q.get("p25_hits", 0.0) >= CLEAR_P25_HITS_MIN
                                            and both_kinds(q, "hits", CLEAR_HITS_MIN, CLEAR_REACH_MIN), "enemy")
            if p:
                return done("clear_balance", p, f"清怪＋帶隊友的穩健線 {fmt(p)}{unknown_note}"
                            f"（門檻：碰敵人 ≥{CLEAR_HITS_MIN:g} 次、機率 ≥{CLEAR_REACH_MIN:.0%}、最差四分之一 ≥{CLEAR_P25_HITS_MIN:g} 次）",
                            path, others=others)
            tried.append("清怪線不夠穩" + (f"（最好的 {fmt(ps[0])}）" if ps else "（畫面上沒有敵人）" if not targets else "（算不出路線）"))
            return None

        def multi() -> Optional[Tuple[Optional[Dict[str, Any]], str]]:
            need = MWP_MULTI_MIN if len(wps) >= 2 else MWP_SINGLE_MIN
            rule = "反射球撞任何敵人都看牠自己的弱點側" if kind == "bounce" else "貫通球心穿進弱點才算"
            p, path, others, ps, ok = layer(kind, "multi_wp", lambda q: q["reach"] >= CLEAR_REACH_MIN and q.get("distinct_wp", 0.0) >= need
                                            and q.get("p25_distinct_wp", 0.0) >= MWP_P25_MIN, "mwp", wp_all=True)
            if p:
                return done("multi_wp", p, f"多弱點同時打（看到弱點 {len(wps)} 個；{rule}）{fmt(p)}"
                            f"（門檻：平均打到不同弱點 ≥{need:g} 個、最差四分之一 ≥{MWP_P25_MIN:g} 個、碰到敵人機率 ≥{CLEAR_REACH_MIN:.0%}）",
                            path, others=others)
            # 放寬層（MWP_RELAX_*）：同一份 plan 結果（不重跑），原門檻沒過、但已經穩定刷弱點的線；標稱線一定要真的打到弱點（mwp_side）
            rel = [q for q in ps if not any(q is o for o in ok) and q["reach"] >= CLEAR_REACH_MIN
                   and q.get("wp_hits", 0.0) >= MWP_RELAX_WP_HITS and q.get("distinct_wp", 0.0) >= MWP_RELAX_DWP
                   and q.get("p25_distinct_wp", 0.0) >= MWP_P25_MIN]
            if rel:
                p, path, others = first_ok(rel, "mwp_side")
                if p:
                    return done("multi_wp", p, f"多弱點同時打（看到弱點 {len(wps)} 個；{rule}；平均不同弱點 {p['distinct_wp']:.2f} 個未達 {need:g}，"
                                f"但已穩定刷弱點，用放寬門檻）{fmt(p)}"
                                f"（放寬門檻：刷弱點 ≥{MWP_RELAX_WP_HITS:g} 次、平均打到不同弱點 ≥{MWP_RELAX_DWP:g} 個、最差四分之一 ≥{MWP_P25_MIN:g} 個、"
                                f"碰到敵人機率 ≥{CLEAR_REACH_MIN:.0%}、標稱線要真的打到弱點）",
                                path, others=others)
            tried.append("多弱點線不夠穩" + (f"（最好的 {fmt(ps[0])}）" if ps else "（算不出路線）"))
            return None

        order = ((clear, lambda: try_combo("小怪清場：")) if act == "panels_first" else
                 (multi, clear, lambda: try_combo("小怪清場：")) if act == "weakpoint_first" else (lambda: try_combo("小怪清場："), clear))
        if combo_only and not kind and act == "auto":
            order = order[:1]
        for step in order:
            got = step()
            if got:
                return got
        return give_up()

    # ---------- BOSS 戰＋關卡規則先清小怪：撞兩個隊友 → 清小怪（BOSS 降權、要碰到小怪）→ 都不行照下面的 BOSS 戰情境 ----------
    if act == "mobs_first":
        got = try_combo("關卡規則先清小怪：")
        if got:
            return got
        p, path, others, ps, ok = layer(kind, "balance", lambda q: q["reach"] >= CLEAR_REACH_MIN and q["hits"] - q["boss"] >= CLEAR_HITS_MIN
                                        and q.get("p25_hits", 0.0) >= CLEAR_P25_HITS_MIN
                                        and both_kinds(q, "hits", CLEAR_HITS_MIN, CLEAR_REACH_MIN), "mob")
        if p:
            return done("clear_balance", p, f"關卡規則先清小怪：清小怪＋帶隊友的穩健線 {fmt(p)}{unknown_note}"
                        f"（BOSS 權重 ×{MOBS_FIRST_BOSS_W:g}；門檻：碰小怪 ≥{CLEAR_HITS_MIN:g} 次、機率 ≥{CLEAR_REACH_MIN:.0%}、"
                        f"最差四分之一碰敵人 ≥{CLEAR_P25_HITS_MIN:g} 次）", path, others=others)
        tried.append("先清小怪的線不夠穩" + (f"（最好的 {fmt(ps[0])}）" if ps else "") + "，改照 BOSS 戰")

    # ---------- BOSS 戰＋貫通 ----------
    if kind == "pierce":
        if wps:
            p, path, others, ps, ok = layer(kind, "weakpoint", lambda q: q.get("wp_hits", 0.0) >= WP_PIERCE_MIN, "wp")
            if p:
                return done("pierce_weakpoint", p, f"貫通穿弱點（看到弱點 {len(wps)} 個）{fmt(p)}（門檻：刷弱點 ≥{WP_PIERCE_MIN:g} 次）",
                            path, others=others)
            tried.append("穿弱點線過門檻的都不能用（原因見前面）" if ok else
                         f"穿弱點線刷不夠（最好 {max((p.get('wp_hits', 0.0) for p in ps), default=0.0):.2f} 次＜{WP_PIERCE_MIN:g}）")
        else:
            tried.append("沒看到弱點")
        p, path, others, ps, ok = layer(kind, "balance", lambda q: q["boss"] >= BOSS_HITS_MIN and q["reach"] >= BOSS_REACH_MIN, "boss")
        if p:
            return done("pierce_boss", p, f"貫通打 BOSS 本體＋帶隊友 {fmt(p)}"
                        f"（門檻：BOSS ≥{BOSS_HITS_MIN:g} 次、機率 ≥{BOSS_REACH_MIN:.0%}）", path, others=others)
        tried.append("BOSS 本體線不夠穩" + (f"（最好的 {fmt(ps[0])}）" if ps else ""))
        got = try_combo("改")
        return got if got else give_up()

    # ---------- BOSS 戰＋反射 ----------
    if kind == "bounce":
        p, path, others, ps, ok = layer(kind, "pin", lambda q: q["reach"] >= PIN_REACH_MIN and q["boss"] >= PIN_BOSS_MIN
                                        and q.get("p25_boss", 0.0) >= PIN_P25_BOSS_MIN and q.get("best_boss", -1) >= 0
                                        and (q["best_boss_hits"] >= PIN_HITS_MIN or q.get("wp_hits", 0.0) >= PIN_WP_MIN), "pin")
        if p:
            tgt = targets[p["best_boss"]]
            return done("bounce_pin", p, f"反射卡點（連打 BOSS，最多的那隻 {p['best_boss_hits']:.1f} 次）{fmt(p)}"
                        f"（門檻：BOSS ≥{PIN_BOSS_MIN:g} 次、同一隻 BOSS ≥{PIN_HITS_MIN:g} 次或弱點 ≥{PIN_WP_MIN:g} 次、"
                        f"機率 ≥{PIN_REACH_MIN:.0%}、最差四分之一 BOSS ≥{PIN_P25_BOSS_MIN:g} 次）",
                        path, target=[tgt.get("x"), tgt.get("y")], others=others)
        tried.append("沒有穩健的 BOSS 卡點，不賭針孔反射" + (f"（最好的 {fmt(ps[0])}）" if ps else ""))
        got = try_combo("改")
        if got or act != "weakpoint_first":
            return got if got else give_up()
        # 關卡規則多弱點同時打：卡點、撞兩個隊友都不行，再找清怪的穩健線（auto 到這裡就無解）
        p, path, others, ps, ok = layer(kind, "balance", lambda q: q["reach"] >= CLEAR_REACH_MIN and q["hits"] >= CLEAR_HITS_MIN
                                        and q.get("p25_hits", 0.0) >= CLEAR_P25_HITS_MIN, "enemy")
        if p:
            return done("clear_balance", p, f"改打敵人＋帶隊友的穩健線 {fmt(p)}"
                        f"（門檻：碰敵人 ≥{CLEAR_HITS_MIN:g} 次、機率 ≥{CLEAR_REACH_MIN:.0%}、最差四分之一 ≥{CLEAR_P25_HITS_MIN:g} 次）",
                        path, others=others)
        tried.append("清怪線不夠穩" + (f"（最好的 {fmt(ps[0])}）" if ps else ""))
        return give_up()

    # ---------- BOSS 戰＋球型未知：先撞兩個隊友，找不到才找兩種球型都過門檻的線（先打 BOSS／先踩板時反過來） ----------
    combo_first = act not in ("boss_first", "panels_first")
    if combo_first:
        got = try_combo("球型未知先找友情：")
        if got:
            return got
        if combo_only:
            return give_up()
    p, path, others, ps, ok = layer("", "balance", lambda q: q["boss"] >= BOSS_HITS_MIN and q["reach"] >= BOSS_REACH_MIN
                                    and both_kinds(q, "boss", BOSS_HITS_MIN, BOSS_REACH_MIN), "boss")
    if p:
        return done("unknown_balance", p, f"貫通、反射都打得到 BOSS 的線 {fmt(p)}{unknown_note}"
                    f"（門檻：BOSS ≥{BOSS_HITS_MIN:g} 次、機率 ≥{BOSS_REACH_MIN:.0%}，兩種球型各自都要過）", path, others=others)
    tried.append("兩種球型都打得到 BOSS 的線找不到" + (f"（最好的 {fmt(ps[0])}）" if ps else ""))
    if not combo_first:
        got = try_combo("改")
        if got:
            return got
    return give_up()


def _buff_tags(mode: str, p: Dict[str, Any], path: Sequence[Tuple[float, float]], land: Dict[str, Any], skills: Sequence[str],
               aspect: float) -> str:
    """decide 的 why 標籤（2026-12-11，planner.terrain_policy 的增益型地形）：
    - 「掃雷增傷」：標稱線（零誤差、畫出的那條）上掃雷／超掃雷的增傷真的發生（打到敵人時有存貨）；combo 看撞隊友那段撿到地雷。
    - 「超反傷先蹭牆」：標稱線先碰傷害壁、之後打到敵人有增傷；combo 看撞隊友那段蹭到傷害壁。
    - 「超反重加速」：畫出的線從外面進到重力圈（這一發的路程放大過）。
    倍數都是暫定值。這顆球沒有增益型能力時一定是空字串（why 和以前一樣）。"""
    from ms.battle import planner as RP
    pol = RP.terrain_policy(skills)
    if RP.DAMAGE_BUFF not in (pol["mine"], pol["damage_wall"]) and pol["gravity"] != RP.SPEED_BUFF:
        return ""
    tags: List[str] = []
    if mode == "combo":
        if p.get("buff_pick", 0) > 0:
            if pol["mine"] == RP.DAMAGE_BUFF and land.get("mines"):
                tags.append("掃雷增傷：撞隊友途中先撿地雷（之後打敵人增傷）")
            if pol["damage_wall"] == RP.DAMAGE_BUFF and land.get("damage_walls"):
                tags.append("超反傷先蹭牆：撞隊友途中先碰傷害壁")
    else:
        bk = ((p.get("nominal") or {}).get("by_kind") or {})
        msb = max((v.get("ms_buff", 0) for v in bk.values()), default=0)
        if msb:
            pk = max((v.get("ms_picked", 0) for v in bk.values()), default=0)
            tags.append(f"掃雷增傷：標稱線" + (f"先撿 {pk} 個地雷，" if pk else "帶著開場存貨，") + f"打敵人增傷 {msb} 下（×{RP.MS_HIT_MULT:g}）")
        sdb = max((v.get("sdw_buff", 0) for v in bk.values()), default=0)
        if sdb:
            tags.append(f"超反傷先蹭牆：標稱線先碰傷害壁，之後打敵人增傷 {sdb} 下（×{RP.SUPER_DW_MULT:g}）")
    if pol["gravity"] == RP.SPEED_BUFF and path and _enters_circle(path, land.get("gravities") or (), aspect):
        tags.append(f"超反重加速：線進重力圈後剩下路程 ×{RP.SUPER_GRAV_DIST_MULT:g}")
    return "".join(f"［{t}］" for t in tags)


def _enters_circle(path: Sequence[Tuple[float, float]], circles: Sequence[Any], aspect: float) -> bool:
    """畫出的線（遊戲座標）有沒有在某一段從外面進到任何一個圈（u）裡（同 planner 的超反重力：起點在圈裡不算，離開後再進去算）。"""
    from ms.battle import planner as RP
    cs = RP._circles(circles, None)
    pts = [RP.to_u(x, y, aspect) for x, y in path]
    for a, b in zip(pts, pts[1:]):
        L = math.dist(a, b)
        if L < 1e-9:
            continue
        vx, vy = (b[0] - a[0]) / L, (b[1] - a[1]) / L
        for gx, gy, gr in cs:
            m = (gx - a[0]) * vx + (gy - a[1]) * vy
            q = m * m - ((gx - a[0]) ** 2 + (gy - a[1]) ** 2 - gr * gr)
            if q > 0 and 0 < m - math.sqrt(q) < L:
                return True
    return False


def _wf_skip(boss: bool, wps: Sequence[Any], kind: str) -> str:
    """weakpoint_first 這一發不適用的原因（decide 的 head 用）。"""
    if boss:
        return "BOSS 戰只有反射球才改順序" if kind else "BOSS 戰球型未知"
    return "沒看到弱點" if not wps else "球型未知"


def hp_sure(hp: Any) -> bool:
    """hp.read 的結果是確定的比例：ratio 是有限數、不是「至少」（at_least）、這台驗證過（low 是 True／False，不是 None）。"""
    if not isinstance(hp, dict) or hp.get("at_least") is True or hp.get("low") not in (True, False):
        return False
    r = hp.get("ratio")
    return isinstance(r, (int, float)) and not isinstance(r, bool) and math.isfinite(float(r))


def _heart_target(hearts: List[Dict[str, Any]], path: Sequence[Tuple[float, float]], aspect: float) -> List[float]:
    """heal_heart 的 target：畫出的線經過最近的那顆愛心 [x, y]（遊戲座標，和 bounce_pin 的 target 同格式）。"""
    from ms.battle import planner as RP
    pts = [RP.to_u(x, y, aspect) for x, y in path]
    d = lambda q: min((RP._seg_d((float(q["x"]), float(q["y"])), a, b)[0] for a, b in zip(pts, pts[1:])), default=math.inf)
    q = min(hearts, key=d)
    return [round(float(q["x"]) / RP.W, 4), round(float(q["y"]) * aspect / RP.W, 4)]


def decide_image(a: Any, stage: str, me: int, balls: Dict[int, Any], kind: str = "", skills: Sequence[str] = (),
                 field: Optional[Sequence[float]] = None, hp: Any = None) -> Tuple[Optional[Dict[str, Any]], str]:
    """離線用：一張 view.load 的陣列直接決策（測試、抽檢圖）。field 沒給就用這張圖高認得的那台（terrain.field_of），
    認不得才用 iPhone 8 量過的；aspect＝陣列寬/高。hp：hp.read 的結果（沒給＝不看 HP，和以前一樣）。"""
    from ms.battle import terrain as TR
    from ms.core.devices import PROFILES
    targets, land = scene(a, stage, balls=balls)          # ONNX 一次
    field = field or TR.field_of(int(a.shape[0])) or PROFILES["iphone8"]["field"]
    return decide(targets, land, kind, skills, me, balls, field, a.shape[1] / a.shape[0], hp=hp)


def plan_smart(dev: Any, stage: Dict[str, Any], me: int, balls: Dict[int, Any], account: str = "",
               helper: str = "", items: Any = None, hp_state: Optional[Dict[str, Any]] = None,
               combo_only: bool = False) -> Tuple[Optional[Dict[str, Any]], str]:
    """智慧戰術：回 ({deg, mode, why, path, …}, "")；沒有穩健的路線回 (None, 原因)，tactics.choose 會走安全退路。
    只用在量過牆的裝置（devices 的 field）。單人主迴圈（loop.py）、連線（farm_coop.py）用。
    敵人另外寫入攻擊倒數（countdown.attach_countdowns 的 cd／cds／urgent；失敗不影響決策），倒數 1 的非 BOSS 敵人 weight＝THREAT_W
    （mark_threats）；關卡優先序看 stage_priority(stage)。回傳的 targets 保留 cd／urgent（抽檢圖、出手紀錄用）。
    items（這張圖的全文辨識結果）、hp_state（這一場記住的血量）：dw_ctx 給，關卡有 dw_damage 時算傷害壁血量預算用；沒給就只看血條。"""
    from ms.battle import view as V
    from ms.battle import tactics as TC
    field = dev.profile.get("field")
    if not field:
        return None, "這台還沒量過牆的位置"
    if me not in balls:
        return None, "這一回合還沒看到自己的球"
    try:
        a = V.load(dev.last_png, dev.rect)
        targets, land = scene(a, stage.get("id", ""), balls=balls)
        try:
            from ms.battle import countdown as CD
            mark_threats(CD.attach_countdowns(a, targets))
        except Exception:            # 倒數認不出不能擋出手：照沒有倒數決策（attach_countdowns 本身也吞例外）
            pass
        kind, skills = TC.ball_kind(stage, me, account, helper)
        pri, src = stage_priority(stage)
        try:
            from ms.battle import hp as HP
            hp = HP.read(a)
        except Exception:            # HP 讀不到＝未知，照沒有 HP 決策
            hp = None
        dmg = stage_dw_damage(stage)
        kw: Dict[str, Any] = {"combo_only": True} if combo_only else {}
        if dmg:
            from ms.battle import hp as HP
            kw["dw"] = dict(HP.now(hp_state, items, int(a.shape[0]), hp), damage=dmg)
        return decide(targets, land, kind, skills, me, balls, field, dev.aspect(), priority=pri, rule_src=src, hp=hp, **kw)
    except Exception as e:
        return None, f"計算失敗（{type(e).__name__}: {e}）"
