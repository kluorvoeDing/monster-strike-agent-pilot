"""
全自動 SS 的三段設定（2026-12-11）：唯一的正規化工具，所有讀 ss 設定的地方都用這裡。

模式：
  off     不自動放 SS
  stage1  第一段 OK 亮了就放（原本的「開」）
  stage2  等第二段 OK（有兩段 SS 的角色）才放

存檔／傳給呼叫端的值（field）只會是三種之一，和舊程式完全相容：
  off → False、stage1 → True、stage2 → "stage2"
ms/battle/ss.py（2026-12-13 起）用 normalize(值, default="off") 分三段：stage2 只在隊伍列 hud 連續兩張看到黃字 OK（ok2）才放。
舊的讀法（bool(ss)、ss is not False、JS 的 ss !== false）讀到 "stage2" 都當成開；
off 一定寫成 false（字串 "off" 會被舊的 bool() 當成開，所以絕不寫進檔案）。
讀檔：false → off、true → stage1、沒寫（None）→ default（預設 stage1，和以前「沒寫＝開」一樣）。
"""
from typing import Any, Optional, Union

MODES = ("off", "stage1", "stage2")
ZH = {"off": "不放", "stage1": "1 段就放", "stage2": "等 2 段"}
DEFAULT = "stage1"
LEGACY_ON = ("on", "true", "yes", "1")      # normalize 才收（parse 仍嚴格，API 不收這些）
LEGACY_OFF = ("false", "no", "0", "")


def parse(v: Any) -> Optional[str]:
    """嚴格版（給 API 驗證）：bool 或三個模式字串（前後空白、大小寫不分）→ 模式；其他（含 1、"true"、None）→ None。"""
    if v is True:
        return "stage1"
    if v is False:
        return "off"
    if isinstance(v, str):
        s = v.strip().lower()
        if s in MODES:
            return s
    return None


def normalize(v: Any, default: str = DEFAULT) -> str:
    """寬鬆版（給讀檔）：parse 認得就用它；數字 0 → off、其他整數 → stage1（和舊的 bool() 讀法一樣，2026-12-13：
    手改檔案寫 "ss": 0 不能被當成開）；字串 "on"／"true"／"yes"／"1" → stage1，"false"／"no"／"0"／"" → off；
    沒寫（None）或認不得 → default。"""
    m = parse(v)
    if m is not None:
        return m
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return "off" if v == 0 else "stage1"
    if isinstance(v, str):                   # 舊的手寫值照以前 bool()／常識讀（2026-12-13 審查）："" 是 off
        s = v.strip().lower()
        if s in LEGACY_ON:
            return "stage1"
        if s in LEGACY_OFF:
            return "off"
    return default if default in MODES else DEFAULT


def to_field(mode: Any) -> Union[bool, str]:
    """模式 → 存檔／傳給呼叫端的值：off → False、stage1 → True、stage2 → "stage2"（舊程式讀成開）。"""
    m = normalize(mode)
    return False if m == "off" else (True if m == "stage1" else "stage2")


def from_config(d: Any, key: str = "ss", missing: str = DEFAULT) -> str:
    """從設定檔（dict）讀 ss 的模式（2026-12-13 統一）：沒這個鍵 → missing（預設 stage1＝沒寫就開）；
    明寫 null（None）→ off（和舊的 bool(None) 一樣是關）；其他值 → normalize。關卡檔、刷羈絆、指揮艙都用這個。"""
    if not isinstance(d, dict) or key not in d:
        return missing if missing in MODES else DEFAULT
    return "off" if d[key] is None else normalize(d[key])


def enabled(v: Any, default: str = DEFAULT) -> bool:
    """這個設定（模式或欄位值）是不是會自動放 SS（stage1、stage2 都算）。"""
    return normalize(v, default) != "off"
