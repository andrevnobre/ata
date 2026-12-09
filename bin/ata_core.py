"""The second brain's format and the helpers every part of ata uses: settings, folder and
file names, frontmatter, slugs, JSON state files, logging.
"""

import datetime as dt
import json
import os
import re
import subprocess
import unicodedata
from pathlib import Path


HOME = Path.home()


def load_config(path=HOME / ".config/ata/env"):
    """KEY=VALUE lines; real environment variables win."""
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        key, sep, value = line.strip().partition("=")
        if sep and not key.startswith("#"):
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


load_config()
import ata_llm as llm  # noqa: E402,F401  (reads the settings load_config just put in the environment)
from ata_i18n import tr  # noqa: E402,F401


BRAIN = Path(os.environ.get("ATA_BRAIN", HOME / "second-brain"))


# ---------------------------------------------------------------- the second brain's format
#
# Everything ata reads back from the files is named here, in English, whatever language
# the meetings are in: folders, frontmatter keys, section headings, transcript labels.
# The content (summaries, notes, commitments) stays in the language of each meeting.
# Brains written by older versions (Portuguese names: reunioes/, pessoas/, "## Notas"…)
# are converted once by `ata migrate` (see ata_migrate.py).


SCHEMA = 2


STATE = BRAIN / ".ata"                    # ata's own data: not for editing by hand


BRAIN_INFO = STATE / "brain.json"         # {"schema": 2}


MEETINGS = BRAIN / "meetings"


AUDIO = MEETINGS / "audio"


RECORDINGS = STATE / "recordings"


TRASH = STATE / "trash"


ME = "Me"                                 # the owner's own track in a transcript


OTHERS = "Others"                         # the other side, when voices couldn't be told apart


SPEAKER = "Speaker"                       # "Speaker 1", "Speaker 2"…: voices told apart, not named yet


SPEAKER_LABEL = re.compile(rf"{SPEAKER} \d+")


TRANSCRIPT = "## Transcript"


NOTES = "## Notes"


DUE = " · due "                           # "- [ ] **Who**: what · due 2026-12-10 · [[meetings/…]]"


MODELS = HOME / ".local/share/ata/models"


WHISPER_MODEL = MODELS / "ggml-large-v3-turbo-q5_0.bin"


VAD_MODEL = MODELS / "ggml-silero-v5.1.2.bin"


LANG = os.environ.get("ATA_LANG", "pt")


OWNER = os.environ.get("ATA_OWNER", "").strip()


DIARIZE = os.environ.get("ATA_DIARIZE", "1") != "0"


REPO = Path(__file__).resolve().parent.parent


RECORDER = REPO / "macos/.build/out/Products/Release/ata-rec"


DIARIZE_SCRIPT = REPO / "bin/ata-diarize"


DIARIZE_PYTHON = HOME / ".local/share/ata/venv/bin/python"


# Phrases Whisper hallucinates over silence or music, especially in Portuguese.
HALLUCINATIONS = re.compile(
    r"amara\.org|legendas? (pela|por)|obrigad[oa] por assistir|inscreva-se|"
    r"subtitles by|^\W*(música|music|aplausos)\W*$",
    re.IGNORECASE,
)


def log(msg):
    print(f"\033[2m›\033[0m {msg}", flush=True)


def run(cmd, **kw):
    return subprocess.run(cmd, check=True, **kw)


def norm(text):
    return re.sub(r"[^a-z0-9 ]", "", unicodedata.normalize("NFKD", text.lower()))


VOICES = STATE / "voices.json"          # {name: {"vector": [...], "samples": n}}


SPEAKERS = STATE / "speakers"           # <meeting stem>.json: {label: {...}}


def load_json(path, default):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return default


def save_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False))
    tmp.replace(path)


def slugify(text):
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")[:60] or "meeting"


def yaml_list(items):
    return "[" + ", ".join(json.dumps(i, ensure_ascii=False) for i in items) + "]"


# ---------------------------------------------------------------- second brain
#
# Besides one note per meeting, ata keeps three kinds of files up to date. All plain
# Markdown, safe to edit by hand; every automatic entry links back to its meeting
# ([[meetings/<stem>|…]]), which is also how re-processing a meeting replaces its
# entries instead of duplicating them.
#
#   people/<name>.md    one page per person: free notes (never touched) + a timeline
#   commitments.md      who committed to what, as a checklist
#   decisions.md        decisions, newest meeting first
#   teams/<name>.md     a team: members, Jira projects, Confluence spaces, Slack channels, notes
#   people/attachments/<name>/   documents about a person (the originals, plus a
#                                "<file>.txt" with the text of the ones that aren't text)


PEOPLE = BRAIN / "people"


ATTACHMENTS = PEOPLE / "attachments"


TEAMS = BRAIN / "teams"   # teams/<name>.md: members, and where the team lives in Jira/Confluence/Slack


COMMITMENTS = BRAIN / "commitments.md"


DECISIONS = BRAIN / "decisions.md"


TIMELINE = "## Timeline"


MEETING_TYPES = ("1:1", "team", "client", "interview", "other")


SECTIONS = {"summary": "## Summary", "decisions": "## Decisions", "actions": "## Action items",
            "topics": "## Topics"}


NO_SPEECH = "_(no speech detected)_"


ATTENDED = "Attended the meeting."   # a timeline entry when the summary had nothing on the person


PERSON_TEMPLATE = """---
name: {name}
role: ""
aliases: []
last_meeting: {date}
---

# {title}

## Notes

<!-- Yours to write: ata only adds a dated line here when you confirm one proposed in Ask. -->

{timeline}

<!-- ata adds an entry for each meeting this person is in, newest first. -->
"""


COMMITMENTS_HEADER = """# Commitments

<!-- ata adds what was agreed in each meeting here.
     Tick [x] when it's done; edit or delete lines as you like. -->
"""


DECISIONS_HEADER = """# Decisions

<!-- ata adds each meeting's decisions here, newest first. -->
"""


def frontmatter(text):
    """Minimal YAML frontmatter reader for the flat key: value pairs ata writes."""
    m = re.match(r"---\n(.*?)\n---\n", text, re.S)
    out = {}
    for line in (m.group(1).splitlines() if m else []):
        key, sep, value = line.partition(":")
        if not sep:
            continue
        value = value.strip()
        try:
            out[key.strip()] = json.loads(value) if value[:1] in '["' else value
        except ValueError:
            out[key.strip()] = value
    return out


def set_frontmatter(text, key, value):
    return re.sub(rf"(?m)^{key}:.*$", f"{key}: {value}", text, count=1)


DONE_SUGGESTIONS = STATE / "done-suggestions.json"   # [{"line", "stem", "evidence"}]


MENTIONS = STATE / "mentions.json"   # {name: [{"stem", "title", "date", "notes"}]}


IGNORED = STATE / "ignored-people.json"   # [slug, ...]


DISTINCT = STATE / "distinct-people.json"   # [[slug, slug], ...]


LIXO_PESSOAS = TRASH / "people"


def meeting_link(stem, label):
    return f"[[meetings/{stem}|{label}]]"


def upsert_section(text, level, stem, block):
    """Replace (or add) the section of `text` that links to meeting `stem`, keeping
    sections ordered newest first. Sections start with `level` (e.g. "### ")."""
    preamble, *sections = re.split(rf"(?m)^(?={re.escape(level)})", text)
    sections = [s for s in sections if f"[[meetings/{stem}|" not in s.splitlines()[0]]
    if block:
        sections.append(block.rstrip("\n") + "\n\n")

    def key(section):
        m = re.search(r"\[\[meetings/([^|\]]+)", section.splitlines()[0])
        return m.group(1) if m else ""
    sections.sort(key=key, reverse=True)
    body = "".join(sections).rstrip("\n")
    return preamble.rstrip("\n") + ("\n\n" + body if body else "") + "\n"


def today_label():
    return f"{dt.date.today():%Y-%m-%d} ({dt.date.today():%A})"


BRIEFINGS = STATE / "briefings"


UPDATES = STATE / "updates"


DONE_MARK = "✔ done "  # detail line under a ticked commitment: "  ✔ done 2026-12-04"


BACKUPS = HOME / ".local/share/ata/backups"
