"""Which LLM ata talks to, and how. Standard library only.

ata needs an LLM for four things: summarizing a meeting, a 1:1 briefing, a team's state
of play, and the updates to share; plus the window's "Perguntar". All of them go through
`complete()` (one prompt in, text out) or `chat()` (a conversation), so the provider is
one setting:

  ATA_LLM_PROVIDER   claude-code (default)  the `claude` CLI (Claude Code), with your login;
                                            the only one that can read Jira, Confluence, Slack
                                            and Google Drive (through Claude's connectors)
                     anthropic              the Anthropic API
                     openai                 the OpenAI API, or any API that speaks it
                                            (OpenRouter, Azure, LM Studio, vLLM… set ATA_LLM_BASE_URL)
                     ollama                 a local model through Ollama: nothing leaves the Mac
  ATA_LLM_MODEL      the model (defaults: sonnet for claude-code, claude-sonnet-5-5 for
                     anthropic; required for openai and ollama, e.g. gpt-5 or qwen3:32b)
  ATA_LLM_BASE_URL   the API's address, for openai-compatible servers and a remote Ollama
  ATA_LLM_API_KEY    the API key; better kept in the Keychain:
                       security add-generic-password -s ata -a <provider> -w
  ATA_LLM_CONTEXT    Ollama's context window in tokens (default 32768: an hour of meeting
                     is ~15k tokens, and Ollama's own default would cut it silently)
"""

import json
import os
import shutil
import subprocess
import tempfile
import urllib.error
import urllib.request

from ata_i18n import tr

PROVIDERS = ("claude-code", "anthropic", "openai", "ollama")
PROVIDER = (os.environ.get("ATA_LLM_PROVIDER") or "claude-code").strip().lower()
MODEL = (os.environ.get("ATA_LLM_MODEL") or "").strip()
BASE_URL = (os.environ.get("ATA_LLM_BASE_URL") or "").strip().rstrip("/")
CONTEXT = int(os.environ.get("ATA_LLM_CONTEXT") or 32768)
DEFAULT_MODELS = {"claude-code": "sonnet", "anthropic": "claude-sonnet-5-5"}
DEFAULT_URLS = {"anthropic": "https://api.anthropic.com", "openai": "https://api.openai.com/v1",
                "ollama": "http://localhost:11434"}
MAX_TOKENS = 8192


class LLMError(RuntimeError):
    pass


def model():
    return MODEL or DEFAULT_MODELS.get(PROVIDER, "")


def base_url():
    return BASE_URL or DEFAULT_URLS.get(PROVIDER, "")


def label():
    """How to name the LLM to the user: "Claude", "gpt-5 (OpenAI)", "qwen3:32b (Ollama, local)"."""
    if PROVIDER == "claude-code":
        return "Claude"
    names = {"anthropic": "Anthropic", "openai": "OpenAI" if not BASE_URL else "API", "ollama": "Ollama, local"}
    return f"{model() or '?'} ({names.get(PROVIDER, PROVIDER)})"


def is_local():
    """True when nothing leaves the Mac (Ollama on this machine)."""
    return PROVIDER == "ollama" and any(h in base_url() for h in ("localhost", "127.0.0.1", "[::1]"))


def has_agent():
    """Claude Code reads files and uses connectors by itself; the APIs only get what ata sends."""
    return PROVIDER == "claude-code"


def problem():
    """Why the LLM can't be used right now, or "" when it can."""
    if PROVIDER not in PROVIDERS:
        return tr("unknown ATA_LLM_PROVIDER: {p} (use {ps})", p=PROVIDER, ps=", ".join(PROVIDERS))
    if PROVIDER == "claude-code":
        return "" if shutil.which("claude") else tr("needs Claude Code (claude) installed")
    if not model():
        return tr("ATA_LLM_MODEL is missing for the {p} provider", p=PROVIDER)
    if PROVIDER in ("anthropic", "openai") and not BASE_URL and not api_key():
        return tr("the API key is missing: ATA_LLM_API_KEY, or in the Keychain with "
                  "`security add-generic-password -s ata -a {p} -w`", p=PROVIDER)
    return ""


def available():
    return not problem()


def api_key():
    key = (os.environ.get("ATA_LLM_API_KEY") or "").strip()
    if key:
        return key
    try:
        out = subprocess.run(["security", "find-generic-password", "-s", "ata", "-a", PROVIDER, "-w"],
                             capture_output=True, text=True, timeout=10)
        return out.stdout.strip() if out.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


# ---------------------------------------------------------------- Claude Code and its connectors
#
# With ATA_ATLASSIAN=1 / ATA_SLACK=1 / ATA_GOOGLE=1, briefings and "Perguntar" let Claude
# read Jira and Confluence, Slack, and Google Drive/Docs through the connectors of the
# Claude account in use (see README). Only read tools are allowed: Claude can search and
# read, never create, send or change anything. They only exist with claude-code.

def _flag(name):
    return os.environ.get(name, "0") == "1" and PROVIDER == "claude-code"


ATLASSIAN = _flag("ATA_ATLASSIAN")
SLACK = _flag("ATA_SLACK")
GOOGLE = _flag("ATA_GOOGLE")

ATLASSIAN_READ_TOOLS = [
    "getAccessibleAtlassianResources", "atlassianUserInfo", "lookupJiraAccountId",
    "search", "fetch",
    "getJiraIssue", "searchJiraIssuesUsingJql", "getVisibleJiraProjects",
    "getJiraIssueRemoteIssueLinks", "getJiraProjectIssueTypesMetadata",
    "getConfluencePage", "searchConfluenceUsingCql", "getConfluenceSpaces",
    "getPagesInConfluenceSpace", "getConfluencePageDescendants",
    "getConfluencePageFooterComments", "getConfluencePageInlineComments", "getConfluenceCommentChildren",
    "getTeamworkGraphContext", "getTeamworkGraphObject",
]
# Server names as Claude Code sees them: `claude mcp add … atlassian` → "atlassian"; a claude.ai
# connector → "claude_ai_" + its name with spaces as underscores ("Atlassian MCP" →
# "claude_ai_Atlassian_MCP"). ATA_ATLASSIAN_SERVER adds another name if yours differs.
ATLASSIAN_SERVERS = ["atlassian", "claude_ai_Atlassian", "claude_ai_Atlassian_MCP", "claude_ai_Atlassian_Rovo"] + (
    [os.environ["ATA_ATLASSIAN_SERVER"]] if os.environ.get("ATA_ATLASSIAN_SERVER") else [])
SLACK_READ_TOOLS = [
    "slack_search_public", "slack_search_public_and_private", "slack_search_users",
    "slack_search_channels", "slack_read_channel", "slack_read_thread", "slack_read_user_profile",
    "slack_read_canvas", "slack_read_file", "slack_get_reactions", "slack_list_channel_members",
]
SLACK_SERVERS = ["claude_ai_Slack", "slack"] + (
    [os.environ["ATA_SLACK_SERVER"]] if os.environ.get("ATA_SLACK_SERVER") else [])
GOOGLE_READ_TOOLS = {
    "claude_ai_Google_Drive": ["read_file_content", "download_file_content", "get_file_metadata", "search_files",
                               "list_recent_files", "list_file_revisions", "list_shared_drives",
                               "get_shared_drive_metadata", "get_file_permissions"],
    "claude_ai_Google_Docs": ["read_doc"],
}

# Which Claude account: ATA_CLAUDE_CONFIG_DIR points `claude` at another profile (e.g.
# ~/.claude-work logged in with the company account), so work meetings and the company's
# Jira/Slack go through the company's Claude, not a personal one.
CLAUDE_CONFIG_DIR = os.environ.get("ATA_CLAUDE_CONFIG_DIR", "").strip()


def claude_env():
    env = dict(os.environ)
    if CLAUDE_CONFIG_DIR:
        env["CLAUDE_CONFIG_DIR"] = os.path.expanduser(CLAUDE_CONFIG_DIR)
    return env


def claude_cmd(*tools, connectors=True):
    """`claude -p` with the given tools allowed, plus the connectors' read tools when enabled."""
    allowed = list(tools)
    if connectors:
        if ATLASSIAN:
            allowed += [f"mcp__{s}__{t}" for s in ATLASSIAN_SERVERS for t in ATLASSIAN_READ_TOOLS]
        if SLACK:
            allowed += [f"mcp__{s}__{t}" for s in SLACK_SERVERS for t in SLACK_READ_TOOLS]
        if GOOGLE:
            allowed += [f"mcp__{s}__{t}" for s, names in GOOGLE_READ_TOOLS.items() for t in names]
        if ATLASSIAN or SLACK or GOOGLE:
            allowed.append("ToolSearch")  # in `claude -p`, MCP tools are loaded on demand through it
    return ["claude", "-p", "--model", model()] + (["--allowedTools", *allowed] if allowed else [])


# ---------------------------------------------------------------- the calls

def complete(prompt, *, system=None, json_mode=False, connectors=False, timeout=600):
    """One prompt in, the model's text out. `connectors`: let Claude Code use the read-only
    connectors (ignored by the other providers, which have none)."""
    why = problem()
    if why:
        raise LLMError(why)
    if PROVIDER == "claude-code":
        cmd = claude_cmd(connectors=connectors)
        if system:
            cmd += ["--append-system-prompt", system]
        try:
            out = subprocess.run(cmd, input=prompt, env=claude_env(), capture_output=True, text=True,
                                 timeout=timeout, cwd=tempfile.gettempdir())
        except subprocess.TimeoutExpired:
            raise LLMError(tr("Claude didn't answer in time"))
        if out.returncode != 0 or not out.stdout.strip():
            raise LLMError(out.stderr.strip()[:300] or tr("no answer"))
        return out.stdout.strip()
    return chat([{"role": "user", "content": prompt}], system=system, json_mode=json_mode, timeout=timeout)


def chat(messages, *, system=None, json_mode=False, timeout=600):
    """A conversation through an API provider: [{"role": "user"|"assistant", "content"}] → text."""
    why = problem()
    if why:
        raise LLMError(why)
    if PROVIDER == "claude-code":
        raise LLMError(tr("with Claude Code, conversations use claude's own sessions"))
    if PROVIDER == "anthropic":
        body = {"model": model(), "max_tokens": MAX_TOKENS, "messages": messages}
        if system:
            body["system"] = system
        data = _post(f"{base_url()}/v1/messages", body, {
            "x-api-key": api_key(), "anthropic-version": "2023-06-01"}, timeout)
        text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
    elif PROVIDER == "ollama":  # the native API: it's the one that takes a context size
        msgs = ([{"role": "system", "content": system}] if system else []) + messages
        body = {"model": model(), "messages": msgs, "stream": False, "options": {"num_ctx": CONTEXT}}
        if json_mode:
            body["format"] = "json"
        data = _post(f"{base_url()}/api/chat", body, {}, timeout)
        text = (data.get("message") or {}).get("content", "")
    else:  # openai and compatible servers
        msgs = ([{"role": "system", "content": system}] if system else []) + messages
        body = {"model": model(), "messages": msgs}
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        key = api_key()
        data = _post(f"{base_url()}/chat/completions", body, {"Authorization": f"Bearer {key}"} if key else {}, timeout)
        text = ((data.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
    if not text.strip():
        raise LLMError(tr("no answer"))
    return text.strip()


def _post(url, body, headers, timeout):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "User-Agent": "ata", **headers})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            return json.loads(res.read())
    except urllib.error.HTTPError as e:
        detail = e.read().decode(errors="replace")[:300]
        raise LLMError(f"{label()}: HTTP {e.code} {detail}")
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise LLMError(tr("{llm}: couldn't connect to {url} ({why})", llm=label(), url=url, why=getattr(e, "reason", e)))
    except ValueError:
        raise LLMError(tr("{llm}: invalid response", llm=label()))
