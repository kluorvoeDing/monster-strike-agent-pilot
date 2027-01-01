"""
讀隊伍第一位角色的 TOP10 果實組合（「大家的英雄之力」→ 組合），寫進 fruit_top10_status.json 給刷神殿挑果實用。

  python3 fruit_top10.py --device iphone8 --account "1 羈絆主力/A11 (771011168)"
  python3 fruit_top10.py --device iphone8 --account "..." --keep-phone-save     沿用手機上現在的存檔（規則和 farm_event.py 一樣）
  停止：touch fruit_top10.stop

- 換帳號、裝置鎖、帳號鎖、暱稱核對、收尾存回都和 farm_event.py 同一套；只走到「選擇隊伍」頁，不出擊、不花體力、不換隊伍、不點道具。
  看的是手機上現在選好的隊伍的第一位（關卡檔 stages/temple_gensei.json 有寫 team 才核對）。
- 畫面判斷和點的位置在 ms/screens/fruit_top10.py；認不出就停（關遊戲、不存回）。
- 結果：{"<帳號完整路徑>": {"time", "character", "team", "face"（第一位的頭像，刷到就選出擊前核對用）, "equipped", "sets": [[種類,...]]（照名次）, "raw": [讀不準而丟掉的名次]}}；只改這個帳號。
"""
import fcntl
import json
import os
import sys
import threading
import time
from typing import Any, Dict, List, Optional

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import account_runner as R  # noqa: E402
import farm_event as FE  # noqa: E402
from bond_devices import GAME_RECTS  # noqa: E402
from ms.battle import loop as F  # noqa: E402
from ms.battle.loop import RoundFailed  # noqa: E402
from ms.core import cli as CLI  # noqa: E402
from ms.screens import event as E  # noqa: E402
from ms.screens import fruit as FR  # noqa: E402
from ms.screens import fruit_top10 as TP  # noqa: E402

LOG = os.path.join(HERE, "fruit_top10.log")
STOPFILE = os.path.join(HERE, "fruit_top10.stop")
STATUS_NAME = FR.TOP10_NAME                      # 檔名符合 .gitignore 的 *_status.json
STAGE = "temple_gensei"                          # 借這一關的導航走到隊伍頁
TIMEOUT_S = 300

STOP = threading.Event()
log = R.make_log(LOG)


def stopped() -> bool:
    return STOP.is_set() or os.path.exists(STOPFILE)


# ---------- 結果檔 ----------
def status_path() -> str:
    return os.path.join(FR.data_dir(), STATUS_NAME)


def save_result(key: str, res: Dict[str, Any]) -> None:
    """只換掉這個帳號的那一筆。原本的檔案讀不出來就丟 ValueError，不覆蓋。"""
    if not res.get("sets"):
        raise ValueError("沒有讀到任何組合")
    path = status_path()
    with open(path + ".lock", "w") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        try:
            with open(path, encoding="utf-8") as f:
                d = json.load(f)
        except FileNotFoundError:
            d = {}
        if not isinstance(d, dict):
            raise ValueError(f"{path} 內容不對，沒有覆蓋")
        d[key] = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "character": res["character"], "team": res.get("team") or "", "face": res.get("face") or "", "equipped": res.get("equipped") or [], "sets": res["sets"], "raw": res["raw"]}
        tmp = f"{path}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)


# ---------- 一個帳號 ----------
class Named(FE.NameFirst):
    """暱稱核對無誤才往下走（FE.NameFirst）；不是沿用手機存檔時，原因的字改掉，免得看日誌誤會。"""

    def __init__(self, name: str, kept: bool, dev: Any, account: str) -> None:
        super().__init__(TP, name, (lambda: dev.m.confirm_account(account)) if kept else None, {}, dev.name)
        self._kept = kept

    def step(self, screen: str, items: List[Dict[str, Any]], mem: Dict[str, Any]) -> Dict[str, Any]:
        act = super().step(screen, items, mem)
        return act if self._kept else dict(act, why=act["why"].replace("沿用手機上的存檔：", "核對帳號："))


def read_top10(dev: Any, account: str, name: str, kept: bool, got: Dict[str, Any]) -> Dict[str, Any]:
    """走到角色頁、讀完、回主選單。回傳讀到的結果（讀完、寫檔後也放進 got）；任何一步不對丟 RoundFailed。"""

    def on_read(res: Dict[str, Any]) -> None:
        save_result(account, res)
        got.update(res)
        log(f"[{dev.name}] TOP10（{res.get('team') or '？'} 第一位 {res['character']}，裝著 {'、'.join(res.get('equipped') or []) or '沒讀到'}）：" + "；".join("＋".join(s) for s in res["sets"])
            + (f"。丟掉：{'；'.join(res['raw'])}" if res["raw"] else ""))

    acc = {"target": dict(E.STAGES[STAGE], id="fruit_top10"), "key": account, "resume_risk": FE.last_risky(account), "name_ok": False,
           "same_name": lambda shown: F.same_name(shown, name), "png": lambda: dev.last_png, "rect": GAME_RECTS[dev.name], "on_read": on_read}
    r = F.play_stage(dev, acc, name, screens=Named(name, kept, dev, account), timeout_s=TIMEOUT_S, stopped_fn=stopped, log_fn=log)
    if stopped():
        raise RoundFailed("已停止")
    if r != "done" or not got:
        raise RoundFailed(f"沒有讀完（{r}）")
    return got


def small_run(dev: Any, account: str, keep_phone_save: bool) -> None:
    """換到這個帳號 → 讀 → 存回＋同步；失敗關遊戲、不存回。帳號上次打完的狀態（event_ledger）不動。"""
    name = FE.account_name(account, True)
    given = {"n": 0}
    done: Dict[str, Any] = {}            # 讀完、已經寫檔（回主選單的路上還是可能失敗）

    def claim() -> Optional[Dict[str, Any]]:
        given["n"] += 1
        return {"path": account, "name": name, "if_changed": "keep" if keep_phone_save else "stop"} if given["n"] == 1 else None

    def on_fail(rec: Dict[str, Any], e: Exception) -> str:
        if not getattr(e, "untouched", False):         # untouched：手機上的存檔沒有覆蓋，原因由 runner 記
            log(f"[{dev.name}] 失敗：{e}（關遊戲、不存回）")
            R.note_end(dev.name, f"TOP10 {'已經讀完並寫檔，但沒有回到主選單、沒有存回' if done else '沒有讀完'}：{e}")
            if rec.get("phone_save_kept"):
                log(f"[{dev.name}] 手機上的存檔沒有被覆蓋，也還沒存回；下次要繼續沿用，一樣要加 --keep-phone-save")
        return "fatal"

    R.run_small_accounts(dev, claim=claim, release=lambda rec, ok: None, unclaim=lambda rec: given.update(n=0),
                         play=lambda d, rec: read_top10(d, rec["path"], rec["name"], bool(rec.get("phone_save_kept")), done),
                         on_ok=lambda rec, res: log(f"[{dev.name}] 帳號 {rec['path']} 完成：讀到 {len(res['sets'])} 組"), on_fail=on_fail,
                         log=log, stopped=stopped, stop_all=STOP.set, once=True, limit=1, expected=(RoundFailed,))


# ---------- 啟動 ----------
def refusal(dev_name: str, account: str) -> str:
    """不能跑的原因；可以回空字串。"""
    if dev_name not in FR.FRUIT_DEVICES:
        return f"角色頁和 TOP10 的位置只在 {'、'.join(FR.FRUIT_DEVICES)} 量過，{dev_name} 還不能用"
    if STAGE not in E.STAGES or E.STAGES[STAGE]["source"] != "temple":
        return f"關卡檔 stages/{STAGE}.json 讀不到，不知道怎麼走到隊伍頁"
    pend = FR.pending_get(account)
    if pend:
        return f"這個帳號的英雄果實還沒選完（{pend.get('why')}），登入會先跳果實頁；請先用刷神殿選完，或自己選完再清標記"
    return ""


def main() -> None:
    args = sys.argv[1:]
    CLI.check(args, ("--device", "--account"), (CLI.KEEP,))
    if "--account" not in args:
        raise SystemExit("要用 --account 指定帳號的完整路徑。沒有啟動")
    account = args[args.index("--account") + 1]
    dev_name = args[args.index("--device") + 1] if "--device" in args else "iphone8"
    FE.account_name(account, True)
    bad = refusal(dev_name, account)
    if bad:
        raise SystemExit(f"{bad}。沒有啟動")
    if os.path.exists(STOPFILE):
        os.remove(STOPFILE)
    log(f"===== 讀 TOP10 開始：{dev_name}，帳號 {account} =====")
    got = R.open_devices([dev_name], log)
    if not got:
        log("===== 讀 TOP10 結束（裝置被佔用或連不上） =====")
        return
    dev = got[0]
    try:
        R.sync_before(log)
        th = threading.Thread(target=R.guarded(small_run, log), args=(dev, account, CLI.KEEP in args), daemon=True)
        th.start()
        try:
            while th.is_alive():
                if os.path.exists(STOPFILE):
                    STOP.set()
                time.sleep(0.5)
        except KeyboardInterrupt:
            STOP.set()
            th.join(15)
    finally:
        try:
            dev.close()
        except Exception as e:
            log(f"[{dev_name}] 收尾：{e}")
    log(R.end_line("讀 TOP10 結束"))


if __name__ == "__main__":
    main()
