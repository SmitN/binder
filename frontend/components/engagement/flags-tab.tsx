"use client";

import Link from "next/link";
import { useState } from "react";
import useSWR from "swr";
import { toast } from "sonner";
import { ArrowRight, CheckCircle2, Flag, ListChecks, Loader2 } from "lucide-react";

import { EmptyState } from "@/components/app/common";
import { FormError } from "@/components/app/auth-form";
import type { WorkspaceProps } from "@/components/engagement/context";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { ApiError, flags as flagsApi } from "@/lib/api";
import { SEVERITY, SEVERITY_ORDER, plural } from "@/lib/format";
import { useFieldDocumentIndex, useUsers } from "@/lib/hooks";
import type { FlagOut } from "@/lib/types";
import { cn } from "@/lib/utils";

export function FlagsTab({ engagement, readOnly, refreshEngagement }: WorkspaceProps) {
  const [showResolved, setShowResolved] = useState(false);
  const { data, error, isLoading, mutate } = useSWR<FlagOut[]>(
    `/api/engagements/${engagement.id}/flags?include_resolved=true`,
  );
  const { nameOf } = useUsers();
  const [resolving, setResolving] = useState<FlagOut | null>(null);
  const hasFieldFlags = (data ?? []).some((f) => f.related_field_ids.length > 0);
  const docOfField = useFieldDocumentIndex(engagement.id, hasFieldFlags);

  if (error) return <p className="text-sm text-danger">{error instanceof ApiError ? error.detail : "Couldn't load flags."}</p>;
  if (isLoading)
    return (
      <div className="space-y-2">
        <Skeleton className="h-16 w-full" />
        <Skeleton className="h-16 w-full" />
      </div>
    );

  const all = [...(data ?? [])].sort((a, b) => SEVERITY_ORDER[a.severity] - SEVERITY_ORDER[b.severity]);
  const open = all.filter((f) => !f.resolved_by);
  const resolved = all.filter((f) => f.resolved_by);
  const shown = showResolved ? [...open, ...resolved] : open;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-sm text-muted-foreground">
          Deterministic checks (format, arithmetic, year, duplicates). Errors block a FINAL export until resolved with a
          note.
        </p>
        {resolved.length > 0 && (
          <Button variant="ghost" size="sm" onClick={() => setShowResolved((v) => !v)} aria-pressed={showResolved}>
            {showResolved ? "Hide" : "Show"} {plural(resolved.length, "resolved flag")}
          </Button>
        )}
      </div>

      {shown.length === 0 ? (
        <EmptyState icon={all.length ? CheckCircle2 : Flag} title={all.length ? "All flags resolved" : "No flags"}>
          {all.length
            ? "Every flag has a resolution note."
            : engagement.status === "processing"
              ? "Checks run as each document finishes extracting."
              : "No validation rule has fired for this engagement."}
        </EmptyState>
      ) : (
        <ul className="divide-y rounded-lg border bg-card">
          {shown.map((f) => {
            const sev = SEVERITY[f.severity];
            const isResolved = !!f.resolved_by;
            const fieldId = f.related_field_ids[0];
            const docId = fieldId ? docOfField.get(fieldId) : undefined;
            const reviewHref = docId
              ? `/engagements/${engagement.id}/documents/${docId}?field=${encodeURIComponent(fieldId)}`
              : null;
            return (
              <li key={f.id} className={cn("flex items-start gap-4 px-4 py-3", isResolved && "bg-muted/30")}>
                <Tooltip>
                  <TooltipTrigger asChild>
                    <Badge
                      variant={isResolved ? "muted" : sev.variant}
                      className="mt-0.5 w-16 justify-center"
                      tabIndex={0}
                      aria-label={`${sev.label}, rule ${f.rule_key}`}
                    >
                      {sev.label}
                    </Badge>
                  </TooltipTrigger>
                  <TooltipContent>
                    Rule <code className="font-mono">{f.rule_key}</code>
                  </TooltipContent>
                </Tooltip>
                <div className="min-w-0 flex-1">
                  <p className={cn("text-sm", isResolved && "text-muted-foreground")}>{f.message}</p>
                  {f.related_field_ids.length > 0 && (
                    <p className="mt-0.5 text-xs text-muted-foreground">
                      {plural(f.related_field_ids.length, "related field")}
                    </p>
                  )}
                  {isResolved && (
                    <p className="mt-1.5 rounded-md border-l-2 border-verified bg-card px-2 py-1 text-xs">
                      <span className="font-medium">Resolved by {nameOf(f.resolved_by)}:</span> {f.resolution_note}
                    </p>
                  )}
                </div>
                <div className="flex shrink-0 items-center gap-2">
                  {reviewHref && (
                    <Button asChild size="sm" variant="ghost">
                      <Link href={reviewHref}>
                        Go to field <ArrowRight aria-hidden />
                      </Link>
                    </Button>
                  )}
                  {f.rule_key === "expected_missing" && (
                    <Button asChild size="sm" variant="ghost">
                      <Link href={`/engagements/${engagement.id}?tab=expected`} replace scroll={false}>
                        <ListChecks aria-hidden /> Go to checklist
                      </Link>
                    </Button>
                  )}
                  {!isResolved && !readOnly && (
                    <Button size="sm" variant="outline" onClick={() => setResolving(f)}>
                      Resolve
                    </Button>
                  )}
                </div>
              </li>
            );
          })}
        </ul>
      )}

      <ResolveFlagDialog
        flag={resolving}
        onClose={() => setResolving(null)}
        onResolved={() => {
          void mutate();
          refreshEngagement();
        }}
      />
    </div>
  );
}

export function ResolveFlagDialog({
  flag,
  onClose,
  onResolved,
}: {
  flag: FlagOut | null;
  onClose: () => void;
  onResolved: (f: FlagOut) => void;
}) {
  const [note, setNote] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!flag) return;
    if (!note.trim()) return setError("A resolution note is required: say why this is OK or what you did.");
    setPending(true);
    setError(null);
    try {
      const f = await flagsApi.resolve(flag.id, note.trim());
      toast.success("Flag resolved");
      setNote("");
      onResolved(f);
      onClose();
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Couldn't resolve the flag.");
    } finally {
      setPending(false);
    }
  }

  return (
    <Dialog
      open={flag !== null}
      onOpenChange={(o) => {
        if (!o) {
          setNote("");
          setError(null);
          onClose();
        }
      }}
    >
      <DialogContent className="sm:max-w-lg">
        <form onSubmit={submit} className="space-y-4">
          <DialogHeader>
            <DialogTitle>Resolve flag</DialogTitle>
            <DialogDescription>{flag?.message}</DialogDescription>
          </DialogHeader>
          <FormError message={error} />
          <div className="space-y-1.5">
            <Label htmlFor="resolution-note">Resolution note (required)</Label>
            <Textarea
              id="resolution-note"
              autoFocus
              rows={4}
              maxLength={2000}
              placeholder="e.g. Confirmed with client: second W-2 is a corrected copy."
              value={note}
              onChange={(e) => setNote(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) void submit(e);
              }}
            />
            <p className="text-xs text-muted-foreground">
              Saved to the audit trail with your name. Don&apos;t paste SSNs or amounts.
            </p>
          </div>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose}>
              Cancel
            </Button>
            <Button type="submit" disabled={pending}>
              {pending && <Loader2 className="animate-spin" aria-hidden />}
              Resolve
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
