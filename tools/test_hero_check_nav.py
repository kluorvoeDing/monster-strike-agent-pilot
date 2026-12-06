"""英雄神殿唯讀檢查：用真實冒險分類畫面確認點的是英雄神殿圖示。"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import hero_check as H  # noqa: E402
import training_screens as T  # noqa: E402

FAILS = []


def check(name, ok, info=""):
    print(("ok   " if ok else "FAIL ") + name + (f" {info}" if info else ""))
    if not ok:
        FAILS.append(name)


def fx(f):
    return json.load(open(os.path.join(ROOT, "tools", "fixtures", "training", f + ".vision.json"), encoding="utf-8"))


lab = H.hero_label(fx("live1118/iphone7_quest_grid"))
check("冒險分類：找到英雄神殿標籤（第一列第三格，x≈0.6）", lab is not None and 0.5 < lab["x"] < 0.7 and 0.3 < lab["y"] < 0.5, str(lab))
it = fx("live1119/iphone8_tower_notice")
check("霸者之塔通知蓋住圖示：找不到標籤、不點；分類是 info_popup 交給 OK", H.hero_label(it) is None and T.classify(it) == "info_popup")
it = json.load(open(os.path.join(ROOT, "tools", "fixtures", "training", "live1119", "iphone7_continue_orbs.vision.json"), encoding="utf-8"))
check("接關窗 -> danger（檢查腳本會整個停）", T.classify(it) == "danger")
check("猜測：有「尚未開放」-> locked", H.guess([[{"text": "尚未開放", "x": 0.5, "y": 0.5}]]) == "locked")
check("猜測：標題英雄神殿 -> open", H.guess([[{"text": "英雄神殿", "x": 0.3, "y": 0.18}]]) == "open")
check("猜測：都沒有 -> unknown", H.guess([[{"text": "OK", "x": 0.5, "y": 0.6}]]) == "unknown")
lk = fx("live1119/hero_locked_b38")
check("真實畫面 B38「解放條件／突破冒險20次 or 達到階級40」-> locked", H.guess([lk]) == "locked")
check("B01 點了沒反應（解鎖動畫中的冒險分類）-> 不是 locked/open", H.guess([fx("live1118/iphone7_quest_grid")]) == "unknown")
check("真實畫面 B01 神殿清單（標題英雄神殿）-> open", H.guess([fx("live1119/hero_open_b01")]) == "open")
# 確認開放 -> 加進刷羈絆名單（只寫暫存的設定檔，不碰真的 bond_config.json）
import tempfile
_td = tempfile.mkdtemp()
_real = H.BOND_CONFIG
H.BOND_CONFIG = os.path.join(_td, "bond_config.json")
json.dump({"account_groups": ["1 羈絆主力"], "extra_accounts": ["2 羈絆養成/B10 (x)"], "mode": "auto"}, open(H.BOND_CONFIG, "w"))
ok1 = H.promote("2 羈絆養成/B04 (158286797)")
ok2 = H.promote("2 羈絆養成/B04 (158286797)")
ok3 = H.promote("1 羈絆主力/A01 (1)")
_c = json.load(open(H.BOND_CONFIG))
check("promote：新開放的 B04 加進 extra_accounts、排序、其他設定不動",
      ok1 and not ok2 and not ok3 and _c["extra_accounts"] == ["2 羈絆養成/B04 (158286797)", "2 羈絆養成/B10 (x)"] and _c["mode"] == "auto", str(_c))
H.BOND_CONFIG = _real
print(f"\n{'ALL TESTS PASSED' if not FAILS else str(len(FAILS)) + ' FAILED'}")
sys.exit(1 if FAILS else 0)
