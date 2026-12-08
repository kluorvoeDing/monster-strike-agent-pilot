# friend_trial_1208：弱關 BOSS 友情試打的量測回歸（2026-12-08）

- 來源：全部從 `.debug_captures/shots/<裝置>/<run>_<NNN>_<before|end>.jpg` **複製**（原檔未動），檔名改成 `<裝置>_<原檔名>`。
- `tools/test_friend_trial.py` 用這些圖測 `ms/battle/friend_trial.py` 的 `judge`／`on_end`／真的 `tactics.plan_combo`；讀值都是 `boss_hp.read` 的結果。
- **友情「部分扣血」沒有真實樣本**（書庫 31 發有停球後截圖的友情全部打光）：effective／weak 的部分扣血用的是非友情（ally／smart）那一發的
  真實讀值，只拿來驗證「讀值 → 判斷」，不代表友情的實際傷害。

| 檔案（before／end 成對） | 那一發實際是 | 讀值 | 測試期望 |
|---|---|---|---|
| iphone8_20261206-000718_006 | ally（lib_notrap BATTLE 5） | 青 1.0 → 0.4436（扣 0.5564） | effective |
| iphone7_20261208-135841_011 | smart（BATTLE 4） | 青 1.0 → 0.6931（扣 0.3069） | effective |
| iphone8_20261205-201012_011 | ally（BATTLE 7） | 黃 1.0 → 0.7842（扣 0.2158，四捨五入後仍 < 0.216） | weak（剛好在門檻下）；plan_combo 找不到友情 |
| iphone8_20261205-200320_002 | ally（BATTLE 2） | 藍 1.0 → 0.9644（扣 0.0356） | weak |
| iphone8_20261205-174038_004 | combo（BATTLE 4，撞第 2、3 顆） | 綠 0.9248 → 停球後沒有大血條 | cleared → effective；plan_combo 找得到友情 |
| iphone8_20261206-000348_006 | combo | 綠 1.0 → 停球後沒有大血條 | cleared → effective |
| iphone7_20261208-140846_008_end（只有 end） | collect | 紫色漩渦擋住血條（有外框、讀不到） | 配 `iphone7_20261204-090204_006_end`（青 0.792）當出手前 → unknown |
| iphone7_20261204-090204_006_end | — | 青 0.792（同 boss_hp_1208） | 上一列的出手前讀值 |

- layer_change 書庫真實資料 0 次：測試用合成讀值（dict），已在測試名稱註明。
