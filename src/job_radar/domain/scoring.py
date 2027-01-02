"""Pure domain resume-to-job match scorer."""

from __future__ import annotations

import re

from job_radar.domain.models import CandidateProfile, RawJobPosting, ScoreBreakdown
from job_radar.domain.policies import JobFilterPolicy

FOREIGN_CURRENCY_RE = re.compile(
    r"(?:\b(USD|GBP|EUR|AED|CHF|SGD)\b|\$\s*\d{2,3}[,.]?\d{0,3}\s*(?:k|K|/yr|/year|per year|usd)?|"
    r"£\s*\d{2,3}[,.]?\d{0,3}|€\s*\d{2,3}[,.]?\d{0,3}|AED\s*\d{2,3})",
)


class WeightedJobScorer:
    """Computes a transparent 0-100 fit score for a posting against a CandidateProfile."""

    def __init__(self, profile: CandidateProfile) -> None:
        self._profile = profile
        self._compiled_rules = [
            (r.label, re.compile(r.pattern, re.I), r.weight) for r in profile.skill_rules
        ]
        self._primary_city_re = (
            re.compile(rf"\b({re.escape(profile.target_locations[0])})\b", re.I)
            if profile.target_locations
            else None
        )
        self._role_boost_re = re.compile(
            r"\b(sde[\s-]*2|sde[\s-]*ii|software engineer\s*(ii|2)|backend|"
            r"solutions? engineer|solutions? architect|forward deployed|founding engineer)\b",
            re.I,
        )

    def score(self, posting: RawJobPosting, loc_kind: str) -> ScoreBreakdown:
        bounds = JobFilterPolicy.parse_yoe(posting.jd_text)
        combined = f"{posting.title} {posting.jd_text}"

        points = 15 if posting.tier == 1 else 8
        matched: list[str] = []
        for label, pat, weight in self._compiled_rules:
            if pat.search(combined):
                points += weight
                matched.append(label)

        if self._primary_city_re and self._primary_city_re.search(posting.location):
            points += 10
        elif loc_kind == "target_region":
            points += 6
        elif loc_kind == "remote":
            points += 5

        yoe_min = bounds.yoe_min
        cand_yoe = self._profile.years_experience
        if yoe_min is not None:
            if max(1, int(cand_yoe) - 2) <= yoe_min <= int(cand_yoe) + 1:
                points += 14
            elif yoe_min == int(cand_yoe) + 2:
                points += 4
            elif yoe_min == int(cand_yoe) + 3:
                points -= 10
            elif yoe_min >= int(cand_yoe) + 4:
                points -= 35
        else:
            points += 4

        if self._role_boost_re.search(posting.title):
            points += 8

        if loc_kind == "remote" and FOREIGN_CURRENCY_RE.search(posting.jd_text or ""):
            points += 6
            matched.append("Foreign Currency")

        clamped = max(0, min(100, points))
        return ScoreBreakdown(
            total=clamped,
            matched_skills=tuple(matched),
            yoe_min=bounds.yoe_min,
            yoe_max=bounds.yoe_max,
            yoe_raw=bounds.raw,
            loc_kind=loc_kind,
        )
