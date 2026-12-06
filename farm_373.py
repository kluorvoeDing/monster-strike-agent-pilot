import json
import math
import os
import re
import signal
import sys
import time
import traceback
from typing import Any, Dict, List, Optional, Tuple
from ms_pilot.core.client import iPhoneClient
from ms_pilot.core.vision import active_deck_slot, check_chest_2100_active, deck_orange_fractions, has_text_any, parse_current_luck
from ms_pilot.core.physics import (
    clamp_launch_vector,
    extract_playfield_balls,
    vector_to_slingshot_drag,
)
from ms_pilot.modes.fast_farm import handle_stamina_recovery, is_stamina_dialog

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")
TELEMETRY_PATH = os.path.join(BASE_DIR, "telemetry.json")
LATEST_BOARD_IMG = os.path.join(BASE_DIR, ".debug_captures", "latest_board.png")
AVATARS_DIR = os.path.join(BASE_DIR, ".debug_captures", "avatars")

CLEAR_KEYS = ["特別獎勵", "過關獎勵", "破關情報", "STAGE CLEAR", "運氣獎勵"]
BLOCK_KEYS = ["連線中", "行動裝置拿到訊號"]

DEFAULT_CONFIG: Dict[str, Any] = {
    "quest_keywords": ["373", "奇蹟魔術", "奇蹟時刻"],
    "priority_target_slot": 3,
    "gauge_hold_ms": 30,
    "pull_length": 0.18,
    # Minimum wait after release before we start polling for a settled board.
    "post_shot_wait_s": 2.0,
    "menu_tap_delay_s": 0.5,
    "settlement_tap_delay_s": 0.3,
    "slot_duration_ms": {"1": 150, "2": 510, "3": 150, "4": 510},
    "enable_extra_chest": True,
    "allow_stamina_cans": True,
    "auto_strike_shot": True,
    # "equal_px": same finger distance in every direction (pull_length = fraction of screen height).
    # "normalized": legacy mode, horizontal drags are ~half as long as vertical ones.
    "pull_mode": "equal_px",
    # Screenshot the board before every shot for the console (costs one extra phone call per turn).
    "board_capture": True,
    "paused": False,
}

# Logical screen size used to convert between normalized coords and pixels.
SCREEN_W, SCREEN_H = 552, 1200
MAX_CONSECUTIVE_RETRIES = 2

RECENT_LOGS: List[str] = []
# Session-wide stats shown in the console. Merged into every telemetry write.
SESSION: Dict[str, Any] = {
    "started_at": time.time(),
    "runs_done": 0,
    "runs_cleared": 0,
    "run_times": [],
    "turns": [],
    "retries": 0,
    "resyncs": 0,
    "luck": None,
}


LOG_PATH = os.path.join(BASE_DIR, "farm.log")
LOG_MAX_BYTES = 512 * 1024


WATCHDOG: Dict[str, float] = {"t": time.time()}


def start_watchdog(limit_s: float) -> None:
    """
    Stop the script if nothing was logged for limit_s seconds (every tap and every turn
    logs, so silence means a hung phone call or an idle loop). Same idea as farm_fight.
    """
    import threading

    def loop() -> None:
        while True:
            time.sleep(5)
            idle = time.time() - WATCHDOG["t"]
            if idle < limit_s:
                continue
            log_msg(f"  [Watchdog] {idle:.0f}s 沒有任何進展，判定空轉，停止腳本")
            try:
                write_telemetry({"status": "WATCHDOG", "error": f"空轉 {idle:.0f}s，已自動停止"})
            except Exception:
                pass
            os.kill(os.getpid(), signal.SIGTERM)
            # A hung phone call blocks the main thread; release the phone and exit hard.
            time.sleep(20)
            try:
                with iPhoneClient() as c2:
                    c2.release_owner()
            except Exception:
                pass
            log_msg("  [Watchdog] 主執行緒沒有回應，強制結束")
            os._exit(3)

    threading.Thread(target=loop, daemon=True).start()


def log_msg(msg: str) -> None:
    WATCHDOG["t"] = time.time()
    print(msg, flush=True)
    line = f"[{time.strftime('%H:%M:%S')}] {msg.strip()}"
    RECENT_LOGS.append(line)
    if len(RECENT_LOGS) > 45:
        del RECENT_LOGS[:-45]
    try:
        # Single rolling log file: truncated when it grows past LOG_MAX_BYTES.
        mode = "w" if os.path.isfile(LOG_PATH) and os.path.getsize(LOG_PATH) > LOG_MAX_BYTES else "a"
        with open(LOG_PATH, mode, encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d')} {line}\n")
    except OSError:
        pass


def load_live_config() -> Dict[str, Any]:
    """Hot-reload config.json on every turn/action so console changes take effect immediately."""
    try:
        if os.path.isfile(CONFIG_PATH):
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
                merged = DEFAULT_CONFIG.copy()
                merged.update(data)
                return merged
    except Exception as e:
        print(f"  [Config Warning] {e}")
    return DEFAULT_CONFIG.copy()


def write_telemetry(payload: Dict[str, Any]) -> None:
    # A pause from the console is not idling: keep the watchdog quiet while paused.
    if payload.get("status") == "PAUSED":
        WATCHDOG["t"] = time.time()
    try:
        payload["timestamp"] = time.time()
        payload["pid"] = os.getpid()
        payload.setdefault("stage", load_live_config().get("stage"))
        payload["session"] = SESSION
        payload["recent_logs"] = RECENT_LOGS[-30:]
        tmp_path = TELEMETRY_PATH + ".tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        os.replace(tmp_path, TELEMETRY_PATH)
    except Exception:
        pass


def save_image_atomic(im: Any, target_path: str) -> None:
    """Save PIL image atomically via .tmp rename so the console never reads a partial file."""
    os.makedirs(os.path.dirname(target_path), exist_ok=True)
    tmp_path = target_path + ".tmp.png"
    im.save(tmp_path, format="PNG")
    os.replace(tmp_path, target_path)


def refresh_team_avatars_from_deploy_screen(client: iPhoneClient) -> None:
    """Crop the 4 character slot portraits on the team selection screen for the console UI."""
    try:
        im = client.get_screenshot_image()
        if not im:
            return
        os.makedirs(AVATARS_DIR, exist_ok=True)
        W, H = im.size
        boxes = {
            1: (0.125, 0.468, 0.290, 0.552),
            2: (0.320, 0.468, 0.485, 0.552),
            3: (0.512, 0.468, 0.678, 0.552),
            4: (0.722, 0.468, 0.888, 0.552),
        }
        for slot, (x1, y1, x2, y2) in boxes.items():
            crop = im.crop((int(x1 * W), int(y1 * H), int(x2 * W), int(y2 * H)))
            save_image_atomic(crop, os.path.join(AVATARS_DIR, f"slot_{slot}.png"))
    except Exception:
        pass


TAB_BAR_LABELS = ("怪物", "商店", "轉蛋", "好友", "彈珠好手", "主選單")
DANGER_WORDS = ["轉蛋", "購買", "寶珠", "付款", "抽", "商店"]
# App names seen on the iPhone home screen (2026-10-26 capture). Used only to tell the
# iOS home screen apart from game screens.
SPRINGBOARD_LABELS = ("App Store", "照片", "Gmail", "YouTube", "YouTube Music", "Facebook",
                      "Discord", "ChatGPT", "Claude", "Gemini", "小紅書", "購物", "遊戲", "股票", "影音")
GAME_APP_LABEL = "怪物彈珠"
FORWARD_WAIT_S = 8.0  # after 單人 the helper list took 5+ s to load (22:12)
SAME_TAP_LIMIT = 5      # the same tap this many times in a row = stuck, stop
APP_LAUNCH_LIMIT = 2    # open the game from the iPhone home screen at most this often per run


def quest_button_xy(items: List[Dict[str, Any]]) -> Tuple[float, float]:
    """Centre of the big 冒險 button on the home screen (verified at y≈0.786)."""
    it = next((i for i in items if i["text"].strip() == "冒險" and 0.70 <= i["y"] <= 0.86
               and abs(i["x"] - 0.5) < 0.12), None)
    return (it["x"], it["y"]) if it else (0.50, 0.786)


# Results screens (特別獎勵 page, verified 2026-10-26 22:00). Not 「特別獎勵」 alone: the
# library list header also says 「特別獎勵（僅限絕級）」.
RESULT_SCREEN_WORDS = ["過關獎勵", "運氣獎勵", "破關情報", "獲得徽章", "自動合成結果", "攻略提示"]


def result_ok_button(items: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Bottom OK of the item/clear-info results page (14_result_items: OK at y 0.921)."""
    if not has_text_any(items, ["破關情報", "獲得徽章", "自動合成結果"]):
        return None
    return next((it for it in items if it["text"].strip() == "OK" and it["y"] > 0.85), None)


def is_clear_animation(items: List[Dict[str, Any]]) -> bool:
    """STAGE CLEAR / 過關 / 連線中 frames still show 「BATTLE n/n」 (2026-10-26 22:14)."""
    return any(("STAGE" in (u := it["text"].upper().replace("Â", "A")) and "CLEAR" in u)
               or it["text"].strip() == "過關"
               or "連線中" in it["text"] for it in items)


def is_result_screen(items: List[Dict[str, Any]]) -> bool:
    return has_text_any(items, RESULT_SCREEN_WORDS) and not any(
        it["text"].strip() == "主選單" for it in items)


def is_continue_or_purchase(items: List[Dict[str, Any]]) -> bool:
    """
    Continue (接關) or purchase dialog. 「無接關」 is the no-continue bonus on the
    特別獎勵 results screen (2026-10-26 22:00), not a continue dialog.
    """
    # 攻略提示 popup (title + OK) can mention 接關/寶珠 in its body, e.g. 「接關只需消耗1個寶珠！」
    # (2026-10-31 11:22, 60 spins and an aborted run). Only a lone button-like word counts there.
    tip_popup = any(it["text"].strip() == "攻略提示" for it in items) and \
        any(it["text"].strip() == "OK" and 0.50 <= it["y"] <= 0.65 for it in items)
    if tip_popup:
        return any(it["text"].strip().upper() in ("接關", "購買", "付款", "CONTINUE") for it in items)
    for it in items:
        t = it["text"]
        if "購買" in t or "付款" in t or "CONTINUE" in t.upper():
            return True
        # 2026-11-19 改版後的接關窗：「繼續挑戰？／寶珠1個 全員復活！／目前持有寶珠」，沒有「接關」兩字
        if "繼續挑戰" in t or "全員復活" in t or "持有寶珠" in t:
            return True
        # Not a continue dialog: 「無接關」 (results bonus), 「0接關進入EX追加關卡！」 (stage note on
        # the library banner, 2026-10-26 23:02).
        # 神殿列表的說明「無接關獎勵中保證出現2個英雄果實！」的「無」會讀錯（2026-12-01 01:58 iPad 讀成「黑接關獎勵…」，
        # 四台都停）。只拿掉這段固定文字，同一行剩下的字照樣檢查（OCR 可能把兩行併成一行，不能整行放過）。
        t = re.sub(r"[^\s，。！、關]?接關獎勵中保證出現", "", t)
        if "接關" in t and not re.search(r"(?:[0０零無未]|不可)\s*接關", t) and "EX" not in t.upper():
            return True
    return False


def is_extra_chance(items: List[Dict[str, Any]]) -> bool:
    """「EXTRA CHANCE！ 您有機會挑戰追加關卡！ … 要挑戰嗎？ *不可接關 [挑戰][放棄]」 (46_extra_chance)."""
    return any("EXTRA" in it["text"].upper() and "CHANCE" in it["text"].upper() for it in items) \
        or has_text_any(items, ["挑戰追加關卡"])


def handle_extra_chance(client: iPhoneClient, items: List[Dict[str, Any]]) -> bool:
    """
    Answer the EX (追加關卡) offer: 挑戰 when accept_extra_stage is on (default), else 放棄.
    Returns True when a button was tapped. The EX battle then runs like a normal battle.
    """
    accept = bool(load_live_config().get("accept_extra_stage", True))
    word = "挑戰" if accept else "放棄"
    btn = next((it for it in items if it["text"].strip() == word and 0.55 <= it["y"] <= 0.68), None)
    if btn is None:
        log_msg(f"  [EX] 追加關卡對話框找不到「{word}」按鈕，不點")
        dump_nav_screen(client, items, "extra_chance")
        return False
    name = next((it["text"] for it in items if 0.44 <= it["y"] <= 0.475 and len(it["text"]) >= 2), "?")
    log_msg(f"  [EX] 追加關卡「{name}」-> {word} -> tap ({btn['x']:.3f}, {btn['y']:.3f})")
    client.tap(btn["x"], btn["y"])
    return True


def is_ios_home(items: List[Dict[str, Any]]) -> bool:
    """iPhone home screen (the game is not in front): app labels, no game tab bar."""
    if any(it["text"].strip() == "主選單" for it in items):
        return False
    names = {it["text"].strip() for it in items}
    return sum(1 for n in SPRINGBOARD_LABELS if n in names) >= 3


def dump_nav_screen(client: iPhoneClient, items: List[Dict[str, Any]], name: str = "nav_unknown") -> None:
    """Save the screen AND its OCR, so the failure can be replayed offline later."""
    try:
        d = os.path.join(BASE_DIR, ".debug_captures")
        im = client.get_screenshot_image()
        if im:
            save_image_atomic(im, os.path.join(d, f"{name}.png"))
        with open(os.path.join(d, f"{name}.json"), "w", encoding="utf-8") as f:
            json.dump(items, f, ensure_ascii=False)
        log_msg(f"  [Nav ?] 已存畫面 {name}.png/json")
    except Exception:
        pass


def navigate_to_373_battle(
    client: iPhoneClient,
    max_steps: int = 40,
) -> Optional[str]:
    chest_checked = False
    scroll_attempts = 0
    last_sig: Tuple[str, ...] = ()
    repeat = 0
    budget = max_steps
    launches = 0
    home_tapped_at = -9
    lobby_seen = 0
    forward_at = -9.0   # time of the last forward tap (究極 / 單人 / Helper / Deploy)
    lobby_last = -9
    unknown_streak = 0
    last_unknown = -9
    last_tap: Optional[Tuple[float, float]] = None
    same_tap = 0

    def nav_tap(step_no: int, x: float, y: float, why: str) -> bool:
        """Every navigation tap goes through here: logged, and stopped if it keeps repeating."""
        nonlocal last_tap, same_tap
        key = (round(x, 2), round(y, 2))
        same_tap = same_tap + 1 if key == last_tap else 1
        last_tap = key
        if same_tap > SAME_TAP_LIMIT:
            log_msg(f"  [Nav {step_no}] 同一點已連點 {SAME_TAP_LIMIT} 次仍沒進展 ({x:.3f}, {y:.3f})，停止導航")
            return False
        log_msg(f"  [Nav {step_no}] {why} -> tap ({x:.3f}, {y:.3f})")
        client.tap(x, y)
        return True

    step = -1
    while True:
        step += 1
        if step >= budget:
            break
        cfg = load_live_config()
        while cfg.get("paused"):
            write_telemetry({"status": "PAUSED"})
            time.sleep(1.0)
            cfg = load_live_config()

        m_delay = float(cfg.get("menu_tap_delay_s", 0.5))
        quest_keywords = cfg.get("quest_keywords", DEFAULT_CONFIG["quest_keywords"])
        allow_stamina_cans = cfg.get("allow_stamina_cans", True)
        enable_extra_chest = cfg.get("enable_extra_chest", True)

        items = client.get_ocr_items()
        write_telemetry({"status": "NAV", "nav_step": step + 1})

        # Same screen over and over = this navigator does not understand it. Save evidence
        # and stop instead of tapping blindly (a stray tap could land on 商店 / 轉蛋).
        sig = tuple(sorted(it["text"] for it in items if 0.15 < it["y"] < 0.88))[:25]
        # Loading screens have almost no text; only count screens we can actually read.
        repeat = repeat + 1 if (sig == last_sig and len(sig) >= 4) else 0
        last_sig = sig
        if repeat >= 6:
            log_msg(f"  [Nav Stuck] same screen {repeat + 1} times: {' | '.join(sig[:8])}")
            dump_nav_screen(client, items, "nav_stuck")
            return None

        def tap(x: float, y: float, why: str) -> bool:
            ok_ = nav_tap(step + 1, x, y, why)
            if not ok_:
                dump_nav_screen(client, items, "nav_stuck")
            return ok_

        # iPhone home screen: the game was closed or sent to the background. Open it again.
        if is_ios_home(items):
            if launches >= APP_LAUNCH_LIMIT:
                log_msg(f"  [Nav {step+1}] 已打開遊戲 {launches} 次仍回到 iPhone 主畫面，停止")
                dump_nav_screen(client, items, "nav_stuck")
                return None
            app = next((it for it in items if it["text"].strip() == GAME_APP_LABEL and it["y"] < 0.95), None)
            launched = False
            if launches == 0:
                # First try: launch by app name (works from any home page, and on a cold start).
                try:
                    log_msg(f"  [Nav {step+1}] iPhone 主畫面 -> 用 App 名稱啟動「{GAME_APP_LABEL}」")
                    res = client.run_steps([{"kind": "launch_app", "app": GAME_APP_LABEL}])
                    launched = not (isinstance(res, dict) and res.get("ok") is False)
                    if not launched:
                        log_msg(f"  [Nav {step+1}] 用名稱啟動失敗: {str(res)[:160]}")
                except Exception as e:
                    log_msg(f"  [Nav {step+1}] 用名稱啟動失敗: {e}")
            if not launched:
                if app is None:
                    log_msg(f"  [Nav {step+1}] 在 iPhone 主畫面，但這一頁找不到「{GAME_APP_LABEL}」圖示，停止")
                    dump_nav_screen(client, items, "nav_stuck")
                    return None
                # The label sits under the icon; tap the icon itself.
                if not tap(app["x"], app["y"] - 0.05, "iPhone 主畫面 -> 點怪物彈珠圖示"):
                    return None
            launches += 1
            budget = max(budget, step + 1 + max_steps)  # loading after a launch needs more steps
            time.sleep(8.0)
            continue

        it_battle = next((it for it in items if it["text"].startswith("BATTLE") and it["y"] > 0.80), None)
        if it_battle and is_clear_animation(items):
            log_msg(f"  [Nav {step+1}] 看到 BATTLE 但畫面是通關動畫，交給結算流程")
            run_settlement(client)
            continue
        if it_battle:
            log_msg(f"  [Battle Active] step={step}")
            return "RESUMED" if step == 0 else "FRESH"

        # Results screens left over from an interrupted run (22:06: the script was started
        # while 特別獎勵 was showing). Advance them the way the results loop does.
        if is_extra_chance(items):
            if not handle_extra_chance(client, items):
                return None
            forward_at = time.time()
            time.sleep(1.5)
            continue

        if is_result_screen(items):
            log_msg(f"  [Nav {step+1}] 停在結算畫面 -> 交給結算流程")
            run_settlement(client)
            continue

        # Stage-details popup (its monster grid also says 大家的過關怪物): close it.
        if has_text_any(items, ["關卡詳情", "關卡情報"]):
            ok = next((it for it in items if it["text"].strip() == "OK" and it["y"] > 0.75), None)
            if not tap(ok["x"] if ok else 0.5, ok["y"] if ok else 0.837, "關閉關卡詳情"):
                return None
            time.sleep(m_delay)
            continue

        if is_stamina_dialog(items):
            if handle_stamina_recovery(client, items, allow_stamina_cans):
                continue
            return None

        # Announcement popups (e.g. 「帕茲露降臨！！ 快從活動冒險挑戰吧」) carry words like
        # 活動冒險 that would match menu rules below; close them first via their OK.
        popup_ok = next((it for it in items if it["text"].strip() == "OK" and 0.50 <= it["y"] <= 0.80), None)
        if popup_ok and not any(it["text"].strip() == "出擊" for it in items):
            if not tap(popup_ok["x"], popup_ok["y"], "關閉公告彈窗"):
                return None
            time.sleep(m_delay)
            continue

        it_retry = next(
            (it for it in items if any(k in it["text"] for k in ["再挑戰", "相同隊伍", "再次出擊"])),
            None,
        )
        if it_retry:
            if not tap(it_retry["x"], it_retry["y"], "Quick retry"):
                return None
            time.sleep(m_delay + 0.3)
            continue

        it_deploy = next((it for it in items if it["text"].strip() == "出擊" and 0.58 <= it["y"] <= 0.82), None)
        if it_deploy:
            if enable_extra_chest and not chest_checked:
                if not check_chest_2100_active(client):
                    log_msg("  [Assist Item] 寶箱+2 is off, turning it on")
                    client.tap(0.136, 0.677)  # nav-tap-ok: 寶箱+2, logged on the lines around it
                    time.sleep(m_delay)
                    on = check_chest_2100_active(client)
                    log_msg(f"  [Assist Item] 寶箱+2 now {'ON' if on else 'still OFF (check manually)'}")
                else:
                    log_msg("  [Assist Item] 寶箱+2 already on")
                chest_checked = True
            refresh_team_avatars_from_deploy_screen(client)
            if not tap(it_deploy["x"], it_deploy["y"], "Deploy"):
                return None
            forward_at = time.time()
            time.sleep(m_delay + 1.0)
            continue

        if has_text_any(items, ["選擇幫手", "好友幫手角色", "大家的過關怪物"]):
            if not tap(0.500, 0.680, "Helper"):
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

        # 喚回冒險 must match exactly: the home screen shows 「喚回冒險中」 under the quest
        # button while a recalled quest is active, which made home look like the list.
        is_quest_list = has_text_any(items, ["出現中的冒險", "時間表"]) or any(
            it["text"].strip() == "喚回冒險" for it in items)
        if is_quest_list:
            luck = parse_banner_luck(items, quest_keywords)
            if luck is not None and luck != SESSION["luck"]:
                SESSION["luck"] = luck
                log_msg(f"  [Luck] {luck}/99 (quest banner)")

            it_banner = next(
                (it for it in items if any(k in it["text"] for k in quest_keywords) and 0.25 <= it["y"] <= 0.85),
                None,
            )

            target_tab = cfg.get("tab")
            if target_tab and not it_banner:
                it_tab = next((it for it in items if target_tab in it["text"] and 0.20 <= it["y"] <= 0.26), None)
                if it_tab:
                    if not tap(it_tab["x"], it_tab["y"], f"Switching to tab '{target_tab}'"):
                        return None
                    time.sleep(m_delay + 0.4)
                    continue

            difficulty = str(cfg.get("difficulty", "究極"))
            if it_banner:
                it_diff = next(
                    (it for it in items if it["text"].strip() == difficulty and 0.02 <= (it["y"] - it_banner["y"]) <= 0.18),
                    None,
                )
                if it_diff:
                    if not tap(0.350, it_diff["y"], f"Tapping '{difficulty}' under banner"):
                        return None
                    forward_at = time.time()
                    time.sleep(m_delay)
                    continue
                else:
                    if not tap(0.350, it_banner["y"], f"Expanding banner '{it_banner['text']}'"):
                        return None
                    time.sleep(m_delay)
                    continue
            else:
                it_diff = next((it for it in items if it["text"].strip() == difficulty and 0.30 <= it["y"] <= 0.78), None)
                if it_diff:
                    if not tap(0.350, it_diff["y"], f"Tapping '{difficulty}'"):
                        return None
                    time.sleep(m_delay)
                    continue

            if scroll_attempts < 4:
                scroll_attempts += 1
                log_msg(f"  [Nav {step+1}] 找不到橫幅，往下捲 ({scroll_attempts}/4)")
                client.drag(0.50, 0.72, 0.50, 0.32, hold_ms=40, duration_ms=260)
                time.sleep(m_delay + 0.3)
                continue
            scroll_attempts = 0
            log_msg(f"  [Nav {step+1}] 找不到橫幅，捲回頂端")
            client.drag(0.50, 0.32, 0.50, 0.75, hold_ms=40, duration_ms=260)
            time.sleep(m_delay + 0.3)
            continue

        is_category = has_text_any(items, ["更換操作", "訓練冒險"]) or (
            has_text_any(items, ["活動冒險"]) and not is_quest_list
        )
        if is_category:
            # The 活動冒險 caption itself does not respond; tap the icon just above it
            # (verified live in farm_fight 2026-10-26).
            ev = next((it for it in items if it["text"].strip() == "活動冒險" and 0.35 <= it["y"] <= 0.65), None)
            ex, ey = (ev["x"], ev["y"] - 0.036) if ev else (0.16, 0.462)
            if not tap(ex, ey, "冒險選單 -> 活動冒險圖示"):
                return None
            time.sleep(m_delay + 0.3)
            continue

        if has_text_any(items, ["SHORT CUT", "怪彈探險團", "侄彈探險團", "好運怪物"]):
            # (0.50, 0.835) is the 「合作活動進行中！」 caption under the button and does
            # nothing; tap where OCR reads 冒險 instead.
            bx, by = quest_button_xy(items)
            if not tap(bx, by, "首頁 -> 冒險鈕"):
                return None
            time.sleep(m_delay + 0.3)
            continue

        tip_ok = next((it for it in items if it["text"] == "OK" and 0.45 <= it["y"] <= 0.70), None)
        if tip_ok:
            if not tap(tip_ok["x"], tip_ok["y"], "OK"):
                return None
            time.sleep(0.4)
            continue

        # Lobby fallback (same rule as farm_fight, verified live): any lobby page the rules
        # above do not know (e.g. the collab 任務 page that opened after run 2 on
        # 2026-10-26) still shows the bottom tab bar. Tap 主選單 (safe, returns home),
        # then the big quest button.
        tabs = [it for it in items if it["y"] > 0.90 and it["text"].strip() in TAB_BAR_LABELS]
        if len(tabs) >= 2:
            # The tab bar also shows on 商店 / 轉蛋 / 好友 pages; never tap blind there.
            if has_text_any([it for it in items if it["y"] < 0.90], DANGER_WORDS):
                log_msg(f"  [Nav {step+1}] 畫面有商店/轉蛋/購買字樣，停止導航等使用者處理")
                dump_nav_screen(client, items, "nav_stuck")
                return None
            home_tab = next((it for it in tabs if it["text"].strip() == "主選單"), None)
            if home_tab is None:
                log_msg(f"  [Nav {step+1}] 看到分頁列但讀不到主選單，停止導航")
                dump_nav_screen(client, items, "nav_stuck")
                return None
            # A screen in transition (e.g. right after 單人, before the helper list loads)
            # still shows the tab bar. Only act once the same lobby page shows twice in a row.
            # (2026-10-26 21:12: one transition frame sent the run back to 主選單.)
            lobby_seen = lobby_seen + 1 if lobby_last == step - 1 else 1
            lobby_last = step
            if (lobby_seen < 2 or time.time() - forward_at < FORWARD_WAIT_S) and home_tapped_at != step - 1:
                time.sleep(0.4)
                continue
            if home_tapped_at == step - 1:
                # Previous step tapped 主選單 and we are still in the lobby: this is home.
                bx, by = quest_button_xy(items)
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
            log_msg(f"  [Nav {step+1}] 連續 3 次認不出畫面（可能是讀取中）")
            dump_nav_screen(client, items, "nav_unknown")
        time.sleep(0.3)

    return None


def parse_banner_luck(items: List[Dict[str, Any]], quest_keywords: List[str]) -> Optional[int]:
    """
    Read '最高 ♣ 7' from the banner of OUR quest (OCR often turns ♣ into junk like '必').
    Only the luck text on the same banner row as the quest name counts, so other
    quests' luck on the list is ignored.
    """
    names = [it for it in items if any(k in it["text"] for k in quest_keywords)]
    for it in items:
        txt = it["text"].strip()
        if "最高" not in txt:
            continue
        if not any(0.0 <= it["y"] - n["y"] <= 0.06 for n in names):
            continue
        if "極" in txt:
            return 99
        m = re.search(r"最高\D{0,3}(\d{1,2})", txt)
        if m:
            return int(m.group(1))
    return None


def launch_drag(
    ux: float,
    uy: float,
    pull_len: float,
    mode: str = "equal_px",
    anchor: Tuple[float, float] = (0.50, 0.45),
) -> Tuple[float, float, float, float]:
    """
    Slingshot drag for a launch direction given in normalized coords.
    (ux*W, uy*H) is the true on-screen direction, so in equal_px mode we keep that
    direction and make the finger travel pull_len * screen height in every direction.
    """
    if mode != "equal_px":
        return vector_to_slingshot_drag(ux, uy, anchor=anchor, pull_len=pull_len)
    px, py = ux * SCREEN_W, uy * SCREEN_H
    n = math.hypot(px, py) or 1.0
    dist_px = pull_len * SCREEN_H
    dx, dy = dist_px * px / n / SCREEN_W, dist_px * py / n / SCREEN_H
    ax, ay = anchor
    # Shrink the whole pull uniformly if it would leave the screen. Clamping x and y
    # separately would bend the launch direction.
    scale = 1.0
    for a, d in ((ax, dx), (ay, dy)):
        end = a - d
        if end < 0.06:
            scale = min(scale, (a - 0.06) / d)
        elif end > 0.94:
            scale = min(scale, (a - 0.94) / d)
    return ax, ay, ax - dx * scale, ay - dy * scale


def judge_last_shot(
    fired_slot: int,
    pre: Dict[int, Tuple[float, float]],
    post: Dict[int, Tuple[float, float]],
) -> Tuple[str, Optional[int], float]:
    """
    Decide what happened to the last shot.
    `pre` holds only MEASURED positions (the shooter is often missing because its aim ring
    hides the label). Returns (verdict, mover, displacement):
      "moved"      - a ball clearly moved; mover is the slot that actually fired
      "not_fired"  - the fired slot was measured before AND after and did not move
      "unknown"    - not enough evidence; assume the shot went off and advance rotation
    """
    mover, disp = detect_actual_shooter(pre, post)
    if mover is not None and disp > 0.06:
        return "moved", mover, disp
    if fired_slot in pre and fired_slot in post and len(set(pre) & set(post)) >= 3:
        d = math.hypot(pre[fired_slot][0] - post[fired_slot][0], pre[fired_slot][1] - post[fired_slot][1])
        if d < 0.02:
            return "not_fired", fired_slot, d
    return "unknown", mover, disp


def _positions(balls: List[Dict[str, Any]]) -> Dict[int, Tuple[float, float]]:
    return {b["slot"]: (b["x"], b["y"]) for b in balls if b.get("slot") in (1, 2, 3, 4)}


def _board_stable(a: Dict[int, Tuple[float, float]], b: Dict[int, Tuple[float, float]], tol: float = 0.015) -> bool:
    common = set(a) & set(b)
    if len(common) < 2:
        return False
    return all(math.hypot(a[s][0] - b[s][0], a[s][1] - b[s][1]) <= tol for s in common)


def detect_actual_shooter(
    pre: Dict[int, Tuple[float, float]],
    post: Dict[int, Tuple[float, float]],
) -> Tuple[Optional[int], float]:
    """
    In Monster Strike, only the launched ball changes position during a turn
    (allies that get hit stay put). So the slot that moved the most between the
    pre-shot scan and the next settled scan is the ball that ACTUALLY fired.
    Returns (slot or None, max_displacement).
    """
    best_slot, best_d = None, 0.0
    for s in set(pre) & set(post):
        d = math.hypot(pre[s][0] - post[s][0], pre[s][1] - post[s][1])
        if d > best_d:
            best_slot, best_d = s, d
    return best_slot, best_d


def _tap_tip_ok(client: iPhoneClient, items: List[Dict[str, Any]]) -> bool:
    tip_ok = next((it for it in items if it["text"] == "OK" and 0.50 <= it["y"] <= 0.65), None)
    if tip_ok:
        client.tap(tip_ok["x"], tip_ok["y"])
        time.sleep(0.3)
        return True
    return False


def wait_for_turn(
    client: iPhoneClient,
    fired_slot: Optional[int],
    t_fire: float,
    min_wait_s: float = 0.0,
    max_wait_s: float = 30.0,
    stuck_after_s: float = 12.0,
) -> Tuple[str, Optional[int], List[Dict[str, Any]], List[Dict[str, Any]], Any]:
    """
    Wait until the game hands the turn to the next ball, using the deck at the bottom
    (the active card is drawn raised). This is ground truth for both "can I shoot now?"
    and "which ball is up?", so no guessing from OCR positions.
    Returns (state, slot, items, balls, screenshot), state in
      READY  - slot has the turn (seen on two consecutive frames)
      STUCK  - the slot we fired still has the turn long after the drag (drag not registered)
      CLEAR  - stage cleared / results screen
      TIMEOUT
    """
    if min_wait_s > 0:
        time.sleep(min_wait_s)
    t0 = time.time()
    prev: Optional[int] = None
    prev_since = 0.0
    last_ocr = 0.0
    items: List[Dict[str, Any]] = []
    expected = fired_slot % 4 + 1 if fired_slot else None
    while time.time() - t0 < max_wait_s:
        im = client.get_screenshot_image()
        s = active_deck_slot(im)
        if s is not None and s != fired_slot:
            if s != prev:
                prev, prev_since = s, time.time()
                continue
            # Out-of-order reads (card effects) must hold longer before we trust them.
            hold = 0.0 if (expected is None or s == expected) else 1.2
            if time.time() - prev_since >= hold:
                items = client.get_ocr_items()
                if has_text_any(items, CLEAR_KEYS):
                    return "CLEAR", None, items, [], im
                if _tap_tip_ok(client, items):
                    prev = None
                    continue
                return "READY", s, items, extract_playfield_balls(items), im
            prev = s
            continue
        prev = None
        if s is not None and s == fired_slot and time.time() - t_fire > stuck_after_s:
            items = client.get_ocr_items()
            return "STUCK", s, items, extract_playfield_balls(items), im
        if s is None and time.time() - last_ocr > 2.0:
            # Nobody has the turn: enemy attack, transition, or the stage is over.
            last_ocr = time.time()
            items = client.get_ocr_items()
            if has_text_any(items, CLEAR_KEYS):
                return "CLEAR", None, items, [], im
            _tap_tip_ok(client, items)
        time.sleep(0.05)
    return "TIMEOUT", None, items, [], None


def run_settlement(client: iPhoneClient, run_idx: int = 0, total_runs: int = 0,
                   turn_count: int = 0, resyncs: int = 0) -> None:
    """
    Tap through the results pages until the lobby tab bar (or a quest list / retry
    screen) shows. Used after every battle, and by the navigators when a script is
    started in the middle of the results (2026-10-26 22:06 / 22:09).
    """
    settlement_start = time.time()
    while time.time() - settlement_start < 55.0:
        cfg = load_live_config()
        s_delay = float(cfg.get("settlement_tap_delay_s", 0.3))
        items = client.get_ocr_items()
        luck = parse_current_luck(items)
        # Only trust "達成運極" here; the other patterns are too loose on the results screen.
        if luck == 99 and luck != SESSION["luck"]:
            SESSION["luck"] = luck
            log_msg(f"  [Luck] {luck}/99")
        write_telemetry({"status": "SETTLE", "run_idx": run_idx, "total_runs": total_runs,
                         "turn_count": turn_count, "resyncs": resyncs})

        # Continue / purchase dialog (after a loss): never tap anything here, the OK
        # rules below could spend orbs. Leave it to the navigator, which stops the batch.
        # (寶珠 alone is not checked: the first-clear reward screen shows 寶珠.)
        if is_continue_or_purchase(items):
            log_msg("  [Settle] 畫面有接關/購買字樣，不點任何東西")
            dump_nav_screen(client, items, "settle_danger")
            break

        # EX offer after a no-continue clear: answer it and leave the results; the EX battle
        # (or the deploy flow) is picked up by the navigator as the next run.
        if is_extra_chance(items):
            handle_extra_chance(client, items)
            time.sleep(1.5)
            break

        texts = " | ".join(it["text"] for it in items if 0.05 < it["y"] < 0.97)[:160]
        # 「主選單」 only counts as the tab-bar button: the 攻略提示 popup on the results says
        # 「從主選單畫面進行隊伍編組！」 and ended the results early (2026-10-26 22:14 / 22:21).
        hit = next((k for k in ["選擇遊玩類型", "出現中的冒險", "時間表", "再挑戰", "相同隊伍"]
                    if has_text_any(items, [k])), None)
        if hit is None and any(it["text"].strip() == "喚回冒險" for it in items):
            hit = "喚回冒險"
        if hit is None and any(it["text"].strip() == "主選單" and it["y"] > 0.90 for it in items):
            hit = "主選單分頁"
        if hit:
            log_msg(f"  [Settle] 結算結束（看到「{hit}」）畫面文字: {texts}")
            break
        # Bottom tab bar visible = settlement over; never tap blindly past this point.
        if sum(1 for it in items if it["y"] > 0.90 and it["text"].strip() in
               ("怪物", "商店", "轉蛋", "好友", "彈珠好手", "主選單")) >= 2:
            log_msg(f"  [Settle] 結算結束（看到分頁列）畫面文字: {texts}")
            break

        friend_cancel = next(
            (it for it in items if any(k in it["text"] for k in ["不申請", "取消", "拒絕"])),
            None,
        )
        if friend_cancel:
            client.tap(friend_cancel["x"], friend_cancel["y"])
            time.sleep(s_delay)
            continue

        tip_ok = next((it for it in items if it["text"] == "OK" and 0.50 <= it["y"] <= 0.65), None)
        if tip_ok or has_text_any(items, ["攻略提示"]):
            client.tap(0.501, 0.605)
            time.sleep(s_delay)
            continue

        if has_text_any(items, ["特別獎勵", "過關獎勵", "速度獎勵", "運氣獎勵", ">>"]):
            client.run_steps([
                {"kind": "tap", "x": 0.500, "y": 0.650},
                {"kind": "pause", "ms": 80},
                {"kind": "tap", "x": 0.500, "y": 0.650},
                {"kind": "pause", "ms": 80},
                {"kind": "tap", "x": 0.500, "y": 0.650},
            ])
            time.sleep(s_delay)
            continue

        bottom_ok = next((it for it in items if it["text"] == "OK" and it["y"] > 0.80), None)
        if bottom_ok or has_text_any(items, ["破關情報", "獲得徽章", "合成", "道具", "階級提升", "達成運極"]):
            client.tap(0.497, 0.921)
            time.sleep(s_delay + 0.2)
            continue

        # Unknown animation frame: tap to advance (never on any orb / purchase dialog)
        if not has_text_any(items, ["寶珠", "購買", "商店"]):
            # Log blind taps on screens that have readable text, so a wrong turn after the
            # results (e.g. into the collab 任務 page, 2026-10-26) can be traced next time.
            texts = [it["text"] for it in items if 0.10 < it["y"] < 0.90]
            if len(texts) >= 3:
                log_msg(f"  [Settle] 盲點中央 (0.50, 0.65)，畫面文字: {' | '.join(texts[:8])}")
            client.tap(0.500, 0.650)
        time.sleep(0.25)


def play_one_373_run(client: iPhoneClient, run_idx: int, total_runs: int) -> Optional[float]:
    log_msg(f"=== RUN {run_idx}/{total_runs} ===")
    t0 = time.time()

    nav_mode = navigate_to_373_battle(client)
    if not nav_mode:
        log_msg(f"  [Run {run_idx} Aborted] Could not navigate to battle.")
        return None

    turn_count = 0
    combat_start = time.time()
    slot_memory: Dict[int, Tuple[float, float]] = {
        1: (0.20, 0.52), 2: (0.38, 0.52), 3: (0.58, 0.52), 4: (0.78, 0.52),
    }
    fired_slot: Optional[int] = None
    resyncs = 0
    seen_slots: set = set()
    cleared = False

    cfg = load_live_config()
    stuck_retries = 0
    t_fire = 0.0
    state, active_slot, items, balls, board_im = wait_for_turn(client, None, 0.0)

    while turn_count < 40 and (time.time() - combat_start) < 360:
        cfg = load_live_config()
        while cfg.get("paused"):
            write_telemetry({"status": "PAUSED", "run_idx": run_idx, "turn_count": turn_count})
            time.sleep(1.0)
            cfg = load_live_config()

        if state == "CLEAR":
            cleared = True
            break
        if state == "TIMEOUT":
            log_msg("  [Wait] nobody has the turn for 30s, still waiting")
            state, active_slot, items, balls, board_im = wait_for_turn(client, None, 0.0)
            continue
        assert active_slot is not None

        pull_boost = 1.0
        if state == "STUCK":
            stuck_retries += 1
            SESSION["retries"] += 1
            if stuck_retries > MAX_CONSECUTIVE_RETRIES + 1:
                log_msg(f"  [Stuck] S{active_slot} keeps the turn after {stuck_retries - 1} re-fires, waiting instead")
                state, active_slot, items, balls, board_im = wait_for_turn(client, None, 0.0)
                stuck_retries = 0
                continue
            pull_boost = 1.0 + 0.2 * min(stuck_retries, 2)
            active_source = "retry"
            log_msg(f"  [Retry {stuck_retries}] S{active_slot} still has the turn {time.time() - t_fire:.0f}s after firing, re-firing")
        else:
            stuck_retries = 0
            active_source = "deck"

        cur_pos = _positions(balls)
        visible_slots = set(cur_pos)

        # Never aim from a made-up position: if the shooter has never been seen,
        # rescan a couple of times (the aim ring rotates and briefly uncovers the tag).
        if active_slot not in cur_pos and active_slot not in seen_slots:
            for _ in range(3):
                time.sleep(0.25)
                extra = _positions(extract_playfield_balls(client.get_ocr_items()))
                if active_slot in extra:
                    cur_pos[active_slot] = extra[active_slot]
                    break
            else:
                log_msg(f"  [Warn] S{active_slot} position unknown, aiming from default guess")

        for s_, p in cur_pos.items():
            slot_memory[s_] = p
        seen_slots |= set(cur_pos)

        ax, ay = cur_pos.get(active_slot, slot_memory[active_slot])

        # ---- Pick target ----
        priority_slot = int(cfg.get("priority_target_slot", 3))
        used_memory = False
        if priority_slot in (1, 2, 3, 4) and active_slot != priority_slot:
            target_slot = priority_slot
            if priority_slot in cur_pos:
                tx, ty = cur_pos[priority_slot]
            else:
                tx, ty = slot_memory[priority_slot]
                used_memory = True
        else:
            others = [(s_, p) for s_, p in cur_pos.items() if s_ != active_slot]
            if others:
                target_slot, (tx, ty) = min(
                    others,
                    key=lambda sp: math.hypot(sp[1][0] - ax, sp[1][1] - ay)
                    * (0.85 if sp[0] in (2, 4) else 1.15),
                )
            else:
                target_slot = 2 if active_slot != 2 else 4
                tx, ty = slot_memory[target_slot]
                used_memory = True

        dx, dy = tx - ax, ty - ay
        dist = math.hypot(dx, dy)
        if dist < 0.03:
            ux, uy = 0.7071, -0.7071
        else:
            ux, uy = clamp_launch_vector(dx / dist, dy / dist)

        # ---- Board image for the console: the same frame the turn was read from ----
        if cfg.get("board_capture", True) and board_im is not None:
            try:
                save_image_atomic(board_im, LATEST_BOARD_IMG)
            except Exception:
                pass

        # ---- Strike Shot ----
        if cfg.get("auto_strike_shot", True):
            is_boss = has_text_any(items, ["BOSS"])
            slot_x = [0.065, 0.250, 0.440, 0.630][active_slot - 1]
            has_ss = any(
                "OK" in it["text"] and 0.72 <= it["y"] <= 0.76 and abs(it["x"] - slot_x) < 0.10
                for it in items
            )
            if is_boss and has_ss:
                log_msg(f"  [SS] Slot {active_slot}")
                client.tap(slot_x, 0.747)
                time.sleep(0.25)

        # ---- Fire ----
        pull_len = float(cfg.get("pull_length", 0.18)) * pull_boost
        hold_ms = int(cfg.get("gauge_hold_ms", 30))
        slot_durs = cfg.get("slot_duration_ms", DEFAULT_CONFIG["slot_duration_ms"])
        dur_ms = int(slot_durs.get(str(active_slot), 150))

        # Slingshot: finger travels OPPOSITE to the launch vector.
        x1, y1, x2, y2 = launch_drag(ux, uy, pull_len, mode=str(cfg.get("pull_mode", "equal_px")))
        drag_px = int(math.hypot((x2 - x1) * SCREEN_W, (y2 - y1) * SCREEN_H))
        turn_count += 1
        deck = ""
        if board_im is not None:
            deck = " deck=" + "/".join(f"{v:.2f}" for v in deck_orange_fractions(board_im))
        log_msg(
            f"  [T{turn_count}] S{active_slot}({active_source}) -> S{target_slot}"
            f"{' mem' if used_memory else ''} vec=({ux:+.2f},{uy:+.2f}) {dur_ms}ms {drag_px}px{deck}"
        )
        write_telemetry({
            "status": "COMBAT",
            "run_idx": run_idx,
            "total_runs": total_runs,
            "turn_count": turn_count,
            "active_slot": active_slot,
            "active_source": active_source,
            "active_pos": [round(ax, 3), round(ay, 3)],
            "target_slot": target_slot,
            "target_pos": [round(tx, 3), round(ty, 3)],
            "launch_vector": [round(ux, 3), round(uy, 3)],
            "drag_coords": [round(x1, 3), round(y1, 3), round(x2, 3), round(y2, 3)],
            "gauge_duration_ms": dur_ms,
            "visible_balls": balls,
            "visible_slots": sorted(visible_slots),
            "used_memory_fallback": used_memory,
            "drag_px": drag_px,
            "run_elapsed_s": round(time.time() - t0, 1),
        })
        fired_slot = active_slot
        client.drag(x1, y1, x2, y2, hold_ms=hold_ms, duration_ms=dur_ms)
        t_fire = time.time()

        state, active_slot, items, balls, board_im = wait_for_turn(
            client, fired_slot, t_fire, min_wait_s=min(1.0, float(cfg.get("post_shot_wait_s", 1.0)))
        )

    if cleared:
        log_msg(f"  CLEARED in {turn_count} turns")

    # ---- Fast settlement ----
    run_settlement(client, run_idx, total_runs, turn_count, resyncs)

    elapsed = time.time() - t0
    SESSION["runs_done"] += 1
    SESSION["runs_cleared"] += 1 if cleared else 0
    SESSION["run_times"].append(round(elapsed, 1))
    SESSION["turns"].append(turn_count)
    log_msg(f"=== RUN {run_idx} {'CLEAR' if cleared else 'NOT CLEARED'} {elapsed:.1f}s ===")
    write_telemetry({"status": "DONE", "run_idx": run_idx, "total_runs": total_runs,
                     "turn_count": turn_count, "resyncs": resyncs, "last_run_s": round(elapsed, 1),
                     "last_cleared": cleared})
    return elapsed


def _on_sigterm(signum: int, frame: Any) -> None:
    # Turn SIGTERM (console stop button / pkill) into a normal exit so the
    # `with iPhoneClient()` block runs and the phone owner lock is released.
    raise SystemExit(143)


def main() -> None:
    signal.signal(signal.SIGTERM, _on_sigterm)
    try:                                                   # 裝置鎖：主手機同時只給一支腳本用（2026-11-23）
        from bond_devices import devlock
        devlock().hold_device("main16pm", "刷關")
    except Exception as e:
        if type(e).__name__ == "Busy":
            print(f"{e}，這次不啟動")
            return
    start_watchdog(float(load_live_config().get("watchdog_s", 300)))
    num_runs = int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].isdigit() else 5
    t_start = time.time()
    final_status, error = "FINISHED", None
    try:
        with iPhoneClient() as client:
            client.ensure_drivable()
            for idx in range(1, num_runs + 1):
                t = play_one_373_run(client, idx, num_runs)
                if t is None:
                    final_status, error = "ERROR", f"Run {idx}: could not reach battle"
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
        log_msg(f"=== BATCH {SESSION['runs_cleared']}/{SESSION['runs_done']} cleared "
                f"({num_runs} planned) in {total:.1f}s ===")
        write_telemetry({"status": final_status, "error": error, "total_runs": num_runs,
                         "run_idx": SESSION["runs_done"]})


if __name__ == "__main__":
    main()
