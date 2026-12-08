#!/bin/bash
# Installs what ata needs besides the app itself: ffmpeg and whisper.cpp (Homebrew),
# the Whisper and voice models, the speaker separation virtualenv, the `ata` command
# and the second brain folder. Safe to re-run; used by install.sh and by Ata.app's
# "Concluir instalação…" (from inside the app bundle).
set -euo pipefail
HERE="$(cd "$(dirname "$0")/.." && pwd)"   # repo root, or Ata.app/Contents/Resources/ata
MODELS="$HOME/.local/share/ata/models"
VENV="$HOME/.local/share/ata/venv"
BRAIN="${ATA_BRAIN:-$HOME/second-brain}"

step() { printf "\n\033[1m==> %s\033[0m\n" "$1"; }

step "Checking macOS"
[[ "$(uname -m)" == "arm64" ]] || echo "warning: not Apple Silicon; local transcription will be slow"
/usr/bin/python3 -c 'import platform,sys; v=tuple(map(int,platform.mac_ver()[0].split(".")[:2])); sys.exit(0 if v>=(14,2) else 1)' \
  || { echo "ata needs macOS 14.2 or newer (Core Audio process taps)"; exit 1; }

step "Installing ffmpeg and whisper.cpp (Homebrew)"
for b in /opt/homebrew/bin/brew /usr/local/bin/brew; do [[ -x "$b" ]] && eval "$("$b" shellenv)"; done
command -v brew >/dev/null || { echo "Install Homebrew first (https://brew.sh), then run this again."; exit 1; }
for pkg in ffmpeg whisper-cpp; do brew list "$pkg" >/dev/null 2>&1 || brew install "$pkg"; done

step "Downloading models to $MODELS (~1 GB, once)"
mkdir -p "$MODELS"
fetch() {
  [[ -f "$MODELS/$2" ]] && { echo "$2 already present"; return; }
  curl -L --fail -o "$MODELS/$2.part" "$1/$2" && mv "$MODELS/$2.part" "$MODELS/$2"
}
fetch https://huggingface.co/ggerganov/whisper.cpp/resolve/main ggml-large-v3-turbo-q5_0.bin
fetch https://huggingface.co/ggml-org/whisper-vad/resolve/main ggml-silero-v5.1.2.bin

step "Installing speaker separation (sherpa-onnx, in its own virtualenv)"
[[ -x "$VENV/bin/python" ]] || /usr/bin/python3 -m venv "$VENV"
"$VENV/bin/pip" install -q --upgrade pip
"$VENV/bin/pip" install -q sherpa-onnx numpy
SHERPA=https://github.com/k2-fsa/sherpa-onnx/releases/download
[[ -f "$MODELS/sherpa-onnx-pyannote-segmentation-3-0/model.onnx" ]] \
  || curl -L --fail "$SHERPA/speaker-segmentation-models/sherpa-onnx-pyannote-segmentation-3-0.tar.bz2" | tar xj -C "$MODELS"
fetch "$SHERPA/speaker-recongition-models" wespeaker_en_voxceleb_resnet34_LM.onnx

step "Installing the ata command to ~/.local/bin"
mkdir -p "$HOME/.local/bin"
ln -sf "$HERE/bin/ata" "$HOME/.local/bin/ata"
[[ ":$PATH:" == *":$HOME/.local/bin:"* ]] || echo "add ~/.local/bin to your PATH to use 'ata' in a terminal"

step "Setting up the second brain at $BRAIN"
mkdir -p "$BRAIN/meetings/audio" "$BRAIN/people"
# AGENTS.md: how an agent should read the folder; CLAUDE.md imports it for Claude Code.
# (An existing brain without AGENTS.md gets it from `ata` itself, keeping its CLAUDE.md's text.)
[[ -e "$BRAIN/AGENTS.md" || -e "$BRAIN/CLAUDE.md" ]] || {
  cp "$HERE/templates/second-brain-AGENTS.md" "$BRAIN/AGENTS.md"
  printf '@AGENTS.md\n' > "$BRAIN/CLAUDE.md"
}
[[ -f "$BRAIN/.gitignore" ]] || printf ".ata/\nmeetings/audio/\n.DS_Store\n" > "$BRAIN/.gitignore"

command -v claude >/dev/null || echo "note: Claude Code (claude) not found: summaries need it, or another LLM (ATA_LLM_PROVIDER: anthropic, openai, ollama; see README). https://claude.com/claude-code"

step "Done"
