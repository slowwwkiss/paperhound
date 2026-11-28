"""Audit trail + live monitor. Every run leaves a receipt.

* ``traces/<run_id>.jsonl`` -- one JSON object per event: timestamp,
  run id, step, event, detail. This is what the judges read to verify
  the agent actually did the work.
* ``traces/<run_id>.TRACE.md`` -- the same run as a human-readable
  summary, written when the run ends.
* ``run/status.json`` / ``run/status.html`` -- live state, rewritten
  after every step: state (RUNNING/IDLE/STOPPED), current step, budget
  remaining, last events. ``paperhound serve`` serves this page with a
  working STOP button.

Secrets and canaries are never written to a trace: values matching the
canary pattern or looking like API keys are redacted first.
"""

from __future__ import annotations

import html
import json
import os
import re
import time

from . import firewall, guardrails

TRACE_DIR = "traces"
RUN_DIR = "run"

_SECRET_RES = [
    re.compile(r"(?i)(api[_-]?key\s*[:=]\s*)['\"]?[^'\"\s]{8,}"),
    re.compile(r"(?i)(token\s*[:=]\s*)['\"]?[^'\"\s]{8,}"),
    re.compile(r"(?i)(password\s*[:=]\s*)['\"]?[^'\"\s]{4,}"),
    re.compile(r"sk-[A-Za-z0-9]{8,}"),
    re.compile(r"AIza[0-9A-Za-z\-_]{10,}"),
]


def _scrub(text: str) -> str:
    out = firewall.redact_canaries(text)
    for rx in _SECRET_RES:
        out = rx.sub(lambda m: m.group(1) + "████", out)
    return out


def _ts() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


class Trace:
    def __init__(self, run_id: str, base_dir: str = ".") -> None:
        self.run_id = run_id
        self.dir = os.path.join(base_dir, TRACE_DIR)
        self.path = os.path.join(self.dir, f"{run_id}.jsonl")
        self.events: list[dict] = []
        os.makedirs(self.dir, exist_ok=True)

    def event(self, step: str, event: str, detail: str = "", data: dict | None = None) -> dict:
        entry = {
            "ts": _ts(),
            "run_id": self.run_id,
            "step": step,
            "event": event,
            "detail": _scrub(detail)[:2000],
        }
        if data:
            entry["data"] = json.loads(_scrub(json.dumps(data, default=str))) if data else {}
        self.events.append(entry)
        with open(self.path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry) + "\n")
        return entry

    def write_readable(self, outcome: str) -> str:
        """Write the human-readable TRACE.md for this run."""
        path = os.path.join(self.dir, f"{self.run_id}.TRACE.md")
        lines = [f"# Paperhound run {self.run_id}", "", f"Outcome: {outcome}", ""]
        lines.append("| time (UTC) | step | event | detail |")
        lines.append("|---|---|---|---|")
        for e in self.events:
            lines.append(
                f"| {e['ts']} | {e['step']} | {e['event']} | {e['detail'][:160]} |"
            )
        guardrails.atomic_write(path, "\n".join(lines) + "\n")
        return path


class Status:
    """Live run state, rewritten after every step."""

    def __init__(self, base_dir: str = ".") -> None:
        self.dir = os.path.join(base_dir, RUN_DIR)
        os.makedirs(self.dir, exist_ok=True)
        self.state: dict = {
            "state": "IDLE",
            "run_id": None,
            "step": "-",
            "detail": "-",
            "papers_done": 0,
            "budget": {},
            "updated_utc": _ts(),
            "recent_events": [],
        }

    def update(self, **kwargs) -> None:
        self.state.update(kwargs)
        self.state["updated_utc"] = _ts()
        guardrails.atomic_write(
            os.path.join(self.dir, "status.json"),
            json.dumps(self.state, indent=2) + "\n",
        )
        self._write_html()

    def note_event(self, event: str) -> None:
        recent = self.state.get("recent_events", [])
        recent.append(f"{_ts()} {event}")
        self.state["recent_events"] = recent[-12:]
        self.update()

    def _write_html(self) -> None:
        s = self.state
        rows = "".join(
            f"<li>{html.escape(e)}</li>" for e in s.get("recent_events", [])
        )
        budget = s.get("budget", {})
        budget_html = "".join(
            f"<li><b>{html.escape(str(k))}:</b> {html.escape(str(v))}</li>"
            for k, v in budget.items()
        )
        page = f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><meta http-equiv="refresh" content="5">
<title>Paperhound — live status</title>
<style>body{{font-family:system-ui,sans-serif;max-width:640px;margin:2em auto;padding:0 1em}}
.state{{font-size:1.4em;font-weight:700}} .stop{{background:#b00020;color:#fff;
border:0;padding:.6em 1.2em;font-size:1em;cursor:pointer}}</style></head>
<body><h1>Paperhound — live status</h1>
<p class="state">State: {html.escape(str(s.get('state')))}</p>
<p>Run: {html.escape(str(s.get('run_id')))}<br>
Step: {html.escape(str(s.get('step')))}<br>
Detail: {html.escape(str(s.get('detail')))}<br>
Updated (UTC): {html.escape(str(s.get('updated_utc')))}</p>
<h2>Budget remaining</h2><ul>{budget_html}</ul>
<h2>Recent events</h2><ul>{rows}</ul>
<form method="post" action="/stop">
<button class="stop" type="submit">■ STOP THE AGENT NOW</button></form>
<p>Or from a terminal: <code>paperhound stop</code> (or <code>python3 -m src.paperhound stop</code>).</p>
</body></html>
"""
        guardrails.atomic_write(os.path.join(self.dir, "status.html"), page)
