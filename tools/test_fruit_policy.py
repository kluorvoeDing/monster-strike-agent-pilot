"""
英雄果實的判讀、決定、選取流程（ms/screens/fruit.py）：用真實的果實頁重播，選取的部分用「手動重建」的假遊戲跑。

  python3 tools/test_fruit_policy.py

真實畫面：tools/fixtures/bond/{fruit2,live1105,live1106,live1107,20261104-224806}、tools/fixtures/temple/live0101（2027-01-01）。
沒有真實畫面、只能手動重建的（名稱寫「手動重建」）：新掉的特級EL、點一列一列選、選完目標之後的視窗順序。
"""
import atexit
import base64
import json
import os
import shutil
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "tools"), ROOT]
_TMP = tempfile.mkdtemp()
atexit.register(shutil.rmtree, _TMP, True)
for _k in ("MS_LOCK_DIR", "MS_SHOTS_DIR", "MS_CONSOLE_DATA"):
    os.environ[_k] = os.path.join(_TMP, _k)
    os.makedirs(os.environ[_k])
import no_phone  # noqa: E402
no_phone.install()
from PIL import Image, ImageDraw  # noqa: E402
from ms.core.devices import GAME_RECTS  # noqa: E402
from ms.screens import common as S  # noqa: E402
from ms.screens import event as E  # noqa: E402
from ms.screens import fruit as F  # noqa: E402

FAILS = []
BOND = os.path.join(ROOT, "tools", "fixtures", "bond")
DEMO = os.path.join(BOND, "20261104-224806")
LIVE = os.path.join(ROOT, "tools", "fixtures", "temple", "live0101")


def check(name, cond, detail=""):
    print(("ok  " if cond else "FAIL"), name, "" if cond else detail)
    if not cond:
        FAILS.append(name)


def load(path, rect=(0, 0, 1, 1)):
    d = json.load(open(path, encoding="utf-8"))
    x0, y0, x1, y1 = rect
    return [dict(i, x=(i["x"] - x0) / (x1 - x0), y=(i["y"] - y0) / (y1 - y0)) for i in (d.get("items") if isinstance(d, dict) else d)
            if x0 <= i["x"] <= x1]


bond = lambda n: load(os.path.join(BOND, n + ".vision.json"))
live = lambda n: load(os.path.join(LIVE, n + ".json"))
png = lambda n: os.path.join(BOND, n + ".png")
page = lambda n: F.parse_page(bond(n), F.Pix(png(n)))
R = lambda kind, grade: {"kind": kind, "grade": grade}          # 手動重建的一列（只給 decide 用）

# ---------- 一列的判讀 ----------
n = F.norm_fruit
g = lambda t, e: n(t, e)["grade"]
check("今天的真實畫面「特級 ）」漏了 L：照效果 16% 補成 L", [g("兵命削減之力（特級 ）", "戰鬥開始時BOSS以外的敵人HP減少16%"),
                                                    g("將命削減之力（特級 ）", "戰鬥開始時BOSS的HP減少16%")] == ["L", "L"])
it47 = live("47")
pair = {F.canon_kind(i["text"].split("（")[0]): next(e["text"] for e in it47 if 0.02 < e["y"] - i["y"] < 0.05) for i in it47 if "之力（" in i["text"]}
check("同上，直接讀 47.json", {k: g(f"{k}之力（特級 ）", e) for k, e in pair.items()} == {"兵命削減": "L", "將命削減": "L"}, pair)
check("將命 17%、友擊 27.5% ＝ EL；友擊 25% ＝ L", [g("將命削減之力（特級EL）", "BOSS的HP減少17%"), g("熱血友擊之力（特級 EL）", "友情技的「威力」增加27.5%"),
                                          g("熱血友擊之力（特級L）", "友情技的「威力」增加25%")] == ["EL", "EL", "L"])
check("字和數字不一致：不明（寧可不選）", [g("熱血友擊之力（特級L）", "友情技的「威力」增加27.5%"), g("同族之絆•加擊（特級M）", "自己&同一種族的角色攻擊力提升3000"),
                                g("熱血友撃之力（特級Eり※）", "友情技的「威力」增加27.5%"), g("同族之絆•加擊（1級L）", "自己&同一種族的角色攻擊力提升3000")] == ["unknown"] * 4)
check("名字漏字（加擊速讀成加擊）、數字讀一半、另一種族群的說明：不明", [
    g("同族之絆•加擊（特級L）", "自己&同一種族的角色攻擊力提升2000、速度提升26.6"), g("戰型之絆•加命擊（特級L）", "自己＆同一戰門類型的角色HP提升1000、攻擊力提升10"),
    g("同族之絆•加擊（特級L）", "自己&同一攻擊方式的角色攻擊力提升1500"), g("將命削減之力（特級L）", "戰鬥開始時BOSS以外的敵人HP減少16%")] == ["unknown"] * 4)
check("一擊失心沒有數字：特級一律不明", g("一擊失心之力（特級L）", "擊中敵人時有極低機率讓敵人昏迷") == "unknown")
check("擊讀成聚／整／聖照樣認得；不是果實回 None", [F.canon_kind(x) for x in ("熱血友聖之力", "聚種之絆•加聚速", "同族 加擊", "同族．加擊", "愛心", "注目！")]
      == ["熱血友擊", "擊種加擊速", "同族加擊", "同族加擊", "愛心強化", None])

# ---------- 真實果實頁 ----------
p = page("fruit2/03_fruit")
check("fruit2/03：2 格、還有 2 個、整份看完、裝著 2 個特級L", (p["slots"], p["remaining"], p["complete"], p["holes"],
      [F.label(r) for r in p["rows"] if r["owner"] == "equipped"]) == (2, 2, True, False, ["擊種加擊 特級L", "同族加擊 特級L"]), p)
check("fruit2/03：下面 4 列都是新的", [r["owner"] for r in p["rows"]] == ["equipped"] * 2 + ["new"] * 4)
p = page("fruit2/04_after_yizhao")
check("fruit2/04：橘框＝第 1、2 列，選滿了", (F.selected_rows(F.Pix(png("fruit2/04_after_yizhao")), p["rows"]), p["remaining"], bool(p["select"])) == ([0, 1], None, True))
for name, idx in (("live1106/small_fruit_two_picks", [4]), ("live1106/small_fruit_two_picks_b", [4]), ("live1107/small_fruit_list_after_mistap", [4]),
                  ("live1107/small_fruit_list_after_mistap_b", [4])):
    p = page(name)
    sel = F.selected_rows(F.Pix(png(name)), p["rows"])
    check(f"{name}：橘框只有第 5 列（暗的時候也認得），和「還有N個」對得上", sel == idx and len(sel) == p["slots"] - p["remaining"], (sel, p["slots"], p["remaining"]))
p = page("live1106/small_fruit_two_picks_b")
check("two_picks_b：裝著的在第 3 列、有一格空的（不選擇英雄果實）", [r["owner"] for r in p["rows"]] == ["new", "new", "equipped", "new", "new"] and len(p["empties"]) == 1, p["rows"])
p = page("live1107/small_fruit_list_after_mistap")
check("live1107：NEW 夾在裝著的中間、捲動條沒到底＝沒看完", [r["owner"] for r in p["rows"]] == ["equipped", "new", "equipped", "equipped", "new", "new"] and p["complete"] is False)
p = page("20261104-224806/iphone8/175")
check("iphone8/175：戰型加命擊 特級、同族加擊速 特級M", [F.label(r) for r in p["rows"][1:3]] == ["同族加擊速 特級M", "戰型加命擊 特級"])
it = bond("fruit2/03_fruit")
hole = F.parse_page([i for i in it if "戰型之絆" not in i["text"]], F.Pix(png("fruit2/03_fruit")))
last = F.parse_page([i for i in it if "一擊失心" not in i["text"]], F.Pix(png("fruit2/03_fruit")))
check("有一列沒讀到（中間、最後）：看得出有漏", hole["holes"] and last["holes"])
bad = F.parse_page([i for i in it if not (i["text"] == "NEW" and i["y"] < 0.5)], F.Pix(png("fruit2/03_fruit")))
check("NEW 標籤沒讀到：卡片是灰的，不當成裝著的", bad["rows"][2]["owner"] == "unknown", bad["rows"][2])
m16 = F.parse_page(load(os.path.join(DEMO, "main16pm", "121.vision.json")))
check("main16pm/121：最上面的特級EL 沒有 NEW＝裝著的，不是掉的", m16["rows"][0]["grade"] == "EL" and m16["rows"][0]["owner"] == "equipped"
      and [r["grade"] for r in m16["rows"] if r["owner"] == "new"] == ["1級M", "1級", "1級"], m16["rows"])
m16 = F.parse_page(load(os.path.join(DEMO, "main16pm", "185.vision.json")))
check("main16pm/185：新的擊種加命 特級、兵命削減 1級", [F.label(r) for r in m16["rows"] if r["owner"] == "new"] == ["擊種加命 特級", "小小治癒 1級", "兵命削減 1級"])
ip = F.parse_page(load(os.path.join(DEMO, "ipad", "092.vision.json"), GAME_RECTS["ipad"]))
check("ipad/092：裝著 1 個＋空一格", [r["owner"] for r in ip["rows"]] == ["equipped"] + ["new"] * 4 and len(ip["empties"]) == 1 and ip["rows"][0]["grade"] == "1級L", ip["rows"])
PK = os.path.join(ROOT, "tools", "fixtures", "temple", "live0102_b07", "pick")
cf = load(os.path.join(PK, "confirm.vision.json"))
check("有變動的確認框（真實畫面）：只讀「變更後」", F.confirm_names(cf) == ["耐毒", "空"], F.confirm_names(cf))
c2 = load(os.path.join(PK, "confirm2.vision.json"))
low = [dict(i, y=i["y"] + .05) if i["y"] > .2 and i["y"] < .88 else i for i in c2]          # 手動重建：三格的框會更高（沒有真圖）
check("　兩顆的確認框（真實畫面）：名字和 OK 都讀得到；框再高一點也讀得到", [sorted(F.confirm_names(x)) == sorted(["同族加擊", "耐毒"]) and bool(F._ok(x)) for x in (c2, low)] == [True, True], F.confirm_names(c2))
check("　「變更後」沒讀到：不猜，當成沒讀到", F.confirm_names([i for i in cf if i["text"] != "變更後"]) == [])
check("　「變更前」沒讀到、「變更後」有：照樣只讀變更後", F.confirm_names([i for i in cf if i["text"] != "變更前"]) == ["耐毒", "空"])
check("　兩行都沒讀到：名字比格數多，對不上計畫", len(F.confirm_names([i for i in cf if "變更" not in i["text"]])) == 4)
check("確認框的名字：iPhone 8、主手機（3 格）、iPad（空格）", [F.confirm_names(bond("fruit2/05_after_select")), F.confirm_names(load(os.path.join(DEMO, "main16pm", "122.vision.json"))),
      F.confirm_names(load(os.path.join(DEMO, "ipad", "093.vision.json"), GAME_RECTS["ipad"]))]
      == [["擊種加擊", "同族加擊"], ["熱血友擊", "同族加命擊", "同族加擊"], ["將命削減", "空"]])

# ---------- TOP10、出現一覽（今天的真實畫面） ----------
t = F.parse_top10(live("23_top"))
check("TOP10 個別：10 名照順序（第 7 名的數字沒讀到、第 9 名和名字黏在一起）", t["tab"] == "個別" and t["rows"] == [[k] for k in
      ("熱血友擊", "同族加擊", "同族加擊速", "同族加命擊", "加速必殺", "擊種加擊", "戰型加擊", "擊種加擊速", "將命削減", "戰型加擊速")], t)
t = F.parse_top10(live("24_combo"))
check("TOP10 組合：第 1 名 3 種、第 8 名 2 種", t["tab"] == "組合" and len(t["rows"]) == 9 and t["rows"][0] == ["同族加擊", "同族加擊速", "熱血友擊"] and t["rows"][7] == ["同族加擊", "熱血友擊"], t)
t = F.parse_top10(live("49"))
check("TOP10 組合（千早）：第 7 名是 2 格放得下的", t["rows"][6] == ["同族加擊", "同族加擊速"] and not any(None in r for r in t["rows"]), t)
check("不是 TOP10 視窗：空的", F.parse_top10(live("47"))["rows"] == [])
ex = {}
for f in ("14_list", "15_list"):
    ex.update(F.parse_exclusion(live(f), F.Pix(os.path.join(LIVE, f + ".jpg"))))
LIT = {"同族加速": "L", "同族加速命": "L", "同族加命": "L", "擊種加擊": "M", "擊種加擊速": "L", "擊種加速": "L", "擊種加速命": "L", "戰型加擊": "L", "戰型加速": "L",
       "戰型加速命": "LM", "戰型加命": "L", "戰型加命擊": "L", "熱血友擊": "L", "傷害減輕": "LM", "將命削減": "L", "兵命削減": "L", "一擊失心": "LM", "加速必殺": "M",
       "耐毒": "L", "小小治癒": "L", "發財": "LM特", "超速過關": "LM", "S級別": "L"}       # 看圖抄的（14_list.jpg、15_list.jpg）
got = {k: "".join("特" if g_ == "特級" else g_ for g_, on in v.items() if on) for k, v in ex.items()}
check("出現一覽：32 種、亮的和看圖抄的一樣、亮 29＝96−67", len(ex) == 32 and {k: v for k, v in got.items() if v} == LIT
      and sum(len(v) for v in got.values()) == 29 == 96 - F.exclusion_counter(live("14_list")), got)
check("想要的已經排除：同族加擊、加速必殺（只剩特級M）", F.excluded_targets(ex, F.make_wanted([["同族加擊", "熱血友擊"], ["加速必殺"]])) == ["同族加擊", "加速必殺"])

# ---------- 決定（手動重建的組合） ----------
W = lambda *sets, **k: F.make_wanted([list(s) for s in sets], **k)
A, AS, FR_, BO, MO = "同族加擊", "同族加擊速", "熱血友擊", "將命削減", "兵命削減"
d = F.decide([R(A, "M"), R("戰型加命", "1級")], [R(A, "L"), R(MO, "特級")], W([A, AS]), 2)
check("掉了目標：先放進來，換掉同種的特級M，另一格留著", d["action"] == "pick" and [F.label(x) for x in d["final"]] == ["同族加擊 特級L", "戰型加命 1級"] and not d["goal"], d)
d = F.decide(d["final"], [R(AS, "L")], W([A, AS]), 2)
check("下一場掉了另一個：留著上一場的，集滿＝目標達成", d["goal"] and [x["kind"] for x in d["final"]] == [A, AS] and d["action"] == "pick", d)
d = F.decide(d["final"], [R(A, "L"), R(MO, "L")], W([A, AS]), 2)
check("已經集滿：不動、達成", d["action"] == "keep" and d["goal"], d)
d = F.decide([R(A, "L"), R(AS, "L")], [R(A, "EL")], W([A, AS]), 2)
check("同種的 EL 換掉 L 是升級", d["action"] == "pick" and [x["grade"] for x in d["final"]] == ["EL", "L"], d)
CH = [R(MO, "L"), R(BO, "L")]        # A11 第一位千早現在裝著的（temple/live0101/47）
d = F.decide(CH, [R(A, "EL"), R(AS, "L")], W([A, AS], allow_replace_top=False), 2)
check("設定不准換、裝著的兩個特級L 都不在目標裡：不丟、說明永遠放不進去", d["action"] == "keep" and d["blocked"] and not d["goal"], d)
d = F.decide(CH, [R(A, "EL"), R(AS, "L")], W([A, AS], allow_replace_top=True), 2)
check("明確允許才換掉裝著的特級L", d["action"] == "pick" and d["goal"] and [x["kind"] for x in d["final"]] == [A, AS], d)
d = F.decide(CH, [R(MO, "EL")], W([A, AS]), 2)
check("准換、不相干的特級L 掉了同種 EL：升級會把那一格鎖死，不升級", d["action"] == "keep" and not d["blocked"], d)
d = F.decide(CH, [R(A, "L"), R(AS, "L"), R(BO, "EL")], W([A, AS]), 2)
check("　同一頁目標也掉齊了：拿目標，湊滿", d["goal"] and [x["kind"] for x in d["final"]] == [A, AS], d)
d = F.decide([R(A, "L"), R(BO, "L")], [R(BO, "EL")], W([A, AS]), 2)
check("　差一個就湊滿時也不升級不相干的", d["action"] == "keep" and not d["blocked"], d)
d = F.decide([R(A, "L"), R(AS, "L"), R(BO, "L")], [R(BO, "EL")], W([A, AS]), 3)
check("　放得下就照樣升級", d["goal"] and sorted(x["grade"] for x in d["final"]) == ["EL", "L", "L"], d)
d = F.decide([R(A, "L"), R(FR_, "L"), R("戰型加命", "1級")], [R(AS, "L")], W([A, AS, FR_], [A, FR_]), 3)
check("湊滿兩種的小組，再掉一個就湊滿包含它的三種：要拿", d["goal"] and sorted(x["kind"] for x in d["final"]) == sorted([A, AS, FR_]), d)
d = F.decide([R(BO, "L"), R(A, "L")], [R(AS, "EL")], W([A, AS], min_grade="EL"), 2)
check("最低 EL：要丟就丟不相干的，目標種類的特級L 先留著", [x["kind"] for x in d["final"]] == [AS, A], d)
d = F.decide([R(BO, "L"), R("擊種加擊", "L"), R(MO, "L")], [R(A, "L"), R(AS, "L")], W([A, AS, FR_], ["擊種加擊", "擊種加擊速", "學習"]), 3)
check("補空格：留別組也要的，丟哪一組都不要的", [x["kind"] for x in d["final"]] == [A, AS, "擊種加擊"], d)
d = F.decide([R(BO, "L"), R(BO, "L")], [], W([A]), 2)
check("裝著兩個同種的特級L：不動", d["action"] == "keep", d)
d = F.decide([R(A, "EL"), R(BO, "EL")], [], W([A, AS]), 2)
check("說明只列真的擋路的特級EL", BO in d["blocked"] and A + " " not in d["blocked"], d)
check("耐毒「99.%」可能是 99.9：等級不明", [F.norm_fruit("耐毒之力（特級）", x)["grade"] for x in ("毒傷害減輕99.%", "毒傷害減輕99%")] == ["unknown", "L"],
      [F.norm_fruit("耐毒之力（特級）", x) for x in ("毒傷害減輕99.%", "毒傷害減輕99%")])

d = F.decide([R(A, "L"), R(AS, "L"), R("戰型加命", "1級")], [R(BO, "L"), R(MO, "L"), R(FR_, "L")], W([BO, MO, FR_], [A, AS]), 3)
check("已經湊滿一組：掉齊另一組三種也不換掉", d["goal"] and d["target"] == [A, AS] and d["action"] == "keep", d)

LOW2 = [R("戰型加命", "1級")] * 2
check("裝著兩顆同種的低級果實、沒有掉目標：不動", F.decide(LOW2, [R(BO, "L")], W([A, AS]), 2)["action"] == "keep")
d = F.decide([R(A, "1級"), R(A, "1級")], [R(A, "L")], W([A, AS]), 2)
check("　選完會少一顆、補不滿：不動，也不說湊到了", d["action"] == "keep" and not d["goal"] and len(d["final"]) == 2, d)

d = F.decide([R(A, "1級"), R(A, "1級")], [R(A, "L")], W([A]), 2)
check("　同上、只要一種：沒選就不能說目標達成", d["action"] == "keep" and not d["goal"], d)


def decide_rules(n):
    """隨機掉落連打多場：一條不合就回第一個反例。"""
    import random
    rnd, ks = random.Random(7), [A, AS, FR_, BO, MO, "學習", "發財"]
    for _ in range(n):
        slots, allow = rnd.choice((2, 3)), rnd.random() < 0.7
        w = W(*[rnd.sample(ks, rnd.randint(1, 3)) for _ in range(rnd.randint(1, 4))], allow_replace_top=allow, min_grade=rnd.choice(("L", "L", "EL")))
        eq = [R(k, rnd.choice(("1級", "特級", "M", "L", "L", "EL"))) for k in rnd.sample(ks, rnd.randint(0, slots))]
        need, best, was = F.RANK[w["min_grade"]], 0, None
        for _ in range(6):
            dr = [R(rnd.choice(ks), rnd.choice(("1級", "特級", "M", "L", "EL"))) for _ in range(rnd.randint(0, 5))]
            d = F.decide(eq, dr, w, slots)
            fin, t = d["final"], d["target"] or []
            keeps = lambda e: any(f["kind"] == e["kind"] and F._rk(f) >= F._rk(e) for f in fin)
            got = lambda rs: max([sum(any(r["kind"] == k and F._rk(r) >= need for r in rs) for k in s) for s in w["sets"] if len(s) <= slots] or [0])
            gone = [e for e in eq if F._rk(e) and not keeps(e)]
            new = [f for f in fin if not any(f is e for e in eq)]
            can = [s for s in w["sets"] if len(s) <= slots and all(any(r["kind"] == k and F._rk(r) >= need for r in eq + dr) for k in s)
                   and len(s) + sum(1 for e in eq if (F._rk(e) > 1 if allow else F._rk(e)) and e["kind"] not in s) <= slots]
            bad = ("丟掉 EL" if any(F._rk(e) > 1 for e in gone) else "不准換卻丟掉 L" if gone and not allow else "丟掉目標裡的" if any(e["kind"] in t and F._rk(e) >= need for e in gone) else
                   "沒換到目標卻丟掉 L" if gone and not any(f["kind"] in t and F._rk(f) >= need for f in new) else
                   "拿了不相干的" if any(f["kind"] not in t and not any(e["kind"] == f["kind"] and F._rk(f) > F._rk(e) >= 1 for e in eq) for f in new) else
                   "超過格數或重複" if len(fin) > slots or len({f["kind"] for f in fin}) < len(fin) else "湊得滿卻沒湊滿" if can and not d["goal"] else
                   "goal 不對" if d["goal"] != (bool(t) and all(any(f["kind"] == k and F._rk(f) >= need for f in fin) for k in t)) else
                   "途中把自己擋住" if d["blocked"] and was == "" else "倒退" if got(fin) < got(eq) and not d["goal"] else "")
            if bad:
                return bad, [F.label(x) for x in eq], [F.label(x) for x in dr], w, slots, d
            eq, was = fin, d["blocked"]
    return None


bad_ = decide_rules(8000)
check("隨機 8000 輪連打：EL 不丟、不准換就不丟 L、不丟目標、不拿不相干的、湊得滿就湊滿、不會把自己擋住、不倒退", bad_ is None, bad_)
d = F.decide(CH, [R(MO, "EL")], W([A, AS], allow_replace_top=False), 2)
check("不准換、不在目標、但同種的 EL：照樣升級", d["action"] == "pick" and sorted(x["grade"] for x in d["final"]) == ["EL", "L"], d)
d = F.decide([R(FR_, "L"), R("戰型加命", "1級")], [R(AS, "L")], W([A, AS], [AS, FR_], allow_replace_top=False), 2)
check("裝著的特級L 擋住第一組：用排後面、放得下的那一組", d["target"] == [AS, FR_] and d["goal"], d)
d = F.decide([R("戰型加命", "1級")] * 2, [R(A, "L")], W([A, AS, FR_], [A, FR_]), 2)
check("3 種的組合 2 格放不下：用第二組", d["target"] == [A, FR_] and d["action"] == "pick", d)
d = F.decide([], [R(BO, "L")], W([A, FR_], [BO, FR_]), 2)
check("第一組沒有進展、後面的組合掉了一個：先拿，不放掉", d["action"] == "pick" and d["target"] == [BO, FR_] and [x["kind"] for x in d["final"]] == [BO], d)
d = F.decide([], [R(BO, "L"), R(A, "L")], W([A, FR_], [BO, FR_]), 2)
check("湊到的數量一樣：照順序，排前面的優先", d["target"] == [A, FR_] and [x["kind"] for x in d["final"]] == [A], d)
d = F.decide([R(BO, "L"), R("戰型加命", "1級")], [R(A, "L")], W([A, FR_], [BO, FR_]), 2)
check("正在湊後面那組，掉了前面那組的一種：一樣多，不把已經湊到的換掉", BO in [x["kind"] for x in d["final"]] and d["target"] == [BO, FR_], d)
d = F.decide(CH, [R(A, "L")], W([A, AS]), 2)
check("預設准換：先換掉一個不在目標裡的特級L，另一個留到要用那一格", d["action"] == "pick" and len(d["final"]) == 2 and [x["kind"] for x in d["final"]][0] == A and d["final"][1] in CH and not d["goal"], d)
d = F.decide(CH, [R("發財", "EL"), R(AS, "M")], W([A, AS]), 2)
check("　掉的不是目標、或等級不夠：不換", d["action"] == "keep" and not d["blocked"], d)
EL2 = [R(MO, "EL"), R(BO, "EL")]
d = F.decide(EL2, [R(A, "EL"), R(AS, "L")], W([A, AS]), 2)
check("裝著的特級EL 就算准換也不丟；兩格都是 EL：說明放不進去", d["action"] == "keep" and "特級EL" in d["blocked"], d)
d = F.decide([R(MO, "EL"), R(BO, "L")], [R(A, "L")], W([A, FR_], [MO, A]), 2)
check("一格 EL、一格特級L：EL 留著，只換特級L，湊放得下的那組", d["goal"] and [x["kind"] for x in d["final"]] == [MO, A], d)
d = F.decide([R(A, "L"), R(AS, "L")], [R(BO, "L"), R(FR_, "L")], W([BO, FR_], [A, AS]), 2)
check("已經湊滿一組：不換成另一組", d["action"] == "keep" and d["goal"], d)
d = F.decide([R(A, "L")], [R(BO, "L")], W([A, FR_], [BO, FR_]), 2)
check("已經在湊第一組：不拿別組的，留著空格", d["action"] == "keep" and d["target"] == [A, FR_], d)
d = F.decide([R(A, "L")], [R(BO, "L")], W([A, FR_], [BO, FR_], allow_replace_top=True), 2)
check("　准換掉特級L 也一樣：數量沒有變多就不換來換去", d["action"] == "keep", d)
check("全部都放不下：說明", "放不下" in F.decide(CH, [], W([A, AS, FR_]), 2)["blocked"])
check("等級不明的目標：不選", F.decide([R("戰型加命", "1級")], [R(A, "unknown")], W([A]), 1)["action"] == "keep")
check("裝著的不明：不動", F.decide([R("戰型加命", "unknown")], [R(A, "L")], W([A]), 1)["action"] == "keep")
check("最低 EL：特級L 不拿", F.decide([R("戰型加命", "1級")], [R(A, "L")], W([A], min_grade="EL"), 1)["action"] == "keep")
d = F.decide([R(A, "L"), R("戰型加命", "1級")], [R(AS, "EL")], W([A, AS], min_grade="EL"), 2)
check("最低 EL：裝著的特級L 也不丟", [F.label(x) for x in d["final"]] == ["同族加擊速 特級EL", "同族加擊 特級L"] and not d["goal"], d)
for bad_ in ([], [["不存在"]], [[A, A]], [[A, AS, FR_, BO]]):
    try:
        F.make_wanted(bad_)
        check(f"不合格的設定要擋：{bad_}", False)
    except ValueError:
        check(f"不合格的設定要擋：{bad_}", True)

# ---------- 2027-01-01 20:58 實跑的果實頁（原生神殿，選取模式上線前第一張，只有 5 列） ----------
RUN = os.path.join(ROOT, "tools", "fixtures", "temple", "live0101_run")
pg = F.parse_page(load(os.path.join(RUN, "fruit_page.vision.json")), F.Pix(os.path.join(RUN, "fruit_page.png")))
check("實跑的果實頁：2 格、5 列都認得、裝著的和新的分得出來、整份看完", (pg["slots"], pg["remaining"], pg["complete"], pg["holes"]) == (2, 2, True, False)
      and [(F.label(r), r["owner"]) for r in pg["rows"]] == [("兵命削減 特級L", "equipped"), ("將命削減 特級L", "equipped"), ("戰型加命 特級", "new"), ("戰型加速 1級", "new"), ("同族加擊速 1級", "new")]
      and not F.selected_rows(F.Pix(os.path.join(RUN, "fruit_page.png")), pg["rows"]), pg)
B07 = os.path.join(ROOT, "tools", "fixtures", "temple", "live0102_b07", "fruit_page")      # 2027-01-02 00:14 實跑，兩格都空
pg = F.parse_page(load(B07 + ".vision.json"), F.Pix(B07 + ".png"))
check("兩格都空（真實畫面）：4 顆新的＋兩列「不選擇英雄果實」，整份看完、沒有漏讀", (pg["slots"], pg["remaining"], pg["complete"], pg["holes"], len(pg["empties"])) == (2, 2, True, False, 2)
      and [(F.label(r), r["owner"]) for r in pg["rows"]] == [("小小治癒 1級", "new"), ("戰型加速命 1級", "new"), ("擊種加速 1級", "new"), ("擊種加擊速 1級", "new")]
      and not any(F.bordered(F.Pix(B07 + ".png"), e["y"]) for e in pg["empties"]), pg)
check("淡入的果實頁、真的動畫：亮暗和字分得出來", F.fruit_words(load(os.path.join(RUN, "fruit_fade.vision.json"))) and not F.fruit_words(load(os.path.join(RUN, "egg_anim.vision.json")))
      and F.dark(F.Pix(os.path.join(RUN, "fruit_fade.jpg"))) and not F.dark(F.Pix(os.path.join(RUN, "egg_anim.jpg"))))

# ---------- 走流程：觀察模式用真實的 fruit2 五張 ----------
CLOCK = [1000.0]
KEY = "1 羈絆主力/A11 (771011168)"


FACE = base64.b64encode(bytes(i * 37 % 251 for i in range(26 * 22 * 3))).decode()
BIND = {"team": "隊伍1", "leader": "千早", "face": FACE}


def policy(mode="observe", wanted=None, shot=None, **kw):
    """選取模式：組合綁定隊伍1 千早，這一場也是這一隊這一隻打的（出擊時寫在 st）；對不上的在 test_temple_nav 測。"""
    F.pending_clear(KEY)
    logs, saved = [], []
    if mode == "pick":
        wanted, kw = dict(wanted or {}, **BIND), dict({"st": {"team": "隊伍1", "face": FACE}}, **kw)
    return dict({"key": KEY, "mode": mode, "wanted": wanted or {}, "png": shot, "clock": lambda: CLOCK[0], "log": logs.append,
                 "save": lambda tag, info: saved.append(info), "logs": logs, "saved": saved}, **kw)


def real_flow(pol, names, limit=80):
    """真實畫面依序播放：點一下才換下一張。回傳每次點的說明。"""
    i, whys, mem, cur = [0], [], {"acc": {"fruit_policy": pol}}, {}
    pol["png"] = lambda: png(names[i[0]])
    for _ in range(limit):
        items = bond(names[i[0]])
        sc = S.classify(items)
        F.note_screen(sc, mem)
        a = S.common_step(sc, items, mem)
        cur = a
        CLOCK[0] += 1.0
        if a["kind"] == "stop":
            break
        if a["kind"] == "tap":
            whys.append((a["why"], round(a["x"], 2), round(a["y"], 2)))
            if i[0] + 1 == len(names):
                break
            i[0] += 1
    return whys, cur, mem


FLOW = ["fruit2/03_fruit", "fruit2/04_after_yizhao", "fruit2/05_after_select", "fruit2/06_after_confirm"]
pol = policy()
whys, a, mem = real_flow(pol, FLOW)
check("觀察模式（真實畫面）：依照原樣 → 選定此能力 → 確認 OK → 已替換 OK", [w[0].split("：")[1][:4] for w in whys] == ["依照原樣", "選定此能", "確認框", "已替換／"]
      and [w[1:] for w in whys] == [(0.5, 0.91), (0.49, 0.91), (0.82, 0.69), (0.5, 0.63)], whys)
check("　走完以前標記留著，回到選單才清掉", F.pending_get(KEY) is not None and not F.outcome(pol)["completed"])
F.note_screen("home", mem)
check("　回到主選單：標記清掉、算走完；觀察模式不會說達成", F.pending_get(KEY) is None and F.outcome(pol)["completed"] and not F.outcome(pol)["goal"])
check("　每一顆都記下來", len(pol["saved"]) == 1 and len(pol["saved"][0]["rows"]) == 6 and any("掉了 傷害減輕 1級L" in x for x in pol["logs"]), pol["logs"])
pol = policy("pick", W(["同族加擊", "擊種加擊"]))
whys, a, mem = real_flow(pol, FLOW)
F.note_screen("temple_list", mem)
check("選取模式、已經裝著目標（真實畫面）：留著、走完、目標達成", len(whys) == 4 and F.outcome(pol)["goal"] and not F.outcome(pol)["blocked"], (whys, F.outcome(pol)))
pol = policy("observe", W(["同族加擊", "擊種加擊"]))
whys, a, mem = real_flow(pol, FLOW)
F.note_screen("temple_list", mem)
check("觀察模式有寫想要的組合、也剛好裝著：還是不會說達成（不會提早結束）", F.outcome(pol)["completed"] and not F.outcome(pol)["goal"], F.outcome(pol))
pol = policy("pick", W(["同族加擊", "擊種加擊"]))
whys, a, mem = real_flow(pol, [FLOW[0], FLOW[3]])
F.note_screen("temple_list", mem)
check("沒經過這一輪的確認就跳「已替換」：不知道換成什麼，不說達成", F.outcome(pol)["completed"] and not F.outcome(pol)["goal"], F.outcome(pol))
pol = policy("pick", W([A]))
whys, a, mem = real_flow(pol, ["live1107/small_fruit_list_after_mistap"])
check("清單頁沒有按鈕、有一列被誤選（真實畫面）：只點那一列取消", len(whys) == 1 and "取消誤選" in whys[0][0] and abs(whys[0][2] - 0.69) < 0.01, (whys, a))
pol = policy()
whys, a, mem = real_flow(pol, ["fruit2/05_after_select"])
check("沒核對過橘框就出現確認框（真實畫面）：不按 OK、停", whys == [] and a["kind"] == "stop", (whys, a))
mem = {"acc": {"fruit_policy": policy(shot=lambda: png("fruit2/03_fruit"))}}
it = bond("fruit2/03_fruit") + [{"text": "OK", "x": 0.5, "y": 0.6}, {"text": "要重新抽選嗎？", "x": 0.5, "y": 0.5}]
ks = [S.common_step(S.classify(it), it, mem)["kind"] for _ in range(4)]
check("果實頁上有沒看過的視窗（手動重建）：不點、停", S.classify(it) == "fruit_popup" and ks == ["wait"] * 3 + ["stop"], ks)
mem = {"acc": {"fruit_policy": policy(shot=lambda: png("fruit2/04_after_yizhao"))}}
it = bond("live1105/small_fruit_reset")
a = S.common_step(S.classify(it), it, mem)
check("選定之前的「已重置」通知（真實畫面）：按 OK，不算選完", a["kind"] == "tap" and mem["acc"]["fruit_policy"]["st"].get("phase") is None and not mem.get("fruit_done"), a)
old = {}
a = S.common_step("fruit", load(os.path.join(DEMO, "main16pm", "121.vision.json")), old)
check("沒有 fruit_policy（刷羈絆）：照舊點特級EL", a["kind"] == "tap" and "特級EL" in a["why"], a)
for mode in F.MODES:
    mem = {"acc": {"fruit_policy": policy(mode, W([A]), shot=lambda: None)}}
    ks = [S.common_step("fruit", load(os.path.join(DEMO, "main16pm", "121.vision.json")), mem) for _ in range(6)]
    check(f"{mode}：舊的「點特級EL」走不到；沒有截圖不點、停", not any(k["kind"] == "tap" for k in ks) and ks[-1]["kind"] == "stop", ks)


BASE = Image.open(png("fruit2/03_fruit")).convert("RGB")
EMPTY = ("不選擇英雄果實", "", "", True)


# ---------- 走流程：假遊戲（手動重建：底圖是 fruit2/03 真圖，字、NEW、橘框照狀態畫上去） ----------
class MemPix(F.Pix):
    """也收已經在記憶體裡的圖。"""

    def __init__(self, png, rect=(0, 0, 1, 1)):
        if isinstance(png, Image.Image):
            self.im, self.rect = png, rect
        else:
            super().__init__(png, rect)


F.Pix = MemPix


class Game:
    """一頁果實。rows：[(名字, 等級, 效果, 裝著的?)…]。點一列＝選／取消；選滿才有「選定此能力」。
    dead：點了沒反應的列；confirm_bad：確認框顯示別的名字；dim：橘框每幾張暗到看不見。
    wire：{點的列: 實際亮的列}；warp(狀態, 這個狀態的第幾張, 字) → 改過的字（第 1 張起算）；box_wrong：選滿後第幾張起，第一個橘框跑到別列；pages：幾頁果實；hide：選了也不亮框的列。
    名字是「不選擇英雄果實」的列＝空的那一格。
    7 列以上可以捲動（列、被切掉的列、捲動條的位置照 live0102_b07/scroll 量的）：slide(第幾次拖) → 這次只動幾倍（0＝沒反應）；
    slip：{第幾次拖: 第幾列}＝這次拖曳被當成點了那一列（不捲）；off：一開始捲了多少；jump：點了之後捲動位置跳回最上面。"""
    Y = [0.303 + 0.0967 * k for k in range(6)]

    def __init__(self, rows, slots=2, dead=(), confirm_bad=None, dim=0, more=False, popup="replaced", wire=None, warp=None, box_wrong=0, pages=1, hide=(), slide=None, slip=None, off=0.0, jump=False):
        self.slide, self.slip, self.off, self.jump, self.drags, self.kept, self.picked = slide, slip or {}, off, jump, [], False, None
        self.hide = hide
        self.wire, self.warp, self.box_wrong, self.pages, self.look_n, self.look_of = wire or {}, warp, box_wrong, pages, 0, None
        self.rows, self.slots, self.dead, self.confirm_bad, self.dim, self.more, self.popup = rows, slots, dead, confirm_bad, dim, more, popup
        self.sel, self.state, self.n, self.taps, self.final = [], "page", 0, [], None
        self.files = {}          # 一樣的畫面只畫一次
        self.off = min(self.off, self.span())

    def shot(self):
        lit = self.sel
        if self.box_wrong and len(self.sel) == self.slots and self.look_n >= self.box_wrong:
            lit = self.sel[1:] + [next(j for j in range(len(self.rows)) if j not in self.sel)]
        lit = tuple(sorted(k for k in lit if k not in self.hide and not (self.dim and self.n % self.dim == 0)))
        long, key = len(self.rows) > 6, (lit, round(self.off, 4))
        if key in self.files:
            return self.files[key]
        im = BASE.copy()
        if long:
            return self.long_shot(im, lit, key)
        dr = ImageDraw.Draw(im)
        for k in range(6):
            y = self.Y[k] * 1334
            if k < len(self.rows):
                dr.rectangle((16, y - 20, 30, y - 2), fill=(147, 200, 226) if self.rows[k][3] else (131, 133, 138))
            else:
                dr.rectangle((0, y - 20, 620, y + 90), fill=(7, 22, 31))
            if k in lit:
                dr.rectangle((6, y - 20, 13, y + 70), fill=(80, 46, 30))
        if self.more:
            dr.rectangle((725, 980, 740, 1090), fill=(2, 8, 11))
        self.files[key] = tempfile.mktemp(suffix=".png", dir=_TMP)
        im.save(self.files[key], compress_level=1)
        return self.files[key]

    def at(self, k):
        """第 k 列名字現在的 y。"""
        return 0.3021 + 0.0968 * k - self.off

    def span(self):
        """最多能捲多少。"""
        return max(0.0, 0.0968 * (len(self.rows) - 6) + 0.0097)

    def long_shot(self, im, lit, key):
        dr, h = ImageDraw.Draw(im), 1334
        dr.rectangle((0, 345, 749, 1133), fill=(7, 22, 31))
        for k, r in enumerate(self.rows):
            y, cut = self.at(k), lambda v: min(max(int(v * h), 345), 1132)
            if y + .05 > .259 and y - .0225 < .849:
                dr.rectangle((16, cut(y - .0225), 574, cut(y + .05)), fill=(147, 200, 226) if r[3] else (131, 133, 138))
                if k in lit:
                    dr.rectangle((6, cut(y - .0225), 13, cut(y + .05)), fill=(80, 46, 30))
        size = 0.5495 ** 2 / (0.5595 + 0.0968 * (len(self.rows) - 6))
        a = 0.2766 + (0.5495 - size) * self.off / self.span()
        dr.rectangle((722, round(a * h), 742, round((a + size) * h)), fill=(160, 160, 160))
        self.files[key] = im              # 捲動的畫面很多張：直接給圖，不存檔（MemPix）
        return im

    def drag(self, a, b, ms):
        assert a[0] == b[0] == 0.5 and ms == 700, (a, b, ms)
        assert self.state == "page" and not self.kept, "按了「依照原樣」或確認框出來之後還在拖"
        assert any(self.at(k) - .02 <= a[1] <= self.at(k) + .047 for k in range(len(self.rows))), f"起點不在卡片上：{a}"
        self.drags.append((a[1], b[1]))
        n = len(self.drags)
        if n in self.slip:
            return self.touch(self.slip[n])
        self.off = min(max(self.off + (a[1] - b[1]) * (self.slide(n) if self.slide else 1), 0.0), self.span())

    def items(self):
        now = (self.state, len(self.sel))
        self.look_n, self.look_of = self.look_n + 1 if now == self.look_of else 1, now
        out = self.page()
        return self.warp("full" if self.state == "page" and len(self.sel) == self.slots else self.state, self.look_n, out) if self.warp else out

    def page(self):
        self.n += 1
        T = lambda t, x, y: {"text": t, "x": x, "y": y}
        if self.state == "menu":
            return json.load(open(os.path.join(LIVE, "18_gensei.json"), encoding="utf-8"))
        if self.state == "popup":
            return bond("fruit2/06_after_confirm") if self.popup == "replaced" else bond("live1105/small_fruit_reset")
        head = [T("英雄果實", .139, .136), T("24/96", .436, .151), T("TOP10", .592, .162), T(f"英雄果實{self.slots}個選擇！", .179, .216), T("13", .883, .218)]
        if self.state == "confirm":
            nm = lambda ks: ["沒有英雄果實" if self.rows[k][0] == EMPTY[0] else self.rows[k][0].replace("之絆", "").replace("之力", "") for k in ks]
            names, was = self.confirm_bad or nm(sorted(self.sel)), [k for k, r in enumerate(self.rows) if r[3]][:self.slots]
            line = lambda ns, y: [T(t, .3 + .4 * k, y) for k, t in enumerate(ns)]
            # 有變動時分成「變更前」「變更後」兩排（真實畫面 live0102_b07/pick/confirm），沒有變動只有一排
            mid = line(names, .499) if sorted(nm(self.sel)) == sorted(nm(was)) else (
                [T("變更前", .124, .375)] + line(nm(was), .43) + [T("變更後", .125, .465)] + line(names, .52))
            return head + [T("確定選擇這個英雄果實嗎？", .499, .346)] + mid + [
                T("未食用的英雄果實", .5, .555), T("自下次遊玩起將列入出現對象外", .5, .583), T("返回", .177, .69), T("OK.", .821, .69), T("存入剩下的", .213, .911), T("選定此能力", .493, .911)]
        out = list(head)
        for k, (name, grade, eff, on) in enumerate(self.rows):
            if len(self.rows) > 6:            # 被切掉的字讀不到
                y = self.at(k)
                see = lambda t, x, yy: [T(t, x, yy)] if .264 <= yy <= .845 else []
                out += see(name, .264, y + .012) if name == EMPTY[0] else see(f"{name}（{grade}）", .33, y) + see(eff, .43, y + .025) + ([] if on else see("NEW", .089, y - .029))
                continue
            if name == EMPTY[0]:
                out.append(T(name, .264, self.Y[k] + .012))
                continue
            out += [T(f"{name}（{grade}）", .33, self.Y[k]), T(eff, .43, self.Y[k] + .025)] + ([] if on else [T("NEW", .089, self.Y[k] - .029)])
        left = self.slots - len(self.sel)
        if left:
            out.append(T(f"還有{left}個", .627, .217))
        if left == self.slots:
            out.append(T("依照原樣", .496, .911))
        elif not left:
            out += [T("存入剩下的", .212, .911), T("選定此能力", .493, .91)]
        return out

    def tap(self, x, y):
        self.taps.append((round(x, 3), round(y, 3)))
        assert x < 0.75 or self.state == "confirm", f"點到瓶子／勾選欄：{x, y}"
        if self.state == "popup":
            self.pages -= 1
            self.state, self.sel, self.kept, self.off = "page" if self.pages else "menu", [], False, 0.0
        elif self.state == "confirm" and self.popup == "lost":
            self.state, self.sel = "page", []
        elif self.state == "confirm":
            self.picked = sorted(self.sel)
            self.state, self.final = "popup", [self.rows[k][0] + self.rows[k][1] for k in sorted(self.sel)]
        elif y > 0.88:
            assert x > 0.4, "點到存入剩下的"
            if len(self.sel) == self.slots:
                self.state = "confirm"
            elif not self.sel:
                self.sel, self.kept = [k for k, r in enumerate(self.rows) if r[3]], True
        else:
            at = self.at if len(self.rows) > 6 else self.Y.__getitem__
            k = min(range(len(self.rows)), key=lambda k: abs(at(k) - y))
            assert abs(at(k) - y) < .02 and at(k) >= .2815 and at(k) + .05 <= .849, f"點到被切掉的列：{k, y}"
            self.touch(self.wire.get(k, k))
            if self.jump:
                self.off = 0.0

    def touch(self, k):
        if k in self.sel:
            self.sel.remove(k)
        elif k not in self.dead and len(self.sel) < self.slots:
            self.sel.append(k)


def run(game, mode, wanted, limit=160, temple=False, **kw):
    """temple：走神殿真正的 step（認不出的畫面只等不點），不是只走 common_step。"""
    pol = policy(mode, wanted, shot=game.shot, **kw)
    mem, last = {"acc": {"fruit_policy": pol}}, {}
    if temple:
        mem["acc"]["target"] = E.STAGES["temple_gensei"]
        mem.update(battled=True, cleared=True)
    for _ in range(limit):
        items = game.items()
        sc = (E.TEMPLE if temple else S).classify(items)
        F.note_screen("temple_list" if game.state == "menu" else sc, mem)
        if game.state == "menu":
            break
        last = (E.temple_step if temple else S.common_step)(sc, items, mem)
        CLOCK[0] += 1.2
        if last["kind"] == "stop":
            break
        if last["kind"] == "tap":
            game.tap(last["x"], last["y"])
        if last["kind"] == "swipe":
            game.drag(last["from"], last["to"], last["ms"])
    return F.outcome(pol), last, pol


ATK, SPD = "自己&同一種族的角色攻擊力提升", "自己&同一種族的角色攻擊力提升2000、速度提升26.6"
E1, E2 = ("戰型之絆•加命", "1級", "自己&同一戰鬥類型的角色HP提升200", True), ("同族之絆•加擊速", "特級L", SPD, True)
NEL, NL, JUNK = ("同族之絆•加擊", "特級EL", ATK + "3300", False), ("同族之絆•加擊", "特級", ATK + "3000", False), ("發財之力", "1級", "冒險獎勵的「獲得金幣」增加20%", False)
WANT = W([A, AS])
g_ = Game([NEL, E2, E1, JUNK])
o, a, pol = run(g_, "pick", WANT)
check("手動重建：掉了特級EL → 先點裝著的、再點新的、核對、確認；目標達成", g_.final == ["同族之絆•加擊特級EL", "同族之絆•加擊速特級L"] and o["goal"] and o["completed"]
      and [t[1] for t in g_.taps] == [0.4, 0.303, 0.91, 0.69, 0.625] and F.pending_get(KEY) is None, (g_.taps, g_.final, o, a))
g_ = Game([NEL, E2, E1, JUNK], dim=3)
o, a, pol = run(g_, "pick", WANT)
check("手動重建：橘框一明一暗：不會重複點（重點會變成取消）", g_.final and [t[1] for t in g_.taps] == [0.4, 0.303, 0.91, 0.69, 0.625], (g_.taps, a))
g_ = Game([NEL, E2, E1, JUNK])
o, a, pol = run(g_, "observe", WANT)
check("手動重建：觀察模式看到目標 EL 也只留著原本的、日誌寫出來", g_.final == ["同族之絆•加擊速特級L", "戰型之絆•加命1級"] and any("特級EL" in x for x in pol["logs"]), (g_.final, pol["logs"]))
g_ = Game([NL, E2, E1, JUNK], popup="reset")
o, a, pol = run(g_, "pick", WANT)
check("手動重建：「特級」漏字、數字是 L 也選得到；吃新果實後跳「已重置」也算走完", g_.final and o["goal"] and o["completed"], (g_.final, o, a))
g_ = Game([NEL, E2, E1, JUNK], confirm_bad=["戰型•加命", "同族•加擊速"])
o, a, pol = run(g_, "pick", WANT)
check("手動重建：確認框名字不一樣：不按 OK、停、標記留著", a["kind"] == "stop" and g_.final is None and g_.state == "confirm" and F.pending_get(KEY)["mode"] == "pick", (a, g_.taps))
g_ = Game([NEL, E2, E1, JUNK], dead=(1,))
o, a, pol = run(g_, "pick", WANT)
check("手動重建：裝著的那列點了沒反應：點 2 次就停，不選定", a["kind"] == "stop" and g_.final is None and len(g_.taps) == 2 and F.pending_get(KEY), (a, g_.taps))
g_ = Game([NEL, E2, E1, JUNK, JUNK, JUNK], more=True)
o, a, pol = run(g_, "pick", WANT)
check("手動重建：清單沒看完 → 留著原本的、日誌寫明", g_.final == ["同族之絆•加擊速特級L", "戰型之絆•加命1級"] and not o["goal"] and any("沒有看完" in x for x in pol["logs"]), (g_.final, pol["logs"]))
g_ = Game([NEL, E2, E1, JUNK, JUNK, JUNK], more=True)
o, a, pol = run(g_, "pick", dict(WANT, unread="stop"))
check("手動重建：同上，設定 unread=stop → 一下都不點、停給使用者選", a["kind"] == "stop" and g_.taps == [], (a, g_.taps))
g_ = Game([("同族之絆•加擊", "特級Eり", ATK + "3300", False), E2, E1])
o, a, pol = run(g_, "pick", WANT)
check("手動重建：想要的種類等級讀壞：留著原本的", g_.final == ["同族之絆•加擊速特級L", "戰型之絆•加命1級"], (g_.final, a))
g_ = Game([("兵命削減之力", "特級", "戰鬥開始時BOSS以外的敵人HP減少16%", True), ("將命削減之力", "特級", "戰鬥開始時BOSS的HP減少16%", True), NEL])
o, a, pol = run(g_, "pick", W([A, AS], allow_replace_top=False))
check("手動重建：設定不准換，A11 現在的兩個特級L 擋住：留著、走完、回報達不到", g_.final and "兵命削減之力特級" in g_.final and o["blocked"] and o["completed"], (g_.final, o))

# ---------- 按「選定此能力」、確認框 OK 之前的守門：一個一個弄壞，看它停在哪裡（手動重建；看「點了什麼」，不只看結果） ----------
SEL, OKB, ROW = (0.493, 0.91), (0.821, 0.69), lambda g, k: (0.33, round(g.Y[k], 3))
NLOW = ("同族之絆•加擊", "1級", ATK + "1000", False)       # 和 NEL 同種、等級低：確認框的名字一模一樣，只有橘框分得出來


def warp(state, text, new, frm=1, to=999):
    """這個狀態的第 frm～to 張，把有 text 的字換成 new（None＝拿掉；text 是 "" ＝加上 new 這一項）。"""
    def f(now, n, items):
        if now != state or not frm <= n <= to:
            return items
        return items + [new] if not text else [dict(i, text=i["text"].replace(text, new)) if text in i["text"] else i for i in items if new is not None or text not in i["text"]]
    return f


g_ = Game([NEL, E2, E1, NLOW], wire={0: 3})
o, a, pol = run(g_, "pick", WANT)
check("手動重建：點特級EL 卻亮到同種的 1級：不按選定、停（確認框的名字分不出來，只能靠橘框）", a["kind"] == "stop" and "計畫以外" in a["why"] and g_.taps == [ROW(g_, 1), ROW(g_, 0)] and F.pending_get(KEY), (a, g_.taps))
g_ = Game([NEL, E2, E1, NLOW], box_wrong=2)
o, a, pol = run(g_, "pick", WANT)
check("手動重建：選滿後橘框只有第 1 張是對的：不按選定、停", a["kind"] == "stop" and SEL not in g_.taps and g_.final is None, (a, g_.taps))
g_ = Game([NEL, E2, E1, JUNK], warp=warp("confirm", "同族•加擊", "戰型•加擊", frm=2))
o, a, pol = run(g_, "pick", WANT)
check("手動重建：確認框的名字只有第 1 張是對的：不按 OK、停", a["kind"] == "stop" and OKB not in g_.taps and g_.state == "confirm", (a, g_.taps))
g_ = Game([NEL, E2, E1, JUNK], warp=warp("full", "", {"text": "還有1個", "x": .627, "y": .217}))
o, a, pol = run(g_, "pick", WANT)
check("手動重建：橘框都對、但一直寫「還有1個」：不按選定、停", a["kind"] == "stop" and SEL not in g_.taps and len(g_.taps) == 2, (a, g_.taps))
for name, old_, new_ in (("等級", "特級EL", "1級"), ("種類", "同族之絆•加擊（", "同族之絆•加命（")):
    g_ = Game([NEL, E2, E1, JUNK], warp=warp("full", old_, new_))
    o, a, pol = run(g_, "pick", WANT)
    check(f"手動重建：選滿之後要選的那一列{name}變了：不按選定、停", a["kind"] == "stop" and SEL not in g_.taps and len(g_.taps) == 2, (a, g_.taps))
KEPT = ["同族之絆•加擊速特級L", "戰型之絆•加命1級"]
BADG = ("熱血友擊之力", "特級Eり", "友情技的「威力」增加27.5%", False)
for name, rows, want_, say in (("想要的種類有一個等級讀壞、另一個讀得清楚", [NEL, BADG, E2, E1], W([A, AS], [FR_]), "等級對不上"),
                               ("有認不得的果實", [NEL, ("神奇之力", "特級L", "不明", False), E2, E1], WANT, "認不得的果實")):
    g_ = Game(rows)
    o, a, pol = run(g_, "pick", want_)
    check(f"手動重建：{name}：留著原本的、日誌寫明", g_.final == KEPT and not o["goal"] and any(say in x for x in pol["logs"]), (g_.final, pol["logs"]))
for name, rows in (("想要的種類等級一直讀壞", [BADG, E2, E1]), ("有認不得的果實", [("神奇之力", "特級L", "不明", False), E2, E1])):
    g_ = Game(rows)
    o, a, pol = run(g_, "pick", dict(W([A, AS], [FR_]), unread="stop"))
    check(f"手動重建：6 列以下、{name}、設定寫看不清楚就停：一下都不點", a["kind"] == "stop" and g_.taps == [], (a, g_.taps))
g_ = Game([NEL, E2, E1, JUNK], warp=lambda now, n, items: [i for i in items if not (i["text"] == "NEW" and i["y"] > 0.5)])
o, a, pol = run(g_, "pick", WANT)
check("手動重建：有一列分不出是裝著的還是新掉的（卡片灰色、沒有 NEW）：不拿新的、日誌寫明是哪一列", "同族之絆•加擊特級EL" not in (g_.final or []) and not o["goal"]
      and any("分不出" in x and "發財" in x for x in pol["logs"]), (g_.final, g_.taps, pol["logs"]))
g_ = Game([NEL, E2, E1, JUNK, JUNK], warp=lambda now, n, items: [i for i in items if not (now != "confirm" and abs(i["y"] - Game.Y[3]) < 0.03)])
o, a, pol = run(g_, "pick", WANT)
check("手動重建：中間有一列整列沒讀到：留著原本的、日誌寫明", g_.final == KEPT and any("沒有看完" in x for x in pol["logs"]), (g_.final, pol["logs"]))
# 空幾格就有幾列「不選擇英雄果實」（真實畫面 live0102_b07）；列數和格數對不上＝有列沒讀到，不選
g_ = Game([NEL, JUNK, EMPTY, EMPTY])
o, a, pol = run(g_, "pick", W([A]))
check("手動重建：兩格都空、只掉一顆想要的：選它、再選一列空的，不多點", g_.taps == [ROW(g_, 0), (0.264, 0.508), SEL, OKB, (0.5, 0.625)] and o["goal"], (g_.taps, a, pol["logs"]))
g_ = Game([NEL, E2[:3] + (False,), EMPTY, EMPTY])
o, a, pol = run(g_, "pick", W([A, AS]))
check("　手動重建：兩格都空、兩顆都是想要的：只點那兩顆，不碰空格", g_.taps == [ROW(g_, 0), ROW(g_, 1), SEL, OKB, (0.5, 0.625)] and o["goal"], (g_.taps, a, pol["logs"]))
g_ = Game([NEL, JUNK, EMPTY, EMPTY, EMPTY], slots=3)
o, a, pol = run(g_, "pick", W([A]))
check("　手動重建：三格都空、只掉一顆想要的：選它、再選兩列空的", g_.taps == [ROW(g_, 0), (0.264, 0.508), (0.264, 0.605), SEL, OKB, (0.5, 0.625)] and o["goal"], (g_.taps, a, pol["logs"]))
g_ = Game([NEL, JUNK, EMPTY, EMPTY], hide=(2,))
o, a, pol = run(g_, "pick", W([A]))
check("　手動重建：點了空格沒有框：不按選定、停", a["kind"] == "stop" and SEL not in g_.taps, (a, g_.taps))
g_ = Game([NEL, JUNK, JUNK, JUNK, JUNK, EMPTY], slots=2)
o, a, pol = run(g_, "pick", W([A]))
check("　手動重建：捲動條像是到底、但兩格只看到一列空格：格數對不上，留著原本的、不選", ROW(g_, 0) not in g_.taps and not o["goal"] and any("沒有看完" in x for x in pol["logs"]), (g_.taps, pol["logs"]))
g_ = Game([NEL, JUNK, EMPTY, EMPTY], warp=lambda now, n, items: [i for i in items if not (now != "confirm" and i["y"] > 0.58 and "不選擇" in i["text"])])
o, a, pol = run(g_, "pick", W([A]))
check("　手動重建：第二列空格整列沒讀到：留著原本的、不選", ROW(g_, 0) not in g_.taps and not o["goal"], (g_.taps, a, pol["logs"]))
for mode in F.MODES:
    g_ = Game([JUNK, E2, E1], hide=(2,))
    o, a, pol = run(g_, mode, WANT)
    check(f"手動重建：依照原樣之後有一個裝著的沒有橘框（{mode}）：不按選定、停", a["kind"] == "stop" and g_.taps == [(0.496, 0.911)], (a, g_.taps))
g_ = Game([NL, E2, E1, JUNK], pages=2)
o, a, pol = run(g_, "pick", WANT)
check("手動重建：又來一頁果實：選取模式也留著原本的、走完才清標記", g_.final == KEPT and o["completed"] and F.pending_get(KEY) is None and any("又出現一頁" in x for x in pol["logs"]), (g_.final, o, g_.taps))

g_ = Game([NEL, E2, E1, JUNK], popup="lost")
o, a, pol = run(g_, "pick", WANT)
check("手動重建：按完確認又回到沒選的果實頁（沒生效）：停、標記留著、不說達成", a["kind"] == "stop" and F.pending_get(KEY) and not o["goal"] and not o["completed"] and len(g_.taps) == 4, (a, g_.taps, o))
g_ = Game([NEL, E2, E1, JUNK], more=True)
o, a, pol = run(g_, "pick", WANT)
check("手動重建（猜的）：不到 6 列、捲動條沒亮到底，下一列沒有卡片＝看完了", o["goal"], (g_.taps, o, pol["logs"]))
d = F.decide([R("一擊失心", "unknown"), R("戰型加命", "1級")], [R(A, "L")], WANT, 2)
check("裝著特級的一擊失心：永遠換不了，說明原因", d["action"] == "keep" and "一擊失心" in d["blocked"], d)

# ---------- 7 列以上：捲動 ----------
# 真實畫面（2027-01-02 iPhone 8 B07，7 列、兩格都空）：top → 拖 → bottom
SCR = lambda n: os.path.join(ROOT, "tools", "fixtures", "temple", "live0102_b07", "scroll", n)
scr = lambda n: (load(SCR(n + ".vision.json")), SCR(n + ".png"))
SEVEN = ["學習 特級", "耐毒 特級", "小小治癒 1級", "戰型加擊速 1級", "擊種加命擊 1級", "空", "空"]


def real_scroll(path, wanted, mode="pick", limit=40):
    """真實畫面：拖一次換下一張；點一下就停（沒有選了之後的真實畫面）。回傳 (動作…, policy)。"""
    pol, acts, k = policy(mode, wanted), [], 0
    mem = {"acc": {"fruit_policy": pol}}
    for _ in range(limit):
        items, im = scr(path[min(k, len(path) - 1)])
        pol["png"] = lambda: im
        a = S.common_step(S.classify(items), items, mem)
        CLOCK[0] += 1.2
        acts += [a] if a["kind"] != "wait" else []
        k += a["kind"] == "swipe"
        if a["kind"] in ("tap", "stop"):
            break
    return acts, pol


vs = {n: F._view(F.parse_page(scr(n)[0], F.Pix(scr(n)[1])), F.Pix(scr(n)[1])) for n in ("top", "mid", "bottom", "top_again")}
check("捲動條（真實畫面）：四張都看得出一共 7 列、在哪一頭、每一列是第幾列；切掉半張的不算", [(v["pos"], v["n"], sorted(v["rows"])) for v in vs.values()]
      == [("top", 7, [0, 1, 2, 3, 4, 5]), ("mid", 7, [1, 2, 3, 4, 5]), ("bottom", 7, [1, 2, 3, 4, 5, 6]), ("top", 7, [0, 1, 2, 3, 4, 5])], vs)
check("　算出來每一列該在的 y 和真的讀到的差不到 0.003", all(abs(v["ys"][i] - r["y"]) < .003 for v in vs.values() for i, r in v["rows"].items()))
check("　6 列以下的真實畫面不會想捲", not any(F._too_long(page(n_), F.Pix(png(n_)), {"mode": "pick", "wanted": W([A])}, {}) for n_ in ("fruit2/03_fruit", "live1106/small_fruit_two_picks"))
      and not F._too_long(F.parse_page(load(B07 + ".vision.json"), F.Pix(B07 + ".png")), F.Pix(B07 + ".png"), {"mode": "pick", "wanted": W([A])}, {}))
for path in (["top", "bottom"], ["top", "mid", "bottom"], ["bottom", "top_again", "bottom"], ["mid", "top", "mid", "bottom"]):
    acts, pol = real_scroll(path, W(["學習"]))
    lst = [F.label(r) if "owner" in r else "空" for r in (pol["st"].get("long") or {}).get("list") or []]
    check(f"真實畫面 {'→'.join(path)}：合併成整份 7 列，沒有特級L 就留著原本的", lst == SEVEN and pol["st"]["full"] and [a["kind"] for a in acts] == ["swipe"] * (len(path) - 1) + ["tap"]
          and "依照原樣" in acts[-1]["why"], (lst, acts))
check("　拖法照實拍過的（x 0.5、0.62→0.45／0.40→0.60、700 ms）", [(a.get("from"), a.get("to"), a.get("ms")) for a in real_scroll(["bottom", "top_again", "bottom"], W(["學習"]))[0][:2]]
      == [((.5, .4), (.5, .6), 700), ((.5, .62), (.5, .45), 700)])
acts, pol = real_scroll(["top"], W(["學習"]))
check("真實畫面：怎麼拖都不動：拖 3 次就放棄，照看得到的留著原本的", [a["kind"] for a in acts] == ["swipe"] * 3 + ["tap"] and "依照原樣" in acts[-1]["why"] and not pol["st"]["full"], acts)
acts, pol = real_scroll(["top"], dict(W(["學習"]), unread="stop"))
check("　設定 unread=stop：停，不按「依照原樣」", [a["kind"] for a in acts] == ["swipe"] * 3 + ["stop"], acts)
acts, pol = real_scroll(["top", "bottom"], W(["學習"]), mode="observe")
check("真實畫面：觀察模式不捲，照舊只按「依照原樣」", [a["kind"] for a in acts] == ["tap"] and "依照原樣" in acts[0]["why"], acts)

for slots_, ks in ((2, (2, 3)), (3, (2, 3, 4)), (3, (1, 2, 3)), (3, (2, 3, 5))):
    for n_ in (7, 8, 9, 10):
        for to in ("top", "bottom"):
            g_ = Game([("發財之力", "1級", "冒險獎勵的「獲得金幣」增加20%", False)] * n_, slots=slots_, off=9 if to == "top" else 0)
            g_.sel = [k + (n_ - 7 if to == "top" else 0) for k in ks]
            a_ = F._drag(F.parse_page(g_.items(), F.Pix(g_.shot())), F.Pix(g_.shot()), {"long": {}}, {"bar": .3}, to, "測試")
            y_ = a_["from"][1] if a_["kind"] == "swipe" else 0
            hit = [k for k in range(n_) if g_.at(k) - .0225 <= y_ <= g_.at(k) + .05]
            if not (hit and hit[0] not in g_.sel and .26 <= a_["to"][1] <= .845):
                check(f"手動重建：{n_} 列、選了 {g_.sel}，往 {to} 拖：起點要在沒選的卡片上", False, (a_, hit))

J = lambda k: (("發財之力", "1級", "冒險獎勵的「獲得金幣」增加20%", False), ("學習之力", "1級", "冒險獎勵的「獲得經驗值」增加20%", False), ("耐毒之力", "特級", "所受毒傷減少90%", False),
               ("小小治癒之力", "1級", "每回合恢復500HP", False), ("超速過關之力", "特級", "超速過關的時間增加7秒", False), ("賺取點數之力", "1級", "獲得點數增加20", False))[k]
E3 = ("將命削減之力", "特級L", "戰鬥開始時BOSS的HP減少16%", True)
plan_of = lambda g, pol: sorted(r["i"] for r in pol["st"]["final"])
rows_ = lambda g: [w for w in g.taps if w[1] < .86]
for name, rows, want_, slots, idx in (
        ("目標在第 1 列、兩格都空", [NEL, J(0), J(1), J(2), J(3), EMPTY, EMPTY], W([A]), 2, [0, 5]),
        ("目標在第 7 列（8 列、裝著的混在中間）", [J(0), E1, J(1), E2, J(2), J(3), NEL, J(4)], WANT, 2, [3, 6]),
        ("要留的裝著的在第 7 列", [NEL, J(0), E1, J(1), J(2), J(3), E2], WANT, 2, [0, 6]),
        ("空格在第 7、8 列", [J(0), J(1), NEL, J(2), J(3), J(4), EMPTY, EMPTY], W([A]), 2, [2, 6]),
        ("三格、裝著的在頭尾、目標在第 8 列", [E2, J(0), J(1), J(2), E1, J(3), J(4), NEL, EMPTY], W([A, AS]), 3, [0, 4, 7]),
        ("三格都空、10 列、目標在第 1、7 列", [NEL, J(0), J(1), J(2), J(3), J(4), E2[:3] + (False,), EMPTY, EMPTY, EMPTY], W([A, AS]), 3, [0, 6, 7]),
        ("兩列同種：一列特級EL、一列 1級，選特級EL 那一列", [J(0), ("同族之絆•加擊", "1級", ATK + "1000", False), J(1), E2, E1, J(2), J(3), NEL], WANT, 2, [3, 7]),
        ("三格、選的三列連在一起、蓋住平常拖的位置", [J(0), J(1), E1, NEL, E2, J(2), E3], W([A, AS, BO]), 3, [3, 4, 6]),
        ("兩格、選的兩列連在一起、最下面那頁平常拖的位置", [J(0), J(1), NEL, E2, E1, J(2), J(3)], WANT, 2, [2, 3]),
        ("兩列一模一樣的目標：只選一列", [NEL, NEL, J(0), E2, E1, J(1), J(2)], WANT, 2, [0, 3]),
        ("沒有想要的：留著原本的，裝著的有一個在第 8 列", [E1, J(0), J(1), J(2), J(3), J(4), J(5), E3], WANT, 2, [0, 7])):
    for how, kw in (("", {}), ("；每次只捲動一半、橘框會閃", dict(slide=lambda n: .5, dim=5)), ("；點了之後捲動位置跳回最上面", dict(jump=True))):
        g_ = Game(rows, slots=slots, **kw)
        o, a, pol = run(g_, "pick", want_, limit=500)
        check(f"手動重建（捲動）：{name}{how}", g_.picked == idx and o["completed"] and F.pending_get(KEY) is None, (g_.picked, g_.taps, g_.drags, a, pol["logs"]))
        keep_ = "沒有想要的" in name
        check("　該點的各點一次，不多點", len(g_.taps) == (4 if keep_ else len(idx) + 3), g_.taps)
g_ = Game([NEL, J(0), E1, J(1), J(2), J(3), E2])
o, a, pol = run(g_, "pick", WANT)
check("手動重建（捲動）：先點裝著的（第 7 列）、捲上去點新的、再捲回去核對才按選定", [t for t in g_.taps if t[1] < .86][0][1] > .7 and len(g_.drags) == 3, (g_.taps, g_.drags))
g_ = Game([E1, J(0), J(1), J(2), J(3), J(4), J(5), E3], confirm_bad=["戰型•加命", "發財"])
o, a, pol = run(g_, "pick", WANT)
check("手動重建（捲動）：看完整份、留著原本的：看不到的那一個靠確認框核對，名字不對就停", a["kind"] == "stop" and "不一樣" in a["why"] and g_.picked is None, (a, g_.taps))

LONG = [NEL, J(0), E1, J(1), J(2), J(3), E2, J(4)]
BADE = ("戰型之絆•加命", "特級Eり", "自己&同一戰鬥類型的角色HP提升1250", True)
for name, rows, wp in (("裝著的那顆等級一直讀壞", [NEL, E2, BADE, JUNK], None), ("NEW 標籤一直讀不到", [NEL, E2, E1, JUNK], lambda now, n, items: [i for i in items if not (i["text"] == "NEW" and i["y"] < 0.3)]),
                       ("想要的那一列整列讀不到", [E2, E1, NEL, JUNK], lambda now, n, items: [i for i in items if not (now != "confirm" and abs(i["y"] - Game.Y[2]) < 0.035)])):
    g_ = Game(rows, warp=wp)
    o, a, pol = run(g_, "pick", dict(WANT, unread="stop"))
    check(f"手動重建：{name}、設定寫看不清楚就停：一下都不點", a["kind"] == "stop" and g_.taps == [], (a, g_.taps))


def confirm_at(items, final, equipped, full=True, phase="keep", n=3):
    st = {"borders_ok": True, "phase": phase, "full": full, "slots": 2, "final": final, "equipped": equipped, "looks": 1}
    for k in range(n):
        act = F._confirm(items, st, 1000.0 + k)
        if act["kind"] != "wait":
            break
    return act["kind"]


eqA, nwA = [R("耐毒", "特級")], [R("耐毒", "L")]
check("計畫是留著原本的、確認框卻顯示有變動：不按 OK（清單看完、沒看完都一樣）", [confirm_at(cf, eqA, eqA, full=x) for x in (True, False)] == ["wait", "wait"])
check("　計畫是換新的、確認框分成變更前後：按", confirm_at(cf, nwA, [], phase="pick") == "tap")
check("　計畫是換新的、「變更前／後」兩行都沒讀到：不按", confirm_at([i for i in cf if "變更" not in i["text"] and abs(i["y"] - .433) > .02], nwA, [], phase="pick") == "wait")
_st = {"borders_ok": True, "phase": "pick", "full": True, "slots": 2, "final": nwA, "equipped": [], "looks": 99}
check("　名字都對、一直讀不到 OK：不會一直等，停", [F._confirm([i for i in cf if "OK" not in i["text"]], _st, 1.0)["kind"] for _ in range(2)][-1] == "stop")
g_ = Game(LONG, slide=lambda n: 0)
o, a, pol = run(g_, "pick", WANT)
check("手動重建（捲動）：拖曳沒反應：拖 3 次、留著原本的", len(g_.drags) == 3 and g_.picked == [2, 6] and "計畫" not in a["why"] and not o["goal"], (g_.picked, g_.drags, a, pol["logs"]))
g_ = Game(LONG, slide=lambda n: 0)
o, a, pol = run(g_, "pick", dict(WANT, unread="stop"))
check("　同上、unread=stop：停、沒點", a["kind"] == "stop" and g_.taps == [] and len(g_.drags) == 3, (a, g_.taps))
g_ = Game([J(5), J(0), E1, J(1), J(2), J(3), NEL, E2], warp=lambda now, n_, it: [i for i in it if not (now == "page" and .55 < i["y"] < .6 and "小小治癒" in i["text"])])
o, a, pol = run(g_, "pick", dict(WANT, unread="stop"))
check("手動重建（捲動）：最下面有一列讀不到：不選、回最上面、unread=stop 就停", a["kind"] == "stop" and g_.taps == [], (a, g_.taps, g_.drags))
def murk(old, bad, times):
    """有 old 的那一列，前 times 張看得到它的畫面都讀成 bad。"""
    seen = [0]

    def f(now, n, items):
        if now == "confirm" or not any(old in i["text"] for i in items):
            return items
        seen[0] += 1
        return [dict(i, text=i["text"].replace(old, bad)) for i in items] if seen[0] <= times else items
    return f


# 7 列、想要的特級EL 在第 7 列（只有捲到底才看得到）：那一列讀壞時不可以當成「整份看完、沒有想要的」
LAST, STRICT = [J(0), J(1), E1, E2, J(2), J(3), NEL], dict(WANT, unread="stop")
for name, old_, bad_ in (("等級", "同族之絆•加擊（特級EL", "同族之絆•加擊（特級Eり"), ("名字", "同族之絆•加擊（特級EL", "同族之絆•加（特級EL")):
    for times in (2, 4):
        g_ = Game(LAST, warp=murk(old_, bad_, times))
        o, a, pol = run(g_, "pick", STRICT, limit=300)
        check(f"手動重建（捲動）：第 7 列的{name}前 {times} 張讀壞、之後正常：等到讀清楚，選到特級EL", g_.picked == [3, 6] and o["goal"], (g_.picked, a, g_.taps, pol["logs"]))
    g_ = Game(LAST, warp=murk(old_, bad_, 9999))
    o, a, pol = run(g_, "pick", STRICT, limit=300)
    check(f"　第 7 列的{name}一直讀壞、unread=stop：停、一下都不點", a["kind"] == "stop" and "讀不清楚" in a["why"] and g_.taps == [], (a, g_.taps, pol["logs"]))
    g_ = Game(LAST, warp=murk(old_, bad_, 9999))
    o, a, pol = run(g_, "pick", WANT, limit=300)
    check(f"　第 7 列的{name}一直讀壞、沒有設 unread=stop：留著原本的、不算看完、日誌寫明", g_.picked == [2, 3] and not pol["st"]["full"] and not o["goal"]
          and any("讀不清楚" in x for x in pol["logs"]), (g_.picked, a, pol["logs"]))
for times in (2, 9999):
    g_ = Game([NEL, J(0), E1, J(1), J(2), J(3), E2], warp=murk("同族之絆•加擊速（特級L", "同族之絆•加擊速（特級Lり", times))
    o, a, pol = run(g_, "pick", STRICT, limit=300)
    check("手動重建（捲動）：裝著的第 7 列前 2 張讀壞：等到讀清楚，照計畫選" if times == 2 else "　裝著的第 7 列一直讀壞、unread=stop：停、一下都不點",
          g_.picked == [0, 6] if times == 2 else a["kind"] == "stop" and g_.taps == [], (g_.picked, a, g_.taps, pol["logs"]))
g_ = Game([NEL, J(0), E1, J(1), E2, J(3), ("一擊失心之力", "特級", "攻擊時有機率使敵人昏迷", False)])
o, a, pol = run(g_, "pick", STRICT, limit=300)
check("手動重建（捲動）：第 7 列是一擊失心（等級本來就沒有數字可以核對）：不算讀壞，照選", g_.picked == [0, 4] and o["goal"], (g_.picked, a, pol["logs"]))
for n_ in (1, 2, 3):                # 8 列：第 1、2 次捲到底，第 3、4 次捲回去點第 1 列，第 5、6 次捲到底核對
    g_ = Game(LONG, slip={n_: 3})
    o, a, pol = run(g_, "pick", WANT, limit=300)
    check(f"手動重建（捲動）：讀清單時第 {n_} 次拖曳誤選了一列：取消、重讀、照計畫選完" if n_ < 3 else "　選取途中拖曳誤選了一列（還沒選滿就變滿）：停、不按選定",
          g_.picked == [0, 6] if n_ < 3 else a["kind"] == "stop" and SEL not in g_.taps and g_.picked is None, (g_.picked, a, g_.taps, g_.drags))
g_ = Game(LONG, slip={5: 0})
o, a, pol = run(g_, "pick", WANT, limit=300)
check("手動重建（捲動）：選滿之後去核對另一頭，那次拖曳取消了一列：停、不按選定", a["kind"] == "stop" and SEL not in g_.taps and g_.picked is None, (a, g_.taps, g_.drags))
for n_, name in ((0, "第 1 列"), (6, "第 7 列")):
    g_ = Game(LONG, hide=(n_,))
    o, a, pol = run(g_, "pick", WANT, limit=300)
    check(f"手動重建（捲動）：{name}選了卻沒有橘框：不按選定、停", a["kind"] == "stop" and SEL not in g_.taps and g_.picked is None, (a, g_.taps))


class Fade(Game):
    """選滿、而且捲動過之後，某一列的橘框不見／跑到別列。"""
    swap = {}

    def shot(self):
        real, self.sel = self.sel, [self.swap.get(k, k) for k in self.sel] if len(self.sel) == self.slots and len(self.drags) >= 5 else self.sel
        try:
            return super().shot()
        finally:
            self.sel = real


for name, sw in (("不見", {6: 99}), ("跑到別列", {6: 5}), ("跑到另一頭看不到的列", {6: 0, 0: 0})):
    g_ = Fade(LONG)
    g_.swap = sw
    o, a, pol = run(g_, "pick", WANT, limit=300)
    check(f"手動重建（捲動）：選滿後捲回去，第 7 列的橘框{name}：不按選定、停", a["kind"] == "stop" and SEL not in g_.taps and g_.picked is None, (a, g_.taps, g_.drags))
SAME = ("發財之力", "1級", "冒險獎勵的「獲得金幣」增加20%", False)
g_ = Game([SAME] * 5 + [E1, E2, NEL])
o, a, pol = run(g_, "pick", WANT, limit=300)
check("手動重建（捲動）：上面 5 列一模一樣，兩頁還是只有一種對法：照選", g_.picked == [6, 7], (g_.picked, a, pol["logs"]))
g_ = Game([SAME] * 9 + [EMPTY, EMPTY])
o, a, pol = run(g_, "pick", WANT, limit=300)
check("手動重建（捲動）：11 列、兩頁只重疊 1 列：不算看完，留著原本的", not pol["st"]["full"] and any("對不起來" in x for x in pol["logs"]), (g_.picked, a, pol["logs"]))
g_ = Game([NEL] + [SAME] * 5 + [EMPTY, EMPTY])
o, a, pol = run(g_, "pick", WANT, limit=300)
check("手動重建（捲動）：重疊的列都一樣、有好幾種對法：不算看完，不選", not pol["st"]["full"] and g_.picked == [6, 7] and any("對不起來" in x for x in pol["logs"]), (g_.picked, a, pol["logs"]))
g_ = Game(LONG, wire={6: 5})
o, a, pol = run(g_, "pick", WANT, limit=300)
check("手動重建（捲動）：點第 7 列卻亮到旁邊那一列：馬上停、不再點別列", a["kind"] == "stop" and "計畫以外" in a["why"] and len(g_.taps) == 1, (a, g_.taps))
g_ = Game([EMPTY] * 1 + [SAME] * 7)
o, a, pol = run(g_, "pick", WANT, limit=300)
check("手動重建（捲動）：格數 2、裝著的加空格只有 1：不算看完", not pol["st"]["full"] and not o["goal"], (g_.picked, a, pol["logs"]))
g_ = Game(LONG, off=.15)
o, a, pol = run(g_, "pick", WANT, limit=300)
check("手動重建（捲動）：斷線重來、一開始停在中間：先回最上面再讀，照樣選完", g_.picked == [0, 6] and g_.drags[0][0] < g_.drags[0][1], (g_.picked, a, g_.drags))


class Dim(Game):
    """前幾張還在淡入：整張圖暗一半，捲動條量不到。"""
    dark_n = 3

    def shot(self):
        im = super().shot()
        return im.point(lambda v: v // 2) if self.n <= self.dark_n else im


g_ = Dim(LONG)
o, a, pol = run(g_, "pick", WANT, limit=300)
check("手動重建（捲動）：前 3 張還在淡入、量不到捲動條：多看幾張，照樣捲動選完", g_.picked == [0, 6], (g_.picked, a, pol["logs"]))
g_ = Dim(LONG)
g_.dark_n = 999
o, a, pol = run(g_, "pick", dict(WANT, unread="stop"), limit=300)
check("　一直量不到捲動條：照舊規則停，不捲不點", a["kind"] == "stop" and g_.taps == [] and g_.drags == [], (a, g_.taps, g_.drags))
g_ = Game(LONG, pages=2)
o, a, pol = run(g_, "pick", WANT, limit=400)
check("手動重建（捲動）：第二頁也有 8 列：留著原本的、不捲", g_.picked == [2, 6] and o["completed"] and pol["st"].get("page2") and "long" not in pol["st"], (g_.picked, a, g_.drags))
pol = {"key": KEY, "mode": "pick", "st": {"at": "fruit", "own": False, "team": "隊伍1", "face": FACE, "phase": "pick", "long": {"list": []}, "taps": {"x": 2}, "sig": 1}}
F.note_prompt({"acc": {"fruit_policy": pol}})
check("捲動途中跳「資料處理中斷」：從頭讀，隊伍和第一位留著", "long" not in pol["st"] and "phase" not in pol["st"] and "taps" not in pol["st"] and pol["st"]["team"] == "隊伍1", pol["st"])
g_ = Game([("同族之絆•加擊", "1級", ATK + "1000", False), J(0), E1, J(1), J(2), J(3), NEL, E2], wire={6: 0})
o, a, pol = run(g_, "pick", WANT, limit=300)
check("手動重建（捲動）：點第 7 列卻亮到看不到的第 1 列（同種 1級，確認框分不出來）：不按選定、停", a["kind"] == "stop" and SEL not in g_.taps and g_.picked is None, (a, g_.taps, g_.drags))


WHY = {}


def fuzz(n_, seed=20270102):
    """隨機清單、捲動量、誤選、沒反應、OCR 抖動：最後確認的只能是「整份清單算出來的計畫」或原本裝著的；不然就要停。"""
    import random
    rnd = random.Random(seed)
    pool = [NEL, E2, ("同族之絆•加擊", "特級L", ATK + "3000", False), ("同族之絆•加擊", "1級", ATK + "1000", False), ("熱血友擊之力", "特級L", "友情技的「威力」增加25%", False), E3, E1] + [J(k) for k in range(6)]
    done = {"計畫": 0, "留著": 0, "停": 0}
    for t in range(n_):
        slots = rnd.choice((2, 2, 3))
        eq = rnd.sample([E1, E2, E3], rnd.randint(0, min(3, slots)))
        drops = [rnd.choice(pool)[:3] + (False,) for _ in range(rnd.randint(7, 10) - slots)]
        body = eq + drops
        rnd.shuffle(body)
        rows = body + [EMPTY] * (slots - len(eq))
        faults = rnd.random() < .5
        pick_ = lambda: rnd.randrange(len(rows))
        slip = {rnd.randint(1, 6): pick_()} if faults and rnd.random() < .5 else {}
        wire = {pick_(): pick_()} if faults and rnd.random() < .3 else {}            # 點這一列卻選到那一列
        odd = dict(hide=(pick_(),)) if faults and rnd.random() < .2 else {}

        extra = random.Random(seed * 7 + t)          # 另一組亂數：不改變原本每一輪的清單
        strict, blur, times = extra.random() < .5, extra.randrange(len(rows)) if extra.random() < .4 else None, extra.choice((2, 3, 5, 9999))

        def noise(now, k, items, r=random.Random(seed + t)):
            if blur is not None and now != "confirm" and g.n - blurred.setdefault(len(g.drags), g.n) < times:      # 每次捲動完，這一列前幾張都讀壞
                items = [dict(i, text=i["text"].replace("（", "（り")) if i["text"] == f"{rows[blur][0]}（{rows[blur][1]}）" else i for i in items]
            if r.random() < .3 and now != "confirm":
                j = r.randrange(len(items))
                items = [dict(i, text=r.choice((i["text"].replace("L", "し"), i["text"][:-1], i["text"].replace("NEW", "N")))) if m == j else i for m, i in enumerate(items)]
                items = [i for m, i in enumerate(items) if m != j or r.random() < .7]
            return [dict(i, y=i["y"] + r.uniform(-.0012, .0012)) for i in items]
        blurred = {}
        g = Game(rows, slots=slots, slip=slip, wire=wire, warp=noise, jump=rnd.random() < .2, off=rnd.choice((0, 0, .2)), **odd, dim=rnd.choice((0, 0, 4)), slide=lambda k, r=random.Random(t): r.choice((0, .4, 1, 1, 1.15)) if faults else r.uniform(.9, 1.1))
        o_, a_, pol_ = run(g, "pick", dict(rnd.choice((WANT, W([A, FR_], [AS]), W([FR_]))), **({"unread": "stop"} if strict else {})), limit=700, temple=True)
        parsed = [dict(F.norm_fruit(f"{r[0]}（{r[1]}）", r[2]), i=k) for k, r in enumerate(rows)]
        d_ = F.decide([p_ for p_, r in zip(parsed, rows) if r[3] and r[0] != EMPTY[0]], [p_ for p_, r in zip(parsed, rows) if not r[3]], pol_["wanted"], slots)
        fin = sorted(p_["i"] for p_ in d_["final"])
        got_ = None if g.picked is None else [k for k in g.picked if rows[k][0] != EMPTY[0]]
        olds = [k for k, r in enumerate(rows) if r[3] and r[0] != EMPTY[0]]
        if got_ is None:
            if a_["kind"] != "stop":
                return f"第 {t} 輪：沒停也沒選完", a_, g.taps, g.drags
            done["停"] += 1
            WHY[a_["why"].split("；")[0]] = WHY.get(a_["why"].split("；")[0], 0) + 1
        elif len(g.picked) == slots and got_ == fin and d_["action"] == "pick":
            done["計畫"] += 1
        elif got_ == olds and strict and d_["action"] == "pick":
            return f"第 {t} 輪：unread=stop，有該選的卻留著原本的", [r[:2] for r in rows], blur, times, fin, olds, pol_["logs"]
        elif got_ == olds:
            done["留著"] += 1
        else:
            return f"第 {t} 輪：確認了計畫以外的", [r[:2] for r in rows], g.picked, fin, olds, pol_["logs"]
    return done


_t0 = time.time()
got = fuzz(200)
print("　隨機重播：", got, f"{time.time() - _t0:.1f} 秒")
check("手動重建（捲動）：隨機重播 200 輪，只會確認到計畫、原本的、或停", isinstance(got, dict) and got["計畫"] >= 60, got)

# ---------- 標記檔、設定檔 ----------
F.pending_set(KEY, mode="pick", why="測試")
pol = {"key": KEY, "mode": "pick", "log": print}
check("標記只升級、不降級；沒寫 at 的舊標記當成 fruit，不算這一場的", F.note_pending(pol, "battle", "新的") == "" and F.pending_get(KEY)["why"] == "測試" and pol["st"] == {"own": False, "at": "battle"}
      and F.note_pending(pol, "fruit", "果實頁") == "" and F.pending_get(KEY)["at"] == "fruit", (pol, F.pending_get(KEY)))
F.pending_set(KEY, mode="pick", why="測試")
check("標記寫在隔離的資料夾", F.pending_path().startswith(_TMP) and F.pending_get(KEY)["why"] == "測試" and F.pending_get("別人") is None)
with open(F.pending_path(), "w") as f:
    f.write("{壞掉")
check("標記檔壞掉：每個帳號都算有", F.pending_get("別人")["unreadable"] is True)
mem = {"acc": {"fruit_policy": {"key": KEY, "mode": "observe", "png": lambda: png("fruit2/03_fruit")}}}
check("標記記不下來：不選、停", S.common_step("fruit", bond("fruit2/03_fruit"), mem)["kind"] == "stop")
os.remove(F.pending_path())
cfg = os.path.join(F.data_dir(), F.WANTED_NAME)
json.dump({"A11": {"character": "千早", "sets": [["同族•加擊", "同族加擊速"]], "mode": "pick"}, "A12": {"mode": "observe"}, "A13": {"sets": [["亂寫"]]}}, open(cfg, "w"))
w = F.load_wanted(KEY)
check("設定檔：用帳號代號找、種類整理好、預設 L、准換特級L", w["sets"] == [[A, AS]] and w["min_grade"] == "L" and w["allow_replace_top"] is True and w["mode"] == "pick", w)
check("設定檔：只寫觀察、沒有這個帳號", F.load_wanted("x/A12 (1)")["sets"] == [] and F.load_wanted("x/A99 (1)") is None)
for k, p_ in (("x/A13 (1)", ""), (KEY, "/不存在.json")):
    try:
        F.load_wanted(k, p_)
        check(f"設定檔不合格要擋：{k}", False)
    except ValueError:
        check(f"設定檔不合格要擋：{k}", True)
check("--fruit-sets 的寫法", F.make_wanted(F.parse_sets("同族加擊+同族加擊速,熱血友擊"))["sets"] == [[A, AS], [FR_]])
check("沒有碰手機", no_phone.HITS == [], no_phone.HITS)
_f = F.norm_fruit("戰型之絆．加速命（特級凵", "自己&同一戰鬥類型的角色速度提升13.2、HP提升1000")
check("「L）」讀成「凵」：數字對就是 L；數字不對照樣不明", (_f["kind"], _f["grade"]) == ("戰型加速命", "L")
      and F.norm_fruit("戰型之絆．加速命（特級凵", "自己&同一戰鬥類型的角色速度提升10.6、HP提升800")["grade"] == "unknown", _f)
A09 = "冒險獎勵的「獲得金幣」增加"
check("「L）」讀成「口」（2027-01-01 A09 角色頁的真字）：60% 是 L；55%、表上沒有的數字不明", [g("發財之力（特級口）", A09 + x) for x in ("60%", "55%", "61%")] == ["L", "unknown", "unknown"]
      and g("一擊失心之力（1級口）", "昏迷") == g("一擊失心之力（特級口）", "昏迷") == "unknown")
print("全部通過" if not FAILS else f"失敗 {len(FAILS)}：{FAILS}")
sys.exit(1 if FAILS else 0)
