# Binder Machine

AI prep workbench for small CPA firms (1–10 people). Client tax-document shoebox in → review-ready workpaper package out. Core loop: Upload → Classify → Extract → Verify → Bind → Export.

## Non-negotiable principles
1. Every AI output is a draft. Nothing is final until a human verifies it. Every extracted field tracks verified_by / verified_at / corrected_value.
2. Deterministic where possible. Validation flags and cross-checks are pure Python rules, never LLM judgment.
3. Pages are the atomic unit. PDFs are split to pages immediately; documents are reconstructed from classified pages.
4. Tenancy from day one. firm_id on every table, enforced by a repository layer. No query without firm_id.
5. PII never appears in application logs — not field values, not document bytes. Ever.

## Stack
- Backend: Python 3.12, FastAPI, SQLAlchemy 2.0, Alembic, RQ + Redis for jobs, pytest, ruff, mypy
- Frontend: Next.js 14 App Router, TypeScript, Tailwind, shadcn/ui, zustand, SWR
- DB: Postgres 16 (JSONB for extracted payloads). Object storage: S3, SSE-KMS, keys namespaced {firm_id}/{engagement_id}/{uuid}
- AI: Anthropic API (Claude vision) for page classification and field extraction. Wrapper in app/services/llm.py logs tokens/cost to an llm_calls table, never logs images or extracted values.
- PDF/imaging: pypdf, pikepdf, pdf2image (poppler), Pillow + pillow-heif, OpenCV, pytesseract (orientation only), reportlab, openpyxl
- Deploy target: docker-compose (postgres, redis, backend, worker, frontend)

## Data model (authoritative)
firms(id, name, created_at)
users(id, firm_id, email, password_hash, role[admin|preparer])
clients(id, firm_id, display_name, external_ref, ssn_last4)
engagements(id, firm_id, client_id, tax_year, status[intake|processing|review|complete])
uploads(id, firm_id, engagement_id, uploaded_by[user|client_link], original_filename, s3_key, mime, status[received|processing|processed|needs_password|failed])
pages(id, firm_id, upload_id, page_number, s3_image_key, rotation_applied, quality_score, status, doc_type, tax_year_detected, payer_hint, is_continuation, classify_confidence)
documents(id, firm_id, engagement_id, doc_type, payer_name, tax_year_detected, page_ids jsonb, status[classified|extracted|verified|rejected], confidence)
fields(id, firm_id, document_id, field_key, value_raw, value_normalized, confidence, source_page_id, bbox_norm jsonb nullable, verified_by nullable, verified_at nullable, corrected_value nullable)
expected_documents(id, firm_id, engagement_id, doc_type, payer_name, source[prior_year|manual], status[expected|received|waived])
flags(id, firm_id, engagement_id, rule_key, severity[info|warn|error], message, related_field_ids jsonb, resolved_by nullable, resolution_note nullable)
audit_log(id, firm_id, user_id, action, entity_type, entity_id, before jsonb, after jsonb, ts)
llm_calls(id, firm_id, purpose, model, input_tokens, output_tokens, latency_ms, ts)

## Doc-type taxonomy (closed set — never add without instruction)
W2, 1099-INT, 1099-DIV, 1099-B, 1099-R, 1099-NEC, 1099-MISC, 1099-G, 1099-K, SSA-1099, 1098, 1098-T, 1098-E, K1-FACE, BROKERAGE-PACKET, PROPERTY-TAX, CHARITABLE-RECEIPT, PRIOR-YEAR-RETURN, ID-DOCUMENT, OTHER, BLANK
Classification rule: when uncertain between two types, choose OTHER. Never invent payer names.

## Conventions
- Repos in app/repos/ — every query function takes firm_id explicitly. A pytest greps for raw session.query usage outside repos and fails the build.
- RQ jobs in app/jobs/, one file per pipeline stage. Services in app/services/. Doc-type schemas in app/schemas/doctypes/, one module per type, exposing get_schema(doc_type) registry.
- Extraction prompts must instruct: return null for unreadable fields, never guess; per-field confidence 0–1; amounts as strings exactly as printed.
- Confidence capping: any field failing a deterministic validation rule is capped at 0.5.
- All timestamps UTC. Currency as Decimal. SSN/EIN canonical formats. Dates ISO.
- Makefile targets: dev, test, migrate, lint, eval-classify, eval-extract, demo-seed.

## Environment rules
- No host toolchain. The dev machine has no local Python or Node — every command
  runs through `docker compose` via the Makefile (`make dev`, `make test`,
  `make migrate`, `make lint`, `make sh-backend`, `make sh-frontend`, `make down`,
  `make nuke`). Never suggest running `python`, `pip`, `pytest`, `alembic`, `node`,
  `npm`, or `npx` directly on the host.
- Dependencies live in named volumes or the image, never on the bind-mounted
  source tree. The frontend's `node_modules` is a named volume
  (`frontend_node_modules`) layered over the bind mount so container-built
  binaries survive; the backend installs into the image's site-packages, which
  the `./backend:/app` bind mount doesn't shadow.
- The test DB is isolated. `make test` runs against `TEST_DATABASE_URL`
  (`binder_test`), a separate database from `DATABASE_URL` (`binder`) created by
  `docker/postgres/init-test-db.sh` on first Postgres init. Tests never touch dev
  data. (If the `postgres_data` volume predates this script, `make nuke` to pick
  it up.)
- Local object storage is MinIO, reached via `S3_ENDPOINT_URL`. `AWS_ACCESS_KEY_ID`
  / `AWS_SECRET_ACCESS_KEY` double as MinIO's root credentials locally. Prod
  points at real S3 + SSE-KMS with zero code changes: unset `S3_ENDPOINT_URL` and
  supply real AWS credentials — the storage code (wired in a follow-up task)
  must treat `S3_ENDPOINT_URL` as optional for exactly this reason.

## Current phase
Update this line as we go: PHASE 0 — Foundation.
