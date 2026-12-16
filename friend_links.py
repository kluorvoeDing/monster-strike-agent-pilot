"""
B 系列小帳（2 羈絆養成）向主帳、副帳送好友申請：用好友連結，不用搜尋 ID。

流程（2026-11-19 使用者在 iPhone 8 示範 B49 搜尋好友；同日實測連結：recordings/b_friend_1119）：
  換帳號 → 開遊戲到主選單（暱稱要對）→ uiopen 主帳連結 → 遊戲跳出「好友申請／要向此玩家提出好友邀請嗎？」
  → 確認窗裡的 ID 是主帳才點「是」→ 連線中、確認窗消失＝送出 → 同樣做副帳。
確認窗 ID 不對、點了「是」沒消失、跳出沒看過的彈窗（已申請、好友已滿…）→ 不點、這個帳號停下來留截圖。
只送申請；主帳、副帳那邊要另外按同意。

用法：
  python3 friend_links.py                    小帳手機有接的都用（iPhone XS 座標尚未量測，先跳過）
  python3 friend_links.py --phones iphone8   只用指定手機
  python3 friend_links.py --once             每台只做 1 個帳號（實測用）
  python3 friend_links.py --only "2 羈絆養成/B01 (640185699)"   只做這一個
停止：建立 friend_links.stop 檔。
手機上有還沒存回的變動（例如你手動換了隊伍）：那一台停下來，不覆蓋、不換下一個帳號。
"""
import datetime
import json
import os
import subprocess
import sys
import threading
import time
import traceback
from typing import Any, Dict, List, Optional

import account_runner as R
import bond_screens as S
from bond_devices import MSCTL_DIR, open_device
from ms.core import cli as CLI

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("MS_CONSOLE_DATA") or HERE
LEDGER = os.path.join(DATA, "friend_links_ledger.json")
LOG = os.path.join(DATA, "friend_links.log")
STOPFILE = os.path.join(DATA, "friend_links.stop")
ACCOUNTS_JSON = os.path.join(MSCTL_DIR, "accounts.json")
TW = datetime.timezone(datetime.timedelta(hours=8))
SMALLS = ("iphone8", "iphonexs")      # 2026-12-16 iPhone XS 取代 iPhone 7
# iPhone XS（375×812）還沒在這支腳本實測：底部分頁已量（S.tab_bar：XS 點 y 0.909、標籤搜尋 y0 0.93，tools/test_xs_layout_nav.py），
# 好友申請確認窗有 XS 截圖（xs_1216/friend_req_dialog）但開連結→送出整段還沒在 XS 跑過。
# 開始前就把 XS 拿掉、不 ssh、不點；其他手機照常。TODO(XS): 整場實跑過再拿掉
NOT_MEASURED = {"iphonexs": "XS 座標尚未量測：B 系列加好友只在 iPhone 7／8（375×667）實測過，不能在 iPhone XS 上跑"}
GROUP = "2 羈絆養成"
ROUND_TIMEOUT_S = 240
TARGETS = (   # (名稱, ID, 好友連結)
    ("主帳", "478156812", "https://monsterstrike-app.onelink.me/NwZE/zxtiqzb4"),
    ("副帳", "163089851", "https://monsterstrike-app.onelink.me/NwZE/ja67q1q9"),
)
ASK = "要向此玩家提出好友邀請"
DIALOG_WAIT_LOOKS = 10     # 開連結後最多看幾張等確認窗
YES_WAIT_LOOKS = 6         # 點「是」後最多看幾張等確認窗消失

STOP = threading.Event()
_lock = threading.Lock()
CLAIMED: set = set()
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


def ledger_mark(rec: Dict[str, Any], status: str, **kw: Any) -> None:
    with _lock:
        led = load_json(LEDGER, {})
        led[rec["path"]] = dict(status=status, name=rec.get("name"),
                                time=datetime.datetime.now(TW).strftime("%Y-%m-%d %H:%M:%S"), **kw)
        tmp = LEDGER + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(led, f, ensure_ascii=False, indent=1)
        os.replace(tmp, LEDGER)


def todo() -> List[Dict[str, Any]]:
    acc = load_json(ACCOUNTS_JSON, {})
    led = load_json(LEDGER, {})
    if ONLY[0]:
        return [v for k, v in acc.items() if k == ONLY[0]]
    return sorted((v for k, v in acc.items() if k.split("/")[0] == GROUP
                   and led.get(k, {}).get("status") != "sent"), key=lambda v: v["path"])


def claim(tried: Dict[str, int]) -> Optional[Dict[str, Any]]:
    with _lock:
        for r in todo():
            if r["path"] not in CLAIMED and tried.get(r["path"], 0) < 1:
                CLAIMED.add(r["path"])
                return r
    return None


# ---------- 畫面判斷（純函式，tools/test_friend_links_nav.py 用真實截圖測） ----------
IOS_HOME_LABELS = {"時鐘", "工具程式", "檔案", "Sileo", "尋找", "設定", "相機", "照片", "怪物彈珠"}
TAB_Y = 0.95     # 底部分頁的點擊 y（iPhone 7／8 的值；每台的值看 S.tab_bar，mem["dev"]）


def digits(s: str) -> str:
    return "".join(c for c in s if c.isdigit())


def screen_of(items: List[S.Item]) -> str:
    txt = "".join(S.norm(i["text"]) for i in items)
    base = S.classify(items)
    if base == "danger":
        return "danger"
    if ASK in txt:
        return "friend_req"
    if "已在您的好友列表中" in txt and S.ok_button(items):   # 11/19 B44：本來就是好友
        return "already_friend"
    if "提出好友申請了" in txt and S.ok_button(items):   # 點「是」後的成功回覆：「完成申請／已向 X 提出好友申請了！〔OK〕」
        return "req_done"
    if sum(1 for i in items if S.norm(i["text"]) in IOS_HOME_LABELS) >= 2:
        return "ios_home"
    return base


def dialog_ids(items: List[S.Item]) -> List[str]:
    """確認窗裡的 ID（窗在 y 0.35～0.70；後面卡片的 ID 在 0.30，不算）。"""
    return [digits(i["text"]) for i in items if 0.35 <= i["y"] <= 0.70 and "ID" in i["text"].upper()]


def link_step(items: List[S.Item], mem: Dict[str, Any]) -> S.Action:
    """kind 多一種 open_url（url 欄位）。mem["idx"]：正在處理 TARGETS 第幾個。"""
    sc = screen_of(items)
    mem["screen"] = sc
    idx = mem.setdefault("idx", 0)
    while idx < len(TARGETS) and TARGETS[idx][0] in mem.get("skip", ()):   # 上次已送出的對象不再送
        idx = mem["idx"] = idx + 1
    txt = "".join(S.norm(i["text"]) for i in items)
    if sc == "danger":
        return S.stop("危險畫面（寶珠／購買／接關）：不點、全部停止", fatal=True)
    if idx >= len(TARGETS):
        return {"kind": "done", "why": "主帳、副帳的好友申請都送出了"}
    who, tid, url = TARGETS[idx]

    if sc == "already_friend":   # 本來就是好友：和送出成功一樣處理（按 OK、換下一個對象）
        if mem.get("yes_tapped"):
            mem["already"] = mem.get("already", []) + [who]
        sc = "req_done"
    if sc == "req_done":
        ok = S.ok_button(items)
        if mem.get("yes_tapped"):
            mem.setdefault("sent", []).append(who)
            mem["idx"] = idx + 1
            for k in ("yes_tapped", "yes_taps", "yes_prev", "yes_looks", "settled", "link_opened", "dialog_looks", "home_streak"):
                mem.pop(k, None)
            while mem["idx"] < len(TARGETS) and TARGETS[mem["idx"]][0] in mem.get("skip", ()):
                mem["idx"] += 1
            mem["ack_fade"] = 2
            return S.tap(ok, f"{who}：完成申請，OK")
        if mem.get("ack_fade", 0) > 0:
            mem["ack_fade"] -= 1
            return S.wait("完成申請：已按 OK，等視窗淡出")
        mem["ack_taps"] = mem.get("ack_taps", 0) + 1
        if mem["ack_taps"] > 3:
            return S.stop("完成申請視窗按了 OK 還關不掉")
        mem["ack_fade"] = 2
        return S.tap(ok, "完成申請：OK")
    mem.pop("ack_fade", None)

    if mem.get("yes_tapped"):
        # 點過「是」：等確認窗消失（中間會有「連線中」）
        if sc == "friend_req" or "連線中" in txt:
            mem["yes_looks"] = mem.get("yes_looks", 0) + 1
            if sc == "friend_req" and mem["yes_looks"] >= 3 and mem.get("yes_taps", 1) < 2:
                # 11/19 B01：確認窗還在放大時就點了，沒點到；窗停穩後再點一次（最多兩次）
                mem.pop("yes_tapped", None)
                mem["yes_looks"] = 0
                mem.pop("yes_prev", None)
            elif mem["yes_looks"] > YES_WAIT_LOOKS:
                return S.stop(f"{who}：點了「是」確認窗一直沒消失")
            else:
                return S.wait(f"{who}：已點「是」，等送出")
        if S.ok_button(items) or sc in ("popup", "info_popup", "conn_error", "app_error"):
            return S.stop(f"{who}：點了「是」之後跳出沒看過的彈窗，不點、停下來看")
        if sc not in ("home", "menu_other"):
            mem["yes_looks"] = mem.get("yes_looks", 0) + 1
            mem["settled"] = 0
            if mem["yes_looks"] > YES_WAIT_LOOKS + 4:
                return S.stop(f"{who}：點了「是」之後畫面一直沒停穩")
            return S.wait(f"{who}：確認窗消失，等畫面停穩（看有沒有彈窗）")
        mem["settled"] = mem.get("settled", 0) + 1
        if mem["settled"] < 2:      # 連續兩張停穩又沒有彈窗才算送出（錯誤彈窗可能晚一張才出現）
            return S.wait(f"{who}：確認窗消失，再看一張確定沒有彈窗")
        mem.setdefault("sent", []).append(who)
        mem["idx"] = idx + 1
        for k in ("yes_tapped", "yes_taps", "yes_prev", "yes_looks", "settled", "link_opened", "dialog_looks", "home_streak"):
            mem.pop(k, None)
        while mem["idx"] < len(TARGETS) and TARGETS[mem["idx"]][0] in mem.get("skip", ()):
            mem["idx"] += 1
        if mem["idx"] >= len(TARGETS):
            return {"kind": "done", "why": "主帳、副帳的好友申請都送出了"}
        return S.wait(f"{who}：好友申請已送出")

    if sc == "friend_req":
        if not mem.get("link_opened"):
            return S.stop("還沒開連結就看到好友申請確認窗，不點、停下來看")
        ids = dialog_ids(items)
        if tid not in ids:
            return S.stop(f"{who}：確認窗的 ID（{'、'.join(ids) or '讀不到'}）不是 {tid}，不點", fatal=True)
        yes = next((i for i in items if S.norm(i["text"]) == "是" and 0.65 <= i["y"] <= 0.85 and i["x"] < 0.5), None)
        if not yes:
            return S.wait(f"{who}：確認窗，等「是」出現")
        prev, mem["yes_prev"] = mem.get("yes_prev"), (yes["x"], yes["y"])
        if not prev or abs(prev[0] - yes["x"]) > 0.01 or abs(prev[1] - yes["y"]) > 0.01:
            return S.wait(f"{who}：確認窗還在放大，等停穩")    # 放大中點「是」會落空（11/19 B01）
        mem["yes_tapped"] = True
        mem["yes_taps"] = mem.get("yes_taps", 0) + 1
        return S.tap(yes, f"{who}好友申請：是（ID {tid}）")

    if mem.get("link_opened"):
        mem["dialog_looks"] = mem.get("dialog_looks", 0) + 1
        if mem["dialog_looks"] > DIALOG_WAIT_LOOKS:
            return S.stop(f"{who}：開了連結一直沒跳出好友申請確認窗")
        return S.wait(f"{who}：開了連結，等確認窗")

    if sc == "home":
        mem["seen_home"] = True
        mem["home_name"] = S.header_name(items, mem.get("dev")) or mem.get("home_name")
        mem["home_streak"] = mem.get("home_streak", 0) + 1
        if mem["home_streak"] < 2:
            return S.wait("主選單：等畫面停穩再開連結")
        mem["link_opened"] = True
        return {"kind": "open_url", "url": url, "why": f"開{who}好友連結（ID {tid}）"}
    mem["home_streak"] = 0

    if sc == "menu_other" and mem.get("seen_home"):
        # 送完第一個後停在別的選單頁（例如搜尋好友）：連結在這裡開也可以，但先回主選單，流程一致
        mem["other_looks"] = mem.get("other_looks", 0) + 1
        if mem["other_looks"] > 6:
            return S.stop("一直回不到主選單")
        tap_y, y0 = S.tab_bar(mem.get("dev"))     # dev 沒給＝iPhone 7／8（0.95, 0.95）
        it = S.find(items, "主選單", y0=y0)
        return S.tap((it["x"] if it else 0.09, tap_y), "底部分頁：主選單")
    if sc == "ios_home":
        mem["ios_looks"] = mem.get("ios_looks", 0) + 1
        if mem["ios_looks"] >= 20:
            return S.stop("遊戲一直沒有開起來（還在 iOS 主畫面）")
        return S.wait("遊戲還沒開起來")
    if sc == "title":
        return S.tap((0.5, 0.55), "標題畫面：點一下開始")
    if sc in ("blank", "unknown") and not mem.get("seen_home"):
        return S.tap((0.5, 0.55), "開場動畫：點中央跳過")
    a = S.common_step(sc, items, mem)
    if a:
        return a
    return S.wait(f"等畫面（{sc}）")


# ---------- 執行 ----------
def run_account(dev, rec: Dict[str, Any]) -> List[str]:
    prev = list(load_json(LEDGER, {}).get(rec["path"], {}).get("to", []))
    mem: Dict[str, Any] = {"skip": prev, "sent": [], "dev": dev.name}   # dev：底部分頁位置每台不同（S.tab_bar）
    rec["_sent"] = mem["sent"]      # 失敗時 on_fail 也記下已送出的對象
    t0 = time.time()
    unknown = 0
    last_tap, same_tap, last_txt = None, 0, None
    while not STOP.is_set():
        if time.time() - t0 > ROUND_TIMEOUT_S:
            dev.keep("friend_timeout")
            raise RuntimeError("超過 4 分鐘還沒送完")
        items = dev.look()
        txt = "".join(S.norm(i["text"]) for i in items)
        unchanged = txt == last_txt
        last_txt = txt
        act = link_step(items, mem)
        unknown = unknown + 1 if mem["screen"] == "unknown" and mem.get("seen_home") else 0
        if unknown >= 15:
            dev.keep("friend_unknown")
            raise RuntimeError("連續 15 次認不出畫面")
        k = act["kind"]
        if k == "stop":
            dev.keep("friend_stop")
            if act.get("fatal"):
                STOP.set()
            raise RuntimeError(act["why"])
        if k == "done":
            shown = mem.get("home_name")
            if not (shown and S.name_matches(shown, rec.get("name") or "")):
                raise RuntimeError(f"主選單的暱稱（{shown}）不是 {rec.get('name')}")
            return prev + mem["sent"]
        if k == "open_url":
            shown = mem.get("home_name")
            if not (shown and S.name_matches(shown, rec.get("name") or "")):
                raise RuntimeError(f"主選單的暱稱（{shown}）不是 {rec.get('name')}，不送申請")
            dev.open_url(act["url"], act["why"])
            time.sleep(2.0)
        elif k == "tap":
            key = (round(act["x"], 2), round(act["y"], 2), act["why"])
            same_tap = same_tap + 1 if (key == last_tap and unchanged) else 0
            last_tap = key
            if same_tap >= 5 and not act["why"].startswith("開場動畫"):
                dev.keep("friend_same_tap")
                raise RuntimeError(f"同一個位置點了 5 次畫面都沒變（{act['why']}）")
            dev.tap(act["x"], act["y"], act["why"])
            time.sleep(1.0)
        else:
            time.sleep(1.0)
    raise RuntimeError("已停止")


def phone_loop(dev, once: bool) -> None:
    tried: Dict[str, int] = {}

    def release(rec: Dict[str, Any], ok: bool) -> None:
        with _lock:
            CLAIMED.discard(rec["path"])

    def on_ok(rec: Dict[str, Any], sent: List[str]) -> Optional[bool]:
        ledger_mark(rec, "sent", to=sent)
        log(f"[{dev.name}] 已送出好友申請（{'、'.join(sent)}）：{rec['path']}")
        return None

    def on_fail(rec: Dict[str, Any], e: Exception) -> str:
        if getattr(e, "untouched", False):       # 手機上的存檔沒有覆蓋、沒送申請：帳本不寫（原因由 runner 記）
            return "fatal"
        tried[rec["path"]] = tried.get(rec["path"], 0) + 1
        log(f"[{dev.name}] 失敗：{e}（關遊戲、不存回）")
        prev = list(load_json(LEDGER, {}).get(rec["path"], {}).get("to", []))
        ledger_mark(rec, "failed", reason=str(e), to=prev + [w for w in rec.get("_sent", []) if w not in prev])
        return "count"

    R.run_small_accounts(dev, claim=lambda: claim(tried), release=release, play=run_account,
                         on_ok=on_ok, on_fail=on_fail, log=log, stopped=STOP.is_set, stop_all=STOP.set, once=once, skip_stale=True)


def drop_not_measured(want: List[str]) -> List[str]:
    """拿掉還沒量座標的手機（NOT_MEASURED），每台記一行；回傳剩下的。在連手機（reachable）之前呼叫。"""
    for n in want:
        if n in NOT_MEASURED:
            log(f"[{n}] {NOT_MEASURED[n]}，這次不用這台")
    return [n for n in want if n not in NOT_MEASURED]


def check_args(args: List[str]) -> None:
    CLI.check(args, ("--phones", "--only"), ("--once",))


def main() -> None:
    check_args(sys.argv[1:])
    once = "--once" in sys.argv
    if "--only" in sys.argv:
        ONLY[0] = sys.argv[sys.argv.index("--only") + 1]
    # 2026-11-23 起各腳本可以同時跑在不同裝置上（裝置鎖、帳號鎖），只有改暱稱要獨佔
    if subprocess.run(["pgrep", "-f", "rename_accounts.py"], capture_output=True).returncode == 0:
        log("改暱稱正在跑（會改帳號資料夾），這次不啟動")
        return
    if MSCTL_DIR not in sys.path:
        sys.path.insert(0, MSCTL_DIR)
    if os.path.exists(STOPFILE):
        os.remove(STOPFILE)

    def watch() -> None:
        while not STOP.is_set():
            if os.path.exists(STOPFILE):
                log("收到停止")
                STOP.set()
            time.sleep(1)
    threading.Thread(target=watch, daemon=True).start()

    want = sys.argv[sys.argv.index("--phones") + 1].split(",") if "--phones" in sys.argv else list(SMALLS)
    want = drop_not_measured(want)
    if not want:                           # 只指定了還沒量的手機（例如 --phones iphonexs）：什麼都不做就結束
        log(R.end_line("B 系列加好友結束：" + "；".join(NOT_MEASURED.values()) + "。請改用 --phones iphone8"))
        return
    phones = [n for n in SMALLS if n in want and R.phone_reachable(n)]
    log(f"===== B 系列加好友開始：{'、'.join(phones) or '沒有手機'}；待處理 {len(todo())} 個 =====")
    if not phones:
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
    led = load_json(LEDGER, {})
    n_ok = sum(1 for r in led.values() if r["status"] == "sent")
    n_fail = sum(1 for r in led.values() if r["status"] == "failed")
    log(R.end_line(f"B 系列加好友結束：已送出 {n_ok}、失敗 {n_fail}、還剩 {len(todo())}"))


def _guard(dev, once: bool) -> None:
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
