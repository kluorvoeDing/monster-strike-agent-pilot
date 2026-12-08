# 體力回復視窗（2026-12-08）

紅線 2 的離線測試素材。檔案都是「手動重建（AGENTS §2）」，不能單靠它們；判斷以真圖
`tools/fixtures/bond/ipad_stamina.vision.json`（+png，2026-11-05 iPad 體力回復視窗，持有數 807 個）為主。

| 檔案 | 怎麼來的 | 用途 |
| --- | --- | --- |
| `iphone_stamina.rebuilt.json` | 真圖 ipad_stamina 套 iPad 遊戲範圍換成遊戲座標（0～1），原字不改。iPhone 的遊戲範圍是整個畫面，所以直接當 iPhone 版面用。**位置沒有在 iPhone 量過** | iPhone 7／8／主手機的體力不足 → 點體力罐 |
| `orb_stamina.rebuilt.json` | 從上一個檔把「體力罐」字樣換成「寶珠」（說明、按鈕、持有數），拿掉觀看廣告與會員說明。沒有寶珠回體力的真圖 | 寶珠回體力的視窗 → 一律停、不點 |
| `mixed_can_orb.rebuilt.json` | 從第一個檔把說明改成「消耗體力罐或寶珠1個」、觀看廣告鈕換成「寶珠」。假設的混合版面 | 體力框上有寶珠字樣 → 停，不點「體力罐」 |

持有數 0、讀不到、彈窗裡有「商店」等變化，在測試裡從 `iphone_stamina.rebuilt.json` 改字產生（測試名稱註明「改過文字」）。
接關（寶珠全員復活）用真圖 `tools/fixtures/training/live1119/iphone7_continue_orbs.vision.json`。

每個 json 是 `{"rebuilt": 說明, "items": [...]}`，items 已是遊戲座標。
