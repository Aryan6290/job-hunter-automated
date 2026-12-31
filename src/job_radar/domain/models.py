"""Core domain entities and value objects (immutable, zero infrastructure dependencies)."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum


class JobStatus(StrEnum):
    NEW = "new"
    QUEUED = "queued"
    FILLED = "filled"
    SUBMITTED = "submitted"
    SKIPPED = "skipped"
    EXPIRED = "expired"


class OutreachChannel(StrEnum):
    ATS_FORM = "ats_form"
    DIRECT_EMAIL = "direct_email"
    SOCIAL_POST = "social_post"


class OutreachStatus(StrEnum):
    DRAFTED = "drafted"
    SENT = "sent"
    SKIPPED = "skipped"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class SkillRule:
    label: str
    pattern: str
    weight: int


@dataclass(frozen=True, slots=True)
class ExperienceHighlight:
    tag: str
    keywords: tuple[str, ...]
    bullet: str


@dataclass(frozen=True, slots=True)
class OutreachConfig:
    subject_template: str
    body_template: str
    resume_path: str = ""
    max_daily_sends: int = 10
    min_score_to_send: int = 65
    blocked_email_patterns: tuple[str, ...] = (
        "noreply@",
        "no-reply@",
        "donotreply@",
        "support@",
        "privacy@",
        "legal@",
        "example.com",
        "sentry.io",
    )


@dataclass(frozen=True, slots=True)
class CandidateProfile:
    full_name: str
    email: str
    phone: str
    linkedin_url: str
    location: str
    years_experience: float
    notice_period: str
    target_locations: tuple[str, ...]
    allow_global_remote: bool
    excluded_regions: tuple[str, ...]
    max_required_yoe: int
    min_score: int
    title_include_patterns: tuple[str, ...]
    title_exclude_patterns: tuple[str, ...]
    skill_rules: tuple[SkillRule, ...]
    highlights: tuple[ExperienceHighlight, ...] = ()
    outreach: OutreachConfig | None = None


@dataclass(frozen=True, slots=True)
class RawJobPosting:
    """Normalized posting produced by any JobSourcePort adapter before scoring."""

    source: str          # greenhouse | ashby | lever | workday | smartrecruiters | linkedin_guest | hackernews | serper_posts
    board_slug: str
    external_id: str
    company: str
    title: str
    location: str
    url: str
    jd_text: str = ""
    updated_at: str = ""
    tier: int = 2
    is_remote_hint: bool = False
    contact_emails: tuple[str, ...] = ()
    channel: OutreachChannel = OutreachChannel.ATS_FORM

    @property
    def job_key(self) -> str:
        return f"{self.source}:{self.board_slug}:{self.external_id}"


@dataclass(frozen=True, slots=True)
class ScoreBreakdown:
    total: int
    matched_skills: tuple[str, ...]
    yoe_min: int | None
    yoe_max: int | None
    yoe_raw: str
    loc_kind: str


@dataclass(frozen=True, slots=True)
class ScoredJob:
    posting: RawJobPosting
    score: ScoreBreakdown
    status: JobStatus = JobStatus.NEW
    first_seen_at: str = ""
    last_seen_at: str = ""


@dataclass(frozen=True, slots=True)
class OutreachMessage:
    outreach_key: str
    job_key: str
    recipient_email: str
    company: str
    role: str
    subject: str
    body: str
    attachment_path: str = ""
    source_url: str = ""


@dataclass(frozen=True, slots=True)
class BoardDescriptor:
    name: str
    ats: str
    slug: str
    tier: int = 2
    tags: tuple[str, ...] = ()
    # Workday-specific optional metadata
    tenant: str = ""
    wd: str = ""
    site: str = ""


@dataclass(frozen=True, slots=True)
class VcBoardDescriptor:
    """Descriptor for VC portfolio job boards powered by Consider or Getro."""

    name: str
    provider: str  # consider | getro
    base_url: str
    board_id: str  # Consider board slug (e.g. 'lightspeed') or Getro collection ID (e.g. '8672')
    tier: int = 1
    locations: tuple[str, ...] = ("India",)
    max_pages: int = 5


@dataclass(frozen=True, slots=True)
class ScanSummary:
    sources_ok: int
    sources_failed: int
    failed_labels: tuple[str, ...]
    candidates_inspected: int
    new_matches: tuple[ScoredJob, ...]
    total_active_queue: int
    scanned_at: str
    extra_notes: tuple[str, ...] = field(default_factory=tuple)
