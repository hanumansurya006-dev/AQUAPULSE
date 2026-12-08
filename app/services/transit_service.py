"""BMTC trip planning, fares, arrival estimates and simulated live buses."""

from __future__ import annotations

import logging
import math
from typing import Any

from app.config import Settings
from app.services.geocode import GeocodeService
from app.services.route_service import haversine_km
from app.services.risk_service import RiskService
from app.services.traffic_service import TrafficService, is_peak
from app.timeutil import iso_utc, ist_iso, now_ist

logger = logging.getLogger("aquapulse.transit")

SPEED_KMH = {"Ordinary": 18.0, "Vajra AC": 22.0, "Vayu Vajra": 38.0}
WALK_KMH = 4.7
MAX_WALK_KM = 3.0
TRANSFER_PENALTY_MIN = 8


def clock(minutes_from_now: float) -> str:
    moment = now_ist()
    total = moment.hour * 60 + moment.minute + int(round(minutes_from_now))
    return f"{(total // 60) % 24:02d}:{total % 60:02d}"


def point_at_fraction(coordinates: list[tuple[float, float]], fraction: float) -> tuple[float, float]:
    if len(coordinates) < 2:
        return coordinates[0]
    fraction = max(0.0, min(0.999, fraction))
    lengths = [haversine_km(a, b) for a, b in zip(coordinates, coordinates[1:])]
    total = sum(lengths) or 1.0
    target = total * fraction
    travelled = 0.0
    for (start, end), length in zip(zip(coordinates, coordinates[1:]), lengths):
        if travelled + length >= target:
            ratio = (target - travelled) / length if length else 0.0
            return (
                round(start[0] + (end[0] - start[0]) * ratio, 6),
                round(start[1] + (end[1] - start[1]) * ratio, 6),
            )
        travelled += length
    return coordinates[-1]


class TransitService:
    def __init__(
        self,
        settings: Settings,
        repo: Any,
        geocoder: GeocodeService,
        traffic: TrafficService,
        risk: RiskService,
    ) -> None:
        self.settings = settings
        self.repo = repo
        self.geocoder = geocoder
        self.traffic = traffic
        self.risk = risk
        self.routes: dict[str, dict] = {route["id"]: route for route in repo.bus_routes()}
        self.stops: dict[str, dict] = {stop["id"]: stop for stop in repo.stops()}
        self.fares: dict[str, dict] = repo.fares()
        self.last_plan: dict | None = None

    # ------------------------------------------------------------------ helpers
    def nearest_stops(self, lat: float, lon: float, limit: int = 3) -> list[tuple[dict, float]]:
        ranked = sorted(
            self.stops.values(), key=lambda stop: haversine_km((lat, lon), (stop["lat"], stop["lon"]))
        )
        return [
            (stop, round(haversine_km((lat, lon), (stop["lat"], stop["lon"])), 2))
            for stop in ranked[:limit]
        ]

    def route_stops(self, route: dict) -> list[dict]:
        return [self.stops[sid] for sid in route["stop_ids"] if sid in self.stops]

    def route_geometry(self, route: dict) -> list[tuple[float, float]]:
        return [(stop["lat"], stop["lon"]) for stop in self.route_stops(route)]

    def leg_distance(self, route: dict, board_index: int, alight_index: int) -> float:
        stops = self.route_stops(route)
        segment = stops[board_index : alight_index + 1]
        return round(sum(haversine_km((a["lat"], a["lon"]), (b["lat"], b["lon"])) for a, b in zip(segment, segment[1:])), 2)

    def fare_for(self, service_class: str, distance_km: float) -> tuple[int, int, str]:
        config = self.fares.get(service_class) or self.fares.get("Ordinary", {"base_fare": 10, "per_stage": 4, "max_fare": 65})
        stages = max(1, math.ceil(distance_km / 2.0))
        raw = config["base_fare"] + (stages - 1) * config["per_stage"]
        fare = int(min(config["max_fare"], raw))
        breakdown = (
            f"₹{int(config['base_fare'])} base + {stages - 1} stage(s) × ₹{int(config['per_stage'])}"
            if stages > 1
            else f"₹{int(config['base_fare'])} minimum stage fare"
        )
        return fare, stages, breakdown

    def _next_departures(self, route: dict, wait_min: float, delay_min: float, count: int = 3) -> list[dict]:
        buses = []
        headway = max(5, route["headway_minutes"])
        for index in range(count):
            offset = wait_min + index * headway
            buses.append(
                {
                    "vehicle_id": f"KA-01-F-{abs(hash(route['id'] + str(index))) % 9000 + 1000}",
                    "scheduled_at": clock(offset),
                    "estimated_at": clock(offset + delay_min),
                    "eta_min": int(round(offset + delay_min)),
                    "delay_min": int(round(delay_min)),
                }
            )
        return buses

    def _build_option(
        self,
        route: dict,
        board_index: int,
        alight_index: int,
        pickup: dict,
        drop: dict,
        transfer: dict | None = None,
    ) -> dict | None:
        stops = self.route_stops(route)
        if not (0 <= board_index < alight_index < len(stops)):
            return None
        board = stops[board_index]
        alight = stops[alight_index]
        ride_km = self.leg_distance(route, board_index, alight_index)
        walk_km = haversine_km((pickup["lat"], pickup["lon"]), (board["lat"], board["lon"]))
        walk_km += haversine_km((drop["lat"], drop["lon"]), (alight["lat"], alight["lon"]))
        if walk_km > MAX_WALK_KM * 2:
            return None

        fare, stages, breakdown = self.fare_for(route["service_class"], ride_km)
        walk_min = round(walk_km / WALK_KMH * 60)
        headway = max(5, route["headway_minutes"])
        minute_of_day = now_ist().hour * 60 + now_ist().minute
        offset = (minute_of_day + len(route["id"]) * 3) % headway
        wait_min = int(headway - offset if offset else 0)

        speed = SPEED_KMH.get(route["service_class"], 18.0)
        ride_min = round(ride_km / speed * 60) or 1

        congestion = float(self.traffic.summary()["average_congestion_percent"])
        delay_min = round(ride_min * congestion / 100 * 0.6)
        weather = self.risk.weather.status()
        rain_mm = float(weather["rainfall_mm_hr"])
        rain_buffer = 0
        if rain_mm >= 25:
            rain_buffer = 8
        elif rain_mm >= 10:
            rain_buffer = 4
        elif rain_mm > 0.5:
            rain_buffer = 2

        transfer_min = TRANSFER_PENALTY_MIN if transfer else 0
        eta_min = walk_min + wait_min + ride_min + delay_min + rain_buffer + transfer_min + (transfer["wait_min"] if transfer else 0)

        path = [stop["name"] for stop in stops[board_index : alight_index + 1]]
        if transfer:
            path = (
                [stop["name"] for stop in stops[board_index:]]
                + [f"Change at {transfer['stop_name']} → {transfer['short_name']}"]
                + transfer["path"]
            )

        occupied = min(100, 35 + int(ride_km * 2) + int(congestion / 2))
        busy = "Seated likely" if occupied < 55 else "Standing room" if occupied < 80 else "Crowded"

        geometry = [[stop["lat"], stop["lon"]] for stop in stops[board_index : alight_index + 1]]

        return {
            "route_id": route["id"],
            "short_name": route["short_name"],
            "service_class": route["service_class"],
            "long_name": route["long_name"],
            "board_stop": board,
            "alight_stop": alight,
            "transfer": transfer,
            "path": path,
            "stops_count": alight_index - board_index,
            "distance_km": round(ride_km + walk_km, 2),
            "ride_km": ride_km,
            "walk_km": round(walk_km, 2),
            "fare": fare,
            "fare_stages": stages,
            "fare_breakdown": breakdown,
            "walk_min": walk_min,
            "wait_min": wait_min,
            "ride_min": ride_min,
            "transfer_min": transfer_min,
            "delay_min": delay_min,
            "rain_buffer_min": rain_buffer,
            "eta_min": eta_min,
            "departure_at": clock(walk_min + wait_min),
            "arrival_at": clock(eta_min),
            "leave_in_min": max(0, walk_min + 4),
            "leave_by": clock(walk_min + 4),
            "busy": busy,
            "next_buses": self._next_departures(route, walk_min + wait_min, delay_min),
            "geometry": geometry,
            "source": "bmtc_seed+simulation",
            "traffic_level": self.traffic.summary()["level"],
        }

    # ------------------------------------------------------------------ planner
    async def options(self, pickup_text: str, drop_text: str, lang: str = "en") -> dict:
        try:
            pickup = await self.geocoder.resolve(pickup_text, lang)
        except LookupError as exc:
            raise LookupError(f"Pickup: {exc}") from exc
        try:
            drop = await self.geocoder.resolve(drop_text, lang)
        except LookupError as exc:
            raise LookupError(f"Drop: {exc}") from exc

        if haversine_km((pickup["lat"], pickup["lon"]), (drop["lat"], drop["lon"])) < 0.1:
            raise ValueError("Pickup and drop are the same place")

        pickup_stops = self.nearest_stops(pickup["lat"], pickup["lon"], 3)
        drop_stops = self.nearest_stops(drop["lat"], drop["lon"], 3)

        candidates: list[dict] = []
        seen: set[tuple] = set()

        for route in self.routes.values():
            ids = route["stop_ids"]
            for board, _ in pickup_stops:
                for alight, _ in drop_stops:
                    if board["id"] in ids and alight["id"] in ids:
                        board_index = ids.index(board["id"])
                        alight_index = ids.index(alight["id"])
                        if board_index < alight_index:
                            signature = (route["id"], board["id"], alight["id"])
                            if signature in seen:
                                continue
                            seen.add(signature)
                            option = self._build_option(route, board_index, alight_index, pickup, drop)
                            if option:
                                candidates.append(option)

        if len(candidates) < 4:
            for first in self.routes.values():
                for second in self.routes.values():
                    if first["id"] == second["id"]:
                        continue
                    shared = [sid for sid in first["stop_ids"] if sid in second["stop_ids"]]
                    for board_id, _ in [(stop["id"], 0) for stop, _ in pickup_stops]:
                        for alight_id, _ in [(stop["id"], 0) for stop, _ in drop_stops]:
                            if board_id not in first["stop_ids"] or alight_id not in second["stop_ids"]:
                                continue
                            for change_id in shared:
                                first_index = first["stop_ids"].index(board_id)
                                change_first = first["stop_ids"].index(change_id)
                                change_second = second["stop_ids"].index(change_id)
                                alight_index = second["stop_ids"].index(alight_id)
                                if not (first_index < change_first and change_second < alight_index):
                                    continue
                                signature = ("x", first["id"], second["id"], board_id, change_id, alight_id)
                                if signature in seen:
                                    continue
                                seen.add(signature)
                                change_stop = self.stops[change_id]
                                second_stops = self.route_stops(second)
                                transfer = {
                                    "stop_id": change_id,
                                    "stop_name": change_stop["name"],
                                    "route_id": second["id"],
                                    "short_name": second["short_name"],
                                    "service_class": second["service_class"],
                                    "wait_min": int(second["headway_minutes"] / 2),
                                    "path": [stop["name"] for stop in second_stops[change_second:alight_index + 1]],
                                }
                                option = self._build_option(
                                    first, first_index, change_first, pickup, drop, transfer=transfer
                                )
                                if option is None:
                                    continue
                                extra_fare, _, extra_breakdown = self.fare_for(
                                    second["service_class"],
                                    self.leg_distance(second, change_second, alight_index),
                                )
                                option["fare"] += extra_fare
                                option["fare_breakdown"] += f" + second leg {extra_breakdown}"
                                option["service_class"] = f"{first['service_class']} + {second['service_class']}"
                                option["geometry"] += [[stop["lat"], stop["lon"]] for stop in second_stops[change_second + 1 : alight_index + 1]]
                                candidates.append(option)

        if not candidates:
            return self._unavailable(pickup, drop)

        candidates.sort(key=lambda item: (item["eta_min"], item["fare"]))
        candidates = candidates[:6]
        best_fare = min(item["fare"] for item in candidates)
        fastest = min(item["eta_min"] for item in candidates)
        for index, option in enumerate(candidates, start=1):
            option["id"] = f"T{index}"
            option["cheapest"] = option["fare"] == best_fare
            option["fastest"] = option["eta_min"] == fastest
            if option["cheapest"] and option["fastest"]:
                option["badge"] = "Fastest & cheapest"
            elif option["fastest"]:
                option["badge"] = "Fastest"
            elif option["cheapest"]:
                option["badge"] = "Lowest fare"
            else:
                option["badge"] = None

        hotspots = self._hotspots_on_path(candidates[0]["geometry"])
        reminders = self._reminders(candidates[0], pickup, drop, hotspots)
        response = {
            "pickup": pickup,
            "drop": drop,
            "generated_at": iso_utc(),
            "options": candidates,
            "traffic": self.traffic.summary(),
            "weather": self.risk.weather.status(),
            "reminders": reminders,
            "hotspots_near_route": hotspots,
            "data_note": (
                "BMTC route numbers, stop proximity and fares are bundled estimates "
                "from a GTFS-style teaching dataset, not a live BMTC feed."
            ),
        }
        self.last_plan = response
        try:
            self.repo.add_reminders(
                [
                    {
                        "kind": reminder["kind"],
                        "title": reminder["title"],
                        "message": reminder["message"],
                        "route_id": candidates[0]["route_id"],
                        "created_at": iso_utc(),
                    }
                    for reminder in reminders
                ]
            )
        except Exception:
            logger.warning("Could not persist reminders", exc_info=True)
        return response

    def _hotspots_on_path(self, geometry: list[list[float]]) -> list[dict]:
        found = []
        for spot in self.risk.hotspot_risks():
            distance = min(
                (haversine_km((spot["lat"], spot["lon"]), (lat, lon)) for lat, lon in geometry),
                default=99.0,
            )
            if distance <= 0.5:
                found.append(
                    {
                        "id": spot["id"],
                        "name": spot["name"],
                        "risk_score": spot["score"],
                        "risk_label": spot["label"],
                        "lat": spot["lat"],
                        "lon": spot["lon"],
                        "distance_km": round(distance, 2),
                    }
                )
        return sorted(found, key=lambda item: item["risk_score"], reverse=True)

    def _reminders(self, option: dict, pickup: dict, drop: dict, hotspots: list[dict]) -> list[dict]:
        reminders = [
            {
                "kind": "leave_by",
                "severity": "info",
                "title": f"Leave by {option['leave_by']}",
                "message": (
                    f"Walk {option['walk_min']} min to {option['board_stop']['name']} and catch the "
                    f"{option['short_name']} around {option['next_buses'][0]['estimated_at']}."
                ),
                "leave_by": clock(option["leave_in_min"]),
                "minutes": option["leave_in_min"],
            }
        ]

        if is_peak():
            reminders.append(
                {
                    "kind": "peak",
                    "severity": "warning",
                    "title": "Peak-hour traffic",
                    "message": "Bellandur–Silk Board and ORR corridors are in rush hour; add 10–15 minutes.",
                    "minutes": 12,
                }
            )

        rain = float(self.risk.weather.status()["rainfall_mm_hr"])
        if rain > 0.5:
            reminders.append(
                {
                    "kind": "rain",
                    "severity": "severe" if rain >= 25 else "warning",
                    "title": "Rain on your route",
                    "message": (
                        f"{rain:.1f} mm/hr rainfall on the {option['short_name']} corridor. "
                        "Carry a raincoat and expect slower boarding."
                    ),
                    "minutes": option["rain_buffer_min"],
                }
            )

        risky = [spot for spot in hotspots if spot["risk_score"] > 60]
        if risky:
            names = ", ".join(spot["name"] for spot in risky[:3])
            reminders.append(
                {
                    "kind": "flood",
                    "severity": "severe" if any(spot["risk_score"] > 80 for spot in risky) else "warning",
                    "title": "Waterlogging near this route",
                    "message": f"High flood risk at {names}. Bus may divert or hold at the stop.",
                    "minutes": 0,
                }
            )

        if not any(item["kind"] == "flood" for item in reminders):
            reminders.append(
                {
                    "kind": "all_clear",
                    "severity": "ok",
                    "title": "No mapped flooding on this corridor",
                    "message": (
                        f"{pickup['name']} → {drop['name']} passes no hotspot currently above High risk."
                    ),
                    "minutes": 0,
                }
            )
        return reminders

    def _unavailable(self, pickup: dict, drop: dict) -> dict:
        return {
            "pickup": pickup,
            "drop": drop,
            "generated_at": iso_utc(),
            "options": [],
            "traffic": self.traffic.summary(),
            "weather": self.risk.weather.status(),
            "reminders": [],
            "hotspots_near_route": [],
            "message": (
                "No single BMTC route connects these points in the bundled dataset. "
                "Try Majestic, Silk Board, Hebbal, Yelahanka, Whitefield or Electronic City."
            ),
        }

    # --------------------------------------------------------------- live buses
    def live_buses(self, route_id: str) -> dict:
        route = self.routes.get(route_id)
        if route is None:
            return {"route_id": route_id, "found": False, "positions": [], "source": "none"}

        geometry = self.route_geometry(route)
        headway = max(5, route["headway_minutes"])
        minute_of_day = now_ist().hour * 60 + now_ist().minute + now_ist().second / 60
        positions = []
        congestion = float(self.traffic.summary()["average_congestion_percent"])
        delay = round(congestion / 100 * 6, 1)

        for index in range(3):
            fraction = ((minute_of_day + index * headway / 3) % headway) / headway
            lat, lon = point_at_fraction(geometry, fraction)
            next_stop = self.route_stops(route)[min(len(geometry) - 1, int(fraction * len(geometry)))]
            positions.append(
                {
                    "vehicle_id": f"KA-01-F-{abs(hash(route_id + str(index))) % 9000 + 1000}",
                    "lat": lat,
                    "lon": lon,
                    "progress": round(fraction, 3),
                    "bearing": round((fraction * 360 + index * 25) % 360),
                    "speed_kmh": round(SPEED_KMH.get(route["service_class"], 18.0) * (1 - congestion / 150), 1),
                    "next_stop": next_stop["name"],
                    "delay_min": delay,
                    "service_class": route["service_class"],
                }
            )
        return {
            "route_id": route_id,
            "route_name": f"{route['short_name']} · {route['long_name']}",
            "found": True,
            "positions": positions,
            "geometry": [[lat, lon] for lat, lon in geometry],
            "source": "simulated",
            "generated_at": iso_utc(),
            "note": "Bus positions are simulated along the route polyline from the current clock.",
        }

    def routes_summary(self) -> list[dict]:
        return [
            {
                "id": route["id"],
                "short_name": route["short_name"],
                "long_name": route["long_name"],
                "service_class": route["service_class"],
                "stops": [self.stops[sid]["name"] for sid in route["stop_ids"] if sid in self.stops],
                "headway_minutes": route["headway_minutes"],
            }
            for route in sorted(self.routes.values(), key=lambda item: item["short_name"])
        ]

    def reminders(self) -> dict:
        if self.last_plan is None:
            status = self.risk.weather.status()
            peak = is_peak()
            return {
                "generated_at": iso_utc(),
                "plan": None,
                "reminders": [
                    {
                        "kind": "peak" if peak else "info",
                        "severity": "warning" if peak else "info",
                        "title": "Peak-hour traffic" if peak else "No active trip",
                        "message": (
                            "Rush hour is active. Plan at least 15 minutes of extra travel time."
                            if peak
                            else "Plan a trip in the Traffic tab to get a leave-by reminder."
                        ),
                        "minutes": 15 if peak else 0,
                    },
                    {
                        "kind": "rain",
                        "severity": "warning" if status["rainfall_mm_hr"] >= 10 else "info",
                        "title": f"{status['rainfall_mm_hr']:.1f} mm/hr city rainfall",
                        "message": f"{status['condition']} across Bengaluru wards.",
                        "minutes": 0,
                    },
                ],
                "note": "Generic reminders — no trip planned in this session yet.",
            }
        return {
            "generated_at": iso_utc(),
            "plan": {
                "pickup": self.last_plan["pickup"]["name"],
                "drop": self.last_plan["drop"]["name"],
                "route": self.last_plan["options"][0]["short_name"] if self.last_plan["options"] else None,
                "eta_min": self.last_plan["options"][0]["eta_min"] if self.last_plan["options"] else None,
            },
            "reminders": self.last_plan["reminders"],
        }
