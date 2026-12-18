import { BookOpenCheck } from "lucide-react";

import { cn } from "@/lib/utils";

export function Brand({ className, compact }: { className?: string; compact?: boolean }) {
  return (
    <div className={cn("flex items-center gap-2", className)}>
      <div className="flex h-7 w-7 items-center justify-center rounded-md bg-primary text-primary-foreground">
        <BookOpenCheck className="h-4 w-4" aria-hidden />
      </div>
      {!compact && <span className="text-sm font-semibold tracking-tight">Binder Machine</span>}
    </div>
  );
}
