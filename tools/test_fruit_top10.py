"""
讀 TOP10 果實組合（fruit_top10.py、ms/screens/fruit_top10.py）：解析、捲動合併、整趟導航、認不出就停、絕不出擊、存回與否。
2027-01-01 iPhone 8 A11 的真實畫面重播（tools/fixtures/temple/live0101 的文字、top10 的圖）；手動重建的有註明。

  python3 tools/test_fruit_top10.py
"""
import copy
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
import fruit_top10 as M  # noqa: E402
from ms.battle import loop as BL  # noqa: E402
from ms.core import team_snap as TS  # noqa: E402
from ms.screens import event as E  # noqa: E402
from ms.screens import fruit as FR  # noqa: E402
from ms.screens import fruit_top10 as TP  # noqa: E402

FAILS, LOGS = [], []
FX = os.path.join(ROOT, "tools", "fixtures")
KEY, OTHER = "1 羈絆主力/A11 (771011168)", "1 羈絆主力/A12 (1)"
M.log = LOGS.append
M.STOPFILE = os.path.join(_TMP, "stop")
M.FE.LEDGER = os.path.join(_TMP, "ledger.json")


def check(name, cond, detail=""):
    print(("ok  " if cond else "FAIL"), name, "" if cond else detail)
    if not cond:
        FAILS.append(name)


def rd(p):
    d = json.load(open(os.path.join(FX, p), encoding="utf-8"))
    return d.get("items") if isinstance(d, dict) else d


live = lambda n: rd(f"temple/live0101/{n}.json")
jpg = lambda n: os.path.join(FX, "temple", "top10", n + ".jpg")
ONE = ["同族加擊", "同族加擊速", "同族加命擊"]
NINE = [ONE, ["同族加擊", "同族加擊速", "熱血友擊"], ["同族加擊", "熱血友擊"], ["同族加擊", "同族加命擊", "熱血友擊"], ["擊種加擊", "擊種加擊速", "擊種加命擊"],
        ["戰型加擊", "戰型加擊速", "戰型加命擊"], ["同族加擊", "同族加擊速"], ["同族加擊速", "熱血友擊"], ["同族加命擊", "熱血友擊"]]

# ---------- 解析（真實畫面） ----------
p48 = TP.parse_combo(live("48"), FR.Pix(jpg("48")))
check("千早的組合：9 組、名次 1～9、還沒到底", [r["kinds"] for r in p48["rows"]] == NINE and [r["rank"] for r in p48["rows"]] == list(range(1, 10)) and not p48["end"], p48)
p24 = TP.parse_combo(live("24_combo"), FR.Pix(jpg("24_combo")))
check("艾兒的組合：第 3、8 名（「．」讀法不同也認得）", p24["rows"][2]["kinds"] == ["同族加擊", "熱血友擊", "加速必殺"] and p24["rows"][7]["kinds"] == ["同族加擊", "熱血友擊"] and all(r["kinds"] for r in p24["rows"]), p24)
check("個別分頁、角色頁、隊伍頁都不是組合", [TP.parse_combo(live(n), None) for n in ("23_top", "47", "45")] == [None] * 3)
check("合併：第 10 名沒看到要寫出來", TP.merge([p48]) == {"sets": NINE, "raw": ["第 10 名：沒有看到"]}, TP.merge([p48]))


def edit(items, text, y, /, **kw):
    """把 y 附近、字是 text 的那一個改掉；kw 空的就拿掉。"""
    out = copy.deepcopy(items)
    i = next(i for i in out if i["text"] == text and abs(i["y"] - y) < 0.01)
    i.update(kw) if kw else out.remove(i)
    return out


def row(items, rank, pix=True):
    p = TP.parse_combo(items, FR.Pix(jpg("48")) if pix else None)
    return p and next(r for r in p["rows"] if r["rank"] == rank)


r = row(edit(live("48"), "熱血友擊", 0.352), 2)
check("第 2 名最後一格整格漏讀：看得到 3 格、讀到 2 格 → 整組丟掉", r["kinds"] is None and "3 格" in r["why"], r)
r = row(edit(live("48"), "同族•加擊速", 0.352), 2, pix=False)
check("中間一格漏讀：沒有圖也看得出來", r["kinds"] is None, r)
r = row(edit(live("48"), "熱血友擊", 0.352, text="熱皿友"), 2)
check("認不得的名字：整組丟掉、原字留著", r["kinds"] is None and "熱皿友" in r["text"], r)
check("　合併後 raw 有名次和原因、其他組照順序", TP.merge([TP.parse_combo(edit(live("48"), "熱血友擊", 0.352, text="熱皿友"), FR.Pix(jpg("48")))])["raw"][0].startswith("第 2 名：")
      and TP.merge([TP.parse_combo(edit(live("48"), "熱血友擊", 0.352, text="熱皿友"), FR.Pix(jpg("48")))])["sets"] == [NINE[0], *NINE[2:]])
r = row(edit(live("48"), "熱血友擊", 0.352, text="同族•加擊"), 2)
check("同一列讀到兩次同一種：整組丟掉", r["kinds"] is None and "兩次" in r["why"], r)
p = TP.parse_combo(edit(edit(live("48"), "3", 0.417), "7", 0.681, text="1"), FR.Pix(jpg("48")))
check("名次漏讀一個、讀錯一個：照位置還原", [r["rank"] for r in p["rows"]] == list(range(1, 10)), p)
m9 = [i for i in live("48") if not (i["x"] < 0.3 and abs(i["y"] - 0.813) < 0.01)] + [{"text": "9 同族•加命擊", "x": 0.196, "y": 0.813, "w": 0.222, "h": 0.02}]
check("名次和名字讀成一塊（個別頁真的發生過，這裡手動重建）", row(m9, 9)["kinds"] == NINE[8], row(m9, 9))
check("名次全部讀不到：不猜", TP.parse_combo([i for i in live("48") if i["x"] > 0.125], FR.Pix(jpg("48"))) is None)
num = lambda m: [dict(i, text=str(m[i["text"]])) if i["text"] in m and i["x"] < 0.125 and 0.25 < i["y"] < 0.83 else i for i in live("48")]
check("名次數字互相矛盾（前 4 列對、後面 5 列差 1）：不猜", TP.parse_combo(num({str(n): n + 1 for n in range(5, 10)}), FR.Pix(jpg("48"))) is None)
check("名次全部多 2（最後一列變第 11 名）：不猜", TP.parse_combo(num({str(n): n + 2 for n in range(1, 10)}), FR.Pix(jpg("48"))) is None)
check("列距不對（第 5 列以下多往下半列）：不猜", TP.parse_combo([dict(i, y=i["y"] + 0.03) if 0.53 < i["y"] < 0.77 else i for i in live("48") if not 0.77 < i["y"] < 0.83], None) is None)
check("分頁亮的是個別：不算組合", TP.parse_combo(live("48"), FR.Pix(jpg("23_top"))) is None)

# ---------- 捲到底（手動重建：48 往上移一列、補第 10 名、捲動條亮到底） ----------
P = TP.ROW_PITCH
LAST = ["同族加擊", "將命削減"]
body = lambda i: 0.25 < i["y"] < 0.83
S_ITEMS = [i for i in copy.deepcopy(live("48")) if not body(i)] + [dict(i, y=i["y"] - P) for i in copy.deepcopy(live("48")) if body(i)]
S_ITEMS += [{"text": t, "x": x, "y": 0.286 + 8 * P, "w": w, "h": 0.02} for t, x, w in (("10", 0.099, 0.04), ("同族•加擊", 0.225, 0.163), ("將命削減", 0.405, 0.131))]
im = Image.open(jpg("48")).convert("RGB")
px = round(P * 1334)
band, last = im.crop((0, 330 + px, 720, 1104)), im.crop((0, 1104 - px, 720, 1104))
im.paste(band, (0, 330)); im.paste(last, (0, 1104 - px))
ImageDraw.Draw(im).rectangle((723, 420, 733, 1108), fill=(160, 160, 160))
S_PNG = os.path.join(_TMP, "scrolled.png")
im.save(S_PNG)
p10 = TP.parse_combo(S_ITEMS, FR.Pix(S_PNG))
check("捲到底：名次 2～10（切掉一半的第 1 列不讀）、知道到底了", p10 and [r["rank"] for r in p10["rows"]] == list(range(2, 11)) and p10["end"] and p10["rows"][-1]["kinds"] == LAST, p10)
check("兩張合併：10 組、沒有丟掉的", TP.merge([p48, p10]) == {"sets": NINE + [LAST], "raw": []}, TP.merge([p48, p10]))
bad = copy.deepcopy(p10)
bad["rows"][0]["kinds"] = ["熱血友擊", "學習"]
check("同一名次兩張讀到不一樣：丟掉", "不一樣" in TP.merge([p48, bad])["raw"][0] and len(TP.merge([p48, bad])["sets"]) == 9)
fix = copy.deepcopy(p48)
fix["rows"][4].update(kinds=None, why="x")
check("一張讀不準、另一張讀得到：用讀得到的", TP.merge([fix, p10])["sets"] == NINE + [LAST])

# ---------- 畫面分類 ----------
check("角色頁 1、2、TOP10 個別、組合", [TP.classify(live(n)) for n in ("21_char", "46", "22_fruit", "47", "50", "23_top", "24_combo", "48")]
      == [TP.CHAR1, TP.CHAR1, TP.CHAR2, TP.CHAR2, TP.CHAR2, TP.SINGLE, TP.COMBO, TP.COMBO])
same = [n for n in sorted(os.listdir(os.path.join(FX, "temple/live0101"))) if n.endswith(".json") and n[:2] not in ("21", "22", "23", "24", "25", "46", "47", "48", "49", "50")]
check("其他真實畫面的分類和原本一樣", all(TP.classify(live(n[:-5])) == E.TEMPLE.classify(live(n[:-5])) for n in same) and len(same) > 30)
check("角色名字", (TP.character(live("46")), TP.character(live("22_fruit"))) == ("使心意相通的「連繫者」千早", "艾兒：破邪模式"))

# ---------- 整趟（真的 play_stage，一個動作換一張） ----------
CL = [5000.0]
BL.time.sleep = lambda s: None
BL.time.time = lambda: CL[0]          # 和 TP.time 是同一個 time 模組
BL.EYES_DIR = os.path.join(_TMP, "eyes")
BL.R.Pacer = type("P", (), {"__init__": lambda s, *a, **k: None, "looked": lambda s, k: None, "tapped": lambda s, w, k: 0.0})


class Dev:
    """frames：[(字, 圖, 看幾次)…]；看幾次是 0 表示要有動作才換下一張。"""
    name, can_switch, cheap_look, settle = "iphone8", True, False, 0.0
    orbs = None

    def __init__(self, frames, m=None):
        self.frames, self.i, self.seen, self.acts, self.kept, self.last_png, self.m = frames, 0, 0, [], [], "", m

    def _next(self):
        if self.i + 1 < len(self.frames):
            self.i, self.seen = self.i + 1, 0

    def look(self):
        CL[0] += 1.3
        if self.frames[self.i][2] and self.seen >= self.frames[self.i][2]:
            self._next()
        self.seen += 1
        self.last_png = self.frames[self.i][1]
        return copy.deepcopy(self.frames[self.i][0])

    def _act(self, *a):
        self.acts.append((TP.classify(self.frames[self.i][0]),) + a)
        if not self.frames[self.i][2]:
            self._next()

    def tap(self, x, y, why): self._act("tap", round(x, 3), round(y, 3), why)
    def drag(self, a, b, ms, why, **k): self._act("drag", a, b, ms, why)
    def keep(self, tag): self.kept.append(tag)
    def launch_game(self): pass
    def kill_game(self): pass
    def aspect(self): return 750 / 1334


f = lambda n, k=0: (live(n), jpg(n) if os.path.exists(jpg(n)) else "", k)
NAV = [f("29_home"), f("03_adv"), f("04_temple"), f("18_gensei"), f("41"), f("42", 3), f("43")]
T45 = os.path.join(FX, "temple", "live0101", "45.jpg")
TEAM, C1, C2, COMBO, SCR = (live("45"), T45, 0), f("46"), f("47"), f("48"), (S_ITEMS, S_PNG, 0)
BACK = [f("50"), f("51"), f("52")]
SEEN_OUT = []


def go(frames, name="A11", kept=False, key=KEY, keep_mark=False):
    """keep_mark：不先清「果實還沒選完」的標記（預設每趟都從沒有標記開始）。"""
    if not keep_mark:
        FR.pending_clear(KEY)
    LOGS.clear()
    dev = Dev(frames, m=type("Ph", (), {"confirm_account": lambda s, a: LOGS.append("confirm " + a)})())
    try:
        res = M.read_top10(dev, key, name, kept, {})
    except BL.RoundFailed as e:
        res = f"{e}"
    SEEN_OUT.append(dev.acts)
    return res, dev


path = M.status_path()
json.dump({OTHER: {"time": "x", "character": "別人", "sets": [["學習"]], "raw": []}}, open(path, "w"))
r, dev = go(NAV + [TEAM, C1, C2, COMBO, SCR] + BACK)
check("整趟：讀到 10 組", isinstance(r, dict) and r["sets"] == NINE + [LAST] and r["raw"] == [], (r, dev.acts))
check("　長按、左滑、TOP10、捲、OK、返回、主選單：位置和真機點過的一樣", [a[1:-1] for a in dev.acts[6:]] == [
    ("drag", (0.207, 0.508), (0.207, 0.509), 1300), ("drag", (0.85, 0.74), (0.15, 0.74), 400), ("tap", 0.116, 0.795),
    ("drag", (0.5, 0.75), (0.5, 0.45), 600), ("tap", 0.5, 0.891), ("tap", 0.09, 0.075), ("tap", 0.087, 0.987)], dev.acts[6:])
d = json.load(open(path))
check("　寫檔：格式對、別的帳號沒動、沒有留暫存檔", d[OTHER]["character"] == "別人" and set(d[KEY]) == {"time", "character", "team", "face", "equipped", "sets", "raw"} and d[KEY]["character"] == "使心意相通的「連繫者」千早"
      and d[KEY]["sets"] == NINE + [LAST] and not [x for x in os.listdir(os.path.dirname(path)) if x.endswith(".tmp")], d)
got_ = FR.top10_bind(KEY)
check("　可以拿來綁定：隊伍、第一位的名字、頭像都有；再讀到同一隻的頭像（51，另一張真圖）對得上、別隊的第一位對不上", FR.bound(got_) and got_["team"] == "隊伍1" and "千早" in got_["leader"]
      and TS.same_face(got_["face"], TS.face(jpg("51"), (0, 0, 1, 1), live("51")))
      and not TS.same_face(got_["face"], TS.face(os.path.join(FX, "training/demo/iphone8/121738.png"), (0, 0, 1, 1), rd("training/demo/iphone8/121738.vision.json"))), got_)
T3 = [rd(p_) for p_ in ("coop_items_1211/r1_team_6216.vision.json", "bond/20261104-224806/iphone8/074.vision.json")]
SLIDE = [dict(i, x=i["x"] + 0.03) for i in live("45")]          # 手動重建：整頁還在滑（隊伍小圖 A14、A09 就是這樣）
check("　多人隊伍頁（三格，真圖）、還在滑的隊伍頁、別的畫面：位置不對，不裁頭像", [TS.face(T45, (0, 0, 1, 1), it_) for it_ in (*T3, SLIDE, live("43"), [])] == [""] * 5 and TS.face_sim("", "") == TS.face_sim("x", "x") == -1)
r, dev = go(NAV + [(live("45"), "", 0), C1, C2])
check("隊伍頁讀不到第一位的頭像：不長按、停（綁定不了就沒有用）", isinstance(r, str) and "頭像" in r and not any(a[1] == "drag" for a in dev.acts), (r, dev.acts))
r, dev = go(NAV + [TEAM, C1, C2, f("23_top"), COMBO, SCR] + BACK)
check("TOP10 先開在個別：點組合 (0.724,0.183)", isinstance(r, dict) and ("tap", 0.724, 0.183) in [a[1:4] for a in dev.acts], dev.acts)
r, dev = go(NAV + [TEAM, C1, C2, (live("48"), jpg("48"), 20)] + [COMBO] + BACK)
check("往下捲沒反應：捲 2 次就用看得到的 9 組，第 10 名寫進 raw", isinstance(r, dict) and r["sets"] == NINE and r["raw"] == ["第 10 名：沒有看到"] and sum("往下捲" in a[-1] for a in dev.acts) == 2, (r, dev.acts))
r, dev = go(NAV + [(live("45"), T45, 12), TEAM, C1, C2, COMBO, SCR] + BACK)
check("長按沒反應：等過再按，最多 2 次", isinstance(r, str) and sum("長按" in a[-1] for a in dev.acts) == 2 and all(a[0] != "team" or a[1] == "drag" for a in dev.acts), (r, dev.acts))
r, dev = go(NAV + [(live("45"), T45, 7), C1, C2, COMBO, SCR] + BACK)
check("　慢一點才換頁：照常讀完", isinstance(r, dict), (r, dev.acts))
r, dev = go([f("29_home", 2)] + NAV + [TEAM, C1, C2, COMBO, SCR] + BACK, kept=True)
check("沿用手機存檔：核對無誤才寫帳號記錄、才往下走", isinstance(r, dict) and "confirm " + KEY in LOGS, (r, LOGS[:3]))

r, dev = go(NAV + [TEAM, C1, C2, (edit(live("48"), "熱血友擊", 0.352, text="將命削減"), jpg("48"), 1), (live("48"), jpg("48"), 0), SCR] + BACK)      # 第一張讀錯（手動重建）
check("組合頁前後兩張讀到不同：不採用第一張", isinstance(r, dict) and r["sets"] == NINE + [LAST] and r["raw"] == [], r)
half = [i for i in live("47") if i["text"] != "No.6483"]      # 手動重建：角色頁換頁途中少讀角色編號
r, dev = go(NAV + [TEAM, C1, (half, jpg("47"), 2), C2, COMBO, SCR] + BACK)
check("角色頁換頁途中認不出（有 TOP10、之力）：不當成果實頁，照常讀完、沒有標記", TP.classify(half) == "unknown" and FR.fruit_words(half) and isinstance(r, dict) and FR.pending_get(KEY) is None, (r, FR.pending_get(KEY)))

# ---------- 停：不點 ----------
r, dev = go(NAV, name="A12")
check("暱稱不對：一下都不點、停", isinstance(r, str) and dev.acts == [], (r, dev.acts))
t2 = (edit(live("45"), "隊伍1", 0.439, text="隊伍2"), T45, 0)
r, dev = go(NAV + [t2])
check("停在隊伍2：照當下的隊伍讀，不換隊、不出擊（長按沒反應就停）", "長按" in r and [a[1] for a in dev.acts[6:]] == ["drag", "drag"], (r, dev.acts))
r, dev = go(NAV + [(edit(live("45"), "-原生神殿-", 0.322, text="-光明神殿-"), "", 0)])
check("隊伍頁不是這一關：停", "標題" in r and len(dev.acts) == 6, r)
r, dev = go(NAV + [(edit(live("45"), "一次編組", 0.588, y=0.62), "", 0)])
check("隊伍頁版面和量的時候不同：不長按、停", "量過" in r and len(dev.acts) == 6, r)

more = lambda n, text, x, y: (live(n) + [{"text": text, "x": x, "y": y, "w": 0.1, "h": 0.02}], jpg(n) if os.path.exists(jpg(n)) else "", 0)      # 真圖加一個字（手動重建）
r, dev = go(NAV + [more("45", "獎勵關卡", 0.6, 0.35)])
check("隊伍頁副標題有「獎勵關卡」：停，不長按", "獎勵關卡" in r and len(dev.acts) == 6, r)
r, dev = go(NAV + [TEAM, C1, more("47", "重置", 0.17, 0.795), COMBO])
check("TOP10 旁邊有「重置」：不點、停", "重置" in r and len(dev.acts) == 8, (r, dev.acts[-1]))
blank = lambda n: ([], "", n)
r, dev = go(NAV + [(*TEAM[:2], 1), blank(0)])
check("隊伍頁只看到一張：不長按", isinstance(r, str) and len(dev.acts) == 6, (r, dev.acts[-1]))
r, dev = go(NAV + [TEAM, (*C1[:2], 1), blank(0)])
check("角色頁只看到一張：不左滑", isinstance(r, str) and len(dev.acts) == 7, (r, dev.acts[-1]))
r, dev = go(NAV + [TEAM, C1, (*C2[:2], 1), blank(0)])
check("角色頁第 2 頁只看到一張：不點 TOP10", isinstance(r, str) and len(dev.acts) == 8, (r, dev.acts[-1]))
r, dev = go(NAV + [COMBO])
check("沒經過隊伍頁就看到 TOP10 視窗：停", isinstance(r, str) and len(dev.acts) == 6, r)
r, dev = go(NAV + [TEAM, COMBO])
check("沒經過角色頁就看到 TOP10 視窗：停，不讀", "不知道是哪個角色" in r and len(dev.acts) == 7, r)
real_play = M.F.play_stage
M.F.play_stage = lambda d_, acc, *a, **k: acc["on_read"]({"character": "x", "sets": [["學習"]], "raw": []}) or "no_new"
r, dev = go([TEAM])
M.F.play_stage = real_play
check("讀完了、但主迴圈不是 done：算失敗（不存回）", r == "沒有讀完（no_new）", r)
M.F.play_stage = lambda d_, acc, *a, **k: acc["on_read"]({"character": "x", "sets": [["學習"]], "raw": []}) or M.STOP.set() or "done"
r, dev = go([TEAM])
M.F.play_stage = real_play
M.STOP.clear()
check("讀完的同時按了停止：算失敗（不存回）", r == "已停止", r)
temple, TP.E.TEMPLE = TP.E.TEMPLE, type("T", (), {"step": staticmethod(lambda *a: {"kind": "shoot", "why": "x"})})
a = TP.step("home", live("29_home"), {"acc": {}})
TP.E.TEMPLE = temple
check("原本導航回了點、滑、等以外的動作：停", a["kind"] == "stop" and "shoot" in a["why"], a)
menu = rd("ui_1222/iphone8_evolve.vision.json")
r, dev = go([(menu, "", 0)])
check("登入時是其他選單頁：只點底部主選單，一直回不去就停", TP.classify(menu) == "menu_other" and isinstance(r, str) and dev.acts and all(a[1] == "tap" and a[2] < 0.15 and a[3] > 0.95 for a in dev.acts), (r, dev.acts))
r, dev = go(NAV + [TEAM, C1, C2, COMBO, SCR, BACK[0], (edit(live("45"), "主選單", 0.987, y=0.60), "", 0)])
check("隊伍頁的「主選單」不在最底下：不點、停", "主選單" in r and len(dev.acts) == 12, (r, dev.acts[-1]))
cut = [{"text": t, "x": 0.5, "y": y, "w": w, "h": 0.02} for t, y, w in (("剛剛的資料處理於途中中斷了。", 0.45, 0.6), ("OK", 0.6, 0.1))]      # 手動重建：沒讀到「英雄果實」那一行
risky, M.FE.last_risky = M.FE.last_risky, lambda k: True
r, dev = go([(cut, "", 0)])
M.FE.last_risky = risky
check("上次打輸／出錯的帳號、登入問要不要接著中斷的：不點、停", isinstance(r, str) and dev.acts == [], (r, dev.acts))

resume = rd("training/live1108/iphone8_resume_quest.vision.json")
prompt = rd("bond/fruit2/01_resume_prompt.vision.json")
page = rd("bond/fruit2/03_fruit.vision.json")
orbs = rd("training/live1119/iphone7_continue_orbs.vision.json")
stam = rd("bond/ipad_stamina.vision.json")
fight = rd("training/demo/iphone8/121757.vision.json")
weird = [{"text": "沒看過的畫面", "x": 0.5, "y": 0.5, "w": 0.3, "h": 0.02}]                       # 手動重建
popup = [{"text": "沒看過的視窗", "x": 0.5, "y": 0.4, "w": 0.3, "h": 0.02}, {"text": "請確認", "x": 0.5, "y": 0.5, "w": 0.3, "h": 0.02}, {"text": "OK", "x": 0.5, "y": 0.6, "w": 0.1, "h": 0.02}]      # 手動重建
SCREENS = {"中斷的關卡": resume, "果實資料處理中斷": prompt, "果實頁": page, "寶珠接關": orbs, "體力不夠": stam, "戰鬥": fight}
FRUITY = ("果實資料處理中斷", "果實頁")


def mark_ok(where, name, r):
    """看到提示窗、果實頁要記「果實還沒選完」（刷羈絆才會跳過）；其他畫面不可以記。"""
    m = FR.pending_get(KEY)
    check(f"　{where}：標記{'有記、字裡有怎麼清' if name in FRUITY else '不記'}", (m or {}).get("at") == "fruit" and m["mode"] == "observe" and FR.clear_cmd(KEY) in r if name in FRUITY else m is None, (m, r))


for name, scr in SCREENS.items():
    r, dev = go([(scr, "", 0)])
    check(f"登入時是「{name}」：不點、停", isinstance(r, str) and dev.acts == [], (r, dev.acts))
    mark_ok(f"登入時是「{name}」", name, r)
WHERE = {"進選單後": NAV[:3], "隊伍頁前": NAV, "長按後": NAV + [TEAM], "角色頁": NAV + [TEAM, C1], "TOP10 視窗": NAV + [TEAM, C1, C2], "讀完後": NAV + [TEAM, C1, C2, COMBO, SCR], "返回後": NAV + [TEAM, C1, C2, COMBO, SCR, BACK[0]]}
for where, head in WHERE.items():
    for name, scr in dict(SCREENS, 沒看過的畫面=weird, 沒看過的視窗=popup).items():
        r, dev = go(head + [(scr, "", 0)])
        check(f"{where}跳「{name}」：不點、停", isinstance(r, str) and len(dev.acts) == len([x for x in head if not x[2]]), (r, dev.acts[-2:]))
        mark_ok(f"{where}跳「{name}」", name, r)
for name in FRUITY:
    r, dev = go([(SCREENS[name], "", 0)], kept=True)
    check(f"沿用手機存檔、登入時是「{name}」：不點、停", isinstance(r, str) and dev.acts == [], (r, dev.acts))
    mark_ok("沿用手機存檔", name, r)
    check("　下次不啟動", "還沒選完" in M.refusal("iphone8", KEY))
fade = rd("temple/live0101_run/fruit_fade.vision.json")
r, dev = go([(fade, os.path.join(FX, "temple/live0101_run/fruit_fade.jpg"), 0)] + NAV)
check("登入時是果實頁的淡入畫面：一下都不點、停", TP.classify(fade) == "unknown" and isinstance(r, str) and dev.acts == [], (r, dev.acts))
mark_ok("果實頁淡入", "果實頁", r)
FR.pending_set(KEY, mode="pick", at="battle", why="測試")
r, dev = go([(page, "", 0)], keep_mark=True)
m = FR.pending_get(KEY)
check("原本有選取模式的標記：升成 fruit，模式不改成觀察", (m["mode"], m["at"]) == ("pick", "fruit") and dev.acts == [], m)
with open(FR.pending_path(), "w") as fh:
    fh.write("壞掉")
r, dev = go([(prompt, "", 0)], keep_mark=True)
check("標記檔壞掉：不點、停，寫明記不下來，不覆蓋", "記不下來" in r and dev.acts == [] and open(FR.pending_path()).read() == "壞掉", r)
os.remove(FR.pending_path())
r, dev = go(NAV + [TEAM, C1, C2, (edit(live("48"), "OK", 0.891), jpg("48"), 0)])
check("TOP10 視窗讀不到 OK：停", isinstance(r, str), r)
NODIGIT = [i for i in live("48") if i["x"] > 0.125 or not 0.25 < i["y"] < 0.83]
t0, before = CL[0], open(path).read()
r, dev = go(NAV + [TEAM, C1, C2, (NODIGIT, jpg("48"), 0)])
check("TOP10 視窗一直讀不到名次：約 25 秒就停，不寫檔", TP.classify(NODIGIT) == TP.DIALOG and isinstance(r, str) and "top10_dialog" in r and CL[0] - t0 < 90 and open(path).read() == before, (r, CL[0] - t0))
r, dev = go(NAV + [TEAM, C1, C2, COMBO, (NODIGIT, jpg("48"), 20), COMBO] + BACK)
check("捲動後讀不到名次：前面 9 組照寫、照常離開", isinstance(r, dict) and r["sets"] == NINE and r["raw"] == ["第 10 名：沒有看到"], (r, dev.acts[6:]))
r, dev = go(NAV[:-1] + [f("42", 15)] + NAV[-1:] + [TEAM, C1, C2, COMBO, SCR] + BACK)
check("過場比較久（15 張）：繼續等，照常讀完", isinstance(r, dict), r)
r, dev = go(NAV + [TEAM, C1, C2, COMBO, SCR, (live("50"), jpg("51"), 0)])
check("角色頁看不到藍色返回鍵：不點、停", "返回鍵" in r and len(dev.acts) == 11, (r, dev.acts[-2:]))
r, dev = go(NAV + [TEAM, C2, TEAM])
check("還沒讀到就回到隊伍頁：停，不再長按", "回到隊伍頁" in r, r)
check("要點的地方有「出擊」：不點", TP.near_never(live("45"), 0.5, 0.812) == "出擊" and TP.near_never(live("45"), 0.087, 0.987) == "")

# ---------- 寫檔保護 ----------
for bad_res in ({"sets": [], "raw": [], "character": "x"},):
    try:
        M.save_result(KEY, bad_res); got = "寫了"
    except ValueError:
        got = "擋下"
    check("空的結果不寫", got == "擋下")
open(path, "w").write("壞掉")
r, dev = go(NAV + [TEAM, C1, C2, COMBO, SCR] + BACK)
check("結果檔壞掉：不覆蓋、停", "寫不進去" in r and open(path).read() == "壞掉", r)
os.remove(path)

# ---------- 帳號切換與收尾（真的 run_small_accounts，假手機） ----------
M.FE.ACCOUNTS_JSON = os.path.join(_TMP, "accounts.json")
json.dump({KEY: {"name": "A11", "path": KEY}, OTHER: {"name": ""}}, open(M.FE.ACCOUNTS_JSON, "w"))
M.R.orb_ledger = type("O", (), {"script_name": staticmethod(lambda: "t"), "begin": staticmethod(lambda *a: None), "end": staticmethod(lambda *a: None)})
sys.path.insert(0, M.FE.MSCTL_DIR)
import msctl  # noqa: E402
msctl.sync_after_saveback = lambda phone, path, log_fn=None, backup=True: phone.calls.append("sync")


class Phone:
    def __init__(self, kept=False, untouched=False):
        self.calls, self.kept, self.untouched, self.state = [], kept, untouched, os.path.join(_TMP, "state")

    def switch(self, path, save_current=True, if_changed="stop"):
        self.calls.append(f"switch {if_changed}")
        if self.untouched:
            e = RuntimeError("手機上的存檔有變動")
            e.untouched = True
            raise e
        return self.kept

    def saveback(self, path): self.calls.append("saveback")
    def kill_game(self): self.calls.append("kill")
    def mark_left(self, path): self.calls.append("left")
    def confirm_account(self, path): self.calls.append("confirm")
    def unsynced(self, path): return False


def acct(frames, keep=False, **kw):
    M.STOP.clear()
    M.R.END_NOTES.clear()
    LOGS.clear()
    dev = Dev(frames, m=Phone(**kw))
    M.small_run(dev, KEY, keep)
    SEEN_OUT.append(dev.acts)
    return dev.m.calls


FULL = NAV + [TEAM, C1, C2, COMBO, SCR] + BACK
check("成功：換帳號 → 存回 → 同步", acct(FULL) == ["switch stop", "saveback", "sync"], LOGS[-4:])
check("沿用手機存檔成功：寫帳號記錄、存回", acct(FULL, keep=True, kept=True) == ["switch keep", "confirm", "saveback", "sync"], LOGS[-4:])
check("途中認不出：關遊戲、不存回，最後一行有原因", acct(NAV + [TEAM, (weird, "", 0)]) == ["switch stop", "kill", "left"] and "TOP10 沒有讀完" in M.R.end_note(), (LOGS[-4:], M.R.end_note()))
check("讀完、回程失敗：不存回，原因寫明已經寫檔", "saveback" not in acct(FULL[:-3] + [(weird, "", 0)]) and "已經讀完並寫檔" in M.R.end_note(), M.R.end_note())
check("讀完、回主選單的暱稱是別人：不存回", "saveback" not in acct(FULL[:-1] + [(edit(live("52"), "A11", 0.094, text="A12"), "", 0)]) and "已經讀完並寫檔" in M.R.end_note(), (LOGS[-4:], M.R.end_note()))
check("讀完、主選單的暱稱只讀到一張：不存回", "saveback" not in acct(FULL[:-1] + [(*BACK[-1][:2], 1), (edit(live("52"), "A11", 0.094), "", 0)]), LOGS[-4:])
check("登入就是果實頁：關遊戲、不存回、有標記", acct([(page, "", 0)]) == ["switch stop", "kill", "left"] and FR.pending_get(KEY)["at"] == "fruit", LOGS[-4:])
FR.pending_clear(KEY)
check("手機上的存檔有變動：不關、不存、不點", acct(FULL, untouched=True) == ["switch stop"] and SEEN_OUT[-1] == [], LOGS[-4:])
open(M.STOPFILE, "w").close()
check("按了停止：不存回", "saveback" not in acct(FULL))
os.remove(M.STOPFILE)
check("沒有動到活動冒險的帳號狀態", not os.path.exists(M.FE.LEDGER))

# ---------- 啟動前 ----------
check("iPhone 8 可以，別台不行", M.refusal("iphone8", KEY) == "" and bool(M.refusal("iphonexs", KEY)) and bool(M.refusal("ipad", KEY)))
FR.pending_set(KEY, mode="observe", why="測試")
check("果實還沒選完：不啟動", "還沒選完" in M.refusal("iphone8", KEY))
FR.pending_clear(KEY)


def start(*a):
    sys.argv = ["fruit_top10.py", *a]
    opened, M.R.open_devices = M.R.open_devices, lambda *x: LOGS.append("開裝置") or []
    LOGS.clear()
    try:
        M.main()
    except SystemExit as e:
        return str(e)
    finally:
        M.R.open_devices = opened
    return "開裝置" in LOGS


check("沒給帳號、帳號不在名單、沒有暱稱、參數打錯、別台：不開裝置", all(isinstance(start(*a), str) for a in ((), ("--account", "沒有這個"), ("--account", OTHER), ("--account", KEY, "--go"), ("--account", KEY, "--device", "main16pm"))))
check("正常參數：走到開裝置", start("--device", "iphone8", "--account", KEY, "--keep-phone-save") is True, LOGS)

check("角色頁第 1 頁：能力多、版面往上移也認得（A12 烏列爾真圖）", TP.classify(rd("temple/top10/a12_char1.vision.json")) == TP.CHAR1)
up = [dict(i, y=i["y"] - 0.071) if i["y"] > 0.78 and i["y"] < 0.98 else i for i in live("47")]      # 手動重建：三格果實時面板高一段
check("角色頁第 2 頁：面板高度不同也認得、也讀得出果實", TP.classify(up) == TP.CHAR2 and len(TP.equipped(up)) == 2, (TP.classify(up), TP.equipped(up)))
check("角色頁第 2 頁：讀出裝著的果實（L 漏字照效果數字補）", TP.equipped(live("47")) == ["兵命削減 特級L", "將命削減 特級L"], TP.equipped(live("47")))
check("　整趟有寫進結果檔", d[KEY]["equipped"] == ["兵命削減 特級L", "將命削減 特級L"], d[KEY].get("equipped"))

# ---------- 所有跑過的動作 ----------
acts = [a for d_ in SEEN_OUT for a in d_]
check("隊伍頁只有長按第一位、或點底部主選單；沒有任何一下點在出擊", {a[1:4] for a in acts if a[0] == "team"} == {("drag", (0.207, 0.508), (0.207, 0.509)), ("tap", 0.087, 0.987)}
      and not any(a[1] == "tap" and abs(a[2] - 0.5) < 0.2 and abs(a[3] - 0.812) < 0.04 and a[0] == "team" for a in acts), {a[:4] for a in acts if a[0] == "team"})
check("沒有碰手機", no_phone.HITS == [], no_phone.HITS)
print("全部通過" if not FAILS else f"失敗 {len(FAILS)}：{FAILS}")
sys.exit(1 if FAILS else 0)
