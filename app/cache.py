"""Last-known-good cache used for graceful upstream-failure fallbacks.

An in-memory dictionary is always used.  When ``REDIS_URL`` is configured and
the optional ``redis`` package is installed, values are mirrored to Redis so a
restart (or a second worker) keeps serving the last good snapshot.
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any

from app.config import Settings

logger = logging.getLogger("aquapulse.cache")


class JsonCache:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._memory: dict[str, tuple[Any, float]] = {}
        self._redis: Any | None = None
        if settings.redis_url:
            try:  # pragma: no cover - optional dependency
                import redis.asyncio as redis_asyncio

                self._redis = redis_asyncio.from_url(settings.redis_url, decode_responses=True)
                logger.info("Redis cache enabled")
            except Exception as exc:  # pragma: no cover
                logger.warning("Redis unavailable (%s); using in-memory cache", exc)

    async def set(self, key: str, value: Any, *, stored_at: float | None = None) -> None:
        stamp = time.time() if stored_at is None else stored_at
        self._memory[key] = (value, stamp)
        if self._redis is not None:  # pragma: no cover
            try:
                await self._redis.set(
                    f"aquapulse:{key}",
                    json.dumps({"stored_at": stamp, "value": value}),
                    ex=max(self._settings.cache_max_age_sec * 2, 600),
                )
            except Exception as exc:
                logger.warning("Redis set failed: %s", exc)

    async def get(self, key: str) -> tuple[Any | None, float | None]:
        """Return ``(value, age_seconds)``; value is None when absent."""

        entry = self._memory.get(key)
        if entry is None and self._redis is not None:  # pragma: no cover
            try:
                raw = await self._redis.get(f"aquapulse:{key}")
                if raw:
                    payload = json.loads(raw)
                    entry = (payload["value"], float(payload["stored_at"]))
                    self._memory[key] = entry
            except Exception as exc:
                logger.warning("Redis get failed: %s", exc)

        if entry is None:
            return None, None

        value, stored_at = entry
        return value, max(0.0, time.time() - stored_at)

    async def close(self) -> None:
        if self._redis is not None:  # pragma: no cover
            try:
                await self._redis.aclose()
            except Exception:
                pass
