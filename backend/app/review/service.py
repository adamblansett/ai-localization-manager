from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalogs.diff import (
    LocaleParitySummary,
    compute_locale_parity,
    compute_text_hash,
    extract_placeholders,
)
from app.core.metrics import metrics_registry
from app.models.localization import (
    AuditEvent,
    GlossaryTerm,
    Project,
    QaFinding,
    SourceKey,
    TranslationEntry,
)
from app.qa_checks.engine import run_deterministic_qa
from app.qa_checks.nuance import run_cultural_nuance_checks
from app.tm_glossary.service import upsert_tm_segment


@dataclass
class CiGateResult:
    """Release-readiness CI gate evaluation across target locales."""

    passed: bool
    exit_code: int
    locales: list[LocaleParitySummary] = field(default_factory=list)
    blocking_issues: list[dict[str, Any]] = field(default_factory=list)


async def record_audit_event(
    session: AsyncSession,
    *,
    project_id: str | None,
    actor: str,
    action: str,
    entity_type: str,
    entity_id: str,
    details: dict[str, Any] | None = None,
) -> AuditEvent:
    """Append an immutable audit trail event to the database session."""
    event = AuditEvent(
        project_id=project_id,
        actor=actor.strip() or "system",
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        details_json=details or {},
    )
    session.add(event)
    await session.flush()
    return event


async def sync_translation_qa(
    session: AsyncSession,
    *,
    project: Project,
    source_key: SourceKey,
    translation: TranslationEntry,
    glossary_terms: Sequence[GlossaryTerm],
    include_nuance: bool = True,
) -> list[QaFinding]:
    """Recompute and persist QA & nuance findings for a single translation entry."""
    await session.execute(
        delete(QaFinding).where(
            QaFinding.translation_id == translation.id,
            QaFinding.resolved.is_(False),
        )
    )

    if translation.status == "missing":
        await session.flush()
        return []

    issues = run_deterministic_qa(
        source_key.source_text,
        translation.translated_text,
        project.source_locale,
        translation.locale,
        max_length=source_key.max_length,
        glossary_terms=glossary_terms,
    )
    if include_nuance and translation.translated_text.strip():
        issues.extend(
            run_cultural_nuance_checks(
                source_key.source_text,
                translation.translated_text,
                project.source_locale,
                translation.locale,
            )
        )

    persisted: list[QaFinding] = []
    for issue in issues:
        finding = QaFinding(
            project_id=project.id,
            translation_id=translation.id,
            rule_code=issue.rule_code,
            category=issue.category,
            severity=issue.severity,
            message=issue.message,
            suggestion=issue.suggestion,
            resolved=False,
        )
        session.add(finding)
        persisted.append(finding)

    if persisted:
        metrics_registry.record_qa_findings([f.severity for f in persisted])
    await session.flush()
    return persisted


def evaluate_ci_gate(
    *,
    project: Project,
    source_keys: Sequence[SourceKey],
    translations: Sequence[TranslationEntry],
    error_translation_ids: set[str],
    locales: list[str] | None = None,
    fail_on_missing: bool = True,
    fail_on_stale: bool = True,
    fail_on_qa_errors: bool = True,
    require_approved: bool = False,
) -> CiGateResult:
    """Evaluate release readiness across target locales for CI/CD missing-key gates."""
    target_locales = locales if locales else list(project.target_locales_json or [])
    summaries: list[LocaleParitySummary] = []
    blocking: list[dict[str, Any]] = []

    translations_by_locale_and_key: dict[tuple[str, str], TranslationEntry] = {
        (t.locale, t.source_key_id): t for t in translations
    }

    for loc in target_locales:
        summary = compute_locale_parity(loc, source_keys, translations, error_translation_ids)
        summaries.append(summary)

        if summary.total_keys == 0:
            blocking.append(
                {
                    "locale": loc,
                    "type": "empty_catalog",
                    "count": 0,
                    "message": "Project has no source keys imported.",
                    "keys": [],
                }
            )
            continue

        if fail_on_missing and summary.missing_keys > 0:
            blocking.append(
                {
                    "locale": loc,
                    "type": "missing_keys",
                    "count": summary.missing_keys,
                    "message": (
                        f"{summary.missing_keys} source key(s) missing translation in {loc}."
                    ),
                    "keys": summary.missing_key_names,
                }
            )
        if fail_on_stale and summary.stale_keys > 0:
            blocking.append(
                {
                    "locale": loc,
                    "type": "stale_keys",
                    "count": summary.stale_keys,
                    "message": (
                        f"{summary.stale_keys} translation(s) stale after source change in {loc}."
                    ),
                    "keys": summary.stale_key_names,
                }
            )
        if fail_on_qa_errors and summary.qa_error_keys > 0:
            blocking.append(
                {
                    "locale": loc,
                    "type": "qa_errors",
                    "count": summary.qa_error_keys,
                    "message": (
                        f"{summary.qa_error_keys} translation(s) have unresolved QA errors "
                        f"in {loc}."
                    ),
                    "keys": summary.qa_error_key_names,
                }
            )
        if require_approved and summary.approved_keys < summary.total_keys:
            unapproved = [
                sk.key_name
                for sk in source_keys
                if (
                    (tr := translations_by_locale_and_key.get((loc, sk.id))) is None
                    or tr.status != "approved"
                )
            ]
            blocking.append(
                {
                    "locale": loc,
                    "type": "unapproved_keys",
                    "count": len(unapproved),
                    "message": f"{len(unapproved)} translation(s) lack linguist approval in {loc}.",
                    "keys": unapproved,
                }
            )

    passed = len(blocking) == 0 and len(target_locales) > 0
    return CiGateResult(
        passed=passed,
        exit_code=0 if passed else 1,
        locales=summaries,
        blocking_issues=blocking,
    )


async def seed_demo_project(session: AsyncSession) -> Project:
    """Idempotently seed a rich demo localization project for immediate inspection."""
    existing = (
        await session.execute(select(Project).where(Project.slug == "global-saas-platform"))
    ).scalar_one_or_none()
    if existing is not None:
        return existing

    project = Project(
        slug="global-saas-platform",
        name="Global SaaS Platform",
        description=(
            "Multi-locale product UI, billing, onboarding, and release documentation "
            "demonstrating asset sync, TM fuzzy matching, glossary enforcement, and QA gates."
        ),
        source_locale="en-US",
        target_locales_json=["es-MX", "de-DE", "ja-JP", "ar-SA"],
        default_format="json",
    )
    session.add(project)
    await session.flush()

    raw_keys: list[tuple[str, str, str | None, int | None]] = [
        ("nav.dashboard", "Dashboard", "Primary sidebar navigation item", 20),
        (
            "auth.welcome_banner",
            "Welcome back, {user_name}! You have {count} unread alerts.",
            "Post-login dashboard greeting",
            None,
        ),
        ("cta.save_changes", "Save changes", "Primary form submit button", 24),
        (
            "workspace.open_prompt",
            "Open your <strong>Antigravity</strong> workspace to review active tasks.",
            "Workspace onboarding callout with inline bold tag",
            None,
        ),
        (
            "billing.invoice_total",
            "Your invoice total of $1,250.00 is due on 04/15/2026.",
            "Billing summary banner",
            None,
        ),
        (
            "billing.seat_count",
            "{count, plural, one {# seat active} other {# seats active}}",
            "ICU plural seat counter",
            None,
        ),
        (
            "onboarding.step_help",
            "Touch base with your team admin at {support_email} to hit the ground running.",
            "Idiom-heavy onboarding tip",
            None,
        ),
        (
            "security.mfa_notice",
            "Two-factor authentication keeps your Antigravity account secure.",
            "Security banner",
            None,
        ),
        (
            "release.export_ready",
            "Bundle export for {locale} completed in {duration_ms}ms.",
            "CLI/UI export toast notification",
            None,
        ),
        (
            "errors.permission_denied",
            "You do not have permission to approve this release.",
            "RBAC authorization alert",
            None,
        ),
    ]

    key_map: dict[str, SourceKey] = {}
    for key_name, text, ctx, max_len in raw_keys:
        sk = SourceKey(
            project_id=project.id,
            key_name=key_name,
            source_text=text,
            source_hash=compute_text_hash(text),
            context=ctx,
            max_length=max_len,
            bundle_format="json",
            metadata_json={"seeded": True},
            placeholders_json=extract_placeholders(text),
        )
        session.add(sk)
        key_map[key_name] = sk
    await session.flush()

    glossary_specs: list[tuple[str, str | None, str, bool, bool, list[str], str]] = [
        (
            "Antigravity",
            "*",
            "Antigravity",
            True,
            True,
            [],
            "Product brand name — never translate or transliterate.",
        ),
        (
            "Workspace",
            "es-MX",
            "espacio de trabajo",
            False,
            False,
            ["espacio laboral", "área de oficio"],
            "Standard product terminology for Latin American Spanish.",
        ),
        (
            "Workspace",
            "de-DE",
            "Arbeitsbereich",
            False,
            False,
            ["Arbeitsraum"],
            "Consistent B2B enterprise German term.",
        ),
        (
            "Workspace",
            "ja-JP",
            "ワークスペース",
            False,
            False,
            [],
            "Standard katakana product term.",
        ),
        (
            "Invoice",
            "de-DE",
            "Rechnung",
            False,
            False,
            [],
            "Standard German accounting noun.",
        ),
    ]
    glossary_terms: list[GlossaryTerm] = []
    for src_t, loc_t, tgt_t, dnt, cs, forbidden, notes in glossary_specs:
        gt = GlossaryTerm(
            project_id=project.id,
            source_term=src_t,
            target_locale=loc_t,
            target_term=tgt_t,
            do_not_translate=dnt,
            case_sensitive=cs,
            forbidden_variants_json=forbidden,
            notes=notes,
        )
        session.add(gt)
        glossary_terms.append(gt)
    await session.flush()

    tm_seeds = [
        ("es-MX", "Dashboard", "Panel principal", "navigation"),
        ("es-MX", "Save changes", "Guardar cambios", "actions"),
        (
            "es-MX",
            "Two-factor authentication keeps your Antigravity account secure.",
            "La autenticación de dos factores mantiene segura tu cuenta de Antigravity.",
            "security",
        ),
        ("de-DE", "Save changes", "Änderungen speichern", "actions"),
        ("de-DE", "Dashboard", "Dashboard", "navigation"),
        (
            "ja-JP",
            "Save changes",
            "変更を保存",
            "actions",
        ),
    ]
    for tgt_loc, src_txt, tgt_txt, domain in tm_seeds:
        await upsert_tm_segment(
            session,
            project_id=project.id,
            source_locale="en-US",
            target_locale=tgt_loc,
            source_text=src_txt,
            target_text=tgt_txt,
            domain_tag=domain,
        )

    now = datetime.now(UTC)
    # Seeded translations with deliberate QA / stale / missing scenarios
    seeded_translations: list[tuple[str, str, str, str, str, str | None]] = [
        # es-MX
        ("es-MX", "nav.dashboard", "Panel principal", "approved", "human", None),
        (
            "es-MX",
            "auth.welcome_banner",
            "¡Bienvenido de nuevo, {user_name}! Tienes alertas sin leer.",
            "draft",
            "mock",
            None,  # Missing {count} placeholder
        ),
        (
            "es-MX",
            "cta.save_changes",
            "Guardar cambios",
            "draft",
            "tm_exact",
            "stale-hash-v1",  # Stale source hash
        ),
        (
            "es-MX",
            "workspace.open_prompt",
            "Abre tu <strong>Antigravity</strong> espacio laboral para revisar tareas.",
            "in_review",
            "mock",
            None,  # Forbidden variant 'espacio laboral'
        ),
        (
            "es-MX",
            "billing.invoice_total",
            "El total de tu factura de 1.250,00 USD vence el 15/04/2026.",
            "approved",
            "human",
            None,
        ),
        (
            "es-MX",
            "billing.seat_count",
            "{count, plural, one {# puesto activo} other {# puestos activos}}",
            "approved",
            "human",
            None,
        ),
        (
            "es-MX",
            "security.mfa_notice",
            "La autenticación de dos factores mantiene segura tu cuenta de Antigravity.",
            "approved",
            "human",
            None,
        ),
        (
            "es-MX",
            "errors.permission_denied",
            "No tienes permiso para aprobar esta versión.",
            "approved",
            "human",
            None,
        ),
        # de-DE
        ("de-DE", "nav.dashboard", "Dashboard", "approved", "human", None),
        (
            "de-DE",
            "auth.welcome_banner",
            "Willkommen zurück, {user_name}! Sie haben {count} ungelesene Benachrichtigungen.",
            "approved",
            "human",
            None,
        ),
        ("de-DE", "cta.save_changes", "Änderungen speichern", "approved", "human", None),
        (
            "de-DE",
            "workspace.open_prompt",
            (
                "Öffnen Sie Ihren <strong>Antigravity</strong> Arbeitsbereich, "
                "um aktive Aufgaben zu prüfen."
            ),
            "approved",
            "human",
            None,
        ),
        (
            "de-DE",
            "billing.invoice_total",
            "Ihr Rechnungsbetrag von $1,250.00 ist am 04/15/2026 fällig. Du kannst jetzt zahlen.",
            "draft",
            "mock",
            None,  # Register mix + US date + US currency
        ),
        (
            "de-DE",
            "security.mfa_notice",
            "Die Zwei-Faktor-Authentifizierung schützt Ihr Antigravity-Konto.",
            "in_review",
            "mock",
            None,
        ),
        # ja-JP (partial parity)
        ("ja-JP", "nav.dashboard", "ダッシュボード", "approved", "human", None),
        ("ja-JP", "cta.save_changes", "変更を保存", "approved", "human", None),
        (
            "ja-JP",
            "workspace.open_prompt",
            "<strong>Antigravity</strong> ワークスペースを開いて有効なタスクを確認してください。",
            "in_review",
            "mock",
            None,
        ),
        (
            "ja-JP",
            "security.mfa_notice",
            "2要素認証により Antigravity アカウントは安全に保たれます。",
            "approved",
            "human",
            None,
        ),
        # ar-SA (RTL isolation check)
        ("ar-SA", "nav.dashboard", "لوحة التحكم", "approved", "human", None),
        ("ar-SA", "cta.save_changes", "حفظ التغييرات", "approved", "human", None),
        (
            "ar-SA",
            "release.export_ready",
            "اكتمل تصدير الحزمة للغة {locale} خلال {duration_ms} مللي ثانية.",
            "draft",
            "mock",
            None,  # Missing BiDi isolate markers around {locale} / {duration_ms}
        ),
        (
            "ar-SA",
            "security.mfa_notice",
            "تحافظ المصادقة الثنائية على أمان حساب \u2068Antigravity\u2069 الخاص بك.",
            "approved",
            "human",
            None,
        ),
    ]

    for loc, key_name, tgt_text, status, provider, hash_override in seeded_translations:
        sk = key_map[key_name]
        tr = TranslationEntry(
            project_id=project.id,
            source_key_id=sk.id,
            locale=loc,
            translated_text=tgt_text,
            status=status,
            source_hash_at_translation=hash_override or sk.source_hash,
            provider=provider,
            reviewer="Elena Vance (Lead Linguist)" if status == "approved" else None,
            reviewed_at=now if status == "approved" else None,
            review_comment="Approved for production release." if status == "approved" else None,
        )
        session.add(tr)
        await session.flush()
        await sync_translation_qa(
            session,
            project=project,
            source_key=sk,
            translation=tr,
            glossary_terms=glossary_terms,
        )

    await record_audit_event(
        session,
        project_id=project.id,
        actor="system",
        action="project.seeded",
        entity_type="project",
        entity_id=project.id,
        details={
            "slug": project.slug,
            "source_keys": len(key_map),
            "target_locales": project.target_locales_json,
        },
    )
    await record_audit_event(
        session,
        project_id=project.id,
        actor="Elena Vance",
        action="translation.approved",
        entity_type="project",
        entity_id=project.id,
        details={
            "note": (
                "Initial baseline translations signed off across es-MX, de-DE, ja-JP, ar-SA."
            )
        },
    )
    await session.commit()
    return project
