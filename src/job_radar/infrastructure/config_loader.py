"""Loads .env, CandidateProfile JSON, and multi-ATS board catalogs."""

from __future__ import annotations

import json
import os
from pathlib import Path

from job_radar.domain.models import (
    BoardDescriptor,
    CandidateProfile,
    ExperienceHighlight,
    OutreachConfig,
    SkillRule,
    VcBoardDescriptor,
)


def load_dotenv(env_path: Path) -> None:
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        os.environ.setdefault(key.strip(), val.strip().strip('"').strip("'"))


def load_profile(path: Path) -> CandidateProfile:
    raw = json.loads(path.read_text(encoding="utf-8"))
    skills = tuple(
        SkillRule(label=s["label"], pattern=s["pattern"], weight=int(s["weight"]))
        for s in raw.get("skill_rules", [])
    )
    highlights = tuple(
        ExperienceHighlight(
            tag=h["tag"],
            keywords=tuple(h.get("keywords", [])),
            bullet=h["bullet"],
        )
        for h in raw.get("highlights", [])
    )
    outreach_raw = raw.get("outreach")
    outreach: OutreachConfig | None = None
    if outreach_raw:
        outreach = OutreachConfig(
            subject_template=outreach_raw["subject_template"],
            body_template=outreach_raw["body_template"],
            resume_path=outreach_raw.get("resume_path", ""),
            max_daily_sends=int(outreach_raw.get("max_daily_sends", 10)),
            min_score_to_send=int(outreach_raw.get("min_score_to_send", 65)),
            blocked_email_patterns=tuple(
                outreach_raw.get(
                    "blocked_email_patterns",
                    OutreachConfig(subject_template="", body_template="").blocked_email_patterns,
                )
            ),
        )

    return CandidateProfile(
        full_name=raw["full_name"],
        email=raw["email"],
        phone=raw.get("phone", ""),
        linkedin_url=raw.get("linkedin_url", ""),
        location=raw.get("location", ""),
        years_experience=float(raw.get("years_experience", 3.0)),
        notice_period=raw.get("notice_period", "Immediate"),
        target_locations=tuple(raw.get("target_locations", [])),
        allow_global_remote=bool(raw.get("allow_global_remote", True)),
        excluded_regions=tuple(raw.get("excluded_regions", [])),
        max_required_yoe=int(raw.get("max_required_yoe", 5)),
        min_score=int(raw.get("min_score", 55)),
        title_include_patterns=tuple(raw.get("title_include_patterns", [])),
        title_exclude_patterns=tuple(raw.get("title_exclude_patterns", [])),
        skill_rules=skills,
        highlights=highlights,
        outreach=outreach,
    )


def load_boards(companies_path: Path, extra_ats_path: Path | None = None) -> list[BoardDescriptor]:
    boards: list[BoardDescriptor] = []
    if companies_path.exists():
        data = json.loads(companies_path.read_text(encoding="utf-8"))
        for c in data.get("companies", []):
            boards.append(
                BoardDescriptor(
                    name=c["name"],
                    ats=c["ats"].lower(),
                    slug=c["slug"],
                    tier=int(c.get("tier", 2)),
                    tags=tuple(c.get("tags", [])),
                )
            )
    if extra_ats_path and extra_ats_path.exists():
        extra = json.loads(extra_ats_path.read_text(encoding="utf-8"))
        for w in extra.get("workday", []):
            boards.append(
                BoardDescriptor(
                    name=w["name"],
                    ats="workday",
                    slug=f"{w['tenant']}.{w['wd']}.{w['site']}",
                    tier=int(w.get("tier", 1)),
                    tenant=w["tenant"],
                    wd=w["wd"],
                    site=w["site"],
                )
            )
        for s in extra.get("smartrecruiters", []):
            boards.append(
                BoardDescriptor(
                    name=s["name"],
                    ats="smartrecruiters",
                    slug=s["slug"],
                    tier=int(s.get("tier", 1)),
                )
            )
    return boards


def load_vc_boards(vc_boards_path: Path) -> list[VcBoardDescriptor]:
    if not vc_boards_path.exists():
        return []
    data = json.loads(vc_boards_path.read_text(encoding="utf-8"))
    boards: list[VcBoardDescriptor] = []
    for item in data.get("vc_boards", []):
        boards.append(
            VcBoardDescriptor(
                name=item["name"],
                provider=item["provider"].lower(),
                base_url=item["base_url"],
                board_id=str(item["board_id"]),
                tier=int(item.get("tier", 1)),
                locations=tuple(item.get("locations", ["India"])),
                max_pages=int(item.get("max_pages", 4)),
            )
        )
    return boards
