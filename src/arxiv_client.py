"""arXiv client: fetch + download, stdlib only, no API key.

arXiv's API is public and free. Queries go to export.arxiv.org only
(see guardrails.ALLOWED_HOSTS). Every network call has a timeout and a
small retry budget; a failed call is logged and retried, never fatal
to the whole run.
"""

from __future__ import annotations

import os
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

from . import guardrails, killswitch

API_BASE = "https://export.arxiv.org/api/query"
NS = {"atom": "http://www.w3.org/2005/Atom"}
TIMEOUT_S = 20
MAX_RETRIES = 2


class PaperTooLarge(Exception):
    """The PDF exceeds the per-paper cap. The agent falls back to the
    abstract instead of burning the whole run budget on one file."""


def _get(url: str) -> bytes:
    if not guardrails.host_allowed(url):
        raise ValueError(f"host not on allowlist, refused: {url}")
    last_err: Exception | None = None
    for attempt in range(MAX_RETRIES + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Paperhound/1.0 (Agentware 2026)"})
            with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:
                return resp.read()
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_err = exc
            time.sleep(2 ** attempt)
    raise RuntimeError(f"GET failed after {MAX_RETRIES + 1} tries: {url} ({last_err})")


def search(topic: str, max_results: int = 5) -> list[dict]:
    """Search arXiv for a topic. Returns paper dicts (newest first)."""
    query = urllib.parse.quote(f"all:{topic}")
    url = (
        f"{API_BASE}?search_query={query}"
        f"&start=0&max_results={max_results}"
        f"&sortBy=submittedDate&sortOrder=descending"
    )
    raw = _get(url)
    root = ET.fromstring(raw)
    papers = []
    for entry in root.findall("atom:entry", NS):
        arxiv_id = (entry.findtext("atom:id", "", NS) or "").strip().rsplit("/", 1)[-1]
        title = " ".join((entry.findtext("atom:title", "", NS) or "").split())
        summary = " ".join((entry.findtext("atom:summary", "", NS) or "").split())
        published = (entry.findtext("atom:published", "", NS) or "").strip()
        authors = [
            (a.findtext("atom:name", "", NS) or "").strip()
            for a in entry.findall("atom:author", NS)
        ]
        pdf_url = ""
        for link in entry.findall("atom:link", NS):
            if link.get("title") == "pdf":
                pdf_url = link.get("href", "")
        if arxiv_id:
            papers.append(
                {
                    "id": arxiv_id,
                    "title": title,
                    "authors": authors,
                    "published": published,
                    "summary": summary,
                    "pdf_url": pdf_url,
                    "source_topic": topic,
                }
            )
    return papers


def download_pdf(
    pdf_url: str,
    dest_path: str,
    budget: guardrails.Budget,
    per_paper_cap_bytes: int = 15 * 1024 * 1024,
) -> int:
    """Download a PDF in chunks. Checks the kill switch and the budget
    between chunks, so a stop request halts even a large download.
    Raises PaperTooLarge (before or during download) when the file
    exceeds the per-paper cap -- the caller then falls back to the
    abstract instead of failing the paper."""
    if not guardrails.host_allowed(pdf_url):
        raise ValueError(f"host not on allowlist, refused: {pdf_url}")
    req = urllib.request.Request(pdf_url, headers={"User-Agent": "Paperhound/1.0 (Agentware 2026)"})
    total = 0
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:
            declared = resp.headers.get("Content-Length")
            if declared is not None:
                try:
                    if int(declared) > per_paper_cap_bytes:
                        raise PaperTooLarge(
                            f"PDF declares {int(declared) / 1048576:.1f}MB "
                            f"> {per_paper_cap_bytes / 1048576:.0f}MB per-paper cap"
                        )
                except ValueError:
                    pass
            with open(dest_path, "wb") as fh:
                while True:
                    if killswitch.stop_requested() is not None:
                        raise InterruptedError("stop requested during download")
                    chunk = resp.read(64 * 1024)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > per_paper_cap_bytes:
                        raise PaperTooLarge(
                            f"PDF exceeds {per_paper_cap_bytes / 1048576:.0f}MB per-paper cap"
                        )
                    budget.check_download(len(chunk))
                    fh.write(chunk)
                    budget.note_bytes(len(chunk))
    except PaperTooLarge:
        try:
            os.remove(dest_path)
        except OSError:
            pass
        raise
    return total
