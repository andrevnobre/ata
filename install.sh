#!/bin/bash
# Installs ata: dependencies, Whisper models, the `ata` CLI, Ata.app, and a
# second brain folder. Safe to re-run.
set -euo pipefail
cd "$(dirname "$0")"
REPO="$(pwd)"
MODELS="$HOME/.local/share/ata/models"
BRAIN="${ATA_BRAIN:-$HOME/second-brain}"

step() { printf "\n\033[1m==> %s\033[0m\n" "$1"; }

step "Checking macOS and Apple Silicon"
[[ "$(uname -m)" == "arm64" ]] || echo "warning: not Apple Silicon; local transcription will be slow"
python3 -c 'import platform,sys; v=tuple(map(int,platform.mac_ver()[0].split(".")[:2])); sys.exit(0 if v>=(14,2) else 1)' \
  || { echo "ata needs macOS 14.2 or newer (Core Audio process taps)"; exit 1; }

step "Installing ffmpeg and whisper.cpp (Homebrew)"
command -v brew >/dev/null || { echo "install Homebrew first: https://brew.sh"; exit 1; }
for pkg in ffmpeg whisper-cpp; do brew list "$pkg" >/dev/null 2>&1 || brew install "$pkg"; done

step "Downloading Whisper models to $MODELS"
mkdir -p "$MODELS"
fetch() {
  [[ -f "$MODELS/$2" ]] && { echo "$2 already present"; return; }
  curl -L --fail -o "$MODELS/$2.part" "$1/$2" && mv "$MODELS/$2.part" "$MODELS/$2"
}
fetch https://huggingface.co/ggerganov/whisper.cpp/resolve/main ggml-large-v3-turbo-q5_0.bin
fetch https://huggingface.co/ggml-org/whisper-vad/resolve/main ggml-silero-v5.1.2.bin

step "Installing speaker separation (sherpa-onnx, in its own virtualenv)"
VENV="$HOME/.local/share/ata/venv"
[[ -x "$VENV/bin/python" ]] || python3 -m venv "$VENV"
"$VENV/bin/pip" install -q --upgrade pip
"$VENV/bin/pip" install -q sherpa-onnx numpy
SHERPA=https://github.com/k2-fsa/sherpa-onnx/releases/download
[[ -f "$MODELS/sherpa-onnx-pyannote-segmentation-3-0/model.onnx" ]] \
  || curl -L --fail "$SHERPA/speaker-segmentation-models/sherpa-onnx-pyannote-segmentation-3-0.tar.bz2" | tar xj -C "$MODELS"
fetch "$SHERPA/speaker-recongition-models" wespeaker_en_voxceleb_resnet34_LM.onnx

step "Building the recorder and Ata.app"
./macos/scripts/build-app.sh

step "Installing the ata CLI to ~/.local/bin"
mkdir -p "$HOME/.local/bin"
ln -sf "$REPO/bin/ata" "$HOME/.local/bin/ata"
[[ ":$PATH:" == *":$HOME/.local/bin:"* ]] || echo "add ~/.local/bin to your PATH"

step "Setting up the second brain at $BRAIN"
mkdir -p "$BRAIN/reunioes/audio" "$BRAIN/pessoas"
[[ -f "$BRAIN/CLAUDE.md" ]] || cp templates/second-brain-CLAUDE.md "$BRAIN/CLAUDE.md"
[[ -f "$BRAIN/.gitignore" ]] || printf ".ata/\nreunioes/audio/\n" > "$BRAIN/.gitignore"

command -v claude >/dev/null || echo "note: Claude Code CLI not found; notes will have the transcript but no summary"

step "Done"
echo "Open the app:   open ~/Applications/Ata.app"
echo "Or record from the terminal:   ata \"Meeting title\""
