from collections.abc import Callable, Coroutine
from typing import Any

from fastapi import Depends, HTTPException, Query, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.security import TokenError, decode_access_token, hash_password
from app.db.session import get_app_settings, get_db
from app.models.localization import User

DEMO_ACCOUNT_PASSWORD = "ChangeMe123!"

DEMO_USER_SPECS: list[tuple[str, str, str]] = [
    ("admin@l10n.local", "Alex Morgan", "admin"),
    ("engineer@l10n.local", "Jordan Lee", "localization_engineer"),
    ("linguist@l10n.local", "Elena Vance", "linguist"),
    ("viewer@l10n.local", "Sam Patel", "viewer"),
]


async def seed_demo_users(session: AsyncSession) -> None:
    """Idempotently seed non-production demo RBAC accounts."""
    existing_emails = set(
        (await session.execute(select(User.email))).scalars().all()
    )
    created = False
    for email, full_name, role in DEMO_USER_SPECS:
        if email in existing_emails:
            continue
        session.add(
            User(
                email=email,
                full_name=full_name,
                role=role,
                password_hash=hash_password(DEMO_ACCOUNT_PASSWORD),
                is_active=True,
            )
        )
        created = True
    if created:
        await session.commit()


def _extract_bearer_token(request: Request, query_token: str | None) -> str:
    auth_header = request.headers.get("authorization", "")
    if auth_header.lower().startswith("bearer "):
        token = auth_header[7:].strip()
        if token:
            return token
    if query_token and query_token.strip():
        return query_token.strip()
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Authentication required. Provide a Bearer token.",
        headers={"WWW-Authenticate": "Bearer"},
    )


async def get_current_user(
    request: Request,
    token: str | None = Query(default=None),
    session: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> User:
    """Resolve and validate the authenticated user from a Bearer JWT."""
    raw_token = _extract_bearer_token(request, token)
    try:
        claims = decode_access_token(raw_token, settings)
    except TokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    user = (
        await session.execute(select(User).where(User.id == claims.sub))
    ).scalar_one_or_none()
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account is inactive or missing.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


def require_roles(
    *allowed_roles: str,
) -> Callable[[User], Coroutine[Any, Any, User]]:
    """Build a FastAPI dependency enforcing role membership on an endpoint."""

    async def _dependency(current_user: User = Depends(get_current_user)) -> User:
        if current_user.role not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    f"Role '{current_user.role}' is not authorized for this operation. "
                    f"Required: {', '.join(allowed_roles)}."
                ),
            )
        return current_user

    return _dependency
