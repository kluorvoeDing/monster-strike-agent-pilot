"""
自動選路線（2026-11-30，設計與驗證進度見 docs/ROUTE_PLAN.md）。純計算，不碰手機。

輸入：自己的球、隊友、敵人的位置（遊戲座標）和球型（反射 bounce／貫通 pierce）。
做法：360 個方向各加上隨機誤差（角度、敵人位置、大小）模擬很多次，取平均分數。
敵人的位置只是從血條推估的，碰到敵人之後的方向會差很多；只看一條理想路線，會挑到「剛好擦到」的假答案。
所以選出來的是「稍微偏一點也還是好」的方向：例如敵人和牆之間來回（卡點）、敵人之間來回、一路經過很多敵人。

單位：寬 750 的像素（u）。和裝置解析度無關，只要給遊戲畫面的寬高比。
"""
import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

W = 750.0
BALL_R = 40.0                 # 球的碰撞半徑。原本從左牆 x≈39 來，現在左牆是 35；撞方塊、敵人的框都是和 40 一起量的，沒有重量之前不要單獨改
# 球心到得了的範圍（x0, x1, y0, y1；750x1334 的遊戲座標）。2026-11-30 用 26 發、77 個點量：貫通型只在牆反彈，平均差 7 u；
# 分兩半交叉驗證（沒有拿來校正的那半）差 5～6 u；26 發有 24 發的實際方向排在前 10%。反射模型中位數只有 0.25。
# 2026-12-01 更正：球號位置每顆歪得不一樣（battle_view.LABEL_DX），修正後用錄影重量：左 35、右 715、上 170、下 944.5。
# 球停在轉送牆上的位置（第 3、4 顆，連續幾十張不動）也一樣。上面那 26 發沒拿來量，平均差 5.0 → 3.6 u。
FIELD = (0.04667, 0.95333, 0.12766, 0.708)
# 一發實際走多遠（u）：2026-11-30 獸族大小姐 25 發量到的，從短到長。和碰幾個敵人、反彈幾次的關係還說不準
# （重力護罩、清關會提早停），所以每次模擬從這裡隨機抽一個，等於「越後面的路越可能走不到」。停在哪裡還不能預測。
PATHS = (604, 716, 771, 788, 881, 899, 906, 1005, 1104, 1239, 1370, 1377, 1440, 1649, 1680, 1759, 1913, 1929,
         2177, 2275, 2307, 2314, 3133, 3241, 3637)
# 敵人的碰撞範圍：**暫時**用圓角矩形（圓角＝球半徑）。只證明下面這幾次像撞平面、不像撞圓形，不是所有敵人都量過。
# 貫通型有沒有碰到敵人也用這個框，所以選的方向也會變（審查：24 張真圖有 6 張第一名差 12 度以上）。2026-12-01 羅亞每秒 30 張錄影：反射型撞 BOSS 和小怪的側面、底面，
# 反彈角和「撞到正直或正橫的牆」只差 0～0.8°，圓形算法差 29～172°。
# 小怪的框（估計半徑 r 的倍數：半寬、半高、中心往上移）是用 2 次碰撞配出來的，**還沒有別的資料驗證**：
# 左側面（中心左 84、上 71 px，所以上面至少要那麼高）、底面（中心下 76 px）；r＝56。
# 沒拿來配參數的新資料只有 1 次：同樣像撞直面（差 2.3°），但在中心左 104 px，所以半寬取兩次的中間值，**位置會差約 10 px**。
# 撞右下角的 1 次也對不上（半寬少約 27 px）。
# 量過的 BOSS 用自己的框（羅亞：assets/boss/roa.npz，數字怎麼來的在 docs/ROUTE_PLAN.md）；沒量過的先用同樣的半寬、半高，中心不動。
BOX, BOX_UP = (0.96, 1.0), 0.36
PATH_U = 1650.0               # 畫線用的路程（中位數）
KINDS = ("pierce", "bounce")  # 貫通（已驗證）／反射（碰敵人彈開，還沒有反射型的球可以驗證）
FOCUS = {                     # 打法：撞隊友只是其中一項分數
    "enemy": {"enemy": 1.0, "boss": 2.5, "repeat": 0.7, "ally": 0.2},
    "balance": {"enemy": 1.0, "boss": 2.0, "repeat": 0.6, "ally": 0.8},
    "ally": {"enemy": 0.5, "boss": 1.0, "repeat": 0.3, "ally": 2.0},
    # 2026-12-07 新增（只在有 weakpoints 時 wp 才有作用；權重是暫定的，沒有實測）
    "weakpoint": {"enemy": 0.6, "boss": 2.0, "repeat": 0.5, "ally": 0.8, "wp": 3.0},    # 貫通刷弱點優先，保留友情
    "pin": {"enemy": 0.8, "boss": 2.5, "repeat": 1.2, "ally": 0.5, "wp": 2.0},          # 反射卡點／弱點側優先
    # 2026-12-10 新增：多弱點同時打（smart 的 weakpoint_first、小怪波；要配 plan(wp_all_enemies=True) 的 dwp／de 才有作用）。
    # 「互相復活、要同時打倒」的小怪：打到幾個「不同」弱點、幾隻「不同」敵人比同一隻打很多下重要，所以 dwp（每個不同弱點）3.0、
    # de（每隻不同敵人，另外加在 enemy 之上）1.0、repeat 壓到 0.3；ally 和 balance 一樣 0.8（友情照樣算分）。**暫定，未實測**。
    "multi_wp": {"enemy": 1.0, "boss": 2.0, "repeat": 0.3, "ally": 0.8, "wp": 0.5, "dwp": 3.0, "de": 1.0},
}
# 通用地形（terrain.find_universal，2026-12-07）：
# 重力護罩：球心在圈內的路程以 GRAV_DRAG 倍扣（圈＝terrain 的 r，框半寬半高平均）；有「反重力」（"gravity"）的球無視。倍數暫定，沒有實測。
# 弱點：球心從外面進到弱點中心 WP_R 以內算命中一次。反射球的球心停在敵人框外 BALL_R，弱點在框裡太深時碰不到（已知限制）。
GRAV_DRAG = 2.5
WP_R = 45.0
WP_CAP = 12                   # 一發最多算幾次弱點命中（和敵人一樣）
# 弱點 → 宿主敵人（wp_all_enemies，2026-12-10）：弱點中心離某隻敵人的碰撞框（box_of，沒加誤差）邊緣 <= WP_HOST_PAD_U 才算那隻的弱點；
# 有好幾隻就取離框邊最近的（一樣近取離框中心近的），一個弱點只屬於一隻。都不夠近＝沒有宿主（只算「球心進 WP_R」）。
# 取值：terrain 認弱點時是 ONNX 框外擴 WP_HOST_PAD 20u；planner 的小怪框比 ONNX 框小（半寬約 54u，ONNX 框半寬、半高平均中位數 72.5u，
# 見 smart.ONNX_ENEMY_REF），差約 18u，所以 20＋20＝40u。暫定，沒有實測。
WP_HOST_PAD_U = 40.0
# 地形（terrain.py）：方塊一律像牆一樣彈開（「反方塊」的球例外）；沒有反傳送的球碰到洞就當成到此為止（會從哪裡出來還不會算）。
# 轉送牆：沒有「反轉送牆」（"wall"）的球碰到，會從其中一個圓盤出來、方向不變；出哪一個還不知道，也當成到此為止。
# 弱點板：踩到之前打敵人只算 DRY 倍，踩到後每多一塊加 STEP。攻略說要先踩板再打弱點，**倍數是暫定的，沒有實測**。
DRY, STEP, MAX_STEP = 0.35, 0.25, 4
# board_v2 新地形（terrain.find_universal，2026-12-08；權重都是暫定的，沒有實測）：
# 盾（shields）：反射球像方塊一樣彈開（框＝ONNX 框，沒有錄影校準）；貫通球穿過。不算命中、不加誤差。
# 傷害壁（damage_walls）：沒有「反傷害壁」（"dw"）的球每撞一次扣 DW_PENALTY 分（「重扣分」：比碰一隻 BOSS 的 2～2.5 分還多）。
#   球照樣反彈（傷害壁不改路線）。damage_wall 是不可靠類別，平常沒有輸出。
# 愛心（hearts）：plan(hearts=…, heart_w=…) 才算；球心離愛心中心 <= BALL_R＋愛心半徑算吃到（每條線吃到任一個加 heart_w 分）。
DW_PENALTY = 3.0
# 地雷（mines，terrain.find_universal，2026-12-10；board_v3 起才可信）：球心離地雷中心 <= BALL_R＋地雷半徑算踩到，每條路每個地雷最多算一次
# （踩到就爆掉，不會再踩第二次）。沒有「反地雷」（"mine"）或「飛行」（"fly"）的球，每踩一個扣 MINE_PENALTY 分，一條路最多算 MINE_CAP 個。
# 不改路線（球照樣直直走過去）。都是暫定值、沒有實測：
# - MINE_PENALTY 1.0＝balance 打法碰一隻小怪的分數。比傷害壁（3.0，一次就比碰 BOSS 還痛）輕：地雷一場有十幾個（機甲的聖誕女王
#   滿場都是），每個都扣 3 分會讓「少踩一個雷」壓過「打不打得到 BOSS」。
# - MINE_CAP 4：滿場地雷時一條路最多扣 4 分（和一次傷害壁＋一隻小怪差不多），超過的再多踩也不再扣，打不打得到目標仍然看得出差別。
# 扣分只影響排序、不會擋線：plan 過濾「v <= 0」看的是扣掉傷害壁、地雷之前的分數（gain），所以滿場地雷／傷害壁也不會變成全部無解
# （無解時 tactics 退回的「最近隊友／最近敵人」根本不看地雷，比扣過分的線更糟）。
# 起點就碰到的地雷（每個方向都一樣，排序沒有資訊）不算。
MINE_PENALTY = 1.0
MINE_CAP = 4
# ---------- 傷害壁血量預算（2026-12-13；關卡檔有寫 dw_damage 才啟用，見 dw_table） ----------
# PATHS／PATH_U（中位 1650u）是別關別隊量的，拿來數傷害壁會嚴重低估，所以**只有傷害壁計次**另外用這個長球程；打怪命中、地雷、停點照舊。
# DW_LONG_U：2026-12-09～12-13 iPhone 8 xmas_queen 第 2、3 顆 8 發的實際掉血（每撞一次 20000；4、≥3、1、≥5、≥5、0、4、≥1 次）對照
# _simulate（含誤差）各球程的平均次數：5000u 貫通平均差 0.41 次、反射 0.89 次（兩種都偏高）；1650u 差 1.88／2.01 次（偏低）。
# 同一批資料定值也同一批量誤差、有 4 發只知道「至少幾次」，不是獨立驗證。
DW_LONG_U = 5000.0
DW_SAMPLES = 16               # 每個整數角度、每種球型模擬幾條；統計時前後 1 度一起算（1:2:1）
DW_LOSS_W = 15.0              # 選線扣分＝「預估扣掉現有血量的比例（扣光＝1）」× 這個。滿血撞 1 次（20%）扣 3 分＝DW_PENALTY；血越少扣越重。暫定
# ---------- 地形對策表（terrain_policy，2026-12-11）：每種地形對這顆球是 hazard（照舊扣分／物理）、ignore（沒事）、
# damage_buff（碰了打敵人更痛，順序有關）、speed_buff（碰了跑更遠）。能力代碼見 ms/battle/skills.py。下面的倍數都是**暫定值，沒有實測**：
# - 掃雷（ms）：沿路撿地雷存著（carried，開場 0、最多 MS_MAX 個），之後打到敵人／BOSS 時有存貨就用掉 1 個、那一下 ×MS_HIT_MULT。
#   超掃雷（super_ms）：開場就帶滿 MS_MAX 個（前 4 下直接增傷），沿路撿地雷補滿。
#   打完最後一下之後才撿的地雷只給 MS_STORE_BONUS（每個；只在這條線至少碰到 1 隻敵人時給）：存著下一發用，不能比打到目標重要。
# - 超反傷害壁（super_dw）：碰到任何一段傷害壁之前打敵人照常；碰過之後每一下敵人／BOSS（含弱點）×SUPER_DW_MULT；傷害壁不扣分。
# - 超反重力（super_gravity）：重力圈不減速；每一發第一次從外面進到圈裡，剩下的路程 ×SUPER_GRAV_DIST_MULT（一發只一次）。
#   super_decel（減速壁）保留同一個公式，減速壁還沒有偵測，表上只有對策、沒有模擬。
MS_HIT_MULT = 1.6             # 暫定
MS_MAX = 4
MS_STORE_BONUS = 0.05         # 暫定：每個存著的地雷加的分（balance 碰一隻小怪 1.0）
SUPER_DW_MULT = 1.3           # 暫定
SUPER_GRAV_DIST_MULT = 1.35   # 暫定
HAZARD, IGNORE, DAMAGE_BUFF, SPEED_BUFF = "hazard", "ignore", "damage_buff", "speed_buff"
# 地形 → (增益型能力, 增益種類, 無視型能力)。同時有增益型和無視型（例如飛行＋掃雷）時增益優先（暫定，實際很少見）。
# super_warp／super_wall 的物理和反傳送／反轉送牆一樣（增益部分不模擬）。
POLICY_RULES = {
    "gravity": (("super_gravity",), SPEED_BUFF, ("gravity",)),
    "damage_wall": (("super_dw",), DAMAGE_BUFF, ("dw",)),
    "mine": (("ms", "super_ms"), DAMAGE_BUFF, ("fly",)),
    "warp": ((), IGNORE, ("warp", "super_warp")),
    "block": ((), IGNORE, ("block",)),
    "transfer_wall": ((), IGNORE, ("wall", "super_wall")),
    "decel": (("super_decel",), SPEED_BUFF, ("decel",)),       # 減速壁：還沒有偵測、沒有模擬，只列對策
}


def terrain_policy(skills: Sequence[str] = ()) -> Dict[str, str]:
    """這顆球的能力（任何代碼都先 skills.normalize：舊代碼 mine＝ms、認不得的丟掉）→ {地形: hazard／ignore／damage_buff／speed_buff}。
    地形：gravity 重力圈、damage_wall 傷害壁、mine 地雷、warp 傳送洞、block 方塊、transfer_wall 轉送牆、decel 減速壁（保留）。
    模擬（_simulate、trace、combo）只看這張表，不再各自寫 if "xxx" in skills。"""
    from ms.battle import skills as SK
    sk = set(SK.normalize(skills))
    out: Dict[str, str] = {}
    for t, (buff, kind_, ign) in POLICY_RULES.items():
        out[t] = kind_ if sk.intersection(buff) else IGNORE if sk.intersection(ign) else HAZARD
    return out
REFINE = 24                   # 進第二輪重算的方向數
NOISE = dict(deg=0.5, pos=14.0, r=8.0,     # 角度（度）、敵人位置與半徑（u）的標準差
             r_onnx=25.0)                  # 沒有錄影校準 hit 的 ONNX BOSS（view.onnx_bosses，src="onnx"）用的半徑標準差（u）
# r_onnx 依據（2026-12-07 首次 aim="smart" 實機 2 場錄影，iPhone 8 lib_notrap）：BOSS 實際半寬比 ONNX_BOSS_K 估的大 20～35u
# （第 1 場第 7 發估 75u、實際約 105u；第 2 場第 6 發估 78u、實際約 94～110u），view 的 K 本身誤差約 29u。框大小不確定度要誠實反映在
# 穩健性擾動裡，「只在框剛好這麼大時才成立」的卡點才會被 p25 門檻擋掉。對稱雜訊、不改 K（使用者 12/7 指示不調 ONNX_BOSS_K）。
# 預先定 25（不掃描）。量過 hit 的 BOSS（羅亞）和小怪維持 r；亂數抽法不變，沒有 ONNX BOSS 時結果逐位元相同。


def to_u(x: float, y: float, aspect: float) -> Tuple[float, float]:
    return x * W, y * W / aspect


def bounds(aspect: float, field: Sequence[float] = FIELD) -> Tuple[float, float, float, float]:
    return field[0] * W, field[1] * W, field[2] * W / aspect, field[3] * W / aspect


def _gap(d: Any, h: Any) -> Any:
    """球心離圓角矩形的邊還有多遠（負的＝在裡面）。d：球心－矩形中心；h：(半寬, 半高)。"""
    import numpy as np
    q = np.abs(d) - h
    return np.hypot(*np.moveaxis(np.maximum(q, 0), -1, 0)) + np.minimum(q.max(-1), 0) - BALL_R


def _out_normal(d: Any, h: Any) -> Any:
    """球心在框裡（d：球心－框中心，h：(半寬, 半高)，可以是 (..., 2) 的陣列）時「最近的框邊往外」的單位法向量。
    球心在內框外（圓角那一圈或側面外）：同撞框反彈的法向（d - clip(d, -h, h)，側面就是正橫或正直）；
    球心在內框裡：取陷得最淺的那一軸（h - |d| 最小），往 d 的方向（d＝0 時往正方向）。"""
    import numpy as np
    d, h = np.asarray(d, float), np.asarray(h, float)
    q = d - np.clip(d, -h, h)
    m = np.linalg.norm(q, axis=-1, keepdims=True)
    ax = np.argmin(h - np.abs(d), axis=-1)
    e = np.stack([ax == 0, ax == 1], -1) * np.where(np.take_along_axis(d, ax[..., None], -1) < 0, -1.0, 1.0)
    return np.where(m > 1e-9, q / np.maximum(m, 1e-9), e)


def _enter(d: Any, v: Any, h: Any) -> Any:
    """從外面沿 v 前進，多遠碰到圓角矩形；碰不到是 inf。已經貼著邊又往裡走是 0。"""
    import numpy as np
    e = h + BALL_R
    with np.errstate(divide="ignore", invalid="ignore"):
        a, b = (-e - d) / v, (e - d) / v
    flat = np.abs(v) < 1e-9                            # 和這一軸平行：要在範圍內才可能碰到
    ok = np.abs(d) < e
    lo = np.where(flat, np.where(ok, -np.inf, np.inf), np.minimum(a, b)).max(-1)
    hi = np.where(flat, np.where(ok, np.inf, -np.inf), np.maximum(a, b)).min(-1)
    t = np.where(hi > np.maximum(lo, 0) + 1e-9, np.maximum(lo, 0.0), np.inf)
    q = d + v * np.where(np.isfinite(t), t, 0.0)[..., None]
    corner = (np.abs(q) > h).all(-1)        # 先進到角落那一塊：改成看有沒有碰到圓角
    s = np.sign(q) * h - d
    m = (s * v).sum(-1)
    k = m * m - ((s * s).sum(-1) - BALL_R ** 2)
    arc = np.where((k > 0) & (m > 0), np.maximum(m - np.sqrt(np.maximum(k, 0)), 0.0), np.inf)
    return np.where(np.isfinite(t) & corner, arc, t)


def box_of(e: Dict[str, Any], aspect: float, scale: float = 1.0) -> Tuple[float, float, float, float]:
    """敵人 → 碰撞矩形（中心 x、中心 y、半寬、半高，單位 u）。量過的 BOSS 用 base、hit。
    scale：沒量過的框（小怪、沒樣板的 BOSS）半寬、半高乘這個倍數，給「框不準也要碰到」的穩健檢查用。"""
    if e.get("hit"):
        x, y = to_u(*e["base"], aspect)
        dx, dy, hw, hh = e["hit"]
        return x + dx, y + dy, hw, hh
    x, y = to_u(e["x"], e["y"], aspect)
    r = e["r"] * W
    return x, y - (0.0 if e.get("boss") else r * BOX_UP), r * BOX[0] * scale, r * BOX[1] * scale


def loose_box(e: Dict[str, Any]) -> bool:
    """這個敵人的碰撞框大小沒有錄影校準（ONNX 找到、沒有 hit 的 BOSS）：plan 的穩健性擾動用 NOISE["r_onnx"]。"""
    return bool(e.get("boss")) and e.get("src") == "onnx" and not e.get("hit")


SIDES = ("left", "right", "top", "bottom")


def gates_of(land: Optional[Dict[str, Any]], skills: Sequence[str] = ()) -> List[Tuple[int, float, float]]:
    """轉送牆 → [(第幾面：0 左、1 右、2 上、3 下, 從, 到)]；有反轉送牆就是空的。"""
    if terrain_policy(skills)["transfer_wall"] != HAZARD:
        return []
    return [(SIDES.index(s), float(a), float(b)) for s, a, b in (land or {}).get("walls", ())]


def _in_len(a: Any, b: Any, t: Any) -> Any:
    """每條線段 0～t 在圓裡的長度（圓和射線交在 a～b；沒交到 a＝inf、b＝-inf），各圓加總。"""
    import numpy as np
    tt = t[:, None]
    return np.maximum(np.clip(b, 0, tt) - np.clip(a, 0, tt), 0).sum(1)


def wp_hosts(wps: Sequence[Any], boxes: Sequence[Any]) -> List[int]:
    """每個弱點 (x, y, …)（u）屬於哪一隻敵人（boxes：box_of 的 (中心 x, 中心 y, 半寬, 半高)，同 plan 的順序）；沒有就是 -1。
    規則見 WP_HOST_PAD_U：離框邊（框內＝0）<= WP_HOST_PAD_U 的裡面取最近的，一樣近取離框中心近的。"""
    out: List[int] = []
    for w in wps:
        best, key = -1, None
        for j, b in enumerate(boxes):
            dx, dy = abs(float(w[0]) - float(b[0])), abs(float(w[1]) - float(b[1]))
            edge = math.hypot(max(dx - float(b[2]), 0.0), max(dy - float(b[3]), 0.0))
            if edge > WP_HOST_PAD_U:
                continue
            k = (edge, math.hypot(dx, dy))
            if key is None or k < key:
                best, key = j, k
        out.append(best)
    return out


def _simulate(start, degs, per, boxes, kind, box, path_u, rng, noise, allies, blocks=(), holes=(), panels=(), gates=(),
              gravities=(), weakpoints=(), bosses=(), loose=(), dwalls=(), hearts=(), mines=(), wp_all_enemies=False,
              buffs=None, diag=None):
    """每個方向各模擬 per 條。每個方向都用同一組誤差（角度、敵人位置、路程）：比較的是方向，不是誰剛好抽到好運氣
    （2026-11-30 審查：每個方向各抽各的時，只換亂數種子，15 張裡有 9 張的第一名差 30 度以上）。
    blocks：要彈開的方塊（矩形）；holes：碰到就停的洞 (x, y, r)；panels：弱點板 (x, y, 半寬)；gates：碰到就停的轉送牆（gates_of）。
    gravities：重力護罩 (x, y, r)，圈內路程以 GRAV_DRAG 倍扣；weakpoints：弱點 (x, y, r)，球心從外面進到 r 以內算一次。
    bosses：boxes 裡哪幾個是 BOSS（和 boxes 一樣長的真假值；空的＝沒有）。只給反射球用：撞到 BOSS 框的那一瞬間，
    球心離某個弱點 <= r + BALL_R 也算弱點側命中（球心進不到框裡）；同一段路「進到 r 以內」和「撞 BOSS」只算一次。
    loose：boxes 裡哪幾個的大小沒有校準（和 boxes 一樣長的真假值；空的＝沒有），半徑誤差改用 noise["r_onnx"]（沒這個鍵就用 noise["r"]）。
    亂數照舊一次抽完、只把那幾欄放大，其他敵人抽到的值不變。
    dwalls：傷害壁 [(第幾面：0 左、1 右、2 上、3 下, 從, 到)]（dwalls_of），球照樣反彈、只數撞了幾次；hearts：愛心 (x, y, r)，
    球心離中心 <= BALL_R + r 算吃到。兩個都沒給時不多算（亂數不變，結果逐位元相同）。
    mines：地雷 (x, y, r)（mines_of），和愛心同一個判斷（球心離中心 <= BALL_R + r 算踩到，每條每個最多一次），不改路線；沒給時不多算。
    wp_all_enemies（2026-12-10，預設關＝逐位元不變）：反射球撞到「任何」敵人（不只 BOSS）的瞬間，球心離「這隻敵人的弱點」（wp_hosts，
    用沒加誤差的框配對）<= r + BALL_R 也算一次弱點側命中（BOSS 照舊看所有弱點）；同一段「進到 r 以內」和「撞敵人」只算一次（同 BOSS 規則）。
    開的時候回傳多第 12 個：每條碰過哪些弱點（(n, 弱點數) 真假值，進圈或弱點側都算），算「不同弱點幾個」用。不抽新的亂數。
    buffs（2026-12-11，buffs_of；None／空＝一行都不多跑、逐位元不變）：增益型地形，**照路線順序**算——
    mines＋ms_start：掃雷，段內新撿到的地雷先加進存貨（最多 MS_MAX），段尾撞到敵人時有存貨就用掉 1 個、那一下的加權命中 ×MS_HIT_MULT；
    dwalls：超反傷害壁，撞到其中一段之後（之後的段）每一下敵人 ×SUPER_DW_MULT；
    grav：超反重力，每條第一次從外面進圈時剩下的路程 ×SUPER_GRAV_DIST_MULT（在算這一段多長之前放大）。
    增益只乘在加權命中（第 7 個回傳值，plan 的 avg 用）上，碰撞次數不變（門檻看的次數不受影響）。不抽新的亂數。
    diag：給 dict 時寫入每條的增益紀錄（有對應增益才寫）：ms_buff（掃雷增傷幾下）、ms_picked（撿了幾個）、ms_left（最後還存幾個）、
    dw_on（碰過傷害壁沒有）、dw_buff（超反傷害壁增傷幾下）、wp_dw（碰過傷害壁之後的弱點命中次數）、grav_boost（有沒有加速）。回傳值不變。
    回傳 (每條對每個敵人的碰撞次數, 每條碰到的隊友, 停下來的位置, 碰敵人前的路程, 敵人框的中心, 大小, 每條對每個敵人的加權碰撞,
    每條的弱點命中次數, 每條撞傷害壁的次數, 每條吃到的愛心, 每條踩到的地雷（(n, 地雷數) 真假值）)。"""
    import numpy as np
    nd, ke = len(degs), len(boxes)
    k = ke + len(blocks)                     # 前 ke 個是敵人，後面是方塊（不加誤差，什麼球都會彈開）
    boxes = list(boxes) + list(blocks)
    n = nd * per
    share = lambda x: np.tile(x, (nd,) + (1,) * (x.ndim - 1))         # 每個方向重複同一組
    a = np.radians(np.repeat(degs, per) + share(rng.normal(0, noise["deg"], per)))
    p = np.tile(np.array(start, float), (n, 1))
    v = np.stack([np.cos(a), -np.sin(a)], 1)
    c = np.array([e[:2] for e in boxes], float).reshape(k, 2)
    cr = np.array([e[2:] for e in boxes], float).reshape(k, 2)
    C = np.tile(c, (n, 1, 1))
    R = np.tile(cr, (n, 1, 1))
    if k:
        mv = share(rng.normal(0, noise["pos"], (per, ke, 2)))
        gr = share(rng.normal(0, noise["r"], (per, ke)))[..., None]
        lm = np.zeros(ke, bool)
        lq = np.asarray(loose, bool).reshape(-1)[:ke]
        lm[:len(lq)] = lq
        if lm.any() and noise["r"] > 0:     # 沒校準的框：同一組亂數放大到 r_onnx（r＝0 的零誤差重跑不放大）
            gr[:, lm] *= noise.get("r_onnx", noise["r"]) / noise["r"]
        C[:, :ke] += mv
        R[:, :ke] = np.maximum(R[:, :ke] + gr, 10)
    al = np.array(allies, float).reshape(-1, 2)
    if path_u is None:                # 路程平均分布在量到的 25 個值上，不會剛好都抽到短的
        left = share(rng.permutation(np.resize(rng.permutation(np.array(PATHS, float)), per)))
    else:
        left = np.full(n, path_u, float)
    hits = np.zeros((n, k))
    whits = np.zeros((n, k))                 # 加權：踩到弱點板之後才打得痛
    ho = np.array(holes, float).reshape(-1, 3)
    pn = np.array(panels, float).reshape(-1, 3)
    step = np.zeros((n, len(pn)), bool)
    ahit = np.zeros((n, len(al)), bool)
    gv = np.array(gravities, float).reshape(-1, 3)
    wv = np.array(weakpoints, float).reshape(-1, 3)
    wph = np.zeros(n)
    dwh = np.zeros(n)
    hv = np.array(hearts, float).reshape(-1, 3)
    hhit = np.zeros((n, len(hv)), bool)
    mv_ = np.array(mines, float).reshape(-1, 3)
    mhit = np.zeros((n, len(mv_)), bool)
    bf = buffs or {}
    ms_on = "ms_start" in bf                 # 掃雷／超掃雷（增益型地雷）
    sdw = list(bf.get("dwalls") or ())       # 超反傷害壁
    bgv = np.array(bf.get("grav") or (), float).reshape(-1, 3)      # 超反重力
    if ms_on:
        bmv = np.array(bf.get("mines") or (), float).reshape(-1, 3)
        bmhit = np.zeros((n, len(bmv)), bool)
        carried = np.full(n, float(bf.get("ms_start", 0)))
        picked, msb = np.zeros(n), np.zeros(n)
    if sdw:
        dw_on, dwb, wpb = np.zeros(n, bool), np.zeros(n), np.zeros(n)
    if len(bgv):
        gdone = np.zeros(n, bool)

    def boost(ii: Any) -> Any:
        """第 ii 條（不重複的列號）這一下的增益倍數；掃雷順便用掉存貨。沒有增益時是 1。"""
        mul = np.ones(len(ii))
        if ms_on and len(ii):
            use = carried[ii] > 0
            mul = np.where(use, mul * MS_HIT_MULT, mul)
            carried[ii] -= use
            msb[ii] += use
        if sdw and len(ii):
            on = dw_on[ii]
            mul = np.where(on, mul * SUPER_DW_MULT, mul)
            dwb[ii] += on
        return mul
    bm = np.zeros(ke, bool)
    if len(bosses):
        bm[:] = np.asarray(bosses, bool).reshape(-1)[:ke]
    side_wp = kind == "bounce" and len(wv) > 0 and bool(bm.any())     # 反射球：撞 BOSS 時看弱點側
    if wp_all_enemies:                       # 撞任何敵人都看「牠自己的」弱點側（配對用沒加誤差的框）
        wh = np.array(wp_hosts(wv, [tuple(c[j]) + tuple(cr[j]) for j in range(ke)]), int).reshape(-1)
        wpd = np.zeros((n, len(wv)), bool)
        side_wp = kind == "bounce" and len(wv) > 0 and bool(bm.any() or (wh >= 0).any())
    first = np.full(n, np.inf)
    gone = np.zeros(n)
    inside = np.zeros((n, k), bool)          # 貫通：還在敵人裡面，不能重複算
    if k:
        inside = _gap(p[:, None, :] - C, R) < 0
    if kind == "bounce" and ke:
        # 反射球起點就在敵人框裡（ONNX 框估大、球貼著 BOSS 停下）：只看「沒加誤差」的框判斷哪幾個重疊（沒重疊的盤面一行都不跑，結果逐位元不變）。
        # 每條線依出射方向分：往最近框邊的外側（離開）照舊忽略到離開；往框內就當場以最近的框邊反彈、算一次命中（實機會當場彈回，
        # 不會穿過去）。trace 用同一個 _out_normal、同樣照框的順序一個一個處理。只因為誤差才重疊的線照舊（忽略到離開）。
        sg = np.flatnonzero(_gap(np.array(start, float)[None] - c[:ke], cr[:ke]) < 0)
        for j in sg:
            nv = _out_normal(p - C[:, j], R[:, j])
            dot = (v * nv).sum(1)
            back = inside[:, j] & (dot < 0) & (left > 1e-6)
            if not back.any():
                continue
            v[back] -= 2 * dot[back, None] * nv[back]
            hits[back, j] += 1
            whits[back, j] += (DRY if len(pn) else 1.0) * (boost(np.flatnonzero(back)) if bf else 1.0)     # 起點還沒踩到任何弱點板
            first[back] = 0.0
            if side_wp and bm[j] and not wp_all_enemies:
                near_wp = (((p[:, None, :] - wv[None, :, :2]) ** 2).sum(2) <= (wv[None, :, 2] + BALL_R) ** 2).any(1)
                wph += (back & near_wp).astype(float)
            elif side_wp and wp_all_enemies and (bm[j] or (wh == j).any()):
                near_m = ((((p[:, None, :] - wv[None, :, :2]) ** 2).sum(2) <= (wv[None, :, 2] + BALL_R) ** 2)
                          & (np.ones(len(wv), bool) if bm[j] else (wh == j))[None])
                wph += (back & near_m.any(1)).astype(float)
                wpd |= back[:, None] & near_m
    x0, x1, y0, y1 = box
    idx = np.arange(n)
    for _ in range(80):
        live = left > 1e-6
        if not live.any():
            break
        with np.errstate(divide="ignore", invalid="ignore"):
            tx = np.where(v[:, 0] > 1e-9, (x1 - p[:, 0]) / v[:, 0], np.where(v[:, 0] < -1e-9, (x0 - p[:, 0]) / v[:, 0], np.inf))
            ty = np.where(v[:, 1] > 1e-9, (y1 - p[:, 1]) / v[:, 1], np.where(v[:, 1] < -1e-9, (y0 - p[:, 1]) / v[:, 1], np.inf))
        tx, ty = np.maximum(tx, 0), np.maximum(ty, 0)
        if len(bgv):                          # 超反重力：這一段（撞牆／敵人之前）會從外面進圈 → 先放大剩下的路程（每條一次）
            tf = np.minimum(tx, ty)
            if k:
                tf = np.minimum(tf, np.where(inside, np.inf, _enter(p[:, None, :] - C, v[:, None, :], R)).min(1))
            dg_ = bgv[None, :, :2] - p[:, None, :]
            mg_ = (dg_ * v[:, None, :]).sum(2)
            qg_ = mg_ * mg_ - ((dg_ ** 2).sum(2) - bgv[None, :, 2] ** 2)
            en_ = mg_ - np.sqrt(np.maximum(qg_, 0))
            en_ = np.where((qg_ > 0) & (en_ > 0), en_, np.inf).min(1)
            go = live & ~gdone & (en_ < tf) & (en_ < left)
            ef = np.where(go, en_, 0.0)       # 沒進圈的是 inf，先換掉免得 inf－inf
            left = np.where(go, ef + (left - ef) * SUPER_GRAV_DIST_MULT, left)
            gdone |= go
        t = np.minimum(np.minimum(tx, ty), left)
        which = np.full(n, -1)
        if k:
            ent = np.where(inside, np.inf, _enter(p[:, None, :] - C, v[:, None, :], R))      # 還在裡面的不能重複算
            e = ent.argmin(1)
            te = ent[idx, e]
            hit_e = (te < t) & live
            t = np.where(hit_e, te, t)
            which = np.where(hit_e, e, -1)
        t = np.where(live, t, 0.0)
        if len(gv):                           # 重力護罩：圈內路程多扣，扣完就停在半路（不再撞到後面的東西）
            dg = gv[None, :, :2] - p[:, None, :]
            mg = (dg * v[:, None, :]).sum(2)
            qg = mg * mg - ((dg ** 2).sum(2) - gv[None, :, 2] ** 2)
            sg = np.sqrt(np.maximum(qg, 0))
            ga, gb = np.where(qg > 0, mg - sg, np.inf), np.where(qg > 0, mg + sg, -np.inf)
            gstop = live & (t + (GRAV_DRAG - 1) * _in_len(ga, gb, t) > left + 1e-9)
            if gstop.any():                   # 解「走 s 的耗程＝剩下的路程」（耗程對 s 單調遞增，二分法）
                lo_, hi_ = np.zeros(int(gstop.sum())), t[gstop].copy()
                for _ in range(50):
                    mid = (lo_ + hi_) / 2
                    big = mid + (GRAV_DRAG - 1) * _in_len(ga[gstop], gb[gstop], mid) > left[gstop]
                    hi_, lo_ = np.where(big, mid, hi_), np.where(big, lo_, mid)
                t[gstop] = lo_
                which = np.where(gstop, -1, which)
        if len(ho):                           # 先碰到洞：到此為止
            dh = ho[None, :, :2] - p[:, None, :]
            m = (dh * v[:, None, :]).sum(2)
            q = m * m - ((dh ** 2).sum(2) - ho[None, :, 2] ** 2)
            th = np.where((q > 0) & (m > 0), np.maximum(m - np.sqrt(np.maximum(q, 0)), 0.0), np.inf).min(1)
            sunk = live & (th < t)
            t = np.where(sunk, th, t)
            which = np.where(sunk, -1, which)
            left = np.where(sunk, t, left)
        if len(pn):                           # 這一段有沒有踩到弱點板
            dp = pn[None, :, :2] - p[:, None, :]
            s = np.clip((dp * v[:, None, :]).sum(2), 0, t[:, None])
            step |= (((dp - s[:, :, None] * v[:, None, :]) ** 2).sum(2) < (pn[None, :, 2] + BALL_R / 2) ** 2) & live[:, None]
        if len(al):                           # 這一段有沒有碰到隊友
            da = al[None] - p[:, None, :]
            s = np.clip((da * v[:, None, :]).sum(2), 0, t[:, None])
            near = ((da - s[:, :, None] * v[:, None, :]) ** 2).sum(2) < (2 * BALL_R) ** 2
            ahit |= near & live[:, None]
        if len(hv):                           # 這一段有沒有吃到愛心
            dh_ = hv[None, :, :2] - p[:, None, :]
            s = np.clip((dh_ * v[:, None, :]).sum(2), 0, t[:, None])
            hhit |= (((dh_ - s[:, :, None] * v[:, None, :]) ** 2).sum(2) <= (BALL_R + hv[None, :, 2]) ** 2) & live[:, None]
        if len(mv_):                          # 這一段有沒有踩到地雷（同愛心；每個最多一次）
            dm = mv_[None, :, :2] - p[:, None, :]
            s = np.clip((dm * v[:, None, :]).sum(2), 0, t[:, None])
            mhit |= (((dm - s[:, :, None] * v[:, None, :]) ** 2).sum(2) <= (BALL_R + mv_[None, :, 2]) ** 2) & live[:, None]
        if ms_on and len(bmv):                # 掃雷：這一段撿到的新地雷先存起來（段尾才撞敵人，順序對）
            dm = bmv[None, :, :2] - p[:, None, :]
            s = np.clip((dm * v[:, None, :]).sum(2), 0, t[:, None])
            got_ = (((dm - s[:, :, None] * v[:, None, :]) ** 2).sum(2) <= (BALL_R + bmv[None, :, 2]) ** 2) & live[:, None] & ~bmhit
            bmhit |= got_
            nk = got_.sum(1)
            picked += nk
            carried = np.minimum(float(MS_MAX), carried + nk)
        if sdw:
            w0 = wph.copy()
        if len(wv):                           # 弱點：這一段起點在外、途中進到 r 以內，算一次
            dw = wv[None, :, :2] - p[:, None, :]
            s = np.clip((dw * v[:, None, :]).sum(2), 0, t[:, None])
            r2 = wv[None, :, 2] ** 2
            enter = (((dw - s[:, :, None] * v[:, None, :]) ** 2).sum(2) < r2) & ((dw ** 2).sum(2) >= r2)
            wseg = (enter & live[:, None]).sum(1)
            if wp_all_enemies:
                wpd |= enter & live[:, None]
            if not side_wp:
                wph += wseg
        p = p + v * t[:, None]
        if side_wp and wp_all_enemies:        # 撞到任何敵人：看這隻自己的弱點（BOSS 看全部弱點，同下面）
            hb = (which >= 0) & (which < ke)
            wj = np.where(hb, which, 0)
            near_m = (((((p[:, None, :] - wv[None, :, :2]) ** 2).sum(2)) <= (wv[None, :, 2] + BALL_R) ** 2)
                      & (bm[wj][:, None] | (wh[None, :] == wj[:, None])) & hb[:, None])
            wph += np.maximum(wseg, near_m.any(1).astype(float))
            wpd |= near_m
        elif side_wp:                         # 反射球：這一段結束時撞到 BOSS，撞的瞬間球心離弱點 <= r + BALL_R 算一次（不和進圈重複算）
            hb = (which >= 0) & (which < ke)
            hb[hb] = bm[which[hb]]
            near_wp = ((((p[:, None, :] - wv[None, :, :2]) ** 2).sum(2)) <= (wv[None, :, 2] + BALL_R) ** 2).any(1)
            wph += np.maximum(wseg, (hb & near_wp).astype(float))
        if sdw:                               # 碰過傷害壁之後的弱點命中（這一段的撞牆在下面才算，順序對）
            wpb += (wph - w0) * dw_on
        if len(gv):
            left = np.where(gstop, 0.0, left - (t + (GRAV_DRAG - 1) * _in_len(ga, gb, t)))
        else:
            left = left - t
        gone = gone + t
        wall = live & (which < 0) & (left > 1e-6)
        hx, hy = wall & (tx <= ty + 1e-9), wall & (ty <= tx + 1e-9)
        for side, lo, hi in gates:
            k_, on = (0, hx) if side < 2 else (1, hy)
            hit = on & ((v[:, k_] > 0) == (side % 2 == 1)) & (p[:, 1 - k_] >= lo) & (p[:, 1 - k_] <= hi)
            left[hit] = 0
        for side, lo, hi in dwalls:           # 傷害壁：照樣反彈，只數撞幾次（同轉送牆的判斷）
            k_, on = (0, hx) if side < 2 else (1, hy)
            dwh += on & ((v[:, k_] > 0) == (side % 2 == 1)) & (p[:, 1 - k_] >= lo) & (p[:, 1 - k_] <= hi)
        for side, lo, hi in sdw:              # 超反傷害壁：撞到之後才增傷（這一段已經結束，撞敵人在之後的段）
            k_, on = (0, hx) if side < 2 else (1, hy)
            dw_on |= on & ((v[:, k_] > 0) == (side % 2 == 1)) & (p[:, 1 - k_] >= lo) & (p[:, 1 - k_] <= hi)
        v[hx, 0] *= -1
        v[hy, 1] *= -1
        if k:
            h = which >= 0
            if h.any():
                i, e = idx[h], which[h]
                foe = e < ke
                hits[i[foe], e[foe]] += 1
                c_ = step[i[foe]].sum(1)
                whits[i[foe], e[foe]] += (np.where(c_ > 0, 1 + STEP * (np.minimum(c_, MAX_STEP) - 1), DRY) if len(pn) else 1.0) * \
                    (boost(i[foe]) if bf else 1.0)
                first[i[foe]] = np.minimum(first[i[foe]], gone[i[foe]])
                thru = foe & (kind == "pierce")
                inside[i[thru], e[thru]] = True
                i, e = i[~thru], e[~thru]
                if len(i):
                    nv = p[i] - C[i, e]
                    nv = nv - np.clip(nv, -R[i, e], R[i, e])       # 側面就是正橫或正直，角落才是斜的
                    nv /= np.maximum(np.linalg.norm(nv, axis=1, keepdims=True), 1e-9)
                    v[i] -= 2 * (v[i] * nv).sum(1, keepdims=True) * nv
            if inside.any():                  # 已經離開的就可以再算一次
                out = _gap(p[:, None, :] - C, R) > 1.0
                moving = which[:, None] != np.arange(k)[None]
                inside &= ~(out & moving)
    if isinstance(diag, dict):
        if ms_on:
            diag.update(ms_buff=msb, ms_picked=picked, ms_left=carried)
        if sdw:
            diag.update(dw_on=dw_on, dw_buff=dwb, wp_dw=wpb)
        if len(bgv):
            diag["grav_boost"] = gdone
    if wp_all_enemies:
        return hits[:, :ke], ahit, p, first, C, R, whits[:, :ke], wph, dwh, hhit, mhit, wpd
    return hits[:, :ke], ahit, p, first, C, R, whits[:, :ke], wph, dwh, hhit, mhit


def _circles(items: Any, r: Optional[float]) -> List[Tuple[float, float, float]]:
    """{x, y[, r]} 或 (x, y[, r])（u）→ [(x, y, r)]；r 沒給時用預設 r（預設也沒有就略過）。不是有限數的略過。"""
    out: List[Tuple[float, float, float]] = []
    for it in items or ():
        if isinstance(it, dict):
            x, y, rr = it.get("x"), it.get("y"), it.get("r", r)
        else:
            x, y, rr = (list(it) + [r])[:3]
        try:
            c = (float(x), float(y), float(rr))
        except (TypeError, ValueError):
            continue
        if all(math.isfinite(v) for v in c) and c[2] > 0:
            out.append(c)
    return out


def land_extra(land: Optional[Dict[str, Any]], skills: Sequence[str] = ()) -> Tuple[List[Tuple[float, float, float]], List[Tuple[float, float, float]]]:
    """terrain.find_universal() 的新鍵（像素＝u）＋這顆球的能力 → (會減速的重力護罩 [(x, y, r)], 弱點 [(x, y, WP_R)])。
    重力圈對這顆球不是 hazard（反重力無視、超反重力是加速，見 buffs_of）時是空的。land_of 的回傳不動（很多地方解包成三個）。"""
    land = land or {}
    return ([] if terrain_policy(skills)["gravity"] != HAZARD else _circles(land.get("gravities", ()), None),
            _circles([{"x": q.get("x"), "y": q.get("y")} for q in land.get("weakpoints", ()) if isinstance(q, dict)], WP_R))


def shields_of(land: Optional[Dict[str, Any]], kind: str) -> List[Tuple[float, float, float, float]]:
    """terrain.find_universal 的 shields（u）→ 反射球要彈開的矩形 [(x, y, 半寬, 半高)]；貫通球（或任何不是 "bounce" 的）是空的。
    land_of 的回傳不動（很多地方解包成三個）；方塊是什麼球都會彈開，盾只擋反射球，所以分開。"""
    if kind != "bounce":
        return []
    out: List[Tuple[float, float, float, float]] = []
    for q in (land or {}).get("shields", ()) or ():
        try:
            c = (float(q["x"]), float(q["y"]), float(q["hw"]), float(q["hh"]))
        except (TypeError, ValueError, KeyError):
            continue
        if all(math.isfinite(v) for v in c) and c[2] > 0 and c[3] > 0:
            out.append(c)
    return out


def dwalls_of(land: Optional[Dict[str, Any]], skills: Sequence[str] = ()) -> List[Tuple[int, float, float]]:
    """會扣分的傷害壁 → [(第幾面：0 左、1 右、2 上、3 下, 從, 到)]（u）；傷害壁對這顆球不是 hazard（反傷害壁、超反傷害壁）就是空的。
    認不得的面、不是數字的略過。超反傷害壁要的位置用 wall_segs。"""
    if terrain_policy(skills)["damage_wall"] != HAZARD:
        return []
    return wall_segs(land)


def wall_segs(land: Optional[Dict[str, Any]]) -> List[Tuple[int, float, float]]:
    """land 的 damage_walls → [(第幾面, 從, 到)]（u），不看能力。"""
    out: List[Tuple[int, float, float]] = []
    for q in (land or {}).get("damage_walls", ()) or ():
        try:
            side, lo, hi = SIDES.index(q["side"]), float(q["lo"]), float(q["hi"])
        except (TypeError, ValueError, KeyError):
            continue
        if math.isfinite(lo) and math.isfinite(hi) and hi > lo:
            out.append((side, lo, hi))
    return out


def dw_table(me: Tuple[float, float], enemies: List[Dict[str, Any]], kind: str, aspect: float, field: Sequence[float],
             land: Optional[Dict[str, Any]], skills: Sequence[str], damage: float, hp: float,
             samples: int = DW_SAMPLES, seed: int = 23) -> Optional[Dict[str, Any]]:
    """傷害壁血量預算：360 個整數角度各自「這一發總共撞幾次傷害壁、會扣多少血」（球程 DW_LONG_U，盤面和 plan 一樣）。
    沒有會扣血的傷害壁（盤面沒有、或球有 dw／super_dw）、damage／hp 不是正數時回 None，一條都不模擬。亂數自己一組，不影響 plan。
    kind 不是 pierce／bounce：兩種各算一半。回長度 360 的陣列：mean（平均次數）、p75（75 百分位，取整數次）、
    die（這一發就扣光血的機率）、frac（平均扣掉現有血量的比例，扣光＝1）、pen（plan 用的扣分）、veto（p75 × damage >= hp）。
    每個角度把前後 1 度一起算（1:2:1，同 plan 的排序：出手方向誤差約 1 度）。"""
    import numpy as np
    dws = dwalls_of(land, skills)
    if not dws or not (math.isfinite(damage) and damage > 0 and math.isfinite(hp) and hp > 0):
        return None
    box = bounds(aspect, field)
    sx, sy = to_u(*me, aspect)
    start = (min(max(sx, box[0]), box[1]), min(max(sy, box[2]), box[3]))
    boxes = [box_of(e, aspect) for e in enemies]
    if not all(math.isfinite(v) for v in (sx, sy, *(x for c in boxes for x in c))):
        return None
    si = sim_inputs(land, skills, start)
    loose = [loose_box(e) for e in enemies]
    grav = {k: v for k, v in si["buffs"].items() if k == "grav"}          # 超反重力會跑更遠，其他增益和撞幾次無關
    rng = np.random.default_rng(seed)
    n = np.concatenate([_simulate(start, np.arange(0, 360, 1.0), samples, boxes, k, box, DW_LONG_U, rng, NOISE, [],
                                  si["blocks"] + shields_of(land, k), si["holes"], (), si["gates"], si["gv"], (), (), loose, dws,
                                  **({"buffs": grav} if grav else {}))[8].reshape(360, samples)
                        for k in ([kind] if kind in KINDS else KINDS)], axis=1)
    n = np.concatenate([np.roll(n, 1, 0), n, n, np.roll(n, -1, 0)], axis=1)
    p75 = np.percentile(n, 75, axis=1, method="higher")
    frac = np.minimum(n * damage / hp, 1.0).mean(1)
    return {"mean": n.mean(1), "p75": p75, "die": (n * damage >= hp).mean(1), "frac": frac, "pen": frac * DW_LOSS_W,
            "veto": p75 * damage >= hp, "damage": float(damage), "hp": float(hp)}


def dw_at(tab: Dict[str, Any], deg: float) -> int:
    """角度 → dw_table 的第幾格（撞兩個隊友那層是 0.5 度一格：取比較危險的那個整數角度）。"""
    a, b = int(math.floor(deg)) % 360, int(math.ceil(deg)) % 360
    return a if tab["frac"][a] >= tab["frac"][b] else b


def reach_map(me: Tuple[float, float], enemies: List[Dict[str, Any]], kind: str, aspect: float, field: Sequence[float],
              land: Optional[Dict[str, Any]], skills: Sequence[str], samples: int = DW_SAMPLES, seed: int = 29) -> Any:
    """360 個整數角度碰得到任一隻敵人的機率（球程照舊用 PATHS；球型未知取兩種裡比較低的）。只給傷害壁預算的最後退路用。"""
    import numpy as np
    if not enemies:
        return np.zeros(360)
    box = bounds(aspect, field)
    sx, sy = to_u(*me, aspect)
    start = (min(max(sx, box[0]), box[1]), min(max(sy, box[2]), box[3]))
    si = sim_inputs(land, skills, start)
    rng = np.random.default_rng(seed)
    return np.min([np.isfinite(_simulate(start, np.arange(0, 360, 1.0), samples, [box_of(e, aspect) for e in enemies], k, box, None, rng,
                                         NOISE, [], si["blocks"] + shields_of(land, k), si["holes"], (), si["gates"], si["gv"], (), (),
                                         [loose_box(e) for e in enemies])[3].reshape(360, samples)).mean(1)
                   for k in ([kind] if kind in KINDS else KINDS)], axis=0)


def mines_of(land: Optional[Dict[str, Any]], skills: Sequence[str] = ()) -> List[Tuple[float, float, float]]:
    """會扣分的地雷：terrain.find_universal 的 mines（u）→ [(x, y, r)]；地雷對這顆球不是 hazard（飛行無視、掃雷／超掃雷是增益，
    見 buffs_of；舊代碼 mine＝掃雷）就是空的。不是數字、r <= 0 的略過。"""
    if terrain_policy(skills)["mine"] != HAZARD:
        return []
    return _circles((land or {}).get("mines", ()) or (), None)


def buffs_of(land: Optional[Dict[str, Any]], skills: Sequence[str] = (), start: Optional[Tuple[float, float]] = None,
             gravities: Sequence[Any] = ()) -> Dict[str, Any]:
    """增益型地形（terrain_policy 的 damage_buff／speed_buff）→ _simulate 的 buffs。沒有任何增益要算時是空 dict（模擬一行都不多跑）。
    - mines／ms_start：掃雷撿的地雷 [(x, y, r)]（起點就碰到的不算，同 hazard）、開場存貨（超掃雷 MS_MAX，掃雷 0）。
      掃雷但場上沒有地雷時不放（沒有東西可撿）；超掃雷沒有地雷也放（開場就有存貨）。
    - dwalls：超反傷害壁要碰的傷害壁 [(第幾面, 從, 到)]。
    - grav：超反重力加速的重力圈 [(x, y, r)]（gravities 有給就用它，沒給讀 land 的 gravities，同 plan）。"""
    from ms.battle import skills as SK
    pol = terrain_policy(skills)
    land = land or {}
    out: Dict[str, Any] = {}
    if pol["mine"] == DAMAGE_BUFF:
        mns = _circles(land.get("mines", ()) or (), None)
        if start is not None:
            mns = [m for m in mns if math.dist(start, m[:2]) > m[2] + BALL_R]
        sup = SK.has(SK.normalize(skills), "super_ms")
        if mns or sup:
            out.update(mines=mns, ms_start=MS_MAX if sup else 0)
    if pol["damage_wall"] == DAMAGE_BUFF:
        dws = wall_segs(land)
        if dws:
            out["dwalls"] = dws
    if pol["gravity"] == SPEED_BUFF:
        gv = _circles(gravities, None) or _circles(land.get("gravities", ()), None)
        if gv:
            out["grav"] = gv
    return out


def sim_inputs(land: Optional[Dict[str, Any]], skills: Sequence[str], start: Tuple[float, float],
               gravities: Sequence[Any] = (), weakpoints: Sequence[Any] = ()) -> Dict[str, Any]:
    """plan 和 smart.nominal 共用的模擬輸入（start：夾進牆內的起點，u）：blocks／holes／panels（land_of）、gates、gv（會減速的重力圈）、
    wv（弱點）、dws（會扣分的傷害壁）、mns（會扣分的地雷，起點就碰到的不算）、buffs（buffs_of）。盾看球型，呼叫端自己加（shields_of）。"""
    blocks, holes, panels = land_of(land, skills)
    lg, lw = land_extra(land, skills)
    gv = (_circles(gravities, None) or lg) if terrain_policy(skills)["gravity"] == HAZARD else []
    return dict(blocks=blocks, holes=holes, panels=panels, gates=gates_of(land, skills), gv=gv,
                wv=_circles(weakpoints, WP_R) or lw, dws=dwalls_of(land, skills),
                mns=[m for m in mines_of(land, skills) if math.dist(start, m[:2]) > m[2] + BALL_R],
                buffs=buffs_of(land, skills, start, gravities))


def land_of(land: Optional[Dict[str, Any]], skills: Sequence[str] = ()) -> Tuple[List[Any], List[Any], List[Any]]:
    """terrain.find() 的結果（像素）＋這顆球的能力（terrain_policy：block 反方塊、warp／super_warp 反傳送）→ (方塊, 洞, 亮著的弱點板)。"""
    from ms.battle import terrain as TR
    land = land or {}
    pol = terrain_policy(skills)
    return ([] if pol["block"] != HAZARD else [(b["x"], b["y"], TR.BLOCK_H, TR.BLOCK_H) for b in land.get("blocks", ())],
            [] if pol["warp"] != HAZARD else [(h["x"], h["y"], TR.HOLE_R) for h in land.get("holes", ())],
            [(q["x"], q["y"], TR.PANEL_H) for q in land.get("panels", ()) if q.get("lit", True)])


def trace(start: Tuple[float, float], deg: float, enemies: List[Dict[str, float]], kind: str, aspect: float,
          max_hits: int = 6, field: Sequence[float] = FIELD, path_u: float = PATH_U, land: Optional[Dict[str, Any]] = None,
          skills: Sequence[str] = (), box_scale: float = 1.0, gravities: Sequence[Any] = ()) -> List[Tuple[float, float]]:
    """理想路線（不加誤差）的轉折點，遊戲座標。給指揮艙畫線用：碰到第一隻敵人之後只是參考。box_scale 見 box_of。
    gravities：重力護罩 {x, y, r} 或 (x, y, r)（u），照 terrain_policy：hazard 圈內路程以 GRAV_DRAG 倍扣、ignore（反重力）無視、
    speed_buff（超反重力）不減速，第一次從外面進圈時剩下的路程 ×SUPER_GRAV_DIST_MULT（同 _simulate 的 buffs["grav"]）。
    **不會**自己從 land 讀（combo 等用 land 呼叫的地方行為不變）；要算就傳 land 的 gravities（smart._plan_path）。"""
    x0, x1, y0, y1 = bounds(aspect, field)
    px, py = to_u(*start, aspect)
    px, py = min(max(px, x0), x1), min(max(py, y0), y1)
    vx, vy = math.cos(math.radians(deg)), -math.sin(math.radians(deg))
    import numpy as np
    blocks, holes, _ = land_of(land, skills)
    gates = gates_of(land, skills)
    gpol = terrain_policy(skills)["gravity"]
    gv = _circles(gravities, None) if gpol == HAZARD else []
    boost = _circles(gravities, None) if gpol == SPEED_BUFF else []      # 超反重力：一發只加速一次
    es = ([box_of(e, aspect, box_scale) for e in enemies] if kind == "bounce" else []) + blocks + shields_of(land, kind)
    # 起點已經在框裡（ONNX 框估大、反射球貼著 BOSS 停下）：那幾個框先不算，球第一次離開（離邊 > 1u）後恢復成正常反彈體。
    # 和 _simulate 的 inside 同一個判斷（起點 _gap < 0、段尾 _gap > 1 清掉），畫的線＝模擬計分的線。
    # 原本只靠每段的 _gap >= -0.5：起點在框內 0～0.5u 時 _enter 回 0、原地來回反彈，整條線縮成一點（smart.degenerate 判退化）。
    skip = {j for j, b in enumerate(es) if float(_gap(np.array([px - b[0], py - b[1]]), np.array(b[2:]))) < 0}
    if kind == "bounce":
        # 反射球、起點在敵人框裡而且方向「往框內」：當場以最近的框邊反彈（同 _simulate；實機會當場彈回，不會穿過去）。
        # 往外（離開）的照舊忽略到離開；反彈後這個框也照舊忽略到離開。方塊（j >= 敵人數）不動。
        for j in sorted(j for j in skip if j < len(enemies)):
            b = es[j]
            nx, ny = (float(x) for x in _out_normal(np.array([px - b[0], py - b[1]]), np.array(b[2:])))
            dot = vx * nx + vy * ny
            if dot < 0:
                vx, vy = vx - 2 * dot * nx, vy - 2 * dot * ny
    pts, left, n = [(px, py)], path_u, 0
    while left > 1 and n < max_hits:
        tx = (x1 - px) / vx if vx > 1e-9 else (x0 - px) / vx if vx < -1e-9 else math.inf
        ty = (y1 - py) / vy if vy > 1e-9 else (y0 - py) / vy if vy < -1e-9 else math.inf
        if boost:                               # 超反重力：這一段（撞牆／敵人之前）會從外面進圈 → 剩下的路程放大（一發一次）
            tf = min(max(tx, 0), max(ty, 0))
            for j, b in enumerate(es):
                if j not in skip:
                    d, h = np.array([px - b[0], py - b[1]]), np.array(b[2:])
                    tf = min(tf, float(_enter(d, np.array([vx, vy]), h)) if float(_gap(d, h)) >= -0.5 else math.inf)
            ent = math.inf
            for gx, gy, gr in boost:
                m = (gx - px) * vx + (gy - py) * vy
                q = m * m - ((gx - px) ** 2 + (gy - py) ** 2 - gr * gr)
                if q > 0 and m - math.sqrt(q) > 0:
                    ent = min(ent, m - math.sqrt(q))
            if ent < tf and ent < left:
                left, boost = ent + (left - ent) * SUPER_GRAV_DIST_MULT, []
        t, hit = min(max(tx, 0), max(ty, 0), left), None
        for j, b in enumerate(es):
            if j in skip:
                continue
            d, h = np.array([px - b[0], py - b[1]]), np.array(b[2:])
            te = float(_enter(d, np.array([vx, vy]), h)) if float(_gap(d, h)) >= -0.5 else math.inf
            if te < t:
                t, hit = te, b
        if gv:                                 # 重力護罩：圈內路程多扣；在圈裡耗完就停在半路
            ivs = []
            for gx, gy, gr in gv:
                m = (gx - px) * vx + (gy - py) * vy
                q = m * m - ((gx - px) ** 2 + (gy - py) ** 2 - gr * gr)
                if q > 0:
                    ivs.append((m - math.sqrt(q), m + math.sqrt(q)))
            used = lambda s: s + (GRAV_DRAG - 1) * sum(max(min(b, s) - max(a, 0.0), 0.0) for a, b in ivs)
            if used(t) > left + 1e-9:
                lo_, hi_ = 0.0, t
                for _ in range(50):
                    mid = (lo_ + hi_) / 2
                    lo_, hi_ = (lo_, mid) if used(mid) > left else (mid, hi_)
                t, hit = lo_, None
        for hx, hy, hr in holes:
            m = (hx - px) * vx + (hy - py) * vy
            q = m * m - ((hx - px) ** 2 + (hy - py) ** 2 - hr * hr)
            if q > 0 and m > 0 and max(m - math.sqrt(q), 0.0) < t:
                t = left = max(m - math.sqrt(q), 0.0)       # 沒有反傳送：到洞口為止
        if gv:
            px, py, left, n = px + vx * t, py + vy * t, max(left - used(t), 0.0), n + 1
        else:
            px, py, left, n = px + vx * t, py + vy * t, left - t, n + 1
        pts.append((px, py))
        if skip:                                     # 已經離開的起點框恢復成反彈體（同 _simulate：離邊 > 1u）
            skip = {j for j in skip if float(_gap(np.array([px - es[j][0], py - es[j][1]]), np.array(es[j][2:]))) <= 1.0}
        if hit:
            nx, ny = (a - max(-h, min(h, a)) for a, h in ((px - hit[0], hit[2]), (py - hit[1], hit[3])))
            m = math.hypot(nx, ny) or 1.0
            dot = (vx * nx + vy * ny) / m
            vx, vy = vx - 2 * dot * nx / m, vy - 2 * dot * ny / m
        else:
            for side, lo, hi in gates:
                on, go, at = (tx <= ty + 1e-9, vx, py) if side < 2 else (ty <= tx + 1e-9, vy, px)
                if left > 1 and on and (go > 0) == (side % 2 == 1) and lo <= at <= hi:
                    left = 0.0                              # 沒有反轉送牆：到這裡為止
            if tx <= ty + 1e-9:
                vx = -vx
            if ty <= tx + 1e-9:
                vy = -vy
    return [(round(x / W, 4), round(y * aspect / W, 4)) for x, y in pts]


def _threat(e: Dict[str, Any]) -> float:
    """敵人自己的威脅權重 e["weight"]（預設 1.0）。不能轉成數字、NaN／inf、<= 0 一律當 1.0（不忽略這隻敵人）。"""
    try:
        v = float(e.get("weight", 1.0))
    except (TypeError, ValueError):
        return 1.0
    return v if math.isfinite(v) and v > 0 else 1.0


def plan(me: Tuple[float, float], allies: List[Tuple[float, float]], enemies: List[Dict[str, Any]], kind: str,
         aspect: float, focus: str = "balance", samples: int = 50, seed: int = 7, top: int = 3,
         field: Sequence[float] = FIELD, path_u: Optional[float] = None, noise: Optional[Dict[str, float]] = None,
         land: Optional[Dict[str, Any]] = None, skills: Sequence[str] = (), gravities: Sequence[Any] = (),
         weakpoints: Sequence[Any] = (), robust: bool = False, hearts: Sequence[Any] = (),
         heart_w: float = 0.0, wp_all_enemies: bool = False, dw_tab: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    """回傳最多 top 個差很多（至少差 12 度）的方向，分數高的在前：
    [{deg, score, hits（平均碰敵人幾次）, best（碰最多次的是第幾個敵人）, best_hits, allies（平均碰到幾個隊友）, boss（平均碰 BOSS 幾次）, reach（會碰到敵人的機率）}]。
    kind 不是 pierce／bounce（還不知道球型）：兩種各算一半，選兩種都不差的方向。沒有敵人時回空的（呼叫端改用別的瞄準）。
    gravities：重力護罩 {x, y, r} 或 (x, y, r)；weakpoints：弱點 {x, y[, r]} 或 (x, y[, r])，r 預設 WP_R（都是 u）。
    沒給（空的）就從 land 的 gravities／weakpoints 鍵讀（terrain.find_universal；land_extra）。有 "gravity" 能力時重力護罩一律無視。
    有弱點時每個結果多一個 wp_hits（平均弱點命中次數）；FOCUS 有 "wp" 權重（weakpoint、pin）才會影響分數。
    反射球的 wp_hits 另外算「撞 BOSS 時球心離弱點 <= WP_R + BALL_R」（見 _simulate 的 bosses）；貫通球不變。
    沒有錄影校準 hit 的 ONNX BOSS（loose_box）半徑誤差用 noise["r_onnx"]（預設 NOISE 的 25u），其他敵人用 noise["r"]。
    敵人 dict 可帶 "weight"（威脅權重，預設 1.0）：乘在這隻敵人的打法權重（FOCUS 的 enemy／boss）上，所以 score、排序、p25_score 都吃得到；
    不能轉成數字、NaN／inf、<= 0 一律當 1.0（_threat）。hits、best、best_hits、boss、best_boss、p25_hits／p25_boss 是碰撞「次數」，不加權。
    沒有人帶 weight（或全是 1.0）時結果逐位元不變。
    robust=True（預設關，舊呼叫的輸出完全不變）時每個結果多幾個欄位，都只做加法、不影響排序：
    - p25_hits／p25_boss／p25_score：誤差模擬的 25 百分位（每一條的碰敵人總次數／碰 BOSS 次數／未扣穩定度的單條分數）。
      樣本＝這個方向前 1 度、自己 2 份、後 1 度（和排序用的 1:2:1 加權一致），也就是「差 1 度、敵人位置差一點，四條裡最差那條附近」。
    - best_boss／best_boss_hits：平均被碰最多次的 BOSS 是第幾個敵人、平均幾次（沒有 BOSS 是 -1、0）。
    - by_kind（只有球型未知時）：{"pierce": {hits, boss, reach}, "bounce": {...}}，同一個方向兩種球型各自的平均（看兩半是否矛盾）。
    board_v2 地形（land 的 shields／damage_walls；沒有就逐位元不變）：反射球碰到盾彈開（shields_of，球型未知時只有反射那一半）；
    沒有反傷害壁（"dw"）的球每撞一次傷害壁扣 DW_PENALTY 分，結果多 dw_hits（平均撞幾次）。
    hearts：愛心 {x, y, r} 或 (x, y, r)（u；殘血時 smart 才給）；heart_w：每條線吃到任一個愛心加的分。有給 hearts 時結果多 heart
    （吃到愛心的機率），robust 時再多 p25_heart（吃到的比例的 25 百分位，0 或 1）。
    地雷（land 的 mines；沒有「反地雷」"mine"／「飛行」"fly"，見 mines_of）：每條路每踩一個扣 MINE_PENALTY 分、最多算 MINE_CAP 個，
    結果多 mine_hits（平均踩幾個，未封頂）；起點就碰到的地雷不算。有傷害壁或地雷要扣分時，結果另多 gain（扣分前的分數），
    「分數 <= 0 不收」看的是 gain（扣分只影響排序、不擋線），所以 score 可能 <= 0。都沒有時逐位元不變。
    wp_all_enemies（2026-12-10，預設關＝輸出逐位元不變、沒有新鍵）：反射球撞任何敵人時看那隻自己的弱點側（_simulate、wp_hosts）；
    結果多 distinct_wp（平均碰到幾個「不同」弱點）、distinct_enemies（平均碰到幾隻「不同」敵人），robust 時再多
    p25_distinct_wp／p25_distinct_enemies。FOCUS 有 "dwp"／"de" 權重（multi_wp）時每條加 不同弱點數×dwp＋不同敵人數×de。
    地形對策表（terrain_policy，2026-12-11）：skills 讓地形變成增益時（掃雷／超掃雷、超反傷害壁、超反重力；buffs_of），增傷照路線順序
    乘在加權命中上（_simulate 的 buffs），所以「先撿地雷／先蹭傷害壁再打 BOSS」的線分數自然較高；結果多 ms_buff_hits／mines_picked、
    sdw_hits／sdw_touch、grav_boost（平均）。skills 沒有增益型能力（或場上沒有對應地形）時逐位元不變。
    dw_tab（dw_table 的結果；None＝逐位元不變）：傷害壁改用長球程的血量預算——每個方向扣 dw_tab["pen"]（取代短球程的 DW_PENALTY × 次數，
    不重複扣），dw_tab["veto"] 的方向（這一發可能扣光血）不進候選。gain 仍是扣分前的分數；dw_hits 仍是短球程的次數。"""
    import numpy as np
    if not enemies:
        return []
    w = FOCUS.get(focus) or FOCUS["balance"]
    box = bounds(aspect, field)
    sx, sy = to_u(*me, aspect)
    start = (min(max(sx, box[0]), box[1]), min(max(sy, box[2]), box[3]))
    boxes = [box_of(e, aspect) for e in enemies]
    isb = np.array([bool(e.get("boss")) for e in enemies])
    loose = np.array([loose_box(e) for e in enemies], bool)
    ew = np.where(isb, w["boss"], w["enemy"]) * np.array([_threat(e) for e in enemies], float)
    al = [to_u(*a, aspect) for a in allies]
    if not all(math.isfinite(v) for v in (sx, sy, *(x for c in boxes for x in c), *(x for a in al for x in a))):
        return []
    if dw_tab is not None and dw_tab["veto"].all():       # 每個方向都可能扣光血：不用模擬
        return []
    nz = {**NOISE, **(noise or {})}
    kinds = [kind] if kind in KINDS else list(KINDS)
    si = sim_inputs(land, skills, start, gravities, weakpoints)        # 和 smart.nominal 同一份（地形對策表 terrain_policy）
    blocks, holes, panels, gates, gv, wv = si["blocks"], si["holes"], si["panels"], si["gates"], si["gv"], si["wv"]
    ww = float(w.get("wp", 0.0))
    dws = si["dws"]
    hv = _circles(hearts, None)
    hw_ = float(heart_w) if math.isfinite(float(heart_w)) else 0.0
    mns = si["mns"]                                                     # 起點就碰到的不算
    traps = bool(dws or mns)
    bf = si["buffs"]                                                    # 增益型地形（沒有就是空的，模擬和計分都不多跑）

    def score(degs: Any, total: int, sd: int) -> Dict[str, Any]:
        per = max(2, total // len(kinds))
        rng = np.random.default_rng(sd)
        dgs: List[Dict[str, Any]] = [{} for _ in kinds]
        parts = [_simulate(start, degs, per, boxes, k, box, path_u, rng, nz, al, blocks + shields_of(land, k), holes, panels, gates,
                           gv, wv, isb, loose, dws, hv, mns, wp_all_enemies=wp_all_enemies, **({"buffs": bf, "diag": dg} if bf else {}))
                 for k, dg in zip(kinds, dgs)]
        pick = lambda j: np.concatenate([p[j].reshape(len(degs), per, *p[j].shape[1:]) for p in parts], axis=1)
        dpick = lambda key: np.concatenate([d[key].reshape(len(degs), per).astype(float) for d in dgs], axis=1)
        hits, ahit, first, wh = pick(0), pick(1), pick(3), pick(6)
        h = np.minimum(hits, 12)          # 同一隻敵人打很多下（卡點）也算分，但一隻最多算到 12 下
        avg = wh / np.maximum(hits, 1)    # 踩板前後平均每一下值多少（沒有弱點板時都是 1）
        s = (((h > 0) * 1.0 + np.maximum(h - 1, 0) * w["repeat"]) * avg * ew).sum(2) + ahit.sum(2) * w["ally"]
        got = {"reach": np.isfinite(first).mean(1)}
        pen = 0.0                         # 傷害壁＋地雷的扣分（每一條），算 gain 用
        if dws:
            dw = pick(8)
            if dw_tab is None:                # 有血量預算時在外面照方向扣（長球程），這裡不重複扣
                s = s - dw * DW_PENALTY
                pen = pen + dw * DW_PENALTY
            got["dw"] = dw.mean(1)
        if mns:
            mh = pick(10).sum(2).astype(float)
            mp = np.minimum(mh, MINE_CAP) * MINE_PENALTY
            s = s - mp
            pen = pen + mp
            got["mine"] = mh.mean(1)
        if hv:
            hh = pick(9).any(2).astype(float)
            s = s + hh * hw_
            got["heart"] = hh.mean(1)
            if robust:
                got["hh"] = hh
        if wv:
            wp = pick(7)
            if ww:
                s = s + np.minimum(wp, WP_CAP) * ww
            got["wp"] = wp.mean(1)
        if bf:                            # 增益型地形：增傷已經乘在加權命中（avg）裡；這裡只加存貨小分、超反傷害壁的弱點增傷，記統計
            if "ms_start" in bf:
                hit_any = (hits.sum(2) > 0).astype(float)
                stored = np.minimum(dpick("ms_left"), dpick("ms_picked"))     # 撿了還沒用掉的（超掃雷開場的存貨不算）
                s = s + MS_STORE_BONUS * stored * hit_any
                got.update(msb=dpick("ms_buff").mean(1), msp=dpick("ms_picked").mean(1))
            if "dwalls" in bf:
                if ww and wv:
                    s = s + np.minimum(dpick("wp_dw"), WP_CAP) * ww * (SUPER_DW_MULT - 1)
                got.update(sdb=dpick("dw_buff").mean(1), sdo=dpick("dw_on").mean(1))
            if "grav" in bf:
                got["sgb"] = dpick("grav_boost").mean(1)
        if wp_all_enemies:                # 每一條碰到幾個不同弱點、幾隻不同敵人（FOCUS 有 dwp／de 才加分）
            dwp = pick(11).sum(2).astype(float)
            den = (hits > 0).sum(2).astype(float)
            s = s + dwp * float(w.get("dwp", 0.0)) + den * float(w.get("de", 0.0))
            got.update(dwp=dwp.mean(1), den=den.mean(1))
            if robust:
                got.update(dwp_all=dwp, den_all=den)
        if robust:                        # 每一條的值（算 25 百分位）、兩種球型各自的平均
            got.update(tot=hits.sum(2), bt=hits[..., isb].sum(2), ss=s)
            if len(kinds) > 1:
                for j, k in enumerate(kinds):
                    q = slice(j * per, (j + 1) * per)
                    got[k + "_hits"] = hits[:, q].mean(1)
                    got[k + "_reach"] = np.isfinite(first[:, q]).mean(1)
        if traps:                         # 扣分前的分數（同樣扣不穩定度）：只拿來決定收不收
            s0 = s + pen
            got["s0"] = s0.mean(1) - 0.25 * s0.std(1)
        return dict(got, s=s.mean(1) - 0.25 * s.std(1), hits=hits.mean(1), allies=ahit.sum(2).mean(1))      # 不穩定的扣一點

    # 先粗略比 360 個方向，再把前幾名（彼此至少差 4 度）用另一組、多很多次的誤差重算；前後 1 度一起算，選稍微偏一點也好的
    degs = np.arange(0, 360, 1.0)
    rough = score(degs, samples, seed)["s"]
    rough = (np.roll(rough, 1) + 2 * rough + np.roll(rough, -1)) / 4
    short: List[float] = []
    if dw_tab is not None:                    # 第一輪就要扣：不然撞得少的方向進不了第二輪
        rough = np.where(dw_tab["veto"], -np.inf, rough - dw_tab["pen"])
    for i in np.argsort(-rough):
        if not np.isfinite(rough[i]):
            break
        if all(abs((degs[i] - d + 180) % 360 - 180) >= 4 for d in short):
            short.append(float(degs[i]))
        if len(short) >= REFINE:
            break
    tri = np.array([(d + o) % 360 for d in short for o in (-1, 0, 1)])
    fine = score(tri, samples * 8, seed + 1)
    m = lambda key: fine[key].reshape(len(short), 3, *fine[key].shape[1:])
    val = (m("s") * np.array([1, 2, 1])).sum(1) / 4
    val0 = (m("s0") * np.array([1, 2, 1])).sum(1) / 4 if traps else val
    if dw_tab is not None:
        val = val - dw_tab["pen"][[int(d) for d in short]]
    out: List[Dict[str, Any]] = []
    for i in np.argsort(-val):
        dg, v = short[int(i)], float(val[i])
        if not math.isfinite(v) or not math.isfinite(float(val0[i])) or float(val0[i]) <= 0:
            continue                      # 扣分前就沒有價值的才不收（傷害壁、地雷扣分不擋線）
        if any(abs((dg - o["deg"] + 180) % 360 - 180) < 12 for o in out):
            continue
        hm = m("hits")[i][1]
        b = int(hm.argmax())
        out.append({"deg": dg, "score": round(v, 2), "hits": round(float(hm.sum()), 1),
                    "best": b, "best_hits": round(float(hm[b]), 1), "boss": round(float(hm[isb].sum()), 1),
                    "allies": round(float(m("allies")[i][1]), 1), "reach": round(float(m("reach")[i][1]), 2)})
        if wv:
            out[-1]["wp_hits"] = round(float(m("wp")[i][1]), 2)
        if dws:
            out[-1]["dw_hits"] = round(float(m("dw")[i][1]), 2)
        if mns:
            out[-1]["mine_hits"] = round(float(m("mine")[i][1]), 2)
        if traps:
            out[-1]["gain"] = round(float(val0[i]), 2)
        if hv:
            out[-1]["heart"] = round(float(m("heart")[i][1]), 2)
        if wp_all_enemies:
            out[-1].update(distinct_wp=round(float(m("dwp")[i][1]), 2), distinct_enemies=round(float(m("den")[i][1]), 2))
        if bf:                            # 增益統計（平均；有對應增益才有這些鍵）
            if "ms_start" in bf:
                out[-1].update(ms_buff_hits=round(float(m("msb")[i][1]), 2), mines_picked=round(float(m("msp")[i][1]), 2))
            if "dwalls" in bf:
                out[-1].update(sdw_hits=round(float(m("sdb")[i][1]), 2), sdw_touch=round(float(m("sdo")[i][1]), 2))
            if "grav" in bf:
                out[-1]["grav_boost"] = round(float(m("sgb")[i][1]), 2)
        if robust:
            pool = lambda key: np.concatenate([m(key)[i][0], m(key)[i][1], m(key)[i][1], m(key)[i][2]])
            q25 = lambda key: float(np.percentile(pool(key), 25))
            bb = int(np.flatnonzero(isb)[hm[isb].argmax()]) if isb.any() else -1
            out[-1].update(p25_hits=round(q25("tot"), 1), p25_boss=round(q25("bt"), 1), p25_score=round(q25("ss"), 2),
                           best_boss=bb, best_boss_hits=round(float(hm[bb]), 1) if bb >= 0 else 0.0)
            if hv:
                out[-1]["p25_heart"] = round(q25("hh"), 2)
            if wp_all_enemies:
                out[-1].update(p25_distinct_wp=round(q25("dwp_all"), 2), p25_distinct_enemies=round(q25("den_all"), 2))
            if len(kinds) > 1:
                out[-1]["by_kind"] = {k: {"hits": round(float(m(k + "_hits")[i][1].sum()), 1),
                                          "boss": round(float(m(k + "_hits")[i][1][isb].sum()), 1),
                                          "reach": round(float(m(k + "_reach")[i][1]), 2)} for k in kinds}
        if len(out) >= top:
            break
    return out


def describe(p: Dict[str, Any]) -> str:
    return (f"{p['deg']:.0f}°，預計碰敵人 {p['hits']:.1f} 次" + (f"（BOSS {p['boss']:.1f}）" if p["boss"] >= 0.1 else "") +
            (f"，同一隻最多 {p['best_hits']:.1f} 次" if p["best_hits"] >= 2 else "") + f"，經過隊友 {p['allies']:.1f} 顆")


# ---------- 撞兩個隊友（2026-12-02 使用者：低難度靠友情，至少撞 2 個隊友） ----------
# 只看路線開頭：書庫開發組 31 發比對錄影，整條路線預測經過哪幾顆隊友只對 10 發；只看前段、球心離隊友夠近才算，
# 貫通球「說會碰到」35 次裡 32 次錄影上真的碰到（剩下 1 次是錄影追錯）。反射球碰到敵人後會偏，所以算到第一隻看得到的敵人為止，
# 而且 BOSS 沒有樣板時看不到，反射球最多只算 COMBO_BOUNCE_U。移動陷阱（踩到照箭頭改方向）還認不出來：路線經過它就不準。
# COMBO_U、COMBO_D 是在同一批 31 發上挑的，要用沒看過的關卡再驗證（2026-12-02 凍結）。
COMBO_U = 700.0          # 只算前面這麼長的路程（u）
COMBO_BOUNCE_U = 700.0   # 反射球、不知道球型：最多只算這麼長（第一隻看得到的敵人前；2026-12-05 由 450 放寬）
COMBO_D = 55.0           # 球心離隊友中心不超過這麼多才算「會碰到」（真的碰到是 80；留 25 給角度誤差；2026-12-05 由 45 放寬）
# 2026-12-05 放寬的依據（書庫 iPhone 7／8 有錄影、知道球型的發數，照實際出手方向算）：預測會碰到的隊友，
# 舊值 450/45 反射 62 顆中 60 顆、貫通 122 顆中 105 顆真的碰到；新值 700/55 反射 65 顆中 63 顆、貫通 123 顆中 106 顆，準度不變。
# 找得到「撞兩個隊友」方向的回合（158 發出手前截圖）：41%→54%（反射 30%→45%，貫通 83%→90%）。剩下的反射球多半是隊友在第一隻敵人後面。
COMBO_JITTER = 1.0       # 出手方向實測誤差約 1 度：前後 1 度都要碰到同樣多顆才採用
# 第二層（2026-12-03）：貫通球前 700u 找不到，才算到 1200u。依據（書庫 iPhone 7 有錄影的 58 發貫通，含驗證組，所以要再實測）：
# 錄影路線離開預測線 >45 的只有 6 發，其中在 1200u 以內的 3 發；照實際方向預測會碰到的隊友，700～1400u 有 6 次、錄影上 6 次都碰到。
# 反射球不延長：撞到小怪後有時穿過（小怪被打死）、有時彈開，錄影上每發能看清楚的太少，分不出規則。
COMBO_LONG_U = 1200.0
# 第三層（2026-12-06）：反射球（球型由使用者說明或看影片確認、寫在關卡 ball_types 的；不知道球型不用）前兩層找不到，才讓路線碰到敵人後照框反彈、繼續算到 COMBO_BOUNCE_U。
# 框不準（小怪框只用 2 次碰撞配過、沒樣板的 BOSS 看不到、一擊打死會直接穿過），所以 9 種變化
# （沒量過的框 0.85／1.0／1.15 倍 × 方向 -1／0／+1 度）都要碰到同樣的隊友才採用。
# 依據（書庫無陷阱關 iPhone 8，12/5 17:00～12/6 06:20，243 發反射球出手前截圖，都是沒拿來調參數的資料）：
# 找得到撞兩顆的回合 42%→53%；照實際出手方向（146 發有錄影）：碰敵人後才預測會碰到的隊友 8 顆中 6 顆真的碰到
# （沒找到方向時改打最近隊友，那種回合撞兩顆的比例約 48%）。樣本少、只有書庫，要實測再驗證。
COMBO_BOX_SCALES = (0.85, 1.0, 1.15)


def _bounce_combo(me, allies, enemies, aspect, field, land, skills, need, reach_u, dw_tab=None):
    """第三層：反射球碰敵人後照框反彈繼續算，9 種變化都碰到的隊友才算。"""
    memo: Dict[Tuple[float, float], Dict[int, Tuple[float, float]]] = {}
    lines: Dict[Tuple[float, float], List[Tuple[float, float]]] = {}
    hz_on = _hazard_land(land, skills)

    def at(d: float, s: float) -> Dict[int, Tuple[float, float]]:
        k = (round(d % 360, 3), s)
        if k not in memo:
            path = trace(me, k[0], enemies, "bounce", aspect, max_hits=30, field=field, path_u=reach_u + 50, land=land,
                         skills=skills, box_scale=s)
            lines[k] = _cut([to_u(x, y, aspect) for x, y in path], reach_u)
            memo[k] = _allies_on(lines[k], allies, aspect)
        return memo[k]

    best, key = None, None
    for d in [i * 0.5 for i in range(720)]:
        if _combo_dw_bad(dw_tab, d):
            continue
        mid = at(d, 1.0)
        if len(mid) < need:
            continue
        common, seen = set(mid), [mid]
        for s in COMBO_BOX_SCALES:
            for dj in (-COMBO_JITTER, 0.0, COMBO_JITTER):
                if (s, dj) == (1.0, 0.0) or len(common) < need:
                    continue
                g = at(d + dj, s)
                seen.append(g)
                common &= set(g)
        if len(common) < need:
            continue
        margin = min(COMBO_D - g[n][0] for g in seen for n in common)
        reach = max(mid[n][1] for n in common)
        hz = _combo_hazard(lines[(round(d % 360, 3), 1.0)], land, skills, aspect, field) if hz_on else None
        k = _combo_key(len(common), margin, reach, hz, None if dw_tab is None else float(dw_tab["pen"][dw_at(dw_tab, d)]))
        if key is None or k > key:
            best, key = _combo_out(d, common, margin, reach, hz), k
    return best


def _hazard_land(land: Optional[Dict[str, Any]], skills: Sequence[str]) -> bool:
    """這顆球在這個盤面上，撞兩個隊友那層要不要看地形（有傷害壁或地雷，而且不是被能力無視）。"""
    pol = terrain_policy(skills)
    land = land or {}
    return bool((wall_segs(land) and pol["damage_wall"] != IGNORE) or
                ((land.get("mines") or ()) and pol["mine"] != IGNORE))


def _combo_key(n: int, margin: float, reach: float, hz: Optional[Dict[str, Any]], dw_pen: Optional[float] = None) -> Tuple:
    """撞兩個隊友候選的排序鍵（大的好）。hz＝None（盤面沒有要看的地形）時和以前的 (幾顆, 邊界, -路程) 同順序。
    dw_pen：傷害壁血量預算的扣分（dw_table 的 pen，滿血撞 1 次約 3 分）；有給時「顆數 − 扣分」以 0.5 分一級取代單看顆數。"""
    if hz is not None and dw_pen is not None:
        return (-int(hz["dw"] > 0), round((n - dw_pen) * 2), -min(hz["mine"], MINE_CAP) * MINE_PENALTY, round(margin / 5), hz["pick"], -reach)
    if hz is None:
        return (0, n, 0.0, round(margin / 5), 0, -reach)
    pen = hz["dw"] * DW_PENALTY + min(hz["mine"], MINE_CAP) * MINE_PENALTY
    return (-int(hz["dw"] > 0), n, -pen, round(margin / 5), hz["pick"], -reach)


def _combo_dw_bad(dw_tab: Optional[Dict[str, Any]], d: float) -> bool:
    """血量預算不准這個撞隊友方向：可能扣光血，或比全方向撞得最少的多扣超過 COMBO_DW_SLACK 的現有血量。"""
    if dw_tab is None:
        return False
    i = dw_at(dw_tab, d)
    return bool(dw_tab["veto"][i]) or float(dw_tab["frac"][i]) > float(dw_tab["frac"].min()) + COMBO_DW_SLACK


def _combo_out(d: float, common: Any, margin: float, reach: float, hz: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    out = {"deg": d, "allies": sorted(common), "margin": round(margin, 1), "reach": round(reach, 1)}
    if hz is not None:                # 只有盤面有要看的地形時才多這幾個鍵（沒有時結果和以前一樣）
        out.update(dw_touch=int(hz["dw"]), mine_touch=int(hz["mine"]), buff_pick=int(hz["pick"]))
    return out


def _cut(pts: List[Tuple[float, float]], s: float) -> List[Tuple[float, float]]:
    out, acc = [pts[0]], 0.0
    for a, b in zip(pts, pts[1:]):
        d = math.dist(a, b)
        if acc + d >= s:
            f = (s - acc) / (d or 1.0)
            out.append((a[0] + f * (b[0] - a[0]), a[1] + f * (b[1] - a[1])))
            return out
        acc += d
        out.append(b)
    return out


def _seg_d(p: Tuple[float, float], a: Tuple[float, float], b: Tuple[float, float]) -> Tuple[float, float]:
    """點 p 到線段 ab 的距離，和最近點在線段上的比例。"""
    ax, ay = b[0] - a[0], b[1] - a[1]
    l2 = ax * ax + ay * ay or 1.0
    t = max(0.0, min(1.0, ((p[0] - a[0]) * ax + (p[1] - a[1]) * ay) / l2))
    return math.dist(p, (a[0] + t * ax, a[1] + t * ay)), t


def _first_enemy(pts: List[Tuple[float, float]], boxes: List[Tuple[float, float, float, float]]) -> float:
    """沿著路線走，第一次碰到敵人框（加球半徑）時走了多遠；沒碰到回 inf。
    起點已經在框裡的那幾個框：方向往外（離開）先不算，路線第一次走出去之後才算（和 trace／_simulate 的起點框一樣；原本一律回 0，反射球短層永遠找不到）；
    方向往框內（_out_normal，同 trace／_simulate）回 0：反射球會當場彈回。只有 combo_at 的反射／球型未知在用。"""
    acc = 0.0
    inn = lambda x, y, c: abs(x - c[0]) <= c[2] + BALL_R and abs(y - c[1]) <= c[3] + BALL_R
    skip = {j for j, c in enumerate(boxes) if inn(pts[0][0], pts[0][1], c)} if pts else set()
    if skip:
        import numpy as np
        v = next(((b[0] - pts[0][0], b[1] - pts[0][1]) for b in pts[1:] if math.dist(b, pts[0]) > 1e-9), None)
        for j in skip:
            c = boxes[j]
            if v and float(np.dot(_out_normal(np.array([pts[0][0] - c[0], pts[0][1] - c[1]]), np.array(c[2:])), v)) < 0:
                return 0.0
    for a, b in zip(pts, pts[1:]):
        d = math.dist(a, b)
        k = max(1, int(d // 5))
        for i in range(k + 1):
            x, y = a[0] + (b[0] - a[0]) * i / k, a[1] + (b[1] - a[1]) * i / k
            if skip:
                skip = {j for j in skip if inn(x, y, boxes[j])}
            if any(inn(x, y, c) for j, c in enumerate(boxes) if j not in skip):
                return acc + d * i / k
        acc += d
    return math.inf


def combo_at(me: Tuple[float, float], allies: Dict[int, Tuple[float, float]], enemies: List[Dict[str, Any]], kind: str,
             aspect: float, deg: float, field: Sequence[float] = FIELD, land: Optional[Dict[str, Any]] = None,
             skills: Sequence[str] = (), reach_u: Optional[float] = None) -> Dict[int, Tuple[float, float]]:
    """這個方向在路線開頭（reach_u，預設 COMBO_U）會碰到哪幾顆隊友：{第幾顆: (球心距離, 走多遠碰到)}。"""
    return _combo_line(me, allies, enemies, kind, aspect, deg, field, land, skills, reach_u)[0]


def _combo_line(me, allies, enemies, kind, aspect, deg, field=FIELD, land=None, skills=(), reach_u=None):
    """combo_at 的本體：回 (碰到的隊友, 算隊友用的那段路線（u，已經截短）)。地形避讓（_combo_hazard）看同一段路線。"""
    reach_u = COMBO_U if reach_u is None else reach_u
    path = trace(me, deg, [], "pierce", aspect, max_hits=30, field=field, path_u=reach_u + 50, land=land, skills=skills)
    pts = [to_u(x, y, aspect) for x, y in path]
    limit = reach_u
    if kind != "pierce":            # 反射或不知道球型：算到第一隻看得到的敵人（或盾：反射球會被盾彈開）為止
        limit = min(limit, COMBO_BOUNCE_U, _first_enemy(pts, [box_of(e, aspect) for e in enemies] + shields_of(land, "bounce")))
    cut = _cut(pts, limit)
    return _allies_on(cut, allies, aspect), cut


# 撞兩個隊友那層的地形避讓（2026-12-11）：只在「前後 1 度都穩定撞到 need 顆」的候選之間排序，不改門檻。
# 看的是算隊友那一段路線（combo_at 截短的開頭）：沒有對應能力的傷害壁（每撞一次）、地雷（每個最多一次、最多 MINE_CAP 個，起點就碰到的不算）。
# 排序：撞不撞傷害壁 → 撞到幾顆隊友 → 扣分（DW_PENALTY × 傷害壁次數＋MINE_PENALTY × 地雷數）→ 離碰不到多遠 → 增益（掃雷撿幾個地雷、
# 超反傷害壁有沒有先蹭到牆）→ 越早撞到越好。沒有傷害壁、地雷時前兩個鍵都是 0，排序和以前一樣。
# 每一層（short／long／bounce）的最好候選都撞到沒有對應能力的傷害壁 → 換下一層找；全部都撞 → 這層不給（回 None，原因寫進 why），
# 交給下一層（smart 的清怪／BOSS 線會照傷害壁扣分選）。
COMBO_DW_SLACK = 0.1          # 傷害壁血量預算：撞隊友那條線最多比「全方向撞得最少的」多扣這麼多比例的現有血量（滿血約多撞半次）。暫定
COMBO_WALL_TOL = 1.0          # 轉折點離牆 <= 這麼多（u）算撞牆（trace 的點四捨五入到 4 位小數，差不到 0.1u）


def _combo_hazard(pts: List[Tuple[float, float]], land: Optional[Dict[str, Any]], skills: Sequence[str], aspect: float,
                  field: Sequence[float]) -> Dict[str, Any]:
    """撞兩個隊友那段路線（u）上：沒有對應能力的傷害壁撞幾次（dw）、地雷踩幾個（mine）、增益撿到多少（pick：掃雷撿的地雷數＋超反傷害壁蹭到牆算 1）。"""
    pol = terrain_policy(skills)
    segs = wall_segs(land) if pol["damage_wall"] in (HAZARD, DAMAGE_BUFF) else []
    x0, x1, y0, y1 = bounds(aspect, field)
    touch = 0
    for q in pts[1:-1]:                       # 中間的轉折點才是反彈（最後一點是截斷處）
        for side, lo, hi in segs:
            at = q[1] if side < 2 else q[0]
            wall = (x0, x1, y0, y1)[side]
            if abs((q[0] if side < 2 else q[1]) - wall) <= COMBO_WALL_TOL and lo <= at <= hi:
                touch += 1
                break
    mines = _circles((land or {}).get("mines", ()) or (), None) if pol["mine"] in (HAZARD, DAMAGE_BUFF) else []
    on = 0
    for mx, my, mr in mines:
        if pts and math.dist(pts[0], (mx, my)) <= mr + BALL_R:
            continue                          # 起點就碰到的不算（同 plan）
        if any(_seg_d((mx, my), a, b)[0] <= mr + BALL_R for a, b in zip(pts, pts[1:])):
            on += 1
    out = {"dw": touch if pol["damage_wall"] == HAZARD else 0, "mine": on if pol["mine"] == HAZARD else 0, "pick": 0}
    if pol["mine"] == DAMAGE_BUFF:
        out["pick"] += min(on, MS_MAX)
    if pol["damage_wall"] == DAMAGE_BUFF and touch:
        out["pick"] += 1
    return out


def _allies_on(pts: List[Tuple[float, float]], allies: Dict[int, Tuple[float, float]], aspect: float) -> Dict[int, Tuple[float, float]]:
    """路線（u）經過哪幾顆隊友：{第幾顆: (球心距離, 走多遠碰到)}。"""
    out: Dict[int, Tuple[float, float]] = {}
    if len(pts) < 2:
        return out
    for n, a in allies.items():
        au, acc = to_u(*a, aspect), 0.0
        if math.dist(au, pts[0]) < 2 * BALL_R:
            continue          # 和自己疊在一起：多半是同一顆被認成兩顆，不算隊友（2026-12-02 審查）
        for p, q in zip(pts, pts[1:]):
            d, t = _seg_d(au, p, q)
            if d <= COMBO_D:
                out[n] = (round(d, 1), round(acc + t * math.dist(p, q), 1))
                break
            acc += math.dist(p, q)
    return out


def combo(me: Tuple[float, float], allies: Dict[int, Tuple[float, float]], enemies: List[Dict[str, Any]], kind: str,
          aspect: float, field: Sequence[float] = FIELD, land: Optional[Dict[str, Any]] = None,
          skills: Sequence[str] = (), need: int = 2, why: Optional[List[str]] = None,
          dw_tab: Optional[Dict[str, Any]] = None, walled_out: Optional[List[Dict[str, Any]]] = None) -> Optional[Dict[str, Any]]:
    """找一個前後 1 度都會碰到 need 顆以上隊友的方向。回 {deg, allies（第幾顆）, margin（離「碰不到」還差多少 u）, reach（碰到最後一顆時走多遠）,
    tier（short＝前 COMBO_U 內；long＝貫通球算到 COMBO_LONG_U 才找到；bounce＝反射球碰敵人反彈後才找到）}，找不到回 None（呼叫端改用最近隊友，日誌寫明）。
    排序：碰到幾顆 → 離邊界多遠 → 越早碰到越好。
    地形避讓（2026-12-11，_combo_key）：盤面有傷害壁／地雷（而且這顆球不是無視）時，結果多 dw_touch／mine_touch／buff_pick，
    沒有對應能力的傷害壁優先避開；每一層的最好候選都會撞到就回 None，原因加進 why（給了清單才寫）。沒有這些地形時和以前完全一樣。
    dw_tab（dw_table；None＝和以前一樣）：整條長球程會撞太多次傷害壁的方向不用（_combo_dw_bad），其餘照扣血比例排序。
    walled_out：給了清單就放進每一層因為會撞傷害壁被否決的最好候選（同回傳的格式，含 tier）；不影響回傳值。"""
    if not all(math.isfinite(v) for v in (*me, *(c for a in allies.values() for c in a))):
        return None
    tiers = [("short", lambda: _combo(me, allies, enemies, kind, aspect, field, land, skills, need, COMBO_U, dw_tab))]
    if kind == "pierce":
        tiers.append(("long", lambda: _combo(me, allies, enemies, kind, aspect, field, land, skills, need, COMBO_LONG_U, dw_tab)))
    if kind == "bounce":
        tiers.append(("bounce", lambda: _bounce_combo(me, allies, enemies, aspect, field, land, skills, need, COMBO_BOUNCE_U, dw_tab)))
    walled: List[str] = []
    for tier, run in tiers:
        best = run()
        if not best:
            continue
        if best.get("dw_touch", 0) > 0:        # 這一層前後 1 度都穩的候選全部會撞到沒有對應能力的傷害壁：換下一層找
            walled.append(f"{best['deg']:.1f}°（{tier}，撞第 {'、'.join(map(str, best['allies']))} 顆，會撞傷害壁 {best['dw_touch']} 次）")
            if walled_out is not None:
                walled_out.append(dict(best, tier=tier))
            continue
        return dict(best, tier=tier)
    if walled and why is not None:
        why.append("撞兩個隊友的穩定方向都會撞到沒有對應能力的傷害壁，這層不用：" + "、".join(walled))
    elif dw_tab is not None and why is not None:
        why.append("撞兩個隊友找不到「前後 1 度都穩、整條線又不會撞太多次傷害壁」的方向")
    return None


def _combo(me, allies, enemies, kind, aspect, field, land, skills, need, reach_u, dw_tab=None):
    degs = [i * 0.5 for i in range(720)]
    lines = {d: _combo_line(me, allies, enemies, kind, aspect, d, field, land, skills, reach_u) for d in degs}
    got = {d: v[0] for d, v in lines.items()}
    hz_on = _hazard_land(land, skills)
    best, key = None, None
    for d in degs:
        mid = got[d]
        if len(mid) < need:
            continue
        side = [got[(d - COMBO_JITTER) % 360], got[(d + COMBO_JITTER) % 360]]
        common = set(mid).intersection(*side)
        if len(common) < need or _combo_dw_bad(dw_tab, d):
            continue
        margin = min(COMBO_D - g[n][0] for g in (mid, *side) for n in common)
        reach = max(mid[n][1] for n in common)
        hz = _combo_hazard(lines[d][1], land, skills, aspect, field) if hz_on else None      # 只算過門檻的候選
        k = _combo_key(len(common), margin, reach, hz, None if dw_tab is None else float(dw_tab["pen"][dw_at(dw_tab, d)]))
        if key is None or k > key:
            best, key = _combo_out(d, common, margin, reach, hz), k
    return best
