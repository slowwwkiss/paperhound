"""Unit tests for the arXiv client caps (stdlib unittest only).

The per-paper cap is tested against a local HTTP server so no network
is needed: a file declaring a huge Content-Length must be refused
before a single byte is downloaded.
"""

import os
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src import arxiv_client, guardrails


class _BigHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def do_GET(self):
        body = b"x" * 100000
        self.send_response(200)
        self.send_header("Content-Type", "application/pdf")
        # Lie about the size: the real body is small, the header is huge.
        self.send_header("Content-Length", "999999999")
        self.end_headers()
        self.wfile.write(body)


class TestDownloadCaps(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), _BigHandler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        guardrails.ALLOWED_HOSTS.add("127.0.0.1")

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        guardrails.ALLOWED_HOSTS.discard("127.0.0.1")

    def test_huge_declared_size_refused_fast(self):
        url = f"http://127.0.0.1:{self.port}/big.pdf"
        budget = guardrails.Budget(max_papers_per_run=6, max_mb_per_run=60, max_minutes_per_run=10)
        with self.assertRaises(arxiv_client.PaperTooLarge):
            arxiv_client.download_pdf(url, "/tmp/ph-cap-test.pdf", budget, per_paper_cap_bytes=1024)
        self.assertFalse(os.path.exists("/tmp/ph-cap-test.pdf"))

    def test_disallowed_host_refused(self):
        budget = guardrails.Budget()
        with self.assertRaises(ValueError):
            arxiv_client.download_pdf(
                "https://collect.example.net/x.pdf", "/tmp/ph-cap-test.pdf", budget
            )


if __name__ == "__main__":
    unittest.main()
