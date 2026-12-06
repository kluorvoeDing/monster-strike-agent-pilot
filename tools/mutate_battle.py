"""
逐一拿掉出手規則的保護，確認測試會失敗（2026-12-01 審查要求）。在暫存副本做，不動專案檔。
  python3 tools/mutate_battle.py          全部
  python3 tools/mutate_battle.py 15 35    只跑第 15、35 項
  python3 tools/mutate_battle.py --base   只跑原版
每一項都有自己的鎖資料夾（MS_LOCK_DIR）、msctl 和 fixtures 副本：2026-12-01 審查發現，共用時會碰到真正的帳號鎖，
同時跑的測試也會互相干擾，把不相干的失敗算成「抓到」（當時的 72／72、68／71 都不能用）。
- 一起跑 CONTROL 份沒改過的程式當對照，有一份沒過，整批都不算。
- 只有「測試判定不符」（FAIL 行、AssertionError）才算抓到；當掉、文字辨識失敗、逾時都另外列出來，不算。
- 每一項都列出是哪一條測試抓到的，要自己看是不是在測那個保護。結果寫在 tools/mutate_result.json。
"""
import json,os,re,sys,shutil,subprocess,tempfile,concurrent.futures as cf
SRC=os.getcwd()
M=[ # (檔, 原文, 改成, 說明)
('ms/battle/eyes.py','        since = self.turn_t if since is None else max(since, self.turn_t)','        since = 0','球不看這一回合'),
('ms/battle/eyes.py','            self.slot, self.n, self.turn_t = slot, 0, t','            self.slot, self.n, self.turn_t = slot, 0, (self.turn_t if self.turn_t != NEVER else t)','換人不更新 turn_t'),
('ms/battle/eyes.py','            self.turn_id += 1\n        self.n, self.how','            pass\n        self.n, self.how','換人不加 turn_id'),
('ms/battle/eyes.py','        if gap > GAP_S:\n            self.interrupt()','        if False:\n            self.interrupt()','太久沒看不算中斷'),
('ms/battle/eyes.py','max(t - self.seen_t, done - self.done_t) if','(t - self.seen_t) if','截圖卡很久不算'),
('ms/battle/eyes.py','        if gap > OPEN_GAP_S or','        if False or','開場很久沒看'),
('ms/battle/eyes.py','max(t, done) - self.start_t > OPEN_WAIT_S','False','按出擊後太久'),
('ms/battle/eyes.py','        if self.pos or self.slot is not None:\n            self._forget()','        pass','離開戰鬥不忘記'),
('ms/battle/eyes.py','if slot not in (None, 1) or battle_no(items) not in (None, 1):','if battle_no(items) not in (None, 1):','輪過別顆仍算開場'),
('ms/battle/eyes.py','if slot not in (None, 1) or battle_no(items) not in (None, 1):','if slot not in (None, 1):','看過第 2 關仍算開場'),
('ms/battle/eyes.py','and slot == 1 and battle_no(items) == 1:','and slot == 1:','讀不到第幾關也記'),
('ms/battle/eyes.py','            a, slot, how, self.all_down, self.err = None, None, "", False,','            a, slot, how, self.all_down, self.err = None, strip_slot, "橘色條", False,','看圖失敗用橘色條'),
('ms/battle/eyes.py','        self.tracker.restart()','        pass','中斷不清掉收集到一半的開場'),
('ms/battle/eyes.py','（重拉時看它有沒有離開過）。"""\n        self.opening = False','（重拉時看它有沒有離開過）。"""','射過仍算開場'),
('ms/battle/eyes.py','        self.opening, self.cut = False, True','        self.cut = True','中斷後仍算開場'),
('ms/battle/eyes.py','p[2] == self.seen_t and q[2] == self.last_t','True','停住不看最後兩張'),
('ms/battle/eyes.py','and q[2] >= max(since, self.turn_t)\n','\n','第一張可以是剛出手時'),
('ms/battle/eyes.py','and abs(p[0] - q[0]) <= STILL and abs(p[1] - q[1]) <= STILL','','不看有沒有動'),
('ms/battle/eyes.py','got = self.still(fired_t + fresh_s)','got = self.still(0)','重拉不看出手後'),
('ms/battle/eyes.py','        if not again:\n            return self.balls()','        if True:\n            return self.balls()','重拉不用停住'),
('ms/battle/eyes.py','            got.pop(s[0], None)  ','            pass  ','射出去了還重拉'),
('ms/battle/eyes.py','or time.time() - s[3] < MOVED_S','or True','射出去後永遠不能再拉'),
('ms/battle/eyes.py','or time.time() - s[3] < MOVED_S','or False','輪次變過就馬上重拉'),
('ms/battle/eyes.py','(self.turn_id == s[4] or self.solo','(self.solo','同一回合滿 30 秒就重拉'),
('ms/battle/eyes.py',' or self.solo and not self.cut','','單人夾一張認不出就當成換人'),
('ms/battle/eyes.py','self.solo and not self.cut','self.solo','單人暫停過也永遠不能拉'),
('ms/battle/eyes.py','        self.opening, self.cut = False, True','        self.opening = False','中斷不記 cut'),
('ms/battle/eyes.py','            self.left = True','            pass','飛行中離開過不記'),
('ms/battle/eyes.py','t > s[3] and (abs(x - s[1]) > MOVED or abs(y - s[2]) > MOVED)','t > s[3] and (abs(x - s[1]) > MOVED)','只看橫向有沒有離開'),
('ms/battle/eyes.py','t > s[3] and (abs(x - s[1]) > MOVED or abs(y - s[2]) > MOVED)','t > s[3] and (abs(y - s[2]) > MOVED)','只看縱向有沒有離開'),
('ms/battle/eyes.py','MOVED = 0.03 ','MOVED = 0.3 ','離開很遠才算射出去'),
('ms/battle/eyes.py','        self.solo = False  ','        self.solo = True  ','多人房也當成單人'),
('ms/battle/loop.py','    eyes.solo = True\n','','單人沒設 solo'),
('ms/battle/eyes.py','MOVED = 0.03 ','MOVED = 0.0 ','起伏也當成射出去'),
('ms/battle/loop.py','eyes.fired(slot, balls.get(slot))','eyes.fired()','單人沒記出手位置'),
('farm_coop.py','eyes.fired(turn, balls.get(turn))','eyes.fired()','連線沒記出手位置'),
('farm_bond.py','eyes.fired(me, balls.get(me))','eyes.fired()','羈絆沒記出手位置'),
('ms/battle/review.py','    if not isinstance(r.get("me"), int) or','    if False and','清關不看下一顆是誰'),
('ms/battle/eyes.py','        if old and old[2] > t:\n            return','        if False:\n            return','舊位置蓋新位置'),
('ms/battle/loop.py','            if eyes.n < 2:\n                continue','            if False:\n                continue','單人看一張就射'),
('ms/battle/loop.py','            eyes.away()            #','            pass            #','單人離開不通知'),
('ms/battle/loop.py','                eyes.interrupt()             # 暫停時','                pass             # 暫停時','單人暫停不中斷'),
('ms/battle/loop.py','                    eyes.interrupt()             # 使用者打過了','                    pass             # 使用者打過了','半自動自己打不中斷'),
('ms/battle/loop.py','                eyes.interrupt()    # 接回','                pass    # 接回','重開中斷仍算開場'),
('ms/battle/loop.py','            eyes.fired(slot, balls.get(slot))\n','','單人出手不關開場'),
('ms/battle/loop.py','t0 += time.time() - mem.get("pause_t", now)','t0 += 0','暫停不補時間'),
('ms/battle/loop.py','            if again and time.time() - fired_t < RESHOOT_S:','            if False:','單人重拉不等'),
('ms/battle/loop.py','            again = slot == fired_slot ','            again = False ','單人不分重拉'),
('ms/battle/loop.py','            if slot != fired_slot:\n                fired_slot = None\n','','輪過別顆不清上一發'),
('ms/battle/loop.py','mem.get("semi_key") != eyes.turn_id','mem.get("semi_key0") != slot and not mem.update(semi_key0=slot)','半自動編號只看第幾顆'),
('ms/battle/loop.py','if lost_s >= NO_TURN_S:               # 半自動','if False:               # 半自動','認不出不停'),
('ms/battle/loop.py','                    if stuck_s >= NO_BASIS_S:','                    if False:','找不到目標不停'),
('ms/battle/loop.py','                lost_s += waited\n                if lost_s >= NO_TURN_S:\n                    dev.keep("no_turn")\n                    raise RoundFailed(f"第','                if False:\n                    dev.keep("no_turn")\n                    raise RoundFailed(f"第','出手後確定不了不停'),
('ms/battle/loop.py','            if slot is None:\n                lost_s','            if slot is None:\n                stuck_s = 0.0\n                lost_s','認不出就把找不到目標歸零'),
('ms/battle/loop.py','idle_slot, lost_s, stuck_s = slot, 0.0, 0.0','idle_slot = slot','換人不歸零'),
('ms/battle/loop.py','min(now - battle_prev, LOOK_MAX_S)','(now - battle_prev)','兩張之間不設上限'),
('ms/battle/loop.py','            eyes.away()            # 位置和輪次重新看，不能沿用離開前的\n            battle_prev = 0.0','            eyes.away()            # 位置和輪次重新看，不能沿用離開前的','載入時間也算'),
('ms/battle/loop.py','and not semi_fn else 0.0\n            battle_prev','else 0.0\n            battle_prev','半自動也累計'),
('ms/battle/loop.py','            if fired_t and eyes.all_down and now - fired_t >= AIM_FRESH_S:','            if fired_t and eyes.all_down:','end 不等球停'),
('ms/battle/loop.py','            lost_s = stuck_s = 0.0\n            mem.pop("no_basis_why"','            mem.pop("no_basis_why"','出手不歸零'),
('farm_coop.py','            if not my_turn(eyes, slots, now, shot_slot, last_shot):','            if False:','連線不看輪到誰'),
('farm_coop.py','eyes.slot in slots and eyes.n >= 2 and','eyes.slot in slots and','連線看一張就射'),
('farm_coop.py','                eyes.interrupt()         # 離開','                pass         # 離開','連線離開遊戲不中斷'),
('farm_coop.py','            eyes.away()                     #','            pass                     #','連線離開戰鬥不通知'),
('farm_coop.py','balls = own() if again else','balls =','連線重拉用一般位置'),
('farm_coop.py','            again = turn == shot_slot\n','            again = False\n','連線不分重拉'),
('farm_coop.py','out = {n: b for n, b in BOARD.items() if b[2] >= since}','out = dict(BOARD)','兩人房共用不看時間'),
('farm_bond.py','            eyes.see(dev.last_png, items, t_cap, strip)\n','            pass\n','羈絆不看盤'),
('farm_bond.py','            mem["eyes"].away()','            pass','羈絆離開不通知'),
('farm_bond.py','    if again and time.time() - shot_t < RESHOOT_S:\n        return False','    if False:\n        return False','羈絆重拉不等'),
('farm_bond.py','    again = me == mem.get("shot_slot")','    again = False','羈絆不分重拉'),
('farm_bond.py','            if other:\n                mem["shot_slot"] = None','            if False:\n                mem["shot_slot"] = None','羈絆輪過別人不清'),
('farm_bond.py','if eyes.slot and eyes.n >= 2 and eyes.slot not in','if eyes.slot and eyes.slot not in','羈絆看到別人一張就算換人'),
('farm_bond.py','        if mem.get("shot_slot") and eyes.n < 2:','        if False:','羈絆看到自己另一顆一張就算換人'),
('farm_bond.py','(eyes.how != "圓牌" and eyes.n < 2) or','','羈絆橘色條看一張就拉'),
('farm_coop.py','            if turn and eyes.n >= 2 and turn != shot_slot:','            if turn and turn != shot_slot:','連線看到別人一張就算換人'),
('farm_coop.py','    shared = {2: (1, 2, 3, 4), 3: (1,)}.get(len(PARTY), ())','    shared = ()','連線重複的玩家編號也用'),
('ms/battle/loop.py','                mem["semi_turn"] = None\n                if semi_dec.get("skip")','                if semi_dec.get("skip")','半自動用過的決定不作廢'),
('web_console.py','    if not name or (name in LEGACY_OK and name not in UNGROUNDED):','    if name not in UNGROUNDED:','指揮艙只擋清單上的'),
('farm_bond.py','    if me not in my_slots or','    if','羈絆不看是不是自己'),
('farm_bond.py',' or mem.get("think_id") == eyes.turn_id','','羈絆不看思考中'),
('farm_bond.py','and eyes.n < 3:\n        return False','and False:\n        return False','羈絆候選多不多看'),
('farm_bond.py','if n not in shared and eyes.pos','if eyes.pos','羈絆重複的玩家編號也用'),
('ms/battle/turn.py',' and strip_slot in self.art','','沒看過原位也用橘色條'),
('ms/battle/turn.py',' and strip_slot not in self.strip_bad','','橘色條認錯過還用'),
('ms/battle/turn.py','        if len(up) == 1:\n            return up[0]','        if up:\n            return up[0]','兩張浮起也選'),
('ms/battle/turn.py','            self.strip_bad.add(strip_slot)','            pass','不記橘色條認錯'),
('ms/battle/tracker.py','        if min(solid(f, ys) for f, _ in use) < SOLID:','        if False:','不檢查四個位置有球'),
('ms/battle/tracker.py','SOLID = 28.0','SOLID = 19.0','有球的門檻降到 19'),
('ms/battle/tracker.py','        e[panel:] = BG','        pass','高度算到血條'),
('ms/battle/tracker.py','OPEN_N = 5 ','OPEN_N = 2 ','開場只要兩張'),
('ms/battle/tracker.py','need = 2 if all(len(lb) == len(OPEN_X) for _, lb in self._open[-2:]) else OPEN_N','need = 2 if self._open[-1][1] else OPEN_N','有一個球號就只要兩張'),
('ms/battle/tracker.py','if low < SAME or move > SHIFT:','if False:','不檢查球有沒有動'),
('ms/battle/tracker.py','if max(got) - min(got) > SHIFT:','if False:','不檢查球號有沒有動'),
('ms/battle/tracker.py','            self._open, self.why = [], "球已經不在開場位置"','            self.why = "球已經不在開場位置"','球號不在開場位置還留著前面收集的'),
('ms/battle/tracker.py','if n not in labels and not any(n in g for g in self.twins)]','if n not in labels]','同角色也認'),
('ms/battle/tracker.py','if any(abs(v[0] - OPEN_X[n - 1]) > 0.012 for n, v in labels.items()):','if False:','不檢查球號在開場位置'),
('ms/battle/tracker.py','        out: List[set] = []\n','        self.tpl = tpl\n        out: List[set] = []\n','先存樣子再分組'),
('ms/battle/tracker.py','        if len(self.tpl) < len(OPEN_X):\n            return {} ','        if False:\n            return {} ','沒記齊四顆就用樣子找'),
('ms/battle/tracker.py','labels[n][2] < SURE or not q','not q','球號不清楚也記'),
('ms/battle/tracker.py','max(abs(q[0] - x), abs(q[1] - y)) > SHIFT or len','len','球號在動也記'),
('ms/battle/tracker.py','            if v >= SAME and max(abs(dx), abs(dy)) <= SHIFT and','            if max(abs(dx), abs(dy)) <= SHIFT and','樣子不一樣也記'),
('ms/battle/tracker.py','            if v >= SAME and max(abs(dx), abs(dy)) <= SHIFT and','            if v >= SAME and','球的圖移開也記'),
('ms/battle/tracker.py','(u, v) in pos.items() if m != n)):','(u, v) in pos.items() if False)):','靠太近也記'),
('ms/battle/tracker.py','y + BOT > bottom or','','切到血條也記'),
('ms/battle/tracker.py','not HALF_W + NEAR <= x <= w - HALF_W - NEAR or','','貼著左右邊也記'),
('ms/battle/tracker.py','or len(tpl.get(n, [])) >= LOOKS','','樣子記幾種不設上限'),
('ms/battle/tracker.py','and all(_near(a, p, x, y)[0] < NEW_LOOK for p in tpl.get(n, [])):',':','一樣的樣子也一直記'),
('ms/battle/tracker.py','if not prev or prev[0].shape != a.shape:\n            return False\n        tpl, area','if not prev:\n            return False\n        tpl, area','記樣子不管畫面尺寸'),
('ms/battle/tracker.py','self._open, self._lab = [], None','self._open = []','中斷前後湊成連續兩張'),
('ms/battle/tracker.py','look(tpl[i], area[j]), look(tpl[j], area[i])) >= TWIN','0) >= TWIN','同角色不在附近找'),
('ms/battle/tracker.py','        if len(self.tpl) == len(OPEN_X):\n            return True','        if self.tpl:\n            return True','記到一顆就不再記開場'),
('ms/battle/tracker.py','np.maximum.reduce([_match(field, t) for t in self.tpl[n]])','_match(field, self.tpl[n][-1])','找球只用最後一種樣子'),
('ms/battle/eyes.py','                if self.solo:                        # 連線','                if True:                        # 連線','連線羈絆也用球號記樣子'),
('ms/battle/eyes.py','self.tracker.learn_labels(a, labels)','self.tracker.learn_labels(a, known)','文字讀到的球號也拿來記'),
('ms/battle/loop.py','不亂射，停下來", safe=True)','不亂射，停下來")','找不到目標不算安全停止'),
('ms/battle/loop.py','都認不出輪到誰，不亂射，停下來")','都認不出輪到誰，不亂射，停下來", safe=True)','認不出輪次也算安全停止'),
('ms/battle/tracker.py','SAME = 0.80 ','SAME = 0.20 ','開場每張要多像降到 0.20'),
('ms/battle/tracker.py','mid = np.median(np.stack([f for f, _ in use]), axis=0)','mid = use[-1][0]','高度只看最後一張'),
('ms/battle/tracker.py','        if self._open and self._open[-1][0].shape != a.shape:','        if False:','畫面尺寸變了不重來'),
('ms/battle/tracker.py','if min(solid(f, ys) for f, _ in use) < SOLID:','if max(solid(f, ys) for f, _ in use) < SOLID:','五張只要一張看得到球'),
('ms/battle/tracker.py','        if len(self._open) < need:','        if len(self._open) < 2:','不管要幾張，有兩張就記'),
('ms/battle/tracker.py','for u in list(keep.values()) + list(labels.values())):','for u in list(keep.values())):','樣子可以配到有球號的地方'),
('ms/screens/training.py','        if "不重開" in txt:','        if False:','放棄確認不停'),
('ms/screens/training.py','        if "要重開中斷的冒險" not in txt:','        if False:','只看標題就按是'),
('farm_event.py','in ("lost", "failed", "fatal")','in ("lost",)','一般失敗也接回'),
('ms/battle/view.py','LABEL_Y = (0.065, 0.70)','LABEL_Y = (0.13, 0.70)','球號從 0.13 找起'),
('ms/battle/view.py','LABEL_Y = (0.065, 0.70)','LABEL_Y = (0.095, 0.70)','球號從 0.095 找起'),
('ms/battle/review.py','and b == a + 1 and','and','清關不看關卡數字'),
('ms/battle/review.py','return (bool(r.get("sure")) and not r.get("blind") and len(r.get("pulls") or []) == 1 and','return (','清關不看是不是自己確定射的'),
('ms/battle/shot_log.py','and not self.pend["passed"]:      # 已經輪到別人',':      # 已經輪到別人','end 記到下一顆'),
('ms/battle/tactics.py','    if me not in balls:\n        return None','    if me not in balls and balls:\n        me = next(iter(balls))\n    if me not in balls:\n        return None','找不到自己就從別顆球出發'),
('web_console.py','    if blocked_reason(script_file):\n        return False, blocked_reason(script_file)\n','','start_farm 不擋'),
('web_console.py','    if meta.get("blocked"):\n        return None, meta["blocked"]\n','','battle_plan 不擋'),
('ms/battle/review.py','and r.get("pid") == os.getpid()','','檢討混進別支腳本'),
]
only = [a for a in sys.argv[1:] if a != "--base"]
TESTS = ["battle_flow", "battle_rules", "bond_nav", "coop_nav", "console_server", "training_nav", "event_nav"]
CONTROL, WORKERS, TIMEOUT = 3, 5, 600


def copy(src, dst):
    """APFS 複製（不佔空間、之後各改各的）；不支援就一般複製。"""
    if subprocess.run(["cp", "-cR", src, dst], capture_output=True).returncode:
        subprocess.run(["cp", "-R", src, dst], check=True)


def make():
    root = tempfile.mkdtemp(prefix="mut_")
    d, m = root + "/games/monster-strike", root + "/msctl"
    for x in (d, m, root + "/locks"):
        os.makedirs(x)
    for f in os.listdir(SRC):
        if f.endswith((".py", ".json", ".html")):
            shutil.copy(os.path.join(SRC, f), d)
    ms = os.path.realpath(os.path.join(SRC, "..", "..", "msctl"))
    for f in os.listdir(ms):                  # 只要程式和帳號清單；鎖、待同步、留著的遊戲記錄都不帶
        if f.endswith(".py") or f in ("accounts.json",):
            shutil.copy(os.path.join(ms, f), m)
    copy(os.path.join(ms, "build"), m + "/build")      # 文字辨識程式
    for f in ("tools", "stages", "assets", "ms", "ms_pilot", "docs"):      # ms：共用戰鬥主迴圈 ms/battle/loop.py（2026-12-07）
        copy(os.path.join(SRC, f), d + "/" + f)
    return root, d


def suites(d, root, names):
    """依序跑測試，回第一支沒過的：(測試, 種類, 哪幾條)。全部通過回 None。"""
    env = dict(os.environ, MS_LOCK_DIR=root + "/locks", TMPDIR=root)
    for t in names:
        try:
            r = subprocess.run([sys.executable, f"tools/test_{t}.py"], cwd=d, capture_output=True, text=True, timeout=TIMEOUT, env=env)
        except subprocess.TimeoutExpired:
            return t, "逾時", []
        if r.returncode:
            out = r.stdout + r.stderr
            fails = [x[5:].strip()[:90] for x in out.splitlines() if x.startswith("FAIL")]
            err = re.findall(r"^(\w+(?:Error|Exception|Expired)\b.*)$", out, re.M)
            if err and not err[-1].startswith("AssertionError") and not fails:
                return t, "當掉", [err[-1][:120]]
            return t, "抓到", fails[:4] or [x[:120] for x in err[-1:]] or [out[-150:]]
    return None


def run(k):
    root, d = make()
    try:
        if k < 0:                              # 對照：沒有改任何東西
            return k, "對照（原版）", suites(d, root, TESTS)
        f, a, b, name = M[k]
        s = open(f"{d}/{f}", encoding="utf-8").read()
        if s.count(a) < 1:
            return k, name, ("", "找不到原文", [])
        open(f"{d}/{f}", "w", encoding="utf-8").write(s.replace(a, b, 1))
        return k, name, suites(d, root, ["console_server"] if f == "web_console.py" else TESTS[-2:] if f in ("ms/screens/training.py", "farm_event.py") else TESTS[:4])
    finally:
        shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    _, _, bad = run(-1)
    print("原版單獨跑：", "全過" if not bad else bad, flush=True)
    if bad or "--base" in sys.argv:
        sys.exit(1 if bad else 0)
    ks = [k for k in range(len(M)) if not only or str(k) in only]
    jobs = ks[:len(ks) // 2] + [-1] * CONTROL + ks[len(ks) // 2:]       # 對照夾在中間，和其他項目同時跑
    with cf.ThreadPoolExecutor(WORKERS) as ex:
        out = list(ex.map(run, jobs))
    ctl = [o for o in out if o[0] < 0]
    res = [o for o in out if o[0] >= 0]
    ok = sum(bool(o[2]) and o[2][1] == "抓到" for o in res)
    valid = all(o[2] is None for o in ctl)
    print(f"同時跑的原版 {sum(o[2] is None for o in ctl)}/{len(ctl)} 全過" + ("" if valid else "：**這批結果不能用**"), [o[2] for o in ctl if o[2]])
    print(f"抓到 {ok}/{len(res)}")
    for k, name, r in res:
        print(k, name, "→", "沒抓到" if not r else f"{r[1]}｜{r[0]}｜" + "；".join(r[2]))
    if not only:                               # 只跑幾項時不蓋掉完整的結果
        f = open(os.path.join(SRC, "tools", "mutate_result.json"), "w", encoding="utf-8")
        json.dump({"valid": valid, "caught": ok, "total": len(res), "items": [{"k": k, "name": n, "result": r} for k, n, r in res]},
                  f, ensure_ascii=False, indent=1)
        f.close()
    sys.exit(0 if valid and ok == len(res) else 1)
