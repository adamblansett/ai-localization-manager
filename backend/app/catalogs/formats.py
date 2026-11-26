import json
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal
from xml.sax.saxutils import escape as xml_escape

BundleFormat = Literal[
    "json",
    "po",
    "arb",
    "markdown",
    "xliff",
    "android_xml",
    "ios_strings",
]

_SUPPORTED_FORMATS: set[str] = {
    "json",
    "po",
    "arb",
    "markdown",
    "xliff",
    "android_xml",
    "ios_strings",
}

_FORMAT_EXTENSIONS: dict[str, str] = {
    "json": "json",
    "po": "po",
    "arb": "arb",
    "markdown": "md",
    "xliff": "xlf",
    "android_xml": "xml",
    "ios_strings": "strings",
}


def bundle_extension(fmt: BundleFormat) -> str:
    """Return canonical file extension for a supported localization bundle format."""
    return _FORMAT_EXTENSIONS.get(fmt, "txt")


def detect_format_from_filename(filename: str) -> BundleFormat:
    """Infer bundle format from uploaded filename extension."""
    suffix = Path(filename).suffix.lower()
    mapping: dict[str, BundleFormat] = {
        ".json": "json",
        ".po": "po",
        ".pot": "po",
        ".arb": "arb",
        ".md": "markdown",
        ".markdown": "markdown",
        ".xlf": "xliff",
        ".xliff": "xliff",
        ".xml": "android_xml",
        ".strings": "ios_strings",
    }
    if suffix not in mapping:
        raise ValueError(
            f"Unsupported bundle file extension '{suffix or '<none>'}'. "
            "Supported: .json, .po, .arb, .md, .xlf/.xliff, .xml, .strings."
        )
    return mapping[suffix]


@dataclass
class ParsedBundleEntry:
    """Normalized localization bundle entry across JSON, PO, ARB, and Markdown."""

    key_name: str
    text: str
    context: str | None = None
    max_length: int | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


def _flatten_json(obj: dict[str, Any], prefix: str = "") -> list[tuple[str, str]]:
    items: list[tuple[str, str]] = []
    for raw_key, value in obj.items():
        if not isinstance(raw_key, str) or not raw_key.strip():
            raise ValueError("JSON bundle keys must be non-empty strings.")
        full_key = f"{prefix}.{raw_key}" if prefix else raw_key
        if isinstance(value, dict):
            items.extend(_flatten_json(value, full_key))
        elif isinstance(value, str):
            items.append((full_key, value))
        else:
            raise ValueError(
                f"JSON bundle value for key '{full_key}' must be a string or nested object."
            )
    return items


def _expand_json(entries: list[ParsedBundleEntry]) -> dict[str, Any]:
    root: dict[str, Any] = {}
    for entry in entries:
        parts = [part for part in entry.key_name.split(".") if part]
        if not parts:
            continue
        cursor = root
        for part in parts[:-1]:
            existing = cursor.get(part)
            if not isinstance(existing, dict):
                existing = {}
                cursor[part] = existing
            cursor = existing
        cursor[parts[-1]] = entry.text
    return root


def _unescape_po_string(raw: str) -> str:
    out: list[str] = []
    i = 0
    length = len(raw)
    escape_map = {"n": "\n", "t": "\t", "r": "\r", '"': '"', "\\": "\\"}
    while i < length:
        ch = raw[i]
        if ch == "\\" and i + 1 < length:
            nxt = raw[i + 1]
            if nxt in escape_map:
                out.append(escape_map[nxt])
                i += 2
                continue
        out.append(ch)
        i += 1
    return "".join(out)


def _escape_po_string(value: str) -> str:
    return (
        value.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\r", "\\r")
        .replace("\t", "\\t")
        .replace("\n", "\\n")
    )


def _extract_po_quoted(line: str) -> str:
    stripped = line.strip()
    if not (stripped.startswith('"') and stripped.endswith('"') and len(stripped) >= 2):
        raise ValueError(f"Malformed quoted PO string: {line}")
    return _unescape_po_string(stripped[1:-1])


def _parse_po(content: str) -> list[ParsedBundleEntry]:
    entries: list[ParsedBundleEntry] = []
    comments: list[str] = []
    references: list[str] = []
    msgctxt: str | None = None
    msgid: str | None = None
    msgstr: str | None = None
    active_field: str | None = None

    def flush() -> None:
        nonlocal comments, references, msgctxt, msgid, msgstr, active_field
        if msgid is None:
            comments = []
            references = []
            msgctxt = None
            msgstr = None
            active_field = None
            return

        # Skip gettext header block (empty msgid and empty msgctxt)
        if msgid == "" and not msgctxt:
            comments = []
            references = []
            msgctxt = None
            msgid = None
            msgstr = None
            active_field = None
            return

        resolved_ctx = "\n".join(comments).strip() or None
        resolved_str = msgstr if msgstr is not None else ""
        text = resolved_str if resolved_str != "" else msgid
        key_name = f"{msgctxt}::{msgid}" if msgctxt else msgid
        meta: dict[str, Any] = {"msgid": msgid, "has_msgstr": resolved_str != ""}
        if msgctxt:
            meta["msgctxt"] = msgctxt
        if references:
            meta["references"] = list(references)

        entries.append(
            ParsedBundleEntry(
                key_name=key_name,
                text=text,
                context=resolved_ctx,
                metadata=meta,
            )
        )
        comments = []
        references = []
        msgctxt = None
        msgid = None
        msgstr = None
        active_field = None

    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line:
            flush()
            continue
        if line.startswith("#."):
            comments.append(line[2:].strip())
            continue
        if line.startswith("#:"):
            references.append(line[2:].strip())
            continue
        if line.startswith("#"):
            continue
        if line.startswith("msgctxt "):
            if msgid is not None:
                flush()
            msgctxt = _extract_po_quoted(line[len("msgctxt ") :])
            active_field = "msgctxt"
            continue
        if line.startswith("msgid "):
            if msgid is not None:
                flush()
            msgid = _extract_po_quoted(line[len("msgid ") :])
            active_field = "msgid"
            continue
        if line.startswith("msgstr "):
            msgstr = _extract_po_quoted(line[len("msgstr ") :])
            active_field = "msgstr"
            continue
        if line.startswith('"') and active_field is not None:
            fragment = _extract_po_quoted(line)
            if active_field == "msgctxt":
                msgctxt = (msgctxt or "") + fragment
            elif active_field == "msgid":
                msgid = (msgid or "") + fragment
            elif active_field == "msgstr":
                msgstr = (msgstr or "") + fragment
            continue
        raise ValueError(f"Unexpected line in PO catalog: {raw_line}")

    flush()
    return entries


def _serialize_po_field(prefix: str, value: str) -> list[str]:
    if "\n" not in value:
        return [f'{prefix} "{_escape_po_string(value)}"']
    lines = [f'{prefix} ""']
    parts = value.split("\n")
    for idx, part in enumerate(parts):
        suffix = "\n" if idx < len(parts) - 1 else ""
        if part == "" and suffix == "":
            continue
        lines.append(f'"{_escape_po_string(part + suffix)}"')
    return lines


def _serialize_po(entries: list[ParsedBundleEntry], locale: str) -> str:
    blocks: list[str] = [
        "\n".join(
            [
                'msgid ""',
                'msgstr ""',
                '"Content-Type: text/plain; charset=UTF-8\\n"',
                f'"Language: {locale}\\n"',
            ]
        )
    ]
    for entry in entries:
        lines: list[str] = []
        if entry.context:
            for ctx_line in entry.context.splitlines():
                lines.append(f"#. {ctx_line}")
        elif entry.metadata.get("source_text"):
            lines.append(f"#. Source: {entry.metadata['source_text']}")
        for ref in entry.metadata.get("references", []):
            lines.append(f"#: {ref}")

        msgctxt = entry.metadata.get("msgctxt")
        msgid = entry.metadata.get("msgid")
        if msgid is None and "::" in entry.key_name:
            msgctxt, msgid = entry.key_name.split("::", 1)
        if msgid is None:
            msgid = entry.key_name

        if msgctxt:
            lines.extend(_serialize_po_field("msgctxt", str(msgctxt)))
        lines.extend(_serialize_po_field("msgid", str(msgid)))
        lines.extend(_serialize_po_field("msgstr", entry.text))
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) + "\n"


def _parse_arb(content: str) -> list[ParsedBundleEntry]:
    try:
        data = json.loads(content)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid ARB JSON content: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("ARB bundle root must be a JSON object.")

    arb_locale = data.get("@@locale")
    entries: list[ParsedBundleEntry] = []
    for key, value in data.items():
        if key.startswith("@"):
            continue
        if not isinstance(value, str):
            raise ValueError(f"ARB entry '{key}' must be a string.")
        meta_obj = data.get(f"@{key}")
        context: str | None = None
        max_length: int | None = None
        metadata: dict[str, Any] = {}
        if isinstance(arb_locale, str):
            metadata["arb_locale"] = arb_locale
        if isinstance(meta_obj, dict):
            metadata["arb_meta"] = meta_obj
            desc = meta_obj.get("description")
            if isinstance(desc, str) and desc.strip():
                context = desc.strip()
            raw_max = meta_obj.get("maxLength")
            if isinstance(raw_max, int) and not isinstance(raw_max, bool):
                max_length = raw_max
        entries.append(
            ParsedBundleEntry(
                key_name=key,
                text=value,
                context=context,
                max_length=max_length,
                metadata=metadata,
            )
        )
    return entries


def _serialize_arb(entries: list[ParsedBundleEntry], locale: str) -> str:
    payload: dict[str, Any] = {"@@locale": locale}
    for entry in entries:
        payload[entry.key_name] = entry.text
        arb_meta: dict[str, Any] = {}
        existing_meta = entry.metadata.get("arb_meta")
        if isinstance(existing_meta, dict):
            arb_meta.update(existing_meta)
        if entry.context and "description" not in arb_meta:
            arb_meta["description"] = entry.context
        if entry.max_length is not None and "maxLength" not in arb_meta:
            arb_meta["maxLength"] = entry.max_length
        if arb_meta:
            payload[f"@{entry.key_name}"] = arb_meta
    return json.dumps(payload, indent=2, ensure_ascii=False) + "\n"


def _slugify_heading(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug or "section"


def _parse_markdown(content: str) -> list[ParsedBundleEntry]:
    lines = content.splitlines()
    entries: list[ParsedBundleEntry] = []
    idx = 0

    # Parse optional YAML frontmatter
    if lines and lines[0].strip() == "---":
        fm_end = None
        for probe in range(1, len(lines)):
            if lines[probe].strip() == "---":
                fm_end = probe
                break
        if fm_end is not None:
            for fm_line in lines[1:fm_end]:
                stripped = fm_line.strip()
                if not stripped or stripped.startswith("#") or ":" not in stripped:
                    continue
                fm_key, fm_val = stripped.split(":", 1)
                clean_key = fm_key.strip()
                clean_val = fm_val.strip().strip('"').strip("'")
                if clean_key:
                    entries.append(
                        ParsedBundleEntry(
                            key_name=f"frontmatter.{clean_key}",
                            text=clean_val,
                            metadata={"block_type": "frontmatter", "field": clean_key},
                        )
                    )
            idx = fm_end + 1

    current_slug = "intro"
    used_slugs: dict[str, int] = {}
    paragraph_counters: dict[str, int] = {}
    paragraph_buf: list[str] = []

    def flush_paragraph() -> None:
        nonlocal paragraph_buf
        text = "\n".join(paragraph_buf).strip()
        paragraph_buf = []
        if not text:
            return
        count = paragraph_counters.get(current_slug, 0) + 1
        paragraph_counters[current_slug] = count
        entries.append(
            ParsedBundleEntry(
                key_name=f"section.{current_slug}.p{count}",
                text=text,
                metadata={
                    "block_type": "paragraph",
                    "slug": current_slug,
                    "index": count,
                },
            )
        )

    heading_re = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
    for line in lines[idx:]:
        heading_match = heading_re.match(line)
        if heading_match:
            flush_paragraph()
            level = len(heading_match.group(1))
            heading_text = heading_match.group(2).strip()
            base_slug = _slugify_heading(heading_text)
            seen = used_slugs.get(base_slug, 0) + 1
            used_slugs[base_slug] = seen
            current_slug = base_slug if seen == 1 else f"{base_slug}-{seen}"
            entries.append(
                ParsedBundleEntry(
                    key_name=f"section.{current_slug}.heading",
                    text=heading_text,
                    metadata={
                        "block_type": "heading",
                        "level": level,
                        "slug": current_slug,
                    },
                )
            )
        elif not line.strip():
            flush_paragraph()
        else:
            paragraph_buf.append(line)

    flush_paragraph()
    return entries


def _serialize_markdown(entries: list[ParsedBundleEntry]) -> str:
    frontmatter_items: list[tuple[str, str]] = []
    body_blocks: list[str] = []

    for entry in entries:
        if entry.key_name.startswith("frontmatter."):
            field_name = entry.metadata.get("field") or entry.key_name.split(".", 1)[1]
            frontmatter_items.append((str(field_name), entry.text))
            continue

        block_type = entry.metadata.get("block_type")
        if block_type == "heading" or entry.key_name.endswith(".heading"):
            raw_level = entry.metadata.get("level", 2)
            level = int(raw_level) if isinstance(raw_level, int) and 1 <= raw_level <= 6 else 2
            body_blocks.append(f"{'#' * level} {entry.text}")
        else:
            body_blocks.append(entry.text)

    sections: list[str] = []
    if frontmatter_items:
        fm_lines = ["---"]
        for k, v in frontmatter_items:
            escaped = v.replace('"', '\\"')
            fm_lines.append(f'{k}: "{escaped}"')
        fm_lines.append("---")
        sections.append("\n".join(fm_lines))

    if body_blocks:
        sections.append("\n\n".join(body_blocks))

    return "\n\n".join(sections) + ("\n" if sections else "")


def _parse_xml_safe(content: str, label: str) -> ET.Element:
    upper = content.upper()
    if "<!DOCTYPE" in upper or "<!ENTITY" in upper:
        raise ValueError(f"{label} bundle cannot contain DOCTYPE or ENTITY declarations.")
    try:
        return ET.fromstring(content)
    except ET.ParseError as exc:
        raise ValueError(f"Invalid {label} XML: {exc}") from exc


def _local_tag(tag: str) -> str:
    return tag.split("}", 1)[-1] if "}" in tag else tag


def _inner_text(elem: ET.Element | None) -> str:
    if elem is None:
        return ""
    return "".join(elem.itertext())


def _parse_xliff(content: str) -> list[ParsedBundleEntry]:
    root = _parse_xml_safe(content, "XLIFF")
    if _local_tag(root.tag) != "xliff":
        raise ValueError("XLIFF root element must be <xliff>.")

    entries: list[ParsedBundleEntry] = []
    # Support both XLIFF 2.0 (<unit><segment><source>/<target>) and 1.2 (<trans-unit>)
    for elem in root.iter():
        tag = _local_tag(elem.tag)
        if tag == "unit":
            unit_id = (elem.attrib.get("id") or "").strip()
            if not unit_id:
                continue
            notes = [
                _inner_text(n).strip()
                for n in elem.iter()
                if _local_tag(n.tag) == "note" and _inner_text(n).strip()
            ]
            segments = [child for child in elem if _local_tag(child.tag) == "segment"]
            for seg_idx, seg in enumerate(segments):
                src_el = next((c for c in seg if _local_tag(c.tag) == "source"), None)
                tgt_el = next((c for c in seg if _local_tag(c.tag) == "target"), None)
                src_txt = _inner_text(src_el)
                tgt_txt = _inner_text(tgt_el)
                seg_id = seg.attrib.get("id") or seg_idx
                key = unit_id if len(segments) == 1 else f"{unit_id}.{seg_id}"
                entries.append(
                    ParsedBundleEntry(
                        key_name=key,
                        text=tgt_txt if tgt_txt != "" else src_txt,
                        context="\n".join(notes) or None,
                        metadata={"xliff_source": src_txt, "xliff_version": "2.0"},
                    )
                )
        elif tag == "trans-unit":
            unit_id = (elem.attrib.get("id") or "").strip()
            if not unit_id:
                continue
            src_el = next((c for c in elem if _local_tag(c.tag) == "source"), None)
            tgt_el = next((c for c in elem if _local_tag(c.tag) == "target"), None)
            note_el = next((c for c in elem if _local_tag(c.tag) == "note"), None)
            src_txt = _inner_text(src_el)
            tgt_txt = _inner_text(tgt_el)
            entries.append(
                ParsedBundleEntry(
                    key_name=unit_id,
                    text=tgt_txt if tgt_txt != "" else src_txt,
                    context=_inner_text(note_el).strip() or None,
                    metadata={"xliff_source": src_txt, "xliff_version": "1.2"},
                )
            )
    return entries


def _serialize_xliff(entries: list[ParsedBundleEntry], locale: str) -> str:
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        (
            '<xliff version="2.0" xmlns="urn:oasis:names:tc:xliff:document:2.0" '
            f'srcLang="en-US" trgLang="{xml_escape(locale)}">'
        ),
        '  <file id="f1">',
    ]
    for entry in entries:
        src_txt = str(
            entry.metadata.get("xliff_source")
            or entry.metadata.get("source_text")
            or entry.text
        )
        lines.append(f'    <unit id="{xml_escape(entry.key_name)}">')
        if entry.context:
            lines.append("      <notes>")
            lines.append(f"        <note>{xml_escape(entry.context)}</note>")
            lines.append("      </notes>")
        lines.append("      <segment>")
        lines.append(f"        <source>{xml_escape(src_txt)}</source>")
        lines.append(f"        <target>{xml_escape(entry.text)}</target>")
        lines.append("      </segment>")
        lines.append("    </unit>")
    lines.extend(["  </file>", "</xliff>", ""])
    return "\n".join(lines)


def _unescape_android(value: str) -> str:
    return value.replace("\\'", "'").replace('\\"', '"').replace("\\n", "\n")


def _escape_android(value: str) -> str:
    return (
        xml_escape(value)
        .replace("'", "\\'")
        .replace('"', '\\"')
        .replace("\n", "\\n")
    )


def _parse_android_xml(content: str) -> list[ParsedBundleEntry]:
    root = _parse_xml_safe(content, "Android strings.xml")
    if _local_tag(root.tag) != "resources":
        raise ValueError("Android XML root element must be <resources>.")
    entries: list[ParsedBundleEntry] = []
    for child in root:
        if _local_tag(child.tag) != "string":
            continue
        name = (child.attrib.get("name") or "").strip()
        if not name:
            continue
        raw_text = _unescape_android(_inner_text(child))
        entries.append(
            ParsedBundleEntry(
                key_name=name,
                text=raw_text,
                metadata={"translatable": child.attrib.get("translatable", "true")},
            )
        )
    return entries


def _serialize_android_xml(entries: list[ParsedBundleEntry]) -> str:
    lines = ['<?xml version="1.0" encoding="utf-8"?>', "<resources>"]
    for entry in entries:
        if entry.context:
            lines.append(f"    <!-- {xml_escape(entry.context)} -->")
        escaped_key = xml_escape(entry.key_name)
        escaped_val = _escape_android(entry.text)
        lines.append(f'    <string name="{escaped_key}">{escaped_val}</string>')
    lines.extend(["</resources>", ""])
    return "\n".join(lines)


_IOS_STRINGS_LINE_RE = re.compile(
    r'^"((?:[^"\\]|\\.)*)"\s*=\s*"((?:[^"\\]|\\.)*)";\s*$'
)


def _parse_ios_strings(content: str) -> list[ParsedBundleEntry]:
    entries: list[ParsedBundleEntry] = []
    pending_comments: list[str] = []
    in_block_comment = False

    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if in_block_comment:
            end_idx = line.find("*/")
            if end_idx != -1:
                comment_part = line[:end_idx].strip()
                if comment_part:
                    pending_comments.append(comment_part)
                in_block_comment = False
            else:
                pending_comments.append(line)
            continue
        if line.startswith("/*"):
            end_idx = line.find("*/", 2)
            if end_idx != -1:
                comment_part = line[2:end_idx].strip()
                if comment_part:
                    pending_comments.append(comment_part)
            else:
                comment_part = line[2:].strip()
                if comment_part:
                    pending_comments.append(comment_part)
                in_block_comment = True
            continue
        if line.startswith("//"):
            pending_comments.append(line[2:].strip())
            continue

        match = _IOS_STRINGS_LINE_RE.match(line)
        if not match:
            raise ValueError(f"Malformed iOS .strings entry: {raw_line}")
        key = _unescape_po_string(match.group(1))
        val = _unescape_po_string(match.group(2))
        ctx = "\n".join(pending_comments).strip() or None
        pending_comments = []
        entries.append(ParsedBundleEntry(key_name=key, text=val, context=ctx))

    return entries


def _serialize_ios_strings(entries: list[ParsedBundleEntry]) -> str:
    blocks: list[str] = []
    for entry in entries:
        lines: list[str] = []
        if entry.context:
            clean_ctx = entry.context.replace("*/", "* /")
            lines.append(f"/* {clean_ctx} */")
        lines.append(
            f'"{_escape_po_string(entry.key_name)}" = "{_escape_po_string(entry.text)}";'
        )
        blocks.append("\n".join(lines))
    return "\n".join(blocks) + ("\n" if blocks else "")


def parse_bundle(content: str, fmt: BundleFormat) -> list[ParsedBundleEntry]:
    """Parse a JSON, PO, ARB, Markdown, XLIFF, Android XML, or iOS .strings bundle."""
    normalized = fmt.strip().lower()
    if normalized not in _SUPPORTED_FORMATS:
        raise ValueError(f"Unsupported bundle format: {fmt}")
    if not content or not content.strip():
        raise ValueError("Bundle content cannot be empty.")

    if normalized == "json":
        try:
            data = json.loads(content)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid JSON bundle: {exc}") from exc
        if not isinstance(data, dict):
            raise ValueError("JSON bundle root must be an object.")
        return [ParsedBundleEntry(key_name=k, text=v) for k, v in _flatten_json(data)]

    if normalized == "po":
        return _parse_po(content)

    if normalized == "arb":
        return _parse_arb(content)

    if normalized == "xliff":
        return _parse_xliff(content)

    if normalized == "android_xml":
        return _parse_android_xml(content)

    if normalized == "ios_strings":
        return _parse_ios_strings(content)

    return _parse_markdown(content)


def serialize_bundle(
    entries: list[ParsedBundleEntry],
    fmt: BundleFormat,
    locale: str,
) -> str:
    """Serialize localization entries into JSON, PO, ARB, Markdown, XLIFF, Android, or iOS."""
    normalized = fmt.strip().lower()
    if normalized not in _SUPPORTED_FORMATS:
        raise ValueError(f"Unsupported bundle format: {fmt}")

    if normalized == "json":
        return json.dumps(_expand_json(entries), indent=2, ensure_ascii=False) + "\n"
    if normalized == "po":
        return _serialize_po(entries, locale)
    if normalized == "arb":
        return _serialize_arb(entries, locale)
    if normalized == "xliff":
        return _serialize_xliff(entries, locale)
    if normalized == "android_xml":
        return _serialize_android_xml(entries)
    if normalized == "ios_strings":
        return _serialize_ios_strings(entries)
    return _serialize_markdown(entries)
