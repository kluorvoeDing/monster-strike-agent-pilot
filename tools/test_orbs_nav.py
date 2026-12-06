"""寶珠帳本（orb_ledger.py）：用真實畫面測讀寶珠，再測帳本記錄與指揮艙摘要。"""
import glob
import json
import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import orb_ledger as O  # noqa: E402

FX = os.path.join(ROOT, "tools", "fixtures")
fails = []


def check(name, got, want):
    if got != want:
        fails.append(f"{name}: got {got!r}, want {want!r}")


def items(rel):
    with open(os.path.join(FX, rel), encoding="utf-8") as f:
        return json.load(f)


# 1. 真實畫面
check("A28 募集名單：寶珠 222（暗語也是 222）", O.read_orbs(items("bond/live1122/small_orbs_222.vision.json")), 222)
check("領獎畫面 211", O.read_orbs(items("rewards/134640.vision.json")), 211)
demo = sorted(glob.glob(os.path.join(FX, "gacha_signin", "demo2", "*.json")))
plus = next((p for p in demo if any(i.get("text") == "十" for i in json.load(open(p, encoding="utf-8")))), None)
if plus:
    check("寶珠旁的「＋」被讀成「十」也不影響", O.read_orbs(json.load(open(plus, encoding="utf-8"))), 3)
check("沒有資源列", O.read_orbs([{"text": "222", "x": 0.85, "y": 0.08}]), None)
check("金幣只有一個逗號（百萬以下）", O.read_orbs([{"text": "74,505", "x": 0.85, "y": 0.118}, {"text": "5", "x": 0.86, "y": 0.082}]), 5)
check("寶珠上千有逗號", O.read_orbs([{"text": "74,505,800", "x": 0.85, "y": 0.118}, {"text": "1,204", "x": 0.85, "y": 0.082}]), 1204)

# 1b. 階級（上方中間圓圈）
check("A01 階級 107", O.read_rank(items("training/demo/iphone8/121738.vision.json")), 107)
check("A28 階級 102", O.read_rank(items("bond/live1122/small_orbs_222.vision.json")), 102)
check("B23 階級 59", O.read_rank(items("rewards/134640.vision.json")), 59)
check("沒有階級圓圈", O.read_rank([{"text": "107", "x": 0.5, "y": 0.106}]), None)

# 2. 記錄：連續兩張一樣才算；開始／中途變化／結束
with tempfile.TemporaryDirectory() as d:
    led = os.path.join(d, "orbs.json")
    msgs = []
    w = O.OrbWatch("A/01", "刷羈絆", log=msgs.append, ledger=led)
    hdr = lambda n: [{"text": "1,000,000", "x": 0.85, "y": 0.118}, {"text": str(n), "x": 0.85, "y": 0.082}]
    w.feed(hdr(18))                     # 只看到一次：不記
    check("一張不算", O.load(led), {})
    w.feed([])                          # 中間沒有資源列的畫面不打斷
    w.feed(hdr(18))
    w.feed(hdr(81))                     # 讀錯一張：不記
    w.feed(hdr(18))
    w.feed(hdr(20))
    w.feed(hdr(20))
    w.finish()
    rows = O.load(led)["A/01"]
    check("紀錄種類", [(r["kind"], r["n"]) for r in rows], [("start", 18), ("change", 20), ("end", 20)])
    check("變化寫日誌", msgs, ["寶珠 18 → 20（A/01）"])

    rk = os.path.join(d, "ranks.json")
    w3 = O.OrbWatch("A/03", "訓練冒險", ledger=led, ranks=rk)
    lv = lambda n: [{"text": "階級", "x": 0.5, "y": 0.09}, {"text": str(n), "x": 0.5, "y": 0.106}]
    w3.feed(lv(48))
    check("階級一張不算", O.load(rk), {})
    w3.feed(lv(48))
    check("階級兩張一樣才記", (O.load(rk).get("A/03") or {}).get("rank"), 48)
    w3.feed(lv(49)); w3.feed(lv(49))
    check("階級升了就更新", (O.load(rk).get("A/03") or {}).get("rank"), 49)

    w2 = O.OrbWatch("A/02", "x", ledger=led)
    w2.finish()
    check("沒讀到就不記", "A/02" in O.load(led), False)

# 3. 摘要：和昨天、7 天前比；48 小時內減少
now = time.mktime(time.strptime("2026-11-23 12:00:00", "%Y-%m-%d %H:%M:%S"))
rows = [{"t": "2026-11-10 10:00:00", "n": 5, "src": "a", "kind": "end"},
        {"t": "2026-11-22 21:00:00", "n": 30, "src": "a", "kind": "end"},
        {"t": "2026-11-23 09:00:00", "n": 28, "src": "簽到領獎", "kind": "change"},
        {"t": "2026-11-23 09:01:00", "n": 33, "src": "簽到領獎", "kind": "end"}]
s = O.summary(rows, now)
check("目前", s["n"], 33)
check("比昨天", s["d_day"], 3)
check("比 7 天前", s["d_week"], 28)
check("減少", [(x["from"], x["to"], x["src"]) for x in s["drops"]], [(30, 28, "簽到領獎")])
check("沒紀錄", O.summary([], now), {"n": None})
old = [{"t": "2026-11-04 02:00:00", "n": 47, "src": "帳號盤點", "kind": "baseline"},
       {"t": "2026-11-23 09:00:00", "n": 12, "src": "簽到領獎", "kind": "end"}]
s = O.summary(old, now)
check("盤點舊數字不報減少", s["drops"], [])
check("昨天沒讀到就不比昨天", s["d_day"], None)
check("7 天前用最後已知的數字", s["d_week"], -35)

if fails:
    print("FAIL")
    for f in fails:
        print("  " + f)
    sys.exit(1)
print("ALL TESTS PASSED")
