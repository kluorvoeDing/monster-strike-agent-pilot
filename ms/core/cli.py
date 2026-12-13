"""
啟動參數的防呆：不認得的參數一律不啟動（2026-12-14）。
打錯字、--help、全形破折號以前會被當成沒寫，照樣開始換帳號；所以每支會動手機的腳本 main() 第一件事就是呼叫 check，
在查別的程式、改檔、開裝置之前就擋下來。
"""
from typing import List, Sequence

DASHES = "-‐‑‒–—―−－"
KEEP = "--keep-phone-save"
KEEP_WHY = (f"{KEEP} 只有單人活動（farm_event.py --account）能用：這支腳本會輪流換很多帳號、或一次換兩台，不知道該沿用哪一份；"
            "請用單人活動指定帳號")


def check(args: Sequence[str], values: Sequence[str] = (), flags: Sequence[str] = (), numbers: Sequence[str] = ()) -> None:
    """values＝後面要接內容的參數，flags＝單獨出現的參數，numbers＝values 裡只能接數字的。
    不認得的參數、缺內容、空白內容、重複、多出來的字，都丟 SystemExit。"""
    usable = f"（可用：{' '.join([*values, *flags]) or '不用參數'}）。沒有啟動"
    seen: List[str] = []
    i = 0
    while i < len(args):
        a = args[i]
        if a == KEEP and KEEP not in flags:
            raise SystemExit(f"{KEEP_WHY}。沒有啟動")
        if a not in values and a not in flags:
            raise SystemExit(f"{'不認得的參數' if a[:1] in tuple(DASHES) else '多出來的字'}：{a or '（空白）'}{usable}")
        if a in seen:
            raise SystemExit(f"{a} 寫了兩次。沒有啟動")
        seen.append(a)
        i += 1
        if a in values:
            v = args[i] if i < len(args) else ""
            if not v.strip() or v[0] in DASHES:
                raise SystemExit(f"{a} 後面要接內容{'，收到 ' + v if v.strip() else ''}。沒有啟動")
            if a in numbers and not (v.isascii() and v.isdigit()):
                raise SystemExit(f"{a} 要是數字，收到 {v}。沒有啟動")
            i += 1


def check_runs(args: Sequence[str]) -> None:
    """只收場數的舊腳本：不給（用預設場數），或剛好一個 1 以上的數字。"""
    if KEEP in args:
        raise SystemExit(f"{KEEP_WHY}。沒有啟動")
    if len(args) > 1 or (args and not (args[0].isascii() and args[0].isdigit() and int(args[0]) > 0)):
        raise SystemExit(f"只收一個場數（1 以上的數字），收到 {' '.join(args) or '（空白）'}。沒有啟動")
