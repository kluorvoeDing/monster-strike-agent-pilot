> **2026-10-28**：指揮艙已重做（分頁式介面、依腳本顯示設定、自動頭像、鏡像即時畫面、手動輔助）。本文件的架構圖與欄位僅供參考，現況見 AGENTS.md 第 3.5 節。

> **舊版文件（2026-10-26）**：內容有多處已過時（座標、快速再挑戰、防打地板等）。現行規範以 [AGENTS.md](../AGENTS.md) 為準；與 AGENTS.md 衝突時一律照 AGENTS.md。

# 產品需求文檔 (PRD)：《怪物彈珠》AI 視覺化網頁控制台 (`MS-Pilot Web Console`)

> **文件版本**：v1.0  
> **目標用戶**：不懂或不希望編寫 Python 程式碼，希望能直觀觀察 AI 視覺判斷、即時微調聚能毫秒數（Gauge Timing）與指定戰術目標的玩家。  
> **技術棧**：Python 標準庫 (`http.server` / `FastAPI` 零額外依賴) + 原生 HTML5 Canvas + Tailwind/現代深色電競 UI。

---

## 1. 背景與核心痛點 (Problem Statement)

在《怪物彈珠》自動化刷關實戰中，單純透過終端機執行 Python 腳本存在以下四大痛點：
1. **黑盒視覺盲區**：當 AI 沒有撞向指定隊友（如五條悟）時，玩家無法從終端機文字直觀看出「AI 是沒看到五條悟？還是把五條悟當成了發射球自己？」。
2. **聚能射擊（Gauge Shot）調參門檻高**：不同角色（如艾兒：破邪模式）、不同手機硬體與 iOS `XCUITest` 的底層觸控防抖延遲（Dwell Time）各不相同，玩家需要反覆修改 `.py` 檔案並重啟腳本才能測試毫秒數。
3. **單一設備鎖衝突（409 `phone_owned`）**：`iphone-use-mcp` 同一時間僅允許單一進程持有控制鎖，若控制台與刷關腳本同時請求手機會造成互鎖崩潰。
4. **缺乏即時熱更新（Hot-Reload）**：戰鬥進行中發現某個欄位的拉射時間太快或太慢，無法在不中斷戰鬥的情況下即時微調。

---

## 2. 系統架構設計：無鎖衝突的「雙向熱同步架構」

為了解決單一設備鎖限制，控制台採用 **「共享設定檔 (`config.json`) ＋ 即時遙測快照 (`telemetry.json` & `latest_board.png`)」** 的無鎖衝突設計：

```mermaid
flowchart LR
    subgraph Browser["玩家瀏覽器 (Web GUI 控制台)"]
        Canvas["即時盤面透視鏡<br>(綠圈:發射球 / 紫準星:優先目標 / 紅線:軌跡)"]
        Sliders["1~4號位 聚能毫秒滑桿<br>(100ms ~ 1200ms 即時拉動)"]
        Controls["戰術開關面板<br>(優先目標 / 2100寶箱 / 體力罐 / 暫停)"]
    end

    subgraph Server["本地輕量 Web Server (web_console.py)"]
        API_Config["POST /api/config<br>(毫秒級寫入設定)"]
        API_State["GET /api/telemetry<br>(讀取盤面與日誌)"]
        API_Shot["POST /api/test-shot<br>(單發聚能測試)"]
    end

    subgraph Shared["本地高速共享狀態層"]
        CfgFile[("config.json<br>(每回合熱載入)")]
        TelFile[("telemetry.json +<br>latest_board.jpg")]
    end

    subgraph Worker["背景刷關引擎 (farm_373.py / ms_pilot)"]
        Loop["戰鬥與導航主迴圈<br>(唯一持有 iPhone MCP 鎖)"]
    end

    Sliders & Controls --> API_Config --> CfgFile
    CfgFile -. "每回合出射前讀取 (0延遲生效)" .-> Loop
    Loop -- "每回合寫入座標與盤面截圖" --> TelFile
    TelFile --> API_State --> Canvas
```

---

## 3. 核心功能模組規格 (Functional Requirements)

### P0：即時盤面視覺透視鏡 (Live Vision Overlay Canvas)
- **功能描述**：左側面板顯示最新的遊戲畫面，並在 HTML5 `<canvas>` 上自動繪製 AI 的「大腦視覺圖層」：
  - **戰場有效邊界框**：虛線標示 $0.17 \le y \le 0.68$（過濾頂部 UI 與底部牌組）。
  - **所有識別到的彈珠 (`1st` ~ `4th`)**：標示座標與文字標籤。
  - **當前發射球 (Active Shooter)**：以 **亮綠色雙層光圈** 標出起點 $(a_x, a_y)$。
  - **當前鎖定目標 (Target Ally, 如五條悟)**：以 **亮紫色準星** 標出終點 $(t_x, t_y)$。
  - **發射向量與反向拉射線**：畫出 **紅色實線箭頭**（預計飛行方向）與 **黃色虛線**（手指實際反向拖曳軌跡）。

### P0：聚能射擊（Gauge Shot）毫秒級滑桿與熱更新面板
- **功能描述**：
  - 提供 **1 號位 (`1st`)、2 號位 (`2nd`)、3 號位 (`3rd`)、4 號位 (`4th`)** 四組獨立滑桿與數字輸入框（範圍 `100 ms` ～ `1200 ms`，步進 `10 ms`）。
  - 提供 **「一鍵同步給所有聚能角色（1/3/4號位）」** 快捷鈕：一旦觀察到某個毫秒數（例如 `380ms`）百發百中，按一下即可將 1、3、4 號位全部鎖定為該數值。
  - 提供 **「拉射力道半徑 (`pull_len`)」** 滑桿（範圍 `0.12` ～ `0.26`，預設 `0.18`）與 **「起手按壓 (`hold_ms`)」** 滑桿（預設 `30ms`）。
  - **熱更新機制**：滑桿放開瞬間自動儲存至 `config.json`，正在運行的刷關腳本於 **下一回合出射前立即套用新毫秒數**，完全不需重啟腳本！

### P0：戰術目標與刷關道具開關 (Tactical & Farming Toggles)
- **優先碰撞角色選擇器 (Priority Target Slot)**：
  - 單選按鈕：`[不指定 (最近隊友)]` / `[1st]` / **`[2nd (五條悟 - 預設)]`** / `[3rd]` / `[4th]`。
- **刷關自動化開關**：
  - `[v] 自動啟用 2100 徽章「寶箱＋2」`（含橘光像素防呆）
  - `[v] 體力不足自動使用「體力罐」`（嚴格零寶珠保護）
  - `[v] Boss 關自動施放 Strike Shot (SS)`
  - `[ ] 暫停出射 (Pause Combat)`：勾選後腳本會在當前畫面原地待命，方便玩家隨時介入或觀察。

### P1：單發聚能校準測試器 (Single-Shot Calibrator)
- 當背景腳本處於「暫停」或未運行時，玩家可在控制台點擊 **「🎯 立即依當前滑桿射擊一發」**，系統直接向手機發送一次拉射並回傳結果，讓玩家在 5 秒內就能肉眼校準出完美聚能毫秒數。

---

## 4. 資料結構規格 (JSON Schema)

### 4.1 `config.json` (控制台寫入 $\to$ 腳本每回合讀取)
```json
{
  "quest_keywords": ["373", "奇蹟魔術", "奇蹟時刻"],
  "priority_target_slot": 2,
  "gauge_hold_ms": 30,
  "pull_length": 0.18,
  "slot_duration_ms": {
    "1": 320,
    "2": 150,
    "3": 380,
    "4": 440
  },
  "enable_extra_chest": true,
  "allow_stamina_cans": true,
  "auto_strike_shot": true,
  "paused": false
}
```

### 4.2 `telemetry.json` (腳本每回合寫入 $\to$ 控制台即時渲染)
```json
{
  "timestamp": 1761385800.0,
  "run_idx": 1,
  "turn_count": 3,
  "active_slot": 3,
  "active_pos": [0.58, 0.48],
  "target_slot": 2,
  "target_desc": "Slot 2 五條悟 (0.38, 0.52)",
  "target_pos": [0.38, 0.52],
  "launch_vector": [-0.98, 0.20],
  "drag_coords": [0.50, 0.50, 0.676, 0.464],
  "gauge_duration_ms": 380,
  "visible_balls": [
    {"raw": "2nd", "slot": 2, "x": 0.38, "y": 0.52},
    {"raw": "4th", "slot": 4, "x": 0.76, "y": 0.41}
  ],
  "recent_logs": [
    "[Turn 3] Active=Slot 3 -> Slot 2 五條悟 | Gauge=380ms"
  ]
}
```
