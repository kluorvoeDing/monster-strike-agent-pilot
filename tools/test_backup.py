#!/usr/bin/env python3
"""每日備份 ms/core/backup.py（2026-12-22）。全部在暫存資料夾，不碰真的 backups/。

  python3 tools/test_backup.py
"""
import datetime
import io
import json
import os
import shutil
import sys
import tarfile
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
TMP = os.path.realpath(tempfile.mkdtemp(prefix="ms_backup_"))
os.environ["MS_CONSOLE_DATA"] = TMP            # 沒指定 dest 就不會寫進真的 backups/
from ms.core import backup as B  # noqa: E402

FAILS = []


def check(name, ok, info=""):
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f" -> {info}"))
    if not ok:
        FAILS.append(name)


def put(root, rel, text="{}"):
    p = os.path.join(root, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        f.write(text)
    return p


G = "games/monster-strike/"
WANT = [G + x for x in ("bond_ledger.json", "gacha_signin_ledger.json", "bond_config.json", "config.json", "orbs.json", "ranks.json",
                        "stages/a.json", "stages/sub/b.md", "teams/t.json")] + \
       ["msctl/" + x for x in ("msctl.py", "devlock.py", "accounts.json", "帳號清單.csv", "rename_plan.csv", "rename_plan.json", "sync_pending.json",
                               "current_account.txt", "current_account_iphonexs.txt", "src/touch.c", "src/ocr.swift", "src/touch.entitlements", "test/x.sh",
                               "build_gshot.sh", "rejailbreak.sh", "XS_HANDOFF.md")] + \
       ["auto-renew/renew.sh", "MSSwitch/Sources/main.swift", "MSSwitch/Resources/Info.plist", "MSSwitch/Resources/icon.png"]
NOT = [G + x for x in ("bond_status.json", "bond.log", "farm_bond.py", "stages/shot.png", "stages/m.onnx", "teams/x.jpg", "stages/.DS_Store",
                       "sub/x_ledger.json", "bond_ledger.json.bak")] + \
      ["msctl/msctl.log", "msctl/backups/old.py", "msctl/backups/old.sh", "msctl/data10.bin", "msctl/build/gshot", "msctl/test/fixtures/a.jpg", "auto-renew/backup/x.sh", "MSSwitch/build/a.deb", "外面.txt"]


def tree(name):
    r = os.path.join(TMP, name)
    for x in WANT + NOT:
        put(r, x, "{}" if x.endswith(".json") else f"內容 {x}")
    return r, os.path.join(r, "backups", "daily")


T = lambda d, h=12: datetime.datetime(2026, 12, d, h, tzinfo=B.TW)
LOG = []
names = lambda p: sorted(ti.name for ti in tarfile.open(p, "r:gz"))

r, dest = tree("a")
out = B.run_if_due(T(22), root=r, dest=dest, log=LOG.append)
check("做出今天那一份", out.get("path") == os.path.join(dest, "2026-12-22.tar.gz") and out.get("files") == len(WANT), (out, LOG))
check("內容正好是清單上的檔（不含截圖、模型、日誌、備份、清單外的）", names(out["path"]) == sorted(WANT + ["MANIFEST.json"]),
      set(names(out["path"])) ^ set(WANT + ["MANIFEST.json"]))
with tarfile.open(out["path"]) as t:
    check("檔案內容一樣（中文檔名也是）", all(t.extractfile(x).read() == open(os.path.join(r, x), "rb").read() for x in WANT))
check("資料夾 0700、檔案 0600、沒有留下暫存檔", os.stat(dest).st_mode & 0o777 == 0o700 and os.stat(out["path"]).st_mode & 0o777 == 0o600
      and os.listdir(dest) == ["2026-12-22.tar.gz"], os.listdir(dest))
check("成功寫一行日誌", len(LOG) == 1 and "完成" in LOG[0], LOG)
b0, n0 = open(out["path"], "rb").read(), len(LOG)
put(r, G + "bond_ledger.json", '{"新": 1}')
out2 = B.run_if_due(T(22, 23), root=r, dest=dest, log=LOG.append)
check("同一天已有：跳過、不蓋、不寫日誌", "skipped" in out2 and open(out["path"], "rb").read() == b0 and len(LOG) == n0, out2)
check("日期用台灣時間：UTC 12/22 16:30＝台灣 12/23",
      B.run_if_due(datetime.datetime(2026, 12, 22, 16, 30, tzinfo=datetime.timezone.utc), root=r, dest=dest, log=LOG.append)["path"].endswith("2026-12-23.tar.gz"))
check("沒給 log：寫 backups/backup.log", B.run_if_due(T(24), root=r, dest=dest)["ok"]
      and "完成 2026-12-24" in open(os.path.join(r, "backups", "backup.log"), encoding="utf-8").read())

# symlink
r, dest = tree("link")
out_dir = os.path.join(TMP, "outside")
put(out_dir, "secret.json", '{"秘密": 1}')
put(out_dir, "x.json", '{"秘密": 1}')
os.symlink(os.path.join(out_dir, "secret.json"), os.path.join(r, G + "link_ledger.json"))
os.symlink(out_dir, os.path.join(r, G + "stages/linkdir"))
shutil.rmtree(os.path.join(r, "MSSwitch"))
put(out_dir, "MSSwitch/Sources/evil.swift", "x")
os.symlink(os.path.join(out_dir, "MSSwitch"), os.path.join(r, "MSSwitch"))
os.mkfifo(os.path.join(r, G + "fifo_config.json"))
out = B.run_if_due(T(22), root=r, dest=dest, log=LOG.append)
check("不跟隨 symlink（檔案、資料夾、上層資料夾）、不讀 fifo", out["ok"] and names(out["path"]) == sorted([x for x in WANT if not x.startswith("MSSwitch")] + ["MANIFEST.json"]),
      out)

# 保留 30 份
r, dest = tree("keep")
for i in range(33):
    B.run_if_due(datetime.datetime(2026, 11, 1, 12, tzinfo=B.TW) + datetime.timedelta(days=i), root=r, dest=dest, log=LOG.append)
have = sorted(os.listdir(dest))
check("33 天後剩最新 30 份", len(have) == 30 and have[0] == "2026-11-04.tar.gz" and have[-1] == "2026-12-03.tar.gz", have[:2] + have[-1:])
mine = {"2026-01-01.tar.gz": b"not mine", "2026-01-02.tar.gz.bak": b"x", "x2026-01-03.tar.gz": b"x", "2026-1-4.tar.gz": b"x", "2026-13-45.tar.gz": b"x", "筆記.txt": b"x",
        ".2026-01-05.tar.gz.1-2.tmp": b"new tmp"}
for n, b in mine.items():
    open(os.path.join(dest, n), "wb").write(b)
with tarfile.open(os.path.join(dest, "2026-01-06.tar.gz"), "w:gz") as t:
    ti = tarfile.TarInfo("a.txt")
    ti.size = 1
    t.addfile(ti, io.BytesIO(b"a"))
os.mkdir(os.path.join(dest, "2026-01-07.tar.gz"))
os.symlink(os.path.join(dest, "2026-12-03.tar.gz"), os.path.join(dest, "2026-01-08.tar.gz"))
old_tmp = os.path.join(dest, ".2026-01-09.tar.gz.1-2.tmp")
open(old_tmp, "wb").write(b"x")
os.utime(old_tmp, (time.time() - 2 * 86400,) * 2)
B.run_if_due(T(4), root=r, dest=dest, log=LOG.append)
left = set(os.listdir(dest))
check("只刪自己做的：同名但不是自己做的、檔名不完全符合的、資料夾、symlink 都留著",
      set(mine) | {"2026-01-06.tar.gz", "2026-01-07.tar.gz", "2026-01-08.tar.gz"} <= left, left)
check("自己最舊的一份換掉、超過一天的暫存檔清掉", "2026-11-04.tar.gz" not in left and "2026-12-04.tar.gz" in left and os.path.basename(old_tmp) not in left)
for i in range(30):
    d_ = datetime.datetime(2027, 6, 1, 12, tzinfo=B.TW) + datetime.timedelta(days=i)
    B.run_if_due(d_, root=r, dest=dest, log=LOG.append)
check("電腦日期跑到未來過：今天剛做的那份不會被刪", B.run_if_due(T(5), root=r, dest=dest, log=LOG.append)["ok"] and "2026-12-05.tar.gz" in os.listdir(dest))

# 失敗
r, dest = tree("fail")
real, n0 = B.verify, len(LOG)
B.verify = lambda p: (_ for _ in ()).throw(ValueError("假的：核對失敗"))
out = B.run_if_due(T(22), root=r, dest=dest, log=LOG.append)
check("核對失敗：不算成功、沒有正式檔、沒有暫存檔、不丟例外、寫一行日誌", out["ok"] is False and os.listdir(dest) == [] and len(LOG) == n0 + 1 and "失敗" in LOG[-1], (out, LOG[n0:]))
B.verify = real
out = B.run_if_due(T(22), root=r, dest=dest, log=LOG.append)
check("剛失敗過：先不重試、不洗日誌", "剛失敗過" in out.get("skipped", "") and len(LOG) == n0 + 1, out)
check("手動執行（force）或過了 RETRY_S 會再試", B.run_if_due(T(22), root=r, dest=dest, log=LOG.append, force=True).get("files") == len(WANT))
p = os.path.join(dest, "2026-12-22.tar.gz")
check("verify 認得好的", B.verify(p) == len(WANT))
bad = os.path.join(TMP, "bad.tar.gz")
open(bad, "wb").write(open(p, "rb").read()[:-200])
with tarfile.open(p) as t, tarfile.open(os.path.join(TMP, "swap.tar.gz"), "w:gz") as w:
    for ti in t:
        b = t.extractfile(ti).read()
        if ti.name == "msctl/accounts.json":
            b = b"[]"
        ti.size = len(b)
        w.addfile(ti, io.BytesIO(b))
for n, f in (("截斷的", bad), ("內容被換掉的", os.path.join(TMP, "swap.tar.gz"))):
    try:
        B.verify(f)
        check(f"verify 擋下{n}", False)
    except Exception:
        check(f"verify 擋下{n}", True)
os.chmod(os.path.join(r, G + "orbs.json"), 0)
out = B.run_if_due(T(23), root=r, dest=dest, log=LOG.append)
check("有檔案讀不到：整份不算成功（不留缺檔的備份）", out["ok"] is False and "2026-12-23.tar.gz" not in os.listdir(dest), out)
os.chmod(os.path.join(r, G + "orbs.json"), 0o644)
B._failed.clear()
put(r, G + "orbs.json", '{"寫到一半')
os.unlink(os.path.join(r, "msctl/accounts.json"))
n0 = len(LOG)
out = B.run_if_due(T(24), root=r, dest=dest, log=LOG.append)
check("壞掉的 JSON 照原樣備份、缺 accounts.json：都寫進日誌", out["ok"] and any("orbs.json 不是完整" in x for x in LOG[n0:]) and any("缺 msctl/accounts.json" in x for x in LOG[n0:]), LOG[n0:])
out = B.run_if_due(T(22), root=os.path.join(TMP, "空的"), dest=os.path.join(TMP, "空的", "b", "d"), log=LOG.append)
check("不是專案資料夾：失敗、不建東西", out["ok"] is False and not os.path.exists(os.path.join(TMP, "空的")), out)
check("備份資料夾建不起來：不丟例外", B.run_if_due(T(22), root=r, dest=os.path.join(r, G, "config.json", "x"), log=LOG.append)["ok"] is False)
check("測試環境（MS_CONSOLE_DATA）沒給 dest：什麼都不做", "測試環境" in B.run_if_due().get("skipped", ""))

# 同時叫
r, dest = tree("race")
res = []
ts = [threading.Thread(target=lambda: res.append(B.run_if_due(T(22), root=r, dest=dest, log=LOG.append))) for _ in range(8)]
[t.start() for t in ts]
[t.join() for t in ts]
check("8 個執行緒同時叫：只做一份", sum("files" in x for x in res) == 1 and all(x["ok"] for x in res) and os.listdir(dest) == ["2026-12-22.tar.gz"], res)

shutil.rmtree(TMP, ignore_errors=True)
print(f"失敗 {len(FAILS)} 項" if FAILS else "全部通過")
sys.exit(bool(FAILS))
