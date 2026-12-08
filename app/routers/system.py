"""System health and dashboard metadata."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.timeutil import iso_utc

router = APIRouter(prefix="/api", tags=["system"])


def services(request: Request) -> Any:
    return request.app.state.services


@router.get("/health")
async def health(request: Request) -> JSONResponse:
    stats = services(request)
    weather = stats.weather.status()
    scheduler = getattr(request.app.state, "scheduler", None)
    jobs = []
    if scheduler is not None:
        try:
            jobs = [
                {
                    "id": job.id,
                    "name": job.name,
                    "next_run": job.next_run_time.isoformat() if job.next_run_time else None,
                }
                for job in scheduler.get_jobs()
            ]
        except Exception:
            jobs = []

    healthy = (not weather["stale"]) and (stats.settings.owm_configured or stats.settings.demo_mode)
    payload = {
        "status": "ok" if healthy else "degraded",
        "app": stats.settings.app_name,
        "version": "2.0.0",
        "time": iso_utc(),
        "mode": weather["mode"],
        "demo_mode": stats.settings.demo_mode,
        "upstream": {
            "openweathermap": {
                "configured": stats.settings.owm_configured,
                "ok": weather["source"] in {"live", "demo-override", "simulated"},
                "source": weather["source"],
                "updated_at": weather["updated_at"],
                "last_error": weather["last_error"],
            },
            "tomtom": {
                "configured": stats.settings.tomtom_configured,
                "ok": stats.settings.tomtom_configured,
                "last_error": stats.traffic.last_error,
            },
            "osrm": {"base_url": stats.settings.osrm_base_url},
            "nominatim": {"base_url": stats.settings.nominatim_base_url},
        },
        "cache": {
            "database": stats.settings.database_url.split("://", 1)[0],
            "weather_age_sec": weather["age_sec"],
            "stale": weather["stale"],
            "cache_max_age_sec": stats.settings.cache_max_age_sec,
            "redis": bool(stats.settings.redis_url),
        },
        "scheduler": {"running": bool(scheduler and scheduler.running), "jobs": jobs},
        "websocket_clients": stats.alerts.manager.client_count,
        "evaluations": stats.alerts.evaluation_count,
        "http": {
            "calls": stats.client.calls,
            "failures": stats.client.failures,
            "last_error": stats.client.last_error,
        },
    }
    return JSONResponse(status_code=200 if healthy else 503, content=payload)


@router.get("/meta")
async def meta(request: Request) -> dict:
    stats = services(request)
    return {
        "app": stats.settings.app_name,
        "city": stats.settings.city_name,
        "demo_mode": stats.settings.demo_mode,
        "alert_threshold": stats.settings.alert_threshold,
        "alert_eval_interval_sec": stats.settings.alert_eval_interval_sec,
        "refresh_interval_sec": stats.settings.refresh_interval_sec,
        "hotspot_buffer_m": stats.settings.hotspot_buffer_m,
        "risk_weights": stats.settings.weights.as_dict(),
        "thresholds": {
            "moderate": 30,
            "high": 60,
            "severe": stats.settings.alert_threshold,
        },
        "providers": {
            "openweathermap": stats.settings.owm_configured,
            "tomtom": stats.settings.tomtom_configured,
        },
        "catchment": {
            "lat": stats.settings.city_lat,
            "lon": stats.settings.city_lon,
            "bbox": list(stats.settings.city_bbox),
        },
    }
