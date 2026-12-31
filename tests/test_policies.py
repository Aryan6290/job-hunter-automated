"""Unit tests for domain policies (location, title, YOE, email hygiene)."""

from __future__ import annotations

import unittest

from job_radar.domain.policies import JobFilterPolicy
from tests.fixtures import make_profile


class JobFilterPolicyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.profile = make_profile()
        self.policy = JobFilterPolicy(self.profile)

    def test_location_matches_target_region(self) -> None:
        self.assertEqual(self.policy.match_location("Bengaluru, Karnataka"), (True, "target_region"))
        self.assertEqual(self.policy.match_location("Remote - India"), (True, "target_region"))
        self.assertEqual(self.policy.match_location("Hyderabad"), (True, "target_region"))

    def test_location_matches_global_remote_only_when_unrestricted(self) -> None:
        self.assertEqual(self.policy.match_location("Remote"), (True, "remote"))
        self.assertEqual(self.policy.match_location("Remote - Global"), (True, "remote"))
        self.assertEqual(self.policy.match_location("", is_remote_hint=True), (True, "remote"))

    def test_location_rejects_us_and_foreign_remote_false_positives(self) -> None:
        self.assertEqual(self.policy.match_location("Remote - USA"), (False, ""))
        self.assertEqual(self.policy.match_location("Remote - North America"), (False, ""))
        self.assertEqual(self.policy.match_location("Austin, TX"), (False, ""))
        self.assertEqual(self.policy.match_location("Warsaw, Poland", is_remote_hint=True), (False, ""))
        self.assertEqual(self.policy.match_location("San Francisco, CA", is_remote_hint=True), (False, ""))

    def test_title_inclusions_and_exclusions(self) -> None:
        self.assertTrue(self.policy.match_title("Software Engineer II (Backend)"))
        self.assertTrue(self.policy.match_title("SDE-2, Payments Platform"))
        self.assertTrue(self.policy.match_title("Founding Engineer - Backend"))
        self.assertTrue(self.policy.match_title("Solutions Engineer"))

        self.assertFalse(self.policy.match_title("Senior DevOps Engineer"))
        self.assertFalse(self.policy.match_title("Site Reliability Engineer (SRE)"))
        self.assertFalse(self.policy.match_title("Software Development Engineer in Test II"))
        self.assertFalse(self.policy.match_title("Staff Backend Software Engineer"))
        self.assertFalse(self.policy.match_title("Software Engineer Intern"))
        self.assertFalse(self.policy.match_title("Frontend Software Engineer"))

    def test_region_blocked_in_jd_only_triggers_for_remote(self) -> None:
        us_jd = "Applicants must reside in the United States and hold US work authorization."
        self.assertTrue(self.policy.is_region_blocked_in_jd("remote", us_jd))
        self.assertFalse(self.policy.is_region_blocked_in_jd("target_region", us_jd))
        self.assertFalse(self.policy.is_region_blocked_in_jd("remote", "Distributed global engineering team."))

    def test_parse_yoe_extracts_ranges_and_ignores_company_history(self) -> None:
        b1 = JobFilterPolicy.parse_yoe("We require 3+ years of backend engineering experience in Java or Go.")
        self.assertEqual(b1.yoe_min, 3)

        b2 = JobFilterPolicy.parse_yoe("Ideal candidate has 2-4 years of software engineering experience.")
        self.assertEqual(b2.yoe_min, 2)
        self.assertEqual(b2.yoe_max, 4)

        b3 = JobFilterPolicy.parse_yoe("Our company was founded over 50 years ago and serves global customers.")
        self.assertIsNone(b3.yoe_min)

    def test_extract_clean_emails_filters_blocked_and_deduplicates(self) -> None:
        text = (
            "Email founders@acme.io or noreply@acme.io! Also CC hiring@acme.io. "
            "Do not use test@example.com or FOUNDERS@ACME.IO."
        )
        blocked = ("noreply@", "example.com")
        self.assertEqual(
            JobFilterPolicy.extract_clean_emails(text, blocked),
            ("founders@acme.io", "hiring@acme.io"),
        )


if __name__ == "__main__":
    unittest.main()
