from collections.abc import AsyncIterator
from typing import Any

from fastapi import Request
from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

from app.core.config import Settings, get_settings
from app.db.base import Base


def create_async_engine_from_url(
    database_url: str,
    *,
    use_null_pool: bool = False,
    echo: bool = False,
) -> AsyncEngine:
    """Create an async SQLAlchemy engine configured for PostgreSQL or SQLite."""
    kwargs: dict[str, Any] = {"echo": echo, "future": True}
    if use_null_pool:
        kwargs["poolclass"] = NullPool

    if database_url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
    elif not use_null_pool:
        kwargs["pool_pre_ping"] = True
        kwargs["pool_size"] = 10
        kwargs["max_overflow"] = 20
        kwargs["pool_recycle"] = 1800
        kwargs["pool_timeout"] = 30

    engine = create_async_engine(database_url, **kwargs)

    if database_url.startswith("sqlite"):

        @event.listens_for(engine.sync_engine, "connect")
        def _enable_sqlite_fk(dbapi_connection: Any, _connection_record: Any) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    return engine


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """Create an async session factory bound to the supplied engine."""
    return async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )


def build_worker_session_factory(
    settings: Settings | None = None,
) -> tuple[AsyncEngine, async_sessionmaker[AsyncSession]]:
    """Create an isolated NullPool engine and session factory for Celery worker tasks."""
    cfg = settings or get_settings()
    engine = create_async_engine_from_url(cfg.database_url, use_null_pool=True)
    return engine, create_session_factory(engine)


async def init_db(engine: AsyncEngine) -> None:
    """Initialize database schema (and pgvector extension on PostgreSQL)."""
    import app.models  # noqa: F401

    async with engine.begin() as conn:
        if engine.dialect.name == "postgresql":
            await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        await conn.run_sync(Base.metadata.create_all)


def get_app_settings(request: Request) -> Settings:
    """Return request-scoped app settings if attached, falling back to global settings."""
    state_settings = getattr(request.app.state, "settings", None)
    if isinstance(state_settings, Settings):
        return state_settings
    return get_settings()


async def get_db(request: Request) -> AsyncIterator[AsyncSession]:
    """FastAPI dependency yielding an async SQLAlchemy session."""
    factory: async_sessionmaker[AsyncSession] | None = getattr(
        request.app.state, "session_factory", None
    )
    if factory is None:
        cfg = get_app_settings(request)
        engine = create_async_engine_from_url(cfg.database_url)
        await init_db(engine)
        factory = create_session_factory(engine)
        request.app.state.engine = engine
        request.app.state.session_factory = factory
    async with factory() as session:
        yield session
