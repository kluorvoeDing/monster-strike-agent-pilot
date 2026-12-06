"""
每批打完的檢討（2026-12-01，使用者規定：每批都要檢討打法，不能只報告過關）。只讀 shot_log 的紀錄。

  python3 battle_review.py                  最近一批（根目錄 shim 會轉發到本檔）
  python3 battle_review.py --since 20261201-090000
  python3 -m ms.battle.review [--since ...] 直接跑實體檔，結果相同

只寫量得到的：打了什麼、為什麼改用備用目標、位置和回合怎麼知道的、哪些發可以拿來看效果。
「敵人變少」只比出手前和球停下、敵人行動前（end）的同一關畫面；換關、重拉、看不到的都不算。
「清完一關」另外算：這一發之後（下一顆出手前）BATTLE 的數字剛好加 1，才算這一發清掉的。
敵人反而變多代表辨識有誤，比例高就寫明不能用。**不拿來宣稱哪種打法比較好**：那要同一關、同隊伍、同台數交錯打。
"""
import collections
import json
import os
import sys
from typing import Any, Dict, List, Optional

from ms import ROOT as HERE
sys.path.insert(0, HERE)
from ms.battle import shot_log  # noqa: E402

GAP_S = 1800             # 兩發隔這麼久，就算不同批
MIN_COMPARE = 10         # 可以比較的發數少於這個，不看效果
BAD_RATIO = 0.10         # 敵人反而變多的比例超過這個，這批的敵人數不能用


def load_rows(path: str = "") -> List[Dict[str, Any]]:
    path = path or os.path.join(shot_log.DIR, shot_log.FILE)
    out = []
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if isinstance(r, dict) and isinstance(r.get("t"), (int, float)):
                    out.append(r)
    except OSError:
        pass
    return sorted(out, key=lambda r: r["t"])


def last_batch(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    i = len(rows)
    while i > 0 and (i == len(rows) or rows[i]["t"] - rows[i - 1]["t"] <= GAP_S):
        i -= 1
    return rows[i:]


def effect(r: Dict[str, Any]) -> Optional[int]:
    """這一發讓畫面上的敵人少了幾隻；不能比的回 None。"""
    end = r.get("end") or {}
    if not r.get("sure") or r.get("blind") or len(r.get("pulls") or []) != 1 or "enemies" not in end or not r.get("enemies"):
        return None
    if not end["enemies"]:
        return None              # 可能是清關或特效蓋住，分不出來
    return len(r["enemies"]) - len(end["enemies"])


def cleared(r: Dict[str, Any]) -> bool:
    """這一發清完一關：確定是自己射的、沒有重拉，球停下時已經看不到敵人，下一顆出手前的關卡數字剛好加 1，
    而且下一顆就是接著的那一顆（中間有別顆出手的話，分不出是誰清的）。"""
    a, b = r.get("battle"), (r.get("after") or {}).get("battle")
    if not isinstance(r.get("me"), int) or (r.get("after") or {}).get("turn") != r["me"] % 4 + 1:
        return False
    return (bool(r.get("sure")) and not r.get("blind") and len(r.get("pulls") or []) == 1 and isinstance(a, int) and isinstance(b, int)
            and b == a + 1 and "enemies" in (r.get("end") or {}) and not r["end"]["enemies"])


def review(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    """一批的檢討：{shots, games, kinds, fallback, src, turn, repull, effect, todo}。"""
    count = lambda f: dict(collections.Counter(x for x in map(f, rows) if x).most_common())
    reasons: collections.Counter = collections.Counter()
    for r in rows:
        for w in (r.get("fallback") or "").split("；"):
            if w:
                reasons[w] += 1
    eff = [e for e in map(effect, rows) if e is not None]
    more = sum(e < 0 for e in eff)
    out: Dict[str, Any] = {
        "shots": len(rows), "games": len({(r.get("dev"), r.get("run")) for r in rows}),
        "stages": count(lambda r: r.get("stage")),
        "kinds": count(lambda r: shot_log.KIND_NAME.get(r.get("kind"), "")),
        "unexplained": sum(1 for r in rows if not r.get("kind")),
        "fallback": dict(reasons.most_common(4)), "fallback_n": sum(1 for r in rows if r.get("fallback")),
        "src": count(lambda r: (r.get("src") or {}).get(str(r.get("me")))),
        "turn": count(lambda r: r.get("turn_how")),
        "cleared": sum(map(cleared, rows)),
        "repull": sum(1 for r in rows if len(r.get("pulls") or []) > 1),
        "effect": {"n": len(eff), "less": sum(e > 0 for e in eff), "same": sum(e == 0 for e in eff), "more": more,
                   "usable": len(eff) >= MIN_COMPARE and more <= BAD_RATIO * len(eff)},
    }
    n, todo = max(1, len(rows)), []
    if out["unexplained"]:
        todo.append(f"有 {out['unexplained']} 發沒有寫打什麼目標，要查是哪個程式射的")
    if out["fallback_n"] > 0.1 * n and reasons:
        todo.append(f"{out['fallback_n'] / n:.0%} 的發數用了備用目標，最常見：{reasons.most_common(1)[0][0]}")
    if out["repull"] > 0.1 * n:
        todo.append(f"{out['repull'] / n:.0%} 的發數有重拉，要看是沒射出去，還是球還在飛就再拉")
    if out["turn"].get("橘色條", 0) > 0.2 * n:
        todo.append(f"{out['turn']['橘色條'] / n:.0%} 的回合只能靠橘色條判斷，要補圓牌的樣子")
    if not out["effect"]["usable"] and set(out["stages"]) != {"bond"}:      # 刷羈絆不存圖，本來就不看敵人數
        todo.append(f"可以看效果的只有 {len(eff)} 發，樣本不足" if len(eff) < MIN_COMPARE
                    else f"{more}／{len(eff)} 發的敵人反而變多，敵人數不能用來看效果")
    out["todo"] = todo
    return out


def text(r: Dict[str, Any]) -> List[str]:
    """檢討 → 幾行字（日誌和指揮艙都用）。"""
    if not r["shots"]:
        return ["這一批沒有出手紀錄"]
    join = lambda d: "、".join(f"{k} {v}" for k, v in d.items()) or "—"
    e = r["effect"]
    out = [f"{r['shots']} 發（{r['games']} 次戰鬥）：{join(r['kinds'])}",
           f"自己的球位置：{join(r['src'])}；輪到誰：{join(r['turn'])}；重拉 {r['repull']} 發"]
    if r["fallback"]:
        out.append(f"改用備用目標 {r['fallback_n']} 發：{join(r['fallback'])}")
    if r["cleared"]:
        out.append(f"打完就換到下一關：{r['cleared']} 發（王戰打倒最後的 BOSS 不會換關，不算在內）")
    if e["usable"]:
        out.append(f"可以看效果的 {e['n']} 發：敵人變少 {e['less']}、沒變 {e['same']}、變多 {e['more']}")
    return out + [f"下一批要處理：{t}" for t in r["todo"]]


def log_batch(since: float, log: Any) -> None:
    """收工前把這一批的檢討寫進日誌；指揮艙讀「檢討：」開頭的行（web_console.run_summary）。"""
    for line in batch_text(since):
        log(f"檢討：{line}")


def batch_text(since: float) -> List[str]:
    """since（時間戳）之後這一批的檢討文字。出錯回說明，不影響收工。"""
    try:
        # 只看這支程式自己打的（pid）：同時在跑的別支腳本不能混進來
        return text(review([r for r in load_rows() if r["t"] >= since and r.get("pid") == os.getpid()]))
    except Exception as ex:
        return [f"檢討失敗：{type(ex).__name__}: {ex}"]


if __name__ == "__main__":
    all_rows = load_rows()
    if "--since" in sys.argv:
        s = sys.argv[sys.argv.index("--since") + 1]
        picked = [r for r in all_rows if str(r.get("run", "")) >= s]
    else:
        picked = last_batch(all_rows)
    print("\n".join(text(review(picked))))
