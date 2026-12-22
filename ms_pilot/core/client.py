import base64
import importlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import time
from typing import Any, Dict, List, Optional
from PIL import Image


def resolve_mcp_binary() -> str:
    """Resolve the iphone-use-mcp executable path across environments."""
    env_path = os.environ.get("IPHONE_USE_MCP_PATH")
    if env_path and os.path.isfile(env_path):
        return env_path

    candidates = [
        os.path.expanduser("~/Applications/iPhoneUse.app/Contents/MacOS/iphone-use-mcp"),
        "/Applications/iPhoneUse.app/Contents/MacOS/iphone-use-mcp",
        shutil.which("iphone-use-mcp") or "",
    ]
    for path in candidates:
        if path and os.path.isfile(path):
            return path

    raise FileNotFoundError(
        "Could not locate 'iphone-use-mcp'. Set IPHONE_USE_MCP_PATH in your environment."
    )


MAIN_PHONE = "main16pm"
LINK_OFF = "主手機沒有連接，要主帳請先在指揮艙按連接"
LINK_LOST = "主手機中途斷線或被關閉，主帳退出，不自己重連；要主帳請在指揮艙按連接再開始"
BLIP_S, BLIP_EVERY_S = 10.0, 2.0        # no_wake 時短暫不能操作（degraded、畫面讀不到）：只讀狀態等這麼久，不叫醒
INPUT_TOOLS = ("phone_tap", "phone_run_steps")
PASSIVE = ("phone_status", "phone_release_owner")       # 只有這幾個不會把已釋放的手機叫回來
SETTLE_TRIES = 6        # 釋放後最多看幾次狀態（每 2 秒一次），確認沒有在背景重連


class LinkOff(RuntimeError):
    """使用者沒有要連主手機（指揮艙沒按連接，或按了斷開）：不重連、不叫醒。"""


def phone_of(path: str, instance: str) -> str:
    """這個 mcp 控制哪一台：路徑有 instances/<名稱> 就是它，不然看 IPHONE_USE_INSTANCE；default＝主手機。"""
    m = re.search(r"/instances/([^/]+)/", path)
    name = m.group(1) if m else instance
    return MAIN_PHONE if name in ("", "default") else name


def main_link() -> Any:
    """指揮艙「主手機要不要連」的模組（ms/core/phone_link.py）；沒有這個檔的環境回 None，照沒有開關時的做法。"""
    try:
        if importlib.util.find_spec("ms.core.phone_link") is None:
            return None
    except ModuleNotFoundError:             # 不在專案目錄裡執行，沒有 ms 套件
        return None
    return importlib.import_module("ms.core.phone_link")        # 檔案在、但載入失敗：讓它丟出去，不當成沒有開關


class iPhoneClient:
    """MCP JSON-RPC bridge for physical iPhone control via iphone-use-mcp.

    主手機（phone＝main16pm）要不要連聽使用者的（phone_link.intent）。False 而且現在不能操作時，phone_reconnect 和會自己把手機
    叫回來的工具一律不送，丟 LinkOff；現在就能操作的照用。2026-12-22 使用者：主手機被強制關閉後一直要密碼。iPad 不看這個。"""
    phone = ""          # __init__ 依 mcp 路徑決定
    no_wake = False     # True＝已經開始用了，之後斷線就算了：不重連、不叫醒（刷羈絆的主手機；只有開始時那一次可以重連）
    stale = False       # no_wake：剛等過它恢復，手上的畫面和座標是之前的；重新截圖（devices._note_shot）前不送點擊、拉弓
    _lost = False       # 已經等滿 BLIP_S：同一次斷線不再重等
    quit_why = ""       # 有值＝不是正常收工（連不上、中途退出）：close 一定 give_up

    def __init__(self, owner: Optional[str] = None, mcp_path: Optional[str] = None):
        self.owner = owner or os.environ.get("IPHONE_USE_OWNER", "ms-agent-pilot")
        self.mcp_path = mcp_path or resolve_mcp_binary()
        self.phone = phone_of(self.mcp_path, os.environ.get("IPHONE_USE_INSTANCE", ""))
        env = os.environ.copy()
        env["IPHONE_USE_OWNER"] = self.owner

        self.proc = subprocess.Popen(
            [self.mcp_path],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
        )
        self.req_id = 0
        self._init_session()

    def __enter__(self) -> "iPhoneClient":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()

    def _init_session(self) -> None:
        self._call_raw({
            "jsonrpc": "2.0",
            "id": self._next_id(),
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "monster-strike-agent-pilot", "version": "2.0.0"},
            },
        })
        self._send_raw({
            "jsonrpc": "2.0",
            "method": "notifications/initialized",
        })

    def _next_id(self) -> int:
        self.req_id += 1
        return self.req_id

    def _send_raw(self, msg: Dict[str, Any]) -> None:
        assert self.proc.stdin is not None
        self.proc.stdin.write(json.dumps(msg) + "\n")
        self.proc.stdin.flush()

    def _call_raw(self, msg: Dict[str, Any]) -> Dict[str, Any]:
        self._send_raw(msg)
        assert self.proc.stdout is not None
        while True:
            line = self.proc.stdout.readline()
            if not line:
                raise RuntimeError("iphone-use-mcp process terminated unexpectedly")
            data = json.loads(line)
            if "id" in data and data["id"] == msg.get("id"):
                return data

    def link(self) -> Any:
        return main_link() if self.phone == MAIN_PHONE else None

    def wanted(self) -> bool:
        """可不可以重連／叫醒這台。讀不到使用者的設定當作不要（寧可沒有主帳，也不要一直跳密碼）。"""
        lk = self.link()
        if lk is None:
            return True
        try:
            return bool(lk.intent(self.phone))
        except Exception:
            return False

    def check_link(self, st: Dict[str, Any]) -> Dict[str, Any]:
        """現在能不能用主手機，回最後的狀態；不能就丟 LinkOff。
        no_wake：短暫不能操作只讀狀態等它恢復，最多 BLIP_S；已釋放、離線、使用者按了關閉就不等。"""
        t0 = time.time()
        while not st.get("drivable"):
            if not self.wanted():
                raise LinkOff(LINK_OFF)
            if not self.no_wake:
                return st                   # 還在開始階段：重不重連由呼叫端決定
            self.stale = True
            released = st.get("released") or st.get("device_state") == "released"
            gone = (released and not st.get("reconnecting") or st.get("device_state") == "offline"
                    or st.get("setup_blocked_on") == "not_connected")
            if gone or self._lost or time.time() - t0 >= BLIP_S:
                self._lost = True
                raise LinkOff(LINK_LOST)
            time.sleep(BLIP_EVERY_S)
            st = self.status()
        self._lost = False
        return st

    def console_busy(self) -> bool:
        """指揮艙正在連接／續簽主手機：那是使用者按的，這時釋放或 give_up 會把它關掉。"""
        lk = self.link()
        try:
            return bool(lk is not None and getattr(lk, "connecting", lambda n: False)(self.phone))
        except Exception:
            return False

    def call_tool(self, name: str, arguments: Optional[Dict[str, Any]] = None) -> Any:
        if name not in PASSIVE and (self.no_wake or not self.wanted()):
            if name == "phone_reconnect":
                raise LinkOff(LINK_LOST if self.wanted() else LINK_OFF)
            self.check_link(self.status())
            if self.stale and name in INPUT_TOOLS:
                raise RuntimeError("主手機剛恢復，還沒重新截圖，這一下不送")
        req = {
            "jsonrpc": "2.0",
            "id": self._next_id(),
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments or {}},
        }
        res = self._call_raw(req)
        if res.get("error"):
            raise RuntimeError(f"MCP tool error ({name}): {res['error']}")
        result = res.get("result", {})
        content = result.get("content", [])
        if content and content[0].get("type") == "text":
            text = content[0]["text"]
            try:
                return json.loads(text)
            except Exception:
                return text
        return result

    def status(self) -> Dict[str, Any]:
        res = self.call_tool("phone_status")
        return res if isinstance(res, dict) else {"raw": res}

    def ensure_drivable(self) -> Dict[str, Any]:
        """Verify device readiness and automatically reconnect if idle-released."""
        st = self.status()
        if getattr(self, "phone", "") == MAIN_PHONE:
            st = self.check_link(st)
        hint = str(st.get("hint") or "")
        # 閒置釋放時 released 欄位不一定有值，只在 hint 寫「released after inactivity — reconnect」（2026-11-05 iPad）
        if st.get("released") or st.get("device_state") == "released" or (
                not st.get("drivable") and "released" in hint and "reconnect" in hint):
            self.call_tool("phone_reconnect")
            st = self.status()
        if st.get("setup_phase") == "lock-wait":
            print("[WARNING] iPhone screen is locked (lock-wait). Please unlock the iPhone.")
        return st

    def elements(self, ocr: str = "force") -> str:
        args = {"ocr": ocr} if ocr else {}
        res = self.call_tool("phone_elements", args)
        return res if isinstance(res, str) else str(res)

    def get_ocr_items(self) -> List[Dict[str, Any]]:
        text = self.elements(ocr="force")
        items: List[Dict[str, Any]] = []
        pattern = re.compile(r'"([^"]*)"\s+x=([\d\.]+)\s+y=([\d\.]+)')
        for match in pattern.finditer(text):
            items.append({
                "text": match.group(1),
                "x": float(match.group(2)),
                "y": float(match.group(3)),
            })
        return items

    def get_screenshot_image(self) -> Optional[Image.Image]:
        """Capture high-res screen image as a PIL.Image object for pixel/CV inspection."""
        res = self.call_tool("phone_screenshot")
        if not isinstance(res, dict):
            return None
        for item in res.get("content", []):
            if item.get("type") == "image" and item.get("data"):
                raw = base64.b64decode(item["data"])
                return Image.open(io.BytesIO(raw))
        return None

    # NOTE: `observe` defaults to False. With observe=True the daemon waits for the
    # screen to "settle" before returning, which never happens in an animated game
    # and silently adds ~3 s to every tap / drag. We always re-read the screen with
    # our own OCR call anyway, so the bare action is strictly faster.
    def tap(self, x: float, y: float, observe: bool = False) -> Any:
        return self.call_tool(
            "phone_tap", {"x": round(x, 4), "y": round(y, 4), "observe": observe}
        )

    def drag(
        self,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        hold_ms: int = 120,
        duration_ms: int = 160,
        observe: bool = False,
    ) -> Any:
        return self.run_steps([{
            "kind": "drag",
            "x1": round(x1, 4),
            "y1": round(y1, 4),
            "x2": round(x2, 4),
            "y2": round(y2, 4),
            "hold_ms": hold_ms,
            "duration_ms": duration_ms,
        }], observe=observe)

    def run_steps(self, steps: List[Dict[str, Any]], observe: bool = False) -> Any:
        return self.call_tool("phone_run_steps", {"steps": steps, "observe": observe})

    def release_owner(self) -> Any:
        try:
            return self.call_tool("phone_release_owner")
        except Exception as e:
            print(f"[Client] Warning releasing owner: {e}")
            return None

    def settle(self) -> None:
        """主手機釋放之後：確認沒有服務在背景一直重連（會一直跳密碼）。不是正常收工（quit_why）或還在重連 → give_up（官方暫停＋不再要連）。
        別的工作階段正在用這台時不暫停。"""
        lk = self.link()
        if lk is None:
            return
        why, st = self.quit_why, {}
        for n in range(SETTLE_TRIES):
            if n:
                time.sleep(2)
            try:
                st = self.status()
            except Exception:           # 連線程式死了：確認不了，照還在重連處理
                st = {}
            owner, left = st.get("owner"), st.get("owner_lease_remaining_secs")
            if isinstance(owner, str) and owner and self.owner not in owner and isinstance(left, (int, float)) and left > 0:
                return
            if why or (st.get("released") or st.get("device_state") == "released") and not st.get("reconnecting"):
                break
        else:
            why = "" if st.get("drivable") else "收工釋放後還在背景重連"      # 剛釋放時會短暫還寫可以操作，所以看完全部次數
        if why and not self.console_busy():
            lk.give_up(self.phone, why)

    def close(self, release: bool = True) -> None:
        """release=False：只結束子行程、不送 phone_release_owner（MS_KEEP_IPAD=1 時 iPad 不釋放）。"""
        try:
            if release and not self.console_busy():
                self.release_owner()
                self.settle()
        except Exception as e:
            print(f"[Client] Warning settling after release: {e}")
        finally:
            if self.proc and self.proc.poll() is None:
                self.proc.terminate()
