import re
from dataclasses import dataclass, field

_PLACEHOLDER_MASK_RE = re.compile(
    r"\{\{[^{}]+\}\}|\$\{[A-Za-z_][A-Za-z0-9_.-]*\}|%\([A-Za-z_][A-Za-z0-9_]*\)[a-zA-Z]|\{[^{}]+\}"
)

_PII_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "API_KEY",
        re.compile(
            r"\b(?:sk-[A-Za-z0-9]{16,}|AIza[0-9A-Za-z\-_]{20,}|ghp_[A-Za-z0-9]{20,})"
            r"|Bearer\s+[A-Za-z0-9._\-]{16,}\b"
        ),
    ),
    ("SSN", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
    (
        "CREDIT_CARD",
        re.compile(r"\b(?:\d{4}[-\s]?){3}\d{4}\b|\b\d{13,19}\b"),
    ),
    (
        "EMAIL",
        re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b"),
    ),
    (
        "PHONE",
        re.compile(
            r"(?<!\w)(?:\+?\d{1,3}[\s.\-]?)?(?:\(\d{3}\)|\d{3})[\s.\-]\d{3}[\s.\-]\d{4}(?!\w)"
        ),
    ),
    (
        "IPV4",
        re.compile(
            r"\b(?:(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)\.){3}"
            r"(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)\b"
        ),
    ),
]


@dataclass
class PiiRedactionResult:
    """Result of reversible PII scrubbing prior to outbound cloud LLM calls."""

    redacted_text: str
    mapping: dict[str, str] = field(default_factory=dict)
    redacted_count: int = 0
    redacted_types: list[str] = field(default_factory=list)


def redact_pii(text: str) -> PiiRedactionResult:
    """Scrub sensitive PII/secrets into reversible tokens while keeping i18n placeholders."""
    if not text:
        return PiiRedactionResult(redacted_text=text)

    # Temporarily shield i18n placeholders so `{email}` or `{{user_id}}` are untouched
    shield_map: dict[str, str] = {}
    shielded_idx = 0

    def _shield_match(match: re.Match[str]) -> str:
        nonlocal shielded_idx
        token = f"__I18N_SHIELD_{shielded_idx}__"
        shielded_idx += 1
        shield_map[token] = match.group(0)
        return token

    working = _PLACEHOLDER_MASK_RE.sub(_shield_match, text)

    mapping: dict[str, str] = {}
    reverse_lookup: dict[str, str] = {}
    counters: dict[str, int] = {}
    types_seen: list[str] = []
    redacted_count = 0

    for pii_type, pattern in _PII_PATTERNS:

        def _replace(match: re.Match[str], kind: str = pii_type) -> str:
            nonlocal redacted_count
            raw = match.group(0)
            if raw.startswith("__I18N_SHIELD_") or raw.startswith("[PII_"):
                return raw
            existing = reverse_lookup.get(raw)
            if existing is not None:
                redacted_count += 1
                return existing
            count = counters.get(kind, 0) + 1
            counters[kind] = count
            token = f"[PII_{kind}_{count}]"
            mapping[token] = raw
            reverse_lookup[raw] = token
            if kind not in types_seen:
                types_seen.append(kind)
            redacted_count += 1
            return token

        working = pattern.sub(_replace, working)

    for shield_tok, original_placeholder in shield_map.items():
        working = working.replace(shield_tok, original_placeholder)

    return PiiRedactionResult(
        redacted_text=working,
        mapping=mapping,
        redacted_count=redacted_count,
        redacted_types=types_seen,
    )


def restore_pii(text: str, mapping: dict[str, str]) -> str:
    """Restore reversible `[PII_*]` tokens after receiving a cloud LLM response."""
    if not text or not mapping:
        return text
    restored = text
    for token, original in mapping.items():
        restored = restored.replace(token, original)
    return restored
