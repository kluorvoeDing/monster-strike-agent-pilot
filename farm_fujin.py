#!/usr/bin/env python3
"""
Monster Strike - 超究極關卡【風神與雷神】(新鄉隼人) 專屬自動化周回腳本
farm_fujin.py

依據 AGENTS.md 規範製作的 C 類高難關卡腳本：
1. 戰敗處理（選項 B）：遇到「再次挑戰？」對話框自動點「否」安全退出，不浪費體力與道具，進程安全返回選單。
2. 智慧幫手挑選：依「通關適合度」排名優先挑選第 1~5 名適正角色（全員需反減速）；若無 1~5 名則使用「幫手罐」重置清單。
3. 劍盾面板戰術導航：針對「吃劍傷害20倍」與「吃盾減傷屏障」特性，計算穿過道具面板直擊 Boss/弱點之彈道。
4. 絕對守則：零寶珠（不接關、不買體）、看門狗守護、出射後安全釋放手機。
"""

import json
import math
import os
from pathlib import Path
import re
import signal
import sys
import threading
import time
import traceback
from typing import Any, Dict, List, Optional, Tuple

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from ms_pilot.core.client import iPhoneClient
from ms_pilot.core.physics import (
    clamp_launch_vector,
    extract_playfield_balls,
    solve_2d_wall_bounce,
    vector_to_slingshot_drag,
)
from ms_pilot.core.vision import (
    active_deck_slot,
    check_chest_2100_active,
    deck_orange_fractions,
    estimate_hp_ratio,
    has_text_any,
    parse_current_luck,
    read_helper_rank,
    read_helper_rank_v2,
)
from farm_373 import (
    BLOCK_KEYS,
    CLEAR_KEYS,
    DANGER_WORDS,
    is_clear_animation,
    is_continue_or_purchase,
    is_ios_home,
    is_result_screen,
    is_stamina_dialog,
    handle_stamina_recovery,
    launch_drag,
    quest_button_xy,
    run_settlement,
    save_image_atomic,
    start_watchdog,
)

BASE_DIR = ROOT
STAGE_CONFIG_PATH = os.path.join(BASE_DIR, "stages", "fujin_raijin.json")
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")
TELEMETRY_PATH = os.path.join(BASE_DIR, "telemetry.json")
LOG_PATH = os.path.join(BASE_DIR, "farm.log")
LATEST_BOARD_IMG = os.path.join(BASE_DIR, ".debug_captures", "latest_board.png")
AVATARS_DIR = os.path.join(BASE_DIR, ".debug_captures", "avatars")

SCREEN_W, SCREEN_H = 552, 1200
LOG_MAX_BYTES = 512 * 1024
MAX_CONSECUTIVE_RETRIES = 2

# 預設風神與雷神設定
DEFAULT_FUJIN_CONFIG: Dict[str, Any] = {
    "quest_name": "風神與雷神 · 超究極",
    "quest_keywords": ["風神與雷神", "風神雷神"],
    "tab": "合作活動",
    "difficulty": "超究極",
    "priority_target_slot": 3,
    "gauge_hold_ms": 30,
    "pull_length": 0.18,
    "post_shot_wait_s": 2.2,
    "menu_tap_delay_s": 0.5,
    "settlement_tap_delay_s": 0.3,
    "slot_duration_ms": {"1": 440, "2": 440, "3": 440, "4": 440},
    "enable_extra_chest": True,
    "allow_stamina_cans": True,
    "auto_strike_shot": True,
    "pull_mode": "equal_px",
    "board_capture": True,
    "paused": False,
    "helper_top_n": 5,
    "allow_helper_refresh": True,
    "defeat_action": "retreat",  # 選項 B: 點擊「否」安全退出
}

RECENT_LOGS: List[str] = []
SESSION: Dict[str, Any] = {
    "started_at": time.time(),
    "runs_done": 0,
    "runs_cleared": 0,
    "runs_failed": 0,
    "helper_cans": 0,
    "run_times": [],
    "turns": [],
    "retries": 0,
    "resyncs": 0,
    "luck": None,
}


def log_msg(msg: str) -> None:
    try:
        import farm_373
        farm_373.WATCHDOG["t"] = time.time()
    except Exception:
        pass
    print(msg, flush=True)
    line = f"[{time.strftime('%H:%M:%S')}] {msg.strip()}"
    RECENT_LOGS.append(line)
    if len(RECENT_LOGS) > 45:
        del RECENT_LOGS[:-45]
    try:
        mode = "w" if os.path.isfile(LOG_PATH) and os.path.getsize(LOG_PATH) > LOG_MAX_BYTES else "a"
        with open(LOG_PATH, mode, encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d')} {line}\n")
    except OSError:
        pass


def load_live_config() -> Dict[str, Any]:
    """載入 stages/fujin_raijin.json 與 config.json 融合，保證即時調整生效"""
    merged = DEFAULT_FUJIN_CONFIG.copy()
    if os.path.isfile(STAGE_CONFIG_PATH):
        try:
            with open(STAGE_CONFIG_PATH, "r", encoding="utf-8") as f:
                stage_data = json.load(f)
                merged.update(stage_data)
        except Exception as e:
            print(f"  [Stage Config Warn] {e}")

    if os.path.isfile(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                live_data = json.load(f)
                for k in [
                    "gauge_hold_ms", "pull_length", "post_shot_wait_s",
                    "menu_tap_delay_s", "settlement_tap_delay_s",
                    "slot_duration_ms", "priority_target_slot",
                    "enable_extra_chest", "allow_stamina_cans", "auto_strike_shot",
                    "pull_mode", "board_capture", "paused", "helper_top_n",
                    "allow_helper_refresh", "defeat_action"
                ]:
                    if k in live_data:
                        merged[k] = live_data[k]
        except Exception as e:
            print(f"  [Live Config Warn] {e}")
    return merged


def write_telemetry(payload: Dict[str, Any]) -> None:
    try:
        payload["timestamp"] = time.time()
        payload["pid"] = os.getpid()
        payload["stage"] = "fujin_raijin"
        payload["stage_name"] = "風神與雷神 · 超究極"
        payload["session"] = SESSION
        payload["recent_logs"] = RECENT_LOGS[-30:]
        tmp_path = TELEMETRY_PATH + ".tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        os.replace(tmp_path, TELEMETRY_PATH)
    except Exception:
        pass


def _positions(balls: List[Dict[str, Any]]) -> Dict[int, Tuple[float, float]]:
    return {b["slot"]: (b["x"], b["y"]) for b in balls if b.get("slot") in (1, 2, 3, 4)}


def _tap_tip_ok(client: iPhoneClient, items: List[Dict[str, Any]]) -> bool:
    tip_ok = next((it for it in items if it["text"] == "OK" and 0.45 <= it["y"] <= 0.70), None)
    if tip_ok:
        client.tap(tip_ok["x"], tip_ok["y"])
        time.sleep(0.3)
        return True
    return False


def _helper_entries(items: List[Dict[str, Any]]) -> List[float]:
    """回傳所有可見幫手條目的中心 y 座標（避開底部導航列）"""
    return [
        it["y"] + 0.045 for it in items
        if ("階級" in it["text"] or "陰鍋" in it["text"] or "LV" in it["text"])
        and it["x"] < 0.45 and 0.35 <= it["y"] <= 0.85
    ]


def _refresh_helpers_with_can(client: iPhoneClient) -> bool:
    """使用幫手罐重置幫手清單（嚴禁使用任何寶石/購買）"""
    client.tap(0.612, 0.188)
    time.sleep(1.0)
    items = client.get_ocr_items()
    dialog_items = [it for it in items if 0.30 <= it["y"] <= 0.85]
    if not has_text_any(dialog_items, ["再次使用幫手"]):
        log_msg("  [Helper] 再次使用幫手 對話框未出現，略過")
        return False
    # 僅檢查對話框區域，避免誤觸底部分頁列的「商店」
    if has_text_any(dialog_items, ["寶石", "鑽石", "購買", "付款", "課金"]):
        log_msg("  [Helper] 出現購買/寶石字樣，嚴格禁止動作，關閉對話框")
        close = next((it for it in dialog_items if it["text"].strip() in ("關閉", "OK") and it["y"] > 0.6), None)
        if close:
            client.tap(close["x"], close["y"])
        return False
    can = next((it for it in dialog_items if it["text"].strip() == "幫手罐" and 0.60 <= it["y"] <= 0.80), None)
    if not can:
        log_msg("  [Helper] 找不到『幫手罐』按鈕，關閉對話框")
        close = next((it for it in dialog_items if it["text"].strip() in ("關閉", "OK") and 0.60 <= it["y"] <= 0.80), None)
        if close:
            client.tap(close["x"], close["y"])
            time.sleep(0.5)
        return False
    client.tap(can["x"], can["y"])
    time.sleep(1.5)
    SESSION["helper_cans"] = SESSION.get("helper_cans", 0) + 1
    log_msg(f"  [Helper] 已使用 1 罐幫手罐重置名單（累計 {SESSION['helper_cans']} 罐）")
    return True


def select_best_helper(client: iPhoneClient, items: List[Dict[str, Any]]) -> bool:
    """
    依據使用者需求：
    1. 先確保「大家的過關怪物」滑動至頂部，完整展示過關適正名單（避開最上方的非適正好友角色）。
    2. 掃描幫手頭像左側的「通關適合度」排名數字（1 號最適合）。
    3. 優先挑選 1~5 名；若畫面無 1~5 名，使用「幫手罐」重置清單並重掃一次；
    4. 嚴格禁止盲點非適正的好友角色。
    """
    cfg = load_live_config()
    top_n = int(cfg.get("helper_top_n", 5))
    allow_refresh = bool(cfg.get("allow_helper_refresh", True))

    for attempt in range(2):
        if attempt:
            time.sleep(0.5)
            items = client.get_ocr_items()

        # 確保「大家的過關怪物」滑動至可見區域頂部 (避開非適正的好友個人角色)
        if has_text_any(items, ["好友幫手角色", "自動編組隊伍"]) or any(
            "大家的過關怪物" in it["text"] and it["y"] > 0.38 for it in items
        ):
            client.drag(0.50, 0.75, 0.50, 0.35, hold_ms=40, duration_ms=250)
            time.sleep(0.8)
            items = client.get_ocr_items()

        im = client.get_screenshot_image()
        if im is None:
            break
        entries = _helper_entries(items)
        ranked = [(read_helper_rank_v2(im, cy - 0.045), cy) for cy in entries]
        log_msg(f"  [Helper] 適合度排名掃描 (attempt {attempt+1}): {[r for r, _ in ranked]}")
        top = [(r, cy) for r, cy in ranked if r is not None and r <= top_n]
        if top:
            # 優先挑選排名最前（數字最小）的適正幫手
            top.sort(key=lambda x: x[0])
            pick = top[0]
            log_msg(f"  [Helper] 挑選適合度第 {pick[0]} 名適正幫手 (y={pick[1]:.2f})")
            client.tap(0.50, pick[1])
            return True

        if attempt == 0 and allow_refresh:
            log_msg(f"  [Helper] 畫面上無前 {top_n} 名適正幫手，嘗試使用幫手罐重置...")
            if _refresh_helpers_with_can(client):
                continue
        break

    # 若重置後依然未辨識出 1~5 名，從「大家的過關怪物」中挑選第 1 位（絕不盲點 (0.50, 0.68) 的非適正好友角色）
    entries = _helper_entries(client.get_ocr_items())
    if entries:
        log_msg(f"  [Helper] 前 {top_n} 名適正未出，選取過關名單首位幫手 (y={entries[0]:.2f})")
        client.tap(0.50, entries[0])
        return True

    log_msg("  [Helper] 畫面上未找到任何適正幫手欄位")
    return False


def is_defeat_retry_dialog(items: List[Dict[str, Any]]) -> bool:
    """識別 0 接關專用關卡滅團時的「再次挑戰？」彈窗"""
    return (
        has_text_any(items, ["再次挑戰？", "挑戰同一關卡嗎", "會消耗上次使用的道具"])
        and any(it["text"].strip() == "是" for it in items)
        and any(it["text"].strip() == "否" for it in items)
    )


def handle_defeat_retreat(client: iPhoneClient, items: List[Dict[str, Any]]) -> bool:
    """處理戰敗退場（選項 B：點擊「否」，安全退回主選單，不無腦消耗道具與體力）"""
    log_msg("  [Defeat] 偵測到戰敗『再次挑戰？』彈窗，依選項 B 執行安全退場")
    no_btn = next((it for it in items if it["text"].strip() == "否" and 0.50 <= it["y"] <= 0.65), None)
    btn_x = no_btn["x"] if no_btn else 0.690
    btn_y = no_btn["y"] if no_btn else 0.580
    client.tap(btn_x, btn_y)
    time.sleep(1.2)

    # 推進 GAME OVER 畫面
    for _ in range(4):
        next_items = client.get_ocr_items()
        if any("GAME OVER" in it["text"] for it in next_items):
            log_msg("  [Defeat] 偵測到 GAME OVER 畫面，點擊中央推進")
            client.tap(0.500, 0.650)
            time.sleep(1.0)
            break
        if any(it["text"].strip() == "主選單" and it["y"] > 0.90 for it in next_items):
            break
        time.sleep(0.5)

    run_settlement(client)
    SESSION["runs_failed"] = SESSION.get("runs_failed", 0) + 1
    return True


def navigate_to_fujin_battle(
    client: iPhoneClient,
    max_steps: int = 40,
) -> Optional[str]:
    """導航至「風神與雷神 · 超究極」出擊畫面"""
    chest_checked = False
    scroll_attempts = 0
    last_sig: Tuple[str, ...] = ()
    repeat = 0
    forward_at = 0.0

    def tap(x: float, y: float, why: str) -> bool:
        log_msg(f"  [Nav] {why} -> tap ({x:.3f}, {y:.3f})")
        client.tap(x, y)
        return True

    for step in range(max_steps):
        cfg = load_live_config()
        while cfg.get("paused"):
            write_telemetry({"status": "PAUSED"})
            time.sleep(1.0)
            cfg = load_live_config()

        m_delay = float(cfg.get("menu_tap_delay_s", 0.5))
        quest_keywords = cfg.get("quest_keywords", DEFAULT_FUJIN_CONFIG["quest_keywords"])
        allow_stamina_cans = cfg.get("allow_stamina_cans", True)
        enable_extra_chest = cfg.get("enable_extra_chest", True)
        target_tab = cfg.get("tab", "合作活動")
        difficulty = cfg.get("difficulty", "超究極")

        items = client.get_ocr_items()
        write_telemetry({"status": "NAV", "nav_step": step + 1})

        # 戰敗對話框處理
        if is_defeat_retry_dialog(items):
            handle_defeat_retreat(client, items)
            return None

        # 戰鬥中偵測
        it_battle = next((it for it in items if it["text"].startswith("BATTLE") and it["y"] > 0.80), None)
        if it_battle:
            log_msg(f"  [Battle Active] 戰鬥中 step={step}")
            return "RESUMED" if step == 0 else "FRESH"

        # 關卡詳情彈窗關閉
        if has_text_any(items, ["關卡詳情", "關卡情報"]):
            ok = next((it for it in items if it["text"].strip() == "OK" and it["y"] > 0.75), None)
            tap(ok["x"] if ok else 0.5, ok["y"] if ok else 0.837, "關閉關卡情報彈窗")
            time.sleep(m_delay)
            continue

        # 體力不足對話框處理（嚴禁寶珠！）
        if is_stamina_dialog(items):
            if handle_stamina_recovery(client, items, allow_stamina_cans):
                continue
            log_msg("  [Stamina] 體力不足且無可用體力罐，安全終止出擊")
            return None

        # 公告彈窗處理
        popup_ok = next((it for it in items if it["text"].strip() == "OK" and 0.50 <= it["y"] <= 0.80), None)
        if popup_ok and not any(it["text"].strip() == "出擊" for it in items):
            tap(popup_ok["x"], popup_ok["y"], "關閉公告彈窗")
            time.sleep(m_delay)
            continue

        # 快速再挑戰
        it_retry = next(
            (it for it in items if any(k in it["text"] for k in ["再挑戰", "相同隊伍", "再次出擊"])),
            None,
        )
        if it_retry:
            tap(it_retry["x"], it_retry["y"], "快速再挑戰")
            time.sleep(m_delay + 0.3)
            continue

        # 出擊畫面
        it_deploy = next((it for it in items if it["text"].strip() == "出擊" and 0.58 <= it["y"] <= 0.82), None)
        if it_deploy:
            if enable_extra_chest and not chest_checked:
                if not check_chest_2100_active(client):
                    log_msg("  [Assist Item] 寶箱+2 未開啟，點擊開啟")
                    client.tap(0.136, 0.677)  # nav-tap-ok: 開啟寶箱+2
                    time.sleep(m_delay)
                    on = check_chest_2100_active(client)
                    log_msg(f"  [Assist Item] 寶箱+2 狀態: {'ON' if on else 'OFF'}")
                else:
                    log_msg("  [Assist Item] 寶箱+2 已開啟")
                chest_checked = True
            tap(it_deploy["x"], it_deploy["y"], "點擊出擊")
            forward_at = time.time()
            time.sleep(m_delay + 1.0)
            continue

        # 選擇幫手畫面（適合度 1~5 號優先）
        if has_text_any(items, ["選擇幫手", "好友幫手角色", "大家的過關怪物"]):
            log_msg("  [Nav] 進入幫手選擇頁面")
            select_best_helper(client, items)
            forward_at = time.time()
            time.sleep(m_delay + 0.4)
            continue

        # 單人出擊
        it_single = next((it for it in items if "單人" in it["text"] and 0.55 <= it["y"] <= 0.68), None)
        if it_single:
            tap(it_single["x"], it_single["y"], "單人模式")
            forward_at = time.time()
            time.sleep(m_delay + 0.3)
            continue

        # 冒險列表頁面
        is_quest_list = has_text_any(items, ["出現中的冒險", "時間表", "喚回冒險"])
        if is_quest_list:
            it_banner = next(
                (it for it in items if any(k in it["text"] for k in quest_keywords) and 0.25 <= it["y"] <= 0.85),
                None,
            )

            # 合作活動分頁切換
            if target_tab and not it_banner:
                it_tab = next((it for it in items if target_tab in it["text"] and 0.20 <= it["y"] <= 0.26), None)
                if it_tab:
                    tap(it_tab["x"], it_tab["y"], f"切換至分頁 '{target_tab}'")
                    time.sleep(m_delay + 0.4)
                    continue

            if it_banner:
                it_diff = next(
                    (it for it in items if it["text"].strip() == difficulty and 0.02 <= (it["y"] - it_banner["y"]) <= 0.18),
                    None,
                )
                if it_diff:
                    tap(0.350, it_diff["y"], f"點擊 '{difficulty}'")
                    forward_at = time.time()
                    time.sleep(m_delay)
                    continue
                else:
                    tap(0.350, it_banner["y"], f"展開橫幅 '{it_banner['text']}'")
                    time.sleep(m_delay)
                    continue
            else:
                if scroll_attempts < 4:
                    scroll_attempts += 1
                    client.drag(0.50, 0.72, 0.50, 0.32, hold_ms=40, duration_ms=260)  # nav-tap-ok: 下滑尋找橫幅
                    time.sleep(m_delay + 0.3)
                    continue
                scroll_attempts = 0
                client.drag(0.50, 0.32, 0.50, 0.75, hold_ms=40, duration_ms=260)  # nav-tap-ok: 上滑重置
                time.sleep(m_delay + 0.3)
                continue

        # 分類入口
        is_category = has_text_any(items, ["更換操作", "訓練冒險"]) or (
            has_text_any(items, ["活動冒險"]) and not is_quest_list
        )
        if is_category:
            tap(0.161, 0.498, "活動冒險圖示")
            time.sleep(m_delay + 0.3)
            continue

        # 主首頁大廳（必須有怪彈探險團或 SHORT CUT 才是真正的冒險首頁）
        if has_text_any(items, ["SHORT CUT", "怪彈探險團", "侄彈探險團", "好運怪物"]):
            qx, qy = quest_button_xy(items)
            tap(qx, qy, "首頁 -> 點冒險鈕")
            time.sleep(m_delay + 0.3)
            continue

        # 其它大廳頁面（例如過關結算後自動進入的合作活動「任務」頁面）：
        # 底部有分頁列，但不是首頁。必須先點「主選單」分頁鈕 (0.085, 0.943) 回到真正的大廳首頁！
        tabs = [it for it in items if it["y"] > 0.90 and it["text"].strip() in ("怪物", "商店", "轉蛋", "好友", "彈珠好手", "主選單")]
        if sum(1 for it in tabs if it["text"].strip() in ("怪物", "商店", "轉蛋", "好友", "彈珠好手")) >= 2:
            home_tab = next((it for it in tabs if it["text"].strip() == "主選單"), None)
            if home_tab and time.time() - forward_at > 8.0:
                tap(home_tab["x"], home_tab["y"], "大廳(分頁列) -> 回主選單首頁")
                time.sleep(m_delay + 0.6)
                continue

        tip_ok = next((it for it in items if it["text"] == "OK" and 0.45 <= it["y"] <= 0.70), None)
        if tip_ok:
            tap(tip_ok["x"], tip_ok["y"], "確認 OK")
            time.sleep(0.4)
            continue

        time.sleep(0.3)

    return None


def wait_for_fujin_turn(
    client: iPhoneClient,
    fired_slot: Optional[int],
    t_fire: float,
    min_wait_s: float = 0.0,
    max_wait_s: float = 30.0,
    stuck_after_s: float = 12.0,
) -> Tuple[str, Optional[int], List[Dict[str, Any]], List[Dict[str, Any]], Any]:
    """等待輪到下一動，嚴格以底部卡片凸起為準，並即時攔截滅團對話框"""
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
            hold = 0.0 if (expected is None or s == expected) else 1.2
            if time.time() - prev_since >= hold:
                items = client.get_ocr_items()
                if is_defeat_retry_dialog(items):
                    return "DEFEAT", None, items, [], im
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
            if is_defeat_retry_dialog(items):
                return "DEFEAT", None, items, [], im
            return "STUCK", s, items, extract_playfield_balls(items), im

        if s is None and time.time() - last_ocr > 2.0:
            last_ocr = time.time()
            items = client.get_ocr_items()
            if is_defeat_retry_dialog(items):
                return "DEFEAT", None, items, [], im
            if has_text_any(items, CLEAR_KEYS):
                return "CLEAR", None, items, [], im
            _tap_tip_ok(client, items)

        time.sleep(0.05)
    return "TIMEOUT", None, items, [], None


def compute_fujin_tactical_aim(
    active_slot: int,
    ax: float,
    ay: float,
    cur_pos: Dict[int, Tuple[float, float]],
    slot_memory: Dict[int, Tuple[float, float]],
    is_boss: bool,
    hp_ratio: float,
) -> Tuple[float, float, str]:
    """
    風神與雷神（新鄉隼人 · 超究極）高難度戰術解算器（防滅團重構版）：
    核心機制與攻略精要：
    1. 道具生成面板：劍（直毆傷害 20 倍）、盾（超大幅減傷防護）。
    2. 無心跳關卡（無法靠愛心補血），且小怪（殭屍）每回合會復活小怪。
    3. 友情技傷害極低（被大幅壓制），必須以「吃劍 20 倍直毆」為主力輸出！
    4. 致命滅團主因防呆：
       - 嚴禁大角度垂直向下擊球 (uy > 0.40)：向下打底牆只會無功而返，吃不到道具且無法清怪。
       - 嚴禁純瞄隊友清場：必須優先切過面板獲得 20 倍攻擊/防禦 buff。
       - 球在上半部時，採 30°~45° 大斜角橫切/反彈側牆折射面板，維持全場動能與面板重置。
       - 防禦吃盾門檻提高至 55%（敵方高傷大招約 50% HP，等 40% 已猝死）。
    """
    panel_left = (0.28, 0.48)
    panel_right = (0.72, 0.48)
    boss_pos = (0.50, 0.28)

    target_slot = 3 if 3 in cur_pos and active_slot != 3 else (2 if active_slot != 2 else 4)

    # 1. 防禦與急救模式：HP < 55% 優先確保盾牌減傷
    if hp_ratio < 0.55:
        d_l = math.hypot(panel_left[0] - ax, panel_left[1] - ay)
        d_r = math.hypot(panel_right[0] - ax, panel_right[1] - ay)
        chosen = panel_left if d_l < d_r else panel_right

        if ay >= 0.45:
            # 球在面板下方：向上穿過面板，以 25°~45° 斜角切向側牆或對角
            dx, dy = chosen[0] - ax, chosen[1] - ay
            dist = math.hypot(dx, dy)
            ux, uy = (dx / dist, dy / dist) if dist > 0.03 else (0.7071, -0.7071)
            if uy > -0.30:
                uy = -0.7071
                ux = 0.7071 if dx >= 0 else -0.7071
            if abs(ux) < 0.25:
                ux = 0.38 if ax < 0.50 else -0.38
                uy = -math.sqrt(max(0.1, 1.0 - ux * ux))
            c_ux, c_uy = clamp_launch_vector(ux, uy)
            return c_ux, c_uy, "低血量掠過面板吃盾減傷防護(下向上)"
        else:
            # 球在面板上方：嚴禁垂直向下擊球！採 35°~45° 斜角射向側壁折射吃盾
            side_ux = -0.82 if ax < 0.50 else 0.82
            side_uy = 0.57
            c_ux, c_uy = clamp_launch_vector(side_ux, side_uy)
            return c_ux, c_uy, "低血量斜切側牆折射吃盾減傷(上向下折射)"

    # 2. Boss 戰（is_boss == True）
    if is_boss:
        if ay >= 0.45:
            # 球在下半部：穿透道具生成面板（劍 20x / 盾）直貫 Boss 核心與弱點
            chosen = panel_left if ax < 0.50 else panel_right
            dx, dy = chosen[0] - ax, chosen[1] - ay
            dist = math.hypot(dx, dy)
            ux, uy = (dx / dist, dy / dist) if dist > 0.03 else (0.7071, -0.7071)
            if uy > -0.35:
                uy = -0.7071
                ux = 0.7071 if ax < 0.50 else -0.7071
            if abs(ux) < 0.25:
                ux = 0.38 if ax < 0.50 else -0.38
                uy = -math.sqrt(max(0.1, 1.0 - ux * ux))
            c_ux, c_uy = clamp_launch_vector(ux, uy)
            return c_ux, c_uy, "穿透道具生成面板(劍20x)直貫Boss"
        else:
            # 球在上半部：若已貼近 Boss (距離 < 0.22)，直接進行近身弱點往復直毆
            d_boss = math.hypot(boss_pos[0] - ax, boss_pos[1] - ay)
            if d_boss < 0.22:
                ux = 0.95 if ax < 0.50 else -0.95
                uy = -0.312
                c_ux, c_uy = clamp_launch_vector(ux, uy)
                return c_ux, c_uy, "上半部近身 Boss 弱點往復直毆"
            else:
                # 離 Boss 稍遠：斜切面板折射直擊 Boss
                side_ux = -0.82 if ax < 0.50 else 0.82
                side_uy = 0.57
                c_ux, c_uy = clamp_launch_vector(side_ux, side_uy)
                return c_ux, c_uy, "Boss戰上半部斜折面板吃劍直毆"

    # 3. 小怪關卡（is_boss == False）—— 嚴禁純友情瞄準，改為吃劍 20 倍直毆掃蕩小怪
    if ay >= 0.45:
        # 球在下半部：穿過面板以 25°~45° 向上斜貫小怪/殭屍群
        chosen = panel_left if ax < 0.50 else panel_right
        dx, dy = chosen[0] - ax, chosen[1] - ay
        dist = math.hypot(dx, dy)
        ux, uy = (dx / dist, dy / dist) if dist > 0.03 else (0.7071, -0.7071)
        if uy > -0.35:
            uy = -0.7071
            ux = 0.7071 if ax < 0.50 else -0.7071
        if abs(ux) < 0.25:
            ux = 0.38 if ax < 0.50 else -0.38
            uy = -math.sqrt(max(0.1, 1.0 - ux * ux))
        c_ux, c_uy = clamp_launch_vector(ux, uy)
        return c_ux, c_uy, f"踩道具面板(劍20x)斜向直毆小怪(S{target_slot}共振)"
    else:
        # 球在上半部：嚴禁垂直向下擊球或純打隊友！
        # 採 35°~45° 側壁菱形反彈（斜下撞壁 -> 穿面板吃劍/盾 -> 撞底角反彈回上半部）
        side_ux = -0.82 if ax < 0.50 else 0.82
        side_uy = 0.57
        c_ux, c_uy = clamp_launch_vector(side_ux, side_uy)
        return c_ux, c_uy, "上半部菱形折射踩面板20倍掃蕩小怪"


def play_one_fujin_run(client: iPhoneClient, run_idx: int, total_runs: int) -> Optional[float]:
    """執行單場「風神與雷神 · 超究極」戰鬥流程"""
    log_msg(f"=== [FUJIN 超究極] RUN {run_idx}/{total_runs} ===")
    t0 = time.time()

    nav_mode = navigate_to_fujin_battle(client)
    if not nav_mode:
        log_msg(f"  [Run {run_idx} Aborted] 無法導航至戰鬥畫面")
        return None

    turn_count = 0
    combat_start = time.time()
    slot_memory: Dict[int, Tuple[float, float]] = {
        1: (0.20, 0.52), 2: (0.38, 0.52), 3: (0.58, 0.52), 4: (0.78, 0.52),
    }
    fired_slot: Optional[int] = None
    seen_slots: set = set()
    cleared = False
    stuck_retries = 0
    t_fire = 0.0

    state, active_slot, items, balls, board_im = wait_for_fujin_turn(client, None, 0.0)

    while turn_count < 40 and (time.time() - combat_start) < 420:
        cfg = load_live_config()
        while cfg.get("paused"):
            write_telemetry({"status": "PAUSED", "run_idx": run_idx, "turn_count": turn_count})
            time.sleep(1.0)
            cfg = load_live_config()

        if state == "CLEAR":
            cleared = True
            break
        if state == "DEFEAT":
            log_msg("  [Combat] 戰鬥中滅團，即刻退場處理")
            handle_defeat_retreat(client, items)
            break
        if state == "TIMEOUT":
            log_msg("  [Wait] 無人持球超過 30s，重新掃描盤面")
            state, active_slot, items, balls, board_im = wait_for_fujin_turn(client, None, 0.0)
            continue
        assert active_slot is not None

        pull_boost = 1.0
        if state == "STUCK":
            stuck_retries += 1
            SESSION["retries"] += 1
            if stuck_retries > MAX_CONSECUTIVE_RETRIES + 1:
                log_msg(f"  [Stuck] S{active_slot} 逾時未換動，等待盤面結算")
                state, active_slot, items, balls, board_im = wait_for_fujin_turn(client, None, 0.0)
                stuck_retries = 0
                continue
            pull_boost = 1.0 + 0.2 * min(stuck_retries, 2)
            active_source = "retry"
        else:
            stuck_retries = 0
            active_source = "deck"

        cur_pos = _positions(balls)
        visible_slots = set(cur_pos)

        if active_slot not in cur_pos and active_slot not in seen_slots:
            for _ in range(3):
                time.sleep(0.25)
                extra = _positions(extract_playfield_balls(client.get_ocr_items()))
                if active_slot in extra:
                    cur_pos[active_slot] = extra[active_slot]
                    break

        for s_, p in cur_pos.items():
            slot_memory[s_] = p
        seen_slots |= set(cur_pos)

        ax, ay = cur_pos.get(active_slot, slot_memory[active_slot])
        is_boss = has_text_any(items, ["BOSS", "超速", "LAST"])
        hp_ratio = estimate_hp_ratio(client)

        if cfg.get("board_capture", True) and board_im is not None:
            try:
                save_image_atomic(board_im, LATEST_BOARD_IMG)
            except Exception:
                pass

        # Strike Shot 自動施放
        if cfg.get("auto_strike_shot", True):
            slot_x = [0.065, 0.250, 0.440, 0.630][active_slot - 1]
            has_ss = any(
                "OK" in it["text"] and 0.72 <= it["y"] <= 0.76 and abs(it["x"] - slot_x) < 0.10
                for it in items
            )
            if (is_boss or hp_ratio < 0.50) and has_ss:
                log_msg(f"  >>> [TACTICAL SS] S{active_slot} 啟動大招 Strike Shot! (HP: {hp_ratio*100:.0f}%) <<<")
                client.tap(slot_x, 0.747)
                time.sleep(0.3)

        # 戰術彈道演算（吃劍20x／吃盾防護）
        ux, uy, desc = compute_fujin_tactical_aim(
            active_slot, ax, ay, cur_pos, slot_memory, is_boss, hp_ratio
        )

        pull_len = float(cfg.get("pull_length", 0.18)) * pull_boost
        hold_ms = int(cfg.get("gauge_hold_ms", 30))
        slot_durs = cfg.get("slot_duration_ms", DEFAULT_FUJIN_CONFIG["slot_duration_ms"])
        dur_ms = int(slot_durs.get(str(active_slot), 440))

        x1, y1, x2, y2 = launch_drag(ux, uy, pull_len, mode=str(cfg.get("pull_mode", "equal_px")))
        drag_px = int(math.hypot((x2 - x1) * SCREEN_W, (y2 - y1) * SCREEN_H))
        turn_count += 1

        deck_status = ""
        if board_im is not None:
            deck_status = " deck=" + "/".join(f"{v:.2f}" for v in deck_orange_fractions(board_im))

        log_msg(
            f"  [T{turn_count}] S{active_slot}({active_source}) -> {desc} "
            f"vec=({ux:+.2f},{uy:+.2f}) {dur_ms}ms {drag_px}px HP={hp_ratio*100:.0f}%{deck_status}"
        )

        write_telemetry({
            "status": "COMBAT",
            "run_idx": run_idx,
            "total_runs": total_runs,
            "turn_count": turn_count,
            "active_slot": active_slot,
            "hp_ratio": round(hp_ratio, 2),
            "tactics": desc,
            "drag_px": drag_px,
        })

        fired_slot = active_slot
        client.drag(x1, y1, x2, y2, hold_ms=hold_ms, duration_ms=dur_ms)
        t_fire = time.time()

        state, active_slot, items, balls, board_im = wait_for_fujin_turn(
            client, fired_slot, t_fire, min_wait_s=min(1.0, float(cfg.get("post_shot_wait_s", 1.2)))
        )

    if cleared:
        log_msg(f"  ★ 風神與雷神 超究極 通關 CLEAR! 耗時 {turn_count} 回合")
        run_settlement(client, run_idx, total_runs, turn_count)
        SESSION["runs_cleared"] += 1
    else:
        log_msg(f"  [Run {run_idx}] 未通關，結束本場")

    elapsed = time.time() - t0
    SESSION["runs_done"] += 1
    SESSION["run_times"].append(round(elapsed, 1))
    SESSION["turns"].append(turn_count)
    log_msg(f"=== FUJIN RUN {run_idx} {'CLEAR' if cleared else 'NOT CLEARED'} 耗時 {elapsed:.1f}s ===")
    return elapsed


def _on_sigterm(signum: int, frame: Any) -> None:
    raise SystemExit(143)


def main() -> None:
    from ms.core import cli
    cli.check_runs(sys.argv[1:])           # 不認得的參數（含 --help）不啟動，第一件事就檢查
    signal.signal(signal.SIGTERM, _on_sigterm)
    num_runs = int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].isdigit() else 1
    t_start = time.time()
    final_status, error = "FINISHED", None

    start_watchdog(300.0)
    log_msg(f"=== 啟動【風神與雷神 · 超究極】專屬戰術腳本 (規劃 {num_runs} 場) ===")
    try:
        with iPhoneClient() as client:
            client.ensure_drivable()
            for idx in range(1, num_runs + 1):
                t = play_one_fujin_run(client, idx, num_runs)
                if t is None:
                    final_status, error = "ERROR", f"Run {idx}: 無法進入超究極戰鬥"
                    break
                time.sleep(0.5)
    except (SystemExit, KeyboardInterrupt):
        final_status = "STOPPED"
        log_msg("=== 使用者手動中斷，iPhone 控制權已安全釋放 ===")
    except Exception as e:
        final_status, error = "ERROR", f"{type(e).__name__}: {e}"
        log_msg(f"  [Crash] {error}")
        for line in traceback.format_exc().strip().splitlines()[-6:]:
            log_msg(f"    {line}")
    finally:
        total = time.time() - t_start
        log_msg(f"=== 批次結算: 通關 {SESSION['runs_cleared']}/{SESSION['runs_done']} 場 "
                f"(失敗 {SESSION['runs_failed']} 場) 總耗時 {total:.1f}s ===")
        write_telemetry({
            "status": final_status,
            "error": error,
            "total_runs": num_runs,
            "run_idx": SESSION["runs_done"],
        })


if __name__ == "__main__":
    main()
