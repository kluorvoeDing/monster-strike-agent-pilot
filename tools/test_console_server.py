"""指揮艙伺服器的離線驗證：腳本能力掃描、關卡分組、頭像裁切、關卡切換、網頁物理與腳本物理一致。
不啟動伺服器、不連接手機、不碰正式的 config.json / stages。"""
import json
import math
import os
import random
import shutil
import subprocess
import sys
import tempfile
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import web_console as W  # noqa: E402
from PIL import Image  # noqa: E402

STAGE_BY_ID = {s["id"]: s for s in W.list_stages()}
BATTLE_FIXTURES = ["assets/latest_board.png", "assets/turn4_current.png", "assets/reizetsu_t6_after.png",
                   "tools/fixtures/library/15_tip_popup.png"]
NOT_BATTLE = ["assets/adventure_menu.png", "assets/library_screen.png", "assets/deck_label_test.png"]


def test_caps_generic_has_per_slot_gauge():
    c = STAGE_BY_ID["373"]["caps"]
    assert "slot_duration_ms" in c["keys"] and "pull_duration_ms" not in c["keys"]
    assert "allow_helper_cans" not in c["keys"]          # 一般關卡不會用幫手體力罐
    assert c["stats"] and not c["semi"]


def test_caps_custom_scripts_use_pull_duration():
    for sid in ("zen", "reizetsu_agitator"):
        c = STAGE_BY_ID[sid]["caps"]
        assert "pull_duration_ms" in c["keys"] and "slot_duration_ms" not in c["keys"], sid
    assert "enable_hp_minus_10" in STAGE_BY_ID["reizetsu_agitator"]["caps"]["keys"]


def test_caps_semi_only_for_fight():
    assert [sid for sid, s in STAGE_BY_ID.items() if s["caps"]["semi"]] == ["fight"]


def test_caps_library_borrows_373_settings():
    keys = STAGE_BY_ID["library"]["caps"]["keys"]
    # 2026-11-11：KNOB_KEYS 只留介面上有控制項的鍵（拉射、節奏、稀有度、獎勵不放介面）
    assert "library_filter_traps" in keys and "accept_extra_stage" in keys, keys     # 後者是從 farm_373 借來的函式讀的
    assert "pull_length" not in keys and "library_filter_rarity" not in keys
    for k in ("library_mode", "library_filter_difficulty"):
        assert k in keys, k
    for k in ("library_mode", "library_filter_rarity", "library_filter_difficulty", "library_filter_reward"):
        assert k in W.STAGE_KEYS and k in W.TUNABLE_STAGE_KEYS, k        # 關卡預設仍要存得回去


def test_library_defaults_match_script_and_console():
    import farm_library as L
    html = open(os.path.join(ROOT, "console.html"), encoding="utf-8").read()
    # 第三版介面只留「難度」下拉（模式、稀有度、獎勵只有一個可選的值，不放介面，腳本用自己的預設）。
    # 介面上有的下拉，預設值要和腳本一致。
    assert "key: 'library_filter_difficulty', label:" in html
    for key, default in L.LIB_DEFAULTS.items():
        if isinstance(default, str) and f"key: '{key}', label:" in html:
            assert f"def: '{default}'" in html.split(f"key: '{key}'")[1].split("}")[0], key


def test_groups():
    assert STAGE_BY_ID["stubborn"]["group"] == "nodata"      # 沒有 script 的資料卡不能被當成 farm_373
    assert STAGE_BY_ID["fight"]["group"] == "archived"
    assert STAGE_BY_ID["library"]["group"] == "library"
    assert STAGE_BY_ID["373"]["group"] == "generic"
    assert STAGE_BY_ID["zen"]["group"] == "custom"


def test_battle_detector():
    for rel in BATTLE_FIXTURES:
        p = os.path.join(ROOT, rel)
        if os.path.isfile(p):
            assert W.looks_like_battle(Image.open(p).convert("RGB")), rel
    for rel in NOT_BATTLE:
        p = os.path.join(ROOT, rel)
        if os.path.isfile(p):
            assert not W.looks_like_battle(Image.open(p).convert("RGB")), rel


def test_crop_avatars_writes_four_and_rejects_non_battle():
    with tempfile.TemporaryDirectory() as tmp, patch.object(W, "AVATARS_DIR", tmp):
        src = os.path.join(ROOT, "assets", "latest_board.png")
        assert W.crop_team_avatars(Image.open(src))
        for s in range(1, 5):
            im = Image.open(os.path.join(tmp, f"slot_{s}.png"))
            assert im.size[0] > 40 and im.size[1] > 40, im.size
        shutil.rmtree(tmp)
        os.makedirs(tmp)
        menu = os.path.join(ROOT, "assets", "adventure_menu.png")
        if os.path.isfile(menu):
            assert not W.crop_team_avatars(Image.open(menu))
            assert not os.listdir(tmp)                   # 不是戰鬥畫面就不能寫出任何頭像


def test_switch_stage_keeps_pull_duration_and_clears_script_and_avatars():
    with tempfile.TemporaryDirectory() as tmp:
        stages = os.path.join(tmp, "stages")
        os.makedirs(stages)
        av = os.path.join(tmp, "avatars")
        os.makedirs(av)
        open(os.path.join(av, "slot_1.png"), "wb").close()
        json.dump({"quest_name": "甲", "script": "farm_zen.py", "pull_duration_ms": 440}, open(os.path.join(stages, "a.json"), "w"))
        json.dump({"quest_name": "乙（資料卡）"}, open(os.path.join(stages, "b.json"), "w"))
        cfg_path = os.path.join(tmp, "config.json")
        json.dump({"stage": "a", "pull_duration_ms": 520, "script": "farm_zen.py"}, open(cfg_path, "w"))
        with patch.object(W, "STAGES_DIR", stages), patch.object(W, "CONFIG_PATH", cfg_path), patch.object(W, "AVATARS_DIR", av):
            cfg = W.switch_stage("b")
            assert cfg["script"] is None and cfg["stage"] == "b"
            assert "pull_duration_ms" not in cfg                          # 不把甲的設定帶到乙
            assert json.load(open(os.path.join(stages, "a.json")))["pull_duration_ms"] == 520   # 甲調過的值存回預設
            assert not os.listdir(av)                                     # 換關卡就清掉舊頭像
            cfg = W.switch_stage("a")
            assert cfg["pull_duration_ms"] == 520


def test_stats_memory_keeps_last_luck_and_session():
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "m.json")
        with patch.object(W, "STATS_MEMORY_PATH", path):
            tel = {"stage": "x", "timestamp": 100.0, "session": {"runs_done": 3, "runs_cleared": 3, "luck": 77}}
            assert W.remember_stats(tel)["luck"] == 77
            # 下一次腳本還沒讀到運氣、場數歸零時，仍要記得上次
            mem = W.remember_stats({"stage": "x", "timestamp": 200.0, "session": {"runs_done": 0, "luck": None}})
            assert mem["luck"] == 77 and mem["session"]["runs_cleared"] == 3


def test_luck_only_when_script_reports_it():
    assert not STAGE_BY_ID["reizetsu_agitator"]["caps"]["luck"] and not STAGE_BY_ID["zen"]["caps"]["luck"]
    assert STAGE_BY_ID["373"]["caps"]["luck"] and STAGE_BY_ID["library"]["caps"]["luck"]


def test_telemetry_no_longer_reads_stale_file():
    """2026-12-11：/api/telemetry 不再讀 telemetry.json（只剩停用的舊刷關腳本會寫），舊的正規化／頭像自動裁切一起拿掉。"""
    src = open(os.path.join(ROOT, "web_console.py"), encoding="utf-8").read()
    assert "TELEMETRY_PATH" not in src and '"telemetry.json"' not in src
    for gone in ("normalize_telemetry", "maybe_refresh_avatars", "AV_STATE", "recent_logs"):
        assert not hasattr(W, gone) and gone not in src, gone


def test_js_physics_matches_script_physics():
    """網頁的 simulate()（手動輔助、AI 路線）必須跟腳本實際發射用的 physics.simulate_path 一致。"""
    node = shutil.which("node")
    if not node:
        print("SKIP node 不存在，略過網頁物理比對")
        return
    html = open(os.path.join(ROOT, "console.html"), encoding="utf-8").read()
    a = html.index("function playBox()")
    b = html.index("function blockRects")
    b = html.index("\n}\n", b) + 3
    from ms_pilot.core import physics as P
    cases = []
    rnd = random.Random(7)
    for i in range(80):
        sx, sy, ang = rnd.uniform(0.1, 0.9), rnd.uniform(0.2, 0.66), rnd.uniform(0, 6.2832)
        blocks = [[0.5, 0.45, 0.05], [0.25, 0.3, 0.05]] if i % 2 == 0 else []
        cases.append({"s": [sx, sy], "d": [ang], "blocks": blocks})
    js = (f"const SCREEN=[552,1200]; const PHYS={{bounds:{list(P.BOARD_BOUNDS)},ball_r:{P.BALL_R_PX}}};\n{html[a:b]}\n"
          "const cases=JSON.parse(process.argv[1]);\n"
          "console.log(JSON.stringify(cases.map(c=>simulate([c.s[0]*552,c.s[1]*1200],[Math.cos(c.d[0]),Math.sin(c.d[0])],4,9000,blockRects(c.blocks)).pts)));")
    out = subprocess.run([node, "-e", js, json.dumps(cases)], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    got = json.loads(out.stdout)
    for c, pts in zip(cases, got):
        obs = P.obstacle_rects_px(blocks=[tuple(x) for x in c["blocks"]])
        ref = P.simulate_path(tuple(c["s"]), (math.cos(c["d"][0]), math.sin(c["d"][0])), max_len_px=9000.0, max_bounces=4, obstacles=obs)
        assert len(ref) == len(pts), (len(ref), len(pts))
        for (rx, ry), (jx, jy) in zip(ref, pts):
            assert abs(rx - jx) < 0.01 and abs(ry - jy) < 0.01, ((rx, ry), (jx, jy))


def test_run_summary_reasons():
    d = tempfile.mkdtemp()
    p = os.path.join(d, "x.log")
    open(p, "w", encoding="utf-8").write(
        "[2026-11-22 00:18:57] ===== 刷羈絆開始：全自動 =====\n"
        "[2026-11-22 00:19:30] [iphone7] 完成 1 羈絆主力/A29 (1)：{}\n"
        "[2026-11-22 00:19:51] [iphone8] 失敗：友情暗語的鎖點了 2 次還是灰的（不存回、不記為完成）\n"
        "[2026-11-22 00:20:39] [iphone8] 1 羈絆主力 沒有剩下要刷的帳號了；另有 7 個 4 小時內剛刷過，最早 03:50 後才能再刷\n"
        "[2026-11-22 00:20:40] ===== 刷羈絆結束 =====\n")
    r = W.run_summary(p, False)
    assert r["end"] == "11-22 00:20" and "4 小時內剛刷過" in r["reason"] and r["ok"] == 1 and r["fail"] == 1, r
    assert W.run_summary(p, True) is None
    open(p, "a", encoding="utf-8").write("[2026-11-22 17:00:00] ===== 任選徽章開始 =====\n[2026-11-22 17:24:19] ===== 任選徽章結束：今天領到 72、失敗 2 =====\n")
    r = W.run_summary(p, False)
    assert r["reason"] == "今天領到 72、失敗 2" and r["ok"] is None, r


def test_attention_repeat_failures():
    d = tempfile.mkdtemp()
    import datetime as dt
    now = dt.datetime.now(dt.timezone(dt.timedelta(hours=8)))
    t = lambda m: (now - dt.timedelta(minutes=m)).strftime("%Y-%m-%d %H:%M:%S")
    log = os.path.join(d, "bond.log")
    open(log, "w", encoding="utf-8").write(
        f"[{t(30)}] [iphone8] ===== 帳號 1 羈絆主力/A28 (010160767)（A28 / 010160767）=====\n"
        f"[{t(29)}] [iphone8] 失敗：友情暗語的鎖點了 2 次還是灰的（不存回、不記為完成）\n"
        f"[{t(28)}] [iphone8] 重試失敗過的帳號：1 羈絆主力/A28 (010160767)\n"
        f"[{t(27)}] [iphone8] 失敗：友情暗語的鎖點了 2 次還是灰的（不存回、不記為完成）\n"
        f"[{t(26)}] [iphone7] ===== 帳號 1 羈絆主力/A01 (1)（A01 / 1）=====\n"
        f"[{t(25)}] [iphone7] 失敗：已停止（不存回、不記為完成）\n"
        f"[{t(24)}] [iphone7] 失敗：卡住\n")
    with patch.object(W, "BOND_LOG", log), patch.object(W, "TRAINING_LOG", os.path.join(d, "none")), \
            patch.object(W, "GACHA_LOG", os.path.join(d, "none")), patch.object(W, "device_battery", lambda n: None):
        a = W.attention()
    assert [(x["name"], x["n"]) for x in a] == [("A28", 2)], a
    assert a[0]["reason"] == "友情暗語的鎖點了 2 次還是灰的", a


def test_capture_name_is_restricted():
    import re as _re
    ok = lambda f: bool(_re.fullmatch(r"\d{4}-\d{6}_\w+\.png", os.path.basename(f)))
    assert ok("1122-002038_stop.png") and not ok("../../etc/passwd") and not ok("now.png")


# ---------- 統計（2026-11-29）：散布圖縱軸「近 7 天增加」 ----------
def test_stats_gain_last_7_game_days():
    A, B, C = "1 羈絆主力/A01 (1)", "2 羈絆養成/B01 (2)", "2 羈絆養成/B02 (3)"
    led = {A: [{"t": "2026-11-20 09:00:00", "n": 100},          # 區間前最後一筆：當比較起點
               {"t": "2026-11-23 04:30:00", "n": 130},          # 11-23 是區間第一天 -> +30
               {"t": "2026-11-25 03:59:00", "n": 110},          # 花掉 20（算 11-24），不扣
               {"t": "2026-11-26 09:00:00", "n": 150},          # +40
               {"t": "2026-11-30 05:00:00", "n": 999}],         # 遊戲日 11-30 在今天之後，不算
           B: [{"t": "2026-11-23 03:59:00", "n": 50}],          # 遊戲日 11-22，區間外 -> None
           C: [{"t": "2026-11-28 10:00:00", "n": 70}]}          # 區間內只有一筆、之前沒有 -> 0
    g = W.stats_gain(led, [A, B, C], "2026-11-29")
    assert g[A] == 70, g
    assert g[B] is None and g[C] == 0, g


def test_event_args():
    """活動冒險：一次一台；小帳機才加 --account（階級最高在伺服器先決定）；關卡、場數要檢查。"""
    a, err = W.event_args({"device": "main16pm", "plan": {"roa": 2, "maou": 0}})
    assert err == "" and a == ["--device", "main16pm", "--plan", "roa:2"], a
    with patch.object(W, "battle_accounts", lambda: [{"path": "1 羈絆主力/A01", "name": "A01", "rank": 117, "busy": ""}]):
        a, err = W.event_args({"device": "iphone7", "plan": {"roa": "1", "maou": 3}})
    assert a == ["--device", "iphone7", "--plan", "roa:1,maou:3", "--account", "1 羈絆主力/A01"], a
    for bad in ({"device": "x", "plan": {"roa": 1}}, {"device": "iphone8", "plan": {"nope": 1}},
                {"device": "iphone8", "plan": {"roa": W.EVENT_MAX + 1}}, {"device": "iphone8", "plan": {"roa": -1}},
                {"device": "iphone8", "plan": {"roa": "a"}}, {"device": "iphone8", "plan": {"roa": 0, "maou": 0}}):
        a, err = W.event_args(bad)
        assert a is None and err, (bad, a, err)


def test_event_state_counts_today_and_run():
    d = tempfile.mkdtemp()
    log = os.path.join(d, "event.log")
    import datetime as dt
    now = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).replace(tzinfo=None)
    t = lambda h: (now - dt.timedelta(hours=h)).strftime("%Y-%m-%d %H:%M:%S")
    with open(log, "w", encoding="utf-8") as f:
        f.write(f"[{t(30)}] [iphone8] 過關：羅亞的劍術訓練 · 究極（第 1/1 場）\n"
                f"[{t(0)}] ===== 活動冒險開始：iphone8，羅亞的劍術訓練 · 究極 ×2、魔王 巴迪岡迪 · 究極 ×1 =====\n"
                f"[{t(0)}] [iphone8] 過關：羅亞的劍術訓練 · 究極（第 1/2 場）\n")
    try:
        with patch.object(W, "EVENT_LOG", log), patch.object(W, "EVENT_LEDGER", os.path.join(d, "none.json")), \
             patch.object(W, "event_running", lambda: True), patch.object(W, "usb_ids", lambda: []):
            st = W.event_state()
        roa = next(x for x in st["stages"] if x["id"] == "roa")
        assert roa["today"] == 1 and st["run_done"] == 1 and st["run_total"] == 3, st
    finally:
        shutil.rmtree(d)


def _js_func(html, name):
    """從 console.html 切出一個頂層 function（到下一個「\\n}」為止；單行函式就到行尾）。"""
    a = html.index(f"function {name}(")
    line_end = html.index("\n", a)
    if html[a:line_end].rstrip().endswith("}"):
        return html[a:line_end]
    return html[a:html.index("\n}", a) + 2]


def test_event_runs_cap_matches_backend():
    """場數上限：活動冒險／連線的步進器上限＝後端 EVENT_MAX（/api/battle/state 的 event.max），舊腳本關卡維持 99。"""
    import re as _re
    html = open(os.path.join(ROOT, "console.html"), encoding="utf-8").read()
    m = _re.search(r"const EVENT_MAX_FALLBACK = (\d+), FARM_RUNS_MAX = (\d+);", html)
    assert m, "找不到 EVENT_MAX_FALLBACK"
    assert int(m.group(1)) == W.EVENT_MAX, (m.group(1), W.EVENT_MAX)
    assert int(m.group(2)) == 99          # 舊腳本關卡：battle_plan、/api/start_farm 都是 min(99, ...)
    assert "min(99, runs)" in open(os.path.join(ROOT, "web_console.py"), encoding="utf-8").read()
    assert "Math.min(99," not in _js_func(html, "stepRuns"), "stepRuns 不能再寫死 99"
    d = tempfile.mkdtemp()
    try:
        with patch.object(W, "EVENT_LOG", os.path.join(d, "event.log")), patch.object(W, "EVENT_LEDGER", os.path.join(d, "none.json")), \
             patch.object(W, "EVENT_PAUSEFILE", os.path.join(d, "event.pause")), patch.object(W, "EVENT_STOPFILE", os.path.join(d, "event.stop")), \
             patch.object(W, "EVENT_STATUS", os.path.join(d, "status.json")), \
             patch.object(W, "event_running", lambda: False), patch.object(W, "usb_ids", lambda: []):
            assert W.event_state()["max"] == W.EVENT_MAX
    finally:
        shutil.rmtree(d)
    node = shutil.which("node")
    if not node:
        print("SKIP node 不存在，略過 runsCap 執行測試")
        return
    js = ("let batStage = '', batState = null;\nfunction isEventSel() { return batStage.startsWith('event:'); }\n"
          + html[m.start():html.index("\n", m.start())] + "\n" + _js_func(html, "runsCap") + "\n"
          + "const out = [];\n"
          + "out.push(runsCap());\n"                                                     # 舊腳本關卡
          + "batStage = 'event:roa'; out.push(runsCap());\n"                              # 狀態還沒到：用 fallback
          + "batState = {event: {max: 30}}; out.push(runsCap());\n"                       # 後端給的值優先
          + "batState = {event: {max: 'x'}}; out.push(runsCap());\n"                      # 壞值：回 fallback
          + "console.log(JSON.stringify(out));")
    r = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout) == [99, W.EVENT_MAX, 30, W.EVENT_MAX], r.stdout


def test_tactics_unlock_while_paused():
    """打法（瞄準、聚能、SS、出擊開關、體力罐）：沒在跑或暫停中可以改，執行中、停止中鎖住；暫停中提示下一場生效。"""
    html = open(os.path.join(ROOT, "console.html"), encoding="utf-8").read()
    body = _js_func(html, "paintTactics")
    assert "busy = tacticsLocked(ev)" in body and "evRunning()" not in body.split("busy = ")[1].split(",")[0]
    assert "下一場生效" in body and 'id="evPauseNote"' in html
    for ctl in ("#aimSeg button", "#aimSlots button", "#routeFocus button", "r.disabled = busy", "ssPaint('evSS', ssm, busy)",
                "paintSkills(u, busy)", "b.disabled = busy;"):
        assert ctl in body, ctl                        # 所有打法控制項都跟同一把鎖
    assert "b.disabled = busy;" in _js_func(html, "paintSkills")      # 球的能力按鈕也跟同一把鎖
    # 連線時寶箱+2／HP−10% 也能切（2026-12-10：房主照關卡設定調道具），不能再因為 coopOn() 鎖住；說明要寫「僅房主生效」
    assert "coopOn() && scope" not in body and "僅房主生效" in body
    assert "'體力罐', '全部'" in body                   # 體力罐開關也在 evTogs 裡、跟同一把鎖
    node = shutil.which("node")
    if not node:
        print("SKIP node 不存在，略過 tacticsLocked 執行測試")
        return
    js = (_js_func(html, "tacticsLocked") + "\n" + _js_func(html, "tacticsPausedEdit") + "\n"
          "const cases = [null, {running: false}, {running: true}, {running: true, paused: true},"
          " {running: true, paused: true, stopping: true}, {running: true, stopping: true}];\n"
          "console.log(JSON.stringify(cases.map(e => [tacticsLocked(e), tacticsPausedEdit(e)])));")
    r = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout) == [[False, False], [False, False], [True, False], [False, True], [True, False], [True, False]], r.stdout


def test_auto_ss_bond_and_training_default_on():
    """刷羈絆、訓練冒險的「自動 SS」：預設開；羈絆存 bond_config.json 的 ss（/api/bond/opts），訓練關掉時帶 --no-ss。
    用暫存資料夾與隨機埠，不碰正式的 bond_config.json、不開 8765、不啟動腳本。"""
    import http.client
    import threading
    from http.server import ThreadingHTTPServer
    assert W.training_args({"devices": ["iphone8"]}) == (["--devices", "iphone8"], "")
    assert W.training_args({"devices": ["iphone8", "ipad"], "ss": True}) == (["--devices", "iphone8,ipad"], "")
    assert W.training_args({"devices": ["iphone8"], "ss": False, "once": True}) == (["--devices", "iphone8", "--once", "--no-ss"], "")
    assert W.training_args({"devices": ["iphone8"], "ss": "false"})[0] is None
    # 三段：stage1＝預設（不帶參數）、off＝--no-ss、stage2＝--ss-mode stage2；1、"on"、None 不收
    assert W.training_args({"devices": ["iphone8"], "ss": "stage1"}) == (["--devices", "iphone8"], "")
    assert W.training_args({"devices": ["iphone8"], "ss": "off"}) == (["--devices", "iphone8", "--no-ss"], "")
    assert W.training_args({"devices": ["iphone8"], "ss": " Stage2 "}) == (["--devices", "iphone8", "--ss-mode", "stage2"], "")
    for bad in (1, 0, "on", None, "stage3"):
        assert W.training_args({"devices": ["iphone8"], "ss": bad})[0] is None, bad
    assert W.training_args({"devices": ["nope"]})[0] is None
    d = tempfile.mkdtemp()
    try:
        bcfg = os.path.join(d, "bond_config.json")
        with patch.object(W, "BOND_CONFIG", bcfg), patch.object(W, "bond_running", lambda: False):
            srv = ThreadingHTTPServer(("127.0.0.1", 0), W.ConsoleHandler)     # 隨機埠，不碰 8765
            th = threading.Thread(target=srv.serve_forever, daemon=True)
            th.start()
            try:
                def post(path, body):
                    c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=10)
                    raw = json.dumps(body).encode("utf-8")
                    c.request("POST", path, raw, {"Content-Type": "application/json", "Content-Length": str(len(raw))})
                    out = json.loads(c.getresponse().read().decode("utf-8"))
                    c.close()
                    return out
                for bad in ("of", 1, None, "true"):
                    assert not post("/api/bond/opts", {"ss": bad}).get("ok") and not os.path.exists(bcfg), bad
                assert post("/api/bond/opts", {"ss": False}).get("ok") and W._read_json(bcfg)["ss"] is False
                assert post("/api/bond/opts", {"ss": True}).get("ok") and W._read_json(bcfg)["ss"] is True
                # 三段：存檔一律 false／true／"stage2"（"off" 字串絕不寫進檔案：舊的 is not False 會當成開）
                assert post("/api/bond/opts", {"ss": "off"}).get("ok") and W._read_json(bcfg)["ss"] is False
                assert post("/api/bond/opts", {"ss": "stage2"}).get("ok") and W._read_json(bcfg)["ss"] == "stage2"
                assert post("/api/bond/opts", {"ss": "stage1"}).get("ok") and W._read_json(bcfg)["ss"] is True
            finally:
                srv.shutdown()
                srv.server_close()
    finally:
        shutil.rmtree(d)
    import farm_bond as FB
    assert FB.DEFAULT_CONFIG.get("ss") is True
    html = open(os.path.join(ROOT, "console.html"), encoding="utf-8").read()
    for ctl in ('id="bdSS"', 'id="trSS"', "bdOpts({ss: b.dataset.m})", "JSON.stringify({devices, ss})",
                "ssPaint('bdSS', ssModeOf(s), s.running)", "ssPaint('trSS', trSSMode(), t.running)", "setAim({ss: b.dataset.m})"):
        assert ctl in html, ctl
    # 三段按鈕：三個 SS 控制項都是 off／stage1／stage2 三顆
    import re as _re
    for sid in ("bdSS", "trSS", "evSS"):
        m = _re.search(r'<span class="seg ss-seg" id="%s"[^>]*>(.*?)</span>' % sid, html)
        assert m and _re.findall(r'data-m="(\w+)"', m.group(1)) == ["off", "stage1", "stage2"], sid
    # 開關的 input 是 display:none，外層一定要是 <label> 才點得動
    for sid in ("coopDry",):
        i = html.index(f'id="{sid}"')
        assert html.rfind("<label", 0, i) > html.rfind("</label>", 0, i), sid
    tr = html[html.index('id="trDevs"'):]
    assert tr.index('id="trSS"') > tr.index("</span>"), "trSS 不能在 #trDevs 裡（裝置勾選會把它當裝置）"


def test_stage_aim_and_config_accept_while_paused():
    """後端 /api/stage_aim、/api/config 沒有「執行中就拒絕」的檢查（暫停中改的設定下一場由腳本重讀）。用暫存資料夾，不碰正式檔。"""
    import http.client
    import threading
    from http.server import ThreadingHTTPServer
    d = tempfile.mkdtemp()
    try:
        sdir = os.path.join(d, "stages")
        os.makedirs(sdir)
        W._write_json(os.path.join(sdir, "tst.json"), {"id": "tst", "engine": "unified", "quest_name": "測試",
                                                         "nav": {"source": "event", "list_kw": ["測試"], "title_kw": "測試"},
                                                         "aim": "ally", "shot_ms": 440, "ss": False})
        cfg = os.path.join(d, "config.json")
        W._write_json(cfg, {"allow_stamina_cans": True})
        open(os.path.join(d, "event.pause"), "w").close()
        handler = W.ConsoleHandler
        with patch.object(W, "STAGES_DIR", sdir), patch.object(W, "CONFIG_PATH", cfg), \
             patch.object(W, "EVENT_PAUSEFILE", os.path.join(d, "event.pause")), patch.object(W, "event_running", lambda: True), \
             patch.object(W, "unified_settings", lambda sid: {"id": sid}):
            srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)     # 隨機埠，不碰 8765
            th = threading.Thread(target=srv.serve_forever, daemon=True)
            th.start()
            try:
                def post(path, body):
                    c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=10)
                    raw = json.dumps(body).encode("utf-8")
                    c.request("POST", path, raw, {"Content-Type": "application/json", "Content-Length": str(len(raw))})
                    out = json.loads(c.getresponse().read().decode("utf-8"))
                    c.close()
                    return out
                r = post("/api/stage_aim", {"id": "event:tst", "aim": "smart", "shot_ms": 500, "ss": True})
                assert r.get("ok"), r
                r = post("/api/config", {"allow_stamina_cans": False})
                assert r.get("ok"), r
            finally:
                srv.shutdown()
                srv.server_close()
                th.join(5)
        st = W._read_json(os.path.join(sdir, "tst.json"))
        assert st["aim"] == "smart" and st["shot_ms"] == 500 and st["ss"] is True, st
        assert W._read_json(cfg)["allow_stamina_cans"] is False
    finally:
        shutil.rmtree(d)


def test_battle_stage_registry():
    """戰鬥頁第五版：每關有情境、引擎、可用裝置；活動冒險四台都能用、其他只能主手機。"""
    st = {x["id"]: x for x in W.list_stages()}
    assert st["event:roa"]["engine"] == "event" and st["event:roa"]["scenario"] == "farm"
    assert set(st["event:roa"]["devices"]) == {"iphone8", "iphone7", "main16pm", "ipad"}
    assert st["373"]["scenario"] == "farm" and st["373"]["devices"] == ["main16pm"]
    assert st["library"]["scenario"] == "sweep"
    assert st["reizetsu_agitator"]["scenario"] == "hard" and st["reizetsu_agitator"]["guide"]["gimmicks"]
    assert st["fight"]["src_group"] == "已結束"


def test_switch_stage_at_the_same_time():
    """連續切換關卡：兩個請求同時進來不會出錯（2026-12-01 共用暫存檔名，其中一個找不到檔案），最後的設定也不會混到。"""
    import threading
    d = tempfile.mkdtemp()
    for sid in ("a", "b"):
        with open(os.path.join(d, f"{sid}.json"), "w", encoding="utf-8") as f:
            json.dump({"id": sid, "quest_name": f"關卡 {sid}", "script": f"farm_{sid}.py", "priority_target_slot": 1 if sid == "a" else 4}, f)
    conf = os.path.join(d, "config_test.txt")
    with open(conf, "w", encoding="utf-8") as f:
        json.dump({"stage": "a"}, f)
    errs = []

    def go(sid):
        try:
            for _ in range(15):
                W.switch_stage(sid)
        except Exception as e:
            errs.append(repr(e))
    with patch.object(W, "STAGES_DIR", d), patch.object(W, "CONFIG_PATH", conf), patch.object(W, "clear_avatars", lambda: None):
        ths = [threading.Thread(target=go, args=(x,)) for x in "abab"]
        for t in ths:
            t.start()
        for t in ths:
            t.join()
    cfg = json.load(open(conf, encoding="utf-8"))
    assert not errs, errs[:2]
    assert cfg["script"] == f"farm_{cfg['stage']}.py" and cfg["quest_name"] == f"關卡 {cfg['stage']}", cfg
    assert not [f for f in os.listdir(d) if f.endswith(".tmp")]


def test_ended_stages():
    """活動結束的關卡（關卡檔 "ended"）：列表標 ended、不准開始（單台、連線都擋），時間沒到照常。"""
    import datetime as dt
    tw = dt.timezone(dt.timedelta(hours=8))
    t = dt.datetime(2026, 12, 2, 11, 59, tzinfo=tw)
    assert W.stage_ended({"ended": True}) and not W.stage_ended({}) and not W.stage_ended({"ended": "亂寫"})
    assert not W.stage_ended({"ended": "2026-12-02 11:59"}, now=t - dt.timedelta(minutes=1))
    assert W.stage_ended({"ended": "2026-12-02 11:59"}, now=t)
    st = {x["id"]: x for x in W.list_stages()}
    assert st["event:roa"]["ended"] and not st["event:lib_sweep"]["ended"] and not st["zen"]["ended"]
    with patch.object(W, "farm_running", lambda: False), patch.object(W, "event_running", lambda: False):
        plan, err = W.battle_plan({"stage": "event:roa", "device": "iphone8", "runs": 1})
        assert plan is None and "結束" in err, (plan, err)
        plan, err = W.battle_plan({"stage": "event:roa", "runs": 1, "coop": {"host": "iphone7"}})
        assert plan is None and "結束" in err, (plan, err)


def test_battle_plan_dispatch():
    with patch.object(W, "farm_running", lambda: False), patch.object(W, "event_running", lambda: False), \
         patch.object(W, "accounts_busy", lambda: {}), patch.object(W, "stage_ended", lambda *a, **k: False):
        rows = [{"path": "1 羈絆主力/A01", "name": "A01", "rank": 117, "busy": "刷羈絆"},
                {"path": "1 羈絆主力/A28", "name": "A28", "rank": 102, "busy": ""}]
        with patch.object(W, "battle_accounts", lambda: rows):
            plan, err = W.battle_plan({"stage": "event:roa", "device": "iphone8", "runs": 2})
        # 「階級最高」在伺服器就決定，跳過正被別的腳本用的帳號
        assert plan["kind"] == "event" and plan["args"] == ["--device", "iphone8", "--plan", "roa:2", "--account", "1 羈絆主力/A28"], plan
        with patch.object(W, "battle_accounts", lambda: rows[:1]):
            assert W.battle_plan({"stage": "event:roa", "device": "iphone8"})[0] is None
        plan, err = W.battle_plan({"stage": "event:maou", "device": "ipad", "runs": 1})
        assert "--account" not in plan["args"], plan
        # 還有固定角度或會用舊位置的舊腳本：不管哪台都不能開始，要寫明原因（2026-12-01）
        for dev in ("main16pm", "iphone8"):
            for sid in ("373", "ms0001", "teashiashi", "library", "zen", "miriade", "fujin_raijin", "reizetsu_agitator", "fight"):
                plan, err = W.battle_plan({"stage": sid, "device": dev, "runs": 2})
                assert plan is None and "已停用" in err, (sid, dev, plan, err)
        legacy = [x for x in W.list_stages() if x["engine"] == "legacy" and x["group"] != "nodata"]
        # 只放行清單上的：不在停用清單上、沒聽過的腳本也不能開始
        for fn in ("runner.py", "pilot.py", "assist.py", "some_new_script.py", "/x/y/another.py"):
            assert "已停用" in W.blocked_reason(fn), fn
        assert W.blocked_reason("") == "" and W.blocked_reason(None) == ""
        assert legacy and all(x["blocked"] for x in legacy), [x["id"] for x in legacy if not x["blocked"]]
        assert not any(x.get("blocked") for x in W.list_stages() if x["engine"] == "event")
        with patch.object(W, "busy_msg", lambda d: ""), patch.object(W, "_read_json", lambda p: {"stage": "reizetsu_agitator", "script": "farm_reizetsu.py"}), \
             patch.object(W.subprocess, "Popen", lambda *a, **k: (_ for _ in ()).throw(AssertionError("不能啟動"))):
            ok, msg = W.start_farm_proc(1)          # 舊的 /api/start_farm 也走這裡
            assert not ok and "已停用" in msg, msg
        assert W.battle_plan({"stage": "nope", "device": "main16pm"})[0] is None
        assert W.battle_plan({"stage": "event:roa", "device": "iphone8", "account": "不存在的帳號"})[0] is None
    with patch.object(W, "farm_running", lambda: False), patch.object(W, "event_running", lambda: True):
        plan, err = W.battle_plan({"stage": "event:roa", "device": "iphone8"})
        assert plan is None and "已經有戰鬥任務" in err      # 同一時間只跑一個，不再默默回 ok


def test_coop_plan():
    """四台連線：分到 farm_coop.py；帳號、房主、關卡、半自動不對就擋。"""
    d = tempfile.mkdtemp()
    acc = os.path.join(d, "acc.json")
    with open(acc, "w", encoding="utf-8") as f:
        json.dump({"G/A01 (1)": {"name": "A01"}, "G/A28 (2)": {"name": "A28"}}, f)
    good = {"stage": "event:roa", "runs": 10, "device": "main16pm",
            "coop": {"host": "ipad", "accounts": {"iphone8": "G/A01 (1)", "iphone7": "G/A28 (2)"}}}
    c = good["coop"]
    try:
        with patch.object(W, "farm_running", lambda: False), patch.object(W, "event_running", lambda: False), \
             patch.object(W, "BOND_ACCOUNTS", acc), patch.object(W, "accounts_busy", lambda: {}), \
             patch.object(W, "stage_ended", lambda *a, **k: False):
            plan, err = W.battle_plan(good)
            assert plan == {"kind": "coop", "args": ["--plan", "roa:10", "--host", "ipad", "--accounts",
                                                     "iphone8=G/A01 (1),iphone7=G/A28 (2)"]}, (plan, err)
            assert W.battle_plan(dict(good, coop=dict(c, dry=True)))[0]["args"][-1] == "--dry"
            a = W.battle_plan(dict(good, coop=dict(c, host="iphone7", main=False)))[0]["args"]
            assert a[2:4] == ["--host", "iphone7"] and a[-1] == "--no-main", a
            assert "--no-main" not in W.battle_plan(dict(good, coop=dict(c, host="iphone8", main=True)))[0]["args"]
            a = W.battle_plan(dict(good, coop=dict(c, host="iphone7", main=False, two=True)))[0]["args"]
            assert a[-1] == "--smalls-only" and "--no-main" not in a and set(W.coop_devices(a)) == {"iphone8", "iphone7"}, a
            assert "main16pm" not in W.coop_devices(["--no-main"]) and len(W.coop_devices(["--no-main"])) == 3 and len(W.coop_devices([])) == 4
            for k in ("two", "main"):           # 打錯值不能變成三台、四台
                for v in ("true", 1, 0, None, "false"):
                    p2, e2 = W.battle_plan(dict(good, coop=dict(c, host="iphone7", **{k: v})))
                    assert p2 is None and k in e2, (k, v, p2)
            for h in ("ipad", "main16pm"):      # 兩台只用小帳
                p2, e2 = W.battle_plan(dict(good, coop=dict(c, host=h, two=True)))
                assert p2 is None and e2, (h, p2)
            for bad in (dict(good, coop=dict(c, host="main16pm", main=False)), dict(good, stage="event:lib_sweep"), dict(good, stage="373"), dict(good, semi=True), dict(good, runs=0 or 99),
                        dict(good, coop=True), dict(good, coop=dict(c, host="iphone6")),
                        dict(good, coop=dict(c, accounts={"iphone8": "G/A01 (1)", "iphone7": "G/A01 (1)"})),
                        dict(good, coop=dict(c, accounts={"iphone8": "G/A01 (1)"})),
                        dict(good, coop=dict(c, accounts={"iphone8": "G/A01 (1)", "iphone7": "沒有"}))):
                p, e = W.battle_plan(bad)
                assert p is None and e, (bad, p)
            with patch.object(W, "accounts_busy", lambda: {"G/A28 (2)": "簽到領獎"}):
                assert "簽到領獎" in W.battle_plan(good)[1]
        with patch.object(W, "farm_running", lambda: False), patch.object(W, "event_running", lambda: True):
            assert W.battle_plan(good)[0] is None
    finally:
        shutil.rmtree(d)


def test_switch_stage_keeps_scoped_toggle_when_preset_lacks_it():
    d = tempfile.mkdtemp()
    try:
        os.makedirs(os.path.join(d, "stages"))
        with open(os.path.join(d, "stages", "a.json"), "w") as f:
            json.dump({"quest_name": "A", "script": "farm_373.py", "accept_extra_stage": False}, f)
        with open(os.path.join(d, "stages", "b.json"), "w") as f:
            json.dump({"quest_name": "B", "script": "farm_373.py"}, f)
        cfgp = os.path.join(d, "config.json")
        with open(cfgp, "w") as f:
            json.dump({"stage": "x", "enable_hp_minus_10": True}, f)
        with patch.object(W, "STAGES_DIR", os.path.join(d, "stages")), patch.object(W, "CONFIG_PATH", cfgp), \
             patch.object(W, "clear_avatars", lambda: None):
            cfg = W.switch_stage("a")
            assert cfg["accept_extra_stage"] is False and cfg["enable_hp_minus_10"] is True
            W._write_json(cfgp, dict(cfg, enable_hp_minus_10=False))
            cfg = W.switch_stage("b")            # b 沒有這些鍵：保留現在的值
            assert cfg["accept_extra_stage"] is False and cfg["enable_hp_minus_10"] is False, cfg
            a = json.load(open(os.path.join(d, "stages", "a.json")))
            assert a["enable_hp_minus_10"] is False   # 切走時存回 a
    finally:
        shutil.rmtree(d)


def test_new_stage_is_unified_and_aim_validation():
    ok, err = W.validate_new_stage({"id": "usagi", "quest_name": "兔與龜 · 究極", "quest_keywords": ["兔與龜"],
                                    "title_kw": "兔與龜", "difficulty": "究極"}, set())
    assert ok and ok["engine"] == "unified" and ok["nav"] == {"source": "event", "list_kw": ["兔與龜"], "title_kw": "兔與龜"}, (ok, err)
    assert W.validate_new_stage({"id": "usagi", "quest_name": "兔與龜", "quest_keywords": ["兔與龜"], "difficulty": "究極"}, set())[0] is None
    assert W.validate_new_stage({"id": "x1", "quest_name": "某關卡", "quest_keywords": ["某關卡"], "title_kw": "獎勵關", "difficulty": "究極"}, set())[0] is None
    assert W.validate_stage_aim({"aim": "ally", "aim_slot": 2, "lucifer_slots": [4, 1, 4], "shot_ms": 440, "ss": True})[0] == \
        {"aim": "ally", "aim_slot": 2, "lucifer_slots": [1, 4], "shot_ms": 440, "ss": True}
    for bad in ({"aim": "x"}, {"aim_slot": 5}, {"lucifer_slots": [0]}, {"shot_ms": 50}, {"shot_ms": True}, {"ss": 1}, {"ss": "on"},
                {"ss": None}, {}):
        assert W.validate_stage_aim(bad)[0] is None, bad


def test_ss_mode_normalize():
    """自動 SS 三段（ms/battle/ss_mode.py）：false→off、true→stage1、沒寫→stage1；數字 0→off、1→stage1（同舊的 bool()）；
    存檔值只會是 False／True／"stage2"。"""
    from ms.battle import ss_mode as SM
    assert [SM.normalize(v) for v in (False, True, None, "off", "stage1", "stage2", " STAGE2 ", "x", 1, 0, 0.0, 2)] == \
        ["off", "stage1", "stage1", "off", "stage1", "stage2", "stage2", "stage1", "stage1", "off", "off", "stage1"]
    assert SM.normalize(None, default="off") == "off" and SM.normalize("junk", default="off") == "off"
    # 舊的手寫字串（2026-12-13 審查）：on／true／yes／1 → stage1；false／no／0／"" → off；parse 仍嚴格（API 不收）
    assert [SM.normalize(v) for v in ("on", "TRUE", "yes", "1", "false", "no", "0", "", "  ")] == ["stage1"] * 4 + ["off"] * 5
    assert [SM.parse(v) for v in ("on", "true", "yes", "", "0")] == [None] * 5
    # ss.py 用 default="off"：False／None／0／"off" 都是 off（和以前 bool() 一樣不放）
    assert [SM.normalize(v, default="off") for v in (False, None, 0, "off", True, 1, "stage1", "stage2")] == \
        ["off", "off", "off", "off", "stage1", "stage1", "stage1", "stage2"]
    assert [SM.parse(v) for v in (False, True, "off", "Stage1", "stage2", 1, 0, None, "true", "on")] == \
        ["off", "stage1", "off", "stage1", "stage2", None, None, None, None, None]
    assert [SM.to_field(m) for m in ("off", "stage1", "stage2", False, True, None)] == [False, True, "stage2", False, True, True]
    for m in SM.MODES:            # 存檔值再讀回來一樣；舊讀法（bool()、is not False）只有 off 是關
        f = SM.to_field(m)
        assert SM.normalize(f) == m and bool(f) == (m != "off") and (f is not False) == (m != "off") and SM.enabled(f) == (m != "off")
    # from_config：沒這個鍵 → missing（預設 stage1）；明寫 null → off；其他照 normalize（關卡檔、刷羈絆、指揮艙共用）
    assert SM.from_config({}) == "stage1" and SM.from_config({}, missing="off") == "off" and SM.from_config(None) == "stage1"
    assert SM.from_config({"ss": None}) == "off" and SM.from_config({"ss": None}, missing="stage1") == "off"
    assert [SM.from_config({"ss": v}) for v in (False, True, "stage2", "off", 0, "junk")] == ["off", "stage1", "stage2", "off", "off", "stage1"]
    assert SM.from_config({"x": None}, key="x") == "off" and SM.from_config({"ss": None}, key="x") == "stage1"
    assert W.validate_stage_aim({"ss": "off"})[0] == {"ss": False}
    assert W.validate_stage_aim({"ss": "stage2"})[0] == {"ss": "stage2"}
    assert W.validate_stage_aim({"ss": "stage1"})[0] == {"ss": True}


def test_route_skills_validation():
    """/api/stage_aim 的 route：只帶要改的鍵；skills 用 skills.normalize_slots（認不得的丟掉、mine→ms、補滿 4 格），形狀不對直接拒絕。"""
    v = W.validate_stage_aim
    assert v({"route": {"focus": "enemy", "kinds": ["", "", "", ""]}})[0] == {"route": {"focus": "enemy", "kinds": ["", "", "", ""]}}
    assert v({"route": {"focus": "ally"}})[0] == {"route": {"focus": "ally"}}
    assert v({"route": {"skills": [["gravity", "bogus", "mine"], ["FLY"]]}})[0] == \
        {"route": {"skills": [["gravity", "ms"], ["fly"], [], []]}}
    assert v({"route": {"skills": [["decel"], [], [], []]}})[0] == {"route": {"skills": [["decel"], [], [], []]}}   # 保留代碼照留
    for bad in ({"route": {}}, {"route": {"focus": "x"}}, {"route": {"kinds": ["", ""]}}, {"route": {"other": 1}},
                {"route": {"skills": "gravity"}}, {"route": {"skills": [["a"]] * 5}}, {"route": {"skills": ["gravity"]}},
                {"route": {"skills": None}}, {"route": []}):
        assert v(bad)[0] is None, bad
    assert W.merge_route({"focus": "balance", "kinds": ["pierce", "", "", ""], "skills": [["dw"], [], [], []]},
                         {"focus": "enemy", "kinds": ["", "", "", ""]}) == \
        {"focus": "enemy", "kinds": ["", "", "", ""], "skills": [["dw"], [], [], []]}
    assert W.merge_route(None, {"skills": [[], [], [], ["fly"]]}) == {"skills": [[], [], [], ["fly"]]}
    # 介面上的能力清單＝skills.py 的 IGNORE＋BUFF（保留代碼不顯示），中文名稱一致
    import re as _re
    from ms.battle import skills as SK
    html = open(os.path.join(ROOT, "console.html"), encoding="utf-8").read()
    blk = html[html.index("const SKILL_CODES = ["):html.index("const SKILL_BUFF")]
    pairs = _re.findall(r"\['(\w+)', '([^']+)'\]", blk)
    assert [c for c, _ in pairs] == list(SK.IGNORE + SK.BUFF), pairs
    assert all(SK.ZH[c] == zh for c, zh in pairs), pairs
    buff = _re.findall(r"'(\w+)'", html[html.index("const SKILL_BUFF = ["):html.index("\n", html.index("const SKILL_BUFF = ["))])
    assert buff == list(SK.BUFF), buff


def test_stage_aim_ss_and_skills_round_trip():
    """POST /api/stage_aim（暫存關卡、隨機埠）：ss 三段存成 false／"stage2"／true，真正的 event.load_stage 讀回 False／"stage2"／True
    （2026-12-13 起 ss.py 分得出第 2 段：stage2 一路保留到 ss.auto）；
    存打法重點／球型不洗掉 route.skills；認不得的能力丟掉；unified_settings 帶 ss_mode 與 4 格 skills。"""
    import http.client
    import threading
    from http.server import ThreadingHTTPServer
    from ms.screens import event as E
    d = tempfile.mkdtemp()
    try:
        sdir = os.path.join(d, "stages")
        os.makedirs(sdir)
        path = os.path.join(sdir, "tst.json")
        W._write_json(path, {"id": "tst", "engine": "unified", "quest_name": "測試",
                             "nav": {"source": "event", "list_kw": ["測試"], "title_kw": "測試"}, "aim": "smart",
                             "route": {"focus": "balance", "kinds": ["pierce", "", "", ""], "skills": [["gravity"], [], ["dw", "decel"], []]}})
        with patch.object(W, "STAGES_DIR", sdir), patch.object(E, "STAGES_DIR", sdir):
            assert E.load_stage("tst")["ss"] is True                       # 沒寫 ss＝開（和以前一樣）
            assert W.unified_settings("tst")["ss_mode"] == "stage1"
            _raw = W._read_json(path)
            W._write_json(path, dict(_raw, ss=None))                       # 明寫 null＝關（引擎與指揮艙一致）
            assert E.load_stage("tst")["ss"] is False and W.unified_settings("tst")["ss_mode"] == "off"
            W._write_json(path, _raw)                                      # 還原成沒寫 ss
            assert W.unified_settings("tst")["ss_mode"] == "stage1"
            srv = ThreadingHTTPServer(("127.0.0.1", 0), W.ConsoleHandler)     # 隨機埠，不碰 8765
            th = threading.Thread(target=srv.serve_forever, daemon=True)
            th.start()
            try:
                def post(body):
                    c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=10)
                    raw = json.dumps(body).encode("utf-8")
                    c.request("POST", "/api/stage_aim", raw, {"Content-Type": "application/json", "Content-Length": str(len(raw))})
                    out = json.loads(c.getresponse().read().decode("utf-8"))
                    c.close()
                    return out
                for mode, raw_v, loaded in (("off", False, False), ("stage2", "stage2", "stage2"), ("stage1", True, True)):
                    r = post({"id": "event:tst", "ss": mode})
                    assert r.get("ok") and r["unified"]["ss_mode"] == mode, r
                    assert W._read_json(path)["ss"] == raw_v and type(W._read_json(path)["ss"]) is type(raw_v), mode
                    got = E.load_stage("tst")["ss"]
                    assert got == loaded and type(got) is type(loaded), (mode, got)   # off→False、stage1→True、stage2→"stage2"
                assert post({"id": "event:tst", "ss": "on"}).get("ok") is False
                # 存打法重點／球型（介面只送 focus、kinds）：skills 不能被洗掉
                r = post({"id": "event:tst", "route": {"focus": "enemy", "kinds": ["", "bounce", "", ""]}})
                assert r.get("ok"), r
                rt = W._read_json(path)["route"]
                assert rt == {"focus": "enemy", "kinds": ["", "bounce", "", ""], "skills": [["gravity"], [], ["dw", "decel"], []]}, rt
                assert r["unified"]["route"]["skills"] == [["gravity"], [], ["dw", "decel"], []], r
                # 改能力：認不得的丟掉、mine→ms；focus／kinds 不動
                r = post({"id": "event:tst", "route": {"skills": [["fly", "nope"], ["mine"], [], ["super_dw"]]}})
                assert r.get("ok"), r
                rt = W._read_json(path)["route"]
                assert rt == {"focus": "enemy", "kinds": ["", "bounce", "", ""], "skills": [["fly"], ["ms"], [], ["super_dw"]]}, rt
                assert E.load_stage("tst")["route"]["skills"] == [["fly"], ["ms"], [], ["super_dw"]]
                # 形狀不對：拒絕，檔案不動
                assert post({"id": "event:tst", "route": {"skills": "fly"}}).get("ok") is False
                assert W._read_json(path)["route"]["skills"] == [["fly"], ["ms"], [], ["super_dw"]]
            finally:
                srv.shutdown()
                srv.server_close()
                th.join(5)
    finally:
        shutil.rmtree(d)


def main():
    tests = [(n, f) for n, f in sorted(globals().items()) if n.startswith("test_") and callable(f)]
    failed = 0
    for name, fn in tests:
        try:
            fn()
        except Exception as exc:
            failed += 1
            print(f"FAIL {name}: {exc!r}")
    print(f"{len(tests) - failed}/{len(tests)} passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
