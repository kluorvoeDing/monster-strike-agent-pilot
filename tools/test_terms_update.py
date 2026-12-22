"""
登入時的「更新確認」（使用規約／隱私政策有更新）：小帳按「同意」（使用者 2026-12-22 明確同意），主手機、iPad 停下來等使用者自己按。
真圖：tools/fixtures/terms_1222（12/22 iPhone 8、iPhone XS 換帳號登入時）。

  python3 tools/test_terms_update.py
"""
import os
import tempfile
for _k in ("MS_LOCK_DIR", "MS_SHOTS_DIR", "MS_CONSOLE_DATA"):       # 要在 import 專案模組之前
    os.environ[_k] = tempfile.mkdtemp(prefix="ms_test_")
import json
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "tools"), ROOT]
import no_phone  # noqa: E402
no_phone.install()
import farm_bond as FB  # noqa: E402
import friend_links as FL  # noqa: E402
import gacha_signin as GS  # noqa: E402
import rename_accounts as RN  # noqa: E402
from ms.screens import common as S, coop as C, event as E, library as L, training as T  # noqa: E402

FAILS = []
FB.log = lambda m: None


def check(name, cond, detail=""):
    print(("ok  " if cond else "FAIL"), name, "" if cond else detail)
    if not cond:
        FAILS.append(name)


IT = {d: json.load(open(os.path.join(ROOT, "tools", "fixtures", "terms_1222", f"{d}.vision.json"), encoding="utf-8")) for d in ("iphone8", "iphonexs")}
Y = {"iphone8": 0.7324, "iphonexs": 0.6767}
no = lambda items, *ts: [i for i in items if i["text"] not in ts]
put = lambda items, a, b: [dict(i, text=b) if i["text"] == a else i for i in items]


def agreed(a, d):
    return a["kind"] == "tap" and abs(a["x"] - 0.5) < 0.01 and abs(a["y"] - Y[d]) < 0.002 and "規約更新：同意" in a["why"]


A28 = "1 羈絆主力/A28 (010160767)"
for d, it in IT.items():
    sc = S.classify(it)
    a = S.joiner_step(sc, it, {"dev": d, "account": "A05"})
    check(f"{d} 真圖 -> terms_update、點中間的「同意」", sc == "terms_update" and agreed(a, d), (sc, a))
    check(f"{d}：日誌寫是哪個帳號", "規約更新：同意（A05）" in a["why"], a["why"])
    for dev in ("ipad", "main16pm", None):
        for step in (S.joiner_step, lambda s, i, m: S.host_step(s, i, m, 2)):
            a = step(sc, it, {"dev": dev})
            check(f"{d} 畫面、裝置 {dev} -> 停，不點", a["kind"] == "stop" and "自己按" in a["why"], a)
    # 其他用小帳登入的流程（訓練、英雄神殿、活動、書庫、連線、改暱稱、好友、簽到）
    for name, cls, step in (("訓練／英雄神殿", T.classify, T.step), ("活動", E.classify, E.step), ("書庫", L.classify, L.step)):
        for seen in ({}, {"seen_home": True}):
            tgt = E.load_stage("lib_notrap") if name == "書庫" else {}
            m = dict({"acc": {"dev": d, "my_name": "A05", "target": tgt, "key": A28}, "dev": d}, **seen)      # key：farm_event 一定會帶（lib_notrap 是重打，只限 A28）
            a = step(cls(it), it, m)
            check(f"{d} {name}（{'選單後' if seen else '剛登入'}）-> 同意", cls(it) == "terms_update" and agreed(a, d), (cls(it), a))
            if name == "書庫":
                m["acc"].pop("key")
                a = step(cls(it), it, m)
                check(f"{d} 書庫重打（{'選單後' if seen else '剛登入'}）、不知道帳號 -> 停，不點", a["kind"] == "stop" and "A28" in a["why"], a)
    m = {"acc": {"role": "join", "target": {}, "my_name": "A05"}, "dev": d}
    a = C.step(C.classify(it), it, m)
    check(f"{d} 連線 -> 同意", agreed(a, d), (C.classify(it), a))
    for name, mod in (("改暱稱", RN), ("好友連結", FL), ("簽到", GS)):
        sc2 = mod.screen_of(it)
        check(f"{d} {name}：畫面判成 terms_update", sc2 == "terms_update", sc2)

it = IT["iphone8"]
for name, bad in (("只有「不同意」讀得到", no(it, "同意")), ("「同意」讀成「不同意」", put(it, "同意", "不同意")), ("沒有「不同意」", no(it, "不同意")),
                  ("沒有「使用規約」鈕", no(it, "使用規約")), ("缺標題", no(it, "更新確認")), ("標題不對", put(it, "更新確認", "確認事項")),
                  ("內文沒有隱私政策", [dict(i, text=i["text"].replace("隱私政策", "○○")) for i in it]),
                  ("三顆鈕不在同一排", [dict(i, y=i["y"] - 0.05) if i["text"] == "同意" else i for i in it]),
                  ("「同意」不在中間", [dict(i, x={"同意": 0.757, "不同意": 0.5}.get(i["text"], i["x"])) for i in it]),
                  ("寶珠字樣", it + [{"text": "使用寶珠1個", "x": 0.5, "y": 0.66}]), ("寶珠（單獨兩個字）", it + [{"text": "寶珠", "x": 0.5, "y": 0.66}]),
                  ("購買", it + [{"text": "購買", "x": 0.5, "y": 0.66}]), ("付費", it + [{"text": "同意後開始付費", "x": 0.5, "y": 0.66}])):
    kinds, m = [], {"dev": "iphone8"}
    for _ in range(3):
        kinds.append(S.joiner_step(S.classify(bad), bad, m))
    near = lambda a: a["kind"] == "tap" and a["y"] > 0.60
    red = any(w in name for w in ("寶珠", "購買", "付費"))
    check(f"改過文字：{name} -> 不點{'、停（全部）' if red else ''}", not any(near(a) for a in kinds) and (not red or kinds[0]["kind"] == "stop" and kinds[0].get("fatal")), (S.classify(bad), kinds))
for name, bad in (("只有「不同意」讀得到", no(it, "同意")), ("缺標題", no(it, "更新確認"))):
    m, ks = {"dev": "iphone8"}, []
    for _ in range(20):
        ks.append(S.joiner_step(S.classify(bad), bad, m)["kind"])
    check(f"{name}：先等、一直這樣就停；不會被當成開場動畫點中央", set(ks[:5]) == {"wait"} and "stop" in ks and "tap" not in ks, ks)

# 點完等畫面變；最多點 3 次
m, t0, real = {"dev": "iphone8"}, time.time(), time.time
seq = []
for k in range(40):
    time.time = lambda k=k: t0 + k
    seq.append((S.common_step("terms_update", it, m) or {}).get("kind"))
    if seq[-1] == "stop":
        break
time.time = real
check("還在這個框：隔幾秒才再點、最多點 3 次、之後停", seq.count("tap") == 3 and seq[-1] == "stop" and seq[1] == seq[2] == "wait", seq)
check("換帳號（新的一場）重新算", agreed(S.common_step("terms_update", it, {"dev": "iphone8"}) or {"kind": ""}, "iphone8"))


# 整套：刷羈絆小帳登入
class Dev:
    name, last_png, cheap_look, rect = "iphone8", "", True, (0, 0, 1, 1)
    def __init__(self):
        self.taps, self.k = [], 0
    def look(self):
        self.k += 1
        if self.k > 12:
            FB.STOP.set()
        return [] if self.taps else IT["iphone8"]
    def tap(self, x, y, why):
        self.taps.append((x, y, why))
    def keep(self, t):
        return t


FB.set_status, sl = (lambda *a, **k: None), time.sleep
time.sleep = lambda s: None
d = Dev()
try:
    FB.play_round(d, "small", [2], my_name="A05")
except FB.RoundFailed:
    pass
time.sleep = sl
FB.STOP.clear()
check("刷羈絆小帳登入跳出來：第一下就點「同意（A05）」，不點中央", d.taps and "同意（A05）" in d.taps[0][2] and abs(d.taps[0][1] - Y["iphone8"]) < 0.002, d.taps)
print("全部通過" if not FAILS else f"失敗 {len(FAILS)} 項")
sys.exit(1 if FAILS else 0)
