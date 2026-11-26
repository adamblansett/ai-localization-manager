from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DEMO_ACCOUNT_PASSWORD, DEMO_USER_SPECS, get_current_user, require_roles
from app.core.config import Settings
from app.core.rate_limit import rate_limit_auth
from app.core.security import (
    ADMIN_ROLES,
    ALLOWED_ROLES,
    create_access_token,
    hash_password,
    verify_password,
)
from app.db.session import get_app_settings, get_db
from app.models.localization import User
from app.schemas.localization import (
    DemoAccountInfo,
    LoginRequest,
    RegisterRequest,
    TokenResponse,
    UserRead,
)

router = APIRouter(prefix="/auth", tags=["auth"])


def _to_user_read(user: User) -> UserRead:
    return UserRead(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=user.role,
        is_active=user.is_active,
        created_at=user.created_at,
    )


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
async def register(
    payload: RegisterRequest,
    _: None = Depends(rate_limit_auth),
    session: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> TokenResponse:
    """Register a new platform user and issue an HS256 JWT."""
    normalized_email = payload.email.strip().lower()
    existing = (
        await session.execute(select(User).where(User.email == normalized_email))
    ).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        )

    user_count = (await session.execute(select(func.count()).select_from(User))).scalar_one()
    if user_count == 0:
        resolved_role = "admin"
    elif settings.app_env.strip().lower() != "production" and payload.role in ALLOWED_ROLES:
        resolved_role = payload.role
    else:
        resolved_role = "viewer"

    user = User(
        email=normalized_email,
        full_name=payload.full_name.strip(),
        role=resolved_role,
        password_hash=hash_password(payload.password),
        is_active=True,
    )
    session.add(user)
    await session.commit()
    await session.refresh(user)

    token = create_access_token(
        user_id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=user.role,
        settings=settings,
    )
    return TokenResponse(access_token=token, user=_to_user_read(user))


@router.post("/login", response_model=TokenResponse)
async def login(
    payload: LoginRequest,
    _: None = Depends(rate_limit_auth),
    session: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> TokenResponse:
    """Authenticate an existing user with email and password."""
    normalized_email = payload.email.strip().lower()
    user = (
        await session.execute(select(User).where(User.email == normalized_email))
    ).scalar_one_or_none()
    if (
        user is None
        or not user.is_active
        or not verify_password(payload.password, user.password_hash)
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )

    token = create_access_token(
        user_id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=user.role,
        settings=settings,
    )
    return TokenResponse(access_token=token, user=_to_user_read(user))


@router.get("/me", response_model=UserRead)
async def me(current_user: User = Depends(get_current_user)) -> UserRead:
    """Return the authenticated user's profile."""
    return _to_user_read(current_user)


@router.get("/users", response_model=list[UserRead])
async def list_users(
    _: User = Depends(require_roles(*ADMIN_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> list[UserRead]:
    """List registered platform users (admin / localization_engineer only)."""
    rows = (await session.execute(select(User).order_by(User.created_at.asc()))).scalars()
    return [_to_user_read(u) for u in rows]


@router.get("/demo-accounts", response_model=list[DemoAccountInfo])
async def demo_accounts(
    settings: Settings = Depends(get_app_settings),
) -> list[DemoAccountInfo]:
    """Expose non-production demo quick-login metadata when demo seeding is enabled."""
    if (
        not settings.auth_auto_seed_demo_users
        or settings.app_env.strip().lower() == "production"
    ):
        return []
    return [
        DemoAccountInfo(
            email=email,
            full_name=full_name,
            role=role,
            default_password=DEMO_ACCOUNT_PASSWORD,
        )
        for email, full_name, role in DEMO_USER_SPECS
    ]
