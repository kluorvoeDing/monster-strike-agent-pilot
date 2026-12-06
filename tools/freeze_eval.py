"""
固定引擎和比較規則，之後錄的影片才能拿來驗證。只讀寫這個專案的檔案，不碰手機。

  python3 tools/freeze_eval.py save      記下現在的時間、裝置和相關檔案的雜湊（看任何驗證影片之前做；已經有就不會蓋掉）
  python3 tools/freeze_eval.py close     這一組收完了（還沒看結果時）：記下每一場、每一發的紀錄、截圖、錄影、路線的雜湊
  python3 tools/freeze_eval.py           檢查有沒有改過，列出每一場、每一發，算出有沒有達到標準

規則（先訂好，看到結果以後不能改）：
  - 固定之前開始的場次只能拿來調整；固定之後開始的只能拿來驗證。同一場不會拆到兩組，也不能看過結果才換組。
  - 打幾場先訂好：每一場都打完，第 BALL 顆總共出手滿 SHOTS 次就在那一場打完後停，不多打也不少打。
  - 這些會讓整組作廢（不能補打、不能挑掉）：固定的檔案改過；close 之後資料少了或改過；有開始沒有結束的場次（當掉）；
    每場的編號不連續、和結束時記的發數不一樣；少了截圖；該錄卻沒有錄；原始錄影不見；第 BALL 顆的卡面不是固定的那一張或認不出來；
    不是單人自動、打法不是 AIM（半自動、連線、換打法）；沒有打完（中途停止、出錯；接回的也算，比較嚴格）；
    紀錄檔有壞掉的行；有截圖、錄影或路線檔，紀錄裡卻沒有那一發或那一場；重新固定過，或收過以後又拿掉收的資料。
  - 錄影失敗、太短（不到 MIN_SECS 秒）、太少張（每秒不到 MIN_FPS 張）、追不到、起點不明或不對、看不清楚而路程太短：算「失敗」，
    留在總數裡，超過 MAX_FAIL 就不通過。很快進洞或碰到轉送牆而路程太短的算「很快結束」，也留在總數裡，最多 MAX_QUICK；
    失敗加很快結束最多 MAX_LOST。能比的路線合計至少要轉 MIN_TURNS 次彎（真的撞到東西）。舊的每秒 30 張影片不會在這一組。
  - 反射型要能拿來自動選路線：至少 MIN_SHOTS 發能比、合計至少 MIN_U、照規則至少 MIN_RATIO，而且不用規則時也比舊引擎高。
    沒到就繼續修，不降低標準。「照規則」只算到進洞或轉送牆為止，後面沒有比：會一起印出截掉多少，不能說整條路線都準。
  - 收的時候：第一次出現中斷、停下或「沒有打完」，這一組就結束（那一場照常接回打完，不能放棄；接不回就停下問人）。
    把 freeze.json 改名成 freeze_<固定時間>_作廢.json 留著、寫下原因，修好再 save 開新的一組（freeze_log 支援依序很多組）。
  - 沒過的時候要看是哪一條：只有資料量（發數、能比的、很快結束、合計、轉彎）沒到，結論是「資料不足，開下一組」，
    不能說引擎沒達標；準度（照規則、不用規則）沒到才是引擎沒達標。
  - close 後人工看圖確認每一發「很快結束」的分類（只看分類，不看準度）：追蹤剛好在洞或轉送牆附近斷掉，可能被分錯。
  - 這個工具擋得住改檔案、漏掉資料；擋不住有人在 close 之前自己跑別的工具先看結果，也擋不住把一整場的紀錄和所有檔案一起刪掉。
    save 和 close 另外記在只追加的 freeze_log.jsonl；把那個檔也改掉就擋不住。這些靠紀律。
"""
import hashlib
import json
import math
import os
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tools"))
import shot_log as L  # noqa: E402

DATA = os.path.join(HERE, "tools", "fixtures", "route_film")
FILE, OLD, CARD = os.path.join(DATA, "freeze.json"), os.path.join(DATA, "old_planner.py"), os.path.join(DATA, "a28_slot3.png")
DEVICES, STAGE, BALL, KIND = ("iphone7",), "roa", 3, "bounce"
SHOTS = 30
MIN_SHOTS, MIN_U, MIN_RATIO, MAX_FAIL = 10, 8000.0, 0.70, 0.20
MAX_QUICK, MAX_LOST, MIN_TURNS = 0.50, 0.60, 20     # 很快結束最多 50%；失敗加很快結束最多 60%；能比的路線合計至少轉 20 次彎
# 2026-12-02 固定前用調整資料訂的（只動資料量，準度門檻不動）：A28 第 3 顆在羅亞每秒 60 張的 7 發裡，能比 3、很快進洞或碰到轉送牆 3、
# 看不清楚 1（另外 3 發是舊的每秒 30 張影片，不算）。這顆球沒有反傳送、反轉送牆，盤面到處是洞，很快結束是盤面造成的，不是看不清楚；
# 照 30%／40% 的上限 20 發幾乎一定不過。改成 30 發（約 12 發能比），很快結束和合計的上限照比例放寬，失敗上限不變。
AIM, MODE, RESULTS = "ally", "auto", ("過關", "打輸")  # 只收單人自動、撞隊友，而且有打完（過關或打輸）的場次
LOG = os.path.join(DATA, "freeze_log.jsonl")        # save／close 只追加的紀錄
MIN_SECS, MIN_FPS = 6.4, 50.0       # 2026-12-01 四段 60 張實測：7.98～7.99 秒、59.9～60.0 張
# 第 3 張卡的臉（750x1334 的 x0, y0, x1, y1）。10 張 A28 第 3 顆出手前 0.962 以上；同畫面別張卡、A01 最高 0.22
CARD_AT, CARD_MIN = (332, 1078, 422, 1148), 0.80
# 2026-12-07（Phase 3C）：根目錄同名檔已是薄 shim，改看 ms/ 底下的實體檔（沒有進行中的 freeze，不影響已封存的結果檔）
WATCH = ("ms/battle/planner.py", "ms/battle/terrain.py", "ms/battle/view.py", "ms/battle/shot_log.py", "ms/core/devices.py",
         "farm_training.py", "farm_event.py", "ms/screens/event.py",
         "ms/battle/tracker.py", "ms/battle/eyes.py", "ms/battle/tactics.py", "ms/battle/loop.py",
         "stages/roa.json", "assets/boss/roa.npz", "assets/terrain/roa.json", "assets/terrain/w750.npz", "assets/labels/ordinal_w750.npz", "assets/labels/badge_w750.npz",
         "tools/compare_film.py", "tools/enemy_contacts.py", "tools/bounce_stats.py", "tools/track_film.py", "tools/film_frames.py",
         "tools/freeze_eval.py", "tools/fixtures/route_film/old_planner.py", "tools/fixtures/route_film/a28_slot3.png", "../../msctl/src/grab.c", "../../msctl/build/grab")


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 22), b""):
            h.update(b)
    return h.hexdigest()


def hashes(root=HERE):
    return {f: sha(os.path.join(root, f)) if os.path.exists(os.path.join(root, f)) else "沒有這個檔" for f in WATCH}


def changed(saved, now):
    """收完之後改過或不見的。原始錄影（.raw）被硬碟上限清掉、但同一發追好的路線（.track.json）沒變：不算（2026-12-02）。"""
    def gone_raw(f):
        if not f.endswith(".raw") or now.get(f) not in (None, "沒有這個檔"):
            return False
        t = f[:-4] + ".track.json"
        return t in saved and saved.get(t) == now.get(t) and saved[t] != "沒有這個檔"
    return sorted(f for f in set(saved) | set(now) if saved.get(f) != now.get(f) and not gone_raw(f))


def after(rows, when):
    """固定之後才開始的場次，每一發都在：{場次: [那一場的紀錄]}。場次名稱就是開始時間（年月日-時分秒）。"""
    out = {}
    for r in rows:
        if r["run"] > when and r["dev"] in DEVICES and r["stage"] == STAGE:
            out.setdefault(r["run"], []).append(r)
    return out


def card_ok(pic, ref=None):
    """出手前的截圖裡第 BALL 張卡是不是固定的那一張。讀不到、尺寸不對就是認不出來（False）。"""
    import numpy as np
    from PIL import Image
    try:
        a = np.asarray(Image.open(pic).convert("RGB")).astype(float)
        t = np.asarray(Image.open(ref or CARD).convert("RGB")).astype(float)
    except OSError:
        return False
    if a.shape != (1334, 750, 3):
        return False
    x0, y0, x1, y1 = CARD_AT
    t = t - t.mean((0, 1))
    best = -1.0
    for dx in range(-8, 9, 2):
        for dy in range(-16, 9, 2):          # 輪到的那張卡會往上移一點
            c = a[y0 + dy:y1 + dy, x0 + dx:x1 + dx]
            c = c - c.mean((0, 1))
            best = max(best, float((c * t).sum() / math.sqrt(max((c * c).sum() * (t * t).sum(), 1.0))))
    return best >= CARD_MIN


def kind_of(r, has=os.path.exists, read=None):
    """這一發第 BALL 顆的錄影怎麼了：(類別, 說明)。類別：別顆、作廢、失敗、還沒追、好。"""
    if r["me"] != BALL:
        return "別顆", "不是要驗證的球"
    if not r.get("film"):
        return ("失敗", "錄影失敗：" + (r.get("film_err") or "沒寫原因")) if r.get("film_want") else ("作廢", "應該錄卻沒有錄")
    raw = os.path.join(L.DIR, r["film"])
    fn = raw[:-4] + ".track.json"
    if not has(raw) and not has(fn):       # 已經追好的：原始錄影被清掉（硬碟上限 8 GB）也照樣算（2026-12-02）
        return "作廢", "原始錄影不見了"
    if not has(fn):
        return "還沒追", "還沒追路線（track_film）"
    if read is None:
        import film_frames
        read = film_frames.read
    q = read(fn).get("quality") or {}
    if q.get("bad"):
        return "失敗", q["bad"]
    if q.get("secs", 0) < MIN_SECS or q.get("fps", 0) < MIN_FPS:
        return "失敗", f"錄影不夠：{q.get('secs', 0)} 秒、每秒 {q.get('fps', 0)} 張（要 {MIN_SECS:g} 秒、{MIN_FPS:g} 張）"
    return "好", ""


def problems(runs, marks, card=card_ok, has=os.path.exists):
    """讓整組作廢的問題。runs：{場次: 紀錄}；marks：固定之後這台這關每一場的開始和結束。"""
    out = []
    began, ended = {}, {}
    for m in marks:
        if m["ev"] == "start" and (m.get("mode") != MODE or m.get("aim") != AIM or m.get("party") != 1):
            out.append(f"{m['run']} 不是單人自動、撞隊友（{m.get('mode', '沒記模式')}、{m.get('aim', '沒記打法')}、{m.get('party', '?')} 人）")
        if m["ev"] == "end" and m.get("result") not in RESULTS:
            out.append(f"{m['run']} 沒有打完（{m.get('result', '沒寫結果')}）")
    for m in marks:
        d = began if m["ev"] == "start" else ended
        if m["run"] in d:
            out.append(f"{m['run']} 的{'開始' if d is began else '結束'}記了兩次")
        d[m["run"]] = m
    for run in sorted(set(began) | set(ended) | set(runs)):
        rs = runs.get(run, [])
        if run not in began:
            out.append(f"{run} 沒有開始的紀錄")
        if run not in ended:
            out.append(f"{run} 沒有結束的紀錄（當掉或還在打）")
        elif ended[run]["n"] != len(rs):
            out.append(f"{run} 結束時有 {ended[run]['n']} 發，紀錄只有 {len(rs)} 發")
        if sorted(r["n"] for r in rs) != list(range(1, len(rs) + 1)):
            out.append(f"{run} 的編號不連續：{[r['n'] for r in rs]}")
        for r in rs:
            pic = os.path.join(L.DIR, r.get("before_jpg") or "沒有這張")
            if not has(pic):
                out.append(f"{run} 第 {r['n']} 發沒有出手前的截圖")
            elif r["me"] == BALL and not card(pic):
                out.append(f"{run} 第 {r['n']} 發的第 {BALL} 張卡不是固定的那一張，或認不出來")
            if kind_of(r, has, lambda f: {})[0] == "作廢":
                out.append(f"{run} 第 {r['n']} 發{kind_of(r, has, lambda f: {})[1]}")
    return out


RUN_FILE = r"^(\d{8}-\d{6})_(\d{3})_"


def orphans(when, rows, marks, ls=None):
    """固定之後這幾台裝置的截圖、錄影、路線檔，紀錄裡卻沒有那一發或那一場。rows、marks：不分關卡的全部紀錄。"""
    import re
    ls = ls or (lambda d: os.listdir(d) if os.path.isdir(d) else [])
    shots = {(r.get("dev"), r.get("run"), r.get("n")) for r in rows}
    runs = {(m.get("dev"), m.get("run")) for m in marks}
    out = []
    for dev in DEVICES:
        for f in sorted(ls(os.path.join(L.DIR, dev))):
            m = re.match(RUN_FILE, f)
            if not m or m.group(1) <= when:
                continue
            if (dev, m.group(1)) not in runs:
                out.append(f"{dev}/{f} 有檔案，場次紀錄裡卻沒有 {m.group(1)}")
            elif (dev, m.group(1), int(m.group(2))) not in shots:
                out.append(f"{dev}/{f} 有檔案，出手紀錄裡卻沒有第 {int(m.group(2))} 發")
    return out


def enough(runs):
    """要停了沒：(第 BALL 顆總共出手幾次, 剛好該停)。該停＝滿 SHOTS 次，而且拿掉最後一場就不滿。"""
    n = [sum(r["me"] == BALL for r in rs) for _, rs in sorted(runs.items())]
    return sum(n), bool(n) and sum(n) >= SHOTS > sum(n[:-1])


def manifest(runs):
    """每一場每一發的內容和檔案的雜湊。"""
    out = {}
    for run, rs in runs.items():
        for r in rs:
            key = f"{run}/{r['dev']}/{r['n']}"
            out[key] = hashlib.sha256(json.dumps(r, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
            files = [r[k] for k in ("before_jpg", "film") if r.get(k)] + ([r["film"][:-4] + ".track.json"] if r.get("film") else [])
            for f in files:
                p = os.path.join(L.DIR, f)
                out[f"{key}:{f}"] = sha(p) if os.path.exists(p) else "沒有這個檔"
    return out


def verdict(tot, all_n, fails, quick=0):
    """(有沒有過, 說明)。all_n：第 BALL 顆全部出手幾次；fails：失敗的有幾次；quick：很快進洞或碰到轉送牆的有幾次（都留在總數裡）。"""
    n, far = tot.get(("規則", KIND, "發"), 0), tot.get(("規則", KIND, "看"), 0.0)
    look = lambda rule, who: tot.get((rule, KIND, who), 0.0) / max(tot.get((rule, KIND, "看"), 0.0), 1e-9)
    bad, fast, bend = fails / max(all_n, 1), quick / max(all_n, 1), tot.get(("規則", KIND, "彎"), 0)
    up = lambda k, lim: k <= lim * max(all_n, 1) + 1e-9        # 用發數比，不讓小數誤差多擋或少擋
    ok = [all_n >= SHOTS, up(fails, MAX_FAIL), up(quick, MAX_QUICK), up(fails + quick, MAX_LOST), n >= MIN_SHOTS, far >= MIN_U, bend >= MIN_TURNS,
          look("規則", "新") >= MIN_RATIO, look("全部", "新") > look("全部", "舊")]
    say = [f"全部 {all_n} 發（要 {SHOTS}）", f"失敗 {fails} 發＝{bad:.0%}（最多 {MAX_FAIL:.0%}）", f"很快結束 {quick} 發＝{fast:.0%}（最多 {MAX_QUICK:.0%}）",
           f"兩種合計 {bad + fast:.0%}（最多 {MAX_LOST:.0%}）", f"能比的 {n} 發（要 {MIN_SHOTS}）", f"合計 {far:.0f} u（要 {MIN_U:.0f}）",
           f"轉彎 {bend} 次（要 {MIN_TURNS}）",
           f"照規則 {look('規則', '新'):.0%}（要 {MIN_RATIO:.0%}）", f"不用規則 {look('全部', '新'):.0%}，舊引擎 {look('全部', '舊'):.0%}（要比較高）"]
    return all(ok), "；".join(("✅" if o else "❌") + s for o, s in zip(ok, say))


def load(when):
    """固定之後的 (場次, 開始和結束, 讓整組作廢的問題)。紀錄檔有壞掉的行、有檔案沒紀錄的都算問題，不會當掉。"""
    rows, errs = L.read_jsonl(os.path.join(L.DIR, L.FILE))
    allm, errs2 = L.read_jsonl(os.path.join(L.DIR, L.RUNS))
    void = [f"紀錄損壞：{e}" for e in errs + errs2]
    good = lambda r: isinstance(r.get("run"), str) and isinstance(r.get("dev"), str)
    rows, allm = [r for r in rows if good(r)], [m for m in allm if good(m)]
    try:
        runs = after([r for r in rows if "stage" in r and "me" in r and "n" in r], when)
    except (KeyError, TypeError) as e:
        runs, void = {}, void + [f"紀錄損壞：{e}"]
    marks = [m for m in allm if m["run"] > when and m["dev"] in DEVICES and m.get("stage") == STAGE]
    void += orphans(when, rows, [m for m in allm if m["run"] > when])
    return runs, marks, void


def history():
    """只追加的 save／close 紀錄。讀不到或壞掉回 (紀錄, 問題)。"""
    rows, errs = L.read_jsonl(LOG)
    return rows, [f"紀錄損壞：{e}" for e in errs]


def note(ev, **more):
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps({"ev": ev, "t": time.strftime("%Y%m%d-%H%M%S"), **more}, ensure_ascii=False) + "\n")


def log_problems(saved, hist):
    """freeze.json 和只追加的 save／close 紀錄對不對得上。可以依序開很多組（舊組改名留著、作廢或收完都一樣），
    只看最後一次 save：它要是現在這一組，而且這一組最多 close 一次、內容對得上。之前的組不管（2026-12-02 第十七輪審查）。"""
    out = []
    saves = [i for i, h in enumerate(hist) if h.get("ev") == "save"]
    mine = [i for i in saves if hist[i].get("time") == saved["time"]]
    if not saves or len(mine) != 1 or saves[-1] != mine[0]:
        out.append(f"save 的紀錄對不上（freeze_log 記了 {[hist[i].get('time') for i in saves]}，現在是 {saved['time']}）：重新固定過")
        return out
    closes = [h for h in hist[saves[-1] + 1:] if h.get("ev") == "close"]
    if len(closes) > 1 or closes and (not saved.get("data") or closes[0].get("sha") != data_sha(saved)):
        out.append("收過以後收的資料被拿掉或改過（freeze_log 的 close 和 freeze.json 對不上）")
    if saved.get("data") and not closes:
        out.append("freeze.json 有收的資料，freeze_log 卻沒有 close")
    return out


def data_sha(saved):
    return hashlib.sha256(json.dumps([saved.get("data"), saved.get("runs"), saved.get("marks")], sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "save":
        if os.path.exists(FILE):
            print(f"已經固定過了（{FILE}）。要重新固定，先把舊的改名留著，舊的驗證組就變成調整用。")
            return 1
        now = hashes()
        if any(v == "沒有這個檔" for v in now.values()):
            print("❌ 少了檔案，不能固定：", [k for k, v in now.items() if v == "沒有這個檔"])
            return 1
        when = time.strftime("%Y%m%d-%H%M%S")
        with open(FILE, "w", encoding="utf-8") as f:
            json.dump({"time": when, "shots": SHOTS, "files": now}, f, ensure_ascii=False, indent=1)
        note("save", time=when)
        print(f"已固定 {FILE}。每一場都打完，第 {BALL} 顆總共出手滿 {SHOTS} 次就停。")
        return 0
    if not os.path.exists(FILE):
        print("還沒固定：現在錄的都只能拿來調整")
        return 0
    with open(FILE, encoding="utf-8") as f:
        saved = json.load(f)
    bad = changed(saved["files"], hashes())
    print(f"固定時間 {saved['time']}；" + (f"❌ 這些改過了，這一組作廢：{'、'.join(bad)}" if bad else "檔案都沒改"))
    runs, marks, void = load(saved["time"])
    hist, herr = history()
    void += herr + log_problems(saved, hist)
    if saved.get("data"):                        # 收了以後才打的不算這一組；收的那些一場都不能少
        marks = [m for m in marks if m["run"] in saved["runs"]]
        runs = {k: v for k, v in runs.items() if k in saved["runs"]}
    void += problems(runs, marks)
    n, stop = enough(runs)
    if cmd == "close":
        wait = [f"{run} 第 {r['n']} 發" for run, rs in runs.items() for r in rs if kind_of(r)[0] == "還沒追"]
        if bad or saved.get("data") or void or wait or not stop:
            print("不能收：", "檔案改過" if bad else "已經收過了" if saved.get("data") else "整組作廢：" + "；".join(void) if void else f"還沒追路線：{wait}" if wait
                  else f"第 {BALL} 顆出手 {n} 次，要在滿 {SHOTS} 次的那一場打完就停（{'還沒滿，繼續打' if n < SHOTS else '多打了，整組作廢'}）")
            return 1
        saved["data"], saved["runs"], saved["marks"] = manifest(runs), sorted({m["run"] for m in marks} | set(runs)), marks
        with open(FILE, "w", encoding="utf-8") as f:
            json.dump(saved, f, ensure_ascii=False, indent=1)
        note("close", runs=saved["runs"], sha=data_sha(saved))
        print(f"已收 {len(runs)} 場、第 {BALL} 顆 {n} 發。之後的場次不算這一組。")
        return 0
    if saved.get("data"):
        lost = changed(saved["data"], manifest(runs)) + (["每場的開始和結束"] if saved["marks"] != marks else [])
        print("❌ 收完以後資料改過或不見了，這一組作廢：" + "、".join(lost) if lost else "收完以後資料都沒變")
        bad += lost
    else:
        print(f"還沒收（close）：只列出有沒有錄到，不算比例（看過結果就不能再加場次）。第 {BALL} 顆出手 {n}/{SHOTS} 次"
              + ("，該停了" if stop else "，多打了" if n >= SHOTS else ""))
    if void:
        print("❌ 這一組作廢：" + "；".join(void))
        bad += void
    res, kinds = {}, {(run, r["n"]): kind_of(r) for run, rs in runs.items() for r in rs}
    if saved.get("data") and not bad:
        import compare_film as C
        tot, res = C.evaluate(tuple(saved["runs"]), OLD, {k for k, (kind, _) in kinds.items() if kind == "失敗"})
    fails = quick = 0
    for run, rs in sorted(runs.items()):
        print(f"{run} {rs[0]['dev']}：{len(rs)} 發（{next((m.get('result', '') for m in marks if m['run'] == run and m['ev'] == 'end'), '沒有結束')}）")
        for r in rs:
            kind, why = kinds[run, r["n"]]
            if kind == "別顆":
                continue
            text = why if kind != "好" else res.get((run, r["n"]), "有錄影、有路線")
            fast = bool(res) and text == C.QUICK_TEXT
            failed = kind != "好" or bool(res) and not compared(text) and not fast
            fails += failed
            quick += fast
            print(f"  第 {r['n']} 發：{'（失敗）' if failed else '（很快結束）' if fast else ''}{text}")
    if saved.get("data") and not bad:
        ok, say = verdict(tot, n, fails, quick)
        print(("✅ 達到標準：" if ok else "❌ 還沒達到標準：") + say)
        return 0 if ok else 1
    return 1 if bad else 0


def compared(text):
    """compare_film 的說明是不是「真的有比」。"""
    return "能比的" in text


if __name__ == "__main__":
    sys.exit(main())
