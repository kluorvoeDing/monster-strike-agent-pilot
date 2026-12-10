# 果實欄（2026-12-11）：SS 的 OK 蓋住圓牌時，看卡片左下角果實欄圓框有沒有上移 12 px

原圖在 `.debug_captures/shots/<裝置>/`、`.debug_captures/bond/<裝置>/`（JPG q85 重存；`.vision.json` 是原圖的 Mac Vision OCR）。

- `*_ok_active_slotK`：第 K 張是 OK（圓牌認不出）而且正在輪到它 → `TurnReader.read` 回 `(K, "果實欄")`。
  iphone8／iphone7 是越獄機，main16pm／ipad 不是。
- `*_ok_idle_slotK_turnJ`：第 K 張是 OK、沒有輪到它；第 J 張圓牌浮起 → 回 `(J, "圓牌")`，第 K 張是 `("down", …, "果實欄")`。
