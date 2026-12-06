"""
Offline replay tests for farm_fujin.py (風神與雷神 · 超究極).
Tests defeat retreat (Option B), helper suitability ranking, helper can refresh,
Zero-Orb security guardrails, and tactical item panel aiming.

Fixtures:
  tools/fixtures/fujin_raijin/defeat_retry_dialog.json + .png
  tools/fixtures/fujin_raijin/defeat_exit_result.json + .png
  tools/fixtures/fujin_raijin/defeat_after_game_over.json + .png

Run: python3 tools/test_fujin_nav.py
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
import farm_fujin as FJ  # noqa: E402

FIX_DIR = os.path.join(ROOT, "tools", "fixtures", "fujin_raijin")


def load_fixture(name: str):
    """載入真實畫面 fixture (OCR items, screenshot image)"""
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
    F.log_msg = FJ.log_msg = lambda m: LOGS.append(m)
    F.write_telemetry = FJ.write_telemetry = lambda p: None
    F.time.sleep = FJ.time.sleep = lambda s: None
    FJ.load_live_config = lambda: dict(FJ.DEFAULT_FUJIN_CONFIG, allow_helper_cans=True, allow_helper_refresh=True, paused=False)
    FJ.SESSION = {
        "runs_done": 0,
        "runs_cleared": 0,
        "runs_failed": 0,
        "helper_cans": 0,
        "retries": 0,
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
    print("=== 開始執行 風神與雷神 · 超究極 離線單元與導航回放測試 ===")

    # 1. 載入真實畫面 Fixtures
    retry_items, retry_img = load_fixture("defeat_retry_dialog")
    exit_items, exit_img = load_fixture("defeat_exit_result")
    post_items, post_img = load_fixture("defeat_after_game_over")

    # 檢查 1: 滅團彈窗識別精確度
    check("defeat_retry_dialog 辨識為戰敗彈窗", FJ.is_defeat_retry_dialog(retry_items) is True)
    check("defeat_exit_result 非戰敗彈窗", FJ.is_defeat_retry_dialog(exit_items) is False)
    check("defeat_after_game_over 非戰敗彈窗", FJ.is_defeat_retry_dialog(post_items) is False)

    # 檢查 2: 戰敗退場流程 (選項 B: 點擊「否」，點 GAME OVER 推進，抵達大廳結算安全停止)
    client_defeat = FakeClient([
        (retry_items, retry_img),
        (exit_items, exit_img),
        (post_items, post_img),
    ])
    FJ.SESSION["runs_failed"] = 0
    res_defeat = FJ.handle_defeat_retreat(client_defeat, retry_items)
    check("handle_defeat_retreat 回傳 True", res_defeat is True)
    check("runs_failed 正確累計 1", FJ.SESSION["runs_failed"] == 1)
    # 驗證點擊順序: 第1點為「否」 (~0.694, 0.576), 第2點為「GAME OVER」 (0.500, 0.650)
    check("點擊『否』 (0.694, 0.576)", len(client_defeat.taps) >= 1 and near(client_defeat.taps[0], (0.694, 0.576)))
    check("點擊 GAME OVER 中央 (0.500, 0.650)", len(client_defeat.taps) >= 2 and near(client_defeat.taps[1], (0.500, 0.650)))

    # 檢查 3: 導航在戰敗彈窗時直接觸發安全退場並結束
    client_nav_defeat = FakeClient([
        (retry_items, retry_img),
        (exit_items, exit_img),
        (post_items, post_img),
    ])
    nav_res = FJ.navigate_to_fujin_battle(client_nav_defeat, max_steps=5)
    check("navigate_to_fujin_battle 遇到戰敗彈窗回傳 None", nav_res is None)
    check("navigate_to_fujin_battle 正確點擊『否』退場", len(client_nav_defeat.taps) >= 1 and near(client_nav_defeat.taps[0], (0.694, 0.576)))

    # 檢查 4: 戰後大廳/任務頁面識別底部導航列
    check("defeat_after_game_over 包含底部主選單導航", any(it["text"].strip() == "主選單" and it["y"] > 0.90 for it in post_items))

    # 檢查 5: 幫手適合度 1~5 號優先選取
    dummy_img = Image.new("RGB", (552, 1200), (0, 0, 0))
    helper_screen = ([
        T("選擇幫手", 0.5, 0.185),
        T("大家的過關怪物", 0.5, 0.25),
        T("階級：804", 0.27, 0.666),
        T("金光強強滾", 0.31, 0.680),
        T("反射", 0.23, 0.738),
        T("階級：942", 0.27, 0.775),
        T("極盡「怖畏的罪過」", 0.34, 0.791),
    ], dummy_img)
    # mock read_helper_rank 回傳適合度排名
    orig_read_rank = FJ.read_helper_rank_v2
    try:
        # 模擬第 1 位是第 6 名，第 2 位是第 2 名 (<= 5)
        ranks_seq = [6, 2]
        FJ.read_helper_rank_v2 = lambda im, cy: ranks_seq.pop(0) if ranks_seq else None
        c_helper = FakeClient([helper_screen])
        FJ.select_best_helper(c_helper, helper_screen[0])
        # 應選中適合度第 2 名 (即第 2 個 entry, y ≈ 0.775 + 0.045 = 0.82)
        check("優先選取適合度 <= 5 之幫手 (第 2 名)", len(c_helper.taps) == 1 and near(c_helper.taps[0], (0.50, 0.82)))
    finally:
        FJ.read_helper_rank_v2 = orig_read_rank

    # 檢查 6: 幫手罐重置幫手清單 (當無 1~5 名時)
    try:
        # 第一次掃描皆為 rank 8，觸發重置；第二次重掃出現 rank 1
        call_count = {"val": 0}

        def mock_rank(im, cy):
            call_count["val"] += 1
            return 8 if call_count["val"] <= 2 else 1

        FJ.read_helper_rank_v2 = mock_rank

        refresh_dialog = ([
            T("再次使用幫手", 0.5, 0.35),
            T("幫手罐", 0.5, 0.68),
            T("關閉", 0.5, 0.80),
        ], dummy_img)

        c_refresh = FakeClient([
            helper_screen,          # 1st attempt: rank 8
            refresh_dialog,         # open dialog
            helper_screen,          # 2nd attempt: rank 1
        ])
        FJ.SESSION["helper_cans"] = 0
        cur_items = c_refresh.get_ocr_items()  # 模擬導航迴圈先取得選擇幫手頁面
        FJ.select_best_helper(c_refresh, cur_items)
        check("無適正幫手時消耗幫手罐重置清單", FJ.SESSION["helper_cans"] == 1)
        check("點擊重置按鈕 (0.612, 0.188)", near(c_refresh.taps[0], (0.612, 0.188)))
        check("點擊幫手罐 (0.50, 0.68)", near(c_refresh.taps[1], (0.50, 0.68)))
    finally:
        FJ.read_helper_rank_v2 = orig_read_rank

    # 檢查 7: 零寶珠 (Zero-Orb) 絕對防護
    # 若重置對話框出現「購買」或「寶石」，絕對不點購買，安全關閉
    c_danger = FakeClient([
        ([
            T("再次使用幫手", 0.5, 0.35),
            T("寶石不足，前往商店購買", 0.5, 0.50),
            T("購買", 0.7, 0.68),
            T("關閉", 0.5, 0.80),
        ], dummy_img)
    ])
    prev_cans = FJ.SESSION["helper_cans"]
    refresh_ok = FJ._refresh_helpers_with_can(c_danger)
    check("出現購買/寶石字樣時拒絕操作", refresh_ok is False)
    check("未消耗任何幫手罐或寶珠", FJ.SESSION["helper_cans"] == prev_cans)
    check("安全關閉對話框", len(c_danger.taps) == 2 and near(c_danger.taps[1], (0.5, 0.8)))

    # 檢查 8: 劍盾道具生成面板戰術彈道演算 (compute_fujin_tactical_aim)
    # 情況 A: HP 充足時穿過面板直擊友情主力 S3
    ux, uy, desc = FJ.compute_fujin_tactical_aim(
        active_slot=1,
        ax=0.20,
        ay=0.80,
        cur_pos={1: (0.20, 0.80), 3: (0.50, 0.40)},
        slot_memory={},
        is_boss=False,
        hp_ratio=0.85,
    )
    vec_len = math.hypot(ux, uy)
    check("滿血時彈道經過道具生成面板", "道具" in desc)
    check("向量單位長度約為 1.0", abs(vec_len - 1.0) < 0.05)

    # 情況 B: HP 偏低 (<40%) 時穿過防禦面板拿盾保命
    ux_b, uy_b, desc_b = FJ.compute_fujin_tactical_aim(
        active_slot=2,
        ax=0.30,
        ay=0.70,
        cur_pos={2: (0.30, 0.70)},
        slot_memory={},
        is_boss=True,
        hp_ratio=0.35,
    )
    check("低血量優先掠過面板吃盾保命", "面板" in desc_b and "盾" in desc_b)
    check("發射向量向上", uy_b < 0)

    # 情況 C: Boss 戰血量充足時穿透道具面板直貫 Boss
    ux_c, uy_c, desc_c = FJ.compute_fujin_tactical_aim(
        active_slot=2,
        ax=0.30,
        ay=0.70,
        cur_pos={2: (0.30, 0.70)},
        slot_memory={},
        is_boss=True,
        hp_ratio=0.85,
    )
    check("Boss 戰直穿道具面板直貫Boss", "Boss" in desc_c)
    check("發射向量向上直擊弱點", uy_c < 0)

    # 情況 D: 小怪階段球在上半部時 (ay < 0.45)，嚴禁垂直向下擊球，改為側壁菱形折射掃蕩
    ux_d, uy_d, desc_d = FJ.compute_fujin_tactical_aim(
        active_slot=1,
        ax=0.40,
        ay=0.30,
        cur_pos={1: (0.40, 0.30)},
        slot_memory={},
        is_boss=False,
        hp_ratio=0.80,
    )
    check("小怪階段上半部嚴禁垂直向下 (uy <= 0.70 且 abs(ux) >= 0.70)", abs(ux_d) >= 0.70 and uy_d <= 0.70)
    check("描述為菱形折射踩面板掃蕩小怪", "菱形折射" in desc_d)

    # 情況 E: HP 50% 時提早觸發吃盾減傷防護 (防暴斃門檻提高至 55%)
    ux_e, uy_e, desc_e = FJ.compute_fujin_tactical_aim(
        active_slot=3,
        ax=0.30,
        ay=0.70,
        cur_pos={3: (0.30, 0.70)},
        slot_memory={},
        is_boss=False,
        hp_ratio=0.50,
    )
    check("HP 50% 及時觸發吃盾減傷", "盾" in desc_e)

    # 情況 F: Boss 戰近身弱點時弱點往復直毆
    ux_f, uy_f, desc_f = FJ.compute_fujin_tactical_aim(
        active_slot=4,
        ax=0.48,
        ay=0.30,
        cur_pos={4: (0.48, 0.30)},
        slot_memory={},
        is_boss=True,
        hp_ratio=0.85,
    )
    check("近身 Boss 弱點往復直毆", "弱點往復" in desc_f)

    # 總結
    print(f"\n{len(FAILS)} 項失敗, {22 - len(FAILS)}/22 通過")
    if FAILS:
        sys.exit(1)
    else:
        print("ALL TESTS PASSED")
        sys.exit(0)


if __name__ == "__main__":
    main()
