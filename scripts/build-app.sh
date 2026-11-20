#!/usr/bin/env bash
# Builds Aside.app (the menu-bar launcher) and installs it in ~/Applications, so
# Spotlight / Raycast / Alfred find it: type "Aside", press Return.
# Re-run after pulling changes to the app itself; it only replaces the installed copy
# if something changed (replacing it makes macOS ask for permissions again).
set -euo pipefail
cd "$(dirname "$0")/.."
REPO="$(pwd)"
DEST="${ASIDE_APP_DIR:-$HOME/Applications}"
STAGE="build/Aside.app"

echo "Building..."
swift build -c release --package-path helper

if [ ! -f build/AppIcon.icns ] || [ scripts/make-icon.swift -nt build/AppIcon.icns ]; then
  rm -rf build/AppIcon.iconset
  mkdir -p build
  swift scripts/make-icon.swift build/AppIcon.iconset
  iconutil -c icns build/AppIcon.iconset -o build/AppIcon.icns
fi

rm -rf "$STAGE"
mkdir -p "$STAGE/Contents/MacOS" "$STAGE/Contents/Resources"
cp helper/.build/release/AsideApp "$STAGE/Contents/MacOS/Aside"
cp build/AppIcon.icns "$STAGE/Contents/Resources/AppIcon.icns"
cat > "$STAGE/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>Aside</string>
  <key>CFBundleDisplayName</key><string>Aside</string>
  <key>CFBundleIdentifier</key><string>local.aside</string>
  <key>CFBundleExecutable</key><string>Aside</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>1.0</string>
  <key>CFBundleVersion</key><string>1</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>LSMinimumSystemVersion</key><string>14.0</string>
  <key>LSUIElement</key><true/>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSMicrophoneUsageDescription</key><string>Aside transcribes your microphone on this Mac so it can answer questions about the call.</string>
  <key>NSAudioCaptureUsageDescription</key><string>Aside transcribes the call audio on this Mac so it can answer questions about the call.</string>
  <key>NSSpeechRecognitionUsageDescription</key><string>Aside can use on-device speech recognition to transcribe the call.</string>
  <key>NSAppTransportSecurity</key><dict><key>NSAllowsLocalNetworking</key><true/></dict>
  <key>AsideRepo</key><string>${REPO}</string>
</dict>
</plist>
PLIST
codesign --force --sign - --identifier local.aside "$STAGE" >/dev/null 2>&1
# Only the installed copy should show up in Spotlight.
trap 'rm -rf "$STAGE"' EXIT

mkdir -p "$DEST"
if [ -d "$DEST/Aside.app" ] && diff -rq "$STAGE" "$DEST/Aside.app" >/dev/null 2>&1; then
  echo "Aside.app in $DEST is already up to date."
  exit 0
fi
if pgrep -f "$DEST/Aside.app/Contents/MacOS/Aside" >/dev/null; then
  echo "Aside is running. Quit it first (menu-bar icon > Quit Aside), then run this again."
  exit 1
fi
rm -rf "$DEST/Aside.app"
ditto "$STAGE" "$DEST/Aside.app"
/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister -f "$DEST/Aside.app" || true
mdimport "$DEST/Aside.app" 2>/dev/null || true
echo "Installed $DEST/Aside.app. Open it from Spotlight: Cmd-Space, type Aside, Return."
