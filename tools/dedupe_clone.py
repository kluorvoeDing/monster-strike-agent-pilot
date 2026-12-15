#!/usr/bin/env python3
"""用 APFS 複本（clone）去除資料夾內內容相同的重複檔。

用法: python3 tools/dedupe_clone.py <資料夾> [--apply] --manifest-dir <目錄> [--min-size 65536]

- 只處理一般檔（跳過符號連結、0 位元組、小於 64 KB）。
- 每組正本 = 相對路徑排序第一個；其他檔以 `cp -c -p` 做成暫存複本，
  驗 sha256、`touch -r` 對齊修改時間後 `mv` 蓋回原路徑。任一步失敗就保留原檔。
- 不加 --apply 只列出預估；加 --apply 會在前後各寫一份 manifest 並自動比對。
- 不用硬連結；不刪檔、不改內容、不改檔名。
"""
import argparse
import hashlib
import json
import os
import stat
import subprocess
import sys
from collections import defaultdict

MIN_SIZE_DEFAULT = 64 * 1024


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(1 << 20)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def walk_regular(root):
    """回傳 [(relpath, abspath)]，僅一般檔，不跟隨符號連結。"""
    out = []
    for dp, dns, fns in os.walk(root, followlinks=False):
        dns.sort()
        for fn in sorted(fns):
            ap = os.path.join(dp, fn)
            try:
                st = os.lstat(ap)
            except OSError:
                continue
            if not stat.S_ISREG(st.st_mode):
                continue
            out.append((os.path.relpath(ap, root), ap))
    out.sort()
    return out


def build_manifest(root, files):
    rows = []
    for rel, ap in files:
        st = os.lstat(ap)
        rows.append({
            "path": rel,
            "size": st.st_size,
            "sha256": sha256_of(ap),
            "mtime_ns": st.st_mtime_ns,
            "mode": stat.S_IMODE(st.st_mode),
            "ino": st.st_ino,
        })
    return rows


def write_manifest(rows, path):
    with open(path, "w") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n")


def compare_manifests(a, b):
    """比對（忽略 ino）。回傳差異列表。"""
    def key(rows):
        return {r["path"]: (r["size"], r["sha256"], r["mtime_ns"], r["mode"]) for r in rows}
    ka, kb = key(a), key(b)
    diffs = []
    for p in sorted(set(ka) | set(kb)):
        if ka.get(p) != kb.get(p):
            diffs.append((p, ka.get(p), kb.get(p)))
    return diffs


def plan_groups(rows, min_size):
    by_size = defaultdict(list)
    for r in rows:
        if r["size"] >= min_size:
            by_size[r["size"]].append(r)
    groups = []
    for size, rs in by_size.items():
        if len(rs) < 2:
            continue
        by_hash = defaultdict(list)
        for r in rs:
            by_hash[r["sha256"]].append(r)
        for h, g in by_hash.items():
            if len(g) < 2:
                continue
            g.sort(key=lambda r: r["path"])
            canon = g[0]
            # 已是同一 inode（硬連結）的不處理
            dups = [r for r in g[1:] if r["ino"] != canon["ino"]]
            if dups:
                groups.append((canon, dups))
    groups.sort(key=lambda t: t[0]["path"])
    return groups


def replace_with_clone(root, canon, dup, tag):
    """成功回傳 None，失敗回傳錯誤字串（原檔保留）。"""
    src = os.path.join(root, canon["path"])
    dst = os.path.join(root, dup["path"])
    tmp = os.path.join(os.path.dirname(dst), f".dedupe_tmp_{os.getpid()}_{tag}")
    try:
        st0 = os.lstat(dst)
        if not stat.S_ISREG(st0.st_mode):
            return "目標不是一般檔"
        if st0.st_size != dup["size"] or st0.st_mtime_ns != dup["mtime_ns"] or st0.st_ino != dup["ino"]:
            return "原檔自上次掃描後有變動，略過"
        sc = os.lstat(src)
        if sc.st_size != canon["size"] or sc.st_mtime_ns != canon["mtime_ns"] or not stat.S_ISREG(sc.st_mode):
            return "正本自上次掃描後有變動，略過"
        r = subprocess.run(["cp", "-c", "-p", src, tmp], capture_output=True, text=True)
        if r.returncode != 0:
            return f"cp -c 失敗: {r.stderr.strip()}"
        if sha256_of(tmp) != dup["sha256"]:
            return "暫存複本 sha256 與原檔不符"
        r = subprocess.run(["touch", "-r", dst, tmp], capture_output=True, text=True)
        if r.returncode != 0:
            return f"touch -r 失敗: {r.stderr.strip()}"
        try:
            os.chmod(tmp, stat.S_IMODE(st0.st_mode))
        except OSError as e:
            return f"chmod 失敗: {e}"
        # 最後再確認原檔未變動
        st1 = os.lstat(dst)
        if st1.st_mtime_ns != st0.st_mtime_ns or st1.st_size != st0.st_size or st1.st_ino != st0.st_ino:
            return "替換前原檔被改動，略過"
        os.replace(tmp, dst)
        tmp = None
        return None
    except Exception as e:  # noqa: BLE001
        return f"例外: {e!r}"
    finally:
        if tmp and os.path.lexists(tmp):
            try:
                os.unlink(tmp)
            except OSError:
                pass


def main():
    ap = argparse.ArgumentParser(description="用 APFS clone 去除重複檔")
    ap.add_argument("folder")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--manifest-dir", required=True)
    ap.add_argument("--min-size", type=int, default=MIN_SIZE_DEFAULT)
    ap.add_argument("--max-errors", type=int, default=10)
    args = ap.parse_args()

    root = os.path.abspath(args.folder)
    os.makedirs(args.manifest_dir, exist_ok=True)
    files = walk_regular(root)
    print(f"掃描 {len(files)} 個一般檔，計算 sha256 …", flush=True)
    before = build_manifest(root, files)
    write_manifest(before, os.path.join(args.manifest_dir, "before.jsonl"))

    groups = plan_groups(before, args.min_size)
    n_files = sum(len(d) for _, d in groups)
    est = sum(r["size"] for _, d in groups for r in d)
    print(f"重複組數 {len(groups)}，可替換檔數 {n_files}，預估省 {est/1024/1024:.1f} MiB ({est/1024:.0f} KB)")
    with open(os.path.join(args.manifest_dir, "plan.json"), "w") as f:
        json.dump({"groups": len(groups), "files": n_files, "est_bytes": est,
                   "items": [{"canon": c["path"], "dups": [d["path"] for d in ds]} for c, ds in groups]},
                  f, ensure_ascii=False, indent=1)
    if not args.apply:
        print("（dry-run，未改動任何檔）")
        return 0

    failures = []
    done = []
    n = 0
    for canon, dups in groups:
        for d in dups:
            n += 1
            err = replace_with_clone(root, canon, d, n)
            if err:
                failures.append({"path": d["path"], "canon": canon["path"], "error": err})
                print(f"失敗: {d['path']}: {err}", flush=True)
                if len(failures) > args.max_errors:
                    print("失敗超過上限，停止。", flush=True)
                    break
            else:
                done.append(d["path"])
        if len(failures) > args.max_errors:
            break
    print(f"已替換 {len(done)} 個檔，失敗 {len(failures)} 個")
    with open(os.path.join(args.manifest_dir, "apply_result.json"), "w") as f:
        json.dump({"replaced": done, "failures": failures}, f, ensure_ascii=False, indent=1)

    files2 = walk_regular(root)
    after = build_manifest(root, files2)
    write_manifest(after, os.path.join(args.manifest_dir, "after.jsonl"))
    diffs = compare_manifests(before, after)
    if diffs:
        print(f"manifest 不一致！{len(diffs)} 項，例: {diffs[:3]}")
        return 2
    print(f"manifest 前後完全一致（{len(after)} 個檔，僅 inode 可不同）")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
