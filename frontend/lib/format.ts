import type { BBoxNorm, DocType, EngagementStatus, FieldOut, FlagSeverity, UploadStatus } from "@/lib/types";

/** Below this the field gets a closer look (amber). Product decision: 0.7. */
export const LOW_CONFIDENCE = 0.7;

export const DOC_TYPE_LABELS: Record<DocType, string> = {
  W2: "W-2 Wage and Tax Statement",
  "1099-INT": "1099-INT Interest Income",
  "1099-DIV": "1099-DIV Dividends",
  "1099-B": "1099-B Broker Proceeds",
  "1099-R": "1099-R Retirement Distributions",
  "1099-NEC": "1099-NEC Nonemployee Compensation",
  "1099-MISC": "1099-MISC Miscellaneous Income",
  "1099-G": "1099-G Government Payments",
  "1099-K": "1099-K Payment Card / Third Party",
  "SSA-1099": "SSA-1099 Social Security Benefits",
  "1098": "1098 Mortgage Interest",
  "1098-T": "1098-T Tuition Statement",
  "1098-E": "1098-E Student Loan Interest",
  "K1-FACE": "Schedule K-1 (face page)",
  "BROKERAGE-PACKET": "Brokerage consolidated packet",
  "PROPERTY-TAX": "Property tax statement",
  "CHARITABLE-RECEIPT": "Charitable receipt",
  "PRIOR-YEAR-RETURN": "Prior-year return",
  "ID-DOCUMENT": "ID document",
  OTHER: "Other / unclassified",
  BLANK: "Blank page",
};

export function docTypeShort(t: DocType | null | undefined): string {
  if (!t) return "Unclassified";
  return t === "W2" ? "W-2" : t;
}

export const ENGAGEMENT_STATUS: Record<
  EngagementStatus,
  { label: string; variant: "muted" | "info" | "draft" | "verified" }
> = {
  intake: { label: "Intake", variant: "muted" },
  processing: { label: "Processing", variant: "info" },
  review: { label: "In review", variant: "draft" },
  complete: { label: "Complete", variant: "verified" },
};

export const UPLOAD_STATUS: Record<
  UploadStatus,
  { label: string; variant: "muted" | "info" | "verified" | "warn" | "danger" }
> = {
  received: { label: "Queued", variant: "muted" },
  processing: { label: "Processing", variant: "info" },
  processed: { label: "Processed", variant: "verified" },
  needs_password: { label: "Needs password", variant: "warn" },
  failed: { label: "Failed", variant: "danger" },
};

export const SEVERITY_ORDER: Record<FlagSeverity, number> = { error: 0, warn: 1, info: 2 };
export const SEVERITY: Record<FlagSeverity, { label: string; variant: "danger" | "warn" | "info" }> = {
  error: { label: "Error", variant: "danger" },
  warn: { label: "Warning", variant: "warn" },
  info: { label: "Info", variant: "info" },
};

export function pct(n: number | null | undefined): string {
  if (n === null || n === undefined) return "—";
  return `${Math.round(n * 100)}%`;
}

export function isVerified(f: FieldOut): boolean {
  return f.verified_at !== null;
}

export function isCorrected(f: FieldOut): boolean {
  return f.corrected_value !== null;
}

/** A correction to "" means a human confirmed the box is blank. */
export function isConfirmedBlank(f: FieldOut): boolean {
  return f.corrected_value === "";
}

/** Unreadable: the model returned null (stored as value_raw "" + confidence 0) and nobody corrected it. */
export function isUnreadable(f: FieldOut): boolean {
  return f.corrected_value === null && f.value_raw === "" && f.confidence === 0;
}

export type ConfidenceLevel = "unreadable" | "low" | "ok";
export function confidenceLevel(f: FieldOut): ConfidenceLevel {
  if (isUnreadable(f)) return "unreadable";
  if (f.confidence < LOW_CONFIDENCE) return "low";
  return "ok";
}

export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
}

export function isNumericKind(kind: string | null): boolean {
  return kind === "money" || kind === "percent" || kind === "year";
}

/** Display a value; money gets thousands separators without changing what was stored. */
export function displayValue(value: string | null, kind: string | null): string {
  if (value === null || value === "") return "";
  if (kind === "money" && /^-?\$?\s*[\d,]+(\.\d+)?$/.test(value.trim())) {
    const n = Number(value.replace(/[$,\s]/g, ""));
    if (!Number.isNaN(n)) {
      return n.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    }
  }
  return value;
}

export interface Rect {
  x: number;
  y: number;
  w: number;
  h: number;
}

/**
 * Canonical: {x, y, w, h} as 0–1 fractions of the page image. Other common
 * shapes ({x, y, width, height}, {left, top, width, height}, {x0, y0, x1, y1})
 * are accepted defensively. Null when we can't make sense of it.
 */
export function normalizeBBox(b: BBoxNorm | null): Rect | null {
  if (!b) return null;
  const num = (k: string): number | undefined => (typeof b[k] === "number" ? (b[k] as number) : undefined);
  let r: Rect | null = null;
  const x = num("x") ?? num("left");
  const y = num("y") ?? num("top");
  const w = num("w") ?? num("width");
  const h = num("h") ?? num("height");
  if (x !== undefined && y !== undefined && w !== undefined && h !== undefined) {
    r = { x, y, w, h };
  } else {
    const x0 = num("x0"),
      y0 = num("y0"),
      x1 = num("x1"),
      y1 = num("y1");
    if (x0 !== undefined && y0 !== undefined && x1 !== undefined && y1 !== undefined) {
      r = { x: x0, y: y0, w: x1 - x0, h: y1 - y0 };
    }
  }
  if (!r || r.w <= 0 || r.h <= 0 || r.x < 0 || r.y < 0 || r.x > 1 || r.y > 1) return null;
  return { x: r.x, y: r.y, w: Math.min(r.w, 1 - r.x), h: Math.min(r.h, 1 - r.y) };
}

/** The page a field's bbox is on: bbox_norm.page_id, else the field's source page. */
export function fieldPageId(f: FieldOut): string {
  const p = f.bbox_norm?.page_id;
  return typeof p === "string" && p ? p : f.source_page_id;
}

/** "3 min ago" style relative time. */
export function relativeTime(iso: string | null | undefined, now = Date.now()): string {
  if (!iso) return "";
  const t = new Date(iso).getTime();
  if (Number.isNaN(t)) return "";
  const s = Math.round((now - t) / 1000);
  if (s < 45) return "just now";
  const m = Math.round(s / 60);
  if (m < 60) return `${m} min ago`;
  const h = Math.round(m / 60);
  if (h < 24) return `${h} hr ago`;
  const d = Math.round(h / 24);
  if (d < 7) return `${d} day${d === 1 ? "" : "s"} ago`;
  return new Date(iso).toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
}

export function formatAbsolute(iso: string | null | undefined): string {
  if (!iso) return "";
  const d = new Date(iso);
  return Number.isNaN(d.getTime())
    ? iso
    : d.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

export function plural(n: number, one: string, many = `${one}s`): string {
  return `${n} ${n === 1 ? one : many}`;
}
