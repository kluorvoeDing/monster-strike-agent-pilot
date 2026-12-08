# EXTRA CHANCE 真實畫面（2026-12-08 11:01，iPhone 7 A28 追憶書庫 lib_dw 過關後）

iPhone 7 遊戲座標＝整個截圖（rect 0,0,1,1），`.json` 是 `ms.core.devices.vision_ocr` 對 `.png` 的原始輸出（連跑 3 次結果相同）。

| 檔案 | 原始截圖 | 畫面 |
|---|---|---|
| 01_super_rare_anim | `.debug_captures/bond/iphone7/1208-110145_unknown.png` | 「超級稀有」掉落動畫，還沒有視窗（腳本點 (0.5, 0.8) 跳過） |
| 02_extra_chance_connecting | `.debug_captures/bond/iphone7/1208-110147_stop.png` | EXTRA CHANCE！南星崩落〔挑戰 (0.312, 0.642)〕〔放棄〕，下方疊「連線中」(0.421, 0.777) |
| 03_extra_chance_connecting_persist | `.debug_captures/bond/iphone7/1208-131744_stop.png` | 13:17 同關第二次：EXTRA CHANCE！大江山的朱鬼退治〔挑戰 (0.311, 0.642)〕〔放棄〕，「連線中」(0.420, 0.777) 等了 8 張（約 15 秒）沒消失就停。右鈕讀成 **「从葉」**(0.687, 0.642)，原本 `give_up_button` 找不到；改成也認「2 字＋第 2 字棄／葉／莱＋與挑戰左右對稱（0.311+0.687≈1）」後認得出（連跑 3 次內容相同，只有 key 順序不同） |

重點：右鈕「放棄」被讀成 **「放莱」**(0.685, 0.641)，原本的完整比對 `find(items, "放棄")` 找不到，第一張就停（沒有點）。
測試 `tools/test_event_nav.py` 另外用「拿掉連線中那一項」的手動重建版本驗證點擊落點（測試裡有註明）。
按了「放棄」之後的下一個畫面還沒有真實截圖。
