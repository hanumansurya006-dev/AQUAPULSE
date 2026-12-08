"""Weather ingestion.

Priority order:
1. citizen/official demo rainfall override (DEMO_MODE only)
2. OpenWeatherMap live data per ward (with one 24h forecast call)
3. cached last-known-good snapshot inside CACHE_MAX_AGE_SEC (marked stale
   once it is older than that)
4. deterministic simulation when DEMO_MODE is on and no key is configured
"""

from __future__ import annotations

import asyncio
import logging
import math
from typing import Any

from app.cache import JsonCache
from app.config import Settings
from app.http_client import UpstreamClient, UpstreamError
from app.seed import ZONES
from app.timeutil import age_seconds, iso_utc, now_ist

logger = logging.getLogger("aquapulse.weather")

CONDITIONS = (
    (0.05, "No rain"),
    (2.5, "Light drizzle"),
    (10.0, "Moderate rain"),
    (25.0, "Heavy rain"),
    (999.0, "Cloudburst"),
)


def describe_rainfall(mm_hr: float) -> str:
    for limit, label in CONDITIONS:
        if mm_hr < limit:
            return label
    return "Cloudburst"


class WeatherService:
    def __init__(
        self,
        settings: Settings,
        client: UpstreamClient,
        cache: JsonCache,
        repo: Any | None = None,
    ) -> None:
        self.settings = settings
        self.client = client
        self.cache = cache
        self.repo = repo
        self.override_mm: float | None = None
        self.simulate_outage = False
        self.zones: dict[str, dict] = {}
        self.updated_at: str | None = None
        self.source = "not-started"
        self.stale = True
        self.last_error: str | None = None
        self.cache_age_sec: float | None = None
        self.last_refresh_attempt: str | None = None
        self.last_refresh_success: str | None = None

    # ------------------------------------------------------------------ writes
    def set_override(self, mm_hr: float | None) -> None:
        """Set (or clear with ``None``) the demo rainfall override."""

        if mm_hr is not None:
            mm_hr = max(0.0, min(120.0, float(mm_hr)))
        self.override_mm = mm_hr

    def set_outage(self, enabled: bool) -> None:
        """Demo switch that makes upstream calls fail and serve the cache."""

        self.simulate_outage = bool(enabled)

    async def refresh(self) -> None:
        self.last_refresh_attempt = iso_utc()

        if self.simulate_outage:
            await self._fallback_to_cache("Simulated upstream outage (demo)")
            if self.zones:
                # In a real outage the freshness of the cached read is unknown;
                # flag it so the dashboard shows the stale-data badge.
                self.stale = True
                self.source = "stale-cache"
            return

        if self.override_mm is not None:
            self._apply_simulated(self.override_mm, "demo-override")
            await self._persist("demo-override")
            return

        if not self.settings.owm_configured:
            if self.settings.demo_mode:
                self._apply_simulated(self._baseline_mm_hr(), "simulated")
                await self._persist("simulated")
            else:
                self._apply_unavailable("OWM_API_KEY is not configured")
            return

        try:
            zones = await self._fetch_live()
        except UpstreamError as exc:
            await self._fallback_to_cache(str(exc))
            return
        except Exception as exc:  # defensive: never take the API down
            logger.exception("Unexpected weather failure")
            await self._fallback_to_cache(str(exc))
            return

        self.zones = zones
        self.updated_at = iso_utc()
        self.source = "live"
        self.stale = False
        self.last_error = None
        self.cache_age_sec = 0.0
        self.last_refresh_success = self.updated_at
        await self._persist("live")

    def _apply_simulated(self, mm_hr: float, source: str) -> None:
        now = iso_utc()
        self.zones = {
            zone["id"]: self._zone_payload(
                zone,
                rainfall=round(mm_hr * zone["rain_factor"], 2),
                cumulative=round(mm_hr * zone["rain_factor"] * 4.0, 1),
                source=source,
            )
            for zone in ZONES
        }
        self.updated_at = now
        self.source = source
        self.stale = False
        self.last_error = None
        self.cache_age_sec = 0.0
        self.last_refresh_success = now

    def _zone_payload(self, zone: dict, *, rainfall: float, cumulative: float, source: str) -> dict:
        return {
            "zone_id": zone["id"],
            "name": zone["name"],
            "lat": zone["lat"],
            "lon": zone["lon"],
            "rainfall_mm_hr": round(max(0.0, rainfall), 2),
            "rainfall_3h_mm": round(max(0.0, rainfall) * 3, 1),
            "cumulative_24h_mm": round(max(0.0, cumulative), 1),
            "condition": describe_rainfall(rainfall),
            "source": source,
        }

    def _baseline_mm_hr(self) -> float:
        """Light, deterministic monsoon baseline so the demo has live-looking data."""

        hour = now_ist().hour + now_ist().minute / 60
        wave = (1 + math.sin((hour - 6) / 24 * 2 * math.pi)) / 2
        return round(2.1 + 1.9 * wave, 2)

    def _apply_unavailable(self, reason: str) -> None:
        self.zones = {}
        self.updated_at = None
        self.source = "unavailable"
        self.stale = True
        self.last_error = reason
        self.cache_age_sec = None

    # ------------------------------------------------------------------- cache
    async def store_cache(self) -> None:
        """Persist the latest successful snapshot for stale-serving."""

        if not self.zones:
            return
        await self.cache.set(
            "weather:zones",
            {"zones": self.zones, "updated_at": self.updated_at, "source": self.source},
        )
        self.cache_age_sec = 0.0

    async def _fallback_to_cache(self, reason: str) -> None:
        logger.warning("Weather upstream failed: %s", reason)
        self.last_error = reason
        cached, age = await self.cache.get("weather:zones")
        if not cached:
            self._apply_unavailable(reason)
            return

        self.zones = cached.get("zones", {})
        self.updated_at = cached.get("updated_at")
        self.source = cached.get("source", "live")
        self.cache_age_sec = age
        self.stale = age is None or age > self.settings.cache_max_age_sec
        if self.stale:
            self.source = "stale-cache"

    async def _persist(self, source: str) -> None:
        await self.store_cache()
        if self.repo is None:
            return
        rows = [
            {
                "zone_id": zone_id,
                "rainfall_1h": values["rainfall_mm_hr"],
                "rainfall_3h": values["rainfall_3h_mm"],
                "cumulative_24h": values["cumulative_24h_mm"],
                "condition": values["condition"],
                "source": source,
                "fetched_at": self.updated_at or iso_utc(),
            }
            for zone_id, values in self.zones.items()
        ]
        try:
            await asyncio.to_thread(self.repo.add_weather_snapshots, rows)
            await asyncio.to_thread(self.repo.prune)
        except Exception:
            logger.warning("Could not persist weather snapshot", exc_info=True)

    # -------------------------------------------------------------------- live
    async def _fetch_live(self) -> dict[str, dict]:
        forecast_task = asyncio.create_task(self._fetch_forecast())
        tasks = [self._fetch_zone(zone) for zone in ZONES]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        cumulative = 0.0
        try:
            cumulative = await forecast_task
        except Exception as exc:
            logger.warning("Forecast unavailable: %s", exc)

        zones: dict[str, dict] = {}
        failures = 0
        for zone, result in zip(ZONES, results):
            existing = self.zones.get(zone["id"])
            if isinstance(result, BaseException):
                failures += 1
                if existing is not None:
                    zones[zone["id"]] = existing
                continue
            rainfall_mm, rain_3h = result
            zones[zone["id"]] = self._zone_payload(
                zone,
                rainfall=rainfall_mm,
                cumulative=cumulative * zone["rain_factor"] if cumulative else rainfall_mm * 4 * zone["rain_factor"],
                source="live",
            )
            zones[zone["id"]]["rainfall_3h_mm"] = round(rain_3h, 1)

        if failures == len(ZONES):
            raise UpstreamError("All ward weather requests failed")
        if failures:
            logger.warning("%d/%d ward weather requests failed", failures, len(ZONES))
        return zones

    async def _fetch_zone(self, zone: dict) -> tuple[float, float]:
        payload = await self.client.get_json(
            f"{self.settings.owm_base_url}/data/2.5/weather",
            params={
                "lat": zone["lat"],
                "lon": zone["lon"],
                "appid": self.settings.owm_api_key,
                "units": "metric",
            },
        )
        rain = payload.get("rain") or {}
        one_hour = float(rain.get("1h") or 0.0)
        three_hour = float(rain.get("3h") or one_hour * 3)
        if not math.isfinite(one_hour) or one_hour < 0:
            raise UpstreamError("OWM returned invalid rainfall")
        return one_hour, three_hour

    async def _fetch_forecast(self) -> float:
        payload = await self.client.get_json(
            f"{self.settings.owm_base_url}/data/2.5/forecast",
            params={
                "lat": self.settings.city_lat,
                "lon": self.settings.city_lon,
                "appid": self.settings.owm_api_key,
                "units": "metric",
            },
            retries=0,
        )
        entries = (payload.get("list") or [])[:8]  # next 24 hours in 3h steps
        total = 0.0
        for entry in entries:
            total += float((entry.get("rain") or {}).get("3h") or 0.0)
        return round(total, 1)

    # ------------------------------------------------------------------ reads
    def zone(self, zone_id: str) -> dict | None:
        return self.zones.get(zone_id)

    def current_rainfall(self) -> float:
        if not self.zones:
            return 0.0
        return round(max(values["rainfall_mm_hr"] for values in self.zones.values()), 2)

    def cumulative_24h(self) -> float:
        if not self.zones:
            return 0.0
        return round(max(values["cumulative_24h_mm"] for values in self.zones.values()), 1)

    def mode(self) -> str:
        if self.override_mm is not None:
            return "demo-override"
        if self.settings.owm_configured:
            return "live"
        return "simulated" if self.settings.demo_mode else "offline"

    def status(self) -> dict:
        age = age_seconds(self.updated_at)
        stale = self.stale or (age is not None and age > self.settings.cache_max_age_sec)
        return {
            "rainfall_mm_hr": self.current_rainfall(),
            "cumulative_24h_mm": self.cumulative_24h(),
            "condition": describe_rainfall(self.current_rainfall()),
            "updated_at": self.updated_at,
            "age_sec": age,
            "stale": stale,
            "source": self.source,
            "mode": self.mode(),
            "demo_override_mm_hr": self.override_mm,
            "last_error": self.last_error,
            "refresh_interval_sec": self.settings.refresh_interval_sec,
        }
