"""
新年活動兩關（2027-01-01）：神祕怪物的導航用 iPhone 8 真實畫面重播，幫手球型照每場讀到的、不被關卡檔蓋掉。

  python3 tools/test_ny_nav.py
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "tools"), ROOT]
import no_phone  # noqa: E402
no_phone.install()
from ms.battle import tactics as TC  # noqa: E402
from ms.screens import event as E  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("ok  " if cond else "FAIL"), name, "" if cond else detail)
    if not cond:
        FAILS.append(name)


def act(name, sid):
    items = json.load(open(os.path.join(ROOT, "tools/fixtures/event/live0101", f"iphone8_{name}.vision.json"), encoding="utf-8"))
    mem = {"acc": {"target": E.STAGES[sid]}, "dev": "iphone8"}
    for _ in range(5):
        a = E.step(E.classify(items), items, mem)
        if a["kind"] != "wait":
            break
    return a


for name, word, y in (("phantom_list", "展開", 0.704), ("phantom_open", "（究極）", 0.491), ("phantom_play_type", "單人", 0.591),
                      ("phantom_helper", "貫通", 0.755), ("phantom_team", "出擊", 0.812)):
    a = act(name, "ny_phantom")
    check(f"神祕怪物 {name}：{word}", a["kind"] == "tap" and word in a["why"] and abs(a["y"] - y) < 0.01, a)
for name in ("phantom_list", "phantom_helper", "phantom_team"):
    a = act(name, "ny_sheep")
    check(f"選初夢大擊時看到神祕怪物的 {name}：不選幫手、不出擊、不展開", a["kind"] != "tap" or not any(w in a["why"] for w in ("展開", "幫手", "出擊")), a)
for sid in ("ny_phantom", "ny_sheep"):
    k = [TC.ball_kind(E.STAGES[sid], n, "1 羈絆主力/A11 (771011168)", "bounce")[0] for n in (1, 2, 3, 4)]
    check(f"{sid}：A11 隊伍1 反射、貫通、反射，第 4 顆照幫手讀到的", k == ["bounce", "pierce", "bounce", "bounce"], k)
print("全部通過" if not FAILS else f"失敗 {len(FAILS)}：{FAILS}")
sys.exit(1 if FAILS else 0)
