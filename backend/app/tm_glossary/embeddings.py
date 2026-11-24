import difflib
import hashlib
import math
import re
from collections.abc import Sequence

_WORD_RE = re.compile(r"\w+", re.UNICODE)


def generate_embedding(text: str, dimensions: int = 384) -> list[float]:
    """Generate a deterministic L2-normalized signed feature-hashing vector."""
    if dimensions <= 0:
        raise ValueError("Embedding dimensions must be positive.")

    normalized = " ".join(text.lower().split())
    if not normalized:
        return [0.0] * dimensions

    tokens = _WORD_RE.findall(normalized)
    features: list[tuple[str, float]] = []

    for tok in tokens:
        features.append((f"w:{tok}", 1.5))

    for i in range(len(tokens) - 1):
        features.append((f"b:{tokens[i]}_{tokens[i + 1]}", 1.2))

    padded = f" {normalized} "
    for i in range(max(0, len(padded) - 2)):
        features.append((f"c:{padded[i : i + 3]}", 0.6))

    vec = [0.0] * dimensions
    for feat, weight in features:
        digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
        bucket = int.from_bytes(digest[:4], "little") % dimensions
        sign = 1.0 if (digest[4] & 1) == 0 else -1.0
        vec[bucket] += sign * weight

    norm = math.sqrt(sum(val * val for val in vec))
    if norm == 0.0:
        return [0.0] * dimensions
    return [round(val / norm, 6) for val in vec]


def cosine_similarity(vec_a: Sequence[float], vec_b: Sequence[float]) -> float:
    """Compute cosine similarity clamped to [0.0, 1.0]."""
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        return 0.0
    dot = sum(a * b for a, b in zip(vec_a, vec_b, strict=True))
    norm_a = math.sqrt(sum(a * a for a in vec_a))
    norm_b = math.sqrt(sum(b * b for b in vec_b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    score = dot / (norm_a * norm_b)
    return max(0.0, min(1.0, score))


def lexical_similarity(text_a: str, text_b: str) -> float:
    """Compute blended sequence-matcher and token-Jaccard lexical similarity."""
    norm_a = " ".join(text_a.lower().split())
    norm_b = " ".join(text_b.lower().split())
    if not norm_a and not norm_b:
        return 1.0
    if not norm_a or not norm_b:
        return 0.0

    seq_ratio = difflib.SequenceMatcher(None, norm_a, norm_b).ratio()
    tokens_a = set(_WORD_RE.findall(norm_a))
    tokens_b = set(_WORD_RE.findall(norm_b))
    union = tokens_a | tokens_b
    jaccard = len(tokens_a & tokens_b) / len(union) if union else 0.0
    return round(0.6 * seq_ratio + 0.4 * jaccard, 4)
