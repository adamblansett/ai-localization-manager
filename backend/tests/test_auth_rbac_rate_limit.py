from collections.abc import Callable, Coroutine
from pathlib import Path
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import Settings
from app.main import create_app


@pytest.mark.asyncio
async def test_unauthenticated_projects_rejected_and_demo_login_works(
    anon_client: AsyncClient,
    auth_headers_for: Callable[[str], Coroutine[Any, Any, dict[str, str]]],
) -> None:
    unauth = await anon_client.get("/api/v1/projects")
    assert unauth.status_code == 401

    demo_list = await anon_client.get("/api/v1/auth/demo-accounts")
    assert demo_list.status_code == 200
    roles = {item["role"] for item in demo_list.json()}
    assert {"admin", "localization_engineer", "linguist", "viewer"} <= roles

    headers = await auth_headers_for("linguist@l10n.local")
    me_resp = await anon_client.get("/api/v1/auth/me", headers=headers)
    assert me_resp.status_code == 200
    assert me_resp.json()["role"] == "linguist"


@pytest.mark.asyncio
async def test_register_and_rbac_enforcement_across_roles(
    anon_client: AsyncClient,
    auth_headers_for: Callable[[str], Coroutine[Any, Any, dict[str, str]]],
) -> None:
    reg = await anon_client.post(
        "/api/v1/auth/register",
        json={
            "email": "custom.viewer@acme.io",
            "full_name": "Custom Viewer",
            "password": "StrongPassword123!",
            "role": "viewer",
        },
    )
    assert reg.status_code == 201
    viewer_headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    admin_headers = await auth_headers_for("admin@l10n.local")
    eng_headers = await auth_headers_for("engineer@l10n.local")
    ling_headers = await auth_headers_for("linguist@l10n.local")

    # Viewer cannot create projects
    viewer_create = await anon_client.post(
        "/api/v1/projects",
        headers=viewer_headers,
        json={"name": "Blocked Project", "target_locales": ["es-MX"]},
    )
    assert viewer_create.status_code == 403

    # Admin creates project & imports source key
    proj = (
        await anon_client.post(
            "/api/v1/projects",
            headers=admin_headers,
            json={"name": "RBAC Project", "target_locales": ["es-MX"]},
        )
    ).json()
    pid = proj["id"]

    await anon_client.post(
        f"/api/v1/projects/{pid}/catalogs/import",
        headers=eng_headers,
        json={"format": "json", "is_source": True, "content": '{"cta": "Save"}'},
    )
    entries = (
        await anon_client.get(
            f"/api/v1/projects/{pid}/catalogs/entries",
            headers=viewer_headers,
            params={"locale": "es-MX"},
        )
    ).json()
    sk_id = entries[0]["source_key_id"]

    # Viewer cannot edit translations
    viewer_edit = await anon_client.put(
        f"/api/v1/projects/{pid}/catalogs/entries/{sk_id}/translations/es-MX",
        headers=viewer_headers,
        json={"translated_text": "Guardar", "status": "in_review"},
    )
    assert viewer_edit.status_code == 403

    # Engineer can edit translations but cannot sign off/approve (approvers = admin, linguist)
    eng_edit = await anon_client.put(
        f"/api/v1/projects/{pid}/catalogs/entries/{sk_id}/translations/es-MX",
        headers=eng_headers,
        json={"translated_text": "Guardar", "status": "in_review"},
    )
    assert eng_edit.status_code == 200
    tr_id = eng_edit.json()["translation"]["id"]

    eng_approve = await anon_client.post(
        f"/api/v1/projects/{pid}/review/translations/{tr_id}/decision",
        headers=eng_headers,
        json={"decision": "approved", "reviewer": "Spoofed", "comment": "Ship"},
    )
    assert eng_approve.status_code == 403

    # Linguist approves -> actor in audit trail reflects authenticated linguist email
    ling_approve = await anon_client.post(
        f"/api/v1/projects/{pid}/review/translations/{tr_id}/decision",
        headers=ling_headers,
        json={"decision": "approved", "reviewer": "Ignored", "comment": "Approved"},
    )
    assert ling_approve.status_code == 200
    audit = (
        await anon_client.get(f"/api/v1/projects/{pid}/review/audit", headers=viewer_headers)
    ).json()
    assert audit[0]["actor"] == "linguist@l10n.local"


@pytest.mark.asyncio
async def test_auth_rate_limiting_and_metrics_endpoints(tmp_path: Path) -> None:
    db_file = tmp_path / "ratelimit.db"
    settings = Settings(
        app_env="test",
        database_url=f"sqlite+aiosqlite:///{db_file.as_posix()}",
        auto_seed_demo=False,
        auth_auto_seed_demo_users=True,
        rate_limit_enabled=True,
        rate_limit_auth_per_minute=2,
    )
    app_rl = create_app(settings)
    async with app_rl.router.lifespan_context(app_rl):
        transport = ASGITransport(app=app_rl)
        async with AsyncClient(transport=transport, base_url="http://test") as c:
            for _ in range(2):
                resp = await c.post(
                    "/api/v1/auth/login",
                    json={"email": "admin@l10n.local", "password": "wrong"},
                )
                assert resp.status_code == 401
            blocked = await c.post(
                "/api/v1/auth/login",
                json={"email": "admin@l10n.local", "password": "wrong"},
            )
            assert blocked.status_code == 429
            assert "Retry-After" in blocked.headers

            prom = await c.get("/api/v1/metrics")
            assert prom.status_code == 200
            assert "ai_l10n_http_requests_total" in prom.text

            summary = await c.get("/api/v1/metrics/summary")
            assert summary.status_code == 200
            assert summary.json()["http_requests_total"] >= 4


def test_production_rejects_demo_user_seeding() -> None:
    insecure = Settings(
        app_env="production",
        auth_secret_key="a-very-secure-production-secret-key-at-least-32-bytes",
        cors_origins="https://l10n.example.com",
        auth_auto_seed_demo_users=True,
    )
    with pytest.raises(RuntimeError, match="AUTH_AUTO_SEED_DEMO_USERS"):
        create_app(insecure)
