"""
英雄果實的判讀、決定、選取流程（ms/screens/fruit.py）：用真實的果實頁重播，選取的部分用「手動重建」的假遊戲跑。

  python3 tools/test_fruit_policy.py

真實畫面：tools/fixtures/bond/{fruit2,live1105,live1106,live1107,20261104-224806}、tools/fixtures/temple/live0101（2027-01-01）。
沒有真實畫面、只能手動重建的（名稱寫「手動重建」）：新掉的特級EL、點一列一列選、選完目標之後的視窗順序。
"""
import base64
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
from PIL import Image, ImageDraw  # noqa: E402
from ms.core.devices import GAME_RECTS  # noqa: E402
from ms.screens import common as S  # noqa: E402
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
d = F.decide(CH, [R(A, "EL"), R(AS, "L")], W([A, AS]), 2)
check("裝著的兩個特級L 都不在目標裡：不丟、說明永遠放不進去", d["action"] == "keep" and d["blocked"] and not d["goal"], d)
d = F.decide(CH, [R(A, "EL"), R(AS, "L")], W([A, AS], allow_replace_top=True), 2)
check("明確允許才換掉裝著的特級L", d["action"] == "pick" and d["goal"] and [x["kind"] for x in d["final"]] == [A, AS], d)
d = F.decide(CH, [R(MO, "EL")], W([A, AS]), 2)
check("不在目標、但同種的 EL：照樣升級", d["action"] == "pick" and sorted(x["grade"] for x in d["final"]) == ["EL", "L"], d)
d = F.decide([R(FR_, "L"), R("戰型加命", "1級")], [R(AS, "L")], W([A, AS], [AS, FR_]), 2)
check("裝著的特級L 擋住第一組：用排後面、放得下的那一組", d["target"] == [AS, FR_] and d["goal"], d)
d = F.decide([R("戰型加命", "1級")] * 2, [R(A, "L")], W([A, AS, FR_], [A, FR_]), 2)
check("3 種的組合 2 格放不下：用第二組", d["target"] == [A, FR_] and d["action"] == "pick", d)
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
class Game:
    """一頁果實。rows：[(名字, 等級, 效果, 裝著的?)…]。點一列＝選／取消；選滿才有「選定此能力」。
    dead：點了沒反應的列；confirm_bad：確認框顯示別的名字；dim：橘框每幾張暗到看不見。
    wire：{點的列: 實際亮的列}；warp(狀態, 這個狀態的第幾張, 字) → 改過的字（第 1 張起算）；box_wrong：選滿後第幾張起，第一個橘框跑到別列；pages：幾頁果實；hide：選了也不亮框的列。
    名字是「不選擇英雄果實」的列＝空的那一格。"""
    Y = [0.303 + 0.0967 * k for k in range(6)]

    def __init__(self, rows, slots=2, dead=(), confirm_bad=None, dim=0, more=False, popup="replaced", wire=None, warp=None, box_wrong=0, pages=1, hide=()):
        self.hide = hide
        self.wire, self.warp, self.box_wrong, self.pages, self.look_n, self.look_of = wire or {}, warp, box_wrong, pages, 0, None
        self.rows, self.slots, self.dead, self.confirm_bad, self.dim, self.more, self.popup = rows, slots, dead, confirm_bad, dim, more, popup
        self.sel, self.state, self.n, self.taps, self.final = [], "page", 0, [], None
        self.files = {}          # 一樣的畫面只畫一次

    def shot(self):
        lit = self.sel
        if self.box_wrong and len(self.sel) == self.slots and self.look_n >= self.box_wrong:
            lit = self.sel[1:] + [next(j for j in range(len(self.rows)) if j not in self.sel)]
        lit = tuple(sorted(k for k in lit if k not in self.hide and not (self.dim and self.n % self.dim == 0)))
        if lit in self.files:
            return self.files[lit]
        im = BASE.copy()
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
        self.files[lit] = tempfile.mktemp(suffix=".png", dir=_TMP)
        im.save(self.files[lit], compress_level=1)
        return self.files[lit]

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
            names = self.confirm_bad or ["沒有英雄果實" if self.rows[k][0] == EMPTY[0] else self.rows[k][0].replace("之絆", "").replace("之力", "") for k in sorted(self.sel)]
            return head + [T("確定選擇這個英雄果實嗎？", .499, .346)] + [T(t, .3 + .4 * k, .499) for k, t in enumerate(names)] + [
                T("未食用的英雄果實", .5, .555), T("自下次遊玩起將列入出現對象外", .5, .583), T("返回", .177, .69), T("OK.", .821, .69), T("存入剩下的", .213, .911), T("選定此能力", .493, .911)]
        out = list(head)
        for k, (name, grade, eff, on) in enumerate(self.rows):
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
            self.state, self.sel = "page" if self.pages else "menu", []
        elif self.state == "confirm" and self.popup == "lost":
            self.state, self.sel = "page", []
        elif self.state == "confirm":
            self.state, self.final = "popup", [self.rows[k][0] + self.rows[k][1] for k in sorted(self.sel)]
        elif y > 0.88:
            assert x > 0.4, "點到存入剩下的"
            if len(self.sel) == self.slots:
                self.state = "confirm"
            elif not self.sel:
                self.sel = [k for k, r in enumerate(self.rows) if r[3]]
        else:
            k = min(range(len(self.rows)), key=lambda k: abs(self.Y[k] - y))
            k = self.wire.get(k, k)
            if k in self.sel:
                self.sel.remove(k)
            elif k not in self.dead and len(self.sel) < self.slots:
                self.sel.append(k)


def run(game, mode, wanted, limit=160, **kw):
    pol = policy(mode, wanted, shot=game.shot, **kw)
    mem, last = {"acc": {"fruit_policy": pol}}, {}
    for _ in range(limit):
        items = game.items()
        sc = S.classify(items)
        F.note_screen("temple_list" if game.state == "menu" else sc, mem)
        if game.state == "menu":
            break
        last = S.common_step(sc, items, mem)
        CLOCK[0] += 1.2
        if last["kind"] == "stop":
            break
        if last["kind"] == "tap":
            game.tap(last["x"], last["y"])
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
o, a, pol = run(g_, "pick", WANT)
check("手動重建：A11 現在的兩個特級L 擋住：留著、走完、回報達不到", g_.final and "兵命削減之力特級" in g_.final and o["blocked"] and o["completed"], (g_.final, o))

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
check("設定檔：用帳號代號找、種類整理好、預設 L、不准換特級L", w["sets"] == [[A, AS]] and w["min_grade"] == "L" and w["allow_replace_top"] is False and w["mode"] == "pick", w)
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
