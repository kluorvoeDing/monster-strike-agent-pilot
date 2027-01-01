"""
跟打（ms/screens/join.py）的離線測試：只有判斷，沒有點擊、沒有手機。

真實畫面直接讀 tools/fixtures/{temple/live0101,coop,bond,bond_slide_1210,top_ball_1210,turn}，不複製。
tools/fixtures/join/rebuilt_*.json 是「手動重建」（拿 bond/20261104-224806/iphone8/073 改字、加字），只用來確認「沒有真圖就要停」，
不能當成真的版面：兩間房以上的名單、人數已滿的視窗都還沒有真實畫面。
"""
import os
import tempfile
for _k in ("MS_LOCK_DIR", "MS_SHOTS_DIR"):       # 直接執行也不寫進正式的鎖和出手紀錄；要在 import 專案模組之前
    os.environ.setdefault(_k, tempfile.mkdtemp(prefix="ms_test_"))
import ast
import json
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
FX = os.path.join(ROOT, "tools", "fixtures")
from PIL import Image  # noqa: E402
from ms.core import devices as D  # noqa: E402
from ms.screens import common as S  # noqa: E402
from ms.screens import join as J  # noqa: E402

FAILS = []


def check(name, ok, got=""):
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"：{got}"))
    if not ok:
        FAILS.append(name)


def same(name, got, want):
    check(name, got == want, f"{got!r}，應該是 {want!r}")


def load(rel, dev=""):
    it = json.load(open(os.path.join(FX, rel), encoding="utf-8"))
    it = it if isinstance(it, list) else it["items"]
    if dev:
        x0, y0, x1, y1 = D.PROFILES[dev]["rect"]
        it = [dict(i, x=(i["x"] - x0) / (x1 - x0), y=(i["y"] - y0) / (y1 - y0), w=i["w"] / (x1 - x0)) for i in it if x0 <= i["x"] <= x1]
    return it


def txt(t, x=0.5, y=0.5, w=0.1, h=0.02):
    return {"text": t, "x": x, "y": y, "w": w, "h": h}


LIVE, B8, BM = "temple/live0101/", "bond/20261104-224806/iphone8/", "bond/20261104-224806/main16pm/"

# ---------- classify_join：真實畫面 ----------
for rel, want in (
        (LIVE + "29_home.json", "home"), (LIVE + "37.json", "home"),
        (LIVE + "30_multi.json", "room_list_searching"), (LIVE + "31_multi.json", "room_list_none"), (LIVE + "36.json", "room_list_none"),
        (LIVE + "32_filter.json", "mp_filter"), (LIVE + "35.json", "mp_filter"), ("bond/ui_1222/iphone8_mp_filter.vision.json", "mp_filter"),
        (LIVE + "33_help.json", "mp_filter_help"), (LIVE + "34_help.json", "mp_filter_help"),
        (B8 + "069.vision.json", "room_list_locating"), (B8 + "070.vision.json", "location_prompt"),
        (B8 + "073.vision.json", "room_list"), (B8 + "137.vision.json", "room_list"),
        ("coop/main16pm_room_list_roa.vision.json", "room_list"),
        ("coop/main16pm_room_list_empty.vision.json", "room_list"),          # 檔名寫 empty，裡面其實有一間時之間 壹
        (BM + "129.vision.json", "room_list_sliding"), (BM + "143.vision.json", "room_list_sliding"),      # 暗語停穩了，卡片還在滑
        ("bond_slide_1210/main16pm_slide_22.vision.json", "room_list_sliding"),
        ("bond/live1120/s04.vision.json", "room_list_none"), ("bond/live1120/s05.vision.json", "pw_dialog"),
        ("bond/live1120/s07_3.vision.json", "pw_dialog"), ("bond/live1120/s09.vision.json", "room_list_tip"),
        ("bond/live1106/main_room_connect_fail.vision.json", "join_failed"), (B8 + "071.vision.json", "conn_error"),
        ("coop/iphone8_team_roa_join.vision.json", "team"), ("coop/iphone8_lobby_roa.vision.json", "lobby"),
        ("coop/iphone8_after_cancel.vision.json", "room_closed"), ("coop/iphone7_after_cancel.vision.json", "room_closed"),
        ("coop/iphone8_battle_ss_ready.vision.json", "battle"), ("coop/iphone8_result_roa.vision.json", "result"),
        ("coop/iphone8_badge_full.vision.json", "badge_full"), ("coop/iphone7_box_full.vision.json", "box_full"),
        (B8 + "075.vision.json", "team"), ("coop/iphone7_team_roa_join.vision.json", "team"), ("coop/main16pm_team_roa_join.vision.json", "team"),
        # 房主、單人的隊伍頁（有道具列，按出擊會自己開場、扣體力）
        ("bond/host_nav/134337.vision.json", "unknown"), (LIVE + "44.json", "unknown"), ("coop/iphone7_host_team.vision.json", "unknown"),
        # 別條流程的畫面、或自己是房主：跟打一律不認
        ("coop/iphone7_host_lobby.vision.json", "unknown"), ("coop/iphone7_start_confirm.vision.json", "unknown"),
        (LIVE + "04_temple.json", "unknown"), (LIVE + "03_adv.json", "unknown"), (LIVE + "23_top.json", "unknown")):
    same(f"{rel} → {want}", J.classify_join(load(rel)), want)
same("空畫面 → blank", J.classify_join([]), "blank")

# ---------- 沒有真圖的狀況（手動重建）：一律 unknown，也讀不出房間 ----------
for n in ("rebuilt_two_rooms", "rebuilt_unseen_popup"):
    it = load(f"join/{n}.json")
    same(f"{n}（重建）→ unknown", J.classify_join(it), "unknown")
    same(f"{n}（重建）→ 不回房間", J.parse_rooms(it), None)
for base in (LIVE + "32_filter.json", LIVE + "30_multi.json", LIVE + "31_multi.json", "coop/iphone8_lobby_roa.vision.json",
             "coop/iphone8_team_roa_join.vision.json", B8 + "073.vision.json"):
    same(f"{base} 蓋上沒看過的「取消」視窗（重建）→ unknown", J.classify_join(load(base) + [txt("取消", y=0.60)]), "unknown")
same("募集名單出現解釋不了的字（重建）→ unknown", J.classify_join(load(LIVE + "30_multi.json") + [txt("快速多人 募集中", y=0.5)]), "unknown")
same("接關畫面優先（重建）→ danger", J.classify_join(load(LIVE + "30_multi.json") + [txt("要接關嗎")]), "danger")
same("一間房以外還有解釋不了的字（重建）→ unknown", J.classify_join(load(B8 + "073.vision.json") + [txt("重建的字", y=0.55)]), "unknown")

BAT = "coop/iphone8_battle_ss_ready.vision.json"
cut = load(BAT) + [txt("連線中斷了。", y=0.5)]
same("戰鬥中跳「連線中斷了」（重建）→ unknown，不是讀取中；host_lost 不知道", (J.classify_join(cut), J.host_lost(cut)), ("unknown", None))
same("房間斷線但沒讀到「重新搜尋」（真圖拿掉一行）→ unknown",
     J.classify_join([i for i in load("coop/iphone8_after_cancel.vision.json") if i["text"] != "重新搜尋"]), "unknown")
for w, y in (("是", 0.6), ("取消", 0.6), ("OK", 0.6), ("OK", 0.80)):
    same(f"戰鬥上蓋著「{w}」視窗、y {y}（重建）→ unknown", J.classify_join(load(BAT) + [txt(w, y=y)]), "unknown")
same("主選單上蓋著「否」視窗（重建）→ unknown", J.classify_join(load(LIVE + "29_home.json") + [txt("否", y=0.6)]), "unknown")
same("戰鬥的 SS OK 燈（真圖，y 0.828）不算視窗", J.classify_join(load("reizetsu/b3_labeled.vision.json")), "battle")

# 蓋著視窗（重建：真圖加字，字與位置是假設的）。上下掃過整個中間區，不是只試一個剛好會過的高度；寬 0.30、0.43 時左緣剛好落在房間頁的名字、稱號欄
BTN = lambda y, *w: [txt(t, x, y + 0.08) for t, x in zip(w, (0.35, 0.65))]
POPUPS = {"房主已離開房間。": lambda y, w: [txt("房主已離開房間。", y=y, w=w)],
          "要放棄嗎？〔放棄〕〔繼續〕": lambda y, w: [txt("要放棄嗎？", y=y, w=w)] + BTN(y, "放棄", "繼續"),
          "募集已結束〔離開〕": lambda y, w: [txt("募集已結束", y=y, w=w)] + BTN(y, "離開")}
PLAIN = {"等待其他玩家回應": lambda y, w: [txt("等待其他玩家回應", y=y, w=w)]}      # 沒有任何關鍵字：靠「每個字都要認得」擋
YS = [0.28 + 0.01 * k for k in range(35)]
LOB, TEAM8, FIL = "coop/iphone8_lobby_roa.vision.json", B8 + "075.vision.json", LIVE + "32_filter.json"
for rel, kinds in ((LOB, {**POPUPS, **PLAIN}), (BM + "087.vision.json", {**POPUPS, **PLAIN}), (B8 + "141.vision.json", {**POPUPS, **PLAIN}),
                   (TEAM8, {**POPUPS, **PLAIN}), (FIL, {**POPUPS, **PLAIN}), (BAT, POPUPS), (LIVE + "29_home.json", POPUPS)):
    base = load(rel)
    for n, f in kinds.items():
        miss = [(round(y, 2), w) for y in YS for w in (0.1, 0.30, 0.35, 0.43) if J.classify_join(base + f(y, w)) != "unknown"]
        check(f"{rel} 蓋上「{n}」，y 0.28～0.62（重建）→ 都是 unknown", not miss, miss)
over = [txt("要放棄嗎？", y=0.45), txt("放棄", 0.35, 0.55), txt("繼續", 0.65, 0.55)]
same("隊伍頁蓋著視窗（重建）→ 讀不出關卡，不能出擊", J.team_page_room(load(TEAM8) + over), None)
same("主選單、戰鬥蓋著「設定」鈕（重建）→ unknown", [J.classify_join(load(r) + [txt("設定", y=0.6)]) for r in (BAT, LIVE + "29_home.json")], ["unknown"] * 2)
same("篩選面板多一個不在暗語那列的「設定」（重建）→ unknown", J.classify_join(load("bond/ui_1222/iphone8_mp_filter.vision.json") + [txt("設定", y=0.6)]), "unknown")
same("房主變更順序中（真圖）仍是房間頁", [J.classify_join(load(f)) for f in (B8 + "084.vision.json", BM + "086.vision.json")], ["lobby"] * 2)

# ---------- parse_rooms ----------
r = J.parse_rooms(load(B8 + "073.vision.json"))
check("iPhone 8 073：一間，光明神殿／時之間 壹", r and len(r) == 1 and r[0]["quest"] == "光明神殿" and r[0]["difficulty"] == "時之間壹"
      and r[0]["host"].startswith("K2") and (round(r[0]["x"], 2), round(r[0]["y"], 2)) == (0.30, 0.29), r)
roa = J.parse_rooms(load("coop/main16pm_room_list_roa.vision.json"))
check("主手機 羅亞：關卡、難度、最高運氣", roa and [(x["quest"], x["difficulty"], x["luck"]) for x in roa] == [("羅亞的劍術訓練", "究極", 51)], roa)
r2 = J.parse_rooms(load(BM + "130.vision.json"))
check("主手機 130：頭像讀成的「極」不是難度", r2 and r2[0]["difficulty"] == "時之間•壹", r2)
same("找不到募集 → 確定沒有房間 []", J.parse_rooms(load(LIVE + "31_multi.json")), [])
for rel in (LIVE + "30_multi.json", LIVE + "32_filter.json", LIVE + "37.json", "bond/live1120/s09.vision.json", BM + "129.vision.json",
            "bond_slide_1210/main16pm_slide_22.vision.json", "coop/iphone8_lobby_roa.vision.json"):
    same(f"{rel} → None（不是「沒有房間」）", J.parse_rooms(load(rel)), None)
check("停著不動的兩張 → 停穩", J.rooms_settled(J.parse_rooms(load(BM + "130.vision.json")), J.parse_rooms(load(BM + "131.vision.json"))))
check("073 與 137 位置差 0.007 → 還在動", not J.rooms_settled(r, J.parse_rooms(load(B8 + "137.vision.json"))))
check("前一張看不懂 → 不算停穩", not J.rooms_settled(None, r) and not J.rooms_settled([], []))
# 兩間房的配對邏輯（重建，只證明不會把兩間混在一起；間距是假設的，所以 MULTI_ROOM_VERIFIED 預設關著）
check("多房開關預設關", J.MULTI_ROOM_VERIFIED is False)
J.MULTI_ROOM_VERIFIED = True
two = J.parse_rooms(load("join/rebuilt_two_rooms.json"))
J.MULTI_ROOM_VERIFIED = False
same("兩間房（重建、開關打開時）各配各的難度", two and [(x["host"], x["difficulty"]) for x in two], [("重建甲", "時之間壹"), ("重建乙", "時之間貳")])

# ---------- allow_room ----------
OKS = [{"quest": "光明神殿", "difficulty": "時之間 壹"}, {"quest": "羅亞的劍術訓練", "difficulty": "究極"}]
ok = lambda q, d, allow=OKS: J.allow_room({"quest": q, "difficulty": d}, allow)[0]
check("真圖的時之間 壹（三種標點寫法）可以進", all(J.allow_room(J.parse_rooms(load(f))[0], OKS)[0] for f in
                                   (B8 + "073.vision.json", B8 + "137.vision.json", BM + "130.vision.json")))
check("真圖的羅亞 究極：寫在名單上也不進（不是簡單難度）", not J.allow_room(roa[0], OKS)[0], J.allow_room(roa[0], OKS))
check("沒有名單 → 全部不進", not ok("光明神殿", "時之間 壹", []))
check("關卡對、難度也簡單，但不是名單上那個難度 → 不進", not ok("光明神殿", "極"))
check("壹／貳只差一個字 → 不進", not ok("光明神殿", "時之間 貳") and not ok("光明神殿", "錢之間•壹") and not ok("黑暗神殿", "時之間 壹"))
check("超究極、爆絕、轟絕、修羅場 → 不進", not any(ok("光明神殿", d, [{"quest": "光明神殿", "difficulty": d}]) for d in ("超究極", "爆絕", "轟絕", "修羅場•貳", "絕級")))
check("獎勵關 → 就算在名單上也不進", not ok("獎勵關卡", "極", [{"quest": "獎勵關卡", "difficulty": "極"}]))
check("讀不到關卡或難度 → 不進", not ok("", "時之間 壹") and not ok("光明神殿", "") and not J.allow_room(None, OKS)[0])
trap = J.parse_rooms(load("join/rebuilt_host_named_like_stage.json"))
check("房主把名字取成關卡名（重建）→ 看關卡欄，不進", trap and trap[0]["difficulty"] == "超究極" and not J.allow_room(trap[0], OKS)[0], trap)

# ---------- 隊伍頁再核對一次 ----------
t = J.team_page_room(load(B8 + "075.vision.json"))
check("iPhone 8 隊伍頁讀得到關卡 → 可以再核對", t and J.allow_room(t, OKS)[0], t)
same("iPhone 8 隊伍頁標題沒讀到（真圖）→ None，不能出擊", J.team_page_room(load("coop/iphone8_team_roa_join.vision.json")), None)
check("隊伍頁其實是別關（羅亞真圖）→ 不進", not J.allow_room(J.team_page_room(load("coop/iphone7_team_roa_join.vision.json")), OKS[:1])[0])

# ---------- party_size ----------
for rel, dev, want in ((B8 + "079.vision.json", "iphone8", 2), (B8 + "083.vision.json", "iphone8", 3), (B8 + "085.vision.json", "iphone8", 3),
                       ("bond/live1120/iphone8_lobby_4p.vision.json", "iphone8", 4), ("coop/iphone8_lobby_a28host.vision.json", "iphone8", 2),
                       ("bond/live1120/main_lobby_2p.vision.json", "main16pm", 2), ("coop/main16pm_lobby_4p.vision.json", "main16pm", 4),
                       ("bond/live1222/iphonexs_lobby4p.vision.json", "iphonexs", 3),
                       ("bond/live1222/iphone8_lobby4p.vision.json", "iphone8", None),       # 名字都還沒畫出來
                       ("coop/iphone8_after_cancel.vision.json", "iphone8", None), (LIVE + "30_multi.json", "iphone8", None)):
    same(f"人數 {rel} → {want}", J.party_size(load(rel), dev), want)
same("沒量過列位置的裝置 → None", J.party_size(load(B8 + "079.vision.json"), "iphone99"), None)
same("有一列什麼都沒讀到（重建：拿掉一列「受理中」）→ None", J.party_size([i for i in load(B8 + "079.vision.json") if abs(i["y"] - 0.595) > 0.01]), None)

# ---------- room_names ----------
K2 = "K2（道具全開好嗎）"
for rel, dev, want in ((B8 + "141.vision.json", "iphone8", [K2, "6-1"]), (B8 + "143.vision.json", "iphone8", [K2, "6-1", "K.L"]),
                       (LOB, "iphone8", [K2, "A01", "A28"]), ("bond/live1120/iphone8_lobby_4p.vision.json", "iphone8", [K2, "B37", "K.L", "A01"]),
                       ("coop/main16pm_lobby_4p.vision.json", "main16pm", [K2, "A28", "A01", "K.L"]),
                       ("coop/iphone8_lobby_a28host.vision.json", "iphone8", None),         # 房主那列的標籤只讀到「P」
                       ("bond/live1222/iphone8_lobby4p.vision.json", "iphone8", None), (TEAM8, "iphone8", None)):
    same(f"名單 {rel} → {want}", J.room_names(load(rel), dev), want)
same("房間頁蓋著視窗（重建）→ 人數、名單都不知道", (J.party_size(load(LOB) + over), J.room_names(load(LOB) + over)), (None, None))

# ---------- own_slots_exact ----------
bar = lambda rel: S.team_bar(load(rel), D.TEAM_NAME_Y["iphone8"])["names"]
duo, trio = bar("top_ball_1210/015709_iphone8_k1.vision.json"), bar("coop/iphone8_battle_ss_ready.vision.json")
same("真實讀到的名字（以兩人房為測試假設）：只讀到自己一格 → 不算", (duo, J.own_slots_exact(duo, "A01", 2, ["A28", "A01"])), ({1: "A28", 2: "A01"}, []))
R4 = J.room_names(load("coop/main16pm_lobby_4p.vision.json"), "main16pm")
same("真實隊伍列＋同一組人的真實四人名單：自己在 4", (trio, J.own_slots_exact(trio, "A01", 4, R4)), ({4: "A01", 1: "K2", 3: "A28"}, [4]))
same("同一張誤當兩人 → 不算", J.own_slots_exact(trio, "A01", 2, ["K2", "A01"]), [])
q3 = bar("heart_panel_1210/n_iphone8_bond_float_heart.vision.json")
same("真實隊伍列：長名字被截短（4-3 嘉蘭 → 4-3）→ 不猜", (q3, J.own_slots_exact(q3, "4-3 嘉蘭", 3, ["K2", "4-3 嘉蘭", "K.L"])), ({1: "K2", 2: "4-3", 3: "K2"}, []))
same("真實隊伍列：AO3 不是 A03 的完整同名 → 不算", J.own_slots_exact(bar("coop/iphone8_battle_ss_badge.vision.json"), "A03", 4, ["K2", "A03", "A28", "K.L"]), [])
# 真圖同一場：房間 141 是兩個人，143 有第三個人（K.L）進來。拿到的人數、名單是 141 的舊資料時，不能把 K.L 的第 4 格當成自己的
R141, R143 = (J.room_names(load(B8 + f"{n}.vision.json")) for n in (141, 143))
fr = {n: bar(B8 + f"{n}.vision.json") for n in (149, 152, 155)}
same("真圖 149、152、155 讀到的名字", fr, {149: {2: "6-1", 3: "K2"}, 152: {1: "K2", 3: "K2"}, 155: {1: "K2", 3: "K2"}})
for n, f in fr.items():
    same(f"真圖 {n}＋過期的兩人名單（141）→ 不算", J.own_slots_exact(f, "6-1", 2, R141), [])
    same(f"真圖 {n}＋正確的三人名單（143）", J.own_slots_exact(f, "6-1", 3, R143), [2] if n == 149 else [])
BATTLE2 = [bar(B8 + f"{n}.vision.json") for n in list(range(149, 165)) + [166]]
same("真圖 149～166 全部累積：過期的兩人名單還是不算；正確的名單是 2（「6-」不算反證）",
     (J.own_slots_exact(BATTLE2, "6-1", 2, R141), J.own_slots_exact(BATTLE2, "6-1", 3, R143)), ([], [2]))
DUO, QUAD = ["K2", "A11"], ["K2", "A11", "B1", "C3"]
for n, args, want in (
        ("兩人：2、4 都讀到自己 → 兩格", ({1: "K2", 2: "A11", 3: "K2", 4: "A11"}, "A11", 2, DUO), [2, 4]),
        ("兩人：2、4 分別在兩張讀到 → 兩格", ([{2: "A11", 3: "K2"}, {4: "A11"}], "A11", 2, DUO), [2, 4]),
        ("兩人：只讀到 4 → 不算", ({4: "A11"}, "A11", 2, DUO), []),
        ("兩人：自己沒讀到，對方 1、3 同名 → 不算", ({1: "K2", 3: "K2"}, "A11", 2, DUO), []),
        ("兩人：只讀到對方一格 → 不算", ({1: "K2"}, "A11", 2, DUO), []),
        ("兩人：自己在 1（和規則不合）→ 不算", ({1: "A11"}, "A11", 2, DUO), []),
        ("兩人：另一格是別人（其實三個人）→ 不算", ({1: "K2", 2: "A11", 3: "K2", 4: "K.L"}, "A11", 2, DUO), []),
        ("兩人：第 4 格一張是自己、一張是別人 → 不算", ([{2: "A11", 4: "A11"}, {4: "K.L"}], "A11", 2, DUO), []),
        ("兩人：1、3 不同人 → 不算", ({1: "K2", 2: "A11", 3: "B1", 4: "A11"}, "A11", 2, DUO), []),
        ("兩人：對方也叫同名 → 不算", ({1: "A11", 2: "A11", 3: "A11", 4: "A11"}, "A11", 2, DUO), []),
        ("兩人，但名單有三個人 → 不算", ({2: "A11", 4: "A11"}, "A11", 2, ["K2", "A11", "B1"]), []),
        ("四人：名單剛好四個、沒有相似的名字", ({2: "A11"}, "A11", 4, QUAD), [2]),
        ("四人：前三字相同的陌生人 → 不算", ({1: "K2", 2: "A11", 3: "A11大師", 4: "B1"}, "A11", 4, ["K2", "A11", "A11大師", "B1"]), []),
        ("四人：隊伍列有 A11大師、名單沒有（名單過期）→ 不算", ({2: "A11", 3: "A11大師"}, "A11", 4, QUAD), []),
        ("四人：有人完全同名 → 不算", ({2: "A11", 3: "A11"}, "A11", 4, QUAD), []),
        ("四人：另一格 All（1／l 分不清）→ 不算", ({2: "A11", 3: "All"}, "A11", 4, QUAD), []),
        ("四人：別格都讀到、自己沒讀到 → 不推", ({1: "K2", 3: "B1", 4: "C3"}, "A11", 4, QUAD), []),
        ("四人：沒有名單 → 不算", ({2: "A11"}, "A11", 4, []), []),
        ("四人：名單只讀到一個 → 不算", ({2: "A11"}, "A11", 4, ["K2"]), []),
        ("四人：名單少一個 → 不算", ({2: "A11"}, "A11", 4, ["K2", "A11", "B1"]), []),
        ("四人：名單沒有自己 → 不算", ({2: "A11"}, "A11", 4, ["K2", "B1", "C3", "D4"]), []),
        ("四人：名單有兩個自己 → 不算", ({2: "A11"}, "A11", 4, ["K2", "A11", "A11", "C3"]), []),
        ("四人：名單有「A11 大師」（截短後同名）→ 不算", ({2: "A11"}, "A11", 4, ["K2", "A11", "A11 大師", "C3"]), []),
        ("四人：名單有「AI1大師」（1／I 分不清）→ 不算", ({2: "A11"}, "A11", 4, ["K2", "A11", "AI1大師", "C3"]), []),
        ("四人：名單有「OA11大師」（徽章讀成一個字）→ 不算", ({2: "A11"}, "A11", 4, ["K2", "A11", "OA11大師", "C3"]), []),
        ("四人：名單有「小A11」（前面是中文字，不是徽章）→ 照算", ({2: "A11"}, "A11", 4, ["K2", "A11", "小A11", "C3"]), [2]),
        ("人數不知道 → 不算", ({2: "A11"}, "A11", 0, QUAD), []),
        ("一個人 → 不算", ({2: "A11"}, "A11", 1, ["A11"]), []),
        ("自己的名字空的 → 不算", ({2: "A11"}, "", 4, QUAD), [])):
    same("（組出來的名字）" + n, J.own_slots_exact(*args), want)

# ---------- turn_deadline ----------
T0 = 1000.0
ball = lambda t: {"x": 0.5, "y": 0.6, "t": t}
near, far = {"x": 0.5, "y": 0.5, "t": T0 + 14, "id": "近"}, {"x": 0.1, "y": 0.2, "t": T0 + 14, "id": "遠"}
PLAN = {"target": {"x": 0.3, "y": 0.4, "t": T0 + 3}}
# 沒特別寫的：剛剛（now）還看到是自己的回合、還沒出手
dl = lambda turn_t, now, *a, **k: J.turn_deadline(turn_t, now, *a, **{"turn_seen_t": now, "fired": False, **k})
mode = lambda *a, **k: dl(*a, **k)["mode"]
same("還沒確認輪到自己 → 等", mode(None, T0, ball(T0), [near]), "wait")
same("5 秒、路線沒好 → 等", mode(T0, T0 + 5, ball(T0 + 4), [near]), "wait")
a = dl(T0, T0 + 5, ball(T0 + 4), [], plan=PLAN)
check("5 秒、路線好了（目標是這一回合看到的）→ 照路線，交回那個目標", a["mode"] == "plan" and a["target"] is PLAN["target"], a)
for n, p in (("沒有目標", {"angle": 30}), ("目標是上一回合看到的", {"target": dict(near, t=T0 - 1)}), ("目標沒有時間", {"target": {"x": 0.5, "y": 0.5}})):
    same(f"5 秒、路線{n} → 當成還沒好，等", mode(T0, T0 + 5, ball(T0 + 4), [], plan=p), "wait")
same("12 秒、路線的目標是 9 秒前看到的 → 當成還沒好，等", mode(T0, T0 + 12, ball(T0 + 11), [], plan=PLAN), "wait")
a = dl(T0, T0 + 16, ball(T0 + 15), [near], plan=PLAN)
check("16 秒、路線的目標太舊 → 改打現在看得到的", a["mode"] == "simple" and a["target"] is near, a)
same("16 秒、但回合 5 秒前就沒再看到（可能換人了）→ 等", mode(T0, T0 + 16, ball(T0 + 15), [near], turn_seen_t=T0 + 11), "wait")
same("路線好了，但沒再看到是自己的回合 → 等", [mode(T0, T0 + 9, ball(T0 + 8), [], plan=PLAN, turn_seen_t=t) for t in (T0 + 5, None, T0 - 1, T0 + 10)], ["wait"] * 4)
same("這一回合已經出手 → 不再打（路線好了、超過 15 秒都一樣）",
     (mode(T0, T0 + 5, ball(T0 + 4), [], plan=PLAN, fired=True), mode(T0, T0 + 16, ball(T0 + 15), [near], fired=True)), ("skip", "skip"))
try:
    J.turn_deadline(T0, T0 + 16, ball(T0 + 15), [near])
    check("沒給 turn_seen_t、fired → 不准呼叫", False, "沒有報錯")
except TypeError:
    check("沒給 turn_seen_t、fired → 不准呼叫", True)
a = dl(T0, T0 + 16, ball(T0 + 15), [far, near])
check("16 秒 → 打最近的看得到的目標", a["mode"] == "simple" and a["target"] is near, a)
check("只回決定，不回角度", set(a) == {"mode", "target", "why"}, a)
same("16 秒、沒有目標 → 等，不盲射", mode(T0, T0 + 16, ball(T0 + 15), []), "wait")
same("16 秒、目標是上一回合看到的 → 等", mode(T0, T0 + 16, ball(T0 + 15), [dict(near, t=T0 - 1)]), "wait")
same("16 秒、目標太舊（9 秒前）→ 等", mode(T0, T0 + 16, ball(T0 + 15), [dict(near, t=T0 + 7)]), "wait")
same("16 秒、目標沒有時間 → 等", mode(T0, T0 + 16, ball(T0 + 15), [{"x": 0.5, "y": 0.5}]), "wait")
same("16 秒、沒看到自己的球 → 先找球", mode(T0, T0 + 16, None, [near]), "find_ball")
same("路線好了但球是上一回合的 → 先找球", mode(T0, T0 + 5, ball(T0 - 2), [near], plan=PLAN), "find_ball")
same("25 秒 → 這回合不打（路線好了也一樣）", (mode(T0, T0 + 25, ball(T0 + 24), [dict(near, t=T0 + 24)]),
                                   mode(T0, T0 + 25, ball(T0 + 24), [], plan={"target": dict(near, t=T0 + 24)})), ("skip", "skip"))

# ---------- host_lost ----------
same("房間頁「連線中斷了」→ True", [J.host_lost(load(f"coop/{d}_after_cancel.vision.json")) for d in ("iphone8", "iphone7")], [True, True])
same("房間好好的 → False", J.host_lost(load("coop/iphone8_lobby_roa.vision.json")), False)
same("房間的名字都還沒畫出來（真圖）→ 不知道", J.host_lost(load("bond/live1222/iphone8_lobby4p.vision.json")), None)
same("房間頁蓋著「房主已離開房間。」（重建）→ 不知道，不能說房主還在", J.host_lost(load(LOB) + [txt("房主已離開房間。")]), None)
# 真的視窗還會把下面的字蓋掉（重建：先拿掉文字上下 0.05 的字再加）。蓋到任何一列都不能說房主還在，名單也要是 None
for rel in (LOB, B8 + "141.vision.json", B8 + "143.vision.json"):
    base, bad = load(rel), []
    for y in YS:
        kept = [i for i in base if abs(i["y"] - y) > 0.05]
        for w in (0.1, 0.30, 0.35, 0.43):
            it = kept + [txt("等待其他玩家回應", y=y, w=w)]
            if J.host_lost(it) is False or J.room_names(it) is not None:
                bad.append((round(y, 2), w, J.host_lost(it), J.room_names(it)))
    check(f"{rel} 視窗蓋掉一列、只寫「等待其他玩家回應」（重建）→ 名單 None，不說房主還在", not bad, bad)
same("戰鬥中 → 不知道（沒有真圖）", J.host_lost(load("coop/iphone8_battle_ss_ready.vision.json")), None)
same("「會面連線結束」原因不明 → 不知道", J.host_lost(load(B8 + "071.vision.json")), None)

# ---------- password_state：只回報 ----------


def lock_rgb(name):
    it = load(f"bond/live1105/{name}.vision.json")
    pw = S.pw_box(it)
    im = Image.open(os.path.join(FX, "bond", "live1105", name + ".png")).convert("RGB")
    W, H = im.size
    x, y = pw["x"] + S.PW_LOCK_DX, pw["y"]
    return it, im.crop((int((x - 0.02) * W), int((y - 0.012) * H), int((x + 0.02) * W), int((y + 0.012) * H))).resize((1, 1)).getpixel((0, 0))


for n, want in (("small_pwlock_on", True), ("small_pwlock_off", False)):
    same(f"{n}：兩張都寫 222，鎖要看顏色", J.password_state(*lock_rgb(n)), {"code": "222", "lock": want})
same("沒給鎖的顏色 → lock 不知道", J.password_state(load(LIVE + "31_multi.json")), {"code": "222", "lock": None})
same("暗語框是空的（真圖）", J.password_state(load("bond/live1120/s04.vision.json")), {"code": "", "lock": None})
same("滑入中只露出 22 → 不算讀到", J.password_state(load("bond_slide_1210/main16pm_slide_22.vision.json")), {"code": None, "lock": None})
same("篩選面板（12/22 真圖，面板下半有暗語）", J.password_state(load("bond/ui_1222/iphone8_mp_filter.vision.json"))["code"], "222")
same("篩選面板（1/1 真圖，這一頁沒有暗語列）", J.password_state(load(LIVE + "32_filter.json"))["code"], None)
same("別的畫面上的 222 不算", J.password_state(load(LIVE + "37.json") + [txt("222", 0.86, 0.08)])["code"], None)

# ---------- join.py 只看不點 ----------
src = ast.parse(open(os.path.join(ROOT, "ms", "screens", "join.py"), encoding="utf-8").read())
names = {n.attr for n in ast.walk(src) if isinstance(n, ast.Attribute)} | {n.id for n in ast.walk(src) if isinstance(n, ast.Name)} | \
    {a.name for n in ast.walk(src) if isinstance(n, ast.ImportFrom) for a in n.names}
bad = names & {"tap", "swipe", "drag", "hold", "joiner_step", "pw_dialog_step", "pw_places", "join_step", "PW_KEY_2", "PW_BOX", "system", "Popen", "Device"}
check("join.py 沒有用到任何點擊、解鎖、改暗語的函式", not bad, bad)

print(f"\n{'全部通過' if not FAILS else '沒過：' + '、'.join(FAILS)}")
sys.exit(1 if FAILS else 0)
