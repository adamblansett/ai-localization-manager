import re

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, require_roles
from app.api.v1.helpers import get_project_or_404, to_project_read
from app.core.security import ADMIN_ROLES
from app.db.session import get_db
from app.models.localization import Project, User
from app.review.service import record_audit_event, seed_demo_project
from app.schemas.localization import ProjectCreate, ProjectRead

router = APIRouter(prefix="/projects", tags=["projects"])


def _slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return slug or "localization-project"


@router.get("", response_model=list[ProjectRead])
async def list_projects(
    _: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> list[ProjectRead]:
    """List all localization projects ordered by creation time."""
    rows = (
        await session.execute(select(Project).order_by(Project.created_at.asc()))
    ).scalars()
    return [to_project_read(p) for p in rows]


@router.post("", response_model=ProjectRead, status_code=status.HTTP_201_CREATED)
async def create_project(
    payload: ProjectCreate,
    current_user: User = Depends(require_roles(*ADMIN_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> ProjectRead:
    """Create a new localization project with source and target locales."""
    slug = _slugify(payload.slug or payload.name)
    existing = (
        await session.execute(select(Project).where(Project.slug == slug))
    ).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"A project with slug '{slug}' already exists.",
        )

    cleaned_targets: list[str] = []
    for loc in payload.target_locales:
        trimmed = loc.strip()
        if trimmed and trimmed != payload.source_locale and trimmed not in cleaned_targets:
            cleaned_targets.append(trimmed)

    project = Project(
        slug=slug,
        name=payload.name.strip(),
        description=payload.description.strip(),
        source_locale=payload.source_locale.strip(),
        target_locales_json=cleaned_targets,
        default_format=payload.default_format,
    )
    session.add(project)
    await session.flush()

    await record_audit_event(
        session,
        project_id=project.id,
        actor=current_user.email,
        action="project.created",
        entity_type="project",
        entity_id=project.id,
        details={"slug": slug, "target_locales": cleaned_targets},
    )
    await session.commit()
    await session.refresh(project)
    return to_project_read(project)


@router.post("/seed-demo", response_model=ProjectRead, status_code=status.HTTP_201_CREATED)
async def seed_demo(
    _: User = Depends(require_roles(*ADMIN_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> ProjectRead:
    """Idempotently seed and return the demo Global SaaS Platform project."""
    project = await seed_demo_project(session)
    return to_project_read(project)


@router.get("/{project_id}", response_model=ProjectRead)
async def get_project(
    project_id: str,
    _: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> ProjectRead:
    """Fetch details for a single localization project."""
    project = await get_project_or_404(session, project_id)
    return to_project_read(project)


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_project(
    project_id: str,
    _: User = Depends(require_roles(*ADMIN_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> None:
    """Delete a localization project and all associated resources."""
    project = await get_project_or_404(session, project_id)
    await session.delete(project)
    await session.commit()
