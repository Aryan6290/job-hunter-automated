"""DiscoverUseCase — probes public ATS APIs to build/expand a verified companies.json catalog."""

from __future__ import annotations

import concurrent.futures
import json
import re
from dataclasses import dataclass
from pathlib import Path

from job_radar.domain.models import BoardDescriptor, CandidateProfile
from job_radar.domain.policies import JobFilterPolicy
from job_radar.infrastructure.http_client import ResilientHttpClient
from job_radar.infrastructure.sources.ats_boards import build_board_source

_SLUG_CLEAN_RE = re.compile(r"[^a-z0-9]+")
_KALAARI_PORTFOLIO_RE = re.compile(r"/portfolio/([a-z0-9-]+)/?", re.I)


def parse_kalaari_portfolio_names(html_text: str) -> list[str]:
    """Extracts human-readable portfolio company names from kalaari.com/portfolio HTML."""
    slugs = list(dict.fromkeys(m.lower() for m in _KALAARI_PORTFOLIO_RE.findall(html_text or "")))
    return [s.replace("-", " ").title() for s in slugs if s and s != "portfolio"]


def fetch_kalaari_portfolio_names(http: ResilientHttpClient) -> list[str]:
    body = http.get_text("https://kalaari.com/portfolio")
    return parse_kalaari_portfolio_names(body)


GLOBAL_REMOTE_COMPANIES: tuple[str, ...] = (
    "PostHog", "Supabase", "Grafana Labs", "GitLab", "Automattic", "Deel", "Remote",
    "Oyster", "Tailscale", "Sourcegraph", "Fly.io", "Neon", "DuckDuckGo", "Doist",
    "Zapier", "Kraken", "Consensys", "Chainalysis", "Alchemy", "Phantom", "Fireblocks",
    "Matter Labs", "Wintermute", "Checkout", "Tabby", "Tamara", "Lean Technologies",
    "Careem", "Canonical", "Buffer", "Linear", "Vercel", "PlanetScale", "Modal",
    "Temporal", "Hasura", "Airbyte", "ClickHouse", "Cockroach Labs", "Elastic",
    "HashiCorp", "LaunchDarkly", "Prisma", "Sentry", "Snyk", "Gitpod", "Turso",
)


def candidate_slugs(company_name: str) -> tuple[str, ...]:
    """Generates normalized ATS slug candidates from a company display name."""
    raw = company_name.strip().lower()
    if not raw:
        return ()
    dashed = _SLUG_CLEAN_RE.sub("-", raw).strip("-")
    compact = _SLUG_CLEAN_RE.sub("", raw)
    candidates: list[str] = []
    for s in (compact, dashed):
        if s and s not in candidates:
            candidates.append(s)
    return tuple(candidates)


@dataclass(frozen=True, slots=True)
class DiscoveryResult:
    probed_companies: int
    discovered_boards: tuple[BoardDescriptor, ...]
    added_to_catalog: int
    total_catalog_size: int


class DiscoverUseCase:
    """Discovers live Greenhouse, Ashby, and Lever boards for given company names."""

    SUPPORTED_ATS: tuple[str, ...] = ("greenhouse", "ashby", "lever", "smartrecruiters")

    def __init__(
        self,
        profile: CandidateProfile,
        http: ResilientHttpClient,
        *,
        max_workers: int = 16,
        require_location_match: bool = True,
    ) -> None:
        self._profile = profile
        self._http = http
        self._policy = JobFilterPolicy(profile)
        self._max_workers = max_workers
        self._require_location_match = require_location_match

    def probe_company(self, name: str) -> list[BoardDescriptor]:
        found: list[BoardDescriptor] = []
        slugs = candidate_slugs(name)
        for ats in self.SUPPORTED_ATS:
            for slug in slugs:
                desc = BoardDescriptor(name=name.strip(), ats=ats, slug=slug, tier=2)
                source = build_board_source(desc, self._http)
                try:
                    postings = source.fetch_postings()
                except Exception:
                    continue
                if not postings:
                    continue
                if self._require_location_match:
                    if not any(
                        self._policy.match_location(p.location, p.is_remote_hint)[0]
                        for p in postings
                    ):
                        continue
                found.append(desc)
                break  # First valid slug for this ATS is enough
        return found

    def execute(self, company_names: list[str], catalog_path: Path) -> DiscoveryResult:
        unique_names = list(dict.fromkeys(n.strip() for n in company_names if n.strip()))
        discovered: list[BoardDescriptor] = []

        with concurrent.futures.ThreadPoolExecutor(max_workers=self._max_workers) as ex:
            for boards in ex.map(self.probe_company, unique_names):
                discovered.extend(boards)

        existing_data: dict[str, object] = {"companies": []}
        if catalog_path.exists():
            existing_data = json.loads(catalog_path.read_text(encoding="utf-8"))
        existing_list = list(existing_data.get("companies", [])) if isinstance(existing_data.get("companies"), list) else []
        existing_keys = {(str(c["ats"]).lower(), str(c["slug"]).lower()) for c in existing_list}

        added = 0
        for b in discovered:
            key = (b.ats.lower(), b.slug.lower())
            if key in existing_keys:
                continue
            existing_keys.add(key)
            existing_list.append(
                {
                    "name": b.name,
                    "ats": b.ats,
                    "slug": b.slug,
                    "tier": b.tier,
                }
            )
            added += 1

        if added > 0 or not catalog_path.exists():
            catalog_path.parent.mkdir(parents=True, exist_ok=True)
            existing_data["companies"] = existing_list
            catalog_path.write_text(json.dumps(existing_data, indent=2) + "\n", encoding="utf-8")

        return DiscoveryResult(
            probed_companies=len(unique_names),
            discovered_boards=tuple(discovered),
            added_to_catalog=added,
            total_catalog_size=len(existing_list),
        )
