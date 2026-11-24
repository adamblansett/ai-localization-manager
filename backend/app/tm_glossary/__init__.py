from app.tm_glossary.embeddings import (
    cosine_similarity,
    generate_embedding,
    lexical_similarity,
)
from app.tm_glossary.service import (
    GlossaryViolation,
    TmMatchResult,
    check_glossary_compliance,
    search_tm_segments,
    upsert_tm_segment,
)

__all__ = [
    "GlossaryViolation",
    "TmMatchResult",
    "check_glossary_compliance",
    "cosine_similarity",
    "generate_embedding",
    "lexical_similarity",
    "search_tm_segments",
    "upsert_tm_segment",
]
