"""
活動冒險（單人周回指定關卡）的畫面判斷與導航。純函式，可以拿真實畫面離線重播。

座標一律是「遊戲畫面座標」（bond_devices.Device 換算過），iPhone 8／7、主手機、iPad 共用；
點的位置都從畫面上的文字算出來，不寫死某台裝置的像素。
真實畫面：tools/fixtures/event/（2026-11-29 iPhone 8 小帳 A01 錄，只錄到出擊前，沒有出擊）。

流程：主選單 →「冒險」→ 冒險分類「活動冒險」→ 活動冒險清單（找目標橫幅，必要時上下捲）→ 點橫幅展開
     → 難度列「究極」→ 選擇遊玩類型「單人」→ 選擇幫手（大家的過關怪物第一位＝適合度 1）
     → 選擇隊伍（確認標題是目標關卡）「出擊」→ 戰鬥 → 結算 → 回到選單（算一場）。
隊伍用遊戲裡上次使用的隊伍（腳本不換隊伍、不點道具列）。
戰鬥、結算沿用訓練冒險（training_screens／farm_training.play_stage）。

不點：清單 y > 0.86（期間限定禮包、商店分頁）、橫幅右邊的「詳情」、隊伍頁的道具與骰子／硬幣鈕。
限制冒險（★5 以下限定）彈窗：只點「取消」、絕不點「設定」，然後停止這一場（limited_step）。
EXTRA CHANCE（追加關卡）：一律按「放棄」（只刷指定的關卡）；疊著連線中先等 3 張、之後讀得到「放棄」照點；找不到「放棄」等幾張就停（give_up_button）。
"""
import re
from typing import Any, Dict, List, Optional

from ms.screens import common as S
from ms.screens import fruit as FR
from ms.battle import tactics as TC
from ms.battle import skills as SK
from ms.battle import ss_mode as SSMODE
from ms.core.safety import is_continue_or_purchase
from ms.core import team_snap as TS
from ms.screens import training as T
from ms.screens.common import Item, Action, find, has, norm, ok_button, stop, tap, wait

# 關卡設定在 stages/<代號>.json（engine: "unified"；2026-11-29 起不再寫在程式裡，指揮艙「＋新增關卡」會建這種檔）：
#   quest_name、difficulty、nav{list_kw 清單橫幅上找的字（任一個）, title_kw 幫手／隊伍頁標題列的字}、
#   aim（ally 最近隊友／slot 指定格／lucifer 路西法優先／route 自動選路線；規則見 tactics.py）、aim_slot、lucifer_slots、shot_ms、ss
# 「魔王」只有兩個字，展開後還會被讀成「一：」，所以清單上找怪物名「巴迪岡迪」；幫手／隊伍頁的標題只寫「-魔王-」。
import collections.abc
import json
import os
import time

from ms import ROOT as HERE

STAGES_DIR = os.path.join(HERE, "stages")
AIM_MODES = TC.AIMS
ROUTE_FOCUS = ("enemy", "balance", "ally")
BALL_KINDS = ("pierce", "bounce", "")       # 貫通／反射／還不知道
SOURCES = ("event", "library_sweep", "temple")       # nav.source：活動冒險清單／追憶書庫掃蕩（library_screens）／英雄神殿（本檔 temple_step）


def _config() -> Dict[str, Any]:
    try:
        with open(os.path.join(os.path.dirname(STAGES_DIR), "config.json"), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def film_of(v: Any) -> Any:
    """錄影設定：true＝每一發都錄；[3]＝只錄第 3 顆；其他（包括 "true"、空的清單）都當成不錄。"""
    if v is True:
        return True
    if isinstance(v, list) and v and all(type(x) is int and 1 <= x <= 4 for x in v):
        return sorted(set(v))
    return False


def load_stage(sid: str) -> Optional[Dict[str, Any]]:
    try:
        with open(os.path.join(STAGES_DIR, f"{sid}.json"), encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return None
    nav = d.get("nav") or {}
    source = nav.get("source") or "event"
    if d.get("engine") != "unified" or source not in SOURCES:
        return None
    if source == "event" and (not nav.get("list_kw") or not nav.get("title_kw")):
        return None
    if source == "temple" and (not nav.get("temple") or not nav.get("room")):
        return None
    aim, aim_note = TC.normalize_aim(d.get("aim"))          # 輪流角度已移除；不合法的改成最近隊友並說明，不會默默改掉
    out = dict(id=sid, name=d.get("quest_name") or sid, list_kw=tuple(nav.get("list_kw") or ()), title_kw=nav.get("title_kw") or "",
               difficulty=d.get("difficulty") or "究極", source=source, scenario=d.get("scenario") or "farm",
               aim=aim, aim_note=aim_note, aim_slot=int(d.get("aim_slot") or 3),
               lucifer_slots=[int(x) for x in d.get("lucifer_slots") or [] if str(x) in "1234"],
               shot_ms=int(d.get("shot_ms") or 440), ss=SSMODE.to_field(SSMODE.from_config(d)), film=film_of(d.get("film")), team=str(d.get("team") or "").strip(), notes=str(d.get("notes") or ""))
    rt = d.get("route") if isinstance(d.get("route"), dict) else {}
    kinds = rt.get("kinds") if isinstance(rt.get("kinds"), list) else []
    out["route"] = {"focus": rt.get("focus") if rt.get("focus") in ROUTE_FOCUS else "balance",
                    "kinds": [(k if k in BALL_KINDS else "") for k in (kinds + [""] * 4)[:4]]}      # 第 1～4 顆各自的球型（跟隊伍有關，換隊伍要重設）
    if "skills" in rt:
        # 第 1～4 顆（球號順序＝出手順序；四人房＝1P～4P）各自的能力，單人和連線共用（ms/battle/skills.py；舊代碼 mine 換成 ms、認不得的丟掉）。
        # 只在關卡檔有寫時才帶（同 smart_rules）：沒寫的關卡 dict 和以前一樣，tactics.ball_kind 當成沒有能力。
        out["route"]["skills"] = SK.normalize_slots(rt.get("skills"))
    bt = d.get("ball_types") if isinstance(d.get("ball_types"), dict) else {}
    out["ball_types"] = {str(code): {"kinds": [(k if k in BALL_KINDS else "") for k in (list(v.get("kinds") or []) + [""] * 4)[:4]],
                                     "skills": SK.normalize_slots(v.get("skills"))}
                         for code, v in bt.items() if isinstance(v, dict)}      # 帳號代號 → 看影片確認過的球型和能力（撞兩個隊友用）
    if isinstance(d.get("smart_rules"), dict):
        # 智慧戰術的關卡優先序（smart.stage_priority 讀；單人 loop、連線 farm_coop 都拿這份 dict 呼叫 plan_smart）。
        # 只在關卡檔有寫時才帶，沒寫的關卡 dict 和以前一樣。guide 刻意不帶：帶了會讓 roa／maou／kemono 從 auto 變成攻略推導的優先序（行為改變）。
        out["smart_rules"] = dict(d["smart_rules"])
    it = d.get("items") if isinstance(d.get("items"), dict) else {}
    out["items"] = {"chest": it.get("chest") is not False, "hp10": it.get("hp10") is True}   # 寶箱+2 預設開（和舊腳本一樣）、HP−10% 預設關
    out["stamina_cans"] = _config().get("allow_stamina_cans") is not False                    # 指揮艙的「體力罐」開關（全部關卡共用）
    if d.get("stamina_cans") is False:
        out["stamina_cans"] = False           # 這一關自己寫不吃體力罐（只能關，不能蓋過指揮艙的關）
    if source == "temple":
        # nav.temple 神殿名（清單上的字、幫手／隊伍頁標題）、nav.room 房間名（清單上的列、標題下一行）：is_target_page 兩個都會核對
        out.update(temple=str(nav["temple"]), room=str(nav["room"]), list_kw=(str(nav["temple"]),), title_kw=str(nav["temple"]), difficulty=str(nav["room"]))
    if source == "library_sweep":
        # 書庫的陷阱設定沿用指揮艙「追憶書庫」卡片寫進 config.json 的三個鍵（每一場重讀，改了下一場生效）；
        # 關卡檔 nav 有寫 filter_traps／allow_traps／check_traps 的鍵就用關卡檔的（逐鍵看「有沒有寫」，check_traps: false 也算），
        # 沒寫的鍵照舊讀 config.json。型別不在這裡改，library.validate 會擋不合格的。
        cfg = _config()
        out.update(filter_traps=nav["filter_traps"] if "filter_traps" in nav else cfg.get("library_filter_traps", ["無陷阱"]),
                   allow_traps=nav["allow_traps"] if "allow_traps" in nav else cfg.get("library_allow_traps", []),
                   check_traps=(nav["check_traps"] if "check_traps" in nav else cfg.get("library_check_traps")) is not False,
                   # nav.reward = "any"：初次過關獎勵篩「全部」、可以重打已過關的關卡（2026-12-06 使用者同意，收反射資料用）；
                   # 一輪裡每關只打一次（打過的記進跳過清單，下一場點下一個）。沒寫＝只打獎勵未領取的
                   reward_any=nav.get("reward") == "any")
    return out


class _Stages(collections.abc.Mapping):
    """像字典一樣用（STAGES["roa"]、for sid in STAGES），每次都重讀檔案：指揮艙改了設定、新增了關卡，下一場就生效。"""

    def _ids(self) -> List[str]:
        try:
            names = sorted(f[:-5] for f in os.listdir(STAGES_DIR) if f.endswith(".json"))
        except OSError:
            return []
        return [n for n in names if load_stage(n)]

    def __getitem__(self, sid: str) -> Dict[str, Any]:
        d = load_stage(sid)
        if d is None:
            raise KeyError(sid)
        return d

    def __iter__(self):
        return iter(self._ids())

    def __len__(self) -> int:
        return len(self._ids())


STAGES = _Stages()

LIST_Y0, LIST_Y1 = 0.27, 0.86       # 清單可以點的範圍：上面是分頁列，下面是「期間限定禮包」與底部分頁
BACK_XY = (0.08, 0.183)             # 左上返回箭頭（標題列，各頁同一個位置；字在 y 0.18 列）
SCROLL_DOWN_MAX = 4                 # 找不到目標：先往下捲幾次
SCROLL_UP_MAX = 8                   # 再往上捲幾次，還是沒有就停
_FIX = str.maketrans({"綀": "練", "覊": "羈"})


def fix(t: str) -> str:
    """OCR 常見錯字正規化（2026-11-29：「羅亞的劍術訓綀」）。"""
    return norm(t).translate(_FIX)


# 難度名中間的點（2026-12-16 XS「咒眼」：清單「超究極•兵」、幫手頁「超究極 •兵」、隊伍頁「超究極．兵」，同一個難度三種寫法）。
# 只用在難度比對（difficulty_rows、is_target_page；畫面字和關卡設定兩邊都過一次），不放進 fix()：
# fix() 也拿來比 list_kw／title_kw，關卡名像「風神與雷神 · 超究極」不能被改掉
_DIFF_DOTS = re.compile(r"[.．•・·‧･∙⋅](?=.)")   # 只拿掉後面還有字的點：OCR 截斷的「超究極•」不能變成「超究極」


def diff_key(t: str) -> str:
    """難度比對用：fix() 再拿掉中間的點（空白 norm 已經拿掉）。沒有點的難度（究極、超究極、極…）結果和 fix() 一樣。"""
    return _DIFF_DOTS.sub("", fix(t))


def swipe(x1: float, y1: float, x2: float, y2: float, why: str, ms: int = 500) -> Action:
    return {"kind": "swipe", "from": (x1, y1), "to": (x2, y2), "ms": ms, "why": why}


# ---------- 畫面分類 ----------
_KEEP_BASE = ("danger", "defeat", "retry_offer", "box_full", "empty_team", "friend_req", "badge_full", "app_error", "resume_quest", "display_mode", "ios_home", "play_type", "helper", "team",
              "bonus_intro", "quest_grid", "battle", "clear", "result", "stamina", "rank_up", "conn_error", "loading")


EXTRA_WAIT_MAX = 8        # EXTRA CHANCE 視窗：還沒讀到「放棄」，最多等幾張就停
EXTRA_BUSY_WAIT = 3       # 疊著「連線中」但讀得到「放棄」：先等幾張，之後照點（連線中會一直在，實機 15 秒不消失）
EXTRA_TAP_MAX = 3         # 「放棄」按了還在：最多幾張（loop 2.5 秒內同點不重點，所以算的是看到幾張，不一定真的點了幾下）


def _bare(t: str) -> str:
    return re.sub(r"[^\w]", "", norm(t))


_GIVE_UP_2ND = "棄葉莱"     # 「放棄」第 2 字 OCR 實際讀出過的樣子（棄／葉／莱）
GIVE_UP_SYM_TOL = 0.03      # 「挑戰」與右鈕左右對稱：x_挑戰 + x_右 ≈ 1（真實 0.9973／0.9973／0.996／0.9982）


def give_up_button(items: List[Item]) -> Optional[Item]:
    """EXTRA CHANCE 視窗右邊的「放棄」鈕。寧可停、不可點錯（點到左邊「挑戰」＝打追加關，紅線 3）：
    左邊要有完整的「挑戰」（x < 0.5），右邊（x > 0.55）同一列（差 < 0.02）的文字框符合其一才算：
      1. 「放棄」或「放＋1 個字」（2026-12-08 11:01 iPhone 7 讀成「放莱」）；
      2. 剛好 2 個字、不是「挑戰」、第 2 字是棄／葉／莱，而且和那個「挑戰」左右對稱
         （|x_挑戰 + x_右 − 1| < GIVE_UP_SYM_TOL）（2026-12-08 13:17 iPhone 7 讀成「从葉」，第 1 字逐字列不完）。
         同一列右邊符合 2 的字（不管對不對稱）超過一個就回 None（寧可停）。
    真實畫面：tools/fixtures/extra_chance_1208、tools/fixtures/library/46_extra_chance。
    對稱只當佐證、不拿來推位置：回傳的一定是 OCR 讀到的那個文字框，點擊座標取自它。"""
    ch = [i for i in items if _bare(i["text"]) == "挑戰" and i["x"] < 0.5]
    for i in items:
        t = _bare(i["text"])
        if i["x"] > 0.55 and (t == "放棄" or re.fullmatch(r"放.", t)) and t != "挑戰" \
                and any(abs(i["y"] - c["y"]) < 0.02 for c in ch):
            return i
    cand = [i for i in items if i["x"] > 0.55 and any(abs(i["y"] - c["y"]) < 0.02 for c in ch)
            and len(_bare(i["text"])) == 2 and _bare(i["text"]) != "挑戰" and _bare(i["text"])[1] in _GIVE_UP_2ND]
    if len(cand) != 1:
        return None
    i = cand[0]
    if any(abs(i["y"] - c["y"]) < 0.02 and abs(c["x"] + i["x"] - 1.0) < GIVE_UP_SYM_TOL for c in ch):
        return i
    return None


# ---------- 限制冒險彈窗（★5 以下限定的關卡）----------
# 真實畫面：tools/fixtures/event_xmas_1209/22_beast_open（2026-12-09 iPhone 8 點「迅叮噹！疾馳雪原的聖夜獸」橫幅）：
#   「限制冒險」(0.496, 0.470)／「遊玩前請先設定女5以下好友幫手角色！」／「可以從隊伍編組或好友幫手角色頁面設定！」
#   〔設定 (0.277, 0.672)〕〔取消 (0.719, 0.672)〕；按取消後回到清單（23_beast_cancel）。
# 「設定」會改遊戲裡的好友幫手（紅線 6：改遊戲設定先問），絕不點；只點 OCR 讀到的「取消」，然後停止這一場。
# 「★」會被讀成「女／太／大／*」，所以只認「以下限定」「好友幫手」，不認星號。
LIMITED_CANCEL_MAX = 2     # 「取消」按了視窗還在：最多送幾次，之後只停不點
LIMITED_WAIT_MAX = 3       # 還沒讀到「取消」：最多等幾張就停（不推位置、不盲點）
LIMITED_WHY = "限制冒險（★5 以下限定）：需要使用者先在遊戲裡設定★5 以下好友幫手角色與隊伍，腳本不按「設定」"


def is_limited_quest(items: List[Item]) -> bool:
    """「限制冒險〔設定〕〔取消〕」視窗：標題「限制冒險」在畫面中間，而且內文有「好友幫手」或「以下限定」。
    清單橫幅上的「限制-女5以下限定」沒有「限制冒險」，不算。"""
    title = any("限制冒險" in norm(i["text"]) and 0.30 <= i["y"] <= 0.65 and 0.25 <= i["x"] <= 0.75 for i in items)
    txt = "".join(norm(i["text"]) for i in items)
    return title and ("好友幫手" in txt or "以下限定" in txt)


def limited_cancel(items: List[Item]) -> Optional[Item]:
    """限制冒險視窗右邊的「取消」：文字（去掉標點）剛好是「取消」、在右半邊、和視窗按鈕同一帶。讀不到回 None（不用「設定」推位置）。"""
    return next((i for i in items if _bare(i["text"]) == "取消" and i["x"] > 0.5 and 0.55 <= i["y"] <= 0.85), None)


def limited_step(screen: str, items: List[Item], mem: Dict[str, Any]) -> Optional[Action]:
    """限制冒險視窗：只點「取消」，之後不管看到什麼（回清單、載入）都停止這一場。不相干的畫面回 None。
    危險畫面回 None，交給原本的危險處理（fatal）。單人（step）與連線（coop.step，加入者也一樣）都先呼叫這裡。"""
    if screen == "danger":
        return None
    if screen != "limited_quest":
        return stop(f"{LIMITED_WHY}；已按「取消」，停止") if mem.get("limited_cancel") else None
    b = limited_cancel(items)
    if not b:
        w = mem["limited_wait"] = mem.get("limited_wait", 0) + 1
        if w > LIMITED_WAIT_MAX:
            return stop(f"{LIMITED_WHY}；讀不到「取消」，不點、停止")
        return wait("限制冒險視窗：還沒讀到「取消」，再看一張（絕不點「設定」）")
    n = mem["limited_taps"] = mem.get("limited_taps", 0) + 1
    if n > LIMITED_CANCEL_MAX:
        return stop(f"{LIMITED_WHY}；按了「取消」視窗還在，停止")
    mem["limited_cancel"] = True
    return dict(tap(b, "限制冒險（★5 以下限定）：按「取消」（不按「設定」，不改好友幫手）"), keep="limited_quest")


def classify(items: List[Item]) -> str:
    base = T.classify(items)
    # 這些視窗疊在 EXTRA CHANCE 上時照自己的規則處理，不能被當成 EXTRA CHANCE 去點右邊的鈕：
    # conn_error〔重試〕〔放棄〕只點重試（右邊是連線錯誤的「放棄」）；box_full／empty_team 只停、ios_home 只等；
    # location_prompt 是 iOS 系統窗（一定在最上層），右半邊 y≈0.64 是「允許一次」
    if base in ("danger", "conn_error", "box_full", "empty_team", "ios_home", "location_prompt"):
        return base
    if is_limited_quest(items):
        return "limited_quest"      # 比 popup／info_popup／清單都先判斷：這個視窗的左鈕是「設定」，絕不能被當一般彈窗點
    txt = "".join(norm(i["text"]) for i in items)
    # 追加關卡的視窗蓋在結算上：底下的「獲得經驗值」等字會讓它被當成結算去點 OK／點畫面，所以要比結算先判斷
    if "EXTRACHANCE" in txt.upper() or ("追加關卡" in txt and (has(items, "放棄") or give_up_button(items))):
        return "extra_chance"
    if base in _KEEP_BASE or base == "blank":
        return base
    if find(items, "關卡詳情", y0=0.15, y1=0.25) or ("陷阱詳情" in txt and find(items, "OK", y0=0.80, y1=0.92)):
        return "stage_detail"       # 點到橫幅或隊伍頁的「詳情」：只按 OK 關掉（腳本本身不會去點詳情）
    if "體力已回復" in txt and ok_button(items):
        return "info_popup"         # 用完體力罐的「體力已回復。〔OK〕」蓋在關卡清單上（2026-11-29 主手機：被當成清單，連點 3 次「究極」沒反應就停了）
    if any(norm(i["text"]) == "活動冒險" and 0.15 <= i["y"] <= 0.22 and i["x"] < 0.5 for i in items):
        return "event_list"         # 標題列的「活動冒險」；冒險分類頁格子上的同名字在 y≈0.56，不算
    return base


# ---------- 活動冒險清單 ----------
def _list_key(items: List[Item], tgt: Dict[str, Any]) -> Dict[str, Any]:
    """清單停穩的判斷用的資料。文字只看左半邊：右上角的標語（徽章5倍／運氣＋99／持有時間UP）會輪播（2026-11-29）。
    左上角的標籤也會輪播（適合度／NEW，2026-11-30 iPad 靜止的清單 16 張都算沒停穩、停掉），所以不要求每個字都一樣；
    點擊位置靠的是目標橫幅和難度列，這兩種要完全對得上（anchors）。"""
    texts = [(norm(i["text"]), i["y"]) for i in items if LIST_Y0 <= i["y"] <= LIST_Y1 and i["x"] < 0.55]
    return {"texts": texts, "hits": sorted(i["y"] for i in target_hits(items, tgt)),
            "rows": sorted(i["y"] for i in difficulty_rows(items, tgt))}


def _same_list(a: Any, b: Any) -> bool:
    """兩張畫面停穩了：目標橫幅與難度列的數量、位置都一樣（差不到 0.01），而且 6 成以上的字在同樣的位置。"""
    if not a or not b or not a["texts"] or not b["texts"]:
        return False
    for k in ("hits", "rows"):
        if len(a[k]) != len(b[k]) or any(abs(x - y) >= 0.01 for x, y in zip(a[k], b[k])):
            return False
    left = list(b["texts"])
    n = 0
    for t, y in a["texts"]:
        hit = next((c for c in left if c[0] == t and abs(c[1] - y) < 0.01), None)
        if hit:
            left.remove(hit)
            n += 1
    return n >= 0.6 * max(len(a["texts"]), len(b["texts"]))


def name_hit(text: str, tgt: Dict[str, Any]) -> bool:
    """清單上的字是不是目標關卡：包含關鍵字；或整段字和 4 個字以上的關鍵字一樣長、只差 1 個字
    （主手機把「巴迪岡迪」讀成「巴迪岡迎」；iPad 的字重疊測試讀成「E迪岡迪」，兩個關鍵字都對不上）。
    只比整段：「○○的魔術訓練」不會被當成「劍術訓練」。隊伍頁還會再核對關卡名稱和難度。"""
    t = fix(text)
    return any(k in t or (len(k) >= 4 and len(t) == len(k) and sum(x != y for x, y in zip(t, k)) <= 1) for k in tgt["list_kw"])


def target_hits(items: List[Item], tgt: Dict[str, Any]) -> List[Item]:
    return [i for i in items if LIST_Y0 <= i["y"] <= LIST_Y1 and i["x"] < 0.70 and name_hit(i["text"], tgt)]


def difficulty_rows(items: List[Item], tgt: Dict[str, Any]) -> List[Item]:
    """展開後的難度列：左邊是難度名，正下方有「消耗」。
    iPad 解析度會把難度名的左邊框讀成字（「介究極」「爪究極」）：沒有完全相同的列時，前面多 1 個字也算，
    但「超／激／轟／爆究極」是別的難度。"""
    diff = diff_key(tgt["difficulty"])
    cand = [i for i in items if i["x"] < 0.35 and LIST_Y0 <= i["y"] <= LIST_Y1
            and any("消耗" in norm(c["text"]) and 0.015 <= c["y"] - i["y"] <= 0.05 and c["x"] < 0.35 for c in items)]
    exact = [i for i in cand if diff_key(i["text"]) == diff]
    if exact or len(diff) < 2:
        return exact
    return [i for i in cand if len(diff_key(i["text"])) == len(diff) + 1 and diff_key(i["text"]).endswith(diff) and diff_key(i["text"])[0] not in "超激轟爆"]


def open_row(items: List[Item], mem: Dict[str, Any], tgt: Dict[str, Any]) -> Optional[Item]:
    """展開中的橫幅是目標關卡時，回它的難度列。難度列正上方 0.18 以內要有目標的字；
    怪物名整個讀壞時，如果橫幅是腳本剛點開的，標題剛好就是 title_kw（「魔王」）也算。"""
    names = target_hits(items, tgt)
    if mem.get("banner_open"):
        names = names + [i for i in items if i["x"] < 0.55 and i["y"] >= LIST_Y0 and fix(i["text"]) == tgt["title_kw"]]
    return next((r for r in difficulty_rows(items, tgt) if any(0 < r["y"] - h["y"] <= 0.18 for h in names)), None)


OPEN_LOOKS = 3             # 點過橫幅還沒看到難度列：多看幾張才再點
WRONG_OPEN_LOOKS = 3       # 展開的橫幅認不出是目標：多看幾張才返回（返回要重新進清單，比再看一張慢得多）


def list_step(items: List[Item], mem: Dict[str, Any], tgt: Dict[str, Any]) -> Action:
    key = _list_key(items, tgt)
    prev, mem["list_key"] = mem.get("list_key"), key
    if not _same_list(key, prev):
        n = mem["list_unstable"] = mem.get("list_unstable", 0) + 1
        if n > 15:
            return stop("活動冒險清單：一直等不到畫面停穩")
        return wait("活動冒險清單：等畫面停穩（捲動、展開動畫）")
    mem.pop("list_unstable", None)
    hits = target_hits(items, tgt)
    rows = difficulty_rows(items, tgt)
    r = open_row(items, mem, tgt)
    if r:
        mem.pop("wrong_looks", None)
        n = mem["diff_taps"] = mem.get("diff_taps", 0) + 1
        if n > 3:
            return stop(f"活動冒險：點了 {n - 1} 次「{tgt['difficulty']}」都沒進到選擇遊玩類型")
        return tap((0.40, r["y"]), f"活動冒險：{tgt['name']}（{tgt['difficulty']}）")
    if rows:
        k = mem["wrong_looks"] = mem.get("wrong_looks", 0) + 1
        if k < WRONG_OPEN_LOOKS:
            return wait("活動冒險：展開的橫幅認不出是目標關卡，再看一張")
        # 展開的是別的橫幅（上次停在別關）：按返回回到冒險分類，重新進來時清單是收合的（錄畫面 14→15→16）
        for x in ("wrong_looks", "banner_open", "open_looks", "list_key"):
            mem.pop(x, None)
        n = mem["wrong_open"] = mem.get("wrong_open", 0) + 1
        if n > 2:
            return stop("活動冒險：展開的一直不是目標關卡")
        title = next((i for i in items if norm(i["text"]) == "活動冒險" and 0.15 <= i["y"] <= 0.22), None)
        xy = (BACK_XY[0], title["y"]) if title else BACK_XY      # 返回鍵和標題字同一列（換裝置時 y 會不同）
        near = "／".join(i["text"] for i in sorted(items, key=lambda i: i["y"]) if any(0 < q["y"] - i["y"] <= 0.18 for q in rows) and i["x"] < 0.45)
        return dict(tap(xy, f"活動冒險：展開的不是目標關卡，返回重新進（讀到 {near[:40] or '沒有字'}）"), keep="wrong_open")
    if hits:
        # 剛點過橫幅：展開途中上面的字沒動、難度列還沒出現，也會像停穩了；馬上再點會把它收起來，先多看幾張
        if mem.get("banner_open") and mem.get("open_looks", 0) < OPEN_LOOKS:
            mem["open_looks"] = mem.get("open_looks", 0) + 1
            return wait("活動冒險清單：剛點過橫幅，等展開")
        mem.pop("open_looks", None)
        h = min(hits, key=lambda i: i["y"])
        n = mem["banner_taps"] = mem.get("banner_taps", 0) + 1
        if n > 3:
            return stop(f"活動冒險：點了 {n - 1} 次橫幅都沒展開")
        mem.pop("list_key", None)
        mem["banner_open"] = True
        return tap((0.40, h["y"]), f"活動冒險：展開「{tgt['name']}」的橫幅")
    # 畫面上沒有目標：先往下捲，再往上捲（清單會記住上次捲到哪裡）
    down, up = mem.get("scroll_down", 0), mem.get("scroll_up", 0)
    mem.pop("list_key", None)
    if down < SCROLL_DOWN_MAX:
        mem["scroll_down"] = down + 1
        return swipe(0.5, 0.75, 0.5, 0.45, f"活動冒險：畫面上沒有「{tgt['name']}」，往下捲找（第 {down + 1} 次）")
    if up < SCROLL_UP_MAX:
        mem["scroll_up"] = up + 1
        return swipe(0.5, 0.40, 0.5, 0.75, f"活動冒險：畫面上沒有「{tgt['name']}」，往上捲找（第 {up + 1} 次）")
    return stop(f"活動冒險清單上找不到「{tgt['name']}」（可能活動結束或持有時間到了）")


# ---------- 幫手／隊伍頁：確認是目標關卡 ----------
def stage_title(items: List[Item]) -> Optional[Item]:
    """幫手／隊伍頁標題列的「-關卡名-」。各裝置長寬比不同、同一頁的 y 也不同
    （iPhone 8 幫手 0.306／隊伍 0.322；主手機 0.284／0.353），所以範圍放寬，難度用相對位置找。"""
    return next((i for i in items if 0.27 <= i["y"] <= 0.37 and 0.25 <= i["x"] <= 0.75
                 and norm(i["text"]).startswith(("-", "－", "—", "一"))), None)


def is_target_page(items: List[Item], tgt: Dict[str, Any]) -> bool:
    t = stage_title(items)
    if not t or tgt["title_kw"] not in fix(t["text"]):
        return False
    # 難度在標題正下方一行（實測差 0.023～0.032）。前面的屬性圖示會被讀成一個字（2026-11-30 iPad「c 究極」）：
    # 只去掉開頭最多 2 個非中文字，「超究極」「激究極」仍然不算「究極」
    return any(re.sub(r"^[^\u4e00-\u9fff]{1,2}", "", diff_key(i["text"])) == diff_key(tgt["difficulty"]) and 0.012 <= i["y"] - t["y"] <= 0.045
               and abs(i["x"] - t["x"]) < 0.15 for i in items)


# ---------- 隊伍頁：出擊道具（寶箱+2＝2100 徽章、HP−10%＝4200 徽章）----------
ITEMS = (("chest", "寶箱+2", "2100"), ("hp10", "敵人 HP−10%", "4200"))


def item_selected(pixel: Any, t: Item) -> Optional[bool]:
    """道具有沒有選上：選上的卡片有一圈橘框。從價格文字 t 往左 0.085、往上 0.03 就是卡片左邊框
    （主手機真實畫面 reizetsu/05_deploy＝沒選、06_item4200_tapped＝選了 4200：邊框約 (160,75,25)，沒選是灰的）。
    遊戲會記住上一場選了什麼，所以每一場都要看，不能盲點（點已選的會取消）。讀不到顏色回 None。"""
    n = 0
    for k in range(-100, -69, 2):
        c = pixel(t["x"] + k / 1000, t["y"] - 0.03)
        if not c:
            return None
        if c[0] > 130 and c[0] > 1.8 * c[2] and c[0] - c[1] > 50:
            n += 1
    return n >= 2


# ---------- 出擊道具要花徽章：開之前先看「持有數」夠不夠 ----------
# 道具價格是徽章（卡片上的藍色徽章圖示和「持有數」前面的一樣；主手機有折扣 2100／4200，小帳 3000／6000）。
# 開著出擊就扣（2026-12-11 iPhone 8 實測：6216 → 打一場 → 3366），而且每出擊一場遊戲就把道具重設成關。
# 「持有數：」標籤在道具列上方（iPhone 8／7 出擊 y−0.174、主手機 y−0.141、iPad y−0.17），數字在同一列右邊。
WALLET_DY = (0.12, 0.22)          # 持有數標籤在「出擊」上方多遠（遊戲座標 y）；道具價格那一列是 0.02～0.13，不會混到


def item_wallet(items: List[Item], sortie_y: float) -> Optional[int]:
    """道具列上方的徽章持有數。標籤要剛好一個、數字要是同一列右邊唯一一個「只有數字（可帶千分位逗號）」的字；
    有其他字（讀錯、多讀圖示）一律當成讀不到 → 不開道具。只取保守的方向：OCR 少讀一位（12000→2000）只會變少、不會多點。"""
    labs = [i for i in items if "持有數" in norm(i["text"]) and sortie_y - WALLET_DY[1] <= i["y"] <= sortie_y - WALLET_DY[0]]
    if len(labs) != 1:
        return None
    lab = labs[0]
    digits = lambda s: re.sub(r"[,，]", "", s) if re.fullmatch(r"\d[\d,，]*", s) else None
    rest = norm(lab["text"]).split("持有數", 1)[1].lstrip(":：")
    if rest:
        v = digits(rest)                                  # 標籤和數字讀成同一個字「持有數：3366」
    else:
        nb = [digits(norm(j["text"])) for j in items if j is not lab and abs(j["y"] - lab["y"]) < 0.015 and j["x"] > lab["x"]]
        nb = [v for v in nb if v]
        v = nb[0] if len(nb) == 1 else None
    return int(v) if v and len(v) <= 7 else None


def item_afford(items: List[Item], mem: Dict[str, Any], key: str, price: str, sortie_y: float) -> Optional[str]:
    """要把道具「開」之前的把關（關掉不用查）：回 None＝可以點；回字串＝這一場不開的原因（寫進出擊日誌，不停整個流程）。
    同一場要開兩個道具時，持有數要夠付「這一場已經開的＋這一個」（mem["item_spend"]，每個道具只算一次）。"""
    if is_continue_or_purchase(items) or any("寶珠" in norm(i["text"]) for i in items):
        return "畫面有寶珠／購買字樣，不開"
    have = item_wallet(items, sortie_y)
    if have is None:
        return "持有數讀不到，不開"
    need = int(price) + sum(v for k, v in (mem.get("item_spend") or {}).items() if k != key)
    if have < need:
        return f"徽章 {have} 不夠 {need}，不開"
    return None


# 小帳（iPhone 7／8，750x1334）的道具列：同樣四張卡（寶箱、愛心、紫色 HP−10%、紅愛心），徽章價 3000／6000／6000／12000（沒打折）。
# 愛心和 HP−10% 都是 6000，只能用位置分：價格字的 x 範圍（真實畫面 event/11_team、20_maou_team、24_maou_team_again（iPhone 8）、
# coop/iphone7_host_team（iPhone 7 房主）：寶箱 0.155、愛心 0.299～0.300、HP−10% 0.444～0.445）。
# 這幾張都沒選道具，橘框判斷讀到「關」（取色那一列完全沒有橘色）；沒有「已選上」的真實畫面，所以每個道具每場最多點 1 次，
# 點完先等一張畫面再讀（點前／點後的讀數都寫進日誌，實測看點後那張確認）。
# 有持有數的道具（聖誕 32_king_team 寶箱顯示「8」）沒有價格字：找不到就不動。
# 道具列不是每一關都一樣：2026-12-11 神聖反律（tools/fixtures/coop_items_1211）是寶箱 3000、橘色道具 3000、愛心 6000、紫色 6000，
# 0.444 那張 6000 是愛心、不是 HP−10%。所以 HP−10% 另外要求第四格（0.55～0.63）是 12000（OCR 常讀成「2000」，結尾 2000 就算）
# ＝上面量過的那種排法，對不上就不動 HP−10%（只會少點，不會點錯）。寶箱在兩種排法都是第一格 3000。
ITEM_LAYOUT_SMALL = {"prices": {"chest": "3000", "hp10": "6000"}, "x": {"chest": (0.12, 0.19), "hp10": (0.41, 0.48)}, "max_taps": 1,
                     "sig": {"hp10": ((0.55, 0.63), "2000")}}
# iPhone XS（2026-12-16 實機 tools/fixtures/xs_1216/event_team_items）：價格字 y 0.7035、x 0.154／0.299／0.445（和 iPhone 7／8 同一組 x），
# 「持有數：」y 0.6127（17196）、「出擊」y 0.7551（持有數在出擊上方 0.142，落在 WALLET_DY 內），所以直接用 ITEM_LAYOUT_SMALL。
# 橘框取色（item_selected）只在這張「沒選」的圖驗過讀到關，「已選上」的 XS 畫面還沒有
ITEM_LAYOUT = {"iphone8": ITEM_LAYOUT_SMALL, "iphone7": ITEM_LAYOUT_SMALL,
               "iphonexs": ITEM_LAYOUT_SMALL}


def items_step_layout(items: List[Item], mem: Dict[str, Any], tgt: Dict[str, Any], sortie_y: float,
                      pixel: Any, lay: Dict[str, Any]) -> Optional[Action]:
    """量過版面的裝置（ITEM_LAYOUT）：價格＋x 範圍找卡片，同一個價格只認範圍內那一張；每個道具每場最多 lay["max_taps"] 次。
    沒有「已選上」的真實畫面，所以要整個工作階段（acc，跨場次）把關，免得「開」被讀成「關」時每一場都點一次：
    - 點完要看到讀數真的翻過來才算數；沒翻、或點後讀不到顏色 → acc["item_layout_off"]，這台整個工作階段不再碰道具。
    - 沒點卻讀到和上次不一樣 → 讀數不可信，一樣停用。唯一例外是遊戲的「每場重設」（2026-12-11 實測：開著出擊後，
      下一場的道具一定回到關）：上一場出擊那一刻讀到開（items_deployed 記的 deployed），這一場（新的 mem）第一次讀到關，
      才不算異常、可以再點；同一場裡、或關→開、或沒出擊過，照舊停用。
    - 同一個道具要再點，前一次點擊必須已經驗證過（點後讀數翻過來）。
    - 要「開」之前先看持有數夠不夠（item_afford）；不夠／讀不到只是這一場不開，不停用。"""
    acc = mem["acc"]
    if acc.get("item_layout_off"):
        mem["item_seen"] = {}
        return None
    if mem.pop("item_settle", 0):
        return wait("出擊道具：剛點過，等一張畫面再讀")
    sess = acc.setdefault("item_sess", {})          # 道具 → {"last": 最後讀到的開關, "taps": 點過幾次, "verified": 最後一次點擊有沒有驗證}
    if "item_reset_ok" not in mem:
        # 這一場第一次看隊伍頁：上一場出擊時是開的道具，這一場第一次讀到關算正常重設（只給一次）
        mem["item_reset_ok"] = {k for k, st in sess.items() if st.pop("deployed", False)}
    reset_ok = mem["item_reset_ok"]
    pending = mem.pop("item_pending", None)          # (key, 點前讀數)：上一個動作是點這個道具
    want = tgt.get("items") or {}
    seen = mem["item_seen"] = {}
    spend = mem.setdefault("item_spend", {})         # 這一場會開著出擊的道具 → 價格（持有數要夠付全部）

    def off(reason: str) -> None:
        acc["item_layout_off"] = reason
        seen["道具停用"] = f"{reason}，這台之後的場次都不動道具"

    for key, label, _ in ITEMS:
        price, (x0, x1) = lay["prices"][key], lay["x"][key]
        row = [i for i in items if sortie_y - 0.13 <= i["y"] <= sortie_y - 0.02 and x0 <= i["x"] <= x1]
        t = [i for i in row if re.sub(r"\D", "", i["text"]).endswith(price) and len(re.sub(r"\D", "", i["text"])) <= len(price) + 1]
        st = sess.setdefault(key, {"last": None, "taps": 0, "verified": True})
        sig = (lay.get("sig") or {}).get(key)
        if len(t) == 1 and sig and not any(sig[0][0] <= i["x"] <= sig[0][1] and sortie_y - 0.13 <= i["y"] <= sortie_y - 0.02
                                           and re.sub(r"\D", "", i["text"]).endswith(sig[1]) for i in items):
            t = []
            seen[label] = "道具列排法不同，不動"
        elif len(t) != 1:
            seen[label] = "找不到" if not t else "分不出"
        if len(t) != 1:
            if pending and pending[0] == key:
                off(f"點了「{label}」之後找不到這張卡")
                return None
            continue
        t = t[0]
        on = item_selected(pixel, t)
        seen[label] = "讀不到顏色" if on is None else ("開" if on else "關")
        reset = False
        if pending and pending[0] == key:
            if on is None or on == pending[1]:
                off(f"點了「{label}」讀數沒翻過來（點前{'開' if pending[1] else '關'}、點後{seen[label]}）")
                return None
            st["verified"] = True                       # 點後讀數翻過來：這次點擊驗證過
        elif on is not None and st["last"] is not None and on != st["last"]:
            if not (key in reset_ok and st["last"] is True and on is False):
                off(f"「{label}」沒點卻從{'開' if st['last'] else '關'}變成{seen[label]}，讀數不可信")
                return None
            reset = True                                # 上一場開著出擊、這一場第一次讀到關：遊戲每場重設
        if on is not None:
            st["last"] = on
            reset_ok.discard(key)                       # 例外只給這一場的第一次讀數
            if on:
                spend[key] = int(price)
            else:
                spend.pop(key, None)
        if on is None or on == bool(want.get(key)):
            continue
        n = mem.setdefault("item_taps", {})
        if n.get(key, 0) >= lay["max_taps"] or not st["verified"]:
            mem.setdefault("item_fail", set()).add(label)
            continue
        if want.get(key):
            why = item_afford(items, mem, key, price, sortie_y)
            if why:
                seen[label] += f"，{why}"
                continue
            spend[key] = int(price)
        n[key] = n.get(key, 0) + 1
        st["taps"] += 1
        st["verified"] = False
        mem["item_settle"] = 1
        mem["item_pending"] = (key, on)
        return tap((t["x"], t["y"] - 0.035), f"出擊道具：{'開' if want.get(key) else '關'}「{label}」（點前讀到：{seen[label]}"
                   + ("，上一場出擊後遊戲重設" if reset else "") + "）")
    return None


def items_deployed(acc: Dict[str, Any]) -> None:
    """房主在隊伍頁點了「出擊開房」（coop.host_step）：把這一刻讀到開、而且驗證過的道具記成 deployed。
    下一場（新的 mem）items_step_layout 第一次讀到關才算遊戲每場重設。只在新的 mem 才取用，所以同一場裡出擊沒點成、
    隊伍頁又出現時讀數變了，照舊算不可信。"""
    for st in (acc.get("item_sess") or {}).values():
        if st.get("last") is True and st.get("verified"):
            st["deployed"] = True


def items_step(items: List[Item], mem: Dict[str, Any], tgt: Dict[str, Any], sortie_y: float) -> Optional[Action]:
    """把出擊道具調成關卡設定的樣子（要開的開、不要的關）。都對了、或這台沒量過位置（沒有 pixel）回 None。
    每個道具最多點 2 次，還是不對就不管它、照常出擊（日誌的出擊原因會寫）。要「開」之前先看持有數夠不夠（item_afford）。
    主手機每一場都重新讀、沒有跨場狀態，所以遊戲每場把道具重設成關也不影響（讀到關就再開）。
    acc 有 item_layout（小帳 iPhone 7／8 連線房主，farm_coop 放）就走 items_step_layout；主手機沒有，照下面原本的做法。"""
    pixel = mem["acc"].get("pixel")
    if not pixel:
        return None
    if mem["acc"].get("item_layout"):
        return items_step_layout(items, mem, tgt, sortie_y, pixel, mem["acc"]["item_layout"])
    want = tgt.get("items") or {}
    seen = mem["item_seen"] = {}          # 這一張畫面上各道具的狀態（出擊那一行日誌會寫，才知道腳本看到了什麼）
    for key, label, price in ITEMS:
        row = [i for i in items if sortie_y - 0.13 <= i["y"] <= sortie_y - 0.02]
        # 價格前面有徽章圖示，常被讀成多一個字（「◎ 2100」「62100」）：數字結尾是價格就算
        t = next((i for i in row if re.sub(r"\D", "", i["text"]).endswith(price) and len(re.sub(r"\D", "", i["text"])) <= len(price) + 1), None)
        if not t and key == "chest":
            # 寶箱的價格整個沒讀到（2026-11-29 主手機實測）：道具列的位置固定，用 4200 那一格往左推（實測差 0.308）
            ref = next((i for i in row if re.sub(r"\D", "", i["text"]).endswith("4200")), None)
            if ref and ref["x"] - 0.308 > 0.05:
                t = {"text": price, "x": ref["x"] - 0.308, "y": ref["y"]}
        if not t:
            seen[label] = "找不到"
            continue                     # 這一關的道具列沒有這個道具（或價格沒讀到）
        on = item_selected(pixel, t)
        seen[label] = "讀不到顏色" if on is None else ("開" if on else "關")
        spend = mem.setdefault("item_spend", {})
        if on:
            spend[key] = int(price)
        elif on is False and not (mem.get("item_taps") or {}).get(key):
            spend.pop(key, None)         # 這一場點過的道具（點後沒驗證）照樣算進要付的錢：寧可少開，不要不夠
        if on is None or on == bool(want.get(key)):
            continue
        n = mem.setdefault("item_taps", {})
        if n.get(key, 0) >= 2:
            mem.setdefault("item_fail", set()).add(label)
            continue
        if want.get(key):
            # 主手機一樣是徽章（折扣價 2100／4200，圖示和持有數相同）：不夠或讀不到就這一場不開（2026-12-11 起）
            why = item_afford(items, mem, key, price, sortie_y)
            if why:
                seen[label] += f"，{why}"
                continue
            spend[key] = int(price)
        n[key] = n.get(key, 0) + 1
        return tap((t["x"], t["y"] - 0.035), f"出擊道具：{'開' if want.get(key) else '關'}「{label}」")
    return None


# ---------- 隊伍頁：核對是不是這一關指定的隊伍 ----------
def team_name(items: List[Item]) -> str:
    """隊伍頁上的隊伍名稱：在「合計HP」下面一行、偏左（主手機 y+0.036、iPhone 8 y+0.043；右邊同一行是「好友」）。讀不到回空字串。"""
    hp = next((i for i in items if "合計" in i["text"] or "HP" in i["text"].upper()), None)
    if not hp:
        return ""
    c = [i for i in items if 0.02 <= i["y"] - hp["y"] <= 0.065 and 0.25 <= i["x"] <= 0.60 and len(norm(i["text"])) >= 2]
    return min(c, key=lambda i: abs(i["x"] - hp["x"]))["text"].strip() if c else ""


def team_matches(shown: str, want: str) -> bool:
    """畫面上的隊伍名稱是不是指定的那一隊。辨識會錯字（「隊伍8」讀成「陈伍8」），所以：數字要完全一樣，其餘的字相似度 ≥ 0.5；
    沒有數字的名稱要相似度 ≥ 0.75。「隊伍8」和「隊伍3」數字不同，不算同一隊。"""
    import difflib
    a, b = norm(shown), norm(want)
    if not a or not b:
        return False
    if a == b:
        return True
    da, db = re.findall(r"\d+", a), re.findall(r"\d+", b)
    if da != db:
        return False
    ra, rb = re.sub(r"\d+", "", a), re.sub(r"\d+", "", b)
    ratio = difflib.SequenceMatcher(None, ra, rb).ratio() if ra and rb else (1.0 if ra == rb else 0.0)
    return ratio >= (0.5 if da else 0.75)


TEAM_SWITCH_MAX = 6        # 自動換隊最多滑幾次


def _team_no(name: str) -> Optional[int]:
    """「隊伍3」→ 3；不是「隊伍＋數字」（使用者改過名、「上次出擊時的隊伍」）回 None。辨識錯字「陈伍」也算。"""
    m = re.fullmatch(r"[^\d]{1,3}伍(\d{1,2})", norm(name))
    return int(m.group(1)) if m else None


def team_check(items: List[Item], mem: Dict[str, Any], tgt: Dict[str, Any],
               sw: Optional[Dict[str, float]] = None) -> Optional[Action]:
    """關卡檔有寫 team 就核對；不符就停、不出擊。沒寫就不檢查。符合回 None。
    sw＝這台量過的隊伍頁換隊滑動（PROFILES[...]["library"]["team_swipe"]）：兩邊都是「隊伍N」時，連續兩張都不符才滑一次
    往指定的隊伍走，滑完重新核對；滑超過 TEAM_SWITCH_MAX 次就停；號碼往反方向走就改方向（只改一次）。
    滑了號碼沒變：同方向再滑 1 次（整頁只給 1 次），還是沒變才停（2026-12-07 21:41 iPhone 8 A28 隊伍3→隊伍2，
    滑後 4 秒畫面靜止還是隊伍3，手勢沒被遊戲吃到，tools/fixtures/library_jb8/team3_swipe_unchanged）。
    換到之後要連續兩張都對才出擊（2026-12-05 使用者：隊伍可以自己換；兩邊的三角形點了不會換隊）。
    診斷：每次滑動前的那張存成 team_swipe_before、換到後第一張存成 team_swipe_after（.debug_captures/bond/<裝置>/），
    沒換到就停的那張照舊存成 stop。"""
    want = tgt.get("team") or ""
    if not want:
        return None
    shown = team_name(items)
    if not shown:
        n = mem["team_miss"] = mem.get("team_miss", 0) + 1
        return wait("選擇隊伍：等隊伍名稱") if n < 4 else stop(f"選擇隊伍：讀不到隊伍名稱，無法確認是不是「{want}」，不出擊")
    if not team_matches(shown, want):
        mem.pop("team_ok_once", None)       # 換到後夾了一張不符（滑過頭、動畫閃動）：「連續兩張都對」要重算（2026-12-07 審查）
        n = mem["team_bad"] = mem.get("team_bad", 0) + 1
        if n < 2:
            return wait("選擇隊伍：隊伍名稱和設定不同，再看一張確認")
        a, b = _team_no(shown), _team_no(want)
        hp = next((i for i in items if "合計" in i["text"]), None)
        if sw and a is not None and b is not None and a != b and hp:
            prev = mem.get("team_tapped_from")
            again = prev == a
            if again:
                if mem.get("team_same"):
                    return stop(f"選擇隊伍：滑了 2 次還是「{shown}」，換不到「{want}」；不出擊")
                mem["team_same"] = True             # 手勢可能沒被吃到：同方向再滑 1 次（方向、上限照舊）
            if prev is not None and abs(b - a) > abs(b - prev):     # 往反方向走了：滑動方向和預想的相反
                if mem.get("team_flipped"):
                    return stop(f"選擇隊伍：改過方向還是離「{want}」越來越遠（現在「{shown}」）；不出擊")
                mem["team_flipped"] = True
            k = mem["team_switch"] = mem.get("team_switch", 0) + 1
            if k > TEAM_SWITCH_MAX:
                return stop(f"選擇隊伍：滑了 {TEAM_SWITCH_MAX} 次還沒換到「{want}」（現在「{shown}」）；不出擊")
            mem["team_tapped_from"] = a
            mem.pop("team_bad", None)
            nxt = (b > a) != bool(mem.get("team_flipped"))       # True＝從 x1 滑到 x2
            y = hp["y"] + sw["dy"]
            x1, x2 = (sw["x1"], sw["x2"]) if nxt else (sw["x2"], sw["x1"])
            act = T.swipe(x1, y, x2, y, f"選擇隊伍：現在「{shown}」，橫向滑動往「{want}」（第 {k} 次"
                                        f"{'，上一次滑了號碼沒變，同方向再滑' if again else ''}"
                                        f"{'，方向已反過來' if mem.get('team_flipped') else ''}）", int(sw.get("ms", 350)))
            act["keep"] = f"team_swipe_before{k}"   # 只存圖（loop 的 act["keep"] → dev.keep），不多點
            return act
        return stop(f"選擇隊伍：現在是「{shown}」，這一關設定要用「{want}」。請在遊戲裡換好隊伍再開始；不出擊")
    if mem.get("team_tapped_from") is not None and not mem.pop("team_ok_once", False):
        mem["team_ok_once"] = True          # 滑過換隊：換隊動畫中途可能先讀到滑進來的名稱，連續兩張都對才出擊（2026-12-05 審查）
        return dict(wait(f"選擇隊伍：換到「{shown}」，再看一張確認"), keep="team_swipe_after")
    mem.pop("team_miss", None)
    mem.pop("team_bad", None)
    mem.pop("team_tapped_from", None)
    mem.pop("team_flipped", None)
    mem.pop("team_same", None)
    return None


REMINDER_WAIT_S = 150      # 出擊後的提醒最多等使用者這麼久（要比連線房主的等人時間短）


def early_result(screen: str, mem: Dict[str, Any], waiting: bool) -> Optional[Action]:
    """還沒開打就出現「像結算」的畫面：一律不點，等使用者在手機上處理；太久就停。
    2026-11-30 怪物彈珠日：隊伍第 1 隻是運極時，按「出擊」會跳提醒問要不要帶運極進關（全員運氣+99），
    這個提醒被當成結算、在 (0.5, 0.8) 連點 50 次。要不要帶是使用者的決定；還沒有截圖，不猜按鈕。"""
    if screen != "result" or not waiting:
        mem.pop("early_result_t", None)
        return None
    if time.time() - mem.setdefault("early_result_t", time.time()) < REMINDER_WAIT_S:
        return wait("還沒開打卻像結算：可能是怪物彈珠日提醒（第 1 隻是運極），不點，請在手機上選")
    return stop("等了很久還在提醒畫面（可能是怪物彈珠日提醒：第 1 隻是運極），不點、停止；請先在遊戲裡換好隊伍")


# ---------- 主流程 ----------
def step(screen: str, items: List[Item], mem: Dict[str, Any]) -> Action:
    """回傳下一個動作。kind：tap / swipe / wait / shoot / stop / done / lost。mem["acc"]["target"] 是 STAGES 的一筆。"""
    tgt = mem["acc"]["target"]
    early = early_result(screen, mem, bool(mem.get("sortie")) and not mem.get("battled") and not mem.get("cleared"))
    if early:
        return early
    if screen == "danger":
        if mem.get("battled") and not mem.get("cleared"):
            return {"kind": "lost", "why": "打輸了（接關畫面）：不點，關掉遊戲"}
        return stop("危險畫面（接關／購買／寶珠）：不點、停止", fatal=True)
    lim = limited_step(screen, items, mem)
    if lim:
        return lim
    if mem.get("defeated") and not mem.get("cleared") and screen in (
            "home", "menu_other", "quest_grid", "event_list", "play_type", "helper", "team"):
        return {"kind": "lost", "why": "打輸了，已撤退回選單（沒吃奇蹟罐、沒接關）"}
    if mem.get("cleared") and screen in ("home", "quest_grid", "event_list", "play_type", "helper", "team"):
        return {"kind": "done", "why": f"{tgt['name']} 打完回到選單"}
    if screen not in ("quest_grid", "event_list"):
        mem.pop("grid_key", None)
        mem.pop("list_key", None)
        if screen not in ("loading", "blank", "unknown"):
            mem.pop("banner_open", None)        # 離開清單了：「橫幅是腳本剛點開的」不再算數
    if screen == "stamina" and tgt.get("stamina_cans") is False:
        return stop("體力不夠，指揮艙的「體力罐」是關的：不用體力罐，停止")
    if screen == "extra_chance":
        # 一律放棄（AGENTS 紅線 3）。按鈕還沒讀到：等，不點，等太久就停（絕不盲點）。
        # 疊著「連線中」：先等 EXTRA_BUSY_WAIT 張；之後只要 give_up_button 明確讀到右邊的「放棄」就照點
        # （2026-12-08 iPhone 7 兩次實機，連線中約 15 秒都沒消失，它是這個視窗的常態）
        b = give_up_button(items)
        busy = any("連線中" in norm(i["text"]) for i in items)
        if not b or (busy and mem.get("extra_wait", 0) < EXTRA_BUSY_WAIT):
            w = mem["extra_wait"] = mem.get("extra_wait", 0) + 1
            if w > EXTRA_WAIT_MAX:
                return stop("EXTRA CHANCE（追加關卡）：找不到「放棄」或按了還在，停止"
                            + (f"（等了 {EXTRA_WAIT_MAX} 張還在連線中）" if busy else ""))
            return wait("EXTRA CHANCE：" + ("連線中，等一下再按「放棄」" if busy else "還沒讀到「放棄」，再看一張"))
        n = mem["extra_n"] = mem.get("extra_n", 0) + 1
        if n > EXTRA_TAP_MAX:
            return stop("EXTRA CHANCE（追加關卡）：找不到「放棄」或按了還在，停止")
        return tap(b, "EXTRA CHANCE：放棄（只刷指定關卡）" + ("；連線中持續，仍按放棄" if busy else ""))
    if screen == "stage_detail":
        n = mem["detail_n"] = mem.get("detail_n", 0) + 1
        b = find(items, "OK", y0=0.80, y1=0.92)
        if not b or n > 4:
            return stop("關卡詳情：找不到 OK 或按了還關不掉")
        return tap(b, "關卡詳情：OK（關掉）")
    if screen == "quest_grid":
        mem.pop("banner_open", None)
        lab = next((i for i in items if norm(i["text"]) == "活動冒險" and 0.30 <= i["y"] <= 0.90), None)
        if not lab:
            n = mem["grid_nolabel"] = mem.get("grid_nolabel", 0) + 1
            return wait("冒險分類：等「活動冒險」") if n < 4 else stop("冒險分類找不到「活動冒險」")
        key = (round(lab["x"], 2), round(lab["y"], 2), len(items))
        prev, mem["grid_key"] = mem.get("grid_key"), key
        if key != prev:
            return wait("冒險分類：等畫面停穩")
        # 文字標籤點了沒反應，要點上方圖示（AGENTS：標籤 y − 0.036）；圖示右半邊（iPhone 7 左緣點不動）
        return tap((lab["x"] + 0.06, lab["y"] - 0.036), "冒險分類：活動冒險（點圖示）")
    if screen == "event_list":
        return list_step(items, mem, tgt)
    if screen == "train_list":
        return tap(S.home_tab(items, mem, (0.09, 0.97)), "跑到訓練冒險清單：回主選單")
    if screen in ("helper", "team"):
        if T.bonus_subtitle(items):
            return stop(f"進到的關卡像是獎勵關卡（{T.bonus_subtitle(items)['text']}），不打，停止", fatal=True)
        if not is_target_page(items, tgt):
            n = mem["wrong_page"] = mem.get("wrong_page", 0) + 1
            if n >= 4:
                t = stage_title(items)
                return stop(f"{'選擇幫手' if screen == 'helper' else '選擇隊伍'}的關卡不是「{tgt['name']}」"
                            f"（畫面是 {t['text'] if t else '讀不到'}），不出擊")
            return wait("確認關卡名稱：等標題列")
        mem.pop("wrong_page", None)
    if screen == "helper":
        return T.helper_step(items, mem)
    if screen == "team":
        b = next((i for i in items if re.sub(r"[^\w]", "", norm(i["text"])) == "出擊"
                  and 0.35 <= i["x"] <= 0.65 and 0.55 <= i["y"] <= 0.90), None)
        if not b:
            return wait("選擇隊伍：等「出擊」")
        # 換隊滑動只在量過位置的裝置（iPhone 7／8，farm_event 放進 acc["team_swipe"]）；其他裝置隊伍不符就停
        bad = team_check(items, mem, tgt, mem["acc"].get("team_swipe")) or items_step(items, mem, tgt, b["y"])
        if bad:
            return bad
        mem["sortie"] = True
        mem["stage"] = tgt["name"]
        note = "、".join(f"{k} {v}" for k, v in (mem.get("item_seen") or {}).items())
        return tap(b, "選擇隊伍：出擊" + (f"（道具：{note}）" if note else "")
                   + (f"（{'、'.join(sorted(mem['item_fail']))} 調不過來，照原樣出擊）" if mem.get("item_fail") else ""))
    if screen == "menu_other" and mem.get("cleared"):
        # 過關後可能跳到合作活動「任務」頁、或蓋著獎勵彈窗：有 OK 先按，沒有就回主選單（回到主選單就算打完）
        ok = ok_button([i for i in items if 0.35 <= i["y"] <= 0.90])
        if ok:
            return tap(ok, "過關後的選單頁彈窗：OK")
        return tap(S.home_tab(items, mem, (0.09, 0.97)), "過關後停在其他選單頁：回主選單")
    # 主選單、選擇遊玩類型、戰鬥、結算、各種彈窗：和訓練冒險相同
    return T.step(screen, items, mem)


# ---------- 英雄神殿（nav.source＝temple；2027-01-01 iPhone 8 A11 實機畫面 tools/fixtures/temple/live0101） ----------
# 冒險分類「英雄神殿」→ 神殿清單（點神殿名展開）→ 房間（時之間）→ 單人 → 幫手 → 隊伍頁 → 戰鬥 → 結算 → 選果實（ms/screens/fruit.py）→ 選單。
# 畫面名 temple_list／temple_excl 只有 Temple 這個轉接物件會回（farm_event 遇到神殿關卡才用它）；classify() 照舊回 menu_other，連線、書庫不受影響。
TEMPLE_GRID_Y = (0.33, 0.90)      # 冒險分類格子的字；上面 y 0.17～0.28 是輪播廣告，也會寫「英雄神殿…」
TEMPLE_LIST_Y = (0.27, 0.86)
TEMPLE_NAME = re.compile(r".{2}神殿")
TEMPLE_TAPS = 3
EXCL_OPEN_MAX, EXCL_LOOKS, EXCL_SCROLLS = 2, 12, 3


def temple_screen(items: List[Item]) -> str:
    """classify() 回 menu_other 時再細分：temple_excl（出現一覽）／temple_list（神殿清單）／原樣。說明視窗（何謂英雄神殿）標題被蓋住，不算清單。"""
    if FR.is_exclusion(items):
        return "temple_excl"
    title = any(_bare(i["text"]) == "英雄神殿" and 0.15 <= i["y"] <= 0.21 and i["x"] < 0.45 for i in items)
    return "temple_list" if title and not any("何謂英雄神殿" in norm(i["text"]) for i in items) else "menu_other"


def temple_labels(items: List[Item]) -> List[Item]:
    """清單上的神殿名（整段剛好是「○○神殿」、靠左；橫幅「光明神殿 特級L之園」、廣告都不是）。"""
    return [i for i in items if TEMPLE_LIST_Y[0] <= i["y"] <= TEMPLE_LIST_Y[1] and i["x"] < 0.30 and TEMPLE_NAME.fullmatch(norm(i["text"]))]


def temple_room(items: List[Item], tgt: Dict[str, Any]) -> Optional[Item]:
    """展開後的房間列：字和設定的房間名一樣、下面有「消耗」，而且往上第一個神殿名就是目標神殿（別的神殿也有時之間）。"""
    for r in items:
        if r["x"] > 0.35 or not TEMPLE_LIST_Y[0] <= r["y"] <= TEMPLE_LIST_Y[1] or diff_key(r["text"]) != diff_key(tgt["room"]):
            continue
        if not any("消耗" in norm(c["text"]) and 0.015 <= c["y"] - r["y"] <= 0.05 and c["x"] < 0.35 for c in items):
            continue
        above = [t for t in temple_labels(items) if t["y"] < r["y"]]
        if above and norm(max(above, key=lambda t: t["y"])["text"]) == norm(tgt["temple"]):
            return r
    return None


def exclusion_switch(items: List[Item]) -> str:
    """右上「轉出設定」開關的字：ON／OFF／""（讀不到）。只看，絕不點。"""
    return next((norm(i["text"]).upper() for i in items if norm(i["text"]).upper() in ("ON", "OFF") and i["x"] > 0.85 and 0.15 <= i["y"] <= 0.22), "")


def _excl_need(mem: Dict[str, Any]) -> bool:
    pol = mem["acc"].get("fruit_policy") or {}
    return pol.get("mode") == "pick" and bool((pol.get("wanted") or {}).get("sets")) and not pol.get("excl_done")


def temple_list_step(items: List[Item], mem: Dict[str, Any], tgt: Dict[str, Any]) -> Action:
    room = temple_room(items, tgt)
    labels = temple_labels(items)
    key = (tuple((norm(i["text"]), round(i["y"], 2)) for i in labels), round(room["y"], 2) if room else None)
    prev, mem["temple_key"] = mem.get("temple_key"), key
    if key != prev or not labels:
        n = mem["temple_unstable"] = mem.get("temple_unstable", 0) + 1
        return wait("英雄神殿：等清單停穩") if n <= 15 else stop("英雄神殿：清單一直停不穩或讀不到神殿名")
    mem.pop("temple_unstable", None)
    if room:
        if _excl_need(mem):
            # 一般神殿「轉出設定」ON：已經出現過又沒吃的果實不會再掉。想要的已經被排除就不用刷。原生神殿展開後是 OFF，直接跳過
            sw = exclusion_switch(items)
            if not sw:
                n = mem["excl_sw"] = mem.get("excl_sw", 0) + 1
                return wait("英雄神殿：等「轉出設定」ON／OFF 的字") if n < 6 else stop("英雄神殿：讀不到「轉出設定」是 ON 還是 OFF，不知道想要的果實還會不會出現")
            if sw == "ON":
                c = next((i for i in items if re.fullmatch(r"\d{1,2}/96", norm(i["text"])) and i["y"] < 0.22), None)
                n = mem["excl_open"] = mem.get("excl_open", 0) + 1
                if not c or n > EXCL_OPEN_MAX:
                    return stop("英雄神殿：打不開「出現一覽」，不知道想要的果實還會不會出現")
                return tap(c, f"英雄神殿：轉出設定是 ON，打開「出現一覽」看想要的果實還會不會出現（{c['text']}；不點重置）")
            mem["acc"]["fruit_policy"]["excl_done"] = "OFF"
        n = mem["room_taps"] = mem.get("room_taps", 0) + 1
        if n > TEMPLE_TAPS:
            return stop(f"英雄神殿：點了 {TEMPLE_TAPS} 次「{tgt['room']}」都沒進去")
        return tap(room, f"{tgt['temple']}：{tgt['room']}（第 {n} 次）")
    hall = next((i for i in labels if norm(i["text"]) == norm(tgt["temple"])), None)
    if hall:
        # 剛點過：展開動畫中先多看幾張，馬上再點會收起來
        if mem.get("hall_open") and mem.get("hall_looks", 0) < OPEN_LOOKS:
            mem["hall_looks"] = mem.get("hall_looks", 0) + 1
            return wait(f"英雄神殿：等「{tgt['temple']}」展開")
        n = mem["hall_taps"] = mem.get("hall_taps", 0) + 1
        if n > TEMPLE_TAPS:
            return stop(f"英雄神殿：點了 {TEMPLE_TAPS} 次「{tgt['temple']}」都沒看到「{tgt['room']}」")
        mem["hall_open"], mem["hall_looks"] = True, 0
        mem.pop("temple_key", None)
        return tap(hall, f"英雄神殿：展開「{tgt['temple']}」（第 {n} 次）")
    down, up = mem.get("temple_down", 0), mem.get("temple_up", 0)
    mem.pop("temple_key", None)
    if down < SCROLL_DOWN_MAX:
        mem["temple_down"] = down + 1
        return swipe(0.5, 0.75, 0.5, 0.45, f"英雄神殿：畫面上沒有「{tgt['temple']}」，往下捲（第 {down + 1} 次）", 600)
    if up < SCROLL_UP_MAX:
        mem["temple_up"] = up + 1
        return swipe(0.5, 0.45, 0.5, 0.75, f"英雄神殿：畫面上沒有「{tgt['temple']}」，往上捲（第 {up + 1} 次）", 600)
    return stop(f"英雄神殿：清單上找不到「{tgt['temple']}」")


def temple_excl_step(items: List[Item], mem: Dict[str, Any]) -> Action:
    """「出現一覽」：看完整張表就按「關閉」。絕不點旁邊的「重置」。"""
    close = next((i for i in items if _bare(i["text"]) == "關閉" and i["x"] < 0.4 and i["y"] > 0.80), None)
    pol = mem["acc"].get("fruit_policy") or {}
    if not _excl_need(mem):
        n = mem["excl_close"] = mem.get("excl_close", 0) + 1
        if n > 8:
            return stop("出現一覽：關不掉")
        return tap(close, "出現一覽：關閉") if close else wait("出現一覽：等「關閉」")
    n = mem["excl_looks"] = mem.get("excl_looks", 0) + 1
    if n > EXCL_LOOKS:
        return stop("出現一覽：表一直讀不完整，不知道想要的果實還會不會出現")
    pix = FR.pix_of(pol)
    if pix is None:
        return wait("出現一覽：等截圖")
    table = pol.setdefault("excl", {})
    for k, v in FR.parse_exclusion(items, pix).items():
        old = table.get(k) or {}
        table[k] = {g: v[g] if v[g] is not None else old.get(g) for g in v}
    cells = [x for v in table.values() for x in v.values()]
    if len(table) < len(FR.KINDS) or None in cells:
        s = mem.get("excl_scroll", 0)
        if n % 2 == 1 or s >= EXCL_SCROLLS:
            return wait("出現一覽：再看一張")
        mem["excl_scroll"] = s + 1
        return swipe(0.5, 0.76, 0.5, 0.40, f"出現一覽：往下捲（第 {s + 1} 次）", 600)
    gone = FR.exclusion_counter(items)
    if gone is not None and sum(c is False for c in cells) != gone:
        pol.pop("excl", None)
        return wait(f"出現一覽：暗的格數和計數 {gone}/96 對不上，重讀")
    pol["excl_done"] = "ON"
    out = FR.excluded_targets(table, pol["wanted"])
    if out:
        return stop(f"轉出設定是 ON，想要的 {'、'.join(out)} 的特級L 已經排除、不會再出現：不刷。要先在遊戲裡吃下別的新果實（會自動重置）或自己按重置")
    return wait("出現一覽：想要的都還會出現，等下一張按關閉")


def temple_step(screen: str, items: List[Item], mem: Dict[str, Any]) -> Action:
    """神殿關卡的 step。畫面名用 Temple.classify 回的。前後各看一次「果實還沒選完」的標記要記、要升級還是要清（fruit.py）。"""
    FR.note_screen(screen, mem)
    act = _eaten_step(screen, items, mem) or _fade_step(screen, items, mem) or _temple_step(screen, items, mem)
    act = FR.note_action(screen, items, _finish_step(screen, items, mem, act), mem)
    pol = mem["acc"].get("fruit_policy")
    if pol and screen == "resume_quest" and act["kind"] == "tap" and mem.get("battled"):
        _keep_team(mem["acc"]["target"], pol, (pol.get("st") or {}).get("team") or "")     # 接回去的那一場用哪一隊：照標記（球型、之後每場核對）
    return act


NAME_LOOKS, NAME_TAP_EVERY = 12, 4


def _name_step(screen: str, items: List[Item], mem: Dict[str, Any]) -> Optional[Action]:
    """要結束了還沒核對過暱稱（沒核對就不存回）：回主選單讓主迴圈核對（play_stage，核對標準不變）。核對過、或試完還是讀不到回 None（照舊不存回）。"""
    if mem["acc"].get("name_ok") is not False:
        return None
    k = "name_looks" if screen == "home" else "name_away"
    n = mem[k] = mem.get(k, 0) + 1
    if n > NAME_LOOKS:
        return None
    if screen != "home" and n % NAME_TAP_EVERY == 1 and find(items, "主選單", y0=0.90):
        return tap(S.home_tab(items, mem), "打完了，還沒核對暱稱：回主選單核對暱稱")
    return wait("打完了：等主選單的暱稱核對無誤")


def _finish_step(screen: str, items: List[Item], mem: Dict[str, Any], act: Action) -> Action:
    """要回 done 之前：選單要停穩（過關後可能先閃一張選單，果實頁才出現），暱稱要核對過。停在其他選單頁要點「主選單」之前也先多看幾張。"""
    pol = mem["acc"].get("fruit_policy")
    if screen != "menu_other":
        mem.pop("other_n", None)
    elif pol and act["kind"] == "tap" and mem.get("cleared") and not (pol.get("st") or {}).get("completed") and not ok_button(items):
        mem["other_n"] = mem.get("other_n", 0) + 1
        if mem["other_n"] <= FR.MENU_OTHER_LOOKS:
            return wait("過關後的其他選單頁：再看幾張，果實頁可能正要出現")
    if act["kind"] != "done" or not pol:
        return act
    if mem.get("cleared") and not (pol.get("st") or {}).get("completed") and not FR.menu_settled(pol):
        return wait("過關後回到選單：再看幾張，確定果實頁不會再出現")
    return _name_step(screen, items, mem) or act


def _eaten_step(screen: str, items: List[Item], mem: Dict[str, Any]) -> Optional[Action]:
    """真的換上果實後，遊戲會停在角色頁（live0102_b07/pick/eaten）：核對裝上的和計畫一樣（第 2 頁才有寫），再按左上返回。不是這一頁回 None。"""
    pol = mem["acc"].get("fruit_policy")
    st = (pol or {}).get("st") or {}
    if screen != "unknown" or st.get("phase") not in ("confirmed", "after"):
        return None
    from ms.screens import fruit_top10 as FT            # 它會載入 event，不能寫在最上面
    page = FT.classify(items)
    if page not in (FT.CHAR1, FT.CHAR2):
        return None
    mem.pop("fade_unknown", None)
    if st.get("last"):
        st["last"]["looks"] += 1
    n = st["eaten_n"] = st.get("eaten_n", 0) + 1
    if n > 20:
        return FR._stop("裝上果實後的角色頁一直離不開")
    got = sorted(FT.equipped(items))
    want = sorted(FR.label(r) for r in st.get("final") or [])
    if page == FT.CHAR2 and st.get("eaten") is None:
        if got == want or st.get("foreign"):
            st["eaten"] = True
            FR._say(pol, f"角色頁{'寫的（這次沒有經過確認，沒有計畫可以核對）' if st.get('foreign') else '核對：已裝上'} {'、'.join(got) or '（空）'}")
        elif n >= 6:
            return FR._stop(f"果實已經確認了，但角色頁寫的（{'、'.join(got) or '沒讀到'}）和計畫（{'、'.join(want) or '空'}）不一樣，請看一下")
        else:
            return wait("裝上果實後的角色頁：核對裝上的果實")
    pix = FR.pix_of(pol)
    if pix is None or not all(c[2] > 180 and c[2] > 2.5 * c[0] for c in (pix.at(*p) for p in FT.BACK_BLUE)):
        return wait("裝上果實後的角色頁：等左上的返回鍵")
    return FR._press(st, "角色頁返回", FT.BACK, "裝上果實後的角色頁：返回", pol.get("clock", time.time)())


def _fade_step(screen: str, items: List[Item], mem: Dict[str, Any]) -> Optional[Action]:
    """認不出／空白的畫面、而且果實頁可能正要出現（過關後、按完「再度執行」之後、或已經看過果實頁）：只等不點。training 的「點畫面跳過」(0.5, 0.80)
    是果實第 6 列、「開場動畫」(0.5, 0.55) 也在果實清單上。過關後、還沒看過果實頁時，只有亮的、有字、而且不是果實頁的字（真的動畫，
    temple/live0101_run/egg_anim「超級稀有」）才點。等太久就停，標記留著。不歸這裡管的畫面回 None。"""
    pol = mem["acc"].get("fruit_policy")
    st = (pol or {}).get("st") or {}
    words = FR.fruit_words(items)
    choosing = bool(st.get("seen")) and st.get("phase") not in ("confirmed", "after")
    if pol and screen == "result" and (choosing or FR.fruit_rows(items) or any(w in norm(i["text"]) for i in items for w in ("TOP10", "依照原樣", "選定此能力"))):
        # 標題那一行沒讀到、清單上又有「學習之力」（獲得經驗值）：會被當成結算去點 (0.5, 0.80)＝果實第 6 列。「英雄果實」不能拿來認：真的結算也有
        screen = "unknown"
    near = bool(st.get("seen")) or st.get("at") == "fruit" or words
    if not pol or screen not in ("unknown", "blank") or not (near or mem.get("cleared")):
        for k in ("fade_unknown", "fade_blank", "bright_n"):
            mem.pop(k, None)
        return None
    if not near and screen == "unknown" and any(i["y"] >= 0.03 for i in items):
        pix = FR.pix_of(pol)
        if pix is not None and not FR.dark(pix):
            mem.pop("fade_unknown", None)
            mem.pop("fade_blank", None)
            n = mem["bright_n"] = mem.get("bright_n", 0) + 1
            return wait("結算後的動畫：等一下") if n % 2 else tap((0.5, 0.80), "結算後的動畫（運極達成等）：點畫面跳過")
    mem.pop("bright_n", None)
    n = mem["fade_" + screen] = mem.get("fade_" + screen, 0) + 1
    if n > FR.FADE_LOOKS[screen]:
        return FR._stop("等果實頁（或選單）出現等太久，畫面一直認不出", noted=bool(st.get("at")))
    return wait("過場：果實頁可能正要出現，只等不點")


FACE_LOOKS = 8             # 第一位的頭像最多看幾張（頭像會閃、剛進來還在滑）


def _keep_team(tgt: Dict[str, Any], pol: Dict[str, Any], team: str) -> None:
    """這一場用哪一隊：記進 target（球型、出手紀錄、team_check 用）和這一輪共用的 pol["lock"]（farm_event 每場重讀關卡檔後再放回去）。"""
    if team and not tgt.get("team"):
        tgt["team"] = team
    if tgt.get("team"):
        pol.get("lock", {}).setdefault("team", tgt["team"])


def temple_team(items: List[Item], mem: Dict[str, Any]) -> Optional[Action]:
    """神殿用使用者當下選好的隊伍（關卡檔 team 空白）：連續兩張讀到同一隊就記下來，這一輪之後每場都要是這一隊（team_check 核對）。
    選取模式：隊伍和第一位的頭像都要和想要的組合綁定的一樣，不然果實會給到別的角色。可以往下走回 None。"""
    acc = mem["acc"]
    tgt, pol, shown = acc["target"], acc.get("fruit_policy") or {}, FR.canon_team(team_name(items))
    if not tgt.get("team"):
        prev, mem["team_read"] = mem.get("team_read"), shown
        if not shown or shown != prev:
            n = mem["team_reads"] = mem.get("team_reads", 0) + 1
            return wait("選擇隊伍：讀現在是哪一隊") if n < 8 else stop("選擇隊伍：讀不到現在是哪一隊，不出擊")
    elif not team_matches(shown, tgt["team"]):
        return None                # 接著的 team_check 會再看一張、停
    pick, want = pol.get("mode") == "pick", pol.get("wanted") or {}
    if pick and not FR.bound(want):
        return stop(f"選擇隊伍：想要的果實還沒有綁定隊伍和第一位角色，不出擊。{FR.READ_TOP10}")
    if pick and not team_matches(shown, want["team"]):
        return stop(f"選擇隊伍：現在是「{shown}」，想要的果實是照{FR.who(want)} 設定的，不出擊。請換回那一隊，或重新讀取 TOP10、確認組合")
    face = TS.face(pol["png"](), pol.get("rect") or (0, 0, 1, 1), items) if pol.get("png") else ""
    if pick and not TS.same_face(face, want["face"]):
        n = mem["face_bad"] = mem.get("face_bad", 0) + 1
        return wait("選擇隊伍：核對第一位的頭像") if n < FACE_LOOKS else \
            stop(f"選擇隊伍：「{shown}」第一位和讀 TOP10 時的 {want['leader']} 看起來不是同一隻，不出擊。請換回來，或重新讀取 TOP10、確認組合")
    mem.pop("face_bad", None)
    _keep_team(tgt, pol, shown)
    pol["now"] = {"team": tgt["team"], "face": face}          # 出擊時寫進「果實還沒選完」的標記（FR.note_action）
    return None


def _temple_step(screen: str, items: List[Item], mem: Dict[str, Any]) -> Action:
    acc, tgt = mem["acc"], mem["acc"]["target"]
    pol = acc.get("fruit_policy")
    if pol and not mem.get("battled") and (pol.get("st") or {}).get("completed"):
        # 登入時補選上次沒選完的果實：選完了。已經達成或不可能達成就不用開打，其他的繼續打這一場（重新記這一場的果實）
        if screen in FR.MENU:
            got = FR.outcome(pol)
            a = _name_step(screen, items, mem) if got["goal"] or got["blocked"] else None
            if a:
                return a           # 不開打就要存回：先讓主迴圈核對主選單的暱稱
            pol["resumed"], pol["st"] = got, {}
            if got["goal"] or got["blocked"]:
                pol["no_battle"] = True
                return {"kind": "done", "why": "補選完上次的果實，不用再打"}
    if pol and not mem.get("battled") and screen in FR.MENU and (pol.get("st") or {}).get("phase") == "confirmed":
        if not pol["st"].get("restart"):
            return wait("補選上次的果實：已確認，再看幾張主選單")       # 停穩就算走完（FR.note_screen）
        return stop("補選上次的果實：按完確認又跳資料處理（或遊戲重開），不知道有沒有選成，不開打")
    if pol and FR.resume_prompt(screen, items):          # 接著就是果實頁
        bad = FR.note_prompt(mem)
        if bad:
            return stop(f"英雄果實的資料處理：「果實還沒選完」記不下來（{bad}），不點")
        b = ok_button(items)
        n = mem["fruit_again"] = mem.get("fruit_again", 0) + 1
        if n > 4:
            return stop("英雄果實的資料處理：按了 OK 還是一直跳出來")
        return tap(b, "上次的英雄果實還沒選完：OK，接著選") if b else wait("英雄果實的資料處理：等 OK")
    if screen in ("temple_list", "temple_excl"):
        if mem.get("defeated") and not mem.get("cleared"):
            return {"kind": "lost", "why": "打輸了，已撤退回選單（沒吃奇蹟罐、沒接關）"}
        if mem.get("cleared"):
            return {"kind": "done", "why": f"{tgt['name']} 打完回到選單"}
        return temple_list_step(items, mem, tgt) if screen == "temple_list" else temple_excl_step(items, mem)
    if screen == "quest_grid" and not mem.get("cleared") and not mem.get("defeated"):
        lab = next((i for i in items if norm(i["text"]) == "英雄神殿" and TEMPLE_GRID_Y[0] <= i["y"] <= TEMPLE_GRID_Y[1]), None)
        if not lab:
            n = mem["grid_nolabel"] = mem.get("grid_nolabel", 0) + 1
            return wait("冒險分類：等「英雄神殿」") if n < 4 else stop("冒險分類找不到「英雄神殿」")
        key = (round(lab["x"], 2), round(lab["y"], 2))
        prev, mem["grid_key"] = mem.get("grid_key"), key
        if key != prev:
            return wait("冒險分類：等畫面停穩")
        n = mem["hero_taps"] = mem.get("hero_taps", 0) + 1
        if n > TEMPLE_TAPS:
            return stop(f"冒險分類：點了 {TEMPLE_TAPS} 次英雄神殿都沒進去")
        return tap(lab, f"冒險分類：英雄神殿（第 {n} 次）")
    if screen == "team" and not mem.get("cleared") and not mem.get("defeated") and is_target_page(items, tgt):
        a = temple_team(items, mem)
        if a:
            return a
    return step(screen, items, mem)


class Temple:
    """play_stage 用的畫面模組（classify／step），神殿關卡才用；其他名稱照舊從這個模組拿。"""

    @staticmethod
    def classify(items: List[Item]) -> str:
        base = classify(items)
        return temple_screen(items) if base == "menu_other" else base

    step = staticmethod(temple_step)


TEMPLE = Temple()
