"""遊戲被關掉、停在 iOS 主畫面：每個腳本都不能點（2026-11-24 00:44 主手機被當成開場動畫點中央 8 次）。"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import bond_screens as S  # noqa: E402
import training_screens as T  # noqa: E402
from bond_devices import GAME_RECTS  # noqa: E402

FX = os.path.join(ROOT, "tools", "fixtures", "bond", "ios_home", "main16pm_springboard")
fails = []


def check(name, got, want):
    if got != want:
        fails.append(f"{name}: got {got!r}, want {want!r}")


with open(FX + ".vision.json", encoding="utf-8") as f:
    raw = json.load(f)
x0, y0, x1, y1 = GAME_RECTS["main16pm"]
items = [{**i, "x": (i["x"] - x0) / (x1 - x0), "y": (i["y"] - y0) / (y1 - y0)} for i in raw]

check("認成 iOS 主畫面", S.classify(items), "ios_home")
check("訓練冒險也認成 iOS 主畫面", T.classify(items), "ios_home")
mem = {}
kinds = [S.joiner_step(S.classify(items), items, mem)["kind"] for _ in range(12)]
check("小帳：從頭到尾不點", "tap" in kinds, False)
check("小帳：等一陣子後停", kinds[-1], "stop")
mem = {}
kinds = [S.host_step(S.classify(items), items, mem, 2)["kind"] for _ in range(12)]
check("房主：不點", "tap" in kinds, False)
check("房主：最後停", kinds[-1], "stop")

if fails:
    print("FAIL")
    for f in fails:
        print("  " + f)
    sys.exit(1)
print("ALL TESTS PASSED")
