"""Zero-auth .eml draft + mailto queue outreach adapter (safe review-before-send mode)."""

from __future__ import annotations

import re
import urllib.parse
from pathlib import Path

from job_radar.domain.models import OutreachMessage, OutreachStatus
from job_radar.infrastructure.outreach.smtp_sender import build_mime_message


class EmlDraftAdapter:
    """Writes ready-to-open .eml files (with PDF attached) + appends 1-click mailto links."""

    def __init__(self, drafts_dir: Path, sender_name: str, sender_email: str) -> None:
        self._drafts_dir = drafts_dir
        self._sender_name = sender_name
        self._sender_email = sender_email

    @property
    def name(self) -> str:
        return "eml_draft"

    def deliver(self, message: OutreachMessage, dry_run: bool = False) -> tuple[OutreachStatus, str]:
        if dry_run:
            return OutreachStatus.DRAFTED, f"[dry-run] Would write .eml draft for {message.recipient_email}"

        self._drafts_dir.mkdir(parents=True, exist_ok=True)
        safe_slug = re.sub(r"[^a-z0-9]+", "_", f"{message.company}_{message.recipient_email}".lower()).strip("_")[:60]
        eml_path = self._drafts_dir / f"{safe_slug}.eml"
        mime = build_mime_message(self._sender_name, self._sender_email, message)
        eml_path.write_bytes(mime.as_bytes())

        mailto = "mailto:" + urllib.parse.quote(message.recipient_email) + "?" + urllib.parse.urlencode(
            {"subject": message.subject, "body": message.body}
        )
        queue_md = self._drafts_dir / "outreach_queue.md"
        if not queue_md.exists():
            queue_md.write_text(
                "# Direct-Email Outreach Drafts\n\n"
                "| Company | Recipient | Subject | Draft File | Quick Mailto |\n"
                "|---|---|---|---|---|\n",
                encoding="utf-8",
            )
        with queue_md.open("a", encoding="utf-8") as f:
            f.write(
                f"| {message.company} | `{message.recipient_email}` | {message.subject.replace('|', '·')} "
                f"| `{eml_path.name}` | [Open Email]({mailto}) |\n"
            )
        return OutreachStatus.DRAFTED, f"Saved {eml_path}"
