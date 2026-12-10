"""
聚能閉環（越獄機 JailbreakDevice.drag(gauge=True) → 手機上的 ~/bin/gshot）離線測試。不碰手機：self.m 換成假的，只記錄送出的指令。

1. gshot 回 JSON：解析、寫一行日誌（模式、按壓、看到滿格）、存在 dev.last_gshot；只送一個指令（不重拉）
2. 手機上沒有 gshot（missing）／還沒按下就失敗（nodown、badargs）：改用 touch swipe 拉一次，日誌另外寫
3. 回傳讀不懂（SSH 斷掉、空輸出）：當作已經拉了，不重拉
4. 不是聚能的拖曳、closed_loop 關掉、主手機／iPad：完全照舊
5. gshot 的參數：座標換成點、移動 120、上限 1300、沒有條時照目標 485
"""
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("MS_SHOTS_DIR", tempfile.mkdtemp(prefix="ms_shots_"))
from ms.core import devices as D  # noqa: E402

D.SHOT_DIR = tempfile.mkdtemp(prefix="ms_gshot_dbg_")
FAILS = []


def check(name, ok, extra=""):
    print(("ok  " if ok else "FAIL"), name, "" if ok else extra)
    if not ok:
        FAILS.append(name)


class FakeM:
    """假的 msctl.Phone：sh() 記下指令，gshot 的指令回 reply，其他回空字串。
    rc：模擬 ssh 的結束碼；和真的 Phone.sh 一樣，check=True 且 rc≠0 就丟 RuntimeError（拿不到 stdout）。"""
    def __init__(self, reply="", rc=0):
        self.reply, self.rc, self.cmds = reply, rc, []

    def sh(self, cmd, check=True):
        self.cmds.append((cmd, check))
        if "gshot" in cmd:
            if isinstance(self.reply, Exception):
                raise self.reply
            if self.rc and check:
                raise RuntimeError(f"iphone8 指令失敗：{cmd}\nssh: connect to host iphone8 port 22: Connection refused")
            return self.reply
        return ""


def jb(name="iphone8", reply="", rc=0):
    d = object.__new__(D.JailbreakDevice)
    logs = []
    d.name, d.profile, d.rect, d.log = name, D.PROFILES[name], D.PROFILES[name]["rect"], logs.append
    d.logs, d.m = logs, FakeM(reply, rc)
    return d


A, B = (0.5, 0.45), (0.3, 0.7)
FULL = {"mode": "full", "down": 1796937149.120, "release": 1796937149.531, "press_ms": 411.2, "detect_ms": 405.3, "bar_ms": 131.0,
        "frames": 31, "frame_ms": 9.4, "bar": True, "armed": True, "fills": [[131, 0], [200, 12], [405, 100]], "err": ""}

# ---------------------------------------------------------------- 1. 正常
for name in ("iphone8", "iphone7"):
    d = jb(name, "第一張回傳 0\n" + json.dumps(FULL) + "\n")
    sent = d.drag(A, B, 480, "發射：測試", gauge=True)
    cmds = [c for c, _ in d.m.cmds]
    check(f"{name}：聚能那一發只送一個指令，是 gshot shot（不是 touch swipe）",
          len(cmds) == 1 and "~/bin/gshot shot" in cmds[0] and "touch swipe" not in cmds[0], cmds)
    check(f"{name}：check=True（只有 SSH 本身失敗才丟；遠端最後是 echo __gshot_rc，gshot 失敗也讀得到 JSON）",
          d.m.cmds[0][1] is True and 'echo "__gshot_rc=$?"' in cmds[0], d.m.cmds)
    check(f"{name}：回傳當作送出了", sent is True, sent)
    check(f"{name}：last_gshot 存了 gshot 的結果", d.last_gshot and d.last_gshot["mode"] == "full" and d.last_gshot["press_ms"] == 411.2
          and d.last_gshot["via"] == "gshot" and d.last_gshot["fills"][-1] == [405, 100], d.last_gshot)
    gl = [x for x in d.logs if "聚能閉環" in x]
    check(f"{name}：日誌先寫 -> drag、再寫一行聚能閉環（模式、按壓、看到滿格）",
          len(d.logs) == 2 and d.logs[0].startswith(f"[{name}] -> drag (0.500,0.450)->(0.300,0.700) 480ms 發射：測試")
          and len(gl) == 1 and "看到滿格就放（full）" in gl[0] and "按壓 411ms" in gl[0] and "看到滿格 405ms" in gl[0]
          and "31 張" in gl[0], d.logs)

# 參數：點座標、移動 120、上限 1300、沒有條時 485
d = jb("iphone8", json.dumps(FULL))
d.drag(A, B, 480, "x", gauge=True)
cmd = d.m.cmds[0][0]
want = "~/bin/gshot shot 187.5 300.2 112.5 466.9 120 1300 485"
check("gshot 參數：P1／P2 換成點（375x667）、MOVE 120、MAX 1300、FALLBACK＝聚能目標 485", want in cmd, cmd)
check("手機上沒有 gshot 時回 missing 的 JSON（不讓 shell 錯誤看起來像已經拉了）",
      cmd.startswith("if [ -x ~/bin/gshot ]; then") and "echo '{\"mode\":\"missing\"}'" in cmd, cmd)

# 其他模式也只寫一行、不重拉
for mode, word in (("nobar", "沒有聚能條"), ("timeout", "到上限才放"), ("fallback", "擷取失敗"), ("watchdog", "看門強制放手"),
                   ("near", "下一輪快滿就放"), ("predict", "照週期"), ("signal", "收到訊號")):
    r = dict(FULL, mode=mode, detect_ms=None, err="第 3 張擷取失敗（-2）" if mode == "fallback" else "")
    d = jb("iphone8", json.dumps(r))
    sent = d.drag(A, B, 480, "x", gauge=True)
    gl = [x for x in d.logs if "聚能閉環" in x]
    check(f"{mode}：只送一個指令、寫一行（{word}），看到滿格記 —", sent is True and len(d.m.cmds) == 1 and len(gl) == 1
          and word in gl[0] and "看到滿格 —ms" in gl[0] and d.last_gshot["mode"] == mode
          and (mode != "fallback" or "錯誤：第 3 張擷取失敗" in gl[0]), (d.m.cmds, d.logs))

# ---------------------------------------------------------------- 2. 還沒按下就失敗 → touch swipe 一次
for mode, word in (("missing", "手機上沒有 ~/bin/gshot"), ("nodown", "還沒按下就失敗"), ("badargs", "參數不對")):
    r = {"mode": mode} if mode == "missing" else {"mode": mode, "down": None, "err": "找不到觸控螢幕"}
    d = jb("iphone7", json.dumps(r) + "\n")
    sent = d.drag(A, B, 480, "x", gauge=True)
    cmds = [c for c, _ in d.m.cmds]
    check(f"{mode}：退回 touch swipe 剛好一次（480ms，同樣的起點終點）",
          len(cmds) == 2 and "gshot" in cmds[0] and cmds[1] == "~/bin/touch swipe 187.5 300.2 112.5 466.9 480", cmds)
    gl = [x for x in d.logs if "聚能閉環沒用上" in x]
    check(f"{mode}：日誌明講沒用上閉環（{word}）、改用 touch swipe；last_gshot.via＝touch_swipe",
          sent is True and len(gl) == 1 and word in gl[0] and "touch swipe 480ms" in gl[0]
          and d.last_gshot["via"] == "touch_swipe" and d.last_gshot["mode"] == mode, (d.logs, d.last_gshot))

# ---------------------------------------------------------------- 3. 讀不懂 → 不重拉
for raw in ("", "Connection closed by remote host\n", "{broken json\n", '{"no_mode": 1}\n'):
    d = jb("iphone8", raw)
    sent = d.drag(A, B, 480, "x", gauge=True)
    check(f"回傳讀不懂（{raw.strip()[:20]!r}）：當作已經拉了、只送一個指令、不退回 touch swipe",
          sent is True and len(d.m.cmds) == 1 and d.last_gshot["mode"] == "unknown"
          and any("回傳讀不懂" in x for x in d.logs), (d.m.cmds, d.logs))
# SSH 連不上（ssh 結束碼 255、沒有輸出）：和舊的 touch swipe 一樣丟 RuntimeError，不退回 touch swipe、不重拉
d = jb("iphone8", "", rc=255)
try:
    d.drag(A, B, 480, "x", gauge=True)
    raised = False
except RuntimeError:
    raised = True
check("SSH 失敗（255、沒有輸出）：丟 RuntimeError（不報成已經拉了）、只送一個指令、沒退回 touch swipe",
      raised and len(d.m.cmds) == 1 and d.last_gshot is None and not any("聚能閉環：" in x for x in d.logs), (d.m.cmds, d.logs))
# gshot 有跑但沒印 JSON（例如被 SIGKILL）：遠端 shell 照樣印 __gshot_rc → 當作已經拉了
d = jb("iphone8", "__gshot_rc=137\n")
sent = d.drag(A, B, 480, "x", gauge=True)
check("gshot 有跑（__gshot_rc=137）但沒有 JSON：當作已經拉了、不重拉、日誌寫結束碼",
      sent is True and len(d.m.cmds) == 1 and d.last_gshot["mode"] == "unknown" and d.last_gshot["rc"] == 137
      and any("結束碼 137" in x for x in d.logs), (d.m.cmds, d.logs, d.last_gshot))
d = jb("iphone8", json.dumps(dict(FULL, mode="nodown", err="找不到觸控螢幕")) + "\n__gshot_rc=3\n")
d.drag(A, B, 480, "x", gauge=True)
check("JSON 後面跟著 __gshot_rc=3（nodown）：照樣讀得到 JSON、退回 touch swipe 一次",
      [c for c, _ in d.m.cmds][1:] == ["~/bin/touch swipe 187.5 300.2 112.5 466.9 480"] and d.last_gshot["via"] == "touch_swipe", d.m.cmds)
d = jb("iphone8", RuntimeError("ssh 不見了"))
try:
    d.drag(A, B, 480, "x", gauge=True)
    raised = False
except RuntimeError:
    raised = True
check("SSH 本身丟例外：照舊往外丟（和 touch swipe 一樣），不偷偷重拉", raised and len(d.m.cmds) == 1, d.m.cmds)

# ---------------------------------------------------------------- 4. 其他拖曳照舊
d = jb("iphone8", json.dumps(FULL))
sent = d.drag(A, B, 480, "一般拖曳")
check("不是聚能（沒帶 gauge）：照舊 touch swipe、不跑 gshot、last_gshot 不動",
      [c for c, _ in d.m.cmds] == ["~/bin/touch swipe 187.5 300.2 112.5 466.9 480"] and sent is True
      and d.last_gshot is None and len(d.logs) == 1, (d.m.cmds, d.logs))
d = jb("iphone8", json.dumps(FULL))
d.drag(A, B, 480, "x", gauge=False)
check("gauge=False：照舊 touch swipe", [c for c, _ in d.m.cmds] == ["~/bin/touch swipe 187.5 300.2 112.5 466.9 480"], d.m.cmds)
_old = D.GAUGE["iphone8"]["closed_loop"]
D.GAUGE["iphone8"]["closed_loop"] = False
d = jb("iphone8", json.dumps(FULL))
d.drag(A, B, 480, "x", gauge=True)
check("closed_loop 關掉：聚能也照舊 touch swipe 480", [c for c, _ in d.m.cmds] == ["~/bin/touch swipe 187.5 300.2 112.5 466.9 480"], d.m.cmds)
D.GAUGE["iphone8"]["closed_loop"] = _old
check("預設：iPhone 7／8 開 closed_loop，主手機／iPad 沒有這個設定",
      D.GAUGE["iphone7"].get("closed_loop") is True and D.GAUGE["iphone8"].get("closed_loop") is True
      and "closed_loop" not in D.GAUGE["main16pm"] and "closed_loop" not in D.GAUGE["ipad"], D.GAUGE)
# 主手機／iPad：drag(gauge=True) 走原本的 _drag，參數完全一樣
for name in ("main16pm", "ipad"):
    d = object.__new__(D.IphoneUseDevice)
    d.name, d.profile, d.rect, d.log = name, D.PROFILES[name], D.PROFILES[name]["rect"], (lambda m: None)
    got = []
    d._drag = lambda s1, s2, ms, got=got: got.append((s1, s2, ms))
    d.drag(A, B, 455, "x", gauge=True)
    d.drag(A, B, 455, "x")
    check(f"{name}：gauge=True 和沒帶一樣（照舊 iphone-use 拖曳）", len(got) == 2 and got[0] == got[1], got)

# auto 校正開著時，沒有條的放手時間跟著目標走
from ms.battle import gauge as GA  # noqa: E402
_t = GA.target_ms
GA.target_ms = lambda dev: 497
d = jb("iphone8", json.dumps(FULL))
d.drag(A, B, 496, "x", gauge=True)
GA.target_ms = _t
check("沒有聚能條時的放手時間＝gauge.target_ms（497）", d.m.cmds[0][0].rstrip("; fi").split("then ")[1].split(";")[0].endswith(" 1300 497"),
      d.m.cmds)

print("\nALL TESTS PASSED" if not FAILS else f"\n{len(FAILS)} FAILED")
sys.exit(1 if FAILS else 0)
