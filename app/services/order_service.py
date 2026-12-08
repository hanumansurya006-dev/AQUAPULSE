"""Generate the printable official flood advisory order."""

from __future__ import annotations

from typing import Any

from app.config import Settings
from app.seed import ZONES
from app.services.risk_service import RiskService
from app.timeutil import iso_utc, now_ist

DIRECTIVES = [
    "Close the underpasses and low-lying approaches listed above until standing water clears.",
    "Deploy emergency pumping units and de-silting crews to the highest-risk hotspots on a priority basis.",
    "Operate the diversion plan: Outer Ring Road traffic to be routed via elevated corridors and service roads on higher ground.",
    "Alert all ward marshals, traffic police inspectors and BBMP zonal commissioners for the affected wards.",
    "Advise citizens through the public channel to avoid the affected stretches and postpone non-essential trips.",
    "Report water depth, closures cleared and pumping progress to the control room every 30 minutes.",
]


class OrderService:
    def __init__(self, settings: Settings, risk: RiskService, repo: Any) -> None:
        self.settings = settings
        self.risk = risk
        self.repo = repo

    def _bbox(self, zones: list[dict]) -> list[float]:
        lons = [point[0] for zone in zones for point in zone["boundary"]]
        lats = [point[1] for zone in zones for point in zone["boundary"]]
        if not lons:
            return [77.45, 12.80, 77.80, 13.14]
        return [round(min(lons), 5), round(min(lats), 5), round(max(lons), 5), round(max(lats), 5)]

    def create(
        self,
        *,
        authority: str,
        officer: str,
        alert_ids: list[int] | None = None,
    ) -> dict:
        status = self.risk.status()
        affected = [zone for zone in status["zones"] if zone["score"] > 60]
        if not affected:
            affected = sorted(status["zones"], key=lambda zone: zone["score"], reverse=True)[:2]

        worst = max(affected, key=lambda zone: zone["score"])
        hotspots = [
            {
                "name": spot["name"],
                "zone": zone["name"],
                "score": spot["score"],
                "lat": spot["lat"],
                "lon": spot["lon"],
                "color": spot["color"],
            }
            for zone in affected
            for spot in zone["hotspots"]
            if spot["score"] > 60
        ]

        snapshot = {
            "bbox": self._bbox(affected),
            "zones": [
                {
                    "id": zone["id"],
                    "name": zone["name"],
                    "boundary": zone["boundary"],
                    "score": zone["score"],
                    "color": zone["color"],
                    "label": zone["label"],
                }
                for zone in affected
            ],
            "hotspots": hotspots,
            "all_zones": [
                {
                    "id": zone["id"],
                    "name": zone["name"],
                    "boundary": zone["boundary"],
                    "score": zone["score"],
                    "color": zone["color"],
                }
                for zone in status["zones"]
            ],
            "rainfall_mm_hr": status["rainfall"]["current_mm_hr"],
            "cumulative_24h_mm": status["rainfall"]["cumulative_24h_mm"],
            "captured_at": iso_utc(),
        }

        areas = [
            {
                "id": zone["id"],
                "name": zone["name"],
                "score": zone["score"],
                "label": zone["label"],
                "level": zone["level"],
                "color": zone["color"],
                "hotspots": [spot["name"] for spot in zone["hotspots"] if spot["score"] > 60],
            }
            for zone in affected
        ]

        values = {
            "issued_at": now_ist().isoformat(timespec="minutes"),
            "authority": authority or "BBMP Storm Water Drain Department, Bengaluru",
            "officer": officer or "Chief Engineer (Storm Water Drains)",
            "risk_level": worst["label"],
            "areas": areas,
            "directives": DIRECTIVES,
            "alert_ids": alert_ids or [],
            "map_snapshot": snapshot,
            "status": "issued",
            "created_at": iso_utc(),
        }
        return self.repo.add_order(values)

    def get(self, order_id: int) -> dict | None:
        return self.repo.get_order(order_id)

    def zones(self) -> list[dict]:
        return [
            {"id": zone["id"], "name": zone["name"], "boundary": zone["boundary"]}
            for zone in ZONES
        ]
