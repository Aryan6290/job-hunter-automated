"""ReportUseCase — renders Markdown and JSON match digests."""

from __future__ import annotations

import json
from pathlib import Path

from job_radar.domain.models import ScanSummary, ScoredJob


class ReportRenderer:
    @staticmethod
    def to_markdown(summary: ScanSummary, active_queue: list[ScoredJob]) -> str:
        lines = [
            f"# Job Radar Daily Report ({summary.scanned_at})",
            "",
            f"- **Sources scanned:** {summary.sources_ok} ok / {summary.sources_ok + summary.sources_failed} total"
            + (f" ({summary.sources_failed} failed)" if summary.sources_failed else ""),
            f"- **Candidates inspected:** {summary.candidates_inspected}",
            f"- **Brand-new qualifying matches:** {len(summary.new_matches)}",
            f"- **Total active unapplied queue:** {summary.total_active_queue}",
            "",
            "---",
            "",
            "## Brand-New Matches (This Run)",
            "",
        ]
        if summary.new_matches:
            lines += [
                "| Score | Company | Role | Location | YOE | Signals | Source | Direct URL |",
                "|---:|---|---|---|---|---|---|---|",
            ]
            for j in summary.new_matches[:50]:
                yoe = f"{j.score.yoe_min}+ yrs" if j.score.yoe_min is not None else "Not stated"
                skills = ", ".join(j.score.matched_skills[:6])
                title = j.posting.title.replace("|", "·")
                lines.append(
                    f"| **{j.score.total}** | **{j.posting.company}** | {title} | {j.posting.location} "
                    f"| {yoe} | {skills} | {j.posting.source} | {j.posting.url} |"
                )
        else:
            lines.append("_No brand-new qualifying matches since the previous scan._")

        lines += [
            "",
            "---",
            "",
            "## Top Active Unapplied Queue",
            "",
            "| Score | Company | Role | Location | YOE | Signals | Source | Direct URL |",
            "|---:|---|---|---|---|---|---|---|",
        ]
        for j in active_queue[:60]:
            yoe = f"{j.score.yoe_min}+ yrs" if j.score.yoe_min is not None else "Not stated"
            skills = ", ".join(j.score.matched_skills[:6])
            title = j.posting.title.replace("|", "·")
            lines.append(
                f"| **{j.score.total}** | **{j.posting.company}** | {title} | {j.posting.location} "
                f"| {yoe} | {skills} | {j.posting.source} | {j.posting.url} |"
            )

        return "\n".join(lines) + "\n"

    @staticmethod
    def write_markdown(path: Path, summary: ScanSummary, active_queue: list[ScoredJob]) -> None:
        path.write_text(ReportRenderer.to_markdown(summary, active_queue), encoding="utf-8")

    @staticmethod
    def to_json(summary: ScanSummary) -> str:
        payload = {
            "scanned_at": summary.scanned_at,
            "sources_ok": summary.sources_ok,
            "sources_failed": summary.sources_failed,
            "new_matches": [
                {
                    "job_key": j.posting.job_key,
                    "score": j.score.total,
                    "company": j.posting.company,
                    "title": j.posting.title,
                    "location": j.posting.location,
                    "yoe_min": j.score.yoe_min,
                    "matched_skills": list(j.score.matched_skills),
                    "source": j.posting.source,
                    "url": j.posting.url,
                    "contact_emails": list(j.posting.contact_emails),
                }
                for j in summary.new_matches
            ],
        }
        return json.dumps(payload, indent=2)
