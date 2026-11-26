from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, require_roles
from app.api.v1.helpers import get_project_or_404
from app.core.config import Settings
from app.core.security import EDITOR_ROLES
from app.db.session import get_app_settings, get_db
from app.models.localization import GlossaryTerm, TmSegment, User
from app.review.service import record_audit_event
from app.schemas.localization import (
    GlossaryTermCreate,
    GlossaryTermRead,
    TmMatchRead,
    TmSearchRequest,
    TmSegmentCreate,
    TmSegmentRead,
)
from app.tm_glossary.service import search_tm_segments, upsert_tm_segment

router = APIRouter(prefix="/projects/{project_id}", tags=["tm-glossary"])


def _to_tm_read(seg: TmSegment) -> TmSegmentRead:
    return TmSegmentRead(
        id=seg.id,
        project_id=seg.project_id,
        source_locale=seg.source_locale,
        target_locale=seg.target_locale,
        source_text=seg.source_text,
        target_text=seg.target_text,
        domain_tag=seg.domain_tag,
        usage_count=seg.usage_count,
        quality_score=seg.quality_score,
        created_at=seg.created_at,
    )


def _to_glossary_read(term: GlossaryTerm) -> GlossaryTermRead:
    return GlossaryTermRead(
        id=term.id,
        project_id=term.project_id,
        source_term=term.source_term,
        target_locale=term.target_locale,
        target_term=term.target_term,
        do_not_translate=term.do_not_translate,
        case_sensitive=term.case_sensitive,
        forbidden_variants=list(term.forbidden_variants_json or []),
        notes=term.notes,
        created_at=term.created_at,
    )


@router.get("/tm", response_model=list[TmSegmentRead])
async def list_tm_segments(
    project_id: str,
    locale: str | None = Query(default=None),
    _: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> list[TmSegmentRead]:
    """List Translation Memory segments for a project."""
    project = await get_project_or_404(session, project_id)
    stmt = select(TmSegment).where(TmSegment.project_id == project.id)
    if locale:
        stmt = stmt.where(TmSegment.target_locale == locale)
    stmt = stmt.order_by(TmSegment.usage_count.desc(), TmSegment.updated_at.desc())
    rows = (await session.execute(stmt)).scalars()
    return [_to_tm_read(seg) for seg in rows]


@router.post("/tm", response_model=TmSegmentRead, status_code=status.HTTP_201_CREATED)
async def create_tm_segment(
    project_id: str,
    payload: TmSegmentCreate,
    current_user: User = Depends(require_roles(*EDITOR_ROLES)),
    session: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> TmSegmentRead:
    """Store or update a Translation Memory segment with semantic embedding."""
    project = await get_project_or_404(session, project_id)
    seg = await upsert_tm_segment(
        session,
        project_id=project.id,
        source_locale=payload.source_locale,
        target_locale=payload.target_locale,
        source_text=payload.source_text,
        target_text=payload.target_text,
        domain_tag=payload.domain_tag,
        quality_score=payload.quality_score,
        dimensions=settings.embedding_dimensions,
    )
    await record_audit_event(
        session,
        project_id=project.id,
        actor=current_user.email,
        action="tm.upserted",
        entity_type="tm_segment",
        entity_id=seg.id,
        details={"target_locale": payload.target_locale, "domain_tag": payload.domain_tag},
    )
    await session.commit()
    await session.refresh(seg)
    return _to_tm_read(seg)


@router.delete("/tm/{segment_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_tm_segment(
    project_id: str,
    segment_id: str,
    _: User = Depends(require_roles(*EDITOR_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> None:
    """Remove a Translation Memory segment."""
    project = await get_project_or_404(session, project_id)
    seg = (
        await session.execute(
            select(TmSegment).where(
                TmSegment.id == segment_id,
                TmSegment.project_id == project.id,
            )
        )
    ).scalar_one_or_none()
    if seg is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="TM segment not found.")
    await session.delete(seg)
    await session.commit()


@router.post("/tm/search", response_model=list[TmMatchRead])
async def search_tm(
    project_id: str,
    payload: TmSearchRequest,
    _: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> list[TmMatchRead]:
    """Perform semantic + lexical fuzzy search against Translation Memory."""
    project = await get_project_or_404(session, project_id)
    matches = await search_tm_segments(
        session,
        project_id=project.id,
        source_text=payload.source_text,
        target_locale=payload.target_locale,
        min_score=payload.min_score,
        limit=payload.limit,
        dimensions=settings.embedding_dimensions,
    )
    return [
        TmMatchRead(
            segment_id=m.segment_id,
            source_text=m.source_text,
            target_text=m.target_text,
            domain_tag=m.domain_tag,
            similarity_score=m.similarity_score,
            match_type=m.match_type,
            usage_count=m.usage_count,
        )
        for m in matches
    ]


@router.get("/glossary", response_model=list[GlossaryTermRead])
async def list_glossary_terms(
    project_id: str,
    locale: str | None = Query(default=None),
    _: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> list[GlossaryTermRead]:
    """List controlled terminology and do-not-translate rules for a project."""
    project = await get_project_or_404(session, project_id)
    stmt = (
        select(GlossaryTerm)
        .where(GlossaryTerm.project_id == project.id)
        .order_by(GlossaryTerm.source_term.asc())
    )
    rows = list((await session.execute(stmt)).scalars())
    if locale:
        norm = locale.strip().lower()
        rows = [
            term
            for term in rows
            if term.target_locale in (None, "", "*") or term.target_locale.strip().lower() == norm
        ]
    return [_to_glossary_read(t) for t in rows]


@router.post("/glossary", response_model=GlossaryTermRead, status_code=status.HTTP_201_CREATED)
async def create_glossary_term(
    project_id: str,
    payload: GlossaryTermCreate,
    current_user: User = Depends(require_roles(*EDITOR_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> GlossaryTermRead:
    """Create a glossary terminology or do-not-translate rule."""
    project = await get_project_or_404(session, project_id)
    term = GlossaryTerm(
        project_id=project.id,
        source_term=payload.source_term.strip(),
        target_locale=payload.target_locale.strip() if payload.target_locale else "*",
        target_term=(
            payload.source_term.strip()
            if payload.do_not_translate
            else payload.target_term.strip()
        ),
        do_not_translate=payload.do_not_translate,
        case_sensitive=payload.case_sensitive,
        forbidden_variants_json=[v.strip() for v in payload.forbidden_variants if v.strip()],
        notes=payload.notes,
    )
    session.add(term)
    await session.flush()

    await record_audit_event(
        session,
        project_id=project.id,
        actor=current_user.email,
        action="glossary.created",
        entity_type="glossary_term",
        entity_id=term.id,
        details={
            "source_term": term.source_term,
            "target_locale": term.target_locale,
            "do_not_translate": term.do_not_translate,
        },
    )
    await session.commit()
    await session.refresh(term)
    return _to_glossary_read(term)


@router.delete("/glossary/{term_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_glossary_term(
    project_id: str,
    term_id: str,
    _: User = Depends(require_roles(*EDITOR_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> None:
    """Delete a glossary term rule."""
    project = await get_project_or_404(session, project_id)
    term = (
        await session.execute(
            select(GlossaryTerm).where(
                GlossaryTerm.id == term_id,
                GlossaryTerm.project_id == project.id,
            )
        )
    ).scalar_one_or_none()
    if term is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Glossary term not found."
        )
    await session.delete(term)
    await session.commit()
