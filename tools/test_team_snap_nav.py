"""隊伍小圖（team_snap.py）：真實「選擇隊伍」畫面要裁得出來、別的畫面不能存。"""
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import team_snap as T  # noqa: E402
from bond_devices import GAME_RECTS  # noqa: E402

FX = os.path.join(ROOT, "tools", "fixtures")
OUT = os.environ.get("TEAM_SNAP_OUT") or tempfile.mkdtemp()
fails = []


def check(name, got, want):
    if got != want:
        fails.append(f"{name}: got {got!r}, want {want!r}")


def game_items(rel, dev):
    with open(os.path.join(FX, rel + ".vision.json"), encoding="utf-8") as f:
        raw = json.load(f)
    x0, y0, x1, y1 = GAME_RECTS[dev]
    return [{**i, "x": (i["x"] - x0) / (x1 - x0), "y": (i["y"] - y0) / (y1 - y0)} for i in raw]


CASES = [("training/demo/iphone8/121738", "iphone8", "A/訓練"), ("bond/20261104-224806/iphone8/076", "iphone8", "A/羈絆"),
         ("training/demo/ipad/121653", "ipad", "B/iPad")]
for rel, dev, path in CASES:
    items = game_items(rel, dev)
    box = T.team_box(items)
    check(f"{rel} 找得到隊伍區", box is not None, True)
    name = T.save(os.path.join(FX, rel + ".png"), GAME_RECTS[dev], items, path, "測試", OUT)
    check(f"{rel} 有存檔", bool(name) and os.path.exists(os.path.join(OUT, name or "x")), True)
    if box:
        h = box[3] - box[1]
        check(f"{rel} 高度合理（約 0.14）", 0.12 < h < 0.17, True)

check("索引記了三個帳號", sorted(T.load(OUT)), sorted(p for _, _, p in CASES))
check("沒有選擇隊伍的畫面不存", T.team_box([{"text": "合計HP：", "x": .4, "y": .4}, {"text": "一次編組", "x": .5, "y": .59}]), None)
check("錨點距離不對不存", T.team_box([{"text": "選擇隊伍", "x": .3, "y": .18}, {"text": "合計HP", "x": .4, "y": .4},
                                    {"text": "一次編組", "x": .5, "y": .45}]), None)

if fails:
    print("FAIL")
    for f in fails:
        print("  " + f)
    sys.exit(1)
print("ALL TESTS PASSED")
