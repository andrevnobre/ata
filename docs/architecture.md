# How ata works

```
 microphone ─┐                    ┌─ whisper.cpp ─┐
             ├─ Ata.app / ata ────┤               ├─► transcript ─► LLM ─► meetings/<note>.md
 system audio┘  (process tap)     └─ sherpa-onnx ─┘   who said what  summary        │
                                     (voices)                       (optional)     ▼
                                                                    people/, commitments.md,
 └──────────────── always on the Mac ─────────────────┘             decisions.md, teams/
```

1. **Record.** The microphone and the Mac's system audio (Zoom, Meet, Teams, anything) are captured
   as two tracks with a Core Audio process tap: no bot joins the call and no virtual audio driver is
   needed. Your own voice is always "Me", because it's a track of its own.
2. **Transcribe.** Each track goes through [whisper.cpp](https://github.com/ggml-org/whisper.cpp)
   (large-v3-turbo, with Silero voice activity detection), at word level so every word lands at
   the right time. Common Whisper hallucinations over silence are filtered out. Without headphones,
   the mic picks up the other side through the speakers: those echoed segments are detected and
   dropped.
3. **Tell voices apart.** Meanwhile the other side's track is diarized with
   [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) (pyannote segmentation + WeSpeaker
   embeddings, on the Neural Engine via CoreML), and each word is attributed to the voice speaking
   at that moment: "Speaker 1", "Speaker 2"… Voices you named before are recognized by their
   voice print.
4. **Summarize.** The LLM turns the transcript into a title, meeting type, summary, decisions,
   commitments with dates, topics, participants, notes about each person, and the language it was
   held in. It replaces "Speaker 2" with a real name when the conversation makes it clear.
5. **File.** A Markdown note with YAML frontmatter, plus an `.m4a` (~25–30 MB per hour); the raw
   WAVs are deleted. The meeting is then spread into the people pages, `commitments.md`,
   `decisions.md` and teams ([the second brain](second-brain.md)).

## What leaves the Mac

| | Where it runs |
|---|---|
| Audio, transcription, voice separation, voice prints | Always on the Mac |
| Summaries, briefings, updates, *Ask* | The LLM you choose; on the Mac with Ollama; off with `--no-summary` |
| Jira, Confluence, Slack, Google Drive | Only with Claude Code and the flag on; read tools only |

## Principles

- **Plain files are the source of truth.** No database, no hidden state that matters: everything
  ata knows can be read, edited, versioned and searched without ata.
- **The LLM proposes, you decide.** Summaries are written into notes, but anything uncertain
  (who a voice is, whether two pages are one person, whether something got done) becomes a
  question in *To review*, and *Ask* can only propose writes that you confirm.
- **Your edits win.** Re-summarizing a meeting replaces its automatic entries, never your notes,
  ticks or edits.
- **Nothing to install beyond the Mac.** The Python is standard library only, the window has no
  build step, the app uses only Apple's frameworks.

## The code

```
bin/ata                     the command line; re-exports every module's names as `ata.<name>`
bin/ata_core.py             settings, the second brain's format, small helpers
bin/ata_brain.py            people, commitments, decisions, teams, documents
bin/ata_pipeline.py         recording → transcript → voices → summary → note
bin/ata_briefings.py        briefings and the weekly update
bin/ata_migrate.py          export, older second brains, the guide for agents
bin/ata_llm.py              the LLM providers (Claude Code, Anthropic, OpenAI-compatible, Ollama)
bin/ata_search.py           picks the notes to send with a question to an API model
bin/ata_i18n.py             interface language (en, pt-PT, pt-BR)
bin/ata_server.py           the window's local web server (`ata serve`)
bin/ata-diarize             speaker separation + voice prints (sherpa-onnx, own virtualenv)
web/                        the window: HTML, CSS and JavaScript, no build step
macos/Sources/AtaCore       the recorder: mic + Core Audio process tap → WAV
macos/Sources/ata-rec       the recorder as a command
macos/Sources/AtaBar        the menu bar app, its window (WKWebView), calendar (EventKit)
macos/scripts/              build-app.sh (Ata.app), make-dmg.sh (a release)
scripts/setup-deps.sh       dependencies, models, the second brain (used by install.sh and the app)
scripts/demo-brain.py       a made-up second brain, to try the window
scripts/screenshots.sh      retakes docs/images/ from the demo
templates/                  AGENTS.md for a new second brain
tests/                      unit tests, on a throwaway second brain
```

The modules depend on each other in one direction: `ata_core` ← `ata_brain` ← `ata_pipeline`,
`ata_briefings`; `ata_migrate` only needs `ata_core`. Settings are read once, by `ata_core`,
before anything else imports `ata_llm` or `ata_i18n`.

## The window's server

`ata_server.py` serves `web/` and a small JSON API over the same files, standard library only:

- bound to `127.0.0.1`;
- only requests whose `Host` is `127.0.0.1` or `localhost` are answered (against DNS rebinding);
- every request that changes something needs an `X-Ata: 1` header, which a page from another site
  can't send without a CORS preflight that the server never approves;
- one writer at a time (a lock), and every write goes straight to the Markdown files.

The menu bar app starts it (`ata serve --no-browser`) and shows it in a WKWebView; `ata serve`
opens it in your browser.

## Tests

```bash
python3 -m unittest discover tests
```

Standard library only. Every test runs against a throwaway HOME and second brain, so they never
touch your notes, config or Keychain. They cover what reads and rewrites the Markdown: filing,
re-filing and deleting meetings, merging people, the window's commitment edits, the migration from
older second brains, export, the LLM providers (against a fake server), *Ask*'s retrieval and the
translations. CI runs them on macOS's own `python3` and on Python 3.13, checks the JavaScript and
builds the Swift code.
