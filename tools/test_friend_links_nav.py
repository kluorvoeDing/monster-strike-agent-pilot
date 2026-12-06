"""B 系列加好友：用真實畫面（tools/fixtures/friend_links）離線重播 friend_links.link_step。"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import friend_links as FL  # noqa: E402

F = os.path.join(ROOT, "tools", "fixtures", "friend_links")
FAILS = []


def check(name, ok, info=""):
    print(("ok   " if ok else "FAIL ") + name + (f" {info}" if info else ""))
    if not ok:
        FAILS.append(name)


def fx(n):
    return json.load(open(os.path.join(F, n + ".vision.json"), encoding="utf-8"))


home, dlg_main, dlg_sub = fx("024218"), fx("link_main_dialog"), fx("024323")
conn, gone, search = fx("024325"), fx("024327"), fx("024328")

# 正常流程：主選單 → 主帳連結 → 是 → 連線中 → 消失 → 回主選單 → 副帳連結 → 是 → 完成
m = {}
a = FL.link_step(home, m)
check("主選單第一張：先等畫面停穩", a["kind"] == "wait", str(a))
a = FL.link_step(home, m)
check("主選單停穩：開主帳連結", a["kind"] == "open_url" and a["url"] == FL.TARGETS[0][2], str(a))
check("記下主選單暱稱 B49", m.get("home_name") == "B49", str(m.get("home_name")))
a = FL.link_step(home, m)
check("開了連結還沒跳窗：等，不再開一次", a["kind"] == "wait", str(a))
a = FL.link_step(dlg_main, m)
check("確認窗第一張：等它停穩（放大中點會落空）", a["kind"] == "wait", str(a))
a = FL.link_step(dlg_main, m)
check("主帳確認窗、ID 對：點左下「是」", a["kind"] == "tap" and a["x"] < 0.45 and 0.68 < a["y"] < 0.80, str(a))
a = FL.link_step(dlg_main, m)
check("點了「是」確認窗還在：等，不連點", a["kind"] == "wait", str(a))
a = FL.link_step(conn, m)
check("連線中：等", a["kind"] == "wait", str(a))
a = FL.link_step(gone, m)
check("確認窗消失、過場畫面：還不算送出，等停穩", a["kind"] == "wait" and not m.get("sent"), str(m))
FL.link_step(search, m)
check("停穩第一張：還不算", not m.get("sent"), str(m))
FL.link_step(search, m)
check("連續兩張停穩沒彈窗：主帳算送出", m.get("sent") == ["主帳"] and m["idx"] == 1, str(m))
a = FL.link_step(search, m)
check("停在搜尋好友頁：點底部主選單", a["kind"] == "tap" and a["y"] > 0.9 and "主選單" in a["why"], str(a))
FL.link_step(home, m)
a = FL.link_step(home, m)
check("回主選單停穩：開副帳連結", a["kind"] == "open_url" and a["url"] == FL.TARGETS[1][2], str(a))
FL.link_step(dlg_sub, m)
a = FL.link_step(dlg_sub, m)
check("副帳確認窗、ID 對：點「是」", a["kind"] == "tap" and a["x"] < 0.45, str(a))
FL.link_step(conn, m)
FL.link_step(search, m)
a = FL.link_step(search, m)
check("副帳送出後：完成", a["kind"] == "done" and m.get("sent") == ["主帳", "副帳"], f"{a} {m.get('sent')}")

# 11/19 B01 實測：點「是」後跳出「完成申請／已向 K.L 提出好友申請了！〔OK〕」（req_done）
done = fx("req_done")
check("完成申請視窗 -> req_done", FL.screen_of(done) == "req_done", FL.screen_of(done))
m = {}
FL.link_step(home, m)
FL.link_step(home, m)
FL.link_step(dlg_main, m)
FL.link_step(dlg_main, m)
a = FL.link_step(done, m)
check("完成申請：主帳算送出、點 OK", a["kind"] == "tap" and "OK" in a["why"] and m.get("sent") == ["主帳"] and m["idx"] == 1, f"{a} {m}")
check("OK 在視窗中央下方", 0.4 < a["x"] < 0.6 and 0.6 < a["y"] < 0.7, str(a))
a = FL.link_step(done, m)
check("視窗淡出中：等，不連點", a["kind"] == "wait", str(a))
FL.link_step(home, m)
a = FL.link_step(home, m)
check("回主選單停穩：開副帳連結", a["kind"] == "open_url" and a["url"] == FL.TARGETS[1][2], str(a))
FL.link_step(dlg_sub, m)
FL.link_step(dlg_sub, m)
a = FL.link_step(done, m)
check("副帳完成申請：點 OK", a["kind"] == "tap" and m.get("sent") == ["主帳", "副帳"], f"{a} {m.get('sent')}")
a = FL.link_step(done, m)
check("兩個都送出：完成", a["kind"] == "done", str(a))
a = FL.link_step(done, {"seen_home": True})
check("沒點「是」就看到完成申請視窗：只點 OK、不算送出", a["kind"] == "tap" and "OK" in a["why"], str(a))

# 11/19 B01 實測：確認窗放大中就點「是」落空（手動重建：第一張「是」在放大中的位置）
zoom = [dict(i, x=0.368, y=0.681) if i["text"] == "是" else i for i in dlg_sub]
m = {"skip": ["主帳"]}
FL.link_step(home, m)
FL.link_step(home, m)
a1 = FL.link_step(zoom, m)
a2 = FL.link_step(dlg_sub, m)
a3 = FL.link_step(dlg_sub, m)
check("（手動重建）「是」位置還在變：不點；停穩才點", a1["kind"] == "wait" and a2["kind"] == "wait" and a3["kind"] == "tap"
      and abs(a3["y"] - 0.73) < 0.02, f"{a1} {a2} {a3}")
acts = [FL.link_step(dlg_sub, m) for _ in range(6)]
check("點了「是」3 張還在：停穩後再點一次", [x["kind"] for x in acts].count("tap") == 1, str([x["why"] for x in acts]))

# 11/19 B44：本來就是主帳的好友 ->「這位玩家已在您的好友列表中。〔OK〕」
af = fx("already_friend")
check("已是好友視窗 -> already_friend", FL.screen_of(af) == "already_friend", FL.screen_of(af))
m = {}
FL.link_step(home, m)
FL.link_step(home, m)
FL.link_step(dlg_main, m)
FL.link_step(dlg_main, m)
a = FL.link_step(af, m)
check("已是好友：點 OK、換副帳", a["kind"] == "tap" and "OK" in a["why"] and m["idx"] == 1 and m.get("already") == ["主帳"], f"{a} {m}")

# 危險／異常
m = {}
FL.link_step(home, m)
FL.link_step(home, m)
a = FL.link_step(dlg_sub, m)
check("等主帳卻跳出副帳 ID 的確認窗：不點、整個停", a["kind"] == "stop" and a.get("fatal"), str(a))
a = FL.link_step(dlg_main, {})
check("沒開連結就出現確認窗：不點、停", a["kind"] == "stop", str(a))
m = {}
FL.link_step(home, m)
FL.link_step(home, m)
acts = [FL.link_step(home, m) for _ in range(FL.DIALOG_WAIT_LOOKS + 1)]
check("開了連結一直沒跳窗：停", acts[-1]["kind"] == "stop", acts[-1]["why"])
m = {}
FL.link_step(home, m)
FL.link_step(home, m)
FL.link_step(dlg_main, m)
FL.link_step(dlg_main, m)
acts = [FL.link_step(dlg_main, m) for _ in range(20)]
check("確認窗一直不消失：最多點兩次「是」，然後停", sum(1 for x in acts if x["kind"] == "tap") == 1 and acts[-1]["kind"] == "stop", str([x["why"] for x in acts]))
check("點了「是」確認窗一直不消失：停", acts[-1]["kind"] == "stop", acts[-1]["why"])
no_yes = [i for i in dlg_main if i["text"] != "是"]
m = {"link_opened": True, "seen_home": True}
check("確認窗讀不到「是」：等，不亂點", FL.link_step(no_yes, m)["kind"] == "wait")
danger = home + [{"text": "購買", "x": 0.5, "y": 0.6, "w": 0.1, "h": 0.02}]
a = FL.link_step(danger, {})
check("出現購買：不點、整個停", a["kind"] == "stop" and a.get("fatal"), str(a))
# 上次主帳已送出、副帳失敗：這次直接開副帳連結
m = {"skip": ["主帳"]}
FL.link_step(home, m)
a = FL.link_step(home, m)
check("主帳上次已送出：直接開副帳連結", a["kind"] == "open_url" and a["url"] == FL.TARGETS[1][2], str(a))
popup = [{"text": "已經提出過好友申請", "x": 0.5, "y": 0.5, "w": 0.3, "h": 0.02},
         {"text": "OK", "x": 0.5, "y": 0.7, "w": 0.1, "h": 0.03}]   # 手動重建：沒看過的彈窗
m = {"yes_tapped": True, "link_opened": True, "seen_home": True}
a = FL.link_step(popup, m)
check("（手動重建）點「是」後跳出沒看過的彈窗：不點、停", a["kind"] == "stop", str(a))
m = {"yes_tapped": True, "link_opened": True, "seen_home": True}
FL.link_step(search, m)
a = FL.link_step(search + popup, m)
check("（手動重建）停穩一張後才跳彈窗：不算送出、停", a["kind"] == "stop" and not m.get("sent"), str(a))

print(f"\n{'ALL TESTS PASSED' if not FAILS else str(len(FAILS)) + ' FAILED'}")
sys.exit(1 if FAILS else 0)
