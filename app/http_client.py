"""Shared outbound HTTP layer.

One ``httpx.AsyncClient`` for the whole process, a shared semaphore that caps
concurrent upstream calls, a configurable timeout and retries with
exponential backoff for transient failures.
"""

from __future__ import annotations

import asyncio
import logging
import random
from typing import Any

import httpx

from app.config import Settings

logger = logging.getLogger("aquapulse.http")


class UpstreamError(RuntimeError):
    """Raised when an upstream provider cannot serve a usable response."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


class UpstreamClient:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._semaphore = asyncio.Semaphore(settings.max_concurrent_requests)
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(settings.http_timeout_sec),
            limits=httpx.Limits(
                max_connections=settings.max_concurrent_requests * 2,
                max_keepalive_connections=settings.max_concurrent_requests,
            ),
            headers={
                "User-Agent": "AquaPulse-BLR/2.0 (college project; contact: demo@example.com)",
                "Accept": "application/json",
            },
            follow_redirects=True,
        )
        self.calls = 0
        self.failures = 0
        self.last_error: str | None = None
        self.last_success_at: str | None = None

    async def get_json(
        self,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        retries: int | None = None,
        timeout: float | None = None,
    ) -> Any:
        """GET a URL and decode JSON, retrying transient failures."""

        attempts = self._settings.weather_retries if retries is None else retries
        last_error: Exception | None = None

        for attempt in range(attempts + 1):
            self.calls += 1
            try:
                async with self._semaphore:
                    request_kwargs: dict[str, Any] = {"params": params, "headers": headers}
                    if timeout is not None:
                        request_kwargs["timeout"] = httpx.Timeout(timeout)
                    response = await self._client.get(url, **request_kwargs)

                if response.status_code == 429 or response.status_code >= 500:
                    raise UpstreamError(
                        f"{urlsplit_host(url)} returned HTTP {response.status_code}",
                        status=response.status_code,
                    )

                response.raise_for_status()
                payload = response.json()
                self.last_success_at = _utc_now()
                return payload

            except (httpx.HTTPError, UpstreamError, ValueError) as exc:
                last_error = exc
                self.failures += 1
                self.last_error = str(exc)

                status = getattr(exc, "status", None)
                if status is None and isinstance(exc, httpx.HTTPStatusError):
                    status = exc.response.status_code
                # Client-side errors will not recover by retrying.
                if status is not None and status < 500 and status != 429:
                    break

                if attempt < attempts:
                    delay = min(2**attempt, 8) + random.uniform(0, 0.35)
                    logger.info("Retrying %s in %.1fs (%s)", urlsplit_host(url), delay, exc)
                    await asyncio.sleep(delay)

        raise UpstreamError(f"Request failed: {last_error}", status=getattr(last_error, "status", None)) from last_error

    async def close(self) -> None:
        await self._client.aclose()


def urlsplit_host(url: str) -> str:
    from urllib.parse import urlsplit

    return urlsplit(url).netloc or url


def _utc_now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
