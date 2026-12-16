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

# 2026-12-16 iPhone XS（A03）整場實跑通過：預設兩台小帳手機都用；NOT_MEASURED 機制留著（有列的手機照舊開始前拿掉）
check("XS 不再被擋：NOT_MEASURED 沒有 iphonexs、預設 SMALLS 兩台都留下", "iphonexs" not in H.NOT_MEASURED
      and H.SMALLS == ("iphone8", "iphonexs") and H.drop_not_measured(list(H.SMALLS)) == ["iphone8", "iphonexs"])
_nm, _log = dict(H.NOT_MEASURED), H.LOG
try:
    H.LOG = os.path.join(tempfile.mkdtemp(prefix="hero_t_"), "hero_check.log")    # drop_not_measured 會寫日誌：不碰正式的 hero_check.log
    H.NOT_MEASURED.clear()
    H.NOT_MEASURED["iphonexs"] = "測試用：還沒量"
    check("機制還在：列進 NOT_MEASURED 的手機開始前拿掉、其他照常", H.drop_not_measured(["iphone8", "iphonexs"]) == ["iphone8"])
finally:
    H.NOT_MEASURED.clear()
    H.NOT_MEASURED.update(_nm)
    H.LOG = _log
# run_account 的 mem 帶裝置名：停在好友頁（menu_other）太久的補救，XS 點底部「主選單」圖示 y 0.909（點標籤字 0.9433 沒反應），
# iPhone 8 照舊點標籤字。真實畫面 tools/fixtures/xs_1216/friend_tab；不連手機、不睡（time.sleep 換成空的）、日誌寫暫存
with open(os.path.join(ROOT, "tools", "fixtures", "xs_1216", "friend_tab.vision.json"), encoding="utf-8") as _f:
    _FT = json.load(_f)


class _HeroDev:
    def __init__(self, name):
        self.name, self.taps, self.last_png = name, [], None

    def look(self):
        return _FT

    def keep(self, *_):
        pass

    def tap(self, x, y, why=""):
        self.taps.append((x, y, why))
        H.STOP.set()          # 第一次點擊就收工（run_account 會丟「已停止」）


def _hero_first_tap(name):
    d, real = _HeroDev(name), (H.time, H.LOG)
    H.time = type("_T", (), {"sleep": staticmethod(lambda s: None), "time": staticmethod(real[0].time)})
    H.LOG = os.path.join(tempfile.mkdtemp(prefix="hero_t_"), "hero_check.log")
    H.STOP.clear()
    try:
        H.run_account(d, {"name": "測試", "path": "x"})
    except RuntimeError:
        pass
    finally:
        H.time, H.LOG = real
        H.STOP.clear()
    return d.taps[0] if d.taps else None


check("好友頁認得是 menu_other", T.classify(_FT) == "menu_other", T.classify(_FT))
_t = _hero_first_tap("iphonexs")
check("XS：run_account 停在好友頁 -> 點主選單圖示 (0.0849, 0.909)", _t and abs(_t[0] - 0.0849) < 0.002 and abs(_t[1] - 0.909) < 1e-9, _t)
_t = _hero_first_tap("iphone8")
_lab = next(i for i in _FT if H.S.norm(i["text"]) == "主選單" and i["y"] > 0.9)
check("iPhone 8：同一張照舊點標籤字本身", _t and (_t[0], _t[1]) == (_lab["x"], _lab["y"]), (_t, _lab))
print(f"\n{'ALL TESTS PASSED' if not FAILS else str(len(FAILS)) + ' FAILED'}")
sys.exit(1 if FAILS else 0)
