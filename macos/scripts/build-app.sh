#!/bin/bash
# Builds Ata.app (menu bar app).
#
#   ./build-app.sh                  dev build: installs to ~/Applications, runs this repo's bin/ata
#                                   (edits to the Python code take effect without rebuilding)
#   BUNDLE=1 DEST=dir ./build-app.sh   self-contained app: bin/, web/ and the setup script inside
#                                   the bundle, for distribution (see make-dmg.sh)
#   SIGN_IDENTITY="Developer ID Application: …"   sign for distribution (hardened runtime);
#                                   default is an ad-hoc signature, fine for your own Mac
set -euo pipefail
cd "$(dirname "$0")/.."
REPO="$(cd .. && pwd)"
DEST="${DEST:-$HOME/Applications}"
APP="$DEST/Ata.app"
IDENTITY="${SIGN_IDENTITY:--}"

swift build -c release
BIN="$(swift build -c release --show-bin-path)"

# Replacing the installed app: quit the running copy first.
if [[ "$DEST" == "$HOME/Applications" || "$DEST" == "/Applications" ]]; then
  osascript -e 'tell application id "io.github.andrevnobre.ata" to quit' 2>/dev/null || true
fi

rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp "$BIN/AtaBar" "$APP/Contents/MacOS/AtaBar"

if [[ "${BUNDLE:-0}" == "1" ]]; then
  # Everything the app runs, inside the bundle (no repo needed on the user's Mac).
  R="$APP/Contents/Resources/ata"
  mkdir -p "$R/bin" "$R/scripts" "$R/macos/.build/out/Products/Release"
  cp "$REPO"/bin/ata "$REPO"/bin/ata-diarize "$REPO"/bin/ata_server.py "$REPO"/bin/ata_llm.py "$REPO"/bin/ata_search.py "$REPO"/bin/ata_i18n.py "$R/bin/"
  cp -R "$REPO/web" "$REPO/templates" "$R/"
  cp "$REPO/scripts/setup-deps.sh" "$R/scripts/"
  cp "$BIN/ata-rec" "$R/macos/.build/out/Products/Release/ata-rec"  # for `ata` in a terminal
  SCRIPT="@bundle/ata/bin/ata"
else
  SCRIPT="$REPO/bin/ata"
fi
sed "s|__ATA_SCRIPT__|$SCRIPT|" Resources/Info.plist > "$APP/Contents/Info.plist"

if [[ "$IDENTITY" == "-" ]]; then
  # Ad-hoc: fine on this Mac, but macOS may ask for permissions again after each rebuild.
  codesign --force --sign - "$APP"
else
  # Inner executables first, then the app, with the hardened runtime notarization requires.
  if [[ "${BUNDLE:-0}" == "1" ]]; then
    codesign --force --options runtime --timestamp --sign "$IDENTITY" "$R/macos/.build/out/Products/Release/ata-rec"
  fi
  codesign --force --options runtime --timestamp --entitlements Resources/Ata.entitlements --sign "$IDENTITY" "$APP"
fi
codesign --verify --strict "$APP"

echo "Installed $APP"
echo "Open it with: open \"$APP\""
