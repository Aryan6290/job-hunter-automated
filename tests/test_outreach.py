"""Unit tests for OutreachTemplateRenderer, OutreachUseCase, EmlDraftAdapter, and MIME builder."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from job_radar.application.outreach_use_case import OutreachUseCase
from job_radar.domain.models import (
    JobStatus,
    OutreachChannel,
    OutreachMessage,
    OutreachStatus,
    RawJobPosting,
    ScoreBreakdown,
    ScoredJob,
)
from job_radar.domain.templates import OutreachTemplateRenderer, infer_recipient_first_name
from job_radar.infrastructure.outreach.eml_draft import EmlDraftAdapter
from job_radar.infrastructure.outreach.smtp_sender import build_mime_message
from job_radar.infrastructure.persistence.sqlite_repo import SqliteJobRepository
from tests.fixtures import make_profile


class FakeOutreachPort:
    def __init__(self, *, fail_for: set[str] | None = None) -> None:
        self.delivered: list[OutreachMessage] = []
        self._fail_for = fail_for or set()

    @property
    def name(self) -> str:
        return "fake_smtp"

    def deliver(self, message: OutreachMessage, dry_run: bool = False) -> tuple[OutreachStatus, str]:
        if dry_run:
            return OutreachStatus.DRAFTED, "dry-run"
        if message.recipient_email in self._fail_for:
            return OutreachStatus.FAILED, "simulated bounce"
        self.delivered.append(message)
        return OutreachStatus.SENT, "ok"


def _make_direct_job(ext_id: str, company: str, email: str, score: int = 82, jd: str = "Java Spring Boot UPI payments") -> ScoredJob:
    return ScoredJob(
        posting=RawJobPosting(
            source="serper_posts",
            board_slug="linkedin_posts",
            external_id=ext_id,
            company=company,
            title="Founding Backend Engineer",
            location="Bengaluru",
            url=f"https://linkedin.com/posts/{ext_id}",
            jd_text=jd,
            contact_emails=(email,),
            channel=OutreachChannel.DIRECT_EMAIL,
        ),
        score=ScoreBreakdown(
            total=score,
            matched_skills=("Java/Spring", "Payments"),
            yoe_min=3,
            yoe_max=5,
            yoe_raw="3-5 years",
            loc_kind="target_region",
        ),
        status=JobStatus.NEW,
        first_seen_at="2026-12-31T00:00:00+00:00",
        last_seen_at="2026-12-31T00:00:00+00:00",
    )


class OutreachTests(unittest.TestCase):
    def test_infer_recipient_first_name(self) -> None:
        self.assertEqual(infer_recipient_first_name("dhruv.pradeep@cnvrted.com"), "Dhruv")
        self.assertEqual(infer_recipient_first_name("shilpi.varma@statusneo.com"), "Shilpi")
        self.assertEqual(infer_recipient_first_name("aaron@micro1.ai"), "Aaron")
        self.assertEqual(infer_recipient_first_name("hiring@fn7.io"), "team")
        self.assertEqual(infer_recipient_first_name("hrteamcareers405@gmail.com"), "team")

    def test_template_renderer_picks_stack_relevant_highlights(self) -> None:
        profile = make_profile()
        renderer = OutreachTemplateRenderer(profile)

        ai_job = _make_direct_job("1", "AgentLabs", "cto@agentlabs.ai", jd="Building MCP agentic LLM platform in Python FastAPI")
        msg = renderer.render(ai_job, "cto@agentlabs.ai")
        self.assertIn("Founding Backend Engineer — Jane Doe (3.5+ YOE)", msg.subject)
        self.assertIn("15-tool MCP server", msg.body)
        self.assertEqual(msg.recipient_email, "cto@agentlabs.ai")

    def test_mime_builder_cleans_duplicate_attachment_suffix(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            pdf = Path(td) / "Jane_Doe_SWE (2).pdf"
            pdf.write_bytes(b"%PDF-1.4 sample")
            msg = OutreachMessage(
                outreach_key="outreach:abc",
                job_key="serper:1",
                recipient_email="founder@startup.io",
                company="Startup",
                role="Backend Engineer",
                subject="Hello",
                body="Body text",
                attachment_path=str(pdf),
            )
            mime = build_mime_message("Jane Doe", "jane@example.com", msg)
            attachments = list(mime.iter_attachments())
            self.assertEqual(len(attachments), 1)
            self.assertEqual(attachments[0].get_filename(), "Jane_Doe_SWE.pdf")

    def test_mime_builder_renders_html_bold_and_strips_asterisks_in_plain(self) -> None:
        msg = OutreachMessage(
            outreach_key="outreach:html",
            job_key="serper:2",
            recipient_email="founder@startup.io",
            company="Startup",
            role="Backend Engineer",
            subject="Hello",
            body="Hi Dhruv,\n\n- **Shopflo by Pine Labs**: scaled **INR 2.7 Cr ARR** via https://example.org\n",
        )
        mime = build_mime_message("Jane Doe", "jane@example.com", msg)
        plain_part = mime.get_body(preferencelist=("plain",))
        html_part = mime.get_body(preferencelist=("html",))
        assert plain_part is not None and html_part is not None
        plain_txt = plain_part.get_content()
        html_txt = html_part.get_content()
        self.assertNotIn("**", plain_txt)
        self.assertIn("Shopflo by Pine Labs", plain_txt)
        self.assertIn("<strong>Shopflo by Pine Labs</strong>", html_txt)
        self.assertIn("<strong>INR 2.7 Cr ARR</strong>", html_txt)
        self.assertIn('<a href="https://example.org"', html_txt)

    def test_outreach_use_case_enforces_idempotency_and_daily_cap(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "jobs.db"
            repo = SqliteJobRepository(db_path)
            try:
                repo.upsert_scored_job(_make_direct_job("1", "AlphaPay", "ceo@alphapay.in", score=90))
                repo.upsert_scored_job(_make_direct_job("2", "AlphaPay Again", "ceo@alphapay.in", score=88))
                repo.upsert_scored_job(_make_direct_job("3", "BetaAI", "hiring@beta.ai", score=85))
                repo.upsert_scored_job(_make_direct_job("4", "GammaCloud", "jobs@gamma.dev", score=80))
                repo.upsert_scored_job(_make_direct_job("5", "Blocked", "noreply@blocked.com", score=95))

                profile = make_profile(max_daily_sends=2)
                port = FakeOutreachPort()
                uc = OutreachUseCase(profile, repo, port)

                # Dry run must not mutate DB or send
                dry = uc.execute(dry_run=True)
                self.assertEqual(dry.attempted, 2)
                self.assertEqual(dry.skipped_duplicate, 1)
                self.assertEqual(dry.skipped_cap, 1)
                self.assertEqual(len(port.delivered), 0)
                self.assertFalse(repo.has_contacted_email("ceo@alphapay.in"))

                # Real run sends 2 (cap=2), skips 1 dup, skips 1 cap, ignores noreply@
                real = uc.execute(dry_run=False)
                self.assertEqual(real.sent_or_drafted, 2)
                self.assertEqual(real.skipped_duplicate, 1)
                self.assertEqual(real.skipped_cap, 1)
                self.assertEqual([m.recipient_email for m in port.delivered], ["ceo@alphapay.in", "hiring@beta.ai"])

                # Second run same day respects remaining daily budget == 0
                second = uc.execute(dry_run=False)
                self.assertEqual(second.sent_or_drafted, 0)
                self.assertEqual(second.skipped_cap, 1)
            finally:
                repo.close()

    def test_eml_draft_adapter_writes_eml_and_queue_markdown(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            drafts_dir = Path(td) / "drafts"
            pdf = Path(td) / "resume.pdf"
            pdf.write_bytes(b"%PDF-1.4")
            adapter = EmlDraftAdapter(drafts_dir, "Jane Doe", "jane@example.com")
            msg = OutreachMessage(
                outreach_key="outreach:1",
                job_key="serper:1",
                recipient_email="cto@finco.in",
                company="FinCo",
                role="SDE-2 Backend",
                subject="SDE-2 Backend — Jane Doe",
                body="Hi team,\nInterested in FinCo.\n",
                attachment_path=str(pdf),
            )
            status, _info = adapter.deliver(msg, dry_run=False)
            self.assertEqual(status, OutreachStatus.DRAFTED)
            eml_files = list(drafts_dir.glob("*.eml"))
            self.assertEqual(len(eml_files), 1)
            self.assertIn("FinCo", (drafts_dir / "outreach_queue.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
