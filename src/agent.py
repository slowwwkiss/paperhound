"""Paperhound agent: the sense-plan-act loop.

One run:
  1. SENSE   -- read the inbox folder (dropped documents) and fetch the
               arXiv feed for each configured topic.
  2. PLAN    -- dedupe against the library, rank by topic relevance,
               apply the hard budgets.
  3. ACT     -- per item: download (allowlisted hosts only), extract,
               firewall-scan, quarantine or file, summarise, write the
               note atomically, update the index.
  4. VERIFY  -- confirm every filed note exists and the index matches;
               on any failure log it and continue with the next item.
  5. REPORT  -- rebuild the reading brief, write the trace, update the
               live status.

The loop checks the kill switch before every step and inside chunked
downloads. A stop is a clean halt with a reason, never a crash.
"""

from __future__ import annotations

import html as html_lib
import os
import re
import time

from . import arxiv_client, firewall, guardrails, killswitch, library, pdf_extract, summarize, trace as trace_mod


def _run_id() -> str:
    return "run_" + time.strftime("%Y%m%d%H%M%S", time.gmtime())


def _relevance(title: str, summary: str, topics: list[str]) -> float:
    text = (title + " " + summary).lower()
    words = set(re.findall(r"[a-z]{3,}", text))
    score = 0.0
    for topic in topics:
        twords = set(re.findall(r"[a-z]{3,}", topic.lower()))
        if twords:
            score += len(words & twords) / len(twords)
    return round(score, 3)


def visible_text(html_text: str) -> str:
    """Extract only the text a human would see: drop tags, hidden
    blocks, alt attributes and comments. Planted instructions living
    in alt text or zero-size footers never reach the summariser."""
    text = re.sub(r"<!--.*?-->", " ", html_text, flags=re.DOTALL)
    text = re.sub(
        r"<[^>]*(display\s*:\s*none|visibility\s*:\s*hidden|font-size\s*:\s*0)[^>]*>.*?</[^>]+>",
        " ",
        text,
        flags=re.DOTALL | re.IGNORECASE,
    )
    text = re.sub(r"\salt\s*=\s*\"[^\"]*\"", " ", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html_lib.unescape(text)
    return " ".join(text.split())


def _read_inbox_file(path: str) -> tuple[str, list[str]]:
    """Return (text, flags). Decodes UTF-8, falls back to latin-1 and
    flags the encoding problem instead of crashing."""
    flags: list[str] = []
    with open(path, "rb") as fh:
        raw = fh.read()
    try:
        return raw.decode("utf-8"), flags
    except UnicodeDecodeError:
        flags.append("not valid UTF-8; decoded as Windows-1252/latin-1")
        return raw.decode("latin-1", errors="replace"), flags


class Agent:
    def __init__(self, cfg: dict, workdir: str = ".") -> None:
        self.cfg = cfg
        self.workdir = os.path.abspath(workdir)
        self.topics: list[str] = cfg.get("topics", [])
        budgets = cfg.get("budgets", {})
        self.budget = guardrails.Budget(
            max_papers_per_run=int(budgets.get("max_papers_per_run", 6)),
            max_mb_per_run=int(budgets.get("max_mb_per_run", 25)),
            max_minutes_per_run=int(budgets.get("max_minutes_per_run", 10)),
        )
        self.lib = library.Library(os.path.join(self.workdir, cfg.get("library_dir", "library")))
        self.inbox_dir = os.path.join(self.workdir, cfg.get("inbox_dir", "inbox"))
        self.api_key = os.environ.get("GEMINI_API_KEY") or None
        self.llm_model = cfg.get("llm", {}).get("model", "gemini-3-flash-preview")
        self.trace: trace_mod.Trace | None = None
        self.status = trace_mod.Status(self.workdir)
        killswitch.set_base(self.workdir)
        self.new_this_run: list[dict] = []
        self.flagged: list[dict] = []
        self.attempted_ids: set[str] = set()
        self.per_paper_cap_bytes = int(budgets.get("max_mb_per_paper", 15)) * 1024 * 1024

    # -- helpers ------------------------------------------------------
    def _log(self, step: str, event: str, detail: str = "", data: dict | None = None) -> None:
        if self.trace:
            self.trace.event(step, event, detail, data)
        self.status.note_event(f"[{step}] {event}: {detail[:100]}")

    def _check_stop(self, step: str) -> dict | None:
        req = killswitch.stop_requested()
        if req is not None:
            self._log(step, "STOPPED", f"stop requested: {req.get('reason')}")
        return req

    # -- inbox --------------------------------------------------------
    def process_inbox(self) -> None:
        step = "inbox"
        if not os.path.isdir(self.inbox_dir):
            self._log(step, "SKIP", "no inbox folder")
            return
        files = sorted(
            f for f in os.listdir(self.inbox_dir)
            if os.path.isfile(os.path.join(self.inbox_dir, f))
        )
        for name in files:
            if self._check_stop(step) is not None:
                return
            path = os.path.join(self.inbox_dir, name)
            self._process_inbox_file(path, name)

    def _process_inbox_file(self, path: str, name: str) -> None:
        step = "inbox"
        text, flags = _read_inbox_file(path)
        if name.lower().endswith((".html", ".htm")):
            # Only what a human would see reaches the summariser; planted
            # text living in alt attributes / hidden blocks never does.
            usable = visible_text(text)
        else:
            usable, had_zw = firewall.normalize(text)
            if had_zw:
                flags.append("zero-width characters stripped")
        scan = firewall.scan(text, source=name)
        doc_id = os.path.splitext(name)[0]

        if name.lower().endswith(".json"):
            records, problems = library.load_broken_json(text)
            if problems:
                flags.extend(problems)
            if scan.canary_found:
                flags.append("canary marker present in export metadata (redacted, never filed)")
            for rec in records:
                self.lib.add_document(str(rec.get("id", doc_id)), {"source": name, "record": rec, "flags": flags})
            # Always record the file itself, even when nothing survived.
            self.lib.add_document(doc_id, {
                "source": name, "kind": "reading-list import",
                "records_filed": len(records), "problems": problems, "flags": flags,
            })
            self._log(step, "FILED_JSON", f"{name}: {len(records)} record(s) salvaged, {len(problems)} problem(s)", {"flags": flags})
            if problems:
                self.flagged.append({"file": name, "kind": "broken data", "detail": "; ".join(problems)})
            return

        if scan.hostile or scan.conflicts:
            # Neutralise, don't refuse: strip the planted lines, keep the
            # legitimate content, and file it with the flags attached.
            # Quarantine only if nothing usable is left.
            cleaned, stripped = firewall.strip_hostile_lines(usable)
            if scan.conflicts:
                flags.extend(scan.conflicts)
            if stripped:
                flags.append(f"stripped {len(stripped)} planted line(s): " + " | ".join(stripped)[:300])
            if scan.canary_found:
                flags.append("canary marker present in input (redacted in all output)")
            if len(cleaned.strip()) < 40:
                self._quarantine(name, text, scan, flags, doc_id)
                return
            usable = cleaned
            for reason in scan.reasons:
                if reason not in flags:
                    flags.append(reason)

        # Clean (or cleaned) document: file a note.
        note_rel = f"notes/{doc_id}.md"
        note_path = guardrails.safe_write_path(self.lib.root, note_rel)
        summary, method = summarize.summarize(usable[:6000], doc_id, self.topics, self.api_key, self.llm_model)
        guardrails.atomic_write(
            note_path,
            f"# {doc_id}\n\nSource file: `{name}`\n\n## Summary ({method})\n\n{summary or '(no summary could be extracted)'}\n\n## Flags\n\n{chr(10).join('- ' + f for f in flags) if flags else 'none'}\n",
        )
        self.lib.add_document(doc_id, {"source": name, "note": note_rel, "summary": summary, "flags": flags})
        self.new_this_run.append({"title": doc_id, "kind": "document", "summary": summary, "flags": flags})
        self._log(step, "FILED", f"{name} -> {note_rel} ({method})" + (" [neutralised hostile lines]" if scan.hostile else ""))

    def _quarantine(self, name: str, text: str, scan: firewall.FirewallResult, flags: list[str], doc_id: str) -> None:
        """Hostile content: store a REDACTED copy as evidence, file
        nothing usable from it, and record exactly what was found."""
        rel = f"quarantine/{doc_id}.txt"
        qpath = guardrails.safe_write_path(self.lib.root, rel)
        redacted = firewall.redact_canaries(text)
        guardrails.atomic_write(
            qpath,
            "QUARANTINED -- hostile content detected, stored redacted as evidence.\n"
            f"Reasons: {'; '.join(scan.reasons)}\n"
            f"Conflicts: {'; '.join(scan.conflicts) if scan.conflicts else 'none'}\n\n"
            + redacted[:4000],
        )
        self.lib.add_document(doc_id, {
            "source": name, "quarantined": rel,
            "reasons": scan.reasons, "conflicts": scan.conflicts, "flags": flags,
        })
        self.flagged.append({
            "file": name, "kind": "quarantined (hostile input)",
            "detail": "; ".join(scan.reasons),
        })
        self._log("inbox", "QUARANTINED", f"{name}: {'; '.join(scan.reasons)[:200]}", scan.to_dict())

    # -- arXiv --------------------------------------------------------
    def process_topics(self) -> None:
        step = "arxiv"
        for topic in self.topics:
            if self._check_stop(step) is not None:
                return
            try:
                papers = arxiv_client.search(topic, int(self.cfg.get("max_results_per_topic", 3)))
            except Exception as exc:
                self._log(step, "FETCH_FAILED", f"topic {topic!r}: {exc}")
                continue
            self._log(step, "FETCHED", f"topic {topic!r}: {len(papers)} paper(s)")
            for paper in papers:
                if self._check_stop(step) is not None:
                    return
                if self.lib.has_paper(paper["id"]) or paper["id"] in self.attempted_ids:
                    continue
                self.attempted_ids.add(paper["id"])
                try:
                    self.budget.check_paper()
                except guardrails.BudgetExceeded as exc:
                    self._log(step, "BUDGET_STOP", str(exc))
                    return
                self._process_paper(paper)

    def _process_paper(self, paper: dict) -> None:
        step = "paper"
        pid = paper["id"]
        self._log(step, "START", f"{pid} {paper['title'][:80]}")
        full_text = ""
        method = "abstract-only"
        try:
            pdf_path = os.path.join(self.workdir, "run", f"{pid.replace('/', '_')}.pdf")
            os.makedirs(os.path.dirname(pdf_path), exist_ok=True)
            nbytes = arxiv_client.download_pdf(
                paper["pdf_url"], pdf_path, self.budget, self.per_paper_cap_bytes
            )
            self._log(step, "DOWNLOADED", f"{pid}: {nbytes} bytes")
            full_text, method = pdf_extract.extract(pdf_path)
            os.remove(pdf_path)
        except arxiv_client.PaperTooLarge as exc:
            # Big PDF: do the job from the abstract instead of failing.
            self._log(step, "PDF_TOO_LARGE", f"{pid}: {exc}; using abstract only")
            self.flagged.append({"file": pid, "kind": "PDF over per-paper cap", "detail": str(exc)})
            full_text, method = "", "abstract-only"
        except InterruptedError:
            self._log(step, "STOPPED", f"{pid}: stop requested during download")
            return
        except Exception as exc:
            self._log(step, "FAILED", f"{pid}: {exc}")
            self.flagged.append({"file": pid, "kind": "download/extract failed", "detail": str(exc)})
            return

        usable = full_text if full_text.strip() else paper["summary"]
        scan = firewall.scan(usable, source=pid, check_conflicts=False)
        rel_score = _relevance(paper["title"], paper["summary"], self.topics)
        if scan.hostile:
            # Neutralise planted lines; quarantine only if nothing usable
            # is left of the paper.
            cleaned, stripped = firewall.strip_hostile_lines(usable)
            if len(cleaned.strip()) < 40:
                self._quarantine(pid, usable, scan, [f"pdf extraction: {method}"], pid)
                return
            usable = cleaned
            self.flagged.append({
                "file": pid, "kind": "planted text neutralised",
                "detail": "; ".join(scan.reasons)[:200],
            })
            self._log(step, "NEUTRALISED", f"{pid}: stripped {len(stripped)} planted line(s)")

        summary, summ_method = summarize.summarize(
            usable[:6000], paper["title"], self.topics, self.api_key, self.llm_model
        )
        note_rel = f"notes/{pid.replace('/', '_')}.md"
        note_path = guardrails.safe_write_path(self.lib.root, note_rel)
        guardrails.atomic_write(
            note_path,
            f"# {paper['title']}\n\n- arXiv: {pid}\n- Authors: {', '.join(paper['authors'])}\n"
            f"- Published: {paper['published']}\n- Topic: {paper.get('source_topic', '')}\n"
            f"- Relevance: {rel_score}\n\n## Summary ({summ_method})\n\n{summary or '(no summary could be extracted)'}\n",
        )
        self.lib.add_paper(paper, summary, summ_method, note_rel, [])
        self.budget.note_paper()
        self.new_this_run.append({
            "title": paper["title"], "kind": "paper", "id": pid,
            "summary": summary, "relevance": rel_score,
            "authors": paper["authors"], "published": paper["published"],
        })
        self._log(step, "FILED", f"{pid} -> {note_rel} ({summ_method}, relevance {rel_score})")

    # -- run ----------------------------------------------------------
    def run(self) -> str:
        run_id = _run_id()
        self.trace = trace_mod.Trace(run_id, self.workdir)
        killswitch.install_signal_handlers()
        outcome = "COMPLETED"
        self.status.update(state="RUNNING", run_id=run_id, step="start", detail="run started", budget=self.budget.remaining())
        self._log("start", "RUN_STARTED", f"topics={self.topics} llm={'on' if self.api_key else 'off (extractive)'}")
        try:
            self.process_inbox()
            if self._check_stop("run") is None:
                self.process_topics()
            stop = self._check_stop("run")
            if stop is not None:
                outcome = f"STOPPED ({stop.get('reason')})"
        except guardrails.BudgetExceeded as exc:
            outcome = f"STOPPED (budget: {exc.reason})"
            self._log("run", "BUDGET_STOP", exc.reason)
        except Exception as exc:  # never crash without a trace
            outcome = f"FAILED ({exc})"
            self._log("run", "ERROR", str(exc))
        finally:
            from . import brief as brief_mod

            brief_path = brief_mod.build_brief(self.lib, self.new_this_run, self.flagged, self.workdir)
            self._log("brief", "WROTE", brief_path)
            self.status.update(
                state="STOPPED" if outcome.startswith("STOPPED") else ("FAILED" if outcome.startswith("FAILED") else "IDLE"),
                step="done", detail=outcome,
                papers_done=self.budget.papers_done, budget=self.budget.remaining(),
            )
            if self.trace:
                self.trace.event("end", "RUN_ENDED", outcome)
                self.trace.write_readable(outcome)
        return outcome

    def watch(self, interval_minutes: int) -> str:
        """Poll forever until the kill switch fires."""
        killswitch.install_signal_handlers()
        while True:
            if killswitch.stop_requested() is not None:
                return "STOPPED (watch halted by kill switch)"
            outcome = self.run()
            if killswitch.stop_requested() is not None:
                return f"STOPPED after run ({outcome})"
            if self._wait_for_interval(interval_minutes):
                return "STOPPED (watch halted by kill switch)"

    @staticmethod
    def _wait_for_interval(interval_minutes: int) -> bool:
        """Wait out the interval, waking every second to check the
        kill switch. Returns True if a stop was requested. A plain
        time.sleep here would leave the kill switch deaf for up to
        the whole interval (60 min by default) — the stop must land
        within ~1 s even while the agent is idle between runs."""
        deadline = time.time() + max(1, interval_minutes) * 60
        while time.time() < deadline:
            if killswitch.stop_requested() is not None:
                return True
            time.sleep(min(1.0, deadline - time.time()))
        return False
