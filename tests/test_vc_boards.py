"""Unit tests for Consider, Getro v2, Y Combinator, and Kalaari portfolio adapters."""

from __future__ import annotations

import html
import json
import tempfile
import unittest
from pathlib import Path

from job_radar.application.discover_use_case import parse_kalaari_portfolio_names
from job_radar.domain.models import VcBoardDescriptor
from job_radar.infrastructure.config_loader import load_vc_boards
from job_radar.infrastructure.http_client import ResilientHttpClient
from job_radar.infrastructure.sources.vc_boards import (
    ConsiderBoardSource,
    GetroBoardSource,
    YCJobsSource,
    build_vc_board_source,
)


class VcBoardsTests(unittest.TestCase):
    def test_consider_parse_job_synthesizes_yoe_and_skills(self) -> None:
        board = VcBoardDescriptor("Lightspeed", "consider", "https://jobs.lsvp.com", "lightspeed")
        raw = {
            "jobId": "ls-99",
            "title": "Software Engineer II - Backend",
            "companyName": "FinStack",
            "applyUrl": "https://boards.greenhouse.io/finstack/jobs/99",
            "locations": ["Bengaluru, India"],
            "remote": False,
            "minYearsExp": 3,
            "maxYearsExp": 5,
            "departments": ["Engineering"],
            "skills": ["Java", "Spring Boot", {"name": "Kafka"}],
        }
        posting = ConsiderBoardSource.parse_job(raw, board)
        self.assertIsNotNone(posting)
        assert posting is not None
        self.assertEqual(posting.source, "consider")
        self.assertEqual(posting.company, "FinStack (Lightspeed)")
        self.assertIn("3-5 years", posting.jd_text)
        self.assertIn("Spring Boot", posting.jd_text)
        self.assertIn("Kafka", posting.jd_text)

    def test_getro_parse_job_extracts_org_location_and_remote_hint(self) -> None:
        board = VcBoardDescriptor("Accel", "getro", "https://jobs.accel.com", "8672")
        raw = {
            "id": 4242,
            "title": "Backend Engineer (Go)",
            "organization": {"name": "CloudMesh", "topics": ["Fintech", "DevTools"]},
            "locations": ["Bengaluru, Karnataka, India"],
            "work_mode": "hybrid",
            "seniority": "mid",
            "url": "https://jobs.ashbyhq.com/cloudmesh/4242",
        }
        posting = GetroBoardSource.parse_job(raw, board)
        self.assertIsNotNone(posting)
        assert posting is not None
        self.assertEqual(posting.source, "getro")
        self.assertEqual(posting.company, "CloudMesh (Accel)")
        self.assertEqual(posting.location, "Bengaluru, Karnataka, India")
        self.assertIn("Fintech", posting.jd_text)
        self.assertFalse(posting.is_remote_hint)

    def test_yc_parse_html_extracts_inertia_job_postings(self) -> None:
        payload = {
            "props": {
                "jobPostings": [
                    {
                        "id": 777,
                        "title": "Founding Backend Engineer",
                        "companyName": "PayPulse",
                        "companyBatchName": "W25",
                        "companyOneLiner": "Real-time UPI reconciliation APIs",
                        "location": "Bengaluru, India",
                        "minExperience": "3+ years",
                        "skills": ["Go", "PostgreSQL"],
                        "salaryRange": "$60K - $90K",
                        "url": "/companies/paypulse/jobs/777-founding-backend",
                    }
                ]
            }
        }
        page_html = f'<div id="app" data-page="{html.escape(json.dumps(payload), quote=True)}"></div>'
        postings = YCJobsSource.parse_html(page_html)
        self.assertEqual(len(postings), 1)
        p = postings[0]
        self.assertEqual(p.source, "yc_jobs")
        self.assertEqual(p.company, "PayPulse (YC W25)")
        self.assertEqual(p.url, "https://www.ycombinator.com/companies/paypulse/jobs/777-founding-backend")
        self.assertIn("3+ years", p.jd_text)
        self.assertIn("UPI reconciliation", p.jd_text)

    def test_load_vc_boards_and_factory(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "vc_boards.json"
            p.write_text(
                json.dumps(
                    {
                        "vc_boards": [
                            {
                                "name": "Peak XV",
                                "provider": "consider",
                                "base_url": "https://careers.peakxv.com",
                                "board_id": "sequoia-capital-india",
                            },
                            {
                                "name": "3one4 Capital",
                                "provider": "getro",
                                "base_url": "https://3one4capital.getro.com",
                                "board_id": "51275",
                            },
                        ]
                    }
                ),
                encoding="utf-8",
            )
            boards = load_vc_boards(p)
            self.assertEqual(len(boards), 2)
            http = ResilientHttpClient()
            s0 = build_vc_board_source(boards[0], http)
            s1 = build_vc_board_source(boards[1], http)
            self.assertEqual(s0.name, "consider:sequoia-capital-india")
            self.assertEqual(s1.name, "getro:51275")

    def test_parse_kalaari_portfolio_names(self) -> None:
        sample = '<a href="/portfolio/dream11/">Dream11</a><a href="/portfolio/cure-fit">Cure</a><a href="/portfolio/dream11">Dup</a>'
        self.assertEqual(parse_kalaari_portfolio_names(sample), ["Dream11", "Cure Fit"])

    def test_enrich_from_page_appends_jd_and_falls_back_gracefully(self) -> None:
        class _FakeHttp:
            def __init__(self, html_out: str | None) -> None:
                self._html = html_out

            def get_text(self, _url: str, timeout: int = 10) -> str:
                if self._html is None:
                    raise RuntimeError("403 forbidden")
                return self._html

        board = VcBoardDescriptor("Accel", "getro", "https://jobs.accel.com", "8672")
        posting = GetroBoardSource.parse_job(
            {
                "id": 10,
                "title": "Backend Engineer",
                "organization": {"name": "PayCo"},
                "locations": ["Bengaluru"],
                "url": "https://boards.greenhouse.io/payco/jobs/10",
            },
            board,
        )
        assert posting is not None
        ok_src = GetroBoardSource(board, _FakeHttp("<html><body><p>" + ("Java Spring Boot Kafka UPI " * 12) + "</p></body></html>"))  # type: ignore[arg-type]
        enriched = ok_src.enrich_posting(posting)
        self.assertIn("Spring Boot", enriched.jd_text)

        err_src = GetroBoardSource(board, _FakeHttp(None))  # type: ignore[arg-type]
        fallback = err_src.enrich_posting(posting)
        self.assertEqual(fallback.jd_text, posting.jd_text)


if __name__ == "__main__":
    unittest.main()
