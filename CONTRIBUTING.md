# Contributing

Thanks for your interest. Bug reports, ideas and pull requests are welcome.

## Before you start

- **Privacy first.** Never include real meeting content, names or transcripts in issues, tests or
  screenshots. To show the window, use the made-up second brain: `python3 scripts/demo-brain.py
  /tmp/ata-demo`, then `ATA_BRAIN=/tmp/ata-demo ATA_OWNER="Alex Morgan" ata serve`.
- **Keep it dependency-free.** The Python is standard library only (Python 3.9, the one macOS
  ships), the window has no build step, the app uses only Apple's frameworks. Speaker separation is
  the one exception, isolated in its own virtualenv (`bin/ata-diarize`).
- **The files are the interface.** Anything that changes the second brain's format (folders,
  frontmatter keys, headings, the commitment line) needs a migration in `bin/ata_migrate.py` and a
  test, because people's notes depend on it.

## Setting up

```bash
git clone https://github.com/andrevnobre/ata.git && cd ata
./install.sh                        # dependencies, models, Ata.app
python3 -m unittest discover tests  # should pass before you change anything
```

The dev build of `Ata.app` runs the repository's `bin/ata`, so Python and web changes take effect
without rebuilding. After changing Swift code: `macos/scripts/build-app.sh`.

[How ata works](docs/architecture.md) explains the pipeline and the modules.

## Pull requests

- Add or update tests for behavior that reads or writes the Markdown (`tests/`, on a throwaway
  second brain: see `tests/helpers.py`).
- Run `python3 -m unittest discover tests`, `node --check web/app.js` and, for Swift changes,
  `swift build -c release --package-path macos`. CI runs the same.
- User-facing text goes through the translators: `tr()` in Python, `T()` in the window, `L()` in
  Swift, with the Portuguese (Portugal and Brazil) entries in `bin/ata_i18n.py`, `web/i18n.js` and
  `macos/Sources/AtaBar/L10n.swift`. The tests check that every Python and window message is
  translated.
- If the window changed visibly, retake the screenshots: `scripts/screenshots.sh`.
- Keep commits focused, with a message that says why.

## Translations

The interface is in English, Portuguese (Portugal) and Portuguese (Brazil). Adding a language means
a column in each catalog above and its code in `ata_i18n.LANGS`; open an issue first and we'll
work it out together.
