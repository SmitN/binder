"use client";

import { useState } from "react";
import useSWR from "swr";
import { toast } from "sonner";
import { CheckCircle2, Copy, ListChecks, Loader2, Plus, Undo2 } from "lucide-react";

import { DocTypeSelect } from "@/components/app/doc-type-select";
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
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { ApiError, expectedDocs } from "@/lib/api";
import { docTypeShort, plural } from "@/lib/format";
import { toastError } from "@/lib/hooks";
import type { DocType, ExpectedDocumentOut, ExpectedDocumentStatus } from "@/lib/types";

const STATUS: Record<ExpectedDocumentStatus, { label: string; variant: "verified" | "warn" | "muted" }> = {
  received: { label: "Received", variant: "verified" },
  expected: { label: "Missing", variant: "warn" },
  waived: { label: "Waived", variant: "muted" },
};
const ORDER: Record<ExpectedDocumentStatus, number> = { expected: 0, received: 1, waived: 2 };

export function ExpectedTab({ engagement, readOnly, refreshEngagement }: WorkspaceProps) {
  const key = `/api/engagements/${engagement.id}/expected-documents`;
  const { data, error, isLoading, mutate } = useSWR<ExpectedDocumentOut[]>(key);
  const [addOpen, setAddOpen] = useState(false);
  const [copying, setCopying] = useState(false);

  async function copyPrior() {
    setCopying(true);
    try {
      const added = await expectedDocs.fromPriorYear(engagement.id);
      toast.success(
        added.length ? `${plural(added.length, "expectation")} copied from last year` : "Nothing new to copy from last year",
      );
      await mutate();
      refreshEngagement();
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) {
        toast.info("No prior year on file for this client.");
      } else {
        toastError(err);
      }
    } finally {
      setCopying(false);
    }
  }

  async function setStatus(d: ExpectedDocumentOut, status: "waived" | "expected") {
    try {
      const updated = await expectedDocs.setStatus(d.id, status);
      await mutate((list) => list?.map((x) => (x.id === d.id ? updated : x)), false);
      refreshEngagement();
    } catch (err) {
      toastError(err);
    }
  }

  const rows = [...(data ?? [])].sort(
    (a, b) => ORDER[a.status] - ORDER[b.status] || a.doc_type.localeCompare(b.doc_type),
  );
  const missing = rows.filter((r) => r.status === "expected").length;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-sm text-muted-foreground">
          {rows.length
            ? missing
              ? `${plural(missing, "expected document")} not received yet.`
              : "Everything expected has been received or waived."
            : "The checklist of documents you expect from this client this year."}
        </p>
        {!readOnly && (
          <div className="flex gap-2">
            <Button variant="outline" size="sm" onClick={copyPrior} disabled={copying}>
              {copying ? <Loader2 className="animate-spin" aria-hidden /> : <Copy aria-hidden />}
              Copy from prior year
            </Button>
            <Button size="sm" onClick={() => setAddOpen(true)}>
              <Plus aria-hidden /> Add expected
            </Button>
          </div>
        )}
      </div>

      {error ? (
        <p className="text-sm text-danger">{error instanceof ApiError ? error.detail : "Couldn't load the checklist."}</p>
      ) : isLoading ? (
        <Skeleton className="h-32 w-full" />
      ) : rows.length === 0 ? (
        <EmptyState icon={ListChecks} title="No expected documents">
          Copy last year&apos;s documents as this year&apos;s checklist, or add the ones you know are coming.
        </EmptyState>
      ) : (
        <div className="rounded-lg border bg-card">
          <Table>
            <TableHeader>
              <TableRow className="hover:bg-transparent">
                <TableHead className="w-36">Type</TableHead>
                <TableHead>Payer</TableHead>
                <TableHead className="w-32">Source</TableHead>
                <TableHead className="w-28">Status</TableHead>
                <TableHead className="w-32 text-right">
                  <span className="sr-only">Actions</span>
                </TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {rows.map((d) => {
                const s = STATUS[d.status];
                const what = `${docTypeShort(d.doc_type)} from ${d.payer_name ?? "any payer"}`;
                return (
                  <TableRow key={d.id}>
                    <TableCell className="font-medium">{docTypeShort(d.doc_type)}</TableCell>
                    <TableCell>{d.payer_name ?? <span className="text-muted-foreground">Any payer</span>}</TableCell>
                    <TableCell className="text-muted-foreground">{d.source === "prior_year" ? "Prior year" : "Added manually"}</TableCell>
                    <TableCell>
                      <Badge variant={s.variant}>
                        {d.status === "received" && <CheckCircle2 aria-hidden />}
                        {s.label}
                      </Badge>
                    </TableCell>
                    <TableCell className="text-right">
                      {!readOnly && d.status === "expected" && (
                        <Button size="sm" variant="outline" aria-label={`Waive ${what}`} onClick={() => setStatus(d, "waived")}>
                          Waive
                        </Button>
                      )}
                      {!readOnly && d.status === "waived" && (
                        <Button size="sm" variant="ghost" aria-label={`Un-waive ${what}`} onClick={() => setStatus(d, "expected")}>
                          <Undo2 aria-hidden /> Un-waive
                        </Button>
                      )}
                    </TableCell>
                  </TableRow>
                );
              })}
            </TableBody>
          </Table>
        </div>
      )}

      <AddExpectedDialog
        open={addOpen}
        onOpenChange={setAddOpen}
        engagementId={engagement.id}
        onAdded={() => {
          void mutate();
          refreshEngagement();
        }}
      />
    </div>
  );
}

function AddExpectedDialog({
  open,
  onOpenChange,
  engagementId,
  onAdded,
}: {
  open: boolean;
  onOpenChange: (o: boolean) => void;
  engagementId: string;
  onAdded: () => void;
}) {
  const [type, setType] = useState<DocType | "">("");
  const [payer, setPayer] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!type) return setError("Choose a document type.");
    setPending(true);
    setError(null);
    try {
      await expectedDocs.create(engagementId, type, payer.trim() || null);
      setType("");
      setPayer("");
      onAdded();
      onOpenChange(false);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Couldn't add it.");
    } finally {
      setPending(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-md">
        <form onSubmit={submit} className="space-y-4">
          <DialogHeader>
            <DialogTitle>Add expected document</DialogTitle>
            <DialogDescription>It shows as missing until a matching document is uploaded, or you waive it.</DialogDescription>
          </DialogHeader>
          <FormError message={error} />
          <div className="space-y-1.5">
            <Label htmlFor="exp-type">Document type</Label>
            <DocTypeSelect id="exp-type" value={type} onChange={setType} exclude={["BLANK"]} />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="exp-payer">Payer (optional)</Label>
            <Input id="exp-payer" maxLength={200} placeholder="e.g. Acme Corp" value={payer} onChange={(e) => setPayer(e.target.value)} />
          </div>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="submit" disabled={pending}>
              {pending && <Loader2 className="animate-spin" aria-hidden />}
              Add
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
