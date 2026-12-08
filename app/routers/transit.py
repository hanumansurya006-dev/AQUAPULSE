"""Traffic, fare and reminder endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api", tags=["transit"])


def services(request: Request) -> Any:
    return request.app.state.services


class TransitRequest(BaseModel):
    pickup: str = Field(min_length=2, max_length=120)
    drop: str = Field(min_length=2, max_length=120)
    lang: str = Field(default="en", max_length=5)


@router.post("/transit/options")
async def transit_options(payload: TransitRequest, request: Request) -> dict:
    stats = services(request)
    try:
        return await stats.transit.options(payload.pickup, payload.drop, payload.lang)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/transit/routes")
async def transit_routes(request: Request) -> dict:
    return {"routes": services(request).transit.routes_summary()}


@router.get("/transit/buses/{route_id}/live")
async def live_buses(route_id: str, request: Request) -> dict:
    result = services(request).transit.live_buses(route_id)
    if not result.get("found"):
        raise HTTPException(status_code=404, detail="Route not found")
    return result


@router.get("/traffic/flow")
async def traffic_flow(request: Request, route_id: str = Query(min_length=1, max_length=60)) -> dict:
    return await services(request).traffic.flow_for_route(route_id)


@router.get("/traffic/incidents")
async def traffic_incidents(request: Request, route_id: str = Query(min_length=1, max_length=60)) -> dict:
    stats = services(request)
    route = stats.transit.routes.get(route_id)
    if route is None:
        raise HTTPException(status_code=404, detail="Route not found")
    stops = stats.transit.route_stops(route)
    incidents = await stats.traffic.incidents([(stop["lat"], stop["lon"]) for stop in stops])
    return {
        "route_id": route_id,
        "route_name": f"{route['short_name']} · {route['long_name']}",
        "incidents": incidents,
        "source": "live+simulated" if stats.settings.tomtom_configured else "simulated",
        "note": "Simulated incidents demonstrate the layer when no TomTom key is configured.",
    }


@router.get("/reminders")
async def reminders(request: Request) -> dict:
    return services(request).transit.reminders()
