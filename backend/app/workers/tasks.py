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
        metrics_registry.record_worker_run(task="l10n.batch_translate", status="completed")
        await session.commit()
    except Exception as exc:  # pragma: no cover - defensive failure path
        job.status = "failed"
        job.error_message = str(exc)
        metrics_registry.record_job_status(job.job_type, "failed")
        metrics_registry.record_worker_run(task="l10n.batch_translate", status="failed")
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
        metrics_registry.record_worker_run(task="l10n.qa_scan", status="completed")
        await session.commit()
    except Exception as exc:  # pragma: no cover
        job.status = "failed"
        job.error_message = str(exc)
        metrics_registry.record_job_status(job.job_type, "failed")
        metrics_registry.record_worker_run(task="l10n.qa_scan", status="failed")
        await session.commit()

    await session.refresh(job)
    await job_event_bus.publish(project.id, _serialize_job_event(job))
    return job


async def execute_audit_chain_integrity_check(
    session: AsyncSession,
    *,
    mode: str = "inline",
) -> dict[str, Any]:
    """Verify SHA-256 audit hash chain integrity and refresh Prometheus health gauge."""
    from app.core.telemetry import refresh_live_telemetry_gauges

    verification = await refresh_live_telemetry_gauges(session)
    status_label = "completed" if verification.valid else "degraded"
    metrics_registry.record_worker_run(
        task="audit_chain_integrity_check",
        status=status_label,
        mode=mode,
    )
    return {
        "valid": verification.valid,
        "total_events": verification.total_events,
        "verified_events": verification.verified_events,
        "head_hash": verification.head_hash,
        "broken_at_index": verification.broken_at_index,
        "broken_event_id": verification.broken_event_id,
        "reason": verification.reason,
    }


async def execute_qa_missing_key_gate_sweep(
    session: AsyncSession,
    *,
    mode: str = "inline",
) -> dict[str, Any]:
    """Evaluate CI missing-key release gates across all projects and refresh QA gate metrics."""
    from app.models.localization import QaFinding
    from app.review.service import evaluate_ci_gate

    projects = list((await session.execute(select(Project))).scalars())
    passed_projects = 0
    blocked_projects = 0
    total_missing_keys = 0
    project_reports: list[dict[str, Any]] = []

    for project in projects:
        source_keys = list(
            (
                await session.execute(
                    select(SourceKey)
                    .where(SourceKey.project_id == project.id)
                    .order_by(SourceKey.key_name.asc())
                )
            ).scalars()
        )
        translations = list(
            (
                await session.execute(
                    select(TranslationEntry).where(TranslationEntry.project_id == project.id)
                )
            ).scalars()
        )
        open_errors = set(
            (
                await session.execute(
                    select(QaFinding.translation_id).where(
                        QaFinding.project_id == project.id,
                        QaFinding.resolved.is_(False),
                        QaFinding.severity == "error",
                    )
                )
            ).scalars()
        )
        gate = evaluate_ci_gate(
            project=project,
            source_keys=source_keys,
            translations=translations,
            error_translation_ids=open_errors,
            fail_on_missing=True,
            fail_on_stale=True,
            fail_on_qa_errors=True,
        )
        if gate.passed:
            passed_projects += 1
        else:
            blocked_projects += 1
        proj_missing = sum(loc.missing_keys for loc in gate.locales)
        total_missing_keys += proj_missing
        project_reports.append(
            {
                "project_id": project.id,
                "slug": project.slug,
                "passed": gate.passed,
                "missing_keys": proj_missing,
                "blocking_issue_count": len(gate.blocking_issues),
            }
        )

    metrics_registry.record_worker_run(
        task="qa_missing_key_gate_sweep",
        status="completed",
        mode=mode,
    )
    return {
        "projects_evaluated": len(projects),
        "passed_projects": passed_projects,
        "blocked_projects": blocked_projects,
        "total_missing_keys": total_missing_keys,
        "projects": project_reports,
    }


async def execute_stale_translation_qa_refresh(
    session: AsyncSession,
    *,
    mode: str = "inline",
) -> dict[str, Any]:
    """Re-run deterministic QA checks across non-missing translations in all projects."""
    projects = list((await session.execute(select(Project))).scalars())
    scanned_translations = 0
    findings_total = 0

    for project in projects:
        source_keys = {
            sk.id: sk
            for sk in (
                await session.execute(
                    select(SourceKey).where(SourceKey.project_id == project.id)
                )
            ).scalars()
        }
        translations = list(
            (
                await session.execute(
                    select(TranslationEntry).where(TranslationEntry.project_id == project.id)
                )
            ).scalars()
        )
        glossary_terms = await load_project_glossary(session, project.id)
        for tr in translations:
            sk = source_keys.get(tr.source_key_id)
            if sk is None or tr.status == "missing":
                continue
            findings = await sync_translation_qa(
                session,
                project=project,
                source_key=sk,
                translation=tr,
                glossary_terms=glossary_terms,
                include_nuance=True,
            )
            scanned_translations += 1
            findings_total += len(findings)

    await session.commit()
    metrics_registry.record_worker_run(
        task="stale_translation_qa_refresh",
        status="completed",
        mode=mode,
    )
    return {
        "projects_scanned": len(projects),
        "scanned_translations": scanned_translations,
        "findings_total": findings_total,
    }


async def _run_worker_coroutine(
    coro_fn: Callable[[AsyncSession, Settings], Any],
    *,
    database_url_override: str | None = None,
) -> Any:
    cfg = get_settings()
    if database_url_override:
        cfg = cfg.model_copy(update={"database_url": database_url_override})
    engine, factory = build_worker_session_factory(cfg)
    try:
        async with factory() as session:
            return await coro_fn(session, cfg)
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


@celery_app.task(name="l10n.audit_chain_integrity_check")
def celery_audit_chain_integrity_task(
    database_url: str | None = None,
) -> dict[str, Any]:
    """Periodic Celery Beat task verifying the SHA-256 audit hash chain."""
    result: dict[str, Any] = asyncio.run(
        _run_worker_coroutine(
            lambda session, _cfg: execute_audit_chain_integrity_check(session, mode="celery"),
            database_url_override=database_url,
        )
    )
    return result


@celery_app.task(name="l10n.qa_missing_key_gate_sweep")
def celery_qa_missing_key_gate_sweep_task(
    database_url: str | None = None,
) -> dict[str, Any]:
    """Periodic Celery Beat task evaluating CI missing-key release gates."""
    result: dict[str, Any] = asyncio.run(
        _run_worker_coroutine(
            lambda session, _cfg: execute_qa_missing_key_gate_sweep(session, mode="celery"),
            database_url_override=database_url,
        )
    )
    return result


@celery_app.task(name="l10n.stale_translation_qa_refresh")
def celery_stale_translation_qa_refresh_task(
    database_url: str | None = None,
) -> dict[str, Any]:
    """Periodic Celery Beat task refreshing deterministic QA findings across projects."""
    result: dict[str, Any] = asyncio.run(
        _run_worker_coroutine(
            lambda session, _cfg: execute_stale_translation_qa_refresh(session, mode="celery"),
            database_url_override=database_url,
        )
    )
    return result


_SCHEDULED_CELERY_TASKS: dict[str, Any] = {
    "audit_chain_integrity_check": celery_audit_chain_integrity_task,
    "qa_missing_key_gate_sweep": celery_qa_missing_key_gate_sweep_task,
    "stale_translation_qa_refresh": celery_stale_translation_qa_refresh_task,
}


async def dispatch_scheduled_worker_task(
    session: AsyncSession,
    task_key: str,
    settings: Settings,
) -> tuple[str, str, dict[str, Any]]:
    """Run a scheduled worker task via Celery when enabled, else inline on the active session."""
    if task_key not in _SCHEDULED_CELERY_TASKS:
        raise KeyError(f"Unknown worker task key: {task_key}")

    if settings.task_execution_mode == "celery":
        try:  # pragma: no cover - requires live Redis broker
            async_res = _SCHEDULED_CELERY_TASKS[task_key].delay()
            metrics_registry.record_worker_run(task=task_key, status="queued", mode="celery")
            return "queued", "celery", {"celery_task_id": str(async_res.id)}
        except Exception as exc:
            logger.warning(
                "celery_scheduled_dispatch_fallback_inline",
                task=task_key,
                error=str(exc),
            )

    if task_key == "audit_chain_integrity_check":
        result = await execute_audit_chain_integrity_check(session, mode="inline")
    elif task_key == "qa_missing_key_gate_sweep":
        result = await execute_qa_missing_key_gate_sweep(session, mode="inline")
    else:
        result = await execute_stale_translation_qa_refresh(session, mode="inline")
    return "completed", "inline", result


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
