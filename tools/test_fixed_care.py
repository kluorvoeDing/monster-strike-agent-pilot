"""
主手機／iPad 整理工具（tools/fixed_care.py）的離線測試，不連真的手機、不碰真的鎖。
主手機用真實選單畫面；沒有真圖的頁面用 iPhone 7 整理時的真實畫面換位置（重建）。
2026-11-30 審查重現的問題都要擋：畫面換了還照舊點、認錯帳號、放行「交換」和各種「神化」、確認框上結束後別的腳本接手、指令檔讀不到就結束。

  python3 tools/test_fixed_care.py
"""
import glob
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TMP = tempfile.mkdtemp()
os.environ["MS_LOCK_DIR"] = os.path.join(TMP, "locks")
sys.path.insert(0, HERE)
import fixed_care as FC  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

DL = FC.D.devlock()
FC.D.SHOT_DIR = os.path.join(TMP, "shots")
FC.time.sleep = lambda s: None
FAILS = []
FX = os.path.join(HERE, "fixtures")
M = "main16pm"


def check(name, ok, info=""):
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f" -> {info}"))
    if not ok:
        FAILS.append(name)


def load(p, dev=""):
    with open(os.path.join(FX, p), encoding="utf-8") as f:
        it = json.load(f)
    it = it["items"] if isinstance(it, dict) else it
    if dev:
        x0, y0, x1, y1 = FC.D.GAME_RECTS[dev]
        it = [dict(i, x=(i["x"] - x0) / (x1 - x0), y=(i["y"] - y0) / (y1 - y0)) for i in it if x0 <= i["x"] <= x1]
    return it


def to_main(y):
    a, b = -0.1, 1.1
    for _ in range(60):
        m = (a + b) / 2
        a, b = (m, b) if FC.to_small(M, m) < y else (a, m)
    return (a + b) / 2


T = lambda t, x, y: {"text": t, "x": x, "y": y}
check("鎖用的是測試資料夾", DL.care_path(M).startswith(TMP), DL.care_path(M))

# ---------- 位置換算 ----------
v = [FC.to_small(M, i / 200) for i in range(201)]
check("位置換算一路遞增", all(b > a for a, b in zip(v, v[1:])))
check("8 組真實位置都對得上", all(abs(FC.to_small(M, a) - b) < 1e-6 for a, b in FC.ANCHOR))
check("iPad 不換算", FC.to_small("ipad", 0.4) == 0.4)

# ---------- 帳號 ----------
home = load("event_main/01_home.json")
B = lambda items, x, y, label="-", force=True, seen=False, name=M: FC.blocked(name, items, x, y, label, force, seen)
check("主手機真實主選單：認得主帳", FC.owner_ok(M, home))
for f in sorted(glob.glob(os.path.join(FX, "event_main", "*.json"))):
    it = load(os.path.relpath(f, FX))
    if any(i["text"] == "K.L" for i in it):
        check(f"真實 {os.path.basename(f)}：認得主帳", FC.owner_ok(M, it))
for f in ("ipad_room_list_roa", "ipad_team_roa_multi", "ipad_team_fushi_join"):
    if os.path.exists(os.path.join(FX, "coop", f + ".vision.json")):
        it = load(f"coop/{f}.vision.json", "ipad")
        check(f"iPad 真實 {f}：認得副帳", FC.owner_ok("ipad", it), [(i["text"], round(i["y"], 3)) for i in it if i["y"] < 0.14])
rest = [i for i in home if i["text"] != "K.L"]
for what, extra in (("只有稱號「尤米爾的子民」", []), ("K2", [T("K2", 0.07, 0.1117)]), ("KL2", [T("KL2", 0.07, 0.1117)]), ("名字在別的位置", [T("K.L", 0.5, 0.5)]),
                    ("K 和 L 分開", [T("K", 0.05, 0.1117), T("L", 0.09, 0.1117)])):
    check(f"主手機：{what}不算主帳，不能點", "帳號" in B(rest + extra, 0.25, 0.93, "怪物"))
for what, it in (("OK＋260/476", [T("OK", 0.1, 0.062), T("260/476", 0.2, 0.099)]), ("AK＋2:33", [T("AK", 0.1, 0.062), T("2:33", 0.2, 0.082)]),
                 ("K25", [T("K25", 0.1, 0.062)]), ("K.L", [T("K.L", 0.1, 0.062)])):
    check(f"iPad：{what}不算副帳", not FC.owner_ok("ipad", it))
for t in ("K2", "K2 (道具全開好嗎）", "K2（道…"):
    check(f"iPad：「{t}」是副帳", FC.owner_ok("ipad", [T(t, 0.1, 0.062)]))

# ---------- 怪物詳細頁（沒有名字列） ----------
detail = [dict(i, y=to_main(i["y"])) for i in load("box/iphone7_detail.vision.json")]
check("詳細頁：這次還沒看過自己的帳號，什麼都不能點", all(B(detail, x, to_main(y)) for x, y in ((0.08, 0.075), (0.5, 0.5), (0.9, 0.9))))
check("詳細頁：返回以外的上方都不能點", all(B(detail, x, to_main(y), seen=True) for x, y in ((0.5, 0.075), (0.9, 0.06), (0.3, 0.13))))
check("詳細頁：看過自己的帳號，可以按左上角返回", B(detail, 0.08, to_main(0.075), seen=True) == "", B(detail, 0.08, to_main(0.075), seen=True))

# ---------- 主手機真實選單：底部只准兩個分頁，上面都不能點 ----------
tab = {w: next(i for i in home if i["text"] == w and i["y"] > 0.9) for w in ("主選單", "怪物", "商店", "轉蛋", "好友", "彈珠好手")}
for w, i in tab.items():
    for dy in (0.0, -0.02):
        r = B(home, i["x"], i["y"] + dy, w)
        check(f"底部「{w}」（y{dy:+.2f}）：{'可以點' if w in FC.B.TABS else '不能點'}", (r == "") is (w in FC.B.TABS), r)
for x, y in ((0.5, 0.5), (0.5, 0.78), (0.9, 0.3), (0.1, 0.3), (0.75, 0.83)):
    check(f"主選單內容區 ({x}, {y})：不能點", bool(B(home, x, y, force=False)) and bool(B(home, x, y)) and bool(B(home, x, y, "參加多人遊玩")))
for what, x, y in (("體力", 0.263, 0.1408), ("寶珠＋", 0.93, 0.10), ("左上角「◀設定」", 0.07, 0.045), ("金幣", 0.83, 0.131)):
    check(f"{what}：不能點", bool(B(home, x, y)))

# ---------- 換位置重建：小帳不能點的，主手機也不能點 ----------
head = [T("尤米爾的子民", 0.127, 0.095), T("K.L", 0.072, 0.1117)]
grid = [(x, y) for x in (0.08, 0.25, 0.5, 0.75, 0.92) for y in (0.07, 0.15, 0.25, 0.4, 0.55, 0.7, 0.8, 0.88, 0.95, 0.985)]
for p in sorted(glob.glob(os.path.join(FX, "box", "*.vision.json"))):
    small = load(os.path.relpath(p, FX))
    big = [dict(i, y=to_main(i["y"])) for i in small] + ([] if FC.B.is_detail(small) else head)
    for force in (False, True):
        opened = [(x, y) for x, y in grid if FC.B.refuse(small, x, y, force, strict=False) and not B(big, x, to_main(y), force=force, seen=True)]
        check(f"{os.path.basename(p)[:-12]}（{'放行認不出' if force else '一般'}）：小帳不能點的，主手機也不能點", not opened, opened)

# ---------- 主手機真實怪物選單（2026-11-30 21:22，兩張只有背景角色在閃） ----------
mm = [{"items": load(f"fixed_care/main16pm_monster_menu{n}.vision.json"), "img": Image.open(os.path.join(FX, "fixed_care", f"main16pm_monster_menu{n}.png")).convert("RGB")} for n in ("", "2")]
check("怪物選單：認得主帳", all(FC.owner_ok(M, s_["items"]) for s_ in mm))
check("怪物選單：進「怪物箱・育成」不用細比，可以點", FC.changed(M, mm[0], mm[1], "怪物箱•育成") == "" and B(mm[1]["items"], 0.495, 0.515, "怪物箱•育成", False) == "",
      (FC.changed(M, mm[0], mm[1], "怪物箱•育成"), B(mm[1]["items"], 0.495, 0.515, "怪物箱•育成", False)))
check("只放行這一個入口：「一鍵育成開始」「開始合成」「守護獸箱•育成」「OK」照樣細比", all(FC.changed(M, mm[0], mm[1], w_) for w_ in ("一鍵育成開始", "開始合成", "守護獸箱•育成", "OK")))
check("有確認框時，寫「怪物箱•育成」也照樣細比", bool(FC.changed(M, dict(mm[0], items=mm[0]["items"] + [T("OK", 0.5, 0.6)]), dict(mm[1], items=mm[0]["items"] + [T("OK", 0.5, 0.6)]), "怪物箱•育成")))
for w_ in ("綜合交換所",):
    b_ = next(i for i in mm[1]["items"] if i["text"] == w_)
    check(f"怪物選單的「{w_}」：不能點", bool(B(mm[1]["items"], b_["x"], b_["y"], w_)) and bool(B(mm[1]["items"], b_["x"], b_["y"])))

# ---------- 主手機真實怪物箱清單（2026-11-30 21:25，卡片上的運氣會輪流顯示） ----------
bl = [{"items": load(f"fixed_care/main16pm_box_list{n}.vision.json"), "img": Image.open(os.path.join(FX, "fixed_care", f"main16pm_box_list{n}.png")).convert("RGB")} for n in ("", "2")]
CARD = (0.493, 0.504)      # 第 3 排第 3 張：保羅
check("怪物箱清單：搜尋列的「關閉」不算確認框", not any(FC.is_ask(M, s_) for s_ in bl))
check("怪物箱清單：卡片輪流顯示運氣也可以點卡片", FC.changed(M, bl[0], bl[1], "-") == "" and B(bl[1]["items"], *CARD, "-", False) == "", (FC.changed(M, bl[0], bl[1], "-"), B(bl[1]["items"], *CARD, "-", False)))
check("怪物箱清單：會消耗素材的按鈕字照樣細比", all(FC.changed(M, bl[0], bl[1], w_) for w_ in ("開始合成", "OK", "進化")))
close_ = next(i for i in bl[1]["items"] if i["text"] == "關閉")
for what, extra in (("跳出「合成嗎？是／否」", [T("要合成嗎？", 0.5, 0.45), T("是", 0.3, 0.6), T("否", 0.7, 0.6)]), ("只讀到 OK", [T("OK", 0.5, 0.6)]), ("只讀到問句", [T("確定要合成嗎？", 0.5, 0.45)]),
                    ("跳出另一個「關閉」", [T("關閉", 0.5, 0.6)]), ("跳出「取消」", [T("取消", 0.3, 0.6)])):
    it = bl[1]["items"] + extra
    check(f"怪物箱清單{what}：照確認框處理，卡片不能點", FC.is_ask(M, {"items": it}) and bool(B(it, *CARD, "-")) and bool(B(it, *CARD, "-", False)))
for what, it in (("「關閉」不在搜尋欄那一排", [dict(i, y=0.6) if i is close_ else i for i in bl[1]["items"]]), ("「關閉」在左邊", [dict(i, x=0.3) if i is close_ else i for i in bl[1]["items"]]),
                 *((f"少了「{t}」", [i for i in bl[1]["items"] if i["text"] != t]) for t in ("怪物箱", "用怪物名稱搜尋", "3432/3450"))):
    check(f"怪物箱清單{what}：照確認框處理", FC.is_ask(M, {"items": it}) and bool(B(it, *CARD, "-")))
# xs_1216/box_list、box_list_scrolled 是 iPhone XS 真實怪物箱清單（搜尋列開著，12/16 截圖），本來就該套用；
# 同資料夾的篩選框、進化確認、詳細頁、強化、守護獸都不能套用（由這個全掃描擋）
_list = ["box/iphone7_box_list.vision.json", "fixed_care/main16pm_box_list.vision.json", "fixed_care/main16pm_box_list2.vision.json",
         # 2026-12-22 新版怪物箱（搜尋列常駐）；MENU 視窗那張後面也是同一頁，文字條件一樣成立，靠按鈕底色變暗擋（下面另外測）
         "ui_1222/ipad_box_list_cropped.vision.json", "ui_1222/ipad_box_list_portrait.vision.json", "ui_1222/ipad_box_menu_cropped.vision.json", "ui_1222/iphone8_box_list.vision.json", "ui_1222/iphone8_box_menu.vision.json",
         "xs_1216/box_list.vision.json", "xs_1216/box_list_scrolled.vision.json"]
_hit = [os.path.relpath(p, FX) for p in sorted(glob.glob(os.path.join(FX, "**", "*.vision.json"), recursive=True))
        if isinstance(load(os.path.relpath(p, FX)), list) and FC.search_close(FC.small_items(M if "main16pm" in p else "ipad", load(os.path.relpath(p, FX))))]
check("其他真實畫面都不會套用（只有怪物箱清單）", _hit in (_list[1:], _list), _hit)

# ---------- 2026-12-22 新版（33.2.0）：「怪物」分頁直接進怪物箱（真圖：直放 iPad，已裁出遊戲直條、換算成遊戲座標） ----------
def real(n):
    return load(f"ui_1222/{n}.vision.json"), Image.open(os.path.join(FX, "ui_1222", n + ".jpg")).convert("RGB")


IP = lambda items, x, y, label="-", mode="", force=False: FC.blocked("ipad", items, x, y, label, force, True, mode)
i_home, i_box, i_menu, i_team, i_enh = (real(f"ipad_{n}_cropped") for n in ("home", "box_list", "box_menu", "team_edit", "enhance"))
mode_of = lambda s_: FC.B.box_mode(s_[1], s_[0])
check("iPad 新版：主選單、怪物箱、強化頁都認得副帳", all(FC.owner_ok("ipad", s_[0]) for s_ in (i_home, i_box, i_menu, i_team, i_enh)))
tab_ = next(i for i in i_home[0] if i["text"] == "怪物" and i["y"] > 0.9)
check("iPad 新版主選單：可以點「怪物」分頁", IP(i_home[0], tab_["x"], tab_["y"], "怪物") == "", IP(i_home[0], tab_["x"], tab_["y"], "怪物"))
IPAD_CARDS = ((0.13, 0.38), (0.5, 0.58), (0.87, 0.48))
check("iPad 新版怪物箱：搜尋列的「關閉」不算確認框", not FC.is_ask("ipad", {"items": i_box[0]}))
check("iPad 新版怪物箱：育成模式可以點怪物", mode_of(i_box) == "育成" and all(IP(i_box[0], x, y, "-", mode_of(i_box)) == "" for x, y in IPAD_CARDS),
      [IP(i_box[0], x, y, "-", mode_of(i_box)) for x, y in IPAD_CARDS])
check("iPad 新版怪物箱：不知道模式、別的模式都不能點", all(IP(i_box[0], x, y, "-", m_, f_) for x, y in IPAD_CARDS for m_ in ("", "編組", "出售") for f_ in (False, True)))
for lab, x in (("出售", 0.664), ("編組", 0.409), ("MENU", 0.869), ("育成", 0.155)):
    check(f"iPad 新版怪物箱：上面那排的「{lab}」不能點", bool(IP(i_box[0], x, 0.2235, lab, "育成", True)) and bool(IP(i_box[0], x, 0.2235, "-", "育成", True)))
check("iPad 新版怪物箱：底部「商店」「轉蛋」照舊不能點", all(IP(i_box[0], x, 0.985, lab, "育成", True) for lab, x in (("商店", 0.419), ("轉蛋", 0.583))))
for msg in ("確定要出售嗎？", "要合成嗎？", "使用寶珠3個補足"):
    it = i_box[0] + [T(msg, 0.5, 0.45), T("是", 0.3, 0.6), T("否", 0.7, 0.6)]
    check(f"iPad 新版怪物箱跳出「{msg}」（手動加）：怪物不能點、照確認框處理", FC.is_ask("ipad", {"items": it}) and all(IP(it, x, y, "-", "育成", True) for x, y in IPAD_CARDS))
check("iPad 新版怪物箱跳出出售確認（手動加）：「是」不能點、「否」可以",
      bool(IP(i_box[0] + [T("確定要出售嗎？", 0.5, 0.45), T("是", 0.3, 0.6), T("否", 0.7, 0.6)], 0.3, 0.6, "是", "育成", True))
      and IP(i_box[0] + [T("確定要出售嗎？", 0.5, 0.45), T("是", 0.3, 0.6), T("否", 0.7, 0.6)], 0.7, 0.6, "否", "育成", True) == "")
check("iPad MENU 視窗（真圖）：看不出模式、裡面後面都不能點", mode_of(i_menu) == "" and all(
    IP(i_menu[0], x, y, "-", mode_of(i_menu), f_) for f_ in (False, True) for x, y in (*IPAD_CARDS, (0.3, 0.38), (0.72, 0.38), (0.25, 0.52), (0.5, 0.63))))
check("iPad 編組頁（真圖）：模式是「編組」；只准點上面那顆「育成」和底部分頁", mode_of(i_team) == "編組" and IP(i_team[0], 0.1566, 0.222, "育成", "編組") == ""
      and all(IP(i_team[0], i["x"], i["y"], lab_, "編組", f_) for i in i_team[0] for lab_ in (i["text"], "-") for f_ in (False, True)
              if FC.B.TOP_Y <= i["y"] < FC.B.TAB_Y and not (FC.word(i["text"]) == "育成" and i["y"] < 0.3)),
      [(i["text"], i["y"]) for i in i_team[0] if not IP(i_team[0], i["x"], i["y"], i["text"], "編組", True)])
i_ev = real("iphone8_evolve")
ev_ = [dict(i, text="K2") if i["text"] == "A28" else i for i in i_ev[0]] + [T("K2", 0.1, 0.062)]        # 改過：iPhone 8 的真圖換成副帳名字
check("進化頁（iPhone 8 真圖改名字）：「一鍵育成開始」不能點", all(IP(ev_, 0.493, 0.865, lab_, "", f_) for lab_ in ("一鍵育成開始", "-") for f_ in (False, True)))
r_ = [IP(i_enh[0], i["x"], i["y"], i["text"]) for i in i_enh[0] if i["text"] in ("強化素材", "開始強化")]
check("iPad 強化頁（真圖）：看過截圖後照舊可以點「強化素材」「開始強化」（圖要細比）", r_ == ["", ""] and "開始強化" not in FC.NAV, r_)

# ---------- 按鈕字、確認框 ----------
fuse = head + [T("要將這些怪物合成嗎？", 0.5, 0.40), T("取消", 0.3, 0.60), T("OK", 0.7, 0.60)]
check("確認框：沒寫按鈕字不能點", bool(B(fuse, 0.7, 0.60)))
check("確認框：按鈕字和位置對才可以點", B(fuse, 0.7, 0.60, "OK") == "" and bool(B(fuse, 0.3, 0.60, "OK")) and bool(B(fuse, 0.7, 0.30, "OK")), B(fuse, 0.7, 0.60, "OK"))
for lab in ("--", "・", "…", "　"):
    check(f"確認框：按鈕字寫「{lab}」不能點", bool(B(fuse + [T("・", 0.72, 0.60)], 0.7, 0.60, lab)))
near = head + [T("交換", 0.5, 0.500), T("取消", 0.5, 0.534)]
check("點在「交換」、寫「取消」：不能點", bool(B(near, 0.5, 0.500, "取消")) and bool(B(near, 0.5, 0.500, "交換")))
near = head + [T("強化", 0.5, 0.500), T("進化", 0.5, 0.534)]
check("點在「進化」、寫「強化」：不能點", bool(B(near, 0.5, 0.534, "強化")) and B(near, 0.5, 0.534, "進化") == "", B(near, 0.5, 0.534, "進化"))
check("點在兩顆中間：分不出來，不能點", bool(B(near, 0.5, 0.517, "進化")) and bool(B(near, 0.5, 0.517, "強化")))
lock = head + [T("要合成嗎？", 0.5, 0.40), T("鎖定解除", 0.3, 0.60), T("否", 0.7, 0.60)]
check("左邊是別的按鈕：不能當成「是」", bool(B(lock, 0.3, 0.60, "是")))
check("有兩個「否」：不能推「是」", bool(B(head + [T("要合成嗎？", 0.5, 0.40), T("否", 0.7, 0.60), T("否", 0.7, 0.70)], 0.3, 0.60, "是")))
yn = head + [T("要合成嗎？", 0.5, 0.40), T("否", 0.7, 0.60)]
check("漏讀「是」：用「否」左右對稱推", B(yn, 0.3, 0.60, "是") == "" and bool(B(yn, 0.3, 0.50, "是")), B(yn, 0.3, 0.60, "是"))
for t in ("使用寶珠5顆", "確定要出售嗎？", "要擴充怪物箱嗎？", "確定要獸神化嗎？", "確定要獣神化嗎？", "確定要兽神化嗎？", "要神化嗎？", "要交換徽章嗎？", "確定要購買嗎？"):
    box = head + [T(t, 0.5, 0.40), T("是", 0.3, 0.60), T("否", 0.7, 0.60)]
    check(f"「{t}」：「是」不能點", bool(B(box, 0.3, 0.60, "是")))
for t in ("獸神化", "獣神化", "兽神化", "神化", "交換"):
    check(f"一般頁面的「{t}」：不能點", bool(B(head + [T(t, 0.5, 0.5)], 0.5, 0.5, t)) and bool(B(head + [T(t, 0.5, 0.5)], 0.55, 0.51)))
for p in glob.glob(os.path.join(FX, "coop", "*badge_full*.vision.json")):
    it = load(os.path.relpath(p, FX))
    for nm, hd in (("ipad", [T("K2", 0.1, 0.062)]), (M, head)):
        hits = [i["text"] for i in it for f_ in (False, True) if not B(it + hd, i["x"], i["y"], i["text"], f_, True, nm)]
        check(f"徽章滿了（真實 {os.path.basename(p)[:-12]}，{nm}）：全部不能點", not hits, hits)
af = load("box/iphone7_auto_fuse.vision.json")
for nm, it in ((M, [dict(i, y=to_main(i["y"])) for i in af]), ("ipad", af)):
    ty = (lambda v: to_main(v)) if nm == M else (lambda v: v)
    A = lambda x, y, lab, seen=True: B(it, x, ty(y), lab, True, seen, nm)
    check(f"自動合成設定框（{nm}）：可以選「進化」、按 OK", A(0.6, 0.62, "進化") == "" and A(0.6, 0.657, "進化") == "" and A(0.5, 0.813, "OK") == "", (A(0.6, 0.62, "進化"), A(0.5, 0.813, "OK")))
    check(f"自動合成設定框（{nm}）：其他都不能點", all((A(0.21, 0.62, "未設定"), A(0.6, 0.62, "-"), A(0.21, 0.62, "進化"), A(0.6, 0.45, "進化"), A(0.5, 0.5, "OK"),
                                                          A(0.08, 0.075, "-"), A(0.5, 0.894, "-"))))
    check(f"自動合成設定框（{nm}）：還沒看過自己的帳號不能點", bool(A(0.6, 0.62, "進化", False)) and bool(A(0.5, 0.813, "OK", False)))
check("沒有標題的彈窗：沒有名字列就不能點", bool(B([i for i in af if i["text"] != "選擇自動合成怪物"], 0.5, 0.813, "OK", True, True, "ipad")))

af2 = [i for i in af if i["text"] != "OK"]
F = lambda it, x, y, lab: B(it, x, y, lab, True, True, "ipad")
PTS = ((0.6, 0.62, "進化"), (0.39, 0.62, "進化前"), (0.5, 0.813, "OK"), (0.7, 0.60, "OK"), (0.5, 0.60, "OK"))
for t in ("確定要出售嗎？", "要擴充怪物箱嗎？", "確定要獸神化嗎？", "要交換嗎？", "確定要購買嗎？", "使用寶珠5顆"):
    for what, base in (("底下的 OK 還在", af), ("底下的 OK 被蓋住", af2)):
        for btn in ([T("OK", 0.5, 0.60)], [T("OK", 0.7, 0.60), T("取消", 0.3, 0.60)], [T("OK", 0.5, 0.813)] if base is af2 else []):
            hits = [q_ for q_ in PTS if not F(base + [T(t, 0.5, 0.45)] + btn, *q_)]
            check(f"設定框上跳出「{t}」（{what}，{len(btn)} 顆按鈕）：全部不能點", not hits, hits)
for what, it in (("兩個 OK", af + [T("OK", 0.5, 0.60)]), ("問句漏讀、多一個取消", af + [T("取消", 0.3, 0.60)]), ("多一個「是」", af + [T("是", 0.3, 0.60)]), ("OK 漏讀", af2),
                 ("OK 在選項上面", af2 + [T("OK", 0.5, 0.60)]), ("OK 太下面", af2 + [T("OK", 0.5, 0.90)]), ("OK 偏左", af2 + [T("OK", 0.3, 0.813)]),
                 ("標題有兩個", af + [T("選擇自動合成怪物", 0.25, 0.30)]), ("沒有「怪物情報」", [i for i in af if i["text"] != "怪物情報"])):
    hits = [q_ for q_ in PTS if not F(it, *q_)]
    check(f"設定框（{what}）：全部不能點", not hits, hits)
check("設定框有兩個「進化」：不能選", bool(F(af + [T("進化", 0.8, 0.657)], 0.6, 0.62, "進化")))
for t in ("出售", "擴充", "擴充怪物箱", "神化", "交換"):
    check(f"「取消」旁邊的「{t}」：不能點", bool(B(head + [T(t, 0.5, 0.50), T("取消", 0.59, 0.50)], 0.5, 0.50, t)) and bool(B(head + [T(t, 0.5, 0.50), T("取消", 0.59, 0.50)], 0.5, 0.50, "取消")))

full = load("coop/ipad_box_full.vision.json", "ipad")
check("iPad 怪物箱已滿（真實）：全部不能點", all(B(full, i["x"], i["y"], i["text"], True, True, "ipad") for i in full))

# ---------- 滑動 ----------
check("中間直向滑動：可以", FC.drag_ok(M, 0.5, 0.75, 0.5, 0.45) and FC.drag_ok("ipad", 0.975, 0.4, 0.975, 0.7))
for what, a in (("太短", (0.5, 0.5, 0.5, 0.52)), ("橫向", (0.2, 0.5, 0.8, 0.7)), ("從底部往上（會回主畫面）", (0.5, 0.97, 0.5, 0.4)), ("從頂部往下", (0.5, 0.03, 0.5, 0.5)),
                ("最左邊（返回手勢）", (0.01, 0.4, 0.01, 0.7))):
    check(f"滑動{what}：不可以", not FC.drag_ok(M, *a), a)


# ---------- 指令流程（假裝置） ----------
def picture(cards=((200, 60, 60),) * 4):
    im = Image.new("RGB", (552, 1200), (40, 30, 30))
    d = ImageDraw.Draw(im)
    for k, c in enumerate(cards):
        d.rectangle([40 + k * 120, 640, 130 + k * 120, 730], fill=c)
    return im


class Dev:
    rect, last_png, guard_app = (0, 0, 1, 1), "", True

    def __init__(self, shots):
        self.shots, self.sent, self.apps, self.sends = list(shots), [], [True], True      # shots：(文字, 圖)

    def in_game(self):
        r = self.apps.pop(0) if len(self.apps) > 1 else self.apps[0]
        if isinstance(r, Exception):
            raise r
        return r

    def look(self):
        it, im = self.shots.pop(0) if len(self.shots) > 1 else self.shots[0]
        self.last_png = os.path.join(TMP, "now.png")
        im.save(self.last_png)
        return it

    def tap(self, x, y, why):
        assert DL.care(M), "點擊前要先有整理標記"
        if self.sends:
            self.sent.append(why)
        else:
            SAY("[main16pm] 前景不是怪物彈珠（或讀不到），這一下沒有送出")

    drag = lambda self, a, b, ms, why: self.tap(0, 0, why)


LOG = []
SAY = lambda m: (LOG.append(m), FC.LOG_TAIL.append(m))


def care(shots):
    DL.care_clear(M)
    d = Dev(shots)
    return FC.Care(M, tempfile.mkdtemp(dir=TMP), d, SAY), d


def err(c, line):
    try:
        c.run(line)
        return ""
    except Exception as e:
        return f"{type(e).__name__}: {e}"


menu = head + [T("怪物箱．育成", 0.5, 0.58), T("編組", 0.5, 0.48), T("主選單", 0.085, 0.9425), T("怪物", 0.25, 0.9425)]
P0 = picture()
c, d = care([(menu, P0)])
check("沒看過截圖不能點", "編號" in err(c, "tap # 0.5 0.58 怪物箱育成 進怪物箱") and not d.sent)
c.run("shot")
tk = c.token
check("看過、畫面沒變：點得出去", err(c, f"tap {c.token} 0.5 0.58 怪物箱．育成 進怪物箱") == "" and len(d.sent) == 1, LOG[-3:])
check("第一次點擊就有整理標記", bool(DL.care(M)))
check("點完就換新編號", c.token.startswith("#") and len(c.token) == 9)
old_t = c.token
check("點完後的新編號可以用一次", err(c, f"tap {old_t} 0.5 0.58 怪物箱．育成 x") == "" and len(d.sent) == 2)
d.sent.pop()
check("編號只能用一次", "編號" in err(c, f"tap {old_t} 0.5 0.58 怪物箱．育成 再點") and len(d.sent) == 1)
c, d = care([(menu, P0), (fuse, P0)])
c.run("shot")
tk = c.token
check("清單變成確認框：不點", "不一樣" in err(c, f"tap {tk} 0.7 0.60 OK 合成") and not d.sent and DL.care(M) is None)
check("變了以後舊編號作廢", "編號" in err(c, f"tap {tk} 0.7 0.60 OK 合成") and not d.sent)
c, d = care([(fuse, P0), (fuse, picture(((200, 60, 60),) * 3 + ((60, 60, 200),)))])
c.run("shot")
tk = c.token
check("文字一樣、有一張素材卡換了：不點", "畫面內容變了" in err(c, f"tap {tk} 0.7 0.60 OK 合成") and not d.sent)
swap = lambda a, b: [dict(i, text=i["text"].replace(a, b)) for i in q]
q = head + [T("要強化這隻怪物嗎？", 0.5, 0.40), T("要使用1隻素材", 0.5, 0.45), T("5", 0.3, 0.5), T("取消", 0.3, 0.60), T("OK", 0.7, 0.60)]
for what, q2 in (("強化→進化", swap("強化", "進化")), ("1 隻→9 隻", swap("1隻", "9隻")), ("單字 5→8", swap("5", "8")), ("多一行「包含稀有怪物」", q + [T("包含稀有怪物", 0.5, 0.5)]),
                 ("少一行", q[:-3] + q[-2:]), ("字換位置", [dict(i, y=0.47) if "素材" in i["text"] else i for i in q]), ("確認框不見", menu)):
    c, d = care([(q, P0), (q2, P0)])
    c.run("shot")
    tk = c.token
    e = err(c, f"tap! {tk} 0.7 0.60 OK 合成")
    check(f"確認框內容變了（{what}）：不點", "不一樣" in e and not d.sent, e)
mark = P0.copy()
ImageDraw.Draw(mark).rectangle([100, 700, 124, 724], fill=(255, 220, 0))
c, d = care([(q, P0), (q, mark)])
c.run("shot")
tk = c.token
check("文字一樣、只有素材卡上的鎖定圖示變了：不點", "畫面內容變了" in err(c, f"tap {tk} 0.7 0.60 OK 合成") and not d.sent)
from PIL import ImageFont  # noqa: E402
FONT = next(f for f in ("/System/Library/Fonts/Helvetica.ttc", "/System/Library/Fonts/Supplemental/Arial.ttf") if os.path.exists(f))


def num(t, size, color):
    im = P0.copy()
    ImageDraw.Draw(im).text((250, 560), t, font=ImageFont.truetype(FONT, size), fill=color)
    return im


for bg in ((40, 30, 30), (230, 225, 210)):
    P0 = Image.new("RGB", (552, 1200), bg)
    ink = ((240, 240, 240), (170, 170, 170)) if bg[0] < 100 else ((20, 20, 20), (110, 110, 110))
    miss = [(a_, b_, sz, c_) for a_, b_ in (("1", "9"), ("3", "8"), ("5", "6"), ("10", "19")) for sz in (16, 20, 26) for c_ in ink
            if not FC.changed(M, {"items": q, "img": num(a_, sz, c_)}, {"items": q, "img": num(b_, sz, c_)})]
    check(f"OCR 漏讀、圖上只有小數字變了（底色 {bg}）：都看得出來", not miss, miss)
    check(f"完全一樣的圖（底色 {bg}）：算同一個畫面", FC.changed(M, {"items": q, "img": num("5", 20, ink[0])}, {"items": q, "img": num("5", 20, ink[0])}) == "")
P0 = picture()
go = menu + [T("開始合成", 0.75, 0.80)]
c, d = care([(go, P0), (go, mark)])
c.run("shot")
tk = c.token
check("一般頁面的「開始合成」：只有鎖定圖示變了也不點", "畫面內容變了" in err(c, f"tap {tk} 0.75 0.80 開始合成 x") and not d.sent)
c, d = care([(q, P0)])
c.run("shot")
check("確認框完全一樣：點得出去", err(c, f"tap {c.token} 0.7 0.60 OK 合成") == "" and len(d.sent) == 1, LOG[-2:])
c, d = care([(home, P0)])
c.run("shot")
check("主選單不能滑", "主選單" in err(c, f"drag {c.token} 0.5 0.7 0.5 0.4 x") and not d.sent)

c, d = care([(fuse, P0)])
c.run("shot")
tk = c.token
check("tap! 也要編號、比對和按鈕字", "編號" in err(c, "tap! #1 0.7 0.60 OK 合成") and "編號" in err(c, "tap! # 0.7 0.60 OK 合成") and "不認得" in err(c, "tap! 0.7 0.60") and not d.sent)
c, d = care([(menu, P0)])
c.run("shot")
tk = c.token
d.sends = False
check("沒有送出：寫失敗，不寫完成", "沒有送出" in err(c, f"tap {tk} 0.5 0.58 怪物箱．育成 進怪物箱") and not d.sent and not c.seen_owner)
for what, apps in (("截圖後不在遊戲裡", [True, False]), ("截圖後檢查出錯", [True, RuntimeError("重連失敗")])):
    c, d = care([(menu, P0)])
    d.apps = apps
    e = err(c, "shot")
    check(f"{what}：失敗、圖刪掉、不留在資料夾", e and d.last_png == "" and not os.path.exists(os.path.join(TMP, "now.png")) and not os.listdir(c.out) and c.shot is None, e)
c, d = care([(menu, P0)])
d.apps = [False]
check("不在遊戲裡：不截圖", "不採用" in err(c, "shot") and d.last_png == "")


class OcrFail(Dev):
    def look(self):
        super().look()
        raise RuntimeError("文字辨識失敗")


c, d = care([(menu, P0)])
c.run("shot")
kept = os.listdir(c.out)
c.dev = OcrFail([(menu, P0)])
e = err(c, "shot")
check("文字辨識出錯：圖刪掉、要重新確認帳號、看過的舊圖留著", "辨識" in e and c.dev.last_png == "" and not os.path.exists(os.path.join(TMP, "now.png"))
      and not c.seen_owner and os.listdir(c.out) == kept and len(kept) == 1, e)
c, d = care([(menu, P0), ([T("MONSTERSTRIKE 資料修復", 0.5, 0.5)], P0)])
c.run("shot")
check("看到標題畫面：要重新確認帳號", c.seen_owner is True and err(c, "shot") == "" and (FC.C.classify(c.shot["items"]) != "title" or not c.seen_owner), c.seen_owner)

# 結束：只有自己帳號的主選單
DL.care_mark(M, {"account": "x"})
for what, it in (("確認框", fuse), ("怪物選單", menu), ("別人的主選單", rest)):
    c, d = care([(it, P0)])
    DL.care_mark(M, {"account": "x"})
    check(f"停在{what}：不能結束、標記留著", "主選單" in err(c, "quit") and bool(DL.care(M)))
c, d = care([(home, P0)])
DL.care_mark(M, {"account": "x"})
check("停在自己帳號的主選單：結束、清掉標記", c.run("quit") is True and DL.care(M) is None)

# 標記還在時，別的腳本拿不到；整理工具自己可以接手
DL.care_mark(M, {"account": FC.ACCOUNT[M]})
try:
    DL.hold_device(M, "活動連線")
    got = "拿到了"
except DL.Busy:
    got = "拿不到"
check("有標記時別的腳本拿不到主手機", got == "拿不到")
DL.hold_device(M, DL.CARE_TASK)
check("整理工具可以接手，標記還在", bool(DL.care(M)))
DL.release_device(M)
code = ("import os,sys;sys.path.insert(0,%r);import fixed_care as F;dl=F.D.devlock();dl.hold_device('ipad',dl.CARE_TASK);"
        "dl.care_mark('ipad',{'account':'副帳 K2'});os.kill(os.getpid(),9)" % HERE)
subprocess.run([sys.executable, "-c", code], env=dict(os.environ))
try:
    DL.hold_device("ipad", "活動連線")
    got = "拿到了"
except DL.Busy:
    got = "拿不到"
check("整理到一半被強制停止：別的腳本還是拿不到 iPad", got == "拿不到" and bool(DL.care("ipad")))
DL.care_clear("ipad")
DL.care_clear(M)

# 指令檔：一次只收一個；壞掉的只記失敗，不結束
class Person:
    """照順序放指令檔：上一個處理完、等下一個時才放（像人看完再寫）。一步可以放好幾個檔。"""
    def __init__(self, c, steps): self.c, self.steps = c, list(steps)

    def __call__(self, _):
        if not self.steps:
            raise KeyboardInterrupt
        for n, b in self.steps.pop(0).items():
            b = b(self.c) if callable(b) else b
            with open(os.path.join(self.c.out, f"cmd_{n}.txt"), "wb") as f:
                f.write(b if isinstance(b, bytes) else b.encode())


def serve(c, *steps):
    LOG.clear()
    try:
        FC.serve(c, Person(c, steps))
        return "結束"
    except KeyboardInterrupt:
        return "還在等"


# 新版：主選單 →「怪物」分頁直接進怪物箱 → 點怪物（真圖走完 Care.run；圖要帶進去判斷模式）
def care_ipad(shots):
    DL.care_clear("ipad")
    d_ = Dev(shots)
    d_.tap = lambda x, y, why: d_.sent.append(why)
    return FC.Care("ipad", tempfile.mkdtemp(dir=TMP), d_, SAY), d_


c, d = care_ipad([i_home, i_home, i_box])
c.run("shot")
e1 = err(c, f"tap {c.token} {tab_['x']:.3f} {tab_['y']:.3f} 怪物 進怪物箱")
e2 = err(c, f"tap {c.token} 0.13 0.38 - 第一隻")
check("iPad 新版：主選單點「怪物」→ 直接在怪物箱點怪物，兩下都送出", (e1, e2, len(d.sent)) == ("", "", 2), (e1, e2, d.sent))
c, d = care_ipad([i_box])
c.run("shot")
check("iPad 新版怪物箱：可以捲清單", err(c, f"drag {c.token} 0.5 0.75 0.5 0.45 捲") == "" and len(d.sent) == 1, LOG[-2:])
c, d = care_ipad([i_box, i_menu])
c.run("shot")
e1 = err(c, f"tap {c.token} 0.13 0.38 - 第一隻")
check("iPad 新版：送出前跳出 MENU 視窗 → 不點", e1 and not d.sent, e1)
twinkle = i_team[1].copy()
twinkle.paste((250, 240, 120), (300, 500, 312, 512))          # 改過：背景有小地方在閃
c, d = care_ipad([i_team, (i_team[0], twinkle), i_box])
c.run("shot")
e1 = err(c, f"tap {c.token} 0.1566 0.222 育成 切回育成")
check("iPad 編組頁：可以點上面的「育成」切回去（只是分頁，不用細比）", e1 == "" and len(d.sent) == 1, e1)
c, d = care_ipad([i_team])
c.run("shot")
e1 = err(c, f"tap! {c.token} 0.5 0.8 重置 x")
check("iPad 編組頁：「重置」不點", e1 and not d.sent, e1)
c, d = care_ipad([i_menu])
c.run("shot")
e1, tk2 = err(c, f"tap! {c.token} 0.13 0.38 - 第一隻"), err(c, "shot")
e2 = err(c, f"drag {c.token} 0.5 0.75 0.5 0.45 捲")
check("iPad 新版 MENU 視窗開著：不點、不滑", "不能點" in e1 and "不能滑" in e2 and not d.sent, (e1, e2))
DL.care_clear("ipad")


# 直放 iPad 的整張截圖走真的裝置層（換成橫放規格 → 辨識）和 Care.grab（照 dev.rect 裁圖）：裁出來的位置要對得上，才看得出模式
class Shot:
    def get_screenshot_image(self):
        im = Image.open(os.path.join(FX, "ui_1222", "ipad_box_list_portrait.jpg"))
        im.load()
        return im


import threading  # noqa: E402
rd = object.__new__(FC.D.IphoneUseDevice)
FC.D.Device.__init__(rd, "ipad", lambda m: None)
rd.c, rd.lock = Shot(), threading.Lock()
c = FC.Care("ipad", tempfile.mkdtemp(dir=TMP), rd, SAY)
s_ = c.grab()
check("iPad 直放整張圖：走裝置層和 grab 之後，看得出育成模式、認得副帳、可以點怪物",
      mode_of((s_["items"], s_["img"])) == "育成" and c.seen_owner and all(IP(s_["items"], x, y, "-", "育成") == "" for x, y in IPAD_CARDS),
      (s_["img"].size, mode_of((s_["items"], s_["img"])), c.seen_owner, [IP(s_["items"], x, y, "-", "育成") for x, y in IPAD_CARDS]))

c, d = care([(home, P0)])
r = serve(c, {1: b"shot\xe4\xb8"}, {2: "shot\nshot\n"}, {3: ""}, {4: "fuse\n"}, {5: "tap #1 x y OK z\n"}, {6: "shot\n"}, {7: "quit\n"})
check("壞掉的指令檔只記失敗、後面照常、最後正常結束", r == "結束" and sum("失敗" in m for m in LOG) == 5 and not d.sent, (r, LOG))
c, d = care([(menu, P0)])
r = serve(c, {1: "shot\n", 2: "tap #1 0.5 0.58 怪物箱．育成 a\n", 3: "tap #2 0.5 0.58 怪物箱．育成 b\n"})
check("先排好 3 個指令：全部不執行", r == "還在等" and not d.sent and c.n == 0 and any("全部不執行" in m for m in LOG), LOG)
c, d = care([(menu, P0)])
r = serve(c, {2: "shot\n"})
check("跳號：不執行", r == "還在等" and c.n == 0)
c, d = care([(menu, P0)])
_v = c.view


def slip(tag):                                   # 截圖時有人把下一個指令先寫好
    _v(tag)
    if tag == "shot":
        with open(os.path.join(c.out, "cmd_2.txt"), "w") as f:
            f.write(f"tap {c.token} 0.5 0.58 怪物箱．育成 x\n")


c.view = slip
r = serve(c, {1: "shot\n"}, {3: lambda c_: "tap #12345678 0.5 0.58 怪物箱．育成 x\n"})
check("執行途中多出來的指令不執行，那張截圖也作廢", r == "還在等" and not d.sent and any("執行途中" in m for m in LOG), LOG)
c, d = care([(menu, P0)])
r = serve(c, {1: "shot\n"}, {2: lambda c_: f"tap {c_.token} 0.5 0.58 怪物箱．育成 x\n"})
check("一次一個、看過再送：點得出去", r == "還在等" and len(d.sent) == 1, LOG)
toks = set()
for _ in range(20):
    c.run("shot")
    toks.add(c.token)
check("編號每次都不同", len(toks) == 20)

print(f"\n{'全部通過' if not FAILS else '失敗 ' + str(len(FAILS)) + ' 項：' + '、'.join(FAILS)}")
sys.exit(1 if FAILS else 0)
