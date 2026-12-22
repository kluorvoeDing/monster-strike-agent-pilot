"""探測錄影（devices.IphoneUseDevice.aim_probe）的保險：腳本被強制結束、卡住時，也要把 iphone-use 的錄影停掉（不停會一直開著即時畫面，
最多 10 分鐘，手機會發燙）。aim_probe 開始錄影前先開這支小程式，停好了寫一行 done 給它；沒收到就關閉（腳本死了）或超過秒數（卡住），由它停。
停下來的檔沒有人會看，直接刪（可能錄到日常用機的其他畫面）。只讀一次狀態、只送 phone_record stop：不重連、不釋放、不點擊；手機現在不能操作（已釋放、離線）就什麼都不送（串流已經斷了）。
環境變數（呼叫端設好）：IPHONE_USE_MCP_PATH、IPHONE_USE_INSTANCE、IPHONE_USE_OWNER。用法：python -m ms.core.film_guard 秒數 開始時間"""
import json
import os
import re
import select
import signal
import sys
import time
from typing import Any


def finished(fd: int, secs: float) -> bool:
    """等到 done 回 True；對方關閉或逾時回 False。"""
    ok, _, _ = select.select([fd], [], [], secs)
    return bool(ok) and os.read(fd, 16).startswith(b"done")


def now() -> float:
    return time.time()


def film_path(text: str, since: float) -> str:
    """phone_record stop 回應裡、since 之後才開始錄的檔；沒有就回空字串。別人的錄影滿 10 分鐘會自己停，之後的 stop 仍會回傳那個檔：不是我們的，不能搬、不能刪。"""
    m = re.search(r'/[^"\n]+?\.mp4', text)
    try:
        return m[0] if m and os.stat(m[0]).st_birthtime >= since - 1.0 else ""
    except OSError:
        return ""


def stop(client: Any, since: float) -> bool:
    if not client.status().get("drivable"):
        return False
    r = client.call_tool("phone_record", {"action": "stop"})
    path = film_path(r if isinstance(r, str) else json.dumps(r, ensure_ascii=False), since)
    if path:
        os.remove(path)
    return True


def main() -> None:
    for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(s, signal.SIG_IGN)             # 指揮艙強制停止時會先收腳本的子程序：不能跟著走
    if finished(sys.stdin.fileno(), float(sys.argv[1])):
        return
    from ms_pilot.core.client import iPhoneClient
    c = iPhoneClient()
    try:
        stop(c, float(sys.argv[2]))
    finally:
        c.close(release=False)


if __name__ == "__main__":
    main()
