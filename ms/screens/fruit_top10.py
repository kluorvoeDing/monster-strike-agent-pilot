"""
讀隊伍第一位角色的「大家的英雄之力」TOP10 組合（刷神殿挑果實用）：解析、導航。純函式，可以拿真實畫面離線重播。
啟動用 fruit_top10.py；真實畫面在 tools/fixtures/temple/live0101、top10（2027-01-01 iPhone 8 A11，750x1334）。

流程：主選單 → 神殿的「選擇隊伍」頁（照 event.TEMPLE，到這裡為止）→ 長按隊伍第一位 → 角色頁 → 左滑到第 2 頁
     → TOP10 → 「組合」分頁讀完（必要時往下捲）→ OK → 角色頁返回 → 隊伍頁 → 底部「主選單」。
隊伍頁永遠不交給 event.step（它會按「出擊」）：這裡只會長按第一位、或點底部「主選單」。
中斷的關卡、戰鬥、果實頁、體力框、危險畫面、沒列到的畫面一律停，不點。
果實頁、或「英雄果實的資料處理中斷」：停之前先記「果實還沒選完」（fruit_pending_status.json），刷羈絆等腳本才會跳過這個帳號。

座標全部是 2027-01-01 19:06～19:07 在真機上點過、而且畫面有照預期換頁的（event.log「看神殿頁面」）。
只有「組合」清單往下捲沒有捲動後的真圖；捲了沒變就用看得到的，缺的名次寫進 raw。
"""
import re
import time
from collections import Counter
from typing import Any, Dict, List, Optional, Tuple

from ms.core import team_snap as TS
from ms.screens import common as S
from ms.screens import event as E
from ms.screens import fruit as FR
from ms.screens import training as T
from ms.screens.common import Action, Item, norm, stop, tap, wait

# ---------- 「組合」分頁的版面（24_combo、48 量的） ----------
ROW_PITCH = 0.0658                    # 一列的高度
ROW_Y = (0.245, 0.816)                # 果實框完整看得到的範圍；外面的列被切掉一截，等捲動後再讀
CELL_X0, CELL_STEP, CELL_W = 0.133, 0.1965, 0.187      # 第 1 個果實框的左緣、兩框的距離、框寬
CELL_MAX = 4                          # 一列放得下 4 框（看過 2、3 個）
RANK_X = 0.125                        # 名次數字在這條線左邊
BAR_X, BAR_END_Y = 728 / 750, 0.822   # 捲動條；亮到這裡＝到底了
TAB_XY = {"個別": (0.10, 0.17), "組合": (0.55, 0.17)}      # 分頁按鈕上沒有字的地方：選到的比較亮
MAX_RANK = 10

# ---------- 點的位置（真機點過） ----------
HOLD = ((0.207, 0.508), (0.207, 0.509), 1300)      # 長按隊伍第一位：幾乎不動的拖曳（不是 ~/bin/touch hold，那個沒在這裡試過）
TEAM_ANCHORS = (("合計HP", 0.396), ("一次編組", 0.588), ("出擊", 0.812))      # 版面和量的時候一樣才長按
TO_PAGE2 = ((0.85, 0.74), (0.15, 0.74), 400)
SCROLL = ((0.5, 0.75), (0.5, 0.45), 600)           # 「組合」清單往下捲（手勢和別的清單一樣；這個視窗沒試過）
TOP10_DY = -0.018                                  # 「TOP10」字的上面才是圖（實際點 0.795，字在 0.813）
BACK = (0.090, 0.075)                              # 角色頁左上的藍色返回鍵（沒有字）
BACK_BLUE = ((0.05, 0.06), (0.135, 0.06), (0.135, 0.09))

RETRY_S, RETRY_LOOKS = 4.0, 3          # 同一步隔這麼久、又看了幾張都沒換頁才再做一次
TRIES = 2                              # 同一步最多做幾次
LOST_LOOKS, LOST_S = 12, 25.0          # 過場、認不出的畫面：連續看了這麼多張、而且過了這麼多秒才停（網路慢時「連線中」會久一點）
READ_LOOKS = 8                         # 同一段清單最多看幾張
SCROLL_MAX = 2

CHAR1, CHAR2, SINGLE, COMBO, DIALOG = "hero_char1", "hero_char2", "top10_single", "top10_combo", "top10_dialog"
MINE = (CHAR1, CHAR2, SINGLE, COMBO, DIALOG)
# 還沒進冒險選單之前（登入、公告）交給原本導航處理的畫面
LOGIN = ("title", "popup", "app_error", "display_mode", "badge_full", "location_prompt", "ios_battery", "ios_home", "friend_req", "terms_update")
NAV = ("home", "quest_grid", "temple_list", "play_type", "helper", "info_popup", "conn_error", "rank_up")
DIM = ("blank", "unknown", "loading", "menu_other")       # 過場：等
NEVER = re.compile(r"出擊|接關|購買|付款|儲值|轉蛋|商店|寶珠|重置|育成|編組|紋章|再挑戰|多人|不重開|CONTINUE", re.I)      # 點的地方有這些字就不點
WHY_STOP = {"resume_quest": "有中斷的關卡（要先自己打完，或用刷神殿接回去）", "battle": "在戰鬥中", "danger": "危險畫面（接關／購買／寶珠）",
            "stamina": "體力不夠的視窗", "team": "選擇隊伍", "box_full": "怪物箱已滿", "empty_team": "隊伍是空的"}


# ---------- 解析 ----------
def _hits(items: List[Item], word: str, y0: float, y1: float) -> bool:
    return any(word in norm(i["text"]) and y0 <= i["y"] <= y1 for i in items)


def is_dialog(items: List[Item]) -> bool:
    """「大家的英雄之力」視窗：標題、兩個分頁、底下的 OK 都在。"""
    return _hits(items, "大家的英雄之力", 0.10, 0.15) and _hits(items, "個別", 0.16, 0.21) and _hits(items, "組合", 0.16, 0.21) and dialog_ok(items) is not None


def dialog_ok(items: List[Item]) -> Optional[Item]:
    return next((i for i in items if re.sub(r"[^\w]", "", norm(i["text"])).upper() == "OK" and 0.87 <= i["y"] <= 0.91 and 0.4 < i["x"] < 0.6), None)


def tab_of(items: List[Item]) -> Optional[str]:
    """看名次數字排在哪裡：個別一列三個（x 0.1／0.4／0.7），組合一列一個（都在最左邊）。看不出來回 None。"""
    xs = [i["x"] - i["w"] / 2 for i in items if ROW_Y[0] <= i["y"] <= ROW_Y[1] and re.match(r"^\d{1,2}(?!\d)", norm(i["text"]))]
    if any(0.36 < x < 0.39 or 0.66 < x < 0.69 for x in xs):
        return "個別"
    return "組合" if len(xs) >= 3 and all(x < RANK_X for x in xs) else None


def tab_lit(pix: FR.Pix) -> Optional[str]:
    """看按鈕亮度：選到的那個分頁比較亮。"""
    a, b = (sum(pix.at(*TAB_XY[k])) for k in ("個別", "組合"))
    return None if abs(a - b) < 90 else "個別" if a > b else "組合"


def boxes(pix: FR.Pix, y: float) -> int:
    """這一列有幾個果實框（框裡是黑的，框外是深藍）。文字辨識整格漏讀時，只有這裡看得出來。"""
    n = 0
    for c in range(CELL_MAX):
        px = [pix.at(CELL_X0 + 0.009 + CELL_STEP * c, y + d) for d in (-0.012, 0.0, 0.012)]
        if not all(p[2] - p[0] <= 6 and max(p) < 40 for p in px):
            break
        n += 1
    return n


def parse_combo(items: List[Item], pix: Optional[FR.Pix] = None) -> Optional[Dict[str, Any]]:
    """「組合」分頁的一張畫面 → {"rows": [{"rank", "kinds"（不可靠就是 None）, "text", "why"}], "end": 捲到底了}。
    不是組合分頁、或名次對不起來回 None（不猜）。有給 pix 才核對果實框數；沒給的話整格漏讀看不出來。"""
    if not is_dialog(items) or tab_of(items) != "組合" or (pix is not None and tab_lit(pix) != "組合"):
        return None
    lines: List[Dict[str, Any]] = []
    for i in sorted((i for i in items if ROW_Y[0] <= i["y"] <= ROW_Y[1] and i["x"] < 0.95), key=lambda i: i["y"]):
        if not lines or i["y"] - lines[-1]["y"] > 0.02:
            lines.append({"y": i["y"], "cells": {}, "digit": None})
        ln, t, x = lines[-1], norm(i["text"]), i["x"]
        m = re.match(r"^(\d{1,2})(?!\d)", t) if i["x"] - i["w"] / 2 < RANK_X else None
        if m:
            ln["digit"], t = int(m.group(1)), t[m.end():]
            x = (CELL_X0 + i["x"] + i["w"] / 2) / 2            # 「9 將命削減」讀成一塊：去掉數字後果實名字的中央
        if t:
            ln["cells"].setdefault(int((x - CELL_X0) // CELL_STEP), []).append((i["x"], t))
    if not lines:
        return None
    at = [round((ln["y"] - lines[0]["y"]) / ROW_PITCH) for ln in lines]
    if any(abs((ln["y"] - lines[0]["y"]) / ROW_PITCH - k) > 0.25 for ln, k in zip(lines, at)):
        return None
    votes = Counter(ln["digit"] - k for ln, k in zip(lines, at) if ln["digit"] is not None).most_common()
    if not votes or votes[0][1] < 2 or votes[0][1] < 3 * sum(v for _, v in votes[1:]) or votes[0][0] < 1:
        return None
    rows = []
    for ln, k in zip(lines, at):
        cols = sorted(ln["cells"])
        names = ["".join(t for _, t in sorted(ln["cells"][c])) for c in cols]
        kinds = [FR.canon_kind(t) for t in names]
        seen = boxes(pix, ln["y"]) if pix is not None else None
        why = ("認不得果實名字" if None in kinds else "中間有一格沒讀到" if cols != list(range(len(cols))) or not cols
               else "同一種果實讀到兩次" if len(set(kinds)) < len(kinds)
               else f"看得到 {seen} 格、讀到 {len(cols)} 格" if seen is not None and seen != len(cols) else "")
        rows.append({"rank": votes[0][0] + k, "kinds": None if why else kinds, "text": "／".join(names) or "（沒有字）", "why": why})
    if rows[-1]["rank"] > MAX_RANK:
        return None
    return {"rows": rows, "end": pix is not None and FR._grey(pix.at(BAR_X, BAR_END_Y))}


def merge(pages: List[Dict[str, Any]]) -> Dict[str, List[Any]]:
    """捲動的幾張合併 → {"sets": 照名次排的組合, "raw": 丟掉的名次和原因（給人看的字）}。同一名次讀到兩種就丟掉。"""
    good: Dict[int, List[List[str]]] = {}
    bad: Dict[int, str] = {}
    for r in (r for p in pages for r in p["rows"]):
        if r["kinds"]:
            if r["kinds"] not in good.setdefault(r["rank"], []):
                good[r["rank"]].append(r["kinds"])
        else:
            bad[r["rank"]] = f"{r['text']}（{r['why']}）"
    seen = [*good, *bad]
    last = max(seen, default=0) if any(p["end"] for p in pages) else MAX_RANK
    sets, raw = [], []
    for n in range(1, last + 1):
        g = good.get(n) or []
        if len(g) == 1:
            sets.append(g[0])
        else:
            raw.append(f"第 {n} 名：" + ("兩張讀到的不一樣：" + "；".join("／".join(k) for k in g) if g else bad.get(n, "沒有看到")))
    return {"sets": sets, "raw": raw}


def character(items: List[Item]) -> str:
    """角色頁上方的名字（右邊的「真獸神化」不算）。TOP10 視窗會蓋住一半，只在角色頁讀。"""
    c = [i for i in items if 0.078 <= i["y"] <= 0.100 and i["x"] < 0.85 and i["x"] - i["w"] / 2 > 0.15]
    return " ".join(i["text"].strip() for i in sorted(c, key=lambda i: i["x"]))


# ---------- 畫面 ----------
def equipped(items: List[Item]) -> List[str]:
    """角色頁第 2 頁下方「英雄之力」：裝著的果實，例如「兵命削減 特級L」（等級和效果數字對過）。空格看不出來，只回讀到的。"""
    out = []
    top = next((i["y"] for i in items if norm(i["text"]) == "英雄之力" and i["x"] < 0.2), 0.85)
    for i in sorted(items, key=lambda i: i["y"]):
        if not (top - 0.015 <= i["y"] <= 0.985 and i["x"] > 0.35 and re.search("[（(]", i["text"])):
            continue
        eff = next((e["text"] for e in items if 0.02 <= e["y"] - i["y"] <= 0.05 and e["x"] < 0.6), "")
        f = FR.norm_fruit(i["text"], eff)
        out.append(FR.label(dict(f, text=i["text"])) + (f"（畫面：{i['text']}／{eff}）" if f["grade"] == "unknown" else ""))
    return out


def classify(items: List[Item]) -> str:
    """event.TEMPLE 的分類再多認四種：角色頁第 1、2 頁、TOP10 個別／組合。危險畫面等照原本的優先。"""
    base = E.TEMPLE.classify(items)
    if base not in ("unknown", "popup"):
        return base
    if is_dialog(items):
        return {"個別": SINGLE, "組合": COMBO}.get(tab_of(items) or "", DIALOG)
    if not any(re.match(r"^N[oO0][.．]?\d{2,}$", norm(i["text"])) and i["y"] < 0.075 for i in items):
        return base
    left = lambda w, y0, y1: any(norm(i["text"]) == w and i["x"] < 0.2 and y0 <= i["y"] <= y1 for i in items)
    # 格數、能力、說明的行數不同，面板高度跟著變（2027-01-01 A12 烏列爾 STRIKE 在 0.819，A11 千早 0.82 以下）：不寫死高度，看相對位置
    hero = next((i["y"] for i in items if norm(i["text"]) == "英雄之力" and i["x"] < 0.2 and 0.70 <= i["y"] <= 0.97), None)
    if hero and left("TOP10", hero - 0.06, hero - 0.02):
        return CHAR2
    return CHAR1 if left("STRIKE", 0.70, 0.90) and left("速度", 0.45, 0.75) else base


def _once(st: Dict[str, Any], name: str, act: Action) -> Action:
    """送一步；同一步要隔 RETRY_S 秒、又看了 RETRY_LOOKS 張都沒換頁才再送，最多 TRIES 次。"""
    now = time.time()
    if st.get("step") != name:
        st.update(step=name, n=0, t=0.0, looks=0)
    if st["n"]:
        st["looks"] += 1
        if now - st["t"] < RETRY_S or st["looks"] < RETRY_LOOKS:
            return wait(f"{act['why']}：剛做過，等畫面換")
        if st["n"] >= TRIES:
            return stop(f"{act['why']}：做了 {TRIES} 次畫面都沒換，停止")
    st.update(n=st["n"] + 1, t=now, looks=0)
    return act


def _drag(g: Tuple[Any, Any, int], why: str) -> Action:
    return E.swipe(*g[0], *g[1], why, g[2])


def _dim(screen: str, st: Dict[str, Any]) -> Action:
    now = time.time()
    if not st.get("dim"):
        st["dim_t"] = now
    st["dim"] = st.get("dim", 0) + 1
    if st["dim"] <= LOST_LOOKS or now - st["dim_t"] < LOST_S:
        return wait(f"過場或認不出的畫面（{screen}）：等，不點")
    return stop(f"連續 {st['dim']} 張（{now - st['dim_t']:.0f} 秒）都是過場或認不出的畫面（{screen}），停止")


def near_never(items: List[Item], x: float, y: float) -> str:
    """要點的地方附近有不能點的字就回那個字。"""
    return next((i["text"] for i in items if NEVER.search(norm(i["text"])) and abs(i["y"] - y) <= 0.03
                 and abs(i["x"] - x) <= max(0.08, i.get("w", 0) / 2 + 0.02)), "")


def unpicked(screen: str, items: List[Item], st: Dict[str, Any]) -> bool:
    """這個帳號有果實還沒選完：果實頁、「英雄果實的資料處理中斷」視窗，或登入時果實頁還在淡入（認不出、但看得到果實頁的字）。
    淡入只看登入階段：角色頁第 2 頁本來就有「TOP10」「之力」，換頁途中認不出不能算。"""
    return (screen in FR.FRUIT_SCREENS or screen == "popup" and "英雄果實" in "".join(norm(i["text"]) for i in items)
            or screen in ("unknown", "blank") and not st.get("in_menu") and FR.fruit_words(items))


def _unpicked_stop(acc: Dict[str, Any]) -> Action:
    """不點；先記標記再停（多擋比漏擋安全）。已經有標記的保留原本的模式：選取改成觀察，之後會把想要的果實按掉。"""
    key = acc["key"]
    bad = FR.reopen({"key": key, "mode": (FR.pending_get(key) or {}).get("mode") or "observe"}, "讀 TOP10 時看到英雄果實還沒選完")
    return stop("英雄果實還沒選完：不點、停止。請先用刷神殿接著選完，" + (
        f"或自己選完；「果實還沒選完」記不下來（{bad}），選完以前不要用別的腳本登入這個帳號" if bad
        else f"或自己選完再執行 {FR.clear_cmd(key)}（已經記下來，刷羈絆會跳過這個帳號）"))


def step(screen: str, items: List[Item], mem: Dict[str, Any]) -> Action:
    st = mem.setdefault("top10", {})
    if unpicked(screen, items, st):
        return _unpicked_stop(mem["acc"])
    if screen not in (*DIM, DIALOG):
        st["dim"] = 0
    act = _step(screen, items, mem, st)
    if act["kind"] not in ("tap", "swipe", "wait", "stop", "done"):
        return stop(f"不該出現的動作（{act['kind']}，{screen}），停止")
    bad = near_never(items, act["x"], act["y"]) if act["kind"] == "tap" else ""
    return stop(f"要點的地方有「{bad}」（{act['why']}），不點、停止") if bad else act


def _step(screen: str, items: List[Item], mem: Dict[str, Any], st: Dict[str, Any]) -> Action:
    if st.get("read"):
        return _leave(screen, items, mem, st)
    if st.get("held"):
        return _look(screen, items, mem, st)
    if screen == "team":
        return _hold(items, mem, st)
    if screen in ("quest_grid", "temple_list", "play_type", "helper"):
        st["in_menu"] = True
    fresh = not st.get("in_menu")
    if screen in DIM and not fresh:
        return _dim(screen, st)          # 登入後停在別的選單頁（每月的「彈珠好手紀錄」）不在這裡等：照共用規則點底部主選單
    if screen in NAV or (fresh and screen in LOGIN + DIM):
        return E.TEMPLE.step(screen, items, mem)
    return stop(f"不該出現的畫面：{WHY_STOP.get(screen, screen)}，不點、停止")


def _hold(items: List[Item], mem: Dict[str, Any], st: Dict[str, Any]) -> Action:
    """隊伍頁：關卡、隊伍、版面都對，連續兩張，才長按第一位。"""
    acc = mem["acc"]
    tgt = acc["target"]
    if T.bonus_subtitle(items):
        return stop("進到的關卡像是獎勵關卡，停止")
    if not E.is_target_page(items, tgt):
        st["team_ok"], n = 0, st.get("wrong", 0) + 1
        st["wrong"] = n
        return wait("選擇隊伍：等標題列") if n < 4 else stop(f"選擇隊伍：標題不是「{tgt['name']}」，停止")
    bad = E.temple_team(items, mem) or E.team_check(items, mem, tgt, None)          # 隊伍和關卡設定不同就停；不給滑動位置，所以不會換隊
    if bad:
        st["team_ok"] = 0
        return bad
    for word, y in TEAM_ANCHORS:
        if not any(norm(i["text"]).startswith(word) and abs(i["y"] - y) <= 0.01 for i in items):
            st["team_ok"], n = 0, st.get("moved", 0) + 1
            st["moved"] = n
            return wait(f"選擇隊伍：等「{word}」停在量過的位置") if n < 6 else stop(f"選擇隊伍：「{word}」不在量過的位置，不長按、停止")
    st["face"] = TS.face((acc["png"]() if acc.get("png") else "") or "", acc.get("rect") or (0, 0, 1, 1), items)       # 刷到就選出擊前，核對第一位還是不是這一隻
    if not st["face"]:
        st["team_ok"], n = 0, st.get("no_face", 0) + 1
        st["no_face"] = n
        return wait("選擇隊伍：等第一位的頭像") if n < 6 else stop("選擇隊伍：讀不到第一位的頭像（版面和量的時候不同），停止")
    st["team_ok"] = st.get("team_ok", 0) + 1
    if st["team_ok"] < 2:
        return wait("選擇隊伍：再看一張，確認停穩")
    st["held"] = True
    return _once(st, "hold", _drag(HOLD, "選擇隊伍：長按第一位看角色頁（不出擊）"))


def _look(screen: str, items: List[Item], mem: Dict[str, Any], st: Dict[str, Any]) -> Action:
    """長按之後：只認隊伍頁（還沒換頁）、角色頁、TOP10 視窗。"""
    acc = mem["acc"]
    st["same"] = st.get("same", 0) + 1 if st.get("last") == screen else 1
    st["last"] = screen
    if screen == "team":
        if st.get("char"):
            return stop("還沒讀到 TOP10 就回到隊伍頁，停止")
        return _once(st, "hold", _drag(HOLD, "選擇隊伍：長按第一位看角色頁（不出擊）"))
    if screen in (CHAR1, CHAR2):
        st["char"] = character(items) or st.get("char") or "？"
        if st["same"] < 2:
            return wait("角色頁：再看一張，確認停穩")
        if screen == CHAR1:
            return _once(st, "page2", _drag(TO_PAGE2, f"角色頁（{st['char']}）：左滑到第 2 頁"))
        st["equipped"] = equipped(items)
        b = next(i for i in items if norm(i["text"]) == "TOP10" and i["x"] < 0.2)
        return _once(st, "top10", tap((b["x"], b["y"] + TOP10_DY), "角色頁：TOP10"))
    if screen in (SINGLE, DIALOG, COMBO) and not st.get("char"):
        return stop("沒有經過角色頁就看到 TOP10 視窗，不知道是哪個角色，停止")
    if screen == SINGLE:
        b = next(i for i in items if norm(i["text"]) == "組合" and 0.16 <= i["y"] <= 0.21)
        return _once(st, "combo", tap(b, "TOP10：組合分頁"))
    if screen == COMBO or screen == DIALOG and st.get("pages"):       # 捲動後名次讀不到：看滿張數就用前面讀到的
        return _read(items, acc, st)
    if screen in (*DIM, DIALOG):
        return _dim(screen, st)
    return stop(f"角色頁途中出現不該有的畫面：{WHY_STOP.get(screen, screen)}，不點、停止")


def _read(items: List[Item], acc: Dict[str, Any], st: Dict[str, Any]) -> Action:
    """組合分頁：同一段連續兩張讀到一樣才算；沒到第 10 名、也沒到底就往下捲，捲不動就用看得到的。"""
    pix = FR.pix_of(acc)
    page = parse_combo(items, pix) if pix is not None else None
    prev, st["page"] = st.get("page"), page
    n = st["reads"] = st.get("reads", 0) + 1
    pages = st.setdefault("pages", [])
    got = page is not None and page == prev and not (pages and page["rows"] == pages[-1]["rows"])
    if got:
        pages.append(page)
    elif n < READ_LOOKS:
        return wait("TOP10 組合：再看一張" + ("" if page else "（名次或版面還讀不清楚）"))
    if not pages:
        return stop("TOP10 組合：一直讀不清楚，停止")
    whole = pages[-1]["end"] or pages[-1]["rows"][-1]["rank"] >= MAX_RANK
    if not whole and st.get("scrolls", 0) < SCROLL_MAX:
        st["scrolls"] = st.get("scrolls", 0) + 1
        st["reads"], st["page"] = 0, None
        return _drag(SCROLL, f"TOP10 組合：往下捲（第 {st['scrolls']} 次）")
    res = dict(merge(pages), character=st["char"], equipped=st.get("equipped") or [], team=acc["target"].get("team") or "", face=st.get("face") or "")
    if not res["sets"]:
        return stop(f"TOP10 組合：沒有一組讀得準，不寫結果、停止（{'；'.join(res['raw'])[:200]}）")
    try:
        acc["on_read"](res)
    except (OSError, ValueError) as e:
        return stop(f"TOP10 組合：讀完了，但結果寫不進去（{e}），停止")
    st["read"] = True
    return wait(f"TOP10 組合：讀完，{len(res['sets'])} 組" + (f"，丟掉 {len(res['raw'])} 個名次" if res["raw"] else ""))


def _leave(screen: str, items: List[Item], mem: Dict[str, Any], st: Dict[str, Any]) -> Action:
    """讀完：OK → 返回 → 隊伍頁 → 主選單。"""
    acc = mem["acc"]
    if screen in (SINGLE, COMBO, DIALOG):
        return _once(st, "ok", tap(dialog_ok(items), "TOP10：OK（關掉）"))
    if screen in (CHAR1, CHAR2):
        pix = FR.pix_of(acc)
        if pix is None or not all(c[2] > 180 and c[2] > 2.5 * c[0] for c in (pix.at(*p) for p in BACK_BLUE)):
            n = st["noback"] = st.get("noback", 0) + 1
            return wait("角色頁：等左上的返回鍵") if n < 6 else stop("角色頁：看不到左上的返回鍵，停止")
        return _once(st, "back", tap(BACK, "角色頁：返回"))
    if screen == "team":
        b = S.find(items, "主選單", y0=0.95)
        if not b:
            n = st["nohome"] = st.get("nohome", 0) + 1
            return wait("選擇隊伍：等底部「主選單」") if n < 6 else stop("選擇隊伍：找不到底部「主選單」，停止")
        return _once(st, "home", tap(b, "選擇隊伍：讀完了，回主選單（不出擊）"))
    if screen == "home":
        shown = S.header_name(items, mem.get("dev"))
        st["home_ok"] = st.get("home_ok", 0) + 1 if shown and acc["same_name"](shown) else 0
        n = st["home_n"] = st.get("home_n", 0) + 1
        if st["home_ok"] >= 2:
            mem["stage"] = "讀 TOP10"              # 主迴圈最後那行日誌用
            return {"kind": "done", "why": "讀完 TOP10，回到主選單"}
        return wait("主選單：核對暱稱") if n < 10 else stop("回到主選單，但暱稱核對不到，停止")
    if screen in ("info_popup", "conn_error"):
        return E.TEMPLE.step(screen, items, mem)
    if screen in DIM:
        return _dim(screen, st)
    return stop(f"回主選單途中出現不該有的畫面：{WHY_STOP.get(screen, screen)}，不點、停止")
