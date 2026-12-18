"use client";

import { forwardRef, useEffect, useRef, useState } from "react";
import { AlertTriangle, Bot, Check, CircleSlash, Loader2, Pencil, Undo2, UserCheck } from "lucide-react";

import { Kbd } from "@/components/app/common";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import {
  confidenceLevel,
  displayValue,
  formatDateTime,
  isConfirmedBlank,
  isCorrected,
  isNumericKind,
  isVerified,
  pct,
} from "@/lib/format";
import type { FieldOut, FlagOut } from "@/lib/types";
import { cn } from "@/lib/utils";

/**
 * A field "needs a look" when it's unverified and low-confidence, unreadable or
 * has an open flag. Same predicate the review page uses for `f`, the
 * "need a look" count and the verify-all 409 fallback.
 */
export function needsLook(field: FieldOut, flagCount: number): boolean {
  return !isVerified(field) && (confidenceLevel(field) !== "ok" || flagCount > 0);
}

export function ConfidenceBadge({ field, flagged = false }: { field: FieldOut; flagged?: boolean }) {
  const level = confidenceLevel(field);
  if (level === "unreadable")
    return (
      <Badge variant="danger" title="The AI couldn't read this box">
        <CircleSlash aria-hidden /> Unreadable
      </Badge>
    );
  if (flagged)
    // A failed deterministic check caps confidence at 50%; showing that number
    // would read as the AI's own confidence, so name the real reason instead.
    return (
      <Tooltip>
        <TooltipTrigger asChild>
          <Badge variant="warn">
            <AlertTriangle aria-hidden /> Check failed
            <span className="sr-only"> (confidence capped at {pct(field.confidence)})</span>
          </Badge>
        </TooltipTrigger>
        <TooltipContent>
          A validation check failed on this field, so its confidence is capped at{" "}
          <span className="tabular">{pct(field.confidence)}</span>.
        </TooltipContent>
      </Tooltip>
    );
  return (
    <Badge
      variant={level === "low" ? "warn" : "muted"}
      className="tabular"
      title={level === "low" ? "Low AI confidence: check this one against the page" : "AI confidence"}
    >
      {level === "low" && <AlertTriangle aria-hidden />}
      {pct(field.confidence)}
    </Badge>
  );
}

export interface FieldRowProps {
  field: FieldOut;
  selected: boolean;
  editing: boolean;
  busy: boolean;
  readOnly: boolean;
  flags: FlagOut[];
  verifierName: string;
  onSelect: () => void;
  onVerify: () => void;
  onUnverify: () => void;
  onStartEdit: () => void;
  onCancelEdit: () => void;
  onSave: (value: string) => void;
  onResolveFlag: (f: FlagOut) => void;
}

export const FieldRow = forwardRef<HTMLDivElement, FieldRowProps>(function FieldRow(
  {
    field,
    selected,
    editing,
    busy,
    readOnly,
    flags,
    verifierName,
    onSelect,
    onVerify,
    onUnverify,
    onStartEdit,
    onCancelEdit,
    onSave,
    onResolveFlag,
  },
  ref,
) {
  const verified = isVerified(field);
  const level = confidenceLevel(field);
  const corrected = isCorrected(field);
  const numeric = isNumericKind(field.kind);
  const flagged = flags.length > 0;
  const attention = needsLook(field, flags.length);
  // Provenance is only spelled out where it adds information; plain AI drafts
  // are already marked by the neutral left border and the panel header.
  const showProvenance = selected || verified || corrected;
  const [draft, setDraft] = useState("");
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (editing) {
      setDraft(field.corrected_value ?? field.value_normalized ?? field.value_raw ?? "");
      requestAnimationFrame(() => {
        inputRef.current?.focus();
        inputRef.current?.select();
      });
    }
  }, [editing, field]);

  const shown = displayValue(field.effective_value, field.kind);

  return (
    <div
      ref={ref}
      role="option"
      aria-selected={selected}
      tabIndex={-1}
      onClick={onSelect}
      id={field.id}
      data-field-id={field.id}
      className={cn(
        "relative cursor-default border-l-4 px-4 py-1.5 outline-none transition-colors",
        verified
          ? "border-l-verified"
          : level === "unreadable"
            ? "border-l-danger"
            : attention
              ? "border-l-warn"
              : "border-l-draft/40",
        selected ? "bg-primary/[0.06] ring-1 ring-inset ring-primary/40" : "hover:bg-muted/40",
      )}
    >
      <div className="flex items-center gap-2">
        <div className="min-w-0 flex-1">
          <div className="flex items-baseline gap-2">
            {field.box && (
              <span className="tabular shrink-0 rounded bg-muted px-1.5 py-0.5 text-[11px] font-semibold text-muted-foreground">
                Box {field.box}
              </span>
            )}
            <span className="truncate text-[13px] font-medium text-muted-foreground" title={field.label}>
              {field.label}
            </span>
          </div>
        </div>
        {!verified && <ConfidenceBadge field={field} flagged={flagged} />}
      </div>

      {/* Value */}
      {editing ? (
        <form
          className="mt-1.5 flex items-center gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            onSave(draft);
          }}
        >
          <Input
            ref={inputRef}
            value={draft}
            aria-label={`Correct value for ${field.label}`}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Escape") {
                e.preventDefault();
                e.stopPropagation();
                onCancelEdit();
              }
            }}
            className={cn("h-9 text-base", numeric && "tabular text-right")}
            maxLength={1000}
          />
          <Button type="submit" size="sm" disabled={busy}>
            {busy ? <Loader2 className="animate-spin" aria-hidden /> : <Check aria-hidden />} Save &amp; verify
          </Button>
          <Button type="button" size="sm" variant="ghost" onClick={onCancelEdit}>
            Cancel
          </Button>
        </form>
      ) : (
        <div className="mt-0.5 flex flex-wrap items-baseline gap-x-3 gap-y-0.5">
          {level === "unreadable" ? (
            <span className="text-sm font-medium text-danger">Couldn&apos;t read this box: enter it or confirm blank</span>
          ) : isConfirmedBlank(field) ? (
            <span className="text-sm italic text-muted-foreground">Confirmed blank</span>
          ) : (
            <span className={cn("text-base font-semibold leading-tight", numeric && "tabular", !verified && "text-foreground/90")}>
              {shown}
            </span>
          )}
          {corrected && field.value_raw !== "" && (
            <span className="text-xs text-muted-foreground">
              AI read <s className="tabular">{field.value_raw}</s>
            </span>
          )}
          {corrected && field.value_raw === "" && <span className="text-xs text-muted-foreground">AI couldn&apos;t read it</span>}
        </div>
      )}

      {/* Provenance: AI draft vs human-verified */}
      {showProvenance && (
        <div className="mt-1 flex items-center gap-1.5 text-xs">
          {verified ? (
            <span className="flex items-center gap-1 font-medium text-verified">
              <UserCheck className="h-3.5 w-3.5" aria-hidden />
              {corrected ? "Corrected" : "Verified"} by {verifierName}
              <span className="font-normal text-muted-foreground">· {formatDateTime(field.verified_at)}</span>
            </span>
          ) : corrected ? (
            <span className="flex items-center gap-1 text-draft">
              <Pencil className="h-3.5 w-3.5" aria-hidden /> Corrected, not verified
            </span>
          ) : (
            <span className="flex items-center gap-1 text-draft">
              <Bot className="h-3.5 w-3.5" aria-hidden /> AI draft · not verified
            </span>
          )}
        </div>
      )}

      {/* Related open flags */}
      {flags.length > 0 && (
        <ul className="mt-1.5 space-y-1">
          {flags.map((f) => (
            <li
              key={f.id}
              className={cn(
                "flex items-start gap-2 rounded-md border px-2 py-1.5 text-xs",
                f.severity === "error" ? "border-danger/30 bg-danger-muted text-danger" : f.severity === "warn" ? "border-warn/30 bg-warn-muted text-warn" : "border-info/30 bg-info-muted text-info",
              )}
            >
              <AlertTriangle className="mt-px h-3.5 w-3.5 shrink-0" aria-hidden />
              <span className="flex-1">{f.message}</span>
              {!readOnly && (
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  className="-my-0.5 h-6 shrink-0 px-2 text-xs text-foreground"
                  onClick={(e) => {
                    e.stopPropagation();
                    onResolveFlag(f);
                  }}
                >
                  Resolve
                </Button>
              )}
            </li>
          ))}
        </ul>
      )}

      {/* Actions: only on the selected row, so unselected rows add no tab stops. */}
      {!readOnly && !editing && selected && (
        <div className="mt-2 flex items-center gap-1.5">
          {verified ? (
            <Button size="sm" variant="outline" disabled={busy} onClick={(e) => { e.stopPropagation(); onUnverify(); }}>
              <Undo2 aria-hidden /> Unverify <Kbd className="ml-1">u</Kbd>
            </Button>
          ) : (
            <Button
              size="sm"
              variant="verify"
              disabled={busy || level === "unreadable"}
              title={level === "unreadable" ? "Enter a value (or save it empty to confirm blank) first" : undefined}
              onClick={(e) => { e.stopPropagation(); onVerify(); }}
            >
              {busy ? <Loader2 className="animate-spin" aria-hidden /> : <Check aria-hidden />} Verify
              <Kbd className="ml-1 border-white/40 bg-white/10 text-white">v</Kbd>
            </Button>
          )}
          <Button size="sm" variant="outline" disabled={busy} onClick={(e) => { e.stopPropagation(); onStartEdit(); }}>
            <Pencil aria-hidden /> {level === "unreadable" ? "Enter value" : "Correct"} <Kbd className="ml-1">e</Kbd>
          </Button>
          {level === "unreadable" && (
            <Button size="sm" variant="ghost" disabled={busy} onClick={(e) => { e.stopPropagation(); onSave(""); }}>
              Confirm blank
            </Button>
          )}
        </div>
      )}
    </div>
  );
});
