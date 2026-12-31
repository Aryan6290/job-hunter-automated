"""Hacker News 'Ask HN: Who is hiring?' source adapter with direct email extraction."""

from __future__ import annotations

import html
import re
import urllib.parse

from job_radar.domain.models import OutreachChannel, RawJobPosting
from job_radar.domain.policies import JobFilterPolicy
from job_radar.infrastructure.http_client import ResilientHttpClient

URL_RE = re.compile(r"https?://[^\s<>\"')]+")


class HackerNewsHiringSource:
    def __init__(self, http: ResilientHttpClient, blocked_emails: tuple[str, ...] = ()) -> None:
        self._http = http
        self._blocked_emails = blocked_emails

    @property
    def name(self) -> str:
        return "hackernews/whoishiring"

    def fetch_postings(self) -> list[RawJobPosting]:
        q = urllib.parse.urlencode(
            {"query": "Ask HN: Who is hiring?", "tags": "story,author_whoishiring", "hitsPerPage": "2"}
        )
        search = self._http.get_json(f"https://hn.algolia.com/api/v1/search_by_date?{q}")
        hits = search.get("hits") or []
        if not hits:
            return []
        story_id = str(hits[0]["objectID"])
        item = self._http.get_json(f"https://hn.algolia.com/api/v1/items/{story_id}", timeout=30)
        out: list[RawJobPosting] = []
        for c in item.get("children") or []:
            raw = c.get("text") or ""
            if len(raw) < 80:
                continue
            cid = str(c.get("id", ""))
            txt = self._clean_text(raw)
            first_line = txt.splitlines()[0][:180] if txt.splitlines() else txt[:180]
            company = first_line.split("|")[0].strip()[:60] or f"HN-{cid}"
            emails = JobFilterPolicy.extract_clean_emails(txt, self._blocked_emails)
            urls = [u.rstrip(".,;:") for u in URL_RE.findall(txt) if "news.ycombinator.com" not in u]
            primary_url = urls[0] if urls else f"https://news.ycombinator.com/item?id={cid}"
            is_rem = bool(re.search(r"\bremote\b", first_line, re.I))
            loc_match = re.search(r"\b(bengaluru|bangalore|india|remote(?:\s*\([^)]+\))?)\b", txt, re.I)
            location = loc_match.group(0) if loc_match else ("Remote" if is_rem else "Unspecified")
            out.append(
                RawJobPosting(
                    source="hackernews",
                    board_slug=story_id,
                    external_id=cid,
                    company=company,
                    title=first_line[:120],
                    location=location,
                    url=primary_url,
                    jd_text=txt,
                    is_remote_hint=is_rem,
                    contact_emails=emails,
                    channel=OutreachChannel.DIRECT_EMAIL if emails else OutreachChannel.SOCIAL_POST,
                )
            )
        return out

    def enrich_posting(self, posting: RawJobPosting) -> RawJobPosting:
        return posting

    @staticmethod
    def _clean_text(raw: str) -> str:
        txt = html.unescape(raw)
        txt = re.sub(r"<p>", "\n", txt)
        txt = re.sub(r'<a[^>]+href=["\']([^"\']+)["\'][^>]*>.*?</a>', r" \1 ", txt)
        txt = re.sub(r"<[^>]+>", " ", txt)
        return re.sub(r"[ \t]+", " ", txt).strip()
