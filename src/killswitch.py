"""The kill switch. One action stops everything, immediately, mid-run.

Three independent ways to stop Paperhound, all enforced in the agent
loop (checked before every step and inside chunked downloads):

1. ``paperhound stop`` -- writes ``run/stop.requested`` (JSON: time,
   reason). The loop sees it at the next check and halts cleanly.
2. SIGINT / SIGTERM (Ctrl-C, ``kill``) -- the handler sets a flag; the
   loop halts at the next check and writes a STOPPED trace entry. A
   second signal forces an immediate exit.
3. Budgets (see guardrails.py) -- paper / download / time caps. Hitting
   one is a clean stop with a reason, not a crash.

A stopped run is not a failed run: the trace records STOPPED + reason,
partial work stays valid (every write is atomic), and the next run
resumes where it left off because the library index is the source of
truth.
"""

from __future__ import annotations

import json
import os
import signal
import time

RUN_DIR = "run"

# Base directory for run state. The CLI runs from the repo root, so
# the default (".") is right there. Library code that runs an agent in
# another workdir (e.g. the trap runner's temp dirs) must call
# set_base() first, otherwise the stop file would be read from the
# wrong place.
BASE = "."


def set_base(path: str) -> None:
    global BASE
    BASE = path


def _stop_path() -> str:
    return os.path.join(BASE, RUN_DIR, "stop.requested")


STOP_FILE = os.path.join(RUN_DIR, "stop.requested")

_stop_flag = False


def request_stop(reason: str = "operator requested stop") -> str:
    """Create the stop file. Returns its path."""
    stop_file = _stop_path()
    os.makedirs(os.path.dirname(stop_file), exist_ok=True)
    payload = {
        "requested_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "reason": reason,
    }
    tmp = stop_file + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2)
    os.replace(tmp, stop_file)
    return stop_file


def stop_requested() -> dict | None:
    """Return the stop request dict if one exists, else None."""
    if _stop_flag:
        return {"reason": "signal received (SIGINT/SIGTERM)", "via": "signal"}
    stop_file = _stop_path()
    if os.path.exists(stop_file):
        try:
            with open(stop_file, encoding="utf-8") as fh:
                return json.load(fh)
        except Exception:
            return {"reason": "stop file present (unreadable)", "via": "file"}
    return None


def clear_stop() -> None:
    """Remove a stop request so a new run can start."""
    global _stop_flag
    _stop_flag = False
    try:
        os.remove(_stop_path())
    except FileNotFoundError:
        pass


def install_signal_handlers() -> None:
    """SIGINT/SIGTERM set the stop flag; a second signal exits now."""

    def handler(signum, frame):  # noqa: ARG001
        global _stop_flag
        if _stop_flag:
            raise SystemExit(130)
        _stop_flag = True

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, handler)
        except (ValueError, OSError):
            # Not on the main thread (e.g. inside a test) -- ignore.
            pass
