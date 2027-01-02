"""Serper Google Search adapter for indexed LinkedIn, X, and Reddit hiring posts."""

from __future__ import annotations

import html
import re
import time
from dataclasses import replace

from job_radar.domain.models import OutreachChannel, RawJobPosting
from job_radar.domain.policies import JobFilterPolicy
from job_radar.infrastructure.http_client import ResilientHttpClient

NOISE_POST_RE = re.compile(
    r"\b(internship|intern\b|apprentice|2026batch|2027batch|graduates 2026|early career|freshers?|"
    r"administrative executive|application support|product manager|productmanagement|"
    r"project manager|account manager|marketing\s+(?:content\s+)?manager|sap\s+fico|car rental|"
    r"looking for referr?al|pls help me|final-year|student|actively looking for new job|"
    r"opentowork|open to work|immediatejoiner|immediate joiner|"
    r"am i cooked|should i switch|laid off|advice for a fresher)\b",
    re.I,
)

_META_DESC_RE = re.compile(
    r'<meta[^>]+(?:property|name)=["\'](?:og:description|twitter:description|description)["\'][^>]+content=["\']([^"\']+)["\']'
    r'|<meta[^>]+content=["\']([^"\']+)["\'][^>]+(?:property|name)=["\'](?:og:description|twitter:description|description)["\']',
    re.I,
)
_ARTICLE_BODY_RE = re.compile(r'"articleBody"\s*:\s*"((?:\\.|[^"\\])+)"')
_OBFUSCATED_AT_RE = re.compile(r"\s*(?:\[at\]|\(at\))\s*", re.I)
_OBFUSCATED_DOT_RE = re.compile(r"\s*(?:\[dot\]|\(dot\))\s*", re.I)

_HTML_NOISE_EMAIL_DOMAINS: tuple[str, ...] = (
    "linkedin.com",
    "licdn.com",
    "x.com",
    "twitter.com",
    "reddit.com",
    "redd.it",
    "w3.org",
    "schema.org",
    "sentry.io",
    "gstatic.com",
    "googleapis.com",
    "cloudflare.com",
    "example.com",
)


def deobfuscate_emails(text: str) -> str:
    """Normalizes common anti-scraper email obfuscation like 'hiring [at] acme [dot] io'."""
    out = _OBFUSCATED_AT_RE.sub("@", text or "")
    return _OBFUSCATED_DOT_RE.sub(".", out)


def extract_post_text_from_html(raw_html: str) -> str:
    """Extracts public social post body from JSON-LD articleBody and OpenGraph meta descriptions."""
    chunks: list[str] = []
    for m in _ARTICLE_BODY_RE.finditer(raw_html or ""):
        raw = m.group(1).replace("\\n", "\n").replace('\\"', '"').replace("\\/", "/")
        chunks.append(html.unescape(raw))
    for m in _META_DESC_RE.finditer(raw_html or ""):
        val = m.group(1) or m.group(2) or ""
        if val:
            chunks.append(html.unescape(val))
    return "\n".join(dict.fromkeys(c.strip() for c in chunks if c.strip()))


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
                blocked = tuple(dict.fromkeys((*self._blocked_emails, *_HTML_NOISE_EMAIL_DOMAINS)))
                emails = JobFilterPolicy.extract_clean_emails(deobfuscate_emails(combined), blocked)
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
        """Fetches public post metadata (og:description / JSON-LD articleBody) to recover truncated emails."""
        try:
            raw_html = self._http.get_text(posting.url, timeout=10)
        except Exception:
            return posting
        full_text = extract_post_text_from_html(raw_html)
        if not full_text:
            return posting
        merged = f"{posting.jd_text}\n{full_text}".strip()[:4000]
        if NOISE_POST_RE.search(merged):
            return replace(posting, jd_text=merged, contact_emails=(), channel=OutreachChannel.SOCIAL_POST)
        blocked = tuple(dict.fromkeys((*self._blocked_emails, *_HTML_NOISE_EMAIL_DOMAINS)))
        emails = JobFilterPolicy.extract_clean_emails(deobfuscate_emails(merged), blocked)
        combined_emails = tuple(dict.fromkeys((*posting.contact_emails, *emails)))
        return replace(
            posting,
            jd_text=merged,
            contact_emails=combined_emails,
            channel=OutreachChannel.DIRECT_EMAIL if combined_emails else posting.channel,
        )
