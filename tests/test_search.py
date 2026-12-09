"""What Ask sends to an API model: the notes that matter, within the budget."""

import datetime as dt

from helpers import BrainTest, ata, summary
import ata_search


class Search(BrainTest):
    def setUp(self):
        super().setUp()
        self.file("2026-12-01-1000-billing", summary(title="Billing review", summary="The invoice migration slipped.",
                                                     participants=["Pedro"],
                                                     actions=[{"who": "Pedro", "what": "Fix invoices"}]))
        self.file("2026-12-02-1000-hiring", summary(title="Hiring", summary="Two candidates for the designer role.",
                                                    participants=["Inês"]),
                  when=dt.datetime(2026, 12, 2, 10))

    def test_finds_the_relevant_meeting(self):
        text = ata_search.context(ata, "what happened with the invoice migration?")
        self.assertLess(text.index("billing"), text.index("hiring") if "hiring" in text else len(text))

    def test_person_page_and_open_commitments(self):
        text = ata_search.context(ata, "how is Pedro doing?")
        self.assertIn('<note source="people/pedro.md">', text)
        self.assertIn("Fix invoices", text)

    def test_budget(self):
        self.assertLessEqual(len(ata_search.context(ata, "invoice", budget=600)), 600)

    def test_chunks(self):
        parts = ata_search.chunks("word " * 2000, size=500)
        self.assertGreater(len(parts), 1)
        self.assertTrue(all(len(p) <= 600 for p in parts))
