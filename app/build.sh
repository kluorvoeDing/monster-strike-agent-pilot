#!/bin/bash
# 編譯「怪物彈珠指揮艙.app」並安裝到 ~/Applications。
#   bash build.sh          編譯 + 安裝
#   bash build.sh --open   編譯 + 安裝 + 開啟
set -eu
cd "$(dirname "$0")"
NAME="怪物彈珠指揮艙"
APP="build/$NAME.app"
DEST="$HOME/Applications/$NAME.app"

rm -rf "$APP" build/AppIcon.iconset
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cat > "$APP/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleIdentifier</key><string>com.openclaw.ms-console</string>
    <key>CFBundleName</key><string>怪物彈珠指揮艙</string>
    <key>CFBundleDisplayName</key><string>怪物彈珠指揮艙</string>
    <key>CFBundleExecutable</key><string>MSConsole</string>
    <key>CFBundleIconFile</key><string>AppIcon</string>
    <key>CFBundlePackageType</key><string>APPL</string>
    <key>CFBundleShortVersionString</key><string>0.1</string>
    <key>CFBundleVersion</key><string>1</string>
    <key>LSMinimumSystemVersion</key><string>14.0</string>
    <key>NSHighResolutionCapable</key><true/>
    <key>NSAppTransportSecurity</key><dict><key>NSAllowsLocalNetworking</key><true/></dict>
</dict>
</plist>
PLIST
python3 make_icon.py "build/AppIcon.icns"
cp build/AppIcon.icns "$APP/Contents/Resources/AppIcon.icns"
swiftc -O -o "$APP/Contents/MacOS/MSConsole" Sources/main.swift
# 用固定的開發者憑證簽名：第一次開啟時 macOS 會問「存取文件檔案夾」，按允許後
# 重新編譯也不用再問。沒有憑證就退回 ad-hoc（每次重編譯都要再允許一次）。
ID=$(security find-identity -v -p codesigning 2>/dev/null | awk -F'"' '/Apple Development/{print $2; exit}')
if [ -n "$ID" ] && codesign -s "$ID" --force "$APP" 2>/dev/null; then
    echo "已簽名：$ID"
else
    codesign -s - --force "$APP"
    echo "已用 ad-hoc 簽名"
fi

rm -rf "$DEST"
mkdir -p "$HOME/Applications"
cp -R "$APP" "$DEST"
echo "已安裝：$DEST"
[ "${1:-}" = "--open" ] && open "$DEST"
exit 0
