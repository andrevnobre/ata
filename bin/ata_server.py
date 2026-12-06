"""Local web UI for the second brain: `ata serve`.

A small JSON API over the Markdown files in the second brain, plus the static
page in web/. Standard library only, bound to 127.0.0.1. The Markdown files stay
the source of truth: every write goes straight back to them.

Hardening for a server on localhost:
  - only requests whose Host is 127.0.0.1/localhost are answered (DNS rebinding);
  - every request that changes something needs the "X-Ata: 1" header, which a
    web page on another origin can't send without a CORS preflight we never allow.
"""

import datetime as dt
import hashlib
import json
import mimetypes
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

ata = None  # the bin/ata module, injected by serve()
WEB = Path(__file__).resolve().parent.parent / "web"
LOCK = threading.Lock()  # one writer at a time: the files are small and edits are rare
MAX_UPLOAD = 50_000_000  # bytes, for a document dropped on a person


# ---------------------------------------------------------------- parsing

def sections(text):
    """{"Resumo": "...", ...} for the "## " sections of a note."""
    out = {}
    for block in re.split(r"(?m)^## ", text.partition("\n# ")[2])[1:]:
        head, _, body = block.partition("\n")
        out[head.strip()] = body.strip()
    return out


TRANSCRIPT_LINE = re.compile(r"^\*\*\[(\d+):(\d+):(\d+)\] ([^:*]+):\*\* ?(.*)$")


def transcript(text):
    lines = []
    for line in text.partition("## Transcrição")[2].splitlines():
        m = TRANSCRIPT_LINE.match(line)
        if m:
            h, mi, se, who, said = m.groups()
            lines.append({"t": int(h) * 3600 + int(mi) * 60 + int(se), "who": who.strip(), "text": said})
    return lines


def meeting_summary(path):
    text = path.read_text()
    fm = ata.frontmatter(text)
    sec = sections(text)
    return {
        "stem": path.stem,
        "data": fm.get("data", ""),
        "titulo": fm.get("titulo") or path.stem,
        "tipo": fm.get("tipo") or "",
        "duracao_min": fm.get("duracao_min") or 0,
        "participantes": fm.get("participantes") if isinstance(fm.get("participantes"), list) else [],
        "tags": fm.get("tags") if isinstance(fm.get("tags"), list) else [],
        "times_manual": fm.get("times") if isinstance(fm.get("times"), list) else None,
        "resumo": sec.get("Resumo", ""),
    }


def meetings(with_teams=False):
    ms = sorted((meeting_summary(p) for p in ata.MEETINGS.glob("*.md")), key=lambda m: m["stem"], reverse=True)
    if with_teams:
        known, known_teams = ata.people(), ata.teams()
        for m in ms:
            m["times"] = [{"slug": t["slug"], "nome": t["nome"]} for t in
                          ata.meeting_teams(m["participantes"], m["titulo"], known_teams, known, m["times_manual"])]
    return ms


def set_meeting_teams(stem, slugs):
    """Link a meeting to teams by hand (a list, [] = none), or back to automatic (None)."""
    note = ata.MEETINGS / f"{stem}.md"
    if "/" in stem or not note.exists():
        raise KeyError("reunião não encontrada")
    known = {t["slug"] for t in ata.teams()}
    with LOCK:
        text = note.read_text()
        head, sep, body = text.partition("\n---\n")
        head = re.sub(r"(?m)^times: .*\n?", "", head).rstrip("\n")
        if slugs is not None:
            head += "\ntimes: " + ata.yaml_list([s for s in dict.fromkeys(slugs) if s in known])
        note.write_text(head + sep + body)


COMMITMENT = re.compile(
    r"^- \[( |x|X)\] \*\*([^*]+)\*\*: (.*?)(?: · até (\d{4}-\d{2}-\d{2}))?(?: · \[\[reunioes/([^|\]]+)\|([^\]]*)\]\])?\s*$")


def line_id(line):
    return hashlib.sha1(line.encode()).hexdigest()[:12]


CALENDAR_MARK = "📅 "


def commitments():
    if not ata.COMMITMENTS.exists():
        return []
    today = f"{dt.date.today():%Y-%m-%d}"
    out = []
    for line, details in ata.commitment_blocks(ata.COMMITMENTS.read_text().splitlines()):
        m = COMMITMENT.match(line)
        if not m:
            continue
        done, who, what, due, stem, label = m.groups()
        body = [d.strip() for d in details]
        out.append({"id": line_id(line), "done": done != " ", "who": who.strip(), "what": what.strip(),
                    "due": due, "overdue": bool(due and done == " " and due < today),
                    "stem": stem, "date": label or (stem or "")[:10],
                    "details": "\n".join(d for d in body if not d.startswith((CALENDAR_MARK, ata.DONE_MARK))),
                    "feito": next((d[len(ata.DONE_MARK):][:10] for d in body if d.startswith(ata.DONE_MARK)), None),
                    "calendar": next((d[len(CALENDAR_MARK):] for d in body if d.startswith(CALENDAR_MARK)), None)})
    return out


def _find_block(blocks, cid):
    for i, (line, _) in enumerate(blocks):
        if COMMITMENT.match(line) and line_id(line) == cid:
            return i
    raise KeyError("compromisso não encontrado (o ficheiro mudou?)")


def _write_blocks(blocks):
    ata.COMMITMENTS.write_text("\n".join(l for b in blocks for l in [b[0], *b[1]]) + "\n")


def edit_commitment(cid, who, what, due, details):
    """Rewrite one commitment: who/what/deadline on its line, the description as the
    indented lines under it. Its tick, meeting link and calendar mark stay."""
    who, what = who.strip(), " ".join(what.split())
    if not who or not what:
        raise ValueError("falta quem ou o quê")
    if due and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", due):
        raise ValueError("prazo deve ser AAAA-MM-DD")
    with LOCK:
        blocks = ata.commitment_blocks(ata.COMMITMENTS.read_text().splitlines())
        i = _find_block(blocks, cid)
        line, old = blocks[i]
        done, _, _, _, stem, label = COMMITMENT.match(line).groups()
        line = (f"- [{done}] **{who}**: {what}" + (f" · até {due}" if due else "")
                + (f" · {ata.meeting_link(stem, label)}" if stem else ""))
        keep = [d for d in old if d.strip().startswith((CALENDAR_MARK, ata.DONE_MARK))]
        text = [f"  {l.rstrip()}" if l.strip() else "  " for l in (details or "").strip().splitlines()]
        blocks[i] = [line, [l for l in text if l.strip()] + keep]
        _write_blocks(blocks)
        return line_id(line)


def delete_commitment(cid):
    with LOCK:
        blocks = ata.commitment_blocks(ata.COMMITMENTS.read_text().splitlines())
        del blocks[_find_block(blocks, cid)]
        _write_blocks(blocks)


def mark_calendar(cid, label):
    with LOCK:
        blocks = ata.commitment_blocks(ata.COMMITMENTS.read_text().splitlines())
        i = _find_block(blocks, cid)
        details = [d for d in blocks[i][1] if not d.strip().startswith(CALENDAR_MARK)]
        blocks[i][1] = details + [f"  {CALENDAR_MARK}{' '.join(str(label).split())}"]
        _write_blocks(blocks)


def commitment_ics(cid, start, minutes):
    """An .ics for browsers (the app's window adds to the calendar directly)."""
    c = next((c for c in commitments() if c["id"] == cid), None)
    if c is None:
        raise KeyError("compromisso não encontrado")
    esc_ics = lambda t: t.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")
    if "T" in start:
        begin = dt.datetime.fromisoformat(start)
        when = (f"DTSTART:{begin:%Y%m%dT%H%M%S}\r\n"
                f"DTEND:{begin + dt.timedelta(minutes=int(minutes or 30)):%Y%m%dT%H%M%S}")
    else:
        day = dt.date.fromisoformat(start)
        when = f"DTSTART;VALUE=DATE:{day:%Y%m%d}\r\nDTEND;VALUE=DATE:{day + dt.timedelta(days=1):%Y%m%d}"
    return ("BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//ata//PT\r\nBEGIN:VEVENT\r\n"
            f"UID:{cid}-{dt.datetime.now():%Y%m%d%H%M%S}@ata\r\nDTSTAMP:{dt.datetime.now(dt.timezone.utc):%Y%m%dT%H%M%SZ}\r\n"
            f"{when}\r\nSUMMARY:{esc_ics('✅ ' + c['what'])}\r\nDESCRIPTION:{esc_ics(c['details'])}\r\n"
            "END:VEVENT\r\nEND:VCALENDAR\r\n").encode()


def timeline(text):
    entries = []
    for block in re.split(r"(?m)^### ", text.partition(ata.TIMELINE)[2])[1:]:
        head, _, body = block.partition("\n")
        m = re.search(r"\[\[reunioes/([^|\]]+)\|([^\]]*)\]\]", head)
        entries.append({"date": head[:10], "stem": m.group(1) if m else None,
                        "titulo": m.group(2) if m else head,
                        "notas": [l[2:].strip() for l in body.splitlines() if l.startswith("- ")]})
    return entries


def person_notes(text):
    """The free-form "## Notas" section, without ata's placeholder comment."""
    body = text.partition("## Notas")[2].partition(ata.TIMELINE)[0]
    return re.sub(r"<!--.*?-->", "", body, flags=re.S).strip()


def person_names(p):
    return {ata.slugify(p["nome"]), *(ata.slugify(a) for a in p["aliases"])}


def person_summary(p, all_commitments, by_stem):
    text = p["path"].read_text()
    fm = ata.frontmatter(text)
    names = person_names(p)
    mine = [c for c in all_commitments if ata.slugify(c["who"]) in names]
    entries = timeline(text)
    one_on_ones = [e for e in entries if by_stem.get(e["stem"], {}).get("tipo") == "1:1"]
    last = entries[0]["date"] if entries else (fm.get("ultima_reuniao") or None)
    last_1on1 = one_on_ones[0]["date"] if one_on_ones else None
    signals = []
    if last_1on1:
        days = (dt.date.today() - dt.date.fromisoformat(last_1on1)).days
        if days > 21:
            signals.append(f"sem 1:1 há {days} dias")
    overdue = sum(1 for c in mine if c["overdue"])
    if overdue:
        signals.append(f"{overdue} compromisso{'s' if overdue > 1 else ''} atrasado{'s' if overdue > 1 else ''}")
    return {
        "slug": p["path"].stem, "nome": p["nome"], "papel": fm.get("papel") or "",
        "email": fm.get("email") or "", "aliases": p["aliases"],
        "ultima_reuniao": last, "ultima_1on1": last_1on1, "reunioes": len(entries),
        "abertos": sum(1 for c in mine if not c["done"]), "sinais": signals,
        "recente": entries[0]["notas"][:2] if entries else [],
    }


def team_notes(text):
    notes = text.partition("## Notas")[2]
    return re.sub(r"<!--.*?-->", "", notes, flags=re.S).strip()


def team_summary(t, known, all_c):
    members = []
    keys = ata.team_member_keys(t, known)
    for name in t["membros"]:
        p = ata.find_person(name, known)
        members.append({"nome": p["nome"] if p else name, "slug": p["path"].stem if p else None})
    return {"slug": t["slug"], "nome": t["nome"], "membros": members, "aliases": t["aliases"],
            "jira": t["jira"], "confluence": t["confluence"], "slack": t["slack"],
            "abertos": sum(1 for c in all_c if not c["done"] and ata.slugify(c["who"]) in keys),
            "atrasados": sum(1 for c in all_c if c["overdue"] and ata.slugify(c["who"]) in keys)}


def team_detail(slug):
    known, known_teams = ata.people(), ata.teams()
    t = next((t for t in known_teams if t["slug"] == slug), None)
    if t is None:
        raise KeyError("time não encontrado")
    all_c = commitments()
    data = team_summary(t, known, all_c)
    data["notas"] = team_notes(t["path"].read_text())
    ms = ata.team_meetings(t, known_teams, known)
    stems = {stem for stem, _, _ in ms}
    data["reunioes"] = [meeting_summary(ata.MEETINGS / f"{stem}.md") for stem, _, _ in ms[:30]]
    keys = ata.team_member_keys(t, known)
    data["compromissos"] = [c for c in all_c if ata.slugify(c["who"]) in keys or c["stem"] in stems]
    data["decisoes"] = []
    if ata.DECISIONS.exists():
        for block in re.split(r"(?m)^## ", ata.DECISIONS.read_text())[1:]:
            head, _, body = block.partition("\n")
            m = re.search(r"\[\[reunioes/([^|\]]+)\|([^\]]*)\]\]", head)
            if m and m.group(1) in stems:
                data["decisoes"].append({"date": head[:10], "stem": m.group(1), "titulo": m.group(2),
                                         "decisoes": [l[2:] for l in body.splitlines() if l.startswith("- ")]})
    b = ata.BRIEFINGS / f"time-{slug}.md"
    if b.exists():
        raw = b.read_text()
        m = re.match(r"<!-- (.*?) -->\n# [^\n]*\n\n", raw)
        data["briefing"] = {"quando": m.group(1) if m else "", "texto": raw[m.end():] if m else raw}
    return data


def add_team(name):
    name = name.strip()
    if not name:
        raise ValueError("falta o nome")
    if ata.find_team(name):
        raise ValueError(f"o time {name} já existe")
    with LOCK:
        ata.TEAMS.mkdir(parents=True, exist_ok=True)
        path = ata.TEAMS / f"{ata.slugify(name)}.md"
        path.write_text(ata.TEAM_TEMPLATE.format(name=json.dumps(name, ensure_ascii=False), title=name))
    return path.stem


def save_team(slug, data):
    t = next((t for t in ata.teams() if t["slug"] == slug), None)
    if t is None:
        raise KeyError("time não encontrado")
    with LOCK:
        text = t["path"].read_text()
        if isinstance(data.get("nome"), str) and data["nome"].strip():
            text = ata.set_frontmatter(text, "nome", json.dumps(data["nome"].strip(), ensure_ascii=False))
        for key in ata.TEAM_LISTS:
            if key in data:
                items = [str(v).strip() for v in data[key] if str(v).strip()]
                items = list(dict.fromkeys(items))  # no repeats, order kept
                if re.search(rf"(?m)^{key}:", text.partition("\n---\n")[0]):
                    text = ata.set_frontmatter(text, key, ata.yaml_list(items))
                else:
                    text = text.replace("\n---\n", f"\n{key}: {ata.yaml_list(items)}\n---\n", 1)
        if "notas" in data:
            head, sep, _ = text.partition("## Notas")
            if not sep:
                head, sep = text.rstrip() + "\n\n", "## Notas"
            notes = data["notas"].strip()
            text = head + sep + "\n\n" + (notes + "\n" if notes else "")
        t["path"].write_text(text)


def set_membership(person_slug, team_slug, member):
    """Put a person in a team, or take them out (whatever name the team lists them by)."""
    p = find_slug(person_slug)
    t = next((t for t in ata.teams() if t["slug"] == team_slug), None)
    if p is None or t is None:
        raise KeyError("pessoa ou time não encontrado")
    keys = ata.person_keys(p)
    known = ata.people()
    def is_them(name):
        q = ata.find_person(name, known)
        return (ata.person_keys(q) & keys) if q else ata.slugify(name) in keys
    membros = [n for n in t["membros"] if not is_them(n)]
    if member:
        membros.append(p["nome"])
    save_team(team_slug, {"membros": membros})


def delete_team(slug):
    t = next((t for t in ata.teams() if t["slug"] == slug), None)
    if t is None:
        raise KeyError("time não encontrado")
    with LOCK:
        t["path"].unlink()
        (ata.BRIEFINGS / f"time-{slug}.md").unlink(missing_ok=True)


def find_slug(slug):
    for p in ata.people():
        if p["path"].stem == slug:
            return p
    return None


def search(q):
    q = q.strip().lower()
    if len(q) < 2:
        return []
    hits = []
    files = sorted(ata.MEETINGS.glob("*.md"), reverse=True) + sorted(ata.PEOPLE.glob("*.md"))
    files += [f for f in (ata.COMMITMENTS, ata.DECISIONS) if f.exists()]
    for f in files:
        text = f.read_text()
        low = text.lower()
        i = low.find(q)
        if i < 0:
            continue
        a, b = max(0, i - 80), min(len(text), i + len(q) + 120)
        kind = "reuniao" if f.parent == ata.MEETINGS else "pessoa" if f.parent == ata.PEOPLE else "ficheiro"
        title = ata.frontmatter(text).get("titulo") or ata.frontmatter(text).get("nome") or f.stem
        hits.append({"kind": kind, "stem": f.stem, "titulo": title, "count": low.count(q),
                     "snippet": ("…" if a else "") + text[a:b].replace("\n", " ") + ("…" if b < len(text) else "")})
    return hits[:50]


def update_file(uid):
    f = ata.UPDATES / f"{uid}.md"
    if "/" in uid or not f.exists():
        raise KeyError("atualização não encontrada")
    return f


def update_summary(f):
    fm = ata.frontmatter(f.read_text())
    return {"id": f.stem, "de": fm.get("de", ""), "ate": fm.get("ate", ""), "formato": fm.get("formato") or "5-15",
            "para": fm.get("para", ""), "notas": fm.get("notas", ""), "gerado": fm.get("gerado", "")}


# ---------------------------------------------------------------- writes

def toggle_commitment(cid):
    """Tick or untick; a ticked commitment gets "  ✔ feito <today>" under it, which
    the weekly update uses to know what got done in a period."""
    with LOCK:
        blocks = ata.commitment_blocks(ata.COMMITMENTS.read_text().splitlines())
        i = _find_block(blocks, cid)
        line, details = blocks[i]
        details = [d for d in details if not d.strip().startswith(ata.DONE_MARK)]
        if line.lower().startswith("- [x] "):
            line = "- [ ] " + line[6:]
        else:
            line = "- [x] " + line[6:]
            details.append(f"  {ata.DONE_MARK}{dt.date.today():%Y-%m-%d}")
        blocks[i] = [line, details]
        _write_blocks(blocks)
        return line_id(line)


def add_commitment(who, what, due, details=""):
    who, what = who.strip(), " ".join(what.split())
    if not who or not what:
        raise ValueError("falta quem ou o quê")
    if due and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", due):
        raise ValueError("prazo deve ser AAAA-MM-DD")
    with LOCK:
        text = ata.COMMITMENTS.read_text() if ata.COMMITMENTS.exists() else ata.COMMITMENTS_HEADER
        line = f"- [ ] **{who}**: {what}" + (f" · até {due}" if due else "")
        extra = "".join(f"  {l.rstrip()}\n" for l in (details or "").strip().splitlines() if l.strip())
        ata.COMMITMENTS.write_text(text.rstrip("\n") + "\n" + line + "\n" + extra)
        return line_id(line)


def save_person(slug, data):
    p = find_slug(slug)
    if p is None:
        raise KeyError("pessoa não encontrada")
    with LOCK:
        text = p["path"].read_text()
        if "notas" in data:
            notes = data["notas"].strip()
            head, sep, rest = text.partition("## Notas")
            tail = rest.partition(ata.TIMELINE)
            text = (head + sep + "\n\n" + (notes + "\n\n" if notes else "")
                    + (tail[1] + tail[2] if tail[1] else ""))
        for key in ("papel", "email"):
            if key in data:
                value = json.dumps(str(data[key]).strip(), ensure_ascii=False)
                if re.search(rf"(?m)^{key}:", text.partition("\n---\n")[0]):
                    text = ata.set_frontmatter(text, key, value)
                else:
                    text = text.replace("\n---\n", f"\n{key}: {value}\n---\n", 1)
        if "aliases" in data:
            aliases = [a.strip() for a in data["aliases"] if isinstance(a, str) and a.strip()]
            text = ata.set_frontmatter(text, "aliases", ata.yaml_list(aliases))
        p["path"].write_text(text)


def add_person(name):
    name = name.strip()
    if not name:
        raise ValueError("falta o nome")
    if ata.find_person(name, ata.people()):
        raise ValueError(f"{name} já existe")
    ata.PEOPLE.mkdir(parents=True, exist_ok=True)
    path = ata.PEOPLE / f"{ata.slugify(name)}.md"
    path.write_text(ata.PERSON_TEMPLATE.format(
        name=json.dumps(name, ensure_ascii=False), title=name, date="", timeline=ata.TIMELINE))
    return path.stem


# "Perguntar" can't edit files. When something is worth recording, Claude proposes it
# in a block the page turns into an editable card with a "Registar" button, so every
# write is the user's and lands in the format ata reads.
ACTIONS_HINT = """

(Não podes editar ficheiros. Quando fizer sentido registar algo, propõe-no no fim da resposta,
um bloco por ação, e o utilizador regista-o com um botão:
```ata-compromisso
{{"quem": "{owner}", "o_que": "uma frase curta e concreta", "ate": "AAAA-MM-DD ou null", "detalhes": "contexto, ligações, passos (opcional)"}}
```
```ata-nota
{{"pessoa": "Nome", "texto": "o que vale a pena lembrar sobre a pessoa, em poucas linhas"}}
```
Compromissos são uma frase (verbo + o quê); o contexto vai em "detalhes".
Hoje é {today}. Não digas que registaste nada: só propões.)"""


def append_note(name, note):
    """Add a dated line to a person's "Notas" (creating the person if needed)."""
    name, note = name.strip(), " ".join(note.split())
    if not name or not note:
        raise ValueError("falta a pessoa ou o texto")
    p = ata.find_person(name, ata.people())
    slug = p["path"].stem if p else add_person(name)
    p = find_slug(slug)
    with LOCK:
        text = p["path"].read_text()
        head, sep, rest = text.partition("## Notas")
        if not sep:
            raise ValueError("a página da pessoa não tem secção Notas")
        notes, tsep, tail = rest.partition(ata.TIMELINE)
        notes = notes.strip()
        notes = (notes + "\n" if notes else "") + f"- {dt.date.today():%Y-%m-%d}: {note}"
        p["path"].write_text(head + sep + "\n\n" + notes + "\n\n" + (tsep + tail if tsep else ""))
    return slug


def ask(question, session=None):
    """One turn of a conversation with Claude over the second brain. The first turn
    starts a Claude Code session with a known id; follow-ups resume it, so Claude
    remembers what was asked and answered (and what it read)."""
    if not shutil.which("claude"):
        raise RuntimeError("precisa do Claude Code (claude) instalado")
    question = question.strip()
    if not question:
        raise ValueError("falta a pergunta")
    cmd = ata.claude_cmd("Read", "Grep", "Glob")
    if session:
        if not re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", session):
            raise ValueError("conversa inválida")
        cmd[2:2] = ["--resume", session]
    else:
        session = str(uuid.uuid4())
        cmd[2:2] = ["--session-id", session]
        question += ACTIONS_HINT.format(owner=ata.OWNER or "o utilizador", today=dt.date.today().isoformat())
        question += ("\n\n(Os times estão em times/<time>.md: membros e onde o time vive no Jira, Confluence e Slack. "
                     "Uma reunião é do time se o título o nomeia ou se os membros são a maioria dos participantes.)")
        question += ("\n\n(Documentos sobre cada pessoa — notas antigas, avaliações — estão em "
                     "pessoas/anexos/<pessoa>/; dos .docx/.pdf lê o .txt ao lado.)")
        if ata.ATLASSIAN:
            question += ("\n\n(Podes ler o Jira e o Confluence da empresa se ajudar a responder; "
                         "cita as ligações dos tickets e páginas que usares.)")
        if ata.SLACK:
            question += ("\n\n(Podes ler o Slack da empresa — canais e mensagens diretas — se ajudar a "
                         "responder; nunca envies, agendes ou reajas a mensagens.)")
        if ata.GOOGLE:
            question += ("\n\n(Podes ler ficheiros do Google Drive e Google Docs, por exemplo os que vêm em "
                         "ligações; só ler, nunca editar, partilhar ou pedir acesso.)")
    out = subprocess.run(cmd, env=ata.claude_env(), input=question, capture_output=True, text=True,
                         timeout=900, cwd=str(ata.BRAIN))
    if out.returncode != 0 or not out.stdout.strip():
        raise RuntimeError(out.stderr.strip()[:300] or "sem resposta")
    return {"answer": out.stdout.strip(), "session": session}


def run_ata(*args):
    """Long operations (re-summarizing) reuse the CLI in a subprocess, so a failure
    there (it can sys.exit) never takes the server down."""
    out = subprocess.run([sys.executable, str(Path(ata.__file__).resolve()), *args],
                         capture_output=True, text=True, timeout=900)
    if out.returncode != 0:
        raise RuntimeError((out.stderr or out.stdout).strip().splitlines()[-1:] or ["falhou"])
    return out.stdout


# ---------------------------------------------------------------- HTTP

class Handler(BaseHTTPRequestHandler):
    server_version = "ata"

    def log_message(self, *args):  # quiet
        pass

    def _host_ok(self):
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
        return host in ("127.0.0.1", "localhost")

    def _send(self, code, body, ctype="application/json; charset=utf-8", extra=None):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def _error(self, code, msg):
        self._send(code, {"error": msg if isinstance(msg, str) else str(msg)})

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}") if n else {}

    # --- GET

    def do_GET(self):
        if not self._host_ok():
            return self._error(403, "host")
        url = urlparse(self.path)
        path, q = unquote(url.path), parse_qs(url.query)
        try:
            if path.startswith("/api/"):
                return self._send(200, self.get_api(path[5:], q))
            if path.startswith("/audio/"):
                return self.send_audio(path[7:])
            if path == "/ics":  # ?id=&start=&min=
                g = lambda k: (q.get(k) or [""])[0]
                return self._send(200, commitment_ics(g("id"), g("start"), g("min")), "text/calendar; charset=utf-8",
                                  {"Content-Disposition": 'attachment; filename="compromisso.ics"'})
            return self.send_static(path)
        except KeyError as e:
            return self._error(404, e.args[0] if e.args else "não encontrado")
        except Exception as e:  # keep serving; show the error in the page
            return self._error(500, f"{type(e).__name__}: {e}")

    def get_api(self, route, q):
        if route == "overview":
            all_c = commitments()
            ms = meetings()
            by_stem = {m["stem"]: m for m in ms}
            team = [person_summary(p, all_c, by_stem) for p in ata.people()]
            team.sort(key=lambda t: (t["ultima_reuniao"] or ""), reverse=True)
            known = ata.people()
            times = [team_summary(t, known, all_c) for t in ata.teams()]
            return {"owner": ata.OWNER, "brain": str(ata.BRAIN), "team": team, "times": times,
                    "abertos": sum(1 for c in all_c if not c["done"]),
                    "atrasados": sum(1 for c in all_c if c["overdue"]),
                    "reunioes": ms[:5]}
        if route == "meetings":
            return meetings(with_teams=True)
        if route.startswith("meeting/"):
            stem = route[8:]
            f = ata.MEETINGS / f"{stem}.md"
            if not f.exists() or "/" in stem:
                raise KeyError("reunião não encontrada")
            text = f.read_text()
            data = meeting_summary(f)
            data["secoes"] = {k: v for k, v in sections(text).items() if k != "Transcrição"}
            data["transcricao"] = transcript(text)
            data["audio"] = ata.frontmatter(text).get("audio", "")
            voices = ata.load_json(ata.SPEAKERS / f"{stem}.json", {})
            data["falantes"] = [{"label": k, "source": v.get("source", "")} for k, v in voices.items()]
            # meetings from before voice prints: still let "Pessoa N" be named
            for label in sorted({l["who"] for l in data["transcricao"]}):
                if re.fullmatch(r"Pessoa \d+", label) and label not in voices:
                    data["falantes"].append({"label": label, "source": "sem-voz"})
            known = ata.people()
            all_teams = ata.teams()
            data["times"] = [{"slug": t["slug"], "nome": t["nome"]} for t in
                             ata.meeting_teams(data["participantes"], data["titulo"], all_teams, known, data["times_manual"])]
            data["todos_times"] = [{"slug": t["slug"], "nome": t["nome"]} for t in all_teams]
            data["pessoas"] = {who: ata.find_person(who, known)["path"].stem
                               for who in {l["who"] for l in data["transcricao"]} | set(data["participantes"])
                               if ata.find_person(who, known)}
            return data
        if route == "commitments":
            return commitments()
        if route == "updates":
            return [update_summary(f) for f in sorted(ata.UPDATES.glob("*.md"), reverse=True)] if ata.UPDATES.exists() else []
        if route.startswith("update/"):
            f = update_file(route[7:])
            return {**update_summary(f), "texto": f.read_text().partition("\n---\n")[2].strip()}
        if route == "updates/fontes":  # ?de=&ate=: what an update of that period would be built from
            g = lambda k: (q.get(k) or [""])[0]
            return ata.update_context(dt.date.fromisoformat(g("de")), dt.date.fromisoformat(g("ate")))[1]
        if route == "decisions":
            if not ata.DECISIONS.exists():
                return []
            out = []
            for block in re.split(r"(?m)^## ", ata.DECISIONS.read_text())[1:]:
                head, _, body = block.partition("\n")
                m = re.search(r"\[\[reunioes/([^|\]]+)\|([^\]]*)\]\]", head)
                out.append({"date": head[:10], "stem": m.group(1) if m else None,
                            "titulo": m.group(2) if m else head,
                            "decisoes": [l[2:] for l in body.splitlines() if l.startswith("- ")]})
            return out
        if route == "people":
            return [{"slug": p["path"].stem, "nome": p["nome"], "aliases": p["aliases"]} for p in ata.people()]
        if route == "teams":
            known, all_c = ata.people(), commitments()
            return [team_summary(t, known, all_c) for t in ata.teams()]
        if route.startswith("team/"):
            return team_detail(route[5:])
        if route.startswith("person/"):
            p = find_slug(route[7:])
            if p is None:
                raise KeyError("pessoa não encontrada")
            all_c = commitments()
            by_stem = {m["stem"]: m for m in meetings()}
            text = p["path"].read_text()
            data = person_summary(p, all_c, by_stem)
            names = person_names(p)
            data["notas"] = person_notes(text)
            data["timeline"] = timeline(text)
            for e in data["timeline"]:
                e["tipo"] = by_stem.get(e["stem"], {}).get("tipo", "")
            data["compromissos"] = [c for c in all_c if ata.slugify(c["who"]) in names]
            # the owner's promises made in meetings with this person
            stems = {e["stem"] for e in data["timeline"]}
            data["meus"] = [c for c in all_c if ata.is_owner(c["who"]) and c["stem"] in stems]
            keys = ata.person_keys(p)
            data["times"] = [{"slug": t["slug"], "nome": t["nome"]} for t in ata.teams()
                             if keys & ata.team_member_keys(t, [p])]
            data["anexos"] = [{"name": a["name"], "size": a["size"], "chars": a["chars"],
                               "date": dt.date.fromtimestamp(a["mtime"]).isoformat()} for a in ata.attachments(p)]
            b = ata.BRIEFINGS / f"{p['path'].stem}.md"
            if b.exists():
                raw = b.read_text()
                m = re.match(r"<!-- (.*?) -->\n# [^\n]*\n\n", raw)
                data["briefing"] = {"quando": m.group(1) if m else "", "texto": raw[m.end():] if m else raw}
            return data
        if route == "match":  # calendar invitee -> person page
            for q_ in q.get("q", []):
                p = ata.find_person(q_, ata.people())
                if p:
                    return {"slug": p["path"].stem}
            raise KeyError("pessoa desconhecida")
        if route == "search":
            return search((q.get("q") or [""])[0])
        raise KeyError("rota desconhecida")

    def send_static(self, path):
        rel = "index.html" if path in ("", "/") else path.lstrip("/")
        f = (WEB / rel).resolve()
        if WEB.resolve() not in f.parents or not f.is_file():
            raise KeyError("não encontrado")
        ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype.endswith("javascript"):
            ctype += "; charset=utf-8"
        self._send(200, f.read_bytes(), ctype)

    def send_audio(self, rel):
        f = (ata.AUDIO / Path(rel).name).resolve()
        if not f.is_file():
            raise KeyError("áudio não encontrado")
        size = f.stat().st_size
        start, end = 0, size - 1
        rng = re.match(r"bytes=(\d*)-(\d*)", self.headers.get("Range") or "")
        if rng and (rng.group(1) or rng.group(2)):
            if rng.group(1):
                start = int(rng.group(1))
                end = int(rng.group(2)) if rng.group(2) else size - 1
            else:
                start = max(0, size - int(rng.group(2)))
            end = min(end, size - 1)
        with f.open("rb") as fh:
            fh.seek(start)
            data = fh.read(end - start + 1)
        extra = {"Accept-Ranges": "bytes"}
        if rng:
            extra["Content-Range"] = f"bytes {start}-{end}/{size}"
        self._send(206 if rng else 200, data, "audio/mp4", extra)

    # --- POST

    def do_POST(self):
        if not self._host_ok() or self.headers.get("X-Ata") != "1":
            return self._error(403, "pedido recusado")
        route = urlparse(self.path).path[5:] if self.path.startswith("/api/") else ""
        try:
            if route.startswith("upload/"):  # raw file bytes, not JSON
                return self._send(200, self.upload(route[7:]))
            body = self._body()
            return self._send(200, self.post_api(route, body) or {"ok": True})
        except KeyError as e:
            return self._error(404, e.args[0] if e.args else "não encontrado")
        except (ValueError, RuntimeError) as e:
            return self._error(400, e.args[0] if e.args else str(e))
        except Exception as e:
            return self._error(500, f"{type(e).__name__}: {e}")

    def upload(self, slug):
        p = find_slug(unquote(slug))
        if p is None:
            raise KeyError("pessoa não encontrada")
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_UPLOAD:
            raise ValueError(f"ficheiro demasiado grande (máximo {MAX_UPLOAD // 1_000_000} MB)")
        name = unquote(self.headers.get("X-Filename") or "")
        data = self.rfile.read(n)
        with LOCK:
            saved, chars = ata.attach(p, name, data)
        return {"name": saved.name, "chars": chars}

    def post_api(self, route, body):
        if route.startswith("anexos/"):  # anexos/<slug>/abrir|apagar {"name"}
            slug, _, action = route[7:].partition("/")
            p = find_slug(slug)
            if p is None:
                raise KeyError("pessoa não encontrada")
            target = ata.attachment_dir(p) / Path(body.get("name", "")).name
            if not target.is_file():
                raise KeyError("documento não encontrado")
            if action == "abrir":  # in its own app (Word, Preview…), on this Mac
                subprocess.run(["open", str(target)], check=False)
                return {"ok": True}
            if action == "apagar":
                with LOCK:
                    ata.remove_attachment(p, target.name)
                return {"ok": True}
            raise KeyError("rota desconhecida")
        if route == "commitments/toggle":
            return {"id": toggle_commitment(body.get("id", ""))}
        if route == "commitments/edit":
            return {"id": edit_commitment(body.get("id", ""), body.get("who", ""), body.get("what", ""),
                                          body.get("due") or None, body.get("details", ""))}
        if route == "commitments/delete":
            delete_commitment(body.get("id", ""))
            return {"ok": True}
        if route == "commitments/calendar":
            mark_calendar(body.get("id", ""), body.get("label", ""))
            return {"ok": True}
        if route == "commitments/add":
            return {"id": add_commitment(body.get("who", ""), body.get("what", ""), body.get("due") or None,
                                         body.get("details", ""))}
        if route.startswith("person/"):
            return save_person(route[7:], body)
        if route.startswith("meeting/") and route.endswith("/apagar"):
            note = ata.MEETINGS / f"{route[8:-7]}.md"
            if "/" in route[8:-7] or not note.exists():
                raise KeyError("reunião não encontrada")
            run_ata("apagar", str(note))
            return {"ok": True}
        if route.startswith("meeting/") and route.endswith("/times"):
            slugs = body.get("times")
            set_meeting_teams(route[8:-6], [str(x) for x in slugs] if isinstance(slugs, list) else None)
            return {"ok": True}
        if route == "teams/membership":
            set_membership(body.get("pessoa", ""), body.get("time", ""), bool(body.get("membro")))
            return {"ok": True}
        if route == "teams/add":
            return {"slug": add_team(body.get("nome", ""))}
        if route.startswith("team/") and route.endswith("/apagar"):
            delete_team(route[5:-7])
            return {"ok": True}
        if route.startswith("team/"):
            save_team(route[5:], body)
            return {"ok": True}
        if route.startswith("briefing-time/"):
            t = next((t for t in ata.teams() if t["slug"] == route[14:]), None)
            if t is None:
                raise KeyError("time não encontrado")
            run_ata("briefing", "--time", t["nome"])
            return {"ok": True}
        if route == "people/add":
            return {"slug": add_person(body.get("nome", ""))}
        if route == "updates/gerar":
            de, ate = body.get("de", ""), body.get("ate", "")
            if not (re.fullmatch(r"\d{4}-\d{2}-\d{2}", de) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", ate)):
                raise ValueError("datas devem ser AAAA-MM-DD")
            fmt = body.get("formato") if body.get("formato") in ata.UPDATE_FORMATS else "state-of-me"
            run_ata("semana", "--de", de, "--ate", ate, "--formato", fmt,
                    "--para", str(body.get("para") or ""), "--notas", str(body.get("notas") or ""))
            return {"id": f"{de}_{ate}_{fmt}"}
        if route.startswith("update/"):  # save an edit
            f = update_file(route[7:])
            head = f.read_text().partition("\n---\n")[0]
            with LOCK:
                f.write_text(f"{head}\n---\n\n{str(body.get('texto', '')).strip()}\n")
            return {"ok": True}
        if route.startswith("briefing/"):
            p = find_slug(route[9:])
            if p is None:
                raise KeyError("pessoa não encontrada")
            run_ata("briefing", p["nome"])
            return {"ok": True}
        if route == "speaker":
            note = ata.MEETINGS / f"{body.get('stem', '')}.md"
            if not note.exists() or "/" in body.get("stem", ""):
                raise KeyError("reunião não encontrada")
            label, name = body.get("label", "").strip(), body.get("name", "").strip()
            if not label or not name:
                raise ValueError("falta o nome")
            run_ata("name", str(note), label, name)
            return {"ok": True}
        if route == "refresh":
            note = ata.MEETINGS / f"{body.get('stem', '')}.md"
            if not note.exists():
                raise KeyError("reunião não encontrada")
            run_ata("refresh", str(note))
            return {"ok": True}
        if route == "notes/append":
            return {"slug": append_note(body.get("pessoa", ""), body.get("texto", ""))}
        if route == "ask":
            return ask(body.get("question", ""), body.get("session") or None)
        raise KeyError("rota desconhecida")


def serve(module, port=0, open_browser=True):
    global ata
    ata = module
    httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    url = f"http://127.0.0.1:{httpd.server_address[1]}/"
    print(f"ATA_UI {url}", flush=True)  # the menu bar app reads this line
    if open_browser:
        threading.Timer(0.3, webbrowser.open, [url]).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
