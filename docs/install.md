# Installing

## Requirements

- macOS 14.2+ on Apple Silicon
- Xcode Command Line Tools (`xcode-select --install`)
- [Homebrew](https://brew.sh)
- Optional, for summaries, briefings and *Ask*: an LLM. [Claude Code](https://claude.com/claude-code)
  (the default), an Anthropic or OpenAI API key (or any compatible API), or
  [Ollama](https://ollama.com) with a local model. See [LLMs and connectors](llm.md).

## From source

There are no prebuilt releases yet.

```bash
git clone https://github.com/andrevnobre/ata.git
cd ata
./install.sh
open ~/Applications/Ata.app
```

`install.sh` is safe to run again. It:

1. installs `ffmpeg` and `whisper-cpp` with Homebrew;
2. downloads the models (~1 GB) to `~/.local/share/ata/models`: Whisper large-v3-turbo, Silero
   VAD, and the speaker segmentation and embedding models;
3. sets up a small virtualenv for speaker separation (`~/.local/share/ata/venv`);
4. links the `ata` command into `~/.local/bin`;
5. creates `~/second-brain` with its `AGENTS.md`, `CLAUDE.md` and `.gitignore`;
6. builds the recorder and `Ata.app` into `~/Applications`.

Then set your name and, if your meetings aren't in Portuguese, their language:

```bash
mkdir -p ~/.config/ata
printf 'ATA_OWNER=Your Name\nATA_LANG=en\n' >> ~/.config/ata/env    # or ATA_LANG=auto
```

### Permissions

On the first recording macOS asks for **Microphone** and **System Audio Recording**. On launch the
app asks for **Calendars** (optional: meeting titles, invitees and 1:1 briefings).

`Ata.app` is signed ad hoc, so macOS may ask for the permissions again after you rebuild it. Set
`SIGN_IDENTITY` to a Developer ID when running `macos/scripts/build-app.sh` to avoid that.

## Updating

```bash
cd ata && git pull && ./install.sh
```

The dev build runs the repository's `bin/ata`, so changes to the Python code and the window take
effect without rebuilding; changes to the Swift code need `macos/scripts/build-app.sh`.

## A .dmg for other Macs

```bash
macos/scripts/make-dmg.sh   # → dist/Ata-<version>.dmg with a self-contained Ata.app
```

The app inside carries `bin/`, `web/` and the setup script. Whoever installs it drags Ata to
Applications, opens it and chooses **Finish setup…** in its menu, which runs the setup in Terminal
(Homebrew packages, models, the voice separation environment, the `ata` command, `~/second-brain`).

Unsigned, macOS blocks the app on other Macs (they have to allow it in System Settings → Privacy &
Security). To publish a release others can open without that, sign and notarize it (Apple
Developer Program):

```bash
SIGN_IDENTITY="Developer ID Application: …" NOTARY_PROFILE=<notarytool profile> macos/scripts/make-dmg.sh
```

## Uninstalling

Your notes are yours: `~/second-brain` is never removed. To remove ata itself:

```bash
osascript -e 'tell application "Ata" to quit'
rm -rf ~/Applications/Ata.app ~/.local/bin/ata ~/.local/share/ata ~/.config/ata
brew uninstall whisper-cpp     # and ffmpeg, if nothing else uses it
```

Then remove Ata from System Settings → Privacy & Security (Microphone, System Audio Recording,
Calendars).
