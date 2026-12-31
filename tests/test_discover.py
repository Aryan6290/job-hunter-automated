"""Unit tests for DiscoverUseCase and candidate slug generation."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from job_radar.application.discover_use_case import DiscoverUseCase, candidate_slugs
from job_radar.domain.models import RawJobPosting
from job_radar.infrastructure.http_client import ResilientHttpClient
from tests.fixtures import make_profile


class _StubBoardSource:
    def __init__(self, postings: list[RawJobPosting]) -> None:
        self._postings = postings

    @property
    def name(self) -> str:
        return "stub"

    def fetch_postings(self) -> list[RawJobPosting]:
        return self._postings

    def enrich_posting(self, posting: RawJobPosting) -> RawJobPosting:
        return posting


class DiscoverTests(unittest.TestCase):
    def test_candidate_slugs_normalizes_and_deduplicates(self) -> None:
        self.assertEqual(candidate_slugs("Stripe"), ("stripe",))
        self.assertEqual(candidate_slugs("Pine Labs"), ("pinelabs", "pine-labs"))
        self.assertEqual(candidate_slugs("  "), ())

    def test_discover_merges_only_matching_and_non_duplicate_boards(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            catalog = Path(td) / "companies.json"
            catalog.write_text(
                json.dumps({"companies": [{"name": "Stripe", "ats": "greenhouse", "slug": "stripe", "tier": 1}]}),
                encoding="utf-8",
            )

            def fake_build(desc, _http):
                if desc.ats == "greenhouse" and desc.slug == "stripe":
                    return _StubBoardSource(
                        [RawJobPosting("greenhouse", "stripe", "1", "Stripe", "SWE", "Bengaluru", "https://x")]
                    )
                if desc.ats == "ashby" and desc.slug == "razorpay":
                    return _StubBoardSource(
                        [RawJobPosting("ashby", "razorpay", "2", "Razorpay", "SWE", "Bengaluru", "https://y")]
                    )
                if desc.ats == "lever" and desc.slug == "usonly":
                    return _StubBoardSource(
                        [RawJobPosting("lever", "usonly", "3", "USOnly", "SWE", "Austin, TX", "https://z")]
                    )
                return _StubBoardSource([])

            uc = DiscoverUseCase(make_profile(), ResilientHttpClient(), max_workers=2)
            with patch("job_radar.application.discover_use_case.build_board_source", side_effect=fake_build):
                res = uc.execute(["Stripe", "Razorpay", "USOnly"], catalog)

            self.assertEqual(res.probed_companies, 3)
            self.assertEqual(res.added_to_catalog, 1)
            self.assertEqual(res.total_catalog_size, 2)
            saved = json.loads(catalog.read_text(encoding="utf-8"))
            slugs = {(c["ats"], c["slug"]) for c in saved["companies"]}
            self.assertEqual(slugs, {("greenhouse", "stripe"), ("ashby", "razorpay")})


if __name__ == "__main__":
    unittest.main()
