"""Two pages for one person: noticing it, and folding one into the other."""

import datetime as dt

from helpers import BrainTest, ata, summary


class SamePerson(BrainTest):
    def page(self, name, **fm):
        p = ata.new_person_page(name, dt.datetime(2026, 12, 1))
        text = p["path"].read_text()
        for k, v in fm.items():
            text = ata.put_frontmatter(text, k, v)
        p["path"].write_text(text)
        return p

    def suggestions(self):
        return {p["nome"]: [(q["nome"], why) for q, why in cands] for p, cands in ata.duplicate_suggestions()}

    def test_suggestions(self):
        self.page("Inês")
        self.page("Inês Souza")
        self.page("Nico")
        self.page("Nicolas Ferreira")
        self.page("Ana Lima")  # the owner is never a candidate
        s = self.suggestions()
        self.assertEqual(s["Inês"], [("Inês Souza", "short name")])
        self.assertEqual(s["Nico"], [("Nicolas Ferreira", "nickname?")])
        self.assertNotIn("Inês Souza", s, "only the shorter page asks")
        self.assertNotIn("Ana Lima", s)

    def test_same_email(self):
        self.page("Pedro", email='"p@example.com"')
        self.page("Pedro Alves", email='"p@example.com"')
        self.assertEqual(self.suggestions(), {"Pedro": [("Pedro Alves", "same email")]})

    def test_distinct_is_remembered(self):
        a, b = self.page("Inês"), self.page("Inês Souza")
        ata.mark_distinct(a["path"].stem, b["path"].stem)
        self.assertEqual(self.suggestions(), {})

    def test_merge(self):
        stem_a, stem_b = "2026-12-01-1000-a", "2026-12-02-1000-b"
        self.file(stem_a, summary(participants=["Inês"], people=[{"name": "Inês", "notes": ["Wants to lead"]}],
                                  actions=[{"who": "Inês", "what": "Write the RFC"}]))
        self.file(stem_b, summary(participants=["Inês Souza"], people=[{"name": "Inês Souza", "notes": ["Tired"]}]),
                  when=dt.datetime(2026, 12, 2, 10))
        known = ata.people()
        src, dst = ata.find_person("Inês", known), ata.find_person("Inês Souza", known)
        self.write("people/ines.md", self.read("people/ines.md").replace(ata.NOTES + "\n", ata.NOTES + "\n\nLikes Go.\n"))
        team = self.write("teams/core.md", ata.TEAM_TEMPLATE.format(name='"Core"', title="Core")
                          .replace("members: []", 'members: ["Inês", "Pedro"]'))
        ata.save_json(ata.VOICES, {"Inês": {"vector": [1.0, 0.0], "samples": 1},
                                   "Inês Souza": {"vector": [0.0, 1.0], "samples": 1}})

        self.assertEqual(ata.merge_people(src, dst), "Inês Souza")

        self.assertFalse(src["path"].exists())
        self.assertTrue((ata.LIXO_PESSOAS / "ines.md").exists(), "the old page goes to the trash")
        page = self.read("people/ines-souza.md")
        self.assertIn(f"[[meetings/{stem_a}|", page)
        self.assertIn(f"[[meetings/{stem_b}|", page)
        self.assertLess(page.index(stem_b), page.index(stem_a), "newest first")
        self.assertIn("Likes Go.", page)
        self.assertIn("Inês", ata.frontmatter(page)["aliases"])
        self.assertEqual(ata.frontmatter(page)["last_meeting"], "2026-12-02")
        self.assertIn("**Inês Souza**: Write the RFC", self.read("commitments.md"))
        self.assertEqual(ata.frontmatter(team.read_text())["members"], ["Inês Souza", "Pedro"])
        voices = ata.load_json(ata.VOICES, {})
        self.assertEqual(list(voices), ["Inês Souza"])
        self.assertEqual(voices["Inês Souza"]["samples"], 2)

    def test_merge_same_meeting_on_both_pages(self):
        stem = "2026-12-01-1000-a"
        self.file(stem, summary(participants=["Inês", "Inês Souza"],
                                people=[{"name": "Inês", "notes": ["One"]}, {"name": "Inês Souza", "notes": ["Two"]}]))
        known = ata.people()
        ata.merge_people(ata.find_person("Inês", known), ata.find_person("Inês Souza", known))
        page = self.read("people/ines-souza.md")
        self.assertEqual(page.count(f"[[meetings/{stem}|"), 1)
        self.assertIn("- One", page)
        self.assertIn("- Two", page)

    def test_merge_into_itself(self):
        p = self.page("Inês")
        with self.assertRaises(ValueError):
            ata.merge_people(p, p)

    def test_archive_stops_the_name(self):
        p = self.page("Wagner")
        ata.archive_person(p)
        self.assertFalse(p["path"].exists())
        self.file("2026-12-03-1000-x", summary(people=[{"name": "Wagner", "notes": ["Left"]}]))
        self.assertEqual(ata.load_json(ata.MENTIONS, {}), {}, "an archived name isn't collected again")
