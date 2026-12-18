"use client";

import Link from "next/link";
import { useMemo } from "react";
import useSWR from "swr";
import { AlertTriangle, CheckCircle2, ChevronRight, FileStack } from "lucide-react";

import { EmptyState } from "@/components/app/common";
import type { WorkspaceProps } from "@/components/engagement/context";
import { Badge } from "@/components/ui/badge";
import { Progress } from "@/components/ui/progress";
import { Skeleton } from "@/components/ui/skeleton";
import { ApiError } from "@/lib/api";
import { DOC_TYPE_LABELS, docTypeShort, pct } from "@/lib/format";
import { DOC_TYPES, type DocType, type DocumentOut, type DocumentStatus } from "@/lib/types";
import { cn } from "@/lib/utils";

const STATUS_BADGE: Record<DocumentStatus, { label: string; variant: "muted" | "draft" | "verified" | "outline" }> = {
  classified: { label: "Extracting…", variant: "muted" },
  extracted: { label: "AI draft", variant: "draft" },
  verified: { label: "Verified", variant: "verified" },
  rejected: { label: "Rejected", variant: "outline" },
};

export function DocumentsTab({ engagement }: WorkspaceProps) {
  const processing = engagement.status === "processing";
  const { data, error, isLoading } = useSWR<DocumentOut[]>(`/api/engagements/${engagement.id}/documents`, {
    refreshInterval: processing ? 3000 : 0,
  });

  const groups = useMemo(() => {
    const by = new Map<DocType, DocumentOut[]>();
    for (const d of data ?? []) {
      const list = by.get(d.doc_type) ?? [];
      list.push(d);
      by.set(d.doc_type, list);
    }
    return DOC_TYPES.filter((t) => by.has(t)).map((t) => ({
      type: t,
      // Work first: unverified, then verified, rejected last.
      docs: by.get(t)!.sort((a, b) => rank(a.status) - rank(b.status) || (a.payer_name ?? "").localeCompare(b.payer_name ?? "")),
    }));
  }, [data]);

  if (error) return <p className="text-sm text-danger">{error instanceof ApiError ? error.detail : "Couldn't load documents."}</p>;
  if (isLoading)
    return (
      <div className="space-y-2">
        {Array.from({ length: 4 }).map((_, i) => (
          <Skeleton key={i} className="h-12 w-full" />
        ))}
      </div>
    );
  if (!data?.length)
    return (
      <EmptyState icon={FileStack} title={processing ? "Documents are on their way" : "No documents yet"}>
        {processing
          ? "Pages are being classified and grouped into documents. They'll appear here as each one is ready."
          : "Upload the client's files on the Upload tab. Each page is classified and grouped into documents for review."}
      </EmptyState>
    );

  const toReview = data.filter((d) => d.status === "extracted").length;

  return (
    <div className="space-y-6">
      <p className="text-sm text-muted-foreground">
        {toReview > 0
          ? `${toReview} ${toReview === 1 ? "document is an AI draft" : "documents are AI drafts"} awaiting human review. Open one to verify its fields.`
          : "Every extracted document has been reviewed."}
      </p>
      {groups.map(({ type, docs }) => (
        <section key={type} aria-labelledby={`g-${type}`}>
          <h3 id={`g-${type}`} className="mb-2 flex items-baseline gap-2 text-sm font-semibold">
            {docTypeShort(type)}
            <span className="font-normal text-muted-foreground">{DOC_TYPE_LABELS[type].replace(/^\S+\s/, "")}</span>
            <span className="tabular text-xs font-normal text-muted-foreground">· {docs.length}</span>
          </h3>
          <div className="overflow-hidden rounded-lg border bg-card">
            <div className={`${ROW_GRID} border-b bg-muted/40 px-4 py-2 text-xs font-medium uppercase tracking-wide text-muted-foreground`}>
              <span>Payer</span>
              <span className="hidden text-right xl:block">Pages</span>
              <span className="hidden text-right xl:block">Confidence</span>
              <span>Verified</span>
              <span>Needs a look</span>
              <span>Status</span>
              <span />
            </div>
            <ul className="divide-y">
              {docs.map((d) => (
                <DocRow key={d.id} d={d} engagementId={engagement.id} />
              ))}
            </ul>
          </div>
        </section>
      ))}
    </div>
  );
}

// Payer gets the room; Pages and Confidence only show from xl up so the payer
// name stays readable at 1024px.
const ROW_GRID =
  "grid items-center gap-3 grid-cols-[minmax(12rem,1fr)_10rem_8rem_7rem_1.5rem] xl:grid-cols-[minmax(12rem,1fr)_4rem_6rem_12rem_8rem_7rem_1.5rem]";

function rank(s: DocumentStatus) {
  return { extracted: 0, classified: 1, verified: 2, rejected: 3 }[s];
}

function DocRow({ d, engagementId }: { d: DocumentOut; engagementId: string }) {
  const s = STATUS_BADGE[d.status];
  const progress = d.field_count ? Math.round((d.fields_verified / d.field_count) * 100) : 0;
  const rejected = d.status === "rejected";
  return (
    <li>
      <Link
        href={`/engagements/${engagementId}/documents/${d.id}`}
        className={cn(
          ROW_GRID,
          "px-4 py-2.5 text-sm hover:bg-muted/50 focus-visible:bg-muted/50",
          rejected && "text-muted-foreground",
        )}
      >
        <span className={cn("truncate font-medium", rejected && "line-through")}>
          {d.payer_name ?? <span className="font-normal italic text-muted-foreground">Payer not printed</span>}
          {d.tax_year_detected && <span className="tabular ml-2 text-xs font-normal text-muted-foreground">{d.tax_year_detected}</span>}
        </span>
        <span className="tabular hidden text-right xl:block">{d.page_ids.length}</span>
        <span className="tabular hidden text-right xl:block">{pct(d.confidence)}</span>
        <span className="flex items-center gap-2">
          {d.field_count === 0 ? (
            <span className="text-xs text-muted-foreground">No fields</span>
          ) : (
            <>
              <Progress
                value={progress}
                className="h-1.5 w-20"
                indicatorClassName="bg-verified"
                aria-label={`${d.fields_verified} of ${d.field_count} fields verified`}
              />
              <span className="tabular text-xs text-muted-foreground">
                {d.fields_verified}/{d.field_count}
              </span>
            </>
          )}
        </span>
        <span>
          {d.low_confidence_count > 0 && !rejected ? (
            <Badge variant="warn">
              <AlertTriangle aria-hidden /> {d.low_confidence_count} low
            </Badge>
          ) : d.status === "verified" ? (
            <CheckCircle2 className="h-4 w-4 text-verified" aria-label="All verified" />
          ) : (
            <span className="text-xs text-muted-foreground">—</span>
          )}
        </span>
        <span>
          <Badge variant={s.variant}>{s.label}</Badge>
        </span>
        <ChevronRight className="h-4 w-4 text-muted-foreground" aria-hidden />
      </Link>
    </li>
  );
}
