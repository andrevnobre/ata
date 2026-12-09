# Using ata

## The menu bar app

Click the waveform icon:

| Item | What it does |
|---|---|
| **Record meeting** (⌘R) | Starts recording your microphone and the Mac's audio |
| **Stop and process** (⌘S) | Stops; the note is ready a few minutes later, with a notification |
| **Open Ata** (⌘O) | The window ([below](#the-window)) |
| **Ask…** | Opens *Ask* in the window |
| **Recent meetings** | The last notes, one click away |
| **Open the second brain folder** | In Finder |
| **Open in Claude Code…** | A terminal in the folder, with Claude Code (when it's your LLM) |
| **Export the second brain…** | Everything in one `.zip`, in Downloads |
| Settings | *Summarize meetings*, *Use the calendar*, *Suggest recording when an app uses the microphone*, *Prepare the week's update on Fridays*, *Open at login* |

**Calls start and stop by themselves.** When another app starts using the microphone (a call
starting), Ata offers to record. A recording left running stops by itself when the call app lets
go of the microphone, when nobody on the call has been heard for 10 minutes (after they were heard
for at least 30 s, so an in-person meeting isn't cut), or at 5 hours: Ata warns, and stops 2
minutes later unless you choose *Keep recording*. Processing keeps only up to where the call ended.

**With the calendar** (optional), recordings get the event's title and invitees, and a briefing
is ready a few minutes before each 1:1.

**Nothing is lost.** If you switch microphones or headphones mid-call, capture restarts on the
new device and the gap is padded with silence, so both tracks stay aligned. The Mac won't idle
sleep while recording. If the app or the Mac crashes, the partial recording is kept: the menu
offers **Process pending recordings** (or `open ata://process-pending`).

A one-hour meeting takes about 5–6 minutes to process on an M-series Mac, speaker separation
included.

## The window

A local page over the same Markdown files: every change you make is written straight back to
them. It's served on `127.0.0.1` by `bin/ata_server.py`; the app shows it in its own window, and
`ata serve` opens it in your browser.

- **People:** everyone, grouped by team, with open commitments and signals ("no 1:1 for 36 days",
  overdue items).
- **A person:** the timeline of every meeting with them, their commitments and yours to them, your
  notes, role, email (which matches calendar invites), other spellings of the name, documents.
  **Prepare 1:1** writes a briefing.
- **A meeting:** summary, decisions, action items, the transcript with an audio player (click a
  timestamp to listen), and the voices: name "Speaker 2" or confirm a name the LLM guessed.
  *Summarize again* after naming voices.
- **To review:** the questions ata couldn't answer alone ([details](second-brain.md#to-review)).
- **Teams, Commitments, Meetings, Decisions.**
- **Update:** a *State of me* or a *5-15* for a period.
- **Ask:** questions about the whole second brain, answered with the sources. Replies continue the
  conversation. It can't edit files: when something is worth recording, it proposes a commitment
  or a note on a person as a card you confirm.
- **Search** (⌘K) across meetings (transcripts included), people, commitments and decisions.

The window follows the Mac's language (English, Portuguese from Portugal or Brazil);
`ATA_UI_LANG` picks one.

## URL scheme

For Raycast, Shortcuts, Stream Deck…:

```bash
open ata://toggle            # start or stop
open ata://record
open ata://stop
open ata://process-pending   # process recordings that weren't
```

## The command line

```bash
ata "Call with Acme"              # record until Ctrl+C, then process (from a terminal only)
ata --no-summary "Call"           # transcript only: nothing leaves the Mac
ata process <recording-folder>    # process a recording again
ata refresh meetings/<note>.md    # summarize again and update people, commitments, decisions
ata name meetings/<note>.md "Speaker 2" "Marta"   # name a voice; recognized from now on
ata delete meetings/<note>.md     # a meeting and everything it left in the second brain (→ .ata/trash/)
ata merge                         # list pages that look like the same person
ata merge "Inês" "Inês Souza"     # fold the first page into the second
ata briefing "Marta"              # prepare a 1:1
ata briefing --team "Checkout"    # where a team stands
ata week                          # this week's "State of me", Monday to today
ata week --format 5-15 --from 2026-11-23 --to 2026-12-04 --for "the team" --notes "…"
ata attach "Marta" notes.docx     # documents about a person, as context for briefings
ata serve [--port N]              # the window, in your browser
ata export --out ~/Downloads      # everything as one .zip (--no-audio, --no-trash)
ata migrate                       # convert a second brain from an older ata (runs by itself once)
ata --help
```

Recording from the CLI only happens in a terminal: from a script, `ata <something that isn't a
command>` refuses instead of recording until it's killed.

## Asking an agent directly

The folder is made for agents. `AGENTS.md` explains its layout to any of them (Claude Code,
Codex, Gemini CLI, Cursor…), and `CLAUDE.md` imports it for Claude Code:

```bash
cd ~/second-brain && claude
> what commitments are still open from this week's meetings?
> prepare my 1:1 with Marta
> what did we decide about the fraud vendors, and who was there?
```
