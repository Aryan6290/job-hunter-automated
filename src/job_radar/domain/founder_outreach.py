"""Pure domain logic for global high-currency founder outreach & payments-focused personalization."""

from __future__ import annotations

import hashlib
import re
import urllib.parse
from dataclasses import dataclass

from job_radar.domain.models import CandidateProfile, OutreachMessage
from job_radar.domain.templates import infer_recipient_first_name

_REGION_RULES: tuple[tuple[str, str, str, re.Pattern[str]], ...] = (
    (
        "UAE / Dubai",
        "AED / USD",
        "only 1.5h ahead of Dubai (full workday overlap)",
        re.compile(r"\b(dubai|abu dhabi|uae|united arab emirates|mena|riyadh|saudi)\b", re.I),
    ),
    (
        "UK",
        "GBP / USD",
        "4.5–5.5h live overlap with London business hours",
        re.compile(r"\b(london|united kingdom|\buk\b|england|manchester|edinburgh|cambridge)\b", re.I),
    ),
    (
        "Europe",
        "EUR / USD",
        "4.5–5.5h live overlap with CET business hours",
        re.compile(
            r"\b(berlin|munich|germany|paris|france|amsterdam|netherlands|stockholm|sweden|"
            r"zurich|switzerland|dublin|ireland|madrid|barcelona|spain|lisbon|portugal|europe|eu\b|estonia)\b",
            re.I,
        ),
    ),
    (
        "Australia",
        "AUD / USD",
        "4.5–5.5h live overlap with Sydney/Melbourne hours",
        re.compile(r"\b(sydney|melbourne|brisbane|australia|auckland|new zealand)\b", re.I),
    ),
    (
        "Canada",
        "CAD / USD",
        "3–4h daily overlap with EST mornings",
        re.compile(r"\b(toronto|vancouver|montreal|waterloo|ottawa|canada)\b", re.I),
    ),
    (
        "US",
        "USD",
        "3–4h daily overlap with US East Coast mornings",
        re.compile(
            r"\b(usa|united states|san francisco|new york|nyc|austin|seattle|boston|chicago|miami|los angeles|silicon valley|palo alto)\b",
            re.I,
        ),
    ),
)

_FINTECH_SIGNAL_RE = re.compile(
    r"\b(payment|payments|fintech|billing|subscription|recurring|reconciliation|ledger|treasury|"
    r"remittance|cross[- ]border|stablecoin|crypto|fx\b|payout|checkout|bnpl|invoic|payroll|"
    r"banking|card issuing|merchant|acquiring|settlement|wallet|psp|open banking|fraud|kyc)\b",
    re.I,
)
_EXCLUDED_STARTUP_RE = re.compile(
    r"\b(biotech|therapeutics|hardware|robotics|defense|military|aerospace|real estate agent|"
    r"nonprofit|climate hardware|battery|mining|us federal|govtech)\b",
    re.I,
)


@dataclass(frozen=True, slots=True)
class FounderLead:
    company: str
    domain: str
    website: str
    region: str
    currency_hint: str
    overlap_note: str
    stage: str
    team_size: int | None
    one_liner: str
    product_context: str
    founder_name: str
    contact_email: str
    email_source: str  # public_page | inferred_founders | inferred_founder_name
    mx_valid: bool
    source: str        # yc_fintech | serper_funding
    source_url: str


def extract_domain(website: str) -> str:
    raw = (website or "").strip()
    if not raw:
        return ""
    if "://" not in raw:
        raw = "https://" + raw
    host = urllib.parse.urlparse(raw).netloc.lower().strip()
    if host.startswith("www."):
        host = host[4:]
    return host.split(":")[0]


def classify_region_and_overlap(location_text: str) -> tuple[str, str, str]:
    loc = (location_text or "").strip()
    for region, currency, overlap, pat in _REGION_RULES:
        if pat.search(loc):
            return region, currency, overlap
    return (
        "Global Remote",
        "USD / EUR / GBP",
        "flexible async + 4–5h overlap with UAE, UK/EU, and US-East",
    )


def is_payments_fintech_startup(text: str, team_size: int | None, max_team_size: int = 50) -> bool:
    if team_size is not None and team_size > max_team_size:
        return False
    if _EXCLUDED_STARTUP_RE.search(text or ""):
        return False
    return bool(_FINTECH_SIGNAL_RE.search(text or ""))


def build_payments_angle(one_liner: str, product_context: str) -> tuple[str, str]:
    """Returns (subject_focus, tailored_hook_sentence) grounded in the startup's actual domain."""
    combined = f"{one_liner} {product_context}".lower()
    if any(k in combined for k in ("cross-border", "cross border", "remittance", "stablecoin", "fx", "treasury", "payout", "settlement")):
        return (
            "Payments & Reconciliation",
            "Multi-rail payment routing, S2S timeout handling, and keeping ledgers reconciled across gateways and bank settlements get tricky fast as volume scales.",
        )
    if any(k in combined for k in ("billing", "subscription", "recurring", "invoic", "checkout", "bnpl", "merchant")):
        return (
            "Billing & Payments Backend",
            "Scaling recurring billing, idempotent webhook pipelines, and automated retry/recovery flows across payment gateways is where subtle revenue leaks usually hide.",
        )
    if any(k in combined for k in ("ai", "agent", "llm", "fraud", "kyc", "compliance", "identity", "security")):
        return (
            "Payments & AI Backend",
            "Combining rock-solid money-movement/IAM backends with deterministic, human-in-the-loop AI operations workflows is right in my wheelhouse.",
        )
    return (
        "Payments Backend",
        "Building fault-tolerant payment integrations, idempotent webhooks, and automated reconciliation cleanly from early stage saves massive operational pain later.",
    )


def render_founder_email(profile: CandidateProfile, lead: FounderLead) -> OutreachMessage:
    """Renders a crisp, peer-level founder email with bolded Markdown for HTML/plain MIME delivery."""
    focus, hook = build_payments_angle(lead.one_liner, lead.product_context)
    first_name = ""
    if lead.founder_name:
        first_name = lead.founder_name.strip().split()[0].capitalize()
    if not first_name:
        first_name = infer_recipient_first_name(lead.contact_email)
    greeting = f"Hi {first_name}," if first_name != "team" else f"Hi {lead.company} team,"

    summary_clause = lead.one_liner.strip().rstrip(".")
    opener = (
        f"Came across **{lead.company}** ({summary_clause}) and wanted to reach out directly. {hook}"
        if summary_clause
        else f"Came across **{lead.company}** and wanted to reach out directly. {hook}"
    )

    subject = f"{focus} Engineer | Remote ({lead.region}) | {profile.years_experience:g}+ YOE — {profile.full_name}"
    bullets = "\n".join(f"- {h.bullet}" for h in profile.highlights[:3])
    highlights_section = f"Relevant production work:\n{bullets}\n\n" if bullets else ""
    body = (
        f"{greeting}\n\n"
        f"{opener}\n\n"
        f"I'm a Backend Engineer (**{profile.years_experience:g}+ YOE**), available **{profile.notice_period}** "
        f"as a full-time remote **B2B contractor** (Deel / direct invoice) with **{lead.overlap_note}**.\n\n"
        f"{highlights_section}"
        f"I've attached my resume (LinkedIn: {profile.linkedin_url}). If you're looking for an early backend engineer "
        f"who can own payments/billing or distributed systems infrastructure from day 1, happy to hop on a quick 15-min call.\n\n"
        f"Best regards,\n"
        f"**{profile.full_name}**\n"
        f"Contact: {profile.phone}\n"
    )

    key_hash = hashlib.sha256(f"founder::{lead.domain.lower()}::{lead.contact_email.lower()}".encode()).hexdigest()[:16]
    resume_path = profile.outreach.resume_path if profile.outreach else ""
    return OutreachMessage(
        outreach_key=f"founder:{key_hash}",
        job_key=f"founder:{lead.source}:{lead.domain}",
        recipient_email=lead.contact_email.lower(),
        company=lead.company,
        role=f"Founding / Early {focus} Engineer",
        subject=subject,
        body=body,
        attachment_path=resume_path,
        source_url=lead.source_url or lead.website,
    )
