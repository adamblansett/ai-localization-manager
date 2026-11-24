from typing import Any

import pytest
from httpx import AsyncClient

from app.core.config import Settings
from app.llm.pii import redact_pii, restore_pii
from app.llm.router import LlmLocalizationRouter
from app.models.localization import GlossaryTerm
from app.tm_glossary.embeddings import cosine_similarity, generate_embedding
from app.tm_glossary.service import check_glossary_compliance


def test_deterministic_embeddings_and_similarity() -> None:
    vec1 = generate_embedding("Save workspace changes now", dimensions=384)
    vec2 = generate_embedding("Save workspace changes now", dimensions=384)
    vec3 = generate_embedding("Save workspace changes", dimensions=384)
    vec4 = generate_embedding("Quarterly tax balance reconciliation", dimensions=384)

    assert len(vec1) == 384
    assert vec1 == vec2
    assert cosine_similarity(vec1, vec3) > cosine_similarity(vec1, vec4)


def test_pii_redaction_and_restoration_preserves_i18n_placeholders() -> None:
    raw = (
        "Contact alice@example.com or 415-555-0199 with token sk-secretapikey12345678 "
        "for user {{user_id}} and {email}."
    )
    result = redact_pii(raw)
    assert "alice@example.com" not in result.redacted_text
    assert "415-555-0199" not in result.redacted_text
    assert "sk-secretapikey12345678" not in result.redacted_text
    assert "{{user_id}}" in result.redacted_text
    assert "{email}" in result.redacted_text
    assert result.redacted_count == 3
    assert set(result.redacted_types) == {"API_KEY", "EMAIL", "PHONE"}

    restored = restore_pii(result.redacted_text, result.mapping)
    assert restored == raw


@pytest.mark.asyncio
async def test_gemini_router_scrubs_pii_before_outbound_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured_prompts: list[str] = []

    async def fake_gemini_generate(_self: Any, prompt: str) -> str:
        captured_prompts.append(prompt)
        # Ensure cloud payload never contains raw PII
        assert "ops@acme.io" not in prompt
        assert "555-234-5678" not in prompt
        return (
            '{"translated_text": "Contacta a [PII_EMAIL_1] en [PII_PHONE_1] para {workspace}.", '
            '"cultural_notes": ["Keep polite tone"]}'
        )

    monkeypatch.setattr(LlmLocalizationRouter, "_call_gemini_generate", fake_gemini_generate)
    settings = Settings(
        llm_default_provider="gemini",
        llm_fallback_providers="mock",
        gemini_api_key="test-gemini-key",
        llm_redact_pii_for_cloud=True,
    )
    router = LlmLocalizationRouter(settings)
    suggestion = await router.suggest_translation(
        source_text="Contact ops@acme.io at 555-234-5678 for {workspace}.",
        source_locale="en-US",
        target_locale="es-MX",
    )
    assert len(captured_prompts) == 1
    assert suggestion.provider_used == "gemini"
    assert suggestion.pii_redacted is True
    assert suggestion.pii_redacted_count == 2
    assert "ops@acme.io" in suggestion.translated_text
    assert "555-234-5678" in suggestion.translated_text
    assert "{workspace}" in suggestion.translated_text


def test_glossary_compliance_rules() -> None:
    terms = [
        GlossaryTerm(
            id="t1",
            project_id="p1",
            source_term="Antigravity",
            target_locale="*",
            target_term="Antigravity",
            do_not_translate=True,
            case_sensitive=True,
            forbidden_variants_json=[],
        ),
        GlossaryTerm(
            id="t2",
            project_id="p1",
            source_term="Workspace",
            target_locale="es-MX",
            target_term="espacio de trabajo",
            do_not_translate=False,
            case_sensitive=False,
            forbidden_variants_json=["espacio laboral"],
        ),
    ]
    violations = check_glossary_compliance(
        "Open your Antigravity Workspace",
        "Abre tu espacio laboral de Antigravedades",
        "es-MX",
        terms,
    )
    codes = {v.rule_code for v in violations}
    assert "dnt_violation" in codes
    assert "glossary_violation" in codes
    assert "forbidden_term" in codes


@pytest.mark.asyncio
async def test_tm_search_and_ai_draft_workflow(client: AsyncClient) -> None:
    proj = (
        await client.post(
            "/api/v1/projects",
            json={"name": "TM & Mock AI", "target_locales": ["es-MX"]},
        )
    ).json()
    pid = proj["id"]

    await client.post(
        f"/api/v1/projects/{pid}/catalogs/import",
        json={
            "format": "json",
            "is_source": True,
            "content": '{"greeting": "Welcome back, {name}!", "cta": "Save changes"}',
        },
    )
    await client.post(
        f"/api/v1/projects/{pid}/tm",
        json={
            "target_locale": "es-MX",
            "source_text": "Save changes",
            "target_text": "Guardar cambios",
            "domain_tag": "ui",
        },
    )

    search_resp = await client.post(
        f"/api/v1/projects/{pid}/tm/search",
        json={"source_text": "Save changes", "target_locale": "es-MX"},
    )
    assert search_resp.status_code == 200
    assert search_resp.json()[0]["match_type"] == "exact"

    entries = (
        await client.get(f"/api/v1/projects/{pid}/catalogs/entries", params={"locale": "es-MX"})
    ).json()
    greeting_id = next(e["source_key_id"] for e in entries if e["key_name"] == "greeting")

    ai_resp = await client.post(
        f"/api/v1/projects/{pid}/catalogs/entries/{greeting_id}/translate",
        json={"locale": "es-MX"},
    )
    assert ai_resp.status_code == 200
    body = ai_resp.json()
    assert body["provider_used"] == "mock"
    assert "{name}" in body["entry"]["translation"]["translated_text"]
    assert body["entry"]["translation"]["status"] == "draft"

    batch_resp = await client.post(
        f"/api/v1/projects/{pid}/catalogs/translate-missing",
        json={"locale": "es-MX"},
    )
    assert batch_resp.status_code == 200
    assert batch_resp.json()["processed_count"] == 1
    assert batch_resp.json()["updated_key_names"] == ["cta"]
