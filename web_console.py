import ast
import copy
import io
import json
import math
import os
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlencode, urlparse

from ms.battle import skills as SK          # 球能力代碼（關卡檔 route.skills；唯一的常數表）
from ms.core import phone_link as PL          # 主手機、iPad 的連接／關閉／續簽
from ms.battle import ss_mode as SSMODE     # 自動 SS 三段（off／stage1／stage2）的正規化
from ms.screens import fruit as FR          # 英雄果實：種類、等級、想要的組合、還沒選完的標記

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
# 資料（設定、關卡、遙測、截圖）預設跟程式放一起；測試時可用 MS_CONSOLE_DATA 指到另一個資料夾，不碰正式設定。
DATA_DIR = os.environ.get("MS_CONSOLE_DATA") or BASE_DIR
CONFIG_PATH = os.path.join(DATA_DIR, "config.json")
CAPTURES_DIR = os.path.join(DATA_DIR, ".debug_captures")
AVATARS_DIR = os.path.join(CAPTURES_DIR, "avatars")
LATEST_IMG_PATH = os.path.join(CAPTURES_DIR, "latest_board.png")
# 追憶書庫的腳本（farm_reizetsu）把決策畫面存在 assets/，其他腳本存在 .debug_captures/。
ALT_BOARD_PATHS = [os.path.join(DATA_DIR, "assets", "latest_board.png")]
TEAM_CHECK_IMG_PATH = os.path.join(CAPTURES_DIR, "current_team_check.png")
FALLBACK_IMG_PATH = os.path.join(CAPTURES_DIR, "deploy_373.png")

FARM_LOG_PATH = os.path.join(DATA_DIR, "farm.log")
CONTROL_PATH = os.path.join(DATA_DIR, "control.json")
CHOICE_PATH = os.path.join(DATA_DIR, "choice.json")
STAGES_DIR = os.path.join(DATA_DIR, "stages")
STATS_MEMORY_PATH = os.path.join(DATA_DIR, "stats_memory.json")
CREATE_STAGE_LOCK = threading.Lock()
ASSIST_STATE_PATH = os.path.join(DATA_DIR, "assist_state.json")
ASSIST_DECISION_PATH = os.path.join(DATA_DIR, "assist_decision.json")
ASSIST_DECISION_LOCK = threading.Lock()
# iPhone 鏡像 App 提供的即時畫面（只在本機、只在指揮艙需要時才啟動）。
FEED_URL = os.environ.get("MS_FEED_URL", "http://127.0.0.1:44330")

# Keys that belong to a stage preset; everything else in config.json is global.
STAGE_KEYS = ("quest_name", "quest_keywords", "difficulty", "priority_target_slot", "slot_duration_ms", "pull_duration_ms", "team_slots", "tab", "script", "helper_preferences",
              "library_mode", "library_filter_rarity", "library_filter_difficulty", "library_filter_reward",
              "library_filter_traps", "library_allow_traps", "library_check_traps")
# 戰鬥頁第五版（2026-11-29）：這些開關跟著關卡存（切關卡時存回舊關卡、載入新關卡；新關卡沒有就保留現在的值）
STAGE_SCOPED_TOGGLES = ("accept_extra_stage", "handle_ex", "enable_hp_minus_10", "helper_top_n", "top_n_helpers",
                        "allow_helper_refresh")
TUNABLE_STAGE_KEYS = ("priority_target_slot", "slot_duration_ms", "pull_duration_ms",
                      "library_mode", "library_filter_rarity", "library_filter_difficulty", "library_filter_reward",
                      "library_filter_traps", "library_allow_traps", "library_check_traps") + STAGE_SCOPED_TOGGLES
STAGE_IDENTITY_KEYS = ("stage", "script", "quest_name", "quest_keywords", "difficulty", "tab", "team_slots", "helper_preferences")


def _read_json(path: str) -> Dict[str, Any]:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _write_json(path: str, data: Dict[str, Any]) -> None:
    tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"      # 每個請求各用一個暫存檔：同時存同一個檔才不會互相搬走（2026-12-01 連續切換關卡出錯）
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def assist_state() -> Dict[str, Any]:
    try:
        state = _read_json(ASSIST_STATE_PATH)
    except FileNotFoundError:
        return {"status": "IDLE"}
    if not isinstance(state, dict):
        raise ValueError("協助狀態必須是 JSON 物件")
    return state


def assist_frame_path() -> Optional[str]:
    frame = assist_state().get("frame")
    if not isinstance(frame, str) or not frame or os.path.isabs(frame):
        return None
    root = os.path.realpath(DATA_DIR)
    path = os.path.realpath(os.path.join(root, frame))
    # realpath 同時擋掉 ../ 與指向專案外的符號連結。
    if os.path.commonpath([root, path]) != root or not path.lower().endswith(".png"):
        return None
    return path


def validate_assist_decision(data: Any, state: dict) -> str:
    if not isinstance(data, dict):
        return "決定必須是 JSON 物件"
    turn = data.get("turn")
    if type(turn) is not int or turn != state.get("turn"):
        return "回合已變更，請等候最新狀態後重試"
    action = data.get("action")
    if action not in ("fire", "skip_manual", "stop", "revive", "retreat"):
        return "不支援的操作"
    if action == "fire":
        deg = data.get("deg")
        if type(deg) not in (int, float) or abs(deg) > sys.float_info.max or not math.isfinite(deg):
            return "出手角度必須是有限數字"
    if action == "revive":
        used, limit = state.get("revives"), state.get("max_revives")
        if (state.get("status") != "ASK_REVIVE" or state.get("can_revive") is not True
                or type(used) is not int or type(limit) is not int or not 0 <= used < limit):
            return "目前不能吃奇蹟罐，或已達使用上限"
    if "ss" in data and type(data["ss"]) is not bool:
        return "大招設定必須是布林值"
    ball = data.get("ball")
    if ball is not None and (not isinstance(ball, list) or len(ball) != 2 or any(
            type(v) not in (int, float) or not 0 <= v <= 1 for v in ball)):
        return "球位置必須是兩個介於 0 到 1 的數字"
    if any(k in data and not isinstance(data[k], str) for k in ("tag", "note")):
        return "理由標籤與備註必須是文字"
    return ""


GENERIC_BANNER_WORDS = {"期間限定", "活動冒險", "合作活動", "出現中的冒險", "超究極", "激究極", "降臨中", "開放中"}


def validate_new_stage(data: dict, existing_ids: set) -> tuple[dict | None, str]:
    """驗證新增關卡並產生 preset，不讀寫檔案，也不修改輸入。"""
    if not isinstance(data, dict):
        return None, "關卡資料必須是 JSON 物件"
    stage_id = data.get("id")
    if not isinstance(stage_id, str) or not re.fullmatch(r"[a-z0-9_-]{2,32}", stage_id):
        return None, "關卡代號須為 2–32 個小寫英文字母、數字、底線或連字號"
    if stage_id in existing_ids:
        return None, "關卡代號已存在，請使用其他代號"
    name = data.get("quest_name")
    if not isinstance(name, str) or not 2 <= len(name.strip()) <= 40:
        return None, "顯示名稱去除頭尾空白後須為 2–40 字"
    keywords = data.get("quest_keywords")
    if not isinstance(keywords, list) or not all(isinstance(k, str) for k in keywords):
        return None, "橫幅關鍵字必須是字串清單"
    keywords = list(dict.fromkeys(k.strip() for k in keywords if k.strip()))
    if not keywords or any(len(k) < 3 for k in keywords):
        return None, "請至少填寫一個橫幅關鍵字，每個至少 3 字"
    # 每張橫幅都有的字會讓腳本點錯關；含「獎勵」的關卡依規定不准自動刷。
    generic = [k for k in keywords if k in GENERIC_BANNER_WORDS]
    if generic:
        return None, f"「{generic[0]}」每張橫幅都有，會點錯關，請改填關卡名稱"
    if any("獎勵" in k for k in keywords):
        return None, "獎勵關卡不能自動刷"
    title_kw = data.get("title_kw")
    if not isinstance(title_kw, str) or not 2 <= len(title_kw.strip()) <= 20:
        return None, "請填幫手／隊伍頁標題列的字（2–20 字，例如「-魔王-」就填 魔王）"
    if "獎勵" in title_kw:
        return None, "獎勵關卡不能自動刷"
    difficulty = data.get("difficulty")
    if difficulty not in ("究極", "極", "超究極", "激究極", "爆絕", "轟絕", "黎絕", "上級", "中級"):
        return None, "請選擇清單中的難度"
    notes = data.get("notes", "")
    if not isinstance(notes, str) or len(notes) > 200:
        return None, "備註必須是字串，最多 200 字"
    return {
        "id": stage_id,
        "quest_name": name.strip(),
        # 2026-11-29：新增的關卡一律走統一引擎（farm_event.py，四台都能跑）；只會從「冒險 → 活動冒險」清單找
        "engine": "unified",
        "scenario": "farm",
        "difficulty": difficulty,
        "nav": {"source": "event", "list_kw": keywords, "title_kw": title_kw.strip()},
        "aim": "ally", "aim_slot": 3, "lucifer_slots": [], "shot_ms": 440, "ss": True,
        "notes": notes,
    }, ""


def validate_stage_aim(data: Any) -> Tuple[Optional[Dict[str, Any]], str]:
    """/api/stage_aim：統一引擎關卡的打法設定（寫回 stages/<id>.json）。"""
    if not isinstance(data, dict):
        return None, "資料格式不對"
    out: Dict[str, Any] = {}
    if "aim" in data:
        if data["aim"] not in ("ally", "slot", "lucifer", "route", "combo", "smart"):      # 和 tactics.AIMS 相同（有測試）；輪流角度已移除
            return None, "不認得的瞄準方式"
        out["aim"] = data["aim"]
    if "route" in data:
        # 只帶要改的鍵（focus／kinds／skills 任選）；存檔時和檔案裡原本的 route 合併（merge_route），沒帶的鍵（例如 skills）不會被洗掉
        rt = data["route"]
        if not isinstance(rt, dict) or not rt or set(rt) - {"focus", "kinds", "skills"}:
            return None, "打法只能改 打法重點、球型、球的能力"
        r_out: Dict[str, Any] = {}
        if "focus" in rt:
            if rt["focus"] not in ("enemy", "balance", "ally"):
                return None, "打法重點要是 打敵人、平衡、撞隊友"
            r_out["focus"] = rt["focus"]
        if "kinds" in rt:
            if not isinstance(rt["kinds"], list) or len(rt["kinds"]) != 4 or any(k not in ("pierce", "bounce", "") for k in rt["kinds"]):
                return None, "球型要有 4 個，每個是 貫通、反射 或 不確定"
            r_out["kinds"] = rt["kinds"]
        if "skills" in rt:
            sk = rt["skills"]
            # 形狀不對（不是 4 格以內的清單、某格不是清單）直接拒絕：normalize_slots 會把它當成四格都沒有能力，等於默默洗掉
            if not isinstance(sk, list) or len(sk) > SK.SLOTS or any(not isinstance(x, list) for x in sk):
                return None, "球的能力要是 4 格清單（第 1～4 顆各一個清單）"
            r_out["skills"] = SK.normalize_slots(sk)          # 認不得的代碼丟掉（skills.normalize 寫一次警告）
        out["route"] = r_out
    if "aim_slot" in data:
        if data["aim_slot"] not in (1, 2, 3, 4):
            return None, "指定格要是 1～4"
        out["aim_slot"] = data["aim_slot"]
    if "lucifer_slots" in data:
        ls = data["lucifer_slots"]
        if not isinstance(ls, list) or any(x not in (1, 2, 3, 4) for x in ls):
            return None, "路西法的格子要是 1～4"
        out["lucifer_slots"] = sorted(set(ls))
    if "shot_ms" in data:
        if not isinstance(data["shot_ms"], int) or isinstance(data["shot_ms"], bool) or not 100 <= data["shot_ms"] <= 900:
            return None, "聚能時間要在 100～900 ms"
        out["shot_ms"] = data["shot_ms"]
    if "ss" in data:
        mode = SSMODE.parse(data["ss"])
        if mode is None:
            return None, "自動 SS 要是 不放、1 段就放、等 2 段"
        out["ss"] = SSMODE.to_field(mode)          # 存檔一律 false／true／"stage2"（舊程式 bool() 讀得懂；"off" 字串絕不寫進檔案）
    if "items" in data:
        it = data["items"]
        if not isinstance(it, dict) or set(it) - {"chest", "hp10"} or any(not isinstance(v, bool) for v in it.values()):
            return None, "出擊道具只有 寶箱+2、HP−10%，要是開或關"
        out["items"] = it
    if "team" in data:
        if not isinstance(data["team"], str) or len(data["team"].strip()) > 12 or re.search(r"[\r\n]", data["team"]):
            return None, "指定隊伍要是 12 個字以內的名稱（留空＝不檢查）"
        out["team"] = data["team"].strip()
    return (out, "") if out else (None, "沒有要改的設定")


# ---------------------------------------------------------------------------
# 腳本能力：掃描腳本原始碼，找出它「真的會讀」哪些設定，指揮艙只顯示這些。
# ---------------------------------------------------------------------------
KNOB_KEYS = (
    # 只列介面上真的有控制項的鍵（拉射、節奏等校正值留在 config.json，不放介面）
    "enable_extra_chest", "allow_stamina_cans", "allow_helper_cans", "enable_hp_minus_10",
    "accept_extra_stage", "handle_ex", "allow_helper_refresh", "helper_top_n", "top_n_helpers",
    "auto_strike_shot", "board_capture", "slot_duration_ms", "pull_duration_ms",
    "priority_target_slot", "library_mode", "library_filter_difficulty",
    "library_filter_traps", "library_allow_traps", "library_check_traps",
)
ARCHIVED_SCRIPTS = {"farm_fight.py", "farm_asagiri.py"}   # 關卡已結束（AGENTS.md 第 2 節）
_CAPS_CACHE: Dict[str, Any] = {}


def _module_index(tree: ast.AST) -> Dict[str, Dict[str, set]]:
    """函式名 → {常數字串, 參照到的名稱}，用來追蹤「腳本呼叫的共用函式又讀了什麼設定」。"""
    idx: Dict[str, Dict[str, set]] = {}
    for node in getattr(tree, "body", []):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            consts, names = set(), set()
            for n in ast.walk(node):
                if isinstance(n, ast.Constant) and isinstance(n.value, str):
                    consts.add(n.value)
                elif isinstance(n, ast.Name):
                    names.add(n.id)
                elif isinstance(n, ast.Attribute):
                    names.add(n.attr)
            idx[node.name] = {"consts": consts, "names": names}
    return idx


def script_caps(script: Optional[str]) -> Dict[str, Any]:
    """{"keys": [...], "semi": bool, "stats": bool, "luck": bool}；找不到腳本就是全部 False。"""
    empty = {"keys": [], "semi": False, "stats": False, "luck": False, "exists": False}
    if not script:
        return empty
    path = os.path.join(BASE_DIR, os.path.basename(script))
    if not os.path.isfile(path):
        return empty
    mtime = os.path.getmtime(path)
    hit = _CAPS_CACHE.get(path)
    base373 = os.path.join(BASE_DIR, "farm_373.py")
    m373 = os.path.getmtime(base373) if os.path.isfile(base373) else 0
    if hit and hit["mtime"] == (mtime, m373):
        return hit["caps"]
    try:
        with open(path, "r", encoding="utf-8") as f:
            text = f.read()
        tree = ast.parse(text)
        consts = {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
        names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} | {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
        # 腳本從 farm_373 借來的函式（from farm_373 import x / F.x）也要算進去。
        borrowed = set()
        aliases = set()
        for n in ast.walk(tree):
            if isinstance(n, ast.ImportFrom) and n.module == "farm_373":
                borrowed |= {a.name for a in n.names}
            elif isinstance(n, ast.Import):
                for a in n.names:
                    if a.name == "farm_373":
                        aliases.add(a.asname or a.name)
        for n in ast.walk(tree):
            if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id in aliases:
                borrowed.add(n.attr)
        if borrowed and os.path.basename(path) != "farm_373.py" and os.path.isfile(base373):
            with open(base373, "r", encoding="utf-8") as f:
                idx = _module_index(ast.parse(f.read()))
            seen, todo = set(), list(borrowed)
            while todo:
                name = todo.pop()
                if name in seen or name not in idx:
                    continue
                seen.add(name)
                consts |= idx[name]["consts"]
                names |= idx[name]["names"]
                todo.extend(idx[name]["names"] & set(idx))
        keys = [k for k in KNOB_KEYS if k in consts]
        # 統計與運氣：看「這支腳本寫進遙測的 SESSION」有沒有那個欄位。借來的函式更新的是 farm_373 自己的 SESSION，
        # 只有腳本沿用 farm_373 的 SESSION（例如追憶書庫）時才算。
        own = None
        for n in tree.body:
            if isinstance(n, (ast.Assign, ast.AnnAssign)):
                tg = n.targets[0] if isinstance(n, ast.Assign) else n.target
                if isinstance(tg, ast.Name) and tg.id == "SESSION" and isinstance(n.value, ast.Dict):
                    own = {k.value for k in n.value.keys if isinstance(k, ast.Constant)}
        reads_luck = bool({"parse_current_luck", "parse_banner_luck"} & names)
        caps = {
            "exists": True,
            "keys": keys,
            "semi": "read_control" in names,
            "stats": ("runs_done" in own) if own is not None else "runs_done" in consts,
            "luck": ("luck" in own and reads_luck) if own is not None else reads_luck,
        }
    except Exception:
        caps = dict(empty)
    _CAPS_CACHE[path] = {"mtime": (mtime, m373), "caps": caps}
    return caps


def stage_script(stage_id: str, preset: Dict[str, Any]) -> Optional[str]:
    return preset.get("script") or ("farm_fight.py" if stage_id == "fight" else None)


def stage_group(script: Optional[str], preset: Dict[str, Any]) -> str:
    if not script or not os.path.isfile(os.path.join(BASE_DIR, os.path.basename(script))):
        return "nodata"        # 只有資料卡、沒有腳本：不能執行
    if script in ARCHIVED_SCRIPTS or preset.get("status") == "archived":
        return "archived"
    if script == "farm_373.py":
        return "generic"
    if script == "farm_library.py":
        return "library"
    return "custom"


# 2026-12-01 停用全自動的舊腳本：還有沒依據的出手（固定角度、左右交替、用預設或舊的球位置）。
# 使用者規定每一發都要有依據，指揮艙不能再開這些；照攻略移到新引擎（tactics.py）、實測過才會再開放。
UNGROUNDED = {
    "farm_reizetsu.py": "每一發都是固定角度輪流，不看敵人",
    "farm_zen.py": "有固定角度，球的位置可能是舊的",
    "farm_fujin.py": "上半場固定打側牆，球的位置可能是舊的",
    "farm_fight.py": "關卡已結束，而且有固定角度",
    "farm_asagiri.py": "關卡已結束，而且有固定角度",
    "farm_373.py": "找不到球時會用預設或舊的位置",
    "farm_library.py": "找不到球時會用預設或舊的位置",
}


# 舊引擎可以從指揮艙開始的腳本。目前沒有：全部都有沒依據的出手。重寫、實測過才加進來（只放行清單上的，不是只擋清單上的）
LEGACY_OK: Tuple[str, ...] = ()


def blocked_reason(script: Optional[str]) -> str:
    """這支腳本為什麼不能開始；可以開始就回空字串。"""
    name = os.path.basename(script or "")
    if not name or (name in LEGACY_OK and name not in UNGROUNDED):
        return ""
    return f"已停用：{UNGROUNDED.get(name, '還沒確認每一發都有依據')}。要等改用新的出手規則、實測過才會開放"


# 戰鬥頁第五版的情境：farm 周回／hard 高難／semi 半自動／sweep 書庫掃蕩
SCEN_BY_SCRIPT = {"farm_373.py": "farm", "farm_library.py": "sweep", "farm_zen.py": "hard", "farm_fujin.py": "hard",
                  "farm_reizetsu.py": "hard", "farm_fight.py": "hard"}
SRC_GROUP = {"farm_373.py": "活動冒險（主手機）", "farm_library.py": "追憶書庫", "farm_zen.py": "追憶書庫（專用腳本）",
             "farm_fujin.py": "專用腳本", "farm_reizetsu.py": "專用腳本"}
BATTLE_DEVICES = ("iphone8", "iphonexs", "main16pm", "ipad")    # 2026-12-16 iPhone XS 取代 iPhone 7
LIB_DEVICES = ("main16pm", "iphone8", "ipad", "iphonexs")        # 和 library_screens.DEVICES 一樣（tools/test_library_unified_nav.py 核對）：每種書庫模式都能跑的裝置
# 只開無陷阱掃蕩的裝置（library_screens.NOTRAP_ONLY_DEVICES，現在沒有）：照這一關目前的設定算（lib_devices）


def lib_devices(sid: str) -> Tuple[str, ...]:
    """書庫關這一刻可以用的裝置（照關卡檔＋config.json 書庫卡片的設定；讀不到就只給 LIB_DEVICES）。"""
    try:
        import event_screens
        import library_screens
        return tuple(library_screens.devices_for(event_screens.STAGES[sid]))
    except Exception:
        return LIB_DEVICES


def lib_account_refusal(dev: str, plan: List[str], account: str) -> str:
    """計畫裡有書庫關不准這個帳號跑（重打、XS 換隊只限 A28）就回原因；可以回空字串。讀不到設定時交給 farm_event 擋。"""
    try:
        import event_screens
        import library_screens
        for sid in (x.split(":")[0] for x in plan):
            if unified_source(sid) == "library_sweep":
                why = library_screens.account_refusal(dev, event_screens.STAGES[sid], account)
                if why:
                    return why
    except Exception:
        pass
    return ""


def stage_scenario(script: Optional[str], preset: Dict[str, Any]) -> str:
    """stage 檔有 scenario 就用它，否則照腳本推；沒有腳本的回空字串（不列在任何情境）。"""
    if preset.get("scenario") in ("farm", "hard", "semi", "sweep"):
        return preset["scenario"]
    return SCEN_BY_SCRIPT.get(os.path.basename(script or ""), "hard" if script else "")


def guide_of(preset: Dict[str, Any]) -> Dict[str, Any]:
    """高難卡用的唯讀攻略摘要：陷阱、隊伍分工、規則；都沒有就回備註。"""
    gim = preset.get("gimmicks") if isinstance(preset.get("gimmicks"), dict) else {}
    tac = preset.get("tactics") if isinstance(preset.get("tactics"), dict) else {}
    rules: List[str] = []
    for k, v in tac.items():
        if isinstance(v, list):
            rules += [str(x) for x in v]
        elif isinstance(v, str) and k != "notes":
            rules.append(v)
    team = [{"slot": k, "name": (v or {}).get("name", ""), "role": (v or {}).get("role", "")}
            for k, v in sorted((preset.get("team_slots") or {}).items()) if isinstance(v, dict) and v.get("role")]
    return {"gimmicks": [[k, str(v)] for k, v in gim.items()], "rules": rules, "team": team,
            "notes": tac.get("notes") or preset.get("notes") or ""}


def stage_ended(d: Dict[str, Any], now: Any = None) -> bool:
    """關卡檔的 "ended"：true＝活動已結束；"YYYY-MM-DD HH:MM"（台灣時間）＝到這個時間結束。指揮艙不列、不准開始，檔案留著給分析用。"""
    import datetime as _dt
    v = d.get("ended")
    if v is True:
        return True
    if not isinstance(v, str) or not v.strip():
        return False
    tw = _dt.timezone(_dt.timedelta(hours=8))
    try:
        end = _dt.datetime.strptime(v.strip(), "%Y-%m-%d %H:%M").replace(tzinfo=tw)
    except ValueError:
        return False
    return (now or _dt.datetime.now(tw)) >= end


def stage_file(sid: str) -> Dict[str, Any]:
    path = os.path.join(STAGES_DIR, f"{os.path.basename(sid)}.json")
    try:
        return _read_json(path) if os.path.isfile(path) else {}
    except Exception:
        return {}


def event_stage_list() -> list:
    """活動冒險（farm_event.py，四台都能跑）的關卡，代號 event:<id>，不寫進 config.json。"""
    out = []
    for sid, name in event_stages():
        source = unified_source(sid)
        lib, temple = source == "library_sweep", source == "temple"
        out.append({"id": f"event:{sid}", "name": name, "notes": unified_notes(sid), "script": "farm_event.py", "group": "event", "difficulty": "",
                    "ended": stage_ended(stage_file(sid)),
                    "caps": {"keys": list(LIBRARY_KEYS) if lib else [], "semi": False, "stats": False, "luck": False, "exists": True},
                    "scenario": "sweep" if lib else "farm", "engine": "event", "source": source,
                    # 書庫、神殿只開放量過畫面位置的裝置
                    "devices": list(lib_devices(sid)) if lib else [d for d in BATTLE_DEVICES if d in FR.FRUIT_DEVICES] if temple else list(BATTLE_DEVICES),
                    "src_group": "追憶書庫" if lib else "英雄神殿" if temple else "活動冒險", "guide": unified_guide(sid), "unified": unified_settings(sid)})
    return out


LIBRARY_KEYS = ("library_filter_traps", "library_allow_traps", "library_check_traps")


def unified_notes(sid: str) -> str:
    try:
        import event_screens
        return event_screens.STAGES[sid].get("notes") or ""
    except Exception:
        return ""


def unified_guide(sid: str) -> Optional[Dict[str, Any]]:
    """統一引擎關卡的攻略：陷阱與需要的能力、打法、推薦角色、來源。關卡檔裡沒寫就回 None。"""
    path = os.path.join(STAGES_DIR, f"{os.path.basename(sid)}.json")
    d = _read_json(path) if os.path.isfile(path) else {}
    g = d.get("guide") if isinstance(d.get("guide"), dict) else None
    if not g:
        return None
    txt = lambda k: [str(x) for x in g.get(k) or [] if isinstance(x, (str, int, float))]
    return {"gimmicks": [[str(k), str(v)] for k, v in (g.get("gimmicks") or {}).items()], "rules": txt("rules"),
            "units": txt("units"), "source": str(g.get("source") or ""),
            "boss": os.path.isfile(os.path.join(BASE_DIR, "assets", "boss", os.path.basename(sid) + ".npz"))}


def unified_source(sid: str) -> str:
    try:
        import event_screens
        return event_screens.STAGES[sid]["source"]
    except Exception:
        return "event"


def merge_route(old: Any, patch: Dict[str, Any]) -> Dict[str, Any]:
    """/api/stage_aim 的 route：只蓋掉這次帶來的鍵，其他（skills、之後新增的鍵）照舊保留。"""
    out = dict(old) if isinstance(old, dict) else {}
    out.update(patch)
    return out


def unified_settings(sid: str) -> Dict[str, Any]:
    try:
        import event_screens
        d = event_screens.STAGES[sid]
        out = {k: d[k] for k in ("aim", "aim_slot", "lucifer_slots", "shot_ms", "ss", "team", "items", "stamina_cans", "route")}
    except Exception:
        return {}
    # 自動 SS 三段、球的能力：直接看關卡檔原文（event.load_stage 把 ss 轉成 bool，看不出 stage2）
    try:
        raw = _read_json(os.path.join(STAGES_DIR, f"{os.path.basename(sid)}.json"))
    except (OSError, ValueError):
        raw = {}
    out["ss_mode"] = SSMODE.from_config(raw)
    rt = raw.get("route") if isinstance(raw, dict) else None
    route = dict(out.get("route") or {})
    route["skills"] = SK.normalize_slots((rt or {}).get("skills") if isinstance(rt, dict) else None)
    out["route"] = route
    return out


def list_stages() -> list:
    out = []
    if os.path.isdir(STAGES_DIR):
        for fname in sorted(os.listdir(STAGES_DIR)):
            if fname.endswith(".json"):
                try:
                    s = _read_json(os.path.join(STAGES_DIR, fname))
                    sid = fname[:-5]
                    if s.get("engine") == "unified":
                        continue          # 統一引擎的關卡由 event_stage_list() 列（代號 event:<id>），不走 config.json
                    script = stage_script(sid, s)
                    group = stage_group(script, s)
                    base = os.path.basename(script or "")
                    out.append({
                        "id": sid, "name": s.get("quest_name", sid), "notes": s.get("notes", ""),
                        "script": script, "group": group,
                        "difficulty": s.get("difficulty", ""), "caps": script_caps(script),
                        "scenario": stage_scenario(script, s) if group != "nodata" else "",
                        "engine": "legacy", "devices": ["main16pm"],
                        "src_group": "已結束" if group == "archived" else SRC_GROUP.get(base, "其他"),
                        "guide": guide_of(s), "blocked": blocked_reason(script), "ended": stage_ended(s),
                    })
                except Exception:
                    pass
    return event_stage_list() + out


def clear_avatars() -> None:
    if os.path.isdir(AVATARS_DIR):
        for f in os.listdir(AVATARS_DIR):
            if f.startswith("slot_") and f.endswith(".png"):
                try:
                    os.remove(os.path.join(AVATARS_DIR, f))
                except OSError:
                    pass


_switch_lock = threading.Lock()


def switch_stage(stage_id: str) -> Dict[str, Any]:
    """一次只切換一個關卡：兩個請求同時進來時，設定才不會混在一起。"""
    with _switch_lock:
        return _switch_stage(stage_id)


def _switch_stage(stage_id: str) -> Dict[str, Any]:
    """Save the current stage's tuned values back to its preset, then load the new preset into config.json."""
    cfg = _read_json(CONFIG_PATH) if os.path.isfile(CONFIG_PATH) else {}
    cur = cfg.get("stage")
    # Save back even when reloading the same stage, or the console's changes are lost.
    if cur and os.path.isfile(os.path.join(STAGES_DIR, f"{cur}.json")):
        preset = _read_json(os.path.join(STAGES_DIR, f"{cur}.json"))
        preset.update({k: cfg[k] for k in TUNABLE_STAGE_KEYS if k in cfg})
        _write_json(os.path.join(STAGES_DIR, f"{cur}.json"), preset)
    new = _read_json(os.path.join(STAGES_DIR, f"{stage_id}.json"))
    for k in STAGE_KEYS:
        cfg.pop(k, None)
    cfg.update({k: new[k] for k in STAGE_KEYS if k in new})
    cfg.update({k: new[k] for k in STAGE_SCOPED_TOGGLES if k in new})   # 沒有的保留現在的值（不刪）
    # 沒有腳本的關卡（只有資料卡）不再偷偷退回 farm_373.py；開始時會被擋下。
    cfg["script"] = stage_script(stage_id, new)
    cfg["stage"] = stage_id
    _write_json(CONFIG_PATH, cfg)
    if cur != stage_id:
        clear_avatars()     # 換關卡就換隊伍；舊頭像不能留著誤導
    return cfg


# ---------- 啟動腳本用的環境變數（2026-12-22：使用者不在家時 iPad 不准釋放、不准自動重連） ----------
IPHONE_USE_CLI = os.path.expanduser("~/.local/bin/iphone-use")      # 寫完整路徑：LaunchAgent 的 PATH 沒有 ~/.local/bin
IPAD_OWNERS = re.compile(r"mcp-[0-9]+|ms-bond")       # 可以沿用的 iPad 擁有者：Claude 主對話（mcp-<數字>）、我們的腳本
START_LOCK = threading.Lock()         # 查 iPad 狀態要一點時間：連按兩下「開始」要排隊，第二次才看得到第一次已經在跑


def phone_state(instance: str) -> Optional[Dict[str, Any]]:
    """唯讀查 iphone-use 的狀態（不連線、不重連）。讀不到回 None。手機不能操作時結束碼不是 0，但 JSON 照樣有：只看輸出。"""
    env = {k: v for k, v in os.environ.items() if k not in ("IPHONE_USE_INSTANCE", "IPHONE_USE_OWNER")}
    if instance != "default":
        env["IPHONE_USE_INSTANCE"] = instance
    try:
        st = json.loads(subprocess.run([IPHONE_USE_CLI, "status", "--json"], capture_output=True, text=True, timeout=3, env=env).stdout)
    except Exception:  # noqa: BLE001  沒有這個程式、逾時、輸出不是 JSON：都是查不到
        return None
    if not isinstance(st, dict) or not isinstance(st.get("drivable"), bool):
        return None
    st["locked"] = bool(st.get("locked") or st.get("runner_locked"))      # 指令列版叫 runner_locked，MCP 版叫 locked
    return st


def phone_offline(st: Dict[str, Any]) -> bool:
    """確定連不到這台。已釋放是正常狀態（screen_state 也會寫 offline），不算。"""
    return st.get("setup_blocked_on") == "not_connected" or st.get("device_state") == "offline"


def ipad_blocked(st: Optional[Dict[str, Any]]) -> str:
    """iPad 現在不能操作的原因；可以操作回 ''。能不能操作和腳本用同一個判斷（ms.core.devices.kept_state），另外鎖著也不開始。"""
    if st is None:
        return "查不到 iPad 的狀態（iphone-use 沒有回應），這次沒有開始；稍後再按一次"
    from ms.core.devices import kept_state
    why = str(st.get("setup_blocked_on") or "")
    if kept_state(st) == "ok" and not st["locked"]:      # 可以操作時，setup_phase／setup_blocked_on 可能是上次留下的，不看
        return ""
    if st["locked"] or st.get("setup_phase") == "lock-wait" or why in ("locked", "locked_after_restart", "needs_passcode_on_phone"):
        return "iPad 鎖著或要輸入密碼，這次沒有開始；先在 iPad 上解鎖"
    if phone_offline(st):
        return "iPad 離線（Mac 連不到），這次沒有開始；先接上線並解鎖"
    if why:
        return "iPad 現在不能操作（連線設定有問題，要在 iPad 上處理），這次沒有開始"
    if st.get("reconnecting") or st.get("warming"):
        return "iPad 還在連線中，這次沒有開始；等連好再按一次"
    if kept_state(st) == "stop":
        return "iPad 已釋放，這次沒有開始；人在 iPad 旁邊時，先按 iPad 的「連接」"
    return "iPad 暫時讀不到畫面、不能操作，這次沒有開始；等幾秒再按一次"


class NeedMain(Exception):
    """這個任務要用主手機，要先連接（按開始視同要連接一次）。"""


_main_ready = threading.local()       # ok＝這個請求已經把主手機連好了


def launch_env(devs: List[str]) -> Tuple[Optional[Dict[str, str]], str]:
    """啟動腳本要帶的環境變數 → (env, 不能開始的原因)；devs＝這次會用到的裝置。啟動腳本都要用這個。
    一律帶 MS_KEEP_IPAD=1（只影響 iPad）。IPHONE_USE_OWNER 只有用到 iPad、而且有人握著（租約還有效）時才帶，讓腳本沿用同一個擁有者；
    只用主手機的任務帶 ms-bond：按「連接」時就是用它，代打、舊刷關腳本直接用 iPhoneClient()，不帶的話擁有者不同會被擋。
    用到主手機、這個請求還沒連過 → 丟 NeedMain：do_POST 先連主手機，連上了再重跑一次。
    只沿用認得的擁有者（IPAD_OWNERS）；別人握著就不開始。擁有者不是秘密，腳本自己會把它寫進日誌（ms.core.devices）。"""
    env = {**os.environ, "MS_KEEP_IPAD": "1"}
    env.pop("IPHONE_USE_OWNER", None)
    if "ipad" in devs:
        st = phone_state("ipad")
        why = ipad_blocked(st)
        if why:
            return None, why
        owner, left = (st or {}).get("owner"), (st or {}).get("owner_lease_remaining_secs")
        if isinstance(owner, str) and owner.strip() and type(left) in (int, float) and left > 0:
            if not IPAD_OWNERS.fullmatch(owner):
                return None, "iPad 正被別的工作階段使用，這次沒有開始；等對方用完再按"
            env["IPHONE_USE_OWNER"] = owner
    if PL.MAIN in devs:
        if not getattr(_main_ready, "ok", False):
            raise NeedMain()
        if "ipad" not in devs:
            env["IPHONE_USE_OWNER"] = PL.OWNER
    return env, ""


def main_for_bond(users: Dict[str, str]) -> str:
    """刷羈絆沒有主手機也能刷（2026-12-22）：確定用不到主手機時先說一聲，不擋。實際有沒有主帳看 bond_status.json 的 with_main。
    要不要主帳只看使用者有沒有按「連接」（PL.intent）：剛好能操作也不自己拿來用。"""
    if PL.MAIN in users:
        return f"主手機正在跑{users[PL.MAIN]}，這輪可能沒有主帳，其他裝置照常刷"
    if not PL.intent(PL.MAIN):
        return "主手機沒有連接，這輪沒有主帳；要主帳先按連接主手機"
    st = phone_state("default")
    return "主手機離線，這輪可能沒有主帳，其他裝置照常刷" if st and not st["drivable"] and phone_offline(st) else ""


# ---------- 主手機、iPad 的連接／關閉（ms/core/phone_link.py；2026-12-22） ----------
PHONE_LOG = os.path.join(DATA_DIR, "phone_link.log")
PHONE_LOCK, PHONE_READ = threading.Lock(), threading.Lock()
PHONE_JOBS: Dict[str, str] = {}                     # {裝置: 正在做什麼}：連接、續簽、關閉同時只做一件
PHONE_LAST: Dict[str, Dict[str, Any]] = {}          # {裝置: 最近一次的結果 {ok, msg}}；按下一次才清掉
_phones_cache: Dict[str, Any] = {"t": 0.0, "data": {}}
WATCH_SECS = 5.0


def phone_log(msg: str) -> None:
    with open(PHONE_LOG, "a", encoding="utf-8") as f:
        f.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}\n")


def phones_state() -> Dict[str, Any]:
    """兩台的狀態（留 2 秒：每個分頁都會問）。只讀狀態，不碰手機。"""
    with PHONE_READ:                                 # 查狀態可能要幾秒：不佔 PHONE_LOCK，按鈕才不會卡住
        if time.time() - _phones_cache["t"] > 2:
            _phones_cache["t"] = time.time()         # 先記時間：查的途中有人按按鈕（t 設回 0）下次就會再查
            _phones_cache["data"] = {n: PL.status(n) for n in PL.DEVICES}
    with PHONE_LOCK:
        return {n: {**s, "job": PHONE_JOBS.get(n, ""), "last": PHONE_LAST.get(n)} for n, s in _phones_cache["data"].items()}


def phone_begin(name: str, what: str) -> str:
    """要開始連接／續簽／關閉：同一台已經在做就回原因。關閉可以打斷連接。"""
    with PHONE_LOCK:
        now = PHONE_JOBS.get(name)
        if now and not (what == "關閉" and now != "關閉"):
            return f"{DEV_LABEL[name]}正在{now}，等它好"
        PHONE_JOBS[name] = what
        PHONE_LAST.pop(name, None)
        _phones_cache["t"] = 0.0
        return ""


def phone_end(name: str, what: str, ok: bool, msg: str) -> None:
    with PHONE_LOCK:
        if PHONE_JOBS.get(name) == what:             # 連接途中被「關閉」接手：結果看關閉的
            PHONE_JOBS.pop(name)
            PHONE_LAST[name] = {"ok": ok, "msg": msg}
        _phones_cache["t"] = 0.0


def phone_do(name: str, what: str, fn: Callable[[], Tuple[bool, str]]) -> Tuple[bool, str]:
    """做完並記下結果（呼叫前要先 phone_begin）。"""
    ok, msg = False, f"{what}時出錯"
    try:
        ok, msg = fn()
    except Exception as e:  # noqa: BLE001
        phone_log(f"[{name}] {what}出錯：{type(e).__name__}: {e}")
    finally:
        phone_end(name, what, ok, msg)
    return ok, msg


def phone_action(what: str, data: Dict[str, Any]) -> Dict[str, Any]:
    """連接／續簽／關閉按鈕。連接、續簽在背景跑（頁面看 /api/phones）；ask＝要使用者再按一次確認。"""
    name = data.get("name")
    if name not in PL.DEVICES:
        return {"ok": False, "msg": "沒有這台裝置"}
    since = PL.ticket(name)                          # 按下當下：之後有人按關閉，這次連接就作廢
    label, use = DEV_LABEL[name], device_users().get(name)
    sure = data.get("confirm") is True
    if what == "關閉":
        ask = [f"正在跑{use}，關閉會中斷"] if use else []
        if not sure and not use and PL.holder(name):
            ask.append("別的工作階段（例如 Claude）正在用，關閉會中斷")
        if name == "ipad":
            ask.append("下次連接要在 iPad 輸入密碼")
        if ask and not sure:
            return {"ok": False, "ask": "；".join(ask)}
        err = phone_begin(name, what)
        if err:
            return {"ok": False, "msg": err}
        ok, msg = phone_do(name, what, lambda: PL.disconnect(name, confirm=sure, log=phone_log))
        return {"ok": ok, "msg": msg}
    if use:
        return {"ok": False, "msg": f"{label}正在跑{use}，等它結束再{what}"}
    if what == "續簽" and not sure:
        return {"ok": False, "ask": "續簽會先斷線，要在手機旁輸入密碼"}
    err = phone_begin(name, what)
    if err:
        return {"ok": False, "msg": err}
    fn = PL.renew if what == "續簽" else PL.connect
    threading.Thread(target=phone_do, args=(name, what, lambda: fn(name, log=phone_log, since=since)), name=f"phone-{name}", daemon=True).start()
    return {"ok": True, "msg": f"{label}{what}中，請看著手機解鎖"}


def connect_main_for(seen: Dict[str, int], kinds: Tuple[str, ...]) -> str:
    """只有主手機連好才能開始的任務：先連（可能要一兩分鐘）。連上回 ''，不然回原因。途中按停止就不連了。"""
    since = PL.ticket(PL.MAIN)
    stopped = lambda: any(STOPS.get(k, 0) != seen.get(k, 0) for k in kinds)
    err = phone_begin(PL.MAIN, "連接")
    if err:
        return err + "再開始"
    ok, msg = phone_do(PL.MAIN, "連接", lambda: PL.connect(PL.MAIN, log=phone_log, cancel=stopped, since=since))
    return "" if ok else STOPPED_MSG if stopped() else f"主手機沒有連上，這次沒有開始：{msg}"


def housekeeping() -> None:
    """背景雜事，每分鐘看一次：每天一份本機備份（ms/core/backup.py；今天做過就馬上回來，不碰手機，失敗只寫它自己的日誌）。"""
    from ms.core import backup
    while True:
        backup.run_if_due()
        time.sleep(60)


def watch_phones() -> None:
    """看守：主手機連上後被強制關閉、拔線、或腳本用完放開 → 關掉自動重連（規則在 PL.watch_once）。"""
    mem: Dict[str, float] = {}
    while True:
        time.sleep(WATCH_SECS)
        try:
            why = "" if PHONE_JOBS.get(PL.MAIN) else PL.watch_once(mem, phone_log)
            if why:
                phone_log(f"[{PL.MAIN}] {why}")
                with PHONE_LOCK:
                    PHONE_LAST.pop(PL.MAIN, None)
                    _phones_cache["t"] = 0.0
        except Exception as e:  # noqa: BLE001  看守不能因為一次讀檔失敗就停掉
            phone_log(f"看守出錯：{type(e).__name__}: {e}")


def smalls_blocked(smalls: List[str], users: Dict[str, str]) -> str:
    """刷羈絆的小帳手機全部不能用（被佔用、沒接 USB、已退役）才回原因；有一台能用就回 ''。USB 偵測本身失敗時不拿它擋。"""
    _usb_cache["t"] = 0.0                 # 剛接上線也要看得到，不用 10 秒內的舊結果
    ids, err = usb_ids(), usb_error()
    why = []
    for n in smalls:
        if n not in BOND_SMALLS:
            why.append(f"{DEV_LABEL.get(n, n)} 已不能刷羈絆")
        elif n in users:
            why.append(f"{DEV_LABEL[n]} 正在跑{users[n]}")
        elif not err and BOND_DEVICE_UDIDS[n] not in ids:
            why.append(f"{DEV_LABEL[n]} 沒接上 USB")
        else:
            return ""
    return "小帳手機都不能用（" + "、".join(why) + "），這次沒有開始"


# ---------- 啟動、停止、找正在跑的腳本（2026-12-22） ----------
LAUNCH_LOCK = threading.Lock()        # 只在「看有沒有人按停止＋Popen」和「記下停止」時拿，很短；停止不必等 START_LOCK
STOPS: Dict[str, int] = {}            # {任務: 按過幾次停止}。開始的請求一進來先記下當時的次數，真的要啟動時次數變了＝中途有人按停止
STOPPED_MSG = "剛才按了停止，這次沒有開始"


def note_stop(*kinds: str, stopfile: str = "") -> None:
    """按了停止：記下來，並寫停止檔（有的話）。"""
    with LAUNCH_LOCK:
        for k in kinds:
            STOPS[k] = STOPS.get(k, 0) + 1
        if stopfile:
            open(stopfile, "w").close()


def launch_script(kind: str, seen: Dict[str, int], args: List[str], env: Dict[str, str], log: str,
                  stopfile: str = "", stdout: bool = False) -> Tuple[Optional[subprocess.Popen], str]:
    """唯一的啟動點 → (程式, 沒啟動的原因)。seen＝這個請求進來時的 STOPS；之後有人按過停止就不啟動，停止檔也留著。"""
    with LAUNCH_LOCK:
        if STOPS.get(kind, 0) != seen.get(kind, 0):
            return None, STOPPED_MSG
        if stopfile and os.path.exists(stopfile):
            os.remove(stopfile)
        with open(log, "a", encoding="utf-8") as errf:
            return subprocess.Popen(args, cwd=BASE_DIR, env=env, stdout=errf if stdout else subprocess.DEVNULL, stderr=errf), ""


def script_pattern(names: str, tail: str) -> str:
    """整行命令列要長這樣才算：<python> [-u…] [資料夾/]<腳本>.py [這支腳本的參數]。開頭一定是 Python 本身（zsh -c、grep、編輯器不算），
    腳本緊接在後面（python3 -、-c、test_*.py、check_nav.py … farm_bond.py 不算）。專案路徑有空格，所以寫死；其他寫法只認沒有空格的相對／絕對路徑。
    macOS 的命令列是 /Library/Frameworks/…/Python.app/Contents/MacOS/Python。"""
    return r"[^ ]*[Pp]ython[0-9.]*( -[BEIOPRSsuv]+)* (" + re.escape(BASE_DIR) + r"/|[^ ]*/)?(" + names + r")\.py" + tail


def flags_tail(*flags: str) -> str:
    """可以沒有參數；有的話第一個一定是這支腳本認得的參數（後面的值可以有空格、中文）。"""
    return "( (" + "|".join(flags) + ")( .*)?)?"


_PROCS = threading.local()             # 只給一個讀取請求用的行程清單（proc_snapshot）


@contextmanager
def proc_snapshot():
    """一次讀取請求裡只查一次行程（以前 /api/bond/state 一次要查 13 次，0.35 秒）。只包「看狀態」的請求；
    開始、停止、強制結束不能包，一定要現查。每個執行緒各自一份，請求結束就丟掉。"""
    _PROCS.memo = {}
    try:
        yield
    finally:
        _PROCS.memo = None


def forget_procs() -> None:
    """這個請求裡先前查到的行程作廢，下一次重新查（run_summary 的 recheck 要看「現在」）。"""
    if getattr(_PROCS, "memo", None):
        _PROCS.memo.clear()


def script_procs(pattern: str) -> List[Tuple[int, str]]:
    """正在跑的腳本 [(pid, 命令列)]。pgrep 只用來縮小範圍（用檔名），真正算不算看 ps 的整行命令列有沒有符合 pattern。
    在跑沒、裝置佔用、停止、強制結束都用這個。"""
    memo = getattr(_PROCS, "memo", None)
    if memo is None:
        rows = _list_procs()
    else:
        rows = memo["rows"] if "rows" in memo else memo.setdefault("rows", _list_procs())
    return [(pid, args) for pid, args in rows if re.fullmatch(pattern, args, re.S)]


def _list_procs() -> List[Tuple[int, str]]:
    """候選的腳本行程（檔名對得上的都列，還沒看 pattern）。"""
    pids = subprocess.run(["pgrep", "-f", r"(farm_[a-zA-Z0-9_]+|gacha_signin|hero_check|assist|fruit_top10)\.py"], capture_output=True, text=True).stdout.split()
    if not pids:
        return []
    out = subprocess.run(["ps", "-ww", "-o", "pid=,args=", "-p", ",".join(pids)], capture_output=True, text=True, errors="replace").stdout
    rows = [ln.strip().split(None, 1) for ln in out.splitlines() if ln.strip()]
    return [(int(r[0]), r[1]) for r in rows if len(r) == 2 and r[0].isdigit()]


Proc = Tuple[int, str]                # (pid, 啟動時間)：只看 pid 的話，舊的結束後號碼可能給別的程式用


def script_ids(pattern: str) -> List[Proc]:
    """現在符合的腳本是哪幾個（停止時記住這一份，之後只處理它們）。啟動時間照 ps 給的文字比對，不解讀。"""
    pids = [str(p) for p, _ in script_procs(pattern)]
    if not pids:
        return []
    out = subprocess.run(["ps", "-o", "pid=,lstart=", "-p", ",".join(pids)], capture_output=True, text=True, errors="replace").stdout
    rows = [ln.strip().split(None, 1) for ln in out.splitlines() if ln.strip()]
    return [(int(r[0]), r[1].strip()) for r in rows if len(r) == 2 and r[0] in pids]


def signal_scripts(pattern: str, sig: str, targets: List[Proc], children: bool = False) -> None:
    """只對 targets 裡還在的那幾個送訊號（送之前重查命令列和啟動時間）；停止之後才開始的新一場不會被動到。
    children：先收它自己開的子程序（iphone-use-mcp），不留下手機的控制鎖。"""
    for proc in script_ids(pattern):
        if proc not in targets:
            continue
        if children:
            subprocess.run(["pkill", "-TERM", "-P", str(proc[0])])
        subprocess.run(["kill", f"-{sig}", str(proc[0])])


def wait_gone(pattern: str, targets: List[Proc], secs: float) -> bool:
    """最多等 secs 秒，targets 全部結束就回 True。"""
    deadline = time.time() + secs
    while any(t in targets for t in script_ids(pattern)):
        if time.time() >= deadline:
            return False
        time.sleep(0.2)
    return True


def stop_scripts(pattern: str) -> bool:
    """送 TERM，6 秒還在才 KILL；只處理按停止當下在跑的那幾個。回有沒有強制結束。"""
    targets = script_ids(pattern)
    signal_scripts(pattern, "TERM", targets)
    if wait_gone(pattern, targets, 6.0):
        return False
    signal_scripts(pattern, "KILL", targets)
    return True


# 收尾要一段時間的腳本：{任務: 按停止當下在跑的那幾個}。還在收尾時再按停止不重送 TERM，按開始要說還在收尾
ENDING: Dict[str, List[Proc]] = {}


def ending(kind: str, pattern: str) -> bool:
    return any(t in ENDING.get(kind, ()) for t in script_ids(pattern))


def stop_slowly(kind: str, pattern: str) -> bool:
    """送 TERM，等 3 秒；還在就在背景再給 60 秒收尾（主手機釋放確認就要 10 秒），還在才連子程序一起 KILL。回是不是還在收尾。"""
    targets = script_ids(pattern)
    fresh = [t for t in targets if t not in ENDING.get(kind, ())]
    ENDING[kind] = targets
    signal_scripts(pattern, "TERM", fresh)
    if wait_gone(pattern, targets, 3.0):
        return False

    def ensure_dead() -> None:
        if not wait_gone(pattern, fresh, 60.0):
            signal_scripts(pattern, "KILL", fresh, children=True)
    if fresh:
        threading.Thread(target=ensure_dead, name=f"{kind}-kill", daemon=True).start()
    return True


# 刷關腳本（只收一個場數）；刷羈絆、活動、連線、訓練另外管，不然刷關的「停止」會把它們一起停掉
FARM_PATTERN = script_pattern(r"farm_(?!(?:bond|event|coop|training)\.py)[a-zA-Z0-9_]+", r"( [0-9]+)?")
FARM_PROC: Optional[subprocess.Popen] = None
FARM_EXIT: Optional[int] = None


def farm_exit_code() -> Optional[int]:
    """Exit code of the last farm started from this console (None while running / never started)."""
    global FARM_EXIT
    if FARM_PROC is not None and FARM_PROC.poll() is not None:
        FARM_EXIT = FARM_PROC.returncode
    return FARM_EXIT


def start_farm_proc(runs: int, seen: Optional[Dict[str, int]] = None) -> Tuple[bool, str]:
    """照 config.json 目前的關卡在主手機開刷（/api/start_farm 與 /api/battle/start 共用）。"""
    global FARM_PROC, FARM_EXIT
    if busy_msg(["main16pm"]):
        return False, busy_msg(["main16pm"]) or ""
    cfg = _read_json(CONFIG_PATH) if os.path.isfile(CONFIG_PATH) else {}
    stage = cfg.get("stage", "373")
    preset_path = os.path.join(STAGES_DIR, f"{os.path.basename(stage)}.json")
    preset = _read_json(preset_path) if os.path.isfile(preset_path) else {}
    script_file = stage_script(stage, preset) or cfg.get("script")
    target_script = os.path.join(BASE_DIR, os.path.basename(script_file)) if script_file else ""
    if not script_file or not os.path.isfile(target_script):
        return False, "這個關卡還沒有腳本，不能開始"
    if blocked_reason(script_file):
        return False, blocked_reason(script_file)
    env, err = launch_env(["main16pm"])
    if err:
        return False, err
    # stdout is already mirrored into farm.log by log_msg; stderr catches tracebacks the script could not log.
    proc, err = launch_script("farm", dict(STOPS) if seen is None else seen, [sys.executable, target_script, str(runs)], env, FARM_LOG_PATH)
    if err:
        return False, err
    FARM_PROC, FARM_EXIT = proc, None
    return True, ""


KEEP_SAVE_SOLO = "「沿用手機存檔」只能用在單人活動冒險"


def keep_phone_save_flag(data: Any) -> Tuple[bool, str]:
    """請求裡的 keep_phone_save → (這次要不要沿用手機存檔, 錯誤訊息)。只有 JSON 的 true 才算；沒帶、null、false＝不要。
    "true"、1 這種打錯的值直接退回：當成沒帶，使用者會以為有沿用。只看這一次請求，不存到任何地方。"""
    v = data.get("keep_phone_save") if isinstance(data, dict) else None
    if v is None or v is False:
        return False, ""
    if v is not True:
        return False, "「沿用手機存檔」只能是 true 或 false"
    return True, ""


def keep_phone_save_refused(raw: str) -> str:
    """單人活動冒險以外的「開始」（訓練、刷羈絆、簽到…）：帶了沿用手機存檔就回錯誤訊息，不默默忽略。"""
    try:
        keep, err = keep_phone_save_flag(json.loads(raw or "{}"))
    except ValueError:
        return ""                 # 不是 JSON：照各端點原本的處理
    return err or (KEEP_SAVE_SOLO if keep else "")


def battle_plan(data: Dict[str, Any]) -> Tuple[Optional[Dict[str, Any]], str]:
    """/api/battle/start 的檢查與分流（不啟動）：回 ({kind: event|farm, ...}, 錯誤訊息)。同一時間只跑一個戰鬥任務。"""
    stage, dev = str(data.get("stage") or ""), data.get("device")
    try:
        runs = int(data.get("runs") or 1)
    except (TypeError, ValueError):
        return None, "場數要是數字"
    keep, err = keep_phone_save_flag(data)
    if not keep and not err and isinstance(data.get("coop"), dict):
        keep, err = keep_phone_save_flag(data["coop"])
    if err:
        return None, err
    if keep and (data.get("coop") or not stage.startswith("event:")):
        return None, KEEP_SAVE_SOLO + ("，多台連線不能用" if data.get("coop") else "")
    if farm_running() or event_running():
        return None, "已經有戰鬥任務在跑，先停掉它"
    if data.get("coop"):
        args, err = coop_args(stage, runs, data)
        return ({"kind": "coop", "args": args} if args else None), err
    if dev not in BATTLE_DEVICES:
        return None, "選一台裝置"
    if stage.startswith("event:"):
        em = next((x for x in event_stage_list() if x["id"] == stage), None)
        if em and em.get("ended"):
            return None, "這個活動已經結束"
        if em and dev not in em["devices"]:
            return None, f"這關目前只能用 {'、'.join(DEV_LABEL.get(d, d) for d in em['devices'])}"
        args, err = event_args({"device": dev, "plan": {stage[6:]: runs}, "account": data.get("account"), "semi": data.get("semi"),
                                "keep_phone_save": keep})
        return ({"kind": "event", "args": args} if args else None), err
    if data.get("semi"):
        return None, "半自動（Mac 出手）只支援新引擎的關卡"
    meta = next((x for x in list_stages() if x["id"] == stage), None)
    if not meta or meta["engine"] != "legacy":
        return None, "找不到關卡設定"
    if meta["group"] == "nodata":
        return None, "這個關卡還沒有腳本，不能開始"
    if meta.get("blocked"):
        return None, meta["blocked"]
    if dev not in meta["devices"]:
        return None, "這關目前只能用主手機"
    return {"kind": "farm", "stage": stage, "runs": max(1, min(99, runs))}, ""


def battle_accounts() -> List[Dict[str, Any]]:
    """戰鬥頁帳號下拉：越獄小帳（羈絆主力／養成），階級高到低。"""
    accounts = _read_json(BOND_ACCOUNTS) if os.path.isfile(BOND_ACCOUNTS) else {}
    ranks = _read_json(os.path.join(BASE_DIR, "ranks.json")) if os.path.isfile(os.path.join(BASE_DIR, "ranks.json")) else {}
    busy = accounts_busy()
    try:
        pend = FR.pending_all()
    except ValueError:
        pend = {}                 # 讀不出來：開始時會擋（fruit_refusal），這裡不標
    rows = []
    for k in accounts:
        if k.split("/")[0] not in TRAINING_GROUPS:
            continue
        r = ranks.get(k) if isinstance(ranks.get(k), dict) else {}
        rows.append({"path": k, "name": re.sub(r"\s*\((?:\d+|ID未知)\)$", "", k.rsplit("/", 1)[-1]).strip(),
                     "rank": r.get("rank"), "busy": busy.get(k, ""), "fruit_pending": k in pend})
    rows.sort(key=lambda x: (-(x["rank"] or 0), x["name"]))
    return rows


def battle_state() -> Dict[str, Any]:
    ev = event_state()
    boards = {}
    for d in BATTLE_DEVICES:      # 每台最後一張出手前的畫面（待機時左邊顯示它，不顯示舊腳本的決策圖）
        fn = os.path.join(EVENT_BOARD_DIR, f"{d}_board.png")
        if os.path.isfile(fn):
            boards[d] = int(os.path.getmtime(fn))
    users, ids = device_users(), usb_ids()
    return {"coop": {"hosts": list(COOP_HOSTS), "smalls": list(EVENT_SMALLS)},
            "keep_phone_save": list(EVENT_SMALLS),     # 哪幾台能勾「沿用手機存檔」；前端沒看到這個鍵（伺服器還是舊版）就不顯示
            "fruit": {"devices": list(FR.FRUIT_DEVICES), "top10": top10_running()},      # 前端沒看到這個鍵（伺服器還是舊版）就不顯示果實卡
            "event": ev, "boards": boards, "farm": farm_running(), "in_use": users, "accounts": battle_accounts(),
            "usb": {n: BOND_DEVICE_UDIDS[n] in ids for n in BATTLE_DEVICES},
            "link": device_links(ids, users, _tail(EVENT_LOG, 400)), "usb_error": usb_error(),     # link：usb／wifi／""（都沒有在線證據）
            "last_event": run_summary(EVENT_LOG, ev["running"], event_running)}


def farm_running() -> bool:
    if FARM_PROC is not None and FARM_PROC.poll() is None:
        return True
    # Also detect a farm started from the terminal
    try:
        return bool(script_procs(FARM_PATTERN))
    except Exception:
        return False


# ---------- 刷羈絆（farm_bond.py） ----------
BOND_SCRIPT = os.path.join(BASE_DIR, "farm_bond.py")
BOND_CONFIG = os.path.join(DATA_DIR, "bond_config.json")
BOND_STATUS = os.path.join(DATA_DIR, "bond_status.json")
BOND_LEDGER = os.path.join(DATA_DIR, "bond_ledger.json")
BOND_LOG = os.path.join(DATA_DIR, "bond.log")
BOND_STOPFILE = os.path.join(DATA_DIR, "bond.stop")
BOND_ACCOUNTS = os.environ.get("MS_BOND_ACCOUNTS") or os.path.join(
    os.path.dirname(os.path.dirname(BASE_DIR)), "msctl", "accounts.json")
BOND_SHOT_DIR = os.path.join(BASE_DIR, ".debug_captures", "bond")   # bond_devices.py 每次辨識前存的截圖
BOND_PATTERN = script_pattern("farm_bond", "( --once)?( --no-cool)?")
BOND_DEVICE_NAMES = {"ipad": "iPad（副帳開房）", "main16pm": "主手機（主帳）", "iphone8": "iPhone 8（小帳）",
                     "iphonexs": "iPhone XS（小帳 2）"}
BOND_NOT_IN_FARM: set = set()    # 只看畫面、farm_bond 不用的裝置（2026-11-06 起 iPhone 7 也是小帳）
BOND_SMALLS = ("iphone8", "iphonexs")
# 鏡像 App 用裝置名稱找手機（AVFoundation 的 uniqueID 不是 UDID），名稱用 ideviceinfo 從 UDID 查
BOND_DEVICE_UDIDS = {"ipad": "00008027-000170E83CF0402E", "main16pm": "00008140-000A7C592133001C",
                     "iphone8": "dfedb7857404d4e77a0d1d6c9d7306006c43eb3e", "iphonexs": "00008020-001C08100108002E"}
_udid_names: Dict[str, tuple] = {}


def device_name_for(dev: str) -> Optional[str]:
    """UDID → 裝置名稱（快取 10 分鐘；沒插線時回傳上次知道的名稱）。"""
    udid = BOND_DEVICE_UDIDS.get(dev)
    if not udid:
        return None
    hit = _udid_names.get(udid)
    if hit and time.time() - hit[1] < 600:
        return hit[0] or None
    try:
        out = subprocess.run(["ideviceinfo", "-u", udid, "-k", "DeviceName"], capture_output=True, text=True, timeout=4)
        name = out.stdout.strip() if out.returncode == 0 else ""
    except Exception:
        name = ""
    if name:
        _udid_names[udid] = (name, time.time())
        return name
    if hit:
        _udid_names[udid] = (hit[0], time.time() - 570)   # 沒插線：30 秒後再查，不每次都跑 ideviceinfo
        return hit[0]
    _udid_names[udid] = ("", time.time() - 570)
    return None


def bond_running() -> bool:
    return bool(script_procs(BOND_PATTERN))


def bond_state() -> Dict[str, Any]:
    import datetime as _dt
    cfg = _read_json(BOND_CONFIG) if os.path.isfile(BOND_CONFIG) else {}
    mode = cfg.get("mode", "semi")
    groups = [g for g in (cfg.get("account_groups") or []) if g] or [cfg.get("account_group", "1 羈絆主力")]
    status = _read_json(BOND_STATUS) if os.path.isfile(BOND_STATUS) else {}
    today = _dt.datetime.now(_dt.timezone(_dt.timedelta(hours=8))).strftime("%Y-%m-%d")
    full_ledger = _read_json(BOND_LEDGER) if os.path.isfile(BOND_LEDGER) else {}
    accounts = _read_json(BOND_ACCOUNTS) if os.path.isfile(BOND_ACCOUNTS) else {}
    running = bond_running()
    # 這輪沒有主帳（farm_bond 寫的）。剛啟動、狀態檔還是上一輪的不算：腳本 300 秒沒更新狀態檔就會自己停
    no_main = running and status.get("with_main") is False and time.time() - os.path.getmtime(BOND_STATUS) < 330
    # 名單、順序（A 系列在前、B 系列在後）、4 小時內刷過的冷卻，全部用 farm_bond 同一個函式算（不再各算各的）
    from farm_bond import account_plan
    extra = [p for p in (cfg.get("extra_accounts") or []) if p in accounts and p.split("/")[0] not in groups]
    rows = []
    skip = set(cfg.get("bond_skip") or [])
    # 沒有主帳刷完的：正在跑沒有主帳的一輪才算刷過；待機、有主帳時仍是待刷（主帳還要刷）
    for r in account_plan(accounts, full_ledger, groups, extra, skip=skip, with_main=not no_main):
        rec, path = r["rec"], r["path"]
        label = re.sub(r"\s*\((?:\d+|ID未知)\)$", "", path.rsplit("/", 1)[-1]).strip()   # 資料夾名「暱稱 (ID)」
        rows.append({"path": path, "name": label or rec.get("name"), "id": rec.get("id"), "rank": rec.get("rank"),
                     "status": "todo" if r["status"] == "cool" else r["status"], "time": r["time"],
                     "cool_until": r["until"], "tier": r["tier"], "reason": r["reason"], "secs": r["secs"]})
    devices = []
    smalls = list(cfg.get("small_devices") or BOND_SMALLS) if mode == "auto" else ["iphone8"]      # 和 /api/bond/start 一樣
    for name, label in BOND_DEVICE_NAMES.items():
        d = (status.get("devices") or {}).get(name, {})
        auto = name in smalls if name in BOND_SMALLS else mode == "auto"
        if name == "iphonexs" and running and not d:
            auto = False                 # 這次沒接上（farm_bond 開始時沒偵測到），不算在跑
        if name == "main16pm" and no_main:
            auto = False
        fresh = running and d.get("t") and time.time() - d["t"] < 30
        shot = os.path.join(BOND_SHOT_DIR, name, "now.png") if name not in BOND_NOT_IN_FARM else ""
        shot_t = os.path.getmtime(shot) if shot and os.path.isfile(shot) else None
        control = "尚未加入" if name in BOND_NOT_IN_FARM else ("Mac" if auto else ("這次沒用" if name in BOND_SMALLS or (name == "main16pm" and no_main) else "你"))
        devices.append({"name": name, "label": label, "control": control, "shot_t": shot_t,
                        "connected": BOND_DEVICE_UDIDS.get(name) in usb_ids(), "battery": device_battery(name),
                        "screen": d.get("screen") if fresh else None,
                        "action": d.get("action") if fresh else None,
                        "account": d.get("account") if name in BOND_SMALLS else None})
    log = _tail(BOND_LOG, 60)             # bond.log 快 10 MB：從檔尾讀
    return {"running": running, "no_main": no_main, "paused": bool(cfg.get("paused")),
            "pause_until": status.get("pause_until") if running and cfg.get("paused") else None,      # 幾點沒按繼續就自動停止（farm_bond.watch_pause）
            "mode": mode, "group": "、".join(groups),
            "ss": SSMODE.from_config(cfg) != "off",       # 全自動 SS：沒寫＝開（farm_bond 也是），只有 false 才關
            "ss_mode": SSMODE.from_config(cfg),  # 三段：off／stage1／stage2（bond_config 存 false／true／"stage2"）
            "today": today, "accounts": rows, "limit": int(cfg.get("round_limit") or 0),
            "groups": [{"name": g, "n": n, "on": g in groups} for g, n in bond_groups().items()], "extra": len(extra),
            "pool": bond_pool(accounts, groups, extra, skip),
            "devices": devices, "log": log,
            "done": sum(1 for r in rows if r["status"] == "done"),
            "failed": sum(1 for r in rows if r["status"] == "failed"),
            "gacha": gacha_state(), "training": training_state(), "event": event_state(), "hero": (hero := hero_state()),
            "smalls": smalls_state(orbs_state(), hero),
            "attention": attention(), "in_use": device_users(), "acc_in_use": accounts_busy(), "acc_by_device": accounts_by_device(),
            "last": {"bond": run_summary(BOND_LOG, running, bond_running), "training": run_summary(TRAINING_LOG, training_running(), training_running),
                     "gacha": run_summary(GACHA_LOG, gacha_running(), gacha_running),
                     "event": run_summary(EVENT_LOG, event_running(), event_running)}}


# ---------- 任選轉蛋市場徽章簽到（gacha_signin.py；活動限定，2026-12-01 起自動隱藏） ----------
GACHA_SCRIPT = os.path.join(BASE_DIR, "gacha_signin.py")
GACHA_LEDGER = os.path.join(DATA_DIR, "gacha_signin_ledger.json")
GACHA_LOG = os.path.join(DATA_DIR, "gacha_signin.log")
GACHA_STOPFILE = os.path.join(DATA_DIR, "gacha_signin.stop")
GACHA_VOTE = os.path.join(DATA_DIR, "vote_gacha.json")       # 13 週年人氣投票轉蛋抽過沒（gacha_signin 只看不抽）
GACHA_PATTERN = script_pattern("gacha_signin", flags_tail("--phones", "--groups", "--only", "--once", "--no-draw", "--no-rewards", "--spend-all"))
GACHA_GROUPS = ("1 羈絆主力", "2 羈絆養成")
GACHA_END = (2026, 12, 1)          # 使用者指示 12/1 移除（徽章發送到 11/30 03:59）
_usb_cache: Dict[str, Any] = {"t": 0.0, "ids": []}


TRAINING_PATTERN = script_pattern("farm_training", flags_tail("--devices", "--max", "--accounts", "--only", "--ss-mode", "--once", "--recheck", "--no-ss"))
TRAINING_SCRIPT = os.path.join(BASE_DIR, "farm_training.py")
TRAINING_LEDGER = os.path.join(BASE_DIR, "training_ledger.json")   # farm_training.py 寫在程式資料夾
TRAINING_LOG = os.path.join(BASE_DIR, "training.log")
TRAINING_STOPFILE = os.path.join(BASE_DIR, "training.stop")
TRAINING_DEVICES = ("ipad", "iphone8", "iphonexs", "main16pm")
TRAINING_GROUPS = ("1 羈絆主力", "2 羈絆養成")


# 四台連線（farm_coop.py）共用日誌、狀態、停止檔，算同一個任務
EVENT_PATTERN = script_pattern("farm_event|farm_coop", flags_tail("--device", "--plan", "--stage", "--count", "--account", "--semi", "--keep-phone-save",
                                                                  "--host", "--accounts", "--no-main", "--dry", "--smalls-only",
                                                                  "--fruit-mode", "--fruit-wanted", "--fruit-sets"))
EVENT_SCRIPT = os.path.join(BASE_DIR, "farm_event.py")
COOP_SCRIPT = os.path.join(BASE_DIR, "farm_coop.py")
COOP_HOSTS = ("ipad", "main16pm", "iphone8", "iphonexs")      # 都可以當房主；小帳體力多，當房主就不用吃主帳、副帳的體力罐
EVENT_LEDGER = os.path.join(BASE_DIR, "event_ledger.json")     # farm_event.py 寫在程式資料夾
EVENT_LOG = os.path.join(BASE_DIR, "event.log")
EVENT_STOPFILE = os.path.join(BASE_DIR, "event.stop")
EVENT_PAUSEFILE = os.path.join(BASE_DIR, "event.pause")
EVENT_STATUS = os.path.join(BASE_DIR, "event_status.json")     # farm_event.py 每一發更新（第幾場、輪到誰、瞄哪裡）
EVENT_BOARD_DIR = os.path.join(BASE_DIR, ".debug_captures", "event")
EVENT_DEVICES = ("iphone8", "iphonexs", "main16pm", "ipad")
EVENT_SMALLS = ("iphone8", "iphonexs")     # 越獄小帳機：換到階級最高的小帳打；主手機／iPad 打目前登入的帳號
EVENT_MAX = 50                            # 每關一次最多排幾場


def event_stages() -> List[Tuple[str, str]]:
    """[(代號, 顯示名稱)]，照 event_screens.STAGES（活動換了就改那裡）。"""
    try:
        if BASE_DIR not in sys.path:
            sys.path.insert(0, BASE_DIR)
        import event_screens
        return [(k, v["name"]) for k, v in event_screens.STAGES.items()]
    except Exception:
        return []


def event_running() -> bool:
    return bool(script_procs(EVENT_PATTERN))


def event_lines(today: str) -> List[str]:
    """這個遊戲日（4:00 起）的 event.log，並且一定含最後一個「活動冒險開始」（跨過 4:00 的一輪進度才算得對）。"""
    need = {"old", "start"}

    def stop(l: str) -> bool:
        if "活動冒險開始" in l:
            need.discard("start")
        if _older_than(l, f"{today} 04:00:00"):
            need.discard("old")
        return not need
    return _log_back(EVENT_LOG, stop)[0]


def event_state() -> Dict[str, Any]:
    """活動冒險卡片：每關今天過幾場、累計幾場、最後一行日誌、哪些裝置接著。"""
    import datetime as _dt
    today = (_dt.datetime.now(_dt.timezone(_dt.timedelta(hours=8))) - _dt.timedelta(hours=4)).strftime("%Y-%m-%d")
    led = _read_json(EVENT_LEDGER) if os.path.isfile(EVENT_LEDGER) else {}
    lines = event_lines(today)

    def game_day(l: str) -> str:
        m = re.match(r"\[(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\]", l)
        if not m:
            return ""
        return (_dt.datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S") - _dt.timedelta(hours=4)).strftime("%Y-%m-%d")
    cleared = [l for l in lines if "過關：" in l and game_day(l) == today]
    stages = []
    for sid, name in event_stages():
        stages.append({"id": sid, "name": name,
                       "today": sum(1 for l in cleared if f"過關：{name}" in l),
                       "total": sum(v.get(sid, {}).get("clears", 0) for v in led.values() if isinstance(v, dict))})
    running = event_running()
    run_done = run_total = 0          # 這一次（最後一個「開始」之後）排了幾場、過了幾場
    start = next((i for i in range(len(lines) - 1, -1, -1) if "活動冒險開始" in lines[i]), None)
    if start is not None:
        run_total = sum(int(x) for x in re.findall(r"×(\d+)", lines[start]))
        run_done = sum(1 for l in lines[start:] if "過關：" in l)
    tail = [l for l in lines[-40:] if "-> " not in l]
    ids = usb_ids()
    status = None
    if running and os.path.isfile(EVENT_STATUS):
        try:
            status = _read_json(EVENT_STATUS)
        except Exception:
            status = None
    return {"running": running, "stopping": running and os.path.exists(EVENT_STOPFILE), "stages": stages,
            "paused": running and os.path.exists(EVENT_PAUSEFILE), "status": status,
            "last": tail[-1] if tail else "", "max": EVENT_MAX, "run_done": run_done, "run_total": run_total,
            "devices": {n: BOND_DEVICE_UDIDS[n] in ids for n in EVENT_DEVICES}}


def event_args(data: Dict[str, Any]) -> Tuple[Optional[List[str]], str]:
    """/api/event/start 的參數 → (farm_event.py 參數, 錯誤訊息)。一次一台；小帳機換到階級最高的小帳。"""
    dev = data.get("device")
    if dev not in EVENT_DEVICES:
        return None, "選一台裝置"
    known = {k for k, _ in event_stages()}
    plan = []
    for sid, n in (data.get("plan") or {}).items():
        try:
            n = int(n)
        except (TypeError, ValueError):
            return None, "場數要是數字"
        if sid not in known:
            return None, f"不認得的關卡：{sid}"
        if unified_source(sid) == "library_sweep" and dev not in lib_devices(sid):
            return None, f"追憶書庫掃蕩（照這一關目前的設定）只能用：{'、'.join(lib_devices(sid))}"
        if n < 0 or n > EVENT_MAX:
            return None, f"每關一次最多 {EVENT_MAX} 場"
        if n:
            plan.append(f"{sid}:{n}")
    if not plan:
        return None, "至少排一場"
    keep, err = keep_phone_save_flag(data)
    if err:
        return None, err
    if keep:          # 要核對「手機上就是這個帳號」，所以帳號要先講清楚；「階級最高」不行（不知道會挑到誰）
        if any(unified_source(x.split(":")[0]) not in ("event", "temple") for x in plan):
            return None, KEEP_SAVE_SOLO
        if dev not in EVENT_SMALLS:
            return None, "「沿用手機存檔」只能用在 iPhone XS、iPhone 8"
        if not isinstance(data.get("account"), str) or data["account"] in ("", "best"):
            return None, "「沿用手機存檔」要先選定一個帳號，不能用「階級最高」"
    if any(unified_source(x.split(":")[0]) == "temple" for x in plan) and (not isinstance(data.get("account"), str) or data["account"] in ("", "best")):
        return None, "刷神殿要先選定一個帳號，不能用「階級最高」（想要的果實跟著帳號存）"
    args = ["--device", dev, "--plan", ",".join(plan)]
    if dev in EVENT_SMALLS:
        acc = data.get("account") or "best"
        if acc == "best":
            # 在這裡就決定是哪個帳號（跳過正被別的腳本用的），和下拉選單顯示的一致；farm_event 自己挑會忽略帳號鎖
            free = [a for a in battle_accounts() if not a["busy"] and a["rank"]]
            if not free:
                return None, "沒有空著的小帳（都在被別的腳本用）"
            acc = free[0]["path"]
        else:
            accounts = _read_json(BOND_ACCOUNTS) if os.path.isfile(BOND_ACCOUNTS) else {}
            if acc not in accounts:
                return None, "找不到這個帳號"
            who = accounts_busy().get(acc)
            if who:
                return None, f"這個帳號正在跑{who}，先等它結束"
        args += ["--account", acc]
    key = args[args.index("--account") + 1] if "--account" in args else f"device:{dev}"
    err = lib_account_refusal(dev, plan, key) or fruit_refusal(dev, plan, key)
    if err:
        return None, err
    if data.get("semi") is True:
        args.append("--semi")
    if keep:
        args.append("--keep-phone-save")
    return args, ""


# ---------- 英雄神殿：想要的果實、TOP10、最近掉的（2027-01-01；規則都在 ms/screens/fruit.py） ----------
FRUIT_SETS_MAX = 3
FRUIT_LOCK = threading.Lock()
FRUIT_PAGE_RE = re.compile(r"(\d{4})(\d\d)(\d\d)-(\d\d)(\d\d)(\d\d)_page\.json")
TOP10_SCRIPT = os.path.join(BASE_DIR, "fruit_top10.py")
TOP10_LOG = os.path.join(BASE_DIR, "fruit_top10.log")
TOP10_STOPFILE = os.path.join(BASE_DIR, "fruit_top10.stop")
TOP10_NAME = FR.TOP10_NAME
TOP10_PATTERN = script_pattern("fruit_top10", flags_tail("--device", "--account", "--keep-phone-save"))


def top10_running() -> bool:
    return bool(script_procs(TOP10_PATTERN))


def _fruit_set_max() -> int:
    """一組最多幾種：照 fruit.make_wanted 真的收的數量，那邊放寬這裡就跟著放寬（最多 4）。"""
    for n in range(4, 1, -1):
        try:
            FR.make_wanted([list(FR.KINDS[:n])])
            return n
        except ValueError:
            pass
    return 1


FRUIT_NO_GRADE = tuple(k for k in FR.KINDS if not FR._table(k))       # 效果沒有數字、等級核對不了的（一擊失心）：選進去永遠不會算刷到


def fruit_options() -> Dict[str, Any]:
    groups = [[f, [k for k in FR.KINDS if k.startswith(f)]] for f in FR.FAMILIES] + [["其他", list(FR.SINGLES)]]
    return {"groups": groups, "no_grade": list(FRUIT_NO_GRADE), "set_max": _fruit_set_max(), "sets_max": FRUIT_SETS_MAX,
            "grades": sorted(FR.RANK, key=lambda g: FR.RANK[g])}


def _fruit_raw(path: str, acc: str) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """果實設定檔 → (整份, 這個帳號現在的那一筆)。不存在＝空的；整份壞掉、或這個帳號的內容不合格丟 ValueError。"""
    try:
        d = _read_json(path)
    except FileNotFoundError:
        return {}, {}
    except (OSError, ValueError) as e:
        raise ValueError(f"果實設定檔讀不出來：{path}（{e}）")
    if not isinstance(d, dict):
        raise ValueError(f"果實設定檔內容不對：{path}")
    FR.load_wanted(acc, path)
    return d, dict(d.get(acc) or d.get(FR.account_code(acc)) or {})


def fruit_wanted(acc: str) -> Dict[str, Any]:
    """這個帳號現在的設定 {mode, sets, min_grade, allow_replace_top}；沒設過＝只記錄。內容不對丟 ValueError。"""
    path = os.path.join(FR.data_dir(), FR.WANTED_NAME)
    _, raw = _fruit_raw(path, acc)
    w = FR.load_wanted(acc) or {}
    sets = w.get("sets") or []
    src = w if sets else raw          # 還沒有組合時 load_wanted 一律回預設的等級，這裡要顯示真的存著的
    grade = src.get("min_grade")
    return {"mode": w.get("mode") or "observe", "sets": sets, "min_grade": grade if grade in FR.RANK else "L",
            "allow_replace_top": src.get("allow_replace_top", True) is True}


def fruit_bind(acc: str) -> Dict[str, Any]:
    """想要的組合綁定給誰：{"bound": {team, leader, time}／None（還沒綁定，刷到就選不會開始）, "top": 最近讀的 TOP10 可以綁定的那一隻／None,
    "changed": TOP10 換了隊伍或角色，要使用者重新確認}。設定檔、TOP10 讀不出來的那一邊當作沒有（各自的錯誤另外寫）。"""
    try:
        rec = _fruit_raw(os.path.join(FR.data_dir(), FR.WANTED_NAME), acc)[1]
    except ValueError:
        rec = {}
    try:
        top = FR.top10_bind(acc)
    except ValueError:
        top = {}
    show = lambda b: {k: str(b.get(k) or "") for k in ("team", "leader", "time")} if FR.bound(b) else None
    return {"bound": show(rec), "top": show(top), "changed": FR.bound(rec) and bool(top.get("team")) and not FR.same_bind(top, rec)}


def _fruit_rebind(rec: Dict[str, Any], acc: str, ask: Any, fresh: bool) -> None:
    """這次存檔要不要（重新）綁定隊伍和第一位，直接改 rec。已經有的綁定只有使用者按確認（ask＝他看到的那次 TOP10 的時間）才換；
    fresh＝第一次加組合、還沒綁定過：照最近讀的 TOP10 綁定，沒有就先不綁（開始時會擋）。ask 對不上丟 ValueError。"""
    try:
        top = FR.top10_bind(acc)
    except ValueError:
        if ask is None:
            return
        raise
    if ask is not None and (not FR.bound(top) or ask != top["time"]):
        raise ValueError("TOP10 剛換過，請再看一次組合再確認" if FR.bound(top) else FR.READ_TOP10)
    if FR.bound(top) and (ask is not None or fresh):
        rec.update({k: top[k] for k in (*FR.BIND_KEYS, "time")})


def fruit_save_wanted(data: Any) -> str:
    """/api/fruit/wanted：存一個帳號想要的果實，回錯誤訊息（空字串＝存好了）。只改這個帳號那一筆；
    先寫暫存檔、用腳本的讀法（FR.load_wanted）讀過沒問題才換上去。原本的檔案壞掉就不存、不動它。
    rebind（可以不給）：使用者按了「確認組合」，照他看到的那次 TOP10（time）重新綁定隊伍和第一位；沒給就不動既有的綁定。"""
    data = data if isinstance(data, dict) else {}
    acc, mode, sets, allow = data.get("account"), data.get("mode"), data.get("sets"), data.get("allow_replace_top")
    accounts = _read_json(BOND_ACCOUNTS) if os.path.isfile(BOND_ACCOUNTS) else {}
    if not isinstance(acc, str) or acc not in accounts:
        return "找不到這個帳號"
    if mode not in FR.MODES:
        return "模式只能是 只記錄、刷到就選"
    if type(allow) is not bool:
        return "「可以換掉」只能是 true 或 false"
    if not isinstance(data.get("min_grade"), str):
        return "最低等級沒有選"
    if not isinstance(sets, list) or any(not isinstance(s, list) for s in sets):
        return "組合的格式不對"
    if len(sets) > FRUIT_SETS_MAX:
        return f"最多 {FRUIT_SETS_MAX} 組"
    if mode == "pick" and not sets:
        return "「刷到就選」要先加一組想要的果實"
    try:
        made = FR.make_wanted(sets or [[FR.KINDS[0]]], data.get("min_grade"), allow)      # 沒有組合時只借來檢查等級
        keys = [frozenset(s) for s in made["sets"]]
        if len(set(keys)) != len(keys):
            return "有兩組一模一樣"
        never = [k for s in made["sets"] for k in s if k in FRUIT_NO_GRADE]
        if sets and never:
            return f"{never[0]} 的效果沒有數字，等級沒辦法核對，不能選"
        path = os.path.join(FR.data_dir(), FR.WANTED_NAME)
        with FRUIT_LOCK:
            d, rec = _fruit_raw(path, acc)
            _fruit_rebind(rec, acc, data.get("rebind"), bool(sets) and not rec.get("sets") and not any(rec.get(k) for k in FR.BIND_KEYS))
            rec.update(mode=mode, min_grade=made["min_grade"], allow_replace_top=allow)
            rec.pop("sets", None)                 # 沒有組合就不寫這個鍵：空清單腳本會當成寫錯
            if sets:
                rec["sets"] = made["sets"]
            d[acc] = rec
            tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
            try:
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(d, f, ensure_ascii=False, indent=2)
                    f.flush()
                    os.fsync(f.fileno())
                FR.load_wanted(acc, tmp)
                os.replace(tmp, path)
            finally:
                if os.path.exists(tmp):
                    os.remove(tmp)
    except ValueError as e:
        return f"沒有存：{e}"
    except OSError:
        return "沒有存：設定檔寫不進去"
    return ""


def fruit_refusal(dev: str, plan: List[str], acc: str) -> str:
    """活動計畫和英雄果實有關、不能開始的原因（和 farm_event.temple_refusal 同一套；先擋才不會按了開始卻馬上結束）。"""
    temple = [x for x in plan if unified_source(x.split(":")[0]) == "temple"]
    try:
        pend = FR.pending_all().get(acc)
    except ValueError as e:
        return f"{e}，這次沒有開始"
    pend = pend if isinstance(pend, dict) else {"why": "標記內容不對"} if pend is not None else None
    if pend and len(temple) < len(plan):
        return f"這個帳號的英雄果實還沒選完（{pend.get('time') or '時間不明'}），先跑神殿關卡把它選完"
    if not temple:
        return ""
    if dev not in FR.FRUIT_DEVICES:
        return f"神殿目前只能用 {'、'.join(DEV_LABEL.get(d, d) for d in FR.FRUIT_DEVICES)}"
    try:
        wanted = FR.load_wanted(acc) or {}
    except ValueError as e:
        return str(e)
    mode = wanted.get("mode") or "observe"
    if pend and pend.get("mode") == "pick" and mode != "pick":
        return "上次是「刷到就選」、果實還沒選完；現在是「只記錄」，會留著原本的把它按掉。先改回「刷到就選」再開始"
    return FR.bind_problem(wanted, acc) or FR.observed_problem(pend, wanted, acc) if mode == "pick" else ""


def _top10_ranks(raw: Any, n: int) -> Tuple[List[Optional[int]], List[int]]:
    """n 組各是第幾名、哪幾名讀不準。讀不準的名次不在 sets 裡，只寫在 raw（「第 3 名：…」），所以名次要跳過它；raw 看不懂就不知道名次（None），不猜。"""
    hit = [re.match(r"第\s*(\d+)\s*名", x) if isinstance(x, str) else None for x in raw] if isinstance(raw, list) else [None] if raw else []
    if None in hit:
        return [None] * n, []
    lost = {int(m.group(1)) for m in hit}
    return [r for r in range(1, n + len(lost) + 1) if r not in lost][:n], sorted(lost)


def fruit_top10(acc: str) -> Optional[Dict[str, Any]]:
    """這個帳號讀到的 TOP10 組合 {time, character, sets: [{kinds, ok, rank}], missing: [讀不準的名次]}；沒讀過回 None，檔案壞掉丟 ValueError。
    ok＝每個名字都認得、放得進想要的組合；rank 是 None＝不知道第幾名。"""
    path = os.path.join(FR.data_dir(), TOP10_NAME)
    try:
        d = _read_json(path)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:
        raise ValueError(f"TOP10 的檔案讀不出來：{path}（{e}）")
    rec = d.get(acc) if isinstance(d, dict) else None
    if not isinstance(rec, dict):
        return None
    out = []
    found = rec["sets"][:10] if isinstance(rec.get("sets"), list) else []
    ranks, missing = _top10_ranks(rec.get("raw"), len(found))
    for rank, s in zip(ranks, found):
        names = [str(x) if x else "？" for x in s] if isinstance(s, list) else []
        kinds = [FR.canon_kind(n) for n in names]
        if not names:
            continue
        ok = None not in kinds and len(set(kinds)) == len(kinds) <= _fruit_set_max() and not set(kinds) & set(FRUIT_NO_GRADE)
        out.append({"kinds": [k or n for k, n in zip(kinds, names)], "ok": ok, "rank": rank})
    return {"time": str(rec.get("time") or ""), "character": str(rec.get("character") or ""), "team": str(rec.get("team") or ""),
            "equipped": [str(x) for x in rec["equipped"]] if isinstance(rec.get("equipped"), list) else [], "sets": out, "missing": missing}


def fruit_pages(acc: str, n: int = 3) -> List[Dict[str, Any]]:
    """最近幾次看到果實頁的判讀（farm_event 存的 <時間>_page.json），新的在前；資料夾只用帳號代號，所以再核對檔案裡的帳號。壞檔跳過。"""
    d = os.path.join(CAPTURES_DIR, "fruit", os.path.basename(FR.account_code(acc)) or "unknown")
    try:
        names = sorted((x for x in os.listdir(d) if FRUIT_PAGE_RE.fullmatch(x)), reverse=True)
    except OSError:
        return []
    out: List[Dict[str, Any]] = []
    for name in names[:60]:
        try:
            page = _read_json(os.path.join(d, name))
            if page.get("account") != acc:
                continue
            rows = [r for r in page["rows"] if isinstance(r, dict)]
            m = FRUIT_PAGE_RE.fullmatch(name)
            fruit = lambda rs: [{"text": FR.label(r), "top": FR.RANK.get(r.get("grade") or "", 0) > 0} for r in rs]
            picked = page.get("act") == "pick"
            if picked:
                kept = [str(x) for x in (page.get("decision") or {}).get("final") or []]
                after = [next((r for r in rows if FR.label(r) == x), None) for x in kept]
            else:            # 沒有換：留下的就是原本裝著的。「只記錄」有設組合時，decision.final 是「換成刷到就選會留的」，不能拿來寫
                after = [r for r in rows if r.get("owner") == "equipped"]
                kept = [FR.label(r) for r in after]
            out.append({"time": f"{m.group(2)}-{m.group(3)} {m.group(4)}:{m.group(5)}", "mode": page.get("mode"), "slots": page.get("slots"),
                        "drops": fruit([r for r in rows if r.get("owner") == "new" or r.get("is_new")]),
                        "other": fruit([r for r in rows if r.get("owner") == "unknown" and not r.get("is_new")]),
                        "kept": kept, "picked": picked, "_after": after})
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
        if len(out) >= n:
            break
    return out


def fruit_state(acc: str) -> Dict[str, Any]:
    """GET /api/fruit/state?account=…：神殿關卡的「想要的果實」卡片要的全部資料。每一塊各自讀，一塊壞掉不影響其他。"""
    accounts = _read_json(BOND_ACCOUNTS) if os.path.isfile(BOND_ACCOUNTS) else {}
    if acc not in accounts:
        return {"ok": False, "msg": "找不到這個帳號", "account": acc}
    out: Dict[str, Any] = {"ok": True, "account": acc, "options": fruit_options(), "wanted": None, "wanted_error": "", "top10": None, "top10_error": "",
                           "pending": None, "blocked": "", "pages": fruit_pages(acc), "bind": fruit_bind(acc)}
    try:
        out["wanted"] = fruit_wanted(acc)
    except ValueError as e:
        out["wanted_error"] = str(e)
    try:
        out["top10"] = fruit_top10(acc)
    except ValueError as e:
        out["top10_error"] = str(e)
    rec = FR.pending_get(acc)
    if rec is not None:
        out["pending"] = {"why": str(rec.get("why") or ""), "time": str(rec.get("time") or ""), "mode": rec.get("mode"), "unreadable": bool(rec.get("unreadable")), "problem": ""}
        try:          # 刷到就選：那一場不是綁定的那一隻（或不知道）打的，腳本不會選，不能叫他再開始一次
            w = FR.load_wanted(acc) or {}
            if w.get("mode") == "pick" and not rec.get("unreadable"):
                out["pending"]["problem"] = FR.marker_problem(rec, w)
        except ValueError:
            pass
    last = out["pages"][0] if out["pages"] else None
    for page in out["pages"]:
        after = page.pop("_after")
        if page is last and out["wanted"] and out["wanted"]["sets"] and after and None not in after and type(page["slots"]) is int:
            try:          # 照上次選完的樣子先算一次：永遠放不進去就先說，不用打完一場才知道
                out["blocked"] = FR.decide(after, [], out["wanted"], page["slots"])["blocked"]
            except (KeyError, TypeError, ValueError):
                pass
    runs = [line for _, line in script_procs(TOP10_PATTERN)]
    tail = re.search(r"\(\w+\)$", acc)            # 中文在 ps 裡會變成別的寫法，用資料夾名最後的 ID 對
    out["top10_run"] = {"running": bool(runs), "mine": bool(tail) and any(tail.group(0) in x for x in runs), "ready": os.path.isfile(TOP10_SCRIPT),
                        "stopping": bool(runs) and os.path.exists(TOP10_STOPFILE), "last": run_summary(TOP10_LOG, bool(runs), top10_running)}
    return out


def top10_args(data: Any) -> Tuple[Optional[List[str]], str]:
    """/api/fruit/top10/start 的參數 → (fruit_top10.py 參數, 不能開始的原因)。會換帳號、開遊戲，所以裝置、帳號有人用、果實還沒選完都不開始。"""
    data = data if isinstance(data, dict) else {}
    dev, acc = data.get("device"), data.get("account")
    if not os.path.isfile(TOP10_SCRIPT):
        return None, "讀取 TOP10 的程式還沒裝好"
    if dev not in FR.FRUIT_DEVICES:
        return None, f"讀取 TOP10 目前只能用 {'、'.join(DEV_LABEL.get(d, d) for d in FR.FRUIT_DEVICES)}"
    accounts = _read_json(BOND_ACCOUNTS) if os.path.isfile(BOND_ACCOUNTS) else {}
    if not isinstance(acc, str) or acc not in accounts:
        return None, "先選定一個帳號"
    if top10_running():
        return None, "已經在讀 TOP10，等它讀完"
    for a in _running_args(EVENT_PATTERN):          # 活動剛啟動、還沒拿到裝置鎖的那幾秒也算；沒寫 --device 的是多台連線
        if "--device" not in a or a[a.index("--device") + 1:][:1] == [dev]:
            return None, f"{DEV_LABEL.get(dev, dev)} 正在跑活動冒險，等它結束"
    if busy_msg([dev]):
        return None, busy_msg([dev]) or ""
    who = accounts_busy().get(acc)
    if who:
        return None, f"這個帳號正在跑{who}，先等它結束"
    if FR.pending_get(acc) is not None:
        return None, "這個帳號的英雄果實還沒選完，先跑神殿關卡把它選完"
    return ["--device", dev, "--account", acc], ""


def coop_devices(args: List[str]) -> List[str]:
    """這次連線會用到哪幾台（兩台＝只有小帳；三台＝不含主手機）。"""
    if "--smalls-only" in args:
        return list(EVENT_SMALLS)
    return [d for d in BATTLE_DEVICES if not (d == "main16pm" and "--no-main" in args)]


def coop_args(stage: str, runs: int, data: Dict[str, Any]) -> Tuple[Optional[List[str]], str]:
    """多台連線的 /api/battle/start 參數 → (farm_coop.py 參數, 錯誤訊息)。
    coop = {host, accounts: {iphone8, iphonexs}, dry, main, two}；main 是 false 就不用主手機（三台）；
    two 是 true 就只用兩台小帳（不碰主手機和 iPad）。"""
    c = data["coop"] if isinstance(data.get("coop"), dict) else {}
    sid = stage[6:] if stage.startswith("event:") else ""
    if sid not in {k for k, _ in event_stages()} or unified_source(sid) != "event":
        return None, "多台連線只支援活動冒險的關卡"
    if stage_ended(stage_file(sid)):
        return None, "這個活動已經結束"
    if data.get("semi"):
        return None, "多台連線不支援半自動"
    if c.get("host") not in COOP_HOSTS:
        return None, "選一台當房主"
    for k in ("two", "main"):      # 打錯值不能當成沒寫：會變成三台、四台，連到 iPad 或主手機
        if k in c and not isinstance(c[k], bool):
            return None, f"連線的 {k} 只能是 true 或 false"
    two = c.get("two") is True
    if two and c["host"] not in EVENT_SMALLS:
        return None, "兩台連線只用小帳，房主要選 iPhone XS 或 iPhone 8"
    no_main = c.get("main") is False and not two
    if no_main and c["host"] == "main16pm":
        return None, "三台連線不用主手機，房主要選別台"
    if not 1 <= runs <= EVENT_MAX:
        return None, f"一次最多 {EVENT_MAX} 場"
    picked = c.get("accounts") if isinstance(c.get("accounts"), dict) else {}
    accounts = _read_json(BOND_ACCOUNTS) if os.path.isfile(BOND_ACCOUNTS) else {}
    busy = accounts_busy()
    paths = [picked.get(d) for d in EVENT_SMALLS]
    for d, p in zip(EVENT_SMALLS, paths):
        if not isinstance(p, str) or p not in accounts or "," in p or "=" in p:
            return None, f"{DEV_LABEL[d]} 要選一個帳號"
        if p in busy:
            return None, f"{DEV_LABEL[d]} 選的帳號正在跑{busy[p]}，先等它結束"
    if paths[0] == paths[1]:
        return None, "兩台小帳不能用同一個帳號"
    args = ["--plan", f"{sid}:{runs}", "--host", c["host"],
            "--accounts", ",".join(f"{d}={p}" for d, p in zip(EVENT_SMALLS, paths))]
    return args + (["--smalls-only"] if two else ["--no-main"] if no_main else []) + (["--dry"] if c.get("dry") is True else []), ""


def semi_decision_path(dev: str) -> str:
    return os.path.join(BASE_DIR, f"semi_decision_{dev}.json")


def validate_semi_decision(data: Any, status: Any) -> str:
    """通用半自動的決定（指揮艙 → farm_event.py）。status 是 event_status.json 目前的內容。回 '' 表示可以寫入。"""
    if not isinstance(data, dict):
        return "決定必須是 JSON 物件"
    semi = status.get("semi") if isinstance(status, dict) else None
    if not isinstance(semi, dict) or status.get("state") != "AWAIT":
        return "現在不是等你選路線的時候"
    if data.get("device") not in EVENT_DEVICES or data.get("device") != status.get("device"):
        return "裝置和正在跑的不一樣"
    if type(data.get("turn")) is not int or data["turn"] != semi.get("turn"):
        return "回合已變更，請等候最新狀態後重試"
    if data.get("action") not in ("fire", "skip"):
        return "不支援的操作"
    if data["action"] == "fire":
        deg = data.get("deg")
        if type(deg) not in (int, float) or not math.isfinite(deg) or not 0 <= deg < 360:
            return "出手角度必須是 0 到 360 之間的數字"
    if "ss" in data and type(data["ss"]) is not bool:
        return "大招設定必須是布林值"
    if "label" in data and not isinstance(data["label"], str):
        return "路線名稱必須是文字"
    return ""


ASSIST_SCRIPT = os.path.join(BASE_DIR, "assist.py")
ASSIST_PATTERN = script_pattern("assist", r"( --.*)?")
ASSIST_LOG = os.path.join(DATA_DIR, "assist.log")


def assist_running() -> bool:
    """代打（assist.py）：用主手機，和刷關、每日任務都不能同時跑。"""
    return bool(script_procs(ASSIST_PATTERN))


def training_args(data: Dict[str, Any]) -> Tuple[Optional[List[str]], str]:
    """/api/training/start 的參數 → (farm_training.py 參數, 錯誤訊息)。
    ss（自動 SS）：沒帶／true／"stage1"＝預設（不帶參數）；false／"off" 帶 --no-ss；"stage2" 帶 --ss-mode stage2。"""
    devs = [n for n in (data.get("devices") or []) if n in TRAINING_DEVICES]
    if not devs:
        return None, "至少勾一台裝置"
    mode = SSMODE.parse(data["ss"]) if "ss" in data else "stage1"
    if mode is None:
        return None, "自動 SS 要是 不放、1 段就放、等 2 段"
    return (["--devices", ",".join(devs)] + (["--once"] if data.get("once") else [])
            + (["--no-ss"] if mode == "off" else (["--ss-mode", "stage2"] if mode == "stage2" else []))), ""


def training_running() -> bool:
    """訓練冒險（farm_training.py，終端機啟動）也會用小帳手機和 iPad。"""
    return bool(script_procs(TRAINING_PATTERN))


def training_state() -> Dict[str, Any]:
    """訓練冒險卡片：小帳打完幾個（沒有 NEW）、今天過了幾關、輸了幾個、最後一行日誌。"""
    import datetime as _dt
    today = _dt.datetime.now(_dt.timezone(_dt.timedelta(hours=8))).strftime("%Y-%m-%d")
    led = _read_json(TRAINING_LEDGER) if os.path.isfile(TRAINING_LEDGER) else {}
    accounts = _read_json(BOND_ACCOUNTS) if os.path.isfile(BOND_ACCOUNTS) else {}
    paths = [k for k in accounts if k.split("/")[0] in TRAINING_GROUPS]
    no_new = sum(1 for k in paths if led.get(k, {}).get("status") == "no_new")
    lost = sum(1 for k in paths if led.get(k, {}).get("status") == "lost" and led[k].get("date") == today)
    failed = sum(1 for k in paths if led.get(k, {}).get("status") in ("failed", "fatal", "no_stamina") and led[k].get("date") == today)
    clears, last = 0, ""
    if os.path.isfile(TRAINING_LOG):
        # 過關後停在主選單或冒險選單，兩種都算（ms/screens/training.py 的 kind="done"）
        clears = sum(1 for l in _tail_since(TRAINING_LOG, f"{today} 00:00:00")
                     if "打完回到" in l and l.startswith(f"[{today}") and ("打完回到主選單" in l or "打完回到冒險選單" in l))
        tail = [l for l in _tail(TRAINING_LOG, 40) if "-> " not in l]
        last = tail[-1] if tail else ""
    ids = usb_ids()
    single = {n: led.get(f"device:{n}", {}).get("status") for n in ("ipad", "main16pm")}
    rows = []       # 紀錄版：每個小帳打完了沒（no_new＝沒有 NEW 關卡了）
    for k in sorted(paths):
        r = led.get(k, {})
        st = r.get("status")
        label = re.sub(r"\s*\((?:\d+|ID未知)\)$", "", k.rsplit("/", 1)[-1]).strip()
        rows.append({"path": k, "name": label, "id": accounts[k].get("id"), "group": k.split("/")[0],
                     "status": "done" if st == "no_new" else "lost" if st == "lost" else
                               "failed" if st in ("failed", "fatal", "no_stamina") else "todo",
                     "clears": r.get("clears_total"), "time": r.get("time"), "reason": r.get("reason")})
    return {"running": training_running(), "total": len(paths), "no_new": no_new, "lost": lost, "accounts": rows,
            "failed": failed, "clears_today": clears, "last": last, "single": single,
            "devices": {n: BOND_DEVICE_UDIDS[n] in ids for n in TRAINING_DEVICES}}


def gacha_running() -> bool:
    return bool(script_procs(GACHA_PATTERN))


def gacha_active(now: Any = None) -> bool:
    import datetime as _dt
    tw = _dt.timezone(_dt.timedelta(hours=8))
    now = now or _dt.datetime.now(tw)
    return now < _dt.datetime(*GACHA_END, tzinfo=tw)


def usb_ids() -> List[str]:
    if time.time() - _usb_cache["t"] > 10:
        err = ""
        try:
            out = subprocess.run(["idevice_id", "-l"], capture_output=True, text=True, timeout=4).stdout.split()
        except FileNotFoundError:
            out, err = [], "找不到 idevice_id，沒辦法偵測 USB"
        except Exception as e:
            out, err = [], f"偵測 USB 失敗（{type(e).__name__}）"
        _usb_cache.update(t=time.time(), ids=out, err=err)
    return _usb_cache["ids"]


def usb_error() -> str:
    """上一次 usb_ids() 偵測失敗的原因（空字串＝正常）。失敗時前端不能把每台都標「沒接」。"""
    usb_ids()
    return _usb_cache.get("err") or ""


def gacha_state() -> Dict[str, Any]:
    import datetime as _dt
    if not gacha_active():
        return {"active": False}
    tw = _dt.timezone(_dt.timedelta(hours=8))
    day = (_dt.datetime.now(tw) - _dt.timedelta(hours=4)).strftime("%Y-%m-%d")   # 遊戲 4:00 換日
    led = (_read_json(GACHA_LEDGER) if os.path.isfile(GACHA_LEDGER) else {}).get(day, {})
    accounts = _read_json(BOND_ACCOUNTS) if os.path.isfile(BOND_ACCOUNTS) else {}
    vote = _read_json(GACHA_VOTE) if os.path.isfile(GACHA_VOTE) else {}
    paths = sorted(k for k in accounts if k.split("/")[0] in GACHA_GROUPS)
    total = len(paths)
    cnt = {k: sum(1 for p in paths if led.get(p, {}).get("status") == k) for k in ("got", "already", "failed", "no_market", "no_entry")}
    rows = []
    for k in paths:
        r = led.get(k, {})
        st = r.get("status")
        badge = st in ("got", "already", "no_entry")      # no_entry：已參與完、主選單沒有市場圖示（不用再簽）
        done = badge and r.get("rewards") == "done"
        rows.append({"path": k, "name": re.sub(r"\s*\((?:\d+|ID未知)\)$", "", k.rsplit("/", 1)[-1]).strip(),
                     "id": accounts[k].get("id"), "group": k.split("/")[0],
                     "status": "failed" if st in ("failed", "no_market") else "done" if done else "todo",
                     "badge": badge, "rewards": done, "draws": r.get("draws") or 0, "gifts": r.get("gifts"),
                     "badges": r.get("badges"), "vote": (vote.get(k) or {}).get("status"),
                     "time": r.get("time"), "reason": r.get("reason")})
    last = ""
    if os.path.isfile(GACHA_LOG):
        lines = [l for l in _tail(GACHA_LOG, 30) if "-> tap" not in l and "-> drag" not in l]
        last = lines[-1] if lines else ""
    ids = usb_ids()
    return {"active": True, "running": gacha_running(), "day": day, "total": total, **cnt,
            "left": max(0, total - cnt["got"] - cnt["already"] - cnt["no_entry"]), "last": last,
            "rewards_done": sum(1 for r in rows if r["rewards"]), "draws": sum(r["draws"] for r in rows),
            "vote_todo": sum(1 for r in rows if r["vote"] == "not_drawn"), "accounts": rows,
            "phones": {n: BOND_DEVICE_UDIDS[n] in ids for n in BOND_SMALLS}}


def bond_pool(accounts: Dict[str, Any], groups: List[str], extra: List[str], skip: set) -> List[Dict[str, Any]]:
    """刷羈絆帳號點選（2026-11-24）：A、B 系列全部列出。有資格＝在要刷的群組（A 系列）或 extra_accounts
    （hero_check 確認能進英雄神殿的 B 系列，會自動加進來）；有資格又沒被點掉（bond_skip）才刷。"""
    hero = _read_json(HERO_RESULT) if os.path.isfile(HERO_RESULT) else {}
    rows = []
    for k in sorted(p for p in accounts if p.split("/")[0] in ORB_GROUPS):
        ok = k.split("/")[0] in groups or k in extra
        why = ""
        if not ok:
            h = hero.get(k) or {}
            why = (f"還不能進英雄神殿（突破冒險 {h['progress']}，或階級 40）" if h.get("guess") == "locked" and h.get("progress")
                   else "還不能進英雄神殿" if h.get("guess") == "locked" else "英雄神殿檢查失敗" if h.get("status") == "failed"
                   else "還沒檢查英雄神殿資格")
        rows.append({"path": k, "name": re.sub(r"\s*\((?:\d+|ID未知)\)$", "", k.rsplit("/", 1)[-1]).strip(),
                     "eligible": ok, "picked": ok and k not in skip, "why": why})
    return rows


def bond_groups() -> Dict[str, int]:
    """accounts.json 裡有哪些帳號群組（最上層資料夾）、各有幾個帳號。"""
    accounts = _read_json(BOND_ACCOUNTS) if os.path.isfile(BOND_ACCOUNTS) else {}
    out: Dict[str, int] = {}
    for path in sorted(accounts):
        if "/" in path and path[:1].isdigit() and "作廢" not in path.split("/")[0]:      # 只列編號的群組（「已作廢」這類不列）
            out[path.split("/")[0]] = out.get(path.split("/")[0], 0) + 1
    return out


# ---------- 2026-11-22 升級：結束原因、通知（需要注意）、電量、英雄神殿 ----------
HERO_SCRIPT = os.path.join(BASE_DIR, "hero_check.py")
HERO_RESULT = os.path.join(BASE_DIR, "hero_check.json")
HERO_LOG = os.path.join(BASE_DIR, "hero_check.log")
HERO_STOPFILE = os.path.join(BASE_DIR, "hero_check.stop")
HERO_PATTERN = script_pattern("hero_check", flags_tail("--phones", "--only", "--once", "--recheck"))
HERO_GROUP = "2 羈絆養成"
FAIL_TAGS = ("stop", "stuck", "timeout", "same_tap", "unknown", "lost", "danger", "wrong_account", "error", "home", "fatal")
_batt_cache: Dict[str, Any] = {}


def hero_running() -> bool:
    return bool(script_procs(HERO_PATTERN))


def _tail(path: str, n: int = 4000) -> List[str]:
    """檔案最後 n 行（和 readlines()[-n:] 一樣，但從檔尾往前讀；event.log/bond.log 有好幾 MB，每秒全讀太浪費）。"""
    if n <= 0 or not os.path.isfile(path):
        return []
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            end = f.tell()
            pos, buf, block = end, b"", 65536
            while pos > 0:
                step = min(block, pos)
                pos -= step
                f.seek(pos)
                buf = f.read(step) + buf
                # 要 n 行完整的行：最後一行可能沒有換行，所以多找一個換行當前一行的結尾
                if buf.count(b"\n", 0, len(buf) - 1 if buf.endswith(b"\n") else len(buf)) >= n:
                    break
                block = min(block * 2, 4 << 20)
    except OSError:
        return []
    if not buf:
        return []
    lines = buf.split(b"\n")
    if buf.endswith(b"\n"):
        lines.pop()                 # 檔尾的換行不算一行（readlines 也不會多一個空行）
    if pos > 0:
        lines = lines[1:]           # 第一段可能是半行（也可能切在 UTF-8 字中間）：不要
    return [l.decode("utf-8", errors="replace").rstrip("\r") for l in lines[-n:]]


# ---------- 往回讀到指定的那一行（2026-12-25）：以前固定讀最後幾千行，長的一輪、打得多的日子會少算 ----------
LOG_CAP = 40000                       # 最多往回看幾行
LOG_BLOCK = 256 << 10                 # 一次往回讀多少
LOG_KEEP = 8                          # 最多記住幾個日誌
_LOG_LOCK = threading.Lock()
_LOG_WINS: Dict[str, "_LogWin"] = {}  # 路徑 → 讀過的那一段（最近用到的在後面）
_RUN_MEMO: Dict[str, Tuple[Any, Any]] = {}    # 路徑 → (檔案有沒有變, 上一輪的結果)


class _LogWin:
    """一個日誌已經讀進來的尾段。檔案沒變不開檔；變長只讀新增的部分；變短、換檔、內容對不上才重讀。"""

    def __init__(self, f: Any, st: os.stat_result) -> None:
        self.sig, self.end, self.lines = _log_sig(st), st.st_size, []
        at, buf = self.end, b""
        while at > 0 and b"\n" not in buf:      # 最後一行可能還沒寫完：另外放在 rest
            step = min(65536, at)
            at -= step
            f.seek(at)
            buf = f.read(step) + buf
        cut = buf.rfind(b"\n") + 1
        self.rest, self.pos = buf[cut:], at + cut      # pos＝lines 第一行在檔案的位置
        self._mark(f)

    def _mark(self, f: Any) -> None:
        self.mark_at = max(0, self.end - 4096)
        f.seek(self.mark_at)
        self.mark = f.read(self.end - self.mark_at)

    def grow(self, f: Any, st: os.stat_result) -> bool:
        """接上新增的部分；不是單純變長就回 False（要重讀）。"""
        if st.st_ino != self.sig[0] or not 0 < st.st_size - self.end <= 8 << 20:
            return False
        f.seek(self.mark_at)
        if f.read(len(self.mark)) != self.mark:
            return False
        new = self.rest + f.read(st.st_size - self.end)
        parts = new.split(b"\n")
        self.rest = parts.pop()
        self.lines += _log_decode(parts)
        if len(self.lines) > 2 * LOG_CAP:        # 一直在寫的日誌：太舊的丟掉（剩下的已經是上限，不會再用 pos 往前讀）
            del self.lines[:-LOG_CAP]
            self.pos = max(1, self.pos)          # 前面還有，不算整份
        self.sig, self.end = _log_sig(st), st.st_size
        self._mark(f)
        return True

    def older(self, f: Any) -> None:
        """往前多讀一塊完整的行。"""
        step = LOG_BLOCK
        while True:
            at = max(0, self.pos - step)
            f.seek(at)
            buf = f.read(self.pos - at)
            cut = buf.find(b"\n") + 1 if at > 0 else 0
            if at <= 0 or cut < len(buf):
                break
            step *= 2                            # 一行比一塊還長
        self.lines[:0] = _log_decode(buf[cut:].split(b"\n")[:-1])
        self.pos = at + cut


def _log_sig(st: os.stat_result) -> Tuple[int, int, int]:
    return st.st_ino, st.st_size, st.st_mtime_ns


def _log_decode(rows: List[bytes]) -> List[str]:
    return [l.decode("utf-8", errors="replace").rstrip("\r") for l in rows]


def _log_back(path: str, stop: Callable[[str], bool]) -> Tuple[List[str], str, Any]:
    """從檔尾往回找到第一個 stop 成立的行 → (那一行到檔尾, 狀態, 檔案簽名)。
    狀態：found＝找到；whole＝整份看完都沒有；cut＝看了 LOG_CAP 行還沒找到（更前面的沒看）。"""
    f = None
    with _LOG_LOCK:
        try:
            w = _LOG_WINS.pop(path, None)
            if w is None or w.sig != _log_sig(os.stat(path)):
                f = open(path, "rb")
                st = os.fstat(f.fileno())
                if w is None or not (w.sig == _log_sig(st) or w.grow(f, st)):
                    w = _LogWin(f, st)
            tail = _log_decode([w.rest]) if w.rest else []
            if tail and stop(tail[0]):
                state, out = "found", tail
            else:
                seen = 0                         # 從後面數來看過幾行
                while True:
                    n = len(w.lines)
                    hit = next((i for i in range(n - 1 - seen, max(-1, n - 1 - LOG_CAP), -1) if stop(w.lines[i])), None)
                    seen = min(n, LOG_CAP)
                    if hit is not None or seen >= LOG_CAP or w.pos <= 0:
                        break
                    f = f or open(path, "rb")
                    w.older(f)
                state = "found" if hit is not None else "cut" if n > LOG_CAP or w.pos > 0 else "whole"
                out = w.lines[hit if hit is not None else max(0, n - LOG_CAP):] + tail
            _LOG_WINS[path] = w
            while len(_LOG_WINS) > LOG_KEEP:
                _LOG_WINS.pop(next(iter(_LOG_WINS)))
            return out, state, w.sig
        except OSError:
            return [], "whole", None
        finally:
            if f:
                f.close()


def _older_than(l: str, since: str) -> bool:
    return l.startswith("[20") and l[1:20] < since


def _tail_since(path: str, since: str) -> List[str]:
    """since（「2026-12-25 04:00:00」）以後的行：從檔尾往回讀到第一行更早的為止。"""
    lines, state, _ = _log_back(path, lambda l: _older_than(l, since))
    return lines[1:] if state == "found" else lines


# ---------- 底部日誌列（2026-12-11）：跟著正在跑的任務讀即時日誌，不再讀 10/31 停用舊腳本寫的 telemetry.json ----------
LOG_LABEL = {"event": "活動", "bond": "羈絆", "training": "訓練", "farm": "刷關"}
LOG_TS = re.compile(r"^\[(\d{4}-\d\d-\d\d) (\d\d:\d\d:\d\d)\]|^(\d{4}-\d\d-\d\d) \[(\d\d:\d\d:\d\d)\]")
LOGBAR_LINES = 40
_run_cache: Dict[str, Tuple[float, bool]] = {}


def log_paths() -> Dict[str, str]:
    """日誌列的來源（每次重算：測試會換掉路徑）。event/training 在程式資料夾，bond/farm 在資料資料夾。"""
    return {"event": EVENT_LOG, "bond": BOND_LOG, "training": TRAINING_LOG, "farm": FARM_LOG_PATH}


def log_line_time(line: str) -> Optional[float]:
    """行首時間 → epoch 秒（本機時區）。event/bond/training：「[2026-12-11 02:43:57]」；farm.log：「2026-10-31 [18:10:29]」。"""
    m = LOG_TS.match(line or "")
    if not m:
        return None
    day, hms = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))
    try:
        return time.mktime(time.strptime(f"{day} {hms}", "%Y-%m-%d %H:%M:%S"))
    except (ValueError, OverflowError):
        return None


def _running_cached(name: str, fn: Any, ttl: float = 3.0) -> bool:
    """pgrep 的結果留 3 秒：日誌列每秒問一次，不必每秒開好幾個 pgrep。"""
    hit = _run_cache.get(name)
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    try:
        on = bool(fn())
    except Exception:
        on = False
    _run_cache[name] = (time.time(), on)
    return on


def pick_log(src: str, event_on: bool, bond_on: bool) -> str:
    """選哪個日誌：指定了就用指定的；自動＝活動/連線在跑→event、羈絆在跑→bond、都沒跑→四個裡最近寫過的那個。"""
    paths = log_paths()
    if src in paths:
        return src
    if event_on:
        return "event"
    if bond_on:
        return "bond"
    have = [(os.path.getmtime(p), k) for k, p in paths.items() if os.path.isfile(p)]
    return max(have)[1] if have else "event"


def logbar_state(src: str = "auto") -> Dict[str, Any]:
    """{src, label, auto, lines, t, live}：t＝最後一行行首的時間（解析不到用檔案修改時間），live＝那個任務正在跑。"""
    runners = {"event": event_running, "bond": bond_running, "training": training_running, "farm": farm_running}
    event_on = _running_cached("event", event_running)
    bond_on = _running_cached("bond", bond_running)
    key = pick_log(src, event_on, bond_on)
    path = log_paths()[key]
    lines = _tail(path, LOGBAR_LINES)
    t = next((x for x in (log_line_time(l) for l in reversed(lines)) if x), None)
    if t is None and os.path.isfile(path):
        t = os.path.getmtime(path)
    live = {"event": event_on, "bond": bond_on}.get(key)
    if live is None:
        live = _running_cached(key, runners[key])
    return {"src": key, "label": LOG_LABEL[key], "auto": src not in LOG_LABEL, "lines": lines, "t": t, "live": live}


# ---------- 裝置在線（2026-12-11）：主手機、iPad 走 iphone-use（Wi-Fi），idevice_id 看不到不代表沒接 ----------
ONLINE_SECS = 120


def device_links(ids: List[str], users: Dict[str, str], log_lines: List[str], now: Optional[float] = None) -> Dict[str, str]:
    """{裝置: "usb" | "wifi" | ""}。沒有 USB 時，有下列任一在線證據就算 Wi-Fi 在線：
    裝置鎖有人拿著且 event_status.json 的 meta[裝置].t 在 120 秒內；.debug_captures/event/<裝置>_board.png 120 秒內更新過；
    event.log 最近 120 秒內有「[裝置]」開頭的行。"""
    now = time.time() if now is None else now
    meta: Dict[str, Any] = {}
    try:
        if os.path.isfile(EVENT_STATUS) and now - os.path.getmtime(EVENT_STATUS) <= ONLINE_SECS:
            m = _read_json(EVENT_STATUS).get("meta")
            meta = m if isinstance(m, dict) else {}
    except Exception:
        meta = {}
    seen: Dict[str, float] = {}
    for l in reversed(log_lines):
        t = log_line_time(l)
        if t is None:
            continue
        if now - t > ONLINE_SECS:
            break
        m = re.match(r"^\[[^\]]+\] \[(\w+)\]", l)
        if m:
            seen.setdefault(m.group(1), t)
    out = {}
    for d in BATTLE_DEVICES:
        if BOND_DEVICE_UDIDS.get(d) in ids:
            out[d] = "usb"
            continue
        mt = (meta.get(d) or {}).get("t") if isinstance(meta.get(d), dict) else None
        held_fresh = d in users and isinstance(mt, (int, float)) and now - mt <= ONLINE_SECS
        fn = os.path.join(EVENT_BOARD_DIR, f"{d}_board.png")
        board_fresh = os.path.isfile(fn) and now - os.path.getmtime(fn) <= ONLINE_SECS
        out[d] = "wifi" if (held_fresh or board_fresh or d in seen) else ""
    return out


STOP_PHONE_SAVE = "phone_save_changed"          # 手機上的存檔有變動
STOP_PHONE_UNCHECKED = "phone_save_unchecked"   # 斷線之類，沒查成功，不知道有沒有變動
STOP_PHONE_NOT_KEPT = "phone_save_not_kept"     # 勾了沿用，但手機上不是這個帳號或是舊版：不用勾就能開始
STOP_PHONE_STALE = "phone_save_stale"           # 這個帳號在另一台打過、新存檔還沒同步過來，這台的是舊的
STOP_NO_END = "no_end"                          # 日誌有開始、沒有結束（程式被關掉、當掉）
STOP_TEXT = {STOP_PHONE_SAVE: "手機存檔有變動，已停止（沒有覆蓋、沒有開打）", STOP_PHONE_UNCHECKED: "手機存檔沒查成功，已停止（沒有覆蓋、沒有開打）",
             STOP_PHONE_NOT_KEPT: "不能沿用手機存檔，已停止（沒有覆蓋、沒有開打）", STOP_PHONE_STALE: "這台的存檔是舊的，已停止（沒有覆蓋、沒有開打）"}
PHONE_SAVE_KEY = "手機上的存檔沒有覆蓋"        # 腳本寫在最後一行的固定關鍵字
# runner.note_skip：輪流換帳號時跳過舊存檔，寫在「（停止：…）」前面；第二個數字＝其中兩台都有還沒同步的進度、要人工確認的
SKIP_NOTE = re.compile(r"，跳過 (\d+) 個帳號（另一台打過[^）]*?(?:；其中 (\d+) 個兩台都有還沒同步的進度[^）]*)?）")
STOP_NOTE = re.compile(r"（停止：(.*)）\s*=+\s*$")       # 貪婪：原因裡面也可能有全形括號
ACC_PATH = r"(?:\d+ )?[^\s/：；，（）]{1,20}/[^/]+?\s\((?:\d+|ID未知)\)"       # 「1 羈絆主力/A28 (010160767)」
# 短原因（拿掉開頭的帳號之後）→ 種類。只有認得的「keep」才建議去勾沿用；認不得的一律 unsure，不建議。
# keep＝選 account 那個帳號再勾就可以；saved＝手機上是別的帳號、已經存好；other＝這台記的是別的帳號（有沒有變動還沒查）；
# old＝手機上是舊版；stale＝這台的是舊存檔，等另一台同步過來；unchecked＝沒查成功。saved／other／old 不勾沿用直接開始就好（msctl 會再查一次，有變動照樣停）。
# 句子照 msctl._phone_save_changed／switch；改了那邊，tools/test_console_server.py 會擋下來。
STOP_KINDS = [(re.compile(p), k) for p, k in (
    (r"^(?:手機上的存檔)?在(?:腳本)?上次(?:存回|離開)後有變動(?:$|[，（…])", "keep"),
    (rf"^手機上(?:記錄的帳號)?是 {ACC_PATH}，存檔在(?:腳本)?上次(?:存回|離開)後有變動", "keep"),
    (r"^不知道手機上是哪個帳號，存檔和每個帳號存好的都不一樣", "keep"),
    (r"^手機上的存檔和每個帳號存好的都不一樣，也沒有記錄是哪個帳號", "keep"),
    (r"^手機上現在的存檔是 .*不能當成這個帳號沿用", "saved"),
    (r"^(?:帳號記錄寫的是|腳本上次在這台用的帳號是) .*不能沿用", "other"),
    (r"^手機上現在的是舊版存檔", "old"),
    (r"^兩台都有還沒同步的進度", "unsure"),          # 接上兩台也不會自動同步，要人工確認
    (r"^(?:這個帳號)?在另一台打過[、，]新存檔還沒同步過來", "stale"),
    (r"^(?:關遊戲後)?查不出(?:手機上的)?存檔有沒有變動", "unchecked"),
    (r"^沿用前的標記寫不進去", "unchecked"),
    (r"^要沿用手機上的存檔，但備份或重開遊戲失敗", "unchecked"),
    (r"^遊戲沒關過，先存回時失敗", "unchecked"))]     # msctl 先存回留著的遊戲時斷線之類：手機上的存檔沒動，檢查連線再開始（下次會再判斷一次）


def end_notes(line: str) -> List[Tuple[str, str]]:
    """日誌最後一行「（停止：<裝置> <原因>；<裝置> <原因>）」→ [(裝置, 原因)]（ms/core/runner.end_line）。沒有就是空的。"""
    m = STOP_NOTE.search(line)
    if not m:
        return []
    dev = "|".join(DEV_LABEL)
    out = []
    for x in re.split(rf"(?:；|）（停止：)(?=(?:{dev}) )", m.group(1)):      # 原因裡面也會有「；」：後面接裝置名稱才算下一台
        d = re.match(rf"({dev}) (.*)$", x.strip())
        out.append((d.group(1), d.group(2).strip()) if d else ("", x.strip()))
    return out


def _acc_name(path: str) -> str:
    return re.sub(r"\s*\((?:\d+|ID未知)\)$", "", path.rsplit("/", 1)[-1]).strip()


def phone_save_stop(dev: str, note: str, seg: List[str]) -> Dict[str, Any]:
    """一台「手機上的存檔沒有覆蓋」的註記 → {device, label, account, name, why, kind, can_keep}；kind 見 STOP_KINDS。
    新格式：手機上的存檔沒有覆蓋、沒有開打：<短原因>。舊格式只寫「；原因看上面的「停止」那一行」：
    帳號、原因從那一行（[裝置] 停止：<裝置> 上的／要換 <帳號>：<原因>。…）拿。
    account 是「手機上那一份」是誰的（要沿用就選它）；和這次要換的帳號可能不同，查不出來就留空白，不拿要換的帳號充數。"""
    rest = re.sub(r"^.*?" + PHONE_SAVE_KEY + r"(?:、沒有開打)?", "", note)
    short = rest[1:].strip() if rest.startswith("：") else ""      # 「；原因看上面…」不是原因
    line = next((l for l in reversed(seg[:-1]) if f"[{dev}] 停止：" in l), "")
    d = re.search(rf"(?:上的|要換) ({ACC_PATH})：([^。]*)", line)
    full = d.group(2) if d else ""
    head = re.match(rf"(?:{dev} (?:上的|要換) )?({ACC_PATH})\s*[：，]?\s*", short)
    why = (short[head.end():] if head else short or full).split("。這次沒有覆蓋")[0].strip()
    kind = next((k for p, k in STOP_KINDS if p.search(why)), "")
    if not kind and why.endswith("…"):          # 帳號名稱太長、短原因被截斷：看完整的那一行
        kind = next((k for p, k in STOP_KINDS if p.search(full)), "")
    kind = kind or "unsure"
    a = re.search(rf"(?:，帳號|[；、]{dev}) ({ACC_PATH})", seg[0])            # 這次開始時排的（單人「，帳號 X」、連線「iphone8 X」）
    target = d.group(1) if d else a.group(1) if a else ""
    acc = head.group(1) if head else target
    on_phone = re.compile(rf"(?:手機上(?:記錄的帳號|現在的存檔)?是|帳號記錄寫的是|腳本上次在這台用的帳號是) ({ACC_PATH})")
    hit = on_phone.search(why) or on_phone.search(full)
    if hit:
        acc = hit.group(1)
    elif kind in ("saved", "other") or re.search(r"不知道手機上是哪個帳號|沒有記錄是哪個帳號", why):
        acc = ""
    if kind in ("saved", "other"):              # 「不能當成這個帳號沿用」配上手機上那個帳號的名字會看不懂，改寫清楚
        want = _acc_name(target or (head.group(1) if head else ""))
        why = ("手機上是這個帳號的存檔" if kind == "saved" else "這台上次用的是這個帳號") + (f"，這次要打的是 {want}" if want else "")
    else:
        why = why.split("；兩台都接上")[0]            # 怎麼處理由前端寫，不重複
        why = re.sub(r"^手機上的存檔(?=在)", "", re.sub(r"（[^（）]*）$", "", why).strip())
    return {"device": dev, "label": DEV_LABEL.get(dev, dev), "account": acc, "name": _acc_name(acc),
            "why": why, "kind": kind, "can_keep": kind == "keep"}


def phone_save_code(stops: List[Dict[str, Any]]) -> str:
    """整段的 stop_code：有一台是真的有變動（或認不得）就算有變動，沒有才照 不能沿用 → 舊存檔 → 沒查成功 的順序。"""
    kinds = {s["kind"] for s in stops}
    if not kinds or kinds & {"keep", "unsure"}:
        return STOP_PHONE_SAVE
    if kinds & {"saved", "other", "old"}:
        return STOP_PHONE_NOT_KEPT
    return STOP_PHONE_STALE if "stale" in kinds else STOP_PHONE_UNCHECKED


def is_phone_save_stop(line: str) -> bool:
    """這一行是「手機上的存檔沒覆蓋，也沒開打」：不是打失敗，不算進失敗次數。"""
    return PHONE_SAVE_KEY in line or ("沒有覆蓋" in line and "沒有開打" in line)


# 整輪的開始／結束：時間後面直接接 =====（每個帳號那行中間還有 [裝置]，名字裡有「開始」「結束」也不會認錯）
# 只看任務名稱那一小段（第一個標點之前）：結束行後面的說明會寫「兩台都接上再開始」。
RUN_START = re.compile(r"^\[[^\]]*\] ===== [^，（：；]*開始")
RUN_END = re.compile(r"^\[[^\]]*\] ===== (?:[^，（：；]*|只補資料夾，)結束")


def _seg_counts(seg: List[str]) -> Tuple[int, int, int, str]:
    """一段日誌 → (完成幾個, 失敗幾個, 打輸幾個, 為什麼停；看不出來是空字串)。"""
    body = lambda l: re.sub(r"^\[[^\]]*\]\s*(\[[\w]+\]\s*)?", "", l)
    ok = sum(1 for l in seg if re.search(r"\] 完成 |完成：打了|\] \[\w+\] 完成：", l))
    fail = sum(1 for l in seg if re.search(r"\] (房主|主帳)?失敗：", l) and "已停止" not in l and not is_phone_save_stop(l))
    lost = sum(1 for l in seg if re.search(r"打輸了[：，]", l))
    reason = ""
    for pat, text in ((r"危險畫面", "看到危險畫面（寶珠／購買／接關）停下"), (r"未預期的錯誤", "程式出錯停下"),
                      (r"連續 3 個帳號(出錯|失敗)，全部停止", "連續 3 個帳號出錯，全部停止"),
                      (r"收到停止", "手動停止"), (r"沒有剩下要刷的帳號", None), (r"小帳的帳號都刷完了", "名單刷完了")):
        hit = [l for l in seg if re.search(pat, l)]
        if hit:
            reason = text or body(hit[-1])
            break
    return ok, fail, lost, reason


def _no_end_summary(seg: List[str]) -> Dict[str, Any]:
    """有開始、沒有結束那一行（程式被關掉、當掉）：end＝日誌最後寫到什麼時候。"""
    ok, fail, lost, reason = _seg_counts(seg)
    t = next((m for m in (re.match(r"^\[(\d{4})-(\d\d-\d\d \d\d:\d\d)", l) for l in reversed(seg)) if m), None)
    return {"end": t.group(2) if t else "", "reason": "上次沒有正常結束" + (f"；{reason}" if reason else ""), "ok": ok, "fail": fail, "lost": lost,
            "review": [], "stop_code": STOP_NO_END, "stops": [], "notes": [], "skipped": 0, "skipped_both": 0, "task": _run_task(seg[0], seg[0])}


def _run_task(first: str, last: str) -> str:
    """solo（單人活動）／coop（多台連線）／other。"""
    return "other" if "活動冒險" not in last else "coop" if re.search(r"活動冒險開始（\d+ 台連線", first) else "solo"


CUT_NOTE = "紀錄太長，數字不完整"


def run_summary(path: str, running: bool, recheck: Optional[Callable[[], bool]] = None) -> Optional[Dict[str, Any]]:
    """上一次跑完的結果：幾點結束、為什麼結束、成功幾個、失敗幾個（從紀錄檔最後一段「開始…結束」整理）。
    stop_code＝特別的停法（STOP_*；一般是空字串），stops＝哪幾台、哪個帳號、哪一種，
    notes＝最後一行寫的其他停止原因（例如打完了但存回失敗），skipped＝跳過幾個帳號（另一台打過、還沒同步），
    skipped_both＝其中幾個兩台都有還沒同步的進度、要人工確認，
    task＝solo（單人活動）／coop（多台連線）／other：前端照這些欄位決定怎麼寫，不比對中文。
    recheck＝再查一次有沒有在跑：running 是讀日誌之前查的，剛啟動時日誌已經有開始行，會誤以為沒有正常結束。"""
    if running:
        return None
    lines, state, sig = _log_back(path, lambda l: "] ===== " in l and bool(RUN_START.search(l)))
    with _LOG_LOCK:
        memo = _RUN_MEMO.get(path)
    if sig is not None and memo and memo[0] == sig:
        out = memo[1]
    else:
        out = _run_result(lines, state)
        with _LOG_LOCK:
            _RUN_MEMO.pop(path, None)
            _RUN_MEMO[path] = (sig, out)
            while len(_RUN_MEMO) > LOG_KEEP:
                _RUN_MEMO.pop(next(iter(_RUN_MEMO)))
    if out and out["stop_code"] == STOP_NO_END:      # 最後一次有開始、沒結束，又沒有在跑：不要拿上一輪的結果充數
        forget_procs()                               # 要看「現在」有沒有在跑，不能用這個請求先前查到的
        if recheck and recheck():
            return None
    return copy.deepcopy(out)


def _run_result(lines: List[str], state: str) -> Optional[Dict[str, Any]]:
    """run_summary 的內容；lines、state 是 _log_back 找最近一個 RUN_START 的結果。"""
    end = next((i for i in range(len(lines) - 1, -1, -1) if RUN_END.search(lines[i])), None)
    cut = state == "cut"                             # 太長，沒看到開始那一行：數字不能用
    if end is None:
        if state == "whole":
            return None
        out = _no_end_summary(lines)
        if cut:
            out.update(ok=None, fail=None, lost=None, task="other", reason=out["reason"] + "；" + CUT_NOTE)
        return out
    seg = lines[:end + 1]
    ok, fail, lost, reason = _seg_counts(seg)
    marks = end_notes(seg[-1])
    stops = [phone_save_stop(d, n, seg) for d, n in marks if PHONE_SAVE_KEY in n]
    notes = [" ".join(x for x in (DEV_LABEL.get(d, d), n) if x) for d, n in marks if PHONE_SAVE_KEY not in n]
    kept = PHONE_SAVE_KEY in seg[-1]
    code = phone_save_code(stops) if kept else ""
    tail = STOP_NOTE.sub(" =====", seg[-1])
    skip = SKIP_NOTE.search(tail)
    skipped, both = (int(n or 0) for n in skip.groups()) if skip else (0, 0)
    tail = SKIP_NOTE.sub(" ", tail)
    if kept and reason == "手動停止":
        reason = ""             # 一台停下來，其他台會跟著寫「收到停止」：不是使用者按的
    if notes:                   # 最後一行自己講了原因：比上面猜的清楚
        reason = "；".join(([] if not reason or reason in ("程式出錯停下", "名單刷完了") else [reason]) + notes)
    m = re.search(r"結束：(.+?)\s*=+$", tail)
    if m:                       # 結束那行自己有統計（簽到領獎）：用它，不再另外數
        reason = (reason + "；" if reason and reason != "名單刷完了" else "") + m.group(1)
        ok = fail = lost = None
    elif cut:
        ok = fail = lost = None
        reason = (reason + "；" if reason else "") + CUT_NOTE
    elif not reason and not kept:
        reason = "跑完了"
    if kept:       # 放最前面；同一段還有別的停止原因（危險畫面、程式出錯）照樣接在後面
        who = "、".join(" ".join(x for x in (s["label"], s["name"]) if x) for s in stops)
        reason = STOP_TEXT[code] + (f"：{who}" if who else "") + (f"；{reason}" if reason else "")
    if skipped:
        reason += f"；跳過 {skipped} 個（另一台打過、還沒同步" + (f"；其中 {both} 個兩台都有還沒同步的進度，需要人工確認" if both else "") + "）"
    stopped_dev = [l for l in seg if "這台先停" in l]
    if stopped_dev:
        devs = [m.group(1) if (m := re.match(r"^\[[^\]]*\] \[(\w+)\]", l)) else "" for l in stopped_dev]
        reason += "；" + "、".join(DEV_LABEL.get(d, d) for d in dict.fromkeys(devs) if d) + " 連續出錯先停"
    t = re.match(r"^\[(\d{4})-(\d\d-\d\d \d\d:\d\d)", seg[-1])
    review = [l.split("檢討：", 1)[1] for l in seg if "] 檢討：" in l]          # battle_review.log_batch
    return {"end": t.group(2) if t else "", "reason": reason, "ok": ok, "fail": fail, "lost": lost, "review": review,
            "stop_code": code, "stops": stops, "notes": notes, "skipped": skipped, "skipped_both": both, "task": "other" if cut else _run_task(seg[0], seg[-1])}


# 失敗截圖檔名：.debug_captures/bond/<裝置>/MMDD-HHMMSS_<標籤>.png；超過幾小時的會被 ms/core/capture_retention 轉成同名 .jpg
CAPTURE_NAME_RE = re.compile(r"(\d{4})-(\d{6})_(\w+)\.(png|jpg)")


def _capture_near(dev: str, when: str) -> Optional[str]:
    """失敗那一刻存的截圖（.debug_captures/bond/<裝置>/MMDD-HHMMSS_<標籤>.png 或轉好的 .jpg），前後 20 秒內最近的一張。"""
    import datetime as _dt
    d = os.path.join(BOND_SHOT_DIR, dev)
    try:
        t = _dt.datetime.strptime(when, "%Y-%m-%d %H:%M:%S")
        names = os.listdir(d)
    except (OSError, ValueError):
        return None
    best = None
    for n in names:
        m = CAPTURE_NAME_RE.fullmatch(n)
        if not m or m.group(3) not in FAIL_TAGS:
            continue
        try:
            ft = _dt.datetime.strptime(f"{t.year}{m.group(1)}{m.group(2)}", "%Y%m%d%H%M%S")
        except ValueError:
            continue
        gap = abs((ft - t).total_seconds())
        if gap <= 20 and (best is None or (gap, m.group(4) != "png") < best[0]):   # 同一秒兩種都在（轉檔中）先拿 png
            best = ((gap, m.group(4) != "png"), n)
    return best[1] if best else None


def attention() -> List[Dict[str, Any]]:
    """需要你看一下的事：24 小時內同一個帳號失敗 2 次以上（附失敗截圖）、小帳手機電量低又沒在充電。"""
    import datetime as _dt
    since = (_dt.datetime.now(_dt.timezone(_dt.timedelta(hours=8))) - _dt.timedelta(hours=24)).strftime("%Y-%m-%d %H:%M:%S")
    fails: Dict[tuple, Dict[str, Any]] = {}
    for what, path in (("刷羈絆", BOND_LOG), ("訓練冒險", TRAINING_LOG), ("簽到領獎", GACHA_LOG)):
        cur: Dict[str, str] = {}
        for l in _tail_since(path, since):
            if "失敗：" not in l and "帳號" not in l:      # 先用便宜的比對濾掉大部分的行
                continue
            m = re.match(r"^\[([\d\- :]{19})\] \[(\w+)\] (.*)$", l)
            if not m or m.group(1) < since:
                continue
            t, dev, msg = m.groups()
            a = re.match(r"(?:重試失敗過的帳號：|=====\s*帳號 )(.+?\))", msg)
            if a:
                cur[dev] = a.group(1)
                continue
            f = re.match(r"(?:房主|主帳)?失敗：(.*)", msg)
            if f and dev in cur and "已停止" not in f.group(1) and "收到停止" not in msg and not is_phone_save_stop(msg):
                k = (what, cur[dev])
                e = fails.setdefault(k, {"n": 0})
                e.update(n=e["n"] + 1, t=t, dev=dev, reason=re.sub(r"（(關遊戲|不存回).*?）$", "", f.group(1)))
    out = []
    for (what, path), e in fails.items():
        if e["n"] < 2:
            continue
        name = re.sub(r"\s*\((?:\d+|ID未知)\)$", "", path.rsplit("/", 1)[-1]).strip()
        out.append({"kind": "fail", "what": what, "name": name, "n": e["n"], "time": e["t"][5:16], "reason": e["reason"],
                    "dev": e["dev"], "shot": _capture_near(e["dev"], e["t"])})
    out.sort(key=lambda x: x["time"], reverse=True)
    for name, label in BOND_DEVICE_NAMES.items():
        b = device_battery(name)
        if b and b["level"] is not None and b["level"] < 25 and not b["charging"]:
            out.insert(0, {"kind": "battery", "name": label, "level": b["level"]})
    return out[:8]


def device_battery(dev: str) -> Optional[Dict[str, Any]]:
    """USB 接著的裝置電量（ideviceinfo，60 秒快取）。iPhone 7 低電量會跳 iOS 警告蓋住遊戲（11/21 19:40）。
    BOND_DEVICE_UDIDS 裡的裝置都會查（2026-12-16 起是 iPhone 8、iPhone XS、主手機、iPad；iPhone 7 已退役）。"""
    udid = BOND_DEVICE_UDIDS.get(dev)
    if not udid or udid not in usb_ids():
        return None
    c = _batt_cache.get(dev)
    if c and time.time() - c["t"] < 60:
        return c["v"]
    v = None
    try:
        out = subprocess.run(["ideviceinfo", "-u", udid, "-q", "com.apple.mobile.battery"],
                             capture_output=True, text=True, timeout=4).stdout
        kv = dict(l.split(": ", 1) for l in out.splitlines() if ": " in l)
        if "BatteryCurrentCapacity" in kv:
            v = {"level": int(kv["BatteryCurrentCapacity"]), "charging": kv.get("BatteryIsCharging") == "true",
                 "plugged": kv.get("ExternalConnected") == "true"}
    except Exception:
        v = None
    _batt_cache[dev] = {"t": time.time(), "v": v}
    return v


def hero_state() -> Dict[str, Any]:
    """B 系列：能不能進英雄神殿（hero_check.json）、在不在刷羈絆名單（bond_config extra_accounts）、訓練打了幾關。"""
    res = _read_json(HERO_RESULT) if os.path.isfile(HERO_RESULT) else {}
    cfg = _read_json(BOND_CONFIG) if os.path.isfile(BOND_CONFIG) else {}
    extra = set(cfg.get("extra_accounts") or [])
    accounts = _read_json(BOND_ACCOUNTS) if os.path.isfile(BOND_ACCOUNTS) else {}
    tled = _read_json(TRAINING_LEDGER) if os.path.isfile(TRAINING_LEDGER) else {}
    rows = []
    for k in sorted(p for p in accounts if p.split("/")[0] == HERO_GROUP):
        r = res.get(k) or {}
        prog = r.get("progress")
        st = ("done" if k in extra else "open" if r.get("guess") == "open" else
              "failed" if r.get("status") == "failed" else "locked" if r.get("guess") == "locked" else "todo")
        rows.append({"path": k, "name": re.sub(r"\s*\((?:\d+|ID未知)\)$", "", k.rsplit("/", 1)[-1]).strip(),
                     "id": accounts[k].get("id"), "status": st, "rank": r.get("rank"), "progress": prog,
                     "checked": (r.get("time") or "")[5:16], "reason": r.get("reason"),
                     "clears": (tled.get(k) or {}).get("clears_total")})
    run = hero_running()
    return {"running": run, "stopping": run and os.path.exists(HERO_STOPFILE), "accounts": rows, "in_bond": sum(1 for x in rows if x["status"] == "done"),
            "last": run_summary(HERO_LOG, run, hero_running)}


ORB_GROUPS = ("1 羈絆主力", "2 羈絆養成")


def orbs_state() -> Dict[str, Any]:
    """小帳寶珠（orb_ledger.py 寫的 orbs.json；每日腳本換進帳號時順便讀）。
    還沒有帳本紀錄的帳號，用 msctl 帳號盤點（accounts.json 的 orbs）當起點。"""
    import orb_ledger
    led = orb_ledger.load(os.environ.get("MS_ORB_LEDGER") or "")
    accounts = _read_json(BOND_ACCOUNTS) if os.path.isfile(BOND_ACCOUNTS) else {}
    rows, total, d_day = [], 0, 0
    for k in sorted(p for p in accounts if p.split("/")[0] in ORB_GROUPS):
        hist = list(led.get(k) or [])
        a = accounts[k]
        if a.get("orbs") is not None and a.get("time") and (not hist or hist[0]["t"] > a["time"]):
            hist.insert(0, {"t": a["time"] + (":00" if len(a["time"]) == 16 else ""), "n": int(a["orbs"]), "src": "帳號盤點", "kind": "baseline"})
        sm = orb_ledger.summary(hist)
        if sm.get("n") is not None:
            total += sm["n"]
            d_day += sm.get("d_day") or 0
        rows.append({"path": k, "tier": "A" if k.startswith("1 ") else "B",
                     "name": re.sub(r"\s*\((?:\d+|ID未知)\)$", "", k.rsplit("/", 1)[-1]).strip(),
                     "id": a.get("id"), "n": sm.get("n"), "seen": (sm.get("seen") or "")[5:16],
                     "seen_src": hist[-1]["src"] if hist else "", "d_day": sm.get("d_day"), "d_week": sm.get("d_week"),
                     "drops": [dict(x, t=x["t"][5:16]) for x in sm.get("drops") or []]})
    return {"accounts": rows, "total": total, "d_day": d_day}


def smalls_state(orbs: Dict[str, Any], hero: Dict[str, Any]) -> List[Dict[str, Any]]:
    """每日分頁最下方「全部小帳」：等級、寶珠、隊伍小圖（三顆任務燈由網頁用各任務的帳號清單算）。"""
    accounts = _read_json(BOND_ACCOUNTS) if os.path.isfile(BOND_ACCOUNTS) else {}
    ob = {r["path"]: r for r in orbs.get("accounts") or []}
    hr = {r["path"]: r for r in hero.get("accounts") or []}
    try:
        import team_snap
        teams = team_snap.load()
    except Exception:
        teams = {}
    try:
        import orb_ledger
        ranks = orb_ledger.load(orb_ledger.RANKS)
    except Exception:
        ranks = {}
    badges = _badges_last()
    rows = []
    for k in sorted(p for p in accounts if p.split("/")[0] in ORB_GROUPS):
        a, o, t = accounts[k], ob.get(k) or {}, teams.get(k) or {}
        # 階級：每日腳本順便讀的（ranks.json）＞英雄神殿檢查＞11/04 帳號盤點；都標來源與時間
        rk, h = ranks.get(k) or {}, hr.get(k) or {}
        if rk.get("rank") is not None:
            rank, rank_t, rank_src = rk["rank"], (rk.get("t") or "")[5:16], rk.get("src") or ""
        elif h.get("rank") is not None:
            rank, rank_t, rank_src = h["rank"], h.get("checked") or "", "英雄神殿檢查"
        else:
            rank, rank_t, rank_src = a.get("rank"), (a.get("time") or "")[5:16], "帳號盤點"
        rows.append({"path": k, "tier": "A" if k.startswith("1 ") else "B", "group": k.split("/")[0],
                     "name": re.sub(r"\s*\((?:\d+|ID未知)\)$", "", k.rsplit("/", 1)[-1]).strip(),
                     "id": a.get("id"), "login": a.get("login_name"), "rank": rank, "rank_t": rank_t, "rank_src": rank_src,
                     "orbs": o.get("n"), "orbs_seen": o.get("seen"), "orbs_src": o.get("seen_src"), "orbs_d": o.get("d_day"),
                     "team_t": (t.get("t") or "")[5:16], "team_src": t.get("src"),
                     "badges": (badges.get(k) or {}).get("n"), "badges_t": (badges.get(k) or {}).get("t")})
    return rows


def _badges_last() -> Dict[str, Dict[str, Any]]:
    """臨時（2026-11-24）：每個帳號最後一次讀到的任選徽章數（gacha_signin_ledger.json，按日期由舊到新覆蓋）。"""
    try:
        led = _read_json(GACHA_LEDGER)
    except Exception:
        return {}
    out: Dict[str, Dict[str, Any]] = {}
    for day in sorted(led or {}):
        for path, r in (led[day] or {}).items():
            if isinstance(r, dict) and r.get("badges") is not None:
                out[path] = {"n": int(r["badges"]), "t": day[5:] + " " + (r.get("time") or "")[:5]}
    return out


# ---------- 統計（2026-11-29）：每日分頁「統計」散布圖的縱軸資料，GET /api/stats ----------
# 使用者只要散布圖（橫軸階級、縱軸寶珠或近 7 天增加）。寶珠數在 smalls 裡，這裡只算每帳號的近 7 天增加。
# 結果依帳本修改時間快取。
GAIN_DAYS = 7
_stats_cache: Dict[str, Any] = {"key": None, "v": None}


def _game_day(t: str) -> str:
    """'YYYY-MM-DD HH:MM[:SS]' → 遊戲日（4:00 換日）。"""
    import datetime as _dt
    d = _dt.datetime.strptime(t[:16], "%Y-%m-%d %H:%M") - _dt.timedelta(hours=4)
    return d.strftime("%Y-%m-%d")


def stats_gain(led: Dict[str, List[Dict[str, Any]]], paths: List[str], today: str, days: int = GAIN_DAYS) -> Dict[str, Optional[int]]:
    """每帳號最近 days 個遊戲日（含今天）寶珠增加的合計：相鄰兩筆差值 > 0 才加（花掉的不扣）。
    區間第一筆和區間前最後一筆比；區間內沒有任何紀錄就是 None（散布圖不畫）。"""
    import datetime as _dt
    start = (_dt.date.fromisoformat(today) - _dt.timedelta(days=days - 1)).isoformat()
    out: Dict[str, Optional[int]] = {}
    for p in paths:
        rows = sorted((r for r in (led.get(p) or []) if r.get("n") is not None and r.get("t")), key=lambda r: r["t"])
        prev, gain, seen = None, 0, False
        for r in rows:
            gd = _game_day(r["t"])
            if gd > today:
                break
            if gd >= start:
                seen = True
                if prev is not None and r["n"] > prev:
                    gain += r["n"] - prev
            prev = r["n"]
        out[p] = gain if seen else None
    return out


def stats_state() -> Dict[str, Any]:
    import datetime as _dt
    import orb_ledger
    orb_path = os.environ.get("MS_ORB_LEDGER") or orb_ledger.LEDGER
    files = (orb_path, BOND_ACCOUNTS)
    now = _dt.datetime.now(_dt.timezone(_dt.timedelta(hours=8)))
    today = _game_day(now.strftime("%Y-%m-%d %H:%M"))
    key = (today,) + tuple(os.path.getmtime(f) if os.path.isfile(f) else 0 for f in files)
    if _stats_cache["key"] == key:
        return _stats_cache["v"]
    accounts = (_read_json(BOND_ACCOUNTS) if os.path.isfile(BOND_ACCOUNTS) else {}) or {}
    paths = sorted(p for p in accounts if p.split("/")[0] in ORB_GROUPS)
    v = {"today": today, "days": GAIN_DAYS, "gain": stats_gain(orb_ledger.load(orb_path), paths, today)}
    _stats_cache.update(key=key, v=v)
    return v


# ---------- 裝置鎖（2026-11-23）：不同任務可以同時跑在不同裝置上 ----------
DEV_LABEL = {"iphone8": "iPhone 8", "iphonexs": "iPhone XS", "iphone7": "iPhone 7", "ipad": "iPad", "main16pm": "主手機"}   # iphone7 留著：舊紀錄／舊程式的名稱


def _lock_task(o: Dict[str, Any]) -> str:
    """鎖裡寫的任務名稱。fruit_top10.py 不在 ms/core/orbs.py 的 SRC_NAMES，鎖裡寫的是檔名，這裡換成看得懂的。"""
    t = o.get("task") or ""
    return "讀取 TOP10" if t == os.path.basename(TOP10_SCRIPT) else t


def device_users() -> Dict[str, str]:
    """{裝置: 正在用它的任務}。讀腳本拿的裝置鎖（msctl/devlock.py）；刷關／代打也算佔用主手機。"""
    out: Dict[str, str] = {}
    try:
        msctl_dir = os.path.join(os.path.dirname(os.path.dirname(BASE_DIR)), "msctl")
        if msctl_dir not in sys.path:
            sys.path.insert(0, msctl_dir)
        import devlock
        out = {n: (_lock_task(o) or "別的腳本") for n, o in devlock.devices_in_use().items()}
    except Exception:
        pass
    if "main16pm" not in out:
        if farm_running():
            out["main16pm"] = "刷關"
        elif assist_running():
            out["main16pm"] = "代打"
    # 舊版程式（11-23 以前啟動、不拿鎖）還在跑：照它的參數把會用到的裝置都算佔用
    for pat, task, flag, default in ((BOND_PATTERN, "刷羈絆", "", ("ipad", "main16pm", "iphone8", "iphonexs")),
                                     (TRAINING_PATTERN, "訓練冒險", "--devices", ("ipad", "iphone8")),
                                     (GACHA_PATTERN, "簽到領獎", "--phones", BOND_SMALLS),
                                     (HERO_PATTERN, "英雄神殿檢查", "--phones", BOND_SMALLS),
                                     (TOP10_PATTERN, "讀取 TOP10", "--device", FR.FRUIT_DEVICES)):
        if task in out.values():
            continue
        for args in _running_args(pat):
            devs = list(default)
            if flag and flag in args and args.index(flag) + 1 < len(args):
                devs = args[args.index(flag) + 1].split(",")
            for d in devs:
                out.setdefault(d, task)
    return out


def _running_args(pattern: str) -> List[List[str]]:
    """符合 pattern 的 Python 程式的參數（每個程式一份）。"""
    try:
        return [line.split() for _, line in script_procs(pattern)]
    except Exception:
        return []


def accounts_busy() -> Dict[str, str]:
    """{帳號路徑: 正在用它的任務}（腳本拿的帳號鎖）。全部小帳那一區用來標「正在跑」。"""
    try:
        import devlock
        return {o["account"]: _lock_task(o) for o in devlock.accounts_in_use() if o.get("account")}
    except Exception:
        return {}


def accounts_by_device() -> Dict[str, str]:
    """{裝置: 正在用的帳號路徑}。兩台小帳跑同一種任務時，任務名稱分不出是哪一台，要看帳號鎖記的裝置。"""
    try:
        import devlock
        return {o["device"]: o["account"] for o in devlock.accounts_in_use() if o.get("device") and o.get("account")}
    except Exception:
        return {}


def busy_msg(devs: List[str], users: Optional[Dict[str, str]] = None) -> Optional[str]:
    """要用的裝置有被別的任務佔用就回傳說明，都空著回 None。"""
    users = device_users() if users is None else users
    hit = [f"{DEV_LABEL.get(d, d)} 正在跑{users[d]}" for d in devs if d in users]
    return ("、".join(hit) + "，先換別台或等它結束") if hit else None


def any_task_running() -> List[str]:
    names = []
    for ok, n in ((farm_running, "刷關"), (bond_running, "刷羈絆"), (training_running, "訓練冒險"),
                  (gacha_running, "簽到領獎"), (hero_running, "英雄神殿檢查"), (assist_running, "代打"),
                  (event_running, "活動冒險"), (top10_running, "讀取 TOP10")):
        if ok():
            names.append(n)
    return names


def bond_set(**kw: Any) -> Dict[str, Any]:
    cfg = _read_json(BOND_CONFIG) if os.path.isfile(BOND_CONFIG) else {}
    cfg.update(kw)
    _write_json(BOND_CONFIG, cfg)
    return cfg


def board_path() -> Optional[str]:
    """最新的決策畫面：各腳本存的位置不同，取最新的一張。"""
    cands = [p for p in [LATEST_IMG_PATH, TEAM_CHECK_IMG_PATH, *ALT_BOARD_PATHS] if os.path.isfile(p)]
    if cands:
        return max(cands, key=os.path.getmtime)
    return FALLBACK_IMG_PATH if os.path.isfile(FALLBACK_IMG_PATH) else None


STORAGE_TTL = 60.0
_storage_cache: Dict[str, Any] = {"t": 0.0, "count": 0, "bytes": 0}


def _captures_size() -> Tuple[int, int]:
    """暫存截圖的 (檔案數, 位元組)。/api/telemetry 每秒都問，整個資料夾走一遍很貴：快取 60 秒（清理後歸零重算）。"""
    if time.time() - _storage_cache["t"] < STORAGE_TTL:
        return _storage_cache["count"], _storage_cache["bytes"]
    total_bytes = 0
    file_count = 0
    if os.path.isdir(CAPTURES_DIR):
        for root, _, files in os.walk(CAPTURES_DIR):
            for f in files:
                if f.endswith((".png", ".jpg", ".tmp")):
                    try:
                        total_bytes += os.path.getsize(os.path.join(root, f))
                        file_count += 1
                    except OSError:
                        pass
    _storage_cache.update(t=time.time(), count=file_count, bytes=total_bytes)
    return file_count, total_bytes


PURGE_KEEP = {"latest_board.png", "current_team_check.png", "deploy_373.png"}
# 指揮艙「清理暫存」整個不碰的子資料夾：avatars＝隊伍頭像；shots＝出手截圖＋shots.jsonl／runs.jsonl
# （board_v4 重訓與離線重播唯一的來源，2026-12-15 起圖片也不刪）
PURGE_SKIP_DIRS = ("avatars", "shots")


def purge_captures() -> int:
    """清 .debug_captures 底下的圖片和影片（子資料夾 bond/、fight/、event/… 也清）；留目前畫面三張，
    PURGE_SKIP_DIRS 整個子樹不碰，.json／.jsonl 這類紀錄都不刪，bond/<裝置>/now.png（各裝置目前畫面）和 capture_retention 的受保護檔
    （HUD 標註來源、測試／fixture 出處）也不刪。回刪了幾個檔。
    受保護清單讀不到就丟例外、一個都不刪（呼叫端回錯誤）。"""
    from ms.core import capture_retention as CR
    n = 0
    if not os.path.isdir(CAPTURES_DIR):
        return n
    protected = CR.protected_keys(BASE_DIR)          # 讀不到 → 例外，下面一個都還沒刪
    bond = os.path.abspath(os.path.join(CAPTURES_DIR, "bond"))
    skip = {os.path.abspath(os.path.join(CAPTURES_DIR, d)) for d in PURGE_SKIP_DIRS}
    for root, dirs, files in os.walk(CAPTURES_DIR):
        dirs[:] = [d for d in dirs if os.path.abspath(os.path.join(root, d)) not in skip]
        in_bond_dev = os.path.dirname(os.path.abspath(root)) == bond
        for fname in files:
            if (root == CAPTURES_DIR and fname in PURGE_KEEP) or not fname.endswith((".png", ".jpg", ".tmp", ".mp4", ".mov")):
                continue  # 只刪圖片和影片；紀錄檔要留
            if in_bond_dev and (fname == "now.png" or CR.is_protected(os.path.basename(root), fname, protected)):
                continue  # 各裝置目前畫面 now.png、受保護的 bond 截圖（和 capture_retention 同一份清單）
            try:
                os.remove(os.path.join(root, fname))
                n += 1
            except OSError:
                pass
    return n


def get_storage_stats(fresh: bool = False) -> Dict[str, Any]:
    if fresh:
        _storage_cache["t"] = 0.0
    file_count, total_bytes = _captures_size()
    bp = board_path()          # 決策畫面的時間、刷關狀態每次都即時算（前端靠 board_mtime 換圖）
    return {
        "file_count": file_count,
        "total_mb": round(total_bytes / (1024 * 1024), 2),
        "board_mtime": os.path.getmtime(bp) if bp and bp != FALLBACK_IMG_PATH else 0.0,
        "farm_running": farm_running(),
        "farm_exit": farm_exit_code(),
    }


# ---------------------------------------------------------------------------
# 隊伍頭像：從戰鬥畫面最下方的四張角色圖裁切（不靠 OCR，也不用腳本配合）。
# 座標在 552×1200 畫面上量過，用 4 張不同關卡的戰鬥截圖驗證；往內縮一點避開左上的回合數字徽章。
# ---------------------------------------------------------------------------
DECK_BOXES = {1: (0.060, 0.742, 0.200, 0.818), 2: (0.250, 0.742, 0.392, 0.818),
              3: (0.440, 0.742, 0.578, 0.818), 4: (0.628, 0.742, 0.768, 0.818)}


def looks_like_battle(im: Any) -> bool:
    """戰鬥畫面最下方有一條金橘色的隊伍列（BATTLE n、道具數）；不是的畫面不能裁頭像。"""
    w, h = im.size
    gold = total = 0
    for gy in range(int(0.835 * h), int(0.885 * h), 4):
        for gx in range(int(0.04 * w), int(0.96 * w), 6):
            r, g, b = im.getpixel((gx, gy))[:3]
            total += 1
            if r > 190 and 110 < g < 215 and b < 90:
                gold += 1
    return total > 0 and gold / total > 0.20


def crop_team_avatars(im: Any) -> bool:
    im = im.convert("RGB")
    if not looks_like_battle(im):
        return False
    w, h = im.size
    os.makedirs(AVATARS_DIR, exist_ok=True)
    for slot, (x1, y1, x2, y2) in DECK_BOXES.items():
        crop = im.crop((int(x1 * w), int(y1 * h), int(x2 * w), int(y2 * h)))
        tmp = os.path.join(AVATARS_DIR, f"slot_{slot}.tmp.png")
        crop.save(tmp, format="PNG")
        os.replace(tmp, os.path.join(AVATARS_DIR, f"slot_{slot}.png"))
    return True


def avatars_version() -> float:
    best = 0.0
    for s in range(1, 5):
        p = os.path.join(AVATARS_DIR, f"slot_{s}.png")
        if os.path.isfile(p):
            best = max(best, os.path.getmtime(p))
    return best


# ---------------------------------------------------------------------------
# 統計記憶：腳本沒在跑時，仍顯示「上次」的成績與運氣，不會一下有一下沒有。
# ---------------------------------------------------------------------------
_MEM_LOCK = threading.Lock()


def remember_stats(tel: Dict[str, Any]) -> Dict[str, Any]:
    stage = tel.get("for_stage") or tel.get("stage") or tel.get("cfg_stage")
    sess = tel.get("session")
    with _MEM_LOCK:
        try:
            mem = _read_json(STATS_MEMORY_PATH) if os.path.isfile(STATS_MEMORY_PATH) else {}
        except Exception:
            mem = {}
        if stage and isinstance(sess, dict) and (sess.get("runs_done") or sess.get("luck") is not None):
            entry = mem.get(stage, {})
            ts = tel.get("timestamp") or time.time()
            changed = False
            if sess.get("runs_done") and entry.get("session") != sess:
                entry["session"] = sess
                entry["session_t"] = ts
                changed = True
            if sess.get("luck") is not None and entry.get("luck") != sess.get("luck"):
                entry["luck"] = sess["luck"]
                entry["luck_t"] = ts
                changed = True
            if changed:
                mem[stage] = entry
                try:
                    _write_json(STATS_MEMORY_PATH, mem)
                except OSError:
                    pass
        return mem.get(stage, {}) if stage else {}


# ---------------------------------------------------------------------------
# 即時畫面（iPhone 鏡像 App）與畫面分析
# ---------------------------------------------------------------------------
def fetch_feed(path: str, timeout: float = 1.2) -> Optional[tuple]:
    try:
        with urllib.request.urlopen(FEED_URL + path, timeout=timeout) as r:
            return r.read(), dict(r.headers)
    except (urllib.error.URLError, OSError, ValueError):
        return None


def live_status() -> Dict[str, Any]:
    got = fetch_feed("/status", timeout=0.8)
    if not got:
        return {"available": False, "reason": "沒有偵測到「iPhone 鏡像」App（或它還沒更新成可提供即時畫面的版本）"}
    try:
        st = json.loads(got[0].decode("utf-8"))
    except Exception:
        return {"available": False, "reason": "鏡像 App 回應格式不對"}
    st["available"] = bool(st.get("ok"))
    if not st["available"]:
        st["reason"] = st.get("reason") or "鏡像 App 目前沒有手機畫面"
    return st


def physics_constants() -> Dict[str, Any]:
    try:
        from ms_pilot.core import physics as P
        return {"screen": list(P.SCREEN_PX), "bounds": list(P.BOARD_BOUNDS), "ball_r": P.BALL_R_PX}
    except Exception:
        return {"screen": [552, 1200], "bounds": [0.03, 0.97, 0.17, 0.69], "ball_r": 28.0}


def analyze_image(im: Any) -> Dict[str, Any]:
    """黑洞、黃色方塊：用腳本同一套視覺函式。"""
    out: Dict[str, Any] = {"holes": [], "blocks": [], "error": None}
    try:
        from ms_pilot.core.vision import detect_black_holes, detect_energy_blocks
        im = im.convert("RGB")
        if im.size != (552, 1200):
            im = im.resize((552, 1200))
        out["holes"] = [list(h) for h in detect_black_holes(im)]
        out["blocks"] = [list(b) for b in detect_energy_blocks(im)]
    except Exception as e:
        out["error"] = str(e)
    return out


# 測試新介面時可用 MS_CONSOLE_HTML=console_v3.html 指到另一份頁面，不動正式的 console.html
HTML_PATH = os.path.join(BASE_DIR, os.environ.get("MS_CONSOLE_HTML") or "console.html")


def load_page() -> bytes:
    """Read console.html on every request so UI edits show up without restarting the server."""
    with open(HTML_PATH, "rb") as f:
        return f.read()


class ConsoleHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        return

    def _send(self, code: int, body: bytes, ctype: str, extra: Optional[Dict[str, str]] = None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass        # 瀏覽器在回應送完前就關了連線（換頁、重新整理），不是錯誤

    def _json(self, obj: Any) -> None:
        self._send(200, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def _file(self, path: Optional[str], ctype: str = "image/png") -> None:
        if path and os.path.isfile(path):
            with open(path, "rb") as f:
                self._send(200, f.read(), ctype)
        else:
            self._send(404, b"", "text/plain")

    def _bond_live(self, dev: str) -> None:
        """鏡像 App 的 USB 即時畫面（手機硬體編碼，不走 iphone-use 截圖）。拿不到回 503，網頁改用腳本截圖。"""
        name = device_name_for(dev) if dev in BOND_DEVICE_NAMES else None
        got = fetch_feed("/frame.jpg?" + urlencode({"dev": name, "w": 1400 if dev == "ipad" else 360}), timeout=1.5) if name else None
        if not got:
            return self._send(503, b"", "text/plain")
        data = got[0]
        try:
            from PIL import Image
            with Image.open(io.BytesIO(data)) as im:
                W, H = im.size
                if dev == "ipad" and W > H:   # 橫放的 iPad：只留中間的遊戲直條
                    im = im.convert("RGB").crop((int(W * 0.3025), int(H * 0.0334), int(W * 0.6975), H))
                    im.thumbnail((360, 720))
                    buf = io.BytesIO(); im.save(buf, "JPEG", quality=78); data = buf.getvalue()
        except Exception:
            return self._send(503, b"", "text/plain")
        self._send(200, data, "image/jpeg")

    def _bond_shot(self, dev: str) -> None:
        """刷羈絆裝置的最新截圖，縮成縮圖；iPad 只留中間的遊戲直條。寫入中讀到半張圖就回 404，網頁保留上一張。"""
        path = os.path.join(BOND_SHOT_DIR, dev, "now.png") if dev in BOND_DEVICE_NAMES else None
        if not path or not os.path.isfile(path):
            return self._send(404, b"", "text/plain")
        try:
            from PIL import Image
            with Image.open(path) as im:
                im = im.convert("RGB")
                if dev == "ipad":
                    W, H = im.size
                    im = im.crop((int(W * 0.3025), int(H * 0.0334), int(W * 0.6975), H))
                im.thumbnail((360, 720))
                buf = io.BytesIO()
                im.save(buf, "JPEG", quality=78)
            self._send(200, buf.getvalue(), "image/jpeg", {"X-Shot-Age-S": str(int(time.time() - os.path.getmtime(path)))})
        except Exception:
            self._send(404, b"", "text/plain")

    def do_GET(self):
        u = urlparse(self.path)
        p = u.path
        if p == "/":
            self._send(200, load_page(), "text/html; charset=utf-8")
        elif p == "/api/assist/state":
            try:
                self._json(assist_state())
            except (OSError, ValueError):
                self._json({"status": "ERROR", "error": "無法讀取協助狀態，請稍後重試"})
        elif p == "/api/assist/running":
            self._json({"running": assist_running()})
        elif p == "/api/assist/frame.png":
            try:
                self._file(assist_frame_path())
            except (OSError, ValueError):
                self._send(404, b"", "text/plain")
        elif p == "/api/config":
            cfg = {}
            if os.path.isfile(CONFIG_PATH):
                with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                    cfg = json.load(f)
            self._json(cfg)
        elif p == "/api/stages":
            self._json(list_stages())
        elif p == "/api/telemetry":
            # 2026-12-11：不再讀 telemetry.json（10/31 起只有停用的舊刷關腳本會寫）；舊刷關戰鬥欄位（status、candidates…）都不給
            tel: Dict[str, Any] = {}
            tel["logbar"] = logbar_state((parse_qs(u.query).get("log") or ["auto"])[0])
            tel["storage"] = get_storage_stats()
            try:
                tel["mode"] = _read_json(CONTROL_PATH).get("mode", "auto")
            except Exception:
                tel["mode"] = "auto"
            try:
                tel["cfg_stage"] = _read_json(CONFIG_PATH).get("stage")
            except Exception:
                pass
            tel["for_stage"] = tel.get("cfg_stage")       # 頁面用 for_stage === 目前關卡 判斷「這一關的紀錄」
            tel["avatars_v"] = avatars_version()
            tel["memory"] = remember_stats(tel)
            self._json(tel)
        elif p == "/api/board.png":
            self._file(board_path())
        elif p == "/api/live/status":
            self._json(live_status())
        elif p == "/api/live.jpg":
            got = fetch_feed("/frame.jpg")
            if got:
                age = got[1].get("X-Frame-Age-Ms", "")
                self._send(200, got[0], "image/jpeg", {"X-Frame-Age-Ms": age})
            else:
                self._send(503, b"", "text/plain")
        elif p == "/api/bond/live.jpg":
            self._bond_live((parse_qs(u.query).get("dev") or [""])[0])
        elif p == "/api/bond/shot.png":
            dev = (parse_qs(u.query).get("dev") or [""])[0]
            self._bond_shot(dev)
        elif p == "/api/bond/state":
            with proc_snapshot():
                state = bond_state()
            self._json(state)
        elif p == "/api/phones":
            self._json({"phones": phones_state()})
        elif p == "/api/battle/state":
            with proc_snapshot():
                state = battle_state()
            self._json(state)
        elif p == "/api/event/board.png":
            dev = (parse_qs(u.query).get("dev") or [""])[0]
            fn = os.path.join(EVENT_BOARD_DIR, f"{dev}_board.png") if dev in BATTLE_DEVICES else ""
            if fn and os.path.isfile(fn):
                with open(fn, "rb") as f:
                    self._send(200, f.read(), "image/png")
            else:
                self._send(404, b"", "text/plain")
        elif p == "/api/fruit/state":
            with proc_snapshot():
                state = fruit_state((parse_qs(u.query).get("account") or [""])[0])
            self._json(state)
        elif p == "/api/stats":
            self._json(stats_state())
        elif p == "/api/team.jpg":
            # 帳號資訊彈窗的隊伍小圖（team_snap.py 存的）
            try:
                import team_snap
                ent = team_snap.load().get((parse_qs(u.query).get("p") or [""])[0]) or {}
                fn = os.path.join(team_snap.TEAM_DIR, os.path.basename(ent.get("file") or ""))
            except Exception:
                fn = ""
            if fn and os.path.isfile(fn):
                with open(fn, "rb") as f:
                    self._send(200, f.read(), "image/jpeg")
            else:
                self._send(404, b"", "text/plain")
        elif p == "/api/capture.png":
            q = parse_qs(u.query)
            dev, fn = (q.get("dev") or [""])[0], os.path.basename((q.get("f") or [""])[0])
            m = CAPTURE_NAME_RE.fullmatch(fn)
            if dev in BOND_DEVICE_UDIDS and m:
                self._file(os.path.join(BOND_SHOT_DIR, dev, fn), "image/jpeg" if m.group(4) == "jpg" else "image/png")
            else:
                self._send(404, b"", "text/plain")
        elif p == "/api/physics":
            self._json(physics_constants())
        elif p == "/api/analyze":
            src = (parse_qs(u.query).get("src") or ["board"])[0]
            try:
                from PIL import Image
                if src == "live":
                    got = fetch_feed("/frame.jpg")
                    if not got:
                        self._json({"holes": [], "blocks": [], "error": "沒有即時畫面"})
                        return
                    im = Image.open(io.BytesIO(got[0]))
                else:
                    bp = board_path()
                    im = Image.open(bp) if bp else None
                self._json(analyze_image(im) if im else {"holes": [], "blocks": [], "error": "沒有畫面"})
            except Exception as e:
                self._json({"holes": [], "blocks": [], "error": str(e)})
        elif p.startswith("/api/avatar/"):
            self._file(os.path.join(AVATARS_DIR, f"slot_{os.path.basename(p)}.png"))
        else:
            self._send(404, b"", "text/plain")

    def do_POST(self):
        global FARM_PROC, FARM_EXIT
        p = urlparse(self.path).path
        seen = dict(STOPS)            # 請求進來時按過幾次停止（排隊、查 iPad 狀態的那幾秒內又按了，就不啟動）
        length = int(self.headers.get("Content-Length", "0") or 0)
        if p == "/api/assist/decision":
            try:
                data = json.loads(self.rfile.read(length).decode("utf-8"))
                with ASSIST_DECISION_LOCK:
                    error = validate_assist_decision(data, assist_state())
                    if error:
                        self._json({"ok": False, "error": error})
                        return
                    _write_json(ASSIST_DECISION_PATH, data)
                self._json({"ok": True})
            except (UnicodeError, ValueError):
                self._json({"ok": False, "error": "決定或協助狀態不是有效的 JSON 資料"})
            except OSError:
                self._json({"ok": False, "error": "無法讀寫協助資料，請稍後重試"})
            return
        raw = self.rfile.read(length).decode("utf-8") if length else "{}"
        if p.endswith("/start") and p not in ("/api/battle/start", "/api/event/start") or p == "/api/start_farm":
            err = keep_phone_save_refused(raw)
            if err:
                self._json({"ok": False, "msg": err})
                return
        if p.endswith("/start") or p == "/api/start_farm":
            _main_ready.ok = False
            try:
                with START_LOCK:
                    self._post_action(p, raw, seen)
            except NeedMain:                   # 檢查都過了、還沒啟動任何東西：先連主手機（不佔 START_LOCK，別台照樣能開始）
                why = connect_main_for(seen, {"/api/battle/start": ("event", "farm"), "/api/event/start": ("event",), "/api/start_farm": ("farm",)}.get(
                    p, (p.split("/")[2],)))
                if why:
                    self._json({"ok": False, "msg": why})
                    return
                _main_ready.ok = True
                with START_LOCK:
                    self._post_action(p, raw, seen)
            finally:
                _main_ready.ok = False
        else:
            self._post_action(p, raw, seen)

    def _launch(self, kind: str, seen: Dict[str, int], args: List[str], env: Dict[str, str], log: str, stopfile: str = "",
                stdout: bool = False, **extra: Any) -> None:
        """啟動並回應：{ok: true, …extra} 或 {ok: false, msg}。"""
        _, err = launch_script(kind, seen, [sys.executable, *args], env, log, stopfile, stdout)
        self._json({"ok": False, "msg": err} if err else {"ok": True, **extra})

    def _post_action(self, p: str, raw: str, seen: Dict[str, int]) -> None:
        if p in ("/api/phone/connect", "/api/phone/renew", "/api/phone/disconnect"):
            self._json(phone_action({"connect": "連接", "renew": "續簽", "disconnect": "關閉"}[p.rsplit("/", 1)[1]], json.loads(raw or "{}")))
        elif p == "/api/config":
            data = json.loads(raw)
            cur_cfg = _read_json(CONFIG_PATH) if os.path.isfile(CONFIG_PATH) else {}
            for k, v in data.items():
                if k not in STAGE_IDENTITY_KEYS:
                    cur_cfg[k] = v
            _write_json(CONFIG_PATH, cur_cfg)
            self._json({"ok": True, "config": cur_cfg})
        elif p == "/api/create_stage":
            try:
                data = json.loads(raw)
            except json.JSONDecodeError:
                self._json({"ok": False, "msg": "關卡資料不是有效的 JSON"})
                return
            if isinstance(data, dict) and isinstance(data.get("id"), str):
                data["id"] = os.path.basename(data["id"])
            # 同時新增相同代號時，驗證與寫入必須在同一把鎖內，避免覆蓋。
            with CREATE_STAGE_LOCK:
                try:
                    existing_ids = {f[:-5] for f in os.listdir(STAGES_DIR) if f.endswith(".json")}
                    preset, msg = validate_new_stage(data, existing_ids)
                    if preset is None:
                        self._json({"ok": False, "msg": msg})
                        return
                    _write_json(os.path.join(STAGES_DIR, f"{preset['id']}.json"), preset)
                except OSError:
                    self._json({"ok": False, "msg": "無法儲存關卡設定，請確認關卡資料夾可寫入後重試"})
                    return
            self._json({"ok": True, "id": preset["id"]})
        elif p == "/api/load_stage":
            stage_id = str(json.loads(raw).get("id", ""))
            if farm_running():
                self._json({"ok": False, "msg": "刷關中不能切換關卡"})
            elif not stage_id or not os.path.isfile(os.path.join(STAGES_DIR, f"{os.path.basename(stage_id)}.json")) \
                    or _read_json(os.path.join(STAGES_DIR, f"{os.path.basename(stage_id)}.json")).get("engine") == "unified":
                self._json({"ok": False, "msg": "找不到關卡設定"})
            else:
                self._json({"ok": True, "config": switch_stage(os.path.basename(stage_id))})
        elif p == "/api/team_slot":
            # 隊員名稱／定位只是給人看的；頭像才是實際出擊的隊伍。同時寫回設定與關卡預設。
            data = json.loads(raw)
            slot = str(data.get("slot", ""))
            if slot not in ("1", "2", "3", "4"):
                self._json({"ok": False, "msg": "隊員位置不對"})
                return
            name = str(data.get("name", "")).strip()[:20] or f"{slot} 號位"
            role = str(data.get("role", "")).strip()[:30]
            cfg = _read_json(CONFIG_PATH) if os.path.isfile(CONFIG_PATH) else {}
            cfg.setdefault("team_slots", {}).setdefault(slot, {}).update({"name": name, "role": role})
            _write_json(CONFIG_PATH, cfg)
            sid = cfg.get("stage")
            pp = os.path.join(STAGES_DIR, f"{os.path.basename(str(sid))}.json") if sid else ""
            if pp and os.path.isfile(pp):
                preset = _read_json(pp)
                preset.setdefault("team_slots", {}).setdefault(slot, {}).update({"name": name, "role": role})
                _write_json(pp, preset)
            self._json({"ok": True, "config": cfg})
        elif p == "/api/avatars/refresh":
            from PIL import Image
            ok, msg = False, "目前畫面不是戰鬥畫面，沒辦法讀取頭像（刷關時會在每場戰鬥開始後自動更新）"
            try:
                got = fetch_feed("/frame.jpg")
                srcs = []
                if got:
                    srcs.append(Image.open(io.BytesIO(got[0])))
                bp = board_path()
                if bp and time.time() - os.path.getmtime(bp) < 600:
                    srcs.append(Image.open(bp))
                for im in srcs:
                    if crop_team_avatars(im):
                        ok, msg = True, "已更新隊伍頭像"
                        break
            except Exception as e:
                msg = str(e)
            self._json({"ok": ok, "msg": msg, "avatars_v": avatars_version()})
        elif p == "/api/purge_captures":
            try:
                n = purge_captures()
            except Exception as e:  # noqa: BLE001  受保護清單讀不到：整個清理拒絕執行
                self._json({"ok": False, "msg": f"讀不到受保護截圖清單，這次不清理：{e}"})
                return
            self._json(dict(get_storage_stats(fresh=True), ok=True, deleted=n))
        elif p == "/api/start_farm":
            runs = max(1, min(99, int(json.loads(raw).get("runs", 3))))
            if farm_running():
                self._json({"ok": True})
                return
            ok, msg = start_farm_proc(runs, seen)
            self._json({"ok": ok, "msg": msg})
        elif p == "/api/battle/start":
            data = json.loads(raw or "{}")
            plan, err = battle_plan(data)
            if not plan:
                self._json({"ok": False, "msg": err})
            elif plan["kind"] in ("event", "coop"):
                coop = plan["kind"] == "coop"
                devs = coop_devices(plan["args"]) if coop else [data["device"]]
                bm = busy_msg(devs)
                env, err = (None, bm) if bm else launch_env(devs)
                if err:
                    self._json({"ok": False, "msg": err})
                else:
                    self._launch("event", seen, [COOP_SCRIPT if coop else EVENT_SCRIPT, *plan["args"]], env, EVENT_LOG, EVENT_STOPFILE)
            else:
                cfg = _read_json(CONFIG_PATH) if os.path.isfile(CONFIG_PATH) else {}
                if cfg.get("stage") != plan["stage"]:
                    switch_stage(plan["stage"])
                cfg = _read_json(CONFIG_PATH)
                cfg["paused"] = False
                _write_json(CONFIG_PATH, cfg)
                ok, msg = start_farm_proc(plan["runs"], seen)
                self._json({"ok": ok, "msg": msg})
        elif p == "/api/semi/decide":
            data = json.loads(raw or "{}")
            status = event_state().get("status") if event_running() else None
            err = validate_semi_decision(data, status)
            if err:
                self._json({"ok": False, "msg": err})
            else:
                fn = semi_decision_path(data["device"])
                out = {k: data[k] for k in ("turn", "action", "deg", "ss", "label") if k in data}
                if "label" in out:
                    out["label"] = re.sub(r"\s+", " ", out["label"])[:20]      # 會寫進日誌：不留換行
                with open(fn + ".tmp", "w", encoding="utf-8") as f:
                    json.dump(out, f, ensure_ascii=False)
                os.replace(fn + ".tmp", fn)
                self._json({"ok": True})
        elif p == "/api/battle/pause":
            want = bool(json.loads(raw or "{}").get("paused"))
            if event_running():
                if want:
                    open(EVENT_PAUSEFILE, "w").close()     # 腳本只在出手前檢查：這一發打完才會停
                elif os.path.exists(EVENT_PAUSEFILE):
                    os.remove(EVENT_PAUSEFILE)
                self._json({"ok": True, "paused": want})
            else:
                self._json({"ok": False, "msg": "活動冒險沒有在跑"})
        elif p == "/api/stage_aim":
            data = json.loads(raw or "{}")
            sid = os.path.basename(str(data.get("id", "")).replace("event:", "", 1))
            path = os.path.join(STAGES_DIR, f"{sid}.json")
            patch, err = validate_stage_aim({k: v for k, v in data.items() if k != "id"})
            if not sid or not os.path.isfile(path) or _read_json(path).get("engine") != "unified":
                self._json({"ok": False, "msg": "找不到關卡設定"})
            elif patch is None:
                self._json({"ok": False, "msg": err})
            else:
                with CREATE_STAGE_LOCK:
                    preset = _read_json(path)
                    if "route" in patch:
                        patch = {**patch, "route": merge_route(preset.get("route"), patch["route"])}   # 不整份替換：保留 skills 等沒帶的鍵
                    preset.update(patch)
                    _write_json(path, preset)
                self._json({"ok": True, "unified": unified_settings(sid)})   # 腳本每一場開始重讀：正在打的這場不變，下一場生效
        elif p == "/api/battle/stop":
            note_stop("event", "farm")                 # 正在啟動、還沒跑起來的也算
            if event_running():
                note_stop("event", stopfile=EVENT_STOPFILE)      # 腳本每秒檢查；正在打的帳號關遊戲、不存回
                self._json({"ok": True, "kind": "event"})
            else:
                forced = stop_scripts(FARM_PATTERN)
                farm_exit_code()
                self._json({"ok": True, "kind": "farm", "forced": forced})
        elif p == "/api/mode":
            # Semi-auto switch; the farm re-reads control.json every turn.
            mode = "semi" if json.loads(raw).get("mode") == "semi" else "auto"
            ctl = _read_json(CONTROL_PATH) if os.path.isfile(CONTROL_PATH) else {}
            ctl["mode"] = mode
            _write_json(CONTROL_PATH, ctl)
            self._json({"ok": True, "mode": mode})
        elif p == "/api/choose":
            data = json.loads(raw)
            if not data.get("shot_id"):
                self._json({"ok": False, "msg": "缺少 shot_id"})
            else:
                _write_json(CHOICE_PATH, {"shot_id": str(data["shot_id"]), "idx": int(data.get("idx", 0)),
                                                 "t": time.time()})
                self._json({"ok": True})
        elif p == "/api/hero/start":
            users = device_users()
            if hero_running():
                self._json({"ok": True})
            elif all(n in users for n in BOND_SMALLS):
                self._json({"ok": False, "msg": busy_msg(list(BOND_SMALLS), users)})
            else:
                self._launch("hero", seen, [HERO_SCRIPT, "--recheck"], launch_env(list(BOND_SMALLS))[0], HERO_LOG, HERO_STOPFILE)
        elif p == "/api/hero/stop":
            note_stop("hero", stopfile=HERO_STOPFILE)
            self._json({"ok": True})
        elif p == "/api/bond/start":
            data = json.loads(raw or "{}")
            if bond_running():
                # 按過停止、還在收尾（釋放手機、存回）：這時不會開新的一輪，要講清楚，不能回「開始了」
                self._json({"ok": False, "msg": "上一輪還在收尾（最多約 1 分鐘），停好再按開始"} if os.path.exists(BOND_STOPFILE) else {"ok": True})
                return
            bcfg = _read_json(BOND_CONFIG) if os.path.isfile(BOND_CONFIG) else {}
            auto = bcfg.get("mode", "semi") == "auto"
            users = device_users()
            smalls = list(bcfg.get("small_devices") or BOND_SMALLS) if auto else ["iphone8"]
            # 半自動：iPad、主手機是使用者自己操作。全自動：只有 iPad 不能用、小帳手機全部不能用才擋；主手機怎樣都不擋
            msg = (busy_msg(["ipad"], users) if auto else None) or smalls_blocked(smalls, users)
            env, err = (None, msg) if msg else launch_env((["ipad"] if auto else []) + smalls)
            if err:
                self._json({"ok": False, "msg": err})
                return
            note = main_for_bond(users) if auto else ""
            if STOPS.get("bond", 0) != seen.get("bond", 0):
                self._json({"ok": False, "msg": STOPPED_MSG})      # 先看一次：不啟動就不要解除暫停（launch_script 會再看一次）
                return
            bond_set(paused=False)
            self._launch("bond", seen, [BOND_SCRIPT] + (["--once"] if data.get("once") else []) + (["--no-cool"] if data.get("no_cool") is True else []), env, BOND_LOG, BOND_STOPFILE,
                         **({"note": note} if note else {}))
        elif p == "/api/gacha/start":
            data = json.loads(raw or "{}")
            phones = [n for n in (data.get("phones") or []) if n in BOND_SMALLS]
            extra = ([] if data.get("draw", True) else ["--no-draw"]) + ([] if data.get("rewards", True) else ["--no-rewards"])
            if not gacha_active():
                self._json({"ok": False, "msg": "任選轉蛋市場活動已結束"})
            elif gacha_running():
                self._json({"ok": True})
            elif busy_msg(phones):
                self._json({"ok": False, "msg": busy_msg(phones)})
            elif not phones:
                self._json({"ok": False, "msg": "至少勾一台手機"})
            else:
                self._launch("gacha", seen, [GACHA_SCRIPT, "--phones", ",".join(phones), *extra], launch_env(phones)[0], GACHA_LOG, GACHA_STOPFILE)
        elif p == "/api/training/start":
            data = json.loads(raw or "{}")
            devs = [n for n in (data.get("devices") or []) if n in TRAINING_DEVICES]
            targs, err = training_args(data)
            if training_running():
                self._json({"ok": True})
            elif busy_msg(devs):
                self._json({"ok": False, "msg": busy_msg(devs)})
            elif err:
                self._json({"ok": False, "msg": err})
            elif (launch := launch_env(devs))[1]:
                self._json({"ok": False, "msg": launch[1] + ("；只刷其他裝置就先取消勾選 iPad" if len(devs) > 1 else "")})
            else:
                self._launch("training", seen, [TRAINING_SCRIPT, *targs], launch[0], TRAINING_LOG, TRAINING_STOPFILE)
        elif p == "/api/event/start":
            data = json.loads(raw or "{}")
            args, err = event_args(data)
            if event_running():
                self._json({"ok": False, "msg": "活動冒險已經在跑，這次沒有開始"})      # 以前回 ok：會以為這次的設定（帳號、沿用存檔）有生效
            elif err:
                self._json({"ok": False, "msg": err})
            elif busy_msg([data["device"]]):
                self._json({"ok": False, "msg": busy_msg([data["device"]])})
            elif (launch := launch_env([data["device"]]))[1]:
                self._json({"ok": False, "msg": launch[1]})
            else:
                self._launch("event", seen, [EVENT_SCRIPT, *args], launch[0], EVENT_LOG, EVENT_STOPFILE)
        elif p == "/api/fruit/wanted":
            try:
                data = json.loads(raw or "{}")
            except ValueError:
                data = None
            err = fruit_save_wanted(data)
            self._json({"ok": False, "msg": err} if err else {"ok": True, "wanted": fruit_wanted(data["account"])})
        elif p == "/api/fruit/top10/start":
            data = json.loads(raw or "{}")
            args, err = top10_args(data)
            env, err = (None, err) if err else launch_env([data["device"]])
            if err:
                self._json({"ok": False, "msg": err})
            else:
                self._launch("top10", seen, [TOP10_SCRIPT, *args], env, TOP10_LOG, TOP10_STOPFILE)
        elif p == "/api/fruit/top10/stop":
            note_stop("top10", stopfile=TOP10_STOPFILE)      # 腳本每半秒檢查；關遊戲、不存回
            self._json({"ok": True})
        elif p == "/api/event/stop":
            note_stop("event", stopfile=EVENT_STOPFILE)      # 腳本每秒檢查；正在打的帳號關遊戲、不存回
            self._json({"ok": True})
        elif p == "/api/assist/start":
            data = json.loads(raw or "{}")
            if ending("assist", ASSIST_PATTERN):
                self._json({"ok": False, "msg": "上一次代打還在收尾（最多約 1 分鐘），停好再按"})
            elif assist_running():
                self._json({"ok": True})
            elif busy_msg(["main16pm"]):
                self._json({"ok": False, "msg": busy_msg(["main16pm"])})
            else:
                self._launch("assist", seen, [ASSIST_SCRIPT] + (["--in-battle"] if data.get("in_battle") else []), launch_env(["main16pm"])[0],
                             ASSIST_LOG, stdout=True)
        elif p == "/api/assist/stop":
            note_stop("assist")
            # SIGTERM -> assist.py 轉成正常結束 -> finally 釋放手機；給 60 秒，還在才強制結束
            self._json({"ok": True, "forced": stop_slowly("assist", ASSIST_PATTERN)})
        elif p == "/api/training/stop":
            note_stop("training", stopfile=TRAINING_STOPFILE)   # 腳本每秒檢查；正在打的帳號關遊戲、不存回
            self._json({"ok": True})
        elif p == "/api/gacha/stop":
            note_stop("gacha", stopfile=GACHA_STOPFILE)     # 腳本每秒檢查；正在處理的帳號不存回，下次重跑
            self._json({"ok": True})
        elif p == "/api/bond/pause":
            paused = bool(json.loads(raw or "{}").get("paused"))
            bond_set(paused=paused)
            self._json({"ok": True, "paused": paused})
        elif p == "/api/bond/opts":
            # 要刷哪些帳號群組、這一輪最多幾個（0＝全部）；腳本開始時讀一次，所以跑的時候不能改
            data = json.loads(raw or "{}")
            if bond_running():
                self._json({"ok": False, "msg": "跑的時候不能改，先停止"})
                return
            kw: Dict[str, Any] = {}
            if "skip" in data:
                # 整份替換：只留有資格的帳號（沒資格的本來就不刷，不用記）
                st = bond_state()
                ok = {r["path"] for r in st["pool"] if r["eligible"]}
                skip = sorted(p for p in set(data.get("skip") or []) if p in ok)
                if len(skip) == len(ok):
                    self._json({"ok": False, "msg": "至少要留一個帳號"})
                    return
                kw["bond_skip"] = skip
            if "ss" in data:
                mode = SSMODE.parse(data["ss"])
                if mode is None:
                    self._json({"ok": False, "msg": "自動 SS 要是 不放、1 段就放、等 2 段"})
                    return
                kw["ss"] = SSMODE.to_field(mode)   # 全自動 SS（farm_bond 每一發都重讀 bond_config）；存 false／true／"stage2"
            if not kw:
                self._json({"ok": False, "msg": "沒有要改的設定"})
                return
            bond_set(**kw)
            self._json({"ok": True})
        elif p == "/api/bond/mode":
            mode = "auto" if json.loads(raw or "{}").get("mode") == "auto" else "semi"
            if bond_running():
                self._json({"ok": False, "msg": "跑的時候不能換模式，先停止"})
                return
            bond_set(mode=mode)
            self._json({"ok": True, "mode": mode})
        elif p == "/api/bond/stop":
            note_stop("bond", stopfile=BOND_STOPFILE)          # 腳本每秒檢查，會釋放手機後結束
            targets = script_ids(BOND_PATTERN)         # 記住按停止當下的這一場；之後再按開始的新一場不處理
            # 先等 3 秒讓腳本自己收；還在跑就送 SIGTERM（同樣會設 STOP），之後在背景再補一刀，不讓請求卡住
            forced = not wait_gone(BOND_PATTERN, targets, 3.0)
            if forced:
                signal_scripts(BOND_PATTERN, "TERM", targets)

                def _ensure_dead() -> None:
                    # 主手機釋放確認就要 10 秒：給 60 秒收尾，還在才強制
                    if not wait_gone(BOND_PATTERN, targets, 60.0):
                        signal_scripts(BOND_PATTERN, "KILL", targets, children=True)
                threading.Thread(target=_ensure_dead, name="bond-kill", daemon=True).start()
            self._json({"ok": True, "forced": forced})
        elif p == "/api/stop_farm":
            note_stop("farm")
            # SIGTERM -> farm raises SystemExit -> phone owner lock is released.
            forced = stop_scripts(FARM_PATTERN)
            farm_exit_code()
            self._json({"ok": True, "forced": forced})
        else:
            self._send(404, b"", "text/plain")


def main():
    port = int(os.environ.get("MS_CONSOLE_PORT", "8765"))
    server = ThreadingHTTPServer(("127.0.0.1", port), ConsoleHandler)
    if not PL.sandboxed():
        threading.Thread(target=watch_phones, name="phone-watch", daemon=True).start()
        threading.Thread(target=housekeeping, name="housekeeping", daemon=True).start()
    print(f"MS/PILOT console running at http://127.0.0.1:{port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
