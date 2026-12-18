import Link from "next/link";
import { FileQuestion, type LucideIcon } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ApiError } from "@/lib/api";
import { ENGAGEMENT_STATUS } from "@/lib/format";
import type { EngagementStatus } from "@/lib/types";
import { cn } from "@/lib/utils";

export function PageHeader({
  title,
  description,
  actions,
  breadcrumb,
}: {
  title: React.ReactNode;
  description?: React.ReactNode;
  actions?: React.ReactNode;
  breadcrumb?: React.ReactNode;
}) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div className="min-w-0">
        {breadcrumb && <div className="mb-1 text-sm text-muted-foreground">{breadcrumb}</div>}
        <h1 className="truncate text-xl font-semibold tracking-tight">{title}</h1>
        {description && <div className="mt-1 text-sm text-muted-foreground">{description}</div>}
      </div>
      {actions && <div className="flex items-center gap-2">{actions}</div>}
    </div>
  );
}

export function EmptyState({
  icon: Icon,
  title,
  children,
  action,
  className,
}: {
  icon: LucideIcon;
  title: string;
  children?: React.ReactNode;
  action?: React.ReactNode;
  className?: string;
}) {
  return (
    <div
      className={cn(
        "flex flex-col items-center justify-center rounded-lg border border-dashed bg-card px-6 py-12 text-center",
        className,
      )}
    >
      <div className="mb-3 rounded-full bg-muted p-3">
        <Icon className="h-5 w-5 text-muted-foreground" aria-hidden />
      </div>
      <h3 className="text-sm font-semibold">{title}</h3>
      {children && <div className="mt-1 max-w-sm text-sm text-muted-foreground">{children}</div>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

export function StatusPill({ status, className }: { status: EngagementStatus; className?: string }) {
  const s = ENGAGEMENT_STATUS[status];
  return (
    <Badge variant={s.variant} className={className}>
      {s.label}
    </Badge>
  );
}

/** Not-found / error state for a failed SWR load. */
export function LoadError({ error, backHref, backLabel }: { error: unknown; backHref?: string; backLabel?: string }) {
  const notFound = error instanceof ApiError && error.status === 404;
  return (
    <EmptyState
      icon={FileQuestion}
      title={notFound ? "Not found" : "Couldn't load this"}
      action={
        backHref ? (
          <Button asChild variant="outline" size="sm">
            <Link href={backHref}>{backLabel ?? "Go back"}</Link>
          </Button>
        ) : undefined
      }
    >
      {notFound
        ? "It may have been deleted, or it belongs to a different firm."
        : error instanceof ApiError
          ? error.detail
          : "Check your connection and try again."}
    </EmptyState>
  );
}

export function Kbd({ children, className }: { children: React.ReactNode; className?: string }) {
  return (
    <kbd
      className={cn(
        "inline-flex h-5 min-w-5 items-center justify-center rounded border border-b-2 bg-card px-1 font-mono text-[11px] font-medium text-foreground",
        className,
      )}
    >
      {children}
    </kbd>
  );
}
