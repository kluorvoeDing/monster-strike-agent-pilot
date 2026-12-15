"""
指揮艙「清理暫存」（POST /api/purge_captures）不准刪 .debug_captures/shots/（出手截圖＋shots.jsonl／runs.jsonl，
board_v4 重訓與離線重播唯一的來源），也不刪隊伍頭像、目前畫面三張、.json／.jsonl；其餘子資料夾的圖片影片照清。
另外：bond 舊圖會被 ms/core/capture_retention 轉成 .jpg，「需要你看一下」找失敗截圖（_capture_near）與 /api/capture.png 要吃 .jpg。

只用 MS_CONSOLE_DATA 指到的暫存資料夾、只開 8791～8799 的測試埠（絕不碰 8765），不碰手機。

  python3 tools/test_purge_captures.py
"""
import atexit
import http.client
import json
import os
import shutil
import sys
import tempfile
import threading
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
TMPROOT = tempfile.mkdtemp(prefix="ms_console_purge_all_")     # 這支測試的暫存都放這底下，跑完整個刪掉
atexit.register(shutil.rmtree, TMPROOT, True)
tempfile.tempdir = TMPROOT
DATA = tempfile.mkdtemp(prefix="ms_console_purge_")
os.environ["MS_CONSOLE_DATA"] = DATA                 # 一定要在 import web_console 之前
import web_console as W  # noqa: E402
from http.server import ThreadingHTTPServer  # noqa: E402
from PIL import Image  # noqa: E402

from ms.core import capture_retention as CR  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("ok  " if cond else "FAIL"), name, detail)
    if not cond:
        FAILS.append(name)


REAL = os.path.realpath(os.path.join(ROOT, ".debug_captures"))
CAP = W.CAPTURES_DIR
if not (os.path.realpath(CAP).startswith(os.path.realpath(DATA)) and not os.path.realpath(CAP).startswith(REAL)):
    print("沒隔離（CAPTURES_DIR 不在暫存資料夾），不跑：", CAP)
    sys.exit(2)


def put(rel, data=b"x"):
    p = os.path.join(CAP, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(data)
    return p


KEEP = ["latest_board.png", "current_team_check.png", "deploy_373.png", "avatars/1.png", "nav_stuck.json",
        "shots/shots.jsonl", "shots/runs.jsonl", "shots/gauge_tune_iphone8.json",
        "shots/iphone8/20261211-020723_001_before.jpg", "shots/iphone8/20261211-020723_001_after.jpg",
        "shots/ipad/20261211-101139_003_before.png", "shots/main16pm/deep/x.mp4",
        "fight/notes.jsonl",
        # capture_retention 的受保護清單（測試裡換成固定的一份）：bond/<裝置>/ 同 stem 的 png、jpg 都留
        "bond/iphone8/1210-002024_coop_room_list.png", "bond/iphone8/1210-002024_coop_room_list.jpg",
        "bond/ipad/1208-121031_stop.png",
        "bond/iphone8/now.png"]                       # 各裝置目前畫面（說明寫「不刪目前畫面」）
PROTECTED = {("iphone8", "1210-002024_coop_room_list"), ("ipad", "1208-121031_stop")}
GONE = ["stray.png", "old.tmp", "bond/iphone8/1210-030658_stop.png", "bond/iphone8/1210-030700_unknown.jpg",
        "bond/iphone8/fast.png", "fight/a.mp4", "fight/b.mov", "event/iphone8_board.png",
        "fight/shots/nested.png",          # 只有最上層的 shots/ 受保護；別的資料夾裡叫 shots 的照清
        "bond/ipad/1210-002024_coop_room_list.png",      # 受保護的是 iphone8 那張，別台同名照清
        "fight/iphone8/1210-002024_coop_room_list.png"]  # 只認 bond/<裝置>/ 這一層
for rel in KEEP + GONE:
    put(rel)


def serve():
    for port in range(8791, 8800):
        assert port != 8765
        try:
            return ThreadingHTTPServer(("127.0.0.1", port), W.ConsoleHandler)
        except OSError:
            continue
    raise SystemExit("8791～8799 都被占用，不跑（不用別的埠）")


srv = serve()
port = srv.server_address[1]
check("測試埠在 8791～8799、不是 8765", 8791 <= port <= 8799 and port != 8765, port)
th = threading.Thread(target=srv.serve_forever, daemon=True)
th.start()


def req(method, path, body=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
    c.request(method, path, json.dumps(body or {}).encode("utf-8") if method == "POST" else None,
              {"Content-Type": "application/json"})
    r = c.getresponse()
    out = (r.status, r.getheader("Content-Type"), r.read())
    c.close()
    return out


try:
    # ---- 真的 protected_keys、但 repo 沒有 HUD 清單（審查重現：副本沒有 ml_work）：拒絕執行、一個都不刪
    norepo = tempfile.mkdtemp(prefix="ms_console_norepo_")
    with open(os.path.join(norepo, "x.py"), "w") as f:
        f.write("# .debug_captures/bond/iphone8/1210-002024_coop_room_list.png\n")
    with patch.object(W, "BASE_DIR", norepo):
        st, _, body = req("POST", "/api/purge_captures")
    res = json.loads(body.decode("utf-8"))
    check("HUD 清單不在：回 ok=false", st == 200 and res.get("ok") is False and "manifest" in res.get("msg", ""), res)
    check("HUD 清單不在：一個檔都沒刪", all(os.path.exists(os.path.join(CAP, r)) for r in KEEP + GONE))

    # ---- 受保護清單讀不到：整個清理拒絕執行、一個都不刪、回錯誤
    with patch.object(CR, "protected_keys", side_effect=PermissionError("讀不到 manifest")):
        st, _, body = req("POST", "/api/purge_captures")
    res = json.loads(body.decode("utf-8"))
    check("保護清單讀不到：回 ok=false 和原因", st == 200 and res.get("ok") is False and "讀不到" in res.get("msg", ""), res)
    check("保護清單讀不到：一個檔都沒刪", all(os.path.exists(os.path.join(CAP, r)) for r in KEEP + GONE))

    seen = []

    def fake_keys(repo=None):
        seen.append(repo)
        return set(PROTECTED)
    with patch.object(CR, "protected_keys", fake_keys):
        st, _, body = req("POST", "/api/purge_captures")
    res = json.loads(body.decode("utf-8"))
    check("清理回 200、ok 和剩下的檔案統計", st == 200 and res.get("ok") is True and "file_count" in res, res)
    check("用 capture_retention 的 protected_keys（掃程式所在的 repo）", seen == [W.BASE_DIR], seen)
    left_keep = [r for r in KEEP if not os.path.exists(os.path.join(CAP, r))]
    check("shots/ 整個子樹（圖片、jsonl、更深的影片）＋bond 受保護檔＋頭像＋目前畫面＋紀錄都還在", not left_keep, left_keep)
    still = [r for r in GONE if os.path.exists(os.path.join(CAP, r))]
    check("其他資料夾的圖片／影片／tmp 都清掉", not still, still)

    # ---- bond 舊圖轉成 .jpg 後：失敗截圖找得到、/api/capture.png 送得出 JPEG
    bond = tempfile.mkdtemp(prefix="ms_console_bond_")
    os.makedirs(os.path.join(bond, "iphone8"))
    Image.new("RGB", (20, 20), (200, 0, 0)).save(os.path.join(bond, "iphone8", "1210-030658_stop.jpg"), "JPEG")
    Image.new("RGB", (20, 20)).save(os.path.join(bond, "iphone8", "1210-030710_unknown.png"))
    Image.new("RGB", (20, 20)).save(os.path.join(bond, "iphone8", "1210-030711_unknown.png"))
    Image.new("RGB", (20, 20)).save(os.path.join(bond, "iphone8", "1210-030711_unknown.jpg"))
    with patch.object(W, "BOND_SHOT_DIR", bond):
        check("_capture_near 找得到轉好的 .jpg", W._capture_near("iphone8", "2026-12-10 03:07:00") == "1210-030658_stop.jpg",
              W._capture_near("iphone8", "2026-12-10 03:07:00"))
        check("同一秒 png、jpg 都在先拿 png", W._capture_near("iphone8", "2026-12-10 03:07:11") == "1210-030711_unknown.png")
        real_ls = os.listdir
        for order in (sorted, lambda x: sorted(x, reverse=True)):
            with patch.object(W.os, "listdir", lambda d, o=order: o(real_ls(d))):
                got = W._capture_near("iphone8", "2026-12-10 03:07:11")
            check(f"png 優先不看 listdir 順序（{'正' if order is sorted else '反'}序）", got == "1210-030711_unknown.png", got)
        st, ct, data = req("GET", "/api/capture.png?dev=iphone8&f=1210-030658_stop.jpg")
        check("/api/capture.png 送 .jpg、Content-Type 是 image/jpeg", st == 200 and ct == "image/jpeg" and data[:2] == b"\xff\xd8", (st, ct))
        st, ct, _ = req("GET", "/api/capture.png?dev=iphone8&f=1210-030710_unknown.png")
        check("/api/capture.png 送 .png 照舊", st == 200 and ct == "image/png", (st, ct))
        for bad in ("now.png", "../../etc/passwd", "1210-030658_stop.gif", "1210-030658_stop.jpg.tmp"):
            st, _, _ = req("GET", "/api/capture.png?dev=iphone8&f=" + bad)
            check(f"/api/capture.png 不送 {bad}", st == 404, st)
finally:
    srv.shutdown()
    srv.server_close()

# ---- 按鈕：App 不支援 confirm()，4 秒內按兩下；第一下說明會刪什麼、不刪什麼
html = open(os.path.join(ROOT, "console.html"), encoding="utf-8").read()
fn = html[html.index("async function purge()"):html.index("/* ====", html.index("async function purge()"))]
hint = html[html.index("const PURGE_HINT = "):html.index("\n", html.index("const PURGE_HINT = "))]
check("purge() 第一下只說明、不送出（4 秒內再按才清）", "purgeArmed" in fn and "return;" in fn and fn.index("return;") < fn.index("/api/purge_captures"), fn)
check("說明寫了不刪 shots/ 與 jsonl、受保護截圖、now.png，會刪 bond",
      all(w in hint for w in ("不刪", "shots/", "shots.jsonl", "runs.jsonl", "bond", "受保護", "now.png")), hint)
check("清理失敗（ok=false）時顯示原因、不顯示剩幾個檔", "d.ok === false" in fn and fn.index("d.ok === false") < fn.index("剩 ${d.file_count}"), fn)

print(f"\n{'全部通過' if not FAILS else '失敗：' + '、'.join(FAILS)}")
sys.exit(1 if FAILS else 0)
