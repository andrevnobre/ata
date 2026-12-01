#!/bin/bash
# Installs ata from a clone of the repo: dependencies, models, the `ata` command,
# the second brain folder, and Ata.app (built from source). Safe to re-run.
set -euo pipefail
cd "$(dirname "$0")"

./scripts/setup-deps.sh

printf "\n\033[1m==> %s\033[0m\n" "Building the recorder and Ata.app"
./macos/scripts/build-app.sh

echo
echo "Open the app:   open ~/Applications/Ata.app"
echo "Or record from the terminal:   ata \"Meeting title\""
