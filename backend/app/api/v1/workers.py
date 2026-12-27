import time
from typing import Literal, cast

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, require_roles
from app.core.config import Settings
from app.core.security import ADMIN_ROLES
from app.db.session import get_app_settings, get_db
from app.models.localization import User
from app.schemas.localization import (
    WorkerScheduleRead,
    WorkerSchedulesResponse,
    WorkerTaskRunResponse,
)
from app.workers.celery_app import WORKER_SCHEDULES, celery_app
from app.workers.tasks import dispatch_scheduled_worker_task

router = APIRouter(prefix="/workers", tags=["workers"])


@router.get("/schedules", response_model=WorkerSchedulesResponse)
async def list_worker_schedules(
    _: User = Depends(get_current_user),
    settings: Settings = Depends(get_app_settings),
) -> WorkerSchedulesResponse:
    """List registered Celery Beat periodic schedules and worker execution configuration."""
    schedules = [
        WorkerScheduleRead(
            task_key=spec.task_key,
            celery_task_name=spec.celery_task_name,
            description=spec.description,
            interval_seconds=spec.interval_seconds,
            schedule_label=spec.schedule_label,
            enabled=spec.enabled,
        )
        for spec in WORKER_SCHEDULES.values()
    ]
    beat_schedule = celery_app.conf.beat_schedule or {}
    return WorkerSchedulesResponse(
        execution_mode=settings.task_execution_mode,
        broker_configured=bool(settings.celery_broker_url.strip()),
        beat_schedule_count=len(beat_schedule),
        schedules=schedules,
    )


@router.post("/tasks/{task_key}/run", response_model=WorkerTaskRunResponse)
async def run_worker_task(
    task_key: str,
    _: User = Depends(require_roles(*ADMIN_ROLES)),
    session: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> WorkerTaskRunResponse:
    """Trigger a registered Celery Beat maintenance/telemetry task on demand."""
    spec = WORKER_SCHEDULES.get(task_key)
    if spec is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=(
                f"Unknown worker task '{task_key}'. "
                f"Available tasks: {', '.join(sorted(WORKER_SCHEDULES))}."
            ),
        )

    started = time.perf_counter()
    run_status, execution_mode, result = await dispatch_scheduled_worker_task(
        session,
        task_key,
        settings,
    )
    elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)

    return WorkerTaskRunResponse(
        task_key=spec.task_key,
        celery_task_name=spec.celery_task_name,
        status=cast(Literal["completed", "queued", "failed"], run_status),
        execution_mode=cast(Literal["inline", "celery"], execution_mode),
        duration_ms=elapsed_ms,
        result=result,
    )
