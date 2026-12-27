from typing import Any

from fastapi import APIRouter, Depends
from fastapi.responses import PlainTextResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.metrics import metrics_registry
from app.core.telemetry import refresh_live_telemetry_gauges
from app.db.session import get_db

router = APIRouter(prefix="/metrics", tags=["observability"])
root_metrics_router = APIRouter(tags=["observability"])


async def _render_prometheus_response(session: AsyncSession) -> PlainTextResponse:
    """Refresh live audit-chain and missing-key gauges, then render Prometheus exposition."""
    await refresh_live_telemetry_gauges(session)
    return PlainTextResponse(
        metrics_registry.render_prometheus(),
        media_type="text/plain; version=0.0.4; charset=utf-8",
    )


@root_metrics_router.get("/metrics", response_class=PlainTextResponse)
async def root_prometheus_metrics(
    session: AsyncSession = Depends(get_db),
) -> PlainTextResponse:
    """Expose root Prometheus /metrics endpoint (exempt from rate limiting)."""
    return await _render_prometheus_response(session)


@router.get("", response_class=PlainTextResponse)
async def prometheus_metrics(
    session: AsyncSession = Depends(get_db),
) -> PlainTextResponse:
    """Expose versioned Prometheus text-format metrics for scraping."""
    return await _render_prometheus_response(session)


@router.get("/summary")
async def metrics_summary(
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Return structured JSON summary of runtime telemetry counters and live gauges."""
    await refresh_live_telemetry_gauges(session)
    return metrics_registry.summary()
