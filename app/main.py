"""AquaPulse-BLR — FastAPI application.

Run locally with::

    uvicorn app.main:app --reload
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import BaseHTTPMiddleware

from app import __version__
from app.cache import JsonCache
from app.config import get_settings
from app.http_client import UpstreamClient
from app.repo import Repository
from app.routers import alerts as alerts_router
from app.routers import flood as flood_router
from app.routers import system as system_router
from app.routers import transit as transit_router
from app.scheduler import create_scheduler
from app.services.alert_service import AlertService, ConnectionManager
from app.services.geocode import GeocodeService
from app.services.order_service import OrderService
from app.services.risk_service import RiskService
from app.services.route_service import RoutingService
from app.services.traffic_service import TrafficService
from app.services.transit_service import TransitService
from app.services.weather_service import WeatherService

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger("aquapulse")

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"
ALLOWED_ORIGINS = [
    "http://127.0.0.1:8000",
    "http://localhost:8000",
    "http://127.0.0.1:5500",
    "http://localhost:5500",
    "*",
]


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Small in-memory sliding-window limiter for mutating API calls."""

    def __init__(self, app: Any, limit: int = 120, window_sec: int = 60) -> None:
        super().__init__(app)
        self.limit = limit
        self.window = window_sec
        self.hits: dict[str, deque[float]] = defaultdict(deque)

    async def dispatch(self, request: Request, call_next: Any) -> Any:
        path = request.url.path
        should_limit = path.startswith("/api/") and (
            request.method in {"POST", "PUT", "PATCH", "DELETE"} or path == "/api/geocode"
        )
        if should_limit:
            client = request.client.host if request.client else "unknown"
            now = time.monotonic()
            bucket = self.hits[client]
            while bucket and now - bucket[0] > self.window:
                bucket.popleft()
            if len(bucket) >= self.limit:
                return JSONResponse(
                    status_code=429,
                    content={"detail": "Too many requests. Please wait a moment and try again."},
                    headers={"Retry-After": str(self.window)},
                )
            bucket.append(now)
        return await call_next(request)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    app.state.settings = settings

    repo = Repository(settings)
    await asyncio.to_thread(repo.init_db)

    client = UpstreamClient(settings)
    cache = JsonCache(settings)
    weather = WeatherService(settings, client, cache, repo)
    traffic = TrafficService(settings, client, cache, repo)
    risk = RiskService(settings, weather, repo)
    geocoder = GeocodeService(settings, client, cache)
    routing = RoutingService(settings, client, cache, traffic, risk)
    manager = ConnectionManager()
    alert_service = AlertService(settings, risk, repo, manager)
    transit = TransitService(settings, repo, geocoder, traffic, risk)
    orders = OrderService(settings, risk, repo)

    app.state.services = SimpleNamespace(
        settings=settings,
        client=client,
        cache=cache,
        repo=repo,
        weather=weather,
        traffic=traffic,
        risk=risk,
        geocoder=geocoder,
        routing=routing,
        transit=transit,
        alerts=alert_service,
        orders=orders,
    )

    logger.info("AquaPulse-BLR starting (demo_mode=%s)", settings.demo_mode)
    await weather.refresh()
    await traffic.refresh()
    try:
        await alert_service.evaluate()
    except Exception:
        logger.exception("Initial risk evaluation failed")

    scheduler = create_scheduler(settings, weather, traffic, alert_service)
    scheduler.start()
    app.state.scheduler = scheduler

    try:
        yield
    finally:
        logger.info("AquaPulse-BLR shutting down")
        try:
            scheduler.shutdown(wait=False)
        except Exception:
            pass
        await client.close()
        await cache.close()


app = FastAPI(
    title="AquaPulse-BLR",
    version=__version__,
    description=(
        "Real-time urban waterlogging and flash-flood risk intelligence with a smart "
        "commute assistant for Bengaluru. Modelled risk, not official flood warnings."
    ),
    lifespan=lifespan,
)

app.add_middleware(GZipMiddleware, minimum_size=700)
app.add_middleware(CORSMiddleware, allow_origins=ALLOWED_ORIGINS, allow_methods=["*"], allow_headers=["*"])
app.add_middleware(RateLimitMiddleware, limit=get_settings().rate_limit_per_minute)

app.include_router(flood_router.router)
app.include_router(alerts_router.router)
app.include_router(transit_router.router)
app.include_router(system_router.router)


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    first = exc.errors()[0] if exc.errors() else {}
    location = ".".join(str(part) for part in first.get("loc", []) if part != "body")
    message = f"{location}: {first.get('msg', 'Invalid request')}" if location else "Invalid request"
    return JSONResponse(
        status_code=422,
        content={"detail": message, "errors": exc.errors()},
    )


@app.get("/", include_in_schema=False)
async def index() -> FileResponse:
    return FileResponse(FRONTEND_DIR / "index.html", media_type="text/html")


@app.get("/favicon.svg", include_in_schema=False)
async def favicon() -> FileResponse:
    return FileResponse(FRONTEND_DIR / "favicon.svg", media_type="image/svg+xml")


if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=FRONTEND_DIR), name="static")
