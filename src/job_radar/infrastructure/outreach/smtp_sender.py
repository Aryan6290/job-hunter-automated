"""Automated SMTP outreach adapter (SSL/STARTTLS) with PDF attachment & polite pacing."""

from __future__ import annotations

import mimetypes
import smtplib
import ssl
import time
from email.message import EmailMessage
from pathlib import Path

from job_radar.domain.models import OutreachMessage, OutreachStatus


def build_mime_message(sender_name: str, sender_email: str, msg: OutreachMessage) -> EmailMessage:
    mime = EmailMessage()
    mime["From"] = f"{sender_name} <{sender_email}>" if sender_name else sender_email
    mime["To"] = msg.recipient_email
    mime["Subject"] = msg.subject
    mime.set_content(msg.body)

    if msg.attachment_path:
        path = Path(msg.attachment_path).expanduser()
        if path.is_file():
            ctype, _ = mimetypes.guess_type(str(path))
            maintype, subtype = (ctype or "application/pdf").split("/", 1)
            # Clean filename without noisy macOS " (2)" duplicate suffix
            clean_name = path.name.replace(" (2)", "").replace(" (1)", "")
            mime.add_attachment(
                path.read_bytes(),
                maintype=maintype,
                subtype=subtype,
                filename=clean_name,
            )
    return mime


class SmtpOutreachAdapter:
    """Sends templated emails with CV attachment over authenticated SMTP (e.g., Gmail App Password)."""

    def __init__(
        self,
        *,
        host: str,
        port: int,
        username: str,
        password: str,
        sender_name: str,
        delay_seconds: float = 8.0,
    ) -> None:
        self._host = host
        self._port = port
        self._username = username
        self._password = password
        self._sender_name = sender_name
        self._delay_seconds = delay_seconds

    @property
    def name(self) -> str:
        return "smtp"

    def deliver(self, message: OutreachMessage, dry_run: bool = False) -> tuple[OutreachStatus, str]:
        mime = build_mime_message(self._sender_name, self._username, message)
        if dry_run:
            return OutreachStatus.DRAFTED, f"[dry-run] Would send to {message.recipient_email}: {message.subject}"

        if not (self._username and self._password):
            return OutreachStatus.FAILED, "Missing SMTP_USER or SMTP_PASSWORD in environment/.env"

        try:
            ctx = ssl.create_default_context()
            if self._port == 465:
                with smtplib.SMTP_SSL(self._host, self._port, context=ctx, timeout=20) as server:
                    server.login(self._username, self._password)
                    server.send_message(mime)
            else:
                with smtplib.SMTP(self._host, self._port, timeout=20) as server:
                    server.starttls(context=ctx)
                    server.login(self._username, self._password)
                    server.send_message(mime)
            if self._delay_seconds > 0:
                time.sleep(self._delay_seconds)
            return OutreachStatus.SENT, f"Sent via {self._host}:{self._port}"
        except Exception as e:
            return OutreachStatus.FAILED, str(e)
