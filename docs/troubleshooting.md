# Troubleshooting

**The transcript is in the wrong language, or full of nonsense.** Whisper is told the spoken
language: `ATA_LANG` (default `pt`). Set it to your meetings' language (`en`, `es`, `de`…) or to
`auto` in `~/.config/ata/env`. Then reprocess: `ata process <recording-folder>`, or summarize
again from the meeting page.

**Only my voice was recorded.** macOS didn't give Ata the system audio. Check System Settings →
Privacy & Security → *System Audio Recording* (and *Microphone*). After rebuilding the app,
an ad-hoc signed Ata may need the permissions again.

**macOS keeps asking for permissions after updates.** The app is signed ad hoc; sign it with a
Developer ID (`SIGN_IDENTITY=… macos/scripts/build-app.sh`), see [installing](install.md).

**The other participants are all "Others" or one speaker.** Speaker separation is off
(`ATA_DIARIZE=0`) or its environment is missing: run `./install.sh` again. If two people are
merged into one voice, lower `ATA_DIARIZE_THRESHOLD` (e.g. `0.4`); if one person is split into
several, raise it.

**A voice isn't recognized in later meetings.** Name it in the meeting page (or `ata name`) so it
goes into the voice library. If it's still missed, lower `ATA_VOICE_THRESHOLD` a little
(default `0.6`).

**There's no summary, only the transcript.** The LLM wasn't available when the meeting was
processed (or *Summarize meetings* is off). Once it works, *Summarize again* on the meeting page
(or `ata refresh meetings/<note>.md`) fills it in. With Claude
Code, check that `claude -p "hi"` answers in a terminal; with an API, that the key is in the
Keychain (`security find-generic-password -s ata -a <provider>`).

**A recording didn't become a note** (the app or the Mac crashed, or processing failed). The audio
is kept in `~/second-brain/.ata/recordings/`. The menu shows **Process pending recordings**; or
`open ata://process-pending`, or `ata process <folder>`.

**Two pages for the same person.** Answer the question in *To review*, or
`ata merge "Short name" "Full Name"`. Add other spellings to `aliases:` on the page so it doesn't
happen again.

**I deleted a meeting by mistake.** `ata delete` moves its files to `~/second-brain/.ata/trash/<meeting>/`;
move the note and audio back to `meetings/` and run `ata refresh` on it.

**The window shows "Oops".** Something in the files couldn't be read. The message says what;
please [open an issue](https://github.com/andrevnobre/ata/issues) with it (without your notes'
content).
