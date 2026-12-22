"""瞄準箭頭辨識（ms/battle/arrow.py）的離線評估。只讀錄影，不碰手機。

資料：越獄機「拉弓前就開始錄」的實機錄影 *_film.raw（shots.jsonl 有記 film、拉弓角度、輪到的球與球號找到的球心）。
- 正例：按住、箭頭完全伸出時的兩張（iPhone 8 第 8、12 張；XS 第 38、40 張），底圖＝before.jpg，「回起點後」用底圖代替
  （錄影裡都有發射，沒有真的回起點的畫面）。答案＝拉弓前球號找到的球心。
- 負例（沒有箭頭）：放手後第 60～390 張，照探測的時間差取四張（0、+15、+17、+30 張），往左、往右都算。球在飛、大招、敵人行動都有。
- 靜止：按住期間的兩張互比（箭頭在兩張裡一樣，差分裡沒有箭頭）＝盤面靜止時的雜訊。
用法：python3 tools/eval_aim_arrow.py [--shots .debug_captures/shots] [--fixtures 輸出資料夾]"""
import argparse
import json
import math
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT]
from ms.battle import arrow as A  # noqa: E402
from ms.battle.loop import pull_deg  # noqa: E402
from ms.core.devices import PROFILES  # noqa: E402

FX = ("134538_006", "134538_010", "103615_001", "103615_002", "103615_003", "103615_005")     # 存成 fixtures 的幾段


def main():
    import numpy as np
    from PIL import Image
    ap = argparse.ArgumentParser()
    ap.add_argument("--shots", default=os.path.join(ROOT, ".debug_captures", "shots"))
    ap.add_argument("--fixtures")
    o = ap.parse_args()
    recs = {}
    for line in open(os.path.join(o.shots, "shots.jsonl"), encoding="utf-8"):
        d = json.loads(line)
        if d.get("film") and os.path.exists(os.path.join(o.shots, d["film"])):
            recs[d["film"]] = d
    errs, nneg, bad, still, meta = [], 0, [], [], []
    for f, d in recs.items():
        b = np.memmap(os.path.join(o.shots, f), dtype="u1", mode="r")
        w, h = (int(v) for v in np.frombuffer(b[4:12], "<u4"))
        n = 8 + w * h * 2
        total = (len(b) - 12) // n

        def fr(i):
            a = np.frombuffer(b[12 + i * n + 8:12 + (i + 1) * n], "<u2").reshape(h, w)
            return np.stack([(a >> 11) << 3, ((a >> 5) & 63) << 2, (a & 31) << 3], -1).astype("u1")
        dev, fld = d["dev"], PROFILES[d["dev"]]["field"]
        asp = PROFILES[dev]["aspect"]
        base = np.asarray(Image.open(os.path.join(o.shots, d["before_jpg"])).convert("RGB").resize((w, h), Image.BOX))
        i, j = (8, 12) if dev == "iphone8" else (38, 40)
        p1, p2 = pull_deg(d["deg"], asp)
        got, why = A.find(base, [fr(i), fr(j)], base, p1, p2, fld)
        t = d["balls"][str(d["turn"])]
        e = math.hypot((got["x"] - t[0]) * 750, (got["y"] - t[1]) * h * 2) if got else None
        errs.append(e)
        print(f"{f}：第 {d['turn']} 顆、{d['deg']:.0f}°：" + (f"誤差 {e:.1f} u，" if got else "不用，") + why, flush=True)
        for q in range(60, min(391, total - 30), 30):
            for deg in (0, 180):
                nneg += 1
                r, _ = A.find(fr(q), [fr(q + 15), fr(q + 17)], fr(q + 30), *pull_deg(deg, asp), fld)
                if r:
                    bad.append((f, q, deg, r))
        for x, y in (((6, 20), (12, 26)) if dev == "iphone8" else ((33, 40), (34, 40))):
            still.append(A.locate(fr(x), fr(y), 0, 0.18 * h, fld, 3)["score"])
        tag = f.split("-")[1][:10]
        if o.fixtures and tag in FX:
            os.makedirs(o.fixtures, exist_ok=True)
            for name, im in (("base", base), ("hold1", fr(i)), ("hold2", fr(j)), ("flight", fr(120)), ("flight2", fr(135)), ("flight3", fr(137)), ("flight4", fr(150))):
                Image.fromarray(im).save(os.path.join(o.fixtures, f"{tag}_{name}.jpg"), quality=92)
            meta.append({"id": tag, "film": f, "dev": dev, "deg": d["deg"], "turn": d["turn"], "ball": t, "frames": [i, j, 120, 135, 137, 150]})
    ok = sorted(e for e in errs if e is not None)
    print(f"正例 {len(errs)} 段：採用 {len(ok)}，誤差中位 {ok[len(ok) // 2]:.1f} u、最大 {ok[-1]:.1f} u；不用 {errs.count(None)}")
    print(f"負例 {nneg} 組（放手後 1～7 秒）：誤認 {len(bad)} {bad}")
    print(f"盤面靜止、沒有箭頭 {len(still)} 組：分數最高 {max(still):.0f}（門檻 {A.SCORE_MIN:.0f}）")
    if o.fixtures:
        json.dump(meta, open(os.path.join(o.fixtures, "index.json"), "w"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
