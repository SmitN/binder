"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMemo, useState } from "react";
import useSWR from "swr";
import { Plus, Search, UsersRound } from "lucide-react";

import { ClientDialog } from "@/components/app/client-dialog";
import { EmptyState, LoadError, PageHeader } from "@/components/app/common";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import type { ClientOut } from "@/lib/types";

export default function ClientsPage() {
  const router = useRouter();
  const { data, error, isLoading, mutate } = useSWR<ClientOut[]>("/api/clients");
  const [q, setQ] = useState("");
  const [open, setOpen] = useState(false);

  const filtered = useMemo(() => {
    const needle = q.trim().toLowerCase();
    if (!data) return [];
    if (!needle) return data;
    return data.filter(
      (c) =>
        c.display_name.toLowerCase().includes(needle) ||
        (c.external_ref ?? "").toLowerCase().includes(needle) ||
        (c.ssn_last4 ?? "").includes(needle),
    );
  }, [data, q]);

  return (
    <div className="mx-auto max-w-6xl p-6 lg:p-8">
      <PageHeader
        title="Clients"
        description="Everyone your firm prepares returns for."
        actions={
          <Button onClick={() => setOpen(true)}>
            <Plus aria-hidden /> New client
          </Button>
        }
      />
      {error ? (
        <LoadError error={error} />
      ) : (
        <>
          <div className="relative mb-4 max-w-sm">
            <Search className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-muted-foreground" aria-hidden />
            <Input
              type="search"
              placeholder="Search name, ref or SSN last 4"
              aria-label="Search clients"
              className="pl-8"
              value={q}
              onChange={(e) => setQ(e.target.value)}
            />
          </div>
          {isLoading ? (
            <div className="space-y-2">
              {Array.from({ length: 5 }).map((_, i) => (
                <Skeleton key={i} className="h-11 w-full" />
              ))}
            </div>
          ) : data && data.length === 0 ? (
            <EmptyState
              icon={UsersRound}
              title="No clients yet"
              action={
                <Button onClick={() => setOpen(true)}>
                  <Plus aria-hidden /> Add your first client
                </Button>
              }
            >
              Add a client, open an engagement for the tax year, then drop in their documents.
            </EmptyState>
          ) : filtered.length === 0 ? (
            <p className="py-8 text-center text-sm text-muted-foreground">No clients match “{q}”.</p>
          ) : (
            <div className="rounded-lg border bg-card">
              <Table>
                <TableHeader>
                  <TableRow className="hover:bg-transparent">
                    <TableHead>Client</TableHead>
                    <TableHead>External ref</TableHead>
                    <TableHead className="w-32">SSN</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {filtered.map((c) => (
                    <TableRow
                      key={c.id}
                      className="cursor-pointer"
                      onClick={() => router.push(`/clients/${c.id}`)}
                    >
                      <TableCell className="font-medium">
                        <Link href={`/clients/${c.id}`} className="hover:underline" onClick={(e) => e.stopPropagation()}>
                          {c.display_name}
                        </Link>
                      </TableCell>
                      <TableCell className="text-muted-foreground">{c.external_ref ?? "—"}</TableCell>
                      <TableCell className="tabular text-muted-foreground">
                        {c.ssn_last4 ? `•••-••-${c.ssn_last4}` : "—"}
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </div>
          )}
        </>
      )}
      <ClientDialog
        open={open}
        onOpenChange={setOpen}
        onSaved={(c) => {
          void mutate();
          router.push(`/clients/${c.id}`);
        }}
      />
    </div>
  );
}
