"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import useSWR from "swr";
import { ChevronRight, FolderOpen, Loader2, Pencil, Plus } from "lucide-react";

import { ClientDialog } from "@/components/app/client-dialog";
import { FormError } from "@/components/app/auth-form";
import { EmptyState, LoadError, PageHeader, StatusPill } from "@/components/app/common";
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
import { ApiError, clients } from "@/lib/api";
import type { ClientOut, EngagementOut } from "@/lib/types";

export default function ClientDetailPage({ params }: { params: { id: string } }) {
  const router = useRouter();
  const client = useSWR<ClientOut>(`/api/clients/${params.id}`);
  const engagements = useSWR<EngagementOut[]>(`/api/engagements?client_id=${params.id}`);
  const [editOpen, setEditOpen] = useState(false);
  const [newOpen, setNewOpen] = useState(false);

  if (client.error) {
    return (
      <div className="mx-auto max-w-6xl p-6 lg:p-8">
        <LoadError error={client.error} backHref="/clients" backLabel="Back to clients" />
      </div>
    );
  }

  const c = client.data;
  return (
    <div className="mx-auto max-w-6xl p-6 lg:p-8">
      <PageHeader
        breadcrumb={
          <Link href="/clients" className="hover:underline">
            Clients
          </Link>
        }
        title={c ? c.display_name : <Skeleton className="h-7 w-64" />}
        description={
          c && (
            <span className="tabular">
              {c.external_ref ? `Ref ${c.external_ref}` : "No external ref"}
              {" · "}
              {c.ssn_last4 ? `SSN •••-••-${c.ssn_last4}` : "No SSN on file"}
            </span>
          )
        }
        actions={
          <>
            <Button variant="outline" onClick={() => setEditOpen(true)} disabled={!c}>
              <Pencil aria-hidden /> Edit
            </Button>
            <Button onClick={() => setNewOpen(true)} disabled={!c}>
              <Plus aria-hidden /> New engagement
            </Button>
          </>
        }
      />

      <h2 className="mb-3 text-sm font-semibold">Engagements</h2>
      {engagements.isLoading ? (
        <div className="space-y-2">
          <Skeleton className="h-14 w-full" />
          <Skeleton className="h-14 w-full" />
        </div>
      ) : engagements.error ? (
        <LoadError error={engagements.error} />
      ) : !engagements.data?.length ? (
        <EmptyState
          icon={FolderOpen}
          title="No engagements yet"
          action={
            <Button onClick={() => setNewOpen(true)}>
              <Plus aria-hidden /> New engagement
            </Button>
          }
        >
          Open an engagement for a tax year to start collecting this client&apos;s documents.
        </EmptyState>
      ) : (
        <ul className="divide-y rounded-lg border bg-card">
          {engagements.data.map((e) => (
            <li key={e.id}>
              <Link
                href={`/engagements/${e.id}`}
                className="flex items-center gap-4 px-4 py-3 hover:bg-muted/50 focus-visible:bg-muted/50"
              >
                <span className="tabular text-base font-semibold">{e.tax_year}</span>
                <StatusPill status={e.status} />
                <span className="flex-1 text-sm text-muted-foreground">Tax year {e.tax_year} engagement</span>
                <ChevronRight className="h-4 w-4 text-muted-foreground" aria-hidden />
              </Link>
            </li>
          ))}
        </ul>
      )}

      {c && (
        <ClientDialog open={editOpen} onOpenChange={setEditOpen} client={c} onSaved={(u) => client.mutate(u, false)} />
      )}
      <NewEngagementDialog
        open={newOpen}
        onOpenChange={setNewOpen}
        clientId={params.id}
        existingYears={(engagements.data ?? []).map((e) => e.tax_year)}
        onCreated={(e) => {
          void engagements.mutate();
          router.push(`/engagements/${e.id}`);
        }}
      />
    </div>
  );
}

function NewEngagementDialog({
  open,
  onOpenChange,
  clientId,
  existingYears,
  onCreated,
}: {
  open: boolean;
  onOpenChange: (o: boolean) => void;
  clientId: string;
  existingYears: number[];
  onCreated: (e: EngagementOut) => void;
}) {
  const thisYear = new Date().getFullYear();
  // During tax season you're almost always preparing last year's return.
  const [year, setYear] = useState(String(thisYear - 1));
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    const y = Number(year);
    if (!Number.isInteger(y) || y < 2000 || y > thisYear + 1) {
      return setError(`Tax year must be between 2000 and ${thisYear + 1}.`);
    }
    if (existingYears.includes(y)) return setError(`This client already has a ${y} engagement.`);
    setPending(true);
    setError(null);
    try {
      onCreated(await clients.createEngagement(clientId, y));
      onOpenChange(false);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Couldn't create the engagement.");
    } finally {
      setPending(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-sm">
        <form onSubmit={submit} className="space-y-4" noValidate>
          <DialogHeader>
            <DialogTitle>New engagement</DialogTitle>
            <DialogDescription>One engagement per client per tax year.</DialogDescription>
          </DialogHeader>
          <FormError message={error} />
          <div className="space-y-1.5">
            <Label htmlFor="tax-year">Tax year</Label>
            <Input
              id="tax-year"
              inputMode="numeric"
              className="tabular"
              autoFocus
              value={year}
              onChange={(e) => setYear(e.target.value.replace(/\D/g, "").slice(0, 4))}
            />
          </div>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="submit" disabled={pending}>
              {pending && <Loader2 className="animate-spin" aria-hidden />}
              Create engagement
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
