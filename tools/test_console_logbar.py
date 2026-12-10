"""指揮艙底部日誌列、裝置在線（USB／Wi-Fi）、連線四台狀態、從檔尾讀日誌、暫存大小快取的離線測試（2026-12-11）。
不啟動 8765、不連手機、不碰正式日誌：所有檔案寫暫存目錄；前端函式用 node 執行（沒有 node 就略過那幾項）。"""
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import web_console as W  # noqa: E402

HTML = open(os.path.join(ROOT, "console.html"), encoding="utf-8").read()


def _js_func(name):
    """從 console.html 切出一個頂層 function（到下一個「\\n}」為止）。"""
    a = HTML.index(f"function {name}(")
    line_end = HTML.index("\n", a)
    if HTML[a:line_end].rstrip().endswith("}"):
        return HTML[a:line_end]
    return HTML[a:HTML.index("\n}", a) + 2]


def _js_const(prefix):
    a = HTML.index(prefix)
    return HTML[a:HTML.index("\n", a)]


def _node(js):
    node = shutil.which("node")
    if not node:
        print("SKIP node 不存在，略過前端函式測試")
        return None
    r = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


# ---------- _tail：從檔尾讀，結果要和 readlines()[-n:] 一模一樣 ----------
def test_tail_matches_readlines():
    rnd = random.Random(1211)
    words = ["過關：神聖反律", "[iphone8] -> tap (0.500, 0.800) 結算：點畫面跳過", "檢討：94 發（24 次戰鬥）：—", "abc", "",
             "😀 表情", "x" * 300, "募集名單：還沒有房間，重新搜尋"]
    d = tempfile.mkdtemp()
    try:
        for case in range(60):
            lines = [rnd.choice(words) + str(rnd.randint(0, 9)) * rnd.randint(0, 3) for _ in range(rnd.randint(0, 400))]
            body = "\n".join(lines) + ("\n" if case % 3 else "")
            if case % 7 == 0:
                body = body.replace("\n", "\r\n")
            p = os.path.join(d, f"t{case}.log")
            with open(p, "w", encoding="utf-8", newline="") as f:
                f.write(body)
            with open(p, encoding="utf-8") as f:
                ref_all = [l.rstrip("\n") for l in f.readlines()]
            for n in (1, 2, 7, 60, 399, 5000):
                assert W._tail(p, n) == ref_all[-n:], (case, n)
        assert W._tail(os.path.join(d, "none.log"), 10) == []
        open(os.path.join(d, "empty.log"), "w").close()
        assert W._tail(os.path.join(d, "empty.log"), 10) == []
    finally:
        shutil.rmtree(d)


def test_tail_big_file_reads_only_the_end():
    d = tempfile.mkdtemp()
    try:
        p = os.path.join(d, "big.log")
        with open(p, "w", encoding="utf-8") as f:
            for i in range(60000):
                f.write(f"[2026-12-11 02:43:{i % 60:02d}] [ipad] 第 {i} 行 募集名單：還沒有房間\n")
        t0 = time.time()
        got = W._tail(p, 40)
        assert got[-1].endswith("第 59999 行 募集名單：還沒有房間") and len(got) == 40, got[-1]
        assert time.time() - t0 < 2.0       # 寬鬆上限：和其他測試並行跑時機器很忙
    finally:
        shutil.rmtree(d)


def test_no_full_readlines_left():
    src = open(os.path.join(ROOT, "web_console.py"), encoding="utf-8").read()
    assert ".readlines()" not in src.replace("readlines()[-n:] 一樣", ""), "日誌一律用 _tail 從檔尾讀"


# ---------- 日誌列選檔 ----------
def test_log_line_time_both_formats():
    a = W.log_line_time("[2026-12-11 02:43:57] [main16pm] 停止（打完 6 場）")
    b = W.log_line_time("2026-10-31 [18:10:29] [Run 3 Aborted] Could not navigate to battle.")
    assert a == time.mktime(time.strptime("2026-12-11 02:43:57", "%Y-%m-%d %H:%M:%S")), a
    assert b == time.mktime(time.strptime("2026-10-31 18:10:29", "%Y-%m-%d %H:%M:%S")), b
    assert W.log_line_time("Traceback (most recent call last):") is None
    assert W.log_line_time("") is None


def _logs(d, ages):
    """建四個日誌檔，ages＝{來源: 幾秒前寫的}；回 patch 清單。"""
    now = time.time()
    paths = {}
    for k, name in (("event", "event.log"), ("bond", "bond.log"), ("training", "training.log"), ("farm", "farm.log")):
        p = os.path.join(d, name)
        t = now - ages[k]
        stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t))
        line = (f"{stamp[:10]} [{stamp[11:]}] farm 舊格式" if k == "farm" else f"[{stamp}] [iphone8] {k} 最後一行")
        with open(p, "w", encoding="utf-8") as f:
            f.write("[2020-01-01 00:00:00] 很舊的一行\n" + line + "\n")
        os.utime(p, (t, t))
        paths[k] = p
    return [patch.object(W, "EVENT_LOG", paths["event"]), patch.object(W, "BOND_LOG", paths["bond"]),
            patch.object(W, "TRAINING_LOG", paths["training"]), patch.object(W, "FARM_LOG_PATH", paths["farm"])]


def _with(patches, fn):
    for p in patches:
        p.start()
    try:
        return fn()
    finally:
        for p in reversed(patches):
            p.stop()


def _running(event=False, bond=False, training=False, farm=False):
    W._run_cache.clear()
    return [patch.object(W, "event_running", lambda: event), patch.object(W, "bond_running", lambda: bond),
            patch.object(W, "training_running", lambda: training), patch.object(W, "farm_running", lambda: farm)]


def test_logbar_picks_running_task_then_newest():
    d = tempfile.mkdtemp()
    try:
        ages = {"event": 3000, "bond": 50, "training": 9000, "farm": 41 * 86400}
        # 活動在跑：一定看 event.log（就算 bond.log 比較新）
        lb = _with(_logs(d, ages) + _running(event=True, bond=True), lambda: W.logbar_state("auto"))
        assert lb["src"] == "event" and lb["live"] is True and lb["auto"] and lb["label"] == "活動", lb
        assert lb["lines"][-1].endswith("event 最後一行")
        assert abs(lb["t"] - (time.time() - 3000)) < 3, lb["t"]          # 時間從行首解析，不是 telemetry.json 的 mtime
        # 只有羈絆在跑
        lb = _with(_logs(d, ages) + _running(bond=True), lambda: W.logbar_state("auto"))
        assert lb["src"] == "bond" and lb["live"] is True, lb
        # 都沒跑：四個裡最近寫的（training 比 event 舊、farm 41 天前）
        ages2 = {"event": 3000, "bond": 7200, "training": 100, "farm": 41 * 86400}
        lb = _with(_logs(d, ages2) + _running(), lambda: W.logbar_state("auto"))
        assert lb["src"] == "training" and lb["live"] is False, lb
        # 指定來源：照指定的；farm.log 舊格式也解析得出時間
        lb = _with(_logs(d, ages2) + _running(), lambda: W.logbar_state("farm"))
        assert lb["src"] == "farm" and not lb["auto"] and abs(lb["t"] - (time.time() - 41 * 86400)) < 3, lb
        # 亂給的來源＝自動
        lb = _with(_logs(d, ages2) + _running(), lambda: W.logbar_state("../../etc/passwd"))
        assert lb["src"] == "training" and lb["auto"], lb
    finally:
        W._run_cache.clear()
        shutil.rmtree(d)


def test_telemetry_endpoint_returns_logbar():
    from http.server import ThreadingHTTPServer
    d = tempfile.mkdtemp()
    ages = {"event": 30, "bond": 60, "training": 90, "farm": 120}
    patches = _logs(d, ages) + _running(bond=True) + [
        patch.object(W, "TELEMETRY_PATH", os.path.join(d, "telemetry.json")), patch.object(W, "CONFIG_PATH", os.path.join(d, "config.json")),
        patch.object(W, "CONTROL_PATH", os.path.join(d, "control.json")), patch.object(W, "CAPTURES_DIR", os.path.join(d, "caps")),
        patch.object(W, "maybe_refresh_avatars", lambda tel, running: None), patch.object(W, "remember_stats", lambda tel: {}),
        patch.object(W, "avatars_version", lambda: 0), patch.object(W, "board_path", lambda: None), patch.object(W, "farm_exit_code", lambda: None)]
    for p in patches:
        p.start()
    srv = ThreadingHTTPServer(("127.0.0.1", 0), W.ConsoleHandler)     # 隨機埠，不碰 8765
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    try:
        port = srv.server_address[1]
        tel = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/api/telemetry?log=auto", timeout=10))
        assert tel["logbar"]["src"] == "bond" and tel["logbar"]["live"], tel["logbar"]       # 羈絆在跑
        tel = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/api/telemetry?log=event", timeout=10))
        assert tel["logbar"]["src"] == "event" and tel["logbar"]["lines"][-1].endswith("event 最後一行"), tel["logbar"]
        assert "storage" in tel and "board_mtime" in tel["storage"]
    finally:
        srv.shutdown()
        srv.server_close()
        for p in reversed(patches):
            p.stop()
        W._run_cache.clear()
        shutil.rmtree(d)


# ---------- 裝置在線：USB／Wi-Fi／沒接 ----------
UD = W.BOND_DEVICE_UDIDS


def _links(d, ids=(), users=None, log_lines=(), meta=None, boards=None, now=None):
    status = os.path.join(d, "event_status.json")
    if meta is not None:
        with open(status, "w", encoding="utf-8") as f:
            json.dump({"device": "iphone8", "state": "NAV", "devs": {}, "meta": meta}, f)
    elif os.path.exists(status):
        os.remove(status)
    bdir = os.path.join(d, "boards")
    shutil.rmtree(bdir, ignore_errors=True)
    os.makedirs(bdir)
    for dev, age in (boards or {}).items():
        fn = os.path.join(bdir, f"{dev}_board.png")
        open(fn, "wb").close()
        t = time.time() - age
        os.utime(fn, (t, t))
    with patch.object(W, "EVENT_STATUS", status), patch.object(W, "EVENT_BOARD_DIR", bdir):
        return W.device_links(list(ids), users or {}, list(log_lines), now=now)


def test_device_links_usb_wifi_none():
    d = tempfile.mkdtemp()
    try:
        now = time.time()
        stamp = lambda age: time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now - age))
        # USB 接著
        assert _links(d, ids=[UD["iphone8"]])["iphone8"] == "usb"
        # 什麼證據都沒有：沒接
        assert _links(d) == {k: "" for k in W.BATTLE_DEVICES}
        # event.log 最近 120 秒有「[main16pm]」：Wi-Fi 在線；200 秒前的不算
        got = _links(d, log_lines=[f"[{stamp(200)}] [ipad] 舊的", f"[{stamp(30)}] [main16pm] -> tap (0.5, 0.6) 募集名單"], now=now)
        assert got["main16pm"] == "wifi" and got["ipad"] == "", got
        # 決策畫面 120 秒內更新：在線；10 分鐘前的不算
        got = _links(d, boards={"ipad": 20, "main16pm": 600})
        assert got["ipad"] == "wifi" and got["main16pm"] == "", got
        # 裝置鎖有人拿著＋meta.t 新鮮：在線；只有 meta 沒有鎖、或有鎖但 meta 太舊：不算
        got = _links(d, users={"ipad": "活動冒險", "main16pm": "活動冒險"},
                     meta={"ipad": {"p": 2, "t": now - 5, "state": "aim"}, "main16pm": {"p": 1, "t": now - 500, "state": "wait"},
                           "iphone7": {"p": 3, "t": now - 5, "state": "aim"}}, now=now)
        assert got["ipad"] == "wifi" and got["main16pm"] == "" and got["iphone7"] == "", got
        # 壞掉的 meta 不會讓它當掉
        got = _links(d, users={"ipad": "活動冒險"}, meta={"ipad": "亂寫", "main16pm": {"t": "x"}}, now=now)
        assert got["ipad"] == "" and got["main16pm"] == "", got
    finally:
        shutil.rmtree(d)


def test_usb_error_flag_when_idevice_id_missing():
    saved = dict(W._usb_cache)
    try:
        W._usb_cache.update(t=0.0, ids=[], err="")

        def boom(*a, **k):
            raise FileNotFoundError("idevice_id")
        with patch.object(W.subprocess, "run", boom):
            assert W.usb_ids() == []                  # 回傳型態不變（舊測試 patch 成 lambda: []）
            assert "idevice_id" in W.usb_error()
        W._usb_cache.update(t=0.0)

        class R:
            stdout = UD["iphone8"] + "\n"
        with patch.object(W.subprocess, "run", lambda *a, **k: R()):
            assert W.usb_ids() == [UD["iphone8"]] and W.usb_error() == ""
    finally:
        W._usb_cache.clear()
        W._usb_cache.update(saved)


def test_battle_state_has_link_and_usb_error():
    d = tempfile.mkdtemp()
    try:
        log = os.path.join(d, "event.log")
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        with open(log, "w", encoding="utf-8") as f:
            f.write(f"[{stamp}] [main16pm] -> tap (0.500, 0.663) 募集名單：還沒有房間，重新搜尋\n")
        with patch.object(W, "EVENT_LOG", log), patch.object(W, "EVENT_LEDGER", os.path.join(d, "none.json")), \
             patch.object(W, "EVENT_STATUS", os.path.join(d, "status.json")), patch.object(W, "EVENT_BOARD_DIR", os.path.join(d, "b")), \
             patch.object(W, "EVENT_PAUSEFILE", os.path.join(d, "p")), patch.object(W, "EVENT_STOPFILE", os.path.join(d, "s")), \
             patch.object(W, "event_running", lambda: False), patch.object(W, "farm_running", lambda: False), \
             patch.object(W, "usb_ids", lambda: [UD["iphone8"]]), patch.object(W, "usb_error", lambda: ""), \
             patch.object(W, "device_users", lambda: {}), patch.object(W, "battle_accounts", lambda: []):
            st = W.battle_state()
        assert st["link"] == {"iphone8": "usb", "iphone7": "", "main16pm": "wifi", "ipad": ""}, st["link"]
        assert st["usb_error"] == "" and st["usb"]["iphone8"] is True and st["usb"]["main16pm"] is False
    finally:
        shutil.rmtree(d)


# ---------- 暫存大小：60 秒快取，清理後重算；board_mtime 永遠即時 ----------
def test_storage_stats_cached_60s():
    d = tempfile.mkdtemp()
    saved = dict(W._storage_cache)
    try:
        caps = os.path.join(d, "caps")
        os.makedirs(caps)
        open(os.path.join(caps, "a.png"), "wb").write(b"x" * 10)
        board = os.path.join(d, "board.png")
        open(board, "wb").close()
        W._storage_cache.update(t=0.0)
        with patch.object(W, "CAPTURES_DIR", caps), patch.object(W, "board_path", lambda: board), \
             patch.object(W, "farm_running", lambda: False), patch.object(W, "farm_exit_code", lambda: None):
            assert W.get_storage_stats()["file_count"] == 1
            open(os.path.join(caps, "b.png"), "wb").write(b"x")
            os.utime(board, (time.time() + 5, time.time() + 5))
            s = W.get_storage_stats()
            assert s["file_count"] == 1, "60 秒內用快取，不再走一遍資料夾"
            assert s["board_mtime"] == os.path.getmtime(board), "board_mtime 要即時（前端靠它換決策畫面）"
            assert W.get_storage_stats(fresh=True)["file_count"] == 2, "清理暫存後要重算"
            W._storage_cache["t"] = time.time() - W.STORAGE_TTL - 1
            open(os.path.join(caps, "c.png"), "wb").write(b"x")
            assert W.get_storage_stats()["file_count"] == 3, "過 60 秒重算"
    finally:
        W._storage_cache.clear()
        W._storage_cache.update(saved)
        shutil.rmtree(d)


# ---------- 前端（node 執行 console.html 裡的函式） ----------
def test_coop_dev_rows_sort_age_and_old_format():
    now = 1796928244
    js = ("const DEV_NAME = {ipad: 'iPad', main16pm: '主手機', iphone8: 'iPhone 8', iphone7: 'iPhone 7'};\n"
          "const esc = x => String(x).replace(/[&<>\"]/g, ch => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '\"': '&quot;'}[ch]));\n"
          + _js_const("const COOP_STALE") + "\n" + _js_func("coopDevRows") + "\n" + _js_func("coopDevHtml") + "\n"
          + f"const now = {now};\n"
          + "const neu = {devs: {iphone8: '房主找房間', iphone7: '等房主', main16pm: '戰鬥中<b>', ipad: '結算'},"
          + " meta: {iphone8: {p: 1, t: now - 2, state: 'lobby'}, iphone7: {p: 3, t: now - 75, state: 'wait'}, main16pm: {p: 2, t: now - 5}, ipad: {p: null, t: now - 1}}};\n"
          + "const old = {devs: {iphone7: 'A', ipad: 'B', iphone8: 'C'}};\n"
          + "const out = {neu: coopDevRows(neu, now).map(r => [r.d, r.p, r.age, r.stale]), old: coopDevRows(old, now).map(r => [r.d, r.p, r.age, r.stale]),"
          + " html: coopDevHtml(coopDevRows(neu, now)), none: coopDevRows({}, now).length, bad: coopDevRows({devs: {ipad: 'x'}, meta: 'oops'}, now).length};\n"
          + "console.log(JSON.stringify(out));")
    r = _node(js)
    if r is None:
        return
    assert r["neu"] == [["iphone8", 1, 2, False], ["main16pm", 2, 5, False], ["iphone7", 3, 75, True], ["ipad", None, 1, False]], r["neu"]
    assert r["old"] == [["iphone7", None, None, False], ["ipad", None, None, False], ["iphone8", None, None, False]], r["old"]   # 舊格式照原順序
    assert "1P" in r["html"] and "無回應 75 秒" in r["html"] and "戰鬥中&lt;b&gt;" in r["html"] and "<b>戰鬥中" not in r["html"], r["html"]
    assert r["none"] == 0 and r["bad"] == 1


def test_dev_link_chip_states():
    js = (_js_func("devLink") + "\n"
          + "const st = {link: {iphone8: 'usb', main16pm: 'wifi', ipad: '', iphone7: ''}, in_use: {ipad: '活動冒險'}};\n"
          + "const out = ['iphone8', 'main16pm', 'ipad', 'iphone7'].map(d => devLink(st, d));\n"
          + "out.push(devLink({usb: {iphone7: false}, usb_error: '找不到 idevice_id'}, 'iphone7'));\n"
          + "out.push(devLink({usb: {iphone7: true}}, 'iphone7'));\n"            # 舊後端沒有 link：用 usb
          + "out.push(devLink({usb: {iphone7: false}}, 'iphone7'));\n"
          + "console.log(JSON.stringify(out));")
    r = _node(js)
    if r is None:
        return
    usb8, wifi, held, none7, err, old_usb, old_none = r
    assert usb8["on"] and usb8["tag"] == ""
    assert wifi["on"] and wifi["tag"] == "Wi-Fi"
    assert not held["on"] and held["tag"] == "", "有任務拿著這台就不標沒接（不會同時出現「活動冒險中」和「沒接」）"
    assert none7["tag"] == "沒接"
    assert err["tag"] == "" and "idevice_id" in err["tip"], "偵測工具壞了不能把每台都標沒接"
    assert old_usb["on"] and old_none["tag"] == "沒接"


def test_log_line_and_age_text():
    js = (_js_const("const LOG_DEV") + "\n" + _js_func("logLine") + "\n" + _js_func("ago") + "\n" + _js_func("logAgeText") + "\n"
          + "const n = Date.now() / 1000;\n"
          + "console.log(JSON.stringify([\n"
          + " logLine('[2026-12-11 02:43:53] [main16pm] -> tap (0.500, 0.663) 募集名單：還沒有房間，重新搜尋'),\n"
          + " logLine('[2026-12-11 02:42:50] [main16pm] -> drag (0.500,0.450)->(0.857,0.523) 440ms 發射：第 3 顆 智慧戰術［clear_balance］：BOSS 戰（反射）細節'),\n"
          + " logLine('2026-10-31 [18:10:29] [Run 3 Aborted] Could not navigate'),\n"
          + " logLine('[2026-12-11 02:44:04] ===== 活動冒險結束 ====='),\n"
          + " logAgeText({t: n - 5, live: true}), logAgeText({t: n - 5, live: false}), logAgeText({t: n - 41 * 86400, live: true}), logAgeText({})]));")
    r = _node(js)
    if r is None:
        return
    assert r[0] == "02:43:53 [主手機] 點：募集名單：還沒有房間，重新搜尋", r[0]
    assert r[1] == "02:42:50 [主手機] 發射：第 3 顆 智慧戰術", r[1]
    assert r[2] == "18:10:29 [Run 3 Aborted] Could not navigate", r[2]
    assert r[3] == "02:44:04 ===== 活動冒險結束 =====", r[3]
    assert r[4] == "5 秒前" and r[5] == "上次 5 秒前" and r[6] == "上次 41 天前" and r[7] == "", r[4:]


def test_review_rows_and_note_summary():
    js = (_js_func("reviewRows") + "\n" + _js_func("noteSummary") + "\n"
          + "console.log(JSON.stringify([reviewRows(['94 發（24 次戰鬥）：—', '—', '', '下一批要處理：樣本不足']), reviewRows(null),"
          + " noteSummary('2026-12-09 第一則 2026-12-10 第二則'), noteSummary('沒有日期的備註'), noteSummary('')]));")
    r = _node(js)
    if r is None:
        return
    assert r[0] == ["94 發（24 次戰鬥）", "下一批要處理：樣本不足"], r[0]
    assert r[1] == [] and r[2] == "2 則・最新 2026-12-10" and r[3] == "1 則" and r[4] == "", r


def test_html_static_rules():
    css = HTML[HTML.index("<style>"):HTML.index("</style>")]
    assert ".ev-row small { font-size: 12px; white-space: nowrap" not in css, ".ev-row small 不能 nowrap（grid auto 欄會撐爆）"
    assert ".card h3 small { font-weight: 400; font-size: 11.5px; min-width: 0;" in css
    assert "細節在 farm.log" not in HTML
    assert 'data-log="event"' in HTML and 'data-log="auto"' in HTML and 'id="bdLog"' not in HTML
    assert 'id="evGuideSrc" hidden>i</span>' in HTML and 'class="muted" id="evGuideSrc"' not in HTML, "攻略來源路徑不放標題列"
    assert '<details class="card fold" id="evNoteCard" hidden>' in HTML, "關卡備註預設收合"
    assert "/api/telemetry?log=" in HTML and "tel.recent_logs" not in HTML, "日誌列讀 logbar，不讀舊 telemetry.json"
    assert "'待機' : '進場中'" in HTML, "farm_event IDLE 顯示待機"
    for nid in ("evSSNote", "evTogNote", "evAccNote", "routeNote"):     # 玩家看的字一行就好，細節在 title
        assert len(HTML[HTML.index(f"$('{nid}').textContent ="):].split("\n", 1)[0]) < 200, nid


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
