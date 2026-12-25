"""
每天一份本機備份：帳本、設定、關卡檔、msctl、帳號清單、彈珠切換原始碼 → <專案>/backups/daily/YYYY-MM-DD.tar.gz（台灣日期），保留 30 份。

  python3 -m ms.core.backup          手動跑一次（今天已經有就跳過）

指揮艙背景執行緒：定期呼叫 run_if_due()。今天已有、剛失敗過（RETRY_S 內）、別的執行緒正在做，都馬上回來；不丟例外，失敗只寫日誌。
- 只讀來源，不碰手機。清單在 SOURCES；不跟隨 symlink（檔案、資料夾、上層資料夾都不跟）；不含截圖與模型。
- 先寫暫存檔、重新打開逐檔核對 SHA-256，全部對了才放到正式檔名；正式檔名已經有就不蓋。
- 清舊的：只刪檔名正好是 YYYY-MM-DD.tar.gz、而且裡面有這支程式記號（MANIFEST.json）的一般檔案；其他檔案都不動。
- 備份裡有帳號清單與設定：資料夾 0700、檔案 0600。和原檔在同一顆硬碟，硬碟壞掉救不了。
- 測試隔離：有設 MS_CONSOLE_DATA（指揮艙測試）又沒指定 dest 時什麼都不做，不會寫進真的 backups/。
"""
import datetime
import fnmatch
import hashlib
import io
import json
import os
import re
import stat
import sys
import tarfile
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

PROJECT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))      # games/monster-strike
ROOT = os.path.dirname(os.path.dirname(PROJECT))                                             # 05_iphone use
TW = datetime.timezone(datetime.timedelta(hours=8))
KEEP = 30
RETRY_S = 1800.0           # 失敗後隔這麼久才再試（背景執行緒每分鐘叫也不會一直重做、洗日誌）
STALE_TMP_S = 86400.0      # 自己留下的暫存檔（程式中途被關掉）放這麼久才清
MARK = "ms.core.backup"
MANIFEST = "MANIFEST.json"
NAME_RE = re.compile(r"\d{4}-\d{2}-\d{2}\.tar\.gz")
TMP_RE = re.compile(r"\.\d{4}-\d{2}-\d{2}\.tar\.gz\.\d+-\d+\.tmp")
GAME = "games/monster-strike"
# (資料夾（相對 ROOT）, 檔名樣式, 要不要往下層走)
SOURCES: Tuple[Tuple[str, Tuple[str, ...], bool], ...] = (
    (GAME, ("*_ledger.json", "*_config.json", "config.json", "orbs.json", "ranks.json"), False),
    (GAME + "/stages", ("*",), True),
    (GAME + "/teams", ("*",), True),                 # 現在沒有這個資料夾；有了就會備份
    ("msctl", ("*.py", "accounts.json", "帳號清單.csv", "rename_plan.*", "sync_pending.json", "current_account*.txt", "*.sh", "*.md"), False),
    ("msctl/src", ("*",), True),                     # C／Swift 原始碼不在 git 裡
    ("msctl/test", ("*",), True),
    ("auto-renew", ("*.sh",), False),
    ("MSSwitch/Sources", ("*",), True),
    ("MSSwitch/Resources", ("*",), True),
)
MUST = ("msctl/accounts.json", GAME + "/bond_ledger.json")       # 少了照樣備份，但日誌要寫
SKIP_NAMES = (".DS_Store", "__pycache__")
SKIP_EXT = (".png", ".jpg", ".jpeg", ".heic", ".mov", ".mp4", ".raw", ".onnx", ".pt", ".npz", ".npy", ".pyc")    # 截圖、錄影、模型
KEEP_PNG_IN = "MSSwitch/Resources/"      # App 圖示是原始碼的一部分

_lock = threading.Lock()
_failed: Dict[str, float] = {}           # 備份資料夾 → 上次失敗的時間（time.monotonic）


def _day(now: Optional[datetime.datetime]) -> str:
    """台灣日期；沒有時區的當成台灣時間。"""
    now = now or datetime.datetime.now(TW)
    return (now.astimezone(TW) if now.tzinfo else now).strftime("%Y-%m-%d")


def _no_link(root: str, rel: str) -> bool:
    """root 底下這條路徑每一層都存在、都不是 symlink。"""
    p = root
    for part in rel.split("/"):
        p = os.path.join(p, part)
        try:
            if stat.S_ISLNK(os.lstat(p).st_mode):
                return False
        except OSError:
            return False
    return True


def collect(root: str) -> List[str]:
    """要備份的檔案（相對 root，排好序）。symlink、不是一般檔案的、截圖與模型都不收。"""
    out = set()
    for base, pats, deep in SOURCES:
        top = os.path.join(root, base)
        if not _no_link(root, base) or not os.path.isdir(top):
            continue
        for d, dirs, names in os.walk(top, followlinks=False):
            dirs[:] = [x for x in dirs if deep and x not in SKIP_NAMES and not os.path.islink(os.path.join(d, x))]
            for n in names:
                rel = os.path.relpath(os.path.join(d, n), root).replace(os.sep, "/")
                if n in SKIP_NAMES or not any(fnmatch.fnmatchcase(n, p) for p in pats):
                    continue
                if n.lower().endswith(SKIP_EXT) and not (rel.startswith(KEEP_PNG_IN) and n.lower().endswith(".png")):
                    continue
                try:
                    if stat.S_ISREG(os.lstat(os.path.join(d, n)).st_mode):
                        out.add(rel)
                except FileNotFoundError:
                    pass
    return sorted(out)


def _read(root: str, rel: str) -> Tuple[bytes, os.stat_result]:
    fd = os.open(os.path.join(root, rel), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as f:
        st = os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode):
            raise OSError(f"不是一般檔案：{rel}")
        return f.read(), st


def _bad_json(rel: str, data: bytes) -> bool:
    if not rel.endswith(".json"):
        return False
    try:
        json.loads(data.decode("utf-8"))
        return False
    except ValueError:
        return True


def _add(tar: tarfile.TarFile, name: str, data: bytes, mtime: float, mode: int) -> None:
    ti = tarfile.TarInfo(name)
    ti.size, ti.mtime, ti.mode = len(data), int(mtime), mode & 0o777
    tar.addfile(ti, io.BytesIO(data))


def manifest(path: str) -> Optional[Dict[str, Any]]:
    """這份是不是這支程式做的：第一個檔是 MANIFEST.json 而且有記號才回內容，否則 None。"""
    try:
        with tarfile.open(path, "r:gz") as tar:
            ti = tar.next()
            f = tar.extractfile(ti) if ti is not None and ti.name == MANIFEST and ti.isreg() else None
            m = json.loads(f.read().decode("utf-8")) if f else None
        return m if isinstance(m, dict) and m.get("by") == MARK and isinstance(m.get("files"), dict) else None
    except Exception:
        return None


def verify(path: str) -> int:
    """整份解開核對：檔案清單、每個檔的 SHA-256 都要和 MANIFEST 一樣。回檔案數；不對就丟例外。"""
    m = manifest(path)
    if m is None:
        raise ValueError("讀不到 MANIFEST")
    got = {}
    with tarfile.open(path, "r:gz") as tar:
        for ti in tar:
            if not ti.isreg() or ti.name in got:
                raise ValueError(f"內容不對：{ti.name}")
            got[ti.name] = hashlib.sha256(tar.extractfile(ti).read()).hexdigest()      # type: ignore[union-attr]
    got.pop(MANIFEST, None)
    if got != m["files"]:
        raise ValueError("解開的內容和 MANIFEST 不一樣")
    return len(got)


def _write_log(dest: str, text: str, log: Optional[Callable[[str], Any]]) -> None:
    line = f"[{datetime.datetime.now(TW):%Y-%m-%d %H:%M:%S}] 每日備份：{text}"
    try:
        if log:
            log(line)
        else:
            with open(os.path.join(os.path.dirname(dest), "backup.log"), "a", encoding="utf-8") as f:
                f.write(line + "\n")
    except Exception:
        pass


def _prune(dest: str, keep: int, made: str, say: Callable[[str], None]) -> None:
    now = time.time()
    mine = []
    for n in sorted(os.listdir(dest), reverse=True):
        p = os.path.join(dest, n)
        try:
            st = os.lstat(p)
            if not stat.S_ISREG(st.st_mode):
                continue
            if TMP_RE.fullmatch(n) and now - st.st_mtime > STALE_TMP_S:
                os.unlink(p)
            elif NAME_RE.fullmatch(n) and datetime.datetime.strptime(n[:10], "%Y-%m-%d") and manifest(p):
                mine.append(n)
        except (OSError, ValueError):
            continue
    for n in mine[keep:]:
        if n == made:                    # 剛做好的這一份絕不刪（電腦日期曾經跑到未來時）
            continue
        try:
            os.unlink(os.path.join(dest, n))
            say(f"超過 {keep} 份，刪掉最舊的 {n}")
        except OSError as e:
            say(f"舊備份 {n} 刪不掉（{e}）")


def _make(root: str, dest: str, day: str, keep: int, say: Callable[[str], None]) -> Dict[str, Any]:
    if not os.path.isfile(os.path.join(root, "msctl", "msctl.py")):
        raise RuntimeError(f"{root} 不是專案資料夾（沒有 msctl/msctl.py）")
    os.makedirs(dest, mode=0o700, exist_ok=True)
    os.chmod(dest, 0o700)
    data: Dict[str, Tuple[bytes, os.stat_result]] = {}
    for rel in collect(root):
        try:
            data[rel] = _read(root, rel)
            if _bad_json(rel, data[rel][0]):
                time.sleep(0.3)                    # 可能剛好寫到一半：再讀一次
                data[rel] = _read(root, rel)
                if _bad_json(rel, data[rel][0]):
                    say(f"{rel} 不是完整的 JSON，照原樣備份")
        except FileNotFoundError:
            data.pop(rel, None)
            say(f"{rel} 讀之前就不見了，這份沒有它")
    if not data:
        raise RuntimeError("一個檔都沒找到")
    for rel in MUST:
        if rel not in data:
            say(f"缺 {rel}")
    final = os.path.join(dest, day + ".tar.gz")
    tmp = os.path.join(dest, f".{day}.tar.gz.{os.getpid()}-{threading.get_ident()}.tmp")
    info = {"by": MARK, "day": day, "made": datetime.datetime.now(TW).isoformat(timespec="seconds"),
            "files": {r: hashlib.sha256(b).hexdigest() for r, (b, _) in data.items()}}
    try:
        with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600), "wb") as f:
            with tarfile.open(fileobj=f, mode="w:gz", format=tarfile.PAX_FORMAT) as tar:
                _add(tar, MANIFEST, json.dumps(info, ensure_ascii=False, indent=1).encode("utf-8"), time.time(), 0o600)
                for r, (b, st) in data.items():
                    _add(tar, r, b, st.st_mtime, st.st_mode)
            f.flush()
            os.fsync(f.fileno())
        n = verify(tmp)
        try:
            os.link(tmp, final)                    # 已經有就失敗，不會蓋掉
        except FileExistsError:
            return {"ok": True, "skipped": "今天已經有了", "path": final}
        size = os.path.getsize(final)
    finally:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
    say(f"完成 {os.path.basename(final)}：{n} 個檔，{size / 1024:.0f} KB，已解開核對")
    try:
        _prune(dest, keep, os.path.basename(final), say)
    except Exception as e:                         # 備份已經做好：清舊的失敗不算失敗
        say(f"清舊備份失敗（{type(e).__name__}: {e}）")
    return {"ok": True, "path": final, "files": n, "bytes": size}


def run_if_due(now: Optional[datetime.datetime] = None, *, root: Optional[str] = None, dest: Optional[str] = None,
               keep: int = KEEP, log: Optional[Callable[[str], Any]] = None, force: bool = False) -> Dict[str, Any]:
    """今天（台灣日期）還沒有備份就做一份。絕不丟例外。
    回 {"ok", "path"…}；沒做的多 "skipped"（原因）；失敗 {"ok": False, "error"}。
    log：給了就用它寫一行（文字已含時間），沒給寫 backups/backup.log。force：不管剛失敗過（手動執行用），今天已有照樣跳過。"""
    if dest is None and os.environ.get("MS_CONSOLE_DATA"):
        return {"ok": True, "skipped": "測試環境（MS_CONSOLE_DATA），不備份"}
    root = os.path.abspath(root or ROOT)
    dest = os.path.abspath(dest or os.path.join(root, "backups", "daily"))
    try:
        day = _day(now)
        final = os.path.join(dest, day + ".tar.gz")
        if os.path.lexists(final):
            return {"ok": True, "skipped": "今天已經有了", "path": final}
        t = _failed.get(dest)
        if t is not None and not force and time.monotonic() - t < RETRY_S:
            return {"ok": True, "skipped": "剛失敗過，晚點再試"}
        if not _lock.acquire(blocking=False):
            return {"ok": True, "skipped": "正在備份"}
    except Exception as e:
        return {"ok": False, "error": f"{type(e).__name__}: {e}"}
    try:
        out = _make(root, dest, day, keep, lambda m: _write_log(dest, m, log))
        _failed.pop(dest, None)
        return out
    except Exception as e:
        _failed[dest] = time.monotonic()
        _write_log(dest, f"失敗，{RETRY_S / 60:.0f} 分鐘後再試（{type(e).__name__}: {e}）", log)
        return {"ok": False, "error": f"{type(e).__name__}: {e}"}
    finally:
        _lock.release()


def main() -> int:
    r = run_if_due(force=True)
    print(f"失敗：{r['error']}" if not r["ok"] else f"跳過：{r['skipped']} {r.get('path', '')}" if "skipped" in r
          else f"完成：{r['path']}（{r['files']} 個檔，{r['bytes'] / 1024:.0f} KB，已解開核對）")
    return 0 if r["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
