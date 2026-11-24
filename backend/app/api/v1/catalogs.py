from collections import Counter

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.helpers import (
    get_project_or_404,
    load_project_glossary,
    to_catalog_entry_read,
    to_parity_read,
)
from app.catalogs.diff import (
    compute_locale_parity,
    compute_text_hash,
    extract_placeholders,
)
from app.catalogs.formats import parse_bundle
from app.core.config import Settings
from app.db.session import get_app_settings, get_db
from app.llm.router import LlmLocalizationRouter
from app.models.localization import QaFinding, SourceKey, TranslationEntry
from app.review.service import record_audit_event, sync_translation_qa
from app.schemas.localization import (
    AiTranslateRequest,
    AiTranslateResponse,
    BatchTranslateRequest,
    BatchTranslateResponse,
    BundleImportRequest,
    BundleImportResponse,
    CatalogEntryRead,
    ParityMatrixRow,
    ProjectParityResponse,
    TmMatchRead,
    TranslationUpsertRequest,
)
from app.tm_glossary.service import search_tm_segments

router = APIRouter(prefix="/projects/{project_id}/catalogs", tags=["catalogs"])


@router.post("/import", response_model=BundleImportResponse)
async def import_bundle(
    project_id: str,
    payload: BundleImportRequest,
    session: AsyncSession = Depends(get_db),
) -> BundleImportResponse:
    """Parse and import a source or target JSON/PO/ARB/Markdown resource bundle."""
    project = await get_project_or_404(session, project_id)

    try:
        parsed_entries = parse_bundle(payload.content, payload.format)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    resolved_locale = (payload.locale or "").strip() or (
        project.source_locale
        if payload.is_source
        else (project.target_locales_json[0] if project.target_locales_json else "")
    )
    if not resolved_locale:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A target locale must be specified when importing target translations.",
        )

    existing_keys = list(
        (
            await session.execute(
                select(SourceKey).where(SourceKey.project_id == project.id)
            )
        ).scalars()
    )
    key_by_name = {sk.key_name: sk for sk in existing_keys}
    glossary_terms = await load_project_glossary(session, project.id)

    added_keys: list[str] = []
    updated_keys: list[str] = []
    unchanged_keys: list[str] = []
    stale_flagged = 0
    qa_findings_created = 0

    if payload.is_source:
        existing_translations = list(
            (
                await session.execute(
                    select(TranslationEntry).where(TranslationEntry.project_id == project.id)
                )
            ).scalars()
        )
        translations_by_key: dict[str, list[TranslationEntry]] = {}
        for tr in existing_translations:
            translations_by_key.setdefault(tr.source_key_id, []).append(tr)

        for entry in parsed_entries:
            new_hash = compute_text_hash(entry.text)
            placeholders = extract_placeholders(entry.text)
            existing = key_by_name.get(entry.key_name)
            if existing is None:
                sk = SourceKey(
                    project_id=project.id,
                    key_name=entry.key_name,
                    source_text=entry.text,
                    source_hash=new_hash,
                    context=entry.context,
                    max_length=entry.max_length,
                    bundle_format=payload.format,
                    metadata_json=entry.metadata,
                    placeholders_json=placeholders,
                )
                session.add(sk)
                await session.flush()
                key_by_name[sk.key_name] = sk
                added_keys.append(entry.key_name)
            elif existing.source_hash != new_hash or existing.context != entry.context:
                changed_text = existing.source_hash != new_hash
                existing.source_text = entry.text
                existing.source_hash = new_hash
                existing.context = entry.context or existing.context
                existing.max_length = (
                    entry.max_length if entry.max_length is not None else existing.max_length
                )
                existing.bundle_format = payload.format
                existing.metadata_json = entry.metadata
                existing.placeholders_json = placeholders
                await session.flush()
                updated_keys.append(entry.key_name)

                if changed_text:
                    for tr in translations_by_key.get(existing.id, []):
                        if tr.status != "missing" and tr.source_hash_at_translation != new_hash:
                            stale_flagged += 1
                            findings = await sync_translation_qa(
                                session,
                                project=project,
                                source_key=existing,
                                translation=tr,
                                glossary_terms=glossary_terms,
                            )
                            qa_findings_created += len(findings)
            else:
                unchanged_keys.append(entry.key_name)
    else:
        existing_targets = list(project.target_locales_json or [])
        if resolved_locale not in existing_targets and resolved_locale != project.source_locale:
            project.target_locales_json = [*existing_targets, resolved_locale]

        existing_locale_tr = {
            tr.source_key_id: tr
            for tr in (
                await session.execute(
                    select(TranslationEntry).where(
                        TranslationEntry.project_id == project.id,
                        TranslationEntry.locale == resolved_locale,
                    )
                )
            ).scalars()
        }

        for entry in parsed_entries:
            sk_opt = key_by_name.get(entry.key_name)
            if sk_opt is None:
                continue
            existing_tr = existing_locale_tr.get(sk_opt.id)
            target_status = "approved" if payload.mark_approved else "draft"
            if existing_tr is None:
                tr = TranslationEntry(
                    project_id=project.id,
                    source_key_id=sk_opt.id,
                    locale=resolved_locale,
                    translated_text=entry.text,
                    status=target_status,
                    source_hash_at_translation=sk_opt.source_hash,
                    provider="import",
                )
                session.add(tr)
                await session.flush()
                added_keys.append(entry.key_name)
            elif (
                existing_tr.translated_text != entry.text
                or existing_tr.source_hash_at_translation != sk_opt.source_hash
            ):
                existing_tr.translated_text = entry.text
                existing_tr.status = target_status
                existing_tr.source_hash_at_translation = sk_opt.source_hash
                existing_tr.provider = "import"
                tr = existing_tr
                await session.flush()
                updated_keys.append(entry.key_name)
            else:
                unchanged_keys.append(entry.key_name)
                continue

            findings = await sync_translation_qa(
                session,
                project=project,
                source_key=sk_opt,
                translation=tr,
                glossary_terms=glossary_terms,
            )
            qa_findings_created += len(findings)

    await record_audit_event(
        session,
        project_id=project.id,
        actor=payload.actor,
        action="bundle.imported",
        entity_type="catalog",
        entity_id=project.id,
        details={
            "format": payload.format,
            "is_source": payload.is_source,
            "locale": resolved_locale,
            "added": len(added_keys),
            "updated": len(updated_keys),
            "stale_flagged": stale_flagged,
        },
    )
    await session.commit()

    return BundleImportResponse(
        project_id=project.id,
        format=payload.format,
        is_source=payload.is_source,
        locale=resolved_locale,
        parsed_count=len(parsed_entries),
        added_keys=added_keys,
        updated_keys=updated_keys,
        unchanged_keys=unchanged_keys,
        stale_translations_flagged=stale_flagged,
        qa_findings_created=qa_findings_created,
    )


@router.get("/parity", response_model=ProjectParityResponse)
async def get_catalog_parity(
    project_id: str,
    session: AsyncSession = Depends(get_db),
) -> ProjectParityResponse:
    """Compute per-locale parity coverage, staleness, and QA error blocker matrix."""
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
    open_errors = list(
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
    error_translation_ids = set(open_errors)

    target_locales = list(project.target_locales_json or [])
    locale_summaries = [
        to_parity_read(
            compute_locale_parity(loc, source_keys, translations, error_translation_ids)
        )
        for loc in target_locales
    ]

    tr_map: dict[tuple[str, str], TranslationEntry] = {
        (tr.source_key_id, tr.locale): tr for tr in translations
    }
    matrix: list[ParityMatrixRow] = []
    for sk in source_keys:
        statuses: dict[str, str] = {}
        stale_locales: list[str] = []
        qa_error_locales: list[str] = []
        for loc in target_locales:
            tr = tr_map.get((sk.id, loc))
            if tr is None or tr.status == "missing" or not tr.translated_text.strip():
                statuses[loc] = "missing"
            else:
                statuses[loc] = tr.status
                if tr.source_hash_at_translation != sk.source_hash:
                    stale_locales.append(loc)
                if tr.id in error_translation_ids:
                    qa_error_locales.append(loc)
        matrix.append(
            ParityMatrixRow(
                source_key_id=sk.id,
                key_name=sk.key_name,
                statuses=statuses,
                stale_locales=stale_locales,
                qa_error_locales=qa_error_locales,
            )
        )

    return ProjectParityResponse(
        project_id=project.id,
        source_locale=project.source_locale,
        total_source_keys=len(source_keys),
        locales=locale_summaries,
        matrix=matrix,
    )


@router.get("/entries", response_model=list[CatalogEntryRead])
async def list_catalog_entries(
    project_id: str,
    locale: str = Query(min_length=2),
    status_filter: str | None = Query(default=None, alias="status"),
    only_qa_errors: bool = False,
    only_stale: bool = False,
    search: str | None = None,
    session: AsyncSession = Depends(get_db),
) -> list[CatalogEntryRead]:
    """List source keys paired with translations and QA findings for a target locale."""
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
                select(TranslationEntry).where(
                    TranslationEntry.project_id == project.id,
                    TranslationEntry.locale == locale,
                )
            )
        ).scalars()
    )
    tr_by_key = {tr.source_key_id: tr for tr in translations}

    findings = list(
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
    for finding in findings:
        findings_by_tr.setdefault(finding.translation_id, []).append(finding)

    q = (search or "").strip().lower()
    entries: list[CatalogEntryRead] = []
    for sk in source_keys:
        tr = tr_by_key.get(sk.id)
        tr_findings = findings_by_tr.get(tr.id, []) if tr is not None else []
        derived_status = tr.status if tr is not None else "missing"
        is_stale = (
            tr is not None
            and tr.status != "missing"
            and tr.source_hash_at_translation != sk.source_hash
        )
        has_error = any(f.severity == "error" for f in tr_findings)

        if status_filter and derived_status != status_filter:
            continue
        if only_qa_errors and not has_error:
            continue
        if only_stale and not is_stale:
            continue
        if q:
            haystack = f"{sk.key_name} {sk.source_text} {tr.translated_text if tr else ''}".lower()
            if q not in haystack:
                continue

        entries.append(to_catalog_entry_read(sk, tr, tr_findings))

    return entries


@router.put("/entries/{source_key_id}/translations/{locale}", response_model=CatalogEntryRead)
async def upsert_translation(
    project_id: str,
    source_key_id: str,
    locale: str,
    payload: TranslationUpsertRequest,
    session: AsyncSession = Depends(get_db),
) -> CatalogEntryRead:
    """Save a manual translation edit, run deterministic QA + nuance checks, and persist."""
    project = await get_project_or_404(session, project_id)
    sk = (
        await session.execute(
            select(SourceKey).where(
                SourceKey.id == source_key_id,
                SourceKey.project_id == project.id,
            )
        )
    ).scalar_one_or_none()
    if sk is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source key not found.")

    tr = (
        await session.execute(
            select(TranslationEntry).where(
                TranslationEntry.source_key_id == sk.id,
                TranslationEntry.locale == locale,
            )
        )
    ).scalar_one_or_none()

    if tr is None:
        tr = TranslationEntry(
            project_id=project.id,
            source_key_id=sk.id,
            locale=locale,
            translated_text=payload.translated_text,
            status=payload.status,
            source_hash_at_translation=sk.source_hash,
            provider="human",
        )
        session.add(tr)
    else:
        tr.translated_text = payload.translated_text
        tr.status = payload.status
        tr.source_hash_at_translation = sk.source_hash
        tr.provider = "human"
    await session.flush()

    glossary_terms = await load_project_glossary(session, project.id)
    findings = await sync_translation_qa(
        session,
        project=project,
        source_key=sk,
        translation=tr,
        glossary_terms=glossary_terms,
    )

    await record_audit_event(
        session,
        project_id=project.id,
        actor=payload.actor,
        action="translation.updated",
        entity_type="translation",
        entity_id=tr.id,
        details={"key_name": sk.key_name, "locale": locale, "status": tr.status},
    )
    await session.commit()
    await session.refresh(tr)
    return to_catalog_entry_read(sk, tr, findings)


@router.post("/entries/{source_key_id}/translate", response_model=AiTranslateResponse)
async def ai_translate_entry(
    project_id: str,
    source_key_id: str,
    payload: AiTranslateRequest,
    session: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> AiTranslateResponse:
    """Generate a TM + glossary + LLM draft translation (never auto-approved)."""
    project = await get_project_or_404(session, project_id)
    sk = (
        await session.execute(
            select(SourceKey).where(
                SourceKey.id == source_key_id,
                SourceKey.project_id == project.id,
            )
        )
    ).scalar_one_or_none()
    if sk is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source key not found.")

    glossary_terms = await load_project_glossary(session, project.id)
    tm_matches = await search_tm_segments(
        session,
        project_id=project.id,
        source_text=sk.source_text,
        target_locale=payload.locale,
        min_score=0.5,
        limit=5,
        dimensions=settings.embedding_dimensions,
    )

    router_llm = LlmLocalizationRouter(settings)
    suggestion = await router_llm.suggest_translation(
        source_text=sk.source_text,
        source_locale=project.source_locale,
        target_locale=payload.locale,
        context=sk.context,
        glossary_terms=glossary_terms,
        tm_matches=tm_matches,
    )

    tr = (
        await session.execute(
            select(TranslationEntry).where(
                TranslationEntry.source_key_id == sk.id,
                TranslationEntry.locale == payload.locale,
            )
        )
    ).scalar_one_or_none()

    if tr is None:
        tr = TranslationEntry(
            project_id=project.id,
            source_key_id=sk.id,
            locale=payload.locale,
            translated_text=suggestion.translated_text,
            status="draft",
            source_hash_at_translation=sk.source_hash,
            provider=suggestion.provider_used,
            tm_match_score=suggestion.tm_match_score,
            cultural_notes_json=suggestion.cultural_notes,
        )
        session.add(tr)
    else:
        tr.translated_text = suggestion.translated_text
        tr.status = "draft"
        tr.source_hash_at_translation = sk.source_hash
        tr.provider = suggestion.provider_used
        tr.tm_match_score = suggestion.tm_match_score
        tr.cultural_notes_json = suggestion.cultural_notes
    await session.flush()

    findings = await sync_translation_qa(
        session,
        project=project,
        source_key=sk,
        translation=tr,
        glossary_terms=glossary_terms,
    )

    await record_audit_event(
        session,
        project_id=project.id,
        actor=payload.actor,
        action="translation.ai_drafted",
        entity_type="translation",
        entity_id=tr.id,
        details={
            "key_name": sk.key_name,
            "locale": payload.locale,
            "provider": suggestion.provider_used,
            "pii_redacted": suggestion.pii_redacted,
            "pii_redacted_count": suggestion.pii_redacted_count,
            "pii_redacted_types": suggestion.pii_redacted_types,
        },
    )
    await session.commit()
    await session.refresh(tr)

    return AiTranslateResponse(
        entry=to_catalog_entry_read(sk, tr, findings),
        provider_used=suggestion.provider_used,
        pii_redacted=suggestion.pii_redacted,
        pii_redacted_count=suggestion.pii_redacted_count,
        pii_redacted_types=suggestion.pii_redacted_types,
        tm_matches=[
            TmMatchRead(
                segment_id=m.segment_id,
                source_text=m.source_text,
                target_text=m.target_text,
                domain_tag=m.domain_tag,
                similarity_score=m.similarity_score,
                match_type=m.match_type,
                usage_count=m.usage_count,
            )
            for m in tm_matches
        ],
        cultural_notes=suggestion.cultural_notes,
        glossary_applied=suggestion.glossary_applied,
    )


@router.post("/translate-missing", response_model=BatchTranslateResponse)
async def batch_translate_missing(
    project_id: str,
    payload: BatchTranslateRequest,
    session: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> BatchTranslateResponse:
    """Batch draft missing (and optionally stale) translations for a target locale."""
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
    existing_tr = {
        tr.source_key_id: tr
        for tr in (
            await session.execute(
                select(TranslationEntry).where(
                    TranslationEntry.project_id == project.id,
                    TranslationEntry.locale == payload.locale,
                )
            )
        ).scalars()
    }
    glossary_terms = await load_project_glossary(session, project.id)
    router_llm = LlmLocalizationRouter(settings)

    providers_counter: Counter[str] = Counter()
    qa_created = 0
    updated_keys: list[str] = []

    for sk in source_keys:
        if len(updated_keys) >= payload.limit:
            break
        existing = existing_tr.get(sk.id)
        is_missing = (
            existing is None
            or existing.status == "missing"
            or not existing.translated_text.strip()
        )
        is_stale = (
            existing is not None
            and existing.status != "missing"
            and existing.source_hash_at_translation != sk.source_hash
        )
        if not (is_missing or (payload.include_stale and is_stale)):
            continue

        tm_matches = await search_tm_segments(
            session,
            project_id=project.id,
            source_text=sk.source_text,
            target_locale=payload.locale,
            min_score=0.5,
            limit=3,
            dimensions=settings.embedding_dimensions,
        )
        suggestion = await router_llm.suggest_translation(
            source_text=sk.source_text,
            source_locale=project.source_locale,
            target_locale=payload.locale,
            context=sk.context,
            glossary_terms=glossary_terms,
            tm_matches=tm_matches,
        )
        providers_counter[suggestion.provider_used] += 1

        if existing is None:
            tr = TranslationEntry(
                project_id=project.id,
                source_key_id=sk.id,
                locale=payload.locale,
                translated_text=suggestion.translated_text,
                status="draft",
                source_hash_at_translation=sk.source_hash,
                provider=suggestion.provider_used,
                tm_match_score=suggestion.tm_match_score,
                cultural_notes_json=suggestion.cultural_notes,
            )
            session.add(tr)
        else:
            existing.translated_text = suggestion.translated_text
            existing.status = "draft"
            existing.source_hash_at_translation = sk.source_hash
            existing.provider = suggestion.provider_used
            existing.tm_match_score = suggestion.tm_match_score
            existing.cultural_notes_json = suggestion.cultural_notes
            tr = existing
        await session.flush()

        findings = await sync_translation_qa(
            session,
            project=project,
            source_key=sk,
            translation=tr,
            glossary_terms=glossary_terms,
        )
        qa_created += len(findings)
        updated_keys.append(sk.key_name)

    await record_audit_event(
        session,
        project_id=project.id,
        actor=payload.actor,
        action="catalog.batch_ai_drafted",
        entity_type="catalog",
        entity_id=project.id,
        details={
            "locale": payload.locale,
            "processed_count": len(updated_keys),
            "providers_used": dict(providers_counter),
        },
    )
    await session.commit()

    return BatchTranslateResponse(
        locale=payload.locale,
        processed_count=len(updated_keys),
        providers_used=dict(providers_counter),
        qa_findings_created=qa_created,
        updated_key_names=updated_keys,
    )
