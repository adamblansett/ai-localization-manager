import json

import pytest
from httpx import AsyncClient

from app.catalogs.formats import parse_bundle, serialize_bundle


def test_json_bundle_roundtrip() -> None:
    raw = json.dumps(
        {
            "nav": {"dashboard": "Dashboard", "settings": "Settings"},
            "auth": {"welcome": "Hello {name}!"},
        }
    )
    entries = parse_bundle(raw, "json")
    assert [e.key_name for e in entries] == ["nav.dashboard", "nav.settings", "auth.welcome"]
    reserialized = serialize_bundle(entries, "json", "en-US")
    parsed_again = parse_bundle(reserialized, "json")
    assert [(e.key_name, e.text) for e in parsed_again] == [(e.key_name, e.text) for e in entries]


def test_po_bundle_roundtrip_with_context_and_escapes() -> None:
    po_content = '''msgid ""
msgstr ""
"Content-Type: text/plain; charset=UTF-8\\n"
"Language: es-MX\\n"

#. Primary dashboard greeting
#: src/App.tsx:12
msgctxt "header"
msgid "Welcome, \\"friend\\"!"
msgstr "¡Bienvenido, \\"amigo\\"!\\nLínea 2"
'''
    entries = parse_bundle(po_content, "po")
    assert len(entries) == 1
    assert entries[0].key_name == 'header::Welcome, "friend"!'
    assert entries[0].text == '¡Bienvenido, "amigo"!\nLínea 2'
    assert entries[0].context == "Primary dashboard greeting"

    reserialized = serialize_bundle(entries, "po", "es-MX")
    reparsed = parse_bundle(reserialized, "po")
    assert len(reparsed) == 1
    assert reparsed[0].key_name == entries[0].key_name
    assert reparsed[0].text == entries[0].text


def test_arb_bundle_roundtrip_metadata() -> None:
    arb = json.dumps(
        {
            "@@locale": "en-US",
            "saveButton": "Save changes",
            "@saveButton": {"description": "Primary CTA button", "maxLength": 20},
        }
    )
    entries = parse_bundle(arb, "arb")
    assert len(entries) == 1
    assert entries[0].context == "Primary CTA button"
    assert entries[0].max_length == 20

    reserialized = serialize_bundle(entries, "arb", "de-DE")
    payload = json.loads(reserialized)
    assert payload["@@locale"] == "de-DE"
    assert payload["@saveButton"]["maxLength"] == 20


def test_markdown_bundle_roundtrip() -> None:
    md = """---
title: "Release Guide"
locale: "en-US"
---

# Getting Started

Install the CLI and run checks.
"""
    entries = parse_bundle(md, "markdown")
    keys = [e.key_name for e in entries]
    assert keys == [
        "frontmatter.title",
        "frontmatter.locale",
        "section.getting-started.heading",
        "section.getting-started.p1",
    ]
    reserialized = serialize_bundle(entries, "markdown", "en-US")
    reparsed = parse_bundle(reserialized, "markdown")
    assert [(e.key_name, e.text) for e in reparsed] == [(e.key_name, e.text) for e in entries]


@pytest.mark.asyncio
async def test_import_key_diff_and_stale_detection(client: AsyncClient) -> None:
    proj_resp = await client.post(
        "/api/v1/projects",
        json={
            "name": "Catalog Diff App",
            "source_locale": "en-US",
            "target_locales": ["es-MX", "de-DE"],
            "default_format": "json",
        },
    )
    assert proj_resp.status_code == 201
    project_id = proj_resp.json()["id"]

    # Import initial source bundle
    v1_resp = await client.post(
        f"/api/v1/projects/{project_id}/catalogs/import",
        json={
            "format": "json",
            "is_source": True,
            "content": json.dumps({"cta": {"save": "Save", "cancel": "Cancel"}}),
        },
    )
    assert v1_resp.status_code == 200
    assert v1_resp.json()["added_keys"] == ["cta.save", "cta.cancel"]

    # Import es-MX translation for both keys
    tr_resp = await client.post(
        f"/api/v1/projects/{project_id}/catalogs/import",
        json={
            "format": "json",
            "is_source": False,
            "locale": "es-MX",
            "content": json.dumps({"cta": {"save": "Guardar", "cancel": "Cancelar"}}),
        },
    )
    assert tr_resp.status_code == 200

    # Re-import updated source JSON changing cta.save, keeping cta.cancel, adding cta.retry
    v2_resp = await client.post(
        f"/api/v1/projects/{project_id}/catalogs/import",
        json={
            "format": "json",
            "is_source": True,
            "content": json.dumps(
                {"cta": {"save": "Save changes", "cancel": "Cancel", "retry": "Retry"}}
            ),
        },
    )
    assert v2_resp.status_code == 200
    v2 = v2_resp.json()
    assert v2["added_keys"] == ["cta.retry"]
    assert v2["updated_keys"] == ["cta.save"]
    assert v2["unchanged_keys"] == ["cta.cancel"]
    assert v2["stale_translations_flagged"] == 1

    parity = (await client.get(f"/api/v1/projects/{project_id}/catalogs/parity")).json()
    es_summary = next(loc for loc in parity["locales"] if loc["locale"] == "es-MX")
    assert es_summary["stale_keys"] == 1
    assert es_summary["missing_keys"] == 1
    assert es_summary["stale_key_names"] == ["cta.save"]
    assert es_summary["missing_key_names"] == ["cta.retry"]
