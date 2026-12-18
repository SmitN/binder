"use client";

import { useState } from "react";
import useSWR from "swr";
import { toast } from "sonner";
import { CheckCircle2, CircleAlert, FileSpreadsheet, FileText, Loader2, Lock } from "lucide-react";

import type { WorkspaceProps } from "@/components/engagement/context";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { downloadFile, engagements } from "@/lib/api";
import { plural } from "@/lib/format";
import { toastError } from "@/lib/hooks";
import type { DocumentOut } from "@/lib/types";
import { cn } from "@/lib/utils";

export function ExportTab({ engagement, readOnly, refreshEngagement }: WorkspaceProps) {
  const { data: docs } = useSWR<DocumentOut[]>(`/api/engagements/${engagement.id}/documents`);
  const [busy, setBusy] = useState<"pdf" | "xlsx" | "complete" | null>(null);
  const c = engagement.counts;

  const live = (docs ?? []).filter((d) => d.status !== "rejected");
  const unverifiedDocs = docs ? live.filter((d) => d.status !== "verified").length : c.documents - c.documents_verified;
  // No live documents: one blocker line instead of two that say the same thing,
  // and nothing to download.
  const noDocs = docs ? live.length === 0 : c.documents === 0;
  const pipelineDone = engagement.status !== "processing" && engagement.status !== "intake";
  const blockers = noDocs
    ? [
        {
          ok: false,
          text:
            engagement.status === "processing"
              ? "Uploads are still processing: no documents yet"
              : engagement.status === "intake"
                ? "No documents uploaded yet"
                : "No documents to verify",
        },
        {
          ok: c.open_error_flags === 0,
          text: c.open_error_flags === 0 ? "No unresolved error flags" : `${plural(c.open_error_flags, "error flag")} unresolved`,
        },
      ]
    : [
        {
          ok: pipelineDone,
          text:
            engagement.status === "intake"
              ? "No documents uploaded yet"
              : engagement.status === "processing"
                ? "Uploads are still processing"
                : "All uploads processed",
        },
        {
          ok: unverifiedDocs === 0 && live.length > 0,
          text:
            live.length === 0 && docs
              ? "No documents to verify"
              : unverifiedDocs === 0
                ? "Every document verified"
                : `${plural(unverifiedDocs, "document")} not yet verified (${c.fields - c.fields_verified} of ${c.fields} fields unverified)`,
        },
        {
          ok: c.open_error_flags === 0,
          text: c.open_error_flags === 0 ? "No unresolved error flags" : `${plural(c.open_error_flags, "error flag")} unresolved`,
        },
      ];
  const final = blockers.every((b) => b.ok);
  const fileBase = `${engagement.client_display_name.replace(/[^\w\- ]+/g, "").trim() || "client"} ${engagement.tax_year}`;

  async function download(kind: "pdf" | "xlsx") {
    setBusy(kind);
    try {
      if (kind === "pdf") {
        await downloadFile(`/api/engagements/${engagement.id}/export/binder.pdf`, `${fileBase} binder.pdf`);
      } else {
        await downloadFile(`/api/engagements/${engagement.id}/export/workpaper.xlsx`, `${fileBase} workpaper.xlsx`);
      }
    } catch (err) {
      toastError(err, "Export failed");
    } finally {
      setBusy(null);
    }
  }

  async function complete() {
    setBusy("complete");
    try {
      await engagements.setStatus(engagement.id, "complete");
      toast.success("Engagement marked complete");
      refreshEngagement();
    } catch (err) {
      toastError(err);
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_22rem]">
      <Card>
        <CardHeader className="flex-row items-start justify-between gap-4 space-y-0">
          <div className="space-y-1.5">
            <CardTitle>Binder and workpaper</CardTitle>
            <CardDescription>Generated on demand from the current review state.</CardDescription>
          </div>
          <Badge variant={final ? "verified" : "draft"} className="px-2.5 py-1 text-sm">
            {final ? "FINAL" : "DRAFT"}
          </Badge>
        </CardHeader>
        <CardContent className="space-y-5">
          <div
            className={cn(
              "rounded-md border px-4 py-3 text-sm",
              final ? "border-verified/30 bg-verified-muted text-verified" : "border-draft/30 bg-draft-muted text-draft",
            )}
          >
            {final ? (
              <p>
                <span className="font-semibold">Exports will be FINAL.</span> Every document was verified by a person and
                no error flags are open.
              </p>
            ) : (
              <p>
                <span className="font-semibold">Exports will be marked DRAFT</span> on every page until every document is
                verified by a person and every error flag is resolved. You can still download them to work from.
              </p>
            )}
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            <ExportButton
              icon={FileText}
              title="Binder PDF"
              desc="Cover, contents, pages by doc type, flags and field summaries"
              busy={busy === "pdf"}
              disabled={noDocs}
              onClick={() => download("pdf")}
            />
            <ExportButton
              icon={FileSpreadsheet}
              title="Workpaper XLSX"
              desc="Summary, a sheet per doc type, flags, verification trail"
              busy={busy === "xlsx"}
              disabled={noDocs}
              onClick={() => download("xlsx")}
            />
          </div>
          {noDocs && (
            <p className="text-xs text-muted-foreground">Downloads are available once this engagement has documents.</p>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>{final ? "Ready for FINAL" : "What's blocking FINAL"}</CardTitle>
        </CardHeader>
        <CardContent className="space-y-4">
          <ul className="space-y-2.5">
            {blockers.map((b) => (
              <li key={b.text} className="flex items-start gap-2 text-sm">
                {b.ok ? (
                  <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-verified" aria-label="Done" />
                ) : (
                  <CircleAlert className="mt-0.5 h-4 w-4 shrink-0 text-warn" aria-label="Blocking" />
                )}
                <span className={b.ok ? "text-muted-foreground" : ""}>{b.text}</span>
              </li>
            ))}
          </ul>
          {readOnly ? (
            <p className="flex items-center gap-2 rounded-md bg-verified-muted px-3 py-2 text-sm text-verified">
              <Lock className="h-4 w-4" aria-hidden /> Engagement is complete.
            </p>
          ) : (
            <div className="space-y-2">
              <Button className="w-full" variant="verify" disabled={!final || busy === "complete"} onClick={complete}>
                {busy === "complete" ? <Loader2 className="animate-spin" aria-hidden /> : <Lock aria-hidden />}
                Mark engagement complete
              </Button>
              <p className="text-xs text-muted-foreground">
                Completing locks the review. An admin can reopen it later.
              </p>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}

function ExportButton({
  icon: Icon,
  title,
  desc,
  busy,
  disabled = false,
  onClick,
}: {
  icon: typeof FileText;
  title: string;
  desc: string;
  busy: boolean;
  disabled?: boolean;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={busy || disabled}
      className="flex items-start gap-3 rounded-lg border bg-card p-4 text-left transition-colors enabled:hover:border-primary/50 enabled:hover:bg-primary/5 disabled:cursor-not-allowed disabled:opacity-60"
    >
      <span className="rounded-md bg-primary/10 p-2 text-primary">
        {busy ? <Loader2 className="h-5 w-5 animate-spin" aria-hidden /> : <Icon className="h-5 w-5" aria-hidden />}
      </span>
      <span>
        <span className="block text-sm font-semibold">Download {title}</span>
        <span className="block text-xs text-muted-foreground">{desc}</span>
      </span>
    </button>
  );
}
