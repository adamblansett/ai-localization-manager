import re

from app.qa_checks.engine import QaIssue

_US_DATE_RE = re.compile(
    r"\b(?:0?[1-9]|1[0-2])/(?:0?[1-9]|[12]\d|3[01])/(?:19|20)\d{2}\b"
)
_US_CURRENCY_RE = re.compile(r"\$\s?\d{1,3}(?:,\d{3})+(?:\.\d{2})?|\$\s?\d+\.\d{2}\b")
_FR_PUNCT_SPACE_RE = re.compile(r"[^\s\u00a0\u202f][?!;:]")

_ES_INFORMAL_RE = re.compile(
    r"\b(?:tú|tu|tus|te|ti|puedes|tienes|quieres|haz)\b", re.IGNORECASE
)
_ES_FORMAL_RE = re.compile(
    r"\b(?:usted|ustedes|puede|haga|seleccione|su\s+cuenta)\b", re.IGNORECASE
)

_DE_INFORMAL_RE = re.compile(
    r"\b(?:du|dich|dir|dein|deine|deinem|deinen|deiner|kannst|hast)\b", re.IGNORECASE
)
_DE_FORMAL_RE = re.compile(r"\b(?:Sie|Ihnen|Ihr|Ihre|Ihrem|Ihren|Ihrer)\b")

_FR_INFORMAL_RE = re.compile(r"\b(?:tu|toi|ton|ta|tes|peux|as)\b", re.IGNORECASE)
_FR_FORMAL_RE = re.compile(r"\b(?:vous|votre|vos|pouvez|avez)\b", re.IGNORECASE)

_JA_POLITE_RE = re.compile(r"(?:です|ます|ました|ません|ください)")
_JA_PLAIN_RE = re.compile(r"(?:だ。|である。|する。)")

_US_IDIOMS: dict[str, str] = {
    "ballpark": "approximate estimate",
    "home run": "major success",
    "touch base": "follow up / check in",
    "piece of cake": "very simple / straightforward",
    "hit the ground running": "start productively right away",
    "silver bullet": "universal cure-all",
    "low-hanging fruit": "easy quick wins",
    "bite the bullet": "make a difficult decision",
    "boil the ocean": "overreach scope",
}


def run_cultural_nuance_checks(
    source_text: str,
    target_text: str,
    source_locale: str,
    target_locale: str,
) -> list[QaIssue]:
    """Inspect register consistency, date/currency conventions, punctuation, and idioms."""
    if not target_text or not target_text.strip():
        return []

    issues: list[QaIssue] = []
    lang = target_locale.split("-")[0].lower()

    # 1. Formality / register mixing
    if lang == "es" and _ES_INFORMAL_RE.search(target_text) and _ES_FORMAL_RE.search(target_text):
        issues.append(
            QaIssue(
                rule_code="register_inconsistency",
                category="nuance",
                severity="warning",
                message="Mixed informal ('tú/tu') and formal ('usted/su') register detected.",
                suggestion="Standardize on one Spanish address register across the string.",
            )
        )
    elif lang == "de" and _DE_INFORMAL_RE.search(target_text) and _DE_FORMAL_RE.search(target_text):
        issues.append(
            QaIssue(
                rule_code="register_inconsistency",
                category="nuance",
                severity="warning",
                message="Mixed informal ('du/dein') and formal ('Sie/Ihr') German register.",
                suggestion="Use consistent formal 'Sie' or informal 'du' according to brand tone.",
            )
        )
    elif lang == "fr" and _FR_INFORMAL_RE.search(target_text) and _FR_FORMAL_RE.search(target_text):
        issues.append(
            QaIssue(
                rule_code="register_inconsistency",
                category="nuance",
                severity="warning",
                message="Mixed informal ('tu/ton') and formal ('vous/votre') French register.",
                suggestion="Standardize on 'vous' for B2B UI copy.",
            )
        )
    elif lang == "ja" and _JA_POLITE_RE.search(target_text) and _JA_PLAIN_RE.search(target_text):
        issues.append(
            QaIssue(
                rule_code="register_inconsistency",
                category="nuance",
                severity="warning",
                message="Mixed polite (です・ます) and plain (だ・である) Japanese register.",
                suggestion="Use consistent polite です・ます register in UI text.",
            )
        )

    # 2. US Date format MM/DD/YYYY left verbatim in non-US locales
    if lang in {"de", "fr", "es", "ja", "ar", "pt", "zh"} and _US_DATE_RE.search(target_text):
        issues.append(
            QaIssue(
                rule_code="date_format_nuance",
                category="nuance",
                severity="warning",
                message=f"US date format (MM/DD/YYYY) detected in {target_locale} translation.",
                suggestion=(
                    f"Adapt date format to {target_locale} conventions "
                    "(e.g. DD.MM.YYYY / YYYY-MM-DD)."
                ),
            )
        )

    # 3. US Currency format $1,234.56 left verbatim in localized EU/JP copy
    if lang in {"de", "fr", "ja"} and _US_CURRENCY_RE.search(target_text):
        issues.append(
            QaIssue(
                rule_code="currency_format_nuance",
                category="nuance",
                severity="warning",
                message=f"US-formatted currency amount detected in {target_locale} translation.",
                suggestion=(
                    "Localize decimal/thousand separators and currency notation for "
                    f"{target_locale}."
                ),
            )
        )

    # 4. French typographic spacing before double punctuation
    if lang == "fr":
        cleaned = re.sub(r"https?://\S+", "", target_text)
        cleaned = re.sub(r"\{[^{}]+\}", "", cleaned)
        cleaned = re.sub(r"\b\d{1,2}:\d{2}\b", "", cleaned)
        if _FR_PUNCT_SPACE_RE.search(cleaned):
            issues.append(
                QaIssue(
                    rule_code="punctuation_spacing_nuance",
                    category="nuance",
                    severity="info",
                    message=(
                        "French typography normally inserts a space before ?, !, ;, and :."
                    ),
                    suggestion=(
                        "Insert a non-breaking space (\\u00a0) before double punctuation marks."
                    ),
                )
            )

    # 5. Source idiom adaptation advisory
    lowered_source = source_text.lower()
    for idiom, meaning in _US_IDIOMS.items():
        has_idiom = re.search(rf"\b{re.escape(idiom)}\b", lowered_source)
        if has_idiom and source_locale[:2].lower() != lang:
            issues.append(
                QaIssue(
                    rule_code="idiom_adaptation_check",
                    category="nuance",
                    severity="info",
                    message=(
                        f"Source text uses idiom '{idiom}' ({meaning}); verify non-literal "
                        f"cultural adaptation in {target_locale}."
                    ),
                    suggestion=f"Translate the intent ('{meaning}') rather than word-for-word.",
                )
            )

    return issues
