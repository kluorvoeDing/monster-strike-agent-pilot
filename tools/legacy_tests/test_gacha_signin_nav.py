"""任選轉蛋市場簽到：用使用者示範的真實截圖（tools/fixtures/gacha_signin/raw，2026-11-07 iPhone 7）離線重播。"""
import glob
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # tools/legacy_tests/ → 專案根
sys.path.insert(0, os.path.join(ROOT, "legacy"))
sys.path.insert(0, ROOT)   # 專案根排最前：reward_screens 走根目錄 shim
import gacha_signin as G  # noqa: E402
G.OPTS.update(draw=False, rewards=False)   # 這裡只測領徽章；抽轉蛋與領獎在 test_rewards_nav.py
import tempfile  # noqa: E402
G.LEDGER = os.path.join(tempfile.mkdtemp(), "ledger.json")   # 不要寫進正式帳本（以前留下 key "x" 的測試紀錄）


class _NoPacer:                       # 不要把測試的點擊寫進 pace.json／pace.jsonl
    def __init__(self, *a, **k): pass
    def looked(self, key): pass
    def tapped(self, why, key): return 0.0


G.R.Pacer = _NoPacer

RAW = os.path.join(ROOT, "tools", "fixtures", "gacha_signin", "raw")
FAILS = []


def check(name, cond, detail=""):
    print(("ok  " if cond else "FAIL"), name, detail)
    if not cond:
        FAILS.append(name)


def fx(n):
    return json.load(open(os.path.join(RAW, f"{n}.vision.json"), encoding="utf-8"))


# --- 各畫面單獨判斷 ---
check("主選單 -> 認成 home", G.screen_of(fx("125927")) == "home", G.screen_of(fx("125927")))
import gacha_icon as I  # noqa: E402
icon = I.find_market_icon(os.path.join(RAW, "125927.png"))
check("7-2 主選單：購物車圖示在第 2 格", icon and abs(icon[0] - 0.275) < 0.03 and icon[2] > 0.8, str(icon))
icon01 = I.find_market_icon(os.path.join(ROOT, "tools", "fixtures", "gacha_signin", "demo2", "141357.png"))
check("01 主選單：購物車圖示在第 1 格", icon01 and icon01[0] < 0.17, str(icon01))
icon_b = I.find_market_icon(os.path.join(ROOT, "tools", "fixtures", "bond", "20261104-224806", "iphone8", "048.png"))
check("別的帳號（11/04 iPhone 8）：購物車圖示在第 3 格", icon_b and abs(icon_b[0] - 0.427) < 0.03, str(icon_b))
m = {"seen_home": True}
a1 = G.signin_step(fx("125927"), m, icon)
a2 = G.signin_step(fx("125927"), m, icon)
check("主選單 -> 圖示位置兩張一樣才點購物車圖示", a1["kind"] == "wait" and a2["kind"] == "tap" and abs(a2["x"] - 0.275) < 0.03 and "任選轉蛋市場圖示" in a2["why"], f"{a1} {a2}")
m = {"seen_home": True}
k = [G.signin_step(fx("125927"), m, None)["kind"] for _ in range(6)]
check("主選單找不到圖示 -> 先多看 5 張，再記為已參與完（no_entry，不是失敗）", k == ["wait"] * 5 + ["done"] and m.get("result") == "no_entry", str(k))
L28 = os.path.join(ROOT, "tools", "fixtures", "gacha_signin", "live1128")
for n in ("a01", "a03"):
    png = os.path.join(L28, f"iphone8_{n}_home_no_icon.png")
    check(f"2026-11-28 {n.upper()} 主選單：真的沒有市場圖示", I.find_market_icon(png) is None)
m = {"seen_home": True, "icon_taps": 1}
k = [G.signin_step(fx("125927"), m, None)["kind"] for _ in range(30)]
check("點過圖示後圖示不見 -> 還是停（這不是「參與完」）", "stop" in k and m.get("result") is None, str(k))
G.OPTS["spend_all"] = False
check("最後一天以前只抽 40", G.draw_tiers() == [40] if G.game_day() < G.SPEND_ALL_DAY else True)
G.OPTS["spend_all"] = True
check("--spend-all：40 -> 20 -> 10", G.draw_tiers() == [40, 20, 10])
G.OPTS["spend_all"] = False
check("市場（第一次進來，有說明框）-> market_help", G.screen_of(fx("125933")) == "market_help", G.screen_of(fx("125933")))
a = G.signin_step(fx("125933"), {})
check("說明框 -> 點 OK（在框的下方）", a["kind"] == "tap" and "OK" in a["why"] and a["y"] > 0.8, str(a))
check("獲得任選徽章 -> badge_got", G.screen_of(fx("125938")) == "badge_got", G.screen_of(fx("125938")))
m = {}
a = G.signin_step(fx("125938"), m)
check("獲得任選徽章 -> 點 OK、記為領到", a["kind"] == "tap" and "OK" in a["why"] and m.get("result") == "got", str(a))
a = G.signin_step(fx("125941"), m)
check("領完回到市場頁 -> 點底部「主選單」", a["kind"] == "tap" and abs(a["x"] - 0.09) < 0.02 and a["y"] > 0.9, str(a))
a = G.signin_step(fx("125947"), m)
check("回到主選單 -> 完成，讀到暱稱", a["kind"] == "done" and m.get("home_name") == "7-2零珠雙潘", f"{a} {m.get('home_name')}")
check("暱稱和帳號名稱比對得上", G.S.name_matches(m["home_name"], "7-2零珠雙潘"))

# --- 已經領過：市場頁看好幾張都沒有彈窗 -> 記為已領、回主選單 ---
m = {"seen_home": True, "icon_taps": 1}
acts = [G.signin_step(fx("125941"), m) for _ in range(G.MARKET_WAIT_LOOKS)]
check("今天已領過：先等，看滿張數才回主選單", [x["kind"] for x in acts[:-1]] == ["wait"] * (G.MARKET_WAIT_LOOKS - 1)
      and acts[-1]["kind"] == "tap" and m.get("result") == "already", str([x["kind"] for x in acts]))

# --- 連線中不算等待張數 ---
m = {}
for _ in range(20):
    G.signin_step(fx("125935"), m)
check("市場頁連線中：不累計等待張數", m.get("market_looks", 0) == 0 and not m.get("result"), str(m))

# --- 完整重播：照時間順序餵所有截圖，只能點允許的東西 ---
m = {}
taps = []
done = None
for f in sorted(glob.glob(os.path.join(RAW, "*.vision.json"))):
    _it = json.load(open(f, encoding="utf-8"))
    _ic = I.find_market_icon(f.replace(".vision.json", ".png")) if G.S.classify(_it) == "home" else None
    a = G.signin_step(_it, m, _ic)
    if a["kind"] == "tap":
        taps.append(a["why"])
    if a["kind"] in ("done", "stop"):
        done = a
        break
allowed = ("開場動畫", "主選單：任選轉蛋市場圖示", "底部分頁：主選單", "何謂任選轉蛋市場：OK", "獲得任選徽章：OK", "標題畫面")
bad = [t for t in taps if not t.startswith(allowed)]
check("完整重播：只點允許的按鈕（不碰選擇／詳情／領取狀況）", not bad, str(bad))
check("完整重播：徽章 OK 只按一次", sum(t.startswith("獲得任選徽章") for t in taps) == 1, str(taps))
check("完整重播：有點轉蛋、說明 OK、徽章 OK、主選單", all(any(t.startswith(w) for t in taps) for w in allowed[1:5]), str(taps))
check("完整重播：最後完成且記為領到", done is not None and done["kind"] == "done" and m.get("result") == "got", f"{done} {m.get('result')}")

# --- 危險畫面（手動重建）：出現寶珠購買就停 ---
danger = [{"text": "任選轉蛋市場", "x": 0.3, "y": 0.18}, {"text": "使用寶珠", "x": 0.5, "y": 0.5}, {"text": "OK", "x": 0.5, "y": 0.6}]
a = G.signin_step(danger, {})
check("手動重建：寶珠畫面 -> 全部停止，不點", a["kind"] == "stop" and a.get("fatal"), str(a))

# --- 遊戲日 4:00 換日 ---
import datetime  # noqa: E402
tw = G.TW
check("凌晨 3:59 算前一天", G.game_day(datetime.datetime(2026, 11, 8, 3, 59, tzinfo=tw)) == "2026-11-07")
check("4:00 換成當天", G.game_day(datetime.datetime(2026, 11, 8, 4, 0, tzinfo=tw)) == "2026-11-08")

# --- run_account：慢登入時開場動畫連點好幾次，不能被「同一點連點 5 次」擋下（審查指出） ---
class FakeDev:
    last_png = os.path.join(RAW, "125927.png")     # 主選單那張的截圖（給圖示比對）
    name, settle, cheap_look = "test", 0.6, True
    def __init__(self, frames):
        self.frames, self.taps = frames, []
    def look(self):
        return self.frames.pop(0) if len(self.frames) > 1 else self.frames[0]
    def tap(self, x, y, why):
        self.taps.append(why)
    def keep(self, tag):
        return tag
G.time.sleep = lambda s: None
blank = []
frames = [blank] * 8 + [fx("125927")] * 2 + [fx("125933")] + [fx("125938")] + [fx("125941")] + [fx("125947")]
dev = FakeDev(frames)
try:
    r = G.run_account(dev, {"name": "7-2零珠雙潘", "path": "x"})
except Exception as e:
    r = f"例外：{e}"
check("慢登入：開場動畫點 8 次也不會被當成卡住，最後領到", r == "got", f"{r} {dev.taps}")
dev = FakeDev([fx("125927")] * 3 + [fx("125933")] + [fx("125938")] + [fx("125941")] + [fx("125947")])
try:
    r = G.run_account(dev, {"name": "別的帳號", "path": "x"})
except Exception as e:
    r = f"例外：{e}"
check("主選單暱稱對不上 -> 不存回（丟例外）", str(r).startswith("例外") and "不存回" in str(r), str(r))

# --- 2026-11-28 已參與完的帳號：主選單沒有圖示 -> 回 no_entry，不丟例外（不算連續失敗） ---
_a03 = json.load(open(os.path.join(L28, "iphone8_a03_home_no_icon.vision.json"), encoding="utf-8"))
dev = FakeDev([blank] * 3 + [_a03])
dev.last_png = os.path.join(L28, "iphone8_a03_home_no_icon.png")
try:
    r = G.run_account(dev, {"name": "A03", "path": "1 羈絆主力/A03 (415504484)"})
except Exception as e:
    r = f"例外：{e}"
check("A03 真實主選單（沒有圖示）-> no_entry，沒有點主選單上的任何東西", r == "no_entry" and all("開場動畫" in t for t in dev.taps), f"{r} {dev.taps}")
G.ledger_mark({"path": "1 羈絆主力/A03 (415504484)", "name": "A03"}, "no_entry")
G.ACCOUNTS_JSON = os.path.join(os.path.dirname(G.LEDGER), "acc.json")
json.dump({"1 羈絆主力/A03 (415504484)": {"path": "1 羈絆主力/A03 (415504484)", "name": "A03"},
           "1 羈絆主力/A05 (1)": {"path": "1 羈絆主力/A05 (1)", "name": "A05"}}, open(G.ACCOUNTS_JSON, "w", encoding="utf-8"))
G.OPTS["rewards"] = False
check("今天記為 no_entry 的帳號不再排進待做", [r["name"] for r in G.todo(["1 羈絆主力"])] == ["A05"])

# --- 今天領過的帳號：點轉蛋到一般轉蛋列表（2026-11-07 13:05 iPhone 7 實測，7-2零珠雙潘） ---
gl = json.load(open(os.path.join(ROOT, "tools", "fixtures", "gacha_signin", "gacha_list_already_claimed.vision.json"), encoding="utf-8"))
m = {"seen_home": True, "icon_taps": 1}
acts = [G.signin_step(gl, m) for _ in range(5)]
check("點了圖示卻到別的頁（例如轉蛋列表）-> 先等 4 張，再只點底部「主選單」，記為找不到市場",
      [a["kind"] for a in acts] == ["wait"] * 4 + ["tap"] and acts[-1]["why"] == "底部分頁：主選單" and acts[-1]["y"] > 0.9
      and m.get("result") == "no_market", str(acts[-1]))

# --- 轉蛋推廣 -> 前往轉蛋 -> 轉蛋頁只點主選單（2026-11-07 15:03 iPhone 8 帳號 22 逾時） ---
gp = json.load(open(os.path.join(ROOT, "tools", "fixtures", "gacha_signin", "gacha_promo_return.vision.json"), encoding="utf-8"))
m = {"seen_home": True, "gacha_return": 1}
a = G.signin_step(gp, m)
check("轉蛋推廣後的轉蛋頁 -> 只點底部「主選單」圖示", a["kind"] == "tap" and a["why"] == "底部分頁：主選單" and abs(a["x"] - 0.09) < 0.02 and abs(a["y"] - 0.95) < 0.01, str(a))

# --- 登入後自動開「彈珠好手紀錄」＋說明框（2026-11-07 15:31 iPhone 8 帳號 33 逾時） ---
rp = json.load(open(os.path.join(ROOT, "tools", "fixtures", "gacha_signin", "record_page_tutorial.vision.json"), encoding="utf-8"))
m = {"seen_home": True}
acts = [G.signin_step(rp, m) for _ in range(3)]
check("彈珠好手紀錄＋說明（本月的紀錄）-> 按 OK（2027-01-01 起共用規則認成 info_popup）", acts[0]["kind"] == "tap" and "OK" in acts[0]["why"] and abs(acts[0]["y"] - 0.655) < 0.02, str(acts[0]))
rp2 = [i for i in rp if i["text"] != "OK"]   # 說明關掉後（手動重建：拿掉 OK）
acts = [G.signin_step(rp2, m) for _ in range(3)]
check("說明關掉後還在紀錄頁 -> 點底部「主選單」", acts[2]["kind"] == "tap" and acts[2]["why"] == "底部分頁：主選單", str(acts[2]))

# --- 2026-11-29 最後一天：抽完 10 個徽章直接回主選單，上面跳「選擇顯示模式」（A06～A08 被當成轉蛋動畫連點 60 次） ---
L29 = os.path.join(ROOT, "tools", "fixtures", "gacha_signin", "live1129")
for n in ("a06_after_draw10_display_mode", "a08_after_draw10_display_mode"):
    dm = json.load(open(os.path.join(L29, n + ".vision.json"), encoding="utf-8"))
    check(f"{n}：認成「選擇顯示模式」", G.screen_of(dm) == "display_mode", G.screen_of(dm))
    m = {"seen_home": True, "drawing": True, "draw_cost": 10, "badges": 10, "result": "already"}
    a = G.signin_step(dm, m)
    check(f"{n}：抽轉蛋途中先選左邊「一覽」（不按關閉、不點空白）",
          a["kind"] == "tap" and "一覽" in a["why"] and abs(a["x"] - 0.267) < 0.05 and abs(a["y"] - 0.403) < 0.03, str(a))
    a = G.signin_step(dm, m)
    check(f"{n}：接著按「確定」", a["kind"] == "tap" and "確定" in a["why"] and abs(a["x"] - 0.224) < 0.03 and abs(a["y"] - 0.833) < 0.03, str(a))
    mm = {}
    w = [(G.S.common_step("display_mode", dm, mm) or {}).get("why", "") for _ in range(2)]
    check(f"{n}：別的腳本（common_step）也是一覽→確定", "一覽" in w[0] and "確定" in w[1], str(w))
    check(f"{n}：一直跳出來就停", [G.S.common_step("display_mode", dm, mm) for _ in range(5)][-1]["kind"] == "stop")
m = {"seen_home": True, "drawing": True, "draw_cost": 10, "badges": 10, "result": "already",
     "draws_done": 1, "draws_by": {"20": 1}, "home_name": "A03"}
a = G.signin_step(_a03, m)
check("抽完直接回到主選單 -> 這一抽記為已抽（推算剩 0），不點東西", a["kind"] == "wait" and m["draws_by"] == {"20": 1, "10": 1}
      and m["draws_done"] == 2 and m["badges"] == 0 and not m["drawing"] and m["draw_unverified"] == 1, f"{a} {m}")
a = G.signin_step(_a03, m)
check("接著就完成這個帳號（交給領獎）", a["kind"] == "done", str(a))

# 抽轉蛋過程的真實畫面（確認框、拉彈珠、結果）一張都不能被當成主選單或顯示模式彈窗，
# 不然「抽完直接回主選單」會在動畫中途就把這一抽算完
_dr = [f for f in glob.glob(os.path.join(ROOT, "tools", "fixtures", "rewards", "**", "*.vision.json"), recursive=True)]
_dr = [f for f in _dr if G.RW.draw_screen(json.load(open(f, encoding="utf-8")))]
_badhome = [os.path.basename(f) for f in _dr if G.screen_of(json.load(open(f, encoding="utf-8"))) in ("home", "display_mode")]
check(f"抽轉蛋過程 {len(_dr)} 張真實畫面都不是主選單／顯示模式", len(_dr) >= 10 and not _badhome, str(_badhome))

# A10（11-29 11:53）：最後一抽後回到「一覽」冒險清單＋「解放條件」彈窗 -> 只按 OK，不點空白處
a10 = json.load(open(os.path.join(L29, "a10_after_draw10_adventure_list.vision.json"), encoding="utf-8"))
m = {"seen_home": True, "drawing": True, "draw_cost": 10, "badges": 10, "result": "already", "in_market": True}
a = G.signin_step(a10, m)
check("A10 冒險清單＋解放條件彈窗（抽轉蛋途中）-> 按 OK，不點空白處", a["kind"] == "tap" and "OK" in a["why"] and abs(a["y"] - 0.66) < 0.03, str(a))
a10b = [i for i in a10 if i["text"] not in ("OK", "解放條件")]     # 手動重建：OK 按掉後
a = G.signin_step(a10b, m)
check("彈窗關掉後的選單頁（抽轉蛋途中）-> 不點空白處（等或回主選單）", not (a["kind"] == "tap" and "空白" in a["why"]), str(a))
# 抽轉蛋過程的真實畫面在「抽轉蛋途中」不能被新規則當成選單頁（還是要點空白／拉彈珠）
_still = []
for f in _dr:
    it = json.load(open(f, encoding="utf-8"))
    mm = {"seen_home": True, "drawing": True, "draw_cost": 20, "badges": 30, "result": "already", "in_market": True}
    a = G.signin_step(it, mm)
    if "選單頁" in a.get("why", ""):
        _still.append(os.path.basename(f))
check("抽轉蛋過程的真實畫面不會被當成「回到選單頁」", not _still, str(_still))

check("暱稱 OCR 把 0 讀成 O（BO7）也算同一個帳號", G.S.name_matches("BO7", "B07") and G.S.name_matches("B07", "B07"))
check("不同帳號仍然不算同一個", not G.S.name_matches("B08", "B07") and not G.S.name_matches("3-01", "3-02"))

print(f"\n{'ALL TESTS PASSED' if not FAILS else str(len(FAILS)) + ' FAILED'}")
sys.exit(1 if FAILS else 0)
