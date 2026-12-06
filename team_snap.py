"""
小帳隊伍小圖（2026-11-23）：指揮艙的帳號資訊彈窗顯示「目前隊伍」，讓使用者判斷要不要換隊伍。

不另外點任何東西：每日腳本（刷羈絆、訓練冒險）經過「選擇隊伍」畫面時，Device.look() 順便把隊伍那一塊裁下來存。
裁切範圍用畫面上的字當錨點（不寫死座標）：「合計HP」下方 0.03 到「一次編組」上方 0.022、左右 0.07～0.93（遊戲座標）。
iPhone 8／iPad 的真實畫面量過：tools/fixtures/training/demo/*/121738、121653、bond/20261104-224806/iphone8/076。

存在 team_shots/<帳號雜湊>.jpg，索引 team_shots/index.json：{帳號路徑: {"file", "t", "src"}}。
"""
import fcntl
import hashlib
import json
import os
import time
from typing import Any, Dict, List, Optional, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
TEAM_DIR = os.environ.get("MS_TEAM_DIR") or os.path.join(HERE, "team_shots")
INDEX = "index.json"


def _find(items: List[Dict[str, Any]], word: str) -> Optional[Dict[str, Any]]:
    return next((i for i in items if word in str(i.get("text", "")).replace(" ", "")), None)


def team_box(items: List[Dict[str, Any]]) -> Optional[Tuple[float, float, float, float]]:
    """選擇隊伍畫面的隊伍區（遊戲座標 x0, y0, x1, y1）；不是這個畫面回 None。"""
    if not _find(items, "選擇隊伍"):
        return None
    hp, grp = _find(items, "合計HP"), _find(items, "一次編組")
    if not hp or not grp:
        return None
    y0, y1 = hp["y"] + 0.03, grp["y"] - 0.022
    if not 0.08 <= y1 - y0 <= 0.25:          # 兩個錨點距離不對（讀錯字）就不存
        return None
    return 0.07, y0, 0.93, y1


def save(png: str, rect: Tuple[float, float, float, float], items: List[Dict[str, Any]], path: str, src: str,
         out_dir: str = "") -> Optional[str]:
    """這張截圖是選擇隊伍畫面就裁下隊伍存檔，回傳檔名；不是就回 None。"""
    box = team_box(items)
    if not box:
        return None
    from PIL import Image
    out_dir = out_dir or TEAM_DIR
    os.makedirs(out_dir, exist_ok=True)
    im = Image.open(png).convert("RGB")
    W, H = im.size
    rx0, ry0, rx1, ry1 = rect
    gx0, gy0, gx1, gy1 = box
    crop = im.crop((int((rx0 + gx0 * (rx1 - rx0)) * W), int((ry0 + gy0 * (ry1 - ry0)) * H),
                    int((rx0 + gx1 * (rx1 - rx0)) * W), int((ry0 + gy1 * (ry1 - ry0)) * H)))
    if crop.width > 480:
        crop = crop.resize((480, round(crop.height * 480 / crop.width)))
    name = hashlib.sha1(path.encode("utf-8")).hexdigest()[:16] + ".jpg"
    tmp = os.path.join(out_dir, f".{name}.{os.getpid()}.tmp")
    crop.save(tmp, "JPEG", quality=82)
    os.replace(tmp, os.path.join(out_dir, name))
    idx = os.path.join(out_dir, INDEX)
    with open(idx + ".lock", "a") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        d = load(out_dir)
        d[path] = {"file": name, "t": time.strftime("%Y-%m-%d %H:%M:%S"), "src": src}
        with open(idx + f".{os.getpid()}.tmp", "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=0)
        os.replace(idx + f".{os.getpid()}.tmp", idx)
    return name


def load(out_dir: str = "") -> Dict[str, Dict[str, Any]]:
    try:
        with open(os.path.join(out_dir or TEAM_DIR, INDEX), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}
