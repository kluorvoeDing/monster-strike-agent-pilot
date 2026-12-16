"""
唯讀檢查：B 系列小帳能不能進英雄神殿（門檻：冒險過關 20 次或階級 40 以上）。

每個帳號：換帳號 → 開遊戲 → 主選單「冒險」→ 冒險分類 → 點「英雄神殿」圖示 → 連拍 4 張存起來就關遊戲。
不出擊、不花體力；看到接關／購買／寶珠就整個停。
畫面存在 recordings/hero_check/<帳號>_<n>.png（+ .vision.json），結果記在 hero_check.json。
第一版（2026-11-19）還沒看過「沒開放」長什麼樣，所以只記錄畫面與自動判斷的猜測，由人看過再定規則。

用法：
  python3 hero_check.py --phones iphone8 --only "2 羈絆養成/B02 (952624689)"
  python3 hero_check.py                  小帳手機有接的都用，跑 2 羈絆養成 全部（iPhone 8、iPhone XS）
  python3 hero_check.py --recheck        重看還沒開放的（進度高的先看）；看到開放就自動加進刷羈絆名單
停止：建立 hero_check.stop 檔。
手機上有還沒存回的變動（例如你手動換了隊伍）：那一台停下來，不覆蓋、不換下一個帳號。
"""
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import traceback
from typing import Any, Dict, List, Optional

import account_runner as R
import bond_screens as S
import training_screens as T
from bond_devices import MSCTL_DIR, open_device
from ms.core import cli as CLI

HERE = os.path.dirname(os.path.abspath(__file__))
RESULT = os.path.join(HERE, "hero_check.json")
LOG = os.path.join(HERE, "hero_check.log")
STOPFILE = os.path.join(HERE, "hero_check.stop")
OUT = os.path.join(HERE, "recordings", "hero_check")
ACCOUNTS_JSON = os.path.join(MSCTL_DIR, "accounts.json")
TW = datetime.timezone(datetime.timedelta(hours=8))
SMALLS = ("iphone8", "iphonexs")      # 2026-12-16 iPhone XS 取代 iPhone 7
# 還沒在這支腳本實測、位置沒量的手機：開始前就拿掉、不 ssh、不點（drop_not_measured）；其他手機照常。
# 2026-12-16 iPhone XS（A03）整場實跑通過，已拿掉；機制留著給之後的新手機用
NOT_MEASURED: Dict[str, str] = {}
GROUP = "2 羈絆養成"
TIMEOUT_S = 180
AFTER_LOOKS = 4

STOP = threading.Event()
_lock = threading.Lock()
CLAIMED: set = set()
CHECKED: set = set()  # 這一輪已看過的帳號（不論結果），同一輪不再認領
ONLY: List[Optional[str]] = [None]


def log(msg: str) -> None:
    line = f"[{datetime.datetime.now(TW):%Y-%m-%d %H:%M:%S}] {msg}"
    print(line, flush=True)
    with _lock, open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def load_json(path: str, default: Any) -> Any:
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def mark(rec: Dict[str, Any], **kw: Any) -> None:
    with _lock:
        d = load_json(RESULT, {})
        d[rec["path"]] = dict(name=rec.get("name"), time=datetime.datetime.now(TW).strftime("%Y-%m-%d %H:%M:%S"), **kw)
        with open(RESULT + ".tmp", "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
        os.replace(RESULT + ".tmp", RESULT)


BOND_CONFIG = os.path.join(HERE, "bond_config.json")
RECHECK = [False]


def promote(path: str) -> bool:
    """確認能進英雄神殿的帳號，加進刷羈絆名單（bond_config.json 的 extra_accounts，farm_bond 和指揮艙都讀這裡）。
    只在這次實際看到神殿關卡清單時呼叫；排在群組（A 系列）之後。"""
    with _lock:
        c = load_json(BOND_CONFIG, None)
        if not isinstance(c, dict):
            return False
        groups = [g for g in (c.get("account_groups") or []) if g] or [c.get("account_group")]
        extra = list(c.get("extra_accounts") or [])
        if path.split("/")[0] in groups or path in extra:
            return False
        c["extra_accounts"] = sorted(extra + [path])
        with open(BOND_CONFIG + ".tmp", "w", encoding="utf-8") as f:
            json.dump(c, f, ensure_ascii=False, indent=1)
        os.replace(BOND_CONFIG + ".tmp", BOND_CONFIG)
        return True


def _progress(r: Dict[str, Any]) -> int:
    m = re.match(r"(\d+)/20", str(r.get("progress") or ""))
    return int(m.group(1)) if m else -1


def todo() -> List[Dict[str, Any]]:
    acc = load_json(ACCOUNTS_JSON, {})
    if RECHECK[0]:
        # 重新檢查還沒開放的（訓練冒險打完後會達到「突破冒險 20 次」）：進度高的先看；失敗過的也再看一次
        done = load_json(RESULT, {})
        c = load_json(BOND_CONFIG, {})
        extra = set(c.get("extra_accounts") or [])
        left = [v for k, v in acc.items() if k.split("/")[0] == GROUP and k not in extra
                and (ONLY[0] is None or k in ONLY[0].split(","))
                and not (done.get(k, {}).get("status") == "seen" and done[k].get("guess") == "open")]
        return sorted(left, key=lambda v: (-_progress(done.get(v["path"], {})), v["path"]))
    if ONLY[0]:
        done = load_json(RESULT, {})
        return [v for k, v in acc.items() if k in ONLY[0].split(",") and (done.get(k, {}).get("status") != "seen" or done[k].get("guess") == "unknown")]
    done = load_json(RESULT, {})
    return sorted((v for k, v in acc.items() if k.split("/")[0] == GROUP
                   and (done.get(k, {}).get("status") != "seen" or done[k].get("guess") == "unknown")), key=lambda v: v["path"])


def claim(tried: Dict[str, int]) -> Optional[Dict[str, Any]]:
    with _lock:
        for r in todo():
            if r["path"] not in CLAIMED and r["path"] not in CHECKED and tried.get(r["path"], 0) < 1:
                CLAIMED.add(r["path"])
                return r
    return None


def hero_label(items: List[S.Item]) -> Optional[S.Item]:
    return next((i for i in items if S.norm(i["text"]) == "英雄神殿" and 0.30 <= i["y"] <= 0.70), None)


def guess(items_list: List[List[S.Item]]) -> str:
    """看點完之後的幾張畫面猜：有開放條件字樣＝locked；出現神殿的關卡清單＝open；其他＝unknown（要人看）。"""
    txt = "".join(S.norm(i["text"]) for items in items_list for i in items)
    if any(w in txt for w in ("解放條件", "開放條件", "尚未開放", "解鎖條件", "階級40", "未開放")):
        return "locked"
    if any(S.norm(i["text"]).startswith("英雄神殿") and i["y"] < 0.25 for items in items_list for i in items):
        return "open"
    return "unknown"


def run_account(dev, rec: Dict[str, Any]) -> Dict[str, Any]:
    mem: Dict[str, Any] = {"dev": dev.name}     # 回主選單的補救點擊每台不同（S.home_tab／tab_bar：XS 點圖示 y 0.909；其他裝置照舊）
    t0 = time.time()
    hero_prev = None
    after: List[List[S.Item]] = []
    tapped = False
    rank = None
    while not STOP.is_set():
        if time.time() - t0 > TIMEOUT_S:
            dev.keep("hero_timeout")
            raise RuntimeError("超過 3 分鐘")
        items = dev.look()
        sc = T.classify(items)
        if sc == "danger":
            dev.keep("hero_danger")
            STOP.set()
            raise RuntimeError("危險畫面（接關／購買／寶珠）：不點、全部停止")
        if sc == "home" and rank is None:
            lv = next((i for i in items if S.norm(i["text"]) == "階級"), None)
            num = next((i for i in items if lv and S.norm(i["text"]).isdigit() and abs(i["x"] - lv["x"]) < 0.05
                        and 0 < i["y"] - lv["y"] < 0.04), None)
            rank = int(S.norm(num["text"])) if num else None
        if tapped and sc == "quest_grid" and hero_label(items) and len(after) >= 2:
            # 點的時候剛好有解鎖動畫（11/19 B01 追憶書庫發光），沒反應：等畫面停穩再點，最多 3 次
            taps = mem.get("hero_taps", 1)
            if taps >= 3:
                dev.keep("hero_no_response")
                raise RuntimeError("點了 3 次英雄神殿都沒反應")
            tapped, after, hero_prev = False, [], None
            mem["hero_taps"] = taps + 1
            time.sleep(1.5)
            continue
        if tapped and sc == "info_popup" and S.ok_button(items) and "解放條件" not in "".join(S.norm(i["text"]) for i in items):
            # 點完剛好跳出活動通知（11/19 B09「霸者之塔出現中」）：按 OK，回到冒險分類再點一次
            taps = mem.get("hero_taps", 1)
            if taps >= 3:
                dev.keep("hero_popup")
                raise RuntimeError("點英雄神殿一直被通知擋住")
            dev.tap(*(lambda b: (b["x"], b["y"]))(S.ok_button(items)), "活動通知：OK（之後重點英雄神殿）")
            tapped, after, hero_prev = False, [], None
            mem["hero_taps"] = taps + 1
            time.sleep(1.5)
            continue
        if tapped:
            n = len(after)
            base = os.path.join(OUT, f"{rec.get('name')}_{n}")
            if dev.last_png:
                shutil.copy(dev.last_png, base + ".png")
            with open(base + ".vision.json", "w", encoding="utf-8") as f:
                json.dump(items, f, ensure_ascii=False)
            after.append(items)
            if len(after) >= AFTER_LOOKS:
                prog = next((S.norm(i["text"]) for a in after for i in a if re.fullmatch(r"\d+/20次", S.norm(i["text"]))), None)
                return {"status": "seen", "guess": guess(after), "rank": rank, "progress": prog,
                        "texts": [i["text"] for i in after[-1] if 0.12 < i["y"] < 0.90][:30]}
            time.sleep(1.0)
            continue
        if sc == "quest_grid":
            lab = hero_label(items)
            if not lab:
                time.sleep(1.0)
                continue
            pos = (round(lab["x"], 2), round(lab["y"], 2), len(items))   # 字數也要一樣（解鎖動畫時會變）
            if pos != hero_prev:
                hero_prev = pos
                time.sleep(0.8)
                continue
            dev.tap(lab["x"], lab["y"] - 0.036, "冒險分類：英雄神殿圖示（唯讀檢查能不能進）")
            tapped = True
            time.sleep(1.5)
            continue
        act = T.step(sc, items, mem)
        k = act["kind"]
        if k in ("stop", "lost"):
            dev.keep("hero_stop")
            if act.get("fatal"):
                STOP.set()
            raise RuntimeError(act["why"])
        if k == "tap":
            dev.tap(act["x"], act["y"], act["why"])
            time.sleep(1.0)
        else:
            time.sleep(1.0)
    raise RuntimeError("已停止")


def phone_loop(dev, once: bool) -> None:
    tried: Dict[str, int] = {}

    def release(rec, ok):
        with _lock:
            CLAIMED.discard(rec["path"])
            CHECKED.add(rec["path"])

    def on_ok(rec, r):
        mark(rec, **r)
        log(f"[{dev.name}] {rec['path']}：階級 {r['rank']}，判斷 {r['guess']}" + (f"（{r['progress']}）" if r.get("progress") else ""))
        if r.get("guess") == "open" and promote(rec["path"]):
            log(f"[{dev.name}] {rec['path']} 能進英雄神殿了，加進刷羈絆名單（排在 A 系列之後）")
        return None

    def on_fail(rec, e):
        if getattr(e, "untouched", False):       # 手機上的存檔沒有覆蓋、沒檢查：結果不寫（原因由 runner 記）
            return "fatal"
        tried[rec["path"]] = tried.get(rec["path"], 0) + 1
        log(f"[{dev.name}] 失敗：{e}（關遊戲、不存回）")
        mark(rec, status="failed", reason=str(e))
        return "count"

    def unclaim(rec):                   # 別的腳本正在用這個帳號：還回去，等一下再檢查（不算檢查過）
        with _lock:
            CLAIMED.discard(rec["path"])

    R.run_small_accounts(dev, claim=lambda: claim(tried), release=release, play=run_account, unclaim=unclaim,
                         on_ok=on_ok, on_fail=on_fail, log=log, stopped=STOP.is_set, stop_all=STOP.set, once=once, skip_stale=True)


def drop_not_measured(want: List[str]) -> List[str]:
    """拿掉還沒量座標的手機（NOT_MEASURED），每台記一行；回傳剩下的。在連手機（reachable）之前呼叫。"""
    for n in want:
        if n in NOT_MEASURED:
            log(f"[{n}] {NOT_MEASURED[n]}，這次不用這台")
    return [n for n in want if n not in NOT_MEASURED]


def check_args(args: List[str]) -> None:
    CLI.check(args, ("--phones", "--only"), ("--once", "--recheck"))


def main() -> None:
    check_args(sys.argv[1:])
    once = "--once" in sys.argv
    RECHECK[0] = "--recheck" in sys.argv
    if "--only" in sys.argv:
        ONLY[0] = sys.argv[sys.argv.index("--only") + 1]
    # 2026-11-23 起各腳本可以同時跑在不同裝置上（裝置鎖、帳號鎖），只有改暱稱要獨佔
    if subprocess.run(["pgrep", "-f", "rename_accounts.py"], capture_output=True).returncode == 0:
        log("改暱稱正在跑（會改帳號資料夾），這次不啟動")
        return
    os.makedirs(OUT, exist_ok=True)
    if MSCTL_DIR not in sys.path:
        sys.path.insert(0, MSCTL_DIR)
    if os.path.exists(STOPFILE):
        os.remove(STOPFILE)

    def watch():
        while not STOP.is_set():
            if os.path.exists(STOPFILE):
                log("收到停止")
                STOP.set()
            time.sleep(1)
    threading.Thread(target=watch, daemon=True).start()
    want = sys.argv[sys.argv.index("--phones") + 1].split(",") if "--phones" in sys.argv else list(SMALLS)
    want = drop_not_measured(want)
    if not want:                           # 只指定了還沒量的手機（NOT_MEASURED）：什麼都不做就結束
        log(R.end_line("英雄神殿檢查結束：" + ("；".join(NOT_MEASURED.values()) or "沒有指定手機") + "。請改用 --phones " + ",".join(n for n in SMALLS if n not in NOT_MEASURED)))
        return
    phones = [n for n in SMALLS if n in want and R.phone_reachable(n)]
    log(f"===== 英雄神殿檢查開始：{'、'.join(phones) or '沒有手機'}；待檢查 {len(todo())} 個 =====")
    if not phones:
        log(R.end_line("英雄神殿檢查結束：沒有接上手機"))      # 沒有結束行，指揮艙會寫「上次沒有正常結束」
        return
    import msctl
    msctl.sync_pending(log_fn=log)
    threads = []
    for d in R.open_devices(phones, log):
        t = threading.Thread(target=lambda d=d: _guard(d, once), name=d.name)
        threads.append(t)
        t.start()
    for t in threads:
        t.join()
    log(R.end_line("英雄神殿檢查結束"))


def _guard(dev, once):
    try:
        phone_loop(dev, once)
    except Exception as e:
        log(f"[{dev.name}] 未預期的錯誤，全部停止：\n{traceback.format_exc()}")
        R.note_crash(dev.name, e)
        STOP.set()
    finally:
        try:
            dev.close()
        except Exception:
            pass


if __name__ == "__main__":
    main()
