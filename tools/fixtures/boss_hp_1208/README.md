# boss_hp_1208：上方紫色大血條讀值回歸（2026-12-08）

- 來源：全部從 `.debug_captures/shots/<裝置>/<run>_<NNN>_<before|after|end>.jpg` **複製**（原檔未動），檔名改成 `<裝置>_<原檔名>`。
  裝置是 iPhone 8／iPhone 7（750x1334 全畫面）、iPad（1200x838，照 `devices.PROFILES["ipad"]["rect"]` 裁切）。
- `tools/test_boss_hp.py` 用這些圖測 `ms/battle/boss_hp.py`；期望值是寫測試時逐張看圖確認過的讀值（比例容差 ±0.01）。

| 檔案 | 內容 | 期望 |
|---|---|---|
| iphone8_20261205-173600_007_before | BOSS 條黃、右邊黑（lib_notrap 第 6 波） | yellow 0.790 high |
| iphone7_20261204-090204_006_end | BOSS 條青、右邊綠 | cyan 0.792 high |
| ipad_20261208-140422_008_before | BOSS 條綠、右邊黃（lib_warp） | green 0.360 high |
| ipad_20261208-140852_017_end | BOSS 條青、右邊綠 | cyan 0.812 high |
| ipad_20261208-120715_004_after | 開場外框放大動畫（軌道位置沒變） | yellow 0.566 high |
| iphone8_20261205-234959_007_after | 殘血時扣掉的部分閃暗紅（曾誤判成不認得的顏色） | yellow 0.193 |
| iphone8_20261205-153429_005_end | 黃 → 亮紅（剛扣血動畫）→ 暗紅 | yellow 0.036 low |
| iphone7_20261204-090204_020_end | 整條暗紅（這一段已打光、條還沒消失） | ratio 0.0、layer None |
| iphone8_20261206-053200_002_after | ENEMY 條（中頭目） | read → None；allow_enemy → ENEMY 0.840 |
| iphone7_20261204-090204_011_end | BOSS 段打完、畫面沒有大血條 | read → None；cleared → True |
| iphone8_20261206-000348_006_before／_end | 友情（combo）一發把這一段打光：前 green 1.0、停球後血條消失（BATTLE 6→7） | damage unknown；cleared(end) True |
| iphone8_20261205-201012_007_before／_end | 真實部分扣血：青 1.0 → 0.8455 | damage ok、drop 0.1545 |
| iphone7_20261208-140846_008_end | 紫色漩渦特效蓋住血條（有外框但讀不到） | read → None；cleared → False |

- 合成遮擋（不另存檔，測試裡在 `iphone8_20261205-173600_007_before` 的陣列上畫）：白色方塊蓋住填色中段、彩色方塊蓋住白線，都要回 None。
  這是手動合成，只補「真圖遮擋」只有 1 張的不足，不能單靠它。
