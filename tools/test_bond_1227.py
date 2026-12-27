"""
刷羈絆：主手機停在商店首頁時自己回主選單、暫停滿 30 分鐘自動停止並關掉小帳遊戲（2026-12-27 使用者指定）。

  python3 tools/test_bond_1227.py

fixtures/bond/live1227/main16pm_shop：12/23 03:29:54 主手機真圖（.debug_captures/bond/main16pm/1223-032954_stop.png）的辨識結果；
main16pm_shop_loading：前一秒還沒載入完的同一頁。
"""
import os
import tempfile
TMP = tempfile.mkdtemp(prefix="ms_test_")
for _k in ("MS_LOCK_DIR", "MS_SHOTS_DIR", "MS_TEAM_DIR", "MS_CONSOLE_DATA"):   # 不寫進正式的鎖、紀錄、帳本；要在 import 專案模組之前
    os.environ[_k] = os.path.join(TMP, _k)
    os.makedirs(os.environ[_k], exist_ok=True)
os.environ["MS_ORB_LEDGER"], os.environ["MS_RANK_FILE"] = os.path.join(TMP, "orbs.json"), os.path.join(TMP, "ranks.json")
import json
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "tools"), ROOT]
import no_phone  # noqa: E402
no_phone.install()
import farm_bond as FB  # noqa: E402
import web_console as W  # noqa: E402
from ms.core import devices as D  # noqa: E402
from ms.core import runner as R  # noqa: E402
from ms.screens import common as S  # noqa: E402

FIX = os.path.join(ROOT, "tools", "fixtures", "bond")
FAILS, LOGS = [], []
FB.log = LOGS.append
REAL = time.time, time.sleep


def check(name, cond, detail=""):
    print(("ok  " if cond else "FAIL"), name, "" if cond else detail)
    if not cond:
        FAILS.append(name)


def load(name):
    return json.load(open(os.path.join(FIX, name + ".vision.json"), encoding="utf-8"))


def lb(t, x, y):
    return {"text": t, "x": x, "y": y}


# ======================================================================= A. 商店首頁：只有刷羈絆的主帳會自己回主選單
SHOP, LOADING = load("live1227/main16pm_shop"), load("live1227/main16pm_shop_loading")
main_mem = lambda: {"dev": "main16pm", "shop_home": True}


def steps(items, mem, n, step=S.joiner_step):
    out = []
    for _ in range(n):
        out.append(step(S.classify(items), items, mem))
    return out


check("商店真圖：畫面分類照舊是危險（其他腳本、小帳、房主都照舊停）", S.classify(SHOP) == "danger", S.classify(SHOP))
check("商店真圖：認得是商店首頁", S.shop_front(SHOP))
a, b = steps(SHOP, main_mem(), 2)
check("主帳在商店首頁：第一張先等、不點", a["kind"] == "wait", a)
check("　第二張還是 -> 只點底部「主選單」", b["kind"] == "tap" and abs(b["x"] - 0.085) < 0.01 and abs(b["y"] - 0.942) < 0.005 and "主選單" in b["why"], b)
for who, mem, st in (("小帳", {"dev": "iphone8"}, S.joiner_step), ("房主", {"dev": "ipad"}, lambda s, i, m: S.host_step(s, i, m, 2)),
                     ("主手機跑別的腳本", {"dev": "main16pm"}, S.joiner_step)):
    a = steps(SHOP, mem, 3, st)
    check(f"{who}看到商店：照舊全部停、不點", all(x["kind"] == "stop" and x.get("fatal") for x in a), a)
mem = main_mem()
seq = [x for _ in range(5) for x in steps(SHOP, mem, 2)]
taps = [x for x in seq if x["kind"] == "tap"]
last = next(x for x in seq if x["kind"] == "stop")
check("一直回到商店：最多點 3 次，之後只有主帳退出（不停別台）", len(taps) == 3 and not last.get("fatal") and "主帳" in last["why"], (len(taps), last))

# 購買確認、接關、寶珠不足、iOS 付款單、底部分頁被蓋住：一律照舊停
base = [i for i in SHOP]
no_tabs = [i for i in SHOP if i["y"] < 0.93]
for name, items in (("購買確認框（是／否）", base + [lb("要購買嗎？", .5, .45), lb("是", .35, .6), lb("否", .65, .6)]),
                    ("只有 OK 的彈窗", base + [lb("購買完成", .5, .45), lb("OK", .5, .6)]),
                    ("單獨的「購買」鈕", base + [lb("購買", .5, .6)]),
                    ("取消／關閉", base + [lb("取消", .3, .6)]),
                    ("價格 NT$", base + [lb("NT$ 330", .8, .5)]),
                    ("寶珠不足", base + [lb("寶珠不足", .5, .5)]),
                    ("接關", base + [lb("接關", .5, .5)]),
                    ("繼續挑戰", base + [lb("繼續挑戰？", .5, .5)]),
                    ("持有寶珠", base + [lb("目前持有寶珠", .5, .5)]),
                    ("App Store 付款單", base + [lb("App Store", .2, .55), lb("以側邊按鈕確認", .5, .93)]),
                    ("是否併成一段", base + [lb("是 否", .5, .6)]), ("購買 取消併成一段", base + [lb("購買 取消", .5, .6)]),
                    ("330元", base + [lb("330元", .5, .5)]), ("¥1,480", base + [lb("購買寶珠50個 ¥ 1,480", .5, .5)]),
                    ("要使用5個寶珠嗎？", base + [lb("要使用5個寶珠嗎？", .5, .5)]), ("同意", base + [lb("同意", .5, .7)]),
                    ("確認", base + [lb("確認", .5, .7)]), ("返回", base + [lb("返回", .5, .7)]), ("Touch ID", base + [lb("Touch ID", .5, .7)]),
                    ("底部分頁看不到", no_tabs),
                    ("左上不是「商店」（購買寶珠的下一頁）", [lb("購買寶珠", .15, .184) if i["text"] == "商店" and i["y"] < .3 else i for i in SHOP])):
    got = steps(items, main_mem(), 4)
    check(f"主帳：{name} -> 全部停、一次都不點", not S.shop_front(items) and not any(x["kind"] == "tap" for x in got) and got[-1]["kind"] == "stop" and got[-1].get("fatal"), got)
real_continue = [lb("繼續挑戰？", .5, .4), lb("寶珠1個 全員復活！", .5, .5), lb("目前持有寶珠", .5, .6)]
a = steps(real_continue, main_mem(), 1)[0]
check("主帳：戰鬥中的接關畫面 -> 第一張就全部停", a["kind"] == "stop" and a.get("fatal"), a)

# 商店只辨識到一半（標題和分頁在、選單字沒讀到）：先等，不急著全停；一直這樣才停
half = [i for i in SHOP if (i["y"] < 0.25 or i["y"] > 0.88 or i["text"] == "購買寶珠") and i["text"] != "綜合交換所"]
a = steps(half, main_mem(), 4)
check("商店只讀到一半：先等、不點；連續 4 張還認不出才停", [x["kind"] for x in a] == ["wait"] * 3 + ["stop"] and a[-1].get("fatal"), a)
for t in ("寶珠120個限定禮包", "只要330元", "返回的英雄禮包", "超值 ¥1,480"):
    a = steps(SHOP + [lb(t, .5, .3)], main_mem(), 2)
    check(f"上方輪播橫幅的廣告詞「{t}」不算彈窗", [x["kind"] for x in a] == ["wait", "tap"], a)
check("　橫幅那一帶出現接關、付款字樣：照舊全停", all(steps(SHOP + [lb(t, .5, .3)], main_mem(), 1)[0].get("fatal") for t in ("接關", "付款方式", "寶珠不足", "App Store")))
mem = main_mem()
a = steps(SHOP + [lb("連線中", .5, .5)], mem, 8) + steps(SHOP, mem, 2)
check("商店上面疊著「連線中」：一直等、不點，也不用掉次數；連完照舊", [x["kind"] for x in a] == ["wait"] * 9 + ["tap"] and mem["shop_taps"] == 1, a)
BAR = [lb("03:29", .177, .034), lb("5G", .797, .036), lb("95", .87, .035)]        # 過場：只讀到狀態列
mem = main_mem()
a = steps(SHOP, mem, 2) + steps(BAR, mem, 6)
check("點完主選單後的過場只讀到狀態列：不點中央（那裡是「購買限定禮包」）", [x["kind"] for x in a] == ["wait", "tap"] + ["wait"] * 6, a)
mem = main_mem()
a = steps(SHOP, mem, 1) + steps(BAR, mem, 6)
check("　還沒點、只看到一張商店就過場：也不點中央", all(x["kind"] == "wait" for x in a), a)
mem = main_mem()
a = steps(SHOP, mem, 1) + steps(LOADING, mem, 1) + steps(SHOP, mem, 2)
check("中間離開過商店：重新連看兩張才點", [x["kind"] for x in a] == ["wait"] * 3 + ["tap"], a)
mem = main_mem()
a = steps(BAR, mem, 3)
check("主帳一開場認不出：前兩張先等，第三張才當開場動畫", [x["kind"] for x in a] == ["wait", "wait", "tap"], a)
part = [lb("禮物轉蛋", .495, .77), lb("怪物", .25, .943)]
a = steps(part, main_mem(), 6)
check("　讀得到商店或分頁的字：一直不點中央", all(x["kind"] == "wait" for x in a), (S.classify(part), a))
a = steps(BAR, {"dev": "iphone8"}, 1)
check("小帳剛開遊戲：照舊第一張就點中央跳過動畫", a[0]["kind"] == "tap" and a[0]["y"] == 0.55, a)
check("商店還沒載入完（前一秒的真圖）：其他選單頁，照舊先等", S.classify(LOADING) == "menu_other" and steps(LOADING, main_mem(), 1)[0]["kind"] == "wait")


# 整條流程：主帳在 play_round 看到商店 → 回主選單 → 繼續點「參加多人遊玩」，整輪沒有停
class MainDev:
    name, guard_app, last_png, orbs, rect = "main16pm", True, "", None, (0, 0, 1, 1)
    can_switch = cheap_look = False
    profile = D.PROFILES["main16pm"]
    mean_rgb = D.Device.mean_rgb

    def __init__(self):
        self.page, self.taps = SHOP, []

    def in_game(self):
        return True

    def look(self):
        return self.page

    def tap(self, x, y, why=""):
        self.taps.append((round(x, 3), round(y, 3), why))
        if "商店首頁" in why:
            self.page = HOME
        elif "參加多人遊玩" in why:
            FB.STOP.set()                    # 走到這裡就夠了

    def keep(self, t):
        return t

    def aspect(self):
        return 0.46


HOME = [lb("K.L", .072, .112), lb("冒險", .5, .79), lb("參加多人遊玩", .793, .833), lb("任務", .2, .833), lb("主選單", .085, .942), lb("商店", .417, .942)]
clock = [1000.0]


def fake_sleep(s):
    clock[0] += s


def fake_now():
    clock[0] += 0.01
    return clock[0]


json.dump({"mode": "auto"}, open(FB.CONFIG, "w"))
FB.STOP.clear(); FB.NO_MAIN.clear(); FB.MAIN_ACTIVE.set()
FB.ACTIVE_SMALLS.clear(); FB.ACTIVE_SMALLS.add("iphone8")
FB.ROOM.update({"id": 5, "players": 4, "entered": {}, "main_used": 4, "main_rooms": set()})
md, why = MainDev(), ""
time.time, time.sleep = fake_now, fake_sleep
try:
    FB.play_round(md, "main", [3])
except FB.RoundFailed as e:
    why = str(e)
finally:
    time.time, time.sleep = REAL
check("主帳整條流程：商店 → 主選單 → 參加多人遊玩，共點 2 下", [t[2][:4] for t in md.taps] == ["商店首頁", "主選單："] and why == "已停止", (md.taps, why))
FB.STOP.clear()

# 暫停中：主手機在商店，不動它；按了繼續才回主選單
json.dump({"mode": "auto", "paused": True}, open(FB.CONFIG, "w"))
md, why, looks = MainDev(), "", [0]


def look_paused(real=md.look):
    looks[0] += 1
    if looks[0] == 60:                       # 超過「畫面卡住」的 40 張
        look_paused.taps = list(md.taps)
        json.dump({"mode": "auto", "paused": False}, open(FB.CONFIG, "w"))
    return real()


md.look = look_paused
time.time, time.sleep = fake_now, fake_sleep
try:
    FB.play_round(md, "main", [3])
except FB.RoundFailed as e:
    why = str(e)
finally:
    time.time, time.sleep = REAL
look_bar = [SHOP] * 3 + [BAR] * 8
json.dump({"mode": "auto", "paused": True}, open(FB.CONFIG, "w"))
mb = MainDev()


def look_then_bar():
    if len(look_bar) == 9:                   # 暫停時在商店；按繼續的同時畫面進到過場
        json.dump({"mode": "auto", "paused": False}, open(FB.CONFIG, "w"))
    if len(look_bar) == 1:
        FB.STOP.set()
    return look_bar.pop(0)


mb.look = look_then_bar
FB.STOP.clear()
time.time, time.sleep = fake_now, fake_sleep
try:
    FB.play_round(mb, "main", [3])
except FB.RoundFailed:
    pass
finally:
    time.time, time.sleep = REAL
check("暫停時在商店、按繼續後的過場只讀到狀態列：不點中央", not mb.taps, mb.taps)
FB.STOP.clear()
check("暫停中主手機在商店：不點、也不會被當成卡住", look_paused.taps == [], look_paused.taps)
check("　按繼續後才回主選單、繼續", [t[2][:4] for t in md.taps] == ["商店首頁", "主選單："] and why == "已停止", (md.taps, why))
FB.STOP.clear()


# ======================================================================= B. 暫停滿 30 分鐘：停止、關小帳遊戲
def run_pause(script, limit=4000, fight=lambda t: False):
    """script(t)：第 t 秒 bond_config 的內容（None＝檔案讀不到）；fight(t)：那時有沒有小帳在打。回傳停下來時是第幾秒（沒停就 None）。"""
    if os.path.exists(FB.STOPFILE):
        os.remove(FB.STOPFILE)
    clock[0] = 1000.0
    FB.STOP.clear(); FB.PAUSED_OUT.clear(); R.END_NOTES.clear(); LOGS.clear()
    FB.STATE.clear(); FB.STATE.update({"devices": {}, "started": 0})
    seen = []

    def write():
        c = script(clock[0] - 1000)
        if c is None:
            open(FB.CONFIG, "w").write("{")
        else:
            json.dump(c, open(FB.CONFIG, "w"))
        seen.append((clock[0] - 1000, json.load(open(FB.STATUS)).get("pause_until") if os.path.exists(FB.STATUS) else None))

    def sleep(s):
        clock[0] += s
        if clock[0] - 1000 > limit:
            FB.STOP.set()
        (FB.FIGHTING.add if fight(clock[0] - 1000) else FB.FIGHTING.discard)("iphone8")
        write()
    if os.path.exists(FB.STATUS):
        os.remove(FB.STATUS)
    write()
    time.time, time.sleep = lambda: clock[0], sleep
    try:
        FB.watch_pause()
    finally:
        time.time, time.sleep = REAL
    return (round(clock[0] - 1000) if FB.PAUSED_OUT.is_set() else None), seen


P, G = {"mode": "auto", "paused": True}, {"mode": "auto", "paused": False}
t, seen = run_pause(lambda s: P if s >= 100 else G)
check("暫停滿 30 分鐘 -> 停止", t is not None and 1898 <= t <= 1904 and FB.STOP.is_set(), t)
check("　寫了停止檔：收尾中按開始，指揮艙會說還在收尾", os.path.exists(FB.STOPFILE) and "BOND_STOPFILE" in open(os.path.join(ROOT, "web_console.py"), encoding="utf-8").read())
check("　日誌、結束原因寫清楚", any("30 分鐘" in x for x in LOGS) and any("30 分鐘" in x for x in R.END_NOTES), (LOGS, R.END_NOTES))
check("　狀態檔有自動停止的時間（指揮艙顯示用）", any(u and abs(u - 2900) < 4 for _, u in seen), seen[-3:])
t, seen = run_pause(lambda s: P if s < 1700 or s >= 1710 else G, 3400)
check("29 分鐘時按了繼續、又暫停 -> 重新算 30 分鐘", t is None, t)
t, _ = run_pause(lambda s: P if s < 1700 or s >= 1710 else G)
check("　第二次暫停滿 30 分鐘才停", t and 3508 <= t <= 3514, t)
t, seen = run_pause(lambda s: G if s >= 600 else P)
check("10 分鐘就繼續 -> 不停，狀態檔的時間拿掉", t is None and seen[-1][1] is None, (t, seen[-1]))
t, _ = run_pause(lambda s: None if 900 <= s <= 905 else P)
check("中間有幾秒讀不到設定檔 -> 不算按了繼續", t and 1798 <= t <= 1804, t)
t, _ = run_pause(lambda s: P, fight=lambda s: 1700 <= s < 2000)
check("滿 30 分鐘時剛好有小帳在打 -> 等它打完才停", t and 2000 <= t <= 2004, t)
t, _ = run_pause(lambda s: P, fight=lambda s: s >= 1700)
check("　小帳手機整個卡死、一直算在打 -> 最多再等 15 分鐘就停", t and 2698 <= t <= 2704, t)
FB.FIGHTING.clear()
t, _ = run_pause(lambda s: G)
check("沒有暫停 -> 不停", t is None, t)


class Phone:
    def __init__(self, ok=True):
        self.closed, self.ok = 0, ok

    def close_game(self):
        self.closed += 1
        if not self.ok:
            raise RuntimeError("SSH 斷線")


class Dev:
    can_switch = cheap_look = guard_app = False

    def __init__(self, name, ok=True):
        self.name, self.released, self.order = name, 0, []
        if name.startswith("iphone"):
            self.m = Phone(ok)

    def front_app(self, reconnect=True):
        return D.GAME_APP

    def close(self):
        self.released += 1
        ORDER.append(self.name)
        self.order.append(getattr(self, "m", None) and self.m.closed)


ORDER = []


import msctl  # noqa: E402
msctl.sync_pending = lambda log_fn=None: 0
FB.small_reachable = lambda n: True
FB.battle_review.log_batch = lambda *a: None
FB.CLI.check = lambda *a: None
FB.subprocess.run = lambda a, **k: type("R", (), {"returncode": 1, "stdout": "", "stderr": ""})()


def full(timeout, ok8=True):
    """跑一次 main()：小帳迴圈裡暫停逾時（或一般停止）。回傳各裝置。"""
    devs = {}
    json.dump({"mode": "auto", "small_devices": ["iphone8", "iphonexs"]}, open(FB.CONFIG, "w"))
    FB.STOP.clear(); FB.PAUSED_OUT.clear(); FB.NO_MAIN.clear(); FB.CLOSED.clear(); R.END_NOTES.clear(); LOGS.clear(); ORDER.clear()
    if os.path.exists(FB.STOPFILE):
        os.remove(FB.STOPFILE)

    def opener(n, *a, **k):
        devs[n] = Dev(n, ok8 if n == "iphone8" else True)
        return devs[n]

    def small(d, s, o):
        if timeout:
            FB.PAUSED_OUT.set()
            R.note_end("刷羈絆", FB.PAUSE_END)
        FB.STOP.set()
    save = FB.open_device, FB.small_loop, FB.host_loop, FB.main_loop
    FB.open_device, FB.small_loop, FB.host_loop, FB.main_loop = opener, small, lambda *a: None, lambda *a: None
    sys.argv = ["farm_bond.py"]
    try:
        FB.main()
    finally:
        FB.open_device, FB.small_loop, FB.host_loop, FB.main_loop = save
        FB.STOP.set()
    return devs


d = full(True)
check("暫停逾時收尾：兩台小帳的遊戲都關掉，而且在釋放之前", [d[n].order for n in ("iphone8", "iphonexs")] == [[1], [1]], {n: x.order for n, x in d.items()})
check("　iPad、主手機沒有關遊戲這個動作，四台都有收尾", all(x.released == 1 for x in d.values()) and not hasattr(d["ipad"], "m"), {n: x.released for n, x in d.items()})
check("　先收 iPad、主手機，再關小帳（小帳手機卡住也不會一直佔著主手機）", set(ORDER[:2]) == {"ipad", "main16pm"} and set(ORDER[2:]) == {"iphone8", "iphonexs"}, ORDER)
line = LOGS[-1]
check("　最後一行帶出原因", "刷羈絆結束" in line and "30 分鐘" in line, line)
marks = W.end_notes(line)
check("　指揮艙讀得到原因，不會當成手機存檔的問題", marks and "30 分鐘" in marks[0][1] and W.PHONE_SAVE_KEY not in line, marks)
d = full(True, ok8=False)
check("一台關不掉：寫日誌、另一台照樣關、都有釋放", d["iphonexs"].order == [1] and d["iphone8"].released == 1 and any("[iphone8] 遊戲關不掉" in x for x in LOGS) and "請手動關" in LOGS[-1], LOGS[-6:])
d = full(False)
check("一般停止：不多關遊戲（照舊）", d["iphone8"].order == [0] and d["iphonexs"].order == [0], {n: x.order for n, x in d.items()})

FB.CLOSE_GAME_S, hang = 0.3, Phone.close_game
Phone.close_game = lambda self: time.sleep(3) if not self.ok else hang(self)
t0 = time.time()
d = full(True, ok8=False)
check("SSH 卡住：等到上限就照樣收尾，寫請手動關", time.time() - t0 < 2.5 and all(x.released == 1 for x in d.values()) and "請手動關" in LOGS[-1], (time.time() - t0, LOGS[-4:]))
Phone.close_game = hang

# 真的 small_loop：打完那場 → 存回 → 記帳本 → 才輪到關遊戲（暫停逾時）；iPad 帶 MS_KEEP_IPAD 不釋放看 test_devlock
SEQ = []


class RealPhone(Phone):
    state = os.path.join(TMP, "none.state")

    def switch(self, path, **k):
        SEQ.append("換帳號")
        return False

    def saveback(self, p):
        assert FB.STOP.is_set()
        SEQ.append("存回")

    def kill_game(self):
        SEQ.append("關遊戲（沒打完）")

    def close_game(self):
        SEQ.append("關遊戲")


def run_real(play):
    SEQ.clear()
    acc = {"path": "1 羈絆主力/T01 (100000001)", "name": "T01", "id": "100000001"}
    keep = FB.play_round, FB.claim_account, FB.ledger_mark, FB.R.sync_safe, FB.R.mark_left, FB.Device if hasattr(FB, "Device") else None, time.sleep
    given = []
    FB.play_round = play
    FB.claim_account = lambda *a: None if given else (given.append(1) or acc)
    FB.ledger_mark = lambda rec, st, **k: SEQ.append("記" + st)
    FB.R.sync_safe = lambda *a: SEQ.append("同步")
    FB.R.mark_left = lambda *a: SEQ.append("記離開")
    time.sleep = lambda s: None
    dv = Dev("iphone8"); dv.m = RealPhone()
    FB.STOP.clear(); FB.PAUSED_OUT.clear(); FB.NO_MAIN.set(); FB.MAIN_ACTIVE.clear(); FB.SMALLS_ALIVE[0] = 1
    try:
        FB.small_loop(dv, [2], False)
        FB.close_small_games([dv])
    finally:
        FB.play_round, FB.claim_account, FB.ledger_mark, FB.R.sync_safe, FB.R.mark_left, _, time.sleep = keep
        FB.STOP.set(); FB.NO_MAIN.clear()
    return list(SEQ)


def played(*a, **k):
    FB.STOP.set()                             # 打完那一刻剛好逾時
    return {"shots": 1, "secs": 60, "name_ok": True, "started": 1000.0}


def stopped(*a, **k):
    FB.STOP.set()
    raise FB.RoundFailed("已停止")


got = run_real(played)
check("打完剛好逾時：存回、記完成、同步都做完，最後才關遊戲", got == ["換帳號", "存回", "記done", "同步", "關遊戲"], got)
got = run_real(stopped)
check("停在主選單逾時：不存回、不記失敗、記下離開時的存檔，再關遊戲", got == ["換帳號", "關遊戲（沒打完）", "記離開", "關遊戲"], got)

# 代打：打完正在釋放手機時收到停止、或按兩次停止，釋放都要做完
import subprocess as _sp  # noqa: E402
CODE = """
import os, signal, sys, time, types
sys.path[:0] = [%r]
me = os.getpid()
class C:
    def release_owner(self):
        for _ in range(3):
            os.kill(me, signal.SIGTERM); time.sleep(0.05)
        print("釋放完成", flush=True)
m = types.ModuleType("ms_pilot.core.client"); m.iPhoneClient = C
sys.modules["ms_pilot.core.client"] = m
b = types.ModuleType("bond_devices"); b.devlock = lambda: types.SimpleNamespace(hold_device=lambda *a: None)
sys.modules["bond_devices"] = b
import assist
assist._write_json = lambda *a: None
assist.Recorder = lambda *a: types.SimpleNamespace(log_path="x")
def battle(*a):
    if %r: os.kill(me, signal.SIGTERM); time.sleep(1)
    return "LOSE"
assist.run_battle = battle
sys.argv = ["assist.py", "--in-battle"]
assist.main()
"""
real_run = __import__("importlib").reload(_sp).run
for name, mid in (("打到一半按停止、收尾中又按", True), ("自己打完、釋放中才按停止", False)):
    r = real_run([sys.executable, "-c", CODE % (ROOT, mid)], capture_output=True, text=True, cwd=ROOT, timeout=60, env=dict(os.environ))
    check(f"代打{name}：手機照樣釋放完", "釋放完成" in r.stdout, (r.stdout[-300:], r.stderr[-600:]))

print("全部通過" if not FAILS else f"{len(FAILS)} 項失敗：{FAILS}")
sys.exit(1 if FAILS else 0)
