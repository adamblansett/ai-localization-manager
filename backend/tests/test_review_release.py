import json

import pytest
from httpx import AsyncClient

from app.qa_checks.engine import run_deterministic_qa
from app.review.pseudo import pseudo_localize_text


def test_pseudo_localization_preserves_placeholders_and_bidi_balance() -> None:
    src = "Hello <strong>{user}</strong>, visit https://example.com!"
    accented = pseudo_localize_text(src, mode="accented")
    assert accented.startswith("[!!") and accented.endswith("!!]")
    assert "{user}" in accented
    assert "<strong>" in accented
    assert "https://example.com!" in accented

    rtl = pseudo_localize_text(src, mode="rtl_mirror")
    assert "{user}" in rtl
    rtl_issues = run_deterministic_qa(src, rtl, "en-US", "ar-SA")
    assert not any(i.category == "rtl" for i in rtl_issues)


@pytest.mark.asyncio
async def test_review_guardrail_tm_harvest_ci_gate_and_export(client: AsyncClient) -> None:
    proj = (
        await client.post(
            "/api/v1/projects",
            json={
                "name": "Release Pipeline Project",
                "source_locale": "en-US",
                "target_locales": ["es-MX"],
                "default_format": "json",
            },
        )
    ).json()
    pid = proj["id"]

    await client.post(
        f"/api/v1/projects/{pid}/catalogs/import",
        json={
            "format": "json",
            "is_source": True,
            "content": json.dumps({"welcome": "Welcome {name}!"}),
        },
    )

    entries = (
        await client.get(f"/api/v1/projects/{pid}/catalogs/entries", params={"locale": "es-MX"})
    ).json()
    sk_id = entries[0]["source_key_id"]

    # Save broken translation missing {name}
    bad_save = await client.put(
        f"/api/v1/projects/{pid}/catalogs/entries/{sk_id}/translations/es-MX",
        json={"translated_text": "¡Bienvenido!", "status": "in_review"},
    )
    assert bad_save.status_code == 200
    tr_id = bad_save.json()["translation"]["id"]

    # CI gate must fail due to QA error
    gate_fail = await client.post(
        f"/api/v1/projects/{pid}/review/ci-gate",
        json={"fail_on_missing": True, "fail_on_stale": True, "fail_on_qa_errors": True},
    )
    assert gate_fail.status_code == 200
    assert gate_fail.json()["passed"] is False
    assert gate_fail.json()["exit_code"] == 1

    # Approval blocked by unresolved QA error
    blocked = await client.post(
        f"/api/v1/projects/{pid}/review/translations/{tr_id}/decision",
        json={"decision": "approved", "reviewer": "Lead Linguist", "comment": "Looks good"},
    )
    assert blocked.status_code == 409

    # Fix override_text and approve -> succeeds, harvests into TM, records audit
    approved = await client.post(
        f"/api/v1/projects/{pid}/review/translations/{tr_id}/decision",
        json={
            "decision": "approved",
            "reviewer": "Lead Linguist",
            "comment": "Fixed placeholder and signed off.",
            "override_text": "¡Bienvenido {name}!",
        },
    )
    assert approved.status_code == 200
    assert approved.json()["tm_harvested"] is True
    assert approved.json()["translation"]["status"] == "approved"

    # Verify TM harvested
    tm_list = (await client.get(f"/api/v1/projects/{pid}/tm")).json()
    assert len(tm_list) == 1
    assert tm_list[0]["target_text"] == "¡Bienvenido {name}!"

    # CI gate now passes even with require_approved=True
    gate_pass = await client.post(
        f"/api/v1/projects/{pid}/review/ci-gate",
        json={"require_approved": True},
    )
    assert gate_pass.status_code == 200
    assert gate_pass.json()["passed"] is True
    assert gate_pass.json()["exit_code"] == 0

    # Export JSON and pseudo-localized PO
    export_json = await client.get(
        f"/api/v1/projects/{pid}/review/export",
        params={"locale": "es-MX", "format": "json", "approved_only": True},
    )
    assert export_json.status_code == 200
    assert json.loads(export_json.json()["content"]) == {"welcome": "¡Bienvenido {name}!"}

    pseudo_po = await client.post(
        f"/api/v1/projects/{pid}/review/pseudo-localize",
        json={"mode": "accented", "format": "po"},
    )
    assert pseudo_po.status_code == 200
    assert "{name}" in pseudo_po.json()["bundle_content"]

    audit = (await client.get(f"/api/v1/projects/{pid}/review/audit")).json()
    actions = {ev["action"] for ev in audit}
    expected_actions = {
        "project.created",
        "bundle.imported",
        "translation.approved",
        "bundle.exported",
    }
    assert expected_actions <= actions


@pytest.mark.asyncio
async def test_seed_demo_is_idempotent(client: AsyncClient) -> None:
    first = await client.post("/api/v1/projects/seed-demo")
    second = await client.post("/api/v1/projects/seed-demo")
    assert first.status_code == 201
    assert second.status_code == 201
    assert first.json()["id"] == second.json()["id"]
    projects = (await client.get("/api/v1/projects")).json()
    assert len(projects) == 1
