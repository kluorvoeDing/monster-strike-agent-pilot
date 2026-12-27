#!/usr/bin/env python3
"""指揮艙前端（12/25）：斷線提示、不刷名單連點、裝置卡小帳、小帳下拉、沒變不重建、只算路線的圖。
用 node 跑 console.html 整支腳本（假的 DOM 和 fetch，見 console_front_1225.js）。MS_CONSOLE_HTML 可指定別的檔案（拿舊版比對用）。"""
import json
import os
import re
import shutil
import subprocess
import sys
from html.parser import HTMLParser

HERE = os.path.dirname(os.path.abspath(__file__))
HTML = os.environ.get("MS_CONSOLE_HTML") or os.path.join(os.path.dirname(HERE), "console.html")
VOID = {"input", "img", "br", "meta", "link", "hr", "circle", "path", "use", "line", "rect", "polyline"}


class Tree(HTMLParser):
    """HTML → [標籤, 屬性, 子元素]。"""
    def __init__(self):
        super().__init__()
        self.root = ["root", {}, []]
        self.st = [self.root]

    def handle_starttag(self, tag, attrs):
        n = [tag, {k: v or "" for k, v in attrs}, []]
        self.st[-1][2].append(n)
        if tag not in VOID:
            self.st.append(n)

    def handle_startendtag(self, tag, attrs):
        self.st[-1][2].append([tag, {k: v or "" for k, v in attrs}, []])

    def handle_endtag(self, tag):
        for i in range(len(self.st) - 1, 0, -1):
            if self.st[i][0] == tag:
                del self.st[i:]
                break


def _run(only):
    node = shutil.which("node")
    assert node, "需要 node 才能測指揮艙前端；找不到 node，這一項沒有測到"
    html = open(HTML, encoding="utf-8").read()
    p = Tree()
    p.feed(html)
    script = "\n;\n".join(re.findall(r"<script>([\s\S]*?)</script>", html))
    r = subprocess.run([node, os.path.join(HERE, "console_front_1225.js")], input=json.dumps({"tree": p.root, "script": script, "only": only}),
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and r.stdout, r.stderr[-1500:] or "node 沒有輸出"
    bad = json.loads(r.stdout)
    assert not bad, "\n  ".join([""] + bad)


def test_stop_says_not_sent_when_offline():
    _run("stop")


def test_offline_banner_and_recovery():
    _run("offline")


def test_semi_fire_unlocks_after_failure():
    _run("semi")


def test_skip_two_quick_taps_both_saved():
    _run("skip")


def test_device_card_shows_its_own_account():
    _run("device")


def test_account_picker_follows_busy_and_rank():
    _run("picker")


def test_unchanged_controls_are_not_rebuilt():
    _run("rebuild")


def test_pause_shows_auto_stop_time_and_assist_stop_text():
    _run("pause")


def test_assist_uses_same_board_as_detection():
    _run("board")


def main():
    tests = [(n, f) for n, f in sorted(globals().items()) if n.startswith("test_") and callable(f)]
    failed = 0
    for name, fn in tests:
        try:
            fn()
        except Exception as exc:
            failed += 1
            print(f"FAIL {name}: {exc}")
    print(f"{len(tests) - failed}/{len(tests)} passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
