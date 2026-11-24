# AI Content Localization & Translation Manager

> Open-source, self-hosted AI localization and translation management platform for multi-locale asset sync, semantic translation memory QA, cultural nuance alignment, and release engineering gates.

**Roadmap Stage:** Phase 2 — Administrative, Quality & Specialized Additions · **Status:** Implemented MVP

## Implemented Capabilities

- **Multi-Locale Asset Sync (`backend/app/catalogs/`):** Round-trip parsing and serialization for **JSON** (nested dot-notation), **PO** (GNU gettext `msgctxt`/`msgid`/`msgstr`), **ARB** (Flutter `@@locale` & `@key` metadata), and **Markdown** (YAML frontmatter + heading sections) with SHA-256 key-diff and stale-translation detection.
- **Translation Memory & Glossary (`backend/app/tm_glossary/`):** Dialect-aware persistence (`pgvector` `VECTOR(384)` on PostgreSQL, JSON vectors on SQLite), deterministic 384-dim feature-hashing embeddings, blended cosine + lexical fuzzy search, automatic TM harvesting on linguist approval, and strict termbase / Do-Not-Translate / forbidden-variant rules.
- **Deterministic QA & Cultural Nuance (`backend/app/qa_checks/`):** Automated validation of `{var}` / `{{var}}` / `%(name)s` / `%1$s` / `${var}` / ICU `{count, plural, ...}` placeholders, HTML/Markdown tag balance, `maxLength` & locale expansion budgets, RTL Unicode BiDi balance & placeholder isolation (`\u2068...\u2069`), formality register consistency (`es`, `de`, `fr`, `ja`), US date/currency format drift, French double-punctuation spacing, and idiom adaptation flags.
- **Local-First LLM Routing & Cloud PII Redaction (`backend/app/llm/`):** Routes exact TM hits first, then `mock` (offline deterministic translator preserving placeholders and glossary), local **Ollama**, or **Gemini** with automatic reversible PII scrubbing (`EMAIL`, `PHONE`, `SSN`, `CREDIT_CARD`, `IPV4`, `API_KEY`) prior to outbound cloud calls while preserving i18n placeholders.
- **Human-in-the-Loop Release Workflows (`backend/app/review/`):** Linguist sign-off queue blocking approval on unresolved QA errors (unless overridden with explicit `force_approve` + audit comment), accented & RTL-mirror pseudo-localization, CI missing-key / stale / QA release gate (`exit_code` 0 or 1), multi-format bundle export, and immutable audit trail.
- **Interactive Workbench (`frontend/src/`):** React 18 + TypeScript + Tailwind workbench with project/locale sidebar, side-by-side RTL-aware editor, bundle importer, semantic TM & glossary manager, QA & cultural nuance analyzer, and release gate / export controls.

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for module details and API routes.

## Quickstart

### Backend (Local Dev & Tests)

```bash
cd backend
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
uvicorn app.main:app --reload --port 8000
```

Verify lint, types, and tests:

```bash
ruff check app tests
mypy app
pytest -v
```

### Frontend (Local Dev & Tests)

```bash
cd frontend
npm ci
npm run dev
```

Verify typecheck, unit tests, production bundle, and dependency audit:

```bash
npx tsc --noEmit
npm run test
npm run build
npm audit --omit=dev --audit-level=high
```

### Docker Compose

```bash
docker compose up --build
```

- Frontend UI: `http://localhost:3000`
- Backend API & OpenAPI Docs: `http://localhost:8000/docs`

### CI Missing-Key Gate Example

```bash
curl -fsS -X POST http://localhost:8000/api/v1/projects/<PROJECT_ID>/review/ci-gate \
  -H "Content-Type: application/json" \
  -d '{"fail_on_missing":true,"fail_on_stale":true,"fail_on_qa_errors":true}'
```

---

## License

Licensed under the [MIT License](LICENSE).
