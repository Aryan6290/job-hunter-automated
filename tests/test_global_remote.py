"""Unit tests for global-remote foreign-currency adapters and scoring boosts."""

from __future__ import annotations

import unittest

from job_radar.domain.policies import JobFilterPolicy
from job_radar.domain.scoring import WeightedJobScorer
from job_radar.infrastructure.sources.global_remote import (
    HimalayasRemoteSource,
    JobicySource,
    RemoteOkSource,
    RemotiveSource,
    WeWorkRemotelySource,
)
from tests.fixtures import make_profile


class GlobalRemoteTests(unittest.TestCase):
    def setUp(self) -> None:
        self.profile = make_profile()
        self.policy = JobFilterPolicy(self.profile)
        self.scorer = WeightedJobScorer(self.profile)

    def test_himalayas_parse_worldwide_and_usd_currency_boost(self) -> None:
        posting = HimalayasRemoteSource.parse_job(
            {
                "title": "Senior Backend Engineer (Go)",
                "companyName": "GlobalScale",
                "applicationLink": "https://himalayas.app/jobs/1",
                "locationRestrictions": [],
                "currency": "USD",
                "minSalary": 80000,
                "maxSalary": 110000,
                "salaryPeriod": "year",
                "excerpt": "3+ years in Go, Kafka, AWS, distributed systems.",
            }
        )
        assert posting is not None
        ok, kind = self.policy.match_location(posting.location, posting.is_remote_hint)
        self.assertTrue(ok)
        self.assertEqual(kind, "remote")
        breakdown = self.scorer.score(posting, kind)
        self.assertIn("Foreign Currency", breakdown.matched_skills)
        self.assertIn("USD 80,000-110,000/year", posting.jd_text)

    def test_remoteok_and_remotive_and_jobicy_parsers(self) -> None:
        r_ok = RemoteOkSource.parse_job(
            {
                "id": "901",
                "position": "Backend Engineer",
                "company": "AcmeRemote",
                "location": "",
                "salary_min": 70000,
                "salary_max": 95000,
                "tags": ["python", "aws"],
                "apply_url": "https://remoteok.com/l/901",
            }
        )
        assert r_ok is not None
        self.assertEqual(r_ok.location, "Worldwide")
        self.assertIn("USD 70,000-95,000/year", r_ok.jd_text)

        rem = RemotiveSource.parse_job(
            {
                "id": 42,
                "title": "Software Engineer - Payments",
                "company_name": "EuroPay",
                "candidate_required_location": "Worldwide",
                "salary": "€65k - €85k",
                "url": "https://remotive.com/jobs/42",
                "description": "<p>Java Spring Boot payments.</p>",
            }
        )
        assert rem is not None
        self.assertIn("€65k - €85k", rem.jd_text)

        jobicy = JobicySource.parse_job(
            {
                "id": 88,
                "jobTitle": "Backend Software Engineer",
                "companyName": "DubaiFin",
                "jobGeo": "Anywhere",
                "salaryCurrency": "AED",
                "annualSalaryMin": 240000,
                "annualSalaryMax": 300000,
                "url": "https://jobicy.com/jobs/88",
            }
        )
        assert jobicy is not None
        self.assertIn("AED 240,000-300,000/year", jobicy.jd_text)
        self.assertEqual(self.policy.match_location(jobicy.location, True), (True, "remote"))

    def test_wwr_rss_parses_anywhere_in_the_world_and_rejects_us_only(self) -> None:
        rss = """<?xml version="1.0" encoding="UTF-8"?>
        <rss version="2.0"><channel>
          <item>
            <title>Proxify AB: Senior Backend Engineer (Python)</title>
            <region>Anywhere in the World</region>
            <link>https://weworkremotely.com/remote-jobs/proxify-backend?utm_source=rss</link>
            <description><![CDATA[3+ years Python FastAPI AWS USD $80k]]></description>
          </item>
          <item>
            <title>USCorp: Backend Engineer</title>
            <region>USA Only</region>
            <link>https://weworkremotely.com/remote-jobs/uscorp-backend</link>
            <description><![CDATA[Go backend]]></description>
          </item>
        </channel></rss>"""
        postings = WeWorkRemotelySource.parse_rss(rss)
        self.assertEqual(len(postings), 2)
        self.assertEqual(postings[0].company, "Proxify AB")
        self.assertEqual(postings[0].url, "https://weworkremotely.com/remote-jobs/proxify-backend")
        self.assertEqual(self.policy.match_location(postings[0].location, True), (True, "remote"))
        self.assertEqual(self.policy.match_location(postings[1].location, True), (False, ""))


if __name__ == "__main__":
    unittest.main()
