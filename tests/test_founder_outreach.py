"""Unit tests for global high-currency founder outreach discovery & personalization."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from job_radar.application.founder_outreach_use_case import FounderOutreachUseCase
from job_radar.domain.founder_outreach import (
    FounderLead,
    build_payments_angle,
    classify_region_and_overlap,
    extract_domain,
    is_payments_fintech_startup,
    render_founder_email,
)
from job_radar.domain.models import OutreachMessage, OutreachStatus
from job_radar.infrastructure.persistence.sqlite_repo import SqliteJobRepository
from job_radar.infrastructure.sources.founder_discovery import pick_best_company_email
from tests.fixtures import make_profile


class _FakePort:
    def __init__(self, name: str = "smtp") -> None:
        self._name = name
        self.sent: list[OutreachMessage] = []

    @property
    def name(self) -> str:
        return self._name

    def deliver(self, message: OutreachMessage, dry_run: bool = False) -> tuple[OutreachStatus, str]:
        if dry_run:
            return OutreachStatus.DRAFTED, "dry-run"
        self.sent.append(message)
        return OutreachStatus.SENT, "sent"


class FounderOutreachTests(unittest.TestCase):
    def test_region_classification_and_domain_extraction(self) -> None:
        self.assertEqual(extract_domain("https://www.Owny.com/about"), "owny.com")
        reg, cur, ov = classify_region_and_overlap("Dubai, UAE")
        self.assertEqual((reg, cur), ("UAE / Dubai", "AED / USD"))
        self.assertIn("1.5h", ov)

        reg2, cur2, _ = classify_region_and_overlap("London, United Kingdom")
        self.assertEqual((reg2, cur2), ("UK", "GBP / USD"))

        reg3, cur3, _ = classify_region_and_overlap("Sydney, Australia")
        self.assertEqual((reg3, cur3), ("Australia", "AUD / USD"))

    def test_fintech_filter_and_payments_angle_personalization(self) -> None:
        self.assertTrue(is_payments_fintech_startup("Cross-border stablecoin treasury & payout rails", 12))
        self.assertFalse(is_payments_fintech_startup("Cross-border payments giant", 200, max_team_size=45))
        self.assertFalse(is_payments_fintech_startup("Biotech therapeutics for oncology", 10))

        focus, hook = build_payments_angle("Cross-border stablecoin settlement for MENA", "")
        self.assertEqual(focus, "Payments & Reconciliation")
        self.assertIn("reconciled", hook.lower())

    def test_pick_best_company_email_prefers_same_domain_founders(self) -> None:
        emails = ("info@thirdparty.com", "hello@payco.io", "founders@payco.io")
        self.assertEqual(pick_best_company_email(emails, "payco.io"), "founders@payco.io")

    def test_render_founder_email_includes_bolding_and_region_overlap(self) -> None:
        lead = FounderLead(
            company="PayBridge",
            domain="paybridge.io",
            website="https://paybridge.io",
            region="UAE / Dubai",
            currency_hint="AED / USD",
            overlap_note="only 1.5h ahead of Dubai (full workday overlap)",
            stage="YC W25",
            team_size=8,
            one_liner="Cross-border B2B settlement rails for GCC merchants",
            product_context="Multi-currency treasury & settlement",
            founder_name="Tariq Ali",
            contact_email="tariq@paybridge.io",
            email_source="public_page",
            mx_valid=True,
            source="yc_fintech",
            source_url="https://www.ycombinator.com/companies/paybridge",
        )
        msg = render_founder_email(make_profile(), lead)
        self.assertIn("Hi Tariq,", msg.body)
        self.assertIn("**PayBridge**", msg.body)
        self.assertIn("1.5h ahead of Dubai", msg.body)
        self.assertIn("**B2B contractor**", msg.body)
        self.assertIn("Remote (UAE / Dubai)", msg.subject)

    def test_founder_outreach_use_case_enforces_mx_dedup_and_cap(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = SqliteJobRepository(Path(td) / "jobs.db")
            try:
                leads = [
                    FounderLead("GoodCo", "goodco.io", "https://goodco.io", "UK", "GBP / USD", "overlap", "YC W25", 10, "Billing infra", "", "", "founders@goodco.io", "public_page", True, "yc_fintech", "https://yc/1"),
                    FounderLead("DupDomain", "goodco.io", "https://goodco.io", "UK", "GBP / USD", "overlap", "YC W25", 10, "Billing infra", "", "", "cto@goodco.io", "public_page", True, "yc_fintech", "https://yc/1"),
                    FounderLead("NoMx", "dead.invalid", "https://dead.invalid", "US", "USD", "overlap", "YC W25", 5, "Payments", "", "", "hi@dead.invalid", "public_page", False, "yc_fintech", "https://yc/2"),
                    FounderLead("SecondCo", "second.io", "https://second.io", "US", "USD", "overlap", "YC S25", 6, "Payments", "", "", "hiring@second.io", "public_page", True, "yc_fintech", "https://yc/3"),
                ]
                port = _FakePort("smtp")
                uc = FounderOutreachUseCase(make_profile(max_daily_sends=1), repo, port)
                q_path = Path(td) / "queue.md"
                res = uc.execute(leads, queue_md_path=q_path, dry_run=False, limit=5)
                self.assertEqual(res.mx_verified_with_email, 3)
                self.assertEqual(res.processed, 1)
                self.assertEqual(res.skipped_duplicate, 1)
                self.assertEqual(res.skipped_cap, 1)
                self.assertTrue(q_path.exists())
                self.assertEqual([m.recipient_email for m in port.sent], ["founders@goodco.io"])
            finally:
                repo.close()


if __name__ == "__main__":
    unittest.main()
