import asyncio
import json
import sqlite3
from collections.abc import Callable, Coroutine
from pathlib import Path
from typing import Any

import pytest
from alembic.config import Config
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from alembic import command
from app import APP_VERSION
from app.core.config import Settings
from app.core.metrics import metrics_registry
from app.core.rate_limit import is_rate_limit_exempt
from app.db.session import build_worker_session_factory
from app.main import create_app
from app.models.localization import AUDIT_GENESIS_HASH, AuditEvent
from app.review.service import seed_demo_project
from app.workers.celery_app import WORKER_SCHEDULES, celery_app
from app.workers.tasks import (
    celery_audit_chain_integrity_task,
    celery_qa_missing_key_gate_sweep_task,
    celery_stale_translation_qa_refresh_task,
)


@pytest.mark.asyncio
async def test_root_metrics_rate_limit_exempt_and_qa_missing_key_gate_counts(
    tmp_path: Path,
) -> None:
    metrics_registry.reset()
    db_file = tmp_path / "metrics_rl.db"
    settings = Settings(
        app_env="test",
        database_url=f"sqlite+aiosqlite:///{db_file.as_posix()}",
        auto_seed_demo=True,
        auth_auto_seed_demo_users=True,
        rate_limit_enabled=True,
        rate_limit_auth_per_minute=2,
        rate_limit_llm_per_minute=2,
    )
    app_rl = create_app(settings)
    assert app_rl.version == APP_VERSION == "1.1.0"
    assert is_rate_limit_exempt("/metrics") is True
    assert is_rate_limit_exempt("/api/v1/metrics") is True

    async with app_rl.router.lifespan_context(app_rl):
        transport = ASGITransport(app=app_rl)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # Repeated scrapes to root /metrics never get rate-limited
            for _ in range(10):
                scrape = await client.get("/metrics")
                assert scrape.status_code == 200
                assert "text/plain" in scrape.headers["content-type"]

            # Login as admin and trigger CI missing-key gate on seeded project
            login = await client.post(
                "/api/v1/auth/login",
                json={"email": "admin@l10n.local", "password": "ChangeMe123!"},
            )
            assert login.status_code == 200
            headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

            projects = (await client.get("/api/v1/projects", headers=headers)).json()
            assert len(projects) == 1
            pid = projects[0]["id"]

            gate = await client.post(
                f"/api/v1/projects/{pid}/review/ci-gate",
                headers=headers,
                json={
                    "fail_on_missing": True,
                    "fail_on_stale": True,
                    "fail_on_qa_errors": True,
                },
            )
            assert gate.status_code == 200
            assert gate.json()["passed"] is False

            # Scrape root /metrics and verify all v1.1.0 telemetry series
            prom_resp = await client.get("/metrics")
            assert prom_resp.status_code == 200
            body = prom_resp.text
            assert "ai_l10n_audit_chain_healthy 1" in body
            assert "ai_l10n_audit_chain_events_total " in body
            assert 'ai_l10n_qa_missing_key_gate_runs_total{verdict="blocked"} 1' in body
            assert "ai_l10n_qa_missing_key_gate_missing_keys " in body
            assert "ai_l10n_qa_missing_key_gate_missing_keys_total " in body

            summary = (await client.get("/api/v1/metrics/summary")).json()
            assert summary["audit_chain_healthy"] is True
            assert summary["audit_chain_events_total"] >= 2
            assert summary["qa_missing_key_gate_blocked_total"] >= 1
            assert summary["qa_missing_key_gate_missing_keys"] > 0


@pytest.mark.asyncio
async def test_audit_chain_tamper_detection_flips_prometheus_health_gauge(
    api_app: FastAPI,
    client: AsyncClient,
) -> None:
    metrics_registry.reset()
    proj = (
        await client.post(
            "/api/v1/projects",
            json={"name": "Audit Integrity Project", "target_locales": ["es-MX"]},
        )
    ).json()
    pid = proj["id"]

    await client.post(
        f"/api/v1/projects/{pid}/catalogs/import",
        json={
            "format": "json",
            "is_source": True,
            "content": json.dumps({"cta.submit": "Submit"}),
        },
    )

    audit_events = (await client.get(f"/api/v1/projects/{pid}/review/audit")).json()
    assert len(audit_events) >= 2
    # Newest-first order; verify chain linkage
    chronological = sorted(audit_events, key=lambda item: item["chain_index"])
    assert chronological[0]["chain_index"] == 1
    assert chronological[0]["previous_hash"] == AUDIT_GENESIS_HASH
    assert len(chronological[0]["entry_hash"]) == 64
    assert chronological[1]["previous_hash"] == chronological[0]["entry_hash"]

    verify_ok = (await client.get(f"/api/v1/projects/{pid}/review/audit/verify")).json()
    assert verify_ok["valid"] is True
    assert verify_ok["verified_events"] == verify_ok["total_events"]

    healthy_prom = await client.get("/metrics")
    assert healthy_prom.status_code == 200
    assert "ai_l10n_audit_chain_healthy 1" in healthy_prom.text

    # Tamper directly with the persisted audit row to simulate database tampering
    session_factory = api_app.state.session_factory
    async with session_factory() as session:
        first_event = (
            await session.execute(
                select(AuditEvent).order_by(AuditEvent.chain_index.asc()).limit(1)
            )
        ).scalar_one()
        first_event.actor = "tampered@evil.local"
        await session.commit()

    verify_broken = (await client.get(f"/api/v1/projects/{pid}/review/audit/verify")).json()
    assert verify_broken["valid"] is False
    assert verify_broken["broken_at_index"] == 1
    assert "tampered" in (verify_broken["reason"] or "").lower()

    broken_prom = await client.get("/metrics")
    assert broken_prom.status_code == 200
    assert "ai_l10n_audit_chain_healthy 0" in broken_prom.text

    broken_summary = (await client.get("/api/v1/metrics/summary")).json()
    assert broken_summary["audit_chain_healthy"] is False


@pytest.mark.asyncio
async def test_worker_schedules_and_manual_run_api_with_rbac(
    anon_client: AsyncClient,
    auth_headers_for: Callable[[str], Coroutine[Any, Any, dict[str, str]]],
) -> None:
    metrics_registry.reset()
    admin_headers = await auth_headers_for("admin@l10n.local")
    viewer_headers = await auth_headers_for("viewer@l10n.local")

    # Seed demo project so sweeps inspect real data
    seed_resp = await anon_client.post("/api/v1/projects/seed-demo", headers=admin_headers)
    assert seed_resp.status_code == 201

    # Unauthenticated access rejected
    assert (await anon_client.get("/api/v1/workers/schedules")).status_code == 401

    # Authenticated viewer can read schedules
    sched_resp = await anon_client.get("/api/v1/workers/schedules", headers=viewer_headers)
    assert sched_resp.status_code == 200
    sched_data = sched_resp.json()
    assert sched_data["execution_mode"] == "inline"
    assert sched_data["beat_schedule_count"] == len(WORKER_SCHEDULES)
    returned_keys = {item["task_key"] for item in sched_data["schedules"]}
    assert returned_keys == {
        "audit_chain_integrity_check",
        "qa_missing_key_gate_sweep",
        "stale_translation_qa_refresh",
    }

    # Viewer cannot manually trigger operational worker tasks
    viewer_run = await anon_client.post(
        "/api/v1/workers/tasks/audit_chain_integrity_check/run",
        headers=viewer_headers,
    )
    assert viewer_run.status_code == 403

    # Unknown task returns 404
    missing_run = await anon_client.post(
        "/api/v1/workers/tasks/does_not_exist/run",
        headers=admin_headers,
    )
    assert missing_run.status_code == 404

    # Admin triggers each scheduled worker task inline
    audit_run = await anon_client.post(
        "/api/v1/workers/tasks/audit_chain_integrity_check/run",
        headers=admin_headers,
    )
    assert audit_run.status_code == 200
    assert audit_run.json()["status"] == "completed"
    assert audit_run.json()["execution_mode"] == "inline"
    assert audit_run.json()["result"]["valid"] is True

    gate_run = await anon_client.post(
        "/api/v1/workers/tasks/qa_missing_key_gate_sweep/run",
        headers=admin_headers,
    )
    assert gate_run.status_code == 200
    assert gate_run.json()["result"]["projects_evaluated"] == 1
    assert gate_run.json()["result"]["blocked_projects"] == 1
    assert gate_run.json()["result"]["total_missing_keys"] > 0

    qa_run = await anon_client.post(
        "/api/v1/workers/tasks/stale_translation_qa_refresh/run",
        headers=admin_headers,
    )
    assert qa_run.status_code == 200
    assert qa_run.json()["result"]["projects_scanned"] == 1
    assert qa_run.json()["result"]["scanned_translations"] > 0

    # Verify worker run counters appear in root /metrics
    prom_text = (await anon_client.get("/metrics")).text
    assert (
        'ai_l10n_worker_runs_total{task="audit_chain_integrity_check",'
        'status="completed",mode="inline"} 1' in prom_text
    )
    assert (
        'ai_l10n_worker_runs_total{task="qa_missing_key_gate_sweep",'
        'status="completed",mode="inline"} 1' in prom_text
    )
    assert (
        'ai_l10n_worker_runs_total{task="stale_translation_qa_refresh",'
        'status="completed",mode="inline"} 1' in prom_text
    )


def test_celery_worker_offline_eager_execution_and_beat_schedule(tmp_path: Path) -> None:
    metrics_registry.reset()

    # Verify Celery Beat schedule wiring matches registry
    beat_schedule = celery_app.conf.beat_schedule
    assert set(beat_schedule.keys()) == set(WORKER_SCHEDULES.keys())
    for key, spec in WORKER_SCHEDULES.items():
        assert beat_schedule[key]["task"] == spec.celery_task_name
        assert beat_schedule[key]["schedule"] == spec.interval_seconds

    # Prepare an isolated Alembic-migrated SQLite DB
    db_file = tmp_path / "celery_offline.db"
    db_url = f"sqlite+aiosqlite:///{db_file.as_posix()}"
    backend_root = Path(__file__).resolve().parents[1]
    cfg = Config(str(backend_root / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_root / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")

    # Verify 0002_audit_hash_chain columns exist in migrated SQLite table
    with sqlite3.connect(db_file) as conn:
        cols = {
            row[1] for row in conn.execute("PRAGMA table_info(audit_events)").fetchall()
        }
    assert {"chain_index", "previous_hash", "entry_hash"} <= cols

    # Seed demo project into the migrated database
    async def _seed() -> None:
        settings = Settings(app_env="test", database_url=db_url)
        engine, factory = build_worker_session_factory(settings)
        try:
            async with factory() as session:
                await seed_demo_project(session)
        finally:
            await engine.dispose()

    asyncio.run(_seed())

    # Execute Celery tasks offline via .apply() (no live Redis broker required)
    audit_res = celery_audit_chain_integrity_task.apply(kwargs={"database_url": db_url}).get()
    assert audit_res["valid"] is True
    assert audit_res["total_events"] >= 2

    gate_res = celery_qa_missing_key_gate_sweep_task.apply(kwargs={"database_url": db_url}).get()
    assert gate_res["projects_evaluated"] == 1
    assert gate_res["total_missing_keys"] > 0

    refresh_res = celery_stale_translation_qa_refresh_task.apply(
        kwargs={"database_url": db_url}
    ).get()
    assert refresh_res["projects_scanned"] == 1
    assert refresh_res["scanned_translations"] > 0

    rendered = metrics_registry.render_prometheus()
    assert (
        'ai_l10n_worker_runs_total{task="audit_chain_integrity_check",'
        'status="completed",mode="celery"} 1' in rendered
    )
    assert (
        'ai_l10n_worker_runs_total{task="qa_missing_key_gate_sweep",'
        'status="completed",mode="celery"} 1' in rendered
    )
    assert (
        'ai_l10n_worker_runs_total{task="stale_translation_qa_refresh",'
        'status="completed",mode="celery"} 1' in rendered
    )
