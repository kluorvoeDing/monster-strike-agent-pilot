"""小帳改暱稱（iPhone XS 位置）：2026-12-16 iPhone XS 實機量測截圖（tools/fixtures/xs_1216/rename_*，A03 帳號，量完已還原成 A03）離線重播。

XS 與 iPhone 7／8 不同（rename_accounts.LAYOUT）：
- 變更暱稱框：輸入框 y 0.415～0.453（中心 0.434）、OK y 0.468～0.505（中心 0.487）。iPhone 8 的「點輸入框」(0.45, 0.489) 在 XS 上就是 OK。
- 鍵盤底列（123／space／done）y 0.877～0.883，iPhone 8 的 keyboard_kind 只看 y>0.94 → 在 XS 永遠認不出鍵盤。
- 空框不會自動大寫：大寫字母要先按 Shift（只按一次，不能連按把它關掉）。
- 變更情報頁：名字 y 0.295；「變更稱號」0.346、稱號的鉛筆 0.262 都不能當成名字。
鍵位驗證用截圖裡 OCR 讀到的字的位置（獨立證據），不是拿表格自己比自己。
手動重建的畫面都有註明（例如把輸入框的字換掉）；iPhone 8 的行為由 test_rename_nav.py 原封不動地測。
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import rename_accounts as R  # noqa: E402

FX = os.path.join(ROOT, "tools", "fixtures", "xs_1216")
XS = "iphonexs"
FAILS = []

FIELD_BAND = (0.415, 0.453)        # 實機量的輸入框
OK_BAND = (0.468, 0.505)           # 實機量的 OK


def check(name, cond, detail=""):
    print(("ok  " if cond else "FAIL"), name, detail)
    if not cond:
        FAILS.append(name)


def fx(n):
    return json.load(open(os.path.join(FX, f"rename_{n}.vision.json"), encoding="utf-8"))


def xy(a):
    if isinstance(a, dict) and a.get("kind") in ("tap", "hold"):
        return a["x"], a["y"]
    return None


def near(a, x, y, tol=0.012):
    p = xy(a)
    return p is not None and abs(p[0] - x) <= tol and abs(p[1] - y) <= tol


def on_ok(p, ok_item):
    """這一點會不會按到 OK：實機量的 OK 帶，或 OCR 讀到的「OK.」框（各邊多留 0.01）。"""
    if p is None:
        return False
    if OK_BAND[0] <= p[1] <= OK_BAND[1] and 0.4 <= p[0] <= 0.6:
        return True
    if ok_item:
        return (abs(p[0] - ok_item["x"]) <= ok_item["w"] / 2 + 0.01 and abs(p[1] - ok_item["y"]) <= ok_item["h"] / 2 + 0.01)
    return False


def without_field(items):     # 手動重建：把輸入框裡的字拿掉（XS 輸入框 y 0.41～0.46）
    return [i for i in items if not (0.41 <= i["y"] <= 0.46 and i["x"] < 0.8)]


def with_field(items, text):  # 手動重建：輸入框裡換成 text（位置照 rename_name_dialog 的 A03：x 0.225, y 0.435）
    return without_field(items) + [{"text": text, "x": 0.225, "y": 0.435, "w": 0.03 * len(text), "h": 0.023}]


NAMES = ["player_card", "player_edit", "name_dialog", "kb_letters", "kb_typed_qpalzm", "kb_digits", "kb_typed_10",
         "kb_en_hold_cleared", "kb_zhuyin", "kb_zy_hold_cleared", "kb_restored_a03", "after_done", "card_unchanged"]
F = {n: fx(n) for n in NAMES}
OK_ITEM = next(i for i in F["name_dialog"] if i["text"].startswith("OK"))

# ---------- 0. 還是先擋（整場實跑過才開）；iPhone 8／沒列的裝置用原本的常數 ----------
check("NOT_MEASURED 還留著 iphonexs（main 仍拒絕 XS）", "iphonexs" in R.NOT_MEASURED)
OLD8 = {"key_rows": {0.721: "qwertyuiop", 0.801: "asdfghjkl", 0.881: "zxcvbnm"},
        "key_x": {0.721: [0.048, 0.148, 0.252, 0.351, 0.450, 0.548, 0.649, 0.748, 0.850, 0.949],
                  0.801: [0.099, 0.200, 0.299, 0.400, 0.501, 0.600, 0.697, 0.800, 0.900],
                  0.881: [0.199, 0.299, 0.399, 0.499, 0.601, 0.703, 0.800]},
        "digit_x": [0.047, 0.151, 0.249, 0.349, 0.448, 0.549, 0.651, 0.749, 0.851, 0.950], "digit_y": 0.721,
        "shift": (0.063, 0.881), "backspace_en": (0.936, 0.881), "backspace_zy": (0.953, 0.903),
        "globe": (0.187, 0.965), "mode_key": (0.063, 0.963), "done_key": (0.877, 0.963),
        "kb_bottom_y": 0.94, "field_band": (0.465, 0.515), "field_tap": (0.45, 0.489), "ok_band": (0.52, 0.59),
        "pencil_card_row": (0.921, 0.585), "name_band": (0.29, 0.35), "pencil_fallback": (0.28, 0.319),
        "player_tab_fallback": (0.168, 0.262), "shift_first": False}
for d in (None, "iphone8", "iphone7", "main"):
    check(f"layout({d!r}) ＝ 原本 iPhone 7／8 的值（逐項）", R.layout(d) == OLD8,
          str({k: R.layout(d).get(k) for k in OLD8 if R.layout(d).get(k) != OLD8[k]}))
check("XS 的表和 iPhone 8 不是同一份", R.layout(XS) is not R.layout("iphone8") and R.layout(XS)["field_tap"] == (0.45, 0.434))

# ---------- 1. 畫面判斷 ----------
want_sc = {"player_card": "player_card", "card_unchanged": "player_card", "player_edit": "player_edit"}
for n in NAMES:
    exp = want_sc.get(n, "name_dialog")
    check(f"screen_of({n}) = {exp}", R.screen_of(F[n]) == exp, R.screen_of(F[n]))

# ---------- 2. 鍵盤種類（XS 底列 y 0.877～0.883） ----------
want_kb = {"kb_letters": "letters", "kb_typed_qpalzm": "letters", "kb_digits": "digits", "kb_typed_10": "digits",
           "kb_en_hold_cleared": "digits", "kb_restored_a03": "digits", "kb_zhuyin": "zy", "kb_zy_hold_cleared": "zy",
           "name_dialog": None, "after_done": None, "player_card": None, "player_edit": None}
for n, exp in want_kb.items():
    check(f"keyboard_kind({n}, XS) = {exp}", R.keyboard_kind(F[n], XS) == exp, R.keyboard_kind(F[n], XS))
check("（舊行為的問題）不給裝置 = iPhone 8 的 y>0.94：XS 字母鍵盤認不出來", R.keyboard_kind(F["kb_letters"]) is None)

# ---------- 3. 輸入框的字（XS y 0.41～0.46；不能讀到 OK） ----------
want_ft = {"name_dialog": "A03", "after_done": "A03", "kb_letters": "A03", "kb_typed_qpalzm": "A03qpalzm",
           "kb_typed_10": "A03qpalzm10", "kb_en_hold_cleared": "", "kb_zy_hold_cleared": "", "kb_restored_a03": "A03",
           "kb_zhuyin": "A03"}
for n, exp in want_ft.items():
    check(f"field_text({n}, XS) = {exp!r}", R.field_text(F[n], XS) == exp, repr(R.field_text(F[n], XS)))
check("（舊行為的問題）不給裝置 = iPhone 8 的 0.465～0.515：XS 讀到的是「OK.」", R.field_text(F["name_dialog"]) == "OK.",
      repr(R.field_text(F["name_dialog"])))

# ---------- 4. 鍵位：和截圖裡 OCR 讀到的字比（誤讀的「「」「Q」「］」跳過） ----------
n_ok = 0
for it in F["kb_letters"]:
    t = it["text"]
    if not (len(t) == 1 and t.isascii() and t.isalpha() and 0.65 < it["y"] < 0.83):
        continue                                   # 「「」(r)、「］」(j) 是誤讀，非英文字母自然跳過
    if t == "Q" and abs(it["x"] - 0.299) < 0.01:   # 「Q」(0.299, 0.741) 是 d 的誤讀
        continue
    p = R.key_pos(t, XS)
    # 這個字在表上的位置附近要真的有這個字：x ±0.045（鍵寬約 0.1）、y ±0.03（列距約 0.066）
    good = p is not None and abs(p[0] - it["x"]) <= 0.045 and abs(p[1] - it["y"]) <= 0.03
    n_ok += good
    if not good:
        check(f"鍵位 {t}：表 {p} vs 截圖 ({it['x']:.3f}, {it['y']:.3f})", False)
check("XS 字母鍵位和截圖上讀到的 18 個字全部對得上", n_ok == 18, f"{n_ok} 個")
for ch, (x, y) in {"a": (0.099, 0.743), "b": (0.602, 0.806), "m": (0.797, 0.810), "q": (0.049, 0.679), "k": (0.799, 0.740)}.items():
    check(f"key_pos({ch!r}, XS) 落在截圖的「{ch}」鍵內", near({"kind": "tap", "x": R.key_pos(ch, XS)[0], "y": R.key_pos(ch, XS)[1]}, x, y, 0.03))
n_dig = 0
for it in F["kb_digits"]:
    if len(it["text"]) == 1 and it["text"].isdigit() and it["text"] != "0":
        x, y = R.digit_pos(it["text"], XS)
        good = abs(x - it["x"]) <= 0.045 and abs(y - it["y"]) <= 0.03
        n_dig += good
        if not good:
            check(f"數字 {it['text']}：表 ({x}, {y}) vs 截圖 ({it['x']:.3f}, {it['y']:.3f})", False)
check("XS 數字 1～9 和截圖對得上", n_dig == 9, f"{n_dig} 個")
# 0 沒被 OCR 讀到：實機 taps.log 14:11:20 點 (0.950, 0.677) 後框裡多了「10」（rename_kb_typed_10：A03qpalzm → A03qpalzm10）
check("數字 0 = (0.950, 0.677)（實機點過，rename_kb_typed_10）", R.digit_pos("0", XS) == (0.950, 0.677))
L = R.layout(XS)
mk = next(i for i in F["kb_letters"] if i["text"] == "123")
abc = next(i for i in F["kb_digits"] if i["text"] == "ABC")
done = next(i for i in F["kb_letters"] if i["text"] == "done")
check("XS 123／ABC 鍵在截圖的「123」「ABC」上", near({"kind": "tap", "x": L["mode_key"][0], "y": L["mode_key"][1]}, mk["x"], mk["y"], 0.02)
      and near({"kind": "tap", "x": L["mode_key"][0], "y": L["mode_key"][1]}, abc["x"], abc["y"], 0.02))
check("XS done 鍵在截圖的「done」上", near({"kind": "tap", "x": L["done_key"][0], "y": L["done_key"][1]}, done["x"], done["y"], 0.02))
zdone = next(i for i in F["kb_zhuyin"] if i["text"] == "完成")
check("XS done 鍵也在注音鍵盤的「完成」上", near({"kind": "tap", "x": L["done_key"][0], "y": L["done_key"][1]}, zdone["x"], zdone["y"], 0.02))

# ---------- 5. 一路走（新暱稱 B10；畫面上方的暱稱是 A03，不會被當成已改好） ----------
m = {"dev": XS}
a = R.rename_step(F["player_card"], m, "B10")
check("XS 彈珠好手卡 -> 名字列右上的鉛筆 (0.921, 0.511)", m["screen"] == "player_card" and near(a, 0.921, 0.511, 0.002), a)
a = R.rename_step(F["player_edit"], m, "B10")
check("XS 變更情報 -> 名字左邊的鉛筆（算出 0.2805, 0.295）", m["screen"] == "player_edit" and near(a, 0.2805, 0.295, 0.003), a)
check("XS 名字鉛筆離稱號鉛筆（y 0.262）夠遠", abs(xy(a)[1] - 0.262) > 0.02, a)
rev = list(reversed(F["player_edit"]))      # 手動重建：OCR 順序倒過來（「變更稱號」0.346 排在名字前面）
a = R.rename_step(rev, {"dev": XS}, "B10")
check("XS 變更情報（順序倒過來）-> 還是名字的鉛筆，不是「變更稱號」", near(a, 0.2805, 0.295, 0.003), a)
noname = [i for i in F["player_edit"] if not (abs(i["y"] - 0.295) < 0.01)] + \
         [{"text": "實習中的", "x": 0.5, "y": 0.262, "w": 0.15, "h": 0.02}]   # 手動重建：名字沒讀到、上面有一行稱號（y 0.262）
a = R.rename_step(noname, {"dev": XS}, "B10")
check("XS 變更情報（名字沒讀到、上面有稱號）-> 後備 (0.281, 0.293)，不是稱號那一列", near(a, 0.281, 0.293, 0.002), a)
a = R.rename_step(F["name_dialog"], m, "B10")
p = xy(a)
check("XS 變更暱稱框（沒有鍵盤）-> 點輸入框 (0.45, 0.434)", m["screen"] == "name_dialog" and "輸入框" in a["why"] and near(a, 0.45, 0.434, 0.002), a)
check("XS 點輸入框落在輸入框帶 0.415～0.453 內", p is not None and FIELD_BAND[0] <= p[1] <= FIELD_BAND[1], p)
check("XS 點輸入框絕對不是 OK（實機 OK 帶、OCR 的 OK 框都避開）", not on_ok(p, OK_ITEM), p)
check("（舊行為的問題）iPhone 8 的點輸入框 (0.45, 0.489) 在 XS 上按到 OK", on_ok(R.layout("iphone8")["field_tap"], OK_ITEM))
a = R.rename_step(F["after_done"], {"dev": XS}, "B10")
check("XS 收完鍵盤、框裡還是 A03（要 B10）-> 點輸入框，不是 OK", "輸入框" in a["why"] and not on_ok(xy(a), OK_ITEM), a)

# 注音鍵盤、框裡有舊名字 -> 按住注音的刪除鍵；清空後 -> 地球鍵
m = {"dev": XS}
a = R.rename_step(F["kb_zhuyin"], m, "B10")
check("XS 注音鍵盤、框裡 A03 -> 按住注音刪除鍵 (0.954, 0.828) 2.5 秒", a["kind"] == "hold" and near(a, 0.954, 0.828, 0.002) and a["ms"] == 2500, a)
a = R.rename_step(F["kb_zy_hold_cleared"], m, "B10")
check("XS 注音鍵盤、框空了 -> 地球鍵 (0.110, 0.951)", a["kind"] == "tap" and near(a, 0.110, 0.951, 0.002), a)
# 英文鍵盤、框裡是別的字 -> 按住英文刪除鍵
a = R.rename_step(F["kb_typed_qpalzm"], {"dev": XS}, "B10")
check("XS 英文鍵盤、框裡 A03qpalzm -> 按住刪除鍵 (0.934, 0.810)", a["kind"] == "hold" and near(a, 0.934, 0.810, 0.002), a)
a = R.rename_step(F["kb_typed_10"], {"dev": XS}, "B10")
check("XS 數字鍵盤、框裡 A03qpalzm10 -> 按住刪除鍵（數字頁同一顆）", a["kind"] == "hold" and near(a, 0.934, 0.810, 0.002), a)

# 從清空的數字頁開始打 B10
m = {"dev": XS}
acts = []
a = R.rename_step(F["kb_en_hold_cleared"], m, "B10"); acts.append(a)
check("XS 數字頁、框空的、要打 B -> 切回字母（ABC）", near(a, 0.124, 0.877, 0.002) and "ABC" in a["why"], a)
letters_empty = without_field(F["kb_letters"])        # 手動重建：字母頁、框空的
a = R.rename_step(letters_empty, m, "B10"); acts.append(a)
check("XS 空框要打大寫 B -> 先按 Shift (0.064, 0.810)（XS 不自動大寫）", near(a, 0.064, 0.810, 0.002) and "Shift" in a["why"], a)
a = R.rename_step(letters_empty, m, "B10"); acts.append(a)
check("XS 按過 Shift、框還是空的 -> 打 B，不再按 Shift（不會把它關掉）", near(a, 0.602, 0.806, 0.03) and "B" in a["why"] and "Shift" not in a["why"], a)
a = R.rename_step(with_field(F["kb_letters"], "B"), m, "B10"); acts.append(a)   # 手動重建：框裡是 B
check("XS 框裡 B、要打 1 -> 切到數字（123）", near(a, 0.124, 0.877, 0.002) and "123" in a["why"], a)
a = R.rename_step(with_field(F["kb_digits"], "B"), m, "B10"); acts.append(a)    # 手動重建
one = next(i for i in F["kb_digits"] if i["text"] == "1")
check("XS 數字頁打 1 -> 截圖上「1」的位置", near(a, one["x"], one["y"], 0.03) and "1" in a["why"], a)
a = R.rename_step(with_field(F["kb_digits"], "B1"), m, "B10"); acts.append(a)   # 手動重建
check("XS 數字頁打 0 -> (0.950, 0.677)", near(a, 0.950, 0.677, 0.002) and "0" in a["why"], a)
a = R.rename_step(with_field(F["kb_digits"], "B10"), m, "B10"); acts.append(a)  # 手動重建
check("XS B10 打好、鍵盤開著 -> 先按 done (0.875, 0.877)", near(a, 0.875, 0.877, 0.002) and not m.get("ok_tapped"), a)
a = R.rename_step(with_field(F["after_done"], "B10"), m, "B10"); acts.append(a)  # 手動重建：收起鍵盤後框裡 B10
check("XS 鍵盤收起、框裡 B10 -> 按 OK（OCR 的「OK.」0.498, 0.487）", "OK" in a["why"] and near(a, 0.498, 0.487, 0.002) and m.get("ok_tapped"), a)
bad = [x for x in acts if "OK" not in x["why"] and on_ok(xy(x), OK_ITEM)]
check("XS 打 B10 一路：只有「OK」那一步點在 OK 上", not bad, bad)

# 打 A03：直接用 type_step（畫面上方暱稱是 AO3，走 rename_step 會直接當成已改好）
m = {"dev": XS}
seq = []
a = R.type_step(letters_empty, m, "A03"); seq.append(a)
check("XS 打 A03：空框 -> Shift", near(a, 0.064, 0.810, 0.002), a)
a = R.type_step(letters_empty, m, "A03"); seq.append(a)
check("XS 打 A03：按過 Shift -> A (0.099, 0.744)（截圖「a」在 0.099, 0.743）", near(a, 0.099, 0.743, 0.01), a)
a = R.type_step(with_field(F["kb_letters"], "a"), m, "A03"); seq.append(a)       # 手動重建：Shift 沒生效、打成小寫
check("XS 打成小寫 a -> 刪最後一個字（XS 每次修正都要按 Shift）", near(a, 0.934, 0.810, 0.002) and m.get("need_shift") is True, a)
a = R.type_step(letters_empty, m, "A03"); seq.append(a)
check("XS 刪掉後 -> 再按 Shift", near(a, 0.064, 0.810, 0.002), a)
a = R.type_step(letters_empty, m, "A03"); seq.append(a)
check("XS 再按 Shift 之後 -> 打 A（不連按兩次 Shift）", near(a, 0.099, 0.744, 0.002), a)
a = R.type_step(with_field(F["kb_letters"], "A"), m, "A03"); seq.append(a)
check("XS 框裡 A、要打 0 -> 123", near(a, 0.124, 0.877, 0.002), a)
a = R.type_step(with_field(F["kb_digits"], "A0"), m, "A03"); seq.append(a)
three = next(i for i in F["kb_digits"] if i["text"] == "3")
check("XS 打 3 -> 截圖上「3」的位置", near(a, three["x"], three["y"], 0.03), a)
a = R.type_step(F["kb_restored_a03"], m, "A03"); seq.append(a)
check("XS 框裡 A03（真實截圖）-> done", near(a, 0.875, 0.877, 0.002), a)
a = R.type_step(F["after_done"], m, "A03"); seq.append(a)
check("XS 收起鍵盤、框裡 A03（真實截圖）-> OK", "OK" in a["why"] and near(a, 0.498, 0.487, 0.002), a)
bad = [x for x in seq if "OK" not in x["why"] and on_ok(xy(x), OK_ITEM)]
check("XS 打 A03 一路：只有「OK」那一步點在 OK 上", not bad, bad)

# 清掉後重打：Shift 記號要清掉（不然空框會不按 Shift）
m = {"dev": XS}
R.type_step(letters_empty, m, "B10")                       # 按 Shift（shift_at=0）
R.type_step(with_field(F["kb_letters"], "Bq"), m, "B10")   # 手動重建：框裡打錯 -> 按住刪除
a = R.type_step(letters_empty, m, "B10")
check("XS 清空後要再打 B -> 重新先按 Shift", near(a, 0.064, 0.810, 0.002), a)

# ---------- 6. 改好了 -> 底部主選單（XS 用 tab_bar 的圖示 y 0.909） ----------
m = {"dev": XS}
a = R.rename_step(F["name_dialog"], m, "A03")
check("XS 上方暱稱已是 A03（OCR 讀成 AO3）-> 點底部「主選單」圖示 (0.086, 0.909)", m.get("renamed") and near(a, 0.086, 0.909, 0.002), a)

# 按了 OK 之後的「已變更暱稱。〔OK〕」視窗（2026-12-22 真圖，A03 同名改同名）：直接點底部「主選單」就會回去
with open(os.path.join(ROOT, "tools", "fixtures", "xs_1222", "rename_done_popup.vision.json"), encoding="utf-8") as f:
    _pop = json.load(f)
m = {"dev": XS, "seen_home": True, "ok_tapped": True}
a = R.rename_step(_pop, m, "A03")
check("XS「已變更暱稱。」視窗 -> 底部「主選單」圖示", R.screen_of(_pop) == "name_dialog" and near(a, 0.085, 0.909, 0.003), a)

print(f"\n{'ALL TESTS PASSED' if not FAILS else str(len(FAILS)) + ' FAILED'}")
sys.exit(1 if FAILS else 0)
