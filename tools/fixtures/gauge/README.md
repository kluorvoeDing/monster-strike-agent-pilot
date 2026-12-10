# gauge：放手後聚能條像素判讀（2026-12-11）

- 來源：2026-12-11 清晨活動關卡實戰（四台同場），放手後那一張驗證圖 `.debug_captures/bond/<裝置>/gauge.png` 的副本
  （檔名 `<裝置>_<檔案時間 epoch>`），轉成 JPG q85；另 3 張是 `.debug_captures/shots/<裝置>/<run>_<NNN>_<kind>.jpg`（原檔 q92）重新存成 q85。
- `.vision.json`：`devices.vision_ocr` 的輸出（截圖座標，同其他 fixture）。實戰截圖的那 8 張用**原始 PNG**辨識（和實戰時 OCR 看到的一樣；
  JPG 會把 iPhone 7 的「HP」讀成「HD」）；shots 的 3 張用原檔（q92 JPG）辨識。
- `tools/test_gauge.py` 第 7 節用這些圖測 `ms/battle/gauge.bar_state` 和 `finish`。

| 檔案 | 畫面 | bar_state | 量到的（JPG） | finish |
|---|---|---|---|---|
| main16pm_1796937555 | 05:19:15 成功；OCR 讀成 FEANTTASTICO，當時記成失敗 | full | 填 1.00、金 1.00、橘 1.00、寶石粉紅 (248,52,171) | ok |
| main16pm_1796937466 | 成功 | full | 同上 | ok |
| ipad_20261210-023010_001_after | 滿格但寶石紅 | full | 填 1.00、寶石紅 (231,53,51) | ok |
| iphone7_1796937149 | 失敗 | empty | 填 0.00、金 1.00、橘 0.92、寶石紅 (239,47,64) | miss |
| iphone7_1796937539 | 失敗（OCR 讀不到 HP／BATTLE） | empty | 填 0.00、橘 0.91、寶石紅 (229,47,46) | unknown（畫面健康守門） |
| main16pm_20261211-020717_001_after | 停在半路 | partial | 填 0.62、寶石紅 (212,45,45) | miss |
| iphone8_1796937506 | 角色沒有聚能能力（BOSS 血條） | none | 橘 0.00、寶石位置 (66,32,66) | na |
| iphone8_1796937190 | 小怪波，最上方沒有條 | none | 橘 0.00 | na |
| ipad_1796937523 | 角色沒有聚能能力（BOSS 血條） | none | 橘 0.00、寶石位置 (77,40,79) | na |
| ipad_1796937206 | 小怪波，最上方沒有條 | none | 橘 0.00 | na |
| main16pm_20261211-022928_003_before | BOSS 黃綠血條 | none | 金 0.49（黃血條沾到）、橘 0.00 | na |
