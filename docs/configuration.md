# Configuration

Settings go in `~/.config/ata/env`, one `KEY=value` per line. Both the app and the CLI read it
(the menu bar app doesn't see your shell's environment). For the CLI, real environment variables
win over the file.

```bash
ATA_OWNER=Alex Morgan
ATA_LANG=en
ATA_LLM_PROVIDER=ollama
ATA_LLM_MODEL=qwen3:32b
```

## Recording and transcription

| Variable | Default | Meaning |
|---|---|---|
| `ATA_BRAIN` | `~/second-brain` | Where notes and audio are stored |
| `ATA_OWNER` | (none) | Your name, so the summary knows who "Me" is and your commitments carry it |
| `ATA_LANG` | `pt` | Spoken language for Whisper (`en`, `es`…, or `auto` to detect) |
| `ATA_DIARIZE` | `1` | `0` to skip separating the other participants' voices |
| `ATA_DIARIZE_THRESHOLD` | `0.5` | Voice clustering threshold: lower → more speakers |
| `ATA_VOICE_THRESHOLD` | `0.6` | How close a voice must be to a known one to get its name |

## LLM

| Variable | Default | Meaning |
|---|---|---|
| `ATA_LLM_PROVIDER` | `claude-code` | `anthropic`, `openai` (or any compatible API) or `ollama` |
| `ATA_LLM_MODEL` | per provider | `sonnet` with Claude Code, `claude-sonnet-5-5` with Anthropic; required for `openai` and `ollama` |
| `ATA_LLM_BASE_URL` | per provider | The API's address: OpenRouter, Azure, LM Studio, vLLM, a remote Ollama… |
| `ATA_LLM_API_KEY` | (none) | The API key. Better in the Keychain: `security add-generic-password -s ata -a <provider> -w` |
| `ATA_LLM_CONTEXT` | `32768` | Ollama's context window in tokens |
| `ATA_CLAUDE_CONFIG_DIR` | (none) | Claude Code profile to use, e.g. `~/.claude-work` for a company account |
| `ATA_ATLASSIAN` | `0` | `1`: briefings and *Ask* read Jira and Confluence (Claude Code only) |
| `ATA_SLACK` | `0` | `1`: briefings and *Ask* read Slack (Claude Code only) |
| `ATA_GOOGLE` | `0` | `1`: *Ask* reads Google Drive and Docs (Claude Code only) |

More in [LLMs and connectors](llm.md).

## Interface

| Variable | Default | Meaning |
|---|---|---|
| `ATA_UI_LANG` | the Mac's language | The app, the window and CLI messages: `en`, `pt-PT` or `pt-BR`. Meetings keep their own language. |

## Where things are

| Path | What |
|---|---|
| `~/second-brain/` | Your notes ([the second brain](second-brain.md)) |
| `~/.config/ata/env` | These settings |
| `~/.local/share/ata/models/` | Whisper, voice activity and speaker models (~1 GB) |
| `~/.local/share/ata/venv/` | Python environment for speaker separation |
| `~/.local/share/ata/backups/` | Copies made before converting an older second brain |
| `~/.local/bin/ata` | The CLI (a link into the repository) |
| `~/Applications/Ata.app` | The menu bar app |
