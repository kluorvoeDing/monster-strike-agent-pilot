"""
英雄果實：讀果實頁、決定留哪幾個、照計畫選（2027-01-01，刷神殿用）。

只有 acc 帶著 fruit_policy 的流程（farm_event 的神殿關卡）才會走到這裡（common.common_step 開頭分流）；
刷羈絆和其他腳本沒有這個鍵，照舊用 common.fruit_step。

兩種模式：
  observe（預設）：每一顆都寫日誌、存圖，然後一律照「依照原樣」留著原本的。
  pick          ：照「想要的組合」選；看不清楚、清單沒看完就留著原本的。
兩種模式按確認框的 OK 之前都要：連續兩張讀到一樣、橘框剛好是計畫要留的那幾列、沒有「還有N個」、確認框的名字對得上。
絕不點：存入剩下的、右邊的瓶子／勾選欄、重新抽選、重置、ON／OFF。

畫面事實（iPhone 8 750x1334 量的，tools/fixtures/bond/{fruit2,live1106,live1107}）：
- 裝著的不一定在最上面（清單照等級排，live1107 第 2 列是 NEW）；裝著的＝沒有 NEW 而且卡片是淺藍色，新的是灰色。
- 橘框會一明一暗地閃（live1106 two_picks_b 暗到 (80,47,30)），所以用比例判斷，而且框數要和「還有N個」對得上才算數。
- 右邊捲動條亮到底才是整份看完；一次只看得到 6 列。選取模式遇到 7 列以上就捲到底、兩頁合併（temple/live0102_b07/scroll，7 列實拍；
  8 列以上、選了之後再捲動沒有真實畫面）。只在最上面和最下面兩個固定位置讀、點、核對，中間位置一律只當過場。
- OCR 會漏掉等級的「L」（「特級 ）」），所以等級一定要和效果的數字一致。

命令列（不碰手機）：python3 -m ms.screens.fruit --list ／ --clear "<帳號路徑>"   看／清掉「果實還沒選完」的標記
"""
import fcntl
import json
import os
import re
import sys
import time
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from ms import ROOT as HERE
from ms.core import team_snap as TS

Item = Dict[str, Any]
Row = Dict[str, Any]
Action = Dict[str, Any]

FRUIT_SCREENS = ("fruit", "fruit_list", "fruit_confirm", "fruit_popup", "fruit_replaced")
FRUIT_DEVICES = ("iphone8",)          # 橘框、卡片顏色、捲動條的位置只在 iPhone 8（750x1334）量過；其他裝置先不開放

# ---------- 果實種類與效果數字 ----------
STATS = {"加擊": ("atk",), "加速": ("spd",), "加命": ("hp",), "加擊速": ("atk", "spd"), "加速命": ("spd", "hp"), "加命擊": ("hp", "atk")}
FAMILIES = {"同族": "種族", "擊種": "攻擊方式", "戰型": "類型"}          # 名字 → 效果說明裡的字（戰型：「戰鬥類型」常讀成「戰門類型」）
# 單一數字的果實：效果說明要出現的字（沒有實機畫面的寫 None＝不核對）
SINGLES: Dict[str, Optional[str]] = {
    "熱血友擊": "友情技", "將命削減": "BOSS的", "兵命削減": "BOSS以外", "傷害減輕": "傷害量", "一擊失心": "昏迷", "加速必殺": None,
    "耐毒": "毒", "小小治癒": "恢復", "愛心強化": "愛心", "學習": "經驗值", "發財": "金幣", "超速過關": "超速過關", "S級別": "測速",
    "賺取點數": "點數"}
KINDS = tuple(f + s for f in FAMILIES for s in STATS) + tuple(SINGLES)      # 32 種，和「出現一覽」的表一樣
GRADES = ("特級", "M", "L", "EL")
RANK = {"EL": 2, "L": 1}              # 值得留的等級；其他（特級M、特級、1級…）都是 0


# 特級／特級M／特級L／特級EL 的數字。來源：GameWith 6672（日版表，2027-01-01 讀）；和台版實機畫面對過的：
# 同族加擊 M2500 L3000、同族加擊速 M1600+21.2、同族加命擊 L2000、同族加速 L33.3、擊種加擊 L1500、擊種加命 特級750 L1250、
# 戰型加命擊 特級600、熱血友擊 L25 EL27.5、將命／兵命 L16、小小治癒 M900、超速過關 特級7。其餘是日版的數字，台版沒看過
_BIG = {"atk": (2000, 2500, 3000, 3300), "spd": (20, 26.6, 33.3, 36.6), "hp": (1500, 2000, 2500, 2750),
        "v2": (1200, 1600, 2000, 2200), "s2": (16, 21.2, 26.6, 29.3)}
_SMALL = {"atk": (1000, 1250, 1500, 1650), "spd": (10, 13.3, 16.6, 18.3), "hp": (750, 1000, 1250, 1375),
          "v2": (600, 800, 1000, 1100), "s2": (8, 10.6, 13.2, 14.5)}
_ONE = {"熱血友擊": (20, 22.5, 25, 27.5), "將命削減": (12, 14, 16, 17), "兵命削減": (12, 14, 16, 17), "傷害減輕": (20, 22.5, 25, 27.5),
        "加速必殺": (3, 4, 5, 6), "耐毒": (90, 95, 99, 99.9), "小小治癒": (800, 900, 1000, 1200), "愛心強化": (10, 12.5, 15, 20),
        "學習": (50, 55, 60, 65), "發財": (50, 55, 60, 70), "超速過關": (7, 8, 9, 10), "S級別": (60, 90, 120, 150),
        "賺取點數": (60, 80, 100, 120)}      # 一擊失心沒有數字：等級沒辦法核對


def _table(kind: str) -> List[Dict[str, float]]:
    """這種果實 特級／M／L／EL 各自的數字；沒有數字可以核對的回空清單。"""
    if kind in _ONE:
        return [{"n": float(v)} for v in _ONE[kind]]
    fam, st = kind[:2], STATS.get(kind[2:])
    if fam not in FAMILIES or not st:
        return []
    t = _BIG if fam == "同族" else _SMALL
    if len(st) == 1:
        return [{st[0]: float(v)} for v in t[st[0]]]
    cols = [t["s2"] if s == "spd" else t["v2"] for s in st]
    return [{st[0]: float(a), st[1]: float(b)} for a, b in zip(*cols)]


def _n(t: str) -> str:
    return re.sub(r"\s", "", t or "")


_NAME_FIX = str.maketrans({"撃": "擊", "聚": "擊", "整": "擊", "聖": "擊", "愈": "癒", "戦": "戰"})     # 「擊」讀錯過的樣子（bond 的真實畫面）


def canon_kind(name: str) -> Optional[str]:
    """果實名字（清單「同族之絆•加擊」、確認框「同族•加擊」、TOP10、出現一覽、使用者寫的）→ 32 種之一；認不得回 None。"""
    s = re.sub(r"[^\w]|之絆|之力", "", _n(name).translate(_NAME_FIX))
    s = {"愛心": "愛心強化", "s級別": "S級別"}.get(s, s)
    return s if s in KINDS else None


def _numbers(kind: str, effect: str) -> Optional[Dict[str, float]]:
    """效果說明裡的數字。說明和名字對不上（漏字、另一種果實）回 None。"""
    t = _n(effect)
    num = lambda s: float(s.replace(",", "").rstrip("."))
    try:
        if kind in SINGLES:
            word = SINGLES[kind]
            if word and word not in t:
                return None
            ns = re.findall(r"\d[\d.,]*", t)
            return {"n": num(ns[0])} if len(ns) == 1 else None
        if FAMILIES[kind[:2]] not in t:
            return None
        found = {}
        for key, pat in (("atk", r"攻.?力提升(\d[\d.,]*)"), ("hp", r"HP提升(\d[\d.,]*)"), ("spd", r"[速連]度提升(\d[\d.,]*)")):
            m = re.search(pat, t)
            if m:
                found[key] = num(m.group(1))
        return found if set(found) == set(STATS[kind[2:]]) else None
    except ValueError:
        return None


def norm_fruit(text: str, effect: str) -> Dict[str, Any]:
    """清單上的一列（名字＋括號裡的等級、效果說明）→ {"kind", "grade", "why"}。
    grade：EL／L／M／特級（都和效果數字對過）、「1級M」之類（比特級的數字小）、"unknown"（對不上、沒有數字可以核對）。
    「特級 ）」這種漏字的，等級照效果數字；讀到別的字（特級M 卻是 L 的數字、「特級Eり」）一律 unknown。"""
    m = re.match(r"(.+?)[（(](.*)$", _n(text))
    kind = canon_kind(m.group(1)) if m else None
    if not m or not kind:
        return {"kind": kind, "grade": "unknown", "why": f"名字讀不清楚（{text}）"}
    g = re.sub(r"[^\w]", "", m.group(2)).upper().replace("凵", "L")      # 「L）」黏成「凵」（2027-01-01 A12 角色頁）；下面照樣要和效果數字一致
    g = "特級L" if g == "特級口" else g                                       # 也黏成過「口」（同一天 A09 角色頁）
    unk = lambda why: {"kind": kind, "grade": "unknown", "why": why}
    low = re.fullmatch(r"[12]級(L|M)?", g)
    table = _table(kind)
    if low and not table:
        return {"kind": kind, "grade": g, "why": "沒有數字可以核對，照讀到的等級"}
    if not table:
        return unk(f"{kind} 的效果沒有數字，等級沒辦法核對（讀到「{g}」）")
    got = _numbers(kind, effect)
    if got is None:
        return unk(f"效果說明讀不完整或和名字對不上（{effect}）")
    if low:
        if all(got[k] < table[0][k] for k in got):
            return {"kind": kind, "grade": g, "why": ""}
        return unk(f"寫「{g}」，效果卻是特級的數字（{effect}）")
    hit = [GRADES[i] for i, row in enumerate(table) if all(abs(row[k] - got[k]) < 1e-6 for k in got)]
    if len(hit) != 1:
        return unk(f"效果數字不在表上（{effect}）")
    tail = g[2:] if g.startswith("特級") else None
    if tail is None or tail not in ("", "M", "L", "EL"):
        return unk(f"等級讀不清楚（「{m.group(2)}」）")
    if kind == "耐毒" and hit[0] == "L" and not tail and re.search(r"99\s*[.．,，]", effect):
        return unk(f"99 後面有小數點，可能是 EL 的 99.9（{effect}）")
    if tail in ("", hit[0]):
        return {"kind": kind, "grade": hit[0], "why": "等級的字漏讀，照效果數字" if not tail and hit[0] != "特級" else ""}
    return unk(f"等級讀到「特級{tail}」，效果卻是{hit[0]}的數字（{effect}）")


def label(r: Row) -> str:
    """日誌用：「同族加擊 特級L」。"""
    g = r.get("grade") or "?"
    return f"{r.get('kind') or r.get('text') or '?'} {'特級' + g if g in ('M', 'L', 'EL') else '等級不明' if g == 'unknown' else g}"


# ---------- 看圖 ----------
class Pix:
    """一張截圖，用遊戲座標取色。"""

    def __init__(self, png: str, rect: Sequence[float] = (0, 0, 1, 1)) -> None:
        from PIL import Image
        with Image.open(png) as im:
            self.im = im.convert("RGB")
        self.rect = rect

    def at(self, gx: float, gy: float) -> Tuple[int, int, int]:
        w, h = self.im.size
        x0, y0, x1, y1 = self.rect
        x, y = int((x0 + gx * (x1 - x0)) * w), int((y0 + gy * (y1 - y0)) * h)
        return self.im.getpixel((min(max(x, 0), w - 1), min(max(y, 0), h - 1)))

    def light(self, gx: float, gy: float, rx: float, ry: float) -> float:
        """一小塊的平均亮度。"""
        w, h = self.im.size
        x0, y0, x1, y1 = self.rect
        box = tuple(int(v) for v in ((x0 + (gx - rx) * (x1 - x0)) * w, (y0 + (gy - ry) * (y1 - y0)) * h,
                                     (x0 + (gx + rx) * (x1 - x0)) * w, (y0 + (gy + ry) * (y1 - y0)) * h))
        return float(self.im.crop(box).convert("L").resize((1, 1), 4).getpixel((0, 0)))      # 4＝BOX：真正的平均


BORDER_X = (8 / 750, 10 / 750, 12 / 750)       # 橘框左邊那一條（14 px 以上就是卡片）
BORDER_MIN = 0.7
CARD_XY = (0.03, -0.005)                       # 卡片左上角的底色：裝著的淺藍、新的灰
ROW_STEP = 0.0968
ROW_LAST_Y = 0.80                              # 第 6 列名字的 y 約 0.786；再下面看不到
SCROLL_X, SCROLL_TOP, SCROLL_END = 0.975, 0.285, 0.81


def _orange(c: Sequence[int]) -> bool:
    return c[0] > 40 and c[0] > 1.4 * c[1] and c[0] > 1.8 * c[2]


def _grey(c: Sequence[int]) -> bool:
    return max(c) - min(c) <= 12 and c[0] > 110


def bordered(pix: Pix, y: float) -> bool:
    """名字在 y 的那一列有沒有橘框（＝選起來了）。框會閃，暗的時候也要認得，所以看顏色比例。"""
    px = [pix.at(x, y + k * 0.004) for x in BORDER_X for k in range(-2, 11)]
    return sum(map(_orange, px)) / len(px) >= BORDER_MIN


def card_owner(pix: Pix, y: float) -> Optional[str]:
    """卡片底色：equipped（淺藍）／new（灰）／None（不是卡片，或看不出來）。"""
    c = pix.at(CARD_XY[0], y + CARD_XY[1])
    if min(c) < 25:
        return None
    if c[2] > 1.25 * c[0] and c[1] > c[0]:
        return "equipped"
    return "new" if max(c) - min(c) <= 14 else None


DARK = 60                                      # 整張平均亮度比這個低＝還在淡入／淡出（猜的門檻；真圖：淡入 14、果實頁 53、「超級稀有」動畫 127）


def dark(pix: Pix) -> bool:
    return pix.light(0.5, 0.5, 0.5, 0.45) < DARK


def fruit_words(items: List[Item]) -> bool:
    """畫面上有果實頁的字（標題、TOP10、果實名字、底部按鈕）：果實頁還在淡入、分類認不出時也看得出來（temple/live0101_run/fruit_fade）。"""
    return any(w in _n(i["text"]) for i in items for w in ("英雄果實", "TOP10", "依照原樣", "選定此能力")) or any(_ROW_NAME.search(_n(i["text"])) for i in items)


def fruit_rows(items: List[Item]) -> bool:
    """畫面上有果實清單的列（「學習之力（1級）」這種名字；結算畫面的「英雄果實」獎勵不算）。"""
    return any(canon_kind(re.split(r"[（(]", _n(i["text"]))[0]) and _ROW_NAME.search(_n(i["text"])) for i in items)


def resume_prompt(screen: str, items: List[Item]) -> bool:
    """登入時的「剛剛的資料處理於途中中斷了。再度執行英雄果實的資料處理。〔OK〕」（bond/fruit2/01）。"""
    txt = "".join(_n(i["text"]) for i in items)
    return screen == "popup" and "英雄果實的資料處理" in txt and "再度執行" in txt


def selected_rows(pix: Optional[Pix], rows: Sequence[Row]) -> List[int]:
    """哪幾列有橘框（rows 的索引）。"""
    return [] if pix is None else [i for i, r in enumerate(rows) if bordered(pix, r["y"])]


# ---------- 果實頁 ----------
_ROW_NAME = re.compile(r"之力|之絆|[（(].{0,2}級")


def _is_new_tag(t: str) -> bool:
    """NEW 標籤：讀錯過「INEW」「NEK」「INEY」「NEW|」「（NEW」。"""
    s = re.sub(r"[^A-Z]", "", _n(t).upper())
    return ("NE" in s and len(s) <= 5) or s in ("EW", "NW")


def parse_page(items: List[Item], pix: Optional[Pix] = None) -> Dict[str, Any]:
    """果實頁 → {"rows", "empties" 每一列「不選擇英雄果實」（空幾格就有幾列）, "slots", "remaining"（沒有「還有N個」＝None）, "keep"/"select" 按鈕,
    "complete" 整份清單都在畫面上, "holes" 有沒有漏讀的列}。
    每一列 {"text", "effect", "kind", "grade", "why", "is_new", "owner", "x", "y"}；owner：equipped／new／unknown（NEW 標籤和卡片顏色不一致）。
    沒有圖（pix=None）時 owner 只看 NEW 標籤，complete 是 None。"""
    slots = remaining = None
    for i in items:
        t = _n(i["text"])
        m = re.search(r"英雄果實(\d)個", t)
        if m and i["y"] < 0.32:
            slots = int(m.group(1))
        m = re.search(r"還有(\d)個", t)
        if m and i["y"] < 0.32:
            remaining = int(m.group(1))
    body = [i for i in items if 0.25 <= i["y"] <= 0.86]
    names = sorted((i for i in body if 0.12 <= i["x"] <= 0.62 and _ROW_NAME.search(_n(i["text"])) and "自己" not in i["text"]
                    and "提升" not in i["text"] and "增加" not in i["text"]), key=lambda i: i["y"])
    rows: List[Row] = []
    for n in names:
        eff = sorted((i for i in body if i is not n and i not in names and 0.010 <= i["y"] - n["y"] <= 0.034 and 0.12 <= i["x"] <= 0.75), key=lambda i: i["x"])
        effect = "".join(i["text"] for i in eff)
        new = any(i["x"] < 0.14 and 0.015 <= n["y"] - i["y"] <= 0.045 and _is_new_tag(i["text"]) for i in body)
        owner = "new" if new else "equipped"
        if pix is not None and card_owner(pix, n["y"]) != owner:
            owner = "unknown"
        rows.append(dict(norm_fruit(n["text"], effect), text=n["text"], effect=effect, is_new=new, owner=owner, x=n["x"], y=n["y"]))
    empties = [{"text": i["text"], "x": i["x"], "y": i["y"] - 0.012, "kind": None, "grade": None}                     # 這一列的字在正中間，換成和名字同高
               for i in sorted(body, key=lambda i: i["y"]) if "不選擇英雄果實" in _n(i["text"])]
    ys = sorted([r["y"] for r in rows] + [e["y"] for e in empties])
    holes = bool(ys) and (ys[0] > 0.34 or any(b - a > 1.5 * ROW_STEP for a, b in zip(ys, ys[1:])))
    complete = None
    if pix is not None:
        if ys and ys[-1] + ROW_STEP <= ROW_LAST_Y and card_owner(pix, ys[-1] + ROW_STEP):
            holes = True                       # 下面還有一張卡，字沒讀到
        complete = _grey(pix.at(SCROLL_X, SCROLL_TOP)) and _grey(pix.at(SCROLL_X, SCROLL_END))
        if not complete and ys and ys[-1] + ROW_STEP <= ROW_LAST_Y:
            # 不到 6 列：下一列的位置在畫面裡、卻沒有卡片＝清單到底了。猜的：手上的真實畫面都剛好 6 列以上，不知道列少時捲動條長什麼樣子
            complete = not holes
    btn = lambda w: next((i for i in items if re.sub(r"[^\w]", "", _n(i["text"])) == w and i["y"] > 0.75), None)
    return {"rows": rows, "empties": empties, "slots": slots, "remaining": remaining, "keep": btn("依照原樣"), "select": btn("選定此能力"),
            "complete": complete, "holes": holes}


def confirm_names(items: List[Item]) -> List[Optional[str]]:
    """確認框「確定選擇這個英雄果實嗎？」列的名字（種類；空格＝"空"；認不得＝None）。只有種類、沒有等級。
    有變動時只回「變更後」那一排（2027-01-02 實機）。"""
    head = next((i for i in items if "確定選擇" in _n(i["text"])), None)
    foot = next((i for i in items if re.sub(r"[^\w]", "", _n(i["text"])) in ("返回", "OK") and head and i["y"] > head["y"] + 0.1), None)
    if not head or not foot:
        return []
    top = head["y"] + 0.06
    old, new = (next((i for i in items if w in _n(i["text"]) and head["y"] < i["y"] < foot["y"]), None) for w in ("變更前", "變更後"))
    if old or new:                                # 有變動：上面一排是變更前、下面一排才是會換成的；分不出來就當成沒讀到
        if not new:
            return []
        top = new["y"] + 0.02
    out: List[Optional[str]] = []
    for i in sorted(items, key=lambda i: i["x"]):
        t = _n(i["text"])
        if not top < i["y"] < foot["y"] - 0.04 or re.search(r"未食用|自下次|列入|出現對象", t):
            continue
        out.append("空" if "沒有英雄果實" in t else canon_kind(t))
    return out


def parse_top10(items: List[Item]) -> Dict[str, Any]:
    """「大家的英雄之力」視窗 → {"tab": "個別"／"組合"／None, "rows": [[種類…]…]（照名次）, "ranks"}。
    個別：每列一種；組合：每列 2～3 種。名次數字常漏讀，所以照位置排；有認不得的字，那一組的 None 留著、不猜。"""
    if not any("大家的英雄之力" in _n(i["text"]) for i in items):
        return {"tab": None, "rows": [], "ranks": []}
    body = [i for i in items if 0.22 <= i["y"] <= 0.87]
    cells = []
    for i in body:
        t = re.sub(r"^\d{1,2}(?=\D)", "", _n(i["text"]))       # 「9 將命削減」名次和名字讀成一塊
        if not re.fullmatch(r"\d{1,2}", t):
            cells.append({"k": canon_kind(t), "x": i["x"], "y": i["y"]})
    lines: List[List[Dict[str, Any]]] = []
    for c in sorted(cells, key=lambda c: c["y"]):
        if lines and abs(c["y"] - lines[-1][0]["y"]) < 0.015:
            lines[-1].append(c)
        else:
            lines.append([c])
    for ln in lines:
        ln.sort(key=lambda c: c["x"])
    solo = any(c["x"] > 0.70 for c in cells) or any(re.fullmatch(r"\d{1,2}", _n(i["text"])) and i["x"] > 0.3 for i in body)
    rows = [[c["k"]] for ln in lines for c in ln] if solo else [[c["k"] for c in ln] for ln in lines]
    return {"tab": "個別" if solo else "組合", "rows": rows, "ranks": list(range(1, len(rows) + 1))}


# ---------- 轉出設定：出現一覽（96 格） ----------
EXCL_COLS = ((0.331, 0.395, 0.456), (0.768, 0.831, 0.893))       # 左右兩欄 特級L／特級M／特級 三顆的 x（iPhone 8 量的）
EXCL_Y = (0.315, 0.795)                                          # 完整看得到的範圍
EXCL_LIT, EXCL_DARK = 145, 115                                   # 實測亮 164～185、暗 80～93


def is_exclusion(items: List[Item]) -> bool:
    return any(re.sub(r"[^\w]", "", _n(i["text"])) == "英雄果實出現一覽" and 0.2 <= i["y"] <= 0.35 for i in items)


def parse_exclusion(items: List[Item], pix: Pix) -> Dict[str, Dict[str, Optional[bool]]]:
    """「英雄果實 出現一覽」這一張看得到的部分：種類 → {"L": 還會不會出現, "M":…, "特級":…}；亮度在中間的給 None。整張表要捲一次，兩張併起來用。"""
    out: Dict[str, Dict[str, Optional[bool]]] = {}
    if not is_exclusion(items):
        return out
    for i in items:
        k = canon_kind(i["text"])
        if not k or not EXCL_Y[0] <= i["y"] <= EXCL_Y[1]:
            continue
        v = [pix.light(x, i["y"], 0.02, 0.009) for x in EXCL_COLS[0 if i["x"] < 0.45 else 1]]
        out[k] = {g: True if a >= EXCL_LIT else False if a <= EXCL_DARK else None for g, a in zip(("L", "M", "特級"), v)}
    return out


def exclusion_counter(items: List[Item]) -> Optional[int]:
    """右上角金果圖示的「67/96」＝已經不會出現的數量。"""
    m = next((m for i in items if i["y"] < 0.22 for m in [re.fullmatch(r"(\d{1,2})/96", _n(i["text"]))] if m), None)
    return int(m.group(1)) if m else None


def excluded_targets(table: Dict[str, Dict[str, Optional[bool]]], wanted: Dict[str, Any]) -> List[str]:
    """想要的種類裡，特級L 已經不會出現的（一般神殿最高只到特級L，所以等於刷不到）。讀不清楚的格子不算。"""
    kinds = {k for s in wanted.get("sets") or [] for k in s}
    return [k for k in KINDS if k in kinds and (table.get(k) or {}).get("L") is False]


# ---------- 想要的組合 ----------
def make_wanted(sets: Any, min_grade: str = "L", allow_replace_top: bool = True, **kw: Any) -> Dict[str, Any]:
    """檢查並整理成 {"sets": [[種類…]…], "min_grade", "allow_replace_top", …}；不合格丟 ValueError。"""
    if min_grade not in RANK:
        raise ValueError(f"最低等級只能是 L 或 EL：{min_grade}")
    if type(allow_replace_top) is not bool:
        raise ValueError("allow_replace_top 要是 true 或 false")
    out = []
    for s in sets if isinstance(sets, (list, tuple)) else ():
        ks = [canon_kind(str(x)) for x in (s if isinstance(s, (list, tuple)) else [s])]
        if not ks or None in ks:
            raise ValueError(f"不認得的果實：{s}")
        if len(set(ks)) != len(ks) or len(ks) > 3:
            raise ValueError(f"一組最多 3 種、不能重複：{s}")
        out.append(ks)
    if not out:
        raise ValueError("沒有寫想要的果實組合")
    return dict(kw, sets=out, min_grade=min_grade, allow_replace_top=allow_replace_top)


def parse_sets(text: str) -> List[List[str]]:
    """--fruit-sets 的寫法：同一組用 + 連、組和組用逗號，前面的優先：同族加擊+同族加擊速,熱血友擊"""
    return [[k for k in re.split(r"[+＋]", s)] for s in re.split(r"[,，]", text) if s.strip()]


def account_code(key: str) -> str:
    """「1 羈絆主力/A11 (771011168)」→「A11」。"""
    last = (key or "").split("/")[-1].split()
    return last[0] if last else ""


WANTED_NAME = "fruit_wanted_config.json"


def load_wanted(key: str, path: str = "") -> Optional[Dict[str, Any]]:
    """這個帳號想要的組合（檔案：{"A11": {"sets": [["同族加擊","同族加擊速"]], "min_grade": "L", "allow_replace_top": true, "mode": "observe"}}）。
    沒寫 allow_replace_top＝准換掉不在目標組合裡的特級L（使用者 2027-01-02 同意）；特級EL 一律不換掉。
    沒有指定檔案、預設檔也不存在、或檔案裡沒有這個帳號，回 None；檔案壞掉或內容不合格丟 ValueError。"""
    given, path = bool(path), path or os.path.join(data_dir(), WANTED_NAME)
    if not os.path.exists(path):
        if given:
            raise ValueError(f"找不到果實設定檔：{path}")
        return None
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError) as e:
        raise ValueError(f"果實設定檔讀不出來：{path}（{e}）")
    rec = d.get(key) or d.get(account_code(key)) if isinstance(d, dict) else None
    if rec is None:
        return None
    if not isinstance(rec, dict):
        raise ValueError(f"果實設定檔裡 {account_code(key)} 的內容不對")
    if rec.get("mode", "observe") not in MODES:
        raise ValueError(f"果實設定檔的 mode 只能是 {'、'.join(MODES)}：{rec.get('mode')}")
    keep = {k: v for k, v in rec.items() if k not in ("sets", "min_grade", "allow_replace_top")}
    if rec.get("sets") is None and rec.get("mode", "observe") == "observe":
        return dict(keep, sets=[], min_grade="L", allow_replace_top=True)
    return make_wanted(rec.get("sets"), rec.get("min_grade", "L"), rec.get("allow_replace_top", True), **keep)


# ---------- 綁定：想要的組合是給哪一隊的第一位 ----------
# 選取模式會永久換掉隊伍第一位的果實，餵錯救不回來。讀 TOP10 時記下那一隊（team）、第一位的名字（leader）和頭像（face），
# 使用者確認組合時一起存進設定；開始前、出擊前、選果實前都要對得上，缺一樣就不選。
TOP10_NAME = "fruit_top10_status.json"
BIND_KEYS = ("team", "leader", "face")
READ_TOP10 = "請先按「讀取 TOP10」，再確認組合"


def canon_team(name: Any) -> str:
    """「隊伍 1」「陈伍1」「隊伍1.」→「隊伍1」。不是「隊伍＋數字」的（使用者自己取的名字）只去掉空白。"""
    s = _n(name if isinstance(name, str) else "")
    m = re.fullmatch(r"[^\W\d]{1,3}伍(\d{1,2})\W*", s)
    return f"隊伍{int(m.group(1))}" if m else s


def same_team(a: Any, b: Any) -> bool:
    from ms.screens import event as E            # event 會載入這個模組，不能寫在最上面
    return E.team_matches(canon_team(a), canon_team(b))


def top10_bind(key: str) -> Dict[str, str]:
    """這個帳號最近一次讀 TOP10 的 {"team", "leader", "face", "time"}（沒有的是空字串）；沒讀過回 {}，檔案壞掉丟 ValueError。"""
    path = os.path.join(data_dir(), TOP10_NAME)
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        raise ValueError(f"TOP10 的檔案讀不出來：{path}（{e}）")
    rec = d.get(key) if isinstance(d, dict) else None
    if not isinstance(rec, dict):
        return {}
    s = lambda k: rec[k] if isinstance(rec.get(k), str) else ""
    return {"team": canon_team(s("team")), "leader": s("character").strip("？? "), "face": s("face"), "time": s("time")}


def bound(b: Optional[Dict[str, Any]]) -> bool:
    """隊伍、第一位的名字、頭像都有，才算綁好。"""
    return all(isinstance((b or {}).get(k), str) and b[k] for k in BIND_KEYS)


def who(b: Dict[str, Any]) -> str:
    return f"「{b.get('team')}」第一位 {b.get('leader')}"


def same_bind(a: Dict[str, Any], b: Dict[str, Any]) -> bool:
    return same_team(a.get("team"), b.get("team")) and _n(str(a.get("leader"))) == _n(str(b.get("leader"))) and TS.same_face(a.get("face"), b.get("face"))


def bind_problem(wanted: Dict[str, Any], key: str) -> str:
    """選取模式開始前：不能開打的原因（空字串＝可以）。farm_event 和指揮艙共用。TOP10 不見或壞掉不影響已經確認過的綁定（出擊前還會核對）。"""
    if not bound(wanted):
        return f"想要的果實還沒有綁定隊伍和第一位角色（換錯角色的果實救不回來）：{READ_TOP10}"
    try:
        top = top10_bind(key)
    except ValueError:
        return ""
    if top.get("team") and not same_bind(top, wanted):
        return f"想要的組合是照{who(wanted)} 選的，最近讀的 TOP10 是{who(top)}：請重新確認組合；要照原本的，換回那一隊再讀一次 TOP10"
    return ""


def marker_problem(rec: Optional[Dict[str, Any]], wanted: Dict[str, Any]) -> str:
    """還沒選的果實（標記記的那一場）是不是要給綁定的那一隻：不明或不符的原因，空字串＝對得上。"""
    team, face = ((rec or {}).get(k) for k in ("team", "face"))
    if not team:
        return "不知道那一場是用哪一隊打的"
    if not same_team(team, wanted.get("team")):
        return f"那一場是用「{team}」打的，想要的組合是照「{wanted.get('team')}」選的"
    if not face:
        return f"不知道那一場「{team}」的第一位是誰"
    if not TS.same_face(face, wanted.get("face")):
        return f"那一場「{team}」的第一位和{who(wanted)} 看起來不是同一隻"
    return ""


def observed_problem(pend: Optional[Dict[str, Any]], wanted: Dict[str, Any], key: str) -> str:
    """上次是觀察模式、果實還沒選完，這次要選：那一場的隊伍或第一位對不上就不開打。farm_event 和指揮艙共用。"""
    bad = marker_problem(pend, wanted) if pend and pend.get("mode") != "pick" else ""
    return bad and f"上次是「只記錄」（觀察模式）、果實還沒選完，{bad}，不能用這次的組合去選。請自己在遊戲裡選完、回到主選單，再執行 {clear_cmd(key)}"


# ---------- 決定 ----------
def _rk(r: Row) -> int:
    return RANK.get(r.get("grade") or "", 0)


def decide(equipped: List[Row], drops: List[Row], wanted: Dict[str, Any], slots: int) -> Dict[str, Any]:
    """{"action": keep／pick, "final": 最後要留的列, "goal": 目標達成, "blocked": 永遠達不到的原因（沒有就是空字串）, "target": 目標組合, "why"}。
    一場一場累積：裝著的目標果實留著、掉了新的就補進去。裝著的特級EL 絕不丟掉；特級L 不在目標組合裡、
    又有 allow_replace_top 才可以讓位給目標（同種的 EL 換掉 L 是升級，不用准許）。比格數大的組合不能用。
    選哪一組：湊滿的優先，再來湊到最多種的、裝著的已經最多的，都一樣才用排前面的。已經湊滿的只會換成包含它的更大一組。"""
    keep = lambda why, **kw: dict({"action": "keep", "final": list(equipped), "goal": False, "blocked": "", "target": None, "why": why}, **kw)
    bad = [r for r in equipped if not r.get("kind") or r.get("grade") in (None, "unknown")]
    if bad:
        never = any(r.get("kind") == "一擊失心" for r in bad)       # 沒有數字，等級永遠核對不了：一直刷也不會換
        return keep(f"裝著的果實讀不清楚（{'、'.join(r.get('why') or label(r) for r in bad)}），留著原本的",
                    blocked="裝著特級的一擊失心，等級沒有數字可以核對，不會自己換掉" if never else "")
    if not wanted.get("sets"):
        return keep("沒有設定想要的組合，留著原本的")
    need, allow = RANK[wanted.get("min_grade") or "L"], bool(wanted.get("allow_replace_top"))
    tops = [e["kind"] for e in equipped if _rk(e)]
    if len(set(tops)) < len(tops):
        return keep("裝著兩個同種的特級L／EL（沒看過這種情況），留著原本的")
    good = sorted((d for d in drops if d.get("kind") and _rk(d) >= need), key=_rk, reverse=True)
    top = sorted((d for d in drops if d.get("kind") and _rk(d)), key=_rk, reverse=True)
    # 裝著的特級L、掉了同種的 EL：換成 EL（不管是不是目標）。例外：准換、又因為這個 EL（不能換掉）害目標放不下，就不升級，不然永遠湊不成
    up = lambda e, only=None: next((d for d in top if d["kind"] == e["kind"] and _rk(d) > _rk(e) >= 1 and (only is None or e["kind"] in only)), e)
    lock = lambda b: _rk(b) > 1 if allow else _rk(b) > 0
    every = {k for s in wanted["sets"] for k in s}
    held = lambda k: any(e["kind"] == k and _rk(e) >= need for e in equipped)
    full = max((s for s in wanted["sets"] if all(map(held, s))), key=len, default=[])      # 已經湊滿的：只能換成包含它的更大一組
    first, most = None, ()
    for s in wanted["sets"]:
        if len(s) > slots or not set(s) >= set(full):
            continue
        for base in [[up(e) for e in equipped]] + ([[up(e, s) for e in equipped]] if allow else []):
            have = [x for x in (next((b for b in base if b["kind"] == k and _rk(b) >= need), None) or next((d for d in good if d["kind"] == k), None) for k in s) if x]
            locked = [b for b in base if lock(b) and not any(b is h for h in have)]
            other = [b for b in locked if b["kind"] not in s or any(b["kind"] == h["kind"] for h in have)]
            if len(s) + len(other) <= slots:
                break
        else:
            continue
        final = have + locked
        # 還有空格：留著其他裝著的（同種只留一個）；要丟就先丟等級低的、這一組不要的、哪一組都不要的
        for b in sorted(base, key=lambda b: (_rk(b), b["kind"] in s, b["kind"] in every), reverse=True):
            if len(final) < slots and all(b is not f and b["kind"] != f["kind"] for f in final):
                final.append(b)
        goal = len(have) == len(s)
        score = (goal, len(have), sum(map(held, s)))
        if first is None or score > most:
            first, most = {"target": s, "final": final, "goal": goal}, score
    if not first:
        base = [up(e) for e in equipped]
        block = [b for b in base if lock(b)]
        block = [b for b in block if b["kind"] not in every] or block
        why = (f"只有 {slots} 格，想要的組合都放不下" if all(len(s) > slots for s in wanted["sets"]) else
               f"裝著的{'特級EL' if allow else '特級L／EL'}（{'、'.join(map(label, block))}）不在想要的組合裡、{'特級EL 一律不換掉' if allow else '又不准換掉'}，沒有空格可以放目標")
        first = {"target": None, "final": base, "goal": False, "blocked": why}
    if len(first["final"]) < len(equipped) or all(any(f is e for e in equipped) for f in first["final"]):
        first = dict(first, final=list(equipped), goal=bool(first["target"]) and all(map(held, first["target"])))      # 沒有新的、或裝著兩顆同種讓格數補不滿：不動
    same = len(first["final"]) == len(equipped) and all(any(f is e for e in equipped) for f in first["final"])
    lost = [e for e in equipped if not any(f is e for f in first["final"])]
    add = [f for f in first["final"] if not any(f is e for e in equipped)]
    why = "沒有更好的，留著原本的" if same else f"選 {'、'.join(map(label, add))}" + (f"，換掉 {'、'.join(map(label, lost))}" if lost else "")
    return dict({"blocked": ""}, **first, action="keep" if same else "pick", why=why)


# ---------- 「果實還沒選完」標記 ----------
# 停在果實頁時遊戲被關掉，下次登入會再跳出來；這時別的腳本（刷羈絆）會照「依照原樣」按掉，掉到的果實就沒了。
# 打到一半斷掉也一樣：別的腳本登入後會接回去打完，再照舊規則按掉果實。所以神殿一出擊就先記下帳號，
# 走完果實流程、或確定沒有果實（打輸、回到選單都沒看到果實頁）才清；有標記的帳號刷羈絆跳過、活動只能跑神殿。
PENDING_NAME = "fruit_pending_status.json"        # 檔名符合 .gitignore 的 *_status.json


def data_dir() -> str:
    """測試隔離：MS_CONSOLE_DATA，沒有就 MS_LOCK_DIR（check_nav 每支測試各自一個）；正式執行兩個都沒有，放程式資料夾。"""
    return os.environ.get("MS_CONSOLE_DATA") or os.environ.get("MS_LOCK_DIR") or HERE


def pending_path() -> str:
    return os.path.join(data_dir(), PENDING_NAME)


def pending_all() -> Dict[str, Any]:
    """所有標記；檔案在、但讀不出來就丟 ValueError（不可以當成沒有）。"""
    try:
        with open(pending_path(), encoding="utf-8") as f:
            d = json.load(f)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        raise ValueError(f"果實標記檔讀不出來：{pending_path()}（{e}）")
    if not isinstance(d, dict):
        raise ValueError(f"果實標記檔內容不對：{pending_path()}")
    return d


def pending_get(key: str) -> Optional[Dict[str, Any]]:
    """這個帳號有沒有果實還沒選完。檔案讀不出來時每個帳號都算有（寧可不刷）。"""
    try:
        rec = pending_all().get(key)
    except ValueError as e:
        return {"why": str(e), "unreadable": True}
    return None if rec is None else rec if isinstance(rec, dict) else {"why": "標記內容不對"}


def clear_cmd(key: str) -> str:
    return f'python3 -m ms.screens.fruit --clear "{key}"'


def pending_text(key: str) -> str:
    """給別的腳本登入前檢查：這個帳號有標記就回「為什麼不能登入、怎麼處理」，沒有回空字串。"""
    rec = pending_get(key)
    if not rec:
        return ""
    if rec.get("unreadable"):
        return f"{rec['why']}，不知道哪個帳號還有果實沒選，先不登入"
    return (f"{key} 的英雄果實還沒選完（{rec.get('why')}，{rec.get('time')}），現在登入會照舊規則把果實按掉。"
            f"先用刷神殿接著選完，或自己在遊戲裡選好之後執行 {clear_cmd(key)}")


def _pending_edit(fn: Callable[[Dict[str, Any]], Any]) -> None:
    path = pending_path()
    with open(path + ".lock", "w") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        d = pending_all()
        fn(d)
        tmp = f"{path}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)


def pending_set(key: str, **kw: Any) -> None:
    _pending_edit(lambda d: d.__setitem__(key, dict(d.get(key) or {}, time=time.strftime("%Y-%m-%d %H:%M:%S"), **kw)))


def pending_clear(key: str) -> None:
    _pending_edit(lambda d: d.pop(key, None))


STAGES = ("battle", "clear", "fruit")        # 標記走到哪一步（檔案裡的 at）：打到一半／過關了／到果實頁。只升級、不降級；沒寫 at 的當成 fruit


def note_pending(pol: Dict[str, Any], at: str, why: str) -> str:
    """記下（或升級）這個帳號的標記；已經記到這一步就不重寫。回傳寫不進去的原因（空字串＝有記到）。
    st["team"]／st["face"]：這一場出擊時的隊伍和第一位（note_action）。不知道就不寫，留著標記裡原本的。
    st["own"]：標記是這一場的（之前沒有，或之前也只是打到一半：能再出擊就表示那一場已經不在了）。沒有果實可選時只清自己的。"""
    st, rank = pol.setdefault("st", {}), STAGES.index
    if st.get("at") and rank(st["at"]) >= rank(at):
        return ""
    try:
        old = pending_all().get(pol["key"])
        was = None if old is None else old.get("at") if isinstance(old, dict) and old.get("at") in STAGES else "fruit"
        st.setdefault("own", was in (None, "battle"))
        mine = {"team": st["team"], "face": st.get("face") or ""} if st.get("team") else {}
        if was is None or rank(at) >= rank(was):
            pending_set(pol["key"], mode=pol.get("mode"), at=at, why=why, **mine)
        elif mine and marker_problem(old, mine):
            # 之前還有一場的果實可能沒選，這一場用的又是別隊（或別隻）：之後看到果實頁，分不出是哪一場的
            st.update(team="", face="")
            pending_set(pol["key"], team="", face="")
    except (OSError, ValueError) as e:
        return str(e)
    st["at"] = at
    return ""


def reopen(pol: Dict[str, Any], why: str) -> str:
    """看到果實頁（或果實的資料處理視窗）：記成 fruit。已經算走完的改回沒走完、標記重寫。回傳寫不進去的原因。"""
    st = pol.setdefault("st", {})
    if st.pop("completed", None):
        st.pop("at", None)
    bad = note_pending(pol, "fruit", why)
    st["own"] = False                 # 有果實要選：只有選完才能清
    return bad


def release(pol: Dict[str, Any], why: str) -> None:
    """這一場沒有果實可以選（打輸、沒開打、回到選單都沒看到果實頁）：清掉這一場記的標記。之前留下的、遊戲中途重開過的不清。
    之前留下的 clear（過關了、沒看到果實頁就斷掉）也不清：沒有實機看過遊戲會不會、在哪一刻把上一場的果實補出來，「這一場沒有果實」不能證明
    上一場的也沒了；清錯會丟果實，多留只是多擋一下。之後任何一場正常選完就會清（note_screen），一直沒有果實的帳號要使用者用 --clear。"""
    st = pol.get("st") or {}
    if not st.get("at") or not st.get("own") or st.get("restart"):
        return
    try:
        pending_clear(pol["key"])
    except (OSError, ValueError) as e:
        return _say(pol, f"標記清不掉：{e}")
    st.pop("at")
    st.pop("own")
    _say(pol, f"「果實還沒選完」的標記清掉了（{why}）")


# ---------- 一步一步選 ----------
MODES = ("observe", "pick")
RETAP_S = 4.0          # 同一個地方隔這麼久、而且又看了幾張都沒反應才再點（主迴圈會吞掉 2.5 秒內同一點；列再點一次會變成取消）
RETAP_LOOKS = 3
READ_LOOKS = 12        # 讀果實頁最多看幾張
STEP_LOOKS = 25        # 選的途中同一步最多看幾張（橘框會閃，要等到框數對得上）
LIST_LOOKS = 6         # 清單沒有按鈕：可能還在滑入
AFTER_LOOKS = 20       # 按完確認之後，果實頁最多還會看到幾張
MENU_LOOKS, MENU_S = 5, 6.0      # 回到選單要連看幾張、幾秒才算真的離開：過關後可能先閃一下選單，果實頁才出現（猜的；實跑結算 OK 到果實頁約 4 秒）
FADE_LOOKS = {"unknown": 15, "blank": 30}      # 過關後的淡入、黑畫面最多連續等幾張（猜的；主迴圈認不出 20 張、空白 40 張就停，這裡要先停才寫得出原因）
MENU_OTHER_LOOKS = 4   # 過關後停在認不得的選單頁，連看幾張才點「主選單」（猜的；可能只是果實頁出現前閃一下）


def _wait(why: str) -> Action:
    return {"kind": "wait", "why": why}


def _stop(why: str, noted: bool = True) -> Action:
    return {"kind": "stop", "why": f"英雄果實：{why}；不亂點、停止" + ("（果實還沒選完，已經記下來，刷羈絆會跳過這個帳號）" if noted else ""), "keep": "fruit_stop"}


def _press(st: Dict[str, Any], name: str, xy: Tuple[float, float], why: str, now: float, limit: int = 3) -> Action:
    last, n = st.get("last"), st.setdefault("taps", {}).get(name, 0)
    if last and last["name"] == name and (now - last["t"] < RETAP_S or last["looks"] < RETAP_LOOKS):
        return _wait(f"英雄果實：剛點過「{name}」，等畫面變")
    if n >= limit:
        return _stop(f"「{name}」點了 {n} 次都沒反應")
    st["taps"][name] = n + 1
    st["last"] = {"name": name, "t": now, "looks": 0}
    st["sig"] = None             # 點完要重新連看兩張
    return {"kind": "tap", "x": xy[0], "y": xy[1], "why": f"英雄果實：{why}"}


def _twice(st: Dict[str, Any], sig: Any) -> bool:
    """這一張和上一張讀到的一樣（連續兩張）。"""
    same = st.get("sig") == sig
    st["sig"] = sig
    return same


def pix_of(pol: Dict[str, Any]) -> Optional[Pix]:
    try:
        png = pol["png"]()
        return Pix(png, pol.get("rect") or (0, 0, 1, 1)) if png else None
    except Exception:
        return None


def _say(pol: Dict[str, Any], text: str) -> None:
    fn = pol.get("log")
    if fn:
        fn(f"果實：{text}")


def _ok(items: List[Item]) -> Optional[Item]:
    return next((i for i in items if re.sub(r"[^\w]", "", i["text"]).upper() == "OK" and 0.45 <= i["y"] <= 0.87), None)


def _sig(pg: Dict[str, Any]) -> Any:
    return (pg["slots"], pg["remaining"], bool(pg["keep"]), bool(pg["select"]), pg["complete"], pg["holes"], tuple(round(e["y"], 2) for e in pg["empties"]),
            tuple((r["kind"], r["grade"], r["owner"], round(r["y"], 2)) for r in pg["rows"]),
            tuple(round(b["y"], 2) for b in (pg["keep"], pg["select"]) if b))


def _read(pg: Dict[str, Any], pol: Dict[str, Any], st: Dict[str, Any], fail: str = "", below: Sequence[Row] = ()) -> Optional[str]:
    """讀完一頁：定好裝著的／掉的、決定計畫。回傳停止原因或 None。
    fail：捲動了還是看不完的原因；below：那時在最下面看到的新果實（只用來判斷「會不會漏掉想要的」，不會照它選）。"""
    eq = [r for r in pg["rows"] if r["owner"] == "equipped"]
    new = [r for r in pg["rows"] if r["owner"] == "new"]
    st.update(rows=pg["rows"], equipped=eq, drops=new, slots=pg["slots"], empties=pg["empties"], complete=pg["complete"] is True and not pg["holes"])
    odd = [r for r in pg["rows"] if r["owner"] == "unknown"]
    full = st["complete"] and not odd and len(eq) + len(pg["empties"]) == pg["slots"]          # 裝著的＋空格要剛好是格數
    st["full"] = bool(full)
    w = pol.get("wanted") or {}
    d = decide(eq, new + list(below), w, pg["slots"])
    why = ""
    if odd:
        why = f"分不出是裝著的還是新掉的（{'、'.join(label(r) for r in odd)}）"
    elif not full:
        why = "清單沒有看完（下面還有、或有漏讀的列）" + (f"：{fail}" if fail else "")
    elif any(r["kind"] is None for r in new):
        why = "有認不得的果實"
    elif any(r["grade"] == "unknown" and any(r["kind"] in s for s in w.get("sets") or []) for r in new):
        why = "想要的種類掉了，但等級對不上、不能確定"
    elif any(r["grade"] == "unknown" and r["kind"] != "一擊失心" for r in eq):
        why = "裝著的果實等級讀不清楚"
    if why and d["action"] == "pick":
        d = dict(d, action="keep", final=eq, goal=False, blocked=decide(eq, [], w, pg["slots"])["blocked"], why=f"{why}，留著原本的（看得到的部分本來會{d['why']}）", lost=True)
    elif why:
        d = dict(d, goal=d["goal"] and st["full"], why=f"{why}；{d['why']}")
    st["decision"] = d
    mode = "observe" if st.get("page2") else pol.get("mode")
    act = d["action"] if mode == "pick" else "keep"
    st["final"] = list(d["final"]) if act == "pick" else list(eq)
    st["phase"] = act
    _say(pol, f"{pg['slots']} 格，裝著 {'、'.join(map(label, eq)) or '沒有'}；掉了 {'、'.join(map(label, new)) or '沒有'}"
              + (f"；分不清楚 {'、'.join(map(label, odd))}" if odd else "") + ("" if st["full"] else "（清單沒有看完）"))
    for r in pg["rows"]:
        if r.get("why"):
            _say(pol, f"　{r['text']}：{r['why']}")
    _say(pol, ("觀察模式，一律留著原本的" + (f"（選取模式的話：{d['why']}）" if w.get("sets") else "")) if mode != "pick" else d["why"])
    save = pol.get("save")
    if save:
        save("page", {"mode": mode, "slots": pg["slots"], "complete": st["full"], "rows": pg["rows"], "act": act,
                      "decision": {k: ([label(r) for r in v] if k == "final" else v) for k, v in d.items()}})
    if act == "keep" and any(r["kind"] is None for r in eq):
        return "裝著的果實名字讀不出來，「依照原樣」之後沒辦法核對"
    if act == "keep" and why and mode == "pick" and w.get("unread") == "stop":
        return f"{d['why']}；設定寫看不清楚時停下來給使用者自己選"
    return None


# ---------- 7 列以上：捲動、合併、選 ----------
# 捲動條量的（iPhone 8／7，x＝SCROLL_X）：6 列 0.2766～0.8163、7 列 0.2766～0.7369，拖到底 0.3658～0.8261。條長＝軌道²／內容長，
# 條的位置＝捲了多少，所以看得出一共幾列、每一列現在該在哪裡；和字讀到的合不起來就不算看完。8 列以上是照公式推的。
BAR_TOP, BAR_END, BAR_TOL = 0.2766, 0.8261, 0.003
CONTENT6 = 0.5595                              # 6 列時的內容長
ROW0_Y = 0.3021                                # 在最上面時第 1 列名字的 y
PAGE = 6                                       # 一頁完整看得到幾列
WHOLE_Y = (0.285, 0.795)                       # 名字的 y 在這裡面＝整張卡都看得到（列的範圍是 0.259～0.849）
CARD_Y = (-0.016, 0.044)                       # 名字上下多少還在卡片上
DRAG = {"bottom": (0.62, 0.45), "top": (0.40, 0.60)}       # 實拍過的拖法（scroll/README.md）：x 0.5、700 ms
DRAG_MS = 700
DRAG_Y = (0.275, 0.835)                        # 換起點時，終點要還在清單裡
DRAG_STILL, DRAG_LEG, DRAG_MAX = 3, 8, 40      # 連續幾次沒動就不拖了、往同一頭最多幾次、一頁果實總共最多幾次


def _bar(pix: Pix) -> Optional[Tuple[float, float]]:
    """捲動條亮的那一段（上、下緣）。"""
    h = pix.im.size[1] * (pix.rect[3] - pix.rect[1])
    ys = [k / h for k in range(int(0.26 * h), int(0.84 * h)) if _grey(pix.at(SCROLL_X, (k + 0.5) / h))]
    return (ys[0], ys[-1]) if ys else None


def _whole(pg: Dict[str, Any]) -> List[Row]:
    """整張卡都看得到的列（含空格），由上到下。"""
    return sorted((r for r in pg["rows"] + pg["empties"] if WHOLE_Y[0] <= r["y"] <= WHOLE_Y[1]), key=lambda r: r["y"])


def _view(pg: Dict[str, Any], pix: Pix) -> Optional[Dict[str, Any]]:
    """現在捲到哪裡：{"pos": top／bottom／mid, "bar": 條的上緣, "n": 一共幾列（看不出來 None）, "ys": {第幾列: 該在的 y}（整張看得到的）,
    "rows": {第幾列: 讀到的列}}。列和捲動條對不上時 n＝None。看不到捲動條回 None。"""
    bar = _bar(pix)
    if not bar or bar[1] - bar[0] < 0.1:
        return None
    track = BAR_END - BAR_TOP
    pos = "top" if bar[0] <= BAR_TOP + BAR_TOL else "bottom" if bar[1] >= BAR_END - BAR_TOL else "mid"
    out: Dict[str, Any] = {"pos": pos, "bar": bar[0], "n": None, "ys": {}, "rows": {}}
    f = PAGE + (track ** 2 / (bar[1] - bar[0]) - CONTENT6) / ROW_STEP
    n = round(f)
    if n <= PAGE or abs(f - n) > 0.25:
        return out
    shift = (bar[0] - BAR_TOP) * (CONTENT6 + (n - PAGE) * ROW_STEP) / track
    rows: Dict[int, Row] = {}
    for r in _whole(pg):
        k = (r["y"] + shift - ROW0_Y) / ROW_STEP
        i = round(k)
        if abs(k - i) > 0.15 or not 0 <= i < n or i in rows:
            return out
        rows[i] = r
    ys = {i: ROW0_Y + i * ROW_STEP - shift for i in range(n)}
    return dict(out, n=n, rows=rows, ys={i: y for i, y in ys.items() if WHOLE_Y[0] <= y <= WHOLE_Y[1]})


def _may_scroll(pol: Dict[str, Any], st: Dict[str, Any]) -> bool:
    """只有選取模式、有寫想要的組合才捲；觀察模式、第二頁一律留著原本的，不用捲。"""
    return pol.get("mode") == "pick" and not st.get("page2") and bool((pol.get("wanted") or {}).get("sets"))


def _too_long(pg: Dict[str, Any], pix: Pix, pol: Dict[str, Any], st: Dict[str, Any]) -> bool:
    """要捲動才看得完的清單。"""
    bar = _bar(pix) if pg["complete"] is False and _may_scroll(pol, st) else None
    return bool(bar and bar[1] - bar[0] < 0.5)


def _state(pg: Dict[str, Any]) -> Any:
    """選了幾個：還剩幾格（數字）、"full"（選滿）、None（這一張看不出來）。"""
    if pg["remaining"] is not None:
        return None if pg["select"] else pg["remaining"]
    return "full" if pg["select"] else None


def _drag(pg: Dict[str, Any], pix: Pix, st: Dict[str, Any], v: Dict[str, Any], to: str, why: str) -> Optional[Action]:
    """往最上面／最下面拖一次（呼叫前要已經連續兩張停穩）。拖了幾次都沒動、或次數用完回 None。起點是卡片上、而且沒有選起來的列：拖曳被當成點一下也最不傷。"""
    lg = st["long"]
    leg = lg.get("leg")
    if not leg or leg["to"] != to:
        leg = lg["leg"] = {"to": to, "n": 0, "still": 0, "bar": None}
    leg["still"] = leg["still"] + 1 if leg["bar"] is not None and abs(leg["bar"] - v["bar"]) < 0.002 else 0
    if leg["still"] >= DRAG_STILL or leg["n"] >= DRAG_LEG or lg.get("drags", 0) >= DRAG_MAX:
        return None
    a, b = DRAG[to]
    cards = [(bordered(pix, r["y"]), r["y"]) for r in _whole(pg)]
    if not any(not on and y + CARD_Y[0] <= a <= y + CARD_Y[1] for on, y in cards):
        mids = [(on, y + 0.014) for on, y in cards if DRAG_Y[0] <= y + 0.014 + b - a <= DRAG_Y[1]]
        if not mids:
            return _wait("英雄果實：找不到可以拖的卡片，再看一張")
        m = min(mids, key=lambda c: (c[0], abs(c[1] - a)))[1]          # 真的都選起來了才從選起來的卡片拖（拖完會核對選取有沒有變）
        a, b = m, m + b - a
    leg["n"], leg["bar"], lg["drags"], lg["before"] = leg["n"] + 1, v["bar"], lg.get("drags", 0) + 1, _state(pg)
    st["sig"], st["looks"] = None, 0           # 拖完要重新連看兩張
    return {"kind": "swipe", "from": (0.5, round(a, 3)), "to": (0.5, round(b, 3)), "ms": DRAG_MS, "why": f"英雄果實：{why}（往{'下' if to == 'bottom' else '上'}捲第 {leg['n']} 次）"}


def _arrived(lg: Dict[str, Any], pos: str) -> None:
    """已經到要去的那一頭：這一趟的次數歸零（總次數 DRAG_MAX 不歸零）。"""
    if (lg.get("leg") or {}).get("to") == pos:
        lg["leg"] = {"to": pos, "n": 0, "still": 0, "bar": None}


def _key(r: Row) -> Any:
    return (r["kind"], r["grade"]) if "owner" in r else "空"


def _merge(top: Dict[int, Row], v: Dict[str, Any], slots: int) -> Tuple[List[Row], str]:
    """最上面、最下面兩頁 → (整份清單, 合不起來的原因)。重疊的列內容和順序要一樣、至少 2 列、只有一種對法，而且和捲動條看出來的列數一樣。"""
    n, low = v["n"], v["rows"]
    if not n or set(low) != set(range(n - PAGE, n)):
        return [], "最下面那一頁有列沒讀到"
    a, b = [top[i] for i in range(PAGE)], [low[i] for i in range(n - PAGE, n)]
    own = lambda x, y: x.get("owner") == y.get("owner") or "unknown" in (x.get("owner"), y.get("owner"))
    fits = [k for k in range(2, PAGE + 1) if all(_key(x) == _key(y) and own(x, y) for x, y in zip(a[PAGE - k:], b[:k]))]
    if fits != [2 * PAGE - n]:
        return [], f"兩頁對不起來（重疊 {'、'.join(map(str, fits)) or '不到 2'} 列，捲動條看起來一共 {n} 列）"
    rows = [dict(top[i] if i < PAGE and not (i in low and top[i].get("owner") == "unknown") else low[i], i=i) for i in range(n)]
    if any(r.get("owner") == "unknown" for r in rows):
        return [], "分不出是裝著的還是新掉的"
    blur = [r for r in rows if "owner" in r and r["grade"] == "unknown" and r["kind"] != "一擊失心"]      # 一擊失心的等級本來就沒有數字可以核對
    if blur:                                   # 可能就是想要的那一顆：讀清楚才算看完
        return [], "有列讀不清楚（" + "、".join(f"第 {r['i'] + 1} 列 {label(r)}" for r in blur) + "）"
    if sum(r.get("owner") == "equipped" or "owner" not in r for r in rows) != slots:
        return [], "裝著的加空格和格數不一樣"
    return rows, ""


def _scan(pg: Dict[str, Any], pix: Pix, pol: Dict[str, Any], st: Dict[str, Any]) -> Action:
    """還沒選任何東西時讀整份清單：最上面讀穩 → 捲到底讀穩 → 合併 → 決定。看不完就捲回最上面，照看得到的部分走原本的規則（留著原本的）。"""
    lg = st.setdefault("long", {})
    v = _view(pg, pix)
    if not (v and pg["slots"] and pg["rows"] and pg["keep"] and not pg["select"] and pg["remaining"] in (None, pg["slots"])):
        return _wait("英雄果實：讀整份清單，再看一張") if st["looks"] <= READ_LOOKS * 2 else _stop("果實頁一直讀不穩（清單要捲動）")
    rows, pos = v["rows"], v["pos"]
    if not _twice(st, ("scan", pos, v["bar"], v["n"], tuple((i, _key(r), r.get("owner")) for i, r in rows.items()))):
        return _wait("英雄果實：讀整份清單（要連續兩張一樣）") if st["looks"] <= READ_LOOKS * 2 else _stop("果實頁一直讀不穩（清單要捲動）")

    _arrived(lg, pos)

    def fail(why: str) -> Action:
        lg["fail"] = why
        _say(pol, f"清單要捲動才看得完，但是{why}：不照它選")
        return _wait("英雄果實：整份清單看不完，回最上面")

    if "fail" in lg:
        if pos != "top":
            return _drag(pg, pix, st, v, "top", "整份清單看不完，回最上面") or _stop("清單拖不回最上面")
        st["sig"] = None
        bad = _read(pg, pol, st, lg["fail"], [r for r in lg.get("low") or [] if r.get("owner") == "new"])
        return _stop(bad) if bad else _wait("英雄果實：整份清單看不完，留著原本的")
    if "top" not in lg:
        if pos != "top":
            return _drag(pg, pix, st, v, "top", "先回清單最上面") or _stop("清單拖不回最上面")
        whole = set(rows) == set(range(PAGE)) and not pg["holes"]
        if not (whole and all("unknown" != r.get("owner") and (r["grade"] != "unknown" or r["kind"] == "一擊失心") for r in rows.values())) and st["looks"] < READ_LOOKS:
            return _wait("英雄果實：最上面有列讀不清楚，再看一張")
        if not whole:
            return fail("最上面那一頁有列沒讀到")
        lg["top"] = rows
    if pos != "bottom":
        return _drag(pg, pix, st, v, "bottom", "看下面還有哪些果實") or fail("拖不到最下面")
    lst, bad = _merge(lg["top"], v, pg["slots"])
    lg["low"] = list(rows.values())
    if bad:
        return _wait(f"英雄果實：{bad}，再看一張") if st["looks"] < READ_LOOKS else fail(bad)
    lg["list"] = lst
    lg.pop("before", None)
    _say(pol, f"捲到底看完了，一共 {len(lst)} 列：{'、'.join(label(r) if 'owner' in r else '空' for r in lst)}")
    bad = _read(dict(pg, rows=[r for r in lst if "owner" in r], empties=[r for r in lst if "owner" not in r], complete=True, holes=False), pol, st)
    st["sig"] = None
    return _stop(bad) if bad else _wait(f"英雄果實：整份讀完了，{'照計畫選' if st['phase'] == 'pick' else '留著原本的'}")


def _fits(r: Row, m: Row, exact: bool = False) -> bool:
    """這一張讀到的列 r 是不是整份清單的那一列 m。exact＝種類和等級都要讀得清楚；不然讀不清楚的不算對不上。"""
    if ("owner" in r) != ("owner" in m):
        return False
    if exact:
        return "owner" not in m or r["kind"] == m["kind"] and m["grade"] in (r["grade"], "unknown")
    return "owner" not in m or all(x == y or x in (None, "unknown") or y in (None, "unknown") for x, y in ((r["kind"], m["kind"]), (r["grade"], m["grade"]), (r["owner"], m["owner"])))


def _long_step(pg: Dict[str, Any], pix: Pix, st: Dict[str, Any], now: float) -> Action:
    """7 列以上：留著原本的，或照計畫一列一列點。全部用「第幾列」記，每一張重新對出每一列現在在哪裡。
    lg["sel"]＝已經選的（看不到的列沿用上次看到的，總數要和「還有N個」一樣）；lg["views"]＝選滿之後看過的那一頭：兩頭都看過才按「選定此能力」。"""
    lg, lst, slots = st["long"], st["long"]["list"], st["slots"]
    final, blanks = {r["i"] for r in st["final"]}, {r["i"] for r in lst if "owner" not in r}
    if st["looks"] > STEP_LOOKS:
        return _stop("橘框和計畫一直對不上（清單要捲動）")
    v, state = _view(pg, pix), _state(pg)
    if not v or v["n"] != len(lst) or state is None or not all(_fits(r, lst[i]) for i, r in v["rows"].items()):
        return _wait("英雄果實：這一張和整份清單對不起來，再看一張")
    pos, rows, ys = v["pos"], v["rows"], v["ys"]
    on = {i for i, y in ys.items() if bordered(pix, y)}
    if not _twice(st, ("long", st["phase"], pos, v["bar"], tuple(sorted(on)), state)):
        return _wait("英雄果實：再看一張確認現在選了哪幾列")
    clear = lambda need: all(i in rows and _fits(rows[i], lst[i], True) for i in need if i in ys)
    finish = lambda: _press(st, "選定此能力", (pg["select"]["x"], pg["select"]["y"]), f"選定此能力（{'、'.join(map(label, st['final'])) or '沒有果實'}）", now)

    if st["phase"] == "keep":                  # 「依照原樣」由遊戲自己選；按了之後不再捲動，看不到的那幾列靠確認框的名字（整份都要對）
        if state != "full":
            if pg["keep"] and not on and state == slots:
                return _press(st, "依照原樣", (pg["keep"]["x"], pg["keep"]["y"]), "依照原樣（留著原本的，接著核對橘框）", now)
            return _wait("英雄果實：等「依照原樣」生效")
        if on - final - blanks:
            return _stop("選到計畫以外的果實")
        if pos == "mid" or on - blanks != final & set(ys) or not clear(final):
            return _wait("英雄果實：核對橘框（看得到的要都是裝著的那幾列）")
        st["borders_ok"] = True
        return finish()

    _arrived(lg, pos)
    if state != "full":
        lg["views"], st["borders_ok"] = {}, False
    if "before" in lg:
        if state != lg["before"]:
            return _stop("捲動之後選取變了")
        lg.pop("before")
    if on - final - blanks or len(on & blanks) > slots - len(final):
        return _stop("選到計畫以外的果實")
    if pos == "mid":
        return _drag(pg, pix, st, v, lg["leg"]["to"], "繼續捲到底") or _stop("清單捲到一半拖不動")
    left = 0 if state == "full" else state
    sel = on if left == slots else (set(lg.get("sel") or ()) - set(ys)) | on
    if len(sel) != slots - left:
        back = lg.pop("tapped", None)
        if back not in (None, pos):               # 點完以後清單自己捲走了（沒看過，猜的）：回剛才點的那一頭看有沒有選到，只回去一次
            return _drag(pg, pix, st, v, back, "回剛才點的那一頭看橘框") or _stop("捲不回剛才點的那一頭")
        return _wait("英雄果實：橘框數和「還有N個」還對不上，再看一張")
    lg["sel"] = sorted(sel)
    todo = sorted(final - sel, key=lambda i: (lst[i]["owner"] != "equipped", i)) or ([] if state == "full" else sorted(blanks - sel, key=lambda i: (i not in ys, i)))
    if state == "full":
        if todo or sel - final - blanks or len(sel & blanks) != slots - len(final):
            return _wait("英雄果實：選滿了，但和計畫不一樣，再看一張")
        if not clear(sel):
            return _wait("英雄果實：要留的列讀不清楚，再看一張")
        views = lg.setdefault("views", {})
        views[pos] = sorted(on)
        other = "top" if pos == "bottom" else "bottom"
        if other not in views:
            return _drag(pg, pix, st, v, other, "選滿了，另一頭也要核對橘框") or _stop("另一頭捲不過去，沒辦法核對橘框")
        if set(views["top"]) | set(views["bottom"]) != sel or any(set(views[p]) != {i for i in sel if (i < PAGE if p == "top" else i >= len(lst) - PAGE)} for p in views):
            return _stop("兩頭看到的橘框不一樣")
        st["borders_ok"] = True
        return finish()
    if not todo:
        return _stop(f"計畫的都選了，還有 {left} 格不知道怎麼空著")
    i = todo[0]
    m = lst[i]
    if i not in ys:
        return _drag(pg, pix, st, v, "top" if i < PAGE else "bottom", f"要選的在第 {i + 1} 列") or _stop(f"捲不到第 {i + 1} 列")
    if not clear([i]):
        return _wait(f"英雄果實：要點的第 {i + 1} 列讀不清楚，再看一張")
    r = rows[i]
    if "owner" in m:
        act = _press(st, f"{label(m)}＠第{i + 1}列", (r["x"], r["y"]), f"選「{label(m)}」（{'留著' if m['owner'] == 'equipped' else '新的'}，第 {i + 1} 列）", now, 2)
    else:
        act = _press(st, f"不選擇英雄果實＠第{i + 1}列", (r["x"], r["y"] + 0.012), f"剩下 {left} 格選「不選擇英雄果實」（第 {i + 1} 列）", now, 2)
    if act["kind"] == "tap":
        st["looks"], lg["tapped"] = 0, pos
    return act


def _borders(pix: Optional[Pix], st: Dict[str, Any]) -> Tuple[List[float], List[float]]:
    """現在有橘框的列（讀頁時記下的 y）：果實的、「不選擇英雄果實」的。"""
    if pix is None:
        return [], []
    return [r["y"] for r in st["rows"] if bordered(pix, r["y"])], [e["y"] for e in st["empties"] if bordered(pix, e["y"])]


def _same_rows(pg: Dict[str, Any], st: Dict[str, Any]) -> bool:
    """計畫要留的每一列，這一張還在原位、種類和等級都一樣（原本裝著、等級就讀不出來的只看種類）。"""
    return all(any(abs(r["y"] - f["y"]) < 0.012 and r["kind"] == f["kind"] and f["grade"] in (r["grade"], "unknown") for r in pg["rows"]) for f in st["final"])


def _expected(st: Dict[str, Any]) -> List[str]:
    return sorted([r["kind"] for r in st["final"]] + ["空"] * max(0, st["slots"] - len(st["final"])))


def policy_step(screen: str, items: List[Item], mem: Dict[str, Any]) -> Action:
    """acc 帶 fruit_policy 時，五種果實畫面的下一步（common.common_step 分流過來）。狀態放在 policy["st"]，一場一份。"""
    pol = mem["acc"]["fruit_policy"]
    st = pol.setdefault("st", {})
    now = pol.get("clock", time.time)()
    bad = reopen(pol, "停在英雄果實頁，還沒選完")      # 一看到就先記，當掉也留著
    if bad:
        return _stop(f"「果實還沒選完」記不下來（{bad}）", noted=False)
    st["seen"] = True
    if pol.get("mode") == "pick" and screen != "fruit_replaced":       # 「已替換」的通知不是在選，可以按掉
        _from_marker(pol, st)
        bad = marker_problem(st, pol.get("wanted") or {})
        if bad:
            return _stop(f"{bad}，不能確定這些果實是給誰的，沒有選。請自己在遊戲裡選完、回到主選單，再執行 {clear_cmd(pol['key'])}")
    if st.get("last"):
        st["last"]["looks"] += 1
    if st.get("where") != (screen, st.get("phase")):
        st["where"], st["looks"] = (screen, st.get("phase")), 0
    st["looks"] += 1
    phase = st.get("phase") or "read"

    if screen in ("fruit_popup", "fruit_replaced"):
        txt = "".join(_n(i["text"]) for i in items)
        if screen == "fruit_popup" and not ("新果實已替換" in txt or "已重置英雄果實" in txt):
            return _wait("英雄果實：沒看過的視窗，再看一張") if st["looks"] < 4 else _stop("果實頁上有沒看過的視窗")
        b = _ok(items)
        if not b:
            return _wait("英雄果實：等 OK 出現") if st["looks"] <= STEP_LOOKS else _stop("視窗一直讀不到 OK")
        act = _press(st, "已替換 OK", (b["x"], b["y"]), "已替換／已重置的通知：OK", now)
        if act["kind"] == "tap":
            if phase in ("confirmed", "after"):
                st["phase"] = "after"
                mem["fruit_done"] = True
            elif screen == "fruit_replaced":      # 沒有經過這一輪的確認就出現「已替換」：上次確認完才斷的，果實已經選好了
                st["phase"], st["foreign"] = "after", True
        return act

    if phase in ("confirmed", "after"):
        if screen == "fruit_confirm" and phase == "confirmed" and st["last"]["looks"] >= RETAP_LOOKS:
            return _confirm(items, st, now)                       # OK 沒按到：重新核對再按
        pg = parse_page(items)
        if screen == "fruit" and pg["keep"] and not pg["select"]:
            # 還沒跳「已替換」就回到沒選的果實頁：確認沒有生效（例如斷線），想要的果實可能還在，不可以當成選完或第二頁
            # 跳過「已替換」之後才又來一張新的（選過的那頁底部是「選定此能力」）：沒看過一場兩頁，第二頁一律留著原本的
            if _twice(st, ("next", _sig(pg))):
                if phase == "confirmed":
                    return _stop("按完確認又回到沒選的果實頁，不知道有沒有選成")
                _say(pol, "又出現一頁果實：一律留著原本的（沒看過這種情況）")
                done = {k: st.get(k) for k in ("decision", "final", "slots")}
                pol["st"] = {"at": "fruit", "own": False, "seen": True, "page2": True, "first": done, "team": st.get("team"), "face": st.get("face")}
                return _wait("英雄果實：第二頁，重新讀")
            return _wait("英雄果實：又看到果實頁，再看一張")
        return _wait("英雄果實：已確認，等畫面換掉") if st["looks"] <= AFTER_LOOKS else _stop("按完確認還一直停在果實頁")

    if screen == "fruit_confirm":
        return _confirm(items, st, now)

    pix = pix_of(pol)
    if pix is None:
        return _wait("英雄果實：等截圖") if st["looks"] < 4 else _stop("拿不到截圖，沒辦法看橘框")
    pg = parse_page(items, pix)

    if phase == "read":
        if screen == "fruit_list":                # 沒有按鈕：滑入中，或有列被誤選（再點一次就取消，使用者 2026-11-07 確認）
            if st["looks"] < LIST_LOOKS:
                return _wait("英雄果實清單：等底部按鈕出現")
            sel = [r for r in pg["rows"] if bordered(pix, r["y"])]
            if st.get("long"):                    # 捲動時誤選的：空格也算；被切掉半張的不點
                sel = [dict(r, y=r["y"] if r["kind"] or r["grade"] else r["y"] + 0.012) for r in _whole(pg) if bordered(pix, r["y"])]
            left = pg["remaining"]
            if pg["slots"] and left is not None and len(sel) == pg["slots"] - left == 1:
                if _twice(st, ("undo", round(sel[0]["y"], 2))):
                    return _press(st, "取消誤選", (sel[0]["x"], sel[0]["y"]), f"取消誤選的「{sel[0]['text']}」", now, 1)
                return _wait("英雄果實清單：有一列被誤選，再看一張")
            return _wait("英雄果實清單：等按鈕或橘框") if st["looks"] <= STEP_LOOKS else _stop("清單頁沒有按鈕，也看不出選了哪一列")
        if st.get("long") or _too_long(pg, pix, pol, st):
            return _scan(pg, pix, pol, st)
        if pg["complete"] is False and _may_scroll(pol, st) and st["looks"] < READ_LOOKS:
            return _wait("英雄果實：看不出清單有沒有看完（捲動條量不到，可能還在淡入），再看一張")
        sure = pg["slots"] and pg["rows"] and pg["keep"] and not pg["select"] and pg["remaining"] in (None, pg["slots"])
        stable = _twice(st, _sig(pg))
        murky = pg["holes"] or any(r["owner"] == "unknown" or r["grade"] == "unknown" and r["kind"] != "一擊失心" for r in pg["rows"])
        if sure and stable and (not murky or st["looks"] >= READ_LOOKS):
            bad = _read(pg, pol, st)
            st["sig"] = None
            return _stop(bad) if bad else _wait(f"英雄果實：讀完了，{'照計畫選' if st['phase'] == 'pick' else '留著原本的'}")
        if st["looks"] > READ_LOOKS * 2:
            return _stop("果實頁一直讀不穩")
        return _wait("英雄果實：讀果實頁（要連續兩張一樣）")

    if (st.get("long") or {}).get("list"):
        return _long_step(pg, pix, st, now)
    ys, empty_on = _borders(pix, st)
    want = [r["y"] for r in st["final"]]
    wrong = [y for y in ys if y not in want]
    picked = len(ys) + len(empty_on)
    left = pg["remaining"]
    full = left is None and bool(pg["select"])           # 選滿：沒有「還有N個」、出現「選定此能力」
    if st["looks"] > STEP_LOOKS:
        return _stop(f"橘框和計畫一直對不上（有框 {len(ys)} 列，要留 {len(want)} 列）")
    if phase == "keep" and not full:
        if pg["keep"] and not ys and left in (None, st["slots"]):
            if not _twice(st, ("keep", round(pg["keep"]["y"], 2))):
                return _wait("英雄果實：等按鈕停穩")
            return _press(st, "依照原樣", (pg["keep"]["x"], pg["keep"]["y"]), "依照原樣（留著原本的，接著核對橘框）", now)
        return _wait("英雄果實：等「依照原樣」生效")
    if wrong:
        return _stop("選到計畫以外的果實") if _twice(st, ("wrong", tuple(wrong))) else _wait("英雄果實：有計畫以外的橘框，再看一張")
    if full:
        # 框會閃：看到的框數要剛好，才算連續兩張
        ok = sorted(ys) == sorted(want) and _same_rows(pg, st) and (phase == "keep" or picked == st["slots"])
        if not ok or not _twice(st, ("full", tuple(ys), tuple(empty_on))):
            return _wait("英雄果實：核對橘框（要連續兩張都是計畫的那幾列）")
        st["borders_ok"] = True
        return _press(st, "選定此能力", (pg["select"]["x"], pg["select"]["y"]), f"選定此能力（{'、'.join(map(label, st['final'])) or '沒有果實'}）", now)
    # ---- pick：一列一列點 ----
    if left is None or picked != st["slots"] - left:
        return _wait("英雄果實：橘框數和「還有N個」還對不上，再看一張")
    if not _twice(st, ("pick", tuple(ys), tuple(empty_on), left)):
        return _wait("英雄果實：再看一張確認現在選了哪幾列")
    todo = [r for r in st["final"] if r["y"] not in ys]
    if todo:
        r = min(todo, key=lambda r: (r["owner"] != "equipped", r["y"]))      # 先點裝著的：點了沒反應時還什麼都沒選
        return _press(st, f"{label(r)}＠{r['y']:.2f}", (r["x"], r["y"]), f"選「{label(r)}」（{'留著' if r['owner'] == 'equipped' else '新的'}）", now, 2)
    blank = next((e for e in st["empties"] if e["y"] not in empty_on), None)
    if blank:                                 # 果實都選好了，剩幾格就選幾列空的（不會多選：選滿就走上面的 full）
        return _press(st, f"不選擇英雄果實＠{blank['y']:.2f}", (blank["x"], blank["y"] + 0.012), f"剩下 {left} 格選「不選擇英雄果實」", now, 2)
    return _stop(f"計畫的都選了，還有 {left} 格不知道怎麼空著")


def _confirm(items: List[Item], st: Dict[str, Any], now: float) -> Action:
    """確認框：橘框核對過、名字連續兩張都和計畫一樣，才按 OK。"""
    if not st.get("borders_ok"):
        return _stop("沒有核對過橘框就出現確認框")
    names, want = confirm_names(items), _expected(st)
    got = sorted(n or "？" for n in names)
    ok = got == want
    if not ok and not st["full"] and st["phase"] in ("keep", "confirmed"):
        # 清單沒看完、照「依照原樣」：看不到的那幾個沒辦法核對，只要看得到的都在、數量對就好
        rest = list(got)
        ok = len(got) == st["slots"] and "？" not in got and all(k in rest and not rest.remove(k) for k in (r["kind"] for r in st["final"]))
    # 有變動時框裡會分「變更前」「變更後」：要和計畫有沒有換一致（留著原本的卻有變動＝選到別的了）
    moved = any(w in _n(i["text"]) for i in items for w in ("變更前", "變更後"))
    ok = ok and moved == any(all(f is not e for e in st["equipped"]) for f in st["final"])
    if not _twice(st, ("confirm", tuple(got), ok)) or not ok:
        return _wait(f"英雄果實確認框：核對名字（{'、'.join(got) or '還沒讀到'}）") if st["looks"] <= READ_LOOKS else \
            _stop(f"確認框的名字（{'、'.join(got)}）和計畫（{'、'.join(want)}）不一樣")
    b = _ok(items)
    if not b:
        return _wait("英雄果實確認框：等 OK") if st["looks"] <= STEP_LOOKS else _stop("確認框讀不到 OK")
    act = _press(st, "確認 OK", (b["x"], b["y"]), f"確認框：OK（{'、'.join(got)}，和計畫一樣）", now)
    if act["kind"] == "tap":
        st["phase"] = "confirmed"
        st.pop("restart", None)          # 之後才重開的才算
    return act


# 會讓這一場算「打完」的選單頁（event.temple_step／event.step 回 done 的那些）：只有看到這些才算真的離開果實流程
MENU = ("home", "quest_grid", "event_list", "train_list", "temple_list", "temple_excl", "play_type", "helper", "team")
NOT_STARTED = ("stamina", "box_full", "empty_team")          # 按了出擊卻跳這些：沒有開打
RESTART = ("ios_home", "title")                              # 遊戲重開過：接著閃過的主選單不能證明果實選完了


def menu_settled(pol: Dict[str, Any]) -> bool:
    """選單已經連續看到 MENU_LOOKS 張、滿 MENU_S 秒（中間有別的畫面就重新數，note_screen 在數）。"""
    st = pol.get("st") or {}
    return st.get("menu_n", 0) >= MENU_LOOKS and pol.get("clock", time.time)() - st["menu_t"] >= MENU_S


def note_screen(screen: str, mem: Dict[str, Any]) -> None:
    """每一張畫面都呼叫（神殿的 step）：記標記、升級標記；按過確認又回到選單才算走完、清掉。
    結算、彈窗、其他選單頁都不算走完：確認之後還可能跳「資料處理於途中中斷了」，那表示確認沒有生效。
    沒看到「已替換」就到選單的，要停穩（menu_settled）才算：可能只是閃一下。"""
    pol = (mem.get("acc") or {}).get("fruit_policy")
    if not pol:
        return
    st = pol.setdefault("st", {})
    if screen not in MENU:
        st.pop("menu_n", None)
    else:
        if not st.get("menu_n"):
            st["menu_t"] = pol.get("clock", time.time)()
        st["menu_n"] = st.get("menu_n", 0) + 1
    bad = ""
    if screen == "battle" and not mem.get("cleared"):
        bad = note_pending(pol, "battle", "神殿打到一半，果實還沒選到")
    elif screen in ("clear", "result") and mem.get("battled") and not mem.get("defeated"):       # 打輸撤退也會經過結算
        bad = note_pending(pol, "clear", "過關了，果實還沒選")
    if bad:
        _say(pol, f"「果實還沒選完」記不下來：{bad}")
    if screen in RESTART and st.get("at"):
        st["restart"] = True
    if screen in NOT_STARTED and not mem.get("battled"):
        release(pol, "沒有開打")
    if st.get("completed") or screen not in MENU or st.get("phase") not in ("confirmed", "after") or st["phase"] == "confirmed" and (st.get("restart") or not menu_settled(pol)):
        return
    st["completed"] = True
    try:
        pending_clear(pol["key"])
        st.pop("at", None)
    except (OSError, ValueError) as e:
        _say(pol, f"標記清不掉：{e}")
    _say(pol, f"選完了：{'、'.join(map(label, st.get('final') or [])) or '沒有變動'}")


def _from_marker(pol: Dict[str, Any], st: Dict[str, Any]) -> None:
    """這一場不是這一輪出擊的（接回、登入補選）：隊伍和第一位照標記記的；標記沒有就是不明，不可以拿現在的設定來猜。"""
    if "team" not in st:
        rec = pending_get(pol["key"]) or {}
        st.update(team=rec.get("team") or "", face=rec.get("face") or "")


def note_action(screen: str, items: List[Item], act: Action, mem: Dict[str, Any]) -> Action:
    """動作送出去之前（神殿的 step 最後）：按「出擊」、接回中斷的關卡就先記標記（打到一半斷掉，接回去打完一樣有果實），記不下來就不按。
    出擊時一起記隊伍和第一位的頭像（pol["now"]，event.temple_team 剛核對過的）。
    確定打輸才清：撤退回選單，或真的是接關窗；其他危險畫面只是看到「購買」之類的字，不能證明打輸了。"""
    pol = (mem.get("acc") or {}).get("fruit_policy")
    if not pol:
        return act
    st = pol.setdefault("st", {})
    if act["kind"] == "tap" and (mem.get("sortie") or mem.get("battled")) and not mem.get("cleared") and not mem.get("defeated"):
        if screen == "team" and mem.get("sortie") and st.get("at") in (None, "fruit"):
            # 這一場第一次按出擊才寫。已經記過（第一下沒反應再點）就不再改，不可以把 note_pending 改成的「不明」蓋回這一隊；
            # fruit＝登入補選沒出現果實頁就開了新的一場：重新和標記比對
            now = pol.get("now") or {}
            st.update(team=now.get("team") or "", face=now.get("face") or "")
            st.pop("at", None)
        elif screen == "resume_quest":
            _from_marker(pol, st)
        bad = note_pending(pol, "battle", "神殿打到一半，果實還沒選到")
        if bad:
            return _stop(f"「果實還沒選完」記不下來（{bad}），不開打", noted=False)
        if screen == "resume_quest":
            st.pop("restart", None)           # 接回同一場：之後回到選單才是真的打完
    if act["kind"] == "lost" and (mem.get("defeated") or any(re.search("全員復活|繼續挑戰", _n(i["text"])) for i in items)):
        release(pol, "打輸了，沒有果實")
    return act


def note_prompt(mem: Dict[str, Any]) -> str:
    """「剛剛的資料處理於途中中斷了。再度執行英雄果實的資料處理」：果實一定還沒選完；之前按的確認不算數。回傳記不下來的原因。"""
    st = mem["acc"]["fruit_policy"].setdefault("st", {})
    if st.get("phase") in ("confirmed", "after"):
        st["phase"], st["restart"] = "confirmed", True
    elif st.get("long"):                  # 果實頁會重新打開（捲動位置、選取都重來）：從頭讀
        for k in ("long", "phase", "sig", "last", "taps", "where", "borders_ok"):
            st.pop(k, None)
    return reopen(mem["acc"]["fruit_policy"], "英雄果實的資料處理中斷，還沒選完")


def outcome(pol: Dict[str, Any]) -> Dict[str, Any]:
    """這一場的結果（farm_event 打完後看）：{"seen", "completed", "goal", "blocked"}。goal／blocked 只在選取模式、而且流程走完才有。"""
    st = pol.get("st") or {}
    d = (st.get("first") or st).get("decision") or {}
    on = pol.get("mode") == "pick" and bool(st.get("completed")) and not st.get("foreign")
    return {"seen": bool(st.get("seen")), "completed": bool(st.get("completed")), "goal": on and bool(d.get("goal")), "blocked": d.get("blocked") or "" if on else "",
            "target": d.get("target"), "final": [label(r) for r in (st.get("first") or st).get("final") or []]}


def main(args: Sequence[str]) -> int:
    if list(args) == ["--list"]:
        for k, v in pending_all().items():
            print(f"{k}：{v.get('why')}（{v.get('time')}）")
        return 0
    if len(args) == 2 and args[0] == "--clear":
        if args[1] not in pending_all():
            print(f"沒有這個帳號的標記：{args[1]}")
            return 1
        pending_clear(args[1])
        print(f"已清掉：{args[1]}")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
