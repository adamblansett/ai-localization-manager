import hashlib
import re
from collections.abc import Sequence
from dataclasses import dataclass, field

from app.models.localization import SourceKey, TranslationEntry

_DOUBLE_BRACE_RE = re.compile(r"\{\{[^{}]+\}\}")
_DOLLAR_BRACE_RE = re.compile(r"\$\{[A-Za-z_][A-Za-z0-9_.-]*\}")
_PRINTF_NAMED_RE = re.compile(
    r"%\([A-Za-z_][A-Za-z0-9_]*\)[#0\- +]*\d*(?:\.\d+)?[diouxXeEfFgGcrs]"
)
_PRINTF_POS_RE = re.compile(
    r"(?<!%)%(?:\d+\$)?[#0\- +]*\d*(?:\.\d+)?[diouxXeEfFgGcrs]"
)
_ICU_PREFIX_RE = re.compile(
    r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*,\s*(plural|select|selectordinal)\s*,"
)


def compute_text_hash(text: str) -> str:
    """Return a deterministic SHA-256 hex digest for source change tracking."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _extract_balanced_single_braces(text: str, mask_ranges: list[tuple[int, int]]) -> list[str]:
    """Extract `{var}` placeholders and normalized `{var:plural}` ICU message signatures."""
    results: list[str] = []
    i = 0
    n = len(text)

    def _in_masked(pos: int) -> bool:
        return any(start <= pos < end for start, end in mask_ranges)

    while i < n:
        if _in_masked(i):
            i += 1
            continue
        if text[i] == "{" and not (i + 1 < n and text[i + 1] == "{"):
            depth = 1
            j = i + 1
            while j < n and depth > 0:
                if text[j] == "{":
                    depth += 1
                elif text[j] == "}":
                    depth -= 1
                j += 1
            if depth == 0:
                inner = text[i + 1 : j - 1]
                icu_match = _ICU_PREFIX_RE.match(inner)
                if icu_match:
                    var_name, icu_kind = icu_match.group(1), icu_match.group(2)
                    results.append(f"{{{var_name}:{icu_kind}}}")
                else:
                    results.append(text[i:j])
                i = j
                continue
        i += 1
    return results


def extract_placeholders(text: str) -> list[str]:
    """Extract i18n interpolation variables across ICU, Mustache, printf, and JS templates."""
    if not text:
        return []

    found: list[tuple[int, str]] = []
    masked_ranges: list[tuple[int, int]] = []

    for pattern in (_DOUBLE_BRACE_RE, _DOLLAR_BRACE_RE, _PRINTF_NAMED_RE, _PRINTF_POS_RE):
        for match in pattern.finditer(text):
            start, end = match.span()
            if any(m_start <= start < m_end for m_start, m_end in masked_ranges):
                continue
            masked_ranges.append((start, end))
            found.append((start, match.group(0)))

    # Extract balanced single-brace tokens outside masked spans
    single_tokens = _extract_balanced_single_braces(text, masked_ranges)
    # Sort pattern tokens in order, then append single-brace tokens preserving stable multiset
    ordered_patterns = [token for _, token in sorted(found, key=lambda item: item[0])]
    return ordered_patterns + single_tokens


@dataclass
class LocaleParitySummary:
    """Coverage, staleness, approval, and QA error summary for one target locale."""

    locale: str
    total_keys: int
    translated_keys: int
    approved_keys: int
    draft_keys: int
    in_review_keys: int
    rejected_keys: int
    missing_keys: int
    stale_keys: int
    orphan_keys: int
    qa_error_keys: int
    parity_percent: float
    approval_percent: float
    missing_key_names: list[str] = field(default_factory=list)
    stale_key_names: list[str] = field(default_factory=list)
    qa_error_key_names: list[str] = field(default_factory=list)


def compute_locale_parity(
    locale: str,
    source_keys: Sequence[SourceKey],
    translations: Sequence[TranslationEntry],
    error_translation_ids: set[str],
) -> LocaleParitySummary:
    """Compute translation parity, staleness, approval rate, and QA error blockers."""
    source_by_id = {sk.id: sk for sk in source_keys}
    locale_translations = [t for t in translations if t.locale == locale]
    by_source_id = {t.source_key_id: t for t in locale_translations}

    translated_keys = 0
    approved_keys = 0
    draft_keys = 0
    in_review_keys = 0
    rejected_keys = 0
    missing_key_names: list[str] = []
    stale_key_names: list[str] = []
    qa_error_key_names: list[str] = []

    for sk in source_keys:
        tr = by_source_id.get(sk.id)
        if tr is None or tr.status == "missing" or not tr.translated_text.strip():
            missing_key_names.append(sk.key_name)
            continue

        translated_keys += 1
        if tr.status == "approved":
            approved_keys += 1
        elif tr.status == "in_review":
            in_review_keys += 1
        elif tr.status == "rejected":
            rejected_keys += 1
        else:
            draft_keys += 1

        if tr.source_hash_at_translation != sk.source_hash:
            stale_key_names.append(sk.key_name)

        if tr.id in error_translation_ids:
            qa_error_key_names.append(sk.key_name)

    orphan_keys = sum(1 for tr in locale_translations if tr.source_key_id not in source_by_id)
    total_keys = len(source_keys)
    parity_percent = round((translated_keys / total_keys) * 100.0, 1) if total_keys > 0 else 0.0
    approval_percent = round((approved_keys / total_keys) * 100.0, 1) if total_keys > 0 else 0.0

    return LocaleParitySummary(
        locale=locale,
        total_keys=total_keys,
        translated_keys=translated_keys,
        approved_keys=approved_keys,
        draft_keys=draft_keys,
        in_review_keys=in_review_keys,
        rejected_keys=rejected_keys,
        missing_keys=len(missing_key_names),
        stale_keys=len(stale_key_names),
        orphan_keys=orphan_keys,
        qa_error_keys=len(qa_error_key_names),
        parity_percent=parity_percent,
        approval_percent=approval_percent,
        missing_key_names=missing_key_names,
        stale_key_names=stale_key_names,
        qa_error_key_names=qa_error_key_names,
    )
