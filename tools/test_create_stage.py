"""新增關卡的離線驗證；不啟動伺服器，也不連接手機。"""
import copy
import io
import json
import os
import sys
import tempfile
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import web_console as W  # noqa: E402


def valid_data():
    return {
        "id": "new_stage-01", "quest_name": "  測試關卡 · 究極  ",
        "quest_keywords": ["  測試關卡 ", "測試關卡", "", " 第二關鍵字 "],
        "title_kw": " 測試關卡 ", "difficulty": "究極", "notes": "測試備註",
    }


def test_success():
    data = valid_data()
    before = copy.deepcopy(data)
    existing = {"teashiashi"}
    preset, msg = W.validate_new_stage(data, existing)
    assert msg == ""
    # 2026-11-29：新增的關卡走統一引擎（farm_event.py）
    assert preset == {
        "id": "new_stage-01", "quest_name": "測試關卡 · 究極",
        "engine": "unified", "scenario": "farm", "difficulty": "究極",
        "nav": {"source": "event", "list_kw": ["測試關卡", "第二關鍵字"], "title_kw": "測試關卡"},
        "aim": "ally", "aim_slot": 3, "lucifer_slots": [], "shot_ms": 440, "ss": True,     # 2026-12-11：自動 SS 預設開
        "notes": "測試備註",
    }
    assert data == before and existing == {"teashiashi"}


def test_duplicate_id():
    preset, msg = W.validate_new_stage(valid_data(), {"new_stage-01"})
    assert preset is None and "已存在" in msg


def test_fixed_script():
    data = valid_data()
    data.update(script="evil.py", engine="legacy", aim="lucifer", ss=False)    # 使用者資料不能指定引擎、腳本、打法（ss 預設開，送 False 也不採用）
    preset, msg = W.validate_new_stage(data, set())
    assert msg == "" and "script" not in preset and preset["engine"] == "unified"
    assert preset["aim"] == "ally" and preset["ss"] is True


def test_empty_team():
    data = valid_data()
    data["team_names"] = ["", "", "", ""]      # 舊表單的欄位：忽略
    preset, msg = W.validate_new_stage(data, set())
    assert msg == "" and "team_slots" not in preset


def test_optional_fields():
    data = valid_data()
    del data["notes"]
    preset, msg = W.validate_new_stage(data, set())
    assert msg == "" and preset["notes"] == "" and "tab" not in preset


def post(body):
    # 直接呼叫 handler，沒有建立 HTTPServer 或監聽 socket。
    raw = body.encode("utf-8")
    handler = object.__new__(W.ConsoleHandler)
    handler.path = "/api/create_stage"
    handler.headers = {"Content-Length": str(len(raw))}
    handler.rfile = io.BytesIO(raw)
    responses = []
    handler._json = responses.append
    handler.do_POST()
    assert len(responses) == 1
    return responses[0]


def test_endpoint():
    with tempfile.TemporaryDirectory() as stage_dir:
        with patch.object(W, "STAGES_DIR", stage_dir), \
             patch.object(W, "farm_running", return_value=True), \
             patch.object(W, "switch_stage", side_effect=AssertionError("不可切換關卡")):
            data = valid_data()
            data["id"] = "../safe-stage"
            result = post(json.dumps(data))
            assert result == {"ok": True, "id": "safe-stage"}
            target = os.path.join(stage_dir, "safe-stage.json")
            with open(target, "rb") as f:
                saved = f.read()
            assert json.loads(saved)["engine"] == "unified"
            assert post(json.dumps(data))["ok"] is False
            with open(target, "rb") as f:
                assert f.read() == saved  # 重複代號不可覆寫。
            assert post("{")["ok"] is False
            assert post("[]")["ok"] is False
            assert post(json.dumps({**valid_data(), "id": None}))["ok"] is False
            assert os.listdir(stage_dir) == ["safe-stage.json"]


def test_write_error():
    with tempfile.TemporaryDirectory() as stage_dir:
        with patch.object(W, "STAGES_DIR", stage_dir), \
             patch.object(W, "_write_json", side_effect=OSError("寫入失敗")):
            result = post(json.dumps(valid_data()))
            assert result["ok"] is False and "無法儲存" in result["msg"]


def reject_field(key, value):
    data = valid_data()
    data[key] = value
    preset, msg = W.validate_new_stage(data, set())
    assert preset is None and msg


def accept_field(key, value):
    data = valid_data()
    data[key] = value
    preset, msg = W.validate_new_stage(data, set())
    assert preset is not None and msg == ""


def main():
    cases = [(fn.__name__, fn) for fn in (
        test_success, test_duplicate_id, test_fixed_script, test_empty_team,
        test_optional_fields, test_endpoint, test_write_error,
    )]
    invalid = {
        "id": ["a", "a" * 33, "Upper", "../abc", "ab/cd", "a b", "中文", "ab\n", None, 123],
        "quest_name": [" ", "字", "字" * 41, None, 123],
        "quest_keywords": [[], ["", " "], ["短字"], ["夠長關鍵字", "短"], "不是清單", [None],
                           ["期間限定"], ["兔與龜", "期間限定"], ["特別獎勵關"]],
        "title_kw": ["字", "字" * 21, " ", None, 123, "獎勵關卡"],
        "difficulty": ["超絕", "", None, []],
        "notes": ["字" * 201, None],
    }
    for key, values in invalid.items():
        for value in values:
            cases.append((f"拒絕 {key}={value!r}", lambda k=key, v=value: reject_field(k, v)))
    boundaries = {
        "id": ["ab", "a" * 32], "quest_name": ["兩字", "字" * 40],
        "quest_keywords": [["三個字"]], "title_kw": ["兩字", "字" * 20],
        "difficulty": ["究極", "極", "超究極", "激究極", "爆絕", "轟絕", "黎絕", "上級", "中級"],
        "notes": ["", "字" * 200],
    }
    for key, values in boundaries.items():
        for value in values:
            cases.append((f"接受 {key}={value!r}", lambda k=key, v=value: accept_field(k, v)))
    failed = 0
    for name, case in cases:
        try:
            case()
        except Exception as exc:
            failed += 1
            print(f"FAIL {name}: {exc!r}")
    print(f"{len(cases) - failed}/{len(cases)} passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
