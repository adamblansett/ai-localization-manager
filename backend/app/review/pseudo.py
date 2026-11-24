import re
from typing import Literal

_PROTECT_RE = re.compile(
    r"(\{\{[^{}]+\}\}"
    r"|\$\{[A-Za-z_][A-Za-z0-9_.-]*\}"
    r"|%\([A-Za-z_][A-Za-z0-9_]*\)[#0\- +]*\d*(?:\.\d+)?[diouxXeEfFgGcrs]"
    r"|(?<!%)%(?:\d+\$)?[#0\- +]*\d*(?:\.\d+)?[diouxXeEfFgGcrs]"
    r"|\{[^{}]+\}"
    r"|<[^>]+>"
    r"|`[^`]+`"
    r"|https?://\S+)"
)

_ACCENT_MAP: dict[str, str] = {
    "a": "á",
    "b": "ƀ",
    "c": "ç",
    "d": "đ",
    "e": "é",
    "f": "ƒ",
    "g": "ğ",
    "h": "ħ",
    "i": "í",
    "j": "ĵ",
    "k": "ķ",
    "l": "ļ",
    "m": "ɱ",
    "n": "ñ",
    "o": "ó",
    "p": "þ",
    "q": "ǫ",
    "r": "ř",
    "s": "ş",
    "t": "ţ",
    "u": "ú",
    "v": "ṽ",
    "w": "ŵ",
    "x": "ẋ",
    "y": "ý",
    "z": "ž",
    "A": "Á",
    "B": "Ɓ",
    "C": "Ç",
    "D": "Đ",
    "E": "É",
    "F": "Ƒ",
    "G": "Ğ",
    "H": "Ħ",
    "I": "Í",
    "J": "Ĵ",
    "K": "Ķ",
    "L": "Ļ",
    "M": "Ɱ",
    "N": "Ñ",
    "O": "Ó",
    "P": "Þ",
    "Q": "Ǫ",
    "R": "Ř",
    "S": "Ş",
    "T": "Ţ",
    "U": "Ú",
    "V": "Ṽ",
    "W": "Ŵ",
    "X": "Ẋ",
    "Y": "Ý",
    "Z": "Ž",
}


def _accent_segment(segment: str) -> str:
    return "".join(_ACCENT_MAP.get(ch, ch) for ch in segment)


def pseudo_localize_text(
    text: str,
    mode: Literal["accented", "rtl_mirror"] = "accented",
    expansion_ratio: float = 0.35,
) -> str:
    """Pseudo-localize text while preserving placeholders, HTML tags, and URLs."""
    if not text:
        return text

    parts = _PROTECT_RE.split(text)
    transformed_parts: list[str] = []
    plain_len = 0

    for idx, part in enumerate(parts):
        if not part:
            continue
        is_protected = idx % 2 == 1
        if is_protected:
            if mode == "rtl_mirror":
                transformed_parts.append(f"\u2068{part}\u2069")
            else:
                transformed_parts.append(part)
        else:
            plain_len += len(part)
            transformed_parts.append(_accent_segment(part))

    body = "".join(transformed_parts)
    if mode == "rtl_mirror":
        return f"\u2067[RTL {body} LTR]\u2069"

    pad_len = min(18, max(0, round(plain_len * max(0.0, expansion_ratio))))
    pad = (" " + "~" * pad_len) if pad_len > 0 else ""
    return f"[!! {body}{pad} !!]"
