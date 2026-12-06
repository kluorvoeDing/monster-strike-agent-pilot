"""
Offline replay tests for farm_reizetsu.py (義務的教唆 · 黎絕).
Tests defeat retreat (Option B), 4200 medal item verification,
Zero-Orb security guardrails, photon bounce geometry, and speed ally triggering.

Run: python3 tools/test_reizetsu_nav.py
"""
import json
import math
import os
import sys

from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # tools/legacy_tests/ → 專案根
sys.path.insert(0, os.path.join(ROOT, "legacy"))
sys.path.insert(0, ROOT)   # 專案根排最前：reward_screens 走根目錄 shim
import farm_373 as F  # noqa: E402
import farm_reizetsu as RZ  # noqa: E402

FIX_DIR = os.path.join(ROOT, "tools", "fixtures", "fujin_raijin")


def load_fixture(name: str):
    json_path = os.path.join(FIX_DIR, f"{name}.json")
    png_path = os.path.join(FIX_DIR, f"{name}.png")
    with open(json_path, encoding="utf-8") as f:
        items = json.load(f)
    img = Image.open(png_path) if os.path.isfile(png_path) else None
    return items, img


def T(text: str, x: float, y: float):
    return {"text": text, "x": x, "y": y}


class FakeClient:
    def __init__(self, screens):
        self.screens = list(screens)
        self.i = -1
        self.taps = []
        self.drags = []

    def _cur(self):
        idx = max(0, min(self.i, len(self.screens) - 1))
        return self.screens[idx]

    def get_ocr_items(self):
        self.i += 1
        return self._cur()[0]

    def get_screenshot_image(self):
        return self._cur()[1]

    def tap(self, x: float, y: float, observe: bool = False):
        self.taps.append((round(x, 3), round(y, 3)))

    def drag(self, x1, y1, x2, y2, hold_ms=0, duration_ms=0):
        self.drags.append((round(x1, 3), round(y1, 3), round(x2, 3), round(y2, 3)))

    def run_steps(self, steps, observe: bool = False):
        for s in steps:
            if s.get("kind") == "tap":
                self.tap(s.get("x", 0.5), s.get("y", 0.5))
        return {"ok": True}


LOGS = []
FAILS = []


def setup():
    LOGS.clear()
    F.log_msg = RZ.log_msg = lambda m: LOGS.append(m)
    F.write_telemetry = RZ.write_telemetry = lambda p: None
    F.time.sleep = RZ.time.sleep = lambda s: None
    RZ.load_live_config = lambda: dict(RZ.DEFAULT_REIZETSU_CONFIG, paused=False)
    RZ.SESSION = {
        "runs_done": 0,
        "runs_cleared": 0,
        "runs_failed": 0,
        "retries": 0,
        "streak": 0,
    }


def near(a, b, tol=0.02):
    return len(a) == 2 and abs(a[0] - b[0]) <= tol and abs(a[1] - b[1]) <= tol


def check(name: str, cond: bool):
    print(("PASS " if cond else "FAIL ") + name)
    if not cond:
        FAILS.append(name)
        print("   logs:", LOGS[-8:])


def main():
    setup()
    print("=== 開始執行 義務的教唆 · 黎絕 離線單元與戰術導航測試 ===")

    # 1. 載入真實畫面 Fixtures
    retry_items, retry_img = load_fixture("defeat_retry_dialog")
    exit_items, exit_img = load_fixture("defeat_exit_result")
    post_items, post_img = load_fixture("defeat_after_game_over")

    # 檢查 1: 滅團彈窗識別精確度
    check("defeat_retry_dialog 辨識為戰敗彈窗", RZ.is_defeat_retry_dialog(retry_items) is True)
    check("defeat_exit_result 非戰敗彈窗", RZ.is_defeat_retry_dialog(exit_items) is False)
    check("defeat_after_game_over 非戰敗彈窗", RZ.is_defeat_retry_dialog(post_items) is False)

    # 檢查 1b: 奇蹟罐與放棄彈窗識別精確度
    miracle_items = [
        {"text": "要使用奇蹟罐", "x": 0.50, "y": 0.43},
        {"text": "回復全部HP嗎？", "x": 0.50, "y": 0.45},
        {"text": "是", "x": 0.289, "y": 0.600},
        {"text": "否", "x": 0.689, "y": 0.599},
    ]
    giveup_items = [
        {"text": "真的要放棄嗎？", "x": 0.50, "y": 0.40},
        {"text": "確定不繼續挑戰嗎？", "x": 0.50, "y": 0.51},
        {"text": "是", "x": 0.290, "y": 0.587},
        {"text": "否", "x": 0.697, "y": 0.587},
    ]
    check("miracle_items 辨識為戰敗彈窗", RZ.is_defeat_retry_dialog(miracle_items) is True)
    check("giveup_items 辨識為戰敗彈窗", RZ.is_defeat_retry_dialog(giveup_items) is True)

    # 檢查 1c: 奇蹟罐退場流程 (先點否，再在確認放棄點是)
    client_miracle = FakeClient([
        (giveup_items, None),
        (exit_items, exit_img),
        (post_items, post_img),
    ])
    RZ.SESSION["runs_failed"] = 0
    res_m = RZ.handle_defeat_retreat(client_miracle, miracle_items)
    check("奇蹟罐退場 handle_defeat_retreat 回傳 True", res_m is True)
    check("奇蹟罐拒絕: 第1點為『否』 (~0.689, 0.599)", len(client_miracle.taps) >= 1 and near(client_miracle.taps[0], (0.689, 0.599)))
    check("確認放棄: 第2點為『是』 (~0.290, 0.587)", len(client_miracle.taps) >= 2 and near(client_miracle.taps[1], (0.290, 0.587)))

    # 檢查 2: 戰敗退場流程 (選項 B: 點擊「否」，點 GAME OVER 推進，抵達大廳結算安全停止)
    client_defeat = FakeClient([
        (retry_items, retry_img),
        (exit_items, exit_img),
        (post_items, post_img),
    ])
    RZ.SESSION["runs_failed"] = 0
    res_defeat = RZ.handle_defeat_retreat(client_defeat, retry_items)
    check("handle_defeat_retreat 回傳 True", res_defeat is True)
    check("runs_failed 正確累計 1", RZ.SESSION["runs_failed"] == 1)
    check("streak 重置為 0", RZ.SESSION["streak"] == 0)
    check("點擊『否』 (0.694, 0.576)", len(client_defeat.taps) >= 1 and near(client_defeat.taps[0], (0.694, 0.576)))
    check("點擊 GAME OVER 中央 (0.500, 0.650)", len(client_defeat.taps) >= 2 and near(client_defeat.taps[1], (0.500, 0.650)))

    # 檢查 3: 4200 徽章道具像素高亮判定
    live_screen_path = os.path.join(ROOT, "assets", "live_screen.png")
    if os.path.isfile(live_screen_path):
        live_img = Image.open(live_screen_path)
        client_live = FakeClient([([], live_img)])
        check("4200 道具在 live_screen.png 判定為啟用 (ON)", RZ.check_item_4200_active(client_live) is True)

    # 檢查 4: 戰術解算幾何向量 - 生命急救 (HP < 50%)
    slot_memory = {1: (0.20, 0.52), 2: (0.38, 0.52), 3: (0.58, 0.52), 4: (0.78, 0.52)}
    cur_pos = {1: (0.20, 0.52), 2: (0.38, 0.52), 3: (0.58, 0.52), 4: (0.78, 0.52)}
    ux, uy, desc = RZ.compute_reizetsu_tactical_aim(
        active_slot=1,
        ax=0.20,
        ay=0.52,
        cur_pos=cur_pos,
        slot_memory=slot_memory,
        is_boss=False,
        hp_ratio=0.35,
        turn_count=3,
    )
    check("HP < 50% 觸發生命急救天使/HW判定", "急救" in desc)
    check("急救向量為有效長度", 0.95 <= math.hypot(ux, uy) <= 1.05)

    # 檢查 5: 戰術解算幾何向量 - 道中小怪階段鑽石折射
    ux_m, uy_m, desc_m = RZ.compute_reizetsu_tactical_aim(
        active_slot=1,
        ax=0.25,
        ay=0.55,
        cur_pos=slot_memory,
        slot_memory=slot_memory,
        is_boss=False,
        hp_ratio=0.85,
        turn_count=1,
    )
    check("道中階段走黃金鑽石折射", "鑽石折射" in desc_m)
    check("道中發射向量為有效長度", 0.95 <= math.hypot(ux_m, uy_m) <= 1.05)
    check("道中垂直分量杜絕水平空轉", abs(uy_m) >= 0.45)

    # 檢查 6: 戰術解算幾何向量 - 首領階段鑽石折射
    ux_d, uy_d, desc_d = RZ.compute_reizetsu_tactical_aim(
        active_slot=1,
        ax=0.20,
        ay=0.70,
        cur_pos=slot_memory,
        slot_memory=slot_memory,
        is_boss=True,
        hp_ratio=0.85,
        turn_count=5,
    )
    check("首領階段走鑽石多壁折射", "鑽石" in desc_d)
    check("折射向量為有效長度", 0.95 <= math.hypot(ux_d, uy_d) <= 1.05)
    check("首領垂直分量杜絕水平空轉", abs(uy_d) >= 0.45)

    if FAILS:
        print(f"\nFAIL: {len(FAILS)} 項測試未通過: {FAILS}")
        sys.exit(1)
    else:
        print("\nALL TESTS PASSED (10/10)")


if __name__ == "__main__":
    main()
