"""The small parsers and writers every file goes through."""

import unittest

from helpers import WHEN, ata, summary


class Slugs(unittest.TestCase):
    def test_accents_and_punctuation(self):
        self.assertEqual(ata.slugify("Inês Souza"), "ines-souza")
        self.assertEqual(ata.slugify("1:1 — João/Maria"), "1-1-joao-maria")
        self.assertEqual(ata.slugify("!!!"), "meeting")

    def test_length(self):
        self.assertLessEqual(len(ata.slugify("a" * 200)), 60)


class Frontmatter(unittest.TestCase):
    TEXT = '---\nname: "Inês"\naliases: ["Inês S.", "Nes"]\nrole: Engineer\n---\n\n# Inês\n'

    def test_read(self):
        fm = ata.frontmatter(self.TEXT)
        self.assertEqual(fm["name"], "Inês")
        self.assertEqual(fm["aliases"], ["Inês S.", "Nes"])
        self.assertEqual(fm["role"], "Engineer")

    def test_no_frontmatter(self):
        self.assertEqual(ata.frontmatter("# Just a page\n"), {})

    def test_broken_json_value_kept_as_text(self):
        self.assertEqual(ata.frontmatter('---\naliases: [oops\n---\n')["aliases"], "[oops")

    def test_put_replaces_or_adds(self):
        text = ata.put_frontmatter(self.TEXT, "role", '"Lead"')
        self.assertEqual(ata.frontmatter(text)["role"], "Lead")
        text = ata.put_frontmatter(text, "email", '"ines@example.com"')
        self.assertEqual(ata.frontmatter(text)["email"], "ines@example.com")
        self.assertTrue(text.endswith("# Inês\n"), "the body is untouched")


class Sections(unittest.TestCase):
    def block(self, stem):
        return f"### {stem[:10]} · [[meetings/{stem}|x]]\n\n- note {stem}\n"

    def test_newest_first_and_replace(self):
        text = "intro\n"
        for stem in ("2026-12-01-a", "2026-12-03-c", "2026-12-02-b"):
            text = ata.upsert_section(text, "### ", stem, self.block(stem))
        order = [l for l in text.splitlines() if l.startswith("### ")]
        self.assertEqual([l[4:14] for l in order], ["2026-12-03", "2026-12-02", "2026-12-01"])
        text = ata.upsert_section(text, "### ", "2026-12-02-b", "### 2026-12-02 · [[meetings/2026-12-02-b|x]]\n\n- new\n")
        self.assertEqual(text.count("[[meetings/2026-12-02-b|"), 1)
        self.assertIn("- new", text)
        self.assertNotIn("note 2026-12-02-b", text)

    def test_remove(self):
        text = ata.upsert_section("intro\n", "### ", "2026-12-01-a", self.block("2026-12-01-a"))
        self.assertEqual(ata.upsert_section(text, "### ", "2026-12-01-a", None), "intro\n")


class Names(unittest.TestCase):
    def test_short_form(self):
        self.assertTrue(ata.is_short_form("Inês", "Inês Souza"))
        self.assertTrue(ata.is_short_form("Inês S.", "Inês Souza"))
        self.assertTrue(ata.is_short_form("Inês Souza", "Inês de Souza Lima"))
        self.assertFalse(ata.is_short_form("Inês Lima", "Inês Souza"))
        self.assertFalse(ata.is_short_form("Inês Souza", "Inês Souza"))

    def test_nickname(self):
        self.assertTrue(ata.nickname_of("Nico", "Nicolas"))
        self.assertFalse(ata.nickname_of("N", "Nicolas"))
        self.assertFalse(ata.nickname_of("Nicolas", "Nicolas"))

    def test_owner(self):
        self.assertTrue(ata.is_owner("Me"))
        self.assertTrue(ata.is_owner("Ana Lima"))
        self.assertTrue(ata.is_owner("ana"))
        self.assertFalse(ata.is_owner("Anabela"))

    def test_guests(self):
        guest = ata.parse_guest("Inês Souza <INES@example.com>")
        self.assertEqual(guest, {"nome": "Inês Souza", "email": "ines@example.com"})
        self.assertEqual(ata.guest_for("Inês", [guest, {"nome": "Pedro", "email": ""}]), guest)
        twins = [guest, {"nome": "Inês Lima", "email": ""}]
        self.assertIsNone(ata.guest_for("Inês", twins), "ambiguous: no guess")


class Note(unittest.TestCase):
    def test_build(self):
        s = summary(title="Planning", language="pt", decisions=["Ship in March"],
                    actions=[{"who": "Pedro", "what": "Send the spec", "due": "2026-12-05"}],
                    participants=["Pedro"])
        title, text = ata.build_note(WHEN, 42, s, "**[00:00:01] Me:** Olá.", None, "audio/x.m4a",
                                     [{"nome": "Pedro Alves", "email": "pedro@example.com"}])
        fm = ata.frontmatter(text)
        self.assertEqual(title, "Planning")
        self.assertEqual((fm["date"], fm["duration_min"], fm["type"], fm["language"]),
                         ("2026-12-01 10:00", "42", "team", "pt"))
        self.assertEqual(fm["invitees"], ["Pedro Alves <pedro@example.com>"])
        for heading in (ata.SECTIONS["summary"], ata.SECTIONS["decisions"], ata.SECTIONS["actions"], ata.TRANSCRIPT):
            self.assertIn(heading + "\n", text)
        self.assertIn("- **Pedro**: Send the spec (due 2026-12-05)", text)

    def test_unknown_type_and_bad_language(self):
        _, text = ata.build_note(WHEN, 1, summary(type="party", language="Portuguese"), "", None, "a.m4a")
        fm = ata.frontmatter(text)
        self.assertEqual(fm["type"], "other")
        self.assertNotIn("language", fm)
        self.assertIn(ata.NO_SPEECH, text)


if __name__ == "__main__":
    unittest.main()
