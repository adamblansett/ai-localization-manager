import json
from collections.abc import AsyncIterator

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, require_roles
from app.api.v1.helpers import get_project_or_404
from app.core.config import Settings
from app.core.rate_limit import rate_limit_llm
from app.core.security import EDITOR_ROLES
from app.db.session import get_app_settings, get_db
from app.models.localization import BackgroundJob, User
from app.schemas.localization import BackgroundJobRead, BatchJobRequest, QaJobRequest
from app.workers.events import job_event_bus
from app.workers.tasks import dispatch_batch_translate_job, dispatch_qa_scan_job

router = APIRouter(prefix="/projects/{project_id}/jobs", tags=["jobs"])


def _to_job_read(job: BackgroundJob) -> BackgroundJobRead:
    return BackgroundJobRead(
        id=job.id,
        project_id=job.project_id,
        job_type=job.job_type,
        status=job.status,
        locale=job.locale,
        total_items=job.total_items,
        processed_items=job.processed_items,
        result=dict(job.result_json or {}),
        error_message=job.error_message,
        created_by=job.created_by,
        created_at=job.created_at,
        updated_at=job.updated_at,
    )


@router.get("", response_model=list[BackgroundJobRead])
async def list_jobs(
    project_id: str,
    _: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> list[BackgroundJobRead]:
    """List recent background localization jobs for a project."""
    project = await get_project_or_404(session, project_id)
    rows = (
        await session.execute(
            select(BackgroundJob)
            .where(BackgroundJob.project_id == project.id)
            .order_by(BackgroundJob.created_at.desc())
            .limit(30)
        )
    ).scalars()
    return [_to_job_read(j) for j in rows]


@router.get("/events")
async def stream_job_events(
    project_id: str,
    once: bool = Query(default=False),
    _: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> StreamingResponse:
    """Server-Sent Events stream emitting background job progress updates."""
    project = await get_project_or_404(session, project_id)
    recent = list(
        (
            await session.execute(
                select(BackgroundJob)
                .where(BackgroundJob.project_id == project.id)
                .order_by(BackgroundJob.created_at.desc())
                .limit(10)
            )
        ).scalars()
    )

    async def event_generator() -> AsyncIterator[str]:
        snapshot = [
            {
                "job_id": j.id,
                "job_type": j.job_type,
                "status": j.status,
                "locale": j.locale,
                "processed_items": j.processed_items,
                "total_items": j.total_items,
            }
            for j in recent
        ]
        yield f"event: snapshot\ndata: {json.dumps(snapshot)}\n\n"
        if once:
            return
        async for evt in job_event_bus.subscribe(project.id):  # pragma: no cover
            yield f"event: job_update\ndata: {json.dumps(evt)}\n\n"

    return StreamingResponse(event_generator(), media_type="text/event-stream")


@router.get("/{job_id}", response_model=BackgroundJobRead)
async def get_job(
    project_id: str,
    job_id: str,
    _: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> BackgroundJobRead:
    """Fetch status and results of a single background job."""
    project = await get_project_or_404(session, project_id)
    job = (
        await session.execute(
            select(BackgroundJob).where(
                BackgroundJob.id == job_id,
                BackgroundJob.project_id == project.id,
            )
        )
    ).scalar_one_or_none()
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Background job not found."
        )
    return _to_job_read(job)


@router.post(
    "/batch-translate",
    response_model=BackgroundJobRead,
    status_code=status.HTTP_202_ACCEPTED,
)
async def enqueue_batch_translate(
    project_id: str,
    payload: BatchJobRequest,
    _: None = Depends(rate_limit_llm),
    current_user: User = Depends(require_roles(*EDITOR_ROLES)),
    session: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> BackgroundJobRead:
    """Enqueue an asynchronous (or inline) batch AI translation job."""
    project = await get_project_or_404(session, project_id)
    job = BackgroundJob(
        project_id=project.id,
        job_type="batch_translate",
        status="queued",
        locale=payload.locale,
        created_by=current_user.email,
    )
    session.add(job)
    await session.commit()
    await session.refresh(job)

    completed_or_queued = await dispatch_batch_translate_job(
        session,
        job,
        settings,
        include_stale=payload.include_stale,
        limit=payload.limit,
    )
    return _to_job_read(completed_or_queued)


@router.post(
    "/qa-scan",
    response_model=BackgroundJobRead,
    status_code=status.HTTP_202_ACCEPTED,
)
async def enqueue_qa_scan(
    project_id: str,
    payload: QaJobRequest,
    current_user: User = Depends(require_roles(*EDITOR_ROLES)),
    session: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> BackgroundJobRead:
    """Enqueue an asynchronous (or inline) full QA & nuance scan job."""
    project = await get_project_or_404(session, project_id)
    job = BackgroundJob(
        project_id=project.id,
        job_type="qa_scan",
        status="queued",
        locale=payload.locale,
        created_by=current_user.email,
    )
    session.add(job)
    await session.commit()
    await session.refresh(job)

    completed_or_queued = await dispatch_qa_scan_job(
        session,
        job,
        settings,
        include_nuance=payload.include_nuance,
    )
    return _to_job_read(completed_or_queued)
