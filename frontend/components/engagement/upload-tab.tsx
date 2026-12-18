"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import useSWR from "swr";
import { toast } from "sonner";
import { FileUp, KeyRound, Loader2, RefreshCw, Trash2, UploadCloud } from "lucide-react";

import { EmptyState } from "@/components/app/common";
import { FormError } from "@/components/app/auth-form";
import { ConfirmDialog } from "@/components/engagement/confirm-dialog";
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
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { ApiError, uploads } from "@/lib/api";
import { UPLOAD_STATUS, formatAbsolute, plural, relativeTime } from "@/lib/format";
import { toastError } from "@/lib/hooks";
import type { UploadOut } from "@/lib/types";
import { cn } from "@/lib/utils";

const ACCEPT = ".pdf,.png,.jpg,.jpeg,.heic,.heif,.tif,.tiff";
const ACCEPT_RE = /\.(pdf|png|jpe?g|heic|heif|tiff?)$/i;
const ACTIVE = new Set(["received", "processing"]);

function mimeLabel(mime: string): string {
  if (mime.includes("pdf")) return "PDF";
  if (mime.includes("png")) return "PNG";
  if (mime.includes("jpeg") || mime.includes("jpg")) return "JPEG";
  if (mime.includes("heic") || mime.includes("heif")) return "HEIC";
  if (mime.includes("tif")) return "TIFF";
  return mime;
}

export function UploadTab({ engagement, readOnly, isAdmin, refreshEngagement }: WorkspaceProps) {
  const key = `/api/engagements/${engagement.id}/uploads`;
  const { data, error, isLoading, mutate } = useSWR<UploadOut[]>(key, {
    refreshInterval: (d) => (d?.some((u) => ACTIVE.has(u.status)) ? 2500 : 0),
  });
  const [sending, setSending] = useState<number>(0);
  const [dragging, setDragging] = useState(false);
  const [unlockFor, setUnlockFor] = useState<UploadOut | null>(null);
  const [deleteFor, setDeleteFor] = useState<UploadOut | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  // Keep header counts in step with status transitions seen by polling.
  const sig = (data ?? []).map((u) => u.status).join(",");
  const lastSig = useRef(sig);
  useEffect(() => {
    if (lastSig.current !== sig) {
      lastSig.current = sig;
      refreshEngagement();
    }
  }, [sig, refreshEngagement]);

  const send = useCallback(
    async (files: File[]) => {
      const ok = files.filter((f) => ACCEPT_RE.test(f.name));
      const skipped = files.length - ok.length;
      if (skipped) toast.warning(`${plural(skipped, "file")} skipped: only PDF, PNG, JPEG, HEIC and TIFF are accepted.`);
      if (!ok.length) return;
      setSending(ok.length);
      try {
        const created = await uploads.create(engagement.id, ok);
        toast.success(`${plural(created.length, "file")} uploaded. Processing has started.`);
        await mutate();
        refreshEngagement();
      } catch (err) {
        toastError(err, "Upload failed");
      } finally {
        setSending(0);
      }
    },
    [engagement.id, mutate, refreshEngagement],
  );

  async function retry(u: UploadOut) {
    try {
      await uploads.retry(u.id);
      toast.success("Retrying");
      await mutate();
      refreshEngagement();
    } catch (err) {
      toastError(err);
    }
  }

  const processing = (data ?? []).filter((u) => ACTIVE.has(u.status)).length;

  return (
    <div className="space-y-5">
      {!readOnly && (
        <div
          onDragOver={(e) => {
            e.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDragging(false);
            void send(Array.from(e.dataTransfer.files));
          }}
          className={cn(
            "flex flex-col items-center justify-center rounded-lg border-2 border-dashed bg-card px-6 py-10 text-center transition-colors",
            dragging ? "border-primary bg-primary/5" : "border-input",
          )}
        >
          {sending ? (
            <>
              <Loader2 className="mb-3 h-8 w-8 animate-spin text-primary" aria-hidden />
              <p className="text-sm font-medium">Uploading {plural(sending, "file")}…</p>
            </>
          ) : (
            <>
              <UploadCloud className="mb-3 h-8 w-8 text-muted-foreground" aria-hidden />
              <p className="text-sm font-medium">Drop the client&apos;s documents here</p>
              <p className="mt-1 text-xs text-muted-foreground">
                PDF, PNG, JPEG, HEIC or TIFF · multi-page PDFs are split into pages automatically
              </p>
              <Button variant="outline" size="sm" className="mt-4" onClick={() => inputRef.current?.click()}>
                <FileUp aria-hidden /> Choose files
              </Button>
              <input
                ref={inputRef}
                type="file"
                multiple
                accept={ACCEPT}
                className="sr-only"
                tabIndex={-1}
                aria-hidden
                onChange={(e) => {
                  void send(Array.from(e.target.files ?? []));
                  e.target.value = "";
                }}
              />
            </>
          )}
        </div>
      )}

      {processing > 0 && (
        <p className="flex items-center gap-2 text-sm text-muted-foreground" role="status">
          <Loader2 className="h-4 w-4 animate-spin" aria-hidden />
          {plural(processing, "upload")} processing: splitting, classifying and extracting. This page updates live.
        </p>
      )}

      {error ? (
        <p className="text-sm text-danger">{error instanceof ApiError ? error.detail : "Couldn't load uploads."}</p>
      ) : isLoading ? (
        <div className="space-y-2">
          <Skeleton className="h-11 w-full" />
          <Skeleton className="h-11 w-full" />
        </div>
      ) : !data?.length ? (
        readOnly ? (
          <EmptyState icon={UploadCloud} title="No uploads">
            This engagement was completed without uploads.
          </EmptyState>
        ) : null
      ) : (
        <div className="rounded-lg border bg-card">
          <Table>
            <TableHeader>
              <TableRow className="hover:bg-transparent">
                <TableHead>File</TableHead>
                <TableHead className="w-20">Type</TableHead>
                <TableHead className="w-20 text-right">Pages</TableHead>
                <TableHead className="w-36">Uploaded</TableHead>
                <TableHead className="w-40">Status</TableHead>
                <TableHead className="w-48 text-right">
                  <span className="sr-only">Actions</span>
                </TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {data.map((u) => {
                const s = UPLOAD_STATUS[u.status];
                return (
                  <TableRow key={u.id}>
                    <TableCell className="max-w-0 truncate font-medium" title={u.original_filename}>
                      {u.original_filename}
                    </TableCell>
                    <TableCell className="text-muted-foreground">{mimeLabel(u.mime)}</TableCell>
                    <TableCell className="tabular text-right">{u.page_count ?? "—"}</TableCell>
                    <TableCell className="text-muted-foreground">
                      <Tooltip>
                        <TooltipTrigger asChild>
                          <time dateTime={u.created_at} className="cursor-default">
                            {relativeTime(u.created_at)}
                          </time>
                        </TooltipTrigger>
                        <TooltipContent>{formatAbsolute(u.created_at)}</TooltipContent>
                      </Tooltip>
                    </TableCell>
                    <TableCell>
                      <Badge variant={s.variant}>
                        {ACTIVE.has(u.status) && <Loader2 className="animate-spin" aria-hidden />}
                        {s.label}
                      </Badge>
                    </TableCell>
                    <TableCell className="text-right">
                      <div className="flex justify-end gap-1">
                        {!readOnly && u.status === "needs_password" && (
                          <Button size="sm" variant="outline" onClick={() => setUnlockFor(u)}>
                            <KeyRound aria-hidden /> Unlock
                          </Button>
                        )}
                        {!readOnly && u.status === "failed" && (
                          <Button size="sm" variant="outline" onClick={() => retry(u)}>
                            <RefreshCw aria-hidden /> Retry
                          </Button>
                        )}
                        {!readOnly && isAdmin && (
                          <Tooltip>
                            <TooltipTrigger asChild>
                              <Button
                                size="icon-sm"
                                variant="ghost"
                                aria-label={`Delete ${u.original_filename}`}
                                onClick={() => setDeleteFor(u)}
                              >
                                <Trash2 aria-hidden />
                              </Button>
                            </TooltipTrigger>
                            <TooltipContent>Delete upload (wrong client)</TooltipContent>
                          </Tooltip>
                        )}
                      </div>
                    </TableCell>
                  </TableRow>
                );
              })}
            </TableBody>
          </Table>
        </div>
      )}

      <UnlockDialog
        upload={unlockFor}
        onClose={() => setUnlockFor(null)}
        onUnlocked={() => {
          void mutate();
          refreshEngagement();
        }}
      />
      <ConfirmDialog
        open={deleteFor !== null}
        onOpenChange={(o) => !o && setDeleteFor(null)}
        title="Delete this upload?"
        destructive
        confirmLabel="Delete upload and its data"
        description={
          <>
            <p>
              <span className="font-medium text-foreground">{deleteFor?.original_filename}</span> and everything
              derived from it will be permanently deleted: its pages, documents, extracted fields (including any
              verifications and corrections) and flags.
            </p>
            <p>Use this for files uploaded to the wrong client. This can&apos;t be undone.</p>
          </>
        }
        onConfirm={async () => {
          if (!deleteFor) return;
          try {
            await uploads.remove(deleteFor.id);
            toast.success("Upload deleted");
            await mutate();
            refreshEngagement();
          } catch (err) {
            toastError(err);
            throw err;
          }
        }}
      />
    </div>
  );
}

function UnlockDialog({
  upload,
  onClose,
  onUnlocked,
}: {
  upload: UploadOut | null;
  onClose: () => void;
  onUnlocked: () => void;
}) {
  const [password, setPassword] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setPassword("");
    setError(null);
  }, [upload]);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!upload || !password) return;
    setPending(true);
    setError(null);
    try {
      await uploads.unlock(upload.id, password);
      setPassword("");
      toast.success("Unlocked. Processing has started.");
      onUnlocked();
      onClose();
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Couldn't unlock the file.");
    } finally {
      setPending(false);
    }
  }

  return (
    <Dialog open={upload !== null} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="sm:max-w-md">
        <form onSubmit={submit} className="space-y-4">
          <DialogHeader>
            <DialogTitle>Unlock PDF</DialogTitle>
            <DialogDescription>
              <span className="font-medium text-foreground">{upload?.original_filename}</span> is password-protected.
              The password is used once to decrypt the file and is never stored.
            </DialogDescription>
          </DialogHeader>
          <FormError message={error} />
          <div className="space-y-1.5">
            <Label htmlFor="pdf-password">PDF password</Label>
            <Input
              id="pdf-password"
              type="password"
              autoComplete="off"
              autoFocus
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </div>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose}>
              Cancel
            </Button>
            <Button type="submit" disabled={pending || !password}>
              {pending && <Loader2 className="animate-spin" aria-hidden />}
              Unlock
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
