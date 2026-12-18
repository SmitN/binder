# Binder Machine

AI prep workbench for small CPA firms. Upload → Classify → Extract → Verify → Bind → Export.

See `CLAUDE.md` for product principles, data model, and conventions.

## Stack

- Backend: Python 3.12, FastAPI, SQLAlchemy 2.0 (async), Alembic, RQ + Redis
- Frontend: Next.js 14 (App Router), TypeScript, Tailwind, shadcn/ui, zustand, SWR
- DB: Postgres 16. Object storage: S3.
- AI: Anthropic API (Claude vision)

## Layout

```
backend/
  app/
    main.py          FastAPI app, /healthz
    config.py         Settings (env vars)
    db.py              SQLAlchemy async engine/session
    redis_client.py     Redis client
    queue.py             RQ queue (worker)
    repos/                 firm_id-scoped data access
    services/                business logic (e.g. llm.py wrapper)
    jobs/                      RQ job definitions, one per pipeline stage
    schemas/doctypes/            per-doc-type field schemas
  alembic/               migrations
  tests/                  pytest suite + fixtures
frontend/
  app/                  Next.js App Router pages
  components/            UI components
  lib/                     shared helpers
  store/                    zustand stores
docker-compose.yml
Makefile
.env.example
```

## Setup

1. Copy the env file and fill in secrets:
   ```
   cp .env.example .env
   ```
   The defaults in `.env.example` match the service names in `docker-compose.yml`
   (Postgres, Redis, MinIO for S3) and work out of the box for local dev, with the
   offline fake LLM (`LLM_PROVIDER=fake`), so no API key is needed to try the app.

2. Bring up the stack (Postgres, Redis, backend, worker, frontend):
   ```
   make dev
   ```
   - API: http://localhost:8000 (health check at `/healthz`)
   - Frontend: http://localhost:3000

3. Run migrations (once the DB is up):
   ```
   make migrate
   ```

4. Load the demo data (a sample firm, client and two tax years of synthetic forms
   pushed through the whole pipeline):
   ```
   make demo-seed
   ```
   Then sign in at http://localhost:3000 as `demo@example.com` / `binder-demo-2025`.
   Every document is a synthetic "SAMPLE — NOT A REAL TAX DOCUMENT" form.

## AI provider

- `LLM_PROVIDER=fake` (default): deterministic and offline. It reads the PDF text
  layer of the synthetic forms, so it's good for dev, demos and CI, but it can't read
  real scans.
- `LLM_PROVIDER=anthropic`: Claude vision for page classification and field
  extraction. Set `ANTHROPIC_API_KEY` (and optionally `LLM_MODEL`). Every call is
  recorded in `llm_calls` (tokens, latency, engagement) — never images or values.

Measure accuracy before trusting a provider:

```
make eval-classify
make eval-extract
```

Both run a labeled synthetic set (every supported form, a second tax year, blank and
illegible boxes, a continuation page, a blank page) and report doc-type / year /
field accuracy, "guessed" values (a value where the box was blank or illegible) and
"confident but wrong" counts. With `LLM_PROVIDER=anthropic` they make billed API calls
and ask for `--yes` first (`make sh-backend`, then
`python -m scripts.eval --stage extract --yes`). Real-scan accuracy still needs a
labeled set of the firm's own (redacted) documents.

## Before a pilot with real client data

- Set `ENV=production`, a random `JWT_SECRET_KEY` (32+ bytes) and `ALLOW_SIGNUP=false`.
  The API refuses to start with the example secret outside development.
- Point storage at real S3 with SSE-KMS (`S3_KMS_KEY_ID`; unset `S3_ENDPOINT_URL`).
- Use a production compose override: no `--reload`, no published Postgres/Redis/MinIO
  ports, real datastore passwords, HTTPS in front of the frontend.
- Run `make eval-extract` against the Anthropic provider and review the numbers.
- When someone leaves the firm, an admin deactivates them on the Team page: it takes
  effect on their next request.
- Known gap: no client upload links yet. See docs/PRODUCT.md.

## Development

Everything runs through `docker compose` — there's no expectation of a local Python or
Node toolchain. See `CLAUDE.md`'s "Environment rules" for the full policy.

- `make dev` — build and start all services with hot reload (`uvicorn --reload`, `next dev`)
- `make test` — run the backend pytest suite against the isolated `binder_test` database (never dev data)
- `make migrate` — apply Alembic migrations
- `make lint` — ruff + mypy on the backend, eslint on the frontend
- `make demo-seed` — load the synthetic demo firm (idempotent)
- `make eval-classify` / `make eval-extract` — accuracy eval of the configured LLM provider
- `make sh-backend` / `make sh-frontend` — open a shell in that service's container
- `make down` — stop and remove containers
- `make nuke` — stop and remove containers **and volumes** (prompts for confirmation; wipes postgres, redis, minio, node_modules)

## Backend conventions

- Every DB query goes through `app/repos/`, scoped by `firm_id`. A test enforces this by grepping for raw `session.query`/`select(...)` usage outside `repos/`.
- RQ jobs live in `app/jobs/`, one file per pipeline stage.
- mypy runs strict on `app/`, relaxed on `tests/`.
