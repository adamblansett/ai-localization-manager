from collections.abc import Sequence

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalogs.diff import LocaleParitySummary
from app.models.localization import (
    GlossaryTerm,
    Project,
    QaFinding,
    SourceKey,
    TranslationEntry,
)
from app.schemas.localization import (
    CatalogEntryRead,
    LocaleParityRead,
    ProjectRead,
    QaFindingRead,
    TranslationRead,
)


async def get_project_or_404(session: AsyncSession, project_id: str) -> Project:
    """Fetch a localization project by ID or raise HTTP 404."""
    project = (
        await session.execute(select(Project).where(Project.id == project_id))
    ).scalar_one_or_none()
    if project is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project '{project_id}' not found.",
        )
    return project


async def load_project_glossary(session: AsyncSession, project_id: str) -> list[GlossaryTerm]:
    """Load all glossary terms configured for a project."""
    rows = (
        await session.execute(
            select(GlossaryTerm)
            .where(GlossaryTerm.project_id == project_id)
            .order_by(GlossaryTerm.source_term.asc())
        )
    ).scalars()
    return list(rows)


def to_project_read(project: Project) -> ProjectRead:
    return ProjectRead(
        id=project.id,
        slug=project.slug,
        name=project.name,
        description=project.description,
        source_locale=project.source_locale,
        target_locales=list(project.target_locales_json or []),
        default_format=project.default_format,
        created_at=project.created_at,
        updated_at=project.updated_at,
    )


def to_parity_read(summary: LocaleParitySummary) -> LocaleParityRead:
    return LocaleParityRead(
        locale=summary.locale,
        total_keys=summary.total_keys,
        translated_keys=summary.translated_keys,
        approved_keys=summary.approved_keys,
        draft_keys=summary.draft_keys,
        in_review_keys=summary.in_review_keys,
        rejected_keys=summary.rejected_keys,
        missing_keys=summary.missing_keys,
        stale_keys=summary.stale_keys,
        orphan_keys=summary.orphan_keys,
        qa_error_keys=summary.qa_error_keys,
        parity_percent=summary.parity_percent,
        approval_percent=summary.approval_percent,
        missing_key_names=summary.missing_key_names,
        stale_key_names=summary.stale_key_names,
        qa_error_key_names=summary.qa_error_key_names,
    )


def to_finding_read(
    finding: QaFinding,
    *,
    key_name: str | None = None,
    locale: str | None = None,
) -> QaFindingRead:
    sev = finding.severity
    resolved_sev = sev if sev in ("error", "warning", "info") else "warning"
    return QaFindingRead(
        id=finding.id,
        project_id=finding.project_id,
        translation_id=finding.translation_id,
        key_name=key_name,
        locale=locale,
        rule_code=finding.rule_code,
        category=finding.category,
        severity=resolved_sev,  # type: ignore[arg-type]
        message=finding.message,
        suggestion=finding.suggestion,
        resolved=finding.resolved,
        created_at=finding.created_at,
    )


def to_translation_read(
    tr: TranslationEntry,
    source_key: SourceKey,
    findings: Sequence[QaFinding],
) -> TranslationRead:
    open_findings = [
        to_finding_read(f, key_name=source_key.key_name, locale=tr.locale)
        for f in findings
        if not f.resolved
    ]
    return TranslationRead(
        id=tr.id,
        source_key_id=tr.source_key_id,
        locale=tr.locale,
        translated_text=tr.translated_text,
        status=tr.status,
        source_hash_at_translation=tr.source_hash_at_translation,
        provider=tr.provider,
        tm_match_score=tr.tm_match_score,
        reviewer=tr.reviewer,
        review_comment=tr.review_comment,
        reviewed_at=tr.reviewed_at,
        cultural_notes=list(tr.cultural_notes_json or []),
        is_stale=(
            tr.status != "missing"
            and tr.source_hash_at_translation != source_key.source_hash
        ),
        qa_findings=open_findings,
    )


def to_catalog_entry_read(
    sk: SourceKey,
    tr: TranslationEntry | None,
    findings: Sequence[QaFinding],
) -> CatalogEntryRead:
    return CatalogEntryRead(
        source_key_id=sk.id,
        key_name=sk.key_name,
        source_text=sk.source_text,
        source_hash=sk.source_hash,
        context=sk.context,
        max_length=sk.max_length,
        bundle_format=sk.bundle_format,
        placeholders=list(sk.placeholders_json or []),
        translation=to_translation_read(tr, sk, findings) if tr is not None else None,
    )
