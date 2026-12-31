"""Shared resilient HTTP client with per-host concurrency caps, 429 backoff, and fast DNS fail."""

from __future__ import annotations

import html
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def strip_html(raw: str) -> str:
    if not raw:
        return ""
    text = html.unescape(raw)
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text).strip()


class ResilientHttpClient:
    """Thread-safe HTTP client enforcing per-host semaphores and exponential 429 backoff."""

    def __init__(
        self,
        host_limits: dict[str, int] | None = None,
        default_timeout: int = 14,
        retries: int = 3,
        user_agent: str = DEFAULT_USER_AGENT,
    ) -> None:
        self._timeout = default_timeout
        self._retries = retries
        self._user_agent = user_agent
        self._lock = threading.Lock()
        self._limits = host_limits or {
            "boards-api.greenhouse.io": 8,
            "www.linkedin.com": 3,
        }
        self._semaphores: dict[str, threading.Semaphore] = {}

    def _semaphore_for(self, url: str) -> threading.Semaphore | None:
        host = urllib.parse.urlparse(url).netloc.lower()
        limit = self._limits.get(host)
        if not limit:
            return None
        with self._lock:
            sem = self._semaphores.get(host)
            if sem is None:
                sem = threading.Semaphore(limit)
                self._semaphores[host] = sem
            return sem

    def request_bytes(
        self,
        url: str,
        *,
        method: str = "GET",
        data: bytes | None = None,
        headers: dict[str, str] | None = None,
        timeout: int | None = None,
    ) -> bytes:
        hdrs = {"User-Agent": self._user_agent}
        if headers:
            hdrs.update(headers)
        sem = self._semaphore_for(url)
        last_err: Exception | None = None

        for attempt in range(self._retries + 1):
            try:
                req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
                if sem is not None:
                    with sem, urllib.request.urlopen(req, timeout=timeout or self._timeout) as resp:
                        return resp.read()
                with urllib.request.urlopen(req, timeout=timeout or self._timeout) as resp:
                    return resp.read()
            except urllib.error.HTTPError as e:
                if e.code in (400, 401, 403, 404, 410):
                    raise
                last_err = e
                if e.code == 429 and attempt < self._retries:
                    time.sleep(2.0 * (attempt + 1))
                    continue
            except urllib.error.URLError as e:
                msg = str(e)
                if "nodename nor servname" in msg or "Name or service not known" in msg:
                    raise
                last_err = e
            except Exception as e:
                last_err = e
            if attempt < self._retries:
                time.sleep(0.6 * (attempt + 1))

        assert last_err is not None
        raise last_err

    def get_json(self, url: str, headers: dict[str, str] | None = None, timeout: int | None = None) -> Any:
        hdrs = {"Accept": "application/json"}
        if headers:
            hdrs.update(headers)
        raw = self.request_bytes(url, headers=hdrs, timeout=timeout)
        return json.loads(raw.decode("utf-8", errors="replace"))

    def post_json(
        self,
        url: str,
        payload: dict[str, Any],
        headers: dict[str, str] | None = None,
        timeout: int | None = None,
    ) -> Any:
        hdrs = {"Content-Type": "application/json", "Accept": "application/json"}
        if headers:
            hdrs.update(headers)
        raw = self.request_bytes(
            url,
            method="POST",
            data=json.dumps(payload).encode("utf-8"),
            headers=hdrs,
            timeout=timeout,
        )
        return json.loads(raw.decode("utf-8", errors="replace"))

    def get_text(self, url: str, headers: dict[str, str] | None = None, timeout: int | None = None) -> str:
        raw = self.request_bytes(url, headers=headers, timeout=timeout)
        return raw.decode("utf-8", errors="replace")
