"""主手機／iPad 逐步整理怪物箱（2026-11-30）：一次一個指令，每一步都由人看過截圖再送下一個。只有使用者要求整理時才用。
用法：python3 tools/fixed_care.py <main16pm|ipad> <全新的空資料夾>
指令是資料夾裡的 cmd_1.txt、cmd_2.txt…（一個檔案一行，先寫暫存檔再改名）。一次只收一個：先排好的、執行途中多出來的全部不執行。
每張截圖都有一個猜不到的編號（#後面 8 個字）：
  shot                        截圖＋文字辨識
  tap #編號 X Y 按鈕字 說明     點擊。要附剛看過的最新截圖編號，只能用一次；點之前重新截圖，畫面變了就不點。
                              點的位置最近的字就要是「按鈕字」；圖示、卡片沒有字就寫 -（有確認框時不能寫 -）
  tap! #編號 X Y 按鈕字 說明      同上，另外放行「認不出」的畫面（其他限制都一樣）
  drag #編號 X1 Y1 X2 Y2 說明     直向滑動（捲清單）
  quit                        只有停在自己帳號的主選單才能結束，並清掉整理標記
座標都是遊戲座標 0~1。主選單只准點底部「主選單」「怪物」。擋：寶珠、出售、擴充、神化、交換、徽章提醒、怪物箱已滿、底部「主選單」「怪物」以外的分頁、別人的帳號、別的 App。
第一次點擊前會寫整理標記（devlock.care_mark）：這支程式當掉後，別的腳本也拿不到這台；重開這支要先回主選單 quit 才會清掉。
這支工具不知道角色和素材對不對：素材清單、確認框都要由人看到底。"""
import os
import re
import secrets
import sys
import time
from typing import Any, Dict, List, Optional

HERE = os.path.dirname(os.path.abspath(__file__))
GAME_DIR = os.path.dirname(HERE)
sys.path[:0] = [os.path.join(os.path.dirname(os.path.dirname(GAME_DIR)), "msctl"), GAME_DIR]
import bond_devices as D  # noqa: E402
import box_care as B  # noqa: E402
import coop_screens as C  # noqa: E402

ACCOUNT = {"main16pm": "主帳 K.L", "ipad": "副帳 K2"}
# 左上角名字那一格要「整個」符合（去掉空白、句點）：K2（道具全開好嗎）是副帳的完整名字，後面可能被截斷
NAME = {"main16pm": re.compile(r"KL"), "ipad": re.compile(r"K2(道.*)?")}
NAME_BOX = {"main16pm": (0.105, 0.119), "ipad": (0.053, 0.072)}      # 名字那一格的 y（真實：主手機 0.112、稱號 0.095；iPad 0.062、稱號 0.040、體力時間 0.082）
# 主手機 y → 小帳 y：同一頁的真實位置（event_main/01_home、07_team 對 box/iphone7_home、event/11_team）
ANCHOR = ((0.1025, 0.0810), (0.1117, 0.0937), (0.1308, 0.1180), (0.1412, 0.1289), (0.1842, 0.1830), (0.8042, 0.8186), (0.8900, 0.9228), (0.9425, 0.9865))
MORE_BAD = ("神化", "交換")
SPEND = ("合成", "強化", "進化", "育成", "開始", "決定", "確定", "OK", "是", "設定")      # 會消耗素材或改設定的按鈕（包含這些字）：圖片要細比
NAV = ("怪物箱育成",)      # 怪物選單的「怪物箱・育成」只是入口（字裡有「育成」）；那一頁背景角色會閃，細比一直過不了（真圖 fixed_care/）
DOT_DIFF, DOT_N = 60, 4
COARSE, FINE = (12, 24, 30.0), (46, 80, 40.0)      # 內容區切成幾格比顏色：（橫、直、任何一格平均差超過多少就算變了）。細的一格約 12 點


def to_small(name: str, y: float) -> float:
    """box_care 的位置限制是照小帳機（16:9）量的；主手機比較長，照 ANCHOR 換算（中間按比例，兩端延伸）。"""
    if name != "main16pm":
        return y
    k = next((i for i in range(1, len(ANCHOR) - 1) if y <= ANCHOR[i][0]), len(ANCHOR) - 1)
    (a, sa), (b, sb) = ANCHOR[k - 1], ANCHOR[k]
    return sa + (y - a) * (sb - sa) / (b - a)


def small_items(name: str, items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [dict(i, y=to_small(name, i["y"])) for i in items if 0 <= i["x"] <= 1]


def word(t: str) -> str:
    return re.sub(r"[^\w]", "", C.norm(t)).upper()


def owner_ok(name: str, items: List[Dict[str, Any]]) -> bool:
    """左上角名字那一格是不是自己的帳號（只看那一格，不把整排字接起來；稱號不算）。"""
    y0, y1 = NAME_BOX[name]
    return any(NAME[name].fullmatch(word(i["text"])) for i in items if 0 <= i["x"] < 0.35 and y0 <= i["y"] <= y1)


def search_close(small: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """怪物箱清單搜尋列的「關閉」（真圖 fixed_care/main16pm_box_list）：標題是「怪物箱」、右下有「數量／上限」、
    「關閉」和搜尋欄同一排，三樣都剛好一個才算。它只會收起搜尋列，不是確認框的按鈕。"""
    pick = lambda f: [i for i in small if f(i)]
    title = pick(lambda i: word(i["text"]) == "怪物箱" and i["x"] < 0.4 and 0.15 < i["y"] < 0.22)
    box = pick(lambda i: word(i["text"]) == "用怪物名稱搜尋" and i["x"] < 0.4)
    count = pick(lambda i: re.fullmatch(r"\d{2,4}/\d{3,4}", C.norm(i["text"])) and i["x"] > 0.6 and i["y"] > 0.8)
    close = pick(lambda i: word(i["text"]) == "關閉")
    if len(title) == len(box) == len(count) == len(close) == 1 and close[0]["x"] > 0.75 and abs(close[0]["y"] - box[0]["y"]) < 0.012:
        return close[0]
    return None


def asking(small: List[Dict[str, Any]]) -> bool:
    """有確認框（按鈕字或問句）。"""
    skip = search_close(small)
    body = [word(i["text"]) for i in small if B.TOP_Y <= i["y"] < B.TAB_Y and i is not skip]
    return any(t in B.CONFIRM for t in body) or any(w in "".join(body) for w in B.ASK)


def auto_fuse(small: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """畫面上有沒有自動合成設定框（真實：box/iphone7_auto_fuse）。"""
    title = [i for i in small if word(i["text"]) == "選擇自動合成怪物"]
    return title[0] if title else None


def fuse_blocked(it: List[Dict[str, Any]], x: float, sy: float, label: str) -> str:
    """自動合成設定框（蓋在詳細頁上，沒有名字列）：只准點「進化」「進化前」那一格和下面那顆 OK。
    上面若又跳出別的確認框（出售、擴充、神化…），或任何一項認不出來，就什麼都不能點。"""
    rows = [(word(i["text"]), i) for i in it if word(i["text"])]
    whole = "".join(t for t, _ in rows)
    bad = next((w for w in (*B.BAD, *MORE_BAD, *B.ASK) if w in whole), "") or next((t for t, _ in rows if t in B.CLOSE), "")
    if bad:
        return f"自動合成設定框上有「{bad}」，全部不點"
    one = lambda t: next((i for w, i in rows if w == t), None) if sum(w == t for w, _ in rows) == 1 else None
    info, title, ok = one("怪物情報"), one("選擇自動合成怪物"), one("OK")
    if not (info and title and ok) or sum(t in B.CONFIRM for t, _ in rows) != 1:
        return "自動合成設定框的標題或 OK 認不清楚，全部不點"
    # 真實（iphone7_auto_fuse）：標題 0.557、選項 0.657（+0.100）、OK 0.813（+0.256）
    if not (info["y"] < title["y"] - 0.2 and 0.20 <= ok["y"] - title["y"] <= 0.31 and abs(ok["x"] - 0.5) < 0.06):
        return "自動合成設定框的位置不對，全部不點"
    if word(label) == "OK":
        return at_point(it, x, sy, label)
    opt = one(word(label)) if word(label) in ("進化", "進化前") else None
    if opt and 0.06 < opt["y"] - title["y"] < 0.14 and abs(opt["x"] - x) < 0.08 and -0.01 <= opt["y"] - sy <= 0.07:
        return ""
    return "自動合成設定框只准點「進化」「進化前」那一格或 OK"


def at_point(it: List[Dict[str, Any]], x: float, sy: float, label: str) -> str:
    """點的位置最近的字是不是 label。是就回空字串；分不出是哪一顆也算不是。"""
    near = sorted((((i["x"] - x) ** 2 * 0.316 + (i["y"] - sy) ** 2) ** 0.5, word(i["text"])) for i in it if word(i["text"]))      # 0.316＝寬高比的平方
    if not near or near[0][1] != word(label) or near[0][0] > 0.04:
        return f"點的位置最近的字是「{near[0][1] if near and near[0][0] <= 0.1 else '（沒有字）'}」，不是「{label}」"
    other = [d for d, t in near if t != near[0][1]]
    return f"旁邊的字太近，分不出是不是「{label}」" if other and other[0] - near[0][0] < 0.012 else ""


def blocked(name: str, items: List[Dict[str, Any]], x: float, y: float, label: str, force: bool, seen_owner: bool) -> str:
    """不能點的原因；可以點回空字串。seen_owner：這次啟動後看過自己的帳號名字（怪物詳細頁沒有名字列）。"""
    it, sy, scr = small_items(name, items), to_small(name, y), C.classify(items)
    if not (0 <= x <= 1 and 0 <= y <= 1) or (label != "-" and not word(label)):
        return "座標或按鈕字不對"
    if any(w in word(label) for w in (*B.BAD, *MORE_BAD)):
        return "按鈕字是不能按的功能"
    if scr in B.NO_TAP or scr == "badge_full":
        return f"不該點的畫面（{scr}）"
    if any(word(i["text"]) == "選擇自動合成怪物" for i in it):      # 有設定框就只用這套規則，不符合也不改用一般規則
        return fuse_blocked(it, x, sy, label) if seen_owner else "這次還沒看過自己的帳號名字"
    if not owner_ok(name, items) and not (seen_owner and B.is_detail(it)):
        return "左上角不是自己的帳號名字"
    if scr == "home" and not (sy >= B.TAB_Y and label in B.TABS):
        return "主選單只准點底部的「主選單」「怪物」"
    why = B.refuse(it, x, sy, force)
    if why:
        return why
    if sy < 0.147 and not (B.is_detail(it) and x < 0.14):
        return "位置太靠近上方資源列"
    body = [i for i in it if B.TOP_Y <= i["y"] < B.TAB_Y and word(i["text"])]
    ask, what = asking(it), at_point(it, x, sy, label) if label != "-" else ""
    closing = word(label) in B.CLOSE and not what          # 真的點在「否／取消／關閉」上
    if not closing and ask and any(w in "".join(word(i["text"]) for i in body) for w in MORE_BAD):
        return "確認框或畫面上有「神化」或「交換」"
    if not closing and any(any(w in word(i["text"]) for w in MORE_BAD) and abs(i["x"] - x) < B.NEAR_X and abs(i["y"] - sy) < B.NEAR_Y for i in it):
        return "附近有「神化」或「交換」"
    if label == "-":
        return "有確認框或按鈕，要寫出按鈕字" if ask else ""
    if what and word(label) == "是":             # 單字「是」常漏讀：兩顆鈕左右對稱，只有一個「否」、左邊那一列沒有別的字才用「否」推
        no = [i for i in it if word(i["text"]) == "否"]
        left = [i for i in it if no and i["x"] < 0.5 and abs(i["y"] - no[0]["y"]) < 0.04 and word(i["text"])]
        if len(no) == 1 and no[0]["x"] > 0.5 and not left and abs(1 - no[0]["x"] - x) < 0.08 and abs(no[0]["y"] - sy) < 0.02:
            return ""
    return what


def text_diff(name: str, old: Dict[str, Any], new: Dict[str, Any]) -> str:
    """確認框：內容區每一個字（含單字、重複的）都要一樣，位置也要一樣。一樣回空字串。"""
    rows = lambda s: sorted((word(i["text"]), i["x"], i["y"]) for i in small_items(name, s["items"])
                            if B.TOP_Y < i["y"] < B.TAB_Y and word(i["text"]))
    a, b = rows(old), rows(new)
    if [t for t, _, _ in a] != [t for t, _, _ in b]:
        return "確認框的字不一樣：" + "、".join(sorted({t for t, _, _ in a} ^ {t for t, _, _ in b}))[:120]
    moved = [t for (t, x1, y1), (_, x2, y2) in zip(a, b) if abs(x1 - x2) > 0.01 or abs(y1 - y2) > 0.01]
    return f"確認框的字換了位置：{'、'.join(moved)[:120]}" if moved else ""


def is_ask(name: str, s: Dict[str, Any]) -> bool:
    it = small_items(name, s["items"])
    return C.classify(s["items"]) == "popup" or asking(it) or bool(auto_fuse(it))


def changed(name: str, old: Dict[str, Any], new: Dict[str, Any], label: str = "") -> str:
    """剛看過的截圖和現在的是不是同一個畫面；一樣回空字串。只比內容區（主選單會動，又只准點底部分頁，所以不比圖）。
    確認框、或按鈕會消耗素材／改設定（SPEND）：文字要完全一樣，圖片用小格細比（換一張素材、一個鎖、一個數字都要看得出來）。"""
    import numpy as np
    if C.classify(old["items"]) != C.classify(new["items"]):
        return f"畫面從 {C.classify(old['items'])} 變成 {C.classify(new['items'])}"
    body = lambda s: {word(i["text"]) for i in small_items(name, s["items"]) if B.TOP_Y < i["y"] < B.TAB_Y and len(word(i["text"])) >= 2}
    if C.classify(new["items"]) == "home":
        return ""
    strict = is_ask(name, old) or is_ask(name, new) or (any(w in word(label) for w in SPEND) and word(label) not in NAV)
    if is_ask(name, old) != is_ask(name, new):
        return "確認框出現或不見了"
    why = text_diff(name, old, new) if strict else ""
    if why:
        return why
    gx, gy, limit = FINE if strict else COARSE
    a, b = body(old), body(new)
    if a | b and len(a & b) / len(a | b) < 0.6:
        return f"文字變了：{'、'.join(sorted(a ^ b))[:120]}"
    if old["img"].size != new["img"].size:
        return "截圖大小變了"

    def cells(im):
        w, h = im.size
        ys = [v / 400 for v in range(400) if B.TOP_Y < to_small(name, v / 400) < B.TAB_Y]
        c = im.crop((0, int(ys[0] * h), w, int(ys[-1] * h))).convert("RGB").resize((gx * 6, gy * 6))
        v = np.asarray(c, dtype=float).reshape(gy, 6, gx, 6, 3)
        return v
    d = np.abs(cells(old["img"]) - cells(new["img"])).mean(axis=(1, 3, 4))
    n = int((d > limit).sum())
    if n:
        return f"畫面內容變了（{n} 格，最大差 {d.max():.0f}）"
    if not strict:
        return ""
    # 小數字（例如 5→6）整格平均看不出來：原圖逐點比，12×12 點裡有 DOT_N 點以上差超過 DOT_DIFF 就算變了
    w, h = new["img"].size
    rows = [v for v in range(h) if B.TOP_Y < to_small(name, v / h) < B.TAB_Y]
    a, b = (np.asarray(s_["img"], dtype=np.int16)[rows[0]:rows[-1] + 1] for s_ in (old, new))
    hot = np.abs(a - b).max(axis=2) > DOT_DIFF
    hh, ww = (hot.shape[0] // 12) * 12, (hot.shape[1] // 12) * 12
    most = max(int(hot[oy:hh - 12 + oy, ox:ww - 12 + ox].reshape(hh // 12 - 1, 12, ww // 12 - 1, 12).sum(axis=(1, 3)).max()) for oy in (0, 6) for ox in (0, 6))
    return f"畫面有小地方變了（{most} 點）" if most >= DOT_N else ""


def drag_ok(name: str, x1: float, y1: float, x2: float, y2: float) -> bool:
    a, b = to_small(name, y1), to_small(name, y2)
    return all(0.02 < v < 0.99 for v in (x1, x2)) and all(0.12 < v < 0.885 for v in (a, b)) and abs(b - a) >= 0.08 and abs(x2 - x1) <= 0.05


class Care:
    def __init__(self, name: str, out: str, dev: Any, say: Any) -> None:
        self.name, self.out, self.dev, self.say = name, out, dev, say
        self.shot: Optional[Dict[str, Any]] = None      # 最新、還沒用過的截圖（有編號）
        self.n, self.token, self.seen_owner = 0, "", False

    def grab(self) -> Dict[str, Any]:
        from PIL import Image
        dev, ok = self.dev, False
        dev.last_png = ""
        now = os.path.join(D.SHOT_DIR, self.name, "now.png")
        try:
            if not dev.in_game():
                raise RuntimeError(f"前景不是{D.GAME_APP}（或讀不到），不採用截圖")
            items = dev.look()
            if not dev.in_game():
                raise RuntimeError(f"截圖時離開了{D.GAME_APP}，這張刪掉、不採用")
            im = Image.open(dev.last_png).convert("RGB")
            ok = True
        finally:
            if not ok:                           # 沒通過、檢查或辨識出錯：剛截的圖不能留，帳號也要重新確認
                for f in {dev.last_png, now}:
                    if f and os.path.exists(f):
                        os.remove(f)
                dev.last_png, self.seen_owner = "", False
        if C.classify(items) in ("title", "app_error", "ios_home", "blank"):
            self.seen_owner = False
        x0, y0, x1, y1 = dev.rect
        im = im.crop((int(x0 * im.width), int(y0 * im.height), int(x1 * im.width), int(y1 * im.height)))
        self.seen_owner = self.seen_owner or owner_ok(self.name, items)
        return {"items": items, "img": im}

    def view(self, tag: str) -> None:
        """截一張給人看，給新的編號。"""
        self.shot = None
        s = self.grab()
        self.n, self.token = self.n + 1, "#" + secrets.token_hex(4)
        png = os.path.join(self.out, f"{self.n:03d}_{time.strftime('%H%M%S')}_{tag}.png")
        s["img"].save(png)
        self.shot = s
        self.say(f"{self.token} {png}：{C.classify(s['items'])}{'' if owner_ok(self.name, s['items']) else '（沒有帳號名字）'}｜"
                 f"{'／'.join(i['text'] for i in s['items'] if 0 <= i['x'] <= 1)[:500]}")

    def check(self, token: str, label: str = "") -> Dict[str, Any]:
        """用掉編號，重新截圖比對。"""
        old, self.shot = self.shot, None
        if old is None or not self.token or token != self.token:
            raise RuntimeError("要用最新、還沒用過的截圖編號（先 shot 再看）")
        self.token = ""
        new = self.grab()
        why = changed(self.name, old, new, label)
        if why:
            raise RuntimeError(f"和剛看過的截圖不一樣，不點：{why}")
        return new

    def send(self, fn: Any) -> None:
        dl = D.devlock()
        if not dl.care(self.name):
            dl.care_mark(self.name, {"account": ACCOUNT[self.name], "t": time.strftime("%Y-%m-%d %H:%M:%S")})
        LOG_TAIL.clear()
        fn()
        if any(w in m for m in LOG_TAIL for w in ("沒有送出", "沒送出", "呼叫失敗")):
            self.seen_owner = False
            raise RuntimeError("可能沒有送出，也可能已經送出：不要重試，先 shot 看畫面")

    def run(self, line: str) -> bool:
        """執行一個指令；要結束回 True。"""
        w = line.split()
        if w == ["shot"]:
            self.view("shot")
        elif w[0] in ("tap", "tap!") and len(w) >= 6:
            x, y, label = float(w[2]), float(w[3]), w[4]
            new = self.check(w[1], label)
            why = blocked(self.name, new["items"], x, y, label, w[0] == "tap!", self.seen_owner)
            if why:
                raise RuntimeError(f"不能點：{why}")
            self.send(lambda: self.dev.tap(x, y, f"整理：{label} {' '.join(w[5:])}"))
            time.sleep(3)
            self.view("after_tap")
        elif w[0] == "drag" and len(w) >= 7:
            x1, y1, x2, y2 = map(float, w[2:6])
            if not drag_ok(self.name, x1, y1, x2, y2):
                raise RuntimeError("不是畫面中間的直向滑動")
            new = self.check(w[1])
            it = small_items(self.name, new["items"])
            why = ("左上角不是自己的帳號名字" if not owner_ok(self.name, new["items"]) else "") or (
                "有確認框" if is_ask(self.name, new) else "") or (
                "主選單不能滑" if C.classify(new["items"]) == "home" else "") or B.refuse(it, x1, to_small(self.name, y1), False)
            if why:
                raise RuntimeError(f"不能滑：{why}")
            self.send(lambda: self.dev.drag((x1, y1), (x2, y2), 500, f"整理：{' '.join(w[6:])}"))
            time.sleep(2)
            self.view("after_drag")
        elif w == ["quit"]:
            self.view("quit")
            it = self.shot["items"]
            if C.classify(it) != "home" or not owner_ok(self.name, it) or asking(small_items(self.name, it)):
                raise RuntimeError("要停在自己帳號的主選單、沒有確認框才能結束")
            D.devlock().care_clear(self.name)
            return True
        else:
            raise RuntimeError("不認得的指令或少了欄位")
        return False


LOG_TAIL: List[str] = []


def waiting(out: str, n: int) -> List[int]:
    """還沒處理的指令編號（n 以後的）。"""
    got = (re.fullmatch(r"cmd_(\d{1,6})\.txt", f) for f in os.listdir(out))
    return sorted(int(m.group(1)) for m in got if m and int(m.group(1)) >= n)


def serve(care: Care, wait: Any = time.sleep) -> None:
    """一次只收一個指令檔：先排好的、執行途中多出來的全部不執行，要看過新截圖再寫下一個。
    讀不到、格式不對、執行失敗都只記下來，不結束、不放鎖。"""
    n = 1
    while True:
        try:
            todo = waiting(care.out, n)
        except OSError as e:
            care.say(f"失敗：讀不到指令資料夾（{e}）")
            wait(5)
            continue
        if not todo:
            wait(0.5)
            continue
        if todo != [n]:
            care.shot, care.token, n = None, "", todo[-1] + 1
            care.say(f"失敗：一次只能放一個、而且要照順序；{todo} 全部不執行。下一個用 cmd_{n}.txt，先 shot")
            continue
        line = "?"
        try:
            with open(os.path.join(care.out, f"cmd_{n}.txt"), encoding="utf-8") as f:
                lines = [x for x in f.read().splitlines() if x.strip()]
            if len(lines) != 1:
                raise RuntimeError("一個指令檔只能有一行")
            line = lines[0].strip()
            care.say(f"指令 {n}：{line}")
            if care.run(line):
                care.say(f"完成 {n}：quit，已清掉整理標記")
                return
            care.say(f"完成 {n}：{line}")
        except Exception as e:
            care.say(f"失敗 {n}：{line}（{type(e).__name__}: {e}）")
        n += 1
        early = waiting(care.out, n)
        if early:                                # 執行途中就寫好的：還沒看過新截圖，不執行，這張截圖也不能再用
            care.shot, care.token, n = None, "", early[-1] + 1
            care.say(f"失敗：執行途中多了 {early}，全部不執行。下一個用 cmd_{n}.txt，先 shot")


def main() -> None:
    name, out = (sys.argv[1:] + ["", ""])[:2]
    if name not in ACCOUNT or not os.path.isdir(out) or os.listdir(out):
        raise SystemExit("用法：fixed_care.py <main16pm|ipad> <全新的空資料夾>")

    def say(m: str) -> None:
        LOG_TAIL.append(m)
        line = f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] [整理] {m}"
        print(line, flush=True)
        with open(os.path.join(GAME_DIR, "fixed_care.log"), "a", encoding="utf-8") as f:
            f.write(line + "\n")

    dl = D.devlock()
    dev = D.open_device(name, say, dl.CARE_TASK)
    try:
        dev.guard_app = True
        say(f"開始：{name}（{ACCOUNT[name]}）" + ("；上次整理沒有正常結束，先 shot 看畫面" if dl.care(name) else ""))
        serve(Care(name, out, dev, say))
    finally:
        try:
            dev.close()
        finally:
            dl.release_device(name)


if __name__ == "__main__":
    main()
