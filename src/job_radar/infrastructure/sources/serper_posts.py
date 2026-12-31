"""Serper Google Search adapter for indexed LinkedIn, X, and Reddit hiring posts."""

from __future__ import annotations

import re
import time

from job_radar.domain.models import OutreachChannel, RawJobPosting
from job_radar.domain.policies import JobFilterPolicy
from job_radar.infrastructure.http_client import ResilientHttpClient

NOISE_POST_RE = re.compile(
    r"\b(internship|intern\b|apprentice|2026batch|graduates 2026|early career|fresher|"
    r"administrative executive|application support|product manager|productmanagement|"
    r"looking for referr?al|pls help me|final-year|student|actively looking for new job|"
    r"am i cooked|should i switch|laid off|advice for a fresher)\b",
    re.I,
)


class SerperPostsSource:
    """Fetches freshly indexed social hiring posts via Serper.dev (zero LinkedIn login)."""

    def __init__(
        self,
        http: ResilientHttpClient,
        api_key: str,
        queries: list[tuple[str, str]],
        *,
        tbs: str = "qdr:d",
        country_code: str = "in",
        blocked_emails: tuple[str, ...] = (),
    ) -> None:
        self._http = http
        self._api_key = api_key
        self._queries = queries
        self._tbs = tbs
        self._gl = country_code
        self._blocked_emails = blocked_emails

    @property
    def name(self) -> str:
        return "serper_posts"

    def fetch_postings(self) -> list[RawJobPosting]:
        if not self._api_key:
            return []
        seen_urls: set[str] = set()
        out: list[RawJobPosting] = []
        for label, query in self._queries:
            try:
                data = self._http.post_json(
                    "https://google.serper.dev/search",
                    {"q": query, "tbs": self._tbs, "num": 10, "gl": self._gl},
                    headers={"X-API-KEY": self._api_key},
                )
            except Exception:
                continue
            for item in data.get("organic") or []:
                link = (item.get("link") or "").split("?")[0]
                if not link or link in seen_urls:
                    continue
                title = (item.get("title") or "").strip()
                snippet = (item.get("snippet") or "").strip()
                combined = f"{title} {snippet}"
                if NOISE_POST_RE.search(combined):
                    continue
                seen_urls.add(link)
                emails = JobFilterPolicy.extract_clean_emails(combined, self._blocked_emails)
                eid = re.sub(r"[^a-zA-Z0-9]", "", link)[-24:]
                out.append(
                    RawJobPosting(
                        source="serper_posts",
                        board_slug=re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_"),
                        external_id=eid,
                        company=label,
                        title=title[:130],
                        location="Bengaluru / Remote India",
                        url=link,
                        jd_text=snippet,
                        updated_at=str(item.get("date") or ""),
                        is_remote_hint="remote" in combined.lower(),
                        contact_emails=emails,
                        channel=OutreachChannel.DIRECT_EMAIL if emails else OutreachChannel.SOCIAL_POST,
                    )
                )
            time.sleep(0.35)
        return out

    def enrich_posting(self, posting: RawJobPosting) -> RawJobPosting:
        return posting
