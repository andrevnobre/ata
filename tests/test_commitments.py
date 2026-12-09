"""commitments.md as the window edits it: list, tick, edit, postpone, delete, add."""

import datetime as dt

from helpers import BrainTest, ata, ata_server, summary

STEM = "2026-12-01-1000-sync"
S = ata_server


class Commitments(BrainTest):
    def setUp(self):
        super().setUp()
        self.file(STEM, summary(participants=["Pedro"], actions=[
            {"who": "Pedro", "what": "Send the spec", "due": "2026-12-05"},
            {"who": "Me", "what": "Book the kickoff"}]))

    def item(self, what):
        return next(c for c in S.commitments() if c["what"] == what)

    def test_list(self):
        c = self.item("Send the spec")
        self.assertEqual((c["who"], c["due"], c["stem"], c["done"]), ("Pedro", "2026-12-05", STEM, False))
        self.assertEqual(c["slug"], "pedro")
        self.assertTrue(c["overdue"] or dt.date.today() <= dt.date(2026, 12, 5))
        self.assertEqual(self.item("Book the kickoff")["who"], "Ana Lima")

    def test_toggle(self):
        S.toggle_commitment(self.item("Send the spec")["id"])
        c = self.item("Send the spec")
        self.assertTrue(c["done"])
        self.assertEqual(c["feito"], f"{dt.date.today():%Y-%m-%d}")
        S.toggle_commitment(c["id"])
        c = self.item("Send the spec")
        self.assertFalse(c["done"])
        self.assertIsNone(c["feito"])

    def test_edit_keeps_tick_link_and_calendar(self):
        cid = self.item("Send the spec")["id"]
        S.mark_calendar(cid, "Fri 5 Dec 10:00")
        cid = S.toggle_commitment(cid)
        S.edit_commitment(cid, "Pedro", "Send the  final\nspec", "2026-12-09", "API part\n\nand the UI")
        c = self.item("Send the final spec")
        self.assertEqual((c["done"], c["due"], c["stem"]), (True, "2026-12-09", STEM))
        self.assertEqual(c["details"], "API part\nand the UI")
        self.assertEqual(c["calendar"], "Fri 5 Dec 10:00")
        self.assertIsNotNone(c["feito"])

    def test_edit_validates(self):
        cid = self.item("Send the spec")["id"]
        with self.assertRaises(ValueError):
            S.edit_commitment(cid, "", "x", "", "")
        with self.assertRaises(ValueError):
            S.edit_commitment(cid, "Pedro", "x", "5/12", "")
        with self.assertRaises(KeyError):
            S.edit_commitment("nope", "Pedro", "x", "", "")

    def test_postpone(self):
        S.postpone(self.item("Book the kickoff")["id"], days=7)
        self.assertEqual(self.item("Book the kickoff")["due"], f"{dt.date.today() + dt.timedelta(days=7):%Y-%m-%d}")

    def test_delete_and_add(self):
        S.delete_commitment(self.item("Send the spec")["id"])
        self.assertEqual([c["what"] for c in S.commitments()], ["Book the kickoff"])
        S.add_commitment("Inês", "Review the  draft", "2026-12-20", "with the numbers")
        c = self.item("Review the draft")
        self.assertEqual((c["who"], c["due"], c["details"], c["stem"]), ("Inês", "2026-12-20", "with the numbers", None))

    def test_hand_written_lines_survive(self):
        text = self.read("commitments.md") + "\nSome note I wrote.\n- a plain bullet\n"
        self.write("commitments.md", text)
        S.toggle_commitment(self.item("Send the spec")["id"])
        after = self.read("commitments.md")
        self.assertIn("Some note I wrote.", after)
        self.assertIn("- a plain bullet", after)
        self.assertIn(ata.COMMITMENTS_HEADER.splitlines()[0], after)
