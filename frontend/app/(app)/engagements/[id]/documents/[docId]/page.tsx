"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import useSWR from "swr";
import { toast } from "sonner";
import {
  ArrowLeft,
  ArrowRight,
  Ban,
  CheckCheck,
  FileX2,
  Keyboard,
  Loader2,
  Lock,
  MoreHorizontal,
  Replace,
  Sparkles,
} from "lucide-react";

import { DocTypeSelect } from "@/components/app/doc-type-select";
import { Kbd, LoadError } from "@/components/app/common";
import { ConfirmDialog } from "@/components/engagement/confirm-dialog";
import { ResolveFlagDialog } from "@/components/engagement/flags-tab";
import { FieldRow, needsLook } from "@/components/review/field-row";
import { PageViewer, type ViewerControls } from "@/components/review/page-viewer";
import { Badge, badgeVariants } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Progress } from "@/components/ui/progress";
import { Skeleton } from "@/components/ui/skeleton";
import { ApiError, documents as docsApi, fields as fieldsApi } from "@/lib/api";
import {
  DOC_TYPE_LABELS,
  confidenceLevel,
  docTypeShort,
  fieldPageId,
  isVerified,
  normalizeBBox,
  pct,
  plural,
} from "@/lib/format";
import { toastError, useUsers } from "@/lib/hooks";
import type { DocType, DocumentDetail, DocumentOut, EngagementDetail, FieldAction, FieldOut, FlagOut } from "@/lib/types";
import { cn } from "@/lib/utils";

const LEGEND_KEY = "binder.review.shortcutLegend";

function isTypingTarget(t: EventTarget | null): boolean {
  if (!(t instanceof HTMLElement)) return false;
  return t.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(t.tagName) || !!t.closest("[role=dialog]");
}

export default function ReviewPage({
  params,
  searchParams,
}: {
  params: { id: string; docId: string };
  searchParams: { field?: string | string[] };
}) {
  // ?field=<id> (e.g. from a flag on the Flags tab) preselects that field.
  const requestedField = typeof searchParams.field === "string" ? searchParams.field : null;
  const router = useRouter();
  const engagementId = params.id;
  const docKey = `/api/documents/${params.docId}`;
  const { data: doc, error, mutate } = useSWR<DocumentDetail>(docKey, {
    // After a doc-type change the document goes back to `classified` and is re-extracted.
    refreshInterval: (d) => (d?.status === "classified" ? 2500 : 0),
  });
  const { data: engagement, mutate: mutateEngagement } = useSWR<EngagementDetail>(`/api/engagements/${engagementId}`);
  const flagsKey = `/api/engagements/${engagementId}/flags`;
  const { data: openFlags, mutate: mutateFlags } = useSWR<FlagOut[]>(flagsKey);
  const { data: siblings, mutate: mutateSiblings } = useSWR<DocumentOut[]>(`/api/engagements/${engagementId}/documents`);
  const { nameOf } = useUsers();

  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [verifyAllOpen, setVerifyAllOpen] = useState(false);
  const [pageIndex, setPageIndex] = useState(0);
  // Collapsed by default; the choice is remembered per browser.
  const [showLegend, setShowLegendState] = useState(false);
  useEffect(() => {
    try {
      setShowLegendState(window.localStorage.getItem(LEGEND_KEY) === "open");
    } catch {
      /* storage unavailable: keep the default */
    }
  }, []);
  const toggleLegend = useCallback(() => {
    setShowLegendState((s) => {
      try {
        window.localStorage.setItem(LEGEND_KEY, s ? "closed" : "open");
      } catch {
        /* ignore */
      }
      return !s;
    });
  }, []);
  const [resolving, setResolving] = useState<FlagOut | null>(null);
  const [rejectOpen, setRejectOpen] = useState(false);
  const [typeOpen, setTypeOpen] = useState(false);
  const rowRefs = useRef(new Map<string, HTMLDivElement>());
  const viewer = useRef<ViewerControls | null>(null);

  const fields = useMemo(() => doc?.fields ?? [], [doc]);
  const readOnly = engagement?.status === "complete" || doc?.status === "rejected";
  const selected = fields.find((f) => f.id === selectedId) ?? null;

  const flagsByField = useMemo(() => {
    const m = new Map<string, FlagOut[]>();
    for (const f of openFlags ?? []) {
      if (f.resolved_by) continue;
      for (const id of f.related_field_ids) m.set(id, [...(m.get(id) ?? []), f]);
    }
    return m;
  }, [openFlags]);

  // On load: the field named in ?field=, else the first unverified one.
  useEffect(() => {
    if (doc && selectedId === null && fields.length) {
      const wanted = requestedField ? fields.find((f) => f.id === requestedField) : undefined;
      setSelectedId((wanted ?? fields.find((f) => !isVerified(f)) ?? fields[0]).id);
    }
  }, [doc, fields, selectedId, requestedField]);

  // Follow the selected field to its source page.
  useEffect(() => {
    if (!selected || !doc) return;
    const i = doc.page_ids.indexOf(fieldPageId(selected));
    if (i >= 0) setPageIndex(i);
  }, [selected, doc]);

  useEffect(() => {
    if (selectedId) rowRefs.current.get(selectedId)?.scrollIntoView({ block: "nearest" });
  }, [selectedId]);

  const move = useCallback(
    (delta: number) => {
      if (!fields.length) return;
      const i = fields.findIndex((f) => f.id === selectedId);
      const next = Math.min(Math.max((i < 0 ? 0 : i) + delta, 0), fields.length - 1);
      setSelectedId(fields[next].id);
    },
    [fields, selectedId],
  );

  const nextWhere = useCallback(
    (pred: (f: FieldOut) => boolean, list: FieldOut[] = fields, from: string | null = selectedId) => {
      if (!list.length) return null;
      const start = list.findIndex((f) => f.id === from);
      for (let k = 1; k <= list.length; k++) {
        const f = list[(start + k + list.length) % list.length];
        if (pred(f)) return f;
      }
      return null;
    },
    [fields, selectedId],
  );

  const refreshAfterChange = useCallback(() => {
    void mutateFlags();
    void mutateEngagement();
    void mutateSiblings();
  }, [mutateFlags, mutateEngagement, mutateSiblings]);

  const act = useCallback(
    async (field: FieldOut, body: FieldAction, advance: boolean) => {
      setBusyId(field.id);
      try {
        const updated = await fieldsApi.act(field.id, body);
        const list = fields.map((f) => (f.id === updated.id ? updated : f));
        await mutate(
          (d) =>
            d && {
              ...d,
              fields: list,
              fields_verified: list.filter(isVerified).length,
            },
          { revalidate: true },
        );
        setEditingId(null);
        if (advance) {
          const next = nextWhere((f) => !isVerified(f), list, field.id);
          if (next) setSelectedId(next.id);
        }
        refreshAfterChange();
      } catch (err) {
        toastError(err);
      } finally {
        setBusyId(null);
      }
    },
    [fields, mutate, nextWhere, refreshAfterChange],
  );

  // Next document still needing review (in the documents list order).
  const nextDoc = useMemo(() => {
    if (!siblings || !doc) return null;
    const pending = siblings.filter((d) => d.status === "extracted" && d.id !== doc.id);
    return pending[0] ?? null;
  }, [siblings, doc]);

  // Same predicate as the "need a look" count, `f`, and the verify-all 409 fallback.
  const needsLookField = useCallback(
    (f: FieldOut) => needsLook(f, flagsByField.get(f.id)?.length ?? 0),
    [flagsByField],
  );

  const jumpToNeedsLook = useCallback(() => {
    const next = nextWhere(needsLookField);
    if (next) setSelectedId(next.id);
    else toast.success("Nothing on this document needs a closer look");
  }, [nextWhere, needsLookField]);

  // The server refuses verify-all (409) while any field still needs a look, so don't
  // ask the reviewer to confirm something that can't happen: take them to the field.
  const openVerifyAll = useCallback(() => {
    const pending = fields.filter(needsLookField).length;
    if (pending) {
      toast.info(
        `${plural(pending, "field")} ${pending === 1 ? "needs" : "need"} individual review before verify-all`,
      );
      jumpToNeedsLook();
      return;
    }
    setVerifyAllOpen(true);
  }, [fields, needsLookField, jumpToNeedsLook]);

  const verifyAll = useCallback(async () => {
    if (!doc) return;
    try {
      const updated = await docsApi.verifyAll(doc.id);
      await mutate(updated, { revalidate: false });
      toast.success("Document verified", {
        action: nextDoc ? { label: "Next document", onClick: () => router.push(`/engagements/${engagementId}/documents/${nextDoc.id}`) } : undefined,
      });
      refreshAfterChange();
    } catch (err) {
      toastError(err);
      if (err instanceof ApiError && err.status === 409) {
        // Jump to the first field the server named; fall back to our own guess.
        const named = err.fieldIds.map((id) => fields.find((f) => f.id === id)).find(Boolean);
        const target = named ?? nextWhere(needsLookField) ?? nextWhere((f) => !isVerified(f));
        if (target) setSelectedId(target.id);
      }
    }
  }, [doc, fields, mutate, nextWhere, needsLookField, refreshAfterChange, nextDoc, router, engagementId]);

  const unverifiedCount = fields.filter((f) => !isVerified(f)).length;
  const canVerifyAll = !!doc && !readOnly && fields.length > 0 && doc.status !== "verified" && unverifiedCount > 0;

  // Keyboard-first review.
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      if (isTypingTarget(e.target)) return;
      const f = selected;
      switch (e.key) {
        case "j":
        case "ArrowDown":
          e.preventDefault();
          move(1);
          break;
        case "k":
        case "ArrowUp":
          e.preventDefault();
          move(-1);
          break;
        case "n": {
          const next = nextWhere((x) => !isVerified(x));
          if (next) setSelectedId(next.id);
          else toast.success("Every field on this document is verified");
          break;
        }
        case "v":
          if (f && !readOnly && !isVerified(f) && confidenceLevel(f) !== "unreadable") void act(f, { action: "verify" }, true);
          else if (f && confidenceLevel(f) === "unreadable") toast.warning("Enter a value or confirm blank first (e).");
          break;
        case "u":
          if (f && !readOnly && isVerified(f)) void act(f, { action: "unverify" }, false);
          break;
        case "e":
        case "Enter":
          if (f && !readOnly) {
            e.preventDefault();
            setEditingId(f.id);
          }
          break;
        case "Escape":
          setEditingId(null);
          break;
        case "V":
          // Same confirmation as the button: never bulk-verify on a keystroke alone.
          if (!readOnly && canVerifyAll) openVerifyAll();
          break;
        case "f":
          jumpToNeedsLook();
          break;
        case "[":
          setPageIndex((i) => Math.max(i - 1, 0));
          break;
        case "]":
          setPageIndex((i) => Math.min(i + 1, (doc?.page_ids.length ?? 1) - 1));
          break;
        case "+":
        case "=":
          viewer.current?.zoomIn();
          break;
        case "-":
          viewer.current?.zoomOut();
          break;
        case "0":
          viewer.current?.fit();
          break;
        case "r":
          viewer.current?.rotate();
          break;
        case "?":
          toggleLegend();
          break;
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [selected, move, nextWhere, act, readOnly, doc, canVerifyAll, jumpToNeedsLook, toggleLegend, openVerifyAll]);

  if (error) {
    return (
      <div className="mx-auto max-w-6xl p-6 lg:p-8">
        <LoadError error={error} backHref={`/engagements/${engagementId}?tab=documents`} backLabel="Back to documents" />
      </div>
    );
  }

  const verifiedCount = fields.filter(isVerified).length;
  const progress = fields.length ? Math.round((verifiedCount / fields.length) * 100) : 0;
  const lowCount = fields.filter(needsLookField).length;
  const selectedBox = selected ? normalizeBBox(selected.bbox_norm) : null;
  const highlight = selected && doc && fieldPageId(selected) === doc.page_ids[pageIndex] ? selectedBox : null;
  const missing = doc?.missing_fields ?? [];

  return (
    <div className="flex h-screen flex-col">
      {/* Header */}
      <header className="flex shrink-0 flex-wrap items-center gap-x-4 gap-y-2 border-b bg-card px-4 py-2.5">
        <Button asChild variant="ghost" size="icon-sm" aria-label="Back to documents">
          <Link href={`/engagements/${engagementId}?tab=documents`}>
            <ArrowLeft aria-hidden />
          </Link>
        </Button>
        <div className="min-w-0">
          <p className="truncate text-xs text-muted-foreground">
            {engagement ? `${engagement.client_display_name} · ${engagement.tax_year}` : " "}
          </p>
          <h1 className="flex items-center gap-2 truncate text-base font-semibold">
            {doc ? (
              <>
                {docTypeShort(doc.doc_type)}
                <span className="truncate font-normal text-muted-foreground">
                  {doc.payer_name ?? "Payer not printed"}
                </span>
              </>
            ) : (
              <Skeleton className="h-5 w-48" />
            )}
          </h1>
        </div>
        {doc && <DocStatusBadge doc={doc} />}
        {doc && fields.length > 0 && (
          <div className="flex items-center gap-2" aria-label={`${verifiedCount} of ${fields.length} fields verified`}>
            <Progress value={progress} className="h-1.5 w-28" indicatorClassName="bg-verified" />
            <span className="tabular text-xs text-muted-foreground">
              {verifiedCount}/{fields.length} verified
            </span>
          </div>
        )}
        <div className="ml-auto flex items-center gap-2">
          {canVerifyAll && (
            <Button variant="outline" size="sm" onClick={openVerifyAll}>
              <CheckCheck aria-hidden />
              Verify all
            </Button>
          )}
          {nextDoc && (
            <Button asChild variant="outline" size="sm">
              <Link href={`/engagements/${engagementId}/documents/${nextDoc.id}`}>
                Next document <ArrowRight aria-hidden />
              </Link>
            </Button>
          )}
          {doc && !readOnly && (
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button variant="outline" size="icon-sm" aria-label="More document actions">
                  <MoreHorizontal aria-hidden />
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end" className="w-52">
                <DropdownMenuItem onSelect={() => setTypeOpen(true)}>
                  <Replace aria-hidden /> Change doc type…
                </DropdownMenuItem>
                <DropdownMenuSeparator />
                <DropdownMenuItem onSelect={() => setRejectOpen(true)} className="text-danger focus:text-danger">
                  <Ban aria-hidden /> Reject document…
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
          )}
          <Button
            variant={showLegend ? "secondary" : "ghost"}
            size="icon-sm"
            aria-label="Keyboard shortcuts"
            aria-pressed={showLegend}
            onClick={toggleLegend}
          >
            <Keyboard aria-hidden />
          </Button>
        </div>
      </header>

      {engagement?.status === "complete" && (
        <Banner tone="verified" icon={Lock}>
          This engagement is complete, so review is read-only. An admin can reopen it from the engagement page.
        </Banner>
      )}
      {doc?.status === "rejected" && (
        <Banner tone="muted" icon={FileX2}>
          This document was rejected and is excluded from the binder and workpaper.
        </Banner>
      )}

      {/* Split view */}
      <div className="flex min-h-0 flex-1">
        <section className="min-w-0 flex-[1.15] border-r" aria-label="Page image">
          {doc ? (
            doc.page_ids.length ? (
              <PageViewer
                pageIds={doc.page_ids}
                pageIndex={Math.min(pageIndex, doc.page_ids.length - 1)}
                onPageIndex={setPageIndex}
                highlight={highlight}
                locationUnavailable={!!selected && !selectedBox}
                controlsRef={viewer}
              />
            ) : (
              <p className="p-6 text-sm text-muted-foreground">This document has no pages.</p>
            )
          ) : (
            <Skeleton className="m-4 h-[calc(100%-2rem)]" />
          )}
        </section>

        <section className="flex w-[26rem] min-w-[22rem] max-w-[44%] xl:w-[30rem] flex-col bg-card" aria-label="Extracted fields">
          <div className="flex shrink-0 items-center gap-2 border-b px-4 py-2 text-xs text-muted-foreground">
            <Sparkles className="h-3.5 w-3.5 text-draft" aria-hidden />
            <span className="flex-1">
              Values are <span className="font-medium text-draft">AI drafts</span> until a person verifies them.
            </span>
            {lowCount > 0 && (
              <button
                type="button"
                onClick={jumpToNeedsLook}
                title="Jump to the next field that needs a look (f)"
                className={cn(badgeVariants({ variant: "warn" }), "cursor-pointer hover:bg-warn/15")}
              >
                {plural(lowCount, "needs a look", "need a look")}
              </button>
            )}
          </div>

          <div
            className="min-h-0 flex-1 overflow-y-auto"
            role="listbox"
            tabIndex={0}
            aria-label="Fields"
            aria-activedescendant={selectedId && fields.some((f) => f.id === selectedId) ? selectedId : undefined}
          >
            {!doc ? (
              <div className="space-y-3 p-4">
                {Array.from({ length: 6 }).map((_, i) => (
                  <Skeleton key={i} className="h-20 w-full" />
                ))}
              </div>
            ) : doc.status === "classified" ? (
              <div className="flex flex-col items-center gap-2 p-10 text-center text-sm text-muted-foreground">
                <Loader2 className="h-5 w-5 animate-spin" aria-hidden />
                Extracting fields for {docTypeShort(doc.doc_type)}…
              </div>
            ) : fields.length === 0 && missing.length === 0 ? (
              <div className="p-8 text-center text-sm text-muted-foreground">
                <p className="font-medium text-foreground">No fields to extract</p>
                <p className="mt-1">
                  {DOC_TYPE_LABELS[doc.doc_type]} documents are bound into the binder as pages only. If this is
                  actually a form with boxes, change its doc type.
                </p>
              </div>
            ) : (
              <div className="divide-y">
                {fields.map((f) => (
                  <FieldRow
                    key={f.id}
                    ref={(el) => {
                      if (el) rowRefs.current.set(f.id, el);
                      else rowRefs.current.delete(f.id);
                    }}
                    field={f}
                    selected={f.id === selectedId}
                    editing={f.id === editingId}
                    busy={busyId === f.id}
                    readOnly={readOnly}
                    flags={flagsByField.get(f.id) ?? []}
                    verifierName={nameOf(f.verified_by)}
                    onSelect={() => setSelectedId(f.id)}
                    onVerify={() => act(f, { action: "verify" }, true)}
                    onUnverify={() => act(f, { action: "unverify" }, false)}
                    onStartEdit={() => {
                      setSelectedId(f.id);
                      setEditingId(f.id);
                    }}
                    onCancelEdit={() => setEditingId(null)}
                    onSave={(value) => act(f, { action: "correct", corrected_value: value.trim() }, true)}
                    onResolveFlag={setResolving}
                  />
                ))}
                {missing.length > 0 && (
                  <div className="bg-muted/30 px-4 py-3">
                    <p className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                      Blank on form
                    </p>
                    <ul className="space-y-1.5">
                      {missing.map((m) => (
                        <li key={m.key} className="flex items-baseline gap-2 text-sm text-muted-foreground">
                          {m.box && (
                            <span className="tabular rounded bg-muted px-1.5 py-0.5 text-[11px] font-semibold">Box {m.box}</span>
                          )}
                          <span className="flex-1">{m.label}</span>
                          {m.required ? (
                            <Badge variant="warn" title="Required box is blank on the form: confirm against the page">
                              Required · blank
                            </Badge>
                          ) : (
                            <span className="text-xs italic">Blank</span>
                          )}
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
              </div>
            )}
          </div>

          {showLegend ? (
            <ShortcutLegend />
          ) : (
            <p className="shrink-0 border-t bg-muted/40 px-4 py-1.5 text-xs text-muted-foreground">
              Press <Kbd>?</Kbd> for shortcuts
            </p>
          )}
        </section>
      </div>

      <ResolveFlagDialog
        flag={resolving}
        onClose={() => setResolving(null)}
        onResolved={() => {
          void mutateFlags();
          void mutateEngagement();
        }}
      />
      {doc && (
        <>
          <ConfirmDialog
            open={verifyAllOpen}
            onOpenChange={setVerifyAllOpen}
            title="Verify all remaining fields?"
            confirmLabel={`Verify ${plural(unverifiedCount, "field")}`}
            description={
              <>
                <p>
                  Mark {plural(unverifiedCount, "field")} you haven&apos;t individually reviewed as verified by you?
                </p>
                <p>Your name goes on each one in the audit trail, the same as verifying them one by one.</p>
              </>
            }
            onConfirm={verifyAll}
          />
          <ConfirmDialog
            open={rejectOpen}
            onOpenChange={setRejectOpen}
            title="Reject this document?"
            destructive
            confirmLabel="Reject document"
            description={
              <p>
                It will be excluded from the binder, the workpaper and the FINAL check. Use this for duplicates, junk
                pages or documents that don&apos;t belong to this engagement.
              </p>
            }
            onConfirm={async () => {
              try {
                const updated = await docsApi.reject(doc.id);
                await mutate(updated, { revalidate: false });
                toast.success("Document rejected");
                refreshAfterChange();
              } catch (err) {
                toastError(err);
                throw err;
              }
            }}
          />
          <ChangeTypeDialog
            open={typeOpen}
            onOpenChange={setTypeOpen}
            doc={doc}
            onChanged={(updated) => {
              void mutate(updated, { revalidate: false });
              setSelectedId(null);
              refreshAfterChange();
            }}
          />
        </>
      )}
    </div>
  );
}

function DocStatusBadge({ doc }: { doc: DocumentDetail }) {
  switch (doc.status) {
    case "verified":
      return <Badge variant="verified">Verified</Badge>;
    case "rejected":
      return <Badge variant="outline">Rejected</Badge>;
    case "classified":
      return <Badge variant="muted">Extracting…</Badge>;
    default:
      return (
        <Badge variant="draft" title={`Classification confidence ${pct(doc.confidence)}`}>
          AI draft
        </Badge>
      );
  }
}

function Banner({ tone, icon: Icon, children }: { tone: "verified" | "muted"; icon: typeof Lock; children: React.ReactNode }) {
  return (
    <div
      className={cn(
        "flex shrink-0 items-center gap-2 border-b px-4 py-2 text-sm",
        tone === "verified" ? "bg-verified-muted text-verified" : "bg-muted text-muted-foreground",
      )}
    >
      <Icon className="h-4 w-4 shrink-0" aria-hidden />
      {children}
    </div>
  );
}

function ShortcutLegend() {
  const items: [string[], string][] = [
    [["j", "k"], "next / prev field"],
    [["n"], "next unverified"],
    [["f"], "next needing a look"],
    [["v"], "verify"],
    [["e"], "correct"],
    [["u"], "unverify"],
    [["Enter"], "save & verify"],
    [["Esc"], "cancel"],
    [["⇧V"], "verify all"],
    [["[", "]"], "page"],
    [["+", "-", "0"], "zoom / fit"],
    [["r"], "rotate"],
  ];
  return (
    <div className="shrink-0 border-t bg-muted/40 px-4 py-2.5" aria-label="Keyboard shortcuts">
      <ul className="grid grid-cols-2 gap-x-4 gap-y-1 text-xs text-muted-foreground xl:grid-cols-3">
        {items.map(([keys, label]) => (
          <li key={label} className="flex items-center gap-1.5">
            <span className="flex gap-0.5">
              {keys.map((k) => (
                <Kbd key={k}>{k}</Kbd>
              ))}
            </span>
            {label}
          </li>
        ))}
      </ul>
    </div>
  );
}

function ChangeTypeDialog({
  open,
  onOpenChange,
  doc,
  onChanged,
}: {
  open: boolean;
  onOpenChange: (o: boolean) => void;
  doc: DocumentDetail;
  onChanged: (d: DocumentDetail) => void;
}) {
  const [type, setType] = useState<DocType | "">(doc.doc_type);
  const [payer, setPayer] = useState(doc.payer_name ?? "");
  const [pending, setPending] = useState(false);

  useEffect(() => {
    if (open) {
      setType(doc.doc_type);
      setPayer(doc.payer_name ?? "");
    }
  }, [open, doc]);

  const typeChanged = type !== doc.doc_type;

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!type) return;
    setPending(true);
    try {
      const payerValue = payer.trim() || null;
      const updated = typeChanged
        ? await docsApi.changeType(doc.id, type, payerValue)
        : await docsApi.setPayer(doc.id, payerValue);
      toast.success(typeChanged ? "Doc type changed. Re-extracting fields." : "Payer updated");
      onChanged(updated);
      onOpenChange(false);
    } catch (err) {
      toastError(err);
    } finally {
      setPending(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-md">
        <form onSubmit={submit} className="space-y-4">
          <DialogHeader>
            <DialogTitle>Change doc type</DialogTitle>
            <DialogDescription>
              Pick the correct form type. When the type changes, this document&apos;s fields (and any verifications)
              are discarded and extracted again for the new type.
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-1.5">
            <Label htmlFor="doc-type">Doc type</Label>
            <DocTypeSelect id="doc-type" value={type} onChange={setType} />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="doc-payer">Payer name</Label>
            <Input
              id="doc-payer"
              maxLength={200}
              placeholder="As printed on the form"
              value={payer}
              onChange={(e) => setPayer(e.target.value)}
            />
          </div>
          {typeChanged && doc.fields_verified > 0 && (
            <p className="rounded-md border border-warn/30 bg-warn-muted px-3 py-2 text-sm text-warn">
              {plural(doc.fields_verified, "verified field")} will be discarded.
            </p>
          )}
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="submit" disabled={pending || !type}>
              {pending && <Loader2 className="animate-spin" aria-hidden />}
              {typeChanged ? "Change type and re-extract" : "Save"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
