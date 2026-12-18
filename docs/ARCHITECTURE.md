# Binder Machine — MVP architecture and contracts

CLAUDE.md is the source of truth for principles, the data model and the doc-type list.
This file fixes the **contracts** between the parts of the MVP so they can be built
in parallel: the API, the pipeline stages, and the service interfaces. If you need to
change a contract, change it here in the same commit and say so in your report.

## End-to-end flow

```
Preparer                      API (FastAPI, /api/*)                 Worker (RQ)
--------                      ---------------------                 -----------
register / login  ─────────►  auth
create client + engagement ►  clients, engagements
upload files  ────────────►   uploads: store original in S3,
                              create upload row, enqueue ingest ──► ingest: split PDF / image
                                                                     to pages, render PNG,
                                                                     orientation, quality,
                                                                     text layer → pages rows
                                                                    ► classify: per page,
                                                                     LLM → doc_type, year,
                                                                     payer_hint, continuation
                                                                    ► assemble: group pages
                                                                     into documents (pure
                                                                     Python, deterministic)
                                                                    ► extract: per document,
                                                                     LLM + doc-type schema →
                                                                     fields (drafts)
                                                                    ► validate: deterministic
                                                                     rules → flags, cap
                                                                     confidence at 0.5,
                                                                     expected-docs check;
                                                                     engagement → review
review (page image + fields) ► documents, fields, flags: verify /
                              correct (verified_by/at, corrected_value,
                              audit_log)
export  ──────────────────►   exports: binder PDF + workpaper XLSX
                              (DRAFT watermark unless every field verified)
```

Engagement status: `intake` (no uploads) → `processing` (any upload not yet through
validate) → `review` (all processed) → `complete` (set by the preparer, allowed only when
every non-rejected document is `verified` and every `error` flag is resolved).

## Conventions every part follows

- **Routes** live under `/api` (see `app/main.py`). Routers other than auth/users declare
  their full paths. Every protected route takes `user: CurrentUser = Depends(current_user)`
  and passes `user.firm_id` to repos. A row of another firm is a **404**, never 403.
- **Repos** (`app/repos/`) are the only place with `select(`. Every function takes
  `firm_id` first after the session. Add functions; don't rewrite a repo file you
  don't own (re-read it right before an edit).
- **No PII in logs** — no field values, filenames, emails, page text or document bytes
  in log lines, exception messages that get logged, or job arguments. Log ids.
- **Audit**: every human change to a field, document, flag, expected document or
  engagement status writes `audit_log` (before/after as JSON-safe dicts).
- **Money** is parsed with `Decimal`, never float. Dates ISO. SSN `123-45-6789`,
  EIN `12-3456789` as canonical normalized forms.
- **Background work**: `app.queue.enqueue(func, *uuid_strings)` (call through the
  module). Jobs follow `app/jobs/_runtime.py`: an `async def run_<stage>(session, ...)`
  impl with explicit deps + a sync `<stage>_job(*uuid_strings)` RQ entrypoint.
- **Storage**: `app/services/storage.py` (`Storage` protocol, `object_key(...)`,
  `get_storage` dependency). Keys:
  - original upload: `object_key(firm, eng, "uploads", f"{upload_id}{ext}")`
  - page image: `object_key(firm, eng, "pages", f"{page_id}.png")` → `pages.s3_image_key`
  - page text layer: `object_key(firm, eng, "pages", f"{page_id}.txt")` (may be empty)
- **Tests**: `tests/conftest.py` gives `client`, `db_session`, `storage` (in-memory,
  wired into routes), `enqueued` (autouse: records jobs instead of Redis), `admin` /
  `other_firm_admin` (`AuthedUser` with `.headers`) and `register_firm(...)`. Every new
  route gets a cross-firm test (other firm's id → 404). Don't edit conftest.py: put
  helpers in your own test modules.
- Gates before you finish: `pytest`, `ruff check app tests`, `mypy app` (strict) all
  clean. See "Running checks" below.

## API contract

All bodies JSON unless noted. `extra="forbid"` on request schemas. Ids are UUIDs.
Timestamps ISO 8601 UTC.

### Clients & engagements (intake engineer)
| Method | Path | Body / query | Returns |
|---|---|---|---|
| POST | `/api/clients` | `{display_name, external_ref?, ssn_last4?}` (ssn_last4: exactly 4 digits) | `ClientOut` 201 |
| GET | `/api/clients` | | `ClientOut[]` (sorted by display_name) |
| GET | `/api/clients/{id}` | | `ClientOut` |
| PATCH | `/api/clients/{id}` | any of `{display_name, external_ref, ssn_last4}` | `ClientOut` |
| POST | `/api/clients/{id}/engagements` | `{tax_year}` (2000..current+1) | `EngagementOut` 201; 409 if that client already has that year |
| GET | `/api/engagements` | `?client_id=&status=` | `EngagementOut[]` newest first |
| GET | `/api/engagements/{id}` | | `EngagementDetail` |
| PATCH | `/api/engagements/{id}` | `{status}` | `EngagementOut`; 409 when `complete` isn't allowed (see above) |

`ClientOut = {id, display_name, external_ref, ssn_last4}`
`EngagementOut = {id, client_id, client_display_name, tax_year, status}`
`EngagementDetail = EngagementOut + {counts: {uploads, pages, documents, documents_verified, fields, fields_verified, open_flags, open_error_flags, expected_missing}}`

### Uploads & pages (intake engineer)
| Method | Path | Body | Returns |
|---|---|---|---|
| POST | `/api/engagements/{id}/uploads` | multipart, one or more `files` | `UploadOut[]` 201; each enqueues ingest |
| GET | `/api/engagements/{id}/uploads` | | `UploadOut[]` |
| POST | `/api/uploads/{id}/unlock` | `{password}` | `UploadOut`; only when status `needs_password`. Decrypts in-request with pikepdf, stores the decrypted PDF over the original, re-enqueues ingest. The password is never stored, queued or logged. 400 on wrong password |
| POST | `/api/uploads/{id}/retry` | | `UploadOut`; only when `failed` |
| GET | `/api/engagements/{id}/pages` | `?upload_id=` | `PageOut[]` ordered by upload, page_number |
| GET | `/api/pages/{id}/image` | | `image/png` bytes (auth required; frontend fetches as blob) |
| PATCH | `/api/pages/{id}` | `{doc_type?, rotation?}` (rotation ∈ 0/90/180/270, re-renders the stored PNG) | `PageOut`. A manual doc_type sets `classify_confidence=1.0` and writes audit_log |

Accepted types: PDF, PNG, JPEG, HEIC/HEIF, TIFF. Detect by magic bytes, not extension
or client MIME. Reject others with 415; reject files over `MAX_UPLOAD_MB` with 413.
`UploadOut = {id, engagement_id, original_filename, mime, status, page_count, created_at?}`
(original_filename is shown to the firm's own users; never logged.)
`PageOut = {id, upload_id, page_number, status, doc_type, tax_year_detected, payer_hint, is_continuation, classify_confidence, quality_score, rotation_applied}`

### Documents, fields, flags, expected documents (review engineer)
| Method | Path | Body | Returns |
|---|---|---|---|
| GET | `/api/engagements/{id}/documents` | | `DocumentOut[]` (with field summary counts) |
| GET | `/api/documents/{id}` | | `DocumentDetail` (fields ordered by schema order; each field carries its schema label, kind, box) |
| PATCH | `/api/documents/{id}` | `{status: "rejected"}` or `{doc_type, payer_name?}` (doc_type change: drop fields, re-enqueue extract) | `DocumentDetail` |
| POST | `/api/documents/{id}/verify` | | `DocumentDetail`: marks every field verified (as-is unless corrected) and document `verified`; 409 if any field is unreadable (null) without a correction |
| PATCH | `/api/fields/{id}` | `{action: "verify"}` or `{action: "correct", corrected_value}` or `{action: "unverify"}` | `FieldOut`. Re-runs deterministic validation for that document (flags refresh) |
| GET | `/api/engagements/{id}/flags` | `?include_resolved=` | `FlagOut[]` |
| POST | `/api/flags/{id}/resolve` | `{resolution_note}` (required, 1..2000 chars) | `FlagOut` |
| GET/POST | `/api/engagements/{id}/expected-documents` | POST `{doc_type, payer_name?}` source=manual | `ExpectedDocumentOut[]` / 201 |
| PATCH | `/api/expected-documents/{id}` | `{status: "waived"\|"expected"}` | `ExpectedDocumentOut` |
| POST | `/api/engagements/{id}/expected-documents/from-prior-year` | | copies the client's previous engagement's documents (doc_type, payer_name) as `prior_year` expectations; `ExpectedDocumentOut[]` |

`FieldOut = {id, document_id, field_key, label, kind, value_raw, value_normalized, confidence, source_page_id, bbox_norm, verified_by, verified_at, corrected_value, effective_value}` where `effective_value = corrected_value ?? value_normalized ?? value_raw`.
`DocumentOut = {id, engagement_id, doc_type, payer_name, tax_year_detected, page_ids, status, confidence, field_count, fields_verified, low_confidence_count}`
`FlagOut = {id, engagement_id, rule_key, severity, message, related_field_ids, resolved_by, resolution_note}` — flag messages must not contain field values (they are PII); say "Box 4 is not 6.2% of Box 3", not the amounts.

### Export (review engineer)
| Method | Path | Returns |
|---|---|---|
| GET | `/api/engagements/{id}/export/binder.pdf` | PDF: cover (client display name, tax year, firm, generated-at, DRAFT/FINAL), table of contents, one bookmarked section per doc type, each document's page images, a flags summary page, and a field summary per document. DRAFT watermark on every page unless all non-rejected documents are verified and all error flags resolved |
| GET | `/api/engagements/{id}/export/workpaper.xlsx` | XLSX: Summary sheet (counts, status, DRAFT/FINAL), one sheet per doc type (row per document, column per schema field, effective values, numbers as numbers), Flags sheet, Verification sheet (field, verified_by email, verified_at, corrected?) |

Both write an `audit_log` entry (`action="export"`). Exports are generated in-request
(small firms, bounded size) — no exports table.

## Pipeline contracts (AI-pipeline engineer, except ingest)

- **ingest** (`app/jobs/ingest.py`, intake engineer): `run_ingest(session, firm_id, upload_id, storage)`.
  Split PDFs with pypdf/pikepdf (encrypted → status `needs_password`, stop). Render
  each page to PNG with pdf2image at 200 DPI (images: Pillow, HEIC via pillow-heif, multi-
  frame TIFF = multiple pages). Fix orientation with pytesseract OSD (best-effort; failure
  → rotation 0). `quality_score` 0–1 from OpenCV (blur: variance of Laplacian, plus
  size/contrast), deterministic. Store PNG + text layer, create `pages` rows status
  `ready`, set upload `processed`, then call `app.jobs.pipeline.after_ingest(firm_id, upload_id)`.
  Any exception → upload `failed` (log the exception type + upload id only).
- **classify** (`app/jobs/classify.py`): per page → `LLMClient.classify_page(...)` →
  page doc_type / tax_year_detected / payer_hint / is_continuation / classify_confidence,
  status `classified`. Doc type must be in the closed taxonomy; anything else or
  uncertain → `OTHER`. Never invent payer names (null when not printed).
- **assemble** (`app/jobs/assemble.py`): pure Python. Consecutive pages of one upload
  group into one document when the later page `is_continuation` and has the same
  doc_type (or `BROKERAGE-PACKET` packets). `BLANK` pages are dropped. Document
  confidence = min page confidence. Creates `documents` rows status `classified`.
- **extract** (`app/jobs/extract.py`): per document with a schema in
  `app.schemas.doctypes.get_schema(doc_type)` → `LLMClient.extract_fields(...)` →
  `fields` rows (value_raw exactly as printed; null-unreadable fields are stored with
  `value_raw` = "" and confidence 0 so the reviewer sees the gap), `value_normalized`
  via `app/services/normalize.py`, document status `extracted`. Doc types without a
  schema go straight to `extracted` with no fields.
- **validate** (`app/jobs/validate.py` + `app/services/validation.py`, pure Python):
  field rules (format, ranges, cross-box arithmetic) and engagement rules (tax year ≠
  engagement year, duplicate documents, expected documents missing, low quality pages).
  Upsert flags by `(rule_key, related_field_ids)`; cap failing fields' confidence at
  0.5. When every upload of the engagement is processed, engagement → `review`.
- **pipeline** (`app/jobs/pipeline.py`): `after_ingest` enqueues classify; each stage
  enqueues the next for the same upload. Stages are idempotent (re-running replaces
  that upload's derived rows), so retry is safe.

### LLM interface (`app/services/llm.py`)

```python
class LLMClient(Protocol):
    async def classify_page(self, session, firm_id, *, image_png: bytes, text_layer: str,
                            engagement_id: UUID | None = None) -> PageClassification
    async def extract_fields(self, session, firm_id, *, doc_type: DocType, schema: DocTypeSchema,
                             images_png: list[bytes], text_layers: list[str],
                             engagement_id: UUID | None = None) -> ExtractionResult
def get_llm() -> LLMClient   # chosen by settings.llm_provider
```
- `AnthropicLLMClient`: Claude vision via the official `anthropic` SDK (`AsyncAnthropic`),
  model `settings.llm_model` (default `claude-opus-5-5`), structured outputs via
  `output_config={"format": {"type": "json_schema", ...}, "effort": "low"}`, image blocks
  `{"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": ...}}`.
  Check `stop_reason` (`refusal`, `max_tokens`) before parsing. Every call writes an
  `llm_calls` row (purpose, model, input/output tokens, latency) and never logs images,
  text or results.
- `FakeLLMClient`: deterministic, offline, reads the page text layer (keyword rules for
  the form titles; regex for labeled boxes). Exists so dev, demo and CI run without a
  key. It also writes `llm_calls` rows (model `"fake"`, 0 tokens).

### Doc-type schemas (`app/schemas/doctypes/`)
One module per type that has fields, each exporting `SCHEMA: DocTypeSchema`;
`get_schema(doc_type) -> DocTypeSchema | None`. `FieldSpec = {key, label, box, kind
(money|ssn|ein|tin|text|year|date|code|state|bool|percent), required}`. MVP schemas:
W2, 1099-INT, 1099-DIV, 1099-NEC, 1099-MISC, 1099-R, 1099-G, 1099-K, SSA-1099, 1098,
1098-T, 1098-E, 1099-B (summary totals only). Others: classified, no fields.

## Frontend (frontend engineer)

Next.js 14 App Router. `next.config.js` rewrites `/api/:path*` → `${BACKEND_URL:-http://backend:8000}/api/:path*`
so the browser talks to one origin. Access token in memory (zustand), refreshed via
`POST /api/auth/refresh` (cookie) on load and on 401. Never store tokens in
localStorage. Screens: login, register firm, clients list/create, client detail with
engagements, engagement workspace (upload dropzone + live status, documents list, flags,
expected docs, export), document review (page image with zoom/rotate, fields with
confidence badges, verify/correct with keyboard shortcuts), team (invite). shadcn/ui +
Tailwind. SWR for data, polling while the engagement is `processing`.

## Ownership (this build)

| Area | Owner | Files |
|---|---|---|
| Foundation, contracts, integration | lead | `app/main.py`, `app/config.py`, `app/services/storage.py`, `app/jobs/_runtime.py`, `app/queue.py`, `tests/conftest.py`, `pyproject.toml`, this doc |
| Intake | intake engineer | `routers/{clients,engagements,uploads,pages}.py`, `repos/{clients,engagements,uploads,pages}.py`, `jobs/ingest.py`, `services/imaging.py`, `schemas/{clients,engagements,uploads,pages}.py` |
| AI pipeline | pipeline engineer | `services/llm.py`, `services/normalize.py`, `services/validation.py`, `schemas/doctypes/*`, `jobs/{pipeline,classify,assemble,extract,validate}.py`, `repos/{documents,fields,flags,llm_calls}.py` (create/update for the pipeline) |
| Review + export + demo | review engineer | `routers/{documents,fields,flags,expected_documents,exports}.py`, `services/{binder,workpaper}.py`, `schemas/{documents,fields,flags,expected_documents}.py`, `repos/expected_documents.py`, review additions in `repos/{documents,fields,flags}.py`, `scripts/demo_seed.py` + synthetic fixtures |
| Frontend | frontend engineer | `frontend/**` |

## Running checks (cloud dev container)

There's no Docker in the agent container. Postgres 16, Redis, poppler and tesseract are
installed locally, and a shared virtualenv has every dependency.

```bash
. /tmp/claude-0/s/567877537477/scratchpad/devenv.sh <your-name>   # own test DB
cd /home/user/binder/backend
pytest -q -p no:cacheprovider
ruff check app tests
mypy app
```
Don't `pip install` into the shared venv; ask the lead for new dependencies.

## Contract changes after product review (supersede the sections above)

From docs/PRODUCT.md §9. Where these conflict with earlier sections, these win.

1. **Re-runs keep human work.** Pipeline stages match regenerated documents to existing
   ones by exact `page_ids`; unchanged documents keep their fields (incl. verification
   and corrections). Human-resolved flags are never deleted; unresolved flags whose rule
   no longer fires are deleted on re-validation.
2. **Blank vs unreadable.** Extraction reports per-field `present | blank | unreadable`.
   Rows are stored for `present` and `unreadable` (`value_raw=""`, confidence 0) only.
   `DocumentDetail.missing_fields` lists schema boxes without a row. A required box that
   is blank/unreadable raises `required_missing`. `corrected_value=""` = confirmed blank.
3. **Low confidence < 0.7** everywhere (`validation.LOW_CONFIDENCE_THRESHOLD`).
4. **Verify-all** (`POST /documents/{id}/verify`) is 409 until every low-confidence or
   flagged field has been verified individually.
5. **PATCH /documents/{id}** accepts `{payer_name}` alone (keeps fields).
6. **Completed engagements are read-only.** Mutations call
   `app.services.guards.require_editable_engagement` (404/409). Manual status changes:
   `review → complete` (any role, subject to the completion check) and
   `complete → review` (admin only). Others are system-driven.
7. **`DELETE /api/uploads/{id}`** (admin, 204): removes the upload, its pages, derived
   documents/fields/flags and all its storage objects; audit-logged without filename.
8. Uploads in `needs_password`/`failed` keep the engagement `processing`;
   `EngagementDetail.counts.uploads_needing_attention`.
9. **`GET /api/users`** → `[{id, email, role}]` for the caller's firm.
10. **`ALLOW_SIGNUP`** (default true for dev): when false, `register-firm` → 403.
11. Workpaper masks SSNs (`***-**-1234`); filenames end `_DRAFT` / `_FINAL`; binder cover
    lists still-missing expected documents.

12. **Status history and LLM cost** (owner-approved data-model change).
    `llm_calls.engagement_id` (nullable FK) attributes every call to its engagement;
    `LLMClient.classify_page` / `extract_fields` take `engagement_id=`. Every engagement
    status change, manual or system, goes through
    `repos.engagements.change_engagement_status` and writes `audit_log`
    `action="engagement_status_change"`, `after={"status", "trigger"}`, `user_id` NULL
    for system triggers (`upload`, `unlock`, `retry`, `delete_upload`, `pipeline`).
13. **`GET /api/auth/me`** → `{id, email, role, firm_id, firm_name}`.
14. **User deactivation** (owner-approved data-model change): `users.disabled_at`;
    `POST /api/users/{id}/deactivate` and `/reactivate` (admin, audited). See CLAUDE.md
    Auth. `UserOut` gains `disabled_at`.
15. **`flags.document_id`** (owner-approved data-model change): set by validation for
    document-level rules (field checks, cross-box arithmetic, required boxes,
    classified_other, tax_year_mismatch); null for engagement-wide rules (duplicates,
    expected documents, page quality). Not part of the flag's upsert identity;
    back-filled on existing flags by the migration and the next validation run.
    `FlagOut` gains `document_id`; the Flags tab links through it.

## As built (details the sections above leave open)

- **Extraction field status.** `ExtractedField.status ∈ present | blank | unreadable`;
  `value` is set only for `present`. Model confidence is clamped to
  `MAX_MODEL_CONFIDENCE`; a field failing a deterministic rule is capped at 0.5.
- **Field location.** The extraction schema asks for `page` (1-based) and `bbox`
  `{x, y, w, h}` as 0–1 fractions of that page's rendered image. Stored as
  `fields.source_page_id` + `fields.bbox_norm = {x, y, w, h}`; null when the model gave
  no valid box. Never synthesized.
- **Flag identity.** Validation upserts flags by `(rule_key, sorted related_field_ids,
  message if there are no related fields)` (`jobs/validate.flag_key`). Resolved flags are
  never changed or deleted by the pipeline; a doc-type change keeps resolved flags and
  only strips their now-dangling field ids.
- **Entry points other code calls:**
  - `jobs.validate.revalidate_engagement(session, firm_id, engagement_id)`: re-run every
    rule for the engagement (flags + expected-document receipt). Review routes call it via
    `services.review.revalidate` after any field/document change.
  - `jobs.validate.refresh_engagement_status(session, firm_id, engagement_id)`:
    intake/processing → review once every upload is processed and every non-blank page
    is in an extracted document. Also called after an upload delete.
  - `jobs.pipeline.after_manual_reclassify(firm_id, upload_id)`: enqueues assemble →
    extract → validate for the upload. `PATCH /api/pages/{id}` calls it after a doc_type
    change.
  - `jobs.pipeline.enqueue_extract_document(firm_id, document_id)` /
    `jobs.extract.extract_document_job`: re-extract one document after
    `PATCH /api/documents/{id}` changes its doc_type. That PATCH also pins the document's
    pages to the new type (confidence 1.0), so a later re-assembly agrees with the human.
- **From prior year** copies `(doc_type, payer_name)` of every non-rejected document of
  the client's latest earlier engagement as `prior_year` expectations; re-running is a
  no-op (matching on doc_type + case-insensitive payer); 404 when there is no earlier
  engagement.

## Security controls (from the security review)

- DB engines use `hide_parameters=True`, so driver errors never carry bound values
  (PII) into logs. JSON bodies containing NUL are rejected with 422; NUL is stripped
  from PDF text layers and model output.
- 422 responses list `type, loc, msg` only — never the rejected input.
- Workpaper cells holding strings are always written as text, never as formulas
  (`services/workpaper._append`).
- Ingest limits: at most `imaging.MAX_PAGES` (300) pages or frames per file; PDF pages
  render at ≤200 DPI and ≤2400 px on the long side whatever their MediaBox. Uploads: at
  most 25 files and 200 MB per request, `MAX_UPLOAD_MB` per file.
- Login: 10 failed attempts for one email in 15 minutes → 429 with `Retry-After`
  (`services/login_throttle.py`; Redis keys hold a hash of the email).
- `ENV` other than `development` means a real deployment: Secure refresh cookie, no
  `/docs`/`/openapi.json`, and startup fails on a JWT secret under 32 bytes or equal to
  the `.env.example` value.
- docker-compose publishes datastore ports on 127.0.0.1 only (Redis has no password and
  RQ jobs are pickled). Production needs its own compose override.
