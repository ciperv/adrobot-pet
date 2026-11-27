"""Health / readiness endpoint."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db

router = APIRouter()


@router.get("/health", summary="Service health")
async def health(db: AsyncSession = Depends(get_db)) -> JSONResponse:
    """Report service and database connectivity.

    Returns HTTP 200 when the database is reachable and HTTP 503 when it is
    not, so orchestrators (Docker healthcheck, load balancers) can gate on it.
    """

    try:
        await db.execute(text("SELECT 1"))
        database = "up"
        status = "ok"
        status_code = 200
    except Exception:  # noqa: BLE001 - report unavailable rather than crash
        database = "down"
        status = "degraded"
        status_code = 503
    return JSONResponse(
        status_code=status_code,
        content={"status": status, "database": database},
    )