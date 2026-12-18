"use client";

import { SWRConfig } from "swr";

import { Toaster } from "@/components/ui/sonner";
import { TooltipProvider } from "@/components/ui/tooltip";
import { ApiError, fetcher } from "@/lib/api";

export function Providers({ children }: { children: React.ReactNode }) {
  return (
    <SWRConfig
      value={{
        fetcher,
        // 4xx are answers, not blips: don't hammer the API retrying them.
        shouldRetryOnError: (err: unknown) => !(err instanceof ApiError && err.status < 500),
        errorRetryCount: 3,
      }}
    >
      <TooltipProvider delayDuration={300}>
        {children}
        <Toaster />
      </TooltipProvider>
    </SWRConfig>
  );
}
