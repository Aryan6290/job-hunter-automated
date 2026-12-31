"""Public unauthenticated LinkedIn Guest Jobs adapter (zero cookies/login)."""

from __future__ import annotations

import re
import time
import urllib.parse
from dataclasses import replace

from job_radar.domain.models import OutreachChannel, RawJobPosting
from job_radar.infrastructure.http_client import ResilientHttpClient, strip_html

CARD_RE = re.compile(
    r'data-entity-urn="urn:li:jobPosting:(\d+)".*?'
    r'base-search-card__title[^>]*>(.*?)</h3.*?'
    r'base-search-card__subtitle[^>]*>(.*?)</h4.*?'
    r'job-search-card__location[^>]*>(.*?)</span>',
    re.S | re.I,
)
DESC_RE = re.compile(r'<div[^>]*class="[^"]*show-more-less-html__markup[^"]*"[^>]*>(.*?)</div>', re.S | re.I)
APPLY_URL_RE = re.compile(r'id="applyUrl"[^>]*><!--"(https?://[^"]+)"-->', re.S | re.I)


class LinkedInGuestSource:
    def __init__(
        self,
        http: ResilientHttpClient,
        queries: list[tuple[str, str, str | None, int]],
        hours: int = 36,
    ) -> None:
        self._http = http
        self._queries = queries
        self._hours = hours

    @property
    def name(self) -> str:
        return "linkedin_guest"

    def fetch_postings(self) -> list[RawJobPosting]:
        tpr = f"r{self._hours * 3600}"
        by_id: dict[str, RawJobPosting] = {}
        for keywords, location, f_wt, pages in self._queries:
            for page in range(pages):
                params: dict[str, str] = {
                    "keywords": keywords,
                    "location": location,
                    "f_TPR": tpr,
                    "start": str(page * 25),
                }
                if f_wt:
                    params["f_WT"] = f_wt
                url = "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search?" + urllib.parse.urlencode(params)
                try:
                    body = self._http.get_text(url, headers={"Accept": "text/html"})
                except Exception:
                    break
                cards = CARD_RE.findall(body)
                if not cards:
                    break
                for jid, raw_title, raw_comp, raw_loc in cards:
                    if jid in by_id:
                        continue
                    title = strip_html(raw_title)
                    company = strip_html(raw_comp)
                    loc = strip_html(raw_loc)
                    if not title or not company:
                        continue
                    is_rem = f_wt == "2"
                    if is_rem and "remote" not in loc.lower():
                        loc = f"{loc} (Remote)" if loc else "Remote"
                    by_id[jid] = RawJobPosting(
                        source="linkedin_guest",
                        board_slug="linkedin",
                        external_id=jid,
                        company=company,
                        title=title,
                        location=loc,
                        url=f"https://www.linkedin.com/jobs/view/{jid}/",
                        is_remote_hint=is_rem,
                        channel=OutreachChannel.ATS_FORM,
                    )
                time.sleep(2.2)
        return list(by_id.values())

    def enrich_posting(self, posting: RawJobPosting) -> RawJobPosting:
        if posting.jd_text:
            return posting
        try:
            body = self._http.get_text(
                f"https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/{posting.external_id}",
                headers={"Accept": "text/html"},
            )
            m = DESC_RE.search(body)
            jd = strip_html(m.group(1)) if m else strip_html(body)
            am = APPLY_URL_RE.search(body)
            ext_url = urllib.parse.unquote(am.group(1)) if am else posting.url
            return replace(
                posting,
                jd_text=jd,
                url=ext_url if ext_url.startswith("http") else posting.url,
            )
        except Exception:
            return posting
