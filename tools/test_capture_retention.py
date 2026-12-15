"""
.debug_captures/bond 截圖保留（ms/core/capture_retention.py）的離線測試。只在暫存資料夾假造 bond 目錄，不碰真的 .debug_captures、
不碰手機。

  上限：超過才從最舊的刪、刪到上限以下就停；沒超過一張都不刪
  最近不動：RECENT 時窗內的 PNG 不轉不刪（就算整個目錄超過上限）
  先轉後刪：舊 PNG 先轉 JPG（mtime 保留、內容像原圖）；這輪還有沒輪到的舊 PNG 就不刪
  受保護：repo 點名的（假 repo 裡的 .py／README）不轉不刪；now.png／gauge/ 子資料夾不碰
  鎖：別的程序拿著鎖就整輪跳過；鎖放掉後可以做
  錯誤不外拋：壞 PNG 只記錯、其他照做；kick()／Device.keep() 遇到任何錯都不丟例外；kick 節流

  python3 tools/test_capture_retention.py
"""
import atexit
import json
import os
import shutil
import sys
import tempfile
import threading
import time
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from PIL import Image  # noqa: E402

from ms.core import capture_retention as CR  # noqa: E402

FAILS = []
REAL = os.path.realpath(os.path.join(ROOT, ".debug_captures"))
TMPROOT = tempfile.mkdtemp(prefix="ms_retention_all_")      # 這支測試所有暫存都放這底下，跑完整個刪掉
tempfile.tempdir = TMPROOT
atexit.register(shutil.rmtree, TMPROOT, True)
H = 3600
NOW = time.time()


def check(name, cond, detail=""):
    print(("ok  " if cond else "FAIL"), name, detail)
    if not cond:
        FAILS.append(name)


def fake_root():
    d = tempfile.mkdtemp(prefix="ms_retention_")
    assert not os.path.realpath(d).startswith(REAL), "暫存資料夾不能在 .debug_captures 底下"
    return os.path.join(d, "bond")


def png(root, dev, stem, age_h, kb=None, seed=0):
    """假截圖：雜訊 PNG（壓不小，像真的截圖），mtime＝NOW − age_h 小時。"""
    import random
    d = os.path.join(root, dev)
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, stem + ".png")
    rnd = random.Random(hash((dev, stem, seed)))
    w = 120
    im = Image.new("RGB", (w, w))
    im.putdata([(rnd.randrange(256), rnd.randrange(256), rnd.randrange(256)) for _ in range(w * w)])
    im.save(p)
    t = NOW - age_h * H
    os.utime(p, (t, t))
    return p


def mb(n_bytes):
    return n_bytes / 1024 / 1024


def no_protect():
    return set()


# ---------------------------------------------------------------- 1. 先轉後刪、mtime 保留、最近不動、非候選不碰
r = fake_root()
old = [png(r, "iphone8", f"1210-0{i}0000_coop_unknown", 48 - i) for i in range(5)]      # 44～48 小時前
recent = png(r, "iphone8", "1215-120000_stop", 1)                                          # 1 小時前
now_png = png(r, "iphone8", "now", 100)                                                    # 工作檔（舊也不碰）
odd = png(r, "iphone8", "team_swipe_x", 100)                                               # 檔名不合（不碰）
gdir = os.path.join(r, "iphone8", "gauge")
os.makedirs(gdir)
gauge = os.path.join(gdir, "20261210-000000-000_1_ok.png")
Image.new("RGB", (10, 10)).save(gauge)
os.utime(gauge, (NOW - 100 * H, NOW - 100 * H))
deep = os.path.join(gdir, "1210-000000_unknown.png")          # 子資料夾裡就算檔名合也不碰（只管 <裝置>/ 這一層）
Image.new("RGB", (10, 10)).save(deep)
os.utime(deep, (NOW - 100 * H, NOW - 100 * H))
mt = {p: os.path.getmtime(p) for p in old}
res = CR.sweep(r, cap_mb=100, recent_hours=6, protected=set(), now=NOW)
check("轉了 5 張舊 PNG、沒刪", res["converted"] == 5 and res["deleted"] == 0 and not res["errors"], res)
check("舊 PNG 不在了、同名 JPG 在", all(not os.path.exists(p) and os.path.exists(p[:-4] + ".jpg") for p in old))
check("JPG 是真的 JPEG、尺寸一樣", all(Image.open(p[:-4] + ".jpg").format == "JPEG" and Image.open(p[:-4] + ".jpg").size == (120, 120) for p in old))
check("JPG 保留原本的 mtime", all(abs(os.path.getmtime(p[:-4] + ".jpg") - mt[p]) < 1e-3 for p in old))
check("最近的 PNG 不動", os.path.exists(recent) and not os.path.exists(recent[:-4] + ".jpg"))
check("now.png、檔名不合的、gauge/ 子資料夾都不碰",
      os.path.exists(now_png) and os.path.exists(odd) and os.path.exists(gauge) and not os.path.exists(gauge[:-4] + ".jpg")
      and os.path.exists(deep) and not os.path.exists(deep[:-4] + ".jpg"))
check("沒留下暫存檔", not [f for f in os.listdir(os.path.join(r, "iphone8")) if f.startswith(CR.TMP_PREFIX)])

# ---------------------------------------------------------------- 2. 上限：超過才從最舊刪，刪到上限以下就停
r = fake_root()
for i in range(10):
    png(r, "ipad", f"1210-0{i}0000_unknown", 100 - i)
total0, _ = CR.scan(r)
res = CR.sweep(r, cap_mb=100, recent_hours=6, protected=set(), now=NOW)        # 先全轉；上限很大不刪
total1, cands = CR.scan(r)
check("沒超過上限一張都不刪", res["deleted"] == 0 and len(cands) == 10, res)
sizes = sorted((c["mtime"], c["size"], c["path"]) for c in cands)
cap_bytes = total1 - sizes[0][1] - sizes[1][1] - sizes[2][1] // 2                 # 要刪掉最舊的 3 張才會 ≤ 上限
res = CR.sweep(r, cap_mb=mb(cap_bytes), recent_hours=6, protected=set(), now=NOW)
left = {c["path"] for c in CR.scan(r)[1]}
check("刪最舊 3 張剛好到上限以下", res["deleted"] == 3 and {s[2] for s in sizes[:3]}.isdisjoint(left)
      and {s[2] for s in sizes[3:]} <= left, res)
check("刪完 ≤ 上限", CR.scan(r)[0] <= cap_bytes)

# ---------------------------------------------------------------- 3. 最近的就超過上限：不刪最近的，只回報 over_cap
r = fake_root()
rec = [png(r, "main16pm", f"1215-1{i}0000_coop_unknown", 0.5 + i * 0.1) for i in range(4)]
o = png(r, "main16pm", "1214-000000_unknown", 30)
res = CR.sweep(r, cap_mb=0.001, recent_hours=6, protected=set(), now=NOW)
check("最近的 4 張都還在（PNG）", all(os.path.exists(p) for p in rec), res)
check("舊的那張先轉再刪", res["converted"] == 1 and res["deleted"] == 1 and not os.path.exists(o[:-4] + ".jpg"), res)
check("回報仍超過上限", res["over_cap"] is True)

# ---------------------------------------------------------------- 4. 先轉後刪：這輪還有沒輪到的舊 PNG 就不刪
r = fake_root()
olds = [png(r, "iphone7", f"1209-0{i}0000_stop", 200 - i) for i in range(6)]
res = CR.sweep(r, cap_mb=0.001, recent_hours=6, protected=set(), now=NOW, max_convert=2)
check("每輪最多轉 2 張、還有 4 張沒轉、這輪不刪", res["converted"] == 2 and res["backlog"] == 4 and res["deleted"] == 0, res)
check("轉的是最舊的 2 張", all(os.path.exists(p[:-4] + ".jpg") for p in olds[:2]) and all(os.path.exists(p) for p in olds[2:]))
res = CR.sweep(r, cap_mb=0.001, recent_hours=6, protected=set(), now=NOW)                 # 不限張數：全轉完才刪
check("全轉完才刪、刪到 0", res["converted"] == 4 and res["backlog"] == 0 and res["deleted"] == 6, res)

# ---------------------------------------------------------------- 5. 受保護：repo 點名的不轉不刪
r = fake_root()
repo = tempfile.mkdtemp(prefix="ms_retention_repo_")          # 假 repo（只放會點名 bond 圖的文字檔）
os.makedirs(os.path.join(repo, "tools", "fixtures", "x"))
with open(os.path.join(repo, "tools", "test_fake.py"), "w") as f:
    f.write("# 真實畫面：.debug_captures/bond/iphone8/1210-030658_stop.png\n")
with open(os.path.join(repo, "tools", "fixtures", "x", "README.md"), "w") as f:
    f.write("來源 `.debug_captures/bond/ipad/1208-121031_stop.png`\n")
os.makedirs(os.path.join(repo, "ml_work", "hud"))
with open(os.path.join(repo, "ml_work", "hud", "manifest.jsonl"), "w") as f:
    f.write('{"frame": ".debug_captures/bond/main16pm/1210-002024_coop_room_list.png"}\n')
with open(os.path.join(repo, "ml_work", "other.json"), "w") as f:         # ml_work 其他檔不算（frames.jsonl 等於全部）
    f.write('{"src": ".debug_captures/bond/iphone7/1210-000000_unknown.png"}\n')
keys = CR.protected_keys(repo)
check("protected_keys 收到 .py、fixture README、HUD 清單；不收 ml_work 其他檔",
      keys == {("iphone8", "1210-030658_stop"), ("ipad", "1208-121031_stop"), ("main16pm", "1210-002024_coop_room_list")}, keys)
prot = [png(r, "iphone8", "1210-030658_stop", 200), png(r, "ipad", "1208-121031_stop", 300),
        png(r, "main16pm", "1210-002024_coop_room_list", 250)]
free = png(r, "iphone7", "1210-000000_unknown", 250)
res = CR.sweep(r, cap_mb=0.001, recent_hours=6, now=NOW, repo=repo)          # protected=None → 現場掃假 repo
check("受保護的 3 張 PNG 原封不動", all(os.path.exists(p) and not os.path.exists(p[:-4] + ".jpg") for p in prot), res)
check("沒保護的照轉照刪", not os.path.exists(free) and not os.path.exists(free[:-4] + ".jpg") and res["deleted"] == 1, res)
# 已經是 JPG 的受保護檔也不刪
pj = os.path.join(r, "iphone8", "1211-051410_coop_no_target.jpg")
Image.new("RGB", (50, 50)).save(pj, "JPEG")
os.utime(pj, (NOW - 500 * H, NOW - 500 * H))
res = CR.sweep(r, cap_mb=0.001, recent_hours=6, protected={("iphone8", "1211-051410_coop_no_target")}, now=NOW)
check("受保護的 JPG 也不刪", os.path.exists(pj), res)

# ---------------------------------------------------------------- 6. 鎖：別人拿著就整輪跳過
r = fake_root()
lp = png(r, "iphone8", "1210-010101_unknown", 100)
with CR._Lock(r) as held:
    check("拿到鎖", held.acquired)
    res = CR.sweep(r, cap_mb=0.001, recent_hours=6, protected=set(), now=NOW)
    check("別人拿著鎖：跳過、檔案不動", res == {"skipped": "locked"} and os.path.exists(lp), res)
    out = {}
    th = threading.Thread(target=lambda: out.update(CR.sweep(r, cap_mb=0.001, recent_hours=6, protected=set(), now=NOW)))
    th.start()
    th.join(10)
    check("別的執行緒也拿不到（flock 每次開新 fd）", out == {"skipped": "locked"}, out)
res = CR.sweep(r, cap_mb=0.001, recent_hours=6, protected=set(), now=NOW)
check("鎖放掉後可以做", res.get("converted") == 1 and res.get("deleted") == 1, res)

# ---------------------------------------------------------------- 7. 錯誤不外拋
r = fake_root()
bad = os.path.join(r, "iphone8", "1209-000000_unknown.png")
os.makedirs(os.path.dirname(bad))
with open(bad, "wb") as f:
    f.write(b"not a png")
os.utime(bad, (NOW - 300 * H, NOW - 300 * H))
good = png(r, "iphone8", "1209-010000_unknown", 200)
res = CR.sweep(r, cap_mb=100, recent_hours=6, protected=set(), now=NOW)
check("壞 PNG 只記錯、好的照轉", len(res["errors"]) == 1 and res["converted"] == 1 and os.path.exists(good[:-4] + ".jpg"), res)
check("壞 PNG 沒被刪（沒超過上限）", os.path.exists(bad))
check("轉失敗沒留下暫存檔／半張 JPG", not os.path.exists(bad[:-4] + ".jpg")
      and not [f for f in os.listdir(os.path.dirname(bad)) if f.startswith(CR.TMP_PREFIX)])
tmpf = os.path.join(r, "iphone8", CR.TMP_PREFIX + "x.jpg" + CR.TMP_SUFFIX)
open(tmpf, "w").close()
res = CR.sweep(r, cap_mb=100, recent_hours=6, protected=set(), now=NOW)
check("上一輪中斷的暫存檔下一輪清掉", res["tmp_cleaned"] == 1 and not os.path.exists(tmpf), res)
# 背景：protected_keys 炸掉 → 整輪不做、不外拋、寫日誌
r = fake_root()
keepme = png(r, "iphone8", "1209-020000_unknown", 200)
with patch.object(CR, "protected_keys", side_effect=PermissionError("讀不到")):
    try:
        CR._background(r)
        ok = True
    except Exception:  # noqa: BLE001
        ok = False
check("背景清理遇到例外不外拋", ok)
check("保護清單讀不到 → 整輪不做（寧可不清）", os.path.exists(keepme) and not os.path.exists(keepme[:-4] + ".jpg"))
logtxt = open(os.path.join(r, CR.LOG_NAME), encoding="utf-8").read()
check("錯誤寫進 .retention.log", "清理失敗" in logtxt and "PermissionError" in logtxt, logtxt)

# ---------------------------------------------------------------- 8. kick：節流、開關、絕不外拋
r = fake_root()
os.makedirs(r)
CR._last_kick.clear()
with patch.object(CR, "_background", lambda root: None):
    t1 = CR.kick(r)
    t2 = CR.kick(r)
    check("kick 第一次開執行緒、10 分鐘內第二次不開", t1 is not None and t2 is None)
    CR._last_kick.clear()
    with open(os.path.join(r, CR.STAMP_NAME), "w"):
        pass
    check("別的程序剛清過（stamp 新）也不開", CR.kick(r) is None)
    CR._last_kick.clear()
    os.utime(os.path.join(r, CR.STAMP_NAME), (NOW - 2 * CR.INTERVAL_S, NOW - 2 * CR.INTERVAL_S))
    check("stamp 舊了就開", CR.kick(r) is not None)
    CR._last_kick.clear()
    with patch.dict(os.environ, {"MS_CAPTURE_RETENTION": "off"}):
        check("MS_CAPTURE_RETENTION=off 不開", CR.kick(r) is None)
    # 測試隔離（MS_SHOTS_DIR／MS_LOCK_DIR）時真的 bond 目錄不開；暫存目錄照開（_background 已換成空函式，不會真的清）
    for k in ("MS_SHOTS_DIR", "MS_LOCK_DIR"):
        CR._last_kick.clear()
        with patch.dict(os.environ, {k: tempfile.mkdtemp()}):
            check(f"{k} 有設：真的 bond 目錄不開清理", CR.kick(CR.DEFAULT_ROOT) is None)
            CR._last_kick.clear()
            check(f"{k} 有設：暫存目錄照開", CR.kick(r) is not None)
    CR._last_kick.clear()
CR._last_kick.clear()
with patch.object(CR.threading, "Thread", side_effect=RuntimeError("can't start new thread")):
    try:
        check("開執行緒失敗也不外拋", CR.kick(r) is None)
    except Exception as e:  # noqa: BLE001
        check("開執行緒失敗也不外拋", False, repr(e))
# kick 真的跑一輪（背景、用假 repo 保護清單＝空）：舊 PNG 轉好
r = fake_root()
kp = png(r, "iphone8", "1209-030000_unknown", 200)
CR._last_kick.clear()
with patch.object(CR, "protected_keys", lambda repo=None: set()):
    th = CR.kick(r)
    th.join(30)
check("kick 背景跑完：舊 PNG 轉成 JPG、蓋了 stamp", os.path.exists(kp[:-4] + ".jpg") and os.path.exists(os.path.join(r, CR.STAMP_NAME)))

# ---------------------------------------------------------------- 9. Device.keep() 掛鉤：叫 kick（目錄用當下的 SHOT_DIR）、kick 炸了也不外拋
from ms.core import devices as D  # noqa: E402

r = fake_root()
os.makedirs(os.path.join(r, "iphone8"))
src = png(r, "iphone8", "now", 0)
saved = D.SHOT_DIR
D.SHOT_DIR = r
try:
    dev = D.Device.__new__(D.Device)
    dev.name, dev.last_png = "iphone8", src
    seen = []
    with patch.object(CR, "kick", lambda root, *a, **k: seen.append(root)):
        dst = dev.keep("unknown")
    check("keep() 照存圖並叫 kick(當下的 SHOT_DIR)", os.path.exists(dst) and seen == [r], seen)
    with patch.object(CR, "kick", side_effect=RuntimeError("boom")):
        try:
            dst2 = dev.keep("stop")
            check("kick 丟例外 keep() 也不外拋", os.path.exists(dst2))
        except Exception as e:  # noqa: BLE001
            check("kick 丟例外 keep() 也不外拋", False, repr(e))
finally:
    D.SHOT_DIR = saved

# ---------------------------------------------------------------- 10. dry-run 不寫任何檔
r = fake_root()
for i in range(3):
    png(r, "ipad", f"1209-0{i}0000_unknown", 100 + i)
png(r, "ipad", "1215-110000_unknown", 1)
before = sorted((dp, tuple(sorted(fn))) for dp, _, fn in os.walk(r))
rep = CR.dry_run(r, cap_mb=0.001, recent_hours=6, protected=set(), now=NOW, sample=2)
after = sorted((dp, tuple(sorted(fn))) for dp, _, fn in os.walk(r))
check("dry-run 不寫任何檔（連鎖檔、日誌都沒有）", before == after, after)
check("dry-run 數字：轉 3、最近 1、刪 3（上限極小）", rep["convert"] == 3 and rep["recent"] == 1 and rep["delete"] == 3, rep)
check("真實 .debug_captures 沒被這支測試用到", all(not os.path.realpath(p).startswith(REAL) for p in (r,)))

# ---------------------------------------------------------------- 11. 保護清單：讀不到就丟例外（不能默默少掉）
def fake_repo(manifest="ok"):
    rp = tempfile.mkdtemp(prefix="ms_retention_repo_")
    os.makedirs(os.path.join(rp, "tools"))
    with open(os.path.join(rp, "tools", "x.py"), "w") as f:
        f.write("# .debug_captures/bond/iphone8/1210-030658_stop.png\n")
    if manifest is not None:
        os.makedirs(os.path.join(rp, "ml_work", "hud"))
        with open(os.path.join(rp, "ml_work", "hud", "manifest.jsonl"), "w") as f:
            f.write({"ok": '{"frame": ".debug_captures/bond/iphone7/1209-131333_coop_battle.png"}\n',
                     "empty": "", "none": '{"frame": "tools/fixtures/a.png"}\n',
                     "cut": '{"frame": ".debug_captures/bond/iphone7/1209-131333_coop_battle.png"}\n{"frame": ".debug_c'}[manifest])
    return rp


def raises(fn, exc=Exception):
    try:
        fn()
        return False
    except exc:
        return True


check("HUD 清單在：收得到它的 bond 引用", ("iphone7", "1209-131333_coop_battle") in CR.protected_keys(fake_repo()))
check("HUD 清單不在 → 丟例外", raises(lambda: CR.protected_keys(fake_repo(None)), FileNotFoundError))
check("HUD 清單是空的 → 丟例外", raises(lambda: CR.protected_keys(fake_repo("empty")), ValueError))
check("HUD 清單讀不出任何 bond 引用 → 丟例外", raises(lambda: CR.protected_keys(fake_repo("none")), ValueError))
check("HUD 清單有寫到一半的行 → 丟例外", raises(lambda: CR.protected_keys(fake_repo("cut")), ValueError))
rp = fake_repo()
locked = os.path.join(rp, "tools", "locked")
os.makedirs(locked)
os.chmod(locked, 0)
try:
    check("資料夾讀不到（os.walk onerror）→ 丟例外", raises(lambda: CR.protected_keys(rp), PermissionError))
finally:
    os.chmod(locked, 0o755)
# 只寫檔名、沒寫路徑（fixture README 的寫法）：任何裝置同 stem 都保護
rp = fake_repo()
with open(os.path.join(rp, "tools", "README.md"), "w") as f:
    f.write("來源：`1211-020757_coop_team.png`；`20261211-020723_001_before.jpg` 是 shots 的不算\n")
keys = CR.protected_keys(rp)
check("只寫檔名的收成任何裝置", (CR.ANY_DEV, "1211-020757_coop_team") in keys and CR.is_protected("ipad", "1211-020757_coop_team.jpg", keys)
      and not any(k[1].startswith("1211-020723") for k in keys), sorted(keys))
# sweep 遇到 HUD 清單不在：整輪不做（丟給呼叫端），檔案原封不動
r = fake_root()
sp = png(r, "iphone7", "1209-131333_coop_battle", 300)
sp2 = png(r, "iphone7", "1209-131334_coop_battle", 300)
check("sweep：HUD 清單不在 → 丟例外", raises(lambda: CR.sweep(r, cap_mb=0.001, recent_hours=6, now=NOW, repo=fake_repo(None)), FileNotFoundError))
check("sweep：HUD 清單不在 → 一張都沒轉沒刪", os.path.exists(sp) and os.path.exists(sp2) and not os.path.exists(sp[:-4] + ".jpg"))
real_sweep = CR.sweep
with patch.object(CR, "sweep", lambda root, **k: real_sweep(root, repo=fake_repo(None), now=NOW, **k)):
    CR._background(r)
check("背景：HUD 清單不在 → 整輪不做、寫日誌", os.path.exists(sp) and os.path.exists(sp2)
      and "FileNotFoundError" in open(os.path.join(r, CR.LOG_NAME), encoding="utf-8").read())

# ---------------------------------------------------------------- 12. 正向：沒設 MS_SHOTS_DIR／MS_LOCK_DIR 時，真的 bond 目錄照開清理
CR._last_kick.clear()
with patch.dict(os.environ, {}), patch.object(CR, "_background", lambda root: None), \
        patch.object(CR.os.path, "getmtime", side_effect=OSError("no stamp")):
    os.environ.pop("MS_SHOTS_DIR", None)
    os.environ.pop("MS_LOCK_DIR", None)
    os.environ.pop("MS_CAPTURE_RETENTION", None)
    check("正式環境（沒設 MS_*）kick 真的 bond 目錄會開背景清理", CR.kick(CR.DEFAULT_ROOT) is not None)
CR._last_kick.clear()

# ---------------------------------------------------------------- 13. 轉不了的 PNG：留著記錯、不拿來刪；其他舊 JPG 照上限刪；大量失敗（PIL 壞了）才暫停刪
def old_jpg(root, dev, stem, age_h):
    d = os.path.join(root, dev)
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, stem + ".jpg")
    import random
    rnd = random.Random(stem)
    im = Image.new("RGB", (80, 80))
    im.putdata([(rnd.randrange(256), rnd.randrange(256), rnd.randrange(256)) for _ in range(6400)])
    im.save(p, "JPEG", quality=85)
    os.utime(p, (NOW - age_h * H, NOW - age_h * H))
    return p


r = fake_root()
jpgs = [old_jpg(r, "iphone8", f"1209-1{i:02d}000_unknown", 400 - i) for i in range(20)]
bad = os.path.join(r, "iphone8", "1209-000000_unknown.png")              # 0 位元組、比所有 JPG 都舊
open(bad, "wb").close()
os.utime(bad, (NOW - 900 * H, NOW - 900 * H))
total0 = CR.scan(r)[0]
cap_mb = mb(total0 * 0.3)
CR._last_kick.clear()
with patch.dict(os.environ, {"MS_BOND_CAP_MB": str(cap_mb)}), patch.object(CR, "protected_keys", lambda repo=None: set()):
    CR._background(r)                                                       # 走正式背景路徑（含寫日誌）
left = [p for p in jpgs if os.path.exists(p)]
shots_bytes = sum(os.path.getsize(p) for p in left) + (os.path.getsize(bad) if os.path.exists(bad) else 0)   # 不算清理後才寫的 .retention.log／stamp／lock
check("20 張舊 JPG＋1 張壞 PNG、上限 30%：刪到上限內", shots_bytes <= int(cap_mb * 1024 * 1024) and 0 < len(left) < 20,
      (shots_bytes, int(cap_mb * 1024 * 1024), len(left)))
check("刪的是最舊的 JPG", left == jpgs[20 - len(left):])
check("壞 PNG 本身留著、沒有 JPG", os.path.exists(bad) and not os.path.exists(bad[:-4] + ".jpg"))
logtxt = open(os.path.join(r, CR.LOG_NAME), encoding="utf-8").read()
check("壞 PNG 記進日誌", "1209-000000_unknown.png" in logtxt and "錯誤 1" in logtxt, logtxt)
res = CR.sweep(r, cap_mb=cap_mb * 0.5, recent_hours=6, protected=set(), now=NOW)
check("下一輪壞 PNG 已記成轉不了：不再試、不暫停、照刪 JPG", res["known_failed"] == 1 and res["convert_failed"] == 0 and not res["delete_held"]
      and res["deleted"] > 0 and os.path.exists(bad), res)
# 失敗 4 張（未達 5 張）：不暫停，JPG 照刪、失敗的 PNG 留著
r = fake_root()
js = [old_jpg(r, "ipad", f"1209-2{i:02d}000_unknown", 400 - i) for i in range(3)]
ps = [png(r, "ipad", f"1209-03{i:02d}00_unknown", 300 - i) for i in range(4)]
with patch.object(CR, "_encode_jpg", side_effect=OSError("壞了")):
    res = CR.sweep(r, cap_mb=0.001, recent_hours=6, protected=set(), now=NOW)
check("失敗 4 張（<5）：不暫停、JPG 照刪、失敗的 PNG 留著", not res["delete_held"] and res["deleted"] == 3
      and all(os.path.exists(p) for p in ps) and not any(os.path.exists(p) for p in js), res)
# 這輪新試的 6 張全部失敗（≥5 張且 >兩成）：這輪一張都不刪
r = fake_root()
js = [old_jpg(r, "ipad", f"1209-2{i:02d}000_unknown", 400 - i) for i in range(3)]
ps = [png(r, "ipad", f"1209-02{i:02d}00_unknown", 300 - i) for i in range(6)]
with patch.object(CR, "_encode_jpg", side_effect=ImportError("No module named PIL")):
    res = CR.sweep(r, cap_mb=0.001, recent_hours=6, protected=set(), now=NOW)
check("新試的 6 張全失敗：這輪一張都不刪", res["delete_held"] and res["deleted"] == 0
      and all(os.path.exists(p) for p in ps + js), res)

# ---------------------------------------------------------------- 14. 轉檔中原圖被改 → 放棄、PNG 留著、沒有 JPG／暫存檔
r = fake_root()
cp_ = png(r, "iphone8", "1209-030000_unknown", 300)
real_enc = CR._encode_jpg


def enc_and_touch(src):
    data = real_enc(src)
    os.utime(src, (NOW - 1, NOW - 1))         # 另一個程序剛好改了它
    return data
with patch.object(CR, "_encode_jpg", enc_and_touch):
    res = CR.sweep(r, cap_mb=100, recent_hours=6, protected=set(), now=NOW)
check("原圖轉檔中被改：記錯、不轉", res["converted"] == 0 and len(res["errors"]) == 1 and "原圖變了" in res["errors"][0], res)
check("原圖轉檔中被改：PNG 留著、沒有 JPG、沒暫存檔", os.path.exists(cp_) and not os.path.exists(cp_[:-4] + ".jpg")
      and not [f for f in os.listdir(os.path.dirname(cp_)) if f.startswith(CR.TMP_PREFIX)])

# ---------------------------------------------------------------- 15. 上次轉到一半（同 stem 的 png、jpg 都在）：jpg 不重複計、不重複刪
r = fake_root()
dp_ = png(r, "main16pm", "1209-040000_unknown", 300)
with open(dp_[:-4] + ".jpg", "wb") as f:
    f.write(b"\0" * 50000)                     # 上次留下的（可能是半張）
os.utime(dp_[:-4] + ".jpg", (NOW - 300 * H, NOW - 300 * H))
_, cands = CR.scan(r)
cl = CR.classify(cands, NOW, 6 * H, set())
check("同 stem 有 png 的 jpg 歸 dup_jpg，不進 old_jpg", len(cl["dup_jpg"]) == 1 and not cl["old_jpg"] and len(cl["convert"]) == 1)
res = CR.sweep(r, cap_mb=100, recent_hours=6, protected=set(), now=NOW)
check("轉好後的總量＝磁碟上的真實總量（舊 jpg 被蓋掉不重複算）", res["total_after"] == CR.scan(r)[0] and not res["errors"], res)
check("蓋掉的是真的 JPEG", Image.open(dp_[:-4] + ".jpg").format == "JPEG" and not os.path.exists(dp_))
r = fake_root()
dp_ = png(r, "main16pm", "1209-050000_unknown", 300)
with open(dp_[:-4] + ".jpg", "wb") as f:
    f.write(b"\0" * 50000)
os.utime(dp_[:-4] + ".jpg", (NOW - 300 * H, NOW - 300 * H))
res = CR.sweep(r, cap_mb=0.001, recent_hours=6, protected=set(), now=NOW)
check("超過上限：只刪一次、沒有刪不到的錯誤", res["deleted"] == 1 and not res["errors"] and CR.scan(r)[0] == 0, res)
rep_ = CR.dry_run(r, cap_mb=100, recent_hours=6, protected=set(), now=NOW)
check("dry-run 也不重複計（空目錄）", rep_["convert"] == 0 and rep_["total_mb"] == 0)

# ---------------------------------------------------------------- 16. 永久壞檔不會卡住上限、不會吃掉轉檔名額；PIL 整個壞了不轉不刪
def zero_png(root, dev, stem, age_h):
    p = os.path.join(root, dev, stem + ".png")
    os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, "wb").close()
    os.utime(p, (NOW - age_h * H, NOW - age_h * H))
    return p


r = fake_root()
big = [old_jpg(r, "iphone8", f"1208-0{i}0000_unknown", 600 - i) for i in range(4)]
pad = os.path.join(r, "iphone8", "1208-090000_unknown.jpg")          # 把舊 JPG 撐到約 4 MB
with open(pad, "wb") as f:
    f.write(os.urandom(4 * 1024 * 1024))
os.utime(pad, (NOW - 590 * H, NOW - 590 * H))
bads = [zero_png(r, "iphone8", f"1207-0{i}0000_unknown", 900 - i) for i in range(6)]
rounds = [CR.sweep(r, cap_mb=1, recent_hours=6, protected=set(), now=NOW + k) for k in range(3)]
check("6 張壞檔：第 1 輪新試全失敗 → 這輪暫停", rounds[0]["delete_held"] and rounds[0]["deleted"] == 0, rounds[0])
check("6 張壞檔：第 2 輪起已知失敗不算 → 上限生效", not rounds[1]["delete_held"] and rounds[1]["known_failed"] == 6
      and rounds[1]["deleted"] > 0 and not rounds[1]["over_cap"], rounds[1])
check("6 張壞檔：第 3 輪也不暫停、不再試", not rounds[2]["delete_held"] and rounds[2]["convert_failed"] == 0, rounds[2])
check("壞檔本身都留著、記在 .retention_failed.json",
      all(os.path.exists(p) for p in bads) and len(json.load(open(os.path.join(r, CR.FAILED_NAME)))) == 6)
check("記錄檔不在 bond/<裝置>/ 那一層（不會被當截圖）", not os.path.exists(os.path.join(r, "iphone8", CR.FAILED_NAME)))

# 150 張壞檔＋每輪 5 張新到期的好 PNG（背景名額 150）：好的照轉、backlog 不會一直長
r = fake_root()
for i in range(150):
    zero_png(r, "iphone7", f"1201-{i:06d}_unknown", 1000 - i * 0.01)
backlogs, conv = [], []
for k in range(4):
    goods = [png(r, "iphone7", f"121{k}-0{j}0000_unknown", 100 - k - j * 0.1) for j in range(5)]
    res = CR.sweep(r, cap_mb=100, recent_hours=6, protected=set(), now=NOW + k, max_convert=CR.MAX_CONVERT_BG)
    backlogs.append(res["backlog"])
    conv.append(all(os.path.exists(p[:-4] + ".jpg") for p in goods))
check("150 張壞檔：第 1 輪名額被壞檔吃掉，之後每輪新的好 PNG 都轉到", conv[1:] == [True, True, True], (conv, backlogs))
check("150 張壞檔：backlog 不會一直長（第 2 輪起 0）", backlogs[1:] == [0, 0, 0], backlogs)

# 已知失敗的檔變了（大小或 mtime）→ 馬上重試；記下來超過一天 → 再試一次（排在新檔後面）
r = fake_root()
zb = zero_png(r, "ipad", "1209-000000_unknown", 300)
CR.sweep(r, cap_mb=100, recent_hours=6, protected=set(), now=NOW)
res = CR.sweep(r, cap_mb=100, recent_hours=6, protected=set(), now=NOW + 60)
check("已知失敗：不再試", res["known_failed"] == 1 and not res["errors"], res)
res = CR.sweep(r, cap_mb=100, recent_hours=6, protected=set(), now=NOW + CR.FAIL_RETRY_S + 60)
check("超過一天：再試一次", res["known_failed"] == 0 and len(res["errors"]) == 1, res)
Image.new("RGB", (30, 30)).save(zb)                                   # 有人把它修好了（大小、mtime 都變）
os.utime(zb, (NOW - 300 * H, NOW - 300 * H))
res = CR.sweep(r, cap_mb=100, recent_hours=6, protected=set(), now=NOW + CR.FAIL_RETRY_S + 120)
check("檔案變了：馬上重試、轉好、紀錄清掉", res["converted"] == 1 and not os.path.exists(os.path.join(r, CR.FAILED_NAME)), res)
r = fake_root()
zg = zero_png(r, "ipad", "1209-000000_unknown", 300)
CR.sweep(r, cap_mb=100, recent_hours=6, protected=set(), now=NOW)
os.remove(zg)                                                          # 有人手動處理掉了
CR.sweep(r, cap_mb=100, recent_hours=6, protected=set(), now=NOW + 60)
check("檔案不在了：紀錄跟著拿掉", not os.path.exists(os.path.join(r, CR.FAILED_NAME)))
r = fake_root()
order = []
zero_png(r, "ipad", "1201-000000_unknown", 900)
CR.sweep(r, cap_mb=100, recent_hours=6, protected=set(), now=NOW)
g1 = png(r, "ipad", "1209-010000_unknown", 100)
with patch.object(CR, "convert_one", side_effect=lambda c: order.append(c["stem"]) or 10):
    CR.sweep(r, cap_mb=100, recent_hours=6, protected=set(), now=NOW + CR.FAIL_RETRY_S + 60, max_convert=1)
check("到期重試排在新檔後面（名額 1 給新檔）", order == ["1209-010000_unknown"], order)

# PIL 整個壞了（開頭試壓失敗）：一張都不試、不把好檔記成失敗、這輪不刪
r = fake_root()
okp = [png(r, "main16pm", f"1209-0{i}0000_unknown", 300 - i) for i in range(2)]
oj = old_jpg(r, "main16pm", "1208-000000_unknown", 500)
with patch.object(CR, "_probe_pil", lambda: "ImportError('No module named PIL')"), \
        patch.object(CR, "convert_one", side_effect=AssertionError("不該試")):
    res = CR.sweep(r, cap_mb=0.001, recent_hours=6, protected=set(), now=NOW)
check("PIL 壞了：不試、這輪不刪", res["delete_held"] and res["deleted"] == 0 and res["converted"] == 0
      and all(os.path.exists(p) for p in okp + [oj]) and "PIL" in res["errors"][0], res)
check("PIL 壞了：好檔沒被記成失敗", not os.path.exists(os.path.join(r, CR.FAILED_NAME)))
res = CR.sweep(r, cap_mb=0.001, recent_hours=6, protected=set(), now=NOW)
check("PIL 好了：下一輪照轉照刪", res["converted"] == 2 and res["deleted"] == 3, res)
check("真的 PIL 試壓會過", CR._probe_pil() is None)

print(f"\n{'全部通過' if not FAILS else '失敗：' + '、'.join(FAILS)}")
sys.exit(1 if FAILS else 0)
