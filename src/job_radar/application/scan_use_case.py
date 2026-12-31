"""ScanUseCase — concurrent multi-source discovery, policy filtering, scoring, and dedup."""

from __future__ import annotations

import concurrent.futures
import datetime as dt

from job_radar.domain.models import (
    CandidateProfile,
    JobStatus,
    RawJobPosting,
    ScanSummary,
    ScoredJob,
)
from job_radar.domain.policies import JobFilterPolicy
from job_radar.domain.ports import JobRepositoryPort, JobSourcePort, NotifierPort
from job_radar.domain.scoring import WeightedJobScorer


class ScanUseCase:
    def __init__(
        self,
        profile: CandidateProfile,
        sources: list[JobSourcePort],
        repo: JobRepositoryPort,
        notifier: NotifierPort | None = None,
        max_workers: int = 32,
    ) -> None:
        self._profile = profile
        self._sources = sources
        self._repo = repo
        self._notifier = notifier
        self._max_workers = max_workers
        self._policy = JobFilterPolicy(profile)
        self._scorer = WeightedJobScorer(profile)

    def execute(self) -> ScanSummary:
        now = dt.datetime.now(dt.timezone.utc).isoformat()
        ok_cnt = 0
        failed: list[str] = []
        candidates: list[tuple[JobSourcePort, RawJobPosting, str]] = []

        def fetch_one(src: JobSourcePort) -> tuple[JobSourcePort, list[RawJobPosting] | None, str]:
            try:
                return src, src.fetch_postings(), ""
            except Exception as e:
                return src, None, str(e)

        with concurrent.futures.ThreadPoolExecutor(max_workers=self._max_workers) as ex:
            for src, postings, err in ex.map(fetch_one, self._sources):
                if postings is None:
                    failed.append(f"{src.name}: {err}")
                    continue
                ok_cnt += 1
                for p in postings:
                    # Social posts & HN already come pre-targeted; ATS boards require location + title gate
                    if p.source in ("serper_posts", "hackernews"):
                        ok_loc, loc_kind = self._policy.match_location(p.location, p.is_remote_hint)
                        if p.source == "serper_posts":
                            loc_kind = loc_kind or "target_region"
                            ok_loc = True
                        if not ok_loc:
                            continue
                        candidates.append((src, p, loc_kind))
                        continue

                    ok_loc, loc_kind = self._policy.match_location(p.location, p.is_remote_hint)
                    if ok_loc and self._policy.match_title(p.title):
                        candidates.append((src, p, loc_kind))

        existing_keys = self._repo.get_existing_keys()
        to_enrich: list[tuple[int, JobSourcePort, RawJobPosting]] = []
        for idx, (src, p, _loc_kind) in enumerate(candidates):
            if p.job_key not in existing_keys and len(p.jd_text) < 250:
                to_enrich.append((idx, src, p))

        enriched_map: dict[int, RawJobPosting] = {}
        if to_enrich:
            def enrich_one(item: tuple[int, JobSourcePort, RawJobPosting]) -> tuple[int, RawJobPosting]:
                i, src, p = item
                return i, src.enrich_posting(p)

            with concurrent.futures.ThreadPoolExecutor(max_workers=min(12, self._max_workers)) as ex:
                for idx, enriched in ex.map(enrich_one, to_enrich):
                    enriched_map[idx] = enriched

        new_matches: list[ScoredJob] = []
        for idx, (_src, p, loc_kind) in enumerate(candidates):
            posting = enriched_map.get(idx, p)
            jk = posting.job_key
            if jk in existing_keys:
                self._repo.touch_seen(jk, now, posting.updated_at)
                continue

            if self._policy.is_region_blocked_in_jd(loc_kind, posting.jd_text):
                continue

            breakdown = self._scorer.score(posting, loc_kind)
            scored = ScoredJob(
                posting=posting,
                score=breakdown,
                status=JobStatus.NEW,
                first_seen_at=now,
                last_seen_at=now,
            )
            inserted = self._repo.upsert_scored_job(scored)
            existing_keys.add(jk)
            if (
                inserted
                and self._policy.is_yoe_acceptable(breakdown.yoe_min)
                and breakdown.total >= self._profile.min_score
            ):
                new_matches.append(scored)

        new_matches.sort(key=lambda j: -j.score.total)
        active = self._repo.list_active_jobs(
            max_yoe=self._profile.max_required_yoe,
            min_score=self._profile.min_score,
            limit=500,
        )
        summary = ScanSummary(
            sources_ok=ok_cnt,
            sources_failed=len(failed),
            failed_labels=tuple(failed[:20]),
            candidates_inspected=len(candidates),
            new_matches=tuple(new_matches),
            total_active_queue=len(active),
            scanned_at=dt.datetime.now().strftime("%Y-%m-%d %H:%M"),
        )
        if self._notifier:
            self._notifier.notify(summary)
        return summary
