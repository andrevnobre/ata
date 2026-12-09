#!/usr/bin/env python3
"""A made-up second brain, to try the window without recording anything (and for the
screenshots in docs/). Everyone in it is fictional.

  python3 scripts/demo-brain.py /tmp/ata-demo
  ATA_BRAIN=/tmp/ata-demo ATA_OWNER="Alex Morgan" ata serve

It files the meetings through ata itself, as if they had been recorded and summarized,
so the files are exactly what ata writes. No LLM is called. The folder must not exist
yet (or be empty): this never writes into an existing second brain.
"""

import datetime as dt
import importlib.machinery
import importlib.util
import json
import os
import sys
from pathlib import Path

if len(sys.argv) != 2:
    sys.exit(__doc__)
TARGET = Path(sys.argv[1]).expanduser().resolve()
if TARGET.exists() and any(TARGET.iterdir()):
    sys.exit(f"{TARGET} isn't empty: pick a new folder")
os.environ.update({"ATA_BRAIN": str(TARGET), "ATA_OWNER": "Alex Morgan"})

BIN = Path(__file__).resolve().parent.parent / "bin"
sys.path.insert(0, str(BIN))
loader = importlib.machinery.SourceFileLoader("ata", str(BIN / "ata"))
ata = importlib.util.module_from_spec(importlib.util.spec_from_loader("ata", loader))
sys.modules["ata"] = ata
loader.exec_module(ata)

TODAY = dt.datetime.now().replace(second=0, microsecond=0)


def day(n, hour=10, minute=0):
    return (TODAY - dt.timedelta(days=n)).replace(hour=hour, minute=minute)


def due(n):
    return f"{(TODAY + dt.timedelta(days=n)):%Y-%m-%d}"


def transcript(lines):
    out, t = [], 3
    for who, text in lines:
        out.append(f"**[{t // 3600:02d}:{t // 60 % 60:02d}:{t % 60:02d}] {who}:** {text}")
        t += 9 + len(text) // 12
    return "\n\n".join(out)


def guest(name):
    return {"nome": name, "email": name.lower().replace(" ", ".") + "@lumen.example"}


MEETINGS = [
    dict(days=36, title="1:1 Tom", type="1:1", minutes=28, guests=["Tom Becker"],
         summary="Tom wants more ownership of the ledger service and is unsure how to get there. "
                 "Agreed he'll lead the next reconciliation improvement.",
         participants=["Tom Becker"],
         people=[("Tom Becker", ["Wants to own the ledger service", "Prefers async feedback in writing"])],
         actions=[("Tom Becker", "Write a one-pager on reconciliation retries", -20),
                  ("Me", "Introduce Tom to the ledger team's lead", -25)],
         lines=[("Me", "How are things going with the ledger work?"),
                ("Tom Becker", "Good, but I'd like to own something end to end, not just pick up tickets."),
                ("Me", "Reconciliation retries could be yours. Want to write a one-pager first?"),
                ("Tom Becker", "Yes, I can have it in a couple of weeks.")]),
    dict(days=14, hour=15, title="Incident review: delayed refunds", type="team", minutes=45,
         guests=["Priya Shah", "Diego Ramos", "Mei Chen"],
         summary="Refunds were delayed for 6 hours on Tuesday after a queue consumer stopped acking. "
                 "Root cause: a retry loop with no backoff. Alerts fired late because the dashboard "
                 "tracked throughput, not age of the oldest message.",
         participants=["Priya Shah", "Diego Ramos", "Mei Chen"],
         decisions=["Alert on the age of the oldest message in every payments queue",
                    "Retries get exponential backoff and a dead-letter queue"],
         people=[("Priya Shah", ["Led the incident and the write-up"]),
                 ("Diego Ramos", ["Found the retry loop"]),
                 ("Mei Chen", ["Will tell support what to say to affected merchants"])],
         actions=[("Diego Ramos", "Add backoff and a dead-letter queue to the refund consumer", -4),
                  ("Priya Shah", "Add queue-age alerts for all payments queues", 3),
                  ("Mei Chen", "Send the merchant FAQ to support", -10)],
         lines=[("Priya Shah", "Timeline first: the consumer stopped acking at 9:12, we noticed at 15:20."),
                ("Diego Ramos", "It was the retry loop. No backoff, so it hammered the same message."),
                ("Me", "Why did the alert take six hours?"),
                ("Priya Shah", "We alert on throughput. Throughput looked fine; the oldest message was hours old."),
                ("Mei Chen", "Support needs something to tell merchants today.")]),
    dict(days=9, title="Payments weekly sync", type="team", minutes=32,
         guests=["Priya Shah", "Diego Ramos", "Tom Becker", "Mei Chen"],
         summary="Checkout v2 is on track for the beta. The fraud vendor evaluation is behind; "
                 "Mei will narrow it to two vendors.",
         participants=["Priya Shah", "Diego Ramos", "Tom Becker", "Mei Chen"],
         decisions=["Checkout v2 beta starts with 5% of merchants"],
         people=[("Mei Chen", ["Narrowing the fraud vendors to two"]), ("Priya Shah", ["Beta flag ready for checkout v2"]),
                 ("Tom Becker", ["Picking up the ledger reconciliation work"])],
         actions=[("Mei Chen", "Shortlist two fraud scoring vendors", -2)],
         lines=[("Me", "Quick round: checkout first."),
                ("Priya Shah", "On track. Beta flag is ready, we start with 5%."),
                ("Mei Chen", "Fraud vendors are behind, I'll get it down to two this week.")]),
    dict(days=8, hour=14, title="Checkout redesign review", type="other", minutes=40,
         guests=["Samantha Lee", "Mei Chen"],
         summary="Samantha walked through the new checkout flow. The one-page layout tested well; "
                 "saved cards need a clearer default.",
         participants=["Samantha Lee", "Mei Chen"],
         decisions=["Ship the one-page checkout layout"],
         people=[("Samantha Lee", ["Ran five usability sessions for the new checkout"])],
         actions=[("Samantha Lee", "Make the default saved card obvious", 5)],
         lines=[("Samantha Lee", "Five sessions, four people finished without help."),
                ("Mei Chen", "What tripped up the fifth?"),
                ("Samantha Lee", "Which saved card would be charged. We need a clearer default.")]),
    dict(days=6, title="1:1 Diego", type="1:1", minutes=30, guests=["Diego Ramos"],
         summary="Diego is close to burnt out after the incident week and asked to skip on-call next "
                 "rotation. He'd like to present the retry fix at the engineering all-hands.",
         participants=["Diego Ramos"],
         people=[("Diego Ramos", ["Tired after the incident week; skipping the next on-call",
                                  "Wants to present the retry fix at the all-hands"])],
         actions=[("Me", "Swap Diego out of next week's on-call", 1),
                  ("Me", "Get Diego a slot at the engineering all-hands", 10)],
         lines=[("Me", "How are you after last week?"),
                ("Diego Ramos", "Honestly, tired. Could someone take my next on-call?"),
                ("Me", "Yes, I'll swap you out. Anything you'd like to do with what you learned?"),
                ("Diego Ramos", "I'd like to present the retry fix at the all-hands.")]),
    dict(days=3, hour=16, title="Vendor call: fraud scoring", type="client", minutes=35,
         guests=["Mei Chen"],
         summary="First call with a fraud scoring vendor. Their model covers card-not-present fraud well; "
                 "pricing is per transaction with a monthly minimum. Jordan from finance should see the pricing.",
         participants=["Mei Chen", "Speaker 2"],
         people=[("Mei Chen", ["Leads the vendor evaluation"]), ("Jordan", ["Needs to review vendor pricing"])],
         actions=[("Mei Chen", "Send the pricing sheet to Jordan in finance", 2)],
         voices={"Speaker 2": {"source": "unknown"}},
         lines=[("Speaker 2", "Our model is trained on card-not-present transactions, mostly e-commerce."),
                ("Mei Chen", "How is it priced?"),
                ("Speaker 2", "Per transaction, with a monthly minimum. I'll send the sheet."),
                ("Me", "Jordan in finance will want to see that.")]),
    dict(days=2, hour=11, title="1:1 Priya", type="1:1", minutes=31, guests=["Priya Shah"],
         summary="Priya wants to move toward staff engineer. Talked about what that looks like here: "
                 "leading the queue reliability work across teams. She'll draft the proposal.",
         participants=["Priya Shah"],
         people=[("Priya Shah", ["Wants to grow toward staff engineer",
                                 "Will lead queue reliability across teams"])],
         actions=[("Priya Shah", "Draft the queue reliability proposal", 7),
                  ("Me", "Share the staff engineer expectations doc with Priya", -1)],
         lines=[("Priya Shah", "I've been thinking about the staff path."),
                ("Me", "The incident follow-up could be it: queue reliability across all teams."),
                ("Priya Shah", "I like that. I'll draft a proposal."),
                ("Me", "And I'll send you the expectations doc.")]),
    dict(days=1, hour=9, minute=30, title="Payments weekly sync", type="team", minutes=29,
         guests=["Priya Shah", "Diego Ramos", "Tom Becker", "Mei Chen", "Sam"],
         summary="Checkout v2 beta is live for 5% of merchants with no errors so far. Backoff for the "
                 "refund consumer is in review. Sam joined to talk about the saved-card default.",
         participants=["Priya Shah", "Diego Ramos", "Tom Becker", "Mei Chen", "Sam"],
         decisions=["Checkout v2 goes to 25% of merchants next Monday if errors stay flat"],
         people=[("Diego Ramos", ["Backoff change is in review"]), ("Priya Shah", ["Checkout v2 beta live with errors flat"]),
                 ("Mei Chen", ["Two fraud vendors left on the shortlist"]),
                 ("Sam", ["Proposed a badge on the default card"])],
         actions=[("Tom Becker", "Review Diego's backoff change", 1),
                  ("Priya Shah", "Prepare the 25% rollout checklist", 4)],
         lines=[("Priya Shah", "Beta is live, 5% of merchants, error rate flat."),
                ("Diego Ramos", "Backoff is in review, Tom has it."),
                ("Sam", "For saved cards, a small 'default' badge tested best."),
                ("Me", "If errors stay flat, 25% next Monday.")]),
]

ROLES = {"Priya Shah": "Senior Engineer", "Diego Ramos": "Engineer", "Tom Becker": "Engineer",
         "Mei Chen": "Product Manager", "Samantha Lee": "Product Designer"}


def main():
    TARGET.mkdir(parents=True, exist_ok=True)
    ata.ensure_brain(backup=False)
    ata.MEETINGS.mkdir(parents=True, exist_ok=True)
    for m in MEETINGS:
        when = day(m["days"], m.get("hour", 10), m.get("minute", 0))
        stem = f"{when:%Y-%m-%d-%H%M}-{ata.slugify(m['title'])}"
        summary = {
            "language": "en", "title": m["title"], "type": m["type"], "summary": m["summary"],
            "decisions": m.get("decisions", []), "topics": [], "tags": [], "participants": m["participants"],
            "people": [{"name": n, "notes": notes} for n, notes in m.get("people", [])],
            "actions": [{"who": w, "what": what, "due": due(d)} for w, what, d in m.get("actions", [])],
        }
        guests = [guest(g) if " " in g else {"nome": g, "email": ""} for g in m["guests"]]
        ata.file_note(when, m["minutes"], summary, transcript(m["lines"]), None, stem, f"audio/{stem}.m4a", guests)
        if m.get("voices"):
            ata.save_json(ata.SPEAKERS / f"{stem}.json", m["voices"])

    # what you'd have done by hand: roles, a note, ticked commitments, a team
    for p in ata.people():
        text = p["path"].read_text()
        if p["nome"] in ROLES:
            text = ata.put_frontmatter(text, "role", json.dumps(ROLES[p["nome"]]))
        if p["nome"] == "Priya Shah":
            comment = "Ask. -->\n"  # the end of the placeholder under ## Notes
            text = text.replace(comment, comment + "\nGreat at incident leadership. "
                                "Next step: influence beyond the team.\n", 1)
        p["path"].write_text(text)
    lines = ata.COMMITMENTS.read_text().splitlines()
    out = []
    for line in lines:
        if line.startswith("- [ ] ") and any(k in line for k in ("merchant FAQ", "Shortlist two", "Add backoff")):
            line = "- [x] " + line[6:]
            out += [line, f"  {ata.DONE_MARK}{day(1):%Y-%m-%d}"]
            continue
        out.append(line)
    ata.COMMITMENTS.write_text("\n".join(out) + "\n")
    team = ata.TEAM_TEMPLATE.format(name='"Payments"', title="Payments")
    team = team.replace("members: []", 'members: ["Priya Shah", "Diego Ramos", "Tom Becker", "Mei Chen"]')
    team = team.replace("jira: []", 'jira: ["PAY"]').replace("slack: []", 'slack: ["#payments-eng"]')
    team = team.replace("<!-- Mission", "Money in, money out: checkout, refunds and payouts for every merchant.\n\n<!-- Mission")
    ata.TEAMS.mkdir(parents=True, exist_ok=True)
    (ata.TEAMS / "payments.md").write_text(team)
    print(f"✓ demo second brain in {TARGET}")
    print(f'  ATA_BRAIN={TARGET} ATA_OWNER="Alex Morgan" ata serve')


main()
