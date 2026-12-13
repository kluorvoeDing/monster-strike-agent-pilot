#!/usr/bin/env python3
"""
Monster Strike - 追憶書庫超絕關卡【熱愛大海的第Ⅹ人造臣機】(澤恩 / ツェーン)
farm_zen.py

依據 AGENTS.md 規範製作的高難度專屬周回腳本：
1. 戰敗處理（選項 B）：遇到「再次挑戰？」對話框自動點「否」安全退出，不浪費體力與道具，進程安全返回選單。
2. 智慧幫手挑選：依「通關適合度」排名優先挑選第 1~5 名適正角色（艾爾、岡格尼爾α、阿娜絲塔西亞）；
   若無 1~5 名則安全使用「幫手罐」重置清單。
3. 弱點效果 UP 面板與加速壁戰術導航：
   - 全員貫通：先穿透ぷよリン（軟趴趴）觸發骷髏在側壁展開加速壁，解除面板覆蓋。
   - 狹角縱向往返：以 18°~28° 狹角連續踩踏 2~4 塊弱點效果 UP 面板，利用加速壁極速貫穿澤恩【內部弱點】直毆秒殺。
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
import farm_373

# 設定與路徑
CONFIG_PATH = os.path.join(ROOT, "config.json")
CONTROL_FILE = os.path.join(ROOT, "control.json")
TELEMETRY_FILE = os.path.join(ROOT, "telemetry.json")
FARM_LOG = os.path.join(ROOT, "farm.log")
LATEST_BOARD_IMG = os.path.join(ROOT, "assets", "latest_board.png")
SCREEN_W, SCREEN_H = 552, 1200

DEFAULT_ZEN_CONFIG = {
    "quest_name": "熱愛大海的第Ⅹ人造臣機",
    "quest_keywords": ["熱愛大海", "熱愛", "人造臣機", "澤恩", "ツェーン"],
    "difficulty": "超絕",
    "tab": "追憶書庫",
    "element": "火",
    "enable_extra_chest": True,
    "allow_stamina_cans": True,
    "allow_helper_cans": False,  # 嚴禁隨意消耗珍貴的幫手罐
    "auto_strike_shot": True,
    "handle_ex": True,
    "ex_quest_keywords": ["米莉雅德", "承襲十億思想", "十億思想", "人造臣機之母"],
    "ex_deck_slot": 1,
    "main_deck_slot": 1,
    "pull_length": 0.18,
    "pull_duration_ms": 440,
    "menu_tap_delay_s": 0.5,
    "top_n_helpers": 5,
    "board_capture": True,
    "paused": False,
}

SESSION: Dict[str, Any] = {
    "runs_done": 0,
    "runs_cleared": 0,
    "runs_failed": 0,
    "helper_cans": 0,
    "retries": 0,
    "ex_pending": False,
    "ex_cleared": 0,
    "ex_failed": 0,
}

MAX_CONSECUTIVE_RETRIES = 3


def log_msg(msg: str) -> None:
    """寫入日誌並輸出到終端，並即時重置看門狗計時器"""
    ts = time.strftime("%Y-%m-%d [%H:%M:%S]")
    line = f"{ts} {msg}\n"
    print(line, end="", flush=True)
    try:
        with open(FARM_LOG, "a", encoding="utf-8") as f:
            f.write(line)
    except Exception:
        pass
    try:
        farm_373.WATCHDOG["t"] = time.time()
    except Exception:
        pass


def load_live_config() -> Dict[str, Any]:
    cfg = dict(DEFAULT_ZEN_CONFIG)
    if os.path.isfile(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                cfg.update(json.load(f))
        except Exception:
            pass
    if os.path.isfile(CONTROL_FILE):
        try:
            with open(CONTROL_FILE, "r", encoding="utf-8") as f:
                ctrl = json.load(f)
                if ctrl.get("pause"):
                    cfg["paused"] = True
                if ctrl.get("resume"):
                    cfg["paused"] = False
        except Exception:
            pass
    return cfg


def write_telemetry(payload: Dict[str, Any]) -> None:
    data = {
        "ts": time.time(),
        "time": time.strftime("%Y-%m-%d %H:%M:%S"),
        "session": SESSION,
    }
    data.update(payload)
    try:
        tmp = TELEMETRY_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, TELEMETRY_FILE)
    except Exception:
        pass


def _positions(balls: List[Dict[str, Any]]) -> Dict[int, Tuple[float, float]]:
    return {b["slot"]: (b["x"], b["y"]) for b in balls if b.get("slot")}


def _tap_tip_ok(client: iPhoneClient, items: List[Dict[str, Any]]) -> bool:
    for it in items:
        if it["text"].strip() in ("OK", "好", "確認") and 0.40 <= it["y"] <= 0.65:
            log_msg(f"  [Tip Dialog] 關閉提示視窗 -> tap ({it['x']:.3f}, {it['y']:.3f})")
            client.tap(it["x"], it["y"])
            return True
    return False


def _helper_entries(items: List[Dict[str, Any]]) -> List[float]:
    ys = []
    for it in items:
        if 0.35 <= it["y"] <= 0.85 and re.search(r"階級[:：]?\s*\d+", it["text"]):
            ys.append(it["y"] + 0.045)
    return sorted(ys)


def _refresh_helpers_with_can(client: iPhoneClient) -> bool:
    """使用幫手罐重置幫手名單（嚴格零寶珠守則）"""
    log_msg("  [Helper Can] 嘗試使用幫手罐重置幫手列表...")
    btn_x, btn_y = 0.612, 0.188
    client.tap(btn_x, btn_y)
    time.sleep(1.0)

    dialog_items = client.get_ocr_items()
    # 零寶珠絕對防護：若出現購買、商店、寶石字樣，嚴禁點擊
    danger_items = [it for it in dialog_items if 0.30 <= it["y"] <= 0.85]
    if has_text_any(danger_items, ["購買", "商店", "寶石", "寶珠"]):
        log_msg("  [Zero-Orb Guard] 幫手罐對話框出現付費/購買選項，拒絕執行！")
        close_btn = next((it for it in dialog_items if it["text"].strip() in ("關閉", "取消", "否")), None)
        cx, cy = (close_btn["x"], close_btn["y"]) if close_btn else (0.50, 0.80)
        client.tap(cx, cy)
        return False

    can_btn = next((it for it in dialog_items if "幫手罐" in it["text"]), None)
    if not can_btn:
        log_msg("  [Helper Can] 未找到幫手罐按鈕，關閉對話框")
        close_btn = next((it for it in dialog_items if it["text"].strip() in ("關閉", "取消", "否")), None)
        cx, cy = (close_btn["x"], close_btn["y"]) if close_btn else (0.50, 0.80)
        client.tap(cx, cy)
        return False

    log_msg("  [Helper Can] 點擊使用幫手罐")
    client.tap(can_btn["x"], can_btn["y"])
    time.sleep(1.0)
    SESSION["helper_cans"] = SESSION.get("helper_cans", 0) + 1
    return True


def select_best_helper(client: iPhoneClient, items: List[Dict[str, Any]]) -> bool:
    """
    智慧幫手挑選：依「通關適合度」排名優先挑選第 1~5 名適正角色（艾爾、岡格尼爾α、阿娜絲塔西亞）。
    若列表首屏為合作推薦/好友，先向下微滾動將「大家的過關怪物」滾至頂部。
    若無第 1~5 名則使用幫手罐重置。
    """
    cfg = load_live_config()
    top_n = int(cfg.get("top_n_helpers", 5))

    # 自動向下滾動，將過關榜首推至頂部
    if has_text_any(items, ["大家的過關怪物", "特別推薦", "好友"]):
        log_msg("  [Helper] 向下滾動對齊『大家的過關怪物』榜首名單...")
        client.drag(0.50, 0.75, 0.50, 0.35, hold_ms=100, duration_ms=300)
        time.sleep(1.2)
        items = client.get_ocr_items()

    for attempt in range(2):
        im = client.get_screenshot_image()
        entries = _helper_entries(items)
        if not entries:
            time.sleep(0.5)
            items = client.get_ocr_items()
            entries = _helper_entries(items)

        candidates: List[Tuple[int, float]] = []
        for cy in entries:
            rank = read_helper_rank_v2(im, cy - 0.045)
            if rank is not None:
                candidates.append((rank, cy))

        log_msg(f"  [Helper] 適合度排名掃描 (attempt {attempt+1}): {[c[0] for c in candidates]}")
        eligible = [c for c in candidates if c[0] <= top_n]
        if eligible:
            eligible.sort(key=lambda c: c[0])
            best_rank, best_y = eligible[0]
            log_msg(f"  [Helper] 挑選適合度第 {best_rank} 名適正幫手 (y={best_y:.2f})")
            client.tap(0.50, best_y)
            return True

        if attempt == 0 and cfg.get("allow_helper_cans", False):
            if _refresh_helpers_with_can(client):
                time.sleep(1.2)
                items = client.get_ocr_items()
                continue

    if entries:
        log_msg(f"  [Helper] 前 {top_n} 名適正未出，選取過關名單首位幫手 (y={entries[0]:.2f})")
        client.tap(0.50, entries[0])
        return True

    log_msg("  [Helper] 畫面上未找到任何適正幫手欄位")
    return False


def is_box_full(items: List[Dict[str, Any]]) -> bool:
    """怪物箱已滿 / 超載彈窗偵測"""
    return has_text_any(items, ["怪物箱已滿", "超載"]) or (
        has_text_any(items, ["擴充", "合成", "出售"]) and any("怪物" in it["text"] for it in items)
    )


def is_defeat_retry_dialog(items: List[Dict[str, Any]]) -> bool:
    """識別 0 接關專用關卡滅團時的「再次挑戰？」彈窗"""
    return (
        has_text_any(items, ["再次挑戰？", "挑戰同一關卡嗎", "會消耗上次使用的道具"])
        and any(it["text"].strip() == "是" for it in items)
        and any(it["text"].strip() == "否" for it in items)
    )


def handle_defeat_retreat(client: iPhoneClient, items: List[Dict[str, Any]]) -> bool:
    """處理戰敗退場（選項 B：點擊「否」，安全退回主選單，不浪費體力與道具）"""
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


def is_ex_popup(items: List[Dict[str, Any]]) -> bool:
    """辨識 EX 降臨公告彈窗（例如『米莉雅德降臨！！ 快從活動冒險挑戰吧！！』）"""
    return any(
        ("降臨" in it["text"] or "EXTRA" in it["text"].upper())
        and any(k in it["text"] for k in ["米莉雅德", "人造臣機", "活動冒險", "CHANCE", "追加關卡", "快從"])
        for it in items
    )


def is_ex_deploy_screen(items: List[Dict[str, Any]]) -> bool:
    """辨識 EX 關卡（承襲十億思想的人造臣機之母 / 米莉雅德）出擊畫面"""
    return (
        has_text_any(items, ["選擇隊伍", "出擊", "變更的隊伍"])
        and has_text_any(items, ["米莉雅德", "承襲十億思想", "人造臣機之母", "十億思想"])
    )


def switch_to_deck(client: iPhoneClient, target_deck: int, items: List[Dict[str, Any]]) -> bool:
    """在出擊畫面切換至指定編號的隊伍 (1~5)"""
    cur_deck: Optional[int] = None
    for it in items:
        m = re.search(r"隊伍\s*(\d+)", it["text"])
        if m:
            try:
                cur_deck = int(m.group(1))
                break
            except Exception:
                pass
    if cur_deck is None:
        return False
    if cur_deck == target_deck:
        return True

    log_msg(f"  [Deck Switch] 當前隊伍{cur_deck} -> 切換至目標隊伍{target_deck}")
    diff = target_deck - cur_deck
    if diff > 0:
        # 向左滑動切換至更高編號隊伍
        for _ in range(diff):
            client.drag(0.70, 0.50, 0.30, 0.50, hold_ms=50, duration_ms=200)
            time.sleep(0.6)
    else:
        # 向右滑動切換至較低編號隊伍
        for _ in range(abs(diff)):
            client.drag(0.30, 0.50, 0.70, 0.50, hold_ms=50, duration_ms=200)
            time.sleep(0.6)
    return True


def navigate_to_ex_battle(
    client: iPhoneClient,
    max_steps: int = 30,
) -> Optional[str]:
    """導航至『承襲十億思想的人造臣機之母 · 米莉雅德 EX』出擊畫面"""
    log_msg("=== [EX Nav] 開始導航至 EX 追加挑戰【承襲十億思想的人造臣機之母 · 米莉雅德】 ===")

    def tap(x: float, y: float, why: str) -> bool:
        log_msg(f"  [EX Nav] {why} -> tap ({x:.3f}, {y:.3f})")
        client.tap(x, y)
        return True

    for step in range(max_steps):
        cfg = load_live_config()
        m_delay = float(cfg.get("menu_tap_delay_s", 0.5))
        ex_deck_slot = int(cfg.get("ex_deck_slot", 1))

        items = client.get_ocr_items()
        write_telemetry({"status": "EX_NAV", "nav_step": step + 1})

        # 戰敗處理
        if is_defeat_retry_dialog(items):
            handle_defeat_retreat(client, items)
            return None

        # 戰鬥中
        it_battle = next((it for it in items if it["text"].startswith("BATTLE") and it["y"] > 0.80), None)
        if it_battle:
            log_msg(f"  [EX Battle Active] 戰鬥中 step={step}")
            return "BATTLE"

        # 零寶珠守則
        if is_continue_or_purchase(items):
            log_msg("  [ABORT] 偵測到接關/購買畫面，依零寶珠守則終止！")
            return None

        # 提示視窗關閉 (若有 OK 彈窗)
        if _tap_tip_ok(client, items):
            time.sleep(m_delay)
            continue

        # 1. EX 出擊確認頁面
        if is_ex_deploy_screen(items):
            # 切換至指定 EX 隊伍
            switch_to_deck(client, ex_deck_slot, items)
            # 點擊出擊
            it_fight = next((it for it in items if it["text"].strip() == "出擊" and it["y"] > 0.70), None)
            fx = it_fight["x"] if it_fight else 0.498
            fy = it_fight["y"] if it_fight else 0.755
            tap(fx, fy, "點擊出擊 (進入 EX 關卡)")
            time.sleep(1.5)
            return "FRESH"

        # 2. 選擇幫手頁面
        if has_text_any(items, ["選擇幫手"]):
            log_msg("  [EX Nav] 進入幫手選擇頁面")
            if select_best_helper(client, items):
                time.sleep(m_delay)
                continue

        # 3. 單人模式選擇
        if has_text_any(items, ["單人"]):
            it_single = next((it for it in items if "單人" in it["text"] and 0.55 <= it["y"] <= 0.65), None)
            sx = it_single["x"] if it_single else 0.271
            sy = it_single["y"] if it_single else 0.618
            tap(sx, sy, "點擊單人模式")
            time.sleep(m_delay)
            continue

        # 4. 關卡列表展開 (點擊承襲十億思想 / 消耗：0)
        it_stage = next((it for it in items if any(k in it["text"] for k in ["承襲十億思想", "十億思想"]) and 0.30 <= it["y"] <= 0.60), None)
        if it_stage:
            tap(it_stage["x"], it_stage["y"], f"點擊關卡 '{it_stage['text']}'")
            time.sleep(m_delay)
            continue

        # 5. 活動冒險列表 (點擊米莉雅德橫幅)
        it_banner = next((it for it in items if any(k in it["text"] for k in ["米莉雅德", "仿造的人造臣機", "人造臣機之母"]) and 0.20 <= it["y"] <= 0.50), None)
        if it_banner:
            tap(it_banner["x"], it_banner["y"], f"展開 EX 橫幅 '{it_banner['text']}'")
            time.sleep(m_delay)
            continue

        # 6. 大廳 / 冒險選單導航至活動冒險
        has_tabs = any(it["text"].strip() == "主選單" and it["y"] > 0.90 for it in items)
        is_home_lobby = has_tabs and any(k in it["text"] for k in ["怪彈探險團", "SHORT CUT", "好運怪物"] for it in items)
        if is_home_lobby:
            tap(0.500, 0.786, "首頁 -> 點冒險鈕")
            time.sleep(m_delay)
            continue

        if has_text_any(items, ["活動冒險"]):
            it_ev = next((it for it in items if "活動冒險" in it["text"] and 0.30 <= it["y"] <= 0.70), None)
            if it_ev:
                tap(it_ev["x"], it_ev["y"], "點擊活動冒險")
                time.sleep(m_delay)
                continue

        time.sleep(0.5)

    log_msg("  [EX Nav Timeout] 超過最大步數，未能進入 EX 關卡")
    return None


def navigate_to_zen_battle(
    client: iPhoneClient,
    max_steps: int = 40,
) -> Optional[str]:
    """導航至「熱愛大海的第Ⅹ人造臣機 · 超絕」出擊畫面"""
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
        quest_keywords = cfg.get("quest_keywords", DEFAULT_ZEN_CONFIG["quest_keywords"])
        allow_stamina_cans = cfg.get("allow_stamina_cans", True)
        enable_extra_chest = cfg.get("enable_extra_chest", True)
        target_tab = cfg.get("tab", "追憶書庫")
        difficulty = cfg.get("difficulty", "超絕")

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
            return "BATTLE"

        # 零寶珠防護：接關/購買
        if is_continue_or_purchase(items):
            log_msg("  [ABORT] 偵測到接關或購買寶珠畫面，依零寶珠守則終止！")
            return None

        # 怪物箱已滿防護（零寶珠守則：嚴禁自動消耗寶珠擴充）
        if is_box_full(items):
            log_msg("  [ABORT] 偵測到『怪物箱已滿（超載）』！依零寶珠守則不自動擴充，終止導航以待整理。")
            write_telemetry({"status": "BOX_FULL", "error": "怪物箱已滿，請清理或合成"})
            return None

        # 提示視窗關閉
        if _tap_tip_ok(client, items):
            time.sleep(m_delay)
            continue

        # 體力回復處理
        if is_stamina_dialog(items):
            if allow_stamina_cans:
                log_msg("  [Stamina] 體力不足，嘗試使用體力罐回復")
                if handle_stamina_recovery(client, items, allow_cans=True, allow_orbs=False):
                    time.sleep(m_delay)
                    continue
            log_msg("  [Stamina] 體力不足且不允許寶珠回復，終止周回")
            return None

        # 結算與過關動畫
        if is_clear_animation(items) or is_result_screen(items):
            run_settlement(client)
            time.sleep(1.0)
            continue

        # 1. 選擇幫手頁面
        if has_text_any(items, ["選擇幫手"]):
            log_msg("  [Nav] 進入幫手選擇頁面")
            if select_best_helper(client, items):
                time.sleep(m_delay)
                chest_checked = False
                continue

        # 2. 隊伍出擊確認頁面（熱愛大海 / 選擇隊伍）
        is_deploy = (
            has_text_any(items, ["選擇隊伍", "出擊", "變更的隊伍"])
            and has_text_any(items, ["熱愛大海", "人造臣機", "澤恩", "合計HP"])
        )
        if is_deploy:
            # 檢查寶箱+2 助戰道具（追憶書庫雙倍金蛋日務必開啟）
            if enable_extra_chest and not chest_checked:
                active_chest = check_chest_2100_active(client)
                log_msg(f"  [Assist Item] 寶箱+2 狀態檢測: {'已開啟 (ON)' if active_chest else '未開啟 (OFF)'}")
                if not active_chest:
                    tap(0.138, 0.667, "開啟寶箱+2 (卡片正中心)")
                    time.sleep(0.6)
                    active_chest = check_chest_2100_active(client)
                    if not active_chest:
                        tap(0.140, 0.665, "重試開啟寶箱+2")
                        time.sleep(0.6)
                        active_chest = check_chest_2100_active(client)
                    log_msg(f"  [Assist Item] 寶箱+2 最終確認: {'成功開啟 (ON)' if active_chest else '仍為未開啟 (OFF)'}")
                chest_checked = True

            # 點擊「出擊」按鈕
            it_fight = next((it for it in items if it["text"].strip() == "出擊" and it["y"] > 0.70), None)
            fx = it_fight["x"] if it_fight else 0.498
            fy = it_fight["y"] if it_fight else 0.755
            tap(fx, fy, "點擊出擊")
            time.sleep(1.5)
            forward_at = time.time()
            return "FRESH"

        # 3. 難度選擇頁面（單人模式）
        if has_text_any(items, ["單人"]):
            it_single = next((it for it in items if "單人" in it["text"] and 0.55 <= it["y"] <= 0.65), None)
            sx = it_single["x"] if it_single else 0.271
            sy = it_single["y"] if it_single else 0.618
            tap(sx, sy, "單人模式")
            forward_at = time.time()
            time.sleep(m_delay + 0.5)
            continue

        # 4. 書庫內關卡導航與橫幅處置
        is_library = any(it["text"].strip() == "追憶書庫" and it["y"] < 0.22 for it in items)
        if is_library:
            # 檢查是否有其他無關橫幅打開著
            it_other_banner = next(
                (it for it in items if any(k in it["text"] for k in ["消耗", "過關！"]) and 0.30 <= it["y"] <= 0.65),
                None,
            )
            if it_other_banner and not has_text_any(items, quest_keywords):
                tap(0.350, max(0.25, it_other_banner["y"] - 0.06), "關閉其他關卡橫幅")
                time.sleep(m_delay + 0.3)
                continue

            # 檢查目標關卡橫幅是否已打開 (熱愛大海 / 澤恩)
            it_target = next((it for it in items if any(k in it["text"] for k in quest_keywords) and 0.20 <= it["y"] <= 0.85), None)
            if it_target:
                # 橫幅已打開，點擊難度按鈕 (超絕)
                it_diff = next((it for it in items if difficulty in it["text"] and 0.35 <= it["y"] <= 0.60), None)
                dx = it_diff["x"] if it_diff else 0.128
                dy = it_diff["y"] if it_diff else 0.440
                tap(dx, dy, f"點擊 '{difficulty}'")
                forward_at = time.time()
                time.sleep(m_delay + 0.3)
                continue

            # 檢查「超絕」分類是否在畫面上
            it_chouzetsu = next((it for it in items if it["text"].strip() == "超絕" and 0.30 <= it["y"] <= 0.65), None)
            if it_chouzetsu:
                # 澤恩固定在超絕分類火屬性第 3 列第 5 欄 (y = it_chouzetsu["y"] + 0.233, x = 0.850)
                zy = min(0.85, it_chouzetsu["y"] + 0.233)
                tap(0.850, zy, "點擊超絕分類中【第Ⅹ人造臣機 · 澤恩】圖示 (第3列第5欄)")
                forward_at = time.time()
                time.sleep(1.0)
                continue

            # 若畫面未見「超絕」分類，向下滾動
            log_msg(f"  [Nav] 書庫列表尋找『超絕』分類，向下滾動 (attempt {scroll_attempts+1})...")
            client.drag(0.50, 0.75, 0.50, 0.35, hold_ms=100, duration_ms=250)
            scroll_attempts += 1
            time.sleep(1.0)
            continue

        # 5. 大廳、任務與冒險分類導航
        has_tabs = any(it["text"].strip() == "主選單" and it["y"] > 0.90 for it in items)

        # 誤入任務頁面處置
        if any("任務" in it["text"] and it["y"] < 0.25 for it in items):
            tap(0.085, 0.943, "任務頁面 -> 回主選單首頁")
            time.sleep(m_delay)
            continue

        # 冒險選單中（尋找「追憶書庫」按鈕，精準在 y 0.42~0.58 處）
        it_lib_btn = next((it for it in items if it["text"].strip() == "追憶書庫" and 0.42 <= it["y"] <= 0.58), None)
        if it_lib_btn:
            tap(it_lib_btn["x"], it_lib_btn["y"], "冒險選單 -> 追憶書庫")
            time.sleep(m_delay)
            continue

        # 大廳首頁識別（容錯模糊 OCR 如『侄彈探險團』、『好運柽物』）
        is_home_lobby = has_tabs and (
            any(any(k in it["text"] for k in ["探險團", "SHORT CUT", "好運", "導航", "參加多人遊玩", "多人遊玩", "任務", "怪彈"]) for it in items)
            or any("活動" in it["text"] and 0.80 <= it["y"] <= 0.86 for it in items)
        )
        if is_home_lobby:
            tap(0.500, 0.804, "首頁 -> 點冒險鈕")
            forward_at = time.time()
            time.sleep(m_delay + 0.3)
            continue

        is_in_adventure = has_text_any(items, ["追憶書庫", "活動冒險", "英雄神殿", "訓練冒險"])
        # 若在其他非冒險的大廳分頁（如轉蛋、商店、好友），點擊主選單回首頁（必須距離上次前進點擊超過 6 秒防換頁誤判）
        if has_tabs and not is_home_lobby and not is_in_adventure and (time.time() - forward_at > 6.0):
            tap(0.087, 0.942, "大廳(分頁列) -> 回主選單首頁")
            time.sleep(m_delay)
            continue

        time.sleep(0.5)

        time.sleep(0.5)

    log_msg("  [Nav Timeout] 超過最大導航步數，未能進入戰鬥")
    return None


def wait_for_zen_turn(
    client: iPhoneClient,
    fired_slot: Optional[int],
    t_fire: float,
    min_wait_s: float = 0.0,
    max_wait_s: float = 30.0,
    stuck_after_s: float = 12.0,
) -> Tuple[str, Optional[int], List[Dict[str, Any]], List[Dict[str, Any]], Any]:
    """等待輪到下一動，嚴格以底部卡片凸起為準，並即時攔截滅團與通關"""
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
            if is_defeat_retry_dialog(items) or any("GAME OVER" in it["text"].upper() for it in items):
                return "DEFEAT", None, items, [], im
            if any(it["text"].strip() == "主選單" and it["y"] > 0.90 for it in items):
                return "DEFEAT", None, items, [], im
            if has_text_any(items, CLEAR_KEYS):
                return "CLEAR", None, items, [], im
            _tap_tip_ok(client, items)

        time.sleep(0.05)
    return "TIMEOUT", None, items, [], None


def compute_zen_tactical_aim(
    active_slot: int,
    ax: float,
    ay: float,
    cur_pos: Dict[int, Tuple[float, float]],
    slot_memory: Dict[int, Tuple[float, float]],
    is_boss: bool,
    hp_ratio: float,
    turn_count: int = 1,
) -> Tuple[float, float, str]:
    """
    熱愛大海的第Ⅹ人造臣機（澤恩 / ツェーン · 超絕）專屬幾何戰術解算器：
    全隊特性：全員貫通型（Penetration）+ 反板塊（AB）+ 反魔法陣。
    關卡核心輸出：
    1. 弱點效果 UP 面板：踩越多塊不同的面板，當回合手番角色的「內部弱點直毆倍率」成倍暴增！
    2. 骷髏加速壁：貫穿ぷよリン（軟趴趴）擊倒後在牆面展開加速壁（持續 4 回合）。
    3. 殺手核彈：艾爾（破邪真獸神化）具備弱點殺手，踩滿面板穿心貫通澤恩內部弱點可單動打出 8,000 萬~1.5 億秒殺傷害。

    彈道演算：
    - 開局／小怪階段（Battle 1~3 或 Turn 1）：
      - 優先貫穿ぷよリン與鯊魚，解除面板覆蓋並在側壁展開加速壁。
      - ぷよリン擊破後，以縱向狹角或菱形踩板，穿心直貫鬼的中央內部弱點。
    - Boss 戰（is_boss == True）：
      - 採用【狹角縱向往返（狹角縱貫 / 15°~28°）】：
        沿途縱向踩踏 2~4 塊弱點面板 ➔ 撞擊上下加速壁獲得高速推進 ➔ 在澤恩內部弱點垂直穿心貫通 2~4 次！
    """
    boss_weakpoint = (0.50, 0.32)

    # 1. 小怪關卡（非王關）
    if not is_boss:
        # 開局第 1 回合：優先穿透ぷよリン與鯊魚
        if turn_count <= 2:
            # 貫穿中央與兩側小怪群
            ux = 0.7071 if ax < 0.50 else -0.7071
            uy = -0.7071
            c_ux, c_uy = clamp_launch_vector(ux, uy)
            return c_ux, c_uy, "貫穿ぷよリン與鯊魚展開加速壁"
        else:
            # 後續回合：狹角縱向踩踏面板直貫鬼/中Boss內部弱點
            ux = 0.35 if ax < 0.50 else -0.35
            uy = -math.sqrt(max(0.1, 1.0 - ux * ux)) if ay >= 0.40 else math.sqrt(max(0.1, 1.0 - ux * ux))
            c_ux, c_uy = clamp_launch_vector(ux, uy)
            return c_ux, c_uy, "狹角縱向踩面板貫穿內部弱點"

    # 2. Boss 戰（is_boss == True）
    d_boss = math.hypot(boss_weakpoint[0] - ax, boss_weakpoint[1] - ay)

    # 若已緊貼 Boss 弱點（距離 < 0.20）：微斜往復貫通
    if d_boss < 0.20:
        ux = 0.95 if ax < 0.50 else -0.95
        uy = -0.312
        c_ux, c_uy = clamp_launch_vector(ux, uy)
        return c_ux, c_uy, "近身Boss內部弱點微斜往復貫通"

    # 標準 Boss 輸出模式：狹角縱向往返踩弱點面板穿心直貫
    # 由下往上或由上往下，保持 18°~28° 狹角，連續踩踏多塊弱點面板
    ux = 0.36 if ax < 0.50 else -0.36
    if ay >= 0.40:
        # 在下半部：狹角向上縱貫
        uy = -math.sqrt(max(0.1, 1.0 - ux * ux))
    else:
        # 在上半部：狹角向下縱貫
        uy = math.sqrt(max(0.1, 1.0 - ux * ux))

    c_ux, c_uy = clamp_launch_vector(ux, uy)
    return c_ux, c_uy, "狹角縱向往返踩弱點面板穿心直貫Boss"


def compute_miriade_tactical_aim(
    active_slot: int,
    ax: float,
    ay: float,
    cur_pos: Dict[int, Tuple[float, float]],
    slot_memory: Dict[int, Tuple[float, float]],
    is_boss: bool,
    hp_ratio: float,
    turn_count: int = 1,
) -> Tuple[float, float, str]:
    """
    承襲十億思想的人造臣機之母（米莉雅德 · 超絕EX）專屬戰術解算器：
    關卡核心輸出：
    1. 味方に触れると攻撃力アップ：必須先碰觸隊友提升攻擊力，才能對敵人造成致命直毆傷害！
    2. 反射限制（ぷよリン）優先擊破：帶有 SS 延遲攻擊，全隊貫通優先擊殺。
    3. 治癒壁（HW）與無心關卡：擊殺骷髏小怪展開 HW，HP 偏低時必須優先往復蹭牆回血。
    4. 內部弱點穿心：進王關後，碰觸隊友獲得加攻後縱貫米莉雅德內部弱點。
    """
    # 尋找其他可碰觸隊友
    allies = [p for s, p in slot_memory.items() if s != active_slot and p != (0.0, 0.0)]
    best_ally: Optional[Tuple[float, float]] = None
    min_dist = 999.0
    for ally in allies:
        dist = math.hypot(ally[0] - ax, ally[1] - ay)
        if 0.05 < dist < min_dist:
            min_dist = dist
            best_ally = ally

    # 1. 血量過低緊急蹭 HW 回血 (HP < 60%)
    if hp_ratio < 0.60:
        # 朝側壁往復彈跳蹭 HW 回血
        ux = 0.85 if ax < 0.50 else -0.85
        uy = -0.52
        c_ux, c_uy = clamp_launch_vector(ux, uy)
        return c_ux, c_uy, "碰觸隊友後蹭側壁HW緊急回復生命"

    # 2. Boss 階段
    if is_boss:
        if best_ally:
            dx = best_ally[0] - ax
            dy = best_ally[1] - ay
            dist = math.hypot(dx, dy)
            ux = dx / dist if dist > 0 else 0.0
            uy = dy / dist if dist > 0 else -1.0
            c_ux, c_uy = clamp_launch_vector(ux, uy)
            return c_ux, c_uy, "碰觸隊友加攻並貫穿米莉雅德內部弱點"
        else:
            ux = 0.35 if ax < 0.50 else -0.35
            uy = -0.93 if ay >= 0.40 else 0.93
            c_ux, c_uy = clamp_launch_vector(ux, uy)
            return c_ux, c_uy, "狹角縱向直貫米莉雅德弱點"

    # 3. 小怪階段
    if best_ally:
        dx = best_ally[0] - ax
        dy = best_ally[1] - ay
        dist = math.hypot(dx, dy)
        ux = dx / dist if dist > 0 else 0.7071
        uy = dy / dist if dist > 0 else -0.7071
        c_ux, c_uy = clamp_launch_vector(ux, uy)
        return c_ux, c_uy, "碰觸隊友加攻並貫穿ぷよリン小怪"
    else:
        ux = 0.7071 if ax < 0.50 else -0.7071
        uy = -0.7071
        c_ux, c_uy = clamp_launch_vector(ux, uy)
        return c_ux, c_uy, "45度斜角清怪展開HW"


def play_one_ex_run(client: iPhoneClient) -> Optional[float]:
    """執行一場完整的 EX 追加關卡（米莉雅德）周回流程"""
    log_msg("==================================================")
    log_msg("★ 啟動【承襲十億思想的人造臣機之母 · 米莉雅德 EX】實戰攻略")
    log_msg("==================================================")
    t0 = time.time()
    nav_mode = navigate_to_ex_battle(client)
    if not nav_mode:
        log_msg("  [EX Run Aborted] 無法導航至 EX 戰鬥畫面")
        return None

    turn_count = 0
    combat_start = time.time()
    slot_memory: Dict[int, Tuple[float, float]] = {
        1: (0.20, 0.52), 2: (0.38, 0.52), 3: (0.58, 0.52), 4: (0.78, 0.52),
    }
    cleared = False
    stuck_retries = 0

    state, active_slot, items, balls, board_im = wait_for_zen_turn(client, None, 0.0)

    while turn_count < 35 and (time.time() - combat_start) < 420:
        cfg = load_live_config()
        while cfg.get("paused"):
            write_telemetry({"status": "PAUSED", "stage": "EX", "turn_count": turn_count})
            time.sleep(1.0)
            cfg = load_live_config()

        if state == "CLEAR":
            cleared = True
            break
        if state == "DEFEAT":
            log_msg("  [EX Combat] EX 關卡戰敗滅團，依選項 B 安全退場")
            handle_defeat_retreat(client, items)
            SESSION["ex_failed"] = SESSION.get("ex_failed", 0) + 1
            break
        if state == "TIMEOUT":
            state, active_slot, items, balls, board_im = wait_for_zen_turn(client, None, 0.0)
            continue
        assert active_slot is not None

        pull_boost = 1.0
        if state == "STUCK":
            stuck_retries += 1
            if stuck_retries > MAX_CONSECUTIVE_RETRIES + 1:
                state, active_slot, items, balls, board_im = wait_for_zen_turn(client, None, 0.0)
                stuck_retries = 0
                continue
            pull_boost = 1.0 + 0.2 * min(stuck_retries, 2)
            active_source = "retry"
        else:
            stuck_retries = 0
            active_source = "deck"

        cur_pos = _positions(balls)
        for s_, p in cur_pos.items():
            slot_memory[s_] = p

        ax, ay = cur_pos.get(active_slot, slot_memory[active_slot])
        is_boss = has_text_any(items, ["BOSS", "超速", "LAST"])
        hp_ratio = estimate_hp_ratio(client)

        turn_count += 1
        fired_slot = active_slot
        t_fire = time.time()

        # 自動 SS 判定
        if cfg.get("auto_strike_shot", True) and is_boss:
            deck_orange = deck_orange_fractions(client)
            if active_slot <= len(deck_orange) and deck_orange[active_slot - 1] > 0.20:
                slot_x = [0.125, 0.375, 0.625, 0.875][active_slot - 1]
                log_msg(f"  >>> [EX SS] S{active_slot} 啟動大招 Strike Shot! (HP: {int(hp_ratio*100)}%) <<<")
                client.tap(slot_x, 0.747)
                time.sleep(0.3)

        ux, uy, desc = compute_miriade_tactical_aim(
            active_slot=active_slot,
            ax=ax,
            ay=ay,
            cur_pos=cur_pos,
            slot_memory=slot_memory,
            is_boss=is_boss,
            hp_ratio=hp_ratio,
            turn_count=turn_count,
        )

        pull_len = float(cfg.get("pull_length", 0.18)) * pull_boost
        dur_ms = int(cfg.get("pull_duration_ms", 440))
        x1, y1, x2, y2 = launch_drag(ux, uy, pull_len)
        drag_px = int(math.hypot((x2 - x1) * SCREEN_W, (y2 - y1) * SCREEN_H))
        log_msg(
            f"  [EX T{turn_count}] S{active_slot}({active_source}) -> {desc} "
            f"vec=({ux:+.2f},{uy:+.2f}) {dur_ms}ms {drag_px}px HP={hp_ratio*100:.0f}%"
        )

        write_telemetry({
            "status": "EX_COMBAT",
            "turn_count": turn_count,
            "active_slot": active_slot,
            "hp_ratio": hp_ratio,
            "desc": desc,
            "vector": [ux, uy],
        })

        client.drag(x1, y1, x2, y2, hold_ms=100, duration_ms=dur_ms)
        t_fire = time.time()
        client.release_owner()

        # 等待下一手番
        state, active_slot, items, balls, board_im = wait_for_zen_turn(client, active_slot, t_fire)

    duration = time.time() - t0
    if cleared:
        SESSION["ex_cleared"] = SESSION.get("ex_cleared", 0) + 1
        log_msg(f"  ★ 承襲十億思想的人造臣機之母 · 米莉雅德 EX 通關 CLEAR! 耗時 {turn_count} 回合")
        run_settlement(client)
        log_msg(f"=== EX CLEAR 耗時 {duration:.1f}s ===")
        return duration
    else:
        log_msg(f"=== EX NOT CLEARED 耗時 {duration:.1f}s ===")
        return None


def play_one_zen_run(client: iPhoneClient, run_idx: int, total_runs: int) -> Optional[float]:
    """執行單場「熱愛大海的第Ⅹ人造臣機 · 超絕」戰鬥流程"""
    log_msg(f"=== [ZEN 澤恩超絕] RUN {run_idx}/{total_runs} ===")
    t0 = time.time()

    nav_mode = navigate_to_zen_battle(client)
    if not nav_mode:
        log_msg(f"  [Run {run_idx} Aborted] 無法導航至戰鬥畫面")
        return None

    turn_count = 0
    combat_start = time.time()
    slot_memory: Dict[int, Tuple[float, float]] = {
        1: (0.20, 0.52), 2: (0.38, 0.52), 3: (0.58, 0.52), 4: (0.78, 0.52),
    }
    cleared = False
    stuck_retries = 0

    state, active_slot, items, balls, board_im = wait_for_zen_turn(client, None, 0.0)

    while turn_count < 35 and (time.time() - combat_start) < 420:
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
            state, active_slot, items, balls, board_im = wait_for_zen_turn(client, None, 0.0)
            continue
        assert active_slot is not None

        pull_boost = 1.0
        if state == "STUCK":
            stuck_retries += 1
            SESSION["retries"] += 1
            if stuck_retries > MAX_CONSECUTIVE_RETRIES + 1:
                log_msg(f"  [Stuck] S{active_slot} 逾時未換動，等待盤面結算")
                state, active_slot, items, balls, board_im = wait_for_zen_turn(client, None, 0.0)
                stuck_retries = 0
                continue
            pull_boost = 1.0 + 0.2 * min(stuck_retries, 2)
            active_source = "retry"
        else:
            stuck_retries = 0
            active_source = "deck"

        cur_pos = _positions(balls)
        for s_, p in cur_pos.items():
            slot_memory[s_] = p

        ax, ay = cur_pos.get(active_slot, slot_memory[active_slot])
        is_boss = has_text_any(items, ["BOSS", "超速", "LAST"])
        hp_ratio = estimate_hp_ratio(client)

        if cfg.get("board_capture", True) and board_im is not None:
            try:
                save_image_atomic(board_im, LATEST_BOARD_IMG)
            except Exception:
                pass

        # Strike Shot 自動施放（Boss 戰或 HP < 50% 且 SS 亮起立即釋放）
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

        # 戰術彈道演算（弱點效果 UP 面板 + 骷髏加速壁）
        turn_count += 1
        ux, uy, desc = compute_zen_tactical_aim(
            active_slot, ax, ay, cur_pos, slot_memory, is_boss, hp_ratio, turn_count
        )

        pull_len = float(cfg.get("pull_length", 0.18)) * pull_boost
        dur_ms = int(cfg.get("pull_duration_ms", 440))
        x1, y1, x2, y2 = launch_drag(ux, uy, pull_len)
        drag_px = int(math.hypot((x2 - x1) * SCREEN_W, (y2 - y1) * SCREEN_H))

        deck_status = "/".join(f"{f:.2f}" for f in deck_orange_fractions(board_im)) if board_im else "n/a"
        log_msg(
            f"  [T{turn_count}] S{active_slot}({active_source}) -> {desc} "
            f"vec=({ux:+.2f},{uy:+.2f}) {dur_ms}ms {drag_px}px "
            f"HP={hp_ratio*100:.0f}% deck={deck_status}"
        )

        write_telemetry({
            "status": "COMBAT",
            "run_idx": run_idx,
            "turn_count": turn_count,
            "active_slot": active_slot,
            "hp_ratio": hp_ratio,
            "desc": desc,
            "vector": [ux, uy],
        })

        client.drag(x1, y1, x2, y2, hold_ms=100, duration_ms=dur_ms)
        t_fire = time.time()
        client.release_owner()

        # 等待下一手番
        state, active_slot, items, balls, board_im = wait_for_zen_turn(client, active_slot, t_fire)

    duration = time.time() - t0
    if cleared:
        SESSION["runs_cleared"] = SESSION.get("runs_cleared", 0) + 1
        log_msg(f"  ★ 熱愛大海的第Ⅹ人造臣機 超絕 通關 CLEAR! 耗時 {turn_count} 回合")
        run_settlement(client)
        log_msg(f"=== ZEN RUN {run_idx} CLEAR 耗時 {duration:.1f}s ===")
        return duration
    else:
        log_msg(f"  [Run {run_idx}] 未通關，結束本場")
        log_msg(f"=== ZEN RUN {run_idx} NOT CLEARED 耗時 {duration:.1f}s ===")
        return None


def main() -> None:
    from ms.core import cli
    cli.check_runs(sys.argv[1:])           # 不認得的參數（含 --help）不啟動，第一件事就檢查
    total_runs = int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].isdigit() else 5
    start_watchdog(360)

    client = iPhoneClient()
    cfg = load_live_config()

    # 1. 若指揮艙直接指定攻略「米莉雅德 EX」
    if cfg.get("stage") == "miriade" or any(k in cfg.get("quest_name", "") for k in ["米莉雅德", "十億思想"]):
        log_msg(f"=== 啟動【承襲十億思想的人造臣機之母 · 米莉雅德 EX】專屬戰術腳本 (規劃 {total_runs} 場) ===")
        for run_idx in range(1, total_runs + 1):
            SESSION["runs_done"] = run_idx
            play_one_ex_run(client)
            time.sleep(2.0)
        log_msg(f"=== EX 攻略結算: 通關 {SESSION.get('ex_cleared', 0)}/{total_runs} 場 (失敗 {SESSION.get('ex_failed', 0)} 場) ===")
        client.release_owner()
        return

    # 2. 澤恩超絕常規周回模式（自動攔截與插隊攻略 EX 亂入關卡）
    log_msg(f"=== 啟動【熱愛大海的第Ⅹ人造臣機 · 超絕】專屬戰術腳本 (規劃 {total_runs} 場) ===")

    # 啟動前若已在 EX 出擊畫面或有 EX 降臨公告，優先處置 EX 挑戰
    init_items = client.get_ocr_items()
    if cfg.get("handle_ex", True):
        if is_ex_popup(init_items):
            _tap_tip_ok(client, init_items)
            time.sleep(1.0)
            SESSION["ex_pending"] = True
        elif is_ex_deploy_screen(init_items):
            SESSION["ex_pending"] = True

        if SESSION.get("ex_pending"):
            log_msg("=== 偵測到 EX 追加挑戰【承襲十億思想的人造臣機之母 · 米莉雅德】，即刻啟動 EX 攻略！ ===")
            play_one_ex_run(client)
            SESSION["ex_pending"] = False
            time.sleep(2.0)

    for run_idx in range(1, total_runs + 1):
        SESSION["runs_done"] = run_idx
        res = play_one_zen_run(client, run_idx, total_runs)
        time.sleep(2.0)

        # 檢查本場通關後是否觸發 EX 亂入
        if cfg.get("handle_ex", True):
            post_items = client.get_ocr_items()
            if is_ex_popup(post_items):
                _tap_tip_ok(client, post_items)
                time.sleep(1.0)
                SESSION["ex_pending"] = True

            if SESSION.get("ex_pending") or is_ex_deploy_screen(post_items):
                log_msg("=== 偵測到 EX 亂入追加挑戰【米莉雅德 EX】，即刻切換攻略！ ===")
                play_one_ex_run(client)
                SESSION["ex_pending"] = False
                main_deck = int(cfg.get("main_deck_slot", 1))
                log_msg(f"  [Main Deck] EX 攻略完成，切換回主周回隊伍: 隊伍{main_deck}")
                time.sleep(2.0)

    log_msg(
        f"=== 批次結算: 主關卡通關 {SESSION.get('runs_cleared', 0)}/{total_runs} 場 (主關失敗 {SESSION.get('runs_failed', 0)} 場) | "
        f"EX 通關 {SESSION.get('ex_cleared', 0)} 場 (EX 失敗 {SESSION.get('ex_failed', 0)} 場) ==="
    )
    client.release_owner()


if __name__ == "__main__":
    main()
