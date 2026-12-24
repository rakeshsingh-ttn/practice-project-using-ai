# Support Ticket Management System

AI-assisted full-stack assessment project for creating, assigning, transitioning, commenting on, searching, and exporting support tickets.

> **Status:** Core implementation complete — ticket CRUD, enforced status state
> machine, comments, search/filter, and CSV export are implemented end to end
> with backend and frontend tests passing.
> An **AI support assistant** answers questions from the support documents, reads
> live tickets, and changes them after the user confirms:
> [design](./docs/ai-assistant.md) and [demo guide](./docs/ai-assistant-demo.md).
> Engineering foundation: [docs/project-foundation.md](./docs/project-foundation.md)

## Tech stack

| Layer | Stack |
|-------|--------|
| Backend | Python 3.13+, FastAPI, SQLAlchemy, Alembic, SQLite, UV |
| Frontend | React, TypeScript, Vite, Material UI, TanStack Query, Axios, React Router, React Hook Form, Zod |
| AI assistant | Gemini API, LangGraph, MCP Python SDK, Chroma, all-MiniLM-L6-v2 (local embeddings) |
| Tooling | Ruff, Black, MyPy, Pytest, ESLint, Prettier, Pre-commit, GitHub Actions |

Architecture details: [docs/architecture.md](./docs/architecture.md)

## Prerequisites

- Python 3.13+
- [UV](https://docs.astral.sh/uv/) package manager
- Node.js 20+ (LTS recommended)
- npm
- Git

## Repository structure

```text
new-project/
├── backend/          # FastAPI application (UV)
├── frontend/         # React + Vite SPA
├── data/             # Synthetic datasets (e.g. RAG knowledge pack)
├── docs/             # Planning & architecture (source of truth)
├── artifacts/        # Assessment artifacts
├── scripts/          # Bootstrap / seed / run helpers
├── .github/          # CI, PR & issue templates
└── .cursor/          # Cursor rules
```

Full tree: [docs/directory-structure.md](./docs/directory-structure.md)

## Synthetic RAG knowledge pack (C2 AI assistant)

Fictional support policies, FAQs, and guides for **Retrieval-Augmented Generation** when building an AI support assistant on this application.

| Resource | Path |
|----------|------|
| Knowledge pack (Markdown) | [data/support_assistant_rag_knowledge_base/](./data/support_assistant_rag_knowledge_base/) |
| Ingestion notes | [data/support_assistant_rag_knowledge_base/README.md](./data/support_assistant_rag_knowledge_base/README.md) |

How the assistant uses them: [docs/ai-assistant.md](./docs/ai-assistant.md).

Use these documents for **static** policy and how-to answers. Keep **live** tickets, comments, users, and statuses in the application database and retrieve them through authorized APIs or MCP tools—not by embedding the live database into a vector store. All content is synthetic; do not send client or company confidential data to public LLM APIs.

## Quick start

```bash
git clone --branch feature/c2-ai-assistant https://github.com/rakeshsingh-ttn/practice-project-using-ai.git
cd practice-project-using-ai
./scripts/bootstrap.sh
```

### Backend

```bash
cd backend
uv sync --group dev
cp .env.example .env
uv run alembic upgrade head            # create the SQLite schema
uv run python ../scripts/seed_db.py    # seed demo users + ~1000 synthetic tickets
uv run uvicorn app.main:app --reload
```

- API docs: http://localhost:8000/docs
- Health: http://localhost:8000/health

### AI assistant

The assistant needs the MCP server, in a second terminal:

```bash
cd backend
uv run python -m app.mcp_server        # ticket tools on http://127.0.0.1:8001/mcp
```

It also needs a Gemini key. [Create a free one](https://aistudio.google.com/apikey), add
`GEMINI_API_KEY=...` to `backend/.env` and restart the backend (`run_dev.sh` does that by
itself). Google may use what is sent with a free key, so use demo data only. Without a
key, everything else works.

Opening the assistant for the first time downloads the embedding model (about 80 MB).

Demo accounts (all use `DEMO_PASSWORD` from [scripts/seed_db.py](./scripts/seed_db.py)):

| Email | Role | Can see |
|-------|------|---------|
| `alice@example.com`, `bob@example.com` | agent | every ticket |
| `carol@example.com` | admin | every ticket |
| `dave@example.com`, `erin@example.com` | requester (customer) | only their own tickets |

> Data persists in `backend/data/tickets.db`. Re-running the seed script is
> idempotent (users upsert by email; tickets only load when the table is empty).
> To replace ticket data with a fresh ~1000-row synthetic set spanning ~5 years:
>
> ```bash
> uv run python ../scripts/seed_db.py --force
> ```

Useful UV commands:

```bash
uv sync --group dev          # install runtime + dev deps
uv run ruff check app tests  # lint
uv run black app tests       # format
uv run mypy app              # typecheck
uv run pytest                # tests
uv run alembic upgrade head  # migrations (after models exist)
```

### Frontend

```bash
cd frontend
npm install
cp .env.example .env
npm run dev
```

- App: http://localhost:5173

Useful npm commands:

```bash
npm run dev           # Vite dev server
npm run lint          # ESLint
npm run format        # Prettier write
npm run format:check  # Prettier check
npm run build         # production build
```

### All servers

```bash
./scripts/run_dev.sh    # backend, MCP server and frontend
```

## Environment variables

### Backend (`backend/.env`)

| Variable | Description | Example |
|----------|-------------|---------|
| `DATABASE_URL` | SQLAlchemy URL | `sqlite:///./data/tickets.db` |
| `CORS_ORIGINS` | Allowed origins (CSV) | `http://localhost:5173` |
| `APP_NAME` | OpenAPI title | `Support Ticket API` |
| `APP_ENV` | `development` \| `production` \| `test` | `development` |
| `LOG_LEVEL` | Logging level | `INFO` |
| `API_V1_PREFIX` | API mount prefix | `/api/v1` |
| `JWT_SECRET` | Signs login tokens, 32+ characters; required when `APP_ENV=production` | *(random value)* |
| `JWT_EXPIRE_MINUTES` | How long a login lasts | `480` |
| `GEMINI_API_KEY` | Key for the assistant's language model. Never commit it | *(your key)* |
| `GEMINI_MODEL` | Gemini model name | `gemini-3.5-flash-lite` |
| `MCP_SERVER_URL` | Address of the MCP server | `http://127.0.0.1:8001/mcp` |

### Frontend (`frontend/.env`)

| Variable | Description | Example |
|----------|-------------|---------|
| `VITE_API_URL` | Backend API base | `http://localhost:8000/api/v1` |

Root `.env.example` points at the package-specific examples.

## Development workflow

1. Create a branch: `cursor/<short-description>`
2. Install hooks once: `cd backend && uv run pre-commit install` (from repo root: `uv run --directory backend pre-commit install`)
3. Implement behind thin API / service layers — see Cursor rules under `.cursor/rules/`
4. Run lint, types, and tests before opening a PR
5. Open a PR using the template in `.github/PULL_REQUEST_TEMPLATE.md`

Git conventions: [docs/git-workflow.md](./docs/git-workflow.md)

## Tests

```bash
# Backend — unit + integration (state machine, CRUD, comments, search, export)
cd backend && uv run pytest

# Frontend — Vitest component/unit tests, then lint + production build
cd frontend && npm test && npm run lint && npm run build

# Assistant — quality of the document search, and the 12 scenarios with the real model
cd backend && uv run python ../scripts/evaluate_retrieval.py
cd backend && uv run python ../scripts/evaluate_assistant.py             # needs GEMINI_API_KEY
cd backend && uv run python ../scripts/evaluate_assistant.py questions   # the pack's questions
```

The automated tests need no key and no internet connection.

## Documentation

| Resource | Path |
|----------|------|
| Docs index | [docs/README.md](./docs/README.md) |
| Implementation plan | [docs/implementation-plan.md](./docs/implementation-plan.md) |
| API contract | [docs/api-contract.md](./docs/api-contract.md) |
| Acceptance criteria | [docs/acceptance-criteria.md](./docs/acceptance-criteria.md) |
| AI assistant: design | [docs/ai-assistant.md](./docs/ai-assistant.md) |
| AI assistant: demo guide | [docs/ai-assistant-demo.md](./docs/ai-assistant-demo.md) |
| RAG knowledge pack | [data/support_assistant_rag_knowledge_base/README.md](./data/support_assistant_rag_knowledge_base/README.md) |

## Known limitations (assessment scope)

- Login tokens cannot be revoked before they expire; logging out only removes the
  token from the browser tab. There is no sign-up or password reset.
- SQLite is used for local development; single-writer concurrency limits apply.
- API timestamps are serialized without an explicit UTC offset (naive ISO 8601)
  because SQLite stores naive datetimes; values are UTC by convention.
- CSV export returns the tickets the logged-in user created and does not include
  a comments column (one row per ticket), per the API contract.
- Limits of the assistant: [docs/ai-assistant.md](./docs/ai-assistant.md) §9.

See [docs/security.md](./docs/security.md).
