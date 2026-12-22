"""
四台連線周回活動冒險（coop_screens.py、farm_coop.py）的離線測試。

真實畫面：刷羈絆的募集名單／隊伍頁／房間（tools/fixtures/bond）、活動冒險的選單與隊伍頁（event、event_main）。
2026-11-30 演練與 4 場實測錄的活動關真實畫面在 tools/fixtures/coop/（羅亞）。
標「重建」的是把真實畫面上的關卡字換掉：魔王（巴迪岡迪）連線的房間畫面還沒錄，怪物彈珠日提醒還沒有截圖。
"""
import os
import tempfile
for _k in ("MS_LOCK_DIR", "MS_SHOTS_DIR"):       # 直接執行也不寫進正式的鎖和出手紀錄；要在 import 專案模組之前
    os.environ.setdefault(_k, tempfile.mkdtemp(prefix="ms_test_"))
import copy
import json
import sys
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
FX = os.path.join(ROOT, "tools", "fixtures")
import bond_devices as D  # noqa: E402
import bond_screens as S  # noqa: E402
import coop_screens as C  # noqa: E402
import event_screens as E  # noqa: E402
import farm_event as FE  # noqa: E402

_TMP = tempfile.mkdtemp()
for k, n in (("LEDGER", "ledger.json"), ("STATUS", "status.json"), ("STOPFILE", "x.stop"), ("PAUSEFILE", "x.pause"), ("BOARD_DIR", "boards")):
    setattr(FE, k, os.path.join(_TMP, n))          # 不碰正式的帳本、狀態檔、停止檔
LOGS = []
FE.log = LOGS.append
import farm_coop as P  # noqa: E402
P.log = LOGS.append
# TapGuard（2026-12-09 接進 farm_coop）：整個檔案的重播都經過這個 spy，最後確認沒有任何一場被 guard 停下（專門的 guard 測試另外算）
GUARD = {"calls": 0, "hits": []}
_tg_check = P.TG.TapGuard.check


def _spy_check(self, screen, x, y, why):
    GUARD["calls"] += 1
    r = _tg_check(self, screen, x, y, why)
    if r:
        GUARD["hits"].append((screen, why, r))
    return r


P.TG.TapGuard.check = _spy_check
time.sleep = lambda s: None                          # 重播不用真的等

FAILS = []


def check(name, ok, got=""):
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"：{got}"))
    if not ok:
        FAILS.append(name)


def load(rel, dev=""):
    it = json.load(open(os.path.join(FX, rel), encoding="utf-8"))
    it = it if isinstance(it, list) else it["items"]
    if dev:
        x0, y0, x1, y1 = D.PROFILES[dev]["rect"]
        it = [dict(i, x=(i["x"] - x0) / (x1 - x0), y=(i["y"] - y0) / (y1 - y0)) for i in it if x0 <= i["x"] <= x1]
    return it


def rename(items, **kw):
    """重建：把真實畫面上的字換成活動關卡的字（位置不變）。"""
    out = copy.deepcopy(items)
    for i in out:
        for a, b in kw.items():
            if a in S.norm(i["text"]):
                i["text"] = b
    return out


ROA, MAOU = E.load_stage("roa"), E.load_stage("maou")


def mem(role="host", tgt=ROA, **kw):
    acc = dict(target=tgt, role=role, host_name="K2", no_open_tap=True)
    acc.update(kw)
    return {"acc": acc, "from_list": True}


def go(items, m):
    return C.step(C.classify(items), items, m)


# ---------- 選擇遊玩類型（真實） ----------
for rel, dev in (("bond/host_nav/134422.vision.json", "ipad"), ("event/08_roa_kyuukyoku.json", ""),
                 ("event/18_maou_playtype.json", ""), ("event_main/05_play_type.json", "")):
    it = load(rel, dev)
    a = go(it, mem())
    check(f"選擇遊玩類型 {rel}：點「多人」", a["kind"] == "tap" and 0.70 < a["x"] < 0.76 and 0.55 < a["y"] < 0.63, a)
    a = go(it, mem("join"))
    check(f"選擇遊玩類型 {rel}：加入者不點任何遊玩類型", a["kind"] == "wait", a)
    only_join = [i for i in it if not ("多人" in i["text"] and i["y"] < 0.66)]
    a = go(only_join, mem())
    check(f"選擇遊玩類型 {rel}：沒讀到「多人」時不會去點「參加多人遊玩」或「單人」", a["kind"] == "wait", a)
it = load("bond/host_nav/ipad_recruit_method.vision.json", "ipad")
a = go(it, mem())
check("選擇募集方法：和大家一起（不點 SNS）", C.classify(it) == "recruit_method" and a["kind"] == "tap" and a["x"] < 0.5, a)

it = load("coop/ipad_recruit_roa.vision.json", "ipad")      # 真實：2026-11-30 演練，讀成「和大家一超」
a = go(it, mem())
check("選擇募集方法（真實：羅亞，錯字「和大家一超」）：點左邊「和大家一起」",
      C.classify(it) == "recruit_method" and a["kind"] == "tap" and a["x"] < 0.35 and 0.56 < a["y"] < 0.61, a)
for n in ("iphone8", "iphone7", "main16pm"):
    f = f"coop/{n}_room_list_empty.vision.json"
    if os.path.exists(os.path.join(FX, f)):
        it = load(f)
        a = go(it, mem("join"))
        check(f"募集名單 {n}（真實，還沒有房間）：等，或只按重新搜尋", C.classify(it) == "room_list" and (a["kind"] == "wait" or "重新搜尋" in a["why"]), a)

# ---------- 活動冒險清單（2026-11-30 08:20 iPad 打巴迪岡迪失敗） ----------
# 真實：前後兩張是靜止的同一頁，只有第二個橫幅左上的標籤在「適合度／NEW」之間輪播；原本 16 張都算沒停穩而停掉
BA, BB = (load(f"coop/ipad_event_list_badge_{x}.vision.json", "ipad") for x in "ab")
m = mem(tgt=MAOU)
acts = [go(x, m) for x in (BA, BB)]
check("清單標籤輪播（真實兩張）：第二張就算停穩，展開魔王的橫幅",
      acts[0]["kind"] == "wait" and acts[1]["kind"] == "tap" and "展開" in acts[1]["why"] and 0.77 < acts[1]["y"] < 0.81, acts)
moved = [dict(i, y=i["y"] - 0.03) for i in BB]
m = mem(tgt=MAOU)
acts = [go(x, m) for x in (BA, moved)]
check("清單還在捲（真實畫面整頁移 0.03）：不點", all(x["kind"] == "wait" for x in acts), acts)
half = [dict(i, y=i["y"] - 0.03) if i["y"] > 0.7 else i for i in BB]
m = mem(tgt=MAOU)
acts = [go(x, m) for x in (BA, half)]
check("只有目標橫幅在移動：不點", all(x["kind"] == "wait" for x in acts), acts)
lost = [dict(i, text="龍神") if i["text"] == "巴迪岡迪" else i for i in BB]
m = mem(tgt=MAOU)
acts = [go(x, m) for x in (BA, lost, BA, lost)]
check("目標的字時有時無：不點也不捲", all(x["kind"] == "wait" for x in acts), acts)


def opened(**kw):
    """真實：iPhone 8 展開的魔王（17_maou_open）；kw 把讀到的字換掉。"""
    return rename(load("event/17_maou_open.json"), **kw)


def look_twice(items, m):
    go(items, m)
    return go(items, m)


def after_banner(tgt=MAOU):
    """剛點過目標橫幅的狀態。"""
    mm = mem(tgt=tgt)
    for x in (BA, BB):
        go(x, mm)
    return mm


for wrong in ("E迪岡迪", "巴迪岡迎", "巴油岡迪", "巴迪同迪"):
    a = look_twice(opened(巴迪岡迪=wrong), mem(tgt=MAOU))
    check(f"展開的魔王，怪物名讀成「{wrong}」（錯一個字）：點究極", a["kind"] == "tap" and "（究極）" in a["why"], a)
ob = opened(巴迪岡迪="日由同油")
title = [dict(i, text="魔王") if i["text"] == "一：" else i for i in ob]
a = look_twice(title, after_banner())
check("怪物名整個讀壞、標題讀到「魔王」，而且剛點過目標橫幅：點究極", a["kind"] == "tap" and "（究極）" in a["why"], a)
m = mem(tgt=MAOU)
acts = [go(title, m) for _ in range(4)]
check("只有標題「魔王」、不是腳本點開的：不點究極", all("（究極）" not in x["why"] for x in acts), acts)
m = after_banner()
acts = [go(ob, m) for _ in range(6)]
check("展開後認不出：先多看幾張、存圖，才返回", acts[0]["kind"] == acts[1]["kind"] == acts[2]["kind"] == "wait" and any(x["kind"] == "tap" and "返回" in x["why"] for x in acts)
      and any(x.get("keep") for x in acts) and all("（究極）" not in x["why"] for x in acts), acts)
m = mem(tgt=MAOU)
acts = [go(load("event/07_roa_open.json"), m) for _ in range(6)]
check("展開的是羅亞（真實）：要打魔王就返回，不點究極", any("返回" in x["why"] for x in acts) and all("（究極）" not in x["why"] for x in acts), acts)
for txt, ok in (("介究極", True), ("爪究極", True), ("c 究極", True), ("超究極", False), ("激究極", False), ("轟究極", False), ("爆究極", False), ("極", False), ("究極級", False)):
    a = look_twice(opened(究極=txt), mem(tgt=MAOU))
    check(f"難度列讀成「{txt}」：{'點' if ok else '不點'}", ("（究極）" in a["why"]) is ok, a)
both = opened() + [dict(i, text="介究極", y=i["y"] + 0.12) for i in opened() if i["text"] == "究極"] + [
    dict(i, y=i["y"] + 0.12) for i in opened() if "消耗" in i["text"]]
check("同時有「究極」和多讀一個字的：只認完全相同的", [i["text"] for i in E.difficulty_rows(both, MAOU)] == ["究極"])
check("怪物名差兩個字、或別的怪物：不算", not any(E.name_hit(x, MAOU) for x in ("巴油同迪", "龍神奥爾斯帝德", "魔石多頭龍", "基列奴", "巴迪", "")))
check("羅亞的名稱不會被當成魔王，反過來也一樣", not E.name_hit("羅亞的劍術訓練", MAOU) and not E.name_hit("巴迪岡迪", ROA))
# 放大再讀（同一張截圖）：什麼畫面要放大
check("放大再讀：展開卻認不出目標／隊伍頁標題對不上／看到房主但關卡對不上",
      C.zoom_band("event_list", ob, mem(tgt=MAOU)) and C.zoom_band("team", rename(load("coop/ipad_team_roa_multi.vision.json", "ipad"), 究極="介究極"), mem())
      and C.zoom_band("room_list", load("coop/main16pm_room_list_roa.vision.json"), mem("join", MAOU, host_full="K2（道具全開好嗎）")))
check("放大再讀：認得出來就不放大", not C.zoom_band("event_list", BA, mem(tgt=MAOU)) and not C.zoom_band("event_list", opened(), mem(tgt=MAOU))
      and not C.zoom_band("team", load("coop/ipad_team_roa_multi.vision.json", "ipad"), mem())
      and not C.zoom_band("room_list", load("coop/main16pm_room_list_roa.vision.json"), mem("join", host_full="K2（道具全開好嗎）")))

mz = mem(tgt=MAOU)
no_row = [i for i in ob if i["text"] != "究極"]
check("放大後難度列不見了：不採用", C.zoom_band("event_list", no_row, mz) is None and not C.zoom_ok("event_list", ob, no_row, mz) and C.zoom_ok("event_list", ob, opened(), mz))
rt = load("coop/ipad_team_roa_multi.vision.json", "ipad")
bad_rt = rename(rt, 究極="介究極")
check("放大後隊伍頁標題不見了：不採用；讀對才採用", not C.zoom_ok("team", bad_rt, [i for i in bad_rt if "羅亞" not in i["text"]], mem()) and C.zoom_ok("team", bad_rt, rt, mem()))
rl, full = load("coop/main16pm_room_list_roa.vision.json"), "K2（道具全開好嗎）"
check("放大後募集名單空了：不採用；讀到房主才採用", not C.zoom_ok("room_list", rl, [], mem("join")) and not C.zoom_ok("room_list", rl, rl, mem("join"))
      and C.zoom_ok("room_list", rl, rename(rl, 道具全開=full), mem("join")))
m = after_banner()
acts = [go(BB, m) for _ in range(6)]
check("剛點過橫幅、難度列還沒出現：先多看幾張，不馬上再點（會收起來）", all(x["kind"] == "wait" for x in acts[:4]) and "展開" in acts[4]["why"] and acts[4]["kind"] == "tap", [x["why"] for x in acts])

# 加入者開始時停在別的隊伍頁或房間（遊戲沒關、上次停在那裡）：回主選單，不出擊
for n in ("iphone7", "main16pm"):
    it = load(f"coop/{n}_team_roa_join.vision.json")
    m = mem("join")
    a = go(it, m)
    check(f"{n} 一開始就停在隊伍頁（真實，不是從房主的房間進來）：不出擊，回主選單或等", "出擊" not in a["why"] or a["kind"] != "tap" or "回主選單" in a["why"], a)
    check(f"{n} 一開始停在隊伍頁：不會馬上停掉", a["kind"] != "stop", a)

# ---------- 房主隊伍頁 ----------
for rel, dev, tgt in (("event/11_team.json", "", ROA), ("event_main/07_team.json", "", ROA), ("event/20_maou_team.json", "", MAOU)):
    it, m = load(rel, dev), mem(tgt=tgt)
    acts = [go(it, m) for _ in range(6)]
    check(f"單人的隊伍頁 {rel}（真實，沒有暗語 222）：不出擊、最後停", all(x["kind"] != "tap" for x in acts) and acts[-1]["kind"] == "stop", acts[-1])
host_team = load("bond/host_nav/134426.vision.json", "ipad")
m = mem()
acts = [go(host_team, m) for _ in range(6)]
check("房主隊伍頁是時之間（真實）：不出擊、停", all(x["kind"] != "tap" for x in acts) and acts[-1]["kind"] == "stop", acts[-1])


for n in ("", "_b"):
    a = go(load(f"coop/ipad_team_roa_multi{n}.vision.json", "ipad"), mem())
    check(f"房主隊伍頁（真實：羅亞多人，難度讀成「c 究極」{n}）：出擊開房", a["kind"] == "tap" and "出擊開房" in a["why"] and 0.79 < a["y"] < 0.82, a)
a = go(load("coop/ipad_team_maou_multi.vision.json", "ipad"), mem(tgt=MAOU))
check("房主隊伍頁（真實：巴迪岡迪多人）", C.classify(load("coop/ipad_team_maou_multi.vision.json", "ipad")) == "team", a)
real_team = load("coop/ipad_team_roa_multi.vision.json", "ipad")
for bad_diff in ("超究極", "激究極", "c超究極", "極", "c極"):
    m = mem()
    acts = [go(rename(real_team, 究極=bad_diff), m) for _ in range(6)]
    check(f"房主隊伍頁（真實頁、難度改成「{bad_diff}」）：不出擊", all(x["kind"] != "tap" for x in acts) and acts[-1]["kind"] == "stop", acts[-1])
m = mem(tgt=MAOU)
acts = [go(real_team, m) for _ in range(6)]
check("要打魔王卻是羅亞的隊伍頁（真實）：不出擊", all(x["kind"] != "tap" for x in acts) and acts[-1]["kind"] == "stop", acts[-1])
check("房主名字：前面多讀一兩個圖示字也認得", C.is_host("OK.L", "K.L") and C.is_host("@K2（道具全開好嗎）", "K2") and C.is_host("K.L", "K.L"))
check("房主名字：別人的名字不會被認成房主", not any(C.is_host(x, "K2") for x in ("路人K2", "A28", "光明神殿", "2", "K", "")) and not C.is_host("K2（道具全開好嗎）", "K.L"))


def event_team(base, title="-羅亞的劍術訓練-", diff="究極"):
    return rename(base, 光明神殿=title, 時之間=diff)


roa_team = event_team(host_team)
a = go(roa_team, mem())
check("房主隊伍頁（重建：羅亞究極＋222）：出擊開房", a["kind"] == "tap" and "出擊開房" in a["why"] and 0.79 < a["y"] < 0.82, a)
a = go(event_team(host_team, "-魔王-"), mem(tgt=MAOU))
check("房主隊伍頁（重建：魔王究極＋222）：出擊開房", a["kind"] == "tap" and "出擊開房" in a["why"], a)
m = mem()
check("房主隊伍頁（重建：難度是極）：不出擊", all(go(event_team(host_team, diff="極"), m)["kind"] != "tap" for _ in range(6)))
left = load("bond/ipad_team_after_cancel.vision.json", "ipad")     # 真實：2026-11-30 刷羈絆收工後 iPad 停的地方
m = mem()
m.pop("from_list")
a = go(left, m)
check("房主一開始停在別的隊伍頁（真實）：回主選單，不出擊", a["kind"] == "tap" and "回主選單" in a["why"] and 0.94 < a["y"] < 0.96 and a["x"] < 0.15, a)
check("房主進到選擇幫手（真實，單人）：停", go(load("event/10_helper.json"), mem())["kind"] == "stop")

# ---------- 募集名單 ----------
for rel in ("bond/20261104-224806/iphone8/137.vision.json", "bond/20261104-224806/main16pm/143.vision.json"):
    it = load(rel)
    m = mem("join")
    acts = [go(it, m) for _ in range(9)]
    check(f"募集名單 {rel}（真實，K2 開的是時之間）：要打羅亞就不進、最後停並寫出關卡字",
          all(x["kind"] != "tap" for x in acts) and acts[-1]["kind"] == "stop" and "時之間" in acts[-1]["why"], acts[-1])
    for tgt, txt in ((ROA, "羅亞的劍術訓綀"), (MAOU, "-魔王-")):
        ev = rename(it, 光明神殿=txt, 時之間="究極")
        a = go(ev, mem("join", tgt))
        check(f"募集名單 {rel}（重建：{txt}）：點 K2 的房間", a["kind"] == "tap" and "K2" in a["why"], a)
        other = rename(ev, K2="路人甲")
        m = mem("join", tgt)
        acts = [go(other, m) for _ in range(12)]
        check(f"募集名單（重建：{txt}，但房主是路人）：不進房", all("房間" not in x["why"] or x["kind"] != "tap" or "重新搜尋" in x["why"] for x in acts), acts)
    a = go(rename(it, 光明神殿="羅亞的劍術訓練", 時之間="究極"), mem("join", hold=True))
    check("募集名單：hold（演練完成）時不進房", a["kind"] == "wait", a)
# 路人的時之間房間（沒有 K2）：不能被刷羈絆的規則點進去
m = mem("join")
acts = [go(rename(load("bond/20261104-224806/iphone8/137.vision.json"), K2="路人甲"), m) for _ in range(12)]
check("募集名單：別人的時之間房間也不點", all(x["kind"] != "tap" or "重新搜尋" in x["why"] for x in acts), acts)
it = load("bond/live1105/small_pwlock_off.vision.json")
m = mem("join")
m["pw_lock_on"] = False
m["room_list_t"] = time.time() - 10
a = go(it, m)
check("募集名單：暗語鎖沒開、還在搜尋（真實）→ 等搜尋完，不點鎖", a["kind"] == "wait" and "鎖" in a["why"], a)
a = go(load("bond/live1105/small_pwlock_off_popup.vision.json"), m)
check("募集名單：暗語鎖沒開、搜尋完（真實「找不到募集」）→ 沿用刷羈絆點鎖", a["kind"] == "tap" and "點鎖" in a["why"] and a["x"] > 0.88, a)

room = load("coop/main16pm_room_list_roa.vision.json")      # 真實：2026-11-30 演練，主手機只讀到「（道具全開好嗎）」
FULL = "K2（道具全開好嗎）"
a = go(room, mem("join"))
check("募集名單（真實，K2 漏讀、還不知道完整名字）：不進房，原因寫清楚", "房間」" not in a["why"] and (a["kind"] == "wait" or "重新搜尋" in a["why"]) and "不是 K2" in a["why"], a)
a = go(room, mem("join", host_full=FULL))
check("募集名單（真實，K2 漏讀、房主回報了完整名字）：進房", a["kind"] == "tap" and "K2 開的" in a["why"] and 0.25 < a["y"] < 0.31, a)
a = go(room, mem("join", MAOU, host_full=FULL))
check("募集名單（真實，房主對、關卡不是魔王）：不進房", a["kind"] == "wait", a)
check("完整名字的後半段：太短或不同都不算", not any(C.is_host(x, "K2", FULL) for x in ("好嗎）", "（道具全開好吧）", "全開好嗎）", "我（道具全開好嗎）")))
z = D.zoom_items(os.path.join(FX, "coop", "main16pm_room_list_roa.png"), (0, 0, 1, 1), 0.22, 0.82) if os.path.exists(D.OCR_BIN) else None
if z is not None:
    r = C.find_room(z, "K2", ROA)
    check("募集名單（真實圖放大 2 倍）：不靠完整名字也認得 K2 的羅亞房間", bool(r["room"]) and 0.25 < r["room"]["y"] < 0.31, r)
for n in ("iphone8", "iphone7"):
    it = load(f"coop/{n}_after_cancel.vision.json")
    a = go(it, mem("join"))
    check(f"{n} 房主關了房間（真實）：按重新搜尋，不當成連線中", C.classify(it) == "room_closed" and a["kind"] == "tap" and 0.62 < a["y"] < 0.66, a)
    m = mem("join")
    m["room_tapped"] = True
    it = load(f"coop/{n}_team_roa_join.vision.json")
    a = go(it, m)
    ok = a["kind"] == "tap" and "加入房間" in a["why"] if n == "iphone7" else a["kind"] == "wait"     # iPhone 8 那張標題還在淡入
    check(f"{n} 加入者隊伍頁（真實：羅亞）", ok, a)
    it = load(f"coop/{n}_lobby_roa.vision.json")
    check(f"{n} 房間（真實：羅亞）：等房主開始", C.classify(it) == "lobby" and go(it, mem("join"))["kind"] == "wait")
it = load("coop/ipad_lobby_3p.vision.json", "ipad")
m = mem(ready=True)
a = go(it, m)
check("iPad 房主房間（真實：羅亞，只有兩台小帳）：不開始", a["kind"] == "wait" and m["joined"] == 2, a)

# ---------- 加入者隊伍頁 ----------
for rel in ("bond/20261104-224806/iphone8/138.vision.json", "bond/20261104-224806/main16pm/063.vision.json"):
    it = load(rel)
    a = go(event_team(it), mem("join"))
    check(f"加入者隊伍頁 {rel}：不是從房間進來的 → 回主選單，不出擊", a["kind"] == "tap" and "先回主選單" in a["why"] and a["y"] > 0.88 and a["x"] < 0.15, a)
    m = mem("join")
    acts = [go(event_team(it), m) for _ in range(14)]
    check(f"加入者隊伍頁 {rel}：一直回不到主選單 → 停", acts[-1]["kind"] == "stop" and all("出擊（" not in x["why"] for x in acts), acts[-1])
    m = mem("join")
    m["room_tapped"] = True
    a = go(event_team(it), m)
    check(f"加入者隊伍頁 {rel}（重建：羅亞究極）：出擊", a["kind"] == "tap" and "加入房間" in a["why"] and 0.62 < a["y"] < 0.67, a)
    acts = [go(it, m) for _ in range(6)]
    check(f"加入者隊伍頁 {rel}（真實：時之間）：不出擊、停", all(x["kind"] != "tap" for x in acts) and acts[-1]["kind"] == "stop", acts[-1])

# ---------- 房間 ----------
lob4 = load("bond/live1120/iphone8_lobby_4p.vision.json")      # 真實：1P K2、2P B37、3P K.L、4P A01 都在
check("房間（真實）是 lobby、不會被當成活動清單", C.classify(lob4) == "lobby")
check("加入者：1P 是 K2 → 等", go(lob4, mem("join"))["kind"] == "wait")
m = mem("join", host_name="K.L")
acts = [go(lob4, m) for _ in range(5)]
check("加入者：1P 不是這次的房主 → 停", acts[-1]["kind"] == "stop" or any(x["kind"] == "stop" for x in acts), acts)
host_lob = lob4 + [{"text": "開始", "x": 0.5, "y": 0.82}, {"text": "取消", "x": 0.15, "y": 0.82}]     # 重建：房主多了開始／取消
check("房主：3 人都在但不是三台都回報 → 不開始", go(host_lob, mem(ready=False))["kind"] == "wait")
a = go(host_lob, mem(ready=True))
check("房主：三台都到齊 → 開始", a["kind"] == "tap" and "開始" in a["why"], a)
conf = host_lob + [{"text": "確定要開始冒險嗎？", "x": 0.5, "y": 0.45}, {"text": "是", "x": 0.3, "y": 0.6}]
check("房主：最終確認 → 是", go(conf, mem(ready=True))["why"] == "最終確認：是")
check("房主：最終確認但三台沒到齊 → 停、不按是", go(conf, mem(ready=False))["kind"] == "stop")
m = mem(ready=True, dry=True)
acts = [go(host_lob, m) for _ in range(2)]
check("演練：到齊也不按開始，直接結束", [x["kind"] for x in acts] == ["wait", "dry_done"], acts)
ip = load("bond/20261104-224806/ipad/063.vision.json", "ipad")      # 真實：iPad 房主看到 2P、3P
m = mem(ready=True)
a = go(ip, m)
check("iPad 房主房間（真實）：數到 2 人加入、不開始", a["kind"] == "wait" and m["joined"] == 2, (a, m.get("joined")))
three = load("bond/live1106/iphone7_lobby4p.vision.json")
check("房主：只有 2 台加入 → 等", go(three + [{"text": "開始", "x": 0.5, "y": 0.82}], mem(ready=True))["kind"] == "wait")

# ---------- 戰鬥、結算、危險畫面 ----------
for rel in ("iphone7_battle4p", "main16pm_battle4p", "iphone8_battle4p"):
    it = load(f"bond/live1106/{rel}.vision.json")
    for role in ("host", "join"):
        a = go(it, mem(role))
        check(f"戰鬥 {rel}（{role}）：出手", a["kind"] == "shoot", a)
    a = go(it + [{"text": "思考中", "x": 0.1, "y": 0.83}], mem("join"))
    check(f"戰鬥 {rel}：別人思考中 → 不拉", a["kind"] == "wait", a)
bad = [{"text": "使用寶珠", "x": 0.5, "y": 0.5}, {"text": "是", "x": 0.3, "y": 0.6}]
for role in ("host", "join"):
    check(f"危險畫面（{role}）：停", go(bad, mem(role))["kind"] == "stop")
res = load("bond/live1105/main_result_banner.vision.json")
for role in ("host", "join"):
    m = mem(role)
    acts = [go(res, m) for _ in range(60)]
    check(f"還沒開打卻像結算（{role}，怪物彈珠日提醒；用真實結算圖代替）：一下都不點、等使用者",
          C.classify(res) == "result" and all(x["kind"] == "wait" for x in acts) and "請在手機上選" in acts[0]["why"], acts[-1])
    m["early_result_t"] -= E.REMINDER_WAIT_S + 1
    check(f"提醒等太久（{role}）：停、不點", go(res, m)["kind"] == "stop")
check("提醒的等待時間比房主等人的時間短", E.REMINDER_WAIT_S < P.HOST_LOBBY_S)
m = mem("join")
m["room_tapped"] = True
go(res, m)
a = go(load("coop/main16pm_team_roa_join.vision.json"), m)
check("使用者選好、回到隊伍頁：重新計時、繼續出擊", "early_result_t" not in m and a["kind"] == "tap" and "加入房間" in a["why"], a)
m = mem("join")
m["battled"] = True
acts = [go(res, m) for _ in range(21)]
check("打完後的結算：照常點，一場最多 20 次", all(x["kind"] == "tap" for x in acts[:20]) and acts[20]["kind"] == "stop" and m["cleared"], acts[-2:])
m = mem("join")
m["cleared"] = True
a = go([{"text": "再來一次", "x": 0.5, "y": 0.80}, {"text": "謝謝", "x": 0.5, "y": 0.3}], m)
check("過關後沒看過的「再來一次」：不點", a["kind"] == "wait", a)
for role in ("host", "join"):
    m = mem(role)
    m["cleared"] = m["battled"] = True
    check(f"過關後回主選單（{role}，真實）：done", go(load("event/33_home.json"), m)["kind"] == "done")
m = mem("join")
m["battled"] = m["cleared"] = True
check("過關後回到募集名單：done", go(load("bond/20261104-224806/iphone8/137.vision.json"), m)["kind"] == "done")
m = mem("join")
m["battled"] = m["defeated"] = True
check("打輸撤退回主選單：lost", go(load("event/33_home.json"), m)["kind"] == "lost")
rq = [{"text": "出擊中的冒險", "x": 0.5, "y": 0.4}, {"text": "要重開中斷的冒險嗎？", "x": 0.5, "y": 0.5},
      {"text": "是", "x": 0.3, "y": 0.62}, {"text": "否", "x": 0.7, "y": 0.62}]
check("中斷的冒險（不知道是哪一場）：停、不點", go(rq, mem("join"))["kind"] == "stop")
m = mem("join")
m["resume_risk"] = True
check("中斷的冒險（上次連線沒打完）：停、不點", go(rq, m)["kind"] == "stop")
a = go(load("event_main/13_other_app.json"), mem("join"))
check("主手機在別的 App（真實）：不點", a["kind"] == "wait", a)
a = go(load("event_main/13_other_app.json"), mem("host"))
check("房主在別的 App（真實）：不點", a["kind"] == "wait", a)

for f, dv in (("ipad_result_roa", "ipad"), ("main16pm_result_roa", ""), ("iphone8_result_roa", "")):
    m = mem("join")
    m["battled"] = True
    it = load(f"coop/{f}.vision.json", dv)
    a = go(it, m)
    check(f"連線結算 {f}（真實）：點畫面或 OK，算過關", C.classify(it) == "result" and a["kind"] == "tap" and m.get("cleared"), a)
it = load("coop/ipad_battle_roa.vision.json", "ipad")
check("連線戰鬥（真實：iPad 羅亞）：出手", go(it, mem())["kind"] == "shoot")
m = mem()
m["battled"] = m["cleared"] = True
it = load("coop/ipad_rare_anim.vision.json", "ipad")
acts = [go(it, m) for _ in range(2)]
check("過關後「超級稀有」動畫（真實）：點畫面跳過，不當成再打一次", any(x["kind"] == "tap" for x in acts), acts)

# ---------- 過關後卡在戰鬥／STAGE CLEAR 畫面（2026-12-11 05:19:30→05:27:00 iPhone 8 靜等 7.5 分鐘；真實 coop/iphone8_clear_stuck） ----------
CLR = load("coop/iphone8_clear_stuck.vision.json")
BTL = load("coop/iphone8_battle_ss_badge.vision.json")
check("真實 iphone8_clear_stuck 認成 clear、iphone8_battle_ss_badge 認成 battle", C.classify(CLR) == "clear" and C.classify(BTL) == "battle",
      (C.classify(CLR), C.classify(BTL)))
for role in ("host", "join"):
    m = mem(role)
    m["battled"] = m["cleared"] = True
    a0 = go(CLR, m)
    check(f"過關後 STAGE CLEAR 畫面（{role}）剛看到：照舊等，開始計時", a0["kind"] == "wait" and "clear_stuck_t" in m, a0)
    m["clear_stuck_t"] = time.time() - (C.CLEAR_STUCK_S - 2)
    a1 = go(CLR, m)
    check(f"過關後 STAGE CLEAR 畫面（{role}）{C.CLEAR_STUCK_S - 2} 秒：還不點", a1["kind"] == "wait", a1)
    m["clear_stuck_t"] = time.time() - (C.CLEAR_STUCK_S + 1)
    a2 = go(CLR, m)
    check(f"過關後 STAGE CLEAR 畫面（{role}）超過 {C.CLEAR_STUCK_S} 秒：點結算的「點畫面跳過」(0.5, 0.8)、why 以結算開頭、帶秒數、第一次存圖",
          a2["kind"] == "tap" and (a2["x"], a2["y"]) == (0.5, 0.80) and a2["why"].startswith("結算：過關後 4") and "STAGE CLEAR" in a2["why"]
          and "第 1 次" in a2["why"] and a2.get("keep") == "clear_stuck", a2)
    a3 = go(CLR, m)
    check(f"過關後 STAGE CLEAR 畫面（{role}）剛點過（< {C.CLEAR_TAP_GAP_S} 秒）：不再點", a3["kind"] == "wait", a3)
    m["clear_stuck_tap_t"] -= C.CLEAR_TAP_GAP_S + 0.5
    a4 = go(CLR, m)
    check(f"過關後 STAGE CLEAR 畫面（{role}）隔 {C.CLEAR_TAP_GAP_S} 秒：再點一次（第 2 次、不再存圖）",
          a4["kind"] == "tap" and "第 2 次" in a4["why"] and "keep" not in a4, a4)
    check("　why 以「結算」開頭：tap_guard 豁免、farm_coop 同點 5 次豁免（和結算一樣）",
          P.TG.exempt("clear", a4["why"]) and a4["why"].startswith(("開場動畫", "結算", "募集名單：還沒有房間")))
    # 戰鬥畫面（沒有 STAGE CLEAR 字）：(0.5, 0.8) 是第 3 張卡，永遠不點；超過 45 秒只報一次（wait＋存圖）
    m = mem(role)
    m["battled"] = m["cleared"] = True
    acts = [go(BTL, m)]
    m["clear_stuck_t"] = time.time() - 999
    m["clear_stuck_tap_t"] = 0.0
    acts += [go(BTL, m) for _ in range(5)]
    check(f"過關後戰鬥畫面（{role}）就算等了很久：一次都不點",
          all(x["kind"] == "wait" for x in acts) and not any(x["kind"] == "tap" for x in acts), acts)
    noted = [x for x in acts if x.get("keep") == "clear_stuck_battle"]
    check(f"過關後戰鬥畫面（{role}）超過 {C.CLEAR_STUCK_S} 秒：只報一次（why 寫秒數與不點的原因、存圖），之後照舊等",
          len(noted) == 1 and noted[0]["why"].startswith("結算：過關後 9") and "不點" in noted[0]["why"] and acts[1] is noted[0], acts)
    a5 = go(CLR, m)
    check(f"　戰鬥畫面報過之後轉成 STAGE CLEAR（{role}）：計時沿用，直接點", a5["kind"] == "tap" and "STAGE CLEAR" in a5["why"], a5)
# 沒過關：計時用的欄位就算是很久以前的值也不點；戰鬥照舊出手
m = mem("join")
m["battled"] = True
m["clear_stuck_t"], m["clear_stuck_tap_t"] = time.time() - 999, 0.0
a = go(BTL, m)
check("沒過關的戰鬥畫面（就算有舊的計時）：照舊出手、不點、清掉計時", a["kind"] == "shoot" and "clear_stuck_t" not in m, a)
m["clear_stuck_t"] = time.time() - 999
check("沒過關的 clear_stuck()：一律 None", all(C.clear_stuck(sc, m) is None for sc in ("battle", "clear", "result", "loading")))
m = mem("join")
check("還沒開打的 STAGE CLEAR（沒 cleared）：不點（交給原本的判斷，會記 cleared）", go(CLR, m)["kind"] == "wait" and m.get("cleared"))
# 離開戰鬥／過關畫面（結算）就重新計時；載入／黑畫面夾在中間不算
m = mem("join")
m["battled"] = m["cleared"] = True
go(CLR, m)
m["clear_stuck_t"] = time.time() - 100
C.step("loading", [], m)
check("過關後夾一張載入畫面：不重新計時", m.get("clear_stuck_t", 0) < time.time() - 90)
go(load("coop/iphone8_result_roa.vision.json"), m)
check("過關後到了結算：計時清掉", "clear_stuck_t" not in m)
a = go(CLR, m)
check("結算後又看到 STAGE CLEAR：重新計時、不馬上點", a["kind"] == "wait" and time.time() - m["clear_stuck_t"] < 5, a)
a = go(load("coop/ipad_team_chest_off.vision.json", "ipad"), mem())
check("房主隊伍頁（真實：第 2 場，寶箱沒選）：出擊開房", a["kind"] == "tap" and "出擊開房" in a["why"], a)


# ---------- 房主出擊道具（寶箱+2、HP−10%；2026-12-10 起連線房主也照關卡 items 調，和單人 event.items_step 同一套）----------
def pixel_of(png, dev):
    """和 bond_devices.pixel 一樣：遊戲座標 → 截圖像素（真實截圖取色）。"""
    from PIL import Image
    im = Image.open(os.path.join(FX, png)).convert("RGB")
    W, H = im.size
    x0, y0, x1, y1 = D.PROFILES[dev]["rect"] if dev else (0, 0, 1, 1)
    return lambda gx, gy: (lambda x, y: im.getpixel((x, y)) if 0 <= x < W and 0 <= y < H else None)(
        int((x0 + gx * (x1 - x0)) * W), int((y0 + gy * (y1 - y0)) * H))


def with_items(tgt, chest, hp10):
    return dict(tgt, items={"chest": chest, "hp10": hp10})


def multi_head(items):
    """重建：主手機沒錄過「連線房主」的隊伍頁，把 iPad 房主真實畫面右上的「友情暗語 222」那一列（換成遊戲座標）接到主手機單人隊伍頁上。"""
    ip = load("coop/ipad_team_chest_off.vision.json", "ipad")
    return items + [i for i in ip if 0.12 <= i["y"] <= 0.20 and i["x"] > 0.45]


def price_of(items, price, x0=0.0):
    return next(i for i in items if re.sub(r"\D", "", i["text"]).endswith(price) and 0.65 <= i["y"] <= 0.78 and i["x"] >= x0)


import re  # noqa: E402
IPAD_OFF = load("coop/ipad_team_chest_off.vision.json", "ipad")          # 真實：iPad 房主（羅亞究極、222），寶箱沒選，HP−10% 與愛心都是 4200
IPAD_PX = pixel_of("coop/ipad_team_chest_off.png", "ipad")
MAIN_TEAM = multi_head(load("event_main/07_team.json"))                    # 重建：主手機單人隊伍頁（真實道具列 2100／1／4200／8400，寶箱沒選）＋222
MAIN_PX = pixel_of("event_main/07_team.png", "")
MAIN_HP_ON = multi_head(rename(load("reizetsu/06_item4200_tapped.vision.json"), 義務的教唆="-羅亞的劍術訓練-", 黎絕="究極"))   # 重建：主手機真實 HP−10% 已選（橘框）＋標題換字＋222
MAIN_HP_ON_PX = pixel_of("reizetsu/06_item4200_tapped.png", "")
check("道具測試畫面：都是房主多人隊伍頁（標題對、右上有 222）",
      all(C.classify(x) == "team" and S.pw_box(x) and E.is_target_page(x, ROA) for x in (IPAD_OFF, MAIN_TEAM, MAIN_HP_ON)))

# 關 → 開：點一次，點在寶箱價格正上方（價格字 y − 0.035）；點完下一張還是關（畫面沒換）最多再點一次，之後照原樣出擊
for name, scr, px in (("真實 iPad 房主", IPAD_OFF, IPAD_PX), ("主手機（重建）", MAIN_TEAM, MAIN_PX)):
    m = mem(tgt=with_items(ROA, True, False), pixel=px)
    acts = [go(scr, m) for _ in range(4)]
    t = price_of(scr, "2100")
    item_taps = [x for x in acts if x["kind"] == "tap" and x["why"].startswith("出擊道具")]
    check(f"房主道具（{name}，寶箱沒選、要開）：第一下點寶箱，位置在 2100 正上方",
          acts[0]["kind"] == "tap" and "寶箱+2" in acts[0]["why"] and abs(acts[0]["x"] - t["x"]) < 0.01 and abs(acts[0]["y"] - (t["y"] - 0.035)) < 0.01, acts[0])
    check(f"房主道具（{name}）：同一個道具最多點 2 次，之後出擊開房並寫「調不過來」",
          len(item_taps) == 2 and "出擊開房" in acts[2]["why"] and "調不過來" in acts[2]["why"] and m.get("sortie"), acts)
# 都已經是設定的樣子：不點道具，直接出擊開房（日誌寫看到的狀態）
for name, scr, px, want in (("真實 iPad 房主，寶箱關、要關", IPAD_OFF, IPAD_PX, (False, False)),
                            ("主手機（重建），寶箱關、要關", MAIN_TEAM, MAIN_PX, (False, False)),
                            ("主手機（重建：真實橘框），HP−10% 已開、要開", MAIN_HP_ON, MAIN_HP_ON_PX, (False, True))):
    a = go(scr, mem(tgt=with_items(ROA, *want), pixel=px))
    check(f"房主道具（{name}）：不點道具，直接出擊開房", a["kind"] == "tap" and "出擊開房" in a["why"] and "道具：" in a["why"], a)
a = go(MAIN_HP_ON, mem(tgt=with_items(ROA, False, False), pixel=MAIN_HP_ON_PX))
t = price_of(MAIN_HP_ON, "4200", 0.3)
check("房主道具（主手機重建：HP−10% 已開、要關）：點 HP−10% 關掉，位置在 4200 正上方",
      a["kind"] == "tap" and "關「敵人 HP−10%」" in a["why"] and abs(a["x"] - t["x"]) < 0.01 and abs(a["y"] - (t["y"] - 0.035)) < 0.01, a)
# 顏色讀不到（pixel 回 None）／這台沒量過（沒有 pixel）：不點道具
for name, kw in (("讀不到顏色", {"pixel": lambda x, y: None}), ("沒有 pixel（不是主手機）", {})):
    a = go(IPAD_OFF, mem(tgt=with_items(ROA, True, True), **kw))
    check(f"房主道具（真實 iPad，{name}）：不點道具，直接出擊開房", a["kind"] == "tap" and "出擊開房" in a["why"], a)
# iPad 房主道具列有兩個 4200（愛心＋HP−10%，OCR 順序愛心在前）：分不出就不動 HP−10%，不會點到愛心
m = mem(tgt=with_items(ROA, False, True), pixel=IPAD_PX)
acts = [go(IPAD_OFF, m) for _ in range(3)]
check("房主道具（真實 iPad：兩個 4200）：HP−10% 不動，不點任何 4200，直接出擊開房",
      all(x["kind"] == "tap" and "出擊開房" in x["why"] for x in acts) and "兩個 4200 分不出" in acts[0]["why"], acts)
# 加入者：就算有 pixel、隊伍頁有道具列，也只按出擊，不碰道具
m = mem("join", tgt=with_items(ROA, True, True), pixel=MAIN_PX)
m["room_tapped"] = True
a = go(MAIN_TEAM, m)
check("加入者隊伍頁（有道具列、有 pixel）：不點道具，只按出擊", a["kind"] == "tap" and a["why"].startswith("選擇隊伍：出擊（加入房間") and not m.get("item_taps"), a)
# ---- 小帳 iPhone 7／8 房主（2026-12-10：使用者的房主是 iPhone 8 A02）：價格 3000／6000（沒打折）、愛心和 HP−10% 都 6000 用位置分、
# 沒有「已選上」的真實畫面 → 每道具每場最多點 1 次，點完先等一張再讀
SMALL = E.ITEM_LAYOUT["iphone8"]
I7_HOST = load("coop/iphone7_host_team.vision.json")                      # 真實：iPhone 7 房主（魔王究極、222），寶箱與 HP−10% 都沒選；愛心讀成「600」
I7_PX = pixel_of("coop/iphone7_host_team.png", "")
I8_TEAM = multi_head(load("event/11_team.json"))                           # 重建：iPhone 8 真實單人隊伍頁（羅亞究極，道具列 3000／6000／6000／12000）＋222
I8_PX = pixel_of("event/11_team.png", "")
KEMONO = E.load_stage("kemono")
KYOKU = load("coop_kyoku/19_kemono_team.json")                             # 真實：iPhone 7 房主（獸族大小姐極、222），道具列只有寶箱 3000
KYOKU_PX = pixel_of("coop_kyoku/19_kemono_team.png", "")
check("小帳道具畫面：都是房主多人隊伍頁（標題對、右上有 222）",
      all(C.classify(x) == "team" and S.pw_box(x) for x in (I7_HOST, I8_TEAM, KYOKU))
      and E.is_target_page(I7_HOST, MAOU) and E.is_target_page(I8_TEAM, ROA) and E.is_target_page(KYOKU, KEMONO))
for name, scr, px, tg in (("真實 iPhone 7 房主", I7_HOST, I7_PX, MAOU), ("iPhone 8（重建）", I8_TEAM, I8_PX, ROA), ("真實 iPhone 7 房主：極、只有寶箱", KYOKU, KYOKU_PX, KEMONO)):
    m = mem(tgt=with_items(tg, True, False), pixel=px, item_layout=SMALL)
    acts = [go(scr, m) for _ in range(4)]
    t = price_of(scr, "3000")
    taps = [x for x in acts if x["kind"] == "tap" and x["why"].startswith("出擊道具")]
    check(f"小帳道具（{name}，寶箱沒選、要開）：只點 1 次，點在 3000 正上方、寫點前讀數；下一張先等；再下一張出擊開房並寫點後讀數",
          len(taps) == 1 and acts[0] is taps[0] and "點前讀到：關" in acts[0]["why"] and abs(acts[0]["x"] - t["x"]) < 0.01
          and abs(acts[0]["y"] - (t["y"] - 0.035)) < 0.01 and acts[1]["kind"] == "wait" and "出擊開房" in acts[2]["why"]
          and "寶箱+2 關" in acts[2]["why"] and "讀數沒翻過來" in acts[2]["why"] and m["acc"].get("item_layout_off"), acts)
for name, scr, px, tg in (("真實 iPhone 7 房主", I7_HOST, I7_PX, MAOU), ("iPhone 8（重建）", I8_TEAM, I8_PX, ROA)):
    m = mem(tgt=with_items(tg, False, True), pixel=px, item_layout=SMALL)
    a = go(scr, m)
    t = price_of(scr, "6000", 0.40)
    check(f"小帳道具（{name}，HP−10% 要開）：點第三張（0.444 的 6000），不點愛心",
          a["kind"] == "tap" and "HP−10%" in a["why"] and abs(a["x"] - t["x"]) < 0.01 and a["x"] > 0.40, a)
    a = go(scr, mem(tgt=with_items(tg, False, False), pixel=px, item_layout=SMALL))
    check(f"小帳道具（{name}，都要關、都是關）：不點，出擊開房並寫讀數",
          a["kind"] == "tap" and "出擊開房" in a["why"] and "寶箱+2 關" in a["why"] and "敵人 HP−10% 關" in a["why"], a)
    a = go(scr, mem(tgt=with_items(tg, True, True), pixel=lambda x, y: None, item_layout=SMALL))
    check(f"小帳道具（{name}，讀不到顏色）：不點道具，直接出擊開房", a["kind"] == "tap" and "出擊開房" in a["why"] and "讀不到顏色" in a["why"], a)
a = go(KYOKU, mem(tgt=with_items(KEMONO, False, True), pixel=KYOKU_PX, item_layout=SMALL))
check("小帳道具（真實 iPhone 7 極：第三格是空的）：HP−10% 找不到，不點空格，直接出擊開房",
      a["kind"] == "tap" and "出擊開房" in a["why"] and "敵人 HP−10% 找不到" in a["why"], a)
# 已經開著（重建：沒有真實的已選畫面，用假的取色回橘色）：不點
orange = lambda x, y: (200, 90, 20)
a = go(I7_HOST, mem(tgt=with_items(MAOU, True, True), pixel=orange, item_layout=SMALL))
check("小帳道具（重建取色：兩個都讀到開、都要開）：不點，出擊開房", a["kind"] == "tap" and "出擊開房" in a["why"] and "寶箱+2 開" in a["why"], a)
a = go(I7_HOST, mem(tgt=with_items(MAOU, False, False), pixel=orange, item_layout=SMALL))
check("小帳道具（重建取色：讀到開、要關）：點一次關掉寶箱", a["kind"] == "tap" and "關「寶箱+2」" in a["why"] and "點前讀到：開" in a["why"], a)


# ---- 跨場次把關（審查 B1）：mem 每場重建，acc 整個工作階段共用。用同一個 acc 連跑好幾場
# 2026-12-11 iPhone 8 實測：遊戲每出擊一場就把道具重設成關、並扣徽章（6216 → 3366）。出擊開房（coop.host_step）是邊界：
# 那一刻讀到開的道具，下一場第一次讀到關算正常重設、可以再點（每場還是最多 1 下、點後要翻成開）；其他「沒點卻變了」照舊停用。
def two_rounds(scr, frames_px, want, acc_extra=None, tgt=MAOU):
    """frames_px：每場一串畫面，每張是取色函式（畫面文字用 scr），或 (畫面文字, 取色函式)。回 (每場的動作列表, acc)。"""
    acc = dict(target=with_items(tgt, *want), role="host", host_name="K2", no_open_tap=True, item_layout=SMALL, **(acc_extra or {}))
    out = []
    for px_list in frames_px:
        m = {"acc": acc, "from_list": True}
        acts = []
        for px in px_list:
            it, px = px if isinstance(px, tuple) else (scr, px)
            acc["pixel"] = px
            acts.append(go(it, m))
        out.append(acts)
    return out, acc


def item_taps_of(acts):
    return [x for x in acts if x["kind"] == "tap" and x["why"].startswith("出擊道具")]


# 「開」被讀成「關」（真實取色：點了畫面也一直讀成關）：第 1 場點 1 次後停用，第 2 場 0 次
r, acc = two_rounds(I7_HOST, [[I7_PX] * 4, [I7_PX] * 4], (True, False))
n1, n2 = item_taps_of(r[0]), item_taps_of(r[1])
check("跨場次（真實 iPhone 7 房主，讀數點了不變）：第 1 場點 1 次、停用；第 2 場 0 次、直接出擊開房",
      len(n1) == 1 and not n2 and acc.get("item_layout_off") and "出擊開房" in r[1][0]["why"], (r, acc.get("item_layout_off")))
# 點後讀不到顏色：一樣停用
r, acc = two_rounds(I7_HOST, [[I7_PX, I7_PX, lambda x, y: None], [I7_PX] * 3], (True, False))
check("跨場次（點後讀不到顏色）：停用，第 2 場 0 次",
      len(item_taps_of(r[0] + r[1])) == 1 and "讀數沒翻過來" in acc.get("item_layout_off", ""), acc)
chest_on = lambda x, y: (200, 90, 20) if x < 0.2 else I7_PX(x, y)    # 重建：只有寶箱卡左框回橘色，其他照真實取色
# 遊戲沒重設、第 2 場讀到開、要開：不點、不停用
r, acc = two_rounds(I7_HOST, [[I7_PX, chest_on, chest_on], [chest_on] * 3], (True, False))
check("跨場次（重建：點後翻成開；第 2 場還是開）：驗證過、不停用；第 2 場讀到開不點",
      len(item_taps_of(r[0] + r[1])) == 1 and not acc.get("item_layout_off") and acc["item_sess"]["chest"]["verified"] and "寶箱+2 開" in r[1][0]["why"], (r, acc))

# ---- 真實 2026-12-11 iPhone 8 房主（神聖反律超究極）：第 1 場前持有 6216、第 2 場前 3366，兩張寶箱都是關（遊戲重設了）
SANTA = E.load_stage("xmas_santathese")
FX11 = "coop_items_1211"
R1 = load(f"{FX11}/r1_team_6216.vision.json")
R2 = load(f"{FX11}/r2_team_3366.vision.json")
R1_PX, R2_PX = pixel_of(f"{FX11}/r1_team_6216.jpg", ""), pixel_of(f"{FX11}/r2_team_3366.jpg", "")
on_of = lambda px: (lambda x, y: (200, 90, 20) if x < 0.2 else px(x, y))     # 重建：點後寶箱左框回橘色（沒有真實「已選」的小帳畫面）
check("1211 真實畫面：房主多人隊伍頁、目標關卡、持有數 6216／3366、寶箱讀到關",
      all(C.classify(x) == "team" and S.pw_box(x) and E.is_target_page(x, SANTA) for x in (R1, R2))
      and E.item_wallet(R1, 0.812) == 6216 and E.item_wallet(R2, 0.812) == 3366
      and E.item_selected(R1_PX, price_of(R1, "3000")) is False and E.item_selected(R2_PX, price_of(R2, "3000")) is False)
check("持有數（真實畫面）：主手機 35436／7796、iPhone 7 20324、iPad 2420",
      E.item_wallet(MAIN_TEAM, 0.754) == 35436 and E.item_wallet(MAIN_HP_ON, 0.754) == 7796
      and E.item_wallet(I7_HOST, 0.812) == 20324 and E.item_wallet(IPAD_OFF, 0.81) == 2420)
real2 = [[(R1, R1_PX), (R1, on_of(R1_PX)), (R1, on_of(R1_PX))], [(R2, R2_PX), (R2, on_of(R2_PX)), (R2, on_of(R2_PX))]]
r, acc = two_rounds(None, real2, (True, False), tgt=SANTA)
t1, t2 = item_taps_of(r[0]), item_taps_of(r[1])
check("跨場次（真實 1211：開著出擊後下一場重設成關）：第 2 場再點 1 次、翻成開、驗證過、不停用",
      len(t1) == 1 and len(t2) == 1 and "上一場出擊後遊戲重設" in t2[0]["why"] and not acc.get("item_layout_off")
      and acc["item_sess"]["chest"]["verified"] and all("出擊開房" in x[-1]["why"] and "寶箱+2 開" in x[-1]["why"] for x in r), (r, acc))
# 第 3 場：持有數只剩 366（重建：真實第 2 場畫面把 3366 改成 366）→ 不點、照常出擊，不停用；第 4 場又夠了（重建 6366）→ 照常點
R3 = rename(R2, **{"3366": "366"})
R4 = rename(R2, **{"3366": "6366"})
r, acc = two_rounds(None, real2 + [[(R3, R2_PX)] * 2, [(R4, R2_PX), (R4, on_of(R2_PX)), (R4, on_of(R2_PX))]], (True, False), tgt=SANTA)
check("餘額不夠（重建 366 < 3000）：這一場不開寶箱、日誌寫原因、不算調不過來、不停用；下一場夠了照常開",
      [len(item_taps_of(x)) for x in r] == [1, 1, 0, 1] and "徽章 366 不夠 3000，不開" in r[2][0]["why"] and "出擊開房" in r[2][0]["why"]
      and "調不過來" not in r[2][0]["why"] and not acc.get("item_layout_off"), [[a["why"] for a in x] for x in r])
# 持有數讀不到：數字不見、數字多讀了字 → 不點、照常出擊
for name, scr in (("數字沒讀到", [i for i in R2 if i["text"] != "3366"]), ("數字多讀了字「3366⇆」", rename(R2, **{"3366": "3366⇆"})),
                  ("標籤沒讀到", [i for i in R2 if "持有數" not in i["text"]])):
    m = mem(tgt=with_items(SANTA, True, False), pixel=R2_PX, item_layout=SMALL)
    a = go(scr, m)
    check(f"持有數讀不到（改過文字：{name}）：不開寶箱、照常出擊開房、不停用",
          a["kind"] == "tap" and "出擊開房" in a["why"] and "持有數讀不到，不開" in a["why"] and not m["acc"].get("item_layout_off"), a)
# 畫面有寶珠字樣（重建：classify 之前就會擋成危險畫面；這裡直接測道具的把關）
check("道具把關：畫面有「寶珠」／「購買」字樣 → 不開",
      all(E.item_afford(R2 + [{"text": w, "x": 0.5, "y": 0.3}], {}, "chest", "3000", 0.812) == "畫面有寶珠／購買字樣，不開" for w in ("寶珠", "購買")))
# 1211 的道具列是 3000／3000／6000／6000：0.444 的 6000 是愛心，不是 HP−10% → HP−10% 不動
a = go(R2, mem(tgt=with_items(SANTA, False, True), pixel=R2_PX, item_layout=SMALL))
check("HP−10%（真實 1211：道具列排法不同，0.444 是愛心）：不點，出擊開房寫原因",
      a["kind"] == "tap" and "出擊開房" in a["why"] and "敵人 HP−10% 道具列排法不同" in a["why"], a)

# ---- 讀數不可信（B1）仍擋住：重設例外只給「上一場出擊時是開、這一場第一次讀到關」
# 遊戲其實沒重設（還是開），第 2 場第一次誤讀成關：點 1 下（真的變成關）→ 點後讀到關、沒翻 → 停用；之後不再點，不會每場來回切
r, acc = two_rounds(None, real2[:1] + [[(R2, R2_PX), (R2, R2_PX), (R2, R2_PX)], [(R2, R2_PX)] * 3], (True, False), tgt=SANTA)
check("誤讀「開」成「關」：最多錯點 1 下就停用，第 3 場 0 下（不會每場來回切）",
      [len(item_taps_of(x)) for x in r] == [1, 1, 0] and "讀數沒翻過來" in acc.get("item_layout_off", ""), [[a["why"] for a in x] for x in r])
# 同一場：第一次讀到開，下一張沒點卻讀成關 → 停用（重設例外只給這一場的第一次讀數）
r, acc = two_rounds(None, real2[:1] + [[(R2, on_of(R2_PX)), (R2, R2_PX), (R2, R2_PX)]], (True, False), tgt=SANTA)
check("同一場裡沒點卻從開變成關：停用、不點",
      [len(item_taps_of(x)) for x in r] == [1, 0] and "沒點卻從開變成關" in acc.get("item_layout_off", ""), [[a["why"] for a in x] for x in r])
# 同一場：出擊開房點了但沒換頁（隊伍頁又出現，同一個 mem）讀到關 → 不算重設，停用、不點
r, acc = two_rounds(None, [real2[0] + [(R1, R1_PX), (R1, R1_PX)]], (True, False), tgt=SANTA)
check("出擊點了但隊伍頁又出現（同一場）讀到關：不算重設，停用、不再點",
      len(item_taps_of(r[0])) == 1 and "沒點卻從開變成關" in acc.get("item_layout_off", ""), [a["why"] for a in r[0]])
# 關 → 開 沒點：不是遊戲重設的方向，照舊停用
r, acc = two_rounds(None, [[(R1, R1_PX)], [(R2, on_of(R2_PX))] * 2], (False, False), tgt=SANTA)
check("上一場是關、這一場沒點卻讀成開：停用、不點",
      not item_taps_of(r[0] + r[1]) and "沒點卻從關變成開" in acc.get("item_layout_off", ""), [[a["why"] for a in x] for x in r])
# 沒有出擊邊界：上一場讀到開但沒點出擊開房（直接呼叫 items_step，不走 host_step），這一場讀成關 → 照舊停用
acc = dict(target=with_items(SANTA, True, False), role="host", host_name="K2", no_open_tap=True, item_layout=SMALL, pixel=on_of(R2_PX))
a0 = E.items_step(R2, {"acc": acc}, acc["target"], 0.812)
acc["pixel"] = R2_PX
r1 = [go(R2, {"acc": acc, "from_list": True}) for _ in range(2)]
check("上一場讀到開但沒有出擊（沒有邊界）、這場讀成關：停用、0 次",
      a0 is None and not item_taps_of(r1) and "沒點卻從開變成關" in acc.get("item_layout_off", ""), (a0, r1, acc.get("item_layout_off")))
# 停用只寫一次：停用那一場的出擊原因有寫，之後的場次不再重複
r, acc = two_rounds(I7_HOST, [[I7_PX] * 4, [I7_PX], [I7_PX]], (True, False))
check("跨場次：停用的原因只在停用那一場寫一次", sum("道具停用" in x["why"] for x in r[0] + r[1] + r[2]) == 1, r)
# 主手機（沒有 item_layout）不受影響：同一個 acc 兩場，每場照舊最多 2 下
acc = dict(target=with_items(ROA, True, False), role="host", host_name="K2", no_open_tap=True, pixel=MAIN_PX)
cnt = []
for _ in range(2):
    m = {"acc": acc, "from_list": True}
    cnt.append(sum(go(MAIN_TEAM, m)["why"].startswith("出擊道具") for _ in range(4)))
check("主手機（沒有版面）：照單人原樣，每場最多 2 下、沒有跨場次停用", cnt == [2, 2] and "item_layout_off" not in acc and "item_sess" not in acc, cnt)
# 主手機也是徽章（折扣價 2100／4200）：餘額不夠不開（改過文字：真實 35436 換成 2000／5000）
m = mem(tgt=with_items(ROA, True, False), pixel=MAIN_PX)
a = go(rename(MAIN_TEAM, **{"35436": "2000"}), m)
check("主手機（改過持有數 2000 < 2100）：不開寶箱、出擊開房寫原因、不算調不過來",
      a["kind"] == "tap" and "出擊開房" in a["why"] and "徽章 2000 不夠 2100，不開" in a["why"] and "調不過來" not in a["why"], a)
m = mem(tgt=with_items(ROA, True, True), pixel=MAIN_PX)
acts = [go(rename(MAIN_TEAM, **{"35436": "5000"}), m) for _ in range(4)]
check("主手機（改過持有數 5000，兩個都要開）：寶箱照舊最多 2 下；HP−10% 要 2100+4200=6300 不夠，不點",
      [x["why"].split("：")[0] for x in acts[:3]] == ["出擊道具", "出擊道具", "選擇隊伍"] and all("寶箱" in x["why"] for x in acts[:2])
      and "徽章 5000 不夠 6300，不開" in acts[2]["why"], acts)
m = mem(tgt=with_items(ROA, False, False), pixel=MAIN_HP_ON_PX)
a = go([i for i in MAIN_HP_ON if "持有數" not in i["text"]], m)
check("主手機（拿掉持有數）：要「關」的道具照樣點（關掉不用查餘額）", a["kind"] == "tap" and "關「敵人 HP−10%」" in a["why"], a)

# 有持有數的寶箱（真實：聖誕 32_king_team 寶箱標「8」、沒有價格字）：找不到就不動
xk = load("event_xmas_1209/32_king_team.vision.json")
m = {"acc": {"pixel": pixel_of("event_xmas_1209/32_king_team.jpg", ""), "item_layout": SMALL}}
a = E.items_step(xk, m, {"items": {"chest": True, "hp10": False}}, next(i for i in xk if S.norm(i["text"]) == "出擊")["y"])
check("小帳道具（真實聖誕：寶箱有持有數 8、沒有價格）：寶箱找不到、不點", a is None and m["item_seen"].get("寶箱+2") == "找不到", (a, m.get("item_seen")))
# 加入者：有 pixel、有版面也只按出擊
m = mem("join", tgt=with_items(ROA, True, True), pixel=I8_PX, item_layout=SMALL)
m["room_tapped"] = True
a = go(I8_TEAM, m)
check("小帳加入者（有道具列、pixel、版面）：不點道具，只按出擊", a["kind"] == "tap" and a["why"].startswith("選擇隊伍：出擊（加入房間") and not m.get("item_taps"), a)

# 寶珠／購買字樣蓋在隊伍頁上：當危險畫面停，不點道具也不出擊
for word in ("寶珠不足，要購買寶珠嗎？", "購買"):
    scr = IPAD_OFF + [{"text": word, "x": 0.5, "y": 0.5}, {"text": "購買", "x": 0.7, "y": 0.6}, {"text": "取消", "x": 0.3, "y": 0.6}]
    a = go(scr, mem(tgt=with_items(ROA, True, False), pixel=IPAD_PX))
    check(f"隊伍頁上有「{word}」（重建）：危險畫面，停、不點", C.classify(scr) == "danger" and a["kind"] == "stop", (C.classify(scr), a))


# 房主從主選單到難度列：和單人周回同一套規則（真實畫面）
for rel, word in (("event_main/01_home.json", "冒險"), ("event_main/04_roa_open.json", "")):
    m = mem()
    acts = [go(load(rel), m) for _ in range(3)]
    check(f"房主導航 {rel}", acts[-1]["kind"] == "tap" and (word in acts[-1]["why"]), acts[-1])
a = go(load("event/33_home.json"), mem("join"))
check("加入者在主選單（真實）：參加多人遊玩", a["kind"] == "tap" and "參加多人遊玩" in a["why"], a)

# ---------- 槽位與瞄準 ----------
P.NAMES.update(ipad="K2", main16pm="K.L", iphone8="A01", iphonexs="B37")
P.new_room()
P.merge_names(S.lobby_names(lob4))
blank = []
check("房間名字（真實）→ 每台知道自己是第幾顆",
      {d: P.my_slots(d, blank) for d in P.DEVS} == {"ipad": [1], "iphonexs": [2], "main16pm": [3], "iphone8": [4]},
      {d: P.my_slots(d, blank) for d in P.DEVS})
P.new_room()
P.NAMES.update(iphone8="A01", iphonexs="A28")
P.merge_names(S.lobby_names(load("coop/iphone8_lobby_roa.vision.json")))
P.merge_names(S.lobby_names(load("coop/ipad_lobby_3p.vision.json", "ipad")))      # 真實：iPad 讀成「AO1」
check("iPad 把 A01 讀成 AO1（真實）：仍認得", P.TEAM["names"][2] == "A01" and P.my_slots("iphone8", blank) == [2], P.TEAM["names"])
P.merge_names({1: "K2", 2: "Ａ？", 3: "A28", 4: "OK.L"})
check("讀壞的名字不蓋掉認得的、OK.L 認成 K.L", P.TEAM["names"] == {1: "K2", 2: "A01", 3: "A28", 4: "K.L"}, P.TEAM["names"])
P.merge_names({1: "K2", 2: "K.L", 3: "A01", 4: "A28"})
check("人換位置：整份更新", P.TEAM["names"] == {1: "K2", 2: "K.L", 3: "A01", 4: "A28"}, P.TEAM["names"])
P.NAMES.update(iphone8="A01", iphonexs="B37")
P.new_room()
check("新的一間：名字清空、不沿用上一場", P.TEAM["names"] == {} and P.my_slots("ipad", blank) == [])
field = [{"text": "1st", "x": 0.2, "y": 0.47}, {"text": "2nd", "x": 0.8, "y": 0.47}, {"text": "3rd", "x": 0.5, "y": 0.2}]
seen = {n: xy for n, xy in P.V.balls(field).items()}
r, why = P.TC.choose(1, seen, "ally", 0.56)
check("瞄最近隊友：1 顆往右上的 3rd，手指往左下拉", r and r["target"] == 3 and P.F.pull_deg(r["deg"], 0.56)[1][0] < 0.5
      and P.F.pull_deg(r["deg"], 0.56)[1][1] > 0.45, (r, why))
check("連線也能用指定格、路西法優先（以前選了也只會撞最近的隊友）", P.TC.choose(1, seen, "slot", 0.56, aim_slot=2)[0]["target"] == 2
      and P.TC.choose(1, seen, "lucifer", 0.56, lucifers=[2])[0]["target"] == 2)
r, why = P.TC.choose(1, {}, "ally", 0.56)
check("瞄不到：不拉，寫明原因（不再等 4 秒改輪流角度）", r is None and "找不到自己的球" in why and not hasattr(P, "NOAIM_S"), (r, why))
pl = [{"text": "1P", "x": 0.2, "y": 0.47}, {"text": "2P", "x": 0.8, "y": 0.47}]
P.PARTY[:] = list(P.DEVS)
check("四人房：只標 1P～4P 的帳號也找得到球（每人一顆，編號就是第幾顆）", set(P.player_balls(P.drop_shared_labels(pl), {})) == {1, 2}
      and set(P.player_balls(P.drop_shared_labels(pl), {1: (0, 0)})) == {2})
P.PARTY[:] = ["iphone8", "iphonexs"]
check("兩人房：1P、2P 是人的編號，不能當成第幾顆", P.player_balls(P.drop_shared_labels(pl), {}) == {})
P.PARTY[:] = list(P.DEVS)

P.NAMES.update(iphone8="A01", iphonexs="A28")
P.new_room()
P.merge_names(S.lobby_names(load("coop/main16pm_lobby_4p.vision.json")))      # 真實：第 4 次演練四台都在
check("四台都在的房間（真實）→ 每台的槽位", {d: P.my_slots(d, blank) for d in P.DEVS} == {"ipad": [1], "iphonexs": [2], "iphone8": [3], "main16pm": [4]},
      {d: P.my_slots(d, blank) for d in P.DEVS})
P.new_room()
m = mem("join", host_full=FULL)
m["room_tapped"] = True
a = go(load("coop/main16pm_team_roa_join.vision.json"), m)
check("主手機加入者隊伍頁（真實：羅亞）：出擊", a["kind"] == "tap" and "加入房間" in a["why"] and 0.62 < a["y"] < 0.65, a)

# ---------- 到齊判斷 ----------
P.new_room()
now = time.time()
for d in ("main16pm", "iphone8"):
    P.IN_LOBBY[d] = now
check("少一台回報：不算到齊", not P.all_in_lobby("ipad", now))
P.IN_LOBBY["iphonexs"] = now - 60
check("回報太舊：不算到齊", not P.all_in_lobby("ipad", now))
P.IN_LOBBY["iphonexs"] = now - 3
check("三台都剛回報：到齊", P.all_in_lobby("ipad", now))
P.new_room()
check("主手機當房主：看 iPad 和兩台小帳", not P.all_in_lobby("main16pm", now))


# ---------- 整場重播（假裝置，畫面照順序給） ----------
class Fake:
    can_switch, cheap_look, settle, last_png = False, True, 0, ""
    guard_app = False
    in_game = lambda self: True
    drag_hold_ms = 120

    def __init__(self, name, frames):
        self.name, self.frames, self.taps, self.drags, self.kept = name, list(frames), [], [], []

    def look(self):
        return self.frames.pop(0) if len(self.frames) > 1 else self.frames[0]

    def tap(self, x, y, why):
        self.taps.append(why)

    def drag(self, a, b, ms, why):
        self.drags.append((ms, why))

    def keep(self, tag):
        self.kept.append(tag)

    def ss(self):
        return None          # 替身沒量過 SS 位置：全自動 SS 不放（ms/battle/ss.py；專門的 SS 測試在 tools/test_ss_all.py）

    def aspect(self):
        return 0.56

    def mean_rgb(self, *a):
        return (130, 117, 72)


battle = load("bond/live1106/main16pm_battle4p.vision.json")
clear = [{"text": "STAGE CLEAR", "x": 0.5, "y": 0.4}]
home = load("event/33_home.json")
P.new_room()
d = Fake("main16pm", [home, rename(load("bond/20261104-224806/main16pm/143.vision.json"), 光明神殿="羅亞的劍術訓練", 時之間="究極"),
                      event_team(load("bond/20261104-224806/main16pm/063.vision.json")), lob4, battle, battle, clear, home])
opts = {"host": "ipad", "dry": False}
n = P.play_all(d, "join", ["roa"], "device:test", "", opts)
check("加入者整場重播：參加多人 → 點房間 → 出擊 → 戰鬥 → 過關",
      n == 1 and len(d.taps) == 3 and "房間" in d.taps[1] and d.drag_hold_ms == 30, (n, d.taps))
check("過關後帳本狀態是 ok（下次不會按「否」）", not FE.last_risky("device:test"))
check("加入者不寫「過關：」（四台只算一場）", not any("過關：" in x for x in LOGS))


# ---------- 連線 aim="smart" 接線（2026-12-07 Wave 2）：同一段真實畫面重播，關卡 aim 改 smart；smart 本身換成假的（不跑 ONNX） ----------
class SmartEyes:
    """假的看盤（重建，註明）：真實戰鬥畫面的 OCR 照常走，但「輪到誰、球在哪」直接給（第 1 顆、連兩張；四顆球固定位置），
    才能在沒有截圖檔的重播裡走到出手那一段。只用來驗證 aim＝smart 的接線，不驗證看盤。"""
    POS = {1: (0.5, 0.62), 2: (0.3, 0.55), 3: (0.7, 0.55), 4: (0.5, 0.4)}

    def __init__(self, name, rect):
        self.slot, self.n, self.err, self.how, self.turn_t, self.pos = 1, 2, "", "測試", 0.0, {}

    def see(self, png, items, t, strip):
        self.pos = {n: (x, y, t, "測試") for n, (x, y) in self.POS.items()}      # (x, y, 截圖時間, 怎麼看到的)
        return 1

    def balls(self):
        return {n: (b[0], b[1], b[2]) for n, b in self.pos.items()}

    def ready(self, *a):
        return self.balls()

    def add(self, *a):
        pass

    add_text = fired = away = interrupt = add


def smart_replay(aim, smart_ret):
    calls = {"smart": 0, "describe": 0, "choose": []}
    _ls, _ps, _ch, _ds = P.E.load_stage, P.SM.plan_smart, P.TC.choose, P.RP.describe
    _eyes, _slots = P.BE.Eyes, P.my_slots
    P.BE.Eyes, P.my_slots = SmartEyes, lambda name, items: [1]

    def ps(dev, stage, me, balls, account="", helper=""):
        calls["smart"] += 1
        calls["smart_args"] = (stage.get("aim"), me, sorted(balls), account, helper)
        return smart_ret

    def ch(*a, **kw):
        r = _ch(*a, **kw)
        calls["choose"].append((a[2], kw, r))
        return r

    def ds(route):
        calls["describe"] += 1
        return _ds(route)

    P.E.load_stage = lambda sid: dict(_ls(sid) or P.E.STAGES[sid], aim=aim)
    P.SM.plan_smart, P.TC.choose, P.RP.describe = ps, ch, ds
    try:
        P.new_room()
        dv = Fake("main16pm", [home, rename(load("bond/20261104-224806/main16pm/143.vision.json"), 光明神殿="羅亞的劍術訓練", 時之間="究極"),
                               event_team(load("bond/20261104-224806/main16pm/063.vision.json")), lob4, battle, battle, clear, home])
        n_ = P.play_all(dv, "join", ["roa"], "device:test_smart", "", {"host": "ipad", "dry": False})
    finally:
        P.E.load_stage, P.SM.plan_smart, P.TC.choose, P.RP.describe = _ls, _ps, _ch, _ds
        P.BE.Eyes, P.my_slots = _eyes, _slots
    return n_, dv, calls


SMART_OK = {"deg": 80.0, "mode": "clear_balance", "why": "測試用的智慧戰術結果", "path": [[0.5, 0.6], [0.6, 0.2]],
            "targets": [{"x": 0.5, "y": 0.3, "r": 0.06, "boss": True, "cd": 1, "urgent": True}], "kind": "pierce"}
n_, dv, cs = smart_replay("smart", (SMART_OK, ""))
shots = [w for ms_, w in dv.drags if w.startswith("發射：")]
ch_smart = [c for c in cs["choose"] if c[0] == "smart"]
check("連線 aim＝smart：TC.choose 收到 smart＝可呼叫的函式，而且真的呼叫了 smart.plan_smart（account、helper 傳空字串）",
      bool(ch_smart) and all(callable(kw.get("smart")) for _, kw, _ in ch_smart) and cs["smart"] >= 1 and cs["smart_args"][3:] == ("", ""), (cs["smart"], cs.get("smart_args")))
pk_ = ch_smart[0][2][0] if ch_smart else None
check("　smart 有路線：pick 的 kind＝smart、route 就是 smart 回的那份、發射文字用 smart 的 why、不呼叫 RP.describe",
      n_ == 1 and pk_ is not None and pk_["kind"] == "smart" and pk_["route"] is SMART_OK and pk_["deg"] == 80.0
      and shots and "測試用的智慧戰術結果" in shots[0] and cs["describe"] == 0, (n_, pk_ and pk_["kind"], shots[:1], cs["describe"]))
n_, dv, cs = smart_replay("smart", (None, "沒有穩健的路線（測試）"))
shots = [w for ms_, w in dv.drags if w.startswith("發射：")]
pk_ = cs["choose"][0][2][0] if cs["choose"] else None
check("　smart 回 None：退回最近隊友（kind＝ally），發射文字寫明智慧戰術沒有穩健的路線",
      cs["smart"] >= 1 and pk_ is not None and pk_["kind"] == "ally" and shots and "最近隊友" in shots[0] and "智慧戰術沒有穩健的路線" in shots[0],
      (cs["smart"], pk_, shots[:1]))
n_, dv, cs = smart_replay("ally", (SMART_OK, ""))
check("　aim 不是 smart（ally）：smart.plan_smart 一次都不呼叫，照樣出手", cs["smart"] == 0 and cs["choose"] and any(w.startswith("發射：") for _, w in dv.drags),
      (cs["smart"], len(cs["choose"])))
# 出手間隔內不跑智慧戰術（ONNX＋規劃）：靜態確認判斷寫在 TC.choose 前面，且只限 smart
_src = open(os.path.join(ROOT, "farm_coop.py"), encoding="utf-8").read()
_i_gate, _i_choose = _src.find('if tgt["aim"] == "smart" and now - last_shot < gap:'), _src.find("pick, why = TC.choose(")
check("　出手間隔（gap）還沒到時 aim＝smart 先不決策（判斷在 TC.choose 之前；非 smart 不受影響）", 0 < _i_gate < _i_choose, (_i_gate, _i_choose))


ptype = load("event_main/05_play_type.json")


class HostFake(Fake):
    def look(self):
        for x in ("main16pm", "iphone8", "iphonexs"):
            if self.taps and "出擊開房" in self.taps[-1]:
                P.IN_LOBBY[x] = time.time()
        return super().look()


d = HostFake("ipad", [ptype, roa_team, host_lob, conf, battle, clear, home])
n = P.play_all(d, "host", ["roa"], "device:h", "", opts)
check("房主整場重播：出擊開房 → 開始 → 是 → 過關",
      n == 1 and [t.split("：")[-1] for t in d.taps][-1] == "是" and any("過關：" in x for x in LOGS), (n, d.taps))
check("房主的過關記在帳本（一場一次）", json.load(open(FE.LEDGER, encoding="utf-8"))["device:h"]["roa"]["clears"] == 1)

d = HostFake("ipad", [ptype, roa_team, host_lob, host_lob, host_lob])
P.HALT.clear()
n = P.play_all(d, "host", ["roa"], "device:h", "", {"host": "ipad", "dry": True})
check("演練：不按開始", n == 0 and P.DRY_DONE.is_set() and not any("開始" in t for t in d.taps), d.taps)
P.close_room(d)
check("演練：房主按取消收掉房間", "取消" in d.taps[-1], d.taps)
P.DRY_DONE.clear()


def raises(dev, role, setup):
    P.HALT.clear()
    P.new_room()
    setup()
    try:
        P.play_all(dev, role, ["roa"], "device:x", "", opts)
    except P.F.RoundFailed as e:
        return str(e)
    finally:
        P.HALT.clear()
    return "沒有停"


_h, _s = P.HOST_LOBBY_S, P.STRANGER_S
P.STRANGER_S = -1
r = raises(Fake("ipad", [ptype, roa_team, host_lob, host_lob]), "host", lambda: None)
check("房裡滿了但不是我們的三台：停、不開始", "別人" in r, r)
P.STRANGER_S, P.HOST_LOBBY_S = _s, -1
r = raises(Fake("ipad", [ptype, roa_team, host_lob, host_lob]), "host", lambda: None)
check("等太久沒到齊：停，寫出缺哪幾台", "沒到齊" in r and "iphonexs" in r, r)
P.HOST_LOBBY_S = _h


class HaltFake(Fake):
    def look(self):
        if len(self.frames) == 2:
            P.HALT.set()             # 打到一半別台出問題
        return super().look()


P.new_room()
d = HaltFake("main16pm", [home, battle, battle, clear, home])
P.HALT.clear()
d.frames = [battle, battle, clear, home]
P.play_all(d, "join", ["roa"], "device:x", "", opts)
check("別台出問題時已經在打：打完這一場", P.HALT.is_set())
P.HALT.set()
try:
    P.play_all(Fake("main16pm", [home]), "join", ["roa"], "device:x", "", opts)
    r = "沒有停"
except P.F.RoundFailed as e:
    r = str(e)
check("別台出問題後不再開新的一場", r == "已停止", r)
P.HALT.clear()

class StartHalt(HostFake):
    def look(self):
        if self.taps and "開始" in self.taps[-1]:
            P.HALT.set()             # 點了開始、還在載入時別台出問題（沒有最終確認框）
        return super().look()


P.new_room()
d = StartHalt("ipad", [ptype, roa_team, host_lob, [{"text": "連線中", "x": 0.5, "y": 0.5}], battle, clear, home])
n = P.play_all(d, "host", ["roa"], "device:h", "", opts)
check("房主點了開始（沒有確認框）後別台出問題：打完這一場", n == 1 and P.HALT.is_set(), (n, d.taps))
P.HALT.clear()


full_box = load("coop/iphone7_box_full.vision.json")          # 真實：2026-11-30 11:06 A28 打完 4 場，怪物箱超載 2 隻
for frames, want in (([home, full_box], True), ([full_box], False)):
    P.new_room()
    P.SEEN.pop("iphonexs", None)
    d, err = Fake("iphonexs", frames), None
    try:
        P.play_all(d, "host", ["roa"], "device:x", "", opts)
    except P.F.RoundFailed as e:
        err = e
    check(f"怪物箱滿（真實，{'先看過主選單' if want else '第一張就是'}）：停、對話框一下都沒點、{'可以' if want else '不能'}存回並留著",
          err is not None and "怪物箱已滿" in str(err) and err.at_menu and P.can_keep("iphonexs") is want
          and not any(w in t for t in d.taps for w in ("擴充", "合成", "出售")), (err, d.taps, P.SEEN.get("iphonexs")))
P.HALT.clear()


class PauseFake(Fake):
    """每看一次畫面過 400 秒；前 5 張在暫停中。"""
    def look(self):
        CLOCK[0] += 400
        self.n = getattr(self, "n", 0) + 1
        if self.n > 5 and os.path.exists(FE.PAUSEFILE):
            os.remove(FE.PAUSEFILE)
        return super().look()


def paused_run(pause):
    CLOCK[0] = time_time()
    time.time = lambda: CLOCK[0]
    acc = dict(target=ROA, role="join", host_name="K2", no_open_tap=True)
    if pause:
        open(FE.PAUSEFILE, "w").close()
    try:
        return P.play_round(PauseFake("main16pm", [empty] * 5 + [battle, clear, home]), acc, "device:x")
    except P.F.RoundFailed as e:
        return str(e)
    finally:
        time.time = time_time
        if os.path.exists(FE.PAUSEFILE):
            os.remove(FE.PAUSEFILE)


CLOCK, time_time = [0.0], time.time
empty = [i for i in load("bond/20261104-224806/iphone8/137.vision.json") if not (0.24 < i["y"] < 0.33)]   # 還沒有房間
r = paused_run(True)
check("暫停中在募集名單等很久：不算逾時", r == "done", r)
r = paused_run(False)
check("沒暫停、等超過 15 分鐘：停", "還沒開打" in r, r)

# 小帳：打完、被停止都把遊戲留著；戰鬥中被停、自己出錯才關遊戲
CALLS, LEFT = [], []            # LEFT＝記過離開紀錄的帳號
PH = {"resume": False, "live": True, "keep": True}


class Phone:
    state = os.path.join(_TMP, "state")

    def switch(self, p, save_current=True, if_changed=None):
        assert if_changed == "stop", if_changed          # 連線一律「手機上有變動就停」
        if PH.get("stale"):                              # 和 msctl.switch 一樣：另一台的新存檔還沒同步過來，什麼都不動
            e = RuntimeError("另一台打過")
            e.untouched = e.stale = True
            e.short = f"{p} 在另一台打過、新存檔還沒同步過來"
            raise e
        CALLS.append("switch")

    def mark_left(self, p): LEFT.append(p)
    def kill_game(self): CALLS.append("kill")
    def saveback(self, p): CALLS.append("save")

    def resume(self, p):
        if PH["resume"]:
            CALLS.append("resume")
        return PH["resume"]

    def game_proc(self): return "1 x"

    def stale_here(self, p): return PH.get("stale", False)
    def mark_pending(self, p): pass
    def backup_unsure(self, p): CALLS.append("unsure") if PH.get("log_unsure") else None

    def save_live(self, p, proc, backup=True):
        if PH["live"]:
            CALLS.append("live")
        return PH["live"]

    def keep_open(self, p, proc):
        if PH["keep"]:
            CALLS.append("keep")
        return PH["keep"]


class Lock:
    class Busy(Exception):
        pass

    def lock_account(self, *a): return True
    def unlock_account(self, *a): CALLS.append("unlock")
    def account_owner(self, p): return {}


import types  # noqa: E402
P.R.orb_ledger = types.SimpleNamespace(begin=lambda *a: None, end=lambda *a: None, script_name=lambda: "t")
_dl, D.devlock = D.devlock, lambda: Lock()
_msctl = sys.modules.get("msctl")
sys.modules["msctl"] = types.SimpleNamespace(sync_after_saveback=lambda *a, **k: CALLS.append("sync"))
_play = P.play_all
sd = types.SimpleNamespace(name="iphone8", m=Phone(), can_switch=True)


def small(res, screens=("home",), battle=False, role="join"):
    """screens：這一輪依序看到的畫面（最後一張就是停下來時的畫面）。"""
    CALLS.clear()
    LEFT.clear()
    P.HALT.clear()
    P.DONE.clear()

    def fake(dev, role, schedule, key, name, o, resumed=False):
        GOT.update(resumed=resumed, role=role)
        for x in screens:
            P.note_screen(dev.name, x)
        P.SEEN[dev.name]["battle"] = battle
        if isinstance(res, Exception):
            raise res
        P.DONE[dev.name] = res
        return res
    P.play_all = fake
    P.run_worker(sd, P.small_worker, 2, "帳號", role, ["roa", "roa"], opts)
    want = ["帳號"] if "kill" in CALLS else []
    if LEFT != want:                 # 關遊戲離開一定要記離開紀錄（沿用的也是）；遊戲留著、存回過就不記
        check(f"離開紀錄（{CALLS}）", False, LEFT)
    return list(CALLS), P.HALT.is_set()


GOT = {}
STOPPED = lambda: P.F.RoundFailed("已停止")
r = small(2)
check("小帳打完：開著存回＋同步，再把遊戲留著，放鎖，不停別台", r == (["switch", "live", "sync", "keep", "unlock"], False) and GOT["resumed"] is False, r)
PH["resume"] = True
r = small(2)
check("同一個帳號的遊戲還開著：直接沿用，不換檔不關遊戲，開場不再點", r == (["resume", "live", "sync", "keep", "unlock"], False) and GOT["resumed"] is True, r)
r = small(STOPPED(), ())
check("沿用後還沒看畫面就被停止：遊戲還是留著", r[0] == ["resume", "live", "sync", "keep", "unlock"], r)
r = small(P.F.RoundFailed("打輸了", kind="lost"))
check("沿用後打輸：關遊戲、記離開紀錄（換下一個帳號才不會誤停）", (r[0], LEFT) == (["resume", "kill", "unlock"], ["帳號"]), (r, LEFT))
PH["resume"] = False
r = small(STOPPED(), ())
check("剛換帳號、還沒看畫面就被停止：關遊戲", r[0] == ["switch", "kill", "unlock"], r)
for scr in (("home",), ("room_list", "loading"), ("home", "unknown", "blank"), ("lobby", "room_closed"), ("result", "home")):
    r = small(STOPPED(), scr)
    check(f"停在選單（{'→'.join(scr)}）：存回＋同步，遊戲留著", r[0] == ["switch", "live", "sync", "keep", "unlock"], r)
for scr in (("unknown",), ("home", "lobby"), ("lobby", "loading"), ("room_list", "team", "loading"), ("home", "battle", "loading"),
            ("home", "result"), ("home", "danger"), ("home", "defeat"), ("home", "resume_quest"), ("home", "app_error")):
    r = small(STOPPED(), scr)
    check(f"不確定在選單上（{'→'.join(scr)}）被停止：關遊戲、不存回", r[0] == ["switch", "kill", "unlock"], r)
r = small(STOPPED(), ("home",), battle=True)
check("這一場打到一半：關遊戲、不存回", r[0] == ["switch", "kill", "unlock"], r)
r = small(P.F.RoundFailed("出錯"))
check("小帳自己出錯：關遊戲、不存回，通知別台不再開新場", r == (["switch", "kill", "unlock"], True), r)
r = small(P.F.RoundFailed("危險畫面", kind="fatal"))
check("危險畫面：關遊戲、不存回", r[0] == ["switch", "kill", "unlock"], r)
r = small(0)
check("演練：存回＋同步，遊戲留著", r[0] == ["switch", "live", "sync", "keep", "unlock"], r)
def box_full():
    e = P.F.RoundFailed("怪物箱已滿")
    e.at_menu = True
    return e


for scr, want in ((("home", "quest_grid", "box_full"), True), (("room_list", "box_full"), True), (("quest_grid", "box_full", "box_full"), True),
                  (("box_full",), False), (("home", "lobby", "box_full"), False), (("home", "result", "box_full"), False), (("home", "team", "box_full"), False)):
    r = small(box_full(), scr)
    check(f"怪物箱滿（{'→'.join(scr)}）：{'存回＋同步，遊戲留著' if want else '不確定在選單上，關遊戲、不存回'}，通知別台不再開新場",
          r == (["switch", "live", "sync", "keep", "unlock"] if want else ["switch", "kill", "unlock"], True), r)
r = small(box_full(), ("home", "box_full"), battle=True)
check("怪物箱滿但這一場還沒確定打完：關遊戲、不存回", r[0] == ["switch", "kill", "unlock"], r)
PH["stale"] = True
r = small(2)
check("另一台的新存檔還沒同步過來：完全不碰手機，通知別台不開打", r == (["unlock"], True), r)
check("　最後一行寫得出原因", "手機上的存檔沒有覆蓋、沒有開打：帳號 在另一台打過" in P.R.end_line("活動冒險結束"), P.R.END_NOTES)
P.R.END_NOTES.clear()
PH["stale"] = False
_play_round, GOT["n"] = P.play_round, 0
P.play_round = lambda dev, acc, key: "done"
P.CKPT["iphone8"] = lambda: CALLS.append("ckpt")
for menu, want in ((True, ["ckpt", "ckpt"]), (False, [])):
    CALLS.clear()
    P.HALT.clear()
    P.SEEN["iphone8"] = {"menu": menu}
    n = _play(sd, "join", ["roa"] * 3, "帳號", "A01", opts)
    check(f"連打 3 場：{'前 2 場打完各存回一次，最後一場留給收尾' if menu else '不確定在選單上就先不存'}", (n, CALLS) == (3, want), (n, CALLS))


def boom():
    raise RuntimeError("存不了")


P.CKPT["iphone8"], P.SEEN["iphone8"] = boom, {"menu": True}
try:
    r = _play(sd, "join", ["roa"] * 3, "帳號", "A01", opts)
except RuntimeError as e:
    r = str(e)
check("打完一場存不了：不開下一場", r == "存不了" and P.DONE["iphone8"] == 1, (r, P.DONE))
P.CKPT.clear()
P.play_round = _play_round
PH["live"] = False
r = small(2)
check("開著存回時檔案不穩定：照舊關遊戲存回＋同步", r == (["switch", "save", "sync", "unlock"], False), r)
PH.update(live=True, keep=False)
r = small(STOPPED())
check("被停止但記不下來：已存回，照舊關遊戲", r[0] == ["switch", "live", "sync", "kill", "unlock"], r)
P.play_all = _play
D.devlock = _dl
if _msctl:
    sys.modules["msctl"] = _msctl
else:
    sys.modules.pop("msctl", None)
P.HALT.clear()

# ---------- 三台連線、小帳當房主、SS 的 OK 燈 ----------
P.HALT.clear()
for f, dv, want in (("ipad_battle_ss_ready", "ipad", 4), ("iphone8_battle_ss_ready", "iphone8", 4)):
    it = load(f"coop/{f}.vision.json", dv)
    lights = [i for i in it if S.ss_light(i)]
    bare = lights + [{"text": "100246", "x": 0.5, "y": 0.75}]        # 重建：同一張真實畫面，只剩 SS 燈和數字（沒讀到「BATTLE」）
    check(f"{f}（真實）：是戰鬥，SS 集滿的 OK 燈都認得", C.classify(it) == "battle" and len(lights) >= want, (C.classify(it), len(lights)))
    for role in ("host", "join"):
        m = mem(role)
        m["battled"] = True
        a = go(bare, m)
        check(f"{f}：只讀到 SS 的 OK 燈 → 不當彈窗、不點（{role}）", C.classify(bare) == "unknown" and a["kind"] == "wait", (C.classify(bare), a))
    real_ok = bare + [{"text": "OK", "x": 0.5, "y": 0.79}]
    check(f"{f}：真的有中間的 OK 彈窗 → 照點中間那顆", C.classify(real_ok) == "popup" and S.ok_button(real_ok)["x"] == 0.5)
check("彈窗的 OK（歷史紀錄最常見的位置）都不會被當成 SS 燈", not any(S.ss_light({"text": "OK", "x": x, "y": y}) for x, y in (
    (0.5, 0.699), (0.499, 0.796), (0.5, 0.853), (0.5, 0.648), (0.5, 0.75), (0.5, 0.8))))

three = load("coop/ipad_lobby_3p.vision.json", "ipad")             # 真實：房主加兩台小帳
def twice(items, **kw):
    mm = mem(**kw)
    return [go(items, mm) for _ in range(2)]


for ready, joiners, want in ((True, 2, "tap"), (False, 2, "wait"), (True, 3, "wait"), (True, 1, "wait")):
    x = twice(three, ready=ready, joiners=joiners)
    check(f"房間（真實，2 人加入）：要 {joiners} 人、{'全員回報' if ready else '還沒回報'} → 第二張才可能開始：{want}",
          x[0]["kind"] == "wait" and x[1]["kind"] == want and (want == "wait" or x[1]["why"] == C.START_WHY), x)
stranger = [dict(i, text="路人") if "加者受理中" in i["text"] else i for i in three]
check("三台：第 4 格有陌生人但「4P」漏讀 → 不開始", all(x["kind"] == "wait" for x in twice(stranger, ready=True, joiners=2)))
m = mem(ready=True, joiners=2)
acts = [go(x, m) for x in (three, stranger, three, three)]
check("三台：中間一張看到有人 → 重新數兩張才開始", [x["kind"] for x in acts] == ["wait", "wait", "wait", "tap"], acts)

# 真實：2026-11-30 09:12 iPhone 7（A28）開房演練、09:11 iPad 怪物箱已滿
A28 = dict(tgt=MAOU, host_name="A28")
for n, want in (("recruit_method", "和大家一起"), ("team", "出擊開房")):
    it = load(f"coop/iphone7_host_{n}.vision.json")
    a = go(it, mem("host", **A28))
    check(f"iPhone 7 當房主 {n}（真實：巴迪岡迪）：{want}", a["kind"] == "wait" or want in a["why"], a)
it = load("coop/iphone7_host_lobby.vision.json")
check("iPhone 7 當房主的房間（真實）：1P 認得是 A28，還沒到齊不開始",
      C.classify(it) == "lobby" and C.is_host(S.lobby_names(it).get(1) or "", "A28") and go(it, mem("host", ready=True, joiners=2, **A28))["kind"] == "wait", S.lobby_names(it))
if os.path.exists(os.path.join(FX, "coop", "iphone8_lobby_a28host.vision.json")):
    it = load("coop/iphone8_lobby_a28host.vision.json")
    check("iPhone 8 在 A28 開的房間（真實）：等房主開始", go(it, mem("join", **A28))["kind"] == "wait")
it = load("coop/ipad_box_full.vision.json", "ipad")
for role in ("host", "join"):
    a = go(it, mem(role))
    check(f"iPad 怪物箱已滿（真實，{role}）：停、不點擴充／合成／出售", C.classify(it) == "box_full" and a["kind"] == "stop", a)

# 體力罐（2026-12-08 使用者改規則）：每一台、房主與加入者都可以用帳上已有的體力罐，不再傳 no_cans（舊規則只准主帳）
_pr, _acc = P.play_round, {}
P.play_round = lambda dev, acc, key: _acc.update({dev.name: dict(acc)}) or "done"
P.HALT.clear()
for n_, sw in (("ipad", False), ("main16pm", False), ("iphone8", True), ("iphonexs", True)):
    d = Fake(n_, [[]])
    d.can_switch = sw
    P.play_all(d, "host", ["roa"], "device:cans", "", {"host": "ipad", "dry": False})
    check(f"{n_} 當房主：不再帶 no_cans（體力罐照指揮艙開關）", "no_cans" not in _acc[n_], _acc[n_].get("no_cans"))
    check(f"{n_}：{'小帳不用' if sw else '一定'}檢查前景 App", d.guard_app is (not sw), d.guard_app)
P.play_round = _pr

# 體力不夠：房主／加入者 × iPad 真圖／iPhone 手動重建 × 體力罐開關（真圖 tools/fixtures/bond/ipad_stamina；
# iPhone 版面是手動重建（AGENTS §2）tools/fixtures/stamina_1208/iphone_stamina.rebuilt.json，同一張真圖的遊戲座標）
_ipad_st = load("bond/ipad_stamina.vision.json", "ipad")
_ip_st = load("stamina_1208/iphone_stamina.rebuilt.json")
for role in ("host", "join"):
    for what, it in (("iPad 真圖", _ipad_st), ("iPhone 手動重建", _ip_st)):
        a = go(it, mem(role, dict(MAOU, stamina_cans=True)))
        check(f"體力不夠（{what}，{role}，體力罐開著）-> 點體力罐", C.classify(it) == "stamina" and a["kind"] == "tap" and "體力罐" in a["why"]
              and abs(a["x"] - 0.515) < 0.02 and abs(a["y"] - 0.731) < 0.02, a)
        a = go(it, mem(role, dict(MAOU, stamina_cans=False)))
        check(f"體力不夠（{what}，{role}，體力罐關著）-> 停，不點", a["kind"] == "stop", a)
a = C.step("stamina", [{"text": "體力罐", "x": 0.5, "y": 0.5}, {"text": "OK", "x": 0.5, "y": 0.6}], mem("join", dict(MAOU, stamina_cans=True)))
check("手動重建：只有「體力罐」字、沒有持有數（加入者）-> 停，不點", a["kind"] == "stop" and "持有數" in a["why"], a)
_orb = load("stamina_1208/orb_stamina.rebuilt.json")
for role in ("host", "join"):
    a = go(_orb, mem(role, dict(MAOU, stamina_cans=True)))
    check(f"手動重建：寶珠回體力視窗（{role}）-> 危險、停，不點", C.classify(_orb) == "danger" and a["kind"] == "stop" and a.get("fatal"), a)
for n in ("iphone8", "iphone7"):
    it = load(f"coop/{n}_after_cancel.vision.json")
    a = go(it, dict(mem("host", MAOU, host_name="A28"), from_list=False))
    check(f"小帳房主一開始停在「房間已關」（真實 {n}）：按重新搜尋離開", a["kind"] == "tap" and "重新搜尋" in a["why"], a)
a = C.step("mp_filter", [{"text": "主選單", "x": 0.09, "y": 0.987}], mem("host", MAOU))
check("小帳房主一開始停在多人搜尋頁：回主選單", a["kind"] == "tap" and "主選單" in a["why"] and a["y"] > 0.9, a)


def party(devs, host, names):
    P.PARTY[:] = list(devs)
    P.CFG["host"] = host
    P.NAMES.clear()
    P.NAMES.update({"ipad": "K2", "main16pm": "K.L", "iphone8": "A01", "iphonexs": "A28"})
    P.new_room()
    P.merge_names(names)
    return {d: P.my_slots(d, blank) for d in devs}


THREE = ("ipad", "iphone8", "iphonexs")
r = party(THREE, "iphonexs", {1: "A28", 2: "A01", 3: "K2（道具全開好嗎）"})
check("三台、iPhone 7 當房主：房主 1、4 號，其他各一顆", r == {"ipad": [3], "iphone8": [2], "iphonexs": [1, 4]}, r)
r = party(THREE, "ipad", {1: "K2（道具全開好嗎）", 2: "A28", 3: "AO1"})
check("三台、iPad 當房主：房主 1、4 號", r == {"ipad": [1, 4], "iphone8": [3], "iphonexs": [2]}, r)
r = party(THREE, "ipad", {1: "K2（道具全開好嗎）", 2: "A28"})
check("三台、還缺一個名字：房主不會只拿一顆就當作對了", r["ipad"] in ([], [1, 4]) and r["ipad"] != [1], r)
r = party(P.DEVS, "iphone8", {1: "A01", 2: "K.L", 3: "A28", 4: "K2（道具全開好嗎）"})
check("四台、iPhone 8 當房主：每台一顆", r == {"ipad": [4], "main16pm": [2], "iphone8": [1], "iphonexs": [3]}, r)
now = time.time()
party(THREE, "iphonexs", {})
P.IN_LOBBY.update({"ipad": now, "iphone8": now})
check("三台：另外兩台都回報就算到齊，不等主手機", P.all_in_lobby("iphonexs", now))
P.IN_LOBBY.pop("ipad")
check("三台：少一台回報就不算到齊", not P.all_in_lobby("iphonexs", now))
fld = [{"text": "1st", "x": 0.5, "y": 0.3}, {"text": "2nd", "x": 0.3, "y": 0.4}, {"text": "3rd", "x": 0.7, "y": 0.4}, {"text": "4th", "x": 0.5, "y": 0.6}]
seen = P.V.balls(fld)
check("三台的房主有 2 顆：浮起來的是哪一張，就從哪一顆瞄（不再用「少了哪個標籤」猜）",
      P.TC.choose(1, seen, "ally", 0.56)[0]["why"].startswith("第 1 顆→") and P.TC.choose(4, seen, "ally", 0.56)[0]["why"].startswith("第 4 顆→"))

for rel, role, host in (("iphone8_room_list_empty", "host", "A28"),):
    a = go(load(f"coop/{rel}.vision.json"), dict(mem("host", MAOU, host_name=host), from_list=False))
    check("小帳當房主，一開始停在募集名單（真實）：先等或回主選單，不加入別人的房間", "房間」" not in a["why"] and "搜尋" not in a["why"], a)
D.devlock = lambda: Lock()
sys.modules["msctl"] = types.SimpleNamespace(sync_after_saveback=lambda *a, **k: CALLS.append("sync"))
CLOSED = []
_close, P.close_room = P.close_room, lambda d: CLOSED.append(d.name)
PH.update(resume=False, live=True, keep=True)
P.PARTY[:] = list(THREE)
for res in (2, 0, STOPPED(), P.F.RoundFailed("出錯")):
    CLOSED.clear()
    r = small(res, role="host")
    check(f"小帳當房主（{res}）：一定會收掉開著的房間", CLOSED == ["iphone8"] and GOT["role"] == "host", (CLOSED, r))
CLOSED.clear()
small(2)
check("小帳當加入者：不碰房間", CLOSED == [], CLOSED)
P.close_room = _close


class HostDev:
    """小帳房主：先看到房間，按取消後看到隊伍頁（或還在房間）。"""
    name, can_switch, guard_app = "iphonexs", True, False

    def __init__(self, after): self.q, self.taps = [load("coop/ipad_lobby_3p.vision.json", "ipad"), after], []
    def look(self): return self.q.pop(0)
    def tap(self, x, y, why): self.taps.append(why)


for after, want in ((load("coop/ipad_team_roa_multi.vision.json", "ipad"), True), (load("coop/ipad_lobby_3p.vision.json", "ipad"), False)):
    d = HostDev(after)
    P.SEEN["iphonexs"] = {"menu": False, "battle": False}
    P.close_room(d)
    check(f"小帳房主收房間後{'回到選單：可以留著遊戲' if want else '還在房間：不能留著'}", len(d.taps) == 1 and P.can_keep("iphonexs") is want, (d.taps, P.SEEN["iphonexs"]))
D.devlock = _dl
if _msctl:
    sys.modules["msctl"] = _msctl
else:
    sys.modules.pop("msctl", None)
P.PARTY[:] = list(P.DEVS)
P.CFG["host"] = "ipad"
P.HALT.clear()

# ---------- 最終確認（真實：2026-11-04 iPad 三人房，對話框沒蓋到左邊的 1P～3P） ----------
cf = load("coop/ipad_start_confirm.vision.json", "ipad")
drop = lambda it, *w: [i for i in it if i["text"] not in w]
p4 = cf + [{"text": "4P", "x": 0.06, "y": 0.58}]
a = go(cf, mem(ready=True, joiners=2))
check("最終確認（真實，三台）：按「是」並存圖", a["kind"] == "tap" and a["why"] == "最終確認：是" and 0.28 < a["x"] < 0.35 and a.get("keep"), a)
it = load("coop/iphone7_start_confirm.vision.json")
a = go(it, mem("host", ready=True, joiners=2, **A28))
check("iPhone 7 最終確認（真實：2026-11-30 三台實戰）：按「是」", C.classify(it) == "lobby" and a["kind"] == "tap" and a["why"] == "最終確認：是" and 0.28 < a["x"] < 0.35, a)
check("最終確認：多了 4P → 停，不按", go(p4, mem(ready=True, joiners=2))["kind"] == "stop")
check("最終確認：四台時有 4P → 按「是」", go(p4, mem(ready=True, joiners=3))["kind"] == "tap")
check("最終確認：演練中或沒到齊 → 停", go(cf, mem(ready=False, joiners=2))["kind"] == go(cf, mem(ready=True, joiners=2, dry=True))["kind"] == "stop")
m = mem(ready=True, joiners=2)
acts = [go(drop(cf, "3P"), m) for _ in range(7)]
check("最終確認：3P 一直讀不到 → 先等，最後停，不按", acts[0]["kind"] == "wait" and any(x["kind"] == "stop" for x in acts) and all(x["kind"] != "tap" for x in acts), acts)
m = mem(ready=True, joiners=2)
acts = [go(x, m) for x in (drop(cf, "3P"), cf)]
check("最終確認：漏讀一張，下一張讀到 → 按「是」", [x["kind"] for x in acts] == ["wait", "tap"], acts)
a = go(drop(cf, "是"), mem(ready=True, joiners=2))
check("最終確認：「是」漏讀 → 用「否」推", a["kind"] == "tap" and abs(a["x"] - 0.312) < 0.01 and abs(a["y"] - 0.646) < 0.01, a)
check("最終確認：「是」漏讀又多了 4P → 停", go(drop(p4, "是"), mem(ready=True, joiners=2))["kind"] == "stop")
m = mem(ready=True, joiners=2)
acts = [go(drop(cf, "是", "否"), m) for _ in range(7)]
check("最終確認：「是」「否」都讀不到 → 等幾張就停", acts[0]["kind"] == "wait" and any(x["kind"] == "stop" for x in acts) and all(x["kind"] != "tap" for x in acts), acts)
m = mem(ready=True, joiners=2)
go(three, m)
C.step("loading", [], m)
check("離開房間後，「連續兩張都到齊」重新算", m["full_n"] == 0 and go(three, m)["kind"] == "wait", m.get("full_n"))
m = mem(ready=True, joiners=2)
m["from_list"] = True
rl = load("coop/iphone7_room_list_empty.vision.json")
acts = [go(rl, m) for _ in range(9)]
check("房主退回募集名單：先等，幾張後停", acts[0]["kind"] == "wait" and any(x["kind"] == "stop" for x in acts) and all(x["kind"] != "tap" for x in acts), acts)
m = dict(mem(ready=True, joiners=2), from_list=True, battled=True, cleared=True)
check("房主打完回到募集名單：算完成", go(rl, m)["kind"] == "done")

# ---------- 參數 ----------
P.FE.ACCOUNTS_JSON = os.path.join(_TMP, "acc.json")
json.dump({"a": {"name": "A01"}, "b": {"name": "B02"}, "c": {}}, open(P.FE.ACCOUNTS_JSON, "w"))
check("--accounts 正常", P.parse_accounts("iphone8=a,iphonexs=b") == {"iphone8": "a", "iphonexs": "b"})
_argv, sys.argv = sys.argv, ["x", "--plan", "roa:1", "--host", "ipad", "--smalls-only", "--accounts", "iphone8=a,iphonexs=b"]
_open0, P.R.open_devices = P.R.open_devices, lambda *x, **k: (_ for _ in ()).throw(AssertionError("不該連裝置"))
try:
    P.main()
    ok = False
except SystemExit as e:
    ok = "房主只能是" in str(e) and "ipad" not in str(e)
check("兩台模式：iPad 不能當房主，也不會連到 iPad", ok)
P.R.open_devices = _open0
OPENED = []
sys.argv = ["x", "--plan", "kemono:1", "--host", "iphonexs", "--smalls-only", "--accounts", "iphone8=a,iphonexs=b"]
_stat, P.set_status = P.set_status, lambda *x, **k: None
_fe, P.FE.write_status = P.FE.write_status, lambda **k: None
_lg, P.log = P.log, lambda *x: None
P.R.open_devices = lambda names, *x: OPENED.append(list(names)) or []
P.main()
check("兩台模式：可以開打，只連兩台小帳", OPENED == [["iphone8", "iphonexs"]], OPENED)
P.R.open_devices, P.set_status, P.FE.write_status, P.log = _open0, _stat, _fe, _lg
P.PARTY[:] = list(P.DEVS)

# ---------- 兩台連線：每人兩顆球 ----------
TWO = ("iphone8", "iphonexs")
bar4 = lambda *n: [{"text": t, "x": x, "y": 0.875} for t, x in zip(n, (0.11, 0.30, 0.49, 0.68)) if t]
r = party(TWO, "iphonexs", {1: "A28", 2: "A01"})
check("兩台：房間的 1P、2P 是人的編號，不能當成球的編號", r == {"iphone8": [], "iphonexs": []}, r)
r = {d: P.my_slots(d, bar4("A28", "AO1", "A28", "A01")) for d in TWO}
check("兩台：隊伍列 A28、A01、A28、A01 → 1、3 和 2、4", r == {"iphone8": [2, 4], "iphonexs": [1, 3]}, r)
P.new_room()
r = {d: P.my_slots(d, bar4("A28", "", "A28", "")) for d in TWO}
check("兩台：只讀到一個人的兩格 → 另一個人就是剩下兩格", r == {"iphone8": [2, 4], "iphonexs": [1, 3]}, r)
P.new_room()
check("兩台：只讀到一格 → 不猜", P.my_slots("iphonexs", bar4("A28", "", "", "")) == [])
P.new_room()
check("兩台：三格都讀成同一個人 → 不採用", P.my_slots("iphonexs", bar4("A28", "A28", "A28", "A01")) == [])
P.new_room()
check("兩台：別人的名字不算", P.my_slots("iphonexs", bar4("A28", "路人", "路人", "路人")) == [])
P.PARTY[:] = list(TWO)


class _EyeT:
    def __init__(self, slot=None, n=0):
        self.slot, self.n = slot, n


DR = lambda m, sl, now, last: P.my_turn(_EyeT(m.get("turn"), m.get("turn_n", 0)), sl, now, m.get("shot_turn"), last)
check("兩台：自己的卡只浮一張 → 再看一張", not DR({"turn": 1, "turn_n": 1}, [1, 3], 100, 0))
check("兩台：自己的卡連兩張都浮著 → 拉", DR({"turn": 1, "turn_n": 2}, [1, 3], 100, 0))
check("兩台：浮起來的是別人的卡 → 不拉", not DR({"turn": 2, "turn_n": 9}, [1, 3], 100, 80))
check("兩台：同一顆剛拉過 → 18 秒內不重拉（球多半還在飛）", not DR({"turn": 1, "turn_n": 5, "shot_turn": 1}, [1, 3], 100, 90))
check("兩台：同一顆拉過 18 秒還在 → 可以看要不要再拉（還要確定球停了，見 test_battle_flow）", DR({"turn": 1, "turn_n": 9, "shot_turn": 1}, [1, 3], 114, 95))
check("兩台：換成自己的另一顆 → 馬上可以拉", DR({"turn": 3, "turn_n": 2, "shot_turn": 1}, [1, 3], 100, 98))
for n_, party_ in (("兩", TWO), ("四", P.DEVS)):
    P.PARTY[:] = list(party_)
    check(f"{n_}人房：一直認不出輪到誰、不知道自己是哪顆、一直是別人 → 等再久都不拉（沒有保底盲射）",
          not any(DR(m_, sl_, 9999, 0) for m_, sl_ in (({"turn": None, "turn_n": 99}, [1]), ({"turn": 1, "turn_n": 99}, []), ({"turn": 2, "turn_n": 99}, [1]), ({}, [1]))))
P.PARTY[:] = list(P.DEVS)
check("四人房：也要自己的卡連兩張都浮著才拉（以前沒有「思考中」就一直拉）", not DR({"turn": 2, "turn_n": 1}, [2], 100, 0) and DR({"turn": 2, "turn_n": 2}, [2], 100, 0))
check("四人房：同一顆 8 秒內不重拉", not DR({"turn": 2, "turn_n": 5, "shot_turn": 2}, [2], 100, 95) and DR({"turn": 2, "turn_n": 5, "shot_turn": 2}, [2], 104, 95))
check("沒有保底拉弓的程式", not hasattr(P, "duo_ready") and not hasattr(P, "DUO_FORCE_S"))
P.PARTY[:] = list(TWO)
# 出手後連拍
SEEN_B, GL = [], []
_sight, P.shot_log.sight = P.shot_log.sight, lambda d, b, t, t2=0: SEEN_B.append((d, b))
_fl, P.V.find_labels = P.V.find_labels, lambda a: {1: (.5, .5, .9)}
_ld, P.V.load = P.V.load, lambda f, r: f
_bs, P.BURST_S = P.BURST_S, 0.05


class Cam:
    name, cheap_look = "iphonexs", True

    def glance(self):
        GL.append(1)
        time.sleep(0.01)
        return "x"


P.PARTY[:] = list(TWO)
_t0 = time.time()
P.burst(Cam(), True)
check("兩台：出手後連拍並記下位置，時間到就停", 0.04 < time.time() - _t0 < 1.0 and len(SEEN_B) == len(GL) >= 1, len(GL))
GL.clear()
P.burst(Cam(), False)
P.PARTY[:] = list(THREE)
P.burst(Cam(), True)
P.PARTY[:] = list(TWO)
Cam.cheap_look = False
P.burst(Cam(), True)
check("看不到球號、三台、或截圖會發燙的裝置：不連拍", GL == [])
Cam.cheap_look = True
Cam.glance = lambda self: (_ for _ in ()).throw(OSError("USB 斷線"))
_lg2, P.log = P.log, lambda *x: GL.append(x)
P.burst(Cam(), True)
check("連拍失敗：只寫日誌", len(GL) == 1 and "不影響戰鬥" in GL[0][0], GL)
P.shot_log.sight, P.V.find_labels, P.V.load, P.BURST_S, P.log = _sight, _fl, _ld, _bs, _lg2
P.PARTY[:] = list(P.DEVS)
# A01 的球標成 1P／2P（真實：2026-11-30 17:10）：用 A28 同時看到的 1st～4th
# 2026-12-16 iPhone XS 取代 iPhone 7：現役兩台小帳（iphone8＋iphonexs）畫面比例不同、產品刻意不共用球位置（farm_coop.board_balls）。
# 下面這段測「畫面比例相同的兩台小帳共用、較早截圖不能蓋掉新的」這套合併邏輯（產品端還在）：暫時用同比例的 iphone8＋iphone7 當小帳；XS 的「不共用」在後面另外驗
assert P.D.PROFILES["iphone7"]["aspect"] == P.D.PROFILES["iphone8"]["aspect"]
_smalls_keep, P.SMALLS = P.SMALLS, ("iphone8", "iphone7")
P.PARTY[:] = ["iphone8", "iphone7"]
P.new_room()
o7 = [{"text": "Znd，", "x": 0.516, "y": 0.606}, {"text": "3rd", "x": 0.605, "y": 0.655}, {"text": "1St", "x": 0.845, "y": 0.543}]
o8 = [{"text": "ZP", "x": 0.511, "y": 0.609}, {"text": "23", "x": 0.513, "y": 0.666}, {"text": "1R", "x": 0.839, "y": 0.545}]
b0 = P.board_balls("iphone8", P.V.balls(o8), 100.0, 95.0)
P.board_balls("iphone7", P.V.balls(o7), 101.0, 95.0)
b1 = P.board_balls("iphone8", P.V.balls(P.drop_shared_labels(o8)), 102.0, 100.0)
check("兩台：自己的畫面只有 1P／2P → 用另一台同一回合看到的球號", b0 == {} and set(b1) == {1, 2, 3} and abs(b1[2][1] - 0.636) < 1e-6, (b0, b1))
check("兩台：上一回合看到的位置不能用", P.board_balls("iphone8", P.V.balls([]), 110.0, 105.0) == {})
P.board_balls("iphone7", P.V.balls([{"text": "1st", "x": 0.1, "y": 0.3}]), 99.0, 0.0)
check("兩台：比較早截圖、比較晚辨識完的，不能蓋掉新的位置", P.BOARD[1][:2] != (0.1, 0.33) and P.BOARD[1][2] == 101.0, P.BOARD[1])
check("iPad、主手機畫面比例不同：不共用", P.board_balls("ipad", P.V.balls([]), 102.0, 0.0) == {} and P.board_balls("ipad", P.V.balls(o7), 102.0, 0.0).keys() == {1, 2, 3} and P.BOARD[1][2] == 101.0)
P.SMALLS = _smalls_keep
P.PARTY[:] = list(TWO)                          # 現役的兩台（iphone8＋iphonexs）：畫面比例不同 → 不共用，A01 的 1P／2P 補不到球號
P.new_room()
P.board_balls("iphonexs", P.V.balls(o7), 101.0, 95.0)
_b8 = P.board_balls("iphone8", P.V.balls(P.drop_shared_labels(o8)), 102.0, 100.0)
check("兩台（iPhone 8＋iPhone XS，畫面比例不同）：不共用球位置，XS 看到的不會補進 iPhone 8；BOARD 是空的", _b8 == {} and P.BOARD == {}, (_b8, P.BOARD))
P.new_room()
P.PARTY[:] = list(THREE)
check("三台：不共用，只用自己這張讀到的", P.board_balls("iphone8", P.V.balls([]), 102.0, 0.0) == {} and set(P.board_balls("iphone8", P.V.balls(o7), 102.0, 0.0)) == {1, 2, 3})
P.PARTY[:] = list(TWO)
P.new_room()
check("開新的一場：清掉共用的球位置", P.BOARD == {})
for txt, want in (("2", 2), ("12", 12), ("X", None), ("①", None), ("²", None), ("1①", None)):
    got = P.battle_no([{"text": "BATTLE", "x": 0.05, "y": 0.905}, {"text": txt, "x": 0.06, "y": 0.925}, {"text": "9", "x": 0.4, "y": 0.925}])
    check(f"BATTLE 數字「{txt}」→ {want}", got == want, got)
lab = [{"text": t, "x": 0.5, "y": 0.4} for t in ("1P", "2P", "3P", "1st", "2nd", "6Hits")]
for devs, want in ((TWO, ["1st", "2nd", "6Hits"]), (THREE, ["2P", "3P", "1st", "2nd", "6Hits"]), (P.DEVS, ["1P", "2P", "3P", "1st", "2nd", "6Hits"])):
    P.PARTY[:] = list(devs)
    got = [i["text"] for i in P.drop_shared_labels(lab)]
    check(f"{len(devs)} 台：只拿掉會重複的玩家編號", got == want, got)
P.PARTY[:] = list(P.DEVS)
P.CFG["host"] = "ipad"
P.new_room()
sys.argv = ["x", "--plan", "roa:1", "--host", "iphonexs", "--nomain", "--accounts", "iphone8=a,iphonexs=b"]
_open, P.R.open_devices = P.R.open_devices, lambda *x, **k: (_ for _ in ()).throw(AssertionError("不該連裝置"))
try:
    P.main()
    ok = False
except SystemExit as e:
    ok = "--nomain" in str(e)
check("參數打錯（--nomain）：拒絕，不會變成四台", ok)
P.R.open_devices = _open
sys.argv = _argv
for bad_arg in ("iphone8=a", "iphone8=a,iphonexs=a", "iphone8=a,iphonexs=zzz", "iphone8=a,iphonexs=c", ""):
    try:
        P.parse_accounts(bad_arg)
        ok = False
    except SystemExit:
        ok = True
    check(f"--accounts「{bad_arg}」要擋下來", ok)

# ---------- 徽章滿了的提醒（真實：2026-11-30 13:13 A01 卡在募集名單 3 分鐘，房主取消房間） ----------
import training_screens as T  # noqa: E402
for f in ("iphone8_badge_full", "iphone8_badge_full_opening", "iphone7_badge_full_host"):
    it = load(f"coop/{f}.vision.json")
    swap, close = S.find(it, "交換"), S.find(it, "關閉")
    check(f"{f}：四種分類都認得", [X.classify(it) for X in (S, T, E, C)] == ["badge_full"] * 4, [X.classify(it) for X in (S, T, E, C)])
    for role in ("join", "host"):
        for extra in ({}, {"cleared": True, "battled": True}, {"room_tapped": True}):
            a = go(it, dict(mem(role), **extra))
            check(f"{f}：{role} {extra}：只點「關閉」", a["kind"] == "tap" and "關閉" in a["why"]
                  and abs(a["x"] - close["x"]) < 0.01 and abs(a["y"] - close["y"]) < 0.01, a)
    a = S.joiner_step(S.classify(it), it, {"acc": {}})
    check(f"{f}：刷羈絆加入者也點「關閉」", a["kind"] == "tap" and abs(a["x"] - close["x"]) < 0.01, a)
    nc = [i for i in it if i is not close]
    m = mem("join")
    acts = [go(nc, m) for _ in range(20)]
    check(f"{f}：讀不到「關閉」就等、最後停，都不點", all(x["kind"] != "tap" for x in acts) and acts[0]["kind"] == "wait" and acts[-1]["kind"] == "stop", acts[-1])
    m = mem("join")
    acts = [go(it, m) for _ in range(20)]
    check(f"{f}：一直關不掉就停，從頭到尾不點「交換」", acts[-1]["kind"] == "stop"
          and all(abs(x["x"] - swap["x"]) > 0.15 for x in acts if x["kind"] == "tap"), acts[-1])
    tm = it + [{"text": "選擇隊伍", "x": 0.27, "y": 0.183}, {"text": "出擊", "x": 0.5, "y": 0.812}]
    lst = [i for i in it if i["text"] != "募集名單"] + [{"text": "活動冒險", "x": 0.27, "y": 0.183}]
    rm = it + [{"text": "選擇募集方法", "x": 0.27, "y": 0.183}]
    for what, x in (("隊伍頁", tm), ("活動清單", lst), ("募集方法", rm)):
        a = go(x, mem("host"))
        check(f"{f}：蓋在{what}上（重建）也只點「關閉」，不出擊", a["kind"] == "tap" and "關閉" in a["why"], a)
P.SEEN.clear()
P.note_screen("t", "room_list"); P.note_screen("t", "badge_full")
check("徽章提醒蓋在選單上：還是算在選單，可以留著遊戲", P.can_keep("t"))
P.note_screen("t", "team"); P.note_screen("t", "badge_full")
check("徽章提醒蓋在隊伍頁上：不算在選單", not P.can_keep("t"))
P.SEEN.clear()
for f in ("ipad_result_items", "ipad_result_roa", "iphone8_result_roa", "main16pm_result_roa"):
    check(f"{f}：結算有「獲得徽章」不會被當成徽章提醒", C.classify(load(f"coop/{f}.vision.json", "ipad" if f.startswith("ipad") else "")) == "result")

# ---------- 兩個「極」關卡：父子吵架、獸族大小姐（2026-11-30 iPhone 7 A28 真實畫面，走到隊伍頁沒有出擊） ----------
FUSHI, KEMONO = E.STAGES["fushi"], E.STAGES["kemono"]
KY = {n: load(f"coop_kyoku/{n}.json") for n in ("02_list", "03_list", "04_list", "05_fushi_open", "11_list", "12_kemono_open",
                                                "17_kemono_playtype", "18_kemono_method", "19_kemono_team",
                                                "24_fushi_playtype", "25_fushi_method", "26_fushi_team")}


def kgo(n, tgt, m=None, looks=2):
    m = m or mem("host")
    m["acc"]["target"] = tgt
    for _ in range(looks):
        a = C.step(C.classify(KY[n]), KY[n], m)
    return a


check("極：兩關都是難度「極」", (FUSHI["difficulty"], KEMONO["difficulty"]) == ("極", "極"))
for n in ("04_list", "11_list"):
    for tgt, y in ((FUSHI, 0.572), (KEMONO, 0.735)):
        a = kgo(n, tgt)
        check(f"{n}：展開「{tgt['name']}」的橫幅，不是旁邊的關卡", a["kind"] == "tap" and "展開" in a["why"] and abs(a["y"] - y) < 0.005, a)
for n, tgt in (("05_fushi_open", FUSHI), ("12_kemono_open", KEMONO)):
    a = kgo(n, tgt)
    check(f"{n}：點「極」那一列（不點詳情）", a["kind"] == "tap" and "（極）" in a["why"] and abs(a["y"] - 0.491) < 0.005 and a["x"] < 0.6, a)
    other = KEMONO if tgt is FUSHI else FUSHI
    a = kgo(n, other, looks=4)
    check(f"{n}：目標是另一關時返回，不點「極」", "返回" in a["why"], a)
for tgt in (E.STAGES["roa"], E.STAGES["maou"]):
    for n in ("05_fushi_open", "12_kemono_open"):
        check(f"{n}：{tgt['name']} 不會把「極」當「究極」", not E.difficulty_rows(KY[n], tgt))
for n in ("02_list", "03_list"):
    check(f"{n}：畫面上點不到獸族大小姐就往下捲", kgo(n, KEMONO)["kind"] == "swipe")
for tgt, pt, md, tm in ((FUSHI, "24_fushi_playtype", "25_fushi_method", "26_fushi_team"),
                        (KEMONO, "17_kemono_playtype", "18_kemono_method", "19_kemono_team")):
    check(f"{pt}：多人（募集）", "多人" in kgo(pt, tgt, looks=1)["why"])
    check(f"{md}：和大家一起", "和大家一起" in kgo(md, tgt, looks=1)["why"])
    a = kgo(tm, tgt, looks=1)
    check(f"{tm}：標題＋極＋暗語都對才出擊", a["kind"] == "tap" and "出擊" in a["why"], a)
a = kgo("26_fushi_team", KEMONO, looks=6)
check("極：父子吵架的隊伍頁，目標是獸族大小姐就不出擊", a["kind"] == "stop", a)
for tgt in (FUSHI, E.STAGES["roa"], dict(KEMONO, difficulty="究極")):
    a = kgo("19_kemono_team", tgt, dict(mem("host"), from_list=True), 6)
    check(f"極：獸族大小姐的隊伍頁，目標是 {tgt['name']}／{tgt['difficulty']} 就不出擊", a["kind"] == "stop", a)
for d in ("究極", "超究極", "激究極", "然極"):
    t2 = [dict(i, text=d) if S.norm(i["text"]) == "極" else i for i in KY["19_kemono_team"]]
    check(f"重建：隊伍頁寫「{d}」不算「極」", not E.is_target_page(t2, KEMONO))
for f in ("05_fushi_open", "12_kemono_open"):       # 重建：展開時怪物名、標題都讀壞一個字
    t2 = rename(KY[f], 父子吵架="父子吵加", 獸族大小姐="獣族大小姐綁架監禁事件", 莉妮亞="利妮亞＆普露塞娜", 保羅="保維")
    check(f"重建 {f}：標題錯一個字還認得", bool(E.open_row(t2, {}, FUSHI if "fushi" in f else KEMONO)))
for nm, tgt, other in (("fushi", FUSHI, KEMONO), ("kemono", KEMONO, FUSHI)):     # 2026-11-30 兩關實測：加入者的隊伍頁（真實）
    it = load(f"coop/ipad_team_{nm}_join.vision.json", "ipad")
    a = go(it, dict(mem("join", tgt), room_tapped=True))
    check(f"iPad 加入者隊伍頁 {nm}：關卡和「極」都對才出擊", a["kind"] == "tap" and "出擊" in a["why"], a)
    check(f"iPad 加入者隊伍頁 {nm}：不會當成另一關", not E.is_target_page(it, other))
    a = go(load(f"coop/iphone8_team_{nm}_opening.vision.json"), dict(mem("join", tgt), room_tapped=True))
    check(f"iPhone 8 隊伍頁 {nm} 過場（標題還沒出現、已有「出擊」）：先等，不出擊", a["kind"] == "wait", a)

# ---------- 前景 App 檢查（2026-11-30 審查：主手機在別的 App 時，「OK」「確定」會被點、有 BATTLE 的影片頁會被拉） ----------
class AppDev(Fake):
    """apps＝每次查前景的答案（用完就一直是最後一個）；不在遊戲裡還截圖就記下來。"""
    def __init__(self, frames, apps):
        super().__init__("main16pm", frames)
        self.guard_app, self.apps, self.looks, self.bad, self.now_in, self.used = True, list(apps), 0, 0, True, []

    def in_game(self):
        self.now_in = self.apps.pop(0) if len(self.apps) > 1 else self.apps[0]
        return self.now_in

    def look(self):
        self.looks += 1
        self.bad += not self.now_in
        return super().look()


_classify = C.classify
used = []                                        # 實際拿去判斷的畫面（第一個字）
C.classify = lambda it: used.append(it[0]["text"] if it else "") or _classify(it)
other = {
    "刪除訊息": [{"text": t, "x": x, "y": y} for t, x, y in (("確定要刪除這則訊息嗎？", 0.5, 0.45), ("取消", 0.35, 0.55), ("確定", 0.65, 0.55))],
    "影片頁": [{"text": t, "x": x, "y": y} for t, x, y in (("BATTLE OF HEROES", 0.5, 0.3), ("訂閱", 0.8, 0.6), ("留言", 0.2, 0.7))],
    "一般提示": [{"text": t, "x": x, "y": y} for t, x, y in (("更新完成", 0.5, 0.4), ("請重新登入", 0.5, 0.5), ("OK", 0.5, 0.6))],
}
_sleep, _away, _time, clock = time.sleep, P.AWAY_S, time.time, [time.time()]
time.sleep = lambda s: clock.__setitem__(0, clock[0] + max(s, 0.05))
time.time = lambda: clock.__setitem__(0, clock[0] + 0.01) or clock[0]
party(P.DEVS, "iphonexs", {1: "A28", 2: "K2", 3: "K.L", 4: "A01"})
P.HALT.clear()
mk = lambda **kw: dict(target=ROA, role="join", host_name="A28", joiners=3, no_open_tap=True, **kw)
try:
    for what, scr in other.items():
        for seen_ in (False, True):              # 上一場看過遊戲（seen_home）也一樣要擋
            d, why = AppDev([scr], [False]), ""
            try:
                P.play_round(d, mk(seen_home=seen_), "device:x")
            except P.F.RoundFailed as e:
                why = str(e)
            check(f"別的 App（{what}，{'看過' if seen_ else '沒看過'}遊戲）：不截圖、不點、不拉，太久就停",
                  not d.looks and not d.taps and not d.drags and "前景" in why, (d.looks, d.taps, d.drags, why))
        # 截圖前還在遊戲、截圖時切走：這張不能拿來判斷
        d, why = AppDev([scr], [True, False, False]), ""
        try:
            P.play_round(d, mk(), "device:x")
        except P.F.RoundFailed as e:
            why = str(e)
        check(f"截圖當下切到別的 App（{what}）：那張不採用", d.looks == 1 and not d.taps and not d.drags and "前景" in why, (d.looks, d.taps, d.drags, why))
    used.clear()
    d = AppDev([other["影片頁"], battle, battle, clear, home], [True, False, False, False, True])
    r = P.play_round(d, mk(), "device:x")
    check("戰鬥前切走又回來：切走那張沒有拿去判斷，離開時不截圖，回來後照常打完",
          r == "done" and d.bad == 0 and "BATTLE OF HEROES" not in used and not d.taps, (r, d.bad, d.taps, used[:3]))

    def run(d, acc):
        try:
            return P.play_round(d, acc, "device:x")
        except P.F.RoundFailed as e:
            return str(e)

    t_ = clock[0]
    d = AppDev([battle], [True, True, True, True, False])
    why = run(d, mk())
    check("戰鬥中切走一直不回來：離開後不拉，約 2 分鐘後停止", d.looks == 2 and "前景" in why and 115 < clock[0] - t_ < 180, (d.looks, why, clock[0] - t_))
    d = AppDev([battle, battle, clear, home], [True] * 4 + [False] * 10 + [True])
    P.HALT.set()
    check("戰鬥中切走時別台出問題（HALT）：30 秒內回來照樣打完", run(d, mk()) == "done" and d.bad == 0)
    P.HALT.clear()
    d, t_ = AppDev([battle], [False]), clock[0]
    P.HALT.set()
    check("還沒開打就切走時別台出問題（HALT）：約 25 秒後停止", run(d, mk()) == "已停止" and clock[0] - t_ < 40 and not d.looks, clock[0] - t_)
    P.HALT.clear()

    # 加入者在房間切走：到齊回報每次都要清掉，房主不會按開始；回來再看到房間才算
    room = load("coop/iphone7_host_lobby.vision.json")
    for when, apps in (("截圖前", [True, True, False]), ("截圖後", [True, True, True, False, False])):
        P.new_room()

        class RoomDev(AppDev):
            def in_game(self):
                ok = super().in_game()
                if not ok:
                    P.IN_LOBBY["main16pm"] = clock[0]        # 就算又被寫回去，下一次檢查沒過也要清掉
                return ok
        d = RoomDev([room], apps)
        why = run(d, mk(room_tapped=True))
        P.IN_LOBBY.update({"ipad": clock[0], "iphone8": clock[0]})
        check(f"加入者在房間切走（{when}發現）：回報清掉，不算到齊", "前景" in why and "main16pm" not in P.IN_LOBBY and not P.all_in_lobby("iphonexs", clock[0]), (why, dict(P.IN_LOBBY)))
    P.new_room()
    P.IN_LOBBY.update({d_: clock[0] for d_ in ("ipad", "iphone8", "main16pm")})
    check("三台都在房間：到齊", P.all_in_lobby("iphonexs", clock[0]))

    # 截圖當下切走：那張檔案要刪掉，last_png 也不能再指著它
    import tempfile
    png = os.path.join(tempfile.mkdtemp(), "now.png")

    class PngDev(AppDev):
        def look(self):
            open(png, "w").write("別的 App 的畫面")
            self.last_png = png
            return super().look()
    d = PngDev([other["刪除訊息"]], [True, False])
    run(d, mk())
    check("截圖當下切走：檔案刪掉、last_png 清空", d.looks == 1 and not os.path.exists(png) and d.last_png == "", (d.looks, d.last_png))
finally:
    time.sleep, time.time, C.classify = _sleep, _time, _classify

# 真的裝置類別：送出前再查一次；讀不到、別的 App、格式不對都不送；被釋放就重連
class FakeClient:
    def __init__(self, reads, drivable=True): self.reads, self.drv, self.sent, self.rec = list(reads), drivable, [], 0
    def call_tool(self, name, args=None):
        assert name == "phone_elements" and args == {"limit": 1}, (name, args)
        r = self.reads.pop(0) if len(self.reads) > 1 else self.reads[0]
        if isinstance(r, Exception): raise r
        return r
    def status(self): return {"drivable": self.drv, "released": not self.drv}
    def ensure_drivable(self): self.rec += 1; self.drv = True; return {"drivable": True}
    def tap(self, x, y): self.sent.append("tap"); return "ok"
    def drag(self, *a, **k): self.sent.append("drag"); return "ok"


def iu(reads, drivable=True, guard=True):
    import threading
    d = object.__new__(D.IphoneUseDevice)
    D.Device.__init__(d, "main16pm", lambda *_: None)
    d.c, d.lock, d.guard_app = FakeClient(reads, drivable), threading.Lock(), guard
    d.tap(0.5, 0.5, "測試")
    d.drag((0.5, 0.5), (0.5, 0.6), 100, "測試")
    return d.c


APP = lambda n: f'snapshot abc · 1 rows (tap: element=#N + snapshot)\n#0 [Application] "{n}"\nfilter: {{}}'      # 真實格式（2026-11-30）
check("前景是怪物彈珠：照常送出", iu([APP("怪物彈珠")]).sent == ["tap", "drag"])
for what, r in (("LINE", APP("LINE")), ("名稱只有部分相同", APP("怪物彈珠攻略")), ("主畫面", APP(" ")), ("空白", ""), ("回傳不是文字", {"ok": False}),
                ("讀取失敗", RuntimeError("x")), ("第 1 行不是 App", 'snapshot\n#0 [Other] "怪物彈珠"'), ("內文提到怪物彈珠", APP("Safari") + '\n#1 [StaticText] "怪物彈珠"')):
    check(f"前景檢查（{what}）：點擊和拉弓都不送", iu([r]).sent == [], r)
c = iu(["phone_released", APP("怪物彈珠")], drivable=False)
check("讀不到而且被釋放：只重連一次；還沒重新截圖，這時的點擊和拉弓都不送（2026-12-22；重新截圖後照常見 test_ipad_portrait）",
      c.rec == 1 and c.sent == [], (c.rec, c.sent))
check("沒開檢查的腳本（刷羈絆等）：行為不變", iu([APP("LINE")], guard=False).sent == ["tap", "drag"])

# ---------- TapGuard 沒有誤殺：上面所有整場重播（加入者、房主、smart、演練、暫停、HALT、兩台、三台、前景檢查…）都經過 guard ----------
check("TapGuard：上面所有整場重播都有經過 guard，而且沒有任何一場因 guard 停下",
      GUARD["calls"] > 0 and GUARD["hits"] == [], (GUARD["calls"], GUARD["hits"]))

# ---------- 聖誕活動三關（2026-12-09 iPhone 8 實機盤點，tools/fixtures/event_xmas_1209；只錄到單人的隊伍頁，沒有出擊） ----------
XM = {n: load(f"event_xmas_1209/{n}.vision.json") for n in (
    "10_list_xmas", "11_queen_open", "16_list_king", "17_king_open", "21_list_beast", "22_beast_open", "23_beast_cancel",
    "30_king_playtype", "32_king_team", "33_queen_playtype", "35_queen_team", "nav_9")}
KING, QUEEN, BEAST = E.STAGES["xmas_king"], E.STAGES["xmas_queen"], E.STAGES["xmas_beast"]


def xgo(n, tgt, role="host", m=None, looks=2):
    m = m or mem(role, tgt)
    for _ in range(looks):
        a = C.step(C.classify(XM[n]), XM[n], m)
    return a


for n, tgt, y in (("16_list_king", KING, 0.424), ("10_list_xmas", QUEEN, 0.665), ("21_list_beast", BEAST, 0.660)):
    a = xgo(n, tgt)
    check(f"聖誕 {n}（真實）房主：展開「{tgt['name']}」的橫幅", a["kind"] == "tap" and "展開" in a["why"] and abs(a["y"] - y) < 0.005, a)
for tgt in (KING, QUEEN, BEAST):
    check(f"聖誕 nav_9（真實，清單頂端看不到）房主找 {tgt['id']}：往下捲", xgo("nav_9", tgt)["kind"] == "swipe")
for n, tgt, d in (("17_king_open", KING, "究極"), ("11_queen_open", QUEEN, "激究極")):
    a = xgo(n, tgt)
    check(f"聖誕 {n}（真實）房主：點「{d}」那一列（不點詳情）", a["kind"] == "tap" and f"（{d}）" in a["why"] and abs(a["y"] - 0.491) < 0.005 and a["x"] < 0.6, a)
    other = QUEEN if tgt is KING else KING
    m = mem("host", other)
    acts = [xgo(n, other, m=m, looks=1) for _ in range(4)]
    # 另一關的難度列（究極／激究極）對目標不算難度列，所以不是「展開錯關卡→返回」，而是當成畫面上沒有目標、往下捲找
    check(f"聖誕 {n}（真實）目標是另一關：不點任何列（只等、捲動或返回）",
          all(x["kind"] in ("wait", "swipe") or (x["kind"] == "tap" and "返回" in x["why"]) for x in acts), acts)
for n, tgt in (("30_king_playtype", KING), ("33_queen_playtype", QUEEN)):
    a = xgo(n, tgt, looks=1)
    check(f"聖誕 {n}（真實）房主：點多人（不點單人、參加多人遊玩）", a["kind"] == "tap" and "多人" in a["why"] and a["x"] > 0.5 and a["y"] < 0.66, a)
    check(f"聖誕 {n}（真實）加入者：不點任何遊玩類型", xgo(n, tgt, "join", looks=1)["kind"] != "tap" or "主選單" in xgo(n, tgt, "join", looks=1)["why"])
for n, tgt in (("32_king_team", KING), ("35_queen_team", QUEEN)):
    a = xgo(n, tgt, looks=6)
    check(f"聖誕 {n}（真實，單人隊伍頁、沒有暗語 222）房主：不出擊、最後停", a["kind"] == "stop", a)


def xmas_multi_team(title, diff):
    """手動重建：真實的多人隊伍頁 coop_kyoku/19_kemono_team（有暗語 222）把標題、難度換成聖誕關卡（聖誕關卡的多人隊伍頁還沒錄）。"""
    out = copy.deepcopy(KY["19_kemono_team"])
    for i in out:
        if "獸族大小姐" in i["text"]:
            i["text"] = f"-{title}-"
        elif S.norm(i["text"]) == "極":
            i["text"] = diff
    return out


XT = {"king": xmas_multi_team("傳遞溫暖的聖夜之王", "究極"), "queen": xmas_multi_team("機甲的聖誕女王", "激究極")}
for k, tgt, other in (("king", KING, QUEEN), ("queen", QUEEN, KING)):
    a = go(XT[k], mem("host", tgt))
    check(f"聖誕 {k} 多人隊伍頁（手動重建）房主：標題＋難度＋暗語都對才出擊開房", a["kind"] == "tap" and "出擊開房" in a["why"], a)
    m = mem("host", other)
    acts = [go(XT[k], m) for _ in range(6)]
    check(f"聖誕 {k} 多人隊伍頁（手動重建）目標是另一關：不出擊、停", all(x["kind"] != "tap" for x in acts) and acts[-1]["kind"] == "stop", acts[-1])
check("聖誕：激究極不當究極、究極不當激究極（隊伍頁）", not E.is_target_page(XT["queen"], dict(QUEEN, difficulty="究極"))
      and not E.is_target_page(XT["king"], dict(KING, difficulty="激究極")))

# 限制冒險彈窗（真實 22_beast_open → 23_beast_cancel）：房主、加入者都只點「取消」，下一張就停；絕不點「設定」
for role in ("host", "join"):
    m = mem(role, BEAST)
    a1 = C.step(C.classify(XM["22_beast_open"]), XM["22_beast_open"], m)
    a2 = C.step(C.classify(XM["23_beast_cancel"]), XM["23_beast_cancel"], m)
    check(f"限制冒險（真實）{role}：判成 limited_quest、只點右邊「取消」、回清單後停",
          C.classify(XM["22_beast_open"]) == "limited_quest" and a1["kind"] == "tap" and abs(a1["x"] - 0.719) < 0.01
          and abs(a1["y"] - 0.672) < 0.01 and "設定" not in a1["why"].replace("不按「設定」", "") and a2["kind"] == "stop"
          and "★5" in a2["why"], (a1, a2))
P.new_room()
d = Fake("iphone8", [XM["21_list_beast"], XM["21_list_beast"], XM["22_beast_open"], XM["23_beast_cancel"]])
try:
    P.play_round(d, dict(target=BEAST, role="host", host_name="K2", joiners=3, no_open_tap=True), "device:x")
    r = "沒有停"
except P.F.RoundFailed as e:
    r = str(e)
check("限制冒險整段重播（真實，房主）：展開橫幅 → 只按取消 → 停，沒有任何一下點到「設定」",
      "★5" in r and len(d.taps) == 2 and "展開" in d.taps[0] and "取消" in d.taps[1] and "limited_quest" in str(d.kept)
      and not any("設定" in t.replace("不按「設定」", "") for t in d.taps), (r, d.taps))

# ---------- farm_coop 的 TapGuard（2026-12-09，紅線 5）----------
# 底圖是真實畫面；點擊動作用假的 C.step 回（合成，測試 guard 本身）。每張加一個會變的字，讓原本的 same_tap（OCR 完全沒變才算）不先觸發，
# 才看得出是 guard 擋的。Fake 的畫面用完會一直重播最後一張：最後放怪物箱滿（真實）讓這一場一定會結束。
_real_step = P.C.step
H0 = home


def vary(items, k):
    return items + [{"text": f"變動{k}", "x": 0.5, "y": 0.5}]


def guard_run(frames, step_fn, role="join", host_name="K2"):
    GUARD["hits"].clear()
    P.new_room()
    P.C.step = step_fn
    d = Fake("iphone8", frames + [full_box])
    try:
        P.play_round(d, dict(target=ROA, role=role, host_name=host_name, joiners=3, no_open_tap=True), "device:x")
        r = "沒有停"
    except P.F.RoundFailed as e:
        r = str(e)
    finally:
        P.C.step = _real_step
    return r, d


def tap_on(screen_name, pts):
    """screen 是 screen_name 時依序回 pts 的點擊（循環），其他畫面照真的 step。"""
    n = {"k": 0}

    def fn(screen, items, m):
        if screen != screen_name:
            return _real_step(screen, items, m)
        x, y, why = pts[n["k"] % len(pts)]
        n["k"] += 1
        return {"kind": "tap", "x": x, "y": y, "why": why}
    return fn


r, d = guard_run([vary(H0, k) for k in range(40)], tap_on("home", [(0.5, 0.6, "測試：同一點")]))
check("coop guard：同一點第 5 次要點就停（存 tap_loop、只送出 4 下、停的原因是 guard）",
      "連點第 5 次" in r and len(d.taps) == 4 and "tap_loop" in d.kept and len(GUARD["hits"]) == 1, (r, d.taps, d.kept))
r, d = guard_run([vary(H0, k) for k in range(40)], tap_on("home", [(0.3, 0.6, "測試：A"), (0.7, 0.6, "測試：B")]))
check("coop guard：兩點交替第 5 輪（第 10 下）停、只送出 9 下", "交替點了 5 輪" in r and len(d.taps) == 9 and "tap_loop" in d.kept, (r, d.taps))
r, d = guard_run([vary(H0, k) for k in range(12)] + [load("event/04_adv_menu.json")] + [vary(H0, k) for k in range(12)],
                 tap_on("home", [(0.5, 0.6, "測試：同一點")]))
check("coop guard：screen 換過（中間夾一張冒險分類）歷史就清空，兩段各 4 下都不停",
      "怪物箱已滿" in r and d.taps.count("測試：同一點") == 8 and "tap_loop" not in d.kept, (r, d.taps))
ce = load("bond/20261104-224806/iphone8/071.vision.json")      # 真實：發生連線錯誤〔OK〕
r, d = guard_run([vary(ce, k) for k in range(40)], tap_on("conn_error", [(0.5, 0.658, "連線錯誤：OK")]))
check("coop guard：conn_error 豁免（同一點點了 12 下也不擋，交給連線錯誤自己的上限）",
      "怪物箱已滿" in r and d.taps.count("連線錯誤：OK") >= 12 and "tap_loop" not in d.kept, (r, len(d.taps)))
# 真實：iPhone 8 募集名單，底部有「重新搜尋」，名單上只有 K2 開的時之間房間。房主設成名單上沒有的「Z7」＝對這一台來說還沒有房間
# （coop/iphone8_room_list_empty 沒有讀到「重新搜尋」鈕，只會等，測不到）
empty_rl = load("bond/20261104-224806/iphone8/073.vision.json")
r, d = guard_run([vary(empty_rl, k) for k in range(36)], _real_step, host_name="Z7")
rs = [t for t in d.taps if t.startswith("募集名單：還沒有房間")]
check("coop guard：加入者在募集名單等了 36 張（真實畫面、真的 step），每 5 張按一次「重新搜尋」也不會被 guard 停",
      "怪物箱已滿" in r and len(rs) >= 6 and "tap_loop" not in d.kept and not GUARD["hits"], (r, len(rs), d.taps))
_ex, P.GUARD_EXEMPT_WHY = P.GUARD_EXEMPT_WHY, ()
r, d = guard_run([vary(empty_rl, k) for k in range(36)], _real_step, host_name="Z7")
P.GUARD_EXEMPT_WHY = _ex
check("coop guard 對照：拿掉「重新搜尋」豁免，同樣的畫面第 5 次就會被擋（證明上一個測試真的有測到豁免）",
      "連點第 5 次" in r and "tap_loop" in d.kept, (r, d.taps))
GUARD["hits"].clear()


# farm_coop.play_all：只有「房主＋主手機」放 pixel（橘框只在主手機量過）；加入者、iPad／iPhone 房主都不放 → 不動道具
_pr, SEEN_ACC = P.play_round, {}


def _cap_round(dev, acc, key):
    SEEN_ACC[(dev.name, acc["role"])] = ("pixel" in acc, acc.get("item_layout") is E.ITEM_LAYOUT.get(dev.name) if "item_layout" in acc else None)
    return "dry"


P.play_round = _cap_round


class PixFake(Fake):
    def pixel(self, gx, gy):
        return None


for nm, role in (("main16pm", "host"), ("main16pm", "join"), ("ipad", "host"), ("iphone8", "host"), ("iphonexs", "host")):
    _play(PixFake(nm, [home]), role, ["roa"], "device:items", "", {"host": nm if role == "host" else "ipad", "dry": True})   # _play＝原本的 play_all（上面的小帳測試換掉了 P.play_all）
P.play_round = _pr
check("farm_coop 道具：主手機房主放 pixel（不放版面，和單人同一套）；iPhone 7／8 房主放 pixel＋ITEM_LAYOUT；iPad 房主、加入者都不放",
      SEEN_ACC == {("main16pm", "host"): (True, None), ("main16pm", "join"): (False, None), ("ipad", "host"): (False, None),
                   ("iphone8", "host"): (True, True), ("iphonexs", "host"): (True, True)}, SEEN_ACC)

print(f"\n{'全部通過' if not FAILS else '失敗 ' + str(len(FAILS)) + ' 項：' + '、'.join(FAILS)}")
sys.exit(1 if FAILS else 0)
