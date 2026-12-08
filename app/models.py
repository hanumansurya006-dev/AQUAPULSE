"""SQLAlchemy ORM models."""

from __future__ import annotations

from sqlalchemy import JSON, Float, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Hotspot(Base):
    __tablename__ = "hotspots"

    id: Mapped[str] = mapped_column(String(48), primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    zone_id: Mapped[str] = mapped_column(String(48), index=True)
    lat: Mapped[float] = mapped_column(Float)
    lon: Mapped[float] = mapped_column(Float)
    elevation_factor: Mapped[float] = mapped_column(Float)
    drainage_factor: Mapped[float] = mapped_column(Float)
    history_factor: Mapped[float] = mapped_column(Float)
    description: Mapped[str] = mapped_column(Text, default="")


class WeatherSnapshot(Base):
    __tablename__ = "weather_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    zone_id: Mapped[str] = mapped_column(String(48), index=True)
    rainfall_1h: Mapped[float] = mapped_column(Float, default=0.0)
    rainfall_3h: Mapped[float] = mapped_column(Float, default=0.0)
    cumulative_24h: Mapped[float] = mapped_column(Float, default=0.0)
    condition: Mapped[str] = mapped_column(String(80), default="")
    source: Mapped[str] = mapped_column(String(32), default="simulated")
    fetched_at: Mapped[str] = mapped_column(String(32), index=True)


class TrafficSnapshot(Base):
    __tablename__ = "traffic_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    point_key: Mapped[str] = mapped_column(String(80), index=True)
    lat: Mapped[float] = mapped_column(Float)
    lon: Mapped[float] = mapped_column(Float)
    current_speed_kmh: Mapped[float] = mapped_column(Float, default=0.0)
    free_flow_speed_kmh: Mapped[float] = mapped_column(Float, default=0.0)
    congestion_percent: Mapped[float] = mapped_column(Float, default=0.0)
    delay_min: Mapped[float] = mapped_column(Float, default=0.0)
    source: Mapped[str] = mapped_column(String(32), default="estimated")
    fetched_at: Mapped[str] = mapped_column(String(32), index=True)


class RiskEvaluation(Base):
    __tablename__ = "risk_evaluations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    zone_id: Mapped[str] = mapped_column(String(48), index=True)
    zone_name: Mapped[str] = mapped_column(String(120))
    score: Mapped[float] = mapped_column(Float, default=0.0)
    level: Mapped[str] = mapped_column(String(16), default="low")
    rainfall_mm: Mapped[float] = mapped_column(Float, default=0.0)
    created_at: Mapped[str] = mapped_column(String(32), index=True)


class Alert(Base):
    __tablename__ = "alerts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    zone_id: Mapped[str] = mapped_column(String(48), index=True)
    zone_name: Mapped[str] = mapped_column(String(120))
    score: Mapped[float] = mapped_column(Float, default=0.0)
    level: Mapped[str] = mapped_column(String(16), default="severe")
    title: Mapped[str] = mapped_column(String(200))
    message: Mapped[str] = mapped_column(Text, default="")
    action: Mapped[str] = mapped_column(Text, default="")
    hotspots: Mapped[list] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(24), default="active", index=True)
    acknowledged_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    acknowledged_at: Mapped[str | None] = mapped_column(String(32), nullable=True)
    dedupe_key: Mapped[str] = mapped_column(String(160), index=True, default="")
    created_at: Mapped[str] = mapped_column(String(32), index=True)
    cooldown_until: Mapped[str | None] = mapped_column(String(32), nullable=True)


class Order(Base):
    __tablename__ = "orders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_no: Mapped[str] = mapped_column(String(64), unique=True)
    issued_at: Mapped[str] = mapped_column(String(32))
    authority: Mapped[str] = mapped_column(String(200))
    officer: Mapped[str] = mapped_column(String(120), default="")
    risk_level: Mapped[str] = mapped_column(String(16), default="severe")
    areas: Mapped[list] = mapped_column(JSON, default=list)
    directives: Mapped[list] = mapped_column(JSON, default=list)
    alert_ids: Mapped[list] = mapped_column(JSON, default=list)
    map_snapshot: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(24), default="issued")
    created_at: Mapped[str] = mapped_column(String(32), index=True)


class BusRoute(Base):
    __tablename__ = "bus_routes"

    id: Mapped[str] = mapped_column(String(48), primary_key=True)
    short_name: Mapped[str] = mapped_column(String(24))
    long_name: Mapped[str] = mapped_column(String(200))
    service_class: Mapped[str] = mapped_column(String(40), index=True)
    stop_ids: Mapped[list] = mapped_column(JSON, default=list)
    headway_minutes: Mapped[int] = mapped_column(Integer, default=20)
    service_start: Mapped[str] = mapped_column(String(8), default="05:00")
    service_end: Mapped[str] = mapped_column(String(8), default="23:00")
    in_vehicle_minutes: Mapped[int] = mapped_column(Integer, default=60)


class Stop(Base):
    __tablename__ = "stops"

    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    lat: Mapped[float] = mapped_column(Float)
    lon: Mapped[float] = mapped_column(Float)


class Fare(Base):
    __tablename__ = "fares"

    service_class: Mapped[str] = mapped_column(String(40), primary_key=True)
    base_fare: Mapped[float] = mapped_column(Float)
    per_stage: Mapped[float] = mapped_column(Float)
    max_fare: Mapped[float] = mapped_column(Float)


class Reminder(Base):
    __tablename__ = "reminders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    kind: Mapped[str] = mapped_column(String(32))
    title: Mapped[str] = mapped_column(String(160))
    message: Mapped[str] = mapped_column(Text, default="")
    route_id: Mapped[str | None] = mapped_column(String(48), nullable=True)
    created_at: Mapped[str] = mapped_column(String(32), index=True)


class CrowdReport(Base):
    __tablename__ = "crowd_reports"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    hotspot_id: Mapped[str | None] = mapped_column(String(48), nullable=True, index=True)
    lat: Mapped[float] = mapped_column(Float)
    lon: Mapped[float] = mapped_column(Float)
    depth_cm: Mapped[int] = mapped_column(Integer, default=0)
    note: Mapped[str] = mapped_column(Text, default="")
    photo_path: Mapped[str | None] = mapped_column(String(240), nullable=True)
    reporter: Mapped[str] = mapped_column(String(80), default="citizen")
    created_at: Mapped[str] = mapped_column(String(32), index=True)
    verified: Mapped[bool] = mapped_column(Integer, default=0)
