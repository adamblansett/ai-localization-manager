from dataclasses import dataclass

from celery import Celery

from app.core.config import get_settings


@dataclass(frozen=True)
class WorkerScheduleDefinition:
    """Declarative metadata for a Celery Beat periodic task."""

    task_key: str
    celery_task_name: str
    description: str
    interval_seconds: float
    schedule_label: str
    enabled: bool = True


WORKER_SCHEDULES: dict[str, WorkerScheduleDefinition] = {
    "audit_chain_integrity_check": WorkerScheduleDefinition(
        task_key="audit_chain_integrity_check",
        celery_task_name="l10n.audit_chain_integrity_check",
        description=(
            "Verify SHA-256 audit hash-chain integrity across all audit events and refresh "
            "the live Prometheus audit health gauge."
        ),
        interval_seconds=300.0,
        schedule_label="every 5 minutes",
    ),
    "qa_missing_key_gate_sweep": WorkerScheduleDefinition(
        task_key="qa_missing_key_gate_sweep",
        celery_task_name="l10n.qa_missing_key_gate_sweep",
        description=(
            "Evaluate CI missing-key release gates across all projects and update "
            "Prometheus QA missing-key gate metrics."
        ),
        interval_seconds=900.0,
        schedule_label="every 15 minutes",
    ),
    "stale_translation_qa_refresh": WorkerScheduleDefinition(
        task_key="stale_translation_qa_refresh",
        celery_task_name="l10n.stale_translation_qa_refresh",
        description=(
            "Refresh deterministic QA and cultural nuance findings across non-missing "
            "translations for all projects."
        ),
        interval_seconds=1800.0,
        schedule_label="every 30 minutes",
    ),
}

settings = get_settings()

celery_app = Celery(
    "ai_localization_manager",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend,
    include=["app.workers.tasks"],
)

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    task_track_started=True,
    beat_schedule={
        key: {
            "task": spec.celery_task_name,
            "schedule": spec.interval_seconds,
        }
        for key, spec in WORKER_SCHEDULES.items()
        if spec.enabled
    },
)
