"""Global-remote foreign-currency job board adapters (Himalayas, RemoteOK, Remotive, Jobicy, WWR)."""

from __future__ import annotations

import hashlib
import urllib.parse
import xml.etree.ElementTree as ET

from job_radar.domain.models import RawJobPosting
from job_radar.domain.ports import JobSourcePort
from job_radar.infrastructure.http_client import ResilientHttpClient, strip_html


def _format_salary(currency: str, low: object, high: object, period: str = "") -> str:
    cur = (currency or "").strip().upper()
    lo = int(low) if isinstance(low, (int, float)) and low > 0 else 0
    hi = int(high) if isinstance(high, (int, float)) and high > 0 else 0
    if not (lo or hi):
        return f"Currency: {cur}." if cur else ""
    span = f"{lo:,}-{hi:,}" if (lo and hi and hi != lo) else f"{(lo or hi):,}"
    suffix = f"/{period}" if period else ""
    return f"Compensation: {cur or 'USD'} {span}{suffix}."


class HimalayasRemoteSource:
    """Adapter for Himalayas.app public API (worldwide remote roles with explicit currency & salary)."""

    DEFAULT_QUERIES: tuple[str, ...] = (
        "backend",
        "golang",
        "python",
        "java",
        "solutions engineer",
        "ai engineer",
    )

    def __init__(
        self,
        http: ResilientHttpClient,
        queries: tuple[str, ...] = DEFAULT_QUERIES,
        limit_per_query: int = 30,
    ) -> None:
        self._http = http
        self._queries = queries
        self._limit = limit_per_query

    @property
    def name(self) -> str:
        return "himalayas"

    def fetch_postings(self) -> list[RawJobPosting]:
        postings: list[RawJobPosting] = []
        seen_ids: set[str] = set()
        for q in self._queries:
            qs = urllib.parse.urlencode({"q": q, "worldwide": "true", "limit": self._limit})
            data = self._http.get_json(f"https://himalayas.app/jobs/api/search?{qs}")
            if not isinstance(data, dict):
                continue
            for j in data.get("jobs") or []:
                parsed = self.parse_job(j)
                if parsed and parsed.external_id not in seen_ids:
                    seen_ids.add(parsed.external_id)
                    postings.append(parsed)
        return postings

    def enrich_posting(self, posting: RawJobPosting) -> RawJobPosting:
        return posting

    @staticmethod
    def parse_job(j: dict[str, object]) -> RawJobPosting | None:
        title = str(j.get("title") or "").strip()
        company = str(j.get("companyName") or "").strip()
        url = str(j.get("applicationLink") or j.get("guid") or "").strip()
        if not (title and company and url):
            return None

        locs = j.get("locationRestrictions")
        if isinstance(locs, list) and locs:
            loc_str = ", ".join(str(x) for x in locs if x)
        else:
            loc_str = "Worldwide"

        sal = _format_salary(
            str(j.get("currency") or ""),
            j.get("minSalary"),
            j.get("maxSalary"),
            str(j.get("salaryPeriod") or ""),
        )
        raw_desc = str(j.get("description") or j.get("excerpt") or "")
        cats = j.get("categories") or []
        cats_str = ", ".join(str(c) for c in cats if c) if isinstance(cats, list) else ""
        jd_parts = [p for p in (sal, f"Categories: {cats_str}." if cats_str else "", strip_html(raw_desc)) if p]
        ext_id = hashlib.sha256(url.split("?")[0].encode()).hexdigest()[:14]

        return RawJobPosting(
            source="himalayas",
            board_slug="worldwide",
            external_id=ext_id,
            company=company,
            title=title,
            location=loc_str,
            url=url,
            jd_text=" ".join(jd_parts)[:6000],
            updated_at=str(j.get("pubDate") or ""),
            tier=2,
            is_remote_hint=True,
        )


class RemoteOkSource:
    """Adapter for RemoteOK public JSON feed (USD salaries & global remote roles)."""

    def __init__(self, http: ResilientHttpClient) -> None:
        self._http = http

    @property
    def name(self) -> str:
        return "remoteok"

    def fetch_postings(self) -> list[RawJobPosting]:
        data = self._http.get_json("https://remoteok.com/api")
        if not isinstance(data, list):
            return []
        out: list[RawJobPosting] = []
        for item in data:
            if not isinstance(item, dict) or not item.get("position"):
                continue
            parsed = self.parse_job(item)
            if parsed:
                out.append(parsed)
        return out

    def enrich_posting(self, posting: RawJobPosting) -> RawJobPosting:
        return posting

    @staticmethod
    def parse_job(j: dict[str, object]) -> RawJobPosting | None:
        title = str(j.get("position") or "").strip()
        company = str(j.get("company") or "").strip()
        url = str(j.get("apply_url") or j.get("url") or "").strip()
        if not (title and company and url):
            return None

        loc = str(j.get("location") or "").strip() or "Worldwide"
        sal = _format_salary("USD", j.get("salary_min"), j.get("salary_max"), "year")
        tags = j.get("tags") or []
        tags_str = ", ".join(str(t) for t in tags if t) if isinstance(tags, list) else ""
        desc = strip_html(str(j.get("description") or ""))
        jd_parts = [p for p in (sal, f"Tags: {tags_str}." if tags_str else "", desc) if p]

        return RawJobPosting(
            source="remoteok",
            board_slug="remoteok",
            external_id=str(j.get("id") or hashlib.sha256(url.encode()).hexdigest()[:14]),
            company=company,
            title=title,
            location=loc,
            url=url,
            jd_text=" ".join(jd_parts)[:6000],
            updated_at=str(j.get("date") or ""),
            tier=2,
            is_remote_hint=True,
        )


class RemotiveSource:
    """Adapter for Remotive public software-dev remote jobs API."""

    def __init__(self, http: ResilientHttpClient) -> None:
        self._http = http

    @property
    def name(self) -> str:
        return "remotive"

    def fetch_postings(self) -> list[RawJobPosting]:
        data = self._http.get_json("https://remotive.com/api/remote-jobs?category=software-dev")
        if not isinstance(data, dict):
            return []
        out: list[RawJobPosting] = []
        for j in data.get("jobs") or []:
            parsed = self.parse_job(j)
            if parsed:
                out.append(parsed)
        return out

    def enrich_posting(self, posting: RawJobPosting) -> RawJobPosting:
        return posting

    @staticmethod
    def parse_job(j: dict[str, object]) -> RawJobPosting | None:
        title = str(j.get("title") or "").strip()
        company = str(j.get("company_name") or "").strip()
        url = str(j.get("url") or "").strip()
        if not (title and company and url):
            return None

        loc = str(j.get("candidate_required_location") or "").strip() or "Worldwide"
        salary = str(j.get("salary") or "").strip()
        tags = j.get("tags") or []
        tags_str = ", ".join(str(t) for t in tags if t) if isinstance(tags, list) else ""
        desc = strip_html(str(j.get("description") or ""))
        jd_parts = [
            f"Compensation: {salary}." if salary else "",
            f"Tags: {tags_str}." if tags_str else "",
            desc,
        ]
        return RawJobPosting(
            source="remotive",
            board_slug="software-dev",
            external_id=str(j.get("id") or hashlib.sha256(url.encode()).hexdigest()[:14]),
            company=company,
            title=title,
            location=loc,
            url=url,
            jd_text=" ".join(p for p in jd_parts if p)[:6000],
            updated_at=str(j.get("publication_date") or ""),
            tier=2,
            is_remote_hint=True,
        )


class JobicySource:
    """Adapter for Jobicy v2 public remote jobs API (geo=anywhere & APAC engineering roles)."""

    ENDPOINTS: tuple[str, ...] = (
        "https://jobicy.com/api/v2/remote-jobs?count=50&geo=anywhere&industry=engineering",
        "https://jobicy.com/api/v2/remote-jobs?count=50&geo=anywhere&tag=backend",
        "https://jobicy.com/api/v2/remote-jobs?count=50&geo=anywhere&tag=python",
        "https://jobicy.com/api/v2/remote-jobs?count=50&geo=anywhere&tag=golang",
    )

    def __init__(self, http: ResilientHttpClient) -> None:
        self._http = http

    @property
    def name(self) -> str:
        return "jobicy"

    def fetch_postings(self) -> list[RawJobPosting]:
        out: list[RawJobPosting] = []
        seen_ids: set[str] = set()
        for url in self.ENDPOINTS:
            try:
                data = self._http.get_json(url)
            except Exception:
                continue
            if not isinstance(data, dict):
                continue
            for j in data.get("jobs") or []:
                parsed = self.parse_job(j)
                if parsed and parsed.external_id not in seen_ids:
                    seen_ids.add(parsed.external_id)
                    out.append(parsed)
        return out

    def enrich_posting(self, posting: RawJobPosting) -> RawJobPosting:
        return posting

    @staticmethod
    def parse_job(j: dict[str, object]) -> RawJobPosting | None:
        title = str(j.get("jobTitle") or "").strip()
        company = str(j.get("companyName") or "").strip()
        url = str(j.get("url") or "").strip()
        if not (title and company and url):
            return None

        loc = str(j.get("jobGeo") or "").strip() or "Anywhere"
        sal = _format_salary(
            str(j.get("salaryCurrency") or ""),
            j.get("annualSalaryMin"),
            j.get("annualSalaryMax"),
            "year",
        )
        desc = strip_html(str(j.get("jobDescription") or j.get("jobExcerpt") or ""))
        jd_parts = [p for p in (sal, desc) if p]
        return RawJobPosting(
            source="jobicy",
            board_slug="anywhere",
            external_id=str(j.get("id") or hashlib.sha256(url.encode()).hexdigest()[:14]),
            company=company,
            title=title,
            location=loc,
            url=url,
            jd_text=" ".join(jd_parts)[:6000],
            updated_at=str(j.get("pubDate") or ""),
            tier=2,
            is_remote_hint=True,
        )


class WeWorkRemotelySource:
    """Adapter for We Work Remotely public RSS feeds (Back-End & Full-Stack)."""

    FEEDS: tuple[str, ...] = (
        "https://weworkremotely.com/categories/remote-back-end-programming-jobs.rss",
        "https://weworkremotely.com/categories/remote-full-stack-programming-jobs.rss",
    )

    def __init__(self, http: ResilientHttpClient) -> None:
        self._http = http

    @property
    def name(self) -> str:
        return "weworkremotely"

    def fetch_postings(self) -> list[RawJobPosting]:
        out: list[RawJobPosting] = []
        seen_ids: set[str] = set()
        for feed_url in self.FEEDS:
            xml_text = self._http.get_text(feed_url)
            for p in self.parse_rss(xml_text):
                if p.external_id not in seen_ids:
                    seen_ids.add(p.external_id)
                    out.append(p)
        return out

    def enrich_posting(self, posting: RawJobPosting) -> RawJobPosting:
        return posting

    @staticmethod
    def parse_rss(xml_text: str) -> list[RawJobPosting]:
        if not xml_text:
            return []
        try:
            root = ET.fromstring(xml_text)
        except ET.ParseError:
            return []
        out: list[RawJobPosting] = []
        for item in root.findall(".//item"):
            raw_title = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip().split("?")[0]
            if not (raw_title and link):
                continue
            if ":" in raw_title:
                company, title = [x.strip() for x in raw_title.split(":", 1)]
            else:
                company, title = "WWR Company", raw_title
            region = (item.findtext("region") or "").strip() or "Anywhere in the World"
            desc = strip_html(item.findtext("description") or "")
            pub = (item.findtext("pubDate") or "").strip()
            ext_id = hashlib.sha256(link.encode()).hexdigest()[:14]
            out.append(
                RawJobPosting(
                    source="weworkremotely",
                    board_slug="wwr",
                    external_id=ext_id,
                    company=company,
                    title=title,
                    location=region,
                    url=link,
                    jd_text=desc[:6000],
                    updated_at=pub,
                    tier=2,
                    is_remote_hint=True,
                )
            )
        return out


def build_global_remote_sources(http: ResilientHttpClient) -> list[JobSourcePort]:
    return [
        HimalayasRemoteSource(http),
        RemoteOkSource(http),
        RemotiveSource(http),
        JobicySource(http),
        WeWorkRemotelySource(http),
    ]
