from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, require_roles
from app.api.v1.helpers import (
    get_project_or_404,
    load_project_glossary,
    to_finding_read,
    to_parity_read,
    to_translation_read,
)
from app.catalogs.formats import (
    BundleFormat,
    ParsedBundleEntry,
    bundle_extension,
    serialize_bundle,
)
from app.core.config import Settings
from app.core.security import APPROVER_ROLES, EDITOR_ROLES
from app.db.session import get_app_settings, get_db
from app.models.localization import AuditEvent, QaFinding, SourceKey, TranslationEntry, User
from app.review.pseudo import pseudo_localize_text
from app.review.service import (
    evaluate_ci_gate,
    record_audit_event,
    sync_translation_qa,
    verify_audit_chain,
)
from app.schemas.localization import (
    AuditChainVerificationRead,
    AuditEventRead,
    BundleFormatLiteral,
    CiGateBlockingIssue,
    CiGateRequest,
    CiGateResponse,
    ExportBundleResponse,
    PseudoLocalizeRequest,
    PseudoLocalizeResponse,
    ReviewDecisionRequest,
    ReviewDecisionResponse,
    ReviewQueueItemRead,
)
from app.tm_glossary.service import upsert_tm_segment

router = APIRouter(prefix="/projects/{project_id}/review", tags=["review-release"])


@router.get("/queue", response_model=list[ReviewQueueItemRead])
async def list_review_queue(
    project_id: str,
    locale: str | None = Query(default=None),
    include_approved: bool = False,
    _: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> list[ReviewQueueItemRead]:
    """Return translations awaiting linguist verification and sign-off."""
    project = await get_project_or_404(session, project_id)

    stmt = (
        select(TranslationEntry, SourceKey)
        .join(SourceKey, TranslationEntry.source_key_id == SourceKey.id)
        .where(
            TranslationEntry.project_id == project.id,
            TranslationEntry.status != "missing",
        )
        .order_by(TranslationEntry.updated_at.desc())
    )
    if locale:
        stmt = stmt.where(TranslationEntry.locale == locale)
    if not include_approved:
        stmt = stmt.where(TranslationEntry.status != "approved")

    rows = (await session.execute(stmt)).all()
    open_findings = list(
        (
            await session.execute(
                select(QaFinding).where(
                    QaFinding.project_id == project.id,
                    QaFinding.resolved.is_(False),
                )
            )
        ).scalars()
    )
    findings_by_tr: dict[str, list[QaFinding]] = {}
    for f in open_findings:
        findings_by_tr.setdefault(f.translation_id, []).append(f)

    queue: list[ReviewQueueItemRead] = []
    for tr, sk in rows:
        tr_findings = findings_by_tr.get(tr.id, [])
        queue.append(
            ReviewQueueItemRead(
                translation_id=tr.id,
                source_key_id=sk.id,
                key_name=sk.key_name,
                locale=tr.locale,
                source_text=sk.source_text,
                translated_text=tr.translated_text,
                status=tr.status,
                provider=tr.provider,
                is_stale=tr.source_hash_at_translation != sk.source_hash,
                qa_error_count=sum(1 for f in tr_findings if f.severity == "error"),
                qa_warning_count=sum(1 for f in tr_findings if f.severity == "warning"),
                qa_findings=[
                    to_finding_read(f, key_name=sk.key_name, locale=tr.locale)
                    for f in tr_findings
                ],
                updated_at=tr.updated_at,
            )
        )
    return queue


@router.post("/translations/{translation_id}/decision", response_model=ReviewDecisionResponse)
async def submit_review_decision(
    project_id: str,
    translation_id: str,
    payload: ReviewDecisionRequest,
    current_user: User = Depends(require_roles(*APPROVER_ROLES)),
    session: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> ReviewDecisionResponse:
    """Record human-in-the-loop linguist approval/rejection and auto-harvest TM on approval."""
    project = await get_project_or_404(session, project_id)
    tr = (
        await session.execute(
            select(TranslationEntry).where(
                TranslationEntry.id == translation_id,
                TranslationEntry.project_id == project.id,
            )
        )
    ).scalar_one_or_none()
    if tr is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Translation entry not found."
        )

    sk = (
        await session.execute(select(SourceKey).where(SourceKey.id == tr.source_key_id))
    ).scalar_one()
    glossary_terms = await load_project_glossary(session, project.id)

    if payload.override_text is not None:
        tr.translated_text = payload.override_text
        tr.provider = "human"
        tr.source_hash_at_translation = sk.source_hash
        await session.flush()

    findings = await sync_translation_qa(
        session,
        project=project,
        source_key=sk,
        translation=tr,
        glossary_terms=glossary_terms,
    )

    error_findings = [f for f in findings if not f.resolved and f.severity == "error"]
    if (
        payload.decision == "approved"
        and error_findings
        and not (payload.force_approve and payload.comment.strip())
    ):
        raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Cannot approve '{sk.key_name}' ({tr.locale}): {len(error_findings)} "
                    "unresolved QA error(s) present. Fix the issue or supply force_approve=true "
                    "with an audit justification comment."
                ),
            )

    tr.status = payload.decision
    tr.reviewer = f"{current_user.full_name} ({current_user.email})"
    tr.review_comment = payload.comment.strip() or None
    tr.reviewed_at = datetime.now(UTC)

    tm_harvested = False
    if payload.decision == "approved" and tr.translated_text.strip():
        await upsert_tm_segment(
            session,
            project_id=project.id,
            source_locale=project.source_locale,
            target_locale=tr.locale,
            source_text=sk.source_text,
            target_text=tr.translated_text,
            domain_tag="approved_review",
            quality_score=1.0,
            dimensions=settings.embedding_dimensions,
        )
        tm_harvested = True

    audit_event = await record_audit_event(
        session,
        project_id=project.id,
        actor=current_user.email,
        action=f"translation.{payload.decision}",
        entity_type="translation",
        entity_id=tr.id,
        details={
            "key_name": sk.key_name,
            "locale": tr.locale,
            "comment": tr.review_comment,
            "force_approve": payload.force_approve,
            "tm_harvested": tm_harvested,
        },
    )
    await session.commit()
    await session.refresh(tr)

    return ReviewDecisionResponse(
        translation=to_translation_read(tr, sk, findings),
        tm_harvested=tm_harvested,
        audit_event_id=audit_event.id,
    )


@router.post("/pseudo-localize", response_model=PseudoLocalizeResponse)
async def pseudo_localize_project(
    project_id: str,
    payload: PseudoLocalizeRequest,
    _: User = Depends(require_roles(*EDITOR_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> PseudoLocalizeResponse:
    """Preview pseudo-localized text or serialize the project's source bundle."""
    project = await get_project_or_404(session, project_id)
    if payload.text is not None:
        return PseudoLocalizeResponse(
            mode=payload.mode,
            format=payload.format,
            preview_text=pseudo_localize_text(
                payload.text,
                mode=payload.mode,
                expansion_ratio=payload.expansion_ratio,
            ),
            key_count=1,
        )

    source_keys = list(
        (
            await session.execute(
                select(SourceKey)
                .where(SourceKey.project_id == project.id)
                .order_by(SourceKey.key_name.asc())
            )
        ).scalars()
    )
    pseudo_entries = [
        ParsedBundleEntry(
            key_name=sk.key_name,
            text=pseudo_localize_text(
                sk.source_text,
                mode=payload.mode,
                expansion_ratio=payload.expansion_ratio,
            ),
            context=sk.context,
            max_length=sk.max_length,
            metadata=dict(sk.metadata_json or {}),
        )
        for sk in source_keys
    ]
    fmt: BundleFormat = payload.format
    serialized = serialize_bundle(pseudo_entries, fmt, f"pseudo-{payload.mode}")
    return PseudoLocalizeResponse(
        mode=payload.mode,
        format=payload.format,
        bundle_content=serialized,
        key_count=len(pseudo_entries),
    )


@router.post("/ci-gate", response_model=CiGateResponse)
async def run_ci_gate(
    project_id: str,
    payload: CiGateRequest,
    _: User = Depends(require_roles(*EDITOR_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> CiGateResponse:
    """Evaluate missing-key, staleness, QA error, and approval thresholds for CI pipelines."""
    project = await get_project_or_404(session, project_id)
    source_keys = list(
        (
            await session.execute(
                select(SourceKey)
                .where(SourceKey.project_id == project.id)
                .order_by(SourceKey.key_name.asc())
            )
        ).scalars()
    )
    translations = list(
        (
            await session.execute(
                select(TranslationEntry).where(TranslationEntry.project_id == project.id)
            )
        ).scalars()
    )
    open_errors = set(
        (
            await session.execute(
                select(QaFinding.translation_id).where(
                    QaFinding.project_id == project.id,
                    QaFinding.resolved.is_(False),
                    QaFinding.severity == "error",
                )
            )
        ).scalars()
    )

    result = evaluate_ci_gate(
        project=project,
        source_keys=source_keys,
        translations=translations,
        error_translation_ids=open_errors,
        locales=payload.locales,
        fail_on_missing=payload.fail_on_missing,
        fail_on_stale=payload.fail_on_stale,
        fail_on_qa_errors=payload.fail_on_qa_errors,
        require_approved=payload.require_approved,
    )
    return CiGateResponse(
        project_id=project.id,
        passed=result.passed,
        exit_code=result.exit_code,
        locales=[to_parity_read(loc) for loc in result.locales],
        blocking_issues=[
            CiGateBlockingIssue(
                locale=str(item["locale"]),
                type=str(item["type"]),
                count=int(item["count"]),
                message=str(item["message"]),
                keys=list(item["keys"]),
            )
            for item in result.blocking_issues
        ],
    )


@router.get("/export", response_model=ExportBundleResponse)
async def export_bundle(
    project_id: str,
    locale: str = Query(min_length=2),
    format: BundleFormatLiteral = Query(default="json"),
    approved_only: bool = Query(default=False),
    pseudo_mode: Literal["accented", "rtl_mirror"] | None = Query(default=None),
    current_user: User = Depends(require_roles(*EDITOR_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> ExportBundleResponse:
    """Export localized (or pseudo-localized) resource bundle in JSON, PO, ARB, or Markdown."""
    project = await get_project_or_404(session, project_id)
    source_keys = list(
        (
            await session.execute(
                select(SourceKey)
                .where(SourceKey.project_id == project.id)
                .order_by(SourceKey.key_name.asc())
            )
        ).scalars()
    )
    tr_by_key = {
        tr.source_key_id: tr
        for tr in (
            await session.execute(
                select(TranslationEntry).where(
                    TranslationEntry.project_id == project.id,
                    TranslationEntry.locale == locale,
                )
            )
        ).scalars()
    }

    entries: list[ParsedBundleEntry] = []
    for sk in source_keys:
        meta = dict(sk.metadata_json or {})
        meta.setdefault("source_text", sk.source_text)
        if pseudo_mode is not None:
            entries.append(
                ParsedBundleEntry(
                    key_name=sk.key_name,
                    text=pseudo_localize_text(sk.source_text, mode=pseudo_mode),
                    context=sk.context,
                    max_length=sk.max_length,
                    metadata=meta,
                )
            )
            continue

        tr = tr_by_key.get(sk.id)
        if tr is None or tr.status == "missing" or not tr.translated_text.strip():
            continue
        if approved_only and tr.status != "approved":
            continue

        entries.append(
            ParsedBundleEntry(
                key_name=sk.key_name,
                text=tr.translated_text,
                context=sk.context,
                max_length=sk.max_length,
                metadata=meta,
            )
        )

    ext = bundle_extension(format)
    target_tag = f"pseudo-{pseudo_mode}" if pseudo_mode else locale
    content = serialize_bundle(entries, format, target_tag)
    filename = f"{project.slug}.{target_tag}.{ext}"

    await record_audit_event(
        session,
        project_id=project.id,
        actor=current_user.email,
        action="bundle.exported",
        entity_type="export",
        entity_id=project.id,
        details={
            "locale": target_tag,
            "format": format,
            "approved_only": approved_only,
            "pseudo_mode": pseudo_mode,
            "key_count": len(entries),
        },
    )
    await session.commit()

    return ExportBundleResponse(
        project_id=project.id,
        locale=target_tag,
        format=format,
        approved_only=approved_only,
        pseudo_mode=pseudo_mode,
        key_count=len(entries),
        filename=filename,
        content=content,
    )


@router.get("/audit", response_model=list[AuditEventRead])
async def list_audit_events(
    project_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    _: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> list[AuditEventRead]:
    """List immutable SHA-256 hash-chained audit events for the project newest-first."""
    project = await get_project_or_404(session, project_id)
    rows = (
        await session.execute(
            select(AuditEvent)
            .where(AuditEvent.project_id == project.id)
            .order_by(AuditEvent.chain_index.desc(), AuditEvent.created_at.desc())
            .limit(limit)
        )
    ).scalars()
    return [
        AuditEventRead(
            id=ev.id,
            project_id=ev.project_id,
            actor=ev.actor,
            action=ev.action,
            entity_type=ev.entity_type,
            entity_id=ev.entity_id,
            details=dict(ev.details_json or {}),
            chain_index=ev.chain_index,
            previous_hash=ev.previous_hash,
            entry_hash=ev.entry_hash,
            created_at=ev.created_at,
        )
        for ev in rows
    ]


@router.get("/audit/verify", response_model=AuditChainVerificationRead)
async def verify_project_audit_chain(
    project_id: str,
    _: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> AuditChainVerificationRead:
    """Verify SHA-256 hash-chain integrity across all persisted audit events."""
    await get_project_or_404(session, project_id)
    result = await verify_audit_chain(session)
    return AuditChainVerificationRead(
        valid=result.valid,
        total_events=result.total_events,
        verified_events=result.verified_events,
        head_hash=result.head_hash,
        broken_at_index=result.broken_at_index,
        broken_event_id=result.broken_event_id,
        reason=result.reason,
    )
