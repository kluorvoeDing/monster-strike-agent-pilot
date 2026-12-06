"""
Offline replay of farm_373.navigate_to_373_battle (no phone needed).

Fixtures:
  real_*.json          OCR captured from the phone (real data)
  mission page, iPhone home: rebuilt by hand from the 2026-10-26 screenshot
                       (nav_stuck.png) plus the OCR text printed in farm.log.
Run: python3 tools/test_373_nav.py
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # tools/legacy_tests/ → 專案根
sys.path.insert(0, os.path.join(ROOT, "legacy"))
sys.path.insert(0, ROOT)   # 專案根排最前：reward_screens 走根目錄 shim
import farm_373 as F  # noqa: E402

FIX = os.path.join(ROOT, "tools", "fixtures")


def load(name):
    with open(os.path.join(FIX, name), encoding="utf-8") as f:
        return json.load(f)


def T(text, x, y):
    return {"text": text, "x": x, "y": y}


TAB_BAR = [T("主選單", 0.085, 0.943), T("怪物", 0.245, 0.943), T("商店", 0.416, 0.943),
           T("轉蛋", 0.58, 0.943), T("好友", 0.75, 0.943), T("彈珠好手", 0.915, 0.943)]

# Collab mission page that stopped run 3 (texts from the farm.log [Nav Stuck] line,
# positions from nav_stuck.png, 552x1200).
MISSION_PAGE = [
    T("尤米爾的子民", 0.17, 0.093), T("23", 0.89, 0.10), T("479/568", 0.26, 0.14),
    T("分別在晝夜誕生的雙胞胎任務", 0.36, 0.185), T("阿薩的任務", 0.77, 0.205), T("獎勵", 0.91, 0.205),
    T("10月16日 12:00~11月5日 3:59", 0.5, 0.23), T("現在的選擇", 0.82, 0.32), T("尤爾", 0.82, 0.34),
    T("三", 0.07, 0.54), T("編入合作活動角色", 0.31, 0.53), T("並突破英雄神殿", 0.30, 0.55),
    T("六", 0.07, 0.617), T("並突破守護獸之森", 0.31, 0.627), T("七", 0.07, 0.69),
    T("突破「兔與龜」", 0.29, 0.69), T("完成", 0.72, 0.765), T("突破「狐與狸」", 0.28, 0.77),
    T("期間限定禮包登場", 0.40, 0.89),
] + TAB_BAR

# iPhone home screen (labels from nav_stuck.png of 20:51, 552x1200).
IOS_HOME = [
    T("20:51", 0.17, 0.035), T("501", 0.22, 0.10), T("78", 0.45, 0.10),
    T("Gmail", 0.154, 0.182), T("App Store", 0.386, 0.182), T("照片", 0.612, 0.182),
    T("Gemini", 0.154, 0.296), T("ChatGPT", 0.386, 0.296), T("Claude", 0.612, 0.296),
    T("Discord", 0.83, 0.296), T("657", 0.91, 0.215), T("85", 0.66, 0.33),
    T("Facebook", 0.612, 0.41), T("YouTube", 0.154, 0.637), T("YouTube Music", 0.386, 0.637),
    T("小紅書", 0.612, 0.637), T("怪物彈珠", 0.83, 0.637), T("828", 0.22, 0.67),
    T("購物", 0.154, 0.75), T("遊戲", 0.386, 0.75), T("股票", 0.612, 0.75), T("影音", 0.83, 0.75),
]


class FakeClient:
    def __init__(self, screens):
        self.screens = list(screens)
        self.i = 0
        self.taps = []

    def get_ocr_items(self):
        s = self.screens[min(self.i, len(self.screens) - 1)]
        self.i += 1
        return s

    def tap(self, x, y, observe=False):
        self.taps.append((round(x, 3), round(y, 3)))

    launch_ok = True

    def run_steps(self, steps, observe=False):
        self.taps.append(("launch", steps[0].get("app")))
        return {"ok": self.launch_ok}

    def drag(self, *a, **k):
        self.taps.append(("drag",))

    def get_screenshot_image(self):
        return None


LOGS = []


def setup():
    F.log_msg = lambda m: LOGS.append(m)
    F.write_telemetry = lambda p: None
    F.load_live_config = lambda: {"quest_keywords": ["手長與腳長"], "tab": "合作活動",
                                  "difficulty": "究極", "enable_extra_chest": False}
    F.dump_nav_screen = lambda c, items, name="nav_unknown": LOGS.append(f"dump {name}")
    F.time.sleep = lambda s: None


def run(screens, max_steps=12, launch_ok=True):
    LOGS.clear()
    c = FakeClient(screens)
    c.launch_ok = launch_ok
    res = F.navigate_to_373_battle(c, max_steps=max_steps)
    return res, c.taps


def near(a, b, tol=0.01):
    return abs(a[0] - b[0]) <= tol and abs(a[1] - b[1]) <= tol


FAILS = []


def check(name, cond):
    print(("PASS " if cond else "FAIL ") + name)
    if not cond:
        FAILS.append(name)
        print("   logs:", LOGS[-6:])


def main():
    setup()
    menu = load("real_adventure_menu.json")
    helper = load("real_helper.json")

    # 1. Real adventure menu -> tap the 活動冒險 icon (label y 0.498 - 0.036).
    _, taps = run([menu], max_steps=1)
    check("真實冒險選單 -> 點活動冒險圖示", len(taps) == 1 and near(taps[0], (0.161, 0.462)))

    # 2. Real helper screen -> helper tap.
    _, taps = run([helper], max_steps=1)
    check("真實選幫手畫面 -> 點幫手", len(taps) == 1 and near(taps[0], (0.5, 0.68)))

    # 3. Mission page -> 主選單 tab, never 商店/轉蛋.
    _, taps = run([MISSION_PAGE], max_steps=2)
    check("任務頁 -> 點主選單分頁", len(taps) == 1 and near(taps[0], (0.085, 0.943)))

    # 3b. REAL mission page OCR (captured 2026-10-26 21:1x) -> 主選單 tab.
    _, taps = run([load("real_mission_page.json")], max_steps=2)
    check("真實任務頁 -> 點主選單分頁", len(taps) == 1 and near(taps[0], (0.087, 0.942)))

    # 3c. One transition frame with the tab bar, then the helper list -> no 主選單 tap.
    _, taps = run([load("real_mission_page.json"), helper], max_steps=2)
    check("切換中的一格大廳畫面 -> 不退回主選單", taps == [(0.5, 0.68)])

    # 4. Mission page stays forever -> stops, at most SAME_TAP_LIMIT taps, none on shop/gacha.
    res, taps = run([MISSION_PAGE] * 30, max_steps=30)
    bad = [t for t in taps if t != ("drag",) and t[1] > 0.9 and t[0] > 0.3]
    check("任務頁一直不變 -> 停止且不亂點", res is None and len(taps) <= F.SAME_TAP_LIMIT + 1 and not bad)

    # 5. iPhone home -> launch the game by app name first.
    # (a launch extends the step budget for loading, so look at the first action only)
    battle = [T("BATTLE 1/5", 0.5, 0.85)]
    _, taps = run([IOS_HOME, battle], max_steps=1)
    check("iPhone 主畫面 -> 用名稱啟動怪物彈珠", taps == [("launch", "怪物彈珠")])

    # 5b. Launch by name refused -> tap the 怪物彈珠 icon (above its label).
    _, taps = run([IOS_HOME, battle], max_steps=1, launch_ok=False)
    check("名稱啟動失敗 -> 改點圖示", len(taps) == 2 and near(taps[1], (0.83, 0.587)))

    # 6. iPhone home keeps coming back -> stops after APP_LAUNCH_LIMIT attempts.
    res, taps = run([IOS_HOME] * 10, max_steps=10)
    check("一直回到 iPhone 主畫面 -> 試兩次後停止", res is None and len(taps) == F.APP_LAUNCH_LIMIT)

    # 7. Name launch did not help and the icon is not on this page -> stop, no blind tap.
    no_game = [it for it in IOS_HOME if it["text"] != "怪物彈珠"]
    res, taps = run([no_game] * 5, max_steps=3)
    check("這頁沒有遊戲圖示 -> 名稱啟動一次後停止", res is None and taps == [("launch", "怪物彈珠")])

    # 8. Game home screen showing 「喚回冒險中」 must not be taken for the quest list.
    home = [T("SHORT CUT", 0.5, 0.60), T("冒險", 0.50, 0.786), T("喚回冒險中", 0.5, 0.83)] + TAB_BAR
    _, taps = run([home], max_steps=1)
    check("首頁(喚回冒險中) -> 點冒險鈕", len(taps) == 1 and near(taps[0], (0.50, 0.786)))

    # 9. Shop-like lobby page -> stop, no tap.
    shop = [T("寶珠", 0.5, 0.4), T("購買", 0.7, 0.5)] + TAB_BAR
    res, taps = run([shop], max_steps=2)
    check("商店類頁面 -> 停止不點", res is None and taps == [])

    # 10. Every navigation tap is logged.
    _, taps = run([MISSION_PAGE, MISSION_PAGE, IOS_HOME, menu], max_steps=4)
    tap_logs = [m for m in LOGS if "-> tap (" in m or "用 App 名稱啟動" in m]
    check("每次導航點擊都有日誌", len(taps) >= 3 and len(tap_logs) == len(taps))

    # 11. Battle screen -> return immediately, no tap.
    res, taps = run([[T("BATTLE 1/5", 0.5, 0.85)]], max_steps=1)
    check("戰鬥畫面 -> 直接回傳", res == "RESUMED" and taps == [])

    print(f"\n{14 - len(FAILS)}/14 passed")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
