"""
Offline replay tests for farm_zen.py (熱愛大海的第Ⅹ人造臣機 · 超絕 澤恩).
Tests:
1. Real deploy screen fixture recognition and navigation.
2. Defeat retreat (Option B: tap 否, advance past GAME OVER, return to lobby).
3. Helper suitability ranking (rank 1~5 priority).
4. Zero-Orb security guardrails on helper can.
5. Tactical vector math for WeakPoint Multiplier Panels, Acceleration Wall & Pierce routes.

Run: python3 tools/test_zen_nav.py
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
import farm_zen as Z  # noqa: E402

FIX_DIR = os.path.join(ROOT, "tools", "fixtures", "zen")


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
    F.log_msg = Z.log_msg = lambda m: LOGS.append(m)
    F.write_telemetry = Z.write_telemetry = lambda p: None
    F.time.sleep = Z.time.sleep = lambda s: None
    Z.load_live_config = lambda: dict(Z.DEFAULT_ZEN_CONFIG, paused=False)
    Z.SESSION = {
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
    print("=== 開始執行 熱愛大海的第Ⅹ人造臣機 (澤恩超絕) 離線單元測試 ===")

    # 1. 載入真實畫面 Fixtures
    deploy_items, deploy_img = load_fixture("zen_deploy_screen")
    retry_items, retry_img = load_fixture("defeat_retry_dialog")
    exit_items, exit_img = load_fixture("defeat_exit_result")
    post_items, post_img = load_fixture("defeat_after_game_over")
    ex_items, ex_img = load_fixture("miriade_ex_popup")
    ex_deploy_items, ex_deploy_img = load_fixture("miriade_deploy_screen")

    # 檢查 1: 真實出擊畫面識別與出擊點擊
    c_deploy = FakeClient([(deploy_items, deploy_img)])
    nav_res = Z.navigate_to_zen_battle(c_deploy, max_steps=1)
    check("識別出擊畫面回傳 FRESH", nav_res == "FRESH")
    check("點擊開啟寶箱+2卡片正中心 (0.138, 0.667)", len(c_deploy.taps) >= 2 and near(c_deploy.taps[0], (0.138, 0.667)))
    check("點擊出擊 (0.498, 0.755)", len(c_deploy.taps) >= 1 and near(c_deploy.taps[-1], (0.498, 0.755)))

    # 檢查 1b: EX 降臨彈窗（米莉雅德降臨）識別與安全關閉
    c_ex = FakeClient([(ex_items, ex_img)])
    ex_closed = Z._tap_tip_ok(c_ex, ex_items)
    check("辨識並關閉米莉雅德 EX 降臨公告彈窗", ex_closed is True)
    check("點擊 OK (0.498, 0.630)", len(c_ex.taps) >= 1 and near(c_ex.taps[-1], (0.498, 0.630)))

    # 檢查 1c: EX 出擊畫面識別與導航
    check("辨識 EX 出擊畫面 (米莉雅德)", Z.is_ex_deploy_screen(ex_deploy_items) is True)
    c_ex_dep = FakeClient([(ex_deploy_items, ex_deploy_img)])
    nav_ex = Z.navigate_to_ex_battle(c_ex_dep, max_steps=1)
    check("EX 出擊導航回傳 FRESH", nav_ex == "FRESH")
    check("EX 點擊出擊 (0.498, 0.755)", len(c_ex_dep.taps) >= 1 and near(c_ex_dep.taps[-1], (0.498, 0.755)))

    # 檢查 1d: 出擊畫面隊伍切換 (隊伍1 -> 隊伍2)
    c_sw = FakeClient([])
    sw_ok = Z.switch_to_deck(c_sw, 2, ex_deploy_items)
    check("switch_to_deck 成功觸發滑動換隊", sw_ok is True and len(c_sw.drags) == 1)

    # 檢查 2: 戰敗對話框識別與退場
    check("辨識戰敗彈窗", Z.is_defeat_retry_dialog(retry_items) is True)

    # 檢查 2b: 怪物箱已滿安全防護（不花寶珠擴充、安全中斷）
    box_full_items = [
        T("怪物箱已滿", 0.500, 0.421),
        T("已超載5體怪物。", 0.505, 0.467),
        T("請擴充怪物箱、進行合成或賣掉怪物，", 0.480, 0.512),
        T("擴充", 0.241, 0.609),
        T("合成", 0.500, 0.608),
        T("出售", 0.754, 0.609),
        T("主選單", 0.085, 0.943),
    ]
    check("辨識怪物箱已滿彈窗", Z.is_box_full(box_full_items) is True)
    c_box = FakeClient([(box_full_items, None)])
    res_box = Z.navigate_to_zen_battle(c_box, max_steps=1)
    check("怪物箱已滿時安全中斷 (回傳 None)", res_box is None)
    check("怪物箱已滿時零點擊（絕不碰擴充）", len(c_box.taps) == 0)
    lobby_items = [T("主選單", 0.085, 0.943), T("怪彈探險團", 0.172, 0.757)]
    c_defeat = FakeClient([
        (retry_items, retry_img),
        (exit_items, exit_img),
        (post_items, post_img),
        (lobby_items, None),
    ])
    Z.SESSION["runs_failed"] = 0
    res_defeat = Z.handle_defeat_retreat(c_defeat, retry_items)
    check("handle_defeat_retreat 回傳 True", res_defeat is True)
    check("runs_failed 正確累計 1", Z.SESSION["runs_failed"] == 1)
    check("點擊『否』 (0.694, 0.576)", len(c_defeat.taps) >= 1 and near(c_defeat.taps[0], (0.694, 0.576)))
    check("點擊 GAME OVER 中央 (0.500, 0.650)", len(c_defeat.taps) >= 2 and near(c_defeat.taps[1], (0.500, 0.650)))

    # 檢查 3: 幫手適合度 1~5 號優先選取
    dummy_img = Image.new("RGB", (552, 1200), (0, 0, 0))
    helper_screen = ([
        T("選擇幫手", 0.5, 0.185),
        T("大家的過關怪物", 0.5, 0.25),
        T("階級：804", 0.27, 0.666),
        T("破邪之厄爾", 0.31, 0.680),
        T("貫通", 0.23, 0.738),
        T("階級：942", 0.27, 0.775),
        T("岡格尼爾α", 0.34, 0.791),
    ], dummy_img)
    orig_read_rank = Z.read_helper_rank_v2
    try:
        ranks_seq = [2, 1]
        Z.read_helper_rank_v2 = lambda im, cy: ranks_seq.pop(0) if ranks_seq else None
        c_helper = FakeClient([helper_screen])
        Z.select_best_helper(c_helper, helper_screen[0])
        check("選取適合度排名 <= 5 之幫手", len(c_helper.taps) == 1 and near(c_helper.taps[0], (0.50, 0.82)))

        # 檢查 3b: 預設嚴禁使用幫手罐，未識別出排名時直接選取榜首首位 (不耗罐)
        Z.read_helper_rank_v2 = lambda im, cy: None
        c_nocan = FakeClient([helper_screen])
        Z.select_best_helper(c_nocan, helper_screen[0])
        check("預設嚴禁消耗幫手罐，直接選取名單首位幫手", len(c_nocan.taps) == 1 and near(c_nocan.taps[0], (0.50, 0.711)))
    finally:
        Z.read_helper_rank_v2 = orig_read_rank

    # 檢查 4: 零寶珠防護（幫手罐重置對話框出現付費拒絕點擊）
    c_danger = FakeClient([
        ([
            T("再次使用幫手", 0.5, 0.35),
            T("寶石不足，前往商店購買", 0.5, 0.50),
            T("購買", 0.7, 0.68),
            T("關閉", 0.5, 0.80),
        ], dummy_img)
    ])
    refresh_ok = Z._refresh_helpers_with_can(c_danger)
    check("幫手罐付費彈窗拒絕操作", refresh_ok is False)

    # 檢查 5: 戰術彈道演算 (compute_zen_tactical_aim)
    # 情況 A: 開局第 1 回合貫穿ぷよリン與鯊魚展開加速壁
    ux_a, uy_a, desc_a = Z.compute_zen_tactical_aim(
        active_slot=1, ax=0.25, ay=0.75, cur_pos={}, slot_memory={}, is_boss=False, hp_ratio=1.0, turn_count=1
    )
    check("開局優先貫穿ぷよリン展開加速壁", "加速壁" in desc_a)
    check("發射向量向上", uy_a < 0)

    # 情況 B: 小怪後續回合狹角縱向穿板擊殺內部弱點
    ux_b, uy_b, desc_b = Z.compute_zen_tactical_aim(
        active_slot=2, ax=0.40, ay=0.70, cur_pos={}, slot_memory={}, is_boss=False, hp_ratio=0.85, turn_count=3
    )
    check("小怪後續回合狹角踩板直貫弱點", "狹角縱向" in desc_b)
    check("保持縱向狹角 (abs(ux) <= 0.45)", abs(ux_b) <= 0.45)

    # 情況 C: Boss 戰下半部狹角縱向往返 (踩多塊弱點面板 + 貫穿內部弱點)
    ux_c, uy_c, desc_c = Z.compute_zen_tactical_aim(
        active_slot=3, ax=0.35, ay=0.68, cur_pos={}, slot_memory={}, is_boss=True, hp_ratio=0.90, turn_count=5
    )
    check("Boss 戰狹角縱向往返踩弱點面板", "狹角縱向" in desc_c and "Boss" in desc_c)
    check("向上縱向角度 (uy < 0 且 abs(ux) <= 0.45)", uy_c < 0 and abs(ux_c) <= 0.45)

    # 情況 D: Boss 戰上半部狹角向下縱向往返 (非近身)
    ux_d, uy_d, desc_d = Z.compute_zen_tactical_aim(
        active_slot=4, ax=0.20, ay=0.20, cur_pos={}, slot_memory={}, is_boss=True, hp_ratio=0.90, turn_count=6
    )
    check("Boss 戰上半部狹角向下縱向往返", uy_d > 0 and abs(ux_d) <= 0.45)

    # 情況 E: Boss 戰近身弱點微斜往復貫通
    ux_e, uy_e, desc_e = Z.compute_zen_tactical_aim(
        active_slot=2, ax=0.48, ay=0.32, cur_pos={}, slot_memory={}, is_boss=True, hp_ratio=0.90, turn_count=7
    )
    check("近身 Boss 內部弱點微斜往復貫通", "微斜往復" in desc_e)

    # 檢查 6: 米莉雅德 EX 專屬戰術彈道
    # 情況 M1: 小怪回合穿過隊友加攻
    ux_m1, uy_m1, desc_m1 = Z.compute_miriade_tactical_aim(
        active_slot=1, ax=0.20, ay=0.70, cur_pos={}, slot_memory={2: (0.40, 0.40)}, is_boss=False, hp_ratio=0.90, turn_count=1
    )
    check("米莉雅德小怪回合碰觸隊友加攻", "碰觸隊友" in desc_m1)

    # 情況 M2: 低血量緊急蹭側壁 HW 回血
    ux_m2, uy_m2, desc_m2 = Z.compute_miriade_tactical_aim(
        active_slot=1, ax=0.20, ay=0.70, cur_pos={}, slot_memory={2: (0.40, 0.40)}, is_boss=False, hp_ratio=0.45, turn_count=2
    )
    check("米莉雅德低血量蹭側壁HW", "HW" in desc_m2)

    # 情況 M3: 王關碰觸隊友加攻貫穿內部弱點
    ux_m3, uy_m3, desc_m3 = Z.compute_miriade_tactical_aim(
        active_slot=1, ax=0.20, ay=0.70, cur_pos={}, slot_memory={2: (0.50, 0.35)}, is_boss=True, hp_ratio=0.90, turn_count=3
    )
    check("米莉雅德王關碰觸隊友加攻貫穿內部弱點", "米莉雅德" in desc_m3 and "弱點" in desc_m3)

    # 總結
    total_checks = 26
    print(f"\n{len(FAILS)} 項失敗, {total_checks - len(FAILS)}/{total_checks} 通過")
    if FAILS:
        sys.exit(1)
    else:
        print("ALL TESTS PASSED")
        sys.exit(0)


if __name__ == "__main__":
    main()
