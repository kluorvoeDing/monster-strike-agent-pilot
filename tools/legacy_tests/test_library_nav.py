"""
Offline replay of farm_library.navigate_to_library_battle on REAL screens
(tools/fixtures/library/*.json + .png, recorded on the phone 2026-10-26).
Run: python3 tools/test_library_nav.py
"""
import os
import tempfile
for _k in ("MS_LOCK_DIR", "MS_SHOTS_DIR"):       # 直接執行也不寫進正式的鎖和出手紀錄；要在 import 專案模組之前
    os.environ.setdefault(_k, tempfile.mkdtemp(prefix="ms_test_"))
import json
import sys

from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # tools/legacy_tests/ → 專案根
sys.path.insert(0, os.path.join(ROOT, "legacy"))
sys.path.insert(0, ROOT)   # 專案根排最前：reward_screens 走根目錄 shim
import farm_373 as F  # noqa: E402
import farm_library as L  # noqa: E402

FIX = os.path.join(ROOT, "tools", "fixtures", "library")


def S(name):
    """Real screen: (ocr items, screenshot)."""
    with open(os.path.join(FIX, f"{name}.json"), encoding="utf-8") as f:
        items = json.load(f)
    return items, Image.open(os.path.join(FIX, f"{name}.png"))


def T(text, x, y):
    return {"text": text, "x": x, "y": y}


class FakeClient:
    def __init__(self, screens):
        self.screens = list(screens)
        self.i = -1
        self.taps = []

    def _cur(self):
        return self.screens[min(self.i, len(self.screens) - 1)]

    def get_ocr_items(self):
        self.i += 1
        return self._cur()[0]

    def get_screenshot_image(self):
        return self._cur()[1]

    def tap(self, x, y, observe=False):
        self.taps.append((round(x, 3), round(y, 3)))

    def drag(self, *a, **k):
        self.taps.append(("drag",))

    def run_steps(self, steps, observe=False):
        self.taps.append(("launch",))
        return {"ok": True}


LOGS = []
FAILS = []


def setup():
    F.log_msg = L.log_msg = lambda m: LOGS.append(m)
    F.write_telemetry = lambda p: None
    F.load_live_config = lambda: {"menu_tap_delay_s": 0.0}
    F.dump_nav_screen = lambda c, items, name="x": LOGS.append(f"dump {name}")
    F.refresh_team_avatars_from_deploy_screen = lambda c: None
    F.time.sleep = lambda s: None


CFG = {"menu_tap_delay_s": 0.0}


def run(screens, max_steps, **cfg):
    LOGS.clear()
    L.STAGE_TRAPS.clear()
    L.SKIPPED.clear()
    F.load_live_config = lambda: dict(CFG, **cfg)
    c = FakeClient(screens)
    res = L.navigate_to_library_battle(c, max_steps=max_steps)
    return res, c.taps


def near(a, b, tol=0.01):
    return len(a) == 2 and not isinstance(a[0], str) and abs(a[0] - b[0]) <= tol and abs(a[1] - b[1]) <= tol


COUNT = [0]


def check(name, cond):
    COUNT[0] += 1
    print(("PASS " if cond else "FAIL ") + name)
    if not cond:
        FAILS.append(name)
        print("   logs:", LOGS[-8:])


def main():
    setup()
    battle = ([T("BATTLE 1/3", 0.5, 0.85)], None)

    # Full real flow: home -> menu -> list -> filter (unset) -> filter (set) -> filtered list
    # -> banner -> 詳情 (無關卡情報) -> banner -> 極.
    seq = [S("00_start"), S("01_adventure_menu"), S("02_library_list"), S("03_filter_panel"),
           S("06_filter_set"), S("07_list_filtered"), S("08_stage_banner"), S("09_stage_detail"),
           S("10_after_detail_ok"), battle]
    res, taps = run(seq, max_steps=10)
    want = [(0.50, 0.786), (0.377, 0.462), (0.73, 0.202), (0.181, 0.570), (0.743, 0.764),
            (0.15, 0.505), (0.841, 0.452), (0.5, 0.838), (0.35, 0.441)]
    ok = res == "FRESH" and len(taps) == len(want) and all(near(t, w) for t, w in zip(taps, want))
    check("真實流程：首頁→書庫→篩選→第一關→讀陷阱(無)→點極", ok)
    if not ok:
        print("   taps:", taps)

    # Trap stage (real 32-36): banner -> 詳情 -> ? -> 陷阱詳情 (傷害壁/板塊/貫通限制) -> OK -> OK
    # -> banner -> skipped (板塊 not allowed) -> back arrow -> list -> 2nd icon.
    seq = [S("32_banner"), S("33_detail_traps"), S("34_trap_legend"), S("35_after_legend"),
           S("36_after_detail"), S("39_back")]
    res, taps = run(seq, max_steps=6, library_allow_traps=["傷害壁"])
    want = [(0.841, 0.452), (0.86, 0.292), (0.5, 0.830), (0.5, 0.838), (0.08, 0.22)]
    check("真實有陷阱關卡 -> 讀出陷阱、不在允許清單就跳過",
          len(taps) >= 5 and all(near(t, w) for t, w in zip(taps[:5], want))
          and L.STAGE_TRAPS.get("綠林的喧噪動物", [])[:3] == ["傷害壁", "板塊", "貫通限制"]
          and L.SKIPPED == ["綠林的喧噪動物"])
    if FAILS and FAILS[-1].startswith("真實有陷阱"):
        print("   taps:", taps, L.STAGE_TRAPS, L.SKIPPED)

    # Same stage, all three traps allowed: the legend is full (3 rows), so a 4th trap could
    # be hidden -> still skipped (back arrow), never deployed.
    seq = [S("32_banner"), S("33_detail_traps"), S("34_trap_legend"), S("35_after_legend"),
           S("36_after_detail"), S("39_back")]
    res, taps = run(seq, max_steps=5, library_allow_traps=["傷害壁", "板塊", "貫通限制"])
    check("陷阱詳情列滿 3 個 -> 當作可能沒列完，跳過不出擊", near(taps[-1], (0.08, 0.22)) and res is None)

    # 手動重建：real legend with the 貫通限制 entry removed (2 traps), both allowed -> 極.
    items, im = S("34_trap_legend")
    two = [it for it in items if it["text"] not in ("貫通限制", "貫通類型角色碰觸到就會減速")]
    seq = [S("32_banner"), S("33_detail_traps"), (two, im), S("35_after_legend"),
           S("36_after_detail"), battle]
    res, taps = run(seq, max_steps=6, library_allow_traps=["傷害壁", "板塊"])
    check("（手動重建）2 個陷阱都允許 -> 點極", res == "FRESH" and near(taps[-1], (0.35, 0.441)))

    # 手動重建：a name line missing (names 2, descriptions 3) -> stop, no deploy.
    broken = [it for it in items if it["text"] != "貫通限制"]
    seq = [S("32_banner"), S("33_detail_traps"), (broken, im)]
    res, taps = run(seq, max_steps=3, library_allow_traps=["傷害壁", "板塊", "貫通限制"])
    check("（手動重建）陷阱名稱漏讀 -> 停止", res is None and len(taps) == 2)

    # Real list with 3 stages, all 3 already skipped -> stop, no tap on an empty cell.
    LOGS.clear(); L.STAGE_TRAPS.clear(); L.SKIPPED[:] = ["a", "b", "c"]
    F.load_live_config = lambda: dict(CFG, library_filter_traps=["傷害壁", "板塊"])
    c = FakeClient([S("40_filter"), S("30_list_dmg_block")])
    r = L.navigate_to_library_battle(c, max_steps=3)
    check("真實 3 關都已跳過 -> 停止不點空格", r is None and not any(near(t, (0.69, 0.505)) for t in c.taps))
    if FAILS and FAILS[-1].startswith("真實 3 關"):
        print("   taps:", c.taps)

    # After one skip, the list taps the 2nd icon.
    L.SKIPPED.clear()
    _, taps = run([S("44_list_restored")], max_steps=1)
    items, im = S("44_list_restored")
    LOGS.clear(); L.STAGE_TRAPS.clear(); L.SKIPPED[:] = ["x"]
    c = FakeClient([(items, im)])
    L.navigate_to_library_battle.__globals__  # noqa
    F.load_live_config = lambda: dict(CFG)
    # filter_done is per call, so the list first opens the filter: feed a set panel first.
    c = FakeClient([S("06_filter_set"), (items, im)])
    L.navigate_to_library_battle(c, max_steps=2)
    check("跳過 1 關後 -> 點第 2 個圖示", c.taps[-1] == (0.33, 0.505))

    # Console filter = 傷害壁 only, on the real panel showing 無陷阱 selected:
    # first untoggle 無陷阱 (one toggle per step).
    _, taps = run([S("06_filter_set")], max_steps=1, library_filter_traps=["傷害壁"])
    check("篩選設定改傷害壁 -> 先取消無陷阱", taps == [(0.181, 0.57)] or taps == [(0.495, 0.427)])

    # Dropdowns open (real screens).
    _, taps = run([S("04_difficulty_dropdown")], max_steps=1)
    check("真實難度選單 -> 點「極」", taps == [(0.475, 0.557)])
    _, taps = run([S("05_reward_dropdown")], max_steps=1)
    check("真實獎勵選單 -> 點「獎勵未領取」", taps == [(0.784, 0.597)])

    # Unset panel: first tap is 無陷阱 (pixel: not orange), never a trap toggle.
    _, taps = run([S("03_filter_panel")], max_steps=1)
    check("真實未設定篩選 -> 先選無陷阱", taps == [(0.181, 0.57)])

    # Set panel: 無陷阱 already orange -> must NOT tap it again (it is a toggle).
    _, taps = run([S("06_filter_set")], max_steps=1)
    check("真實已設定篩選 -> 直接按決定，不再點無陷阱", taps == [(0.743, 0.764)])

    # Banner without 「未領取獎勵」 -> stop, no tap.
    items, im = S("08_stage_banner")
    no_tag = [it for it in items if "未領取獎勵" not in it["text"]]
    res, taps = run([(no_tag, im)], max_steps=3)
    check("橫幅沒有未領取獎勵 -> 停止不出擊", res is None and taps == [])

    # Library points 5 -> stop, no tap.
    items, im = S("02_library_list")
    low = [dict(it, text="5/360pt") if "pt" in it["text"] else it for it in items]
    res, taps = run([(low, im)], max_steps=3)
    check("書庫點數 5 -> 停止不點", res is None and taps == [])

    # Continue screen -> stop, no tap.
    res, taps = run([([T("接關", 0.5, 0.5), T("寶珠", 0.5, 0.4), T("OK", 0.5, 0.6)], None)], max_steps=3)
    check("接關畫面 -> 停止不點", res is None and taps == [])

    # Deploy screen without a checked banner -> stop.
    res, taps = run([([T("出擊", 0.5, 0.75)], None)], max_steps=2)
    check("沒驗證橫幅就到出擊 -> 停止", res is None and taps == [])

    # Results with 再挑戰 + tab bar -> never tap 再挑戰.
    tabs = [T("主選單", 0.085, 0.943), T("怪物", 0.25, 0.943), T("好友", 0.75, 0.943)]
    retry = ([T("再挑戰", 0.5, 0.7), T("OK", 0.5, 0.6)] + tabs, None)
    _, taps = run([retry] * 4, max_steps=4)
    check("結算有再挑戰 -> 不點再挑戰也不點 OK", all(not near(t, (0.5, 0.7)) and not near(t, (0.5, 0.6)) for t in taps))

    # Filtered list with no 「極」 header (all done) -> stop.
    items, im = S("07_list_filtered")
    empty = [it for it in items if it["text"].strip() != "極"]
    seq = [S("06_filter_set"), (empty, im)]
    res, taps = run(seq, max_steps=3)
    check("篩選後沒有關卡 -> 停止", res is None and taps == [(0.743, 0.764)])

    # Every tap logged.
    seq = [S("00_start"), S("01_adventure_menu"), S("02_library_list")]
    _, taps = run(seq, max_steps=3)
    check("每次點擊都有日誌", len(taps) == 3 and len([m for m in LOGS if "-> tap (" in m]) == 3)

    # 21:35 live: after 單人 the helper list loads slowly; 2 lobby-looking frames must not
    # send us back to 主選單.
    lobby = S("11_after_clear")
    helper = ([T("選擇幫手", 0.5, 0.2), T("主選單", 0.085, 0.943), T("怪物", 0.25, 0.943)], None)
    single = ([T("單人", 0.271, 0.618)], None)
    seq = [S("08_stage_banner"), single, lobby, lobby, helper]
    _, taps = run(seq, max_steps=5)
    check("點單人後的切換畫面 -> 不退回主選單", not any(near(t, (0.085, 0.943)) for t in taps)
          and near(taps[-1], (0.5, 0.68)))

    # Real page the game opens after a clear (collab 任務) -> 主選單 after 2 frames.
    _, taps = run([lobby, lobby], max_steps=2)
    check("真實通關後任務頁 -> 點主選單", len(taps) == 1 and near(taps[0], (0.085, 0.943)))

    # 22:00 live: the real 特別獎勵 screen says 「無接關」 (bonus) -> NOT a continue dialog.
    items, _ = S("13_special_reward")
    check("真實特別獎勵(無接關) -> 不當成接關", not F.is_continue_or_purchase(items))
    check("接關/購買 -> 判定為危險", F.is_continue_or_purchase([T("接關", 0.5, 0.5)])
          and F.is_continue_or_purchase([T("購買寶珠", 0.5, 0.5)]))

    # 22:06 / 22:09 live: started in the middle of the results (real 特別獎勵 page, then
    # the real items page) -> the shared results routine taps through to the lobby.
    seq = [S("13_special_reward"), S("13_special_reward"), S("14_result_items"),
           S("11_after_clear"), S("11_after_clear"), S("11_after_clear")]
    res, taps = run(seq, max_steps=4)
    check("真實結算中途開始 -> 點完獎勵頁和道具頁，回到大廳",
          ("launch",) in taps and (0.497, 0.921) in taps
          and any(near(t, (0.087, 0.942)) for t in taps)
          and not any(near(t, (0.5, 0.7)) for t in taps))
    if FAILS and FAILS[-1].startswith("真實結算中途"):
        print("   taps:", taps)

    # 22:21 live: 攻略提示 popup 「從主選單畫面…」 on the results must not end the results;
    # it is closed (0.501, 0.605) and the results go on.
    seq = [S("15_tip_popup"), S("15_tip_popup"), S("11_after_clear"), S("11_after_clear"), S("11_after_clear")]
    _, taps = run(seq, max_steps=3)
    check("真實攻略提示(含主選單字樣) -> 關掉提示，不當成回到大廳", (0.501, 0.605) in taps)

    # 23:02 live: banner note 「0接關進入EX追加關卡！」 is not a continue dialog -> read traps.
    _, taps = run([S("45_banner_ex_note")], max_steps=1)
    check("真實橫幅寫「0接關進入EX」-> 不當成接關，照常讀陷阱", taps == [(0.841, 0.452)])
    check("真實橫幅有說明行 -> 名稱讀成「南星崩落」",
          L.banner_stage_name(S("45_banner_ex_note")[0]) == "南星崩落")

    # 23:19 live: EX offer 「EXTRA CHANCE！…*不可接關 [挑戰][放棄]」.
    ex = S("46_extra_chance")
    check("真實 EX 對話框不當成接關", not F.is_continue_or_purchase(ex[0]))
    _, taps = run([ex, battle], max_steps=2)
    check("真實 EX 對話框 -> 點「挑戰」再進戰鬥", taps[:1] == [(0.311, 0.604)])
    _, taps = run([ex, battle], max_steps=2, accept_extra_stage=False)
    check("關掉挑戰追加關卡 -> 點「放棄」", taps[:1] == [(0.685, 0.604)])
    # Results routine meets the EX offer -> 挑戰 and leaves the results.
    LOGS.clear()
    F.load_live_config = lambda: dict(CFG)
    c = FakeClient([ex, battle])
    F.run_settlement(c)
    check("結算中遇到 EX -> 點挑戰並結束結算", c.taps == [(0.311, 0.604)])

    # 2026-10-31 11:22 live (real screen 16_tip_continue_hint): the 攻略提示 tip
    # 「接關只需消耗1個寶珠！」 is NOT a continue dialog; the results must tap its OK
    # instead of spinning ("看到 BATTLE 但畫面是通關動畫" x60, run 3 aborted).
    tip = S("16_tip_continue_hint")
    check("真實攻略提示(提到接關/寶珠) -> 不當成接關", not F.is_continue_or_purchase(tip[0]))
    LOGS.clear()
    F.load_live_config = lambda: dict(CFG)
    c = FakeClient([tip, S("11_after_clear")])
    F.run_settlement(c)
    check("結算遇到提到接關的攻略提示 -> 點 OK (0.501, 0.605)", c.taps[:1] == [(0.501, 0.605)])
    # Safety: a tip popup never hides a real continue / purchase button.
    check("攻略提示旁若有「接關」按鈕 -> 仍判定為危險",
          F.is_continue_or_purchase(tip[0] + [T("接關", 0.5, 0.7)])
          and F.is_continue_or_purchase(tip[0] + [T("購買", 0.5, 0.7)]))

    # ------------------------------------------------------------------
    # 2026-10-31 phase 1: settings-driven filter, config validation, stop reasons
    # ------------------------------------------------------------------
    V = L.validate_library_config
    check("設定驗證：沒有任何書庫設定(全部用預設) -> 通過", V({}) == "")
    check("設定驗證：現行指揮艙的設定(傷害壁、允許傷害壁、關閉把關) -> 通過",
          V({"library_filter_traps": ["傷害壁"], "library_allow_traps": ["傷害壁"],
             "library_check_traps": False}) == "")
    check("設定驗證：掃關＋極＋獎勵未領取＋全部稀有度 -> 通過",
          V({"library_mode": "sweep", "library_filter_difficulty": "極",
             "library_filter_reward": "獎勵未領取", "library_filter_rarity": "全部"}) == "")
    check("設定驗證：單關周回 -> 拒絕並說尚未完成", "單關周回尚未完成" in V({"library_mode": "single"}))
    check("設定驗證：未知模式 -> 拒絕", "未知" in V({"library_mode": "abc"}))
    check("設定驗證：難度上級(沒有真實畫面) -> 拒絕", "尚無真實畫面" in V({"library_filter_difficulty": "上級"}))
    check("設定驗證：稀有度★6(沒有真實畫面) -> 拒絕", "尚無真實畫面" in V({"library_filter_rarity": "★6"}))
    check("設定驗證：獎勵全部(會永遠重打第一關) -> 拒絕", "獎勵未領取" in V({"library_filter_reward": "全部"}))
    check("設定驗證：陷阱名稱不在遊戲按鈕裡 -> 拒絕(否則會被默默忽略)",
          "不在" in V({"library_filter_traps": ["傷壁"]}))
    check("設定驗證：無陷阱不能和其他陷阱並選 -> 拒絕",
          "無陷阱" in V({"library_filter_traps": ["無陷阱", "傷害壁"]}))
    check("設定驗證：陷阱清單寫成字串(會被拆成單字) -> 拒絕", V({"library_filter_traps": "傷害壁"}) != "")
    check("設定驗證：允許陷阱不是清單 -> 拒絕", V({"library_allow_traps": "傷害壁"}) != "")
    check("設定驗證：把關開關不是布林值 -> 拒絕", V({"library_check_traps": "false"}) != "")
    check("設定驗證：不限陷阱(空清單) -> 通過", V({"library_filter_traps": []}) == "")

    # Navigation refuses bad settings before any tap, with the reason recorded.
    res, taps = run([S("02_library_list")], max_steps=3, library_mode="single")
    check("單關周回 -> 導航一個點擊都不做就停，原因寫下來",
          res is None and taps == [] and "單關周回尚未完成" in L.STOP_REASON)
    res, taps = run([S("03_filter_panel")], max_steps=3, library_filter_difficulty="上級")
    check("難度設成沒紀錄的值 -> 不點擊就停", res is None and taps == [] and "上級" in L.STOP_REASON)
    # Live config changed to a bad value mid-run -> the next step stops without tapping.
    LOGS.clear(); L.STAGE_TRAPS.clear(); L.SKIPPED.clear()
    cfgs = iter([dict(CFG), dict(CFG), dict(CFG, library_mode="single")])
    F.load_live_config = lambda: next(cfgs, dict(CFG, library_mode="single"))
    c = FakeClient([S("00_start"), S("01_adventure_menu"), S("02_library_list")])
    res = L.navigate_to_library_battle(c, max_steps=5)
    check("跑到一半設定被改成單關周回 -> 下一步不點就停", res is None and len(c.taps) == 2
          and "單關周回尚未完成" in L.STOP_REASON)

    # main(): bad settings refuse to start BEFORE the phone is opened; reason goes to telemetry.
    class NoPhone:
        def __init__(self, *a, **k):
            raise AssertionError("設定不合格時不能打開手機")
    tel = []
    saved = (L.iPhoneClient, F.write_telemetry, F.start_watchdog, sys.argv)
    L.iPhoneClient, F.write_telemetry, F.start_watchdog = NoPhone, tel.append, lambda s: None
    sys.argv = ["farm_library.py", "1"]
    F.load_live_config = lambda: dict(CFG, library_mode="single")
    try:
        L.main()
    finally:
        L.iPhoneClient, F.write_telemetry, F.start_watchdog, sys.argv = saved
        F.write_telemetry = lambda p: None
    check("main：設定不合格 -> 不開手機，telemetry 寫 ERROR 與原因",
          bool(tel) and tel[-1].get("status") == "ERROR" and "單關周回尚未完成" in (tel[-1].get("error") or ""))
    check("沒進戰鬥的錯誤訊息帶上停止原因",
          "書庫點數只剩 5" in L.no_battle_error(2, "書庫點數只剩 5")
          and "見日誌" in L.no_battle_error(2, ""))

    # Filter read-back on REAL panels: every field must match the settings before 決定.
    F.load_live_config = lambda: dict(CFG)
    _, taps = run([S("28_filter")], max_steps=1, library_filter_traps=["傷害壁"])
    check("真實面板(傷害壁＋極＋未領取＋稀有度全部) 設定相符 -> 按決定", taps == [(0.743, 0.764)])
    _, taps = run([S("40_filter")], max_steps=1, library_filter_traps=["傷害壁", "板塊"])
    check("真實面板40(獎勵欄OCR成「獎勵末領取」) 設定相符 -> 按決定", taps == [(0.743, 0.764)])
    _, taps = run([S("03_filter_panel")], max_steps=1, library_filter_traps=[])
    check("真實未設定面板：陷阱沒要求 -> 難度欄還是「全部」，打開難度選單，不按決定",
          taps == [(0.5, 0.635)])
    # Rarity / 運MAX fields must read 全部 (no dropdown recorded for them -> cannot fix -> stop).
    for field, y, why in (("稀有度", 0.635, "稀有度"), ("運MAX", 0.696, "運MAX")):
        items, im = S("28_filter")
        bad = [dict(it, text="★6") if (it["text"].strip() == "全部" and it["x"] < 0.3 and abs(it["y"] - y) < 0.01)
               else it for it in items]
        res, taps = run([(bad, im)], max_steps=2, library_filter_traps=["傷害壁"])
        check(f"{field}欄不是「全部」 -> 不按決定直接停", res is None and taps == [] and why in L.STOP_REASON)
    # A field that was simply not read this frame (panel just opened / OCR miss) is NOT a wrong
    # value: no tap, read again; only 3 unread frames in a row stop.
    items, im = S("28_filter")
    unread = [it for it in items if not (it["text"].strip() == "全部" and it["x"] < 0.3 and abs(it["y"] - 0.635) < 0.01)]
    res, taps = run([(unread, im), S("28_filter")], max_steps=2, library_filter_traps=["傷害壁"])
    check("稀有度欄這一幀沒讀到 -> 不點、下一幀讀到就照常按決定，不停",
          taps == [(0.743, 0.764)] and "稀有度" not in L.STOP_REASON)
    res, taps = run([(unread, im)] * 5, max_steps=5, library_filter_traps=["傷害壁"])
    check("稀有度欄連續 3 幀讀不到 -> 不點直接停", res is None and taps == [] and "讀不到" in L.STOP_REASON)
    # Difficulty / reward dropdown options are found by the settings text.
    _, taps = run([S("04_difficulty_dropdown")], max_steps=1, library_filter_difficulty="極")
    check("難度選單按設定的「極」選項(不誤點欄位上的極)", taps == [(0.475, 0.557)])

    # Every way out of the navigation records a reason.
    items, im = S("02_library_list")
    low = [dict(it, text="5/360pt") if "pt" in it["text"] else it for it in items]
    res, taps = run([(low, im)], max_steps=3)
    check("停止原因：點數不足", res is None and "書庫點數只剩 5" in L.STOP_REASON)
    items, im = S("08_stage_banner")
    no_tag = [it for it in items if "未領取獎勵" not in it["text"]]
    res, taps = run([(no_tag, im)], max_steps=3)
    check("停止原因：橫幅沒有未領取獎勵", res is None and "未領取獎勵" in L.STOP_REASON)
    res, taps = run([([T("接關", 0.5, 0.5), T("寶珠", 0.5, 0.4), T("OK", 0.5, 0.6)], None)], max_steps=3)
    check("停止原因：接關畫面", res is None and "接關" in L.STOP_REASON)
    res, taps = run([S("02_library_list")] * 3, max_steps=1)
    check("停止原因：步數用完", res is None and "步內沒進到戰鬥" in L.STOP_REASON)
    res, taps = run([S("02_library_list")] * 12, max_steps=12)
    check("停止原因：同一畫面或同一點重複", res is None and ("連點" in L.STOP_REASON or "同一畫面" in L.STOP_REASON))
    res, taps = run([battle], max_steps=2)
    check("進到戰鬥 -> 沒有停止原因", res == "RESUMED" and L.STOP_REASON == "")
    res, taps = run([([T("看不懂的畫面", 0.5, 0.5)] * 3, None)] * 4, max_steps=4)
    check("停止原因：每條 return None 都有原因(保底)", res is None and L.STOP_REASON != "")

    # ensure_team hook: once per run, right before 出擊; default keeps the game's last team.
    calls = []
    real_team = L.ensure_team
    L.ensure_team = lambda c_, it_, cfg_: (calls.append(1) or True)
    deploy = ([T("出擊", 0.5, 0.75)], None)
    res, taps = run([S("08_stage_banner"), deploy, deploy, battle], max_steps=5, library_check_traps=False)
    check("出擊前呼叫 ensure_team 一次(出擊畫面連續兩幀也只一次)", len(calls) == 1 and (0.5, 0.75) in taps)
    L.ensure_team = lambda c_, it_, cfg_: False
    res, taps = run([S("08_stage_banner"), deploy], max_steps=3, library_check_traps=False)
    check("ensure_team 回報失敗 -> 不點出擊就停", res is None and (0.5, 0.75) not in taps
          and "隊伍" in L.STOP_REASON)
    L.ensure_team = real_team
    LOGS.clear()
    check("ensure_team 預設：用遊戲裡上次使用的隊伍，只寫日誌", real_team(FakeClient([]), [], {}) is True
          and any("上次使用的隊伍" in m for m in LOGS))

    # Deploy still refuses an unverified banner (unchanged) and 出擊 is still logged.
    res, taps = run([deploy], max_steps=2)
    check("沒驗證橫幅就到出擊 -> 仍然停止，且不呼叫 ensure_team", res is None and taps == [])

    n = COUNT[0]
    print(f"\n{n - len(FAILS)}/{n} passed")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
