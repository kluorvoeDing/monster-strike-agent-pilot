"""
把舊的主手機畫面（iphone-use 文字辨識的 .json）用 Mac Vision 重新辨識，存成同名的 .vision.json。
主手機截圖 552×1200、遊戲範圍就是整張圖，所以結果直接是 bond_devices 的遊戲座標，可以丟進統一架構的 classify。

  python3 tools/reocr_fixtures.py                 預設資料夾（library、zen、reizetsu、fujin_raijin）
  python3 tools/reocr_fixtures.py DIR [DIR...]    指定資料夾
已有 .vision.json 的不重做（加 --force 重做）。只讀圖、不碰手機。
"""
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
from bond_devices import vision_ocr  # noqa: E402

DEFAULT = ["library", "library/reizetsu", "zen", "reizetsu", "fujin_raijin"]


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    force = "--force" in sys.argv
    dirs = args or [os.path.join(HERE, "fixtures", d) for d in DEFAULT]
    todo = []
    for d in dirs:
        if not os.path.isdir(d):
            continue
        for f in sorted(os.listdir(d)):
            if f.endswith(".png"):
                out = os.path.join(d, f[:-4] + ".vision.json")
                if force or not os.path.exists(out):
                    todo.append((os.path.join(d, f), out))

    def one(job):
        png, out = job
        try:
            items = vision_ocr(png)
        except Exception as e:
            return f"失敗 {png}: {e}"
        with open(out, "w", encoding="utf-8") as fh:
            json.dump(items, fh, ensure_ascii=False)
        return None

    with ThreadPoolExecutor(3) as ex:
        errs = [e for e in ex.map(one, todo) if e]
    print(f"重新辨識 {len(todo) - len(errs)} 張" + (f"，失敗 {len(errs)}" if errs else ""))
    for e in errs:
        print(e)


if __name__ == "__main__":
    main()
