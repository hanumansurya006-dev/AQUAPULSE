"""APScheduler wiring for upstream refresh and periodic risk evaluation."""

from __future__ import annotations

import logging
from datetime import timedelta

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger

from app.config import Settings
from app.services.alert_service import AlertService
from app.services.traffic_service import TrafficService
from app.services.weather_service import WeatherService
from app.timeutil import IST, utcnow

logger = logging.getLogger("aquapulse.scheduler")


def create_scheduler(
    settings: Settings,
    weather: WeatherService,
    traffic: TrafficService,
    alerts: AlertService,
) -> AsyncIOScheduler:
    scheduler = AsyncIOScheduler(timezone=IST)

    async def refresh_upstream() -> None:
        await weather.refresh()
        await traffic.refresh()

    scheduler.add_job(
        refresh_upstream,
        IntervalTrigger(seconds=settings.refresh_interval_sec),
        id="upstream_refresh",
        name="Weather + traffic refresh",
        max_instances=1,
        coalesce=True,
        replace_existing=True,
        next_run_time=utcnow() + timedelta(seconds=settings.refresh_interval_sec),
    )
    scheduler.add_job(
        alerts.evaluate,
        IntervalTrigger(seconds=settings.alert_eval_interval_sec),
        id="risk_evaluation",
        name="Flood risk evaluation",
        max_instances=1,
        coalesce=True,
        replace_existing=True,
        next_run_time=utcnow() + timedelta(seconds=5),
    )
    logger.info(
        "Scheduler configured: refresh %ss, evaluation %ss",
        settings.refresh_interval_sec,
        settings.alert_eval_interval_sec,
    )
    return scheduler
