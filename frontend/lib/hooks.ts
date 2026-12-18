"use client";

import { useEffect, useMemo, useState } from "react";
import useSWR from "swr";
import { toast } from "sonner";

import { ApiError, api, fetcher, pages } from "@/lib/api";
import type { DocumentDetail, DocumentOut, UserOut } from "@/lib/types";
import { useAuthStore } from "@/store/auth";

/** Show an API error as a toast with the server's `detail` message. */
export function toastError(err: unknown, fallback = "Something went wrong") {
  if (err instanceof ApiError) {
    if (err.status === 401) return; // handled by the redirect to /login
    toast.error(err.detail);
  } else if (!(err instanceof Error && err.name === "AbortError")) {
    toast.error(fallback);
  }
}

/**
 * Load a page image as a blob → object URL (the endpoint needs the bearer header,
 * so a plain <img src> won't do). The URL is revoked on unmount / page change.
 */
export function usePageImage(pageId: string | null | undefined, version = 0) {
  const [url, setUrl] = useState<string | null>(null);
  const [error, setError] = useState<ApiError | null>(null);

  useEffect(() => {
    if (!pageId) return;
    const controller = new AbortController();
    let objectUrl: string | null = null;
    let cancelled = false;
    setUrl(null);
    setError(null);
    pages
      .imageUrl(pageId, controller.signal)
      .then((u) => {
        if (cancelled) {
          URL.revokeObjectURL(u);
          return;
        }
        objectUrl = u;
        setUrl(u);
      })
      .catch((e: unknown) => {
        if (!cancelled) setError(e instanceof ApiError ? e : new ApiError(0, "Couldn't load image"));
      });
    return () => {
      cancelled = true;
      controller.abort();
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [pageId, version]);

  return { url, error };
}

/** Firm users (GET /api/users), for "verified by" names and the Team page. */
export function useUsers() {
  const swr = useSWR<UserOut[]>("/api/users", fetcher, { shouldRetryOnError: false, revalidateOnFocus: false });
  const me = useAuthStore((s) => s.user);
  const nameOf = useMemo(() => {
    const map = new Map((swr.data ?? []).map((u) => [u.id, u.email]));
    return (id: string | null | undefined): string => {
      if (!id) return "";
      if (me && id === me.id) return `you (${me.email})`;
      return map.get(id) ?? "a teammate";
    };
  }, [swr.data, me]);
  return { ...swr, nameOf };
}


/**
 * field id → document id for an engagement, so a flag's related_field_ids can
 * link to the document review page. There's no engagement-wide fields endpoint,
 * so this loads each document that has fields (only when `enabled`).
 */
export function useFieldDocumentIndex(engagementId: string, enabled: boolean) {
  const { data: docs } = useSWR<DocumentOut[]>(enabled ? `/api/engagements/${engagementId}/documents` : null);
  const ids = useMemo(() => (docs ?? []).filter((d) => d.field_count > 0).map((d) => d.id), [docs]);
  const { data } = useSWR(
    enabled && docs ? ["field-document-index", engagementId, ...ids] : null,
    () => Promise.all(ids.map((id) => api<DocumentDetail>(`/api/documents/${id}`))),
    { revalidateOnFocus: false },
  );
  return useMemo(() => {
    const map = new Map<string, string>();
    for (const d of data ?? []) for (const f of d.fields) map.set(f.id, d.id);
    return map;
  }, [data]);
}
