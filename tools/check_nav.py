"""
上手機前的自動關卡（AGENTS.md 規定：任何腳本改動都要先跑過這支）。

檢查：
1. 專案根目錄所有 .py 能編譯。
2. 導航函式（navigate_*）裡不准直接 client.tap / client.drag：
   點擊一律走會寫日誌的包裝（nav_tap / tap）。真的需要直接點的那一行，
   行尾要加註解 `# nav-tap-ok: 原因`。
3. 每個 tools/test_*_nav.py 都要讀 tools/fixtures/ 的真實畫面
   （手動重建的畫面可以有，但要另外標明，不能只有手動重建的）。
4. 並行跑 tools/test_*.py（不含 tools/legacy_tests/；那裡的舊測試只有 --include-legacy 才跑），全部通過。
   每支測試各自一個暫存資料夾（裝置鎖、出手紀錄、寶珠帳本、階級、隊伍小圖、TMPDIR），跑完就刪。
6. 測試前後真正的 shots.jsonl／runs.jsonl 一模一樣（測試的紀錄寫到暫存資料夾）。
5. 用裝置層（bond_devices.Device）的腳本不准繞過它直接送觸控（dev.m.sh("...touch...")、dev._tap、dev._drag）：
   那樣不會寫點擊日誌，也只能在單一裝置跑。要用 dev.tap / dev.drag / dev.hold。

用法：
  python3 tools/check_nav.py                    完整（= --full）：靜態檢查＋並行跑所有現役測試
  python3 tools/check_nav.py --include-legacy   再加 tools/legacy_tests/ 的舊測試（8 支）；靜態檢查仍只掃現役路徑，不掃 legacy/
  python3 tools/check_nav.py --fast [檔案...]    只跑受影響的測試（沒給檔案就看 git 改動）；不能取代 --full
                                                 沒改到戰鬥核心（BATTLE_CORE）不跑 test_battle_rules，
                                                 沒改到路線核心（ROUTE_CORE）不跑 test_route；改到測試檔本身照跑
  python3 tools/check_nav.py --check-redline    只判斷 git 改動有沒有碰到紅線檔，不跑測試
結束碼：0 = 通過／放行；1 = 靜態檢查或測試沒過；2 = 觸及紅線（要人工／Opus 審查）或讀不到 git 改動
"""
import argparse
import ast
import glob
import os
import py_compile
import shutil
import subprocess
import tempfile
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, "tools")
FAILS = []
WARNS = []
# 舊腳本：目前沒在用。點擊日誌的檢查只顯示警告；要再拿來刷關前必須先改到通過。
# （farm_asagiri.py、runner.py、reward_screens.py 已在 2026-12-07 封存到 legacy/，靜態檢查不掃 legacy/。）
LEGACY = {"farm_fight.py"}

# 舊測試：預設不跑，--include-legacy 才跑。以 tools/legacy_tests/ 目錄為準（2026-12-07 搬入）；
# 目錄不存在時才用這份清單當後備（舊測試還在 tools/ 底下的情況）。
LEGACY_DIR = os.path.join(TOOLS, "legacy_tests")
_LEGACY_TESTS_FALLBACK = {"test_373_nav.py", "test_fujin_nav.py", "test_zen_nav.py", "test_reizetsu_nav.py",
                          "test_reizetsu_helper_nav.py", "test_library_nav.py", "test_gacha_signin_nav.py",
                          "test_rewards_nav.py"}


def _legacy_dir_tests():
    return {os.path.basename(p) for p in glob.glob(os.path.join(LEGACY_DIR, "test_*.py"))}


LEGACY_TESTS = _legacy_dir_tests() | _LEGACY_TESTS_FALLBACK

# LPT：最慢的先送出（2026-12-06 實測順序），其餘照名稱。
SLOW_FIRST = ["test_battle_rules.py", "test_coop_nav.py", "test_bond_nav.py", "test_battle_flow.py",
              "test_phone_save_guard_all.py", "test_route.py"]
# 會互踩、必須同組依序跑的測試（每組一個 list，組內照列的順序跑；有共同成員的組會合併）。
# 依據：2026-12-06 用 audit hook 追蹤 31 支測試對 tools/fixtures/ 的寫入／列目錄／glob。
#   寫入者只有 bond_devices.zoom_items（bond_devices.py:99）：在來源圖旁邊寫 <png>_zoom.png、辨識完再刪。
#   位置寫死在來源圖旁，沒有環境變數能改（bond_devices.py 是紅線檔、不改），所以只能串行。
#   - test_event_nav.py → ms/battle/loop.py:409 zoom_items(training/demo/iphone8/121807.png)（2026-12-07 主迴圈從 farm_training.py 搬來）
#       → 暫時出現 training/demo/iphone8/121807_zoom.png
#     test_training_nav.py:274 glob(training/demo/iphone8/1218*.png) → 撈到後 deck_slot 開圖時已被刪
#       （2026-12-06 --full 實際失敗：FileNotFoundError 121807_zoom.png）
#     test_battle_rules.py:76 glob(training/demo/iphone8/*.png)（檔名前 6 碼 >= 121755）、:221（121801～121900）
#       → 同樣會撈到 121807_zoom.png，是真正的衝突方（不是只因為慢才放進來）
#     → 三支同組。event_nav 約 10 秒、training_nav 約 2 秒，排在 battle_rules（約 172 秒）前，總牆鐘約多 12 秒。
# 不用分組（追蹤過、不會撈到 *_zoom.png）：
#   - test_bond_nav.py：zoom_items 寫 bond/live1118/iphone8_2nd_hidden_{1,2}_zoom.png、bond/live1204/iphone7_tip_no_ok_zoom.png；
#     別支只有 test_fixed_care.py glob 「**/*.vision.json」掃到這些目錄，副檔名對不上。
#   - test_coop_nav.py：zoom_items 寫 coop/main16pm_room_list_roa_zoom.png；
#     test_fixed_care.py 只 glob coop/*badge_full*.vision.json、**/*.vision.json，對不上。
#   - 8 支舊測試：沒有寫 fixtures，也沒有列上述寫入目錄的 *.png。
# - test_vision_detector.py → test_smart_live_1207.py：不是互寫檔案，是 CPU。後者（約 35～48 秒，ONNX＋大量模擬）和前者的
#   「單幀延遲中位數 < 50 ms」量測同時跑時，2026-12-07 完整檢查量到 78／55 ms（單獨跑 21.5 ms；沒有後者時 25 支全過）。
#   同一個 worker、延遲先量完再跑後者（這組照名稱排在最後，牆鐘被 battle_rules 蓋住）。
SERIAL_GROUPS = [
    ["test_event_nav.py", "test_training_nav.py", "test_battle_rules.py"],
    ["test_vision_detector.py", "test_smart_live_1207.py"],
]
# 獨佔清單：清單內的測試先單獨跑（此時沒有任何其他測試在跑），跑完才並行其餘。
# test_vision_detector 的「單幀延遲中位數 < 50 ms」是 CPU 敏感基準（單獨 21～30 ms，與重測試並行量到 87～91 ms）；門檻不放寬。
EXCLUSIVE_TESTS = ["test_vision_detector.py"]
TEST_TIMEOUT = 900   # test_battle_rules 單獨約 190 秒；Mac 同時在跑別的工作時會超過 300 秒（2027-01-02）

# 紅線檔：改到就要使用者或 opus-worker 審 diff（AGENTS.md 第 2 節）。ms/... 是未來路徑。
# Phase 3B：實體檔已搬進 ms/，根目錄同名檔只剩別名 shim；舊檔名保留（保護範圍只增不減），實體檔一律列入。
REDLINE = {"bond_devices.py", "account_runner.py", "bond_screens.py", "farm_373.py", "orb_ledger.py",
           "ms/core/safety.py", "ms/battle/loop.py", "ms/core/devices.py", "ms/core/runner.py", "ms/screens/common.py",
           "ms/core/orbs.py", "ms/battle/collect.py", "ms/battle/friend_trial.py",
           "ms/battle/tap_guard.py",
           "ms/battle/ss.py",       # 全自動 SS 的點擊（2026-12-11 從紅線檔 loop.py 抽出）
           "ms/battle/gauge.py",    # 聚能：拉弓總按壓、放手後的驗證截圖（2026-12-11）
           "ms/battle/aim_probe.py"}    # 找不到球時拉弓看箭頭：會碰螢幕（2026-12-22）

# 戰鬥核心 = test_battle_rules.py 直接 import 的模組；--fast 沒改到這些就不跑 test_battle_rules。
BATTLE_CORE = {"ball_tracker.py", "battle_eyes.py", "battle_review.py", "battle_view.py", "bond_devices.py",
               "event_screens.py", "farm_training.py", "ms/battle/loop.py", "route_planner.py", "shot_log.py", "tactics.py",
               "turn_view.py",
               # Phase 3B 實體檔（比對的是相對專案根的完整路徑，不是 basename；舊名是 shim，保留）
               "ms/battle/tracker.py", "ms/battle/eyes.py", "ms/battle/review.py", "ms/battle/view.py",
               "ms/core/devices.py", "ms/screens/event.py", "ms/battle/planner.py", "ms/battle/shot_log.py",
               "ms/battle/tactics.py", "ms/battle/turn.py",
               # 預設 ONNX 模型（2026-12-10 起 v3 有 ally，Eyes.see 的 ONNX消除法會用；換檔就要重跑 test_battle_rules）
               "assets/vision/board_v3.onnx", "assets/vision/board_v3.json",
               # 2026-12-13 隊伍列 hud：Eyes.see 輪到誰會用（eyes 也 import ss 記前後兩張）
               "ms/battle/hud.py", "assets/vision/hud_v1.onnx", "assets/vision/hud_v1.json", "ms/battle/ss.py"}

# 路線核心 = test_route.py 直接 import、且屬於路線規劃／物理／錄影判讀的模組；--fast 沒改到這些就不跑 test_route（約 40 秒）。
# test_route 另外 import 的 web_console / farm_coop / event_screens / bond_devices 是 hub／流程模組，不算（2026-12-06 使用者決定）。
ROUTE_CORE = {"route_planner.py", "terrain.py", "ball_tracker.py", "battle_eyes.py", "battle_view.py", "shot_log.py",
              "tools/bounce_stats.py", "tools/compare_film.py", "tools/enemy_contacts.py", "tools/film_frames.py",
              "tools/freeze_eval.py", "tools/hitbox_points.py", "tools/score_route.py", "tools/track_film.py",
              # Phase 3B 實體檔（舊名是 shim，保留）
              "ms/battle/planner.py", "ms/battle/terrain.py", "ms/battle/tracker.py", "ms/battle/eyes.py",
              "ms/battle/view.py", "ms/battle/shot_log.py"}

# 模組（相對專案根）→ 直接 import 它的測試（AST 掃描，2026-12-06）。--fast 用。
TEST_MAP = {
    'account_runner.py': ['test_account_runner.py', 'test_devlock.py', 'test_keep_open.py', 'test_phone_save_guard.py', 'test_phone_save_guard_all.py', 'test_kept_saveback.py', 'test_xs_phone.py'],
    'ball_tracker.py': ['test_battle_flow.py', 'test_battle_rules.py', 'test_battle_view.py', 'test_route.py'],
    'battle_eyes.py': ['test_battle_flow.py', 'test_battle_rules.py', 'test_bond_nav.py', 'test_event_nav.py',
                       'test_route.py'],
    'battle_review.py': ['test_battle_rules.py'],
    'battle_view.py': ['test_battle_flow.py', 'test_battle_rules.py', 'test_battle_view.py', 'test_bond_nav.py',
                       'test_route.py', 'test_vision_detector.py', 'test_smart_live_1207.py'],
    'bond_devices.py': ['test_battle_flow.py', 'test_battle_rules.py', 'test_battle_view.py', 'test_bond_nav.py',
                        'test_coop_nav.py', 'test_devlock.py', 'test_ios_home_nav.py',
                        'test_library_unified_nav.py', 'test_route.py', 'test_team_snap_nav.py',
                        'test_training_nav.py'],
    'bond_screens.py': ['test_battle_view.py', 'test_bond_nav.py', 'test_coop_nav.py', 'test_ios_home_nav.py',
                        'test_rewards_nav.py'],
    'coop_screens.py': ['test_coop_nav.py', 'test_coop_think.py'],
    'event_screens.py': ['test_battle_rules.py', 'test_bond_nav.py', 'test_coop_nav.py', 'test_event_nav.py',
                         'test_library_unified_nav.py', 'test_route.py'],
    'farm_373.py': ['test_373_nav.py', 'test_bond_nav.py', 'test_fujin_nav.py', 'test_library_nav.py',
                    'test_reizetsu_nav.py', 'test_training_nav.py', 'test_zen_nav.py', 'test_phone_save_guard_all.py'],
    'farm_bond.py': ['test_aim_probe.py', 'test_phone_link_gate.py', 'test_msswitch_status.py', 'test_terms_update.py', 'test_bond_nomain.py', 'test_ipad_portrait.py', 'test_battle_flow.py', 'test_bond_nav.py', 'test_ss_all.py', 'test_phone_save_guard_all.py', 'test_kept_saveback.py', 'test_xs_phone.py'],
    'farm_coop.py': ['test_aim_probe.py', 'test_gauge.py', 'test_battle_flow.py', 'test_coop_nav.py', 'test_coop_think.py', 'test_event_nav.py', 'test_route.py', 'test_ss_all.py', 'test_hud_integration.py', 'test_dw_budget.py', 'test_phone_save_guard_all.py', 'test_unattended_edges.py', 'test_kept_saveback.py', 'test_xs_phone.py'],
    'farm_event.py': ['test_gauge.py', 'test_coop_nav.py', 'test_event_nav.py', 'test_phone_save_guard.py', 'test_phone_save_guard_all.py', 'test_unattended_edges.py'],
    'farm_fujin.py': ['test_fujin_nav.py', 'test_phone_save_guard_all.py'],
    'farm_library.py': ['test_console_server.py', 'test_library_nav.py', 'test_phone_save_guard_all.py'],
    'farm_reizetsu.py': ['test_reizetsu_helper_nav.py', 'test_reizetsu_nav.py', 'test_phone_save_guard_all.py'],
    'farm_training.py': ['test_battle_flow.py', 'test_battle_rules.py', 'test_bond_nav.py', 'test_event_nav.py',
                         'test_training_nav.py', 'test_ss_all.py', 'test_phone_save_guard_all.py'],
    'farm_zen.py': ['test_zen_nav.py', 'test_phone_save_guard_all.py'],
    'friend_links.py': ['test_enhance_nav.py', 'test_friend_links_nav.py', 'test_phone_save_guard_all.py', 'test_xs_layout_nav.py'],
    'gacha_icon.py': ['test_gacha_signin_nav.py', 'test_rewards_nav.py'],
    'gacha_signin.py': ['test_enhance_nav.py', 'test_gacha_signin_nav.py', 'test_rewards_nav.py', 'test_phone_save_guard_all.py', 'test_xs_layout_nav.py'],
    'hero_check.py': ['test_hero_check_nav.py', 'test_phone_save_guard_all.py', 'test_xs_layout_nav.py'],
    'library_screens.py': ['test_library_unified_nav.py'],
    'ms/battle/loop.py': ['test_aim_probe.py', 'test_gauge.py', 'test_battle_flow.py', 'test_battle_rules.py', 'test_bond_nav.py', 'test_coop_nav.py',
                          'test_event_nav.py', 'test_route.py', 'test_training_nav.py', 'test_trap_collect.py',
                          'test_friend_trial.py', 'test_tap_guard.py', 'test_wave_step.py', 'test_ally_elim.py', 'test_ss_all.py', 'test_hud_integration.py', 'test_dw_budget.py', 'test_unattended_edges.py', 'test_ss_stage2_timing.py'],
    # 2026-12-11 全自動 SS（loop／farm_coop／farm_bond／farm_training 共用；會點擊，紅線檔）
    'ms/battle/ss.py': ['test_ss_all.py', 'test_smart_tactics.py', 'test_friend_trial.py', 'test_trap_collect.py', 'test_hud_integration.py', 'test_unattended_edges.py', 'test_ss_stage2_timing.py', 'test_ss_boss_bar.py'],
    # 2026-12-11 聚能：每台總按壓、放手後驗證 FANTASTIC、自動校正（loop／farm_coop 共用；裝置控制）
    'ms/battle/gauge.py': ['test_gauge.py', 'test_battle_flow.py', 'test_ss_all.py', 'test_coop_nav.py', 'test_event_nav.py'],
    'ms/core/safety.py': ['test_373_nav.py', 'test_battle_view.py', 'test_bond_nav.py', 'test_coop_nav.py',
                          'test_fujin_nav.py', 'test_ios_home_nav.py', 'test_library_nav.py', 'test_reizetsu_nav.py',
                          'test_rewards_nav.py', 'test_training_nav.py', 'test_zen_nav.py'],
    'ms_pilot/core/__init__.py': ['test_console_server.py'],
    'ms_pilot/core/client.py': ['test_phone_link_gate.py', 'test_keep_ipad.py', 'test_devlock.py'],
    'ms_pilot/core/physics.py': ['test_console_server.py'],
    'ms_pilot/core/vision.py': ['test_reizetsu_helper_nav.py'],
    'ms_pilot/modes/fast_farm.py': [],
    'orb_ledger.py': ['test_orbs_nav.py'],
    'rename_accounts.py': ['test_enhance_nav.py', 'test_rename_nav.py', 'test_phone_save_guard_all.py', 'test_xs_layout_nav.py', 'test_xs_rename.py'],
    'reward_screens.py': ['test_rewards_nav.py', 'test_xs_layout_nav.py'],           # 根目錄 shim（實體在 legacy/）
    'legacy/reward_screens.py': ['test_enhance_nav.py', 'test_rewards_nav.py', 'test_xs_layout_nav.py'],    # 2026-12-07 封存後的實體檔（舊名 shim 保留）
    'route_planner.py': ['test_battle_rules.py', 'test_route.py'],
    'shot_log.py': ['test_battle_flow.py', 'test_battle_rules.py', 'test_battle_view.py', 'test_bond_nav.py',
                    'test_event_nav.py', 'test_route.py'],
    'tactics.py': ['test_battle_rules.py', 'test_event_nav.py', 'test_training_nav.py'],
    'team_snap.py': ['test_team_snap_nav.py'],
    'terrain.py': ['test_route.py'],
    'tools/audit_replay.py': ['test_audit_replay.py', 'test_audit_bond_jpg.py'],
    'tools/bounce_stats.py': ['test_route.py'],
    'tools/compare_film.py': ['test_route.py'],
    'tools/enemy_contacts.py': ['test_route.py'],
    'tools/film_frames.py': ['test_route.py'],
    'tools/fixed_care.py': ['test_fixed_care.py'],
    'tools/freeze_eval.py': ['test_route.py'],
    'tools/hitbox_points.py': ['test_route.py'],
    'tools/score_route.py': ['test_route.py'],
    'tools/track_film.py': ['test_route.py'],
    'training_screens.py': ['test_bond_nav.py', 'test_coop_nav.py', 'test_hero_check_nav.py',
                            'test_ios_home_nav.py', 'test_library_unified_nav.py', 'test_training_nav.py'],
    'turn_view.py': ['test_battle_flow.py', 'test_battle_rules.py', 'test_training_nav.py'],
    # Phase 3B：實體檔搬進 ms/ 後的路徑（測試仍是 import 根目錄舊名 shim，所以清單照舊名；舊 key 保留給 shim 被改時用）
    'ms/battle/eyes.py': ['test_aim_probe.py', 'test_battle_flow.py', 'test_battle_rules.py', 'test_bond_nav.py', 'test_event_nav.py', 'test_route.py',
                          'test_device_y.py', 'test_wave_step.py', 'test_friend_trial.py', 'test_ally_elim.py', 'test_hud_integration.py'],
    'ms/battle/planner.py': ['test_battle_rules.py', 'test_route.py', 'test_smart_tactics.py', 'test_smart_live_1207.py', 'test_board_v2.py',
                             'test_trap_collect.py', 'test_traps_v3.py', 'test_weakpoint_first.py', 'test_terrain_policy.py', 'test_dw_budget.py'],
    'ms/battle/review.py': ['test_battle_rules.py'],
    'ms/battle/shot_log.py': ['test_gauge.py', 'test_battle_flow.py', 'test_battle_rules.py', 'test_battle_view.py', 'test_bond_nav.py', 'test_event_nav.py', 'test_route.py', 'test_unattended_edges.py'],
    'ms/battle/tactics.py': ['test_bond_nomain.py', 'test_battle_rules.py', 'test_event_nav.py', 'test_training_nav.py', 'test_smart_tactics.py',
                             'test_trap_collect.py', 'test_friend_trial.py', 'test_terrain_policy.py'],
    # 2026-12-11 球能力代碼表（route.skills；tactics.ball_kind、planner.terrain_policy、指揮艙打法卡都用）
    'ms/battle/skills.py': ['test_terrain_policy.py', 'test_console_server.py', 'test_smart_tactics.py', 'test_event_nav.py'],
    # 2026-12-11 自動 SS 三段（off／stage1／stage2）正規化：指揮艙、farm_bond、farm_training 讀設定都用
    'ms/battle/ss_mode.py': ['test_console_server.py', 'test_ss_all.py', 'test_bond_nav.py', 'test_training_nav.py'],
    'ms/battle/terrain.py': ['test_route.py', 'test_smart_tactics.py', 'test_smart_live_1207.py', 'test_board_v2.py', 'test_traps_v3.py', 'test_heart_panel.py', 'test_terrain_policy.py'],
    # 2026-12-07 智慧戰術（aim="smart"）：smart.py（測試本身改了走「測試本身」分支）
    'ms/battle/smart.py': ['test_bond_nomain.py', 'test_smart_tactics.py', 'test_smart_live_1207.py', 'test_countdown.py', 'test_board_v2.py',
                           'test_trap_collect.py', 'test_traps_v3.py', 'test_weakpoint_first.py', 'test_terrain_policy.py', 'test_dw_budget.py'],
    # 2026-12-08 陷阱收集（collect.py，會決定拉弓方向；紅線檔）
    'ms/battle/collect.py': ['test_trap_collect.py', 'test_friend_trial.py', 'test_wave_step.py'],
    # 2026-12-08 弱關 BOSS 友情試打（friend_trial.py，會決定拉弓方向、不放 SS；紅線檔）
    'ms/battle/friend_trial.py': ['test_friend_trial.py', 'test_wave_step.py'],
    # 2026-12-08 連點沒進展即停（tap_guard.py，loop 點擊前呼叫；AGENTS 紅線 5 SAME_TAP_LIMIT）
    'ms/battle/tap_guard.py': ['test_tap_guard.py', 'test_event_nav.py', 'test_training_nav.py', 'test_battle_flow.py'],
    # 2026-12-08 血量／愛心判斷（hp.py）；Milestone 5
    'ms/battle/hp.py': ['test_board_v2.py', 'test_trap_collect.py', 'test_dw_budget.py'],
    # 2026-12-08 上方紫色大血條讀值（boss_hp.py；只讀圖）
    'ms/battle/boss_hp.py': ['test_boss_hp.py', 'test_friend_trial.py', 'test_ss_boss_bar.py'],
    # 2026-12-08 敵人攻擊倒數（countdown.py；測試本身改了走「測試本身」分支）
    'ms/battle/countdown.py': ['test_countdown.py'],
    'ms/battle/tracker.py': ['test_battle_flow.py', 'test_battle_rules.py', 'test_battle_view.py', 'test_route.py'],
    'ms/battle/turn.py': ['test_battle_flow.py', 'test_battle_rules.py', 'test_training_nav.py', 'test_ally_elim.py', 'test_coop_think.py', 'test_hud_integration.py'],
    'ms/battle/view.py': ['test_battle_flow.py', 'test_battle_rules.py', 'test_battle_view.py', 'test_bond_nav.py', 'test_route.py',
                          'test_vision_detector.py', 'test_smart_live_1207.py', 'test_device_y.py', 'test_trap_collect.py',
                          'test_boss_hp.py', 'test_friend_trial.py', 'test_ally_elim.py'],
    # 2026-12-07 ONNX 盤面偵測：只有 view.targets 在沒有 BOSS 樣板的關卡用到；模型檔、說明檔改了也要重跑
    'ms/battle/detector.py': ['test_vision_detector.py', 'test_smart_live_1207.py', 'test_board_v2.py', 'test_ally_elim.py'],
    'assets/vision/board_v1.onnx': ['test_vision_detector.py', 'test_smart_live_1207.py'],
    'assets/vision/board_v1.json': ['test_vision_detector.py', 'test_smart_live_1207.py'],
    'assets/vision/board_v2.onnx': ['test_vision_detector.py', 'test_smart_live_1207.py', 'test_board_v2.py'],
    'assets/vision/board_v2.json': ['test_vision_detector.py', 'test_smart_live_1207.py', 'test_board_v2.py'],
    # 2026-12-10 board_v3（v2 的 11 類＋ally；ONNX消除法 eyes._eliminate 用；現在是預設模型）：檔案進來時這些都要重跑。
    # test_board_v2 釘在 MS_BOARD_MODEL=v2，測不到 v3；test_battle_rules／test_battle_flow 用預設模型跑真圖 Eyes.see
    # （v3 上線時 test_battle_rules 的部分球圖兩項就是這樣漏掉的），所以 v3 檔也算戰鬥核心（BATTLE_CORE）。
    'assets/vision/board_v3.onnx': ['test_vision_detector.py', 'test_smart_live_1207.py', 'test_board_v2.py', 'test_ally_elim.py',
                                    'test_traps_v3.py', 'test_battle_rules.py', 'test_battle_flow.py'],
    'assets/vision/board_v3.json': ['test_vision_detector.py', 'test_smart_live_1207.py', 'test_board_v2.py', 'test_ally_elim.py',
                                    'test_traps_v3.py', 'test_battle_rules.py', 'test_battle_flow.py'],
    'ms/core/devices.py': ['test_aim_probe.py', 'test_phone_link_gate.py', 'test_keep_ipad.py', 'test_bond_nomain.py', 'test_ipad_portrait.py', 'test_gauge.py', 'test_battle_flow.py', 'test_battle_rules.py', 'test_battle_view.py', 'test_bond_nav.py', 'test_coop_nav.py', 'test_devlock.py', 'test_ios_home_nav.py', 'test_library_unified_nav.py', 'test_route.py', 'test_team_snap_nav.py', 'test_training_nav.py', 'test_device_y.py', 'test_boss_hp.py',
                          'test_friend_trial.py', 'test_ally_elim.py', 'test_hud_integration.py', 'test_unattended_edges.py', 'test_capture_retention.py', 'test_purge_captures.py',
                          'test_xs_layout_nav.py'],          # 2026-12-16 XS 書庫位置、team_swipe
    'ms/core/orbs.py': ['test_orbs_nav.py'],
    'ms/core/cli.py': ['test_phone_save_guard_all.py', 'test_phone_save_guard.py'],      # 參數防呆（每支會動手機的腳本共用）
    'tools/no_phone.py': ['test_phone_save_guard_all.py', 'test_phone_save_guard.py', 'test_unattended_edges.py'],
    'ms/core/backup.py': ['test_backup.py'],
    'ms/core/phone_link.py': ['test_phone_link.py', 'test_console_server.py', 'test_phone_save_guard_all.py'],
    'ms/core/runner.py': ['test_account_runner.py', 'test_devlock.py', 'test_keep_open.py', 'test_phone_save_guard.py', 'test_phone_save_guard_all.py', 'test_unattended_edges.py', 'test_kept_saveback.py', 'test_xs_phone.py'],
    'ms/core/capture_retention.py': ['test_capture_retention.py', 'test_purge_captures.py'],
    'ms/core/team_snap.py': ['test_team_snap_nav.py'],
    'ms/screens/common.py': ['test_lobby_count.py', 'test_terms_update.py', 'test_bond_nomain.py', 'test_enhance_nav.py', 'test_box_care.py', 'test_fixed_care.py', 'test_battle_view.py', 'test_bond_nav.py', 'test_coop_nav.py', 'test_ios_home_nav.py', 'test_rewards_nav.py',
                             'test_bond_pw_slide.py', 'test_coop_think.py', 'test_unattended_edges.py',
                             'test_xs_layout_nav.py'],       # 2026-12-16 header_name 後備帶、tab_bar
    'ms/screens/coop.py': ['test_lobby_count.py', 'test_enhance_nav.py', 'test_box_care.py', 'test_fixed_care.py', 'test_coop_nav.py', 'test_coop_think.py', 'test_unattended_edges.py'],   # 2026-12-11 狀態短句、戰鬥 why
    'ms/screens/event.py': ['test_terms_update.py', 'test_enhance_nav.py', 'test_battle_rules.py', 'test_bond_nav.py', 'test_coop_nav.py', 'test_event_nav.py', 'test_library_unified_nav.py', 'test_route.py',
                            'test_weakpoint_first.py',      # 2026-12-10 load_stage 帶 smart_rules（多弱點同時打）
                            'test_unattended_edges.py',
                            'test_terrain_policy.py',       # 2026-12-11 load_stage 帶 route.skills
                            'test_xs_layout_nav.py'],       # 2026-12-16 XS 出擊道具、team_check
    'ms/screens/library.py': ['test_enhance_nav.py', 'test_library_unified_nav.py', 'test_unattended_edges.py', 'test_xs_layout_nav.py'],
    'ms/screens/training.py': ['test_terms_update.py', 'test_enhance_nav.py', 'test_helper_fold_1222.py', 'test_bond_nav.py', 'test_coop_nav.py', 'test_hero_check_nav.py', 'test_ios_home_nav.py', 'test_library_unified_nav.py', 'test_training_nav.py', 'test_unattended_edges.py', 'test_xs_layout_nav.py'],
    # 2026-12-10 愛心框樣板偵測（terrain.find_heart_panels）：樣板檔、建樣板工具、ONNX消除法評估工具、指揮艙頁面
    'assets/terrain/heart_panel_w750.npz': ['test_heart_panel.py'],
    'tools/build_heart_panel_template.py': ['test_heart_panel.py'],
    'tools/eval_ally_elim.py': ['test_ally_elim.py'],
    # 2026-12-22 找不到自己的球：拉弓看箭頭（會碰螢幕；裝置控制，紅線檔）
    'ms/battle/aim_probe.py': ['test_aim_probe.py', 'test_bond_nav.py', 'test_coop_nav.py', 'test_battle_flow.py'],
    'ms/battle/arrow.py': ['test_aim_probe.py'],
    'tools/eval_aim_arrow.py': ['test_aim_probe.py'],
    'console.html': ['test_console_logbar.py', 'test_console_server.py'],
    # 2026-12-13 戰鬥隊伍列 hud（hud.py＋hud_v1 模型）：輪到誰（eyes）、思考中（farm_coop）、SS 三段（ss）、省 OCR（eyes.HudGate）都用
    'ms/battle/hud.py': ['test_hud_classifier.py', 'test_hud_integration.py', 'test_ss_all.py', 'test_battle_rules.py', 'test_battle_flow.py',
                         'test_coop_think.py', 'test_ally_elim.py', 'test_unattended_edges.py'],
    'assets/vision/hud_v1.onnx': ['test_hud_classifier.py', 'test_hud_integration.py', 'test_ss_all.py', 'test_battle_rules.py',
                                  'test_battle_flow.py', 'test_coop_think.py', 'test_ally_elim.py'],
    'assets/vision/hud_v1.json': ['test_hud_classifier.py', 'test_hud_integration.py', 'test_ss_all.py', 'test_battle_rules.py',
                                  'test_battle_flow.py', 'test_coop_think.py', 'test_ally_elim.py'],
    'web_console.py': ['test_assist_console.py', 'test_console_logbar.py', 'test_console_server.py', 'test_create_stage.py',
                       'test_event_nav.py', 'test_library_unified_nav.py', 'test_route.py', 'test_smart_tactics.py', 'test_capture_retention.py', 'test_purge_captures.py',
                       'test_phone_link.py', 'test_xs_phone.py'],      # STOP_KINDS：XS 找不到遊戲容器要判成 unchecked
}


def fail(msg):
    FAILS.append(msg)
    print("FAIL", msg)


# ---------------- 靜態檢查 ----------------
def _src_files():
    """根目錄 *.py ＋ ms/**/*.py（靜態檢查範圍）。"""
    return sorted(glob.glob(os.path.join(ROOT, "*.py"))
                  + glob.glob(os.path.join(ROOT, "ms", "**", "*.py"), recursive=True))


def check_compile():
    for p in _src_files():
        try:
            py_compile.compile(p, doraise=True)
        except py_compile.PyCompileError as e:
            fail(f"編譯失敗 {os.path.relpath(p, ROOT)}: {e.msg.strip().splitlines()[-1]}")


def check_nav_taps():
    for p in sorted(glob.glob(os.path.join(ROOT, "farm_*.py"))):
        src = open(p, encoding="utf-8").read()
        lines = src.splitlines()
        tree = ast.parse(src)
        for fn in ast.walk(tree):
            if not (isinstance(fn, ast.FunctionDef) and fn.name.startswith("navigate")):
                continue
            # nested helper defs (nav_tap / tap) are the logging wrappers themselves
            wrappers = {n for n in ast.walk(fn) if isinstance(n, ast.FunctionDef) and n is not fn
                        and n.name in ("nav_tap", "tap")}
            inside_wrapper = set()
            for w in wrappers:
                inside_wrapper |= {id(n) for n in ast.walk(w)}
            for n in ast.walk(fn):
                if id(n) in inside_wrapper or not isinstance(n, ast.Call):
                    continue
                f = n.func
                if isinstance(f, ast.Attribute) and f.attr in ("tap", "drag") \
                        and isinstance(f.value, ast.Name) and f.value.id == "client":
                    line = lines[n.lineno - 1]
                    if "nav-tap-ok:" in line:
                        continue
                    if f.attr == "drag" and "log_msg" in "".join(lines[max(0, n.lineno - 3):n.lineno]):
                        continue  # scroll drags logged on the line(s) just above
                    msg = f"{os.path.basename(p)}:{n.lineno} {fn.name} 直接 client.{f.attr}，沒有經過寫日誌的包裝"
                    if os.path.basename(p) in LEGACY:
                        WARNS.append(msg)
                    else:
                        fail(msg)


def check_device_bypass():
    for p in _src_files():
        base = os.path.relpath(p, ROOT).replace(os.sep, "/")
        if base in ("bond_devices.py", "ms/core/devices.py"):   # 裝置層本身（Phase 3B 搬到 ms/core/devices.py）
            continue
        for n, line in enumerate(open(p, encoding="utf-8").read().splitlines(), 1):
            code = line.split("#", 1)[0]
            if "._tap(" in code or "._drag(" in code or (".m.sh(" in code and "touch" in code):
                fail(f"{base}:{n} 繞過裝置層直接送觸控（改用 dev.tap / dev.drag / dev.hold）")


def check_tests_use_fixtures(include_legacy=False):
    tests = sorted(glob.glob(os.path.join(TOOLS, "test_*_nav.py")))
    if include_legacy and os.path.isdir(LEGACY_DIR):   # 舊測試只在 --include-legacy 時一起檢查
        tests += sorted(glob.glob(os.path.join(LEGACY_DIR, "test_*_nav.py")))
    if not tests:
        fail("找不到任何 tools/test_*_nav.py")
    for t in tests:
        src = open(t, encoding="utf-8").read()
        if "fixtures" not in src:
            fail(f"{os.path.basename(t)} 沒有讀 tools/fixtures/ 的真實畫面")
    return tests


def run_static(include_legacy=False):
    check_compile()
    check_nav_taps()
    check_device_bypass()
    check_tests_use_fixtures(include_legacy)


REAL_LOGS = [os.path.join(ROOT, ".debug_captures", "shots", f) for f in ("shots.jsonl", "runs.jsonl")]


def snap(paths):
    """真正的出手紀錄和場次紀錄：大小和內容的雜湊。測試跑完要一模一樣。"""
    import hashlib
    out = {}
    for p in paths:
        out[p] = hashlib.sha256(open(p, "rb").read()).hexdigest() if os.path.exists(p) else "沒有這個檔"
    return out


# ---------------- 找測試 ----------------
def test_path(name):
    """測試檔名 → 實際路徑。tools/legacy_tests/ 裡有同名檔就用那裡的，否則在 tools/。"""
    p = os.path.join(LEGACY_DIR, name)
    if os.path.exists(p):
        return p
    return os.path.join(TOOLS, name)


def active_tests():
    """現役測試：只看 tools/test_*.py（不含 tools/legacy_tests/）。"""
    return sorted(os.path.basename(p) for p in glob.glob(os.path.join(TOOLS, "test_*.py"))
                  if os.path.basename(p) not in LEGACY_TESTS)


def legacy_tests():
    """舊測試：以 tools/legacy_tests/ 目錄為準；目錄沒有的才看後備清單（還留在 tools/ 的）。"""
    names = _legacy_dir_tests() | {n for n in _LEGACY_TESTS_FALLBACK if os.path.exists(os.path.join(TOOLS, n))}
    return sorted(names)


# ---------------- git 改動 ----------------
def _git(args, cwd):
    r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)}: {r.stderr.strip() or r.returncode}")
    return r.stdout


def git_changed():
    """改到的檔（相對專案根）：git diff HEAD（暫存＋未暫存，--no-renames 讓改名的舊路徑也列出）＋未追蹤檔。
    repo 根若在專案上層，路徑換算成相對專案根；專案外的檔丟掉。讀不到就丟 RuntimeError。"""
    top = _git(["rev-parse", "--show-toplevel"], ROOT).strip()
    raw = _git(["diff", "--name-only", "--no-renames", "-z", "HEAD"], top).split("\0")
    raw += _git(["ls-files", "--others", "--exclude-standard", "--full-name", "-z"], top).split("\0")
    out = set()
    for p in raw:
        if not p:
            continue
        rel = os.path.relpath(os.path.join(top, p), ROOT)
        if rel == ".." or rel.startswith(".." + os.sep):
            continue
        out.add(rel.replace(os.sep, "/"))
    return sorted(out)


def norm_arg(p):
    """--fast 給的路徑 → 相對專案根。接受相對專案根、相對目前資料夾或絕對路徑。"""
    if os.path.isabs(p):
        cand = p
    elif os.path.exists(os.path.join(ROOT, p)):
        cand = os.path.join(ROOT, p)
    elif os.path.exists(os.path.abspath(p)):
        cand = os.path.abspath(p)
    else:
        cand = os.path.join(ROOT, p)
    return os.path.relpath(cand, ROOT).replace(os.sep, "/")


def _imports_of(path):
    names = set()
    try:
        tree = ast.parse(open(path, encoding="utf-8").read())
    except Exception:
        return names
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            names |= {a.name for a in n.names}
        elif isinstance(n, ast.ImportFrom) and n.module:
            names.add(n.module)
            names |= {f"{n.module}.{a.name}" for a in n.names}
    return names


def scan_importers(rel):
    """對照表沒有的專案 .py：即時掃一次 tools/test_*.py 的 import，找直接 import 它的測試。"""
    mod = rel[:-3].replace("/", ".")
    if mod.endswith(".__init__"):
        mod = mod[: -len(".__init__")]
    cands = {mod}
    if mod.startswith("tools."):
        cands.add(mod[len("tools."):])   # 測試把 tools/ 加進 sys.path 後直接 import
    if mod.startswith("legacy."):
        cands.add(mod[len("legacy."):])  # 舊測試把 legacy/ 加進 sys.path 後直接 import
    files = glob.glob(os.path.join(TOOLS, "test_*.py"))
    if os.path.isdir(LEGACY_DIR):
        files += glob.glob(os.path.join(LEGACY_DIR, "test_*.py"))
    return sorted({os.path.basename(t) for t in files if _imports_of(t) & cands})


def select_fast(changed, include_legacy):
    """改動檔 → 要跑的測試。每個檔怎麼判斷都印出來。"""
    picked = set()
    notes = []
    for rel in changed:
        base = os.path.basename(rel)
        is_test = base.startswith("test_") and base.endswith(".py") \
            and os.path.dirname(rel) in ("tools", "tools/legacy_tests")
        if is_test:
            hit = [base]
            how = "測試本身"
        elif rel in TEST_MAP:
            hit = list(TEST_MAP[rel])
            how = "對照表"
            if not hit:
                notes.append(f"  {rel}: 對照表登記為沒有測試涵蓋 → 僅跑靜態檢查")
                continue
        elif rel.endswith(".py") and not rel.startswith("tools/fixtures/"):
            hit = scan_importers(rel)
            how = "對照表沒有，即時掃 import"
            if not hit:
                notes.append(f"  {rel}: 無對照、也沒有測試直接 import → 僅跑靜態檢查")
                continue
        else:
            notes.append(f"  {rel}: 不是 .py 模組 → 不選測試")
            continue
        keep = []
        for t in hit:
            if t in LEGACY_TESTS and not include_legacy:
                notes.append(f"  {rel}: 舊測試 {t} 略過（要跑加 --include-legacy）")
                continue
            if not os.path.exists(test_path(t)):
                notes.append(f"  {rel}: {t} 不存在（已刪除？）→ 略過")
                continue
            keep.append(t)
        notes.append(f"  {rel}: {how} → {', '.join(keep) if keep else '（全被過濾）'}")
        picked |= set(keep)
    core = any(rel in BATTLE_CORE for rel in changed) or "tools/test_battle_rules.py" in changed
    if "test_battle_rules.py" in picked and not core:
        picked.discard("test_battle_rules.py")
        notes.append("  test_battle_rules.py 略過：沒有改到戰鬥核心")
    route = any(rel in ROUTE_CORE for rel in changed) or "tools/test_route.py" in changed
    if "test_route.py" in picked and not route:
        picked.discard("test_route.py")
        notes.append("  test_route.py 略過：沒有改到路線核心")
    return sorted(picked), notes


# ---------------- 並行跑測試 ----------------
def _txt(v):
    if v is None:
        return ""
    return v.decode("utf-8", "replace") if isinstance(v, bytes) else v


def run_one(name):
    """一支測試一個子行程、一個獨立暫存資料夾；成功、失敗、逾時都會刪掉。不在這裡 print。"""
    base = tempfile.mkdtemp(prefix="ms_t_")
    t0 = time.monotonic()
    res = {"name": name, "rc": None, "out": "", "err": "", "timeout": False}
    try:
        dirs = {k: os.path.join(base, k) for k in ("locks", "shots", "tmp", "team")}
        for d in dirs.values():
            os.makedirs(d, exist_ok=True)
        env = {**os.environ,
               "MS_LOCK_DIR": dirs["locks"],     # 測試不碰真的裝置鎖／帳號鎖
               "MS_SHOTS_DIR": dirs["shots"],    # 也不碰真的出手紀錄
               "MS_ORB_LEDGER": os.path.join(base, "orbs.json"),   # account_runner → orb_ledger.begin 不寫真的 orbs.json
               "MS_RANK_FILE": os.path.join(base, "ranks.json"),   # OrbWatch 讀到階級會寫 ranks.json
               "MS_TEAM_DIR": dirs["team"],      # OrbWatch.team → team_snap.save 的隊伍小圖
               "TMPDIR": dirs["tmp"]}            # test_bond_nav 用 gettempdir() 下的固定檔名
        try:
            r = subprocess.run([sys.executable, test_path(name)], cwd=ROOT, capture_output=True, text=True,
                               timeout=TEST_TIMEOUT, env=env)
            res.update(rc=r.returncode, out=r.stdout, err=r.stderr)
        except subprocess.TimeoutExpired as e:
            res.update(timeout=True, out=_txt(e.stdout), err=_txt(e.stderr))
        except Exception as e:   # 啟動不了等等
            res.update(err=f"{type(e).__name__}: {e}")
    finally:
        shutil.rmtree(base, ignore_errors=True)
    res["secs"] = time.monotonic() - t0
    return res


def run_unit(names):
    return [run_one(n) for n in names]


def plan_units(tests):
    """SERIAL_GROUPS 同組的合成一個單位（依序跑），其餘一支一個單位；最慢的先送出。"""
    groups = []                       # 有共同成員的組合併成一組（保留先出現的順序）
    for g in SERIAL_GROUPS:
        g = list(dict.fromkeys(g))
        for o in [o for o in groups if set(o) & set(g)]:
            groups.remove(o)
            g = o + [t for t in g if t not in o]
        groups.append(g)
    left = list(dict.fromkeys(tests))
    units = []
    for g in groups:
        u = [t for t in g if t in left]
        if u:
            units.append(u)
            left = [t for t in left if t not in u]
    units += [[t] for t in left]

    def rank(u):
        r = min((SLOW_FIRST.index(t) for t in u if t in SLOW_FIRST), default=len(SLOW_FIRST))
        return (r, u[0])
    return sorted(units, key=rank)


def run_tests(tests, jobs):
    if not tests:
        print("沒有要跑的測試")
        return 0, 0
    excl = [t for t in dict.fromkeys(tests) if t in EXCLUSIVE_TESTS]
    rest = [t for t in tests if t not in EXCLUSIVE_TESTS]
    units = plan_units(rest)
    n = jobs or min(os.cpu_count() or 4, max(1, len(units)))
    n = max(1, min(n, max(1, len(units))))
    print(f"並行跑 {len(tests)} 支測試（{n} 個 worker）：{', '.join(excl + [t for u in units for t in u])}")
    if excl:
        print(f"  獨佔（先單獨跑，期間沒有其他測試）：{', '.join(excl)}")
    for u in units:
        if len(u) > 1:
            print(f"  串行組（同一個 worker 依序跑）：{' → '.join(u)}")
    results = []
    for t in excl:                                        # 獨佔測試：不與任何測試並行
        results.append(run_one(t))
    if units:
        with ThreadPoolExecutor(max_workers=n) as ex:
            futs = [ex.submit(run_unit, u) for u in units]   # 送出順序 = 開跑順序（LPT）
            for f in as_completed(futs):
                results += f.result()
    # 全部收齊才印，避免並行輸出交錯
    passed = failed = 0
    for r in sorted(results, key=lambda r: r["name"]):
        name, secs = r["name"], r["secs"]
        last = (r["out"].strip().splitlines() or ["(沒有輸出)"])[-1]
        if r["timeout"]:
            failed += 1
            fail(f"{name}: 逾時（>{TEST_TIMEOUT} 秒）{secs:.1f}s")
        elif r["rc"] != 0:
            failed += 1
            bad = [l for l in r["out"].splitlines() if l.startswith("FAIL")]
            fail(f"{name} ({secs:.1f}s): {last} {' / '.join(bad[:5])} {r['err'].strip()[-300:]}")
        else:
            passed += 1
            print(f"PASS {name} ({secs:.1f}s): {last}")
    for r in sorted(results, key=lambda r: r["name"]):
        if r["timeout"] or r["rc"] != 0:
            print(f"\n----- {r['name']} stdout（尾段）-----\n{r['out'][-2000:].rstrip() or '(空)'}")
            print(f"----- {r['name']} stderr（尾段）-----\n{r['err'][-2000:].rstrip() or '(空)'}")
    return passed, failed


# ---------------- 紅線判定 ----------------
def check_redline():
    try:
        changed = git_changed()
    except Exception as e:
        print(f"讀不到 git 改動（{e}）→ 無法判定，需人工／Opus 審查")
        return 2
    print(f"改動檔 {len(changed)} 個：" + (", ".join(changed) if changed else "（無）"))
    hit = [p for p in changed if p in REDLINE]
    if hit:
        print("觸及紅線檔：")
        for p in hit:
            print(f"  {p}")
        print("需人工／Opus 審查（check_nav 全過後，還要使用者或 opus-worker 審 diff 才可實測）")
        return 2
    print("沒有觸及紅線檔 → 可自動測試放行（仍須 check_nav 全過）")
    return 0


# ---------------- 主程式 ----------------
def parse_args(argv=None):
    ap = argparse.ArgumentParser(
        description="上手機前的自動關卡：靜態檢查＋並行跑離線測試。",
        epilog="結束碼：0 = 通過／放行；1 = 靜態檢查或測試沒過；"
               "2 = --check-redline 觸及紅線（需人工／Opus 審查）或讀不到 git 改動。")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--fast", nargs="*", metavar="PATH",
                      help="只跑受影響的現役測試（沒給路徑就看 git diff HEAD＋未追蹤檔）；沒改到戰鬥核心不跑 "
                           "test_battle_rules、沒改到路線核心不跑 test_route（改到測試檔本身照跑）。不能取代 --full")
    mode.add_argument("--full", action="store_true", help="（預設）並行跑所有現役測試")
    mode.add_argument("--check-redline", action="store_true",
                      help="只判斷 git 改動有沒有碰到紅線檔，不跑測試；觸及紅線回 2")
    ap.add_argument("--include-legacy", action="store_true", help="也跑 tools/legacy_tests/ 的舊測試")
    ap.add_argument("--jobs", type=int, default=0, metavar="N", help="並行數（預設依 CPU 數）")
    return ap.parse_args(argv)


def main():
    args = parse_args()
    if args.check_redline:
        sys.exit(check_redline())

    t0 = time.monotonic()
    fast = args.fast is not None
    if fast:
        if args.fast:
            changed = sorted({norm_arg(p) for p in args.fast})
            print(f"--fast 指定檔：{', '.join(changed)}")
        else:
            try:
                changed = git_changed()
            except Exception as e:
                print(f"讀不到 git 改動（{e}）；請直接給檔案路徑或跑 --full")
                sys.exit(2)
            print(f"--fast git 改動檔：{', '.join(changed) if changed else '（無）'}")
        if changed:
            tests, notes = select_fast(changed, args.include_legacy)
            print("選測試：")
            for n in notes:
                print(n)
        else:
            tests = []
            print("沒有任何改動檔 → 僅跑靜態檢查")
        if not tests and changed:
            print("沒有選到測試 → 僅跑靜態檢查")
    else:
        tests = active_tests() + (legacy_tests() if args.include_legacy else [])
        if not args.include_legacy:
            print(f"（排除 {len(LEGACY_TESTS)} 支舊測試；要跑加 --include-legacy）")

    run_static(args.include_legacy)
    before = snap(REAL_LOGS)          # 所有測試送出前取
    passed, failed = run_tests(tests, args.jobs)
    changed_logs = []
    for p in REAL_LOGS:               # 全部測試結束後比對
        if snap([p]) != {p: before[p]}:
            changed_logs.append(p)
            fail(f"測試改到了真正的紀錄 {os.path.relpath(p, ROOT)}（驗證資料會被污染）")
    if not changed_logs:
        print("REAL_LOGS 雜湊前後一致：" + "、".join(
            f"{os.path.relpath(p, ROOT)}（{'沒有這個檔' if before[p] == '沒有這個檔' else before[p][:12]}）"
            for p in REAL_LOGS))
    if WARNS:
        files = sorted({w.split(":")[0] for w in WARNS})
        print(f"WARN 舊腳本 {', '.join(files)} 有 {len(WARNS)} 處點擊沒寫日誌（要再用之前先修好）")
    print(f"\n測試：{passed} 通過／{failed} 失敗；總耗時 {time.monotonic() - t0:.1f} 秒（牆鐘）")
    if FAILS:
        print(f"{len(FAILS)} 項沒通過，不准上手機")
    elif fast:
        print("快速檢查通過（只跑了受影響的測試，不是完整檢查；上手機前要跑 python3 tools/check_nav.py）")
    else:
        print("全部通過，可以請人審查後上手機")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
