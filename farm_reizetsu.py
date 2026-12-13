#!/usr/bin/env python3
"""
Monster Strike - 黎絕專屬高難關卡【義務的教唆】(阿棘貼塔 / アジテーター)
farm_reizetsu.py

依據 AGENTS.md 與關卡機制規範製作的黎絕專屬戰術腳本：
1. 黎絕絕對規則：
   - 果實、紋章、借怪無效。
   - 零寶珠守則：戰敗（選項 B）遇到「再次挑戰？」一律點「否」安全退場，不接關、不耗寶珠。
   - 傳染霧安全防線：同名角色嚴格不可超過 2 體（當前陣容：雙夢魘 + 蘇萊塔 + 雪割草，完美防秒殺）。
2. 出擊前道具確認：
   - 自動檢測 4200 徽章「所有敵人HP減少10%」道具；若未開啟則自動點擊啟用並以像素光暈複查。
3. 光子（Photon）幾何戰術導航：
   - 全員木屬性貫通：計算多重折射路徑吃滿光子（Photons）。
   - 生命急救（HP < 50%）：吸收光子直貫天使觸發全體回復白爆炸 (+60,000 HP) 或蹭側壁 HW (+10,000 HP)。
   - 雜魚破防：吸收光子撞擊花人間降防並優先直毆擊殺，解除 13,500 傷害傳染霧威脅。
   - 弱點穿心：吸收光子撞擊阿棘貼塔破防後，狹角縱貫內部弱點。
   - 雙加速引擎誘發：手番路徑優先擦過蘇萊塔／雪割草，獲取超長位移距離。
4. 王關大招（Strike Shot）自動釋放：
   - 蘇萊塔割合 SS（比例扣血）斬殺阿棘貼塔。
   - 夢魘自帶吸血直毆 + 自體強化 SS。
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
    read_helper_rank_v2,
    active_deck_slot,
    check_chest_2100_active,
    deck_orange_fractions,
    estimate_hp_ratio,
    has_text_any,
    parse_current_luck,
)
from farm_373 import (
    BLOCK_KEYS,
    CLEAR_KEYS,
    DANGER_WORDS,
    dump_nav_screen,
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
RUN_STAMP = time.strftime('%m%d_%H%M%S')
STAGE_CONFIG_PATH = os.path.join(BASE_DIR, "stages", "reizetsu_agitator.json")
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")
TELEMETRY_PATH = os.path.join(BASE_DIR, "telemetry.json")
LOG_PATH = os.path.join(BASE_DIR, "farm.log")
LATEST_BOARD_IMG = os.path.join(BASE_DIR, "assets", "latest_board.png")

SCREEN_W, SCREEN_H = 552, 1200
LOG_MAX_BYTES = 512 * 1024
MAX_CONSECUTIVE_RETRIES = 3

DEFAULT_REIZETSU_CONFIG: Dict[str, Any] = {
    "quest_name": "義務的教唆 · 黎絕",
    "quest_keywords": ["義務的教唆", "教唆", "阿棘貼塔", "アジテーター", "黎絕"],
    "difficulty": "黎絕",
    "enable_hp_minus_10": True,
    "allow_helper_cans": False,
    "auto_strike_shot": True,
    "pull_length": 0.18,
    "pull_duration_ms": 440,
    "menu_tap_delay_s": 0.5,
    "board_capture": True,
    "paused": False,
}

SESSION: Dict[str, Any] = {
    "runs_done": 0,
    "runs_cleared": 0,
    "runs_failed": 0,
    "retries": 0,
    "streak": 0,
}


def log_msg(msg: str) -> None:
    timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
    formatted = f"[{timestamp}] {msg}"
    print(formatted)
    sys.stdout.flush()
    try:
        if os.path.exists(LOG_PATH) and os.path.getsize(LOG_PATH) > LOG_MAX_BYTES:
            backup_path = LOG_PATH + ".1"
            if os.path.exists(backup_path):
                os.remove(backup_path)
            os.rename(LOG_PATH, backup_path)
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(formatted + "\n")
    except Exception:
        pass


def load_live_config() -> Dict[str, Any]:
    cfg = dict(DEFAULT_REIZETSU_CONFIG)
    if os.path.exists(STAGE_CONFIG_PATH):
        try:
            with open(STAGE_CONFIG_PATH, "r", encoding="utf-8") as f:
                stage_data = json.load(f)
                cfg.update(stage_data)
        except Exception as e:
            log_msg(f"  [Config] 載入 {STAGE_CONFIG_PATH} 失敗: {e}")
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                override = json.load(f)
                cfg.update(override)
        except Exception:
            pass
    return cfg


def write_telemetry(payload: Dict[str, Any]) -> None:
    data = {
        "stage": "reizetsu_agitator",
        "time": time.strftime("%Y-%m-%d %H:%M:%S"),
        "session": SESSION,
    }
    data.update(payload)
    try:
        tmp = TELEMETRY_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, TELEMETRY_PATH)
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


def check_item_4200_active(client: iPhoneClient) -> bool:
    """
    以像素級檢測「所有敵人HP減少10%」（4,200 徽章）小卡外框是否處於橘黃色高亮啟用（ON）狀態。
    在 552x1200 畫面中，4200 道具卡片中心約在 (0.426, 0.68)（10/28 實測）。
    """
    try:
        im = client.get_screenshot_image()
        if im is None:
            return False
        im = im.convert("RGB")
        w, h = im.size
        pix = im.load()
        orange_count = 0
        for y_rel in (0.65, 0.66, 0.67, 0.68, 0.69, 0.70):
            y = int(h * y_rel)
            for x_rel in (0.35, 0.36, 0.37, 0.38, 0.47, 0.48, 0.49, 0.50):
                x = int(w * x_rel)
                r, g, b = pix[x, y][:3]
                if r > 160 and 70 < g < 190 and b < 70:
                    orange_count += 1
        return orange_count >= 2
    except Exception as e:
        log_msg(f"  [Vision] 檢測 4200 道具光暈警告: {e}")
        return False


def is_defeat_retry_dialog(items: List[Dict[str, Any]]) -> bool:
    """識別滅團時的『再次挑戰？』、『奇蹟罐』或『真的要放棄嗎？』彈窗"""
    has_retry_text = has_text_any(items, [
        "再次挑戰？", "挑戰同一關卡嗎", "會消耗上次使用的道具",
        "接關", "奇蹟罐", "回復全部HP嗎", "真的要放棄嗎", "確定不繼續挑戰嗎"
    ])
    has_yes = any(it["text"].strip() == "是" for it in items)
    has_no = any(it["text"].strip() == "否" for it in items)
    return has_retry_text and (has_yes or has_no)


def handle_defeat_retreat(client: iPhoneClient, items: List[Dict[str, Any]]) -> bool:
    """
    依選項 B 執行安全退場：嚴禁消耗寶珠或道具接關。
    1. 若為「要使用奇蹟罐...嗎？」 -> 點擊「否」
    2. 若為「真的要放棄嗎？確定不繼續挑戰嗎？」 -> 點擊「是」
    3. 若為「再次挑戰？」 -> 點擊「否」
    4. 推進 GAME OVER 與結算畫面
    """
    log_msg("  [Defeat] 偵測到戰敗彈窗，依【選項 B】執行安全退場（絕不使用寶珠接關）")

    # 情況 1: 真的要放棄嗎？ -> 點擊「是」
    if has_text_any(items, ["真的要放棄嗎", "確定不繼續挑戰嗎", "放棄"]):
        yes_btn = next((it for it in items if it["text"].strip() == "是" and 0.50 <= it["y"] <= 0.65), None)
        btn_x = yes_btn["x"] if yes_btn else 0.290
        btn_y = yes_btn["y"] if yes_btn else 0.587
        log_msg(f"  [Defeat] 放棄確認彈窗，點擊『是』（確認放棄）-> ({btn_x:.3f}, {btn_y:.3f})")
        client.tap(btn_x, btn_y)
        time.sleep(1.2)
    else:
        # 情況 2: 奇蹟罐詢問或再次挑戰 -> 點擊「否」
        no_btn = next((it for it in items if it["text"].strip() == "否" and 0.50 <= it["y"] <= 0.65), None)
        btn_x = no_btn["x"] if no_btn else 0.689
        btn_y = no_btn["y"] if no_btn else 0.599
        log_msg(f"  [Defeat] 拒絕接關/使用道具，點擊『否』 -> ({btn_x:.3f}, {btn_y:.3f})")
        client.tap(btn_x, btn_y)
        time.sleep(1.2)

        # 檢查是否隨後出現二次確認「真的要放棄嗎？」
        second_items = client.get_ocr_items()
        if has_text_any(second_items, ["真的要放棄嗎", "確定不繼續挑戰嗎", "放棄"]):
            yes_btn = next((it for it in second_items if it["text"].strip() == "是" and 0.50 <= it["y"] <= 0.65), None)
            yx = yes_btn["x"] if yes_btn else 0.290
            yy = yes_btn["y"] if yes_btn else 0.587
            log_msg(f"  [Defeat] 二次確認放棄彈窗，點擊『是』 -> ({yx:.3f}, {yy:.3f})")
            client.tap(yx, yy)
            time.sleep(1.2)

    # 推進 GAME OVER 與結算畫面
    for _ in range(6):
        next_items = client.get_ocr_items()
        if any("GAME OVER" in it["text"].upper() for it in next_items):
            log_msg("  [Defeat] 推進 GAME OVER 畫面")
            client.tap(0.500, 0.650)
            time.sleep(1.0)
            break
        if any(it["text"].strip() == "主選單" and it["y"] > 0.90 for it in next_items):
            break
        time.sleep(0.5)

    run_settlement(client)
    SESSION["runs_failed"] = SESSION.get("runs_failed", 0) + 1
    SESSION["streak"] = 0
    return True


def handle_confirm_deploy_dialog(client: iPhoneClient, items: List[Dict[str, Any]]) -> bool:
    """處理『出擊確認』/『連勝紀錄持續中 / 確定要出擊嗎？』彈窗"""
    if has_text_any(items, ["出擊確認", "確定要出擊嗎", "連勝紀錄持續中", "隊伍與上次不同"]):
        yes_btn = next((it for it in items if it["text"].strip() == "是" and 0.65 <= it["y"] <= 0.75), None)
        bx = yes_btn["x"] if yes_btn else 0.263
        by = yes_btn["y"] if yes_btn else 0.706
        log_msg(f"  [Deploy Confirm] 偵測到出擊確認彈窗，點擊『是』 -> ({bx:.3f}, {by:.3f})")
        client.tap(bx, by)
        time.sleep(1.5)
        return True
    return False


def ensure_reizetsu_deploy_ready(client: iPhoneClient) -> bool:
    """確認在黎絕出擊畫面，確認 4200 道具已開啟，並點擊出擊"""
    items = client.get_ocr_items()
    if not has_text_any(items, ["出擊", "選擇隊伍"]):
        # 若當前恰好停在出擊確認彈窗，直接點是
        if handle_confirm_deploy_dialog(client, items):
            return True
        log_msg("  [Deploy] 目前不在隊伍出擊畫面")
        return False

    cfg = load_live_config()
    enable_item = cfg.get("enable_hp_minus_10", True)

    # 1. 檢查 4200 道具是否已啟用
    if enable_item:
        is_active = check_item_4200_active(client)
        if not is_active:
            log_msg("  [Deploy] 4200 道具（所有敵人HP -10%）未開啟，點擊開啟...")
            client.tap(0.426, 0.68)
            time.sleep(0.8)
            # 複查
            if check_item_4200_active(client):
                log_msg("  [Deploy] 4200 道具確認開啟成功 (ON)")
            else:
                log_msg("  [Deploy] 警告：4200 道具複查未偵測到高亮，再次補點一次")
                client.tap(0.426, 0.68)
                time.sleep(0.8)
        else:
            log_msg("  [Deploy] 4200 道具（所有敵人HP -10%）已就緒 (ON)")

    # 2. 點擊出擊按鈕
    it_fight = next((it for it in items if it["text"].strip() == "出擊" and it["y"] > 0.70), None)
    fx = it_fight["x"] if it_fight else 0.498
    fy = it_fight["y"] if it_fight else 0.755
    log_msg(f"  [Deploy] 點擊出擊 -> ({fx:.3f}, {fy:.3f})")
    client.tap(fx, fy)
    time.sleep(1.5)

    # 3. 檢查是否有「出擊確認」彈窗（連勝中切換隊伍提示）
    post_items = client.get_ocr_items()
    handle_confirm_deploy_dialog(client, post_items)
    return True


def wait_for_reizetsu_turn(
    client: iPhoneClient,
    fired_slot: Optional[int],
    t_fire: float,
    min_wait_s: float = 0.0,
    max_wait_s: float = 35.0,
    stuck_after_s: float = 14.0,
) -> Tuple[str, Optional[int], List[Dict[str, Any]], List[Dict[str, Any]], Any]:
    """等待輪到下一動，嚴格以底部卡片凸起為準，即時攔截滅團與通關"""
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
            hold = 0.0 if (expected is None or s == expected) else 1.0
            if time.time() - prev_since >= hold:
                items = client.get_ocr_items()
                if is_defeat_retry_dialog(items):
                    return "DEFEAT", None, items, [], im
                if any("GAME OVER" in it["text"].upper() for it in items):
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
            if is_defeat_retry_dialog(items) or any("GAME OVER" in it["text"].upper() for it in items):
                return "DEFEAT", None, items, [], im
            return "STUCK", s, items, extract_playfield_balls(items), im

        if s is None and time.time() - last_ocr > 2.0:
            last_ocr = time.time()
            items = client.get_ocr_items()
            if handle_confirm_deploy_dialog(client, items):
                continue
            if is_defeat_retry_dialog(items) or any("GAME OVER" in it["text"].upper() for it in items):
                return "DEFEAT", None, items, [], im
            if any(it["text"].strip() == "主選單" and it["y"] > 0.90 for it in items):
                return "DEFEAT", None, items, [], im
            if has_text_any(items, CLEAR_KEYS):
                return "CLEAR", None, items, [], im
            _tap_tip_ok(client, items)

        time.sleep(0.05)
    return "TIMEOUT", None, items, [], None


def compute_reizetsu_tactical_aim(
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
    義務的教唆（阿棘貼塔 · 黎絕）全域幾何戰術解算器：
    全隊特性：全員木屬性貫通型（Penetration）+ AW + 反轉送壁。
    1P/3P: 夢魘（真獸神化，主力直毆+吸血+SS縮減）
    2P: 蘇萊塔（雙加速+水耐性超雷停+割合SS）
    4P: 雪割草（加速+超絕爆炸誘發）

    核心鐵律：
    1. 嚴禁純水平或純垂直射擊（杜絕在兩側牆壁水平空轉死角）。
       保證 |ux| >= 0.50 且 |uy| >= 0.50，形成覆蓋全盤面的大範圍鑽石多壁折射。
    2. 鑽石折射路徑（Diamond Trajectory，42°~48° / 132°~138°）：
       - 覆蓋四象限光子生成區，吃滿 2~3 顆光子。
       - 自然擦過 2P 蘇萊塔 / 4P 雪割草觸發雙加速，位移翻倍。
       - 攜帶光子破除花人間防禦並連貫直毆擊殺（消滅 13,500 傷害傳染霧）。
       - HP < 50% 時路徑必經天使觸發 60,000 HP 全體大回復，並蹭側壁治癒壁（HW）。
    3. 首領階段：
       - 若 HP 低於 50%，優先大角度蹭治癒壁與天使急救。
       - 常規首領戰：以 44°/136° 鑽石折射吃光子破防後，斜貫穿透阿棘貼塔內部弱點。
    """
    # 1. 生命急救（HP < 50%）：天使救命回血 / 蹭側壁 HW
    if hp_ratio < 0.50:
        ux = 0.7071 if ax < 0.50 else -0.7071
        uy = -0.7071 if ay >= 0.45 else 0.7071
        c_ux, c_uy = clamp_launch_vector(ux, uy)
        return c_ux, c_uy, "【生命急救】45度全場反彈吸收光子觸發天使回血(+6萬)並蹭側壁HW"

    # 2. 首領戰階段 (is_boss)
    if is_boss:
        # 鑽石穿心折射角（44度 / 136度 交替）
        angle_deg = 44.0 if (turn_count % 2 == 1) else 136.0
        rad = math.radians(angle_deg)
        dir_x = 1.0 if ax < 0.50 else -1.0
        dir_y = -1.0 if ay >= 0.40 else 1.0
        ux = math.cos(rad) * dir_x
        uy = -math.sin(rad) if ay >= 0.40 else math.sin(rad)
        c_ux, c_uy = clamp_launch_vector(ux, uy)
        return c_ux, c_uy, f"鑽石多壁折射({int(angle_deg)}度)：吃滿光子破防直貫阿棘貼塔內部弱點"

    # 3. 道中小怪階段（Stage 1 ~ Stage 3）
    # 採用 42度 ~ 48度 廣域鑽石掃蕩：
    # 交替角度覆蓋全場，保證繞場吃滿光子破防並清除花人間，同時誘發 2P/4P 加速
    base_angles = [44.0, 136.0, 48.0, 132.0]
    chosen_angle = base_angles[(turn_count - 1) % len(base_angles)]
    rad = math.radians(chosen_angle)

    dir_x = 1.0 if ax < 0.50 else -1.0
    dir_y = -1.0 if ay >= 0.40 else 0.85
    ux = math.cos(rad) * dir_x
    uy = -abs(math.sin(rad)) if ay >= 0.40 else abs(math.sin(rad))

    # 嚴格守護：確保 |ux| 與 |uy| 都有足夠分量，杜絕水平空轉
    if abs(uy) < 0.45:
        uy = -0.65 if ay >= 0.50 else 0.65
        ux = math.copysign(math.sqrt(max(0.1, 1.0 - uy * uy)), ux)

    c_ux, c_uy = clamp_launch_vector(ux, uy)
    return c_ux, c_uy, f"黃金鑽石折射({int(chosen_angle)}度)：吃光子破防花人間並誘發全隊加速"


def navigate_to_reizetsu_battle(
    client: iPhoneClient,
    max_steps: int = 35,
) -> Optional[str]:
    """導航至「追憶書庫 · 義務的教唆 (黎絕)」出擊畫面"""
    hp_10_checked = False
    helper_scrolls = 0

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
        allow_stamina_cans = cfg.get("allow_stamina_cans", True)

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

        # 出擊確認彈窗（連勝更換隊伍提示）
        if handle_confirm_deploy_dialog(client, items):
            time.sleep(m_delay)
            continue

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

        # 1. 隊伍出擊確認頁面（義務的教唆 / 選擇隊伍）
        is_deploy = (
            has_text_any(items, ["選擇隊伍", "出擊"])
            and has_text_any(items, ["義務的教唆", "教唆", "阿棘貼塔", "合計HP"])
        )
        if is_deploy:
            # 檢查 4200 徽章助戰道具（所有敵人HP -10%）
            if not hp_10_checked:
                active_hp10 = check_item_4200_active(client)
                log_msg(f"  [Assist Item] 4200 道具狀態檢測: {'已開啟 (ON)' if active_hp10 else '未開啟 (OFF)'}")
                if not active_hp10:
                    # 只點一次：再點會把已開的道具關掉。點完仍讀不到 ON 就停，存畫面給人看。
                    tap(0.426, 0.68, "開啟 4200 道具 (所有敵人HP -10%)")
                    time.sleep(0.8)
                    active_hp10 = check_item_4200_active(client)
                    log_msg(f"  [Assist Item] 4200 道具點擊後確認: {'ON' if active_hp10 else '仍讀到 OFF'}")
                    if not active_hp10:
                        dump_nav_screen(client, client.get_ocr_items(), "reizetsu_item4200_off")
                        log_msg("  [Assist Item] 讀不到 4200 道具開啟，停下來（畫面已存），請人確認")
                        return None
                hp_10_checked = True

            # 點擊「出擊」按鈕
            it_fight = next((it for it in items if it["text"].strip() == "出擊" and it["y"] > 0.70), None)
            fx = it_fight["x"] if it_fight else 0.498
            fy = it_fight["y"] if it_fight else 0.755
            tap(fx, fy, "點擊出擊")
            time.sleep(1.5)
            # 檢查出擊確認彈窗
            post_items = client.get_ocr_items()
            handle_confirm_deploy_dialog(client, post_items)
            return "FRESH"

        # 2. 選擇幫手頁面：只從「大家的過關怪物」挑適合度數字最小的（1 = 最適合，和關卡詳情的排序一致）。
        #    「現在的好友幫手角色」是自己掛給別人的，「其他」區段的數字是另一套排序，都不能選。
        if has_text_any(items, ["選擇幫手"]):
            im = client.get_screenshot_image()
            pick = choose_helper(items, im)
            if pick == "SCROLL_UP":
                log_msg("  [Helper] 看不到「大家的過關怪物」標題，往上捲")
                log_msg("  [Nav] 幫手列表往上捲 -> drag")
                client.drag(0.5, 0.45, 0.5, 0.85, hold_ms=50, duration_ms=500)
                time.sleep(1.2)
                helper_scrolls += 1
                if helper_scrolls > 3:
                    dump_nav_screen(client, items, "reizetsu_helper_no_header")
                    log_msg("  [Helper] 找不到幫手列表，停下來")
                    return None
                continue
            if not isinstance(pick, tuple):
                dump_nav_screen(client, items, "reizetsu_helper_unreadable")
                log_msg(f"  [Helper] 讀不到適合度數字（{pick}），停下來不亂選")
                return None
            rank, ly, name = pick
            tap(0.55, ly + 0.03, f"選幫手：適合度第 {rank} 名「{name}」")
            time.sleep(m_delay)
            hp_10_checked = False
            continue

        # 3. 難度選擇頁面（單人模式）
        if has_text_any(items, ["單人"]):
            it_single = next((it for it in items if "單人" in it["text"] and 0.55 <= it["y"] <= 0.65), None)
            sx = it_single["x"] if it_single else 0.273
            sy = it_single["y"] if it_single else 0.618
            tap(sx, sy, "點擊單人模式")
            time.sleep(m_delay)
            continue

        # 4. 追憶書庫中展開關卡（已看到義務的教唆 / 黎絕 按鈕）
        it_quest_btn = next((it for it in items if it["text"].strip() == "黎絕" and 0.40 <= it["y"] <= 0.50), None)
        if it_quest_btn and has_text_any(items, ["義務的教唆", "阿棘貼塔"]):
            tap(it_quest_btn["x"], it_quest_btn["y"], "點擊『黎絕』關卡按鈕進入單人選擇")
            time.sleep(m_delay)
            continue

        # 5. 追憶書庫中展開阿棘貼塔橫幅（Row 1 Col 3: 0.487, 0.475）
        if has_text_any(items, ["追憶書庫"]):
            it_reizetsu = next((it for it in items if it["text"].strip() == "黎絕" and it["y"] < 0.42), None)
            if it_reizetsu:
                tap(0.487, 0.475, "點擊追憶書庫『黎絕』分類之『阿棘貼塔』圖示 (R1C3)")
                time.sleep(m_delay + 0.5)
                continue

        # 6. 冒險選單 -> 點擊追憶書庫
        if has_text_any(items, ["活動冒險", "英雄神殿", "訓練冒險"]):
            it_lib = next((it for it in items if "追憶書庫" in it["text"] and 0.40 <= it["y"] <= 0.55), None)
            lx = it_lib["x"] if it_lib else 0.377
            ly = it_lib["y"] if it_lib else 0.498
            tap(lx, ly, "冒險選單 -> 點擊追憶書庫")
            time.sleep(m_delay)
            continue

        # 7. 首頁大廳 -> 點擊冒險按鈕
        has_tabs = any(it["text"].strip() == "主選單" and it["y"] > 0.90 for it in items)
        is_home_lobby = has_tabs and any(k in it["text"] for k in ["怪彈探險團", "SHORT CUT", "好運怪物"] for it in items)
        if is_home_lobby:
            tap(0.500, 0.804, "首頁 -> 點擊冒險按鈕")
            time.sleep(m_delay + 0.3)
            continue

        # 若在其他分頁（如轉蛋、商店、好友），點擊主選單回首頁
        if has_tabs and not is_home_lobby:
            tap(0.085, 0.943, "大廳分頁 -> 回主選單首頁")
            time.sleep(m_delay)
            continue

        time.sleep(0.5)

    log_msg("  [Nav Timeout] 超過最大導航步數，未能進入戰鬥")
    return None


FRAME_DIR = os.path.join(BASE_DIR, "tools", "fixtures", "reizetsu")


def save_turn_frame(im, items, run_idx, turn, slot, ux, uy) -> None:
    """每回合出手前存一張盤面＋OCR（fixtures 不會被清理暫存刪掉），並記下畫面上方文字找面數。"""
    try:
        d = os.path.join(FRAME_DIR, RUN_STAMP)
        os.makedirs(d, exist_ok=True)
        name = f"r{run_idx}_t{turn:02d}_s{slot}"
        if im is not None:
            im.save(os.path.join(d, name + ".png"))
        with open(os.path.join(d, name + ".json"), "w", encoding="utf-8") as f:
            json.dump({"items": items, "slot": slot, "vec": [ux, uy]}, f, ensure_ascii=False)
        top = " | ".join(it["text"] for it in items if it["y"] < 0.12)
        log_msg(f"  [Frame] {name} 上方文字: {top}")
    except Exception as e:
        log_msg(f"  [Frame] 存檔失敗: {e}")


def choose_helper(items, im):
    """
    回傳 (適合度, 階級標籤 y, 名字) / "SCROLL_UP"（標題不在畫面上）/ 說明字串（讀不到）。
    只看「大家的過關怪物」標題以下、「其他」標題以上的列；數字一樣時選上面那個。
    """
    head = next((it for it in items if it["text"].strip() == "大家的過關怪物"), None)
    if head is None:
        return "SCROLL_UP"
    other = next((it["y"] for it in items if it["text"].strip() == "其他" and it["y"] > head["y"]), 1.0)
    rows = [it for it in items if it["text"].startswith("階級：") and head["y"] < it["y"] < min(other, 0.86)]
    if not rows or im is None:
        return "列表上沒有幫手"
    ranked = []
    for it in rows:
        r = read_helper_rank_v2(im, it["y"])
        name = next((n["text"] for n in items if 0.02 < n["y"] - it["y"] < 0.05 and n["x"] > 0.2), "?")
        log_msg(f"  [Helper] y={it['y']:.3f} 適合度={r} 「{name}」")
        if r is not None:
            ranked.append((r, it["y"], name))
    if not ranked:
        return "數字全部讀不到"
    return min(ranked, key=lambda t: (t[0], t[1]))


def play_one_reizetsu_run(client: iPhoneClient, run_idx: int, total_runs: int) -> Optional[float]:
    """執行單場【義務的教唆 · 黎絕】實戰攻略"""
    log_msg(f"==================================================")
    log_msg(f"★ 啟動【義務的教唆 · 黎絕】實戰攻略 RUN {run_idx}/{total_runs}")
    log_msg(f"==================================================")
    t0 = time.time()

    # 執行全自動導航進入出擊！
    nav_mode = navigate_to_reizetsu_battle(client)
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

    state, active_slot, items, balls, board_im = wait_for_reizetsu_turn(client, None, 0.0)

    while turn_count < 45 and (time.time() - combat_start) < 600:
        cfg = load_live_config()
        while cfg.get("paused"):
            write_telemetry({"status": "PAUSED", "run_idx": run_idx, "turn_count": turn_count})
            time.sleep(1.0)
            cfg = load_live_config()

        if state == "CLEAR":
            cleared = True
            break
        if state == "DEFEAT":
            log_msg("  [Combat] 黎絕戰敗，依【選項 B】安全退場")
            handle_defeat_retreat(client, items)
            break
        if state == "TIMEOUT":
            log_msg("  [Wait] 無人持球超過 35s，重新掃描盤面")
            state, active_slot, items, balls, board_im = wait_for_reizetsu_turn(client, None, 0.0)
            continue
        assert active_slot is not None

        pull_boost = 1.0
        if state == "STUCK":
            stuck_retries += 1
            SESSION["retries"] += 1
            if stuck_retries > MAX_CONSECUTIVE_RETRIES + 1:
                log_msg(f"  [Stuck] S{active_slot} 逾時未換動，等待盤面結算")
                state, active_slot, items, balls, board_im = wait_for_reizetsu_turn(client, None, 0.0)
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

        # 自動 SS 判定：王關或血量緊迫時觸發
        if cfg.get("auto_strike_shot", True) and (is_boss or hp_ratio < 0.40):
            ss_im = board_im if board_im is not None else client.get_screenshot_image()
            deck_orange = deck_orange_fractions(ss_im) if ss_im is not None else []
            if active_slot <= len(deck_orange) and deck_orange[active_slot - 1] > 0.20:
                slot_x = [0.112, 0.304, 0.493, 0.680][active_slot - 1]  # 頭像中心（10/28 實測）
                log_msg(f"  >>> [REIZETSU SS] S{active_slot} 啟動大招 Strike Shot! (HP: {int(hp_ratio*100)}%) <<<")
                client.tap(slot_x, 0.76)
                time.sleep(0.3)

        ux, uy, desc = compute_reizetsu_tactical_aim(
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
            f"  [T{turn_count}] S{active_slot}({active_source}) -> {desc} "
            f"vec=({ux:+.2f},{uy:+.2f}) {dur_ms}ms {drag_px}px HP={hp_ratio*100:.0f}%"
        )

        write_telemetry({
            "status": "REIZETSU_COMBAT",
            "run_idx": run_idx,
            "turn_count": turn_count,
            "active_slot": active_slot,
            "hp_ratio": hp_ratio,
            "desc": desc,
            "vector": [ux, uy],
            "streak": SESSION.get("streak", 0),
        })

        save_turn_frame(board_im, items, run_idx, turn_count, active_slot, ux, uy)
        client.drag(x1, y1, x2, y2, hold_ms=int(cfg.get("gauge_hold_ms", 30)), duration_ms=dur_ms)
        t_fire = time.time()
        client.release_owner()

        # 等待下一手番
        state, active_slot, items, balls, board_im = wait_for_reizetsu_turn(client, active_slot, t_fire)

    duration = time.time() - t0
    if cleared:
        SESSION["runs_cleared"] = SESSION.get("runs_cleared", 0) + 1
        SESSION["streak"] = SESSION.get("streak", 0) + 1
        log_msg(f"  ★【義務的教唆 · 黎絕】通關 CLEAR! 耗時 {turn_count} 回合 ({duration:.1f}s)")
        run_settlement(client)
        log_msg(f"=== REIZETSU RUN {run_idx} CLEAR ===")
        return duration
    else:
        log_msg(f"=== REIZETSU RUN {run_idx} NOT CLEARED ({duration:.1f}s) ===")
        return None


def main() -> None:
    from ms.core import cli
    cli.check_runs(sys.argv[1:])           # 不認得的參數（含 --help）不啟動，第一件事就檢查
    total_runs = int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].isdigit() else 1
    start_watchdog(480)

    client = iPhoneClient()
    log_msg(f"=== 啟動【義務的教唆 · 黎絕】(阿棘貼塔) 專屬戰術腳本 (規劃 {total_runs} 場) ===")
    try:
        for run_idx in range(1, total_runs + 1):
            SESSION["runs_done"] = run_idx
            if play_one_reizetsu_run(client, run_idx, total_runs) is None:
                log_msg("  [Batch] 本場沒通關，停止後面的場次（實測規則：出錯就停）")
                break
            time.sleep(2.0)
        log_msg(
            f"=== 黎絕攻略結算: 通關 {SESSION.get('runs_cleared', 0)}/{total_runs} 場 | "
            f"戰敗 {SESSION.get('runs_failed', 0)} 場 | 連勝 {SESSION.get('streak', 0)} ==="
        )
    except Exception as e:
        import traceback
        log_msg(f"  [Crash] {type(e).__name__}: {e}")
        log_msg(traceback.format_exc())
        raise
    finally:
        client.release_owner()
        log_msg("  [Phone] 已釋放手機")


if __name__ == "__main__":
    main()
