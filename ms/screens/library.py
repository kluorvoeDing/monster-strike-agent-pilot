"""
追憶書庫掃蕩（領初次過關寶珠）的畫面判斷與導航：統一引擎版。純函式，可以拿真實畫面離線重播。

座標是「遊戲畫面座標」。每台裝置的篩選面板、列表、橫幅位置在 bond_devices.PROFILES[裝置]["library"]
（farm_event 放進 mem["acc"]["lib_layout"]；沒有就停）：主手機沿用 farm_library.py 量過的值，iPhone 7 是 2026-12-02 A28 錄的。
篩選面板先核對「無陷阱」這個字的位置和表上一樣，才相信表上的按鈕位置（版面不一樣就停，不會取錯顏色、點錯按鈕）。
陷阱詳情的「?」只在主手機、iPhone XS 量過（DETAIL_HELP）；其他台遇到有陷阱的關卡就停（篩「無陷阱」時詳情都是「無關卡情報」）。
真實畫面：tools/fixtures/library/*.vision.json（舊主手機截圖用 Mac Vision 重新辨識）、tools/fixtures/library_jb7/（iPhone 7）、
tools/fixtures/library_ipad/（iPad，2026-12-08）。iPad 的 OCR 常讀錯字（OCR_LOOSE）：只在固定畫面、固定位置放寬，其他裝置照舊精確比對。

一場的流程：主選單 →「冒險」→ 冒險分類「追憶書庫」→ 書庫列表 → 打開篩選（每一場都重新確認，遊戲不一定記得）
     → 陷阱／難度「極」／初次過關獎勵「獎勵未領取」都對了才按「決定」→ 點列表上第一個沒被跳過的關卡
     → 橫幅：要有「未領取獎勵」→（要檢查陷阱）詳情 →「?」讀陷阱名稱 → 有隊伍不能應付的就跳過（用關卡名稱記，整輪保留）
     → 點「極」那一列 → 單人 → 幫手 → 出擊 → 戰鬥 → 結算 → 回到選單（算一場）。
安全規則：
  - 絕不點「再挑戰」（base 的 retry_offer：只點底部「主選單」）。
  - 沒有在橫幅上確認過「未領取獎勵」，到了幫手／隊伍頁一律不出擊。
  - 篩選按鈕是開關，已選的再點會取消：先看顏色（橘色＝已選）再決定要不要點。
  - 稀有度、運MAX 沒錄過下拉選單：必須本來就是「全部」，否則停。
  - 點數不到 10、或篩選後沒有關卡：回 no_new（掃蕩結束，不算失敗）。
  - EXTRA CHANCE 一律放棄（event_screens 的規則）。
還沒做：列表往下捲（一頁約 20 關，跳過的關卡超過一頁就停）、極以外的難度、指定關周回。
"""
import re
from typing import Any, Dict, List, Optional, Tuple

from ms.screens import event as E
from ms.screens import training as T
from ms.screens.common import Item, Action, find, has, norm, stop, tap, wait

DEVICES = ("main16pm", "iphone8", "ipad", "iphonexs")   # 每種書庫模式都能跑的裝置。iPhone 8 和 iPhone 7 同尺寸，2026-12-02 先沿用 iPhone 7 的位置（「無陷阱」位置對不上就停）；iPad 2026-12-08；iPhone XS 2026-12-22（A02 篩地雷＋讀陷阱詳情、A28 重打＋換隊 隊伍3→2，都整場過關）
# 只開「無陷阱＋獎勵未領取、不換隊」掃蕩的裝置（notrap_sweep）：新裝置還沒整場實跑其他模式前先放這裡（iPhone XS 12/16～12/22 在這）；現在沒有
NOTRAP_ONLY_DEVICES: Tuple[str, ...] = ()
# iPad 截圖縮得小，OCR 常讀錯字（tools/fixtures/library_ipad）：亮橘的「無陷阱」讀成「無降阱」、選單開著讀成「無海阱」，
# 「決定」讀成「決足」，「選擇遊玩類型」讀成「邋擇遊玩類型」。這些裝置只在該畫面、該位置放寬比對，並多一道「面板變暗就不點」
OCR_LOOSE = ("ipad",)
POINTS_PER_RUN = 10
DIFFICULTIES = ("極",)                    # 只有「極」有真實畫面
TRAP_NAMES = ("重力護罩", "傷害壁", "傳送", "地雷", "板塊", "魔法陣", "風扇", "減速壁", "移轉壁")
NO_TRAP = "無陷阱"
FILTER_NAMES = TRAP_NAMES + (NO_TRAP,)
LAYOUT_KEYS = ("grid_x", "first_dy", "row_dy", "name_y", "detail_dy", "filter_icon", "traps", "no_trap", "rarity", "luck",
               "diff_dd", "reward_dd", "decide", "back")
NO_TRAP_TOL = 0.008                       # 「無陷阱」字的位置和表上差多少以內才算同一種版面
DETAIL_HELP = {"main16pm": (0.86, 0.292),   # 關卡詳情「關卡情報」旁的「?」（主手機量過）
               "iphonexs": (0.86, 0.2915)}  # 2026-12-16 XS 實機量（tools/fixtures/xs_1216/lib_detail → lib_legend）
# 橫幅開著時按左上返回箭頭只會關掉橫幅（位置在 PROFILES 的 back）
DETAIL_COUNTS = ("help_taps", "legend_miss", "legend_ok", "detail_ok")   # 讀陷阱詳情時的次數上限（一關一份）
LEGEND_BAD_MAX = 3                        # 連續幾關的陷阱詳情對不上就停（多半是版面變了，不是真的有陌生陷阱）
# 重打已領過獎勵的關卡：只限使用者同意過的帳號（AGENTS 紅線 3，2026-12-06 A28），所有裝置都一樣
REPLAY_ACCOUNTS = ("1 羈絆主力/A28 (010160767)",)
# 書庫隊伍頁自動換隊有限制帳號的裝置（iPhone 8 維持原本同意的範圍，不列）
TEAM_ACCOUNTS = {"iphonexs": ("1 羈絆主力/A28 (010160767)",)}
LEGEND_FULL = 3                           # 陷阱詳情一頁約 3 個，滿了可能沒列完
FIELD_DX = 0.09                           # 初次過關獎勵欄的取色點＝欄位中心左邊 0.09（欄位左邊留白；-0.07 會取到字，混成 (211,153,97)）
REWARD_OPEN_MAX = 2                       # 同一次篩選最多打開獎勵下拉幾次（2026-12-08 16:36 iPad 開／選交替 6 輪）


def notrap_sweep(tgt: Dict[str, Any]) -> bool:
    """這一場是不是「只篩無陷阱、只打獎勵未領取、不指定隊伍」的掃蕩（tgt＝event.load_stage 讀完、套過 config.json 的設定）。"""
    return list(tgt.get("filter_traps") or []) == [NO_TRAP] and not tgt.get("reward_any") and not str(tgt.get("team") or "").strip()


def devices_for(tgt: Dict[str, Any]) -> Tuple[str, ...]:
    """這一場（照目前設定）可以用的裝置：DEVICES，是無陷阱掃蕩再加 NOTRAP_ONLY_DEVICES。"""
    return DEVICES + NOTRAP_ONLY_DEVICES if notrap_sweep(tgt) else DEVICES


def refusal(dev: str, tgt: Dict[str, Any]) -> str:
    """這台不能跑這一場就回原因；可以回空字串（farm_event 每一場重讀設定後都再問一次，web_console 開始前也問）。帳號的限制看 account_refusal。"""
    if tgt.get("reward_any") and list(tgt.get("filter_traps") or []) != [NO_TRAP]:
        return f"重打已過關只限篩「{NO_TRAP}」，這一場篩的是「{'、'.join(tgt.get('filter_traps') or []) or '無'}」，不跑"
    if dev in devices_for(tgt):
        return ""
    if dev in NOTRAP_ONLY_DEVICES:
        return (f"這台只實跑過「無陷阱＋獎勵未領取、不換隊」的書庫掃蕩，這一場的設定不是（篩選 {'、'.join(tgt.get('filter_traps') or []) or '無'}"
                f"{'、重打模式' if tgt.get('reward_any') else ''}{'、指定' + str(tgt.get('team')) if str(tgt.get('team') or '').strip() else ''}），不跑")
    return f"這台裝置還沒量過書庫的位置，目前只能用 {'、'.join(DEVICES)}"


def account_refusal(dev: str, tgt: Dict[str, Any], key: Optional[str]) -> str:
    """這個帳號不能跑這一場就回原因；可以回空字串。key＝帳號資料夾（完全相同才算）；「device:…」、沒給＝不知道是哪個帳號，當成不行。"""
    if tgt.get("reward_any") and key not in REPLAY_ACCOUNTS:
        return f"重打已過關的書庫關只限 A28（現在是「{key or '不知道哪個帳號'}」），不跑"
    team = str(tgt.get("team") or "").strip()
    if team and dev in TEAM_ACCOUNTS and key not in TEAM_ACCOUNTS[dev]:
        return f"這台的書庫換隊只限 A28（關卡設定要「{team}」，現在是「{key or '不知道哪個帳號'}」），不跑"
    return ""


def validate(tgt: Dict[str, Any]) -> str:
    """設定能不能照跑；不能就回原因（不碰手機）。"""
    if tgt.get("difficulty") not in DIFFICULTIES:
        return f"難度「{tgt.get('difficulty')}」還沒有真實畫面紀錄，目前只支援「{'、'.join(DIFFICULTIES)}」"
    traps, allow = tgt.get("filter_traps"), tgt.get("allow_traps")
    if not isinstance(traps, list) or not all(isinstance(t, str) for t in traps):
        return "篩選陷阱必須是名稱清單"
    bad = [t for t in traps if t not in FILTER_NAMES]
    if bad:
        return f"篩選陷阱「{'、'.join(bad)}」不在遊戲的篩選按鈕裡"
    if NO_TRAP in traps and len(set(traps)) > 1:
        return "「無陷阱」不能和其他陷阱同時選"
    if not isinstance(allow, list) or not all(isinstance(t, str) for t in allow):
        return "隊伍能應付的陷阱必須是名稱清單"
    return ""


# ---------- 畫面分類 ----------
def points(items: List[Item]) -> Optional[int]:
    for i in items:
        m = re.search(r"(\d+)\s*/\s*(\d+)\s*pt", i["text"])
        if m:
            return int(m.group(1))
    return None


def _details(items: List[Item]) -> List[Item]:
    return [i for i in items if norm(i["text"]).rstrip("，,.。：:") == "詳情" and i["x"] > 0.7]


def classify(items: List[Item]) -> str:
    base = E.classify(items)
    txt = "".join(norm(i["text"]) for i in items)
    if base != "danger" and "書庫點數不足" in txt:
        return "lib_no_points"     # 點數用完的說明視窗蓋住列表（2026-12-05 22:49 A28，讀不到點數 6 次才停）；視窗裡有任選鈴按鈕，什麼都不點
    if base not in ("menu_other", "stage_detail", "popup", "unknown"):
        return base
    if "陷阱詳情" in txt and find(items, "OK", y0=0.55, y1=0.92):     # 只有 1 個陷阱時視窗比較矮，OK 在 y≈0.67（3 個時 0.83）
        return "lib_legend"
    if find(items, "關卡詳情", y0=0.15, y1=0.25):
        return "lib_detail"
    if "追憶書庫情報" in txt and find(items, "關閉", y0=0.6, y1=0.9):      # 進書庫時的「追加以下活動冒險了」（2026-12-02 iPhone 7）
        return "lib_info"
    if not any(norm(i["text"]) == "追憶書庫" and 0.15 <= i["y"] <= 0.22 and i["x"] < 0.5 for i in items):
        return base
    # 稀有度＋運MAX 是篩選面板的欄名：iPad 獎勵選單開著時「初次過關獎勵」被蓋住、「決定」讀成「決足」（library_ipad/08_reward_menu）
    if "關卡陷阱" in txt and ("初次過關獎勵" in txt or has(items, "決定") or ("稀有度" in txt and "運MAX" in txt)):
        return "lib_filter"
    if len(_details(items)) >= 2 and "消耗" in txt:
        return "lib_banner"
    return "lib_list"


# ---------- 小工具 ----------
def field_word(i: Item) -> str:
    return re.sub(r"[^\w]", "", norm(i["text"]))


def loose(mem: Dict[str, Any]) -> bool:
    """這台的 OCR 要不要在固定位置放寬比對（OCR_LOOSE）。"""
    return (mem.get("acc") or {}).get("dev") in OCR_LOOSE


def _near(i: Item, xy: Tuple[float, float], dx: float, dy: float) -> bool:
    return abs(i["x"] - xy[0]) <= dx and abs(i["y"] - xy[1]) <= dy


def color_sure(c: Any) -> bool:
    """篩選按鈕的顏色看得準嗎：亮橘（已選）或正常的藍灰（未選，約 (60,95,122)）。選單開著時整面變暗
    （未選 (29,46,60)、已選 (106,50,2)，library_ipad/06、08），暗橘會被 is_orange 判成未選、點了反而取消，所以要先等。"""
    if not c:
        return False
    return (c[0] > 170 and c[2] < 80) or (c[2] > 100 and c[2] > c[0])


def play_type_title(items: List[Item]) -> bool:
    """「選擇遊玩類型」標題（iPad 讀成「邋擇遊玩類型」，library_ipad/14_play_type）＋下面有「單人」。"""
    return any("遊玩類型" in norm(i["text"]) and 0.10 <= i["y"] <= 0.28 and i["x"] < 0.5 for i in items) \
        and find(items, "單人", y0=0.35) is not None


def field_text(items: List[Item], x: float, y: float, dx: float = 0.10, dy: float = 0.012) -> str:
    near = [i for i in items if abs(i["x"] - x) <= dx and abs(i["y"] - y) <= dy]
    # 去掉標點和符號：同一個「全部」有時讀成「全部*」（2026-12-02 15:46 iPhone 7）。★5 之類去掉符號是「5」，照樣不是「全部」
    return re.sub(r"[^\w]", "", norm(min(near, key=lambda i: abs(i["x"] - x))["text"])) if near else ""


def field_orange(rgb: Any, xy: Tuple[float, float]) -> Optional[bool]:
    """下拉欄位是不是橘色（選了「全部」以外的值）。iPad 真圖量過（tools/fixtures/library_ipad、live_1208_r2）：
    「獎勵未領取」亮橘約 (218,106,3)、「全部」藍灰約 (59,95,121)；選單開著時欄位本身不變暗。只有 iPad（OCR_LOOSE）用。"""
    c = rgb(xy[0] - FIELD_DX, xy[1]) if rgb else None
    if not c or not color_sure(c):
        return None
    return c[0] > 170 and c[2] < 80


def _reward_set(items: List[Item], mem: Dict[str, Any], lay: Dict[str, Any], any_r: bool) -> bool:
    """初次過關獎勵欄已經是目標值了嗎（選單關著時）。
    精確比對：欄位讀到「全部」（重打模式）／含「領取」。
    iPad（OCR_LOOSE）放寬，只看表上的欄位位置：2026-12-08 16:36 關著的欄位字讀不出「領取」（那張沒存到；同樣的欄位像素
    Vision 讀過「獎勵末領取」「奖勵末領取」「獎勵赤類取」），開／選交替 6 輪。改用欄位顏色當主要依據（下拉只有「全部」「獎勵未領取」兩個值，
    橘色＝獎勵未領取、藍灰＝全部），再加上「這一次篩選親手在開著的下拉點過目標選項」（rw_picked）或字形像（3～5 字＋「取」）。
    讀到的字是相反的值（目標未領取卻讀到「全部」）一律不算。"""
    w = field_text(items, *lay["reward_dd"])
    if (w == "全部") if any_r else ("領取" in w):
        return True
    if not loose(mem):
        return False
    orange = field_orange(mem["acc"].get("rgb"), lay["reward_dd"])
    if orange is None:
        return False
    if any_r:
        return orange is False and bool(mem.get("rw_picked")) and "取" not in w
    return orange is True and w != "全部" and (bool(mem.get("rw_picked")) or re.fullmatch(r"\w{3,5}取", w) is not None)


def _reset_filter_marks(mem: Dict[str, Any]) -> None:
    """這一次篩選的獎勵下拉紀錄（和 filter_done 同壽命：按了決定、退回主選單／冒險分類就清掉）。"""
    mem.pop("rw_picked", None)
    mem.pop("rw_open_n", None)
    mem.pop("rw_pick_n", None)
    mem.pop("rw_last", None)


def _rw_count(mem: Dict[str, Any], kind: str) -> int:
    """獎勵下拉「打開」（open）／「點選項」（pick）的次數：只在狀態轉換時 +1（上一個下拉動作不是同一種才算）。
    引擎的 2.5 秒防重點在 step 之後：點完「打開」後下一張可能還是關著的舊畫面，step 照樣被呼叫、點擊卻沒送出；
    每次呼叫都 +1 會把正常掃蕩誤停（2026-12-08 審查：iPhone 7 12_diff_set 連 3 張就停）。同一動作連續重複由引擎 tap_guard 擋。
    其他點擊（陷阱、難度）會清掉 rw_last；等待不清。不用時間，測試可重現。"""
    key = "rw_open_n" if kind == "open" else "rw_pick_n"
    if mem.get("rw_last") != kind:
        mem[key] = mem.get(key, 0) + 1
        mem["rw_last"] = kind
    return mem.get(key, 0)


def is_orange(rgb: Any, x: float, y: float) -> Optional[bool]:
    """篩選按鈕是不是已選（橘色）。取色點在按鈕中心左邊 0.07；rgb 是 mem["acc"]["rgb"]（看最後一張截圖）。"""
    c = rgb(x - 0.07, y) if rgb else None
    if not c:
        return None
    return c[0] > 170 and c[2] < 80


def legend_names(items: List[Item]) -> List[str]:
    """陷阱詳情上的陷阱名稱：置中的短字；說明文字比較長或有句號。"""
    out = []
    for i in items:
        t = field_word(i)            # 去掉標點再比：只有 1 個陷阱時 OK 在 y 0.682，XS 讀成「OK.」曾被當成陷阱名稱、整關跳過（2026-12-22）
        if 0.28 <= i["y"] <= 0.80 and abs(i["x"] - 0.5) < 0.08 and 2 <= len(t) <= 8 \
                and "。" not in i["text"] and t.upper() not in ("OK", "陷阱詳情"):
            out.append(t)
    return out


LEGEND_LINE = 0.03        # 同一個陷阱的說明換行，兩行相差 0.019（xs_1222/lib_legend_mine）；不同陷阱相差 0.156
LEGEND_GAP = 0.125        # 標題→名稱 0.054、名稱→說明 0.104、說明→下一個名稱 0.053、說明→OK 0.098：相鄰兩行差超過這個＝中間有沒讀到的


def legend_descs(items: List[Item]) -> int:
    """陷阱詳情有幾段說明：一段可能換成兩行（「地雷」），貼在一起的算同一段。"""
    ys = sorted(i["y"] for i in items if _legend_desc(i))
    return sum(1 for k, y in enumerate(ys) if k == 0 or y - ys[k - 1] > LEGEND_LINE)


def _legend_desc(i: Item) -> bool:
    return 0.28 <= i["y"] <= 0.80 and abs(i["x"] - 0.5) < 0.08 and ("。" in i["text"] or len(i["text"].strip()) > 8)


def legend_whole(items: List[Item], names: List[str]) -> bool:
    """名稱和說明都讀齊了嗎：段數相同，而且標題、每個名稱、每段說明、OK 之間沒有空一大塊。"""
    title, ok = find(items, "陷阱詳情"), find(items, "OK", y0=0.55, y1=0.92)
    if not names or legend_descs(items) != len(names) or not title or not ok:
        return False
    ys = sorted([title["y"], ok["y"]] + [i["y"] for i in items if _legend_desc(i) or (field_word(i) in names and abs(i["x"] - 0.5) < 0.08
                                                                                      and title["y"] < i["y"] < ok["y"])])
    return all(b - a <= LEGEND_GAP for a, b in zip(ys, ys[1:]))


def banner_name(items: List[Item], name_y: Tuple[float, float] = (0.335, 0.375)) -> str:
    """橫幅上的關卡名稱（主手機 y≈0.355、iPhone 7 y≈0.39）；有些關上面多一行「0接關進入EX追加關卡！」，取最下面那個。"""
    c = [i for i in items if name_y[0] <= i["y"] <= name_y[1] and i["x"] < 0.7 and len(i["text"].strip()) >= 2
         and "接關" not in i["text"] and "EX" not in i["text"].upper() and "詳情" not in i["text"]]
    return max(c, key=lambda i: i["y"])["text"].strip() if c else ""


def _lib(mem: Dict[str, Any]) -> Dict[str, Any]:
    """整輪保留的紀錄（放在 mem["acc"]["lib"]，farm_event 每一場都傳同一個）：讀到的陷阱、跳過的關卡。"""
    lib = mem["acc"].setdefault("lib", {})
    lib.setdefault("traps", {})
    lib.setdefault("skipped", [])
    return lib


def _known(name: str, lib: Dict[str, Any]) -> str:
    """關卡名稱每次辨識可能差一兩個字：和已經記過的名稱很像（相似度 ≥ 0.75）就當成同一關，免得重讀陷阱、漏掉跳過紀錄。"""
    import difflib
    replayed = set(lib.get("replayed") or [])
    if name in replayed:
        return name
    # 重打過的關卡只認完全相同的名稱：同系列的關卡名稱只差一個數字，相似度比對會把沒打過的當成打過（2026-12-06 審查）
    for k in list(lib["traps"]) + [n for n in lib["skipped"] if n not in replayed]:
        if k == name or difflib.SequenceMatcher(None, k, name).ratio() >= 0.75:
            return k
    return name


def _count(mem: Dict[str, Any], key: str) -> int:
    mem[key] = mem.get(key, 0) + 1
    return mem[key]


# ---------- 各畫面 ----------
def filter_step(items: List[Item], mem: Dict[str, Any], tgt: Dict[str, Any], lay: Dict[str, Any]) -> Action:
    diff = tgt["difficulty"]
    if _count(mem, "filter_n") > 40:
        return stop("篩選面板：操作了 40 步還沒設定好")
    nt = next((i for i in items if norm(i["text"]) == NO_TRAP), None)
    if not nt and loose(mem):
        # 只在表上的位置（±NO_TRAP_TOL）接受「無＋一個字＋阱」（iPad 亮橘時讀成「無降阱」、選單開著讀成「無海阱」）
        nt = next((i for i in items if re.fullmatch(r"無\w阱", field_word(i)) and _near(i, lay["no_trap"], NO_TRAP_TOL, NO_TRAP_TOL)), None)
    if not nt:
        return wait("篩選面板：等「無陷阱」的字（用來核對版面）") if _count(mem, "nt_miss") < 4 else stop("篩選面板讀不到「無陷阱」，無法核對這台的版面")
    if abs(nt["x"] - lay["no_trap"][0]) > NO_TRAP_TOL or abs(nt["y"] - lay["no_trap"][1]) > NO_TRAP_TOL:
        return stop(f"篩選面板的版面和這台量過的不一樣（「無陷阱」在 {nt['x']:.3f}, {nt['y']:.3f}，表上是 {lay['no_trap']}），不點")
    dd_y, rw_y = lay["diff_dd"][1], lay["reward_dd"][1]
    # 難度選單開著（選項 超究極…極…其他）：用完整的字挑，下面欄位本身也會顯示目前的值，所以只看欄位上方
    if any(norm(i["text"]) in ("超究極", "激究極") for i in items):
        opt = next((i for i in items if norm(i["text"]) == diff and 0.40 <= i["x"] <= 0.56 and 0.20 <= i["y"] <= dd_y - 0.03), None)
        mem.pop("rw_last", None)
        return tap(opt, f"篩選：難度選「{diff}」") if opt else stop(f"篩選：難度選單打開了但找不到「{diff}」")
    any_r = bool(tgt.get("reward_any"))
    reward_word = "全部" if any_r else "獎勵未領取"
    # 獎勵選單開著（欄位上方出現「獎勵未領取」，再上面是「全部」：iPhone 7 欄位 0.664、選項 0.616／0.569）
    # 開著時一律點目標選項把選單關掉（已經是選中的也點：點了只會關單），絕不在開著時按「決定」。
    # 記下「這一次篩選親手點過目標選項」（rw_picked），關上後 iPad 欄位字讀不準時配合欄位顏色放行（_reward_set）
    opt = next((i for i in items if "領取" in norm(i["text"]) and i["x"] > 0.6 and rw_y - 0.08 <= i["y"] <= rw_y - 0.03), None)
    if opt:
        if _rw_count(mem, "pick") > REWARD_OPEN_MAX + 1:
            # 不無限點選項（開單最多 2 次＋面板一打開就是開著的那 1 次）；同一張開著的畫面連續重複不加次數
            return stop(f"篩選：初次過關獎勵選項已經點了 {REWARD_OPEN_MAX + 1} 次，還是沒設定好，不再點、不按決定")
        if any_r:
            allo = next((i for i in items if field_word(i) == "全部" and i["x"] > 0.6 and opt["y"] - 0.07 <= i["y"] <= opt["y"] - 0.025), None)
            if not allo:
                return stop("篩選：獎勵選單打開了但找不到「全部」")
            mem["rw_picked"] = True
            return tap(allo, "篩選：初次過關獎勵選「全部」（可重打已過關）")
        mem["rw_picked"] = True
        return tap(opt, "篩選：初次過關獎勵選「獎勵未領取」")
    fields = [("稀有度", field_text(items, *lay["rarity"])), ("運MAX", field_text(items, *lay["luck"]))]
    wrong = next(((n, g) for n, g in fields if g and g != "全部"), None)
    if wrong:
        return stop(f"篩選面板的{wrong[0]}欄是「{wrong[1]}」，不是「全部」（沒有錄過怎麼改）")
    if any(not g for _, g in fields):
        return wait("篩選面板：等稀有度／運MAX 欄位") if _count(mem, "field_miss") < 4 else stop("篩選面板的稀有度／運MAX 欄連續讀不到")
    mem.pop("field_miss", None)
    rgb = mem["acc"].get("rgb")
    want = set(tgt["filter_traps"])
    btn = buttons(lay)
    state = {n: is_orange(rgb, x, y) for n, (x, y) in btn.items()}
    if any(v is None for v in state.values()):
        return stop("篩選面板：讀不到按鈕顏色，無法確認哪些已選")
    if loose(mem):
        unsure = [n for n, (x, y) in btn.items() if not color_sure(rgb(x - 0.07, y))]
        if unsure:
            # 選單打開／關閉的動畫中面板是暗的：暗橘會被當成未選（點了變成取消），先等
            if _count(mem, "dim_n") < 6:
                return wait(f"篩選面板變暗（選單開著？）：{'、'.join(unsure)} 的顏色看不準，等")
            return stop(f"篩選面板一直是暗的：{'、'.join(unsure)} 的顏色看不準，不點")
        mem.pop("dim_n", None)
    for n, on in state.items():
        if on != (n in want):
            mem.pop("rw_last", None)
            return tap(btn[n], f"篩選：{'選' if n in want else '取消'}「{n}」")
    if not any(norm(i["text"]) == diff and 0.40 <= i["x"] <= 0.56 and abs(i["y"] - dd_y) <= 0.015 for i in items):
        mem.pop("rw_last", None)
        return tap(lay["diff_dd"], "篩選：打開難度選單")
    if not _reward_set(items, mem, lay, any_r):
        if _rw_count(mem, "open") > REWARD_OPEN_MAX:
            rw_now = field_text(items, *lay["reward_dd"])
            return stop(f"篩選：初次過關獎勵選單已經打開 {REWARD_OPEN_MAX} 次，關上後欄位還是確認不了「{reward_word}」"
                        f"（讀到「{rw_now or '（沒有字）'}」），不再開、不按決定")
        return tap(lay["reward_dd"], "篩選：打開初次過關獎勵選單")
    dec = next((i for i in items if (norm(i["text"]) == "決定" or (loose(mem) and re.fullmatch(r"決\w", field_word(i))))
                and abs(i["x"] - lay["decide"][0]) <= 0.05 and abs(i["y"] - lay["decide"][1]) <= 0.02), None)
    if not dec:
        return wait("篩選面板：等「決定」") if _count(mem, "decide_miss") < 4 else stop("篩選面板：表上的位置讀不到「決定」，不點")
    mem["filter_done"] = True
    _reset_filter_marks(mem)
    return tap(dec, f"篩選確認（陷阱 {'、'.join(sorted(want)) or '不限'}、難度 {diff}、獎勵{reward_word}）：決定")


def banner_step(items: List[Item], mem: Dict[str, Any], tgt: Dict[str, Any], lay: Dict[str, Any]) -> Action:
    lib, diff = _lib(mem), tgt["difficulty"]
    if _count(mem, "banner_n") > 40:
        return stop("關卡橫幅：操作了 40 步還沒出擊")
    if not mem.get("filter_done"):
        # 這一場還沒確認過篩選（上一場留下的橫幅）：先關掉，回列表重新確認篩選
        return tap(lay["back"], "橫幅開著但這一場還沒確認篩選：關閉橫幅")
    row = next((i for i in items if norm(i["text"]) == diff and 0.38 <= i["y"] <= 0.52 and i["x"] < 0.25), None)
    if not row:
        # 「極」字旁邊有閃光動畫，有時整個字讀不到（2026-12-02 15:11 iPhone 7，.debug_captures/bond/iphone7/1202-151135_stop.png）：多看幾張
        if _count(mem, "row_miss") < 6:
            return wait(f"橫幅：等「{diff}」那一列（字可能被閃光蓋住）")
        return stop(f"橫幅上找不到「{diff}」那一列")
    mem.pop("row_miss", None)
    if mem.get("await_detail"):
        # 剛點了「詳情」，詳情視窗打開的動畫中，底下的橫幅還讀得到：不能再點（2026-12-02 15:23 iPhone 7 又點了一次，
        # 點到詳情頁裡的怪物頭像，跳出「可以攻略此關卡的怪物」）。等到詳情頁出現（detail_step 會清掉）。要在讀關卡名稱之前：那一張的名稱會讀成「關卡情報」
        if _count(mem, "await_detail_n") < 6:
            return wait("剛點了詳情：等詳情頁打開")
        return stop("點了詳情之後一直沒看到詳情頁")
    unclaimed = "未領取" in "".join(norm(i["text"]) for i in items if 0.29 <= i["y"] <= 0.34 and i["x"] < 0.4)
    # 沒打過的關卡沒有「未領取獎勵」，而是每一列上面有「NEW」（2026-12-02 iPhone 7）：沒打過＝初次過關獎勵一定還沒領。
    # 只認「這一列」正上方的 NEW，而且這一場的篩選已經確認過「獎勵未領取」（filter_done，上面已經擋過）
    # 「NEW.」也算（2026-12-02 23:54 OCR 多讀一個點）
    # iPad（OCR_LOOSE）會把 NEW 左邊的小圖示多讀成開頭的「C」（「CNEW」，tools/fixtures/library_ipad/20_banner_new_stop）：
    # 實證只看過「C」，只放寬這一個字母（其他字母照樣不算）；只在這一列正上方同一格，位置範圍不變
    new_pat = r"C?NEW" if loose(mem) else r"NEW"
    new = any(re.fullmatch(new_pat, field_word(i).upper()) and i["x"] < 0.25 and 0.02 <= row["y"] - i["y"] <= 0.045 for i in items)
    if not unclaimed and not new and not tgt.get("reward_any"):
        return stop("關卡橫幅沒有「未領取獎勵」，這一列也沒有「NEW」（可能已領過或篩選不對），不出擊")
    name = banner_name(items, lay["name_y"])
    if not name:
        return wait("橫幅：等關卡名稱") if _count(mem, "name_miss") < 4 else stop("橫幅上讀不到關卡名稱")
    name = _known(name, lib)
    mem["cur"] = name
    if name in lib["skipped"]:
        return tap(lay["back"], f"「{name}」已跳過：關閉橫幅")
    if tgt["check_traps"]:
        if name not in lib["traps"]:
            mem["await_detail"] = True
            for k in ("await_detail_n", *DETAIL_COUNTS):      # 每一關重新算：不然同一場跳過 3、4 關就誤停
                mem.pop(k, None)
            return tap((0.841, row["y"] + lay["detail_dy"]), f"「{name}」{diff}的詳情：讀陷阱")
        bad = [t for t in lib["traps"][name] if t not in set(tgt["allow_traps"])]
        if bad:
            lib["skipped"].append(name)
            return tap(lay["back"], f"跳過「{name}」：有隊伍不能應付的陷阱 {'、'.join(bad)}（關閉橫幅）")
    mem["lib_ok"] = True
    mem["stage"] = name
    if tgt.get("reward_any"):
        return tap((0.35, row["y"]), f"書庫：{name}（{'未領取獎勵' if unclaimed or new else '已過關，重打'}）點「{diff}」")
    return tap((0.35, row["y"]), f"書庫：{name}（未領取獎勵）點「{diff}」")


def list_step(items: List[Item], mem: Dict[str, Any], tgt: Dict[str, Any], lay: Dict[str, Any]) -> Action:
    lib, diff = _lib(mem), tgt["difficulty"]
    pts = points(items)
    if pts is None:
        return wait("書庫列表：等點數") if _count(mem, "pts_miss") < 6 else stop("書庫列表讀不到點數")
    mem.pop("pts_miss", None)
    lib["points"] = pts
    if pts < POINTS_PER_RUN:
        return {"kind": "no_new", "why": f"書庫點數只剩 {pts}，掃蕩結束"}
    if not mem.get("filter_done"):
        if _count(mem, "open_filter") > 4:
            return stop("書庫列表：點了 4 次篩選都沒打開")
        return tap(lay["filter_icon"], f"書庫列表（{pts}pt）：打開篩選")
    if any("消耗" in i["text"] for i in items if 0.38 <= i["y"] <= 0.70):
        # 橫幅開著但「詳情」少讀了（被當成列表）：這時第一個圖示的位置是橫幅的「上級」列，不能點
        return wait("書庫列表：畫面上有橫幅的字，等下一張") if _count(mem, "banner_ghost") < 6 else stop("書庫列表：一直讀到橫幅的字，分不清是列表還是橫幅")
    mem.pop("banner_ghost", None)
    head = next((i for i in items if norm(i["text"]) == diff and i["x"] < 0.15 and 0.38 <= i["y"] <= 0.52), None)
    # 停穩的判斷只看「難度標頭的位置＋最高（關卡格）的個數」：同一張靜止列表的文字每次辨識都會跳
    # （真實畫面 30／31／39：「最高必12／最高參12／最高」），整串文字比對會永遠不穩
    key = (round(head["y"], 2) if head else None, sum(1 for i in items if "最高" in i["text"] and 0.45 <= i["y"] <= 0.88))
    prev, mem["lib_list_key"] = mem.get("lib_list_key"), key
    if key != prev:
        mem["stable_n"] = 0
        if _count(mem, "list_unstable") > 15:
            return stop("書庫列表：一直等不到畫面停穩")
        return wait("書庫列表：等畫面停穩")
    mem.pop("list_unstable", None)
    if not head:
        # 真的列表才有搜尋框那一列；蓋著認不得的視窗時不能下「都領完了」的結論
        # （2026-11-29 21:50 主手機：1 個陷阱的陷阱詳情沒被認出來，被當成列表、誤判掃蕩結束）
        if not any("搜尋" in i["text"] or norm(i["text"]) == "關閉" for i in items if 0.33 <= i["y"] <= 0.42):
            return wait("書庫列表：看不到搜尋列（可能蓋著視窗），等") if _count(mem, "no_search") < 8 else stop("書庫列表：一直看不到搜尋列，不確定是什麼畫面")
        if _count(mem, "stable_n") < 5:
            return wait(f"書庫列表：等「{diff}」的標頭")
        return {"kind": "no_new", "why": f"篩選後沒有「{diff}」的關卡（都領完了），掃蕩結束"}
    idx = len(lib["skipped"])
    total = header_count(items, head)
    shown = total if total is not None else sum(1 for i in items if "最高" in i["text"] and head["y"] < i["y"] < 0.88)
    lib["left"] = shown
    iy = head["y"] + lay["first_dy"] + (idx // 5) * lay["row_dy"]
    if (idx and idx >= shown) or iy > 0.86:
        return {"kind": "no_new", "why": f"畫面上的關卡都打過或因陷阱跳過了（{idx} 關），掃蕩結束"}
    if _count(mem, "icon_taps") > 15:
        return stop("書庫列表：點了 15 次關卡圖示還沒出擊")
    return tap((lay["grid_x"][idx % 5], iy), f"書庫列表：點第 {idx + 1} 個關卡" + (f"（已跳過 {idx} 關）" if idx else ""))


def legend_step(items: List[Item], mem: Dict[str, Any]) -> Action:
    lib, cur = _lib(mem), mem.get("cur") or ""
    ok = find(items, "OK", y0=0.55, y1=0.92)
    if cur and cur not in lib["traps"]:
        names, descs = legend_names(items), legend_descs(items)
        if not legend_whole(items, names):
            if _count(mem, "legend_miss") < 3:
                return wait("陷阱詳情：等文字")
            if not names:
                return stop(f"陷阱詳情讀到 {len(names)} 個名稱、{descs} 行說明，對不上（可能有名稱沒讀到）")
            # 有名稱但說明行數不同（例「擊種反擊模式」有兩行彩色說明，xs_1216/lib_legend）：當作有未知陷阱，這一關跳過、不出擊
            names = names + ["（陷阱詳情對不上，可能有沒讀到的）"]
            lib["legend_bad"] = lib.get("legend_bad", 0) + 1
            if lib["legend_bad"] >= LEGEND_BAD_MAX:
                return stop(f"連續 {LEGEND_BAD_MAX} 關的陷阱詳情都對不上（這關讀到 {len(names) - 1} 個名稱、{descs} 段說明），可能是版面變了，停下來")
        else:
            lib["legend_bad"] = 0
            if len(names) >= LEGEND_FULL:
                names = names + ["（陷阱詳情可能沒列完）"]     # 第 4 個可能在畫面外：當作有未知陷阱
        lib["traps"][cur] = names
    if _count(mem, "legend_ok") > 4:
        return stop("陷阱詳情：按了 OK 還關不掉")
    return tap(ok, "陷阱詳情：" + (f"「{cur}」有 {'、'.join(lib['traps'].get(cur, []))}，" if cur in lib["traps"] else "") + "OK（關掉）")


def info_text(items: List[Item]) -> str:
    """關卡詳情「關卡情報」標題和「大家的過關怪物」之間的文字（例：「井上源三郎弱點傷害30倍」）。有陷阱的關卡這裡只有陷阱圖示、沒有字。"""
    head = [i for i in items if norm(i["text"]) == "關卡情報"]
    foot = next((i for i in items if "過關怪物" in norm(i["text"])), None)
    if len(head) < 2 or not foot:
        return ""
    top = max(head, key=lambda i: i["y"])           # 第二個「關卡情報」是區塊標題（第一個是分頁按鈕）
    return "".join(i["text"].strip() for i in items if top["y"] + 0.015 < i["y"] < foot["y"] - 0.015 and len(norm(i["text"])) >= 4)


def detail_step(items: List[Item], mem: Dict[str, Any]) -> Action:
    help_xy = DETAIL_HELP.get(mem["acc"].get("dev") or "")
    mem.pop("await_detail", None)
    lib, cur = _lib(mem), mem.get("cur") or ""
    tgt = mem["acc"].get("target") or {}
    if cur and cur not in lib["traps"]:
        info = info_text(items)
        if "無關卡情報" in "".join(norm(i["text"]) for i in items):
            lib["traps"][cur] = []
        elif info and list(tgt.get("filter_traps") or []) == [NO_TRAP] and mem.get("filter_done"):
            # 2026-12-05 iPhone 8「成功之源、努力與一時間暇」：列表篩選只開「無陷阱」，關卡情報是一行字（弱點傷害 30 倍）不是陷阱圖示 → 當成沒有陷阱
            lib["traps"][cur] = []
            ok = find(items, "OK", y0=0.75, y1=0.92)
            if ok and _count(mem, "detail_ok") <= 4:
                return tap(ok, f"關卡詳情：關卡情報只有文字「{info}」、篩選是無陷阱 → 當成沒有陷阱，OK（關掉）")
        else:
            if not help_xy:
                return stop("關卡詳情有陷阱，但這台沒量過「?」的位置，不讀（篩選應該是「無陷阱」）")
            if (mem["acc"].get("dev") or "") in NOTRAP_ONLY_DEVICES:
                return stop("關卡詳情有陷阱，但這台的「?」還沒實跑過，不點（只開無陷阱掃蕩）")
            if _count(mem, "help_taps") > 3:
                return stop("關卡詳情：點了 3 次「?」都沒打開陷阱詳情")
            return tap(help_xy, "關卡詳情：關卡情報的「?」（讀陷阱名稱）")
    ok = find(items, "OK", y0=0.75, y1=0.92)
    if not ok or _count(mem, "detail_ok") > 4:
        return stop("關卡詳情：找不到 OK 或按了還關不掉")
    return tap(ok, "關卡詳情：OK（關掉）")


def layout(mem: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """這台裝置的書庫位置（bond_devices.PROFILES[裝置]["library"]）；缺任何一項就回 None（呼叫的地方會停）。"""
    lay = mem["acc"].get("lib_layout")
    if not isinstance(lay, dict) or any(k not in lay for k in LAYOUT_KEYS) or any(n not in lay["traps"] for n in TRAP_NAMES):
        return None
    return lay


def buttons(lay: Dict[str, Any]) -> Dict[str, Tuple[float, float]]:
    return dict(lay["traps"], **{NO_TRAP: lay["no_trap"]})


def header_count(items: List[Item], head: Item) -> Optional[int]:
    """難度標頭右邊的數字＝這個難度篩選後有幾關（2026-12-02 iPhone 7 的圖示多半是 ★5，數「最高」會少算）。"""
    c = [i for i in items if i["x"] > 0.8 and abs(i["y"] - head["y"]) <= 0.015 and re.fullmatch(r"\d{1,3}", norm(i["text"]))]
    return int(norm(c[0]["text"])) if len(c) == 1 else None


# ---------- 主流程 ----------
LIB_SCREENS = ("lib_list", "lib_filter", "lib_banner", "lib_detail", "lib_legend", "lib_info", "lib_no_points")


def step(screen: str, items: List[Item], mem: Dict[str, Any]) -> Action:
    tgt = mem["acc"]["target"]
    bad = validate(tgt)
    if bad:
        return stop(f"書庫設定不合格，不操作手機：{bad}")
    bad = "" if mem.get("cleared") or mem.get("defeated") else account_refusal(mem["acc"].get("dev") or "", tgt, mem["acc"].get("key"))
    if bad and screen != "danger":
        return stop(bad)
    if screen == "danger":
        return E.step(screen, items, mem)
    if mem.get("defeated") and not mem.get("cleared") and screen in LIB_SCREENS:
        return {"kind": "lost", "why": "打輸了，已撤退回選單（沒吃奇蹟罐、沒接關）"}
    if mem.get("cleared") and screen in LIB_SCREENS:
        return {"kind": "done", "why": "書庫掃蕩：打完回到選單"}
    if screen in ("home", "quest_grid") and not mem.get("cleared") and not mem.get("defeated"):
        mem.pop("filter_done", None)       # 退回主選單／冒險分類再進書庫：遊戲不一定記得篩選，重新確認（2026-12-02 審查）
        mem.pop("lib_ok", None)
        _reset_filter_marks(mem)
    if screen == "quest_grid" and not mem.get("cleared") and not mem.get("defeated"):
        lab = next((i for i in items if norm(i["text"]) == "追憶書庫" and 0.30 <= i["y"] <= 0.90), None)
        if not lab:
            return wait("冒險分類：等「追憶書庫」") if _count(mem, "grid_nolabel") < 4 else stop("冒險分類找不到「追憶書庫」")
        key = (round(lab["x"], 2), round(lab["y"], 2), len(items))
        prev, mem["grid_key"] = mem.get("grid_key"), key
        if key != prev:
            return wait("冒險分類：等畫面停穩")
        return tap((lab["x"], lab["y"] - 0.036), "冒險分類：追憶書庫（點圖示）")
    if screen in ("lib_list", "lib_filter", "lib_banner"):
        lay = layout(mem)
        if not lay:
            return stop("這台裝置沒有量過書庫的位置（bond_devices.PROFILES 的 library），不操作")
        if screen == "lib_list":
            return list_step(items, mem, tgt, lay)
        if screen == "lib_filter":
            return filter_step(items, mem, tgt, lay)
        return banner_step(items, mem, tgt, lay)
    if screen == "menu_other" and loose(mem) and mem.get("lib_ok") and not mem.get("cleared") and play_type_title(items):
        screen = "play_type"     # 剛在橫幅點了「極」：iPad 把「選擇遊玩類型」讀錯，照遊玩類型畫面處理（點「單人」）
    if screen == "lib_no_points":
        return {"kind": "no_new", "why": "書庫點數不足（點數用完了）：掃蕩結束，什麼都不點"}
    if screen == "lib_info":
        if _count(mem, "info_close") > 3:
            return stop("書庫情報：按了「關閉」還在")
        return tap(find(items, "關閉", y0=0.6, y1=0.9), "書庫情報（追加的關卡）：關閉")
    if screen == "lib_legend":
        return legend_step(items, mem)
    if screen == "lib_detail":
        return detail_step(items, mem)
    if screen in ("helper", "team") and not mem.get("cleared") and not mem.get("defeated"):
        if not mem.get("lib_ok"):
            return stop("到了幫手／隊伍頁，但這一場沒有在橫幅上確認過關卡（未領取獎勵／重打模式），不出擊")
        if T.bonus_subtitle(items):
            return stop(f"進到的關卡像是獎勵關卡（{T.bonus_subtitle(items)['text']}），不打，停止", fatal=True)
        if screen == "helper":
            return T.helper_step(items, mem)
        b = next((i for i in items if re.sub(r"[^\w]", "", norm(i["text"])) == "出擊"
                  and 0.35 <= i["x"] <= 0.65 and 0.55 <= i["y"] <= 0.90), None)
        if not b:
            return wait("選擇隊伍：等「出擊」")
        bad = E.team_check(items, mem, tgt, (mem["acc"].get("lib_layout") or {}).get("team_swipe")) or E.items_step(items, mem, tgt, b["y"])
        if bad:
            return bad
        mem["sortie"] = True
        if (mem["acc"].get("target") or {}).get("reward_any") and mem.get("stage"):
            # 重打模式：列表不會因為過關而少一格，出擊的這一關記進跳過清單，下一場點下一個圖示（一輪裡每關只打一次）。
            # 在出擊才記：點了「極」之後下一張可能還是橫幅，那時記了會被當成「已跳過」關掉
            lib = _lib(mem)
            if mem["stage"] not in lib["skipped"]:
                lib["skipped"].append(mem["stage"])
                lib.setdefault("replayed", []).append(mem["stage"])
        return tap(b, "選擇隊伍：出擊")
    # 主選單、單人、戰鬥、結算、打輸撤退、再挑戰防護、追加關卡放棄、各種彈窗：和活動冒險相同
    return E.step(screen, items, mem)
