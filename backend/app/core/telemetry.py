import structlog
from fastapi import FastAPI

from app.core.config import Settings

logger = structlog.get_logger(__name__)


def configure_telemetry(app: FastAPI, settings: Settings) -> bool:
    """Attach OpenTelemetry FastAPI instrumentation when enabled and SDK is installed."""
    if not settings.otel_enabled:
        return False
    try:
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

        FastAPIInstrumentor.instrument_app(app)
        logger.info("opentelemetry_configured", service=settings.app_slug)
        return True
    except Exception as exc:  # pragma: no cover - optional telemetry SDK
        logger.warning("opentelemetry_unavailable", error=str(exc))
        return False
