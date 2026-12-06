"""
節奏報告：讀 pace.jsonl（每次點擊後「幾秒、看了幾張畫面才變」），列出每台、每個步驟的統計與目前的等待秒數。
不碰手機。  python3 tools/pace_report.py [裝置]
"""
import collections
import json
import os
import statistics
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
rows = []
try:
    for line in open(os.path.join(ROOT, "pace.jsonl"), encoding="utf-8"):
        rows.append(json.loads(line))
except OSError:
    print("還沒有量測紀錄（pace.jsonl）")
    sys.exit(0)
try:
    table = json.load(open(os.path.join(ROOT, "pace.json"), encoding="utf-8"))
except (OSError, ValueError):
    table = {}
only = sys.argv[1] if len(sys.argv) > 1 else None
by = collections.defaultdict(list)
for r in rows:
    if not only or r["dev"] == only:
        by[(r["dev"], r["step"])].append(r)
print(f"{'裝置':<9}{'次數':>5}{'中位秒':>7}{'最慢秒':>7}{'一次到位':>8}{'沒反應':>6}{'目前等待':>8}  步驟")
total = collections.Counter()
for (dev, step), rs in sorted(by.items(), key=lambda kv: (kv[0][0], -sum(r["dt"] for r in kv[1]))):
    ok = [r for r in rs if r["changed"]]
    dts = [r["dt"] for r in ok] or [0]
    first = sum(1 for r in ok if r["looks"] == 1)
    total[dev] += sum(r["dt"] for r in rs)
    cur = table.get(dev, {}).get(step)
    print(f"{dev:<11}{len(rs):>5}{statistics.median(dts):>9.2f}{max(dts):>9.2f}{first / max(len(ok), 1):>11.0%}"
          f"{len(rs) - len(ok):>8}{(f'{cur:.2f}' if cur else '預設'):>11}  {step}")
for dev, t in total.items():
    print(f"\n{dev}：點擊後等畫面合計 {t / 60:.1f} 分鐘")
