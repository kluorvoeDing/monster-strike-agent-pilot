# ss_boss_1222：自動 SS 的 BOSS 戰判定（看上方血條）

全部從 `.debug_captures/shots/` 的真實出手前截圖轉存 JPG q85（畫素尺寸不變），`.vision.json` 是對轉存後的圖跑 `msctl/build/ocr` 的原始輸出。
`tools/test_ss_boss_bar.py` 用。

| 檔案 | 來源 | 內容 |
|---|---|---|
| ipad_boss_garbled_ok1 | ipad/20261222-112838_009_before | BOSS 條、第 1 顆 OK 亮；BOSS 字讀成亂字，當時漏放 SS |
| iphone8_boss_ok1 | iphone8/20261222-103615_009_before | 同一關、BOSS 條、第 1 顆 OK 亮；當時有放。這份 JPG 的文字也讀不到 BOSS |
| ipad_enemy_ok2 | ipad/20261211-050922_003_before | 中頭目波（ENEMY 條）、第 2 顆 OK 亮；smart 的盤面有 boss=True，當時誤放 SS |
| ipad_mob_nobar | ipad/20261222-112838_006_before | 小怪波、沒有大血條 |
| iphone7_enemy_bar_hidden | iphone7/20261211-022238_002_before | 中頭目波（BATTLE 3；下一波才是 BOSS 條），上方血條被聚能條蓋住；smart 的盤面有 boss=True |
| iphonexs_boss／iphonexs_boss2 | iphonexs/20261216-135404_020_before／092739_013_before | XS BOSS 條，BOSS 字都讀不到（只用條種，不用這場的 ms 欄位） |
| iphonexs_enemy／iphonexs_enemy2 | iphonexs/20261216-145427_003_before／134538_005_before | XS ENEMY 條 |
| iphonexs_boss_purple／iphonexs_enemy_odd_fill | iphonexs/20261216-135404_011_before／133757_006_before | XS 的 BOSS／ENEMY 條，填色偏紫／偏灰，`explain` 認不得填色（條種照樣要讀得到） |
