"""Aggregate hotspot and ward risk from the latest weather snapshot."""

from __future__ import annotations

from typing import Any

from app.config import Settings
from app.risk_engine import compute_hotspot_risk, level_meta
from app.seed import ZONES
from app.services.weather_service import WeatherService
from app.timeutil import age_seconds


class RiskService:
    def __init__(self, settings: Settings, weather: WeatherService, repo: Any | None = None) -> None:
        self.settings = settings
        self.weather = weather
        self.repo = repo
        self._hotspots: list[dict] = repo.hotspots() if repo else []

    def reload_hotspots(self) -> None:
        if self.repo is not None:
            self._hotspots = self.repo.hotspots()

    def nodes(self) -> list[dict]:
        """Static hotspot geometry, used by the offline route generator."""

        return list(self._hotspots)

    # ------------------------------------------------------------------ scoring
    def crowd_bonus(self) -> dict[str, float]:
        if self.repo is None:
            return {}
        try:
            return self.repo.crowd_bonus()
        except Exception:
            return {}

    def hotspot_risks(self) -> list[dict]:
        bonuses = self.crowd_bonus()
        results: list[dict] = []
        for spot in self._hotspots:
            weather = self.weather.zone(spot["zone_id"]) or {}
            risk = compute_hotspot_risk(
                rainfall_mm_hr=weather.get("rainfall_mm_hr", 0.0),
                cumulative_24h_mm=weather.get("cumulative_24h_mm", 0.0),
                elevation_factor=spot["elevation_factor"],
                drainage_factor=spot["drainage_factor"],
                history_factor=spot["history_factor"],
                weights=self.settings.weights,
                rain_capacity_mm_hr=self.settings.rain_capacity_mm_hr,
                cumulative_capacity_mm=self.settings.cumulative_capacity_mm,
                thresholds=self.settings.thresholds,
                crowd_bonus=bonuses.get(spot["id"], 0.0),
            )
            results.append(
                {
                    **spot,
                    **risk,
                    "rainfall_mm_hr": weather.get("rainfall_mm_hr", 0.0),
                    "cumulative_24h_mm": weather.get("cumulative_24h_mm", 0.0),
                    "crowd_bonus": bonuses.get(spot["id"], 0.0),
                }
            )
        return results

    def zone_risks(self) -> list[dict]:
        hotspots = self.hotspot_risks()
        by_zone: dict[str, list[dict]] = {}
        for spot in hotspots:
            by_zone.setdefault(spot["zone_id"], []).append(spot)

        zones: list[dict] = []
        for zone in ZONES:
            members = by_zone.get(zone["id"], [])
            weather = self.weather.zone(zone["id"]) or {}
            if members:
                scores = [member["score"] for member in members]
                score = round(0.85 * max(scores) + 0.15 * (sum(scores) / len(scores)), 1)
            else:
                fallback = compute_hotspot_risk(
                    rainfall_mm_hr=weather.get("rainfall_mm_hr", 0.0),
                    cumulative_24h_mm=weather.get("cumulative_24h_mm", 0.0),
                    elevation_factor=0.6,
                    drainage_factor=0.6,
                    history_factor=0.45,
                    weights=self.settings.weights,
                    rain_capacity_mm_hr=self.settings.rain_capacity_mm_hr,
                    cumulative_capacity_mm=self.settings.cumulative_capacity_mm,
                    thresholds=self.settings.thresholds,
                )
                score = fallback["score"]
            level = "low"
            if score > self.settings.alert_threshold:
                level = "severe"
            elif score > 60:
                level = "high"
            elif score >= 30:
                level = "moderate"
            meta = level_meta(level)
            zones.append(
                {
                    "id": zone["id"],
                    "name": zone["name"],
                    "lat": zone["lat"],
                    "lon": zone["lon"],
                    "boundary": zone["boundary"],
                    "score": score,
                    "level": level,
                    "label": meta["label"],
                    "color": meta["color"],
                    "icon": meta["icon"],
                    "rainfall_mm_hr": weather.get("rainfall_mm_hr", 0.0),
                    "cumulative_24h_mm": weather.get("cumulative_24h_mm", 0.0),
                    "hotspots": [
                        {
                            "id": member["id"],
                            "name": member["name"],
                            "lat": member["lat"],
                            "lon": member["lon"],
                            "score": member["score"],
                            "level": member["level"],
                            "label": member["label"],
                            "color": member["color"],
                        }
                        for member in sorted(members, key=lambda item: item["score"], reverse=True)
                    ],
                }
            )
        return zones

    def city_risk(self) -> dict:
        zones = self.zone_risks()
        if not zones:
            return {"score": 0.0, "level": "low", "label": "Low", "color": level_meta("low")["color"], "icon": "✓"}
        worst = max(zones, key=lambda zone: zone["score"])
        average = round(sum(zone["score"] for zone in zones) / len(zones), 1)
        meta = level_meta(worst["level"])
        return {
            "score": worst["score"],
            "average_score": average,
            "level": worst["level"],
            "label": meta["label"],
            "color": meta["color"],
            "icon": meta["icon"],
            "worst_zone": worst["name"],
            "advice": meta["advice"],
        }

    def status(self) -> dict:
        weather = self.weather.status()
        city = self.city_risk()
        zones = self.zone_risks()
        return {
            "city_risk": city,
            "rainfall": {
                "current_mm_hr": weather["rainfall_mm_hr"],
                "cumulative_24h_mm": weather["cumulative_24h_mm"],
                "condition": weather["condition"],
            },
            "zones": zones,
            "stale": weather["stale"],
            "updated_at": weather["updated_at"],
            "age_sec": age_seconds(weather["updated_at"]),
            "source": weather["source"],
            "mode": weather["mode"],
            "demo_override_mm_hr": weather["demo_override_mm_hr"],
            "data_note": (
                "Simulated rainfall — not a live observation."
                if weather["mode"] in {"demo-override", "simulated"}
                else "Rainfall from OpenWeatherMap."
            ),
        }
