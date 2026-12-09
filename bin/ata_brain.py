"""Keeping the second brain: meeting notes, people (with calendar invitees, mentions and
duplicates), commitments, decisions, teams and documents about a person.
"""

import datetime as dt
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

from ata_i18n import tr
from ata_core import (  # noqa: F401
    ATTACHMENTS, ATTENDED, BRIEFINGS, COMMITMENTS, COMMITMENTS_HEADER, DECISIONS,
    DECISIONS_HEADER, DISTINCT, DONE_SUGGESTIONS, DUE, IGNORED, LIXO_PESSOAS,
    ME, MEETINGS, MEETING_TYPES, MENTIONS, NOTES, NO_SPEECH,
    OTHERS, OWNER, PEOPLE, PERSON_TEMPLATE, SECTIONS, SPEAKERS,
    SPEAKER_LABEL, TEAMS, TIMELINE, TRANSCRIPT, TRASH, VOICES,
    frontmatter, load_json, meeting_link, norm, save_json, set_frontmatter,
    slugify, upsert_section, yaml_list,
)


def build_note(when, minutes, summary, transcript, title, audio_rel, guests=()):
    s = summary or {}
    title = s.get("title") or title or "Meeting"
    kind = s.get("type") if s.get("type") in MEETING_TYPES else "other"
    parts = [
        "---",
        f"date: {when:%Y-%m-%d %H:%M}",
        f"duration_min: {minutes}",
        f"title: {json.dumps(title, ensure_ascii=False)}",
        f"type: {json.dumps(kind)}",
    ] + ([f"language: {s['language']}"] if re.fullmatch(r"[a-z]{2}", str(s.get("language") or "")) else []) + [
        f"participants: {yaml_list(s.get('participants', []))}",
        f"tags: {yaml_list(s.get('tags', []))}",
        f"audio: {audio_rel}",
    ]
    if guests:  # calendar invitees, "Name <email>": who people are, beyond the first name heard
        parts.append(f"invitees: {yaml_list([guest_label(g) for g in guests])}")
    parts += ["---", "", f"# {title}", ""]
    if summary:
        parts += [SECTIONS["summary"], "", s.get("summary", ""), ""]
        if s.get("decisions"):
            parts += [SECTIONS["decisions"], ""] + [f"- {d}" for d in s["decisions"]] + [""]
        if s.get("actions"):
            # The checklist with status lives in commitments.md; this is the snapshot.
            parts += [SECTIONS["actions"], ""]
            for a in s["actions"]:
                due = f" (due {a['due']})" if a.get("due") else ""
                parts.append(f"- **{a.get('who', '?')}**: {a.get('what', '')}{due}")
            parts.append("")
        if s.get("topics"):
            parts += [SECTIONS["topics"], ""] + [f"- {t}" for t in s["topics"]] + [""]
    parts += [TRANSCRIPT, "", transcript or NO_SPEECH, ""]
    return title, "\n".join(parts)


def people():
    """Known people from people/*.md: [{"nome", "aliases", "path", "email"}]."""
    found = []
    for path in sorted(PEOPLE.glob("*.md")):
        fm = frontmatter(path.read_text())
        aliases = fm.get("aliases") if isinstance(fm.get("aliases"), list) else []
        found.append({"nome": fm.get("name") or path.stem, "aliases": aliases, "path": path,
                      "email": str(fm.get("email") or "").strip().lower()})
    return found


def is_owner(name):
    key = slugify(name)
    return key == slugify(ME) or (OWNER and key in (slugify(OWNER), slugify(OWNER.split()[0])))


def find_person(name, known):
    """By name, any alias, or email (calendar invitees come with an email)."""
    if "@" in name:
        email = name.strip().lower().removeprefix("mailto:")
        return next((p for p in known if p.get("email") == email), None)
    key = slugify(name)
    for p in known:
        if key in {slugify(p["nome"]), *(slugify(a) for a in p["aliases"])}:
            return p
    return None


def put_frontmatter(text, key, value):
    """Set `key`, adding it at the end of the frontmatter when the page doesn't have it."""
    if re.search(rf"(?m)^{key}:", text.partition("\n---\n")[0]):
        return set_frontmatter(text, key, value)
    return text.replace("\n---\n", f"\n{key}: {value}\n---\n", 1)


# ---------------------------------------------------------------- calendar invitees
#
# The calendar knows people better than the conversation: "Inês Souza <ines@…>"
# where the transcript only says "Inês". Invitees are kept in the meeting note
# (`invitees`) and used to give pages a full name and an email.


def guest_label(g):
    return f"{g['nome']} <{g['email']}>" if g.get("email") else g["nome"]


def parse_guest(text):
    m = re.fullmatch(r"\s*(.*?)\s*<([^<>@\s]+@[^<>\s]+)>\s*", str(text))
    if m:
        name, email = m.group(1), m.group(2).lower()
        return {"nome": name or email.split("@")[0], "email": email}
    return {"nome": str(text).strip(), "email": ""}


def note_guests(fm):
    return [parse_guest(g) for g in fm.get("invitees") or [] if str(g).strip()] \
        if isinstance(fm.get("invitees"), list) else []


def meta_guests(meta):
    """Invitees from the recording's meta.json: [{"nome", "email"}]."""
    if isinstance(meta.get("guests"), list):
        out = [{"nome": str(g.get("name") or "").strip(), "email": str(g.get("email") or "").strip().lower()}
               for g in meta["guests"] if isinstance(g, dict)]
    else:  # older app versions: names only (the emails list doesn't line up with them)
        out = [{"nome": str(n).strip(), "email": ""} for n in meta.get("attendees", []) if isinstance(n, str)]
    for g in out:
        if g["email"].startswith("mailto:"):
            g["email"] = g["email"][7:]
        if (not g["nome"] or "@" in g["nome"]) and g["email"]:
            g["nome"] = g["email"].split("@")[0].replace(".", " ").title()
    return [g for g in out if g["nome"] and not is_owner(g["nome"])]


def guest_for(name, guests):
    """The one invitee `name` refers to ("Inês" → "Inês Souza"), or None."""
    key = slugify(name)
    exact = [g for g in guests if slugify(g["nome"]) == key]
    if len(exact) == 1:
        return exact[0]
    short = [g for g in guests if is_short_form(name, g["nome"]) or nickname_of(name, g["nome"])]
    return short[0] if len(short) == 1 else None


# ---------------------------------------------------------------- only mentioned
#
# "O Wagner vai sair" makes Wagner worth a note, not a page in the team. Mentions of
# people without a page are kept here, per meeting, until the owner chooses to follow
# them (a page with those entries) or to ignore the name for good.


def ignored_names():
    return set(load_json(IGNORED, []))


def remember_mention(name, notes, stem, title, when):
    if slugify(name) in ignored_names():
        return
    mentions = load_json(MENTIONS, {})
    key = next((k for k in mentions if slugify(k) == slugify(name)), name)
    entries = [e for e in mentions.get(key, []) if e.get("stem") != stem]
    entries.append({"stem": stem, "title": title, "date": f"{when:%Y-%m-%d}",
                    "notes": [n for n in notes if isinstance(n, str) and n.strip()]})
    mentions[key] = sorted(entries, key=lambda e: e["stem"], reverse=True)
    save_json(MENTIONS, mentions)


def forget_mentions(stem):
    mentions = load_json(MENTIONS, {})
    if not any(e.get("stem") == stem for es in mentions.values() for e in es):
        return
    mentions = {k: [e for e in es if e.get("stem") != stem] for k, es in mentions.items()}
    save_json(MENTIONS, {k: es for k, es in mentions.items() if es})


def follow_mention(name):
    """Give a mentioned person a page, with the meetings they were mentioned in."""
    mentions = load_json(MENTIONS, {})
    key = next((k for k in mentions if slugify(k) == slugify(name)), None)
    if key is None:
        raise KeyError(tr("person not found"))
    known = people()
    PEOPLE.mkdir(parents=True, exist_ok=True)
    for e in reversed(mentions[key]):
        update_person(key, e["notes"], e["stem"], e["title"], dt.datetime.strptime(e["date"], "%Y-%m-%d"), known)
    del mentions[key]
    save_json(MENTIONS, mentions)
    return find_person(key, people())


def ignore_name(name):
    save_json(IGNORED, sorted(ignored_names() | {slugify(name)}))
    mentions = load_json(MENTIONS, {})
    save_json(MENTIONS, {k: v for k, v in mentions.items() if slugify(k) != slugify(name)})


def archive_person(person):
    """Put away a page (it goes to .ata/trash/people/) and stop following the name."""
    LIXO_PESSOAS.mkdir(parents=True, exist_ok=True)
    (BRIEFINGS / f"{person['path'].stem}.md").unlink(missing_ok=True)
    shutil.move(str(person["path"]), str(LIXO_PESSOAS / person["path"].name))
    for name in person_names_all(person):
        save_json(IGNORED, sorted(ignored_names() | {slugify(name)}))


# ---------------------------------------------------------------- same person, two pages
#
# A meeting often only says "Inês", and the page for "Inês Souza" has no such alias
# yet, so the meeting starts a new page. ata doesn't guess silently: it spots the
# likely pairs and asks, and the answer sticks. "Yes" folds one page into the other
# and keeps the short name as an alias (so the next meeting lands in the right
# place); "no" is remembered in .ata/distinct-people.json.


def name_tokens(name):
    return [t for t in slugify(name).split("-") if t]


def is_short_form(short, full):
    """'Inês' or 'Inês S.' of 'Inês Souza'; 'Inês Souza' of 'Inês de Souza Lima':
    same first name, fewer words, each of them (or its initial) in the long one, in order."""
    s, f = name_tokens(short), name_tokens(full)
    if not s or len(s) > len(f) or s == f or s[0] != f[0]:  # "Inês S." has as many words as "Inês Souza"
        return False
    i = 0
    for t in s:
        while i < len(f) and not (f[i] == t or (len(t) == 1 and f[i].startswith(t))):
            i += 1
        if i == len(f):
            return False
        i += 1
    return True


def nickname_of(short, full):
    """'Nico' of 'Nicolas', 'Tom' of 'Tomé', 'Ju' of 'Juliana': a first name that starts
    the other's first name. Weaker than is_short_form: only ever a question."""
    s, f = name_tokens(short), name_tokens(full)
    if not s or not f or len(s) > len(f) or s[0] == f[0]:
        return False
    return len(s[0]) >= 2 and f[0].startswith(s[0]) and (len(s) == 1 or s[1:] == f[1:len(s)])


def person_names_all(person):
    return [person["nome"], *person["aliases"]]


def distinct_pairs():
    return {frozenset(x) for x in load_json(DISTINCT, []) if isinstance(x, list) and len(x) == 2}


def mark_distinct(slug_a, slug_b):
    pairs = distinct_pairs() | {frozenset((slug_a, slug_b))}
    save_json(DISTINCT, sorted(sorted(p) for p in pairs))


def duplicate_suggestions(known=None):
    """[(person, [(candidate, why)])]: pages that are probably someone else's under a shorter
    name ("Inês" next to "Inês Souza"), or that share a name with another page. Each
    page is asked about once, against every person it could be."""
    known = people() if known is None else known
    distinct = distinct_pairs()

    def shorter(p, q):  # p is the one to fold into q
        lp, lq = len(name_tokens(p["nome"])), len(name_tokens(q["nome"]))
        return lp < lq or (lp == lq and p["path"].stem > q["path"].stem)

    out = []
    for p in known:
        if is_owner(p["nome"]):
            continue
        cands = []
        for q in known:
            if q is p or is_owner(q["nome"]) or frozenset((p["path"].stem, q["path"].stem)) in distinct:
                continue
            # p's own name only: once "Inês" is Inês Souza's alias, it says nothing about Inês Lima
            # same email or name: either could be the one to keep, so only one side asks
            if p.get("email") and p.get("email") == q.get("email"):
                why = "same email" if shorter(p, q) else None
            elif person_keys(p) & person_keys(q):
                why = "same name" if shorter(p, q) else None
            elif any(is_short_form(p["nome"], b) for b in person_names_all(q)):
                why = "short name"
            elif any(nickname_of(p["nome"], b) for b in person_names_all(q)):
                why = "nickname?"
            else:
                why = None
            if why:
                cands.append((q, why))
        if cands:
            out.append((p, cands))
    return out


def merge_people(src, dst):
    """`src` is `dst` under another name: move src's meetings, notes, documents, teams,
    commitments and voice to dst, keep src's names as dst's aliases, and retire src's
    page to .ata/trash/people/. Returns dst's name."""
    if src["path"] == dst["path"]:
        raise ValueError(tr("it's the same page"))
    s_text, d_text = src["path"].read_text(), dst["path"].read_text()
    s_fm, d_fm = frontmatter(s_text), frontmatter(d_text)
    src_keys = person_keys(src)
    known = people()  # before dst takes src's names

    # meetings: one entry per meeting; a meeting on both pages keeps every note once
    if TIMELINE not in d_text:
        d_text = d_text.rstrip("\n") + f"\n\n{TIMELINE}\n"
    d_head, _, d_tl = d_text.partition(TIMELINE)
    d_tl = d_tl.lstrip("\n")
    for section in re.split(r"(?m)^(?=### )", s_text.partition(TIMELINE)[2])[1:]:
        first = section.splitlines()[0]
        m = re.search(r"\[\[meetings/([^|\]]+)\|", first)
        if not m:
            d_tl = d_tl.rstrip("\n") + "\n\n" + section.strip("\n") + "\n"
            continue
        stem = m.group(1)
        existing = next((s for s in re.split(r"(?m)^(?=### )", d_tl)
                         if s.startswith("### ") and f"[[meetings/{stem}|" in s.splitlines()[0]), None)
        if existing:
            bullets = [l for s in (existing, section) for l in s.splitlines() if l.startswith("- ")]
            bullets = list(dict.fromkeys(bullets))
            if len(bullets) > 1:
                bullets = [b for b in bullets if b != f"- {ATTENDED}"]
            section = existing.splitlines()[0] + "\n\n" + "\n".join(bullets) + "\n"
        d_tl = upsert_section(d_tl, "### ", stem, section)
    text = d_head + TIMELINE + "\n\n" + d_tl.lstrip("\n")

    # free-form notes: src's go under dst's, marked
    s_notes = re.sub(r"<!--.*?-->", "", s_text.partition(NOTES)[2].partition(TIMELINE)[0], flags=re.S).strip()
    if s_notes and NOTES in text:
        head, sep, rest = text.partition(NOTES)
        notes, tsep, tail = rest.partition(TIMELINE)
        notes = notes.rstrip() + f"\n\n(from the page “{src['nome']}”)\n{s_notes}"
        text = head + sep + notes + "\n\n" + tsep + tail

    # names, role, email, last meeting
    dst_keys = person_keys(dst)
    aliases = list(dst["aliases"])
    for name in person_names_all(src):
        if slugify(name) not in dst_keys:
            aliases.append(name)
            dst_keys.add(slugify(name))
    text = put_frontmatter(text, "aliases", yaml_list(aliases))
    for key in ("role", "email"):
        if not str(d_fm.get(key) or "").strip() and str(s_fm.get(key) or "").strip():
            text = put_frontmatter(text, key, json.dumps(str(s_fm[key]).strip(), ensure_ascii=False))
    last = max(str(s_fm.get("last_meeting") or ""), str(d_fm.get("last_meeting") or ""))
    if last:
        text = put_frontmatter(text, "last_meeting", last)
    dst["path"].write_text(text)

    # documents
    s_dir, d_dir = attachment_dir(src), attachment_dir(dst)
    if s_dir.is_dir():
        d_dir.mkdir(parents=True, exist_ok=True)
        for f in sorted(s_dir.iterdir(), key=is_sidecar):  # originals first: their .txt goes along
            if not f.exists():
                continue
            target = d_dir / f.name
            n = 2
            while target.exists():
                target = d_dir / f"{f.stem} ({n}){f.suffix}"
                n += 1
            shutil.move(str(f), str(target))
            if not is_sidecar(target) and sidecar(f).exists():
                shutil.move(str(sidecar(f)), str(sidecar(target)))
        shutil.rmtree(s_dir, ignore_errors=True)

    # teams: list dst wherever src was listed
    for t in teams():
        def is_src(name):
            q = find_person(name, known)
            return (q is not None and q["path"] == src["path"]) or (q is None and slugify(name) in src_keys)
        if any(is_src(n) for n in t["membros"]):
            membros = list(dict.fromkeys(dst["nome"] if is_src(n) else n for n in t["membros"]))
            t["path"].write_text(set_frontmatter(t["path"].read_text(), "members", yaml_list(membros)))

    # commitments: "**Inês**:" becomes "**Inês Souza**:"
    if COMMITMENTS.exists():
        def rename(m):
            return m.group(1) + dst["nome"] + m.group(3) if slugify(m.group(2)) in src_keys else m.group(0)
        old = COMMITMENTS.read_text()
        new = re.sub(r"(?m)^(- \[[ xX]\] \*\*)([^*]+)(\*\*: )", rename, old)
        if new != old:
            COMMITMENTS.write_text(new)

    # voice: one entry per person, or neither entry wins a match (see match_voices)
    library = load_json(VOICES, {})
    entries = [(k, v) for k, v in library.items() if slugify(k) in src_keys | person_keys(dst)]
    if entries and not (len(entries) == 1 and entries[0][0] == dst["nome"]):
        total = sum(v.get("samples", 1) for _, v in entries)
        mean = [sum(v["vector"][i] * v.get("samples", 1) for _, v in entries) / total
                for i in range(len(entries[0][1]["vector"]))]
        norm_ = sum(x * x for x in mean) ** 0.5 or 1
        for k, _ in entries:
            library.pop(k, None)
        library[dst["nome"]] = {"vector": [round(x / norm_, 5) for x in mean], "samples": total}
        save_json(VOICES, library)

    # retire src
    (BRIEFINGS / f"{src['path'].stem}.md").unlink(missing_ok=True)
    LIXO_PESSOAS.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src["path"]), str(LIXO_PESSOAS / src["path"].name))
    pairs = [p for p in load_json(DISTINCT, []) if src["path"].stem not in p]
    if DISTINCT.exists():
        save_json(DISTINCT, pairs)
    return dst["nome"]


def new_person_page(name, when=None, email=""):
    path = PEOPLE / f"{slugify(name)}.md"
    n = 2
    while path.exists():
        path = PEOPLE / f"{slugify(name)}-{n}.md"
        n += 1
    text = PERSON_TEMPLATE.format(name=json.dumps(name, ensure_ascii=False), title=name,
                                  date=f"{when:%Y-%m-%d}" if when else "", timeline=TIMELINE)
    if email:
        text = put_frontmatter(text, "email", json.dumps(email))
    path.write_text(text)
    return {"nome": name, "aliases": [], "path": path, "email": email}


def adopt_guest(person, heard, guest, known):
    """What the calendar says about someone the meeting called `heard`: their email,
    their full name when the page only has the short one, and `heard` as an alias."""
    text = person["path"].read_text()
    changed = False
    others = [q for q in known if q["path"] != person["path"]]
    if guest and guest["email"] and not person.get("email") and not any(q.get("email") == guest["email"] for q in others):
        text = put_frontmatter(text, "email", json.dumps(guest["email"]))
        person["email"] = guest["email"]
        changed = True
    if guest and slugify(person["nome"]) != slugify(guest["nome"]) \
            and (is_short_form(person["nome"], guest["nome"]) or nickname_of(person["nome"], guest["nome"])) \
            and not any(slugify(guest["nome"]) in person_keys(q) for q in others):
        person["aliases"] = [*person["aliases"], person["nome"]]
        person["nome"] = guest["nome"]
        text = set_frontmatter(text, "name", json.dumps(guest["nome"], ensure_ascii=False))
        text = re.sub(r"(?m)^# .*$", f"# {guest['nome']}", text, count=1)
        changed = True
    if heard and slugify(heard) not in person_keys(person):
        person["aliases"] = [*person["aliases"], heard]
        changed = True
    if changed:
        text = put_frontmatter(text, "aliases", yaml_list(person["aliases"]))
        person["path"].write_text(text)


def resolve_person(name, known, guests=(), when=None, create=True):
    """The page for someone a meeting calls `name`, using the invitees to tell who
    "Inês" is. Creates the page (under the invitee's full name, when there is one)."""
    person = find_person(name, known)
    guest = guest_for(name, guests)
    if person is None and guest:
        person = (find_person(guest["email"], known) if guest["email"] else None) or find_person(guest["nome"], known)
    if person is None:
        if not create:
            return None
        person = new_person_page(guest["nome"] if guest else name, when, guest["email"] if guest else "")
        known.append(person)
    if guest or slugify(name) not in person_keys(person):
        adopt_guest(person, name, guest, known)
    return person


def update_person(name, notes, stem, title, when, known, guests=()):
    person = resolve_person(name, known, guests, when)
    path = person["path"]
    text = path.read_text()
    if TIMELINE not in text:
        text = text.rstrip("\n") + f"\n\n{TIMELINE}\n"
    head, _, timeline = text.partition(TIMELINE)
    notes = [n for n in notes if isinstance(n, str) and n.strip()] or [ATTENDED]
    block = f"### {when:%Y-%m-%d} · {meeting_link(stem, title)}\n\n" + "".join(f"- {n}\n" for n in notes)
    text = head + TIMELINE + "\n\n" + upsert_section(timeline.lstrip("\n"), "### ", stem, block).lstrip("\n")
    last = frontmatter(text).get("last_meeting", "")
    if f"{when:%Y-%m-%d}" > str(last):
        text = put_frontmatter(text, "last_meeting", f"{when:%Y-%m-%d}")
    path.write_text(text)
    return person["nome"]


def keywords(text):
    return {w for w in re.findall(r"\w+", norm(text)) if len(w) >= 4}


def same_commitment(a, b):
    """Two wordings of the same commitment (Claude rephrases on every run)."""
    ka, kb = keywords(a), keywords(b)
    return bool(ka and kb) and len(ka & kb) / min(len(ka), len(kb)) >= 0.6


def commitment_blocks(lines):
    """[[line, details]]: a commitment and the indented lines under it (description,
    calendar mark), which belong to it; other lines are blocks without details."""
    blocks = []
    for line in lines:
        if blocks and blocks[-1][0].startswith("- [") and line.startswith(("  ", "\t")) and line.strip():
            blocks[-1][1].append(line)
        else:
            blocks.append([line, []])
    return blocks


def update_commitments(actions, stem, when):
    """Merge one meeting's commitments into commitments.md. Items already there are
    kept as they are (ticked, edited, with details): a rephrased duplicate isn't added
    again. Open items from this meeting that nobody touched and that the new summary
    no longer has are dropped."""
    lines = (COMMITMENTS.read_text() if COMMITMENTS.exists() else COMMITMENTS_HEADER).splitlines()
    mine = f"[[meetings/{stem}|"
    blocks = commitment_blocks(lines)
    ours = [b for b in blocks if mine in b[0] and re.match(r"- \[[ xX]\] ", b[0])]
    text_of = lambda b: b[0][6:].split(" · ")[0]
    used = {id(b) for b in ours if b[1] or not b[0].startswith("- [ ] ")}  # ticked or with details
    new = []
    for a in actions:
        what = (a.get("what") or "").strip()
        if not what:
            continue
        who = (a.get("who") or "?").strip()
        who = (OWNER or ME) if is_owner(who) else who
        match = next((b for b in ours if text_of(b).startswith(f"**{who}**:") and same_commitment(text_of(b), what)), None)
        if match is not None:
            used.add(id(match))
            continue
        due = f"{DUE}{a['due']}" if a.get("due") else ""
        new.append(f"- [ ] **{who}**: {what}{due} · {meeting_link(stem, f'{when:%Y-%m-%d}')}")
    ours_ids = {id(b) for b in ours}
    blocks = [b for b in blocks if id(b) not in ours_ids or id(b) in used]
    lines = [l for b in blocks for l in [b[0], *b[1]]]
    while lines and not lines[-1].strip():
        lines.pop()
    if new and lines and not lines[-1].startswith(("- [", "  ")):
        lines.append("")
    COMMITMENTS.write_text("\n".join(lines + new) + "\n")


def update_decisions(decisions, stem, title, when):
    text = DECISIONS.read_text() if DECISIONS.exists() else DECISIONS_HEADER
    block = (f"## {when:%Y-%m-%d} · {meeting_link(stem, title)}\n\n"
             + "".join(f"- {d}\n" for d in decisions)) if decisions else None
    DECISIONS.write_text(upsert_section(text, "## ", stem, block))


def update_brain(summary, stem, title, when, guests=()):
    """Spread one meeting's summary into the people, commitments and decisions files.
    People who were only mentioned get no page of their own unless they already have
    one: they wait in .ata/mentions.json until the owner says to follow them."""
    forget_mentions(stem)
    if not summary:
        return
    PEOPLE.mkdir(parents=True, exist_ok=True)
    known = people()
    notes = {}
    for p in summary.get("people") or []:
        if isinstance(p, dict) and isinstance(p.get("name"), str):
            notes.setdefault(p["name"].strip(), []).extend(p.get("notes") or [])
    present = set()
    for name in summary.get("participants") or []:
        if isinstance(name, str):
            notes.setdefault(name.strip(), [])
            present.add(slugify(name))
    for name, person_notes in notes.items():
        if not name or is_owner(name) or SPEAKER_LABEL.fullmatch(name) or name == OTHERS:
            continue
        if slugify(name) in present or guest_for(name, guests) or find_person(name, known):
            update_person(name, person_notes, stem, title, when, known, guests)
        else:
            remember_mention(name, person_notes, stem, title, when)
    update_commitments([a for a in summary.get("actions") or [] if isinstance(a, dict)], stem, when)
    suggestions = [s for s in load_json(DONE_SUGGESTIONS, []) if s.get("stem") != stem]
    suggestions += [dict(d, stem=stem) for d in summary.get("done") or [] if isinstance(d, dict) and d.get("line")]
    if suggestions or DONE_SUGGESTIONS.exists():
        save_json(DONE_SUGGESTIONS, suggestions)
    update_decisions([d for d in summary.get("decisions") or [] if isinstance(d, str)], stem, title, when)


def file_note(when, minutes, summary, transcript, title_hint, stem, audio_rel, guests=()):
    note_path = MEETINGS / f"{stem}.md"
    old_head = note_path.read_text().partition("\n---\n")[0] if note_path.exists() else ""
    if not guests and old_head:  # re-summarizing: the invitees came with the recording
        guests = note_guests(frontmatter(old_head + "\n---\n"))
    title, note = build_note(when, minutes, summary, transcript, title_hint, audio_rel, guests)
    kept = re.search(r"(?m)^teams: .*$", old_head)  # teams linked by hand
    if kept:
        note = note.replace("\n---\n", f"\n{kept.group(0)}\n---\n", 1)
    note_path.write_text(note)
    update_brain(summary, stem, title, when, guests)
    return title, note_path


def delete_meeting(note_path):
    """Remove a meeting from the second brain: its entries on people's pages and in
    decisions.md, its untouched open commitments (ticked, edited or detailed ones stay,
    without the link), and its note, audio and voices, which go to .ata/trash/<stem>/."""
    note_path = Path(note_path).resolve()
    if note_path.parent != MEETINGS.resolve() or not note_path.exists():
        sys.exit(tr("not a meeting of the second brain: {path}", path=note_path))
    stem = note_path.stem
    link = f"[[meetings/{stem}|"
    forget_mentions(stem)
    for p in PEOPLE.glob("*.md"):
        text = p.read_text()
        if link not in text:
            continue
        head, sep, timeline = text.partition(TIMELINE)
        if sep:
            timeline = upsert_section(timeline.lstrip("\n"), "### ", stem, None).lstrip("\n")
            p.write_text(head + TIMELINE + "\n\n" + timeline)
    if DECISIONS.exists() and link in DECISIONS.read_text():
        DECISIONS.write_text(upsert_section(DECISIONS.read_text(), "## ", stem, None))
    if COMMITMENTS.exists() and link in COMMITMENTS.read_text():
        update_commitments([], stem, dt.datetime.now())  # drops the untouched open ones
        lines = COMMITMENTS.read_text().splitlines()
        COMMITMENTS.write_text("\n".join(re.sub(rf" · \[\[meetings/{re.escape(stem)}\|[^\]]*\]\]", "", l)
                                         for l in lines) + "\n")
    trash = TRASH / stem
    trash.mkdir(parents=True, exist_ok=True)
    audio = frontmatter(note_path.read_text()).get("audio") or ""
    for f in (note_path, MEETINGS / audio if audio else None, SPEAKERS / f"{stem}.json"):
        if f and f.is_file():
            shutil.move(str(f), str(trash / f.name))
    return trash


# ---------------------------------------------------------------- teams
#
# A team is a page listing its members (by name, as in people/) and where its work
# lives elsewhere (Jira project keys, Confluence spaces, Slack channels). Meetings
# aren't tagged by hand: a meeting belongs to a team when its title names the team,
# or when the team's members are most of the people in it (a 1:1 with a member
# counts), so it stays right as members change. A meeting can also be linked by hand
# (`teams: [...]` in its frontmatter, `[]` for none), which overrides the rule.


TEAM_TEMPLATE = """---
name: {name}
members: []
aliases: []
jira: []
confluence: []
slack: []
---

# {title}

## Notes

<!-- Mission, the quarter's goals, rituals, what's at stake. ata doesn't touch this. -->
"""


# The lists in a team's frontmatter, by the name the code and the window use for them.
TEAM_LISTS = {"membros": "members", "aliases": "aliases", "jira": "jira", "confluence": "confluence",
              "slack": "slack"}


def teams():
    """[{"nome", "slug", "path", "membros", "aliases", "jira", "confluence", "slack"}]"""
    found = []
    for path in sorted(TEAMS.glob("*.md")):
        fm = frontmatter(path.read_text())
        team = {"nome": fm.get("name") or path.stem, "slug": path.stem, "path": path}
        for key, fm_key in TEAM_LISTS.items():
            team[key] = [str(v) for v in fm.get(fm_key)] if isinstance(fm.get(fm_key), list) else []
        found.append(team)
    return found


def find_team(name, known_teams=None):
    key = slugify(name)
    for t in known_teams if known_teams is not None else teams():
        if key in (t["slug"], slugify(t["nome"]), *(slugify(a) for a in t["aliases"])):
            return t
    return None


def person_keys(person):
    return {slugify(person["nome"]), *(slugify(a) for a in person["aliases"])}


def team_member_keys(team, known):
    """Slugs of every name the team's members go by."""
    keys = set()
    for name in team["membros"]:
        p = find_person(name, known)
        keys |= person_keys(p) if p else {slugify(name)}
    return keys


def meeting_teams(participants, title, known_teams, known, explicit=None):
    """The teams a meeting belongs to (see the comment above). `explicit` is the
    meeting's own `teams:` list, set by hand: when there is one, it wins."""
    if isinstance(explicit, list):
        chosen = {slugify(str(x)) for x in explicit}
        return [t for t in known_teams if t["slug"] in chosen]
    others = [slugify(p) for p in participants if isinstance(p, str) and not is_owner(p)]
    title_key = f"-{slugify(title or '')}-"
    out = []
    for t in known_teams:
        names = [n for n in (slugify(t["nome"]), *(slugify(a) for a in t["aliases"])) if len(n) >= 2]
        by_title = any(f"-{n}-" in title_key for n in names)
        members = team_member_keys(t, known)
        present = sum(1 for o in others if o in members)
        if by_title or present >= 2 or (present and present * 2 >= len(others)):
            out.append(t)
    return out


def team_meetings(team, known_teams=None, known=None):
    """[(stem, frontmatter, text)] of the team's meetings, newest first."""
    known = known if known is not None else people()
    known_teams = known_teams if known_teams is not None else teams()
    out = []
    for note in sorted(MEETINGS.glob("*.md"), reverse=True):
        text = note.read_text()
        fm = frontmatter(text)
        parts = fm.get("participants") if isinstance(fm.get("participants"), list) else []
        if any(t["slug"] == team["slug"] for t in meeting_teams(parts, fm.get("title"), known_teams, known, fm.get("teams"))):
            out.append((note.stem, fm, text))
    return out


# ---------------------------------------------------------------- documents about a person
#
# Old 1:1 notes, performance reviews, career plans… dropped on a person so their
# briefings (and questions) start with what was known before ata. The text of
# Word/PDF/RTF files is extracted locally with what macOS ships (textutil, PDFKit)
# and kept next to the original, so Claude's Grep finds it too.


PLAIN_EXT = {".md", ".markdown", ".txt", ".text", ".csv", ".json", ".yaml", ".yml"}


TEXTUTIL_EXT = {".doc", ".docx", ".rtf", ".rtfd", ".odt", ".html", ".htm", ".webarchive", ".wordml"}


ATTACHMENT_EXT = PLAIN_EXT | TEXTUTIL_EXT | {".pdf"}


PDF_TEXT_JS = ('function run(a){ObjC.import("PDFKit");'
               'var d=$.PDFDocument.alloc.initWithURL($.NSURL.fileURLWithPath(a[0]));'
               'return d.isNil()?"":ObjC.unwrap(d.string)}')


def attachment_dir(person):
    return ATTACHMENTS / person["path"].stem


def is_sidecar(path):
    """'review.docx.txt' is the extracted text of 'review.docx'."""
    return path.suffix == ".txt" and path.with_suffix("").suffix != "" and path.with_suffix("").exists()


def sidecar(path):
    return path.with_name(path.name + ".txt")


def extract_text(path):
    """Text of a document, or "" when it can't be read."""
    ext = path.suffix.lower()
    try:
        if ext in PLAIN_EXT:
            return path.read_text(errors="replace")
        if ext in TEXTUTIL_EXT:
            out = subprocess.run(["textutil", "-convert", "txt", "-stdout", str(path)],
                                 capture_output=True, text=True, timeout=120)
        elif ext == ".pdf":
            out = subprocess.run(["osascript", "-l", "JavaScript", "-e", PDF_TEXT_JS, str(path)],
                                 capture_output=True, text=True, timeout=120)
        else:
            return ""
        return out.stdout.strip() if out.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def attachments(person):
    """[{"name", "path", "size", "mtime", "chars"}], newest first."""
    folder = attachment_dir(person)
    if not folder.is_dir():
        return []
    found = []
    for f in folder.iterdir():
        if not f.is_file() or f.name.startswith(".") or is_sidecar(f):
            continue
        text_file = f if f.suffix.lower() in PLAIN_EXT else sidecar(f)
        found.append({"name": f.name, "path": f, "size": f.stat().st_size, "mtime": f.stat().st_mtime,
                      "chars": text_file.stat().st_size if text_file.exists() else 0})
    return sorted(found, key=lambda a: a["mtime"], reverse=True)


def safe_filename(name):
    name = Path(str(name).replace("\\", "/")).name.strip().lstrip(".")
    name = re.sub(r'[\x00-\x1f:"<>|?*]', "", name)
    if not name:
        raise ValueError(tr("invalid file name"))
    if Path(name).suffix.lower() not in ATTACHMENT_EXT:
        raise ValueError(tr("file type not supported: {name} (use {types})", name=name,
                            types=", ".join(sorted(e[1:] for e in ATTACHMENT_EXT))))
    return name


def attach(person, name, data):
    """Keep a document about a person. Returns (saved path, characters of text read)."""
    name = safe_filename(name)
    folder = attachment_dir(person)
    folder.mkdir(parents=True, exist_ok=True)
    target, n = folder / name, 2
    while target.exists():  # never overwrite: "notas (2).docx"
        target = folder / f"{Path(name).stem} ({n}){Path(name).suffix}"
        n += 1
    target.write_bytes(data)
    text = extract_text(target)
    if target.suffix.lower() not in PLAIN_EXT and text:
        sidecar(target).write_text(text + "\n")
    return target, len(text)


def remove_attachment(person, name):
    target = attachment_dir(person) / Path(name).name
    if not target.is_file() or is_sidecar(target):
        raise KeyError(tr("document not found"))
    sidecar(target).unlink(missing_ok=True)
    target.unlink()
