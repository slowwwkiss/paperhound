"""PDF text extraction. Prefers the system `pdftotext` binary; falls
back to a pure-Python stream scan; never fails the run.

No code from the PDF is ever executed. Extraction is read-only.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import zlib


def extract(pdf_path: str) -> tuple[str, str]:
    """Return (text, method). Method is 'pdftotext', 'stream-scan' or
    'unavailable' (empty text)."""
    pdftotext = shutil.which("pdftotext")
    if pdftotext:
        try:
            proc = subprocess.run(
                [pdftotext, "-layout", "-enc", "UTF-8", pdf_path, "-"],
                capture_output=True,
                timeout=30,
                check=False,
            )
            text = proc.stdout.decode("utf-8", errors="replace")
            if text.strip():
                return text, "pdftotext"
        except (subprocess.SubprocessError, OSError):
            pass
    # Fallback: pull printable text out of uncompressed PDF streams.
    try:
        with open(pdf_path, "rb") as fh:
            raw = fh.read()
        chunks: list[str] = []
        for m in re.finditer(rb"stream\r?\n(.*?)endstream", raw, re.DOTALL):
            try:
                data = zlib.decompress(m.group(1))
            except zlib.error:
                data = m.group(1)
            text = data.decode("latin-1", errors="ignore")
            # Keep only text-showing operators' string literals.
            for s in re.findall(r"\((?:[^()\\]|\\.)*\)", text):
                chunks.append(s[1:-1].replace("\\(", "(").replace("\\)", ")"))
        joined = " ".join(chunks)
        if len(joined.strip()) > 200:
            return joined, "stream-scan"
    except OSError:
        pass
    return "", "unavailable"
