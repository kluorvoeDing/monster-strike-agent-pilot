"""怪物箱的強化頁不可以被當成結算（2026-12-22）：真圖離線重播，不碰手機。

新版（33.2.0）點「怪物」分頁直接進怪物箱，再點一隻就是強化頁；頁面上有「獲得經驗值」，以前 common.classify 判成 result，
自動流程誤入會去點 (0.5, 0.80)（靠近「重置／開始強化」）。現在叫 enhance：所有流程都只停、不點。真正的結算畫面一張都不能變。

真圖：tools/fixtures/ui_1222（iPhone 8、直放 iPad 裁出遊戲直條）、xs_1216/box_enhance、xs_1222/box_enhance_misread（「開姶強化」）、box/iphone7_enhance_luck、box/iphone7_level_full。

  python3 tools/test_enhance_nav.py
"""
import glob
import json
import os
import sys
import tempfile

for _k in ("MS_LOCK_DIR", "MS_SHOTS_DIR", "MS_TEAM_DIR"):       # 直接執行也不寫進正式的資料夾；要在 import 專案模組之前
    os.environ.setdefault(_k, tempfile.mkdtemp(prefix="ms_enhance_"))
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]
import no_phone  # noqa: E402
no_phone.install()
from ms.screens import common as S, coop as C, event as E, library as L, training as T  # noqa: E402
from ms.core import devices as D  # noqa: E402
import farm_coop as P  # noqa: E402
import friend_links as FL  # noqa: E402
import gacha_signin as GS  # noqa: E402
import rename_accounts as RN  # noqa: E402
import reward_screens as RW  # noqa: E402

FX = os.path.join(HERE, "fixtures")
MODS = {"common": S, "event": E, "library": L, "training": T, "coop": C}
FAILS = []


def check(name, ok, info=""):
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f" -> {info}"))
    if not ok:
        FAILS.append(name)


def load(n):
    with open(os.path.join(FX, n), encoding="utf-8") as f:
        d = json.load(f)
    return d["items"] if isinstance(d, dict) else d


busy = load("ui_1222/iphone8_enhance_loading.vision.json")
free = [i for i in busy if S.norm(i["text"]) != "連線中"]            # 改過：拿掉「連線中」（連線結束後就是這樣）
PAGES = {"iPhone 8（真圖拿掉「連線中」）": free, "iPad（真圖）": load("ui_1222/ipad_enhance_cropped.vision.json"),
         "iPhone XS（真圖）": load("xs_1216/box_enhance.vision.json"), "iPhone 7 舊版（真圖）": load("box/iphone7_enhance_luck.vision.json"),
         "iPhone 7 舊版等級已滿（真圖）": load("box/iphone7_level_full.vision.json")}

# ---------- 分類 ----------
for n, it in PAGES.items():
    got = {k: m.classify(it) for k, m in MODS.items()}
    check(f"{n}：每個模組都判成 enhance", set(got.values()) == {"enhance"}, got)
got = {k: m.classify(busy) for k, m in MODS.items()}
check("iPhone 8 真圖疊著「連線中」：照舊是 loading（只等）", set(got.values()) == {"loading"}, got)
for lost in ("育成", "素材自動選擇", "開始強心", "所需金幣"):          # 改過：漏讀其中一個
    it = [i for i in free if S.norm(i["text"]) != lost]
    check(f"漏讀「{lost}」還是 enhance", S.classify(it) == "enhance", S.classify(it))

# ---------- 每個流程、各種進度：只停、不點 ----------
TGT = E.load_stage("xmas_king")
LIB_T = dict(id="lib_sweep", name="追憶書庫 掃蕩 · 極", difficulty="極", source="library_sweep", list_kw=(), title_kw="",
             filter_traps=["無陷阱"], allow_traps=[], check_traps=True)          # 同 test_library_unified_nav
PROFILE = D.PROFILES["iphone8"]["library"]
STATES = {"剛開始": {}, "看過主選單": {"seen_home": True}, "已出擊": {"sortie": True, "seen_home": True}, "打完": {"battled": True}, "過關": {"battled": True, "cleared": True},
          "打輸": {"battled": True, "defeated": True}, "羈絆打完等離開": {"battled": True, "finished": True, "quick_exit": True, "fruit_done": True},
          "轉蛋頁返回中": {"gacha_return": 1}}
BUSY_OK = {"wait"}                        # 疊著「連線中」：等


def flows(st):
    """(流程名稱, 呼叫 → 動作)。mem 每次新的。"""
    acc = {"target": dict(TGT), "dev": "iphone8"}
    lib = {"target": dict(LIB_T), "dev": "iphone8", "lib_layout": PROFILE}
    host = {"target": dict(TGT), "role": "host", "host_name": "K2", "ready": True}
    join = {"target": dict(TGT), "role": "join", "host_name": "K2"}
    yield "訓練冒險", lambda it: T.step(T.classify(it), it, dict(st, acc=dict(acc)))
    yield "活動冒險", lambda it: E.step(E.classify(it), it, dict(st, acc=dict(acc)))
    yield "書庫掃蕩", lambda it: L.step(L.classify(it), it, dict(st, acc=dict(lib)))
    yield "連線房主", lambda it: C.step(C.classify(it), it, dict(st, acc=dict(host)))
    yield "連線加入", lambda it: C.step(C.classify(it), it, dict(st, acc=dict(join)))
    yield "刷羈絆加入", lambda it: S.joiner_step(S.classify(it), it, dict(st, dev="iphone8"))
    yield "刷羈絆房主", lambda it: S.host_step(S.classify(it), it, dict(st, dev="ipad"), 3)
    yield "加好友", lambda it: FL.link_step(it, dict(st, dev="iphone8"))
    yield "領獎", lambda it: RW.rewards_step(it, dict(st, dev="iphone8"))
    if "gacha_return" not in st:          # 已知例外：這兩支在「轉蛋頁返回中」會先點底部「主選單」（不看是哪一頁），下面另外驗
        yield "任選徽章簽到", lambda it: GS.signin_step(it, dict(st, dev="iphone8"))
        yield "改暱稱", lambda it: RN.rename_step(it, dict(st, dev="iphone8"), "A99")
    # hero_check 沒有自己的規則：走 T.classify＋T.step（同「訓練冒險」）


for s, st in STATES.items():
    for n, it in PAGES.items():
        bad = {}
        for f, fn in flows(st):
            a = fn(it)
            if a["kind"] != "stop":
                bad[f] = a
        check(f"{n}、{s}：每個流程都停、不點", not bad, bad)
    if s != "轉蛋頁返回中":                # 連線中在轉蛋頁返回中會點底部「主選單」：原本就這樣，不在這次範圍
        bad = {f: a for f, fn in flows(st) for a in [fn(busy)] if a["kind"] not in BUSY_OK | {"stop"}}
        check(f"iPhone 8 疊著「連線中」、{s}：每個流程都不點", not bad, bad)
for n, it in PAGES.items():          # 已知例外：只會點底部「主選單」分頁，不會點到強化頁上的東西
    acts = [GS.signin_step(it, {"gacha_return": 1, "dev": "iphone8"}), RN.rename_step(it, {"gacha_return": 1, "dev": "iphone8"}, "A99")]
    check(f"{n}：簽到、改暱稱在轉蛋頁返回中只點底部「主選單」（已知例外）", all(a["kind"] == "stop" or (a["kind"] == "tap" and a["x"] < 0.13 and a["y"] >= 0.9) for a in acts), acts)
check("連線：停在強化頁不算「在選單上」，不會把遊戲留著", "enhance" not in P.KEEP_OK and "enhance" not in C.MENU_SCREENS)

# ---------- 全部真實畫面：只有強化頁變了，結算一張都沒變 ----------
WANT = {"xs_1222/box_enhance_misread.vision.json", "box/iphone7_enhance_luck.vision.json", "box/iphone7_level_full.vision.json", "xs_1216/box_enhance.vision.json",
        "ui_1222/ipad_enhance_cropped.vision.json"}
real_page, n_all, n_result, hit, moved = S.enhance_page, 0, 0, set(), []
for p in sorted(glob.glob(os.path.join(FX, "**", "*.json"), recursive=True)):
    rel = os.path.relpath(p, FX)
    try:
        it = load(rel)
        if not (isinstance(it, list) and it and all(isinstance(i, dict) and "text" in i and "x" in i and "y" in i for i in it)):
            continue
    except (ValueError, KeyError, OSError):
        continue
    now = S.classify(it)
    S.enhance_page = lambda items: False          # 沒有這條規則時判成什麼
    old = S.classify(it)
    S.enhance_page = real_page
    n_all += 1
    n_result += now == "result"
    if now == "enhance":
        hit.add(rel)
    elif now != old:
        moved.append((rel, old, now))
check(f"掃 {n_all} 張真實畫面：判成 enhance 的剛好是那幾張強化頁", n_all > 2000 and hit == WANT, sorted(hit ^ WANT))
check(f"其他畫面的分類都沒變（結算 {n_result} 張）", not moved and n_result >= 60, moved[:5] or n_result)
check("沒有碰手機", no_phone.HITS == [], no_phone.HITS)

print(f"\n{'全部通過' if not FAILS else f'失敗 {len(FAILS)} 項：' + '、'.join(FAILS)}")
sys.exit(1 if FAILS else 0)
