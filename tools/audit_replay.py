#!/usr/bin/env python3
"""
離線健檢：把實戰出手截圖（.debug_captures/shots/）拿現行程式重播一遍，統計 HUD／SS 與盤面辨識、選線。
**只讀硬碟上的圖和紀錄**：不連手機、不點擊、不呼叫付費 API、不訓練；專案資料夾只讀，所有輸出都寫到 --out。

  python3 -B tools/audit_replay.py --out /tmp/audit --since 20261209 --until 20261214 --jobs 4
  python3 -B tools/audit_replay.py --out /tmp/audit --device iphone8 --stage xmas_queen --limit 20   # 先跑一小批
  python3 -B tools/audit_replay.py --out /tmp/audit --only report                                    # 只用已有的中間檔重算報表

階段（中間檔都在 <out>/raw/，--only 可以只跑其中幾段）：
  frames   每張圖：文字辨識（本機 Mac Vision，結果快取在 <out>/cache）、畫面分類、hud_v1 四格、舊規則（ss._lit_how）、
           board_v3 低門檻原始框、smart.scene 的地形、補牆前後
  seq      同一台照時間順序餵真的 eyes.Eyes.see（它會呼叫 ss.note），每張戰鬥畫面再問真的 ss.auto（stage1、stage2）會不會點
  flash    真實閃屏幀的合成時間軸壓力測試（時間是自己排的，只驗邏輯，不能當發生率）
  decide   每一發用現行 tactics.choose＋smart.plan_smart 重選；再用「當時的 commit」（git archive 到 <out>/old，只讀 repo）重選一次，
           分出「程式或設定改了」和「重播不出來」；另做能力反事實（同一盤面換成沒能力／反傷／超反傷／超掃雷）
  val      board_v3 對 ml_work/dataset_v3 驗證集（Gemini 自動標註，不是人工標準答案）用引擎門檻的召回／精確率
  report   彙整成 summary.json、summary.md 和抽查拼圖 <out>/sheets/

決策一律呼叫現行程式的函式，這裡不另外寫一套規則。沒有人工標準答案的數字一律叫「同意率／一致率」。
每一段由子行程跑（--worker），子行程在 import ms 之前先把 MS_SHOTS_DIR／MS_LOCK_DIR 指到 <out>/iso。
結果檔不含耗時；耗時、版本寫在 meta.json。summary.json 的 result_sha 兩次跑要一樣。
"""
import argparse
import collections
import glob
import hashlib
import inspect
import json
import math
import os
import re
import subprocess
import sys
import time
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

sys.dont_write_bytecode = True
PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEVICES = ("iphone8", "iphone7", "ipad", "main16pm")
STAGES = ("xmas_king", "xmas_queen", "xmas_santathese")
PHASES = ("frames", "seq", "flash", "decide", "val", "report")
LOW = 0.15                      # board_v3 原始框的最低信心（統計「差一點沒過門檻」用）
NEAR = 0.05                     # 離引擎門檻這麼近＝接近門檻
SAME_DEG = 1.0                  # 重播角度差這麼多以內＝同一條線（紀錄是四捨五入過的座標）
WALL_STAGES = ("xmas_king", "xmas_queen")      # 攻略與逐面標註都寫明有傷害壁的關
SEQ_DIRS = (("iphone8", "tools/fixtures/training/demo/iphone8"), ("ipad", "tools/fixtures/training/demo/ipad"),
            ("iphone8", "tools/fixtures/bond/20261104-224806/iphone8"), ("ipad", "tools/fixtures/bond/20261104-224806/ipad"),
            ("main16pm", "tools/fixtures/bond/20261104-224806/main16pm"))
# .debug_captures/bond/<裝置>/MMDD-HHMMSS_<標籤>.png 裡可能是戰鬥畫面的標籤（選單、房間、結算不看）
BOND_TAGS = re.compile(r"^(coop_)?(battle(\dp)?|unknown|idle|no_target|stop|no_turn|no_target_first)$")


# ---------------------------------------------------------------- 純函式（tools/test_audit_replay.py 會測）
def ang(a: float, b: float) -> float:
    """兩個角度差幾度（0～180）。"""
    return abs((float(a) - float(b) + 180.0) % 360.0 - 180.0)


def not_finite(v: Any, path: str = "") -> List[str]:
    """巢狀結構裡所有 NaN／inf 的位置。"""
    if isinstance(v, float):
        return [] if math.isfinite(v) else [path or "."]
    if isinstance(v, dict):
        return [p for k, x in v.items() for p in not_finite(x, f"{path}.{k}")]
    if isinstance(v, (list, tuple)):
        return [p for i, x in enumerate(v) for p in not_finite(x, f"{path}[{i}]")]
    return []


def rel_hud_old(hud: Optional[str], lit: bool) -> str:
    """一格的 hud 判斷（ss._hud_ss）和舊規則（ss._lit_how）的關係。"""
    if hud is None:
        return "hud沒把握_舊亮" if lit else "hud沒把握_舊沒亮"
    if hud == "armed":
        return "hud說GO_舊亮" if lit else "hud說GO_舊沒亮"
    if hud in ("ok1", "ok2"):
        return "同意亮" if lit else "補認"
    return "否決" if lit else "同意沒亮"


def rooms(runs: Iterable[Tuple[str, str, str, int]], gap_s: float = 90.0) -> Dict[Tuple[str, str], str]:
    """[(裝置, run, 關卡, 人數)] → {(裝置, run): 房間代號}。連線：同一關、開場時間連在一起（差 < gap_s）、裝置不重複的算同一間。"""
    ts = lambda r: time.mktime(time.strptime(r, "%Y%m%d-%H%M%S"))
    out: Dict[Tuple[str, str], str] = {}
    open_: Dict[Tuple[str, int], Tuple[float, str, set]] = {}
    for dev, run, stage, party in sorted(runs, key=lambda x: (x[1], x[0])):
        if party <= 1:
            out[dev, run] = f"solo-{dev}-{run}"
            continue
        t = ts(run)
        cur = open_.get((stage, party))
        if cur and t - cur[0] <= gap_s and dev not in cur[2]:
            cur[2].add(dev)
            out[dev, run] = cur[1]
        else:
            rid = f"room-{stage}-{run}"
            open_[stage, party] = (t, rid, {dev})
            out[dev, run] = rid
    return out


def pct(n: float, d: float) -> Optional[float]:
    return round(100.0 * n / d, 1) if d else None


def wilson(k: int, n: int) -> Optional[List[float]]:
    """比例的 95% Wilson 區間（%）。"""
    if not n:
        return None
    z, p = 1.96, k / n
    c, m = p + z * z / (2 * n), z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return [round(100 * max(0.0, (c - m) / (1 + z * z / n)), 1), round(100 * min(1.0, (c + m) / (1 + z * z / n)), 1)]


def quant(v: Sequence[float], q: float) -> Optional[float]:
    s = sorted(v)
    return round(float(s[min(len(s) - 1, int(q * len(s)))]), 3) if s else None


def match_boxes(pred: List[Sequence[float]], gt: List[Sequence[float]], iou_t: float = 0.5) -> Tuple[int, List[int], List[int]]:
    """貪婪配對（pred 已照信心排序；xyxy）→ (配到幾個, 沒配到的 pred 索引, 沒配到的 gt 索引)。"""
    used: set = set()
    miss_p = []
    for i, p in enumerate(pred):
        best, bj = iou_t, -1
        for j, g in enumerate(gt):
            if j in used:
                continue
            iw, ih = min(p[2], g[2]) - max(p[0], g[0]), min(p[3], g[3]) - max(p[1], g[1])
            if iw <= 0 or ih <= 0:
                continue
            u = (p[2] - p[0]) * (p[3] - p[1]) + (g[2] - g[0]) * (g[3] - g[1]) - iw * ih
            if iw * ih / u >= best:
                best, bj = iw * ih / u, j
        if bj < 0:
            miss_p.append(i)
        else:
            used.add(bj)
    return len(used), miss_p, [j for j in range(len(gt)) if j not in used]


def canon(v: Any) -> Any:
    """固定輸出：浮點數取 6 位、NaN 變字串。"""
    if isinstance(v, float):
        return round(v, 6) if math.isfinite(v) else repr(v)
    if isinstance(v, dict):
        return {str(k): canon(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [canon(x) for x in v]
    return v


def sha_of(v: Any) -> str:
    return hashlib.sha256(json.dumps(canon(v), ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def jwrite(path: str, v: Any, indent: Optional[int] = None) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(canon(v), fh, ensure_ascii=False, sort_keys=True, indent=indent)
    os.replace(tmp, path)


def jread(path: str) -> Any:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


# ---------------------------------------------------------------- 讀紀錄
def read_lines(path: str) -> List[Dict[str, Any]]:
    out = []
    if os.path.exists(path):
        for ln in open(path, encoding="utf-8", errors="replace"):
            try:
                r = json.loads(ln)
            except ValueError:
                continue
            if isinstance(r, dict):
                out.append(r)
    return out


def load_shots(shots_dir: str, since: str, until: str, stages: Sequence[str], devs: Sequence[str], limit: int = 0) -> Dict[str, Any]:
    """範圍內的每一發＋圖檔清單。t_cap：那張圖開始截圖的時間（紀錄時間 − 那時球是幾秒前看到的）。"""
    rows = [r for r in read_lines(os.path.join(shots_dir, "shots.jsonl"))
            if since <= str(r.get("run", ""))[:8] <= until and r.get("stage") in stages and r.get("dev") in devs]
    starts = {(r["dev"], r["run"]): r for r in read_lines(os.path.join(shots_dir, "runs.jsonl")) if r.get("ev") == "start"}
    ends = {(r["dev"], r["run"]): r for r in read_lines(os.path.join(shots_dir, "runs.jsonl")) if r.get("ev") == "end"}
    skipped = collections.Counter((r["dev"], r.get("stage")) for r in read_lines(os.path.join(shots_dir, "shots.jsonl"))
                                  if since <= str(r.get("run", ""))[:8] <= until and r.get("dev") in devs and r.get("stage") not in stages)
    rows.sort(key=lambda r: (r["dev"], r["run"], r["n"]))
    if limit:
        cnt: collections.Counter = collections.Counter()
        keep = []
        for r in rows:
            cnt[r["dev"], r["stage"]] += 1
            if cnt[r["dev"], r["stage"]] <= limit:
                keep.append(r)
        rows = keep
    room = rooms({(r["dev"], r["run"], r["stage"], int(r.get("party") or 1)) for r in rows})
    frames, missing = [], []
    for r in rows:
        r["sid"] = f"{r['dev']}/{r['run']}_{r['n']:03d}"
        r["room"] = room[r["dev"], r["run"]]
        r["start"] = starts.get((r["dev"], r["run"])) or {}
        me = str(r["me"])
        for kind in ("before", "end", "after"):
            f = r.get(kind + "_jpg")
            if not f:
                continue
            p = os.path.join(shots_dir, f)
            if not os.path.exists(p):
                missing.append(f)
                continue
            rec = r.get(kind) if kind != "before" else None
            seen = (r.get("seen") or {}).get(me) or []
            if kind == "before":
                t = r["t"] - (seen[2] if len(seen) > 2 else 2.0)
                balls, battle = r.get("balls") or {}, r.get("battle")
            else:
                b = (rec.get("balls") or {}).get(me) or []
                t = r["t"] + rec["dt"] - (b[2] if len(b) > 2 else 0.0)
                balls, battle = rec.get("balls") or {}, rec.get("battle", r.get("battle") if kind == "end" else None)
            frames.append({"id": f, "path": p, "dev": r["dev"], "stage": r["stage"], "run": r["run"], "room": r["room"], "n": r["n"], "kind": kind,
                           "party": r.get("party") or 1, "battle": battle, "t": round(t, 2), "me": r["me"] if kind == "before" else None,
                           "balls": {k: v[:2] for k, v in balls.items()}, "sid": r["sid"]})
    return {"rows": rows, "frames": frames, "missing": missing, "ends": ends, "skipped": {f"{d}/{s}": n for (d, s), n in sorted(skipped.items(), key=str)}}


def bond_frames(since: str, until: str, devs: Sequence[str], stages: Sequence[str]) -> List[Dict[str, Any]]:
    """.debug_captures/bond/<裝置>/ 同一段日期、可能是戰鬥的截圖。落在某一場的時間裡就標那一關，其餘標 other（刷羈絆等，只給閃屏用）。"""
    runs: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for r in read_lines(os.path.join(PROJECT, ".debug_captures", "shots", "runs.jsonl")):
        runs.setdefault((r["dev"], r["run"]), {})[r["ev"]] = r
    out = []
    for dev in devs:
        ws = [(v["start"]["t"], v.get("end", {"t": v["start"]["t"] + 900})["t"], v["start"]["stage"]) for (d, _), v in runs.items() if d == dev and "start" in v]
        bdir = os.path.join(PROJECT, ".debug_captures", "bond", dev)          # 舊圖會轉成同名 .jpg（ms/core/capture_retention）；兩種都在取 png
        for p in sorted(q for q in glob.glob(os.path.join(bdir, "*.png")) + glob.glob(os.path.join(bdir, "*.jpg")) if not (q.endswith(".jpg") and os.path.exists(q[:-4] + ".png"))):
            m = re.match(r"(\d{4})-(\d{6})_(.+)\.(?:png|jpg)$", os.path.basename(p))
            if not m or not since <= since[:4] + m.group(1) <= until or not BOND_TAGS.match(m.group(3)):
                continue
            t = os.path.getmtime(p)
            st = [w[2] for w in ws if w[0] - 5 <= t <= w[1] + 5]
            stage = st[0] if st and st[0] in stages else "other"
            out.append({"id": os.path.relpath(p, PROJECT), "path": p, "dev": dev, "stage": stage, "run": "bond", "room": "", "n": 0, "kind": "bond:" + m.group(3),
                        "party": 4, "battle": None, "t": round(t, 2), "me": None, "balls": {}, "sid": ""})
    return out


def seq_frames(devs: Sequence[str]) -> List[Dict[str, Any]]:
    """11 月的連續截圖（fixtures）：本批沒有連續幀，拿來補「連續兩張」的真實樣本。"""
    out = []
    for dev, d in SEQ_DIRS:
        if dev not in devs:
            continue
        for p in sorted(glob.glob(os.path.join(PROJECT, d, "*.png"))):
            b = os.path.basename(p)[:-4]
            if not re.fullmatch(r"\d{3}|\d{6}", b):
                continue
            t = os.path.getmtime(p) if len(b) == 3 else 1.7e9 + int(b[:2]) * 3600 + int(b[2:4]) * 60 + int(b[4:])
            out.append({"id": os.path.relpath(p, PROJECT), "path": p, "dev": dev, "stage": "seq", "run": d, "room": "", "n": 0, "kind": "seq", "party": 4 if len(b) == 3 else 1,
                        "battle": None, "t": round(t, 2), "me": None, "balls": {}, "sid": ""})
    return out


# ---------------------------------------------------------------- 子行程（這裡以下才 import ms）
class StubDev:
    """給現行程式用的假裝置：只有一張圖；tap 只記下來，不會碰任何東西。"""

    def __init__(self, name: str, png: str) -> None:
        from ms.core import devices as D
        self.name, self.profile, self.rect = name, D.PROFILES[name], D.PROFILES[name]["rect"]
        self.last_png, self.taps = png, []

    def aspect(self) -> float:
        return self.profile["aspect"]

    def ss(self) -> Any:
        return self.profile.get("ss")

    def log(self, m: str) -> None:
        pass

    def tap(self, x: float, y: float, why: str) -> None:
        self.taps.append([round(x, 4), round(y, 4), why])


def setup(root: str, iso: str) -> None:
    for k, sub in (("MS_SHOTS_DIR", "shots"), ("MS_LOCK_DIR", "locks"), ("MS_CONSOLE_DATA", "console")):
        os.environ[k] = os.path.join(iso, sub)
        os.makedirs(os.environ[k], exist_ok=True)
    for k in ("MS_USE_ONNX", "MS_USE_HUD_ONNX", "MS_BOARD_MODEL", "MS_TRAP_COLLECT"):
        os.environ.pop(k, None)
    sys.path[:] = [root] + [p for p in sys.path if os.path.abspath(p or ".") not in (PROJECT, os.path.join(PROJECT, "tools"))]
    import ms
    if os.path.realpath(ms.ROOT) != os.path.realpath(root):
        raise RuntimeError(f"ms 載入到 {ms.ROOT}，不是 {root}")


def light_threads() -> None:
    """一個子行程少用幾條 onnxruntime 執行緒（多個子行程一起跑時不搶）；模型、門檻都不變。"""
    from ms.battle import detector as DT
    DT._default = DT.BoardDetector(threads=2)


def items_of(task: Dict[str, Any], cache: Dict[str, Any]) -> List[Dict[str, Any]]:
    """文字辨識 → 遊戲座標，同 devices.Device._ocr（vision_ocr＋to_game）。結果照圖的內容快取。"""
    from types import SimpleNamespace
    from ms.core import devices as D
    with open(task["path"], "rb") as fh:
        key = hashlib.sha1(fh.read()).hexdigest()
    if key not in cache:
        cache[key] = D.vision_ocr(task["path"])
    return D.Device.to_game(SimpleNamespace(rect=D.PROFILES[task["dev"]]["rect"]), cache[key])


def screen_of(items: Any, party: int) -> str:
    """現行程式會把這張當成什麼畫面（只有 battle 才會走到看盤和 SS）。"""
    from ms.screens import coop as C
    from ms.screens import event as E
    return (C if party > 1 else E).classify(items)


def yellow_share(png: str, rect: Any) -> float:
    """遊戲畫面裡黃色像素的比例（全畫面黃光≈1）。只拿來挑閃屏候選，不參與判斷。"""
    import numpy as np
    from PIL import Image
    im = Image.open(png).convert("RGB")
    W, H = im.size
    x0, y0, x1, y1 = rect
    a = np.asarray(im.crop((int(x0 * W), int((y0 + 0.2 * (y1 - y0)) * H), int(x1 * W), int((y0 + 0.85 * (y1 - y0)) * H))).resize((60, 80)), dtype=int)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    return round(float(((r > 140) & (g > 120) & (b < 100) & (r - b > 80)).mean()), 3)


def hud_row(fr: Any) -> Optional[Dict[str, Any]]:
    if fr is None:
        return None
    from ms.battle import ss as SS
    return {"active": fr.active_slot(), "thinking": fr.thinking_slots(), "turn": [fr.turn(k) for k in (1, 2, 3, 4)], "ss": [fr.ss(k) for k in (1, 2, 3, 4)],
            "raw": [fr.slot(k).ss_raw for k in (1, 2, 3, 4)], "p": [max(fr.slot(k).ss_probs.values()) for k in (1, 2, 3, 4)],
            "armed_p": [fr.slot(k).ss_probs["armed"] for k in (1, 2, 3, 4)], "used": [SS._hud_ss(fr, k)[0] for k in (1, 2, 3, 4)]}


def worker_frames(tasks: List[Dict[str, Any]], cache: Dict[str, Any]) -> List[Dict[str, Any]]:
    from ms.battle import hud as HUD
    from ms.battle import smart as SM
    from ms.battle import ss as SS
    from ms.battle import terrain as TR
    from ms.battle import view as V
    from ms.battle import detector as DT
    from ms.core import devices as D
    light_threads()
    out = []
    for t in tasks:
        dev, rect = t["dev"], D.PROFILES[t["dev"]]["rect"]
        row = {k: t[k] for k in ("id", "dev", "stage", "run", "room", "n", "kind", "party", "battle", "t", "me", "sid")}
        items = items_of(t, cache)
        row["screen"] = screen_of(items, t["party"])
        row["hud"] = hud_row(HUD.classify(t["path"], dev))
        row["yellow"] = yellow_share(t["path"], rect)
        ss = D.PROFILES[dev]["ss"]
        row["old"] = []
        for k in (1, 2, 3, 4):
            lit, pix = SS._lit_how(items, ss, k, t["path"], rect)
            row["old"].append({"lit": bool(lit), "ocr": pix is None, "pix": None if pix is None else round(pix, 3)})
        if t["stage"] in STAGES and t["kind"] in ("before", "end", "after"):
            a = V.load(t["path"], rect)
            raw = DT.default().detect(a, {c: LOW for c in DT.CLASSES}, include_unreliable=True)
            row["det_ok"], row["det_model"] = raw.ok, raw.model
            boxes = {**raw.by_class}
            for c, v in raw.unreliable.items():
                boxes[c] = list(boxes.get(c) or []) + v
            row["det"] = {c: [[b["x0"], b["y0"], b["x1"], b["y1"], b["conf"]] for b in v] for c, v in boxes.items() if v}
            balls = {int(k): tuple(v) for k, v in t["balls"].items()}
            targets, land = SM.scene(a, t["stage"], balls=balls or None)
            row["land"] = {k: land.get(k) for k in ("holes", "blocks", "gravities", "weakpoints", "shields", "hearts", "damage_walls", "mines", "move_panels")}
            row["targets"] = [{k: e.get(k) for k in ("x", "y", "r", "boss", "src", "conf")} for e in targets]
            h, w = float(a.shape[0]), float(a.shape[1])
            fld = TR.field_of(int(h))
            got = [b for b in raw.by_class.get("damage_wall") or [] if b["conf"] >= TR.ONNX_DAMAGE_WALL_MIN]
            segs = TR.wall_segments(got, w, h, fld)
            done = TR.complete_walls(a, segs, fld)
            row["walls0"], row["walls"] = segs, done
            row["walls_same_as_scene"] = done == land.get("damage_walls")
            row["walls_low"] = sorted({s["side"] for s in TR.wall_segments(raw.by_class.get("damage_wall") or [], w, h, fld)})
            row["nan"] = not_finite({"targets": targets, "land": land})
        out.append(row)
    return out


FORCE_PICK = {"kind": "smart", "route": {"targets": [{"boss": True}]}}      # 讓 ss.want 成立：壓力測試，不管這張是不是 BOSS 戰


def ask_ss(png: str, dev: str, items: Any, slot: int, mode: str, pick: Any = None) -> Dict[str, Any]:
    from ms.battle import ss as SS
    d, said = StubDev(dev, png), []
    old, SS.time = SS.time, type("T", (), {"sleep": staticmethod(lambda s: None), "time": staticmethod(time.time)})
    try:
        hold = SS.hold(d, items, pick or FORCE_PICK, slot, mode, None)
        hit = SS.auto(d, items, pick or FORCE_PICK, slot, mode, said.append)
    finally:
        SS.time = old
    return {"tap": bool(hit), "hold": bool(hold), "why": (d.taps[0][2] if d.taps else said[0] if said else "")[:260]}


def worker_seq(tasks: List[Dict[str, Any]], cache: Dict[str, Any]) -> List[Dict[str, Any]]:
    """tasks：同一台、照時間排好的一串。真的 Eyes 逐張看；只有現行分類是 battle 的才送進去（和主迴圈一樣）。"""
    from ms.battle import eyes as BE
    from ms.battle import loop as F
    from ms.battle import ss as SS
    from ms.core import devices as D
    light_threads()
    out, eyes, key, prev = [], None, None, None
    for t in tasks:
        dev = t["dev"]
        if eyes is None or (t["run"], dev) != key:
            key, eyes, prev = (t["run"], dev), BE.Eyes(dev, D.PROFILES[dev]["rect"]), None
            eyes.log = lambda m: None
            eyes.solo = t["party"] == 1
            SS.reset(dev)
        items = items_of(t, cache)
        scr = screen_of(items, t["party"])
        row = {"id": t["id"], "dev": dev, "kind": t["kind"], "t": t["t"], "stage": t["stage"], "run": t["run"], "screen": scr}
        if scr == "battle":
            try:
                strip = F.deck_slot(t["path"], dev)
            except Exception:
                strip = None
            slot = eyes.see(t["path"], items, t["t"], strip)
            row.update(slot=slot, how=eyes.how, turn_id=eyes.turn_id, hud=hud_row(eyes.hud), gap=None if prev is None else round(t["t"] - prev, 2), err=eyes.err)
            prev = t["t"]
            row["flash"] = SS._flash.get(dev) == t["t"]
            for mode in ("stage1", "stage2"):
                row[mode] = {str(k): ask_ss(t["path"], dev, items, k, mode) for k in ((slot,) if slot else (1, 2, 3, 4))}
        out.append(row)
    return out


def worker_flash(tasks: List[Dict[str, Any]], cache: Dict[str, Any]) -> List[Dict[str, Any]]:
    """tasks：[{dev, flash: 閃屏幀, calm: 同一台平常的幀（白字 OK）}]。時間軸是排出來的：驗 ss 的防呆在哪些排法會放行。
    每一種排法先 reset，照順序 ss.note，再對最後一張問 ss._stage2（真的函式）。"""
    import shutil
    import tempfile
    from ms.battle import hud as HUD
    from ms.battle import ss as SS
    out = []
    # (說明, [(幀, 秒, turn_id)])：c＝平常、f＝閃屏、x＝平常但只有這一格看得清楚
    plans = [("閃屏只有一張", [("c", 0.0, 1), ("f", 0.7, 1)]),
             ("閃屏連兩張、之前看過平常", [("c", 0.0, 1), ("f", 0.6, 1), ("f", 1.2, 1)]),
             ("閃屏持續超過 1 秒", [("c", 0.0, 1), ("f", 0.6, 1), ("f", 1.2, 1), ("f", 1.8, 1)]),
             ("閃屏前沒有看過平常的畫面（剛換回合或前一張認不出）", [("f", 0.0, 1), ("f", 0.6, 1)])]
    for t in tasks:
        dev, tmp = t["dev"], tempfile.mkdtemp(prefix="audit_flash_", dir=os.environ["MS_SHOTS_DIR"])
        fr = {k: HUD.classify(t[p], dev) for k, p in (("c", "calm"), ("f", "flash"))}
        items = {k: items_of({"path": t[p], "dev": dev}, cache) for k, p in (("c", "calm"), ("f", "flash"))}
        base = {"dev": dev, "flash": t["flash_id"], "calm": t["calm_id"], "screen_flash": screen_of(items["f"], 4), "hud_calm": hud_row(fr["c"]), "hud_flash": hud_row(fr["f"])}
        flips = [k for k in (1, 2, 3, 4) if fr["c"].ss(k) == "ok1" and fr["f"].ss(k) == "ok2"]
        for why, seq in plans:
            SS.reset(dev)
            for i, (k, sec, tid) in enumerate(seq):
                dst = os.path.join(tmp, f"{sha_of(why)[:6]}_{i}{os.path.splitext(t['flash'])[1]}")
                shutil.copyfile(t["calm"] if k == "c" else t["flash"], dst)
                os.utime(dst, (1e9 + sec, 1e9 + sec))
                SS.note(dev, 1000.0 + sec, dst, fr[k], tid, 1)
            idx = len(seq) - 1
            for slot in flips:
                dec, reason, _ = SS._stage2(dev, idx, slot)
                out.append({**base, "plan": why, "slot": slot, "dec": dec, "reason": reason[:200]})
        shutil.rmtree(tmp, ignore_errors=True)
        base.update(plan="", flips=flips)
        out.append(base)
    return out


def slim_route(r: Any) -> Any:
    if not isinstance(r, dict):
        return None
    keep = ("deg", "mode", "kind", "score", "hits", "boss", "allies", "reach", "wp_hits", "dw_hits", "mine_hits", "gain", "p25_hits", "p25_boss", "distinct_wp", "nominal",
            "dw_long", "dw_p75", "dw_die", "hp_now", "hp_src", "dw_touch", "mine_touch", "buff_pick", "tier", "margin", "mines_picked", "ms_buff_hits", "sdw_hits", "sdw_touch", "heart")
    out = {k: r[k] for k in keep if k in r}
    out["others"] = [{k: o[k] for k in ("deg", "score", "hits", "boss", "reach", "dw_hits", "mine_hits", "dw_long") if k in o} for o in (r.get("others") or [])[:5] if isinstance(o, dict)]
    return out


def choose_now(r: Dict[str, Any], t: Dict[str, Any], mem: Dict[str, Any], items: Any, stage: Dict[str, Any]) -> Dict[str, Any]:
    """照主迴圈／連線的叫法重選這一發（tactics.choose＋smart.plan_smart）。"""
    from ms.battle import smart as SM
    from ms.battle import tactics as TC
    from ms.battle import view as V
    dev = StubDev(r["dev"], t["path"])
    balls = {int(k): (v[0], v[1], t["t"], (r.get("src") or {}).get(k, "")) for k, v in r["balls"].items()}
    solo = (r.get("party") or 1) == 1
    acc = str(r["start"].get("account") or "") if solo else ""
    helper = (r.get("route") or {}).get("kind", "") if solo and r["me"] == 4 else ""        # 幫手的球型：當時讀到、記在這一發的 route.kind
    helper = helper if helper in ("pierce", "bounce") else ""
    kw = {}
    if hasattr(SM, "dw_ctx") and "items" in inspect.signature(SM.plan_smart).parameters:
        SM.dw_ctx(stage, items, mem, dev, shooting=False)
        kw = SM.dw_ctx(stage, items, mem, dev)
    foes = lambda: V.targets(dev.last_png, dev.rect, stage.get("id", ""))
    raw: Dict[str, Any] = {}

    def smart() -> Any:
        raw["smart"], raw["why"] = SM.plan_smart(dev, stage, r["me"], balls, acc, helper, **kw)
        return raw["smart"], raw["why"]

    pick, why = TC.choose(r["me"], balls, "smart", dev.aspect(), foes, 3, (), lambda: TC.plan_route(dev, stage, r["me"], balls),
                          lambda: TC.plan_combo(dev, stage, r["me"], balls, acc, helper), smart=smart)
    kind, skills = TC.ball_kind(stage, r["me"], acc, helper)
    out = {"sid": r["sid"], "kind": kind, "skills": list(skills), "pick": None, "why": (why or raw.get("why") or "")[:400]}
    if pick:
        out["pick"] = {"deg": pick["deg"], "kind": pick["kind"], "fallback": (pick.get("fallback") or "")[:200]}
        out["route"] = slim_route(pick.get("route"))
        out["why"] = str(pick.get("why") or "")[:500]
        out["nan"] = not_finite({"pick": {k: v for k, v in pick.items() if k != "route"}, "route": pick.get("route")})
    return out, pick


def worker_decide(tasks: List[Dict[str, Any]], cache: Dict[str, Any], old: bool = False) -> List[Dict[str, Any]]:
    """tasks：一場一個 {"rows": [...], "frames": {sid: [這一發的圖, 照時間]}}。"""
    from ms.screens import event as E
    light_threads() if not old else None
    out = []
    for g in tasks:
        mem: Dict[str, Any] = {}
        for r in g["rows"]:
            stage = E.load_stage(r["stage"])
            if stage is None:
                out.append({"sid": r["sid"], "err": "這個版本沒有這個關卡檔"})
                continue
            if not old and (r.get("party") or 1) == 1 and r["start"].get("team"):
                stage["team"] = r["start"]["team"]              # 用當時的隊伍（現在的關卡檔換過隊伍）；球型、能力用現在的表查
            fs = {f["kind"]: f for f in g["frames"].get(r["sid"], [])}
            b = fs.get("before")
            if not b:
                out.append({"sid": r["sid"], "err": "沒有出手前的圖"})
                continue
            items = items_of(b, cache)
            try:
                rec, pick = choose_now(r, b, mem, items, stage)
            except Exception as e:
                out.append({"sid": r["sid"], "err": f"{type(e).__name__}: {e}"[:300]})
                continue
            if not old and pick and pick.get("fallback"):
                rec["blind"] = blind_hits(r, b, pick["deg"])
            if not old:
                from ms.battle import hud as HUD
                from ms.battle import smart as SM
                from ms.battle import ss as SS
                SS.reset(r["dev"])
                SS.note(r["dev"], b["t"], b["path"], HUD.classify(b["path"], r["dev"]), 1, 1)
                rec["want"] = bool(SS.want(items, pick, stage["ss"], StubDev(r["dev"], b["path"])))
                rec["ss_single"] = ask_ss(b["path"], r["dev"], items, r["me"], stage["ss"], pick) if pick else None
                if pick:
                    rec["variants"] = variants(r, b, rec, stage)
                for k in ("end", "after"):
                    if k in fs:
                        SM.dw_ctx(stage, items_of(fs[k], cache), mem, StubDev(r["dev"], fs[k]["path"]), shooting=False)
            out.append(rec)
    return out


def blind_hits(r: Dict[str, Any], b: Dict[str, Any], deg: float) -> Dict[str, Any]:
    """退回「最近隊友」的那條線（選的時候不看傷害壁）：兩種球型的標稱線各撞幾次傷害壁、碰幾次敵人。"""
    from ms.battle import smart as SM
    from ms.battle import view as V
    from ms.core.devices import PROFILES
    p = PROFILES[r["dev"]]
    balls = {int(k): tuple(v) for k, v in r["balls"].items()}
    targets, land = SM.scene(V.load(b["path"], p["rect"]), r["stage"], balls=balls)
    out = {}
    for kind in ("bounce", "pierce"):
        path = SM._plan_path(balls[r["me"]], deg, targets, kind, p["aspect"], p["field"], land, ())
        n = SM.nominal(balls[r["me"]], deg, targets, kind, p["aspect"], p["field"], land, (), path)
        out[kind] = {"撞牆": n["dw"], "碰敵人": n["hits"]}
    return out


def variants(r: Dict[str, Any], b: Dict[str, Any], rec: Dict[str, Any], stage: Dict[str, Any]) -> Dict[str, Any]:
    """同一個盤面、同一顆球，只換能力（反事實）：看選線有沒有照能力改變。撞牆、踩雷次數一律用「沒有能力」的標稱線重數，才能互比。"""
    from ms.battle import smart as SM
    from ms.battle import view as V
    from ms.core.devices import PROFILES
    if r["stage"] not in WALL_STAGES:
        return {}
    p = PROFILES[r["dev"]]
    a = V.load(b["path"], p["rect"])
    balls = {int(k): tuple(v) for k, v in r["balls"].items()}
    targets, land = SM.scene(a, r["stage"], balls=balls)
    if not land["damage_walls"] and not land["mines"]:
        return {}
    kind = rec["kind"] or "bounce"
    out = {"walls": len(land["damage_walls"]), "mines": len(land["mines"])}
    for name, sk in (("none", ()), ("dw", ("dw",)), ("super_dw", ("super_dw",)), ("super_ms", ("super_ms",)), ("fly", ("fly",))):
        if name in ("dw", "super_dw") and not land["damage_walls"] or name in ("super_ms", "fly") and not land["mines"]:
            continue
        got, why = SM.decide(targets, land, kind, sk, r["me"], balls, p["field"], p["aspect"])
        if not got:
            out[name] = {"deg": None, "why": why[:160]}
            continue
        n = SM.nominal(balls[r["me"]], got["deg"], targets, kind, p["aspect"], p["field"], land, (), got["path"])
        out[name] = {"deg": got["deg"], "mode": got.get("mode"), "dw": n["dw"], "mine": n["mine"], "hits": n["hits"], "boss": n["boss"],
                     "tag": re.findall(r"［(掃雷增傷|超反傷先蹭牆)", got.get("why", ""))}
    return out


def worker_val(tasks: List[Dict[str, Any]], cache: Dict[str, Any]) -> List[Dict[str, Any]]:
    import numpy as np
    from PIL import Image
    from ms.battle import detector as DT
    light_threads()
    out = []
    for t in tasks:
        a = np.asarray(Image.open(t["path"]).convert("RGB"), dtype=np.uint8)
        d = DT.default().detect(a, {c: LOW for c in DT.CLASSES}, include_unreliable=True)
        boxes = {**d.by_class}
        for c, v in d.unreliable.items():
            boxes[c] = list(boxes.get(c) or []) + v
        out.append({"stem": t["stem"], "dev": t["dev"], "src": t["src"], "split": t["split"], "gt": t["gt"],
                    "pred": {c: [[b["x0"], b["y0"], b["x1"], b["y1"], b["conf"]] for b in v] for c, v in boxes.items() if v}})
    return out


WORKERS = {"frames": worker_frames, "seq": worker_seq, "flash": worker_flash, "decide": worker_decide, "val": worker_val}


def run_worker(args: argparse.Namespace) -> None:
    setup(args.root, args.iso)
    cache = {}
    for f in sorted(glob.glob(os.path.join(args.cache, "ocr_*.json"))) if args.cache else []:
        cache.update(jread(f))
    had = set(cache)
    tasks = jread(args.infile)
    kw = {"old": True} if args.worker == "decide" and args.old else {}
    out = WORKERS[args.worker](tasks, cache, **kw)
    new = {k: v for k, v in cache.items() if k not in had}
    if new and args.cache:
        jwrite(os.path.join(args.cache, f"ocr_{sha_of(sorted(new))[:16]}.json"), new)
    jwrite(args.outfile, out)


# ---------------------------------------------------------------- 主行程：分派
class Runner:
    def __init__(self, out: str, jobs: int) -> None:
        self.out, self.jobs = out, max(1, jobs)
        self.iso, self.cache, self.tmp = (os.path.join(out, d) for d in ("iso", "cache", "tmp"))
        for d in (self.iso, self.cache, self.tmp):
            os.makedirs(d, exist_ok=True)
        self.time: Dict[str, float] = {}

    def go(self, worker: str, batches: List[List[Any]], label: str = "", root: str = PROJECT, old: bool = False) -> List[Any]:
        """每批一個子行程，同時最多 jobs 個；照批次順序接回來。任何一批失敗就整個停（不拿殘缺的結果當完整）。"""
        t0, label = time.time(), label or worker
        wait = [(i, b) for i, b in enumerate(batches) if b]
        live: Dict[int, Any] = {}
        done: Dict[int, Any] = {}
        total = len(wait)
        try:
            while wait or live:
                while wait and len(live) < self.jobs:
                    i, b = wait.pop(0)
                    fi, fo = (os.path.join(self.tmp, f"{label}_{i}.{x}.json") for x in ("in", "out"))
                    jwrite(fi, b)
                    cmd = [sys.executable, "-B", os.path.abspath(__file__), "--worker", worker, "--root", root, "--iso", self.iso, "--cache", self.cache, "--infile", fi, "--outfile", fo] + (["--old"] if old else [])
                    err = open(fo + ".err", "w")
                    live[i] = (subprocess.Popen(cmd, cwd=self.out, stdout=err, stderr=err, stdin=subprocess.DEVNULL), fo)
                i, (p, fo) = next(iter(live.items()))
                for i, (p, fo) in list(live.items()):
                    try:
                        rc = p.wait(timeout=0.2)
                    except subprocess.TimeoutExpired:
                        continue
                    del live[i]
                    if rc:
                        raise SystemExit(f"{label} 第 {i} 批失敗（{rc}）：{open(fo + '.err').read()[-1500:]}")
                    done[i] = jread(fo)
                    print(f"  {label} {len(done)}/{total} 批，{time.time() - t0:.0f} 秒", flush=True)
        finally:
            for p, _ in live.values():
                p.kill()
                p.wait()
        self.time[label] = round(self.time.get(label, 0) + time.time() - t0, 1)
        return [x for i in sorted(done) for x in done[i]]


def chunks(v: List[Any], n: int) -> List[List[Any]]:
    return [v[i:i + n] for i in range(0, len(v), n)]


def git(*a: str) -> str:
    return subprocess.run(["git", "-C", PROJECT, *a], capture_output=True, text=True, check=True).stdout


def old_tree(out: str, commit: str) -> str:
    """當時版本的程式（git archive，只讀 repo，不建 worktree）。"""
    dst = os.path.join(out, "old", commit)
    if not os.path.exists(os.path.join(dst, ".done")):
        os.makedirs(dst, exist_ok=True)
        p1 = subprocess.Popen(["git", "-C", PROJECT, "archive", commit, "ms", "stages", "assets/vision", "assets/terrain", "assets/boss", "config.json"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        subprocess.run(["tar", "-x", "-C", dst], stdin=p1.stdout, check=False)
        if p1.wait():             # config.json 沒進版控的版本
            p1 = subprocess.Popen(["git", "-C", PROJECT, "archive", commit, "ms", "stages", "assets/vision", "assets/terrain", "assets/boss"], stdout=subprocess.PIPE)
            subprocess.run(["tar", "-x", "-C", dst], stdin=p1.stdout, check=True)
            if p1.wait():
                raise SystemExit(f"git archive {commit} 失敗")
        open(os.path.join(dst, ".done"), "w").close()
    return dst


def code_state() -> Dict[str, Any]:
    h = hashlib.sha256()
    for f in sorted(glob.glob(os.path.join(PROJECT, "ms", "**", "*.py"), recursive=True) + glob.glob(os.path.join(PROJECT, "assets", "vision", "*")) +
                    [os.path.join(PROJECT, "stages", s + ".json") for s in STAGES]):
        h.update(os.path.relpath(f, PROJECT).encode() + open(f, "rb").read())
    try:
        head, dirty = git("rev-parse", "--short", "HEAD").strip(), git("status", "--short", "--", "ms", "stages", "assets").splitlines()
    except (OSError, subprocess.CalledProcessError):
        head, dirty = "?", []
    return {"head": head, "ms_dirty": dirty, "ms_sha": h.hexdigest()[:16]}


def hud_split() -> Dict[str, str]:
    """hud_v1 的 train／val／test 各用了哪些圖（ml_work 不在就空的）。"""
    out = {}
    for m in read_lines(os.path.join(PROJECT, "ml_work", "hud", "manifest.jsonl")):
        for f in [m["frame"], *(m.get("aliases") or ())]:
            out[f] = m.get("split") or "?"
    return out


def board_split() -> Dict[str, str]:
    p = os.path.join(PROJECT, "ml_work", "dataset_v3", "manifest.json")
    return {i["src"]: i["split"] for i in jread(p)["images"]} if os.path.exists(p) else {}


def val_tasks() -> List[Dict[str, Any]]:
    ds = os.path.join(PROJECT, "ml_work", "dataset_v3")
    if not os.path.exists(os.path.join(ds, "split.json")):
        return []
    src = {i["stem"]: i.get("src", "") for i in jread(os.path.join(ds, "manifest.json"))["images"]}
    meta = jread(os.path.join(ds, "split.json"))["images"]
    cls = jread(os.path.join(PROJECT, "assets", "vision", "board_v3.json"))["classes"]
    out = []
    for sp in ("train", "val"):
        for f in sorted(glob.glob(os.path.join(ds, "labels", sp, "*.txt"))):
            stem = os.path.basename(f)[:-4]
            gt: Dict[str, List[List[float]]] = {}
            for ln in open(f):
                v = ln.split()
                if len(v) == 5:
                    c, cx, cy, w, h = int(v[0]), *map(float, v[1:])
                    gt.setdefault(cls[c], []).append([cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2])
            out.append({"stem": stem, "split": sp, "dev": (meta.get(stem) or {}).get("dev") or "?", "src": src.get(stem, ""), "gt": gt, "path": os.path.join(ds, "images", sp, stem + ".jpg")})
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", help="輸出資料夾（必填；不可在專案根目錄裡）")
    ap.add_argument("--since", default="20261209", help="場次日期從（YYYYMMDD）")
    ap.add_argument("--until", default="20261214", help="場次日期到（含）")
    ap.add_argument("--stage", nargs="+", default=list(STAGES))
    ap.add_argument("--device", nargs="+", default=list(DEVICES), choices=DEVICES)
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--limit", type=int, default=0, help="每台每關最多幾發（0＝全部）")
    ap.add_argument("--only", nargs="+", choices=PHASES, help="只跑這幾段（其他段用已有的中間檔）")
    ap.add_argument("--fresh-ocr", action="store_true", help="不用文字辨識快取，重新辨識")
    for x in ("--worker", "--root", "--iso", "--cache", "--infile", "--outfile"):
        ap.add_argument(x, help=argparse.SUPPRESS)
    ap.add_argument("--old", action="store_true", help=argparse.SUPPRESS)
    args = ap.parse_args()
    if args.worker:
        return run_worker(args)
    if not args.out:
        ap.error("要給 --out")
    out = os.path.realpath(args.out)
    if os.path.commonpath([out, os.path.realpath(PROJECT)]) == os.path.realpath(PROJECT):
        ap.error("--out 不可以在專案資料夾裡")
    os.makedirs(out, exist_ok=True)
    t0, R = time.time(), Runner(out, args.jobs)
    if args.fresh_ocr:
        for f in glob.glob(os.path.join(R.cache, "ocr_*.json")):
            os.remove(f)
    todo = set(args.only or PHASES)
    state0 = code_state()
    S = load_shots(os.path.join(PROJECT, ".debug_captures", "shots"), args.since, args.until, args.stage, args.device, args.limit)
    print(f"{len(S['rows'])} 發、{len(S['frames'])} 張圖、缺圖 {len(S['missing'])}；HEAD {state0['head']}（ms 指紋 {state0['ms_sha']}）", flush=True)
    raw = lambda n: os.path.join(out, "raw", n + ".json")
    bond = bond_frames(args.since, args.until, args.device, args.stage) if not args.limit else []
    if "frames" in todo:
        jwrite(raw("frames"), R.go("frames", chunks(S["frames"], 25)))
        jwrite(raw("bond"), R.go("frames", chunks(bond, 40), "bond"))
    if "seq" in todo:
        groups = collections.defaultdict(list)
        for f in S["frames"] + [b for b in bond if b["stage"] != "other"]:
            groups[f["dev"]].append(dict(f, run="live"))
        for f in seq_frames(args.device) if not args.limit else []:
            groups[f["run"]].append(f)
        jwrite(raw("seq"), R.go("seq", [sorted(v, key=lambda f: f["t"]) for _, v in sorted(groups.items())]))
    if "flash" in todo and os.path.exists(raw("bond")):
        jwrite(raw("flash"), R.go("flash", [flash_tasks(jread(raw("bond")) + jread(raw("frames")))]))
    if "decide" in todo:
        jwrite(raw("decide"), decide_all(R, out, S))
    if "val" in todo:
        jwrite(raw("val"), R.go("val", chunks(val_tasks(), 160)))
    state1 = code_state()
    if "report" in todo:
        sys.path.insert(0, os.path.join(PROJECT, "tools"))
        rep = report(out, args.since, args.until, S, {n: jread(raw(n)) if os.path.exists(raw(n)) else [] for n in ("frames", "bond", "seq", "flash", "decide", "val")})
        rep["result_sha"] = sha_of(rep)
        jwrite(os.path.join(out, "summary.json"), rep, indent=1)
        with open(os.path.join(out, "summary_auto.md"), "w", encoding="utf-8") as fh:
            fh.write(markdown(rep))
        print("result_sha", rep["result_sha"])
    old_meta = jread(os.path.join(out, "meta.json")) if os.path.exists(os.path.join(out, "meta.json")) else {}
    jwrite(os.path.join(out, "meta.json"), {"args": vars(args), "seconds": {**(old_meta.get("seconds") or {}), **R.time}, "total_s": round(time.time() - t0, 1), "code": state0,
                                           "code_changed_while_running": state0["ms_sha"] != state1["ms_sha"], "finished": time.strftime("%F %T")}, indent=1)
    if state0["ms_sha"] != state1["ms_sha"]:
        print("注意：跑的途中 ms/ 或關卡檔被改過，這一份混了兩個版本")
    print(f"完成，{time.time() - t0:.0f} 秒 → {out}")


def flash_tasks(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """黃光佔畫面七成以上、隊伍列看得到 OK 的真實幀；配同一台時間最近、至少一格白字 OK（hud ok1）的平常幀。"""
    P = lambda r: r["id"] if os.path.isabs(r["id"]) else os.path.join(PROJECT, "" if r["id"].startswith(".debug") else ".debug_captures/shots", r["id"])
    fl = [r for r in rows if r["yellow"] >= 0.7 and r["hud"]]
    out = []
    for f in fl:
        calm = [c for c in rows if c["dev"] == f["dev"] and c["yellow"] < 0.3 and c["hud"] and c["screen"] == "battle" and
                sum(x == "ok1" and y == "ok2" for x, y in zip(c["hud"]["ss"], f["hud"]["ss"])) >= 1]
        if calm:
            c = min(calm, key=lambda c: (-sum(x == "ok1" and y == "ok2" for x, y in zip(c["hud"]["ss"], f["hud"]["ss"])), abs(c["t"] - f["t"]), c["id"]))
            out.append({"dev": f["dev"], "flash": P(f), "flash_id": f["id"], "calm": P(c), "calm_id": c["id"]})
    return out


def decide_all(R: Runner, out: str, S: Dict[str, Any]) -> List[Dict[str, Any]]:
    by = collections.defaultdict(list)
    for r in S["rows"]:
        by[r["dev"], r["run"]].append(r)
    fr = collections.defaultdict(list)
    for f in S["frames"]:
        fr[f["sid"]].append(f)
    runs = [{"rows": v, "frames": {r["sid"]: fr[r["sid"]] for r in v}} for _, v in sorted(by.items())]
    now = {x["sid"]: x for x in R.go("decide", chunks(runs, 8))}
    # 當時的版本：開場時間之前最後一個 commit；重播不出來再試下一個（當時可能已經改好、還沒 commit）
    log = [ln.split() for ln in git("log", "--format=%h %ct", "--reverse").splitlines()]
    commits = [(int(t), h) for h, t in log]
    start = lambda g: time.mktime(time.strptime(g["rows"][0]["run"], "%Y%m%d-%H%M%S"))
    need, old = runs, collections.defaultdict(dict)
    for step in (0, 1):
        use = collections.defaultdict(list)
        for g in need:
            i = max([k for k, (t, _) in enumerate(commits) if t <= start(g)] or [0]) + step
            if i < len(commits):
                use[commits[i][1]].append(g)
        for c, gs in sorted(use.items()):
            for x in R.go("decide", chunks(gs, max(2, math.ceil(len(gs) / R.jobs))), f"decide@{c}", root=old_tree(out, c), old=True):
                old[x["sid"]][c] = x
        rec = {r["sid"]: r for r in S["rows"]}
        need = [g for g in need if any(not same_line(rec[r["sid"]], x) for r in g["rows"] for x in [list(old[r["sid"]].values())[-1] if old[r["sid"]] else None])]
    return [dict(now[r["sid"]], old=old.get(r["sid"]) or {}) for r in S["rows"]]


def same_line(r: Dict[str, Any], x: Any) -> bool:
    return bool(x and x.get("pick") and ang(x["pick"]["deg"], r["deg"]) <= SAME_DEG)


# ---------------------------------------------------------------- 彙整
def engine_thresholds() -> Dict[str, float]:
    """引擎真正用的門檻：從原始碼的常數讀（不 import，主行程不載入 ms）。"""
    txt = {f: open(os.path.join(PROJECT, "ms", "battle", f + ".py"), encoding="utf-8").read() for f in ("terrain", "view", "smart", "eyes")}
    num = lambda f, n: float(re.search(rf"^{n} = ([0-9.]+)", txt[f], re.M).group(1))
    return {"boss": num("view", "ONNX_BOSS_MIN"), "enemy": num("smart", "ONNX_ENEMY_MIN"), "weakpoint": float(re.search(r'"board_v3.onnx": ([0-9.]+)', txt["terrain"]).group(1)),
            "move_panel": num("terrain", "ONNX_MOVE_PANEL_MIN"), "warp": num("terrain", "ONNX_WARP_MIN"), "block": num("terrain", "ONNX_BLOCK_MIN"), "mine": num("terrain", "ONNX_MINE_MIN"),
            "gravity": num("terrain", "ONNX_GRAVITY_MIN"), "shield": num("terrain", "ONNX_SHIELD_MIN"), "damage_wall": num("terrain", "ONNX_DAMAGE_WALL_MIN"),
            "heart": num("terrain", "ONNX_HEART_MIN"), "ally": num("eyes", "ALLY_MIN")}


def report(out: str, since: str, until: str, S: Dict[str, Any], X: Dict[str, Any]) -> Dict[str, Any]:
    rows, frames = S["rows"], X["frames"]
    devs = [d for d in DEVICES if any(r["dev"] == d for r in rows)]
    stages = [s for s in STAGES if any(r["stage"] == s for r in rows)]
    rep: Dict[str, Any] = {"母數": rep_base(S, devs, stages), "A1_hud與舊規則": rep_hud(frames, X["bond"], devs), "A2_閃屏": rep_flash(X, devs, since, until),
                           "B1_補牆": rep_walls(frames, devs, stages), "B2_選線": rep_lines(rows, X["decide"], devs), "B3_board_v3": rep_board(frames, X["val"], devs, stages)}
    try:
        rep["抽查拼圖"] = sheets(out, S, X, rep)
    except ImportError:
        rep["抽查拼圖"] = []
    return rep


def rep_base(S: Dict[str, Any], devs: List[str], stages: List[str]) -> Dict[str, Any]:
    t = []
    for d in devs:
        for s in stages:
            rs = [r for r in S["rows"] if r["dev"] == d and r["stage"] == s]
            fs = [f for f in S["frames"] if f["dev"] == d and f["stage"] == s]
            if rs:
                t.append({"dev": d, "stage": s, "場": len({r["run"] for r in rs}), "發": len(rs), **{k: sum(f["kind"] == k for f in fs) for k in ("before", "end", "after")},
                          "當時沒記停球圖": sum(not r.get("after_jpg") for r in rs)})
    return {"表": t, "總發": len(S["rows"]), "總圖": len(S["frames"]), "場（每台各算）": len({(r["dev"], r["run"]) for r in S["rows"]}), "房間": len({r["room"] for r in S["rows"]}),
            "有紀錄但圖不在": S["missing"], "範圍內其他關卡（沒有存圖，不收）": S["skipped"], "人數": dict(collections.Counter(str(r.get("party")) for r in S["rows"]))}


def rep_hud(frames: List[Dict[str, Any]], bond: List[Dict[str, Any]], devs: List[str]) -> Dict[str, Any]:
    sp = hud_split()
    src = lambda f: sp.get(f["id"] if f["id"].startswith(".debug") else ".debug_captures/shots/" + f["id"], "沒見過")
    fs = [f for f in frames if f["hud"]] + [f for f in bond if f["hud"] and f["screen"] == "battle" and f["stage"] != "other"]
    keys = ("同意亮", "同意沒亮", "補認", "否決", "hud沒把握_舊亮", "hud沒把握_舊沒亮", "hud說GO_舊亮", "hud說GO_舊沒亮")

    def table(sel: List[Dict[str, Any]], only_turn: bool = False) -> Dict[str, Any]:
        c: collections.Counter = collections.Counter()
        for f in sel:
            for k in range(4):
                if not only_turn or f["me"] == k + 1:
                    c[rel_hud_old(f["hud"]["ss"][k], f["old"][k]["lit"])] += 1
        n = sum(c.values())
        lit = c["同意亮"] + c["否決"] + c["hud沒把握_舊亮"] + c["hud說GO_舊亮"]
        return {"格": n, **{k: c[k] for k in keys}, "同意率%": pct(c["同意亮"] + c["同意沒亮"], n), "補認率%": pct(c["補認"], n), "否決率%": pct(c["否決"], n),
                "舊規則說亮裡被否決%": pct(c["否決"], lit)}
    diff = []
    for f in fs:
        for k in range(4):
            h, o = f["hud"]["ss"][k], f["old"][k]
            rel = rel_hud_old(h, o["lit"])
            if rel not in ("同意亮", "同意沒亮"):
                diff.append({"圖": f["id"], "dev": f["dev"], "格": k + 1, "關係": rel, "hud": h, "hud最像": f["hud"]["raw"][k], "p": f["hud"]["p"][k], "舊文字": o["ocr"], "圖形分": o["pix"],
                             "輪到": f["me"], "hud資料": src(f), "畫面": f["screen"]})
    before = [f for f in frames if f["kind"] == "before" and f["hud"]]
    turn = {d: {"出手前": sum(f["dev"] == d for f in before), "hud同意輪到誰": sum(f["dev"] == d and f["hud"]["active"] == f["me"] for f in before),
                "hud沒把握": sum(f["dev"] == d and f["hud"]["active"] is None for f in before),
                "hud說別格": [f["id"] for f in before if f["dev"] == d and f["hud"]["active"] not in (None, f["me"])]} for d in devs}
    return {"說明": "單張、四格都算；同意率不是準確率（沒有人工標準答案）。補認＝hud 說亮、舊規則沒認到；否決＝hud 說沒亮、舊規則說亮。hud 用 HudFrame.ss，舊規則用 ss._lit_how。",
            "各裝置": {d: table([f for f in fs if f["dev"] == d]) for d in devs}, "全部": table(fs),
            "依hud訓練資料": {s: table([f for f in fs if src(f) == s]) for s in ("train", "val", "test", "沒見過") if any(src(f) == s for f in fs)},
            "只看出手前輪到的那一格": {d: table([f for f in before if f["dev"] == d], True) for d in devs},
            "ss分布": {d: dict(collections.Counter(str(x) for f in fs if f["dev"] == d for x in f["hud"]["ss"])) for d in devs},
            "不一致清單": sorted(diff, key=lambda x: (x["關係"], x["圖"], x["格"])), "輪到誰": turn}


def rep_flash(X: Dict[str, Any], devs: List[str], since: str, until: str) -> Dict[str, Any]:
    allf = [f for f in X["frames"] + X["bond"] if f["hud"]]
    yellow = [{"圖": f["id"], "dev": f["dev"], "關卡": f["stage"], "黃光比例": f["yellow"], "hud": f["hud"]["ss"], "現行分類": f["screen"], "輪到": f["hud"]["active"]} for f in allf if f["yellow"] >= 0.7]
    seq = [s for s in X["seq"] if s["screen"] == "battle"]
    ok2 = [f for f in X["frames"] if f["hud"] and "ok2" in f["hud"]["ss"]]
    fires = {m: [{"圖": s["id"], "dev": s["dev"], "格": k, "why": v["why"]} for s in seq for k, v in (s.get(m) or {}).items() if v["tap"]] for m in ("stage1", "stage2")}
    pairs = {d: sum(1 for s in seq if s["dev"] == d and s["kind"] != "seq" and s.get("gap") is not None and 0.25 <= s["gap"] <= 1.5) for d in devs}
    pairs_seq = {d: sum(1 for s in seq if s["dev"] == d and s["kind"] == "seq" and s.get("gap") is not None and 0.25 <= s["gap"] <= 1.5) for d in devs}
    return {"黃光幀": yellow, "戰鬥幀（照時間餵 Eyes）": len(seq), "真實連續對（0.25～1.5 秒）_本批": pairs, "真實連續對_11月連續截圖": pairs_seq,
            "多格ok1變ok2被標閃光": [s["id"] for s in seq if s.get("flash")], "shots裡hud說ok2的圖": [{"圖": f["id"], "hud": f["hud"]["ss"], "黃光比例": f["yellow"]} for f in ok2],
            "重播會點SS": {m: {"次數": len(v), "清單": v if m == "stage2" else v[:0]} for m, v in fires.items()},
            "合成時間軸壓力": [f for f in X["flash"]], "看圖間隔": rep_gap(devs, since, until)}


def rep_gap(devs: List[str], since: str, until: str) -> Dict[str, Any]:
    """stage2 要兩張相隔 ≤1.5 秒：從紀錄裡真實的截圖時間看，這台做不做得到。mid＝同一台連續看到球的時間（相對放手）；seen＝出手那張圖到拉弓的秒數。"""
    g, age = collections.defaultdict(list), collections.defaultdict(list)
    for r in read_lines(os.path.join(PROJECT, ".debug_captures", "shots", "shots.jsonl")):
        if not since <= str(r.get("run", ""))[:8] <= until or r.get("dev") not in devs:
            continue
        m = [x for x in r.get("mid") or [] if x[3] == r["dev"]]
        g[r["dev"]] += [b[0] - a[0] for a, b in zip(m, m[1:])]
        s = (r.get("seen") or {}).get(str(r["me"])) or []
        if len(s) > 2 and r.get("aim") == "smart":
            age[r["dev"], "12/13起" if r["run"] >= "20261213" else "12/09～12/11", "單人" if r.get("party") == 1 else "連線"].append(s[2])
    return {"連續兩張截圖相隔（連線場）": {d: {"n": len(v), "p10": quant(v, .1), "中位": quant(v, .5), "p90": quant(v, .9), "≤1.5秒%": pct(sum(x <= 1.5 for x in v), len(v))} for d, v in sorted(g.items())},
            "出手那張圖到拉弓（含算路線；hold 後下一張至少要再隔這麼久）": {"／".join(k): {"n": len(v), "最短": round(min(v), 2), "中位": quant(v, .5), "p90": quant(v, .9), "≤1.5秒": sum(x <= 1.5 for x in v)} for k, v in sorted(age.items())}}


def rep_walls(frames: List[Dict[str, Any]], devs: List[str], stages: List[str]) -> Dict[str, Any]:
    fs = [f for f in frames if "walls" in f]
    lp = os.path.join(PROJECT, "tools", "fixtures", "damage_walls_1213", "labels.json")
    lab = {x["file"]: x for x in jread(lp)["labels"]} if os.path.exists(lp) else {}
    sides = lambda segs: sorted({s["side"] for s in segs})
    group = collections.defaultdict(list)
    for f in fs:
        if f["battle"]:
            group[f["room"], f["battle"]].append(f)
    table, adds, partial = [], [], []
    for f in fs:
        o, n = sides(f["walls0"]), sides(f["walls"])
        for s in f["walls"]:
            if s.get("src") == "color":
                L = lab.get(f["id"])
                mates = [g for g in group.get((f["room"], f["battle"]), []) if g["id"] != f["id"]]
                seen = [g["id"] for g in mates if s["side"] in sides(g["walls0"])]
                verdict = ("標註對" if s["side"] in L["walls"] else "標註錯") if L else "同場別張ONNX認到" if seen else "沒有佐證"
                adds.append({"圖": f["id"], "dev": f["dev"], "stage": f["stage"], "battle": f["battle"], "面": s["side"], "分數": s["v"], "判定": verdict, "標註組": L["split"] if L else "", "同場佐證": len(seen), "同場張數": len(mates)})
        full = [a["side"] for a in f["walls"] if a.get("src") != "color" and not any(b["side"] == a["side"] and b["lo"] == a["lo"] and b["hi"] == a["hi"] for b in f["walls0"])]
        if full:
            partial.append({"圖": f["id"], "面": full})
    for d in devs:
        for st in stages:
            v = [f for f in fs if f["dev"] == d and f["stage"] == st]
            if not v:
                continue
            a = [x for x in adds if x["dev"] == d and x["stage"] == st]
            table.append({"dev": d, "stage": st, "圖": len(v), "ONNX有牆的圖": sum(bool(f["walls0"]) for f in v), "補牆的圖": len({x["圖"] for x in a}), "補的面": len(a),
                          "補滿缺口的圖": len({p["圖"] for p in partial} & {f["id"] for f in v}), **{k: sum(x["判定"] == k for x in a) for k in ("標註對", "標註錯", "同場別張ONNX認到", "沒有佐證")},
                          "最後幾面": dict(collections.Counter(str(len(sides(f["walls"]))) for f in v))})
    score = {}
    for sp in ("tune", "val", "neg"):
        for stage in ("補牆前", "補牆後"):
            tp = fp = fn = n = 0
            for f in fs:
                L = lab.get(f["id"])
                if L and L["split"] == sp:
                    g, t = set(sides(f["walls0" if stage == "補牆前" else "walls"])), set(L["walls"])
                    tp, fp, fn, n = tp + len(g & t), fp + len(g - t), fn + len(t - g), n + 1
            score[f"{sp}／{stage}"] = {"圖": n, "對": tp, "多": fp, "漏": fn, "精確率%": pct(tp, tp + fp), "召回%": pct(tp, tp + fn)}
    conflict = []
    for (rm, b), v in sorted(group.items(), key=str):
        c = collections.Counter(tuple(sides(f["walls"])) for f in v)
        if len(c) > 1:
            top = c.most_common(1)[0][0]
            conflict += [{"圖": f["id"], "battle": b, "這張": sides(f["walls"]), "同場多數": list(top), "同場張數": len(v)} for f in v if tuple(sides(f["walls"])) != top]
    odd = [{"圖": f["id"], "dev": f["dev"], "stage": f["stage"], "battle": f["battle"], "畫面": f["screen"], "ONNX": sides(f["walls0"]), "補後": sides(f["walls"]), "低信心看到": f["walls_low"], "標註": lab.get(f["id"], {}).get("walls")}
           for f in fs if f["stage"] in WALL_STAGES and len(sides(f["walls"])) != 2 or f["stage"] not in WALL_STAGES and f["walls"]]
    return {"表": table, "逐面標註對照": score, "補牆清單": adds, "補滿缺口清單": partial, "同一房同一戰牆不一致": conflict, "面數不尋常（king／queen 標註過的戰都是剛好 2 面；santathese 應為 0）": odd,
            "和 smart.scene 的結果不同": [f["id"] for f in fs if not f["walls_same_as_scene"]], "標註張數": len(lab)}


def rep_lines(rows: List[Dict[str, Any]], dec: List[Dict[str, Any]], devs: List[str]) -> Dict[str, Any]:
    D = {x["sid"]: x for x in dec}
    out_rows, why = [], collections.Counter()
    per = collections.defaultdict(collections.Counter)
    for r in rows:
        x = D.get(r["sid"]) or {"err": "沒有重播"}
        olds = {c: same_line(r, o) for c, o in (x.get("old") or {}).items()}
        now = same_line(r, x)
        cat = "重播失敗" if x.get("err") else "現行沒有線" if not x.get("pick") else "現行＝當時" if now else "程式或設定改了" if any(olds.values()) else "當時版本也重播不出來"
        per[r["dev"]][cat] += 1
        why[cat] += 1
        rk = (r.get("route") or {}).get("kind", "")
        rk = "" if rk == "unknown" else rk
        p = x.get("pick") or {}
        out_rows.append({"sid": r["sid"], "stage": r["stage"], "battle": r["battle"], "me": r["me"], "類": cat, "當時": r["deg"], "現行": p.get("deg"), "差": None if not p else round(ang(p["deg"], r["deg"]), 1),
                         "當時mode": (r.get("route") or {}).get("mode") or r["kind"], "現行mode": (x.get("route") or {}).get("mode") or p.get("kind"), "當時球型": rk, "現行球型": x.get("kind"), "能力": x.get("skills"),
                         "重現的commit": [c for c, ok in olds.items() if ok]})
    fb = lambda x: bool((x.get("pick") or {}).get("fallback"))
    nan = [{"sid": x["sid"], "哪裡": x["nan"][:5]} for x in dec if x.get("nan")]
    none = [{"sid": x["sid"], "why": x.get("why", "")[:200]} for x in dec if not x.get("err") and not x.get("pick")]
    fall = [{"sid": x["sid"], "標稱線": x.get("blind"), "fallback": x["pick"]["fallback"], "當時也是": bool(next(r for r in rows if r["sid"] == x["sid"]).get("fallback"))} for x in dec if fb(x)]
    # 沒有反傷害壁的能力，選的線比其他候選多撞牆
    bump = []
    for x in dec:
        rt = x.get("route") or {}
        if set(x.get("skills") or ()) & {"dw", "super_dw"} or "dw_hits" not in rt:
            continue
        alt = [o for o in rt.get("others") or [] if o.get("reach", 0) >= 0.8 and "dw_hits" in o and o["dw_hits"] <= rt["dw_hits"] - 1.0 and o.get("hits", 0) >= rt.get("hits", 0) - 0.5]
        if rt["dw_hits"] >= 2 or alt:
            bump.append({"sid": x["sid"], "mode": rt.get("mode"), "deg": rt["deg"], "平均撞牆": rt["dw_hits"], "整發估撞牆": rt.get("dw_long"), "少撞的候選": alt[:2], "扣光血機率": rt.get("dw_die")})
    # 能力反事實
    V = collections.defaultdict(list)
    for x in dec:
        v = x.get("variants") or {}
        if v.get("none", {}).get("deg") is None:
            continue
        for k in ("dw", "super_dw", "super_ms", "fly"):
            if v.get(k, {}).get("deg") is not None:
                V[k].append((x["sid"], v["none"], v[k]))
    cf = {}
    for k, v in sorted(V.items()):
        key = "dw" if "dw" in k else "mine"
        cf[k] = {"盤面": len(v), "換線": sum(ang(a["deg"], b["deg"]) > SAME_DEG for _, a, b in v), f"標稱線平均{'撞傷害壁' if key == 'dw' else '踩雷'}_沒能力": round(sum(a[key] for _, a, _ in v) / len(v), 2),
                 f"標稱線平均{'撞傷害壁' if key == 'dw' else '踩雷'}_有能力": round(sum(b[key] for _, _, b in v) / len(v), 2), "多": sum(b[key] > a[key] for _, a, b in v), "少": sum(b[key] < a[key] for _, a, b in v),
                 "標稱線碰敵人_沒能力": round(sum(a["hits"] for _, a, _ in v) / len(v), 2), "標稱線碰敵人_有能力": round(sum(b["hits"] for _, _, b in v) / len(v), 2),
                 "反而更少（最多10筆）": [{"sid": s, "沒能力": a, "有能力": b} for s, a, b in v if b[key] < a[key]][:10]}
    avoid = [{"sid": s, "沒能力": a, "超掃雷": b} for s, a, b in V["super_ms"] if a["mine"] - b["mine"] >= 2]
    ssc = collections.Counter()
    ssl = []
    for r in rows:
        x = D.get(r["sid"]) or {}
        if r.get("ss") is not None and x.get("ss_single"):
            a, b = bool(r["ss"]), x["ss_single"]["tap"]
            ssc[("當時放" if a else "當時沒放") + "／" + ("現行單張會放" if b else "現行單張不放")] += 1
            if a != b:
                ssl.append({"sid": r["sid"], "當時": a, "現行單張": b, "why": x["ss_single"]["why"]})
    return {"各裝置": {d: dict(per[d]) for d in devs}, "全部": dict(why), "同一場兩版本可比發": sum(bool(x.get("old")) for x in dec), "逐發": out_rows, "NaN": nan, "沒有線": none, "改用最近隊友": fall,
            "重播失敗": [{"sid": x["sid"], "err": x["err"]} for x in dec if x.get("err")], "沒反傷卻多撞牆": sorted(bump, key=lambda b: -b["平均撞牆"]), "能力反事實": cf, "超掃雷反而少踩2個以上": avoid,
            "當時的球能力": dict(collections.Counter("＋".join(x.get("skills") or []) or "沒有能力" for x in dec if not x.get("err"))), "SS單張對照": dict(ssc), "SS單張不同": ssl}


def rep_board(frames: List[Dict[str, Any]], val: List[Dict[str, Any]], devs: List[str], stages: List[str]) -> Dict[str, Any]:
    th = engine_thresholds()
    sp = board_split()
    fs = [f for f in frames if f.get("det_ok")]
    src = lambda f: sp.get(".debug_captures/shots/" + f["id"], "沒見過")
    table = []
    for c in th:
        for d in devs:
            v = [f for f in fs if f["dev"] == d]
            confs = [b[4] for f in v for b in (f["det"].get(c) or [])]
            on = [x for x in confs if x >= th[c]]
            near = [x for x in confs if abs(x - th[c]) < NEAR]
            table.append({"類": c, "dev": d, "圖": len(v), "過門檻框": len(on), "有框的圖": sum(any(b[4] >= th[c] for b in f["det"].get(c) or []) for f in v), "信心p10": quant(on, .1), "信心中位": quant(on, .5),
                          "接近門檻框": len(near), "接近門檻占比%": pct(len(near), len(on) + sum(th[c] - NEAR < x < th[c] for x in confs)), "門檻下0.1內": sum(th[c] - 0.1 <= x < th[c] for x in confs)})
    stage_cnt = {s: {c: sum(sum(b[4] >= th[c] for b in f["det"].get(c) or []) for f in fs if f["stage"] == s) for c in th} for s in stages}
    stage_img = {s: {c: [f["id"] for f in fs if f["stage"] == s and any(b[4] >= th[c] for b in f["det"].get(c) or [])] for c in ("warp", "block", "gravity", "shield", "heart", "mine", "move_panel")} for s in stages}
    # 同一台、同一場、同一戰，時間相鄰兩張：固定不動的東西有沒有都認到（40u 以內算同一個）
    inc = collections.defaultdict(lambda: [0, 0])
    inc_list = collections.defaultdict(list)
    g = collections.defaultdict(list)
    for f in fs:
        if f["battle"] and f["screen"] == "battle":
            g[f["dev"], f["run"], f["battle"]].append(f)
    H = {"iphone8": 1334, "iphone7": 1334, "ipad": 1282, "main16pm": 1630}
    for (d, _, _), v in sorted(g.items(), key=str):
        v.sort(key=lambda f: f["t"])
        for a, b in zip(v, v[1:]):
            for c in ("warp", "block", "gravity", "shield", "heart", "mine"):
                A, B = ([((x[0] + x[2]) * 375, (x[1] + x[3]) / 2 * H[d]) for x in f["det"].get(c) or [] if x[4] >= th[c]] for f in (a, b))
                hit = sum(any(math.dist(p, q) <= 40 for q in B) for p in A)
                inc[c, d][0] += len(A) + len(B) - 2 * hit if hit <= len(B) else len(A) - hit
                inc[c, d][1] += len(A) + len(B)
                if A and hit < len(A) and c != "mine":
                    inc_list[c].append([a["id"], b["id"]])
            A, B = ({s["side"] for s in f["walls0"]} for f in (a, b))
            A2, B2 = ({s["side"] for s in f["walls"]} for f in (a, b))
            inc["damage_wall（補牆前，面）", d][0] += len(A ^ B)
            inc["damage_wall（補牆前，面）", d][1] += len(A) + len(B)
            inc["damage_wall（補牆後，面）", d][0] += len(A2 ^ B2)
            inc["damage_wall（補牆後，面）", d][1] += len(A2) + len(B2)
    # 驗證集
    pr: Dict[str, Any] = {}
    cnt = collections.defaultdict(lambda: collections.Counter())
    bad = collections.defaultdict(list)
    for v in val:
        for c, b in v["gt"].items():
            cnt[c][f"{v['split']}／{v['dev']}"] += len(b)
            cnt[c][v["split"]] += len(b)
    for c in th:
        for d in ["全部", *DEVICES]:
            tp = np_ = ng = 0
            for v in val:
                if v["split"] != "val" or d not in ("全部", v["dev"]):
                    continue
                P = sorted([b for b in v["pred"].get(c) or [] if b[4] >= th[c]], key=lambda b: -b[4])
                G = v["gt"].get(c) or []
                k, mp, mg = match_boxes(P, G)
                tp, np_, ng = tp + k, np_ + len(P), ng + len(G)
                if d == "全部" and (mp or mg):
                    bad[c].append({"圖": v["stem"], "dev": v["dev"], "多認": len(mp), "漏認": len(mg)})
            pr[f"{c}／{d}"] = {"標註框": ng, "模型框": np_, "召回%": pct(tp, ng), "召回95%": wilson(tp, ng), "精確率%": pct(tp, np_), "精確率95%": wilson(tp, np_)}
    return {"引擎門檻": th, "實戰偵測": table, "各關過門檻框數": stage_cnt, "各關有框的圖": stage_img, "相鄰兩張不一致": {f"{c}／{d}": {"不一致": a, "總數": n, "%": pct(a, n)} for (c, d), (a, n) in sorted(inc.items()) if n},
            "相鄰不一致的圖對": {c: v[:40] for c, v in sorted(inc_list.items())}, "標註數": {c: dict(v) for c, v in sorted(cnt.items())}, "驗證集（對Gemini自動標註）": pr,
            "驗證集不合的圖": {c: v for c, v in sorted(bad.items())}, "這批圖和board_v3訓練集": dict(collections.Counter(f"{f['dev']}／{src(f)}" for f in fs)), "驗證集張數": dict(collections.Counter(v["dev"] for v in val if v["split"] == "val"))}


# ---------------------------------------------------------------- 抽查拼圖
def sheets(out: str, S: Dict[str, Any], X: Dict[str, Any], rep: Dict[str, Any]) -> List[str]:
    """給人看的拼圖：補牆（綠＝ONNX 認到、洋紅＝顏色補的）、hud 和舊規則不一致的格、黃光幀、可疑的地形框。"""
    from PIL import Image, ImageDraw
    d = os.path.join(out, "sheets")
    os.makedirs(d, exist_ok=True)
    for f in glob.glob(os.path.join(d, "*.jpg")):
        os.remove(f)
    path = {f["id"]: f["path"] for f in S["frames"]}
    FR = {f["id"]: f for f in X["frames"] + X["bond"]}
    rects = {"ipad": (0.3025, 0.0334, 0.6975, 1.0)}
    made = []

    def game(fid: str) -> Any:
        f = FR[fid]
        im = Image.open(path.get(fid) or os.path.join(PROJECT, fid)).convert("RGB")
        x0, y0, x1, y1 = rects.get(f["dev"], (0, 0, 1, 1))
        return im.crop((round(x0 * im.width), round(y0 * im.height), round(x1 * im.width), round(y1 * im.height)))

    def grid(name: str, cells: List[Any], cols: int) -> None:
        for i, part in enumerate(chunks(cells, cols * max(1, 2400 // max(1, max(c.height for c in cells))))) if cells else ():
            h, w = max(c.height for c in part), max(c.width for c in part)
            o = Image.new("RGB", (cols * w, math.ceil(len(part) / cols) * h), (40, 40, 40))
            for k, c in enumerate(part):
                o.paste(c, (k % cols * w, k // cols * h))
            fn = os.path.join(d, f"{name}_{i + 1}.jpg")
            o.save(fn, quality=85)
            made.append(os.path.relpath(fn, out))

    def board(fid: str, note: str, boxes: Sequence[str] = ()) -> Any:
        f, W = FR[fid], 300
        im = game(fid)
        k, full = W / 750, im.resize((W, round(im.height * W / im.width)))
        H = round(full.height * 0.80)
        im = Image.new("RGB", (W, H + 26), (0, 0, 0))
        im.paste(full.crop((0, 0, W, H)), (0, 26))
        g = ImageDraw.Draw(im)
        for s in f.get("walls") or ():
            b = {"left": (3, None), "right": (W - 4, None)}.get(s["side"])
            col = (255, 0, 255) if s.get("src") == "color" else (0, 255, 0)
            if b:
                g.line([(b[0], 26 + s["lo"] * k), (b[0], 26 + s["hi"] * k)], fill=col, width=5)
            else:
                y = 26 + {"ipad": (148, 1060), "main16pm": (277, 1132)}.get(f["dev"], (130, 985))[s["side"] == "bottom"] * k
                g.line([(s["lo"] * k, y), (s["hi"] * k, y)], fill=col, width=5)
        for c in boxes:
            for b in f["det"].get(c) or ():
                if b[4] >= rep["B3_board_v3"]["引擎門檻"][c]:
                    g.rectangle((b[0] * W, 26 + b[1] * full.height, b[2] * W, 26 + b[3] * full.height), outline=(0, 255, 255), width=2)
                    g.text((b[0] * W + 2, 26 + b[1] * full.height + 2), f"{c} {b[4]:.2f}", fill=(255, 255, 0))
        g.text((2, 1), f["id"].split("/")[-2][:4] + " " + os.path.basename(f["id"])[:-4], fill=(255, 255, 255))
        g.text((2, 13), note, fill=(255, 255, 0))
        return im

    adds = rep["B1_補牆"]["補牆清單"]
    side = {"left": "L", "right": "R", "top": "T", "bottom": "B"}
    code = {"標註對": "label-ok", "標註錯": "LABEL-WRONG", "同場別張ONNX認到": "mate", "沒有佐證": "NO-SUPPORT"}
    order = {"標註錯": 0, "沒有佐證": 1, "同場別張ONNX認到": 2, "標註對": 3}
    pick = sorted(adds, key=lambda a: (order[a["判定"]], a["stage"] != "xmas_santathese", a["圖"]))
    seen: Dict[str, str] = {}
    for a in pick:
        seen[a["圖"]] = seen.get(a["圖"], f"b{a['battle']} ") + f"+{side[a['面']]}{a['分數']:.2f} {code[a['判定']]} "
    grid("walls_added", [board(k, v) for k, v in list(seen.items())[:64]], 8)
    odd = rep["B1_補牆"]["面數不尋常（king／queen 標註過的戰都是剛好 2 面；santathese 應為 0）"]
    grid("walls_odd", [board(o["圖"], f"b{o['battle']} onnx {''.join(side[s] for s in o['ONNX'])} low {''.join(side[s] for s in o['低信心看到'])} {o['畫面']}") for o in odd[:48]], 8)

    def slot(fid: str, k: int, note: str) -> Any:
        f, im = FR[fid], game(fid)
        im = im.resize((750, round(im.height * 750 / im.width)))
        y = {"ipad": 1023, "main16pm": 1220}.get(f["dev"], 1073)
        c = im.crop((max(0, (41, 182, 322, 463)[k - 1] - 44), y - 58, (41, 182, 322, 463)[k - 1] + 102, y + 120)).resize((150, 180))
        o = Image.new("RGB", (204, 226), (0, 0, 0))
        o.paste(c, (0, 44))
        g = ImageDraw.Draw(o)
        g.text((2, 1), f["id"].split("/")[-2][:4] + " " + os.path.basename(f["id"])[:-4][-28:], fill=(255, 255, 255))
        for i, ln in enumerate(note.split("\n")):
            g.text((2, 15 + 13 * i), ln, fill=(255, 255, 0))
        return o

    rel = {"補認": "hud+ old-", "否決": "hud- old+", "hud沒把握_舊亮": "hud? old+", "hud沒把握_舊沒亮": "hud? old-", "hud說GO_舊亮": "GO old+", "hud說GO_舊沒亮": "GO old-"}
    df = rep["A1_hud與舊規則"]["不一致清單"]
    grid("hud_diff", [slot(x["圖"], x["格"], f"s{x['格']} {rel[x['關係']]} {x['hud'] or '?' + x['hud最像']} {x['p']:.2f}\npix {x['圖形分']} {x['hud資料'] if x['hud資料'] != '沒見過' else 'unseen'}") for x in df[:220]], 10)
    ok2 = [(f, k) for f in X["frames"] if f["hud"] for k in range(4) if f["hud"]["ss"][k] == "ok2"]
    step = max(1, len(ok2) // 110)
    grid("hud_ok2", [slot(f["id"], k + 1, f"s{k + 1} ok2 {f['hud']['p'][k]:.2f}") for f, k in ok2[::step]], 10)
    grid("yellow", [board(y["圖"], f"yellow {y['黃光比例']} {','.join(str(v) for v in y['hud'])} scr={y['現行分類']}") for y in rep["A2_閃屏"]["黃光幀"][:32]], 8)
    for c in ("gravity", "warp", "block", "shield", "heart", "mine"):
        cells = []
        for s, m in rep["B3_board_v3"]["各關有框的圖"].items():
            ids = m.get(c) or []
            if c == "mine" and s == "xmas_queen":
                ids = []                   # 女王關滿場都是，不抽
            cells += [board(i, f"{s[5:]} b{FR[i]['battle']}", (c,)) for i in ids[::max(1, len(ids) // 24)][:24]]
        grid(f"board_{c}", cells, 8)
    return made


def markdown(rep: Dict[str, Any]) -> str:
    def tb(rows: List[Dict[str, Any]]) -> str:
        if not rows:
            return "（沒有）\n"
        ks = list(rows[0])
        cell = lambda v: "—" if v is None else json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else str(v)
        return "|" + "|".join(ks) + "|\n|" + "---|" * len(ks) + "\n" + "".join("|" + "|".join(cell(r.get(k)) for k in ks) + "|\n" for r in rows)
    kv = lambda d, n: tb([{n: k, **v} for k, v in d.items()])
    a1, a2, b1, b2, b3 = (rep[k] for k in ("A1_hud與舊規則", "A2_閃屏", "B1_補牆", "B2_選線", "B3_board_v3"))
    base = rep["母數"]
    m = ["# 實戰截圖離線重播（工具自動產生的數字表）\n", "## 母數\n", tb(base["表"]), f"\n共 {base['總發']} 發、{base['總圖']} 張、{base['房間']} 個房間；有紀錄但圖不在：{len(base['有紀錄但圖不在'])}\n",
         "\n## A1 hud_v1 和舊規則（同意率，不是準確率）\n", kv(a1["各裝置"], "裝置"), "\n依 hud 訓練資料分：\n\n", kv(a1["依hud訓練資料"], "資料"), "\n只看出手前輪到的那一格：\n\n", kv(a1["只看出手前輪到的那一格"], "裝置"),
         "\n## A2 閃屏\n", tb(a2["黃光幀"]), "\n真實連續對：", json.dumps(a2["真實連續對（0.25～1.5 秒）_本批"], ensure_ascii=False), "；11 月：", json.dumps(a2["真實連續對_11月連續截圖"], ensure_ascii=False), "\n\n",
         tb([{k: x.get(k) for k in ("dev", "flash", "plan", "slot", "dec", "reason")} for x in a2["合成時間軸壓力"] if x.get("plan")]), "\n", kv(a2["看圖間隔"]["連續兩張截圖相隔（連線場）"], "裝置"), "\n",
         kv(a2["看圖間隔"]["出手那張圖到拉弓（含算路線；hold 後下一張至少要再隔這麼久）"], "裝置"), "\n## B1 補牆\n", tb(b1["表"]), "\n", kv(b1["逐面標註對照"], "組"), "\n## B2 選線\n", kv(b2["各裝置"], "裝置") if b2["各裝置"] else "",
         "\n能力反事實：\n\n", kv({k: {a: b for a, b in v.items() if "最多10筆" not in a} for k, v in b2["能力反事實"].items()}, "能力"), "\n## B3 board_v3\n", tb(b3["實戰偵測"]), "\n", kv(b3["驗證集（對Gemini自動標註）"], "類／裝置"), "\n", kv(b3["相鄰兩張不一致"], "類／裝置")]
    return "".join(m)


if __name__ == "__main__":
    main()
