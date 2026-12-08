"""
看一張戰鬥畫面：輪到第幾顆、四顆球在哪、每個答案的依據是什麼（2026-12-01）。只讀圖，不碰手機。
單人（farm_training）、連線（farm_coop）、刷羈絆（farm_bond）都一場用一個 Eyes。

球的位置依序用：球號樣板 → 文字辨識的 1st～4th → 球自己的樣子（ball_tracker，要看過開場）
→ 單人、另外三顆都找到時，輪到的那顆用沒被擋住的部分找（連續兩張都在同一個地方才用，來源寫「部分球圖」）。
1P～4P 是玩家編號，分得出是第幾顆時才由呼叫端用 add() 補。每個位置都記下截圖時間和來源。

不會用到舊位置，靠這幾條（2026-12-01 審查時都重現過出錯）：
- 每換一次輪到的人（變成 None 也算），turn_id 就加 1，turn_t 重新算；第一次出手只用 turn_t 之後看到的球（balls()）。
- 中斷（暫停、離開遊戲、離開戰鬥畫面、太久沒看）就全部忘掉，回來重新看（interrupt／away／GAP_S）。
- 同一顆要再拉：只用上一發之後、最後兩張截圖都看到而且沒動的球（still()），而且出手後沒有離開過原位。
  離開過＝射出去了（就算又停回原位附近），同一回合不管多久都不能再拉，不然可能剛好換人、用舊方向射了下一顆。
  多人房可能漏看別人，所以輪次變過、滿 MOVED_S 秒才能再拉；單人四顆都看得到，要中斷過（暫停…）才行。
- 開場只在自己按了出擊之後到「第一次出手、輪到別顆、不是第 1 關、中斷」之前算（opening），關掉就不會再打開。
- 第幾關用呼叫端換算過的波次（see 的 wave＝wave_read 的讀值）；沒給才用這張的 battle_no（連線、刷羈絆）。
"""
import os
import pickle
import re
import sys
import time
from typing import Any, Dict, List, Optional, Tuple

from ms import ROOT as HERE
sys.path.insert(0, HERE)
from ms.battle import tracker as BT  # noqa: E402
from ms.battle import view as V  # noqa: E402
from ms.screens import common as S  # noqa: E402
from ms.battle import turn as TV  # noqa: E402

GAP_S = 20.0             # 這麼久沒看畫面就當作中斷過。半自動等使用者時，主手機約 10～14 秒看一次，不能比它短
OPEN_GAP_S = 6.0         # 開場時只要這麼久沒看，就不再當成開場（可能已經有人射過）
OPEN_WAIT_S = 120.0      # 按出擊後這麼久才看到戰鬥畫面，就不當成開場
STILL = 0.012            # 兩張截圖的球位置差這麼少，才算沒動
MOVED = 0.03             # 球離開出手的位置這麼多，就是真的射出去了（停著的起伏最多 6 px＝0.005～0.008）
MOVED_S = 30.0           # 射出去之後輪次變過（單人是中斷過），而且過了這麼久，才可能是新的回合
KEEP_S = 24 * 3600.0     # 記住的樣子最多留一天
OLD_TRIES = 30           # 接回時，看這麼多張卡面還沒全部對上，就當成別隊的
NEVER = float("inf")


def battle_no(items: List[Dict[str, Any]]) -> Optional[int]:
    """左下角 BATTLE 下面的數字（第幾關）。讀不到回 None。"""
    b = next((i for i in items if S.norm(i["text"]).upper().startswith("BATTLE") and i["x"] < 0.15 and i["y"] > 0.75), None)
    if not b:
        return None
    n = next((S.norm(i["text"]) for i in items if i is not b and i["x"] < 0.15 and 0 < i["y"] - b["y"] < 0.035), "")
    return int(n) if re.fullmatch(r"[0-9]{1,2}", n) and 1 <= int(n) <= 20 else None      # 「①」的 isdigit() 也是 True


WAVE_JUMPS = (1, 2)      # 換波只收比目前大 1 或 2（4 讀不到時 3→5 合法）
OCR = object()           # Eyes.see 的 wave 沒給：用這張的 battle_no


def wave_step(cur: Optional[int], seen: Optional[int]) -> Tuple[Optional[int], bool]:
    """BATTLE 數字合理性（單人主迴圈每張戰鬥畫面用一次）：(目前的波次, 這張讀到的 battle_no) →（波次, 是不是換波）。
    目前的波次：自己按出擊的新一場從 1 開始；接回、還沒讀到過（None）時第一個讀到的照收。
    之後只收 cur+1、cur+2；變小（2↔3 跳動）、跳太多（main16pm 開場把 1 讀成 7）、讀不到（None）都不換波。"""
    if seen is None:
        return cur, False
    if cur is None or seen - cur in WAVE_JUMPS:
        return seen, True
    return cur, False


def wave_read(cur: Optional[int], seen: Optional[int], hold: bool = False) -> Tuple[Optional[int], Optional[int]]:
    """→（新的目前波次, 這張給下游用的讀值）。讀值：讀不到＝None（下游照「讀不到」處理）；讀到但不合理＝目前波次；
    合理＝讀到的。下游（Eyes 開場、收圖模式、友情試打）拿到的讀值不會比目前波次小，所以它們「變大才換波」不會被誤讀卡住。
    hold：自己按出擊的新一場、還沒有人射過（單人只有自己會射，波次不可能變）：讀值照算，目前波次不動
    （開場只讀錯一張 2 時，Eyes 照舊只算一張不像開場，不會把整場鎖在 2）。"""
    w, _ = wave_step(cur, seen)
    return (cur if hold else w), (None if seen is None else w)


class Eyes:
    def __init__(self, dev_name: str, rect: Any) -> None:
        self.dev, self.rect = dev_name, rect
        from ms.core.devices import PROFILES
        # 文字（OCR）讀到的球號換球心要知道這台畫面多高（view.balls；iPhone 7／8 結果和沒給一樣）
        self.game_h = V.game_h(PROFILES[dev_name]["aspect"]) if dev_name in PROFILES else None
        self.turns, self.tracker = TV.TurnReader(dev_name), BT.Tracker(TV.BADGE_Y[dev_name] - TV.PANEL_UP)
        self.slot: Optional[int] = None          # 輪到第幾顆
        self.how = ""                            # 怎麼知道的（圓牌／卡面／橘色條）
        self.n = 0                               # 連續幾張都是同一顆
        self.turn_t = NEVER                      # 從哪一張截圖起是這一顆；還沒看就是 NEVER（沒有位置可以用）
        self.turn_id = 0                         # 輪到的人每變一次（包含變成 None、中斷）就加 1
        # 第幾回合（記球的樣子用）：有人射過（acted），而且連續兩張都是另一顆，才算下一回合。只看錯一張、看不清楚又變回來都不算
        self.round, self.round_slot, self.acted = 0, None, True
        self.next_slot: Optional[int] = None     # 上一張看到、還沒確認的另一顆
        self.seen_t = self.last_t = 0.0          # 最後一張、倒數第二張截圖的時間
        self.done_t = 0.0                        # 上一張看完的時間：截圖卡很久時，開始截圖的時間看不出來
        self.start_t = 0.0                       # 什麼時候按出擊
        self.opening = False                     # 還在開場：沒有人射過，球都在開場位置
        self.waiting = False                     # 接回時等卡面對上，才能當成開場（opening）
        self.all_down = False                    # 四張卡都確定在原位：球停了、敵人行動前後
        self.pos: Dict[int, Any] = {}            # {第幾顆: (x, y, 截圖時間, 來源, 相似度)}
        self.prev: Dict[int, Any] = {}           # 上一次（更早的截圖）看到的位置
        self.err = ""
        self.fresh = False                       # 這一場還沒有人射過（存檔用；射過、中斷過就一直是 False）
        self.old: Any = None                     # 接回時讀回來、還沒核對完的紀錄
        self.odd = 0                             # 連續幾張看起來不是開場
        self.open_why = ""                       # 開場時看到什麼不像開場（日誌用）
        self.matched: set = set()                # old 裡已經對上的卡
        self.misses, self.used_old = 0, False
        self.part: Any = None                    # 上一張用沒被擋住的部分找到的：(第幾顆, x, y, 截圖時間)
        self.solo = False                        # 單人（farm_training 會設）
        self.cut = self.left = False             # 上一次拉弓之後：中斷過／那顆球離開過出手的位置
        self.shot: Any = None                    # 上一次拉弓：(第幾顆, x, y, 時間, turn_id)；不知道球在哪就是 None
        self.carry_d: Dict[int, Any] = {}        # 上一場同一隊確認過的樣子 {第幾顆: (卡面, 樣子)}，卡面對上才用（carry）
        self.carry_miss = 0
        self.carried: set = set()                # 已經沿用上一場樣子的格

    def start(self, t: float) -> None:
        """自己按了出擊：接下來的第一場戰鬥是開場。"""
        self.interrupt()
        self.opening, self.fresh, self.start_t = True, True, t
        self.odd, self.open_why = 0, ""

    def interrupt(self) -> None:
        """中間有一段沒看到（暫停、離開遊戲、使用者自己出手）：之前看到的全部不能用，也不再是開場。"""
        self._forget()
        self.waiting = False
        self.opening, self.fresh, self.cut = False, False, True
        self.matched = set()
        self.tracker.restart()

    def _forget(self) -> None:
        self.slot, self.how, self.n, self.turn_t, self.all_down = None, "", 0, NEVER, False
        self.turn_id += 1
        self.pos, self.prev, self.part, self.next_slot = {}, {}, None, None

    def away(self) -> None:
        """這張不是戰鬥畫面（載入、過場、彈窗…）：位置和輪次重新看。離開久了就不再是開場（下次 see() 看間隔）。"""
        if self.pos or self.slot is not None:
            self._forget()

    def fired(self, n: Optional[int] = None, at: Any = None) -> None:
        """自己拉了：之後都不是開場。n、at：拉的是第幾顆、當時在哪（重拉時看它有沒有離開過）。"""
        self.opening = self.fresh = False
        self.cut = self.left = False
        self.acted = True
        self.shot = (n, at[0], at[1], time.time(), self.turn_id) if n and at else None

    def own_shot(self) -> None:
        """使用者自己出手：球會動，也看不出從哪裡射出去。換人以前不能因為球停住就當成還沒射。"""
        self.interrupt()
        self.fired()

    def save(self, path: str) -> None:
        """把這一場記住的卡面、球的樣子存起來：遊戲中斷後接回同一場時要用（不存位置、輪到誰）。
        2026-12-01：A28 接回時第 1、4 張圓牌都認不出，第 4 顆的樣子也忘了，接回也不能出手。
        讀回來的還沒核對完（old）時不能用新的蓋掉，只更新 fresh（射過就不能再當開場）。"""
        d = dict(self.old, fresh=self.fresh) if self.old else {
            "t": time.time(), "dev": self.dev, "fresh": self.fresh, "art": self.turns.art, "strip_bad": self.turns.strip_bad,
            "tpl": self.tracker.tpl, "area": self.tracker.area, "twins": self.tracker.twins, "looks": self.tracker.looks,
            "round": self.round, "round_slot": self.round_slot, "acted": self.acted, "labelled": self.tracker.labelled,
            "miss": self.tracker.miss}
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + ".tmp", "wb") as f:
            pickle.dump(d, f)
        os.replace(path + ".tmp", path)

    def load(self, path: str, t: float) -> str:
        """接回中斷的關卡：先忘掉位置和輪次，再讀回上次記住的樣子。回說明文字；沒有或不能用就回 ""。
        讀回來的先放在 old，四張卡面都和現在的畫面對上才啟用（_check_old）：中間可能換過隊伍，
        用舊隊的樣子會把別顆球認成自己（2026-12-01 審查用真圖重現過誤射）。
        上次一發都沒射（fresh）：四張卡面都對上之後才照開場處理，learn() 會再核對四個位置、第 1 關、輪到第 1 顆
        （沒有卡面就先當開場的話，中間換過隊或自己打過都看不出來）。"""
        self.interrupt()
        self.old, self.matched, self.misses = None, set(), 0
        try:
            with open(path, "rb") as f:
                d = pickle.load(f)
            if d["dev"] != self.dev or not 0 <= time.time() - d["t"] < KEEP_S or len(d["art"]) < 4:
                return ""
            dict(d["tpl"]), dict(d["area"]), list(d["twins"]), set(d["strip_bad"])
            if "looks" not in d:                     # 以前的檔案沒有寫樣子怎麼來的
                d["looks"] = {n: [BT._look(x, b, "old") for x, b in zip(ts, d["area"][n])] for n, ts in d["tpl"].items()}
            # 接回後多半還是同一回合：接著算，不能把同一回合當成兩個
            rd, rs, act, lab = int(d.get("round", 0)), d.get("round_slot"), bool(d.get("acted", True)), bool(d.get("labelled"))
            if not all(set(x) >= {"t", "b", "kind", "turns"} for ls in d["looks"].values() for x in ls):
                return ""
        except Exception:                            # 檔案壞了、格式不同都當成沒有
            return ""
        self.old, self.round, self.round_slot, self.acted, self.tracker.labelled = d, rd, rs, act, lab
        if isinstance(d.get("miss"), dict):          # 沒記到樣子的原因：接回後接著累計（只用來查原因）
            self.tracker.miss = {int(n): dict(v) for n, v in d["miss"].items() if isinstance(v, dict)}
        if d["fresh"]:
            self.start(t)
            self.opening, self.waiting = False, True        # 卡面對上（_check_old）才打開
        return (f"讀到上次記住的 {len(d['art'])} 張卡面、{len(d['tpl'])} 顆球，四張卡面都對上才會用"
                + ("；上次一發都沒射，照開場處理" if d["fresh"] else ""))

    def carry(self, path: str) -> str:
        """開新的一場：讀同一個帳號上一場打完時記住的球的樣子（2026-12-06）。回說明文字；沒有或不能用回 ""。
        起因：12/5～6 A01、A28 連打時，輪到的球在最上排、球號被 BOSS／ENEMY 血條整個蓋住，這一場還沒在兩個回合看過它，
        40 秒找不到球就停（一晚 3 次）。同一隊每場都是同樣的角色，球的樣子不會變。
        只帶在兩個回合用球號確認過的（BT._trusted），而且每一格的卡面都要和現在對上才用那一格（_check_carry）：
        第 4 格是幫手，每場不同，卡面對不上就不帶；中間換過隊伍、換過順序也一樣。"""
        self.carry_d, self.carry_miss, self.carried = {}, 0, set()
        try:
            with open(path, "rb") as f:
                d = pickle.load(f)
            if d["dev"] != self.dev or not 0 <= time.time() - d["t"] < KEEP_S:
                return ""
            lab = bool(d.get("labelled"))
            for n, ls in dict(d.get("looks") or {}).items():
                # 上一場自己也是沿用來的：只算上一場自己看到的回合（own），在兩個回合重新確認過才往下傳（不然每天都打就永遠不過期，
                # KEEP_S 失效；只濾掉又會變成隔一場才沿用一次。第四十七、四十八輪審查）
                ls = [dict(x, turns=set(x.get("own") or ())) if x.get("carried") else x for x in ls]
                g = BT._trusted(ls, lab) if all(set(x) >= {"t", "b", "kind", "turns"} for x in ls) else []
                if g and n in d["art"]:
                    self.carry_d[int(n)] = (d["art"][n], [{**{k: v for k, v in x.items() if k != "own"}, "turns": set(x["turns"]), "carried": True} for x in g[:BT.LOOKS]])
        except Exception:                            # 檔案壞了、格式不同都當成沒有
            self.carry_d = {}
            return ""
        return (f"上一場確認過第 {'、'.join(str(n) for n in sorted(self.carry_d))} 顆的樣子，卡面對上的格才沿用"
                if self.carry_d else "")

    def _check_carry(self, a: Any) -> None:
        """上一場的樣子：這一格的卡面和現在對上就合併進來。看了 OLD_TRIES 張還沒對上的格（多半是幫手）就丟掉。"""
        hit = [k for k, (art, _) in self.carry_d.items()
               if max(TV._ncc(self.turns._patch(a, k, up), art) for up in (True, False)) >= TV.ART_MIN]
        if hit:
            tr = self.tracker
            tr.use({**tr.looks, **{k: (tr.looks.get(k, []) + self.carry_d[k][1])[:4 * BT.LOOKS] for k in hit}})
            for k in hit:
                self.carry_d.pop(k)
                self.carried.add(k)
        if len(self.turns.art) == 4:              # 這場四張卡都認得了才開始數：卡片還在進場時不算（第四十七輪審查）
            self.carry_miss += 1
            if self.carry_miss >= OLD_TRIES:
                self.carry_d = {}

    def _check_old(self, a: Any) -> None:
        """讀回來的四張卡面都和現在的畫面對上（可以分好幾張圖），才合併進來用。
        這一場自己已經認得四張卡、看了 OLD_TRIES 張還沒全部對上，就是別隊的，整份丟掉。"""
        d = self.old
        for k in range(1, 5):
            if k not in self.matched and max(TV._ncc(self.turns._patch(a, k, up), d["art"][k]) for up in (True, False)) >= TV.ART_MIN:
                self.matched.add(k)
        if len(self.matched) == 4:
            tr = self.tracker
            tr.use({n: (tr.looks.get(n, []) + d["looks"].get(n, []))[:4 * BT.LOOKS] for n in {*tr.looks, *d["looks"]}}, d["twins"])
            self.turns.art = {**d["art"], **self.turns.art}
            self.turns.strip_bad |= set(d["strip_bad"])
            self.opening, self.waiting = self.opening or (self.waiting and self.fresh), False
            self.old, self.used_old = None, True
        elif len(self.turns.art) == 4:
            self.misses += 1
            if self.misses >= OLD_TRIES:
                self.old = None

    def see(self, png: str, items: List[Dict[str, Any]], t: float, strip_slot: Optional[int] = None, wave: Any = OCR) -> Optional[int]:
        """t：開始截圖的時間。strip_slot：橘色條（deck_slot）認到的。回輪到第幾顆。
        wave：這張是第幾關（單人主迴圈傳 wave_read 換算過的讀值，None＝讀不到）；沒給就用這張的 battle_no（連線、刷羈絆）。
        讀圖失敗就不知道輪到誰（回 None，不能只靠橘色條），原因放在 err。"""
        bn = battle_no(items) if wave is OCR else wave
        done = time.time()
        gap = max(t - self.seen_t, done - self.done_t) if self.seen_t else 0.0
        self.done_t = done
        if gap > GAP_S:
            self.interrupt()
        if gap > OPEN_GAP_S or (not self.seen_t and max(t, done) - self.start_t > OPEN_WAIT_S):
            self.opening = self.waiting = False      # 中間可能有人射過
        self.last_t, self.seen_t = self.seen_t, t
        slot, how, labels, found, part, self.all_down, self.err = None, "", {}, {}, None, False, ""
        text = {n: (xy[0], xy[1], 1.0) for n, xy in V.balls(items, self.game_h).items()}
        try:
            a = V.load(png, self.rect)
            if self.old:
                try:
                    self._check_old(a)
                except Exception:                    # 核對出錯就當成沒有，不能影響這一張的判斷
                    self.old = None
            if self.carry_d:
                try:
                    self._check_carry(a)
                except Exception:                    # 核對出錯就當成沒有
                    self.carry_d = {}
            st = self.turns.states(a, strip_slot)
            slot, how = self.turns.decide(st, strip_slot)
            self.all_down = all(s[0] == "down" for s in st)
            labels = {n: (float(v[0]), float(v[1]), float(v[2])) for n, v in V.find_labels(a).items()}
            known = {**text, **labels}
            # 單人只有自己會射（fired() 會關掉），所以要看到兩張不像開場（中間沒有清楚看到第 1 關、第 1 顆）才算：2026-12-01 17:01 iPhone 8
            # 卡片還在進場，第一張就認錯，之後永遠不記球的樣子，一發都沒射。多人房別人可能已經射過，一張就算
            odd = slot not in (None, 1) or bn not in (None, 1)
            if odd:
                self.odd += 1
                self.tracker._open = []              # 前後的畫面不能混在一起記
            elif slot == 1 and bn == 1:
                self.odd = 0                         # 清楚看到第 1 關、第 1 顆才重算，認不出的不算
            if odd and self.opening:
                self.open_why = f"第 {self.odd} 張看到輪到第 {slot or '?'} 顆、第 {bn or '?'} 關"
            if self.odd >= (2 if self.solo else 1):
                self.opening = self.fresh = False
        except Exception as e:
            a, slot, how, self.all_down, self.err = None, None, "", False, f"{type(e).__name__}: {e}"
            labels = {}
        if a is not None:
            try:                                     # 球圖出錯只是少一種找球的方法：圓牌和球號照用，不會因此亂認
                # 連線、刷羈絆先不用球圖（還沒驗證）。看不出輪到誰時不記：過關插播的劇情畫面變暗、蓋住一半的球，
                # 球號卻還看得到（2026-12-01 21:01 iPhone 7：把劇情圖記成第 1 顆的樣子，在別的地方像 0.77）
                if slot is not None and slot != self.round_slot:
                    if self.acted and slot == self.next_slot:        # 有人射過、連續兩張都是這一顆：下一回合，這一張開始收
                        self.round, self.round_slot, self.acted, self.tracker._lab = self.round + 1, slot, False, None
                    self.next_slot = slot
                else:
                    self.next_slot = None
                if self.opening and slot == 1 and bn == 1:
                    self.tracker.learn(a, known, self.round if self.round_slot == slot else self.round + 1)
                if self.solo and slot is not None and slot == self.round_slot:
                    self.tracker.learn_labels(a, labels, self.round)
                else:
                    self.tracker._lab = None
                found = self.tracker.see(a, known)
                if self.solo and slot is not None and slot == self.slot and slot not in {**known, **found}:
                    part = self.tracker.faint(a, slot, {**known, **found})
            except Exception as e:
                found, part, self.tracker.why = {}, None, f"球圖比對出錯：{type(e).__name__}: {e}"
        if slot != self.slot:
            self.slot, self.n, self.turn_t = slot, 0, t
            self.turn_id += 1
        self.n, self.how = self.n + 1, how
        before, self.part = self.part, (slot, part[0], part[1], t) if part else None
        if part and before and before[0] == slot and before[3] == self.last_t and max(abs(before[1] - part[0]), abs(before[2] - part[1])) <= STILL:
            self.add(slot, part[0], part[1], t, "部分球圖", part[2])
        for src, got in (("球圖", found), ("文字", {n: v for n, v in text.items() if n not in labels}), ("球號", labels)):
            for n, v in got.items():
                self.add(n, v[0], v[1], t, src, v[2])
        return slot

    def add(self, n: int, x: float, y: float, t: float, src: str, score: float = 1.0) -> None:
        """記下 t 那張截圖看到的第 n 顆。比已經記得的還舊就不收；同一張截圖只留最後一次。
        x 是比對到的位置，球號和球圖在這裡補上左右偏差（battle_view.LABEL_DX）：之後的 pos 都是球心。"""
        x = V.ball_x(n, x, src)
        old = self.pos.get(n)
        if old and old[2] > t:
            return
        s = self.shot
        if s and n == s[0] and t > s[3] and (abs(x - s[1]) > MOVED or abs(y - s[2]) > MOVED):
            self.left = True
        if old and old[2] < t:
            self.prev[n] = old
        self.pos[n] = (x, y, t, src, round(score, 2))

    def add_text(self, items: List[Dict[str, Any]], t: float) -> int:
        """放大後再辨識到的 1st～4th：只補這張還沒看到的球。回補了幾顆。"""
        new = {n: xy for n, xy in V.balls(items, self.game_h).items() if self.pos.get(n, (0, 0, 0.0))[2] < t}
        for n, xy in new.items():
            self.add(n, xy[0], xy[1], t, "放大文字")
        return len(new)

    def balls(self, since: Optional[float] = None) -> Dict[int, Any]:
        """since（預設這一回合開始）之後的截圖看到的球。"""
        since = self.turn_t if since is None else max(since, self.turn_t)
        return {n: p for n, p in self.pos.items() if p[2] >= since}

    def still(self, since: float) -> Dict[int, Any]:
        """since 之後，最後兩張截圖都看到、而且沒動的球（同一顆要再拉時用：確定球停了，也不是出手前的位置）。"""
        out = {}
        for n, p in self.balls(since).items():
            q = self.prev.get(n)
            if (q and p[2] == self.seen_t and q[2] == self.last_t and q[2] >= max(since, self.turn_t)
                    and abs(p[0] - q[0]) <= STILL and abs(p[1] - q[1]) <= STILL):
                out[n] = p
        return out

    def learn_pending(self) -> bool:
        """單人、還有球的樣子沒確認：這一回合要多看一張才出手。新回合在連續第 2 張才確認，那一張只能當「上一張」，
        第 3 張才比得到兩張、記得到樣子；第 2 張就出手的話，永遠只在有延誤的回合才記得到
        （2026-12-02 A28：第 3 顆只在第 1 回合記到，之後兩場都因為球號被擋、又不能用樣子找而停下）。"""
        return bool(self.solo and len(self.tracker.tpl) < len(BT.OPEN_X))

    def ready(self, fired_t: float, fresh_s: float, again: bool) -> Dict[int, Any]:
        """現在可以用的球：第一次出手用這一回合看到的；同一顆要再拉（again）用上一發 fresh_s 秒之後停住的。"""
        if not again:
            return self.balls()
        got = self.still(fired_t + fresh_s)
        s = self.shot
        if s is None:                            # 出手時不知道球在哪（半自動）：看不出有沒有射出去，球停住也不能當成還沒射
            got.pop(self.slot, None)             # 2026-12-01 21:59 A28：射出去 11 秒後、敵人行動中又請使用者選路線
        if s and self.left and (self.turn_id == s[4] or self.solo and not self.cut
                                or time.time() - s[3] < MOVED_S):
            got.pop(s[0], None)                  # 離開過出手的位置：上一發已經射出去了
        return got
