"""協助模式 API 的離線測試；直接呼叫 handler，所有資料只寫暫存目錄。"""
import io
import json
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import web_console as W  # noqa: E402


class AssistConsoleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name
        self.state_path = os.path.join(self.root, "assist_state.json")
        self.decision_path = os.path.join(self.root, "assist_decision.json")
        for key, value in (("DATA_DIR", self.root), ("ASSIST_STATE_PATH", self.state_path),
                           ("ASSIST_DECISION_PATH", self.decision_path)):
            p = patch.object(W, key, value)
            p.start()
            self.addCleanup(p.stop)
        self.state = {"status": "WAIT_DECISION", "turn": 7, "revives": 0, "max_revives": 2,
                      "can_revive": True}
        self.write_state()

    def write_state(self, **changes):
        self.state.update(changes)
        W._write_json(self.state_path, self.state)

    def request(self, method, path, data=None, raw=None):
        handler = W.ConsoleHandler.__new__(W.ConsoleHandler)
        handler.path = path
        payload = raw if raw is not None else json.dumps(data).encode("utf-8")
        handler.headers = {"Content-Length": str(len(payload))}
        handler.rfile = io.BytesIO(payload)
        result = []
        handler._json = lambda obj: result.append(obj)
        handler._send = lambda code, body, ctype: result.append((code, body, ctype))
        getattr(handler, "do_" + method)()
        self.assertEqual(len(result), 1)
        return result[0]

    def decision(self, data=None, raw=None):
        return self.request("POST", "/api/assist/decision", data, raw)

    def assert_rejected(self, data=None, raw=None):
        # 驗證失敗不可覆蓋已存在的決定。
        sentinel = {"turn": 6, "action": "stop"}
        W._write_json(self.decision_path, sentinel)
        response = self.decision(data, raw)
        self.assertIs(response["ok"], False)
        self.assertTrue(response["error"])
        self.assertEqual(W._read_json(self.decision_path), sentinel)
        self.assertEqual([f for f in os.listdir(self.root) if f.endswith(".tmp")], [])

    def test_turn_mismatch_or_missing_rejected(self):
        for turn in (6, None, True, 7.0, "7"):
            with self.subTest(turn=turn):
                self.assert_rejected({"turn": turn, "action": "fire", "deg": 90})

    def test_fire_requires_finite_numeric_deg(self):
        self.assert_rejected({"turn": 7, "action": "fire"})
        for deg in (None, True, "90", float("nan"), float("inf"), 10 ** 400):
            with self.subTest(deg=deg):
                self.assert_rejected({"turn": 7, "action": "fire", "deg": deg})

    def test_revive_exhausted_wrong_status_or_unavailable_rejected(self):
        for changes in ({"status": "ASK_REVIVE", "revives": 2},
                        {"status": "WAIT_DECISION", "revives": 0},
                        {"status": "ASK_REVIVE", "can_revive": False},
                        {"status": "ASK_REVIVE", "can_revive": True, "max_revives": None}):
            with self.subTest(changes=changes):
                self.write_state(**changes)
                self.assert_rejected({"turn": 7, "action": "revive"})

    def test_valid_fire_atomically_writes_exact_payload(self):
        data = {"turn": 7, "action": "fire", "deg": 90.5, "ss": True,
                "ball": [0.4, 0.5], "tag": "吃光子", "note": "確認方向"}
        real_replace = os.replace
        with patch.object(W.os, "replace", wraps=real_replace) as replace:
            self.assertEqual(self.decision(data), {"ok": True})
            # 暫存檔名每個請求不同（2026-12-01：共用檔名時，同時存檔會互相搬走），但一定在同一個資料夾、只換一次
            replace.assert_called_once()
            src, dst = replace.call_args.args
            self.assertEqual(dst, self.decision_path)
            self.assertTrue(src.startswith(self.decision_path + ".") and src.endswith(".tmp"), src)
        self.assertEqual(W._read_json(self.decision_path), data)
        self.assertEqual([f for f in os.listdir(self.root) if f.endswith(".tmp")], [])

    def test_valid_revive_and_other_actions(self):
        self.write_state(status="ASK_REVIVE", revives=1)
        for action in ("revive", "retreat", "stop", "skip_manual"):
            with self.subTest(action=action):
                data = {"turn": 7, "action": action}
                self.assertEqual(self.decision(data), {"ok": True})
                self.assertEqual(W._read_json(self.decision_path), data)

    def test_invalid_body_action_and_optional_fields_rejected(self):
        for data in ([], None, {"turn": 7, "action": "buy"},
                     {"turn": 7, "action": "fire", "deg": 0, "ball": [2, 0.5]},
                     {"turn": 7, "action": "fire", "deg": 0, "ss": "false"},
                     {"turn": 7, "action": "fire", "deg": 0, "tag": []}):
            with self.subTest(data=data):
                self.assert_rejected(data)
        self.assert_rejected(raw=b"{broken")
        self.assert_rejected(raw=b"\xff")

    def test_state_missing_and_present(self):
        self.assertEqual(self.request("GET", "/api/assist/state"), self.state)
        os.unlink(self.state_path)
        self.assertEqual(self.request("GET", "/api/assist/state"), {"status": "IDLE"})
        self.assert_rejected({"turn": 7, "action": "stop"})

    def test_corrupt_state_fails_safely(self):
        with open(self.state_path, "w") as f:
            f.write("{")
        self.assertEqual(self.request("GET", "/api/assist/state")["status"], "ERROR")
        self.assert_rejected({"turn": 7, "action": "stop"})

    def test_frame_allows_project_png_with_cache_query(self):
        path = os.path.join(self.root, "board.png")
        with open(path, "wb") as f:
            f.write(b"fixture-png")
        self.write_state(frame="board.png")
        self.assertEqual(self.request("GET", "/api/assist/frame.png?t=123"),
                         (200, b"fixture-png", "image/png"))

    def test_frame_rejects_traversal_absolute_and_symlink(self):
        with tempfile.TemporaryDirectory() as outside:
            image = os.path.join(outside, "outside.png")
            with open(image, "wb") as f:
                f.write(b"outside")
            os.symlink(image, os.path.join(self.root, "link.png"))
            for frame in (os.path.relpath(image, self.root), image, "link.png", "missing.png", None):
                with self.subTest(frame=frame):
                    self.write_state(frame=frame)
                    self.assertEqual(self.request("GET", "/api/assist/frame.png")[0], 404)


if __name__ == "__main__":
    unittest.main(verbosity=2)
