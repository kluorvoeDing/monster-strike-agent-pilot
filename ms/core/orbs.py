"""
小帳寶珠帳本（2026-11-23）。

不另外跑腳本、不多點任何東西：每日腳本（刷羈絆、訓練冒險、簽到領獎、英雄神殿檢查、加好友）換進小帳後，
Device.look() 每看一張畫面就交給這裡；畫面上方的資源列有寶珠數就讀。

資源列（遊戲座標，各裝置 fixture 量過都一樣）：寶珠 y≈0.082、x≈0.85；正下方 y≈0.118 是金幣（有逗號的大數字）。
用金幣當錨點：先找金幣，再找它正上方約 0.036 的純數字，避免把房間暗語「222」之類的數字當成寶珠。
同一個數字連續兩張讀到才算數（防辨識讀錯）。

帳本 orbs.json：{帳號路徑: [{"t", "n", "src", "kind"}...]}
  kind = start（這次換進來第一次讀到）／change（中途變了）／end（存回前最後讀到的）
"""
import fcntl
import json
import os
import re
import time
from typing import Any, Dict, List, Optional

from ms import ROOT as HERE
LEDGER = os.environ.get("MS_ORB_LEDGER") or os.path.join(HERE, "orbs.json")
RANKS = os.environ.get("MS_RANK_FILE") or os.path.join(HERE, "ranks.json")   # 小帳階級（順便讀，2026-11-23）
_RANK = re.compile(r"^\d{1,4}$")
KEEP = 300   # 每個帳號最多留幾筆

_GOLD = re.compile(r"^\d{1,3}(?:,\d{3})+$")
_ORB = re.compile(r"^\d{1,3}(?:,\d{3})*$")


def read_orbs(items: List[Dict[str, Any]]) -> Optional[int]:
    """畫面上方資源列的寶珠數；沒有資源列回 None。"""
    gold = next((i for i in items if _GOLD.match(str(i.get("text", "")).replace(" ", ""))
                 and i["x"] > 0.75 and 0.10 <= i["y"] <= 0.14), None)
    if not gold:
        return None
    orb = [i for i in items if i is not gold and _ORB.match(str(i.get("text", "")).replace(" ", ""))
           and abs(i["x"] - gold["x"]) < 0.06 and 0.025 <= gold["y"] - i["y"] <= 0.05]
    if len(orb) != 1:
        return None
    return int(orb[0]["text"].replace(",", "").replace(" ", ""))


def read_rank(items: List[Dict[str, Any]]) -> Optional[int]:
    """畫面上方中間的「階級」圓圈：字下面那個數字；沒有就回 None。"""
    lab = next((i for i in items if str(i.get("text", "")).replace(" ", "") == "階級"
                and abs(i["x"] - 0.5) < 0.06 and i["y"] < 0.14), None)
    if not lab:
        return None
    num = [i for i in items if _RANK.match(str(i.get("text", "")).replace(" ", ""))
           and abs(i["x"] - lab["x"]) < 0.04 and 0.005 <= i["y"] - lab["y"] <= 0.03]
    return int(num[0]["text"].replace(" ", "")) if len(num) == 1 else None


def save_rank(path: str, rank: int, src: str, file: str = "") -> None:
    file = file or RANKS
    with open(file + ".lock", "a") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        d = load(file)
        d[path] = {"rank": rank, "t": _now(), "src": src}
        tmp = f"{file}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=0)
        os.replace(tmp, file)


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def append(path: str, n: int, src: str, kind: str, ledger: str = "") -> None:
    ledger = ledger or LEDGER
    with open(ledger + ".lock", "a") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        try:
            with open(ledger, encoding="utf-8") as f:
                d = json.load(f)
        except Exception:
            d = {}
        rows = d.setdefault(path, [])
        rows.append({"t": _now(), "n": n, "src": src, "kind": kind})
        del rows[:-KEEP]
        with open(ledger + ".tmp", "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=0)
        os.replace(ledger + ".tmp", ledger)


class OrbWatch:
    """一個帳號換進來到存回／關遊戲之間的寶珠紀錄。"""

    def __init__(self, path: str, src: str, log=None, ledger: str = "", ranks: str = "") -> None:
        self.path, self.src, self.log, self.ledger, self.ranks = path, src, log, ledger, ranks
        self.rank_pending: Optional[int] = None
        self.rank_saved: Optional[int] = None
        self.pending: Optional[int] = None
        self.stable: Optional[int] = None    # 最近一次確認的數字
        self.saved: Optional[int] = None     # 最近一次寫進帳本的數字
        self.team_done = False               # 這次換進來已經存過隊伍小圖

    def feed(self, items: List[Dict[str, Any]]) -> None:
        self._rank(items)
        try:
            v = read_orbs(items)
        except Exception:
            return
        if v is None:
            return
        if v != self.pending:
            self.pending = v
            return
        self.stable = v
        if self.saved is None:
            self._write(v, "start")
        elif v != self.saved:
            if self.log:
                self.log(f"寶珠 {self.saved} → {v}（{self.path}）")
            self._write(v, "change")

    def _rank(self, items: List[Dict[str, Any]]) -> None:
        """階級：連續兩張一樣才記；這次換進來和上次記的不同才寫。"""
        try:
            r = read_rank(items)
            if r is None:
                return
            if r != self.rank_pending:
                self.rank_pending = r
                return
            if r != self.rank_saved:
                self.rank_saved = r
                save_rank(self.path, r, self.src, self.ranks)
        except Exception as e:
            if self.log:
                self.log(f"階級沒記成：{e}")

    def team(self, dev, items: List[Dict[str, Any]]) -> None:
        """選擇隊伍畫面：存隊伍小圖給指揮艙（每次換進來只存一次）。出錯不影響腳本。"""
        if self.team_done or not getattr(dev, "last_png", None):
            return
        try:
            from ms.core import team_snap
            if team_snap.save(dev.last_png, dev.rect, items, self.path, self.src):
                self.team_done = True
                if self.log:
                    self.log(f"存了隊伍小圖（{self.path}）")
        except Exception as e:
            self.team_done = True
            if self.log:
                self.log(f"隊伍小圖沒存成：{e}")

    def finish(self) -> None:
        if self.stable is not None:
            self._write(self.stable, "end")

    def _write(self, v: int, kind: str) -> None:
        self.saved = v
        try:
            append(self.path, v, self.src, kind, self.ledger)
        except Exception as e:
            if self.log:
                self.log(f"寶珠帳本寫入失敗：{e}")


SRC_NAMES = {"farm_bond.py": "刷羈絆", "farm_training.py": "訓練冒險", "gacha_signin.py": "簽到領獎",
             "hero_check.py": "英雄神殿檢查", "friend_links.py": "加好友", "rename_accounts.py": "改暱稱",
             "farm_373.py": "刷關", "farm_library.py": "刷關", "assist.py": "代打",
             "farm_event.py": "活動冒險", "farm_coop.py": "活動連線", "fruit_top10.py": "讀取 TOP10"}


def script_name() -> str:
    import sys
    b = os.path.basename(sys.argv[0] if sys.argv else "")
    return SRC_NAMES.get(b, b or "?")


def begin(dev, path: str, src: str = "") -> None:
    """換進帳號後呼叫：之後 dev.look() 看到的每張畫面都會讀寶珠。"""
    dev.orbs = OrbWatch(path, src or script_name(), log=lambda m: dev.log(f"[{dev.name}] {m}"))


def end(dev) -> None:
    """這個帳號結束（存回前／失敗關遊戲前）呼叫。"""
    w = getattr(dev, "orbs", None)
    dev.orbs = None
    if w:
        w.finish()


# ---------- 指揮艙用 ----------
def load(ledger: str = "") -> Dict[str, List[Dict[str, Any]]]:
    try:
        with open(ledger or LEDGER, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _before(rows: List[Dict[str, Any]], t: str, after: str = "") -> Optional[int]:
    """t 之前最後一筆（要在 after 之後才算數）。"""
    v = None
    for r in rows:
        if r["t"] < t:
            v = r["n"] if r["t"] >= after else None
    return v


def summary(rows: List[Dict[str, Any]], now: Optional[float] = None) -> Dict[str, Any]:
    """一個帳號：目前數量、最後讀到時間、和昨天結束時／7 天前比、48 小時內的減少。"""
    now = now or time.time()
    if not rows:
        return {"n": None}
    today0 = time.strftime("%Y-%m-%d 00:00:00", time.localtime(now))
    week = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now - 7 * 86400))
    since = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now - 48 * 3600))
    cur = rows[-1]["n"]
    yday0 = time.strftime("%Y-%m-%d 00:00:00", time.localtime(now - 86400))
    y, w = _before(rows, today0, after=yday0), _before(rows, week)   # 「比昨天」只跟昨天讀到的比
    drops = []
    for a, b in zip(rows, rows[1:]):
        # kind=baseline：msctl 帳號盤點的舊數字（可能很久以前、也可能讀錯），只當起點，不拿來報減少
        if b["n"] < a["n"] and b["t"] >= since and a.get("kind") != "baseline":
            drops.append({"from": a["n"], "to": b["n"], "t": b["t"], "src": b["src"]})
    return {"n": cur, "seen": rows[-1]["t"], "d_day": None if y is None else cur - y,
            "d_week": None if w is None else cur - w, "drops": drops}
