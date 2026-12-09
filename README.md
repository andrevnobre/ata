# ata

[![CI](https://github.com/andrevnobre/ata/actions/workflows/ci.yml/badge.svg)](https://github.com/andrevnobre/ata/actions/workflows/ci.yml)

Record your meetings on macOS, transcribe them **locally**, and file them as Markdown notes in a
second brain you can query with an AI agent. Built for engineering managers: besides the notes, it keeps
a page per person, the commitments everyone made, the decisions, and prepares your 1:1s.

*Ata* is Portuguese for "meeting minutes".

- **No bot joins your call.** Ata captures your microphone and the Mac's system audio (Zoom, Meet,
  Teams, anything) using Core Audio process taps. No virtual audio driver needed.
- **Who said what.** The mic and system audio are recorded as separate tracks, so your own voice is
  always "Me". The other participants are told apart locally with
  [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) speaker diarization ("Speaker 1", "Speaker 2"…),
  and the LLM replaces those labels with real names when the conversation makes them clear
  ("Pedro, can you…?").
- **Private by default.** Transcription runs on-device with
  [whisper.cpp](https://github.com/ggml-org/whisper.cpp) (large-v3-turbo + Silero VAD).
  Only the optional summary step sends the transcript to an LLM (Claude Code by default), and you
  can turn it off, or use a local model through [Ollama](https://ollama.com) so nothing leaves the Mac.
- **Knows people by their voice.** Name a voice once and ata recognizes it in later meetings.
  Voice prints never leave the Mac.
- **A window for managing it.** Team overview, person pages with a timeline, commitments to tick
  off, decisions, meetings with the audio synced to the transcript, and questions about all of it.
- **1:1 briefings.** With calendar access, a few minutes before a 1:1 you get a briefing: open
  commitments both ways, topics to pick up, suggested questions.
- **Plain files.** One Markdown note per meeting, with summary, decisions, action items and the full
  transcript, plus a compressed audio file. Open the folder with [Claude Code](https://claude.com/claude-code)
  and ask "what did we decide with X last week?".

> The second brain's structure (folders, frontmatter keys, section headings) is in English, and
> each meeting's content (summary, decisions, commitments, notes) is written in the language the
> meeting was held in. The window and the menu are currently in Portuguese; transcription defaults
> to Portuguese (`ATA_LANG`, `auto` to detect). PRs for localization are welcome.

## How it works

```
Ata.app (menu bar)  ──►  mic.wav + system.wav  ──►  whisper.cpp (local)  ──►  claude -p (summary)  ──►  ~/second-brain/meetings/*.md
 or `ata` CLI             Core Audio process tap      echo removal, merge       optional
```

1. **Record:** the menu bar app (or `ata` in a terminal) records both tracks.
2. **Transcribe and separate voices:** each track goes through Whisper with voice activity
   detection, at word level so every word lands at the right time. Meanwhile the other side's track
   is diarized (pyannote segmentation + WeSpeaker embeddings, on the Neural Engine via CoreML), and
   each word is attributed to the voice speaking at that moment. Common Whisper hallucinations over
   silence are filtered out. If you're not wearing headphones, the mic picks up
   the other side through your speakers; those echoed segments are detected and dropped.
3. **Summarize:** `claude -p` turns the transcript into a title, meeting type, summary, decisions,
   commitments (with dates), topics, participants, tags, and notes about each person.
4. **File:** a Markdown note with YAML frontmatter, plus an `.m4a` (~30 MB/hour). The raw WAVs are
   deleted. The meeting is then spread into the rest of the second brain (below).

### The second brain

Plain Markdown, so it works with Obsidian, VS Code, git, or just Claude Code:

```
~/second-brain/
├── AGENTS.md            how an agent (Claude Code, Codex…) should read and answer from this folder
├── CLAUDE.md            "@AGENTS.md": the same guide, for Claude Code
├── meetings/            one note per meeting (+ audio/ with the .m4a files)
├── people/<name>.md     one page per person: your own notes + a timeline of every meeting with them
├── people/attachments/<name>/   documents about a person (old 1:1 notes, reviews…) + their extracted text
├── teams/<name>.md      a team: members, Jira projects, Confluence spaces, Slack channels, notes
├── commitments.md       who committed to what and by when; tick [x] when done
└── decisions.md         decisions, newest first
```

Every automatic entry links back to its meeting, and ata never rewrites the "Notes" section of a
person's page (it only appends a dated line when you confirm one proposed in *Ask*). Add other spellings of a name to `aliases` so future meetings land on the same page.

**Who is who.** The calendar invite is the source of truth: invitees (name and email) are kept in
the meeting note (`invitees`), so when the conversation only says "Inês", the page is
"Inês Souza", gets her email, and keeps "Inês" as an alias. In a 1:1 the one unknown voice is taken
to be the invitee (until you confirm). People who were only talked about don't get a page: they wait
in *To review* until you choose to follow them.

**To review.** What ata wasn't sure about becomes a question answered with one click, in one page
(and the notification after a meeting says how many there are): two pages that look like the same
person ("Nico" / "Nicolas"; *Yes, merge* folds one into the other: meetings, notes, documents,
teams, commitments and voice), voices without a name (with the invitees as suggestions; naming
them also hands over what "Speaker 2" committed to), commitments a later meeting talked about as done,
late commitments (done, one more week, or drop), people only mentioned, and people or meetings that
look like they belong to a team. Answers are remembered (`.ata/review-dismissed.json`,
`.ata/distinct-people.json`, `.ata/ignored-people.json`). `ata merge` does the merging from
the terminal. On Friday afternoons the menu bar app prepares the week's *State of me* by itself.
`ata refresh <note>` summarizes a meeting again (say, after you named a "Speaker 2" in the
transcript) and replaces that meeting's entries instead of duplicating them; commitments you
already ticked stay ticked.

**Commitments** can be opened in the window to edit them, add a description (kept as indented
lines under the item) or put them in your calendar as a time block: the window writes the event
straight into any calendar the Mac knows (Google included, if it's in Internet Accounts); a plain
browser gets an `.ics`. Re-summarizing a meeting keeps edited, ticked and detailed items as they are.

**Teams:** create one in *Teams*, add its members and where it works (Jira project keys, Confluence
spaces, Slack channels). A meeting belongs to a team when its title names it or when the team's
members are most of the people in it (a 1:1 with a member counts), so nothing needs tagging; you can
also link or unlink a meeting by hand (on the meeting page, or "Link a meeting" on the team's), which
is kept as `teams: [...]` in the note and survives re-summarizing. The team
page gathers its meetings, open commitments and decisions; *State of play* (or
`ata briefing --team "Checkout"`) has the LLM write where the team stands, reading the team's Jira
projects, Confluence spaces and Slack channels when those are enabled.

**Updates to share:** *Update* (or `ata week`) writes what you did in a period, from its
meetings, decisions and the commitments ticked in it, plus anything you add yourself. Two formats:
a [State of me](https://www.atlassian.com/software/confluence/templates/lennys-state-of-me) for your
manager (blockers and what you need, current priorities, what's on your radar) or a
[5-15](https://lethain.com/weekly-updates/) for peers (what moved, decisions, next steps, risks).
Edit it in the page and copy it as Markdown; past ones stay in `.ata/updates/`. Ticking a
commitment in the page stamps the day (`✔ done YYYY-MM-DD` under it), so the update knows what got
done when.

**Bringing your history in:** drop documents on a person's page in the window (or
`ata attach "Marta" 1on1-notes.docx review-2025.pdf`): old 1:1 notes, performance reviews,
career plans. md, txt, doc/docx, pdf, rtf, odt and html are read locally with what macOS ships
(`textutil`, PDFKit); the text goes into that person's briefings (the newest documents first, up to
~60k characters) and is searchable by *Ask*. From Google Docs, use File → Download → .docx or .md.

**Long meetings:** a one-hour meeting is processed in about 5–6 minutes on an M-series Mac (including speaker separation)
(~1 GB of temporary WAV, a ~25 MB `.m4a` kept). If you switch microphones or headphones mid-call, the
recorder restarts capture on the new device and pads the gap with silence, so both tracks stay
aligned. The Mac won't idle-sleep while recording, and if the app or the Mac crashes, the partial
recording is kept and can be processed later.

The menu bar app also notices when another app starts using the microphone (a call starting) and
offers to record. A recording left running after the call stops by itself: when the call app lets
go of the microphone, or when nobody on the call has been heard for 10 minutes (after they were
heard for at least 30 s, so an in-person meeting isn't cut), or at 5 hours, the app warns and stops
2 minutes later unless you choose *Keep recording*. It notes where the call ended
(`end_seconds` in the recording's `meta.json`), and processing keeps only up to there, leaving
out the room noise that came after.

## Requirements

- macOS 14.2+ on Apple Silicon
- Xcode Command Line Tools (`xcode-select --install`)
- [Homebrew](https://brew.sh)
- An LLM, optional and only needed for summaries, briefings and questions:
  [Claude Code](https://claude.com/claude-code) (the default), an API key for Anthropic or
  OpenAI (or any compatible API), or [Ollama](https://ollama.com) with a local model

## Install

There are no prebuilt releases yet: install from source.

```bash
git clone https://github.com/andrevnobre/ata.git
cd ata
./install.sh
open ~/Applications/Ata.app
```

`install.sh` installs `ffmpeg` and `whisper-cpp`, downloads the models (~600 MB) to
`~/.local/share/ata/models`, sets up a small virtualenv for speaker separation, builds `Ata.app` into `~/Applications`, links the `ata` CLI into
`~/.local/bin`, and creates `~/second-brain` with an `AGENTS.md` that explains the notes to an agent (and a
`CLAUDE.md` that imports it for Claude Code).

On the first recording macOS asks for **Microphone** and **System Audio Recording** permissions,
and on launch for **Calendars** (optional: used for meeting titles, invitees and 1:1 briefings).

> Ata.app is signed ad-hoc, so macOS may ask for permissions again after you rebuild it. Set
> `SIGN_IDENTITY` to a Developer ID when running `macos/scripts/build-app.sh` to avoid that.

### Building a .dmg

```bash
macos/scripts/make-dmg.sh   # → dist/Ata-<version>.dmg with a self-contained Ata.app
```

The app inside carries `bin/`, `web/` and the setup script in `Contents/Resources/ata`. Whoever
installs from the .dmg drags Ata to Applications, opens it and chooses **Finish setup…**
in its menu, which runs `scripts/setup-deps.sh` in Terminal (Homebrew packages, ~1 GB of models,
the voice separation environment, the `ata` command, `~/second-brain`).

Unsigned, macOS blocks the app on other Macs (they have to allow it in System Settings → Privacy &
Security). To publish a release others can open without that, sign and notarize it (Apple
Developer Program):
`SIGN_IDENTITY="Developer ID Application: …" NOTARY_PROFILE=<notarytool profile> macos/scripts/make-dmg.sh`.

## Usage

**Menu bar:** click the waveform icon, choose **Record meeting** (⌘R), and later **Stop and process** (⌘S).
You get a notification when the note is ready; clicking it opens the meeting in the window.

**Window:** **Open Ata** (⌘O) in the menu, or `ata serve` from a terminal (opens your browser).
It's a local page served on `127.0.0.1` by `bin/ata_server.py` (standard library only) over the
same Markdown files; every change you make there is written straight back to them.

- *People*: everyone, with open commitments and signals ("no 1:1 for 30 days", overdue items).
- A person: timeline of every meeting with them, their commitments and yours to them, your own
  notes, role, email (matches calendar invites) and other spellings of the name. **Prepare 1:1**
  writes a briefing.
- A meeting: summary, transcript with an audio player (click a timestamp to listen), and the voices:
  name "Speaker 2" or confirm a name the LLM guessed, and ata learns that voice.
- *Commitments*, *Decisions*, search (⌘K) and *Ask* (the LLM answers from the second brain, read-only).

**URL scheme** (for Raycast, Shortcuts, Stream Deck…):

```bash
open ata://toggle           # start or stop
open ata://record
open ata://stop
open ata://process-pending  # retry recordings that weren't processed
```

**CLI:**

```bash
ata "Call with Acme"              # record until Ctrl+C, then process
ata --no-summary                  # transcript only, nothing leaves the Mac
ata process <recording-folder>    # reprocess a recording
ata refresh meetings/<note>.md    # summarize a note again and update people/commitments/decisions
ata name meetings/<note>.md "Speaker 2" "Marta"   # name a voice; recognized from now on
ata delete meetings/<note>.md     # delete a meeting and what it left in the second brain (→ .ata/trash/)
ata briefing "Marta"              # prepare a 1:1
ata briefing --team "Checkout"    # where a team stands
ata week                          # this week's "State of me", for your manager
ata week --format 5-15 --from 2026-11-23 --to 2026-12-04 --for "the team"
ata attach "Marta" notes.docx     # keep documents about a person as context for briefings
ata serve                         # open the window in your browser
ata export --out ~/Downloads      # everything in the second brain as one .zip (--no-audio, --no-trash)
ata migrate                       # convert a second brain from an older ata (runs by itself once)
```

**Ask about your meetings:**

```bash
cd ~/second-brain && claude
> what commitments are still open from this week's meetings?
> prepare my 1:1 with Marta
```

## Configuration

Set these in `~/.config/ata/env` (one `KEY=value` per line), which both the app and the CLI read,
or as environment variables for the CLI.

| Variable    | Default          | Meaning                                         |
|-------------|------------------|-------------------------------------------------|
| `ATA_BRAIN` | `~/second-brain` | Where notes and audio are stored                |
| `ATA_LANG`  | `pt`             | Spoken language for Whisper (`auto` to detect)  |
| `ATA_OWNER` | (none)           | Your name, so the summary knows who "Me" is     |
| `ATA_DIARIZE` | `1`            | `0` to skip separating the other participants   |
| `ATA_DIARIZE_THRESHOLD` | `0.5` | Voice clustering threshold: lower → more speakers |
| `ATA_VOICE_THRESHOLD` | `0.6` | How close a voice must be to a known one to get its name |
| `ATA_CLAUDE_CONFIG_DIR` | (none) | Claude Code profile to use, e.g. `~/.claude-work` for a company account |
| `ATA_ATLASSIAN` | `0` | `1` lets briefings and questions read Jira/Confluence |
| `ATA_SLACK` | `0` | `1` lets briefings and questions read Slack (claude.ai Slack connector) |
| `ATA_GOOGLE` | `0` | `1` lets questions read Google Drive / Google Docs files (claude.ai connectors) |
| `ATA_LLM_PROVIDER` | `claude-code` | `anthropic`, `openai` (or any compatible API) or `ollama` |
| `ATA_LLM_MODEL` | (per provider) | `sonnet` with Claude Code, `claude-sonnet-5-5` with Anthropic; required for `openai` and `ollama` |
| `ATA_LLM_BASE_URL` | (per provider) | The API's address: OpenRouter, Azure, LM Studio, vLLM, a remote Ollama… |
| `ATA_LLM_API_KEY` | (none) | The API key; better in the Keychain: `security add-generic-password -s ata -a <provider> -w` |
| `ATA_LLM_CONTEXT` | `32768` | Ollama's context window in tokens (its own default would cut long meetings) |
| `ATA_UI_LANG` | the Mac's | The app's language: `en`, `pt-PT` or `pt-BR` (meetings keep their own language) |

## Choosing the LLM

Claude Code is the default because it's the only one that can also read Jira, Confluence, Slack
and Google Drive (below), through the connectors of your Claude account. Any other provider
does summaries, briefings, updates and *Ask* from the notes alone:

```bash
# a local model: nothing leaves the Mac (ollama pull qwen3:32b first)
printf 'ATA_LLM_PROVIDER=ollama\nATA_LLM_MODEL=qwen3:32b\n' >> ~/.config/ata/env
# OpenAI, with the key in the Keychain
security add-generic-password -s ata -a openai -w      # paste the key
printf 'ATA_LLM_PROVIDER=openai\nATA_LLM_MODEL=gpt-5\n' >> ~/.config/ata/env
```

*Ask* works with every provider, in two ways. Claude Code reads the folder itself, as an
agent (Read, Grep, Glob), guided by `AGENTS.md`. The other providers can't open files, so ata
picks the notes that matter for each question (a keyword ranking over summaries, transcripts,
people and team pages, decisions and documents, plus the pages of the people the question names
and the open commitments) and sends them with `AGENTS.md` as the guide; the conversation is
kept in `.ata/conversations/`. An agent finds more on broad questions ("everything about X this
year"); for "what did we agree with X" both do well.

The prompts are in English and ask for answers in the language of the notes: each meeting is
summarized in the language it was held in (kept as `language:` in the note), briefings and
updates follow the language most of their notes are in. A small local model will do worse on
long meetings than a large hosted one; pick one with a context of at least 32k tokens.

## Jira, Confluence, Slack, Google Drive and a company Claude account

Briefings and *Ask* can read Jira and Confluence (Cloud) through
[Atlassian's MCP server](https://developer.atlassian.com/cloud/rovo-mcp/guides/getting-started/):
what each person delivered or has stuck since the last 1:1, the current state of tickets mentioned
in meetings, Confluence pages they wrote. Claude only gets Atlassian's **read** tools; it can't
create or change anything there.

If your work runs on a company Claude account, point ata at it, so work meetings (summaries
included) go through the company's Claude and not a personal one:

```bash
# 1. a Claude Code profile for the company account
CLAUDE_CONFIG_DIR=~/.claude-work claude     # then /login with the company account
# 2. in that session, /mcp: if the company's Atlassian connector (from claude.ai) isn't listed, add it
CLAUDE_CONFIG_DIR=~/.claude-work claude mcp add --scope user --transport http atlassian https://mcp.atlassian.com/v2/mcp
#    and authenticate it with /mcp
# 3. tell ata
printf 'ATA_CLAUDE_CONFIG_DIR=~/.claude-work\nATA_ATLASSIAN=1\n' >> ~/.config/ata/env
```

Slack works the same way, through the Slack connector of that Claude account (claude.ai →
Settings → Connectors): add `ATA_SLACK=1` to `~/.config/ata/env`. Briefings then get a "No Slack"
section (requests, blockers, unanswered questions from the last two weeks) and *Ask* can
search channels and DMs. Read tools only: ata never lets Claude send, schedule, draft or react.
*Ask* is a conversation (replies resume the same Claude session) and can't edit files: when
something is worth recording, Claude proposes a commitment or a note on a person, shown as an
editable card with a button, so every write is yours and in the format ata reads.
Likewise `ATA_GOOGLE=1` lets *Ask* open Google Drive / Docs files (say, a doc linked in a
Slack message), read only.

Fill in each person's email in the window (or `email:` in their page) so their Jira account is
found.

## Exporting and older second brains

`ata export` (or **Exportar o second brain…** in the menu, which saves to Downloads) writes
everything into one `.zip`: notes, people, teams, commitments, decisions, documents, audio, and
ata's own data (voice prints, briefings, updates, pending recordings, your answers in *Para
rever*). Unzipped it's the same folder; point `ATA_BRAIN` at it to use it on another Mac.

Second brains made before the structure moved to English (`reunioes/`, `pessoas/`,
`compromissos.md`, "## Notas", "Pessoa 2"…) are converted once, the first time a newer `ata` or
Ata.app opens them: a full export is saved to `~/.local/share/ata/backups/` first, then folders,
frontmatter keys, headings and labels are renamed in place. What meetings, notes and commitments
say isn't touched. `ata migrate` does the same by hand. If the second brain is a git repository,
commit afterwards: git sees the renames.

## A note on consent

Recording people without telling them is illegal in many places (and rude everywhere). Let the other
participants know you're recording.

## Layout

```
bin/ata                     the command line (Python 3, stdlib only)
bin/ata_core.py             settings, the second brain's format, small helpers
bin/ata_brain.py            people, commitments, decisions, teams, documents
bin/ata_pipeline.py         recording → transcript → voices → summary → note
bin/ata_briefings.py        briefings and the weekly update
bin/ata_migrate.py          export, older second brains, the guide for agents
bin/ata-diarize             speaker diarization + voice prints (sherpa-onnx, own virtualenv)
bin/ata_server.py           local web server for the window (`ata serve`)
bin/ata_llm.py              the LLM providers (Claude Code, Anthropic, OpenAI-compatible, Ollama)
bin/ata_search.py           picks the notes to send with a question to an API model
bin/ata_i18n.py             interface language (en, pt-PT, pt-BR)
web/                        the window's page (HTML/CSS/JS, no build step)
scripts/setup-deps.sh       dependencies, models, second brain (used by install.sh and the app)
macos/Sources/AtaCore       recorder: mic + Core Audio process tap → WAV
macos/Sources/ata-rec       CLI recorder
macos/Sources/AtaBar        menu bar app, window (WKWebView), calendar (EventKit)
macos/scripts/build-app.sh  builds and signs Ata.app (BUNDLE=1 for a self-contained one)
macos/scripts/make-dmg.sh   release .dmg, optionally signed and notarized
templates/                  AGENTS.md for the second brain
tests/                      unit tests, on a throwaway second brain
```

Run the tests with `python3 -m unittest discover tests` (stdlib only; they never touch your
second brain, config or Keychain).

## License

MIT
