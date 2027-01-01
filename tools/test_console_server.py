"""指揮艙伺服器的離線驗證：腳本能力掃描、關卡分組、頭像裁切、關卡切換、網頁物理與腳本物理一致。
不啟動伺服器、不連接手機、不碰正式的 config.json / stages。"""
import ast
import json
import math
import os
import random
import shutil
import subprocess
import sys
import tempfile
import threading
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
# 2026-12-15：這支測試的 mkdtemp 全放在同一個暫存資料夾底下，結束（含失敗、例外、被終止）一定整個刪掉（比照 test_ss_all）
import atexit, signal  # noqa: E401,E402
_TMP = tempfile.mkdtemp(prefix="ms_console_server_")
tempfile.tempdir = _TMP
atexit.register(shutil.rmtree, _TMP, True)
for _sig in (signal.SIGTERM, signal.SIGHUP):
    signal.signal(_sig, lambda n, f: sys.exit(128 + n))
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
        "[2026-11-22 00:19:30] [iphonexs] 完成 1 羈絆主力/A29 (1)：{}\n"
        "[2026-11-22 00:19:51] [iphone8] 失敗：友情暗語的鎖點了 2 次還是灰的（不存回、不記為完成）\n"
        "[2026-11-22 00:20:39] [iphone8] 1 羈絆主力 沒有剩下要刷的帳號了；另有 7 個 4 小時內剛刷過，最早 03:50 後才能再刷\n"
        "[2026-11-22 00:20:40] ===== 刷羈絆結束 =====\n")
    r = W.run_summary(p, False)
    assert r["end"] == "11-22 00:20" and "4 小時內剛刷過" in r["reason"] and r["ok"] == 1 and r["fail"] == 1, r
    assert W.run_summary(p, True) is None
    open(p, "a", encoding="utf-8").write("[2026-11-22 17:00:00] ===== 任選徽章開始 =====\n[2026-11-22 17:24:19] ===== 任選徽章結束：今天領到 72、失敗 2 =====\n")
    r = W.run_summary(p, False)
    assert r["reason"] == "今天領到 72、失敗 2" and r["ok"] is None, r


def test_proc_snapshot_lists_once_per_read():
    """看狀態的請求只查一次行程；停止／開始（沒包 proc_snapshot）每次現查；run_summary 的 recheck 也要現查；用完就丟。"""
    bond = [(11, f"/usr/bin/python3 -u {W.BASE_DIR}/farm_bond.py --once")]
    calls, now = [], {"rows": bond}

    def lister():
        calls.append(1)
        return list(now["rows"])
    with patch.object(W, "_list_procs", lister):
        with W.proc_snapshot():
            assert W.bond_running() and not W.training_running() and W.bond_running()
            assert len(calls) == 1, calls
            now["rows"] = []
            assert W.bond_running()                      # 同一個請求看到的一致
        assert not W.bond_running() and not W.bond_running() and len(calls) == 3, calls
        with W.proc_snapshot():                          # 下一個請求不會沿用上一個的
            assert not W.bond_running()
            p = os.path.join(tempfile.mkdtemp(), "x.log")
            open(p, "w", encoding="utf-8").write("[2026-12-25 10:00:00] ===== 刷羈絆開始：全自動 =====\n")
            now["rows"] = bond                           # 查完行程後才啟動：不可以說成「沒有正常結束」
            assert W.run_summary(p, False, W.bond_running) is None
        try:
            with W.proc_snapshot():
                raise ValueError
        except ValueError:
            pass
        n = len(calls)
        W.bond_running(), W.bond_running()
        assert len(calls) == n + 2, "出錯的請求也要把清單丟掉"
    src = open(W.__file__, encoding="utf-8").read()
    assert src.count("with proc_snapshot():") == 3 and "with proc_snapshot():" not in src[src.index("    def do_POST("):], "只能包讀取端點"


def _log_day():
    """測試用的「現在」（台灣時間中午）：固定時間，跨日、跨 4:00 時跑也一樣。"""
    import datetime as dt

    class Clock(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 25, 12, 0, 0, tzinfo=tz)
    return patch.object(dt, "datetime", Clock)


def test_run_summary_long_run():
    """一輪超過 4000 行：數字、停止原因要看整輪；沒有結束行要說沒有正常結束；看到上限還沒有開始行就不給數字。"""
    d = tempfile.mkdtemp()
    p = os.path.join(d, "x.log")
    T = "[2026-12-25 10:00:00] "
    old = [T + "===== 刷羈絆開始：全自動 =====", T + "[iphone8] 完成 1 羈絆主力/A30 (9)：{}", T + "===== 刷羈絆結束 ====="]
    head = [T + "===== 刷羈絆開始：全自動 ====="] + [T + f"[iphone8] 完成 1 羈絆主力/A0{i} ({i})：{{}}" for i in range(5)] \
        + [T + "[iphone8] 失敗：卡住"] * 3 + [T + "[iphone8] 未預期的錯誤：x"]
    fill, end = [T + "[iphone8] -> tap (0.5, 0.5) 結算"], [T + "===== 刷羈絆結束 ====="]

    def run(rows):
        with open(p, "w", encoding="utf-8") as f:
            f.write("\n".join(rows) + "\n")
        return W.run_summary(p, False, lambda: False)
    r = run(old + head + fill * 6000 + end)
    assert (r["ok"], r["fail"]) == (5, 3) and "程式出錯停下" in r["reason"] and "不完整" not in r["reason"], r
    r = run(old + head + fill * 6000)
    assert r["stop_code"] == "no_end" and (r["ok"], r["fail"]) == (5, 3), r
    r = run(old + head + fill * (W.LOG_CAP + 5) + end)
    assert r["ok"] is None and r["fail"] is None and "紀錄太長，數字不完整" in r["reason"] and "跑完了" not in r["reason"], r
    r = run(old + head + fill * (W.LOG_CAP + 5))
    assert r["stop_code"] == "no_end" and r["ok"] is None and "紀錄太長，數字不完整" in r["reason"], r


def test_run_summary_reads_only_new_part():
    """檔案沒變：不開檔；日誌變長：只讀新增的；重寫、換檔：重讀；改到回傳值不影響下一次；記住的檔案數有上限。"""
    import builtins
    d = tempfile.mkdtemp()
    p = os.path.join(d, "x.log")
    T = "[2026-12-25 10:00:00] "
    with open(p, "w", encoding="utf-8") as f:
        f.write(T + "===== 刷羈絆開始：全自動 =====\n" + (T + "[iphone8] 完成 A：{}\n") * 9000 + T + "===== 刷羈絆結束 =====\n")
    real, opened, read = builtins.open, [], []

    def spy(path, *a, **k):
        f = real(path, *a, **k)
        if path != p:
            return f
        opened.append(1)

        class F:
            def read(self, n=-1):
                b = f.read(n)
                read.append(len(b))
                return b

            def __enter__(self): return self

            def __exit__(self, *a): f.close()

            def __getattr__(self, n): return getattr(f, n)
        return F()
    with patch.object(builtins, "open", spy):
        r = W.run_summary(p, False)
        assert r["ok"] == 9000 and opened, r
        r["stops"].append("x")
        opened.clear()
        r = W.run_summary(p, False)
        assert r["ok"] == 9000 and r["stops"] == [] and not opened, "檔案沒變不可以重讀"
        with real(p, "ab") as f:                                       # 寫到一半的行（切在中文字中間）
            f.write((T + "===== 刷羈絆開").encode()[:-1])
        read.clear()
        assert W.run_summary(p, False)["ok"] == 9000 and sum(read) < 20000, sum(read)
        with real(p, "ab") as f:
            f.write("開".encode()[-1:] + ("始：全自動 =====\n" + T + "[iphone8] 完成 B：{}\n").encode())
        read.clear()
        r = W.run_summary(p, False)
        assert (r["stop_code"], r["ok"]) == ("no_end", 1) and sum(read) < 20000, (r, sum(read))
    with open(p, "w", encoding="utf-8") as f:                          # 重寫（變短）
        f.write(T + "===== 刷羈絆開始：全自動 =====\n" + T + "===== 刷羈絆結束 =====\n")
    assert W.run_summary(p, False)["ok"] == 0
    with open(p + "2", "w", encoding="utf-8") as f:                    # 換成別的檔（變長）
        f.write(T + "===== 刷羈絆開始：全自動 =====\n" + (T + "[iphone8] 完成 A：{}\n") * 50 + T + "===== 刷羈絆結束 =====\n")
    os.replace(p + "2", p)
    assert W.run_summary(p, False)["ok"] == 50
    for i in range(W.LOG_KEEP + 5):
        shutil.copy(p, f"{p}.{i}")
        W.run_summary(f"{p}.{i}", False)
    assert len(W._LOG_WINS) <= W.LOG_KEEP and len(W._RUN_MEMO) <= W.LOG_KEEP


def test_log_back_same_as_full_read():
    """邊寫邊讀、小區塊、多執行緒：結果要和整份讀進來再找一樣。"""
    rnd = random.Random(1225)
    d = tempfile.mkdtemp()
    p = os.path.join(d, "x.log")
    full = ""
    with patch.object(W, "LOG_BLOCK", 97), patch.object(W, "LOG_CAP", 60):
        for _ in range(300):
            new = "".join(rnd.choice(["S 開始", "字" * rnd.randint(0, 90), "ab"]) + rnd.choice(["\n", "\n", "\n", ""]) for _ in range(rnd.randint(0, 9)))
            if rnd.random() < 0.02:
                full = ""
            full += new
            with open(p, "w" if full == new else "a", encoding="utf-8") as f:
                f.write(new)
            rows = full.split("\n")
            rows = rows[:-1] if rows[-1] == "" else rows
            i = max((i for i, l in enumerate(rows) if "S" in l), default=None)
            got = []
            ts = [threading.Thread(target=lambda: got.append(W._log_back(p, lambda l: "S" in l)[:2])) for _ in range(3)]
            [t.start() for t in ts], [t.join() for t in ts]
            assert len(got) == 3 and got[0] == got[1] == got[2]
            if i is not None and len(rows) - i <= 60:
                assert got[0] == (rows[i:], "found"), (got[0], rows[i:])
            else:
                assert got[0][1] == ("cut" if len(rows) > 61 else got[0][1]) != "found" and rows[-60:] == got[0][0][-60:], got[0]


def test_event_and_training_count_whole_day():
    """打得多的日子（好幾千行）：今天過關、這一輪進度、訓練過關數都要算到全部；前一天的不算。"""
    d = tempfile.mkdtemp()
    log, tr = os.path.join(d, "event.log"), os.path.join(d, "training.log")
    name = W.event_stages()[0][1]
    win = f"[iphone8] 過關：{name}（第 1/1 場）"
    fill = "[iphone8] -> tap (0.5, 0.5) 結算"

    def ev(rows):
        with open(log, "w", encoding="utf-8") as f:
            f.write("\n".join(rows) + "\n")
        with patch.object(W, "EVENT_LOG", log), patch.object(W, "EVENT_LEDGER", os.path.join(d, "none")), \
                patch.object(W, "event_running", lambda: True), patch.object(W, "usb_ids", lambda: []):
            return W.event_state()
    with _log_day():
        A, B = "[2026-12-25 03:59:59] ", "[2026-12-25 04:00:00] "
        st = ev([A + win] * 7 + ([B + win] + [B + fill] * 99) * 50)
        assert st["stages"][0]["today"] == 50, st["stages"][0]
        go = f"===== 活動冒險開始：iphone8，{name} ×50 ====="
        st = ev([A + go] + ([B + fill] * 99 + [B + win]) * 40)
        assert (st["run_done"], st["run_total"], st["stages"][0]["today"]) == (40, 50, 40), st
        st = ev([A + go] + [A + win] * 5 + [B + win] * 2)              # 跨過 4:00 的一輪：進度算整輪，今天只算 4:00 以後
        assert (st["run_done"], st["run_total"], st["stages"][0]["today"]) == (7, 50, 2), st
        with open(tr, "w", encoding="utf-8") as f:
            f.write("[2026-12-24 23:59:59] [iphone8] 打完回到主選單（x）\n" + "".join(
                f"[2026-12-25 00:00:01] [iphone8] {m}（x，16 發，251 秒）\n" + f"[2026-12-25 00:00:02] {fill}\n" * 499
                for m in ["打完回到主選單"] * 8 + ["打完回到冒險選單"] * 2))
        with patch.object(W, "TRAINING_LOG", tr), patch.object(W, "TRAINING_LEDGER", os.path.join(d, "none")), \
                patch.object(W, "training_running", lambda: False), patch.object(W, "usb_ids", lambda: []):
            assert W.training_state()["clears_today"] == 10


def test_attention_whole_24_hours():
    """同一個帳號 24 小時內失敗兩次、中間隔 7000 行：要列出；超過 24 小時的不算。"""
    d = tempfile.mkdtemp()
    log = os.path.join(d, "bond.log")
    acc = lambda t, n: f"[{t}] [iphone8] ===== 帳號 1 羈絆主力/{n} (1)（x / 1）=====\n[{t}] [iphone8] 失敗：卡住\n"
    with open(log, "w", encoding="utf-8") as f:
        f.write(acc("2026-12-24 11:59:00", "A02") + acc("2026-12-24 13:00:00", "A01") + "[2026-12-24 14:00:00] [iphone8] -> tap\n" * 7000
                + acc("2026-12-25 11:00:00", "A01") + acc("2026-12-25 11:10:00", "A02"))
    with _log_day(), patch.object(W, "BOND_LOG", log), patch.object(W, "TRAINING_LOG", os.path.join(d, "none")), \
            patch.object(W, "GACHA_LOG", os.path.join(d, "none")), patch.object(W, "device_battery", lambda n: None):
        a = W.attention()
    assert [(x["name"], x["n"]) for x in a] == [("A01", 2)], a


def test_run_summary_which_phone_stopped():
    """「這台先停」要寫是哪一台，不是時間；同一台只寫一次。"""
    p = os.path.join(tempfile.mkdtemp(), "x.log")
    T = "[2026-11-28 13:39:16] "
    stop = "連續 3 個帳號出錯，這台先停（另一台繼續）\n"
    with open(p, "w", encoding="utf-8") as f:
        f.write(T + "===== 訓練冒險開始：iphone8、iphonexs =====\n" + (T + "[iphonexs] " + stop) * 2 + T + "===== 訓練冒險結束 =====\n")
    r = W.run_summary(p, False)["reason"]
    assert "；iPhone XS 連續出錯先停" in r and "2026" not in r and r.count("iPhone XS") == 1, r


def test_bond_stop_gives_60_seconds():
    """刷羈絆按停止：TERM 後 25 秒才結束不可以 KILL；一直不結束，60 秒後才 KILL，而且只對按停止當下那一場。回應不等這 60 秒。"""
    import types
    import urllib.request
    from http.server import ThreadingHTTPServer
    old, new = (301, "a"), (302, "b")
    for need in (25, None):
        clock, sent = [1000.0], []

        def sleep(s): clock[0] += s

        def ids(pat):
            term = next((t for t, sig, _ in sent if sig == "TERM"), None)
            return ([] if need and term and clock[0] >= term + need else [old]) + ([new] if term and clock[0] >= term + 5 else [])
        with patch.object(W, "script_ids", ids), patch.object(W, "signal_scripts", lambda p, sig, t, children=False: sent.append((clock[0], sig, list(t)))), \
                patch.object(W, "time", types.SimpleNamespace(time=lambda: clock[0], sleep=sleep)), \
                patch.object(W, "BOND_STOPFILE", os.path.join(tempfile.mkdtemp(), "b.stop")):
            srv = ThreadingHTTPServer(("127.0.0.1", 0), W.ConsoleHandler)
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{srv.server_address[1]}/api/bond/stop", b"{}", timeout=10) as r:
                    assert json.loads(r.read())["forced"] is True
                for t in threading.enumerate():
                    if t.name == "bond-kill":
                        t.join(20)
                        assert not t.is_alive()
            finally:
                srv.shutdown()
                srv.server_close()
        assert [x[1] for x in sent] == ["TERM"] + ([] if need else ["KILL"]) and all(x[2] == [old] for x in sent), sent
        assert need or 60 <= sent[1][0] - sent[0][0] < 62, sent


def test_bond_start_while_stopping():
    """按過停止、上一輪還在收尾時按開始：要說還在收尾、不啟動；沒按過停止照舊回 ok。"""
    from http.server import ThreadingHTTPServer
    import urllib.request
    stop, started = os.path.join(tempfile.mkdtemp(), "b.stop"), []
    srv = ThreadingHTTPServer(("127.0.0.1", 0), W.ConsoleHandler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def post():
        q = urllib.request.Request(f"http://127.0.0.1:{srv.server_address[1]}/api/bond/start", b"{}", {"Content-Type": "application/json"})
        with urllib.request.urlopen(q, timeout=10) as r:
            return json.loads(r.read())
    try:
        with patch.object(W, "BOND_STOPFILE", stop), patch.object(W, "bond_running", lambda: True), \
                patch.object(W, "launch_script", lambda *a, **k: started.append(a)):
            assert post() == {"ok": True}
            open(stop, "w").close()
            r = post()
            assert not r["ok"] and "還在收尾" in r["msg"] and os.path.exists(stop) and not started, r
    finally:
        srv.shutdown()
        srv.server_close()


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
        f"[{t(26)}] [iphonexs] ===== 帳號 1 羈絆主力/A01 (1)（A01 / 1）=====\n"
        f"[{t(25)}] [iphonexs] 失敗：已停止（不存回、不記為完成）\n"
        f"[{t(24)}] [iphonexs] 失敗：卡住\n")
    with patch.object(W, "BOND_LOG", log), patch.object(W, "TRAINING_LOG", os.path.join(d, "none")), \
            patch.object(W, "GACHA_LOG", os.path.join(d, "none")), patch.object(W, "device_battery", lambda n: None):
        a = W.attention()
    assert [(x["name"], x["n"]) for x in a] == [("A28", 2)], a
    assert a[0]["reason"] == "友情暗語的鎖點了 2 次還是灰的", a


def test_capture_name_is_restricted():
    ok = lambda f: bool(W.CAPTURE_NAME_RE.fullmatch(os.path.basename(f)))      # /api/capture.png 用的同一條
    assert ok("1122-002038_stop.png") and ok("1122-002038_stop.jpg") and not ok("../../etc/passwd") and not ok("now.png")
    assert not ok("1122-002038_stop.gif") and not ok("1122-002038_stop.jpg.tmp")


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
        a, err = W.event_args({"device": "iphonexs", "plan": {"roa": "1", "maou": 3}})
    assert a == ["--device", "iphonexs", "--plan", "roa:1,maou:3", "--account", "1 羈絆主力/A01"], a
    for bad in ({"device": "x", "plan": {"roa": 1}}, {"device": "iphone8", "plan": {"nope": 1}},
                {"device": "iphone8", "plan": {"roa": W.EVENT_MAX + 1}}, {"device": "iphone8", "plan": {"roa": -1}},
                {"device": "iphone8", "plan": {"roa": "a"}}, {"device": "iphone8", "plan": {"roa": 0, "maou": 0}}):
        a, err = W.event_args(bad)
        assert a is None and err, (bad, a, err)
    # 書庫：四台都開放每種篩選（iPhone XS 2026-12-22 起）。lib_sweep 的篩選讀 config.json 書庫卡片：測試把 _config 換成假的，不看正式設定
    import event_screens as ES
    acc = [{"path": "1 羈絆主力/A01", "name": "A01", "rank": 117, "busy": ""}]
    for cfg in ({"library_filter_traps": ["無陷阱"], "library_check_traps": True}, {}, {"library_filter_traps": ["傷害壁"]},
                {"library_filter_traps": ["無陷阱", "傷害壁"]}):
        with patch.object(W, "battle_accounts", lambda: acc), patch.object(ES, "_config", lambda cfg=cfg: dict(cfg)):
            for dev in ("main16pm", "iphone8", "ipad", "iphonexs"):
                a, err = W.event_args({"device": dev, "plan": {"lib_sweep": 1}})
                assert err == "" and a[:4] == ["--device", dev, "--plan", "lib_sweep:1"], (cfg, dev, a, err)
    with patch.object(W, "battle_accounts", lambda: acc), patch.object(ES, "_config", lambda: {"library_filter_traps": ["無陷阱"]}):
        for sid in ("lib_dw", "lib_mine", "lib_warp"):   # 各陷阱篩選：XS 也准
            a, err = W.event_args({"device": "iphonexs", "plan": {sid: 1}})
            assert err == "" and a[:4] == ["--device", "iphonexs", "--plan", f"{sid}:1"], (sid, a, err)
        for dev in ("iphonexs", "iphone8", "main16pm", "ipad"):       # lib_notrap 是重打：只限 A28，開始前就擋並說原因
            a, err = W.event_args({"device": dev, "plan": {"lib_notrap": 1}})
            assert a is None and "A28" in err, (dev, a, err)
    a28 = [{"path": "1 羈絆主力/A28 (010160767)", "name": "A28", "rank": 113, "busy": ""}]
    with patch.object(W, "battle_accounts", lambda: a28), patch.object(ES, "_config", lambda: {"library_filter_traps": ["無陷阱"]}):
        for dev in ("iphonexs", "iphone8"):
            a, err = W.event_args({"device": dev, "plan": {"lib_notrap": 1}})
            assert err == "" and a[-1] == a28[0]["path"], (dev, a, err)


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
    assert set(st["event:roa"]["devices"]) == {"iphone8", "iphonexs", "main16pm", "ipad"}
    # 書庫掃蕩只開放量過位置的裝置（iPhone XS 2026-12-22 起四種設定都開放）；篩選照 config.json 書庫卡片，測試換成假的
    import event_screens as ES
    for traps in (["無陷阱"], ["地雷"]):
        with patch.object(ES, "_config", lambda traps=traps: {"library_filter_traps": traps}):
            st = {x["id"]: x for x in W.list_stages()}
            for sid in ("lib_sweep", "lib_notrap", "lib_dw", "lib_mine", "lib_warp"):
                assert st[f"event:{sid}"]["devices"] == ["main16pm", "iphone8", "ipad", "iphonexs"], (traps, sid, st[f"event:{sid}"]["devices"])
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
        plan, err = W.battle_plan({"stage": "event:roa", "runs": 1, "coop": {"host": "iphonexs"}})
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
            "coop": {"host": "ipad", "accounts": {"iphone8": "G/A01 (1)", "iphonexs": "G/A28 (2)"}}}
    c = good["coop"]
    try:
        with patch.object(W, "farm_running", lambda: False), patch.object(W, "event_running", lambda: False), \
             patch.object(W, "BOND_ACCOUNTS", acc), patch.object(W, "accounts_busy", lambda: {}), \
             patch.object(W, "stage_ended", lambda *a, **k: False):
            plan, err = W.battle_plan(good)
            assert plan == {"kind": "coop", "args": ["--plan", "roa:10", "--host", "ipad", "--accounts",
                                                     "iphone8=G/A01 (1),iphonexs=G/A28 (2)"]}, (plan, err)
            assert W.battle_plan(dict(good, coop=dict(c, dry=True)))[0]["args"][-1] == "--dry"
            a = W.battle_plan(dict(good, coop=dict(c, host="iphonexs", main=False)))[0]["args"]
            assert a[2:4] == ["--host", "iphonexs"] and a[-1] == "--no-main", a
            assert "--no-main" not in W.battle_plan(dict(good, coop=dict(c, host="iphone8", main=True)))[0]["args"]
            a = W.battle_plan(dict(good, coop=dict(c, host="iphonexs", main=False, two=True)))[0]["args"]
            assert a[-1] == "--smalls-only" and "--no-main" not in a and set(W.coop_devices(a)) == {"iphone8", "iphonexs"}, a
            assert "main16pm" not in W.coop_devices(["--no-main"]) and len(W.coop_devices(["--no-main"])) == 3 and len(W.coop_devices([])) == 4
            for k in ("two", "main"):           # 打錯值不能變成三台、四台
                for v in ("true", 1, 0, None, "false"):
                    p2, e2 = W.battle_plan(dict(good, coop=dict(c, host="iphonexs", **{k: v})))
                    assert p2 is None and k in e2, (k, v, p2)
            for h in ("ipad", "main16pm"):      # 兩台只用小帳
                p2, e2 = W.battle_plan(dict(good, coop=dict(c, host=h, two=True)))
                assert p2 is None and e2, (h, p2)
            for bad in (dict(good, coop=dict(c, host="main16pm", main=False)), dict(good, stage="event:lib_sweep"), dict(good, stage="373"), dict(good, semi=True), dict(good, runs=0 or 99),
                        dict(good, coop=True), dict(good, coop=dict(c, host="iphone6")),
                        dict(good, coop=dict(c, accounts={"iphone8": "G/A01 (1)", "iphonexs": "G/A01 (1)"})),
                        dict(good, coop=dict(c, accounts={"iphone8": "G/A01 (1)"})),
                        dict(good, coop=dict(c, accounts={"iphone8": "G/A01 (1)", "iphonexs": "沒有"}))):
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


# ---------- 沿用手機存檔（--keep-phone-save）與「手機存檔有變動」停止（2026-12-14） ----------
A28, A01 = "1 羈絆主力/A28 (010160767)", "1 羈絆主力/A01 (010111111)"


def _summary(start, *body, end, path_name="x.log"):
    d = tempfile.mkdtemp()
    try:
        p = os.path.join(d, path_name)
        with open(p, "w", encoding="utf-8") as f:
            f.write("".join(f"[2026-12-14 10:20:{i:02d}] {l}\n" for i, l in enumerate([start, *body, end])))
        return W.run_summary(p, False)
    finally:
        shutil.rmtree(d)


def test_run_summary_phone_save_changed():
    """最後一行寫「手機上的存檔沒有覆蓋」：stop_code 有值、寫得出裝置與帳號、不是「跑完了」、不算失敗或打輸。"""
    ev = f"===== 活動冒險開始：iphone8，魔王 ×2，帳號 {A28} ====="
    key = "手機上的存檔沒有覆蓋、沒有開打"
    # 新格式（原因裡有全形括號也行）
    for why in (f"{A28} 在上次存回後有變動", f"{A28} 在上次存回後有變動（可能是你手動改了隊伍）"):
        r = _summary(ev, end=f"===== 活動冒險結束（停止：iphone8 {key}：{why}）=====")
        assert r["stop_code"] == "phone_save_changed" and r["task"] == "solo", r
        assert r["stops"] == [{"device": "iphone8", "label": "iPhone 8", "account": A28, "name": "A28", "why": "在上次存回後有變動",
                                "kind": "keep", "can_keep": True}], r
        assert r["reason"] == "手機存檔有變動，已停止（沒有覆蓋、沒有開打）：iPhone 8 A28" and not (r["ok"] or r["fail"] or r["lost"]), r
    # 舊格式：帳號和原因在上面的「停止」那一行（farm_event.on_fail＋msctl.PhoneSaveChanged 的寫法）
    old = f"===== 活動冒險結束（停止：iphone8 {key}；原因看上面的「停止」那一行） ====="
    line = lambda why, tail="": f"[iphone8] 停止：iphone8 上的 {A28}：{why}。這次沒有覆蓋手機上的存檔，也沒有開打{tail}"
    r = _summary(ev, line("手機上的存檔在上次存回後有變動（可能是你手動改了隊伍或打過關，也可能是上次腳本沒收尾就被關掉）",
                          "。要沿用手機上現在的存檔，請加 --keep-phone-save 再跑一次（指揮艙不能加，要用指令）；先不要加，確認哪一份才是新的"), end=old)
    assert [(s["device"], s["account"], s["why"], s["can_keep"]) for s in r["stops"]] == [("iphone8", A28, "在上次存回後有變動", True)], r
    r = _summary(ev, end=old)                # 那一行不在：帳號用這次開始時排的
    assert r["stop_code"] == "phone_save_changed" and r["stops"][0]["account"] == A28 and r["stops"][0]["why"] == "", r
    assert r["stops"][0]["kind"] == "unsure", r            # 不知道原因：不建議去勾
    # 多台：連線、刷羈絆、訓練；其他帳號打完的照樣數，「收到停止」是跟著停的、不寫成手動停止
    two = f"（停止：iphone8 {key}：{A28} 在上次存回後有變動；iphonexs {key}：{A01} 在上次離開後有變動）"
    r = _summary(f"===== 活動冒險開始（2 台連線）：房主 iphonexs，魔王 ×2；iphone8 {A28}、iphonexs {A01} =====", "[iphonexs] 收到停止",
                 end=f"===== 活動冒險結束{two}=====")
    assert r["task"] == "coop" and [(s["device"], s["name"], s["why"]) for s in r["stops"]] == \
        [("iphone8", "A28", "在上次存回後有變動"), ("iphonexs", "A01", "在上次離開後有變動")] and "手動" not in r["reason"], r
    r = _summary(f"===== 活動冒險開始（2 台連線）：房主 iphonexs，魔王 ×2；iphone8 {A28}、iphonexs {A01} =====", end=f"===== 活動冒險結束（停止：iphonexs {key}）=====")
    assert r["stops"][0]["account"] == A01, r
    for task in ("刷羈絆", "訓練冒險"):
        r = _summary(f"===== {task}開始：全自動 =====", f"[iphonexs] 完成 {A01}：{{}}", f"[iphone8] 失敗：{key}", "[iphonexs] 失敗：卡住",
                     end=f"===== {task}結束{two} =====")
        assert r["stop_code"] and r["task"] == "other" and len(r["stops"]) == 2 and (r["ok"], r["fail"], r["lost"]) == (1, 1, 0), r
    # 同一段還有危險畫面：不能被蓋掉
    r = _summary("===== 刷羈絆開始：全自動 =====", "[iphonexs] 危險畫面：停", end=f"===== 刷羈絆結束{two}=====")
    assert r["reason"].startswith("手機存檔有變動") and "危險畫面" in r["reason"], r
    # 另一台是別種原因（ms/core/runner.note_end）：分開寫，不當成這台的原因，也不能只剩「跑完了」
    lost = f"打完了但存回失敗，進度還在手機上：{A01}"
    r = _summary("===== 刷羈絆開始：全自動 =====", end=f"===== 刷羈絆結束（停止：iphone8 {key}：{A28} 在上次存回後有變動；iphonexs {lost}）=====")
    assert len(r["stops"]) == 1 and r["stops"][0]["why"] == "在上次存回後有變動" and r["notes"] == [f"iPhone XS {lost}"] and lost in r["reason"], r
    r = _summary("===== 訓練冒險開始：iphonexs =====", end=f"===== 訓練冒險結束（停止：iphonexs {lost}）=====")
    assert (r["reason"], r["stop_code"], r["stops"]) == (f"iPhone XS {lost}", "", []), r
    # 短原因直接用例外全文（runner._short(e)）也行
    r = _summary(ev, end=f"===== 活動冒險結束（停止：iphone8 {key}：iphone8 上的 {A28}：手機上的存檔在上次存回後有變動（可能是你手動改了隊伍）。這次沒有覆蓋手機上的存檔，也沒有開打）=====")
    assert r["stops"][0]["account"] == A28 and r["stops"][0]["why"] == "在上次存回後有變動", r
    # 改暱稱：自己的統計還在，停止說明不重複
    r = _summary("===== 改暱稱開始：iphone8；待改 7 個 =====", end=f"===== 改暱稱結束：遊戲內已改 3 / 10（停止：iphone8 {key}：{A28} 在上次存回後有變動）=====")
    assert r["stop_code"] and r["reason"] == "手機存檔有變動，已停止（沒有覆蓋、沒有開打）：iPhone 8 A28；遊戲內已改 3 / 10" and r["fail"] is None, r
    # 沒有這個關鍵字：和以前一樣
    r = _summary(ev, "[iphone8] 帳號 x 完成：打了 2/2 場", end="===== 活動冒險結束 =====")
    assert (r["reason"], r["stop_code"], r["stops"], r["ok"]) == ("跑完了", "", [], 1), r
    r = _summary(ev, "[iphone8] 打輸了：隊伍全滅（關遊戲、不存回）", end="===== 活動冒險結束 =====")
    assert (r["lost"], r["fail"], r["stop_code"]) == (1, 0, ""), r
    r = _summary(ev, "[iphone8] 收到停止", end="===== 活動冒險結束 =====")
    assert r["reason"] == "手動停止" and r["stop_code"] == "", r


def test_attention_ignores_phone_save_stop():
    import datetime as dt
    t = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S")
    d = tempfile.mkdtemp()
    log = os.path.join(d, "bond.log")
    with open(log, "w", encoding="utf-8") as f:
        f.write(f"[{t}] [iphone8] ===== 帳號 {A28}（A28 / 1）=====\n" + f"[{t}] [iphone8] 失敗：iphone8 手機上的存檔沒有覆蓋、沒有開打\n" * 3)
    try:
        with patch.object(W, "BOND_LOG", log), patch.object(W, "TRAINING_LOG", os.path.join(d, "none")), \
                patch.object(W, "GACHA_LOG", os.path.join(d, "none")), patch.object(W, "device_battery", lambda n: None):
            assert W.attention() == []
    finally:
        shutil.rmtree(d)


def test_keep_phone_save_start():
    """真的走 HTTP（隨機埠）：Popen、外部程式、日誌、停止檔全換成假的，確認什麼時候會帶 --keep-phone-save、什麼時候完全不啟動。"""
    import http.client
    import threading
    import types
    from http.server import ThreadingHTTPServer
    d = tempfile.mkdtemp()
    acc = os.path.join(d, "acc.json")
    with open(acc, "w", encoding="utf-8") as f:
        json.dump({A01: {"name": "A01"}, A28: {"name": "A28"}}, f)
    started, state = [], {"event": False, "busy": ""}

    def no_run(args, **k):
        assert args[0] not in ("pkill",), args
        return types.SimpleNamespace(stdout="" if k.get("text") else b"", stderr="", returncode=1)
    fake = types.SimpleNamespace(Popen=lambda args, **k: started.append(args), run=no_run, DEVNULL=subprocess.DEVNULL)
    names = [n for n in dir(W) if n.isupper() and isinstance(getattr(W, n), str) and os.path.isabs(getattr(W, n))
             and getattr(W, n).endswith((".log", ".stop", ".pause", ".json"))]
    patches = [patch.object(W, n, os.path.join(d, n + os.path.splitext(getattr(W, n))[1])) for n in names]
    patches += [patch.object(W, "BOND_ACCOUNTS", acc), patch.object(W, "subprocess", fake), patch.object(W, "accounts_busy", lambda: {}),
                patch.object(W, "event_running", lambda: state["event"]), patch.object(W, "farm_running", lambda: False),
                patch.object(W, "busy_msg", lambda *a: state["busy"]), patch.object(W, "device_users", lambda: {}),
                patch.object(W, "battle_accounts", lambda: [{"path": A01, "name": "A01", "rank": 130, "busy": ""}]),
                patch.object(W, "stage_ended", lambda *a, **k: False)]
    for p in patches:
        p.start()
    srv = ThreadingHTTPServer(("127.0.0.1", 0), W.ConsoleHandler)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    try:
        def post(path, body):
            c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=10)
            c.request("POST", path, json.dumps(body).encode("utf-8"), {"Content-Type": "application/json"})
            out = json.loads(c.getresponse().read().decode("utf-8"))
            c.close()
            return out
        battle = {"stage": "event:maou", "device": "iphone8", "runs": 2, "account": A28}
        event = {"device": "iphone8", "plan": {"maou": 2}, "account": A28}
        base = ["--device", "iphone8", "--plan", "maou:2", "--account", A28]
        for path, good in (("/api/battle/start", battle), ("/api/event/start", event)):
            def ok(body, want):
                n = len(started)
                r = post(path, body)
                assert r["ok"] is True and len(started) == n + 1 and started[-1][1] == W.EVENT_SCRIPT and started[-1][2:] == want, (path, body, r, started[n:])

            def refused(body, word=""):
                n = len(started)
                r = post(path, body)
                assert r["ok"] is False and word in r["msg"] and r["msg"] and len(started) == n, (path, body, r, started[n:])
            ok(good, base)
            ok(dict(good, keep_phone_save=True), base + ["--keep-phone-save"])
            ok(good, base)                                              # 上一次帶了，這一次沒帶就沒有
            ok(dict(good, keep_phone_save=False), base)
            ok(dict(good, keep_phone_save=None), base)
            ok(dict(good, keep_phone_save=True, semi=True), base + ["--semi", "--keep-phone-save"])
            for v in ("true", "", 1, 0, 1.0, [], {}):                    # 打錯的值：講清楚，不默默當成沒帶
                refused(dict(good, keep_phone_save=v), "true 或 false")
            refused(dict(good, keep_phone_save=True, account="best"), "階級最高")
            for v in ("", None, 5, [A28]):
                refused(dict(good, keep_phone_save=True, account=v), "帳號")
            refused({k: v for k, v in dict(good, keep_phone_save=True).items() if k != "account"}, "帳號")
            refused(dict(good, keep_phone_save=True, account="1 羈絆主力/沒有 (1)"), "找不到")
            for dev in ("main16pm", "ipad"):
                refused(dict(good, keep_phone_save=True, device=dev), "iPhone XS")
            state["event"] = True                                       # 已經在跑：拒絕，而且不會殘留到下一次
            refused(dict(good, keep_phone_save=True), "在跑")
            refused(good, "在跑")
            state.update(event=False, busy="iPhone 8 正在跑刷羈絆")
            refused(dict(good, keep_phone_save=True), "刷羈絆")
            state["busy"] = ""
            ok(good, base)
        n = len(started)
        coop = {"host": "iphonexs", "accounts": {"iphone8": A28, "iphonexs": A01}, "two": True}
        for path, body in (("/api/battle/start", dict(battle, coop=coop)), ("/api/battle/start", dict(battle, coop=dict(coop, keep_phone_save=True))),
                           ("/api/battle/start", dict(battle, stage="event:lib_sweep")), ("/api/battle/start", dict(battle, stage="373")),
                           ("/api/event/start", dict(event, plan={"lib_sweep": 1})), ("/api/event/start", dict(event, plan={"maou": 1, "lib_sweep": 1})),
                           ("/api/training/start", {"devices": ["iphone8"]}), ("/api/bond/start", {}), ("/api/hero/start", {}),
                           ("/api/gacha/start", {"phones": ["iphone8"]}), ("/api/assist/start", {}), ("/api/start_farm", {"runs": 1})):
            for v in (True, "true"):
                r = post(path, dict(body, keep_phone_save=v))
                assert r["ok"] is False and "沿用手機存檔" in r["msg"] and len(started) == n, (path, body, v, r, started[n:])
        assert post("/api/battle/start", dict(battle, coop=coop))["ok"] and started[-1][1] == W.COOP_SCRIPT and "--keep-phone-save" not in started[-1]
        assert post("/api/training/start", {"devices": ["iphone8"]})["ok"] and started[-1][2:] == ["--devices", "iphone8"], started[-1]
        # 沒有寫進任何檔案（設定、狀態、日誌）
        for root, _, files in os.walk(d):
            for fn in files:
                with open(os.path.join(root, fn), encoding="utf-8") as f:
                    body = f.read()
                assert "keep" not in body, (fn, body)
        assert W.battle_state()["keep_phone_save"] == ["iphone8", "iphonexs"]
    finally:
        srv.shutdown()
        srv.server_close()
        th.join(5)
        for p in patches:
            p.stop()
        shutil.rmtree(d)


def test_launch_env_keeps_ipad():
    """2026-12-22：指揮艙啟動的腳本一律帶 MS_KEEP_IPAD=1；會用到 iPad 的先唯讀查狀態（這裡全是假的），不能操作就不啟動、什麼都不改。
    IPHONE_USE_OWNER 只給會用到 iPad 的任務：代打、舊刷關腳本直接用 iPhoneClient()，帶了會讓主手機用錯擁有者。"""
    import http.client
    import types
    from http.server import ThreadingHTTPServer
    d = tempfile.mkdtemp()
    acc = os.path.join(d, "acc.json")
    with open(acc, "w", encoding="utf-8") as f:
        json.dump({A01: {"name": "A01"}, A28: {"name": "A28"}}, f)
    # 欄位照 2026-12 主對話實際記到的 phone_status 整理（手動精簡）；指令列版的「鎖定」欄位叫 runner_locked
    ready = {"ok": True, "drivable": True, "device_state": "ready", "screen_state": "waiting", "runner_locked": False, "released": False,
             "releasing": False, "reconnecting": False, "warming": False, "setup_blocked_on": "", "setup_phase": "ready", "hint": "",
             "owner": "mcp-14727", "owner_lease_remaining_secs": 14385}
    released = dict(ready, drivable=False, device_state="released", screen_state="offline", released=True, setup_phase="stopped",
                    owner_lease_remaining_secs=0)
    del released["owner"]
    down = dict(ready, drivable=False)
    phones, probes, started, linked, link = {}, [], [], [], {"r": (True, "")}

    def run(args, **k):
        assert args[0] != "pkill", args
        if os.path.basename(args[0]) == "iphone-use":
            assert os.path.isabs(args[0]) and args[1:] == ["status", "--json"] and 0 < k["timeout"] <= 5, (args, k)      # 只准唯讀查狀態
            who = k["env"].get("IPHONE_USE_INSTANCE", "default")
            assert "IPHONE_USE_OWNER" not in k["env"]
            probes.append(who)
            st = phones.get(who)
            if isinstance(st, Exception):
                raise st
            out = st if isinstance(st, str) else json.dumps(st)
            return types.SimpleNamespace(stdout=out, stderr="", returncode=0 if isinstance(st, dict) and st.get("drivable") else 1)
        return types.SimpleNamespace(stdout="" if k.get("text") else b"", stderr="", returncode=1)

    def popen(args, **k):
        started.append((args, k.get("env")))
        return types.SimpleNamespace(poll=lambda: 0, returncode=0)
    fake = types.SimpleNamespace(Popen=popen, run=run, DEVNULL=subprocess.DEVNULL)
    names = [n for n in dir(W) if n.isupper() and isinstance(getattr(W, n), str) and os.path.isabs(getattr(W, n))
             and getattr(W, n).endswith((".log", ".stop", ".pause", ".json"))]
    patches = [patch.object(W, n, os.path.join(d, n + os.path.splitext(getattr(W, n))[1])) for n in names]
    patches += [patch.object(W, "BOND_ACCOUNTS", acc), patch.object(W, "subprocess", fake), patch.object(W, "accounts_busy", lambda: {}),
                patch.object(W, "device_users", lambda: {}), patch.object(W, "FARM_PROC", None),
                patch.object(W, "usb_ids", lambda: list(W.BOND_DEVICE_UDIDS.values())), patch.object(W, "usb_error", lambda: ""), patch.object(W, "gacha_active", lambda *a: True),
                patch.object(W, "battle_accounts", lambda: [{"path": A01, "name": "A01", "rank": 130, "busy": ""}]),
                patch.object(W, "stage_ended", lambda *a, **k: False), patch.object(W, "stage_script", lambda *a: "farm_373.py"),
                patch.object(W, "blocked_reason", lambda *a: ""), patch.object(W, "PHONE_JOBS", {}), patch.object(W, "PHONE_LAST", {}),
                patch.object(W.PL, "connect", lambda name, **k: linked.append(name) or link["r"]),
                patch.dict(os.environ, {"IPHONE_USE_OWNER": "leftover", "MS_KEEP_IPAD": "0", "MS_PHONE_LINK": os.path.join(d, "link.json")})]      # 指揮艙自己環境裡殘留的不可以傳下去
    for p in patches:
        p.start()
    srv = ThreadingHTTPServer(("127.0.0.1", 0), W.ConsoleHandler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        def post(path, body):
            c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=10)
            c.request("POST", path, json.dumps(body).encode("utf-8"), {"Content-Type": "application/json"})
            out = json.loads(c.getresponse().read().decode("utf-8"))
            c.close()
            return out

        def go(path, body, script, owner, probed):
            started.clear(), probes.clear()
            r = post(path, body)
            assert r["ok"] is True and len(started) == 1 and started[0][0][1] == script, (path, body, r, started)
            env = started[0][1]
            assert env["MS_KEEP_IPAD"] == "1" and env.get("IPHONE_USE_OWNER") == owner and env.get("PATH") == os.environ.get("PATH"), (path, body, env.get("IPHONE_USE_OWNER"))
            assert "IPHONE_USE_INSTANCE" not in env and set(probes) == set(probed) - (set() if W.PL.intent("main16pm") else {"default"}), (path, body, probes)      # 同時用主手機的，連好之後會再查一次 iPad；沒按「連接」就不查主手機

        def no(path, body, *words):
            started.clear()
            r = post(path, body)
            assert r["ok"] is False and all(w in r["msg"] for w in words) and not started, (path, body, r, started)
        coop = {"host": "ipad", "accounts": {"iphone8": A28, "iphonexs": A01}}
        two = {"stage": "event:maou", "runs": 1, "coop": dict(coop, host="iphone8", two=True)}
        use_ipad = [("/api/bond/start", {}, W.BOND_SCRIPT),
                    ("/api/battle/start", {"stage": "event:maou", "device": "ipad", "runs": 1}, W.EVENT_SCRIPT),
                    ("/api/battle/start", {"stage": "event:lib_sweep", "device": "ipad", "runs": 1}, W.EVENT_SCRIPT),
                    ("/api/battle/start", {"stage": "event:maou", "runs": 1, "coop": coop}, W.COOP_SCRIPT),
                    ("/api/battle/start", {"stage": "event:maou", "runs": 1, "coop": dict(coop, main=False)}, W.COOP_SCRIPT),
                    ("/api/event/start", {"device": "ipad", "plan": {"maou": 1}}, W.EVENT_SCRIPT),
                    ("/api/training/start", {"devices": ["ipad", "iphone8"]}, W.TRAINING_SCRIPT)]
        no_ipad = [("/api/battle/start", {"stage": "event:maou", "device": "iphone8", "runs": 1, "account": A28}, W.EVENT_SCRIPT),
                   ("/api/battle/start", {"stage": "event:maou", "device": "main16pm", "runs": 1}, W.EVENT_SCRIPT),
                   ("/api/battle/start", two, W.COOP_SCRIPT),
                   ("/api/event/start", {"device": "iphone8", "plan": {"maou": 1}, "account": A28}, W.EVENT_SCRIPT),
                   ("/api/training/start", {"devices": ["iphone8", "main16pm"]}, W.TRAINING_SCRIPT),
                   ("/api/assist/start", {}, W.ASSIST_SCRIPT), ("/api/hero/start", {}, W.HERO_SCRIPT),
                   ("/api/gacha/start", {"phones": ["iphone8"]}, W.GACHA_SCRIPT),
                   ("/api/start_farm", {"runs": 1}, os.path.join(W.BASE_DIR, "farm_373.py"))]
        W._write_json(W.BOND_CONFIG, {"mode": "auto", "small_devices": ["iphone8", "iphonexs"], "paused": True})
        # 主對話握著 iPad：沿用它的擁有者；沒人握著（租約 0 或沒有 owner）：不帶
        for st, owner in ((ready, "mcp-14727"), (dict(ready, owner_lease_remaining_secs=0), None), (dict(ready, owner=None), None),
                          (dict(ready, owner=" "), None), (dict(ready, owner="ms-bond"), "ms-bond"), (dict(ready, owner="somebody", owner_lease_remaining_secs=0), None), (dict(ready, owner_lease_remaining_secs="1"), None),
                          (dict(ready, setup_phase="lock-wait"), "mcp-14727")):      # 可以操作時舊的 setup_phase 不算
            phones.update(ipad=st, default=ready)
            for path, body, script in use_ipad:
                go(path, body, script, owner, ["ipad", "default"] if path == "/api/bond/start" else ["ipad"])
        # iPad 不能操作：不啟動，也不先清停止檔、不解除暫停
        for st, word in ((released, "已釋放"), (dict(down, device_state="releasing", releasing=True), "已釋放"),
                         (dict(down, device_state="locked", runner_locked=True), "解鎖"), (dict(ready, runner_locked=True), "解鎖"),
                         (dict(down, device_state="blocked", setup_phase="lock-wait"), "解鎖"),
                         (dict(down, device_state="blocked", released=True, setup_blocked_on="needs_passcode_on_phone"), "密碼"),
                         (dict(down, device_state="offline"), "離線"), (dict(down, device_state="blocked", setup_blocked_on="not_connected"), "離線"),
                         (dict(down, device_state="reconnecting", reconnecting=True, released=True), "連線中"),
                         (dict(down, device_state="degraded"), "再按"), (dict(down, device_state="blocked", released=True, setup_blocked_on="trust"), "不能操作"),
                         (dict(ready, owner="web-panel"), "別的工作階段"), (dict(ready, owner="mcp-14727x"), "別的工作階段"), (dict(ready, owner="mcp-"), "別的工作階段"),
                         ("", "查不到"), ("[]", "查不到"), ("壞掉", "查不到"), (OSError("沒有這個程式"), "查不到"), (subprocess.TimeoutExpired("x", 3), "查不到")):
            phones["ipad"] = st
            W._write_json(W.BOND_CONFIG, {"mode": "auto", "small_devices": ["iphone8", "iphonexs"], "paused": True})
            for fn in (W.BOND_STOPFILE, W.EVENT_STOPFILE, W.TRAINING_STOPFILE):
                open(fn, "w").close()
            for path, body, _ in use_ipad:
                no(path, body, "iPad", word)
            assert W._read_json(W.BOND_CONFIG)["paused"] is True and all(map(os.path.exists, (W.BOND_STOPFILE, W.EVENT_STOPFILE, W.TRAINING_STOPFILE))), st
        # 不用 iPad 的：連問都不問，iPad 壞掉也照樣開始；擁有者絕不傳下去
        uses_main = lambda path, body: path in ("/api/assist/start", "/api/start_farm") or "main16pm" in (body.get("device"), *body.get("devices", []))
        for path, body, script in no_ipad:
            linked.clear()
            m = uses_main(path, body)
            go(path, body, script, "ms-bond" if m else None, [])       # 用到主手機：先連一次，擁有者和連接時一樣
            assert linked == (["main16pm"] if m else []), (path, linked)
            if m:                                                      # 連不上：回原因、不啟動；下一次再按會重新連
                link["r"] = (False, "手機沒有接上")
                no(path, body, "主手機沒有連上", "手機沒有接上")
                link["r"] = (True, "")
                go(path, body, script, "ms-bond", [])
        W._write_json(W.BOND_CONFIG, {"mode": "semi"})
        go("/api/bond/start", {}, W.BOND_SCRIPT, None, [])            # 半自動：iPad、主手機是使用者自己操作
        # 主手機（2026-12-22 更正：沒有主帳也能刷）：離線、釋放、要密碼、忙碌都不擋刷羈絆；確定不能用時在回應裡先說
        W._write_json(W.BOND_CONFIG, {"mode": "auto", "small_devices": ["iphone8", "iphonexs"]})
        phones["ipad"] = ready
        phones["default"] = released
        note = post("/api/bond/start", {})["note"]
        assert note == "主手機沒有連接，這輪沒有主帳；要主帳先按連接主手機" and not W.PL.intent("main16pm"), note
        phones["default"] = dict(ready, owner="ms-bond")                # 剛好能操作也一樣：使用者按了關閉就不可以自己拿來用
        assert "沒有連接" in post("/api/bond/start", {})["note"] and not W.PL.intent("main16pm")
        W.PL.set_intent("main16pm", True, up=True)                      # 使用者按過連接
        for st, word in ((released, ""), (dict(released, hint="the phone was handed to a person"), ""), (dict(down, device_state="locked", runner_locked=True), ""),
                         (dict(down, device_state="blocked", setup_blocked_on="trust"), ""), ("", ""), (OSError("x"), ""), (ready, ""),
                         (dict(down, device_state="offline"), "離線"), (dict(released, setup_blocked_on="not_connected"), "離線")):
            phones["default"] = st
            go("/api/bond/start", {}, W.BOND_SCRIPT, "mcp-14727", ["ipad", "default"])
            note = post("/api/bond/start", {}).get("note", "")
            assert (word in note and "沒有主帳" in note) if word else note == "", (st, note)
        with patch.object(W, "device_users", lambda: {"main16pm": "代打"}):
            go("/api/bond/start", {}, W.BOND_SCRIPT, "mcp-14727", ["ipad"])
            assert "代打" in post("/api/bond/start", {})["note"]
        with patch.object(W, "device_users", lambda: {"ipad": "訓練冒險"}):
            no("/api/bond/start", {}, "iPad", "訓練冒險")
        # 小帳手機：有一台能用就開始，全部不能用才擋；已退役的 iPhone 7 不算數；USB 偵測本身壞掉就不擋
        eight, xs = W.BOND_DEVICE_UDIDS["iphone8"], W.BOND_DEVICE_UDIDS["iphonexs"]
        for conf, users, ids, err, ok in ((["iphone8", "iphonexs"], {"iphone8": "活動冒險"}, [eight, xs], "", True), (["iphone8", "iphonexs"], {}, [xs], "", True),
                                          (["iphone8", "iphonexs"], {}, [], "找不到 idevice_id", True), (["iphone8", "iphone7"], {}, [eight], "", True),
                                          (["iphone8", "iphonexs"], {"iphone8": "活動冒險"}, [eight], "", False), (["iphone8", "iphonexs"], {}, [], "", False),
                                          (["iphone8", "iphone7"], {"iphone8": "活動冒險"}, [eight, xs], "", False), (["iphone7"], {}, [eight, xs], "", False)):
            W._write_json(W.BOND_CONFIG, {"mode": "auto", "small_devices": conf})
            with patch.object(W, "device_users", lambda: users), patch.object(W, "usb_ids", lambda: ids), patch.object(W, "usb_error", lambda: err):
                if ok:
                    go("/api/bond/start", {}, W.BOND_SCRIPT, "mcp-14727", ["ipad", "default"])
                else:
                    no("/api/bond/start", {}, "小帳手機都不能用", *users.values())
        W._write_json(W.BOND_CONFIG, {"mode": "auto", "small_devices": ["iphone8"]})
        # 查狀態要一點時間：連按兩下也只能啟動一次
        phones["default"] = ready
        started.clear()
        with patch.object(W, "bond_running", lambda: bool(started)):
            slow = fake.run
            fake.run = lambda args, **k: (__import__("time").sleep(0.15 if os.path.basename(args[0]) == "iphone-use" else 0), slow(args, **k))[1]
            ths = [threading.Thread(target=post, args=("/api/bond/start", {})) for _ in range(3)]
            [t.start() for t in ths], [t.join() for t in ths]
            fake.run = slow
        assert len(started) == 1, len(started)
        # 查狀態那幾秒內按了停止（或排隊時按的）：不啟動、停止檔留著、不解除暫停；停止之後再按開始就照常
        stops = {"/api/bond/start": ("/api/bond/stop", W.BOND_STOPFILE), "/api/event/start": ("/api/event/stop", W.EVENT_STOPFILE),
                 "/api/battle/start": ("/api/battle/stop", ""), "/api/training/start": ("/api/training/stop", W.TRAINING_STOPFILE)}
        for path, body, script in use_ipad:
            stop, fn = stops[path]
            W._write_json(W.BOND_CONFIG, {"mode": "auto", "small_devices": ["iphone8"], "paused": True})
            if fn and os.path.exists(fn):
                os.remove(fn)
            real, asked = fake.run, []

            def run_stop(args, **k):
                if os.path.basename(args[0]) == "iphone-use" and not asked:
                    asked.append(post(stop, {})["ok"])
                return real(args, **k)
            fake.run = run_stop
            try:
                no(path, body, "停止")
            finally:
                fake.run = real
            assert asked == [True] and (not fn or os.path.exists(fn)) and W._read_json(W.BOND_CONFIG)["paused"] is True, path
            go(path, body, script, "mcp-14727", ["ipad", "default"] if path == "/api/bond/start" else ["ipad"])
            assert not fn or not os.path.exists(fn), path
        env_of = W.launch_env
        with patch.object(W, "launch_env", lambda devs: (post("/api/stop_farm", {}), env_of(devs))[1]):
            started.clear()
            r = post("/api/start_farm", {"runs": 1})
            assert r == {"ok": False, "msg": W.STOPPED_MSG} and not started, r
    finally:
        srv.shutdown()
        srv.server_close()
        for p in reversed(patches):
            p.stop()
        shutil.rmtree(d, ignore_errors=True)


def test_bond_state_without_main():
    """刷羈絆這輪沒有主帳：照 farm_bond 寫在 bond_status.json 頂層的 with_main；只有正在跑、狀態檔是這一輪的才算。"""
    import time
    with tempfile.TemporaryDirectory() as d:
        st, conf = os.path.join(d, "s.json"), os.path.join(d, "c.json")
        W._write_json(conf, {"mode": "auto", "small_devices": ["iphone8", "iphonexs"]})
        with patch.object(W, "BOND_STATUS", st), patch.object(W, "BOND_CONFIG", conf):
            def look(status, running=True, age=0):
                W._write_json(st, status)
                os.utime(st, (time.time() - age,) * 2)
                with patch.object(W, "bond_running", lambda: running):
                    s = W.bond_state()
                return s["no_main"], next(x["control"] for x in s["devices"] if x["name"] == "main16pm")
            assert look({"with_main": False, "devices": {}}) == (True, "這次沒用")
            for s in ({"with_main": True}, {}, {"with_main": None}, {"with_main": "false"}):
                assert look(s) == (False, "Mac"), s
            assert look({"with_main": False}, running=False) == (False, "Mac")
            assert look({"with_main": False}, age=3600) == (False, "Mac")       # 上一輪留下的狀態檔
            # 沒有主帳刷完的帳號：只有正在跑「沒有主帳」的那一輪算刷過；待機、有主帳的一輪仍是待刷（晚上主帳還要刷）
            now = W.time.strftime("%Y-%m-%d", W.time.gmtime(time.time() + 8 * 3600))
            led, acc = os.path.join(d, "l.json"), os.path.join(d, "a.json")
            W._write_json(acc, {A01: {"name": "A01", "id": "010111111", "path": A01}, A28: {"name": "A28", "id": "010160767", "path": A28}})
            W._write_json(led, {now: {"010111111": {"status": "done", "time": "00:00:01", "with_main": False},
                                      "010160767": {"status": "done", "time": "00:00:01", "with_main": True}}})
            with patch.object(W, "BOND_LEDGER", led), patch.object(W, "BOND_ACCOUNTS", acc):
                def rows(status, running=True, age=0):
                    W._write_json(st, status)
                    os.utime(st, (time.time() - age,) * 2)
                    with patch.object(W, "bond_running", lambda: running):
                        s = W.bond_state()
                    return {a["path"]: a["status"] for a in s["accounts"]}, s["done"]
                assert rows({"with_main": False}) == ({A01: "done", A28: "done"}, 2)
                for args in (({"with_main": False}, False), ({"with_main": True},), ({},), ({"with_main": False}, True, 3600)):
                    assert rows(*args) == ({A01: "todo", A28: "done"}, 1), args
            # 小帳手機卡片：待機照 bond_config 的 small_devices（沒寫＝兩台都用）；半自動固定只有 iPhone 8
            def cards(conf_, running=False, devs=None):
                W._write_json(conf, conf_)
                W._write_json(st, {"with_main": True, "devices": devs or {}})
                with patch.object(W, "bond_running", lambda: running):
                    return tuple(next(x["control"] for x in W.bond_state()["devices"] if x["name"] == n) for n in ("iphone8", "iphonexs"))
            assert cards({"mode": "auto", "small_devices": ["iphone8", "iphone7"]}) == ("Mac", "這次沒用")
            assert cards({"mode": "auto", "small_devices": ["iphone8", "iphonexs"]}) == cards({"mode": "auto"}) == ("Mac", "Mac")
            assert cards({"mode": "auto", "small_devices": ["iphonexs"]}) == ("這次沒用", "Mac")
            assert cards({"mode": "semi", "small_devices": ["iphonexs"]}) == ("Mac", "這次沒用")
            two = {"mode": "auto", "small_devices": ["iphone8", "iphonexs"]}
            assert cards(two, True) == ("Mac", "這次沒用") and cards(two, True, {"iphonexs": {"t": 1}}) == ("Mac", "Mac")
    html = open(os.path.join(ROOT, "console.html"), encoding="utf-8").read()
    assert "s.no_main" in html and "這輪沒有主帳" in html and "r.note" in html


PY = "/Library/Frameworks/Python.framework/Versions/3.14/Resources/Python.app/Contents/MacOS/Python"      # 2026-12-22 這台 Mac 的 ps 實際寫法


def test_script_patterns():
    """在跑沒、停止都看整行命令列：真的啟動方式要認得，只是提到檔名的（代理的 zsh -c、grep、編輯器、python3 -、測試）都不算。"""
    import re
    B = W.BASE_DIR
    assert " " in B, "專案路徑有空格，才測得到"
    pats = {"bond": W.BOND_PATTERN, "event": W.EVENT_PATTERN, "training": W.TRAINING_PATTERN, "gacha": W.GACHA_PATTERN, "hero": W.HERO_PATTERN,
            "assist": W.ASSIST_PATTERN, "farm": W.FARM_PATTERN, "top10": W.TOP10_PATTERN}
    hit = lambda line: [k for k, pat in pats.items() if re.fullmatch(pat, line, re.S)]
    acc = "--account 1 M-gM->M-^HM-gM-5M-^FM-dM-8M-;M-eM^JM^[/A28 (010160767)"         # ps 把中文寫成 M- 碼；設定成 UTF-8 時是原字
    real = {"bond": ["farm_bond.py", "farm_bond.py --once", "farm_bond.py --no-cool", "farm_bond.py --once --no-cool"],
            "event": ["farm_event.py --device ipad --plan maou:2", f"farm_event.py --device iphone8 --plan maou:2 {acc} --semi --keep-phone-save",
                      f"farm_event.py --device iphone8 --plan maou:2 --account {A28}", f"farm_event.py --fruit-mode pick --plan temple_gensei:2 --account {A28}",
                      f"farm_coop.py --plan maou:1 --host ipad --accounts iphone8={A28},iphonexs={A01} --no-main"],
            "training": ["farm_training.py", "farm_training.py --devices ipad,iphone8 --once --ss-mode stage2", "farm_training.py --max 3"],
            "gacha": ["gacha_signin.py --phones iphone8 --no-draw", "gacha_signin.py"], "hero": ["hero_check.py --recheck", "hero_check.py --only A 01"],
            "assist": ["assist.py", "assist.py --in-battle"], "farm": ["farm_373.py 3", "farm_library.py", "farm_zen.py 10"],
            "top10": [f"fruit_top10.py --device iphone8 --account {A28}"]}
    for kind, lines in real.items():
        for ln in lines:
            for head in (f"{PY} {B}/", f"{PY} -u {B}/", f"{PY} ", f"{PY} -u ", "/usr/local/bin/python3 " + B + "/", "python3 ./", "python3.14 games/monster-strike/"):
                assert hit(head + ln) == [kind], (kind, head + ln, hit(head + ln))
            for bad in (f"/bin/zsh -c cd '{B}'; python3 {ln}", f"/bin/zsh -c source /x/snap.sh && eval 'python3 {B}/{ln}' < /dev/null && pwd", f"bash -c {PY} {B}/{ln}",
                        f"grep -n x {B}/{ln}", f"vim {B}/{ln}", f"/Applications/Visual Studio Code.app/Contents/MacOS/Code {B}/{ln}", f"tail -f {B}/{ln}",
                        f"pgrep -f [Pp]ython[0-9.]* .*{ln}", f"{PY} - {ln}", f"{PY} - {B}/{ln}", f"{PY} -c import x; run('{B}/{ln}')", f"{PY} -m pdb {B}/{ln}",
                        f"{PY} {B}/tools/test_{ln}", f"{PY} tools/test_{ln}", f"{PY} {B}/tools/check_nav.py --fast {ln}", f"{PY} {B}/tools/check_nav.py --fast {B}/{ln}",
                        f"{PY} {B}/web_console.py", f"{PY} -u {B}/{ln.split()[0]}.bak", f"caffeinate -i {PY} {B}/{ln}"):
                assert hit(bad) == [], (kind, bad, hit(bad))
    assert hit(f"{PY} {B}/farm_bond.py 3") == [] and hit(f"{PY} {B}/farm_373.py 3 && echo") == []


def test_stop_only_signals_real_scripts():
    """pgrep 撈到的裡面，只對命令列真的是腳本的送訊號；在跑沒、裝置佔用也只算真的。"""
    import types
    B = W.BASE_DIR
    ps = {101: f"/bin/zsh -c cd '{B}'; python3 farm_bond.py --once; python3 assist.py; python3 farm_373.py 3", 102: f"{PY} - farm_bond.py", 103: "grep farm_bond.py",
          201: f"{PY} {B}/farm_bond.py", 202: f"{PY} {B}/assist.py --in-battle", 203: f"{PY} {B}/farm_373.py 3",
          204: f"{PY} {B}/farm_training.py --devices ipad,iphone8", 205: f"{PY} {B}/farm_training.py"}
    sent, alive = [], dict(ps)

    def run(args, **k):
        if args[0] == "pgrep":
            return types.SimpleNamespace(stdout="".join(f"{p}\n" for p in alive), stderr="", returncode=0)
        if args[0] == "ps" and "pid=,lstart=" in args:
            return types.SimpleNamespace(stdout="".join(f"{p:>5} Tue Dec 22 12:00:00 2026\n" for p in map(int, args[-1].split(",")) if p in alive), stderr="", returncode=0)
        if args[0] == "ps":
            assert "-ww" in args, args
            return types.SimpleNamespace(stdout="".join(f"{p:>5} {alive[p]}\n" for p in map(int, args[-1].split(",")) if p in alive), stderr="", returncode=0)
        sent.append(args)
        if args[0] == "kill":
            alive.pop(int(args[2]), None)
        return types.SimpleNamespace(stdout="", stderr="", returncode=0)
    with patch.object(W, "subprocess", types.SimpleNamespace(run=run)), patch.object(W, "FARM_PROC", None):
        assert W._running_args(W.TRAINING_PATTERN)[0][-2:] == ["--devices", "ipad,iphone8"] and W.training_running() and not W.hero_running()
        for running, pat, pid in ((W.bond_running, W.BOND_PATTERN, "201"), (W.assist_running, W.ASSIST_PATTERN, "202"), (W.farm_running, W.FARM_PATTERN, "203")):
            sent.clear()
            assert running()
            W.signal_scripts(pat, "KILL", W.script_ids(pat), children=pid == "201")
            assert sent == ([["pkill", "-TERM", "-P", "201"]] if pid == "201" else []) + [["kill", "-KILL", pid]] and not running(), sent
        assert set(ps) - set(alive) == {201, 202, 203}         # 只剩代理的 shell 還在：都不算在跑
    src = open(os.path.join(ROOT, "web_console.py"), encoding="utf-8").read()
    assert '"pkill", "-TERM", "-f"' not in src and '"-KILL", "-f"' not in src and src.count('"pgrep"') == 1


def test_stop_spares_new_run():
    """按停止只處理當下在跑的那一場：等它收尾的幾秒內又按開始，新的一場（換了 pid，或同 pid 但啟動時間不同）不會收到任何訊號。"""
    import http.client
    import types
    from http.server import ThreadingHTTPServer
    B = W.BASE_DIR
    old_t, new_t = "Tue Dec 22 12:00:00 2026", "Tue Dec 22 12:00:07 2026"
    cases = [("/api/bond/stop", "farm_bond.py"), ("/api/stop_farm", "farm_373.py 3"), ("/api/battle/stop", "farm_373.py 3"), ("/api/assist/stop", "assist.py")]
    d = tempfile.mkdtemp()
    for path, script in cases:
        late = path in ("/api/bond/stop", "/api/assist/stop")      # 刷羈絆、代打另外在背景等 60 秒才強制結束
        file_first = path == "/api/bond/stop"              # 刷羈絆先寫停止檔等 3 秒，還在才送 TERM；代打一開始就送
        # 舊的一場：early＝等的時候自己結束；mid＝收到 TERM 後 25 秒結束；never＝一直不結束（才要強制）
        for when in ("early", "never") + (("mid",) if late else ()):
            for new_pid in (301, 302):                     # 301＝系統把同一個 pid 給了新的一場
                alive, sent, clock = {301: old_t}, [], [1000.0]
                W.ENDING.clear()

                def renew():
                    alive.pop(301, None)
                    alive[new_pid] = new_t

                def sleep(s):
                    clock[0] += s
                    if when == "early" and clock[0] >= 1001 and alive.get(301) == old_t or when == "mid" and clock[0] >= 1028 and alive.get(301) == old_t:
                        renew()
                    elif when == "never" and new_pid == 302 and clock[0] >= 1028:
                        alive[302] = new_t                 # 舊的還在、新的也開始了

                def run(args, **k):
                    out = ""
                    if args[0] == "pgrep":
                        out = "".join(f"{p}\n" for p in alive)
                    elif args[0] == "ps":
                        t = "pid=,lstart=" in args
                        out = "".join(f"{p} {alive[p] if t else PY + ' ' + B + '/' + script}\n" for p in map(int, args[-1].split(",")) if p in alive)
                    else:
                        sent.append((args, dict(alive)))
                        if args[:2] == ["kill", "-KILL"]:
                            alive.pop(int(args[2]), None)
                    return types.SimpleNamespace(stdout=out, stderr="", returncode=0)
                ps = [patch.object(W, "subprocess", types.SimpleNamespace(run=run)), patch.object(W, "time", types.SimpleNamespace(time=lambda: clock[0], sleep=sleep)),
                      patch.object(W, "FARM_PROC", None), patch.object(W, "event_running", lambda: False), patch.object(W, "BOND_STOPFILE", os.path.join(d, "b.stop"))]
                [q.start() for q in ps]
                srv = ThreadingHTTPServer(("127.0.0.1", 0), W.ConsoleHandler)
                threading.Thread(target=srv.serve_forever, daemon=True).start()
                try:
                    c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=10)
                    c.request("POST", path, "{}")
                    r = json.loads(c.getresponse().read())
                    c.close()
                    for t in threading.enumerate():
                        if t.name in ("bond-kill", "assist-kill"):
                            t.join(5)
                            assert not t.is_alive()
                finally:
                    srv.shutdown()
                    srv.server_close()
                    [q.stop() for q in reversed(ps)]
                cmds, tag = [a for a, _ in sent], (path, when, new_pid, [a for a, _ in sent])
                assert r["ok"] and r["forced"] is (when != "early"), (tag, r)
                assert all(a[-1] == "301" and at[301] == old_t for a, at in sent), tag       # 只對舊的那一場送，送的時候 301 還是它
                term, kill = ["kill", "-TERM", "301"], ["kill", "-KILL", "301"]
                want = {"early": [] if file_first else [term], "mid": [term], "never": [term, ["pkill", "-TERM", "-P", "301"], kill] if late else [term, kill]}[when]
                assert cmds == want, (tag, want)
                assert when == "never" and new_pid == 301 or alive.get(new_pid) == new_t or not late and when == "never", tag
    shutil.rmtree(d)


def test_assist_stop_twice_and_start_while_ending():
    """代打按了停止、還在釋放手機：再按一次停止不重送 TERM（會中斷釋放）；按開始要說還在收尾，不能回「開始了」。"""
    import http.client
    from http.server import ThreadingHTTPServer
    alive, sent = [(301, "t1")], []
    ps = [patch.object(W, "script_ids", lambda p: list(alive)), patch.object(W, "script_procs", lambda p: [(a, "") for a, _ in alive]),
          patch.object(W, "signal_scripts", lambda p, sig, t, children=False: sent.append((sig, list(t)))), patch.object(W, "wait_gone", lambda p, t, s: False if s < 10 else True),
          patch.object(W, "busy_msg", lambda *a, **k: "主手機忙碌"), patch.object(W, "connect_main_for", lambda *a, **k: "")]
    [q.start() for q in ps]
    W.ENDING.clear()
    srv = ThreadingHTTPServer(("127.0.0.1", 0), W.ConsoleHandler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def post(path):
        c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=10)
        c.request("POST", path, "{}")
        r = json.loads(c.getresponse().read())
        c.close()
        return r
    try:
        assert post("/api/assist/stop") == {"ok": True, "forced": True}
        assert post("/api/assist/stop") == {"ok": True, "forced": True}
        assert [(s, t) for s, t in sent if t] == [("TERM", [(301, "t1")])], sent
        r = post("/api/assist/start")
        assert not r["ok"] and "收尾" in r["msg"], r
        alive[:] = [(302, "t2")]                           # 新的一場：照舊
        assert post("/api/assist/start") == {"ok": True}
        assert post("/api/assist/stop")["ok"] and sent[-1] == ("TERM", [(302, "t2")]), sent
    finally:
        srv.shutdown()
        srv.server_close()
        [q.stop() for q in reversed(ps)]
        W.ENDING.clear()


def test_every_popen_has_env():
    """啟動腳本只有一個地方（launch_script），一定帶 env（少了 MS_KEEP_IPAD，腳本結束會釋放 iPad）。"""
    tree = ast.parse(open(os.path.join(ROOT, "web_console.py"), encoding="utf-8").read())
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "Popen"]
    assert len(calls) == 1 and any(k.arg == "env" for k in calls[0].keywords), [n.lineno for n in calls]


def _msctl_stops():
    """真的跑 ../../msctl/msctl.py 的 Phone.switch（碰手機的方法全換成假的）→ [(名稱, 要換的帳號, 例外, 這台的狀態)]，每一種 PhoneSaveChanged 各一個。
    不讀正式的 sync_pending.json（指到暫存檔），也不能開任何外部程式（ssh、idevice_id）。"""
    import contextlib
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(ROOT)), "msctl"))
    import msctl as M

    class NoRun:
        def __getattr__(self, n): raise AssertionError(f"測試不可以開外部程式（subprocess.{n}）")

    import devlock as DL

    @contextlib.contextmanager
    def iso():                 # 帳號鎖也換成假的：先存回留著的遊戲時會拿鎖，不可以寫進正式的 locks
        with tempfile.TemporaryDirectory() as d, patch.object(M, "SYNC_PENDING", os.path.join(d, "sync_pending.json")), \
                patch.object(M, "subprocess", NoRun()), patch.object(M, "log", lambda *a: None), \
                patch.object(DL, "_path", lambda kind, key: f"/nonexistent/{kind}_{key}.lock"), patch.object(DL, "held_by_me", lambda: []), \
                patch.object(DL, "lock_account", lambda *a, **k: True), patch.object(DL, "unlock_account", lambda *a: None):
            yield

    class P(M.Phone):
        def __init__(self, host="iphone8", **k):
            super().__init__(host)
            self.data10 = "/nonexistent/data10.bin"      # 關掉動態找容器（2026-12-22 起 iPhone 8 也是）
            self.k = dict(cur="", left={}, owner=None, old=set(), every=set(), synced=False, stale=False, both=False, err=None, late=None, werr=None, relerr=None, stuck=False,
                          kept="", saveerr=None, nocont=None, curerr=None)          # kept＝遊戲留著不關、同程序同帳號（先存回再換）；saveerr＝那次存回失敗；
            # nocont＝找不到遊戲容器（recheck_data10）；curerr＝換之前讀遊戲存檔（current_account）斷線
            self.k.update(k)
            self.n = 0
            self.kept_file = "/nonexistent/kept_iphone8.json"

        def _kept_account(self): return self.k["kept"]
        def _kept_saveback_why(self, t): return (self.k["kept"], "") if self.k["kept"] else ("", self.NO_KEPT)

        def saveback(self, acc):
            if self.k["saveerr"]:
                raise RuntimeError(self.k["saveerr"])

        def has_data10(self):
            self.n += 1
            if self.k["err"] or (self.k["late"] and self.n > 1):
                raise RuntimeError(self.k["err"] or self.k["late"])
            return True

        def drop_kept(self):
            if self.k["relerr"]:
                raise RuntimeError(self.k["relerr"])

        def _write_left(self, *a):
            if self.k["werr"]:
                raise RuntimeError(self.k["werr"])

        def sha(self, p): return "H"
        def account_hashes(self): return {"H": self.k["owner"]} if self.k["owner"] else {}
        def current_account(self):
            if self.k["curerr"]:
                raise RuntimeError(self.k["curerr"])
            return self.k["cur"], ""

        def recheck_data10(self):
            if self.k["nocont"]:
                raise M.NoGameContainer(self.k["nocont"])
        def _state_account(self): return self.k["cur"]
        def _left(self): return self.k["left"]
        def _replaced_saves(self, a): return self.k["old"], self.k["every"], self.k["synced"]
        def stale_here(self, a): return self.k["stale"]
        def unsynced(self, a): return self.k["both"]
        def _drop_kept_elsewhere(self, a): pass
        def _game_open(self): return False
        def _game_gone(self): return not self.k["stuck"]
        def log(self, m): pass
        def backup_unsure(self, *a, **k): pass
        def kill_game(self): pass
        def launch_game(self): pass
        def _guard_unsaved(self): raise AssertionError("測試不該走到覆蓋")
        def sh(self, *a, **k): raise AssertionError("測試不可以碰手機")
    ssh = "iphone8 指令失敗：test -f /x\nssh: connect to host 1.2.3.4 port 22: Operation timed out"
    long = "2 羈絆養成/" + "很長的帳號名稱" * 5 + " (010999999)"
    cases = [  # 名稱, 狀態, 這次要換的, if_changed, 應該的 kind, 應該指到的帳號
        ("記錄＝自己，有變動", dict(cur=A28), A28, "stop", "keep", A28), ("離開紀錄＝自己", dict(left={"account": A28, "sha": "Q"}), A28, "stop", "keep", A28),
        ("記錄＝別人，有變動", dict(cur=A01), A28, "stop", "keep", A01), ("離開紀錄＝別人", dict(left={"account": A01, "sha": "Q"}), A28, "stop", "keep", A01),
        ("帳號名稱很長、短原因被截斷", dict(cur=long), long, "stop", "keep", long), ("名稱很長、記錄＝別人", dict(cur=long), A28, "stop", "keep", long),
        ("沒有記錄", {}, A28, "stop", "keep", ""), ("離開紀錄雜湊空白", dict(left={"account": A01, "sha": ""}), A28, "stop", "keep", ""),
        ("兩台都新", dict(cur=A28, synced=True), A28, "stop", "unsure", A28), ("兩台都新（沿用）", dict(cur=A28, synced=True), A28, "keep", "unsure", A28),
        ("沿用：手機上是別人存好的", dict(owner=A01), A28, "keep", "saved", A01), ("沿用：記錄＝自己，存檔是別人的", dict(cur=A28, owner=A01), A28, "keep", "saved", A01),
        ("沿用：別人存好的、名稱很長", dict(owner=long), long.replace("0999", "0888"), "keep", "saved", long),
        ("沿用：記錄＝別人", dict(cur=A01), A28, "keep", "other", A01), ("沿用：離開紀錄＝別人", dict(left={"account": A01, "sha": "Q"}), A28, "keep", "other", A01),
        ("沿用：舊版", dict(cur=A28, old={"H"}), A28, "keep", "old", A28),
        ("這台的是舊存檔", dict(owner=A01, stale=True), A28, "stop", "stale", A28), ("這台的是舊存檔（沿用）", dict(cur=A28, stale=True), A28, "keep", "stale", A28),
        ("這台的是舊存檔、名稱很長", dict(owner=A01, stale=True), long, "stop", "stale", long),
        ("兩台都有還沒同步的進度", dict(owner=A01, stale=True, both=True), A28, "stop", "unsure", A28),
        ("兩台都有還沒同步的進度（沿用）、名稱很長", dict(cur=long, stale=True, both=True), long, "keep", "unsure", long),
        ("遊戲關不掉", dict(owner=A01, stuck=True), A28, "stop", "unchecked", A28),
        ("查不出（斷線）", dict(err=ssh), A28, "stop", "unchecked", A28), ("沿用：查不出", dict(err=ssh), A28, "keep", "unchecked", A28),
        ("關遊戲後查不出", dict(late=ssh, owner=A01), A28, "stop", "unchecked", A28),
        ("沿用：標記寫不進去", dict(cur=A28, werr=ssh), A28, "keep", "unchecked", A28), ("沿用：備份或重開失敗", dict(cur=A28, relerr=ssh), A28, "keep", "unchecked", A28),
        ("遊戲沒關過，先存回時失敗", dict(cur=A01, kept=A01, saveerr=ssh), A28, "stop", "unchecked", A01),
        ("遊戲沒關過，先存回時失敗（短錯誤）", dict(cur=A01, kept=A01, saveerr="disk full"), A28, "stop", "unchecked", A01),
        ("遊戲沒關過，先存回之後查不出", dict(cur=A01, kept=A01, late=ssh), A28, "stop", "unchecked", A28),
        ("XS 找不到遊戲容器", dict(nocont="iphonexs 找不到遊戲容器（沒有、或不只一個有存檔的），不知道遊戲存檔在哪，不換帳號也不存回"), A28, "overwrite", "unchecked", A28),
        ("換之前讀不到遊戲存檔", dict(owner=A28, curerr=ssh), A28, "stop", "unchecked", A28)]
    out = []

    def again(k, a, m):
        with iso():
            return P(**k).switch(a, if_changed=m)
    with iso():
        for name, k, acc, mode, kind, who in cases:
            try:
                P(**k).switch(acc, if_changed=mode)
            except M.PhoneSaveChanged as e:
                out.append((name, acc, e, kind, who, lambda a, m, k=k: again(k, a, m)))
            else:
                raise AssertionError(f"{name}：msctl 沒有停下來")
    return M, out


def test_phone_save_kinds_from_real_msctl():
    """msctl 真正產生的每一種停止原因 → runner 真正寫的最後一行 → 指揮艙的 kind、帳號、stop_code；建議要照做得通。"""
    import inspect
    import re as _re
    from ms.core import runner as RN
    M, cases = _msctl_stops()
    src = inspect.getsource(M.Phone)
    sites = [i for i, l in enumerate(src.splitlines()) if _re.search(r"raise (refuse|PhoneSaveChanged)\(", l)]
    hit, codes = set(), {"keep": "phone_save_changed", "unsure": "phone_save_changed", "unchecked": "phone_save_unchecked", "stale": "phone_save_stale"}
    for name, acc, e, kind, who, again in cases:
        tb = e.__traceback__
        last = None
        while tb:
            if tb.tb_frame.f_code.co_filename == M.__file__ and tb.tb_frame.f_code.co_name not in ("refuse",):
                last = tb.tb_lineno
            tb = tb.tb_next
        hit.add(last)
        start = f"===== 活動冒險開始：iphone8，魔王 ×1，帳號 {acc} ====="
        log = []
        with patch.object(RN, "END_NOTES", []):
            RN.note_untouched("iphone8", e, log.append)
            end = RN.end_line("活動冒險結束")
        for body in (log, []) if "…" not in e.short else (log,):           # 停止那一行不在也要看得懂（被截斷的短原因除外）
            r = _summary(start, *body, end=end)
            s = r["stops"][0]
            assert (s["kind"], s["account"], s["can_keep"]) == (kind, who, kind == "keep"), (name, e.short, s)
            if e.both:                       # 要明寫在 STOP_KINDS，不是靠「認不得」的退路；原因要寫到人工確認
                assert "需要人工確認" in s["why"] and any(p.search(s["why"]) for p, _ in W.STOP_KINDS), (name, s)
            assert r["stop_code"] == codes.get(kind, "phone_save_not_kept"), (name, r)
            assert (r["ok"], r["fail"], r["lost"]) == (0, 0, 0) and "跑完了" not in r["reason"], (name, r)
            assert ("有變動，已停止" in r["reason"]) == (kind in ("keep", "unsure")), (name, r["reason"])
        # 照建議做：叫人選那個帳號、勾沿用 → 真的可以沿用
        if kind == "keep" and who:
            assert again(who, "keep") is True, name
        elif kind == "saved":              # 叫人不用勾直接開始 → 不會再被擋（走到「要覆蓋」那一步）
            try:
                again(acc, "stop")
            except AssertionError as x:
                assert "不該走到覆蓋" in str(x), (name, x)
            else:
                raise AssertionError(name)
    # msctl 每一個會停下來的地方都要有案例（多了新的原因，這裡會提醒補）
    assert len(sites) >= 12 and len(hit) == len(sites), (f"msctl 有 {len(sites)} 個停止點，只測到 {len(hit)} 個", sorted(hit))
    # 認不得的原因：不建議去勾
    for why in (f"{A28} 以後才會有的新原因", "完全沒看過的說法", f"{A28} 在某個時候有變動"):
        r = _summary("===== 活動冒險開始：iphone8，x ×1 =====", end=f"===== 活動冒險結束（停止：iphone8 手機上的存檔沒有覆蓋、沒有開打：{why}）=====")
        assert r["stops"][0]["kind"] == "unsure" and not r["stops"][0]["can_keep"] and r["stop_code"] == "phone_save_changed", r
    # 12/13 的舊格式（原因在「停止」那一行，寫「上的」）
    for why, kind, who in (("手機上的存檔有變動，可是另一台之後也打過這個帳號，兩份都是新的，分不出要留哪一份，請人工確認", "unsure", A28),
                           (f"手機上是 {A01}，存檔在腳本上次離開後有變動（可能是你手動改了隊伍），還沒有存回", "keep", A01)):
        r = _summary(f"===== 活動冒險開始：iphone8，x ×1，帳號 {A28} =====", f"[iphone8] 停止：iphone8 上的 {A28}：{why}。這次沒有覆蓋手機上的存檔，也沒有開打",
                     end="===== 活動冒險結束（停止：iphone8 手機上的存檔沒有覆蓋、沒有開打；原因看上面的「停止」那一行） =====")
        assert (r["stops"][0]["kind"], r["stops"][0]["account"]) == (kind, who), r
    # 兩台一台有變動、一台斷線：標題用「有變動」
    key = "手機上的存檔沒有覆蓋、沒有開打"
    r = _summary("===== 刷羈絆開始：全自動 =====", end=f"===== 刷羈絆結束（停止：iphone8 {key}：{A28} 查不出手機上的存檔有沒有變動：timeout；iphonexs {key}：{A01} 在上次存回後有變動）=====")
    assert r["stop_code"] == "phone_save_changed" and [s["kind"] for s in r["stops"]] == ["unchecked", "keep"], r


def test_run_summary_skipped():
    """輪流換帳號時跳過舊存檔（runner.note_skip）：用真正的 end_line 寫最後一行，摘要要寫跳過幾個，不當成停止或失敗。"""
    from ms.core import runner as RN
    e = Exception(f"iphone8 要換 {A28}：這個帳號在另一台打過，新存檔還沒同步過來，這台的是舊的。這次沒有覆蓋手機上的存檔，也沒有開打")
    say = "跳過 {} 個（另一台打過、還沒同步）"

    e2 = Exception(f"iphone8 要換 {A28}：兩台都有還沒同步的進度，分不出哪一份是新的。這次沒有覆蓋手機上的存檔，也沒有開打")
    e2.both = True

    def run(title, paths, *body, stop=None, both=()):
        log = []
        with patch.object(RN, "END_NOTES", []), patch.object(RN, "SKIPPED", type(RN.SKIPPED)()), patch.object(RN, "SKIPPED_BOTH", type(RN.SKIPPED_BOTH)()):
            for x in paths:
                RN.note_skip("iphone8", x, e2 if x in both else e, log.append)
            if stop:
                RN.note_end(*stop)
            return _summary(f"===== {title.split('結束')[0]}開始：iphone8 =====", *log, *body, end=RN.end_line(title))
    for title in ("刷羈絆結束", "訓練冒險結束", "英雄神殿檢查結束"):
        r = run(title, [A28, A01])
        assert (r["reason"], r["skipped"], r["stop_code"], r["fail"], r["lost"]) == ("跑完了；" + say.format(2), 2, "", 0, 0), r
        r = run(title, [])
        assert (r["reason"], r["skipped"]) == ("跑完了", 0), r
    r = run("刷羈絆結束", [A28], f"[iphonexs] 完成 {A01}：{{}}", "[iphone8] 1 羈絆主力 沒有剩下要刷的帳號了")     # 說明裡的「再開始」不能被當成開始行
    assert r["ok"] == 1, r
    assert r["reason"] == "1 羈絆主力 沒有剩下要刷的帳號了；" + say.format(1), r
    r = run("改暱稱結束：遊戲內已改 3 / 10", [A28])
    assert r["reason"] == "遊戲內已改 3 / 10；" + say.format(1) and r["ok"] is None, r
    r = run("訓練冒險結束", [A28], stop=("iphonexs", f"手機上的存檔沒有覆蓋、沒有開打：{A01} 在上次存回後有變動"))
    assert r["stop_code"] == "phone_save_changed" and len(r["stops"]) == 1 and r["skipped"] == 1 and say.format(1) in r["reason"], r
    # 其中幾個兩台都有還沒同步的進度：要寫出需要人工確認；有別的停止原因、自己有統計的結束行也一樣
    more = "跳過 2 個（另一台打過、還沒同步；其中 1 個兩台都有還沒同步的進度，需要人工確認）"
    r = run("刷羈絆結束", [A28, A01], both=(A01,))
    assert (r["reason"], r["skipped"], r["skipped_both"], r["stop_code"], r["fail"]) == ("跑完了；" + more, 2, 1, "", 0), r
    r = run("任選徽章結束：今天領到 3、先前已領 0", [A28, A01], both=(A01,), stop=("iphonexs", f"手機上的存檔沒有覆蓋、沒有開打：{A01} 在上次存回後有變動"))
    assert r["stop_code"] == "phone_save_changed" and (r["skipped"], r["skipped_both"]) == (2, 1) and r["reason"].endswith("今天領到 3、先前已領 0；" + more), r
    assert run("刷羈絆結束", [A28])["skipped_both"] == 0


def test_no_phone_end_line():
    """英雄神殿檢查、任選徽章沒接到手機：真的跑 main（手機、外部程式、日誌全換假的），要有結束行，摘要寫沒有接上手機。"""
    import gacha_signin as G
    import hero_check as H

    def no_run(a, *_, **__):
        assert a[0] == "pgrep", f"測試不可以開外部程式：{a}"
        return type("R", (), {"returncode": 1, "stdout": ""})()
    for mod, reach in ((H, (H.R, "phone_reachable")), (G, (G, "reachable"))):
        with tempfile.TemporaryDirectory() as d, patch.object(mod, "LOG", os.path.join(d, "x.log")), patch.object(mod, "STOPFILE", os.path.join(d, "x.stop")), \
                patch.object(mod, "OUT", os.path.join(d, "out"), create=True), patch.object(mod, "subprocess", type("S", (), {"run": staticmethod(no_run)})), \
                patch.object(*reach, lambda n: False), patch.object(mod, "STOP", threading.Event()) as ev, patch.object(sys, "argv", ["x.py"]), \
                patch.object(mod.R, "END_NOTES", []), patch.object(mod.R, "SKIPPED", []), patch.object(mod.R, "SKIPPED_BOTH", []):
            try:
                mod.main()
            finally:
                ev.set()
                for t in threading.enumerate():       # 看停止檔的執行緒：換回正式的 STOP 之前先讓它結束
                    if t.name.endswith("(watch)"):
                        t.join(5)
                        assert not t.is_alive(), t.name
            r = W.run_summary(mod.LOG, False)
            assert (r["stop_code"], r["reason"], r["ok"]) == ("", "沒有接上手機", None), (mod.__name__, r)


def test_run_summary_no_end():
    """最後一次有開始、沒有結束，又沒有在跑：寫「上次沒有正常結束」，不再顯示更早那一輪的結果。"""
    d = tempfile.mkdtemp()
    p = os.path.join(d, "x.log")
    L = [f"[2026-12-14 10:20:00] ===== 活動冒險開始：iphone8，x ×2，帳號 {A28} =====",
         f"[2026-12-14 10:20:30] ===== 活動冒險結束（停止：iphone8 手機上的存檔沒有覆蓋、沒有開打：{A28} 在上次存回後有變動）=====",
         f"[2026-12-14 11:00:00] ===== 活動冒險開始：iphone8，x ×2，帳號 {A28} =====",
         f"[2026-12-14 11:05:00] [iphone8] 帳號 {A28} 完成：打了 2/2 場", "Traceback (most recent call last):"]

    def run(n, running=False):
        with open(p, "w", encoding="utf-8") as f:
            f.write("\n".join(L[:n]) + "\n")
        return W.run_summary(p, running)
    try:
        assert run(2)["stop_code"] == "phone_save_changed"
        r = run(5)
        assert (r["stop_code"], r["reason"], r["end"], r["stops"], r["ok"], r["task"]) == ("no_end", "上次沒有正常結束", "12-14 11:05", [], 1, "solo"), r
        assert run(5, True) is None                         # 正在跑：照舊不顯示
        asked = []                                          # 剛啟動：查的時候還沒有、讀日誌時已經有開始行 → 再查一次在跑，不寫「沒有正常結束」
        assert W.run_summary(p, False, lambda: asked.append(1) or True) is None and asked == [1]
        assert W.run_summary(p, False, lambda: False)["stop_code"] == "no_end"
        with open(os.path.join(ROOT, "web_console.py"), encoding="utf-8") as f:
            calls = [c for c in ast.walk(ast.parse(f.read())) if isinstance(c, ast.Call) and getattr(c.func, "id", "") == "run_summary"]
        assert len(calls) >= 6 and all(len(c.args) == 3 for c in calls), [(c.lineno, len(c.args)) for c in calls]      # 每個呼叫的地方都要帶重查
        L.append("[2026-12-14 11:06:00] ===== 活動冒險結束 =====")
        r = run(6)
        assert (r["stop_code"], r["reason"]) == ("", "跑完了"), r
        L[:] = ["[2026-12-14 11:00:00] ===== 刷羈絆開始：全自動 =====", "[2026-12-14 11:00:05] [iphone8] ===== 帳號 1 羈絆主力/開始結束 (1)（x / 1）=====",
                "[2026-12-14 11:01:00] [iphone8] 未預期的錯誤：x"]
        r = run(3)
        assert r["stop_code"] == "no_end" and r["reason"] == "上次沒有正常結束；程式出錯停下", r
    finally:
        shutil.rmtree(d)


# ---------- 前端：用 node 執行 console.html 整支腳本（假的 DOM、假的 fetch），按真的按鈕 ----------
DOM_JS = r"""
const vm = require('vm'), fs = require('fs');
const IN = JSON.parse(fs.readFileSync(0, 'utf8'));
const VOID = new Set('input img br meta link hr circle path use line rect polyline'.split(' '));
class El {
  constructor(tag, attrs, parent) {
    this.tagName = tag.toUpperCase(); this.attrs = attrs; this.parent = parent; this.children = []; this.dataset = {}; this.L = {};
    this.style = new Proxy({setProperty() {}}, {get: (o, k) => o[k] ?? ''});
    this.hidden = 'hidden' in attrs; this.disabled = 'disabled' in attrs; this.checked = 'checked' in attrs; this.id = attrs.id || '';
    this._html = ''; this._text = ''; this._value = attrs.value ?? ''; this.clientWidth = this.clientHeight = 300; this.width = 552; this.height = 1200;
    for (const k in attrs) if (k.startsWith('data-')) this.dataset[k.slice(5).replace(/-(\w)/g, (_, c) => c.toUpperCase())] = attrs[k];
    const cls = new Set((attrs.class || '').split(/\s+/).filter(Boolean)); this.cls = cls;
    this.classList = {add: (...c) => c.forEach(x => cls.add(x)), remove: (...c) => c.forEach(x => cls.delete(x)), contains: c => cls.has(c),
      toggle: (c, on) => { on = on === undefined ? !cls.has(c) : !!on; on ? cls.add(c) : cls.delete(c); return on; }};
  }
  get className() { return [...this.cls].join(' '); } set className(v) { this.cls.clear(); String(v).split(/\s+/).filter(Boolean).forEach(x => this.cls.add(x)); }
  get innerHTML() { return this._html; }
  set innerHTML(h) {
    this._html = String(h); this._text = this._html.replace(/<[^>]*>/g, ''); this.children = [];
    let at = this;
    for (const m of this._html.matchAll(/<(\/?)([a-zA-Z][\w-]*)((?:"[^"]*"|[^">])*?)(\/?)>([^<]*)/g)) {
      const tag = m[2].toLowerCase();
      if (m[1]) { let e = at; while (e !== this && e.tagName !== tag.toUpperCase()) e = e.parent; if (e !== this) at = e.parent; continue; }
      const attrs = {}; for (const x of m[3].matchAll(/([\w-]+)(?:="([^"]*)")?/g)) attrs[x[1]] = x[2] ?? '';
      const e = new El(tag, attrs, at); e._text = m[5]; at.children.push(e); if (!m[4] && !VOID.has(tag)) at = e;
    }
    if (this.tagName === 'SELECT') this._value = this.options.length ? this.options[0]._value : '';
  }
  get textContent() { return this._text; } set textContent(t) { this._text = this._html = String(t); this.children = []; }
  get options() { return this.querySelectorAll('option'); }
  get value() { return this._value; }
  set value(v) { v = String(v); this._value = this.tagName !== 'SELECT' || this.options.some(o => o._value === v) ? v : ''; }
  get parentElement() { return this.parent || null; }
  appendChild(c) { c.remove(); c.parent = this; this.children.push(c); return c; } append(...c) { c.forEach(x => typeof x === 'object' && this.appendChild(x)); } remove() { if (this.parent) { this.parent.children = this.parent.children.filter(x => x !== this); this.parent = null; } } insertBefore(c) { return this.appendChild(c); }
  prepend(...c) { this.append(...c); } before() {} after() {} replaceWith() {} insertAdjacentHTML() {}
  replaceChildren(...c) { this.children = []; this.append(...c); }
  setAttribute(k, v) { this.attrs[k] = String(v); } getAttribute(k) { return this.attrs[k] ?? null; } removeAttribute(k) { delete this.attrs[k]; } hasAttribute(k) { return k in this.attrs; }
  addEventListener(t, f) { (this.L[t] = this.L[t] || []).push(f); } removeEventListener() {}
  fire(t) { const e = {target: this, type: t, stopPropagation() {}, preventDefault() {}}; if (typeof this['on' + t] === 'function') this['on' + t](e); (this.L[t] || []).forEach(f => f(e)); }
  click() { if (!this.disabled) this.fire('click'); }
  focus() {} blur() {} close() { this.open = false; } showModal() { this.open = true; } contains() { return false; } scrollIntoView() {}
  getBoundingClientRect() { return {left: 0, top: 0, right: 300, bottom: 300, width: 300, height: 300}; }
  getContext() { return new Proxy({}, {get: (o, k) => k in o ? o[k] : k === 'measureText' ? () => ({width: 10}) : () => ({addColorStop() {}}), set: (o, k, v) => { o[k] = v; return true; }}); }
  walk() { return this.children.flatMap(c => [c, ...c.walk()]); }
  one(sel) {            // 一段沒有空格的選擇器
    for (const m of sel.matchAll(/:not\(([^)]*)\)|:checked|:disabled|\[([\w-]+)(?:="([^"]*)")?\]|#([\w-]+)|\.([\w-]+)|^([\w-]+)|:[\w-]+(?:\([^)]*\))?/g)) {
      const [a, not, at, av, id, c, tag] = m;
      if (not !== undefined) { if (this.one(not)) return false; } else if (a === ':checked') { if (!this.checked) return false; } else if (a === ':disabled') { if (!this.disabled) return false; }
      else if (at) { if (!(at in this.attrs) || (av !== undefined && this.attrs[at] !== av)) return false; } else if (id) { if (this.id !== id) return false; }
      else if (c) { if (!this.cls.has(c)) return false; } else if (tag) { if (this.tagName !== tag.toUpperCase()) return false; }
    }
    return true;
  }
  matches(sel) {
    return sel.split(',').some(s => { const p = s.trim().split(/\s*>\s*|\s+/); if (!this.one(p.pop())) return false; let e = this.parent; while (p.length && e) { if (e.one(p[p.length - 1])) p.pop(); e = e.parent; } return !p.length; });
  }
  closest(sel) { let e = this; while (e && !e.matches(sel)) e = e.parent; return e || null; }
  querySelectorAll(sel) { return this.walk().filter(e => e.matches(sel)); } querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
}
const build = (n, p) => { const e = new El(n[0], n[1], p); e.children = n[2].map(c => build(c, e)); if (e.tagName === 'SELECT' && e.children.length) e._value = e.children[0]._value; return e; };
const root = build(IN.tree, null), find = id => root.walk().find(e => e.id === id) || null;
const D = root.matches('html') ? root : root.querySelector('html'), doc = new El('#document', {}, null);
Object.assign(doc, {documentElement: D, body: root.querySelector('body'), activeElement: null, createElement: t => new El(t, {}, null), createElementNS: (n, t) => new El(t, {}, null),
  getElementById: find, querySelector: s => root.querySelector(s), querySelectorAll: s => root.querySelectorAll(s), visibilityState: 'visible'});
const LS = {...IN.ls}, POSTS = [], WL = {}, reply = {mode: 'ok'}, state = IN.state;
const json = o => ({ok: true, status: 200, headers: {get: () => null}, json: async () => JSON.parse(JSON.stringify(o)), blob: async () => ({})});
let release = () => {};
const fetch = async (url, o) => {
  if (o && o.method === 'POST') {
    if (url !== '/api/battle/start') return json({ok: true});
    POSTS.push(JSON.parse(o.body));
    if (reply.mode === 'network') throw new TypeError('Failed to fetch');
    if (reply.mode === 'hang') await new Promise(r => { release = r; });
    return json(reply.mode === 'refuse' ? {ok: false, msg: '已經有戰鬥任務在跑，先停掉它'} : {ok: true});
  }
  const u = url.split('?')[0];
  if (u === '/api/battle/state') return json(state);
  if (u in IN.get) return json(IN.get[u]);
  throw new TypeError('測試沒有這個網址 ' + u);
};
class Opt extends El { constructor(t, v) { super('option', {value: v === undefined ? t : v}, null); this.textContent = t; } }
class Img extends El { constructor() { super('img', {}, null); } }
const ctx = {document: doc, console, fetch, localStorage: {getItem: k => k in LS ? LS[k] : null, setItem: (k, v) => { LS[k] = String(v); }, removeItem: k => { delete LS[k]; }},
  setTimeout: () => 0, clearTimeout() {}, setInterval: () => 0, clearInterval() {}, requestAnimationFrame: () => 0, cancelAnimationFrame() {}, Image: Img, Option: Opt, devicePixelRatio: 1, innerWidth: 1280, innerHeight: 900,
  getComputedStyle: () => new Proxy({}, {get: (o, k) => k === 'getPropertyValue' ? () => '' : ''}), matchMedia: () => ({matches: false, addEventListener() {}}), URL: {createObjectURL: () => '', revokeObjectURL() {}},
  ResizeObserver: class { observe() {} }, createImageBitmap: async () => ({}), addEventListener: (t, f) => (WL[t] = WL[t] || []).push(f), location: {reload() {}}, confirm: () => true, alert() {}, navigator: {}, performance: {now: () => 0}};
ctx.window = ctx; vm.createContext(ctx);
const errs = []; process.on('unhandledRejection', e => errs.push(String(e && e.stack || e)));
const run = code => vm.runInContext(code, ctx), tickQ = async () => { for (let i = 0; i < 60; i++) await new Promise(r => setImmediate(r)); };
const $ = find, q = s => root.querySelector(s), out = [];
const check = (n, ok, x) => out.push([n, !!ok, ok ? '' : JSON.stringify(x === undefined ? null : x)]);
const on = () => [$('keepPhone').checked, run('keepPhone')], off = n => check(n, !on()[0] && !on()[1], on());
const pick = v => { $('batAcc').value = v; $('batAcc').fire('change'); };
const tick = v => { if ($('keepPhone').disabled) return; $('keepPhone').checked = v === undefined ? !$('keepPhone').checked : v; $('keepPhone').fire('change'); };
const start = async () => { const n = POSTS.length; run('toggleRun()'); await tickQ(); return POSTS.slice(n); };
const flag = p => p.map(x => x.keep_phone_save === true), A = IN.A28, B = IN.A01;
const fresh = async () => { reply.mode = 'ok'; state.event.running = false; q('#tabs button[data-page="battle"]').click(); q('#scenSeg button[data-s="farm"]').click(); q('#coopSeg button[data-c="0"]').click(); q('#batDevs .dchip[data-d="iphone8"]').click(); await run('batPoll()'); pick(A); if (on()[0]) tick(false); };
(async () => {
  run(IN.script); await tickQ(); await fresh();
  check('整支腳本跑得起來、選得到帳號', $('batAcc').value === A && !$('keepRow').hidden && !$('keepPhone').disabled, [$('batAcc').value, $('keepRow').hidden, $('keepPhone').disabled]);
  off('預設沒勾');
  tick(); check('勾選：畫面和變數一致', on()[0] && on()[1], on());
  let p = await start(); check('勾選後開始：帶一次', JSON.stringify(flag(p)) === '[true]' && p[0].account === A && p[0].device === 'iphone8', p); off('成功後歸零');
  p = await start(); check('下一次開始：不帶', p.length === 1 && !('keep_phone_save' in p[0]), p);
  for (const [m, n] of [['refuse', '被拒絕'], ['network', '網路錯誤']]) {
    await fresh(); tick(); reply.mode = m; p = await start(); check(n + '：這次有帶', JSON.stringify(flag(p)) === '[true]', p); off(n + '後歸零');
    reply.mode = 'ok'; p = await start(); check(n + '後再開始：不帶', p.length === 1 && !('keep_phone_save' in p[0]), p);
  }
  await fresh(); tick(); tick(); off('取消勾選'); p = await start(); check('取消勾選後開始：不帶', p.length === 1 && !('keep_phone_save' in p[0]), p);
  // 連點
  await fresh(); tick(); reply.mode = 'hang'; let n = POSTS.length; run('toggleRun(); toggleRun();'); await tickQ();
  check('連點兩下只送一次', JSON.stringify(flag(POSTS.slice(n))) === '[true]', POSTS.slice(n)); off('送出去還沒回應就已經歸零');
  tick(); release(); await tickQ(); off('等待回應時又勾：回應後一樣歸零'); reply.mode = 'ok';
  p = await start(); check('回應後可以再開始', p.length === 1, p);
  // 換帳號、裝置、情境：平常
  for (const [name, go, back] of [['帳號', () => pick(B), () => pick(A)], ['裝置', () => q('#batDevs .dchip[data-d="iphonexs"]').click(), () => q('#batDevs .dchip[data-d="iphone8"]').click()],
      ['情境', () => q('#scenSeg button[data-s="sweep"]').click(), () => q('#scenSeg button[data-s="farm"]').click()], ['人數', () => q('#coopSeg button[data-c="2"]').click(), () => q('#coopSeg button[data-c="0"]').click()],
      ['分頁', () => q('#tabs button[data-page="daily"]').click(), () => q('#tabs button[data-page="battle"]').click()]]) {
    await fresh(); tick(); check(`換${name}前有勾`, on()[0], on()); go(); off(`換${name}歸零`); back(); off(`換${name}再換回來不會恢復`); p = await start(); check(`換${name}後開始：不帶`, !flag(p).includes(true), p);
  }
  // 換帳號、裝置的處理本身就要歸零，不能只靠重畫（重畫被換成空的也一樣）
  run('var _pb = paintBattle, _pk = paintKeep');
  for (const [name, go, back] of [['帳號', () => pick(B), () => pick(A)], ['裝置', () => q('#batDevs .dchip[data-d="iphonexs"]').click(), () => q('#batDevs .dchip[data-d="iphone8"]').click()]]) {
    await fresh(); tick(); run('paintBattle = () => {}'); go(); back(); check(`換${name}：不靠重畫也歸零`, run('keepPhone') === false, on()); run('paintBattle = _pb');
  }
  // 程式自己改了裝置／帳號、還沒重畫：送出前要再核對
  for (const [name, code] of [['裝置', "batDev = 'iphonexs'"], ['帳號', `document.getElementById('batAcc').value = ${JSON.stringify(B)}`]]) {
    await fresh(); tick(); run(code); p = await start(); check(`勾選後${name}被改掉：不送`, p.length === 0, p); off(`勾選後${name}被改掉：歸零`);
  }
  // 重繪、上一頁、別處開始跑
  await fresh(); tick(); run("batDev = 'iphonexs'; paintBattle()"); off('重畫發現裝置變了就歸零');
  await fresh(); tick(); await run('batPoll()'); check('平常輪詢不會把勾選弄掉', on()[0] && on()[1], on());
  $('keepPhone').checked = false; run('paintKeep()'); check('畫面被改掉會照變數畫回來', on()[0] && on()[1], on());
  (WL.pageshow || []).forEach(f => f({persisted: true})); off('上一頁回來（pageshow）歸零');
  $('keepPhone').checked = true; (WL.pageshow || []).forEach(f => f({persisted: false})); off('瀏覽器自己還原勾選：畫回沒勾');
  await fresh(); tick(); state.event.running = true; await run('batPoll()'); off('有任務開始跑就歸零'); check('執行中不能勾', $('keepPhone').disabled);
  // 不能勾的情況
  await fresh(); pick('best'); check('階級最高：看得到、不能勾', !$('keepRow').hidden && $('keepPhone').disabled, [$('keepRow').hidden, $('keepPhone').disabled]);
  $('keepPhone').checked = true; $('keepPhone').fire('change'); off('階級最高：硬勾也沒用'); p = await start(); check('階級最高開始：不帶', p.length === 1 && !('keep_phone_save' in p[0]), p);
  for (const d of ['main16pm', 'ipad']) { await fresh(); q(`#batDevs .dchip[data-d="${d}"]`).click(); check(d + '：不顯示', $('keepRow').hidden); }
  await fresh(); const cap = state.keep_phone_save; delete state.keep_phone_save; await run('batPoll()'); check('伺服器是舊版：不顯示', $('keepRow').hidden); state.keep_phone_save = cap;
  check('瀏覽器儲存沒有這個值', !/keep|沿用/i.test(JSON.stringify(LS)), LS);
  // 停止提示：後端 run_summary 的結果 → 畫面上的字
  await fresh();
  for (const c of IN.hints) {
    q('#scenSeg button[data-s="farm"]').click(); pick(c.acc); state.last_event = c.last; await run('batPoll()'); const t = $('evEnd').textContent;
    check('提示：' + c.name, c.want.every(x => t.includes(x)) && c.no.every(x => !t.includes(x)), t);
    run(`paintEnd('bdEnd', ${JSON.stringify(c.last)}, false)`); check('每日頁提示：' + c.name, c.want.filter(x => !x.startsWith('要用手機')).every(x => $('bdEnd').textContent.includes(x)), $('bdEnd').textContent);
  }
  const sk = IN.hints.find(c => c.name === '只有跳過').last, hero = h => { run(`bdBoard = ${JSON.stringify(h)}; bdPaintBoard({accounts: [], devices: [], training: {accounts: []}, hero: {running: false, accounts: [], last: ${JSON.stringify(sk)}}}, new Set())`); return $('heroEnd').textContent; };
  check('英雄神殿的帳號紀錄寫上次結果和跳過幾個', hero('hero').includes('結束：跑完了；跳過 2 個（另一台打過、還沒同步）'), $('heroEnd').textContent); check('切到訓練冒險就不顯示神殿的', hero('train') === '', $('heroEnd').textContent);
  check('沒有漏接的錯誤', !errs.length, errs);
  process.stdout.write(JSON.stringify(out));
})().catch(e => { console.error(e); process.exit(2); });
"""


def _html_tree(html):
    """console.html → [標籤, 屬性, 子元素]（給假的 DOM 用）。"""
    from html.parser import HTMLParser
    void = {"input", "img", "br", "meta", "link", "hr", "circle", "path", "use", "line", "rect", "polyline"}

    class P(HTMLParser):
        def __init__(self):
            super().__init__()
            self.root = ["root", {}, []]
            self.st = [self.root]

        def handle_starttag(self, tag, attrs):
            n = [tag, {k: v or "" for k, v in attrs}, []]
            self.st[-1][2].append(n)
            if tag not in void:
                self.st.append(n)

        def handle_startendtag(self, tag, attrs):
            self.st[-1][2].append([tag, {k: v or "" for k, v in attrs}, []])

        def handle_endtag(self, tag):
            for i in range(len(self.st) - 1, 0, -1):
                if self.st[i][0] == tag:
                    del self.st[i:]
                    break
    p = P()
    p.feed(html)
    return p.root


def test_keep_phone_save_frontend_behaviour():
    """把 console.html 的整支腳本放進 node 跑（假的 DOM 和 fetch），真的去勾、按開始、換帳號、換裝置。沒有 node 就算失敗，不略過。"""
    node = shutil.which("node")
    assert node, "需要 node 才能測前端的「沿用手機存檔」；找不到 node，這一項沒有測到"
    html = open(os.path.join(ROOT, "console.html"), encoding="utf-8").read()
    a = html.index("<script>") + len("<script>")
    key = "手機上的存檔沒有覆蓋、沒有開打"
    last = lambda note, acc=A28, kind="活動冒險", head="：iphone8，x ×1": _summary(f"===== {kind}開始{head}，帳號 {acc} =====", end=f"===== {kind}結束（停止：{note}）=====")
    tick_it = "勾「沿用手機存檔」再開始"
    no_end = tempfile.mkdtemp()
    with open(os.path.join(no_end, "x.log"), "w", encoding="utf-8") as f:
        f.write("[2026-12-14 11:00:00] ===== 活動冒險開始：iphone8，x ×1 =====\n")
    hints = [
        {"name": "有變動、選的就是這個帳號", "acc": A28, "last": last(f"iphone8 {key}：{A28} 在上次存回後有變動"), "want": ["手機存檔有變動，已停止", "iPhone 8・A28", "要用手機上現在的隊伍，" + tick_it], "no": ["跑完了"]},
        {"name": "有變動的是別的帳號", "acc": A28, "last": last(f"iphone8 {key}：{A01} 在上次存回後有變動，這次要換的是 {A28}"), "want": ["手機存檔有變動，已停止", "iPhone 8、A01，" + tick_it], "no": []},
        {"name": "手機上是 A01、已經存好", "acc": A28, "last": last(f"iphone8 {key}：{A28} 手機上現在的存檔是 {A01}，不能當成這個帳號沿用"),
         "want": ["不能沿用手機存檔，已停止", "手機上是 A01、已經存好，不用勾，直接開始"], "no": [tick_it, "有變動，已停止"]},
        {"name": "記錄是別的帳號", "acc": A28, "last": last(f"iphone8 {key}：{A28} 帳號記錄寫的是 {A01}，不能確定手機上的存檔是這個帳號，不能沿用"), "want": ["手機上是 A01，不用勾，直接開始"], "no": [tick_it]},
        {"name": "斷線", "acc": A28, "last": last(f"iphone8 {key}：{A28} 查不出手機上的存檔有沒有變動：ssh timeout"), "want": ["手機存檔沒查成功，已停止", "先檢查手機的連線"], "no": [tick_it, "有變動，已停止"]},
        {"name": "這台的是舊存檔", "acc": A28, "last": last(f"iphone8 {key}：{A28} 在另一台打過、新存檔還沒同步過來；兩台都接上再開始"),
         "want": ["這台的存檔是舊的，已停止", "把兩台手機都接上再開始，會先自動同步"], "no": [tick_it, "有變動，已停止"]},
        {"name": "有停也有跳過", "acc": A28, "last": _summary("===== 訓練冒險開始：iphone8 =====", end=f"===== 訓練冒險結束，跳過 2 個帳號（另一台打過、新存檔還沒同步過來；兩台都接上再開始）（停止：iphone8 {key}：{A28} 在上次存回後有變動）====="),
         "want": ["手機存檔有變動，已停止", "跳過 2 個（另一台打過、還沒同步）"], "no": []},
        {"name": "只有跳過", "acc": A28, "last": _summary("===== 訓練冒險開始：iphone8 =====", end="===== 訓練冒險結束，跳過 2 個帳號（另一台打過、新存檔還沒同步過來；兩台都接上再開始）====="),
         "want": ["結束：跑完了；跳過 2 個（另一台打過、還沒同步）"], "no": ["已停止"]},
        {"name": "認不得的原因", "acc": A28, "last": last(f"iphone8 {key}：{A28} 以後才有的原因"), "want": ["先不要沿用", "需要人工確認"], "no": [tick_it]},
        {"name": "兩台都有還沒同步的進度", "acc": A28, "last": last(f"iphone8 {key}：{A28} 兩台都有還沒同步的進度，分不出哪一份是新的，需要人工確認"),
         "want": ["A28", "兩台都有還沒同步的進度", "先不要沿用，需要人工確認"], "no": [tick_it, "兩台手機都接上", "直接開始"]},
        {"name": "有停也有跳過、其中有要人工確認的", "acc": A28, "last": _summary("===== 訓練冒險開始：iphone8 =====", end=f"===== 訓練冒險結束，跳過 2 個帳號（另一台打過、新存檔還沒同步過來；兩台都接上再開始；其中 1 個兩台都有還沒同步的進度，需要人工確認）（停止：iphone8 {key}：{A28} 在上次存回後有變動）====="),
         "want": ["跳過 2 個（另一台打過、還沒同步；其中 1 個兩台都有還沒同步的進度，需要人工確認）"], "no": []},
        {"name": "連線", "acc": A28, "last": last(f"iphone8 {key}：{A28} 在上次存回後有變動", head="（2 台連線）：房主 iphonexs"), "want": ["多台連線不能沿用", tick_it], "no": []},
        {"name": "沒有正常結束", "acc": A28, "last": W.run_summary(os.path.join(no_end, "x.log"), False), "want": ["12-14 11:00", "上次沒有正常結束"], "no": ["結束：", "存檔"]},
        {"name": "正常跑完", "acc": A28, "last": _summary("===== 活動冒險開始：iphone8，x ×1 =====", end="===== 活動冒險結束 ====="), "want": ["結束：跑完了"], "no": ["存檔"]}]
    shutil.rmtree(no_end)
    stages = [dict(s, ended=False) for s in W.event_stage_list()]
    accs = [{"path": A01, "name": "A01", "rank": 130, "busy": ""}, {"path": A28, "name": "A28", "rank": 117, "busy": ""}]
    with patch.object(W, "event_running", lambda: False), patch.object(W, "farm_running", lambda: False), patch.object(W, "usb_ids", lambda: []), \
         patch.object(W, "device_users", lambda: {}), patch.object(W, "battle_accounts", lambda: accs), patch.object(W, "EVENT_LOG", "/nonexistent/event.log"):
        state = W.battle_state()
    data = {"tree": _html_tree(html[:a]), "script": html[a:html.index("</script>", a)], "ls": {"ms_scen": "farm", "ms_bat_dev": "iphone8", "ms_page": "battle"},
            "state": state, "get": {"/api/config": {}, "/api/stages": stages, "/api/physics": W.physics_constants(), "/api/live/status": {"available": False}},
            "A28": A28, "A01": A01, "hints": hints}
    r = subprocess.run([node, "-e", DOM_JS], input=json.dumps(data), capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and r.stdout, (r.returncode, r.stderr[-1500:])
    rows = json.loads(r.stdout)
    bad = [(n, x) for n, ok, x in rows if not ok]
    assert len(rows) >= 75 and not bad, (len(rows), bad)


def test_keep_phone_save_frontend_static():
    """原始碼：勾選不寫進任何儲存；開關用鍵盤走得到；說明看得見（不只放在 title）。"""
    import re as _re
    html = open(os.path.join(ROOT, "console.html"), encoding="utf-8").read()
    for l in html.splitlines():
        if _re.search(r"store\.set|stLS\(|localStorage|sessionStorage|document\.cookie|/api/config|patch\(", l):
            assert not _re.search(r"keep(Phone|Ctx|_phone_save)|沿用", l), l
    box = _re.search(r"<input[^>]*id=\"keepPhone\"[^>]*>", html).group(0)
    assert 'autocomplete="off"' in box and not _re.search(r"\schecked", box), box
    css = _re.search(r"\.switch input \{([^}]*)\}", html).group(1)
    assert "display: none" not in css and "visibility" not in css and ".switch input:focus-visible + i {" in html, css
    assert "另一台打過" in _js_func(html, "paintKeep")
    codes = {W.STOP_PHONE_SAVE, W.STOP_PHONE_UNCHECKED, W.STOP_PHONE_NOT_KEPT, W.STOP_PHONE_STALE}
    assert set(_re.findall(r"(phone_save_\w+): '", html[html.index("const SAVE_STOP_TITLE"):html.index("const isSaveStop")])) == codes == set(W.STOP_TEXT)
    kinds = {k for _, k in W.STOP_KINDS} | {"unsure"}
    blk = html[html.index("const SAVE_HINT = {"):html.index("function saveStopHints")]
    assert set(_re.findall(r"^  (\w+): ", blk, _re.M)) | {"keep"} == kinds, blk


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
