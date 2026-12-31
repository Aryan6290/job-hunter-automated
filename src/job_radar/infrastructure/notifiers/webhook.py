"""Discord / Slack webhook notifier for daily scan digests."""

from __future__ import annotations

from job_radar.domain.models import ScanSummary
from job_radar.infrastructure.http_client import ResilientHttpClient


class WebhookNotifier:
    def __init__(self, webhook_url: str, http: ResilientHttpClient) -> None:
        self._url = webhook_url.strip()
        self._http = http

    def notify(self, summary: ScanSummary) -> None:
        if not self._url or not summary.new_matches:
            return
        lines = [
            f"**Job Radar Digest ({summary.scanned_at})** — "
            f"{len(summary.new_matches)} new qualifying match(es) across {summary.sources_ok} sources:",
        ]
        for j in summary.new_matches[:10]:
            yoe = f"{j.score.yoe_min}+y" if j.score.yoe_min is not None else "n/a"
            lines.append(f"- `[{j.score.total}]` **{j.posting.company}** — {j.posting.title} ({j.posting.location} | {yoe}) {j.posting.url}")
        text = "\n".join(lines)
        # Discord expects {"content": ...}; Slack expects {"text": ...}
        payload = {"content": text} if "discord.com" in self._url else {"text": text}
        try:
            self._http.post_json(self._url, payload, timeout=10)
        except Exception:
            pass
