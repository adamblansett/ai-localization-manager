# AI Content Localization & Translation Manager

> Open-source, self-hosted AI localization and translation management platform for multi-locale asset sync, semantic translation memory QA, cultural nuance alignment, and release engineering gates.

**Roadmap Stage:** Phase 2 — Administrative, Quality & Specialized Additions · **Status:** Production-Hardened v1.0

## Implemented Capabilities

- **Multi-Locale Asset Sync & Uploads (`backend/app/catalogs/`):** Round-trip parsing, serialization, and multipart file upload (`POST /catalogs/upload`) across **JSON**, **PO** (GNU gettext), **ARB** (Flutter), **Markdown**, **XLIFF 2.0/1.2**, **Android `strings.xml`**, and **iOS `.strings`** with SHA-256 key-diff and stale-translation detection.
- **Translation Memory & Glossary (`backend/app/tm_glossary/`):** Versioned **Alembic** migrations (`0001_initial_schema.py`) with PostgreSQL **`pgvector` HNSW** index (`vector_cosine_ops`) and native `<=>` cosine ordering (plus SQLite dev/CI fallback), deterministic 384-dim embeddings, blended cosine + lexical fuzzy search, automatic TM harvesting on approval, and strict termbase / DNT / forbidden-variant rules.
- **Deterministic QA & Cultural Nuance (`backend/app/qa_checks/`):** Validation of `{var}` / `{{var}}` / `%(name)s` / `%1$s` / `${var}` / ICU `{count, plural, ...}` placeholders, HTML/Markdown tag balance, `maxLength` & locale expansion budgets, RTL Unicode BiDi balance & placeholder isolation (`\u2068...\u2069`), formality register consistency (`es`, `de`, `fr`, `ja`), US date/currency drift, French double-punctuation spacing, and idiom adaptation flags.
- **Local-First LLM Routing & Cloud PII Redaction (`backend/app/llm/`):** Routes `tm_exact` hits first, then `mock` (offline deterministic translator), local **Ollama**, or **Gemini** with reversible PII scrubbing (`EMAIL`, `PHONE`, `SSN`, `CREDIT_CARD`, `IPV4`, `API_KEY`) prior to outbound cloud calls while preserving i18n placeholders.
- **JWT Auth, RBAC, Rate Limiting & Telemetry (`backend/app/core/`):** HS256 JWT authentication + PBKDF2-SHA256 passwords (`admin`, `localization_engineer`, `linguist`, `viewer`), sliding-window rate limiting (`memory` / Redis ZSET), OpenTelemetry FastAPI hook, and Prometheus `/api/v1/metrics` + `/api/v1/metrics/summary`.
- **Async Workers, Git Sync & CLI Gate (`backend/app/workers/`, `backend/app/integrations/`, `backend/app/cli/`):** Celery + Redis (and `inline` dev mode) background jobs with SSE progress stream (`/jobs/events`), GitHub source pull & PR export (`/git/pull`, `/git/export-pr`), standalone `l10n-gate` CLI, and composite GitHub Action (`.github/actions/l10n-gate/action.yml`).
- **Interactive Workbench & E2E (`frontend/`):** React 18 + TypeScript + Tailwind workbench with `AuthGate`, file upload, live job status, RTL editor, TM/Glossary manager, QA/Nuance analyzer, Git PR preview, and Chromium Playwright E2E suite.

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for module details and API routes.

## Quickstart

### Backend (Local Dev, Migrations & Tests)

```bash
cd backend
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
alembic upgrade head
uvicorn app.main:app --reload --port 8000
```

Verify lint, types, tests, and CLI:

```bash
ruff check app tests
mypy app
pytest -v
l10n-gate --help
```

### Frontend (Local Dev, Unit & Playwright E2E)

```bash
cd frontend
npm ci
npm run dev
```

Verify typecheck, Vitest unit tests, production bundle, dependency audit, and live Playwright E2E:

```bash
npx tsc --noEmit
npm run test
npm run build
npm audit --omit=dev --audit-level=high
npm run test:e2e
```

### Docker Compose

```bash
docker compose up --build
# Optional Celery worker profile:
docker compose --profile worker up --build
```

- Frontend UI: `http://localhost:3000`
- Backend API & OpenAPI Docs: `http://localhost:8000/docs`
- Prometheus Metrics: `http://localhost:8000/api/v1/metrics`

### CI Missing-Key Gate CLI

```bash
l10n-gate check --api-url http://localhost:8000 --project-id <PROJECT_ID> --token "$L10N_TOKEN"
```

---

## License

Licensed under the [MIT License](LICENSE).

---

## Production Deployment & Custom Engineering

Need this platform deployed privately in your VPC, integrated with internal systems, or reviewed for production readiness?

- **Architecture Case Study:** [https://adamblansett.com/portfolio/ai-localization-manager/](https://adamblansett.com/portfolio/ai-localization-manager/)
- **Related Solution / Service:** [Private Self-Hosted AI Solutions](https://adamblansett.com/solutions/)
- **Next Steps:** [Book a free 30-minute call](https://adamblansett.com/book/) or start with a fixed-scope [48-Hour Codebase Audit ($2,500)](https://adamblansett.com/services/#codebase-audit). Size your private GPU stack with the [LLM GPU & VRAM Calculator](https://adamblansett.com/tools/llm-gpu-calculator/).
