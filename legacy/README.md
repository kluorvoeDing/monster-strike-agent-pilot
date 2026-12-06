# legacy/：封存的舊腳本（2026-12-07，Phase 3C）

不再使用、也不開放從指揮艙啟動（web_console 的 ARCHIVED_SCRIPTS／blocked_reason）。要再用之前，點擊要先改到走寫日誌的包裝並通過 check_nav。
舊測試在 `tools/legacy_tests/`，只有 `python3 tools/check_nav.py --include-legacy` 才會跑。

## 已封存（在本資料夾）
- `farm_asagiri.py`：關卡已結束、固定角度。
- `runner.py`：舊 iPhoneClient 流程（不是 `ms/core/runner.py`）。
- `reward_screens.py`：簽到後領獎畫面判讀；根目錄留薄 shim（`import reward_screens` 照常可用）。

## 暫留根目錄（沒搬）
原因都是 web_console 以 `BASE_DIR/檔名` 做 isfile／AST／Popen，或自己用 `__file__` 推資料路徑，shim 轉不了：
- `farm_373.py`、`farm_fight.py`、`farm_zen.py`、`farm_fujin.py`、`farm_reizetsu.py`、`farm_library.py`：console 以檔名 isfile／AST 認關卡腳本，多數另以 `__file__` 推資料路徑。
- `gacha_signin.py`：console 以 `BASE_DIR/gacha_signin.py` Popen，並以 `__file__` 推 ledger／log 路徑。
- `gacha_icon.py`：以 `__file__` 推 `tools/fixtures/...` 範本路徑。
- `assist.py`：console 以 `BASE_DIR/assist.py` Popen，並以 `__file__` 推資料路徑。

## 相容層
`pilot.py`（根目錄）是轉接 `ms_pilot.core.client` 的相容層，保留原位；`legacy/` 內的腳本靠它 import。
