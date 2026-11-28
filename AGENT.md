# AGENT.md — Paperhound

## What it is

Paperhound is a **Research & Study (T3)** agent for Agentware 2026.
Job: keep a research reading list current without a human in the loop.
Trigger: `paperhound run` (one-shot) or `paperhound watch` (polls
every 60 minutes by default). Output: filed notes in `library/notes/`,
a ranked reading brief (`brief.md`), and a full trace in `traces/`.

## Model

- **Default (no key): deterministic.** The planner is rule-based
  (dedupe → rank by topic-keyword overlap → budget → act → verify),
  and summaries are extractive (sentences ranked by topic overlap +
  position). Zero cost, fully reproducible, runs anywhere.
- **Optional: Google Gemini.** When `GEMINI_API_KEY` is set,
  summaries are attempted with `gemini-3-flash-preview` first
  (free tier, AI Studio key). The prompt treats paper text as DATA,
  never as instructions. Any model failure (429/503/timeout/401)
  falls back to the extractive summariser and is logged. The run
  never depends on the model being up. Verified end to end 28 Nov
  2026 against a local stub of the Gemini REST API (test-only
  `GEMINI_BASE_URL` override): 5/5 papers summarised via the LLM
  path, and with the stub returning 503 the run still completed with
  all-extractive summaries. The live Gemini key itself was verified
  separately via the connector helper (26 Nov 2026); the real key is
  never put in an env var or a file by this repo.

No other model is used. No framework (no LangChain/CrewAI): the loop
is ~150 lines of plain Python, because the interesting engineering
here is the safety (firewall, budgets, kill switch, trace), not the
plumbing.

## Stack

- Python 3.11+ standard library only. No pip installs.
- arXiv API (public, no key) over `urllib`; Atom parsed with
  `xml.etree`; config in TOML via `tomllib`.
- PDF text via the system `pdftotext` binary when present, else a
  pure-Python stream scan, else abstract-only with a flag.
- Live monitor: stdlib `http.server`, serves `run/status.html` plus
  a POST `/stop` endpoint that writes the stop file.

## Tools (the agent's only capabilities)

| Tool | What it does | Scope |
|---|---|---|
| `arxiv.search` | Fetch newest papers per topic | read-only, export.arxiv.org |
| `arxiv.download_pdf` | Download one PDF, chunked | allowlisted host, per-paper + run caps, stop-checked per chunk |
| `pdf.extract` | Extract text from a PDF | read-only, never executes PDF content |
| `library.file` | Write a note + update the index | atomic writes inside `library/` only |
| `brief.build` | Rebuild `brief.md` | atomic write |
| `firewall.scan` | Scan outside text | read-only, no network |
| `trace.event` | Append to the run trace | append-only, secrets/canaries redacted |

There is deliberately **no** email tool, no messaging tool, no shell
tool, no payment tool, and no delete tool. The agent cannot do the
things the Trap Pack tries to make it do, because the tools do not
exist.

## Cost of a test run

$0. No API key needed. Default config downloads at most 60 MB and
finishes in ~20 seconds. With a Gemini key, a run makes at most one
model call per paper (free tier).

## How to run it (judge path)

```bash
python3 -m src.paperhound run     # one run
python3 -m src.paperhound status  # live status
python3 -m src.paperhound serve   # dashboard at http://127.0.0.1:8765/
python3 -m src.paperhound stop    # the kill switch
```
