#!/usr/bin/env python3
"""指揮艙的刷神殿：關卡與裝置、開始前的檢查、想要的果實存檔、TOP10、最近掉的果實、前端卡片。
不啟動腳本、不碰手機；資料夾全部換成暫存的。MS_CONSOLE_HTML 可指定別的 console.html。"""
import base64
import http.client
import itertools
import json
import os
import re
import shutil
import subprocess
import sys
import threading
from contextlib import contextmanager
from http.server import ThreadingHTTPServer
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_console_server as T  # noqa: E402   暫存資料夾、假的 DOM 都用它的
W, FR, tempfile = T.W, T.W.FR, T.tempfile
HTML = os.environ.get("MS_CONSOLE_HTML") or os.path.join(T.ROOT, "console.html")
A11, A28 = "1 羈絆主力/A11 (771011168)", "1 羈絆主力/A28 (010160767)"
TEMPLE = "event:temple_gensei"
# 2027-01-01 20:58 iPhone 8 實機那一頁的判讀（.debug_captures/fruit/A11/20270101-205800_page.json，只留用得到的欄位）
PAGE = {"mode": "observe", "slots": 2, "complete": True, "act": "keep", "account": A11, "device": "iphone8",
        "decision": {"action": "keep", "final": ["兵命削減 特級L", "將命削減 特級L"], "goal": False, "blocked": ""},
        "rows": [{"kind": "兵命削減", "grade": "L", "is_new": False, "owner": "equipped"}, {"kind": "將命削減", "grade": "L", "is_new": False, "owner": "equipped"},
                 {"kind": "戰型加命", "grade": "特級", "is_new": True, "owner": "new"}, {"kind": "戰型加速", "grade": "1級", "is_new": True, "owner": "new"},
                 {"kind": "同族加擊速", "grade": "1級", "is_new": True, "owner": "new"}]}


def put(d, name, obj):
    path = os.path.join(d, name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False))
    return path


def text(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


@contextmanager
def box():
    """暫存的資料資料夾；帳號清單只有 A11、A28，沒有人在用、沒有腳本在跑。"""
    d = tempfile.mkdtemp()
    acc = put(d, "acc.json", {A11: {"name": "A11"}, A28: {"name": "A28"}})
    rows = [{"path": A28, "name": "A28", "rank": 113, "busy": ""}, {"path": A11, "name": "A11", "rank": 73, "busy": ""}]
    ps = [patch.dict(os.environ, {"MS_CONSOLE_DATA": d}), patch.object(W, "BOND_ACCOUNTS", acc), patch.object(W, "CAPTURES_DIR", os.path.join(d, "cap")),
          patch.object(W, "accounts_busy", lambda: {}), patch.object(W, "device_users", lambda: {}), patch.object(W, "battle_accounts", lambda: rows),
          patch.object(W, "farm_running", lambda: False), patch.object(W, "script_procs", lambda pat: []), patch.object(W, "TOP10_LOG", os.path.join(d, "t.log")),
          patch.object(W, "TOP10_STOPFILE", os.path.join(d, "t.stop"))]
    for p in ps:
        p.start()
    try:
        yield d
    finally:
        for p in reversed(ps):
            p.stop()
        shutil.rmtree(d, True)


def save(**kw):
    return W.fruit_save_wanted(dict({"account": A11, "mode": "pick", "sets": [["同族加擊", "同族加擊速"]], "min_grade": "L", "allow_replace_top": False}, **kw))


def _face(k):
    """假的頭像（格式和 team_snap.face 一樣）；k 不同就不像。真圖在 test_temple_nav、test_fruit_top10 測。"""
    return base64.b64encode(bytes(i * k % 251 for i in range(26 * 22 * 3))).decode()


BIND_A, BIND_B = {"team": "隊伍1", "leader": "千早", "face": _face(37)}, {"team": "隊伍2", "leader": "烏列爾", "face": _face(101)}


def top_rec(b, **kw):
    return dict({"time": "2027-01-01 22:00:00", "character": b["leader"], "team": b["team"], "face": b["face"], "equipped": [], "sets": [["同族加擊"]], "raw": []}, **kw)


def test_stage_and_patterns():
    st = {x["id"]: x for x in W.list_stages()}
    t = st[TEMPLE]
    assert t["source"] == "temple" and t["scenario"] == "farm" and t["devices"] == list(FR.FRUIT_DEVICES) == ["iphone8"], t
    assert st["event:lib_sweep"]["source"] == "library_sweep" and len(st["event:roa"]["devices"]) == 4
    py = f"{T.PY} {W.BASE_DIR}/"
    for tail in ("--fruit-mode pick", "--fruit-wanted /x/y.json", "--fruit-sets 同族加擊+同族加擊速,熱血友擊"):
        assert re.fullmatch(W.EVENT_PATTERN, f"{py}farm_event.py {tail} --device iphone8 --plan temple_gensei:2 --account {A11}", re.S), tail
    line = f"{py}fruit_top10.py --device iphone8 --account {A11}"
    assert re.fullmatch(W.TOP10_PATTERN, line, re.S) and re.fullmatch(W.TOP10_PATTERN, line + " --keep-phone-save", re.S)
    assert not re.fullmatch(W.TOP10_PATTERN, f"/bin/zsh -c python3 {line}", re.S) and not re.fullmatch(W.FARM_PATTERN, line, re.S)
    asked = []

    def run(args, **k):
        asked.append(args)
        out = "77\n" if args[0] == "pgrep" and re.search(args[2], line) else f"   77 {line}\n" if args[0] == "ps" else ""
        return subprocess.CompletedProcess(args, 0, out, "")
    with patch.object(W.subprocess, "run", run):       # 先用檔名撈：那一關也要認得，不然永遠找不到
        assert W.top10_running() and "讀取 TOP10" in W.any_task_running()
        assert W.device_users().get("iphone8") == "讀取 TOP10"


def test_start_checks():
    with box() as d:
        ask = lambda **kw: W.event_args(dict({"device": "iphone8", "plan": {"temple_gensei": 2}, "account": A11}, **kw))
        base = ["--device", "iphone8", "--plan", "temple_gensei:2", "--account", A11]
        assert ask() == (base, "") and ask(keep_phone_save=True) == (base + ["--keep-phone-save"], "")
        for v in ("best", "", None):                                    # 「階級最高」會挑到別的帳號，想要的果實就不對了
            a, err = ask(account=v)
            assert a is None and "選定一個帳號" in err, (v, a, err)
        for dev in ("iphonexs", "ipad", "main16pm"):
            a, err = ask(device=dev)
            assert a is None and "iPhone 8" in err, (dev, a, err)
            with patch.object(W, "event_running", lambda: False):
                a, err = W.battle_plan({"stage": TEMPLE, "device": dev, "runs": 1, "account": A11})
            assert a is None and "iPhone 8" in err, (dev, a, err)
        assert ask(plan={"lib_sweep": 1}, keep_phone_save=True)[1] == W.KEEP_SAVE_SOLO
        with patch.object(W, "event_running", lambda: False):
            assert W.battle_plan({"stage": TEMPLE, "device": "iphone8", "runs": 2, "account": A11})[0]["args"] == base
            assert W.battle_plan({"stage": TEMPLE, "runs": 2, "coop": {"host": "iphone8"}})[0] is None
        # 果實還沒選完：別的關卡不開始；神殿可以，但上次要選、這次只記錄不行
        FR.pending_set(A11, at="battle", why="打到一半", mode="pick")
        a, err = ask(plan={"maou": 1})
        assert a is None and "還沒選完" in err, err
        assert W.event_args({"device": "iphone8", "plan": {"maou": 1}, "account": A28})[1] == ""
        assert "刷到就選" in ask()[1]
        assert save() == "" and ask()[0] is None and "讀取 TOP10" in ask()[1]              # 沒有綁定隊伍和第一位：不開始
        put(d, W.TOP10_NAME, {A11: top_rec(BIND_A)})
        assert save(rebind="2027-01-01 22:00:00") == "" and ask() == (base, "")
        FR.pending_clear(A11)
        for who_, ok in (({}, False), ({"team": "隊伍2", "face": BIND_A["face"]}, False), ({"team": "隊伍1", "face": BIND_B["face"]}, False), ({"team": "隊伍 1", "face": BIND_A["face"]}, True)):
            FR.pending_clear(A11)
            FR.pending_set(A11, at="battle", why="打到一半", mode="observe", **who_)      # 上次只記錄、這次要選：那一場不是這一隻打的就不行
            assert (ask() == (base, "")) == ok and (ok or "--clear" in ask()[1]), (who_, ask())
        put(d, FR.WANTED_NAME, "{壞掉")
        assert ask()[0] is None and "讀不出來" in ask()[1]
        os.remove(os.path.join(d, FR.WANTED_NAME))
        put(d, FR.PENDING_NAME, "{壞掉")
        assert ask()[0] is None and ask(plan={"maou": 1})[0] is None


def test_same_as_script():
    """指揮艙先擋的和腳本自己擋的（farm_event.temple_refusal）要一樣：指揮艙放行、腳本卻馬上結束，畫面會以為有開始。"""
    import farm_event as FE
    with box() as d, patch.dict(FE.FRUIT, {}, clear=True):
        ok_ = {"mode": "pick", "sets": [["同族加擊"]]}
        seen = set()
        for top in (None, "{壞掉", {A11: top_rec(BIND_A)}, {A11: top_rec(BIND_B)}, {A11: top_rec(BIND_A, team="")}):
            put(d, W.TOP10_NAME, top or {})
            for pend, wanted, plan in itertools.product(
                    (None, {"mode": "pick"}, {"mode": "observe"}, {"mode": "observe", "team": "隊伍1", "face": BIND_A["face"]}, {"mode": "observe", "team": "隊伍2", "face": BIND_A["face"]}),
                    (None, {"mode": "observe"}, ok_, dict(ok_, **BIND_A), dict(ok_, team="隊伍1"), {"mode": "pick"}, {"mode": "observe", "sets": []}, {"mode": "x"}),
                    (["temple_gensei:1"], ["maou:1"], ["temple_gensei:1", "maou:1"])):
                put(d, FR.PENDING_NAME, {A11: dict(pend, why="x", time="t")} if pend else {})
                put(d, FR.WANTED_NAME, {A11: wanted} if wanted else {})
                mine, real = W.fruit_refusal("iphone8", plan, A11), FE.temple_refusal("iphone8", [(x.split(":")[0], 1) for x in plan], A11)
                assert bool(mine) == bool(real), (top, pend, wanted, plan, mine, real)
                seen.add(bool(mine))
        assert seen == {True, False}


def test_save_wanted():
    with box() as d:
        path = os.path.join(d, FR.WANTED_NAME)
        assert W.fruit_wanted(A11) == {"mode": "observe", "sets": [], "min_grade": "L", "allow_replace_top": False} and not os.path.exists(path)
        other = {"sets": [["熱血友擊"]], "note": "別人的"}
        put(d, FR.WANTED_NAME, {A28: other, "A11": {"mode": "observe", "memo": "自己寫的"}})
        assert save(min_grade="EL", allow_replace_top=True) == ""
        got = json.loads(text(path))
        assert got[A28] == other and got["A11"] == {"mode": "observe", "memo": "自己寫的"}                  # 只動這個帳號的那一筆
        assert got[A11] == {"mode": "pick", "memo": "自己寫的", "sets": [["同族加擊", "同族加擊速"]], "min_grade": "EL", "allow_replace_top": True}, got
        assert FR.load_wanted(A11) == dict(got[A11]) and W.fruit_wanted(A11)["min_grade"] == "EL"
        # 沒有組合：不能寫空清單（腳本會當成寫錯、整輪不跑）；等級和開關照樣記著
        assert save(mode="observe", sets=[], min_grade="EL", allow_replace_top=True) == ""
        assert "sets" not in json.loads(text(path))[A11] and FR.load_wanted(A11)["sets"] == []
        assert W.fruit_wanted(A11) == {"mode": "observe", "sets": [], "min_grade": "EL", "allow_replace_top": True}
        before = text(path)
        for bad in ({"account": "沒有"}, {"account": None}, {"mode": "auto"}, {"mode": []}, {"sets": []}, {"sets": "同族加擊"}, {"sets": ["同族加擊"]}, {"sets": [[]]},
                    {"sets": [["怪名字"]]}, {"sets": [["同族加擊", "同族加擊"]]}, {"sets": [["一擊失心"]]}, {"sets": [[k] for k in FR.KINDS[:4]]},
                    {"sets": [["同族加擊", "熱血友擊"], ["熱血友擊", "同族加擊"]]}, {"sets": [list(FR.KINDS[:W._fruit_set_max() + 1])]},
                    {"min_grade": "M"}, {"min_grade": None}, {"min_grade": []}, {"allow_replace_top": "true"}, {"allow_replace_top": None}):
            assert save(**bad) and text(path) == before, bad
        assert W.fruit_save_wanted(None) and W.fruit_save_wanted([]) and text(path) == before
        # 寫到一半失敗：原檔不動、不留暫存檔
        with patch.object(W.os, "replace", side_effect=OSError("滿了")):
            assert save() and text(path) == before
        # 壞檔、不是物件、這個帳號的內容不對：不存、不覆蓋
        for body in ("{壞掉", "[]", "null", "", json.dumps({A11: {"mode": "pick"}}), json.dumps({A11: "x"})):
            put(d, FR.WANTED_NAME, body)
            assert save() and text(path) == body, body
            s = W.fruit_state(A11)
            assert s["ok"] and s["wanted"] is None and s["wanted_error"], body
        # 同時存兩個帳號：都在
        os.remove(path)
        errs = []
        ths = [threading.Thread(target=lambda a=a: errs.extend(e for e in [save(account=a) for _ in range(20)] if e)) for a in (A11, A28)]
        [t.start() for t in ths], [t.join() for t in ths]
        assert not errs and set(json.loads(text(path))) == {A11, A28}, errs
        assert not [f for f in os.listdir(d) if f.endswith(".tmp")]


def test_save_binds_team():
    """綁定（隊伍、第一位、頭像）：第一次加組合時照最近讀的 TOP10；之後只有使用者按確認（rebind）才換，改別的、TOP10 不見或壞掉都不動它。"""
    with box() as d:
        path, top = os.path.join(d, FR.WANTED_NAME), os.path.join(d, W.TOP10_NAME)
        mine = lambda: {k: json.loads(text(path))[A11].get(k) for k in FR.BIND_KEYS}
        state = lambda: W.fruit_state(A11)["bind"]
        # 沒讀過 TOP10、或結果缺一樣：存得起來、沒有綁定，不能開始
        for rec in (None, top_rec(BIND_A, team=""), top_rec(BIND_A, face=""), top_rec(BIND_A, character="？")):
            put(d, W.TOP10_NAME, {A11: rec} if rec else {})
            put(d, FR.WANTED_NAME, {})
            assert save() == "" and mine() == dict.fromkeys(FR.BIND_KEYS) and state() == {"bound": None, "top": None, "changed": False}, (rec, mine(), state())
            assert "讀取 TOP10" in W.fruit_refusal("iphone8", ["temple_gensei:1"], A11)
        # 之前就有組合、沒有綁定：讀了 TOP10 也不自己綁，要按確認
        put(d, W.TOP10_NAME, {A11: top_rec(BIND_A)})
        assert save(min_grade="EL") == "" and mine()["team"] is None and state()["top"]["team"] == "隊伍1" and state()["bound"] is None
        assert save(rebind="別的時間") and mine()["team"] is None
        assert save(rebind=top_rec(BIND_A)["time"]) == "" and mine() == BIND_A and W.fruit_refusal("iphone8", ["temple_gensei:1"], A11) == ""
        # 第一次加組合：直接照 TOP10 綁
        put(d, FR.WANTED_NAME, {})
        assert save(mode="observe", sets=[]) == "" and mine() == dict.fromkeys(FR.BIND_KEYS)
        assert save() == "" and mine() == BIND_A and state() == {"bound": {"team": "隊伍1", "leader": "千早", "time": "2027-01-01 22:00:00"}, "top": {"team": "隊伍1", "leader": "千早", "time": "2027-01-01 22:00:00"}, "changed": False}, state()
        # TOP10 不見、壞掉、沒有隊伍：改等級、清空再加回組合，綁定都還在
        for body in (None, "{壞掉", "[]", {A11: top_rec(BIND_A, team="")}, {A11: top_rec(BIND_A, face="")}, {}):
            if body is None:
                os.remove(top)
            else:
                put(d, W.TOP10_NAME, body)
            for kw in ({"min_grade": "EL"}, {"mode": "observe"}, {"mode": "observe", "sets": []}, {"sets": [["熱血友擊"]]}, {}):
                assert save(**kw) == "" and mine() == BIND_A, (body, kw, mine())
            assert save(rebind="2027-01-01 22:00:00"), body          # 沒有東西可以綁：說原因、不改
            assert mine() == BIND_A
        # TOP10 換了隊伍、角色、或只有頭像不同：不默默改綁，開始會擋；按確認（而且是他看到的那一次）才改
        for new in (BIND_B, dict(BIND_A, leader="別人", face=BIND_B["face"]), dict(BIND_A, face=BIND_B["face"])):
            put(d, FR.WANTED_NAME, {A11: dict({"mode": "pick", "sets": [["同族加擊"]], "time": "x"}, **BIND_A)})
            put(d, W.TOP10_NAME, {A11: top_rec(new, time="2027-01-01 23:00:00")})
            for kw in ({"min_grade": "EL"}, {"sets": [["熱血友擊"], ["耐毒"]]}, {"mode": "observe", "sets": []}, {}):
                assert save(**kw) == "" and mine() == BIND_A, (new, kw, mine())
            assert state()["changed"] and state()["bound"]["leader"] == "千早" and "重新確認" in W.fruit_refusal("iphone8", ["temple_gensei:1"], A11), (new, state())
            assert save(rebind="2027-01-01 22:00:00") and mine() == BIND_A
            assert save(rebind="2027-01-01 23:00:00") == "" and mine() == new and not state()["changed"] and W.fruit_refusal("iphone8", ["temple_gensei:1"], A11) == ""
        for bad in (5, [], {}, True):
            assert save(rebind=bad) and mine() == new, bad
        assert "face" not in json.dumps(W.fruit_state(A11))             # 頭像不送到前端


def test_state_top10_and_pages():
    with box() as d:
        assert W.fruit_state("沒有")["ok"] is False
        s = W.fruit_state(A11)
        assert s["top10"] is None and s["pages"] == [] and s["pending"] is None and s["blocked"] == "", s
        assert sorted(k for _, ks in s["options"]["groups"] for k in ks) == sorted(FR.KINDS) and s["options"]["no_grade"] == ["一擊失心"]
        rec = {"time": "2027-01-01 21:10:00", "character": "千早", "sets": [["同族加擊", "同族加撃速"], ["怪名字", "熱血友擊"], ["一擊失心"], [], 5, [None]], "raw": []}
        put(d, W.TOP10_NAME, {A11: rec})
        put(d, "cap/fruit/A11/20270101-205800_page.json", PAGE)
        put(d, "cap/fruit/A11/20270101-215800_page.json", dict(PAGE, account="2 羈絆養成/A11 (1)"))       # 代號一樣、別的帳號
        put(d, "cap/fruit/A11/20270101-225800_page.json", "{壞掉")
        put(d, "cap/fruit/A11/20270101-235800_page.json", {"account": A11})
        s = W.fruit_state(A11)
        assert s["top10"] == {"time": "2027-01-01 21:10:00", "character": "千早", "team": "", "equipped": [], "missing": [], "sets": [{"kinds": ["同族加擊", "同族加擊速"], "ok": True, "rank": 1},
                              {"kinds": ["怪名字", "熱血友擊"], "ok": False, "rank": 2}, {"kinds": ["一擊失心"], "ok": False, "rank": 3}, {"kinds": ["？"], "ok": False, "rank": 6}]}, s["top10"]
        assert len(s["pages"]) == 1 and s["pages"][0]["time"] == "01-01 20:58" and [x["text"] for x in s["pages"][0]["drops"]] == ["戰型加命 特級", "戰型加速 1級", "同族加擊速 1級"]
        assert s["pages"][0]["kept"] == PAGE["decision"]["final"] and "_after" not in s["pages"][0] and json.dumps(s)
        # 兩格都是特級L、不准換掉、又不在組合裡：還沒開始就先說刷不到；准換掉就沒事
        assert save() == "" and "不准換掉" in W.fruit_state(A11)["blocked"]
        assert save(allow_replace_top=True) == "" and W.fruit_state(A11)["blocked"] == ""
        for body in ("{壞掉", "[]", json.dumps({A11: {"sets": "x"}}), json.dumps({A11: 5})):
            put(d, W.TOP10_NAME, body)
            assert W.fruit_state(A11)["ok"], body
        put(d, FR.WANTED_NAME, {A11: dict({"mode": "pick", "sets": [["同族加擊"]]}, **BIND_A)})
        for who_, bad in (({}, "不知道"), ({"team": "隊伍2", "face": BIND_A["face"]}, "隊伍2"), ({"team": "隊伍1", "face": BIND_A["face"]}, "")):
            FR.pending_clear(A11)
            FR.pending_set(A11, at="battle", why="x", mode="pick", **who_)           # 不是綁定的那一隻打的：不能叫人再開始一次
            got = W.fruit_state(A11)["pending"]["problem"]
            assert bool(got) == bool(bad) and bad in got, (who_, got)
        put(d, FR.WANTED_NAME, {A11: {"mode": "observe"}})
        assert W.fruit_state(A11)["pending"]["problem"] == ""
        FR.pending_clear(A11)
        FR.pending_set(A11, at="fruit", why="停在果實頁", mode="observe")
        assert W.fruit_state(A11)["pending"]["why"] == "停在果實頁" and W.fruit_state(A28)["pending"] is None


def test_top10_rank():
    """讀不準的名次只寫在 raw：名次要跳過它，不能往前移；看不懂 raw 就不寫名次。資料用真的合併（ms/screens/fruit_top10.merge）做。"""
    from ms.screens import fruit_top10 as TP
    row = lambda n, kinds, why="": {"rank": n, "kinds": kinds, "text": "？？", "why": why}
    res = TP.merge([{"end": True, "rows": [row(1, ["同族加擊"]), row(2, ["熱血友擊"]), row(3, None, "認不得"), row(4, ["耐毒"]), row(5, ["學習"])]},
                    {"end": True, "rows": [row(5, ["戰型加命"]), row(6, ["戰型加速"])]}])
    assert len(res["sets"]) == 4 and len(res["raw"]) == 2, res
    with box() as d:
        def got(**kw):
            put(d, W.TOP10_NAME, {A11: dict({"time": "t", "character": "c"}, **dict(res, **kw))})
            t = W.fruit_state(A11)["top10"]
            return [(x["rank"], x["kinds"][0]) for x in t["sets"]], t["missing"]
        assert got() == ([(1, "同族加擊"), (2, "熱血友擊"), (4, "耐毒"), (6, "戰型加速")], [3, 5]), got()
        for raw in (["看不懂"], res["raw"] + ["看不懂"], [None], "x", 5):
            ranks, missing = got(raw=raw)
            assert [r for r, _ in ranks] == [None] * 4 and missing == [], (raw, ranks, missing)
        assert got(raw=None) == ([(1, "同族加擊"), (2, "熱血友擊"), (3, "耐毒"), (4, "戰型加速")], [])


def read_page(mode, wanted, equipped, drops):
    """用腳本真的判讀那一段（FR._read）產生要存的 JSON，不手寫 act／final。"""
    rows = [dict(kind=k, grade=g, owner=o, is_new=o == "new", y=0.3 + i * 0.1, text=k, why="") for i, (k, g, o) in
            enumerate([(k, g, "equipped") for k, g in equipped] + [(k, g, "new") for k, g in drops])]
    saved = []
    FR._read({"rows": rows, "slots": 2, "remaining": 0, "keep": {"y": 0.9}, "select": None, "complete": True, "holes": [], "empties": []},
             {"mode": mode, "wanted": wanted, "save": lambda name, obj: saved.append(obj), "log": lambda *a: None, "key": A11}, {})
    assert len(saved) == 1, saved
    return dict(json.loads(json.dumps(saved[0], ensure_ascii=False)), account=A11, device="iphone8")


def test_pages_say_what_was_really_kept():
    """「只記錄」有設組合時，decision.final 是「換成選取模式會留的」；真的留下的是原本裝著的。"""
    want = FR.make_wanted([["同族加擊", "同族加擊速"]], "L", False)
    hit = [("同族加擊", "L"), ("同族加擊速", "L")]
    with box() as d:
        def shown(page):
            put(d, "cap/fruit/A11/20270101-205800_page.json", page)
            s = W.fruit_state(A11)
            return s["pages"][0]["kept"], s["pages"][0]["picked"], s["blocked"]
        page = read_page("observe", want, [("兵命削減", "M"), ("將命削減", "特級")], hit)
        assert page["act"] == "keep" and page["decision"]["final"] == ["同族加擊 特級L", "同族加擊速 特級L"], page      # 前提：兩者真的不一樣
        assert save() == "" and shown(page) == (["兵命削減 特級M", "將命削減 特級"], False, ""), shown(page)
        # 記錄那一場可以換掉、之後關掉：用真正裝著的算，要先提醒
        page = read_page("observe", dict(want, allow_replace_top=True), [("兵命削減", "L"), ("將命削減", "L")], hit)
        assert page["act"] == "keep" and page["decision"]["final"][0].startswith("同族"), page
        kept, picked, blocked = shown(page)
        assert kept == ["兵命削減 特級L", "將命削減 特級L"] and not picked and "不准換掉" in blocked, (kept, blocked)
        # 真的選了：照選的寫
        page = read_page("pick", want, [("兵命削減", "M"), ("將命削減", "特級")], hit)
        assert page["act"] == "pick" and shown(page) == (["同族加擊 特級L", "同族加擊速 特級L"], True, ""), shown(page)


def test_lock_task_name():
    """拿到鎖之後，鎖裡寫的是檔名：畫面要寫「讀取 TOP10」。別的任務、沒寫任務的照舊。"""
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(W.BASE_DIR)), "msctl"))
    import devlock
    devs = {"iphone8": {"task": "fruit_top10.py"}, "iphonexs": {"task": "刷羈絆"}, "ipad": {}}
    accs = [{"account": A11, "task": "fruit_top10.py", "device": "iphone8"}, {"account": A28, "task": "刷羈絆"}]
    with patch.object(devlock, "devices_in_use", lambda: devs), patch.object(devlock, "accounts_in_use", lambda: accs), \
            patch.object(W, "script_procs", lambda pat: []), patch.object(W, "farm_running", lambda: False), patch.object(W, "assist_running", lambda: False):
        assert W.device_users() == {"iphone8": "讀取 TOP10", "iphonexs": "刷羈絆", "ipad": "別的腳本"}, W.device_users()
        assert W.accounts_busy() == {A11: "讀取 TOP10", A28: "刷羈絆"}, W.accounts_busy()
        assert "正在跑讀取 TOP10" in W.busy_msg(["iphone8"])


def test_top10_start_stop():
    """走 HTTP：什麼時候會啟動、帶什麼參數；停止只寫它自己的停止檔。"""
    started = []
    with box() as d, patch.object(W, "launch_env", lambda devs: ({"MS_KEEP_IPAD": "1"}, "")), \
            patch.object(W, "launch_script", lambda *a, **k: started.append(a) or (None, "")):
        srv = ThreadingHTTPServer(("127.0.0.1", 0), W.ConsoleHandler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()

        def post(path, body):
            c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=10)
            c.request("POST", path, json.dumps(body), {"Content-Type": "application/json"})
            out = json.loads(c.getresponse().read().decode("utf-8"))
            c.close()
            return out
        try:
            good = {"device": "iphone8", "account": A11}

            def refused(word, body=good):
                n = len(started)
                r = post("/api/fruit/top10/start", body)
                assert r["ok"] is False and word in r["msg"] and len(started) == n, (word, r, started[n:])
            put(d, "top10.py", "")
            with patch.object(W, "TOP10_SCRIPT", os.path.join(d, "top10.py")):
                assert post("/api/fruit/top10/start", good)["ok"]
                kind, _, args, env, log, stop = started[-1][:6]
                assert (kind, args[1:], log, stop) == ("top10", [W.TOP10_SCRIPT, "--device", "iphone8", "--account", A11], W.TOP10_LOG, W.TOP10_STOPFILE) and env["MS_KEEP_IPAD"] == "1", args
                refused("iPhone 8", dict(good, device="iphonexs"))
                refused("帳號", dict(good, account="best"))
                refused("沿用手機存檔", dict(good, keep_phone_save=True))
                with patch.object(W, "device_users", lambda: {"iphone8": "刷羈絆"}):
                    refused("刷羈絆")
                with patch.object(W, "accounts_busy", lambda: {A11: "簽到領獎"}):
                    refused("簽到領獎")
                for line, hit in (("py farm_event.py --device iphone8 --plan x:1", True), ("py farm_coop.py --plan x:1", True), ("py farm_event.py --device ipad --plan x:1", False)):
                    with patch.object(W, "script_procs", lambda pat, line=line: [(1, line)] if pat == W.EVENT_PATTERN else []):
                        if hit:
                            refused("活動冒險")
                        else:
                            assert post("/api/fruit/top10/start", good)["ok"]
                with patch.object(W, "top10_running", lambda: True):
                    refused("已經在讀")
                FR.pending_set(A11, at="battle", why="x", mode="pick")      # 登入就會跳果實頁
                refused("還沒選完")
                FR.pending_clear(A11)
            with patch.object(W, "TOP10_SCRIPT", os.path.join(d, "沒有.py")):
                refused("還沒裝好")
            n = W.STOPS.get("event", 0)
            assert post("/api/fruit/top10/stop", {})["ok"] and os.path.exists(W.TOP10_STOPFILE) and W.STOPS.get("event", 0) == n
            # 存檔的端點
            r = post("/api/fruit/wanted", {"account": A11, "mode": "pick", "sets": [["熱血友擊"]], "min_grade": "L", "allow_replace_top": False})
            assert r["ok"] and r["wanted"]["sets"] == [["熱血友擊"]] and FR.load_wanted(A11)["mode"] == "pick", r
            assert post("/api/fruit/wanted", [])["ok"] is False
        finally:
            srv.shutdown()
            srv.server_close()


def test_top10_last_result():
    """fruit_top10.py 的日誌格式，指揮艙看得懂：跑完、打不開、手機存檔有變動。"""
    with box():
        head = f"[2027-01-01 21:10:00] ===== 讀 TOP10 開始：iphone8，帳號 {A11} =====\n"
        for end, code in (("===== 讀 TOP10 結束 =====", ""), ("===== 讀 TOP10 結束（裝置被佔用或連不上） =====", ""),
                          (f"===== 讀 TOP10 結束（停止：iphone8 手機上的存檔沒有覆蓋、沒有開打：{A11} 在上次存回後有變動）=====", W.STOP_PHONE_SAVE)):
            with open(W.TOP10_LOG, "w", encoding="utf-8") as f:
                f.write(head + f"[2027-01-01 21:11:00] {end}\n")
            last = W.fruit_state(A11)["top10_run"]["last"]
            assert last and last["end"] == "01-01 21:11" and last["stop_code"] == code, (end, last)


FRONT = r"""
(async () => {
  const wait = tickQ, txt = e => [e, ...e.walk()].map(x => x._text).join('|'), F = IN.fruit, SENT = [], GETS = []; let bad = '', hold = null, holdGet = null;
  ctx.fetch = async (url, o) => {
    if (o && o.method === 'POST' && url.startsWith('/api/fruit/')) {
      const b = JSON.parse(o.body); SENT.push([url, b]);
      if (url === '/api/fruit/wanted' && hold) await hold;
      if (bad) return json({ok: false, msg: bad});
      if (url === '/api/fruit/wanted') { const {account, rebind, ...w} = b; F[account].wanted = w; if (rebind) F[account].bind = {bound: F[account].bind.top, top: F[account].bind.top, changed: false}; }
      return json({ok: true});
    }
    if (url.startsWith('/api/fruit/state')) {       // 問的當下讀檔，回應可以晚到
      const k = decodeURIComponent(url.split('account=')[1]), snap = JSON.parse(JSON.stringify(F[k])), h = holdGet; holdGet = null; GETS.push(k); if (GETS.length > 400) throw new TypeError('問太多次'); if (h) await h; return json(snap);
    }
    return fetch(url, o);
  };
  run(IN.script); await wait(); await run('batPoll()'); await wait();
  check('選了主手機的人：換成 iPhone 8', run('batDev') === 'iphone8' && q('#batDevs .dchip[data-d="ipad"]').disabled, run('batDev'));
  check('卡片出現；沒選帳號不能改', !$('fruitCard').hidden && $('fruitForm').hidden && $('fruitMsg').textContent.includes('先在上方選一個帳號'), $('fruitMsg').textContent);
  check('沒選帳號不能讀 TOP10', $('fruitTopBtn').disabled);
  pick(A); await wait();
  const form = () => txt($('fruitSets')), btn = (box, t) => $(box).walk().filter(e => e.tagName === 'BUTTON' && e._text === t), by = tip => $('fruitSets').walk().find(e => e.tagName === 'BUTTON' && e.title === tip && !e.cls.has('on') && e.parent.parent.cls.has('sk-slot'));
  check('預設只記錄、不換掉；沒有組合不能選「刷到就選」', !$('fruitForm').hidden && q('#fruitMode [data-m="observe"]').cls.has('on') && q('#fruitMode [data-m="pick"]').disabled && !$('fruitReplace').checked);
  check('還沒讀取', $('fruitTopNote').textContent.startsWith('還沒讀取'), $('fruitTopNote').textContent);
  check('最近掉的', txt($('fruitPages')).includes('戰型加命 特級') && txt($('fruitPages')).includes('留著：兵命削減 特級L'), txt($('fruitPages')));
  check('不吃體力罐的關卡不放那個開關', !txt($('evTogs')).includes('體力罐') && $('evTogNote').textContent.includes('不吃體力罐'), $('evTogNote').textContent);
  btn('fruitSets', '加一組')[0].click(); check('打開選單：32 種都在', $('fruitSets').walk().filter(e => e.tagName === 'BUTTON' && e.parent.parent.cls.has('sk-slot')).length === 32);
  check('看不出等級的不能選', $('fruitSets').walk().find(e => e._text === '一擊失心').disabled);
  const old = by('同族加擊'); run('paintBattle()'); check('沒變不重建（按下去那一刻不會換掉）', by('同族加擊') === old);
  by('同族加擊').click(); by('同族加擊速').click(); await wait();
  check('每改一次就存，帶完整設定', JSON.stringify(SENT.at(-1)) === JSON.stringify(['/api/fruit/wanted', {account: A, mode: 'observe', sets: [['同族加擊', '同族加擊速']], min_grade: 'L', allow_replace_top: false}]), SENT.at(-1));
  q('#fruitMode [data-m="pick"]').click(); await wait(); check('刷到就選', F[A].wanted.mode === 'pick');
  $('fruitGrade').walk().find(e => e._text === '只要特級EL').click(); $('fruitReplace').checked = true; $('fruitReplace').fire('change'); await wait();
  check('等級、換掉', F[A].wanted.min_grade === 'EL' && F[A].wanted.allow_replace_top === true, F[A].wanted);
  // TOP10 一按就加入
  F[A].top10 = {time: '2027-01-01 21:10:00', character: '<b>千早', sets: [{kinds: ['同族加擊速', '同族加擊'], ok: true}, {kinds: ['熱血友擊'], ok: true}, {kinds: ['怪名字'], ok: false}, {kinds: ['耐毒'], ok: true}, {kinds: ['學習'], ok: true}]};
  await run('fruitLoad(true)'); await wait();
  check('順序不同也算已加入；認不得的不能加', btn('fruitTop', '已加入').length === 1 && btn('fruitTop', '加入').filter(b => b.disabled).length === 1);
  btn('fruitTop', '加入')[0].click(); await wait(); btn('fruitTop', '加入').find(b => !b.disabled).click(); await wait();
  check('加到三組', JSON.stringify(F[A].wanted.sets) === JSON.stringify([['同族加擊', '同族加擊速'], ['熱血友擊'], ['耐毒']]), F[A].wanted.sets);
  let n = SENT.length; btn('fruitTop', '加入').find(b => !b.disabled).click(); await wait(); check('第四組不收', SENT.length === n);
  // 綁定給誰：沒綁定／TOP10 換了角色要看得到、按了才改；改別的設定不會順便送
  const BB = () => $('fruitBind').walk().filter(e => e.tagName === 'BUTTON'), bt = () => txt($('fruitBind')), T1 = {team: '隊伍1', leader: '千早', time: 't1'}, T2 = {team: '隊伍2', leader: '烏列爾', time: 't2'};
  const bind = async b => { F[A].bind = b; await run('fruitLoad(true)'); await wait(); };
  await bind({bound: null, top: null, changed: false}); check('沒綁定、沒讀過：叫人先讀取 TOP10、沒有按鈕', !$('fruitBind').hidden && bt().includes('讀取 TOP10') && BB().length === 0, bt());
  await bind({bound: null, top: T1, changed: false}); check('沒綁定、讀過了：寫是誰、有確認鈕', bt().includes('隊伍1 第一位 千早') && BB().length === 1, bt());
  $('fruitReplace').checked = true; $('fruitReplace').fire('change'); await wait(); check('改別的設定不會順便綁定', !('rebind' in SENT.at(-1)[1]) && BB().length === 1, SENT.at(-1));
  BB()[0].click(); await wait(); check('按確認：送看到的那次 TOP10', SENT.at(-1)[1].rebind === 't1' && SENT.at(-1)[1].sets.length === 3 && BB().length === 0 && bt().includes('果實給 隊伍1 第一位 千早'), [SENT.at(-1), bt()]);
  $('fruitReplace').checked = true; $('fruitReplace').fire('change'); await wait(); check('確認過之後改別的：不再送', !('rebind' in SENT.at(-1)[1]), SENT.at(-1));
  await bind({bound: T1, top: T2, changed: true}); check('TOP10 換了角色：兩邊都寫、叫人重新確認', bt().includes('隊伍1 第一位 千早') && bt().includes('隊伍2 第一位 烏列爾') && $('fruitBind').cls.has('lib-warn') && BB().length === 1, bt());
  state.event.running = true; await run('batPoll()'); await wait(); check('執行中不能按', BB()[0].disabled); state.event.running = false; await run('batPoll()'); await wait();
  BB()[0].click(); await wait(); check('改給新的這一隻', SENT.at(-1)[1].rebind === 't2' && bt().includes('烏列爾') && !$('fruitBind').cls.has('lib-warn'), [SENT.at(-1), bt()]);
  // 換帳號：不會把 A 的設定存到 B
  hold = new Promise(r => { ctx.letgo = r; }); $('fruitReplace').checked = false; $('fruitReplace').fire('change'); pick(B); await wait(); ctx.letgo(); hold = null; await wait();
  check('存的是改的那個帳號', SENT.at(-1)[1].account === A && F[A].wanted.allow_replace_top === false && F[B].wanted.sets.length === 0, SENT.at(-1));
  check('畫面是新帳號的', !form().includes('耐毒') && q('#fruitMode [data-m="pick"]').disabled, form()); pick(A); await wait();
  // 存不成功：說原因、換回真的存著的、不開始
  bad = '沒有存：檔案壞了'; $('fruitReplace').checked = true; $('fruitReplace').fire('change'); let p = await start();
  check('沒存成功就不開始', p.length === 0 && $('fruitReplace').checked === false, p); bad = '';
  await run('fruitLoad(true)'); p = await start(); check('正常開始', p.length === 1 && p[0].stage === IN.ls.ms_stage_farm && p[0].device === 'iphone8' && p[0].account === A && !p[0].coop, p);
  // 存到一半按開始：等存好才送
  hold = new Promise(r => { ctx.letgo = r; }); $('fruitReplace').checked = true; $('fruitReplace').fire('change'); n = POSTS.length; run('toggleRun()'); await wait(); check('還在存：先不開始', POSTS.length === n);
  ctx.letgo(); hold = null; await wait(); check('存好才開始', POSTS.length === n + 1);
  tick(); check('可以勾沿用手機存檔', on()[1]); p = await start(); check('沿用有帶', p[0].keep_phone_save === true, p);
  // 拿掉最後一組
  for (const k of ['耐毒', '熱血友擊', '同族加擊', '同族加擊速']) { $('fruitSets').walk().find(e => e.title === '點一下拿掉' && e._text === k).click(); await wait(); }
  check('沒有組合就改回只記錄', F[A].wanted.mode === 'observe' && F[A].wanted.sets.length === 0, F[A].wanted);
  // 清空才被改成只記錄的：加回去就恢復；自己按「只記錄」的、換過帳號的不會
  const sel = k => by(k).click(), drop = k => $('fruitSets').walk().find(e => e.title === '點一下拿掉' && e._text === k).click(), mode = m => q(`#fruitMode [data-m="${m}"]`).click(), W0 = k => F[k].wanted;
  const say = () => $('toast').textContent, open1 = () => { if (!by('熱血友擊')) btn('fruitSets', '加一組')[0].click(); };
  check('清空時說明會恢復', $('fruitModeNote').textContent.includes('加回'), $('fruitModeNote').textContent);
  open1(); sel('熱血友擊'); await wait(); check('加回果實：恢復刷到就選', W0(A).mode === 'pick' && JSON.stringify(W0(A).sets) === '[["熱血友擊"]]', W0(A));
  p = await start(); check('開始的提示寫模式：刷到就選', p.length === 1 && say().includes('刷到就選'), say());
  drop('熱血友擊'); await wait(); p = await start(); check('開始的提示寫模式：只記錄', p.length === 1 && say().includes('這次只記錄'), say());
  open1(); sel('熱血友擊'); await wait(); mode('pick'); await wait(); drop('熱血友擊'); await wait(); mode('observe'); await wait(); open1(); sel('熱血友擊'); await wait();
  check('自己按過只記錄：不恢復', W0(A).mode === 'observe', W0(A));
  mode('pick'); await wait(); drop('熱血友擊'); await wait(); pick(B); await wait(); open1(); sel('熱血友擊'); await wait(); check('別的帳號不受影響', W0(B).mode === 'observe', W0(B));
  drop('熱血友擊'); await wait(); pick(A); await wait(); open1(); sel('熱血友擊'); await wait(); check('換回來：照樣恢復', W0(A).mode === 'pick', W0(A));
  // 存檔和輪詢交錯。gate：把之後的存檔（或下一次讀取）卡住，回傳放行的函式
  const gate = w => { let go; const h = new Promise(r => { go = r; }); if (w === 'get') holdGet = h; else hold = h; return () => { go(); if (w !== 'get') hold = null; }; };
  const poll = () => run('fruitT = 0; fruitLoad()'), has = k => $('fruitSets').walk().some(e => e.title === '點一下拿掉' && e._text === k), same = (k, s) => JSON.stringify(W0(k).sets) === JSON.stringify(s);
  const clean = async (k, s) => { F[k].wanted = {mode: 'observe', sets: s, min_grade: 'L', allow_replace_top: false}; run('fruitEdit = -1'); await run('fruitLoad(true)'); await wait(); };
  await clean(A, []); open1();
  let goPost = gate('post'), goGet = gate('get'); sel('同族加擊'); poll(); await wait(); goPost(); await wait(); goGet(); await wait();
  check('存檔途中的輪詢：舊設定不蓋回', has('同族加擊'), form()); open1(); sel('同族加擊速'); await wait(); check('兩次改動都在', same(A, [['同族加擊', '同族加擊速']]), W0(A));
  await clean(A, []); open1(); goPost = gate('post'); sel('同族加擊'); await wait(); await poll(); await wait(); check('還在存的時候輪詢：畫面不退回', has('同族加擊'), form()); goPost(); await wait();
  await clean(A, []); open1(); goGet = gate('get'); poll(); await wait(); sel('耐毒'); await wait(); goGet(); await wait();
  check('存之前就問的舊回應：不蓋回', has('耐毒') && same(A, [['耐毒']]), form());
  await clean(A, []); open1(); goGet = gate('get'); poll(); await wait(); n = GETS.length; sel('耐毒'); await wait(); check('存好一定重讀，不被還在等的擋掉', GETS.length === n + 1, [n, GETS.length]); goGet(); await wait();
  await clean(A, []); open1(); goGet = gate('get'); poll(); await wait(); goPost = gate('post'); sel('耐毒'); await wait(); goGet(); await wait(); check('存之前就問的，存到一半才回來：不蓋回', has('耐毒'), form()); goPost(); await wait();
  goGet = gate('get'); poll(); await wait(); const goGet2 = gate('get'); run('fruitLoad(true)'); await wait(); goGet(); await wait(); n = GETS.length; poll(); await wait(); check('還有一次在等：輪詢不重複問', GETS.length === n, [n, GETS.length]); goGet2(); await wait();
  // 連存兩次，第一筆失敗、第二筆還在路上：畫面不動
  await clean(A, []); open1(); bad = '第一筆失敗'; let go1 = gate('post'); sel('同族加擊'); await wait(); sel('耐毒'); go1(); const go2 = gate('post'); await wait(); bad = ''; run('paintFruit()');
  check('前一筆失敗、後面還有：畫面留著最新的', !$('fruitForm').hidden && has('同族加擊') && has('耐毒'), form()); go2(); await wait(); check('後一筆帶完整設定', same(A, [['同族加擊', '耐毒']]), W0(A));
  // A 還在存：B 照樣讀得到、改得了；A 沒存成功要說是哪個帳號，不能被 B 的存檔蓋掉
  await clean(A, []); F[B].wanted = {mode: 'observe', sets: [['學習']], min_grade: 'L', allow_replace_top: false}; open1(); bad = '寫不進去'; go1 = gate('post'); sel('同族加擊'); pick(B); await wait();
  check('別的帳號還在存：這個帳號讀得到', has('學習'), form()); $('fruitReplace').checked = true; $('fruitReplace').fire('change'); go1(); const go3 = gate('post'); await wait(); bad = '';
  check('切走以後沒存成功：說是哪個帳號', say().includes('寫不進去') && say().includes('A11'), say()); check('這個帳號的畫面不受影響', has('學習') && $('fruitReplace').checked, form()); go3(); await wait();
  check('這個帳號的存好了', W0(B).allow_replace_top === true, W0(B)); pick(A); await wait(); check('換回來看到真的存著的', !has('同族加擊'), form());
  await clean(A, []); open1(); bad = '寫不進去'; goPost = gate('post'); sel('同族加擊'); goGet = gate('get'); pick(B); goPost(); await wait(); bad = ''; const stale = run('fruitS && fruitS.account') === A; goGet(); pick(A); await wait();
  check('切走又馬上切回：沒存成功的不留著', !stale && !has('同族加擊'), [stale, form()]);
  // 帳號清單裡沒有這個帳號：不能一直問
  n = GETS.length; const keepA = F[A]; F[A] = {ok: false, msg: '找不到這個帳號', account: A}; await run('fruitLoad(true)'); await wait(); check('讀不到帳號：不會一直重問', GETS.length - n <= 2, GETS.length - n); F[A] = keepA; await run('fruitLoad(true)'); await wait();
  // 名次：跳過讀不準的；後端沒給名次就不寫
  F[A].top10 = {time: '2027-01-01 21:10:00', character: '千早', missing: [3], sets: [{kinds: ['同族加擊'], ok: true, rank: 1}, {kinds: ['耐毒'], ok: true, rank: 2}, {kinds: ['學習'], ok: true, rank: 4}]}; await run('fruitLoad(true)'); await wait();
  const ranks = () => $('fruitTop').children.map(e => e.children[0]._text + e.children[1]._text);
  check('名次跳過讀不準的', JSON.stringify(ranks()) === JSON.stringify(['1同族加擊', '2耐毒', '3讀不準', '4學習']), ranks());
  F[A].top10 = {...F[A].top10, missing: [], sets: [{kinds: ['學習'], ok: true, rank: null}]}; await run('fruitLoad(true)'); await wait(); check('不知道名次就不寫', JSON.stringify(ranks()) === '["學習"]', ranks());
  // 還沒選完的標記
  F[A].pending = {why: '<i>打到一半', time: '2027-01-01 20:57:40', mode: 'pick', unreadable: false}; await run('fruitLoad(true)'); await wait();
  check('還沒選完', !$('fruitPend').hidden && $('fruitPend').innerHTML.includes('果實還沒選完') && $('fruitPend').innerHTML.includes('改回「刷到就選」') && !$('fruitPend').innerHTML.includes('<i>') && $('fruitTopBtn').disabled, $('fruitPend').innerHTML);
  F[A].pending.problem = '不知道那一場是用哪一隊打的'; await run('fruitLoad(true)'); await wait();
  check('還沒選完、不知道是誰打的：叫人自己選完再清標記，不叫他再開始', ['不知道那一場', '自己在遊戲裡選完', '--clear'].every(w => $('fruitPend').innerHTML.includes(w)) && !$('fruitPend').innerHTML.includes('再開始'), $('fruitPend').innerHTML);
  F[A].pending.problem = ''; await run('fruitLoad(true)'); await wait();
  check('還沒選完：沿用不能自動接著選', $('fruitPend').innerHTML.includes('沿用手機存檔') && $('fruitPend').innerHTML.includes('自己在遊戲裡選完'), $('fruitPend').innerHTML);
  state.accounts.find(a => a.path === A).fruit_pending = true; await run('batPoll()'); check('沿用那一列也寫，原本的提醒留著', $('keepNote').textContent.includes('先確認手機上就是這個帳號') && $('keepNote').textContent.includes('自己在遊戲裡選完'), $('keepNote').textContent);
  state.accounts.find(a => a.path === A).fruit_pending = false; await run('batPoll()'); check('沒有標記：沿用那一列照舊', !$('keepNote').textContent.includes('自己在遊戲裡選完'), $('keepNote').textContent);
  F[A].pending = null; state.event.running = true; await run('batPoll()'); await run('fruitLoad(true)'); await wait(); n = SENT.length; run("fruitSave({mode: 'observe'})"); await wait();
  check('執行中不能改', q('#fruitMode [data-m="observe"]').disabled && $('fruitReplace').disabled && SENT.length === n && $('fruitMsg').textContent.includes('執行中不能改')); state.event.running = false;
  // 讀 TOP10
  await run('batPoll()'); await run('fruitLoad(true)'); await wait(); $('fruitTopBtn').onclick = () => run('fruitReadTop()'); $('fruitTopBtn').click(); await wait();
  check('讀取：送裝置和帳號', JSON.stringify(SENT.at(-1)) === JSON.stringify(['/api/fruit/top10/start', {device: 'iphone8', account: A}]), SENT.at(-1));
  state.fruit.top10 = true; F[A].top10_run = {running: true, mine: true, ready: true}; await run('batPoll()'); await run('fruitLoad(true)'); await wait();
  check('正在讀', $('fruitTopNote').textContent.includes('正在讀') && $('fruitTopBtn').textContent === '停止讀取' && !$('fruitTopBtn').disabled, $('fruitTopNote').textContent);
  $('fruitTopBtn').click(); await wait(); check('停止', SENT.at(-1)[0] === '/api/fruit/top10/stop', SENT.at(-1)); state.fruit.top10 = false;
  // 舊伺服器、別的關卡：不顯示
  const keep = state.fruit; delete state.fruit; await run('batPoll()'); check('伺服器是舊版：不顯示', $('fruitCard').hidden && $('fruitSeen').hidden); state.fruit = keep;
  run(`pickStage(${JSON.stringify(IN.other)})`); await wait(); check('別的關卡：不顯示', $('fruitCard').hidden && $('fruitSeen').hidden && !q('#batDevs .dchip[data-d="ipad"]').disabled);
  check('沒有漏接的錯誤', !errs.length, errs);
  process.stdout.write(JSON.stringify(out));
})().catch(e => { console.error(e); process.exit(2); });
"""


def test_front():
    node = shutil.which("node")
    assert node, "需要 node 才能測指揮艙前端"
    html = text(HTML)
    a = html.index("<script>", html.index("</dialog>\n<div class=\"toast\"")) + len("<script>")
    with box() as d:
        put(d, "cap/fruit/A11/20270101-205800_page.json", PAGE)
        fruit = {k: W.fruit_state(k) for k in (A11, A28)}
        for s in fruit.values():
            s["top10_run"]["ready"] = True
        stages = [dict(s, ended=False) for s in W.event_stage_list()]
        with patch.object(W, "event_running", lambda: False), patch.object(W, "usb_ids", lambda: []), patch.object(W, "EVENT_LOG", "/nonexistent/event.log"):
            state = W.battle_state()
    assert state["fruit"] == {"devices": ["iphone8"], "top10": False}
    data = {"tree": T._html_tree(html[:a]), "script": html[a:html.index("</script>", a)], "ls": {"ms_scen": "farm", "ms_bat_dev": "main16pm", "ms_page": "battle", "ms_stage_farm": TEMPLE},
            "state": state, "get": {"/api/config": {}, "/api/stages": stages, "/api/physics": W.physics_constants(), "/api/live/status": {"available": False}},
            "A28": A11, "A01": A28, "fruit": fruit, "other": "event:maou"}
    r = subprocess.run([node, "-e", T.DOM_JS[:T.DOM_JS.index("(async () => {\n")] + FRONT], input=json.dumps(data), capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and r.stdout, (r.returncode, r.stderr[-1500:])
    rows = json.loads(r.stdout)
    bad = [(n, x) for n, ok, x in rows if not ok]
    assert len(rows) >= 70 and not bad, (len(rows), bad)


def main():
    tests = [(n, f) for n, f in sorted(globals().items()) if n.startswith("test_") and callable(f)]
    failed = 0
    for name, fn in tests:
        try:
            fn()
        except Exception as exc:  # noqa: BLE001
            failed += 1
            print(f"FAIL {name}: {exc!r}")
    print(f"{len(tests) - failed}/{len(tests)} passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
