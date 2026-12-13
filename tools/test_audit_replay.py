"""tools/audit_replay.py 的小測試：只測純函式與唯讀保護，離線、幾秒內跑完；不碰手機、不需要 .debug_captures／ml_work。"""
import json
import math
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import audit_replay as A  # noqa: E402

bad = 0


def check(name, ok, info=""):
    global bad
    bad += not ok
    print(("✅ " if ok else "❌ ") + name + ("" if ok else f"：{info}"))


check("角度差繞過 0 度", A.ang(359, 1) == 2 and A.ang(10, 190) == 180 and A.ang(45, 45) == 0)
check("找得到巢狀的 NaN／inf，整數和 None 不算", A.not_finite({"a": [1.0, math.nan], "b": {"c": math.inf}, "d": None, "e": 3}) == [".a[1]", ".b.c"])
check("hud 和舊規則的關係", [A.rel_hud_old(h, o) for h, o in (("ok1", True), ("ok2", False), ("none", True), ("none", False), (None, True), ("armed", True))]
      == ["同意亮", "補認", "否決", "同意沒亮", "hud沒把握_舊亮", "hud說GO_舊亮"])
R = A.rooms([("iphone8", "20261210-001245", "q", 4), ("ipad", "20261210-001243", "q", 4), ("iphone8", "20261210-001654", "q", 4), ("iphone8", "20261210-121634", "q", 1)])
check("同時開場的連線場算同一間、單人自己一間", R["iphone8", "20261210-001245"] == R["ipad", "20261210-001243"] != R["iphone8", "20261210-001654"]
      and R["iphone8", "20261210-121634"].startswith("solo-"), R)
check("同一台不會在同一間出現兩次", len(set(A.rooms([("a", "20261210-001245", "q", 4), ("a", "20261210-001300", "q", 4)]).values())) == 2)
check("框配對：一個標註只配一次", A.match_boxes([[0, 0, 1, 1], [0, 0, 1, 1]], [[0, 0, 1, 1], [5, 5, 6, 6]]) == (1, [1], [1]))
check("Wilson 區間包含比例、分母 0 回 None", A.wilson(9, 10)[0] < 90 < A.wilson(9, 10)[1] and A.wilson(0, 0) is None)
check("結果指紋和鍵的順序無關", A.sha_of({"a": 1.00000001, "b": 2}) == A.sha_of({"b": 2, "a": 1.0}))
th = A.engine_thresholds()
check("引擎門檻從現行原始碼讀得到 12 類", len(th) == 12 and all(0 < v < 1 for v in th.values()), th)
with tempfile.TemporaryDirectory() as d:
    with open(os.path.join(d, "shots.jsonl"), "w", encoding="utf-8") as f:
        for n, run, st in ((1, "20261210-000000", "xmas_king"), (2, "20261210-000000", "xmas_king"), (1, "20261201-000000", "xmas_king"), (1, "20261210-010000", "roa")):
            f.write(json.dumps({"run": run, "dev": "ipad", "stage": st, "n": n, "me": 1, "t": 100.0, "party": 1, "deg": 1, "balls": {"1": [.5, .5]}, "seen": {"1": [.5, .5, 2.5, "ipad"]},
                                "before_jpg": f"ipad/{n}.jpg", "battle": 1}) + "\n")
        f.write("壞掉的一行\n")
    os.makedirs(os.path.join(d, "ipad"))
    open(os.path.join(d, "ipad", "1.jpg"), "w").close()
    s = A.load_shots(d, "20261209", "20261214", ("xmas_king",), ("ipad",))
    check("日期、關卡過濾；缺圖列出來；截圖時間＝出手時間−幾秒前看到", len(s["rows"]) == 2 and s["missing"] == ["ipad/2.jpg"] and [f["t"] for f in s["frames"]] == [97.5] and s["skipped"] == {"ipad/roa": 1}, s)
p = subprocess.run([sys.executable, "-B", os.path.join(ROOT, "tools", "audit_replay.py"), "--out", os.path.join(ROOT, "audit_should_not_exist")], capture_output=True, text=True, stdin=subprocess.DEVNULL)
check("輸出不准落在專案資料夾", p.returncode != 0 and not os.path.exists(os.path.join(ROOT, "audit_should_not_exist")), p.stderr[-200:])
print("全部通過" if not bad else f"失敗 {bad} 項")
sys.exit(bool(bad))
