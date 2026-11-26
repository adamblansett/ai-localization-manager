from collections.abc import AsyncIterator, Callable, Coroutine
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.api.deps import DEMO_ACCOUNT_PASSWORD
from app.core.config import Settings
from app.main import create_app


@pytest.fixture
async def api_app(tmp_path: Path) -> AsyncIterator[FastAPI]:
    db_file = tmp_path / "test_localization.db"
    settings = Settings(
        app_env="test",
        database_url=f"sqlite+aiosqlite:///{db_file.as_posix()}",
        auto_seed_demo=False,
        auth_auto_seed_demo_users=True,
        rate_limit_enabled=False,
        llm_default_provider="mock",
    )
    application = create_app(settings)
    async with application.router.lifespan_context(application):
        yield application


@pytest.fixture
async def anon_client(api_app: FastAPI) -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=api_app)
    async with AsyncClient(transport=transport, base_url="http://test") as async_client:
        yield async_client


@pytest.fixture
async def client(api_app: FastAPI) -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=api_app)
    async with AsyncClient(transport=transport, base_url="http://test") as async_client:
        login_resp = await async_client.post(
            "/api/v1/auth/login",
            json={"email": "admin@l10n.local", "password": DEMO_ACCOUNT_PASSWORD},
        )
        assert login_resp.status_code == 200
        token = login_resp.json()["access_token"]
        async_client.headers["Authorization"] = f"Bearer {token}"
        yield async_client


@pytest.fixture
def auth_headers_for(
    anon_client: AsyncClient,
) -> Callable[[str, str], Coroutine[Any, Any, dict[str, str]]]:
    async def _get_headers(
        email: str, password: str = DEMO_ACCOUNT_PASSWORD
    ) -> dict[str, str]:
        resp = await anon_client.post(
            "/api/v1/auth/login",
            json={"email": email, "password": password},
        )
        assert resp.status_code == 200, resp.text
        return {"Authorization": f"Bearer {resp.json()['access_token']}"}

    return _get_headers
