"""使用者示範時錄畫面：只截圖，不點。畫面有變才存 png + 文字辨識（截圖座標）。

  python3 tools/record_demo.py <輸出資料夾> ipad iphone8
  停止：touch <輸出資料夾>/STOP（或 Ctrl+C）

存成 <輸出資料夾>/<裝置>/<時分秒>.png 與 .vision.json。
越獄手機走 idevicescreenshot（不發燙）；iPad／主手機走 iphone-use，間隔放長一點。
"""
import json
import os
import sys
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import bond_devices as D  # noqa: E402


def thumb(png):
    import numpy as np
    from PIL import Image
    return np.asarray(Image.open(png).convert("L").resize((48, 80)), dtype=float)


def record(name, out, stop):
    log = lambda m: print(m, flush=True)
    dev = D.open_device(name, log)
    folder = os.path.join(out, name)
    os.makedirs(folder, exist_ok=True)
    gap = 0.6 if getattr(dev, "cheap_look", False) else 1.5
    last = None
    n = 0
    try:
        while not stop.is_set() and not os.path.exists(os.path.join(out, "STOP")):
            tmp = os.path.join(folder, "_now.png")
            try:
                dev._shot(tmp)
            except Exception as e:
                log(f"[{name}] 截圖失敗：{e}")
                time.sleep(2)
                continue
            t = thumb(tmp)
            if last is None or abs(t - last).mean() > 4:
                last = t
                stamp = time.strftime("%H%M%S")
                dst = os.path.join(folder, stamp + ".png")
                os.replace(tmp, dst)
                json.dump(D.vision_ocr(dst), open(dst[:-4] + ".vision.json", "w", encoding="utf-8"), ensure_ascii=False)
                n += 1
                log(f"[{name}] 存 {stamp}（第 {n} 張）")
            time.sleep(gap)
    finally:
        dev.close()
        log(f"[{name}] 結束，共 {n} 張")


def main():
    out, names = sys.argv[1], sys.argv[2:]
    os.makedirs(out, exist_ok=True)
    stop = threading.Event()
    th = [threading.Thread(target=record, args=(n, out, stop), daemon=True) for n in names]
    for t in th:
        t.start()
    try:
        while any(t.is_alive() for t in th):
            time.sleep(0.5)
    except KeyboardInterrupt:
        stop.set()
        for t in th:
            t.join(10)


if __name__ == "__main__":
    main()
