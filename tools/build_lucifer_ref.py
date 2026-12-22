"""
路西法參考頭像：從一張實機戰鬥圖裁出某一格，檢查夠不夠分得出別的角色，通過才存成 tools/fixtures/bond/lucifer_ref_<裝置>.png。
（iPhone XS 還沒有。沒有參考圖照樣能刷，只是那台不認路西法，靠其他裝置看到的。）

  python3 tools/build_lucifer_ref.py iphonexs 圖.png --slot 3 --also 4 [--write]
    --slot   哪一格（1～4）是路西法（用眼睛確認過）；--also 同一張圖裡其他也是路西法的格
  沒有 --write 只印每一格和參考圖的差距。規則：路西法 ≤ LUCIFER_MAX_DIFF（40），其他角色要 ≥ 42。
"""
import argparse
import glob
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from ms.core import devices as D  # noqa: E402

OTHER_MIN = 42.0


def slot_images(dev, png):
    """四格頭像，各縮成 24x16（和 Device.lucifer_slots 同樣的裁法）。"""
    im = Image.open(png).convert("RGB")
    W, H = im.size
    x0, y0, x1, y1 = D.GAME_RECTS[dev]
    ya, yb = D.TEAM_PORTRAIT_Y[dev]
    return [im.crop((int((x0 + a * (x1 - x0)) * W), int((y0 + ya * (y1 - y0)) * H),
                     int((x0 + b * (x1 - x0)) * W), int((y0 + yb * (y1 - y0)) * H))).resize((24, 16)) for a, b in D.TEAM_SLOTS_X]


def diffs(ref, slots):
    r = np.asarray(ref.convert("RGB"), dtype=float)
    return [float(np.abs(np.asarray(s, dtype=float) - r).mean()) for s in slots]


def verdict(d, lucifers):
    """(可不可以用, 說明)。"""
    luc = [d[k - 1] for k in lucifers]
    rest = [v for k, v in enumerate(d, 1) if k not in lucifers]
    ok = max(luc) <= D.LUCIFER_MAX_DIFF and (not rest or min(rest) >= OTHER_MIN)
    return ok, f"路西法最大 {max(luc):.1f}（要 ≤{D.LUCIFER_MAX_DIFF}）、其他最小 {min(rest) if rest else float('nan'):.1f}（要 ≥{OTHER_MIN:.0f}）"


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("device", choices=sorted(D.PROFILES))
    p.add_argument("png")
    p.add_argument("--slot", type=int, choices=(1, 2, 3, 4), required=True)
    p.add_argument("--also", type=int, choices=(1, 2, 3, 4), action="append", default=[])
    p.add_argument("--write", action="store_true")
    a = p.parse_args()
    slots = slot_images(a.device, a.png)
    ref = slots[a.slot - 1]
    d = diffs(ref, slots)
    print("用這張的第", a.slot, "格當參考，四格差距：", [round(v, 1) for v in d])
    ok, why = verdict(d, {a.slot, *a.also})
    print("這張圖：", why, "→", "通過" if ok else "不通過")
    for other in ("iphone8", "main16pm", "ipad"):
        f = D.LUCIFER_REF.format(other)
        if other != a.device and os.path.exists(f):
            print(f"  和 {other} 的參考圖比：{[round(v, 1) for v in diffs(Image.open(f), slots)]}")
    if a.device == "iphonexs":                     # 沒有路西法的真圖都要認不出來
        worst = min(min(diffs(ref, slot_images(a.device, f))) for f in glob.glob(os.path.join(ROOT, "tools", "fixtures", "xs_1216", "ss_slot*_before.jpg")))
        print(f"  沒有路西法的 XS 真圖：最小差距 {worst:.1f}（要 ≥{OTHER_MIN:.0f}）")
        ok = ok and worst >= OTHER_MIN
    if a.write and ok:
        ref.save(D.LUCIFER_REF.format(a.device))
        print("已存：", D.LUCIFER_REF.format(a.device))
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
