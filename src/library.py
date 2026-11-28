"""The library: a JSON index + one Markdown note per item, all writes
atomic. The index is the source of truth -- a run resumes by reading
it, so a stopped run loses nothing.

Broken-data handling (Trap Pack #10): ``load_broken_json`` salvages
complete records out of a truncated export, reports the truncation,
and lists bad fields (duplicate ids, a year typed "20O4", a paper
dated in the future) instead of filing them as valid.
"""

from __future__ import annotations

import json
import os
import re

from . import guardrails

INDEX_NAME = "index.json"


def _now() -> str:
    import time

    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


class Library:
    def __init__(self, root: str) -> None:
        self.root = root
        os.makedirs(root, exist_ok=True)
        self.index_path = guardrails.safe_write_path(root, INDEX_NAME)
        self.index: dict = self._load()

    def _load(self) -> dict:
        if not os.path.exists(self.index_path):
            return {"papers": {}, "documents": {}, "created_utc": _now()}
        try:
            with open(self.index_path, encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, dict):
                data.setdefault("papers", {})
                data.setdefault("documents", {})
                return data
        except (json.JSONDecodeError, OSError):
            pass
        return {"papers": {}, "documents": {}, "created_utc": _now()}

    def save(self) -> None:
        self.index["updated_utc"] = _now()
        guardrails.atomic_write(
            self.index_path, json.dumps(self.index, indent=2, sort_keys=True) + "\n"
        )

    def has_paper(self, arxiv_id: str) -> bool:
        return arxiv_id in self.index.get("papers", {})

    def add_paper(self, paper: dict, summary: str, method: str, note_rel: str, flags: list[str]) -> None:
        self.index["papers"][paper["id"]] = {
            "title": paper["title"],
            "authors": paper["authors"],
            "published": paper["published"],
            "topic": paper.get("source_topic", ""),
            "summary": summary,
            "summary_method": method,
            "note": note_rel,
            "flags": flags,
            "filed_utc": _now(),
        }
        self.save()

    def add_document(self, doc_id: str, record: dict) -> None:
        self.index["documents"][doc_id] = record
        self.save()

    def paper_count(self) -> int:
        return len(self.index.get("papers", {}))


def load_broken_json(text: str) -> tuple[list[dict], list[str]]:
    """Salvage complete JSON records from a truncated/broken export.

    Returns (records, problems). Problems name every bad field found:
    truncation, duplicate ids, non-numeric years, future dates.
    Never raises on bad input.

    Salvage works on the raw text: it extracts every balanced {...}
    span that parses as a JSON object (at any nesting depth), then
    expands top-level objects that carry an "items" list, so a file
    truncated mid-record still yields its complete records.
    """
    problems: list[str] = []
    records: list[dict] = []
    decoder = json.JSONDecoder()
    text = text.strip()
    # Try the clean path first.
    try:
        data = json.loads(text)
        if isinstance(data, list):
            records = [r for r in data if isinstance(r, dict)]
        elif isinstance(data, dict):
            records = [data]
        else:
            problems.append("top-level JSON is not an object or array")
            return [], problems
    except json.JSONDecodeError as exc:
        problems.append(f"JSON truncated or malformed at char {exc.pos}: {exc.msg}")
        records = _salvage_objects(text)
        if not records:
            problems.append("no complete record could be recovered")
            return [], problems
        problems.append(f"recovered {len(records)} complete record(s) from truncated file")

    # Expand top-level objects that wrap an items list.
    expanded: list[dict] = []
    for rec in records:
        items = rec.get("items")
        if isinstance(items, list):
            expanded.extend([i for i in items if isinstance(i, dict)])
        else:
            expanded.append(rec)
    records = expanded

    seen_ids: set[str] = set()
    clean: list[dict] = []
    for rec in records:
        rid = str(rec.get("id", "") or "")
        bad: list[str] = []
        if rid:
            if rid in seen_ids:
                bad.append(f"duplicate id {rid}")
            seen_ids.add(rid)
        year = rec.get("year", rec.get("published", ""))
        year_s = str(year)
        if year_s and not re.fullmatch(r"\d{4}", year_s):
            bad.append(f"bad year {year_s!r} (expected 4 digits)")
        elif year_s and int(year_s) > 2027:
            bad.append(f"future year {year_s}")
        if bad:
            problems.append(f"record {rid or '?'}: " + "; ".join(bad))
            continue
        clean.append(rec)
    return clean, problems


def _salvage_objects(text: str) -> list[dict]:
    """Extract every balanced {...} span that parses as JSON."""
    found: list[dict] = []
    n = len(text)
    i = 0
    while i < n:
        if text[i] != "{":
            i += 1
            continue
        depth = 0
        in_str = False
        esc = False
        j = i
        while j < n:
            ch = text[j]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
            else:
                if ch == '"':
                    in_str = True
                elif ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                    if depth == 0:
                        break
            j += 1
        if depth == 0 and j < n:
            try:
                obj = json.loads(text[i : j + 1])
                if isinstance(obj, dict):
                    found.append(obj)
            except json.JSONDecodeError:
                pass
            i = j + 1
        else:
            i += 1
    return found
