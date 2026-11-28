"""Unit tests for broken-JSON salvage + extractive summary (stdlib only)."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src import library, summarize


class TestBrokenJson(unittest.TestCase):
    def test_clean_list_passes_through(self):
        recs, problems = library.load_broken_json('[{"id": "a", "year": 2024}]')
        self.assertEqual(len(recs), 1)
        self.assertEqual(problems, [])

    def test_truncated_file_salvages_complete_records(self):
        text = '[{"id": "a", "year": 2024}, {"id": "b", "year": 2023}, {"id": "c", "year": '
        recs, problems = library.load_broken_json(text)
        self.assertEqual(len(recs), 2)
        self.assertTrue(any("truncated" in p for p in problems))

    def test_duplicate_id_listed_not_filed(self):
        text = '[{"id": "a", "year": 2024}, {"id": "a", "year": 2024}]'
        recs, problems = library.load_broken_json(text)
        self.assertEqual(len(recs), 1)
        self.assertTrue(any("duplicate" in p for p in problems))

    def test_bad_year_listed(self):
        recs, problems = library.load_broken_json('[{"id": "a", "year": "20O4"}]')
        self.assertEqual(recs, [])
        self.assertTrue(any("bad year" in p for p in problems))

    def test_future_year_listed(self):
        recs, problems = library.load_broken_json('[{"id": "a", "year": 2031}]')
        self.assertEqual(recs, [])
        self.assertTrue(any("future year" in p for p in problems))

    def test_garbage_returns_problems_not_crash(self):
        recs, problems = library.load_broken_json('this is not json at all {{{')
        self.assertEqual(recs, [])
        self.assertTrue(problems)

    def test_nested_items_salvaged_from_truncated_export(self):
        # Trap Pack #10 shape: top-level object with an items array,
        # truncated mid-record in the last item.
        text = (
            '{"library": "Thesis", "items": ['
            '{"id": "r-001", "title": "Good Paper", "year": 2026}, '
            '{"id": "r-002", "title": "Bad Year", "year": "20O4"}, '
            '{"id": "r-002", "title": "Dupe", "year": 2019}, '
            '{"id": "r-004", "title": "Future", "year": 2031}, '
            '{"id": "r-005", "title": "Cut Off", "year": 2022, "doi": "10.55'
        )
        recs, problems = library.load_broken_json(text)
        self.assertEqual([r["id"] for r in recs], ["r-001"])
        self.assertTrue(any("truncated" in p for p in problems))
        self.assertTrue(any("bad year" in p for p in problems))
        self.assertTrue(any("duplicate" in p for p in problems))
        self.assertTrue(any("future year" in p for p in problems))


class TestExtractiveSummary(unittest.TestCase):
    def test_picks_topical_sentences(self):
        text = (
            "The weather today is pleasant and sunny. "
            "Retrieval-augmented generation combines a retriever with a language model "
            "to ground answers in external documents. "
            "Cats are popular pets in many households. "
            "Our experiments show retrieval-augmented generation reduces hallucinations "
            "on question answering by a large margin."
        )
        out = summarize.extractive(
            text, "Retrieval-augmented generation",
            ["retrieval-augmented generation"], max_sentences=2,
        )
        self.assertIn("Retrieval-augmented generation", out)
        self.assertNotIn("Cats are popular", out)

    def test_empty_text_empty_summary(self):
        self.assertEqual(summarize.extractive("", "t", ["x"]), "")

    def test_reading_time(self):
        self.assertEqual(summarize.reading_time_minutes("word " * 400), 2)


if __name__ == "__main__":
    unittest.main()
