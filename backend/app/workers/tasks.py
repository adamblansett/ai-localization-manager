import asyncio
from collections.abc import Callable
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.helpers import load_project_glossary
from app.core.config import Settings, get_settings
from app.core.metrics import metrics_registry
from app.db.session import build_worker_session_factory
from app.llm.router import LlmLocalizationRouter
from app.models.localization import BackgroundJob, Project, SourceKey, TranslationEntry
from app.review.service import record_audit_event, sync_translation_qa
from app.tm_glossary.service import search_tm_segments
from app.workers.celery_app import celery_app
from app.workers.events import job_event_bus

logger = structlog.get_logger(__name__)


def _serialize_job_event(job: BackgroundJob) -> dict[str, Any]:
    return {
        "job_id": job.id,
        "project_id": job.project_id,
        "job_type": job.job_type,
        "status": job.status,
        "locale": job.locale,
        "total_items": job.total_items,
        "processed_items": job.processed_items,
        "result": dict(job.result_json or {}),
        "error_message": job.error_message,
    }


async def execute_batch_translate_job(
    session: AsyncSession,
    job_id: str,
    settings: Settings,
    *,
    include_stale: bool = False,
    limit: int = 50,
) -> BackgroundJob:
    """Execute a queued batch AI translation job and persist progress & result."""
    job = (
        await session.execute(select(BackgroundJob).where(BackgroundJob.id == job_id))
    ).scalar_one()
    project = (
        await session.execute(select(Project).where(Project.id == job.project_id))
    ).scalar_one()

    target_locale = job.locale or (
        project.target_locales_json[0] if project.target_locales_json else "es-MX"
    )
    job.status = "running"
    await session.commit()
    await job_event_bus.publish(project.id, _serialize_job_event(job))

    try:
        source_keys = list(
            (
                await session.execute(
                    select(SourceKey)
                    .where(SourceKey.project_id == project.id)
                    .order_by(SourceKey.key_name.asc())
                )
            ).scalars()
        )
        existing_tr = {
            tr.source_key_id: tr
            for tr in (
                await session.execute(
                    select(TranslationEntry).where(
                        TranslationEntry.project_id == project.id,
                        TranslationEntry.locale == target_locale,
                    )
                )
            ).scalars()
        }

        candidates: list[tuple[SourceKey, TranslationEntry | None]] = []
        for sk in source_keys:
            if len(candidates) >= limit:
                break
            tr = existing_tr.get(sk.id)
            is_missing = tr is None or tr.status == "missing" or not tr.translated_text.strip()
            is_stale = (
                tr is not None
                and tr.status != "missing"
                and tr.source_hash_at_translation != sk.source_hash
            )
            if is_missing or (include_stale and is_stale):
                candidates.append((sk, tr))

        job.total_items = len(candidates)
        glossary_terms = await load_project_glossary(session, project.id)
        router_llm = LlmLocalizationRouter(settings)
        updated_keys: list[str] = []
        qa_created = 0

        for idx, (sk, tr) in enumerate(candidates, start=1):
            tm_matches = await search_tm_segments(
                session,
                project_id=project.id,
                source_text=sk.source_text,
                target_locale=target_locale,
                min_score=0.5,
                limit=3,
                dimensions=settings.embedding_dimensions,
            )
            suggestion = await router_llm.suggest_translation(
                source_text=sk.source_text,
                source_locale=project.source_locale,
                target_locale=target_locale,
                context=sk.context,
                glossary_terms=glossary_terms,
                tm_matches=tm_matches,
            )
            if tr is None:
                tr = TranslationEntry(
                    project_id=project.id,
                    source_key_id=sk.id,
                    locale=target_locale,
                    translated_text=suggestion.translated_text,
                    status="draft",
                    source_hash_at_translation=sk.source_hash,
                    provider=suggestion.provider_used,
                    tm_match_score=suggestion.tm_match_score,
                    cultural_notes_json=suggestion.cultural_notes,
                )
                session.add(tr)
            else:
                tr.translated_text = suggestion.translated_text
                tr.status = "draft"
                tr.source_hash_at_translation = sk.source_hash
                tr.provider = suggestion.provider_used
                tr.tm_match_score = suggestion.tm_match_score
                tr.cultural_notes_json = suggestion.cultural_notes
            await session.flush()

            findings = await sync_translation_qa(
                session,
                project=project,
                source_key=sk,
                translation=tr,
                glossary_terms=glossary_terms,
            )
            qa_created += len(findings)
            updated_keys.append(sk.key_name)
            job.processed_items = idx

        job.status = "completed"
        job.result_json = {
            "locale": target_locale,
            "processed_count": len(updated_keys),
            "qa_findings_created": qa_created,
            "updated_key_names": updated_keys,
        }
        await record_audit_event(
            session,
            project_id=project.id,
            actor=job.created_by,
            action="job.batch_translate.completed",
            entity_type="background_job",
            entity_id=job.id,
            details=job.result_json,
        )
        metrics_registry.record_job_status(job.job_type, "completed")
        await session.commit()
    except Exception as exc:  # pragma: no cover - defensive failure path
        job.status = "failed"
        job.error_message = str(exc)
        metrics_registry.record_job_status(job.job_type, "failed")
        await session.commit()

    await session.refresh(job)
    await job_event_bus.publish(project.id, _serialize_job_event(job))
    return job


async def execute_qa_scan_job(
    session: AsyncSession,
    job_id: str,
    *,
    include_nuance: bool = True,
) -> BackgroundJob:
    """Execute a queued full or locale-scoped QA scan background job."""
    job = (
        await session.execute(select(BackgroundJob).where(BackgroundJob.id == job_id))
    ).scalar_one()
    project = (
        await session.execute(select(Project).where(Project.id == job.project_id))
    ).scalar_one()

    job.status = "running"
    await session.commit()
    await job_event_bus.publish(project.id, _serialize_job_event(job))

    try:
        source_keys = {
            sk.id: sk
            for sk in (
                await session.execute(
                    select(SourceKey).where(SourceKey.project_id == project.id)
                )
            ).scalars()
        }
        stmt = select(TranslationEntry).where(TranslationEntry.project_id == project.id)
        if job.locale:
            stmt = stmt.where(TranslationEntry.locale == job.locale)
        translations = [
            tr for tr in (await session.execute(stmt)).scalars() if tr.status != "missing"
        ]
        job.total_items = len(translations)
        glossary_terms = await load_project_glossary(session, project.id)

        errors = 0
        warnings = 0
        infos = 0
        for idx, tr in enumerate(translations, start=1):
            sk = source_keys.get(tr.source_key_id)
            if sk is None:
                continue
            findings = await sync_translation_qa(
                session,
                project=project,
                source_key=sk,
                translation=tr,
                glossary_terms=glossary_terms,
                include_nuance=include_nuance,
            )
            for f in findings:
                if f.severity == "error":
                    errors += 1
                elif f.severity == "warning":
                    warnings += 1
                else:
                    infos += 1
            job.processed_items = idx

        job.status = "completed"
        job.result_json = {
            "locale": job.locale or "all",
            "scanned_translations": len(translations),
            "error_count": errors,
            "warning_count": warnings,
            "info_count": infos,
        }
        await record_audit_event(
            session,
            project_id=project.id,
            actor=job.created_by,
            action="job.qa_scan.completed",
            entity_type="background_job",
            entity_id=job.id,
            details=job.result_json,
        )
        metrics_registry.record_job_status(job.job_type, "completed")
        await session.commit()
    except Exception as exc:  # pragma: no cover
        job.status = "failed"
        job.error_message = str(exc)
        metrics_registry.record_job_status(job.job_type, "failed")
        await session.commit()

    await session.refresh(job)
    await job_event_bus.publish(project.id, _serialize_job_event(job))
    return job


async def _run_worker_coroutine(coro_fn: Callable[[AsyncSession, Settings], Any]) -> None:
    cfg = get_settings()
    engine, factory = build_worker_session_factory(cfg)
    try:
        async with factory() as session:
            await coro_fn(session, cfg)
    finally:
        await engine.dispose()


@celery_app.task(name="l10n.batch_translate")
def celery_batch_translate_task(
    job_id: str,
    include_stale: bool = False,
    limit: int = 50,
) -> None:  # pragma: no cover - requires live Celery broker
    asyncio.run(
        _run_worker_coroutine(
            lambda session, cfg: execute_batch_translate_job(
                session,
                job_id,
                cfg,
                include_stale=include_stale,
                limit=limit,
            )
        )
    )


@celery_app.task(name="l10n.qa_scan")
def celery_qa_scan_task(
    job_id: str,
    include_nuance: bool = True,
) -> None:  # pragma: no cover - requires live Celery broker
    asyncio.run(
        _run_worker_coroutine(
            lambda session, _cfg: execute_qa_scan_job(
                session,
                job_id,
                include_nuance=include_nuance,
            )
        )
    )


async def dispatch_batch_translate_job(
    session: AsyncSession,
    job: BackgroundJob,
    settings: Settings,
    *,
    include_stale: bool = False,
    limit: int = 50,
) -> BackgroundJob:
    """Dispatch batch AI job via Celery when enabled, falling back to inline mode."""
    metrics_registry.record_job_status(job.job_type, "queued")
    if settings.task_execution_mode == "celery":
        try:  # pragma: no cover - requires live Redis broker
            celery_batch_translate_task.delay(job.id, include_stale, limit)
            return job
        except Exception as exc:
            logger.warning("celery_dispatch_fallback_inline", error=str(exc))

    return await execute_batch_translate_job(
        session,
        job.id,
        settings,
        include_stale=include_stale,
        limit=limit,
    )


async def dispatch_qa_scan_job(
    session: AsyncSession,
    job: BackgroundJob,
    settings: Settings,
    *,
    include_nuance: bool = True,
) -> BackgroundJob:
    """Dispatch QA scan job via Celery when enabled, falling back to inline mode."""
    metrics_registry.record_job_status(job.job_type, "queued")
    if settings.task_execution_mode == "celery":
        try:  # pragma: no cover - requires live Redis broker
            celery_qa_scan_task.delay(job.id, include_nuance)
            return job
        except Exception as exc:
            logger.warning("celery_dispatch_fallback_inline", error=str(exc))

    return await execute_qa_scan_job(
        session,
        job.id,
        include_nuance=include_nuance,
    )
