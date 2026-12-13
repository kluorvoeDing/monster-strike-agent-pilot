#!/usr/bin/env python3
"""
Monster Strike - 爆絕關卡【擊出重重連招的盤遊鬥技場】(法伊特 / Fight) 自動化攻略腳本
farm_fight.py

專為爆絕「法伊特」設計的獨立戰術攻略腳本，嚴格保留 Claude 的 farm_373.py 範本與架構。
核心特性：
1. 能量容器 (Energy Container) 與內部弱點 Waypoint 折射導向。
2. 隊伍角色定位：
   - Slot 1: 父親大人 (運極99，水・貫通，滿血增傷清場)
   - Slot 2: 江戶川柯南 (水・貫通，超AW+反魔法陣+火殺+對右M，滅王主力，自帶延遲/回血牆SS)
   - Slot 3: 童子切安綱 (水・貫通，超速度型，超AW+V殺手M+火殺，高速多重折返吃容器)
   - Slot 4: 浮動幫手 (優先選取水・貫・AW+反魔法陣適正角，避免拖累戰局)
3. 爆絕無心關卡生存機制：血量危急時偵測並優先撞擊天使觸發回復氣泡。
4. 零寶珠保護政策 (Zero-Orb Policy)：嚴禁使用寶珠接關或回復體力，僅允許體力罐。
5. iPhone 控制鎖即時釋放與即時 Telemetry 寫入（完整相容 web_console.py）。
"""

import json
from PIL import Image
import math
import os
import re
import signal
import sys
import time
import traceback
from typing import Any, Dict, List, Optional, Tuple

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from ms_pilot.core.client import iPhoneClient
from ms_pilot.core.vision import (
    active_deck_slot,
    detect_black_holes,
    detect_energy_blocks,
    check_chest_2100_active,
    deck_orange_fractions,
    estimate_hp_ratio,
    has_text_any,
    parse_current_luck,
    parse_banner_luck,
    read_helper_rank,
    read_helper_rank_v2,
    detect_pedestals,
    detect_enemies,
)
from ms_pilot.core.physics import (
    simulate_path,
    obstacle_rects_px,
    plan_safe_shot,
    plan_shot_options,
    plan_energy_combos,
    pick_distinct,
    clamp_launch_vector,
    extract_playfield_balls,
    solve_2d_wall_bounce,
    vector_to_slingshot_drag,
)
from ms_pilot.modes.fast_farm import handle_stamina_recovery, is_stamina_dialog

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STAGE_CONFIG_PATH = os.path.join(BASE_DIR, "stages", "fight.json")
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")
TELEMETRY_PATH = os.path.join(BASE_DIR, "telemetry.json")
LOG_PATH = os.path.join(BASE_DIR, "farm.log")
LATEST_BOARD_IMG = os.path.join(BASE_DIR, ".debug_captures", "latest_board.png")
AVATARS_DIR = os.path.join(BASE_DIR, ".debug_captures", "avatars")
# OCR reads the "1st/2nd" tag, which sits ~0.027 above the ball centre.
LABEL_TO_BALL_Y = 0.027
FIGHT_CAPTURES_DIR = os.path.join(BASE_DIR, ".debug_captures", "fight")
SHOTS_DIR = os.path.join(BASE_DIR, ".debug_captures", "shots")
SHOTS_LOG = os.path.join(SHOTS_DIR, "shots.jsonl")

SCREEN_W, SCREEN_H = 552, 1200
LOG_MAX_BYTES = 512 * 1024
MAX_CONSECUTIVE_RETRIES = 2

CLEAR_KEYS = [
    "特別獎勵", "過關獎勵", "速度獎勵", "運氣獎勵", "破關情報", "STAGE CLEAR",
    "獲得徽章", "新紀錄", "無接關"
]
BLOCK_KEYS = ["連線中", "行動裝置拿到訊號", "讀取中"]

# 預設爆絕法伊特設定
DEFAULT_FIGHT_CONFIG: Dict[str, Any] = {
    "quest_name": "擊出重重連招的盤遊鬥技場 · 爆絕",
    "quest_keywords": ["擊出重重連招", "盤遊鬥技場", "法伊特", "連續技"],
    "tab": "絕級",
    "difficulty": "爆絕",
    "priority_target_slot": 2,  # 柯南為滅王首選
    "gauge_hold_ms": 30,
    "pull_length": 0.20,
    "post_shot_wait_s": 2.2,
    "menu_tap_delay_s": 0.5,
    "settlement_tap_delay_s": 0.3,
    "slot_duration_ms": {"1": 150, "2": 150, "3": 150, "4": 150},
    "enable_extra_chest": True,
    "allow_stamina_cans": True,
    "auto_strike_shot": True,
    "pull_mode": "equal_px",
    "board_capture": True,
    "paused": False,
    "helper_preferences": ["查理曼", "鈴蘭", "童子切", "柯南", "水・貫通"],
}

RECENT_LOGS: List[str] = []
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


def log_msg(msg: str) -> None:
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


def load_fight_config() -> Dict[str, Any]:
    """載入 stages/fight.json 並與 live config.json 融合，確保即時控制台參數生效"""
    merged = DEFAULT_FIGHT_CONFIG.copy()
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
                # 僅覆蓋使用者可調參數
                # slot_duration_ms / priority_target_slot are tuned live in the console
                # (config.json); they must win over the preset or gauge timing never applies.
                for k in ["slot_duration_ms", "priority_target_slot", "team_slots",
                          "gauge_hold_ms", "pull_length", "post_shot_wait_s",
                          "menu_tap_delay_s", "settlement_tap_delay_s",
                          "enable_extra_chest", "allow_stamina_cans", "auto_strike_shot",
                          "pull_mode", "board_capture", "paused",
                          "helper_debug_stop", "allow_helper_refresh", "helper_top_n",
                          "record_shots", "solid_pedestals", "watchdog_s", "semi_timeout_s"]:
                    if k in live_data:
                        merged[k] = live_data[k]
        except Exception as e:
            print(f"  [Live Config Warn] {e}")
    return merged


def write_telemetry(payload: Dict[str, Any]) -> None:
    try:
        payload["timestamp"] = time.time()
        payload["pid"] = os.getpid()
        payload["stage"] = "fight"
        payload["stage_name"] = "擊出重重連招的盤遊鬥技場"
        payload["session"] = SESSION
        payload["recent_logs"] = RECENT_LOGS[-30:]
        tmp_path = TELEMETRY_PATH + ".tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        os.replace(tmp_path, TELEMETRY_PATH)
    except Exception:
        pass
    # Watchdog progress: only a new run or a new turn counts (popup loops keep writing
    # telemetry, so "something was written" is not progress).
    # Monotonic: a higher run, or a higher turn in the same run. Writes that leave a
    # field out (None) never count, so a loop between two screens can't reset it.
    r, tc = payload.get("run_idx"), payload.get("turn_count")
    last_r, last_t = WATCHDOG["key"] or (0, 0)
    tc = tc if isinstance(tc, int) else 0
    if isinstance(r, int) and r > last_r:
        WATCHDOG["key"], WATCHDOG["t"] = (r, tc), time.time()
    elif r == last_r and tc > last_t:
        WATCHDOG["key"], WATCHDOG["t"] = (r, tc), time.time()
    elif payload.get("status") in ("AWAIT_CHOICE", "PAUSED"):
        WATCHDOG["t"] = time.time()


# ---------------------------------------------------------------------------
# Semi-auto mode: the console writes control.json {"mode": "auto"|"semi"} and
# choice.json {"shot_id", "idx"}. Both are re-read every turn, so the mode can be
# switched in the middle of a run.
# ---------------------------------------------------------------------------
CONTROL_PATH = os.path.join(BASE_DIR, "control.json")
CHOICE_PATH = os.path.join(BASE_DIR, "choice.json")


def read_control() -> Dict[str, Any]:
    try:
        with open(CONTROL_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def await_player_choice(shot_id: str, n: int, timeout_s: float) -> Tuple[int, str]:
    """Wait for the console to pick a route. Returns (index, how). Falls back to 0."""
    t_end = time.time() + timeout_s
    while time.time() < t_end:
        WATCHDOG["t"] = time.time()
        try:
            with open(CHOICE_PATH, "r", encoding="utf-8") as f:
                ch = json.load(f)
            if ch.get("shot_id") == shot_id:
                os.remove(CHOICE_PATH)
                idx = int(ch.get("idx", 0))
                return (idx if 0 <= idx < n else 0), "player"
        except FileNotFoundError:
            pass
        except Exception:
            pass
        if read_control().get("mode", "auto") != "semi":
            return 0, "switched to auto"
        time.sleep(0.15)
    return 0, "timeout"


# ---------------------------------------------------------------------------
# Watchdog: stops the script when no new run/turn happens for `watchdog_s`.
# ---------------------------------------------------------------------------
WATCHDOG: Dict[str, Any] = {"key": None, "t": time.time()}


def start_watchdog(limit_s: float) -> None:
    import threading

    def loop() -> None:
        while True:
            time.sleep(5)
            idle = time.time() - WATCHDOG["t"]
            if idle < limit_s:
                continue
            log_msg(f"  [Watchdog] {idle:.0f}s 沒有新回合或新場次，判定空轉，停止腳本")
            try:
                write_telemetry({"status": "WATCHDOG", "error": f"空轉 {idle:.0f}s，已自動停止"})
            except Exception:
                pass
            os.kill(os.getpid(), signal.SIGTERM)
            # SIGTERM only lands when the main thread gets control back; a hung phone
            # call would block it, so release the phone ourselves and exit hard.
            time.sleep(20)
            try:
                with iPhoneClient() as c2:
                    c2.release_owner()
            except Exception:
                pass
            log_msg("  [Watchdog] 主執行緒沒有回應，強制結束")
            os._exit(3)

    threading.Thread(target=loop, daemon=True).start()


def save_image_atomic(im: Any, target_path: str) -> None:
    os.makedirs(os.path.dirname(target_path), exist_ok=True)
    tmp_path = target_path + ".tmp.png"
    im.save(tmp_path, format="PNG")
    os.replace(tmp_path, target_path)


def refresh_team_avatars_from_deploy_screen(client: iPhoneClient) -> None:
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


def launch_drag(
    ux: float,
    uy: float,
    pull_len: float,
    mode: str = "equal_px",
    anchor: Tuple[float, float] = (0.50, 0.45),
) -> Tuple[float, float, float, float]:
    """等距拉彈反向計算，確保拉射方向與發射目標向量完全一致"""
    if mode != "equal_px":
        return vector_to_slingshot_drag(ux, uy, anchor=anchor, pull_len=pull_len)
    px, py = ux * SCREEN_W, uy * SCREEN_H
    n = math.hypot(px, py) or 1.0
    dist_px = pull_len * SCREEN_H
    dx, dy = dist_px * px / n / SCREEN_W, dist_px * py / n / SCREEN_H
    ax, ay = anchor
    scale = 1.0
    for a, d in ((ax, dx), (ay, dy)):
        end = a - d
        if end < 0.06:
            scale = min(scale, (a - 0.06) / d)
        elif end > 0.94:
            scale = min(scale, (a - 0.94) / d)
    return ax, ay, ax - dx * scale, ay - dy * scale


def _positions(balls: List[Dict[str, Any]]) -> Dict[int, Tuple[float, float]]:
    return {b["slot"]: (b["x"], b["y"]) for b in balls if b.get("slot") in (1, 2, 3, 4)}


def _tap_tip_ok(client: iPhoneClient, items: List[Dict[str, Any]]) -> bool:
    tip_ok = next((it for it in items if it["text"] == "OK" and 0.45 <= it["y"] <= 0.70), None)
    if tip_ok:
        client.tap(tip_ok["x"], tip_ok["y"])
        time.sleep(0.3)
        return True
    return False


def _portrait_hist(im: Any) -> List[float]:
    """64-bin colour histogram of a portrait's inner area (ignores frame and badges)."""
    w, h = im.size
    im = im.convert("RGB").crop((int(w * .2), int(h * .12), int(w * .85), int(h * .8))).resize((40, 40))
    hist = [0] * 64
    px = im.load()
    for x in range(40):
        for y in range(40):
            r, g, b = px[x, y]
            hist[(r // 64) * 16 + (g // 64) * 4 + b // 64] += 1
    return [v / 1600 for v in hist]


def _hist_sim(a: List[float], b: List[float]) -> float:
    return sum(min(x, y) for x, y in zip(a, b))


def _helper_entries(items: List[Dict[str, Any]]) -> List[float]:
    """Centre y of each visible helper entry. Entries reaching the bottom nav bar
    (商店 / 轉蛋 at y≈0.94) are skipped so a tap can never land there."""
    return [it["y"] + 0.045 for it in items
            if it["text"].startswith("階級") and it["x"] < 0.45 and 0.40 <= it["y"] <= 0.80]


def _refresh_helpers_with_can(client: iPhoneClient) -> bool:
    """
    Spend one 幫手罐 on 「再次使用幫手」, which makes every helper used before
    selectable again. The dialog offers 觀看廣告 / 幫手罐 / 關閉 (measured 2026-10-26).
    Anything mentioning orbs or purchases closes the dialog untouched.
    """
    client.tap(0.60, 0.187)
    time.sleep(0.8)
    items = client.get_ocr_items()
    if not has_text_any(items, ["再次使用幫手"]):
        log_msg("  [Helper] 再次使用幫手 對話框沒出現，略過")
        return False
    if has_text_any(items, ["寶石", "鑽石", "購買", "付款"]):
        log_msg("  [Helper] 對話框出現寶石/購買字樣，不動作，關閉")
        close = next((it for it in items if it["text"].strip() == "關閉" and it["y"] > 0.6), None)
        if close:
            client.tap(close["x"], close["y"])
        return False
    can = next((it for it in items if it["text"].strip() == "幫手罐" and 0.6 <= it["y"] <= 0.8), None)
    if not can:
        log_msg(f"  [Helper] 找不到「幫手罐」按鈕，略過: {' | '.join(it['text'] for it in items if 0.25 < it['y'] < 0.8)[:160]}")
        im = client.get_screenshot_image()
        if im:
            save_image_atomic(im, os.path.join(BASE_DIR, ".debug_captures", "helper_refresh_dialog.png"))
        close = next((it for it in items if it["text"].strip() in ("關閉", "OK") and 0.5 < it["y"] < 0.85), None)
        if close:
            client.tap(close["x"], close["y"])
            time.sleep(0.5)
        return False
    client.tap(can["x"], can["y"])
    time.sleep(1.2)
    SESSION["helper_cans"] = SESSION.get("helper_cans", 0) + 1
    log_msg(f"  [Helper] 使用幫手罐重置幫手 (本次累計 {SESSION['helper_cans']} 罐)")
    return True


def select_best_helper(client: iPhoneClient, items: List[Dict[str, Any]], prefs: List[str]) -> bool:
    """
    The 「大家的過關怪物」 list is sorted by 適合度 rank (small number left of each
    portrait, 1 = best). Used helpers drop off the list, so after a few runs the
    top entries are rank 7+.
    Rule: take a rank <= helper_top_n entry (preferring the helper_ref portrait,
    久遠); if none is on screen, spend one 幫手罐 to reset and look again;
    otherwise take the first entry.
    """
    cfg = load_fight_config()
    top_n = int(cfg.get("helper_top_n", 5))
    allow_refresh = bool(cfg.get("allow_helper_refresh", True))
    cfg_ref = cfg.get("helper_ref")
    ref_path = os.path.join(BASE_DIR, cfg_ref) if cfg_ref else os.path.join(AVATARS_DIR, "slot_4.png")
    ref = _portrait_hist(Image.open(ref_path)) if os.path.isfile(ref_path) else None

    # Ranks only make sense from the top of the list (best first).
    for _ in range(10):
        if has_text_any(items, ["大家的過關怪物"]):
            break
        client.drag(0.50, 0.42, 0.50, 0.88, hold_ms=40, duration_ms=250)
        time.sleep(0.5)
        items = client.get_ocr_items()

    for attempt in range(2):
        if attempt:
            items = client.get_ocr_items()
        im = client.get_screenshot_image()
        if im is None:
            break
        W, H = im.size
        entries = _helper_entries(items)
        ranked = [(read_helper_rank_v2(im, cy - 0.045), cy) for cy in entries]
        log_msg(f"  [Helper] 適合度排名: {[r for r, _ in ranked]}")
        top = [(r, cy) for r, cy in ranked if r is not None and r <= top_n]
        if top:
            pick = top[0]
            if ref is not None:
                for r, cy in top:
                    crop = im.crop((int(0.05 * W), int((cy - 0.04) * H), int(0.19 * W), int((cy + 0.04) * H)))
                    if _hist_sim(_portrait_hist(crop), ref) >= 0.75:
                        pick = (r, cy)
                        break
            log_msg(f"  [Helper] 選適合度第 {pick[0]} 名 (y={pick[1]:.2f})")
            client.tap(0.50, pick[1])
            return True
        if attempt == 0 and allow_refresh and _refresh_helpers_with_can(client):
            # The list reloads at the top; read it again.
            continue
        break

    entries = _helper_entries(client.get_ocr_items())
    if entries:
        log_msg(f"  [Helper] 前 {top_n} 名都不在，改選第一位 (y={entries[0]:.2f})")
        client.tap(0.50, entries[0])
        return True
    log_msg("  [Helper] 畫面上找不到任何幫手欄位")
    return False


TAB_BAR_LABELS = ("怪物", "商店", "轉蛋", "好友", "彈珠好手", "主選單")
DANGER_WORDS = ["轉蛋", "購買", "寶珠", "付款", "抽", "商店"]


def quest_button_xy(items: List[Dict[str, Any]]) -> Tuple[float, float]:
    """Centre of the big 冒險 button on the home screen (verified at y≈0.786)."""
    it = next((i for i in items if i["text"].strip() == "冒險" and 0.70 <= i["y"] <= 0.86
               and abs(i["x"] - 0.5) < 0.12), None)
    return (it["x"], it["y"]) if it else (0.50, 0.786)


def block_charges_from_ocr(blocks: List[Tuple[float, float, float]],
                           items: List[Dict[str, Any]]) -> List[Optional[int]]:
    """
    The number printed on each energy block (how many energies it gives this shot), read
    from this turn's OCR: a lone digit 1-4 inside the block's square. None = not read
    (the planner then assumes 2).
    """
    out: List[Optional[int]] = []
    for bx, by, br in blocks:
        hy = br * SCREEN_W / SCREEN_H
        d = next((it for it in items or [] if it["text"].strip() in ("1", "2", "3", "4", "I", "l")
                  and abs(it["x"] - bx) <= br and abs(it["y"] - by) <= hy * 1.1), None)
        out.append(None if d is None else (1 if d["text"].strip() in ("I", "l") else int(d["text"].strip())))
    return out


def dump_nav_unknown(client: iPhoneClient, items: List[Dict[str, Any]]) -> None:
    """Save the screen the navigator could not recognise, so the rule can be added later."""
    try:
        d = os.path.join(BASE_DIR, ".debug_captures")
        im = client.get_screenshot_image()
        if im:
            save_image_atomic(im, os.path.join(d, "nav_unknown.png"))
        with open(os.path.join(d, "nav_unknown.json"), "w") as f:
            json.dump(items, f, ensure_ascii=False)
        log_msg("  [Nav ?] 認不出這個畫面，已存 nav_unknown.png/json")
    except Exception:
        pass


def navigate_to_fight_battle(
    client: iPhoneClient,
    max_steps: int = 40,
) -> Optional[str]:
    """導航至爆絕【擊出重重連招的盤遊鬥技場】出擊畫面"""
    chest_checked = False
    tab_clicked = False   # tap the tab once, then scroll; re-tapping it never reveals the banner
    scroll_attempts = 0
    last_sig: Tuple[str, ...] = ()
    repeat = 0
    unknown_streak = 0
    last_unknown = -9
    home_tapped_at = -9

    for step in range(max_steps):
        cfg = load_fight_config()
        while cfg.get("paused"):
            write_telemetry({"status": "PAUSED"})
            time.sleep(1.0)
            cfg = load_fight_config()

        m_delay = float(cfg.get("menu_tap_delay_s", 0.5))
        quest_keywords = cfg.get("quest_keywords", DEFAULT_FIGHT_CONFIG["quest_keywords"])
        allow_stamina_cans = cfg.get("allow_stamina_cans", True)
        enable_extra_chest = cfg.get("enable_extra_chest", True)
        target_tab = cfg.get("tab", "絕級")
        difficulty = cfg.get("difficulty", "爆絕")

        items = client.get_ocr_items()
        write_telemetry({"status": "NAV", "nav_step": step + 1})

        sig = tuple(sorted(it["text"] for it in items if 0.15 < it["y"] < 0.88))[:25]
        repeat = repeat + 1 if (sig == last_sig and len(sig) >= 4) else 0
        last_sig = sig
        if repeat >= 6:
            try:
                im = client.get_screenshot_image()
                if im:
                    save_image_atomic(im, os.path.join(BASE_DIR, ".debug_captures", "nav_stuck.png"))
            except Exception:
                pass
            log_msg(f"  [Nav Stuck] 畫面停滯 {repeat + 1} 次: {' | '.join(sig[:8])}")
            return None

        # 戰鬥中偵測
        it_battle = next((it for it in items if it["text"].startswith("BATTLE") and it["y"] > 0.80), None)
        if it_battle:
            log_msg(f"  [Battle Active] 戰鬥已進行中 step={step}")
            return "RESUMED" if step == 0 else "FRESH"

        # 關卡詳情彈窗關閉
        if has_text_any(items, ["關卡詳情", "關卡情報"]):
            ok = next((it for it in items if it["text"].strip() == "OK" and it["y"] > 0.75), None)
            log_msg(f"  [Nav {step+1}] 關閉關卡情報彈窗")
            client.tap(ok["x"] if ok else 0.5, ok["y"] if ok else 0.837)
            time.sleep(m_delay)
            continue

        # 體力不足對話框處理（嚴禁寶珠！）
        if is_stamina_dialog(items):
            if handle_stamina_recovery(client, items, allow_stamina_cans):
                continue
            log_msg("  [Stamina] 體力不足且未開啟/無體力罐，停止出擊")
            return None

        # Announcement popups (e.g. 「帕茲露降臨！！ 快從活動冒險挑戰吧」) carry words like
        # 活動冒險 that would match menu rules below; close them first via their OK.
        popup_ok = next((it for it in items if it["text"].strip() == "OK" and 0.50 <= it["y"] <= 0.80), None)
        if popup_ok is None and has_text_any(items, ["公告"]):
            # Full-height 公告 sheets put OK near the bottom. OK only closes the notice.
            popup_ok = next((it for it in items if it["text"].strip() == "OK" and 0.80 < it["y"] <= 0.90), None)
        if popup_ok and not any(it["text"].strip() == "出擊" for it in items):
            log_msg(f"  [Nav {step+1}] 關閉公告彈窗 ({popup_ok['x']:.2f}, {popup_ok['y']:.2f})")
            client.tap(popup_ok["x"], popup_ok["y"])
            time.sleep(m_delay)
            continue

        # 再挑戰 / 再次出擊
        it_retry = next(
            (it for it in items if any(k in it["text"] for k in ["再挑戰", "相同隊伍", "再次出擊"])),
            None,
        )
        if it_retry:
            log_msg(f"  [Nav {step+1}] 快速再挑戰")
            client.tap(it_retry["x"], it_retry["y"])
            time.sleep(m_delay + 0.3)
            continue

        # 徽章不足: the 寶箱+2 item (2100 徽章) can no longer be afforded. Close the notice
        # and stop trying it for the rest of this session.
        if has_text_any(items, ["徽章不足"]):
            ok = next((it for it in items if it["text"].strip() == "OK"), None)
            log_msg(f"  [Assist Item] 徽章不足，本次批次停用寶箱+2")
            SESSION["no_medals"] = True
            client.tap(ok["x"] if ok else 0.5, ok["y"] if ok else 0.615)
            time.sleep(m_delay)
            continue

        # 出擊畫面
        it_deploy = next((it for it in items if it["text"].strip() == "出擊" and 0.58 <= it["y"] <= 0.82), None)
        if it_deploy:
            if enable_extra_chest and not chest_checked and not SESSION.get("no_medals"):
                if not check_chest_2100_active(client):
                    log_msg("  [Assist Item] 寶箱+2 未開啟，點擊開啟")
                    client.tap(0.136, 0.677)
                    time.sleep(m_delay)
                    on = check_chest_2100_active(client)
                    log_msg(f"  [Assist Item] 寶箱+2 狀態: {'ON' if on else 'OFF'}")
                else:
                    log_msg("  [Assist Item] 寶箱+2 已處於開啟狀態")
                chest_checked = True
            refresh_team_avatars_from_deploy_screen(client)
            log_msg(f"  [Nav {step+1}] 點擊出擊")
            client.tap(it_deploy["x"], it_deploy["y"])
            time.sleep(m_delay + 1.0)
            continue

        # 選擇幫手畫面
        if has_text_any(items, ["選擇幫手", "好友幫手角色", "大家的過關怪物"]):
            log_msg(f"  [Nav {step+1}] 進入幫手選擇")
            if cfg.get("helper_debug_stop"):
                im = client.get_screenshot_image()
                if im:
                    save_image_atomic(im, os.path.join(BASE_DIR, ".debug_captures", "helper_screen.png"))
                with open(os.path.join(BASE_DIR, ".debug_captures", "helper_screen.json"), "w") as f:
                    json.dump(items, f, ensure_ascii=False)
                log_msg("  [Helper] helper_debug_stop: 已存畫面，停在幫手畫面")
                return None
            prefs = cfg.get("helper_preferences", DEFAULT_FIGHT_CONFIG["helper_preferences"])
            select_best_helper(client, items, prefs)
            time.sleep(m_delay + 0.4)
            continue

        # 單人出擊
        it_single = next((it for it in items if "單人" in it["text"] and 0.55 <= it["y"] <= 0.68), None)
        if it_single:
            client.tap(it_single["x"], it_single["y"])
            time.sleep(m_delay + 0.3)
            continue

        # 冒險列表頁面
        # Header buttons only. Plain "絕級" also matches the 「絕級淘汰賽」 tile on the
        # adventure menu, which made the menu look like a quest list.
        # 喚回冒險 must match exactly: the home screen shows 「喚回冒險中」 under the quest
        # button while a recalled quest is active, which made home look like the list.
        is_quest_list = has_text_any(items, ["出現中的冒險", "時間表"]) or any(
            it["text"].strip() == "喚回冒險" for it in items)
        if is_quest_list:
            luck = parse_banner_luck(items, quest_keywords)
            if luck is not None and luck != SESSION["luck"]:
                SESSION["luck"] = luck
                log_msg(f"  [Luck] {luck}/99 (quest banner)")
            # 切換頁籤 (絕級)
            it_tab = next((it for it in items if target_tab in it["text"] and 0.20 <= it["y"] <= 0.26), None)
            it_banner = next(
                (it for it in items if any(k in it["text"] for k in quest_keywords) and 0.25 <= it["y"] <= 0.85),
                None,
            )

            if target_tab and not it_banner and it_tab and not tab_clicked:
                tab_clicked = True
                log_msg(f"  [Nav {step+1}] 切換至頁籤 '{target_tab}'")
                client.tap(it_tab["x"], it_tab["y"])
                time.sleep(m_delay + 0.4)
                continue

            if it_banner:
                it_diff = next(
                    (it for it in items if it["text"].strip() == difficulty and 0.02 <= (it["y"] - it_banner["y"]) <= 0.18),
                    None,
                )
                if it_diff:
                    log_msg(f"  [Nav {step+1}] 點擊 '{difficulty}' at ({it_diff['x']:.2f}, {it_diff['y']:.2f})")
                    client.tap(0.350, it_diff["y"])
                    time.sleep(m_delay)
                    continue
                else:
                    log_msg(f"  [Nav {step+1}] 展開橫幅 '{it_banner['text']}'")
                    client.tap(0.350, it_banner["y"])
                    time.sleep(m_delay)
                    continue
            else:
                # 滾動尋找橫幅
                if scroll_attempts < 4:
                    scroll_attempts += 1
                    client.drag(0.50, 0.72, 0.50, 0.32, hold_ms=40, duration_ms=260)
                    time.sleep(m_delay + 0.3)
                    continue
                scroll_attempts = 0
                client.drag(0.50, 0.32, 0.50, 0.75, hold_ms=40, duration_ms=260)
                time.sleep(m_delay + 0.3)
                continue

        # 頂層分類入口
        is_category = has_text_any(items, ["更換操作", "訓練冒險"]) or (
            has_text_any(items, ["活動冒險"]) and not is_quest_list
        )
        if is_category:
            # The 活動冒險 caption itself does not respond; tap the icon just above it.
            ev = next((it for it in items if it["text"].strip() == "活動冒險" and 0.35 <= it["y"] <= 0.65), None)
            ex, ey = (ev["x"], ev["y"] - 0.036) if ev else (0.16, 0.462)
            log_msg(f"  [Nav {step+1}] 冒險選單 -> 點活動冒險圖示 ({ex:.2f}, {ey:.2f})")
            client.tap(ex, ey)
            time.sleep(m_delay + 0.3)
            continue

        if has_text_any(items, ["SHORT CUT", "怪彈探險團", "侄彈探險團", "好運怪物"]):
            # (0.50, 0.835) is the 「合作活動進行中！」 caption under the button and does
            # nothing; tap where OCR reads 冒險 instead.
            bx, by = quest_button_xy(items)
            log_msg(f"  [Nav {step+1}] 首頁 -> 點冒險鈕 ({bx:.2f}, {by:.2f})")
            client.tap(bx, by)
            time.sleep(m_delay + 0.3)
            continue

        tip_ok = next((it for it in items if it["text"] == "OK" and 0.45 <= it["y"] <= 0.70), None)
        if tip_ok:
            client.tap(tip_ok["x"], tip_ok["y"])
            time.sleep(0.4)
            continue

        # Lobby fallback. OCR often misses the home-screen keywords, which left the loop
        # idling for all 40 steps after a clear. The bottom tab bar only shows in the lobby:
        # tap the 主選單 tab first (safe, returns home), then the big quest button.
        tabs = [it for it in items if it["y"] > 0.90 and it["text"].strip() in TAB_BAR_LABELS]
        if len(tabs) >= 2:
            # The tab bar also shows on 商店 / 轉蛋 / 好友 pages; never tap blind there.
            if has_text_any([it for it in items if it["y"] < 0.90], DANGER_WORDS):
                dump_nav_unknown(client, items)
                log_msg(f"  [Nav {step+1}] 畫面有商店/轉蛋/購買字樣，停止導航等使用者處理")
                return None
            home_tab = next((it for it in tabs if it["text"].strip() == "主選單"), None)
            if home_tab is None:
                dump_nav_unknown(client, items)
                log_msg(f"  [Nav {step+1}] 看到分頁列但讀不到主選單，停止導航")
                return None
            if home_tapped_at == step - 1:
                # Previous step tapped 主選單 and we are still in the lobby: this is home.
                bx, by = quest_button_xy(items)
                log_msg(f"  [Nav {step+1}] 首頁(分頁列) -> 點冒險鈕 ({bx:.2f}, {by:.2f})")
                client.tap(bx, by)
                home_tapped_at = -9
            else:
                log_msg(f"  [Nav {step+1}] 大廳(分頁列) -> 點主選單分頁")
                client.tap(home_tab["x"], home_tab["y"])
                home_tapped_at = step
            time.sleep(m_delay + 0.6)
            continue

        unknown_streak = unknown_streak + 1 if last_unknown == step - 1 else 1
        last_unknown = step
        if unknown_streak == 3:
            dump_nav_unknown(client, items)
        time.sleep(0.3)
        continue

    return None


def wait_for_fight_turn(
    client: iPhoneClient,
    fired_slot: Optional[int],
    t_fire: float,
    min_wait_s: float = 0.0,
    max_wait_s: float = 35.0,
    stuck_after_s: float = 25.0,
) -> Tuple[str, Optional[int], List[Dict[str, Any]], List[Dict[str, Any]], Any]:
    """等待輪到下一動，嚴格以底部 Deck 凸起狀態作為行動判定"""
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
            last_ocr = time.time()
            items = client.get_ocr_items()
            if has_text_any(items, CLEAR_KEYS):
                return "CLEAR", None, items, [], im
            _tap_tip_ok(client, items)
            # No blind fallback: firing while nobody has the turn wastes the drag and
            # desyncs gauge timing. Wait for the deck to show the next ball.

        time.sleep(0.05)
    return "TIMEOUT", None, items, [], None


def compute_fight_tactical_aim(
    active_slot: int,
    ax: float,
    ay: float,
    cur_pos: Dict[int, Tuple[float, float]],
    slot_memory: Dict[int, Tuple[float, float]],
    is_boss: bool,
    hp_ratio: float,
) -> Tuple[float, float, str, Dict[str, Any]]:
    """
    爆絕「法伊特」戰術彈道解算器：
    - 能量容器 Waypoint 導航：先摸容器拾取能量，再直貫內部弱點。
    - 角色職責分配：
      * Slot 1 (父親大人): 貫穿小怪/摸容器破防
      * Slot 2 (柯南): 主力火殺瞄準 Boss 弱點 (若無直接路徑則 1 壁折射)
      * Slot 3 (童子切安綱): 超速度型多重反彈吃容器折返
      * Slot 4 (幫手): 優先對應友軍觸發友情削血
    """
    # 預設 Boss / 核心弱點位置（通常落在盤面上半部或中央）
    weakpoint_pos = (0.500, 0.350) if is_boss else (0.500, 0.400)
    # 法伊特關卡能量容器通常座落於兩側 (0.18, 0.45) 或 (0.82, 0.45)
    container_left = (0.22, 0.46)
    container_right = (0.78, 0.46)

    # 選擇距離自己較近且前進路徑開闊的容器作為 Waypoint
    d_left = math.hypot(container_left[0] - ax, container_left[1] - ay)
    d_right = math.hypot(container_right[0] - ax, container_right[1] - ay)
    chosen_container = container_left if d_left < d_right else container_right

    # 戰術決策分流
    # 1. 柯南 (Slot 2) 滅王回：若處於 Boss 戰，直接以「球 -> 容器 -> Boss 弱點」為連線目標
    if active_slot == 2 and is_boss:
        # 計算由容器折射至弱點的鏡像向量，或直接瞄準容器穿透
        dx, dy = chosen_container[0] - ax, chosen_container[1] - ay
        dist = math.hypot(dx, dy)
        ux, uy = clamp_launch_vector(dx / dist, dy / dist) if dist > 0.03 else (0.0, -1.0)
        return ux, uy, f"柯南滅王(吃容器->Boss弱點) 容器=({chosen_container[0]:.2f},{chosen_container[1]:.2f})", {"tactics": "boss_killer", "target": chosen_container}

    # 2. 童子切安綱 (Slot 3) 超速度折返：計算 1 壁反彈經過容器
    if active_slot == 3:
        solutions = solve_2d_wall_bounce((ax, ay), chosen_container, bounces=1)
        if solutions:
            best = solutions[0]
            return best["ux"], best["uy"], f"童子切1壁折射吃容器 ({best['type']})", {"tactics": "bank_container", "target": chosen_container}

    # 3. 父親大人 (Slot 1) 滿血增傷開路：朝向容器或最近隊友
    if active_slot == 1:
        dx, dy = chosen_container[0] - ax, chosen_container[1] - ay
        dist = math.hypot(dx, dy)
        ux, uy = clamp_launch_vector(dx / dist, dy / dist) if dist > 0.03 else (0.7071, -0.7071)
        return ux, uy, "父親大人開路清雜魚直衝容器", {"tactics": "mobs_clear", "target": chosen_container}

    # 4. Slot 4 (浮動幫手) / 一般隊友觸發：瞄準柯南 (Slot 2) 或童子切 (Slot 3) 觸發高額友情
    # Never target the shooter itself (2nd used to aim at 2nd and fire a blind 45 deg).
    target_slot = next((t for t in (2, 3, 4, 1) if t != active_slot and t in cur_pos),
                       next(t for t in (2, 3, 4, 1) if t != active_slot))
    tx, ty = cur_pos.get(target_slot, slot_memory.get(target_slot, (0.50, 0.50)))
    dx, dy = tx - ax, ty - ay
    dist = math.hypot(dx, dy)
    ux, uy = clamp_launch_vector(dx / dist, dy / dist) if dist > 0.03 else (0.7071, -0.7071)
    return ux, uy, f"幫手觸發核心友軍 S{target_slot}", {"tactics": "trigger_friend", "target": (tx, ty + LABEL_TO_BALL_Y), "target_slot": target_slot}


def play_one_fight_run(client: iPhoneClient, run_idx: int, total_runs: int) -> Optional[float]:
    """執行單場爆絕【法伊特】戰鬥循環"""
    log_msg(f"=== [FIGHT 爆絕] RUN {run_idx}/{total_runs} ===")
    t0 = time.time()

    nav_mode = navigate_to_fight_battle(client)
    if not nav_mode:
        log_msg(f"  [Run {run_idx} Aborted] 無法導航至法伊特戰鬥畫面")
        return None

    turn_count = 0
    combat_start = time.time()
    slot_memory: Dict[int, Tuple[float, float]] = {
        1: (0.20, 0.52), 2: (0.38, 0.52), 3: (0.58, 0.52), 4: (0.78, 0.52),
    }
    fired_slot: Optional[int] = None
    pending_shot: Optional[Dict[str, Any]] = None
    seen_slots: set = set()
    cleared = False
    stuck_retries = 0
    t_fire = 0.0

    state, active_slot, items, balls, board_im = wait_for_fight_turn(client, None, 0.0)

    # 爆絕戰鬥回合限制 60 回合，單場最多 10 分鐘（不含半自動等玩家選路線的時間）
    choice_wait_s = 0.0
    while turn_count < 60 and (time.time() - combat_start - choice_wait_s) < 600:
        cfg = load_fight_config()
        while cfg.get("paused"):
            write_telemetry({"status": "PAUSED", "run_idx": run_idx, "turn_count": turn_count})
            time.sleep(1.0)
            cfg = load_fight_config()

        if state == "CLEAR":
            cleared = True
            break
        if state == "TIMEOUT":
            log_msg("  [Wait] 無人持球超過 35s，重新確認畫面")
            state, active_slot, items, balls, board_im = wait_for_fight_turn(client, None, 0.0)
            continue
        assert active_slot is not None

        pull_boost = 1.0
        if state == "STUCK":
            stuck_retries += 1
            SESSION["retries"] += 1
            if stuck_retries > MAX_CONSECUTIVE_RETRIES + 1:
                log_msg(f"  [Stuck] S{active_slot} 逾時未換動，等待畫面結算")
                state, active_slot, items, balls, board_im = wait_for_fight_turn(client, None, 0.0)
                stuck_retries = 0
                continue
            pull_boost = 1.0 + 0.2 * min(stuck_retries, 2)
            active_source = "retry"
            log_msg(f"  [Retry {stuck_retries}] S{active_slot} 未出球，重新發射")
        else:
            stuck_retries = 0
            active_source = "deck"

        cur_pos = _positions(balls)
        visible_slots = set(cur_pos)

        # Where the previous shot's ball came to rest (freshly read, not from memory).
        # Always log the shot (a recorded video is useless without its row); rest stays
        # None when the ball's label was not read this turn.
        if pending_shot is not None:
            fs = pending_shot["slot"]
            if state == "STUCK":
                pending_shot["rest"] = None
                pending_shot["note"] = "stuck: ball did not launch"
            elif fs in cur_pos:
                rx, ry = cur_pos[fs]
                pending_shot["rest"] = [round(rx, 4), round(ry + LABEL_TO_BALL_Y, 4)]
            else:
                pending_shot["rest"] = None
            try:
                with open(SHOTS_LOG, "a", encoding="utf-8") as f:
                    f.write(json.dumps(pending_shot, ensure_ascii=False) + "\n")
            except Exception:
                pass
            pending_shot = None

        # 確保發射球位置已知
        if active_slot not in cur_pos and active_slot not in seen_slots:
            for _ in range(3):
                time.sleep(0.25)
                extra = _positions(extract_playfield_balls(client.get_ocr_items()))
                if active_slot in extra:
                    cur_pos[active_slot] = extra[active_slot]
                    break
            else:
                log_msg(f"  [Warn] S{active_slot} 位置未識別，使用記憶位置")

        for s_, p in cur_pos.items():
            slot_memory[s_] = p
        seen_slots |= set(cur_pos)

        ax, ay = cur_pos.get(active_slot, slot_memory[active_slot])
        is_boss = has_text_any(items, ["BOSS", "超速", "LAST"])
        hp_ratio = estimate_hp_ratio(client)

        # ---- 保存戰況盤面截圖給 Web Console 與實戰紀錄 ----
        if cfg.get("board_capture", True) and board_im is not None:
            try:
                save_image_atomic(board_im, LATEST_BOARD_IMG)
                turn_snap = os.path.join(FIGHT_CAPTURES_DIR, f"turn_{turn_count+1:02d}_s{active_slot}.png")
                save_image_atomic(board_im, turn_snap)
            except Exception:
                pass

        # ---- Strike Shot (SS) 施放判斷 ----
        if cfg.get("auto_strike_shot", True):
            slot_x = [0.065, 0.250, 0.440, 0.630][active_slot - 1]
            has_ss = any(
                "OK" in it["text"] and 0.72 <= it["y"] <= 0.76 and abs(it["x"] - slot_x) < 0.10
                for it in items
            )
            # 柯南 (Slot 2) 在 Boss 戰或血量低於 40% 時優先開大招延遲兼鋪回血牆
            if (is_boss or hp_ratio < 0.40) and has_ss:
                log_msg(f"  >>> [TACTICAL SS] S{active_slot} 啟動大招 Strike Shot! (HP: {hp_ratio*100:.0f}%) <<<")
                client.tap(slot_x, 0.747)
                time.sleep(0.3)

        # ---- 計算戰術向量 ----
        ux, uy, desc, debug_meta = compute_fight_tactical_aim(
            active_slot, ax, ay, cur_pos, slot_memory, is_boss, hp_ratio
        )
        tactical = (ux, uy, desc, debug_meta.get("target"), debug_meta.get("target_slot"))

        # ---- 避開黑洞：模擬路徑（含牆壁反彈），挑一條先碰到目標、不經過黑洞的方向 ----
        holes = detect_black_holes(board_im) if board_im is not None else []
        blocks = detect_energy_blocks(board_im) if board_im is not None else []
        pedestals = detect_pedestals(board_im) if (board_im is not None and cfg.get("solid_pedestals", False)) else []
        # Yellow blocks and pedestals are solid: the ball bounces off them.
        obstacles = obstacle_rects_px(blocks, pedestals)
        plan_info = None
        tgt = debug_meta.get("target")
        start = (ax, ay + LABEL_TO_BALL_Y)
        # Enemies by their HP bars (teammate gauges under their labels are skipped).
        enemies = detect_enemies(board_im, allies=list(cur_pos.values()), blocks=blocks) if board_im is not None else []
        combos = []
        charges = block_charges_from_ocr(blocks, items)
        if enemies:
            try:
                combos = plan_energy_combos(start, blocks, enemies, holes, obstacles, charges=charges)
            except Exception as e:
                log_msg(f"  [Combo] 連擊規劃失敗: {e}")
        best_combo = combos[0] if combos else None
        # Use the combo plan when it lands at least one energised hit, or (no blocks on
        # the board) when it at least touches enemies. Otherwise keep the old logic.
        if best_combo and (best_combo["big"] > 0 or (not blocks and best_combo["plain"] > 0)):
            ux, uy = clamp_launch_vector(best_combo["ux"], best_combo["uy"])
            tgt = None
            debug_meta["target_slot"] = None
            desc = (f"連擊 {best_combo['reason']} | 敵{len(enemies)} 方塊{len(blocks)}"
                    f"(數字{'/'.join(str(c or '?') for c in charges)}) 黑洞{len(holes)}")
        elif blocks:
            # 關卡重點：先撞黃色方塊拿能量，之後打到怪物的第一下才有特大傷害。
            # Try every visible block; keep the cheapest hole-free route that also
            # leaves a long clear run after the block.
            options = [(plan_safe_shot(start, b, holes, after_weight=0.4, obstacles=obstacles, solid_target=True), b)
                       for b in blocks]
            plan_info, blk = min(options, key=lambda o: o[0]["cost"])
            ux, uy = clamp_launch_vector(plan_info["ux"], plan_info["uy"])
            tgt = (blk[0], blk[1])
            debug_meta["target_slot"] = None
            desc = f"先撞黃色方塊({blk[0]:.2f},{blk[1]:.2f}) | 黑洞{len(holes)}個: {plan_info['reason']}"
        elif holes and tgt:
            plan_info = plan_safe_shot(start, (tgt[0], tgt[1], 0.05), holes, obstacles=obstacles)
            if plan_info["safe"]:
                ux, uy = clamp_launch_vector(plan_info["ux"], plan_info["uy"])
            desc += f" | 黑洞{len(holes)}個: {plan_info['reason']}"

        # ---- 半自動：列出 2~3 條明顯不同的路線，第 0 條是自動選擇 ----
        candidates = []
        try:
            raw = [{"ux": ux, "uy": uy, "label": "自動", "reason": desc,
                    "path0": plan_info["path"] if plan_info else None}]
            # Other strong combo routes come next, so the player sees energy plans first.
            raw += [{"ux": c["ux"], "uy": c["uy"], "label": c["label"], "reason": c["reason"]}
                    for c in combos[1:5] if c["big"] > 0]
            if (tactical[0], tactical[1]) != (ux, uy):
                raw.append({"ux": tactical[0], "uy": tactical[1], "label": "戰術原案", "reason": tactical[2]})
            tgts = [(b[0], b[1], b[2], f"黃方塊{i + 1}", 0.4, True) for i, b in enumerate(blocks)]
            if tactical[3]:
                tgts.append((tactical[3][0], tactical[3][1], 0.05,
                             f"S{tactical[4]}" if tactical[4] else "目標", 0.0))
            raw += plan_shot_options(start, tgts, holes, obstacles)
            candidates = pick_distinct(raw, start, obstacles, k=3)
            for c in candidates:
                c.pop("path0", None)
        except Exception as e:
            log_msg(f"  [Semi] 路線候選計算失敗: {e}")
        shot_id = f"{run_idx}-{turn_count + 1}-{int(time.time() * 1000)}"
        choice_info = {"idx": 0, "how": "auto"}
        semi = read_control().get("mode", "auto") == "semi"
        if semi and len(candidates) <= 1:
            log_msg("  [Semi] 這一發只有 1 條可行路線，直接發射")
        if semi and len(candidates) > 1:
            timeout_s = float(cfg.get("semi_timeout_s", 90))
            if board_im is not None:
                try:
                    # The routes must be drawn on this turn's board even with 每回合截圖 off.
                    save_image_atomic(board_im, LATEST_BOARD_IMG)
                except Exception:
                    pass
            write_telemetry({
                "status": "AWAIT_CHOICE", "run_idx": run_idx, "total_runs": total_runs,
                "turn_count": turn_count, "active_slot": active_slot,
                "active_pos": [round(ax, 3), round(ay, 3)], "holes": holes,
                "obstacles": [[round(v, 3) for v in blk[:3]] for blk in blocks],
                "enemies": [[e[0], e[1], e[2]] for e in enemies],
                "candidates": candidates, "shot_id": shot_id,
                "choice_deadline": time.time() + timeout_s, "tactics": desc,
                "hp_ratio": round(hp_ratio, 2), "is_boss": is_boss,
                "run_elapsed_s": round(time.time() - t0, 1),
            })
            log_msg(f"  [Semi] T{turn_count + 1} 等待選擇路線 ({len(candidates)} 條，{timeout_s:.0f}s 後用 1 號)")
            t_wait = time.time()
            idx, how = await_player_choice(shot_id, len(candidates), timeout_s)
            choice_wait_s += time.time() - t_wait
            choice_info = {"idx": idx, "how": how}
            pick = candidates[idx]
            ux, uy = pick["ux"], pick["uy"]
            desc = f"[選{idx + 1}:{how}] {pick['reason']}"
            plan_info = None
            log_msg(f"  [Semi] 採用路線 {idx + 1} ({how})")

        # ---- 物理拉射計算與執行 ----
        pull_len = float(cfg.get("pull_length", 0.20)) * pull_boost
        hold_ms = int(cfg.get("gauge_hold_ms", 30))
        slot_durs = cfg.get("slot_duration_ms", DEFAULT_FIGHT_CONFIG["slot_duration_ms"])
        dur_ms = int(slot_durs.get(str(active_slot), 150))

        # The path of the vector actually fired (after any clamp), long enough to cover
        # where a 貫通 ball can come to rest. Drawn on the console and logged for scoring.
        fired_path = [(round(px / SCREEN_W, 4), round(py / SCREEN_H, 4)) for px, py in
                      simulate_path(start, (ux * SCREEN_W, uy * SCREEN_H), max_len_px=9000.0, max_bounces=14,
                                    obstacles=obstacles)]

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
            "active_source": active_source,
            "active_pos": [round(ax, 3), round(ay, 3)],
            "launch_vector": [round(ux, 3), round(uy, 3)],
            "drag_coords": [round(x1, 3), round(y1, 3), round(x2, 3), round(y2, 3)],
            "gauge_duration_ms": dur_ms,
            "hp_ratio": round(hp_ratio, 2),
            "is_boss": is_boss,
            "tactics": desc,
            "holes": holes,
            "obstacles": [[round(blk[0], 3), round(blk[1], 3), round(blk[2], 3)] for blk in blocks],
            "enemies": [[e[0], e[1], e[2]] for e in enemies],
            "pedestals": [[round(v, 3) for v in p_] for p_ in pedestals],
            "target_slot": debug_meta.get("target_slot"),
            "target_pos": ([round(tgt[0], 3), round(tgt[1] - LABEL_TO_BALL_Y, 3)] if tgt else None),
            "planned_path": plan_info["path"] if plan_info else None,
            "fired_path": fired_path,
            "candidates": candidates,
            "shot_id": shot_id,
            "choice": choice_info,
            "visible_balls": balls,
            "visible_slots": sorted(visible_slots),
            "drag_px": drag_px,
            "run_elapsed_s": round(time.time() - t0, 1),
        })

        fired_slot = active_slot
        pending_shot = {
            "ts": time.strftime("%Y-%m-%d %H:%M:%S"), "run": run_idx, "turn": turn_count,
            "slot": active_slot, "source": active_source, "start": [round(start[0], 4), round(start[1], 4)],
            "vec": [round(ux, 4), round(uy, 4)], "dur_ms": dur_ms, "drag": [round(v, 4) for v in (x1, y1, x2, y2)],
            "holes": holes, "blocks": blocks, "pedestals": pedestals, "fired_path": fired_path,
            "board": None, "shot_id": shot_id, "choice": choice_info,
            "enemies": enemies, "plan": desc[:160],
        }
        if board_im is not None:
            try:
                os.makedirs(SHOTS_DIR, exist_ok=True)
                bp = os.path.join(SHOTS_DIR, time.strftime("%m%d_%H%M%S") + f"_t{turn_count:02d}.png")
                save_image_atomic(board_im, bp)
                pending_shot["board"] = os.path.relpath(bp, BASE_DIR)
            except Exception:
                pass
        recording = False
        if int(cfg.get("record_shots", 0)) > 0:
            try:
                client.call_tool("phone_record", {"action": "start"})
                recording = True
                time.sleep(0.4)
            except Exception as e:
                log_msg(f"  [Record] start failed: {e}")
        client.drag(x1, y1, x2, y2, hold_ms=hold_ms, duration_ms=dur_ms)
        t_fire = time.time()

        state, active_slot, items, balls, board_im = wait_for_fight_turn(
            client, fired_slot, t_fire, min_wait_s=min(1.0, float(cfg.get("post_shot_wait_s", 1.2)))
        )
        if recording:
            try:
                res = client.call_tool("phone_record", {"action": "stop"})
                m = re.search(r"(/\S+\.mp4)", res if isinstance(res, str) else json.dumps(res))
                pending_shot["video"] = m.group(1) if m else None
                pending_shot["video_meta"] = res if isinstance(res, dict) else None
                pending_shot["t_record_to_fire_s"] = 0.4
                left = int(cfg.get("record_shots", 0)) - 1
                with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                    live = json.load(f)
                live["record_shots"] = max(0, left)
                with open(CONFIG_PATH, "w", encoding="utf-8") as f:
                    json.dump(live, f, ensure_ascii=False, indent=2)
                log_msg(f"  [Record] 已錄影本發 ({left} 發待錄) {pending_shot['video']}")
            except Exception as e:
                log_msg(f"  [Record] stop failed: {e}")

    if cleared:
        log_msg(f"  ★ 法伊特爆絕過關 CLEAR! 耗時 {turn_count} 回合")
    else:
        why = "回合數達 60" if turn_count >= 60 else "戰鬥超過 10 分鐘（不含選路線等待）"
        log_msg(f"  [Run {run_idx}] 未過關就離開戰鬥：{why}，遊戲可能仍在戰鬥中")

    # ---- 結算流程 (Fast settlement) ----
    settlement_start = time.time()
    while time.time() - settlement_start < 55.0:
        cfg = load_fight_config()
        s_delay = float(cfg.get("settlement_tap_delay_s", 0.3))
        items = client.get_ocr_items()
        luck = parse_current_luck(items)
        if luck == 99 and luck != SESSION["luck"]:
            SESSION["luck"] = luck
            log_msg(f"  [Luck] 法伊特 達成運極 99/99!")

        write_telemetry({
            "status": "SETTLE",
            "run_idx": run_idx,
            "total_runs": total_runs,
            "turn_count": turn_count,
        })

        if has_text_any(
            items,
            ["主選單", "選擇遊玩類型", "出現中的冒險", "時間表", "喚回冒險", "再挑戰", "相同隊伍", "絕級"],
        ):
            break
        # The bottom tab bar (商店 / 轉蛋 / 好友 …) never shows on result screens. Once it is
        # visible the settlement is over; any blind tap from here could open an event,
        # the shop or the gacha.
        if sum(1 for it in items if it["y"] > 0.90 and it["text"].strip() in
               ("怪物", "商店", "轉蛋", "好友", "彈珠好手", "主選單")) >= 2:
            break

        # 好友申請對話框拒絕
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

        # 掉落結算獎勵快點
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
            client.tap(bottom_ok["x"], bottom_ok["y"]) if bottom_ok else client.tap(0.497, 0.921)
            time.sleep(s_delay + 0.2)
            continue

        if not has_text_any(items, ["寶珠", "購買", "商店"]):
            client.tap(0.500, 0.650)
        time.sleep(0.25)

    elapsed = time.time() - t0
    SESSION["runs_done"] += 1
    SESSION["runs_cleared"] += 1 if cleared else 0
    SESSION["run_times"].append(round(elapsed, 1))
    SESSION["turns"].append(turn_count)
    log_msg(f"=== FIGHT RUN {run_idx} {'CLEAR' if cleared else 'NOT CLEARED'} 耗時 {elapsed:.1f}s ===")
    write_telemetry({
        "status": "DONE",
        "run_idx": run_idx,
        "total_runs": total_runs,
        "turn_count": turn_count,
        "last_run_s": round(elapsed, 1),
        "last_cleared": cleared,
    })
    return elapsed


def _on_sigterm(signum: int, frame: Any) -> None:
    raise SystemExit(143)


def main() -> None:
    from ms.core import cli
    cli.check_runs(sys.argv[1:])           # 不認得的參數（含 --help）不啟動，第一件事就檢查
    signal.signal(signal.SIGTERM, _on_sigterm)
    num_runs = int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].isdigit() else 3
    t_start = time.time()
    final_status, error = "FINISHED", None

    log_msg(f"=== 啟動爆絕【擊出重重連招的盤遊鬥技場】專屬自動腳本 (規劃 {num_runs} 場) ===")
    start_watchdog(float(load_fight_config().get("watchdog_s", 300)))
    try:
        with iPhoneClient() as client:
            client.ensure_drivable()
            for idx in range(1, num_runs + 1):
                t = play_one_fight_run(client, idx, num_runs)
                if t is None:
                    final_status, error = "ERROR", f"Run {idx}: 無法進入爆絕戰鬥"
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
                f"(預定 {num_runs} 場) 總耗時 {total:.1f}s ===")
        write_telemetry({
            "status": final_status,
            "error": error,
            "total_runs": num_runs,
            "run_idx": SESSION["runs_done"],
        })


if __name__ == "__main__":
    main()
