"""Alert, WebSocket and official-order endpoints."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field

logger = logging.getLogger("aquapulse.api.alerts")

router = APIRouter(tags=["alerts"])


def services(request: Request) -> Any:
    return request.app.state.services


class AckRequest(BaseModel):
    acknowledged_by: str = Field(default="duty_officer", min_length=2, max_length=80)


class OrderRequest(BaseModel):
    authority: str = Field(default="", max_length=160)
    officer: str = Field(default="", max_length=120)
    alert_ids: list[int] = Field(default_factory=list)


@router.websocket("/ws/alerts")
async def alerts_socket(websocket: WebSocket) -> None:
    manager = websocket.app.state.services.alerts.manager
    alerts = websocket.app.state.services.alerts
    await manager.connect(websocket)
    try:
        await websocket.send_json(
            {
                "type": "hello",
                "status": alerts.status(),
                "message": "Connected to AquaPulse-BLR live alerts",
            }
        )
        while True:
            message = await websocket.receive_text()
            if message == "ping":
                await websocket.send_json({"type": "pong"})
    except WebSocketDisconnect:
        pass
    except Exception:
        logger.info("WebSocket closed unexpectedly", exc_info=True)
    finally:
        await manager.disconnect(websocket)


@router.get("/api/alerts")
async def list_alerts(
    request: Request,
    status: str | None = Query(default=None, pattern="^(active|acknowledged)$"),
    limit: int = Query(default=25, ge=1, le=100),
) -> dict:
    stats = services(request)
    return {
        "alerts": stats.repo.alerts(limit=limit, status=status),
        "active": stats.repo.active_alerts(),
        "cooldown_sec": stats.settings.alert_cooldown_sec,
        "threshold": stats.settings.alert_threshold,
    }


@router.post("/api/alerts/{alert_id}/ack")
async def acknowledge(alert_id: int, payload: AckRequest, request: Request) -> dict:
    stats = services(request)
    alert = stats.alerts.acknowledge(alert_id, payload.acknowledged_by)
    if alert is None:
        raise HTTPException(status_code=404, detail="Alert not found")
    await stats.alerts.manager.broadcast({"type": "ack", "alert": alert})
    return {"alert": alert, "acknowledged_by": payload.acknowledged_by}


@router.post("/api/orders")
async def create_order(payload: OrderRequest, request: Request) -> dict:
    stats = services(request)
    order = stats.orders.create(
        authority=payload.authority,
        officer=payload.officer,
        alert_ids=payload.alert_ids,
    )
    return {"order": order, "print_url": f"/api/order/{order['id']}"}


@router.get("/api/order/{order_id}")
async def get_order(order_id: int, request: Request) -> dict:
    order = services(request).orders.get(order_id)
    if order is None:
        raise HTTPException(status_code=404, detail="Order not found")
    return {"order": order}

