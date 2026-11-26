from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, require_roles
from app.api.v1.helpers import get_project_or_404, load_project_glossary, to_finding_read
from app.core.config import Settings
from app.core.rate_limit import rate_limit_llm
from app.core.security import EDITOR_ROLES
from app.db.session import get_app_settings, get_db
from app.llm.router import LlmLocalizationRouter
from app.models.localization import QaFinding, SourceKey, TranslationEntry, User
from app.qa_checks.engine import run_deterministic_qa
from app.qa_checks.nuance import run_cultural_nuance_checks
from app.review.service import record_audit_event, sync_translation_qa
from app.schemas.localization import (
    NuanceCheckRequest,
    NuanceCheckResponse,
    NuanceIssueRead,
    QaFindingRead,
    QaRunRequest,
    QaRunResponse,
)

router = APIRouter(prefix="/projects/{project_id}/qa", tags=["qa"])


@router.post("/run", response_model=QaRunResponse)
async def run_project_qa(
    project_id: str,
    payload: QaRunRequest,
    current_user: User = Depends(require_roles(*EDITOR_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> QaRunResponse:
    """Execute deterministic QA, glossary enforcement, and cultural nuance checks."""
    project = await get_project_or_404(session, project_id)
    source_keys = {
        sk.id: sk
        for sk in (
            await session.execute(
                select(SourceKey).where(SourceKey.project_id == project.id)
            )
        ).scalars()
    }
    tr_stmt = select(TranslationEntry).where(TranslationEntry.project_id == project.id)
    if payload.locale:
        tr_stmt = tr_stmt.where(TranslationEntry.locale == payload.locale)
    translations = list((await session.execute(tr_stmt)).scalars())
    glossary_terms = await load_project_glossary(session, project.id)

    scanned = 0
    total_findings = 0
    error_count = 0
    warning_count = 0
    info_count = 0

    for tr in translations:
        sk = source_keys.get(tr.source_key_id)
        if sk is None or tr.status == "missing":
            continue
        scanned += 1
        findings = await sync_translation_qa(
            session,
            project=project,
            source_key=sk,
            translation=tr,
            glossary_terms=glossary_terms,
            include_nuance=payload.include_nuance,
        )
        total_findings += len(findings)
        for f in findings:
            if f.severity == "error":
                error_count += 1
            elif f.severity == "warning":
                warning_count += 1
            else:
                info_count += 1

    await record_audit_event(
        session,
        project_id=project.id,
        actor=current_user.email,
        action="qa.executed",
        entity_type="project",
        entity_id=project.id,
        details={
            "locale": payload.locale or "all",
            "scanned_translations": scanned,
            "error_count": error_count,
            "warning_count": warning_count,
            "info_count": info_count,
        },
    )
    await session.commit()

    return QaRunResponse(
        project_id=project.id,
        scanned_translations=scanned,
        total_findings=total_findings,
        error_count=error_count,
        warning_count=warning_count,
        info_count=info_count,
    )


@router.get("/findings", response_model=list[QaFindingRead])
async def list_qa_findings(
    project_id: str,
    locale: str | None = Query(default=None),
    severity: str | None = Query(default=None),
    category: str | None = Query(default=None),
    resolved: bool = False,
    _: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> list[QaFindingRead]:
    """List persisted QA and cultural nuance findings with optional filters."""
    project = await get_project_or_404(session, project_id)

    stmt = (
        select(QaFinding, TranslationEntry, SourceKey)
        .join(TranslationEntry, QaFinding.translation_id == TranslationEntry.id)
        .join(SourceKey, TranslationEntry.source_key_id == SourceKey.id)
        .where(
            QaFinding.project_id == project.id,
            QaFinding.resolved.is_(resolved),
        )
        .order_by(QaFinding.created_at.desc())
    )
    if locale:
        stmt = stmt.where(TranslationEntry.locale == locale)
    if severity:
        stmt = stmt.where(QaFinding.severity == severity)
    if category:
        stmt = stmt.where(QaFinding.category == category)

    rows = (await session.execute(stmt)).all()
    return [
        to_finding_read(finding, key_name=sk.key_name, locale=tr.locale)
        for finding, tr, sk in rows
    ]


@router.post("/nuance-check", response_model=NuanceCheckResponse)
async def nuance_check(
    project_id: str,
    payload: NuanceCheckRequest,
    _: None = Depends(rate_limit_llm),
    _user: User = Depends(require_roles(*EDITOR_ROLES)),
    session: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> NuanceCheckResponse:
    """Analyze arbitrary copy for deterministic QA, cultural nuance, and guarded LLM advice."""
    project = await get_project_or_404(session, project_id)
    glossary_terms = await load_project_glossary(session, project.id)

    issues = run_deterministic_qa(
        payload.source_text,
        payload.target_text,
        payload.source_locale,
        payload.target_locale,
        glossary_terms=glossary_terms,
    )
    issues.extend(
        run_cultural_nuance_checks(
            payload.source_text,
            payload.target_text,
            payload.source_locale,
            payload.target_locale,
        )
    )

    provider_used = "deterministic"
    pii_redacted = False
    pii_redacted_count = 0
    pii_redacted_types: list[str] = []
    register_assessment = "Deterministic & cultural rule analysis completed."
    llm_suggestions: list[str] = []

    if payload.include_llm_advice:
        router_llm = LlmLocalizationRouter(settings)
        advice = await router_llm.advise_cultural_nuance(
            source_text=payload.source_text,
            target_text=payload.target_text,
            source_locale=payload.source_locale,
            target_locale=payload.target_locale,
        )
        provider_used = advice.provider_used
        pii_redacted = advice.pii_redacted
        pii_redacted_count = advice.pii_redacted_count
        pii_redacted_types = advice.pii_redacted_types
        register_assessment = advice.register_assessment or register_assessment
        llm_suggestions = advice.suggestions

    return NuanceCheckResponse(
        issues=[
            NuanceIssueRead(
                rule_code=i.rule_code,
                category=i.category,
                severity=i.severity,
                message=i.message,
                suggestion=i.suggestion,
            )
            for i in issues
        ],
        provider_used=provider_used,
        pii_redacted=pii_redacted,
        pii_redacted_count=pii_redacted_count,
        pii_redacted_types=pii_redacted_types,
        register_assessment=register_assessment,
        llm_suggestions=llm_suggestions,
    )
