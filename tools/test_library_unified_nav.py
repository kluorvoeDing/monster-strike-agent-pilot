"""
追憶書庫掃蕩（統一引擎，library_screens.py）的離線重播測試。
畫面：tools/fixtures/library/*.vision.json＝2026-10-26 主手機真實截圖用 Mac Vision 重新辨識（tools/reocr_fixtures.py），
篩選按鈕的顏色直接從同名 png 取。沒有手動重建的畫面；「改過文字」的案例會在名稱裡註明。
"""
import copy
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
from PIL import Image  # noqa: E402
import event_screens as E  # noqa: E402
import library_screens as L  # noqa: E402
from bond_devices import PROFILES  # noqa: E402

FX = os.path.join(HERE, "fixtures", "library")
fails = 0


def check(name, ok, extra=""):
    global fails
    print(("ok  " if ok else "FAIL"), name, "" if ok else extra)
    fails += 0 if ok else 1


def fx(n):
    with open(os.path.join(FX, n + ".vision.json"), encoding="utf-8") as f:
        return json.load(f)


def rgb_of(n):
    im = Image.open(os.path.join(FX, n + ".png")).convert("RGB")
    W, H = im.size
    return lambda x, y: im.getpixel((int(x * W), int(y * H)))


def TGT(**kw):
    d = dict(id="lib_sweep", name="追憶書庫 掃蕩 · 極", difficulty="極", source="library_sweep", list_kw=(), title_kw="",
             filter_traps=["無陷阱"], allow_traps=[], check_traps=True)
    d.update(kw)
    return d


def M(n="", tgt=None, **kw):
    m = {"acc": {"target": tgt or TGT(), "rgb": rgb_of(n) if n else None, "lib_layout": PROFILES["main16pm"]["library"], "dev": "main16pm",
                 "key": "1 羈絆主力/A28 (010160767)"}}
    m.update(kw)
    return m


def act(n, mem, items=None):
    """同一張畫面最多看 4 次（等畫面停穩的 wait 不算結果）。"""
    it = items if items is not None else fx(n)
    sc = L.classify(it)
    a = L.step(sc, it, mem)
    for _ in range(8):
        if a["kind"] != "wait":
            break
        a = L.step(sc, it, mem)
    return sc, a


def at(a, x, y, tol=0.012):
    return a["kind"] == "tap" and abs(a["x"] - x) <= tol and abs(a["y"] - y) <= tol


# ---------- 分類 ----------
for n, want in (("02_library_list", "lib_list"), ("03_filter_panel", "lib_filter"), ("04_difficulty_dropdown", "lib_filter"),
                ("05_reward_dropdown", "lib_filter"), ("06_filter_set", "lib_filter"), ("07_list_filtered", "lib_list"),
                ("08_stage_banner", "lib_banner"), ("09_stage_detail", "lib_detail"), ("33_detail_traps", "lib_detail"),
                ("34_trap_legend", "lib_legend"), ("45_banner_ex_note", "lib_banner"), ("46_extra_chance", "extra_chance"),
                ("01_adventure_menu", "quest_grid"), ("00_start", "home"), ("13_special_reward", "result")):
    check(f"分類 {n} -> {want}", L.classify(fx(n)) == want, L.classify(fx(n)))
check("書庫設定檔讀得到", (E.load_stage("lib_sweep") or {}).get("source") == "library_sweep"
      and isinstance(E.load_stage("lib_sweep").get("filter_traps"), list))


# ---------- 關卡檔 nav 覆寫陷阱篩選（2026-12-08）：逐鍵看 nav 有沒有寫，沒寫的照舊讀 config.json ----------
def _load_with(nav, cfg):
    """暫存根目錄（stages/t.json＋config.json），換掉 STAGES_DIR 讀一次；_config() 讀的是 STAGES_DIR 上一層的 config.json。"""
    import tempfile
    root = tempfile.mkdtemp(prefix="ms_stage_")
    os.makedirs(os.path.join(root, "stages"))
    with open(os.path.join(root, "stages", "t.json"), "w", encoding="utf-8") as f:
        json.dump({"engine": "unified", "scenario": "sweep", "difficulty": "極", "nav": dict(source="library_sweep", **nav)}, f, ensure_ascii=False)
    if cfg is not None:
        with open(os.path.join(root, "config.json"), "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False)
    old, E.STAGES_DIR = E.STAGES_DIR, os.path.join(root, "stages")
    try:
        return E.load_stage("t")
    finally:
        E.STAGES_DIR = old


def _traps(d):
    return d["filter_traps"], d["allow_traps"], d["check_traps"], d["reward_any"]


CFG = {"library_filter_traps": ["重力護罩"], "library_allow_traps": ["風扇"], "library_check_traps": True}
check("nav 三鍵都寫：全用關卡檔（check_traps: false 生效）",
      _traps(_load_with({"filter_traps": ["傷害壁"], "allow_traps": ["傷害壁", "地雷"], "check_traps": False}, CFG))
      == (["傷害壁"], ["傷害壁", "地雷"], False, False))
check("nav 只寫 filter_traps：allow／check 照 config.json",
      _traps(_load_with({"filter_traps": ["地雷"]}, CFG)) == (["地雷"], ["風扇"], True, False))
check("nav 只寫 check_traps: false：篩選／允許照 config.json、不讀陷阱",
      _traps(_load_with({"check_traps": False}, CFG)) == (["重力護罩"], ["風扇"], False, False))
check("nav 寫 check_traps: true 蓋過 config 的 false",
      _load_with({"check_traps": True}, dict(CFG, library_check_traps=False))["check_traps"] is True)
check("nav 寫空清單 allow_traps: []：用空清單（鍵存在就算），不退回 config",
      _load_with({"allow_traps": []}, CFG)["allow_traps"] == [])
check("nav 沒寫：三鍵都照 config.json（和改之前一樣）", _traps(_load_with({}, CFG)) == (["重力護罩"], ["風扇"], True, False))
check("nav 沒寫、config.json 也沒有：預設 無陷阱／[]／要檢查", _traps(_load_with({}, None)) == (["無陷阱"], [], True, False))
check("nav.reward 照舊只看 reward（覆寫陷阱不影響重打模式判斷）",
      _load_with({"reward": "any", "filter_traps": ["傷害壁"]}, CFG)["reward_any"] is True
      and _load_with({"filter_traps": ["傷害壁"], "check_traps": False}, CFG)["reward_any"] is False)
for sid, trap in (("lib_dw", "傷害壁"), ("lib_mine", "地雷")):
    st = E.load_stage(sid) or {}
    check(f"{sid}.json：只篩「{trap}」、不讀陷阱詳情、只打獎勵未領取、不換隊、smart、設定合格",
          st.get("filter_traps") == [trap] and st.get("check_traps") is False and st.get("reward_any") is False
          and st.get("team") == "" and st.get("aim") == "smart" and st.get("source") == "library_sweep"
          and list(st.get("allow_traps") or []) == list(L.TRAP_NAMES) and L.validate(st) == "", st)
check("書庫掃蕩每種模式都開放：主手機、iPhone 8（沿用 iPhone 7）、iPad（2026-12-08）、iPhone XS（2026-12-22）",
      L.DEVICES == ("main16pm", "iphone8", "ipad", "iphonexs") and L.NOTRAP_ONLY_DEVICES == ()
      and __import__("web_console").LIB_DEVICES == L.DEVICES and all(PROFILES[d].get("library") for d in L.DEVICES))
NT = dict(filter_traps=["無陷阱"], reward_any=False, team="")
MODES = (("無陷阱＋獎勵未領取＋不換隊", {}), ("篩陷阱「傷害壁」", dict(filter_traps=["傷害壁"])), ("篩選是空的", dict(filter_traps=[])),
         ("重打模式（reward any）", dict(reward_any=True)), ("指定隊伍", dict(team="隊伍3")))
for why, kw in MODES:
    t = dict(NT, **kw)
    check(f"{why} -> 四台都准", all(L.refusal(d, t) == "" for d in L.DEVICES) and L.devices_for(t) == L.DEVICES, L.devices_for(t))
check("沒量過書庫的裝置（iphone7）-> 不管什麼設定都不准", "還沒量過" in L.refusal("iphone7", NT) and "還沒量過" in L.refusal("iphone7", dict(NT, team="隊伍3")))
for sid in ("lib_sweep", "lib_notrap", "lib_dw", "lib_mine", "lib_warp"):
    st = E.load_stage(sid) or {}
    check(f"{sid}.json -> XS 准", st and L.refusal("iphonexs", st) == "", L.refusal("iphonexs", st) if st else "讀不到")
# 帳號限制（2026-12-22 審查）：重打只限 A28（四台都是）、只限無陷阱；iPhone XS 書庫指定隊伍只限 A28；iPhone 8 換隊照舊
A28_, OTHERS = "1 羈絆主力/A28 (010160767)", ("1 羈絆主力/A01 (418615927)", "3 小帳/B01", "device:iphonexs", "device:ipad", "", None)
for d in L.DEVICES:
    check(f"重打（{d}）：A28 准；其他帳號、沒給帳號都不准（有原因）", L.account_refusal(d, dict(NT, reward_any=True), A28_) == ""
          and all("A28" in L.account_refusal(d, dict(NT, reward_any=True), k) for k in OTHERS))
    check(f"一般掃蕩（{d}）：不看帳號", all(L.account_refusal(d, NT, k) == "" for k in (A28_, *OTHERS)))
    check(f"指定隊伍（{d}）：{'只准 A28' if d == 'iphonexs' else '帳號不限（照舊）'}", L.account_refusal(d, dict(NT, team="隊伍3"), A28_) == ""
          and all(bool(L.account_refusal(d, dict(NT, team="隊伍3"), k)) == (d == "iphonexs") for k in OTHERS))
    check(f"重打（{d}）配陷阱篩選、沒篩：不准", all("無陷阱" in L.refusal(d, dict(NT, reward_any=True, filter_traps=f)) for f in (["地雷"], [], ["無陷阱", "地雷"])))
for d, kw in (("iphone8", dict(reward_any=True)), ("iphonexs", dict(team="隊伍3"))):        # 導航本身也擋：不管從哪裡進來，第一步就停、不點
    for k in OTHERS:
        _m = M("", TGT(**kw))
        _m["acc"].update(dev=d, key=k)
        _a = L.step("home", fx("00_start"), _m)
        check(f"導航：{d}、{kw}、帳號 {k} -> 停、不點", _a["kind"] == "stop" and "A28" in _a["why"], _a)
# 只開無陷阱掃蕩的名單（NOTRAP_ONLY_DEVICES，現在是空的）機制照舊有效：新裝置先放這裡
_no = L.DEVICES, L.NOTRAP_ONLY_DEVICES
L.DEVICES, L.NOTRAP_ONLY_DEVICES = ("main16pm", "iphone8", "ipad"), ("iphonexs",)
try:
    for why, kw in MODES:
        t = dict(NT, **kw)
        check(f"（放進只開無陷阱掃蕩的名單時）{why} -> {'准' if not kw else '不准（有原因）'}、其他台照舊准",
              (L.refusal("iphonexs", t) == "" if not kw else "只實跑過" in L.refusal("iphonexs", t)) and all(L.refusal(d, t) == "" for d in L.DEVICES), L.refusal("iphonexs", t))
finally:
    L.DEVICES, L.NOTRAP_ONLY_DEVICES = _no
check("iPad 書庫位置表 14 個鍵齊全、沒有換隊（team_swipe）", set(PROFILES["ipad"]["library"]) == set(L.LAYOUT_KEYS)
      and "team_swipe" not in PROFILES["ipad"]["library"], sorted(PROFILES["ipad"]["library"]))
check("沒有書庫位置表（lib_layout=None）的裝置 -> 照舊不操作", L.step("lib_list", fx("07_list_filtered"),
      {"acc": {"target": TGT(), "rgb": None, "lib_layout": None, "dev": "ipad"}})["kind"] == "stop")

# ---------- 正常流程（對照 fixtures/library/README.md 當時實際點的位置）----------
sc, a = act("00_start", M())
check("主選單 -> 冒險", at(a, 0.50, 0.786), a)
sc, a = act("01_adventure_menu", M())
check("冒險分類 -> 追憶書庫圖示（標籤 y − 0.036）", at(a, 0.377, 0.462), a)
sc, a = act("02_library_list", M("02_library_list"))
check("列表：這一場還沒確認篩選 -> 先打開篩選", at(a, 0.73, 0.202), a)
sc, a = act("03_filter_panel", M("03_filter_panel"))
check("篩選面板（都沒選）-> 選無陷阱", at(a, 0.181, 0.570), a)
sc, a = act("04_difficulty_dropdown", M("04_difficulty_dropdown"))
check("難度選單 -> 極（不是究極／超究極）", at(a, 0.475, 0.557), a)
sc, a = act("05_reward_dropdown", M("05_reward_dropdown"))
check("獎勵選單 -> 獎勵未領取", at(a, 0.784, 0.597), a)
m = M("06_filter_set")
sc, a = act("06_filter_set", m)
check("三項都對 -> 決定，記下這一場已確認篩選", at(a, 0.743, 0.764) and m.get("filter_done") is True, a)
sc, a = act("07_list_filtered", M("07_list_filtered", filter_done=True))
check("篩選後列表 -> 第一個關卡", at(a, 0.15, 0.505), a)
m = M("08_stage_banner", filter_done=True)
sc, a = act("08_stage_banner", m)
check("橫幅（未領取獎勵、還沒讀陷阱）-> 極的詳情", at(a, 0.841, 0.452) and not m.get("lib_ok"), a)
sc, a = act("09_stage_detail", m)
check("關卡詳情「無關卡情報」-> 記成沒有陷阱、按 OK", at(a, 0.5, 0.837) and m["acc"]["lib"]["traps"].get(m["cur"]) == [], a)
sc, a = act("08_stage_banner", m)
check("回到橫幅（陷阱已讀、沒有不能應付的）-> 點極那一列，才允許出擊",
      at(a, 0.35, 0.441) and m.get("lib_ok") is True and m.get("stage") == m["cur"], a)

# ---------- 陷阱檢查與跳過 ----------
m = M("32_banner", filter_done=True)
sc, a = act("32_banner", m)
name = m["cur"]
check("橫幅 32 -> 讀到關卡名稱、先看詳情", name == "綠林的喧噪動物" and at(a, 0.841, 0.452), f"{name} {a}")
sc, a = act("33_detail_traps", m)
check("關卡詳情（有陷阱圖示）-> 點「?」讀名稱", at(a, 0.86, 0.292), a)
sc, a = act("34_trap_legend", m)
check("陷阱詳情 -> 讀到三個名稱＋可能沒列完、按 OK", at(a, 0.5, 0.830)
      and m["acc"]["lib"]["traps"][name][:3] == ["傷害壁", "板塊", "貫通限制"] and len(m["acc"]["lib"]["traps"][name]) == 4, m["acc"].get("lib"))
sc, a = act("35_after_legend", m)
check("陷阱讀完回到關卡詳情 -> OK（不再點「?」）", at(a, 0.5, 0.838), a)
sc, a = act("32_banner", m)
check("有隊伍不能應付的陷阱 -> 跳過（關橫幅），不出擊", at(a, 0.08, 0.22) and name in m["acc"]["lib"]["skipped"] and not m.get("lib_ok"), a)
m2 = M("07_list_filtered", filter_done=True)
m2["acc"]["lib"] = m["acc"]["lib"]          # 跳過紀錄整輪保留（下一場用同一份）
sc, a = act("07_list_filtered", m2)
check("下一場：已跳過 1 關 -> 點第 2 個關卡", at(a, 0.33, 0.505), a)
m3 = M("32_banner", filter_done=True)
m3["acc"]["lib"] = m["acc"]["lib"]
sc, a = act("32_banner", m3)
check("又打開已跳過的關卡 -> 關橫幅", at(a, 0.08, 0.22) and not m3.get("lib_ok"), a)
m = M("32_banner", tgt=TGT(check_traps=False), filter_done=True)
sc, a = act("32_banner", m)
check("關掉陷阱檢查 -> 直接點極", at(a, 0.35, 0.441) and m.get("lib_ok"), a)
m = M("32_banner", tgt=TGT(allow_traps=["傷害壁", "板塊", "貫通限制"]), filter_done=True)
m["acc"]["lib"] = {"traps": {"綠林的喧噪動物": ["傷害壁", "板塊"]}, "skipped": []}
sc, a = act("32_banner", m)
check("陷阱都在隊伍能應付的清單 -> 點極", at(a, 0.35, 0.441) and m.get("lib_ok"), a)

# ---------- 篩選按鈕是開關：先看顏色 ----------
sc, a = act("26_dmgwall", M("26_dmgwall"))
check("傷害壁已選（橘色）、要的是無陷阱 -> 取消傷害壁", a["kind"] == "tap" and "取消「傷害壁」" in a["why"], a)
sc, a = act("26_dmgwall", M("26_dmgwall", tgt=TGT(filter_traps=["傷害壁"])))
check("要的就是傷害壁 -> 不再點它（不會取消）", at(a, 0.743, 0.764), a)
sc, a = act("03_filter_panel", M(""))
check("取不到顏色 -> 停，不亂點", a["kind"] == "stop", a)
it = copy.deepcopy(fx("06_filter_set"))
for i in it:
    if abs(i["x"] - 0.15) < 0.05 and abs(i["y"] - 0.636) < 0.01:
        i["text"] = "★6"
sc, a = act("06_filter_set", M("06_filter_set"), it)
check("稀有度欄不是「全部」（改過文字）-> 停", a["kind"] == "stop" and "稀有度" in a["why"], a)

# ---------- 安全 ----------
m = M("10_after_detail_ok")
sc, a = act("10_after_detail_ok", m)
check("橫幅開著但這一場沒確認過篩選 -> 關橫幅，不出擊", at(a, 0.08, 0.22) and not m.get("lib_ok"), a)
it = [i for i in fx("08_stage_banner") if "未領取" not in i["text"]]
sc, a = act("08_stage_banner", M("08_stage_banner", filter_done=True), it)
check("橫幅沒有「未領取獎勵」（拿掉那行字）-> 停", a["kind"] == "stop", a)
m = M("45_banner_ex_note", filter_done=True)
sc, a = act("45_banner_ex_note", m)
check("橫幅有「0接關進入EX追加關卡」-> 不是危險畫面，名稱取下面那行", sc == "lib_banner" and m["cur"] == "南星崩落", f"{sc} {m.get('cur')}")
sc, a = act("46_extra_chance", M())
check("EXTRA CHANCE -> 放棄", a["kind"] == "tap" and "放棄" in a["why"], a)
ev = os.path.join(HERE, "fixtures", "event_main")
for n in ("06_helper", "07_team"):
    it = json.load(open(os.path.join(ev, n + ".json"), encoding="utf-8"))
    sc, a = act(n, M(), it)
    check(f"{n}：沒在橫幅確認過未領取獎勵 -> 不選幫手、不出擊", sc in ("helper", "team") and a["kind"] == "stop", f"{sc} {a}")
    sc, a = act(n, M(lib_ok=True), it)
    check(f"{n}：橫幅確認過 -> 照常前進", a["kind"] == "tap", f"{sc} {a}")
it = json.load(open(os.path.join(ev, "07_team.json"), encoding="utf-8"))      # 主手機真實隊伍頁，隊伍名稱「隊伍8」
m = M(tgt=TGT(team="隊伍3"), lib_ok=True)
acts = [L.step(L.classify(it), it, m) for _ in range(3)]
check("書庫：指定隊伍和畫面不一樣 -> 停，不出擊", acts[-1]["kind"] == "stop" and not m.get("sortie"), acts)
sc, a = act("07_team", M(tgt=TGT(team="隊伍8"), lib_ok=True), it)
check("書庫：指定隊伍和畫面一樣 -> 出擊", a["kind"] == "tap" and "出擊" in a["why"], a)

# 2026-12-05 iPhone 8 自動換隊（tools/fixtures/library_jb8/team_wrong：A28 書庫隊伍頁，現在「隊伍2」，要「隊伍3」）
def team_items(name):
    it = json.load(open(os.path.join(HERE, "fixtures", "library_jb8", "team_wrong.vision.json"), encoding="utf-8"))
    for i in it:
        if norm_t(i["text"]) == "隊伍2":
            i["text"] = name
    return it


def norm_t(t):
    return E.norm(t)


def _m8(team):
    m = M(tgt=TGT(team=team), lib_ok=True)
    m["acc"]["lib_layout"] = PROFILES["iphone8"]["library"]
    return m


w2, w3, w5 = team_items("隊伍2"), team_items("隊伍3"), team_items("隊伍5")
check("iPhone 8 隊伍頁讀得到「隊伍2」", E.team_name(w2) == "隊伍2" and L.classify(w2) == "team", E.team_name(w2))
m = _m8("隊伍3")
a1 = L.step("team", w2, m)
a2 = L.step("team", w2, m)
check("iPhone 8 換隊：第一張不符先再看一張", a1["kind"] == "wait", a1)
check("iPhone 8 換隊：確認不符 -> 在角色列往左滑（下一隊，合計HP+0.116）",
      a2["kind"] == "swipe" and a2["from"][0] > a2["to"][0] and abs(a2["from"][1] - 0.512) < 0.01 and a2["from"][1] == a2["to"][1], a2)
a3 = L.step("team", w3, m)
check("iPhone 8 換隊：第一張讀到隊伍3 先再看一張（動畫中途不出擊）", a3["kind"] == "wait" and not m.get("sortie"), a3)
a3 = L.step("team", w3, m)
check("iPhone 8 換隊：連續兩張隊伍3 -> 出擊", a3["kind"] == "tap" and "出擊" in a3["why"] and m.get("sortie"), a3)
m = _m8("隊伍3")
acts = [L.step("team", w2, m) for _ in range(6)]       # 等、滑、等、同方向再滑、等、停（2026-12-07 起號碼沒變可重滑 1 次）
check("iPhone 8 換隊：滑了 2 次還是隊伍2 -> 停，不出擊", acts[-1]["kind"] == "stop" and "換不到" in acts[-1]["why"] and not m.get("sortie")
      and sum(x["kind"] == "swipe" for x in acts) == 2, acts)
m = _m8("隊伍3")
a = [L.step("team", w5, m) for _ in range(2)][-1]
check("iPhone 8 換隊：隊伍5 要隊伍3 -> 往右滑（上一隊）", a["kind"] == "swipe" and a["from"][0] < a["to"][0], a)
m = _m8("隊伍3")
odd = team_items("上次出擊時的隊伍")
acts = [L.step("team", odd, m) for _ in range(3)]
check("iPhone 8 換隊：名稱不是隊伍N -> 不滑、停", acts[-1]["kind"] == "stop" and all(x["kind"] not in ("tap", "swipe") for x in acts), acts)
m = M(tgt=TGT(team="隊伍3"), lib_ok=True)     # 主手機沒量過箭頭：照舊停
acts = [L.step("team", w2, m) for _ in range(3)]
check("主手機（沒量過換隊）隊伍不符 -> 停，不滑", acts[-1]["kind"] == "stop" and all(x["kind"] not in ("tap", "swipe") for x in acts), acts)
m = _m8("隊伍3")
taps = 0
for _ in range(30):                              # 一直讀到隊伍1：往右按，號碼不變就停，不會按超過上限
    x = L.step("team", team_items("隊伍1"), m)
    taps += x["kind"] == "swipe"
    if x["kind"] == "stop":
        break
check("iPhone 8 換隊：號碼不變最多滑 2 次就停", x["kind"] == "stop" and taps == 2, (taps, x))
# 方向反了：隊伍2 滑完變隊伍1 -> 改方向往回滑，經過隊伍2 到隊伍3 才出擊
m = _m8("隊伍3")
seq = []
for nm in ("隊伍2", "隊伍2", "隊伍1", "隊伍1", "隊伍2", "隊伍2", "隊伍3", "隊伍3"):
    seq.append(L.step("team", team_items(nm), m))
sw = [x for x in seq if x["kind"] == "swipe"]
check("iPhone 8 換隊：方向反了會改方向（第 2、3 次往右滑）",
      len(sw) == 3 and sw[0]["from"][0] > sw[0]["to"][0] and all(x["from"][0] < x["to"][0] for x in sw[1:]), seq)
check("iPhone 8 換隊：改方向後換到隊伍3 -> 出擊", seq[-1]["kind"] == "tap" and "出擊" in seq[-1]["why"], seq[-1])
m = _m8("隊伍3")
seq = [L.step("team", team_items(nm), m) for nm in ("隊伍2", "隊伍2", "隊伍1", "隊伍1", "隊伍12", "隊伍12")]
check("iPhone 8 換隊：改過方向還越走越遠 -> 停", seq[-1]["kind"] == "stop" and "越來越遠" in seq[-1]["why"], seq)

# 2026-12-07 21:41 iPhone 8 A28 真實畫面（tools/fixtures/library_jb8/team3_swipe_unchanged＝當時的 stop 截圖，滑後約 4 秒）：
# 現在「隊伍3」，要「隊伍2」，往右滑 1 次後畫面靜止、還是隊伍3（手勢沒被遊戲吃到）。以前滑 1 次號碼沒變就停，整輪 0 場。
# 改成：號碼沒變時同方向再滑 1 次，第 2 次還是沒變才停（每次滑完照舊連看兩張）。
def jb8(name):
    with open(os.path.join(HERE, "fixtures", "library_jb8", name + ".vision.json"), encoding="utf-8") as f:
        return json.load(f)


t3, t2 = jb8("team3_swipe_unchanged"), jb8("team_wrong")       # team_wrong＝12/5 A28 真實的「隊伍2」隊伍頁
check("12/7 A28 隊伍頁（有「紀錄」按鈕）讀得到「隊伍3」", E.team_name(t3) == "隊伍3" and L.classify(t3) == "team", E.team_name(t3))
m = _m8("隊伍2")
seq = [L.step("team", t3, m) for _ in range(6)]
sw = [x for x in seq if x["kind"] == "swipe"]
check("12/7 A28 換隊：滑了號碼沒變 -> 同方向再滑 1 次（往右、同一條線）",
      len(sw) == 2 and all(x["from"][0] < x["to"][0] and abs(x["from"][1] - 0.512) < 0.01 for x in sw)
      and sw[0]["from"] == sw[1]["from"] and sw[0]["to"] == sw[1]["to"], seq)
check("12/7 A28 換隊：每次滑完都先連看兩張（滑、等、滑、等、停）",
      [x["kind"] for x in seq] == ["wait", "swipe", "wait", "swipe", "wait", "stop"], [x["kind"] for x in seq])
check("12/7 A28 換隊：滑 2 次號碼都沒變 -> 停、不出擊",
      seq[-1]["kind"] == "stop" and "換不到" in seq[-1]["why"] and not m.get("sortie"), seq[-1])
check("12/7 A28 換隊：每次滑動都存滑之前那張（診斷手勢有沒有被吃到）",
      all(x.get("keep", "").startswith("team_swipe") for x in sw), sw)
m = _m8("隊伍2")
seq = [L.step("team", it, m) for it in (t3, t3, t3, t3, t2, t2)]
check("12/7 A28 換隊：第 2 次滑成功 -> 連續兩張隊伍2 才出擊",
      [x["kind"] for x in seq] == ["wait", "swipe", "wait", "swipe", "wait", "tap"] and "出擊" in seq[-1]["why"] and m.get("sortie"),
      [(x["kind"], x["why"]) for x in seq])
check("12/7 A28 換隊：換到後判定用的那張也存起來", (seq[-2].get("keep") or "").startswith("team_swipe"), seq[-2])
m = _m8("隊伍2")
seq = [L.step("team", it, m) for it in (t3, t3, t3, t3, t3, t3, t3, t3)]
check("12/7 A28 換隊：同方向重滑只給 1 次，停了不會再滑", sum(x["kind"] == "swipe" for x in seq) == 2
      and seq[5]["kind"] == "stop", [x["kind"] for x in seq])
# 「換到後連續兩張都對才出擊」中間夾了不符的畫面要重算（2026-12-07 審查）。
# 隊伍1 是手動重建：用 team_wrong（真實隊伍2 畫面）把「隊伍2」改字成「隊伍1」（team_items）；隊伍2／隊伍3 是真實畫面。
t1 = team_items("隊伍1")
m = _m8("隊伍2")      # 第 1 次滑其實有生效、畫面晚更新：重滑滑過頭到隊伍1，再往回滑
seq = [L.step("team", it, m) for it in (t3, t3, t3, t3, t2, t1, t1, t2)]
check("換隊：隊伍2 → 隊伍1（滑過頭）→ 往回滑後只看到 1 張隊伍2 -> 不出擊",
      [x["kind"] for x in seq] == ["wait", "swipe", "wait", "swipe", "wait", "wait", "swipe", "wait"] and not m.get("sortie"),
      [(x["kind"], x["why"]) for x in seq])
a = L.step("team", t2, m)
check("換隊：滑過頭往回滑後連續兩張隊伍2 -> 才出擊", a["kind"] == "tap" and "出擊" in a["why"] and m.get("sortie"), a)
m = _m8("隊伍2")      # 換隊動畫閃動：隊伍2 → 隊伍3 → 隊伍2
seq = [L.step("team", it, m) for it in (t3, t3, t2, t3, t2)]
check("換隊：隊伍2 → 隊伍3 → 隊伍2 閃動 -> 第 3 張不出擊", seq[-1]["kind"] == "wait" and not m.get("sortie"),
      [(x["kind"], x["why"]) for x in seq])
a = L.step("team", t2, m)
check("換隊：閃動後連續兩張隊伍2 -> 才出擊", a["kind"] == "tap" and "出擊" in a["why"] and m.get("sortie"), a)

# 2026-12-05 iPhone 8：無陷阱篩選下，關卡情報是一行字（弱點傷害 30 倍）→ 當成沒有陷阱、OK 關掉；沒篩無陷阱就照舊停
d8 = json.load(open(os.path.join(HERE, "fixtures", "library_jb8", "detail_info_no_trap.vision.json"), encoding="utf-8"))
check("iPhone 8 關卡詳情（只有文字）認得出", L.classify(d8) == "lib_detail", L.classify(d8))
check("iPhone 8 關卡詳情：讀到關卡情報文字", L.info_text(d8) == "井上源三郎弱點傷害30倍", L.info_text(d8))
m = _m8("")
m["acc"]["dev"] = "iphone8"
m.update(cur="成功之源、努力與一時間暇", filter_done=True)
a = L.step("lib_detail", d8, m)
check("iPhone 8 無陷阱篩選 + 只有文字 -> OK 關掉、記成沒有陷阱",
      a["kind"] == "tap" and "OK" in a["why"] and L._lib(m)["traps"].get("成功之源、努力與一時間暇") == [], a)
m = _m8("")
m["acc"]["dev"] = "iphone8"
m.update(cur="成功之源、努力與一時間暇")
a = L.step("lib_detail", d8, m)
check("iPhone 8 沒確認過篩選 + 只有文字 -> 照舊停", a["kind"] == "stop", a)
m = _m8("")
m["acc"]["dev"] = "iphone8"
m["acc"]["target"]["filter_traps"] = ["無陷阱", "傷害壁"]
m.update(cur="成功之源、努力與一時間暇", filter_done=True)
a = L.step("lib_detail", d8, m)
check("iPhone 8 篩選不只無陷阱 + 只有文字 -> 照舊停", a["kind"] == "stop", a)
check("主手機有陷阱的關卡詳情：關卡情報沒有字", L.info_text(fx("33_detail_traps")) == "", L.info_text(fx("33_detail_traps")))
it = copy.deepcopy(fx("07_list_filtered"))
for i in it:
    if "pt" in i["text"]:
        i["text"] = "5/360pt"
sc, a = act("07_list_filtered", M("07_list_filtered", filter_done=True), it)
check("點數剩 5（改過文字）-> 掃蕩結束，不點", a["kind"] == "no_new", a)
it = [i for i in fx("07_list_filtered") if not (i["text"].strip() == "極" and i["x"] < 0.15)]
sc, a = act("07_list_filtered", M("07_list_filtered", filter_done=True), it)
check("篩選後沒有「極」的標頭（拿掉那個字）-> 掃蕩結束", a["kind"] == "no_new", a)
sc, a = act("07_list_filtered", M("07_list_filtered", tgt=TGT(difficulty="究極"), filter_done=True))
check("沒錄過的難度 -> 不操作手機", a["kind"] == "stop", a)
sc, a = act("03_filter_panel", M("03_filter_panel", tgt=TGT(filter_traps=["無陷阱", "傷害壁"])))
check("無陷阱和其他陷阱同時選 -> 不操作手機", a["kind"] == "stop", a)
sc, a = act("07_list_filtered", M("07_list_filtered", filter_done=True, cleared=True))
check("過關後回到書庫列表 -> 這一場結束", a["kind"] == "done", a)
sc, a = act("07_list_filtered", M("07_list_filtered", filter_done=True, defeated=True))
check("打輸撤退後回到書庫列表 -> 記打輸", a["kind"] == "lost", a)

# 連續三張真實的靜止列表（30／31／39，文字每張都不一樣）：要能判成停穩並點下去，不能一直等
m = M("30_list_dmg_block", filter_done=True)
seq = [L.step(L.classify(fx(n)), fx(n), m) for n in ("30_list_dmg_block", "31_banner", "39_back", "30_list_dmg_block")]
check("連續畫面文字會跳 -> 第二張就算停穩、點第一個關卡", seq[0]["kind"] == "wait" and at(seq[1], 0.15, 0.505), [x["kind"] for x in seq])
it = fx("08_stage_banner")
it = [i for i in it if not (i["text"].startswith("詳情") and i["y"] > 0.5)]
sc, a = act("08_stage_banner", M("08_stage_banner", filter_done=True), it)
check("橫幅的「詳情」少讀（拿掉兩個）被當成列表 -> 不點圖示位置", a["kind"] in ("wait", "stop"), f"{sc} {a}")
m = M("32_banner", filter_done=True)
m["acc"]["lib"] = {"traps": {"綠林的喧噪動勿": []}, "skipped": []}
sc, a = act("32_banner", m)
check("關卡名稱和記過的只差一個字 -> 當同一關，不重讀陷阱", m["cur"] == "綠林的喧噪動勿" and at(a, 0.35, 0.441), f"{m.get('cur')} {a}")
sc, a = act("07_list_filtered", M("07_list_filtered", filter_done=True))
from unittest.mock import patch  # noqa: E402
_W = __import__("web_console")
with patch.object(_W, "farm_running", lambda: False), patch.object(_W, "event_running", lambda: False), \
        patch.object(_W, "stage_ended", lambda *a, **k: False):       # 不受這台 Mac 正在跑的腳本影響
    _wp = _W.battle_plan({"stage": "event:lib_sweep", "device": "ipad", "runs": 1})
    check("伺服器接受 iPad 跑書庫（2026-12-08 量過位置）", _wp[0] is not None and _wp[0]["args"][:2] == ["--device", "ipad"], _wp)
    _wp = _W.battle_plan({"stage": "event:lib_warp", "device": "ipad", "runs": 2})
    check("伺服器：lib_warp 可以排給 iPad、不帶帳號", _wp[0] is not None and _wp[0]["args"] == ["--device", "ipad", "--plan", "lib_warp:2"], _wp)
    check("伺服器照舊擋不認得的裝置", _W.battle_plan({"stage": "event:lib_sweep", "device": "pixel9", "runs": 1})[0] is None)

# 只有 1 個陷阱的陷阱詳情（2026-11-29 21:50 主手機真實畫面，OK 在 y 0.67；原本沒認出來、誤判「都領完了」）
m = M("50_legend_one_trap", filter_done=True, cur="欺瞞的閃光與老魔導師")
sc, a = act("50_legend_one_trap", m)
check("1 個陷阱的陷阱詳情 -> 讀到傷害壁、按 OK", sc == "lib_legend" and at(a, 0.5, 0.671) and m["acc"]["lib"]["traps"]["欺瞞的閃光與老魔導師"] == ["傷害壁"], f"{sc} {a} {m['acc'].get('lib')}")
it = [i for i in fx("07_list_filtered") if not (i["text"].strip() == "極" and i["x"] < 0.15) and "搜尋" not in i["text"] and i["text"].strip() != "關閉"]
sc, a = act("07_list_filtered", M("07_list_filtered", filter_done=True), it)
check("沒有標頭也沒有搜尋列（拿掉字）-> 不下「都領完了」的結論", a["kind"] in ("wait", "stop"), a)
# 手機在別的 App（2026-11-29 21:49 主手機真實畫面：路由器設定）：主手機、iPad 不點
it = json.load(open(os.path.join(ev, "13_other_app.json"), encoding="utf-8"))
m = M(); m["acc"]["no_open_tap"] = True
kinds = {L.step(L.classify(it), it, m)["kind"] for _ in range(6)}
check("別的 App 的畫面（主手機）-> 只等不點", kinds == {"wait"}, kinds)

# 所有書庫畫面：不管狀態如何，都不會出手（shoot），也不會點到底部的商店／轉蛋分頁
for f in sorted(os.listdir(FX)):
    if not f.endswith(".vision.json"):
        continue
    n = f[:-12]
    it = fx(n)
    for kw in ({}, {"filter_done": True}, {"filter_done": True, "lib_ok": True}):
        sc, a = act(n, M(n, **kw), it)
        bad = a["kind"] == "shoot" or (a["kind"] == "tap" and a["y"] > 0.88 and not (a["x"] < 0.2 and a["y"] > 0.93)
                                       and "結算" not in a["why"])
        if bad:
            check(f"{n} {kw} 不該有這個動作", False, f"{sc} {a}")
check("全部書庫畫面重播：沒有出手、沒有點底部其他分頁", True)

# ---------- iPhone 7（2026-12-02 A28 真實畫面 tools/fixtures/library_jb7/，jb_capture 存的遊戲座標文字＋png）----------
J7 = os.path.join(HERE, "fixtures", "library_jb7")


def j7(n):
    with open(os.path.join(J7, n + ".json"), encoding="utf-8") as f:
        return json.load(f)


def rgb7(n):
    im = Image.open(os.path.join(J7, n + ".png")).convert("RGB")
    W, H = im.size

    def f(x, y):       # 和 Device.mean_rgb(x, y, 0.006, 0.004) 一樣取小方塊平均
        px = [im.getpixel((int((x + dx) * W), int((y + dy) * H))) for dx in (-0.006, 0, 0.006) for dy in (-0.004, 0, 0.004)]
        return tuple(sum(c[k] for c in px) / len(px) for k in range(3))
    return f


def M7(n="", **kw):
    m = {"acc": {"target": TGT(), "rgb": rgb7(n) if n else None, "lib_layout": PROFILES["iphone7"]["library"], "dev": "iphone7",
                 "key": "1 羈絆主力/A28 (010160767)"}}
    m.update(kw)
    return m


def act7(n, mem):
    it = j7(n)
    sc = L.classify(it)
    a = L.step(sc, it, mem)
    for _ in range(8):
        if a["kind"] != "wait":
            break
        a = L.step(sc, it, mem)
    return sc, a


LY7 = PROFILES["iphone7"]["library"]
for n, want in (("07_library", "lib_info"), ("08_list", "lib_list"), ("09_filter", "lib_filter"), ("11_diff_menu", "lib_filter"),
                ("13_reward_menu", "lib_filter"), ("15_filtered", "lib_list"), ("16_banner", "lib_banner"), ("17_detail", "lib_detail"),
                ("06_adventure_menu", "quest_grid"), ("19_after_row", "play_type")):
    check(f"iPhone 7 分類 {n} -> {want}", L.classify(j7(n)) == want, L.classify(j7(n)))
sc, a = act7("07_library", M7())
check("iPhone 7 進書庫的「追憶書庫情報」-> 點關閉", at(a, 0.500, 0.796), str(a))
sc, a = act7("08_list", M7())
check("iPhone 7 列表（180pt）還沒確認篩選 -> 打開篩選（屬性）", at(a, *LY7["filter_icon"]), str(a))
sc, a = act7("09_filter", M7("09_filter"))
check("iPhone 7 篩選面板（全都沒選）-> 選「無陷阱」", at(a, *LY7["no_trap"]) and "選「無陷阱」" in a["why"], str(a))
sc, a = act7("10_notrap_on", M7("10_notrap_on"))
check("iPhone 7 無陷阱已是橘色 -> 不再點它，打開難度選單", at(a, *LY7["diff_dd"]), str(a))
sc, a = act7("11_diff_menu", M7("11_diff_menu"))
check("iPhone 7 難度選單 -> 點「極」", at(a, 0.468, 0.568), str(a))
sc, a = act7("12_diff_set", M7("12_diff_set"))
check("iPhone 7 難度是極 -> 打開獎勵選單", at(a, *LY7["reward_dd"]), str(a))
sc, a = act7("13_reward_menu", M7("13_reward_menu"))
check("iPhone 7 獎勵選單 -> 點「獎勵未領取」", at(a, 0.785, 0.616), str(a))
m = M7("14_reward_set")
sc, a = act7("14_reward_set", m)
check("iPhone 7 全部設好 -> 按「決定」（照字的位置）", at(a, 0.744, 0.821) and m.get("filter_done"), str(a))
# 用主手機的表看 iPhone 7 的面板：版面對不上 -> 停，不點
mm = M7("10_notrap_on")
mm["acc"]["lib_layout"] = PROFILES["main16pm"]["library"]
sc, a = act7("10_notrap_on", mm)
check("iPhone 7 的面板配主手機的位置表 -> 版面不一樣，停", a["kind"] == "stop" and "版面" in a["why"], str(a))
m = M7(filter_done=True)
sc, a = act7("15_filtered", m)
check("iPhone 7 篩選後列表（35 關）-> 點第 1 個圖示", at(a, LY7["grid_x"][0], 0.496 + LY7["first_dy"]) and m["acc"]["lib"]["left"] == 35, str(a))
m = M7(filter_done=True)
m["acc"]["lib"] = {"traps": {}, "skipped": ["a", "b", "c", "d", "e", "f"]}
sc, a = act7("15_filtered", m)
check("iPhone 7 已跳過 6 關 -> 點第 2 列第 2 個（不會因為只數到 1 個「最高」就結束）",
      at(a, LY7["grid_x"][1], 0.496 + LY7["first_dy"] + LY7["row_dy"]), str(a))
m = M7(filter_done=True)
sc, a = act7("16_banner", m)
check("iPhone 7 橫幅（NEW、還沒讀過陷阱）-> 點極的詳情", at(a, 0.841, 0.496 + LY7["detail_dy"]) and m["cur"] == "您喜歡這樣的熱鬧嗎？", str(a))
sc, a = act7("17_detail", m)
check("iPhone 7 詳情「無關卡情報」-> 記成沒有陷阱、按 OK", at(a, 0.500, 0.868) and m["acc"]["lib"]["traps"].get("您喜歡這樣的熱鬧嗎？") == [], str(a))
sc, a = act7("16_banner", m)
check("iPhone 7 橫幅（沒有陷阱）-> 點「極」那一列", at(a, 0.35, 0.496) and m.get("lib_ok"), str(a))
it = [i for i in j7("16_banner") if i["text"].strip().upper() != "NEW"]
m = M7(filter_done=True)
a = L.step(L.classify(it), it, m)
check("iPhone 7 橫幅拿掉「NEW」（改過文字）-> 停，不出擊", a["kind"] == "stop" and "NEW" in a["why"], str(a))
m = M7()
sc, a = act7("16_banner", m)
check("iPhone 7 這一場還沒確認篩選的橫幅 -> 按 iPhone 7 的返回箭頭關掉，不出擊", at(a, 0.087, 0.184) and not m.get("lib_ok"), str(a))
it = [i for i in j7("17_detail") if "無關卡情報" not in i["text"]]
m = M7(filter_done=True, cur="某關")
a = L.step(L.classify(it), it, m)
check("iPhone 7 詳情有陷阱（拿掉「無關卡情報」）-> 沒量過「?」，停", a["kind"] == "stop", str(a))
# 15:23 實機：點了詳情後下一張還是橫幅（視窗打開中）-> 等，不能再點（當時又點一次，點到怪物頭像）
m = M7(filter_done=True)
a1 = act7("16_banner", m)[1]
a2 = L.step("lib_banner", j7("16_banner"), m)       # 只看一張（act7 會把 wait 一直重試到停）
a3 = act7("17_detail", m)[1]
a4 = act7("16_banner", m)[1]
check("iPhone 7 點了詳情、下一張還是橫幅 -> 等，不再點", at(a1, 0.841, 0.511) and a2["kind"] == "wait", f"{a1} {a2}")
check("iPhone 7 等詳情頁時不改目前的關卡名稱", m.get("cur") == "您喜歡這樣的熱鬧嗎？" and "您喜歡這樣的熱鬧嗎？" in m["acc"]["lib"]["traps"], str(m.get("cur")))
check("iPhone 7 詳情頁出現後 -> 按 OK、回橫幅點極", at(a3, 0.500, 0.868) and at(a4, 0.35, 0.496), f"{a3} {a4}")
m = M7(filter_done=True)
act7("16_banner", m)
acts = [L.step("lib_banner", j7("16_banner"), m) for _ in range(6)]
check("iPhone 7 點了詳情一直沒打開 -> 等 5 張後停", all(x["kind"] == "wait" for x in acts[:5]) and acts[5]["kind"] == "stop", str(acts[-1]))
it = j7("22_detail_monster_popup")
check("iPhone 7 「可以攻略此關卡的怪物」說明框（真實畫面）-> 不出擊（停或關掉）",
      L.step(L.classify(it), it, M7(filter_done=True, cur="某關"))["kind"] in ("stop", "tap", "wait")
      and L.step(L.classify(it), it, M7(filter_done=True, cur="某關")).get("y", 0) < 0.88, L.classify(it))
# 15:46 實機：稀有度欄讀成「全部*」-> 當成全部，照常往下；改成「★5」（改過文字）-> 停
m = M7("23_filter_star")
a1 = act7("23_filter_star", m)[1]
check("iPhone 7 稀有度讀成「全部*」（真實畫面）-> 不停", a1["kind"] == "tap", str(a1))
it = [dict(i, text="★5") if abs(i["y"] - LY7["rarity"][1]) < 0.012 and abs(i["x"] - LY7["rarity"][0]) < 0.1 else i for i in j7("09_filter")]
a2 = L.step(L.classify(it), it, M7("09_filter"))
check("iPhone 7 稀有度是「★5」（改過文字）-> 停", a2["kind"] == "stop" and "稀有度" in a2["why"], str(a2))
# 15:11 實機停下的畫面：「極」被閃光蓋住讀不到 -> 先等，不馬上停；等太多張才停；下一張讀到就照常點
m = M7(filter_done=True)
it = j7("21_banner_sparkle")
acts = [L.step(L.classify(it), it, m) for _ in range(5)]
check("iPhone 7 「極」被閃光蓋住（真實畫面）-> 先等幾張", all(x["kind"] == "wait" for x in acts), str(acts[-1]))
check("iPhone 7 「極」一直讀不到 -> 第 6 張停", L.step(L.classify(it), it, m)["kind"] == "stop")
m = M7(filter_done=True)
a1 = L.step(L.classify(it), it, m)
a2 = act7("16_banner", m)[1]
check("iPhone 7 閃光過後讀到「極」-> 照常往下（讀陷阱）", a1["kind"] == "wait" and at(a2, 0.841, 0.496 + LY7["detail_dy"]), str(a2))
# 23:54 實機停下的畫面：連線錯誤按 OK 回到橫幅，OCR 把「NEW」讀成「NEW.」-> 還是認得是沒打過的關（往下讀陷阱），不停
a = act7("24_banner_new_dot", M7(filter_done=True))[1]
check("iPhone 7 「NEW.」（OCR 多一個點）-> 照常往下", a["kind"] == "tap" and at(a, 0.841, 0.496 + LY7["detail_dy"]), str(a))
it = [dict(i, text="NEW") if i["text"] == "NEW." else i for i in j7("24_banner_new_dot")]
it = [i for i in it if not (i["text"] == "NEW" and i["y"] > 0.44)]
check("iPhone 7 這一列上面真的沒有 NEW -> 還是停", L.step(L.classify(it), it, M7(filter_done=True))["kind"] == "stop")
# 23:54 實機：點「單人」後的暗掉過場被認成 menu_other，整場累計到 8 張就點了主選單分頁（審查第三十輪）
import time as _t  # noqa: E402
import training_screens as T  # noqa: E402
it = j7("25_loading_menu_other")
check("iPhone 7 點單人後的暗掉過場 -> 認成其他選單頁", L.classify(it) == "menu_other", L.classify(it))
m = M7(filter_done=True, lib_ok=True, menu_other_n=7)
T.note_forward("選擇遊玩類型：單人", m)
check("剛按單人 8 秒內，就算前面累計 7 張也只等，不回主選單", L.step("menu_other", it, m)["kind"] == "wait")
m = M7(menu_other_n=7, fwd_t=_t.time() - 9)
check("過了 8 秒、連續第 8 張才回主選單", L.step("menu_other", it, m)["kind"] == "tap")
T.note_forward("書庫列表：點第 1 個關卡", m := M7())
check("不是前進按鈕不記時間", "fwd_t" not in m)
m = M7(filter_done=True, lib_ok=True)
L.step("home", j7("00_now") if os.path.exists(os.path.join(J7, "00_now.json")) else [], m)
check("退回主選單 -> 篩選和橫幅確認都要重來", "filter_done" not in m and "lib_ok" not in m, m)
for n in sorted(f[:-5] for f in os.listdir(J7) if f.endswith(".json")):
    for kw in ({}, {"filter_done": True}, {"filter_done": True, "lib_ok": True}):
        it = j7(n)
        sc = L.classify(it)
        a = L.step(sc, it, M7(n, **kw))
        if a["kind"] == "shoot" or (a["kind"] == "tap" and a["y"] > 0.88 and not (a["x"] < 0.2 and a["y"] > 0.93)):
            check(f"iPhone 7 {n} {kw} 不該有這個動作", False, f"{sc} {a}")
check("iPhone 7 全部書庫畫面重播：沒有出手、沒有點底部其他分頁", True)

# 2026-12-05 22:49 A28 書庫點數用完：「書庫點數不足」視窗蓋住列表（有任選鈴按鈕），以前讀不到點數 6 次才停
_np = json.load(open(os.path.join(HERE, "fixtures", "library_jb8", "no_points_popup.vision.json"), encoding="utf-8"))
check("書庫點數不足視窗：認成 lib_no_points", L.classify(_np) == "lib_no_points", L.classify(_np))
_r = L.step("lib_no_points", _np, _m8(""))
check("書庫點數不足：正常結束（no_new），什麼都不點", _r.get("kind") == "no_new", _r)

# 2026-12-06 重打模式（nav.reward = "any"，使用者同意 A28 重打已過關收反射資料）：獎勵篩「全部」、不要求未領取、每關一輪只打一次
def M7r(n="", **kw):
    m = M7(n, **kw)
    m["acc"]["target"] = TGT(reward_any=True)
    return m


sc, a = act7("13_reward_menu", M7r("13_reward_menu"))
check("重打模式：獎勵選單 -> 點「全部」（不是獎勵未領取）", at(a, 0.784, 0.569) and "全部" in a["why"], str(a))
sc, a = act7("14_reward_set", M7r("14_reward_set"))
check("重打模式：獎勵欄是「獎勵未領取」-> 打開獎勵選單改回全部", at(a, *LY7["reward_dd"]), str(a))
m = M7r("12_diff_set")
sc, a = act7("12_diff_set", m)
check("重打模式：難度極、獎勵全部 -> 按「決定」", at(a, 0.744, 0.821) and m.get("filter_done") and "獎勵全部" in a["why"], str(a))
sc, a = act7("12_diff_set", M7("12_diff_set"))
check("一般模式：獎勵欄是「全部」-> 還是要打開獎勵選單（不會直接決定）", at(a, *LY7["reward_dd"]), str(a))
it = [i for i in j7("16_banner") if i["text"].strip().upper() != "NEW"]
m = M7r(filter_done=True)
m["acc"]["lib"] = {"traps": {"您喜歡這樣的熱鬧嗎？": []}, "skipped": []}
a = L.step(L.classify(it), it, m)
check("重打模式：橫幅沒有 NEW／未領取（改過文字）-> 照樣點「極」那一列", at(a, 0.35, 0.496) and m.get("lib_ok") and "重打" in a["why"], str(a))
a = L.step(L.classify(it), it, m)
check("重打模式：點了「極」後下一張還是橫幅 -> 不會當成已跳過而關掉", "已跳過" not in a["why"] and not at(a, 0.087, 0.184), str(a))
m = M(tgt=TGT(team="隊伍8", reward_any=True), lib_ok=True, stage="某關")
it = json.load(open(os.path.join(ev, "07_team.json"), encoding="utf-8"))
a1 = L.step(L.classify(it), it, m)
a2 = L.step(L.classify(it), it, m)
lib = m["acc"]["lib"]
check("重打模式：出擊時把這一關記進跳過清單一次（下一場點下一個圖示）",
      "出擊" in a1["why"] and lib["skipped"] == ["某關"] and lib["replayed"] == ["某關"], f"{a1} {lib}")
m = M(tgt=TGT(team="隊伍8"), lib_ok=True, stage="某關")
L.step(L.classify(it), it, m)
check("一般模式：出擊不記跳過清單", not (m["acc"].get("lib") or {}).get("skipped"), m["acc"].get("lib"))
m = M7r(filter_done=True)
m["acc"]["lib"] = {"traps": {}, "skipped": ["a"], "replayed": ["a"]}
sc, a = act7("15_filtered", m)
check("重打模式：打過 1 關 -> 列表點第 2 個圖示", at(a, LY7["grid_x"][1], 0.496 + LY7["first_dy"]), str(a))

m = M7r(filter_done=True)
m["acc"]["lib"] = {"traps": {"您喜歡這樣的熱鬧嗎？": []}, "skipped": ["您喜歡這樣的熱鬧嗎？2"], "replayed": ["您喜歡這樣的熱鬧嗎？2"]}
it = [i for i in j7("16_banner") if i["text"].strip().upper() != "NEW"]
a = L.step(L.classify(it), it, m)
check("重打模式：打過的關名稱只差一個字 -> 不當成同一關（照樣點「極」）", at(a, 0.35, 0.496) and m["cur"] == "您喜歡這樣的熱鬧嗎？", str(a))

# ---------- 紅線 2（2026-12-08 改）：體力不夠用帳上已有的體力罐，所有裝置含 iPad；指揮艙「體力罐」關＝停 ----------
# 真實畫面：tools/fixtures/bond/ipad_stamina.vision.json（2026-11-05 iPad 體力回復視窗，截圖座標 → 套 iPad rect 換成遊戲座標）
# iPhone 版面：tools/fixtures/stamina_1208/iphone_stamina.rebuilt.json（手動重建（AGENTS §2）：同一張真圖的遊戲座標）
import farm_event as FE  # noqa: E402
from bond_devices import GAME_RECTS  # noqa: E402
import tempfile  # noqa: E402
FE.STOPFILE, FE.PAUSEFILE = (os.path.join(tempfile.mkdtemp(), "event.stop"), os.path.join(tempfile.mkdtemp(), "event.pause"))   # play_plan 開頭會刪／讀停止檔：不碰正式的 event.stop
_sx0, _sy0, _sx1, _sy1 = GAME_RECTS["ipad"]
_st = [dict(i, x=(i["x"] - _sx0) / (_sx1 - _sx0), y=(i["y"] - _sy0) / (_sy1 - _sy0))
       for i in json.load(open(os.path.join(HERE, "fixtures", "bond", "ipad_stamina.vision.json"), encoding="utf-8")) if _sx0 <= i["x"] <= _sx1]
_st_ip = json.load(open(os.path.join(HERE, "fixtures", "stamina_1208", "iphone_stamina.rebuilt.json"), encoding="utf-8"))["items"]
_ev = dict(id="roa", name="活動", difficulty="究極", source="event", list_kw=("x",), title_kw="x")
for _src, _scr, _tg in (("書庫", L, TGT()), ("活動", E, _ev)):
    for _dev, _it, _what in (("ipad", _st, "真圖"), ("iphone8", _st_ip, "手動重建"), ("iphone7", _st_ip, "手動重建"), ("iphonexs", _st_ip, "手動重建"), ("main16pm", _st_ip, "手動重建")):
        _lay = PROFILES[_dev].get("library")
        _sc = _scr.classify(_it)
        _a = _scr.step(_sc, _it, {"acc": {"target": dict(_tg, stamina_cans=True), "dev": _dev, "lib_layout": _lay}})
        check(f"{_dev} {_src}體力不夠（{_what}，體力罐開著）-> 點體力罐", _sc == "stamina" and _a["kind"] == "tap" and "體力罐" in _a["why"]
              and abs(_a["x"] - 0.515) < 0.02 and abs(_a["y"] - 0.731) < 0.02, f"{_sc} {_a}")
        _a = _scr.step(_sc, _it, {"acc": {"target": dict(_tg, stamina_cans=False), "dev": _dev, "lib_layout": _lay}})
        check(f"{_dev} {_src}體力不夠，指揮艙體力罐關著 -> 停，不點", _a["kind"] == "stop" and "體力罐" in _a["why"], f"{_sc} {_a}")
check("farm_event 不再對 iPad 強制關體力罐（沒有 NO_CAN_DEVICES／device_target）",
      not hasattr(FE, "NO_CAN_DEVICES") and not hasattr(FE, "device_target"))


# 走真正入口 farm_event.play_plan（每場重讀關卡檔、組 mem_acc 的那段），攔下傳給 play_stage 的 target：
# iPad／iPhone 拿到的 stamina_cans 都等於指揮艙開關（config.json 的 allow_stamina_cans；這裡把讀 config 換成假值，不碰真檔）
class _PlanDev:
    def __init__(self, name):
        self.name, self.pixel = name, None

    def mean_rgb(self, *a):
        return (0, 0, 0)


_seen = []


def _fake_play_stage(dev, mem_acc, my_name, screens=None, **kw):
    _seen.append((dev.name, mem_acc["target"].get("id"), mem_acc["target"].get("stamina_cans")))
    return "no_new" if screens is L else "done"


_saved = (FE.F.play_stage, FE.log, FE.write_status, FE.mark, E._config)
_cfg_real = E._config
FE.F.play_stage, FE.log, FE.write_status, FE.mark = _fake_play_stage, (lambda *a, **k: None), (lambda **k: None), (lambda *a, **k: None)
try:
    for _on in (True, False):
        E._config = lambda _on=_on: dict(_cfg_real(), allow_stamina_cans=_on)
        for _dname in ("ipad", "iphone8", "main16pm"):
            _seen.clear()
            FE.play_plan(_PlanDev(_dname), [("lib_warp", 1), ("lib_sweep", 1), ("roa", 1)], "test:stamina", "")
            check(f"farm_event.play_plan 真入口：{_dname} 書庫 lib_warp／lib_sweep、活動 roa 的 stamina_cans 都 = 開關（{_on}）",
                  _seen == [(_dname, "lib_warp", _on), (_dname, "lib_sweep", _on), (_dname, "roa", _on)], _seen)
    # 帳號限制走真入口：不符合就停、完全沒進戰鬥迴圈（lib_notrap＝重打＋隊伍3；lib_dw 改成有隊伍）
    E._config = lambda: dict(_cfg_real(), library_filter_traps=["無陷阱"])
    _ls = E.load_stage
    for _dname, _sid, _key, _ok in (("iphone8", "lib_notrap", A28_, True), ("iphonexs", "lib_notrap", A28_, True), ("iphonexs", "lib_dw", A28_, True),
                                    ("iphone8", "lib_dw", OTHERS[0], True), ("iphone8", "lib_notrap", OTHERS[0], False), ("iphonexs", "lib_notrap", OTHERS[0], False),
                                    ("main16pm", "lib_notrap", "device:main16pm", False), ("ipad", "lib_notrap", "device:ipad", False),
                                    ("iphonexs", "lib_dw", OTHERS[1], False), ("iphonexs", "lib_dw", "device:iphonexs", False)):
        E.load_stage = lambda s, _ls=_ls: dict(_ls(s), team="隊伍3") if s == "lib_dw" else _ls(s)
        _seen.clear()
        try:
            FE.play_plan(_PlanDev(_dname), [(_sid, 1)], _key, "")
            _r = ""
        except FE.RoundFailed as e:
            _r = str(e)
        finally:
            E.load_stage = _ls
        check(f"play_plan：{_dname} {_sid}（{_key}）-> {'照跑' if _ok else '停、沒開始'}", (_r == "" and len(_seen) == 1) if _ok else ("A28" in _r and not _seen), (_r, _seen))
finally:
    FE.F.play_stage, FE.log, FE.write_status, FE.mark, E._config = _saved


class _GuardDev:
    def __init__(self, name):
        self.name, self.guard_app = name, False


_gd = {n: _GuardDev(n) for n in ("ipad", "main16pm", "iphone8", "iphonexs")}
for _d in _gd.values():
    getattr(FE, "guard_device", lambda d: None)(_d)
check("farm_event：只有 iPad 打開前景 App 檢查（guard_app），其他裝置不變",
      {n: d.guard_app for n, d in _gd.items()} == {"ipad": True, "main16pm": False, "iphone8": False, "iphonexs": False},
      {n: d.guard_app for n, d in _gd.items()})

# ---------- iPad（2026-12-08 真實畫面 tools/fixtures/library_ipad/：OCR 已是遊戲座標；取色走真的 Device.mean_rgb 套 iPad rect）----------
from ms.core.devices import Device  # noqa: E402
JP = os.path.join(HERE, "fixtures", "library_ipad")
LYP = PROFILES["ipad"]["library"]


def jp(n):
    with open(os.path.join(JP, n + ".json"), encoding="utf-8") as f:
        return json.load(f)


def rgbp(n, fake=None):
    """和實機同一段程式：farm_event 的 dev.mean_rgb(x, y, 0.006, 0.004)（截圖套 iPad rect）。
    fake＝{按鈕名稱: 顏色}：手動重建沒錄到的按鈕狀態（只換那個按鈕的取色點，其他照真圖）。"""
    d = Device.__new__(Device)
    d.rect, d.last_png = PROFILES["ipad"]["rect"], os.path.join(JP, n + ".png")
    pts = {k: (x - 0.07, y) for k, (x, y) in L.buttons(LYP).items()}

    def f(x, y):
        for k, c in (fake or {}).items():
            if abs(x - pts[k][0]) < 1e-9 and abs(y - pts[k][1]) < 1e-9:
                return c
        return d.mean_rgb(x, y, 0.006, 0.004)
    return f


WARP = E.load_stage("lib_warp") or {}
ORANGE, BLUE = (214, 102, 3), (60, 96, 122)       # 05_notrap_on 無陷阱亮橘、04_filter 未選的真實取色


def MP(n="", tgt=None, fake=None, **kw):
    m = {"acc": {"target": dict(tgt or TGT()), "rgb": rgbp(n, fake) if n else None, "lib_layout": LYP, "dev": "ipad", "key": A28_}}
    m.update(kw)
    return m


def actp(n, mem, items=None):
    it = items if items is not None else jp(n)
    sc = L.classify(it)
    a = L.step(sc, it, mem)
    for _ in range(8):
        if a["kind"] != "wait":
            break
        a = L.step(sc, it, mem)
    return sc, a


check("lib_warp.json：只篩「傳送」、不讀陷阱、只打獎勵未領取、不換隊、smart、設定合格；體力罐跟指揮艙開關（iPad 也一樣）",
      WARP.get("filter_traps") == ["傳送"] and WARP.get("check_traps") is False and WARP.get("reward_any") is False
      and WARP.get("team") == "" and WARP.get("aim") == "smart" and WARP.get("difficulty") == "極" and WARP.get("source") == "library_sweep"
      and list(WARP.get("allow_traps") or []) == list(L.TRAP_NAMES) and WARP.get("stamina_cans") is (E._config().get("allow_stamina_cans") is not False) and L.validate(WARP) == "", WARP)
for n, want in (("00_home", "home"), ("01_quest_grid", "quest_grid"), ("02_library", "lib_list"), ("04_filter", "lib_filter"),
                ("05_notrap_on", "lib_filter"), ("06_diff_menu", "lib_filter"), ("07_diff_set", "lib_filter"),
                ("08_reward_menu", "lib_filter"), ("09_reward_set", "lib_filter"), ("10_filtered", "lib_list"), ("11_banner", "lib_banner"),
                ("12_detail", "lib_detail"), ("13_back_banner", "lib_banner"), ("15_back", "lib_banner"), ("16_after_back", "lib_banner")):
    check(f"iPad 分類 {n} -> {want}", L.classify(jp(n)) == want, L.classify(jp(n)))
# 位置表和真實畫面的字對得上（表上的值就是從這幾張量的）
_t = {i["text"]: (i["x"], i["y"]) for i in jp("04_filter")}
_full = [(i["x"], i["y"]) for i in jp("04_filter") if i["text"] == "全部"]
check("iPad 位置表：無陷阱／決定／傳送 和 04_filter 的字心差 ≤0.005，稀有度／難度／獎勵／運MAX 四欄各有一個「全部」在 ≤0.005 內",
      all(abs(_t[w][0] - LYP[k][0]) <= 0.005 and abs(_t[w][1] - LYP[k][1]) <= 0.005 for w, k in (("無陷阱", "no_trap"), ("決定", "decide")))
      and abs(_t["傳送"][0] - LYP["traps"]["傳送"][0]) <= 0.005 and abs(_t["傳送"][1] - LYP["traps"]["傳送"][1]) <= 0.005
      and all(sum(abs(x - LYP[k][0]) <= 0.005 and abs(y - LYP[k][1]) <= 0.005 for x, y in _full) == 1
              for k in ("rarity", "diff_dd", "reward_dd", "luck")), (_t, _full))
_c = {k: rgbp("04_filter")(x - 0.07, y) for k, (x, y) in L.buttons(LYP).items()}
check("iPad 04_filter 全部未選：10 個按鈕取色都是藍灰（不是橘、看得準）",
      all(L.is_orange(rgbp("04_filter"), x, y) is False and L.color_sure(_c[k]) for k, (x, y) in L.buttons(LYP).items()), _c)
check("iPad 05_notrap_on：無陷阱取色是橘", L.is_orange(rgbp("05_notrap_on"), *LYP["no_trap"]) is True)

# 正常流程（預設「無陷阱」，照 taps.log 當時實際點的位置）
sc, a = actp("00_home", MP())
check("iPad 主選單 -> 冒險", at(a, 0.502, 0.785), a)
sc, a = actp("01_quest_grid", MP())
check("iPad 冒險分類 -> 追憶書庫圖示（標籤 y − 0.036）", at(a, 0.376, 0.517), a)
sc, a = actp("02_library", MP("02_library"))
check("iPad 列表（330pt）還沒確認篩選 -> 打開篩選（「屬性」讀成「腦性」，點表上位置）", at(a, *LYP["filter_icon"]), a)
sc, a = actp("04_filter", MP("04_filter"))
check("iPad 篩選面板（全未選）-> 選「無陷阱」", at(a, *LYP["no_trap"]) and "選「無陷阱」" in a["why"], a)
sc, a = actp("05_notrap_on", MP("05_notrap_on"))
check("iPad 無陷阱亮橘（字讀成「無降阱」，位置對）-> 不再點它，打開難度選單", at(a, *LYP["diff_dd"]), a)
sc, a = actp("06_diff_menu", MP("06_diff_menu"))
check("iPad 難度選單（面板變暗、「決定」讀成「決足」）-> 點「極」", at(a, 0.468, 0.556) and "難度選「極」" in a["why"], a)
sc, a = actp("07_diff_set", MP("07_diff_set"))
check("iPad 難度是極 -> 打開獎勵選單", at(a, *LYP["reward_dd"]), a)
sc, a = actp("08_reward_menu", MP("08_reward_menu"))
check("iPad 獎勵選單（「奖勵末領取」、無陷阱讀成「無海阱」）-> 點獎勵未領取", sc == "lib_filter" and at(a, 0.783, 0.606), f"{sc} {a}")
m = MP("09_reward_set")
sc, a = actp("09_reward_set", m)
check("iPad 四項都對（無陷阱橘、難度極、獎勵「獎勵末領取」、稀有度／運MAX 全部）-> 決定", at(a, 0.743, 0.816) and m.get("filter_done"), a)
m = MP(filter_done=True)
sc, a = actp("10_filtered", m)
check("iPad 篩選後列表（極 35 關）-> 點第 1 個圖示", at(a, 0.131, 0.563) and m["acc"]["lib"]["left"] == 35, a)
m = MP(filter_done=True)
m["acc"]["lib"] = {"traps": {}, "skipped": ["a", "b", "c", "d", "e", "f"]}
sc, a = actp("10_filtered", m)
check("iPad 已跳過 6 關 -> 第 2 列第 2 個", at(a, LYP["grid_x"][1], 0.478 + LYP["first_dy"] + LYP["row_dy"]), a)
m = MP(filter_done=True)
sc, a = actp("11_banner", m)
check("iPad 橫幅（「未領取獎動」、還沒讀陷阱）-> 點極的詳情", at(a, 0.841, 0.494) and m["cur"] == "您喜歡遠樣的熱鬧嗎？" and not m.get("lib_ok"), a)
sc, a = actp("12_detail", m)
check("iPad 詳情「無關卡情報」-> 記成沒有陷阱、按 OK", at(a, 0.502, 0.863) and m["acc"]["lib"]["traps"].get(m["cur"]) == [], a)
sc, a = actp("13_back_banner", m)
check("iPad 回到橫幅 -> 點「極」那一列，才允許出擊", at(a, 0.35, 0.478) and m.get("lib_ok") and m.get("stage") == m["cur"], a)
for n in ("14_play_type", "14b_play_type"):
    it = jp(n)
    check(f"iPad {n}：標題讀成「邋擇遊玩類型」-> 分類是 menu_other（共用分類不放寬）", L.classify(it) == "menu_other", L.classify(it))
    m = MP(filter_done=True, lib_ok=True)
    a = L.step(L.classify(it), it, m)
    check(f"iPad {n}：剛在橫幅點了極 -> 當成選擇遊玩類型，點「單人」", at(a, 0.272, 0.572) and a["why"] == "選擇遊玩類型：單人", a)
    T.note_forward(a["why"], m)
    check(f"iPad {n}：點單人有記前進時間（過場先等）", "fwd_t" in m, m)
    check(f"iPad {n} 之後的暗掉過場（iPhone 7 真實畫面 25）-> 只等", L.step("menu_other", j7("25_loading_menu_other"), m)["kind"] == "wait")
    a = L.step("menu_other", it, MP(filter_done=True))
    check(f"iPad {n}：這一場沒在橫幅點過極 -> 不點單人", not (a["kind"] == "tap" and "單人" in a["why"]), a)
    m = MP(filter_done=True, lib_ok=True)
    m["acc"]["dev"] = "iphone8"
    a = L.step("menu_other", it, m)
    check(f"iPad {n} 的字給 iPhone 8（不放寬）-> 不點單人", not (a["kind"] == "tap" and "單人" in a["why"]), a)
m = MP()
sc, a = actp("15_back", m)
check("iPad 這一場還沒確認篩選的橫幅 -> 按 iPad 的返回箭頭關掉（15_back 實測有效的位置）", at(a, *LYP["back"]) and not m.get("lib_ok"), a)

# lib_warp（實際載入的關卡檔 + iPad 不用體力罐）：篩選要選「傳送」、取消「無陷阱」
sc, a = actp("04_filter", MP("04_filter", WARP))
check("iPad lib_warp 全未選 -> 先選「傳送」", at(a, *LYP["traps"]["傳送"], tol=0.002) and "選「傳送」" in a["why"], a)
m = MP("09_reward_set", WARP)
sc, a = actp("09_reward_set", m)
check("iPad lib_warp 遊戲記著上次的無陷阱（09 真圖）-> 先選「傳送」，不會直接按決定", at(a, *LYP["traps"]["傳送"], tol=0.002)
      and not m.get("filter_done"), a)
sc, a = actp("09_reward_set", MP("09_reward_set", WARP, fake={"傳送": ORANGE}))
check("手動重建（09 真圖、傳送取色改成真實的橘色）：傳送和無陷阱都亮 -> 取消「無陷阱」", at(a, *LYP["no_trap"]) and "取消「無陷阱」" in a["why"], a)
sc, a = actp("04_filter", MP("04_filter", WARP, fake={"傳送": ORANGE}))
check("手動重建（04 真圖、只有傳送是橘）-> 打開難度選單", at(a, *LYP["diff_dd"]), a)
sc, a = actp("06_diff_menu", MP("06_diff_menu", WARP))
check("iPad lib_warp 難度選單 -> 點「極」", at(a, 0.468, 0.556), a)
sc, a = actp("07_diff_set", MP("07_diff_set", WARP, fake={"傳送": ORANGE, "無陷阱": BLUE}))
check("手動重建（07 真圖、傳送橘無陷阱未選）：難度極 -> 打開獎勵選單", at(a, *LYP["reward_dd"]), a)
sc, a = actp("08_reward_menu", MP("08_reward_menu", WARP))
check("iPad lib_warp 獎勵選單 -> 獎勵未領取", at(a, 0.783, 0.606), a)
m = MP("09_reward_set", WARP, fake={"傳送": ORANGE, "無陷阱": BLUE})
sc, a = actp("09_reward_set", m)
check("手動重建（09 真圖、傳送橘無陷阱未選）：四項都對 -> 決定（陷阱 傳送、難度 極、獎勵未領取）",
      at(a, 0.743, 0.816) and m.get("filter_done") and "陷阱 傳送、難度 極、獎勵獎勵未領取" in a["why"], a)
m = MP(tgt=WARP, filter_done=True)
sc, a = actp("11_banner", m)
check("iPad lib_warp 橫幅（不讀陷阱）-> 直接點「極」那一列", at(a, 0.35, 0.478) and m.get("lib_ok") and m.get("stage"), a)
m = MP(tgt=WARP, filter_done=True, cur="您喜歡遠樣的熱鬧嗎？")
sc, a = actp("12_detail", m)
check("iPad lib_warp 詳情頁 -> 只按 OK（不點「?」）", at(a, 0.502, 0.863) and "OK" in a["why"], a)
it = [i for i in jp("12_detail") if "無關卡情報" not in i["text"]]
a = L.step(L.classify(it), it, MP(tgt=TGT(), filter_done=True, cur="某關"))
check("iPad 要讀陷阱的詳情（拿掉「無關卡情報」，改過文字）-> 沒量過「?」，停", a["kind"] == "stop" and "?" in a["why"], a)

# 安全：面板變暗、錨點／決定只在表上位置放寬、只限 iPad
it = [i for i in jp("06_diff_menu") if L.norm(i["text"]) not in ("超究極", "激究極")]
m = MP("06_diff_menu", WARP)
acts = [L.step(L.classify(it), it, m) for _ in range(7)]
check("iPad 選單關閉中（06 真圖拿掉選項字，改過文字）：面板暗、無陷阱暗橘 -> 先等、等太久停，從頭到尾不點",
      [x["kind"] for x in acts] == ["wait"] * 5 + ["stop"] * 2 and "暗" in acts[0]["why"] and "暗" in acts[5]["why"],
      [(x["kind"], x["why"]) for x in acts])
it = [i for i in jp("08_reward_menu") if "領取" not in i["text"]]
a = L.step(L.classify(it), it, MP("08_reward_menu", WARP))
check("iPad 獎勵選單收起中（08 真圖拿掉選項字，改過文字）-> 面板暗，等、不點", a["kind"] == "wait" and "暗" in a["why"], a)
m = MP("05_notrap_on")
m["acc"]["dev"] = "iphone8"          # 同一張 iPad 面板，裝置不在 OCR_LOOSE
sc, a = actp("05_notrap_on", m)
check("不放寬的裝置：「無降阱」不算無陷阱 -> 停，不點", a["kind"] == "stop" and "無陷阱" in a["why"], a)
it = [dict(i, x=i["x"] + 0.02) if L.norm(i["text"]) == "無降阱" else i for i in jp("05_notrap_on")]
a = actp("05_notrap_on", MP("05_notrap_on"), it)[1]
check("iPad「無降阱」不在表上位置（右移 0.02，改過文字）-> 停，不點", a["kind"] == "stop", a)
it = [dict(i, text="無陷阱") if L.norm(i["text"]) == "無降阱" else i for i in jp("05_notrap_on")]
it = [dict(i, x=i["x"] + 0.02) if L.norm(i["text"]) == "無陷阱" else i for i in it]
a = actp("05_notrap_on", MP("05_notrap_on"), it)[1]
check("iPad 精確的「無陷阱」但位置不對（改過文字）-> 版面不一樣，停", a["kind"] == "stop" and "版面" in a["why"], a)
it = [dict(i, text="決足") if L.norm(i["text"]) == "決定" else i for i in jp("09_reward_set")]
m = MP("09_reward_set")
a = actp("09_reward_set", m, it)[1]
check("iPad「決定」讀成「決足」（09 改過文字；06/08 真實讀法）-> 在表上位置照樣決定", at(a, 0.743, 0.816) and m.get("filter_done"), a)
it2 = [dict(i, y=i["y"] - 0.05) if L.norm(i["text"]) == "決足" else i for i in it]
a = actp("09_reward_set", MP("09_reward_set"), it2)[1]
check("iPad「決足」不在表上位置（上移 0.05，改過文字）-> 不決定", not (a["kind"] == "tap" and "決定" in a["why"]), a)
it = [i for i in jp("04_filter") if "陷阱" not in i["text"] or "關卡" in i["text"]]
a = actp("04_filter", MP("04_filter"), it)[1]
check("iPad 篩選面板讀不到無陷阱（拿掉字）-> 停（認不出版面不點）", a["kind"] == "stop", a)
sc, a = actp("04_filter", MP(""))
check("iPad 取不到顏色 -> 停", a["kind"] == "stop", a)
it = [dict(i, text="★5") if abs(i["y"] - LYP["rarity"][1]) < 0.012 and abs(i["x"] - LYP["rarity"][0]) < 0.1 else i for i in jp("09_reward_set")]
a = L.step(L.classify(it), it, MP("09_reward_set"))
check("iPad 稀有度是「★5」（改過文字）-> 停", a["kind"] == "stop" and "稀有度" in a["why"], a)
it = [i for i in jp("11_banner") if "未領取" not in i["text"]]
a = actp("11_banner", MP(tgt=WARP, filter_done=True), it)[1]
check("iPad 橫幅沒有「未領取獎勵」（拿掉字）-> 停，不出擊", a["kind"] == "stop", a)
# 20_banner_new_stop（2026-12-08 12:10 iPad lib_warp 真實畫面）：極列 y0.478，正上方 NEW 小標讀成「CNEW」（x0.110 y0.448，差 0.030）；
# 橫幅左上另有大「NEW」（y0.324，差 0.154）、上級／中級上方的「NEW.」「NEW」在極列下面。沒有「未領取獎勵」
_nw = lambda i: L.field_word(i).upper()
check("iPad 20_banner_new_stop 是橫幅", L.classify(jp("20_banner_new_stop")) == "lib_banner")
m = MP(tgt=WARP, filter_done=True)
sc, a = actp("20_banner_new_stop", m)
check("iPad 20_banner_new_stop 真圖：極列上方「CNEW」（多讀開頭的 C）-> 認得是沒打過，lib_warp 點「極」那一列",
      at(a, 0.35, 0.478) and m.get("lib_ok") and m.get("stage") == "其劍、猛如烈火", a)
m = MP(filter_done=True)
sc, a = actp("20_banner_new_stop", m)
check("iPad 20_banner_new_stop 真圖（要讀陷阱）-> 點極的詳情、還不允許出擊", at(a, 0.841, 0.478 + LYP["detail_dy"]) and not m.get("lib_ok"), a)
it = [i for i in jp("20_banner_new_stop") if _nw(i) not in ("NEW", "CNEW") or i["y"] > 0.5]
a = actp("20_banner_new_stop", MP(tgt=WARP, filter_done=True), it)[1]
check("iPad 20 拿掉左上 NEW 和 CNEW（只剩上級／中級的 NEW，改過文字）-> 停，不出擊", a["kind"] == "stop" and "NEW" in a["why"], a)
it = [i for i in jp("20_banner_new_stop") if _nw(i) != "CNEW"]
a = actp("20_banner_new_stop", MP(tgt=WARP, filter_done=True), it)[1]
check("iPad 20 只留左上大 NEW（拿掉 CNEW，改過文字）-> 停，不出擊", a["kind"] == "stop" and "NEW" in a["why"], a)
for _y, _w in ((0.5577, "上級上方"), (0.6684, "中級上方"), (0.40, "極列上方太遠")):
    it = [dict(i, y=_y) if _nw(i) == "CNEW" else i for i in jp("20_banner_new_stop")]
    a = actp("20_banner_new_stop", MP(tgt=WARP, filter_done=True), it)[1]
    check(f"iPad 20 把 CNEW 移到 y{_y}（{_w}，改過文字）-> 停，不出擊", a["kind"] == "stop" and "NEW" in a["why"], a)
for _t in ("RENEW", "NEWS", "CCNEW", "NEWC", "新NEW", "1NEW", "ONEW", "ANEW", "XNEW"):     # 只容許開頭多讀的「C」
    it = [dict(i, text=_t) if _nw(i) == "CNEW" else i for i in jp("20_banner_new_stop")]
    a = actp("20_banner_new_stop", MP(tgt=WARP, filter_done=True), it)[1]
    check(f"iPad 20 極列上方那一格改成「{_t}」（改過文字）-> 不當成 NEW，停", a["kind"] == "stop" and "NEW" in a["why"], a)
m = MP(tgt=WARP, filter_done=True)
m["acc"]["dev"] = "iphone8"          # 同一張 iPad 橫幅，裝置不在 OCR_LOOSE
a = actp("20_banner_new_stop", m)[1]
check("不放寬的裝置：「CNEW」不算 NEW -> 停，不出擊", a["kind"] == "stop" and "NEW" in a["why"] and not m.get("lib_ok"), a)
for _t in ("cnew", "C NEW", "CNEW."):         # 大小寫、空白、標點：field_word 去掉非字元、轉大寫後仍是 CNEW
    it = [dict(i, text=_t) if _nw(i) == "CNEW" else i for i in jp("20_banner_new_stop")]
    m = MP(tgt=WARP, filter_done=True)
    a = actp("20_banner_new_stop", m, it)[1]
    check(f"iPad 20 極列上方那一格改成「{_t}」（改過文字）-> 也算 NEW，點極那一列", at(a, 0.35, 0.478) and m.get("lib_ok"), a)
it = [i for i in jp("10_filtered") if not (L.norm(i["text"]) == "極" and i["x"] < 0.15)]
a = actp("10_filtered", MP(tgt=WARP, filter_done=True), it)[1]
check("iPad 篩選後沒有「極」標頭（拿掉字）-> 掃蕩結束不點", a["kind"] == "no_new", a)

# ---------- 2026-12-08 16:36 iPad lib_warp：初次過關獎勵下拉「開→選→開→選」交替 6 輪（tools/fixtures/live_1208_r2 第 1 案）----------
# 開著＝真實畫面 ipad_filter_reward_loop_1637（png＋同一張 png 的 Vision OCR，已換成遊戲座標）：面板變暗、選項「奖助末領取」已是橘色選中。
# 關著：那一場沒存到關著的畫面（只存了最後一張 now.png＝開著）。改用 09_reward_set 真圖（關著、欄位橘色「獎勵未領取」），
# 傳送／無陷阱取色照 lib_warp 換成真實的橘／藍（手動重建），欄位的字改掉（改過文字）模擬「關著時讀不到領取」。
R2 = os.path.join(HERE, "fixtures", "live_1208_r2")
with open(os.path.join(R2, "ipad_filter_reward_loop_1637.json"), encoding="utf-8") as _f:
    OPEN1637 = json.load(_f)
_RW_PT = (LYP["reward_dd"][0] - getattr(L, "FIELD_DX", 0.09), LYP["reward_dd"][1])     # 欄位取色點（欄位左邊留白）


def rgb_file(path, fake=None):
    """任一張 iPad 截圖照實機取色；fake＝{按鈕名稱或 "獎勵欄": 顏色}（手動重建）。"""
    d = Device.__new__(Device)
    d.rect, d.last_png = PROFILES["ipad"]["rect"], path
    pts = dict({k: (x - 0.07, y) for k, (x, y) in L.buttons(LYP).items()}, **{"獎勵欄": _RW_PT})

    def f(x, y):
        for k, c in (fake or {}).items():
            if abs(x - pts[k][0]) < 1e-9 and abs(y - pts[k][1]) < 1e-9:
                return c
        return d.mean_rgb(x, y, 0.006, 0.004)
    return f


_P1637 = os.path.join(R2, "ipad_filter_reward_loop_1637.png")
_W_FAKE = {"傳送": ORANGE, "無陷阱": BLUE}
check("1637 真圖：分類是篩選面板、選項讀成「奖助末領取」、欄位讀成「獎勵末領取」",
      L.classify(OPEN1637) == "lib_filter" and any(i["text"] == "奖助末領取" for i in OPEN1637)
      and L.field_text(OPEN1637, *LYP["reward_dd"]) == "獎勵末領取", L.field_text(OPEN1637, *LYP["reward_dd"]))
_c = rgb_file(_P1637)(*_RW_PT), rgbp("09_reward_set")(*_RW_PT), rgbp("07_diff_set")(*_RW_PT), rgbp("08_reward_menu")(*_RW_PT)
check("獎勵欄取色：1637（開著）／09 是亮橘，07／08（全部）是藍灰；選單開著時欄位本身不會變暗",
      L.is_orange(lambda x, y: _c[0], 0.07, 0) and L.is_orange(lambda x, y: _c[1], 0.07, 0)
      and not L.is_orange(lambda x, y: _c[2], 0.07, 0) and not L.is_orange(lambda x, y: _c[3], 0.07, 0), _c)


def closed09(field=None, base="09_reward_set"):
    """關著的面板（真圖 base），獎勵欄的字換成 field（None＝照真圖、""＝拿掉那一格）。"""
    out = []
    for i in jp(base):
        if abs(i["x"] - LYP["reward_dd"][0]) <= 0.1 and abs(i["y"] - LYP["reward_dd"][1]) <= 0.012 and field is not None:
            if field:
                out.append(dict(i, text=field))
            continue
        out.append(i)
    return out


def replay_reward(closed, tgt=WARP, dev="ipad", fake=None, base="09_reward_set", steps=8, stale=0):
    """模擬遊戲：一開始關著；點「打開獎勵選單」-> 下一張是 1637 開著；點選項 -> 下一張又是關著（同一張）。回 (動作清單, mem)。
    stale＝每次點完先再看幾張「點之前的舊畫面」（防重點擋下、點擊沒送出；這些張的動作不算進清單）。"""
    m = MP(tgt=tgt)
    m["acc"]["dev"] = dev
    rgb_closed, rgb_open = rgb_file(os.path.join(JP, base + ".png"), dict(_W_FAKE, **(fake or {}))), rgb_file(_P1637)
    acts, frame = [], "closed"
    for _ in range(steps):
        it = closed if frame == "closed" else OPEN1637
        m["acc"]["rgb"] = rgb_closed if frame == "closed" else rgb_open
        a = L.step(L.classify(it), it, m)
        acts.append((frame, a))
        if a["kind"] != "tap" or "決定" in a["why"]:
            break
        for _ in range(stale):
            b = L.step(L.classify(it), it, m)
            if b["kind"] != "tap" or b["why"] != a["why"]:
                acts.append((frame + "_舊", b))
                return acts, m
        if "打開初次過關獎勵選單" in a["why"]:
            frame = "open"
        elif "初次過關獎勵選" in a["why"]:
            frame = "closed"
        else:
            break
    return acts, m


def _whys(acts):
    return [(f, a["kind"], a["why"]) for f, a in acts]


def _decided_closed(acts):
    """最後是在「關著」的畫面按決定，而且開著的畫面從來沒按過決定。"""
    return acts[-1][0] == "closed" and acts[-1][1]["kind"] == "tap" and "決定" in acts[-1][1]["why"] \
        and at(acts[-1][1], *LYP["decide"], tol=0.01) and not any(f == "open" and a["kind"] == "tap" and "決定" in a["why"] for f, a in acts)


m = MP(tgt=WARP)
m["acc"]["rgb"] = rgb_file(_P1637)
a = L.step("lib_filter", OPEN1637, m)
check("1637 真圖（下拉開著、已選中）-> 點「獎勵未領取」把選單關掉，不按決定", at(a, 0.783, 0.606) and "決定" not in a["why"], a)
m = MP(tgt=WARP, rw_picked=True, rw_open_n=1)
m["acc"]["rgb"] = rgb_file(_P1637)
a = L.step("lib_filter", OPEN1637, m)
check("1637 真圖、已經記過「選過獎勵」-> 照樣點選項關單（開著絕不按決定）", at(a, 0.783, 0.606), a)
m = MP(tgt=WARP)
m["acc"]["rgb"] = rgb_file(_P1637)
acts = [L.step("lib_filter", OPEN1637, m) for _ in range(4)]
check("1637 真圖連看 4 張同一張開著（點了選項後的舊畫面，防重點沒送出）-> 每張都是點選項、不誤停、不按決定（連點由引擎 tap_guard 擋）",
      all(at(x, 0.783, 0.606) for x in acts) and m.get("rw_pick_n") == 1, [(x["kind"], x["why"]) for x in acts])
# 點選項的上限：中間夾著別的點擊（這裡用拿掉「極」的 09 關著畫面 -> 打開難度選單，改過文字）才算新的一次，第 4 次停
_no_ji = [i for i in closed09() if not (L.norm(i["text"]) == "極" and abs(i["y"] - LYP["diff_dd"][1]) <= 0.015)]
m = MP(tgt=WARP)
_rgb9 = rgb_file(os.path.join(JP, "09_reward_set.png"), _W_FAKE)
acts = []
for k in range(7):
    m["acc"]["rgb"] = rgb_file(_P1637) if k % 2 == 0 else _rgb9
    acts.append(L.step("lib_filter", OPEN1637 if k % 2 == 0 else _no_ji, m))
    if acts[-1]["kind"] != "tap":
        break
check("點選項上限（1637 開著與 09 拿掉「極」交替，改過文字）：選項點 3 次後第 4 次停，從不按決定",
      [x["kind"] for x in acts] == ["tap"] * 6 + ["stop"] and "3 次" in acts[-1]["why"]
      and not any(x["kind"] == "tap" and "決定" in x["why"] for x in acts), [(x["kind"], x["why"]) for x in acts])
it = [i for i in OPEN1637 if "領取" not in i["text"] or i["y"] > 0.63]
m = MP(tgt=WARP)
m["acc"]["rgb"] = rgb_file(_P1637)
acts = [L.step("lib_filter", it, m) for _ in range(7)]
check("1637 真圖拿掉選項字（改過文字）：面板暗 -> 只等、等太久停，從不按決定也不開下拉",
      all(x["kind"] in ("wait", "stop") for x in acts) and acts[-1]["kind"] == "stop", [(x["kind"], x["why"]) for x in acts])

acts, m = replay_reward(closed09(""))
check("回歸（1637 開＋09 關著讀不到欄位字，手動重建＋改過文字）：開一次 -> 選「獎勵未領取」關單 -> 欄位橘色＋選過 -> 決定，不再開",
      [a["why"] for _, a in acts].count("篩選：打開初次過關獎勵選單") == 1 and _decided_closed(acts) and m.get("filter_done"), _whys(acts))
check("按了決定 -> 這一次篩選的「選過獎勵」標記、開單／點選項次數都清掉", not {"rw_picked", "rw_open_n", "rw_pick_n", "rw_last"} & set(m), m)
acts, m = replay_reward(closed09("獎勵末領"))
check("回歸（09 關著欄位讀成「獎勵末領」沒有「取」，改過文字）：開一次、選、決定",
      [a["why"] for _, a in acts].count("篩選：打開初次過關獎勵選單") == 1 and _decided_closed(acts), _whys(acts))
acts, m = replay_reward(closed09("獎勵赤類取"))
check("09 關著欄位讀成「獎勵赤類取」（改過文字；同一欄位像素在重建圖上 Vision 真的這樣讀）：欄位橘色 -> 直接決定，不開下拉",
      len(acts) == 1 and _decided_closed(acts), _whys(acts))
acts, m = replay_reward(closed09("全部"))
_w = _whys(acts)
check("上限（09 關著欄位讀成「全部」＝和目標相反，改過文字）：開 2 次都沒選上 -> 第 3 次要開時停，從不按決定",
      [a["why"] for _, a in acts].count("篩選：打開初次過關獎勵選單") == 2 and acts[-1][1]["kind"] == "stop"
      and "2 次" in acts[-1][1]["why"] and not any(a["kind"] == "tap" and "決定" in a["why"] for _, a in acts), _w)
acts, m = replay_reward(closed09("全部"), stale=2)
check("上限＋舊畫面（每次點完再看 2 張舊畫面，改過文字）：舊畫面不加次數，照樣在第 3 次開時停、從不按決定",
      [a["why"] for _, a in acts].count("篩選：打開初次過關獎勵選單") == 2 and acts[-1][1]["kind"] == "stop" and acts[-1][0] == "closed"
      and "2 次" in acts[-1][1]["why"] and not any(a["kind"] == "tap" and "決定" in a["why"] for _, a in acts), _whys(acts))
acts, m = replay_reward(closed09(""), stale=2)
check("回歸＋舊畫面（09 關著讀不到欄位字，每次點完再看 2 張舊畫面）：開一次、選、決定，不誤停",
      [a["why"] for _, a in acts].count("篩選：打開初次過關獎勵選單") == 1 and _decided_closed(acts), _whys(acts))
acts, m = replay_reward(closed09(""), fake={"獎勵欄": BLUE})
check("上限（09 讀不到欄位字、欄位取色改成藍灰，手動重建）：選過也不算數 -> 開 2 次後停", acts[-1][1]["kind"] == "stop"
      and not any(a["kind"] == "tap" and "決定" in a["why"] for _, a in acts), _whys(acts))
# reward_any（篩「全部」）：同樣不能無限開，也照樣能前進
_ANY = dict(WARP, reward_any=True)
acts, m = replay_reward(closed09(), tgt=_ANY)
check("reward_any 上限（09 真圖欄位是「獎勵未領取」，選「全部」沒生效）-> 選的是「全部」（y≈0.554），開 2 次後停、不決定",
      any(at(a, 0.785, 0.554) and "全部" in a["why"] for _, a in acts) and acts[-1][1]["kind"] == "stop"
      and [a["why"] for _, a in acts].count("篩選：打開初次過關獎勵選單") == 2 and not any(a["kind"] == "tap" and "決定" in a["why"] for _, a in acts), _whys(acts))
acts, m = replay_reward(closed09("", base="07_diff_set"), tgt=_ANY, base="07_diff_set")
check("reward_any（07 真圖欄位藍灰「全部」、拿掉欄位字，改過文字）：開一次選「全部」-> 欄位藍灰＋選過 -> 決定",
      [a["why"] for _, a in acts].count("篩選：打開初次過關獎勵選單") == 1 and _decided_closed(acts), _whys(acts))
acts, m = replay_reward(closed09(base="07_diff_set"), tgt=_ANY, base="07_diff_set")
check("reward_any（07 真圖欄位就是「全部」）-> 直接決定（行為不變）", len(acts) == 1 and _decided_closed(acts), _whys(acts))
# 其他裝置不放寬：同一張 iPad 面板給 iPhone 8（無降阱改回無陷阱才進得到獎勵欄），欄位讀不到字 -> 開下拉，2 次後停，不靠顏色放行
_c9 = [dict(i, text="無陷阱") if L.norm(i["text"]) == "無降阱" else i for i in closed09("")]
acts, m = replay_reward(_c9, dev="iphone8")
check("不放寬的裝置（iPad 面板給 iPhone 8，改過文字）：讀不到欄位字 -> 不靠顏色／標記放行，開 2 次後停",
      acts[0][1]["why"] == "篩選：打開初次過關獎勵選單" and acts[-1][1]["kind"] == "stop" and not any(a["kind"] == "tap" and "決定" in a["why"] for _, a in acts), _whys(acts))
_c9 = [dict(i, text="無陷阱") if L.norm(i["text"]) == "無降阱" else i for i in closed09("獎勵赤類取")]
acts, m = replay_reward(_c9, dev="iphone8", steps=1)
check("不放寬的裝置：「獎勵赤類取」不算獎勵未領取 -> 開下拉（不決定）", acts[0][1]["why"] == "篩選：打開初次過關獎勵選單", _whys(acts))
# 標記的生命週期：退回主選單／冒險分類（重新進篩選）要清掉
for _scr in ("home", "quest_grid"):
    m = MP(tgt=WARP, filter_done=True, rw_picked=True, rw_open_n=2, rw_pick_n=2, rw_last="open")
    L.step(_scr, jp("00_home" if _scr == "home" else "01_quest_grid"), m)
    check(f"退回 {_scr} -> 「選過獎勵」標記和開單次數清掉（比照 filter_done）",
          not {"rw_picked", "rw_open_n", "rw_pick_n", "rw_last"} & set(m) and "filter_done" not in m, m)
# 防重點的舊畫面（2026-12-08 審查）：引擎的 2.5 秒防重點在 step 之後，同一張畫面會連續進 step，次數不能每次都加
for _n, _k, _want in (("12_diff_set", 3, "篩選：打開初次過關獎勵選單"), ("13_reward_menu", 4, "篩選：初次過關獎勵選「獎勵未領取」")):
    m = M7(_n)
    acts = [L.step(L.classify(j7(_n)), j7(_n), m) for _ in range(_k)]
    check(f"iPhone 7 {_n} 真圖連看 {_k} 張（舊畫面）-> 每張都是「{_want}」，不誤停", all(x["kind"] == "tap" and x["why"] == _want for x in acts),
          [(x["kind"], x["why"]) for x in acts])
m = MP("09_reward_set", WARP, fake=_W_FAKE)
_c0 = closed09("")
acts = [L.step("lib_filter", _c0, m) for _ in range(3)]
check("iPad 09 關著讀不到欄位字（改過文字）連看 3 張（舊畫面）-> 每張都是打開獎勵選單，不誤停、開單只算 1 次",
      all(x["why"] == "篩選：打開初次過關獎勵選單" for x in acts) and m.get("rw_open_n") == 1, [(x["kind"], x["why"]) for x in acts])
_tr = os.path.join(HERE, "fixtures", "training", "demo", "ipad")


def _gp(path):
    x0, y0, x1, y1 = PROFILES["ipad"]["rect"]
    return [dict(i, x=(i["x"] - x0) / (x1 - x0), y=(i["y"] - y0) / (y1 - y0))
            for i in json.load(open(path, encoding="utf-8")) if x0 <= i["x"] <= x1]


for f, sc_want in (("121411", "helper"), ("121413", "helper"), ("121417", "team"), ("121653", "team")):
    it = _gp(os.path.join(_tr, f + ".vision.json"))      # iPad 真實的幫手／隊伍頁（2026-11 訓練冒險，不是書庫的關卡）
    sc = L.classify(it)
    a = L.step(sc, it, MP(tgt=WARP))
    check(f"iPad {sc_want} {f}：沒在橫幅確認過 -> 不選幫手、不出擊", sc == sc_want and a["kind"] == "stop", f"{sc} {a}")
it = _gp(os.path.join(_tr, "121417.vision.json"))
m = MP(tgt=WARP, lib_ok=True)
acts = [L.step("team", it, m) for _ in range(2)]
check("iPad 隊伍頁（lib_warp team 空白）-> 不滑隊伍、直接出擊", all(x["kind"] != "swipe" for x in acts) and acts[0]["kind"] == "tap"
      and "出擊" in acts[0]["why"], acts)
m = MP(tgt=dict(WARP, team="隊伍3"), lib_ok=True)
acts = [L.step("team", it, m) for _ in range(3)]
check("iPad 隊伍頁指定了隊伍、iPad 沒有 team_swipe -> 不滑、停", acts[-1]["kind"] == "stop" and all(x["kind"] not in ("swipe", "tap") for x in acts), acts)
it = _gp(os.path.join(HERE, "fixtures", "bond", "20261104-224806", "ipad", "016.vision.json"))
a = L.step(L.classify(it), it, MP(tgt=WARP, filter_done=True, lib_ok=True))
check("iPad 危險畫面（禮物箱全部刪除，真實畫面）-> 停，不點", L.classify(it) == "danger" and a["kind"] == "stop", a)
for n in sorted(f[:-5] for f in os.listdir(JP) if f.endswith(".json")):
    for tg in (TGT(), WARP):
        for kw in ({}, {"filter_done": True}, {"filter_done": True, "lib_ok": True}):
            it = jp(n)
            sc = L.classify(it)
            a = L.step(sc, it, MP(n, tg, **kw))
            if a["kind"] in ("shoot", "swipe") or (a["kind"] == "tap" and a["y"] > 0.88):
                check(f"iPad {n} {tg['filter_traps']} {kw} 不該有這個動作", False, f"{sc} {a}")
check("iPad 全部書庫畫面重播（無陷阱／lib_warp × 3 種狀態）：沒有出手、沒有滑、沒有點底部分頁", True)

# ---------- 書庫／活動流程遇到「出擊中的冒險」：走同一段 training resume_quest（MS_DECLINE_RESUME opt-in） ----------
_TR = os.path.join(HERE, "fixtures", "training")
_rq = json.load(open(os.path.join(_TR, "live1108", "iphone8_resume_quest.vision.json"), encoding="utf-8"))
_rc = json.load(open(os.path.join(_TR, "live1201", "iphone8_resume_confirm.vision.json"), encoding="utf-8"))
_old_dr = os.environ.pop("MS_DECLINE_RESUME", None)
try:
    for _src, _scr, _mk in (("書庫", L, lambda: M()), ("活動", E, lambda: {"acc": {"target": dict(_ev), "dev": "iphone8"}})):
        os.environ.pop("MS_DECLINE_RESUME", None)
        _m = _mk()
        _a = _scr.step(_scr.classify(_rq), _rq, _m)
        check(f"{_src}：沒設 MS_DECLINE_RESUME -> 照舊點「是」接回", _scr.classify(_rq) == "resume_quest" and _a["kind"] == "tap"
              and "（是）" in _a["why"] and _m.get("battled"), str(_a))
        check(f"{_src}：沒設 MS_DECLINE_RESUME -> 第二層確認停", _scr.step(_scr.classify(_rc), _rc, _mk())["kind"] == "stop")
        os.environ["MS_DECLINE_RESUME"] = "true"
        check(f"{_src}：MS_DECLINE_RESUME='true' -> 視為沒開，點「是」", "（是）" in _scr.step("resume_quest", _rq, _mk()).get("why", ""))
        os.environ["MS_DECLINE_RESUME"] = "1"
        _m = _mk()
        _a1 = _scr.step(_scr.classify(_rq), _rq, _m)
        _a2 = _scr.step(_scr.classify(_rc), _rc, _m)
        _a3 = [_scr.step("resume_quest", _rc, _m) for _ in range(L.T.DECLINE_BUSY_WAIT_MAX + 1)]
        check(f"{_src}：MS_DECLINE_RESUME=1 -> 點「否」(0.684, 0.653) 再點「不重開」(0.685, 0.627)，不設 battled",
              _a1["kind"] == "tap" and abs(_a1["x"] - 0.684) < 0.005 and abs(_a1["y"] - 0.653) < 0.005
              and _a2["kind"] == "tap" and abs(_a2["x"] - 0.685) < 0.005 and abs(_a2["y"] - 0.627) < 0.005
              and "MS_DECLINE_RESUME" in _a2["why"] and _m.get("resume_declined") and not _m.get("battled"), f"{_a1} {_a2}")
        check(f"{_src}：MS_DECLINE_RESUME=1 第二次確認框 -> 不點第二下，最後停", all(x["kind"] != "tap" for x in _a3) and _a3[-1]["kind"] == "stop",
              [x["kind"] for x in _a3])
finally:
    if _old_dr is None:
        os.environ.pop("MS_DECLINE_RESUME", None)
    else:
        os.environ["MS_DECLINE_RESUME"] = _old_dr

print("\nALL TESTS PASSED" if not fails else f"\n{fails} FAILED")
sys.exit(1 if fails else 0)
