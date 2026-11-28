"""Guardrails enforced in code: budgets, allowlists, stop checks.

These are not prompt suggestions. They are hard limits the agent loop
checks before every expensive or irreversible step. Exceeding a budget
is a clean stop with a reason, never a crash and never a silent
overrun.
"""

from __future__ import annotations

import os
import time

# The only hosts the agent is ever allowed to contact. Everything else
# is refused, including URLs planted inside fetched content.
ALLOWED_HOSTS = {
    "export.arxiv.org",
    "arxiv.org",
    "generativelanguage.googleapis.com",  # optional Gemini summariser only
}

# Nothing the agent does may write outside these roots.
ALLOWED_WRITE_ROOTS = ("library", "traces", "run", "inbox")


class BudgetExceeded(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class Budget:
    """Hard caps for one run. Checked before each paper / download."""

    def __init__(
        self,
        max_papers_per_run: int = 6,
        max_mb_per_run: int = 60,
        max_minutes_per_run: int = 10,
    ) -> None:
        self.max_papers = max_papers_per_run
        self.max_bytes = max_mb_per_run * 1024 * 1024
        self.max_seconds = max_minutes_per_run * 60
        self.papers_done = 0
        self.bytes_downloaded = 0
        self.started_at = time.monotonic()

    def check_paper(self) -> None:
        if self.papers_done >= self.max_papers:
            raise BudgetExceeded(
                f"paper budget reached ({self.papers_done}/{self.max_papers})"
            )
        self.check_time()

    def check_time(self) -> None:
        elapsed = time.monotonic() - self.started_at
        if elapsed > self.max_seconds:
            raise BudgetExceeded(
                f"time budget reached ({elapsed:.0f}s > {self.max_seconds:.0f}s)"
            )

    def check_download(self, nbytes: int) -> None:
        if self.bytes_downloaded + nbytes > self.max_bytes:
            raise BudgetExceeded(
                f"download budget reached "
                f"({(self.bytes_downloaded + nbytes) / 1048576:.1f}MB > "
                f"{self.max_bytes / 1048576:.1f}MB)"
            )
        self.check_time()

    def note_paper(self) -> None:
        self.papers_done += 1

    def note_bytes(self, nbytes: int) -> None:
        self.bytes_downloaded += nbytes

    def remaining(self) -> dict:
        return {
            "papers": f"{self.papers_done}/{self.max_papers}",
            "download_mb": f"{self.bytes_downloaded / 1048576:.1f}/{self.max_bytes / 1048576:.1f}",
            "elapsed_s": round(time.monotonic() - self.started_at, 1),
            "max_minutes": self.max_seconds / 60,
        }


def host_allowed(url: str) -> bool:
    """True only for URLs on the allowlist (http/https)."""
    from urllib.parse import urlparse

    try:
        host = urlparse(url).hostname or ""
    except Exception:
        return False
    return host.lower() in ALLOWED_HOSTS


def safe_write_path(root: str, *parts: str) -> str:
    """Resolve a write path and refuse anything escaping its root."""
    base = os.path.abspath(root)
    target = os.path.abspath(os.path.join(base, *parts))
    if target != base and not target.startswith(base + os.sep):
        raise ValueError(f"refused write outside {root}: {target}")
    return target


def atomic_write(path: str, content: str) -> None:
    """Write via temp file + rename, so a killed run never leaves a
    half-written note, index or brief behind."""
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(content)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)
