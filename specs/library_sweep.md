> **已過時（2026-10-26）**：這份規格的 Codex 版本實測失敗，已改用 `farm_library.py`（我直接寫，導航依真實畫面 `tools/fixtures/library/`，戰鬥與結算沿用 `farm_373.py`）。本規格中「篩選會被遊戲記住」是錯的：每次進書庫都要重設篩選（無陷阱＋極＋獎勵未領取）。

# 規格：追憶書庫「極・獎勵未領取」周回腳本 `farm_library.py`

## 目標

在「追憶書庫」用遊戲內建篩選「難度＝極、初次過關獎勵＝獎勵未領取」，從列表第一關開始依序通關，每通關一關就拿到該關的初次過關寶珠。通關後該關會從篩選列表消失，接著打下一關，直到下列任一情況才停：
- 書庫點數不夠
- 體力不足而且不准用體力罐
- 達到場次上限
- 遇到不認得或危險的畫面

背景：書庫會在版本更新時重置初次過關獎勵，以前通關過的關卡要在書庫再通關一次才會發寶珠。每關「極」消耗體力 35、書庫點數 10（每天 0:00 重置）。

## 必須遵守（安全）

1. **絕不花寶珠**。
   - 不買體力，不接關（Continue）。
   - 畫面上出現「寶珠」「購買」「轉蛋」「商店」「付款」「接關」「CONTINUE」任一字樣時，不要點那些按鈕。
   - 如果是戰鬥失敗的接關畫面：只能點「放棄」或「不接關」。找不到這兩個按鈕就停止腳本，存截圖，並釋放手機。
2. **不盲點**。
   - 每次點擊前都要先用 OCR 或像素確認畫面。
   - 只有本規格明確列出的固定座標可以直接點。
   - 認不出的畫面：存成 `.debug_captures/library_unknown.png`／`.json`，寫一行 log。連續 3 次認不出就停止。
3. 結束、卡住或出錯時都要釋放手機。照 `farm_fight.py` 的做法：SIGTERM handler 加 `finally` 裡的 `release_owner`。
4. 看門狗：照 `farm_fight.start_watchdog`，`watchdog_s` 預設 300 秒。

## 盡量沿用的現有程式

請先讀這些再動手，不要重寫已經有的東西：
- `farm_fight.py`
  - `log_msg`、`write_telemetry`（`telemetry.json` 格式要相容，指揮艙才讀得到）、`start_watchdog`
  - `load_fight_config` 的 config 讀法
  - `quest_button_xy`、`dump_nav_unknown`、`TAB_BAR_LABELS`、`DANGER_WORDS`
  - `select_best_helper`
  - 「出擊」、「單人」、「選擇幫手」、體力對話框的處理（`navigate_to_fight_battle` 裡的各個區塊）
  - `wait_for_fight_turn`、`launch_drag`
  - 結算流程（`play_one_fight_run` 末段 `# ---- 結算流程`）
  - `_on_sigterm` 和 `main` 的釋放手機流程
- `ms_pilot/modes/fast_farm.py`：`handle_stamina_recovery`、`is_stamina_dialog`（只用體力罐，不用寶珠）
- `ms_pilot/core/physics.py`：`plan_safe_shot`、`clamp_launch_vector`、`extract_playfield_balls`、`compute_ally_aim_vector`
- `ms_pilot/core/vision.py`：`detect_black_holes`、`active_deck_slot`、`has_text_any`
- `ms_pilot/modes/library_sweep.py`：舊的書庫雛形。只拿來參考，它有盲點的問題，不要沿用盲點的部分。

`farm_fight.py` 裡和法伊特關卡綁定的部分不要碰，例如能量連擊和 `compute_fight_tactical_aim`。可以 import 共用函式，或者把要共用的函式複製到新檔。**不要修改 `farm_fight.py` 的行為。**

## 畫面資料

2026-10-26 在 iPhone 16 Pro Max 上量測，座標都是正規化 (x, y)。

1. **首頁**：用 `quest_button_xy(items)` 點「冒險」。
2. **冒險選單**（OCR 有「更換操作」或「訓練冒險」）：
   - 「追憶書庫」的文字標籤約在 (0.38, 0.497)。
   - 文字本身點了沒反應，要點圖示：x 和標籤相同，y 是標籤 y − 0.036。
   - 位置以 OCR 讀到的「追憶書庫」為準，讀不到才用 (0.38, 0.461)。
3. **書庫列表**（OCR 同時有「追憶書庫」和「pt」字樣的點數）：
   - 點數文字的格式像 `420/360pt`，位置約 (0.23, 0.24)，**前面的數字是目前點數**。點數 < 10 就停止。
   - 難度標題「極」約在 (0.07, 0.437)，同一列右邊的數字是關卡數，例如「156」。
   - 關卡圖示是 5 欄的格子：
     - 欄中心 x ≈ 0.15、0.33、0.51、0.69、0.86
     - 第一列 y ≈ 0.505，列距約 0.083
   - 第一關就點第一欄第一列。
   - 篩選條件會被遊戲記住，使用者已經設好「極＋獎勵未領取」。腳本不用每次重設，但要用第 5 點的「未領取獎勵」標籤驗證。
4. **篩選面板**：只在需要重設篩選時才用，選做。
   - 面板上有「篩選」「關卡陷阱」「稀有度」「難度」「初次過關獎勵」。
   - 「初次過關獎勵」的下拉在 (0.79, 0.633)，選項「全部」在 (0.785, 0.553)、「獎勵未領取」在 (0.785, 0.593)。
   - 「難度」的下拉在 (0.50, 0.633)。
   - 「重置」在 (0.25, 0.763)，「決定」在 (0.75, 0.763)。
   - 從列表怎麼打開篩選面板還沒量到。請用 OCR 找「篩選」或漏斗圖示旁的文字，找不到就記 log 並停止，交給使用者。
5. **點關卡圖示後**，會出現關卡橫幅：
   - 左上有黃色標籤「未領取獎勵」，約在 (0.15, 0.31)，下面是關卡名稱。
   - 難度列：「極」約 y 0.445，「上級」約 y 0.535，「中級」約 y 0.63。每列右邊在 x 0.86 有「詳情」按鈕，**不要點詳情**；每列有「消耗 35 10」之類的文字。
   - **要點「極」那一列**：x 0.35，y 取 OCR 讀到的「極」那行。
   - **驗證**：OCR 沒有讀到「未領取獎勵」，代表這關已經領過或篩選錯了，不要出擊。記 log 後關閉橫幅（點畫面空白處或返回），然後停止，等使用者確認篩選。
6. 之後的流程會經過單人／多人、選幫手、出擊，沿用 `farm_fight` 的處理。
   - 幫手：`select_best_helper` 用設定檔的 `helper_preferences`。
   - 書庫沒有寶箱+2，不要處理那一塊。
7. **戰鬥**（極難度敵人血量很低，用通用打法）：
   - 每回合用 `wait_for_fight_turn` 等輪到誰，用 `extract_playfield_balls` 取得各球位置。
   - 瞄準：先瞄向最近的隊友球，觸發友情；同時用 `plan_safe_shot` 避開 `detect_black_holes` 偵測到的黑洞。找不到隊友時，依回合輪流用 4 個斜角 (±0.6, −0.8) 和 (±0.6, +0.8)。
   - 用 `clamp_launch_vector` 加上 `launch_drag` 發射。拉射距離、按壓時間、各 slot 的 `slot_duration_ms` 都從 config 讀。
   - 單場最多 40 回合、8 分鐘。超過就記錄「未過關」並停止整個批次，不要硬撐。
   - BOSS 回合可以照 `auto_strike_shot` 開 SS，方法參考 farm_fight。
8. **結算**：沿用 farm_fight 的結算迴圈，直到回到書庫列表或首頁為止。
   - 結算後如果回到首頁，就重新導航進書庫。
   - **寶珠紀錄**：頂部 OCR 的寶珠數字約在 (0.86, 0.10)，例如「62」。每關結束後讀一次，log 寫出「寶珠 62 → 63」，累計後寫入 telemetry。

## 設定與指揮艙整合

- 新增 `stages/library.json`：
  - `"id": "library"`、`"script": "farm_library.py"`、`"quest_name": "追憶書庫・極（獎勵未領取）"`、`"difficulty": "極"`
  - `team_slots` 照其他 stage 檔的格式，可以先複製 `fight.json` 的隊伍
- 執行方式：`python3 farm_library.py <場次>`，和 farm_fight 一樣。web_console 會用 config 的 `script` 啟動。
- `telemetry.json`：沿用 farm_fight 的欄位，包括 `status`、`run_idx`、`total_runs`、`turn_count`、`active_slot`。另外加上 `orbs_start`、`orbs_now`、`library_points`。
- 不要動 `web_console.py` 和 `console.html`，除非是最小的必要修改。

## 完成條件

1. `python3 -m py_compile farm_library.py` 通過。
2. 寫一個離線測試 `tools/test_library_nav.py`，用假的 client（給定 OCR items 序列、記錄點擊座標），至少驗證：
   - 首頁 → 點冒險 → 點追憶書庫圖示，座標是 y − 0.036。
   - 書庫列表點數是 5 時，停止且沒有任何點擊。
   - 關卡橫幅沒有「未領取獎勵」時，不出擊並停止。
   - 畫面有「接關」或「寶珠」時，不點那些按鈕。
   - 認不出的畫面連續 3 次就停止。
3. 測試全部通過：`python3 tools/test_library_nav.py`。
4. 回報時列出：新增或修改了哪些檔案、從哪裡沿用了哪些函式、哪些地方是猜的（例如篩選面板怎麼打開）。
