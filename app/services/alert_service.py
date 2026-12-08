"""Automatic red-alert evaluation and WebSocket fan-out."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from fastapi import WebSocket

from app.config import Settings
from app.services.risk_service import RiskService
from app.timeutil import iso_utc

logger = logging.getLogger("aquapulse.alerts")


class ConnectionManager:
    def __init__(self) -> None:
        self.connections: set[WebSocket] = set()
        self._lock = asyncio.Lock()
        self.total_connections = 0

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        async with self._lock:
            self.connections.add(websocket)
            self.total_connections += 1

    async def disconnect(self, websocket: WebSocket) -> None:
        async with self._lock:
            self.connections.discard(websocket)

    async def broadcast(self, payload: dict) -> None:
        if not self.connections:
            return
        stale: list[WebSocket] = []
        for websocket in list(self.connections):
            try:
                await websocket.send_json(payload)
            except Exception:
                stale.append(websocket)
        for websocket in stale:
            await self.disconnect(websocket)

    @property
    def client_count(self) -> int:
        return len(self.connections)


class AlertService:
    def __init__(
        self,
        settings: Settings,
        risk: RiskService,
        repo: Any,
        manager: ConnectionManager,
    ) -> None:
        self.settings = settings
        self.risk = risk
        self.repo = repo
        self.manager = manager
        self.last_status: dict | None = None
        self.last_evaluated_at: str | None = None
        self.last_alerts: list[dict] = []
        self.evaluation_count = 0

    def status(self) -> dict:
        base = self.last_status or self.risk.status()
        try:
            active = self.repo.active_alerts()
        except Exception:
            active = []
        return {
            **base,
            "alerts_active": len(active),
            "active_alerts": active,
            "evaluated_at": self.last_evaluated_at,
            "evaluation_interval_sec": self.settings.alert_eval_interval_sec,
        }

    async def evaluate(self) -> dict:
        status = await asyncio.to_thread(self._evaluate_sync)
        self.last_status = status
        self.last_evaluated_at = status["evaluated_at"]

        await self.manager.broadcast({"type": "risk_update", "status": status})

        for alert in status.get("new_alerts", []):
            await self.manager.broadcast({"type": "alert", "alert": alert, "status": status})

        self.evaluation_count += 1
        return status

    def _evaluate_sync(self) -> dict:
        status = self.risk.status()
        status["evaluated_at"] = iso_utc()
        evaluations = [
            {
                "zone_id": zone["id"],
                "zone_name": zone["name"],
                "score": zone["score"],
                "level": zone["level"],
                "rainfall_mm": zone["rainfall_mm_hr"],
                "created_at": status["evaluated_at"],
            }
            for zone in status["zones"]
        ]

        new_alerts: list[dict] = []
        for zone in status["zones"]:
            if zone["score"] <= self.settings.alert_threshold:
                continue
            try:
                recent = self.repo.recent_zone_alert(zone["id"], self.settings.alert_cooldown_sec)
            except Exception:
                recent = None
            if recent is not None:
                continue
            hotspots = [spot["name"] for spot in zone["hotspots"] if spot["score"] > self.settings.alert_threshold]
            alert = self.repo.add_alert(
                {
                    "zone_id": zone["id"],
                    "zone_name": zone["name"],
                    "score": zone["score"],
                    "level": "severe",
                    "title": f"RED ALERT · {zone['name']}",
                    "message": (
                        f"Flood risk reached {zone['score']}/100 in {zone['name']}. "
                        f"Rainfall {zone['rainfall_mm_hr']:.1f} mm/hr. "
                        + (f"Critical spots: {', '.join(hotspots[:4])}." if hotspots else "Ward-wide waterlogging likely.")
                    ),
                    "action": (
                        "Deploy pumping crews to the listed underpasses, close the lowest underpass, "
                        "and divert traffic to higher-ground corridors. Notify ward marshals and update "
                        "the public advisory."
                    ),
                    "hotspots": [
                        {"id": spot["id"], "name": spot["name"], "score": spot["score"]}
                        for spot in zone["hotspots"]
                    ],
                    "status": "active",
                    "created_at": status["evaluated_at"],
                    "dedupe_key": f"{zone['id']}:{status['evaluated_at'][:13]}",
                }
            )
            new_alerts.append(alert)
            logger.warning("RED ALERT issued for %s at %.1f", zone["name"], zone["score"])

        try:
            self.repo.add_risk_evaluations(evaluations)
        except Exception:
            logger.warning("Could not persist risk evaluations", exc_info=True)

        active_alerts = self.repo.active_alerts()
        status["alerts_active"] = len(active_alerts)
        status["active_alerts"] = active_alerts
        status["new_alerts"] = new_alerts
        self.last_alerts = new_alerts
        return status

    def acknowledge(self, alert_id: int, acknowledged_by: str) -> dict | None:
        alert = self.repo.acknowledge_alert(alert_id, acknowledged_by)
        if alert is not None:
            logger.info("Alert %s acknowledged by %s", alert_id, acknowledged_by)
        return alert
