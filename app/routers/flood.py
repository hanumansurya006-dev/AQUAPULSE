"""Flood detection endpoints."""

from __future__ import annotations

import logging
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from app.seed import ZONES
from app.timeutil import iso_utc

logger = logging.getLogger("aquapulse.api.flood")

router = APIRouter(prefix="/api", tags=["flood"])


def services(request: Request) -> Any:
    return request.app.state.services


class RouteRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    from_: str = Field(alias="from", min_length=2, max_length=120)
    to: str = Field(min_length=2, max_length=120)
    lang: str = Field(default="en", max_length=5)


class DemoRainRequest(BaseModel):
    mm_hr: float | None = Field(default=None, ge=0, le=120)
    enabled: bool = True


class DemoOutageRequest(BaseModel):
    enabled: bool = True


@router.get("/geocode")
async def geocode(
    request: Request,
    q: str = Query(..., min_length=2, max_length=80),
    lang: str = Query(default="en", max_length=5),
) -> dict:
    return await services(request).geocoder.search(q, lang)


@router.get("/places/popular")
async def popular_places(request: Request) -> dict:
    geocoder = services(request).geocoder
    return {
        "places": geocoder.suggest(12),
        "demo_pairs": [
            {"from": "Avalahalli (Yelahanka)", "to": "Yelahanka", "label": "Avalahalli → Yelahanka"},
            {"from": "Silk Board", "to": "Bellandur", "label": "Silk Board → Bellandur"},
            {"from": "Majestic", "to": "Kempegowda International Airport", "label": "Majestic → Airport"},
            {"from": "Hebbal", "to": "KR Circle", "label": "Hebbal → KR Circle"},
        ],
        "transit_destinations": ["Majestic", "Kempegowda International Airport", "Electronic City", "Whitefield"],
        "languages": [
            {"code": "en", "tag": "en-IN", "label": "English"},
            {"code": "kn", "tag": "kn-IN", "label": "ಕನ್ನಡ"},
            {"code": "hi", "tag": "hi-IN", "label": "हिन्दी"},
            {"code": "ta", "tag": "ta-IN", "label": "தமிழ்"},
            {"code": "te", "tag": "te-IN", "label": "తెలుగు"},
        ],
    }


@router.get("/flood/hotspots")
async def hotspots(request: Request) -> JSONResponse:
    stats = services(request)
    features = []
    for spot in stats.risk.hotspot_risks():
        features.append(
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [spot["lon"], spot["lat"]]},
                "properties": {
                    "id": spot["id"],
                    "name": spot["name"],
                    "zone_id": spot["zone_id"],
                    "zone_name": next((zone["name"] for zone in ZONES if zone["id"] == spot["zone_id"]), ""),
                    "risk_score": spot["score"],
                    "risk_level": spot["level"],
                    "risk_label": spot["label"],
                    "risk_color": spot["color"],
                    "rainfall_mm_hr": spot["rainfall_mm_hr"],
                    "cumulative_24h_mm": spot["cumulative_24h_mm"],
                    "elevation_factor": spot["elevation_factor"],
                    "drainage_factor": spot["drainage_factor"],
                    "history_factor": spot["history_factor"],
                    "crowd_bonus": spot["crowd_bonus"],
                    "description": spot["description"],
                },
            }
        )
    return JSONResponse(
        content={
            "type": "FeatureCollection",
            "generated_at": iso_utc(),
            "features": features,
            "wards": [
                {
                    "type": "Feature",
                    "geometry": {"type": "Polygon", "coordinates": [zone["boundary"]]},
                    "properties": {"id": zone["id"], "name": zone["name"]},
                }
                for zone in ZONES
            ],
        },
        media_type="application/geo+json",
    )


@router.get("/flood/status")
async def flood_status(request: Request) -> dict:
    stats = services(request)
    status = stats.alerts.status()
    status["traffic"] = stats.traffic.summary()
    status["demo_mode"] = stats.settings.demo_mode
    status["refresh_interval_sec"] = stats.settings.refresh_interval_sec
    return status


@router.post("/flood/routes")
async def flood_routes(payload: RouteRequest, request: Request) -> dict:
    stats = services(request)
    try:
        return await stats.routing.plan_text(payload.from_, payload.to, stats.geocoder, payload.lang)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/flood/history")
async def flood_history(request: Request, days: int = Query(default=30, ge=1, le=180)) -> dict:
    stats = services(request)
    history = stats.repo.risk_history(days)
    risks = {spot["id"]: spot for spot in stats.risk.hotspot_risks()}
    counts: dict[str, int] = {}
    maxima: dict[str, float] = {}
    for row in history:
        counts[row["zone_id"]] = counts.get(row["zone_id"], 0) + (1 if row["score"] > 60 else 0)
        maxima[row["zone_id"]] = max(maxima.get(row["zone_id"], 0.0), row["score"])

    zones = []
    for zone in ZONES:
        members = [spot for spot in risks.values() if spot["zone_id"] == zone["id"]]
        observed = counts.get(zone["id"], 0)
        baseline = round(sum(spot["history_factor"] * 12 for spot in members) / max(len(members), 1))
        zones.append(
            {
                "id": zone["id"],
                "name": zone["name"],
                "lat": zone["lat"],
                "lon": zone["lon"],
                "boundary": zone["boundary"],
                "observed_high_windows": observed,
                "peak_score": maxima.get(zone["id"], 0.0),
                "baseline_incidents_per_year": baseline,
                "intensity": round(min(1.0, (observed / 6) if history else baseline / 12), 3),
                "source": "observed" if history else "modelled-baseline",
            }
        )
    return {
        "days": days,
        "evaluations": len(history),
        "generated_at": iso_utc(),
        "zones": zones,
        "hotspots": [
            {
                "id": spot["id"],
                "name": spot["name"],
                "lat": spot["lat"],
                "lon": spot["lon"],
                "history_factor": spot["history_factor"],
                "baseline_incidents_per_year": round(spot["history_factor"] * 12),
            }
            for spot in risks.values()
        ],
        "note": "Observed counts come from risk evaluations stored while the server runs; "
                "before that, a modelled annual baseline is shown.",
    }


@router.post("/flood/reports")
async def create_report(
    request: Request,
    lat: float = Form(...),
    lon: float = Form(...),
    depth_cm: int = Form(default=0),
    note: str = Form(default=""),
    hotspot_id: str | None = Form(default=None),
    reporter: str = Form(default="citizen"),
    photo: UploadFile | None = File(default=None),
) -> dict:
    stats = services(request)
    min_lon, min_lat, max_lon, max_lat = stats.settings.city_bbox
    if not (min_lat <= lat <= max_lat and min_lon <= lon <= max_lon):
        raise HTTPException(status_code=422, detail="Location must be inside the Bengaluru bounding box")
    if not (0 <= depth_cm <= 200):
        raise HTTPException(status_code=422, detail="Water depth must be between 0 and 200 cm")
    note = (note or "").strip()[:500]
    reporter = (reporter or "citizen").strip()[:60] or "citizen"

    photo_path = None
    if photo is not None and photo.filename:
        content_type = photo.content_type or ""
        if not content_type.startswith("image/"):
            raise HTTPException(status_code=422, detail="Photo must be an image")
        data = await photo.read()
        if len(data) > 2 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="Photo must be smaller than 2 MB")
        upload_dir = Path(stats.settings.upload_dir)
        upload_dir.mkdir(parents=True, exist_ok=True)
        suffix = Path(photo.filename).suffix.lower()[:6]
        if suffix not in {".jpg", ".jpeg", ".png", ".webp", ".gif"}:
            raise HTTPException(status_code=422, detail="Unsupported image type")
        name = f"{uuid.uuid4().hex}{suffix}"
        (upload_dir / name).write_bytes(data)
        photo_path = str(upload_dir / name)

    reports = await __import__("asyncio").to_thread(
        stats.repo.add_crowd_report,
        {
            "hotspot_id": hotspot_id or None,
            "lat": lat,
            "lon": lon,
            "depth_cm": depth_cm,
            "note": note,
            "photo_path": photo_path,
            "reporter": reporter,
            "created_at": iso_utc(),
        },
    )
    status = await stats.alerts.evaluate()
    return {"report": reports, "message": "Report recorded. It now adds a small boost to that hotspot's risk.", "status": status}


@router.get("/flood/reports")
async def list_reports(request: Request, limit: int = Query(default=20, ge=1, le=100)) -> dict:
    stats = services(request)
    reports = stats.repo.crowd_reports(limit)
    for report in reports:
        if report.get("photo_path"):
            report["photo_path"] = "/api/flood/reports/" + str(report["id"]) + "/photo"
    return {"reports": reports, "count": len(reports)}


@router.get("/flood/reports/{report_id}/photo")
async def report_photo(report_id: int, request: Request) -> Any:
    from fastapi.responses import FileResponse

    report = services(request).repo.crowd_report(report_id)
    if not report or not report.get("photo_path"):
        raise HTTPException(status_code=404, detail="Photo not found")
    path = Path(report["photo_path"])
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Photo file missing")
    return FileResponse(path)


@router.post("/demo/rainfall")
async def set_demo_rainfall(payload: DemoRainRequest, request: Request) -> dict:
    stats = services(request)
    if not stats.settings.demo_mode:
        raise HTTPException(status_code=403, detail="Demo mode is disabled")
    value = payload.mm_hr if payload.enabled else None
    stats.weather.set_override(value)
    await stats.weather.refresh()
    status = await stats.alerts.evaluate()
    return {"demo_override_mm_hr": stats.weather.override_mm, "status": status}


@router.post("/demo/outage")
async def set_demo_outage(payload: DemoOutageRequest, request: Request) -> dict:
    """Simulate an upstream provider outage to exercise the cache fallback."""

    stats = services(request)
    if not stats.settings.demo_mode:
        raise HTTPException(status_code=403, detail="Demo mode is disabled")
    stats.weather.set_outage(payload.enabled)
    await stats.weather.refresh()
    status = await stats.alerts.evaluate()
    return {"simulated_outage": stats.weather.simulate_outage, "status": status}


@router.delete("/demo/rainfall")
async def clear_demo_rainfall(request: Request) -> dict:
    stats = services(request)
    if not stats.settings.demo_mode:
        raise HTTPException(status_code=403, detail="Demo mode is disabled")
    stats.weather.set_override(None)
    await stats.weather.refresh()
    status = await stats.alerts.evaluate()
    return {"demo_override_mm_hr": None, "status": status}
