"""Cache and upstream-failure fallback tests."""

import asyncio
import time

import pytest

from app.cache import JsonCache
from app.config import Settings
from app.http_client import UpstreamError
from app.services.weather_service import WeatherService
from app.timeutil import iso_utc

SAMPLE_ZONES = {
    "bellandur": {
        "zone_id": "bellandur",
        "name": "Bellandur",
        "lat": 12.93,
        "lon": 77.68,
        "rainfall_mm_hr": 18.5,
        "rainfall_3h_mm": 55.5,
        "cumulative_24h_mm": 74.0,
        "condition": "Heavy rain",
        "source": "live",
    }
}


class FailingClient:
    def __init__(self):
        self.calls = 0
        self.failures = 0
        self.last_error = None

    async def get_json(self, *args, **kwargs):
        self.calls += 1
        self.failures += 1
        raise UpstreamError("provider down")


def make_settings(**overrides):
    values = {"owm_api_key": "test-key", "cache_max_age_sec": 3600, "demo_mode": False}
    values.update(overrides)
    return Settings(**values)


def test_cache_reports_age():
    async def scenario():
        cache = JsonCache(make_settings())
        await cache.set("k", {"value": 1})
        value, age = await cache.get("k")
        assert value == {"value": 1}
        assert age is not None and age < 5

        await cache.set("old", {"value": 2}, stored_at=time.time() - 900)
        old_value, old_age = await cache.get("old")
        assert old_value == {"value": 2}
        assert old_age >= 895

        assert await cache.get("missing") == (None, None)

    asyncio.run(scenario())


def test_cache_prefers_none_when_absent():
    async def scenario():
        cache = JsonCache(make_settings())
        assert (await cache.get("nope"))[0] is None

    asyncio.run(scenario())


def test_weather_serves_fresh_cache_on_upstream_failure():
    async def scenario():
        settings = make_settings()
        cache = JsonCache(settings)
        await cache.set(
            "weather:zones",
            {"zones": SAMPLE_ZONES, "updated_at": iso_utc(), "source": "live"},
            stored_at=time.time() - 120,
        )
        service = WeatherService(settings, FailingClient(), cache)
        await service.refresh()

        assert service.zones["bellandur"]["rainfall_mm_hr"] == 18.5
        assert service.stale is False
        assert service.last_error and "failed" in service.last_error.lower()
        assert service.status()["stale"] is False

    asyncio.run(scenario())


def test_weather_marks_old_cache_as_stale():
    async def scenario():
        settings = make_settings(cache_max_age_sec=600)
        cache = JsonCache(settings)
        await cache.set(
            "weather:zones",
            {"zones": SAMPLE_ZONES, "updated_at": iso_utc(), "source": "live"},
            stored_at=time.time() - 7200,
        )
        service = WeatherService(settings, FailingClient(), cache)
        await service.refresh()

        assert service.zones
        assert service.stale is True
        assert service.source == "stale-cache"
        assert service.status()["stale"] is True

    asyncio.run(scenario())


def test_weather_without_cache_reports_unavailable():
    async def scenario():
        settings = make_settings()
        service = WeatherService(settings, FailingClient(), JsonCache(settings))
        await service.refresh()

        assert service.zones == {}
        assert service.stale is True
        assert service.status()["source"] == "unavailable"

    asyncio.run(scenario())


def test_weather_never_returns_negative_rainfall():
    async def scenario():
        settings = make_settings()
        service = WeatherService(settings, FailingClient(), JsonCache(settings))
        service.set_override(-12)
        await service.refresh()
        assert service.override_mm == 0.0
        assert all(zone["rainfall_mm_hr"] >= 0 for zone in service.zones.values())

    asyncio.run(scenario())


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))
