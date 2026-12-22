"""
iPad／主手機「拉弓看箭頭」用的：從探測那兩秒的錄影挑出和越獄機 ~/bin/aimprobe 一樣的四張圖（2026-12-22）。只讀影片、純計算，不碰手機。

iphone-use 的拖曳是一個同步呼叫，按住期間不能另外截圖，所以 devices.IphoneUseDevice.aim_probe 是「開始錄影 → 一次多點拖曳（中央 → 拉到底停住 →
回中央停住 → 放手）→ 停止錄影」。影片時間和手勢對不齊（串流有延遲、張距不固定），**哪一張是按住中只看畫面**：箭頭出現到消失的那一段（看箭頭分數，不看畫面有沒有變：BOSS 會動）。

1. open_strip：影片是什麼方向不能猜（iPad 橫放時串流可能沒轉正，沒有 iPad 錄影可以確認）→ 四個方向都試，和探測前那張截圖的遊戲直條比，
   只有一個像才用；都不像就不用（只是這次沒有結果）。
2. pick：四張＝按下前最後一張沒有箭頭的、按住中兩張、箭頭消失後而且一直沒再出現的一張。能不能用仍由 arrow.find 決定，門檻不變
   （量測：tools/eval_aim_film.py，真錄影重壓成 660／471／675 寬、28 fps、1.5 Mbps）。
"""
import math
import os
import re
import shutil
import subprocess
from typing import Any, Dict, List, Optional, Sequence, Tuple

from ms.battle import arrow as AR

W = 375                             # 挑圖、認箭頭都用寬 375（arrow.locate 要整數倍；影片裡的遊戲直條寬 471～675，縮小就好）
NCC_MIN, NCC_GAP = 0.80, 0.15       # 影片第一張和探測前截圖的遊戲直條：相關係數至少這麼多，而且比其他方向高這麼多
ASPECT_TOL = 0.02                   # 影片寬高比和截圖差超過這個比例＝有黑邊或不是整個畫面，不用
FIND_K, FIND_DT = 5, 0.12           # 粗找：格子 5 點、每 0.12 秒看一張
QUIET_S = 0.10                      # 底圖要在箭頭出現之前這麼久；「消失後」那張也要在消失之後這麼久
BACK_S = 0.30                       # 消失後這麼久之內挑一張（手指在起點停 0.2 秒，影片時間會抖）
SPAN_MIN = 0.7                      # 箭頭至少要出現停住時間的這麼多倍
TIMEOUT_S = 8.0


def tool(name: str) -> str:
    """ffmpeg 的完整路徑；沒有就回空字串。指揮艙由 LaunchAgent 啟動，PATH 可能沒有 homebrew。"""
    return shutil.which(name) or next((p for p in (f"/opt/homebrew/bin/{name}", f"/usr/local/bin/{name}") if os.access(p, os.X_OK)), "")


ROT = {0: "", 90: "transpose=clock,", 180: "hflip,vflip,", 270: "transpose=cclock,"}


def _raw(path: str, vf: str, w: int, h: int, n: int = 0) -> Tuple[Any, List[float]]:
    """-noautorotate：影片帶旋轉標記時 ffmpeg 會先轉一次，和 size() 讀到的寬高對不上；方向一律由 open_strip 看圖決定。"""
    import numpy as np
    r = subprocess.run([tool("ffmpeg"), "-nostdin", "-hide_banner", "-noautorotate", "-i", path, "-vf", vf + ",showinfo", "-fps_mode", "passthrough"]
                       + (["-frames:v", str(n)] if n else []) + ["-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, timeout=TIMEOUT_S)
    a = np.frombuffer(r.stdout, "u1")
    a = a[:len(a) // (w * h * 3) * (w * h * 3)].reshape(-1, h, w, 3)
    t = [float(x) for x in re.findall(r"pts_time:\s*(-?[\d.]+)", r.stderr.decode("utf-8", "replace"))]
    if not len(a) or len(t) < len(a):
        raise ValueError(f"影片讀不出畫面（{len(a)} 張）")
    return a, t[:len(a)]


def size(path: str) -> Tuple[int, int]:
    r = subprocess.run([tool("ffmpeg"), "-nostdin", "-hide_banner", "-i", path], capture_output=True, timeout=TIMEOUT_S)
    m = re.search(r"Video: .*?\b(\d{2,5})x(\d{2,5})\b", r.stderr.decode("utf-8", "replace"))
    if not m:
        raise ValueError("影片讀不出大小")
    return int(m.group(1)), int(m.group(2))


def _crop(rot: int, w: int, h: int, rect: Sequence[float], out_h: int) -> str:
    """影片（寬 w 高 h）→ 轉正 → 切出遊戲直條 → 縮成 W×out_h 的 ffmpeg 濾鏡。"""
    if rot in (90, 270):
        w, h = h, w
    x0, y0, x1, y1 = rect
    a, b = round(x0 * w), round(y0 * h)
    return f"{ROT[rot]}crop={round(x1 * w) - a}:{round(y1 * h) - b}:{a}:{b}:exact=1,scale={W}:{out_h}:flags=area"


def _ncc(a: Any, b: Any) -> float:
    import numpy as np
    a, b = a.astype(float) - a.mean((0, 1)), b.astype(float) - b.mean((0, 1))
    d = math.sqrt(float((a * a).sum() * (b * b).sum()))
    return float((a * b).sum()) / d if d else 0.0


def open_strip(path: str, ref: Any, views: Sequence[Tuple[float, Sequence[float]]]) -> Tuple[Any, List[float], str]:
    """影片 → (每一張轉正、切好的遊戲畫面 N×H×375×3, 時間, 說明)。ref：探測前截圖的遊戲直條（寬 375 的 RGB）；
    views：這台可能的畫面 [(整個畫面 寬/高, 遊戲直條在裡面的範圍)]。認不出方向就丟 ValueError。"""
    w, h = size(path)
    H = ref.shape[0]
    small = lambda a: a[:H // 5 * 5].reshape(H // 5, 5, W // 5, 5, 3).mean((1, 3))
    got = []
    for rot in ROT:
        a = h / w if rot in (90, 270) else w / h
        for asp, rect in views:
            if abs(a / asp - 1) <= ASPECT_TOL:
                vf = _crop(rot, w, h, rect, H)
                got.append((_ncc(small(_raw(path, vf, W, H, 1)[0][0]), small(ref)), rot, vf))
    got.sort(reverse=True)
    if not got:
        raise ValueError(f"影片大小 {w}x{h} 不是這台的畫面比例")
    if got[0][0] < NCC_MIN or len(got) > 1 and got[0][0] - got[1][0] < NCC_GAP:
        raise ValueError(f"影片和截圖對不起來（{w}x{h}，" + "、".join(f"轉 {r} 度 {n:.2f}" for n, r, _ in got) + "）")
    f, t = _raw(path, got[0][2], W, H)
    return f, t, f"{w}x{h} 轉 {got[0][1]} 度（相似 {got[0][0]:.2f}）"


def _scores(f: Any, x: float, y: float, deg: float, L: float, field: Sequence[float]) -> Any:
    """每一張在 (x, y) 這個球心的箭頭分數：arrow._score 同一條算式，但只算這一個位置、每 3 點取一點、全部的張一起算（逐張叫 arrow.locate 要多 1 秒）。
    不能只比「箭形裡面和按下前差多少」：會動的 BOSS 在箭形裡時，箭頭消失後還有一半以上的差（2026-12-23 03:07 iPad：69 → 42，分數是 4072 → 198）。"""
    import numpy as np
    H = f.shape[1]
    yy, xx = np.mgrid[1:H:3, 1:W:3]
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    u, v = (xx - x) * c - (yy - y) * s, np.abs((xx - x) * s + (yy - y) * c)
    col = np.floor(u / 3).astype(int)                                           # 離球心一樣遠的一段：同一個顏色
    m = (np.abs(u) <= L) & (v <= np.vectorize(AR.halfwidth)(u, L)) & (yy >= field[2] * H - AR.PAD_TOP) & (yy <= field[3] * H + AR.PAD_BOT)
    o = np.argsort(col[m], kind="stable")
    I = f[:, yy[m][o], xx[m][o]].astype("f4")
    at = np.flatnonzero(np.diff(col[m][o], prepend=-9999))
    num = np.diff(np.append(at, len(o)))
    got = np.minimum(((I - I[1]) ** 2).mean(-1), AR.CLIP ** 2).mean(1) - AR.TAU ** 2
    left = []
    for al in AR.ALPHAS:
        e = I - (1 - al) * I[1]
        left.append(((e ** 2).mean(-1).sum(1) - ((np.add.reduceat(e, at, 1) ** 2).mean(-1) / num).sum(1)) / len(o))      # 同一段裡的散亂程度
    return got - np.min(left, 0)


def pick(f: Any, t: Sequence[float], p1: Sequence[float], p2: Sequence[float], field: Sequence[float], hold_s: float, most_s: float
         ) -> Tuple[Optional[List[Any]], str]:
    """從錄影挑四張：([按下前, 按住, 按住, 回起點後], 說明)；影片不完整、不能判斷就 (None, 原因)。
    沒有箭頭時照樣回四張（arrow.find 會說沒看到箭頭）。most_s：手指沒有回起點以外的可能時，箭頭最多出現這麼久（devices.film_most）。箭頭到影片結束都沒消失：超過 most_s 就把最後一張當
    「回起點後」（arrow.find 會回 STAYED），不到就是影片太早斷，不能判斷。"""
    import numpy as np
    n, H = len(f), f.shape[1]
    if n < 8 or t[-1] - t[0] < hold_s:
        return None, f"影片太短（{n} 張、{t[-1] - t[0] if n else 0:.1f} 秒）"
    deg, L = AR.pull_vec(p1, p2, W, H)
    # 粗找：最像箭頭的一張。底圖用第二張（第一張可能是串流剛開的殘影）；探測前盤面要靜止，之後的變化就是箭頭
    ids, last = [], -1.0
    for i in range(2, n):
        if t[i] - last >= FIND_DT:
            ids.append(i)
            last = t[i]
    g = max(((AR.locate(f[1], f[i], deg, L, field, FIND_K), i) for i in ids), key=lambda z: z[0]["score"])
    if g[0]["score"] < AR.SCORE_MIN * 0.6:
        q = [min(range(n), key=lambda i: abs(t[i] - t[0] - (t[-1] - t[0]) * r)) for r in (0.45, 0.6)]
        return [f[1], f[q[0]], f[q[1]], f[-1]], f"{n} 張裡沒看到箭頭（最高 {g[0]['score']:.0f}）"
    top = g[1]
    sc = _scores(f, g[0]["x"], g[0]["y"], deg, L, field)
    ref = float(np.median([sc[i] for i in range(n) if abs(t[i] - t[top]) <= 0.1]))
    on = sc >= min(ref / 4, AR.BACK_MAX)                                       # 分數是色差的平方：1/4＝顏色淡到一半；而且 arrow.find 也認為「消失了」才算消失
    a = b = top
    while a > 0 and on[a - 1]:
        a -= 1
    while b < n - 1 and (on[b + 1] or b + 2 < n and on[b + 2]):                # 閃一張不算消失
        b += 1
    span = t[b] - t[a]
    say = f"{n} 張、箭頭 {t[a] - t[0]:.2f}～{t[b] - t[0]:.2f} 秒"
    base = [i for i in range(n) if t[a] - t[i] >= QUIET_S and i > 0]
    if not base:
        return None, f"影片裡沒有按下前的畫面（{say}）"
    if span < hold_s * SPAN_MIN:
        return None, f"箭頭出現的時間太短（{say}）"
    near = lambda s: min(range(a, b + 1), key=lambda i: abs(t[i] - s))
    holds = [near(t[a] + span * 0.4), near(t[a] + span * 0.75)]
    if b == n - 1 or t[-1] - t[b] < QUIET_S:
        if span < most_s:                                                       # 影片在手指回起點之前就斷了：不知道有沒有消失
            return None, f"影片沒有錄到回起點後（{say}）"
        back = n - 1
    else:
        back = next((i for i in range(b + 1, n) if QUIET_S <= t[i] - t[b] <= BACK_S), b + 1)
        if any(on[back:]):
            return None, f"箭頭消失後又出現（{say}）"
        if span > most_s:
            return None, f"箭頭出現的時間太長，和手勢對不上（{say}）"
    return [f[base[-1]], f[holds[0]], f[holds[1]], f[back]], say
