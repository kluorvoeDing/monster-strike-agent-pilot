"""
錄影追球（track_film）：iPhone XS 的畫面比例（375×812）也要認得球號、座標照寬 750 算（2026-12-28：以前一律壓成 1334 高，XS 幾乎追不到）。

  python3 tools/test_track_film.py
"""
import json
import os
import sys
import tempfile

TMP = tempfile.mkdtemp(prefix="ms_test_")
os.environ["MS_SHOTS_DIR"] = TMP
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tools")]
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
import battle_view as V  # noqa: E402
import film_frames as FF  # noqa: E402
import shot_log as L  # noqa: E402
import track_film as T  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("ok  " if cond else "FAIL"), name, "" if cond else detail)
    if not cond:
        FAILS.append(name)


def film(png, h, name, n=32):
    """真實截圖 → 半解析度的錄影檔（格式同 msctl/src/grab.c：檔頭 12 bytes，每張 8 bytes 時間＋RGB565）。"""
    a = np.asarray(Image.open(png).convert("RGB").resize((375, h), Image.BOX)).astype("<u2")
    px = (((a[..., 0] >> 3) << 11) | ((a[..., 1] >> 2) << 5) | (a[..., 2] >> 3)).astype("<u2").tobytes()
    with open(os.path.join(TMP, name), "wb") as f:
        f.write(b"GRAB" + np.array([375, h], "<u4").tobytes())
        for i in range(n):
            f.write(np.array([100.0 + i / 60], "<f8").tobytes() + px)


def run(png, h, dev, seen=True):
    full = V.load(png, (0, 0, 1, 1))
    want = V.find_labels(np.asarray(full))
    n = min(want)
    name = f"{dev}_{int(seen)}_film.raw"
    film(png, h, name)
    r = {"t": 100.0, "run": "t", "n": 1, "dev": dev, "stage": "demo", "me": n, "deg": 90.0, "film": name, "lab": L.LAB, "src": {str(n): "球號"},
         "seen": {str(n): [V.ball_x(n, want[n][0]), want[n][1], 0, dev]} if seen else {}}
    json.dump(r, open(os.path.join(TMP, L.FILE), "w"))
    sys.argv = ["track_film.py"]
    T.main()
    d = json.load(open(os.path.join(TMP, name[:-4] + ".track.json")))
    return d, (V.ball_x(n, want[n][0]) * 750, want[n][1] * 2 * h), os.path.join(TMP, name[:-4] + ".track.json")


XS, I8 = "tools/fixtures/xs_1216/battle_turn1.jpg", "tools/fixtures/training/live1109/iphone8_battle_next_stage.png"
d, at, p = run(os.path.join(ROOT, XS), 812, "iphonexs")
check("iPhone XS：每一張都認得到球號", len(d["pts"]) >= 30, len(d["pts"]))
check("　位置和整張截圖量的一樣（寬 750、高 1624 的像素，差 4 以內）", d["pts"] and abs(d["pts"][0][2] - at[0]) < 4 and abs(d["pts"][0][3] - at[1]) < 4, (d["pts"][:1], at))
check("　檔案記著畫面大小", d.get("size") == [750, 1624], d.get("size"))
check("　只會 iPhone 7／8 座標的工具讀到：標成不能分析", "1624" in FF.read(p)["quality"]["bad"], FF.read(p)["quality"])
d, at, p = run(os.path.join(ROOT, I8), 667, "iphone8")
check("iPhone 8：照舊（位置、可以分析）", len(d["pts"]) >= 30 and abs(d["pts"][0][3] - at[1]) < 4 and not FF.read(p)["quality"]["bad"], (len(d["pts"]), d["pts"][:1], at, d["quality"]))
d, _, p = run(os.path.join(ROOT, I8), 667, "iphone8", seen=False)
check("出手前沒看到球號：飛行路線照樣存，但標「起點不明」不拿去比", len(d["pts"]) >= 30 and d["quality"]["bad"] == "起點不明", (len(d["pts"]), d["quality"]))
check("找球範圍：iPhone 8 不變、XS 換到自己的盤面", T.rows_of("iphone8", 1334) == (80, 486) and T.rows_of("iphonexs", 1624)[0] > 140 and T.rows_of("iphonexs", 1624)[1] < 570, T.rows_of("iphonexs", 1624))

print("全部通過" if not FAILS else f"{len(FAILS)} 項失敗：{FAILS}")
sys.exit(1 if FAILS else 0)
