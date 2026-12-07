"""
敵人的攻擊倒數（2026-12-07）：看盤面上敵人旁邊的小數字，寫進 targets 的 e["cd"]／e["urgent"]。只讀圖，不碰手機。

用法：attach_countdowns(a, targets)。a 是 view.load() 的盤面（寬 750、int16、RGB），targets 是 view.targets() 的結果；
就地寫入每隻敵人的 cd（Optional[int]，認不出是 None）、cds（看到的全部倒數，小到大）、urgent（cd == 1），回傳同一個 list。
任何例外都吞掉（cd=None、urgent=False），絕不讓戰鬥迴圈當掉。

**顏色就是答案的一半**（量測：.debug_captures/shots/iphone7、iphone8 的出手前截圖 *_before.jpg，2026-12-03～06，160 張；
各門檻的極值檔名寫在 GATE、CYAN_AR 旁邊）：
- 紅字＝1（下回合行動）：粗體的「1」，高 30～37 px（寬 750）、寬高比 0.12～0.39，紅色填色、外面一圈黑框。222 個全部是 1。
- 黃字＝2：高 30～31、寬高比 0.68～0.77。385 個全部是 2。
- 青字＝3 以上（3～9；兩位數 10、11 是兩個青色數字並排）：高 24～26（同一種圓體字），沒有青色的 2；
  青色的 0、1 只當兩位數的一部分出現（逐張看過裁圖），單獨的青色 0、1 不算。
所以紅字一定要長得像「1」、黃字一定要像「2」、青字一定要像 3～9（或並排成 10～19），對不上就當沒看到。

**不是倒數、刻意排除的**：
- 地雷／齒輪機關身上的青色小數字（.debug_captures/shots/iphone7/20261204-090748_005_before.jpg，高 16～17 px）：高度門檻擋掉。
- 球上的 1st～4th、血條、HP 與傷害數字（白字紅框）、連擊數「NHits」：顏色或形狀或黑框對不上（tools/test_countdown.py 有負樣本）。
- 落在任何敵人範圍以外的數字（例如 ONNX 沒找到的 BOSS、血條被球蓋住的小怪的倒數）：丟掉，不硬塞給最近的敵人。

**已知限制**（認不出時是 None，不會亂猜；但「看得到的取最小」有下面的例外）：
- 倒數被擋住大半（樣板分數 < 門檻）就看不到：這隻怪如果另外還有看得到的較大倒數，cd 會是那個較大的值，urgent=False。
- 兩位數的「1」整個被擋住時，「13」會讀成 3。
- 血條沒找到的小怪（被球蓋住）沒有 cd；相鄰敵人的數字靠距離分，貼在別隻旁邊的數字可能分錯（BOSS 範圍見 BOSS_R_K）。
- 只驗證過 iPhone 7／8（750x1334）。iPad、main16pm 的遊戲畫面縮放到寬 750 後字的大小可能不同，沒有戰鬥中的樣本，高度門檻可能擋掉。
"""
from typing import Any, Dict, List, Optional, Tuple

# 找數字的 y 範圍（畫面高的比例）。上緣比 view.FIELD_Y 的 0.12 高：最上排敵人的倒數會超出戰場，中心在 0.102～0.112
# （.debug_captures/shots 全部 590 張出手前截圖掃 0.04～0.125：12 個全是真的倒數，例如 iphone8/20261205-235920_002_before.jpg
# 的 2、20261206-002351_001_before.jpg 的紅 1；BOSS 紫色血條、「BOSS」字樣沒有誤認）。下緣 0.74：同一批掃 0.70～0.80，
# 0.766 有操作面板上的紅「1」（不是敵人），戰場裡最低的倒數中心在 0.712。
FIELD_Y = (0.08, 0.74)

# ---------- 顏色 ----------
# 像素量測（寬 750）：.debug_captures/shots/iphone8/20261206-054901_001_before.jpg
# - 青色「5」(252,323)：填色 (115,245,245)、邊緣 (90,208,208)；黃色「2」(240,226)：填色 (255,255,85)～(228,235,70)；
# - 紅色「1」(431,472)：填色 (181,39,25)、內側陰影 (124,26,15)、外框 (42,1,7)～(27,5,4)。
# 門檻取包含填色、不含邊緣陰影（陰影算進黑框）。


def _mask(p: Any, color: str) -> Any:
    r, g, b = p[..., 0], p[..., 1], p[..., 2]
    if color == "red":
        return (r > 150) & (g < 80) & (b < 80) & (r - g > 100)
    if color == "yel":
        return (r > 200) & (g > 200) & (b < 140)
    return (g > 180) & (b > 180) & (r < 170) & (abs(g - b) < 50)


def _masks(p: Any) -> Dict[str, Any]:
    return {c: _mask(p, c) for c in ("red", "yel", "cya")}


def _dark(p: Any) -> Any:
    """黑框：最亮的通道 < 100，或是紅字的暗紅陰影（R-G > 60、R < 160、B < 60；同上 054901_001 的 (124,26,15)）。"""
    r, g, b = p[..., 0], p[..., 1], p[..., 2]
    return (p.max(axis=2) < 100) | ((r - g > 60) & (r < 160) & (b < 60))


# ---------- 每種顏色的形狀門檻 ----------
# h：外接框高（px，寬 750）；ar：寬／高；ring：填色外 3 px 一圈裡黑框的比例；s：和樣板的相關係數；gap：和第二像的樣板差多少。
# 量測：.debug_captures/shots/ 的 160 張出手前截圖（iphone7、iphone8，2026-12-03～06），認出來的字的極值（檔名在 shots/ 下，(x, y) 是外接框左上角）：
# - 紅 1（222 個）：h 30（iphone8/20261206-022834_005_before.jpg (418,850)）～37（iphone8/20261204-084049_002_before.jpg (710,880)）；
#   ar 0.12（同 022834_005 (703,851)）～0.39（iphone7/20261204-090748_005_before.jpg (148,260)）；ring 最低 0.88（同 090748_005 (148,260)）。
# - 黃 2（385 個）：h 30（iphone7/20261203-234611_008_before.jpg (299,848)）～31；ar 0.68（iphone7/20261204-083320_009_before.jpg (147,273)）～
#   0.77（iphone8/20261205-180102_007_before.jpg (228,291)）；ring 最低 0.59（iphone8/20261205-235920_006_before.jpg (311,496)）。
# - 青字（0～9，476 個）：h 24～26；ring 最低 0.53（iphone8/20261206-005600_008_before.jpg (255,417) 的 7）。各數字的 ar 見 CYAN_AR。
# - 青色 h 16～17 的是齒輪機關的數字（iphone7/20261204-090748_011／012／015），h 下限 21 擋掉。
# 樣板分數門檻：
# - 紅 0.60：被盾牌、血條擋住一部分的真 1 掉到 0.63～0.75（iphone8/20261206-060723_007_before.jpg (271,548) 0.75、
#   iphone7/20261204-090748_012_before.jpg (224,765) 0.63）；看過的非數字紅色塊（紅龍身體等）最高 0.43。
#   590 張出手前截圖＋fixtures＋334 張 hitbox 裁圖裡 0.60～0.75 之間的 11 個紅 1 逐張看過都是真的。
# - 黃 0.70：被圖示擋住一部分的真 2 是 0.72～0.83（iphone8/20261205-200702_001_before.jpg (434,361) 0.79）；ar 合格的非數字最高 0.36
#   （iphone8/20261205-233906_006_before.jpg）；0.79 的黃色細條（20261205-195851_002 等，寬 5～8 px）被 ar 擋掉。同上 0.70～0.85 的 12 個 2 都是真的。
# - 青 0.80、和第二像差 0.10：真的數字幾乎都 >= 0.88；非數字最高 0.44；ar 合格又不是齒輪的最高 0.78（iphone8/20261206-003243_001_before.jpg
#   (449,151)，被戰場上緣切掉一半的 4）。
GATE = {
    "red": dict(h=(28, 42), ar=(0.10, 0.45), ring=0.70, s=0.60),
    "yel": dict(h=(26, 36), ar=(0.60, 0.85), ring=0.50, s=0.70),
    "cya": dict(h=(21, 31), ar=(0.25, 0.95), ring=0.45, s=0.80, gap=0.10),
}
# 青字每個數字的寬高比，同上 160 張（極值的檔名：0 0.73～0.80 iphone8/20261204-084404_004、20261206-055734_009；1 0.32～0.38 iphone8/20261204-084404_006、
# 084404_004；3 0.69～0.76 iphone7/20261204-084754_001、20261203-234611_008；4 0.79～0.88 iphone8/20261206-061044_004、iphone7/20261204-083320_009；
# 5 0.64～0.75 iphone8/20261206-023224_003、20261205-235920_008；6 0.69～0.76 iphone7/20261204-085533_010、20261203-234611_008；
# 7 0.72～0.76 iphone8/20261204-083028_007、iphone7/20261204-090748_012；8 0.73～0.76 iphone7/20261204-090204_004、090204_019；
# 9 0.69～0.76 iphone8/20261204-084049_003、20261204-084404_008），各放寬約 0.06。
CYAN_AR = {"0": (0.67, 0.86), "1": (0.26, 0.53), "3": (0.63, 0.82), "4": (0.73, 0.94), "5": (0.58, 0.81),
           "6": (0.63, 0.87), "7": (0.66, 0.82), "8": (0.67, 0.82), "9": (0.63, 0.82)}
TW, TH = 12, 16                 # 樣板大小（外接框縮放到 12x16）

# ---------- 樣板 ----------
# 每個樣板是幾個真實數字的填色遮罩（外接框縮到 12x16 再平均），量化成 0～9。來源（檔名在 .debug_captures/shots/ 下，
# (x, y) 是 750 寬裡外接框的左上角）；tools/test_countdown.py 會照這張表重算一次，和這裡的內容對得上才算過。
TEMPLATE_SRC: Dict[str, List[Tuple[str, int, int]]] = {
    "0": [("iphone8/20261206-055419_007_before.jpg", 245, 645), ("iphone8/20261205-175730_007_before.jpg", 450, 434),
          ("iphone8/20261206-025033_001_before.jpg", 477, 440), ("iphone8/20261204-084404_004_before.jpg", 345, 428),
          ("iphone8/20261206-055734_009_before.jpg", 362, 546), ("iphone8/20261205-233906_006_before.jpg", 345, 382),
          ("iphone8/20261206-024633_001_before.jpg", 390, 612)],
    "1": [("iphone8/20261205-235920_008_before.jpg", 226, 646), ("iphone8/20261206-001931_006_before.jpg", 443, 728),
          ("iphone8/20261205-175730_007_before.jpg", 428, 435), ("iphone8/20261206-055419_007_before.jpg", 223, 646),
          ("iphone8/20261205-191824_005_before.jpg", 279, 370), ("iphone8/20261206-055734_009_before.jpg", 340, 546),
          ("iphone8/20261206-025033_001_before.jpg", 455, 441), ("iphone8/20261204-084404_006_before.jpg", 349, 781)],
    "3": [("iphone8/20261206-053907_005_before.jpg", 170, 305), ("iphone8/20261206-002351_005_before.jpg", 211, 741),
          ("iphone8/20261206-055734_006_before.jpg", 709, 557), ("iphone8/20261205-205714_008_before.jpg", 427, 557),
          ("iphone8/20261205-234340_007_before.jpg", 510, 346), ("iphone8/20261206-055419_007_before.jpg", 222, 217),
          ("iphone8/20261205-153429_002_before.jpg", 252, 428), ("iphone8/20261206-061412_003_before.jpg", 270, 537)],
    "4": [("iphone8/20261204-084049_002_before.jpg", 637, 886), ("iphone8/20261206-061412_003_before.jpg", 606, 164),
          ("iphone7/20261204-090204_018_before.jpg", 262, 710), ("iphone8/20261206-003243_001_before.jpg", 602, 710),
          ("iphone8/20261205-173155_005_before.jpg", 627, 328), ("iphone8/20261205-153429_006_before.jpg", 309, 874),
          ("iphone8/20261206-055734_006_before.jpg", 596, 452), ("iphone8/20261205-205714_006_before.jpg", 531, 593)],
    "5": [("iphone8/20261206-060124_002_before.jpg", 217, 218), ("iphone8/20261205-235920_002_before.jpg", 299, 558),
          ("iphone8/20261205-174038_003_before.jpg", 346, 722), ("iphone8/20261206-054521_005_before.jpg", 354, 817),
          ("iphone7/20261204-083320_021_before.jpg", 381, 429), ("iphone8/20261205-205335_005_before.jpg", 627, 218),
          ("iphone8/20261206-061412_002_before.jpg", 346, 409), ("iphone8/20261205-173600_004_before.jpg", 264, 429)],
    "6": [("iphone8/20261204-083028_012_before.jpg", 444, 323), ("iphone8/20261205-180102_007_before.jpg", 253, 417),
          ("iphone8/20261206-025033_001_before.jpg", 622, 464), ("iphone7/20261204-085533_020_before.jpg", 239, 335),
          ("iphone8/20261206-055419_007_before.jpg", 227, 464), ("iphone7/20261204-084754_005_before.jpg", 204, 487),
          ("iphone8/20261206-024633_001_before.jpg", 284, 479), ("iphone8/20261205-173600_001_before.jpg", 403, 393)],
    "7": [("iphone8/20261206-053200_007_before.jpg", 452, 394), ("iphone8/20261206-060723_007_before.jpg", 534, 394),
          ("iphone8/20261205-153429_002_before.jpg", 405, 546), ("iphone8/20261205-211249_001_before.jpg", 241, 757),
          ("iphone8/20261205-153121_006_before.jpg", 534, 347), ("iphone8/20261206-005600_008_before.jpg", 255, 417),
          ("iphone7/20261204-083320_009_before.jpg", 288, 452), ("iphone8/20261206-022834_005_before.jpg", 399, 335)],
    "8": [("iphone8/20261205-224812_001_before.jpg", 240, 792), ("iphone7/20261204-090204_019_before.jpg", 445, 323),
          ("iphone7/20261204-090748_019_before.jpg", 310, 452), ("iphone8/20261206-001038_007_before.jpg", 369, 253)],
    "9": [("iphone8/20261205-175404_005_before.jpg", 252, 710), ("iphone8/20261206-004909_006_before.jpg", 252, 710),
          ("iphone8/20261206-001038_004_before.jpg", 540, 499), ("iphone8/20261204-084049_005_before.jpg", 276, 628),
          ("iphone8/20261204-084404_008_before.jpg", 358, 780)],
    "2": [("iphone7/20261204-085533_015_before.jpg", 416, 918), ("iphone8/20261205-211452_005_before.jpg", 246, 320),
          ("iphone8/20261206-001644_002_before.jpg", 662, 660), ("iphone8/20261205-235332_002_before.jpg", 287, 660),
          ("iphone8/20261206-054521_003_before.jpg", 410, 656), ("iphone8/20261205-173155_003_before.jpg", 89, 504),
          ("iphone8/20261205-235920_003_before.jpg", 246, 191), ("iphone8/20261205-152112_002_before.jpg", 369, 320)],
    "r1": [("iphone8/20261206-004909_003_before.jpg", 452, 271), ("iphone8/20261206-061412_004_before.jpg", 76, 174),
          ("iphone8/20261206-001038_004_before.jpg", 423, 611), ("iphone7/20261204-083320_021_before.jpg", 335, 365),
          ("iphone8/20261206-060124_007_before.jpg", 313, 248), ("iphone8/20261205-201012_001_before.jpg", 395, 248),
          ("iphone8/20261204-083028_012_before.jpg", 295, 494), ("iphone8/20261205-234959_004_before.jpg", 322, 756)],
}
_TPL: Dict[str, str] = {
    "0": ("001479974100015997789720059731136971289400002893497100000596795000000498894000000289894000000289"
          "994000000289894000000389794000000498596000000596288300002883159831027971016987789720000368974100"),
    "1": ("889999999998578888999999011112479999000000059999000000059999000000059999000000059999000000059999"
          "000000059999000000059999000000059999000000059999000000059999000000059999000000059999000000048999"),
    "3": ("001489984100037997789720289630036982166100002993000000002993000000004983000022248840000299999400"
          "000156689520000000024983000000000697000000000699664000000698698400005995279977779961013699984310"),
    "4": ("000000168300000000599600000003899600000028889600000178369600000595069600004971059500028820059500"
          "168300069600596100069600998777789876899999999997122222279721000000059600000000069600000000058400"),
    "5": ("399999999993399888888872497111111110897000000000996000000000996236752000999888899620998631258982"
          "883000003894110000000699000000000599000000000698772000002894998311127982389888889740024799984100"),
    "6": ("000379997300015987468850049831014883179300000221397100000000494002321000795268997510998886678961"
          "999620003894898200000598596000000499496000000499288200000597059620014993026986679951001589988410"),
    "7": ("899999999998888888888999111111114995000000005961000000038820000000179400000000497100000001794000"
          "000005981000000017940000000039930000000059710000000189600000000498200000000698100000000697100000"),
    "8": ("013699996300059863479840389400015970498200002982497100002882289300005971038865568830005999999400"
          "037887789730388411115982895000000697983000000599994000000598797210013896389875578971027999999520"),
    "9": ("003699985200059874589720389410026961695000001782983000000594982000000597794000001798498200015998"
          "169865578898015899975598000222210495000000000594022000001782288310016950169876689710014999994100"),
    "2": ("001489974200027986589840279521015982597000000795252000000795000000001894000000017961000000379610"
          "000025983100000289730000003895100000038940000000179400000000499300000000799755555555899999999999"),
    "r1": ("699999999996477778899999000001269999000000049998000000049999000000049999000000049999000000049999"
          "000000049999000000049999000000049999000000049999000000049999000000049999000000059999000000049998"),
}
_tpl_cache: Dict[str, Any] = {}


def _templates() -> Dict[str, Any]:
    import numpy as np
    if not _tpl_cache:
        for d, s in _TPL.items():
            t = np.array([int(c) for c in s], dtype=np.float32).reshape(TH, TW) / 9.0
            t = t - t.mean()
            _tpl_cache[d] = t / (np.sqrt((t * t).sum()) + 1e-9)
    return _tpl_cache


def _norm(sub: Any) -> Any:
    """填色遮罩（只含這個字的外接框）→ 12x16 的 0～1 陣列。"""
    import numpy as np
    from PIL import Image
    im = Image.fromarray((sub * 255).astype("uint8")).resize((TW, TH), Image.BILINEAR)
    return np.asarray(im, dtype=np.float32) / 255.0


def _scores(v: Any, keys: Any) -> List[Tuple[float, str]]:
    import numpy as np
    T = _templates()
    v = v - v.mean()
    nv = float(np.sqrt((v * v).sum()))
    if nv < 1e-6:
        return [(0.0, k) for k in keys]
    return sorted(((float((v * T[k]).sum()) / nv, k) for k in keys if k in T), reverse=True)


# ---------- 連通區塊（純 numpy：每列的連續段＋上下列重疊的段合併） ----------
def _label(m: Any) -> Any:
    """m：bool 陣列 → (x0, y0, x1, y1, 像素數, 每段的區塊編號, 段的列, 段起點, 段終點)；x1、y1 不含。8 連通。沒有就回 None。"""
    import numpy as np
    H, W = m.shape
    K = W + 2
    p = np.zeros((H, K), np.int8)
    p[:, 1:-1] = m
    d = np.diff(p, axis=1)
    rr, cc = np.nonzero(d)                              # 每一段先 +1（起點）後 -1（終點），列優先順序交錯出現
    rs, ss, es = rr[0::2], cc[0::2], cc[1::2]
    n = len(ss)
    if not n:
        return None
    ks, ke = rs * K + ss, rs * K + es
    lo = np.searchsorted(ke, ks - K, side="left")       # 上一列裡和這段（含斜角）碰得到的段：[lo, hi)
    hi = np.searchsorted(ks, ke - K, side="right")
    cnt = np.maximum(hi - lo, 0)
    tot = int(cnt.sum())
    par = list(range(n))
    if tot:
        ii = np.repeat(np.arange(n), cnt)
        jj = lo[ii] + (np.arange(tot) - np.repeat(np.cumsum(cnt) - cnt, cnt))
        for i, j in zip(ii.tolist(), jj.tolist()):
            while par[i] != i:
                par[i] = par[par[i]]
                i = par[i]
            while par[j] != j:
                par[j] = par[par[j]]
                j = par[j]
            if i != j:
                if i < j:
                    par[j] = i
                else:
                    par[i] = j
    root = np.array(par)
    while True:
        r2 = root[root]
        if (r2 == root).all():
            break
        root = r2
    u, inv = np.unique(root, return_inverse=True)
    k = len(u)
    x0 = np.full(k, 1 << 30)
    np.minimum.at(x0, inv, ss)
    x1 = np.zeros(k, dtype=np.int64)
    np.maximum.at(x1, inv, es)
    y0 = np.full(k, 1 << 30)
    np.minimum.at(y0, inv, rs)
    y1 = np.zeros(k, dtype=np.int64)
    np.maximum.at(y1, inv, rs)
    npx = np.bincount(inv, weights=es - ss).astype(np.int64)
    return x0, y0, x1, y1 + 1, npx, inv, rs, ss, es


def _glyph(A: Any, color: str, bx0: int, by0: int, bx1: int, by1: int) -> Optional[Dict[str, Any]]:
    """全解析度裡、(bx0, by0)～(bx1, by1) 附近這個顏色最大的一塊 → {x, y, w, h, n, ring, v}（座標是 A 裡的像素）。"""
    import numpy as np
    H, W = A.shape[:2]
    X0, Y0 = max(0, bx0 - 4), max(0, by0 - 4)
    X1, Y1 = min(W, bx1 + 4), min(H, by1 + 4)
    if X1 - X0 < 3 or Y1 - Y0 < 3:
        return None
    p = A[Y0:Y1, X0:X1]
    m = _mask(p, color)
    L = _label(m)
    if L is None:
        return None
    x0, y0, x1, y1, npx, inv, rs, ss, es = L
    i = int(np.argmax(npx))
    sub = np.zeros(m.shape, bool)
    for r_, s_, e_ in zip(rs[inv == i].tolist(), ss[inv == i].tolist(), es[inv == i].tolist()):
        sub[r_, s_:e_] = True
    gx0, gy0, gx1, gy1 = int(x0[i]), int(y0[i]), int(x1[i]), int(y1[i])
    # 黑框：外接框外擴 3 px，填色往外 3 px 的一圈裡有多少是黑的
    d = 3
    cx0, cy0 = max(0, gx0 - d), max(0, gy0 - d)
    cx1, cy1 = min(m.shape[1], gx1 + d), min(m.shape[0], gy1 + d)
    s0 = sub[cy0:cy1, cx0:cx1]
    dil = s0.copy()
    for k in range(1, d + 1):
        dil[k:, :] |= s0[:-k, :]
        dil[:-k, :] |= s0[k:, :]
    dl2 = dil.copy()
    for k in range(1, d + 1):
        dl2[:, k:] |= dil[:, :-k]
        dl2[:, :-k] |= dil[:, k:]
    ring = dl2 & ~s0
    if not ring.any():
        return None
    rd = float(_dark(p[cy0:cy1, cx0:cx1])[ring].mean())
    return {"x": X0 + gx0, "y": Y0 + gy0, "w": gx1 - gx0, "h": gy1 - gy0, "n": int(npx[i]), "ring": rd,
            "v": _norm(sub[gy0:gy1, gx0:gx1]), "color": color}


def _classify(g: Dict[str, Any]) -> Optional[str]:
    """一個字 → "1"（紅）、"2"（黃）、"0"～"9"（青；0、1 只在兩位數裡才算），對不上回 None。"""
    c = g["color"]
    G = GATE[c]
    h, ar = g["h"], g["w"] / max(1, g["h"])
    if not (G["h"][0] <= h <= G["h"][1] and G["ar"][0] <= ar <= G["ar"][1] and g["ring"] >= G["ring"]):
        return None
    if c == "red":
        s = _scores(g["v"], ["r1"])
        return "1" if s and s[0][0] >= G["s"] else None
    if c == "yel":
        s = _scores(g["v"], ["2"])
        return "2" if s and s[0][0] >= G["s"] else None
    s = _scores(g["v"], list(CYAN_AR))
    if len(s) < 2 or s[0][0] < G["s"] or s[0][0] - s[1][0] < G["gap"]:
        return None
    d = s[0][1]
    lo, hi = CYAN_AR[d]
    return d if lo <= ar <= hi else None


def glyphs(a: Any, field: Tuple[float, float] = FIELD_Y) -> List[Dict[str, Any]]:
    """整個戰場的倒數候選字：[{x, y, w, h, color, digit, ...}]，座標是 a 的像素（寬 750 的比例尺）。digit=None 是長得像但認不出的。
    field：看哪一段 y（高的比例）；整張是 (0, 1)（例如測試用的 300x300 裁圖）。"""
    h = a.shape[0]
    fy0, fy1 = int(field[0] * h), int(field[1] * h)
    A = a[fy0:fy1]
    S = A[::2, ::2]                       # 先在半解析度找候選（快 4 倍），再回全解析度量
    out: List[Dict[str, Any]] = []
    for color, m in _masks(S).items():
        L = _label(m)
        if L is None:
            continue
        x0, y0, x1, y1, npx = L[:5]
        hh, ww = y1 - y0, x1 - x0
        lo, hi = GATE[color]["h"]
        keep = (hh * 2 >= lo - 3) & (hh * 2 <= hi + 3) & (ww <= hh * 1.2) & (npx >= 6)
        for i in keep.nonzero()[0].tolist():
            g = _glyph(A, color, int(x0[i]) * 2, int(y0[i]) * 2, int(x1[i]) * 2, int(y1[i]) * 2)
            if g is None:
                continue
            g["y"] += fy0
            g["digit"] = _classify(g)
            out.append(g)
    # 半解析度的兩塊可能指到同一個字：外接框一樣的只留一個
    uniq: Dict[Tuple[str, int, int, int, int], Dict[str, Any]] = {}
    for g in out:
        uniq.setdefault((g["color"], g["x"], g["y"], g["w"], g["h"]), g)
    return list(uniq.values())


def numbers(gs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """候選字 → 倒數：[{cd, color, cx, cy, h}]（cx、cy 是數字中心的像素）。
    青字左右相鄰、同高、同一條基線的接成兩位數；旁邊緊貼著一個同色同高、認不出的塊（可能是被擋住的另一位）就整個不算。
    兩位數只收 10～19：590 張出手前截圖＋smart_1207 裡並排的青字 83 組全是 10 或 11（例如 smart_1207/195621_007 (243,581) 的 11），
    第一位不是 1 的（可能是兩個倒數剛好並排）當成看不懂。
    並排的量法（同一批 83 組）：外接框間距 14～15 px（青色「1」只有中間一條，所以看起來很寬）、高差 <= 2、底線差 <= 1；
    門檻放成間距 -2～0.8×高（約 20 px）、高差 <= 3、底線差 <= 4。"""
    out: List[Dict[str, Any]] = []
    for g in gs:
        if g["color"] != "cya" and g["digit"]:
            out.append({"cd": int(g["digit"]), "color": g["color"], "cx": g["x"] + g["w"] / 2, "cy": g["y"] + g["h"] / 2, "h": g["h"]})
    cy = sorted((g for g in gs if g["color"] == "cya" and GATE["cya"]["h"][0] - 3 <= g["h"] <= GATE["cya"]["h"][1] + 3),
                key=lambda g: g["x"])

    def adj(l: Dict[str, Any], r: Dict[str, Any]) -> bool:
        gap = r["x"] - (l["x"] + l["w"])
        return (-2 <= gap <= 0.8 * max(l["h"], r["h"]) and abs(l["h"] - r["h"]) <= 3
                and abs((l["y"] + l["h"]) - (r["y"] + r["h"])) <= 4)

    used = set()
    for i, g in enumerate(cy):
        if i in used:
            continue
        grp = [i]
        while True:
            j = next((k for k in range(len(cy)) if k not in grp and adj(cy[grp[-1]], cy[k])), None)
            if j is None:
                break
            grp.append(j)
        # 往左也接（從中間開始的時候）
        while True:
            j = next((k for k in range(len(cy)) if k not in grp and adj(cy[k], cy[grp[0]])), None)
            if j is None:
                break
            grp.insert(0, j)
        used.update(grp)
        ds = [cy[k]["digit"] for k in grp]
        if any(d is None for d in ds) or len(ds) > 2:
            continue
        s = "".join(ds)
        if (len(s) == 1 and s in "01") or (len(s) == 2 and s[0] != "1"):
            continue
        G = [cy[k] for k in grp]
        x0, x1 = min(q["x"] for q in G), max(q["x"] + q["w"] for q in G)
        y0, y1 = min(q["y"] for q in G), max(q["y"] + q["h"] for q in G)
        out.append({"cd": int(s), "color": "cya", "cx": (x0 + x1) / 2, "cy": (y0 + y1) / 2, "h": y1 - y0})
    return out


# ---------- 數字屬於哪隻敵人 ----------
# 小怪：以血條中心為原點（px，寬 750），倒數數字中心的範圍。k＝體型倍數（view.enemies_in 的 n/46，從 r 換回來）。
# 量測：上述 160 張出手前截圖裡畫面上方沒有 BOSS 血條（view.top_bar）的盤面，最近的血條明確（第二近的遠 1.6 倍以上）的 285 個倒數，
# 除以 k 之後：dx 1～99 百分位 -82～+76（極值 -84～+128）、dy -156～-6（極值 -221～-2）。範圍取比 1～99 百分位寬一些。
# tools/test_countdown.py 的正解裡最偏的：smart_1207/200037_002 左上的 3（dx -93、dy -91）、200037_006 的紅 1（dx +85、dy -100）。
# 歸屬：所有範圍包含這個數字的敵人裡，取「到預期中心的距離／尺度」最小的那隻；沒有任何範圍包含就丟掉（不硬塞給最近的）。
# 預期中心 (0, -70)：dy 約等於身體中心（view.BODY_DY＝74）；dx 取 0，因為上面 285 個分成左上（dx 約 -75）和右側（dx 約 +60）兩群。
# 尺度 100：同一批到 (0, -70) 的距離中位 71、90 百分位 84、99 百分位 115（除以 k），所以自己的數字通常落在 0.7～0.85。
MOB_BOX = (-115, 105, -185, 15)            # dx0, dx1, dy0, dy1（乘以 k）
MOB_CENTER = (0, -70)                      # 預期中心（乘以 k）
MOB_SCALE = 100.0                          # 距離尺度（乘以 k）
# BOSS 框（ONNX box）往外放多少 px。依據：.debug_captures/shots/iphone8/20261206-054901_001_before.jpg 烤豬的紅 1 在盤子下面，
# 中心比框下緣低 15 px；tools/fixtures/smart_1207 的 BOSS 倒數都在框內。
BOSS_PAD = 30
# 只有 x、y、r 的 BOSS（手做樣板，沒有 box）：範圍是中心 ± BOSS_R_K × r（最少 BOSS_R_MIN px）。依據：tools/fixtures/board/kemono_boss1～3.jpg
# （r=120 px）、terrain/roa_left／top／bottom.jpg（r=105 px）上 BOSS 自己的倒數，|dx|、|dy| 最大是 r 的 1.25 倍（kemono_boss2 的 3：+150）。
# 範圍大小也是和小怪搶數字時的距離尺度：取 1.35 時 kemono_boss3 BOSS 右邊的紅 1（dx +131、dy -60）會被旁邊兔子搶走，1.6 六張都分對。
BOSS_R_K = 1.6
BOSS_R_MIN = 90                            # 保險用（r 壞掉時）；引用的 BOSS 都是 1.6r＝168～192 px，碰不到
# ONNX 框的距離尺度＝(框寬＋框高)／4（約等於框的平均半徑），最少 BOSS_BOX_MIN px（保險用；正解裡的 ONNX 框都在 100 px 以上）。
BOSS_BOX_MIN = 60.0


def _region(e: Dict[str, Any], W: int, H: int) -> Optional[Tuple[float, float, float, float, float, float, float]]:
    """敵人 → (x0, x1, y0, y1, 中心 x, 中心 y, 尺度)，像素。"""
    if "bar_x" in e and "bar_y" in e:
        bx, by = float(e["bar_x"]) * W, float(e["bar_y"]) * H
        k = max(1.0, float(e.get("r", 55.0 / 750)) * W / 55.0)
        dx0, dx1, dy0, dy1 = MOB_BOX
        return (bx + dx0 * k, bx + dx1 * k, by + dy0 * k, by + dy1 * k,
                bx + MOB_CENTER[0] * k, by + MOB_CENTER[1] * k, MOB_SCALE * k)
    box = e.get("box")
    if box and len(box) == 4:
        x0, y0, x1, y1 = float(box[0]) * W, float(box[1]) * H, float(box[2]) * W, float(box[3]) * H
        return (x0 - BOSS_PAD, x1 + BOSS_PAD, y0 - BOSS_PAD, y1 + BOSS_PAD, (x0 + x1) / 2, (y0 + y1) / 2,
                max(BOSS_BOX_MIN, (x1 - x0 + y1 - y0) / 4))
    if "x" in e and "y" in e:
        cx, cy = float(e["x"]) * W, float(e["y"]) * H
        R = max(BOSS_R_MIN, BOSS_R_K * float(e.get("r", 0.1)) * W)
        return (cx - R, cx + R, cy - R, cy + R, cx, cy, R)
    return None


def attach_countdowns(a: Any, targets: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """每隻敵人寫入 cd（Optional[int]：最小的倒數；認不出 None）、cds（List[int]）、urgent（bool：cd == 1）。回傳 targets。"""
    try:
        for e in targets:
            e["cd"], e["cds"], e["urgent"] = None, [], False
    except Exception:
        return targets
    try:
        H, W = a.shape[:2]
        regs = [_region(e, W, H) for e in targets]
        if not any(regs):
            return targets
        ns = numbers(glyphs(a))
        for n in ns:
            best, owner = None, None
            for i, rg in enumerate(regs):
                if rg is None:
                    continue
                x0, x1, y0, y1, cx, cy, sc = rg
                if not (x0 <= n["cx"] <= x1 and y0 <= n["cy"] <= y1):
                    continue
                d = ((n["cx"] - cx) ** 2 + (n["cy"] - cy) ** 2) ** 0.5 / sc
                if best is None or d < best:
                    best, owner = d, i
            if owner is not None:
                targets[owner]["cds"].append(int(n["cd"]))
        for e in targets:
            if e["cds"]:
                e["cds"].sort()
                e["cd"] = e["cds"][0]
                e["urgent"] = e["cd"] == 1
    except Exception:
        try:
            for e in targets:
                e["cd"], e["cds"], e["urgent"] = None, [], False
        except Exception:
            pass
    return targets
