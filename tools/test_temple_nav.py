"""
刷神殿（nav.source＝temple）：導航、體力罐、轉出設定、整場串接、刷羈絆跳過「果實還沒選完」的帳號。
用 2027-01-01 iPhone 8 A11 的真實畫面重播（tools/fixtures/temple/live0101）。

  python3 tools/test_temple_nav.py
"""
import glob
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "tools"), ROOT]
_TMP = tempfile.mkdtemp()
for _k in ("MS_LOCK_DIR", "MS_SHOTS_DIR", "MS_CONSOLE_DATA"):
    os.environ[_k] = os.path.join(_TMP, _k)
    os.makedirs(os.environ[_k])
import no_phone  # noqa: E402
no_phone.install()
import farm_bond as FB  # noqa: E402
import farm_event as FE  # noqa: E402
from ms.battle import loop as BL  # noqa: E402
from ms.battle import tactics as TC  # noqa: E402
from ms.core import team_snap as TS  # noqa: E402
from ms.screens import common as S  # noqa: E402
from ms.screens import event as E  # noqa: E402
from ms.screens import fruit as F  # noqa: E402

FAILS, LOGS = [], []
LIVE = os.path.join(ROOT, "tools", "fixtures", "temple", "live0101")
BOND = os.path.join(ROOT, "tools", "fixtures", "bond")
DEMO = os.path.join(ROOT, "tools", "fixtures", "training", "demo", "iphone8")
KEY = "1 羈絆主力/A11 (771011168)"
for _n in ("LEDGER", "STATUS", "STOPFILE", "PAUSEFILE", "BOARD_DIR", "FRUIT_DIR"):
    setattr(FE, _n, os.path.join(_TMP, _n))
FE.log = LOGS.append
GEN = E.STAGES["temple_gensei"]


def check(name, cond, detail=""):
    print(("ok  " if cond else "FAIL"), name, "" if cond else detail)
    if not cond:
        FAILS.append(name)


def rd(p):
    d = json.load(open(p, encoding="utf-8"))
    return d.get("items") if isinstance(d, dict) else d


live = lambda n: rd(os.path.join(LIVE, n + ".json"))
bond = lambda n: rd(os.path.join(BOND, n + ".vision.json"))
demo = lambda n: rd(os.path.join(DEMO, n + ".vision.json"))


def act(items, mem=None, tgt=GEN, looks=6, pol=None):
    mem = mem if mem is not None else {}
    mem.setdefault("acc", {"target": tgt, **({"fruit_policy": pol} if pol else {})})
    mem.setdefault("dev", "iphone8")
    a = {}
    for _ in range(looks):
        a = E.TEMPLE.step(E.TEMPLE.classify(items), items, mem)
        if a["kind"] != "wait":
            break
    return a


near = lambda a, x, y: a["kind"] == "tap" and abs(a["x"] - x) < 0.01 and abs(a["y"] - y) < 0.01

# ---------- 隊伍：用當下選好的，鎖定後整輪不變（2027-01-01） ----------
TEAM_JPG = os.path.join(LIVE, "45.jpg")                                       # 隊伍頁的真圖：第一位是千早
OTHER_PNG = os.path.join(DEMO, "121738.png")                                  # 別的隊伍頁的真圖（同一種版面）：第一位是別的角色
FACE, FACE2 = TS.face(TEAM_JPG, (0, 0, 1, 1), live("45")), TS.face(OTHER_PNG, (0, 0, 1, 1), demo("121738"))
BIND = {"team": "隊伍1", "leader": "千早", "face": FACE}
TOP = os.path.join(F.data_dir(), F.TOP10_NAME)


def top10(rec=None, **kw):
    """讀 TOP10 的結果檔；None＝沒讀過。"""
    if os.path.exists(TOP):
        os.remove(TOP)
    if rec is not None:
        json.dump({KEY: dict({"time": "2027-01-01 22:00:00", "character": rec["leader"], "team": rec["team"], "face": rec["face"], "sets": [["同族加擊"]], "raw": []}, **kw)}, open(TOP, "w"))


top10(BIND)          # 下面用 --fruit-sets 的都照這次 TOP10 綁定


def team_run(wanted_team, mode, teams, tgt=None):
    """依序看隊伍頁（手動改隊伍名稱），回 (動作, target)。"""
    tgt = tgt if tgt is not None else dict(GEN)
    m = {"acc": {"target": tgt, "key": KEY, "fruit_policy": {"mode": mode, "wanted": dict(BIND, sets=[["同族加擊"]], team=wanted_team), "png": lambda: TEAM_JPG}}}
    out = []
    for t in teams:
        it = [dict(i, text=t) if i["text"] == "隊伍1" else i for i in live("45")]
        out.append(E.temple_team(it, m))
    return out, tgt


o, t = team_run("", "observe", ["隊伍2", "隊伍2"])
check("隊伍：連續兩張都是隊伍2 才記下來", o[0]["kind"] == "wait" and o[1] is None and t["team"] == "隊伍2" and GEN["team"] == "", (o, t["team"]))
o, t = team_run("", "observe", ["隊伍2", "隊伍7", "隊伍7"])
check("隊伍：讀到不一樣就重數", [x and x["kind"] for x in o] == ["wait", "wait", None] and t["team"] == "隊伍7", o)
o, t = team_run("", "observe", [""] * 9)
check("隊伍：一直讀不到就停，不出擊", o[-1]["kind"] == "stop", o[-1])
o, t = team_run("隊伍1", "pick", ["隊伍2", "隊伍2"])
check("隊伍：刷到就選，但不是設定果實時的那一隊：停", o[1]["kind"] == "stop" and "隊伍1" in o[1]["why"], o)
o, t = team_run("隊伍1", "observe", ["隊伍2", "隊伍2"])
check("隊伍：只記錄就不管是哪一隊", o[1] is None, o)
o, t = team_run("隊伍1", "pick", ["隊伍1", "隊伍1"])
check("隊伍：一樣就往下走", o[1] is None, o)
m2 = {"acc": {"target": dict(GEN, team="隊伍1")}}
it2 = [dict(i, text="隊伍2") if i["text"] == "隊伍1" else i for i in live("45")]
check("隊伍：第二場變成別隊：不出擊", [E._temple_step("team", it2, m2)["kind"] for _ in range(2)][-1] == "stop")

# ---------- 關卡檔 ----------
check("關卡檔：神殿、房間、隊伍照當下選的、智慧瞄準、不吃體力罐、不開道具", (GEN["source"], GEN["temple"], GEN["room"], GEN["team"], GEN["aim"], GEN["stamina_cans"], GEN["items"])
      == ("temple", "原生神殿", "時之間", "", "smart", False, {"chest": False, "hp10": False}), GEN)
check("A11 隊伍1 的球型和神祕怪物一樣", GEN["ball_types"] == E.STAGES["ny_phantom"]["ball_types"]
      and [TC.ball_kind(dict(GEN, team="隊伍1"), n, KEY, "bounce")[0] for n in (1, 2, 3, 4)] == ["bounce", "pierce", "bounce", "bounce"])
check("其他關卡的體力罐照舊跟著指揮艙開關", E.STAGES["roa"]["stamina_cans"] == (E._config().get("allow_stamina_cans") is not False))

# ---------- 分類：只有神殿的轉接物件會細分，原本的 classify 不變 ----------
want = {"04_temple": "temple_list", "18_gensei": "temple_list", "27": "temple_list", "40": "temple_list", "17_close": "temple_list", "14_list": "temple_excl",
        "15_list": "temple_excl", "16_list": "temple_excl", "03_adv": "quest_grid", "28": "quest_grid", "41": "play_type", "42": "menu_other", "43": "helper",
        "45": "team", "19_detail": "stage_detail", "05_help": "menu_other", "12_out": "menu_other", "29_home": "home"}
got = {n: E.TEMPLE.classify(live(n)) for n in want}
check("今天的畫面都認得", got == want, {k: v for k, v in got.items() if v != want[k]})
check("原本的 classify 不會回新的畫面名（連線、書庫不受影響）", not {E.classify(rd(p)) for p in glob.glob(os.path.join(LIVE, "*.json"))} & {"temple_list", "temple_excl"})
old = rd(os.path.join(BOND, "ui_1222", "iphone8_hero.vision.json"))
check("12/22 的神殿清單也認得", E.TEMPLE.classify(old) == "temple_list")

# ---------- 導航 ----------
for n in ("03_adv", "28", "38"):
    check(f"{n}：點格子上的「英雄神殿」，不是上面的輪播廣告", near(act(live(n)), 0.593, 0.432), act(live(n)))
ad = [i for i in live("03_adv") if i["text"] != "英雄神殿"] + [{"text": "英雄神殿中保證出現機會地圖！", "x": 0.5, "y": 0.24}, {"text": "英雄神殿", "x": 0.4, "y": 0.22}]
check("只剩廣告上的「英雄神殿」（手動重建）：不點、停", act(ad)["kind"] == "stop", act(ad))
check("清單收合：點「原生神殿」", near(act(live("04_temple")), 0.240, 0.561), act(live("04_temple")))
m = {}
a = [act(live("04_temple"), m, looks=1) for _ in range(5)]
check("剛點過先等展開，不會馬上再點（會收起來）", [x["kind"] for x in a] == ["wait", "tap", "wait", "wait", "wait"], a)
for n in ("18_gensei", "27", "40"):
    check(f"{n}：展開了 → 點「時之間」", near(act(live(n)), 0.147, 0.392), act(live(n)))
other = dict(GEN, temple="光明神殿", title_kw="光明神殿", list_kw=("光明神殿",))
a = act(live("18_gensei"), tgt=other)
check("目標是光明神殿：原生的時之間不點，往下捲找", a["kind"] == "swipe", a)
check("清單橫幅「光明神殿 特級L之園」不算光明神殿", act(live("04_temple"), tgt=other)["kind"] == "swipe")
m = {}
ks = [act(live("04_temple"), m, tgt=dict(other, temple="黃金神殿"), looks=3)["kind"] for _ in range(13)]
check("一直找不到：捲完就停", ks == ["swipe"] * 12 + ["stop"], ks)
check("選擇遊玩類型：單人", near(act(live("41")), 0.271, 0.591))
m = {}
check("載入中的空頁（42）：只等", [act(live("42"), m, looks=1)["kind"] for _ in range(6)] == ["wait"] * 6)
a = act(live("43"))
check("選幫手：大家的過關怪物第一位（階級 74），不是自己的", a["kind"] == "tap" and "階級：74" in a["why"] and 0.77 < a["y"] < 0.83, a)
check("隊伍頁：神殿、房間、隊伍都對 → 出擊", near(act(live("45")), 0.5, 0.812), act(live("45")))
for name, tgt in (("神殿不對", other), ("房間不對（時之間 壹）", dict(GEN, difficulty="時之間 壹")), ("隊伍不對", dict(GEN, team="隊伍2"))):
    a = act(live("45"), tgt=tgt, looks=10)
    check(f"隊伍頁{name}：不出擊、停", a["kind"] == "stop", a)
check("幫手頁神殿不對：不選、停", act(live("43"), tgt=other, looks=10)["kind"] == "stop")
st = rd(os.path.join(ROOT, "tools/fixtures/bond/ipad_stamina.vision.json"))
check("體力不夠（真實體力框）：不吃罐、停", act(st)["kind"] == "stop" and "體力罐" in act(st)["why"], act(st))
check("過關後回到神殿清單：打完", act(live("18_gensei"), {"cleared": True, "battled": True})["kind"] == "done")
check("打輸後回到神殿清單：算打輸", act(live("18_gensei"), {"defeated": True, "battled": True})["kind"] == "lost")

# ---------- 轉出設定（一般神殿 ON 才看；原生展開後 OFF） ----------
png14 = lambda n: (lambda: os.path.join(LIVE, n + ".jpg"))
P = lambda *sets, **k: dict({"key": KEY, "mode": "pick", "wanted": F.make_wanted([list(s) for s in sets]), "png": lambda: None, "rect": (0, 0, 1, 1), "log": LOGS.append}, **k)
pol = P(["同族加擊", "同族加擊速"])
check("原生神殿（OFF）：不看出現一覽，直接進", near(act(live("18_gensei"), pol=pol), 0.147, 0.392) and pol["excl_done"] == "OFF")
on = [dict(i, text="ON") if i["text"] == "OFF" else i for i in live("18_gensei")]      # 手動重建：把 OFF 改成 ON
for name, sets, stop_ in (("同族加擊已排除", ["同族加擊"], True), ("將命削減還會出現", ["將命削減"], False)):
    pol, m = P(sets), {}
    a = act(on, m, pol=pol)
    check(f"轉出設定 ON（手動重建，{name}）：打開出現一覽", near(a, 0.807, 0.196), a)
    pol["png"] = png14("14_list")
    a = act(live("14_list"), m)
    check("　第一張沒看完：往下捲", a["kind"] == "swipe", a)
    pol["png"] = png14("15_list")
    a = act(live("15_list"), m)
    check(f"　看完整張表（真實畫面）：{'停、寫明哪一種' if stop_ else '按關閉，不是重置'}", a["kind"] == "stop" and "同族加擊" in a["why"] if stop_ else near(a, 0.185, 0.869), a)
pol, m = P(["將命削減"]), {}
pol["png"] = png14("15_list")
ks = [act(live("15_list"), m, pol=pol, looks=1) for _ in range(20)]
check("出現一覽看不完整：停，不按重置", any(k["kind"] == "stop" for k in ks) and not any(k["kind"] == "tap" and k["x"] > 0.5 for k in ks), ks[-1])
pol, m = P(["將命削減"]), {}
off = lambda n: [dict(i, text="60/96") if F.exclusion_counter([i]) is not None else i for i in live(n)]      # 手動重建：把計數 67 改成 60
ks = []
for n in ("14_list", "15_list") * 8:
    pol["png"] = png14(n)
    ks.append(act(off(n), m, pol=pol, looks=1))
    if ks[-1]["kind"] == "stop":
        break
check("出現一覽：暗的格數和計數對不上（手動重建）：重讀、停，不按關閉進關", ks[-1]["kind"] == "stop" and not any(k["kind"] == "tap" for k in ks), ks)
pol = dict(P(["同族加擊"]), mode="observe")
check("觀察模式不看出現一覽", near(act(on, pol=pol), 0.147, 0.392))

# ---------- 登入時補選上次的果實 ----------
it = bond("fruit2/01_resume_prompt")
m = {"resume_risk": True}
a = act(it, m, pol=P(["同族加擊"]))
check("上次出錯、登入跳「再度執行英雄果實的資料處理」（真實畫面）：先記標記再按 OK，接著選", a["kind"] == "tap" and "接著選" in a["why"] and F.pending_get(KEY)["at"] == "fruit", a)
F.pending_clear(KEY)
check("　沒有 fruit_policy 的關卡：照舊停", E.step(E.classify(it), it, {"acc": {"target": E.STAGES["roa"]}, "resume_risk": True})["kind"] == "stop")

# ---------- 整場串接：play_plan（真實畫面，點一下換下一張；戰鬥不發射） ----------
CL = [5000.0]
BL.time.sleep = lambda s: None
_t = BL.time.time
BL.time.time = lambda: CL[0]
BL.EYES_DIR = os.path.join(_TMP, "eyes")
BL.deck_slot = lambda png, name: None
BL.R.Pacer = type("P", (), {"__init__": lambda s, *a, **k: None, "looked": lambda s, k: None, "tapped": lambda s, w, k: 0.0})
FR_PNG = lambda n: os.path.join(BOND, n + ".png")


class Dev:
    """frames：[(字, 圖, 要看幾次)…]；看幾次是 0 表示要點（或捲）一下才換下一張。"""
    name, can_switch, cheap_look, settle = "iphone8", False, True, 0.0

    def __init__(self, frames):
        self.frames, self.i, self.seen, self.taps, self.drags, self.last_png = frames, 0, 0, [], [], ""

    def look(self):
        CL[0] += 1.3
        if self.frames[self.i][2] and self.seen >= self.frames[self.i][2] and self.i + 1 < len(self.frames):
            self.i, self.seen = self.i + 1, 0
        self.seen += 1
        self.last_png = self.frames[self.i][1]
        return self.frames[self.i][0]

    def keep(self, tag): return ""

    def tap(self, x, y, why):
        self.taps.append(why)
        if not self.frames[self.i][2] and self.i + 1 < len(self.frames):
            self.i, self.seen = self.i + 1, 0

    def drag(self, a, b, ms, why, **k):
        self.drags.append((a, b, ms, why))
        if not self.frames[self.i][2] and self.i + 1 < len(self.frames):
            self.i, self.seen = self.i + 1, 0

    def aspect(self): return 750 / 1334


NAV = [(live("29_home"), "", 0), (live("03_adv"), "", 0), (live("04_temple"), "", 0), (live("18_gensei"), "", 0), (live("41"), "", 0), (live("42"), "", 3),
       (live("43"), "", 0), (live("45"), TEAM_JPG, 0)]
FIGHT = [(demo("121757"), "", 2), (demo("121902"), "", 1), (demo("121912"), "", 0)]
FRUIT = [(bond(f"fruit2/{n}"), FR_PNG(f"fruit2/{n}"), 0) for n in ("03_fruit", "04_after_yizhao", "05_after_select", "06_after_confirm")]
MENU = [(live("18_gensei"), "", 1)]


def plan(frames, n=1, key=KEY, name="", first=False, **fruit):
    FE.FRUIT.clear()
    FE.FRUIT.update(fruit)
    LOGS.clear()
    FE.R.END_NOTES.clear()
    dev = Dev(frames)
    dev.m = type("M", (), {"confirm_account": staticmethod(lambda k: None)})()
    try:
        return FE.play_plan(dev, [("temple_gensei", n)], key, name, name_first=first), dev
    except FE.RoundFailed as e:
        return f"{e}", dev


r, dev = plan(NAV + FIGHT + FRUIT + MENU)
check("觀察模式整場（真實畫面）：英雄神殿 → 原生神殿 → 時之間 → 單人 → 幫手 → 出擊 → 結算 → 依照原樣 → 選定 → OK → OK → 回清單", r == (1, 1) and [w[:8] for w in dev.taps]
      == ["主選單：冒險", "冒險分類：英雄神"[:8], "英雄神殿：展開「"[:8], "原生神殿：時之間"[:8], "選擇遊玩類型：單"[:8], "選擇幫手：大家的"[:8], "選擇隊伍：出擊", "結算：點畫面跳過"[:8],
          "英雄果實：依照原"[:8], "英雄果實：選定此"[:8], "英雄果實：確認框"[:8], "英雄果實：已替換"[:8]], (r, dev.taps))
sv = glob.glob(os.path.join(_TMP, "FRUIT_DIR", "A11", "*"))
check("　果實頁的圖和判讀都存了；標記清掉了；沒有盲射", sorted(os.path.splitext(x)[1] for x in sv) == [".json", ".png"] and F.pending_get(KEY) is None and dev.drags == [], (sv, dev.drags))
r, dev = plan(NAV + FIGHT + FRUIT + MENU, n=5, mode="pick", sets="同族加擊+擊種加擊")
check("選取模式、已經集滿：打 1 場就提早結束、正常回傳（會存回），日誌最後一行寫得出來", r == (1, 5) and any("目標達成" in x for x in FE.R.END_NOTES), (r, FE.R.END_NOTES, LOGS[-5:]))
_NO = os.path.join(_TMP, "no_replace.json")          # 設定不准換掉特級L（預設准換）
json.dump({"A11": {"sets": [["熱血友擊", "同族加命擊"]], "mode": "pick", "allow_replace_top": False, **BIND}}, open(_NO, "w"))
r, dev = plan(NAV + FIGHT + FRUIT + MENU, n=5, wanted=_NO)
check("選取模式、設定不准換、裝著的特級L 擋住：1 場就停、寫明原因", r == (1, 5) and any("達不到目標" in x for x in FE.R.END_NOTES), (r, FE.R.END_NOTES))
r, dev = plan(NAV + FIGHT + MENU, n=3)
check("打完沒看到選果實：不再刷下去、標記清掉", r == (1, 3) and any("沒有看到選果實" in x for x in FE.R.END_NOTES) and F.pending_get(KEY) is None, (r, FE.R.END_NOTES))
# 7 列要捲動才看得完（真實畫面 live0102_b07/scroll；按「依照原樣」之後、確認框的字是手動重建的，沒有真實畫面）
SCR = os.path.join(ROOT, "tools", "fixtures", "temple", "live0102_b07", "scroll")
scr_ = lambda n: (rd(os.path.join(SCR, n + ".vision.json")), os.path.join(SCR, n + ".png"), 0)
TOP_, LOW_ = scr_("top"), scr_("bottom")
KEPT = [dict(i, text="選定此能力") if i["text"] == "依照原樣" else i for i in LOW_[0] if "還有" not in i["text"]]
NONE = [dict(i, text="沒有英雄果實") if i["text"] in ("擊種•加擊", "同族•加擊") else i for i in bond("fruit2/05_after_select")]
LONG_ = [TOP_, LOW_, (KEPT, LOW_[1], 0), (NONE, FR_PNG("fruit2/05_after_select"), 0), FRUIT[3]]
r, dev = plan(NAV + FIGHT + LONG_ + MENU, mode="pick", sets="同族加擊+擊種加擊")
check("整場、清單 7 列：經過主迴圈真的拖一次（參數照實拍過的、寫日誌的包裝）、合併整份，沒有想要的就留著原本的、走完", r == (1, 1)
      and [d[:3] for d in dev.drags] == [((.5, .62), (.5, .45), 700)] and "往下捲" in dev.drags[0][3] and any("一共 7 列" in x for x in LOGS) and [w[:9] for w in dev.taps[-4:]]
      == ["英雄果實：依照原樣", "英雄果實：選定此能", "英雄果實：確認框：", "英雄果實：已替換／"] and F.pending_get(KEY) is None, (r, dev.drags, dev.taps[-5:], LOGS[-6:]))
r, dev = plan(NAV + FIGHT + LONG_ + MENU)
check("　觀察模式：不捲", dev.drags == [], dev.drags)
F.pending_clear(KEY)
bare = [i for i in TOP_[0] if not any(w in i["text"] for w in ("英雄果實", "依照原樣")) or "不選擇" in i["text"]]
m = {"acc": {"target": GEN, "fruit_policy": P(["同族加擊"])}, "battled": True, "cleared": True}
a = E.temple_step(E.TEMPLE.classify(bare), bare, m)
check("果實清單的標題沒讀到、清單上有「獲得經驗值」（真實畫面拿掉兩行字）：被認成結算也不點", E.TEMPLE.classify(bare) == "result" and a["kind"] == "wait", (E.TEMPLE.classify(bare), a))
# 每一列的名字也漏掉（真實畫面拿掉字）：靠標題旁的 TOP10、底部的按鈕、或「已經看過果實頁、還沒確認」認出來
worse = lambda *keep: [i for i in TOP_[0] if any(w in i["text"] for w in keep) or not (F._ROW_NAME.search(i["text"]) or any(w in i["text"] for w in ("英雄果實", "依照原樣", "TOP10")))]
for name, its, st_ in (("只剩 TOP10", worse("TOP10"), {}), ("只剩「依照原樣」", worse("依照原樣"), {}), ("什麼字都沒有、但已經看過果實頁", worse(), {"seen": True}),
                       ("　同上、選到一半", worse(), {"seen": True, "phase": "pick"})):
    F.pending_clear(KEY)
    m = {"acc": {"target": GEN, "fruit_policy": dict(P(["同族加擊"]), st=dict(st_))}, "battled": True, "cleared": True}
    a = E.temple_step(E.TEMPLE.classify(its), its, m)
    check(f"果實頁的標題和名字都漏讀、{name}：被認成結算也不點", E.TEMPLE.classify(its) == "result" and a["kind"] == "wait", (E.TEMPLE.classify(its), a))
for name, st_ in (("還沒看過果實頁", {}), ("果實已經確認", {"seen": True, "phase": "confirmed"}), ("已替換也按掉了", {"seen": True, "phase": "after"})):
    F.pending_clear(KEY)
    m = {"acc": {"target": GEN, "fruit_policy": dict(P(["同族加擊"]), st=dict(st_))}, "battled": True, "cleared": True}
    its = demo("121912")
    a = E.temple_step(E.TEMPLE.classify(its), its, m)
    check(f"　真的結算（{name}）：照樣點畫面跳過", E.TEMPLE.classify(its) == "result" and a["kind"] == "tap", (E.TEMPLE.classify(its), a))
F.pending_clear(KEY)
F.pending_set(KEY, mode="observe", why="之前留下的")
r, dev = plan(NAV + FIGHT + MENU, n=3)
check("　之前就留下的標記：沒走完選果實不清", F.pending_get(KEY) is not None)
F.pending_clear(KEY)
r, dev = plan(NAV + FIGHT + FRUIT[2:3] * 2)
check("果實頁出錯（沒核對就跳確認框）：失敗、標記留著", isinstance(r, str) and "英雄果實" in r and F.pending_get(KEY)["mode"] == "observe", r)
again = [(bond("fruit2/01_resume_prompt"), "", 0)] + FRUIT + [(live("29_home"), "", 1)]
r, dev = plan(again, n=3, mode="pick", sets="同族加擊+擊種加擊")
check("下次再刷神殿：先補選，已經達成就不開打、不算場數、標記清掉", r == (0, 3) and len(dev.taps) == 5 and F.pending_get(KEY) is None, (r, dev.taps, FE.R.END_NOTES))
pol = P(["同族加擊"])
pol["st"] = {"completed": True, "phase": "after", "seen": True, "decision": {"goal": True}, "final": []}
m = {"acc": {"target": GEN, "fruit_policy": pol, "name_ok": False}}
k1 = act(live("29_home"), m, looks=1)["kind"]
m["acc"]["name_ok"] = True
check("　不開打就要存回：先等暱稱核對", (k1, act(live("29_home"), m, looks=1)["kind"]) == ("wait", "done"))

# ---------- 「還沒選完」標記：什麼時候記、什麼時候清 ----------
BL_ = []
at = lambda: (F.pending_get(KEY) or {}).get("at")          # 標記走到哪一步：battle／clear／fruit
FB.log = BL_.append
FB.accounts_todo = lambda group: [{"path": KEY, "name": "A11"}]


def bond_gets():
    for s_ in (FB.CLAIMED, FB.STARTED, FB.TRIED, FB.FRUIT_TOLD):
        s_.clear()
    return [x["path"] for x in FB.claimable("g", 0)]


PROMPT, DEF = bond("fruit2/01_resume_prompt"), os.path.join(ROOT, "tools", "fixtures", "reizetsu", "08_miracle_can_dialog.vision.json")
PICK = dict(mode="pick", sets="同族加擊+擊種加擊")
# 畫面是真的（標「手動重建」的除外）；確認之後的先後順序是手動串的，實機沒看過
for looks in (1, 2, 3):
    F.pending_clear(KEY)
    r, dev = plan(NAV + FIGHT + FRUIT[:3] + [(PROMPT, "", looks)] + FRUIT[:1], **PICK)
    check(f"按完確認跳「資料處理於途中中斷」（看到 {looks} 張）又回到果實頁：停、標記留著、刷羈絆領不到", isinstance(r, str) and "不知道有沒有選成" in r
          and at() == "fruit" and bond_gets() == [], (r, F.pending_get(KEY)))
for name, scr in (("其他選單頁", live("42")), ("結算", demo("121912")), ("沒看過的視窗（手動重建）", [{"text": "通知", "x": .5, "y": .4}, {"text": "請確認內容", "x": .5, "y": .5}, {"text": "OK", "x": .5, "y": .6}])):
    F.pending_clear(KEY)
    r, dev = plan(NAV + FIGHT + FRUIT[:3] + [(scr, "", 4)] + FRUIT[:1], **PICK)
    check(f"按完確認看了 4 張「{name}」又回到果實頁：不算走完、標記留著", isinstance(r, str) and "不知道有沒有選成" in r and F.pending_get(KEY) is not None, (r, F.pending_get(KEY)))
for name, scr in (("其他選單頁", live("42")), ("結算", demo("121912")), ("資料處理中斷的視窗", PROMPT)):
    F.pending_clear(KEY)
    r, dev = plan(NAV + FIGHT + FRUIT[:3] + [(scr, "", 0)], **PICK)
    check(f"按完確認就一直停在「{name}」、腳本停了：標記還在", isinstance(r, str) and at() == "fruit", (r, F.pending_get(KEY)))
F.pending_clear(KEY)
r, dev = plan(NAV + FIGHT + FRUIT[:3] + [(PROMPT, "", 0), (live("29_home"), "", 1)], **PICK)
check("按完確認跳「資料處理」後直接回主選單：不確定有沒有選成，不算走完、不存回、標記留著", isinstance(r, str) and "沒有走完" in r and F.pending_get(KEY) is not None, r)
for n in ("41", "43", "45", "14_list", "28"):
    F.pending_clear(KEY)
    r, dev = plan(NAV + FIGHT + FRUIT + [(live(n), "", 1)], **PICK)
    check(f"選完後落在 {E.TEMPLE.classify(live(n))}：算走完、正常回傳（會存回）、標記清掉", r == (1, 1) and F.pending_get(KEY) is None, (r, F.pending_get(KEY)))
r, dev = plan(NAV + FIGHT + FRUIT[:2] + [(live("29_home"), "", 1)], **PICK)
check("果實頁沒按確認就回到選單：失敗、不存回、標記留著", isinstance(r, str) and "沒有走完" in r and at() == "fruit", (r, F.pending_get(KEY)))
F.pending_clear(KEY)
pol = P(["同族加擊"], png=lambda: FR_PNG("fruit2/03_fruit"))
pol["st"] = {"completed": True, "phase": "after", "seen": True, "decision": {"goal": True}, "final": []}
act(bond("fruit2/03_fruit"), {"acc": {"target": GEN, "fruit_policy": pol}}, looks=1)
check("走完以後又看到果實頁：標記重寫、改回沒走完", at() == "fruit" and not pol["st"].get("completed"), pol["st"])
F.pending_clear(KEY)
pol["st"] = {"completed": True, "phase": "after", "seen": True, "decision": {"goal": True}, "final": []}
act(PROMPT, {"acc": {"target": GEN, "fruit_policy": pol}}, looks=1)
check("走完以後又跳「資料處理」：一樣重寫", at() == "fruit" and not pol["st"].get("completed"), pol["st"])

# 打到一半（還沒看到過關）就斷掉：下次接回去打完一樣有果實，所以出擊、接回的時候就要記
BATTLE, RESUME = demo("121757"), rd(os.path.join(ROOT, "tools/fixtures/training/live1108/iphone8_resume_quest.vision.json"))
F.pending_clear(KEY)
mark_at = []
_tap = Dev.tap
Dev.tap = lambda s_, x, y, why: (mark_at.append((why, F.pending_get(KEY))), _tap(s_, x, y, why))[1]
_lim, FE.TIMEOUT_S = FE.TIMEOUT_S, 60
r, dev = plan(NAV + [(BATTLE, "", 0)], **PICK)
FE.TIMEOUT_S, Dev.tap = _lim, _tap
got = F.pending_get(KEY) or {}
check("打到一半逾時：標記從按「出擊」那一下就有", isinstance(r, str) and "分鐘" in r and got.get("at") == "battle" and got.get("mode") == "pick"
      and [bool(m_) for w, m_ in mark_at if "出擊" in w] == [True] and not any(m_ for w, m_ in mark_at if "出擊" not in w), (r, got, mark_at))
check("　別的關卡被拒、寫明原因；刷羈絆跳過；神殿選取模式可以接著跑", "神殿打到一半" in FE.temple_refusal("iphone8", [("roa", 1)], KEY) and bond_gets() == []
      and "神殿打到一半" in "".join(BL_[-1:]) and FE.temple_refusal("iphone8", [("temple_gensei", 1)], KEY) == "", BL_[-1:])
r, dev = plan([(RESUME, "", 0)] + FIGHT + FRUIT + MENU, **PICK)
check("　接回去打完、選完：清掉", r == (1, 1) and "重開中斷" in dev.taps[0] and F.pending_get(KEY) is None, (r, dev.taps))
F.pending_set(KEY, mode="pick", at="battle", why="神殿打到一半", team="隊伍1", face=FACE)
r, dev = plan([(RESUME, "", 0)] + FIGHT + MENU, **PICK)
check("　接回去打完、沒有果實可以選：清掉（不會一直擋著）", r == (1, 1) and F.pending_get(KEY) is None, (r, F.pending_get(KEY)))
r, dev = plan([(RESUME, "", 0)] + FRUIT[2:3] * 2, **PICK)
check("　接回之後停在果實頁：標記升級成 fruit，不是還停在 battle", isinstance(r, str) and at() == "fruit", (r, F.pending_get(KEY)))
F.pending_clear(KEY)
DEAD = [(BATTLE, "", 1), (rd(DEF), "", 0)]
r, dev = plan(NAV + DEAD + [(demo("121912"), "", 2)] + MENU, **PICK)
check("打輸（真實的奇蹟罐視窗 → 否 → 結算 → 選單）：清掉，別的關卡照常", isinstance(r, str) and "打輸" in r and F.pending_get(KEY) is None
      and "否" in dev.taps[-2] and FE.temple_refusal("iphone8", [("roa", 1)], KEY) == "--fruit-* 只有神殿關卡能用", (r, dev.taps, F.pending_get(KEY)))
r, dev = plan(NAV + DEAD + [(demo("121912"), "", 0)], **PICK)
check("　打輸後停在結算：還是「打到一半」，不會記成過關", at() == "battle", (r, F.pending_get(KEY)))
F.pending_set(KEY, mode="pick", at="fruit", why="停在果實頁")
r, dev = plan(NAV + DEAD + MENU, **PICK)
check("　打輸但之前就有「停在果實頁」的標記：不清、也不降級", "打輸" in r and at() == "fruit", (r, F.pending_get(KEY)))
CONT = [{"text": "繼續挑戰？", "x": .5, "y": .35}, {"text": "寶珠1個 全員復活！", "x": .5, "y": .45}, {"text": "是", "x": .3, "y": .65}, {"text": "否", "x": .7, "y": .65}]     # 手動重建
SHOP = [{"text": "購買", "x": .5, "y": .5}]                                                                                                                                  # 手動重建
for name, scr, left in (("接關窗（手動重建）：確定打輸，清掉", CONT, False), ("只有「購買」的危險畫面（手動重建）：不確定打輸了沒，標記留著", SHOP, True)):
    F.pending_clear(KEY)
    r, dev = plan(NAV + [(BATTLE, "", 1), (scr, "", 1)], **PICK)
    check(name, "打輸" in r and len(dev.taps) == 7 and (F.pending_get(KEY) is not None) == left, (r, dev.taps, F.pending_get(KEY)))
F.pending_clear(KEY)
r, dev = plan(NAV + [(st, "", 1)], **PICK)
check("按了出擊、體力不夠：沒有開打，標記清掉", "體力罐" in r and F.pending_get(KEY) is None, (r, F.pending_get(KEY)))
r, dev = plan(NAV + FIGHT[:2] + [(rd(os.path.join(ROOT, "tools/fixtures/bond/fruit2/01_resume_prompt.vision.json")), "", 0), (live("29_home"), "", 1)], **PICK)
check("過關後跳「資料處理」、沒看到果實頁就回主選單：標記留著", at() == "fruit", (r, F.pending_get(KEY)))
F.pending_clear(KEY)
F.pending_set(KEY, mode="pick", at="fruit", why="停在果實頁", team="隊伍1", face=FACE)
r, dev = plan([(PROMPT, "", 0)] + FRUIT[:3] + [(PROMPT, "", 0), (live("29_home"), "", 1)], **PICK)
check("登入補選：按完確認又跳「資料處理」、回主選單：停、不開打、標記留著", isinstance(r, str) and "不開打" in r and len(dev.taps) == 5 and at() == "fruit", (r, dev.taps))
F.pending_clear(KEY)
TITLE = [{"text": "MONSTER STRIKE", "x": .5, "y": .3}, {"text": "資料修復", "x": .8, "y": .9}]      # 手動重建
r, dev = plan(NAV + FIGHT[:2] + [(TITLE, "", 0), (live("29_home"), "", 1)], **PICK)
check("過關後遊戲重開（標題畫面手動重建）、先閃過主選單：果實可能還沒選，標記留著", at() == "clear", (r, F.pending_get(KEY)))
F.pending_clear(KEY)
r, dev = plan(NAV + [(BATTLE, "", 1), (TITLE, "", 0), (RESUME, "", 0)] + FIGHT + MENU, **PICK)
check("打到一半遊戲重開、接回去打完、沒有果實：清掉", r == (1, 1) and F.pending_get(KEY) is None, (r, F.pending_get(KEY)))
_set, F.pending_set = F.pending_set, lambda *a_, **k_: (_ for _ in ()).throw(OSError("磁碟滿了"))
r, dev = plan(NAV + FIGHT, **PICK)
F.pending_set = _set
check("標記寫不進去：不出擊、停，也不會說「已經記下來」", isinstance(r, str) and "磁碟滿了" in r and "已經記下來" not in r and not any("出擊" in w for w in dev.taps), (r, dev.taps))

F.pending_set(KEY, mode="observe", why="測試")
r, dev = plan(again[:-1] + NAV + FIGHT + FRUIT + MENU)
check("補選完（觀察模式）接著打這一場，這一場的果實重新讀", r == (1, 1) and sum("依照原樣" in w for w in dev.taps) == 2, (r, dev.taps))

# ---------- 過關後先閃一張選單、果實頁才出現（順序是手動排的，畫面都是真的） ----------
RUN = os.path.join(ROOT, "tools", "fixtures", "temple", "live0101_run")       # 2027-01-01 20:54 實跑：進果實頁的淡入、果實頁；13:24 羊關的「超級稀有」動畫
run_it = lambda n: rd(os.path.join(RUN, n + ".vision.json"))
FADE, EGG = (run_it("fruit_fade"), os.path.join(RUN, "fruit_fade.jpg")), (run_it("egg_anim"), os.path.join(RUN, "egg_anim.jpg"))
HOME = live("29_home")
for scr in ("29_home", "18_gensei", "28", "45"):
    for looks in (1, 3):
        F.pending_clear(KEY)
        r, dev = plan(NAV + FIGHT + [(live(scr), "", looks)] + FRUIT + MENU, n=3)
        ok_ = sum("依照原樣" in w for w in dev.taps) >= 1 and not any("沒有看到選果實" in x for x in FE.R.END_NOTES)
        check(f"過關後先閃 {looks} 張 {E.TEMPLE.classify(live(scr))} 才出現果實頁：果實照樣選，不當成沒有果實", ok_, (r, dev.taps[-4:], FE.R.END_NOTES))
F.pending_clear(KEY)
r, dev = plan(NAV + FIGHT + MENU, n=3)
check("　真的沒有果實：連看幾張選單就結束、不多點、標記清掉", r == (1, 3) and len(dev.taps) == 8 and F.pending_get(KEY) is None, (r, dev.taps))
back = lambda dev: [w for w in dev.taps if "回主選單" in w]
for looks in (1, 3):
    F.pending_clear(KEY)
    r, dev = plan(NAV + FIGHT + [(live("42"), "", looks)] + FRUIT + MENU)
    check(f"過關後先閃 {looks} 張其他選單頁才出現果實頁：不點回主選單、照樣選完", r == (1, 1) and back(dev) == [] and F.pending_get(KEY) is None, (r, dev.taps))
r, dev = plan(NAV + FIGHT + [(live("42"), "", 0)] + MENU)
check("　一直停在其他選單頁：照舊點回主選單", r == (1, 1) and len(back(dev)) == 1, (r, dev.taps))
mk = lambda: {"acc": {"target": GEN, "fruit_policy": P(["同族加擊"], clock=lambda: CL[0])}, "dev": "iphone8", "battled": True, "cleared": True}


def until_done(m, items, cap=40):
    for k in range(1, cap):
        CL[0] += 1.3
        a_ = E.TEMPLE.step(E.TEMPLE.classify(items), items, m)
        if a_["kind"] != "wait":
            return k, a_
    return cap, a_


k, a = until_done(mk(), HOME)
check("　回到選單後要連看 4～8 張才算打完（約 6 秒）", 4 <= k <= 8 and a["kind"] == "done", (k, a))
m = mk()
ks = []
for scr in (HOME, HOME, HOME, demo("121912"), HOME, HOME, HOME):
    CL[0] += 1.3
    ks.append(E.TEMPLE.step(E.TEMPLE.classify(scr), scr, m)["kind"])
check("　中間出現別的畫面就重新數", "done" not in ks, ks)
F.pending_clear(KEY)
r, dev = plan(NAV + FIGHT + FRUIT[:3] + [(HOME, "", 2)] + FRUIT[:1], **PICK)
check("按完確認（還沒跳「已替換」）閃 2 張主選單又回到果實頁：不算走完、停、標記留著", isinstance(r, str) and "不知道有沒有選成" in r and at() == "fruit", (r, F.pending_get(KEY)))
F.pending_clear(KEY)
r, dev = plan(NAV + FIGHT + FRUIT[:3] + MENU, **PICK)
check("　一直停在選單：算走完、清掉", r == (1, 1) and F.pending_get(KEY) is None, (r, F.pending_get(KEY)))
F.pending_clear(KEY)
F.pending_set(KEY, mode="pick", at="fruit", why="停在果實頁", team="隊伍1", face=FACE)
r, dev = plan([(PROMPT, "", 0)] + FRUIT[:3] + [(HOME, "", 1)], n=3, **PICK)
check("　登入補選時也一樣：多看幾張主選單才算走完，不會誤判成沒選成", r == (0, 3) and F.pending_get(KEY) is None, (r, dev.taps, F.pending_get(KEY)))

# 募集名單不是神殿流程會回到的選單
RL = rd(os.path.join(ROOT, "tools", "fixtures", "coop", "iphone8_room_list_empty.vision.json"))
check("募集名單（真實畫面）不算離開果實流程", E.TEMPLE.classify(RL) == "room_list" and "room_list" not in F.MENU)
F.pending_clear(KEY)
r, dev = plan(NAV + FIGHT + FRUIT[:3] + [(RL, "", 0)], **PICK)
check("　按完確認後停在募集名單：標記留著", isinstance(r, str) and at() == "fruit", (r, F.pending_get(KEY)))

# 之前留下的「過關了」標記：這一場沒有果實也不清（不確定上一場的果實還在不在）；正常選完就會清
for at_ in ("clear", "fruit"):
    F.pending_set(KEY, mode="observe", at=at_, why="之前留下的")
    plan(NAV + FIGHT + MENU)
    check(f"之前留下的 {at_} 標記、這一場沒看到果實頁：維持、不清", at() == at_, F.pending_get(KEY))
    plan(NAV + FIGHT + FRUIT + MENU)
    check("　下一場正常選完果實：清掉", F.pending_get(KEY) is None, F.pending_get(KEY))

# ---------- 過關後的認不出畫面：果實頁淡入只等，真的動畫照點 ----------
check("樣本：淡入的果實頁、「超級稀有」動畫都認成 unknown", [E.TEMPLE.classify(x[0]) for x in (FADE, EGG)] == ["unknown"] * 2)
low = lambda dev: [w for w in dev.taps if "結算後的動畫" in w or "開場動畫" in w]
BARS = [i for i in FADE[0] if i["y"] < 0.03]                                # 手動重建：只剩狀態列
for name, fr in (("淡入（真實）", (FADE[0], FADE[1], 8)), ("無字、全暗", (BARS, FADE[1], 8)), ("無字、亮的（手動重建）", (BARS, EGG[1], 8)), ("空白", ([], FADE[1], 8)),
                 ("有字但全暗（手動重建）", (EGG[0], FADE[1], 8)), ("有字但拿不到圖", (EGG[0], "", 8))):
    F.pending_clear(KEY)
    r, dev = plan(NAV + FIGHT + [fr] + FRUIT + MENU)
    check(f"過關後 8 張「{name}」再出現果實頁：一下都不點、照樣選完", r == (1, 1) and low(dev) == [] and F.pending_get(KEY) is None, (r, low(dev)))
F.pending_clear(KEY)
r, dev = plan(NAV + FIGHT + [([], FADE[1], 20)] + FRUIT + MENU)
check("過關後黑畫面 20 張（網路慢）才出現果實頁：繼續等、照樣選完", r == (1, 1) and low(dev) == [], (r, low(dev)))
F.pending_clear(KEY)
r, dev = plan(NAV + FIGHT + [(EGG[0], EGG[1], 0), FADE + (2,)] + FRUIT + MENU)
check("過關後真的動畫（超級稀有，真實畫面）：點畫面跳過，接著淡入只等、選果實", r == (1, 1) and len(low(dev)) == 1, (r, dev.taps))
F.pending_clear(KEY)
r, dev = plan(NAV + FIGHT + [FADE + (1,)] + FRUIT[:1] + [(EGG[0], EGG[1], 6)] + FRUIT[1:] + [(EGG[0], EGG[1], 6)] + MENU)
check("看過果實頁之後的認不出畫面：只等不點", r == (1, 1) and low(dev) == [], (r, low(dev)))
for name, fr in (("淡入", FADE), ("空白", ([], FADE[1]))):
    F.pending_clear(KEY)
    r, dev = plan(NAV + FIGHT + [fr + (0,)])
    check(f"過關後一直停在「{name}」：停、不點、標記留著", isinstance(r, str) and "英雄果實" in r and low(dev) == [] and at() == "clear", (r, low(dev), F.pending_get(KEY)))
F.pending_clear(KEY)
Dev.can_switch = True             # 小帳機自己會開遊戲：登入時認不出的畫面會點中央（False 的裝置本來就不點，測不到）
F.pending_set(KEY, mode="pick", at="fruit", why="停在果實頁", team="隊伍1", face=FACE)
r, dev = plan([(PROMPT, "", 0), (BARS, FADE[1], 4), FADE + (4,)] + FRUIT + [(HOME, "", 1)], n=3, **PICK)
check("登入補選：按完「再度執行」的 OK 之後的淡入，不當成開場動畫點", r == (0, 3) and low(dev) == [], (r, dev.taps))
BOOT = [{"text": "登入身分：測試", "x": .5, "y": .5}]                          # 手動重建
r, dev = plan([(BOOT, EGG[1], 4)] + NAV + FIGHT + FRUIT + MENU)
check("一般的開場動畫照舊點中央跳過", r == (1, 1) and low(dev) != [], (r, low(dev)))
Dev.can_switch = False

# ---------- 沿用手機存檔：暱稱沒核對前不選果實 ----------
for name, frames, n_tap in (("登入先跳「再度執行英雄果實的資料處理」（真實）", [(PROMPT, "", 0)] + FRUIT + [(HOME, "", 1)], 0), ("登入直接停在果實頁", FRUIT + [(HOME, "", 1)], 0),
                            ("接回中斷的戰鬥、過關後的果實頁", [(RESUME, "", 0)] + FIGHT + FRUIT + MENU, 2)):
    F.pending_clear(KEY)
    r, dev = plan(frames, name="A11", first=True, **PICK)
    check(f"沿用手機存檔，{name}：不按、停、標記留著", isinstance(r, str) and len(dev.taps) == n_tap and not any("英雄果實" in w for w in dev.taps) and at() == "fruit", (r, dev.taps, F.pending_get(KEY)))
    check("　訊息寫清楚原因和怎麼處理", all(w in r for w in ("暱稱", "自己", "選完", "主選單", "--keep-phone-save", "--clear", KEY)), r)
F.pending_clear(KEY)
r, dev = plan(NAV + FIGHT + FRUIT + MENU, name="A11", first=True, **PICK)
r2, dev = plan([(HOME, "", 2)] + NAV + FIGHT + FRUIT + MENU, name="A11", first=True, **PICK)
check("　主選單核對過暱稱：照常打完、選果實", r2 == (1, 1) and sum("英雄果實" in w for w in dev.taps) == 4, (r2, dev.taps))

# ---------- 打完還沒核對到暱稱：回主選單核對一次再結束 ----------
NONAME = [i for i in HOME if not (0.07 <= i["y"] <= 0.11 and i["x"] < 0.35)]     # 手動重建：主選單讀不到暱稱
OTHER = [dict(i, text="B18") if 0.07 <= i["y"] <= 0.11 and i["x"] < 0.35 else i for i in HOME]
NAV0 = [(NONAME, "", 0)] + NAV[1:]


def named(frames, n=1, **kw):
    F.pending_clear(KEY)
    r_, d_ = plan(frames, n=n, name="A11", **kw)
    return r_, d_, d_.__dict__.get("_event_name_ok", False)


r, dev, ok_ = named(NAV0 + FIGHT + FRUIT + [(live("18_gensei"), "", 0), (HOME, "", 1)])
check("整輪沒讀到暱稱、打完停在神殿清單：點底部主選單、核對到才結束（之後才存回）", r == (1, 1) and ok_ and "核對暱稱" in dev.taps[-1], (r, ok_, dev.taps[-2:]))
r, dev, ok_ = named(NAV0 + FIGHT + FRUIT + [(live("18_gensei"), "", 0), (HOME, "", 1)], n=5, mode="pick", sets="同族加擊+擊種加擊")
check("　目標達成提早結束也一樣", r == (1, 5) and ok_, (r, ok_))
r, dev, ok_ = named(NAV0 + FIGHT + [(live("18_gensei"), "", 0), (HOME, "", 1)])
check("　沒有果實可選也一樣", r == (1, 1) and ok_, (r, ok_))
r, dev, ok_ = named(NAV + FIGHT + FRUIT + MENU)
check("　開頭就核對過：不多點", r == (1, 1) and ok_ and not any("核對暱稱" in w for w in dev.taps), (r, ok_, dev.taps))
r, dev, ok_ = named(NAV0 + FIGHT + FRUIT + [(live("18_gensei"), "", 0), (NONAME, "", 1)])
check("　回到主選單還是讀不到：照舊算沒核對（small_run 不存回），不會一直等", r == (1, 1) and not ok_, (r, ok_))
r, dev, ok_ = named(NAV0 + FIGHT + FRUIT + [(live("18_gensei"), "", 0), (OTHER, "", 1)])
check("　讀到別的暱稱：停、不存回", isinstance(r, str) and "不是 A11" in r and not ok_, (r, ok_))
r, dev, ok_ = named(NAV0 + FIGHT + FRUIT + [(live("18_gensei"), "", 1)])
check("　主選單按不動：最多點 3 次就放棄，照舊不存回", r == (1, 1) and not ok_ and sum("核對暱稱" in w for w in dev.taps) <= 3, (r, ok_, dev.taps[-4:]))

F.pending_clear(KEY)
# ---------- 隊伍和第一位的綁定：整場串接（2027-01-01 審查：選取模式餵錯角色救不回來） ----------
WF = os.path.join(F.data_dir(), F.WANTED_NAME)
NEWL = {"sets": [["同族加擊", "擊種加擊"]], "mode": "pick"}          # 果實頁裝著的就是這兩顆：走完＝目標達成
K28 = "1 羈絆主力/A28 (010160767)"
MORE = {"sets": [["同族加擊", "學習"]], "mode": "pick", "allow_replace_top": True}          # 還沒集滿、也沒被擋住：會繼續打第二場
renamed = lambda name: [dict(i, text=name) if i["text"] == "隊伍1" else i for i in live("45")]      # 手動重建：只改隊伍名稱
nav_to = lambda name, png=TEAM_JPG: NAV[:-1] + [(renamed(name), png, 0)]
again_to = lambda name, png=TEAM_JPG: nav_to(name, png)[3:]          # 第二場從展開的神殿清單開始
sortie = lambda dev: sum("選擇隊伍：出擊" in w for w in dev.taps)
ate = lambda dev: [w for w in dev.taps if "依照原樣" in w or "選定" in w or "確認框" in w]
accs = []
_play = BL.play_stage
BL.play_stage = lambda dev, acc, *a, **k: (accs.append(acc), _play(dev, acc, *a, **k))[1]


def wanted_file(rec):
    if os.path.exists(WF):
        os.remove(WF)
    if rec is not None:
        json.dump({KEY: rec}, open(WF, "w"))


def go(frames, n=1, mark=None, wanted=None, key=KEY, **kw):
    F.pending_clear(key)
    accs.clear()
    wanted_file(wanted)
    if mark:
        F.pending_set(key, **mark)
    return plan(frames, n=n, key=key, **kw)


ONE = FIGHT + FRUIT + MENU
r, dev = go(nav_to("隊伍1") + ONE + again_to("隊伍2") + ONE, n=2)
check("只記錄 2 場、第二場變成隊伍2：第二場不出擊、停", isinstance(r, str) and "隊伍2" in r and sortie(dev) == 1, (r, dev.taps))
r, dev = go(nav_to("隊伍1") + ONE + again_to("隊伍 1") + ONE, n=2)
check("　第二場還是隊伍1（字讀成「隊伍 1」）：照打", r == (2, 2) and sortie(dev) == 2 and [a["target"]["team"] for a in accs] == ["隊伍1"] * 2, (r, dev.taps))
for name, nx, n_ in (("還是隊伍1", again_to("隊伍1"), 2), ("變成隊伍2", again_to("隊伍2"), 1), ("同一隊、第一位換了", again_to("隊伍1", OTHER_PNG), 1)):
    r, dev = go(nav_to("隊伍1") + ONE + nx + ONE, n=2, wanted=dict(MORE, **BIND))
    check(f"刷到就選 2 場、第二場{name}：出擊 {n_} 次", sortie(dev) == n_ and (r == (2, 2)) == (n_ == 2), (r, dev.taps))
check("　鎖定的隊伍不會寫回共用的關卡設定", E.STAGES["temple_gensei"]["team"] == "")
_sid = [("temple_gensei", 1), ("temple_gensei", 1)]
F.pending_clear(KEY)
FE.FRUIT.clear()
dev = Dev(nav_to("隊伍1") + ONE + again_to("隊伍2") + ONE)
try:
    r = FE.play_plan(dev, _sid, KEY, "")
except FE.RoundFailed as e:
    r = str(e)
check("　同一輪分兩筆寫（temple:1,temple:1）也一樣停", isinstance(r, str) and "隊伍2" in r and sortie(dev) == 1, (r, dev.taps))
top10(dict(BIND, team="隊伍5"))
F.pending_clear(K28)
json.dump({K28: json.load(open(TOP))[KEY]}, open(TOP, "w"))
r, dev = go(nav_to("隊伍2") + ONE, key=K28, **PICK)
check("A28 刷神殿：不給換隊的滑動、隊伍不對就停，不自動換隊", isinstance(r, str) and "隊伍5" in r and dev.drags == [] and sortie(dev) == 0 and all(a.get("team_swipe") is None for a in accs) and len(accs) == 1, (r, dev.drags, dev.taps))
r, dev = go(nav_to("隊伍1") + ONE + again_to("隊伍2") + ONE, n=2, key=K28)
check("　只記錄、第二場變隊伍2：一樣停，不滑", isinstance(r, str) and dev.drags == [] and sortie(dev) == 1, (r, dev.drags))
F.pending_clear(K28)
# 沒有綁定：不開打
for name, top, want_, kw in (("--fruit-sets、沒讀過 TOP10", None, None, PICK), ("--fruit-sets、TOP10 沒有隊伍（舊的結果）", dict(BIND, team=""), None, PICK), ("--fruit-sets、TOP10 沒有頭像（舊的結果）", dict(BIND, face=""), None, PICK),
                             ("--fruit-sets、TOP10 沒讀到角色名字", dict(BIND, leader="？"), None, PICK),
                             ("設定檔沒有隊伍（就算讀過 TOP10 也不自己猜）", BIND, NEWL, {}), ("設定檔只寫了隊伍", None, dict(NEWL, team="隊伍1"), {}), ("--fruit-sets、設定檔寫隊伍3、TOP10 是隊伍1", BIND, dict(NEWL, team="隊伍3"), PICK)):
    top10(top)
    r, dev = go(nav_to("隊伍1") + ONE, wanted=want_, **kw)
    check(f"{name}：不開打、說要先讀取 TOP10", isinstance(r, str) and "讀取 TOP10" in r and dev.taps == [] and accs == [], (r, dev.taps))
for name, top in (("換了隊伍", dict(BIND, team="隊伍2", leader="別人", face=FACE2)), ("同一隊、第一位換了", dict(BIND, leader="別人", face=FACE2)), ("同一隊、名字一樣、頭像不一樣", dict(BIND, face=FACE2))):
    top10(top)
    r, dev = go(nav_to("隊伍1") + ONE, wanted=dict(NEWL, **BIND))
    check(f"TOP10 {name}：要重新確認組合，不開打", isinstance(r, str) and "重新確認" in r and dev.taps == [], (r, dev.taps))
for name, body in (("不見", None), ("壞掉", "{壞")):
    top10(None)
    if body:
        open(TOP, "w").write(body)
    r, dev = go(nav_to("隊伍1") + ONE, n=5, wanted=dict(NEWL, **BIND))
    check(f"TOP10 {name}、設定檔已經綁定：照綁定的打", r == (1, 5) and sortie(dev) == 1, (r, dev.taps))
top10(BIND)
# 出擊前：隊伍、頭像
for name, fr in (("別隊", nav_to("隊伍2")), ("同一隊、第一位是別的角色（真圖）", nav_to("隊伍1", OTHER_PNG)), ("看不到頭像", nav_to("隊伍1", ""))):
    for how, kw in (("設定檔", dict(wanted=dict(NEWL, **BIND))), ("--fruit-sets", PICK)):
        r, dev = go(fr + ONE, **kw)
        check(f"刷到就選（{how}），隊伍頁是{name}：不出擊、停、不留標記", isinstance(r, str) and sortie(dev) == 0 and F.pending_get(KEY) is None, (r, dev.taps))
r, dev = go(nav_to("隊伍1", OTHER_PNG) + ONE)
check("只記錄：第一位是誰都可以打，標記裡記下是哪一隻", r == (1, 1), r)
r, dev = go(NAV[:-1] + [(live("45"), OTHER_PNG, 3), (live("45"), TEAM_JPG, 0)] + ONE, n=5, **PICK)
check("頭像前幾張對不上（閃動）、後來對上：照打", r == (1, 5) and sortie(dev) == 1, (r, dev.taps))
# 標記：出擊時記隊伍和第一位；接回、補選時照標記核對
_lim, FE.TIMEOUT_S = FE.TIMEOUT_S, 60
r, dev = go(nav_to("陈伍 1") + [(BATTLE, "", 0)], **PICK)
m1 = F.pending_get(KEY)
r, dev = go(nav_to("隊伍2", OTHER_PNG) + [(BATTLE, "", 0)])
m2 = F.pending_get(KEY)
FE.TIMEOUT_S = _lim
check("出擊時標記寫上隊伍（「陈伍 1」也寫成隊伍1）和第一位的頭像，只記錄也寫", (m1["team"], m2["team"]) == ("隊伍1", "隊伍2") and TS.same_face(m1["face"], FACE) and TS.same_face(m2["face"], FACE2), (m1, m2))
PICKM = dict(mode="pick", at="battle", why="打到一半")
GOOD = dict(PICKM, team="隊伍1", face=FACE)
for how, head in (("接回戰鬥", [(RESUME, "", 0)] + FIGHT), ("登入補選", [(PROMPT, "", 0)])):
    tail = MENU if how == "接回戰鬥" else [(HOME, "", 1)]
    for name, mk_ in (("沒有標記", None), ("舊標記沒有隊伍", PICKM), ("標記是隊伍2", dict(GOOD, team="隊伍2")), ("標記同一隊、第一位是別的角色", dict(GOOD, face=FACE2)), ("標記沒有頭像", dict(PICKM, team="隊伍1"))):
        r, dev = go(head + FRUIT + tail, mark=mk_, **PICK)
        check(f"{how}，{name}：停在果實頁、一下都沒選、標記留著", isinstance(r, str) and "沒有選" in r and "--clear" in r and ate(dev) == [] and at() == "fruit", (r, dev.taps, F.pending_get(KEY)))
    r, dev = go(head + FRUIT + tail, n=5, mark=GOOD, **PICK)
    check(f"{how}，標記和綁定一樣：照常選完、清掉", r in ((1, 5), (0, 5)) and len(ate(dev)) == 3 and F.pending_get(KEY) is None, (r, dev.taps))
    r, dev = go(head + FRUIT + tail, mark=dict(mode="observe", at="battle", why="x"), n=1)
    check(f"{how}，只記錄：舊標記沒有隊伍也照舊留著原本的", len(ate(dev)) == 3, (r, dev.taps))
r, dev = go([(RESUME, "", 0)] + FIGHT + FRUIT + MENU, mark=GOOD)
check("接回戰鬥、只記錄、上次是刷到就選：不開打（會把想要的按掉）", isinstance(r, str) and "觀察模式" in r, r)
for name, mk_, ok_ in (("沒有隊伍", dict(PICKM, mode="observe"), False), ("隊伍2", dict(GOOD, mode="observe", team="隊伍2"), False), ("別的第一位", dict(GOOD, mode="observe", face=FACE2), False), ("同一隊同一隻", dict(GOOD, mode="observe"), True)):
    r, dev = go([(RESUME, "", 0)] + FIGHT + FRUIT + MENU, n=5, mark=mk_, **PICK)
    check(f"上次只記錄、這次刷到就選，標記{name}：{'照選' if ok_ else '不開打、標記留著'}", r == (1, 5) if ok_ else isinstance(r, str) and dev.taps == [] and F.pending_get(KEY) is not None, (r, dev.taps))
r, dev = go([(RESUME, "", 0)] + ONE + again_to("隊伍3") + ONE, n=2, mark=dict(GOOD, mode="observe"))
check("接回隊伍1 那一場、第二場變隊伍3（只記錄）：第二場不出擊", isinstance(r, str) and "隊伍3" in r and sortie(dev) == 0 and accs[0]["target"]["team"] == "隊伍1", (r, dev.taps))
# 之前留下的「過關了」標記是隊伍1，又用隊伍2 打到一半斷掉：分不出果實是哪一場的，標記改成不明
FE.TIMEOUT_S = 60
go(nav_to("隊伍2", OTHER_PNG) + [(BATTLE, "", 0)], mark=dict(GOOD, mode="observe", at="clear"))
FE.TIMEOUT_S = _lim
check("留著上一場的標記又用別隊出擊：隊伍改成不明、不降級", F.pending_get(KEY)["team"] == "" and at() == "clear", F.pending_get(KEY))
# 第一下「出擊」沒反應、又點一次：第二下不可以把「不明」蓋回綁定的那一隊（審查：果實頁的守門會被繞過）
for name, mk_ in (("隊伍2", dict(GOOD, at="clear", team="隊伍2", face=FACE2)), ("沒有隊伍", dict(PICKM, at="clear")), ("同一隊、第一位是別隻", dict(GOOD, at="clear", face=FACE2)), ("隊伍2、停在果實頁", dict(GOOD, at="fruit", team="隊伍2"))):
    for n_ in (1, 2, 3):
        r, dev = go(NAV[:-1] + [NAV[-1]] * n_ + ONE, mark=mk_, **PICK)
        check(f"上一場的標記是{name}，出擊點了 {n_} 下：停在果實頁、一下都沒選、標記留著",
              sortie(dev) == n_ and isinstance(r, str) and "沒有選" in r and ate(dev) == [] and F.pending_get(KEY) is not None, (r, dev.taps, F.pending_get(KEY)))
for name, mk_ in (("沒有標記", None), ("上一場的標記和這一隊一樣", dict(GOOD, at="clear"))):
    r, dev = go(NAV[:-1] + [NAV[-1]] * 2 + ONE, n=5, mark=mk_, **PICK)
    check(f"　{name}，出擊點了兩下：照常選完、清掉", r == (1, 5) and sortie(dev) == 2 and len(ate(dev)) == 3 and F.pending_get(KEY) is None, (r, dev.taps))
# 登入補選按了 OK、果實頁卻沒出現就回到主選單，接著又出擊：舊標記照樣要和這次出擊的隊伍比對（手動排的順序，沒有實機看過）
_old = dict(GOOD, at="fruit")
for name, mk_, ok_ in (("隊伍2", dict(_old, team="隊伍2"), False), ("同一隊同一隻", _old, True)):
    r, dev = go([(PROMPT, "", 0)] + NAV[:-1] + [NAV[-1]] * 2 + ONE, n=5, mark=mk_, **PICK)
    check(f"補選沒出現果實頁又出擊，標記{name}：{'照選' if ok_ else '停在果實頁、沒選'}", sortie(dev) == 2 and (r == (1, 5) and len(ate(dev)) == 3 if ok_ else isinstance(r, str) and "沒有選" in r and ate(dev) == []), (r, dev.taps))
FE.TIMEOUT_S = 60
r, dev = go([(PROMPT, "", 0)] + nav_to("隊伍2", OTHER_PNG) + [(BATTLE, "", 0)], mark=dict(_old, mode="observe"))
FE.TIMEOUT_S = _lim
check("　只記錄、這次用別隊出擊：標記的隊伍改成不明、不降級", sortie(dev) == 1 and F.pending_get(KEY)["team"] == "" and at() == "fruit", (r, dev.taps, F.pending_get(KEY)))
# 出手紀錄、球型
from ms.battle import shot_log as SL  # noqa: E402
RUNS_ = os.path.join(SL.DIR, SL.RUNS)
for name, fr, mk_, want_ in (("隊伍頁讀到的", nav_to("陈伍1") + ONE, None, "隊伍1"), ("接回、照標記", [(RESUME, "", 0)] + ONE, dict(GOOD, mode="observe"), "隊伍1"), ("接回、沒有標記：不知道就空白", [(RESUME, "", 0)] + ONE, None, "")):
    n0 = len(open(RUNS_, encoding="utf-8").readlines()) if os.path.exists(RUNS_) else 0
    r, dev = go(fr, mark=mk_)
    rows = [json.loads(x) for x in open(RUNS_, encoding="utf-8").readlines()[n0:]]
    check(f"出手紀錄的隊伍（{name}）：開始紀錄寫的是真的那一隊、排在結束前面、帳號和打法都在", [x["ev"] for x in rows] == ["start", "end"] and rows[0]["team"] == want_ and rows[0]["t"] <= rows[1]["t"] and rows[0]["account"] == KEY and rows[0]["mode"] == "auto", rows)
    check("　球型照這一隊", [TC.ball_kind(accs[0]["target"], n_, KEY, "")[0] for n_ in (1, 2, 3)] == (["bounce", "pierce", "bounce"] if want_ else ["", "", ""]), accs[0]["target"]["team"])
check("隊伍名稱整理", [F.canon_team(x) for x in ("隊伍 1", "陈伍1", "隊伍1.", "隊伍12", "上次出擊時的隊伍", "羊 隊", None)] == ["隊伍1", "隊伍1", "隊伍1", "隊伍12", "上次出擊時的隊伍", "羊隊", ""])
BL.play_stage = _play
wanted_file(None)
F.pending_clear(KEY)
# ---------- 啟動前的檢查 ----------
T, O = [("temple_gensei", 3)], [("roa", 1)]
no = lambda *a: FE.temple_refusal(*a)
FE.FRUIT.clear()
check("iPhone 8＋帳號可以；沒給帳號、別台不行；其他關卡照舊", (no("iphone8", T, KEY), bool(no("iphone8", T, "device:iphone8")), bool(no("iphonexs", T, KEY)), no("main16pm", O, "device:main16pm"))
      == ("", True, True, ""))
F.pending_set(KEY, mode="pick", why="測試")          # 沒有隊伍的舊標記、上次也是選取：可以開始（接回去打完），停在果實頁（上面測過）
check("果實還沒選完：不准打別的關卡、不准用觀察模式按掉", "還沒選完" in no("iphone8", O, KEY) and "觀察模式" in no("iphone8", T, KEY))
FE.FRUIT.update(mode="pick", sets="熱血友擊")
check("　選取模式可以接著選；--fruit-* 不能用在別的關卡", no("iphone8", T, KEY) == "" and no("iphone8", O, "別人") != "")
FE.FRUIT.update(sets="亂寫")
check("組合寫錯：不啟動", "不認得" in no("iphone8", T, KEY))
FE.FRUIT.clear()
FE.FRUIT.update(mode="pick")
check("選取模式沒寫組合：不啟動", "組合" in no("iphone8", T, KEY))
FE.FRUIT.clear()
check("參數：新的三個認得、亂寫的不認得", FE.check_args(["--stage", "temple_gensei", "--count", "3", "--account", KEY, "--fruit-mode", "pick", "--fruit-sets", "熱血友擊"]) is None)
json.dump({"A11": {"sets": [["熱血友擊"]], "mode": "pick", **BIND}}, open(os.path.join(F.data_dir(), F.WANTED_NAME), "w"))
check("設定檔寫了 mode＝pick：不用加參數（指揮艙照原本的方式開）", FE.fruit_policy(None, KEY)["mode"] == "pick" and no("iphone8", T, KEY) == "")

# ---------- 刷羈絆：有標記的帳號跳過，其他照刷 ----------
B = "1 羈絆主力/A12 (1)"
bl = []
FB.log = bl.append
FB.accounts_todo = lambda group: [{"path": KEY, "name": "A11"}, {"path": B, "name": "A12"}]
FB.CLAIMED.clear(); FB.STARTED.clear(); FB.TRIED.clear(); FB.FRUIT_TOLD.clear(); FB.R.END_NOTES.clear()
got = [[r["path"] for r in FB.claimable("g", 1)] for _ in range(2)]
check("果實還沒選完的帳號跳過、不佔名額，日誌只寫一次、寫明怎麼處理", got == [[B], [B]] and len(bl) == 1 and "果實還沒選完" in bl[0] and "--clear" in bl[0], (got, bl))
check("　跳過不是停止：不寫成停止原因", FB.R.end_note() == "", FB.R.end_note())
check("　命令列清掉之後照常刷", F.main(["--clear", KEY]) == 0 and [r["path"] for r in FB.claimable("g", 0)] == [KEY, B])
with open(F.pending_path(), "w") as f:
    f.write("壞掉")
FB.FRUIT_TOLD.clear()
check("標記檔讀不出來：全部先不刷、最後一行寫得出來", FB.claimable("g", 0) == [] and "讀不出來" in FB.R.end_note(), FB.R.end_note())
os.remove(F.pending_path())
# ---------- 連線、訓練冒險：登入前遇到有標記的帳號就拒絕（登入後會照舊規則把果實按掉） ----------
import farm_coop as FC  # noqa: E402
import farm_training as FT  # noqa: E402
XS, cl, tl = "1 羈絆主力/A28 (010160767)", [], []
FC.log, FT.log, FC.set_status = cl.append, tl.append, lambda *a_, **k_: None
ACC = os.path.join(_TMP, "accounts.json")
json.dump({KEY: {"name": "A11"}, XS: {"name": "A28"}, B: {"name": "A12"}}, open(ACC, "w"))
FE.ACCOUNTS_JSON = FC.FE.ACCOUNTS_JSON = FT.ACCOUNTS_JSON = ACC
FT.LEDGER = os.path.join(_TMP, "training_ledger.json")
opened = []


class Opened(Exception):
    pass


def no_open(*a_, **k_):
    opened.append(a_)
    raise Opened


def coop_main():
    sys.argv = ["farm_coop.py", "--plan", "roa:1", "--host", "iphone8", "--smalls-only", "--accounts", ",".join(f"{d}={p_}" for d, p_ in zip(FC.SMALLS, (KEY, XS)))]
    opened.clear()
    try:
        FC.main()
        return "跑完"
    except Opened:
        return "開裝置"
    except SystemExit as e:
        return str(e)


FC.R.open_devices, FC.bond_cfg = no_open, lambda: {"names": {}}
FC._write = lambda *a_, **k_: None
r = coop_main()
check("連線：沒有標記的帳號照常開始", r == "開裝置", r)
F.pending_set(KEY, mode="pick", at="fruit", why="停在果實頁")
r = coop_main()
check("連線：有標記的帳號不啟動、不開裝置、寫明帳號和怎麼處理", opened == [] and all(w in r for w in (KEY, "停在果實頁", "--clear", "沒有啟動")), r)
got_, FC.R.run_small_accounts = [], lambda dev, **k_: got_.append(k_["claim"]())
FC.NAMES.update({d: "x" for d in FC.SMALLS})
_d = type("D", (), {"name": "iphone8"})()
FC.small_worker(_d, KEY, "join", ["roa"], {})
FC.small_worker(_d, XS, "join", ["roa"], {})
check("　換帳號前再看一次：有標記的不領，沒標記的照領", got_[0] is None and got_[1]["path"] == XS and any("停在果實頁" in x for x in cl), (got_, cl))


def train():
    FT.CLAIMED.clear()
    out = []
    while True:
        r_ = FT.claim(False)
        if not r_:
            return out
        out.append(r_["path"])


got = [train(), train()]
check("訓練冒險：有標記的跳過、其他照打，日誌只寫一次", got == [[B, XS]] * 2 and len(tl) == 1 and KEY in tl[0] and "--clear" in tl[0], (got, tl))
F.pending_clear(KEY)
check("　清掉之後照常", train() == [KEY, B, XS])
with open(F.pending_path(), "w") as f:
    f.write("壞掉")
FT.FRUIT_TOLD.clear()
FT.R.END_NOTES.clear()
r = coop_main()
check("標記檔讀不出來：連線不啟動；訓練冒險全部不打、最後一行寫得出來", "讀不出來" in r and opened == [] and train() == [] and "讀不出來" in FT.R.end_note(), (r, FT.R.end_note()))
os.remove(F.pending_path())
# ---------- 真的換上果實後的角色頁（live0102_b07/pick/eaten，2027-01-02 實機） ----------
_EP = os.path.join(ROOT, "tools", "fixtures", "temple", "live0102_b07", "pick", "eaten")
_EI, _CK = rd(_EP + ".vision.json"), [5000.0]


def eaten(final, phase="confirmed", items=None, n=14, png=_EP + ".png"):
    m_ = {"cleared": True, "battled": True, "acc": {"target": dict(E.STAGES["temple_gensei"]), "fruit_policy": {
        "key": KEY, "mode": "pick", "wanted": {}, "png": lambda: png, "clock": lambda: _CK[0], "log": LOGS.append, "st": {"seen": True, "phase": phase, "final": final, "at": "fruit", "slots": 2}}}}
    out, its_ = [], _EI if items is None else items
    for _ in range(n):
        _CK[0] += 1.3
        out.append(E.temple_step(E.TEMPLE.classify(its_), its_, m_))
        if out[-1]["kind"] in ("tap", "stop"):
            break
    return out[-1]


def eaten_taps(n, **st_):
    m_ = {"cleared": True, "battled": True, "acc": {"target": dict(E.STAGES["temple_gensei"]), "fruit_policy": {
        "key": KEY, "mode": "pick", "wanted": {}, "png": lambda: _EP + ".png", "clock": lambda: _CK[0], "log": LOGS.append,
        "st": dict({"seen": True, "phase": "confirmed", "final": [_TOX], "at": "fruit", "slots": 2}, **st_)}}}
    out = []
    for _ in range(n):
        _CK[0] += 1.3
        out.append(E.temple_step(E.TEMPLE.classify(_EI), _EI, m_)["kind"])
    return out


_TOX = {"kind": "耐毒", "grade": "特級", "text": "耐毒之力（特級）"}
a = eaten([_TOX])
check("裝上果實後的角色頁：裝的和計畫一樣，按左上返回", a["kind"] == "tap" and (round(a["x"], 3), round(a["y"], 3)) == (0.09, 0.075), a)
a = eaten([dict(_TOX, kind="學習")])
check("　裝的和計畫不一樣：不點、停", a["kind"] == "stop" and "不一樣" in a["why"], a)
ks = eaten_taps(20)
check("　返回沒反應：隔幾張補點，點 3 次還在就停", ks.count("tap") == 3 and "stop" in ks and ks.index("stop") < 20, ks)
check("　沒經過這次確認（上次確認完才斷的）：沒有計畫可以核對，直接返回", eaten_taps(3, final=[], phase="after", foreign=True)[0] == "tap")
a = eaten([_TOX], phase="pick")
check("　還沒按過確認就看到角色頁：不點", a["kind"] != "tap", a)
a = eaten([_TOX], png=os.path.join(ROOT, "tools", "fixtures", "temple", "live0102_b07", "pick", "confirm.png"))
check("　看不到藍色返回鍵：不點", a["kind"] != "tap", a)
check("沒有碰手機", no_phone.HITS == [], no_phone.HITS)
print("全部通過" if not FAILS else f"失敗 {len(FAILS)}：{FAILS}")
sys.exit(1 if FAILS else 0)
