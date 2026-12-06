"""
黎絕選幫手的離線測試（真實畫面：tools/fixtures/reizetsu/，2026-10-28 實機記錄）。
規則（使用者 10/28 指定）：只從「大家的過關怪物」挑適合度數字最小的；
「現在的好友幫手角色」（自己掛的）和「其他」區段都不能選。
"""
import json
import os
import sys

from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # tools/legacy_tests/ → 專案根
sys.path.insert(0, os.path.join(ROOT, "legacy"))
sys.path.insert(0, ROOT)   # 專案根排最前：reward_screens 走根目錄 shim
import farm_reizetsu as RZ  # noqa: E402
from ms_pilot.core.vision import read_helper_rank_v2  # noqa: E402

FIX = os.path.join(ROOT, "tools", "fixtures", "reizetsu")
RZ.log_msg = lambda *a, **k: None


def load(name):
    return json.load(open(os.path.join(FIX, name + ".json"), encoding="utf-8")), Image.open(os.path.join(FIX, name + ".png"))


def ranks(name):
    items, im = load(name)
    return [read_helper_rank_v2(im, t["y"]) for t in items if t["text"].startswith("階級：") and t["y"] < 0.86]


CASES = []


def case(fn):
    CASES.append(fn)
    return fn


@case
def digits_read_correctly():
    assert ranks("04_helper_p1") == [1, 3, 3, 3, 6], ranks("04_helper_p1")
    assert ranks("04_helper_p2")[:3] == [6, 9, 9], ranks("04_helper_p2")
    assert ranks("03_helper_list")[:4] == [3, 3, 3, 6], ranks("03_helper_list")


@case
def top_of_list_picks_rank1_not_own_helper():
    items, im = load("04_helper_p0")
    pick = RZ.choose_helper(items, im)
    assert isinstance(pick, tuple) and pick[0] == 1, pick
    own = next(t["y"] for t in items if t["text"] == "現在的好友幫手角色")
    assert pick[1] > own + 0.1, "選到了自己掛的幫手"


@case
def scrolled_list_asks_to_scroll_up():
    for name in ("04_helper_p1", "03_helper_list"):
        items, im = load(name)
        assert RZ.choose_helper(items, im) == "SCROLL_UP", name


@case
def other_section_ignored():
    # 「其他」以下的 1、2 是另一套排序，不能被當成最適合
    items, im = load("04_helper_p2")
    items = items + [{"text": "大家的過關怪物", "x": 0.5, "y": 0.30}]  # 手動加標題：測區段邊界
    pick = RZ.choose_helper(items, im)
    assert isinstance(pick, tuple) and pick[0] == 6, pick


@case
def unreadable_does_not_guess():
    items, _ = load("04_helper_p0")
    assert not isinstance(RZ.choose_helper(items, None), tuple)


def main():
    bad = 0
    for fn in CASES:
        try:
            fn()
            print("PASS", fn.__name__)
        except AssertionError as e:
            bad += 1
            print("FAIL", fn.__name__, e)
    print(f"{len(CASES) - bad}/{len(CASES)} passed")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
