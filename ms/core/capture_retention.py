"""
.debug_captures/bond/ 的截圖保留（2026-12-15）：`Device.keep()` 每認不出一次畫面就存一張 PNG、沒有上限，12/10 一天長 2.7 GB。

規則（只動 bond/<裝置>/ 這一層、檔名是 MMDD-HHMMSS_<標籤>.png|.jpg 的檔）：
  1. 最近 RECENT_HOURS 小時內的不轉不刪（mtime 為準；指揮艙「需要你看一下」找失敗截圖、正在跑的流程都看最近的圖）。
  2. 受保護的不轉不刪：程式碼、測試、fixture 說明裡點名的 bond 檔（來源出處；只寫檔名的任何裝置同名都算），以及 ml_work/hud/manifest.jsonl 用到的
     bond 原圖（HUD 裁切的檔名是原圖像素的 sha，轉 JPG 後重跑 hud_dataset scan 會換名、對不上已花錢的 Gemini 標註）。
  3. 其餘較舊的 PNG 先轉 JPG q85（同名換副檔名、保留 mtime，內容保留；實測約剩 12%）。
  4. 全部轉完後整個 bond 目錄還超過上限，才從最舊的 JPG 刪，刪到上限以下（轉不了的 PNG 留著、記錯，不刪）；
     轉檔還沒轉完、開頭試壓一張小圖就失敗（PIL 壞了）、或這輪新試的檔失敗 ≥5 張且超過兩成的那一輪不刪。
     轉失敗的檔記在 .retention_failed.json（路徑＋大小＋mtime）：之後不佔每輪名額、不算比例、不刪，一天後再試一次。
  保護清單讀不到（HUD 清單不在／空的／有寫到一半的行、資料夾讀不到）就整輪不做，指揮艙「清理暫存」也拒絕執行。
不碰：now.png、fast.png、gauge.png、*_zoom.png、<裝置>/gauge/（ms/battle/gauge.py 自己留最新 200 張）、其他檔名。

上限 DEFAULT_CAP_MB＝2000（MS_BOND_CAP_MB 可改）：最近 6 小時在 12/10 那種量約 675 MB PNG＋受保護約 0.8 GB，
剩下約 0.5 GB 給轉好的 JPG（12/10 的量一天約 0.33 GB JPG），尖峰也能留 1～2 天、平常一週以上的歷史。

執行期（`kick(root)`，Device.keep() 呼叫；環境有 MS_SHOTS_DIR／MS_LOCK_DIR＝測試隔離時，真的 bond 目錄一律不清）：記憶體裡的時間＋目錄裡 .retention.stamp 的 mtime 兩道節流（每 INTERVAL_S 秒最多一次），
真的要清才開背景 daemon 執行緒；同時多個 farm 程序用 .retention.lock（fcntl.flock 非阻塞）互斥，拿不到就跳過。
每輪最多轉 MAX_CONVERT_BG 張。任何錯誤只寫 .retention.log／logging，不外拋。MS_CAPTURE_RETENTION=off 整個關掉。

指令列（一次處理現有的量）：
  python3 -m ms.core.capture_retention --dry-run           只列出會轉幾張、刪幾張、估計省多少（不寫任何檔）
  python3 -m ms.core.capture_retention --apply             真的做（不限張數；有鎖）
  選項：--root DIR  --cap-mb N  --recent-hours H  --max-convert N  --sample N（dry-run 實際壓幾張 JPG 估比例）
"""
import argparse
import io
import json
import logging
import os
import re
import sys
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

if __package__ in (None, ""):                       # python3 ms/core/capture_retention.py 也能跑
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from ms import ROOT as REPO

DEFAULT_ROOT = os.path.join(REPO, ".debug_captures", "bond")
DEFAULT_CAP_MB = 2000
RECENT_HOURS = 6.0
INTERVAL_S = 600            # 背景清理每台機器最多每 10 分鐘一次
MAX_CONVERT_BG = 150        # 背景一輪最多轉幾張（一張約 15 ms CPU，150 張 ≈ 2～3 秒）
BG_YIELD_S = 0.02           # 背景每轉一張讓一下，別跟點擊搶 CPU
JPEG_Q = 85
EST_RATIO = 0.125           # dry-run 沒抽樣時的 JPG／PNG 大小比（2026-12-15 量 60 張 bond 圖：0.124）

NAME_RE = re.compile(r"^(\d{4}-\d{6}_.+)\.(png|jpg)$")
REF_RE = re.compile(r"debug_captures/bond/([A-Za-z0-9_]+)/(\d{4}-\d{6}_[A-Za-z0-9_\[\]]+)")
# 沒有路徑前綴的檔名（fixture README 常寫「`1211-020757_coop_team.png`」）：不知道是哪台，任何裝置同 stem 都保護
BARE_RE = re.compile(r"(?<![\w/\-])(\d{4}-\d{6}_[A-Za-z0-9_\[\]]+)\.(?:png|jpg)")
ANY_DEV = "*"
LOCK_NAME, STAMP_NAME, LOG_NAME = ".retention.lock", ".retention.stamp", ".retention.log"
TMP_PREFIX, TMP_SUFFIX = ".retention-", ".tmp"
LOG_MAX = 512 * 1024

# 找「誰點名了哪張 bond 圖」要掃的地方：程式碼／測試／fixture 說明與 vision.json／docs，加上 HUD 資料集清單
SCAN_EXTS = (".py", ".md", ".json", ".txt")
SCAN_SKIP_DIRS = {".debug_captures", "ml_work", "recordings", "assets", "__pycache__", "node_modules", "legacy"}
# 一定要讀得到、而且要讀出 bond 引用的清單（不在、空的、有截斷的 JSON 行 → 丟例外，整輪不做）
REQUIRED_REF_FILES = (os.path.join("ml_work", "hud", "manifest.jsonl"),)
MAX_ERR_RATIO = 0.2         # 這輪轉檔失敗 ≥ MIN_ERR_HOLD 張而且超過兩成（例如 PIL 不見）就這輪不刪
MIN_ERR_HOLD = 5            # 只算「這輪新試」的檔：只剩一兩張壞檔時比例會是 100%，不能因此讓上限永久失效
FAILED_NAME = ".retention_failed.json"   # 轉失敗過的檔（相對路徑 → 大小、mtime_ns、時間、錯誤）：不佔名額、不算比例、不刪
FAIL_RETRY_S = 24 * 3600    # 記下來的失敗檔一天後再試一次（排在新檔後面）；檔案大小或 mtime 變了馬上重試

log = logging.getLogger("ms.capture_retention")

Key = Tuple[str, str]       # (裝置資料夾, MMDD-HHMMSS_<標籤>)


# ============================================================================ 受保護清單
_ref_cache: Dict[str, Tuple[float, int, Set[Key]]] = {}


def _refs_in(path: str) -> Set[Key]:
    st = os.stat(path)
    hit = _ref_cache.get(path)
    if hit and hit[0] == st.st_mtime and hit[1] == st.st_size:
        return hit[2]
    with open(path, encoding="utf-8", errors="ignore") as f:
        s = f.read()
    refs = {(m.group(1), m.group(2)) for m in REF_RE.finditer(s)} if "debug_captures/bond/" in s else set()
    refs |= {(ANY_DEV, m.group(1)) for m in BARE_RE.finditer(s)}
    _ref_cache[path] = (st.st_mtime, st.st_size, refs)
    return refs


def _required_refs(path: str) -> Set[Key]:
    """必讀清單（jsonl）：不在、有一行不是完整 JSON（寫到一半被讀）、讀不出任何 bond 引用 → 丟例外。"""
    st = os.stat(path)                                   # 不在 → FileNotFoundError
    hit = _ref_cache.get(path)
    if hit and hit[0] == st.st_mtime and hit[1] == st.st_size and hit[2]:
        return hit[2]
    with open(path, encoding="utf-8") as f:
        text = f.read()
    for i, line in enumerate(text.splitlines(), 1):
        if line.strip():
            try:
                json.loads(line)
            except ValueError as e:
                raise ValueError(f"{path} 第 {i} 行不是完整的 JSON（寫到一半？）：{e}") from e
    refs = {(m.group(1), m.group(2)) for m in REF_RE.finditer(text)}
    if not refs:
        raise ValueError(f"{path} 讀不出任何 bond 截圖引用")
    _ref_cache[path] = (st.st_mtime, st.st_size, refs)
    return refs


def _raise(e: OSError) -> None:
    raise e


def protected_keys(repo: str = REPO) -> Set[Key]:
    """repo 裡（程式碼、測試、fixtures、docs、HUD 清單）點名的 bond 圖。讀不到某個檔／資料夾、HUD 清單不在或壞了就丟例外
    （呼叫端整輪不做，寧可不清）。回 (裝置, stem)；只寫檔名沒寫路徑的是 (ANY_DEV, stem)。"""
    out: Set[Key] = set()
    for dp, dn, fn in os.walk(repo, onerror=_raise):
        dn[:] = [d for d in dn if d not in SCAN_SKIP_DIRS and not d.startswith(".")]
        for f in fn:
            if f.endswith(SCAN_EXTS):
                try:
                    out |= _refs_in(os.path.join(dp, f))
                except FileNotFoundError:
                    continue            # 掃描中被刪掉的檔
    for rel in REQUIRED_REF_FILES:
        out |= _required_refs(os.path.join(repo, rel))
    return out


def is_protected(dev: str, fname: str, keys: Set[Key]) -> bool:
    """bond/<dev>/<fname> 在不在受保護清單（protected_keys 的結果）：png、jpg 同一個 stem 都算。指揮艙清理暫存也用這個。"""
    m = NAME_RE.match(fname)
    return bool(m) and ((dev, m.group(1)) in keys or (ANY_DEV, m.group(1)) in keys)


# ============================================================================ 掃描與計畫
def scan(root: str) -> Tuple[int, List[Dict[str, Any]]]:
    """(整個目錄的位元組, 候選檔)。候選＝root/<裝置>/ 這一層、檔名合 NAME_RE 的檔。"""
    total = 0
    cands: List[Dict[str, Any]] = []
    for dp, dn, fn in os.walk(root):
        depth = os.path.relpath(dp, root).count(os.sep) + (0 if dp == root else 1)
        for f in fn:
            p = os.path.join(dp, f)
            try:
                st = os.stat(p)
            except OSError:
                continue
            total += st.st_size
            m = NAME_RE.match(f) if depth == 1 else None
            if m:
                cands.append({"path": p, "dev": os.path.basename(dp), "stem": m.group(1), "ext": m.group(2),
                              "size": st.st_size, "mtime": st.st_mtime, "mtime_ns": st.st_mtime_ns})
    return total, cands


def classify(cands: List[Dict[str, Any]], now: float, recent_s: float, protected: Set[Key]) -> Dict[str, List[Dict[str, Any]]]:
    """recent／protected／convert（舊 PNG）／old_jpg（舊 JPG，只能被刪）／dup_jpg（同 stem 還有 PNG 的 JPG＝上次轉到一半，
    PNG 轉好會蓋掉它，不另外轉也不另外刪）。convert、old_jpg 都照 mtime 由舊到新。"""
    out: Dict[str, List[Dict[str, Any]]] = {"recent": [], "protected": [], "convert": [], "old_jpg": [], "dup_jpg": []}
    pngs = {(c["dev"], c["stem"]) for c in cands if c["ext"] == "png"}
    for c in cands:
        if c["ext"] == "jpg" and (c["dev"], c["stem"]) in pngs:
            out["dup_jpg"].append(c)
        elif is_protected(c["dev"], os.path.basename(c["path"]), protected):
            out["protected"].append(c)
        elif c["mtime"] >= now - recent_s:
            out["recent"].append(c)
        elif c["ext"] == "png":
            out["convert"].append(c)
        else:
            out["old_jpg"].append(c)
    for k in ("convert", "old_jpg"):
        out[k].sort(key=lambda c: (c["mtime"], c["path"]))
    return out


def plan_deletes(total: int, cap: int, deletable: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """從最舊的刪到 total ≤ cap。deletable 已照 mtime 排好（size 用轉檔後的實際／估計大小）。"""
    out = []
    for c in sorted(deletable, key=lambda c: (c["mtime"], c["path"])):
        if total <= cap:
            break
        out.append(c)
        total -= c["size"]
    return out


# ============================================================================ 轉檔
def _encode_jpg(src: str) -> bytes:
    from PIL import Image
    with Image.open(src) as im:
        buf = io.BytesIO()
        im.convert("RGB").save(buf, "JPEG", quality=JPEG_Q)
    return buf.getvalue()


def convert_one(c: Dict[str, Any]) -> int:
    """PNG → 同名 .jpg（q85）。先寫暫存檔、驗證、補回原 mtime、換上，最後才刪 PNG。回 JPG 的位元組。
    PNG 在這段時間被改過（大小或 mtime 變了）就放棄、不刪 PNG。"""
    from PIL import Image
    src = c["path"]
    d = os.path.dirname(src)
    dst = os.path.join(d, c["stem"] + ".jpg")
    tmp = os.path.join(d, f"{TMP_PREFIX}{c['stem']}.jpg{TMP_SUFFIX}")
    st = os.stat(src)
    data = _encode_jpg(src)
    try:
        with open(tmp, "wb") as f:
            f.write(data)
        with Image.open(tmp) as chk:
            chk.verify()
        os.utime(tmp, ns=(st.st_atime_ns, st.st_mtime_ns))
        st2 = os.stat(src)
        if (st2.st_size, st2.st_mtime_ns) != (st.st_size, st.st_mtime_ns):
            raise RuntimeError(f"轉檔中原圖變了：{src}")
        os.replace(tmp, dst)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    os.remove(src)
    return len(data)


def _probe_pil() -> Optional[str]:
    """開頭先在記憶體裡壓一張 8x8 JPG：PIL 整個壞了（不見、編碼器壞）回錯誤字串；好的回 None。"""
    try:
        from PIL import Image
        buf = io.BytesIO()
        Image.new("RGB", (8, 8), (10, 20, 30)).save(buf, "JPEG", quality=JPEG_Q)
        with Image.open(io.BytesIO(buf.getvalue())) as chk:
            chk.verify()
        return None
    except Exception as e:  # noqa: BLE001
        return repr(e)


def _load_failed(root: str) -> Dict[str, Dict[str, Any]]:
    """之前轉失敗過的檔。讀不到／壞掉當成空的（頂多多重試一次）。"""
    try:
        with open(os.path.join(root, FAILED_NAME), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_failed(root: str, d: Dict[str, Dict[str, Any]]) -> None:
    p = os.path.join(root, FAILED_NAME)
    if not d:
        if os.path.exists(p):
            os.remove(p)
        return
    with open(p + ".tmp", "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=0)
    os.replace(p + ".tmp", p)


def split_known_failed(convert: List[Dict[str, Any]], failed: Dict[str, Dict[str, Any]], root: str,
                       now: float) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
    """(新檔, 到期重試, 已知失敗)。已知失敗＝記錄裡同一路徑、同大小、同 mtime_ns，而且記下來不到 FAIL_RETRY_S。"""
    fresh, retry, known = [], [], []
    for c in convert:
        e = failed.get(os.path.relpath(c["path"], root))
        if e and e.get("size") == c["size"] and e.get("mtime_ns") == c["mtime_ns"]:
            (known if now - float(e.get("t", 0)) < FAIL_RETRY_S else retry).append(c)
        else:
            fresh.append(c)
    return fresh, retry, known


def _clean_tmp(root: str) -> int:
    """上一輪被中斷留下的暫存檔（拿著鎖時才叫，所以不會是別人正在寫的）。"""
    n = 0
    for dp, _, fn in os.walk(root):
        for f in fn:
            if f.startswith(TMP_PREFIX) and f.endswith(TMP_SUFFIX):
                try:
                    os.remove(os.path.join(dp, f))
                    n += 1
                except OSError:
                    pass
    return n


# ============================================================================ 鎖與日誌
class _Lock:
    """跨程序互斥：root/.retention.lock 的 fcntl.flock 非阻塞；拿不到 acquired=False。"""

    def __init__(self, root: str) -> None:
        self.path = os.path.join(root, LOCK_NAME)
        self.fd: Optional[int] = None
        self.acquired = False

    def __enter__(self) -> "_Lock":
        import fcntl
        self.fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o644)
        try:
            fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.acquired = True
        except OSError:
            self.acquired = False
        return self

    def __exit__(self, *exc: Any) -> None:
        if self.fd is not None:
            if self.acquired:
                import fcntl
                try:
                    fcntl.flock(self.fd, fcntl.LOCK_UN)
                except OSError:
                    pass
            os.close(self.fd)
            self.fd = None


def _write_log(root: str, msg: str) -> None:
    """root/.retention.log 加一行（超過 LOG_MAX 就只留後半）。本身也不外拋。"""
    try:
        log.info(msg)
        p = os.path.join(root, LOG_NAME)
        line = f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] [{os.getpid()}] {msg}\n"
        if os.path.exists(p) and os.path.getsize(p) > LOG_MAX:
            with open(p, "rb") as f:
                f.seek(-LOG_MAX // 2, os.SEEK_END)
                tail = f.read()
            with open(p, "wb") as f:
                f.write(tail[tail.find(b"\n") + 1:])
        with open(p, "a", encoding="utf-8") as f:
            f.write(line)
    except Exception:  # noqa: BLE001
        pass


# ============================================================================ 一輪清理
def sweep(root: str = DEFAULT_ROOT, *, cap_mb: float = DEFAULT_CAP_MB, recent_hours: float = RECENT_HOURS,
          max_convert: Optional[int] = None, protected: Optional[Set[Key]] = None, now: Optional[float] = None,
          yield_s: float = 0.0, repo: str = REPO) -> Dict[str, Any]:
    """真的清一輪（要拿到鎖）。回摘要 dict；拿不到鎖回 {"skipped": "locked"}。單檔錯誤記下來、繼續下一張。
    protected＝None 時現場掃 repo；掃失敗就丟例外（整輪不做，呼叫端記日誌）。"""
    if not os.path.isdir(root):
        return {"skipped": "no_dir"}
    with _Lock(root) as lk:
        if not lk.acquired:
            return {"skipped": "locked"}
        if protected is None:
            protected = protected_keys(repo)
        now = time.time() if now is None else now
        cap = int(cap_mb * 1024 * 1024)
        res: Dict[str, Any] = {"tmp_cleaned": _clean_tmp(root), "converted": 0, "convert_saved": 0, "deleted": 0,
                               "deleted_bytes": 0, "errors": [], "backlog": 0}
        total, cands = scan(root)
        res["total_before"] = total
        cl = classify(cands, now, recent_hours * 3600, protected)
        dup = {(c["dev"], c["stem"]): c["size"] for c in cl["dup_jpg"]}
        failed = _load_failed(root)
        fresh, retry, known = split_known_failed(cl["convert"], failed, root, now)
        queue = fresh + retry                # 已知轉不了的不佔名額、不算失敗比例、不刪（記在 FAILED_NAME，等人處理）
        res["known_failed"] = len(known)
        probe_err = _probe_pil() if queue else None
        if probe_err:                        # PIL 整個壞了：一張都不試（也不把好檔記成失敗）、這輪不刪
            todo: List[Dict[str, Any]] = []
            res["errors"].append(f"PIL 試壓失敗，這輪不轉不刪：{probe_err}")
        else:
            todo = queue if max_convert is None else queue[:max(0, max_convert)]
        done: List[Dict[str, Any]] = []      # 轉好的 JPG（轉失敗的 PNG 不拿來刪：留著、記錯，等人看）
        for c in todo:
            rel = os.path.relpath(c["path"], root)
            try:
                new = convert_one(c)
                res["converted"] += 1
                res["convert_saved"] += c["size"] - new
                total -= c["size"] - new + dup.get((c["dev"], c["stem"]), 0)     # 上次留下的同名 JPG 被蓋掉
                done.append(dict(c, ext="jpg", size=new, path=os.path.join(os.path.dirname(c["path"]), c["stem"] + ".jpg")))
                failed.pop(rel, None)
            except Exception as e:  # noqa: BLE001
                res["errors"].append(f"轉檔 {c['path']}: {e!r}")
                failed[rel] = {"size": c["size"], "mtime_ns": c["mtime_ns"], "t": now, "err": repr(e)[:200]}
            if yield_s:
                time.sleep(yield_s)
        still = {os.path.relpath(c["path"], root) for c in cl["convert"]}
        try:                                 # 檔案不在了（被刪、轉好了）的紀錄拿掉
            _save_failed(root, {k: v for k, v in failed.items() if k in still})
        except Exception as e:  # noqa: BLE001
            res["errors"].append(f"寫 {FAILED_NAME}: {e!r}")
        res["backlog"] = len(queue) - len(todo)
        res["convert_failed"] = len(todo) - res["converted"]          # 只算這輪新試的
        res["error_ratio"] = res["convert_failed"] / len(todo) if todo else 0.0
        res["delete_held"] = bool(probe_err) or (res["convert_failed"] >= MIN_ERR_HOLD and res["error_ratio"] > MAX_ERR_RATIO)
        # 先轉後刪：還有沒輪到的舊 PNG、PIL 試壓失敗、或這輪新試的檔大量失敗就這輪不刪
        if total > cap and res["backlog"] == 0 and not res["delete_held"]:
            for c in plan_deletes(total, cap, cl["old_jpg"] + done):
                try:
                    os.remove(c["path"])
                    res["deleted"] += 1
                    res["deleted_bytes"] += c["size"]
                    total -= c["size"]
                except Exception as e:  # noqa: BLE001
                    res["errors"].append(f"刪除 {c['path']}: {e!r}")
        res["total_after"] = total
        res["over_cap"] = total > cap
        return res


def dry_run(root: str = DEFAULT_ROOT, *, cap_mb: float = DEFAULT_CAP_MB, recent_hours: float = RECENT_HOURS,
            protected: Optional[Set[Key]] = None, now: Optional[float] = None, sample: int = 0,
            repo: str = REPO) -> Dict[str, Any]:
    """不寫任何檔：會轉幾張、刪幾張、估計省多少。sample>0 時實際在記憶體裡壓幾張 JPG 估比例。"""
    now = time.time() if now is None else now
    if protected is None:
        protected = protected_keys(repo)
    cap = int(cap_mb * 1024 * 1024)
    total, cands = scan(root)
    cl = classify(cands, now, recent_hours * 3600, protected)
    fresh, retry, known = split_known_failed(cl["convert"], _load_failed(root), root, now)
    cl["convert"] = fresh + retry            # 已知轉不了的不會轉也不會刪
    ratio = EST_RATIO
    if sample and cl["convert"]:
        step = max(1, len(cl["convert"]) // sample)
        picks = cl["convert"][::step][:sample]
        src = sum(c["size"] for c in picks)
        out = sum(len(_encode_jpg(c["path"])) for c in picks)
        ratio = out / src if src else ratio
    conv_bytes = sum(c["size"] for c in cl["convert"])
    est = [dict(c, size=int(c["size"] * ratio)) for c in cl["convert"]]
    conv_keys = {(c["dev"], c["stem"]) for c in cl["convert"]}
    dup_bytes = sum(c["size"] for c in cl["dup_jpg"] if (c["dev"], c["stem"]) in conv_keys)
    after_conv = total - conv_bytes - dup_bytes + sum(c["size"] for c in est)
    dels = plan_deletes(after_conv, cap, cl["old_jpg"] + est) if after_conv > cap else []
    after = after_conv - sum(c["size"] for c in dels)
    mb = lambda b: round(b / 1024 / 1024, 1)
    return {"root": root, "cap_mb": cap_mb, "recent_hours": recent_hours, "ratio": round(ratio, 4),
            "total_mb": mb(total), "files": len(cands),
            "recent": len(cl["recent"]), "recent_mb": mb(sum(c["size"] for c in cl["recent"])),
            "protected": len(cl["protected"]), "protected_mb": mb(sum(c["size"] for c in cl["protected"])),
            "protected_keys": len(protected),
            "convert": len(cl["convert"]), "convert_mb": mb(conv_bytes), "convert_est_jpg_mb": mb(sum(c["size"] for c in est)),
            "old_jpg": len(cl["old_jpg"]), "after_convert_mb": mb(after_conv), "known_failed": len(known),
            "delete": len(dels), "delete_mb": mb(sum(c["size"] for c in dels)), "after_mb": mb(after),
            "saved_mb": mb(total - after), "over_cap_after": after > cap,
            "oldest_convert": time.strftime("%Y-%m-%d %H:%M", time.localtime(cl["convert"][0]["mtime"])) if cl["convert"] else "",
            "newest_convert": time.strftime("%Y-%m-%d %H:%M", time.localtime(cl["convert"][-1]["mtime"])) if cl["convert"] else ""}


# ============================================================================ 執行期入口
_kick_lock = threading.Lock()
_last_kick: Dict[str, float] = {}


def _enabled() -> bool:
    return os.environ.get("MS_CAPTURE_RETENTION", "").strip().lower() not in ("0", "off", "no", "false")


def _isolated_test_on_real_dir(root: str) -> bool:
    """測試／評估（check_nav 等會設 MS_SHOTS_DIR／MS_LOCK_DIR，正式 farm 不設）不准在真的 bond 目錄開清理。"""
    if not (os.environ.get("MS_SHOTS_DIR") or os.environ.get("MS_LOCK_DIR")):
        return False
    try:
        return os.path.realpath(root) == os.path.realpath(DEFAULT_ROOT)
    except Exception:  # noqa: BLE001
        return True


def _cap_mb() -> float:
    try:
        return float(os.environ.get("MS_BOND_CAP_MB") or DEFAULT_CAP_MB)
    except ValueError:
        return DEFAULT_CAP_MB


def _background(root: str) -> None:
    try:
        try:
            with open(os.path.join(root, STAMP_NAME), "a"):
                pass
            os.utime(os.path.join(root, STAMP_NAME))      # 先蓋章：別的程序這 10 分鐘內就不開執行緒
        except OSError:
            pass
        res = sweep(root, cap_mb=_cap_mb(), max_convert=MAX_CONVERT_BG, yield_s=BG_YIELD_S)
        if res.get("skipped"):
            return
        if res["converted"] or res["deleted"] or res["errors"] or res["over_cap"] or res["tmp_cleaned"] or res["known_failed"]:
            _write_log(root, f"轉 JPG {res['converted']} 張（省 {res['convert_saved'] // 1048576} MB）、刪 {res['deleted']} 張"
                             f"（{res['deleted_bytes'] // 1048576} MB）、還沒轉 {res['backlog']} 張、"
                             f"目錄 {res['total_before'] // 1048576}→{res['total_after'] // 1048576} MB"
                             + ("、仍超過上限（最近／受保護的就超過）" if res["over_cap"] else "")
                             + ("、轉檔失敗太多／PIL 壞了這輪不刪" if res["delete_held"] else "")
                             + (f"、轉不了待人處理 {res['known_failed']} 張（見 {FAILED_NAME}）" if res["known_failed"] else "")
                             + (f"、錯誤 {len(res['errors'])}：{res['errors'][:3]}" if res["errors"] else ""))
    except Exception as e:  # noqa: BLE001
        _write_log(root, f"清理失敗（這輪不做）：{e!r}")


def kick(root: str, interval_s: float = INTERVAL_S) -> Optional[threading.Thread]:
    """Device.keep() 每存一張就叫一次。O(1)：節流沒過就直接回 None；過了開背景執行緒回傳它。絕不外拋。"""
    try:
        if not _enabled() or not root or _isolated_test_on_real_dir(root):
            return None
        now = time.time()
        with _kick_lock:
            if now - _last_kick.get(root, 0.0) < interval_s:
                return None
            _last_kick[root] = now
        try:
            if now - os.path.getmtime(os.path.join(root, STAMP_NAME)) < interval_s:
                return None
        except OSError:
            pass
        th = threading.Thread(target=_background, args=(root,), name="capture-retention", daemon=True)
        th.start()
        return th
    except Exception as e:  # noqa: BLE001
        try:
            log.warning("capture_retention.kick 失敗：%r", e)
        except Exception:  # noqa: BLE001
            pass
        return None


# ============================================================================ 指令列
def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="bond 截圖保留：舊 PNG 轉 JPG、超過上限刪最舊")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--dry-run", action="store_true", help="只列出會做什麼，不寫任何檔")
    g.add_argument("--apply", action="store_true", help="真的轉檔／刪除（要拿到鎖）")
    ap.add_argument("--root", default=DEFAULT_ROOT)
    ap.add_argument("--cap-mb", type=float, default=_cap_mb())
    ap.add_argument("--recent-hours", type=float, default=RECENT_HOURS)
    ap.add_argument("--max-convert", type=int, default=None, help="--apply 最多轉幾張（預設不限）")
    ap.add_argument("--sample", type=int, default=40, help="--dry-run 實際壓幾張 JPG 估比例（0＝用固定比例）")
    a = ap.parse_args(argv)
    if not os.path.isdir(a.root):
        print(f"找不到 {a.root}")
        return 2
    try:
        protected = protected_keys()
    except Exception as e:  # noqa: BLE001
        print(f"讀不到受保護清單，什麼都不做：{e!r}")
        return 2
    if a.dry_run:
        r = dry_run(a.root, cap_mb=a.cap_mb, recent_hours=a.recent_hours, sample=a.sample, protected=protected)
        print(f"目錄 {r['root']}：{r['files']} 張候選、整個 {r['total_mb']} MB（上限 {r['cap_mb']} MB）")
        print(f"  最近 {r['recent_hours']} 小時內（不動）：{r['recent']} 張 {r['recent_mb']} MB")
        print(f"  受保護（不動；repo 點名 {r['protected_keys']} 個）：{r['protected']} 張 {r['protected_mb']} MB")
        print(f"  要轉 JPG：{r['convert']} 張 {r['convert_mb']} MB → 估 {r['convert_est_jpg_mb']} MB（比例 {r['ratio']}；"
              f"{r['oldest_convert']} ～ {r['newest_convert']}）")
        print(f"  已是 JPG 的舊檔：{r['old_jpg']} 張；轉完估 {r['after_convert_mb']} MB；之前轉失敗、先不動：{r['known_failed']} 張")
        print(f"  要刪：{r['delete']} 張 {r['delete_mb']} MB；最後估 {r['after_mb']} MB，省 {r['saved_mb']} MB"
              + ("（仍超過上限）" if r["over_cap_after"] else ""))
        return 0
    res = sweep(a.root, cap_mb=a.cap_mb, recent_hours=a.recent_hours, max_convert=a.max_convert)   # 拿到鎖後再掃一次保護清單
    if res.get("skipped"):
        print(f"沒做：{res['skipped']}（另一個程序正在清？）")
        return 1
    msg = (f"轉 JPG {res['converted']} 張（省 {res['convert_saved'] / 1048576:.1f} MB）、刪 {res['deleted']} 張"
           f"（{res['deleted_bytes'] / 1048576:.1f} MB）、還沒轉 {res['backlog']} 張、"
           f"目錄 {res['total_before'] / 1048576:.1f} → {res['total_after'] / 1048576:.1f} MB"
           + ("；轉檔失敗太多／PIL 壞了，這輪沒刪" if res["delete_held"] else "")
           + (f"；轉不了待人處理 {res['known_failed']} 張（見 {FAILED_NAME}）" if res["known_failed"] else ""))
    print(msg)
    for e in res["errors"][:20]:
        print("  錯誤", e)
    _write_log(a.root, "[指令列] " + msg)
    return 1 if res["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
