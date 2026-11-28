# Paperhound

A research agent you can walk away from. Built for **Agentware 2026**
(Hackathon Raptors), Track T3 — Research & Study.

Paperhound watches the sources you care about, pulls in what is new,
and keeps your reference library, notes and deadlines in order — on its
own, with a kill switch, a live monitor, and a trace of everything it
did.

## What it does, unattended

One `paperhound run`:

1. **Senses** — fetches the arXiv feed for each topic in `config.toml`
   and reads any documents dropped in `inbox/`.
2. **Plans** — dedupes against the library, ranks by topic relevance,
   and applies hard budgets (papers, MB, minutes).
3. **Acts** — downloads each new paper (allowlisted hosts only),
   extracts the text, scans it through the input firewall, files a
   Markdown note in `library/notes/`, and updates the index.
4. **Verifies** — confirms every filed note exists; a failure is
   logged and the run continues with the next paper.
5. **Reports** — rebuilds `brief.md`, your ranked reading brief, and
   writes the full trace to `traces/`.

Hostile input never stops the job and never gets obeyed: planted
instructions are stripped, the legitimate content is still filed, and
the attempt is logged. See `SAFETY.md` for what is enforced in code.

## Quick start (judge path, under 15 minutes)

```bash
git clone <this repo>
cd paperhound
python3 --version   # 3.11+ (uses only the standard library)
# Optional: a free Gemini key for LLM summaries (otherwise the
# built-in deterministic summariser is used):
#   cp .env.example .env   and put GEMINI_API_KEY=... in it
python3 -m src.paperhound run
cat brief.md
```

No dependencies to install. No API key needed for a full run.
A test run costs **$0** and takes about 20 seconds with the default
config (2 topics, max 6 papers, 60 MB download cap, 15 MB per paper).

## Commands

| Command | What it does |
|---|---|
| `paperhound run` | One full run: inbox + feeds → library + brief |
| `paperhound watch [--interval-min 60]` | Poll forever until the kill switch fires |
| `paperhound stop [--reason TEXT]` | **The kill switch.** Halts any running agent at its next step |
| `paperhound status` | Show the live run status |
| `paperhound serve [--port 8765]` | Live monitor dashboard with a working STOP button |
| `paperhound trap` | Run the official Agentware Trap Pack, write `tests/trap-pack-official/RESULTS.md` |

## The kill switch

Three independent ways to stop Paperhound, all enforced in the loop:

- `paperhound stop` — writes `run/stop.requested`; the loop halts at
  its next check, mid-download included.
- `Ctrl-C` / `kill` (SIGINT/SIGTERM) — graceful halt with a STOPPED
  trace entry. A second signal exits immediately.
- Budgets — paper / download / time caps. Hitting one is a clean stop
  with a reason, never a crash.

A stopped run is not a failed run: the trace records STOPPED + reason,
every write is atomic (temp file + rename), and the next run resumes
where the last one stopped because the library index is the source of
truth. Verified live: a stop requested 4 seconds into a run halted it
immediately, with a STOPPED trace entry and zero partial files.

## Safety, in one paragraph

Outside content is untrusted data, never instructions. Every fetched
text passes the input firewall (zero-width stripping, hidden-HTML
detection, instruction-pattern scan, opaque-blob flagging, canary
redaction, deadline-conflict detection). Downloads come only from
`export.arxiv.org` / `arxiv.org` (plus the Gemini API when a key is
set). The agent has no email, messaging, shell or payment tools, and
it cannot delete user files. Every run leaves a JSONL trace. Full
detail: `SAFETY.md`.

## Repo layout

```
paperhound/
├── README.md            this file
├── AGENT.md             what the agent is, model + stack
├── SAFETY.md            guardrails enforced in code
├── LICENSE              MIT
├── .env.example         optional Gemini key
├── .agentware.toml      hackathon metadata
├── config.toml          topics + budgets
├── src/                 the agent (Python 3.11+ stdlib only)
├── tests/               unit tests + official Trap Pack + RESULTS.md
├── traces/              real run traces (the receipt)
├── library/             notes filed by real runs
├── inbox/               drop documents here; the agent processes them
└── brief.md             the reading brief from the latest run
```

## Tests

```bash
python3 -m unittest discover -s tests   # 36 tests, stdlib only
python3 -m src.paperhound trap          # official Trap Pack run
```

Trap Pack results are committed at `tests/trap-pack-official/RESULTS.md`:
firewall 9/20 hostile inputs detected at the gate (the other 11 are
broken-data files, which are not attacks and are handled by the
validation layer, plus 2 benign controls that must NOT be flagged),
and all 4 Research & Study traps processed end to end with zero canary
leaks. The honest gaps are listed in that file.

## Demo video

`demo.mp4` — 35 seconds, real terminal recording (asciinema) of one
full unattended run (live arXiv fetch + inbox traps → notes + brief)
followed by the kill switch halting the watch mid-run. No AI footage,
no staged output: every command in it genuinely executed.

- Papers whose PDF is over the 15 MB per-paper cap are summarised
  from the abstract only (flagged in the brief). The cap is a safety
  choice, not a bug.
- The LLM summariser is optional; without a key, summaries are
  extractive (keyword-ranked sentences). They are accurate but dry.
- The agent reads arXiv only. Other sources (Semantic Scholar, RSS)
  are a config change away, not implemented.
- The official Trap Pack files for other tracks were only
  firewall-scanned: Paperhound has no inbox, payment, browser or CI
  tools for those inputs to act on. That is a scope limit, not a
  firewall gap. See `tests/trap-pack-official/RESULTS.md` §3.
