"""Pure domain policies: location eligibility, title filtering, YOE extraction, and email hygiene."""

from __future__ import annotations

import re
from dataclasses import dataclass

from job_radar.domain.models import CandidateProfile

EMAIL_RE = re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}")

REMOTE_EXACT_RE = re.compile(
    r"^\s*(?:"
    r"remote(?:\s*(?:[-–/]|in|\()\s*(?:global|worldwide|anywhere(?:\s+in\s+the\s+world)?|apac|asia|india|international)\s*\)?)?"
    r"|(?:global|worldwide|international)\s+remote"
    r"|global|worldwide|anywhere(?:\s+in\s+the\s+world)?|distributed|apac|asia"
    r")\s*$",
    re.I,
)

US_ONLY_JD_RE = re.compile(
    r"(must reside in the united states|authorized to work in the united states|"
    r"us work authorization|located in the u\.s\.|based in the united states|"
    r"within the united states|us citizens? only|remote\s*\(\s*us\s*\)|"
    r"remote\s*\(\s*usa\s*\)|us/canada only|americas only|north america only)",
    re.I,
)

YOE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"(\d{1,2})\s*(?:\+|plus)\s*years?\s+(?:of\s+)?(?:[\w/\-,]+\s+){0,5}"
        r"(?:experience|engineering|development|software|backend|industry|professional|working)",
        re.I,
    ),
    re.compile(r"(?:minimum|at least|requires?|with)\s+(\d{1,2})\s*(?:\+)?\s*years?", re.I),
    re.compile(
        r"(\d{1,2})\s*[-–to]+\s*(\d{1,2})\s*\+?\s*years?\s+(?:of\s+)?(?:[\w/\-,]+\s+){0,4}"
        r"(?:experience|engineering|development|software|backend|industry|professional)",
        re.I,
    ),
    re.compile(r"(\d{1,2})\s*\+\s*years?", re.I),
)

COMPANY_HISTORY_CTX_RE = re.compile(
    r"in business|founded|history|over \d+ years|last \d+ years|next \d+ years|for \d+ years",
    re.I,
)


@dataclass(frozen=True, slots=True)
class ExperienceBounds:
    yoe_min: int | None
    yoe_max: int | None
    raw: str


class JobFilterPolicy:
    """Stateless domain policy compiled from a CandidateProfile."""

    def __init__(self, profile: CandidateProfile) -> None:
        self._profile = profile
        loc_terms = "|".join(re.escape(x) for x in profile.target_locations)
        self._target_loc_re = re.compile(rf"\b({loc_terms})\b", re.I) if loc_terms else None

        excl_terms = "|".join(re.escape(x) for x in profile.excluded_regions)
        us_state_suffix = (
            r",\s*(AL|AK|AZ|AR|CA|CO|CT|DE|FL|GA|HI|ID|IL|IN|IA|KS|KY|LA|ME|MD|MA|MI|MN|MS|MO|"
            r"MT|NE|NV|NH|NJ|NM|NY|NC|ND|OH|OK|OR|PA|RI|SC|SD|TN|TX|UT|VT|VA|WA|WV|WI|WY|DC)\b"
        )
        self._excluded_loc_re = (
            re.compile(rf"(\b({excl_terms})\b|{us_state_suffix})", re.I)
            if excl_terms
            else re.compile(us_state_suffix)
        )

        inc = "|".join(profile.title_include_patterns)
        exc = "|".join(profile.title_exclude_patterns)
        self._title_inc_re = re.compile(rf"\b({inc})\b", re.I) if inc else None
        self._title_exc_re = re.compile(rf"\b({exc})\b", re.I) if exc else None

    def match_location(self, location: str, is_remote_hint: bool = False) -> tuple[bool, str]:
        loc = (location or "").strip()
        if self._target_loc_re and self._target_loc_re.search(loc):
            return True, "target_region"
        if self._profile.allow_global_remote and not self._excluded_loc_re.search(loc):
            if REMOTE_EXACT_RE.search(loc):
                return True, "remote"
            if is_remote_hint and (not loc or REMOTE_EXACT_RE.search(loc)):
                return True, "remote"
        return False, ""

    def match_title(self, title: str) -> bool:
        if not title:
            return False
        if self._title_exc_re and self._title_exc_re.search(title):
            return False
        if self._title_inc_re:
            return bool(self._title_inc_re.search(title))
        return True

    def is_region_blocked_in_jd(self, loc_kind: str, jd_text: str) -> bool:
        return loc_kind == "remote" and bool(US_ONLY_JD_RE.search(jd_text or ""))

    def is_yoe_acceptable(self, yoe_min: int | None) -> bool:
        if yoe_min is None:
            return True
        return yoe_min <= self._profile.max_required_yoe

    @staticmethod
    def parse_yoe(text: str) -> ExperienceBounds:
        if not text:
            return ExperienceBounds(None, None, "")
        mins: list[int] = []
        maxs: list[int] = []
        raws: list[str] = []
        for pat in YOE_PATTERNS:
            for m in pat.finditer(text):
                groups = [g for g in m.groups() if g and g.isdigit()]
                if not groups:
                    continue
                lo = int(groups[0])
                hi = int(groups[1]) if len(groups) > 1 else None
                if lo > 20 or (hi and hi > 25):
                    continue
                ctx = text[max(0, m.start() - 35) : min(len(text), m.end() + 35)]
                if COMPANY_HISTORY_CTX_RE.search(ctx):
                    continue
                mins.append(lo)
                if hi:
                    maxs.append(hi)
                raws.append(m.group(0).strip()[:45])
                if len(raws) >= 4:
                    break
            if mins:
                break
        if not mins:
            return ExperienceBounds(None, None, "")
        return ExperienceBounds(
            yoe_min=min(mins),
            yoe_max=max(maxs) if maxs else None,
            raw="; ".join(dict.fromkeys(raws[:2])),
        )

    @staticmethod
    def extract_clean_emails(text: str, blocked_patterns: tuple[str, ...]) -> tuple[str, ...]:
        seen: list[str] = []
        for raw in EMAIL_RE.findall(text or ""):
            addr = raw.strip().lower().rstrip(".,;:")
            if any(b in addr for b in blocked_patterns):
                continue
            if addr not in seen:
                seen.append(addr)
        return tuple(seen)
