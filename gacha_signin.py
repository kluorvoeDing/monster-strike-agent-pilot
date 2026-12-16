"""
任選轉蛋市場：每天造訪一次就領任選徽章（遊戲 4:00 換日）。小帳一個一個換進去領。

流程（2026-11-07 使用者在 iPhone 7 示範兩次，tools/fixtures/gacha_signin/raw、demo2）：
  主選單中間圖示列的「購物車小雞」圖示（沒有文字、位置隨帳號變，用圖片比對找，gacha_icon.py）→「任選轉蛋市場」
  →（第一次）「何謂任選轉蛋市場」說明 OK →「獲得任選徽章！」OK → 底部「主選單」回去
市場頁上的「選擇／詳情／領取狀況」一律不點；出現寶珠、購買、接關等字樣就整個停。

用法：
  python3 gacha_signin.py                 接上幾台小帳就用幾台，同時領（帳號不重複；iPhone XS 座標尚未量測，先跳過）
  python3 gacha_signin.py --phones iphone8   只用指定的手機（例如 iPhone 7 會發燙時）
  python3 gacha_signin.py --once          每台只領 1 個帳號（實測用）
  python3 gacha_signin.py --no-draw       不抽保證★6限定轉蛋（徽章留著）
  python3 gacha_signin.py --no-rewards    只領徽章，不做人氣投票檢查、禮物箱、任務
  python3 gacha_signin.py --groups "1 羈絆主力"   只領指定分類（預設：1 羈絆主力、2 羈絆養成）
  python3 gacha_signin.py --only "1 羈絆主力/7-2零珠雙潘 (439865844)"   只跑這一個帳號
停止：建立 gacha_signin.stop 檔。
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
import reward_screens as RW
from bond_devices import MSCTL_DIR, open_device
from gacha_icon import find_gift_icon, find_market_icon
from ms.core import cli as CLI

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("MS_CONSOLE_DATA") or HERE
LEDGER = os.path.join(DATA, "gacha_signin_ledger.json")
LOG = os.path.join(DATA, "gacha_signin.log")
STOPFILE = os.path.join(DATA, "gacha_signin.stop")
ACCOUNTS_JSON = os.path.join(MSCTL_DIR, "accounts.json")
TW = datetime.timezone(datetime.timedelta(hours=8))
SMALLS = ("iphone8", "iphonexs")      # 2026-12-16 iPhone XS 取代 iPhone 7
# iPhone XS（375×812）還沒在這支腳本實測：底部分頁已量（S.tab_bar：XS 點 y 0.909、標籤搜尋 y0 0.93，tools/test_xs_layout_nav.py），
# 但市場圖示比對（gacha_icon.BAND）、禮物箱與任務頁、抽轉蛋都還沒在 XS 看過。
# 開始前就把 XS 拿掉、不 ssh、不點；其他手機照常。TODO(XS): 整場實跑過再拿掉
NOT_MEASURED = {"iphonexs": "XS 座標尚未量測：任選徽章簽到只在 iPhone 7／8（375×667）實測過，不能在 iPhone XS 上跑"}
DEFAULT_GROUPS = ("1 羈絆主力", "2 羈絆養成")
ROUND_TIMEOUT_S = 180       # 只領徽章
DRAW_TIMEOUT_S = 150        # 每抽一次轉蛋多給的時間（B22／B23 示範一抽約 1 分鐘）
REWARDS_TIMEOUT_S = 420     # 簽到之後的人氣投票檢查＋禮物箱＋任務（B23 示範約 3 分鐘）
VOTE_FILE = os.path.join(DATA, "vote_gacha.json")   # 13 週年人氣投票轉蛋：哪個帳號抽過（不分遊戲日）
OPTS = {"draw": True, "rewards": True}
MARKET_WAIT_LOOKS = 8      # 進市場後等「獲得任選徽章」最多看幾張；都沒有就當今天已經領過

STOP = threading.Event()
_lock = threading.Lock()
CLAIMED: set = set()
ONLY: List[Optional[str]] = [None]
FINISHED: set = set()      # 這次執行已經處理完的帳號（--only 時帳本不會擋，要靠這個避免重跑）


def log(msg: str) -> None:
    line = f"[{datetime.datetime.now(TW):%Y-%m-%d %H:%M:%S}] {msg}"
    print(line, flush=True)
    with _lock, open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")


# 活動最後能簽到的遊戲日：徽章發送到 11/30 3:59（遊戲內說明，fixtures/gacha_signin/raw/125938），
# 轉蛋開到 12/1 3:59。這天（含之後）簽到完就把徽章抽光：40 → 20 → 10（使用者 2026-11-28）。
# 指令列 --spend-all 可以提前手動觸發。
SPEND_ALL_DAY = "2026-11-29"


def draw_tiers() -> List[int]:
    return [40, 20, 10] if OPTS.get("spend_all") or game_day() >= SPEND_ALL_DAY else [40]


def game_day(now: Optional[datetime.datetime] = None) -> str:
    """遊戲的日期在每天 4:00 切換（何謂任選轉蛋市場的說明）。"""
    now = now or datetime.datetime.now(TW)
    return (now - datetime.timedelta(hours=4)).strftime("%Y-%m-%d")


def load_json(path: str, default: Any) -> Any:
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def ledger_mark(rec: Dict[str, Any], status: Optional[str], **kw: Any) -> None:
    """同一天同一帳號的紀錄合併（徽章 status、領獎 rewards、抽了幾次 draws…）。status=None 只更新其他欄位。"""
    with _lock:
        led = load_json(LEDGER, {})
        row = led.setdefault(game_day(), {}).setdefault(rec["path"], {})
        if status is not None:
            row["status"] = status
            if status != "failed":
                row.pop("reason", None)      # 先前失敗的原因，這次成功就清掉
        row.update(name=rec.get("name"), time=datetime.datetime.now(TW).strftime("%H:%M:%S"), **kw)
        tmp = LEDGER + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(led, f, ensure_ascii=False, indent=1)
        os.replace(tmp, LEDGER)


def todo(groups: List[str]) -> List[Dict[str, Any]]:
    acc = load_json(ACCOUNTS_JSON, {})
    done = load_json(LEDGER, {}).get(game_day(), {})
    if ONLY[0]:
        return [v for k, v in acc.items() if k == ONLY[0]]      # --only：指定單一帳號（實測用，已領過也照跑）
    def finished(r: Dict[str, Any]) -> bool:
        if r.get("status") not in ("got", "already", "no_entry"):
            return False
        return not OPTS["rewards"] or r.get("rewards") == "done"      # 開了領獎：徽章領過但領獎還沒做完的也要跑
    return sorted((v for k, v in acc.items() if k.split("/")[0] in groups
                   and not finished(done.get(k, {}))), key=lambda v: v["path"])


def claim(groups: List[str], tried: Dict[str, int]) -> Optional[Dict[str, Any]]:
    with _lock:
        for r in todo(groups):
            if r["path"] not in CLAIMED and r["path"] not in FINISHED and tried.get(r["path"], 0) < 1:
                CLAIMED.add(r["path"])
                return r
    return None


# ---------- 畫面判斷（純函式，tools/test_gacha_signin.py 用示範截圖測） ----------
IOS_HOME_LABELS = {"時鐘", "工具程式", "檔案", "Sileo", "尋找", "設定", "相機", "照片", "怪物彈珠"}
TAB_Y = 0.95     # 底部分頁：文字標籤點了沒反應，要點上方圖示（標籤 y≈0.987 − 0.036，AGENTS 第 5 節）；iPhone 7／8 的值，每台的值看 S.tab_bar
TAB_X = {"主選單": 0.09, "轉蛋": 0.58}   # 示範截圖裡的標籤位置


def screen_of(items: List[S.Item]) -> str:
    txt = "".join(S.norm(i["text"]) for i in items)
    base = S.classify(items)
    if base == "danger":
        return "danger"
    # 說明框的內文也有「就能獲得任選徽章」，所以先認說明框；領到的彈窗只認它的標題／副標
    if "何謂任選轉蛋市場" in txt:
        return "market_help"
    if any(S.norm(i["text"]).startswith(("獲得任選徽章", "獲得了任選徽章")) for i in items):
        return "badge_got"
    if sum(1 for i in items if S.norm(i["text"]) in IOS_HOME_LABELS) >= 2:
        return "ios_home"
    if any("任選轉蛋市場" in S.norm(i["text"]) and i["y"] < 0.25 for i in items):
        return "market"
    return base


def tab(items: List[S.Item], name: str, dev: Optional[str] = None) -> S.Action:
    tap_y, y0 = S.tab_bar(dev)        # dev 沒給＝iPhone 7／8（0.95, 0.95）
    it = S.find(items, name, y0=y0)
    x = it["x"] if it else TAB_X[name]
    return S.tap((x, tap_y), f"底部分頁：{name}")


def signin_step(items: List[S.Item], mem: Dict[str, Any], icon: Optional[tuple] = None) -> S.Action:
    """icon：這張截圖裡購物車圖示的 (x, y, 分數)，由 gacha_icon.find_market_icon 算（主選單才需要）。"""
    sc = screen_of(items)
    mem["screen"] = sc
    if sc == "danger":
        return S.stop("危險畫面（寶珠／購買／接關）：不點、全部停止", fatal=True)
    if mem.get("drawing") or mem.get("draw_pending") or RW.draw_screen(items):
        a = RW.draw_step(sc, items, mem, OPTS["draw"])
        if a:
            return a
    if mem.get("gacha_return") and sc not in ("home", "gacha_promo", "danger", "badge_got", "market_help", "market"):
        # 登入時的「轉蛋推廣」只能按「前往轉蛋」：到轉蛋頁後什麼都不點，只點底部「主選單」回來
        # （2026-11-07 15:00 iPhone 8 帳號 22：被當成選單過場一直等，3 分鐘逾時）
        mem["promo_back"] = mem.get("promo_back", 0) + 1
        if mem["promo_back"] > 4:
            return S.stop("轉蛋推廣：點了 4 次主選單還回不去")
        return tab(items, "主選單", mem.get("dev"))
    if sc == "home":
        mem.pop("gacha_return", None)
    if sc == "badge_got":
        mem["result"] = "got"
        # 彈窗淡出中還看得到（2026-11-07 實測連點了兩次）：按過 OK 後先等 2 張，
        # 不然第二下可能落在市場頁的轉蛋橫幅上
        if mem.get("badge_ok_wait", 0) > 0:
            mem["badge_ok_wait"] -= 1
            return S.wait("獲得任選徽章：已按 OK，等彈窗淡出")
        mem["badge_ok_wait"] = 2
        b = S.ok_button(items)
        return S.tap(b, "獲得任選徽章：OK") if b else S.wait("獲得任選徽章：等 OK")
    if sc == "market_help":
        if mem.get("help_ok_wait", 0) > 0:
            mem["help_ok_wait"] -= 1
            return S.wait("說明：已按 OK，等框淡出")
        mem["help_ok_wait"] = 2
        b = S.ok_button(items)
        return S.tap(b, "何謂任選轉蛋市場：OK") if b else S.wait("說明：等 OK")
    if sc == "market":
        mem["in_market"] = True
        if not mem.get("result"):
            if "連線中" in "".join(S.norm(i["text"]) for i in items):
                return S.wait("任選轉蛋市場：連線中")          # 領徽章前會先連線，這段不算
            mem["market_looks"] = mem.get("market_looks", 0) + 1
            if mem["market_looks"] < MARKET_WAIT_LOOKS:
                return S.wait("任選轉蛋市場：等領取徽章的彈窗")
            mem["result"] = "already"      # 進來看了好幾張都沒有彈窗：今天已經領過
        if OPTS["draw"]:
            a = RW.draw_step(sc, items, mem, True)     # 徽章 40 個以上：抽保證★6限定（每次 40 個）
            if a:
                return a
        return tab(items, "主選單", mem.get("dev"))
    if sc == "home" and mem.get("drawing"):
        # 抽完沒回市場、直接回到主選單（2026-11-29 最後一抽 10 個徽章後就是這樣）：確認框已核對過
        # 「任選徽章 N 張、沒有寶珠」，這一抽記為已抽，但徽章數沒辦法再核對
        cost = mem.get("draw_cost", RW.DRAW_COST)
        mem["drawing"] = False
        mem["pulls"] = mem["anim_taps"] = 0
        mem["draws_done"] = mem.get("draws_done", 0) + 1
        by = mem.setdefault("draws_by", {})
        by[str(cost)] = by.get(str(cost), 0) + 1
        mem["draw_unverified"] = mem.get("draw_unverified", 0) + 1
        if mem.get("badges") is not None:
            mem["badges"] = max(0, mem["badges"] - cost)        # 推算值（沒有回市場讀）
        return S.wait(f"抽完 {cost} 個徽章的轉蛋直接回到主選單：記為已抽（徽章數沒核對）")
    if sc == "home":
        mem["seen_home"] = True
        mem["home_name"] = S.header_name(items, mem.get("dev")) or mem.get("home_name")
        if mem.get("result"):
            return {"kind": "done", "why": f"回到主選單（{mem['result']}）"}
        if mem.get("icon_taps") and mem.get("home_looks", 0) < 3:
            mem["home_looks"] = mem.get("home_looks", 0) + 1
            return S.wait("剛點了市場圖示，等畫面切換")      # 不要連點
        mem["home_looks"] = 0
        if not icon:
            # 圖示有閃光動畫，某幾格比對分數會掉，多看幾張
            mem["icon_miss"] = mem.get("icon_miss", 0) + 1
            if mem["icon_miss"] >= 6:
                # 已經參與完的帳號主選單不再有市場圖示（2026-11-24 起 A01～A04；使用者 11-28 說明）：
                # 不算失敗，記 no_entry、照常領獎、換下一個帳號（以前會連 3 個失敗整輪停，後面的帳號都沒簽到）
                if not mem.get("icon_taps"):
                    mem["result"] = "no_entry"
                    return {"kind": "done", "why": "主選單沒有任選轉蛋市場的圖示（這個帳號已經參與完了）"}
                return S.stop("點過市場圖示後，主選單的圖示不見了")
            return S.wait("主選單：找購物車圖示")
        prev = mem.get("icon_prev")
        mem["icon_prev"] = icon
        if not prev or abs(prev[0] - icon[0]) > 0.02 or abs(prev[1] - icon[1]) > 0.02:
            return S.wait("主選單：圖示列可能還在滑，等位置停穩")
        mem["icon_taps"] = mem.get("icon_taps", 0) + 1
        if mem["icon_taps"] > 3:
            return S.stop("點了 3 次市場圖示都沒進到任選轉蛋市場")
        return S.tap((icon[0], icon[1]), f"主選單：任選轉蛋市場圖示（比對 {icon[2]:.2f}）")
    if sc == "menu_other":
        mem["seen_home"] = True
        if mem.get("in_market") or mem.get("icon_taps"):
            # 不是市場的其他選單頁（點到別的圖示、或活動結束）：什麼都不點，只回主選單，這個帳號記為找不到市場
            mem["other_looks"] = mem.get("other_looks", 0) + 1
            if mem["other_looks"] >= 5:
                if not mem.get("in_market") and not mem.get("result"):
                    mem["result"] = "no_market"
                return tab(items, "主選單", mem.get("dev"))
            return S.wait("選單過場")
        # 還沒點市場圖示就停在別的選單頁（2026-11-07 15:28 帳號 33：登入後自動開「彈珠好手紀錄」，
        # 上面蓋著「確認目前的紀錄吧〔OK〕」）：等幾張還在，就先按說明的 OK，再點底部「主選單」回去
        mem["stray_looks"] = mem.get("stray_looks", 0) + 1
        if mem["stray_looks"] >= 3:
            b = S.ok_button(items)
            if b and mem.get("stray_ok", 0) < 3:
                mem["stray_ok"] = mem.get("stray_ok", 0) + 1
                mem["stray_looks"] = 0
                return S.tap(b, "其他選單頁的說明：OK")
            mem["stray_back"] = mem.get("stray_back", 0) + 1
            if mem["stray_back"] > 4:
                return S.stop("一直停在其他選單頁，回不到主選單")
            mem["stray_looks"] = 0
            return tab(items, "主選單", mem.get("dev"))
        return S.wait("選單過場")
    if sc == "ios_home":
        # 遊戲還沒開起來：不能點中央（會點到別的 App）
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
def run_account(dev, rec: Dict[str, Any]) -> str:
    mem: Dict[str, Any] = {"tiers": draw_tiers(), "dev": dev.name}   # dev：底部分頁位置每台不同（S.tab_bar）
    t0 = time.time()
    unknown = 0
    last_tap, same_tap, last_txt = None, 0, None
    pacer = R.Pacer(dev.name, dev.settle, adaptive=dev.cheap_look)
    while not STOP.is_set():
        if time.time() - t0 > ROUND_TIMEOUT_S + DRAW_TIMEOUT_S * (mem.get("draw_n", 0) + (1 if mem.get("draw_pending") else 0)):
            dev.keep("signin_timeout")
            raise RuntimeError("簽到（含抽轉蛋）超過時間還沒做完")
        items = dev.look()
        icon = None
        if S.classify(items) == "home" and dev.last_png:
            icon = find_market_icon(dev.last_png)
        txt = "".join(S.norm(i["text"]) for i in items)
        unchanged = txt == last_txt
        last_txt = txt
        pacer.looked(txt)
        act = signin_step(items, mem, icon)
        if act.get("why", "").startswith(("抽完回到選單頁", "選擇顯示模式", "抽完 ")):
            dev.keep("draw_menu")          # 11-29：最後一抽後回選單的畫面留證據（A10 不知道怎麼變成「一覽」模式）
        unknown = unknown + 1 if mem["screen"] == "unknown" and mem.get("seen_home") else 0
        if unknown >= 15:
            dev.keep("signin_unknown")
            raise RuntimeError("連續 15 次認不出畫面")
        k = act["kind"]
        if k == "stop":
            dev.keep("signin_stop")
            if act.get("fatal"):
                STOP.set()
            raise RuntimeError(act["why"])
        if k == "done":
            shown = mem.get("home_name")
            if not (shown and S.name_matches(shown, rec.get("name") or "")):
                raise RuntimeError(f"主選單的暱稱（{shown}）不是 {rec.get('name')}，不存回")
            if mem.get("draws_done"):
                by = "、".join(f"{c} 個×{n}" for c, n in sorted((mem.get("draws_by") or {}).items(), key=lambda x: -int(x[0])))
                log(f"[{dev.name}] 抽了 {mem['draws_done']} 次轉蛋（{by}），剩徽章 {mem.get('badges')}" +
                    (f"（其中 {mem['draw_unverified']} 抽完直接回主選單，徽章數是推算的、沒核對）" if mem.get("draw_unverified") else ""))
            ledger_mark(rec, mem["result"], badges=mem.get("badges"), draws=mem.get("draws_done", 0),
                        draws_by=mem.get("draws_by") or {}, draw_missing=bool(mem.get("draw_missing")))
            if mem.get("draw_missing"):
                log(f"[{dev.name}] 徽章 {mem.get('badges')} 個，但市場找不到「保證1體★6限定角色」那一列，沒抽")
            if OPTS["rewards"]:
                run_rewards(dev, rec)
            return mem["result"]
        if k == "drag":
            dev.drag((act["x"], act["y"]), (act["x2"], act["y2"]), act.get("ms", 500), act["why"])
            last_tap = None
            time.sleep(1.0)
            continue
        if k == "tap":
            key = (round(act["x"], 2), round(act["y"], 2), act["why"])
            # 和刷羈絆一樣：畫面沒變又點同一點才算連點；開場動畫要點好幾次才會過，不算
            same_tap = same_tap + 1 if (key == last_tap and unchanged) else 0
            last_tap = key
            if same_tap >= 5 and not act["why"].startswith("開場動畫"):
                dev.keep("signin_same_tap")
                raise RuntimeError(f"同一個位置點了 5 次畫面都沒變（{act['why']}）")
            dev.tap(act["x"], act["y"], act["why"])
            # 點完等多久交給 Pacer（越獄機依實際畫面變化學，0.3～1.2 秒；iphone-use 裝置固定，避免多截圖發燙）
            time.sleep(pacer.tapped(act["why"], txt))
        else:
            # 等待維持 1 秒：「主選單看 6 張沒圖示就當已參與完」「市場看 8 張沒彈窗就當已領過」都是照這個節奏實測的，
            # 縮短會把還沒滑進來的圖示、還沒跳的領徽章彈窗誤判（2026-11-28 審查）
            time.sleep(1.0)
    raise RuntimeError("已停止")


def run_rewards(dev, rec: Dict[str, Any]) -> None:
    """簽到回到主選單之後：人氣投票檢查 → 禮物箱 → 任務，最後回主選單（reward_screens）。"""
    mem: Dict[str, Any] = {"dev": dev.name}     # 底部分頁位置每台不同（reward_screens.tab → S.tab_bar）
    t0 = time.time()
    last_tap, same_tap, last_txt, unknown = None, 0, None, 0
    seen_pages: set = set()
    while not STOP.is_set():
        if time.time() - t0 > REWARDS_TIMEOUT_S:
            dev.keep("rewards_timeout")
            raise RuntimeError(f"領獎超過 {REWARDS_TIMEOUT_S // 60} 分鐘（停在 {mem.get('phase')}）")
        items = dev.look()
        txt = "".join(S.norm(i["text"]) for i in items)
        unchanged = txt == last_txt
        last_txt = txt
        gift = find_gift_icon(dev.last_png) if mem.get("phase") == "gift" and S.classify(items) == "home" and dev.last_png else None
        act = RW.rewards_step(items, mem, gift)
        # 實測查核用：每一頁第一次看到時存一張（禮物箱、任務各分頁、轉蛋分頁），失敗或結果奇怪時可以回頭看
        tag = f"{mem.get('phase')}_{mem.get('screen')}_{mem.get('mtab', '')}"
        if mem.get("screen") in ("gift_list", "gift_detail", "mission", "gacha_top") and tag not in seen_pages:
            seen_pages.add(tag)
            dev.keep(f"rw_{tag}")
        unknown = unknown + 1 if mem["screen"] == "unknown" else 0
        if unknown >= 15:
            dev.keep("rewards_unknown")
            raise RuntimeError("領獎：連續 15 次認不出畫面")
        k = act["kind"]
        if k == "stop":
            dev.keep("rewards_stop")
            if act.get("fatal"):
                STOP.set()
            raise RuntimeError(act["why"])
        if k == "done":
            shown = S.header_name(items, dev.name)
            if not (shown and S.name_matches(shown, rec.get("name") or "")):
                raise RuntimeError(f"領獎完主選單的暱稱（{shown}）不是 {rec.get('name')}，不存回")
            vote_mark(rec, mem.get("vote", "unknown"))
            ledger_mark(rec, None, rewards="done", gifts=mem.get("gifts", 0),
                        gift_skipped=bool(mem.get("gift_skipped")), vote=mem.get("vote", "unknown"))
            log(f"[{dev.name}] 領獎完成：禮物 {mem.get('gifts', 0)} 個、人氣投票轉蛋 "
                f"{ {'drawn': '抽過', 'not_drawn': '還沒抽', 'unknown': '看不出'}.get(mem.get('vote', 'unknown'))}")
            return
        if k == "drag":
            dev.drag((act["x"], act["y"]), (act["x2"], act["y2"]), act.get("ms", 500), act["why"])
            last_tap = None
            time.sleep(1.0)
            continue
        if k == "tap":
            key = (round(act["x"], 2), round(act["y"], 2), act["why"])
            same_tap = same_tap + 1 if (key == last_tap and unchanged) else 0
            last_tap = key
            if same_tap >= 5:
                dev.keep("rewards_same_tap")
                raise RuntimeError(f"同一個位置點了 5 次畫面都沒變（{act['why']}）")
            dev.tap(act["x"], act["y"], act["why"])
        time.sleep(0.6 if dev.cheap_look else 1.0)
    raise RuntimeError("已停止")


def vote_mark(rec: Dict[str, Any], status: str) -> None:
    """人氣投票轉蛋：抽過就不會變回沒抽，所以 drawn 不會被 unknown 蓋掉。"""
    with _lock:
        d = load_json(VOTE_FILE, {})
        old = d.get(rec["path"], {})
        if status == "unknown" and old.get("status") in ("drawn", "not_drawn"):
            return
        d[rec["path"]] = {"status": status, "name": rec.get("name"), "date": game_day()}
        tmp = VOTE_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
        os.replace(tmp, VOTE_FILE)


def phone_loop(dev, groups: List[str], once: bool) -> None:
    """換帳號、存回、同步、失敗處理都在 account_runner.run_small_accounts。"""
    tried: Dict[str, int] = {}

    def release(rec: Dict[str, Any], ok: bool) -> None:
        with _lock:
            CLAIMED.discard(rec["path"])
            if ok:
                FINISHED.add(rec["path"])

    def on_ok(rec: Dict[str, Any], result: str) -> Optional[bool]:
        ledger_mark(rec, result)
        if result == "no_entry":
            log(f"[{dev.name}] 主選單沒有市場圖示（已經參與完了），不算失敗：{rec['path']}")
            return None
        if result == "no_market":
            log(f"[{dev.name}] 點「轉蛋」沒有進到任選轉蛋市場：{rec['path']}。入口還不確定，整輪先停")
            STOP.set()
            return False
        log(f"[{dev.name}] {'領到徽章' if result == 'got' else '今天已經領過'}：{rec['path']}")
        return None

    def on_fail(rec: Dict[str, Any], e: Exception) -> str:
        if getattr(e, "untouched", False):       # 手機上的存檔沒有覆蓋、沒領：帳本不寫（原因由 runner 記）
            return "fatal"
        tried[rec["path"]] = tried.get(rec["path"], 0) + 1
        log(f"[{dev.name}] 失敗：{e}（不存回）")
        ledger_mark(rec, "failed", reason=str(e))
        return "count"

    R.run_small_accounts(dev, claim=lambda: claim(groups, tried), release=release, play=run_account,
                         on_ok=on_ok, on_fail=on_fail, log=log, stopped=STOP.is_set, stop_all=STOP.set, once=once, skip_stale=True)


reachable = R.phone_reachable


def drop_not_measured(want: List[str]) -> List[str]:
    """拿掉還沒量座標的手機（NOT_MEASURED），每台記一行；回傳剩下的。在連手機（reachable）之前呼叫。"""
    for n in want:
        if n in NOT_MEASURED:
            log(f"[{n}] {NOT_MEASURED[n]}，這次不用這台")
    return [n for n in want if n not in NOT_MEASURED]


def check_args(args: List[str]) -> None:
    CLI.check(args, ("--phones", "--groups", "--only"), ("--once", "--no-draw", "--no-rewards", "--spend-all"))


def main() -> None:
    check_args(sys.argv[1:])
    once = "--once" in sys.argv
    OPTS["draw"] = "--no-draw" not in sys.argv
    OPTS["rewards"] = "--no-rewards" not in sys.argv
    OPTS["spend_all"] = "--spend-all" in sys.argv
    groups = list(DEFAULT_GROUPS)
    only = sys.argv[sys.argv.index("--only") + 1] if "--only" in sys.argv else None
    # 2026-11-23 起各腳本可以同時跑在不同裝置上（裝置鎖、帳號鎖），只有改暱稱要獨佔
    if subprocess.run(["pgrep", "-f", "rename_accounts.py"], capture_output=True).returncode == 0:
        log("改暱稱正在跑（會改帳號資料夾），這次不啟動")
        return
    if "--groups" in sys.argv:
        groups = [g.strip() for g in sys.argv[sys.argv.index("--groups") + 1].split(",")]
    if MSCTL_DIR not in sys.path:
        sys.path.insert(0, MSCTL_DIR)
    if os.path.exists(STOPFILE):
        os.remove(STOPFILE)
    if only:
        ONLY[0] = only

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
        log(R.end_line("任選徽章結束：" + "；".join(NOT_MEASURED.values()) + "。請改用 --phones iphone8"))
        return
    phones = [n for n in SMALLS if n in want and reachable(n)]
    log(f"===== 任選徽章開始：{'、'.join(phones) or '沒有手機'}；分類 {'、'.join(groups)}；"
        f"待領 {len(todo(groups))} 個（遊戲日 {game_day()}）=====")
    if not phones:
        log(R.end_line("任選徽章結束：沒有接上手機"))      # 沒有結束行，指揮艙會寫「上次沒有正常結束」
        return
    import msctl
    msctl.sync_pending(log_fn=log)
    threads = []
    for d in R.open_devices(phones, log):
        t = threading.Thread(target=lambda d=d: _guard(d, groups, once), name=d.name)
        threads.append(t)
        t.start()
    for t in threads:
        t.join()
    led = load_json(LEDGER, {}).get(game_day(), {})
    n_got = sum(1 for r in led.values() if r["status"] == "got")
    n_al = sum(1 for r in led.values() if r["status"] == "already")
    n_fail = sum(1 for r in led.values() if r["status"] in ("failed", "no_market"))
    n_none = sum(1 for r in led.values() if r["status"] == "no_entry")
    if n_none and not (n_got or n_al):
        # 全部帳號都找不到圖示：可能不是「參與完了」，而是圖示換了圖（比對模板 market_icon_template.png 失效）
        log(f"！！注意：今天 {n_none} 個帳號都找不到市場圖示、沒有一個進得去。請確認是不是圖示換了，不然最後一天會抽不到")
    log(R.end_line(f"任選徽章結束：今天領到 {n_got}、先前已領 {n_al}、沒有入口 {n_none}、失敗 {n_fail}"))


def _guard(dev, groups: List[str], once: bool) -> None:
    try:
        phone_loop(dev, groups, once)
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
