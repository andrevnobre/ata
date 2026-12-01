#!/bin/bash
# Builds a self-contained Ata.app and packs it into dist/Ata-<version>.dmg.
#
# For other people to open it without warnings it must be signed with a Developer ID
# and notarized (Apple Developer Program):
#   xcrun notarytool store-credentials ata-notary --apple-id … --team-id … --password <app-specific>
#   SIGN_IDENTITY="Developer ID Application: Your Name (TEAMID)" NOTARY_PROFILE=ata-notary ./make-dmg.sh
# Without them you get an ad-hoc signed dmg: fine for testing, but macOS will say
# the app "can't be opened" until the user right-clicks → Open.
set -euo pipefail
cd "$(dirname "$0")/.."
VERSION="$(/usr/libexec/PlistBuddy -c 'Print CFBundleShortVersionString' Resources/Info.plist)"
DIST="$(cd .. && pwd)/dist"
STAGE="$DIST/stage"
DMG="$DIST/Ata-$VERSION.dmg"

rm -rf "$STAGE" "$DMG"
mkdir -p "$STAGE"
BUNDLE=1 DEST="$STAGE" ./scripts/build-app.sh
ln -s /Applications "$STAGE/Applications"
hdiutil create -quiet -volname "Ata $VERSION" -srcfolder "$STAGE" -format UDZO -ov "$DMG"
rm -rf "$STAGE"

if [[ -n "${SIGN_IDENTITY:-}" && "${SIGN_IDENTITY}" != "-" ]]; then
  codesign --force --timestamp --sign "$SIGN_IDENTITY" "$DMG"
  if [[ -n "${NOTARY_PROFILE:-}" ]]; then
    xcrun notarytool submit "$DMG" --keychain-profile "$NOTARY_PROFILE" --wait
    xcrun stapler staple "$DMG"
  fi
fi
echo "Built $DMG"
