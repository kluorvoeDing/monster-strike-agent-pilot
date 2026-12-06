"""
小帳整理工具（msctl/box_care.py）的離線測試：真實畫面（2026-11-30 iPhone 7 的 A28）＋手動做的確認框＋假的手機，不連真的手機。
2026-11-30 審查重現的 4 項：確認框放行花寶珠／出售、用滑動繞過點擊限制、當掉重開忘記還沒存回、當掉後別的腳本接手。

  python3 tools/test_box_care.py
"""
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MSCTL = os.path.join(os.path.dirname(os.path.dirname(ROOT)), "msctl")
TMP = tempfile.mkdtemp()
os.environ["MS_LOCK_DIR"] = os.path.join(TMP, "locks")
sys.path.insert(0, MSCTL)
import box_care as B  # noqa: E402
import devlock as L  # noqa: E402

FAILS = []
B.say = lambda m: None
B.time.sleep = lambda s: None


def check(name, ok, info=""):
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f" -> {info}"))
    if not ok:
        FAILS.append(name)


def load(n):
    with open(os.path.join(ROOT, "tools", "fixtures", "box", f"iphone7_{n}.vision.json"), encoding="utf-8") as f:
        return json.load(f)


def T(text, x, y):
    return {"text": text, "x": x, "y": y, "w": 0.1, "h": 0.02, "conf": 1.0}


def why(items, x, y, force=False):
    return B.refuse(items, x / 375, y / 667, force)


# ---------- 真實畫面 ----------
for n, x, y, what in (("home", 94, 637, "怪物分頁"), ("monster_menu", 187, 391, "怪物箱．育成"), ("box_beast_info", 298, 578, "獸神化情報的關閉"),
                      ("box_list", 49, 249, "第一隻"), ("enhance_luck", 301, 311, "運氣"), ("enhance_luck", 281, 583, "開始合成"),
                      ("level_full", 257, 437, "進化／神化"), ("evolve_all", 187, 545, "一鍵育成開始"), ("evolve_all", 32, 640, "主選單分頁")):
    check(f"真實 {n}：可以點「{what}」", why(load(n), x, y) == "", why(load(n), x, y))
for n, x, y, what in (("home", 155, 637, "商店分頁"), ("home", 218, 637, "轉蛋分頁"), ("home", 280, 637, "好友分頁"),
                      ("monster_menu", 187, 218, "綜合交換所"), ("box_beast_info", 75, 578, "獸神化")):
    for force in (False, True):
        check(f"真實 {n}：不點「{what}」（{'tap!' if force else 'tap'}）", why(load(n), x, y, force) != "")

# 怪物詳細頁的返回鍵在最上方（y≈0.075）：只有這一頁的左上角可以點
check("真實 detail：看過後可以點左上角「返回」", why(load("detail"), 30, 50, True) == "", why(load("detail"), 30, 50, True))
check("真實 detail：沒看過（tap）不點", why(load("detail"), 30, 50) != "")
for n, x, y, what in (("detail", 187, 50, "最上方中間"), ("detail", 342, 54, "最上方右邊"), ("detail", 30, 20, "狀態列"), ("home", 30, 50, "主選單左上角"),
                      ("home", 342, 54, "寶珠＋"), ("box_list", 30, 50, "怪物箱左上角"), ("auto_fuse", 30, 50, "視窗後面的返回"),
                      ("evolve_confirm", 30, 50, "確認框後面")):
    check(f"真實 {n}：不點「{what}」", why(load(n), x, y, True) != "")
check("真實 evolve_confirm：可以點「是」「否」", why(load("evolve_confirm"), 72, 578) == why(load("evolve_confirm"), 302, 578) == "")
check("手動：詳細頁上有禁字的確認框，不點返回", why(load("detail") + [T("確定要出售嗎？", 0.5, 0.4)], 30, 50, True) != "")

# ---------- 手動做的確認框（不是真實畫面） ----------
TABS = [T("主選單", 0.086, 0.985), T("怪物", 0.25, 0.985), T("商店", 0.42, 0.985)]
HEAD = [T("A28", 0.08, 0.09), T("234", 0.85, 0.08), T("階級", 0.5, 0.09)]
for msg in ("要消耗5個寶珠擴充怪物箱嗎？", "不足的素材將以寶珠3個補足", "確定要出售嗎？", "要賣掉選擇的怪物嗎？", "確定要進行獸神化嗎？"):
    for tabs in (TABS, []):
        for yes, no in (("是", "否"), ("OK", "取消"), ("決定", "關閉")):
            dlg = HEAD + tabs + [T(msg, 0.5, 0.40), T(yes, 0.70, 0.65), T(no, 0.30, 0.65)]
            for force in (False, True):
                check(f"手動：「{msg}」不點「{yes}」（{'有' if tabs else '沒有'}分頁列、{'tap!' if force else 'tap'}）", why(dlg, 0.70 * 375, 0.65 * 667, force) != "")
            check(f"手動：「{msg}」可以看過後點「{no}」（{'有' if tabs else '沒有'}分頁列）",
                  why(dlg, 0.30 * 375, 0.65 * 667, True) == "" or B.C.classify(dlg) in B.NO_TAP, why(dlg, 0.30 * 375, 0.65 * 667, True))
# 2026-11-30 複查：按鈕多讀句點或整個漏讀時，靠說明裡的詢問字樣擋（說明拆成兩行也要擋）
for msg in (["確定要出售嗎？"], ["要賣掉選擇的怪物嗎？"], ["確定要擴充怪物箱嗎？"], ["確定要進行獸神化嗎？"],
            ["要將選擇的怪物出售", "嗎？"], ["是否要使用", "擴充怪物箱"]):
    for btn in (["OK."], ["是.", "否."], [], ["OK。", "取消."]):
        dlg = HEAD + TABS + [T(m, 0.5, 0.36 + 0.04 * k) for k, m in enumerate(msg)] + [T(b, 0.70 - 0.40 * k, 0.65) for k, b in enumerate(btn)]
        for force in (False, True):
            check(f"手動：「{'／'.join(msg)}」按鈕讀成 {btn}，不點右邊（{'tap!' if force else 'tap'}）", why(dlg, 0.70 * 375, 0.65 * 667, force) != "")
        if len(btn) == 2:
            check(f"手動：「{'／'.join(msg)}」看過後可以點「{btn[1]}」", why(dlg, 0.30 * 375, 0.65 * 667, True) == "", why(dlg, 0.30 * 375, 0.65 * 667, True))
check("手動：「OK.」也算確認按鈕（沒有詢問字樣）", why(HEAD + TABS + [T("出售選擇的怪物", 0.5, 0.4), T("OK.", 0.7, 0.65)], 0.7 * 375, 0.65 * 667, True) != "")
check("手動：沒有按鈕文字，但內容有「寶珠」也不點", why(HEAD + TABS + [T("使用寶珠補足", 0.5, 0.3)], 187, 500, True) != "")
check("手動：「寶珠」拆成兩行也不點", why(HEAD + TABS + [T("不足的素材將使用寶", 0.5, 0.3), T("珠3個補足", 0.5, 0.34)], 187, 500, True) != "")
check("手動：一般合成確認（只花金幣）看過後可以點 OK",
      why(HEAD + TABS + [T("確定要進行合成嗎？", 0.5, 0.4), T("OK", 0.7, 0.65), T("取消", 0.3, 0.65)], 0.7 * 375, 0.65 * 667, True) == "")
check("空白畫面不點（tap! 也不行）", all(why([], 187, 300, f) for f in (False, True)))
check("底部分頁列讀不到「主選單」「怪物」就不點", why(HEAD + [T("出售", 0.25, 0.95), T("怪物箱", 0.3, 0.2)], 94, 637, True) != "")
check("點在「怪物」和「主選單」中間也不點", why(load("home"), 63, 637) != "")


# ---------- 假的手機 ----------
class Phone:
    KEPT_MAX_S = 3 * 3600

    def __init__(self, host, data="v0", fold="v0", acc="1 羈絆主力/A28 (010160767)"):
        self.host, self.udid, self.proc, self.acc = host, "x", "P1", acc
        self.data10, self.files, self.calls = "DATA", {"DATA": data, "FOLD": fold}, []
        self.kept_file = os.path.join(TMP, f"kept_{host}.json")
        self.save = lambda: True

    def sha(self, p): return self.files["DATA" if p == "DATA" else "FOLD"]
    def game_proc(self): return self.proc
    def _state_account(self): return self.acc
    def tap(self, x, y): self.calls.append("tap")
    def swipe(self, *a): self.calls.append("swipe")
    def mark_pending(self, acc): self.calls.append("mark")

    def save_live(self, acc, proc):
        self.calls.append("save_live")
        ok = self.save()
        if ok:
            self.files["FOLD"] = self.files["DATA"]
        return ok

    def keep_open(self, acc, proc):
        self.calls.append("keep")
        return True


ACC = "1 羈絆主力/A28 (010160767)"
SCREEN = {"items": load("home")}
B.look = lambda p, tag: SCREEN["items"]
B.M._pending_load = lambda: []


def pair(**kw):
    for h in ("iphone7", "iphone8"):
        L.care_clear(h) if hasattr(L, "care_clear") else None
    p, o = Phone("iphone7", **kw), Phone("iphone8", acc="1 羈絆主力/A01 (418615927)", data="z")
    with open(p.kept_file, "w", encoding="utf-8") as f:
        json.dump({"account": ACC, "proc": "P1", "base": "v0", "t": __import__("time").time()}, f)
    B.ST.update(acc=ACC, proc="", base="", state="乾淨")
    B.M.sync_after_saveback = lambda src, acc, log_fn=None: o.files.update(FOLD=src.files["FOLD"])
    return p, o


def raises(fn, *a):
    try:
        fn(*a)
    except Exception as e:
        return str(e) or type(e).__name__
    return ""


def other_script(code):
    """另一支程式（別的腳本）：回傳印出的字。"""
    r = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, sys.argv[1]); import devlock as L\n" + code, MSCTL],
                       capture_output=True, text=True, env=dict(os.environ))
    return r.stdout.strip() or r.stderr[-200:]


TRY = ("try:\n    L.hold_device('iphone7', {t!r}); print('拿到')\nexcept L.Busy as e:\n    print('被擋', e)\n"
       "print(L.lock_account({a!r}, {t!r}, 'iphone8'), list(L._held))")

# ---------- 滑動 ----------
for name, items, args in (("從「出售」上面滑", HEAD + TABS + [T("出售", 0.5, 0.60), T("怪物箱", 0.3, 0.2)], "187 400 187 300"),
                          ("空白畫面", [], "187 400 187 300"),
                          ("只移動 2 點（等於點一下）", load("evolve_all"), "187 330 187 328"),
                          ("橫向滑", load("evolve_all"), "100 330 250 330"),
                          ("斜著滑", load("evolve_all"), "187 360 230 260")):
    p, o = pair()
    B.start(p, o)
    SCREEN["items"] = items
    err = raises(B.do_drag, p, ["drag"] + args.split() + ["x"])
    check(f"滑動：{name}，不送出", err and not p.calls, (err, p.calls))
p, o = pair()
B.start(p, o)
SCREEN["items"] = load("evolve_all")
err = raises(B.do_drag, p, "drag 187 350 187 260 看素材".split())
check("滑動：真實的進化素材清單可以直向滑", not err and p.calls == ["swipe"], (err, p.calls))
check("滑過就算動過", B.ST["state"] == "動過", B.ST)

# ---------- 當掉、重開 ----------
p, o = pair()
B.start(p, o)
SCREEN["items"] = load("home")
check("還沒操作：沒有標記", not L.care("iphone7"))
B.do_tap(p, ["tap", "94", "637", "怪物"])
check("操作前先寫標記（帳號、程序、base）", {k: (L.care("iphone7") or {}).get(k) for k in ("account", "proc", "base")} ==
      {"account": ACC, "proc": "P1", "base": "v0"}, L.care("iphone7"))
out = other_script(TRY.format(t="連線", a=ACC))
check("工具結束後有標記：別的腳本拿不到裝置、拿不到帳號，也沒有留著鎖", out.startswith("被擋") and out.endswith("False []"), out)
out = other_script(TRY.format(t=B.TASK, a=ACC))
check("同一個整理工具拿得到", out.startswith("拿到\nTrue"), out)
out = other_script("L.hold_device('iphone8', '連線'); print('拿到', L.lock_account('別的帳號', '連線'))")
check("標記不影響另一台裝置和別的帳號", out == "拿到 True", out)
B.ST.update(proc="", base="", state="乾淨")
B.start(p, o)
check("重開：看到標記就從「動過」開始，不能 quit", B.ST["state"] == "動過" and raises(B.can_quit), B.ST)
p.proc = "P2"
check("重開：標記和現在的程序不符就停", raises(B.start, p, o))
p, o = pair(data="v1")
B.start(p, o)
check("重開：遊戲存檔和留著時不同就從「動過」開始", B.ST["state"] == "動過", B.ST)
p, o = pair()
B.start(p, o)
L_mark, L.care_mark = L.care_mark, lambda *a: (_ for _ in ()).throw(OSError("磁碟滿"))
check("標記寫不成就不操作", raises(B.do_tap, p, ["tap", "94", "637", "怪物"]) and not p.calls, p.calls)
L.care_mark = L_mark
with open(L.care_path("iphone7"), "w") as f:
    f.write("{壞掉")
out = other_script(TRY.format(t="連線", a="別的帳號"))
check("標記檔壞掉：一律當成還沒存回（裝置和帳號都擋）", out.startswith("被擋") and out.endswith("False []"), out)
p2, o2 = Phone("iphone7"), Phone("iphone8", acc="x")
check("標記檔壞掉：整理工具也不開始", raises(B.start, p2, o2))

# ---------- 存回 ----------
p, o = pair()
B.start(p, o)
SCREEN["items"] = load("home")
B.do_tap(p, ["tap", "94", "637", "怪物"])
p.files["DATA"] = "v1"
SCREEN["items"] = load("box_list")
check("不在主選單就不存回", raises(B.do_save, p, o) and "save_live" not in p.calls and L.care("iphone7"))
SCREEN["items"] = load("home")
B.do_save(p, o)
check("存回 → 記待同步 → 同步 → 記下可以沿用，最後才刪標記、可以 quit",
      p.calls == ["tap", "save_live", "mark", "keep"] and o.files["FOLD"] == "v1" and not L.care("iphone7") and not raises(B.can_quit), (p.calls, B.ST))
B.do_tap(p, ["tap", "94", "637", "怪物"])
check("存回後再操作：重寫標記（base 是新的）", (L.care("iphone7") or {}).get("base") == "v1", L.care("iphone7"))

p, o = pair()
B.start(p, o)
B.do_tap(p, ["tap", "94", "637", "怪物"])
p.save = lambda: (_ for _ in ()).throw(RuntimeError("存回後雜湊不符"))
raises(B.do_save, p, o)
check("save_live 丟例外：不能再操作、存回、同步、quit，標記留著", B.ST["state"] == "存回不明" and all(
    raises(f, *a) for f, a in ((B.do_tap, (p, ["tap", "94", "637"])), (B.do_save, (p, o)), (B.do_sync, (p, o)), (B.can_quit, ()))) and L.care("iphone7"), B.ST)
p, o = pair()
B.start(p, o)
B.do_tap(p, ["tap", "94", "637", "怪物"])
p.save = lambda: False
raises(B.do_save, p, o)
check("save_live 回 False：資料夾沒動，回到「動過」", B.ST["state"] == "動過" and "mark" not in p.calls and L.care("iphone7"), B.ST)
p, o = pair()
B.start(p, o)
B.do_tap(p, ["tap", "94", "637", "怪物"])
p.files["DATA"] = "v2"
B.M.sync_after_saveback = lambda *a, **k: None
raises(B.do_save, p, o)
check("同步失敗：只能重試同步，標記留著", B.ST["state"] == "已存回未同步" and raises(B.do_tap, p, ["tap", "94", "637"]) and raises(B.can_quit)
      and L.care("iphone7") and "keep" not in p.calls, (B.ST, p.calls))
B.M.sync_after_saveback = lambda src, acc, log_fn=None: o.files.update(FOLD=src.files["FOLD"])
B.do_sync(p, o)
check("重試同步成功：乾淨、刪標記", B.ST["state"] == "乾淨" and not L.care("iphone7"))

print("\n全部通過" if not FAILS else f"\n{len(FAILS)} 項失敗：" + "、".join(FAILS))
sys.exit(1 if FAILS else 0)
