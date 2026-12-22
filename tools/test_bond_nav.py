"""
刷羈絆導航的離線重播測試：讀 tools/fixtures/bond/20261104-224806 的真實畫面
（使用者 2026-11-04 示範，三台裝置；*.vision.json 是 Mac Vision 文字辨識結果）。

  python3 tools/test_bond_nav.py
"""
import os
import tempfile
for _k in ("MS_LOCK_DIR", "MS_SHOTS_DIR"):       # 直接執行也不寫進正式的鎖和出手紀錄；要在 import 專案模組之前
    os.environ.setdefault(_k, tempfile.mkdtemp(prefix="ms_test_"))
import glob
import json
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import bond_screens as S  # noqa: E402
from bond_devices import GAME_RECTS  # noqa: E402

FIX = os.path.join(ROOT, "tools", "fixtures", "bond", "20261104-224806")
FAILS = []


def load(dev, n):
    items = json.load(open(os.path.join(FIX, dev, f"{n:03d}.vision.json"), encoding="utf-8"))
    x0, y0, x1, y1 = GAME_RECTS[dev]
    return [dict(i, x=(i["x"] - x0) / (x1 - x0), y=(i["y"] - y0) / (y1 - y0)) for i in items if x0 <= i["x"] <= x1]


def check(name, cond, detail=""):
    print(("ok  " if cond else "FAIL"), name, detail)
    if not cond:
        FAILS.append(name)


def act(dev, n, role="small", mem=None, joiners=2):
    items = load(dev, n)
    sc = S.classify(items)
    mem = {} if mem is None else mem
    step = (lambda: S.host_step(sc, items, mem, joiners)) if role == "host" else (lambda: S.joiner_step(sc, items, mem))
    a = step()
    if a["kind"] == "wait" and "停穩" in a["why"]:
        a = step()          # 果實按鈕要連續兩張同位置才點：模擬下一張一樣的畫面
    return sc, a


def near(a, x, y, tol=0.05):
    return a["kind"] == "tap" and abs(a["x"] - x) < tol and abs(a["y"] - y) < tol


# --- 小帳（iPhone 8）正常流程 ---
sc, a = act("iphone8", 48)
check("iphone8 主選單 -> 參加多人遊玩", sc == "home" and "參加多人遊玩" in a["why"], f"{sc} {a}")
sc, a = act("iphone8", 65)
check("iphone8 篩選面板 -> 不指定搜尋", sc == "mp_filter" and near(a, 0.79, 0.90), f"{sc} {a}")
sc, a = act("iphone8", 70)
check("iphone8 定位權限 -> 不允許", sc == "location_prompt" and a["kind"] == "tap" and "不允許" in a["why"], f"{sc} {a}")
sc, a = act("iphone8", 71)
check("iphone8 連線錯誤 -> OK", sc == "conn_error" and near(a, 0.50, 0.66), f"{sc} {a}")
sc, a = act("iphone8", 73)
check("iphone8 募集名單 -> 點時之間房間", sc == "room_list" and near(a, 0.31, 0.31), f"{sc} {a}")
sc, a = act("iphone8", 73, mem={"hold_join": True})
check("主帳：小帳還沒進房 -> 先不點房間", sc == "room_list" and a["kind"] == "wait" and "小帳先進房" in a["why"], f"{sc} {a}")
sc, a = act("iphone8", 74, mem={"room_tapped": True})
check("iphone8 選擇隊伍 -> 出擊", sc == "team_select" and near(a, 0.50, 0.66), f"{sc} {a}")
sc, a = act("iphone8", 79)
check("iphone8 房間 -> 等待", sc == "lobby" and a["kind"] == "wait", f"{sc} {a}")
sc, a = act("iphone8", 93)
check("iphone8 「換你出招」只是每輪提示 -> 當戰鬥，試著發射", sc == "battle" and a["kind"] == "shoot", f"{sc} {a}")
sc, a = act("iphone8", 96)
check("iphone8 別人思考中 -> 不發射", sc == "battle" and a["kind"] == "wait", f"{sc} {a}")
sc, a = act("iphone8", 122, mem={"battled": True})
check("iphone8 戰鬥後回主選單但沒過關 -> 停止", sc == "home" and a["kind"] == "stop", f"{sc} {a}")
sc, a = act("iphone8", 115)
check("iphone8 英雄果實（只有特級L）-> 依照原樣", sc == "fruit" and near(a, 0.50, 0.91), f"{sc} {a}")
sc, a = act("iphone8", 116)
check("iphone8 果實已替換 -> OK", sc == "fruit_replaced" and near(a, 0.50, 0.59), f"{sc} {a}")
sc, a = act("iphone8", 121)
check("iphone8 何謂會面獎勵 -> OK", sc == "info_popup" and a["kind"] == "tap", f"{sc} {a}")
sc, a = act("iphone8", 122, mem={"finished": True})
check("iphone8 打完回主選單 -> done", sc == "home" and a["kind"] == "done", f"{sc} {a}")

# --- 英雄果實「2個選擇」完整流程（fixtures/bond/fruit2，2026-11-04 23:26 實機） ---
F2 = os.path.join(ROOT, "tools", "fixtures", "bond", "fruit2")


def f2(name):
    return json.load(open(os.path.join(F2, name + ".vision.json"), encoding="utf-8"))


for name, want_word in (("01_resume_prompt", "OK"), ("03_fruit", "依照原樣"), ("04_after_yizhao", "選定此能力"),
                        ("05_after_select", "OK"), ("06_after_confirm", "OK")):
    it = f2(name)
    sc = S.classify(it)
    m = {}
    a = S.joiner_step(sc, it, m)
    if a["kind"] == "wait" and "停穩" in a["why"]:
        a = S.joiner_step(sc, it, m)
    check(f"果實流程 {name} -> {want_word}", a["kind"] == "tap" and want_word in a["why"], f"{sc} {a}")

# --- 轉蛋推廣（沒有關閉鈕）：前往轉蛋，轉蛋頁只點主選單 ---
mem = {}
sc, a = act("iphone8", 45, mem=mem)
check("轉蛋推廣 -> 前往轉蛋", sc == "gacha_promo" and a["kind"] == "tap" and "前往轉蛋" in a["why"], f"{sc} {a}")
it = [{"text": "使用寶珠", "x": 0.5, "y": 0.5}, {"text": "主選單", "x": 0.09, "y": 0.99}]   # 手動重建的轉蛋頁
a = S.joiner_step(S.classify(it), it, mem)
check("手動重建：轉蛋頁（有寶珠字樣）-> 只點主選單", a["kind"] == "tap" and a["y"] > 0.9 and "主選單" in a["why"], str(a))
it = [{"text": "主選單.", "x": 0.09, "y": 0.99}, {"text": "冒險", "x": 0.5, "y": 0.79}]   # 手動重建（2026-11-04 23:43 iPad 實機文字）
check("手動重建：「主選單.」多了句點也認得是主選單", S.classify(it) == "home", S.classify(it))

# --- 瞄準：iPhone 8 是 2P，目標 4P ---
mem = {}
for n in range(92, 101):
    it = load("iphone8", n)
    if S.classify(it) == "battle":
        S.remember_balls(it, mem)
aim = S.aim(load("iphone8", 101), mem, [2], [3, 4])
check("iphone8 瞄準：2P -> 最近的路西法（3P 或 4P）", aim is not None and aim["me"] == 2 and aim["target"] in (3, 4) and aim["lucifer"], str(aim))
aim = S.aim(load("iphone8", 101), mem, [3], [3, 4])
check("自己是路西法 -> 瞄另一隻路西法", aim is not None and aim["target"] == 4, str(aim))
check("找不到自己的球 -> 不射", S.aim(load("iphone8", 101), {}, [2], [3, 4]) is None)

# --- 隊伍列：名字與思考中 ---
bar = S.team_bar(load("iphone8", 96), (0.855, 0.90))
check("隊伍列讀到名字與思考中", bar["names"].get(1, "").startswith("K2") and bar["names"].get(2, "").startswith("4-3")
      and bar["thinking"] == 1, str(bar))
check("房主名字 K2 -> 1P、3P", S.my_slots_from_names(bar["names"], "K2") == [1, 3], str(bar["names"]))

# --- 三台合併的名字推出每台的位置 ---
R = {"small": "10-2", "main": "K.L", "host": "K2"}
d = S.deduce_slots({1: "K2", 2: "K.L", 3: "10-2"}, R)
check("推位置：小帳 3、主帳 2、房主 1+4", d["small"] == [3] and d["main"] == [2] and d["host"] == [1, 4], str(d))
d = S.deduce_slots({1: "K2", 2: "10-2", 4: "K2"}, R)
check("推位置：讀不到 K.L -> 主帳是剩下的 3", d["main"] == [3] and d["host"] == [1, 4], str(d))
d = S.deduce_slots({1: "K2", 2: "10-2", 3: "K.L"}, R)
check("推位置：房主第二格沒讀到 -> 補上 4", d["host"] == [1, 4], str(d))

d = S.deduce_slots({1: "K2", 2: "01"}, {"small": "01", "main": "K.L", "host": "K2"},
                   excl={"main": {1, 2, 4}})
check("推位置：3、4 都讀不到名字 -> 主帳看過 1、2、4 思考中 -> 主帳 3、房主 1+4", d["main"] == [3] and d["host"] == [1, 4], str(d))

# --- 路西法頭像（各裝置自己的參考頭像） ---
import bond_devices as BD  # noqa: E402


class PngDev(BD.Device):
    def __init__(self, name, png):
        self.name, self.rect, self.last_png = name, BD.GAME_RECTS[name], png


for dev, n, want in (("iphone8", 96, [3, 4]), ("iphone8", 155, [3, 4]), ("main16pm", 105, [3, 4]),
                     ("main16pm", 160, [3, 4]), ("ipad", 130, [3, 4]), ("ipad", 140, [3, 4])):
    got = PngDev(dev, os.path.join(FIX, dev, f"{n:03d}.png")).lucifer_slots()
    check(f"{dev} {n:03d} 路西法頭像 -> {want}", got == want, str(got))

# --- 主帳（16 Pro Max） ---
sc, a = act("main16pm", 57)
check("main 主選單 -> 參加多人遊玩", sc == "home" and "參加多人遊玩" in a["why"], f"{sc} {a}")
sc, a = act("main16pm", 121)
check("main 英雄果實有真的特級EL -> 點那張卡", sc == "fruit" and a["kind"] == "tap" and "特級EL" in a["why"], f"{sc} {a}")
sc, a = act("main16pm", 122)
check("main 果實確認框 -> OK", sc == "fruit_confirm" and a["kind"] == "tap", f"{sc} {a}")
sc, a = act("main16pm", 162)
check("main 戰鬥中 Strike Shot 的 OK 不當成彈窗", sc == "battle" and a["kind"] == "shoot", f"{sc} {a}")

# --- 房主（iPad，遊戲在中間直條） ---
sc, a = act("ipad", 97, role="host")
check("ipad 主選單 -> 點 SHORT CUT（不是冒險）", sc == "home" and "SHORT CUT" in a["why"] and a["y"] < 0.77, f"{sc} {a}")
sc, a = act("ipad", 41, role="host", joiners=2)
check("ipad 房間沒人 -> 等待", sc == "lobby" and a["kind"] == "wait", f"{sc} {a}")
sc, a = act("ipad", 66, role="host", joiners=2)
check("ipad 2 人到齊 -> 開始", sc == "lobby" and a["kind"] == "tap" and "開始" in a["why"], f"{sc} {a}")
sc, a = act("ipad", 92, role="host")
check("ipad 英雄果實 -> 依照原樣", sc == "fruit" and a["kind"] == "tap", f"{sc} {a}")

# 最終確認框（手動重建：2026-11-04 23:47 iPad 實機文字，截圖 tools/fixtures/bond/ipad_start_confirm.png）
it = [{"text": t, "x": x, "y": y} for t, x, y in (("玩家受理中", .3, .18), ("1P", .08, .30), ("2P", .08, .40), ("3P", .08, .50),
      ("最終確認", .5, .48), ("確定要開始冒險？", .4, .57), ("是", .3, .66), ("否", .7, .66), ("開始", .5, .82))]
a = S.host_step(S.classify(it), it, {}, 2)
check("手動重建：最終確認 -> 是", a["kind"] == "tap" and a["why"] == "最終確認：是", str(a))

# 攻略提示內文有「使用寶珠」不算危險（2026-11-05 00:15 主手機實機）
it = json.load(open(os.path.join(ROOT, "tools", "fixtures", "bond", "main_tip_stamina.vision.json"), encoding="utf-8"))
sc = S.classify(it)
a = S.joiner_step(sc, it, {})
check("攻略提示（內文有使用寶珠）-> OK，不是危險", sc == "info_popup" and a["kind"] == "tap" and 0.55 < a["y"] < 0.65, f"{sc} {a}")

# 體力回復視窗（2026-11-05 00:29 iPad 實機）：用體力罐
it = json.load(open(os.path.join(ROOT, "tools", "fixtures", "bond", "ipad_stamina.vision.json"), encoding="utf-8"))
x0, y0, x1, y1 = GAME_RECTS["ipad"]
it = [dict(i, x=(i["x"] - x0) / (x1 - x0), y=(i["y"] - y0) / (y1 - y0)) for i in it if x0 <= i["x"] <= x1]
sc = S.classify(it)
a = S.host_step(sc, it, {}, 2)
check("體力回復 -> 體力罐（不看廣告、不用寶珠）", sc == "stamina" and a["kind"] == "tap" and "體力罐" in a["why"], f"{sc} {a}")

# --- 紅線 2（2026-12-08）：所有裝置、房主／加入者都用帳上已有的體力罐；持有數 ≥1 才點，有寶珠字樣就停 ---
# 真圖為主：上面的 ipad_stamina（it）。iPhone 版面是手動重建（AGENTS §2）：tools/fixtures/stamina_1208/iphone_stamina.rebuilt.json
# ＝同一張真圖換成遊戲座標（iPhone 遊戲範圍是整個畫面）；寶珠回體力／混合版面也是手動重建（見該資料夾 README）
ST = os.path.join(ROOT, "tools", "fixtures", "stamina_1208")
st_ipad = it
st_ip = json.load(open(os.path.join(ST, "iphone_stamina.rebuilt.json"), encoding="utf-8"))["items"]
check("真圖體力框：沒有「體力不足」也不會先被判危險 -> stamina；持有數讀成 807",
      S.classify(st_ipad) == "stamina" and S.stamina_cans_held(st_ipad) == 807 and S.stamina_red_flag(st_ipad) is None,
      f"{S.classify(st_ipad)} {S.stamina_cans_held(st_ipad)} {S.stamina_red_flag(st_ipad)}")
for what, items in (("iPad 真圖", st_ipad), ("iPhone 手動重建", st_ip)):
    for role in ("host", "joiner"):
        sc = S.classify(items)
        a = S.host_step(sc, items, {}, 2) if role == "host" else S.joiner_step(sc, items, {})
        check(f"羈絆 {role} 體力不夠（{what}）-> 點體力罐（中間那顆，不點觀看廣告／關閉）",
              sc == "stamina" and a["kind"] == "tap" and abs(a["x"] - 0.515) < 0.02 and abs(a["y"] - 0.731) < 0.02, f"{sc} {a}")


def st_edit(items, old, new):
    """改過文字：把含 old 的字框換成 new（new=None 就拿掉）。"""
    out = []
    for i in items:
        if old in i["text"]:
            if new is not None:
                out.append(dict(i, text=new))
        else:
            out.append(i)
    return out


for name, items, want in (
        ("持有數 0 個", st_edit(st_ip, "持有數", "體力罐持有數：0個"), "0"),
        ("持有數讀錯（8O7）", st_edit(st_ip, "持有數", "體力罐持有數：8O7個"), "讀不到"),
        ("持有數那行沒讀到", st_edit(st_ip, "持有數", None), "讀不到"),
        ("持有數拆成兩框、數字是 0", st_edit(st_ip, "持有數", "體力罐持有數：") + [{"text": "0個", "x": 0.42, "y": 0.526}], "0")):
    sc = S.classify(items)
    a = S.joiner_step(sc, items, {})
    # farm_training.on_fail：原因含「體力罐」＝no_stamina（換下一個帳號、不算連續失敗）。只有「讀到 0」可以這樣記，
    # 讀不到是異常（iPhone 版面不同時會一個個小帳被記成沒罐、整台不停），要算一般失敗
    check(f"改過文字：{name} -> 停，不點；{'記成沒罐' if want == '0' else '不記成沒罐（算失敗）'}",
          sc == "stamina" and a["kind"] == "stop" and want in a["why"] and (("體力罐" in a["why"]) is (want == "0")), f"{sc} {a}")
items = st_edit(st_ip, "持有數", "體力罐持有數：") + [{"text": "1,051個", "x": 0.42, "y": 0.526}]
a = S.joiner_step(S.classify(items), items, {})
check("改過文字：持有數拆成兩框（1,051個）-> 讀成 1051、點體力罐", S.stamina_cans_held(items) == 1051 and a["kind"] == "tap", str(a))
check("持有數只取「持有數」後面的數字（不是「消耗體力罐1個」的 1）", S.stamina_cans_held(st_edit(st_ip, "持有數", "體力罐持有數：個")) is None)
for txt, extra, want in (("體力罐持有數：807個。", None, 807), ("體力罐持有數：807。", None, 807), ("體力罐持有數:1,051個.", None, 1051),
                         ("體力罐持有數", {"text": "：807個", "x": 0.42, "y": 0.526}, 807),
                         ("體力罐持有數：", {"text": "：0個。", "x": 0.42, "y": 0.526}, 0),
                         ("體力罐持有數：8O7個。", None, None), ("體力罐持有數：807個體", None, None),
                         ("體力罐持有數", {"text": "：8O7個", "x": 0.42, "y": 0.526}, None),
                         ("體力罐持有數：", {"text": "：", "x": 0.42, "y": 0.526}, None)):
    items = st_edit(st_ip, "持有數", txt) + ([extra] if extra else [])
    check(f"改過文字：持有數「{txt}」{'＋「' + extra['text'] + '」' if extra else ''} -> {want}", S.stamina_cans_held(items) == want, S.stamina_cans_held(items))
_ft = open(os.path.join(ROOT, "farm_training.py"), encoding="utf-8").read()
check("farm_training 仍是「原因含體力罐＝no_stamina」（上面的字樣規則依這一條）", '"no_stamina" if "體力罐" in str(e)' in _ft)
_nob = [i for i in st_ip if i["text"] != "體力罐"]
for name, items, mem_ in (("找不到罐按鈕", _nob, {}), ("同一場點了 3 次還在", st_ip, {"stamina_n": 3})):
    a = S.stamina_step(items, mem_)
    check(f"改過文字：{name} -> 停，原因不含「體力罐」（訓練模式算失敗，不當成沒罐）", a["kind"] == "stop" and "體力罐" not in a["why"], str(a))

# 寶珠／購買／商店：不管哪個角色都停，不點（體力罐框不會被當成寶珠框、寶珠框也不會被當成體力罐框）
orb = json.load(open(os.path.join(ST, "orb_stamina.rebuilt.json"), encoding="utf-8"))["items"]
mixed = json.load(open(os.path.join(ST, "mixed_can_orb.rebuilt.json"), encoding="utf-8"))["items"]
for name, items in (("手動重建：寶珠回體力視窗（沒有體力罐鈕）", orb), ("手動重建：體力框上有「寶珠」鈕", mixed),
                    ("改過文字：體力框彈窗裡有「前往商店」", st_ip + [{"text": "前往商店", "x": 0.5, "y": 0.66}]),
                    ("改過文字：體力框上有「購買體力罐」", st_ip + [{"text": "購買體力罐", "x": 0.5, "y": 0.66}])):
    sc = S.classify(items)
    for role in ("host", "joiner"):
        a = S.host_step(sc, items, {}, 2) if role == "host" else S.joiner_step(sc, items, {})
        check(f"{name}（{role}）-> 危險、停，不點", sc == "danger" and a["kind"] == "stop" and a.get("fatal"), f"{sc} {a}")
check("真圖底部分頁的「商店」不算危險（只看彈窗裡的商店）", any(i["text"] == "商店" and i["y"] > 0.9 for i in st_ipad) and S.classify(st_ipad) == "stamina")
a = S.stamina_step(mixed, {})
check("直接叫 stamina_step（不經 classify）也擋寶珠字樣，原因不含「體力罐」（訓練模式才不會降成沒體力）",
      a["kind"] == "stop" and a["fatal"] and "體力罐" not in a["why"], str(a))
# 接關（寶珠全員復活）真圖：不會被當成體力框，也不點
cont = json.load(open(os.path.join(ROOT, "tools", "fixtures", "training", "live1119", "iphone7_continue_orbs.vision.json"), encoding="utf-8"))
cont = cont if isinstance(cont, list) else cont["items"]
sc = S.classify(cont)
a = S.joiner_step(sc, cont, {"battled": True})
check("接關真圖（繼續挑戰／寶珠全員復活）-> danger，停，不點、也不走體力罐", sc == "danger" and a["kind"] == "stop" and S.stamina_red_flag(cont), f"{sc} {a}")

# 重試上限：同一場（同一個 mem）最多真的點 3 次；點完 2.5 秒內的舊畫面只等、不算次數；新的一場（新 mem）重新算
m = {}
acts = []
for k in range(5):
    acts.append(S.joiner_step("stamina", st_ip, m))
    if k != 0:
        m["stamina_t"] = 0          # 模擬過了 2.5 秒（k=0 點完緊接著的 k=1 是剛點完看到的舊畫面）
check("同一場：第 1 次點、剛點完的舊畫面等、第 2～3 次點、第 4 次停",
      [a["kind"] for a in acts] == ["tap", "wait", "tap", "tap", "stop"] and m["stamina_n"] == 4 and "3 次" in acts[-1]["why"], [a["kind"] for a in acts])
a = S.joiner_step("stamina", st_ip, {})
check("新的一場（每場新的 mem）-> 重新算，照樣點", a["kind"] == "tap" and "第 1 次" in a["why"], str(a))

# --- 危險畫面不點 ---
sc, a = act("ipad", 16, role="host")
check("ipad 禮物箱（全部刪除）-> 停止", sc == "danger" and a["kind"] == "stop", f"{sc} {a}")
for fake, name in ((["接關", "使用寶珠"], "接關"), (["購買寶珠", "OK"], "購買")):   # 手動重建
    items = [{"text": t, "x": 0.5, "y": 0.4 + k * 0.1} for k, t in enumerate(fake)]
    sc = S.classify(items)
    a = S.joiner_step(sc, items, {})
    check(f"手動重建：{name}畫面 -> 停止", a["kind"] == "stop", f"{sc} {a}")

# --- 特級EL 才換（手動重建：把真實畫面的「特級L」改成「特級EL」） ---
items = load("iphone8", 115)
items = [dict(i, text=i["text"].replace("熱血友擊之力（特級L）", "熱血友擊之力（特級EL）")) for i in items]
mem = {}
a1 = S.joiner_step(S.classify(items), items, mem)
check("手動重建：特級EL -> 先點那張卡", a1["kind"] == "tap" and "特級EL" in a1["why"], str(a1))

# --- 整條時間線：每台都不會在非危險畫面停止 ---
for dev, role in (("iphone8", "small"), ("main16pm", "main"), ("ipad", "host")):
    stops = []
    for f in sorted(glob.glob(os.path.join(FIX, dev, "*.vision.json"))):
        n = int(os.path.basename(f)[:3])
        sc, a = act(dev, n, role=role, mem={"menu_other_n": 0, "room_tapped": True})
        if a["kind"] == "stop" and sc != "danger":
            stops.append(f"{n}:{sc}:{a['why']}")
    # iPad 第一次開房前（001–032）主選單還沒有 SHORT CUT：設計上就是停下來請使用者先手動開一次
    stops = [s for s in stops if not (dev == "ipad" and int(s.split(":")[0]) < 33)]
    check(f"{dev} 整條錄影沒有誤停", not stops, "; ".join(stops[:5]))

# --- play_round：認不出就停、危險就停、同一點連點 5 次就停（用真實畫面餵假裝置） ---
import farm_bond as FB  # noqa: E402
import tempfile as _tf
FB.LOG = os.path.join(_tf.gettempdir(), "test_bond_nav.log")   # 測試的日誌不要寫進正式的 bond.log
FB.set_status = lambda *a, **k: None
FB.cfg = lambda: dict(FB.DEFAULT_CONFIG)


class FakeDev:
    name = "iphone8"

    def __init__(self, frames):
        self.frames, self.k, self.taps = frames, 0, []

    def look(self):
        it = self.frames[min(self.k, len(self.frames) - 1)]
        self.k += 1
        return it

    def tap(self, x, y, why):
        self.taps.append((x, y, why))

    def drag(self, *a):
        pass

    def keep(self, tag):
        return tag

    def aspect(self):
        return 0.56

    def lucifer_slots(self):
        return []


FB.time.sleep = lambda s: None
for name, frames, want in (
    ("認不出的畫面連續出現 -> 停止", [[{"text": "？？", "x": 0.5, "y": 0.5}]] * 30, "認不出"),
    ("禮物箱（全部刪除）-> 停止、沒有點", [load("ipad", 16)] * 3, "危險"),
    ("同一個 OK 點 5 次沒變 -> 停止", [load("iphone8", 71)] * 20, "點了 5 次"),
):
    FB.STOP.clear()
    d = FakeDev(frames)
    try:
        FB.play_round(d, "small", [2])
        check(f"play_round：{name}", False, "沒有停")
    except FB.RoundFailed as e:
        ok = want in str(e) and (want != "危險" or not d.taps)
        check(f"play_round：{name}", ok, f"{e}；點了 {len(d.taps)} 次")
FB.STOP.clear()

# --- 停止分兩種：危險畫面全部停；小帳一般問題只算這個帳號失敗（2026-11-05 晚：一個帳號出事就全部停，要手動重開） ---
_ts = [{"text": "選擇隊伍", "x": 0.5, "y": 0.1}, {"text": "出擊", "x": 0.5, "y": 0.8}]   # 手動重建：不是從時之間進來的選擇隊伍
_enh = [{"text": "素材自動選擇", "x": 0.3, "y": 0.8}, {"text": "開始強化", "x": 0.5, "y": 0.9}]             # 手動重建：誤入怪物箱強化頁（誰看到都停、非危險）
for role, want_stop in (("small", False), ("main", False), ("host", True)):       # 主帳只退出自己（2026-12-22，見 test_bond_nomain）
    FB.STOP.clear()
    try:
        FB.play_round(FakeDev([_enh if role == "host" else _ts] * 3), role, [2])
    except FB.RoundFailed:
        pass
    check(f"一般停止：{role} -> {'全部停' if want_stop else '不停整輪'}", FB.STOP.is_set() == want_stop, str(FB.STOP.is_set()))
FB.STOP.clear()
try:
    FB.play_round(FakeDev([load("ipad", 16)] * 3), "small", [2])
except FB.RoundFailed:
    pass
check("危險畫面：小帳也全部停", FB.STOP.is_set())
FB.STOP.clear()

# --- 過場中畫面字變了，同一個動作也不能馬上再點（出擊／開始／體力罐） ---
FB.STOP.clear()
fr = load("iphone8", 71)
fr2 = fr + [{"text": "連線", "x": 0.5, "y": 0.2}]        # 同一個彈窗，多讀到一點字
class Clock:
    t = 1000.0
FB.time.time = lambda: Clock.t
class OnceDev(FakeDev):
    def look(self):
        if self.k >= len(self.frames):
            raise IndexError("畫面用完")
        return super().look()
d = OnceDev([fr, fr2, fr])
try:
    FB.play_round(d, "small", [2])
except (FB.RoundFailed, IndexError):
    pass
check("過場中字變了也不連點：3 次畫面內只點 1 次", len(d.taps) == 1, f"點了 {len(d.taps)} 次")
import time as _t
FB.time.time = _t.time
FB.STOP.clear()

# --- iPad 點完 SHORT CUT 的淡出過場：讀不到 SHORT CUT 先等，不要停（2026-11-05 21:48 實機） ---
fade = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "bond", "live1105", "ipad_shortcut_fade.vision.json"), encoding="utf-8"))
S.HOST_NAV["shortcut_bad"] = False
m = {"sc_tapped": True}     # 剛點完 SHORT CUT
acts = [S.host_step(S.classify(fade), fade, m, 2) for _ in range(8)]
check("iPad：剛點完 SHORT CUT 的淡出過場先等 7 次，之後才改點冒險",
      [a["kind"] for a in acts] == ["wait"] * 7 + ["tap"] and "冒險" in acts[-1]["why"], str([a["why"] for a in acts]))

# --- 通知橫幅蓋住結算標題，只剩「運氣獎勵」：仍要當結算，點畫面跳過（2026-11-05 22:21 主手機） ---
ban = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "bond", "live1105", "main_result_banner.vision.json"), encoding="utf-8"))
check("通知橫幅蓋住結算：仍認得是結算", S.classify(ban) == "result", S.classify(ban))
r = S.common_step("result", ban, {})
check("通知橫幅蓋住結算：點畫面跳過", r and r["kind"] == "tap", str(r))

# --- 點房間連不上（無法順利連線至您所選擇的募集名單）：按 OK（2026-11-06 主手機沒規則、卡 100 秒） ---
cf = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "bond", "live1106", "main_room_connect_fail.vision.json"), encoding="utf-8"))
check("連不上募集房間：認成 conn_error", S.classify(cf) == "conn_error", S.classify(cf))
r = S.common_step("conn_error", cf, {})
check("連不上募集房間：按 OK", r and r["kind"] == "tap" and "OK" in r["why"], str(r))
# --- 只有 OK 的連線錯誤一直跳（2026-12-06 01:56～02:11 iPhone 8 開遊戲就跳，按了 222 次 OK）：3 分鐘內第 8 次就停 ---
import time as _tm
mo = {}
rs = [S.common_step("conn_error", cf, mo) for _ in range(S.CONN_OK_MAX + 3)]
check("只有 OK 的連線錯誤：同一個 OK 連續判斷很多次只算一次、照樣按 OK", all(x and x["kind"] == "tap" for x in rs) and len(mo["conn_ok_ts"]) == 1, str(rs[-1]))
mo["conn_ok_ts"] = [_tm.time() - 100 + 5 * i for i in range(S.CONN_OK_MAX)]     # 3 分鐘內真的按了 8 次（每次隔 5 秒）
r = S.common_step("conn_error", cf, mo)
check("只有 OK 的連線錯誤：3 分鐘內按到上限就停", r and r["kind"] == "stop" and "OK" in r["why"], str(r))
mo["conn_ok_ts"] = [t - S.CONN_OK_WINDOW - 1 for t in mo["conn_ok_ts"]]
r = S.common_step("conn_error", cf, mo)
check("只有 OK 的連線錯誤：隔很久才又跳一次照樣按 OK", r and r["kind"] == "tap", str(r))
# --- 「連線錯誤／連線失敗〔重試〕〔放棄〕」（2026-12-05 20:37 iPhone 8 過關後斷 Wi-Fi，只認 OK 的版本就一直等）：只點重試，有間隔、有上限，絕不點放棄 ---
_I = lambda t, x, y: {"text": t, "x": x, "y": y, "w": 0.1, "h": 0.03}
rt = [_I("無SIM卡", 0.08, 0.015), _I("3rd", 0.1, 0.14), _I("連線錯誤", 0.5, 0.41), _I("連線失敗。", 0.18, 0.465),
      _I("請將您的行動裝置拿到訊號較強的地方再試一次。", 0.5, 0.52), _I("重試", 0.224, 0.613), _I("放棄", 0.774, 0.613),
      _I("HP", 0.08, 0.758), _I("74440", 0.72, 0.76), _I("超速", 0.88, 0.75), _I("過關", 0.88, 0.77), _I("BATTLE", 0.07, 0.91)]
check("重試／放棄的連線錯誤：認成 conn_error", S.classify(rt) == "conn_error", S.classify(rt))
m = {}
r = S.common_step("conn_error", rt, m)
check("重試／放棄的連線錯誤：點重試、不點放棄", r and r["kind"] == "tap" and "重試" in r["why"] and abs(r["x"] - 0.224) < 0.01, str(r))
r = S.common_step("conn_error", rt, m)
check("重試／放棄的連線錯誤：剛點過，等一下", r and r["kind"] == "wait", str(r))
m["conn_retry_t"] = 0; m["conn_retry_n"] = S.CONN_RETRY_MAX
r = S.common_step("conn_error", rt, m)
check("重試／放棄的連線錯誤：超過上限就停（不點放棄）", r and r["kind"] == "stop" and "放棄" in r["why"], str(r))
m = {"conn_retry_n": 3}
S.common_step("result", [_I("OK", 0.5, 0.96)], m)
check("離開連線錯誤：重試次數歸零", "conn_retry_n" not in m, str(m))
check("只有「重試」沒有「放棄」：不點", (S.common_step("conn_error", [x for x in rt if x["text"] != "放棄"], {}) or {}).get("kind") == "wait")
# --- 最上排的球：「2nd」標籤在 y=0.141（2026-12-05 21:02 iPhone 8 被 0.15 的下限濾掉，找不到第 2 顆 40 秒停下） ---
_top = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "library_jb8", "top_row_label_2nd.vision.json"), encoding="utf-8"))
_lb = S.ball_labels(_top)
check("最上排的球：讀到第 2 顆（Znd，y≈0.14）", 2 in _lb and abs(_lb[2]["y"] - 0.141) < 0.01, str({k: round(v["y"], 3) for k, v in _lb.items()}))
check("最上排的球：上方 BOSS 血條的字不算標籤", all(v["y"] > 0.11 for v in _lb.values()))
# --- 錯過 STAGE CLEAR 動畫：戰鬥後看到結算也算過關（2026-11-06 iPhone 7） ---
m = {"battled": True, "seen_home": True}
S.common_step("result", [{"text": "OK", "x": 0.5, "y": 0.96, "w": 0.1, "h": 0.03}], m)
check("戰鬥後看到結算：記為過關", m.get("cleared") is True, str(m))

# --- 換日彈窗「日期已改變。」：按 OK（2026-11-06 04:02 iPad，OCR 只讀到 oK） ---
dc = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "bond", "live1106", "ipad_date_changed.vision.json"), encoding="utf-8"))
check("日期已改變：認成 info_popup", S.classify(dc) == "info_popup", S.classify(dc))
r = S.common_step("info_popup", dc, {})
check("日期已改變：按 OK", r and r["kind"] == "tap", str(r))
# --- 勝利圖片（過關截圖分享頁）：只點「結束」，不點「儲存」（2026-11-05 22:42 iPhone 8） ---
vp = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "bond", "live1105", "small_victory_pic.vision.json"), encoding="utf-8"))
check("勝利圖片：認得出來", S.classify(vp) == "victory_pic", S.classify(vp))
r = S.common_step("victory_pic", vp, {})
check("勝利圖片：點右下「結束」", r and r["kind"] == "tap" and r["x"] > 0.8 and r["y"] > 0.85, str(r))

# --- 另一種果實替換彈窗（已重置英雄果實）：按 OK，不要按後面的「選定此能力」（2026-11-05 23:37） ---
fr = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "bond", "live1105", "small_fruit_reset.vision.json"), encoding="utf-8"))
check("已重置英雄果實彈窗：認成 fruit_popup（不是已替換）", S.classify(fr) == "fruit_popup", S.classify(fr))
m = {"quick_exit": True, "finished": True, "seen_home": True}
r = S.joiner_step("fruit_popup", fr, m)
check("已重置英雄果實彈窗：按 OK、不記果實選完", r["kind"] == "tap" and 0.6 < r["y"] < 0.7 and not m.get("fruit_done"), str(r))
fruit_pg = [{"text": "英雄果實", "x": 0.5, "y": 0.1}, {"text": "依照原樣", "x": 0.5, "y": 0.9}]   # 手動重建：彈窗關掉後的果實頁
S.joiner_step("fruit", fruit_pg, m)
r = S.joiner_step("fruit", fruit_pg, m)
check("彈窗之後回到果實頁：照常按依照原樣，不提早收工", r["kind"] == "tap" and "依照原樣" in r["why"], str(r))
check("彈窗之後到說明彈窗：果實還沒選完，不提早收工", S.joiner_step("info_popup", [{"text": "OK", "x": 0.5, "y": 0.6}], m)["kind"] != "done")
# 既有的果實畫面都不能被誤判成彈窗
import glob as _g
_bad = []
for _f in _g.glob(os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "bond", "**", "*.vision.json"), recursive=True):
    _it = json.load(open(_f, encoding="utf-8"))
    if S.classify(_it) == "fruit_popup" and "fruit_reset" not in _f:
        _bad.append(os.path.relpath(_f))
check("既有畫面沒有被誤判成 fruit_popup", not _bad, str(_bad[:5]))

# --- 「已替換」OK 之後淡出中的果實畫面不要再按（2026-11-05 21:52 iPad） ---
fruit = [{"text": "英雄果實", "x": 0.5, "y": 0.1}, {"text": "選定此能力", "x": 0.5, "y": 0.9}]
m = {}
S.common_step("fruit_replaced", [{"text": "OK", "x": 0.5, "y": 0.61}], m)
k = [S.common_step("fruit", fruit, m)["kind"] for _ in range(4)]
check("果實替換後淡出：先等 2 張，再等按鈕停穩，第 4 張才會再點", k == ["wait", "wait", "wait", "tap"], str(k))

# --- 果實頁滑入中不點（2026-11-07 iPhone 7：按鈕在 y=0.74 被點，點到清單裡的果實，卡在「N個選擇」清單） ---
m = {}
slide = [{"text": "英雄果實", "x": 0.5, "y": 0.1}, {"text": "依照原樣", "x": 0.5, "y": 0.742}]   # 手動重建：滑入中
rest = [{"text": "英雄果實", "x": 0.5, "y": 0.1}, {"text": "依照原樣", "x": 0.5, "y": 0.910}]    # 手動重建：停穩
k = [S.common_step("fruit", it, m) for it in (slide, rest, rest)]
check("果實按鈕還在移動 -> 先等，停穩的第二張才點", [a["kind"] for a in k] == ["wait", "wait", "tap"] and abs(k[2]["y"] - 0.91) < 0.01, str(k))

# --- 主選單「參加多人遊玩」讀錯一個字（2026-11-07 主帳讀成「參加多八遊玩」，整輪停掉） ---
mp = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "bond", "live1107", "main_home_mp_misread.vision.json"), encoding="utf-8"))
a = S.joiner_step(S.classify(mp), mp, {})
check("主選單「參加多八遊玩」-> 照樣點參加多人遊玩", S.classify(mp) == "home" and a["kind"] == "tap" and "參加多人遊玩" in a["why"] and a["y"] > 0.8, f"{S.classify(mp)} {a}")
check("畫面中間的「參加多人遊…」字樣不當成主選單按鈕", S.mp_button([{"text": "參加多人遊戲", "x": 0.5, "y": 0.63}, {"text": "參加多人遊玩", "x": 0.5, "y": 0.63}]) is None)
_ts = [{"text": "時之間 壹", "x": 0.5, "y": 0.2}, {"text": "出擊", "x": 0.5, "y": 0.63}]   # 手動重建：選擇隊伍
check("主帳還要等小帳時，選擇隊伍不出擊", S.joiner_step("team_select", _ts, {"hold_join": True, "room_tapped": True})["kind"] == "wait")
check("不用等時，選擇隊伍照常出擊", S.joiner_step("team_select", _ts, {"room_tapped": True})["kind"] == "tap")
nomp = [{"text": "主選單", "x": 0.09, "y": 0.94}, {"text": "冒險", "x": 0.5, "y": 0.78}]   # 手動重建：按鈕整個沒讀到
m = {}
k = [S.joiner_step("home", nomp, m)["kind"] for _ in range(4)]
L7 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "bond", "live1107")
for _n in ("small_fruit_list_after_mistap", "small_fruit_list_after_mistap_b"):
    _it = json.load(open(os.path.join(L7, _n + ".vision.json"), encoding="utf-8"))
    m = {}
    k = [S.joiner_step(S.classify(_it), _it, m)["kind"] for _ in range(6)]
    check(f"{_n}：果實清單沒按鈕 -> 等 5 張，再停（不亂點）", S.classify(_it) == "fruit_list" and k == ["wait"] * 5 + ["stop"], f"{S.classify(_it)} {k}")
# 誤點果實後的救回：在剛才點的同一點再點一次（使用者 2026-11-07 確認會取消選取、按鈕回來）
_it = json.load(open(os.path.join(L7, "small_fruit_list_after_mistap.vision.json"), encoding="utf-8"))
m = {"fruit_tap_xy": (0.496, 0.742)}
k = [S.joiner_step("fruit_list", _it, m) for _ in range(7)]
check("誤點果實 -> 等 1 張後在同一點再點一次（只一次），之後還沒按鈕就停",
      [a["kind"] for a in k] == ["wait", "tap", "wait", "wait", "wait", "stop", "stop"] and k[1]["x"] == 0.496 and k[1]["y"] == 0.742, str([a["kind"] for a in k]))
m = {}
S.common_step("fruit", slide, m)
S.common_step("fruit", slide, m)
check("點按鈕時記下位置，給誤點救回用", m.get("fruit_tap_xy") == (0.5, 0.742), str(m.get("fruit_tap_xy")))
for _n in ("small_fruit_two_picks", "small_fruit_two_picks_b"):
    _it = json.load(open(os.path.join(os.path.dirname(L7), "live1106", _n + ".vision.json"), encoding="utf-8"))
    check(f"{_n}：認成 fruit_list", S.classify(_it) == "fruit_list", S.classify(_it))
# 3P 整場沒讀到「3rd」：頭頂「3P」被讀成「3R」也要記得球的位置（2026-11-07 iPhone 7，林茲 史塔森 0 發）
_it = json.load(open(os.path.join(L7, "small_3p_label_3r.vision.json"), encoding="utf-8"))
m = {}
S.remember_balls(_it, m)
a = S.aim(_it, m, [3], [1, 4])
check("3P 標籤讀成 3R -> 記得自己的球、瞄最近的路西法", a is not None and a["me"] == 3 and abs(m["ball_pos"][3][0] - 0.69) < 0.03, f"{a} {m.get('ball_pos')}")
check("房間畫面的 1P～4P 不會讓畫面被當成戰鬥", S.classify([{"text": "玩家受理中", "x": .3, "y": .18}, {"text": "1P", "x": .08, "y": .3}, {"text": "2P", "x": .08, "y": .4}]) != "battle")
m = {}
k = [S.joiner_step("home", nomp, m)["kind"] for _ in range(4)]
check("主選單沒讀到參加多人遊玩 -> 先多看 3 張，第 4 張才停", k == ["wait", "wait", "wait", "stop"], str(k))

# --- 小帳提早結束：果實選完、離開結算才算打完；沒選完果實或還在連線中都不能結束 ---
home = [{"text": "主選單", "x": 0.09, "y": 0.98}, {"text": "參加多人遊玩", "x": 0.79, "y": 0.85}]
base = {"quick_exit": True, "finished": True, "battled": True, "cleared": True}
check("小帳：果實選完回到主選單 -> 打完", S.joiner_step("home", home, dict(base, fruit_done=True))["kind"] == "done")
check("小帳：果實選完、說明彈窗 -> 打完（不必等主選單）", S.joiner_step("info_popup", [], dict(base, fruit_done=True))["kind"] == "done")
check("小帳：果實選完但還在連線中 -> 不結束", S.joiner_step("loading", [], dict(base, fruit_done=True))["kind"] != "done")
check("小帳：還沒選完果實 -> 不提早結束", S.joiner_step("info_popup", [{"text": "OK", "x": 0.5, "y": 0.6}], dict(base))["kind"] == "tap")
check("主帳（沒有 quick_exit）：說明彈窗照常按 OK", S.joiner_step("info_popup", [{"text": "OK", "x": 0.5, "y": 0.6}], {"finished": True, "fruit_done": True})["kind"] == "tap")
m = {}
S.common_step("fruit_replaced", [{"text": "OK", "x": 0.5, "y": 0.62}], m)
check("按「已替換」的 OK 會記下果實選完", m.get("fruit_done") is True)

# --- 房間協調（四台一起刷，2026-11-06）：主帳最後進、房主等齊、槽位、帳號不重複、最後一台小帳才結束 ---
import threading as _th
_now = FB.time.time
def _room(**kw):
    FB.ROOM.update({"id": 5, "players": 4, "entered": {}, "first_t": 0.0, "last_t": 0.0, "main_used": 4}, **kw)
FB.ACTIVE_SMALLS.clear(); FB.ACTIVE_SMALLS.update({"iphone8"})
_room(entered={"iphone8": 5}, first_t=_now(), last_t=_now())
check("主帳（1 台小帳）：小帳剛按出擊 -> 先等", FB.main_should_wait())
_room(entered={"iphone8": 5}, first_t=_now() - 5, last_t=_now() - 5)
check("主帳（1 台小帳）：小帳進房 1.5 秒後 -> 加入", not FB.main_should_wait())
FB.ACTIVE_SMALLS.update({"iphone7"})
_room(entered={"iphone8": 5}, first_t=_now() - 5, last_t=_now() - 5)
check("主帳（2 台小帳）：只進了 1 個 -> 等第二個", FB.main_should_wait())
_room(entered={"iphone8": 5, "iphone7": 5}, first_t=_now() - 8, last_t=_now() - 5)
check("主帳（2 台小帳）：兩個都進了 -> 加入", not FB.main_should_wait())
_room(entered={"iphone8": 5, "iphone7": 4}, first_t=_now() - FB.MAIN_WAIT_SECOND_S - 1, last_t=_now() - 70)
check("主帳（2 台小帳）：第二個等超過時間 -> 先加入", not FB.main_should_wait())
_room(entered={"iphone8": 5, "iphone7": 5}, first_t=_now() - 8, last_t=_now() - 5, main_used=5)
check("主帳：這一間已經加入過 -> 不再加入", FB.main_should_wait())
check("房主（2 台小帳）：等 3 個人", FB.host_expected({"lobby_t0": _now()}) == 3)
check("房主（2 台小帳）：等太久 -> 主帳＋1 個小帳就開始", FB.host_expected({"lobby_t0": _now() - FB.HOST_WAIT_S - 1}) == 2)
FB.ACTIVE_SMALLS.discard("iphone7")
check("房主（1 台小帳）：等 2 個人", FB.host_expected({"lobby_t0": _now()}) == 2)
FB.ROOM["players"] = 4
check("4 人房：房主 1P、主帳 4P、小帳沒有固定位置", FB.room_slots("host") == [1] and FB.room_slots("main") == [4] and FB.room_slots("small") == [])
FB.ROOM["players"] = 3
check("3 人房：房主 1P＋4P、主帳 3P、小帳 2P", FB.room_slots("host") == [1, 4] and FB.room_slots("main") == [3] and FB.room_slots("small") == [2])
FB.ROOM.update(players=4, main_pos=(FB.ROOM["id"], 3))
check("4 人房但主帳先進（等太久）：主帳用實際的 3P", FB.room_slots("main") == [3])
FB.ROOM.pop("main_pos", None)
check("暱稱核對：新好友04 對、新好友06 不對、被截斷也算對", S.name_matches("新好友04", "新好友04") and not S.name_matches("新好友06", "新好友04")
      and S.name_matches("4-3嘉蘭", "4-3 嘉蘭") and not S.name_matches("3-02", "3-01") and S.name_matches("林茲史塔", "林茲 史塔森"))
_hdr = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "bond", "live1105", "small_pwlock_off.vision.json"), encoding="utf-8"))
check("募集名單左上角讀到暱稱（真實畫面）", S.header_name(_hdr) == "新好友06", str(S.header_name(_hdr)))
FB.ACTIVE_SMALLS.clear()
_lob = load("iphone8", 86)   # 真實房間畫面：1P K2、2P 4-3 嘉蘭、3P K.L
check("房間畫面讀名字：1P～3P", S.lobby_names(_lob) == {1: "K2（道具全開好嗎）", 2: "4-3嘉蘭", 3: "K.L"}, str(S.lobby_names(_lob)))
r = S.deduce_slots({1: "K2（", 2: "3-01", 3: "3-02", 4: "K.L"}, {"small:iphone8": "3-02", "small:iphone7": "3-01", "main": "K.L", "host": "K2"}, players=4)
check("兩個小帳名字很像（3-01／3-02）：各自配對正確", r == {"small:iphone8": [3], "small:iphone7": [2], "main": [4], "host": [1]}, str(r))
r = S.deduce_slots({1: "K2（", 2: "10-1", 4: "K.L"}, {"small:iphone8": "10-1", "small:iphone7": "10-2", "main": "K.L", "host": "K2"}, players=4)
check("4 人房：一個小帳名字沒讀到 -> 剩下那格就是它", r.get("small:iphone7") == [3], str(r))
# 兩台同時認領帳號：不能拿到同一個
_accts = [{"path": f"1 羈絆主力/a{i:02d}", "name": f"a{i:02d}", "id": str(i)} for i in range(12)]
_old_todo = FB.accounts_todo
FB.accounts_todo = lambda g: list(_accts)
FB.CLAIMED.clear(); FB.TRIED.clear()
_got = {"iphone8": [], "iphone7": []}
def _grab(n):
    for _ in range(6):
        r = FB.claim_account("1 羈絆主力", n)
        if r:
            _got[n].append(r["path"])
_ts2 = [_th.Thread(target=_grab, args=(n,)) for n in _got]
[t.start() for t in _ts2]; [t.join() for t in _ts2]
_all = _got["iphone8"] + _got["iphone7"]
check("兩台同時認領 12 個帳號：沒有重複、全部分完", len(_all) == 12 and len(set(_all)) == 12, str(_got))
FB.CLAIMED.clear(); FB.TRIED.clear()
FB.TRIED["1 羈絆主力/a00"] = 1
check("失敗過的帳號排到最後", FB.claim_account("1 羈絆主力", "iphone8")["path"] == "1 羈絆主力/a01")
FB.CLAIMED.clear(); FB.TRIED.clear()
_a, _b = FB.claim_account("1 羈絆主力", "iphone8"), FB.claim_account("1 羈絆主力", "iphone7")
check("兩台從清單兩端拿：同一間房的帳號名字不相鄰", _a["path"].endswith("a00") and _b["path"].endswith("a11"), f"{_a['path']} {_b['path']}")
FB.CLAIMED.clear(); FB.TRIED.clear()
# 這一輪上限（round_limit）：兩台合計只拿清單最前面的 N 個，失敗重試不另外算
FB.STARTED.clear()
_lim = [FB.claim_account("g", "iphone8", 3), FB.claim_account("g", "iphone7", 3)]
check("上限 3：兩台拿到的都在前 3 個裡", sorted(r["path"][-3:] for r in _lim) == ["a00", "a02"], str(_lim))
FB.release_account(_lim[1]["path"], failed=True)
_lim.append(FB.claim_account("g", "iphone7", 3))
check("上限 3：第三個名額是 a01", _lim[2]["path"].endswith("a01"), str(_lim[2]))
_done = {_lim[0]["path"], _lim[2]["path"]}
FB.release_account(_lim[0]["path"], failed=False); FB.release_account(_lim[2]["path"], failed=False)
FB.accounts_todo = lambda g: [a for a in _accts if a["path"] not in _done]
_r = FB.claim_account("g", "iphone8", 3)
check("上限 3：失敗過的 a02 可以重試，不佔新名額", _r and _r["path"].endswith("a02"), str(_r))
_done.add(_r["path"]); FB.release_account(_r["path"], failed=False)
check("上限 3：刷滿 3 個後兩台都拿不到新帳號", FB.claim_account("g", "iphone8", 3) is None and FB.claim_account("g", "iphone7", 3) is None)
check("上限 0＝全部：還拿得到", FB.claim_account("g", "iphone8", 0) is not None)
FB.CLAIMED.clear(); FB.TRIED.clear(); FB.STARTED.clear()
check("群組：account_groups 優先，空的用 account_group",
      FB.groups_of({"account_group": "A", "account_groups": ["A", "B"]}) == ["A", "B"] and FB.groups_of({"account_group": "A", "account_groups": []}) == ["A"])
# 先跑完的小帳不能停掉另一台：只有最後一台結束才 STOP
FB.accounts_todo = lambda g: []
class _PhoneStub:
    state = "/nonexistent"
class _SmallDev(FakeDev):
    def __init__(self, n):
        super().__init__([]); self.name = n; self.m = _PhoneStub()
FB.STOP.clear(); FB.SMALLS_ALIVE[0] = 2
FB.small_loop(_SmallDev("iphone8"), [], False)
check("第一台小帳沒帳號了：不停整輪", not FB.STOP.is_set())
FB.small_loop(_SmallDev("iphone7"), [], False)
check("最後一台小帳也結束：整輪結束", FB.STOP.is_set())
FB.accounts_todo = _old_todo
FB.STOP.clear()

print()
# --- 友情暗語的鎖沒開（灰色）就點鎖打開（2026-11-05 23:13 新好友04 找不到房間） ---
# small_pwlock_on.png 是真實畫面；small_pwlock_off_rebuilt.png 是手動重建（把鎖去色），真實的灰鎖截圖已被覆蓋
import bond_devices as BD
class _PwDev(BD.Device):
    def __init__(self, png): self.name = "iphone8"; self.rect = (0, 0, 1, 1); self.last_png = png
_LV = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "bond", "live1105")
_pw_items = json.load(open(os.path.join(_LV, "small_pwlock_on.vision.json"), encoding="utf-8"))
_pw = S.find(_pw_items, S.ROOM_PASSWORD)
_off_items = json.load(open(os.path.join(_LV, "small_pwlock_off.vision.json"), encoding="utf-8"))   # 真實灰鎖、沒有彈窗
for fn, want in (("small_pwlock_on.png", True), ("small_pwlock_off_rebuilt.png", False), ("small_pwlock_off.png", False)):
    rgb = _PwDev(os.path.join(_LV, fn)).mean_rgb(_pw["x"] + S.PW_LOCK_DX, _pw["y"])
    check(f"暗語鎖顏色：{fn} -> {'開' if want else '沒開'}", S.lock_is_on(rgb) == want, str(rgb))
# 第 1 下等搜尋完才點（彈窗開著時旁邊的暗語「設定」點得動：recordings/pw_setup s04→s05、bond.log）
_pop = json.load(open(os.path.join(_LV, "small_pwlock_off_popup.vision.json"), encoding="utf-8"))      # 真實灰鎖＋「找不到募集」
_gray = lambda **k: dict({"pw_lock_on": False, "room_list_t": 0, "seen_home": True}, **k)
m = _gray()
r = S.joiner_step("room_list", _off_items, m)
check("暗語鎖沒開、還在搜尋（真實「玩家募集搜尋中」）：只等，不點鎖", r["kind"] == "wait" and "搜尋" in r["why"] and not m.get("pw_lock_taps"), str(r))
m = _gray()
r = S.joiner_step("room_list", _pop, m)
check("暗語鎖沒開、「找不到募集」開著（真實）：直接點鎖（222 右邊），不先按重新搜尋", r["kind"] == "tap" and r["x"] > 0.88 and abs(r["y"] - _pw["y"]) < 0.02, str(r))
check("暗語鎖點 2 次還是灰的：停止", S.joiner_step("room_list", _pop, _gray(pw_lock_taps=2))["kind"] == "stop")
m = _gray()
k = [S.joiner_step("room_list", _pop, m)["kind"] for _ in range(3)]
check("暗語鎖剛點完：先只等，不算第二次", k == ["tap", "wait", "wait"] and m["pw_lock_taps"] == 1, str(k))
_t0, _real_time = 9000.0, S.time.time
try:
    S.time.time = lambda: _t0
    m, _acts = _gray(), []
    for _ in range(100):
        _acts.append((_t0, S.joiner_step("room_list", _off_items, m)["kind"]))
        _t0 += 1
        if _acts[-1][1] == "stop":
            break
    _tp = [t for t, k in _acts if k == "tap"]
    check("「搜尋中」一直不消失：等到上限還是點，2 下之後停（不會一直等）", len(_tp) == 2 and _tp[0] - 9000 == S.PW_SEARCH_MAX_S and _acts[-1][1] == "stop" and _acts[-1][0] - 9000 < 80, str((_tp, _acts[-1])))
    m = _gray()
    S.joiner_step("room_list", _off_items, m)
    S.joiner_step("lobby", [], m)               # 進了房又掉出來
    _t0 += 300
    k = []
    for _ in range(6):
        k.append(S.joiner_step("room_list", _off_items, m)["kind"])
        _t0 += 1
    check("離開募集名單再進來：等畫面穩定、等搜尋都重新算，不會一進來就點", k == ["wait"] * 6, str(k))
finally:
    S.time.time = _real_time
m = {"pw_lock_on": True, "seen_home": True}
r = S.joiner_step("room_list", _off_items, {"pw_lock_on": False, "seen_home": True})
check("暗語鎖沒開、剛進募集名單：先等，不馬上點", r["kind"] == "wait", str(r))
check("暗語鎖已開：照常找房間，不點鎖", "鎖" not in S.joiner_step("room_list", _pw_items, m).get("why", ""))

# --- 主帳也要量鎖色（2026-12-22 20:38 主手機鎖是灰的，一直搜尋不到有暗語的房間；以前只有小帳量） ---
# live1222/main16pm_pwlock_off（20:39 真圖，灰鎖、搜尋中）、main16pm_pwlock_on（20:43 真圖，金鎖、名單上有 K2 的時之間 壹）
_L22 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "bond", "live1222", "main16pm_pwlock_")
_lk = {n: json.load(open(_L22 + n + ".vision.json", encoding="utf-8")) for n in ("off", "on")}      # 主手機整張就是遊戲範圍
_lk_pw, _lk_set = S.pw_box(_lk["off"]), next(i for i in _lk["off"] if i["text"] == "設定" and i["x"] > 0.85)
# 主手機「找不到募集」彈窗沒有真圖：手動重建＝off 真圖拿掉「搜尋中」，加上小帳真圖的彈窗文字，「重新搜尋」放 bond.log 主手機實際點的位置 (0.500, 0.663)
_lk["popup"] = [i for i in _lk["off"] if i["text"] != "搜尋中"] + [dict(i, **({"x": 0.500, "y": 0.663} if i["text"] == "重新搜尋" else {}))
                                                               for i in _pop if i["text"] in ("找不到募集", "找不到有效的募集", "重新搜尋")]
_r = S.joiner_step("room_list", _lk["popup"], {"pw_lock_on": False, "room_list_t": 0, "seen_home": True})
check("主手機點鎖的位置：鎖頭中央，在上面「設定」的下緣之下", _r["kind"] == "tap" and abs(_r["x"] - 0.924) < 0.005 and abs(_r["y"] - 0.204) < 0.005
      and _r["y"] - 0.012 > _lk_set["y"] + _lk_set["h"] / 2, f"{_r} {_lk_set}")


class LockDev(BD.Device):
    """募集名單替身：真圖＋真的 mean_rgb，照實機的順序走：搜尋中 search_s 秒 → 有房間就出名單、沒有就跳「找不到募集」→ 按重新搜尋又回到搜尋中。
    點鎖在哪種畫面有反應，實機還沒有定論，兩種都跑：works="popup"（搜尋完才有）、"search"（彈窗開著沒有、搜尋中才有）、""（都沒有）；金鎖再點會關掉。看一張、點一下各過 look_s、tap_s 秒，看滿 max_looks 張就停。
    鎖是金的而且小帳進房了（join_at 張）才搜尋得到房間。"""
    def __init__(self, name="main16pm", works="popup", look_s=1.5, tap_s=0.0, search_s=7.0, max_looks=60, join_at=25):
        self.look_s, self.tap_s, self.search_s, self.max_looks, self.join_at = look_s, tap_s, search_s, max_looks, join_at
        self.name, self.rect, self.last_png, self.orbs = name, BD.GAME_RECTS[name], "", None
        self.works, self.lock, self.looks, self.taps, self.rgbs, self.closed = works, "off", 0, [], [], 0
        self.small, self.t_search = name == "iphone8", None
        self.pop = _pop if self.small else _lk["popup"]
    def state(self):
        if Clock.t - self.t_search < self.search_s:
            return "search"
        return "rooms" if self.lock == "on" and self.looks >= self.join_at else "popup"
    def look(self):
        Clock.t += self.look_s
        self.looks += 1
        self.t_search = self.t_search or Clock.t
        if self.looks >= self.max_looks:
            FB.STOP.set()
        if self.looks == self.join_at and not self.small:        # 第一個小帳這時才進房
            FB.ROOM["entered"]["iphone8"] = FB.ROOM["id"]
        st = self.state()
        if self.small:
            self.last_png = os.path.join(_LV, f"small_pwlock_{self.lock}.png")
            return [dict(i) for i in {"search": _off_items, "popup": _pop, "rooms": _pw_rooms}[st]]
        self.last_png = _L22 + self.lock + ".png"
        return [dict(i) for i in {"search": _lk["off"], "popup": _lk["popup"], "rooms": _lk["on"]}[st]]
    def mean_rgb(self, *a, **k):
        self.rgbs.append(super().mean_rgb(*a, **k))
        return self.rgbs[-1]
    def tap(self, x, y, why):
        st = self.state()
        self.taps.append((self.looks, round(x, 3), round(y, 3), why, st))
        Clock.t += self.tap_s
        if x > 0.88 and 0.19 < y < 0.23 and (st == "search") == (self.works == "search") and self.works:
            self.lock = "off" if self.lock == "on" else "on"
            self.t_search = Clock.t
        elif 0.45 < x < 0.55 and st == "popup" and y > 0.6:      # 「重新搜尋」（看位置，不看理由文字）
            self.t_search = Clock.t
        elif "房間" in why:
            FB.STOP.set()                       # 點到房間就夠了
    def locks(self): return [t for t in self.taps if "點鎖打開" in t[3]]
    def keep(self, tag): return tag
    def close(self): self.closed += 1


_pw_rooms = json.load(open(os.path.join(_LV, "..", "live1122", "small_orbs_222.vision.json"), encoding="utf-8"))    # iPhone 8 真圖：名單上有 K2 的時之間 壹


def lock_run(dev, fn):
    """小帳還沒進房時主帳（或房主）停在募集名單；跑 fn，回傳失敗原因（或 None）。用完還原房間狀態。"""
    room, flags = dict(FB.ROOM), {e: e.is_set() for e in (FB.STOP, FB.FINISHED, FB.MAIN_ACTIVE, FB.NO_MAIN)}
    act_, log_, clock_, sleep_ = set(FB.ACTIVE_SMALLS), FB.log, FB.time.time, FB.time.sleep
    FB.ROOM.update(id=7, entered={}, first_t=0.0, last_t=0.0, main_used=-1, main_rooms=set(), started=-1)
    FB.ACTIVE_SMALLS.clear(); FB.ACTIVE_SMALLS.add("iphone8")
    [e.clear() for e in flags]
    LOCK_LOG.clear()
    FB.log, Clock.t, FB.time.time = LOCK_LOG.append, 5000.0, lambda: Clock.t
    FB.time.sleep = lambda s: setattr(Clock, "t", Clock.t + s)
    try:
        fn(dev)
        return None, FB.STOP.is_set(), FB.NO_MAIN.is_set()
    except FB.RoundFailed as e:
        return str(e), FB.STOP.is_set(), FB.NO_MAIN.is_set()
    finally:
        FB.log, FB.time.time, FB.time.sleep = log_, clock_, sleep_
        FB.ROOM.clear(); FB.ROOM.update(room)
        FB.ACTIVE_SMALLS.clear(); FB.ACTIVE_SMALLS.update(act_)
        FB.CLOSED.discard(dev.name)
        [e.set() if v else e.clear() for e, v in flags.items()]


LOCK_LOG = []
_d = LockDev()
lock_run(_d, lambda d: FB.play_round(d, "main", [3]))
_ph = _d.locks()
check("主帳看到灰鎖（真圖）：有量顏色，灰、金都判對", bool(_d.rgbs) and not S.lock_is_on(_d.rgbs[0]) and S.lock_is_on(_d.rgbs[-1]), str(_d.rgbs[:1] + _d.rgbs[-1:]))
check("主帳看到灰鎖：搜尋中不點，搜尋完點一次就打開，小帳還沒進房就先開好", len(_ph) == 1 and _ph[0][1:3] == (0.924, 0.204) and _ph[0][4] == "popup" and _ph[0][0] < _d.join_at, str(_d.taps))
check("鎖打開後：等小帳進房才點時之間 壹的房間，鎖不再點（不會又關掉）", _d.lock == "on" and "時之間" in _d.taps[-1][3] and _d.taps[-1][0] >= _d.join_at, str(_d.taps))
_d = LockDev(works="")
_why, _stop, _nomain = lock_run(_d, lambda d: FB.main_loop(d, [3]))       # 真的 main_loop＋_play_round
check("主帳點 2 次鎖還是灰的：彈窗開著、搜尋中各點 1 次（中間按 1 次重新搜尋）就退出，不等 180 秒", [t[4] for t in _d.locks()] == ["popup", "search"] and len(_d.taps) == 3 and _d.looks < 25, str((_d.looks, _d.taps)))
check("　只退主帳：不停整輪、這輪改成沒有主帳、主手機有釋放、日誌寫原因", not _stop and _nomain and _d.closed == 1
      and any("主帳退出" in x and "還是灰的" in x for x in LOCK_LOG), str((_stop, _nomain, _d.closed, LOCK_LOG)))
# 第 2 下真的要送出去：_play_round 的連點保護（TAP_RETRY_S，從點完才算）不能把它吞掉。主手機看一張約 0.6 秒，點一下要先查前景，耗時不一定
for _ts_ in (0.3, 1.0, 1.5, 2.2):
    _d = LockDev(works="", look_s=0.6, tap_s=_ts_)
    _why, _stop, _ = lock_run(_d, lambda d: FB.play_round(d, "main", [3]))
    check(f"點一下要 {_ts_} 秒：鎖還是灰的時實際送出 2 次才退出", len(_d.locks()) == 2 and len(_d.taps) == 3 and "還是灰的" in (_why or "") and not _stop, str((_why, _d.taps)))
for _ss in (0.5, 3.0, 7.0, 12.0, 19.0):       # 搜尋時間不一：都要能打開、只點一次、點到房間
    for _dn, _role in (("main16pm", "main"), ("iphone8", "small")):
        _d = LockDev(_dn, look_s=1.2, search_s=_ss, max_looks=120)
        _why, _stop, _ = lock_run(_d, lambda d: FB.play_round(d, _role, [3] if _role == "main" else [2]))
        check(f"{'主帳' if _role == 'main' else '小帳'}搜尋一次 {_ss} 秒：鎖點一次就開，最後點到房間", len(_d.locks()) == 1 and _d.lock == "on" and "時之間" in _d.taps[-1][3], str((_why, _d.looks, _d.taps)))
# 相反的情況：彈窗開著點鎖沒反應、搜尋中才有（2026-11-05 23:31:30 唯一成功的那次，當時畫面沒有彈窗）：第 2 下要能打開
for _ss in (7.0, 12.0):
    for _dn, _role in (("main16pm", "main"), ("iphone8", "small")):
        _d = LockDev(_dn, works="search", look_s=1.2, search_s=_ss, max_looks=120)
        _why, _stop, _ = lock_run(_d, lambda d: FB.play_round(d, _role, [3] if _role == "main" else [2]))
        check(f"{'主帳' if _role == 'main' else '小帳'}：彈窗開著點鎖沒反應時（搜尋一次 {_ss} 秒），按重新搜尋後第 2 下打開，最後點到房間", len(_d.locks()) == 2 and _d.lock == "on" and "時之間" in _d.taps[-1][3], str((_why, _d.looks, _d.taps)))
_d = LockDev("ipad")
lock_run(_d, lambda d: FB.play_round(d, "host", [1, 4]))
check("房主不受影響：不量鎖色、不點鎖", _d.looks > 3 and not _d.rgbs and not any("鎖" in t[3] for t in _d.taps), str((_d.looks, _d.rgbs, _d.taps)))

# --- 2026-11-08 凌晨兩次整輪停掉（都在 iPad 房主） ---
L8 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "bond", "live1108")
def _l8(n):
    return json.load(open(os.path.join(L8, n + ".vision.json"), encoding="utf-8"))
_it = _l8("host_home_shortcut_misread")
a = S.host_step(S.classify(_it), _it, {}, 3)
check("02:40 主選單 SHORT CUT 讀成「SHORLCULE」-> 照樣點它", S.classify(_it) == "home" and a["kind"] == "tap" and "SHORT CUT" in a["why"] and abs(a["y"] - 0.75) < 0.03, f"{S.classify(_it)} {a}")
for _n in ("host_rank_up", "host_rank_up_early"):
    _it = _l8(_n)
    for _role, _fn in (("房主", lambda sc, it, m: S.host_step(sc, it, m, 3)), ("小帳", S.joiner_step)):
        a = _fn(S.classify(_it), _it, {})
        check(f"02:14 {_n}（{_role}）：階級提升 -> 點畫面關掉", S.classify(_it) == "rank_up" and near(a, 0.5, 0.8), f"{S.classify(_it)} {a}")
m = {}
def _rk(m):
    m["rank_up_t"] = 0            # 模擬每次點完都隔了 2.5 秒以上
    return S.common_step("rank_up", _l8("host_rank_up"), m)["kind"]
k = [_rk(m) for _ in range(9)]
_m2 = {}
_k2 = [S.common_step("rank_up", _l8("host_rank_up"), _m2)["kind"] for _ in range(9)]
check("階級提升：剛點完 2.5 秒內不再點、也不算次數（11/22 iPhone 7）", _k2 == ["tap"] + ["wait"] * 8 and _m2["rank_up_n"] == 1, str(_k2))
_cn = _l8("host_rank_up") + [{"text": "連線中", "x": 0.42, "y": 0.78, "w": 0.1, "h": 0.02}]   # 手動重建：升階畫面上疊「連線中」
check("階級提升疊著連線中 -> 當讀取，不點", S.classify(_cn) == "loading", S.classify(_cn))
check("階級提升一直關不掉 -> 點 8 次後停", k == ["tap"] * 8 + ["stop"], str(k))
check("主選單上的「階級」徽章不算升級畫面", S.classify(_l8("host_home_shortcut_misread")) != "rank_up")
S.HOST_NAV["shortcut_bad"] = False
check("畫面中間的 SHORTCUT 字樣不算按鈕", S.shortcut_button([{"text": "SHORT CUT", "x": 0.5, "y": 0.4}]) is None)
_noshort = [i for i in _l8("host_home_shortcut_misread") if "SHOR" not in i["text"]]   # 手動重建：SHORT CUT 整個沒讀到
S.HOST_NAV["shortcut_bad"] = False
m = {}
k = [S.host_step("home", _noshort, m, 3) for _ in range(4)]
check("SHORT CUT 整個沒讀到 -> 等 3 張後改點「冒險」自己找關卡",
      [a["kind"] for a in k] == ["wait"] * 3 + ["tap"] and "冒險" in k[-1]["why"], str([a["why"] for a in k]))

# 實際順序：果實選完 -> 階級提升兩張 -> 回到主選單（SHORT CUT 讀錯字）-> 這場算打完，不停
m = {"battled": True, "cleared": True, "finished": True, "fruit_done": True}
k = [S.host_step(S.classify(i), i, m, 3) for i in (_l8("host_rank_up_early"), _l8("host_rank_up"), _l8("host_home_shortcut_misread"))
     if not m.update(rank_up_t=0)]
check("果實 -> 階級提升 -> 主選單：關掉升級後這場打完", [a["kind"] for a in k] == ["tap", "tap", "done"], str(k))

# --- 2026-11-16 改版後的中斷（真實畫面 fixtures/bond/live1116） ---
L16 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "bond", "live1116")
def _l16(n):
    return json.load(open(os.path.join(L16, n + ".vision.json"), encoding="utf-8"))
for n in ("iphone8_splash", "iphone7_splash"):
    got = S.classify(_l16(n))
    check(f"啟動載入畫面（黑底龍圖示）{n} -> blank，不算認不出", got == "blank", got)
_nt = _l16("iphone8_notice_market")
got = S.classify(_nt)
check("怪彈Market 公告（內文有「可購買商品」）-> info_popup，不是危險畫面", got == "info_popup", got)
a = S.joiner_step(got, _nt, {"seen_home": True})
check("公告：點底部 OK", a["kind"] == "tap" and a["y"] > 0.80, str(a))
got = S.classify(_l16("ipad_conn_error_battle"))
check("戰鬥中的「連線錯誤」-> conn_error（不是戰鬥）", got == "conn_error", got)
_buy = [dict(i) for i in _nt] + [{"text": "購買", "x": 0.5, "y": 0.80, "w": 0.1, "h": 0.03}]
check("公告上若有單獨的「購買」按鈕仍算危險", S.classify(_buy) == "danger", S.classify(_buy))

# --- 2026-11-17 23:48 iPhone 8（真實畫面 fixtures/bond/live1117） ---
L17 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "bond", "live1117")
_sp = json.load(open(os.path.join(L17, "iphone8_splash_circled.vision.json"), encoding="utf-8"))
check("載入畫面圖示讀成圈號「②3」-> blank", S.classify(_sp) == "blank", S.classify(_sp))
_ae = json.load(open(os.path.join(L17, "iphone8_app_error.vision.json"), encoding="utf-8"))
got = S.classify(_ae)
check("「目前程式發生錯誤〔重試〕」-> app_error", got == "app_error", got)
_m = {}
_acts = [S.joiner_step(got, _ae, _m) for _ in range(5)]
check("程式發生錯誤：點「重試」（不是點中央）", _acts[0]["kind"] == "tap" and abs(_acts[0]["y"] - 0.60) < 0.03, str(_acts[0]))
check("程式發生錯誤：重試 4 次都沒好 -> 停止", _acts[4]["kind"] == "stop", str(_acts[4]))

# --- 跨日記帳：羈絆算在開房那一天（2026-11-18 23:58 開打、0:00 打完的 A04、A30 被記成新的一天） ---
import tempfile as _tf, datetime as _dt
_old_led = FB.LEDGER
FB.LEDGER = os.path.join(_tf.mkdtemp(), "ledger.json")
_t = _dt.datetime(2026, 11, 17, 23, 58, 10, tzinfo=FB.TW).timestamp()
FB.ledger_mark({"path": "1 羈絆主力/A04", "name": "A04", "id": "500055609"}, "done", at=_t, shots=1)
_led = json.load(open(FB.LEDGER, encoding="utf-8"))
check("23:58 開打的一場記在 11/17", "500055609" in _led.get("2026-11-17", {}) and "2026-11-18" not in _led, str(_led))
FB.LEDGER = _old_led

# --- 2026-11-18 06:22 iPhone 8（2P）「2nd」被特效蓋住，整回合沒出手（真實畫面 fixtures/bond/live1118） ---
import bond_devices as _D
L18 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "bond", "live1118")
for _i in (1, 2):
    _png = os.path.join(L18, f"iphone8_2nd_hidden_{_i}.png")
    _it = json.load(open(_png[:-4] + ".vision.json", encoding="utf-8"))
    check(f"原圖讀不到 2nd（第 {_i} 張）-> 原本的瞄準找不到自己", S.aim(_it, {}, [2], [1, 4]) is None)
    _ex = [i for i in _D.zoom_items(_png, _D.GAME_RECTS["iphone8"]) if S.ordinal_of(i["text"]) or S.player_label_of(i["text"])]
    _a = S.aim(_it + _ex, {}, [2], [1, 4])
    check(f"放大戰場後找到自己 2P 並瞄路西法（第 {_i} 張）", bool(_a) and _a["me"] == 2 and _a["lucifer"], str(_a))

# --- 2026-11-19 extra_accounts：群組以外個別加入的帳號（階級夠的 B 系列） ---
import tempfile as _tf
_d = _tf.mkdtemp()
_acc = {"1 羈絆主力/A01 (1)": {"path": "1 羈絆主力/A01 (1)", "name": "A01"},
        "2 羈絆養成/B01 (640185699)": {"path": "2 羈絆養成/B01 (640185699)", "name": "B01"},
        "2 羈絆養成/B02 (2)": {"path": "2 羈絆養成/B02 (2)", "name": "B02"}}
json.dump(_acc, open(os.path.join(_d, "a.json"), "w", encoding="utf-8"))
_old = (FB.ACCOUNTS_JSON, FB.LEDGER, FB.cfg)
FB.ACCOUNTS_JSON, FB.LEDGER = os.path.join(_d, "a.json"), os.path.join(_d, "l.json")
FB.cfg = lambda: {"account_groups": ["1 羈絆主力"], "account_group": "1 羈絆主力", "extra_accounts": ["2 羈絆養成/B01 (640185699)"]}
_t = [r["path"] for r in FB.accounts_todo(["1 羈絆主力"])]
check("extra_accounts：B01 加在 A 群組之後，B02 不會被帶進來", _t == ["1 羈絆主力/A01 (1)", "2 羈絆養成/B01 (640185699)"], str(_t))
FB.ACCOUNTS_JSON, FB.LEDGER, FB.cfg = _old

# --- 2026-11-20 B 系列沒設友情暗語：小帳自己設 222（真實畫面 fixtures/bond/live1120，iPhone 8 B34） ---
L20 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "bond", "live1120")
_pw = lambda n: json.load(open(os.path.join(L20, f"{n}.vision.json"), encoding="utf-8"))


def _pw_step(n, m):
    it = _pw(n)
    a = S.joiner_step(S.classify(it), it, m)
    for k in ("pw_set_t", "pw_box_t"):     # 測試不等真的秒數
        if k in m:
            m[k] -= 10
    return a


_m = {}
_a = _pw_step("s04", _m)
check("暗語框空的＋找不到募集 -> 點右上「設定」", _a["kind"] == "tap" and _a["x"] > 0.85 and _a["y"] < 0.25, str(_a))
_a = _pw_step("s05", _m)
check("友情暗語框 -> 點輸入框", _a["kind"] == "tap" and (round(_a["x"], 2), round(_a["y"], 2)) == (0.50, 0.59), str(_a))
_keys = [_pw_step(n, _m) for n in ("s06", "s07_1", "s07_2")]
check("數字鍵盤 -> 按 3 次「2」", all(k["kind"] == "tap" and (k["x"], k["y"]) == S.PW_KEY_2 for k in _keys), str(_keys))
_a = _pw_step("s07_3", _m)
check("讀到 222、鍵盤還在 -> 點說明文字收鍵盤", _a["kind"] == "tap" and (_a["x"], _a["y"]) == S.PW_BLANK, str(_a))
_a = _pw_step("s08", _m)
check("讀到 222、鍵盤收了 -> 點綠色「搜尋」", _a["kind"] == "tap" and "搜尋" in _a["why"] and _a["x"] < 0.4, str(_a))
_a = _pw_step("s09", _m)
check("設好之後 -> 教學彈窗 OK（回到原本流程）", _a["kind"] == "tap" and "教學彈窗" in _a["why"], str(_a))
# 已經按滿 3 次還讀不到 222：不再多按
_m2 = {"pw_keys": 3}
_r = [_pw_step("s07_2", _m2)["kind"] for _ in range(4)]
check("按滿 3 次只讀到 22 -> 等幾次後停，不再按", _r[:3] == ["wait"] * 3 and _r[3] == "stop", str(_r))
# 暗語框是別的數字（例如 123）：不動，照舊停止
_o = [dict(i) for i in _pw("s04")] + [{"text": "123", "x": 0.80, "y": 0.208}]
# 2026-12-10 起停穩後連續 PW_BAD_LIMIT 張才停（OCR 偶爾漏讀一個字；滑入中另見 tools/test_bond_pw_slide.py）
_m = {}
_r = [S.joiner_step("room_list", _o, _m)["kind"] for _ in range(S.PW_BAD_LIMIT)]
check("暗語框是別的數字 -> 連續幾張後停止、不點設定", _r == ["wait"] * (S.PW_BAD_LIMIT - 1) + ["stop"], str(_r))
# 輸入框一開始就有別的字：停止
_b = [i for i in _pw("s05")] + [{"text": "5", "x": 0.49, "y": 0.59}]
check("輸入框裡是 5 -> 停止、不自己刪", S.joiner_step("room_list", _b, {})["kind"] == "stop")
# 點了設定、框還沒出來：等，不重複點
_m3 = {}
S.joiner_step("room_list", _pw("s04"), _m3)
check("剛點完設定 -> 等框出來，不再點", S.joiner_step("room_list", _pw("s04"), _m3)["kind"] == "wait")
# 還在「搜尋中」（fixtures/bond/live1120 沒有這張，用 s04 的字加上 iPhone 8 s03 讀到的「搜尋中」）
_s = [i for i in _pw("s04") if i["y"] < 0.40 or i["y"] > 0.90] + [{"text": "搜尋中", "x": 0.421, "y": 0.777}]
check("還在搜尋中 -> 先等，不點設定", S.joiner_step("room_list", _s, {})["kind"] == "wait")

# --- 2026-11-20 02:40 主帳先進房 2P、重進變 3P，名單沒更新，iPhone 7（B37）找不到自己整場沒出手 ---
_old_team = dict(FB.TEAM)
FB.TEAM.update(names={}, lobby_n=0)
FB.merge_lobby_names(S.lobby_names(_pw("main_lobby_2p")))
check("主帳剛進房：2P=K.L", FB.TEAM["names"].get(2) == "K.L", str(FB.TEAM["names"]))
FB.merge_lobby_names(S.lobby_names(_pw("iphone8_lobby_4p")))
FB.merge_lobby_names(S.lobby_names(_pw("main_lobby_2p")))     # 舊的少人讀數晚到，不能蓋回去
_n = FB.TEAM["names"]
check("四人到齊後名單更新：2P=B37、3P=K.L", _n.get(2) == "B37" and _n.get(3) == "K.L", str(_n))
check("B37 認得自己是 2P", S.my_slots_from_names(_n, "B37") == [2], str(S.my_slots_from_names(_n, "B37")))
check("iPhone 7 自己讀的房間畫面也是 2P=B37", S.lobby_names(_pw("iphone7_lobby_b37")).get(2) == "B37")
FB.TEAM.clear()
FB.TEAM.update(_old_team)


# --- 房主沒有 SHORT CUT：從冒險一路點到時之間 壹（2026-11-21 使用者 iPad 示範） ---
from bond_devices import PROFILES as _P
_r = _P["ipad"]["rect"]
def _hn(n):
    it = json.load(open(os.path.join(ROOT, "tools", "fixtures", "bond", "host_nav", n + ".vision.json"), encoding="utf-8"))
    return [dict(i, x=(i["x"] - _r[0]) / (_r[2] - _r[0]), y=(i["y"] - _r[1]) / (_r[3] - _r[1])) for i in it if _r[0] <= i["x"] <= _r[2]]
S.HOST_NAV["shortcut_bad"] = False
_want = {"134355": "冒險", "134359": "英雄神殿", "134414": "光明神殿", "134416": "時之間 壹", "134422": "募集多人", "134426": "出擊開房"}
for _f, _w in _want.items():
    _it = _hn(_f)
    a = S.host_step(S.classify(_it), _it, {"no_shortcut_n": 5, "quest_ok": _f == "134422"}, 2)
    check(f"冒險路線 {_f} -> 點{_w}", a["kind"] == "tap" and _w in a["why"], f"{S.classify(_it)} {a}")
_sel = _hn("134422")
check("選擇遊玩類型：點的是右邊多人，不是單人", S.host_step("menu_other", _sel, {"quest_ok": True}, 2)["x"] > 0.6)
# 選擇隊伍是時之間 貳：回主選單、這一輪不再用 SHORT CUT
_two = [dict(i, text=i["text"].replace("壹", "貳")) for i in _hn("134426")]
a = S.host_step("team_select", _two, {}, 2)
check("選擇隊伍是時之間 貳 -> 不出擊，回主選單改走冒險", a["kind"] == "tap" and "回主選單" in a["why"] and S.HOST_NAV["shortcut_bad"], str(a))
_home_sc = _l8("host_home_shortcut_misread")
a = S.host_step("home", _home_sc, {}, 2)
check("SHORT CUT 指錯過一次後，主選單直接點冒險", "冒險" in a.get("why", ""), str(a))
S.HOST_NAV["shortcut_bad"] = False
# 時之間後面讀不出壹／貳：先等，不開房
_amb = [dict(i, text=i["text"].replace("壹", "")) for i in _hn("134426")]
k = [S.host_step("team_select", _amb, m2, 2)["kind"] for m2 in [{}] for _ in range(5)]
check("讀不出壹或貳 -> 等 4 次後停，不出擊", k == ["wait"] * 4 + ["stop"], str(k))

# ---- 寶珠剛好 222（2026-11-22 00:02 A28）：暗語框只認右上那一格，不能拿寶珠數去量鎖的顏色 ----
_o = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "bond", "live1122", "small_orbs_222.vision.json"), encoding="utf-8"))
_pb = S.pw_box(_o)
check("寶珠 222：暗語框找的是右上那格", _pb is not None and 0.13 <= _pb["y"] <= 0.28, str(_pb))
_m = {"pw_lock_on": True}
_a = S.joiner_step("room_list", _o, _m)
check("寶珠 222、鎖是開的：直接點房間", _a["kind"] == "tap" and "房間" in _a["why"], str(_a))


# ---- 兩台小帳認領順序：A 系列（群組）全部拿完才輪到另加的 B 系列；第二台只在同一層從尾端拿 ----
_fake = [{"path": f"1 羈絆主力/A{i:02d}"} for i in (1, 2, 3)] + [{"path": f"2 羈絆養成/B{i:02d}"} for i in (1, 2)]
_saved = (FB.accounts_todo, FB.cfg, set(FB.CLAIMED), set(FB.STARTED), dict(FB.TRIED))
FB.accounts_todo = lambda g: list(_fake)
FB.cfg = lambda: {"small_devices": ["iphone8", "iphone7"], "account_groups": ["1 羈絆主力"], "account_group": "1 羈絆主力"}
FB.CLAIMED.clear(); FB.STARTED.clear(); FB.TRIED.clear()
_seq = []
for _d in ("iphone8", "iphone7", "iphone8", "iphone7", "iphone8"):
    _p = FB.claim_account(["1 羈絆主力"], _d)
    _seq.append(_p["path"].split("/")[1])
check("認領順序：A 從兩頭拿完才拿 B", _seq == ["A01", "A03", "A02", "B02", "B01"], str(_seq))
FB.accounts_todo, FB.cfg = _saved[0], _saved[1]
FB.CLAIMED.clear(); FB.CLAIMED.update(_saved[2]); FB.STARTED.clear(); FB.STARTED.update(_saved[3]); FB.TRIED.clear(); FB.TRIED.update(_saved[4])

# ---- 名單唯一判斷 account_plan：午夜後 4 小時內刷過的是 cool（指揮艙與腳本一致），A 在前 B 在後 ----
import datetime as _dtm
_tw = _dtm.timezone(_dtm.timedelta(hours=8))
_acc = {"1 羈絆主力/A01": {"path": "1 羈絆主力/A01", "id": "1"}, "1 羈絆主力/A02": {"path": "1 羈絆主力/A02", "id": "2"},
        "2 羈絆養成/B01": {"path": "2 羈絆養成/B01", "id": "3"}, "2 羈絆養成/B05": {"path": "2 羈絆養成/B05", "id": "5"}}
_led = {"2026-11-21": {"1": {"status": "done", "time": "23:50:00"}}, "2026-11-22": {"2": {"status": "failed", "time": "00:02:00"}}}
_pl = FB.account_plan(_acc, _led, ["1 羈絆主力"], ["2 羈絆養成/B01"], now=_dtm.datetime(2026, 11, 22, 0, 30, tzinfo=_tw))
check("account_plan：A01 跨日冷卻到 03:50、A02 失敗可重試、B01 排最後、B05 不在名單",
      [(r["path"][-3:], r["status"], r["until"]) for r in _pl] == [("A01", "cool", "03:50"), ("A02", "failed", None), ("B01", "todo", None)],
      str([(r["path"], r["status"], r["until"]) for r in _pl]))
_pl = FB.account_plan(_acc, _led, ["1 羈絆主力"], ["2 羈絆養成/B01"], now=_dtm.datetime(2026, 11, 22, 0, 30, tzinfo=_tw),
                      skip=["1 羈絆主力/A02", "2 羈絆養成/B01"])
check("account_plan：指揮艙點掉的 A02、B01（bond_skip）不進名單", [r["path"][-3:] for r in _pl] == ["A01"], str([r["path"] for r in _pl]))

# ---- 房主：募集多人之後的「選擇募集方法」-> 和大家一起（2026-11-22 22:42 iPad 繞圈） ----
_rm = _hn("ipad_recruit_method")
_a = S.host_step(S.classify(_rm), _rm, {"quest_ok": True}, 3)      # quest_ok：這一趟點過時之間 壹（沒有就不點，test_bond_nomain）
check("選擇募集方法 -> 點左邊「和大家一起」，不點 SNS", _a["kind"] == "tap" and "和大家一起" in _a["why"] and _a["x"] < 0.5, f"{S.classify(_rm)} {_a}")

# ---- 2026-12-01 iPad（1P，真實畫面 fixtures/bond/live1201）：「1st」讀不到，第 6 間第一回合整整 30 秒沒拉弓 ----
import shutil as _sh
L1201 = os.path.join(ROOT, "tools", "fixtures", "bond", "live1201")
def _l1201(n):
    it = json.load(open(os.path.join(L1201, n + ".vision.json"), encoding="utf-8"))
    return [dict(i, x=(i["x"] - _r[0]) / (_r[2] - _r[0]), y=(i["y"] - _r[1]) / (_r[3] - _r[1])) for i in it if _r[0] <= i["x"] <= _r[2]]
class _ShotDev:
    """只記下拉弓，不碰手機。"""
    name, rect = "ipad", _r
    def __init__(self, png):
        self.last_png, self.drags, self.kept = png, [], []
    def aspect(self):
        return _P["ipad"]["aspect"]
    def drag(self, a, b, ms, why):
        self.drags.append((a, b, ms, why))
    def keep(self, tag):
        self.kept.append(tag)
_log0, FB.log = FB.log, lambda m: None
_cfg0, FB.cfg = FB.cfg, lambda: dict(FB.DEFAULT_CONFIG, aim="nearest")      # 這一段測出手條件和舊瞄準（退路）；共用引擎的瞄準在 test_bond_nomain
import battle_eyes as _BE
import battle_view as _BV
import shot_log as _SL
import farm_training as _FT
_SL.DIR = _tf.mkdtemp()             # 測試不寫進真的紀錄
_lb = lambda t, x=0.2, y=0.6: {"text": t, "x": x, "y": y, "w": 0.05, "h": 0.02}
_zoom0, _D.zoom_items = _D.zoom_items, lambda *a, **k: []


def _eyes(png, items, looks=1, t=100.0):
    """和 farm_bond 的戰鬥迴圈一樣看 looks 張。"""
    e = _BE.Eyes("ipad", _r)
    for k in range(looks):
        e.see(png, items, t + k, _FT.deck_slot(png, "ipad"))
    return e


_png1, _png2 = (os.path.join(L1201, f"ipad_1st_hidden_{_i}.png") for _i in (1, 2))
_it1, _it2 = _l1201("ipad_1st_hidden_1"), _l1201("ipad_1st_hidden_2")
check("文字辨識讀不到 1st（兩張真實畫面）", all(1 not in S.ball_labels(i) for i in (_it1, _it2)))
check("球號樣板讀得到 1st（同兩張，分數 0.9 以上）", all(_BV.find_labels(_BV.load(p, _r)).get(1, (0, 0, 0))[2] >= 0.9 for p in (_png1, _png2)))
_e1 = _eyes(_png1, _it1)
check("第 1 張輪到 1P，看圓牌就知道", (_e1.slot, _e1.how) == (1, "圓牌"), (_e1.slot, _e1.how))
_dv = _ShotDev(_png1)
_ok = FB.shoot(_dv, _it1, {"my_slots": [1], "lucifers": [3, 4], "eyes": _e1}, [1])
check("iPad 1P 整回合沒出手的那張：現在會瞄最近的路西法", _ok and len(_dv.drags) == 1 and _dv.drags[0][3] == "發射：1P -> 3P（路西法）", str(_dv.drags))
_dv = _ShotDev(_png2)
check("第 2 張其實輪到第 3 顆：1P 不拉（以前不看輪到誰就拉）", not FB.shoot(_dv, _it2, {"my_slots": [1], "lucifers": [4], "eyes": _eyes(_png2, _it2)}, [1]) and not _dv.drags)
FB.ROOM["players"] = 3
_dv = _ShotDev(_png1)
check("三人房房主 [1,4]：浮起來的是第 1 張 -> 從第 1 顆瞄，不會算成第 4 顆",
      FB.shoot(_dv, _it1, {"my_slots": [1, 4], "lucifers": [], "eyes": _e1, "last_thinking": 3}, [1, 4]) and _dv.drags[0][3].startswith("發射：1P ->"), str(_dv.drags))
check("讀不到自己的名字（不知道是第幾顆）-> 不射", not FB.shoot(_ShotDev(_png1), _it1, {"my_slots": [], "eyes": _e1}, []))


class _E:
    """手動設定的看盤結果。"""
    def __init__(self, slot, how="圓牌", n=1, turn_t=100.0, pos=None):
        self.slot, self.how, self.n, self.turn_t, self.seen_t, self.last_t, self.pos, self.prev, self.err = slot, how, n, turn_t, 105.0, 104.0, pos or {}, {}, ""
        self.turn_id, self.shot = 7, None
    balls, add_text, add, still, ready = (getattr(_BE.Eyes, k) for k in ("balls", "add_text", "add", "still", "ready"))
    fired = lambda self, *a: None


_p = lambda x, y, t=101.0: (x, y, t, "球號", 0.9)
_go = lambda e, items=(), slots=(1,), luc=(4,): (lambda d: (FB.shoot(d, list(items), {"my_slots": list(slots), "lucifers": list(luc), "eyes": e, "zoom_t": 9e12}, list(slots)), d.drags))(_ShotDev(_png1))
check("球移動過、這一回合還沒重新看到自己 -> 不射（不沿用舊位置）", _go(_E(1, pos={1: _p(.2, .6, 99.0), 4: _p(.5, .6)})) == (False, []))
check("目標的位置是上一回合的 -> 不當成目標", _go(_E(1, pos={1: _p(.2, .6), 4: _p(.5, .6, 99.0)})) == (False, []))
check("這一回合都看到 -> 射", _go(_E(1, pos={1: _p(.2, .6), 4: _p(.5, .6)}))[0])
check("只靠橘色條判斷：第 1 張先不射，連續兩張才射", not _go(_E(1, "橘色條", 1, pos={1: _p(.2, .6), 4: _p(.5, .6)}))[0]
      and _go(_E(1, "橘色條", 2, pos={1: _p(.2, .6), 4: _p(.5, .6)}))[0])
check("認不出輪到誰 -> 不射", not _go(_E(None, "", 99, pos={1: _p(.2, .6), 4: _p(.5, .6)}))[0])
check("沒有別的路西法 -> 朝最近的隊友", _go(_E(1, pos={1: _p(.2, .6), 2: _p(.3, .6), 3: _p(.9, .1)}), luc=(1,))[1][0][3] == "發射：1P -> 2P（隊友）")
FB.ROOM["players"] = 4
check("四人房只標 1P～4P 的帳號：編號就是第幾顆，用這張畫面的位置", _go(_E(2), [_lb("2P", 0.3, 0.5), _lb("4P", 0.6, 0.5)], (2,))[0])
FB.ROOM["players"] = 3
check("三人房的 1P 是房主兩顆球共用的，不能當成第 1 顆", not _go(_E(1), [_lb("1P", 0.3, 0.5), _lb("2P", 0.6, 0.5)], (1, 4), ())[0])
check("這一回合看過「思考中」＝別人的回合 -> 不射", not FB.shoot(_ShotDev(_png1), [], {"my_slots": [1], "lucifers": [4], "think_id": 7,
      "eyes": _E(1, pos={1: _p(.2, .6), 4: _p(.5, .6)})}, [1]))
FB.ROOM["players"] = 2
check("兩人房的 1P、2P 每人都有兩顆，不能當成第幾顆", not _go(_E(2), [_lb("1P", 0.3, 0.5), _lb("2P", 0.6, 0.5)], (2,), ())[0])
FB.ROOM["players"] = 3
check("紅字補救已移除（球號樣板都讀得到）", not hasattr(_D, "red_first_items"))
_D.zoom_items, FB.log = _zoom0, _log0

# ---- 2026-12-01 01:58 iPad「選擇募集方法」：「無接關獎勵」讀成「黑接關獎勵」，被當成危險畫面 ----
_mr = _l1201("ipad_recruit_no_continue_misread")
check("樣本裡真的是讀錯的「接關獎勵」", any("接關獎勵" in i["text"] and "無" not in i["text"] for i in _mr))
_a = S.host_step(S.classify(_mr), _mr, {"quest_ok": True}, 3)
check("「黑接關獎勵…」不是接關窗：照常點「和大家一起」，不點 SNS", S.classify(_mr) == "menu_other" and _a["kind"] == "tap" and "和大家一起" in _a["why"] and _a["x"] < 0.5, f"{S.classify(_mr)} {_a}")
for _t in ("接關", "要接關嗎？", "使用寶珠接關", "消耗1個寶珠接關獎勵", "繼續挑戰？", "全員復活！", "目前持有寶珠", "購買"):   # 手動加上
    check(f"同一頁若真的出現「{_t}」仍是危險畫面", S.classify(_mr + [_lb(_t, 0.5, 0.5)]) == "danger", S.classify(_mr + [_lb(_t, 0.5, 0.5)]))

from farm_373 import is_continue_or_purchase as _icp   # 黎絕、禪、書庫、373 也直接用這個函式，要單獨測（沒有 DANGER_EXTRA 幫忙）
for _t in ("黑接關獎勵 要接關嗎？", "接關 黑接關獎勵中保證出現2個英雄果實！", "黑接關獎勵中保證出現2個英雄果實！要接關嗎？",
           "接關後將無法獲得接關獎勵", "接關獎勵 寶 珠1個", "消耗1個寶珠接關獎勵", "購買黑接關獎勵中保證出現",
           "接關接關獎勵中保證出現2個英雄果實！"):   # 手動重建：OCR 合併成同一行
    _b = [_lb(_t, 0.5, 0.5), _lb("是", 0.3, 0.6), _lb("否", 0.7, 0.6)]
    check(f"同一行的「{_t}」仍是危險畫面（共用函式、分類都擋）", _icp(_b) and S.classify(_b) == "danger" and S.classify(_mr + [_lb(_t, 0.5, 0.5)]) == "danger")
check("真實誤讀的那一行單獨看也不算接關", not _icp([i for i in _mr if "接關" in i["text"]]))
_a = S.host_step("menu_other", [_lb("和大家一起連線可獲得獎勵", 0.3, 0.50)] + _mr, {"quest_ok": True}, 3)
check("選擇募集方法：左邊多一行相似說明，還是點按鈕", _a["kind"] == "tap" and abs(_a["y"] - 0.584) < 0.02, str(_a))

# --- 2026-12-04 修：刷羈絆三種卡住／失敗（live1203） ---
_F = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")
_et = json.load(open(os.path.join(_F, "bond", "live1203", "iphone8_empty_team.vision.json"), encoding="utf-8"))   # iPhone 8 全螢幕＝遊戲範圍
check("「尚未在隊伍中編入怪物」（B06 真實畫面）-> empty_team", S.classify(_et) == "empty_team", S.classify(_et))
_a = S.joiner_step("empty_team", _et, {"room_tapped": True})
check("隊伍是空的 -> 停（不點 OK、不回主選單重進）", _a["kind"] == "stop" and not _a.get("fatal"), str(_a))
FB.STOP.clear()
_d = FakeDev([_et] * 5)
try:
    FB.play_round(_d, "small", [2])
    check("play_round：空隊伍 -> 這個帳號失敗", False, "沒有停")
except FB.RoundFailed as e:
    check("play_round：空隊伍 -> 只算這個帳號失敗、沒有點", "隊伍是空的" in str(e) and not FB.STOP.is_set() and not _d.taps, f"{e} {_d.taps}")
FB.STOP.clear()
import training_screens as _TS, event_screens as _ES
check("訓練冒險／統一引擎也認得空隊伍", _TS.classify(_et) == "empty_team" and _ES.classify(_et) == "empty_team", f"{_TS.classify(_et)} {_ES.classify(_et)}")

# 暱稱核對：遊戲重開（標題畫面）後要重新核對；核對過也要能抓到帳號被換掉（12/3 B06 存進別的帳號）
_rl = json.load(open(os.path.join(_F, "bond", "live1105", "small_pwlock_off.vision.json"), encoding="utf-8"))   # 真實募集名單，左上「新好友06」
_title = json.load(open(os.path.join(_F, "library_jb7", "01_open.json"), encoding="utf-8"))                        # 真實標題畫面（資料修復）
_other = [dict(i, text="新好友04") if i is next(j for j in _rl if 0.07 <= j["y"] <= 0.11 and j["x"] < 0.35) else i for i in _rl]   # 手動重建：同一頁換成別的暱稱
check("樣本：標題畫面、募集名單、換暱稱", S.classify(_title) == "title" and S.classify(_other) == "room_list" and S.header_name(_other) == "新好友04")
_m = {}
for _it in (_rl, _title, _other, _other, _other):
    FB.check_name(_m, S.classify(_it), _it, "新好友06")
check("核對過、遊戲重開後讀到別的暱稱 -> 之前的核對作廢（不能存回）", not _m.get("name_ok"), str(_m))
_m, _hit = {}, None
for _it in (_rl, _title) + (_other,) * FB.NAME_BAD_LIMIT:
    _hit = FB.check_name(_m, S.classify(_it), _it, "新好友06") or _hit
check(f"遊戲重開後連續 {FB.NAME_BAD_LIMIT} 張是別的帳號 -> 停", _hit == "新好友04", str(_hit))
_m, _hit = {}, None
for _it in (_rl,) + (_other,) * FB.NAME_BAD_LIMIT:
    _hit = FB.check_name(_m, S.classify(_it), _it, "新好友06") or _hit
check("核對過、沒經過標題畫面但連續讀到別的帳號 -> 也停", _hit == "新好友04" and not _m.get("name_ok"), str(_hit))
_m, _hit = {}, None
for _it in (_rl, _other, _rl, _other, _other, _rl):
    _hit = FB.check_name(_m, S.classify(_it), _it, "新好友06") or _hit
check("偶爾讀錯一張（中間有讀對）-> 不停、仍算核對過", _hit is None and _m.get("name_ok"), str(_m))
def _named(t):   # 手動重建：同一張募集名單、左上暱稱換成 t
    return [dict(i, text=t) if 0.07 <= i["y"] <= 0.11 and i["x"] < 0.35 else i for i in _rl]
check("樣本：舊的比對規則把「B0」「B」當成 B06（所以 check_name 要擋）", S.name_matches("B0", "B06") and S.name_matches("B", "B06"))
_m, _hit = {"name_ok": True}, None
for _t in ("B07", "B0", "B07", "B07", "B07"):
    _hit = FB.check_name(_m, "room_list", _named(_t), "B06") or _hit
check("換成 B07、中間一張讀成「B0」-> 不歸零，第 4 張 B07 就停", _hit == "B07" and not _m.get("name_ok"), f"{_hit} {_m}")
_m = {}
for _t in ("B0", "B", "B0"):
    FB.check_name(_m, "room_list", _named(_t), "B06")
check("一直只讀到一半的暱稱 -> 不算核對過（不存回）", not _m.get("name_ok"), str(_m))
_m = {}
FB.check_name(_m, "room_list", _named("林茲史塔"), "林茲 史塔森")
check("長名字被截斷（至少 4 個字）-> 仍算對", _m.get("name_ok") is True, str(_m))
_m = {}
FB.check_name(_m, "title", _title, "新好友06")
FB.check_name(_m, "room_list", _rl, "新好友06")
check("正常流程：開遊戲（標題）-> 募集名單讀到自己 -> 核對過", _m.get("name_ok") is True)

# 主帳最後進房、直接看到戰鬥畫面（沒看到房間畫面）也要記「主帳在這間」（11/27～12/4 誤判 31 場）
_room(id=7, entered={"iphone8": 7, "iphone7": 7}, main_used=6, main_rooms={6})
_m = {}
FB.note_main_joined(_m, "loading")
check("主帳：還在連線中 -> 還不算進房", 7 not in FB.ROOM["main_rooms"])
FB.note_main_joined(_m, "battle")
check("主帳：沒看到房間、直接進戰鬥 -> 記進這一間、排 4P", 7 in FB.ROOM["main_rooms"] and FB.ROOM["main_used"] == 7
      and FB.ROOM["main_pos"] == (7, 4), str(FB.ROOM))
FB.ROOM["main_rooms"].discard(7)
FB.note_main_joined(_m, "battle")
check("主帳：同一場只記一次", 7 not in FB.ROOM["main_rooms"])
_room(id=8, entered={"iphone8": 8}, main_used=7, main_rooms={7})
FB.note_main_joined({}, "lobby")
check("主帳：房間畫面照舊記（等太久先進，排 3P）", 8 in FB.ROOM["main_rooms"] and FB.ROOM["main_pos"] == (8, 3), str(FB.ROOM))
FB.ROOM.pop("main_pos", None)

# --- 2026-12-04 改用圖形比對找 1P～4P（live1204，A01 在 iPhone 8 連續幾回合「找不到自己的球」的真實截圖） ---
_L4 = os.path.join(_F, "bond", "live1204")
def _l4(n, dev):
    r = BD.GAME_RECTS[dev]
    it = json.load(open(os.path.join(_L4, n + ".vision.json"), encoding="utf-8"))
    return os.path.join(_L4, n + ".png"), [dict(i, x=(i["x"] - r[0]) / (r[2] - r[0]), y=(i["y"] - r[1]) / (r[3] - r[1])) for i in it]
_ptop, _itop = _l4("iphone8_2p_top", "iphone8")
_phid, _ihid = _l4("iphone8_2p_hidden", "iphone8")
_p3rd, _i3rd = _l4("main16pm_3rd_like_3p", "main16pm")
check("文字辨識讀不到停在最上面的 2P（真實畫面）", 2 not in S.player_labels(_itop), str(S.player_labels(_itop).keys()))
_ft = _BV.find_player_labels(_BV.load(_ptop, BD.GAME_RECTS["iphone8"]))
check("圖形比對找得到 4 顆，2P 在最上面（約 0.52, 0.15）", sorted(_ft) == [1, 2, 3, 4] and abs(_ft[2][0] - 0.519) < 0.01
      and abs(_ft[2][1] - 0.152) < 0.01, str(_ft))
_fh = _BV.find_player_labels(_BV.load(_phid, BD.GAME_RECTS["iphone8"]))
check("2P 被擋住的那張：找到看得到的 1P、3P、4P，不會硬認出 2P", sorted(_fh) == [1, 3, 4], str(_fh))
check("文字辨識在那張只讀到 4P", sorted(S.player_labels(_ihid)) == [4], str(S.player_labels(_ihid).keys()))
check("標 1st～4th 的帳號：「3rd」不會被當成 3P（主手機真實畫面，3P 樣板 0.60）",
      _BV.find_player_labels(_BV.load(_p3rd, BD.GAME_RECTS["main16pm"])) == {})
check("標 1st～4th 的帳號：iPad 兩張也找不到 1P～4P", all(_BV.find_player_labels(_BV.load(p, _r)) == {} for p in (_png1, _png2)))


class _ShotDev8(_ShotDev):
    name, rect = "iphone8", BD.GAME_RECTS["iphone8"]
    def aspect(self):
        return _P["iphone8"]["aspect"]
    def ss(self):                        # 這張是 BOSS 戰（2026-12-22 起看上方血條就知道），auto 會問 SS 位置；這裡只測出手，當成沒量過
        return None


FB.ROOM["players"] = 4
_D.zoom_items, FB.log = (lambda *a, **k: []), (lambda m: None)
_d8 = _ShotDev8(_ptop)
_ok = FB.shoot(_d8, _itop, {"my_slots": [2], "lucifers": [], "eyes": _E(2), "zoom_t": 9e12}, [2])
check("A01 第 2 顆停在最上面：現在會出手（以前整回合不射）", _ok and len(_d8.drags) == 1 and _d8.drags[0][3].startswith("發射：2P ->"), str(_d8.drags))
_e = _E(2)
FB.my_balls(_e, _itop, _ptop, BD.GAME_RECTS["iphone8"])
check("位置記成「編號樣板」，球心在編號下方", _e.pos[2][3] == "編號樣板" and abs(_e.pos[2][1] - (_ft[2][1])) < 1e-6, str(_e.pos.get(2)))
_d8 = _ShotDev8(_phid)
check("自己的 2P 被擋住 -> 還是不射（不亂打）", not FB.shoot(_d8, _ihid, {"my_slots": [2], "lucifers": [], "eyes": _E(2), "zoom_t": 9e12}, [2]) and not _d8.drags)
FB.ROOM["players"] = 3
_e = _E(1)
FB.my_balls(_e, _itop, _ptop, BD.GAME_RECTS["iphone8"])
check("三人房：圖形比對到的 1P 一樣不當成第 1 顆（房主兩顆共用）", 1 not in _e.pos and 2 in _e.pos, str(_e.pos.keys()))
_e = _E(2)
FB.my_balls(_e, _itop, "/不存在.png", BD.GAME_RECTS["iphone8"])
FB.cfg = _cfg0
check("讀圖失敗 -> 照樣用文字辨識（3P、4P）", sorted(_e.pos) == [3, 4] and _e.pos[4][3] == "玩家編號", str(_e.pos))
_D.zoom_items, FB.log = _zoom0, _log0

# --- 2026-12-04 07:20 iPhone 7「攻略提示：體力值超限回復」被當成危險畫面，四台整輪停掉（OCR 沒讀到橘色 OK） ---
_ptip, _itip = _l4("iphone7_tip_no_ok", "iphone7")
check("真實畫面：原圖沒讀到 OK、內文有「使用寶珠」", not S.ok_button(_itip) and any("使用寶珠" in i["text"] for i in _itip))
check("標題是「攻略提示」-> 彈窗，不是危險畫面", S.classify(_itip) == "info_popup", S.classify(_itip))
_a = S.common_step("info_popup", _itip, {})
check("讀不到 OK -> 等，不亂點（不點「確認」存截圖）", _a["kind"] == "wait", str(_a))


class _TipDev:
    name, rect = "iphone7", BD.GAME_RECTS["iphone7"]
    def __init__(self, png): self.last_png = png


_log0b, FB.log = FB.log, (lambda m: None)
_z = FB.popup_ok_zoom(_TipDev(_ptip), _itip)
_a = S.common_step("info_popup", _z, {})
check("放大辨識補到 OK -> 點 OK（在畫面中間偏下，不是右邊的「確認」）", _a["kind"] == "tap" and abs(_a["x"] - 0.5) < 0.05
      and abs(_a["y"] - 0.642) < 0.03, str(_a))
check("已經讀到 OK 的彈窗不再放大", FB.popup_ok_zoom(_TipDev("/不存在.png"), _z) is _z)
check("讀圖失敗 -> 原樣回傳（照樣等）", FB.popup_ok_zoom(_TipDev("/不存在.png"), _itip) == _itip)
FB.log = _log0b
for _t in ("繼續挑戰？", "目前持有寶珠：59個", "接關", "購買", "寶珠1個 全員復活！"):     # 手動加上
    check(f"攻略提示上真的出現「{_t}」仍是危險畫面", S.classify(_itip + [_lb(_t, 0.5, 0.5)]) == "danger", S.classify(_itip + [_lb(_t, 0.5, 0.5)]))
_nt = [i for i in _itip if i["text"] != "攻略提示"]
check("沒有「攻略提示」標題、只有「使用寶珠」-> 仍是危險畫面", S.classify(_nt) == "danger", S.classify(_nt))
check("「攻略提示」不在標題的位置（畫面最下面）-> 不算豁免", S.classify(_nt + [_lb("攻略提示", 0.5, 0.95)]) == "danger")

print("全部通過" if not FAILS else f"失敗 {len(FAILS)} 項")
sys.exit(1 if FAILS else 0)

