"""
iPhone XS（2026-12-16 實機量的位置）離線重播：tools/fixtures/xs_1216/*.jpg＋.vision.json（XS 實機截圖，JPG q85，Mac Vision OCR）。
不連手機。涵蓋：
  (a) S.header_name 讀得到 XS 的暱稱（y 0.1105）；其他裝置的既有 fixtures 結果完全不變（全部掃一遍）
  (b) 底部分頁 S.tab_bar：XS 標籤搜尋 y0 0.93、點 y 0.909；gacha_signin／reward_screens／friend_links／rename_accounts 算出的點
  (c) 書庫 PROFILES["iphonexs"]["library"]、DETAIL_HELP：篩選面板字心對得上表、各步驟點在量過的位置
      （library.DEVICES 12/22 起有 XS；這裡直接把 lib_layout／dev 放進 mem）；陷阱詳情視窗、過關攻略提示（xs_1222）
  (d) 隊伍頁換隊 team_swipe：team_3 → 滑 → team_4_after_swipe（farm_event.TEAM_SWIPE_DEVICES 12/22 起有 XS）
  (e) 出擊道具 ITEM_LAYOUT["iphonexs"]：event_team_items 的寶箱點擊位置、持有數、橘框讀到「關」
  (f) 難度字的點（event.diff_key）：「超究極•兵／超究極 •兵／超究極．兵」三頁都認得，「超究極」不會認錯
  (g) 選擇幫手「大家的過關怪物」在第一屏下面（training.HELPER_FOLD_DEVICES）：XS 最多捲 2 次、iPhone 7／主手機同一張照舊停
「改過設定」：書庫列表／橫幅的 XS 截圖難度是「黎絕」（掃蕩只支援「極」），所以 (c) 的列表、橫幅兩步直接呼叫 list_step／banner_step、
關卡設定的難度寫「黎絕」（畫面文字沒改）。
"""
import glob
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "legacy"))
sys.path.insert(0, ROOT)   # 專案根排最前：reward_screens 走根目錄 shim
from PIL import Image  # noqa: E402
from ms.screens import common as S  # noqa: E402
from ms.screens import event as E  # noqa: E402
from ms.screens import library as L  # noqa: E402
from ms.core.devices import PROFILES  # noqa: E402
import gacha_signin as G  # noqa: E402
import reward_screens as RW  # noqa: E402
import friend_links as FL  # noqa: E402
import rename_accounts as RN  # noqa: E402

FX = os.path.join(HERE, "fixtures", "xs_1216")
FAILS = []


def check(name, ok, extra=""):
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f" -> {extra}"))
    if not ok:
        FAILS.append(name)


def fx(n):
    with open(os.path.join(FX, n + ".vision.json"), encoding="utf-8") as f:
        return json.load(f)


def px(n):
    im = Image.open(os.path.join(FX, n + ".jpg")).convert("RGB")
    W, H = im.size
    return lambda x, y: im.getpixel((int(x * W), int(y * H))) if 0 <= x < 1 and 0 <= y < 1 else None


def at(a, x, y, tol=0.004):
    return a.get("kind") == "tap" and abs(a["x"] - x) <= tol and abs(a["y"] - y) <= tol


# ---------- (a) 暱稱 ----------
for n in ("main_menu", "home_tabs", "team_3", "event_team_items", "lib_list"):
    got = S.header_name(fx(n), "iphonexs")
    check(f"header_name（XS）：{n} 讀到暱稱、和 A03 相符（O／0 混淆照 name_matches）", bool(got) and S.name_matches(got, "A03"), got)
    check(f"header_name（沒給裝置）：XS {n} 照舊讀不到（後備帶只給 XS）", S.header_name(fx(n)) is None, S.header_name(fx(n)))


def _load(rel, drop):
    d = json.load(open(os.path.join(HERE, "fixtures", rel), encoding="utf-8"))
    return [i for i in (d if isinstance(d, list) else d["items"]) if i["text"] != drop]


# 2026-12-16 審查的反例（改過文字：拿掉暱稱那一行）：非 XS 的後備帶會讀到別的字，所以只有 XS 用後備帶
_i8 = _load("training/demo/iphone8/121937.vision.json", "A01")          # 剩下 y 0.113 的體力倒數「1:09」
_mp = _load("bond/20261104-224806/main16pm/072.vision.json", "尤米爾的子民")   # 剩下 y 0.1117 的「K.L」
check("header_name：iPhone 8 121937 拿掉 A01（改過文字）-> None，不會讀成倒數「1:09」",
      S.header_name(_i8, "iphone8") is None and S.header_name(_i8) is None, (S.header_name(_i8, "iphone8"), S.header_name(_i8)))
check("header_name：主手機 072 拿掉稱號（改過文字）-> None，不會讀成 K.L",
      S.header_name(_mp, "main16pm") is None and S.header_name(_mp) is None, (S.header_name(_mp, "main16pm"), S.header_name(_mp)))


def _old_header(items):
    c = [i for i in items if 0.07 <= i["y"] <= 0.11 and i["x"] < 0.35]
    return S.norm(c[0]["text"]) if c else None


_n, _changed, _bad = 0, [], []
for f in glob.glob(os.path.join(HERE, "fixtures", "**", "*.json"), recursive=True):
    try:
        d = json.load(open(f, encoding="utf-8"))
    except Exception:
        continue
    it = d if isinstance(d, list) else (d.get("items") if isinstance(d, dict) else None)
    if not isinstance(it, list) or not it or not isinstance(it[0], dict) or "y" not in it[0] or "x" not in it[0] or "text" not in it[0]:
        continue
    _n += 1
    old = _old_header(it)
    for _d in (None, "iphone8", "iphone7", "main16pm", "ipad"):
        if S.header_name(it, _d) != old:
            _bad.append((os.path.relpath(f, HERE), _d, old, S.header_name(it, _d)))
    new = S.header_name(it, "iphonexs")
    if old != new:
        _changed.append(os.path.relpath(f, HERE))
        if old is not None or not any(os.sep + d + os.sep in f for d in ("xs_1216", "xs_1222")) and "iphonexs" not in os.path.basename(f):      # 或檔名寫 iphonexs 的 XS 真圖
            _bad.append((os.path.relpath(f, HERE), "iphonexs", old, new))
check(f"header_name：既有 fixtures {_n} 個，非 XS 裝置（含沒給）結果和舊版一模一樣；XS 只有 XS 的真圖由 None 變成讀得到（{len(_changed)} 個）",
      _n > 1000 and not _bad and len(_changed) >= 30, _bad[:5])

# ---------- (b) 底部分頁 ----------
check("tab_bar：沒給裝置／iPhone 8 照舊 (0.95, 0.95)", S.tab_bar(None) == (0.95, 0.95) and S.tab_bar("iphone8") == (0.95, 0.95))
check("tab_bar：XS (0.909, 0.93)", S.tab_bar("iphonexs") == (0.909, 0.93))
TABS = {"主選單": 0.0849, "怪物": 0.2531, "商店": 0.4182, "轉蛋": 0.5818, "好友": 0.7484, "彈珠好手": 0.9151}
_y0 = S.tab_bar("iphonexs")[1]
for n in ("home_tabs", "friend_tab", "gacha_tab", "mission_general", "quest_grid", "lib_list", "team_3"):
    it = fx(n)
    hit = {k: S.find(it, k, y0=_y0) for k in TABS}
    check(f"XS {n}：六個分頁標籤都在 y0 0.93 以下找得到、x 是量過的", all(v and abs(v["x"] - TABS[k]) < 0.006 for k, v in hit.items()),
          {k: (v and (round(v["x"], 4), round(v["y"], 4))) for k, v in hit.items()})
check("XS 用舊的 y0 0.95 找不到分頁標籤（所以要分裝置）", S.find(fx("home_tabs"), "主選單", y0=0.95) is None)
H = fx("home_tabs")
a = G.tab(H, "主選單", "iphonexs")
check("gacha_signin.tab（XS）：主選單點 (0.0849, 0.909)", at(a, 0.0849, 0.909), a)
a = G.tab(H, "主選單")
check("gacha_signin.tab（沒給裝置）：照舊 y 0.95；XS 畫面找不到標籤就退回 TAB_X", at(a, G.TAB_X["主選單"], 0.95), a)
a = RW.tab(H, "轉蛋", "iphonexs")
check("reward_screens.tab（XS）：轉蛋點 (0.5818, 0.909)", at(a, 0.5818, 0.909), a)
a = RN.tab(H, "彈珠好手", 0.915, "iphonexs")
check("rename_accounts.tab（XS）：彈珠好手點 (0.9151, 0.909)", at(a, 0.9151, 0.909), a)
# 整個 step 走一次：mem["dev"]（run_account 放的）決定位置
m = {"dev": "iphonexs", "gacha_return": True}
a = G.signin_step(fx("friend_tab"), m)
check("gacha_signin.signin_step（XS，轉蛋推廣回程停在好友頁）-> 主選單 (0.0849, 0.909)", at(a, 0.0849, 0.909), a)
m = {"dev": "iphonexs"}
a = RN.rename_step(H, m, "B99")
check("rename_step（XS 主選單、名字還不是新的）-> 彈珠好手 (0.9151, 0.909)", m["screen"] == "home" and at(a, 0.9151, 0.909), a)
m = {"dev": "iphonexs", "seen_home": True, "other_looks": 0}
a = FL.link_step(fx("friend_tab"), m)
check("friend_links.link_step（XS 停在好友頁）-> 主選單 (0.0849, 0.909)", m["screen"] == "menu_other" and at(a, 0.0849, 0.909), a)
check("XS 的 gacha／friend／rename 還是先擋（整場實跑過才開）",
      all("iphonexs" in getattr(mod, "NOT_MEASURED", {}) for mod in (G, FL, RN)))
_HC = __import__("hero_check")
check("hero_check：2026-12-16 XS 實跑通過，不再擋（NOT_MEASURED 機制留著、XS 在 SMALLS）",
      "iphonexs" not in _HC.NOT_MEASURED and "iphonexs" in _HC.SMALLS and _HC.drop_not_measured(["iphone8", "iphonexs"]) == ["iphone8", "iphonexs"])

# 回主選單的補救點擊（S.home_tab／host_step）：XS 點圖示 y 0.909；其他裝置照舊（標籤字本身、或 host_step 的 0.95）
F = fx("friend_tab")
check("home_tab（沒給裝置）：照舊回傳「主選單」標籤字本身", S.home_tab(F, {}) is S.find(F, "主選單", y0=0.90))
check("home_tab（iPhone 8）：照舊回傳標籤字本身", S.home_tab(F, {"dev": "iphone8"}) is S.find(F, "主選單", y0=0.90))
check("home_tab（XS）：點圖示 (0.0849, 0.909)", S.home_tab(F, {"dev": "iphonexs"}) == (S.find(F, "主選單", y0=0.90)["x"], 0.909))
check("home_tab（書庫 mem acc.dev＝XS）也認得", S.home_tab(F, {"acc": {"dev": "iphonexs"}}) == (S.find(F, "主選單", y0=0.90)["x"], 0.909))
check("home_tab 讀不到標籤：舊裝置照舊用 fallback、XS 用 fallback 的 x＋0.909、沒有 fallback 回 None",
      S.home_tab([], {}, (0.09, 0.97)) == (0.09, 0.97) and S.home_tab([], {"dev": "iphonexs"}, (0.09, 0.97)) == (0.09, 0.909)
      and S.home_tab([], {"dev": "iphonexs"}) is None and S.home_tab([], {}) is None)
a = S.menu_other_step(F, {"dev": "iphonexs", "menu_other_n": 9})
check("common.menu_other_step（XS 好友頁停太久）-> 點主選單圖示 (0.0849, 0.909)", at(a, 0.0849, 0.909), a)
a = S.menu_other_step(F, {"menu_other_n": 9})
check("common.menu_other_step（沒給裝置）-> 照舊點標籤字 (0.0849, 0.9433)", at(a, 0.0849, 0.9433, 0.001), a)
import training_screens as TR  # noqa: E402
a = TR.step("menu_other", F, {"acc": {}, "dev": "iphonexs", "menu_other_n": 7, "tried": []})
check("training.step menu_other（XS）停太久 -> 主選單圖示 (0.0849, 0.909)", at(a, 0.0849, 0.909), a)
# 改過文字：XS team_3 的關卡名換成「時之間•貳」（SHORT CUT 指到貳的情況；XS 的分類名 y 0.351 在 quest_title 的 0.22～0.34 外面，
# 原圖的關卡名讀不出來，所以用「貳」這條路觸發 common.py 的 (hm.x, tab y) 點擊）
_t3 = [dict(i, text="時之間•貳") if i["text"] == "祕藏怨恨與暗器的策謀家" else i for i in fx("team_3")]
_hn = dict(S.HOST_NAV)
try:
    S.HOST_NAV["shortcut_bad"] = False
    a = S.host_step("team_select", _t3, {"dev": "iphonexs"}, 0)
    check("common.host_step（XS 選擇隊伍是時之間 貳，改過文字）-> 主選單圖示 (0.0849, 0.909)", at(a, 0.0849, 0.909) and "時之間" in a["why"], a)
    S.HOST_NAV["shortcut_bad"] = False
    a = S.host_step("team_select", _t3, {"dev": "iphone8"}, 0)
    check("同一張、iPhone 8 -> 照舊 (標籤 x, 0.95)", at(a, 0.0849, 0.95), a)
finally:
    S.HOST_NAV.clear()
    S.HOST_NAV.update(_hn)

# ---------- (c) 書庫 ----------
LY = PROFILES["iphonexs"]["library"]


def TGT(**kw):
    d = dict(id="lib_sweep", name="追憶書庫 掃蕩 · 極", difficulty="極", source="library_sweep", list_kw=(), title_kw="",
             filter_traps=["無陷阱"], allow_traps=[], check_traps=True)
    d.update(kw)
    return d


def M(n="", **kw):
    m = {"acc": {"target": kw.pop("tgt", None) or TGT(), "rgb": px(n) if n else None, "lib_layout": LY, "dev": "iphonexs",
                 "key": "1 羈絆主力/A28 (010160767)"}}
    m.update(kw)
    return m


def run(n, mem):
    it = fx(n)
    sc = L.classify(it)
    a = L.step(sc, it, mem)
    for _ in range(8):
        if a["kind"] != "wait":
            break
        a = L.step(sc, it, mem)
    return sc, a


check("XS 書庫位置表 14 個鍵齊全＋team_swipe（L.layout 認得）", L.layout(M()) is LY and set(LY) == set(L.LAYOUT_KEYS) | {"team_swipe"}, sorted(LY))
P = fx("lib_filter_panel")
_ocr = {S.norm(i["text"]): i for i in P}
_pairs = dict(LY["traps"], 無陷阱=LY["no_trap"], 決定=LY["decide"])
check("篩選面板：9 個陷阱、無陷阱、決定的表上位置＝XS OCR 字心（±0.003）",
      all(k in _ocr and abs(_ocr[k]["x"] - x) <= 0.003 and abs(_ocr[k]["y"] - y) <= 0.003 for k, (x, y) in _pairs.items()),
      {k: (k in _ocr and (round(_ocr[k]["x"], 3), round(_ocr[k]["y"], 3)), v) for k, v in _pairs.items()})
check("篩選面板：稀有度／運MAX 欄位讀得到「全部」", L.field_text(P, *LY["rarity"]) == "全部" and L.field_text(P, *LY["luck"]) == "全部")
sc, a = run("quest_grid", M())
check("XS 冒險分類 -> 點「追憶書庫」圖示", sc == "quest_grid" and at(a, 0.376, 0.497 - 0.036, 0.003), a)
sc, a = run("lib_list", M())
check("XS 書庫列表、這一場還沒確認篩選 -> 打開篩選 (0.73, 0.202)", sc == "lib_list" and at(a, 0.73, 0.202), a)
sc, a = run("lib_filter_panel", M("lib_filter_panel"))
check("XS 篩選面板（全部沒選）-> 選「無陷阱」(0.181, 0.569)", sc == "lib_filter" and at(a, 0.181, 0.569) and "無陷阱" in a["why"], a)
sc, a = run("lib_filter_diff_menu", M("lib_filter_diff_menu"))
check("XS 難度選單開著 -> 選「極」(0.472, 0.557)", sc == "lib_filter" and at(a, 0.472, 0.557), a)
sc, a = run("lib_filter_reward_menu", M("lib_filter_reward_menu"))
check("XS 獎勵選單開著 -> 選「獎勵未領取」(0.785, 0.596)", sc == "lib_filter" and at(a, 0.785, 0.596), a)
sc, a = run("lib_banner", M("lib_banner"))
check("XS 橫幅開著、這一場還沒確認篩選 -> 關橫幅 back (0.080, 0.185)（主手機的 0.22 在 XS 沒反應）",
      sc == "lib_banner" and at(a, 0.080, 0.185), a)
check("XS 關掉橫幅後是列表", L.classify(fx("lib_banner_closed")) == "lib_list" and L.classify(fx("lib_banner_back_0p22_noop")) == "lib_banner")
# 改過設定：難度「黎絕」（XS 截圖上的難度；畫面文字沒改）
T2 = TGT(difficulty="黎絕", reward_any=True)
m = M("lib_list", tgt=T2, filter_done=True)
it = fx("lib_list")
a = L.list_step(it, m, T2, LY)
for _ in range(3):
    if a["kind"] != "wait":
        break
    a = L.list_step(it, m, T2, LY)
check("XS 列表（改過設定：難度黎絕）-> 第 1 個圖示 (0.131, 標頭 0.439＋0.068)", at(a, 0.131, 0.439 + 0.068), a)
m["acc"]["lib"] = {"traps": {}, "skipped": ["a", "b", "c", "d", "e", "f"]}
m.pop("lib_list_key", None)
a = L.list_step(it, m, T2, LY)
for _ in range(3):
    if a["kind"] != "wait":
        break
    a = L.list_step(it, m, T2, LY)
check("XS 列表跳過 6 關 -> 第 2 列第 2 個 (0.312, 標頭＋0.068＋0.082)", at(a, 0.312, 0.439 + 0.068 + 0.082), a)
B = fx("lib_banner")
check("XS 橫幅關卡名稱（name_y 0.335～0.375）＝「滿溢的逮捕」（0.387 的「亞蓸絲猗」不在範圍）", L.banner_name(B, LY["name_y"]) == "滿溢的逮捕",
      L.banner_name(B, LY["name_y"]))
m = M("lib_banner", tgt=T2, filter_done=True)
a = L.banner_step(B, m, T2, LY)
check("XS 橫幅（改過設定：難度黎絕）要讀陷阱 -> 點那一列的「詳情」(0.841, 0.44＋0.011)", at(a, 0.841, 0.44 + 0.011, 0.002) and m.get("await_detail"), a)
_row = next(i for i in B if S.norm(i["text"]) == "黎絕" and i["x"] < 0.25)
_det = [i for i in B if S.norm(i["text"]) == "詳情" and i["x"] > 0.7 and abs(i["y"] - _row["y"]) < 0.04]
m = M("lib_banner", tgt=T2, filter_done=True, legend_miss=2, legend_ok=4, detail_ok=4, help_taps=3)
a = L.banner_step(B, m, T2, LY)
check("換到下一關讀詳情：上一關的「?」、OK、等文字次數重新算（不然跳過 3、4 關就誤停）",
      m.get("await_detail") and not any(m.get(k) for k in ("legend_miss", "legend_ok", "detail_ok", "help_taps")), m)
check("詳情點的位置貼著 lib_banner OCR 那一列的「詳情」（±0.01／±0.005）",
      len(_det) == 1 and abs(_det[0]["x"] - 0.841) < 0.01 and abs(_row["y"] + LY["detail_dy"] - _det[0]["y"]) < 0.005,
      (_row["y"], [(i["x"], i["y"]) for i in _det]))
m = M(tgt=TGT(filter_traps=["重力護罩"]), cur="滿溢的逮捕")
sc, a = run("lib_detail", m)
check("XS 關卡詳情（有陷阱）-> 點「?」(0.86, 0.2915)（2026-12-22 實點有效）", sc == "lib_detail" and at(a, 0.86, 0.2915) and "?" in a["why"], a)
_nt = L.NOTRAP_ONLY_DEVICES
try:
    L.NOTRAP_ONLY_DEVICES = ("iphonexs",)
    m = M(tgt=TGT(filter_traps=["重力護罩"]), cur="滿溢的逮捕")
    sc, a = run("lib_detail", m)
    check("（只開無陷阱掃蕩的裝置）同一張詳情 -> 停、不點「?」", a["kind"] == "stop" and "還沒實跑過" in a["why"], a)
finally:
    L.NOTRAP_ONLY_DEVICES = _nt
m = M(tgt=TGT(filter_traps=["重力護罩"]), cur="滿溢的逮捕")
m["acc"]["dev"] = "iphone8"
sc, a = run("lib_detail", m)
check("同一張詳情、iPhone 8 沒量過「?」-> 停", a["kind"] == "stop", a)
# 2026-12-22 XS 實機（A02，篩「地雷」）：陷阱詳情視窗。「地雷」的說明有兩行、只有 1 個陷阱時「OK.」在 y 0.682（曾被當成陷阱名稱）


def fx22(n):
    with open(os.path.join(HERE, "fixtures", "xs_1222", n + ".vision.json"), encoding="utf-8") as f:
        return json.load(f)


for _n, _want, _drops in (("lib_legend_mine", ["地雷"], ["地雷"]), ("lib_legend_gravity_mine", ["重力護罩", "地雷"], ["重力護罩", "地雷", "碰觸到就會減速。"])):
    m = M(tgt=TGT(filter_traps=["地雷"]), cur="某關")
    a = L.step(L.classify(fx22(_n)), fx22(_n), m)
    check(f"XS 陷阱詳情 {_n}：讀到 {_want}、第一張就按 OK", m["acc"]["lib"]["traps"].get("某關") == _want and a["kind"] == "tap" and "OK" in a["why"], (a, m["acc"]["lib"]))
    for _drop in _drops:
        m = M(tgt=TGT(filter_traps=["地雷"]), cur="某關")
        _it = [i for i in fx22(_n) if i["text"] != _drop]
        check(f"　真圖裡有「{_drop}」", len(_it) == len(fx22(_n)) - 1)
        for _ in range(3):
            a = L.legend_step(_it, m)
        check(f"　少讀「{_drop}」-> 停，或記成有未知陷阱（會跳過），不會當成讀齊", a["kind"] == "stop" or not set(m["acc"]["lib"]["traps"]["某關"]) <= set(L.TRAP_NAMES),
              (a, m["acc"]["lib"]))
m = M(tgt=TGT(filter_traps=["地雷"]), cur="某關")
_as = [L.legend_step(fx("lib_legend"), m) for _ in range(3)]
check("XS 陷阱詳情有「擊種反擊模式」（說明對不上）-> 等兩張後記成有未知陷阱、按 OK（之後會跳過這一關）",
      [x["kind"] for x in _as] == ["wait", "wait", "tap"] and not set(m["acc"]["lib"]["traps"]["某關"]) <= set(L.TRAP_NAMES), (_as, m["acc"]["lib"]))
m = M(tgt=TGT(filter_traps=["地雷"]))
_ks = []
for _q in ("甲關卡", "乙的巢穴", "丙之塔樓"):
    [m.pop(k, None) for k in L.DETAIL_COUNTS]          # 換關時橫幅那一步會清
    m["cur"] = _q
    _ks.append([L.legend_step(fx("lib_legend"), m) for _ in range(3)][-1])
check("連續 3 關陷阱詳情對不上：前兩關記成跳過，第 3 關停", [x["kind"] for x in _ks] == ["tap", "tap", "stop"] and "連續 3 關" in _ks[-1]["why"], _ks)
m = M(tgt=TGT(filter_traps=["地雷"]))
_ks = []
for _q, _f in (("甲關卡", fx("lib_legend")), ("乙的巢穴", fx("lib_legend")), ("戊島", fx22("lib_legend_mine")), ("丙之塔樓", fx("lib_legend")), ("丁山谷", fx("lib_legend"))):
    [m.pop(k, None) for k in L.DETAIL_COUNTS]
    m["cur"] = _q
    for _ in range(3):
        a = L.legend_step(_f, m)
        if a["kind"] != "wait":
            break
    _ks.append(a["kind"])
check("中間有一關讀得齊就重算：不停", _ks == ["tap"] * 5, _ks)
_tip = fx22("tip_continue_hint")
check("XS 過關時的攻略提示「接關只需消耗1個寶珠！」（OK 讀成「OK.」）-> 說明彈窗，不是接關窗", any(i["text"] == "OK." for i in _tip)
      and S.classify(_tip) == "info_popup" and at(S.common_step("info_popup", _tip, {"dev": "iphonexs"}), 0.503, 0.592), S.classify(_tip))
check("　OK 讀成「OK」「oK」「OK。」-> 一樣是說明彈窗", all(S.classify([dict(i, text=_t) if i["text"] == "OK." else i for i in _tip]) == "info_popup" for _t in ("OK", "oK", "OK。")))
for _w in ("接關", "購買", "付款", "CONTINUE"):
    check(f"　同一張多一個「{_w}」按鈕 -> 危險", S.classify(_tip + [dict(_tip[0], text=_w, x=0.3, y=0.6)]) == "danger")
check("　沒有「攻略提示」標題 -> 危險；沒有 OK -> 危險", S.classify([i for i in _tip if i["text"] != "攻略提示"]) == "danger"
      and S.classify([i for i in _tip if not (i["text"].startswith("OK") and i["y"] < 0.65)]) == "danger")
check("XS 在全模式 DEVICES；位置表完整、有「?」的位置",
      "iphonexs" in L.DEVICES and "iphonexs" not in L.NOTRAP_ONLY_DEVICES and "iphonexs" in L.DETAIL_HELP and L.layout(M()) is not None)

# ---------- (d) 隊伍頁換隊 ----------
SW = LY["team_swipe"]
check("XS team_swipe＝實滑過的 x 0.62→0.18、dy 0.094、350 ms", SW == dict(x1=0.62, x2=0.18, dy=0.094, ms=350), SW)
m = {"acc": {}}
tg = {"team": "隊伍4"}
a1 = E.team_check(fx("team_3"), m, tg, SW)
a2 = E.team_check(fx("team_3"), m, tg, SW)
hp_y = next(i for i in fx("team_3") if "合計" in i["text"])["y"]
check("XS 隊伍3、要隊伍4：第一張再看、第二張橫滑 (0.62→0.18, 合計HP 0.415＋0.094)",
      a1["kind"] == "wait" and a2["kind"] == "swipe" and a2["from"] == (0.62, hp_y + 0.094) and a2["to"] == (0.18, hp_y + 0.094)
      and a2["ms"] == 350 and abs(hp_y + 0.094 - 0.509) < 0.001, (a1, a2))
a3 = E.team_check(fx("team_4_after_swipe"), m, tg, SW)
a4 = E.team_check(fx("team_4_after_swipe"), m, tg, SW)
check("滑完看到隊伍4：連續兩張都對才放行", a3["kind"] == "wait" and a4 is None, (a3, a4))
m = {"acc": {}}
tg = {"team": "隊伍3"}
E.team_check(fx("team_4_after_swipe"), m, tg, SW)
a = E.team_check(fx("team_4_after_swipe"), m, tg, SW)
check("XS 隊伍4、要隊伍3 -> 反方向滑 (0.18→0.62)", a["kind"] == "swipe" and a["from"][0] == 0.18 and a["to"][0] == 0.62, a)
E.team_check(fx("team_3_swiped_back"), m, tg, SW)
check("滑回隊伍3（team_3_swiped_back）-> 放行", E.team_check(fx("team_3_swiped_back"), m, tg, SW) is None)

# ---------- (e) 出擊道具 ----------
IT = fx("event_team_items")
PX = px("event_team_items")
sortie = next(i for i in IT if S.norm(i["text"]) == "出擊")
check("XS 道具頁「出擊」y 0.7551", abs(sortie["y"] - 0.7551) < 0.001, sortie["y"])
check("ITEM_LAYOUT[iphonexs] 是小帳那一組", E.ITEM_LAYOUT["iphonexs"] is E.ITEM_LAYOUT_SMALL)
check("XS 持有數 17196", E.item_wallet(IT, sortie["y"]) == 17196, E.item_wallet(IT, sortie["y"]))
chest = next(i for i in IT if S.norm(i["text"]) == "3000")
check("XS 寶箱卡片橘框讀到「關」（沒選）", E.item_selected(PX, chest) is False, E.item_selected(PX, chest))
m = {"acc": {}}
a = E.items_step_layout(IT, m, {"items": {"chest": True, "hp10": False}}, sortie["y"], PX, E.ITEM_LAYOUT["iphonexs"])
check("XS 要開寶箱 -> 點 (0.154, 0.7035−0.035)", at(a, 0.1541, 0.6685, 0.002) and "寶箱" in a["why"], a)
m = {"acc": {}}
a = E.items_step_layout(IT, m, {"items": {"chest": False, "hp10": True}}, sortie["y"], PX, E.ITEM_LAYOUT["iphonexs"])
check("XS 這張沒有第 4 格 12000：HP−10% 不動（排法對不上，只會少點）", a is None and m["item_seen"].get("敵人 HP−10%") == "道具列排法不同，不動",
      (a, m.get("item_seen")))

# ---------- (f) 活動「咒眼 超究極•兵」：難度字的點（2026-12-16 XS 三場實測） ----------
# 同一個難度：清單 event_stage「超究極•兵」、幫手頁 event_helper「超究極 •兵」、隊伍頁 event_team_items「超究極．兵」（U+FF0E）。
# 關卡設定（不寫進 stages/；和實測用的 target 同內容）寫哪一種點都要認得；寫「超究極」的不能認成這一關
def JG(diff):
    return dict(id="xs_jugan", name="於絕望之闇睜開的咒眼", list_kw=("於絕望之闇睜開的咒眼", "睜開的咒眼"),
                title_kw="於絕望之闇睜開的咒眼", difficulty=diff)


DOTS = ("超究極•兵", "超究極．兵", "超究極・兵", "超究極·兵", "超究極 • 兵", "超究極‧兵")
for n in ("event_helper", "event_helper_scrolled", "event_team_items"):
    bad = [d for d in DOTS if not E.is_target_page(fx(n), JG(d))]
    check(f"is_target_page：{n} 的難度字，關卡設定寫哪一種點都認得", not bad, bad)
    check(f"is_target_page：{n}，關卡設定寫「超究極」／「究極」-> 不是這一關",
          not E.is_target_page(fx(n), JG("超究極")) and not E.is_target_page(fx(n), JG("究極")))
check("改之前（只有 fix）隊伍頁「超究極．兵」對不上「超究極•兵」（這次要修的）",
      not any(E.fix(i["text"]) == "超究極•兵" for i in fx("event_team_items")) and E.diff_key("超究極．兵") == E.diff_key("超究極•兵"))
for d in ("超究極•兵", "超究極．兵"):
    rows = E.difficulty_rows(fx("event_stage"), JG(d))
    check(f"清單 event_stage：關卡設定「{d}」-> 難度列 y 0.436", [round(r["y"], 3) for r in rows] == [0.436], rows)
check("清單 event_stage：關卡設定「超究極」-> 沒有難度列（超究極•兵 不是超究極）", E.difficulty_rows(fx("event_stage"), JG("超究極")) == [])
# 改過文字：OCR 把「超究極•兵」截斷成「超究極•」（最後的「兵」沒讀到）——設定「超究極」的關卡不能認成這一列／這一頁
_cut = lambda n: [dict(i, text="超究極•") if "兵" in i["text"] and "究極" in i["text"] else i for i in fx(n)]
check("diff_key：結尾的點不拿掉（「超究極•」≠「超究極」）", E.diff_key("超究極•") == "超究極•" and E.diff_key("超究極 •") == "超究極•")
check("改過文字：清單難度列截成「超究極•」、設定「超究極」-> 沒有難度列", E.difficulty_rows(_cut("event_stage"), JG("超究極")) == [],
      E.difficulty_rows(_cut("event_stage"), JG("超究極")))
for n in ("event_helper", "event_team_items"):
    check(f"改過文字：{n} 難度截成「超究極•」、設定「超究極」-> 不是這一關", not E.is_target_page(_cut(n), JG("超究極")))
check("diff_key：沒有點的難度和 fix 一樣", all(E.diff_key(t) == E.fix(t) for t in ("究極", "超究極", "激究極", "極", "黎絕", "c 究極")))
check("fix 照舊不拿掉點（關卡名「風神與雷神 · 超究極」不變）", E.fix("風神與雷神 · 超究極") == "風神與雷神·超究極")

# ---------- (g) 選擇幫手：「大家的過關怪物」在第一屏下面（XS 活動頁，三場都要手動捲） ----------
def hm(dev):
    return {"acc": {"target": JG("超究極•兵")}, "dev": dev} if dev else {"acc": {"target": JG("超究極•兵")}}


H0, H1 = fx("event_helper"), fx("event_helper_scrolled")
check("event_helper／_scrolled 都是選擇幫手頁", E.classify(H0) == "helper" and E.classify(H1) == "helper")
m = hm("iphonexs")
acts = [E.step("helper", H0, m) for _ in range(4)]
check("XS event_helper（看不到大家的過關怪物）-> 等 3 張後往下捲 (0.5,0.80)->(0.5,0.50)，日誌寫第 1／2 次",
      [a["kind"] for a in acts] == ["wait"] * 3 + ["swipe"] and acts[3]["from"] == (0.5, 0.80) and acts[3]["to"] == (0.5, 0.50)
      and "第 1／2 次" in acts[3]["why"], [(a["kind"], a["why"]) for a in acts])
a = E.step("helper", H1, m)
check("捲完第一張先等（清單可能還在滑）", a["kind"] == "wait" and "停穩" in a["why"], a)
a = E.step("helper", H1, m)
check("XS event_helper_scrolled -> 點大家的過關怪物第一位（階級：781）(0.45, 0.644)，和實測日誌一樣",
      at(a, 0.45, 0.644, 0.001) and "階級：781" in a["why"], a)
m = hm("iphonexs")
acts = [E.step("helper", H0, m)["kind"] for _ in range(14)]
check("XS 捲 2 次還是看不到 -> 停（不會一直捲）",
      acts == (["wait"] * 3 + ["swipe", "wait"]) + (["wait"] * 3 + ["swipe", "wait"]) + ["wait"] * 3 + ["stop"], acts)
for dev in ("iphone7", "main16pm", None):      # iPhone 8、iPad 2026-12-22 起也會捲（tools/test_helper_fold_1222.py）
    m = hm(dev)
    acts = [E.step("helper", H0, m)["kind"] for _ in range(4)]
    check(f"{dev or '沒給裝置'}：同一張畫面照舊等 3 張後停（不捲）", acts == ["wait"] * 3 + ["stop"], acts)
m = hm("iphonexs")
a = E.step("helper", H1, m)
check("XS 標題已經看得到（event_helper_scrolled）-> 直接點，不捲、不多等", at(a, 0.45, 0.644, 0.001) and "helper_fold" not in m, a)
_nohdr = [i for i in H0 if S.norm(i["text"]) not in ("好友幫手角色", "現在的好友幫手角色", "小幫手角色")]   # 改過文字：拿掉頁首各區標題
m = hm("iphonexs")
acts = [E.step("helper", _nohdr, m)["kind"] for _ in range(4)]
check("改過文字：XS 看不到頁首好友幫手區（不確定在頁首）-> 照舊停，不捲", acts == ["wait"] * 3 + ["stop"], acts)
_notitle = [i for i in H0 if S.norm(i["text"]) != "選擇幫手"]       # 改過文字：拿掉標題列
m = hm("iphonexs")
acts = [E.T.helper_step(_notitle, m)["kind"] for _ in range(4)]
check("改過文字：XS 標題列沒有「選擇幫手」-> 照舊停，不捲", acts == ["wait"] * 3 + ["stop"], acts)

# ---------- (h) 幫手頁「其他」區不選自己掛的幫手：XS 暱稱在 y 0.1105（原本只看 0.07～0.11，XS 讀不到自己的暱稱） ----------
# 改過文字（手動重建，event_helper_scrolled 為底）：拿掉「大家的過關怪物」那一區（標題＋階級：781 那位），
# 「其他」區那一位（階級：75）的名字「9 A02」改成自己的暱稱「AO3」（和頁首 OCR 一樣），當成自己掛的幫手；
# 再拿掉「其他」下面「已過關怪物」那一區（標題＋被底部分頁蓋住一半的「階級：86」），只留「其他」一區
import training_screens as TRS  # noqa: E402
_cut0 = next(i["y"] for i in H1 if S.norm(i["text"]) == "大家的過關怪物")
_oth = next(i["y"] for i in H1 if S.norm(i["text"]) == "其他")
_cut1 = next(i["y"] for i in H1 if S.norm(i["text"]) == "已過關怪物")
_H1o = [i for i in H1 if not (_cut0 - 0.005 <= i["y"] < _oth - 0.005) and not (i["y"] >= _cut1 - 0.005 and i["y"] < 0.93 or i["y"] > 0.96)]
_self = [dict(i, text="AO3") if i["text"] == "9 A02" else i for i in _H1o]
check("改過文字：頁首暱稱 AO3 在 y 0.1105、「其他」第一位改成 AO3（自己）、沒有大家的過關怪物／對應關卡怪物",
      any(i["text"] == "AO3" and abs(i["y"] - 0.1105) < 0.001 for i in _self) and any(i["text"] == "AO3" and i["y"] > _oth for i in _self)
      and not any(S.norm(i["text"]) in ("大家的過關怪物", "對應關卡怪物") for i in _self))


def other_acts(items, dev):
    m = {"acc": {"target": JG("超究極•兵")}, "dev": dev, "helper_fold": 9}     # helper_fold 用完：不走 XS 捲動，直接看「其他」
    return [TRS.helper_step(items, m) for _ in range(4)]


acts = other_acts(_self, "iphonexs")
check("XS：「其他」只有自己掛的幫手 -> 停、不選（暱稱用後備帶讀到）",
      [a["kind"] for a in acts][:3] == ["wait"] * 3 and acts[3]["kind"] == "stop" and "只有自己掛的幫手" in acts[3]["why"], [(a["kind"], a["why"]) for a in acts])
acts = other_acts(_self, "iphone8")
check("同一張、iPhone 8（沒有後備帶）-> 照舊讀不到暱稱、選「其他」第一位（階級：75），行為不變",
      acts[3]["kind"] == "tap" and "階級：75" in acts[3]["why"], [(a["kind"], a["why"]) for a in acts])
acts = other_acts(_H1o, "iphonexs")
check("XS：「其他」第一位是別人（9 A02）-> 照常選（階級：75）", acts[3]["kind"] == "tap" and "階級：75" in acts[3]["why"],
      [(a["kind"], a["why"]) for a in acts])
acts = other_acts(_self, None)
check("沒給裝置 -> 照舊（選階級：75）", acts[3]["kind"] == "tap" and "階級：75" in acts[3]["why"], [(a["kind"], a["why"]) for a in acts])

# ---------- (i) XS 幫手不能點到底部分頁旁邊（training.HELPER_TAP_MAX：點擊 y＝階級＋0.035 要 < 0.88） ----------
# 真實畫面 event_helper_scrolled 不改：「已過關怪物」的「階級：86」在 y 0.976（被分頁蓋住一半），以前夾到 0.90 點下去會點到分頁（0.909）
_r86 = next(i for i in H1 if S.norm(i["text"]) == "階級：86")
check("真實畫面：階級：86 在 y 0.976、底部分頁圖示 y 0.909", abs(_r86["y"] - 0.9761) < 0.001 and S.tab_bar("iphonexs")[0] == 0.909)
check("XS：階級：86 算在分頁旁邊、階級：781／75 不算", E.T._under_tabs({"dev": "iphonexs"}, _r86)
      and not any(E.T._under_tabs({"dev": "iphonexs"}, i) for i in H1 if S.norm(i["text"]) in ("階級：781", "階級：75")))
check("其他裝置（含沒給）一律不算（照舊）", not any(E.T._under_tabs(({"dev": d} if d else {}), _r86) for d in ("iphone8", "iphone7", "ipad", "main16pm", None)))
a = E.T._pick_helper(H1, {"dev": "iphonexs"}, _r86, "測試")
check("XS 直接叫 _pick_helper 點階級：86 -> 停，不點（不夾到 0.90）", a["kind"] == "stop" and "底部分頁" in a["why"], a)
a = E.T._pick_helper(H1, {"dev": "iphone7"}, _r86, "測試")
check("同一位、iPhone 7 -> 照舊夾到 (0.45, 0.90)", at(a, 0.45, 0.90, 1e-9), a)
_nobtn = [i for i in H1 if not (S.norm(i["text"]) == "已過關怪物" and i["y"] < 0.92)]      # 改過文字：拿掉浮動鈕＝舊版頁
a = E.T._pick_helper(_nobtn, {"dev": "iphone8"}, _r86, "測試")
check("同一位、iPhone 8 舊版頁（沒有「已過關怪物」鈕）-> 照舊夾到 (0.45, 0.90)", at(a, 0.45, 0.90, 1e-9), a)
a = E.T._pick_helper(H1, {"dev": "iphone8"}, _r86, "測試")
check("同一位、iPhone 8 新版頁（有鈕，2026-12-22 起）-> 停，不點", a["kind"] == "stop" and "已過關怪物" in a["why"], a)
# 改過文字（手動重建，真實畫面為底、只改兩處）：拿掉「大家的過關怪物」那一區（走「其他」那條路），「其他」那一位「9 A02」改成自己的「AO3」。
# 「已過關怪物」和被分頁蓋住的「階級：86」、底部分頁都留著：排除自己後只剩階級：86
_selfb = [dict(i, text="AO3") if i["text"] == "9 A02" else i for i in H1 if not (_cut0 - 0.005 <= i["y"] < _oth - 0.005)]
acts = other_acts(_selfb, "iphonexs")
check("XS：「其他」排除自己後只剩分頁旁的階級：86 -> 停，不點任何 y≥0.88 的位置",
      acts[3]["kind"] == "stop" and "底部分頁" in acts[3]["why"] and not any(a["kind"] == "tap" and a["y"] >= 0.88 for a in acts),
      [(a["kind"], a["why"]) for a in acts])
for dev in ("iphone8", None):
    acts = other_acts(_selfb, dev)
    check(f"同一張、{dev or '沒給裝置'} -> 照舊選「其他」第一位（階級：75）", acts[3]["kind"] == "tap" and "階級：75" in acts[3]["why"] and at(acts[3], 0.45, 0.7551 + 0.035, 0.001),
          [(a["kind"], a["why"]) for a in acts])
acts = other_acts([i for i in H1 if not (_cut0 - 0.005 <= i["y"] < _oth - 0.005)], "iphonexs")
check("XS：「其他」第一位是別人（9 A02，沒改名）-> 照常點階級：75 (0.45, 0.790)", at(acts[3], 0.45, 0.7551 + 0.035, 0.001), acts[3])
# 其他裝置：所有既有 fixtures 裡的選擇幫手頁，HELPER_TAP_MAX 有沒有 XS 結果都一模一樣（XS 的限制不影響別台）
_hfx = []
for _p in sorted(glob.glob(os.path.join(HERE, "fixtures", "**", "*.vision.json"), recursive=True)):
    try:
        with open(_p, encoding="utf-8") as _f:
            _it = json.load(_f)
    except (OSError, ValueError):
        continue
    if isinstance(_it, list) and _it and isinstance(_it[0], dict) and "y" in _it[0] and any("選擇幫手" in str(i.get("text", "")) for i in _it):
        _hfx.append(_it)


def _helper_run(items, dev):
    m = {"acc": {"target": JG("超究極•兵")}}
    if dev:
        m["dev"] = dev
    return [E.T.helper_step(items, m) for _ in range(6)]


_diff = []
for _it in _hfx:
    for d in ("iphone8", "iphone7", "ipad", "main16pm", None):
        with_lim = _helper_run(_it, d)
        _old = dict(E.T.HELPER_TAP_MAX)
        E.T.HELPER_TAP_MAX.clear()
        try:
            without = _helper_run(_it, d)
        finally:
            E.T.HELPER_TAP_MAX.update(_old)
        if with_lim != without:
            _diff.append(d)
check(f"既有選擇幫手頁 fixtures {len(_hfx)} 張 × 非 XS 裝置：有沒有 HELPER_TAP_MAX 結果完全一樣", len(_hfx) >= 5 and not _diff, (len(_hfx), _diff))

print()
print("全部通過" if not FAILS else f"{len(FAILS)} 項失敗：{FAILS}")
sys.exit(1 if FAILS else 0)
