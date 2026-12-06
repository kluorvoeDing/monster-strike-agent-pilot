"""
上手機前的自動關卡（AGENTS.md 規定：任何腳本改動都要先跑過這支）。

檢查：
1. 專案根目錄所有 .py 能編譯。
2. 導航函式（navigate_*）裡不准直接 client.tap / client.drag：
   點擊一律走會寫日誌的包裝（nav_tap / tap）。真的需要直接點的那一行，
   行尾要加註解 `# nav-tap-ok: 原因`。
3. 每個 tools/test_*_nav.py 都要讀 tools/fixtures/ 的真實畫面
   （手動重建的畫面可以有，但要另外標明，不能只有手動重建的）。
4. 跑所有 tools/test_*.py，全部通過。
6. 測試前後真正的 shots.jsonl／runs.jsonl 一模一樣（測試的紀錄寫到暫存資料夾）。
5. 用裝置層（bond_devices.Device）的腳本不准繞過它直接送觸控（dev.m.sh("...touch...")、dev._tap、dev._drag）：
   那樣不會寫點擊日誌，也只能在單一裝置跑。要用 dev.tap / dev.drag / dev.hold。

用法：python3 tools/check_nav.py      （回傳 0 = 通過）
"""
import ast
import glob
import os
import py_compile
import subprocess
import tempfile
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FAILS = []
WARNS = []
# 舊腳本：目前沒在用。點擊日誌的檢查只顯示警告；要再拿來刷關前必須先改到通過。
LEGACY = {"farm_fight.py", "farm_asagiri.py"}


def fail(msg):
    FAILS.append(msg)
    print("FAIL", msg)


def check_compile():
    for p in sorted(glob.glob(os.path.join(ROOT, "*.py"))):
        try:
            py_compile.compile(p, doraise=True)
        except py_compile.PyCompileError as e:
            fail(f"編譯失敗 {os.path.basename(p)}: {e.msg.strip().splitlines()[-1]}")


def check_nav_taps():
    for p in sorted(glob.glob(os.path.join(ROOT, "farm_*.py"))):
        src = open(p, encoding="utf-8").read()
        lines = src.splitlines()
        tree = ast.parse(src)
        for fn in ast.walk(tree):
            if not (isinstance(fn, ast.FunctionDef) and fn.name.startswith("navigate")):
                continue
            # nested helper defs (nav_tap / tap) are the logging wrappers themselves
            wrappers = {n for n in ast.walk(fn) if isinstance(n, ast.FunctionDef) and n is not fn
                        and n.name in ("nav_tap", "tap")}
            inside_wrapper = set()
            for w in wrappers:
                inside_wrapper |= {id(n) for n in ast.walk(w)}
            for n in ast.walk(fn):
                if id(n) in inside_wrapper or not isinstance(n, ast.Call):
                    continue
                f = n.func
                if isinstance(f, ast.Attribute) and f.attr in ("tap", "drag") \
                        and isinstance(f.value, ast.Name) and f.value.id == "client":
                    line = lines[n.lineno - 1]
                    if "nav-tap-ok:" in line:
                        continue
                    if f.attr == "drag" and "log_msg" in "".join(lines[max(0, n.lineno - 3):n.lineno]):
                        continue  # scroll drags logged on the line(s) just above
                    msg = f"{os.path.basename(p)}:{n.lineno} {fn.name} 直接 client.{f.attr}，沒有經過寫日誌的包裝"
                    if os.path.basename(p) in LEGACY:
                        WARNS.append(msg)
                    else:
                        fail(msg)


def check_device_bypass():
    for p in sorted(glob.glob(os.path.join(ROOT, "*.py"))):
        base = os.path.basename(p)
        if base == "bond_devices.py":
            continue
        for n, line in enumerate(open(p, encoding="utf-8").read().splitlines(), 1):
            code = line.split("#", 1)[0]
            if "._tap(" in code or "._drag(" in code or (".m.sh(" in code and "touch" in code):
                fail(f"{base}:{n} 繞過裝置層直接送觸控（改用 dev.tap / dev.drag / dev.hold）")


def check_tests_use_fixtures():
    tests = sorted(glob.glob(os.path.join(ROOT, "tools", "test_*_nav.py")))
    if not tests:
        fail("找不到任何 tools/test_*_nav.py")
    for t in tests:
        src = open(t, encoding="utf-8").read()
        if "fixtures" not in src:
            fail(f"{os.path.basename(t)} 沒有讀 tools/fixtures/ 的真實畫面")
    return tests


LOCK_TMP = tempfile.mkdtemp(prefix="ms_locks_")
SHOTS_TMP = tempfile.mkdtemp(prefix="ms_shots_")
REAL_LOGS = [os.path.join(ROOT, ".debug_captures", "shots", f) for f in ("shots.jsonl", "runs.jsonl")]


def snap(paths):
    """真正的出手紀錄和場次紀錄：大小和內容的雜湊。測試跑完要一模一樣。"""
    import hashlib
    out = {}
    for p in paths:
        out[p] = hashlib.sha256(open(p, "rb").read()).hexdigest() if os.path.exists(p) else "沒有這個檔"
    return out


def run_tests(tests):
    for t in tests:
        r = subprocess.run([sys.executable, t], cwd=ROOT, capture_output=True, text=True, timeout=300,   # test_battle_rules 約 170 秒（2026-12-05）
                           env={**os.environ, "MS_LOCK_DIR": LOCK_TMP, "MS_SHOTS_DIR": SHOTS_TMP})   # 測試不碰真的裝置鎖／帳號鎖／出手紀錄
        last = (r.stdout.strip().splitlines() or ["(沒有輸出)"])[-1]
        if r.returncode != 0:
            bad = [l for l in r.stdout.splitlines() if l.startswith("FAIL")]
            fail(f"{os.path.basename(t)}: {last} {' / '.join(bad[:5])} {r.stderr.strip()[-300:]}")
        else:
            print(f"PASS {os.path.basename(t)}: {last}")


def main():
    check_compile()
    check_nav_taps()
    check_device_bypass()
    check_tests_use_fixtures()
    before = snap(REAL_LOGS)
    run_tests(sorted(glob.glob(os.path.join(ROOT, "tools", "test_*.py"))))
    for p in REAL_LOGS:
        if snap([p]) != {p: before[p]}:
            fail(f"測試改到了真正的紀錄 {os.path.relpath(p, ROOT)}（驗證資料會被污染）")
    if WARNS:
        files = sorted({w.split(":")[0] for w in WARNS})
        print(f"WARN 舊腳本 {', '.join(files)} 有 {len(WARNS)} 處點擊沒寫日誌（要再用之前先修好）")
    print("\n" + ("全部通過，可以請人審查後上手機" if not FAILS else f"{len(FAILS)} 項沒通過，不准上手機"))
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
