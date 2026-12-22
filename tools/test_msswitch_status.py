#!/usr/bin/env python3
"""手機 App「彈珠切換」今天進度（msctl.build_status）的羈絆欄（2026-12-22）：沒有主帳刷過（帳本 with_main＝False）不算「羈絆已刷」，
另給 bond_solo；完成的判斷和 farm_bond.account_plan（指揮艙、刷羈絆名單）一致。不連手機；帳本、帳號檔都在暫存資料夾。

  python3 tools/test_msswitch_status.py
"""
import datetime
import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix="ms_status_")
for k, d in (("MS_LOCK_DIR", "locks"), ("MS_SHOTS_DIR", "shots"), ("MS_CONSOLE_DATA", "console")):
    os.environ[k] = os.path.join(TMP, d)
    os.makedirs(os.environ[k], exist_ok=True)
MSCTL_DIR = os.environ.get("MS_MSCTL_DIR") or os.path.join(os.path.dirname(os.path.dirname(ROOT)), "msctl")
sys.path[:0] = [os.path.join(ROOT, "tools"), ROOT, MSCTL_DIR]
import no_phone  # noqa: E402
no_phone.install()
import msctl as M  # noqa: E402
import farm_bond as F  # noqa: E402

M.HERE, M.GAME_DIR, M.LOG = os.path.join(TMP, "msctl"), os.path.join(TMP, "game"), os.path.join(TMP, "msctl.log")
os.makedirs(M.HERE)
os.makedirs(M.GAME_DIR)
FAILS = []


def check(name, ok, info=""):
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f" -> {info}"))
    if not ok:
        FAILS.append(name)


NOW = datetime.datetime(2026, 12, 22, 20, 0, tzinfo=datetime.timezone(datetime.timedelta(hours=8)))
RECS = {"有主帳刷過": {"status": "done", "time": "01:00:00", "with_main": True},
        "舊紀錄（沒有欄位）": {"status": "done", "time": "01:00:00"},
        "沒有主帳刷過": {"status": "done", "time": "01:00:00", "with_main": False},
        "失敗": {"status": "failed", "time": "01:00:00", "with_main": True},
        "沒有主帳而且失敗": {"status": "failed", "time": "01:00:00", "with_main": False},
        "今天沒紀錄": None}
G = "1 羈絆主力"
acc, day = {}, {}
for i, (n, r) in enumerate(RECS.items()):
    p = f"{G}/{n}"
    acc[p] = {"id": str(100 + i), "name": n, "path": p}
    if r:
        day[str(100 + i)] = r
acc["2 羈絆養成/B99"] = {"id": "900", "name": "B99", "path": "2 羈絆養成/B99"}
day["900"] = RECS["沒有主帳刷過"]
led = {"2026-12-22": day}
json.dump(acc, open(os.path.join(M.HERE, "accounts.json"), "w", encoding="utf-8"))
json.dump(led, open(os.path.join(M.GAME_DIR, "bond_ledger.json"), "w", encoding="utf-8"))

st = M.build_status(NOW)["accounts"]
want = {"有主帳刷過": True, "舊紀錄（沒有欄位）": True, "沒有主帳刷過": False, "失敗": False, "沒有主帳而且失敗": False, "今天沒紀錄": False}
check("羈絆欄：沒有主帳刷過不算已刷，其他照舊", {n: st[f"{G}/{n}"]["bond"] for n in RECS} == want, st)
check("bond_solo 只出現在「沒有主帳刷過」那一個", [p for p, x in st.items() if "bond_solo" in x] == [f"{G}/沒有主帳刷過"]
      and st[f"{G}/沒有主帳刷過"]["bond_solo"] is True, st)
check("不刷羈絆的群組照舊是 None、沒有 bond_solo", st["2 羈絆養成/B99"] == {"bond": None, "badge": None}, st["2 羈絆養成/B99"])
check("舊版 App 讀的欄位都還在、型別不變（bond／badge：true／false／null）",
      all({"bond", "badge"} <= set(x) and all(x[k] in (True, False, None) for k in ("bond", "badge")) for x in st.values()))
# 和刷羈絆名單同一個判斷：farm_bond 改了規則、msctl 沒跟上就會在這裡失敗
for wm in (True, False):
    rows = {r["path"]: r for r in F.account_plan(acc, led, [G], [], now=NOW, cool_hours=0.0, with_main=wm)}
    got = {p: M.bond_done(day.get(acc[p]["id"]), wm) for p in rows}
    check(f"和 farm_bond.account_plan 一致（{'有' if wm else '沒有'}主帳）", got == {p: r["status"] == "done" for p, r in rows.items()} and len(got) == 6, got)
solo = {r["path"] for r in F.account_plan(acc, led, [G], [], now=NOW) if r["solo"]}
check("bond_solo 和名單的 solo 一致", solo == {p for p, x in st.items() if x.get("bond_solo")}, solo)

shutil.rmtree(TMP, ignore_errors=True)
print(f"失敗 {len(FAILS)} 項" if FAILS else "全部通過")
sys.exit(bool(FAILS))
