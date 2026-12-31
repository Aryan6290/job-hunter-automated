"""Shared test fixtures for job-radar unit tests."""

from __future__ import annotations

from job_radar.domain.models import (
    CandidateProfile,
    ExperienceHighlight,
    OutreachConfig,
    SkillRule,
)


def make_profile(*, max_daily_sends: int = 10, resume_path: str = "") -> CandidateProfile:
    return CandidateProfile(
        full_name="Jane Doe",
        email="jane.doe@example.com",
        phone="+91-9999999999",
        linkedin_url="https://www.linkedin.com/in/janedoe/",
        location="Bengaluru, India",
        years_experience=3.5,
        notice_period="Immediate",
        target_locations=("bengaluru", "bangalore", "india", "hyderabad"),
        allow_global_remote=True,
        excluded_regions=(
            "us",
            "usa",
            "united states",
            "north america",
            "canada",
            "emea",
            "uk",
            "europe",
            "warsaw",
            "san francisco",
        ),
        max_required_yoe=5,
        min_score=55,
        title_include_patterns=(
            "software engineer",
            "sde",
            "backend",
            "solutions? engineer",
            "founding engineer",
            "ai engineer",
        ),
        title_exclude_patterns=(
            "intern",
            "staff",
            "principal",
            "manager",
            "sdet",
            "in test",
            "devops",
            "site reliability",
            r"sre\b",
            "frontend",
        ),
        skill_rules=(
            SkillRule("Java/Spring", r"\b(java|spring boot)\b", 10),
            SkillRule("Go", r"\b(golang|go)\b", 10),
            SkillRule("Python", r"\b(python|django|fastapi)\b", 9),
            SkillRule("Payments", r"\b(payment|upi|fintech|reconciliation)\b", 12),
            SkillRule("IAM", r"\b(iam|oauth|oidc|cloud security)\b", 10),
            SkillRule("AI/MCP", r"\b(mcp|agentic|llm|langchain)\b", 10),
        ),
        highlights=(
            ExperienceHighlight(
                tag="payments",
                keywords=("payment", "fintech", "upi", "java", "spring", "reconciliation"),
                bullet="Built recurring payments engine in Java/Spring Boot with multi-gateway reconciliation.",
            ),
            ExperienceHighlight(
                tag="iam",
                keywords=("go", "golang", "iam", "security", "aws", "terraform", "kafka"),
                bullet="Built Go/Kafka cloud IAM inventory service with Temporal and Terraform.",
            ),
            ExperienceHighlight(
                tag="ai",
                keywords=("ai", "llm", "mcp", "agent", "python", "fastapi"),
                bullet="Shipped a 15-tool MCP server and hybrid BM25 + graph retrieval workflow.",
            ),
        ),
        outreach=OutreachConfig(
            subject_template="{{role}} — {{candidate_name}} ({{years_experience}} YOE)",
            body_template=(
                "Hi {{company}} team,\n\n"
                "Applying for {{role}} ({{matched_skills}}).\n"
                "{{highlights}}\n\n"
                "LinkedIn: {{linkedin_url}}\n"
                "Notice: {{notice_period}}"
            ),
            resume_path=resume_path,
            max_daily_sends=max_daily_sends,
            min_score_to_send=60,
        ),
    )
