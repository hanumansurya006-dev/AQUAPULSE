"""Persistence layer (SQLite by default, any SQLAlchemy URL accepted)."""

from __future__ import annotations

import logging
from contextlib import contextmanager
from datetime import timedelta
from typing import Any, Iterator

from sqlalchemy import create_engine, delete, select
from sqlalchemy.orm import Session, sessionmaker

from app import models
from app.config import Settings
from app.seed import BUS_ROUTES, FARES, HOTSPOTS, STOPS
from app.timeutil import iso_utc, parse_iso, utcnow

logger = logging.getLogger("aquapulse.repo")


class Repository:
    def __init__(self, settings: Settings) -> None:
        connection_args: dict[str, Any] = {}
        if settings.database_url.startswith("sqlite"):
            connection_args["check_same_thread"] = False
        self.engine = create_engine(settings.database_url, connect_args=connection_args, future=True)
        self._session_factory = sessionmaker(bind=self.engine, expire_on_commit=False, future=True)
        self.settings = settings

    # ------------------------------------------------------------------ setup
    def init_db(self) -> None:
        models.Base.metadata.create_all(self.engine)
        self.seed()

    @contextmanager
    def session(self) -> Iterator[Session]:
        session = self._session_factory()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def seed(self) -> None:
        with self.session() as session:
            for spot in HOTSPOTS:
                existing = session.get(models.Hotspot, spot["id"])
                if existing is None:
                    session.add(models.Hotspot(**spot))
                else:
                    for key, value in spot.items():
                        setattr(existing, key, value)

            for stop in STOPS:
                if session.get(models.Stop, stop["id"]) is None:
                    session.add(models.Stop(**stop))

            for route in BUS_ROUTES:
                if session.get(models.BusRoute, route["id"]) is None:
                    session.add(models.BusRoute(**route))

            for fare in FARES:
                if session.get(models.Fare, fare["service_class"]) is None:
                    session.add(models.Fare(**fare))

    # ---------------------------------------------------------------- hotspots
    def hotspots(self) -> list[dict]:
        with self.session() as session:
            rows = session.scalars(select(models.Hotspot).order_by(models.Hotspot.name)).all()
            return [
                {
                    "id": row.id,
                    "name": row.name,
                    "zone_id": row.zone_id,
                    "lat": row.lat,
                    "lon": row.lon,
                    "elevation_factor": row.elevation_factor,
                    "drainage_factor": row.drainage_factor,
                    "history_factor": row.history_factor,
                    "description": row.description,
                }
                for row in rows
            ]

    # ---------------------------------------------------------------- snapshots
    def add_weather_snapshots(self, rows: list[dict]) -> None:
        if not rows:
            return
        with self.session() as session:
            session.add_all([models.WeatherSnapshot(**row) for row in rows])

    def add_traffic_snapshots(self, rows: list[dict]) -> None:
        if not rows:
            return
        with self.session() as session:
            session.add_all([models.TrafficSnapshot(**row) for row in rows])

    def add_risk_evaluations(self, rows: list[dict]) -> None:
        if not rows:
            return
        with self.session() as session:
            session.add_all([models.RiskEvaluation(**row) for row in rows])

    def risk_history(self, days: int = 30) -> list[dict]:
        cutoff = iso_utc(utcnow() - timedelta(days=days))
        with self.session() as session:
            rows = session.scalars(
                select(models.RiskEvaluation)
                .where(models.RiskEvaluation.created_at >= cutoff)
                .order_by(models.RiskEvaluation.created_at)
            ).all()
            return [
                {
                    "zone_id": row.zone_id,
                    "zone_name": row.zone_name,
                    "score": row.score,
                    "level": row.level,
                    "rainfall_mm": row.rainfall_mm,
                    "created_at": row.created_at,
                }
                for row in rows
            ]

    # ------------------------------------------------------------------- alerts
    def add_alert(self, values: dict) -> dict:
        with self.session() as session:
            alert = models.Alert(**values)
            session.add(alert)
            session.flush()
            payload = self._alert_dict(alert)
        return payload

    def _alert_dict(self, row: models.Alert) -> dict:
        return {
            "id": row.id,
            "zone_id": row.zone_id,
            "zone_name": row.zone_name,
            "score": row.score,
            "level": row.level,
            "title": row.title,
            "message": row.message,
            "action": row.action,
            "hotspots": row.hotspots or [],
            "status": row.status,
            "acknowledged_by": row.acknowledged_by,
            "acknowledged_at": row.acknowledged_at,
            "created_at": row.created_at,
        }

    def recent_zone_alert(self, zone_id: str, cooldown_sec: int) -> dict | None:
        cutoff = iso_utc(utcnow() - timedelta(seconds=max(0, cooldown_sec)))
        with self.session() as session:
            row = session.scalars(
                select(models.Alert)
                .where(models.Alert.zone_id == zone_id)
                .where(models.Alert.created_at >= cutoff)
                .order_by(models.Alert.id.desc())
                .limit(1)
            ).first()
            return self._alert_dict(row) if row else None

    def alerts(self, limit: int = 25, status: str | None = None) -> list[dict]:
        with self.session() as session:
            statement = select(models.Alert).order_by(models.Alert.id.desc()).limit(limit)
            if status:
                statement = statement.where(models.Alert.status == status)
            return [self._alert_dict(row) for row in session.scalars(statement).all()]

    def active_alerts(self) -> list[dict]:
        with self.session() as session:
            rows = session.scalars(
                select(models.Alert).where(models.Alert.status == "active").order_by(models.Alert.id.desc())
            ).all()
            return [self._alert_dict(row) for row in rows]

    def get_alert(self, alert_id: int) -> dict | None:
        with self.session() as session:
            row = session.get(models.Alert, alert_id)
            return self._alert_dict(row) if row else None

    def acknowledge_alert(self, alert_id: int, acknowledged_by: str) -> dict | None:
        with self.session() as session:
            row = session.get(models.Alert, alert_id)
            if row is None:
                return None
            row.status = "acknowledged"
            row.acknowledged_by = acknowledged_by
            row.acknowledged_at = iso_utc()
            session.flush()
            return self._alert_dict(row)

    # ------------------------------------------------------------------- orders
    def add_order(self, values: dict) -> dict:
        with self.session() as session:
            count = session.query(models.Order).count()
            order = models.Order(order_no=self._next_order_no(count), **values)
            session.add(order)
            session.flush()
            return self._order_dict(order)

    def _next_order_no(self, count: int) -> str:
        return f"APBLR/{utcnow().year}/{count + 1:04d}"

    def _order_dict(self, row: models.Order) -> dict:
        return {
            "id": row.id,
            "order_no": row.order_no,
            "issued_at": row.issued_at,
            "authority": row.authority,
            "officer": row.officer,
            "risk_level": row.risk_level,
            "areas": row.areas or [],
            "directives": row.directives or [],
            "alert_ids": row.alert_ids or [],
            "map_snapshot": row.map_snapshot or {},
            "status": row.status,
            "created_at": row.created_at,
        }

    def get_order(self, order_id: int) -> dict | None:
        with self.session() as session:
            row = session.get(models.Order, order_id)
            return self._order_dict(row) if row else None

    # ------------------------------------------------------------------ transit
    def bus_routes(self) -> list[dict]:
        with self.session() as session:
            rows = session.scalars(select(models.BusRoute).order_by(models.BusRoute.short_name)).all()
            return [
                {
                    "id": row.id,
                    "short_name": row.short_name,
                    "long_name": row.long_name,
                    "service_class": row.service_class,
                    "stop_ids": row.stop_ids or [],
                    "headway_minutes": row.headway_minutes,
                    "service_start": row.service_start,
                    "service_end": row.service_end,
                    "in_vehicle_minutes": row.in_vehicle_minutes,
                }
                for row in rows
            ]

    def stops(self) -> list[dict]:
        with self.session() as session:
            rows = session.scalars(select(models.Stop).order_by(models.Stop.id)).all()
            return [{"id": row.id, "name": row.name, "lat": row.lat, "lon": row.lon} for row in rows]

    def fares(self) -> dict[str, dict]:
        with self.session() as session:
            rows = session.scalars(select(models.Fare)).all()
            return {
                row.service_class: {
                    "base_fare": row.base_fare,
                    "per_stage": row.per_stage,
                    "max_fare": row.max_fare,
                }
                for row in rows
            }

    # --------------------------------------------------------------- reminders
    def add_reminders(self, rows: list[dict]) -> None:
        if not rows:
            return
        with self.session() as session:
            session.add_all([models.Reminder(**row) for row in rows])

    # ------------------------------------------------------------ crowd reports
    def add_crowd_report(self, values: dict) -> dict:
        with self.session() as session:
            report = models.CrowdReport(**values)
            session.add(report)
            session.flush()
            return self._crowd_dict(report)

    def _crowd_dict(self, row: models.CrowdReport) -> dict:
        return {
            "id": row.id,
            "hotspot_id": row.hotspot_id,
            "lat": row.lat,
            "lon": row.lon,
            "depth_cm": row.depth_cm,
            "note": row.note,
            "photo_path": row.photo_path,
            "reporter": row.reporter,
            "created_at": row.created_at,
            "verified": bool(row.verified),
        }

    def crowd_report(self, report_id: int) -> dict | None:
        with self.session() as session:
            row = session.get(models.CrowdReport, report_id)
            return self._crowd_dict(row) if row else None

    def crowd_reports(self, limit: int = 30) -> list[dict]:
        with self.session() as session:
            rows = session.scalars(
                select(models.CrowdReport).order_by(models.CrowdReport.id.desc()).limit(limit)
            ).all()
            return [self._crowd_dict(row) for row in rows]

    def crowd_bonus(self, max_age_min: int = 180) -> dict[str, float]:
        """Recent citizen reports add a small, bounded score boost per hotspot."""

        cutoff = iso_utc(utcnow() - timedelta(minutes=max_age_min))
        with self.session() as session:
            rows = session.scalars(
                select(models.CrowdReport)
                .where(models.CrowdReport.created_at >= cutoff)
                .where(models.CrowdReport.hotspot_id.is_not(None))
            ).all()
            counts: dict[str, int] = {}
            for row in rows:
                if row.hotspot_id:
                    counts[row.hotspot_id] = counts.get(row.hotspot_id, 0) + 1
        return {key: min(15.0, 5.0 * count) for key, count in counts.items()}

    # ------------------------------------------------------------------ pruning
    def prune(self) -> None:
        cutoff = iso_utc(utcnow() - timedelta(days=30))
        with self.session() as session:
            session.execute(delete(models.RiskEvaluation).where(models.RiskEvaluation.created_at < cutoff))
            weather_cutoff = iso_utc(utcnow() - timedelta(days=3))
            session.execute(delete(models.WeatherSnapshot).where(models.WeatherSnapshot.fetched_at < weather_cutoff))
