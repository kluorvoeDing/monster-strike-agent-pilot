"""
手動出射（人或主對話當大腦，用來蒐集新關卡的真實盤面）。

用法：python3 tools/manual_shot.py <球x> <球y> <目標x> <目標y> [tag] [--ss]
  座標用 552x1200 截圖的像素。發射方向 = 球 -> 目標。
  出手前把盤面截圖與 OCR 存到 tools/fixtures/<tag>/manual_<日期>/，並寫一行到 shots.jsonl。
  --ss=N 先點 N 號位的大招（只在確定大招已集滿時用）。
"""
import json
import math
import os
import sys
import time

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
from ms_pilot.core.client import iPhoneClient  # noqa: E402
from farm_373 import launch_drag, SCREEN_W, SCREEN_H, load_live_config  # noqa: E402

W, H = 552, 1200


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    bx, by, tx, ty = map(float, args[:4])
    tag = args[4] if len(args) > 4 else "reizetsu"
    px, py = tx - bx, ty - by
    n = math.hypot(px, py)
    if n < 1:
        sys.exit("球和目標太近")
    ux, uy = px / W, py / H  # 正規化座標的方向；launch_drag 會乘回螢幕尺寸
    deg = math.degrees(math.atan2(-py, px))

    client = iPhoneClient()
    d = os.path.join(BASE, "tools", "fixtures", tag, "manual_" + time.strftime("%m%d"))
    os.makedirs(d, exist_ok=True)
    name = time.strftime("%H%M%S")
    im = client.get_screenshot_image()
    items = client.get_ocr_items()
    if im is not None:
        im.save(os.path.join(d, name + ".png"))
    rec = {"t": name, "ball": [bx, by], "target": [tx, ty], "deg": round(deg, 1), "items": items}
    with open(os.path.join(d, name + ".json"), "w", encoding="utf-8") as f:
        json.dump(rec, f, ensure_ascii=False)

    ss = next((a for a in sys.argv if a.startswith("--ss=")), None)
    if ss:
        slot = int(ss.split("=")[1])
        print(f"點 {slot} 號位大招")
        client.tap([0.112, 0.304, 0.493, 0.680][slot - 1], 0.76)  # 戰鬥畫面下方頭像中心（10/28 實測）
        time.sleep(0.4)

    cfg = load_live_config()
    pull = float(cfg.get("pull_length", 0.18))
    dur = int(cfg.get("pull_duration_ms", 440))
    gd = next((a for a in sys.argv if a.startswith("--dur=")), None)
    if gd:
        dur = int(gd.split("=")[1])  # 聚能：30ms 按住 + 510ms 拉（PROGRESS.md 校準值）
    x1, y1, x2, y2 = launch_drag(ux, uy, pull)
    hold = int(cfg.get("gauge_hold_ms", 30))
    client.drag(x1, y1, x2, y2, hold_ms=hold, duration_ms=dur)
    client.release_owner()
    with open(os.path.join(d, "shots.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps({k: rec[k] for k in ("t", "ball", "target", "deg")}, ensure_ascii=False) + "\n")
    print(f"出射 {deg:.1f}°  球({bx:.0f},{by:.0f}) -> 目標({tx:.0f},{ty:.0f})  已存 {name}")


if __name__ == "__main__":
    main()
