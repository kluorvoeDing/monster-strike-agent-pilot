"""
看一張戰鬥畫面：輪到第幾顆、四顆球在哪、每個答案的依據是什麼（2026-12-01）。只讀圖，不碰手機。
單人（farm_training）、連線（farm_coop）、刷羈絆（farm_bond）都一場用一個 Eyes。

球的位置依序用：球號樣板 → 文字辨識的 1st～4th → 球自己的樣子（ball_tracker，要看過開場）
→ 單人、另外三顆都找到時，輪到的那顆用沒被擋住的部分找（連續兩張都在同一個地方才用，來源寫「部分球圖」）
→ 最後手段「ONNX消除法」（2026-12-10，單人／連線／刷羈絆共用，見 elim_candidates、Eyes._eliminate）：
  輪到的那顆這一回合用上面所有方法（含呼叫端補的 1P～4P、放大文字）都沒找到、另外三顆這一回合都用看得到編號的方法確認過
  （球號／文字／放大文字／1P～4P／編號樣板，球圖不算：ELIM_KNOWN_SRC），模型有 ally 類別而且這台可用，才看 ally 框；另外三顆各一對一認領
  50u 內最近的一個框（三顆都要認領到；剩的框離已知球 <55u＝疊球就不用）、扣掉場外的，只剩剛好一個高信心框、
  而且連續兩張在同一處才用。0 個、2 個以上、已知不到三顆、已知球對不到框、疊球、沒有 ally 模型：照舊安全停下（不猜）。
1P～4P 是玩家編號，分得出是第幾顆時才由呼叫端用 add() 補。每個位置都記下截圖時間和來源。

不會用到舊位置，靠這幾條（2026-12-01 審查時都重現過出錯）：
- 每換一次輪到的人（變成 None 也算），turn_id 就加 1，turn_t 重新算；第一次出手只用 turn_t 之後看到的球（balls()）。
- 中斷（暫停、離開遊戲、離開戰鬥畫面、太久沒看）就全部忘掉，回來重新看（interrupt／away／GAP_S）。
- 同一顆要再拉：只用上一發之後、最後兩張截圖都看到而且沒動的球（still()），而且出手後沒有離開過原位。
  離開過＝射出去了（就算又停回原位附近），同一回合不管多久都不能再拉，不然可能剛好換人、用舊方向射了下一顆。
  多人房可能漏看別人，所以輪次變過、滿 MOVED_S 秒才能再拉；單人四顆都看得到，要中斷過（暫停…）才行。
- 開場只在自己按了出擊之後到「第一次出手、輪到別顆、不是第 1 關、中斷」之前算（opening），關掉就不會再打開。
- 第幾關用呼叫端換算過的波次（see 的 wave＝wave_read 的讀值）；沒給才用這張的 battle_no（連線、刷羈絆）。
"""
import math
import os
import pickle
import re
import sys
import time
from typing import Any, Dict, List, Optional, Tuple

from ms import ROOT as HERE
sys.path.insert(0, HERE)
from ms.battle import tracker as BT  # noqa: E402
from ms.battle import view as V  # noqa: E402
from ms.screens import common as S  # noqa: E402
from ms.battle import turn as TV  # noqa: E402
from ms.battle import hud as HUD  # noqa: E402   隊伍列四張卡的小分類器（2026-12-13）
from ms.battle import ss as SSM  # noqa: E402    SS 等 2 段要前後兩張的 hud（ss.note）

GAP_S = 20.0             # 這麼久沒看畫面就當作中斷過。半自動等使用者時，主手機約 10～14 秒看一次，不能比它短
OPEN_GAP_S = 6.0         # 開場時只要這麼久沒看，就不再當成開場（可能已經有人射過）
OPEN_WAIT_S = 120.0      # 按出擊後這麼久才看到戰鬥畫面，就不當成開場
STILL = 0.012            # 兩張截圖的球位置差這麼少，才算沒動
MOVED = 0.03             # 球離開出手的位置這麼多，就是真的射出去了（停著的起伏最多 6 px＝0.005～0.008）
MOVED_S = 30.0           # 射出去之後輪次變過（單人是中斷過），而且過了這麼久，才可能是新的回合
KEEP_S = 24 * 3600.0     # 記住的樣子最多留一天
OLD_TRIES = 30           # 接回時，看這麼多張卡面還沒全部對上，就當成別隊的
NEVER = float("inf")

# ---------- ONNX消除法（2026-12-10；ALLY_MIN 用 board_v3 離線 eval 訂過，其餘門檻暫定；都還沒有實機實測） ----------
# 起因：12/10 一晚 13 次「找不到自己的球」，多半是球號被最上排的 BOSS 血條蓋住，另外三顆都看得到。
# 做法：只有「另外三顆這一回合都用看得到編號的方法（ELIM_KNOWN_SRC，球圖不算）確認過」時，把 ONNX 的 ally（我方球本體）框扣掉三顆已知的，剩剛好一個才是輪到的那顆。
# 用的是 detector 的 ally 類別（board_v3 起才有；v1／v2 沒有就完全不做）。位置只給這一回合出手用，不餵給球的樣子（ball_tracker）。
ARROW_SRC = "箭頭"         # pos 的來源：拉弓不放手、看遊戲畫的箭頭算出來的（ms/battle/aim_probe.py，2026-12-22；箭頭以球心為中心，不補偏差）
ELIM_SRC = "ONNX消除法"   # pos 的來源（不在 view.DX_SRC：框中心就是球心，不補左右偏差）
# 「另外三顆這一回合確認過」只收看得到編號的來源（白名單：以後新增的來源預設不算）。球圖／部分球圖（ball_tracker）不算：
# tracker 把第 j 顆誤配到第 k 顆半被蓋住的球身上時，消除法會把 k 的框當成 j 扣掉、再把 j 的球身挑給 k（2026-12-10 審查 M1）
ELIM_KNOWN_SRC = frozenset({"球號", "文字", "放大文字", "玩家編號", "編號樣板"})
GUESS_SRC = frozenset({ELIM_SRC, ARROW_SRC})     # 不是直接看到球號、另外推出來的位置：不寫進 seen、不分享給別台、不能拿來重拉
ALLY = "ally"
ALLY_MIN = 0.70           # 採用的那一個框最低信心。2026-12-10 用 tools/eval_ally_elim.py 在 board_v3 掃：0.60 時留一法單張有 1 次挑錯
                          # （main16pm 20261209-211142_001_after 第 4 顆，信心 0.674，球被爆炸特效蓋住，選到 69u 外的框）；
                          # 0.70 排除它，12 個歷史 fixture 救回的仍是同樣 7 張。還沒有實機驗證
ALLY_FLOOR = 0.30         # 「還有別的候選」的信心底線：0.30～ALLY_MIN 的框也算競爭者（多一個就不用），避免只看高信心時 2 個變 1 個
# 已知三顆「一對一認領」框（2026-12-10 晚改；原本是「離任何已知球 80u 內的框全部扣掉」，最上排兩顆貼著時輪到那顆自己的框也被扣掉：
# 20:57:48～50 四台都「ally 框 4 個、80u 內 4、剩 0」，iPhone 7 那張第 4 顆的框離第 3 顆 72.6u）。
# 數字都是 tools/eval_ally_elim.py 的留一法資料（12/9 20:00～12/10 21:00，477 張四顆球號都找得到）量的：
ELIM_MATCH_U = 50.0       # 已知球只認領球心這麼近以內（u，寬 750 的像素）最近的一個框。球號推的球心到自己的框：中位 4u、p99 29.5u，
                          # 30～50u 只有 3 次，其餘 16 次 >60u（框沒出來）；40～60 掃過結果完全一樣。比貼著的鄰球（80u）近很多
ELIM_SEP_U = 55.0         # 認領完還剩的框離任何已知球心這麼近 → 整張不用（疊球或同一顆的重複框，分不出就停，BATTLE_SPEC 疊球照舊停）。
                          # 資料：不是任何一顆球的框離最近球心最少 59.5u；12/10 三個疊球 fixture 是 9～12u；貼著的第 4 顆 72.6u、77u 照常
ELIM_TWIN_U = 60.0        # 兩顆已知球（看得到編號）心距 < 這個值才可以共用一個框（疊在一起時模型常只出一個框：03:43 iPad 第 2、3 顆 46u）。
                          # 共用只會讓認領的框變少、剩下的變多（更保守），不會把 k 的框分給已知球
ELIM_STILL_U = STILL * 750  # 兩張的框中心每軸差這麼多以內（9 u）才算同一處：和 still() 的 STILL 一樣，換成 u 各台通用
ELIM_T_EPS = 1e-3        # 消除法的位置記在「這張截圖時間 − 1 ms」（見 Eyes._eliminate）
ELIM_FIELD_PAD_U = 10.0   # 球心可到範圍（PROFILES field）往外放寬（u）。停在牆邊的球心剛好在 field 邊上，框中心抖幾 u 就會出界；
                          # 這是相對規格「框中心在 field 內」的放寬（暫定，v3 出來後用 tools/eval_ally_elim.py 量框中心偏差再訂）


def battle_label(items: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """左下角的 BATTLE 字；沒看到回 None。"""
    return next((i for i in items if S.norm(i["text"]).upper().startswith("BATTLE") and i["x"] < 0.15 and i["y"] > 0.75), None)


def battle_no(items: List[Dict[str, Any]]) -> Optional[int]:
    """左下角 BATTLE 下面的數字（第幾關）。讀不到回 None。"""
    b = battle_label(items)
    if not b:
        return None
    n = next((S.norm(i["text"]) for i in items if i is not b and i["x"] < 0.15 and 0 < i["y"] - b["y"] < 0.035), "")
    return int(n) if re.fullmatch(r"[0-9]{1,2}", n) and 1 <= int(n) <= 20 else None      # 「①」的 isdigit() 也是 True


def battle_zoom(png: str, items: List[Dict[str, Any]], rect: Any) -> Optional[int]:
    """看得到 BATTLE 字、數字沒讀到（iPhone XS 的 1、4）：同一張截圖把那一小塊放大 3 倍再辨識一次（不多截圖）。讀不到回 None。"""
    b = battle_label(items)
    if not b:
        return None
    import tempfile
    from PIL import Image
    from ms.core import devices as D
    x0, y0, x1, y1 = rect
    top, bot = b["y"] - 0.02, min(1.0, b["y"] + 0.045)
    im = Image.open(png).convert("RGB")
    W, H = im.size
    c = im.crop((int(x0 * W), int((y0 + top * (y1 - y0)) * H), int((x0 + 0.15 * (x1 - x0)) * W), int((y0 + bot * (y1 - y0)) * H)))
    fd, tmp = tempfile.mkstemp(suffix=".png")
    os.close(fd)
    try:
        c.resize((c.width * 3, c.height * 3), Image.LANCZOS).save(tmp)
        got = D.vision_ocr(tmp)
    finally:
        os.remove(tmp)
    got = [dict(i, x=i["x"] * 0.15, y=top + i["y"] * (bot - top)) for i in got]
    return battle_no(got if battle_label(got) else [b] + got)


WAVE_JUMPS = (1, 2)      # 換波只收比目前大 1 或 2（4 讀不到時 3→5 合法）
OCR = object()           # Eyes.see 的 wave 沒給：用這張的 battle_no


def wave_step(cur: Optional[int], seen: Optional[int]) -> Tuple[Optional[int], bool]:
    """BATTLE 數字合理性（單人主迴圈每張戰鬥畫面用一次）：(目前的波次, 這張讀到的 battle_no) →（波次, 是不是換波）。
    目前的波次：自己按出擊的新一場從 1 開始；接回、還沒讀到過（None）時第一個讀到的照收。
    之後只收 cur+1、cur+2；變小（2↔3 跳動）、跳太多（main16pm 開場把 1 讀成 7）、讀不到（None）都不換波。"""
    if seen is None:
        return cur, False
    if cur is None or seen - cur in WAVE_JUMPS:
        return seen, True
    return cur, False


def wave_read(cur: Optional[int], seen: Optional[int], hold: bool = False) -> Tuple[Optional[int], Optional[int]]:
    """→（新的目前波次, 這張給下游用的讀值）。讀值：讀不到＝None（下游照「讀不到」處理）；讀到但不合理＝目前波次；
    合理＝讀到的。下游（Eyes 開場、收圖模式、友情試打）拿到的讀值不會比目前波次小，所以它們「變大才換波」不會被誤讀卡住。
    hold：自己按出擊的新一場、還沒有人射過（單人只有自己會射，波次不可能變）：讀值照算，目前波次不動
    （開場只讀錯一張 2 時，Eyes 照舊只算一張不像開場，不會把整場鎖在 2）。"""
    w, _ = wave_step(cur, seen)
    return (cur if hold else w), (None if seen is None else w)


def ally_usable(dev: str) -> bool:
    """這台現在能不能用 ONNX消除法：ONNX 開著（MS_USE_ONNX）、共用模型有 ally 類別、不在 unreliable（全域或這台）。
    只讀說明檔，不載入模型。v1／v2 → False（完全不做）。"""
    from ms.battle import detector as DT
    return DT.enabled() and DT.class_usable(ALLY, dev)


def ally_boxes(a: Any) -> Optional[List[Dict[str, float]]]:
    """這張圖（view.load 的陣列）的 ally 框（信心 >= ALLY_FLOOR，高到低）；偵測不能用（ok=False）回 None。
    門檻明確傳 ALLY_FLOOR，不吃 json 的 per_class（不然 json 的門檻會悄悄變成採用門檻）。測試會換掉這個函式。"""
    from ms.battle import detector as DT
    det = DT.detect(a, {ALLY: ALLY_FLOOR})
    if not getattr(det, "ok", False):
        return None
    return list(det.by_class.get(ALLY) or [])


def _claim(pts: List[Tuple[float, float]], kn: List[Tuple[int, float, float]]) -> Tuple[Optional[Tuple[int, ...]], List[int]]:
    """已知球認領框（elim_candidates 用；座標都是 u）。pts：框中心；kn：[(第幾顆, x, y)]。
    每顆只能認領 ELIM_MATCH_U 內的一個框；兩顆共用同一個框只在兩顆心距 < ELIM_TWIN_U 時可以。
    全部窮舉（每顆 50u 內通常只有 1～2 個框），選「用到的框最多、距離總和最小」的分法（全域最佳，不是先搶先贏）。
    回（每顆認領的框索引；有一顆 50u 內完全沒有框時 None, 50u 內沒有框的那幾顆）。"""
    near = [[i for i, (bx, by) in enumerate(pts) if math.hypot(bx - x, by - y) <= ELIM_MATCH_U] for _, x, y in kn]
    miss = [kn[j][0] for j, c in enumerate(near) if not c]
    if miss:
        return None, miss
    best: Any = None

    def walk(j: int, got: Tuple[int, ...], dsum: float) -> None:
        nonlocal best
        if j == len(kn):
            key = (-len(set(got)), dsum)
            if best is None or key < best[0]:
                best = (key, got)
            return
        _, x, y = kn[j]
        for i in near[j]:
            if any(g == i and math.hypot(kn[m][1] - x, kn[m][2] - y) >= ELIM_TWIN_U for m, g in enumerate(got)):
                continue                             # 這個框已經給了一顆離很遠的已知球：不能共用
            walk(j + 1, got + (i,), dsum + math.hypot(pts[i][0] - x, pts[i][1] - y))
    walk(0, (), 0.0)
    if best is None:                                 # 每顆都有框、但分不開（兩顆離很遠卻只有同一個框可選）
        return None, []
    return best[1], []


def elim_candidates(boxes: List[Dict[str, float]], known: Dict[int, Tuple[float, float]], dev: str, h: int
                    ) -> Tuple[List[Dict[str, float]], str]:
    """ONNX消除法的一張：已知球各認領自己的框、扣掉場外的，回（剩下的框, 說明）。純計算，eval 工具也用這個。
    boxes：detector 的 ally 框（遊戲座標 0～1：x 除以 750、y 除以圖高 h）；known：另外三顆的球心 {第幾顆: (x, y)}（同樣的座標）；
    dev：PROFILES 的裝置名（取 field）；h：這張遊戲圖的高（u）。都在遊戲座標比：x×750、y×h 換成 u（view.y_shift 認得的裝置才做）。
    信心 < ALLY_FLOOR 的框不看。已知球一對一認領（_claim：ELIM_MATCH_U 內最近的一個，兩顆不能搶同一個，疊著的 ELIM_TWIN_U 內例外）；
    有一顆已知球認領不到框 → 回 []（模型和球號對不起來，不用）；認領完剩的框離任何已知球心 < ELIM_SEP_U → 回 []（疊球／重複框）。
    剩下的（含 ALLY_FLOOR～ALLY_MIN 的競爭者）扣掉場外的都回傳，採不採用由呼叫端判斷（剛好一個且 >= ALLY_MIN）。"""
    from ms.core.devices import PROFILES
    fld = (PROFILES.get(dev) or {}).get("field")
    if not fld:
        return [], f"{dev} 沒有量過 field"
    if V.y_shift(h) is None:
        return [], f"圖高 {h} 認不出是哪一台"
    want_h = 750 / PROFILES[dev]["aspect"]
    if abs(h - want_h) > V.SHIFT_TOL:                # 別台的圖（認得出、但不是這台）：field 和 u 換算都會錯
        return [], f"圖高 {h} 不是 {dev} 的（{want_h:.0f}）"
    x0, x1, y0, y1 = fld[0] * 750, fld[1] * 750, fld[2] * h, fld[3] * h
    pad = ELIM_FIELD_PAD_U
    head = f"ally 框 {len(boxes)} 個："
    live = [b for b in boxes if float(b["conf"]) >= ALLY_FLOOR]
    n_low = len(boxes) - len(live)
    pts = [(float(b["x"]) * 750, float(b["y"]) * h) for b in live]
    kn = [(n, float(x) * 750, float(y) * h) for n, (x, y) in sorted(known.items())]
    got, miss = _claim(pts, kn)
    if got is None:
        why = (f"已知第 {'、'.join(str(n) for n in miss)} 顆 {ELIM_MATCH_U:.0f}u 內沒有框" if miss
               else f"已知 {len(kn)} 顆分不到各自的框")
        return [], head + f"{why}（已知球都要對到框才用）、信心太低 {n_low}、剩 0"
    claimed = set(got)
    rest = [i for i in range(len(live)) if i not in claimed]
    for i in rest:
        d, n = min(((math.hypot(pts[i][0] - x, pts[i][1] - y), n) for n, x, y in kn), default=(NEVER, 0))
        if d < ELIM_SEP_U:
            return [], (head + f"已知 {len(kn)} 顆對到 {len(claimed)} 個框，還有一個框離第 {n} 顆只有 {d:.0f}u"
                        f"（< {ELIM_SEP_U:.0f}u，疊球或重複框，分不出）、信心太低 {n_low}、剩 0")
    out, n_out = [], 0
    for i in rest:
        bx, by = pts[i]
        if not (x0 - pad <= bx <= x1 + pad and y0 - pad <= by <= y1 + pad):
            n_out += 1
            continue
        out.append(live[i])
    return out, (head + f"已知 {len(kn)} 顆一對一對到 {len(claimed)} 個框（{ELIM_MATCH_U:.0f}u 內）、"
                 f"場外 {n_out}、信心太低 {n_low}、剩 {len(out)}")
# ---------- 隊伍列 hud（ms/battle/hud.py，2026-12-13）----------
# 輪到誰（Eyes._hud_turn）：hud 有把握輪到第 k 顆時——既有規則（圓牌→果實欄→卡面→橘色條）也說 k：照舊（依據不變，另記 hud_how）；
#   既有規則認不出（四張都沒有浮起、第 k 張是「?」）而且 hud 四張都有把握（hud_sure）：用 k，依據寫 "hud"；
#   既有規則說的是別張（或第 k 張確定在原位、兩張都像浮起）：這一張不認輪到誰（不射），日誌每 HUD_LOG_S 秒最多一行。
#   hud 沒把握／關掉（MS_USE_HUD_ONNX=0）／出錯：完全照舊。hud 不會在沒把握時自己生出一個回合。
# 省掉 OCR（HudGate）：戰鬥中隊伍列沒變、hud 四張都有把握、沒有該出手的卡時，這一張只截圖＋hud，不做全畫面文字辨識。
HUD_AUTO = object()       # see(hud=) 沒給：自己用 hud 看 png（farm_bond 等沒有改的呼叫端也一樣）
HUD_SURE_P = 0.9          # 四張卡 turn 最高機率都 ≥ 這個才算「hud 看得清楚」（2026-12-13 iPhone 8 示範 140 張：真戰鬥畫面 0.94～0.98，
                          # 過場、彈窗、暗掉的畫面 0.36～0.84）。只用在「自己生出回合」「思考中」「省 OCR」，同意／否決用 hud 自己的門檻
HUD_LOG_S = 5.0           # hud 和既有規則不一致的日誌，同一台最多幾秒一行
HUD_SKIP_MAX = 2          # 主要上限：最多連續跳過這麼多張，下一張一定全文辨識（至少每 3 張看一次字；結算、彈窗、CONTINUE 最多晚 2 張，
                          # iPhone 8 從出現到看到最壞約 3.5～4 秒，hud 看到彈窗／暗掉多半沒把握會更早看字）。2026-12-13 21:06 iPhone 8 實測：USB 截圖就要 971 ms，
                          # 舊的「離上一次全文辨識 < 1 秒才跳」永遠不成立（71 張跳過 0 張），改成算張數
FULL_OCR_MAX_S = 4.0      # 保險：離上一次全文辨識（time.monotonic，截圖開始時）滿這麼久一定全文辨識（截圖卡住、裝置很慢時不靠張數）
SKIP_GAP_S = 0.15         # 跳過的那一張之後，下一次截圖至少隔這麼久（iPhone 7／8 的 USB 截圖不要空轉狂拍）
HUD_STATS_N = 200         # 看畫面計時：每這麼多張戰鬥畫面寫一行（另外一場結束時寫一行總結）
_HUD_SEEN: Dict[str, tuple] = {}   # 裝置 → (截圖指紋, HudFrame)：HudGate 看過的這一張，eyes.see 不必再看一次（同一張才用）


def hud_of(png: Any, dev_name: str) -> Any:
    """這張截圖的 HudFrame：HudGate 剛看過同一張（指紋一樣）就用那個，否則現在看。hud 關掉（MS_USE_HUD_ONNX=0）一律 None。"""
    if not png or not HUD._switch_on():
        return None
    key = SSM.png_key(png)
    got = _HUD_SEEN.get(dev_name)
    if key is not None and got and got[0] == key:
        return got[1]
    return HUD.classify(png, dev_name)


def hud_sure(fr: Any, ss_too: bool = True) -> bool:
    """hud 這一張四張卡的 turn 都有把握（最高機率 ≥ HUD_SURE_P）；ss_too：四張的 SS 也都有把握（ss(k) 不是 None）。"""
    if fr is None:
        return False
    try:
        if any(max(s.turn_probs.values()) < HUD_SURE_P for s in fr.slots):
            return False
        return not ss_too or all(fr.ss(k) is not None for k in (1, 2, 3, 4))
    except Exception:
        return False


def hud_thinking(fr: Any) -> Tuple[bool, Optional[int]]:
    """連線：(hud 看得清楚, 第幾格思考中或 None)。四張 turn 都有把握、思考中最多一格才算清楚；不清楚回 (False, None)，呼叫端用 OCR。"""
    if not hud_sure(fr, ss_too=False):
        return False, None
    try:
        ts = fr.thinking_slots()
    except Exception:
        return False, None
    if len(ts) > 1:
        return False, None
    return True, (ts[0] if ts else None)


class HudGate:
    """戰鬥中省掉全畫面文字辨識（OCR，每張 150～400 ms）：單人 loop、連線 farm_coop 各一個（2026-12-13）。
    只在越獄機（cheap_look、截圖走 USB）而且 dev 是真的 Device（look 沒被換掉）、hud 開著時用；主手機、iPad 走 iphone-use 截圖，
    少了 OCR 會截得更密（紅線 4：不新增 iphone-use 連續截圖迴圈、會發燙），照舊每張都 dev.look()。
    呼叫端每張全文辨識看完後 arm(這張是戰鬥畫面而且接下來不急著看字)；armed 時 look() 先只截圖＋hud，下面全部成立才跳過 OCR（回 None）：
      - 連續跳過 < HUD_SKIP_MAX 張（主要上限）、離上一次全文辨識 < FULL_OCR_MAX_S（保險，time.monotonic）；
        hud 有結果、四張 turn 與 SS 都有把握（hud_sure）；
      - 四張卡的 turn 和上一張一模一樣（隊伍列一變就馬上全文辨識：輪到誰、球停、換人都不會晚）；
      - 單人：四張都在原位（idle）；連線：沒有任何一張是 active（只有隊友思考中／原位）。
    跳過的那一張呼叫端什麼都不做（不判畫面、不點、不拉、不動計數器、不 eyes.see），直接看下一張；不跳過就對同一張截圖做 OCR（不重拍）。
    跳過之後下一次截圖至少隔 SKIP_GAP_S 秒（不夠就先睡），不會在 USB 截圖上空轉。
    MS_USE_HUD_ONNX=0：usable() 為 False，每張都是 dev.look()，和以前一樣（只多計時日誌）。"""

    def __init__(self, dev: Any, log: Any, mode: str) -> None:
        self.dev, self.log, self.mode = dev, log, mode      # mode：solo／coop
        self.armed = False
        self.ocr_t = -1e9                                    # 上一次全文辨識的截圖開始時間（self.clock，預設 time.monotonic）
        self.skip_t = -1e9                                   # 上一張跳過的截圖開始時間
        self.nskip = 0                                       # 連續跳過幾張
        self.clock, self.sleep = time.monotonic, time.sleep  # 測試可以換掉
        self.sig: Any = None                                 # 上一張 hud 的四張 turn
        self.frame: Any = HUD_AUTO                           # 這一張的 HudFrame（沒看過＝HUD_AUTO，eyes.see 自己看）
        self.why = ""                                        # 這一張為什麼做了全文辨識
        self._pend: Any = None
        self.skipped = False                                 # 這一張跳過了全文辨識（look 回 None）
        self.stats: List[tuple] = []                         # (ocr／hud, 整張 ms, 截圖 ms, OCR ms, hud ms, 全文辨識原因)
        self.total: List[tuple] = []
        self.polls = 0

    def usable(self) -> bool:
        d = self.dev
        try:
            from ms.core import devices as D
            return (isinstance(d, D.Device) and type(d).look is D.Device.look and bool(getattr(d, "cheap_look", False))
                    and not getattr(d, "guard_app", False) and HUD.enabled())
        except Exception:
            return False

    def arm(self, ok: bool) -> None:
        self.armed = bool(ok)

    def _skip_why(self, fr: Any, sig: Any, m0: float) -> str:
        """回空字串＝可以跳過 OCR；否則回要做全文辨識的原因。m0：這一張截圖開始時的 self.clock()。"""
        if self.nskip >= HUD_SKIP_MAX:
            return f"連續跳過 {HUD_SKIP_MAX} 張"
        if m0 - self.ocr_t >= FULL_OCR_MAX_S:
            return f"滿 {FULL_OCR_MAX_S:.0f} 秒"
        if fr is None:
            return "hud 沒結果"
        if not hud_sure(fr):
            return "hud 沒把握"
        if sig != self.sig:
            return "隊伍列變了"
        if self.mode == "solo" and any(x != "idle" for x in sig):
            return "有卡浮起"
        if self.mode != "solo" and "active" in sig:
            return "有卡輪到（可能是自己）"
        return ""

    def look(self, t_cap: float) -> Optional[List[Dict[str, Any]]]:
        """這一張：回 items（做了全文辨識，和 dev.look() 一樣、last_png 是同一張）或 None（只看了隊伍列，呼叫端直接看下一張）。
        t_cap 只是呼叫端的截圖時間（相容用）；計時一律用 self.clock()（time.monotonic）。"""
        was_skip = self.skipped
        self.frame, self._pend, self.why, self.skipped = HUD_AUTO, None, "", False
        if not (self.armed and self.usable()):
            m0 = self.clock()
            t0 = time.perf_counter()
            items = self.dev.look()
            ms = (time.perf_counter() - t0) * 1000
            self.ocr_t, self.sig, self.why, self.nskip = m0, None, ("不可用" if self.armed else "沒 arm"), 0
            self._pend = ("ocr", ms, getattr(self.dev, "last_snap_s", 0.0) * 1000, getattr(self.dev, "last_ocr_s", 0.0) * 1000, 0.0,
                          self.why)
            return items
        if was_skip:
            wait = SKIP_GAP_S - (self.clock() - self.skip_t)
            if wait > 0:
                self.sleep(wait)                             # 上一張跳過：至少隔 SKIP_GAP_S 再拍
        m0 = self.clock()
        t0 = time.perf_counter()
        png = self.dev.snap()                                # 只截圖、不辨識（更新 last_png）
        t1 = time.perf_counter()
        fr = HUD.classify(png, self.dev.name)
        t2 = time.perf_counter()
        self.frame = fr
        _HUD_SEEN[self.dev.name] = (SSM.png_key(png), fr)
        try:
            sig = tuple(s.turn for s in fr.slots) if fr is not None else None
        except Exception:
            sig = None
        why = self._skip_why(fr, sig, m0)
        self.sig = sig
        snap_ms, hud_ms = (t1 - t0) * 1000, (t2 - t1) * 1000
        if not why:
            self._pend = ("hud", (t2 - t0) * 1000, snap_ms, 0.0, hud_ms, "")
            self.seen("battle")                             # 跳過的一定是戰鬥畫面（上一張全文辨識是戰鬥、隊伍列沒變）
            self.skipped, self.skip_t = True, m0
            self.nskip += 1
            return None
        items = self.dev.read()                              # 同一張截圖做全文辨識（不重拍）
        self.ocr_t, self.why, self.nskip = m0, why, 0
        self._pend = ("ocr", (time.perf_counter() - t0) * 1000, snap_ms, getattr(self.dev, "last_ocr_s", 0.0) * 1000, hud_ms, why)
        return items

    def hud_now(self) -> Any:
        """這一張（dev.last_png）的 HudFrame：look() 看過就用那個，沒看過現在看（hud 關掉、沒有截圖 → None）。"""
        if self.frame is HUD_AUTO:
            png = getattr(self.dev, "last_png", "") or ""
            try:
                self.frame = HUD.classify(png, self.dev.name) if png and os.path.exists(png) else None
            except Exception:
                self.frame = None
        return self.frame

    def seen(self, screen: str) -> None:
        """呼叫端判完畫面呼叫：這一張是戰鬥畫面才算進計時；每 HUD_STATS_N 張寫一行。"""
        p, self._pend = self._pend, None
        if not p or screen != "battle":
            return
        self.stats.append(p)
        self.total.append(p)
        del self.total[:-5000]
        self.polls += 1
        if self.polls % HUD_STATS_N == 0:
            self._write(self.stats, f"最近 {len(self.stats)} 張戰鬥畫面")
            self.stats = []

    def summary(self) -> None:
        """一場結束時寫一行總結（這一場全部的戰鬥畫面）。"""
        if self.total:
            self._write(self.total, f"這一場 {len(self.total)} 張戰鬥畫面")
            self.total, self.stats = [], []

    def _write(self, rows: List[tuple], what: str) -> None:
        import statistics
        med = lambda xs: f"{statistics.median(xs):.0f}" if xs else "－"
        o = [r for r in rows if r[0] == "ocr"]
        h = [r for r in rows if r[0] == "hud"]
        whys: Dict[str, int] = {}
        for r in o:                                          # 全文辨識的原因（下次實測一看就知道是哪個條件擋住跳過）
            k = r[5] if len(r) > 5 and r[5] else "?"
            whys[k] = whys.get(k, 0) + 1
        why_s = "、".join(f"{k} {n}" for k, n in sorted(whys.items(), key=lambda x: -x[1]))
        try:
            self.log(f"[{getattr(self.dev, 'name', '?')}] 看畫面計時（{what}；hud 省 OCR {'開' if self.usable() else '關'}）："
                     f"全文辨識 {len(o)} 張，每張中位 {med([r[1] for r in o])} ms（截圖 {med([r[2] for r in o])}＋OCR {med([r[3] for r in o])} ms）；"
                     f"只看隊伍列 {len(h)} 張，每張中位 {med([r[1] for r in h])} ms（截圖 {med([r[2] for r in h])}＋hud {med([r[4] for r in h])} ms）；"
                     f"跳過 OCR {100.0 * len(h) / len(rows):.0f}%"
                     f"（全文辨識原因：{why_s or '－'}）")
        except Exception:
            pass


class Eyes:
    def __init__(self, dev_name: str, rect: Any) -> None:
        self.dev, self.rect = dev_name, rect
        from ms.core.devices import PROFILES
        # 文字（OCR）讀到的球號換球心要知道這台畫面多高（view.balls；iPhone 7／8 結果和沒給一樣）
        self.game_h = V.game_h(PROFILES[dev_name]["aspect"]) if dev_name in PROFILES else None
        self.turns, self.tracker = TV.TurnReader(dev_name), BT.Tracker(TV.BADGE_Y[dev_name] - TV.PANEL_UP)
        self.slot: Optional[int] = None          # 輪到第幾顆
        self.how = ""                            # 怎麼知道的（圓牌／卡面／橘色條）
        self.n = 0                               # 連續幾張都是同一顆
        self.turn_t = NEVER                      # 從哪一張截圖起是這一顆；還沒看就是 NEVER（沒有位置可以用）
        self.turn_id = 0                         # 輪到的人每變一次（包含變成 None、中斷）就加 1
        # 第幾回合（記球的樣子用）：有人射過（acted），而且連續兩張都是另一顆，才算下一回合。只看錯一張、看不清楚又變回來都不算
        self.round, self.round_slot, self.acted = 0, None, True
        self.next_slot: Optional[int] = None     # 上一張看到、還沒確認的另一顆
        self.seen_t = self.last_t = 0.0          # 最後一張、倒數第二張截圖的時間
        self.done_t = 0.0                        # 上一張看完的時間：截圖卡很久時，開始截圖的時間看不出來
        self.start_t = 0.0                       # 什麼時候按出擊
        self.opening = False                     # 還在開場：沒有人射過，球都在開場位置
        self.waiting = False                     # 接回時等卡面對上，才能當成開場（opening）
        self.all_down = False                    # 四張卡都確定在原位：球停了、敵人行動前後
        self.pos: Dict[int, Any] = {}            # {第幾顆: (x, y, 截圖時間, 來源, 相似度)}
        self.prev: Dict[int, Any] = {}           # 上一次（更早的截圖）看到的位置
        self.err = ""
        self.fresh = False                       # 這一場還沒有人射過（存檔用；射過、中斷過就一直是 False）
        self.old: Any = None                     # 接回時讀回來、還沒核對完的紀錄
        self.odd = 0                             # 連續幾張看起來不是開場
        self.open_why = ""                       # 開場時看到什麼不像開場（日誌用）
        self.matched: set = set()                # old 裡已經對上的卡
        self.misses, self.used_old = 0, False
        self.part: Any = None                    # 上一張用沒被擋住的部分找到的：(第幾顆, x, y, 截圖時間)
        self.solo = False                        # 單人（farm_training 會設）
        self.cut = self.left = False             # 上一次拉弓之後：中斷過／那顆球離開過出手的位置
        self.shot: Any = None                    # 上一次拉弓：(第幾顆, x, y, 時間, turn_id)；不知道球在哪就是 None
        self.carry_d: Dict[int, Any] = {}        # 上一場同一隊確認過的樣子 {第幾顆: (卡面, 樣子)}，卡面對上才用（carry）
        self.carry_miss = 0
        self.carried: set = set()                # 已經沿用上一場樣子的格
        # ONNX消除法（_eliminate）
        self.real_t: Dict[int, float] = {}       # 每一顆最後一次被既有方法（不是消除法）看到的截圖時間
        self.fired_id: Any = None                # 上一次拉弓：(第幾顆, turn_id)；同一回合拉過的那顆不再用消除法
        self.elim: Any = None                    # 上一張消除法剛好剩一個框：(截圖時間, turn_id, 第幾顆, x, y, 信心)
        self.elim_why = ""                       # 最近一次消除法沒用／用了的原因（查問題用）
        self.elim_said: Any = None               # 這一回合（turn_id）已經寫過「不用」的日誌
        self.prober: Any = None                  # 看箭頭找球（aim_probe.Prober；開著的裝置第一次用到才建）
        self.log: Any = None                     # 呼叫端可以給日誌函式（log(str)）；沒給就 print
        self.hud: Any = None                     # 這一張的隊伍列 hud（HudFrame 或 None）
        self.hud_how = ""                        # hud 對輪到誰的意見（同意／自己認出；日誌用）
        self.hud_said_t = -NEVER                 # 上一次寫「hud 和既有規則不一致」的截圖時間

    def start(self, t: float) -> None:
        """自己按了出擊：接下來的第一場戰鬥是開場。"""
        self.interrupt()
        self.opening, self.fresh, self.start_t = True, True, t
        self.odd, self.open_why = 0, ""

    def interrupt(self) -> None:
        """中間有一段沒看到（暫停、離開遊戲、使用者自己出手）：之前看到的全部不能用，也不再是開場。"""
        self._forget()
        self.waiting = False
        self.opening, self.fresh, self.cut = False, False, True
        self.matched = set()
        self.tracker.restart()
        if self.prober and self.solo:            # 連線、刷羈絆一回合只有 30 秒：中斷後不重算，免得拉到換人之後（aim_probe.LATE_S）
            self.prober.interrupted()

    def _forget(self) -> None:
        self.slot, self.how, self.n, self.turn_t, self.all_down = None, "", 0, NEVER, False
        self.turn_id += 1
        self.pos, self.prev, self.part, self.next_slot = {}, {}, None, None
        self.real_t, self.elim = {}, None

    def away(self) -> None:
        """這張不是戰鬥畫面（載入、過場、彈窗…）：位置和輪次重新看。離開久了就不再是開場（下次 see() 看間隔）。"""
        if self.pos or self.slot is not None:
            self._forget()

    def fired(self, n: Optional[int] = None, at: Any = None) -> None:
        """自己拉了：之後都不是開場。n、at：拉的是第幾顆、當時在哪（重拉時看它有沒有離開過）。"""
        self.opening = self.fresh = False
        self.cut = self.left = False
        self.acted = True
        self.shot = (n, at[0], at[1], time.time(), self.turn_id) if n and at else None
        self.fired_id = (n, self.turn_id)

    def own_shot(self) -> None:
        """使用者自己出手：球會動，也看不出從哪裡射出去。換人以前不能因為球停住就當成還沒射。"""
        self.interrupt()
        self.fired()

    def save(self, path: str) -> None:
        """把這一場記住的卡面、球的樣子存起來：遊戲中斷後接回同一場時要用（不存位置、輪到誰）。
        2026-12-01：A28 接回時第 1、4 張圓牌都認不出，第 4 顆的樣子也忘了，接回也不能出手。
        讀回來的還沒核對完（old）時不能用新的蓋掉，只更新 fresh（射過就不能再當開場）。"""
        d = dict(self.old, fresh=self.fresh) if self.old else {
            "t": time.time(), "dev": self.dev, "fresh": self.fresh, "art": self.turns.art, "strip_bad": self.turns.strip_bad,
            "tpl": self.tracker.tpl, "area": self.tracker.area, "twins": self.tracker.twins, "looks": self.tracker.looks,
            "round": self.round, "round_slot": self.round_slot, "acted": self.acted, "labelled": self.tracker.labelled,
            "miss": self.tracker.miss}
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + ".tmp", "wb") as f:
            pickle.dump(d, f)
        os.replace(path + ".tmp", path)

    def load(self, path: str, t: float) -> str:
        """接回中斷的關卡：先忘掉位置和輪次，再讀回上次記住的樣子。回說明文字；沒有或不能用就回 ""。
        讀回來的先放在 old，四張卡面都和現在的畫面對上才啟用（_check_old）：中間可能換過隊伍，
        用舊隊的樣子會把別顆球認成自己（2026-12-01 審查用真圖重現過誤射）。
        上次一發都沒射（fresh）：四張卡面都對上之後才照開場處理，learn() 會再核對四個位置、第 1 關、輪到第 1 顆
        （沒有卡面就先當開場的話，中間換過隊或自己打過都看不出來）。"""
        self.interrupt()
        self.old, self.matched, self.misses = None, set(), 0
        try:
            with open(path, "rb") as f:
                d = pickle.load(f)
            if d["dev"] != self.dev or not 0 <= time.time() - d["t"] < KEEP_S or len(d["art"]) < 4:
                return ""
            dict(d["tpl"]), dict(d["area"]), list(d["twins"]), set(d["strip_bad"])
            if "looks" not in d:                     # 以前的檔案沒有寫樣子怎麼來的
                d["looks"] = {n: [BT._look(x, b, "old") for x, b in zip(ts, d["area"][n])] for n, ts in d["tpl"].items()}
            # 接回後多半還是同一回合：接著算，不能把同一回合當成兩個
            rd, rs, act, lab = int(d.get("round", 0)), d.get("round_slot"), bool(d.get("acted", True)), bool(d.get("labelled"))
            if not all(set(x) >= {"t", "b", "kind", "turns"} for ls in d["looks"].values() for x in ls):
                return ""
        except Exception:                            # 檔案壞了、格式不同都當成沒有
            return ""
        self.old, self.round, self.round_slot, self.acted, self.tracker.labelled = d, rd, rs, act, lab
        if isinstance(d.get("miss"), dict):          # 沒記到樣子的原因：接回後接著累計（只用來查原因）
            self.tracker.miss = {int(n): dict(v) for n, v in d["miss"].items() if isinstance(v, dict)}
        if d["fresh"]:
            self.start(t)
            self.opening, self.waiting = False, True        # 卡面對上（_check_old）才打開
        return (f"讀到上次記住的 {len(d['art'])} 張卡面、{len(d['tpl'])} 顆球，四張卡面都對上才會用"
                + ("；上次一發都沒射，照開場處理" if d["fresh"] else ""))

    def carry(self, path: str) -> str:
        """開新的一場：讀同一個帳號上一場打完時記住的球的樣子（2026-12-06）。回說明文字；沒有或不能用回 ""。
        起因：12/5～6 A01、A28 連打時，輪到的球在最上排、球號被 BOSS／ENEMY 血條整個蓋住，這一場還沒在兩個回合看過它，
        40 秒找不到球就停（一晚 3 次）。同一隊每場都是同樣的角色，球的樣子不會變。
        只帶在兩個回合用球號確認過的（BT._trusted），而且每一格的卡面都要和現在對上才用那一格（_check_carry）：
        第 4 格是幫手，每場不同，卡面對不上就不帶；中間換過隊伍、換過順序也一樣。"""
        self.carry_d, self.carry_miss, self.carried = {}, 0, set()
        try:
            with open(path, "rb") as f:
                d = pickle.load(f)
            if d["dev"] != self.dev or not 0 <= time.time() - d["t"] < KEEP_S:
                return ""
            lab = bool(d.get("labelled"))
            for n, ls in dict(d.get("looks") or {}).items():
                # 上一場自己也是沿用來的：只算上一場自己看到的回合（own），在兩個回合重新確認過才往下傳（不然每天都打就永遠不過期，
                # KEEP_S 失效；只濾掉又會變成隔一場才沿用一次。第四十七、四十八輪審查）
                ls = [dict(x, turns=set(x.get("own") or ())) if x.get("carried") else x for x in ls]
                g = BT._trusted(ls, lab) if all(set(x) >= {"t", "b", "kind", "turns"} for x in ls) else []
                if g and n in d["art"]:
                    self.carry_d[int(n)] = (d["art"][n], [{**{k: v for k, v in x.items() if k != "own"}, "turns": set(x["turns"]), "carried": True} for x in g[:BT.LOOKS]])
        except Exception:                            # 檔案壞了、格式不同都當成沒有
            self.carry_d = {}
            return ""
        return (f"上一場確認過第 {'、'.join(str(n) for n in sorted(self.carry_d))} 顆的樣子，卡面對上的格才沿用"
                if self.carry_d else "")

    def _check_carry(self, a: Any) -> None:
        """上一場的樣子：這一格的卡面和現在對上就合併進來。看了 OLD_TRIES 張還沒對上的格（多半是幫手）就丟掉。"""
        hit = [k for k, (art, _) in self.carry_d.items()
               if max(TV._ncc(self.turns._patch(a, k, up), art) for up in (True, False)) >= TV.ART_MIN]
        if hit:
            tr = self.tracker
            tr.use({**tr.looks, **{k: (tr.looks.get(k, []) + self.carry_d[k][1])[:4 * BT.LOOKS] for k in hit}})
            for k in hit:
                self.carry_d.pop(k)
                self.carried.add(k)
        if len(self.turns.art) == 4:              # 這場四張卡都認得了才開始數：卡片還在進場時不算（第四十七輪審查）
            self.carry_miss += 1
            if self.carry_miss >= OLD_TRIES:
                self.carry_d = {}

    def _check_old(self, a: Any) -> None:
        """讀回來的四張卡面都和現在的畫面對上（可以分好幾張圖），才合併進來用。
        這一場自己已經認得四張卡、看了 OLD_TRIES 張還沒全部對上，就是別隊的，整份丟掉。"""
        d = self.old
        for k in range(1, 5):
            if k not in self.matched and max(TV._ncc(self.turns._patch(a, k, up), d["art"][k]) for up in (True, False)) >= TV.ART_MIN:
                self.matched.add(k)
        if len(self.matched) == 4:
            tr = self.tracker
            tr.use({n: (tr.looks.get(n, []) + d["looks"].get(n, []))[:4 * BT.LOOKS] for n in {*tr.looks, *d["looks"]}}, d["twins"])
            self.turns.art = {**d["art"], **self.turns.art}
            self.turns.strip_bad |= set(d["strip_bad"])
            self.opening, self.waiting = self.opening or (self.waiting and self.fresh), False
            self.old, self.used_old = None, True
        elif len(self.turns.art) == 4:
            self.misses += 1
            if self.misses >= OLD_TRIES:
                self.old = None

    def see(self, png: str, items: List[Dict[str, Any]], t: float, strip_slot: Optional[int] = None, wave: Any = OCR,
            hud: Any = HUD_AUTO) -> Optional[int]:
        """t：開始截圖的時間。strip_slot：橘色條（deck_slot）認到的。回輪到第幾顆。
        wave：這張是第幾關（單人主迴圈傳 wave_read 換算過的讀值，None＝讀不到）；沒給就用這張的 battle_no（連線、刷羈絆）。
        hud：這張的隊伍列 hud（呼叫端看過就傳 HudFrame／None；沒給＝自己看 png）。輪到誰的 hud 規則見 _hud_turn。
        讀圖失敗就不知道輪到誰（回 None，不能只靠橘色條），原因放在 err。"""
        bn = battle_no(items) if wave is OCR else wave
        try:
            fr = hud_of(png, self.dev) if hud is HUD_AUTO else hud
        except Exception:
            fr = None
        self.hud, self.hud_how = fr, ""
        done = time.time()
        gap = max(t - self.seen_t, done - self.done_t) if self.seen_t else 0.0
        self.done_t = done
        if gap > GAP_S:
            self.interrupt()
        if gap > OPEN_GAP_S or (not self.seen_t and max(t, done) - self.start_t > OPEN_WAIT_S):
            self.opening = self.waiting = False      # 中間可能有人射過
        self.last_t, self.seen_t = self.seen_t, t
        slot, how, labels, found, part, self.all_down, self.err = None, "", {}, {}, None, False, ""
        text = {n: (xy[0], xy[1], 1.0) for n, xy in V.balls(items, self.game_h).items()}
        try:
            a = V.load(png, self.rect)
            if self.old:
                try:
                    self._check_old(a)
                except Exception:                    # 核對出錯就當成沒有，不能影響這一張的判斷
                    self.old = None
            if self.carry_d:
                try:
                    self._check_carry(a)
                except Exception:                    # 核對出錯就當成沒有
                    self.carry_d = {}
            st = self.turns.states(a, strip_slot)
            slot, how = self.turns.decide(st, strip_slot)
            slot, how = self._hud_turn(fr, st, slot, how, t)
            self.all_down = all(s[0] == "down" for s in st)
            labels = {n: (float(v[0]), float(v[1]), float(v[2])) for n, v in V.find_labels(a).items()}
            known = {**text, **labels}
            # 單人只有自己會射（fired() 會關掉），所以要看到兩張不像開場（中間沒有清楚看到第 1 關、第 1 顆）才算：2026-12-01 17:01 iPhone 8
            # 卡片還在進場，第一張就認錯，之後永遠不記球的樣子，一發都沒射。多人房別人可能已經射過，一張就算
            odd = slot not in (None, 1) or bn not in (None, 1)
            if odd:
                self.odd += 1
                self.tracker._open = []              # 前後的畫面不能混在一起記
            elif slot == 1 and bn == 1:
                self.odd = 0                         # 清楚看到第 1 關、第 1 顆才重算，認不出的不算
            if odd and self.opening:
                self.open_why = f"第 {self.odd} 張看到輪到第 {slot or '?'} 顆、第 {bn or '?'} 關"
            if self.odd >= (2 if self.solo else 1):
                self.opening = self.fresh = False
        except Exception as e:
            a, slot, how, self.all_down, self.err = None, None, "", False, f"{type(e).__name__}: {e}"
            labels = {}
        if a is not None:
            try:                                     # 球圖出錯只是少一種找球的方法：圓牌和球號照用，不會因此亂認
                # 連線、刷羈絆先不用球圖（還沒驗證）。看不出輪到誰時不記：過關插播的劇情畫面變暗、蓋住一半的球，
                # 球號卻還看得到（2026-12-01 21:01 iPhone 7：把劇情圖記成第 1 顆的樣子，在別的地方像 0.77）
                if slot is not None and slot != self.round_slot:
                    if self.acted and slot == self.next_slot:        # 有人射過、連續兩張都是這一顆：下一回合，這一張開始收
                        self.round, self.round_slot, self.acted, self.tracker._lab = self.round + 1, slot, False, None
                    self.next_slot = slot
                else:
                    self.next_slot = None
                if self.opening and slot == 1 and bn == 1:
                    self.tracker.learn(a, known, self.round if self.round_slot == slot else self.round + 1)
                if self.solo and slot is not None and slot == self.round_slot:
                    self.tracker.learn_labels(a, labels, self.round)
                else:
                    self.tracker._lab = None
                found = self.tracker.see(a, known)
                if self.solo and slot is not None and slot == self.slot and slot not in {**known, **found}:
                    part = self.tracker.faint(a, slot, {**known, **found})
            except Exception as e:
                found, part, self.tracker.why = {}, None, f"球圖比對出錯：{type(e).__name__}: {e}"
        if slot != self.slot:
            self.slot, self.n, self.turn_t = slot, 0, t
            self.turn_id += 1
        self.n, self.how = self.n + 1, how
        before, self.part = self.part, (slot, part[0], part[1], t) if part else None
        if part and before and before[0] == slot and before[3] == self.last_t and max(abs(before[1] - part[0]), abs(before[2] - part[1])) <= STILL:
            self.add(slot, part[0], part[1], t, "部分球圖", part[2])
        for src, got in (("球圖", found), ("文字", {n: v for n, v in text.items() if n not in labels}), ("球號", labels)):
            for n, v in got.items():
                self.add(n, v[0], v[1], t, src, v[2])
        if a is not None:
            try:
                self._eliminate(a, t)
            except Exception as e:                   # 消除法出錯只是少一種方法：照舊找不到就不射
                self.elim, self.elim_why = None, f"ONNX消除法出錯：{type(e).__name__}: {e}"
                for d in (self.pos, self.prev):      # 這一張沒有再確認：之前採用的消除法位置也收回
                    for n in [n for n, p in d.items() if p[3] == ELIM_SRC]:
                        d.pop(n)
        if self.prober:
            self.prober.observe(self)
        try:
            SSM.note(self.dev, t, png, fr, self.turn_id, self.round, self.log)   # SS 連續兩張確認（同一回合＝同一個 turn_id；hold 上限看 round）
        except Exception:
            pass
        return slot

    def _hud_turn(self, fr: Any, st: List[Tuple[str, float, str]], slot: Optional[int], how: str, t: float) -> Tuple[Optional[int], str]:
        """既有規則的結果 (slot, how) 加上 hud（見檔頭 HUD_SURE_P 那一段）。hud 沒有有把握的 active_slot → 原樣回傳。"""
        if fr is None:
            return slot, how
        try:
            k = fr.active_slot()
            p = fr.slot(k).turn_probs["active"] if k else 0.0
        except Exception:
            return slot, how
        if k is None:
            return slot, how
        if slot == k:
            self.hud_how = f"hud 同意（第 {k} 顆 {p:.2f}）"
            return slot, how
        up = [j for j, s in enumerate(st, 1) if s[0] == "up"]
        if slot is None and not up and st[k - 1][0] == "?":
            if not hud_sure(fr, ss_too=False):
                return slot, how                     # 既有規則認不出、hud 也沒把握：照舊不知道
            self.hud_how = f"hud 第 {k} 顆 {p:.2f}（圓牌／果實欄／卡面都認不出）"
            return k, "hud"
        rule = (f"第 {slot} 顆（{how}）" if slot else f"第 {'、'.join(map(str, up))} 顆都像浮起" if up
                else f"第 {k} 顆在原位（{st[k - 1][2] or '?'}）")
        if t - self.hud_said_t >= HUD_LOG_S:
            self.hud_said_t = t
            self._say(f"[{self.dev}] 輪到誰：hud 說第 {k} 顆（{p:.2f}），既有規則說{rule}，不一致，這一張不認輪到誰（不射）")
        return None, ""

    def _say(self, msg: str) -> None:
        try:
            (self.log or print)(msg)
        except Exception:
            pass

    def _real(self, n: int) -> Any:
        """第 n 顆這一回合（turn_t 之後）看得到編號（ELIM_KNOWN_SRC）的最新位置；沒有回 None。
        消除法、球圖、部分球圖都不算。最新一筆是球圖時退回上一筆（prev）：k 還沒拉，另外三顆這一回合不會動。"""
        for p in (self.pos.get(n), self.prev.get(n)):
            if p and p[3] in ELIM_KNOWN_SRC and p[2] >= self.turn_t:
                return p
        return None

    def _eliminate(self, a: Any, t: float) -> None:
        """ONNX消除法（see() 最後呼叫；a＝這張 view.load 的陣列，t＝這張的截圖時間）。全部成立才用：
        1. 有輪到的那顆 k；k 這一回合（turn_t 之後）沒有被任何既有方法看到過（real_t；含上一張呼叫端補的 1P～4P、放大文字）；
           k 這一回合還沒拉過（fired_id；拉過球可能在飛）。
        2. 另外三顆這一回合都有看得到編號的位置（_real：只收 ELIM_KNOWN_SRC＝球號／文字／放大文字／1P～4P／編號樣板，
           球圖、部分球圖不算；連線／刷羈絆的 1P～4P 也是用 add() 記在同一個球號下，
           三顆都有＝場上四顆球都對上了；分不出的共用編號呼叫端不會 add，就不會湊滿三顆）。
        3. 模型有 ally 類別、這台可用（ally_usable）；ONNX 只在 1、2 成立時才跑。
        4. elim_candidates（已知三顆一對一認領框、都要認領到、沒有疊球）剩剛好一個框、信心 >= ALLY_MIN（0.30 以上的別的框也算競爭者）。
        5. 上一張（last_t，同一個 turn_id、同一顆）也剛好剩一個框，兩個框中心每軸差 <= ELIM_STILL_U。
        成立：add(k, 框中心, t − ELIM_T_EPS, ELIM_SRC, 信心)，寫一行日誌。不成立：什麼都不加（呼叫端照舊「找不到就不射」），
        而且之前採用過的消除法位置也收回（這一張推翻了它：每一張都要重新確認，出手延後時才不會用舊結論）。
        記在 t − ELIM_T_EPS：這張之後呼叫端用 1P～4P／放大文字找到 k（時間是 t）一定蓋過它（add 不收比較舊的）；
        呼叫端判斷「這張已經看到第 n 顆」（pos 時間 == t：刷羈絆 my_balls、連線 player_balls、loop 的 n_labels）也不會把它算進去；
        still()（同一顆再拉）要 pos 時間 == seen_t，所以消除法的位置永遠不會拿來重拉。
        不餵給球的樣子：tracker 的 learn／see／faint 只吃這一張的球號和文字（known），不讀 pos。"""
        prev, self.elim = self.elim, None
        k = self.slot
        if k is None or self.turn_t == NEVER:
            return
        if self.real_t.get(k, -1.0) >= self.turn_t:
            return                                   # 既有方法這一回合看到過：不用消除法
        if self.fired_id == (k, self.turn_id):
            return                                   # 這一回合已經拉過這一顆：球可能在飛
        if not self._elim_step(a, t, k, prev):
            # 這一張沒有再確認：之前採用的消除法位置收回（這一張剩 2 個、0 個、框動了、偵測失敗…都一樣），
            # 不然出手延後時（連線 smart 的出手間隔、這一張沒有路線）會用被這一張推翻的位置。只收消除法的，既有方法的不動
            for d in (self.pos, self.prev):
                if d.get(k) and d[k][3] == ELIM_SRC:
                    d.pop(k)

    def _elim_step(self, a: Any, t: float, k: int, prev: Any) -> bool:
        """_eliminate 的 2～5 步（k 這一回合沒被既有方法看到、還沒拉過）。這一張採用（含連續兩張確認）回 True。"""
        known = {}
        for n in range(1, 5):
            p = self._real(n) if n != k else None
            if p:
                known[n] = (p[0], p[1])
        if len(known) < 3:
            self.elim_why = f"第 {k} 顆找不到；另外三顆這一回合只確認了 {len(known)} 顆（只算看得到編號的，球圖不算），不用消除法"
            return False
        if not ally_usable(self.dev):
            self.elim_why = "模型沒有可用的 ally 類別（v1／v2，或這台不可靠），不用消除法"
            return False
        boxes = ally_boxes(a)
        if boxes is None:
            self.elim_why = "ONNX 偵測不能用，不用消除法"
            return False
        h = int(a.shape[0])
        cands, note = elim_candidates(boxes, known, self.dev, h)
        if len(cands) != 1 or float(cands[0]["conf"]) < ALLY_MIN:
            said = any(w in note for w in ("沒有框", "分不到", "疊球"))     # 說明已經寫了不用的原因（已知球對不到框、疊球）
            why = (f"第 {k} 顆：{note}" + (f"，唯一的框信心 {float(cands[0]['conf']):.2f} < {ALLY_MIN}" if len(cands) == 1 else "")
                   + ("，不用消除法" if said else "，不用消除法（要剛好一個高信心框）"))
            self.elim_why = why
            if self.elim_said != self.turn_id:
                self.elim_said = self.turn_id
                self._say(f"[{self.dev}] {why}")
            return False
        b = cands[0]
        x, y, conf = float(b["x"]), float(b["y"]), float(b["conf"])
        self.elim = (t, self.turn_id, k, x, y, conf)
        if not (prev and prev[0] == self.last_t and prev[1] == self.turn_id and prev[2] == k
                and abs(x - prev[3]) * 750 <= ELIM_STILL_U and abs(y - prev[4]) * h <= ELIM_STILL_U):
            self.elim_why = f"第 {k} 顆：{note}，等下一張也在同一處才用"
            return False
        self.add(k, x, y, t - ELIM_T_EPS, ELIM_SRC, conf)
        self.elim_why = f"第 {k} 顆用 ONNX消除法 ({x:.3f}, {y:.3f})"
        # 連線、刷羈絆的 1P～4P／放大文字在 see() 之後才補：同一張之後找到第 k 顆會蓋過它，所以這裡只說「暫用」；
        # 真的拿它出手時，出手那一行會加 loop.ELIM_NOTE（三種模式都是）
        self._say(f"[{self.dev}] 第 {k} 顆既有方法都找不到、另外三顆這一回合都確認過：暫用 ONNX消除法，球心 ({x:.3f}, {y:.3f})"
                  f"（{note}；信心 {conf:.2f}；連續兩張同一處；同一張之後用 1P～4P／放大文字找到第 {k} 顆會蓋過它）")
        return True

    def add(self, n: int, x: float, y: float, t: float, src: str, score: float = 1.0) -> None:
        """記下 t 那張截圖看到的第 n 顆。比已經記得的還舊就不收；同一張截圖只留最後一次。
        x 是比對到的位置，球號和球圖在這裡補上左右偏差（battle_view.LABEL_DX）：之後的 pos 都是球心。"""
        x = V.ball_x(n, x, src)
        rt = getattr(self, "real_t", None)       # 測試裡借用 add 的假 Eyes（tools/test_bond_nav.py 的 _E）沒有這個欄位
        if src != ELIM_SRC and rt is not None:   # 既有方法看到過（比較舊、下面不收的也算：消除法只會更保守）
            rt[n] = max(rt.get(n, t), t)
        old = self.pos.get(n)
        if old and old[2] > t:
            return
        s = self.shot
        if s and n == s[0] and t > s[3] and (abs(x - s[1]) > MOVED or abs(y - s[2]) > MOVED):
            self.left = True
        if old and old[2] < t:
            self.prev[n] = old
        self.pos[n] = (x, y, t, src, round(score, 2))

    def add_text(self, items: List[Dict[str, Any]], t: float) -> int:
        """放大後再辨識到的 1st～4th：只補這張還沒看到的球。回補了幾顆。"""
        new = {n: xy for n, xy in V.balls(items, self.game_h).items() if self.pos.get(n, (0, 0, 0.0))[2] < t}
        for n, xy in new.items():
            self.add(n, xy[0], xy[1], t, "放大文字")
        return len(new)

    def balls(self, since: Optional[float] = None) -> Dict[int, Any]:
        """since（預設這一回合開始）之後的截圖看到的球。"""
        since = self.turn_t if since is None else max(since, self.turn_t)
        return {n: p for n, p in self.pos.items() if p[2] >= since}

    def still(self, since: float) -> Dict[int, Any]:
        """since 之後，最後兩張截圖都看到、而且沒動的球（同一顆要再拉時用：確定球停了，也不是出手前的位置）。"""
        out = {}
        for n, p in self.balls(since).items():
            q = self.prev.get(n)
            if (q and p[2] == self.seen_t and q[2] == self.last_t and q[2] >= max(since, self.turn_t)
                    and abs(p[0] - q[0]) <= STILL and abs(p[1] - q[1]) <= STILL):
                out[n] = p
        return out

    def learn_pending(self) -> bool:
        """單人、還有球的樣子沒確認：這一回合要多看一張才出手。新回合在連續第 2 張才確認，那一張只能當「上一張」，
        第 3 張才比得到兩張、記得到樣子；第 2 張就出手的話，永遠只在有延誤的回合才記得到
        （2026-12-02 A28：第 3 顆只在第 1 回合記到，之後兩場都因為球號被擋、又不能用樣子找而停下）。"""
        return bool(self.solo and len(self.tracker.tpl) < len(BT.OPEN_X))

    def ready(self, fired_t: float, fresh_s: float, again: bool) -> Dict[int, Any]:
        """現在可以用的球：第一次出手用這一回合看到的；同一顆要再拉（again）用上一發 fresh_s 秒之後停住的。"""
        if not again:
            return self.balls()
        got = self.still(fired_t + fresh_s)
        s = self.shot
        if s is None:                            # 出手時不知道球在哪（半自動）：看不出有沒有射出去，球停住也不能當成還沒射
            got.pop(self.slot, None)             # 2026-12-01 21:59 A28：射出去 11 秒後、敵人行動中又請使用者選路線
        if s and self.left and (self.turn_id == s[4] or self.solo and not self.cut
                                or time.time() - s[3] < MOVED_S):
            got.pop(s[0], None)                  # 離開過出手的位置：上一發已經射出去了
        return got
