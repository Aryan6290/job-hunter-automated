"""Automated SMTP outreach adapter (SSL/STARTTLS) with PDF attachment & polite pacing."""

from __future__ import annotations

import html
import mimetypes
import re
import smtplib
import ssl
import time
from email.message import EmailMessage
from pathlib import Path

from job_radar.domain.models import OutreachMessage, OutreachStatus

_BOLD_RE = re.compile(r"\*\*([^*]+)\*\*")
_URL_RE = re.compile(r"(https?://[^\s<)\"']+)")


def render_plain_and_html(markdown_body: str) -> tuple[str, str]:
    """Converts lightweight **bold** / bullet / URL text into clean text/plain + text/html."""
    plain = _BOLD_RE.sub(r"\1", markdown_body)

    def _fmt_inline(line: str) -> str:
        escaped = html.escape(line)
        escaped = _BOLD_RE.sub(r"<strong>\1</strong>", escaped)
        escaped = _URL_RE.sub(r'<a href="\1" style="color:#1a73e8;text-decoration:none;">\1</a>', escaped)
        return escaped

    html_parts: list[str] = []
    in_list = False
    para_lines: list[str] = []

    def _flush_para() -> None:
        if para_lines:
            html_parts.append(f'<p style="margin:0 0 12px 0;">{"<br>".join(para_lines)}</p>')
            para_lines.clear()

    def _close_list() -> None:
        nonlocal in_list
        if in_list:
            html_parts.append("</ul>")
            in_list = False

    for raw_line in markdown_body.splitlines():
        line = raw_line.strip()
        if not line:
            _flush_para()
            _close_list()
            continue
        if line.startswith("- "):
            _flush_para()
            if not in_list:
                html_parts.append('<ul style="margin:0 0 12px 0;padding-left:20px;">')
                in_list = True
            html_parts.append(f'<li style="margin:0 0 6px 0;">{_fmt_inline(line[2:].strip())}</li>')
        else:
            _close_list()
            para_lines.append(_fmt_inline(line))

    _flush_para()
    _close_list()

    html_doc = (
        '<html><body style="font-family:-apple-system,BlinkMacSystemFont,\'Segoe UI\',Roboto,Arial,sans-serif;'
        'font-size:14px;line-height:1.5;color:#222222;">'
        + "".join(html_parts)
        + "</body></html>"
    )
    return plain, html_doc


def build_mime_message(sender_name: str, sender_email: str, msg: OutreachMessage) -> EmailMessage:
    mime = EmailMessage()
    mime["From"] = f"{sender_name} <{sender_email}>" if sender_name else sender_email
    mime["To"] = msg.recipient_email
    mime["Subject"] = msg.subject

    plain_body, html_body = render_plain_and_html(msg.body)
    mime.set_content(plain_body)
    if "**" in msg.body or "http://" in msg.body or "https://" in msg.body:
        mime.add_alternative(html_body, subtype="html")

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
