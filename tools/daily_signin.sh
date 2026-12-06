#!/bin/zsh
# ※ 2026-11-29 起 launchd 改呼叫 ~/Library/Scripts/ms_daily_signin.sh（launchd 讀不到「文件」資料夾）；這份留著手動用。
# 每天早上 5:00 由 launchd（~/Library/LaunchAgents/com.openclaw.ms-daily-signin.plist）呼叫：
# 透過指揮艙的 /api/gacha/start 在 iPhone 8 跑簽到＋抽轉蛋＋領獎（使用者 2026-11-28 要求）。
# 走指揮艙 API 而不是直接跑腳本：同一套「活動結束就不跑」「手機被別的腳本占用就不跑」檢查，日誌也寫在同一個 gacha_signin.log。
LOG="$(dirname "$0")/../gacha_signin.log"
URL="http://127.0.0.1:8765"
stamp() { date "+[%Y-%m-%d %H:%M:%S]"; }

if ! curl -s -m 3 "$URL/" >/dev/null; then
  open "$HOME/Applications/怪物彈珠指揮艙.app"          # 指揮艙沒開：先開起來
  for i in {1..30}; do curl -s -m 2 "$URL/" >/dev/null && break; sleep 2; done
fi
resp=$(curl -s -m 10 -X POST -H 'Content-Type: application/json' \
  -d '{"phones":["iphone8"],"draw":true,"rewards":true}' "$URL/api/gacha/start")
echo "$(stamp) 每日自動簽到（launchd 5:00）：$resp" >> "$LOG"
