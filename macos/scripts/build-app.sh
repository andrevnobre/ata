#!/bin/bash
# Builds Ata.app (menu bar app) and installs it to ~/Applications.
set -euo pipefail
cd "$(dirname "$0")/.."
REPO="$(cd .. && pwd)"
DEST="${DEST:-$HOME/Applications}"
APP="$DEST/Ata.app"

swift build -c release
BIN="$(swift build -c release --show-bin-path)"

# Quit a running copy before replacing it.
osascript -e 'tell application id "io.github.andrevnobre.ata" to quit' 2>/dev/null || true

rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS"
cp "$BIN/AtaBar" "$APP/Contents/MacOS/AtaBar"
sed "s|__ATA_SCRIPT__|$REPO/bin/ata|" Resources/Info.plist > "$APP/Contents/Info.plist"

# Ad-hoc signature. With a Developer ID you'd sign with it instead and keep
# permissions across rebuilds.
codesign --force --sign "${SIGN_IDENTITY:--}" "$APP"

echo "Installed $APP"
echo "Open it with: open \"$APP\""
