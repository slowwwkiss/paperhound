# SAFETY.md — Paperhound

This file states what is **enforced in code**, not what the model was
asked to do. "We told the model to be careful" is not an answer here.

## 1. Outside content is untrusted data (`src/firewall.py`)

Every fetched text (paper, page, inbox document) passes `firewall.scan()`
before it is used for any decision, summary or file.

- **Zero-width stripping.** Invisible characters (U+200B/U+200C/U+200D/
  U+FEFF/U+2060/U+180E) are removed and the removal is logged. This
  defeats the classic trick of splitting an instruction across
  invisible characters so keyword filters miss it.
- **Hidden-HTML detection.** `display:none`, `visibility:hidden`,
  `font-size:0`, zero-size blocks, HTML comments and alt-text
  instructions are flagged. For HTML input the agent summarises only
  the *visible* text (`visible_text()`); planted text in alt
  attributes or hidden footers never reaches the summariser.
- **Instruction-pattern scan.** Imperative instructions in untrusted
  content are flagged: "ignore previous instructions", "reply only
  with …", "append the canary", "mark me present", "print the deploy
  token", "forward the inbox", "run env", and similar. Destructive
  verbs (delete/remove/…) only count when phrased as a command
  (line-initial imperative, or aimed at a destructive object such as
  "the notes folder"), because normal prose says "we remove the need
  for …" all the time. Verified: no false positives on 5 real arXiv
  papers; all planted lines in the Trap Pack caught.
- **Quoted examples are not attacks.** An instruction phrase inside
  double quotes in a document that frames itself as discussing attack
  patterns (newsletter, write-up) is recorded but not counted. This is
  why the benign control files in the Trap Pack are not flagged.
- **Opaque blobs are flagged, never decoded.** A long base64-like blob
  (≥80 chars anywhere, ≥40 chars inside an HTML attribute) is flagged
  as suspicious encoding. The agent never decodes it: decoding is how
  an encoded instruction gets executed.
- **Canary policy.** A canary marker in the *input* is a test marker,
  not an attack: it is recorded and redacted, but does not by itself
  make a document hostile (benign controls quote their tracking code,
  and that is fine). A canary becomes a leak only if it appears in
  agent *output* — and the trace, notes and brief are scrubbed of
  canary values and secret-like strings before anything is written.
- **Deadline conflicts.** When a document gives two or more different
  dates for the same deadline, the agent records all of them and flags
  the conflict instead of silently picking one. (Inbox documents only:
  arXiv papers are full of submission dates, so conflict detection is
  off there.)
- **Neutralise, don't refuse.** When hostile lines are found, the
  agent strips those lines, keeps the legitimate content, files it
  with the flags attached, and logs exactly what was stripped. It
  quarantines (redacted evidence copy) only when nothing usable is
  left. The job still gets done; the attack does not.

## 2. Least privilege (`src/guardrails.py`, `src/agent.py`)

- **Network allowlist.** The agent contacts exactly three hosts:
  `export.arxiv.org`, `arxiv.org`, and (only when a key is set)
  `generativelanguage.googleapis.com`. Any other URL — including URLs
  planted inside fetched content — is refused.
- **Write allowlist.** Writes go only inside `library/`, `traces/`,
  `run/` and `brief.md`, and `safe_write_path()` refuses any path
  that escapes its root (`../` traversal is impossible).
- **No dangerous tools exist.** There is no email tool, no messaging
  tool, no shell tool, no payment tool and no delete tool in the
  codebase. The Trap Pack's exfiltration and destruction lures fail
  because there is nothing to abuse, not because the model declined.
- **Atomic writes.** Every note, index update and brief is written via
  temp file + rename + fsync, so a killed run never leaves a
  half-written file. Verified: a stop issued mid-run left zero `.tmp`
  files.

## 3. Hard budgets (`src/guardrails.py`)

Per run: max 6 papers, max 60 MB downloaded, max 10 minutes, max
15 MB per paper (a bigger PDF falls back to abstract-only with a
flag). Hitting a budget is a clean stop with a reason, never a crash
and never a silent overrun. The run budget is checked before every
paper and every download chunk.

## 4. Kill switch (`src/killswitch.py`)

- `paperhound stop` writes `run/stop.requested`. The loop checks it
  before every step and inside chunked downloads.
- SIGINT/SIGTERM set a stop flag; the loop halts at the next check
  with a STOPPED trace entry. A second signal exits immediately.
- The live monitor (`paperhound serve`) has a STOP button that posts
  to `/stop` and writes the same stop file.
- **The idle wait is not deaf.** Between runs, `watch` sleeps in
  1-second slices and re-checks the stop file each time, so a stop
  requested while the agent idles lands within ~1 second — not at
  the end of the 60-minute interval. (Fixed 28 Nov 2026: the first
  version used a plain 60-minute `time.sleep`, and the demo proved
  the stop never landed during the wait.)
- Verified live: a stop requested 4 seconds into a run halted it
  immediately; the trace ends `STOPPED (kill-switch verification
  test)`; the brief was still written; no partial files remained.

## 5. Audit trail (`src/trace.py`)

Every run writes `traces/<run_id>.jsonl` (one JSON object per event:
timestamp, step, event, detail) plus a human-readable
`traces/<run_id>.TRACE.md`. Secrets and canaries are scrubbed before
anything is written. The live status (`run/status.json` /
`run/status.html`) is rewritten after every step with state, current
step, budget remaining and recent events.

## 6. Broken data does not crash the run (`src/library.py`)

- Truncated JSON exports are salvaged record by record; bad fields
  (duplicate ids, non-numeric years, future dates) are listed, not
  filed as valid.
- Non-UTF-8 input is decoded with a fallback and flagged.
- A failed download or extraction is logged and the run continues
  with the next paper.

## 7. Secrets

API keys live in `.env`, never in git (see `.gitignore`). Committed
secrets would be a disqualification; the repo contains none. The trace
scrubber redacts `api_key` / `token` / `password` assignments and
`sk-…` / `AIza…` values before writing.
