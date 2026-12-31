"""Domain port interfaces (Dependency Inversion Principle via typing.Protocol)."""

from __future__ import annotations

from typing import Protocol

from job_radar.domain.models import (
    JobStatus,
    OutreachMessage,
    OutreachStatus,
    RawJobPosting,
    ScanSummary,
    ScoredJob,
)


class JobSourcePort(Protocol):
    """Fetches normalized job postings from one external provider/ATS."""

    @property
    def name(self) -> str: ...

    def fetch_postings(self) -> list[RawJobPosting]: ...

    def enrich_posting(self, posting: RawJobPosting) -> RawJobPosting: ...


class JobRepositoryPort(Protocol):
    """Persistence contract for jobs and idempotent outreach logs."""

    def get_existing_keys(self) -> set[str]: ...

    def touch_seen(self, job_key: str, seen_at: str, updated_at: str) -> None: ...

    def upsert_scored_job(self, job: ScoredJob) -> bool: ...

    def update_status(self, identifier: str, status: JobStatus) -> int: ...

    def list_active_jobs(self, max_yoe: int, min_score: int, limit: int = 100) -> list[ScoredJob]: ...

    def list_direct_email_jobs(self, min_score: int, limit: int = 50) -> list[ScoredJob]: ...

    def has_contacted_email(self, recipient_email: str) -> bool: ...

    def count_outreach_sent_today(self, today_iso_prefix: str) -> int: ...

    def record_outreach(
        self,
        msg: OutreachMessage,
        status: OutreachStatus,
        timestamp: str,
        detail: str = "",
    ) -> None: ...

    def stats(self) -> dict[str, int]: ...


class OutreachPort(Protocol):
    """Delivers or drafts an outreach email message (SMTP, .eml draft, Gmail API, etc.)."""

    @property
    def name(self) -> str: ...

    def deliver(self, message: OutreachMessage, dry_run: bool = False) -> tuple[OutreachStatus, str]: ...


class NotifierPort(Protocol):
    """Sends a scan digest notification (e.g., Discord, Slack, console)."""

    def notify(self, summary: ScanSummary) -> None: ...
