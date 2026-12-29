"""
遊戲「資料下載中」：只等、不點、不算「認不出」（2026-12-29 21:56 iPhone 8 要下載 63～190 MB，約 30 秒就被判「連續 15 次認不出畫面」，
換下一個帳號又把下載打斷，連續 3 個帳號失敗，整輪停掉）。

  python3 tools/test_download_1229.py

fixtures/bond/live1229：當時的真圖（.debug_captures/bond/iphone8、iphonexs 的 1229-*_unknown.png）的辨識結果。
"""
import os
import tempfile
TMP = tempfile.mkdtemp(prefix="ms_test_")
for _k in ("MS_LOCK_DIR", "MS_SHOTS_DIR", "MS_TEAM_DIR", "MS_CONSOLE_DATA"):
    os.environ[_k] = os.path.join(TMP, _k)
    os.makedirs(os.environ[_k], exist_ok=True)
os.environ["MS_ORB_LEDGER"], os.environ["MS_RANK_FILE"] = os.path.join(TMP, "orbs.json"), os.path.join(TMP, "ranks.json")
import glob
import json
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "tools"), ROOT]
import no_phone  # noqa: E402
no_phone.install()
from ms.screens import common as S  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("ok  " if cond else "FAIL"), name, "" if cond else detail)
    if not cond:
        FAILS.append(name)


def lb(t, x, y):
    return {"text": t, "x": x, "y": y}


SHOTS = {os.path.basename(p)[:-12]: json.load(open(p, encoding="utf-8"))
         for p in sorted(glob.glob(os.path.join(ROOT, "tools", "fixtures", "bond", "live1229", "*download*.vision.json")))}
check("有 5 張真圖", len(SHOTS) == 5, len(SHOTS))
for name, items in SHOTS.items():
    c = S.classify(items)
    check(f"{name}：當成讀取中", c == "loading", c)
    for step, who in ((S.joiner_step, "小帳"), (lambda c, i, m: S.host_step(c, i, m, 1), "房主")):
        a = step(c, items, {})                       # 剛開遊戲，還沒看過主選單：以前會去點中央
        check(f"{name}：{who}只等不點", a["kind"] == "wait", a)

base = SHOTS["iphone8_download_103mb"]
tips = [lb("接關只需消耗1個寶珠！", 0.4, 0.50), lb("可以使用寶珠回復體力", 0.4, 0.53)]
check("下載中的小提示寫到寶珠、接關：照樣只是等", S.classify(base + tips) == "loading", S.classify(base + tips))

# 上面蓋了對話框或危險按鈕：不能被「下載中」蓋過去，照原本的規則判斷
for w in ("OK", "重試", "是", "取消"):
    items = base + [lb("發生連線錯誤", 0.5, 0.45), lb(w, 0.5, 0.58)]
    check(f"下載中跳出有「{w}」的對話框：不當成下載中", S.classify(items) != "loading", S.classify(items))
for w in ("接關", "購買", "付款", "CONTINUE"):
    items = base + [lb(w, 0.5, 0.58)]
    check(f"下載中出現「{w}」按鈕：危險", S.classify(items) == "danger", S.classify(items))

# 只有「資料下載中」這幾個字、沒有進度列：不認（可能是說明文字）
only = [lb("關於資料下載中的注意事項", 0.5, 0.30), lb("說明", 0.5, 0.5), lb("第一點", 0.5, 0.6)]
check("說明文字提到資料下載中：不當成讀取中", S.classify(only) != "loading", S.classify(only))
no_bar = [i for i in base if i["y"] < 0.75]
check("沒有讀到進度列：不認", S.classify(no_bar) != "loading", S.classify(no_bar))

print("全部通過" if not FAILS else f"失敗 {len(FAILS)}：{FAILS}")
sys.exit(1 if FAILS else 0)
