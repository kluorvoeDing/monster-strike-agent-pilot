"""
小帳整理工具（msctl/box_care.py）的離線測試：真實畫面（2026-11-30 iPhone 7 的 A28）＋手動做的確認框＋假的手機，不連真的手機。
2026-11-30 審查重現的 4 項：確認框放行花寶珠／出售、用滑動繞過點擊限制、當掉重開忘記還沒存回、當掉後別的腳本接手。

  python3 tools/test_box_care.py
"""
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MSCTL = os.path.join(os.path.dirname(os.path.dirname(ROOT)), "msctl")
TMP = tempfile.mkdtemp()
os.environ["MS_LOCK_DIR"] = os.path.join(TMP, "locks")
sys.path.insert(0, MSCTL)
import box_care as B  # noqa: E402
import devlock as L  # noqa: E402

FAILS = []
B.say = lambda m: None
B.time.sleep = lambda s: None


def check(name, ok, info=""):
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f" -> {info}"))
    if not ok:
        FAILS.append(name)


def load(n):
    with open(os.path.join(ROOT, "tools", "fixtures", "box", f"iphone7_{n}.vision.json"), encoding="utf-8") as f:
        return json.load(f)


def T(text, x, y):
    return {"text": text, "x": x, "y": y, "w": 0.1, "h": 0.02, "conf": 1.0}


def why(items, x, y, force=False):
    return B.refuse(items, x / 375, y / 667, force)


# ---------- 真實畫面 ----------
for n, x, y, what in (("home", 94, 637, "怪物分頁"), ("monster_menu", 187, 391, "怪物箱．育成"), ("box_beast_info", 298, 578, "獸神化情報的關閉"),
                      ("box_list", 49, 249, "第一隻"), ("enhance_luck", 301, 311, "運氣"),
                      ("level_full", 257, 437, "進化／神化"), ("evolve_all", 32, 640, "主選單分頁")):
    check(f"真實 {n}：可以點「{what}」", why(load(n), x, y) == "", why(load(n), x, y))
for n, x, y, what in (("home", 155, 637, "商店分頁"), ("home", 218, 637, "轉蛋分頁"), ("home", 280, 637, "好友分頁"),
                      ("monster_menu", 187, 218, "綜合交換所"), ("box_beast_info", 75, 578, "獸神化")):
    for force in (False, True):
        check(f"真實 {n}：不點「{what}」（{'tap!' if force else 'tap'}）", why(load(n), x, y, force) != "")

# 「一鍵育成開始」（消耗素材進化）：預設擋（2026-12-22：新版點怪物就可能直接開進化頁）；使用者要求進化時才用 MS_BOX_EVOLVE=1 開
for env, want in ((None, False), ("0", False), ("yes", False), ("1", True)):
    os.environ.pop("MS_BOX_EVOLVE", None)
    if env is not None:
        os.environ["MS_BOX_EVOLVE"] = env
    got = [why(load("evolve_all"), 187, 545, f) == "" for f in (False, True)]
    check(f"真實 evolve_all：MS_BOX_EVOLVE={env} → 「一鍵育成開始」{'可以點' if want else '不能點'}", got == [want, want], got)
os.environ.pop("MS_BOX_EVOLVE", None)
noread = [i for i in load("evolve_all") if "一鍵育成開始" not in i["text"]]          # 改過：按鈕漏讀
check("手動：進化頁的按鈕漏讀，那一帶也不點；上面的素材照舊可以碰", why(noread, 187, 545, True) != "" and why(noread, 187, 350) == "")
check("真實 level_full：「進化／神化」不受影響", why(load("level_full"), 257, 437) == "")

# 怪物詳細頁的返回鍵在最上方（y≈0.075）：只有這一頁的左上角可以點
check("真實 detail：看過後可以點左上角「返回」", why(load("detail"), 30, 50, True) == "", why(load("detail"), 30, 50, True))
check("真實 detail：沒看過（tap）不點", why(load("detail"), 30, 50) != "")
for n, x, y, what in (("detail", 187, 50, "最上方中間"), ("detail", 342, 54, "最上方右邊"), ("detail", 30, 20, "狀態列"), ("home", 30, 50, "主選單左上角"),
                      ("home", 342, 54, "寶珠＋"), ("box_list", 30, 50, "怪物箱左上角"), ("auto_fuse", 30, 50, "視窗後面的返回"),
                      ("evolve_confirm", 30, 50, "確認框後面")):
    check(f"真實 {n}：不點「{what}」", why(load(n), x, y, True) != "")
check("真實 evolve_confirm：可以點「否」", why(load("evolve_confirm"), 302, 578) == "", why(load("evolve_confirm"), 302, 578))
check("手動：詳細頁上有禁字的確認框，不點返回", why(load("detail") + [T("確定要出售嗎？", 0.5, 0.4)], 30, 50, True) != "")

# ---------- 手動做的確認框（不是真實畫面） ----------
TABS = [T("主選單", 0.086, 0.985), T("怪物", 0.25, 0.985), T("商店", 0.42, 0.985)]
HEAD = [T("A28", 0.08, 0.09), T("234", 0.85, 0.08), T("階級", 0.5, 0.09)]
for msg in ("要消耗5個寶珠擴充怪物箱嗎？", "不足的素材將以寶珠3個補足", "確定要出售嗎？", "要賣掉選擇的怪物嗎？", "確定要進行獸神化嗎？"):
    for tabs in (TABS, []):
        for yes, no in (("是", "否"), ("OK", "取消"), ("決定", "關閉")):
            dlg = HEAD + tabs + [T(msg, 0.5, 0.40), T(yes, 0.70, 0.65), T(no, 0.30, 0.65)]
            for force in (False, True):
                check(f"手動：「{msg}」不點「{yes}」（{'有' if tabs else '沒有'}分頁列、{'tap!' if force else 'tap'}）", why(dlg, 0.70 * 375, 0.65 * 667, force) != "")
            check(f"手動：「{msg}」可以看過後點「{no}」（{'有' if tabs else '沒有'}分頁列）",
                  why(dlg, 0.30 * 375, 0.65 * 667, True) == "" or B.C.classify(dlg) in B.NO_TAP, why(dlg, 0.30 * 375, 0.65 * 667, True))
# 2026-11-30 複查：按鈕多讀句點或整個漏讀時，靠說明裡的詢問字樣擋（說明拆成兩行也要擋）
for msg in (["確定要出售嗎？"], ["要賣掉選擇的怪物嗎？"], ["確定要擴充怪物箱嗎？"], ["確定要進行獸神化嗎？"],
            ["要將選擇的怪物出售", "嗎？"], ["是否要使用", "擴充怪物箱"]):
    for btn in (["OK."], ["是.", "否."], [], ["OK。", "取消."]):
        dlg = HEAD + TABS + [T(m, 0.5, 0.36 + 0.04 * k) for k, m in enumerate(msg)] + [T(b, 0.70 - 0.40 * k, 0.65) for k, b in enumerate(btn)]
        for force in (False, True):
            check(f"手動：「{'／'.join(msg)}」按鈕讀成 {btn}，不點右邊（{'tap!' if force else 'tap'}）", why(dlg, 0.70 * 375, 0.65 * 667, force) != "")
        if len(btn) == 2:
            check(f"手動：「{'／'.join(msg)}」看過後可以點「{btn[1]}」", why(dlg, 0.30 * 375, 0.65 * 667, True) == "", why(dlg, 0.30 * 375, 0.65 * 667, True))
check("手動：「OK.」也算確認按鈕（沒有詢問字樣）", why(HEAD + TABS + [T("出售選擇的怪物", 0.5, 0.4), T("OK.", 0.7, 0.65)], 0.7 * 375, 0.65 * 667, True) != "")
check("手動：沒有按鈕文字，但內容有「寶珠」也不點", why(HEAD + TABS + [T("使用寶珠補足", 0.5, 0.3)], 187, 500, True) != "")
check("手動：「寶珠」拆成兩行也不點", why(HEAD + TABS + [T("不足的素材將使用寶", 0.5, 0.3), T("珠3個補足", 0.5, 0.34)], 187, 500, True) != "")
_mrg = HEAD + TABS + [T("確定要進行合成嗎？", 0.5, 0.4), T("OK", 0.7, 0.65), T("取消", 0.3, 0.65)]
check("手動：一般合成確認（只花金幣）也只能點「取消」", why(_mrg, 0.3 * 375, 0.65 * 667, True) == "" and all(why(_mrg, 0.7 * 375, 0.65 * 667, f) for f in (False, True)))
check("空白畫面不點（tap! 也不行）", all(why([], 187, 300, f) for f in (False, True)))
check("底部分頁列讀不到「主選單」「怪物」就不點", why(HEAD + [T("出售", 0.25, 0.95), T("怪物箱", 0.3, 0.2)], 94, 637, True) != "")
check("點在「怪物」和「主選單」中間也不點", why(load("home"), 63, 637) != "")


# ---------- 2026-12-22 新版（33.2.0）怪物箱：「育成／編組／出售／MENU」「關閉」常駐在畫面上 ----------
# 真圖：ui_1222（iPhone 8 整張；ipad_*_cropped 是直放 iPad 裁出遊戲直條、文字也換算成遊戲座標）、xs_1216
from PIL import Image  # noqa: E402

FX = os.path.join(ROOT, "tools", "fixtures")


def real(n):
    """真圖＋文字 → (文字, 圖)。"""
    with open(os.path.join(FX, n + ".vision.json"), encoding="utf-8") as f:
        return json.load(f), Image.open(os.path.join(FX, n + ".jpg")).convert("RGB")


def at(items, x, y, mode, force=False):
    return B.refuse(items, x, y, force, mode)


SELL, CLOSE_W = "出售", "關閉"
LISTS = ("ui_1222/iphone8_box_list", "ui_1222/ipad_box_list_cropped", "xs_1216/box_list", "xs_1216/box_list_scrolled")
CARDS = ((0.13, 0.41), (0.50, 0.614), (0.70, 0.65), (0.86, 0.55))
for n in LISTS:
    it, im = real(n)
    mode = B.box_mode(im, it)
    check(f"真實新版 {n}：看得出是「育成」模式", mode == "育成", mode)
    check(f"真實新版 {n}：怪物可以點", all(at(it, x, y, mode) == "" for x, y in CARDS), [at(it, x, y, mode) for x, y in CARDS])
    check(f"真實新版 {n}：沒有圖（不知道模式）就不能點", all(at(it, x, y, m, f) for x, y in CARDS for m in ("", None, "編組", "出售") for f in (False, True))
          and all(B.refuse(it, x, y, True) for x, y in CARDS))
    row = {t: next(i for i in it if B.word(i["text"]) == t) for t in ("育成", "編組", SELL)}
    pts = [(row[SELL]["x"] + dx, row[SELL]["y"] + dy) for dx in (-0.2, -0.05, 0, 0.05, 0.2) for dy in (-0.03, 0, 0.02)]
    check(f"真實新版 {n}：「出售」附近不能點（tap! 也不行）", all(at(it, x, y, mode, f) for x, y in pts for f in (False, True)))
    check(f"真實新版 {n}：上面那一排（編組會改隊伍、MENU）也不能點", all(at(it, x, row[SELL]["y"], mode, True) for x in (0.156, 0.409, 0.869)))
    tab = {t: next(i for i in it if B.word(i["text"]) == t and i["y"] > 0.92) for t in ("主選單", "怪物", "商店", "轉蛋")}
    if tab["主選單"]["y"] > 0.95:      # XS 的分頁列比較高：用 B.use("iphonexs") 換成 XS 的位置再測（下面 iPhone XS 那一段）
        check(f"真實新版 {n}：底部照舊只准主選單、怪物", [at(it, i["x"], 0.96, mode) == "" for i in tab.values()] == [True, True, False, False])
    # 手動加的對話框（不是真實畫面；真的跳出來時背景會變暗，box_mode 會先擋，這裡測「顏色沒變」也擋得住）
    for msg in ("確定要出售嗎？", "要賣掉選擇的怪物嗎？", "不足的素材將以寶珠3個補足", "要擴充怪物箱嗎？", "選擇的怪物", "出售選擇的怪物"):
        for btn in (("是", "否"), ("OK", "取消"), ("決定", "關閉"), ("確認", ""), ("出售", "取消")):
            dlg = it + [T(msg, 0.5, 0.40)] + [T(b, x, 0.65) for b, x in zip(btn, (0.70, 0.30)) if b]
            hit = [f for f in (False, True) if not at(dlg, 0.70, 0.65, mode, f) or not at(dlg, 0.5, 0.5, mode, f)]
            check(f"手動 {n}＋「{msg}」{btn}：右邊按鈕、怪物都不能點", not hit, hit)
    for msg in ("確定要出售嗎？", "要賣掉選擇的怪物嗎？", "使用寶珠3個補足", "出售選擇的怪物", "擴充怪物箱"):
        check(f"手動 {n}＋「{msg}」按鈕漏讀：不能點", all(at(it + [T(msg, 0.5, 0.40)], x, y, mode, f) for x, y in CARDS for f in (False, True)))
    for t in ("是", "OK", "確定", "確認", "決定", "取消", "否"):
        check(f"手動 {n}＋只多一個「{t}」：不豁免", all(at(it + [T(t, 0.70, 0.65)], x, y, mode, True) for x, y in ((0.13, 0.41), (0.86, 0.55))))
    for t, x, y in ((SELL, 0.70, 0.65), (CLOSE_W, 0.30, 0.65), ("編組", 0.5, 0.6), ("育成", 0.5, 0.6)):
        check(f"手動 {n}＋第二個「{t}」：不豁免", all(at(it + [T(t, x, y)], cx, cy, mode, True) for cx, cy in ((0.13, 0.41), (0.86, 0.55))))
    for t in ("怪物箱", "用怪物名稱搜尋", "編組", SELL):
        less = [i for i in it if B.word(i["text"]) != t]
        m = B.box_mode(im, less)          # 按鈕少讀一顆：模式本來就看不出來
        check(f"手動 {n} 少了「{t}」：不豁免、怪物不能點", not B.resident(less, "育成") and bool(at(less, 0.13, 0.41, m, True)), at(less, 0.13, 0.41, m, True))
    for t, dx, dy in ((SELL, 0, 0.02), (SELL, 0.05, 0), ("編組", 0, -0.02), (CLOSE_W, 0, 0.03), (CLOSE_W, -0.3, 0)):
        moved = [dict(i, x=i["x"] + dx, y=i["y"] + dy) if B.word(i["text"]) == t else i for i in it]
        check(f"手動 {n}「{t}」不在原位（{dx:+}, {dy:+}）：不豁免", bool(at(moved, 0.13, 0.41, mode, True)))
    # 搜尋列收起來（沒有「關閉」）：看得出育成模式才能點；出售模式、看不出來都不能點（以前沒有確認字就放行）
    shut = [i for i in it if B.word(i["text"]) not in (CLOSE_W, "用怪物名稱搜尋", "怪物名稱")]
    check(f"手動 {n} 搜尋列收起來：育成模式可以點、出售模式或看不出來不能點",
          at(shut, 0.13, 0.41, mode) == "" and all(at(shut, 0.13, 0.41, m, True) for m in ("", "編組", "出售")))

    # 模式看按鈕底色（絕對範圍，三顆都要符合）
    def paint(sel):
        px = im.copy()
        for t, i in row.items():
            c = {True: (46, 100, 210), False: (20, 55, 134), None: (8, 39, 85)}[None if sel is None else t in sel]
            w, h = px.size
            px.paste(c, (int((i["x"] - 0.11) * w), int((i["y"] - 0.02) * h), int((i["x"] - 0.05) * w), int((i["y"] + 0.02) * h)))
        return px
    got = [B.box_mode(paint(s), it) for s in (("編組",), (SELL,), (), ("育成", SELL), None)]
    check(f"手動改色 {n}：編組／出售模式認得出來；都沒選、選兩個、整排變暗都回空字串", got == ["編組", "出售", "", "", ""], got)
    check(f"手動 {n}：對話框背景變暗（半透明黑）→ 看不出模式", B.box_mode(Image.blend(im, Image.new("RGB", im.size), 0.5), it) == "")
    check(f"{n}：沒有圖、少一顆按鈕 → 看不出模式", B.box_mode(None, it) == "" and B.box_mode(im, [i for i in it if B.word(i["text"]) != "編組"]) == "")

for n in ("ui_1222/iphone8_box_menu", "ui_1222/ipad_box_menu_cropped"):            # MENU 視窗：文字條件全部符合，只有整體變暗
    it, im = real(n)
    mode = B.box_mode(im, it)
    check(f"真實 {n}：搜尋列「關閉」條件還是成立（所以一定要靠底色擋）", B.search_close(it) is not None and len(B.resident(it, "育成")) == 2)
    pts = [(i["x"], i["y"]) for i in it if 0.35 < i["y"] < 0.90] + [(0.13, 0.41), (0.5, 0.655), (0.409, 0.25), (0.665, 0.25), (0.156, 0.25)]
    check(f"真實 {n}：看不出模式、裡面和後面都不能點", mode == "" and all(at(it, x, y, mode, f) for f in (False, True) for x, y in pts),
          (mode, [(x, y) for x, y in pts if not at(it, x, y, mode, True)]))
    marks = ("育成", "編組", SELL, "MENU", "怪物箱")
    for keep in marks[:4]:                # 改過：變暗後文字漏讀，那一排只剩一個字、標題也沒讀到
        less = [i for i in it if not any(B.word(i["text"]).startswith(t) for t in marks if t != keep)]
        bad = [(x, y) for x, y in pts if not at(less, x, y, B.box_mode(im, less), True)]
        check(f"手動 {n} 上面那排只讀到「{keep}」：還是都不能點", not bad, bad[:4])
    c = B.search_close(it)
    check(f"真實 {n}：後面變暗的「關閉」也不點", all(at(it, c["x"], c["y"], mode, f) for f in (False, True)))
for n in ("ui_1222/iphone8_box_list", "ui_1222/ipad_box_list_cropped"):
    it, im = real(n)
    c = B.search_close(it)
    check(f"真實 {n}：看得出育成模式時，搜尋列的「關閉」可以點（收起搜尋列）", at(it, c["x"], c["y"], B.box_mode(im, it)) == "")
for n in ("ui_1222/iphone8_team_edit", "ui_1222/ipad_team_edit_cropped"):          # 「編組」模式：右下還有另一顆「育成」
    it, im = real(n)
    mode = B.box_mode(im, it)
    check(f"真實 {n}：模式是「編組」、不豁免", mode == "編組" and not B.resident(it, mode) and not B.resident(it, "育成"), mode)
    grow = B.mode_row(it)["育成"]
    for m in (mode, ""):
        check(f"真實 {n}（模式 {m or '看不出來'}）：可以點上面的「育成」切回去、底部的主選單和怪物",
              at(it, grow["x"], grow["y"], m) == "" and at(it, 0.087, 0.96, m) == "" and at(it, 0.252, 0.96, m) == "", at(it, grow["x"], grow["y"], m))
        open_ = [(round(x, 3), round(y, 3)) for f in (False, True) for x, y in [(i["x"], i["y"]) for i in it if B.TOP_Y <= i["y"] < B.TAB_Y] + [
            (gx / 20, gy / 40) for gx in range(1, 20) for gy in range(5, 37)] if not at(it, x, y, m, f) and not (abs(x - grow["x"]) < 0.08 and abs(y - grow["y"]) < 0.02)]
        check(f"真實 {n}（模式 {m or '看不出來'}）：其他全部不能點（重置、一次編組、換角色、右下的育成…）", not open_, open_[:5])
    dlg = it + [T("要重置隊伍嗎？", 0.5, 0.45), T("是", 0.3, 0.6), T("否", 0.7, 0.6)]
    check(f"手動 {n}＋確認框：只能點「否」", at(dlg, 0.7, 0.6, mode, True) == "" and all(at(dlg, x, y, mode, True) for x, y in ((0.3, 0.6), (grow["x"], grow["y"]))))
it, im = real("ui_1222/iphone8_evolve")
check("真實 iPhone 8 新版進化頁：「一鍵育成開始」不能點，返回、切到強化可以", all(at(it, x, y, "", f) for x, y in ((0.493, 0.865), (0.35, 0.86), (0.6, 0.87)) for f in (False, True))
      and at(it, 0.08, 0.183, "") == "" and at(it, 0.259, 0.248, "") == "")
it, im = real("ui_1222/iphone8_detail")
check("真實 iPhone 8 新版詳細頁：看過後可以按左上角返回", at(it, 0.08, 0.075, "", True) == "" and at(it, 0.5, 0.075, "", True) != "")
for n in ("ui_1222/iphone8_enhance_loading", "ui_1222/ipad_enhance_cropped", "xs_1216/box_enhance", "xs_1216/box_filter_panel", "xs_1216/box_beast_info",
          "xs_1216/box_detail", "xs_1216/box_evolve_confirm", "xs_1216/box_evolve_after_no", "xs_1216/box_evolve_all"):
    it, im = real(n)
    check(f"真實 {n}：不是怪物箱清單，沒有豁免", B.box_mode(im, it) == "" and not B.resident(it, "育成"))
for n in ("home", "monster_menu", "box_beast_info", "box_list", "enhance_luck", "level_full", "evolve_all", "evolve_confirm", "detail", "auto_fuse"):
    it = load(n)
    diff = [(x, y, f) for x in (0.08, 0.25, 0.5, 0.75, 0.92) for y in [k / 25 for k in range(26)] for f in (False, True)
            if B.refuse(it, x, y, f) != B.refuse(it, x, y, f, "育成")]
    check(f"舊版 {n}：給不給模式都一樣（豁免只看新版那一頁）", not diff, diff[:3])
it, im = real("ui_1222/ipad_enhance_cropped")             # 強化頁分類改叫 enhance：整理工具照舊可以點（人看過截圖才送）
check("真實 iPad 強化頁：分類是 enhance，整理工具照舊可以點「運氣」「重置」",
      B.C.classify(it) == "enhance" and at(it, 0.81, 0.40, "") == "" and at(it, 0.244, 0.846, "") == "", (B.C.classify(it), at(it, 0.81, 0.40, "")))


# ---------- iPhone XS 的位置（LAYOUTS["iphonexs"]；真圖 xs_1216）----------
_def = {k: getattr(B, k) for k in ("W", "H", "TOP_Y", "TAB_Y", "TAB_LABEL_Y", "BACK_Y")}
B.use("iphone8")
check("use(iphone8)：位置維持預設", _def == {k: getattr(B, k) for k in _def} == dict(W=375, H=667, TOP_Y=0.12, TAB_Y=0.915, TAB_LABEL_Y=0.95, BACK_Y=(0.055, 0.095)), _def)
import msctl as _M  # noqa: E402
check("位置表的螢幕大小＝msctl 的點座標單位（兩台都是）",
      _M.PHONES["iphonexs"]["points"] == (B.LAYOUTS["iphonexs"]["W"], B.LAYOUTS["iphonexs"]["H"]) and _M.PHONES["iphone8"].get("points", (375, 667)) == (B.W, B.H))
B.use("iphonexs")
try:
    def xs(n, x, y, force=False):
        it, im = real("xs_1216/" + n)
        return B.refuse(it, x / B.W, y / B.H, force, B.box_mode(im, it))

    for n in ("home_tabs", "main_menu", "box_list", "box_list_scrolled", "box_enhance", "box_evolve_all", "box_beast_info"):
        got = [xs(n, x, 738) == "" for x in (32, 95, 157, 218, 280, 343)]
        check(f"XS {n}：底部只准主選單、怪物（點圖示 y 738）", got == [True, True, False, False, False, False], got)
        check(f"XS {n}：最上面的寶珠＋、資源列不能點（tap! 也不行）", all(xs(n, x, y, f) for x, y in ((342, 82), (318, 105), (187, 90)) for f in (False, True)))
    check("XS 怪物箱（育成模式）：第一隻、第二隻可以點；上面那一排（編組、出售、MENU）不行",
          xs("box_list", 50, 300) == xs("box_list", 118, 300) == "" and all(xs("box_list", x, 194, f) for x in (154, 250, 326) for f in (False, True)))
    it, im = real("xs_1216/box_list")
    check("XS 怪物箱：看不出模式就不能點", all(B.refuse(it, 50 / 375, 300 / 812, f, m) for f in (False, True) for m in ("", "編組", "出售")))
    check("XS 獸神化情報：只能點「關閉」", xs("box_beast_info", 298, 681) == "" and all(xs("box_beast_info", x, y, True) for x, y in ((75, 681), (187, 500), (50, 300))))
    check("XS 進化頁：「一鍵育成開始」預設不能點；返回、切強化可以", all(xs(n, 185, 636, f) for n in ("box_evolve_all", "box_evolve_after_no") for f in (False, True))
          and xs("box_evolve_all", 30, 149) == xs("box_evolve_all", 97, 193) == "")
    check("XS 強化頁：運氣可以點（人看過截圖才送）", xs("box_enhance", 306, 323) == "", xs("box_enhance", 306, 323))
    check("XS 詳細頁：看過後可以按左上角返回；沒看過、狀態列、上方中間不行", xs("box_detail", 30, 77, True) == "" and all(
        (xs("box_detail", 30, 77), xs("box_detail", 30, 30, True), xs("box_detail", 187, 77, True), xs("box_detail", 355, 80, True))))
    for n in ("box_list", "box_enhance", "home_tabs"):
        check(f"XS {n}：詳細頁以外的左上角不能點", bool(xs(n, 30, 77, True)))
    # 手動加的確認框（不是真實畫面）
    for msg in ("確定要出售嗎？", "不足的素材將以寶珠3個補足", "要擴充怪物箱嗎？", "確定要進行獸神化嗎？"):
        it, im = real("xs_1216/box_enhance")
        dlg = it + [T(msg, 0.5, 0.40), T("是", 0.192, 0.839), T("否", 0.805, 0.839)]
        check(f"手動 XS＋「{msg}」：只能點「否」", at(dlg, 0.805, 0.839, "", True) == "" and all(at(dlg, x, y, "", f) for x, y in ((0.192, 0.839), (0.5, 0.6)) for f in (False, True)))
finally:
    globals_ = vars(B)
    globals_.update(_def)
check("測完換回 iPhone 8 的位置", _def == {k: getattr(B, k) for k in _def})


class _Grab:
    host, udid, grab_shot = "iphonexs", "x", True

    def shot(self, png):
        real("xs_1216/box_list")[1].save(png)


_sub, _ocr, B.OUT = B.subprocess, B.vision_ocr, TMP
B.subprocess = type("S", (), {"run": staticmethod(lambda *a, **k: (_ for _ in ()).throw(RuntimeError("XS 不能用 idevicescreenshot")))})
B.vision_ocr = lambda png: real("xs_1216/box_list")[0]
_it = B.look(_Grab(), "x")
check("XS 截圖走手機上的 grab（p.shot），看得出「育成」模式", B.shot_mode(_it) == "育成")
B.subprocess, B.vision_ocr = _sub, _ocr


# ---------- 確認框只准點「否／取消／關閉」；「開始強化」一律不點（2026-12-22 審查：進化確認的「是」會放行） ----------
def openings(items, mode=""):
    """整個畫面掃一遍，回傳可以點的點（tap、tap! 都算）。"""
    pts = [(gx / 10, gy / 24) for gx in range(1, 10) for gy in range(1, 24)] + [(i["x"], i["y"]) for i in items]
    real_classify, scr = B.C.classify, B.C.classify(items)
    B.C.classify = lambda _: scr          # 同一張只分類一次（快很多）
    try:
        return sorted({(round(x, 3), round(y, 3)) for x, y in pts for f in (False, True) if not B.refuse(items, x, y, f, mode)})
    finally:
        B.C.classify = real_classify


def only_no(items, no, mode=""):
    """可以點的點全部貼在「否」的文字上，而且「否」本身點得到。"""
    op = openings(items, mode)
    return (round(no["x"], 3), round(no["y"], 3)) in op and all(abs(x - no["x"]) <= no["w"] / 2 + 0.021 and abs(y - no["y"]) <= no["h"] / 2 + 0.011 for x, y in op)


def host_pos(host):
    vars(B).update(_def)
    B.use(host)


def texts(n):
    with open(os.path.join(FX, n + ".vision.json"), encoding="utf-8") as f:
        return json.load(f)


def with_env(fn):
    for env in (None, "1"):
        os.environ.pop("MS_BOX_EVOLVE", None)
        if env:
            os.environ["MS_BOX_EVOLVE"] = env
        fn(f"MS_BOX_EVOLVE={env}")
    os.environ.pop("MS_BOX_EVOLVE", None)


def confirm_case(host, n):
    host_pos(host)
    it = texts(n)
    no, yes = (next(i for i in it if B.word(i["text"]) == t) for t in ("否", "是"))
    cut = lambda *ts: [i for i in it if B.word(i["text"]) not in ts]

    def run(env):
        tag = f"{host} 真實「進化確認」（{env}）"
        check(f"{tag}：「是」、底部分頁、清單、返回都不能點，只剩「否」", only_no(it, no) and only_no(it, no, "育成"), openings(it)[:6])
        for drop in (("否",), ("否", "是"), ("否", "進化確認"), ("否", "是", "進化確認"), ("否", "確定嗎", "是")):
            check(f"手動 {tag}漏讀{drop}：全部不能點", not openings(cut(*drop)), openings(cut(*drop))[:4])
        for drop in (("是",), ("進化確認",), ("進化確認", "確定嗎"), ("是", "確定嗎", "進化確認")):
            check(f"手動 {tag}漏讀{drop}：只剩「否」", only_no(cut(*drop), no), openings(cut(*drop))[:4])
        # 滑動：看得到「否」、起點終點都離按鈕夠遠才可以（捲到底看完素材）；同一點用點的不行
        check(f"{tag}：清單中間可以滑、不能點", B.refuse(it, 0.5, 0.5, False, "", drag=(0.5, 0.38)) == "" and bool(B.refuse(it, 0.5, 0.5, True)))
        check(f"{tag}：從按鈕旁邊滑、滑到按鈕上都不行", all(B.refuse(it, x, y0, False, "", drag=(x, y1)) for x in (yes["x"], 0.5, no["x"])
                                                   for y0, y1 in ((yes["y"], 0.6), (yes["y"] - 0.03, 0.6), (0.6, yes["y"]))))
        check(f"手動 {tag}漏讀「否」：不能滑", bool(B.refuse(cut("否"), 0.5, 0.5, False, "", drag=(0.5, 0.38))))
    with_env(run)
    ty = B.TAB_LABEL_Y + 0.02
    base = [T("A28", 0.08, 0.09), T("主選單", 0.086, ty), T("怪物", 0.25, ty)]
    for msg in ("強化確認", "出售確認", "獸神化確認", "確定要進行強化嗎？", "要擴充怪物箱嗎？", "確定要出售嗎？", "選擇的怪物"):
        for yes_t, no_t in (("是", "否"), ("OK", "取消"), ("確定", "取消"), ("決定", "關閉"), ("OK.", "取消.")):
            dlg = base + [T(msg, 0.5, 0.30), T(yes_t, 0.25, 0.70), T(no_t, 0.75, 0.70)]
            check(f"手動 {host}「{msg}」{yes_t}／{no_t}：只剩「{no_t}」", only_no(dlg, dlg[-1]), openings(dlg)[:4])
            if msg != "選擇的怪物":
                check(f"手動 {host}「{msg}」漏讀「{no_t}」：全部不能點", not openings(dlg[:-1]), openings(dlg[:-1])[:4])


def start_case(host, n):
    host_pos(host)
    it = texts(n)
    go = next(i for i in it if i["text"].startswith("開") and i["x"] > 0.6 and i["y"] > 0.7)      # 有一張讀成「開姶強化」
    spots = [(go["x"] + dx, go["y"] + dy) for dx in (-0.22, -0.1, 0, 0.1, 0.2) for dy in (-0.02, 0, 0.02)]

    def run(env):
        for items, what in ((it, ""), ([i for i in it if i is not go], "、按鈕漏讀")):
            bad = [(x, y) for x, y in spots for f in (False, True) if not B.refuse(items, x, y, f)]
            check(f"真實 {n}{what}（{env}）：「{go['text']}」一律不能點", not bad, bad[:4])
    with_env(run)


for _h, _n in (("iphone8", "box/iphone7_evolve_confirm"), ("iphonexs", "xs_1216/box_evolve_confirm")):
    confirm_case(_h, _n)
for _h, _n in (("iphone8", "box/iphone7_enhance_luck"), ("iphone8", "box/iphone7_level_full"), ("iphone8", "ui_1222/iphone8_enhance_loading"),
               ("iphone8", "ui_1222/ipad_enhance_cropped"), ("iphonexs", "xs_1216/box_enhance"), ("iphonexs", "xs_1222/box_enhance_misread")):
    start_case(_h, _n)
host_pos("iphonexs")
_it = texts("xs_1222/box_evolve_confirm_bottom")          # 2026-12-22 實機：確認框捲到底（問句捲出畫面，只剩標題）
check("XS 真實「進化確認」捲到底：只剩「否」", only_no(_it, next(i for i in _it if B.word(i["text"]) == "否")), openings(_it)[:4])
vars(B).update(_def)

# ---------- 假的手機 ----------
class Phone:
    KEPT_MAX_S = 3 * 3600

    def __init__(self, host, data="v0", fold="v0", acc="1 羈絆主力/A28 (010160767)"):
        self.host, self.udid, self.proc, self.acc = host, "x", "P1", acc
        self.data10, self.files, self.calls = "DATA", {"DATA": data, "FOLD": fold}, []
        self.kept_file = os.path.join(TMP, f"kept_{host}.json")
        self.save = lambda: True

    def sha(self, p): return self.files["DATA" if p == "DATA" else "FOLD"]
    def game_proc(self): return self.proc
    def _state_account(self): return self.acc
    def tap(self, x, y): self.calls.append("tap")
    def swipe(self, *a): self.calls.append("swipe")
    def mark_pending(self, acc): self.calls.append("mark")

    def save_live(self, acc, proc):
        self.calls.append("save_live")
        ok = self.save()
        if ok:
            self.files["FOLD"] = self.files["DATA"]
        return ok

    def keep_open(self, acc, proc):
        self.calls.append("keep")
        return True


ACC = "1 羈絆主力/A28 (010160767)"
SCREEN = {"items": load("home")}
REAL_LOOK = B.look
B.look = lambda p, tag: SCREEN["items"]
B.M._pending_load = lambda: []


def pair(**kw):
    for h in ("iphone7", "iphone8"):
        L.care_clear(h) if hasattr(L, "care_clear") else None
    p, o = Phone("iphone7", **kw), Phone("iphone8", acc="1 羈絆主力/A01 (418615927)", data="z")
    with open(p.kept_file, "w", encoding="utf-8") as f:
        json.dump({"account": ACC, "proc": "P1", "base": "v0", "t": __import__("time").time()}, f)
    B.ST.update(acc=ACC, proc="", base="", state="乾淨")
    B.M.sync_after_saveback = lambda src, acc, log_fn=None: o.files.update(FOLD=src.files["FOLD"])
    return p, o


def raises(fn, *a):
    try:
        fn(*a)
    except Exception as e:
        return str(e) or type(e).__name__
    return ""


def other_script(code):
    """另一支程式（別的腳本）：回傳印出的字。"""
    r = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, sys.argv[1]); import devlock as L\n" + code, MSCTL],
                       capture_output=True, text=True, env=dict(os.environ))
    return r.stdout.strip() or r.stderr[-200:]


TRY = ("try:\n    L.hold_device('iphone7', {t!r}); print('拿到')\nexcept L.Busy as e:\n    print('被擋', e)\n"
       "print(L.lock_account({a!r}, {t!r}, 'iphone8'), list(L._held))")

# ---------- 滑動 ----------
for name, items, args in (("從「出售」上面滑", HEAD + TABS + [T("出售", 0.5, 0.60), T("怪物箱", 0.3, 0.2)], "187 400 187 300"),
                          ("空白畫面", [], "187 400 187 300"),
                          ("只移動 2 點（等於點一下）", load("evolve_all"), "187 330 187 328"),
                          ("橫向滑", load("evolve_all"), "100 330 250 330"),
                          ("斜著滑", load("evolve_all"), "187 360 230 260")):
    p, o = pair()
    B.start(p, o)
    SCREEN["items"] = items
    err = raises(B.do_drag, p, ["drag"] + args.split() + ["x"])
    check(f"滑動：{name}，不送出", err and not p.calls, (err, p.calls))
p, o = pair()
B.start(p, o)
SCREEN["items"] = load("evolve_all")
err = raises(B.do_drag, p, "drag 187 350 187 260 看素材".split())
check("滑動：真實的進化素材清單可以直向滑", not err and p.calls == ["swipe"], (err, p.calls))
check("滑過就算動過", B.ST["state"] == "動過", B.ST)

# ---------- 新版怪物箱：do_tap／do_drag 有把這張截圖的模式帶進去 ----------
def fake_look(n, dark=False):
    """照真的 look()：截圖存檔、辨識、分類（只把 idevicescreenshot 和辨識換掉）。"""
    it, im = real(n)

    def run(argv, **k):
        (Image.blend(im, Image.new("RGB", im.size), 0.5) if dark else im).save(argv[-1])
    B.subprocess = type("S", (), {"run": staticmethod(run)})
    B.vision_ocr = lambda png: it


B.OUT = TMP
_look, _sub, _ocr = B.look, B.subprocess, B.vision_ocr
B.look = REAL_LOOK
CARD = ["49", "276"]          # 新版第一列中央 (0.130, 0.414)：12/22 iPhone 8 實點有效
for what, cmd in (("點", ["tap", *CARD, "第一隻"]), ("滑", ["drag", "187", "500", "187", "300", "捲清單"])):
    fn = B.do_tap if cmd[0] == "tap" else B.do_drag
    p, o = pair()
    B.start(p, o)
    fake_look("ui_1222/iphone8_box_list")
    err = raises(fn, p, cmd)
    check(f"新版怪物箱（真圖）：可以{what}", not err and p.calls == [{"點": "tap", "滑": "swipe"}[what]], (err, p.calls))
    p, o = pair()
    B.start(p, o)
    fake_look("ui_1222/iphone8_box_list", dark=True)
    err = raises(fn, p, cmd)
    check(f"新版怪物箱背景變暗（有東西蓋著）：不{what}", err and not p.calls, (err, p.calls))
p, o = pair()
B.start(p, o)
fake_look("ui_1222/iphone8_box_list")
B.look(p, "x")
B.subprocess = type("S", (), {"run": staticmethod(lambda *a, **k: (_ for _ in ()).throw(RuntimeError("截圖失敗")))})
err = raises(B.do_tap, p, ["tap", *CARD, "x"])
check("這次截圖失敗：不點，也不會拿上一張圖來判斷模式", err and not p.calls and B.LAST["png"] == "", (err, p.calls, B.LAST))
B.look, B.subprocess, B.vision_ocr = _look, _sub, _ocr

# ---------- 當掉、重開 ----------
p, o = pair()
B.start(p, o)
SCREEN["items"] = load("home")
check("還沒操作：沒有標記", not L.care("iphone7"))
B.do_tap(p, ["tap", "94", "637", "怪物"])
check("操作前先寫標記（帳號、程序、base）", {k: (L.care("iphone7") or {}).get(k) for k in ("account", "proc", "base")} ==
      {"account": ACC, "proc": "P1", "base": "v0"}, L.care("iphone7"))
out = other_script(TRY.format(t="連線", a=ACC))
check("工具結束後有標記：別的腳本拿不到裝置、拿不到帳號，也沒有留著鎖", out.startswith("被擋") and out.endswith("False []"), out)
out = other_script(TRY.format(t=B.TASK, a=ACC))
check("同一個整理工具拿得到", out.startswith("拿到\nTrue"), out)
out = other_script("L.hold_device('iphone8', '連線'); print('拿到', L.lock_account('別的帳號', '連線'))")
check("標記不影響另一台裝置和別的帳號", out == "拿到 True", out)
B.ST.update(proc="", base="", state="乾淨")
B.start(p, o)
check("重開：看到標記就從「動過」開始，不能 quit", B.ST["state"] == "動過" and raises(B.can_quit), B.ST)
p.proc = "P2"
check("重開：標記和現在的程序不符就停", raises(B.start, p, o))
p, o = pair(data="v1")
B.start(p, o)
check("重開：遊戲存檔和留著時不同就從「動過」開始", B.ST["state"] == "動過", B.ST)
p, o = pair()
B.start(p, o)
L_mark, L.care_mark = L.care_mark, lambda *a: (_ for _ in ()).throw(OSError("磁碟滿"))
check("標記寫不成就不操作", raises(B.do_tap, p, ["tap", "94", "637", "怪物"]) and not p.calls, p.calls)
L.care_mark = L_mark
with open(L.care_path("iphone7"), "w") as f:
    f.write("{壞掉")
out = other_script(TRY.format(t="連線", a="別的帳號"))
check("標記檔壞掉：一律當成還沒存回（裝置和帳號都擋）", out.startswith("被擋") and out.endswith("False []"), out)
p2, o2 = Phone("iphone7"), Phone("iphone8", acc="x")
check("標記檔壞掉：整理工具也不開始", raises(B.start, p2, o2))

# ---------- 存回 ----------
p, o = pair()
B.start(p, o)
SCREEN["items"] = load("home")
B.do_tap(p, ["tap", "94", "637", "怪物"])
p.files["DATA"] = "v1"
SCREEN["items"] = load("box_list")
check("不在主選單就不存回", raises(B.do_save, p, o) and "save_live" not in p.calls and L.care("iphone7"))
SCREEN["items"] = load("home")
B.do_save(p, o)
check("存回 → 記待同步 → 同步 → 記下可以沿用，最後才刪標記、可以 quit",
      p.calls == ["tap", "save_live", "mark", "keep"] and o.files["FOLD"] == "v1" and not L.care("iphone7") and not raises(B.can_quit), (p.calls, B.ST))
B.do_tap(p, ["tap", "94", "637", "怪物"])
check("存回後再操作：重寫標記（base 是新的）", (L.care("iphone7") or {}).get("base") == "v1", L.care("iphone7"))

p, o = pair()
B.start(p, o)
B.do_tap(p, ["tap", "94", "637", "怪物"])
p.save = lambda: (_ for _ in ()).throw(RuntimeError("存回後雜湊不符"))
raises(B.do_save, p, o)
check("save_live 丟例外：不能再操作、存回、同步、quit，標記留著", B.ST["state"] == "存回不明" and all(
    raises(f, *a) for f, a in ((B.do_tap, (p, ["tap", "94", "637"])), (B.do_save, (p, o)), (B.do_sync, (p, o)), (B.can_quit, ()))) and L.care("iphone7"), B.ST)
p, o = pair()
B.start(p, o)
B.do_tap(p, ["tap", "94", "637", "怪物"])
p.save = lambda: False
raises(B.do_save, p, o)
check("save_live 回 False：資料夾沒動，回到「動過」", B.ST["state"] == "動過" and "mark" not in p.calls and L.care("iphone7"), B.ST)
p, o = pair()
B.start(p, o)
B.do_tap(p, ["tap", "94", "637", "怪物"])
p.files["DATA"] = "v2"
B.M.sync_after_saveback = lambda *a, **k: None
raises(B.do_save, p, o)
check("同步失敗：只能重試同步，標記留著", B.ST["state"] == "已存回未同步" and raises(B.do_tap, p, ["tap", "94", "637"]) and raises(B.can_quit)
      and L.care("iphone7") and "keep" not in p.calls, (B.ST, p.calls))
B.M.sync_after_saveback = lambda src, acc, log_fn=None: o.files.update(FOLD=src.files["FOLD"])
B.do_sync(p, o)
check("重試同步成功：乾淨、刪標記", B.ST["state"] == "乾淨" and not L.care("iphone7"))

print("\n全部通過" if not FAILS else f"\n{len(FAILS)} 項失敗：" + "、".join(FAILS))
sys.exit(1 if FAILS else 0)
