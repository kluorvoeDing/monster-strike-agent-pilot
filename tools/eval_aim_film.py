"""iPad／主手機「錄影挑圖看箭頭」（ms/battle/aim_film.py）的離線評估。只讀既有錄影，不碰手機。

把越獄機「拉弓前就開始錄」的 60 fps 實機錄影（*_film.raw，同 tools/eval_aim_arrow.py）排成一次探測：按下前（before.jpg）→ 箭頭伸出 → 停住 0.7 秒
→ 縮回 → 回起點後（before.jpg），搬到 iPad／主手機的版面，重壓成 H.264（28 fps、1.5 Mbps，和 phone_record 的實際檔案一樣），再走完整的
open_strip → pick → arrow.find。**取消那一段是把伸出倒過來放（合成）**，其餘是實機畫面。答案＝拉弓前球號找到的球心。
- 負例：放手後 1～7 秒（球在飛、大招、敵人行動）的 1.6 秒片段，往左、往右都算。
用法：python3 tools/eval_aim_film.py [--shots .debug_captures/shots] [--jobs 5] [--neg]"""
import argparse
import json
import math
import os
import subprocess
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT]
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

from ms.battle import aim_film as F  # noqa: E402
from ms.battle import arrow as A  # noqa: E402
from ms.battle.loop import pull_deg  # noqa: E402
from ms.core import devices as D  # noqa: E402

FPS = 28
# 版面 → (裝置, 影片大小, 遊戲直條範圍, 影片再轉幾度＝串流沒轉正)
LAYOUT = {"main16pm": ("main16pm", (660, 1434), (0, 0, 1, 1), 0),
          "ipad橫放": ("ipad", (1194, 834), D.PROFILES["ipad"]["rect"], 0),
          "ipad橫放沒轉正": ("ipad", (1194, 834), D.PROFILES["ipad"]["rect"], 90),
          "ipad直放": ("ipad", (834, 1194), D.IPAD_PORTRAIT_RECT, 0)}


def relayout(im, src, dst):
    """iPhone 8／XS 的畫面（寬 375）搬到 dst 的版面：戰場尺度一樣，只差上下平移（devices.PROFILES 的 field）。"""
    H = round(375 / D.PROFILES[dst]["aspect"])
    dy = round(D.PROFILES[dst]["field"][2] * H - D.PROFILES[src]["field"][2] * im.shape[0])
    out = np.zeros((H, 375, 3), "u1")
    a, b = max(0, dy), min(H, im.shape[0] + dy)
    out[a:b] = im[a - dy:b - dy]
    return out


def encode(frames, layout, path, kbps=1500, fps=FPS):
    """遊戲直條（寬 375）→ 整個螢幕的影片。"""
    _, (w, h), (x0, y0, x1, y1), rot = LAYOUT[layout]
    a, b, c, d = round(x0 * w), round(y0 * h), round(x1 * w), round(y1 * h)
    vf = f"scale={c - a}:{d - b}:flags=bicubic,pad={w}:{h}:{a}:{b}" + (",transpose=clock" if rot else "")
    H = frames[0].shape[0]
    subprocess.run([F.tool("ffmpeg"), "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"375x{H}", "-r", str(fps), "-i", "-", "-vf", vf,
                    "-c:v", "h264_videotoolbox", "-b:v", f"{kbps}k", "-g", "150", "-pix_fmt", "yuv420p", path], input=b"".join(f.tobytes() for f in frames), check=True)


class Film:
    def __init__(self, shots, d):
        self.d, self.dev = d, d["dev"]
        self.b = np.memmap(os.path.join(shots, d["film"]), dtype="u1", mode="r")
        self.w, self.h = (int(v) for v in np.frombuffer(self.b[4:12], "<u4"))
        self.n = 8 + self.w * self.h * 2
        self.base = np.asarray(Image.open(os.path.join(shots, d["film"].replace("_film.raw", "_before.jpg"))).convert("RGB").resize((self.w, self.h), Image.BOX))
        self.pull = pull_deg(d["deg"], D.PROFILES[self.dev]["aspect"])
        self.ball = d["balls"][str(d["turn"])]

    def fr(self, i):
        a = np.frombuffer(self.b[12 + i * self.n + 8:12 + (i + 1) * self.n], "<u2").reshape(self.h, self.w)
        return np.stack([(a >> 11) << 3, ((a >> 5) & 63) << 2, (a & 31) << 3], -1).astype("u1")

    def probe_frames(self):
        """排成一次探測（60 fps 取樣成 FPS）。回 None＝這段錄影沒有完整的箭頭。"""
        p = D.PROFILES[self.dev]
        deg, L = A.pull_vec(*self.pull, self.w, self.h)
        at = (self.ball[0] * 375, self.ball[1] * self.h)
        s = [A.locate(self.base, self.fr(i), deg, L, p["field"], 3, at=at)["score"] for i in range(45)]
        j = int(np.argmax(s))
        a = b = j
        while a > 0 and s[a - 1] >= 0.93 * s[j]:
            a -= 1
        while b < 44 and s[b + 1] >= 0.93 * s[j]:
            b += 1
        rise, cyc = list(range(0, a, 2))[-4:], list(range(a, b + 1)) + list(range(b, a - 1, -1))
        hold = [cyc[(2 * k) % len(cyc)] for k in range(round(0.7 * FPS))]
        N = lambda sec: [self.base] * round(sec * FPS)
        return N(.45) + [self.fr(i) for i in rise + hold + rise[::-1]] + N(.35)


def run(frames, src, layout, ref, p1, p2, tmp):
    dst = LAYOUT[layout][0]
    path = os.path.join(tmp, f"{os.getpid()}.mp4")
    encode([relayout(f, src, dst) for f in frames], layout, path)
    fs, t, how = F.open_strip(path, relayout(ref, src, dst), D.film_views(dst))
    four, say = F.pick(fs, t, p1, p2, D.PROFILES[dst]["field"], D.FILM["hold_ms"] / 1000, D.film_most(0))
    if not four:
        return None, say, how, None
    got, why = A.find(four[0], four[1:3], four[3], p1, p2, D.PROFILES[dst]["field"])
    return got, why, how + "；" + say, four


def one(a):
    shots, d, neg = a
    f, out = Film(shots, d), []
    with tempfile.TemporaryDirectory() as tmp:
        fr = f.probe_frames()
        for lay, (dst, *_r) in LAYOUT.items():
            H = round(375 / D.PROFILES[dst]["aspect"])
            dy = D.PROFILES[dst]["field"][2] * H - D.PROFILES[f.dev]["field"][2] * f.h
            want = (f.ball[0] * 375, f.ball[1] * f.h + dy)
            p1, p2 = pull_deg(d["deg"], D.PROFILES[dst]["aspect"])
            # 拉的距離要和錄影裡的一樣（XS 比 iPhone 8、iPad 長）
            L = A.pull_vec(*f.pull, f.w, f.h)[1]
            k = L / A.pull_vec(p1, p2, 375, H)[1]
            p2 = (p1[0] + (p2[0] - p1[0]) * k, p1[1] + (p2[1] - p1[1]) * k)
            try:
                got, why, how, _ = run(fr, f.dev, lay, f.base, p1, p2, tmp)
            except ValueError as e:
                got, why, how = None, str(e), ""
            out.append((lay, math.hypot(got["x"] * 375 - want[0], got["y"] * H - want[1]) * 2 if got else None, why, how))
            if neg and lay in ("main16pm", "ipad直放"):
                for s in range(60, 390 - 96, 66):
                    seg = [f.fr(round(s + i * 60 / FPS)) for i in range(round(1.6 * FPS))]
                    for g in (0, 180):
                        try:
                            got, why, how, _ = run(seg, f.dev, lay, seg[0], *pull_deg(g, D.PROFILES[dst]["aspect"]), tmp)
                        except ValueError as e:
                            got, why, how = None, "對不起來" + str(e), ""
                        out.append(("負例", got, why, (lay, s, g)))
    return d["film"], out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--shots", default=os.path.join(ROOT, ".debug_captures", "shots"))
    ap.add_argument("--jobs", type=int, default=5)
    ap.add_argument("--neg", action="store_true")
    o = ap.parse_args()
    todo = []
    for line in open(os.path.join(o.shots, "shots.jsonl"), encoding="utf-8"):
        d = json.loads(line)
        p = os.path.join(o.shots, d.get("film") or "-")
        if d.get("film") and os.path.exists(p) and os.path.getsize(p) > 2.3e8 and str(d["turn"]) in d.get("balls", {}):
            todo.append((o.shots, d, o.neg))
    pos, neg = {}, []
    with ProcessPoolExecutor(o.jobs) as ex:
        for film, out in ex.map(one, todo):
            for lay, e, why, how in out:
                if lay == "負例":
                    neg.append((film, e, why, how))
                else:
                    pos.setdefault(lay, []).append(e)
                    print(film[-19:-9], lay, "不用" if e is None else f"差 {e:.1f} u", why, "｜", how, flush=True)
    for lay, es in pos.items():
        ok = sorted(e for e in es if e is not None)
        print(f"{lay}：{len(es)} 段採用 {len(ok)}，誤差中位 {ok[len(ok) // 2]:.1f} u、最大 {ok[-1]:.1f} u")
    if neg:
        bad = [x for x in neg if x[1]]
        print(f"負例 {len(neg)} 組：誤認 {len(bad)} {bad}")


if __name__ == "__main__":
    main()
