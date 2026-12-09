"""What ata writes with the LLM besides meeting summaries: 1:1 and team briefings, and the
weekly update, with the context they are built from.
"""

import datetime as dt
import json
import re
import sys

import ata_llm as llm
from ata_i18n import tr
from ata_core import (  # noqa: F401
    BRIEFINGS, COMMITMENTS, DECISIONS, DONE_MARK, ME, MEETINGS,
    NOTES, OWNER, TIMELINE, TRANSCRIPT, UPDATES, frontmatter,
    slugify, today_label,
)
from ata_brain import (  # noqa: F401
    PLAIN_EXT, attachments, commitment_blocks, find_person, find_team, is_owner,
    people, sidecar, team_meetings, team_member_keys,
)


# ---------------------------------------------------------------- Jira, Confluence, Slack, Google
#
# Read-only access through Claude Code's connectors (see ata_llm). The flags are only
# on when the LLM is claude-code; with another provider the briefings use the notes alone.


ATLASSIAN, SLACK, GOOGLE = llm.ATLASSIAN, llm.SLACK, llm.GOOGLE


ATLASSIAN_BRIEFING = """
You have read access to the company's Jira and Confluence. Before writing, look for:
- Jira tickets assigned to {name}{email} updated in the last 30 days (what they delivered,
  what is in progress, what has been stuck or blocked for more than 5 days);
- the tickets mentioned in the notes below, to know their current state;
- Confluence pages {name} created or edited in the last 30 days.
Add a section on Jira and Confluence after the open items, with links, and use the tickets'
real state in the other sections (e.g. a commitment already resolved in Jira).
If the tools fail or don't find the person, say so in one line and go on with the notes only.
"""


SLACK_BRIEFING = """
You have read access to the company's Slack. Before writing, look for {name}{email}'s messages
from the last 14 days (channels, and direct messages with me): requests, questions, complaints,
blockers, things left unanswered. Add a section on Slack with what matters for the 1:1 (with
the date of each point; no small talk). If the tools fail or don't find the person, say so in
one line and go on.
"""


# Every prompt is in English; what comes back is in the language the notes are in.
OUTPUT_LANGUAGE = """Write in the language most of the notes below are written in (they may mix languages:
pick the main one), translating the section headings above into it. Use Markdown."""


def ask_llm(prompt, what, connectors=True, json_mode=False):
    """The LLM's answer, or exit with why it failed (for the CLI and the window)."""
    try:
        return llm.complete(prompt, connectors=connectors, json_mode=json_mode, timeout=900)
    except llm.LLMError as e:
        sys.exit(tr("{what} failed: {e}", what=tr(what), e=e))


# ---------------------------------------------------------------- briefings


BRIEFING_PROMPT = """You are the assistant of {owner}, an engineering manager. Prepare a short briefing for
the next conversation with {name}, from the notes below (the person's page, open commitments
and the latest meetings they were in). Today is {today}.

Use these sections (leave out the empty ones):
## In 30 seconds
2 or 3 sentences: who they are, what they have on their plate, how they were last time.
## Open items
Their open commitments and {owner}'s commitments to them, with deadlines (flag the overdue ones).
## To pick up
Topics left open, or that they raised and deserve a follow-up.
## Suggested questions
3 to 5 concrete questions for the conversation.
## Watch out
Signs to keep in mind (tiredness, frustration, repeated blockers), only if the notes show them.

Cite the date of the meeting each point comes from, in parentheses. Don't make anything up.
{language}

NOTES:
"""


def team_context(team, max_meetings=6):
    """What a team briefing is built from: the team page, its members' pages (notes
    and latest timeline entries), open commitments of members and from the team's
    meetings, and the summaries of its latest meetings."""
    known = people()
    members = [p for p in (find_person(n, known) for n in team["membros"]) if p]
    keys = team_member_keys(team, known)
    meetings = team_meetings(team, known=known)
    stems = {stem for stem, _, _ in meetings}
    commitments = []
    for line, details in commitment_blocks(COMMITMENTS.read_text().splitlines() if COMMITMENTS.exists() else []):
        m = re.match(r"- \[ \] \*\*([^*]+)\*\*: ", line)
        if m and (slugify(m.group(1)) in keys or any(f"meetings/{s}|" in line for s in stems)):
            commitments.append("\n".join([line, *details]))
    people_part = []
    for p in members:
        page = p["path"].read_text()
        notes, _, timeline = page.partition(NOTES)[2].partition(TIMELINE)
        entries = re.split(r"(?m)^### ", timeline)[1:3]
        people_part.append(f"### {p['nome']}\n{notes.strip()}\n" + "".join("### " + e for e in entries))
    summaries = [f"### Meeting {stem}\n" + text.partition(TRANSCRIPT)[0] for stem, _, text in meetings[:max_meetings]]
    return "\n\n".join([
        f"## Page of team {team['nome']}\n{team['path'].read_text()}",
        "## Members\n" + ("\n\n".join(people_part) or "(no members with a page)"),
        "## Open commitments\n" + ("\n".join(commitments) or "(none)"),
        "## The team's latest meetings\n" + ("\n\n".join(summaries) or "(none)")])


TEAM_BRIEFING_PROMPT = """You are the assistant of an engineering manager ({owner}). Prepare where team {name}
stands today, {today}, from the notes below (the team's page, people, commitments, meetings).
Concise and factual:

## In short
Two or three sentences: where the team is, what changed since the last meeting.

## What moved
## At risk or blocked
With whom it is and since when.

## Open commitments
The most important first; flag the overdue ones.

## By person
One line per member: what they have on their plate, any sign to keep in mind.

## For the next team meeting
Topics and questions.

Cite the date of the meeting each point comes from, in parentheses. Don't make anything up.
{language}

NOTES:
"""


TEAM_TOOLS_BRIEFING = """
Before writing, use the read access you have:{jira}{confluence}{slack}
Add a section on what happened outside the meetings, with links, and use the real state in the
other sections. If the tools fail, say so in one line and go on with the notes only.
"""


DOC_CHARS, DOCS_CHARS = 15_000, 60_000  # per document / all of a person's, in a briefing


def attachments_context(person):
    parts, total = [], 0
    for a in attachments(person):
        f = a["path"]
        text_file = f if f.suffix.lower() in PLAIN_EXT else sidecar(f)
        if not text_file.exists() or total >= DOCS_CHARS:
            continue
        text = text_file.read_text(errors="replace").strip()
        room = min(DOC_CHARS, DOCS_CHARS - total)
        if len(text) > room:
            text = text[:room] + "\n[…document cut…]"
        total += len(text)
        parts.append(f"### {a['name']} (added {dt.date.fromtimestamp(a['mtime']):%Y-%m-%d})\n{text}")
    return parts


def person_context(person, max_meetings=4):
    """The text a briefing is built from: the person page, the open commitments that
    involve them (theirs, and the owner's from meetings with them or naming them) and
    the summaries (not transcripts) of the last meetings they appear in."""
    page = person["path"].read_text()
    names = {slugify(person["nome"]), *(slugify(a) for a in person["aliases"])}
    stems = re.findall(r"\[\[meetings/([^|\]]+)", page.partition(TIMELINE)[2])
    commitments = []
    for line, details in commitment_blocks(COMMITMENTS.read_text().splitlines() if COMMITMENTS.exists() else []):
        m = re.match(r"- \[ \] \*\*([^*]+)\*\*: (.*)", line)
        if not m:
            continue
        who, rest = slugify(m.group(1)), slugify(m.group(2) + " " + " ".join(details))
        if who in names or (is_owner(m.group(1)) and (
                any(f"meetings/{s}|" in line for s in stems) or any(n and n in rest for n in names))):
            commitments.append("\n".join([line, *details]))
    meetings = []
    for stem in sorted(set(stems), reverse=True)[:max_meetings]:
        note = MEETINGS / f"{stem}.md"
        if note.exists():
            meetings.append(f"### Meeting {stem}\n" + note.read_text().partition(TRANSCRIPT)[0])
    docs = attachments_context(person)
    return "\n\n".join([f"## Page of {person['nome']}\n{page}",
                          "## Open commitments\n" + ("\n".join(commitments) or "(none)"),
                          "## Latest meetings\n" + ("\n\n".join(meetings) or "(none)")]
                         + ([f"## Documents about {person['nome']} (old notes, reviews…)\n"
                             + "\n\n".join(docs)] if docs else []))


def team_briefing(team):
    """A team's state of play, cached in .ata/briefings/team-<slug>.md."""
    prompt = TEAM_BRIEFING_PROMPT.format(owner=OWNER or "the user", name=team["nome"], today=today_label(),
                                         language=OUTPUT_LANGUAGE)
    jira = (f"\n- Jira, projects {', '.join(team['jira'])}: what closed in the last 14 days, what is in progress, "
            "what has been stuck for more than 5 days." if ATLASSIAN and team["jira"] else "")
    confluence = (f"\n- Confluence, spaces {', '.join(team['confluence'])}: pages created or edited in the last "
                  "14 days." if ATLASSIAN and team["confluence"] else "")
    slack = (f"\n- Slack, channels {', '.join(team['slack'])}: decisions, requests, incidents and blockers of the last "
             "7 days (no small talk)." if SLACK and team["slack"] else "")
    if jira or confluence or slack:
        prompt = TEAM_TOOLS_BRIEFING.format(jira=jira, confluence=confluence, slack=slack) + "\n" + prompt
    text = ask_llm(prompt + team_context(team), "o ponto de situação")
    BRIEFINGS.mkdir(parents=True, exist_ok=True)
    (BRIEFINGS / f"team-{team['slug']}.md").write_text(
        f"<!-- {dt.datetime.now():%Y-%m-%d %H:%M} -->\n# Team: {team['nome']}\n\n{text}\n")
    return text


def briefing(name):
    """Generate (and cache) a 1:1 briefing for a person. Returns Markdown."""
    person = find_person(name, people())
    if person is None:
        team = find_team(name)
        if team is None:
            sys.exit(tr("I don't know anyone (or any team) called {name} (see people/ and teams/)", name=name))
        return team_briefing(team)
    prompt = BRIEFING_PROMPT.format(owner=OWNER or "the user", name=person["nome"], today=today_label(),
                                    language=OUTPUT_LANGUAGE)
    email = f" (email {person['email']})" if person.get("email") else ""
    if ATLASSIAN:
        prompt = ATLASSIAN_BRIEFING.format(name=person["nome"], email=email) + "\n" + prompt
    if SLACK:
        prompt = SLACK_BRIEFING.format(name=person["nome"], email=email) + "\n" + prompt
    text = ask_llm(prompt + person_context(person), "o briefing")
    BRIEFINGS.mkdir(parents=True, exist_ok=True)
    (BRIEFINGS / f"{person['path'].stem}.md").write_text(
        f"<!-- {dt.datetime.now():%Y-%m-%d %H:%M} -->\n# Briefing: {person['nome']}\n\n{text}\n")
    return text


# ---------------------------------------------------------------- weekly update
#
# An update to share: Lenny Rachitsky's "State of me" for the manager (blockers,
# current priorities, what's on my mind) or Will Larson's "5-15" weekly update for
# peers (lethain.com/weekly-updates). Built from the
# meetings of the period (summaries, not transcripts), its decisions and the
# commitments ticked in it (the web page stamps the day a commitment is ticked), plus
# the owner's own notes for the "how I'm doing" part. Kept in .ata/updates/.


UPDATE_INTRO = """You are the assistant of {owner}, an engineering manager. Write, in the first person (as {owner}),
{what} for the period {start} to {end}, for {audience}. Today is {today}.
Short sentences, factual, no fluff and no self-praise.
"""


UPDATE_FORMATS = {
    # Lenny Rachitsky's "State of me": managing up, for the manager.
    "state-of-me": ("my \"State of me\"", "my manager", """
## Blockers and where I need help
First, because it's what matters most to the reader. One line per blocker: the problem and what I ask
for (a decision, an open door, a priority set). If there's nothing, write that nothing is blocked.
## Current priorities
One entry per project or topic in progress (### with its name): where it stands, what moved in the
period, what comes next and what my manager needs to know or decide. The most important first.
## Decisions
The ones we made in the period that my manager should know, with the why in one line.
## On my radar
What's important but not urgent: problems starting, projects coming, absences and holidays, changes
in the team. Mostly from my notes; don't make things up.
"""),
    # Will Larson's "5-15" weekly update: wider, for peers and the team.
    "5-15": ("my weekly update (a \"5-15\": 15 minutes to write, 5 to read)", "my peers and the team", """
## In short
Two or three sentences: what mattered in the period.
## What moved
Bullets grouped by topic or team (### only if it helps): what was done, delivered or unblocked.
Outcomes first, activity after.
## Decisions
The ones that matter to the reader, with the why in one line.
## Next steps
What comes next, with deadlines when there are some.
## Risks and where I need help
Only what's real; say what you ask of the reader.
## What I learned
One or two things useful to other teams, if the notes show them.
"""),
}


UPDATE_RULES = """
Leave out empty sections (except the blockers in the State of me). Cite a date in parentheses only
when it helps. This will be shared: include nothing personal or sensitive from 1:1s (health, personal
life, performance, reviews, someone's frustrations or conflicts), and don't criticize people by name,
unless my notes ask for it. Don't make anything up.
Reply with the text only, starting at the first section: no title, preamble or closing comments.
{notes_rule}{language}
NOTES FOR THE PERIOD:
"""


UPDATE_TOOLS = """
You have read access to company tools. Before writing, look for what {owner} did between
{start} and {end}:{jira}{slack}
Add it to the right sections, with links. If a search fails, don't mention it in the text.
"""


def week_bounds(today=None):
    today = today or dt.date.today()
    return today - dt.timedelta(days=today.weekday()), today


def update_context(start, end, notes=""):
    """The meetings, decisions and commitments of [start, end] (dates, inclusive)."""
    s, e = f"{start:%Y-%m-%d}", f"{end:%Y-%m-%d}"
    meetings = []
    for path in sorted(MEETINGS.glob("*.md")):
        text = path.read_text()
        day = str(frontmatter(text).get("date") or path.stem)[:10]
        if s <= day <= e:
            meetings.append(f"### Meeting {path.stem}\n" + text.partition(TRANSCRIPT)[0].strip())
    done, open_, made = [], [], []
    lines = COMMITMENTS.read_text().splitlines() if COMMITMENTS.exists() else []
    for line, details in commitment_blocks(lines):
        m = re.match(r"- \[([ xX])\] (.*)", line)
        if not m:
            continue
        stamp = next((d.strip()[len(DONE_MARK):][:10] for d in details if d.strip().startswith(DONE_MARK)), "")
        link = re.search(r"\[\[meetings/(\d{4}-\d{2}-\d{2})", line)
        made_in_period = bool(link and s <= link.group(1) <= e)
        item = "\n".join([line, *(d for d in details if not d.strip().startswith(DONE_MARK))])
        if m.group(1) != " ":
            if s <= stamp <= e:
                done.append(f"{item}  (done {stamp})")
            elif made_in_period and not stamp:
                done.append(f"{item}  (done, date unknown)")
        elif is_owner(re.match(r"\*\*([^*]+)\*\*", m.group(2)).group(1) if m.group(2).startswith("**") else ""):
            open_.append(item)
        elif made_in_period:
            made.append(item)
    decisions = []
    if DECISIONS.exists():
        for block in re.split(r"(?m)^## ", DECISIONS.read_text())[1:]:
            if s <= block[:10] <= e:
                decisions.append("## " + block.strip())
    parts = [f"## Meetings in the period ({len(meetings)})\n" + ("\n\n".join(meetings) or "(none)"),
             "## Decisions in the period\n" + ("\n\n".join(decisions) or "(none)"),
             "## Commitments done in the period\n" + ("\n".join(done) or "(none)"),
             "## Commitments made in the period, still open (other people's)\n" + ("\n".join(made) or "(none)"),
             f"## My open commitments ({OWNER or ME})\n" + ("\n".join(open_) or "(none)")]
    if notes.strip():
        parts.append("## My notes for this update\n" + notes.strip())
    return "\n\n".join(parts), {"reunioes": len(meetings), "decisoes": sum(b.count("\n- ") for b in decisions),
                                  "feitos": len(done), "abertos": len(open_)}


def weekly_update(start, end, audience="", notes="", fmt="state-of-me"):
    """Generate the update, save it in .ata/updates/<start>_<end>_<format>.md and return its id."""
    if end < start:
        sys.exit(tr("the end of the period is before its start"))
    if fmt not in UPDATE_FORMATS:
        sys.exit(tr("unknown format: {fmt} (state-of-me or 5-15)", fmt=fmt))
    owner = OWNER or "the user"
    context, counts = update_context(start, end, notes)
    if not (counts["reunioes"] or counts["feitos"] or notes.strip()):
        sys.exit(tr("no meetings or done commitments between {start} and {end}", start=start, end=end))
    what, default_audience, sections = UPDATE_FORMATS[fmt]
    audience = audience.strip() or default_audience
    prompt = UPDATE_INTRO.format(owner=owner, what=what, start=start, end=end, audience=audience,
                                 today=today_label()) + sections + UPDATE_RULES.format(
        notes_rule=f"{owner}'s notes at the end come first: what's in them goes in, even if the meetings don't show it.\n"
        if notes.strip() else "", language=OUTPUT_LANGUAGE)
    jira = (f"\n- Jira: tickets {owner} created, closed or commented on in the period, and the closed ones of "
            "the teams they are part of." if ATLASSIAN else "")
    slack = (f"\n- Slack: {owner}'s announcements, decisions and important requests in the period (no small talk)."
             if SLACK else "")
    if jira or slack:
        prompt = UPDATE_TOOLS.format(owner=owner, start=start, end=end, jira=jira, slack=slack) + "\n" + prompt
    text = ask_llm(prompt + context, "a atualização")
    if "\n## " in "\n" + text:  # whatever the model says before the first section isn't the update
        text = text[("\n" + text).index("\n## "):].strip()
    UPDATES.mkdir(parents=True, exist_ok=True)
    uid = f"{start:%Y-%m-%d}_{end:%Y-%m-%d}_{fmt}"
    (UPDATES / f"{uid}.md").write_text(
        f"---\nfrom: {start}\nto: {end}\nformat: {fmt}\naudience: {json.dumps(audience, ensure_ascii=False)}\n"
        f"generated: {dt.datetime.now():%Y-%m-%d %H:%M}\nnotes: {json.dumps(notes.strip(), ensure_ascii=False)}\n---\n\n{text}\n")
    return uid
