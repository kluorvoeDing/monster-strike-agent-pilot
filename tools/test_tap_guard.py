"""連點沒進展即停（ms/battle/tap_guard.py，接在 ms/battle/loop._play_stage 點擊前）的離線測試。不碰手機。

計數語意：check() 在「要點的那一下」送出前判斷；觸發的那一下不送出。
  同一點：第 5 次要點時停（實際送出 4 次）；兩點交替：第 10 次（第 5 輪最後一下）要點時停（實際送出 9 次）。

1. 同一點連點：第 5 次停、前 4 次不停；why 帶變動數字（第 n 次）仍算同一點。
2. 真實日誌重播：tools/fixtures/live_1208_r2/ipad_filter_loop.log（2026-12-08 iPad 書庫篩選兩點交替 6 輪，靠人工停）。
   screen 依 why 開頭對應（主選單→home、冒險分類→quest_grid、書庫列表→lib_list、篩選→lib_filter），篩選的第 10 下停。
   另外用 iPad 書庫真實畫面 tools/fixtures/library_ipad/08_reward_menu（獎勵選單開著）與 09_reward_set（關著）確認
   ms.screens.library.classify 兩種都判 lib_filter：選單開關不會換 screen，保護在實機才攔得到。
3. 正常多步篩選（同一 screen 依序點不同按鈕、含 A→B→A→B 4 輪）不誤停。
4. screen 換了（含沒點擊的等待畫面）就重置。
5. 豁免情境：連線錯誤重試 9 次／OK 12 次、徽章滿 12 次、階級提升 8 次、開場動畫、結算（完全豁免）；
   放寬門檻（RELAXED_LIMIT＝12）：公告／OK 彈窗（info_popup、popup）、打輸（defeat）同一點第 12 下、交替第 12 輪才停；
   不需豁免但次數在門檻內的：顯示模式 6 次（3 輪交替）、程式錯誤 4 次、體力罐 3 次、EXTRA CHANCE 放棄 3 次。
6. 接線（play_stage + 假裝置＋假時鐘）：真的丟 RoundFailed、有存圖（keep "tap_loop"）、實際送出次數符合語意；
   OCR 文字每張都在跳（舊的 same_tap 攔不到）也照樣攔；真實日誌整段重播在第 12 下（篩選第 10 下）之前停。
"""
import os
import re
import sys
import tempfile
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("MS_SHOTS_DIR", tempfile.mkdtemp(prefix="ms_shots_"))   # 不寫進真正的 shots.jsonl／runs.jsonl
import json  # noqa: E402

from ms.battle import tap_guard as TG  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("ok  " if cond else "FAIL"), name, detail)
    if not cond:
        FAILS.append(name)


def run(seq, guard=None):
    """seq：("see", screen) 或 (screen, x, y, why)。回傳（第幾下要點時停〔1 起算，只算點擊〕或 None、原因）。"""
    g = guard or TG.TapGuard()
    n = 0
    for s in seq:
        if s[0] == "see":
            g.observe(s[1])
            continue
        n += 1
        why = g.check(*s)
        if why:
            return n, why
    return None, ""


# ---------- 1. 同一點連點 ----------
A = ("lib_filter", 0.781, 0.654, "篩選：打開初次過關獎勵選單")
B = ("lib_filter", 0.783, 0.606, "篩選：初次過關獎勵選「獎勵未領取」")
at, why = run([A] * 8)
check("同一點：第 5 次要點時停（前 4 次不停）", at == 5, (at, why))
check("同一點：原因寫出座標、why、screen", "0.781" in why and "0.654" in why and "打開初次過關獎勵選單" in why and "lib_filter" in why, why)
check("同一點：4 次不停", run([A] * 4)[0] is None)
at, _ = run([("home", 0.5, 0.785, f"主選單：冒險（第 {k} 次）") for k in range(1, 9)])
check("同一點：why 帶變動數字仍算同一點（key 不含 why），第 5 次停", at == 5, at)
at, _ = run([("home", 0.501, 0.781, "x"), ("home", 0.499, 0.784, "x")] * 4)
check("同一點：座標四捨五入到 0.01 內抖動算同一點", at == 5, at)

# ---------- 2. 真實日誌重播 ----------
LOG = os.path.join(ROOT, "tools", "fixtures", "live_1208_r2", "ipad_filter_loop.log")
PREFIX = {"主選單": "home", "冒險分類": "quest_grid", "書庫列表": "lib_list", "篩選": "lib_filter"}
taps = []
for line in open(LOG, encoding="utf-8"):
    m = re.search(r"-> tap \(([\d.]+), ([\d.]+)\) (\S+)", line)
    if m:
        why_ = m.group(3)
        taps.append((PREFIX[re.split(r"[：（]", why_)[0]], float(m.group(1)), float(m.group(2)), why_))
filt = [t for t in taps if t[0] == "lib_filter"]
check("真實日誌：讀到 15 次點擊，其中篩選 12 次、兩點交替", len(taps) == 15 and len(filt) == 12
      and all(t[1:3] == filt[k % 2][1:3] for k, t in enumerate(filt)), (len(taps), len(filt)))
at, why = run(taps)
check("真實日誌：在全部第 13 下（篩選第 10 下＝第 5 輪）要點時停", at == 13, (at, why))
check("真實日誌：原因寫出兩個座標與 why", "交替" in why and "0.781, 0.654" in why and "0.783" in why and "0.606" in why
      and "打開初次過關獎勵選單" in why and "獎勵未領取" in why, why)
check("真實日誌：篩選只點 9 下（4 輪半）不停", run(filt[:9])[0] is None)
from ms.screens import library as LIB  # noqa: E402   只讀 classify，不改
_LI = lambda n: json.load(open(os.path.join(ROOT, "tools", "fixtures", "library_ipad", n + ".json"), encoding="utf-8"))
_sc = [LIB.classify(_LI(n)) for n in ("04_filter", "06_diff_menu", "08_reward_menu", "09_reward_set")]
check("真實畫面：iPad 篩選面板（選單開／關）都判 lib_filter（選單開關不換 screen，保護在實機攔得到）",
      set(_sc) == {"lib_filter"}, _sc)

# ---------- 3. 正常多步導航不誤停 ----------
F = "lib_filter"
normal = [(F, 0.30, 0.40, "篩選：陷阱選「傳送」"), (F, 0.78, 0.55, "篩選：打開難度選單"), (F, 0.78, 0.50, "篩選：難度選「極」"),
          (F, 0.781, 0.654, "篩選：打開初次過關獎勵選單"), (F, 0.783, 0.606, "篩選：初次過關獎勵選「獎勵未領取」"),
          (F, 0.50, 0.88, "篩選：決定")]
check("正常篩選：依序點不同按鈕不停", run(normal)[0] is None)
check("正常篩選：A→B→A→B 交替 4 輪（8 下）不停", run([A, B] * 4)[0] is None)
check("正常篩選：A→B→A 之後換點別的、再 A→B 不停", run([A, B, A, B, A, normal[0], A, B, A, B, A])[0] is None)
check("正常篩選：同一點 4 下之後換點別的、再同一點 4 下不停", run([A] * 4 + [B] + [A] * 4)[0] is None)
check("正常篩選：三個按鈕輪流（不是兩點交替）不停", run([A, B, normal[0]] * 6)[0] is None)
at, _ = run([A, B] * 4 + [A, A])
check("交替中斷成同一點：交替不算、同一點從頭算", at is None)

# ---------- 4. screen 換了就重置 ----------
check("同一點 4 下 → 換到別的 screen（等待畫面）→ 回來再 4 下不停",
      run([A] * 4 + [("see", "loading"), ("see", F)] + [A] * 4)[0] is None)
check("交替 4 輪 → 看到一張別的 screen → 再交替 4 輪不停",
      run([A, B] * 4 + [("see", "lib_list"), ("see", F)] + [A, B] * 4)[0] is None)
check("只是同一個 screen 再看一張（等待）不重置：同一點中間夾等待，第 5 下照停",
      run([A, A, ("see", F), A, ("see", F), A, A])[0] == 5)
check("點擊本身的 screen 不同也重置（check 會先 observe）", run([A] * 4 + [("lib_list", 0.781, 0.654, "x")] + [A] * 4)[0] is None)

# ---------- 5. 豁免情境不誤停 ----------
check("連線錯誤〔重試〕9 次（同一點、視窗一直在）不停",
      run([("conn_error", 0.3, 0.6, f"連線錯誤：重試（第 {k} 次，不點放棄）") for k in range(1, 10)])[0] is None)
check("連線錯誤 OK 12 次不停", run([("conn_error", 0.5, 0.62, "conn_error：OK")] * 12)[0] is None)
check("徽章滿：關閉 12 次不停", run([("badge_full", 0.7, 0.65, "徽章滿了：關閉（不交換）")] * 12)[0] is None)
check("階級提升：點 (0.5, 0.8) 8 次不停", run([("rank_up", 0.5, 0.8, "階級提升：點畫面關掉")] * 8)[0] is None)
for _s, _w in (("info_popup", "info_popup：OK"), ("popup", "popup：OK"), ("defeat", "打輸：奇蹟罐（否）")):
    _t = (_s, 0.5, 0.65, _w)
    check(f"放寬門檻 {_s}：同一點 11 下不停", run([_t] * 11)[0] is None)
    at, why = run([_t] * 20)
    check(f"放寬門檻 {_s}：同一點第 12 下停", at == 12 and _s in why, (at, why))
    _u = (_s, 0.3, 0.8, _w + "２")
    check(f"放寬門檻 {_s}：交替 11 輪半（23 下）不停", run(([_t, _u] * 12)[:23])[0] is None)
    at, why = run([_t, _u] * 15)
    check(f"放寬門檻 {_s}：交替第 12 輪（第 24 下）停", at == 24 and "交替" in why, (at, why))
check("放寬門檻只限這三種：一般畫面照 5 下停", run([("lib_list", 0.5, 0.65, "x")] * 12)[0] == 5)
check("開場動畫：點中央 10 次不停", run([("unknown", 0.5, 0.55, "開場動畫：點中央跳過")] * 10)[0] is None)
check("結算：點畫面跳過／OK 10 次不停", run([("result", 0.5, 0.8, "結算：點畫面跳過")] * 10)[0] is None)
check("結算後的動畫 10 次不停", run([("unknown", 0.5, 0.8, "結算後的動畫（運極達成等）：點畫面跳過")] * 10)[0] is None)
check("豁免的點擊不記入也不打斷歷史：同一點 3 下 + 開場動畫 + 同一點 2 下，第 5 下（不含豁免）停",
      run([("unknown", 0.4, 0.4, "x")] * 3 + [("unknown", 0.5, 0.55, "開場動畫：點中央跳過")] + [("unknown", 0.4, 0.4, "x")] * 2)[0] == 6)
check("顯示模式：一覽／確定交替 6 次（3 輪，common_step 上限）不停",
      run([("display_mode", 0.27, 0.40, "選擇顯示模式：選左邊「一覽」"), ("display_mode", 0.5, 0.82, "選擇顯示模式：確定（一覽）")] * 3)[0] is None)
check("程式發生錯誤：重試 4 次（上限）不停", run([("app_error", 0.5, 0.6, f"程式發生錯誤：重試（第 {k} 次）") for k in range(1, 5)])[0] is None)
check("體力罐 3 次（上限）不停", run([("stamina", 0.5, 0.6, f"體力回復：用體力罐（持有 9 個，這一場第 {k} 次）") for k in range(1, 4)])[0] is None)
check("EXTRA CHANCE 放棄 3 次（EXTRA_TAP_MAX）不停", run([("extra_chance", 0.7, 0.6, "EXTRA CHANCE：放棄")] * 3)[0] is None)
check("豁免／放寬清單與規則一致", set(TG.EXEMPT_SCREENS) == {"conn_error", "badge_full", "rank_up"}
      and set(TG.RELAXED_SCREENS) == {"info_popup", "popup", "defeat"} and TG.RELAXED_LIMIT == 12
      and TG.EXEMPT_WHY == ("開場動畫", "結算") and TG.SAME_TAP_LIMIT == 5 and TG.ALT_ROUNDS == 5)

# ---------- 6. 接線：play_stage + 假裝置 + 假時鐘 ----------
from ms.battle import loop as BL  # noqa: E402
from ms.battle import shot_log  # noqa: E402

shot_log.DIR = tempfile.mkdtemp()
BL.EYES_DIR = tempfile.mkdtemp()


class NoPacer:
    def __init__(self, *a, **k):
        pass

    def looked(self, key):
        pass

    def tapped(self, why, key):
        return 0.0


class Clock:
    def __init__(self):
        self.t = 1_000_000.0

    def time(self):
        return self.t

    def sleep(self, s):
        self.t += max(0.0, s)


class FakeDev:
    name, can_switch, cheap_look, settle, last_png = "ipad", False, True, 0.0, ""

    def __init__(self, frames, clock):
        self.frames, self.i, self.taps, self.kept, self.clock = frames, 0, [], [], clock

    def look(self):
        self.clock.t += 3.0                     # 每張畫面隔 3 秒：超過 2.5 秒防重點
        fr = self.frames[min(self.i, len(self.frames) - 1)]
        self.i += 1
        # OCR 文字每張都不一樣（模擬下拉選單開關讓文字跳）：舊的 same_tap 看 OCR 沒變才累加，攔不到
        return [{"text": f"{fr['screen']}{self.i}", "x": 0.5, "y": 0.5, "w": 0.1, "h": 0.02}]

    def keep(self, tag):
        self.kept.append(tag)
        return ""

    def tap(self, x, y, why):
        self.taps.append((round(x, 3), round(y, 3), why))

    def drag(self, a, b, ms, why):
        raise AssertionError("不該拉弓")

    def aspect(self):
        return 3 / 4


def play(frames):
    """frames：[{screen, act}]，每張畫面依序播放。回傳（結果或例外, dev）。"""
    clock = Clock()
    dev = FakeDev(frames, clock)
    cur = {}

    def classify(items):
        cur["f"] = frames[min(dev.i - 1, len(frames) - 1)]
        return cur["f"]["screen"]

    def step(screen, items, mem):
        return cur["f"]["act"]

    scr = types.SimpleNamespace(classify=classify, step=step)
    saved = (BL.time, BL.R.Pacer)
    BL.time, BL.R.Pacer = clock, NoPacer
    try:
        r = BL.play_stage(dev, {}, "", screens=scr, timeout_s=3600, stopped_fn=lambda: False, log_fn=lambda m: None)
    except BL.RoundFailed as e:
        r = e
    finally:
        BL.time, BL.R.Pacer = saved
    return r, dev


tap_ = lambda s, x, y, why: {"screen": s, "act": {"kind": "tap", "x": x, "y": y, "why": why}}
done = {"screen": "home", "act": {"kind": "done", "why": "打完"}}
wait_ = lambda s: {"screen": s, "act": {"kind": "wait", "why": "等"}}

r, dev = play([tap_(*A)] * 8 + [done])
check("接線：同一點（OCR 一直跳）→ RoundFailed、存圖 tap_loop、只送出 4 下",
      isinstance(r, BL.RoundFailed) and dev.kept[-1:] == ["tap_loop"] and len(dev.taps) == 4, (r, dev.kept, len(dev.taps)))
r, dev = play([tap_(*A), tap_(*B)] * 6 + [done])
check("接線：兩點交替（OCR 一直跳）→ RoundFailed、只送出 9 下", isinstance(r, BL.RoundFailed) and len(dev.taps) == 9
      and "交替" in str(r), (r, len(dev.taps)))
r, dev = play([tap_(*t) for t in taps] + [done])
check("接線：真實日誌整段重播 → 停在第 13 下前（送出 12 下：前 3 下＋篩選 9 下）、原因寫出座標",
      isinstance(r, BL.RoundFailed) and len(dev.taps) == 12 and "0.606" in str(r) and dev.kept[-1:] == ["tap_loop"], (r, len(dev.taps)))
r, dev = play([tap_(*A), tap_(*B)] * 4 + [wait_("loading")] + [tap_(*A), tap_(*B)] * 4 + [done])
check("接線：中間一張等待畫面換了 screen → 重置，打完回 done", r == "done" and len(dev.taps) == 16, (r, len(dev.taps)))
r, dev = play([tap_(*t) for t in normal] + [done])
check("接線：正常篩選多步 → done、6 下全送出", r == "done" and len(dev.taps) == 6, (r, len(dev.taps)))
r, dev = play([tap_("conn_error", 0.5, 0.62, "conn_error：OK")] * 12 + [done])
check("接線：豁免畫面（連線錯誤 OK 12 下，OCR 一直跳）→ done", r == "done" and len(dev.taps) == 12, (r, len(dev.taps)))
r, dev = play([tap_("defeat", 0.7, 0.6, "打輸：奇蹟罐（否）")] * 15 + [done])
check("接線：放寬畫面（打輸同一點，OCR 一直跳）→ 第 12 下前停、送出 11 下", isinstance(r, BL.RoundFailed) and len(dev.taps) == 11
      and dev.kept[-1:] == ["tap_loop"], (r, len(dev.taps)))
r, dev = play([tap_("popup", 0.5, 0.6, "popup：OK")] * 11 + [done])
check("接線：放寬畫面（popup OK 11 下）→ done", r == "done" and len(dev.taps) == 11, (r, len(dev.taps)))

print()
print("全部通過" if not FAILS else f"{len(FAILS)} 項失敗：{FAILS}")
sys.exit(1 if FAILS else 0)
