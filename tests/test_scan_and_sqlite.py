"""Unit tests for ScanUseCase and SqliteJobRepository (dedup, selective enrichment, schema migration)."""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from job_radar.application.scan_use_case import ScanUseCase
from job_radar.domain.models import JobStatus, RawJobPosting
from job_radar.infrastructure.persistence.sqlite_repo import SqliteJobRepository
from tests.fixtures import make_profile


class FakeSource:
    def __init__(self, name: str, postings: list[RawJobPosting], jd_map: dict[str, str] | None = None) -> None:
        self._name = name
        self._postings = postings
        self._jd_map = jd_map or {}
        self.enrich_calls: list[str] = []

    @property
    def name(self) -> str:
        return self._name

    def fetch_postings(self) -> list[RawJobPosting]:
        return list(self._postings)

    def enrich_posting(self, posting: RawJobPosting) -> RawJobPosting:
        self.enrich_calls.append(posting.external_id)
        return replace(posting, jd_text=self._jd_map.get(posting.external_id, posting.jd_text))


class ScanAndSqliteTests(unittest.TestCase):
    def test_scan_dedups_across_runs_enriches_only_new_and_blocks_us_only_jd(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = SqliteJobRepository(Path(td) / "jobs.db")
            try:
                postings = [
                    RawJobPosting(
                        source="greenhouse",
                        board_slug="payco",
                        external_id="1",
                        company="PayCo",
                        title="Software Engineer II - Backend",
                        location="Bengaluru, India",
                        url="https://boards.greenhouse.io/payco/jobs/1",
                        tier=1,
                    ),
                    RawJobPosting(
                        source="greenhouse",
                        board_slug="payco",
                        external_id="2",
                        company="PayCo",
                        title="Backend Engineer",
                        location="Remote",
                        url="https://boards.greenhouse.io/payco/jobs/2",
                        tier=1,
                    ),
                    RawJobPosting(
                        source="greenhouse",
                        board_slug="payco",
                        external_id="3",
                        company="PayCo",
                        title="Senior DevOps Engineer",
                        location="Bengaluru, India",
                        url="https://boards.greenhouse.io/payco/jobs/3",
                        tier=1,
                    ),
                ]
                src = FakeSource(
                    "greenhouse:payco",
                    postings,
                    jd_map={
                        "1": "3+ years in Java, Spring Boot, UPI payments, Kafka.",
                        "2": "Applicants must reside in the United States. Java and Go.",
                    },
                )
                uc = ScanUseCase(make_profile(), [src], repo, max_workers=2)

                # First scan: enriches #1 and #2 (skips #3 DevOps), rejects #2 as US-only JD, saves #1
                s1 = uc.execute()
                self.assertEqual(s1.sources_ok, 1)
                self.assertEqual(len(s1.new_matches), 1)
                self.assertEqual(s1.new_matches[0].posting.external_id, "1")
                self.assertEqual(sorted(src.enrich_calls), ["1", "2"])

                # Second scan: #1 is already cached so enrich_posting is NOT called for #1 again
                src.enrich_calls.clear()
                s2 = uc.execute()
                self.assertEqual(len(s2.new_matches), 0)
                self.assertNotIn("1", src.enrich_calls)

                # Mark status by external_id works
                updated = repo.update_status("1", JobStatus.SUBMITTED)
                self.assertEqual(updated, 1)
                self.assertEqual(repo.stats().get("jobs_submitted"), 1)
            finally:
                repo.close()

    def test_sqlite_migrates_legacy_jobs_table_without_data_loss(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "legacy.db"
            conn = sqlite3.connect(str(db_path))
            conn.execute(
                """
                CREATE TABLE jobs (
                    job_key TEXT PRIMARY KEY,
                    company TEXT NOT NULL,
                    ats TEXT NOT NULL,
                    slug TEXT NOT NULL,
                    external_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    location TEXT NOT NULL,
                    loc_kind TEXT NOT NULL,
                    url TEXT NOT NULL,
                    yoe_min INTEGER,
                    yoe_max INTEGER,
                    yoe_raw TEXT,
                    score INTEGER NOT NULL,
                    matched_skills TEXT,
                    tier INTEGER DEFAULT 2,
                    status TEXT NOT NULL DEFAULT 'new',
                    first_seen_at TEXT NOT NULL,
                    last_seen_at TEXT NOT NULL,
                    updated_at TEXT
                )
                """
            )
            conn.execute(
                """
                INSERT INTO jobs VALUES (
                    'greenhouse:stripe:99', 'Stripe', 'greenhouse', 'stripe', '99',
                    'Backend Engineer', 'Bengaluru', 'target_region', 'https://stripe.com/99',
                    3, 5, '3-5y', 88, 'Java, Go', 1, 'new', '2026-12-01', '2026-12-01', ''
                )
                """
            )
            conn.commit()
            conn.close()

            repo = SqliteJobRepository(db_path)
            try:
                active = repo.list_active_jobs(max_yoe=5, min_score=55)
                self.assertEqual(len(active), 1)
                self.assertEqual(active[0].posting.company, "Stripe")
                self.assertEqual(active[0].posting.contact_emails, ())
            finally:
                repo.close()


if __name__ == "__main__":
    unittest.main()
