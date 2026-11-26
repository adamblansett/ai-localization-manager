import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalogs.diff import compute_text_hash
from app.models.localization import GlossaryTerm, TmSegment
from app.tm_glossary.embeddings import (
    cosine_similarity,
    generate_embedding,
    lexical_similarity,
)


@dataclass
class TmMatchResult:
    """Ranked Translation Memory fuzzy or exact match."""

    segment_id: str
    source_text: str
    target_text: str
    domain_tag: str
    similarity_score: float
    match_type: Literal["exact", "high_fuzzy", "fuzzy"]
    usage_count: int


@dataclass
class GlossaryViolation:
    """Glossary or do-not-translate compliance violation."""

    term_id: str
    source_term: str
    target_term: str
    rule_code: str
    severity: Literal["error", "warning"]
    message: str
    suggestion: str | None = None


def _term_in_text(term: str, text: str, *, case_sensitive: bool) -> bool:
    clean = term.strip()
    if not clean or not text:
        return False
    flags = 0 if case_sensitive else re.IGNORECASE
    pattern = rf"(?<!\w){re.escape(clean)}(?!\w)"
    return bool(re.search(pattern, text, flags))


async def upsert_tm_segment(
    session: AsyncSession,
    *,
    project_id: str | None,
    source_locale: str,
    target_locale: str,
    source_text: str,
    target_text: str,
    domain_tag: str = "general",
    quality_score: float = 1.0,
    dimensions: int = 384,
) -> TmSegment:
    """Insert or update a Translation Memory segment with a fresh embedding vector."""
    clean_source = source_text.strip()
    clean_target = target_text.strip()
    source_hash = compute_text_hash(clean_source)
    embedding = generate_embedding(clean_source, dimensions=dimensions)

    stmt = select(TmSegment).where(
        TmSegment.source_locale == source_locale,
        TmSegment.target_locale == target_locale,
        TmSegment.source_hash == source_hash,
    )
    if project_id is None:
        stmt = stmt.where(TmSegment.project_id.is_(None))
    else:
        stmt = stmt.where(TmSegment.project_id == project_id)

    result = await session.execute(stmt)
    existing = result.scalar_one_or_none()
    if existing is not None:
        existing.target_text = clean_target
        existing.domain_tag = domain_tag
        existing.quality_score = quality_score
        existing.embedding = embedding
        existing.usage_count += 1
        await session.flush()
        return existing

    segment = TmSegment(
        project_id=project_id,
        source_locale=source_locale,
        target_locale=target_locale,
        source_text=clean_source,
        source_hash=source_hash,
        target_text=clean_target,
        domain_tag=domain_tag,
        embedding=embedding,
        usage_count=1,
        quality_score=quality_score,
    )
    session.add(segment)
    await session.flush()
    return segment


async def search_tm_segments(
    session: AsyncSession,
    *,
    project_id: str | None,
    source_text: str,
    target_locale: str,
    min_score: float = 0.55,
    limit: int = 5,
    dimensions: int = 384,
) -> list[TmMatchResult]:
    """Search Translation Memory using blended vector cosine and lexical similarity."""
    clean_query = " ".join(source_text.strip().split())
    if not clean_query:
        return []

    query_vec = generate_embedding(clean_query, dimensions=dimensions)

    stmt = select(TmSegment).where(TmSegment.target_locale == target_locale)
    if project_id is not None:
        stmt = stmt.where(
            or_(TmSegment.project_id == project_id, TmSegment.project_id.is_(None))
        )
    else:
        stmt = stmt.where(TmSegment.project_id.is_(None))

    bind = session.get_bind()
    if bind is not None and bind.dialect.name == "postgresql":
        cosine_dist = getattr(TmSegment.embedding, "cosine_distance", None)
        if callable(cosine_dist):
            stmt = stmt.order_by(cosine_dist(query_vec)).limit(max(limit * 4, 25))

    rows = (await session.execute(stmt)).scalars().all()
    matches: list[TmMatchResult] = []
    for seg in rows:
        clean_seg = " ".join(seg.source_text.strip().split())
        if clean_query.lower() == clean_seg.lower():
            score = 1.0
        else:
            cos_score = cosine_similarity(query_vec, seg.embedding)
            lex_score = lexical_similarity(clean_query, clean_seg)
            score = round(min(0.985, 0.65 * cos_score + 0.35 * lex_score), 4)

        if score < min_score:
            continue

        match_type: Literal["exact", "high_fuzzy", "fuzzy"]
        if score >= 0.99:
            match_type = "exact"
        elif score >= 0.82:
            match_type = "high_fuzzy"
        else:
            match_type = "fuzzy"

        matches.append(
            TmMatchResult(
                segment_id=seg.id,
                source_text=seg.source_text,
                target_text=seg.target_text,
                domain_tag=seg.domain_tag,
                similarity_score=round(score, 4),
                match_type=match_type,
                usage_count=seg.usage_count,
            )
        )

    matches.sort(key=lambda item: (item.similarity_score, item.usage_count), reverse=True)
    return matches[:limit]


def check_glossary_compliance(
    source_text: str,
    target_text: str,
    target_locale: str,
    terms: Sequence[GlossaryTerm],
) -> list[GlossaryViolation]:
    """Verify strict glossary and do-not-translate compliance on a translated string."""
    violations: list[GlossaryViolation] = []
    normalized_locale = target_locale.strip().lower()

    for term in terms:
        if (
            term.target_locale not in (None, "", "*")
            and term.target_locale.strip().lower() != normalized_locale
        ):
            continue

        if not _term_in_text(term.source_term, source_text, case_sensitive=term.case_sensitive):
            continue

        if term.do_not_translate:
            if not _term_in_text(
                term.source_term, target_text, case_sensitive=term.case_sensitive
            ):
                violations.append(
                    GlossaryViolation(
                        term_id=term.id,
                        source_term=term.source_term,
                        target_term=term.source_term,
                        rule_code="dnt_violation",
                        severity="error",
                        message=(
                            f"Do-not-translate term '{term.source_term}' must be preserved "
                            "verbatim in the translation."
                        ),
                        suggestion=f"Keep '{term.source_term}' untranslated.",
                    )
                )
        elif term.target_term.strip() and not _term_in_text(
            term.target_term, target_text, case_sensitive=term.case_sensitive
        ):
            violations.append(
                GlossaryViolation(
                    term_id=term.id,
                    source_term=term.source_term,
                    target_term=term.target_term,
                    rule_code="glossary_violation",
                    severity="warning",
                    message=(
                        f"Glossary term '{term.source_term}' should be translated as "
                        f"'{term.target_term}' for {target_locale}."
                    ),
                    suggestion=f"Use approved term '{term.target_term}'.",
                )
            )

        for forbidden in term.forbidden_variants_json or []:
            clean_forbidden = forbidden.strip()
            if clean_forbidden and _term_in_text(
                clean_forbidden, target_text, case_sensitive=False
            ):
                preferred = term.source_term if term.do_not_translate else term.target_term
                violations.append(
                    GlossaryViolation(
                        term_id=term.id,
                        source_term=term.source_term,
                        target_term=preferred,
                        rule_code="forbidden_term",
                        severity="error",
                        message=(
                            f"Forbidden variant '{clean_forbidden}' used instead of "
                            f"approved term '{preferred}'."
                        ),
                        suggestion=f"Replace '{clean_forbidden}' with '{preferred}'.",
                    )
                )

    return violations
