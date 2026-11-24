import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from app.catalogs.diff import extract_placeholders
from app.models.localization import GlossaryTerm
from app.tm_glossary.service import check_glossary_compliance

RTL_LOCALE_PREFIXES: tuple[str, ...] = ("ar", "he", "fa", "ur")

_HTML_TAG_RE = re.compile(r"<(/?)([a-zA-Z][a-zA-Z0-9-]*)(?:\s+[^>]*?)?(/?)>")
_MARKDOWN_LINK_RE = re.compile(r"\[[^\]]+\]\([^)]+\)")
_CODE_SPAN_RE = re.compile(r"`[^`]+`")
_URL_RE = re.compile(r"https?://\S+")
_ALPHA_WORD_RE = re.compile(r"[A-Za-z]{2,}")

_EXPANSION_FACTORS: dict[str, float] = {
    "de": 1.55,
    "es": 1.55,
    "fr": 1.55,
    "pt": 1.55,
    "it": 1.55,
    "ja": 1.25,
    "zh": 1.25,
    "ko": 1.3,
}

_BIDI_EMBED_PUSH = {"\u202a", "\u202b", "\u202d", "\u202e"}
_BIDI_EMBED_POP = "\u202c"
_BIDI_ISOLATE_PUSH = {"\u2066", "\u2067", "\u2068"}
_BIDI_ISOLATE_POP = "\u2069"
_ISOLATE_OR_MARK_CHARS = {"\u2066", "\u2067", "\u2068", "\u200e", "\u200f"}


@dataclass
class QaIssue:
    """Deterministic QA, glossary, or cultural nuance diagnostic finding."""

    rule_code: str
    category: str
    severity: Literal["error", "warning", "info"]
    message: str
    suggestion: str | None = None


def _extract_tag_signatures(text: str) -> Counter[str]:
    tags: list[str] = []
    for match in _HTML_TAG_RE.finditer(text):
        closing, name, self_closing = match.groups()
        name_lower = name.lower()
        if closing:
            tags.append(f"</{name_lower}>")
        elif self_closing:
            tags.append(f"<{name_lower}/>")
        else:
            tags.append(f"<{name_lower}>")
    return Counter(tags)


def _check_bidi_balance(text: str) -> bool:
    embed_depth = 0
    isolate_depth = 0
    for ch in text:
        if ch in _BIDI_EMBED_PUSH:
            embed_depth += 1
        elif ch == _BIDI_EMBED_POP:
            if embed_depth == 0:
                return False
            embed_depth -= 1
        elif ch in _BIDI_ISOLATE_PUSH:
            isolate_depth += 1
        elif ch == _BIDI_ISOLATE_POP:
            if isolate_depth == 0:
                return False
            isolate_depth -= 1
    return embed_depth == 0 and isolate_depth == 0


def _has_unisolated_ltr_tokens_in_rtl(text: str) -> list[str]:
    """Return Latin placeholders or URLs in RTL text lacking BiDi isolate markers."""
    unisolated: list[str] = []
    # Find spans of placeholders and URLs
    token_spans: list[tuple[int, int, str]] = []
    for ph in extract_placeholders(text):
        start = 0
        while True:
            idx = text.find(ph, start)
            if idx == -1:
                break
            token_spans.append((idx, idx + len(ph), ph))
            start = idx + len(ph)

    for url_match in _URL_RE.finditer(text):
        token_spans.append((url_match.start(), url_match.end(), url_match.group(0)))

    for start, end, token in token_spans:
        prev_char = text[start - 1] if start > 0 else ""
        next_char = text[end] if end < len(text) else ""
        wrapped_with_isolate = (
            prev_char in _BIDI_ISOLATE_PUSH and next_char == _BIDI_ISOLATE_POP
        )
        has_adjacent_mark = (
            prev_char in _ISOLATE_OR_MARK_CHARS or next_char in _ISOLATE_OR_MARK_CHARS
        )
        if not (wrapped_with_isolate or has_adjacent_mark) and token not in unisolated:
            unisolated.append(token)
    return unisolated


def run_deterministic_qa(
    source_text: str,
    target_text: str,
    source_locale: str,
    target_locale: str,
    *,
    max_length: int | None = None,
    glossary_terms: Sequence[GlossaryTerm] = (),
) -> list[QaIssue]:
    """Execute deterministic placeholder, tag, length, RTL, and glossary QA checks."""
    issues: list[QaIssue] = []

    if not target_text or not target_text.strip():
        issues.append(
            QaIssue(
                rule_code="empty_translation",
                category="integrity",
                severity="error",
                message="Translation text is empty.",
                suggestion="Provide a localized translation matching the source key.",
            )
        )
        return issues

    # 1. Placeholder multiset parity
    src_ph = Counter(extract_placeholders(source_text))
    tgt_ph = Counter(extract_placeholders(target_text))
    if src_ph != tgt_ph:
        missing = list((src_ph - tgt_ph).elements())
        extra = list((tgt_ph - src_ph).elements())
        parts: list[str] = []
        if missing:
            parts.append(f"missing {missing}")
        if extra:
            parts.append(f"unexpected {extra}")
        issues.append(
            QaIssue(
                rule_code="placeholder_mismatch",
                category="placeholder",
                severity="error",
                message=f"Placeholder mismatch between source and target ({'; '.join(parts)}).",
                suggestion=(
                    f"Preserve exact source placeholders: {', '.join(src_ph.elements()) or 'none'}."
                ),
            )
        )

    # 2. Inline HTML / XML tag and Markdown structural parity
    src_tags = _extract_tag_signatures(source_text)
    tgt_tags = _extract_tag_signatures(target_text)
    if src_tags != tgt_tags:
        missing_tags = list((src_tags - tgt_tags).elements())
        extra_tags = list((tgt_tags - src_tags).elements())
        issues.append(
            QaIssue(
                rule_code="tag_mismatch",
                category="tag",
                severity="error",
                message=(
                    f"Inline HTML/XML tag mismatch (missing={missing_tags}, extra={extra_tags})."
                ),
                suggestion="Keep all inline markup tags balanced and matching the source string.",
            )
        )

    src_code_count = len(_CODE_SPAN_RE.findall(source_text))
    tgt_code_count = len(_CODE_SPAN_RE.findall(target_text))
    src_link_count = len(_MARKDOWN_LINK_RE.findall(source_text))
    tgt_link_count = len(_MARKDOWN_LINK_RE.findall(target_text))
    if src_code_count != tgt_code_count or src_link_count != tgt_link_count:
        issues.append(
            QaIssue(
                rule_code="tag_mismatch",
                category="tag",
                severity="error",
                message=(
                    "Markdown inline code or link structure count differs from source "
                    f"(code {src_code_count}->{tgt_code_count}, "
                    f"links {src_link_count}->{tgt_link_count})."
                ),
                suggestion="Preserve backtick code spans and `[text](url)` markdown links.",
            )
        )

    # 3. Explicit max_length enforcement & locale expansion warning
    if max_length is not None and len(target_text) > max_length:
        issues.append(
            QaIssue(
                rule_code="max_length_exceeded",
                category="length",
                severity="error",
                message=(
                    f"Translation length ({len(target_text)} chars) exceeds max_length "
                    f"({max_length} chars)."
                ),
                suggestion=f"Shorten copy by at least {len(target_text) - max_length} characters.",
            )
        )

    src_len = len(source_text.strip())
    tgt_len = len(target_text.strip())
    if src_len >= 12:
        lang = target_locale.split("-")[0].lower()
        factor = _EXPANSION_FACTORS.get(lang, 1.45)
        if tgt_len > int(src_len * factor):
            issues.append(
                QaIssue(
                    rule_code="length_expansion_warning",
                    category="length",
                    severity="warning",
                    message=(
                        f"Translation expanded to {tgt_len} chars ({tgt_len / src_len:.2f}x source "
                        f"length), exceeding {factor:.2f}x budget for {target_locale}."
                    ),
                    suggestion="Consider tighter phrasing to prevent UI truncation or wrapping.",
                )
            )

    # 4. Leading/trailing newline & whitespace parity
    if source_text.startswith("\n") != target_text.startswith("\n") or source_text.endswith(
        "\n"
    ) != target_text.endswith("\n"):
        issues.append(
            QaIssue(
                rule_code="whitespace_mismatch",
                category="integrity",
                severity="warning",
                message="Leading or trailing newline mismatch with source text.",
                suggestion="Match leading and trailing newline characters from the source string.",
            )
        )

    # 5. Untranslated copy check (ignoring DNT-only segments)
    if source_locale[:2].lower() != target_locale[:2].lower():
        alpha_words = _ALPHA_WORD_RE.findall(source_text)
        if len(alpha_words) >= 2 and source_text.strip().lower() == target_text.strip().lower():
            dnt_terms = {
                t.source_term.lower() for t in glossary_terms if t.do_not_translate
            }
            if not all(w.lower() in dnt_terms for w in alpha_words):
                issues.append(
                    QaIssue(
                        rule_code="untranslated_copy",
                        category="integrity",
                        severity="warning",
                        message="Target text appears identical to the source string.",
                        suggestion=f"Translate copy into {target_locale} or verify DNT rules.",
                    )
                )

    # 6. RTL / BiDi validation for RTL locales
    if target_locale.strip().lower().startswith(RTL_LOCALE_PREFIXES):
        if not _check_bidi_balance(target_text):
            issues.append(
                QaIssue(
                    rule_code="rtl_bidi_unbalanced",
                    category="rtl",
                    severity="error",
                    message="Unbalanced Unicode BiDi embedding or isolate control characters.",
                    suggestion=(
                        "Ensure every directional isolate/embedding has a matching closing mark."
                    ),
                )
            )
        unisolated = _has_unisolated_ltr_tokens_in_rtl(target_text)
        if unisolated:
            issues.append(
                QaIssue(
                    rule_code="rtl_placeholder_isolation",
                    category="rtl",
                    severity="warning",
                    message=(
                        "Embedded Latin placeholders/URLs in RTL text lack BiDi isolates: "
                        f"{', '.join(unisolated)}."
                    ),
                    suggestion=(
                        "Wrap embedded placeholders/URLs in First Strong Isolate markers "
                        "(\\u2068...\\u2069)."
                    ),
                )
            )

    # 7. Strict glossary & DNT checks
    for violation in check_glossary_compliance(
        source_text, target_text, target_locale, glossary_terms
    ):
        issues.append(
            QaIssue(
                rule_code=violation.rule_code,
                category="glossary",
                severity=violation.severity,
                message=violation.message,
                suggestion=violation.suggestion,
            )
        )

    return issues
