"""Unit tests for WeightedJobScorer."""

from __future__ import annotations

import unittest

from job_radar.domain.models import RawJobPosting
from job_radar.domain.scoring import WeightedJobScorer
from tests.fixtures import make_profile


class WeightedJobScorerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.scorer = WeightedJobScorer(make_profile())

    def test_high_fit_tier1_bengaluru_payments_role_scores_high(self) -> None:
        posting = RawJobPosting(
            source="greenhouse",
            board_slug="stripe",
            external_id="101",
            company="Stripe",
            title="Software Engineer II - Payments Backend",
            location="Bengaluru, India",
            url="https://boards.greenhouse.io/stripe/jobs/101",
            jd_text="Requires 3+ years of backend experience in Java, Spring Boot, UPI payments reconciliation, and Go.",
            tier=1,
        )
        breakdown = self.scorer.score(posting, loc_kind="target_region")
        # 15 (tier1) + 10 (Java/Spring) + 10 (Go) + 12 (Payments) + 10 (primary city) + 14 (YOE sweet spot) + 8 (role)
        self.assertEqual(breakdown.total, 79)
        self.assertEqual(breakdown.yoe_min, 3)
        self.assertIn("Payments", breakdown.matched_skills)
        self.assertIn("Java/Spring", breakdown.matched_skills)

    def test_excessive_yoe_penalizes_score(self) -> None:
        sweet = RawJobPosting(
            source="ashby",
            board_slug="acme",
            external_id="1",
            company="Acme",
            title="Backend Software Engineer",
            location="Bengaluru",
            url="https://jobs.ashbyhq.com/acme/1",
            jd_text="3+ years of Python and Go engineering experience.",
            tier=2,
        )
        senior = RawJobPosting(
            source="ashby",
            board_slug="acme",
            external_id="2",
            company="Acme",
            title="Backend Software Engineer",
            location="Bengaluru",
            url="https://jobs.ashbyhq.com/acme/2",
            jd_text="8+ years of Python and Go engineering experience.",
            tier=2,
        )
        s_sweet = self.scorer.score(sweet, "target_region")
        s_senior = self.scorer.score(senior, "target_region")
        self.assertGreater(s_sweet.total, s_senior.total + 30)
        self.assertGreaterEqual(s_senior.total, 0)


if __name__ == "__main__":
    unittest.main()
