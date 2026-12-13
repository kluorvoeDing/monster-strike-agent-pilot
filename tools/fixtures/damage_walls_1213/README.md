# 傷害壁逐面標註（2026-12-13）

給 `tools/test_traps_v3.py` 的 terrain.complete_walls 用。

- 9 張 JPG：四台出手前截圖（重壓 q85，整張、沒有裁切；training 那張取自 `ml_work/dataset_v3`），`labels.json` 的 `frames` 寫哪幾面牆有傷害壁。
  挑的是難的：BOSS 血條遮住上牆（iphone8 234007_006、iphone7 020643_001、ipad 023342_002）、參考牆被擋掉三成（iphone8 022706_002、004742_002，
  第一版在這兩張各多認一面）、左右都是（ipad 002415_001）、同一關但這一波沒有傷害壁（ipad 011631_001）、沒有傷害壁的關卡＋滿場白光（main16pm 020717_004）、
  綠火牆配草地、只有左牆是真的（iphone7 084052_003，沒有對比條件時會多認上牆）。
- `labels`：234 張的人工標註（逐面看原解析度牆帶）。`file` 是 `.debug_captures/shots/` 底下的路徑，圖沒有另存。`split`：`tune` 126 張拿來定門檻；
  `val` 90 張在參數定案後才標、沒拿來調；`neg` 18 張是沒有傷害壁的 xmas_santathese。看過的傷害壁全部是整面牆。
