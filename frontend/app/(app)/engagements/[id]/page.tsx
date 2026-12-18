"use client";

import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import useSWR from "swr";
import { toast } from "sonner";
import { AlertTriangle, Download, FileStack, Flag, ListChecks, Lock, RotateCcw, Upload } from "lucide-react";

import { LoadError, StatusPill } from "@/components/app/common";
import { DocumentsTab } from "@/components/engagement/documents-tab";
import { ExpectedTab } from "@/components/engagement/expected-tab";
import { ExportTab } from "@/components/engagement/export-tab";
import { FlagsTab } from "@/components/engagement/flags-tab";
import { UploadTab } from "@/components/engagement/upload-tab";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Progress } from "@/components/ui/progress";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { engagements } from "@/lib/api";
import { plural } from "@/lib/format";
import { toastError } from "@/lib/hooks";
import type { EngagementDetail } from "@/lib/types";
import { useAuthStore } from "@/store/auth";

const TABS = ["upload", "documents", "flags", "expected", "export"] as const;
type Tab = (typeof TABS)[number];

function Workspace({ id }: { id: string }) {
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const isAdmin = useAuthStore((s) => s.user?.role === "admin");
  const { data: e, error, mutate } = useSWR<EngagementDetail>(`/api/engagements/${id}`, {
    // Live counts while the pipeline is running.
    refreshInterval: (d) => (d && (d.status === "processing" || d.status === "intake") ? 3000 : 0),
  });
  const [reopening, setReopening] = useState(false);

  if (error) {
    return (
      <div className="mx-auto max-w-5xl p-8">
        <LoadError error={error} backHref="/engagements" backLabel="Back to engagements" />
      </div>
    );
  }
  if (!e) {
    return (
      <div className="p-6 lg:p-8">
        <Skeleton className="mb-2 h-4 w-40" />
        <Skeleton className="mb-6 h-8 w-80" />
        <Skeleton className="mb-6 h-16 w-full" />
        <Skeleton className="h-64 w-full" />
      </div>
    );
  }

  const requested = params.get("tab") as Tab | null;
  const tab: Tab = requested && TABS.includes(requested) ? requested : e.counts.uploads === 0 ? "upload" : "documents";
  const setTab = (t: string) => router.replace(`${pathname}?tab=${t}`, { scroll: false });

  const readOnly = e.status === "complete";
  const c = e.counts;
  const attention = c.uploads_needing_attention ?? 0;
  const fieldPct = c.fields ? Math.round((c.fields_verified / c.fields) * 100) : 0;

  async function reopen() {
    setReopening(true);
    try {
      await engagements.setStatus(id, "review");
      toast.success("Engagement reopened for review");
      await mutate();
    } catch (err) {
      toastError(err);
    } finally {
      setReopening(false);
    }
  }

  const props = { engagement: e, readOnly, isAdmin, refreshEngagement: () => void mutate() };

  return (
    <div className="p-6 lg:p-8">
      <div className="mb-1 text-sm text-muted-foreground">
        <Link href="/clients" className="hover:underline">
          Clients
        </Link>
        <span className="mx-1.5">/</span>
        <Link href={`/clients/${e.client_id}`} className="hover:underline">
          {e.client_display_name}
        </Link>
      </div>
      <div className="mb-5 flex flex-wrap items-center gap-3">
        <h1 className="text-xl font-semibold tracking-tight">
          {e.client_display_name} <span className="tabular text-muted-foreground">· {e.tax_year}</span>
        </h1>
        <StatusPill status={e.status} />
      </div>

      <div className="mb-5 grid grid-cols-2 gap-px overflow-hidden rounded-lg border bg-border md:grid-cols-5">
        <Stat label="Uploads" value={c.uploads} sub={plural(c.pages, "page")} />
        <Stat label="Documents verified" value={`${c.documents_verified} / ${c.documents}`} />
        <div className="bg-card px-4 py-3">
          <p className="text-xs font-medium text-muted-foreground">Fields verified</p>
          <p className="tabular text-lg font-semibold">
            {c.fields_verified} / {c.fields}
          </p>
          <Progress value={fieldPct} className="mt-1 h-1.5" indicatorClassName="bg-verified" aria-label="Fields verified" />
        </div>
        <Stat
          label="Open flags"
          value={c.open_flags}
          sub={c.open_error_flags ? `${c.open_error_flags} blocking` : "none blocking"}
          tone={c.open_error_flags ? "danger" : undefined}
        />
        <Stat
          label="Expected missing"
          value={c.expected_missing}
          tone={c.expected_missing ? "warn" : undefined}
          className="col-span-2 md:col-span-1"
        />
      </div>

      {readOnly && (
        <div className="mb-5 flex flex-wrap items-center gap-3 rounded-lg border border-verified/30 bg-verified-muted px-4 py-3 text-sm text-verified">
          <Lock className="h-4 w-4 shrink-0" aria-hidden />
          <p className="flex-1">
            <span className="font-semibold">Complete and locked.</span> Review is read-only; exports stay available.
            {!isAdmin && " Ask a firm admin to reopen it if something needs to change."}
          </p>
          {isAdmin && (
            <Button size="sm" variant="outline" onClick={reopen} disabled={reopening}>
              <RotateCcw aria-hidden /> Reopen for review
            </Button>
          )}
        </div>
      )}

      {attention > 0 && (
        <div
          role="alert"
          className="mb-5 flex flex-wrap items-center gap-3 rounded-lg border border-warn/30 bg-warn-muted px-4 py-3 text-sm text-warn"
        >
          <AlertTriangle className="h-4 w-4 shrink-0" aria-hidden />
          <p className="flex-1">
            <span className="font-semibold">{plural(attention, "upload")} need attention</span>: a password-protected
            PDF or a file that failed to process.
          </p>
          {tab !== "upload" && (
            <Button size="sm" variant="outline" onClick={() => setTab("upload")}>
              Review uploads
            </Button>
          )}
        </div>
      )}

      <Tabs value={tab} onValueChange={setTab}>
        <TabsList>
          <TabsTrigger value="upload">
            <Upload className="h-4 w-4" aria-hidden /> Upload
          </TabsTrigger>
          <TabsTrigger value="documents">
            <FileStack className="h-4 w-4" aria-hidden /> Documents
            {c.documents > 0 && <CountBadge n={c.documents} />}
          </TabsTrigger>
          <TabsTrigger value="flags">
            <Flag className="h-4 w-4" aria-hidden /> Flags
            {c.open_flags > 0 && <CountBadge n={c.open_flags} danger={c.open_error_flags > 0} />}
          </TabsTrigger>
          <TabsTrigger value="expected">
            <ListChecks className="h-4 w-4" aria-hidden /> Expected
            {c.expected_missing > 0 && <CountBadge n={c.expected_missing} />}
          </TabsTrigger>
          <TabsTrigger value="export">
            <Download className="h-4 w-4" aria-hidden /> Export
          </TabsTrigger>
        </TabsList>
        <TabsContent value="upload">
          <UploadTab {...props} />
        </TabsContent>
        <TabsContent value="documents">
          <DocumentsTab {...props} />
        </TabsContent>
        <TabsContent value="flags">
          <FlagsTab {...props} />
        </TabsContent>
        <TabsContent value="expected">
          <ExpectedTab {...props} />
        </TabsContent>
        <TabsContent value="export">
          <ExportTab {...props} />
        </TabsContent>
      </Tabs>
    </div>
  );
}

function CountBadge({ n, danger }: { n: number; danger?: boolean }) {
  return (
    <Badge variant={danger ? "danger" : "muted"} className="tabular ml-0.5 px-1.5 py-0 text-[11px]">
      {n}
    </Badge>
  );
}

function Stat({
  label,
  value,
  sub,
  tone,
  className,
}: {
  label: string;
  value: React.ReactNode;
  sub?: string;
  tone?: "danger" | "warn";
  className?: string;
}) {
  return (
    <div className={`bg-card px-4 py-3 ${className ?? ""}`}>
      <p className="text-xs font-medium text-muted-foreground">{label}</p>
      <p className={`tabular text-lg font-semibold ${tone === "danger" ? "text-danger" : tone === "warn" ? "text-warn" : ""}`}>
        {value}
      </p>
      {sub && <p className="text-xs text-muted-foreground">{sub}</p>}
    </div>
  );
}

export default function EngagementPage({ params }: { params: { id: string } }) {
  return (
    <Suspense>
      <Workspace id={params.id} />
    </Suspense>
  );
}
