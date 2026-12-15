"""
tools/audit_replay.bond_frames 要吃 bond 舊圖轉成的同名 .jpg（ms/core/capture_retention 轉檔保留 mtime）；
同名 png、jpg 並存（轉檔途中）只取 png。只在暫存資料夾假造 PROJECT，不碰真的 .debug_captures、不碰手機。

  python3 tools/test_audit_bond_jpg.py
"""
import atexit
import json
import os
import shutil
import sys
import tempfile
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import audit_replay as A  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("ok  " if cond else "FAIL"), name, detail)
    if not cond:
        FAILS.append(name)


proj = tempfile.mkdtemp(prefix="ms_audit_bond_")
atexit.register(shutil.rmtree, proj, True)            # 跑完刪掉
b = os.path.join(proj, ".debug_captures", "bond", "iphone8")
os.makedirs(b)
os.makedirs(os.path.join(proj, ".debug_captures", "shots"))
T0 = 1797000000.0
with open(os.path.join(proj, ".debug_captures", "shots", "runs.jsonl"), "w") as f:
    f.write(json.dumps({"dev": "iphone8", "run": "r1", "ev": "start", "t": T0, "stage": "xmas_king"}) + "\n")
    f.write(json.dumps({"dev": "iphone8", "run": "r1", "ev": "end", "t": T0 + 100}) + "\n")
for name, t in (("1210-030000_coop_battle4p.png", T0 + 10), ("1210-030010_unknown.jpg", T0 + 20),
                ("1210-030020_stop.png", T0 + 30), ("1210-030020_stop.jpg", T0 + 30),       # 轉檔途中兩種都在
                ("1210-030030_menu_other.jpg", T0 + 40), ("now.png", T0), ("1210-030040_unknown.gif", T0)):
    p = os.path.join(b, name)
    open(p, "wb").close()
    os.utime(p, (t, t))
with patch.object(A, "PROJECT", proj):
    got = A.bond_frames("20261201", "20261231", ["iphone8"], ["xmas_king"])
ids = sorted(os.path.basename(g["id"]) for g in got)
check("吃 png 與轉好的 jpg、同名兩種只取 png、標籤過濾照舊",
      ids == ["1210-030000_coop_battle4p.png", "1210-030010_unknown.jpg", "1210-030020_stop.png"], ids)
j = [g for g in got if g["id"].endswith(".jpg")]
check("jpg 的時間用保留下來的 mtime、落在那一場", j and j[0]["t"] == round(T0 + 20, 2) and j[0]["stage"] == "xmas_king", j)
check("kind 標籤不含副檔名", sorted(g["kind"] for g in got) == ["bond:coop_battle4p", "bond:stop", "bond:unknown"], [g["kind"] for g in got])

print(f"\n{'全部通過' if not FAILS else '失敗：' + '、'.join(FAILS)}")
sys.exit(1 if FAILS else 0)
