"""Filing a meeting into people, commitments and decisions; filing it again; deleting it."""

import datetime as dt
import unittest

from helpers import BRAIN, BrainTest, ata, summary

STEM = "2026-12-01-1000-weekly-sync"


class FileMeeting(BrainTest):
    def filed(self, **fields):
        base = dict(participants=["Pedro Alves"], people=[{"name": "Pedro Alves", "notes": ["Worried about March"]}],
                    actions=[{"who": "Pedro Alves", "what": "Send the billing spec", "due": "2026-12-05"},
                             {"who": "Me", "what": "Book the design kickoff"}],
                    decisions=["Ship billing in March"])
        base.update(fields)
        return self.file(STEM, summary(**base))

    def test_people_commitments_decisions(self):
        title, path = self.filed()
        self.assertEqual(path, ata.MEETINGS / f"{STEM}.md")
        page = self.read("people/pedro-alves.md")
        self.assertIn(f"### 2026-12-01 · [[meetings/{STEM}|{title}]]", page)
        self.assertIn("- Worried about March", page)
        self.assertEqual(ata.frontmatter(page)["last_meeting"], "2026-12-01")
        c = self.read("commitments.md")
        self.assertIn(f"- [ ] **Pedro Alves**: Send the billing spec · due 2026-12-05 · [[meetings/{STEM}|2026-12-01]]", c)
        self.assertIn("- [ ] **Ana Lima**: Book the design kickoff", c, "the owner is named, not 'Me'")
        self.assertIn("- Ship billing in March", self.read("decisions.md"))

    def test_owner_and_speakers_get_no_page(self):
        self.filed(participants=["Ana Lima", "Speaker 2", "Others", "Pedro Alves"])
        self.assertEqual(sorted(p.name for p in ata.PEOPLE.glob("*.md")), ["pedro-alves.md"])

    def test_only_mentioned_waits(self):
        self.filed(people=[{"name": "Pedro Alves", "notes": []}, {"name": "Wagner", "notes": ["Is leaving"]}])
        self.assertFalse((ata.PEOPLE / "wagner.md").exists())
        mentions = ata.load_json(ata.MENTIONS, {})
        self.assertEqual(mentions["Wagner"][0]["notes"], ["Is leaving"])
        ata.follow_mention("Wagner")
        self.assertIn("- Is leaving", self.read("people/wagner.md"))
        self.assertEqual(ata.load_json(ata.MENTIONS, {}), {})

    def test_refiling_replaces_instead_of_duplicating(self):
        self.filed()
        self.filed(people=[{"name": "Pedro Alves", "notes": ["Less worried now"]}],
                   actions=[{"who": "Pedro Alves", "what": "Send the spec for billing", "due": "2026-12-05"}],
                   decisions=["Ship billing in April"])
        page = self.read("people/pedro-alves.md")
        self.assertEqual(page.count(f"[[meetings/{STEM}|"), 1)
        self.assertIn("Less worried now", page)
        self.assertNotIn("Worried about March", page)
        c = self.read("commitments.md")
        self.assertEqual(c.count("billing spec") + c.count("spec for billing"), 1, "a rephrasing isn't added again")
        self.assertNotIn("Book the design kickoff", c, "untouched items the new summary dropped go")
        d = self.read("decisions.md")
        self.assertIn("April", d)
        self.assertNotIn("March", d)

    def test_refiling_keeps_what_the_user_touched(self):
        self.filed()
        c = self.read("commitments.md")
        c = c.replace("- [ ] **Ana Lima**: Book the design kickoff", "- [x] **Ana Lima**: Book the design kickoff")
        c = c.replace("Send the billing spec · due 2026-12-05 · [[meetings/" + STEM + "|2026-12-01]]",
                      "Send the billing spec · due 2026-12-05 · [[meetings/" + STEM + "|2026-12-01]]\n  with the API part")
        self.write("commitments.md", c)
        self.filed(actions=[])
        c = self.read("commitments.md")
        self.assertIn("- [x] **Ana Lima**: Book the design kickoff", c)
        self.assertIn("Send the billing spec", c)
        self.assertIn("  with the API part", c)

    def test_free_notes_are_never_touched(self):
        self.filed()
        page = self.read("people/pedro-alves.md").replace(ata.NOTES + "\n", ata.NOTES + "\n\nLikes written feedback.\n")
        self.write("people/pedro-alves.md", page)
        self.filed(people=[{"name": "Pedro Alves", "notes": ["Other"]}])
        self.assertIn("Likes written feedback.", self.read("people/pedro-alves.md"))

    def test_teams_linked_by_hand_survive_refiling(self):
        self.filed()
        path = ata.MEETINGS / f"{STEM}.md"
        path.write_text(path.read_text().replace("\n---\n", '\nteams: ["billing"]\n---\n', 1))
        self.filed()
        self.assertEqual(ata.frontmatter(path.read_text())["teams"], ["billing"])

    def test_invitees_name_the_page(self):
        guests = [{"nome": "Inês Souza", "email": "ines@example.com"}]
        self.file(STEM, summary(participants=["Inês"]), guests=guests)
        page = self.read("people/ines-souza.md")
        fm = ata.frontmatter(page)
        self.assertEqual((fm["name"], fm["email"]), ("Inês Souza", "ines@example.com"))
        self.assertIn("Inês", fm["aliases"])
        # a later meeting without invitees still finds her by the short name
        self.file("2026-12-08-1000-sync", summary(participants=["Inês"]), when=dt.datetime(2026, 12, 8, 10))
        self.assertEqual([p.name for p in ata.PEOPLE.glob("*.md")], ["ines-souza.md"])


class DeleteMeeting(BrainTest):
    def test_delete(self):
        s = summary(participants=["Pedro"], actions=[{"who": "Pedro", "what": "Open item"},
                                                     {"who": "Pedro", "what": "Ticked item"}],
                    decisions=["Something"])
        _, path = self.file(STEM, s)
        self.write("commitments.md", self.read("commitments.md").replace("- [ ] **Pedro**: Ticked", "- [x] **Pedro**: Ticked"))
        trash = ata.delete_meeting(path)
        self.assertFalse(path.exists())
        self.assertTrue((trash / path.name).exists())
        self.assertNotIn(STEM, self.read("people/pedro.md"))
        self.assertNotIn(STEM, self.read("decisions.md"))
        c = self.read("commitments.md")
        self.assertNotIn("Open item", c)
        self.assertIn("- [x] **Pedro**: Ticked item", c, "what you ticked stays, without the link")
        self.assertNotIn("[[meetings/", c)

    def test_refuses_files_outside_meetings(self):
        other = self.write("people/x.md", "x")
        with self.assertRaises(SystemExit):
            ata.delete_meeting(other)
        self.assertTrue(other.exists())


class Export(BrainTest):
    def test_zip_has_everything(self):
        import zipfile
        self.file(STEM, summary(participants=["Pedro"]))
        (ata.AUDIO).mkdir(parents=True, exist_ok=True)
        (ata.AUDIO / f"{STEM}.m4a").write_bytes(b"audio")
        out = ata.export_brain(BRAIN.parent / "exports", quiet=True)
        names = zipfile.ZipFile(out).namelist()
        for rel in (f"meetings/{STEM}.md", "people/pedro.md", "commitments.md", f"meetings/audio/{STEM}.m4a"):
            self.assertTrue(any(n.endswith(rel) for n in names), rel)
        out = ata.export_brain(BRAIN.parent / "exports", audio=False, quiet=True)
        self.assertFalse(any(n.endswith(".m4a") for n in zipfile.ZipFile(out).namelist()))


if __name__ == "__main__":
    unittest.main()
