"""
做某一關的 BOSS 位置樣板（assets/boss/<關卡>.npz）。只讀圖，不碰手機。

  python3 tools/build_boss_templates.py kemono 位置.json     位置＝{"名稱": {"x":, "y":, "r":, "seed": "每發紀錄裡某張圖的部分檔名",
                                                                         "hit": [中心偏右, 中心偏下, 半寬, 半高]（量過碰撞範圍才寫，單位 u）}}

同一關的 BOSS 只會出現在幾個固定位置、圖也固定；但「BATTLE 幾」不固定（2026-11-30 獸族大小姐：第 2 關有時是小頭目、有時已經是 BOSS1），
所以不看數字，只看「那個位置的圖像不像 BOSS」。先用一張當樣本，找出相像的圖，再取每個像素的中位數（把數字、弱點、特效去掉）。
"""
import glob
import json
import os
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import battle_view as V  # noqa: E402
import shot_log as L  # noqa: E402


def main():
    stage, pos = sys.argv[1], json.load(open(sys.argv[2], encoding="utf-8"))
    used = {json.loads(x)["run"] for x in open(os.path.join(L.DIR, L.FILE), encoding="utf-8") if json.loads(x)["stage"] == stage}
    fs = sorted(f for f in glob.glob(os.path.join(L.DIR, "iphone*", "*.jpg")) if os.path.basename(f)[:15] in used)
    imgs = [(f, V.load(f, (0, 0, 1, 1))) for f in fs]
    out = {}
    for name, p in pos.items():
        box = (p["x"], p["y"], p["r"])
        t = next(V.boss_patch(a, *box) for f, a in imgs if p["seed"] in f)
        for _ in range(2):
            good = [V.boss_patch(a, *box) for _f, a in imgs if V.ncc(V.boss_patch(a, *box), t) > 0.6]
            t = np.median(good, axis=0).astype(np.float32)
        out[f"t_{name}"], out[f"p_{name}"] = t, np.array(box, np.float32)
        if p.get("hit"):
            out[f"h_{name}"] = np.array(p["hit"], np.float32)
        print(name, box, "採用", len(good), "張")
    os.makedirs(V.BOSS_DIR, exist_ok=True)
    np.savez_compressed(os.path.join(V.BOSS_DIR, stage + ".npz"), **out)
    V._boss.clear()
    hit = {}
    for f, a in imgs:
        b = V.find_boss(a, stage)
        hit.setdefault(b["name"] if b else "沒有", []).append(round(b["score"], 2) if b else 0)
    print({k: (len(v), min(v)) for k, v in hit.items()})


if __name__ == "__main__":
    main()
