from collections import defaultdict

import structlog
from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.metrics import metrics_registry
from app.models.localization import Project, SourceKey, TranslationEntry
from app.review.service import AuditChainVerification, verify_audit_chain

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


async def refresh_live_telemetry_gauges(session: AsyncSession) -> AuditChainVerification:
    """Refresh live SHA-256 audit-chain health and missing-key gauges from database state."""
    verification = await verify_audit_chain(session)

    projects = list((await session.execute(select(Project))).scalars())
    source_keys = list((await session.execute(select(SourceKey))).scalars())
    translations = list((await session.execute(select(TranslationEntry))).scalars())

    keys_by_project: dict[str, list[SourceKey]] = defaultdict(list)
    for sk in source_keys:
        keys_by_project[sk.project_id].append(sk)

    translated_pairs: set[tuple[str, str, str]] = {
        (tr.project_id, tr.source_key_id, tr.locale)
        for tr in translations
        if tr.status != "missing" and tr.translated_text.strip()
    }

    missing_by_locale: dict[str, int] = defaultdict(int)
    total_missing = 0
    for proj in projects:
        proj_keys = keys_by_project.get(proj.id, [])
        for loc in proj.target_locales_json or []:
            loc_missing = sum(
                1 for sk in proj_keys if (proj.id, sk.id, loc) not in translated_pairs
            )
            missing_by_locale[loc] += loc_missing
            total_missing += loc_missing

    metrics_registry.set_live_missing_keys(
        total_missing=total_missing,
        by_locale=dict(missing_by_locale),
    )
    return verification
