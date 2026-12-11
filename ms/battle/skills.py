"""
球的能力代碼（2026-12-11）：唯一的常數表。關卡檔、tactics.ball_kind、planner.terrain_policy 都從這裡拿，不再各自寫白名單。

兩種能力：
- 無視型（ignore）：碰到對應地形完全沒事——不扣分、不擋路、不改路線。
  gravity 反重力、dw 反傷害壁、warp 反傳送（傳送洞）、block 反方塊、wall 反轉送牆、fly 飛行（不會踩到地雷）；
  保留（還沒有地形會用到）：decel 反減速壁、anti_mc 反魔法陣。
- 增益型（buff）：碰到對應地形反而變強（planner.terrain_policy 的 damage_buff／speed_buff）。
  ms 掃雷（マインスイーパー：撿起地雷，之後打敵人增傷；舊代碼 "mine" 自動換成 ms）、super_ms 超掃雷（開場就帶滿 4 個）、
  super_dw 超反傷害壁（碰過傷害壁之後打敵人增傷）、super_gravity 超反重力（第一次進重力圈加速、路程變長）、
  super_warp 超反傳送（物理和反傳送一樣，增益部分目前不模擬）；
  保留：super_decel 超反減速壁、super_wall 超反轉送牆、mc_boost 魔法陣增益。

關卡檔 route.skills：[[第 1 顆], [第 2 顆], [第 3 顆], [第 4 顆]]（球號 1st～4th 的順序＝出手順序；四人房就是 1P～4P，
兩人房房主是第 1、3 顆）。單人和連線共用；沒寫＝四顆都沒有能力（和以前完全一樣）。
認不得的代碼丟掉，每個代碼只寫一次警告（logging），不會讓程式停下來。
"""
import logging
from typing import Any, Iterable, List, Sequence, Tuple

IGNORE = ("gravity", "dw", "warp", "block", "wall", "fly")
IGNORE_RESERVED = ("decel", "anti_mc")
BUFF = ("ms", "super_ms", "super_dw", "super_gravity", "super_warp")
BUFF_RESERVED = ("super_decel", "super_wall", "mc_boost")
KNOWN = IGNORE + IGNORE_RESERVED + BUFF + BUFF_RESERVED
ALIASES = {"mine": "ms"}          # 舊代碼：「反地雷」其實就是掃雷（踩到會撿起來）
ZH = {"gravity": "反重力", "dw": "反傷害壁", "warp": "反傳送", "block": "反方塊", "wall": "反轉送牆", "fly": "飛行",
      "decel": "反減速壁", "anti_mc": "反魔法陣", "ms": "掃雷", "super_ms": "超掃雷", "super_dw": "超反傷害壁",
      "super_gravity": "超反重力", "super_warp": "超反傳送", "super_decel": "超反減速壁", "super_wall": "超反轉送牆",
      "mc_boost": "魔法陣增益"}
SLOTS = 4

_log = logging.getLogger(__name__)
_warned: set = set()


def _warn_once(code: Any) -> None:
    key = repr(code)
    if key in _warned:
        return
    _warned.add(key)
    _log.warning("認不得的球能力代碼 %s，已忽略（認得的：%s；舊代碼 mine＝ms）", key, "、".join(KNOWN))


def normalize(skills: Any) -> Tuple[str, ...]:
    """任何輸入 → 認得的能力代碼 tuple（保留第一次出現的順序、去重）。
    字串前後空白、大小寫不分；"mine" → "ms"；認不得的（含不是字串的）丟掉並警告一次；不是清單／tuple 的整個當成沒有能力。
    單一字串當成一個代碼（避免 "ms" 被拆成 "m"、"s"）。"""
    if skills is None:
        return ()
    if isinstance(skills, str):
        skills = (skills,)
    if not isinstance(skills, (list, tuple, set, frozenset)):
        _warn_once(skills)
        return ()
    out: List[str] = []
    for s in skills:
        if not isinstance(s, str):
            _warn_once(s)
            continue
        c = s.strip().lower()
        c = ALIASES.get(c, c)
        if c not in KNOWN:
            _warn_once(s)
            continue
        if c not in out:
            out.append(c)
    return tuple(out)


def normalize_slots(v: Any) -> List[List[str]]:
    """關卡檔的 skills（每顆一個清單）→ 剛好 4 個清單，每個都 normalize 過。不是清單的格當成沒有能力。"""
    rows = list(v) if isinstance(v, (list, tuple)) else []
    return [list(normalize(sk)) if isinstance(sk, (list, tuple)) else [] for sk in (rows + [[]] * SLOTS)[:SLOTS]]


def has(skills: Iterable[str], *codes: str) -> bool:
    """skills（已 normalize）裡有任一個 codes。"""
    s = set(skills or ())
    return any(c in s for c in codes)


def zh(skills: Sequence[str]) -> str:
    return "、".join(ZH.get(s, s) for s in skills)
