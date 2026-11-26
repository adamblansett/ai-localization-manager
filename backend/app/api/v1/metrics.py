from typing import Any

from fastapi import APIRouter
from fastapi.responses import PlainTextResponse

from app.core.metrics import metrics_registry

router = APIRouter(prefix="/metrics", tags=["observability"])


@router.get("", response_class=PlainTextResponse)
async def prometheus_metrics() -> PlainTextResponse:
    """Expose Prometheus text-format metrics for scraping."""
    return PlainTextResponse(
        metrics_registry.render_prometheus(),
        media_type="text/plain; version=0.0.4; charset=utf-8",
    )


@router.get("/summary")
async def metrics_summary() -> dict[str, Any]:
    """Return structured JSON summary of runtime telemetry counters."""
    return metrics_registry.summary()
