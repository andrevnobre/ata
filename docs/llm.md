# LLMs and connectors

Recording, transcription and voice separation never use an LLM: they run on the Mac. An LLM is
used for the summary of each meeting, briefings, updates and *Ask*. All of them are optional:
`--no-summary` (or *Summarize meetings* off in the menu) leaves you with transcripts only.

## Choosing one

| Provider | `ATA_LLM_PROVIDER` | What leaves the Mac | Notes |
|---|---|---|---|
| [Claude Code](https://claude.com/claude-code) | `claude-code` (default) | the transcript, to your Claude account | The only one that reads Jira, Confluence, Slack and Google Drive (below). *Ask* runs as an agent over the folder. |
| Anthropic API | `anthropic` | the transcript, to Anthropic | Default model `claude-sonnet-5-5` |
| OpenAI or any compatible API | `openai` | the transcript, to that API | OpenAI, OpenRouter, Azure, LM Studio, vLLM… (`ATA_LLM_BASE_URL`) |
| [Ollama](https://ollama.com) | `ollama` | **nothing**, when Ollama runs on this Mac | Pick a model with at least 32k tokens of context |

```bash
# a local model: nothing leaves the Mac (ollama pull qwen3:32b first)
printf 'ATA_LLM_PROVIDER=ollama\nATA_LLM_MODEL=qwen3:32b\n' >> ~/.config/ata/env

# OpenAI, with the key in the Keychain
security add-generic-password -s ata -a openai -w      # paste the key
printf 'ATA_LLM_PROVIDER=openai\nATA_LLM_MODEL=gpt-5\n' >> ~/.config/ata/env

# Anthropic
security add-generic-password -s ata -a anthropic -w
printf 'ATA_LLM_PROVIDER=anthropic\n' >> ~/.config/ata/env
```

API keys can also go in `ATA_LLM_API_KEY`, but the Keychain keeps them out of plain files.
See [configuration](configuration.md) for every setting.

A small local model will do worse on long meetings than a large hosted one. Ollama's own context
default would cut a long meeting, so ata asks for 32k tokens (`ATA_LLM_CONTEXT`).

## Languages

The prompts are in English and ask for answers in the language of the notes. Each meeting is
summarized in the language it was held in (kept as `language:` in the note); briefings and
updates follow the language most of their notes are in.

## How *Ask* works

*Ask* works with every provider, in two ways:

- **Claude Code** reads the folder itself, as an agent (Read, Grep, Glob, read-only), guided by
  `AGENTS.md`. Replies resume the same Claude session.
- **The other providers** can't open files, so ata picks the notes that matter for each question:
  a keyword ranking (BM25) over summaries, transcripts, people and team pages, decisions and
  documents, plus the pages of the people the question names and the open commitments. They're
  sent with `AGENTS.md` as the guide; the conversation is kept in `.ata/conversations/`.

An agent finds more on broad questions ("everything about X this year"); for "what did we agree
with X?" both do well.

Neither can write to the second brain. When something is worth recording, the answer ends with a
proposal (a commitment, or a note on a person) that the window shows as an editable card; it's
only written when you confirm it.

## Jira, Confluence, Slack and Google Drive

With Claude Code as the LLM, briefings and *Ask* can read your work tools through the connectors
of your Claude account:

| Setting | What it reads |
|---|---|
| `ATA_ATLASSIAN=1` | Jira and Confluence (Cloud), through [Atlassian's MCP server](https://developer.atlassian.com/cloud/rovo-mcp/guides/getting-started/): what each person delivered or has stuck since the last 1:1, the current state of tickets mentioned in meetings, pages they wrote |
| `ATA_SLACK=1` | Slack, through the claude.ai Slack connector: requests, blockers and unanswered questions from the last two weeks; *Ask* can search channels and DMs |
| `ATA_GOOGLE=1` | Google Drive and Docs files, for *Ask* (say, a doc linked in a Slack message) |

Claude only ever gets the **read** tools of each connector: it can search and read, never create,
send, schedule, draft, react or change anything.

Fill in each person's email (in the window, or `email:` on their page) so their Jira account is
found.

## A company Claude account

If your work runs on a company Claude account, point ata at it, so work meetings (summaries
included) go through the company's Claude and not a personal one:

```bash
# 1. a Claude Code profile for the company account
CLAUDE_CONFIG_DIR=~/.claude-work claude     # then /login with the company account

# 2. in that session, /mcp: if the company's Atlassian connector isn't listed, add it
CLAUDE_CONFIG_DIR=~/.claude-work claude mcp add --scope user --transport http atlassian https://mcp.atlassian.com/v2/mcp
#    and authenticate it with /mcp

# 3. tell ata
printf 'ATA_CLAUDE_CONFIG_DIR=~/.claude-work\nATA_ATLASSIAN=1\n' >> ~/.config/ata/env
```

Slack and Google Drive come from that account's connectors (claude.ai → Settings → Connectors);
add `ATA_SLACK=1` / `ATA_GOOGLE=1`.
