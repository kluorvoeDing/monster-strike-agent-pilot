# 地形對策表（terrain_policy）的真實畫面（2026-12-11）

給 `tools/test_terrain_policy.py` 用：同一張真實出手前截圖、同一顆球，只換能力（無／飛行／掃雷／超掃雷／超反傷害壁／超反重力），
看選出來的路線是否照物理語意（避開／無視／先撿增益再打 BOSS）。

- 圖：iPhone 8 出手紀錄的 `_before.jpg` 原檔照抄（750×1334 遊戲畫面，沒有重新壓縮）；來源路徑寫在 `index.json` 的 `src`。
- 球位：`index.json` 的 `balls` 是當時出手紀錄（shots.jsonl）的值，不重新找球；盤面（敵人、地雷、傷害壁、重力圈）是測試時用
  board_v3 ONNX 重新算的（`smart.scene`），所以沒有 `.vision.json`（不用 OCR）。
- 球型：兩關的關卡檔都沒有寫球型（實際是未知），測試**強制**指定 `pierce`／`bounce`，只為了比較同一顆球不同能力的路線。
- `head_decide.json`：改動前（git HEAD 438db45）`smart.decide(..., skills=())` 在這些圖上的完整輸出（plan 來的層），
  測試要求現在的輸出逐字相同（沒有能力的球不受影響的證據）。撞兩個隊友（combo）那層 2026-12-11 起會避開傷害壁／地雷，
  所以刻意不放 combo 的結果。`head_scene.json` 是同一批圖的 `smart.scene` 盤面（targets／land，board_v3），逐字比對用它，不受模型換版影響。

| 檔 | 關卡 | 盤面 |
|---|---|---|
| 20261209-092042_002_before.jpg | xmas_queen BATTLE 2 BOSS | 地雷 8、右牆傷害壁 |
| 20261209-091623_006_before.jpg | xmas_king BATTLE 5 BOSS | 重力圈 2、右＋下牆傷害壁 |
| 20261209-091623_001_before.jpg | xmas_king BATTLE 1 小怪 | 重力圈 3、上＋下牆傷害壁 |
