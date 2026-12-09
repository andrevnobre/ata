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

import ata_i18n
from ata_i18n import tr, trn

ata = None  # the bin/ata module, injected by serve()
WEB = Path(__file__).resolve().parent.parent / "web"
LOCK = threading.Lock()  # one writer at a time: the files are small and edits are rare
MAX_UPLOAD = 50_000_000  # bytes, for a document dropped on a person


# ---------------------------------------------------------------- parsing

def sections(text):
    """{"Summary": "...", ...} for the "## " sections of a note."""
    out = {}
    for block in re.split(r"(?m)^## ", text.partition("\n# ")[2])[1:]:
        head, _, body = block.partition("\n")
        out[head.strip()] = body.strip()
    return out


TRANSCRIPT_LINE = re.compile(r"^\*\*\[(\d+):(\d+):(\d+)\] ([^:*]+):\*\* ?(.*)$")


def transcript(text):
    lines = []
    for line in text.partition(ata.TRANSCRIPT)[2].splitlines():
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
        "data": fm.get("date", ""),
        "titulo": fm.get("title") or path.stem,
        "tipo": fm.get("type") or "",
        "duracao_min": fm.get("duration_min") or 0,
        "participantes": fm.get("participants") if isinstance(fm.get("participants"), list) else [],
        "tags": fm.get("tags") if isinstance(fm.get("tags"), list) else [],
        "times_manual": fm.get("teams") if isinstance(fm.get("teams"), list) else None,
        "resumo": sec.get(ata.SECTIONS["summary"][3:], ""),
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
        raise KeyError(tr("meeting not found"))
    known = {t["slug"] for t in ata.teams()}
    with LOCK:
        text = note.read_text()
        head, sep, body = text.partition("\n---\n")
        head = re.sub(r"(?m)^teams: .*\n?", "", head).rstrip("\n")
        if slugs is not None:
            head += "\nteams: " + ata.yaml_list([s for s in dict.fromkeys(slugs) if s in known])
        note.write_text(head + sep + body)


COMMITMENT = re.compile(
    r"^- \[( |x|X)\] \*\*([^*]+)\*\*: (.*?)(?: · due (\d{4}-\d{2}-\d{2}))?(?: · \[\[meetings/([^|\]]+)\|([^\]]*)\]\])?\s*$")


def line_id(line):
    return hashlib.sha1(line.encode()).hexdigest()[:12]


CALENDAR_MARK = "📅 "


def commitments():
    if not ata.COMMITMENTS.exists():
        return []
    today = f"{dt.date.today():%Y-%m-%d}"
    known = ata.people()
    canon = {}

    def person_of(who):  # "Inês" and "Inês Souza" are one group in the page
        if who not in canon:
            p = None if ata.is_owner(who) else ata.find_person(who, known)
            canon[who] = (p["nome"], p["path"].stem) if p else (who, None)
        return canon[who]
    out = []
    for line, details in ata.commitment_blocks(ata.COMMITMENTS.read_text().splitlines()):
        m = COMMITMENT.match(line)
        if not m:
            continue
        done, who, what, due, stem, label = m.groups()
        body = [d.strip() for d in details]
        out.append({"id": line_id(line), "done": done != " ", "who": who.strip(), "what": what.strip(),
                    "pessoa": person_of(who.strip())[0], "slug": person_of(who.strip())[1],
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
    raise KeyError(tr("commitment not found (did the file change?)"))


def _write_blocks(blocks):
    ata.COMMITMENTS.write_text("\n".join(l for b in blocks for l in [b[0], *b[1]]) + "\n")


def edit_commitment(cid, who, what, due, details):
    """Rewrite one commitment: who/what/deadline on its line, the description as the
    indented lines under it. Its tick, meeting link and calendar mark stay."""
    who, what = who.strip(), " ".join(what.split())
    if not who or not what:
        raise ValueError(tr("who or what is missing"))
    if due and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", due):
        raise ValueError(tr("the deadline must be YYYY-MM-DD"))
    with LOCK:
        blocks = ata.commitment_blocks(ata.COMMITMENTS.read_text().splitlines())
        i = _find_block(blocks, cid)
        line, old = blocks[i]
        done, _, _, _, stem, label = COMMITMENT.match(line).groups()
        line = (f"- [{done}] **{who}**: {what}" + (f"{ata.DUE}{due}" if due else "")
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
        raise KeyError(tr("commitment not found"))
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
        m = re.search(r"\[\[meetings/([^|\]]+)\|([^\]]*)\]\]", head)
        entries.append({"date": head[:10], "stem": m.group(1) if m else None,
                        "titulo": m.group(2) if m else head,
                        "notas": [l[2:].strip() for l in body.splitlines() if l.startswith("- ")]})
    return entries


def person_notes(text):
    """The free-form "## Notes" section, without ata's placeholder comment."""
    body = text.partition(ata.NOTES)[2].partition(ata.TIMELINE)[0]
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
    last = entries[0]["date"] if entries else (fm.get("last_meeting") or None)
    last_1on1 = one_on_ones[0]["date"] if one_on_ones else None
    signals = []
    if last_1on1:
        days = (dt.date.today() - dt.date.fromisoformat(last_1on1)).days
        if days > 21:
            signals.append(tr("no 1:1 for {days} days", days=days))
    overdue = sum(1 for c in mine if c["overdue"])
    if overdue:
        signals.append(trn(overdue, "{n} overdue commitment", "{n} overdue commitments"))
    return {
        "slug": p["path"].stem, "nome": p["nome"], "papel": fm.get("role") or "",
        "email": fm.get("email") or "", "aliases": p["aliases"],
        "ultima_reuniao": last, "ultima_1on1": last_1on1, "reunioes": len(entries),
        "abertos": sum(1 for c in mine if not c["done"]), "sinais": signals,
        "recente": entries[0]["notas"][:2] if entries else [],
    }


def team_notes(text):
    notes = text.partition(ata.NOTES)[2]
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
        raise KeyError(tr("team not found"))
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
            m = re.search(r"\[\[meetings/([^|\]]+)\|([^\]]*)\]\]", head)
            if m and m.group(1) in stems:
                data["decisoes"].append({"date": head[:10], "stem": m.group(1), "titulo": m.group(2),
                                         "decisoes": [l[2:] for l in body.splitlines() if l.startswith("- ")]})
    b = ata.BRIEFINGS / f"team-{slug}.md"
    if b.exists():
        raw = b.read_text()
        m = re.match(r"<!-- (.*?) -->\n# [^\n]*\n\n", raw)
        data["briefing"] = {"quando": m.group(1) if m else "", "texto": raw[m.end():] if m else raw}
    return data


def add_team(name):
    name = name.strip()
    if not name:
        raise ValueError(tr("the name is missing"))
    if ata.find_team(name):
        raise ValueError(tr("team {name} already exists", name=name))
    with LOCK:
        ata.TEAMS.mkdir(parents=True, exist_ok=True)
        path = ata.TEAMS / f"{ata.slugify(name)}.md"
        path.write_text(ata.TEAM_TEMPLATE.format(name=json.dumps(name, ensure_ascii=False), title=name))
    return path.stem


def save_team(slug, data):
    t = next((t for t in ata.teams() if t["slug"] == slug), None)
    if t is None:
        raise KeyError(tr("team not found"))
    with LOCK:
        text = t["path"].read_text()
        if isinstance(data.get("nome"), str) and data["nome"].strip():
            text = ata.set_frontmatter(text, "name", json.dumps(data["nome"].strip(), ensure_ascii=False))
        for key, fm_key in ata.TEAM_LISTS.items():
            if key in data:
                items = [str(v).strip() for v in data[key] if str(v).strip()]
                items = list(dict.fromkeys(items))  # no repeats, order kept
                text = ata.put_frontmatter(text, fm_key, ata.yaml_list(items))
        if "notas" in data:
            head, sep, _ = text.partition(ata.NOTES)
            if not sep:
                head, sep = text.rstrip() + "\n\n", ata.NOTES
            notes = data["notas"].strip()
            text = head + sep + "\n\n" + (notes + "\n" if notes else "")
        t["path"].write_text(text)


def set_membership(person_slug, team_slug, member):
    """Put a person in a team, or take them out (whatever name the team lists them by)."""
    p = find_slug(person_slug)
    t = next((t for t in ata.teams() if t["slug"] == team_slug), None)
    if p is None or t is None:
        raise KeyError(tr("person or team not found"))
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
        raise KeyError(tr("team not found"))
    with LOCK:
        t["path"].unlink()
        (ata.BRIEFINGS / f"team-{slug}.md").unlink(missing_ok=True)


def find_slug(slug):
    for p in ata.people():
        if p["path"].stem == slug:
            return p
    return None


def duplicates():
    """Pages that look like someone else's, for the "same person?" question."""
    def brief(p):
        text = p["path"].read_text()
        entries = timeline(text)
        return {"slug": p["path"].stem, "nome": p["nome"], "aliases": p["aliases"],
                "papel": ata.frontmatter(text).get("role") or "", "reunioes": len(entries),
                "ultima": entries[0] if entries else None}
    return [{"pessoa": brief(p), "candidatos": [dict(brief(q), motivo=tr(why) if why else why) for q, why in cands]}
            for p, cands in ata.duplicate_suggestions()]


# ---------------------------------------------------------------- para rever
#
# Everything ata wasn't sure about, as questions answered with one click: the same
# person twice, voices without a name, people only mentioned, commitments that look
# done or are late, people and meetings that look like they belong to a team. An
# answer either changes the files or is remembered (.ata/review-dismissed.json) so the
# same question doesn't come back. Its keys: "voices:<stem>", "done:<commitment id>",
# "keep:<person>", "team:<person>:<team>", "meeting:<stem>".

def review_ignored():
    return set(ata.load_json(ata.STATE / "review-dismissed.json", []))


def review_ignore(key):
    with LOCK:
        ata.save_json(ata.STATE / "review-dismissed.json", sorted(review_ignored() | {str(key)}))


PENDING_VOICE = ("unknown", "guessed", "calendar", "no-voice")


def review_voices(ignored, known, all_c):
    out = []
    for f in sorted(ata.MEETINGS.glob("*.md"), reverse=True)[:60]:
        stem = f.stem
        if f"voices:{stem}" in ignored:
            continue
        text = f.read_text()
        voices = ata.load_json(ata.SPEAKERS / f"{stem}.json", {})
        lines = transcript(text)
        said = {}
        for l in lines:
            said.setdefault(l["who"], []).append(l)
        labels = {k: v.get("source", "") for k, v in voices.items() if v.get("source") in PENDING_VOICE and k in said}
        for who in said:
            if ata.SPEAKER_LABEL.fullmatch(who) and who not in voices:
                labels[who] = "no-voice"
        if not labels:
            continue
        fm = ata.frontmatter(text)
        named = {k for k, v in voices.items() if v.get("source") in ("voice", "confirmed")}
        options = [g["nome"] for g in ata.note_guests(fm)]
        for n in fm.get("participants") or []:
            p = ata.find_person(n, known)
            name = p["nome"] if p else n
            if isinstance(n, str) and not ata.is_owner(n) and not ata.SPEAKER_LABEL.fullmatch(n) and n != ata.OTHERS:
                options.append(name)
        link = f"[[meetings/{stem}|"  # meetings from before invitees were kept: whoever it mentions
        options += [p["nome"] for p in known if link in p["path"].read_text()]
        options = [o for o in dict.fromkeys(options) if o not in named]
        open_ = sum(1 for c in all_c if not c["done"] and c["stem"] == stem and c["who"] in labels)
        out.append({"stem": stem, "titulo": fm.get("title") or stem, "data": fm.get("date", ""),
                    "compromissos": open_, "sugestoes": options,
                    "falantes": [{"label": k, "source": src, "t": said[k][0]["t"],
                                  "amostra": " ".join(l["text"] for l in sorted(said[k], key=lambda l: -len(l["text"]))[:2])[:220]}
                                 for k, src in sorted(labels.items())]})
    return out


def participations(known):
    """slug -> number of meetings the person was listed as present in."""
    count = {}
    for f in ata.MEETINGS.glob("*.md"):
        for n in ata.frontmatter(f.read_text()).get("participants") or []:
            p = ata.find_person(n, known) if isinstance(n, str) else None
            if p:
                count[p["path"].stem] = count.get(p["path"].stem, 0) + 1
    return count


def review_only_mentioned(ignored, known, all_teams):
    """Pages ata made for someone who was only talked about, and nobody has touched since."""
    present = participations(known)
    in_team = set()
    for t in all_teams:
        in_team |= ata.team_member_keys(t, known)
    out = []
    for p in known:
        slug = p["path"].stem
        if present.get(slug) or f"keep:{slug}" in ignored or ata.person_keys(p) & in_team:
            continue
        text = p["path"].read_text()
        entries = timeline(text)
        if not entries or p.get("email") or person_notes(text) or ata.attachments(p):
            continue  # added by hand, or something was written about them
        out.append({"slug": slug, "nome": p["nome"], "reunioes": len(entries),
                    "notas": [n for e in entries[:2] for n in e["notas"]][:3]})
    return out


def review_teams(ignored, known, all_teams):
    """People who keep showing up in a team's meetings without being in any team, and
    recent meetings without a team whose people are mostly from one."""
    out = []
    if not all_teams:
        return out
    in_any = set()
    for t in all_teams:
        in_any |= ata.team_member_keys(t, known)
    for t in all_teams:
        seen = {}
        for stem, _, _ in ata.team_meetings(t, all_teams, known):
            for n in ata.frontmatter((ata.MEETINGS / f"{stem}.md").read_text()).get("participants") or []:
                p = ata.find_person(n, known) if isinstance(n, str) else None
                if p and not ata.is_owner(p["nome"]) and not (ata.person_keys(p) & in_any):
                    seen[p["path"].stem] = (p, seen.get(p["path"].stem, (p, 0))[1] + 1)
        for slug, (p, n) in seen.items():
            if n >= 2 and f"team:{slug}:{t['slug']}" not in ignored:
                out.append({"tipo": "membro", "chave": f"team:{slug}:{t['slug']}", "pessoa": {"slug": slug, "nome": p["nome"]},
                            "time": {"slug": t["slug"], "nome": t["nome"]}, "reunioes": n})
    since = f"{dt.date.today() - dt.timedelta(days=30):%Y-%m-%d}"
    for m in meetings(with_teams=True):
        if m["times"] or m["times_manual"] is not None or m["data"][:10] < since or f"meeting:{m['stem']}" in ignored:
            continue
        others = [ata.find_person(n, known) for n in m["participantes"] if isinstance(n, str) and not ata.is_owner(n)]
        others = [p for p in others if p]
        best = max(all_teams, key=lambda t: sum(1 for p in others if ata.person_keys(p) & ata.team_member_keys(t, known)))
        hits = sum(1 for p in others if ata.person_keys(p) & ata.team_member_keys(best, known))
        if hits:
            out.append({"tipo": "reuniao", "chave": f"meeting:{m['stem']}", "reuniao": {"stem": m["stem"], "titulo": m["titulo"], "data": m["data"]},
                        "time": {"slug": best["slug"], "nome": best["nome"]}, "pessoas": hits, "total": len(others)})
    return out


def review():
    ignored = review_ignored()
    known, all_teams = ata.people(), ata.teams()
    all_c = commitments()
    by_line = {c["id"]: c for c in all_c if not c["done"]}
    feitos = []
    for sug in ata.load_json(ata.DONE_SUGGESTIONS, []):
        c = by_line.get(line_id(sug.get("line", "")))
        if c and f"done:{c['id']}" not in ignored:
            feitos.append(dict(c, evidencia=sug.get("evidence", ""), fonte=sug.get("stem")))
    seen_feitos = {c["id"] for c in feitos}
    mentions = ata.load_json(ata.MENTIONS, {})
    data = {
        "duplicados": duplicates(),
        "vozes": review_voices(ignored, known, all_c),
        "mencionadas": sorted(({"nome": k, "entradas": v} for k, v in mentions.items()),
                              key=lambda x: (-len(x["entradas"]), x["nome"])),
        "so_mencionadas": review_only_mentioned(ignored, known, all_teams),
        "feitos": feitos,
        "atrasados": [c for c in all_c if c["overdue"] and c["id"] not in seen_feitos],
        "times": review_teams(ignored, known, all_teams),
    }
    data["total"] = sum(len(v) for v in data.values())
    return data


def postpone(cid, days=7):
    c = next((c for c in commitments() if c["id"] == cid), None)
    if c is None:
        raise KeyError(tr("commitment not found"))
    due = max(dt.date.today(), dt.date.fromisoformat(c["due"]) if c["due"] else dt.date.today()) + dt.timedelta(days=days)
    return edit_commitment(cid, c["who"], c["what"], f"{due:%Y-%m-%d}", c["details"])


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
        title = ata.frontmatter(text).get("title") or ata.frontmatter(text).get("name") or f.stem
        hits.append({"kind": kind, "stem": f.stem, "titulo": title, "count": low.count(q),
                     "snippet": ("…" if a else "") + text[a:b].replace("\n", " ") + ("…" if b < len(text) else "")})
    return hits[:50]


def update_file(uid):
    f = ata.UPDATES / f"{uid}.md"
    if "/" in uid or not f.exists():
        raise KeyError(tr("update not found"))
    return f


def update_summary(f):
    fm = ata.frontmatter(f.read_text())
    return {"id": f.stem, "de": fm.get("from", ""), "ate": fm.get("to", ""), "formato": fm.get("format") or "5-15",
            "para": fm.get("audience", ""), "notas": fm.get("notes", ""), "gerado": fm.get("generated", "")}


# ---------------------------------------------------------------- writes

def toggle_commitment(cid):
    """Tick or untick; a ticked commitment gets "  ✔ done <today>" under it, which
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
        raise ValueError(tr("who or what is missing"))
    if due and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", due):
        raise ValueError(tr("the deadline must be YYYY-MM-DD"))
    with LOCK:
        text = ata.COMMITMENTS.read_text() if ata.COMMITMENTS.exists() else ata.COMMITMENTS_HEADER
        line = f"- [ ] **{who}**: {what}" + (f"{ata.DUE}{due}" if due else "")
        extra = "".join(f"  {l.rstrip()}\n" for l in (details or "").strip().splitlines() if l.strip())
        ata.COMMITMENTS.write_text(text.rstrip("\n") + "\n" + line + "\n" + extra)
        return line_id(line)


def save_person(slug, data):
    p = find_slug(slug)
    if p is None:
        raise KeyError(tr("person not found"))
    with LOCK:
        text = p["path"].read_text()
        if "notas" in data:
            notes = data["notas"].strip()
            head, sep, rest = text.partition(ata.NOTES)
            tail = rest.partition(ata.TIMELINE)
            text = (head + sep + "\n\n" + (notes + "\n\n" if notes else "")
                    + (tail[1] + tail[2] if tail[1] else ""))
        for key, fm_key in (("papel", "role"), ("email", "email")):
            if key in data:
                text = ata.put_frontmatter(text, fm_key, json.dumps(str(data[key]).strip(), ensure_ascii=False))
        if "aliases" in data:
            aliases = [a.strip() for a in data["aliases"] if isinstance(a, str) and a.strip()]
            text = ata.set_frontmatter(text, "aliases", ata.yaml_list(aliases))
        p["path"].write_text(text)


def add_person(name):
    name = name.strip()
    if not name:
        raise ValueError(tr("the name is missing"))
    if ata.find_person(name, ata.people()):
        raise ValueError(tr("{name} already exists", name=name))
    ata.PEOPLE.mkdir(parents=True, exist_ok=True)
    path = ata.PEOPLE / f"{ata.slugify(name)}.md"
    path.write_text(ata.PERSON_TEMPLATE.format(
        name=json.dumps(name, ensure_ascii=False), title=name, date="", timeline=ata.TIMELINE))
    return path.stem


# "Perguntar" can't edit files. When something is worth recording, the LLM proposes it
# in a block the page turns into an editable card with a "Registar" button, so every
# write is the user's and lands in the format ata reads.
ACTIONS_HINT = """You can't edit files. When something is worth recording, propose it at the end of your
answer, one block per action, and the user records it with a button:
```ata-commitment
{{"who": "{owner}", "what": "one short, concrete sentence", "due": "YYYY-MM-DD or null", "details": "context, links, steps (optional)"}}
```
```ata-note
{{"person": "Name", "text": "what's worth remembering about the person, in a few lines"}}
```
A commitment is one sentence (verb + what); context goes in "details". Write the values in the
language of the conversation. Today is {today}. Never say you recorded anything: you only propose."""

ASK_RULES = """You answer questions about the user's second brain (meetings, people, teams,
commitments, decisions), read-only. Answer in the language of the question, quoting the notes
as they are and citing where each point comes from (note and date)."""


def ask_system():
    """What every "Perguntar" conversation starts with, whichever the LLM."""
    parts = [ASK_RULES, ACTIONS_HINT.format(owner=ata.OWNER or "the user", today=dt.date.today().isoformat()),
             "Teams are in teams/<team>.md: members, and where the team lives in Jira, Confluence and Slack. "
             "A meeting belongs to a team if its title names it or if the members are most of its participants.",
             "Documents about each person (old notes, reviews) are in people/attachments/<person>/; "
             "for .docx/.pdf read the .txt next to them."]
    if ata.ATLASSIAN:
        parts.append("You can read the company's Jira and Confluence if it helps to answer; "
                     "cite the links of the tickets and pages you use.")
    if ata.SLACK:
        parts.append("You can read the company's Slack (channels and direct messages) if it helps to answer; "
                     "never send, schedule or react to messages.")
    if ata.GOOGLE:
        parts.append("You can read Google Drive and Google Docs files, e.g. the ones that come in links; "
                     "read only, never edit, share or request access.")
    return "\n\n".join(parts)


def append_note(name, note):
    """Add a dated line to a person's "Notas" (creating the person if needed)."""
    name, note = name.strip(), " ".join(note.split())
    if not name or not note:
        raise ValueError(tr("the person or the text is missing"))
    p = ata.find_person(name, ata.people())
    slug = p["path"].stem if p else add_person(name)
    p = find_slug(slug)
    with LOCK:
        text = p["path"].read_text()
        head, sep, rest = text.partition(ata.NOTES)
        if not sep:
            raise ValueError(tr("the person's page has no {section} section", section=ata.NOTES[3:]))
        notes, tsep, tail = rest.partition(ata.TIMELINE)
        notes = notes.strip()
        notes = (notes + "\n" if notes else "") + f"- {dt.date.today():%Y-%m-%d}: {note}"
        p["path"].write_text(head + sep + "\n\n" + notes + "\n\n" + (tsep + tail if tsep else ""))
    return slug


def ask(question, session=None):
    """One turn of a conversation over the second brain. Returns {"answer", "session"}."""
    question = question.strip()
    if not question:
        raise ValueError(tr("the question is missing"))
    if not ata.llm.available():
        raise RuntimeError(ata.llm.problem())
    if ata.llm.has_agent():
        return ask_agent(question, session)
    return ask_api(question, session)


def ask_agent(question, session=None):
    """Claude Code reads the brain itself. The first turn starts a session with a known
    id; follow-ups resume it, so it remembers what was asked and answered (and read)."""
    cmd = ata.llm.claude_cmd("Read", "Grep", "Glob")
    if session:
        if not re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", session):
            raise ValueError(tr("invalid conversation"))
        cmd[2:2] = ["--resume", session]
    else:
        session = str(uuid.uuid4())
        cmd[2:2] = ["--session-id", session]
    cmd[2:2] = ["--append-system-prompt", ask_system()]  # per call: a resumed session doesn't keep it
    # Run inside the brain: Claude Code loads CLAUDE.md there, which imports AGENTS.md, the
    # guide to the folder.
    out = subprocess.run(cmd, env=ata.llm.claude_env(), input=question, capture_output=True, text=True,
                         timeout=900, cwd=str(ata.BRAIN))
    if out.returncode != 0 or not out.stdout.strip():
        raise RuntimeError(out.stderr.strip()[:300] or tr("no answer"))
    return {"answer": out.stdout.strip(), "session": session}


# With an API model there's no agent to read the files: ata picks the notes that matter for
# each question (ata_search) and sends them along, with AGENTS.md as the guide. The
# conversation is kept in .ata/conversations/<id>.json, so follow-ups have what came before.

CONVERSATIONS_KEEP = 20  # turns sent back to the model


def ask_api(question, session=None):
    import ata_search
    folder = ata.STATE / "conversations"
    if session:
        if not re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", session):
            raise ValueError(tr("invalid conversation"))
        history = ata.load_json(folder / f"{session}.json", {}).get("messages", [])
    else:
        session, history = str(uuid.uuid4()), []
    # follow-ups ("and the first one?") are searched with the questions before them
    earlier = " ".join(m["content"] for m in history if m["role"] == "user")[-1500:]
    budget = min(80000, ata.llm.CONTEXT * 2) if ata.llm.PROVIDER == "ollama" else 80000
    notes = ata_search.context(ata, f"{earlier} {question}", budget=budget)
    guide = ata.GUIDE.read_text() if ata.GUIDE.exists() else ""
    system = ask_system() + ("\n\nThe guide to the second brain (AGENTS.md):\n\n" + guide if guide else "")
    turn = (f"Notes from the second brain picked for this question (not all of it; cite their source):"
            f"\n\n{notes or '(nothing found)'}"
            f"\n\n---\n\nQuestion: {question}")
    answer = ata.llm.chat(history[-CONVERSATIONS_KEEP:] + [{"role": "user", "content": turn}], system=system, timeout=900)
    history += [{"role": "user", "content": question}, {"role": "assistant", "content": answer}]
    ata.save_json(folder / f"{session}.json", {"provider": ata.llm.label(), "messages": history})
    return {"answer": answer, "session": session}


def run_ata(*args):
    """Long operations (re-summarizing) reuse the CLI in a subprocess, so a failure
    there (it can sys.exit) never takes the server down."""
    out = subprocess.run([sys.executable, str(Path(ata.__file__).resolve()), *args],
                         capture_output=True, text=True, timeout=900)
    if out.returncode != 0:
        raise RuntimeError((out.stderr or out.stdout).strip().splitlines()[-1:] or [tr("failed")])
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
            return self._error(404, e.args[0] if e.args else tr("not found"))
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
            return {"owner": ata.OWNER, "brain": str(ata.BRAIN).replace(str(Path.home()), "~", 1), "team": team, "times": times,
                    "abertos": sum(1 for c in all_c if not c["done"]),
                    "atrasados": sum(1 for c in all_c if c["overdue"]),
                    "reunioes": ms[:5]}
        if route == "settings":  # the window's language
            return {"lang": ata_i18n.LANG}
        if route == "llm":  # which LLM answers, for the window to say so
            return {"label": ata.llm.label(), "agent": ata.llm.has_agent(), "local": ata.llm.is_local(),
                    "problem": ata.llm.problem()}
        if route == "meetings":
            return meetings(with_teams=True)
        if route.startswith("meeting/"):
            stem = route[8:]
            f = ata.MEETINGS / f"{stem}.md"
            if not f.exists() or "/" in stem:
                raise KeyError(tr("meeting not found"))
            text = f.read_text()
            data = meeting_summary(f)
            data["secoes"] = {k: v for k, v in sections(text).items() if k != ata.TRANSCRIPT[3:]}
            data["transcricao"] = transcript(text)
            data["audio"] = ata.frontmatter(text).get("audio", "")
            voices = ata.load_json(ata.SPEAKERS / f"{stem}.json", {})
            data["falantes"] = [{"label": k, "source": v.get("source", "")} for k, v in voices.items()]
            data["convidados"] = [g["nome"] for g in ata.note_guests(ata.frontmatter(text))]
            # meetings from before voice prints: still let "Speaker N" be named
            for label in sorted({l["who"] for l in data["transcricao"]}):
                if ata.SPEAKER_LABEL.fullmatch(label) and label not in voices:
                    data["falantes"].append({"label": label, "source": "no-voice"})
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
                m = re.search(r"\[\[meetings/([^|\]]+)\|([^\]]*)\]\]", head)
                out.append({"date": head[:10], "stem": m.group(1) if m else None,
                            "titulo": m.group(2) if m else head,
                            "decisoes": [l[2:] for l in body.splitlines() if l.startswith("- ")]})
            return out
        if route == "people/duplicados":
            return duplicates()
        if route == "rever":
            return review()
        if route == "rever/total":
            return {"total": review()["total"]}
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
                raise KeyError(tr("person not found"))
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
            raise KeyError(tr("unknown person"))
        if route == "search":
            return search((q.get("q") or [""])[0])
        raise KeyError(tr("unknown route"))

    def send_static(self, path):
        rel = "index.html" if path in ("", "/") else path.lstrip("/")
        f = (WEB / rel).resolve()
        if WEB.resolve() not in f.parents or not f.is_file():
            raise KeyError(tr("not found"))
        ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype.endswith("javascript"):
            ctype += "; charset=utf-8"
        self._send(200, f.read_bytes(), ctype)

    def send_audio(self, rel):
        f = (ata.AUDIO / Path(rel).name).resolve()
        if not f.is_file():
            raise KeyError(tr("audio not found"))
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
            return self._error(403, tr("request refused"))
        route = urlparse(self.path).path[5:] if self.path.startswith("/api/") else ""
        try:
            if route.startswith("upload/"):  # raw file bytes, not JSON
                return self._send(200, self.upload(route[7:]))
            body = self._body()
            return self._send(200, self.post_api(route, body) or {"ok": True})
        except KeyError as e:
            return self._error(404, e.args[0] if e.args else tr("not found"))
        except (ValueError, RuntimeError) as e:
            return self._error(400, e.args[0] if e.args else str(e))
        except Exception as e:
            return self._error(500, f"{type(e).__name__}: {e}")

    def upload(self, slug):
        p = find_slug(unquote(slug))
        if p is None:
            raise KeyError(tr("person not found"))
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_UPLOAD:
            raise ValueError(tr("file too big (at most {mb} MB)", mb=MAX_UPLOAD // 1_000_000))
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
                raise KeyError(tr("person not found"))
            target = ata.attachment_dir(p) / Path(body.get("name", "")).name
            if not target.is_file():
                raise KeyError(tr("document not found"))
            if action == "abrir":  # in its own app (Word, Preview…), on this Mac
                subprocess.run(["open", str(target)], check=False)
                return {"ok": True}
            if action == "apagar":
                with LOCK:
                    ata.remove_attachment(p, target.name)
                return {"ok": True}
            raise KeyError(tr("unknown route"))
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
                raise KeyError(tr("meeting not found"))
            run_ata("delete", str(note))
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
                raise KeyError(tr("team not found"))
            run_ata("briefing", "--team", t["nome"])
            return {"ok": True}
        if route == "people/add":
            return {"slug": add_person(body.get("nome", ""))}
        if route == "people/juntar":  # {"de": slug, "para": slug}: they are the same person
            src, dst = find_slug(body.get("de", "")), find_slug(body.get("para", ""))
            if src is None or dst is None:
                raise KeyError(tr("person not found"))
            with LOCK:
                ata.merge_people(src, dst)
            return {"slug": dst["path"].stem}
        if route == "rever/ignorar":  # {"chave"}: don't ask this again
            review_ignore(body.get("chave", ""))
            return {"ok": True}
        if route == "mencionadas/acompanhar":  # {"nome"}: give them a page
            with LOCK:
                p = ata.follow_mention(body.get("nome", ""))
            return {"slug": p["path"].stem if p else None}
        if route == "mencionadas/juntar":  # {"nome", "slug"}: the mentioned name is someone with a page
            p = find_slug(body.get("slug", ""))
            nome = str(body.get("nome", "")).strip()
            if p is None or not nome:
                raise KeyError(tr("person not found"))
            with LOCK:
                if ata.slugify(nome) not in ata.person_keys(p):
                    text = p["path"].read_text()
                    p["path"].write_text(ata.put_frontmatter(text, "aliases", ata.yaml_list([*p["aliases"], nome])))
                ata.follow_mention(nome)
            return {"slug": p["path"].stem}
        if route == "mencionadas/ignorar":  # {"nome"}: never make a page for this name
            with LOCK:
                ata.ignore_name(body.get("nome", ""))
            return {"ok": True}
        if route == "people/arquivar":  # {"slug"}
            p = find_slug(body.get("slug", ""))
            if p is None:
                raise KeyError(tr("person not found"))
            with LOCK:
                ata.archive_person(p)
            return {"ok": True}
        if route == "commitments/adiar":  # {"id", "dias"}
            return {"id": postpone(body.get("id", ""), int(body.get("dias") or 7))}
        if route == "people/distintos":  # {"a": slug, "b": slug}: not the same person, don't ask again
            a, b = find_slug(body.get("a", "")), find_slug(body.get("b", ""))
            if a is None or b is None:
                raise KeyError(tr("person not found"))
            with LOCK:
                ata.mark_distinct(a["path"].stem, b["path"].stem)
            return {"ok": True}
        if route == "updates/gerar":
            de, ate = body.get("de", ""), body.get("ate", "")
            if not (re.fullmatch(r"\d{4}-\d{2}-\d{2}", de) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", ate)):
                raise ValueError(tr("dates must be YYYY-MM-DD"))
            fmt = body.get("formato") if body.get("formato") in ata.UPDATE_FORMATS else "state-of-me"
            run_ata("week", "--from", de, "--to", ate, "--format", fmt,
                    "--for", str(body.get("para") or ""), "--notes", str(body.get("notas") or ""))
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
                raise KeyError(tr("person not found"))
            run_ata("briefing", p["nome"])
            return {"ok": True}
        if route == "speaker":
            note = ata.MEETINGS / f"{body.get('stem', '')}.md"
            if not note.exists() or "/" in body.get("stem", ""):
                raise KeyError(tr("meeting not found"))
            pairs = body.get("nomes") if isinstance(body.get("nomes"), list) else [body]
            args = []
            for x in pairs:
                label, name = str(x.get("label", "")).strip(), str(x.get("name", "")).strip()
                if not label or not name:
                    raise ValueError(tr("the name is missing"))
                args += [label, name]
            run_ata("name", str(note), *args)
            return {"ok": True}
        if route == "refresh":
            note = ata.MEETINGS / f"{body.get('stem', '')}.md"
            if not note.exists():
                raise KeyError(tr("meeting not found"))
            run_ata("refresh", str(note))
            return {"ok": True}
        if route == "notes/append":
            return {"slug": append_note(body.get("pessoa", ""), body.get("texto", ""))}
        if route == "ask":
            return ask(body.get("question", ""), body.get("session") or None)
        raise KeyError(tr("unknown route"))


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
