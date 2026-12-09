#!/bin/bash
# Retakes the window screenshots in docs/images/ from a made-up second brain
# (scripts/demo-brain.py), in light and dark, with headless Chrome. Nothing here reads
# your own second brain or config: it runs with a throwaway HOME.
set -euo pipefail
cd "$(dirname "$0")/.."
CHROME="${CHROME:-/Applications/Google Chrome.app/Contents/MacOS/Google Chrome}"
PORT="${PORT:-8797}"
WORK="$(mktemp -d)"
trap 'kill $SERVER 2>/dev/null; wait $SERVER 2>/dev/null; rm -rf "$WORK"' EXIT

mkdir -p "$WORK/home" docs/images
HOME="$WORK/home" python3 scripts/demo-brain.py "$WORK/home/second-brain" >/dev/null
HOME="$WORK/home" ATA_BRAIN="$WORK/home/second-brain" ATA_OWNER="Alex Morgan" ATA_UI_LANG=en \
  bin/ata serve --port "$PORT" --no-browser >/dev/null 2>&1 &
SERVER=$!
sleep 2

MEETING=$(ls "$WORK/home/second-brain/meetings" | grep incident-review | sed 's/\.md$//')
shoot() {  # name, page
  for theme in light dark; do
    pref=$([[ $theme == dark ]] && echo 0 || echo 1)
    "$CHROME" --headless=new --disable-gpu --hide-scrollbars --force-device-scale-factor=2 \
      --window-size=1280,860 --virtual-time-budget=4000 --blink-settings=preferredColorScheme=$pref \
      --screenshot="docs/images/$1-$theme.png" "http://127.0.0.1:$PORT/$2" >/dev/null 2>&1
  done
  echo "✓ docs/images/$1-{light,dark}.png"
}
shoot people "#/"
shoot person "#/pessoa/priya-shah"
shoot meeting "#/reuniao/$MEETING"
shoot review "#/rever"
shoot commitments "#/compromissos"
shoot team "#/time/payments"
