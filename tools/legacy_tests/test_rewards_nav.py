"""簽到後領獎（reward_screens＋gacha_signin 的抽轉蛋）離線重播。
真實畫面：tools/fixtures/rewards/（2026-11-21 使用者在 iPhone 8 示範 B22、B23；B11、B39 只看轉蛋分頁）。
iPhone 8 的遊戲區域是整個畫面，vision.json 的座標就是遊戲座標。"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # tools/legacy_tests/ → 專案根
sys.path.insert(0, os.path.join(ROOT, "legacy"))
sys.path.insert(0, ROOT)   # 專案根排最前：reward_screens 走根目錄 shim
import bond_screens as S  # noqa: E402
import gacha_signin as G  # noqa: E402
import reward_screens as RW  # noqa: E402

FIX = os.path.join(ROOT, "tools", "fixtures", "rewards")
FAILS = []


def load(n):
    return json.load(open(os.path.join(FIX, n + ".vision.json"), encoding="utf-8"))


def check(name, cond, detail=""):
    print(("ok  " if cond else "FAIL"), name, detail)
    if not cond:
        FAILS.append(name)


def near(a, x, y, d=0.04):
    return a.get("kind") == "tap" and abs(a["x"] - x) <= d and abs(a["y"] - y) <= d


G.OPTS.update(draw=True, rewards=True)
RW.MISSIONS_ON = True      # 任務規則保留、照樣測；實際執行預設關（使用者 2026-11-21 要求先排除）

# ---------- 抽轉蛋（B22：目標在第 3 列；B23：第 2 列） ----------
m = {"result": "already", "market_looks": 99}
a = G.signin_step(load("134209"), m)
check("B22 市場 40/150、目標還沒露出 -> 往下捲", a["kind"] == "drag" and "保證1體★6限定" in a["why"], str(a))
a = G.signin_step(load("134211"), m)
check("B22 捲到之後 -> 點「保證1體★6限定角色」那列的選擇（0.81,0.57）", near(a, 0.81, 0.57), str(a))
check("記下抽之前的徽章 40", m.get("badges_before") == 40 and m.get("draw_pending"))
a = G.signin_step(load("134216"), m)
check("注意：還能繼續累積徽章 -> 是", near(a, 0.31, 0.66), str(a))
a = G.signin_step(load("134219"), m)
check("確認框（任選徽章 40 張）-> 轉蛋（0.50,0.69）", near(a, 0.50, 0.69) and m.get("drawing"), str(a))
a = G.signin_step(load("134223"), m)
check("用力拉！ -> 把彈珠往下拉", a["kind"] == "drag" and a["y2"] > a["y"] and abs(a["y"] - 0.73) < 0.03, str(a))
a = G.signin_step(load("134500"), m)
check("再一次！（中大獎）-> 再拉一次，不是錯誤", a["kind"] == "drag" and "再一次" in a["why"], str(a))
for n in ("134226", "134238", "134243", "134245", "134513"):
    a = G.signin_step(load(n), m)
    check(f"轉蛋動畫／結果 {n} -> 點下方空白", near(a, 0.50, 0.80), str(a))
G.signin_step(load("134251"), m)         # 第一次讀到 0：再看一次確認
a = G.signin_step(load("134251"), m)
check("回到市場 0/150（少了 40）-> 不再抽，回主選單", a["kind"] == "tap" and "主選單" in a["why"] and m.get("draws_done") == 1, str(a))

m = {"result": "got"}
a = G.signin_step(load("134448"), m)
check("B23：目標在第 2 列 -> 直接點它的選擇", a["kind"] == "tap" and "保證1體★6限定" in a["why"], str(a))
check("B23 不會點到 20 個徽章那列（保證1體★6角色）", a["y"] < 0.70, str(a))

# 只有 0 個徽章：不抽
m = {"result": "already"}
a = G.signin_step(load("134824"), m)
check("徽章 0/150 -> 不抽、回主選單", "主選單" in a.get("why", ""), str(a))

# 抽完徽章沒有少 40 -> 全部停
m = {"result": "already", "drawing": True, "badges_before": 80}
G.signin_step(load("134251"), m)
a = G.signin_step(load("134251"), m)
check("抽完徽章從 80 變成 0（不是少 40）-> 停止", a["kind"] == "stop" and a.get("fatal"), str(a))

# 確認框出現但腳本沒有要抽 -> 不點
a = G.signin_step(load("134219"), {"result": "already"})
check("沒有要抽卻跳確認框 -> 停、不點轉蛋", a["kind"] == "stop", str(a))
# 確認框被改成寶珠 -> 停
orb = [dict(i, text=i["text"].replace("任選徽章40張", "寶珠5個")) for i in load("134219")]
a = G.signin_step(orb, {"result": "already", "draw_pending": True})
check("確認框是寶珠 -> 全部停", a["kind"] == "stop" and a.get("fatal"), str(a))
# --no-draw
G.OPTS["draw"] = False
a = G.signin_step(load("134211"), {"result": "already", "market_looks": 99})
check("關掉抽轉蛋（--no-draw）-> 不抽、回主選單", "主選單" in a.get("why", ""), str(a))
G.OPTS["draw"] = True

# 目標列的判斷
check("20 個徽章那列（保證1體★6角色，沒有限定）不算", not RW.is_target_header("保證1體大6角色！10連轉蛋"))
check("超獸神祭限定不算", not RW.is_target_header("保證1體超獸神祭限定角色！10連轉蛋"))
check("保證1體大6限定角色算", RW.is_target_header("保證1體大6限定角色！10連"))

# 2026-11-21 15:06 A01 實機：確認框「任選徽章」被讀成「任選微章」-> 還是要認得，按轉蛋
a = G.signin_step(load("a01_confirm_ocr_wei"), {"result": "already", "draw_pending": True})
check("確認框 OCR 讀成「任選微章40張」-> 照樣按轉蛋", near(a, 0.50, 0.69) and "轉蛋確認" in a["why"], str(a))
check("確認框是 20 張（不是 40）-> 停", G.signin_step([dict(i, text=i["text"].replace("40張", "20張")) for i in load("a01_confirm_ocr_wei")],
      {"result": "already", "draw_pending": True})["kind"] == "stop")

# ---------- 人氣投票轉蛋 ----------
for n, want in (("134254", "drawn"), ("134531", "drawn"), ("135118", "drawn"), ("135214", "not_drawn")):
    check(f"人氣投票 {n} -> {want}", RW.vote_status(load(n)) == want, str(RW.vote_status(load(n))))
m = {}
a = RW.rewards_step(load("134203"), m)
check("領獎開始在主選單 -> 點底部「轉蛋」圖示", near(a, 0.58, 0.95), str(a))
a = RW.rewards_step(load("135214"), m)
check("B39 第一欄是人氣投票 -> 記還沒抽、回主選單，不點轉蛋", m.get("vote") == "not_drawn" and near(a, 0.09, 0.95), str(a))

# ---------- 禮物箱 ----------
check("禮物箱頁有「全部刪除」不算危險畫面", RW.screen_of(load("134304")) == "gift_list")
check("禮物內文寫「購買」不算危險畫面", RW.screen_of(load("134307")) == "gift_detail")
m = {"phase": "gift"}
import gacha_icon as GI  # noqa: E402
a = RW.rewards_step(load("134302"), m, None)
check("主選單：禮物圖示在閃光動畫比對不到 -> 先等", a["kind"] == "wait", str(a))
_gi = GI.find_gift_icon(os.path.join(FIX, "134602.png"))
a = RW.rewards_step(load("134602"), m, _gi)
check("主選單 -> 點比對到的禮物圖示 (0.90,0.39)", near(a, 0.90, 0.39), str(a))
_ga = GI.find_gift_icon(os.path.join(ROOT, "tools", "fixtures", "gacha_signin", "demo2", "141324.png"))
check("11/07 A 帳號主選單也找得到禮物圖示（位置不同）", _ga is not None and abs(_ga[1] - 0.39) < 0.03, str(_ga))
check("市場頁、任務頁不會誤認成禮物圖示",
      GI.find_gift_icon(os.path.join(FIX, "134211.png")) is None and GI.find_gift_icon(os.path.join(FIX, "134338.png")) is None)
_g24 = GI.find_gift_icon(os.path.join(ROOT, "tools", "fixtures", "rewards", "live1129", "b24_home_gift_low_score.png"))
check("B24 主選單（背後角色很亮，分數 0.69）-> 位置對就認得禮物圖示", _g24 is not None and abs(_g24[0] - 0.90) < 0.02 and abs(_g24[1] - 0.39) < 0.02, str(_g24))
a = RW.rewards_step(load("134304"), m)
check("禮物箱 -> 點第一個有 New 的禮物", a["kind"] == "tap" and 0.2 < a["y"] < 0.35, str(a))
a = RW.rewards_step(load("134307"), m)
check("禮物內容 -> 領取 (0.50,0.86)", near(a, 0.50, 0.86), str(a))
a = RW.rewards_step(load("134320"), m)
a = RW.rewards_step(load("134320"), m)
check("沒有 New 了 -> 回主選單、換任務", near(a, 0.09, 0.95) and m["phase"] == "mission", str(a))
check("全部刪除從來沒被點", all("刪除" not in str(x) for x in (a,)))

# 2026-11-21 15:10 A01 實機：New 太淡讀不到，但第一列下面有「領取期限」-> 要點它（之前漏領）
_rows = RW.gift_rows(load("a01_gift_list_faint_new"))
check("A01 禮物箱：有領取期限的那一列算沒領（點標題 y≈0.26）", len(_rows) == 1 and abs(_rows[0]["y"] - 0.26) < 0.02, str(_rows))
check("B22 示範：5 個都沒領 -> 5 列", len(RW.gift_rows(load("134304"))) == 5, str(RW.gift_rows(load("134304"))))
check("B22 全部領完（沒有領取期限）-> 0 列", RW.gift_rows(load("134320")) == [])

# ---------- 任務 ----------
m = {"phase": "mission"}
a = RW.rewards_step(load("134602"), m)
check("主選單 -> 任務 (0.18,0.85)", near(a, 0.18, 0.85), str(a))
a = RW.rewards_step(load("134611"), m)
check("階段提升的獲得獎勵彈窗 -> OK", near(a, 0.50, 0.68), str(a))
a = RW.rewards_step(load("134338"), m)
check("任務頁 -> 先點「一般」分頁", near(a, 0.37, 0.25), str(a))
a = RW.rewards_step(load("134338"), m)
check("一般 -> 一併領取 (0.49,0.88)", near(a, 0.49, 0.88), str(a))
a = RW.rewards_step(load("134343"), m)
check("領取獎勵彈窗 -> OK", near(a, 0.50, 0.78), str(a))
a = RW.rewards_step(load("134338"), m)
check("一般做完 -> 換「定期」分頁", near(a, 0.62, 0.25), str(a))
a = RW.rewards_step(load("134348"), m)
check("定期分頁還沒換過去時再讀一次 -> 一併領取（不點觀看廣告）", near(a, 0.49, 0.88) and "廣告" not in a["why"], str(a))
for _ in range(4):      # 等 3 張沒有彈窗，第 4 張換頁
    a = RW.rewards_step(load("134356"), m)
check("一併領取是灰的（沒跳彈窗）-> 換「期間限定」", near(a, 0.86, 0.25), str(a))
for _ in range(8):
    a = RW.rewards_step(load("134356"), m)
    if m.get("phase") == "done":
        break
a = RW.rewards_step(load("134640"), m)
check("三個分頁做完回到主選單 -> 完成", a["kind"] == "done", str(a))

# ---------- 其他 ----------
check("遊戲連線已超過時間（B38）-> 認成彈窗", S.classify(load("135138")) in ("popup", "info_popup"))
check("領獎中遇到危險字 -> 全部停", RW.rewards_step([{"text": "使用寶珠", "x": 0.5, "y": 0.5}, {"text": "主選單", "x": 0.09, "y": 0.99}], {})["kind"] == "stop")

# ---------- 整段依序重播（每張餵兩次，和實機一樣同一張會看到好幾次） ----------
SEQ = os.path.join(FIX, "seq")


def replay(kind, a, b, mem):
    acts = []
    for f in sorted(x[:-12] for x in os.listdir(SEQ) if a <= x[:6] <= b):
        it = json.load(open(os.path.join(SEQ, f + ".vision.json"), encoding="utf-8"))
        for _ in range(2):
            act = G.signin_step(it, mem) if kind == "signin" else RW.rewards_step(it, mem)
            acts.append((f, act))
            if act["kind"] in ("stop", "done"):
                return acts
    return acts


for who, a, b, m0 in (("B22", "134209", "134252", {"result": "already", "market_looks": 99, "seen_home": True}),
                      ("B23", "134446", "134527", {"result": "got", "seen_home": True})):
    m = dict(m0)
    acts = replay("signin", a, b, m)
    stops = [x for x in acts if x[1]["kind"] == "stop"]
    early_home = [f for f, x in acts if "主選單" in x.get("why", "") and f < b[:4] + "50"]
    check(f"{who} 抽轉蛋整段：沒有停、只在最後回主選單、抽 1 次",
          not stops and m.get("draws_done") == 1 and not [f for f, x in acts if "開場動畫" in x.get("why", "")],
          f"stops={stops[:1]} draws={m.get('draws_done')}")
    check(f"{who} 確認框只按一次「轉蛋」", sum(1 for f, x in acts if "轉蛋確認" in x.get("why", "") and x["kind"] == "tap") == 1)

for who, a, b, phase, want_gifts in (("B22 禮物", "134304", "134323", "gift", 2), ("B23 禮物", "134536", "134602", "gift", 1)):
    m = {"phase": phase, "gift_entered": True}
    acts = replay("rewards", a, b, m)
    check(f"{who}：沒有停、領取 {want_gifts} 個（同一個不連點）、做完換任務",
          not [x for x in acts if x[1]["kind"] == "stop"] and m.get("gifts") == want_gifts and m["phase"] == "mission",
          f"gifts={m.get('gifts')} phase={m['phase']}")
for who, a, b in (("B22 任務", "134323", "134402"), ("B23 任務", "134602", "134640")):
    m = {"phase": "mission"}
    acts = replay("rewards", a, b, m)
    check(f"{who}：沒有停、中途沒有回主選單、最後完成",
          acts[-1][1]["kind"] == "done" and not [x for x in acts[:-1] if "主選單" in x[1].get("why", "") and "任務" not in x[1].get("why", "")],
          str(acts[-1]))

# 任務關掉（預設）：禮物箱做完就直接完成，不進任務
RW.MISSIONS_ON = False
m = {"phase": "gift", "gift_entered": True}
a = RW.rewards_step(load("134320"), m); a = RW.rewards_step(load("134320"), m)
a2 = RW.rewards_step(load("134602"), m)
check("任務關掉：禮物箱做完回主選單就完成，不點任務", m["phase"] == "done" and a2["kind"] == "done", f"{a} {a2}")
RW.MISSIONS_ON = True

# ---------- 最後一天把徽章抽光：40 -> 20 -> 10（使用者 2026-11-28）----------
def with_badges(items, n):
    return [dict(i, text=f"{n}/150") if RW.badge_count([i]) is not None else i for i in items]


mk = load("134448")              # B23 市場：40（限定）在第 2 列、20 在下面
check("市場畫面讀得到徽章數", RW.badge_count(mk) is not None, str(RW.badge_count(mk)))
b20 = RW.target_select(mk, 20)
check("20 個那列：找得到選擇（0.81,0.66）", b20 and abs(b20["y"] - 0.66) < 0.03, str(b20))
check("40 個那列不會被當成 20", RW.target_select(mk, 40)["y"] < 0.6)
m = {"result": "got", "tiers": [40, 20, 10]}
a = G.signin_step(with_badges(mk, 60), m)
check("徽章 60、最後一天 -> 先抽 40（限定）", "保證1體★6限定" in a["why"] and m.get("draw_cost") == 40, str(a))
m = {"result": "got", "tiers": [40, 20, 10]}
a = G.signin_step(with_badges(mk, 30), m)
check("徽章 30、最後一天 -> 抽 20（不抽 10）", near(a, 0.81, 0.66) and m.get("draw_cost") == 20, str(a))
m = {"result": "got", "tiers": [40]}
a = G.signin_step(with_badges(mk, 30), m)
check("徽章 30、平常日 -> 不抽，回主選單", a["kind"] == "tap" and "主選單" in a["why"], str(a))
# 確認框：20 個要寫「任選徽章20張」；寫 40 張（點錯列）就停
conf40 = load("134219")
conf20 = [dict(i, text=i["text"].replace("40張", "20張")) for i in conf40]
m = {"draw_pending": True, "draw_cost": 20}
a = G.signin_step(conf20, m)
check("確認框（任選徽章 20 張）-> 轉蛋", a["kind"] == "tap" and "20 張" in a["why"], str(a))
m = {"draw_pending": True, "draw_cost": 20}
a = G.signin_step(conf40, m)
check("要抽 20 卻跳出 40 張的確認框 -> 全部停（不抽）", a["kind"] == "stop" and a.get("fatal"), str(a))
# 抽完：20 要剛好少 20，接著換 10
m = {"result": "got", "tiers": [40, 20, 10], "drawing": True, "draw_cost": 20, "badges_before": 30}
G.signin_step(with_badges(mk, 10), m)
a = G.signin_step(with_badges(mk, 10), m)
check("抽 20 後剩 10 -> 記一次 20、接著找 10 那列", m.get("draws_by") == {"20": 1} and m.get("draw_cost") == 10, f"{a} {m.get('draws_by')}")
check("這張畫面沒有 10 那列 -> 往下捲找", a["kind"] == "drag" and "10 個徽章" in a["why"], str(a))
for _ in range(10):
    a = G.signin_step(with_badges(mk, 10), m)
check("捲 10 次（下 5 上 5）都找不到 10 -> 放棄這檔、回主選單，不停", 10 in m.get("missing_tiers", []) and a["kind"] in ("tap", "wait"), str(a))
m = {"result": "got", "tiers": [40, 20, 10], "drawing": True, "draw_cost": 20, "badges_before": 30}
G.signin_step(with_badges(mk, 20), m)
a = G.signin_step(with_badges(mk, 20), m)
check("抽 20 後徽章只少 10 -> 全部停", a["kind"] == "stop" and a.get("fatal"), str(a))

print("全部通過" if not FAILS else f"失敗 {len(FAILS)} 項")
sys.exit(1 if FAILS else 0)
