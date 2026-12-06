"""
沒有球號時，用球自己的樣子找球（2026-12-01）。只讀圖，不碰手機。

球上會不會標 1st～4th，是每個帳號自己的遊戲設定（單人也一樣；iPhone 8 的單人截圖裡有的帳號有、有的沒有）。
沒有標的帳號，原本不知道球在哪，只能亂射。這裡的做法：
- 開場時四顆球的橫向位置固定是 OPEN_X（2026-12-01：62 場、四種裝置、兩人和四人房，差距都是 0），由左到右就是第 1～4 顆。
  高度每場不同，用畫面邊緣最密的一段估。記下四顆球下半身的樣子（避開上方的球號）。
- **球停著也有動畫**（2026-12-01 iPhone 8 羅亞實測，連拍 35 張）：上下起伏最多 6 px、光暈會變、有些角色旁邊有齒輪繞著轉。
  同一顆、同一個位置的兩張圖，直接比最低只有 0.14～0.30；在附近 NEAR px 內找最像的地方，最低也有 0.85。
  所以「有沒有動」要在附近找，高度要用 OPEN_N 張的中間值算（繞著轉的東西會被消掉），而且不能算到下面的血條
  （當時第 2 顆的高度在 910～947 之間跳，真正是 918；34 組裡有 1 組剛好通過舊的檢查，會記錯 30 px）。
- 之後每張畫面找最像的地方。2026-12-01 用有球號的 iPhone 7 截圖對答案的結果（370 顆找到 337 顆）是把同一張開場圖給兩次算的，
  **沒有測到動畫，而且幾乎都是同一隊、同一關，不能當成準確率。**
- 兩顆球長得一樣（同一隻角色）時，分不出是哪一顆：**都不用，不猜**。2026-12-01 審查用合成圖證明，
  「沒動的照上次的位置配」在漏看一次之後會把兩顆認反。
"""
import os
import sys
from typing import Any, Dict, List, Optional, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import battle_view as V  # noqa: E402

OPEN_X = (0.199, 0.396, 0.607, 0.8035)
OPEN_Y = (0.600, 0.715)              # 開場時球心的高度範圍（256 顆量到 0.604～0.705）
BALL_H = 104                         # 球圖的高度（寬 750 的像素）
HALF_W, TOP, BOT = 36, -12, 44       # 樣子取球心左右 36、上 12、下 44 px（球號在更上面）
MATCH_MIN = 0.60                     # 低於這個就當作沒看到。看不到球時最高 0.50
PEAK_GAP = 0.08                      # 第二像的地方要差這麼多
TWIN = 0.55                          # 兩顆球的樣子這麼像，就當成同一隻角色
SOLID = 28.0                         # 每顆球分成四格，四顆裡最弱的那格至少要有這麼多邊緣，才算四個位置都有球。
                                     # 2026-12-01 逐張看過：看得到球的開場 30～40；球被白光蓋住的開場 26～27（這時不能記）；
                                     # 不是開場、又沒有球號的最高 19。有球號的另外用球號的位置擋
SEARCH_Y = (0.10, 0.745)
OPEN_N = 5                           # 沒有四個球號時，開場要有這麼多張都一樣才記（中間值才消得掉繞著轉的東西）
NEAR = 16                            # 在上下左右這麼多 px 內找最像的地方
SAME = 0.80                          # 開場每一張都要這麼像，才算同一顆球沒有動（連拍 35 張最低 0.85）
SHIFT = 10                           # 位移超過這麼多 px 就不是動畫（連拍 35 張最大 6）
SURE = 0.85                          # 用球號記樣子時，那個球號要這麼確定
APART = 100                          # 用球號記樣子時，離其他看得到的球至少要這麼多 px（靠太近會記到別顆）
PANEL_GAP = 6                        # panel 比真正的黃線高 7～9 px：記樣子時可以到這裡（開場的球最低 940，下緣 984）
LOOKS = 4                            # 每顆最多記幾種樣子（光暈、特效、被照亮…）
NEW_LOOK = 0.90                      # 和記過的都沒這麼像，才算新的樣子
LIKE = 0.60                          # 同一顆球的不同樣子，對齊後至少要這麼像（2026-12-01 A28：真的最低 0.71；過關插播時記錯的 0.48、0.22）
FAINT = (0.40, 0.40, 0.55)           # 被擋住一部分的球：整顆、四塊裡第 3 像的、第 2 像的，各自至少要這麼像
AGREE = 8                            # 三種找到的地方最多差幾 px
CLEAR = 80 / 750                     # 部分比對找到的地方離別顆球至少要這麼遠（佔畫面寬）。2026-12-01 審查：45 px 時，別顆球的位置
                                     # 只要差 5.7 px，真實反例（離 40 px）就會通過；80 px 用 308 次真圖比，少找到 7 次、找錯 0 次
BG = 12.0                            # 血條以下當成這麼多邊緣（和一般地板差不多）：填 0 會讓靠近血條的球估太高


def _small(a: Any) -> Any:
    """長寬各縮一半（算得快）。"""
    h, w = a.shape[0] // 2 * 2, a.shape[1] // 2 * 2
    return a[:h, :w].astype("float32").reshape(h // 2, 2, w // 2, 2, 3).mean((1, 3))


def _crop(a: Any, x: float, y: float) -> Any:
    x, y = int(round(x)), int(round(y))
    return _small(a[y + TOP:y + BOT, x - HALF_W:x + HALF_W])


def _ncc(p: Any, t: Any) -> float:
    import numpy as np
    p, t = p - p.mean(), t - t.mean()
    return float((p * t).sum() / np.sqrt((p * p).sum() * (t * t).sum() + 1e-6))


def _edges(a: Any) -> Any:
    import numpy as np
    g = a.astype("float32").mean(axis=2)
    gx, gy = np.zeros_like(g), np.zeros_like(g)
    gx[:, 1:-1] = g[:, 2:] - g[:, :-2]
    gy[1:-1] = g[2:] - g[:-2]
    return np.minimum(np.hypot(gx, gy), 75)


def opening_y(a: Any, panel: Optional[int] = None) -> Dict[int, int]:
    """開場時四顆球的中心高度（像素）：每一欄找邊緣最密、上下又比較乾淨的一段。
    panel：下面血條面板的上緣（BADGE_Y − PANEL_UP），以下的邊緣不算。"""
    e = _edges(a)
    if panel:
        e[panel:] = BG
    h, out = a.shape[0], {}
    for n, x in enumerate(OPEN_X, 1):
        X = int(x * a.shape[1])
        p = e[:, X - 42:X + 42].mean(axis=1)
        lo, hi = int(OPEN_Y[0] * h) - BALL_H // 2, int(OPEN_Y[1] * h) - BALL_H // 2 + 12
        # 2026-12-01 用 256 顆有球號的球比過 108 組設定：這組超過 12 px 的最少（3.1%），95% 在 10 px 內
        best = max(range(lo, hi), key=lambda y: p[y:y + BALL_H].mean() - 0.3 * p[y - 26:y - 6].mean()
                   - 0.25 * p[y + BALL_H + 6:y + BALL_H + 20].mean())
        out[n] = best + BALL_H // 2
    return out


def _near(a: Any, t: Any, x: float, y: float) -> Tuple[float, int, int]:
    """在 (x, y) 附近 NEAR px 內找最像樣子 t 的地方：(相似度, 橫向差, 縱向差)。"""
    import numpy as np
    x, y = int(round(x)), int(round(y))
    m = _match(_small(a[y + TOP - NEAR:y + BOT + NEAR, x - HALF_W - NEAR:x + HALF_W + NEAR]), t)
    iy, ix = np.unravel_index(int(m.argmax()), m.shape)
    return float(m[iy, ix]), int(ix) * 2 - NEAR, int(iy) * 2 - NEAR


def solid(a: Any, ys: Dict[int, int]) -> float:
    """四個開場位置裡，最不像有球的那一個有多像（每顆取最弱的四分之一）。"""
    e, low = _edges(a), []
    for n, y in ys.items():
        X = int(OPEN_X[n - 1] * a.shape[1])
        w = e[y - 40:y + 46, X - 36:X + 36]
        low.append(min(float(q.mean()) for q in (w[:43, :36], w[:43, 36:], w[43:, :36], w[43:, 36:])))
    return min(low)


def _match(field: Any, t: Any) -> Any:
    """每個位置和樣子的相似度（三個顏色一起算；左上角對齊）。"""
    import numpy as np
    th, tw = t.shape[:2]
    H, W = field.shape[:2]
    sz, n, t0 = (H + th, W + tw), t.size, t - t.mean()
    box = np.conj(np.fft.rfft2(np.ones((th, tw), dtype="float32"), sz))
    num = s1 = s2 = 0
    for c in range(3):
        F = np.fft.rfft2(field[:, :, c], sz)
        num = num + F * np.conj(np.fft.rfft2(t0[:, :, c], sz))
        s1 = s1 + F * box
        s2 = s2 + np.fft.rfft2(field[:, :, c] ** 2, sz) * box
    inv = lambda X: np.fft.irfft2(X, sz)[:H - th + 1, :W - tw + 1]
    var = np.maximum(inv(s2) - inv(s1) ** 2 / n, 1.0)
    return inv(num) / np.sqrt(var * float((t0 ** 2).sum())) * (var / n > 100)        # 太平的地方不算


def _area(a: Any, x: float, y: float) -> Any:
    """球附近比樣子大一圈的畫面：比對是不是同角色時，球的位置差一點也比得到。"""
    x, y = int(round(x)), int(round(y))
    return _small(a[y - 40:y + 72, max(0, x - 60):x + 60])


def _like(t: Any, areas: List[Any]) -> bool:
    """t 和記過的（附近的畫面）對齊後夠不夠像。"""
    return any(b.shape[0] >= t.shape[0] and b.shape[1] >= t.shape[1] and float(_match(b, t).max()) >= LIKE for b in areas)


def _look(t: Any, b: Any, kind: str, turn: Optional[int] = None) -> Dict[str, Any]:
    """一個樣子：t 樣子、b 附近的畫面、kind 怎麼來的（label 球號、open 沒有球號的開場、old 沒寫來源的舊紀錄、checked 逐張看過）、turns 在哪些回合看過。"""
    return {"t": t, "b": b, "kind": kind, "turns": set() if turn is None else {turn}}


def _groups(ls: List[Any]) -> List[List[Any]]:
    """把像的樣子分成一組一組（兩個方向有一個夠像就算）。"""
    out: List[List[Any]] = []
    for x in ls:
        same = [g for g in out if any(_like(x["t"], [y["b"]]) or _like(y["t"], [x["b"]]) for y in g)]
        out = [g for g in out if not any(g is s for s in same)] + [[y for g in same for y in g] + [x]]
    return out


def _rounds(g: List[Any]) -> int:
    return len(set().union(*(x["turns"] for x in g)))


def _trusted(ls: List[Any], labelled: bool = False) -> List[Any]:
    """這顆球可以用哪些樣子。不相信先記到的，也不比數量（2026-12-01 審查：第一個就錯時會留下錯的、刪掉對的）：
    1. 在兩個不同回合都用球號看過的那一組（或逐張看過的）。有兩組都符合就是衝突，都不用。
    2. 這個帳號沒有球號（labelled＝False）時，開場記到的那一組。有球號的帳號，開場也只算一個回合。
    只在一個回合看過、或不知道怎麼來的舊紀錄都不用（卡面對上只證明是同一隊，不能證明球圖對）。"""
    gs = _groups(ls)
    sure = [g for g in gs if _rounds(g) >= 2 or any(x["kind"] == "checked" for x in g)]
    if sure:
        return sure[0] if len(sure) == 1 else []
    opened = [g for g in gs if any(x["kind"] == "open" for x in g)]
    return opened[0] if len(opened) == 1 and not labelled and not any(x["kind"] == "label" for x in ls) else []


def _fewer(ls: List[Any]) -> List[Any]:
    """不讓樣子一直變多：每一組最多留 LOOKS 個（看過的回合合併到留下的第一個），最多留 4 組（看過最多回合的先留）。"""
    if len(ls) <= LOOKS:
        return ls
    out = []
    for g in sorted(_groups(ls), key=lambda g: (-any(x["kind"] == "checked" for x in g), -_rounds(g)))[:4]:
        g = sorted(g, key=lambda x: -(x["kind"] == "checked"))
        out += [_merged(g)] + g[1:LOOKS]
    return out


def _merged(g: List[Any]) -> Dict[str, Any]:
    """把一組的回合合併到第一筆。上一場沿用的（carried）：turns 裡是上一場的回合，這一場自己看到的在 own。
    合併時上一場的回合只能留在 carried 那筆的 turns 裡，不能混進這一場自己的那筆（不然下一場會沒重新確認就往下傳；第四十九輪審查）。"""
    mine = set().union(*(x["turns"] for x in g if not x.get("carried")), *(set(x.get("own") or ()) for x in g if x.get("carried")))
    if g[0].get("carried"):
        return dict(g[0], turns=set().union(*(x["turns"] for x in g)), own=mine)
    return dict(g[0], turns=mine)


def _parts(field: Any, t: Any) -> Any:
    """把樣子切成四塊各自比對（每塊可以差 2 px），回每個位置四塊的相似度，由小到大排好。"""
    import numpy as np
    h, w = t.shape[:2]
    H, W = field.shape[0] - h + 1, field.shape[1] - w + 1
    ms = []
    for y0, y1, x0, x1 in ((0, h // 2, 0, w // 2), (0, h // 2, w // 2, w), (h // 2, h, 0, w // 2), (h // 2, h, w // 2, w)):
        m = np.pad(_match(field, t[y0:y1, x0:x1])[y0:y0 + H, x0:x0 + W], 1, constant_values=-1)
        ms.append(np.maximum.reduce([m[1 + i:1 + i + H, 1 + j:1 + j + W] for i in (-1, 0, 1) for j in (-1, 0, 1)]))
    return np.sort(np.stack(ms), 0)


def _twins(tpl: Dict[int, List[Any]], area: Dict[int, List[Any]]) -> List[List[int]]:
    """長得一樣的球（分組）：樣子互比，也在每顆球的附近找別顆的樣子（兩個方向都找）。"""
    look = lambda ps, bs: max((float(_match(b, p).max()) for p in ps for b in bs
                               if b.shape[0] >= p.shape[0] and b.shape[1] >= p.shape[1]), default=0.0)
    group = {n: n for n in tpl}
    for i in tpl:
        for j in tpl:
            if i < j and max(max(_ncc(p, q) for p in tpl[i] for q in tpl[j]),
                             look(tpl[i], area[j]), look(tpl[j], area[i])) >= TWIN:
                old, new = group[j], group[i]
                group = {k: (new if g == old else g) for k, g in group.items()}
    gs: Dict[int, List[int]] = {}
    for n, g in group.items():
        gs.setdefault(g, []).append(n)
    return [sorted(v) for v in gs.values() if len(v) > 1]


class Tracker:
    """一場戰鬥一個。learn() 只在剛出擊、還沒有人射過的第 1 關呼叫；learn_labels() 看得到球號時隨時可以記；
    see() 回這張畫面找到的球，四顆都記到了才會找（不然不知道有沒有同角色）。"""

    def __init__(self, panel: Optional[int] = None) -> None:
        self.panel = panel                        # 血條面板上緣（寬 750 的像素）
        self.looks: Dict[int, List[Any]] = {}     # 每顆球看過的所有樣子，包括還不能用的（_look）
        self.tpl: Dict[int, List[Any]] = {}       # 可以用的樣子（_trusted 從 looks 選的）
        self.area: Dict[int, List[Any]] = {}      # 同一時間那顆球附近的畫面（比對同角色用）
        self._lab: Any = None                     # 上一張畫面和看得到的球號位置
        self.twins: List[List[int]] = []          # 長得一樣的球（分組）
        self._open: List[Any] = []                # 開場畫面：[(畫面, 球號)]
        self.labelled = False                     # 看過球號（這個帳號有開球號）：開場記的就不能直接用
        self.why = "還沒看到開場"
        self.miss: Dict[int, Dict[str, int]] = {}  # 看得到球號卻沒記樣子的原因和張數（記到就清掉）：只用來查原因，不影響找球
        self.dropped: set = set()                  # 上一場沿用的樣子和這場的衝突、已經丟掉的格（日誌用）

    def miss_text(self) -> str:
        """還不能用樣子的球，沒記到的原因（最多三種，張數多的先寫）。"""
        out = []
        for n in sorted(self.miss):
            if n in self.tpl or not self.miss[n]:
                continue
            top = sorted(self.miss[n].items(), key=lambda kv: -kv[1])[:3]
            out.append(f"第 {n} 顆沒記到：" + "、".join(f"{k} {v} 張" for k, v in top))
        return "；".join(out)

    def _skip(self, n: int, why: str) -> None:
        d = self.miss.setdefault(n, {})
        d[why] = d.get(why, 0) + 1

    def seen_key(self) -> Any:
        """記了什麼（包括還不能用的、在哪些回合看過）：變了就要存檔。"""
        return self.labelled, tuple(sorted((n, len(ls), sum(len(x["turns"]) for x in ls), len(self.tpl.get(n, []))) for n, ls in self.looks.items()))

    def restart(self) -> None:
        """中斷過：收集到一半的畫面不能和之後的混在一起。已經記好的樣子留著。"""
        self._open, self._lab = [], None

    def use(self, looks: Dict[int, List[Any]], twins: Any = ()) -> None:
        """換成這些樣子，重新算每顆球可以用哪些。twins：以前就知道的同角色。"""
        # 全部算完才一起存：先存樣子、分組時出錯，下一張會當成記好了，同角色的保護就沒了（2026-12-01 審查）
        # 以前分在同一組的不會因為多了樣子就拆開
        looks = {n: _fewer(ls) for n, ls in looks.items()}
        for n, ls in list(looks.items()):         # 上一場沿用的（carried）和這場自己確認的衝突：丟掉沿用的，不能比沒有沿用更差（2026-12-06 第四十七輪審查）
            if any(x.get("carried") for x in ls) and not _trusted(ls, self.labelled):
                mine = [x for x in ls if not x.get("carried")]
                if _trusted(mine, self.labelled):
                    looks[n] = mine
                    self.dropped.add(n)
        good = {n: g[:LOOKS] for n, g in ((n, _trusted(ls, self.labelled)) for n, ls in looks.items()) if g}
        tpl, area = {n: [x["t"] for x in g] for n, g in good.items()}, {n: [x["b"] for x in g] for n, g in good.items()}
        out: List[set] = []
        for g in [set(t) for t in self.twins + [list(t) for t in twins] + _twins(tpl, area)]:
            same = [o for o in out if o & g]
            out = [o for o in out if not o & g] + [g.union(*same)]
        self.looks, self.twins, self.tpl, self.area = looks, sorted(sorted(g) for g in out), tpl, area
        miss = [str(n) for n in range(1, len(OPEN_X) + 1) if not looks.get(n)]
        wait = [str(n) for n in sorted(looks) if looks[n] and n not in tpl]
        self.why = "；".join([f"第 {'、'.join(miss)} 顆的樣子還沒記到"] * bool(miss) + [f"第 {'、'.join(wait)} 顆的樣子還沒在兩個回合確認，或互相衝突"] * bool(wait)) or (
            f"第 {'、'.join(str(n) for g in self.twins for n in g)} 顆是同一隻角色，分不出來" if self.twins else "")

    def learn_labels(self, a: Any, labels: Dict[int, Any], turn: Optional[int] = None) -> bool:
        """看得到球號就知道是哪一顆，所以不用是開場：球號清楚、附近沒有別的球、連續兩張沒動而且樣子一樣，就記那一顆，
        或補上新的樣子。labels：只放樣板找到的球號。有多記就回 True。
        turn：第幾回合。要在兩個不同回合都看過才會拿來找球（_trusted）。沒給就當成已經逐張看過圖（只有測試和人工檢查會這樣用）。
        2026-12-01 15:25 iPhone 7：第 1 發射得太快，開場沒記到；第 4 顆後來躲在 BOSS 血條和第 2 顆後面，球號完全看不到。"""
        h, w = a.shape[:2]
        bottom = self.panel + PANEL_GAP if self.panel else h
        pos = {n: (v[0] * w, v[1] * h) for n, v in labels.items()}
        if labels and not self.labelled:
            self.labelled = True
            self.use(self.looks)                  # 有球號的帳號：之前開場記的不能再直接用
        prev, self._lab = self._lab, (a, pos)
        if not prev or prev[0].shape != a.shape:
            for n in pos:                         # 每回合第一張沒有上一張可以比：張數只有這一類＝出手前看的張數不夠
                if n not in self.tpl:
                    self._skip(n, "這回合第一張")
            return False
        looks, added = {n: [dict(x, turns=set(x["turns"])) for x in ls] for n, ls in self.looks.items()}, False
        for n, (x, y) in pos.items():
            q, ls = prev[1].get(n), looks.get(n, [])
            why = ("球號不夠清楚" if labels[n][2] < SURE else "上一張沒看到球號" if not q else "還在動" if max(abs(q[0] - x), abs(q[1] - y)) > SHIFT
                   else "太靠左右牆" if not HALF_W + NEAR <= x <= w - HALF_W - NEAR else "太靠上面" if y + TOP - NEAR < 0
                   else "太靠下面" if y + BOT > bottom or y + BOT + NEAR > h
                   else "離別顆太近" if any((x - u) ** 2 + (y - v) ** 2 < APART ** 2 for m, (u, v) in pos.items() if m != n) else "")
            if why:
                self._skip(n, why)
                continue
            t = _crop(a, x, y)
            v, dx, dy = _near(prev[0], t, x, y)
            if v < SAME or max(abs(dx), abs(dy)) > SHIFT:
                self._skip(n, f"連續兩張不夠像（{v:.2f}）" if v < SAME else "連續兩張位置對不上")
                continue
            self.miss.pop(n, None)
            same = [k for k in ls if _near(a, k["t"], x, y)[0] >= NEW_LOOK]
            if same:                              # 看過的樣子：記下這一回合也看到了
                for k in same:
                    if turn is not None and turn not in k["turns"]:
                        k["turns"].add(turn)
                        added = True
                    if turn is not None and k.get("carried") and turn not in (k.get("own") or ()):
                        # 上一場沿用的：另外記這一場自己看到的回合，下一場只看這些（第四十八輪審查）。
                        # 回合號常和上一場的撞號（turns 已經有），own 有變也要寫回去（第四十九輪審查）
                        k["own"] = set(k.get("own") or ()) | {turn}
                        added = True
            else:
                looks.setdefault(n, []).append(_look(t, _area(a, x, y), "label" if turn is not None else "checked", turn))
                added = True
        if added:
            self.use(looks)
        return added

    def learn(self, a: Any, labels: Dict[int, Any], turn: int = 0) -> bool:
        """開場連續幾張的四顆球都在同一個地方才記：四個球號都看得到要 2 張，不然要 OPEN_N 張。
        labels：這張看得到的球號 {第幾顆: (x, y, …)}，有的話高度用球號的；球號不在開場位置就不是開場，全部重來。
        turn：第幾回合。有球號時，開場也只算看過這一回合。"""
        import numpy as np
        if len(self.tpl) == len(OPEN_X):
            return True
        h, w = a.shape[:2]
        if any(abs(v[0] - OPEN_X[n - 1]) > 0.012 for n, v in labels.items()):
            self._open, self.why = [], "球已經不在開場位置"
            return False
        if self._open and self._open[-1][0].shape != a.shape:
            self._open = []
        self._open = self._open[-(OPEN_N - 1):] + [(a, labels)]
        need = 2 if all(len(lb) == len(OPEN_X) for _, lb in self._open[-2:]) else OPEN_N
        if len(self._open) < need:
            self.why = f"開場的畫面還不夠（{len(self._open)}／{need} 張）"
            return False
        use = self._open[-need:]
        mid = np.median(np.stack([f for f, _ in use]), axis=0)
        ys: Dict[int, float] = dict(opening_y(mid, self.panel))
        for n in ys:
            got = [lb[n][1] * h for _, lb in use if n in lb]
            if got:
                ys[n] = int(round(float(np.median(got))))
                if max(got) - min(got) > SHIFT:
                    self.why = f"開場的球還在動（第 {n} 顆的球號）"
                    return False
        if min(solid(f, ys) for f, _ in use) < SOLID:
            self.why = "開場的四個位置沒有都看到球"
            return False
        tpl: Dict[int, Any] = {}
        for n, y in ys.items():
            x = OPEN_X[n - 1] * w
            crops = [_crop(f, x, y) for f, _ in use]
            # 每一張都拿來跟其他張比，全部都要像、都沒有移開；樣子留和其他張最像的那一張
            res = [[_near(f, t, x, y) for k, (f, _) in enumerate(use) if k != i] for i, t in enumerate(crops)]
            low = min(r[0] for row in res for r in row)
            move = max(max(abs(r[1]), abs(r[2])) for row in res for r in row)
            if low < SAME or move > SHIFT:
                self.why = f"開場的球還在動（第 {n} 顆：最不像 {low:.2f}、最多移動 {move} px）"
                return False
            tpl[n] = crops[max(range(len(crops)), key=lambda i: sum(r[0] for r in res[i]))]
        # 開場的不一定對（沒有球的位置也可能通過檢查）：有球號的帳號要在別的回合再看到才用（_trusted）
        self.labelled = self.labelled or any(lb for _, lb in use)
        looks = {n: list(ls) for n, ls in self.looks.items()}
        for n, t in tpl.items():
            if not any(k["kind"] == "open" or turn in k["turns"] for k in looks.get(n, []) if _ncc(k["t"], t) >= NEW_LOOK):     # 同一個不重複記
                looks.setdefault(n, []).append(_look(t, _area(a, OPEN_X[n - 1] * w, ys[n]), "label" if self.labelled else "open",
                                                     turn if self.labelled else None))
        self.use(looks)
        self._open = []
        return True

    def see(self, a: Any, labels: Dict[int, Any]) -> Dict[int, Tuple[float, float, float]]:
        """{第幾顆: (球心 x, y, 相似度)}，只找球號看不到、而且沒有同角色的球。labels：這張看得到的球號。"""
        import numpy as np
        h, w = a.shape[:2]
        if len(self.tpl) < len(OPEN_X):
            return {}                            # 有一顆還不知道長什麼樣子：可能和別顆是同角色，不能用樣子認
        want = [n for n in self.tpl if n not in labels and not any(n in g for g in self.twins)]
        if not want:
            return {}
        y0, y1 = int(SEARCH_Y[0] * h) // 2 * 2, int(SEARCH_Y[1] * h) // 2 * 2
        field = _small(a[y0:y1])
        far = lambda p, q: float(np.hypot(p[0] - q[0], (p[1] - q[1]) * h / w))
        found: Dict[int, Tuple[float, float, float]] = {}
        for n in want:
            m, p = np.maximum.reduce([_match(field, t) for t in self.tpl[n]]), []      # 每個地方取最像的那一種樣子
            for _ in range(2):
                iy, ix = np.unravel_index(int(m.argmax()), m.shape)
                p.append((float((ix * 2 + HALF_W) / w), float((iy * 2 + y0 - TOP) / h), float(m[iy, ix])))
                m[max(0, iy - 18):iy + 19, max(0, ix - 18):ix + 19] = -1
            if p[0][2] >= MATCH_MIN and p[0][2] - p[1][2] >= PEAK_GAP:
                found[n] = p[0]
        keep: Dict[int, Tuple[float, float, float]] = {}
        for n, v in sorted(found.items(), key=lambda kv: -kv[1][2]):          # 兩顆配到同一個地方（或有球號的地方）：只留比較像的
            if not any(far(v, u) < 0.04 for u in list(keep.values()) + list(labels.values())):
                keep[n] = v
        return keep

    def faint(self, a: Any, n: int, known: Dict[int, Any]) -> Optional[Tuple[float, float, float]]:
        """第 n 顆被血條、數字或特效擋住一部分：整顆、四塊裡的第 3 像、第 2 像，都指到同一個地方才算。
        known：這張已經找到的其他球，一定要是另外三顆。只看一張還不夠：呼叫端要連續兩張都在同一個地方才能用。
        2026-12-01 21:02 iPhone 7：第 1 顆在最上面，球號被 BOSS 血條蓋住、身體被數字和特效擋住，整顆只有 0.45。
        用四顆都有球號的真實盤面驗證（同一隊）：63 次找對 60、找錯 0；把球蓋掉的 63 張沒有誤認。
        不看旁邊的球時有 1 個真實反例會認錯（見 test_battle_rules），所以另外三顆一定要先找到。
        只要這一顆的樣子可以用就好，不用四顆都確認過：另外三顆的位置已經知道，找到的地方又要離它們 CLEAR 以上，
        就算有一顆是同角色也認不到它（2026-12-02 08:21 iPhone 7：第 1 顆球號被敵人血條蓋住，第 3 顆的樣子只確認過一回合，
        舊的規定要四顆都確認過，連續 40 秒找不到就停了。同兩張畫面放寬後找到 (60, 324～330)，蓋掉第 1 顆就找不到）。"""
        import numpy as np
        if set(known) != set(range(1, len(OPEN_X) + 1)) - {n} or not self.tpl.get(n) or any(n in g for g in self.twins):
            return None
        mine = list(zip(self.tpl[n], self.area.get(n, [])))
        for m in set(range(1, len(OPEN_X) + 1)) - {n}:
            ls = self.looks.get(m) or []
            if not ls:
                return None                       # 不知道這顆長什麼樣子：可能和第 n 顆是同角色
            if any(_like(x["t"], [b]) or _like(t, [x["b"]]) for t, b in mine for x in ls):
                return None                       # 和只確認過一回合的樣子也比：像就可能是同角色（2026-12-02 第十八輪審查）
        h, w = a.shape[:2]
        y0, y1 = int(SEARCH_Y[0] * h) // 2 * 2, int(SEARCH_Y[1] * h) // 2 * 2
        field = _small(a[y0:y1])
        ps = [_parts(field, t) for t in self.tpl[n]]
        tops = []
        for m, low in zip((np.maximum.reduce([_match(field, t) for t in self.tpl[n]]), np.maximum.reduce([p[1] for p in ps]),
                           np.maximum.reduce([p[2] for p in ps])), FAINT):
            iy, ix = np.unravel_index(int(m.argmax()), m.shape)
            if m[iy, ix] < low:
                return None
            tops.append((int(ix) * 2 + HALF_W, int(iy) * 2 + y0 - TOP, float(m[iy, ix])))
        if max(float(np.hypot(p[0] - q[0], p[1] - q[1])) for p in tops for q in tops) > AGREE:
            return None
        x, y, v = tops[0][0] / w, tops[0][1] / h, tops[0][2]
        if any(float(np.hypot(u[0] - x, (u[1] - y) * h / w)) < CLEAR for u in known.values()):
            return None                           # 太靠近別顆球：可能認到那一顆
        return x, y, v
