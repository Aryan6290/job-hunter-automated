"""FounderOutreachUseCase — bounce-safe, rate-capped personalized founder outreach."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from pathlib import Path

from job_radar.domain.founder_outreach import FounderLead, render_founder_email
from job_radar.domain.models import CandidateProfile, OutreachStatus
from job_radar.domain.ports import JobRepositoryPort, OutreachPort


@dataclass(frozen=True, slots=True)
class FounderOutreachResult:
    leads_inspected: int
    mx_verified_with_email: int
    processed: int
    skipped_duplicate: int
    skipped_cap: int
    failed: int
    queue_markdown_path: Path | None
    details: tuple[str, ...]


class FounderOutreachUseCase:
    """Generates reviewable founder outreach queues or sends rate-capped SMTP emails."""

    def __init__(
        self,
        profile: CandidateProfile,
        repo: JobRepositoryPort,
        outreach_port: OutreachPort,
    ) -> None:
        self._profile = profile
        self._repo = repo
        self._port = outreach_port

    def execute(
        self,
        leads: list[FounderLead],
        *,
        queue_md_path: Path | None = None,
        dry_run: bool = False,
        limit: int = 5,
    ) -> FounderOutreachResult:
        cfg = self._profile.outreach
        max_cap = min(limit, cfg.max_daily_sends if cfg else limit)
        now = dt.datetime.now(dt.timezone.utc)
        today_prefix = now.strftime("%Y-%m-%d")
        already_sent = self._repo.count_outreach_sent_today(today_prefix)
        remaining = max(0, max_cap - already_sent) if self._port.name == "smtp" else max_cap

        mx_with_email = 0
        processed = skipped_dup = skipped_cap = failed = 0
        details: list[str] = []
        seen_domains: set[str] = set()
        queue_rows: list[str] = []

        for lead in leads:
            if not (lead.mx_valid and lead.contact_email):
                continue
            mx_with_email += 1

            if lead.domain in seen_domains or self._repo.has_contacted_email(lead.contact_email):
                skipped_dup += 1
                continue
            seen_domains.add(lead.domain)

            if remaining <= 0:
                skipped_cap += 1
                continue

            msg = render_founder_email(self._profile, lead)
            status, info = self._port.deliver(msg, dry_run=dry_run)

            if not dry_run and self._port.name == "smtp":
                self._repo.record_outreach(msg, status, now.isoformat(), detail=info)

            if status in (OutreachStatus.SENT, OutreachStatus.DRAFTED):
                processed += 1
                remaining -= 1
                queue_rows.append(
                    f"| **{lead.company}** | {lead.stage} ({lead.team_size or '?'} ppl) | {lead.region} ({lead.currency_hint}) "
                    f"| `{lead.contact_email}` ({lead.email_source}) | {lead.one_liner[:80].replace('|', '·')} | {lead.source_url} |"
                )
            else:
                failed += 1
            details.append(f"[{status.value}] {lead.contact_email} ({lead.company} · {lead.region}) — {info}")

        if queue_md_path and queue_rows:
            queue_md_path.parent.mkdir(parents=True, exist_ok=True)
            lines = [
                f"# Global Fintech Founder Outreach Queue ({dt.datetime.now().strftime('%Y-%m-%d %H:%M')})",
                f"- **Mode:** `{self._port.name}` | **Dry run:** `{dry_run}` | **Prepared:** {processed}",
                "",
                "| Startup | Stage | Region / Currency | Verified Email | One-Liner | Link |",
                "|---|---|---|---|---|---|",
                *queue_rows,
                "",
            ]
            queue_md_path.write_text("\n".join(lines), encoding="utf-8")

        return FounderOutreachResult(
            leads_inspected=len(leads),
            mx_verified_with_email=mx_with_email,
            processed=processed,
            skipped_duplicate=skipped_dup,
            skipped_cap=skipped_cap,
            failed=failed,
            queue_markdown_path=queue_md_path if queue_rows else None,
            details=tuple(details),
        )
