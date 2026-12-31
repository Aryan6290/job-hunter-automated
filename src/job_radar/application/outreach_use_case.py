"""OutreachUseCase — idempotent, rate-capped templated outreach for direct-email posts."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

from job_radar.domain.models import CandidateProfile, JobStatus, OutreachStatus
from job_radar.domain.policies import JobFilterPolicy
from job_radar.domain.ports import JobRepositoryPort, OutreachPort
from job_radar.domain.templates import OutreachTemplateRenderer


@dataclass(frozen=True, slots=True)
class OutreachResult:
    attempted: int
    sent_or_drafted: int
    skipped_duplicate: int
    skipped_cap: int
    failed: int
    details: tuple[str, ...]


class OutreachUseCase:
    """Delivers tailored outreach emails with strict idempotency & daily cap protection."""

    def __init__(
        self,
        profile: CandidateProfile,
        repo: JobRepositoryPort,
        outreach_port: OutreachPort,
    ) -> None:
        self._profile = profile
        self._repo = repo
        self._port = outreach_port
        self._renderer = OutreachTemplateRenderer(profile)

    def execute(self, *, dry_run: bool = False, limit: int | None = None) -> OutreachResult:
        cfg = self._profile.outreach
        if cfg is None:
            raise ValueError("Missing 'outreach' section in profile configuration.")

        now = dt.datetime.now(dt.timezone.utc)
        today_prefix = now.strftime("%Y-%m-%d")
        already_sent_today = self._repo.count_outreach_sent_today(today_prefix)
        remaining_budget = max(0, cfg.max_daily_sends - already_sent_today)
        if limit is not None:
            remaining_budget = min(remaining_budget, limit)

        jobs = self._repo.list_direct_email_jobs(min_score=cfg.min_score_to_send, limit=100)
        attempted = sent_or_drafted = skipped_dup = skipped_cap = failed = 0
        details: list[str] = []
        seen_in_run: set[str] = set()

        for job in jobs:
            clean_emails = JobFilterPolicy.extract_clean_emails(
                " ".join(job.posting.contact_emails),
                cfg.blocked_email_patterns,
            )
            if not clean_emails:
                continue
            recipient = clean_emails[0]

            if recipient in seen_in_run or self._repo.has_contacted_email(recipient):
                skipped_dup += 1
                continue
            seen_in_run.add(recipient)

            if remaining_budget <= 0:
                skipped_cap += 1
                continue

            msg = self._renderer.render(job, recipient)
            attempted += 1
            status, info = self._port.deliver(msg, dry_run=dry_run)

            if not dry_run:
                self._repo.record_outreach(msg, status, now.isoformat(), detail=info)
                if status == OutreachStatus.SENT:
                    self._repo.update_status(job.posting.job_key, JobStatus.SUBMITTED)
                elif status == OutreachStatus.DRAFTED:
                    self._repo.update_status(job.posting.job_key, JobStatus.FILLED)

            if status in (OutreachStatus.SENT, OutreachStatus.DRAFTED):
                sent_or_drafted += 1
                remaining_budget -= 1
            else:
                failed += 1
            details.append(f"[{status.value}] {recipient} ({job.posting.company}) — {info}")

        return OutreachResult(
            attempted=attempted,
            sent_or_drafted=sent_or_drafted,
            skipped_duplicate=skipped_dup,
            skipped_cap=skipped_cap,
            failed=failed,
            details=tuple(details),
        )
