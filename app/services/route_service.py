"""Flood-aware alternative route planning.

Routes come from OSRM when reachable.  If it is not (offline demo, quota), a
deterministic Bengaluru corridor generator produces three plausible
alternatives so the risk comparison still works.  Every route is intersected
with 150 m hotspot buffers using Shapely and ranked by flood risk plus a
bounded time penalty.
"""

from __future__ import annotations

import logging
import math
from typing import Any

from shapely.geometry import LineString, Point

from app.cache import JsonCache
from app.config import Settings
from app.http_client import UpstreamClient, UpstreamError
from app.risk_engine import level_meta, route_rank_score, score_route_risk, time_penalty_minutes
from app.services.geocode import city_center
from app.services.risk_service import RiskService
from app.services.traffic_service import TrafficService
from app.timeutil import iso_utc

logger = logging.getLogger("aquapulse.routing")

GEOMETRY_CACHE_SEC = 3600
METERS_PER_DEG_LAT = 110_540.0


def haversine_km(first: tuple[float, float], second: tuple[float, float]) -> float:
    lat1, lon1 = first
    lat2, lon2 = second
    radius = 6371.0
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = math.sin(dlat / 2) ** 2 + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon / 2) ** 2
    return 2 * radius * math.asin(math.sqrt(a))


class RoutingService:
    def __init__(
        self,
        settings: Settings,
        client: UpstreamClient,
        cache: JsonCache,
        traffic: TrafficService,
        risk: RiskService,
    ) -> None:
        self.settings = settings
        self.client = client
        self.cache = cache
        self.traffic = traffic
        self.risk = risk

    # --------------------------------------------------------------- generation
    async def _osrm_geometries(self, origin: dict, destination: dict) -> list[dict]:
        cache_key = (
            f"route:{origin['lat']:.4f},{origin['lon']:.4f}:"
            f"{destination['lat']:.4f},{destination['lon']:.4f}"
        )
        cached, age = await self.cache.get(cache_key)
        if cached is not None and age is not None and age <= GEOMETRY_CACHE_SEC:
            return cached

        url = (
            f"{self.settings.osrm_base_url}/route/v1/driving/"
            f"{origin['lon']},{origin['lat']};{destination['lon']},{destination['lat']}"
        )
        payload = await self.client.get_json(
            url,
            params={
                "alternatives": 3,
                "overview": "full",
                "geometries": "geojson",
                "steps": "false",
                "annotations": "false",
            },
            retries=1,
        )
        if payload.get("code") != "Ok" or not payload.get("routes"):
            raise UpstreamError("OSRM did not return a route")

        routes = []
        seen: set[tuple] = set()
        for item in payload["routes"][:4]:
            coordinates = item.get("geometry", {}).get("coordinates") or []
            if len(coordinates) < 2:
                continue
            signature = tuple(round(value, 4) for value in coordinates[len(coordinates) // 2])
            if signature in seen:
                continue
            seen.add(signature)
            routes.append(
                {
                    "coords": [[float(lat), float(lon)] for lon, lat in coordinates],
                    "distance_km": round(float(item.get("distance", 0)) / 1000, 2),
                    "duration_min": round(float(item.get("duration", 0)) / 60, 1),
                    "source": "osrm",
                }
            )
        if not routes:
            raise UpstreamError("OSRM returned no usable geometry")
        await self.cache.set(cache_key, routes)
        return routes

    def _curve(
        self,
        waypoints: list[tuple[float, float]],
        *,
        bow: float = 0.06,
        samples: int = 16,
    ) -> list[list[float]]:
        """Smooth polyline through waypoints; ``bow`` bends each leg sideways."""

        out: list[list[float]] = []
        for start, end in zip(waypoints, waypoints[1:]):
            dlat = end[0] - start[0]
            dlon = end[1] - start[1]
            length = math.hypot(dlat, dlon)
            control = (
                (start[0] + end[0]) / 2 - dlon * bow,
                (start[1] + end[1]) / 2 + dlat * bow,
            )
            for index in range(samples):
                t = index / samples
                lat = (1 - t) ** 2 * start[0] + 2 * (1 - t) * t * control[0] + t**2 * end[0]
                lon = (1 - t) ** 2 * start[1] + 2 * (1 - t) * t * control[1] + t**2 * end[1]
                out.append([round(lat, 6), round(lon, 6)])
        out.append([round(waypoints[-1][0], 6), round(waypoints[-1][1], 6)])
        return out

    @staticmethod
    def _signature(coordinates: list[list[float]]) -> tuple:
        if not coordinates:
            return ()
        picks = [coordinates[0], coordinates[len(coordinates) // 2], coordinates[-1]]
        return tuple((round(lat, 4), round(lon, 4)) for lat, lon in picks)

    def _fallback_geometries(self, origin: dict, destination: dict) -> list[dict]:
        start = (origin["lat"], origin["lon"])
        end = (destination["lat"], destination["lon"])
        midpoint = ((start[0] + end[0]) / 2, (start[1] + end[1]) / 2)

        nearby = sorted(
            self.risk.nodes(),
            key=lambda spot: haversine_km(midpoint, (spot["lat"], spot["lon"])),
        )
        nearby = [spot for spot in nearby if haversine_km(midpoint, (spot["lat"], spot["lon"])) < 14][:4]

        # Which side of the direct line does the closest hotspot sit on?
        bow = 0.16
        if nearby and haversine_km(start, end) > 1:
            spot = nearby[0]
            cross = (end[1] - start[1]) * (spot["lat"] - start[0]) - (end[0] - start[0]) * (spot["lon"] - start[1])
            bow = 0.16 if cross >= 0 else -0.16

        variants: list[dict] = [
            {"coords": self._curve([start, end], bow=bow, samples=22), "kind": "direct"},
        ]
        if nearby:
            spot = nearby[0]
            variants.append(
                {
                    "coords": self._curve([start, (spot["lat"], spot["lon"]), end], bow=0.04, samples=16),
                    "kind": f"via {spot['name']}",
                }
            )
        if len(nearby) > 1:
            first, second = nearby[1], nearby[0]
            variants.append(
                {
                    "coords": self._curve(
                        [start, (first["lat"], first["lon"]), (second["lat"], second["lon"]), end],
                        bow=0.03,
                        samples=14,
                    ),
                    "kind": f"longer detour via {first['name']}",
                }
            )

        peak = self.traffic.summary()["peak_hour"]
        speed = 23.0 if peak else 31.0
        results = []
        for variant in variants:
            coords = [(lat, lon) for lat, lon in variant["coords"]]
            distance = sum(haversine_km(a, b) for a, b in zip(coords, coords[1:])) * 1.18
            duration = distance / speed * 60
            results.append(
                {
                    "coords": [[lat, lon] for lat, lon in coords],
                    "distance_km": round(distance, 2),
                    "duration_min": round(duration, 1),
                    "source": "estimated",
                    "note": variant["kind"],
                }
            )
        return results

    # ------------------------------------------------------------------ scoring
    def _encounters(self, coordinates: list[list[float]], hotspot_risks: list[dict]) -> list[dict]:
        if len(coordinates) < 2:
            return []
        reference_lat = coordinates[0][0]
        scale_x = 111_320.0 * math.cos(math.radians(reference_lat))
        line = LineString([(lon * scale_x, lat * METERS_PER_DEG_LAT) for lat, lon in coordinates])

        found = []
        for spot in hotspot_risks:
            point = Point(spot["lon"] * scale_x, spot["lat"] * METERS_PER_DEG_LAT)
            distance = line.distance(point)
            if distance <= self.settings.hotspot_buffer_m:
                found.append(
                    {
                        "id": spot["id"],
                        "name": spot["name"],
                        "lat": spot["lat"],
                        "lon": spot["lon"],
                        "zone_id": spot["zone_id"],
                        "risk": spot["score"],
                        "level": spot["level"],
                        "label": spot["label"],
                        "color": spot["color"],
                        "distance_m": round(distance, 1),
                        "description": spot.get("description", ""),
                    }
                )
        return sorted(found, key=lambda item: item["risk"], reverse=True)

    async def _traffic_delay(self, coordinates: list[list[float]], duration_min: float) -> dict:
        if len(coordinates) < 2:
            return {"delay_min": 0, "congestion_percent": 0, "level": "Smooth", "source": "estimated"}
        index = len(coordinates) // 2
        lat, lon = coordinates[index]
        sample = await self.traffic.flow(lat, lon, "route-midpoint")
        congestion = float(sample["congestion_percent"])
        delay = round(duration_min * (congestion / 100) * 0.55, 1)
        return {
            "delay_min": delay,
            "congestion_percent": congestion,
            "level": sample["level"],
            "source": sample["source"],
        }

    async def plan(self, origin: dict, destination: dict) -> dict:
        if haversine_km(
            (origin["lat"], origin["lon"]), (destination["lat"], destination["lon"])
        ) < 0.05:
            raise ValueError("Origin and destination are the same place")

        raws: list[dict] = []
        route_source = "osrm"
        try:
            raws = await self._osrm_geometries(origin, destination)
        except Exception as exc:
            logger.warning("OSRM unavailable (%s); using corridor estimates", exc)
            raws = self._fallback_geometries(origin, destination)
            route_source = "estimated"

        # Short trips often have no OSRM alternatives. Add distinct corridor
        # estimates so the citizen can still compare at least three options.
        if len(raws) < 3:
            signatures = {self._signature(item["coords"]) for item in raws}
            for candidate in self._fallback_geometries(origin, destination):
                signature = self._signature(candidate["coords"])
                if signature in signatures:
                    continue
                signatures.add(signature)
                raws.append(candidate)
                if route_source == "osrm":
                    route_source = "osrm+estimated"
                if len(raws) >= 3:
                    break

        hotspot_risks = self.risk.hotspot_risks()

        prepared = []
        for raw in raws:
            coordinates = raw["coords"]
            duration = float(raw["duration_min"])
            traffic = await self._traffic_delay(coordinates, duration)
            eta = duration + traffic["delay_min"]
            encounters = self._encounters(coordinates, hotspot_risks)
            risk = score_route_risk(encounters, buffer_m=self.settings.hotspot_buffer_m)
            prepared.append(
                {
                    "raw": raw,
                    "coordinates": coordinates,
                    "duration_min": round(duration),
                    "eta_min": max(1, round(eta)),
                    "traffic": traffic,
                    "encounters": encounters,
                    "risk": risk,
                }
            )

        fastest = min(item["eta_min"] for item in prepared)
        for item in prepared:
            item["rank_score"] = route_rank_score(item["risk"]["score"], item["eta_min"], fastest)
            item["time_penalty"] = time_penalty_minutes(item["eta_min"], fastest)

        prepared.sort(key=lambda item: (item["rank_score"], item["eta_min"]))
        recommended_coords = prepared[0]["coordinates"]

        routes = []
        for index, item in enumerate(prepared, start=1):
            meta = level_meta(item["risk"]["level"])
            hotspots = [
                {
                    "id": spot["id"],
                    "name": spot["name"],
                    "lat": spot["lat"],
                    "lon": spot["lon"],
                    "risk_score": round(spot["risk"], 1),
                    "risk_label": spot["label"],
                    "risk_color": spot["color"],
                    "distance_m": spot["distance_m"],
                }
                for spot in item["encounters"]
            ]
            label = "Recommended · flood-safe" if index == 1 else f"Alternative {index - 1}"
            routes.append(
                {
                    "id": f"R{index}",
                    "label": label,
                    "recommended": index == 1,
                    "distance_km": item["raw"]["distance_km"],
                    "duration_min": item["duration_min"],
                    "traffic_delay_min": round(item["traffic"]["delay_min"]),
                    "eta_min": item["eta_min"],
                    "risk_score": item["risk"]["score"],
                    "risk_level": item["risk"]["level"],
                    "risk_label": item["risk"]["label"],
                    "risk_color": item["risk"]["color"],
                    "risk_icon": item["risk"]["icon"],
                    "rank_score": item["rank_score"],
                    "time_penalty": item["time_penalty"],
                    "hotspots": hotspots,
                    "flooded_count": sum(1 for spot in hotspots if spot["risk_score"] > 60),
                    "geometry": {"type": "LineString", "coordinates": [
                        [lon, lat] for lat, lon in item["coordinates"]
                    ]},
                    "traffic_level": item["traffic"]["level"],
                    "traffic_source": item["traffic"]["source"],
                    "source": item["raw"]["source"],
                    "note": item["raw"].get("note"),
                    "is_fastest": item["eta_min"] == fastest,
                }
            )

        fastest_route = next(route for route in routes if route["is_fastest"])
        share_summary = self._share_text(origin, destination, routes[0], fastest_route)

        return {
            "from": origin,
            "to": destination,
            "generated_at": iso_utc(),
            "city_risk": self.risk.city_risk(),
            "rainfall": self.risk.weather.status(),
            "route_source": route_source,
            "routes": routes,
            "recommended_route_id": routes[0]["id"],
            "fastest_route_id": fastest_route["id"],
            "share_text": share_summary,
            "note": (
                "Routes are indicative and risk is modelled from rainfall, terrain and "
                "reported history — not a live flood observation."
            ),
        }

    @staticmethod
    def _share_text(origin: dict, destination: dict, route: dict, fastest: dict) -> str:
        hotspots = ", ".join(spot["name"] for spot in route["hotspots"][:3]) or "no mapped hotspots"
        return (
            f"AquaPulse-BLR | {origin['name']} → {destination['name']}: "
            f"{route['distance_km']} km, ~{route['eta_min']} min, "
            f"flood risk {route['risk_label']} ({route['risk_score']}/100). "
            f"Hotspots on route: {hotspots}. "
            f"Fastest option is {fastest['id']} at {fastest['eta_min']} min. "
            "Open the AquaPulse-BLR map to check live risk before you travel."
        )

    async def plan_text(self, from_text: str, to_text: str, geocoder: Any, lang: str = "en") -> dict:
        try:
            origin = await geocoder.resolve(from_text, lang)
        except LookupError as exc:
            raise LookupError(f"Origin: {exc}") from exc
        try:
            destination = await geocoder.resolve(to_text, lang)
        except LookupError as exc:
            raise LookupError(f"Destination: {exc}") from exc
        return await self.plan(origin, destination)


def default_origin() -> dict:
    return city_center()
