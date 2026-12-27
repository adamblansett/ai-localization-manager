# AI Content Localization & Translation Manager — Architecture Blueprint

## Overview

Open-source, self-hosted AI localization and translation management platform for multi-locale asset sync, translation memory QA, and cultural nuance alignment.

## Implemented Domain Modules (`backend/app/`)

- `core/` — Typed `Settings`, fail-fast production security validation (`validate_production_security`), HS256 JWT + PBKDF2-SHA256 auth (`security.py`), in-memory/Redis sliding-window rate limiting with `/metrics` exemption (`rate_limit.py`), Prometheus metrics registry (`metrics.py`), OpenTelemetry + live telemetry gauge refresh (`telemetry.py`), and ASGI security/timing middleware (`middleware.py`).
- `db/`, `models/` & `alembic/` — Async SQLAlchemy 2.0 persistence (`sqlite+aiosqlite` for local dev/CI, `postgresql+asyncpg` + `pgvector` `VECTOR(384)` with HNSW index in `0001_initial_schema.py`, plus SHA-256 audit hash-chain columns in `0002_audit_hash_chain.py`) covering `users`, `projects`, `source_keys`, `translations`, `qa_findings`, `tm_segments`, `glossary_terms`, `audit_events`, `background_jobs`, and `git_integrations`.
- `catalogs/` — Multi-format i18n bundle parser/serializer (`json`, `po`, `arb`, `markdown`, `xliff`, `android_xml`, `ios_strings`), shared `apply_bundle_import`, SHA-256 key-diff & stale detection, placeholder extraction, and locale parity matrix computation.
- `tm_glossary/` — Deterministic 384-dim feature-hashing embeddings, native `pgvector` `<=>` cosine ordering on PostgreSQL + blended cosine/lexical TM search, auto-harvest on approval, and strict termbase / DNT / forbidden-variant enforcement.
- `llm/` — Local-first routing (`tm_exact` -> `mock` / `ollama` / `gemini`) with reversible PII scrubbing (`redact_pii` / `restore_pii`) before outbound cloud calls and metrics instrumentation.
- `qa_checks/` — Deterministic placeholder, HTML/Markdown tag, length, whitespace, RTL BiDi isolate checks, and cultural nuance diagnostics.
- `review/` — Human-in-the-loop linguist approval queue with QA-error blocker guardrails, accented & RTL-mirror pseudo-localization, CI release gate evaluator with missing-key telemetry, multi-format exporter, SHA-256 hash-chained immutable audit trail + verification (`verify_audit_chain`), and idempotent demo seeder.
- `workers/` — Celery Worker + Celery Beat periodic schedule runner (`audit_chain_integrity_check`, `qa_missing_key_gate_sweep`, `stale_translation_qa_refresh`) with `inline` dev/offline execution mode and asyncio `JobEventBus` for SSE streaming.
- `integrations/` & `cli/` — GitHub Contents/PR sync integration and standalone `l10n-gate` CLI + `.github/actions/l10n-gate/action.yml`.

## REST API Surface (Root & `/api/v1`)

- **Health & Observability:** `GET /metrics` (root, rate-limit exempt), `GET /api/v1/health`, `GET /api/v1/health/live`, `GET /api/v1/health/ready`, `GET /api/v1/metrics`, `GET /api/v1/metrics/summary`
- **Workers (Celery Beat & On-Demand):** `GET /api/v1/workers/schedules`, `POST /api/v1/workers/tasks/{task_key}/run`
- **Auth & RBAC:** `POST /auth/register`, `POST /auth/login`, `GET /auth/me`, `GET /auth/users`, `GET /auth/demo-accounts`
- **Projects:** `GET /projects`, `POST /projects`, `POST /projects/seed-demo`, `GET /projects/{id}`, `DELETE /projects/{id}`
- **Catalogs & AI Drafting:** `POST /projects/{id}/catalogs/import`, `POST /projects/{id}/catalogs/upload`, `GET /projects/{id}/catalogs/parity`, `GET /projects/{id}/catalogs/entries`, `PUT /projects/{id}/catalogs/entries/{key_id}/translations/{locale}`, `POST /projects/{id}/catalogs/entries/{key_id}/translate`, `POST /projects/{id}/catalogs/translate-missing`
- **Translation Memory & Glossary:** `GET/POST/DELETE /projects/{id}/tm`, `POST /projects/{id}/tm/search`, `GET/POST/DELETE /projects/{id}/glossary`
- **QA & Cultural Nuance:** `POST /projects/{id}/qa/run`, `GET /projects/{id}/qa/findings`, `POST /projects/{id}/qa/nuance-check`
- **Review & Release:** `GET /projects/{id}/review/queue`, `POST /projects/{id}/review/translations/{tr_id}/decision`, `POST /projects/{id}/review/pseudo-localize`, `POST /projects/{id}/review/ci-gate`, `GET /projects/{id}/review/export`, `GET /projects/{id}/review/audit`, `GET /projects/{id}/review/audit/verify`
- **Jobs & Git Sync:** `GET /projects/{id}/jobs`, `GET /projects/{id}/jobs/{job_id}`, `GET /projects/{id}/jobs/events`, `POST /projects/{id}/jobs/batch-translate`, `POST /projects/{id}/jobs/qa-scan`, `GET/PUT /projects/{id}/git`, `POST /projects/{id}/git/pull`, `POST /projects/{id}/git/export-pr`

## Security & Operational Invariants

1. **Fail-Fast Production Validation:** `validate_production_security()` refuses startup in `APP_ENV=production` if default dev secrets, wildcard CORS origins, or `AUTH_AUTO_SEED_DEMO_USERS=true` remain active.
2. **RBAC Boundaries:** Only `admin` and `linguist` roles may approve/reject translations; `admin` and `localization_engineer` manage projects; `viewer` is strictly read-only.
3. **Cloud PII Redaction:** Outbound cloud LLM adapters scrub PII into reversible tokens when `LLM_REDACT_PII_FOR_CLOUD=true`.
4. **Human-in-the-Loop Approvals:** AI drafts stay in `draft` state; transitioning to `approved` blocks on unresolved `error` QA findings unless `force_approve=true` with justification, binds the authenticated user in `AuditEvent`, and auto-harvests into TM.
