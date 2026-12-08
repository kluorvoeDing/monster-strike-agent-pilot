# trap_collect_1208：收圖模式方向判斷回歸（2026-12-08）
- 來源：iPhone 7 `lib_dw` 實機 1 場（run `20261208-131416`）的 `.debug_captures/shots/iphone7/20261208-131416_00{1,3,6}_before.jpg` 複製（原檔未動）；`shots.jsonl` 是 `.debug_captures/shots/shots.jsonl` 裡同一場 n＝1、3、6 的紀錄行（球位、輪到誰）。當時舊規則（整條 3637u、>95u）6 發全部「正上、正下都會碰到隊友」不拖，`tools/test_trap_collect.py` 斷言新規則下這 3 張拖得成（001 clean，003、006 best-effort）。
