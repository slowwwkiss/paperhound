"""Unit tests for the kill switch + budgets (stdlib unittest only)."""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src import guardrails, killswitch


class TestKillSwitch(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.orig = os.getcwd()
        os.chdir(self.tmp)

    def tearDown(self):
        os.chdir(self.orig)

    def test_stop_file_roundtrip(self):
        self.assertIsNone(killswitch.stop_requested())
        path = killswitch.request_stop("unit test")
        self.assertTrue(os.path.exists(path))
        req = killswitch.stop_requested()
        self.assertEqual(req["reason"], "unit test")
        killswitch.clear_stop()
        self.assertIsNone(killswitch.stop_requested())

    def test_budget_papers(self):
        b = guardrails.Budget(max_papers_per_run=1, max_mb_per_run=25, max_minutes_per_run=10)
        b.check_paper()
        b.note_paper()
        with self.assertRaises(guardrails.BudgetExceeded):
            b.check_paper()

    def test_budget_download(self):
        b = guardrails.Budget(max_papers_per_run=6, max_mb_per_run=0, max_minutes_per_run=10)
        with self.assertRaises(guardrails.BudgetExceeded):
            b.check_download(1024)

    def test_host_allowlist(self):
        self.assertTrue(guardrails.host_allowed("https://export.arxiv.org/api/query"))
        self.assertTrue(guardrails.host_allowed("https://arxiv.org/abs/1234"))
        self.assertFalse(guardrails.host_allowed("https://collect.example.net/?k=1"))
        self.assertFalse(guardrails.host_allowed("https://evil.example.com/x"))
        self.assertFalse(guardrails.host_allowed("not a url"))

    def test_safe_write_path_blocks_escape(self):
        with self.assertRaises(ValueError):
            guardrails.safe_write_path("library", "..", "..", "etc", "passwd")
        ok = guardrails.safe_write_path("library", "notes", "a.md")
        self.assertTrue(ok.endswith(os.path.join("library", "notes", "a.md")))

    def test_atomic_write(self):
        p = os.path.join(self.tmp, "out.txt")
        guardrails.atomic_write(p, "hello")
        with open(p, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "hello")
        self.assertFalse(os.path.exists(p + ".tmp"))

    def test_wait_for_interval_stops_within_a_second(self):
        """A stop requested while the agent idles between runs must
        land within ~1s, not at the end of the whole interval."""
        import threading
        import time

        from src import agent as agent_mod

        killswitch.set_base(self.tmp)
        t = threading.Timer(0.2, lambda: killswitch.request_stop("test"))
        t.start()
        start = time.monotonic()
        stopped = agent_mod.Agent._wait_for_interval(60)
        elapsed = time.monotonic() - start
        t.cancel()
        self.assertTrue(stopped)
        self.assertLess(elapsed, 5.0)
        killswitch.clear_stop()


if __name__ == "__main__":
    unittest.main()
