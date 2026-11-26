import json
import sqlite3
from pathlib import Path

import pytest
from alembic.config import Config
from httpx import AsyncClient
from starlette.testclient import TestClient

from alembic import command
from app.catalogs.formats import (
    detect_format_from_filename,
    parse_bundle,
    serialize_bundle,
)
from app.cli.gate import run_gate_command


def test_xliff_android_and_ios_roundtrip_and_detection() -> None:
    assert detect_format_from_filename("messages.xlf") == "xliff"
    assert detect_format_from_filename("strings.xml") == "android_xml"
    assert detect_format_from_filename("Localizable.strings") == "ios_strings"

    xliff_raw = """<?xml version="1.0" encoding="UTF-8"?>
<xliff version="2.0" xmlns="urn:oasis:names:tc:xliff:document:2.0" srcLang="en-US" trgLang="es-MX">
  <file id="f1">
    <unit id="auth.login">
      <notes><note>Login button</note></notes>
      <segment>
        <source>Sign in</source>
        <target>Iniciar sesión</target>
      </segment>
    </unit>
  </file>
</xliff>
"""
    xliff_entries = parse_bundle(xliff_raw, "xliff")
    assert xliff_entries[0].key_name == "auth.login"
    assert xliff_entries[0].text == "Iniciar sesión"
    xliff_out = serialize_bundle(xliff_entries, "xliff", "es-MX")
    assert parse_bundle(xliff_out, "xliff")[0].text == "Iniciar sesión"

    android_raw = """<?xml version="1.0" encoding="utf-8"?>
<resources>
    <string name="app_title">Hello \\"World\\"\\nLine 2</string>
</resources>
"""
    android_entries = parse_bundle(android_raw, "android_xml")
    assert android_entries[0].key_name == "app_title"
    assert android_entries[0].text == 'Hello "World"\nLine 2'
    android_out = serialize_bundle(android_entries, "android_xml", "en-US")
    assert parse_bundle(android_out, "android_xml")[0].text == android_entries[0].text

    ios_raw = """/* Primary welcome title */
"welcome_title" = "Welcome, %@!";
"""
    ios_entries = parse_bundle(ios_raw, "ios_strings")
    assert ios_entries[0].key_name == "welcome_title"
    assert ios_entries[0].context == "Primary welcome title"
    ios_out = serialize_bundle(ios_entries, "ios_strings", "en-US")
    assert parse_bundle(ios_out, "ios_strings")[0].text == "Welcome, %@!"


def test_alembic_upgrade_head_creates_all_tables(tmp_path: Path) -> None:
    db_file = tmp_path / "alembic_test.db"
    backend_root = Path(__file__).resolve().parents[1]
    cfg = Config(str(backend_root / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_root / "alembic"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite+aiosqlite:///{db_file.as_posix()}")

    command.upgrade(cfg, "head")

    with sqlite3.connect(db_file) as conn:
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
    expected = {
        "users",
        "projects",
        "source_keys",
        "translations",
        "qa_findings",
        "tm_segments",
        "glossary_terms",
        "audit_events",
        "background_jobs",
        "git_integrations",
    }
    assert expected <= tables


@pytest.mark.asyncio
async def test_multipart_upload_jobs_sse_git_sync_and_cli_gate(
    client: AsyncClient,
    api_app: object,
) -> None:
    proj = (
        await client.post(
            "/api/v1/projects",
            json={"name": "Mobile Sync App", "target_locales": ["es-MX"]},
        )
    ).json()
    pid = proj["id"]

    # 1. Multipart upload of Android strings.xml
    xml_bytes = (
        b'<?xml version="1.0" encoding="utf-8"?>'
        b'<resources><string name="cta_save">Save changes</string>'
        b'<string name="greeting">Hello {name}</string></resources>'
    )
    up_resp = await client.post(
        f"/api/v1/projects/{pid}/catalogs/upload",
        files={"file": ("strings.xml", xml_bytes, "application/xml")},
        data={"is_source": "true"},
    )
    assert up_resp.status_code == 200
    assert up_resp.json()["format"] == "android_xml"
    assert up_resp.json()["added_keys"] == ["cta_save", "greeting"]

    # 2. Enqueue inline batch-translate & qa-scan jobs + SSE snapshot
    batch_job = await client.post(
        f"/api/v1/projects/{pid}/jobs/batch-translate",
        json={"locale": "es-MX"},
    )
    assert batch_job.status_code == 202
    assert batch_job.json()["status"] == "completed"
    assert batch_job.json()["processed_items"] == 2

    qa_job = await client.post(
        f"/api/v1/projects/{pid}/jobs/qa-scan",
        json={"locale": "es-MX", "include_nuance": True},
    )
    assert qa_job.status_code == 202
    assert qa_job.json()["status"] == "completed"

    sse_resp = await client.get(
        f"/api/v1/projects/{pid}/jobs/events",
        params={"once": "true"},
    )
    assert sse_resp.status_code == 200
    assert "event: snapshot" in sse_resp.text

    # 3. Git Sync configure + simulated pull + dry-run PR export
    git_cfg = await client.put(
        f"/api/v1/projects/{pid}/git",
        json={
            "provider": "github",
            "repository": "acme/mobile-app",
            "branch": "main",
            "source_path": "locales/en-US.json",
            "target_path_template": "locales/{locale}.{ext}",
            "bundle_format": "json",
        },
    )
    assert git_cfg.status_code == 200

    pull_resp = await client.post(
        f"/api/v1/projects/{pid}/git/pull",
        json={
            "simulated_content": json.dumps(
                {"cta_save": "Save all changes", "greeting": "Hello {name}"}
            ),
            "commit_sha": "deadbeef1234",
        },
    )
    assert pull_resp.status_code == 200
    assert pull_resp.json()["import_result"]["stale_translations_flagged"] == 1

    # Dry-run PR blocked while stale translation exists
    blocked_pr = await client.post(
        f"/api/v1/projects/{pid}/git/export-pr",
        json={"approved_only": False, "require_ci_gate": True, "dry_run": True},
    )
    assert blocked_pr.status_code == 409

    # Re-run batch translate with include_stale=True to refresh stale key
    await client.post(
        f"/api/v1/projects/{pid}/jobs/batch-translate",
        json={"locale": "es-MX", "include_stale": True},
    )
    ok_pr = await client.post(
        f"/api/v1/projects/{pid}/git/export-pr",
        json={"approved_only": False, "require_ci_gate": True, "dry_run": True},
    )
    assert ok_pr.status_code == 200
    assert ok_pr.json()["files"][0]["path"] == "locales/es-MX.json"

    # 4. Standalone CLI `l10n-gate` check against live ASGI app via Starlette TestClient
    with TestClient(api_app) as sync_client:  # type: ignore[arg-type]
        exit_fail = run_gate_command(
            api_url="http://testserver",
            project_id=pid,
            email="admin@l10n.local",
            password="ChangeMe123!",
            require_approved=True,
            http_client=sync_client,
        )
        assert exit_fail == 1

        exit_pass = run_gate_command(
            api_url="http://testserver",
            project_id=pid,
            email="admin@l10n.local",
            password="ChangeMe123!",
            require_approved=False,
            http_client=sync_client,
        )
        assert exit_pass == 0
