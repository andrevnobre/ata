# The second brain

Everything ata knows lives in one folder of plain Markdown, `~/second-brain` by default
(`ATA_BRAIN`). There is no database: the window, the CLI and any agent you point at the folder
all read and write the same files. Open it in Obsidian, VS Code or a terminal, edit anything by
hand, put it in git if you like (audio is git-ignored).

```
~/second-brain/
├── AGENTS.md            how an agent (Claude Code, Codex, Cursor…) should read and answer from this folder
├── CLAUDE.md            "@AGENTS.md": the same guide, for Claude Code
├── meetings/            one note per meeting
│   └── audio/           the compressed recordings (.m4a, ~25–30 MB per hour)
├── people/<name>.md     one page per person: your notes + a timeline of every meeting with them
├── people/attachments/<name>/   documents about a person + their extracted text
├── teams/<name>.md      a team: members, Jira projects, Confluence spaces, Slack channels, notes
├── commitments.md       who committed to what and by when; tick [x] when done
├── decisions.md         decisions, newest first
└── .ata/                ata's own data (voice prints, review answers, briefings, updates, trash)
```

The structure (folder names, frontmatter keys, section headings) is always English. The
content (summaries, notes, commitments) is written in the language each meeting was held in, so a
team that mixes languages gets each meeting in its own.

## A meeting note

```markdown
---
date: 2026-12-07 11:00
duration_min: 31
title: "1:1 Priya"
type: "1:1"                     # 1:1, team, client, interview or other
language: en
participants: ["Priya Shah"]
tags: []
audio: audio/2026-12-07-1100-1-1-priya.m4a
invitees: ["Priya Shah <priya.shah@example.com>"]
---

# 1:1 Priya

## Summary

Priya wants to move toward staff engineer. …

## Action items

- **Priya Shah**: Draft the queue reliability proposal (due 2026-12-16)
- **Me**: Share the staff engineer expectations doc with Priya (due 2026-12-08)

## Transcript

**[00:00:03] Priya Shah:** I've been thinking about the staff path.

**[00:00:15] Me:** The incident follow-up could be it: queue reliability across all teams.
```

`Me` is always you (your microphone is a track of its own). The other side's voices are told
apart as `Speaker 1`, `Speaker 2`… and get real names from the invite, the conversation ("Priya,
can you…?") or from you. When a meeting can't be summarized (no LLM, or `--no-summary`), the note
has the transcript only.

The note's action items are a snapshot. The list you work from is `commitments.md`.

## People

```markdown
---
name: "Priya Shah"
role: "Senior Engineer"
aliases: []                     # other spellings: "Pri", "Priya S."
last_meeting: 2026-12-08
email: "priya.shah@example.com"
---

# Priya Shah

## Notes

<!-- Yours to write: ata only adds a dated line here when you confirm one proposed in Ask. -->

Great at incident leadership. Next step: influence beyond the team.

## Timeline

### 2026-12-07 · [[meetings/2026-12-07-1100-1-1-priya|1:1 Priya]]

- Wants to grow toward staff engineer
- Will lead queue reliability across teams
```

*Notes* is yours: ata never rewrites it. The timeline has one entry per meeting, newest first,
each linking back to its meeting. Summarizing a meeting again replaces that meeting's entry
instead of adding a second one.

**Who is who.** The calendar invite is the source of truth. Invitees (name and email) are kept
in the meeting note, so when the conversation only says "Inês", the page is "Inês Souza", gets
her email, and keeps "Inês" as an alias. In a 1:1 the one unknown voice is taken to be the
invitee until you confirm. People who were only talked about ("Jordan in finance should see
this") don't get a page: they wait in *To review* until you choose to follow them.

**Voices.** Name a voice once (in the window, or `ata name`) and ata recognizes it in later
meetings. Voice prints are kept in `.ata/voices.json` and never leave the Mac.

## Commitments

```markdown
- [ ] **Priya Shah**: Draft the queue reliability proposal · due 2026-12-16 · [[meetings/2026-12-07-1100-1-1-priya|2026-12-07]]
- [x] **Diego Ramos**: Add backoff to the refund consumer · due 2026-12-05 · [[meetings/…|2026-11-25]]
  ✔ done 2026-12-08
- [ ] **Alex Morgan**: Swap Diego out of next week's on-call · due 2026-12-10 · [[meetings/…|2026-12-03]]
  Talk to Tom first: he's next in the rotation.
  📅 Thu 10 Dec 09:00
```

One line per commitment. Indented lines under it belong to it: a description, the day it was
ticked (`✔ done`, which the weekly update uses), a calendar block. Your own commitments carry
your name (`ATA_OWNER`).

You can tick, edit, describe, postpone or delete them in the window, or edit the file. When a
meeting is summarized again, what you touched stays as it is (ticked, edited, with details); a
rephrased duplicate isn't added; untouched items the new summary dropped go away. When a later
meeting talks about something as done, *To review* asks whether to tick it.

Commitments can go into your calendar as a time block: the app writes the event straight into
any calendar the Mac knows (Google included, if it's in Internet Accounts); a plain browser gets
an `.ics`.

## Decisions

`decisions.md` gathers every meeting's decisions under a heading per meeting, newest first.

## Teams

```markdown
---
name: "Payments"
members: ["Priya Shah", "Diego Ramos", "Tom Becker", "Mei Chen"]
aliases: []                     # how the team shows up in meeting titles
jira: ["PAY"]
confluence: []
slack: ["#payments-eng"]
---
```

Nothing needs tagging. A meeting belongs to a team when its title names the team, or when the
team's members are most of the people in it (a 1:1 with a member counts), so it stays right as
the team changes. You can link or unlink a meeting by hand, which is kept as `teams: [...]` in
the note and survives re-summarizing.

The team page gathers its meetings, open commitments and decisions. *State of play* (or
`ata briefing --team "Payments"`) has the LLM write where the team stands, also reading the
team's Jira projects, Confluence spaces and Slack channels when those are connected
([LLMs and connectors](llm.md)).

## To review

What ata wasn't sure about becomes a question you answer with one click, on one page. The
notification after a meeting says how many there are.

- **The same person?** Two pages that look like one person ("Sam" / "Samantha Lee", "Nico" /
  "Nicolas"). *Yes, merge* folds one into the other: meetings, notes, documents, teams,
  commitments and voice; the other name stays as an alias.
- **Unidentified voices**, with the invitees and participants as suggestions. Naming one also
  hands over what "Speaker 2" committed to.
- **Commitments that look done**, because a later meeting said so.
- **Overdue commitments**: done, one more week, or drop.
- **People only mentioned**: follow them (they get a page with those meetings) or ignore the name.
- **People or meetings that look like they belong to a team.**

Answers are remembered, so the same question isn't asked twice.

## Briefings and updates

**1:1 briefing.** *Prepare 1:1* on a person (or `ata briefing "Priya"`) writes: open
commitments both ways, topics to pick up, suggested questions. With calendar access, the menu
bar app prepares it by itself a few minutes before a 1:1 and notifies you.

**Updates to share.** *Update* (or `ata week`) writes what you did in a period, from its
meetings, its decisions and the commitments ticked in it, plus anything you add:

- a [State of me](https://www.atlassian.com/software/confluence/templates/lennys-state-of-me)
  for your manager: blockers and what you need, current priorities, what's on your radar;
- a [5-15](https://lethain.com/weekly-updates/) for peers: what moved, decisions, next steps, risks.

Edit it in the page and copy it as Markdown. Past ones are kept in `.ata/updates/`. On Friday
afternoons the menu bar app can prepare the week's *State of me* by itself.

## Bringing your history in

Drop documents on a person's page (or `ata attach "Priya" 1on1-notes.docx review-2025.pdf`):
old 1:1 notes, performance reviews, career plans. md, txt, doc/docx, pdf, rtf, odt and html are
read locally with what macOS ships (`textutil`, PDFKit). Their text goes into that person's
briefings (newest first, up to ~60k characters) and is searchable by *Ask*. From Google Docs, use
File → Download → .docx or .md.

## Editing by hand

Everything is safe to edit. A few things help ata keep up:

- Add other spellings of a name to `aliases`, so future meetings land on the same page.
- Keep the `[[meetings/…|…]]` links on automatic entries: they're how ata finds a meeting's
  entries again to replace or remove them.
- Rename or delete freely; `ata delete meetings/<note>.md` removes a meeting *and* every entry it
  left elsewhere (people, decisions, untouched commitments), moving its files to `.ata/trash/`.

## Exporting and moving

`ata export` (or **Export the second brain…** in the menu, which saves to Downloads) writes
everything into one `.zip`: notes, people, teams, commitments, decisions, documents, audio, and
ata's own data (voice prints, briefings, updates, pending recordings, your review answers).
Unzipped it's the same folder: point `ATA_BRAIN` at it on another Mac. `--no-audio` and
`--no-trash` make it smaller.

## Second brains from older versions

Before the structure moved to English, folders and headings were Portuguese (`reunioes/`,
`pessoas/`, `compromissos.md`, "## Notas", "Pessoa 2"…). The first time a newer ata opens one, it
saves a full export to `~/.local/share/ata/backups/`, then renames folders, frontmatter keys,
headings and labels in place. What meetings, notes and commitments say isn't touched. `ata migrate`
does the same by hand. If the folder is a git repository, commit afterwards: git sees the renames.
