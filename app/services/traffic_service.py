"""TomTom traffic flow and incident lookups with a rush-hour estimate fallback."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Iterable

from app.cache import JsonCache
from app.config import Settings
from app.http_client import UpstreamClient, UpstreamError
from app.seed import HOTSPOTS
from app.timeutil import age_seconds, iso_utc, now_ist

logger = logging.getLogger("aquapulse.traffic")

FLOW_CACHE_SEC = 600
FREE_FLOW_KMH = {
    "silk-board": 42.0,
    "agara": 38.0,
    "madiwala": 32.0,
    "bellandur": 40.0,
    "marathahalli": 45.0,
    "mahadevapura": 40.0,
    "kr-puram": 46.0,
    "hebbal": 55.0,
    "yelahanka": 48.0,
    "kr-circle": 30.0,
    "majestic": 28.0,
    "whitefield-itpl": 44.0,
    "ecity-toll": 52.0,
}


def is_peak(moment: datetime | None = None) -> bool:
    local = (moment or now_ist()).astimezone(now_ist().tzinfo)
    minutes = local.hour * 60 + local.minute
    return 8 * 60 + 30 <= minutes < 11 * 60 or 17 * 60 + 30 <= minutes < 21 * 60


def travel_level(congestion: float) -> str:
    if congestion >= 55:
        return "Heavy"
    if congestion >= 25:
        return "Moderate"
    return "Smooth"


class TrafficService:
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
        self.updated_at: str | None = None
        self.stale = True
        self.source = "estimated"
        self.last_error: str | None = None
        self._samples: list[dict] = []

    # ------------------------------------------------------------------ estimation
    def estimate(self, lat: float, lon: float, key: str = "generic") -> dict:
        peak = is_peak()
        free_flow = FREE_FLOW_KMH.get(key, 38.0)
        congestion = 52.0 if peak else 17.0
        current = round(free_flow * (1 - congestion / 100), 1)
        return {
            "key": key,
            "lat": lat,
            "lon": lon,
            "current_speed_kmh": current,
            "free_flow_speed_kmh": free_flow,
            "congestion_percent": congestion,
            "delay_min": round(12 * congestion / 100, 1),
            "level": travel_level(congestion),
            "source": "estimated",
            "peak_hour": peak,
            "updated_at": iso_utc(),
        }

    async def flow(self, lat: float, lon: float, key: str = "generic") -> dict:
        if not self.settings.tomtom_configured:
            return self.estimate(lat, lon, key)

        cache_key = f"flow:{round(lat, 3)}:{round(lon, 3)}"
        cached, age = await self.cache.get(cache_key)
        if cached and age is not None and age <= FLOW_CACHE_SEC:
            return cached

        try:
            payload = await self.client.get_json(
                f"{self.settings.tomtom_base_url}/traffic/services/4/flowSegmentData/absolute/10/json",
                params={
                    "point": f"{lat},{lon}",
                    "key": self.settings.tomtom_api_key,
                    "unit": "KMPH",
                },
                retries=0,
            )
            flow = payload["flowSegmentData"]
            current = float(flow["currentSpeed"])
            free_flow = float(flow["freeFlowSpeed"])
            if free_flow <= 0 or current < 0:
                raise UpstreamError("TomTom returned invalid speeds")
            congestion = round(max(0.0, (1 - current / free_flow) * 100), 1)
            result = {
                "key": key,
                "lat": lat,
                "lon": lon,
                "current_speed_kmh": round(current, 1),
                "free_flow_speed_kmh": round(free_flow, 1),
                "congestion_percent": congestion,
                "delay_min": round(12 * congestion / 100, 1),
                "level": travel_level(congestion),
                "source": "live",
                "peak_hour": is_peak(),
                "road_closure": bool(flow.get("roadClosure")),
                "updated_at": iso_utc(),
            }
            await self.cache.set(cache_key, result)
            self.source = "live"
            return result
        except Exception as exc:
            logger.warning("TomTom flow unavailable for %s: %s", key, exc)
            self.last_error = str(exc)
            return self.estimate(lat, lon, key)

    async def refresh(self) -> None:
        """Sample every hotspot once so the map has a recent traffic layer."""

        self._samples = []
        for spot in HOTSPOTS:
            self._samples.append(await self.flow(spot["lat"], spot["lon"], spot["id"]))
        self.updated_at = iso_utc()
        self.stale = False
        if self.repo is not None:
            rows = [
                {
                    "point_key": sample["key"],
                    "lat": sample["lat"],
                    "lon": sample["lon"],
                    "current_speed_kmh": sample["current_speed_kmh"],
                    "free_flow_speed_kmh": sample["free_flow_speed_kmh"],
                    "congestion_percent": sample["congestion_percent"],
                    "delay_min": sample["delay_min"],
                    "source": sample["source"],
                    "fetched_at": self.updated_at,
                }
                for sample in self._samples
            ]
            try:
                import asyncio

                await asyncio.to_thread(self.repo.add_traffic_snapshots, rows)
            except Exception:
                logger.warning("Could not persist traffic samples", exc_info=True)

    async def flow_for_route(self, route_id: str) -> dict:
        """Flow samples along a transit route's stop sequence."""

        from app.seed import BUS_ROUTES, STOPS

        route = next((item for item in BUS_ROUTES if item["id"] == route_id), None)
        stop_map = {stop["id"]: stop for stop in STOPS}
        if route is None:
            return {
                "route_id": route_id,
                "found": False,
                "samples": [],
                "source": "none",
                "updated_at": iso_utc(),
            }
        stops = [stop_map[sid] for sid in route["stop_ids"] if sid in stop_map]
        samples = []
        for stop in stops:
            samples.append(await self.flow(stop["lat"], stop["lon"], stop["id"]))
        congestion = round(sum(s["congestion_percent"] for s in samples) / max(len(samples), 1), 1)
        return {
            "route_id": route_id,
            "route_name": f"{route['short_name']} · {route['long_name']}",
            "found": True,
            "samples": samples,
            "average_congestion_percent": congestion,
            "average_delay_min": round(sum(s["delay_min"] for s in samples) / max(len(samples), 1), 1),
            "level": travel_level(congestion),
            "source": "live" if self.settings.tomtom_configured else "estimated",
            "updated_at": self.updated_at or iso_utc(),
        }

    def summary(self) -> dict:
        samples = self._samples or [
            self.estimate(spot["lat"], spot["lon"], spot["id"]) for spot in HOTSPOTS
        ]
        congestion = round(sum(s["congestion_percent"] for s in samples) / max(len(samples), 1), 1)
        return {
            "average_congestion_percent": congestion,
            "level": travel_level(congestion),
            "peak_hour": is_peak(),
            "delay_factor": round(congestion / 100, 2),
            "sample_count": len(samples),
            "source": "live" if self.settings.tomtom_configured else "estimated",
            "stale": self.stale,
            "updated_at": self.updated_at,
            "age_sec": age_seconds(self.updated_at),
        }

    def samples(self) -> list[dict]:
        return self._samples

    # ------------------------------------------------------------------ incidents
    async def incidents(self, points: Iterable[tuple[float, float]]) -> list[dict]:
        """Return incidents near a route, or a clearly-labelled simulation."""

        coords = list(points)
        if not coords:
            return []

        if self.settings.tomtom_configured:
            lats = [p[0] for p in coords]
            lons = [p[1] for p in coords]
            bbox = f"{min(lons) - 0.01},{min(lats) - 0.01},{max(lons) + 0.01},{max(lats) + 0.01}"
            try:
                payload = await self.client.get_json(
                    f"{self.settings.tomtom_base_url}/traffic/services/5/incidentDetails",
                    params={
                        "key": self.settings.tomtom_api_key,
                        "bbox": bbox,
                        "fields": "{incidents{properties{id,iconCategory,magnitudeOfDelay,events{description,code},from,to,length,delay,roadNumbers},geometry{type,coordinates}}}",
                        "language": "en-GB",
                        "timeValidityFilter": "present",
                    },
                    retries=0,
                )
                found = []
                for incident in (payload.get("incidents") or [])[:6]:
                    props = incident.get("properties") or {}
                    events = props.get("events") or [{}]
                    found.append(
                        {
                            "id": str(props.get("id", "")),
                            "description": events[0].get("description") or "Traffic incident",
                            "category": props.get("iconCategory"),
                            "delay_min": round(float(props.get("delay") or 0) / 60, 1),
                            "from": props.get("from"),
                            "to": props.get("to"),
                            "length_km": round(float(props.get("length") or 0) / 1000, 2),
                            "road_numbers": props.get("roadNumbers") or [],
                            "source": "live",
                        }
                    )
                return found
            except Exception as exc:
                logger.warning("TomTom incidents unavailable: %s", exc)
                self.last_error = str(exc)

        return [
            {
                "id": "sim-1",
                "description": "Simulated: metro pillar work narrows the left lane",
                "category": "RoadWorks",
                "delay_min": 4.0,
                "from": "Trinity Circle",
                "to": "Domlur",
                "length_km": 0.8,
                "road_numbers": ["ORR"],
                "source": "simulated",
            },
            {
                "id": "sim-2",
                "description": "Simulated: broken-down truck on the service road",
                "category": "VehicleBreakdown",
                "delay_min": 6.0,
                "from": "Bellandur",
                "to": "Marathahalli",
                "length_km": 1.4,
                "road_numbers": ["ORR"],
                "source": "simulated",
            },
        ]
