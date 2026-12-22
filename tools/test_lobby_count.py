"""
房主數房間裡有幾個人（ms/screens/common.lobby_joined）：每一列看「nP 標籤或玩家名字」，不只數標籤。
2026-12-22 iPad 直放：綠色「3P」整個讀不到，三台都在房裡卻數成 1／2，等 120 秒才開始、人數還記錯。

  python3 tools/test_lobby_count.py
"""
import glob
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from ms.core.devices import GAME_RECTS  # noqa: E402
from ms.screens import common as S  # noqa: E402

F = os.path.join(ROOT, "tools", "fixtures")
FAILS = []


def check(name, cond, detail=""):
    print(("ok  " if cond else "FAIL"), name, "" if cond else detail)
    if not cond:
        FAILS.append(name)


def load(p, dev):
    it = json.load(open(p, encoding="utf-8"))
    it = it if isinstance(it, list) else it["items"]
    x0, y0, x1, y1 = GAME_RECTS[dev]
    return [dict(i, x=(i["x"] - x0) / (x1 - x0), y=(i["y"] - y0) / (y1 - y0)) for i in it if x0 <= i["x"] <= x1]


LABEL = lambda i: re.fullmatch(r"[2-4Z]P", S.norm(i["text"]).upper())
old = lambda items: sum(1 for i in items if LABEL(i))
OPEN = lambda i: "受理中" in i["text"]
it = load(os.path.join(F, "bond", "lobby_1222", "ipad_portrait_3p_label_missing.vision.json"), "ipad")
check("真圖：3P 標籤讀不到，舊的數法是 1", old(it) == 1, old(it))
check("真圖：A03、A28 都在 -> 2 人", S.lobby_joined(it, "ipad") == 2, S.lobby_joined(it, "ipad"))
a = S.host_step(S.classify(it), it, {"dev": "ipad"}, 2)
check("真圖：2 人到齊，開始", a["kind"] == "tap" and "2 人到齊，開始" in a["why"], a)
m = {"dev": "ipad"}
S.host_step("lobby", it, m, 3)
check("真圖：人數記成 2（ROOM players＝3）", m["joined_count"] == 2, m)

# 所有房間真圖（橫放 iPad、iPhone 7／8、主手機；0～3 個加入者）
MORE = {"ipad/058": 1, "main16pm/150": 2}      # 標籤還沒出現／讀不到，但名字看得到：新的數法才對
n = {}
for p in sorted(set(glob.glob(os.path.join(F, "bond", "**", "*.vision.json"), recursive=True) + glob.glob(os.path.join(F, "coop*", "**", "*.vision.json"), recursive=True))):
    rel = p[len(F) + 1:-len(".vision.json")]
    dev = next((d for d in ("ipad", "iphone8", "iphone7", "main16pm", "main") if d in rel), "ipad" if "host_nav" in rel else None)
    if not dev or "lobby_1222" in rel:
        continue
    dev = "main16pm" if dev == "main" else dev
    items = load(p, dev)
    if S.classify(items) != "lobby":
        continue
    if not any(S.norm(i["text"]).upper() in ("1P", "IP") for i in items) and not rel.endswith("main16pm/150"):
        continue                    # 還在載入／變更順序的過場：host_step 不數
    key = "/".join(rel.split("/")[-2:])
    want = MORE.get(key, old(items))
    got = S.lobby_joined(items, dev)
    n[want] = n.get(want, 0) + 1
    if got != want:
        check(f"{rel}：{want} 人", False, got)
    # 名字都在、標籤全部漏讀 -> 人數一樣（名字有讀到的圖）；「受理中」漏讀 -> 不會多算
    if got != S.lobby_joined([i for i in items if not OPEN(i)], dev):
        check(f"{rel}：「參加者受理中」漏讀也不會多算", False, S.lobby_joined([i for i in items if not OPEN(i)], dev))
    for bad in ("參加者受埋中", "加者受理中", "；参加者受理", "參加者受理申"):
        x = [dict(i, text=bad) if OPEN(i) else i for i in items]
        if S.lobby_joined(x, dev) != got:
            check(f"{rel}：「受理中」讀成「{bad}」也不算有人", False, S.lobby_joined(x, dev))
    if S.lobby_joined([i for i in items if not LABEL(i)], dev) > got:
        check(f"{rel}：標籤漏讀不會多算", False)
check(f"房間真圖人數都對：{dict(sorted(n.items()))}（人數：張數）", sum(n.values()) >= 60 and {0, 1, 2, 3} <= set(n), n)
from ms.screens import coop as C  # noqa: E402
from ms.core import devices as D  # noqa: E402
xl = load(os.path.join(F, "bond", "live1222", "iphonexs_lobby4p.vision.json"), "iphonexs")
check("XS 房間真圖（2 人加入）：標籤漏讀也照名字數", S.lobby_joined(xl, "iphonexs") == 2 and S.lobby_joined([i for i in xl if not LABEL(i)], "iphonexs") == 2)
# 連線（farm_coop）用同一套：房間、「最終確認」框
n = 0
for p in sorted(glob.glob(os.path.join(F, "coop*", "**", "*.vision.json"), recursive=True)):
    dev = next((d for d in ("ipad", "iphone8", "iphone7", "main16pm") if d in p), None)
    items = load(p, dev) if dev else []
    if dev and S.classify(items) == "lobby" and (any(LABEL(i) for i in items) or "host_lobby" in p or "first" in p):
        n += 1
        if C.joined_count(items, dev) != old(items):
            check(f"連線 {os.path.basename(p)}：{old(items)} 人", False, C.joined_count(items, dev))
check(f"連線房間真圖 {n} 張人數不變", n >= 9, n)
check("連線：直放 iPad 3P 標籤漏讀 -> 2 人", C.joined_count(it, "ipad") == 2)
m = {"acc": {"target": {}, "joiners": 2, "ready": True, "host_name": "K2"}, "dev": "ipad"}
acts = [C.host_step("lobby", it, m) for _ in range(2)]
check("連線：直放 iPad 3P 標籤漏讀 -> 兩張後按開始", acts[-1]["kind"] == "tap" and acts[-1]["why"] == C.START_WHY, acts)
cf = load(os.path.join(F, "coop", "ipad_start_confirm.vision.json"), "ipad")
no_label = [i for i in cf if not LABEL(i)]
check("最終確認框的字（最終確認、將以目前的成員…）不會被算成玩家", C.joined_count(cf, "ipad") == 2 and C.joined_count(no_label, "ipad") == 1, (C.joined_count(cf, "ipad"), C.joined_count(no_label, "ipad")))
four = load(os.path.join(F, "bond", "live1106", "main16pm_lobby4p.vision.json"), "main16pm")
check("4 人房、標籤全部讀不到：照名字也是 3 人加入", S.lobby_joined([i for i in four if not LABEL(i)], "main16pm") == 3)
check("裝置不知道（沒有列位置）：照舊只數標籤", S.lobby_joined(four, None) == 3 and S.lobby_joined([i for i in four if not LABEL(i)], None) == 0)
print("全部通過" if not FAILS else f"失敗 {len(FAILS)} 項")
sys.exit(1 if FAILS else 0)
