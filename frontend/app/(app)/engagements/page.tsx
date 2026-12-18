"use client";

import Link from "next/link";
import { useState } from "react";
import useSWR from "swr";
import { Briefcase, ChevronRight } from "lucide-react";

import { EmptyState, LoadError, PageHeader, StatusPill } from "@/components/app/common";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { ENGAGEMENT_STATUS } from "@/lib/format";
import type { EngagementOut, EngagementStatus } from "@/lib/types";
import { cn } from "@/lib/utils";

const FILTERS: (EngagementStatus | "all")[] = ["all", "intake", "processing", "review", "complete"];

export default function EngagementsPage() {
  const [status, setStatus] = useState<EngagementStatus | "all">("all");
  const key = status === "all" ? "/api/engagements" : `/api/engagements?status=${status}`;
  const { data, error, isLoading } = useSWR<EngagementOut[]>(key);

  return (
    <div className="mx-auto max-w-6xl p-6 lg:p-8">
      <PageHeader title="Engagements" description="Every client-year your firm is working on, newest first." />
      <div className="mb-4 flex flex-wrap gap-1" role="group" aria-label="Filter by status">
        {FILTERS.map((f) => (
          <button
            key={f}
            type="button"
            aria-pressed={status === f}
            onClick={() => setStatus(f)}
            className={cn(
              "rounded-full border px-3 py-1 text-xs font-medium transition-colors",
              status === f ? "border-primary bg-primary text-primary-foreground" : "bg-card hover:bg-accent",
            )}
          >
            {f === "all" ? "All" : ENGAGEMENT_STATUS[f].label}
          </button>
        ))}
      </div>
      {error ? (
        <LoadError error={error} />
      ) : isLoading ? (
        <div className="space-y-2">
          {Array.from({ length: 4 }).map((_, i) => (
            <Skeleton key={i} className="h-11 w-full" />
          ))}
        </div>
      ) : !data?.length ? (
        <EmptyState
          icon={Briefcase}
          title={status === "all" ? "No engagements yet" : `No engagements ${ENGAGEMENT_STATUS[status].label.toLowerCase()}`}
          action={
            <Button asChild variant="outline">
              <Link href="/clients">Go to clients</Link>
            </Button>
          }
        >
          Engagements are opened from a client&apos;s page, one per tax year.
        </EmptyState>
      ) : (
        <div className="rounded-lg border bg-card">
          <Table>
            <TableHeader>
              <TableRow className="hover:bg-transparent">
                <TableHead>Client</TableHead>
                <TableHead className="w-28">Tax year</TableHead>
                <TableHead className="w-36">Status</TableHead>
                <TableHead className="w-10" />
              </TableRow>
            </TableHeader>
            <TableBody>
              {data.map((e) => (
                <TableRow key={e.id} className="relative">
                  <TableCell className="font-medium">
                    <Link href={`/engagements/${e.id}`} className="after:absolute after:inset-0 hover:underline">
                      {e.client_display_name}
                    </Link>
                  </TableCell>
                  <TableCell className="tabular">{e.tax_year}</TableCell>
                  <TableCell>
                    <StatusPill status={e.status} />
                  </TableCell>
                  <TableCell>
                    <ChevronRight className="h-4 w-4 text-muted-foreground" aria-hidden />
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      )}
    </div>
  );
}
