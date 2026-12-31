"""ATS board source adapters (Greenhouse, Ashby, Lever, Workday, SmartRecruiters)."""

from __future__ import annotations

from dataclasses import replace

from job_radar.domain.models import BoardDescriptor, OutreachChannel, RawJobPosting
from job_radar.infrastructure.http_client import ResilientHttpClient, strip_html


class GreenhouseSource:
    def __init__(self, board: BoardDescriptor, http: ResilientHttpClient) -> None:
        self._board = board
        self._http = http

    @property
    def name(self) -> str:
        return f"greenhouse/{self._board.slug}"

    def fetch_postings(self) -> list[RawJobPosting]:
        data = self._http.get_json(f"https://boards-api.greenhouse.io/v1/boards/{self._board.slug}/jobs")
        out: list[RawJobPosting] = []
        for j in data.get("jobs", []):
            loc = ((j.get("location") or {}).get("name") or "").strip()
            title = (j.get("title") or "").strip()
            if not title:
                continue
            out.append(
                RawJobPosting(
                    source="greenhouse",
                    board_slug=self._board.slug,
                    external_id=str(j["id"]),
                    company=self._board.name,
                    title=title,
                    location=loc,
                    url=j.get("absolute_url", ""),
                    updated_at=(j.get("updated_at") or "")[:10],
                    tier=self._board.tier,
                    channel=OutreachChannel.ATS_FORM,
                )
            )
        return out

    def enrich_posting(self, posting: RawJobPosting) -> RawJobPosting:
        if posting.jd_text:
            return posting
        try:
            data = self._http.get_json(
                f"https://boards-api.greenhouse.io/v1/boards/{posting.board_slug}/jobs/{posting.external_id}"
            )
            return replace(posting, jd_text=strip_html(data.get("content", "")))
        except Exception:
            return posting


class AshbySource:
    def __init__(self, board: BoardDescriptor, http: ResilientHttpClient) -> None:
        self._board = board
        self._http = http

    @property
    def name(self) -> str:
        return f"ashby/{self._board.slug}"

    def fetch_postings(self) -> list[RawJobPosting]:
        data = self._http.get_json(f"https://api.ashbyhq.com/posting-api/job-board/{self._board.slug}")
        out: list[RawJobPosting] = []
        for j in data.get("jobs", []):
            title = (j.get("title") or "").strip()
            if not title:
                continue
            loc = (j.get("location") or "").strip()
            is_rem = bool(j.get("isRemote"))
            jd = strip_html(j.get("descriptionPlain") or j.get("descriptionHtml") or "")
            url = j.get("jobUrl", "")
            eid = str(j.get("id") or url.rsplit("/", 1)[-1])
            out.append(
                RawJobPosting(
                    source="ashby",
                    board_slug=self._board.slug,
                    external_id=eid,
                    company=self._board.name,
                    title=title,
                    location=loc or ("Remote" if is_rem else ""),
                    url=url,
                    jd_text=jd,
                    updated_at=(j.get("publishedAt") or "")[:10],
                    tier=self._board.tier,
                    is_remote_hint=is_rem,
                    channel=OutreachChannel.ATS_FORM,
                )
            )
        return out

    def enrich_posting(self, posting: RawJobPosting) -> RawJobPosting:
        return posting


class LeverSource:
    def __init__(self, board: BoardDescriptor, http: ResilientHttpClient) -> None:
        self._board = board
        self._http = http

    @property
    def name(self) -> str:
        return f"lever/{self._board.slug}"

    def fetch_postings(self) -> list[RawJobPosting]:
        data = self._http.get_json(f"https://api.lever.co/v0/postings/{self._board.slug}?mode=json")
        if not isinstance(data, list):
            return []
        out: list[RawJobPosting] = []
        for j in data:
            title = (j.get("text") or "").strip()
            if not title:
                continue
            loc = ((j.get("categories") or {}).get("location") or "").strip()
            desc = strip_html(j.get("descriptionPlain") or j.get("description") or "")
            lists_txt = " ".join(
                strip_html(f"{li.get('text', '')} {li.get('content', '')}")
                for li in (j.get("lists") or [])
            )
            out.append(
                RawJobPosting(
                    source="lever",
                    board_slug=self._board.slug,
                    external_id=str(j["id"]),
                    company=self._board.name,
                    title=title,
                    location=loc,
                    url=j.get("hostedUrl", ""),
                    jd_text=f"{desc} {lists_txt}".strip(),
                    tier=self._board.tier,
                    channel=OutreachChannel.ATS_FORM,
                )
            )
        return out

    def enrich_posting(self, posting: RawJobPosting) -> RawJobPosting:
        return posting


class WorkdaySource:
    def __init__(
        self,
        board: BoardDescriptor,
        http: ResilientHttpClient,
        search_terms: tuple[str, ...] = ("Bengaluru", "India"),
    ) -> None:
        self._board = board
        self._http = http
        self._search_terms = search_terms
        self._detail_urls: dict[str, str] = {}

    @property
    def name(self) -> str:
        return f"workday/{self._board.tenant}"

    def fetch_postings(self) -> list[RawJobPosting]:
        b = self._board
        api_url = f"https://{b.tenant}.{b.wd}.myworkdayjobs.com/wday/cxs/{b.tenant}/{b.site}/jobs"
        base_web = f"https://{b.tenant}.{b.wd}.myworkdayjobs.com/{b.site}"
        out: list[RawJobPosting] = []
        seen: set[str] = set()
        for kw in self._search_terms:
            data = self._http.post_json(
                api_url,
                {"appliedFacets": {}, "limit": 20, "offset": 0, "searchText": kw},
            )
            for j in data.get("jobPostings", []):
                title = (j.get("title") or "").strip()
                ext_path = j.get("externalPath") or ""
                if not title or not ext_path:
                    continue
                loc = (j.get("locationsText") or kw).strip()
                bullets = j.get("bulletFields") or []
                eid = str(bullets[0] if bullets else ext_path.rsplit("/", 1)[-1])
                if eid in seen:
                    continue
                seen.add(eid)
                self._detail_urls[eid] = (
                    f"https://{b.tenant}.{b.wd}.myworkdayjobs.com/wday/cxs/{b.tenant}/{b.site}{ext_path}"
                )
                out.append(
                    RawJobPosting(
                        source="workday",
                        board_slug=b.slug,
                        external_id=eid,
                        company=b.name,
                        title=title,
                        location=loc,
                        url=f"{base_web}{ext_path}",
                        updated_at=(j.get("postedOn") or "")[:20],
                        tier=b.tier,
                        channel=OutreachChannel.ATS_FORM,
                    )
                )
        return out

    def enrich_posting(self, posting: RawJobPosting) -> RawJobPosting:
        detail_url = self._detail_urls.get(posting.external_id)
        if not detail_url or posting.jd_text:
            return posting
        try:
            data = self._http.get_json(detail_url)
            desc = strip_html((data.get("jobPostingInfo") or {}).get("jobDescription", ""))
            return replace(posting, jd_text=desc)
        except Exception:
            return posting


class SmartRecruitersSource:
    def __init__(self, board: BoardDescriptor, http: ResilientHttpClient, query: str = "India") -> None:
        self._board = board
        self._http = http
        self._query = query

    @property
    def name(self) -> str:
        return f"smartrecruiters/{self._board.slug}"

    def fetch_postings(self) -> list[RawJobPosting]:
        data = self._http.get_json(
            f"https://api.smartrecruiters.com/v1/companies/{self._board.slug}/postings?limit=100&q={self._query}"
        )
        out: list[RawJobPosting] = []
        for j in data.get("content", []):
            title = (j.get("name") or "").strip()
            pid = str(j.get("id") or "")
            if not title or not pid:
                continue
            loc_obj = j.get("location") or {}
            loc = ", ".join(filter(None, [loc_obj.get("city"), loc_obj.get("region"), loc_obj.get("country")]))
            is_rem = bool(loc_obj.get("remote"))
            if is_rem and "remote" not in loc.lower():
                loc = f"{loc} (Remote)" if loc else "Remote"
            out.append(
                RawJobPosting(
                    source="smartrecruiters",
                    board_slug=self._board.slug,
                    external_id=pid,
                    company=self._board.name,
                    title=title,
                    location=loc,
                    url=f"https://jobs.smartrecruiters.com/{self._board.slug}/{pid}",
                    updated_at=(j.get("releasedDate") or "")[:10],
                    tier=self._board.tier,
                    is_remote_hint=is_rem,
                    channel=OutreachChannel.ATS_FORM,
                )
            )
        return out

    def enrich_posting(self, posting: RawJobPosting) -> RawJobPosting:
        if posting.jd_text:
            return posting
        try:
            data = self._http.get_json(
                f"https://api.smartrecruiters.com/v1/companies/{posting.board_slug}/postings/{posting.external_id}"
            )
            sections = (data.get("jobAd") or {}).get("sections") or {}
            txt = " ".join(
                strip_html((sec or {}).get("text", ""))
                for sec in sections.values()
                if isinstance(sec, dict)
            )
            return replace(posting, jd_text=txt)
        except Exception:
            return posting


def build_board_source(board: BoardDescriptor, http: ResilientHttpClient):
    ats = board.ats.lower()
    if ats == "greenhouse":
        return GreenhouseSource(board, http)
    if ats == "ashby":
        return AshbySource(board, http)
    if ats == "lever":
        return LeverSource(board, http)
    if ats == "workday":
        return WorkdaySource(board, http)
    if ats == "smartrecruiters":
        return SmartRecruitersSource(board, http)
    raise ValueError(f"Unsupported ATS provider: {board.ats}")
