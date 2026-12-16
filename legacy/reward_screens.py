"""
簽到後的領獎（2026-11-21 使用者在 iPhone 8 示範 B22、B23，tools/fixtures/rewards/）：

  1. 任選轉蛋市場：徽章累積到 40 個以上，就抽「保證1體★6限定角色！10連轉蛋」（每抽一次用 40 個）。
     只抽這一個；同頁的「保證1體★6角色！10連轉蛋」（20 個、沒有「限定」）、MY BEST、超／激獸神祭都不抽。
     抽的時候要把彈珠往下拉再放開（「用力拉！」）；中大獎時會出現「再一次！」要重拉，不是錯誤。
  2. 轉蛋分頁：第一欄是 13 週年人氣投票轉蛋（「選擇轉蛋！」）＝這個帳號還沒抽；抽過就看不到。只記錄，不點。
  3. 禮物箱（主選單右側禮物圖示）：有「New」的一個一個點開按「領取」。「全部刪除」絕對不點。
  4. 任務（主選單左下）：「一般」「定期」「期間限定」各按一次「一併領取」，跳「領取獎勵」就按 OK。
     「觀看廣告」的任務不點。2026-11-21 使用者要求先排除（MISSIONS_ON = False），規則與測試保留。

使用者 2026-11-21 明確同意：任選徽章換的那一個轉蛋可以抽（AGENTS 第 2 節的例外，只限這個）。寶珠一律不碰。
2026-11-28 使用者要求：活動最後一天把徽章抽光，先 40（保證★6限定）、再 20、最後 10（mem["tiers"]，
gacha_signin 在最後一天設 [40, 20, 10]，平常只有 [40]）。20、10 都是用任選徽章抽，不用寶珠；
安全檢查一樣：確認框要寫「任選徽章 N 張」、沒有寶珠字樣，抽完徽章要剛好少 N。
"""
import re
from typing import Any, Dict, List, Optional

import bond_screens as S

Item = Dict[str, Any]
Action = Dict[str, Any]

DRAW_COST = 40
TAB_Y = 0.95                       # 底部分頁：點標籤上方的圖示（iPhone 7／8 的值；每台的值看 S.tab_bar，mem["dev"]）
TAB_X = {"主選單": 0.09, "轉蛋": 0.58}
# 禮物圖示：主選單右側第三顆（漢堡、鈴鐺下面），用圖片比對找（gacha_icon.find_gift_icon）。
# B22／B23／B11／B39 在 (0.90,0.39)，11/07 的 A 帳號在 (0.92,0.39)，不能寫死
MISSION_TABS = ("一般", "定期", "期間限定")
MISSION_TAB_X = {"一般": 0.37, "定期": 0.62, "期間限定": 0.86}
BALL = (0.50, 0.73)                # 「用力拉！」畫面的彈珠
PULL_TO = (0.50, 0.93)
RESULT_TAP = (0.50, 0.80)          # 轉蛋結果／開蛋動畫：點下方空白處往下走（蛋格在 0.36～0.47）


def txt_of(items: List[Item]) -> str:
    return "".join(S.norm(i["text"]) for i in items)


def tab(items: List[Item], name: str, dev: Optional[str] = None) -> Action:
    tap_y, y0 = S.tab_bar(dev)        # dev 沒給＝iPhone 7／8（0.95, 0.95）
    it = S.find(items, name, y0=y0)
    return S.tap((it["x"] if it else TAB_X[name], tap_y), f"底部分頁：{name}")


def has_orb_words(items: List[Item]) -> bool:
    return any(w in S.norm(i["text"]) for i in items for w in ("寶珠", "接關", "付款", "CONTINUE"))


def lone_button_danger(items: List[Item]) -> bool:
    """禮物內文會寫「購買合作活動新手禮包時…」，只有單獨的按鈕字才算危險。"""
    return any(S.norm(i["text"]).upper() in ("接關", "購買", "付款", "CONTINUE", "使用寶珠") for i in items) or \
        any(w in S.norm(i["text"]) for i in items for w in ("使用寶珠", "寶珠不足"))


# ---------- 任選轉蛋市場：抽轉蛋 ----------
def badge_count(items: List[Item]) -> Optional[int]:
    for it in items:
        m = re.fullmatch(r"(\d{1,3})/150", S.norm(it["text"]))
        if m and 0.30 <= it["y"] <= 0.40:
            return int(m.group(1))
    return None


def is_target_header(t: str) -> bool:
    t = S.norm(t)
    return bool(re.search(r"保證1體.?.?6?限定角色", t)) and "獸神" not in t and "MYBEST" not in t.upper()


def target_select(items: List[Item], cost: int = DRAW_COST) -> Optional[Item]:
    """價錢是 cost 那一列的「選擇」：價錢在選擇鈕下方約 0.06。
    40：標題（選擇鈕上方約 0.07）還要是「保證1體★6限定角色」（同頁有 20 個徽章、沒有「限定」的同名轉蛋）。
    20、10：只對價錢；抽錯列由確認框（任選徽章 N 張）和抽完徽章剛好少 N 擋。"""
    for b in items:
        if S.norm(b["text"]) != "選擇" or b["x"] < 0.7:
            continue
        price = [p for p in items if p["x"] > 0.75 and 0.02 <= p["y"] - b["y"] <= 0.09 and re.fullmatch(r"\d{2,3}", S.norm(p["text"]))]
        head = [h for h in items if h["x"] < 0.65 and 0.03 <= b["y"] - h["y"] <= 0.11 and is_target_header(h["text"])]
        # 20、10 也排除獸神祭、MY BEST 那幾列（示範畫面裡它們是 70、150，以防價錢讀錯或改價）
        other = [h for h in items if h["x"] < 0.65 and 0.03 <= b["y"] - h["y"] <= 0.11 and
                 ("獸神" in S.norm(h["text"]) or "MYBEST" in S.norm(h["text"]).upper())]
        if price and S.norm(price[0]["text"]) == str(cost) and (head or (cost != DRAW_COST and not other)):
            return b
    return None


def draw_screen(items: List[Item]) -> Optional[str]:
    t = txt_of(items)
    if "還能繼續累積徽章" in t and "確定要抽轉蛋" in t:
        return "draw_notice"
    if "確定要進行" in t and any(S.norm(i["text"]) == "轉蛋" and 0.60 <= i["y"] <= 0.78 for i in items):
        return "draw_confirm"          # 內容（任選徽章 40 張、保證★6限定）在 draw_step 檢查，不對就停
    if "用力拉" in t or "再一次" in t:
        return "draw_pull"
    if "轉蛋結果" in t:
        return "draw_result"
    return None


def draw_step(sc: str, items: List[Item], mem: Dict[str, Any], allow: bool) -> Optional[Action]:
    """抽轉蛋相關畫面。sc 是一般分類（market／blank…）。回傳 None 表示不歸這裡管。"""
    ds = draw_screen(items)
    if ds == "draw_notice":
        if not mem.get("draw_pending"):
            return S.stop("跳出「確定要抽轉蛋嗎？」，但腳本沒有要抽：不點")
        b = S.find(items, "是", y0=0.55, y1=0.75)
        return S.tap(b, "注意（還能繼續累積徽章）：是") if b else S.wait("注意：找不到「是」")
    if ds == "draw_confirm":
        t = txt_of(items)
        if mem.get("drawing"):
            return S.wait("轉蛋確認框：已按轉蛋，等它關掉")      # 框淡出前還看得到，不要再點、也不算錯
        if not mem.get("draw_pending"):
            return S.stop("轉蛋確認框，但腳本沒有要抽：不點")
        # 「徽章」OCR 會讀成「微章」（2026-11-21 15:06 iPhone 8 A01，整輪被擋下）：只要求「任選?章40張」
        cost = mem.get("draw_cost", DRAW_COST)
        if has_orb_words(items) or not re.search(rf"任選.?章{cost}張", t) or \
                (cost == DRAW_COST and not re.search(r"保證1體.?.?6?限定角色", t)):
            return S.stop(f"轉蛋確認框不是「任選徽章 {cost} 張」" + ("的保證★6限定" if cost == DRAW_COST else "") + "：不抽", fatal=True)
        b = next((i for i in items if S.norm(i["text"]) == "轉蛋" and 0.60 <= i["y"] <= 0.78), None)
        if not b:
            return S.wait("轉蛋確認框：找不到「轉蛋」鈕")
        mem["draw_pending"] = False
        mem["drawing"] = True
        mem["draw_n"] = mem.get("draw_n", 0) + 1
        return S.tap(b, f"轉蛋確認（任選徽章 {cost} 張）：轉蛋（第 {mem['draw_n']} 抽）")
    if ds == "draw_pull" and mem.get("drawing"):
        mem["pulls"] = mem.get("pulls", 0) + 1
        if mem["pulls"] > 8:
            return S.stop("轉蛋：彈珠拉了 8 次還在")
        why = "再一次！（中大獎特效，重拉）" if "再一次" in txt_of(items) else "用力拉！"
        return {"kind": "drag", "x": BALL[0], "y": BALL[1], "x2": PULL_TO[0], "y2": PULL_TO[1], "ms": 450,
                "why": f"轉蛋：{why}把彈珠往下拉再放開"}
    if mem.get("draw_pending") and sc in ("blank", "unknown", "loading", "menu_other") and \
            not S.has(items, "任選轉蛋市場", exact=False, y1=0.25):
        return S.wait("按了選擇／是，等確認框")             # 過場：不能走「開場動畫點中央」
    if sc == "market" and allow:
        n = badge_count(items)
        if mem.get("drawing"):
            # 抽完回到市場：徽章要少 40，不然就停（可能沒抽成或扣錯）。連線中、數字還沒更新時先等，連續兩張一樣才算
            if n is None or "連線中" in txt_of(items):
                return S.wait("抽完回到市場：等徽章數")
            if mem.get("after_read") != n:
                mem["after_read"] = n
                return S.wait(f"抽完回到市場：徽章 {n}，再看一次確認")
            mem.pop("after_read", None)
            before = mem.get("badges_before")
            cost = mem.get("draw_cost", DRAW_COST)
            mem["drawing"] = False
            mem["pulls"] = 0
            if before is not None and n != before - cost:
                return S.stop(f"抽完徽章從 {before} 變成 {n}，不是少 {cost}", fatal=True)
            mem["draws_done"] = mem.get("draws_done", 0) + 1
            by = mem.setdefault("draws_by", {})
            by[str(cost)] = by.get(str(cost), 0) + 1
            mem["market_scroll"] = mem["select_taps"] = 0
        if n is None:
            return S.wait("任選轉蛋市場：讀不到徽章數")
        mem["badges"] = n
        missing = mem.setdefault("missing_tiers", [])
        cost = next((c for c in mem.get("tiers") or [DRAW_COST] if n >= c and c not in missing), None)
        if cost is None:
            return None                      # 不夠抽（或剩下的檔都找不到）：交回簽到流程（回主選單）
        if mem.get("draw_cost") != cost:
            mem["draw_cost"], mem["market_scroll"] = cost, 0     # 換檔：重新找（可能在上面，也可能在下面）
        label = "保證1體★6限定角色" if cost == DRAW_COST else f"{cost} 個徽章的轉蛋"
        b = target_select(items, cost)
        if not b:
            k = mem["market_scroll"] = mem.get("market_scroll", 0) + 1
            if k > 10:
                missing.append(cost)
                if cost == DRAW_COST:
                    mem["draw_missing"] = True
                return S.wait(f"任選轉蛋市場：找不到{label}，換下一檔")
            # 清單先往下捲 5 次（第一次在 B22 第 3 列、B23 第 2 列；順序每個帳號不一樣），再往上捲 5 次
            down = k <= 5
            return {"kind": "drag", "x": 0.45, "y": 0.80 if down else 0.55, "x2": 0.45, "y2": 0.55 if down else 0.80,
                    "ms": 500, "why": f"任選轉蛋市場：往{'下' if down else '上'}找「{label}」（第 {k} 次）"}
        if mem.get("draw_pending") and mem.get("select_taps", 0) >= 3:
            return S.stop("點了 3 次「選擇」都沒跳確認框")
        mem["draw_pending"] = True
        mem["badges_before"] = n
        mem["select_taps"] = mem.get("select_taps", 0) + 1
        return S.tap(b, f"任選轉蛋市場：{label}（徽章 {n}）選擇")
    if mem.get("drawing") and sc == "popup":
        # 抽轉蛋途中跳出不認得的彈窗（箱子滿了之類）：不亂點空白處，只按單獨的 OK
        b = next((i for i in items if S.norm(i["text"]).upper() == "OK"), None)
        return S.tap(b, "轉蛋途中的彈窗：OK") if b else S.stop("轉蛋途中跳出不認得的彈窗")
    if mem.get("drawing") and sc in ("blank", "unknown", "loading", "menu_other") and \
            not S.has(items, "任選轉蛋市場", exact=False, y1=0.25):
        # 開蛋動畫、轉蛋結果（有些結果畫面讀不到「轉蛋結果」、只剩頂部列和底部分頁）：點下方空白處往下走
        if sc == "loading":
            return S.wait("轉蛋：連線中")
        if S.find(items, "主選單", y0=S.tab_bar(mem.get("dev"))[1]) and "轉蛋結果" not in txt_of(items) and not ds:
            # 下方有分頁列、卻沒有「轉蛋結果」：已經離開轉蛋畫面、回到選單頁了（2026-11-29 A10：最後一抽後
            # 回到主選單，點空白處點到冒險清單、開出「解放條件」彈窗，連點 60 次）。不能再點空白處。
            b = S.ok_button(items)
            if b and mem.get("menu_ok", 0) < 3:
                mem["menu_ok"] = mem.get("menu_ok", 0) + 1
                return S.tap(b, "抽完回到選單頁：先按彈窗的 OK")
            return None                      # 交給簽到流程（回主選單、記這一抽）
        mem["anim_taps"] = mem.get("anim_taps", 0) + 1
        if mem["anim_taps"] > 60:
            return S.stop("轉蛋動畫點了 60 次還沒回到市場")
        return S.tap(RESULT_TAP, "轉蛋動畫／結果：點下方空白往下")
    if ds == "draw_result" and mem.get("drawing"):
        mem["anim_taps"] = mem.get("anim_taps", 0) + 1
        if mem["anim_taps"] > 60:
            return S.stop("轉蛋結果點了 60 次還沒回到市場")
        return S.tap(RESULT_TAP, "轉蛋結果：點下方空白往下")
    return None


# ---------- 人氣投票轉蛋（只看不抽） ----------
def vote_status(items: List[Item]) -> Optional[str]:
    """轉蛋分頁（注目轉蛋）的第一欄。not_drawn：還看得到 13 週年人氣投票轉蛋；drawn：第一欄是別的轉蛋。"""
    t = txt_of(items)
    if not S.has(items, "注目轉蛋", y1=0.22):
        return None
    top = "".join(S.norm(i["text"]) for i in items if 0.20 <= i["y"] <= 0.72)
    if "人氣" in top or "選擇轉蛋" in top or "前100名" in top:
        return "not_drawn"
    # 第一欄是一般轉蛋：它的「注目角色」「單抽轉蛋」在 0.56～0.79（B22、B23、B11）
    first = "".join(S.norm(i["text"]) for i in items if 0.20 <= i["y"] <= 0.80)
    if re.search(r"注目角色|單抽轉蛋", first):
        return "drawn"
    return None


# ---------- 領獎流程（簽到之後；從主選單開始，最後回主選單） ----------
PHASES = ("vote", "gift", "mission")
MISSIONS_ON = False     # 2026-11-21 使用者：先排除左下角任務的領獎（規則留著，打開這個就會做）


def screen_of(items: List[Item]) -> str:
    t = txt_of(items)
    if S.has(items, "禮物箱", y1=0.22):
        # 禮物箱頁本來就有「全部刪除」，內文也可能寫「購買」：只認單獨的按鈕字
        if lone_button_danger(items):
            return "danger"
        return "gift_detail" if S.find(items, "領取", y0=0.75, y1=0.92) or S.has(items, "禮物", y0=0.24, y1=0.33) else "gift_list"
    base = S.classify(items)
    if base == "danger":
        return "danger"
    if S.has(items, "領取獎勵", y0=0.30, y1=0.45) or "已一併領取" in t:
        return "mission_popup"
    if ("任務追加" in t or "獲得獎勵" in t) and S.ok_button(items):
        return "mission_popup"
    if (S.has(items, "任務", y1=0.22) or "階段提升任務" in t) and (
            S.has(items, "定期", y0=0.20, y1=0.30) or S.has(items, "一般", y0=0.20, y1=0.30)):
        return "mission"
    if S.has(items, "注目轉蛋", y1=0.22):
        return "gacha_top"
    return base


def after_gift() -> str:
    return "mission" if MISSIONS_ON else "done"


def gift_rows(items: List[Item]) -> List[Item]:
    """禮物清單裡還沒領的列。還沒領的標題下方右邊有「領取期限 還有 N 日」，領過就消失
    （B22 示範 134304 → 134320）；「New」標記常常太淡讀不到（2026-11-21 15:10 A01 漏領一個），只當備用。
    回傳要點的位置（標題那一行的中間）。"""
    out = []
    for it in items:
        t = S.norm(it["text"])
        if "領取期限" in t and it["x"] > 0.55 and 0.22 <= it["y"] <= 0.85:
            out.append({"text": "領取期限", "x": 0.50, "y": it["y"] - 0.03})
    if out:
        return out
    for it in items:
        t = S.norm(it["text"]).upper()
        if it["x"] < 0.30 and 0.20 <= it["y"] <= 0.80 and re.match(r"^[NH]E[WN]", t):
            out.append({"text": "New", "x": 0.50, "y": it["y"] + 0.02})
    return out


def rewards_step(items: List[Item], mem: Dict[str, Any], gift_icon: Optional[tuple] = None) -> Action:
    """gift_icon：這張截圖裡禮物圖示的 (x, y, 分數)（主選單才需要，由 gacha_icon.find_gift_icon 算）。"""
    sc = screen_of(items)
    mem["screen"] = sc
    phase = mem.setdefault("phase", PHASES[0])
    if sc == "danger":
        return S.stop("危險畫面（寶珠／購買／接關）：不點、全部停止", fatal=True)
    if sc in ("blank", "loading") or "連線中" in txt_of(items):
        return S.wait("過場／連線中")
    a = S.common_step(sc, items, mem)          # 連線錯誤、定位、升級、程式錯誤…和其他腳本一樣處理
    if a:
        return a
    if sc in ("home", "gacha_top", "gift_list", "gift_detail", "mission", "mission_popup"):
        mem["stray"] = 0
    if phase == "done":
        if sc == "home":
            return {"kind": "done", "why": "領獎做完，回到主選單"}
        return tab(items, "主選單", mem.get("dev"))

    # --- 1. 人氣投票轉蛋：只看第一欄 ---
    if phase == "vote":
        if sc == "gacha_top":
            st = vote_status(items)
            mem["vote_looks"] = mem.get("vote_looks", 0) + 1
            if st or mem["vote_looks"] >= 5:
                mem["vote"] = st or "unknown"
                mem["phase"] = "gift"
                return tab(items, "主選單", mem.get("dev"))
            return S.wait("轉蛋分頁：等第一欄載入")
        if sc == "home":
            mem["vote_taps"] = mem.get("vote_taps", 0) + 1
            if mem["vote_taps"] > 3:
                mem["vote"] = "unknown"
                mem["phase"] = "gift"
                return S.wait("點了 3 次轉蛋分頁都沒進去，跳過人氣投票檢查")
            return tab(items, "轉蛋", mem.get("dev"))
        return _stray(sc, items, mem)

    # --- 2. 禮物箱 ---
    if phase == "gift":
        if sc == "home":
            if mem.get("gift_entered"):
                mem["phase"] = after_gift()
                if mem["phase"] == "done":
                    return {"kind": "done", "why": "領獎做完，回到主選單"}
                return S.wait("禮物箱做完")
            if not gift_icon:
                mem["gift_miss"] = mem.get("gift_miss", 0) + 1     # 圖示有閃光動畫，某幾張比對不到
                if mem["gift_miss"] >= 6:
                    return S.stop("主選單找不到禮物箱圖示")
                return S.wait("主選單：找禮物圖示")
            if mem.get("gift_taps") and mem.get("gift_home_looks", 0) < 2:
                mem["gift_home_looks"] = mem.get("gift_home_looks", 0) + 1
                return S.wait("剛點了禮物圖示，等畫面切換")
            mem["gift_home_looks"] = 0
            mem["gift_taps"] = mem.get("gift_taps", 0) + 1
            if mem["gift_taps"] > 3:
                return S.stop("點了 3 次禮物圖示都沒進到禮物箱")
            return S.tap((gift_icon[0], gift_icon[1]), f"主選單：禮物箱圖示（比對 {gift_icon[2]:.2f}）")
        if sc == "gift_detail":
            mem["gift_entered"] = True
            b = S.find(items, "領取", y0=0.75, y1=0.92)
            if not b:
                mem["gift_no_claim"] = mem.get("gift_no_claim", 0) + 1
                if mem["gift_no_claim"] >= 3:
                    mem["gift_skipped"] = True
                    mem["phase"] = after_gift()
                    return tab(items, "主選單", mem.get("dev"))
                return S.wait("禮物內容：沒有「領取」鈕，先等")
            if mem.get("gift_wait", 0) > 0:
                mem["gift_wait"] -= 1
                return S.wait("禮物：已按領取，等框關掉")
            mem["gift_wait"] = 2
            mem["gifts"] = mem.get("gifts", 0) + 1
            if mem["gifts"] > 15:
                mem["gift_more"] = True          # 還有沒領完的（清單沒往下捲）：記下來，換任務
                mem["phase"] = after_gift()
                return tab(items, "主選單", mem.get("dev"))
            return S.tap(b, f"禮物：領取（第 {mem['gifts']} 個）")
        if sc == "gift_list":
            mem["gift_entered"] = True
            rows = gift_rows(items)
            if not rows:
                mem["gift_empty_looks"] = mem.get("gift_empty_looks", 0) + 1
                if mem["gift_empty_looks"] >= 2:
                    mem["phase"] = after_gift()
                    return tab(items, "主選單", mem.get("dev"))
                return S.wait("禮物箱：看有沒有 New")
            mem["gift_empty_looks"] = 0
            return S.tap(rows[0], "禮物箱：點開有 New 的禮物")
        return _stray(sc, items, mem)

    # --- 3. 任務 ---
    if phase == "mission":
        if sc == "mission_popup":
            b = S.ok_button(items)
            if b and mem.get("mstate") == "after":
                mem["mtab"], mem["mstate"] = mem.get("mtab", 0) + 1, "tab"     # 這頁領完，換下一頁
            return S.tap(b, "任務：獎勵彈窗 OK") if b else S.wait("任務彈窗：等 OK")
        if sc == "home":
            if mem.get("mission_entered"):
                mem["phase"] = "done"
                return {"kind": "done", "why": "領獎做完，回到主選單"}
            b = S.find(items, "任務", y0=0.78, y1=0.90)
            mem["mission_taps"] = mem.get("mission_taps", 0) + 1
            if not b or mem["mission_taps"] > 3:
                return S.stop("主選單找不到「任務」或點了 3 次沒進去")
            return S.tap(b, "主選單：任務")
        if sc == "mission":
            mem["mission_entered"] = True
            i = mem.setdefault("mtab", 0)
            if i >= len(MISSION_TABS):
                mem["phase"] = "done"
                return tab(items, "主選單", mem.get("dev"))
            name = MISSION_TABS[i]
            st = mem.setdefault("mstate", "tab")
            if st == "tab":
                t = S.find(items, name, y0=0.20, y1=0.30)
                if not t:
                    # OCR 會把「定期」讀成「侯期」：找不到兩次就點固定位置（示範截圖量的）
                    mem["tab_miss"] = mem.get("tab_miss", 0) + 1
                    if mem["tab_miss"] < 2:
                        return S.wait(f"任務：找不到「{name}」分頁")
                    t = {"x": MISSION_TAB_X[name], "y": 0.25}
                mem["tab_miss"] = 0
                mem["mstate"] = "claim"
                mem["mlooks"] = 0
                return S.tap(t, f"任務：{name} 分頁")
            if st == "claim":
                # 底部中間的「一併領取」（OCR 會讀成「苏領取」）；左邊的「未領取獎勵」標籤不算
                b = next((i for i in items if S.norm(i["text"]).endswith("領取") and 0.82 <= i["y"] <= 0.93
                          and 0.35 <= i["x"] <= 0.65), None)
                mem["mlooks"] = mem.get("mlooks", 0) + 1
                if not b:
                    if mem["mlooks"] >= 3:
                        # 分頁可能還沒切過去（點完常要載入）：先重點一次分頁，第二次還是沒有才換下一頁
                        mem["tab_tries"] = mem.get("tab_tries", 0) + 1
                        if mem["tab_tries"] >= 2:
                            mem["mtab"], mem["tab_tries"] = i + 1, 0
                        mem["mstate"] = "tab"
                    return S.wait(f"任務 {name}：找不到「一併領取」")
                mem["tab_tries"] = 0
                mem["mstate"] = "after"
                mem["mlooks"] = 0
                return S.tap(b, f"任務 {name}：一併領取")
            # after：等「領取獎勵」彈窗；沒有就是這頁沒東西可領（鈕是灰的），換下一頁
            mem["mlooks"] = mem.get("mlooks", 0) + 1
            if mem["mlooks"] >= 3:
                mem["mtab"], mem["mstate"] = i + 1, "tab"
            return S.wait(f"任務 {name}：等領取彈窗")
        return _stray(sc, items, mem)
    return S.stop(f"不認得的領獎階段 {phase}")


def _stray(sc: str, items: List[Item], mem: Dict[str, Any]) -> Action:
    """不在預期畫面（只算連續的，認得的畫面會歸零）：先等 5 張（多半是過場），說明框按 OK，
    其他回主選單；連續 15 張就停。"""
    mem["stray"] = mem.get("stray", 0) + 1
    if mem["stray"] > 15:
        return S.stop(f"領獎：一直停在認不出的畫面（{sc}）")
    if mem["stray"] < 6 or mem["stray"] % 3:
        return S.wait(f"領獎：等畫面（{sc}）")
    b = S.ok_button(items)
    if b and sc in ("popup", "info_popup"):
        return S.tap(b, "說明彈窗：OK")
    return tab(items, "主選單", mem.get("dev"))
