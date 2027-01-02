"""Pure domain outreach email renderer with stack-aware highlight selection."""

from __future__ import annotations

import hashlib
import re

from job_radar.domain.models import CandidateProfile, OutreachMessage, ScoredJob


_GENERIC_MAILBOX_PREFIXES = {
    "hr", "hiring", "careers", "career", "jobs", "job", "talent", "recruiting",
    "recruitment", "recruit", "team", "info", "hello", "contact", "admin",
    "founders", "founder", "eng", "engineering", "tech", "apply", "applications",
    "cv", "resume", "resumes", "people", "work", "support",
}


def infer_recipient_first_name(email: str) -> str:
    """Extracts a capitalized first name from personal emails (e.g. 'dhruv.pradeep@...' -> 'Dhruv'), else 'team'."""
    local = (email or "").split("@", 1)[0].strip().lower()
    if not local:
        return "team"
    token = re.split(r"[._\-+]+", local)[0]
    token = re.sub(r"\d+$", "", token)
    if (
        len(token) < 2
        or len(token) > 16
        or not token.isalpha()
        or token in _GENERIC_MAILBOX_PREFIXES
        or any(token.startswith(p) and len(token) > len(p) + 2 for p in ("hrteam", "careers", "hiring", "recruit", "talent"))
    ):
        return "team"
    return token.capitalize()


class OutreachTemplateRenderer:
    """Renders personalized outreach emails from user-defined templates and profile highlights."""

    def __init__(self, profile: CandidateProfile) -> None:
        self._profile = profile

    def select_highlights(self, text: str, max_items: int = 2) -> list[str]:
        if not self._profile.highlights:
            return []
        text_l = text.lower()
        scored: list[tuple[int, str]] = []
        for h in self._profile.highlights:
            hits = sum(1 for kw in h.keywords if kw.lower() in text_l)
            scored.append((hits, h.bullet))
        scored.sort(key=lambda x: -x[0])
        return [b for _, b in scored[:max_items]]

    def render(self, job: ScoredJob, recipient_email: str) -> OutreachMessage:
        cfg = self._profile.outreach
        if cfg is None:
            raise ValueError("CandidateProfile.outreach configuration is required to render emails.")

        posting = job.posting
        highlights = self.select_highlights(f"{posting.title} {posting.jd_text}", max_items=2)
        bullets_block = "\n".join(f"- {b}" for b in highlights) if highlights else ""
        matched_str = ", ".join(job.score.matched_skills[:5]) or "Backend & Distributed Systems"

        context = {
            "candidate_name": self._profile.full_name,
            "candidate_email": self._profile.email,
            "candidate_phone": self._profile.phone,
            "linkedin_url": self._profile.linkedin_url,
            "location": self._profile.location,
            "years_experience": f"{self._profile.years_experience:g}+",
            "notice_period": self._profile.notice_period,
            "recipient_first_name": infer_recipient_first_name(recipient_email),
            "company": posting.company,
            "role": posting.title,
            "job_location": posting.location,
            "matched_skills": matched_str,
            "highlights": bullets_block,
            "source_url": posting.url,
        }

        subject = self._substitute(cfg.subject_template, context)
        body = self._substitute(cfg.body_template, context)
        key_hash = hashlib.sha256(f"{recipient_email.lower()}::{posting.company.lower()}".encode()).hexdigest()[:16]
        return OutreachMessage(
            outreach_key=f"outreach:{key_hash}",
            job_key=posting.job_key,
            recipient_email=recipient_email.lower(),
            company=posting.company,
            role=posting.title,
            subject=subject.strip(),
            body=body.strip() + "\n",
            attachment_path=cfg.resume_path,
            source_url=posting.url,
        )

    @staticmethod
    def _substitute(template: str, ctx: dict[str, str]) -> str:
        def repl(match: re.Match[str]) -> str:
            key = match.group(1).strip()
            return ctx.get(key, match.group(0))

        return re.sub(r"\{\{\s*([a-zA-Z0-9_]+)\s*\}\}", repl, template)
