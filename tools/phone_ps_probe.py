"""
離線檢查：iPhone 上的 ps 輸出，msctl 真正的解析函式看得懂嗎？本程式絕不連手機（裝了 no_phone 絆線，想碰 ssh 會直接丟例外）。

  python3 tools/phone_ps_probe.py --print-cmd                        印出要在 Mac 上自己跑的唯讀 ssh 指令（只跑 ps，不關遊戲、不寫手機上的檔）
  python3 tools/phone_ps_probe.py --from-file 存下來的輸出.txt         解析並印出結論
  python3 tools/phone_ps_probe.py --from-file 輸出.txt --kept ../../msctl/kept_iphone8.json
                                                                    另外比對 kept 紀錄：換帳號時會不會「先存回再換」的程序那一項

輸出檔有兩段（--print-cmd 的指令會印分隔線）：
  === gone ===  msctl.PS_GONE_CMD 的輸出 → msctl.game_in_ps（_game_gone：遊戲關了沒有）
  === proc ===  msctl.PS_PROC_CMD 的輸出 → msctl.game_procs_in_ps（pid＋啟動時間）／msctl.same_game_proc
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "tools"), os.path.join(os.path.dirname(os.path.dirname(ROOT)), "msctl")]
import no_phone  # noqa: E402
no_phone.install()
import msctl as M  # noqa: E402

MARK_GONE, MARK_PROC = "=== gone ===", "=== proc ==="
USAGE = "用法：python3 tools/phone_ps_probe.py --print-cmd ｜ --from-file 檔案 [--kept kept_<主機>.json]"


def ssh_cmd(host: str = "iphone8") -> str:
    """給使用者自己跑的指令：兩段 ps 都和 msctl 真正跑的一字不差。"""
    remote = f"echo '{MARK_GONE}'; {M.PS_GONE_CMD}; echo '{MARK_PROC}'; {M.PS_PROC_CMD}"
    return f"ssh {host} {M.q(remote)} > ~/Desktop/ps_{host}.txt"


def split(text: str):
    """回 (gone 那段, proc 那段)；少了分隔線丟 ValueError。"""
    if text.count(MARK_GONE) != 1 or text.count(MARK_PROC) != 1 or text.index(MARK_GONE) > text.index(MARK_PROC):
        raise ValueError(f"檔案裡要剛好各有一行「{MARK_GONE}」「{MARK_PROC}」，而且 gone 在前（用 --print-cmd 的指令存）")
    head, _, rest = text.partition(MARK_GONE)
    gone, _, proc = rest.partition(MARK_PROC)
    return gone.strip("\n") + "\n", proc.strip("\n") + "\n"


def probe(text: str, kept=None) -> list:
    """回每一行結論（給人看）。只呼叫 msctl 裡的解析函式，不連線。"""
    out = []
    gone, proc = split(text)
    try:
        out.append(f"[gone] game_in_ps：遊戲{'還在' if M.game_in_ps(gone) else '不在'}（_game_gone＝{not M.game_in_ps(gone)}）")
    except Exception as e:
        out.append(f"[gone] game_in_ps 看不懂（會當成「查不出來」、停）：{e}")
    try:
        procs = M.game_procs_in_ps(proc)
        out.append(f"[proc] game_procs_in_ps：遊戲程序 {len(procs)} 個 {procs}")
        out.append("[proc] 同一份輸出給 game_in_ps：遊戲" + ("還在" if M.game_in_ps(proc) else "不在"))
    except Exception as e:
        out.append(f"[proc] game_procs_in_ps 看不懂（換帳號時不會自動存回，照舊停）：{e}")
    if kept is not None:
        why = M.same_game_proc(proc, kept.get("pid"), kept.get("start"))
        out.append(f"[kept] {kept.get('account')}：記下的 pid={kept.get('pid')} 啟動時間={kept.get('start')}；"
                   + ("同一個程序（這一項會讓它先存回）" if not why else f"不算同一個程序（照舊停）：{why}"))
        out.append("[kept] proc 欄位解析：" + repr(M.proc_record(kept.get("proc"))))
    return out


def main(args) -> int:
    if args == ["--print-cmd"]:
        print(ssh_cmd())
        return 0
    known = {"--from-file", "--kept"}
    if len(args) not in (2, 4) or any(args[i] not in known for i in range(0, len(args), 2)) or args[0] != "--from-file" \
            or len(set(args[0::2])) != len(args[0::2]) or any(not a.strip() or a.startswith("-") for a in args[1::2]):
        raise SystemExit(USAGE)
    opt = dict(zip(args[0::2], args[1::2]))
    with open(opt["--from-file"], encoding="utf-8", errors="replace") as f:
        text = f.read()
    kept = None
    if "--kept" in opt:
        with open(opt["--kept"], encoding="utf-8") as f:
            kept = json.load(f)
    try:
        lines = probe(text, kept)
    except ValueError as e:
        raise SystemExit(str(e))
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
