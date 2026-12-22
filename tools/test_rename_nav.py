"""小帳改暱稱：用使用者示範的真實截圖（tools/fixtures/rename/demo，2026-11-07 iPhone 8，林茲 史塔森 → A01）離線重播。"""
import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tools")]
import no_phone  # noqa: E402
no_phone.install()
import rename_accounts as R  # noqa: E402

DEMO = os.path.join(ROOT, "tools", "fixtures", "rename", "demo")
FAILS = []


def check(name, cond, detail=""):
    print(("ok  " if cond else "FAIL"), name, detail)
    if not cond:
        FAILS.append(name)


def fx(n):
    return json.load(open(os.path.join(DEMO, f"{n}.vision.json"), encoding="utf-8"))


def near(a, x, y, tol=0.03):
    return a["kind"] in ("tap", "hold") and abs(a["x"] - x) < tol and abs(a["y"] - y) < tol


# --- 照示範順序一步一步 ---
m = {}
a = R.rename_step(fx("173434"), m, "A01")
check("主選單（還是舊名字）-> 點底部「彈珠好手」", m["screen"] == "home" and near(a, 0.915, 0.95), str(a))
a = R.rename_step(fx("173444"), m, "A01")
check("彈珠好手頁（獎勵分頁）-> 點上方「彈珠好手」分頁", m["screen"] == "player_other" and near(a, 0.168, 0.262), str(a))
a = R.rename_step(fx("173448"), m, "A01")
check("彈珠好手卡 -> 名字列右上的鉛筆", m["screen"] == "player_card" and near(a, 0.921, 0.585, 0.01), str(a))
a = R.rename_step(fx("173452"), m, "A01")
check("變更彈珠好手情報 -> 名字左邊的鉛筆（0.28, 0.319）", m["screen"] == "player_edit" and near(a, 0.28, 0.319, 0.015), str(a))
a = R.rename_step(fx("173457"), m, "A01")
check("變更暱稱框（沒有鍵盤）-> 點輸入框", m["screen"] == "name_dialog" and a["kind"] == "tap" and "輸入框" in a["why"], str(a))
a = R.rename_step(fx("173459"), m, "A01")
check("注音鍵盤、框裡還有舊名字 -> 按住注音鍵盤的刪除鍵", a["kind"] == "hold" and near(a, *R.BACKSPACE_ZY), str(a))
zy_empty = [i for i in fx("173459") if not (0.465 <= i["y"] <= 0.515 and i["x"] < 0.8)]   # 手動重建：清空後
a = R.rename_step(zy_empty, m, "A01")
check("注音鍵盤、框是空的 -> 按地球鍵切英文", near(a, *R.GLOBE), str(a))
a = R.rename_step(fx("173502"), m, "A01")
check("英文鍵盤、已打 A -> 要打 0，先切到 123", near(a, *R.MODE_KEY) and "123" in a["why"], str(a))
a = R.rename_step(fx("173507"), m, "A01")
check("數字鍵盤、已打 A0 -> 打 1", near(a, 0.047, 0.721, 0.01) and "1" in a["why"], str(a))
a = R.rename_step(fx("173508"), m, "A01")
check("框裡是 A01（鍵盤已收起）-> 按 OK", a["kind"] == "tap" and "OK" in a["why"] and 0.52 < a["y"] < 0.59 and m.get("ok_tapped"), str(a))
a = R.rename_step(fx("173511"), m, "A01")
check("名字已變成 A01 -> 點底部「主選單」回去", m.get("renamed") and near(a, 0.087, 0.95), str(a))
a = R.rename_step(fx("173515"), m, "A01")
check("回到主選單、上面是 A01 -> 完成", a["kind"] == "done", str(a))

# --- 遊戲內已經是新名字（例如示範時就改好的 A01）：一登入就完成 ---
m = {}
check("已經是新名字 -> 主選單直接完成", R.rename_step(fx("173515"), m, "A01")["kind"] == "done")

# --- 打字細節 ---
check("A 在第二列最左", R.key_pos("A") == (0.099, 0.801))
check("B 在第三列", R.key_pos("B") == (0.601, 0.881))
check("數字 0 在最右邊", R.digit_pos("0") == (0.950, 0.721))
check("OCR 把 0 讀成 O 也算對", R.same_name("B1O", "B10"))
check("大小寫不同不算對", not R.same_name("a01", "A01"))
lower = [i for i in fx("173502") if not (0.465 <= i["y"] <= 0.515 and i["x"] < 0.8)] + [{"text": "a", "x": 0.19, "y": 0.49, "w": 0.02, "h": 0.02}]   # 手動重建：打成小寫
m = {}
a = R.type_step(lower, m, "A01")
check("打成小寫 a -> 刪掉，下一次要按 Shift", near(a, *R.BACKSPACE_EN) and m.get("need_shift") is True, str(a))
wrong = [i for i in fx("173502") if not (0.465 <= i["y"] <= 0.515 and i["x"] < 0.8)] + [{"text": "林茲", "x": 0.2, "y": 0.49, "w": 0.1, "h": 0.02}]
a = R.type_step(wrong, {}, "A01")
check("英文鍵盤、框裡還有別的字 -> 按住刪除鍵", a["kind"] == "hold" and near(a, *R.BACKSPACE_EN), str(a))
a = R.type_step([i for i in fx("173502") if not (0.465 <= i["y"] <= 0.515 and i["x"] < 0.8)], {}, "B1")
check("空的框要打 B -> 點 B 鍵", near(a, 0.601, 0.881, 0.01), str(a))

# --- 危險畫面（手動重建）：寶珠購買 -> 全部停 ---
a = R.rename_step([{"text": "變更暱稱", "x": .5, "y": .38}, {"text": "使用寶珠", "x": .5, "y": .5}, {"text": "OK", "x": .5, "y": .6}], {}, "A01")
check("手動重建：寶珠畫面 -> 全部停止，不點", a["kind"] == "stop" and a.get("fatal"), str(a))
# 彈珠好手頁有「寶珠計數器」「製成寶珠」：不能被當成危險畫面
check("彈珠好手頁的「製成寶珠」不算危險", R.screen_of(fx("173444")) != "danger", R.screen_of(fx("173444")))

# --- Mac 端記錄改名（用暫存資料夾，不碰真正的檔案） ---
sys.path.insert(0, R.MSCTL_DIR)
import msctl  # noqa: E402
# 2026-12-16 iPhone XS 取代 iPhone 7：msctl.PHONES 現在有三台（iphone7 已退役、保留舊設定）。這支測「兩台都接上才改資料夾」，所以只留現役的 iphone8、iphonexs；
# 兩台的 find_data10 都關掉（不然用到 data10 會真的 ssh 去手機找遊戲容器；2026-12-22 起 iPhone 8 也是動態找；測試不連手機）
msctl.PHONES = {_h: dict(_p, find_data10=False) for _h, _p in msctl.PHONES.items() if _h in ("iphone8", "iphonexs")}
msctl.DEFAULT.data10 = msctl.PHONES[msctl.HOST]["data10"]      # import msctl 時就建好的那台（預設 iPhone 8），上面改 PHONES 影響不到它
tmp = tempfile.mkdtemp()
try:
    old, new = "1 羈絆主力/林茲 史塔森 (418615927)", "1 羈絆主力/A01 (418615927)"
    old2, new2 = "2 羈絆養成/5-2 (ID未知)", "2 羈絆養成/B10 (ID未知)"
    json.dump({old: {"path": old, "name": "林茲 史塔森", "id": "418615927"}, old2: {"path": old2, "name": "5-2", "id": None}},
              open(os.path.join(tmp, "accounts.json"), "w"), ensure_ascii=False)
    json.dump({"2026-11-07": {old: {"status": "got", "name": "林茲 史塔森"}}}, open(os.path.join(tmp, "gacha_signin_ledger.json"), "w"), ensure_ascii=False)
    json.dump({"2026-11-07": {"418615927": {"status": "done", "path": old, "name": "林茲 史塔森"}, f"path:{old2}": {"status": "done", "path": old2}}},
              open(os.path.join(tmp, "bond_ledger.json"), "w"), ensure_ascii=False)
    saved = (R.MSCTL_DIR, R.HERE, msctl.SYNC_PENDING)
    R.MSCTL_DIR, R.HERE, msctl.SYNC_PENDING = tmp, tmp, os.path.join(tmp, "sync_pending.json")
    R.update_mac_records({"舊資料夾": old, "新資料夾": new, "新暱稱": "A01"})
    R.update_mac_records({"舊資料夾": old2, "新資料夾": new2, "新暱稱": "B10"})
    R.MSCTL_DIR, R.HERE, msctl.SYNC_PENDING = saved
    acc = json.load(open(os.path.join(tmp, "accounts.json")))
    check("accounts.json：換成新資料夾、新暱稱，舊名字留在 prev_name",
          new in acc and old not in acc and acc[new]["name"] == "A01" and acc[new]["prev_name"] == "林茲 史塔森", str(acc.get(new)))
    g = json.load(open(os.path.join(tmp, "gacha_signin_ledger.json")))["2026-11-07"]
    check("任選徽章帳本：key 換成新資料夾", new in g and old not in g, str(g))
    b = json.load(open(os.path.join(tmp, "bond_ledger.json")))["2026-11-07"]
    check("刷羈絆帳本：path 更新；沒有 ID 的帳號 key 也換", b["418615927"]["path"] == new and f"path:{new2}" in b, str(b))
finally:
    shutil.rmtree(tmp)

# --- apply_folder 在持有鎖時呼叫不能卡死（審查指出：原本是不可重入的鎖）；手機沒全接上就整列不改 ---
import threading  # noqa: E402
tmp = tempfile.mkdtemp()
try:
    saved = (R.LEDGER, R.LOG, R.rename_folder_on, R.update_mac_records, msctl.Phone.reachable, msctl.push_status)
    R.LEDGER, R.LOG = os.path.join(tmp, "l.json"), os.path.join(tmp, "r.log")
    done_hosts, mac = [], []
    R.rename_folder_on = lambda h, o, n: done_hosts.append(h)
    R.update_mac_records = lambda row: mac.append(row["新暱稱"])
    msctl.push_status = lambda *a, **k: None
    row = {"舊資料夾": "1 羈絆主力/x (1)", "新資料夾": "1 羈絆主力/A99 (1)", "新暱稱": "A99"}
    msctl.Phone.reachable = lambda self: self.host == "iphone8"
    res = []
    def run():
        with R._lock:
            res.append(R.apply_folder(row))
    th = threading.Thread(target=run, daemon=True); th.start(); th.join(5)
    check("持有鎖時呼叫 apply_folder 不會卡死", not th.is_alive(), "卡住了" if th.is_alive() else "")
    check("只接一台 -> 整列不改（資料夾、帳本都不動）", res == [False] and not done_hosts and not mac, f"{res} {done_hosts} {mac}")
    msctl.Phone.reachable = lambda self: True
    th = threading.Thread(target=run, daemon=True); th.start(); th.join(5)
    check("兩台都接上 -> 兩台資料夾都改、帳本改一次", res[-1] is True and sorted(done_hosts) == sorted(msctl.PHONES) and mac == ["A99"], f"{done_hosts} {mac}")
finally:
    R.LEDGER, R.LOG, R.rename_folder_on, R.update_mac_records, msctl.Phone.reachable, msctl.push_status = saved
    shutil.rmtree(tmp)

# --- 開始時補改資料夾：子集合、只看這次用的手機（2026-12-16 審查：帳本 79 筆都是 {iphone8, iphone7}，
#     原本「folders 要等於 PHONES」每次啟動都對 XS 補 79 次 ssh mv＋push_status，只跑 iPhone 8 也一樣） ---
_ph = {"iphone8": {}, "iphonexs": {}}
_rows = [{"新暱稱": n, "舊資料夾": f"g/{n}0", "新資料夾": f"g/{n}"} for n in ("A01", "A02", "A03", "A04", "A05")]
_led = {"A01": {"game": True, "mac": True, "folders": ["iphone7", "iphone8"]},     # 舊帳本（XS 還沒加入時改好的）
        "A02": {"game": True, "mac": None, "folders": ["iphone8"]},                # Mac 記錄還沒改：照舊全部手機一起改
        "A03": {"game": True, "mac": True, "folders": []},                         # 資料夾一台都沒改
        "A04": {"game": None},                                                     # 遊戲內還沒改：不補
        "A05": {"game": True, "mac": True, "folders": ["iphonexs", "iphone8"]}}
_pick = lambda want: [r["新暱稱"] for r in R.folder_topup_rows(_led, _rows, want, _ph)]
check("補資料夾（只用 iPhone 8）：舊帳本 {8,7} 不補（不碰 XS）；Mac 沒改的、一台都沒改的照補；遊戲沒改的不補",
      _pick(["iphone8"]) == ["A02", "A03"], _pick(["iphone8"]))
check("補資料夾：沒有要用的手機 -> 只補 Mac 還沒改的", _pick([]) == ["A02"], _pick([]))
check("補資料夾（之後 XS 量好、兩台都用）：舊帳本缺 XS 的才補，多出退役的 iphone7 不算缺",
      _pick(["iphone8", "iphonexs"]) == ["A01", "A02", "A03"], _pick(["iphone8", "iphonexs"]))
# main() 一路跑：預設（XS 被 NOT_MEASURED 擋掉）和 --folders-only 都不會對舊帳本呼叫 apply_folder（不 ssh XS）
import types  # noqa: E402
tmp = tempfile.mkdtemp()
try:
    saved = (R.LEDGER, R.LOG, R.STOPFILE, R.load_plan, R.apply_folder, R.subprocess, msctl.push_status, sys.argv)
    R.LEDGER, R.LOG, R.STOPFILE = os.path.join(tmp, "l.json"), os.path.join(tmp, "r.log"), os.path.join(tmp, "rename.stop")
    json.dump({"A01": _led["A01"], "A02": _led["A02"]}, open(R.LEDGER, "w"), ensure_ascii=False)
    R.load_plan = lambda: _rows[:2]
    applied, pushed = [], []
    R.apply_folder = lambda row: applied.append(row["新暱稱"]) or True
    msctl.push_status = lambda *a, **k: pushed.append(1)
    R.subprocess = types.SimpleNamespace(run=lambda *a, **k: types.SimpleNamespace(returncode=1, stdout="", stderr=""))   # pgrep：沒有別的腳本在跑
    sys.argv = ["rename_accounts.py", "--folders-only"]
    R.main()
    check("--folders-only：舊帳本 {8,7}（Mac 已改）不補、Mac 沒改的照補；結尾 push_status 一次",
          applied == ["A02"] and pushed == [1], f"{applied} {pushed}")
    applied.clear()
    sys.argv = ["rename_accounts.py", "--folders-only", "--phones", "iphonexs"]
    try:
        R.main()
        ex = ""
    except SystemExit as e:
        ex = str(e)
    check("明確指定 --phones iphonexs：什麼都沒補就停（XS 還沒開放）", ex.startswith("iPhone XS 還沒開放") and applied == [], f"{ex!r} {applied}")
finally:
    R.LEDGER, R.LOG, R.STOPFILE, R.load_plan, R.apply_folder, R.subprocess, msctl.push_status, sys.argv = saved
    shutil.rmtree(tmp)

# --- 名字打好但鍵盤還開著：先收鍵盤，再按 OK（2026-11-07 17:45 實測按 OK 只收了鍵盤） ---
kb_up = [i for i in fx("173507") if not (0.465 <= i["y"] <= 0.515 and i["x"] < 0.8)] + [{"text": "B10", "x": 0.22, "y": 0.49, "w": 0.08, "h": 0.03}]
m = {}
a = R.type_step(kb_up, m, "B10")
check("B10 打好、鍵盤開著 -> 先按 done 收鍵盤", near(a, *R.DONE_KEY) and not m.get("ok_tapped"), str(a))
na = json.load(open(os.path.join(ROOT, "tools", "fixtures", "rename", "after_ok_not_applied.vision.json"), encoding="utf-8"))
a = R.rename_step(na, m, "B10")
check("鍵盤收起來了、框裡是 B10 -> 按 OK", a["kind"] == "tap" and "OK" in a["why"] and m.get("ok_tapped"), str(a))
acts = [R.rename_step(na, m, "B10") for _ in range(6)]
check("按了 OK 名字還是舊的 -> 等幾張後再按一次 OK", [x["kind"] for x in acts[:5]] == ["wait"] * 5 and acts[5]["kind"] == "tap" and "再按一次" in acts[5]["why"], str([x["why"] for x in acts]))

check("絆線：整支測試沒有想碰真的手機", no_phone.HITS == [], str(no_phone.HITS))
print(f"\n{'ALL TESTS PASSED' if not FAILS else str(len(FAILS)) + ' FAILED'}")
sys.exit(1 if FAILS else 0)
