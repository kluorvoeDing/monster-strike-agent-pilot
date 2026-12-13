# 傷害壁血量預算的真實畫面（xmas_queen，iPhone 8，A28 隊伍4）

給 `tools/test_dw_budget.py`。`index.json` 每筆是一發第 2、3 顆（1213#4 是幫手）的出手前盤面：

- `balls`／`aspect`／`fired_deg`：出手紀錄（shots.jsonl）的值；`targets`／`land`：當時截圖用 board_v3 跑 `smart.scene`＋倒數的結果（凍結）。
- `hp`：畫面上的血量（人工看圖）；`walls`：這一發實際掉血換算的撞傷害壁次數（每次 20000），`walls_at_least` 是掉到 0、只知道至少幾次。
- `hp_items`：同一張圖全文辨識結果裡 HP 那一行附近的文字。
- `walls_fixed`：同一批截圖用補牆後的 `smart.scene`（terrain.complete_walls）重跑的傷害壁。`shots` 的 `land` 仍是當時的盤面（1209#2、1213#3、#4、#7
  各漏一面），選線的測試照舊用它；校準對照兩種都算。
- `more`：2026-12-13 20261213-234007 的第 2、3、6 發，盤面是補牆後的。第 2 發掉 25000、第 3 發掉 5000，其中 5000 是敵人攻擊（撞壁 1、0 次）；
  第 6 發 97204→0。第 6 發的圖在 `../damage_walls_1213/`。
- 三張 JPG（1213#2、#6、#7）是原圖重壓 q85；#6 的血條變暗（血條比例讀不到，只能靠數字）。
