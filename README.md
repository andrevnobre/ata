<h1 align="center">ata</h1>

<p align="center">
  <b>Your meetings, transcribed on your Mac and filed into a second brain you own.</b><br>
  A page per person, the commitments everyone made, the decisions, and your next 1:1 already prepared.
</p>

<p align="center">
  <a href="https://github.com/andrevnobre/ata/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/andrevnobre/ata/actions/workflows/ci.yml/badge.svg"></a>
  <img alt="macOS 14.2+ on Apple Silicon" src="https://img.shields.io/badge/macOS-14.2%2B%20·%20Apple%20Silicon-black">
  <img alt="Python standard library only" src="https://img.shields.io/badge/python-stdlib%20only-3776AB">
  <a href="LICENSE"><img alt="MIT" src="https://img.shields.io/badge/license-MIT-blue"></a>
</p>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/people-dark.png">
  <img alt="The People page: open commitments, overdue items, things to review, and a card per person grouped by team" src="docs/images/people-light.png">
</picture>

*Ata* is Portuguese for "meeting minutes". It records your calls on macOS, transcribes them
**locally**, tells the voices apart, and turns each meeting into plain Markdown: a note with the
summary, decisions and transcript, plus an entry on the page of everyone who was there, their
commitments in one checklist, and the decisions in one log. It was built for engineering managers,
and works for anyone with a lot of meetings to keep track of.

## Why ata

- **No bot joins your call.** It captures your microphone and the Mac's audio from any app (Zoom,
  Meet, Teams, Slack huddles…) with a Core Audio process tap. No virtual audio driver.
- **Private by design.** Audio, transcription ([whisper.cpp](https://github.com/ggml-org/whisper.cpp))
  and voice separation ([sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx)) never leave the Mac.
  Summaries use the LLM you choose, a local one through [Ollama](https://ollama.com) included, or none.
- **Knows who said what.** Your voice is always "Me"; the others are told apart and named from the
  calendar invite, the conversation, or once by you. Ata remembers voices for the next meetings.
- **Remembers people, not just meetings.** Every person gets a page with a timeline of what was
  said about them and to them. Prepare a 1:1 in one click: open commitments both ways, topics to
  pick up, questions to ask.
- **Commitments that don't get lost.** Everything agreed lands in one checklist with owners and
  dates. Overdue items, things a later meeting said were done, and unnamed voices come back to you
  as one-click questions.
- **Plain files you own.** Markdown with YAML frontmatter, in a folder that works with Obsidian,
  VS Code and git. Point Claude Code, Codex or any agent at it and ask "what did we decide with
  Mei last week?".
- **Any LLM.** Claude Code (the default, which can also read Jira, Confluence, Slack and Google
  Drive), the Anthropic or OpenAI APIs, any OpenAI-compatible server, or Ollama.

## A look inside

<table>
  <tr>
    <td width="50%"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/person-dark.png"><img alt="A person's page: timeline of meetings, their commitments and yours, your notes" src="docs/images/person-light.png"></picture>
    <p align="center"><b>A person</b>: every meeting with them, commitments both ways, your notes</p></td>
    <td width="50%"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/meeting-dark.png"><img alt="A meeting: summary, decisions, action items and the transcript" src="docs/images/meeting-light.png"></picture>
    <p align="center"><b>A meeting</b>: summary, decisions, transcript synced to the audio</p></td>
  </tr>
  <tr>
    <td width="50%"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/review-dark.png"><img alt="To review: unidentified voices, two pages for the same person, overdue commitments" src="docs/images/review-light.png"></picture>
    <p align="center"><b>To review</b>: what ata wasn't sure about, one click each</p></td>
    <td width="50%"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/team-dark.png"><img alt="A team: its meetings, members, Jira projects and Slack channels" src="docs/images/team-light.png"></picture>
    <p align="center"><b>A team</b>: its meetings and commitments, and a state of play</p></td>
  </tr>
</table>

<sub>Screenshots from a made-up second brain (`scripts/demo-brain.py`): every name in them is fictional.</sub>

## What leaves your Mac

| | Where it runs |
|---|---|
| Audio, transcription, voice separation, voice prints | Always on your Mac |
| Summaries, briefings, weekly updates, *Ask* | The LLM you choose: on your Mac with Ollama, or turned off |
| Jira, Confluence, Slack, Google Drive | Only if you turn them on, through Claude Code, read-only |

## Quick start

You need macOS 14.2+ on Apple Silicon, the Xcode Command Line Tools and [Homebrew](https://brew.sh).

```bash
git clone https://github.com/andrevnobre/ata.git
cd ata
./install.sh                     # ffmpeg, whisper.cpp, ~1 GB of models, Ata.app, the `ata` command
open ~/Applications/Ata.app
```

Tell ata your name and the language of your meetings:

```bash
printf 'ATA_OWNER=Your Name\nATA_LANG=en\n' >> ~/.config/ata/env    # ATA_LANG=auto to detect
```

Then click the waveform in the menu bar and **Record meeting** (⌘R). When you **Stop and
process** (⌘S), the note is ready a few minutes later, with a notification. **Open Ata** (⌘O)
shows everything. Ata can also offer to record when a call starts, and stops by itself when it
ends.

**Just looking?** Try the window on a made-up second brain, no recording needed:

```bash
python3 scripts/demo-brain.py /tmp/ata-demo
ATA_BRAIN=/tmp/ata-demo ATA_OWNER="Alex Morgan" bin/ata serve
```

## The second brain

```
~/second-brain/
├── meetings/            one note per meeting: summary, decisions, action items, transcript (+ audio/)
├── people/<name>.md     a page per person: your notes + a timeline of every meeting with them
├── teams/<name>.md      members, Jira projects, Confluence spaces, Slack channels
├── commitments.md       who committed to what and by when; tick [x] when done
├── decisions.md         every decision, newest first
└── AGENTS.md            how an agent should read this folder (CLAUDE.md imports it)
```

Everything is safe to edit by hand: ata never rewrites your notes, and re-summarizing a meeting
keeps what you ticked or edited. The structure is in English; each meeting's content stays in the
language it was held in.

## Documentation

| | |
|---|---|
| [Installing](docs/install.md) | Requirements, permissions, updating, a .dmg for other Macs, uninstalling |
| [Using ata](docs/usage.md) | The menu bar app, the window, the URL scheme, the command line |
| [The second brain](docs/second-brain.md) | The files, people and voices, commitments, teams, *To review*, briefings and updates |
| [LLMs and connectors](docs/llm.md) | Choosing an LLM, how *Ask* works, Jira/Confluence/Slack/Google Drive, a company account |
| [Configuration](docs/configuration.md) | Every setting and where things are |
| [How ata works](docs/architecture.md) | The pipeline, the code, the local server, the tests |
| [Troubleshooting](docs/troubleshooting.md) | Wrong language, missing system audio, voices, pending recordings |

## A note on consent

Recording people without telling them is illegal in many places, and rude everywhere. Let the
other participants know you're recording.

## Contributing

Issues and pull requests are welcome: see [CONTRIBUTING.md](CONTRIBUTING.md). The Python is
standard library only and the tests run with `python3 -m unittest discover tests`.

## License

[MIT](LICENSE)
