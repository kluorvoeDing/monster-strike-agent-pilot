"""
弱關 BOSS 先試友情（2026-12-08，使用者規則）：每個 BOSS 波次先打一發合理的友情（撞 ≥2 顆隊友），
用上方紫色大血條（boss_hp）量這一發的傷害，再決定這一波後面怎麼打。只讀圖、只決定 pick，不碰手機。

範圍（in_scope，全部成立才介入；其他情況 loop.py 完全照原本 smart）：
- 書庫關：畫面模組是 ms.screens.library **而且** 關卡 source＝"library_sweep" **而且** difficulty＝"極"
  （已有證據的低難度；究極、活動、訓練冒險、連線、刷羈絆一律不變）；aim＝"smart"；全自動（半自動不走這裡）。
- 收圖模式優先：loop 的 collect.stall() 回 pick 時根本不呼叫這裡（不消耗試打、不記狀態）；拖回合那一發（kind="collect"）不算試打。
  stall 回 None 但收圖對這一波還沒結束（collect.wave_open：上限沒用完、HP 沒鎖存、還沒拍夠；例如 BOSS 倒數 1 暫時不拖）
  也不接手：照原本 smart、不量、不動試打狀態。收圖對本波結束（拍夠／拖滿／HP 鎖存／整場上限）或 MS_TRAP_COLLECT 沒設才開始試打。

每一波（波次＝loop 換算過的 BATTLE 數字 eyes.wave_read：新的一場從 1 開始、只收 +1／+2、誤讀沿用目前這一波；
換波規則和收圖模式共用 collect.wave_step：只有變大才換波；讀不到 None 不換波）：
1. 待試（pending）：出手前 boss_hp.read 讀到 BOSS 條（有層色）、這張讀得到 BATTLE 數字，而且 planner.combo 真的找到撞 ≥2 顆
   隊友的方向（tactics.plan_combo；退回「撞最近一顆隊友」不算）→ 這一發就是試打（kind="combo"、不放 SS）。
   找不到合理友情：這回合完全照原本 smart（smart 自己選了撞兩個隊友也一樣：不登記、不量、SS 照原本規則）、狀態維持待試、
   不算試打也不記無效；下一回合再找一次。
2. 量傷害（judge）：出手前的讀值 vs 停球後、敵人還沒動的那一張（loop 的 end 時刻：四張卡都回原位、shot_log.settled 同一張畫面，
   measure="end"）；那一刻沒量到（沒有 end、已經輪到別人）就用下一次決策的出手前畫面（measure="next_turn"）。
   - 進入下一波（BATTLE 變大）、damage()＝layer_change → 有效。
   - damage()＝ok：drop ≥ boss_hp.FRIEND_EFFECTIVE_DROP（暫定 0.216，不另訂門檻）→ 有效，否則效果差。
   - damage()＝unknown：停球後畫面完全沒有大血條（boss_hp.cleared＝True，友情把這一段打光時就是這樣）→ 有效；
     有外框讀不到（被擋）、讀不到圖、沒驗證的裝置（boss_hp.VERIFIED 以外）→ 未知（不當零傷）。
   - 試打那一發放了 SS → 未知（分不出是誰打的）。中間夾了別的出手（例如收圖拖回合）才量 → 未知。
   - 畫面整個變暗（暫停、對話框）時 cleared 可能誤回 True：end 量到 cleared 的，下一次決策再核對一次——同一波、出手前又讀到
     **同一個層色**（一種顏色＝BOSS 的一段，打光了就不會再出現同色）＝那一段其實沒打光，改用這張重算（measure="next_turn"）。
3. 結果：有效 → 本波後面有合理友情路線就繼續用友情（phase="follow"），沒有就 smart；效果差 → 本波照一般 smart，不再試；
   未知 → 本波最多再補試 1 次（MAX_TRIALS＝2 發），兩發都未知就本波照一般 smart。
同一回合重拉（球沒射出去，eyes.turn_id 不變）回同一發，不重算試打。

紀錄：pick["friend"]＝{wave, phase: trial|follow|skip, trial_n, before, layer, after, drop, result: effective|weak|unknown|pending,
reason, measure: end|next_turn|None, ss, last（上一次量測的結論，給下一發的紀錄看）}；loop 把它放進 shot_log 每發紀錄的 extra。
試打那一發的 friend dict 和 shot_log 的待寫紀錄是同一個物件：end 時刻量到就直接寫進那一發的紀錄。
"""
import math
from typing import Any, Callable, Dict, Optional, Tuple

from ms.battle import boss_hp as BH

KEY = "friend_trial"            # mem 裡的狀態（mem 每一場新建）
MAX_TRIALS = 2                  # 每一波最多試打幾發（1 發＋未知時補試 1 發）
DIFFICULTY = "極"
RESULT_ZH = {"effective": "有效", "weak": "效果差", "unknown": "未知", "pending": "待量"}


def in_scope(screens: Any, target: Any, aim: str, semi: bool = False) -> bool:
    """要不要介入。先看便宜的條件，都成立才 import 書庫畫面模組比對（範圍外不多 import 任何東西）。"""
    if semi or aim != "smart" or not isinstance(target, dict):
        return False
    if target.get("source") != "library_sweep" or target.get("difficulty") != DIFFICULTY:
        return False
    try:
        from ms.screens import library as LIB
    except Exception:
        return False
    return screens is LIB


def wave_step(cur: Optional[int], seen: Optional[int]) -> Tuple[Optional[int], bool]:
    """和收圖模式共用的換波規則（collect.wave_step）。用到才 import：loop 載入本模組時不能順便載入 collect。"""
    from ms.battle import collect as CL
    return CL.wave_step(cur, seen)


def collect_open(mem: Dict[str, Any], wave: Optional[int]) -> Tuple[bool, str]:
    """收圖模式對這一波還沒結束？（collect.wave_open，唯讀）。MS_TRAP_COLLECT 沒設就不 import collect、直接回「沒開」。
    還沒結束時（包括 BOSS 倒數 1 這種「這一發暫時不拖」）友情試打不接手：照原本 smart、不量、不動試打狀態。"""
    import os
    if not os.environ.get("MS_TRAP_COLLECT"):
        return False, "收圖模式沒開"
    from ms.battle import collect as CL
    return CL.wave_open(mem, wave)


def new_state() -> Dict[str, Any]:
    return {"wave": None, "status": "pending", "trials": 0, "pending": None, "turn": None, "cur": None, "last": None,
            "said": "", "off": ""}


def _pct(v: Any) -> str:
    return f"{float(v):.1%}" if isinstance(v, (int, float)) and math.isfinite(float(v)) else "—"


def judge(before: Optional[Dict[str, Any]], after: Optional[Dict[str, Any]], cleared_after: Optional[bool],
          wave_before: Optional[int], wave_after: Optional[int], ss: bool = False) -> Dict[str, Any]:
    """一發試打的效果（純函式）→ {result: effective|weak|unknown, reason, drop, after（比例或 None）, via}。
    before／after：boss_hp.read 的結果；cleared_after：after 那張的 boss_hp.cleared（after 讀得到時不用看）。"""
    aft = after.get("ratio") if isinstance(after, dict) else None
    out = {"after": aft, "drop": None, "via": ""}
    if ss:
        return dict(out, result="unknown", via="ss", reason="試打那一發放了 SS，分不出是誰打的傷害")
    if wave_before is not None and wave_after is not None and wave_after > wave_before:
        return dict(out, result="effective", via="wave", reason=f"已進入下一波（BATTLE {wave_before}→{wave_after}）")
    d = BH.damage(before, after)
    if d["state"] == "layer_change":
        return dict(out, result="effective", via="layer", reason=f"打穿一層（{d['why']}）")
    if d["state"] == "ok":
        drop = float(d["drop"])
        if isinstance(after, dict) and after.get("layer") is None:
            # 停球後 BOSS 條還在、但這一段整條黑（boss_hp：layer None、ratio 0）＝這一段打光了，條還沒消失：不比門檻
            return dict(out, drop=round(drop, 4), result="effective", via="emptied", reason=f"停球後這一段整條黑（打光了）：{d['why']}")
        ok = drop >= BH.FRIEND_EFFECTIVE_DROP
        rb = float(before["ratio"]) if isinstance(before, dict) else 1.0
        if not ok and rb < BH.FRIEND_EFFECTIVE_DROP and drop > BH.TOL:
            # 出手前剩的血就比門檻少：沒打光的部分扣血不可能達標，分不出友情夠不夠力 → 未知（照未知規則補試）
            return dict(out, drop=round(drop, 4), result="unknown", via="low_before",
                        reason=f"{d['why']}；出手前只剩 {rb:.1%}（< 門檻 {BH.FRIEND_EFFECTIVE_DROP:g}），沒打光就量不出夠不夠力，記未知")
        return dict(out, drop=round(drop, 4), result="effective" if ok else "weak", via="drop",
                    reason=f"{d['why']}（{'≥' if ok else '<'} 門檻 {BH.FRIEND_EFFECTIVE_DROP:g}）")
    if before is not None and after is None and cleared_after is True:
        return dict(out, result="effective", via="cleared", reason="停球後畫面上沒有大血條：這一段打光了")
    if before is not None and after is None and cleared_after is False:
        return dict(out, result="unknown", via="blocked", reason="停球後血條外框還在但讀不到（被擋住或特效），不當零傷")
    return dict(out, result="unknown", via="unknown", reason=f"無法確認（{d['why']}），不當零傷")


def recheck(m: Dict[str, Any], before: Dict[str, Any], wave_before: Optional[int], bar: Optional[Dict[str, Any]],
            wave: Optional[int]) -> Dict[str, Any]:
    """end 時刻量到「血條消失＝打光」的，下一次決策核對（防畫面整個變暗的誤判）：同一波又讀到同一個層色＝那一段沒打光，
    改用這一張重算（measure＝next_turn）。其他情況原樣回傳。"""
    if m.get("via") != "cleared" or m.get("measure") != "end":
        return m
    if wave is not None and wave_before is not None and wave > wave_before:
        return m
    if isinstance(bar, dict) and bar.get("layer") and bar.get("layer") == before.get("layer"):
        r = judge(before, bar, False, wave_before, wave)
        r["measure"] = "next_turn"
        r["reason"] = (f"停球後讀不到血條，但下一回合同一段（{bar['layer']}）還在：可能是畫面變暗誤判，改用下一回合重算："
                       + r["reason"])
        return r
    return m


def _settle(st: Dict[str, Any], p: Dict[str, Any], m: Dict[str, Any], log: Callable[[str], Any],
            moved: Optional[int] = None) -> None:
    """量測結論寫進試打那一發的 friend dict（還沒寫出的話會進那一發的紀錄）和狀態，決定本波接下來怎麼打。
    moved：這一張已經是新的一波（BATTLE 數字）＝結論只記錄、不改狀態（新的一波會重新待試），日誌不寫「本波…」。"""
    fr = p["friend"]
    fr.update(after=m.get("after"), drop=m.get("drop"), result=m["result"], reason=m["reason"], measure=m.get("measure"))
    st["last"] = {"wave": p["wave"], "trial_n": fr.get("trial_n"), "before": fr.get("before"), "after": m.get("after"),
                  "drop": m.get("drop"), "result": m["result"], "reason": m["reason"], "measure": m.get("measure")}
    head = f"友情試打結果（BATTLE {p['wave']} 第 {fr.get('trial_n')}/{MAX_TRIALS} 發，量法 {m.get('measure')}）：{RESULT_ZH[m['result']]}——{m['reason']}"
    if moved is not None or p["wave"] != st["wave"]:
        log(head + f"；已經換波（BATTLE {p['wave']}→{moved if moved is not None else st['wave']}），不影響新的一波")
        return
    if m["result"] == "effective":
        st["status"] = "effective"
        log(head + "；本波後面有合理友情路線就繼續用友情")
    elif m["result"] == "weak":
        st["status"] = "weak"
        log(head + "；本波改走一般智慧戰術，不再試")
    elif st["trials"] < MAX_TRIALS:
        st["status"] = "pending"
        log(head + f"；本波再補試 1 次（最多 {MAX_TRIALS} 發）")
    else:
        st["status"] = "unknown"
        log(head + f"；{MAX_TRIALS} 發都確認不了，本波改走一般智慧戰術")


def _friend(st: Dict[str, Any], phase: str, reason: str, bar: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    res = {"pending": "pending", "effective": "effective", "weak": "weak", "unknown": "unknown"}[st["status"]]
    return {"wave": st["wave"], "phase": phase, "trial_n": st["trials"] if phase == "trial" else None,
            "before": bar.get("ratio") if isinstance(bar, dict) else None, "layer": bar.get("layer") if isinstance(bar, dict) else None,
            "after": None, "drop": None, "result": "pending" if phase == "trial" else res, "reason": reason, "measure": None,
            "ss": False, "last": st.get("last")}


def _spot(me: Optional[int], balls: Dict[int, Any]) -> Optional[Tuple[float, float]]:
    b = balls.get(me) if me is not None and isinstance(balls, dict) else None
    try:
        return (float(b[0]), float(b[1])) if b is not None else None
    except (TypeError, ValueError, IndexError):
        return None


def _same_spot(pos: Any, me: Optional[int], balls: Dict[int, Any]) -> bool:
    """這一顆球還在出手時的位置（重拉才能沿用快取的角度；AGENTS 紅線 5）。容差沿用 eyes.STILL（eyes.still／ready 判「沒動」的同一個值，
    每個軸各自比）。任一邊不知道位置＝不算同一處。"""
    from ms.battle.eyes import STILL
    now = _spot(me, balls)
    if not pos or now is None:
        return False
    return abs(now[0] - pos[0]) <= STILL and abs(now[1] - pos[1]) <= STILL


def _say(st: Dict[str, Any], log: Callable[[str], Any], text: str) -> None:
    """同一句不重複寫（每一發都會經過這裡）。"""
    if text != st.get("said"):
        st["said"] = text
        log(text)


def step(st: Dict[str, Any], *, me: Optional[int], balls: Dict[int, Any], aspect: float, wave: Optional[int], turn: Any,
         shots: int, bar: Optional[Dict[str, Any]], cleared_fn: Callable[[], Optional[bool]],
         combo_fn: Callable[[], Tuple[Optional[Dict[str, Any]], str]],
         smart_fn: Callable[[], Tuple[Optional[Dict[str, Any]], str]], log: Callable[[str], Any]) -> Tuple[Optional[Dict[str, Any]], str]:
    """一次出手決策（不碰手機；讀圖結果由呼叫端傳入）。回傳格式同 tactics.choose：(pick, "") 或 (None, 不出手的原因)。
    bar：這一張出手前的 boss_hp.read；cleared_fn：這一張的 boss_hp.cleared（用到才呼叫）；shots：到目前為止拉了幾次（mem["shots"]）；
    combo_fn：tactics.plan_combo（只認 planner.combo 真的找到的）；smart_fn：原本的 tactics.choose（smart）。"""
    from ms.battle import tactics as TC

    def repull(p: Dict[str, Any]) -> None:
        """試打那一發重拉（球沒射出去）：跟著新的這一拉；之前（例如球還沒飛時誤判 all_down）量到的作廢，等這一拉停球再量。"""
        p["shot"] = shots + 1
        if p.get("m") is not None or p["friend"].get("result") != "pending":
            p["m"] = None
            p["friend"].update(after=None, drop=None, result="pending", measure=None, reason=p.get("reason0", ""))
            log("友情試打：同一顆球重拉（上一拉沒射出去），先前量到的作廢，等這一拉停球再量")

    # 0. 同一回合重拉（球沒射出去）：回同一發，不重算試打。快取的角度只在球還在出手位置時才沿用，球動過就重新量、重新決策
    cur = st.get("cur")
    if turn is not None and st.get("turn") == turn and cur is not None and (not cur.get("pick") or _same_spot(cur.get("pos"), me, balls)):
        p = st.get("pending")
        if p and p.get("turn") == turn:
            repull(p)
        if cur.get("pick"):
            pk = dict(cur["pick"])
            pk["why"] = pk["why"] + "（同一回合重拉，不重算試打）"
            return pk, ""
        pick, why = smart_fn()
        if pick and cur.get("friend"):
            pick = dict(pick, friend=cur["friend"])
        return pick, why

    # 1. 上一發試打還沒有結論：end 量到的先核對，沒量到的用這一張量（next_turn）
    #    同一顆球、之後沒有再拉過（shots 沒變）＝loop 以 fired_slot 判的重拉（中間夾了認不出輪到誰的畫面，turn_id 會變）：
    #    還是同一發試打，不量
    p = st.get("pending")
    if p and me is not None and me == p.get("me") and shots == p["shot"] and p.get("pick") and _same_spot(p.get("pos"), me, balls):
        repull(p)
        st["turn"], st["cur"] = turn, {"pick": p["pick"], "friend": p["friend"], "pos": p.get("pos")}
        pk = dict(p["pick"])
        pk["why"] = pk["why"] + "（同一顆球重拉，不重算試打）"
        return pk, ""
    if p:
        st["pending"] = None
        mm = p.get("m")
        if mm and mm.get("via") != "cleared":
            m = mm                               # end 量到、不需要核對變暗的結論：之後夾了別的出手也照用
        elif shots != p["shot"]:
            m = {"result": "unknown", "reason": "試打之後又拉了別的一發（例如收圖拖回合）才到下一次決策，分不出是哪一發的傷害",
                 "after": None, "drop": None, "via": "mixed"}
        elif mm:
            m = recheck(mm, p["before"], p["wave"], bar, wave)
        else:
            m = judge(p["before"], bar, cleared_fn() if bar is None else False, p["wave"], wave, bool(p["friend"].get("ss")))
        if not m.get("measure"):
            m = dict(m, measure="next_turn")
        w1, moved = wave_step(st["wave"], wave)
        _settle(st, p, m, log, moved=w1 if moved else None)

    # 2. 波次
    w, new = wave_step(st["wave"], wave)
    if new:
        if st["wave"] is not None:
            log(f"友情試打：BATTLE {st['wave']}→{w}，新的一波重新待試")
        st.update(wave=w, status="pending", trials=0)
    st["turn"], st["cur"] = turn, None
    boss = isinstance(bar, dict) and bar.get("label") == "BOSS" and bar.get("layer") in BH.LAYERS

    def friend_pick(phase: str, best: Dict[str, Any], why: str) -> Dict[str, Any]:
        pk, _ = TC.choose(me, balls, "combo", aspect, (), combo=lambda: (best, ""))
        if not pk or pk.get("kind") != "combo" or pk.get("fallback"):
            raise RuntimeError("撞兩個隊友的方向包成出手失敗")
        pk["why"] = why + pk["why"]
        return pk

    def trial(pk: Dict[str, Any]) -> Dict[str, Any]:
        st["trials"] += 1
        fr = _friend(st, "trial", "這一波第一次看到 BOSS 條，先試友情" if st["trials"] == 1 else "上一發試打結果未知，補試 1 次", bar)
        st["pending"] = {"turn": turn, "shot": shots + 1, "before": bar, "wave": st["wave"], "friend": fr, "m": None,
                         "me": me, "pick": pk, "reason0": fr["reason"], "pos": _spot(me, balls)}
        pk["friend"] = fr
        st["cur"] = {"pick": pk, "friend": fr, "pos": _spot(me, balls)}
        log(f"友情試打：BATTLE {st['wave']} 第 {st['trials']}/{MAX_TRIALS} 發，出手前 BOSS {bar['layer']} 剩 {_pct(bar['ratio'])}"
            f"（{fr['reason']}；這一發不放 SS）")
        return pk

    def smart(phase_reason: str) -> Tuple[Optional[Dict[str, Any]], str]:
        pick, why = smart_fn()
        fr = _friend(st, "skip", phase_reason, bar if boss else None)
        st["cur"] = {"pick": None, "friend": fr}
        return (dict(pick, friend=fr) if pick else None), why

    if st["status"] == "pending":
        if not boss:
            return smart_fn()                    # 沒有 BOSS 條（小怪波、中頭目、讀不到）：完全照原本
        if wave is None:
            _say(st, log, "友情試打：這張讀不到 BATTLE 數字，不開始試打，照智慧戰術")
            return smart("這張讀不到 BATTLE 數字，不開始試打")
        best, why_c = combo_fn()
        if best:
            pk = friend_pick("trial", best, f"友情試打 {st['trials'] + 1}/{MAX_TRIALS}：")
            return trial(pk), ""
        reason = f"找不到合理友情（{why_c}），這回合照智慧戰術，維持待試"
        _say(st, log, f"友情試打：BATTLE {st['wave']} {reason}")
        return smart(reason)
    if st["status"] == "effective":
        best, why_c = combo_fn()
        if best:
            pk = friend_pick("follow", best, "本波友情有效，繼續用友情：")
            pk["friend"] = _friend(st, "follow", "本波友情試打有效", bar if boss else None)
            st["cur"] = {"pick": pk, "friend": pk["friend"], "pos": _spot(me, balls)}
            return pk, ""
        _say(st, log, f"友情試打：BATTLE {st['wave']} 本波友情有效，但這回合找不到合理友情路線（{why_c}），照智慧戰術")
        return smart(f"本波友情有效，但這回合找不到合理友情路線（{why_c}）")
    reason = "本波友情效果差，照一般智慧戰術" if st["status"] == "weak" else f"本波 {MAX_TRIALS} 發試打都確認不了，照一般智慧戰術"
    return smart(reason)


def choose(dev: Any, mem: Dict[str, Any], me: Optional[int], balls: Dict[int, Any], battle: Optional[int], turn: Any,
           smart_fn: Callable[[], Tuple[Optional[Dict[str, Any]], str]],
           combo_fn: Callable[[], Tuple[Optional[Dict[str, Any]], str]], log: Callable[[str], Any]) -> Tuple[Optional[Dict[str, Any]], str]:
    """loop.py 的掛點（只在 in_scope 成立、收圖模式沒有接手時呼叫）：讀出手前的 BOSS 條，交給 step。
    任何例外：這一場之後都不再介入（off），照原本智慧戰術。"""
    st = mem.setdefault(KEY, new_state())
    say = lambda t: log(f"[{getattr(dev, 'name', '?')}] {t}")
    if st.get("off"):
        return smart_fn()
    try:
        open_, why_c = collect_open(mem, battle)
    except Exception as e:
        open_, why_c = True, f"查收圖狀態失敗（{type(e).__name__}: {e}）"
    blocked = False
    try:
        blk = st.get("collect_block")             # 收圖模式擋住友情試打的這一波：{wave, n（擋了幾發）}
        if open_:
            w = battle if battle is not None else (blk or {}).get("wave")
            if blk and w is not None and blk.get("wave") is not None and w > blk["wave"]:
                say(f"友情試打：BATTLE {blk['wave']} 整波收圖都沒結束（擋了 {blk['n']} 發），那一波沒有友情試打")
                blk = None
            if not blk:
                blk = st["collect_block"] = {"wave": w, "n": 0}
                say(f"友情試打：收圖模式 BATTLE {w if w is not None else '?'} 還沒結束（{why_c}），收圖對這一波結束前照智慧戰術，不試打、不量")
            blk["n"] += 1
            blocked = True
        elif blk:
            st["collect_block"] = None
            if battle is not None and blk.get("wave") is not None and battle > blk["wave"]:
                say(f"友情試打：BATTLE {blk['wave']} 整波收圖都沒結束（擋了 {blk['n']} 發），那一波沒有友情試打")
            else:
                say(f"友情試打：收圖模式 BATTLE {blk.get('wave')} 結束了（{why_c}；之前擋了 {blk['n']} 發），開始試打")
    except Exception as e:                   # 收圖這一段出錯：同 step 出錯，這一場之後不再介入，照原本智慧戰術
        st["off"] = f"{type(e).__name__}: {e}"
        st["pending"] = None
        try:
            say(f"友情試打出錯，這一場之後不再試打，照智慧戰術：{st['off']}")
        except Exception:
            pass
        return smart_fn()
    if blocked:
        return smart_fn()
    try:
        png, name = dev.last_png, dev.name
        bar = BH.read(png, name) if png else None
        return step(st, me=me, balls=balls, aspect=dev.aspect(), wave=battle, turn=turn, shots=int(mem.get("shots", 0)),
                    bar=bar, cleared_fn=lambda: BH.cleared(png, name) if png else None, combo_fn=combo_fn,
                    smart_fn=smart_fn, log=say)
    except Exception as e:
        st["off"] = f"{type(e).__name__}: {e}"
        st["pending"] = None
        try:
            say(f"友情試打出錯，這一場之後不再試打，照智慧戰術：{st['off']}")
        except Exception:
            pass
        return smart_fn()


def on_end(dev: Any, mem: Dict[str, Any], rec: Any, battle: Optional[int], log: Callable[[str], Any]) -> None:
    """loop 的 end 時刻（四張卡都回原位、球停了、敵人還沒動；和 shot_log.settled 同一張畫面）：試打那一發還沒量就量。
    只量一次；那一發的待寫紀錄（rec.pend）要還在、是同一發、還沒輪到別人，否則留給下一次決策用出手前畫面量。"""
    st = mem.get(KEY)
    try:
        p = st.get("pending") if st and not st.get("off") else None
        if not p or p.get("m") is not None or int(mem.get("shots", 0)) != p["shot"]:
            return
        pend = getattr(rec, "pend", None)
        if not pend or pend.get("friend") is not p["friend"] or pend.get("passed"):
            return
        png, name = dev.last_png, dev.name
        after = BH.read(png, name) if png else None
        clr = (BH.cleared(png, name) if png else None) if after is None else False
        m = judge(p["before"], after, clr, p["wave"], battle, bool(p["friend"].get("ss")))
        m["measure"] = "end"
        p["m"] = m
        p["friend"].update(after=m["after"], drop=m["drop"], result=m["result"], reason=m["reason"], measure="end")
        log(f"[{name}] 友情試打停球後量到（BATTLE {p['wave']} 第 {p['friend'].get('trial_n')}/{MAX_TRIALS} 發）："
            f"{RESULT_ZH[m['result']]}——{m['reason']}" + ("（下一回合再核對一次不是畫面變暗）" if m.get("via") == "cleared" else ""))
    except Exception as e:
        try:
            log(f"[{getattr(dev, 'name', '?')}] 友情試打停球後量測失敗，留給下一回合量：{type(e).__name__}: {e}")
        except Exception:
            pass
