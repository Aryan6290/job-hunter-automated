"""VC portfolio job board adapters (Consider, Getro v2, and Y Combinator Jobs)."""

from __future__ import annotations

import hashlib
import html
import http.cookiejar
import json
import re
import urllib.request

from dataclasses import replace

from job_radar.domain.models import RawJobPosting, VcBoardDescriptor
from job_radar.domain.ports import JobSourcePort
from job_radar.infrastructure.http_client import DEFAULT_USER_AGENT, ResilientHttpClient, strip_html

_CSRF_RE = re.compile(r'csrf[^"\']*["\']\s*[:=]\s*["\']([^"\']+)["\']', re.I)
_INERTIA_PAGE_RE = re.compile(r'data-page="([^"]+)"')


def _enrich_from_page(posting: RawJobPosting, http: ResilientHttpClient | None) -> RawJobPosting:
    """Best-effort JD fetch from the target job URL so skill/YOE scoring sees real requirements."""
    if http is None or not posting.url:
        return posting
    try:
        raw_html = http.get_text(posting.url, timeout=10)
        text = strip_html(raw_html)
        if len(text) > 120:
            merged = f"{posting.jd_text} {text[:6000]}".strip()
            return replace(posting, jd_text=merged)
    except Exception:
        pass
    return posting


class ConsiderBoardSource:
    """Adapter for Consider-powered VC boards (Lightspeed, Peak XV, Bessemer, Sequoia, Kleiner Perkins)."""

    def __init__(self, board: VcBoardDescriptor, http: ResilientHttpClient | None = None) -> None:
        self._board = board
        self._http = http  # reserved for future enrichment if needed

    @property
    def name(self) -> str:
        return f"consider:{self._board.board_id}"

    def _acquire_session(self) -> tuple[urllib.request.OpenerDirector, str]:
        cj = http.cookiejar.CookieJar()
        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
        base = self._board.base_url.rstrip("/")
        req = urllib.request.Request(f"{base}/jobs", headers={"User-Agent": DEFAULT_USER_AGENT})
        with opener.open(req, timeout=15) as resp:
            body = resp.read().decode("utf-8", "replace")
        csrf = ""
        m = _CSRF_RE.search(body)
        if m:
            csrf = m.group(1)
        for c in cj:
            if "csrf" in c.name.lower() or "xsrf" in c.name.lower():
                csrf = c.value
        return opener, csrf

    def fetch_postings(self) -> list[RawJobPosting]:
        opener, csrf = self._acquire_session()
        base = self._board.base_url.rstrip("/")
        endpoint = f"{base}/api-boards/search-jobs"
        headers = {
            "User-Agent": DEFAULT_USER_AGENT,
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Origin": base,
            "Referer": f"{base}/jobs",
        }
        if csrf:
            headers["x-csrf-token"] = csrf
            headers["x-xsrf-token"] = csrf

        postings: list[RawJobPosting] = []
        seen_ids: set[str] = set()
        sequence: str | None = None
        page_size = 50

        for _ in range(self._board.max_pages):
            meta: dict[str, object] = {"size": page_size}
            if sequence:
                meta["sequence"] = sequence
            query: dict[str, object] = {}
            if self._board.locations:
                query["locations"] = list(self._board.locations)
            payload = {
                "meta": meta,
                "board": {"id": self._board.board_id, "isParent": True},
                "query": query,
            }
            req = urllib.request.Request(endpoint, data=json.dumps(payload).encode("utf-8"), headers=headers)
            with opener.open(req, timeout=15) as resp:
                data = json.loads(resp.read().decode("utf-8", "replace"))

            jobs = data.get("jobs") or []
            if not jobs:
                break
            for j in jobs:
                parsed = self.parse_job(j, self._board)
                if parsed and parsed.external_id not in seen_ids:
                    seen_ids.add(parsed.external_id)
                    postings.append(parsed)

            next_seq = (data.get("meta") or {}).get("sequence")
            if not next_seq or next_seq == sequence or len(jobs) < page_size:
                break
            sequence = str(next_seq)

        return postings

    def enrich_posting(self, posting: RawJobPosting) -> RawJobPosting:
        return _enrich_from_page(posting, self._http)

    @staticmethod
    def parse_job(j: dict[str, object], board: VcBoardDescriptor) -> RawJobPosting | None:
        title = str(j.get("title") or "").strip()
        company = str(j.get("companyName") or "").strip()
        url = str(j.get("applyUrl") or j.get("url") or "").strip()
        if not (title and company and url):
            return None

        raw_id = str(j.get("jobId") or hashlib.sha256(url.encode()).hexdigest()[:14])
        locs = j.get("locations") or []
        loc_str = ", ".join(str(x) for x in locs if x) if isinstance(locs, list) else str(locs)
        is_remote = bool(j.get("remote"))

        # Synthesize rich JD metadata directly from Consider's structured fields
        jd_parts: list[str] = [f"VC Portfolio: {board.name}."]
        min_yoe = j.get("minYearsExp")
        max_yoe = j.get("maxYearsExp")
        if isinstance(min_yoe, (int, float)) and min_yoe > 0:
            if isinstance(max_yoe, (int, float)) and max_yoe >= min_yoe:
                jd_parts.append(f"Requires {int(min_yoe)}-{int(max_yoe)} years of engineering experience.")
            else:
                jd_parts.append(f"Requires {int(min_yoe)}+ years of engineering experience.")

        depts = j.get("departments") or []
        if isinstance(depts, list) and depts:
            jd_parts.append("Departments: " + ", ".join(str(d) for d in depts if d) + ".")

        skills: list[str] = []
        for key in ("skills", "requiredSkills", "preferredSkills"):
            vals = j.get(key) or []
            if isinstance(vals, list):
                for v in vals:
                    if isinstance(v, dict) and v.get("name"):
                        skills.append(str(v["name"]))
                    elif isinstance(v, str) and v:
                        skills.append(v)
        if skills:
            jd_parts.append("Skills: " + ", ".join(dict.fromkeys(skills)) + ".")

        return RawJobPosting(
            source="consider",
            board_slug=board.board_id,
            external_id=raw_id,
            company=f"{company} ({board.name})",
            title=title,
            location=loc_str or ("Remote" if is_remote else ""),
            url=url,
            jd_text=" ".join(jd_parts),
            updated_at=str(j.get("timeStamp") or ""),
            tier=board.tier,
            is_remote_hint=is_remote,
        )


class GetroBoardSource:
    """Adapter for Getro v2 VC boards (Accel, General Catalyst, Khosla Ventures, 3one4 Capital)."""

    def __init__(self, board: VcBoardDescriptor, http: ResilientHttpClient) -> None:
        self._board = board
        self._http = http

    @property
    def name(self) -> str:
        return f"getro:{self._board.board_id}"

    def fetch_postings(self) -> list[RawJobPosting]:
        endpoint = f"https://api.getro.com/api/v2/collections/{self._board.board_id}/search/jobs"
        origin = self._board.base_url.rstrip("/")
        headers = {
            "Accept": "application/json",
            "Origin": origin,
            "Referer": f"{origin}/jobs",
        }
        postings: list[RawJobPosting] = []
        seen_ids: set[str] = set()
        hits_per_page = 50
        search_queries = ("Software Engineer", "Backend Engineer")

        for q in search_queries:
            for page in range(min(3, self._board.max_pages)):
                filters: dict[str, object] = {"page": page}
                if self._board.locations:
                    filters["searchable_locations"] = list(self._board.locations)
                payload = {
                    "hitsPerPage": hits_per_page,
                    "page": page,
                    "query": q,
                    "filters": filters,
                }
                data = self._http.post_json(endpoint, payload, headers=headers)
                if not isinstance(data, dict):
                    break
                results = data.get("results") or {}
                jobs = results.get("jobs") or []
                if not jobs:
                    break
                for j in jobs:
                    parsed = self.parse_job(j, self._board)
                    if parsed and parsed.external_id not in seen_ids:
                        seen_ids.add(parsed.external_id)
                        postings.append(parsed)
                if len(jobs) < hits_per_page:
                    break
        return postings

    def enrich_posting(self, posting: RawJobPosting) -> RawJobPosting:
        return _enrich_from_page(posting, self._http)

    @staticmethod
    def parse_job(j: dict[str, object], board: VcBoardDescriptor) -> RawJobPosting | None:
        title = str(j.get("title") or "").strip()
        org = j.get("organization") if isinstance(j.get("organization"), dict) else {}
        company = str((org or {}).get("name") or "").strip()
        url = str(j.get("url") or "").strip()
        if not (title and company and url):
            return None

        raw_id = str(j.get("id") or hashlib.sha256(url.encode()).hexdigest()[:14])
        locs = j.get("locations") or []
        loc_str = ", ".join(str(x) for x in locs if x) if isinstance(locs, list) else str(locs)
        work_mode = str(j.get("work_mode") or "").lower()
        is_remote = work_mode == "remote" or "remote" in loc_str.lower()

        jd_parts = [f"VC Portfolio: {board.name}."]
        seniority = str(j.get("seniority") or "").strip()
        if seniority:
            jd_parts.append(f"Seniority: {seniority}.")
        topics = (org or {}).get("topics") or []
        if isinstance(topics, list) and topics:
            jd_parts.append("Industry: " + ", ".join(str(t) for t in topics[:6]) + ".")

        return RawJobPosting(
            source="getro",
            board_slug=str(board.board_id),
            external_id=raw_id,
            company=f"{company} ({board.name})",
            title=title,
            location=loc_str or ("Remote" if is_remote else ""),
            url=url,
            jd_text=" ".join(jd_parts),
            updated_at=str(j.get("created_at") or ""),
            tier=board.tier,
            is_remote_hint=is_remote,
        )


DEFAULT_YC_PATHS: tuple[str, ...] = (
    "/jobs/location/bengaluru",
    "/jobs/location/india",
    "/jobs/role/software-engineer/india",
    "/jobs/role/software-engineer/remote",
)


class YCJobsSource:
    """Adapter for Y Combinator Jobs (parses public Inertia.js data-page JSON)."""

    BASE_URL = "https://www.ycombinator.com"

    def __init__(
        self,
        http: ResilientHttpClient,
        paths: tuple[str, ...] = DEFAULT_YC_PATHS,
    ) -> None:
        self._http = http
        self._paths = paths

    @property
    def name(self) -> str:
        return "yc_jobs"

    def fetch_postings(self) -> list[RawJobPosting]:
        postings: list[RawJobPosting] = []
        seen_ids: set[str] = set()
        for path in self._paths:
            body = self._http.get_text(f"{self.BASE_URL}{path}")
            for p in self.parse_html(body):
                if p.external_id not in seen_ids:
                    seen_ids.add(p.external_id)
                    postings.append(p)
        return postings

    def enrich_posting(self, posting: RawJobPosting) -> RawJobPosting:
        return _enrich_from_page(posting, self._http)

    @classmethod
    def parse_html(cls, body: str) -> list[RawJobPosting]:
        m = _INERTIA_PAGE_RE.search(body or "")
        if not m:
            return []
        try:
            page = json.loads(html.unescape(m.group(1)))
        except Exception:
            return []
        jobs = (page.get("props") or {}).get("jobPostings") or []
        out: list[RawJobPosting] = []
        for j in jobs:
            if not isinstance(j, dict):
                continue
            title = str(j.get("title") or "").strip()
            company = str(j.get("companyName") or "").strip()
            rel_url = str(j.get("url") or j.get("applyUrl") or "").strip()
            if not (title and company and rel_url):
                continue
            full_url = rel_url if rel_url.startswith("http") else f"{cls.BASE_URL}{rel_url}"
            ext_id = str(j.get("id") or hashlib.sha256(full_url.encode()).hexdigest()[:14])
            loc = str(j.get("location") or "").strip()
            batch = str(j.get("companyBatchName") or "").strip()
            one_liner = str(j.get("companyOneLiner") or "").strip()
            min_exp = str(j.get("minExperience") or "").strip()
            salary = str(j.get("salaryRange") or "").strip()
            skills = j.get("skills") or []
            skills_str = ", ".join(str(s) for s in skills if s) if isinstance(skills, list) else ""

            jd_parts = [f"Y Combinator ({batch})" if batch else "Y Combinator"]
            if one_liner:
                jd_parts.append(one_liner)
            if min_exp:
                jd_parts.append(f"Minimum {min_exp} of experience.")
            if skills_str:
                jd_parts.append(f"Skills: {skills_str}.")
            if salary:
                jd_parts.append(f"Compensation: {salary}.")

            label_company = f"{company} (YC {batch})" if batch else f"{company} (YC)"
            out.append(
                RawJobPosting(
                    source="yc_jobs",
                    board_slug="ycombinator",
                    external_id=ext_id,
                    company=label_company,
                    title=title,
                    location=loc,
                    url=full_url,
                    jd_text=" ".join(jd_parts),
                    updated_at=str(j.get("lastActive") or j.get("createdAt") or ""),
                    tier=1,
                    is_remote_hint="remote" in loc.lower(),
                )
            )
        return out


DEFAULT_VC_BOARDS: tuple[VcBoardDescriptor, ...] = (
    VcBoardDescriptor("Lightspeed", "consider", "https://jobs.lsvp.com", "lightspeed", tier=1, locations=("India",), max_pages=6),
    VcBoardDescriptor("Peak XV", "consider", "https://careers.peakxv.com", "sequoia-capital-india", tier=1, locations=("India",), max_pages=6),
    VcBoardDescriptor("Bessemer", "consider", "https://jobs.bvp.com", "bessemer-ventures", tier=1, locations=("India",), max_pages=4),
    VcBoardDescriptor("Sequoia", "consider", "https://jobs.sequoiacap.com", "sequoia-capital", tier=1, locations=("India",), max_pages=4),
    VcBoardDescriptor("Kleiner Perkins", "consider", "https://jobs.kleinerperkins.com", "kleiner-perkins", tier=1, locations=("India",), max_pages=3),
    VcBoardDescriptor("Accel", "getro", "https://jobs.accel.com", "8672", tier=1, locations=("India",), max_pages=6),
    VcBoardDescriptor("General Catalyst", "getro", "https://jobs.generalcatalyst.com", "222", tier=1, locations=("India",), max_pages=4),
    VcBoardDescriptor("Khosla Ventures", "getro", "https://jobs.khoslaventures.com", "257", tier=1, locations=("India",), max_pages=3),
    VcBoardDescriptor("3one4 Capital", "getro", "https://3one4capital.getro.com", "51275", tier=1, locations=("India",), max_pages=4),
)


def build_vc_board_source(board: VcBoardDescriptor, http: ResilientHttpClient) -> JobSourcePort:
    provider = board.provider.lower()
    if provider == "consider":
        return ConsiderBoardSource(board, http)
    if provider == "getro":
        return GetroBoardSource(board, http)
    raise ValueError(f"Unsupported VC board provider: {board.provider}")
