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
   Required: `DATABASE_URL`, `REDIS_URL`, `ANTHROPIC_API_KEY`, `S3_BUCKET`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_REGION`.
   The defaults in `.env.example` match the `postgres`/`redis` service names in `docker-compose.yml` and work out of the box for local dev.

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

## Development

Everything runs through `docker compose` — there's no expectation of a local Python or
Node toolchain. See `CLAUDE.md`'s "Environment rules" for the full policy.

- `make dev` — build and start all services with hot reload (`uvicorn --reload`, `next dev`)
- `make test` — run the backend pytest suite against the isolated `binder_test` database (never dev data)
- `make migrate` — apply Alembic migrations
- `make lint` — ruff + mypy on the backend, eslint on the frontend
- `make sh-backend` / `make sh-frontend` — open a shell in that service's container
- `make down` — stop and remove containers
- `make nuke` — stop and remove containers **and volumes** (prompts for confirmation; wipes postgres, redis, minio, node_modules)

## Backend conventions

- Every DB query goes through `app/repos/`, scoped by `firm_id`. A test enforces this by grepping for raw `session.query`/`select(...)` usage outside `repos/`.
- RQ jobs live in `app/jobs/`, one file per pipeline stage.
- mypy runs strict on `app/`, relaxed on `tests/`.
