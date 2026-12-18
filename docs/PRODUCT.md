# Binder Machine — Product spec (MVP)

Owner: product. Source of truth for *what* we ship and how we know it works.
CLAUDE.md owns principles, data model and taxonomy; ARCHITECTURE.md owns the API and
pipeline contracts. Where this doc says **Decision:**, it closes a question those leave
open. Where it says **Change requested:**, the contract should change (see section 9).

---

## 1. Problem and target user

**The preparer** (staff accountant or the owner at a 1–10 person CPA firm), February to
April. Each client hands over a "shoebox": a dozen PDFs from portals, phone photos of a
W-2 taken on a kitchen table, a password-protected brokerage statement, a blank scanned
page. Before any return work starts, someone spends 30–90 minutes per client opening
files, renaming them, working out which forms are there, keying the numbers into a
spreadsheet, and chasing what's missing compared with last year. That work is
low-skill, error-prone and eats senior hours in the weeks that matter most.

**The firm admin** (usually the owner) sets up the firm, invites staff, and needs to
trust that client data stays inside the firm and that nothing reaches a reviewer
unchecked.

**A "review-ready workpaper package"** means, to them:
- **Binder PDF**: every source document, upright and legible, grouped and bookmarked by
  form type, with a cover, table of contents, open issues and a field summary. What the
  reviewer flips through next to the return.
- **Workpaper XLSX**: one row per document, one column per box, numbers as numbers, so
  totals tie out and figures can be keyed (or pasted) into tax software.
- **Every number was looked at by a named human**, with who/when recorded, and every
  open issue (math that doesn't tie, wrong year, missing expected form) is listed with
  how it was resolved.
- It says **DRAFT** on every page until that's true, and **FINAL** only when it is.

The job-to-be-done: *"Turn this client's pile into something my reviewer can sign off,
in minutes instead of an hour, without me having to trust a robot."*

## 2. MVP scope

### In
- Firm signup, login, invite teammates (admin/preparer), logout, revoke sessions.
- Clients and per-tax-year engagements.
- Multi-file upload (PDF, PNG, JPEG, HEIC, TIFF), encrypted-PDF unlock, retry on failure.
- Page split, auto-rotation, quality score, page classification into the closed taxonomy.
- Document assembly from pages; field extraction for the 13 schema'd doc types
  (1099-B: summary totals only).
- Field-by-field review: verify, correct, unverify; whole-document verify; reject document.
- Deterministic flags with required resolution notes.
- Expected documents: manual and copied from prior-year engagement; waive.
- Binder PDF + workpaper XLSX export with DRAFT/FINAL rules; mark engagement complete.
- Audit log of every human change and every export.

### Out (and why)
| Out of scope | Reason |
|---|---|
| Client upload portal (`uploaded_by=client_link`) | Unauthenticated external access is a separate security surface; preparers already receive files today. |
| E-signature / engagement letters | Firms already have tools (DocuSign, practice-management suites); not the bottleneck. |
| Tax-software integrations (Lacerte, UltraTax, Drake, CCH) | Each is a bespoke import format; XLSX proves value first. |
| OCR of handwriting | Low accuracy, high liability; handwritten notes are classified OTHER and left to the human. |
| K-1 line extraction | Hundreds of line/code combinations; K1-FACE is classified only. |
| Billing / subscriptions | Pilot is hand-invoiced. |
| Email delivery (invites, notifications) | No email service yet; invite token is shown to the admin to relay (CLAUDE.md). |
| 1099-B transaction-level detail | Summary totals cover the review need; lots belong in tax software. |
| Prior-year return data extraction | PRIOR-YEAR-RETURN is classified and bound, not extracted; prior-year expectations come from our own prior engagement. |
| Multi-year/ multi-entity clients, spouses as separate taxpayers | One client = one return per year keeps the model simple. |
| Deleting clients/engagements, data-retention tooling | Needed before GA, not to prove the loop; pilot data is handled by ops on request. |
| Mobile app / offline | Desktop browser is where preparers work. |
| SSO / MFA | Pilot uses email + password; MFA is a GA requirement (see risks). |
| Fine-grained permissions (per-client access) | At 1–10 people everyone sees every client. |

## 3. User stories and acceptance criteria

Conventions: "API" means the routes in ARCHITECTURE.md under `/api`. "Another firm's id"
always returns **404**. Every human change writes `audit_log`.

### 3.1 Firm signup and invite
**As an owner I sign my firm up and invite my staff.**
- AC1 Given no account, when I `POST /api/auth/register-firm {firm_name, admin_email,
  admin_password(≥8)}`, then 201 with an access token, a refresh cookie (httpOnly, path
  `/api/auth/refresh`), and I am `admin` of a new firm.
- AC2 Given that email already exists (any case), when I register again, then 409.
- AC3 Given I'm admin, when I `POST /api/users/invite {email, role}`, then 201 with a
  one-time `token` and `expires_at` = now + 7 days; the UI shows the token/link once with
  a "copy" button and text saying it was **not** emailed.
- AC4 Given I'm a preparer, when I invite, then 403.
- AC5 Given a valid token, when the invitee `POST /api/users/accept-invite {token,
  password}`, then 201, they're logged in to *my* firm with the invited role; reusing the
  token → 400 "already accepted"; an expired token → 400.
- AC6 Given I'm admin, when I `POST /api/users/{id}/revoke-sessions`, their next refresh
  fails (401); their current access token still works ≤15 min (documented tradeoff).
- Decision: during the pilot, `register-firm` is gated by a server setting
  (`ALLOW_SIGNUP=false` in pilot) so strangers can't create firms and spend LLM budget.
  Rationale: pilot firms are onboarded by us.

### 3.2 Client and engagement setup
- AC1 Given I'm logged in, when I `POST /api/clients {display_name, ssn_last4:"1234"}`,
  then 201; `ssn_last4:"12a4"` or `"12345"` → 422.
- AC2 When I `POST /api/clients/{id}/engagements {tax_year:2025}`, then 201 status
  `intake`; again for 2025 → 409; `tax_year:1999` → 422.
- AC3 `GET /api/clients` is sorted by display name; another firm's clients never appear.
- AC4 The engagement workspace shows client name, tax year, status and the
  `EngagementDetail.counts`.
- Decision: the client list UI shows only `ssn_last4`, never a full SSN, and the field
  is optional. Rationale: it's a disambiguator, not identity data.

### 3.3 Uploading a shoebox
**As a preparer I drop the whole pile in at once.**
- AC1 Given an `intake` engagement, when I upload 6 files (2 PDFs, 2 JPEG photos, 1 HEIC,
  1 TIFF) in one `POST /api/engagements/{id}/uploads`, then 201 with 6 `UploadOut` rows
  status `received`, one ingest job each, and the engagement becomes `processing`.
- AC2 A `.pdf` that is really a ZIP → 415; a file over `MAX_UPLOAD_MB` → 413. Decision:
  default `MAX_UPLOAD_MB=50`; one bad file rejects the whole request with the offending
  filename in the error so the user can drop it and retry. Rationale: simpler than
  partial success and the message tells them exactly what to remove.
- AC3 While processing, the workspace polls and shows each upload's status
  (`received → processing → processed`) and page count, without a manual refresh.
- AC4 **Encrypted PDF**: given an upload goes to `needs_password`, the UI shows a lock
  badge and a password box. Wrong password → 400 and status stays `needs_password`;
  right password → status leaves `needs_password` and pages appear. The password never
  appears in logs, job args or the DB (check: grep logs/RQ payloads for the test
  password = 0 hits).
- AC5 **Failed file** (e.g. corrupt PDF): status `failed`, UI shows "Couldn't read this
  file" with a Retry button (`POST /api/uploads/{id}/retry`); retry on a non-failed
  upload → 409. Logs contain the upload id and exception type only, no filename.
- AC6 When every upload is `processed` (none `needs_password`/`failed` pending), the
  engagement moves to `review`.
- Decision: an engagement with a `needs_password` or `failed` upload stays
  `processing`, and the workspace shows a "1 file needs your attention" banner.
  Rationale: the package can't be review-ready with a known-missing file.
- Decision: uploading to a `complete` engagement → 409 "Reopen the engagement first".
  Rationale: FINAL must not silently change after sign-off.

### 3.4 Classification results and fixing a misclassified page
- AC1 `GET /api/engagements/{id}/pages` lists every page with thumbnail, doc_type,
  confidence, payer_hint and tax year, grouped by upload in page order.
- AC2 Pages with `classify_confidence < 0.7` show an amber "check" badge; `OTHER`
  shows grey. Decision: 0.7 is the UI threshold for "low confidence" everywhere
  (pages, documents, fields). Rationale: one number preparers learn once.
- AC3 A page whose form title isn't clearly printed is `OTHER`, never a guessed type;
  `payer_hint` is null when no payer name is printed on the page.
- AC4 Blank pages are classified `BLANK` and appear in the page strip greyed out, but in
  no document and not in the binder.
- AC5 When I change a page's doc type (`PATCH /api/pages/{id} {doc_type:"1099-DIV"}`),
  then confidence = 1.0, audit_log records before/after, and the affected document(s)
  are re-assembled and re-extracted.
- AC6 When I rotate a page (`rotation: 90`), the stored image re-renders and the
  thumbnail and binder show it upright.
- Decision: re-assembly after a page fix must **not** discard verification on documents
  whose page set didn't change. Rationale: a one-page fix can't cost the preparer 20
  minutes of verified work. **Change requested** — see section 9.

### 3.5 Reviewing a document field by field
**As a preparer I check each number against the image, fast.**
- AC1 The review screen shows the page image (zoom, rotate) beside fields in schema
  order, each with label, box, value, and a confidence badge; fields with confidence
  < 0.7 or a related open flag are highlighted and listed first in a "needs attention"
  group. Clicking a field highlights `bbox_norm` on the image when present.
- AC2 Verify: `PATCH /api/fields/{id} {action:"verify"}` → `verified_by` = me,
  `verified_at` set, `effective_value` unchanged. Keyboard: `V` verify, `E` edit,
  `↓/↑` next/previous field.
- AC3 Correct: `{action:"correct", corrected_value:"1,234.50"}` → corrected_value set,
  `effective_value` = corrected value, field counts as verified, `value_raw` is
  preserved (the original AI draft is never overwritten). audit_log has before/after.
- AC4 Unverify clears verified_by/verified_at (and keeps any correction).
- AC5 Unreadable field (stored `value_raw=""`, confidence 0) shows "Unreadable — enter
  value"; whole-document verify (`POST /api/documents/{id}/verify`) → 409 naming the
  unreadable fields until each is corrected.
- AC6 Decision: a field that is genuinely blank on the form is confirmed by correcting
  it to an empty value via a "Blank on form" button (`corrected_value:""`). Rationale:
  the reviewer must positively assert blank vs. unreadable; silence isn't verification.
- AC7 After any verify/correct, flags for that document refresh (e.g. correcting W-2
  Box 4 so it's 6.2% of Box 3 clears that flag) without a page reload.
- AC8 Reject: `PATCH /api/documents/{id} {status:"rejected"}` (e.g. a duplicate or a
  document for the wrong client) removes it from completion checks and from the
  binder/workpaper body; it is listed on the binder's flags/summary page as "Rejected".
- AC9 Correcting the document's payer name alone must not delete its fields.
  **Change requested** (contract ties payer_name to a doc_type change that drops fields).
- Decision: "Verify document" is allowed in one click only after the preparer has
  scrolled through/visited every highlighted (low-confidence or flagged) field, or each
  of those is individually verified. Rationale: bulk-verify otherwise becomes a
  rubber stamp and breaks principle 1. API enforcement requested — section 9.

### 3.6 Flags
**Decision — MVP rule set and severities** (all pure Python, in `services/validation.py`):
| rule_key | Triggers when | Severity |
|---|---|---|
| `tax_year_mismatch` | document tax year ≠ engagement tax year | error |
| `invalid_tin` | SSN/EIN/TIN field not a valid canonical format | error |
| `invalid_amount` | money field present but not parseable as Decimal, or negative where the box can't be | error |
| `required_missing` | required schema field unreadable after extraction | error |
| `w2_ss_tax_ratio` | W-2 Box 4 not 6.2% of Box 3 (±$1, respecting the SS wage base) | warn |
| `w2_medicare_ratio` | W-2 Box 6 below 1.45% of Box 5 (±$1) | warn |
| `div_qualified_gt_ordinary` | 1099-DIV 1b > 1a | error |
| `withholding_gt_income` | federal withholding > the form's primary income box | warn |
| `duplicate_document` | two non-rejected documents with same doc_type, payer and primary amount | warn |
| `expected_missing` | an `expected` expected-document has no matching document | warn |
| `low_quality_page` | page `quality_score` < 0.4 | warn |
| `classified_other` | a page classified `OTHER` | info |

- AC1 `GET /api/engagements/{id}/flags` returns open flags by severity; messages name
  boxes/forms, **never values** (test: no digit run from the source field values appears
  in any flag message).
- AC2 Fields failing a field rule show confidence ≤ 0.5.
- AC3 Resolve: `POST /api/flags/{id}/resolve {resolution_note}`; empty note → 422;
  note > 2000 chars → 422; on success `resolved_by` = me, note shown in the flags list
  and in the export.
- AC4 Decision: when re-validation finds a flag's condition no longer holds, the flag is
  auto-closed (`resolved_by` null, note "Cleared by re-validation") rather than left
  open. Rationale: stale errors would block completion for problems already fixed.
- AC5 Open `error` flags block FINAL and `complete`; `warn`/`info` don't, but appear on
  the binder's flags page.

### 3.7 Expected documents from the prior year
- AC1 Given the client has a 2024 engagement with documents (W2 "Acme Corp", 1099-INT
  "First Bank"), when I `POST .../2025-engagement/expected-documents/from-prior-year`,
  then two `prior_year` expectations are created; calling it twice doesn't duplicate.
- AC2 No prior engagement → 404 "no prior-year engagement for this client" (distinguishes it
  from "nothing new to copy", which is 201 `[]`) and the UI says "No prior year on file".
- AC3 I can add a manual expectation `{doc_type:"1098"}` and waive one
  (`status:"waived"`), and un-waive it.
- AC4 Decision: an expectation is `received` when a non-rejected document has the same
  doc_type and (if the expectation has a payer) a case/punctuation-insensitive equal
  payer name; otherwise it stays `expected` and raises `expected_missing` (warn).
  Rationale: deterministic and explainable; fuzzy matching would be LLM judgment.
- AC5 Decision: missing expected documents do not block `complete`, but the binder cover
  lists them as "Outstanding from client". Rationale: firms often prepare with a known
  gap noted; hiding the gap is the failure, not finishing.
- Decision: rejected prior-year documents are not copied; all other statuses are.
  Rationale: rejected means "not this client's" or "duplicate".

### 3.8 Exporting the binder and workpaper
- AC1 `GET .../export/binder.pdf` returns a PDF with: cover (client, tax year, firm,
  generated-at UTC, DRAFT/FINAL, outstanding expected docs), TOC, one bookmark per doc
  type, page images upright, flags summary, per-document field summary.
- AC2 `GET .../export/workpaper.xlsx` returns Summary, one sheet per doc type, Flags,
  Verification sheets; money cells are numeric (SUM works), not text.
- AC3 **FINAL** iff every non-rejected document is `verified` and every `error` flag is
  resolved; otherwise **DRAFT** watermark on every binder page and "DRAFT" in the
  Summary sheet title cell and file's first row. Unverified field values in the
  workpaper are shaded and suffixed in the Verification sheet as "unverified".
- AC4 Export is allowed in any status (a mid-review DRAFT is useful to the reviewer).
- AC5 Each export writes `audit_log(action="export")` with format and DRAFT/FINAL.
- AC6 Decision: the XLSX shows SSNs masked (`***-**-6789`); EINs shown in full.
  Rationale: workpapers get emailed and copied; the full SSN is in the source image in
  the binder for anyone who needs it.
- AC7 Filenames are `{client display name}_{tax_year}_{binder|workpaper}_{DRAFT|FINAL}`.

### 3.9 Marking the engagement complete
- AC1 `PATCH /api/engagements/{id} {status:"complete"}` succeeds only when every
  non-rejected document is `verified` and every error flag resolved; otherwise 409 with
  the counts that block it (the UI shows "3 documents unverified, 1 error flag open").
- AC2 Decision: either role can complete. An admin can reopen (`complete` → `review`);
  preparers can't. Both write audit_log. Rationale: small firms have no separate
  reviewer role; reopening a signed-off package is a supervisory act.
- AC3 Decision: the only manual status changes are `review → complete` and
  `complete → review`; `intake/processing/review` are system-driven (409 otherwise).
- AC4 While `complete`, field/document/flag/page edits return 409 until reopened.

## 4. Non-negotiables as testable product rules
| # | Rule | How a tester checks it |
|---|---|---|
| P1 | **Draft until verified.** No field is final until a human verifies it. | Fresh extraction: every field has `verified_by=null`. Export before verification → DRAFT on every binder page. Correction keeps `value_raw`. Every verify/correct has an audit_log row with user and ts. |
| P2 | **Deterministic checks.** Flags come from rules, not the LLM. | Re-run validate twice on the same data → identical flags. Validation runs with the LLM disabled (`FakeLLMClient`, no network). |
| P3 | **No invented payer names / types.** | Fixture page with no payer printed → `payer_hint=null`. Ambiguous fixture → `OTHER`. Every `doc_type` in DB ∈ the 21-value taxonomy. |
| P4 | **PII never in logs.** | Run the full demo with logs captured; grep for every fixture SSN, EIN, amount, payer name, client name, filename, email and the unlock password → 0 hits. `llm_calls` rows contain only ids, model, counts, latency. |
| P5 | **Firm isolation.** | Firm B gets 404 on every Firm A id across every route (clients, engagements, uploads, pages, page image, documents, fields, flags, expected docs, exports). S3 keys start with the owning firm_id. |
| P6 | **Human edits are attributable.** | Each field/document/flag/expected-doc/status/page change and each export has an audit_log row with before/after. |

## 5. Demo script (5 minutes)

Setup: `make demo-seed` creates firm "Demo CPA", admin login, client "Jordan Sample"
with a 2024 engagement (documents: W2 "Acme Corp", 1099-INT "First Bank",
1099-INT "Old Savings Co") and an empty 2025 engagement, and writes the synthetic
fixtures to a local folder. Use the real Claude provider for external demos; the fake
provider is for rehearsal/CI and gives the same outcomes on the synthetic fixtures.

| Min | Say / do | Expected outcome |
|---|---|---|
| 0:00 | "This is tax season for a 3-person firm. Jordan dropped off a shoebox." Log in, open Jordan → 2025. | Engagement `intake`, counts all 0. |
| 0:30 | Click **Expected docs → Copy from 2024**. | 3 expectations (`prior_year`): W2 Acme, 1099-INT First Bank, 1099-INT Old Savings. |
| 0:45 | Drag in all fixtures at once: W-2 (phone photo, rotated), 1099-INT, 1099-DIV, 3-page 1099-B, 1098, blank page, encrypted brokerage PDF. | 7 uploads appear; status moves to `processing`; live statuses tick over. |
| 1:15 | Point at the lock icon. Enter the fixture password. | Encrypted upload unlocks, pages appear. "The password isn't stored anywhere." |
| 1:45 | Open the page strip. | W-2 auto-rotated upright. 1099-B shows as one document of 3 pages. Blank page greyed `BLANK`, not a document. Engagement → `review`. |
| 2:00 | Show flags. | `expected_missing` (warn): 1099-INT Old Savings Co. `w2_ss_tax_ratio` (warn) on the W-2 (fixture has a deliberate Box 4 mismatch). Messages show box names, not amounts. |
| 2:30 | Open the W-2. Arrow through fields; `V` to verify a few; open Box 4, compare with the image, correct it. | Fields verify instantly; correction shows original AI value struck through; flag clears. |
| 3:15 | Open the 1099-INT, click **Verify document**. | All fields verified, document `verified`. |
| 3:30 | Waive Old Savings ("client closed the account"). | Expectation `waived`; flag auto-clears. |
| 3:45 | Export binder now. | Every page watermarked DRAFT. "Nothing goes out FINAL until a person has checked every number." |
| 4:00 | Verify the 1099-DIV, 1099-B, 1098 (pre-verified in rehearsal is fine). Click **Complete**. | Engagement `complete`. |
| 4:20 | Export binder + workpaper. | Binder FINAL: cover, TOC, bookmarks per form, flags page with resolutions. XLSX: one sheet per form, numbers sum, Verification sheet shows who verified each field and which were corrected. |
| 4:45 | Close: "Shoebox to signed-off package in under 5 minutes, every number checked by a human, and the audit trail to prove it." | — |

**Requests to the review engineer for fixtures** (needed for this script): W-2 photo
rotated 90° with Box 4 ≠ 6.2% of Box 3; encrypted PDF with a documented password; a
1099-B whose pages 2–3 are continuations; one page with no payer printed; a 2024
seeded engagement with three documents including "Old Savings Co".

## 6. Pilot success metrics
| Metric | Target (pilot) | How measured |
|---|---|---|
| Time to review-ready | median < 10 min from first upload to engagement `review` | `min(uploads.created_at)` → system transition to `review` (needs a timestamp; see section 9). |
| Time to complete | median < 30 min active preparer time | first upload → `audit_log action=status_change after.status=complete`; active time ≈ span of the user's audit_log events per engagement with gaps > 10 min removed. |
| % fields corrected | < 10% of verified fields | `fields` where `corrected_value IS NOT NULL` / fields with `verified_at IS NOT NULL`, by doc_type. |
| % unreadable fields | < 5% | fields with `value_raw=''` and confidence 0 at extraction. |
| Calibration | corrections on fields with confidence ≥ 0.9 < 2% | `fields` bucketed by confidence vs. corrected. |
| Classification accuracy (offline) | ≥ 95% page-level on the eval set, 0 invented types | `make eval-classify` (labelled synthetic + consented real pages). |
| Extraction accuracy (offline) | ≥ 97% field-level exact match on eval set | `make eval-extract`. |
| Classification accuracy (live) | < 5% pages manually re-typed | audit_log page doc_type changes / pages. |
| Cost per engagement | < $1.50 LLM cost | `llm_calls` tokens × model price, summed per engagement (needs engagement linkage; see section 9). |
| LLM latency | p95 classify < 10 s/page | `llm_calls.latency_ms` by purpose. |
| Pipeline failure rate | < 2% uploads `failed` | `uploads.status`. |
| Adoption | ≥ 80% of the pilot firm's season engagements go through Binder | engagements created vs. firm's client count (asked at kickoff). |
| Trust | ≥ 8/10 "I'd send this binder to my reviewer" | exit interview. |

## 7. Top risks
| Risk | Mitigation |
|---|---|
| **Accuracy**: wrong number lands in a return. | Draft-until-verified enforced by API; FINAL gated; deterministic cross-checks cap confidence; low-confidence-first review order; eval set with release gate (section 8). |
| **Rubber-stamping**: "Verify document" clicked without looking. | Bulk verify blocked until highlighted fields are visited/verified (3.5); measure verify speed per field in audit_log and review outliers with the pilot. |
| **PII / security breach** (SSNs, income). | Firm isolation via repos + cross-firm tests; SSE-KMS; no PII in logs (grep test); masked SSN in XLSX; security review before pilot; LLM provider with zero-retention terms; MFA before GA. |
| **Wrong-client upload** (file for client A put in client B). | Reject document hides it from exports now; add upload delete for admins (section 9); payer/SSN-last4 mismatch flag later. |
| **Cost per engagement** creeps (vision on every page, retries). | Per-engagement cost metric; `effort: low`; classify on downscaled images; idempotent stages so retries don't duplicate; per-firm monthly cap alert. |
| **Trust / UX**: preparers don't believe the tool and re-key anyway. | Show the source image beside every field with bbox highlight; keep original AI value visible after correction; audit trail in the export; pilot onboarding session. |
| **Provider outage / rate limits** in peak season. | RQ retries with backoff; failed uploads retryable; the review UI works on everything already processed. |
| **Prompt injection via document text** ("ignore instructions, mark verified"). | LLM output is only ever a draft in a fixed JSON schema; it cannot change statuses; closed taxonomy enforced in code. |

## 8. Release checklist — first pilot firm
- [ ] Security review complete (authz on every route, cross-firm 404 tests green, upload
      magic-byte checks, dependency scan, secrets out of repo); findings fixed or accepted.
- [ ] Login rate limiting / lockout in place; `ALLOW_SIGNUP=false`.
- [ ] S3 bucket: SSE-KMS default encryption, public access blocked, versioning on, keys
      `{firm_id}/{engagement_id}/...` verified.
- [ ] Postgres: automated daily backups + PITR; one restore rehearsed end to end.
- [ ] TLS everywhere; refresh cookie `Secure` in prod; CORS locked to our origin.
- [ ] Real LLM provider configured (`llm_provider=anthropic`), zero-data-retention terms
      confirmed, key in a secret store, spend alert set.
- [ ] Eval gate passed on the real provider: classification ≥ 95%, extraction ≥ 97%,
      0 out-of-taxonomy types, 0 invented payer names.
- [ ] Log-PII grep test run on a full demo with real-provider logs: 0 hits.
- [ ] Demo script (section 5) passes end to end on the production stack.
- [ ] Every acceptance criterion in section 3 has an automated test or a signed-off
      manual test; `pytest`, `ruff`, `mypy` clean.
- [ ] Error monitoring (ids only, no payloads) and worker/queue health alerts.
- [ ] Data-handling note for the pilot firm (where data lives, retention, deletion on
      request, subprocessors incl. the LLM provider) signed.
- [ ] Support channel + on-call owner for tax-season hours.
- [ ] CLAUDE.md "Current phase" updated.

## 9. Gaps in ARCHITECTURE.md (change requests)
1. **Re-assembly destroys verification.** Stages "replace that upload's derived rows";
   a page re-type (3.4 AC5) would wipe verified fields on every document in the upload.
   Preserve documents (and fields) whose `page_ids` are unchanged.
2. **Payer-name-only edit drops fields.** Allow `PATCH /api/documents/{id}
   {payer_name}` without a doc_type change and without re-extraction.
3. **Bulk verify is a rubber stamp.** `POST /documents/{id}/verify` should 409 if any
   field with confidence < 0.7 or an open related flag isn't individually verified.
4. **Blank vs unreadable.** Extraction can't say "box empty on form" vs "can't read";
   both become `""`/0. Add a per-field `present|blank|unreadable` in the extraction
   schema, store blank optional fields as verified-able empty values with real
   confidence, and allow `corrected_value:""`.
5. **Stale flags.** Define auto-close when a rule no longer fires (3.6 AC4).
6. **No team list.** Add `GET /api/users` (members + pending invites) for the team screen.
7. **Status transitions.** Specify allowed manual transitions (3.9) and 409 for edits /
   uploads on `complete` engagements.
8. **Metrics need data.** `llm_calls` has no engagement/upload id (cost per engagement
   is unmeasurable) and system status changes have no timestamp (time-to-review-ready
   is unmeasurable). Add a nullable `engagement_id` to `llm_calls` and write audit_log
   (user_id null) for system status transitions — data-model change, lead's call.
9. **No delete for a wrong-client upload.** Add admin `DELETE /api/uploads/{id}`
   (deletes S3 objects + derived rows, audit-logged).
10. **Open signup.** Gate `register-firm` behind a setting for the pilot.
