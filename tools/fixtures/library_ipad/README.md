# iPad 追憶書庫真實畫面（2026-12-08）

iPad 實機（K2，330pt）逐步擷取：`NN_name.png` 是 1200×838 原始截圖，`NN_name.json` 是 OCR 文字，**已用
`PROFILES["ipad"]["rect"]` 換成 0～1 遊戲座標**（不要再換算）。取色要套 rect：
`gx=(px/1200−0.3025)/0.395`、`gy=(py/838−0.0334)/0.9666`（測試直接用 `Device.mean_rgb`）。
`taps.log` 是當時每一下點擊（遊戲座標、截圖座標、依據哪張圖）。截圖座標的原始 OCR 沒有收進來。

| 檔案 | 畫面 | 分類 |
|---|---|---|
| 00_home | 主選單 | home |
| 01_quest_grid | 冒險分類 | quest_grid |
| 02_library | 書庫列表（未篩選；量圖示格位用） | lib_list |
| 04_filter | 篩選面板，全部未選 | lib_filter |
| 05_notrap_on | 無陷阱亮橘 | lib_filter |
| 06_diff_menu | 難度選單打開（面板變暗） | lib_filter |
| 07_diff_set | 難度＝極 | lib_filter |
| 08_reward_menu | 獎勵選單打開（面板變暗） | lib_filter |
| 09_reward_set | 獎勵＝獎勵未領取 | lib_filter |
| 10_filtered | 篩選後列表（極 35 關） | lib_list |
| 11_banner / 13_back_banner / 15_back / 16_after_back | 關卡橫幅 | lib_banner |
| 12_detail | 關卡詳情（無關卡情報） | lib_detail |
| 14_play_type / 14b_play_type | 選擇遊玩類型（標題讀成「邋擇遊玩類型」） | menu_other |

OCR 讀錯的字（`library.OCR_LOOSE` 只在固定位置放寬）：無陷阱亮橘→「無降阱」、選單開著→「無海阱」；
決定→「決足」（06、08）；獎勵未領取→「奖勵末領取」「獎勵末領取」；屬性→「腦性」「后屬性」；
選擇遊玩類型→「邋擇遊玩類型」；未領取獎勵→「未領取獎動」「未領取供勵」；陷阱按鈕名稱多半讀錯（不用字，用位置＋顏色）。

沒錄到：「傳送」等陷阱按鈕亮橘、橫幅開著時按返回、稀有度／運MAX 下拉選單、陷阱詳情「?」。

20_banner_new_stop（2026-12-08 12:10 iPad `lib_warp` 第 2 場，`.debug_captures/bond/ipad/1208-121031_stop.png`）：關卡橫幅（其劍、猛如烈火）。
橫幅左上有橘色「NEW」、極／上級／中級三列上方也各有「NEW」小標，但 log 判定「橫幅沒有未領取獎勵、這一列也沒有 NEW」而安全停止（沒出擊，偏安全的誤停）。
離線 OCR 其實有讀到「NEW」（x0.148 y0.324）與「CNEW」（x0.110 y0.448），其餘列的小標沒讀到；問題在判讀範圍／比對，不是整張沒讀到。
待修：iPad 橫幅 NEW 判讀（修好後要把這張當「應該出擊」的測試）。
