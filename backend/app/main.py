from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import func, select

from app import APP_VERSION
from app.api.deps import seed_demo_users
from app.api.v1.metrics import root_metrics_router
from app.api.v1.router import api_v1_router
from app.core.config import Settings, get_settings, validate_production_security
from app.core.middleware import SecurityHeadersMiddleware
from app.core.telemetry import configure_telemetry
from app.db.session import create_async_engine_from_url, create_session_factory, init_db
from app.models.localization import Project
from app.review.service import seed_demo_project


def create_app(settings_override: Settings | None = None) -> FastAPI:
    """Construct and configure the FastAPI application."""
    cfg = settings_override or get_settings()
    validate_production_security(cfg)

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        engine = create_async_engine_from_url(cfg.database_url)
        session_factory = create_session_factory(engine)
        application.state.settings = cfg
        application.state.engine = engine
        application.state.session_factory = session_factory

        await init_db(engine)
        async with session_factory() as session:
            if cfg.auth_auto_seed_demo_users and cfg.app_env.strip().lower() != "production":
                await seed_demo_users(session)
            if cfg.auto_seed_demo and cfg.app_env.strip().lower() in {"development", "test"}:
                count = (
                    await session.execute(select(func.count()).select_from(Project))
                ).scalar_one()
                if count == 0:
                    await seed_demo_project(session)

        try:
            yield
        finally:
            await engine.dispose()

    application = FastAPI(
        title=cfg.app_name,
        version=APP_VERSION,
        description=(
            "Open-source, self-hosted AI localization and translation management platform "
            "for multi-locale asset sync, translation memory QA, and cultural nuance "
            "alignment."
        ),
        lifespan=lifespan,
    )
    application.state.settings = cfg

    application.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    application.add_middleware(SecurityHeadersMiddleware, settings=cfg)
    application.include_router(root_metrics_router)
    application.include_router(api_v1_router, prefix=cfg.api_v1_prefix)
    configure_telemetry(application, cfg)
    return application


app = create_app()
