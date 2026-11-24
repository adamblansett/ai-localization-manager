import pytest
from httpx import AsyncClient

from app.qa_checks.engine import run_deterministic_qa
from app.qa_checks.nuance import run_cultural_nuance_checks


def test_deterministic_qa_placeholders_tags_length_and_rtl() -> None:
    issues = run_deterministic_qa(
        "Hello <strong>{name}</strong>, {count, plural, one {# file} other {# files}}\n",
        "Hola {wrong_var} sin etiqueta",
        "en-US",
        "es-MX",
        max_length=15,
    )
    codes = {i.rule_code for i in issues}
    assert "placeholder_mismatch" in codes
    assert "tag_mismatch" in codes
    assert "max_length_exceeded" in codes
    assert "whitespace_mismatch" in codes

    rtl_issues = run_deterministic_qa(
        "Export ready for {locale}",
        "تم التصدير لـ {locale}\u2069",
        "en-US",
        "ar-SA",
    )
    rtl_codes = {i.rule_code for i in rtl_issues}
    assert "rtl_bidi_unbalanced" in rtl_codes
    assert "rtl_placeholder_isolation" in rtl_codes


def test_cultural_nuance_checks_across_locales() -> None:
    de_issues = run_cultural_nuance_checks(
        "Invoice $1,250.00 due 04/15/2026 — hit the ground running.",
        "Ihre Rechnung über $1,250.00 ist am 04/15/2026 fällig. Du kannst zahlen.",
        "en-US",
        "de-DE",
    )
    de_codes = {i.rule_code for i in de_issues}
    assert {
        "register_inconsistency",
        "date_format_nuance",
        "currency_format_nuance",
        "idiom_adaptation_check",
    } <= de_codes

    fr_issues = run_cultural_nuance_checks(
        "Are you ready?",
        "Tu es prêt? Vous pouvez continuer!",
        "en-US",
        "fr-FR",
    )
    fr_codes = {i.rule_code for i in fr_issues}
    assert "register_inconsistency" in fr_codes
    assert "punctuation_spacing_nuance" in fr_codes

    ja_issues = run_cultural_nuance_checks(
        "Action completed.",
        "操作が完了しました。次の処理を実行する。",
        "en-US",
        "ja-JP",
    )
    assert any(i.rule_code == "register_inconsistency" for i in ja_issues)


@pytest.mark.asyncio
async def test_qa_run_and_nuance_endpoint(client: AsyncClient) -> None:
    demo = (await client.post("/api/v1/projects/seed-demo")).json()
    pid = demo["id"]

    qa_resp = await client.post(f"/api/v1/projects/{pid}/qa/run", json={"include_nuance": True})
    assert qa_resp.status_code == 200
    assert qa_resp.json()["error_count"] >= 2

    findings_resp = await client.get(
        f"/api/v1/projects/{pid}/qa/findings", params={"severity": "error"}
    )
    assert findings_resp.status_code == 200
    rule_codes = {f["rule_code"] for f in findings_resp.json()}
    assert "placeholder_mismatch" in rule_codes
    assert "forbidden_term" in rule_codes

    nuance_resp = await client.post(
        f"/api/v1/projects/{pid}/qa/nuance-check",
        json={
            "source_text": "Touch base on 04/15/2026 for $99.00",
            "target_text": "Ihr Termin am 04/15/2026 kostet $99.00. Du bestätigst.",
            "source_locale": "en-US",
            "target_locale": "de-DE",
            "include_llm_advice": True,
        },
    )
    assert nuance_resp.status_code == 200
    data = nuance_resp.json()
    assert data["provider_used"] == "mock"
    assert any(i["rule_code"] == "register_inconsistency" for i in data["issues"])
