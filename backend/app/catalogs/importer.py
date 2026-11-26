from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.helpers import load_project_glossary
from app.catalogs.diff import compute_text_hash, extract_placeholders
from app.catalogs.formats import BundleFormat, parse_bundle
from app.models.localization import Project, SourceKey, TranslationEntry
from app.review.service import record_audit_event, sync_translation_qa
from app.schemas.localization import BundleImportResponse


async def apply_bundle_import(
    session: AsyncSession,
    *,
    project: Project,
    content: str,
    fmt: BundleFormat,
    locale: str | None,
    is_source: bool,
    actor: str,
    mark_approved: bool = False,
) -> BundleImportResponse:
    """Parse and import a source or target localization bundle, tracking diffs & QA."""
    parsed_entries = parse_bundle(content, fmt)

    resolved_locale = (locale or "").strip() or (
        project.source_locale
        if is_source
        else (project.target_locales_json[0] if project.target_locales_json else "")
    )
    if not resolved_locale:
        raise ValueError("A target locale must be specified when importing target translations.")

    existing_keys = list(
        (
            await session.execute(select(SourceKey).where(SourceKey.project_id == project.id))
        ).scalars()
    )
    key_by_name = {sk.key_name: sk for sk in existing_keys}
    glossary_terms = await load_project_glossary(session, project.id)

    added_keys: list[str] = []
    updated_keys: list[str] = []
    unchanged_keys: list[str] = []
    stale_flagged = 0
    qa_findings_created = 0

    if is_source:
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
                    bundle_format=fmt,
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
                existing.bundle_format = fmt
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
            target_status = "approved" if mark_approved else "draft"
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
        actor=actor,
        action="bundle.imported",
        entity_type="catalog",
        entity_id=project.id,
        details={
            "format": fmt,
            "is_source": is_source,
            "locale": resolved_locale,
            "added": len(added_keys),
            "updated": len(updated_keys),
            "stale_flagged": stale_flagged,
        },
    )
    await session.commit()

    return BundleImportResponse(
        project_id=project.id,
        format=fmt,
        is_source=is_source,
        locale=resolved_locale,
        parsed_count=len(parsed_entries),
        added_keys=added_keys,
        updated_keys=updated_keys,
        unchanged_keys=unchanged_keys,
        stale_translations_flagged=stale_flagged,
        qa_findings_created=qa_findings_created,
    )
