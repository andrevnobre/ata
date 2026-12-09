# Second brain

A personal knowledge base of meetings, people and teams. Open a coding agent in this folder
(Claude Code, Codex, Gemini CLI…: `cd ~/second-brain && claude`) to ask about it. This file
(AGENTS.md) is the guide for any of them; CLAUDE.md only imports it, for Claude Code.

The structure (folders, frontmatter keys, section headings) is in English. The content is in
the language each meeting was held in, so notes may be in different languages: answer in the
language of the question, quoting the notes as they are.

## Structure

- `meetings/YYYY-MM-DD-HHMM-slug.md`: one note per meeting, written by `ata` (https://github.com/andrevnobre/ata).
  - Frontmatter: `date`, `duration_min`, `title`, `type` (`1:1`, `team`, `client`, `interview`,
    `other`), `participants`, `tags`, `audio`, `invitees` (from the calendar, `Name <email>`), and
    `teams` when the meeting was linked to teams by hand.
  - Sections: Summary, Decisions, Action items (a snapshot of what was agreed), Topics, Transcript.
  - In the transcript, "Me" is the owner of these notes. The other participants appear by name
    when their voice was recognized or the conversation made it clear, or as "Speaker 1",
    "Speaker 2"… (voices told apart automatically; they can be mixed up now and then).
    "Others" = the voices couldn't be told apart. It's automatic speech recognition, so names
    and technical terms may be wrong.
- `people/<name>.md`: one page per person. Frontmatter `name`, `role`, `aliases` (other
  spellings of the name), `email` (matches calendar invites), `last_meeting`. The "Notes" section
  is written by hand (`ata` only appends dated lines when the user confirms one in the window's
  Ask page); the "Timeline" has one entry per meeting (newest first) with what's worth
  remembering about the person.
- `people/attachments/<name>/`: documents about the person (old 1:1 notes, reviews, career
  plans), often from before `ata`. For .docx/.pdf/.rtf there's a `<file>.txt` next to it with the
  text: read that one. Added in the window or with `ata attach "Name" <file>`.
- `teams/<name>.md`: a team. Frontmatter `name`, `members` (names as in `people/`), `aliases`,
  `jira` (project keys), `confluence` (spaces), `slack` (channels); a "Notes" section by hand. A
  meeting belongs to the team if its title names it or if the members are most of its
  participants, unless the note has `teams: [...]` in its frontmatter (chosen by hand; `[]` = none).
- `commitments.md`: checklist of who committed to what, with a deadline (`· due YYYY-MM-DD`)
  and a link to the meeting. Indented lines under an item are its description ("📅 …" means it's
  in the calendar, "✔ done YYYY-MM-DD" when it was ticked). This is where `[x]` is ticked when
  something gets done (the source of truth, not the meeting notes).
- `decisions.md`: decisions per meeting, newest first.
- `meetings/audio/`: each meeting's compressed audio (m4a). Not in git.
- `.ata/`: `ata`'s own data (recordings being processed, voice prints, briefings in
  `.ata/briefings/<person>.md`, updates in `.ata/updates/`). Don't edit by hand.

Every automatic entry links back to its meeting with `[[meetings/<file>|…]]`.
`ata refresh meetings/<note>.md` summarizes a note again and updates that meeting's people,
commitments and decisions without duplicating them (useful after fixing names in the transcript).

## How to answer

- Always cite the source note (path + date) and, when relevant, the transcript timestamp.
- For "what's still to do", use `commitments.md` (`- [ ]`).
- For questions about a person, start at `people/<name>.md` and follow the links to the
  meetings; also look in `people/attachments/<name>/`.
- To prepare a 1:1 with someone (or run `ata briefing "Name"`): the person's notes and timeline,
  their open commitments and the owner's commitments to them, and topics left open last time.
- If the user corrects something:
  - a misheard name: edit the note and, if it's a person, add the wrong spelling to `aliases`;
  - a commitment that's done: tick `[x]` in `commitments.md`;
  - a "Speaker N" identified: run `ata name meetings/<note>.md "Speaker N" "Name"` (renames it,
    keeps the voice for future meetings and summarizes again). Also possible in the Ata window.
