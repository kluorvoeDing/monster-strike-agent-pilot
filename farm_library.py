"""
追憶書庫周回（掃關）：依設定篩選（陷阱、稀有度、難度、初次過關獎勵），每通關一關領該關的初次過關寶珠。

Navigation is library specific (written against the real screens recorded in
tools/fixtures/library/, 2026-10-26). Battle and results reuse farm_373, which was
verified live on 手長與腳長 (2/2 cleared, 2026-10-26 21:17).

Run: python3 farm_library.py <runs>
Stops on: settings the script cannot honour (validate_library_config), library points < 10,
a run not cleared, banner without 「未領取獎勵」, 接關 / shop / unknown screens, the same tap
repeated, or no stage left. Every stop leaves its reason in STOP_REASON (-> telemetry `error`).
"""
import os
import re
import signal
import sys
import time
import traceback
from typing import Any, Dict, List, Optional, Tuple

import farm_373 as F
from ms_pilot.core.client import iPhoneClient
from ms_pilot.core.vision import has_text_any
from ms_pilot.modes.fast_farm import handle_stamina_recovery, is_stamina_dialog

log_msg = F.log_msg

POINTS_PER_RUN = 10

# ---- Settings (console -> config.json). Defaults must match console.html renderLibrary. ----
# Only values that have a real recorded screen are accepted; anything else is refused before
# the phone is touched (validate_library_config). Phase 2 adds 稀有度 options and 單關周回.
LIB_DEFAULTS = {
    "library_mode": "sweep",                      # sweep = 掃關; single = 單關周回 (not built yet)
    "library_filter_rarity": "全部",
    "library_filter_difficulty": "極",
    "library_filter_reward": "獎勵未領取",
    "library_check_traps": True,
}
SUPPORTED_RARITY = ("全部",)
SUPPORTED_DIFFICULTY = ("極",)
SUPPORTED_REWARD = ("獎勵未領取",)
# Real panels OCR the reward field as 「獎勵末領取」 (06_filter_set, 40_filter): match the part
# that survives. Difficulty stays an exact match (超究極 / 激究極 / 究極 all contain 極).
REWARD_OCR_KEY = {"獎勵未領取": "領取"}
# Field centres on the filter panel. 稀有度 and 運MAX have no recorded dropdown: they must
# already read 全部 (the game resets the filter on every visit), otherwise we stop.
RARITY_FIELD = (0.15, 0.635)
LUCK_FIELD = (0.148, 0.696)
DIFF_FIELD = (0.47, 0.635)
# Filter panel (03_filter_panel / 06_filter_set). Button centres; colour is sampled
# 0.07 to the left of the centre (orange (219,105,6) = selected, (60,94,121) = not).
TRAP_BUTTONS = {
    "重力護罩": (0.181, 0.427), "傷害壁": (0.495, 0.427), "傳送": (0.811, 0.427),
    "地雷": (0.181, 0.469), "板塊": (0.495, 0.469), "魔法陣": (0.811, 0.469),
    "風扇": (0.181, 0.514), "減速壁": (0.495, 0.513), "移轉壁": (0.811, 0.513),
}
NO_TRAP_BUTTON = (0.181, 0.570)
NO_TRAP_NAME = "無陷阱"
DIFF_DROPDOWN = (0.50, 0.635)
REWARD_DROPDOWN = (0.79, 0.635)
FILTER_DECIDE = (0.743, 0.764)
FILTER_ICON = (0.73, 0.202)            # 漏斗「屬性」 under 變更排序 on the list
LIST_FIRST_ICON_DY = 0.065            # first icon centre below the 「極」 header (0.440 -> 0.505)
FIRST_ICON_X = 0.15
GRID_X = (0.15, 0.33, 0.51, 0.69, 0.86)   # 5 icon columns (02_library_list)
GRID_ROW_DY = 0.082                       # icon rows 0.505 / 0.587 / ...
FILTER_BUTTONS = dict(TRAP_BUTTONS, **{"無陷阱": NO_TRAP_BUTTON})
# Stage detail (33_detail_traps): 「?」 next to 關卡情報 opens 陷阱詳情 (34_trap_legend),
# which lists the stage's traps as TEXT. Its OK is at y 0.830; the detail page OK at 0.838.
DETAIL_HELP = (0.86, 0.292)
LEGEND_OK = (0.5, 0.830)
BACK_ARROW = (0.08, 0.22)                 # with a banner open it only closes the banner (39_back)

# Per process: traps read for each stage name, and stages skipped for traps.
STAGE_TRAPS: Dict[str, List[str]] = {}
SKIPPED: List[str] = []
# Why the last navigation gave up (empty when it reached a battle). main() puts it in telemetry.
STOP_REASON = ""


def set_stop_reason(why: str) -> None:
    global STOP_REASON
    if not STOP_REASON:        # the first reason is the real one
        STOP_REASON = why


def lib_setting(cfg: Dict[str, Any], key: str) -> Any:
    return cfg.get(key, LIB_DEFAULTS[key])


def validate_library_config(cfg: Dict[str, Any]) -> str:
    """'' when the settings can be run as they are; otherwise why not (shown in the console)."""
    mode = lib_setting(cfg, "library_mode")
    if mode == "single":
        return "單關周回尚未完成，請先把書庫模式改成掃關"
    if mode != "sweep":
        return f"未知的書庫模式「{mode}」，目前只支援掃關"
    rarity = lib_setting(cfg, "library_filter_rarity")
    if rarity not in SUPPORTED_RARITY:
        return f"稀有度「{rarity}」尚無真實畫面紀錄，目前只支援「{'、'.join(SUPPORTED_RARITY)}」"
    diff = lib_setting(cfg, "library_filter_difficulty")
    if diff not in SUPPORTED_DIFFICULTY:
        return f"難度「{diff}」尚無真實畫面紀錄，目前只支援「{'、'.join(SUPPORTED_DIFFICULTY)}」"
    reward = lib_setting(cfg, "library_filter_reward")
    if reward == "全部":
        return "掃關的初次過關獎勵不能選「全部」：列表會留著已領過的關卡，會永遠重打第一關，請選「獎勵未領取」"
    if reward not in SUPPORTED_REWARD:
        return f"初次過關獎勵「{reward}」尚無真實畫面紀錄，目前只支援「{'、'.join(SUPPORTED_REWARD)}」"
    traps = cfg.get("library_filter_traps", ["無陷阱"])
    if not isinstance(traps, list) or not all(isinstance(t, str) for t in traps):
        return "篩選陷阱必須是名稱清單"
    unknown = [t for t in traps if t not in FILTER_BUTTONS]
    if unknown:
        return f"篩選陷阱「{'、'.join(unknown)}」不在遊戲的篩選按鈕裡（會被默默忽略）"
    if NO_TRAP_NAME in traps and len(set(traps)) > 1:
        return "「無陷阱」不能和其他陷阱同時選"
    allow = cfg.get("library_allow_traps", [])
    if not isinstance(allow, list) or not all(isinstance(t, str) for t in allow):
        return "隊伍能應付的陷阱必須是名稱清單"
    if not isinstance(lib_setting(cfg, "library_check_traps"), bool):
        return "出擊前檢查陷阱必須是開或關"
    return ""


def no_battle_error(idx: int, reason: str) -> str:
    return f"Run {idx}: {reason or '沒有進到戰鬥（見日誌）'}"


def field_text(items: List[Dict[str, Any]], x: float, y: float, dx: float = 0.10, dy: float = 0.012) -> str:
    """OCR text of the filter-panel field centred at (x, y); '' when none was read."""
    near = [it for it in items if abs(it["x"] - x) <= dx and abs(it["y"] - y) <= dy]
    return min(near, key=lambda it: abs(it["x"] - x))["text"].strip() if near else ""


def ensure_team(client: iPhoneClient, items: List[Dict[str, Any]], cfg: Dict[str, Any]) -> bool:
    """Hook: pick the right saved team before 出擊. Not built yet (2026-10-31): the user supplies
    one universal team, so the game's last-used team is kept. Return False to refuse to deploy."""
    log_msg("  [Lib] 隊伍：使用遊戲裡上次使用的隊伍")
    return True


def legend_trap_names(items: List[Dict[str, Any]]) -> List[str]:
    """Trap names on the 陷阱詳情 page: short centred lines; descriptions end with 。"""
    out = []
    for it in items:
        t = it["text"].strip()
        if 0.28 <= it["y"] <= 0.80 and abs(it["x"] - 0.5) < 0.08 and 2 <= len(t) <= 8 \
                and "。" not in t and t not in ("OK", "陷阱詳情"):
            out.append(t)
    return out


def legend_desc_count(items: List[Dict[str, Any]]) -> int:
    """Description lines on 陷阱詳情 (one per trap): centred, with 。 or longer than 8 chars."""
    n = 0
    for it in items:
        t = it["text"].strip()
        if 0.28 <= it["y"] <= 0.80 and abs(it["x"] - 0.5) < 0.08 and ("。" in t or len(t) > 8):
            n += 1
    return n


LEGEND_FULL = 3   # the popup shows about 3 traps (34_trap_legend); more may be off-screen


def banner_stage_name(items: List[Dict[str, Any]]) -> str:
    # The name sits at y≈0.355; some stages have a note line just above it
    # (「0接關進入EX追加關卡！」 at 0.343, name at 0.363), so take the lowest candidate.
    cands = [i for i in items if 0.335 <= i["y"] <= 0.375 and i["x"] < 0.7 and len(i["text"].strip()) >= 2
             and "接關" not in i["text"] and "EX" not in i["text"].upper() and "詳情" not in i["text"]]
    it = max(cands, key=lambda i: i["y"]) if cands else None
    return it["text"].strip() if it else "?"


def is_orange(im, x: float, y: float) -> bool:
    W, H = im.size
    r, g, b = im.convert("RGB").getpixel((int((x - 0.07) * W), int(y * H)))[:3]
    return r > 170 and b < 80


def library_points(items: List[Dict[str, Any]]) -> Optional[int]:
    for it in items:
        m = re.search(r"(\d+)\s*/\s*(\d+)\s*pt", it["text"])
        if m:
            return int(m.group(1))
    return None


def is_filter_panel(items) -> bool:
    return has_text_any(items, ["關卡陷阱"]) and has_text_any(items, ["初次過關獎勵", "決定"])


def is_banner(items) -> bool:
    # Stage banner on top of the list: difficulty rows with 「消耗」 and 「詳情」 buttons.
    return sum(1 for it in items if it["text"].strip() == "詳情") >= 2 and has_text_any(items, ["消耗"])


def is_library_list(items) -> bool:
    return has_text_any(items, ["追憶書庫"]) and library_points(items) is not None


def navigate_to_library_battle(client: iPhoneClient, max_steps: int = 60) -> Optional[str]:
    """Wrapper: forgets the previous stop reason and guarantees a reason whenever it gives up."""
    global STOP_REASON
    STOP_REASON = ""
    res = navigate_library_steps(client, max_steps)
    if res is None and not STOP_REASON:
        STOP_REASON = "導航結束但沒有記錄原因（見日誌）"
    return res


def navigate_library_steps(client: iPhoneClient, max_steps: int = 60) -> Optional[str]:
    filter_done = False
    team_ready = False
    field_misses = 0     # consecutive frames where 稀有度 / 運MAX was not read at all
    banner_checked = False
    cur_stage = ""
    last_sig: Tuple[str, ...] = ()
    repeat = 0
    budget = max_steps
    launches = 0
    home_tapped_at = -9
    lobby_seen, lobby_last = 0, -9
    forward_at = -9.0   # time of the last forward tap (極 / 單人 / 幫手 / 出擊)
    unknown_streak, last_unknown = 0, -9
    last_tap: Optional[Tuple[float, float]] = None
    same_tap = 0

    def nav_tap(step_no: int, x: float, y: float, why: str) -> bool:
        nonlocal last_tap, same_tap
        key = (round(x, 2), round(y, 2))
        same_tap = same_tap + 1 if key == last_tap else 1
        last_tap = key
        if same_tap > F.SAME_TAP_LIMIT:
            log_msg(f"  [Lib {step_no}] 同一點已連點 {F.SAME_TAP_LIMIT} 次仍沒進展 ({x:.3f}, {y:.3f})，停止")
            set_stop_reason(f"同一點連點 {F.SAME_TAP_LIMIT} 次仍沒進展 ({x:.3f}, {y:.3f})")
            return False
        log_msg(f"  [Lib {step_no}] {why} -> tap ({x:.3f}, {y:.3f})")
        client.tap(x, y)
        return True

    step = -1
    while True:
        step += 1
        if step >= budget:
            log_msg(f"  [Lib] {budget} 步內沒進到戰鬥，停止")
            set_stop_reason(f"{budget} 步內沒進到戰鬥")
            return None
        cfg = F.load_live_config()
        while cfg.get("paused"):
            F.write_telemetry({"status": "PAUSED"})
            time.sleep(1.0)
            cfg = F.load_live_config()
        # The console writes config.json without checks and it is re-read every step: refuse
        # settings we cannot honour BEFORE any tap (single mode, options without a recorded screen).
        bad_cfg = validate_library_config(cfg)
        if bad_cfg:
            log_msg(f"  [Lib] 書庫設定不合格，不操作手機：{bad_cfg}")
            set_stop_reason(bad_cfg)
            return None
        if step == 0 and not lib_setting(cfg, "library_check_traps"):
            log_msg("  [Lib] 注意：出擊前陷阱把關已關閉，不讀陷阱也不跳過任何關卡")
        diff = lib_setting(cfg, "library_filter_difficulty")
        reward = lib_setting(cfg, "library_filter_reward")
        rarity = lib_setting(cfg, "library_filter_rarity")
        m_delay = float(cfg.get("menu_tap_delay_s", 0.5))

        items = client.get_ocr_items()
        F.write_telemetry({"status": "NAV", "nav_step": step + 1})

        sig = tuple(sorted(it["text"] for it in items if 0.15 < it["y"] < 0.88))[:25]
        repeat = repeat + 1 if (sig == last_sig and len(sig) >= 4) else 0
        last_sig = sig
        if repeat >= 6:
            log_msg(f"  [Lib Stuck] 同一畫面 {repeat + 1} 次: {' | '.join(sig[:8])}")
            set_stop_reason(f"同一畫面重複 {repeat + 1} 次: {' | '.join(sig[:4])}")
            F.dump_nav_screen(client, items, "lib_stuck")
            return None

        def tap(x: float, y: float, why: str) -> bool:
            ok_ = nav_tap(step + 1, x, y, why)
            if not ok_:
                F.dump_nav_screen(client, items, "lib_stuck")
            return ok_

        def stop(why: str) -> None:
            log_msg(f"  [Lib {step+1}] {why}，停止")
            set_stop_reason(why)
            F.dump_nav_screen(client, items, "lib_stuck")

        # ---- iPhone home: open the game ----
        if F.is_ios_home(items):
            if launches >= F.APP_LAUNCH_LIMIT:
                stop(f"已打開遊戲 {launches} 次仍回到 iPhone 主畫面")
                return None
            launched = False
            if launches == 0:
                try:
                    log_msg(f"  [Lib {step+1}] iPhone 主畫面 -> 用 App 名稱啟動「{F.GAME_APP_LABEL}」")
                    res = client.run_steps([{"kind": "launch_app", "app": F.GAME_APP_LABEL}])
                    launched = not (isinstance(res, dict) and res.get("ok") is False)
                except Exception as e:
                    log_msg(f"  [Lib {step+1}] 用名稱啟動失敗: {e}")
            if not launched:
                app = next((it for it in items if it["text"].strip() == F.GAME_APP_LABEL and it["y"] < 0.95), None)
                if app is None:
                    stop("iPhone 主畫面這一頁找不到遊戲圖示")
                    return None
                if not tap(app["x"], app["y"] - 0.05, "iPhone 主畫面 -> 點怪物彈珠圖示"):
                    return None
            launches += 1
            budget = max(budget, step + 1 + max_steps)
            time.sleep(8.0)
            continue

        if any(it["text"].startswith("BATTLE") and it["y"] > 0.80 for it in items) and F.is_clear_animation(items):
            log_msg(f"  [Lib {step+1}] 看到 BATTLE 但畫面是通關動畫，交給結算流程")
            F.run_settlement(client)
            continue
        if any(it["text"].startswith("BATTLE") and it["y"] > 0.80 for it in items):
            log_msg(f"  [Battle Active] step={step}")
            return "RESUMED" if step == 0 else "FRESH"

        # Stamina dialog first: it may also say 購買 (orbs), but handle_stamina_recovery
        # only ever uses stamina cans.
        if is_stamina_dialog(items):
            if handle_stamina_recovery(client, items, bool(cfg.get("allow_stamina_cans", True))):
                log_msg(f"  [Lib {step+1}] 體力不足 -> 已用體力罐")
                continue
            stop("體力不足且不能用體力罐")
            return None

        # Never touch continue / purchase screens.
        if F.is_continue_or_purchase(items):
            stop("畫面出現接關或購買字樣，不處理")
            return None

        # Results screens left over from an interrupted run (22:06: the script was started
        # while 特別獎勵 was showing). Advance them the way the results loop does.
        if F.is_extra_chance(items):
            if not F.handle_extra_chance(client, items):
                set_stop_reason("追加關卡 (EX) 對話框處理失敗")
                return None
            # The EX stage was earned by clearing a verified stage; its deploy is allowed.
            banner_checked = True
            forward_at = time.time()
            time.sleep(1.5)
            continue

        if F.is_result_screen(items):
            log_msg(f"  [Lib {step+1}] 停在結算畫面 -> 交給結算流程")
            F.run_settlement(client)
            continue

        # ---- Trap check: 陷阱詳情 (names as text) and the stage detail page ----
        if has_text_any(items, ["陷阱詳情"]):
            names = legend_trap_names(items)
            descs = legend_desc_count(items)
            log_msg(f"  [Lib {step+1}] 「{cur_stage}」的陷阱：{'、'.join(names) or '（讀不到）'}")
            if not names or descs != len(names):
                stop(f"陷阱詳情讀到 {len(names)} 個名稱、{descs} 行說明，對不上（可能有名稱沒讀到）")
                return None
            if len(names) >= LEGEND_FULL:
                # A 4th trap could be below the fold: never treat this list as complete.
                names = names + ["（陷阱詳情可能沒列完）"]
                log_msg(f"  [Lib {step+1}] 陷阱詳情列滿 {LEGEND_FULL} 個，可能沒列完，視為有未知陷阱")
            if cur_stage:
                STAGE_TRAPS[cur_stage] = names
            if not tap(LEGEND_OK[0], LEGEND_OK[1], "關閉陷阱詳情"):
                return None
            time.sleep(m_delay)
            continue

        if has_text_any(items, ["關卡詳情", "關卡情報"]):
            if cur_stage and cur_stage not in STAGE_TRAPS:
                if has_text_any(items, ["無關卡情報"]):
                    STAGE_TRAPS[cur_stage] = []
                    log_msg(f"  [Lib {step+1}] 「{cur_stage}」無關卡情報（沒有陷阱）")
                else:
                    if not tap(DETAIL_HELP[0], DETAIL_HELP[1], "關卡情報的「?」-> 讀陷阱名稱"):
                        return None
                    time.sleep(m_delay + 0.3)
                    continue
            ok = next((it for it in items if it["text"].strip() == "OK" and it["y"] > 0.75), None)
            if not tap(ok["x"] if ok else 0.5, ok["y"] if ok else 0.837, "關閉關卡詳情"):
                return None
            time.sleep(m_delay)
            continue

        # Results screen offers 再挑戰: in the library that would replay a stage whose
        # reward is already taken (wastes 10 points). Never tap it; go back via the tab bar.
        retry_screen = has_text_any(items, ["再挑戰", "相同隊伍", "再次出擊"])

        popup_ok = next((it for it in items if it["text"].strip() == "OK" and 0.50 <= it["y"] <= 0.80), None)
        if popup_ok and not retry_screen and not any(it["text"].strip() == "出擊" for it in items):
            if not tap(popup_ok["x"], popup_ok["y"], "關閉彈窗 OK"):
                return None
            time.sleep(m_delay)
            continue

        it_deploy = next((it for it in items if it["text"].strip() == "出擊" and 0.58 <= it["y"] <= 0.82), None)
        if it_deploy:
            if not banner_checked:
                stop("到了出擊畫面但這一場沒有驗證過「未領取獎勵」")
                return None
            if not team_ready:
                if not ensure_team(client, items, cfg):
                    stop("選隊伍失敗，不出擊")
                    return None
                team_ready = True
            F.refresh_team_avatars_from_deploy_screen(client)
            if not tap(it_deploy["x"], it_deploy["y"], "出擊"):
                return None
            forward_at = time.time()
            time.sleep(m_delay + 1.0)
            continue

        if has_text_any(items, ["選擇幫手", "好友幫手角色", "大家的過關怪物"]):
            if not tap(0.500, 0.680, "選幫手（排名第一）"):
                return None
            forward_at = time.time()
            time.sleep(m_delay + 0.3)
            continue

        it_single = next((it for it in items if "單人" in it["text"] and 0.55 <= it["y"] <= 0.68), None)
        if it_single:
            if not tap(it_single["x"], it_single["y"], "單人"):
                return None
            forward_at = time.time()
            time.sleep(m_delay + 0.3)
            continue

        # ---- Filter panel: every field is set from the console settings and read back ----
        if is_filter_panel(items):
            # Difficulty dropdown open (options 超究極 … 極 … 其他): pick the configured one by its
            # exact text (the field below the list also shows the current value, so stay above it).
            if has_text_any(items, ["超究極", "激究極"]):
                opt = next((it for it in items if it["text"].strip() == diff and 0.40 <= it["x"] <= 0.56
                            and 0.20 <= it["y"] <= 0.61), None)
                if opt is None:
                    stop(f"難度選單打開了但找不到「{diff}」")
                    return None
                if not tap(opt["x"], opt["y"], f"難度選「{diff}」"):
                    return None
                time.sleep(m_delay)
                continue
            # Reward dropdown open (options 全部 / 獎勵未領取 above the field).
            reward_key = REWARD_OCR_KEY[reward]
            opt = next((it for it in items if reward_key in it["text"] and it["x"] > 0.6
                        and 0.57 <= it["y"] <= 0.62), None)
            if opt:
                if not tap(opt["x"], opt["y"], f"初次過關獎勵選「{reward}」"):
                    return None
                time.sleep(m_delay)
                continue
            # 稀有度 and 運MAX have no recorded dropdown: they must already read 全部. A field
            # that was not read this frame (panel still opening, OCR miss) is not a wrong value:
            # wait and read again; only a wrong value, or 3 frames in a row without it, stops.
            fields = [(label, field_text(items, fx, fy), want_text) for label, (fx, fy), want_text
                      in (("稀有度", RARITY_FIELD, rarity), ("運MAX", LUCK_FIELD, "全部"))]
            wrong_field = next(((l, g, w) for l, g, w in fields if g and g != w), None)
            if wrong_field:
                stop(f"篩選面板的{wrong_field[0]}欄讀到「{wrong_field[1]}」，不是「{wrong_field[2]}」，沒有記錄過怎麼改")
                return None
            unread = [l for l, g, _ in fields if not g]
            if unread:
                field_misses += 1
                if field_misses >= 3:
                    stop(f"篩選面板的{'、'.join(unread)}欄連續 {field_misses} 次讀不到")
                    return None
                log_msg(f"  [Lib {step+1}] 篩選面板的{'、'.join(unread)}欄這一幀沒讀到，等一下再讀（{field_misses}/3）")
                time.sleep(0.3)
                continue
            field_misses = 0

            im = client.get_screenshot_image()
            if im is None:
                stop("篩選面板截圖失敗")
                return None
            # Wanted trap buttons (console setting). Several traps = stages that have ALL of
            # them (measured 2026-10-26: 傷害壁 50 stages, 傷害壁+板塊 3). Toggle one per step.
            want = set(cfg.get("library_filter_traps", ["無陷阱"]))
            wrong = [n for n, (x, y) in FILTER_BUTTONS.items() if is_orange(im, x, y) != (n in want)]
            if wrong:
                n = wrong[0]
                verb = "選" if n in want else "取消"
                if not tap(FILTER_BUTTONS[n][0], FILTER_BUTTONS[n][1], f"篩選{verb}「{n}」"):
                    return None
                time.sleep(m_delay)
                continue
            diff_ok = any(it["text"].strip() == diff and 0.40 <= it["x"] <= 0.56 and 0.62 <= it["y"] <= 0.65
                          for it in items)
            if not diff_ok:
                if not tap(DIFF_DROPDOWN[0], DIFF_DROPDOWN[1], "打開難度選單"):
                    return None
                time.sleep(m_delay)
                continue
            reward_ok = any(reward_key in it["text"] and it["x"] > 0.65 and 0.62 <= it["y"] <= 0.65
                            for it in items)
            if not reward_ok:
                if not tap(REWARD_DROPDOWN[0], REWARD_DROPDOWN[1], "打開初次過關獎勵選單"):
                    return None
                time.sleep(m_delay)
                continue
            log_msg(f"  [Lib {step+1}] 篩選確認：陷阱 {'、'.join(sorted(want)) or '不限'}、稀有度 {rarity}、"
                    f"難度 {diff}、獎勵 {reward}")
            if not tap(FILTER_DECIDE[0], FILTER_DECIDE[1], "篩選決定"):
                return None
            filter_done = True
            time.sleep(m_delay + 0.5)
            continue

        # ---- Stage banner ----
        if is_banner(items):
            if not has_text_any(items, ["未領取獎勵"]):
                stop("關卡橫幅沒有「未領取獎勵」（可能已領過或篩選不對）")
                return None
            row = next((it for it in items if it["text"].strip() == diff and 0.38 <= it["y"] <= 0.52
                        and it["x"] < 0.25), None)
            if row is None:
                stop(f"橫幅上找不到「{diff}」那一列")
                return None
            name = banner_stage_name(items)
            cur_stage = name
            if name in SKIPPED:
                if not tap(BACK_ARROW[0], BACK_ARROW[1], f"「{name}」已跳過 -> 關閉橫幅"):
                    return None
                time.sleep(m_delay)
                continue
            if lib_setting(cfg, "library_check_traps"):
                if name not in STAGE_TRAPS:
                    if not tap(0.841, row["y"] + 0.011, f"「{name}」{diff}的詳情 -> 讀陷阱"):
                        return None
                    time.sleep(m_delay + 0.3)
                    continue
                allow = set(cfg.get("library_allow_traps", []))
                bad = [t for t in STAGE_TRAPS[name] if t not in allow]
                if bad:
                    SKIPPED.append(name)
                    log_msg(f"  [Lib {step+1}] 跳過「{name}」：有隊伍不能應付的陷阱 {'、'.join(bad)}")
                    if not tap(BACK_ARROW[0], BACK_ARROW[1], "關閉橫幅"):
                        return None
                    time.sleep(m_delay)
                    continue
            log_msg(f"  [Lib {step+1}] 關卡：{name}（未領取獎勵）")
            banner_checked = True
            if not tap(0.35, row["y"], f"點「{diff}」"):
                return None
            forward_at = time.time()
            time.sleep(m_delay + 0.3)
            continue

        # ---- Library list ----
        if is_library_list(items):
            pts = library_points(items)
            if pts is not None and pts < POINTS_PER_RUN:
                stop(f"書庫點數只剩 {pts}")
                return None
            if not filter_done:
                if not tap(FILTER_ICON[0], FILTER_ICON[1], f"書庫列表（{pts}pt）-> 打開篩選"):
                    return None
                time.sleep(m_delay + 0.3)
                continue
            head = next((it for it in items if it["text"].strip() == diff and it["x"] < 0.15
                         and 0.38 <= it["y"] <= 0.50), None)
            if head is None:
                stop(f"篩選後列表沒有「{diff}」的關卡（可能全部領完了）")
                return None
            idx = len(SKIPPED)
            shown = sum(1 for it in items if "最高" in it["text"] and head["y"] < it["y"] < 0.88)
            if idx and idx >= shown:
                stop(f"畫面上 {shown} 關都因陷阱跳過，沒有下一關")
                return None
            ix, iy = GRID_X[idx % 5], head["y"] + LIST_FIRST_ICON_DY + (idx // 5) * GRID_ROW_DY
            if iy > 0.86:
                stop(f"前 {idx} 關都因陷阱跳過，畫面上沒有下一關")
                return None
            if not tap(ix, iy, f"點第 {idx + 1} 個關卡" + (f"（已跳過 {idx} 關）" if idx else "")):
                return None
            time.sleep(m_delay + 0.3)
            continue

        # ---- Adventure menu -> 追憶書庫 icon (label y - 0.036) ----
        if has_text_any(items, ["更換操作", "訓練冒險"]):
            lab = next((it for it in items if it["text"].strip() == "追憶書庫" and 0.40 <= it["y"] <= 0.60), None)
            x, y = (lab["x"], lab["y"] - 0.036) if lab else (0.377, 0.462)
            if not tap(x, y, "冒險選單 -> 追憶書庫圖示"):
                return None
            time.sleep(m_delay + 0.8)
            continue

        # ---- Game home ----
        if has_text_any(items, ["SHORT CUT", "怪彈探險團", "侄彈探險團", "好運怪物"]):
            bx, by = F.quest_button_xy(items)
            if not tap(bx, by, "首頁 -> 冒險鈕"):
                return None
            time.sleep(m_delay + 0.3)
            continue

        tip_ok = next((it for it in items if it["text"] == "OK" and 0.45 <= it["y"] <= 0.70), None)
        if tip_ok and not retry_screen:
            if not tap(tip_ok["x"], tip_ok["y"], "OK"):
                return None
            time.sleep(0.4)
            continue

        # ---- Lobby fallback: 主選單 -> 冒險 (same rule as farm_373, debounced) ----
        tabs = [it for it in items if it["y"] > 0.90 and it["text"].strip() in F.TAB_BAR_LABELS]
        if len(tabs) >= 2:
            if has_text_any([it for it in items if it["y"] < 0.88], F.DANGER_WORDS):
                stop("畫面有商店/轉蛋/寶珠字樣")
                return None
            home_tab = next((it for it in tabs if it["text"].strip() == "主選單"), None)
            if home_tab is None:
                stop("看到分頁列但讀不到主選單")
                return None
            lobby_seen = lobby_seen + 1 if lobby_last == step - 1 else 1
            lobby_last = step
            # Right after a forward tap the next screen is still loading but already shows
            # the tab bar (21:35 live test: 單人 -> two lobby-looking frames). Wait it out.
            if (lobby_seen < 2 or time.time() - forward_at < F.FORWARD_WAIT_S) and home_tapped_at != step - 1:
                time.sleep(0.4)
                continue
            if home_tapped_at == step - 1:
                bx, by = F.quest_button_xy(items)
                if not tap(bx, by, "首頁(分頁列) -> 冒險鈕"):
                    return None
                home_tapped_at = -9
            else:
                if not tap(home_tab["x"], home_tab["y"], "大廳(分頁列) -> 主選單分頁"):
                    return None
                home_tapped_at = step
            time.sleep(m_delay + 0.6)
            continue

        unknown_streak = unknown_streak + 1 if last_unknown == step - 1 else 1
        last_unknown = step
        if unknown_streak == 3:
            log_msg(f"  [Lib {step+1}] 連續 3 次認不出畫面（可能是讀取中）")
            F.dump_nav_screen(client, items, "lib_unknown")
        time.sleep(0.3)


def _on_sigterm(signum: int, frame: Any) -> None:
    raise SystemExit(143)


def main() -> None:
    from ms.core import cli
    cli.check_runs(sys.argv[1:])           # 不認得的參數（含 --help）不啟動，第一件事就檢查
    signal.signal(signal.SIGTERM, _on_sigterm)
    try:                                                   # 裝置鎖：主手機同時只給一支腳本用（2026-11-23）
        from bond_devices import devlock
        devlock().hold_device("main16pm", "刷關")
    except Exception as e:
        if type(e).__name__ == "Busy":
            print(f"{e}，這次不啟動")
            return
    F.start_watchdog(float(F.load_live_config().get("watchdog_s", 300)))
    num_runs = int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].isdigit() else 5
    # Battle + results come from farm_373; only the navigation is replaced.
    F.navigate_to_373_battle = navigate_to_library_battle
    t_start = time.time()
    final_status, error = "FINISHED", None
    try:
        # Bad settings (single mode, options without a recorded screen) never open the phone.
        bad_cfg = validate_library_config(F.load_live_config())
        if bad_cfg:
            final_status, error = "ERROR", bad_cfg
            log_msg(f"  [Lib] 書庫設定不合格，不開手機：{bad_cfg}")
        else:
            with iPhoneClient() as client:
                client.ensure_drivable()
                for idx in range(1, num_runs + 1):
                    cleared_before = F.SESSION["runs_cleared"]
                    t = F.play_one_373_run(client, idx, num_runs)
                    if t is None:
                        final_status, error = "ERROR", no_battle_error(idx, STOP_REASON)
                        break
                    if F.SESSION["runs_cleared"] == cleared_before:
                        final_status, error = "ERROR", f"Run {idx}: 沒有通關，停止整批"
                        log_msg(f"  [Lib] 第 {idx} 場沒有通關，停止整批，請看手機畫面")
                        break
                    time.sleep(0.5)
    except (SystemExit, KeyboardInterrupt):
        final_status = "STOPPED"
        log_msg("=== STOPPED by user, phone released ===")
    except Exception as e:
        final_status, error = "ERROR", f"{type(e).__name__}: {e}"
        log_msg(f"  [Crash] {error}")
        for line in traceback.format_exc().strip().splitlines()[-6:]:
            log_msg(f"    {line}")
    finally:
        total = time.time() - t_start
        log_msg(f"=== LIBRARY BATCH {F.SESSION['runs_cleared']}/{F.SESSION['runs_done']} cleared "
                f"({num_runs} planned) in {total:.1f}s ===")
        F.write_telemetry({"status": final_status, "error": error, "total_runs": num_runs,
                           "run_idx": F.SESSION["runs_done"]})


if __name__ == "__main__":
    main()
