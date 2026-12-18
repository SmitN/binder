// Typed models mirroring the API contract in docs/ARCHITECTURE.md.

export type UUID = string;

export const DOC_TYPES = [
  "W2",
  "1099-INT",
  "1099-DIV",
  "1099-B",
  "1099-R",
  "1099-NEC",
  "1099-MISC",
  "1099-G",
  "1099-K",
  "SSA-1099",
  "1098",
  "1098-T",
  "1098-E",
  "K1-FACE",
  "BROKERAGE-PACKET",
  "PROPERTY-TAX",
  "CHARITABLE-RECEIPT",
  "PRIOR-YEAR-RETURN",
  "ID-DOCUMENT",
  "OTHER",
  "BLANK",
] as const;
export type DocType = (typeof DOC_TYPES)[number];

export type Role = "admin" | "preparer";

export interface TokenResponse {
  access_token: string;
  token_type: string;
}

export interface InviteResponse {
  id: UUID;
  email: string;
  role: Role;
  expires_at: string;
  token: string;
}

/** GET /api/auth/me */
export interface MeOut {
  id: UUID;
  email: string;
  role: Role;
  firm_id: UUID;
  firm_name: string;
}

/** GET /api/users */
export interface UserOut {
  id: UUID;
  email: string;
  role: Role;
  /** Set when an admin deactivated the account; null while active. */
  disabled_at: string | null;
}

export interface ClientOut {
  id: UUID;
  display_name: string;
  external_ref: string | null;
  ssn_last4: string | null;
}

export type EngagementStatus = "intake" | "processing" | "review" | "complete";

export interface EngagementOut {
  id: UUID;
  client_id: UUID;
  client_display_name: string;
  tax_year: number;
  status: EngagementStatus;
}

export interface EngagementCounts {
  uploads: number;
  pages: number;
  documents: number;
  documents_verified: number;
  fields: number;
  fields_verified: number;
  open_flags: number;
  open_error_flags: number;
  expected_missing: number;
  uploads_needing_attention?: number;
}

export interface EngagementDetail extends EngagementOut {
  counts: EngagementCounts;
}

export type UploadStatus = "received" | "processing" | "processed" | "needs_password" | "failed";

export interface UploadOut {
  id: UUID;
  engagement_id: UUID;
  original_filename: string;
  mime: string;
  status: UploadStatus;
  page_count: number | null;
  created_at: string;
}

export interface PageOut {
  id: UUID;
  upload_id: UUID;
  page_number: number;
  status: string;
  doc_type: DocType | null;
  tax_year_detected: number | null;
  payer_hint: string | null;
  is_continuation: boolean | null;
  classify_confidence: number | null;
  quality_score: number | null;
  rotation_applied: number | null;
}

export type DocumentStatus = "classified" | "extracted" | "verified" | "rejected";

export interface DocumentOut {
  id: UUID;
  engagement_id: UUID;
  doc_type: DocType;
  payer_name: string | null;
  tax_year_detected: number | null;
  page_ids: UUID[];
  status: DocumentStatus;
  confidence: number | null;
  field_count: number;
  fields_verified: number;
  low_confidence_count: number;
}

/**
 * Normalized bounding box. Canonical shape: {x, y, w, h} as 0–1 fractions of the
 * page image, plus an optional page_id (defaults to the field's source_page_id).
 * Other common shapes are accepted defensively (see normalizeBBox).
 */
export interface BBoxNorm {
  x?: number;
  y?: number;
  w?: number;
  h?: number;
  page_id?: UUID | null;
  [key: string]: number | string | null | undefined;
}

export interface FieldOut {
  id: UUID;
  document_id: UUID;
  field_key: string;
  label: string;
  kind: string | null;
  box: string | null;
  value_raw: string;
  value_normalized: string | null;
  confidence: number;
  source_page_id: UUID;
  bbox_norm: BBoxNorm | null;
  verified_by: UUID | null;
  verified_at: string | null;
  corrected_value: string | null;
  effective_value: string | null;
}

export interface MissingField {
  key: string;
  label: string;
  box: string | null;
  required: boolean;
}

export interface DocumentDetail extends DocumentOut {
  fields: FieldOut[];
  /** Schema boxes that are blank on the form (schema order). */
  missing_fields?: MissingField[];
}

export type FlagSeverity = "info" | "warn" | "error";

export interface FlagOut {
  id: UUID;
  engagement_id: UUID;
  rule_key: string;
  severity: FlagSeverity;
  message: string;
  related_field_ids: UUID[];
  /** The document the flag is about; null for engagement-wide flags. */
  document_id: UUID | null;
  resolved_by: UUID | null;
  resolution_note: string | null;
}

export type ExpectedDocumentStatus = "expected" | "received" | "waived";

export interface ExpectedDocumentOut {
  id: UUID;
  engagement_id: UUID;
  doc_type: DocType;
  payer_name: string | null;
  source: "prior_year" | "manual";
  status: ExpectedDocumentStatus;
}

export type FieldAction =
  | { action: "verify" }
  | { action: "unverify" }
  | { action: "correct"; corrected_value: string };
