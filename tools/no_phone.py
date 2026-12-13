"""
測試絆線：測試裡只要想碰真的手機（ssh、idevice*、iphone-use），或啟動會動手機的腳本，就當場丟 AssertionError。
在 import 其他模組之前呼叫 install()；被 try/except 吞掉的也記在 HITS，測試最後要確認是空的。
  import no_phone; no_phone.install()
本機的 /bin/bash 執行 cp／mv（假手機）不擋。
"""
import os
import re
import subprocess
from typing import Any, List

HITS: List[str] = []
TOOLS = re.compile(r"^(ssh|scp|sftp|rsync|iproxy|idevice\w*|iphone-use\S*)$")
SCRIPTS = re.compile(r"(farm_\w+|rename_accounts|gacha_signin|friend_links|hero_check|msctl|crawl|box_care|rescue_1130)\.py\b")
IN_SHELL = re.compile(r"(?:^|[;&|(`\n]|\$\()\s*(?:\S*/)?(ssh|scp|sftp|rsync|iproxy|idevice\w*|iphone-use\S*)(?=\s|$)")


def check(argv: Any) -> None:
    """argv 是要執行的指令（list 或 shell 字串）；會碰手機就丟 AssertionError。"""
    words = argv.split() if isinstance(argv, str) else [os.fsdecode(a) for a in argv] if isinstance(argv, (list, tuple)) else [os.fsdecode(argv)]
    if not words:
        return
    text = argv if isinstance(argv, str) else " ".join(words)
    shell = isinstance(argv, str) or os.path.basename(words[0]) in ("sh", "bash", "zsh", "env", "nohup")
    body = text if isinstance(argv, str) else "\n".join(words[1:])
    if TOOLS.match(os.path.basename(words[0])) or SCRIPTS.search(text) or (shell and IN_SHELL.search(body)):
        HITS.append(text[:200])
        raise AssertionError(f"測試不可以碰手機：{text[:200]}")


def install() -> None:
    if getattr(subprocess, "_no_phone", False):
        return
    real = subprocess.Popen

    class Popen(real):                      # type: ignore[misc,valid-type]
        def __init__(self, args: Any, *a: Any, **k: Any) -> None:
            check(args)
            super().__init__(args, *a, **k)

    def wrap(fn: Any) -> Any:
        def call(*a: Any, **k: Any) -> Any:
            check(a[0] if a else k.get("args", ""))
            return fn(*a, **k)
        call.__name__ = fn.__name__
        return call

    subprocess.Popen = Popen                # type: ignore[misc]
    for name in ("run", "call", "check_call", "check_output"):
        setattr(subprocess, name, wrap(getattr(subprocess, name)))
    system = os.system
    os.system = lambda cmd: (check(cmd), system(cmd))[1]        # type: ignore[assignment]
    subprocess._no_phone = True             # type: ignore[attr-defined]
