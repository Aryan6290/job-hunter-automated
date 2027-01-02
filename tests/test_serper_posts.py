"""Unit tests for SerperPostsSource full-post email extraction and deobfuscation."""

from __future__ import annotations

import unittest

from job_radar.domain.models import OutreachChannel, RawJobPosting
from job_radar.infrastructure.sources.serper_posts import (
    SerperPostsSource,
    deobfuscate_emails,
    extract_post_text_from_html,
)


class _StubHttp:
    def __init__(self, html_body: str) -> None:
        self._html = html_body

    def get_text(self, _url: str, timeout: int = 10) -> str:
        return self._html


class SerperPostsTests(unittest.TestCase):
    def test_deobfuscate_emails_normalizes_at_and_dot_variants(self) -> None:
        raw = "Send CV at M.N. Murthy or hiring [at] finpay [dot] io or founders (at) acme(dot)dev"
        norm = deobfuscate_emails(raw)
        self.assertIn("hiring@finpay.io", norm)
        self.assertIn("founders@acme.dev", norm)
        self.assertNotIn("cv@m.n", norm.lower())

    def test_extract_post_text_reads_article_body_and_og_description(self) -> None:
        sample = (
            '<html><head><meta property="og:description" content="Hiring Backend SDE-2 in BLR. '
            'Email talent@payscale.in with your resume!"></head>'
            '<body><script>{"articleBody":"We are hiring Go/Java engineers. Contact careers@payscale.in"}</script></body></html>'
        )
        text = extract_post_text_from_html(sample)
        self.assertIn("talent@payscale.in", text)
        self.assertIn("careers@payscale.in", text)

    def test_enrich_posting_recovers_truncated_email_and_promotes_channel(self) -> None:
        html_body = (
            '<html><head><meta property="og:description" '
            'content="Hiring SDE-2 Backend (Java/Spring/Kafka) in Bengaluru. '
            'Send CV to recruiter [at] fincore [dot] io (ignore support@linkedin.com)"></head></html>'
        )
        src = SerperPostsSource(_StubHttp(html_body), "fake-key", [], blocked_emails=("noreply@",))  # type: ignore[arg-type]
        posting = RawJobPosting(
            source="serper_posts",
            board_slug="linkedin_email",
            external_id="abc123",
            company="LinkedIn · Email SDE-2",
            title="Hiring Backend Engineer in Bengaluru",
            location="Bengaluru / Remote India",
            url="https://www.linkedin.com/posts/someone-123",
            jd_text="We are hiring a backend engineer in Bengaluru...",
            channel=OutreachChannel.SOCIAL_POST,
        )
        enriched = src.enrich_posting(posting)
        self.assertEqual(enriched.contact_emails, ("recruiter@fincore.io",))
        self.assertEqual(enriched.channel, OutreachChannel.DIRECT_EMAIL)


if __name__ == "__main__":
    unittest.main()
