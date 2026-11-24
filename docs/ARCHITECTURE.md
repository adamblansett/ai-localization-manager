# AI Content Localization & Translation Manager — Architecture Blueprint

## Overview

Open-source, self-hosted AI localization and translation management platform for multi-locale asset sync, translation memory QA, and cultural nuance alignment.

## Implemented Domain Modules (`backend/app/`)

- `db/` & `models/` — Async SQLAlchemy 2.0 persistence (`sqlite+aiosqlite` for local dev/CI, `postgresql+asyncpg` + `pgvector` `VECTOR(384)` for production) covering `projects`, `source_keys`, `translations`, `qa_findings`, `tm_segments`, `glossary_terms`, and `audit_events`.
- `catalogs/` — Multi-format i18n bundle parser/serializer (`json`, `po`, `arb`, `markdown`), SHA-256 key-diff & stale detection, placeholder extraction (ICU, Mustache, printf, JS template), and locale parity matrix computation.
- `tm_glossary/` — Deterministic 384-dim feature-hashing embeddings, blended cosine + lexical TM search, auto-harvest on approval, and strict termbase / DNT / forbidden-variant enforcement.
- `llm/` — Local-first routing (`tm_exact` -> `mock` / `ollama` / `gemini`) with reversible PII scrubbing (`redact_pii` / `restore_pii`) that preserves i18n placeholders before outbound cloud calls.
- `qa_checks/` — Deterministic placeholder, HTML/Markdown tag, length, whitespace, RTL BiDi isolate checks, and cultural nuance diagnostics (register consistency, US date/currency drift, French typographic spacing, US idiom flags).
- `review/` — Human-in-the-loop linguist approval queue with QA-error blocker guardrails, accented & RTL-mirror pseudo-localization, CI release gate evaluator, multi-format exporter, immutable audit trail, and idempotent `global-saas-platform` demo seeder.

## REST API Surface (`/api/v1`)

- **Health:** `GET /health`, `GET /health/live`, `GET /health/ready`
- **Projects:** `GET /projects`, `POST /projects`, `POST /projects/seed-demo`, `GET /projects/{id}`, `DELETE /projects/{id}`
- **Catalogs & AI Drafting:** `POST /projects/{id}/catalogs/import`, `GET /projects/{id}/catalogs/parity`, `GET /projects/{id}/catalogs/entries`, `PUT /projects/{id}/catalogs/entries/{key_id}/translations/{locale}`, `POST /projects/{id}/catalogs/entries/{key_id}/translate`, `POST /projects/{id}/catalogs/translate-missing`
- **Translation Memory & Glossary:** `GET/POST/DELETE /projects/{id}/tm`, `POST /projects/{id}/tm/search`, `GET/POST/DELETE /projects/{id}/glossary`
- **QA & Cultural Nuance:** `POST /projects/{id}/qa/run`, `GET /projects/{id}/qa/findings`, `POST /projects/{id}/qa/nuance-check`
- **Review & Release:** `GET /projects/{id}/review/queue`, `POST /projects/{id}/review/translations/{tr_id}/decision`, `POST /projects/{id}/review/pseudo-localize`, `POST /projects/{id}/review/ci-gate`, `GET /projects/{id}/review/export`, `GET /projects/{id}/review/audit`

## Security & Operational Invariants

1. **Fail-Fast Production Validation:** `validate_production_security()` refuses startup in `APP_ENV=production` if default dev secrets or wildcard CORS origins remain active.
2. **Cloud PII Redaction:** Outbound cloud LLM adapters scrub PII into reversible tokens when `LLM_REDACT_PII_FOR_CLOUD=true`.
3. **Human-in-the-Loop Approvals:** AI drafts stay in `draft` state; transitioning to `approved` requires an explicit linguist decision, blocks on unresolved `error` QA findings unless `force_approve=true` with justification, and records an immutable `AuditEvent`.
4. **Non-Root Containers:** Both the FastAPI API image and Nginx frontend image run as non-root users with `/api/v1/health/live` and `/api/v1/health/ready` probes.
