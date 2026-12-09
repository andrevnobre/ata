"""Exporting the second brain, converting one written by an older ata, and the guide for
agents (AGENTS.md / CLAUDE.md) in its folder.
"""

import datetime as dt
import json
import os
import re
import shutil
import sys
from pathlib import Path

from ata_i18n import tr
from ata_core import (  # noqa: F401
    ATTENDED, AUDIO, BACKUPS, BRAIN, BRAIN_INFO, BRIEFINGS,
    COMMITMENTS, COMMITMENTS_HEADER, DECISIONS, DECISIONS_HEADER, DONE_MARK, DONE_SUGGESTIONS,
    DUE, ME, MEETINGS, MENTIONS, NOTES, NO_SPEECH,
    OTHERS, PEOPLE, RECORDINGS, REPO, SCHEMA, SECTIONS,
    SPEAKER, SPEAKERS, STATE, TEAMS, TIMELINE, TRANSCRIPT,
    TRASH, UPDATES, load_json, log, save_json,
)


# ---------------------------------------------------------------- export
#
# The whole second brain in one .zip, for keeping a copy elsewhere or moving to another
# Mac: notes, people, teams, commitments, decisions, documents, audio, and ata's own
# data (voice prints, briefings, updates, pending recordings, what you answered in
# "Para rever"). Unzipped, it's the same folder: point ATA_BRAIN at it.


STORED_EXT = {".m4a", ".wav", ".mp3", ".zip", ".gz", ".png", ".jpg", ".jpeg", ".pdf", ".docx"}  # already compressed


def export_brain(out_dir=None, audio=True, trash=True, quiet=False):
    """Write <out_dir>/ata-export-<when>.zip with everything in the second brain
    (under a "second-brain/" folder). Returns the zip's path."""
    import zipfile
    if not BRAIN.is_dir():
        sys.exit(tr("there's no second brain in {path}", path=BRAIN))
    out_dir = Path(out_dir or Path.cwd()).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / f"ata-export-{dt.datetime.now():%Y-%m-%d-%H%M%S}.zip"
    partial = target.with_suffix(".zip.partial")
    skip_dirs = set()
    if not audio:
        skip_dirs |= {AUDIO.resolve(), RECORDINGS.resolve(), (BRAIN / "reunioes" / "audio").resolve()}
    if not trash:
        skip_dirs |= {TRASH.resolve(), (STATE / "lixo").resolve()}
    files, total = [], 0
    for root, dirs, names in os.walk(BRAIN):
        root = Path(root)
        dirs[:] = sorted(d for d in dirs if (root / d).resolve() not in skip_dirs and (root / d).resolve() != out_dir)
        for name in sorted(names):
            f = root / name
            if name in (".DS_Store", "migrate.lock") or f.is_symlink() or not f.is_file():
                continue
            files.append(f)
            total += f.stat().st_size
    if not quiet:
        log(tr("exporting {n} files ({mb} MB)…", n=len(files), mb=f"{total / 1e6:.0f}"))
    with zipfile.ZipFile(partial, "w", allowZip64=True) as z:
        for f in files:
            kind = zipfile.ZIP_STORED if f.suffix.lower() in STORED_EXT else zipfile.ZIP_DEFLATED
            z.write(f, "second-brain/" + f.relative_to(BRAIN).as_posix(), compress_type=kind)
    with zipfile.ZipFile(partial) as z:  # check it reads back before calling it done
        bad = z.testzip()
        if bad or len(z.namelist()) != len(files):
            partial.unlink(missing_ok=True)
            sys.exit(tr("the export is incomplete ({why}); nothing was changed", why=bad or tr("files missing")))
    partial.replace(target)
    return target


# ---------------------------------------------------------------- migration
#
# Second brains written before schema 2 named everything in Portuguese (reunioes/,
# pessoas/, compromissos.md, "## Notas", "Pessoa 2"…). `ata migrate` converts one in
# place, after saving a full export to ~/.local/share/ata/backups/; every command runs
# it by itself the first time it meets an old brain. Only the structure changes: what
# meetings, notes and commitments say stays word for word. Each step can run again
# (a migration cut short resumes where it stopped), and .ata/brain.json is written last.


V1_PATHS = [  # (old, new), relative to the brain, in order
    ("reunioes", "meetings"),
    ("pessoas", "people"),
    ("people/anexos", "people/attachments"),
    ("times", "teams"),
    ("compromissos.md", "commitments.md"),
    ("decisoes.md", "decisions.md"),
    (".ata/lixo", ".ata/trash"),
    (".ata/trash/pessoas", ".ata/trash/people"),
    (".ata/atualizacoes", ".ata/updates"),
    (".ata/mencionadas.json", ".ata/mentions.json"),
    (".ata/pessoas-ignoradas.json", ".ata/ignored-people.json"),
    (".ata/pessoas-distintas.json", ".ata/distinct-people.json"),
    (".ata/rever-ignorado.json", ".ata/review-dismissed.json"),
    (".ata/sugestoes-feitos.json", ".ata/done-suggestions.json"),
]


V1_MARKERS = ["reunioes", "pessoas", "times", "compromissos.md", "decisoes.md", ".ata/lixo",
              ".ata/atualizacoes", ".ata/mencionadas.json", ".ata/rever-ignorado.json"]


V1_KEYS = {"data": "date", "duracao_min": "duration_min", "titulo": "title", "tipo": "type",
           "participantes": "participants", "convidados": "invitees", "times": "teams",
           "nome": "name", "papel": "role", "ultima_reuniao": "last_meeting", "membros": "members",
           "de": "from", "ate": "to", "formato": "format", "para": "audience", "gerado": "generated",
           "notas": "notes"}


V1_TYPES = {"equipa": "team", "cliente": "client", "entrevista": "interview", "outra": "other"}


# Section headings ata itself writes, per kind of file. Briefings and updates are left
# alone: their headings ("## Decisões") are Claude's text, in the meeting's language.
V1_MEETING_SECTIONS = {"## Resumo": SECTIONS["summary"], "## Decisões": SECTIONS["decisions"],
                       "## Ações": SECTIONS["actions"], "## Tópicos": SECTIONS["topics"],
                       "## Transcrição": TRANSCRIPT}


V1_PAGE_SECTIONS = {"## Notas": NOTES, "## Linha do tempo": TIMELINE}


V1_SOURCES = {"voz": "voice", "desconhecido": "unknown", "claude": "guessed", "calendario": "calendar",
              "confirmado": "confirmed", "sem-voz": "no-voice"}


V1_REVIEW = {"vozes:": "voices:", "feito:": "done:", "manter:": "keep:", "time:": "team:", "reuniao:": "meeting:"}


V1_TEXT = [  # whole lines ata wrote itself (headers, placeholders)
    ("# Compromissos", "# Commitments"),
    ("# Decisões", "# Decisions"),
    ("<!-- Escreve aqui à vontade: o ata só acrescenta linhas aqui quando confirmas em Perguntar. -->",
     "<!-- Yours to write: ata only adds a dated line here when you confirm one proposed in Ask. -->"),
    ("<!-- Escreve aqui à vontade: o ata nunca altera esta secção. -->",
     "<!-- Yours to write: ata only adds a dated line here when you confirm one proposed in Ask. -->"),
    ("<!-- O ata acrescenta uma entrada por reunião em que esta pessoa aparece, a mais recente primeiro. -->",
     "<!-- ata adds an entry for each meeting this person is in, newest first. -->"),
    ("<!-- O ata acrescenta aqui as decisões de cada reunião, a mais recente primeiro. -->",
     "<!-- ata adds each meeting's decisions here, newest first. -->"),
    ("<!-- Missão, objetivos do trimestre, rituais, o que está em jogo. O ata não mexe aqui. -->",
     "<!-- Mission, the quarter's goals, rituals, what's at stake. ata doesn't touch this. -->"),
    ("- Participou na reunião.", f"- {ATTENDED}"),
    ("_(sem fala detetada)_", NO_SPEECH),
]


V1_COMMITMENTS_COMMENT = ("<!-- O ata acrescenta aqui o que ficou combinado em cada reunião.\n"
                          "     Marca [x] quando estiver feito; podes editar ou apagar linhas à vontade. -->")


def brain_schema():
    """The brain's format: 2 when it says so, 1 when it has older files, 0 when empty."""
    info = load_json(BRAIN_INFO, {})
    if isinstance(info, dict) and isinstance(info.get("schema"), int):
        return info["schema"]
    return 1 if any((BRAIN / m).exists() for m in V1_MARKERS) else 0


def v1_links(text):
    return text.replace("[[reunioes/", "[[meetings/").replace("[[pessoas/", "[[people/")


def v1_who(text):
    """'**Eu**:' / '**Pessoa 2**:' at the start of a commitment or action item."""
    text = re.sub(r"(?m)^(- (?:\[[ xX]\] )?\*\*)Eu(\*\*:)", rf"\g<1>{ME}\g<2>", text)
    return re.sub(r"(?m)^(- (?:\[[ xX]\] )?\*\*)Pessoa (\d+)(\*\*:)", rf"\g<1>{SPEAKER} \g<2>\g<3>", text)


def v1_frontmatter(text):
    m = re.match(r"---\n(.*?)\n---\n", text, re.S)
    if not m:
        return text
    lines = []
    for line in m.group(1).splitlines():
        key, sep, value = line.partition(":")
        if sep and key.strip() in V1_KEYS:
            key = V1_KEYS[key.strip()]
            if key == "type" and value.strip().strip('"') in V1_TYPES:
                value = " " + json.dumps(V1_TYPES[value.strip().strip('"')])
            if key == "participants":
                value = re.sub(r'"Pessoa (\d+)"', rf'"{SPEAKER} \1"', value).replace('"Outros"', f'"{OTHERS}"')
            line = key + ":" + value
        lines.append(line)
    return "---\n" + "\n".join(lines) + "\n---\n" + text[m.end():]


def v1_lines(text, sections=None):
    out = []
    for line in text.split("\n"):
        stripped = line.rstrip()
        for old, new in V1_TEXT:
            if stripped == old:
                line = new
        if sections and stripped in sections:
            line = sections[stripped]
        out.append(line)
    return "\n".join(out)


def v1_commitment_line(line):
    line = v1_links(line)
    line = re.sub(r" · até (\d{4}-\d{2}-\d{2})", rf"{DUE}\1", line)
    return v1_who(line)


def v1_meeting(text):
    text = v1_lines(v1_frontmatter(v1_links(text)), V1_MEETING_SECTIONS)
    head, sep, transcript = text.partition(TRANSCRIPT)
    head = re.sub(r"(?m)^(- \*\*.*) \(até (\d{4}-\d{2}-\d{2})\)$", r"\1 (due \2)", v1_who(head))
    transcript = re.sub(r"(?m)^(\*\*\[\d+:\d+:\d+\] )Eu:\*\*", rf"\g<1>{ME}:**", transcript)
    transcript = re.sub(r"(?m)^(\*\*\[\d+:\d+:\d+\] )Pessoa (\d+):\*\*", rf"\g<1>{SPEAKER} \2:**", transcript)
    transcript = re.sub(r"(?m)^(\*\*\[\d+:\d+:\d+\] )Outros:\*\*", rf"\g<1>{OTHERS}:**", transcript)
    return head + sep + transcript


def v1_page(text):  # people and teams
    text = v1_lines(v1_frontmatter(v1_links(text)), V1_PAGE_SECTIONS)
    return text.replace("\n\n(da página “", "\n\n(from the page “")


def v1_generated(text):  # briefings and updates: Claude's text, only links and frontmatter change
    return v1_frontmatter(v1_links(text))


def v1_commitments(text):
    text = text.replace(V1_COMMITMENTS_COMMENT, COMMITMENTS_HEADER.split("\n", 2)[2].rstrip("\n"))
    lines = []
    for line in v1_lines(text).split("\n"):
        if line.startswith("- ["):
            line = v1_commitment_line(line)
        elif line.strip().startswith("✔ feito "):
            line = line.replace("✔ feito ", DONE_MARK, 1)
        lines.append(line)
    return "\n".join(lines)


def move_path(src, dst):
    """Rename src to dst; when both exist (a migration cut short), move what's missing."""
    if not src.exists() and not src.is_symlink():
        return
    if not dst.exists():
        dst.parent.mkdir(parents=True, exist_ok=True)
        src.rename(dst)
        return
    if src.is_dir() and dst.is_dir():
        for child in list(src.iterdir()):
            move_path(child, dst / child.name)
        if not any(src.iterdir()):
            src.rmdir()
        return
    if src.read_bytes() == dst.read_bytes():
        src.unlink()
        return
    sys.exit(tr("migration: {src} and {dst} both exist and differ; sort it out by hand and run `ata migrate` again", src=src, dst=dst))


def rewrite(path, change):
    if path.is_file():
        old = path.read_text()
        new = change(old)
        if new != old:
            path.write_text(new)


def migrate_v1():
    """Convert a schema-1 brain (Portuguese names) to schema 2, in place."""
    import hashlib
    line_id = lambda line: hashlib.sha1(line.encode()).hexdigest()[:12]
    # ids of commitments ("Para rever" remembers them by a hash of their line) before the lines change
    old_c = next((BRAIN / n for n in ("compromissos.md", "commitments.md") if (BRAIN / n).exists()), None)
    ids = {}
    if old_c:
        for line in old_c.read_text().splitlines():
            if line.startswith("- ["):
                ids[line_id(line)] = line_id(v1_commitment_line(line))

    for old, new in V1_PATHS:
        move_path(BRAIN / old, BRAIN / new)
    for f in sorted(BRIEFINGS.glob("time-*.md")) if BRIEFINGS.exists() else []:
        move_path(f, f.with_name("team-" + f.name[5:]))

    for f in MEETINGS.glob("*.md"):
        rewrite(f, v1_meeting)
    for folder, change in ((PEOPLE, v1_page), (TEAMS, v1_page), (BRIEFINGS, v1_generated), (UPDATES, v1_generated)):
        for f in folder.glob("*.md") if folder.exists() else []:
            rewrite(f, change)
    rewrite(COMMITMENTS, v1_commitments)
    rewrite(DECISIONS, lambda t: v1_lines(v1_links(t.replace(
        "<!-- O ata acrescenta aqui as decisões de cada reunião, a mais recente primeiro. -->",
        DECISIONS_HEADER.split("\n", 2)[2].rstrip("\n")))))
    rewrite(BRAIN / ".gitignore", lambda t: t.replace("reunioes/audio", "meetings/audio"))

    # ata's own data
    for f in SPEAKERS.glob("*.json") if SPEAKERS.exists() else []:
        voices = load_json(f, None)
        if isinstance(voices, dict):
            out = {}
            for label, v in voices.items():
                label = re.sub(r"^Pessoa (\d+)$", rf"{SPEAKER} \1", label)
                label = {"Eu": ME, "Outros": OTHERS}.get(label, label)
                if isinstance(v, dict) and v.get("source") in V1_SOURCES:
                    v = dict(v, source=V1_SOURCES[v["source"]])
                out[label] = v
            save_json(f, out)
    mentions = load_json(MENTIONS, None)
    if isinstance(mentions, dict):
        save_json(MENTIONS, {name: [{"stem": e.get("stem"), "title": e.get("title", e.get("titulo", "")),
                                     "date": e.get("date", e.get("data", "")), "notes": e.get("notes", e.get("notas", []))}
                                    for e in entries if isinstance(e, dict)]
                             for name, entries in mentions.items()})
    suggestions = load_json(DONE_SUGGESTIONS, None)
    if isinstance(suggestions, list):
        save_json(DONE_SUGGESTIONS, [{"line": v1_commitment_line(s.get("line", s.get("linha", ""))), "stem": s.get("stem"),
                                      "evidence": s.get("evidence", s.get("evidencia", ""))}
                                     for s in suggestions if isinstance(s, dict)])
    dismissed_file = STATE / "review-dismissed.json"
    dismissed = load_json(dismissed_file, None)
    if isinstance(dismissed, list):
        out = []
        for key in dismissed:
            for old, new in V1_REVIEW.items():
                if str(key).startswith(old):
                    key = new + str(key)[len(old):]
            if str(key).startswith("done:"):
                key = "done:" + ids.get(key[5:], key[5:])
            out.append(key)
        save_json(dismissed_file, sorted(set(out)))
    for meta_file in RECORDINGS.glob("*/meta.json") if RECORDINGS.exists() else []:
        meta = load_json(meta_file, None)
        if isinstance(meta, dict) and "fim_segundos" in meta:
            meta["end_seconds"] = meta.pop("fim_segundos")
            save_json(meta_file, meta)

    # the guide for agents in the brain folder: the old CLAUDE.md described the old names
    old_guide = BRAIN / "CLAUDE.md"
    if old_guide.exists() and "reunioes/" in old_guide.read_text():
        TRASH.mkdir(parents=True, exist_ok=True)
        shutil.move(str(old_guide), str(TRASH / "CLAUDE.v1.md"))
    ensure_guide()


# The guide that tells an agent how to read the second brain lives in AGENTS.md, the name
# most coding agents look for (Codex, Cursor, Copilot…). Claude Code reads CLAUDE.md, so that
# one only imports AGENTS.md. Once ata talks to other LLMs through their APIs, it sends
# AGENTS.md itself with the question, since no agent is there to read it.


GUIDE = BRAIN / "AGENTS.md"


CLAUDE_IMPORT = "@AGENTS.md\n"


GUIDE_OLD_INTRO = """Open Claude Code in this folder
(`cd ~/second-brain && claude`) to ask about it."""  # the CLAUDE.md of the first English template


GUIDE_INTRO = """Open a coding agent in this folder
(Claude Code, Codex, Gemini CLI…: `cd ~/second-brain && claude`) to ask about it. This file
(AGENTS.md) is the guide for any of them; CLAUDE.md only imports it, for Claude Code."""


def ensure_guide():
    """AGENTS.md with the guide, CLAUDE.md importing it. A CLAUDE.md written before (by
    hand or by an older ata) becomes AGENTS.md, keeping whatever was added to it."""
    claude = BRAIN / "CLAUDE.md"
    if GUIDE.exists() or not BRAIN.is_dir():
        if GUIDE.exists() and not claude.exists():
            claude.write_text(CLAUDE_IMPORT)
        return
    template = REPO / "templates/second-brain-AGENTS.md"
    if claude.exists() and claude.read_text().strip() not in ("", CLAUDE_IMPORT.strip()):
        GUIDE.write_text(claude.read_text().replace(GUIDE_OLD_INTRO, GUIDE_INTRO))
    elif template.exists():
        shutil.copy2(template, GUIDE)
    else:
        return
    claude.write_text(CLAUDE_IMPORT)


def ensure_brain(backup=True):
    """Make sure the second brain is in the current format, migrating an old one (after a
    full export) the first time. Safe to call from several processes at once."""
    if BRAIN_INFO.exists() and brain_schema() >= SCHEMA:
        if brain_schema() > SCHEMA:
            sys.exit(tr("{path} was written by a newer version of ata; update ata", path=BRAIN))
        ensure_guide()
        return
    import fcntl
    STATE.mkdir(parents=True, exist_ok=True)
    with open(STATE / "migrate.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)  # another process may be migrating: wait for it
        schema = brain_schema()
        if schema >= SCHEMA:
            return
        info = {"schema": SCHEMA}
        if schema == 1:
            log(tr("converting the second brain to the new format (English names): {path}", path=BRAIN))
            if backup:
                zip_path = export_brain(BACKUPS)
                log(tr("full copy before converting: {path}", path=zip_path))
                info["backup"] = str(zip_path)
            migrate_v1()
            info["migrated"] = {"from": 1, "at": f"{dt.datetime.now():%Y-%m-%d %H:%M}"}
        ensure_guide()
        save_json(BRAIN_INFO, info)
    (STATE / "migrate.lock").unlink(missing_ok=True)
