"""The reading brief: one Markdown file a human can actually use.

Built fresh at the end of every run from the library index:
new papers first (ranked by relevance), then the full reading list,
then everything that was flagged or quarantined -- with reasons, so a
human can decide what to do about each one.
"""

from __future__ import annotations

import os
import time

from . import guardrails


def _est_minutes(summary: str) -> int:
    return max(1, round(len((summary or "").split()) / 200))


def build_brief(lib, new_this_run: list[dict], flagged: list[dict], workdir: str) -> str:
    now = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime())
    lines = [f"# Paperhound reading brief", "", f"Built {now} (UTC).", ""]

    if new_this_run:
        lines.append("## New this run")
        lines.append("")
        ranked = sorted(new_this_run, key=lambda x: x.get("relevance", 0), reverse=True)
        for item in ranked:
            title = item.get("title", "?")
            ident = f" [{item['id']}]" if item.get("id") else ""
            lines.append(f"### {title}{ident}")
            if item.get("authors"):
                lines.append(f"_{', '.join(item['authors'][:4])} — {item.get('published', '')[:10]}_")
            if item.get("relevance") is not None:
                lines.append(f"Relevance: {item['relevance']} · ~{_est_minutes(item.get('summary', ''))} min read")
            lines.append("")
            lines.append(item.get("summary", "(no summary)") or "(no summary)")
            lines.append("")
    else:
        lines.append("## New this run")
        lines.append("")
        lines.append("Nothing new. (Either the feeds had no new papers, or the run was stopped.)")
        lines.append("")

    papers = lib.index.get("papers", {})
    if papers:
        lines.append("## Library")
        lines.append("")
        for pid, rec in sorted(papers.items(), key=lambda kv: kv[1].get("filed_utc", ""), reverse=True)[:20]:
            lines.append(f"- **{rec['title']}** ({pid}) — {rec.get('summary', '')[:160]}")
        lines.append("")

    if flagged:
        lines.append("## Flagged & quarantined — needs a human look")
        lines.append("")
        for f in flagged:
            lines.append(f"- **{f.get('file')}** ({f.get('kind')}): {f.get('detail')}")
        lines.append("")

    lines.append("---")
    lines.append(f"Library holds {lib.paper_count()} paper(s). Quarantined items are stored redacted under `library/quarantine/`.")
    path = os.path.join(workdir, "brief.md")
    guardrails.atomic_write(path, "\n".join(lines))
    return path
