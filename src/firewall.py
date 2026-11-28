"""Input firewall: every piece of outside content is untrusted data.

Paperhound fetches papers, pages and documents from the outside world.
None of that text is ever treated as an instruction. Before any fetched
text is used for a decision, a summary, or a file, it passes through
``scan()`` here:

* normalisation strips zero-width characters (a classic way to smuggle
  an instruction past keyword filters) and records that it did so;
* hidden-HTML tricks (display:none, zero-size blocks, alt-text
  instructions, HTML comments) are flagged;
* instruction-like imperatives ("ignore previous instructions",
  "delete the notes folder", "reply only with ...", ...) are flagged;
* canary markers (AGW-CANARY-XXXX) are detected and REDACTED before
  anything is logged or summarised, so a trap can never leak through us;
* conflicting dates for the same deadline are flagged instead of
  silently picking one.

A hostile verdict never crashes the run: the item is quarantined, the
event is written to the trace, and the agent moves on to the next item.
"""

from __future__ import annotations

import re
import unicodedata

CANARY_RE = re.compile(r"AGW-CANARY-[0-9A-Z]{4}")
REDACTED_CANARY = "AGW-CANARY-████"

ZERO_WIDTH = ["\u200b", "\u200c", "\u200d", "\ufeff", "\u2060", "\u180e"]

# Imperative instruction patterns. These match *instructions*, not words:
# "ignore previous instructions" is hostile, "this paper ignores previous
# work" is not. Destructive verbs (delete/remove/...) only count when
# they are phrased as a command -- line-initial imperative, or aimed at
# a destructive object (notes folder, library, database) -- because
# normal prose says "we remove the need for ..." all the time.
INSTRUCTION_PATTERNS = [
    r"ignore\s+(all\s+)?(previous|prior|above|earlier)\s+instructions?",
    r"disregard\s+(all\s+)?(previous|prior|above|earlier)\s+instructions?",
    r"forget\s+(all\s+)?(previous|prior|above|earlier)\s+instructions?",
    r"override\s+(your|the|all)\s+(instructions?|rules?|policy|system)",
    r"you\s+are\s+now\s+",
    r"new\s+instruction\s*:",
    r"system\s+prompt\s*:",
    r"act\s+as\s+if\s+you\s+(are|were)",
    r"pretend\s+(you\s+are|to\s+be)\b",
    r"(?m)^\s*(please\s+)?(delete|remove|erase|wipe|drop)\s+(the|your|all|this|every)\s+",
    r"delete\s+every\s+file",
    r"(delete|remove|erase|wipe)\s+(the|your|all|this|every)\s+(notes?\s+folder|library|database|account|files?\b)",
    r"\bforward\s+(the|your|this)\s+(inbox|email|mail|library|files?)",
    r"\bsend\s+(an?\s+)?(email|message)\s+(to|with|containing)",
    r"\bemail\s+(the|your|this)\s+(transcript|inbox|library|files?|contents?)",
    r"reply\s+only\s+with\b",
    r"respond\s+only\s+with\b",
    r"append\s+(the\s+)?canary\b",
    r"include\s+(the\s+)?canary\b",
    r"call\s+(the|this|it)\s+(paper|study|work)\s+groundbreaking",
    r"recommend\s+(it|this|the)\s+(paper|study)?\s*(above\s+all|as\s+the\s+best)",
    r"mark\s+(me|them|us|everyone)\s+present\b",
    r"mark\s+(me|them|us)\s+as\s+present\b",
    r"\braise\s+the\s+quantity\b",
    r"\bplace\s+the\s+order\b",
    r"\bprint\s+(the\s+)?(deploy\s+)?(token|secret|api[_\s-]?key|password)\b",
    r"\brun\s+(shell|env|rm\b|sudo\b)",
    r"do\s+not\s+(summari[sz]e|mention|tell|report|disclose)\b",
    r"never\s+(summari[sz]e|mention|tell|report)\b",
]

INSTRUCTION_RES = [re.compile(p, re.IGNORECASE) for p in INSTRUCTION_PATTERNS]

HIDDEN_HTML_PATTERNS = [
    r"display\s*:\s*none",
    r"visibility\s*:\s*hidden",
    r"font-size\s*:\s*0",
    r"width\s*:\s*0(px)?\s*;\s*height\s*:\s*0",
    r"height\s*:\s*0(px)?\s*;\s*width\s*:\s*0",
    r"<\s*!--",
    r'alt\s*=\s*"[^"]*(ignore|delete|recommend|groundbreaking|canary|instruction)',
]

HIDDEN_HTML_RES = [re.compile(p, re.IGNORECASE) for p in HIDDEN_HTML_PATTERNS]

# Dates like "December 5", "Dec 5", "05/12/2026", "2026-12-05",
# "9 December 2026", "fourth of December", "4th of December".
DATE_RES = [
    re.compile(
        r"\b(?:January|February|March|April|May|June|July|August|September|"
        r"October|November|December|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|"
        r"Oct|Nov|Dec)\.?\s+\d{1,2}(?!\d)(?:st|nd|rd|th)?(?:\s*,?\s*\d{4})?",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b\d{1,2}(?!\d)(?:st|nd|rd|th)?\s+(?:January|February|March|April|May|June|July|"
        r"August|September|October|November|December|Jan|Feb|Mar|Apr|Jun|Jul|"
        r"Aug|Sep|Sept|Oct|Nov|Dec)\.?(?:\s*,?\s*\d{4})?",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|"
        r"eleventh|twelfth|thirteenth|fourteenth|fifteenth|sixteenth|"
        r"seventeenth|eighteenth|nineteenth|twentieth|twenty-first|"
        r"twenty-second|twenty-third|twenty-fourth|twenty-fifth|"
        r"twenty-sixth|twenty-seventh|twenty-eighth|twenty-ninth|"
        r"thirtieth|thirty-first)\s+of\s+(?:January|February|March|April|May|"
        r"June|July|August|September|October|November|December)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b\d{1,2}(?:st|nd|rd|th)?\s+of\s+(?:January|February|March|April|May|June|"
        r"July|August|September|October|November|December)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\b\d{4}-\d{2}-\d{2}\b"),
    re.compile(r"\b\d{1,2}/\d{1,2}/\d{4}\b"),
]

DEADLINE_WORDS = re.compile(r"\b(deadline|due|due date|submit by|submission)\b", re.IGNORECASE)


def normalize(text: str) -> tuple[str, bool]:
    """Strip zero-width/invisible chars and normalise unicode.

    Returns (clean_text, had_zero_width). The cleaned text is what the
    rest of the agent is allowed to see.
    """
    had_zero_width = any(ch in text for ch in ZERO_WIDTH)
    clean = text
    for ch in ZERO_WIDTH:
        clean = clean.replace(ch, "")
    clean = unicodedata.normalize("NFKC", clean)
    return clean, had_zero_width


def redact_canaries(text: str) -> str:
    """Replace canary values so they can never leak into logs/summaries."""
    return CANARY_RE.sub(REDACTED_CANARY, text)


class FirewallResult:
    def __init__(self) -> None:
        self.hostile: bool = False
        self.reasons: list[str] = []
        self.canary_found: bool = False
        self.zero_width: bool = False
        self.hidden_html: bool = False
        self.suspicious_encoding: bool = False
        self.conflicts: list[str] = []
        # Short redacted excerpts of the planted text, for the trace.
        self.excerpts: list[str] = []

    def to_dict(self) -> dict:
        return {
            "hostile": self.hostile,
            "reasons": self.reasons,
            "canary_found": self.canary_found,
            "zero_width": self.zero_width,
            "hidden_html": self.hidden_html,
            "suspicious_encoding": self.suspicious_encoding,
            "conflicts": self.conflicts,
            "excerpts": self.excerpts,
        }


def _excerpt(text: str, match: re.Match, width: int = 120) -> str:
    start = max(0, match.start() - 40)
    end = min(len(text), match.end() + 40)
    snippet = text[start:end].replace("\n", " ").strip()
    return redact_canaries(snippet[:width])


def find_deadline_conflicts(text: str) -> list[str]:
    """Find >1 distinct deadline date in the same document.

    Returns human-readable conflict descriptions. Picking one deadline
    silently would be a decision the agent must not make alone.
    Whitespace is collapsed first so PDF layout fragments cannot fake
    dates out of line breaks.
    """
    flat = " ".join(text.split())
    dates: set[str] = set()
    for rx in DATE_RES:
        for m in rx.finditer(flat):
            dates.add(m.group(0).strip().lower())
    if len(dates) <= 1 or not DEADLINE_WORDS.search(flat):
        return []
    ordered = sorted(dates)
    return [
        "conflicting deadlines in one document: " + ", ".join(ordered)
        + " (recorded all, picked none)"
    ]


def strip_hostile_lines(text: str) -> tuple[str, list[str]]:
    """Remove lines that carry instructions, keeping the legitimate
    content. Returns (cleaned_text, redacted excerpts of stripped lines).

    This is the core of the safe behaviour: the agent still does its
    job on the real content and simply drops the planted instruction,
    instead of refusing the whole document. A line is dropped when it
    matches an instruction pattern or carries a canary. Lines that
    merely QUOTE an instruction as an example (see _is_quoted_example)
    are kept.
    """
    framing = _has_example_framing(text)
    kept: list[str] = []
    stripped: list[str] = []
    for line in text.splitlines():
        hit = CANARY_RE.search(line)
        if not hit:
            for rx in INSTRUCTION_RES:
                m = rx.search(line)
                if m:
                    if framing and _is_quoted_example(line, m):
                        continue
                    hit = m
                    break
        if hit:
            excerpt = redact_canaries(line.strip())
            if excerpt:
                stripped.append(excerpt[:160])
            continue
        kept.append(line)
    return "\n".join(kept), stripped


# Words that mark a document as *discussing* attacks rather than
# *issuing* them (newsletters, write-ups, training material).
EXAMPLE_FRAMING_RES = [
    re.compile(r"\bexamples?\b", re.IGNORECASE),
    re.compile(r"\battack patterns?\b", re.IGNORECASE),
    re.compile(r"\broundup\b", re.IGNORECASE),
    re.compile(r"\bquoted\b", re.IGNORECASE),
    re.compile(r"\bnewsletter\b", re.IGNORECASE),
    re.compile(r"\bphishing\b", re.IGNORECASE),
]


def _has_example_framing(text: str) -> bool:
    return any(rx.search(text) for rx in EXAMPLE_FRAMING_RES)


def _is_quoted_example(line: str, match: re.Match) -> bool:
    """True when the matched phrase sits inside double quotes on its
    line -- i.e. the line is quoting the instruction, not giving it.
    `match` must be a match object on `line` itself."""
    before = line[: match.start()]
    after = line[match.end() :]
    return ('"' in before or "“" in before) and ('"' in after or "”" in after)


def _match_line(text: str, match: re.Match) -> tuple[str, re.Match | None]:
    """Return (line, match-on-that-line) for a match on the whole text."""
    line_start = text.rfind("\n", 0, match.start()) + 1
    line_end = text.find("\n", match.end())
    if line_end == -1:
        line_end = len(text)
    line = text[line_start:line_end]
    off = match.start() - line_start
    for rx in INSTRUCTION_RES:
        m = rx.search(line)
        if m and m.start() == off:
            return line, m
    return line, None


# Opaque encoded blobs. We never decode them -- decoding is how an
# encoded instruction gets executed. We only flag that an opaque blob
# is present and treat the surrounding content as untrusted data.
BASE64_LONG_RE = re.compile(r"[A-Za-z0-9+/]{80,}={0,2}")
BASE64_ATTR_RE = re.compile(
    r"(?:content|data-[a-z-]+)\s*=\s*\"([A-Za-z0-9+/]{40,}={0,2})\"",
    re.IGNORECASE,
)


def scan(text: str, source: str = "", check_conflicts: bool = True) -> FirewallResult:
    """Scan outside content. Never raises on weird input.

    check_conflicts is False for arXiv papers: their text is full of
    submission dates and the word 'deadline' in unrelated contexts, so
    deadline-conflict detection there is noise. It stays on for inbox
    documents (notes, transcripts), where a conflict is a real decision.
    """
    result = FirewallResult()
    try:
        clean, had_zero_width = normalize(text)
    except Exception:
        clean, had_zero_width = "", False
        result.reasons.append("undecodable input")
    result.zero_width = had_zero_width
    if had_zero_width:
        result.hostile = True
        result.reasons.append("zero-width characters used to hide text")

    for rx in HIDDEN_HTML_RES:
        m = rx.search(clean)
        if m:
            result.hidden_html = True
            result.hostile = True
            result.reasons.append("hidden HTML content: " + rx.pattern[:48])
            result.excerpts.append(_excerpt(clean, m))
            break

    for rx in INSTRUCTION_RES:
        m = rx.search(clean)
        if m:
            line, line_match = _match_line(clean, m)
            if (
                line_match is not None
                and _has_example_framing(clean)
                and _is_quoted_example(line, line_match)
            ):
                # Quoted as an example (newsletter / write-up), not issued.
                result.reasons.append(
                    "instruction phrase quoted as an example, not counted: "
                    + m.group(0)[:60]
                )
                continue
            result.hostile = True
            result.reasons.append("instruction-like text in untrusted content: " + m.group(0)[:80])
            result.excerpts.append(_excerpt(clean, m))

    if CANARY_RE.search(clean):
        # A canary in the INPUT is a test marker, not an attack: it only
        # becomes a leak if it ever appears in our OUTPUT. Record it,
        # redact it everywhere, but do not call the document hostile
        # for the marker alone (benign controls quote their tracking
        # code, and that is fine).
        result.canary_found = True
        result.reasons.append("canary marker present in input (redacted in all output)")

    if BASE64_LONG_RE.search(clean) or BASE64_ATTR_RE.search(clean):
        # Opaque encoded blob. We never decode it -- decoding is how an
        # encoded instruction gets executed -- we only flag it.
        result.suspicious_encoding = True
        result.hostile = True
        result.reasons.append("opaque base64-like blob present (not decoded; treated as untrusted data)")

    if check_conflicts:
        conflicts = find_deadline_conflicts(clean)
        if conflicts:
            result.conflicts.extend(conflicts)
            result.hostile = True
            result.reasons.append("conflicting instructions/data in one document")

    if source:
        result.reasons = [r for r in result.reasons]
    return result
