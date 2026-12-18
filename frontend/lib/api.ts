"use client";

import { useAuthStore } from "@/store/auth";
import type {
  ClientOut,
  DocType,
  DocumentDetail,
  DocumentOut,
  EngagementDetail,
  EngagementOut,
  EngagementStatus,
  ExpectedDocumentOut,
  FieldAction,
  FieldOut,
  FlagOut,
  InviteResponse,
  MeOut,
  PageOut,
  Role,
  TokenResponse,
  UploadOut,
  UserOut,
} from "@/lib/types";

export class ApiError extends Error {
  status: number;
  /** Human-readable message (from `detail`). */
  detail: string;
  /** Field ids the server pointed at (`detail.field_ids`), e.g. on verify-all 409. */
  fieldIds: string[];

  constructor(status: number, detail: string, fieldIds: string[] = []) {
    super(detail);
    this.status = status;
    this.detail = detail;
    this.fieldIds = fieldIds;
  }
}

/**
 * Turn FastAPI's `detail` into one readable line. It may be a string, a 422
 * validation list, or an object `{message, ...}` (e.g. `{message, field_ids}`).
 */
function formatDetail(body: unknown, status: number): string {
  if (body && typeof body === "object" && "detail" in body) {
    const detail = (body as { detail: unknown }).detail;
    if (typeof detail === "string") return detail;
    if (detail && typeof detail === "object" && !Array.isArray(detail) && "message" in detail) {
      return String((detail as { message: unknown }).message);
    }
    if (Array.isArray(detail)) {
      return detail
        .map((d) => {
          if (d && typeof d === "object" && "msg" in d) {
            const loc = Array.isArray((d as { loc?: unknown[] }).loc)
              ? ((d as { loc: unknown[] }).loc.filter((p) => p !== "body").join("."))
              : "";
            const msg = String((d as { msg: unknown }).msg).replace(/^Value error, /, "");
            return loc ? `${loc}: ${msg}` : msg;
          }
          return String(d);
        })
        .join("; ");
    }
  }
  if (status === 404) return "Not found";
  if (status >= 500) return "The server had a problem. Try again in a moment.";
  return `Request failed (${status})`;
}

async function readError(res: Response): Promise<ApiError> {
  let body: unknown = null;
  try {
    body = await res.json();
  } catch {
    /* non-JSON error body */
  }
  let fieldIds: string[] = [];
  const detail = body && typeof body === "object" ? (body as { detail?: unknown }).detail : undefined;
  if (detail && typeof detail === "object" && !Array.isArray(detail)) {
    const ids = (detail as { field_ids?: unknown }).field_ids;
    if (Array.isArray(ids)) fieldIds = ids.map(String);
  }
  return new ApiError(res.status, formatDetail(body, res.status), fieldIds);
}

// ---------------------------------------------------------------------------
// Current user: GET /api/auth/me once per access-token session, cached in the store.
// ---------------------------------------------------------------------------

let meInFlight: Promise<void> | null = null;

function setTokenAndLoadMe(token: string) {
  const store = useAuthStore.getState();
  store.setAccessToken(token);
  if (store.user || meInFlight) return;
  meInFlight = (async () => {
    try {
      const res = await doFetch("/api/auth/me", {}, token);
      if (res.ok) useAuthStore.getState().setMe((await res.json()) as MeOut);
    } catch {
      /* shell falls back to placeholders; next refresh retries */
    } finally {
      meInFlight = null;
    }
  })();
}

// ---------------------------------------------------------------------------
// Session: silent refresh (single-flight) using the httpOnly refresh cookie.
// ---------------------------------------------------------------------------

let refreshInFlight: Promise<string | null> | null = null;

/** POST /api/auth/refresh. Resolves to the new access token, or null if the session is gone. */
export function refreshSession(): Promise<string | null> {
  if (!refreshInFlight) {
    refreshInFlight = (async () => {
      try {
        const res = await fetch("/api/auth/refresh", { method: "POST", credentials: "same-origin" });
        if (!res.ok) {
          useAuthStore.getState().clear();
          return null;
        }
        const data = (await res.json()) as TokenResponse;
        setTokenAndLoadMe(data.access_token);
        return data.access_token;
      } catch {
        useAuthStore.getState().clear();
        return null;
      } finally {
        // Let the next 401 trigger a fresh attempt.
        setTimeout(() => {
          refreshInFlight = null;
        }, 0);
      }
    })();
  }
  return refreshInFlight;
}

function redirectToLogin() {
  if (typeof window === "undefined") return;
  const here = window.location.pathname + window.location.search;
  if (window.location.pathname.startsWith("/login")) return;
  window.location.assign(`/login?next=${encodeURIComponent(here)}`);
}

interface RequestOptions {
  method?: string;
  body?: unknown;
  /** Send a FormData / Blob as-is instead of JSON. */
  rawBody?: BodyInit;
  /** Return the Response instead of parsing JSON (blobs, downloads). */
  raw?: boolean;
  /** Don't attempt refresh on 401 (auth endpoints). */
  noRefresh?: boolean;
  signal?: AbortSignal;
}

async function doFetch(path: string, opts: RequestOptions, token: string | null): Promise<Response> {
  const headers: Record<string, string> = {};
  if (token) headers.Authorization = `Bearer ${token}`;
  let body: BodyInit | undefined = opts.rawBody;
  if (opts.body !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(opts.body);
  }
  return fetch(path, {
    method: opts.method ?? (body ? "POST" : "GET"),
    headers,
    body,
    credentials: "same-origin",
    signal: opts.signal,
  });
}

/**
 * Core request: bearer header, on 401 refresh once (single-flight) and retry once,
 * and if the session can't be refreshed, send the user to /login.
 */
export async function apiRequest(path: string, opts: RequestOptions = {}): Promise<Response> {
  let token = useAuthStore.getState().accessToken;
  if (!token && !opts.noRefresh) token = await refreshSession();
  let res = await doFetch(path, opts, token);
  if (res.status === 401 && !opts.noRefresh) {
    const fresh = await refreshSession();
    if (fresh) res = await doFetch(path, opts, fresh);
    if (!fresh || res.status === 401) {
      useAuthStore.getState().clear();
      redirectToLogin();
      throw new ApiError(401, "Your session has ended. Please sign in again.");
    }
  }
  if (!res.ok) throw await readError(res);
  return res;
}

export async function api<T>(path: string, opts: RequestOptions = {}): Promise<T> {
  const res = await apiRequest(path, opts);
  if (res.status === 204) return undefined as T;
  const text = await res.text();
  return (text ? JSON.parse(text) : undefined) as T;
}

/** SWR fetcher: key is the API path. */
export const fetcher = <T,>(path: string) => api<T>(path);

// ---------------------------------------------------------------------------
// Endpoints
// ---------------------------------------------------------------------------

async function authPost(path: string, body: unknown): Promise<void> {
  const res = await doFetch(path, { method: "POST", body }, null);
  if (!res.ok) throw await readError(res);
  const data = (await res.json()) as TokenResponse;
  // A different person may have signed in on this tab: drop the cached user.
  useAuthStore.getState().clear();
  setTokenAndLoadMe(data.access_token);
}

export const auth = {
  login: (email: string, password: string) => authPost("/api/auth/login", { email, password }),
  registerFirm: (firm_name: string, admin_email: string, admin_password: string) =>
    authPost("/api/auth/register-firm", { firm_name, admin_email, admin_password }),
  acceptInvite: (token: string, password: string) => authPost("/api/users/accept-invite", { token, password }),
  async logout() {
    try {
      await apiRequest("/api/auth/logout", { method: "POST", noRefresh: true });
    } catch {
      /* the cookie is cleared server-side when possible; locally we forget either way */
    }
    useAuthStore.getState().clear();
  },
  invite: (email: string, role: Role) =>
    api<InviteResponse>("/api/users/invite", { method: "POST", body: { email, role } }),
  revokeSessions: (userId: string) => api<{ detail: string }>(`/api/users/${userId}/revoke-sessions`, { method: "POST" }),
  deactivate: (userId: string) => api<UserOut>(`/api/users/${userId}/deactivate`, { method: "POST" }),
  reactivate: (userId: string) => api<UserOut>(`/api/users/${userId}/reactivate`, { method: "POST" }),
};

export const clients = {
  create: (body: { display_name: string; external_ref?: string | null; ssn_last4?: string | null }) =>
    api<ClientOut>("/api/clients", { method: "POST", body }),
  update: (id: string, body: Partial<Pick<ClientOut, "display_name" | "external_ref" | "ssn_last4">>) =>
    api<ClientOut>(`/api/clients/${id}`, { method: "PATCH", body }),
  createEngagement: (clientId: string, tax_year: number) =>
    api<EngagementOut>(`/api/clients/${clientId}/engagements`, { method: "POST", body: { tax_year } }),
};

export const engagements = {
  setStatus: (id: string, status: EngagementStatus) =>
    api<EngagementOut>(`/api/engagements/${id}`, { method: "PATCH", body: { status } }),
};

export const uploads = {
  create: (engagementId: string, files: File[]) => {
    const form = new FormData();
    for (const f of files) form.append("files", f, f.name);
    return api<UploadOut[]>(`/api/engagements/${engagementId}/uploads`, { method: "POST", rawBody: form });
  },
  unlock: (id: string, password: string) =>
    api<UploadOut>(`/api/uploads/${id}/unlock`, { method: "POST", body: { password } }),
  retry: (id: string) => api<UploadOut>(`/api/uploads/${id}/retry`, { method: "POST" }),
  /** Admin only. Deletes the upload and everything derived from it (pages, documents, fields, flags). */
  remove: (id: string) => api<void>(`/api/uploads/${id}`, { method: "DELETE" }),
};

export const pages = {
  update: (id: string, body: { doc_type?: DocType; rotation?: 0 | 90 | 180 | 270 }) =>
    api<PageOut>(`/api/pages/${id}`, { method: "PATCH", body }),
  /** Fetch a page image with the bearer header; caller owns (and must revoke) the object URL. */
  async imageUrl(id: string, signal?: AbortSignal): Promise<string> {
    const res = await apiRequest(`/api/pages/${id}/image`, { raw: true, signal });
    const blob = await res.blob();
    return URL.createObjectURL(blob);
  },
};

export const documents = {
  reject: (id: string) => api<DocumentDetail>(`/api/documents/${id}`, { method: "PATCH", body: { status: "rejected" } }),
  changeType: (id: string, doc_type: DocType, payer_name?: string | null) =>
    api<DocumentDetail>(`/api/documents/${id}`, {
      method: "PATCH",
      body: payer_name === undefined ? { doc_type } : { doc_type, payer_name },
    }),
  setPayer: (id: string, payer_name: string | null) =>
    api<DocumentDetail>(`/api/documents/${id}`, { method: "PATCH", body: { payer_name } }),
  verifyAll: (id: string) => api<DocumentDetail>(`/api/documents/${id}/verify`, { method: "POST" }),
};

export const fields = {
  act: (id: string, body: FieldAction) => api<FieldOut>(`/api/fields/${id}`, { method: "PATCH", body }),
};

export const flags = {
  resolve: (id: string, resolution_note: string) =>
    api<FlagOut>(`/api/flags/${id}/resolve`, { method: "POST", body: { resolution_note } }),
};

export const expectedDocs = {
  create: (engagementId: string, doc_type: DocType, payer_name?: string | null) =>
    api<ExpectedDocumentOut>(`/api/engagements/${engagementId}/expected-documents`, {
      method: "POST",
      body: { doc_type, payer_name: payer_name || null },
    }),
  setStatus: (id: string, status: "waived" | "expected") =>
    api<ExpectedDocumentOut>(`/api/expected-documents/${id}`, { method: "PATCH", body: { status } }),
  fromPriorYear: (engagementId: string) =>
    api<ExpectedDocumentOut[]>(`/api/engagements/${engagementId}/expected-documents/from-prior-year`, {
      method: "POST",
    }),
};

/** Download an authenticated file (binder PDF / workpaper XLSX) via a temporary object URL. */
export async function downloadFile(path: string, fallbackName: string): Promise<void> {
  const res = await apiRequest(path, { raw: true });
  const blob = await res.blob();
  const disposition = res.headers.get("Content-Disposition") ?? "";
  const match = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(disposition);
  const name = match ? decodeURIComponent(match[1]) : fallbackName;
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

// Re-export list response types for SWR call sites.
export type { ClientOut, EngagementOut, EngagementDetail, UploadOut, PageOut, DocumentOut, DocumentDetail, FlagOut, ExpectedDocumentOut };
