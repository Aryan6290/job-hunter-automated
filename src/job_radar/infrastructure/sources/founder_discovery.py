"""Discovery, homepage contact enrichment, and DNS MX validation for global fintech founders."""

from __future__ import annotations

import concurrent.futures
import html
import re
import subprocess
from dataclasses import replace

from job_radar.domain.founder_outreach import (
    FounderLead,
    classify_region_and_overlap,
    extract_domain,
    is_payments_fintech_startup,
)
from job_radar.domain.policies import JobFilterPolicy
from job_radar.infrastructure.http_client import ResilientHttpClient

_META_DESC_RE = re.compile(
    r'<meta[^>]+(?:name|property)=["\'](?:description|og:description)["\'][^>]+content=["\']([^"\']+)["\']',
    re.I,
)
_BATCH_YEAR_RE = re.compile(r"(202[2-7])")
_NOISE_EMAIL_DOMAINS = (
    "sentry.io",
    "w3.org",
    "schema.org",
    "example.com",
    "ycombinator.com",
    "google.com",
    "cloudflare.com",
    "wixpress.com",
    "gravatar.com",
    "github.com",
    "linkedin.com",
    "twitter.com",
    "x.com",
    "vercel.com",
    "netlify.com",
    "wordpress.org",
    "stripe.com",
)
_BLOCKED_MAILBOX_PREFIXES = (
    "noreply@",
    "no-reply@",
    "donotreply@",
    "privacy@",
    "legal@",
    "dmca@",
    "abuse@",
    "press@",
    "media@",
    "security@",
    "dpo@",
    "compliance@",
    "sales@",
    "marketing@",
    "billing@",
    "invoices@",
)
_PREFERRED_PREFIXES = ("founders@", "founder@", "cto@", "hiring@", "careers@", "jobs@", "talent@", "team@", "hello@")

REGIONAL_FUNDING_QUERIES: tuple[tuple[str, str], ...] = (
    (
        "UAE / Dubai",
        '("seed round" OR "raises" OR "funding") ("fintech" OR "payments" OR "treasury" OR "remittance") ("Dubai" OR "Abu Dhabi" OR "UAE")',
    ),
    (
        "UK / Europe",
        '("seed round" OR "Series A") ("payments" OR "fintech" OR "billing" OR "stablecoin") ("London" OR "Berlin" OR "Amsterdam" OR "Paris")',
    ),
    (
        "Australia / Canada",
        '("seed round" OR "raises") ("payments" OR "fintech" OR "billing") ("Sydney" OR "Melbourne" OR "Toronto" OR "Vancouver")',
    ),
)


def check_mx_record(domain: str) -> bool:
    """Checks via system `host -t mx` whether a domain accepts email (zero external Python deps)."""
    if not domain or "." not in domain:
        return False
    try:
        proc = subprocess.run(
            ["host", "-t", "mx", domain],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        return proc.returncode == 0 and "mail is handled by" in proc.stdout.lower()
    except Exception:
        return False


def pick_best_company_email(emails: tuple[str, ...], company_domain: str) -> str:
    """Prioritizes same-domain founder/hiring emails over generic or third-party addresses."""
    same_domain = [e for e in emails if company_domain and e.endswith("@" + company_domain)]
    pool = same_domain or list(emails)
    for pref in _PREFERRED_PREFIXES:
        for e in pool:
            if e.startswith(pref):
                return e
    # Next prefer a personal first-name email on the company domain
    for e in same_domain:
        return e
    return pool[0] if pool else ""


class YcFintechFounderDiscovery:
    """Discovers small, recent, actively hiring YC fintech/payments startups in high-currency regions."""

    API_URL = "https://yc-oss.github.io/api/companies/hiring.json"

    def __init__(
        self,
        http: ResilientHttpClient,
        *,
        min_batch_year: int = 2022,
        max_team_size: int = 45,
        limit: int = 30,
    ) -> None:
        self._http = http
        self._min_batch_year = min_batch_year
        self._max_team_size = max_team_size
        self._limit = limit

    def discover(self) -> list[FounderLead]:
        data = self._http.get_json(self.API_URL)
        if not isinstance(data, list):
            return []

        scored: list[tuple[int, FounderLead]] = []
        for c in data:
            if not isinstance(c, dict):
                continue
            name = str(c.get("name") or "").strip()
            website = str(c.get("website") or "").strip()
            domain = extract_domain(website)
            if not (name and domain):
                continue

            batch = str(c.get("batch") or "").strip()
            m_yr = _BATCH_YEAR_RE.search(batch)
            batch_year = int(m_yr.group(1)) if m_yr else 0
            if batch_year < self._min_batch_year:
                continue

            team_size_raw = c.get("team_size")
            team_size = int(team_size_raw) if isinstance(team_size_raw, (int, float)) else None
            one_liner = str(c.get("one_liner") or "").strip()
            long_desc = str(c.get("long_description") or "").strip()
            tags_str = " ".join(str(x) for x in (c.get("tags") or []) + (c.get("industries") or []))
            combined = f"{name} {one_liner} {long_desc[:400]} {tags_str}"
            if not is_payments_fintech_startup(combined, team_size, max_team_size=self._max_team_size):
                continue

            loc = str(c.get("all_locations") or "")
            # Skip India-only YC companies for the foreign-currency pipeline
            if "india" in loc.lower() and not any(
                r in loc.lower() for r in ("usa", "united states", "uk", "london", "dubai", "uae", "canada", "australia", "remote", "europe")
            ):
                continue

            region, currency, overlap = classify_region_and_overlap(loc)
            # Rank: prefer newest batches, Remote/UAE/UK/EU/AU/CA, and direct payments/billing/reconciliation keywords
            rank = (batch_year - 2020) * 10
            if "remote" in loc.lower():
                rank += 15
            if region in ("UAE / Dubai", "UK", "Europe", "Australia"):
                rank += 12
            if any(k in combined.lower() for k in ("payment", "billing", "reconciliation", "treasury", "stablecoin", "remittance", "checkout")):
                rank += 15
            if team_size is not None and 2 <= team_size <= 20:
                rank += 8

            yc_slug = str(c.get("slug") or "").strip()
            source_url = f"https://www.ycombinator.com/companies/{yc_slug}" if yc_slug else website
            scored.append(
                (
                    rank,
                    FounderLead(
                        company=name,
                        domain=domain,
                        website=website,
                        region=region,
                        currency_hint=currency,
                        overlap_note=overlap,
                        stage=f"YC {batch}",
                        team_size=team_size,
                        one_liner=one_liner,
                        product_context=long_desc[:400],
                        founder_name="",
                        contact_email="",
                        email_source="",
                        mx_valid=False,
                        source="yc_fintech",
                        source_url=source_url,
                    ),
                )
            )

        scored.sort(key=lambda x: -x[0])
        return [lead for _, lead in scored[: self._limit]]


def enrich_founder_lead(
    lead: FounderLead,
    http: ResilientHttpClient,
    *,
    allow_inferred_email: bool = False,
) -> FounderLead:
    """Inspects startup homepage/contact pages for public emails + product context and verifies MX."""
    mx_ok = check_mx_record(lead.domain)
    if not mx_ok:
        return replace(lead, mx_valid=False)

    blocked = (*_NOISE_EMAIL_DOMAINS, *_BLOCKED_MAILBOX_PREFIXES)
    found_emails: list[str] = []
    extra_context = lead.product_context

    base = lead.website.rstrip("/")
    if "://" not in base:
        base = "https://" + base

    for path in ("", "/careers", "/contact", "/about"):
        try:
            body = http.get_text(base + path, timeout=8)
        except Exception:
            continue
        if not extra_context:
            m_desc = _META_DESC_RE.search(body)
            if m_desc:
                extra_context = html.unescape(m_desc.group(1)).strip()[:400]
        for em in JobFilterPolicy.extract_clean_emails(body, blocked):
            if em not in found_emails:
                found_emails.append(em)
        if any(e.endswith("@" + lead.domain) for e in found_emails):
            break

    best = pick_best_company_email(tuple(found_emails), lead.domain)
    email_source = "public_page" if best else ""

    if not best and allow_inferred_email:
        best = f"founders@{lead.domain}"
        email_source = "inferred_founders"

    return replace(
        lead,
        product_context=extra_context,
        contact_email=best,
        email_source=email_source,
        mx_valid=mx_ok,
    )


def enrich_leads_concurrent(
    leads: list[FounderLead],
    http: ResilientHttpClient,
    *,
    allow_inferred_email: bool = False,
    max_workers: int = 12,
) -> list[FounderLead]:
    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as ex:
        return list(
            ex.map(
                lambda ld: enrich_founder_lead(ld, http, allow_inferred_email=allow_inferred_email),
                leads,
            )
        )
