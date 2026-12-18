"use client";

import { useEffect, useState } from "react";
import { Loader2 } from "lucide-react";

import { FormError } from "@/components/app/auth-form";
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
import { ApiError, clients } from "@/lib/api";
import type { ClientOut } from "@/lib/types";

/** Create (no `client`) or edit a client. */
export function ClientDialog({
  open,
  onOpenChange,
  client,
  onSaved,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  client?: ClientOut;
  onSaved: (c: ClientOut) => void;
}) {
  const [name, setName] = useState("");
  const [ref, setRef] = useState("");
  const [ssn, setSsn] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (open) {
      setName(client?.display_name ?? "");
      setRef(client?.external_ref ?? "");
      setSsn(client?.ssn_last4 ?? "");
      setError(null);
    }
  }, [open, client]);

  const ssnInvalid = ssn !== "" && !/^\d{4}$/.test(ssn);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!name.trim()) return setError("Display name is required.");
    if (ssnInvalid) return setError("SSN last 4 must be exactly 4 digits.");
    setPending(true);
    setError(null);
    const body = { display_name: name.trim(), external_ref: ref.trim() || null, ssn_last4: ssn || null };
    try {
      const saved = client ? await clients.update(client.id, body) : await clients.create(body);
      onSaved(saved);
      onOpenChange(false);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Couldn't save the client.");
    } finally {
      setPending(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-md">
        <form onSubmit={submit} className="space-y-4" noValidate>
          <DialogHeader>
            <DialogTitle>{client ? "Edit client" : "New client"}</DialogTitle>
            <DialogDescription>
              Keep identifying detail minimal: only the last 4 of the SSN is stored.
            </DialogDescription>
          </DialogHeader>
          <FormError message={error} />
          <div className="space-y-1.5">
            <Label htmlFor="c-name">Display name</Label>
            <Input
              id="c-name"
              autoFocus
              placeholder="e.g. Jordan & Casey Rivera"
              value={name}
              maxLength={200}
              onChange={(e) => setName(e.target.value)}
            />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div className="space-y-1.5">
              <Label htmlFor="c-ref">External ref</Label>
              <Input id="c-ref" placeholder="Optional" value={ref} onChange={(e) => setRef(e.target.value)} />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="c-ssn">SSN last 4</Label>
              <Input
                id="c-ssn"
                inputMode="numeric"
                maxLength={4}
                placeholder="Optional"
                className="tabular"
                aria-invalid={ssnInvalid}
                value={ssn}
                onChange={(e) => setSsn(e.target.value.replace(/\D/g, ""))}
              />
            </div>
          </div>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="submit" disabled={pending}>
              {pending && <Loader2 className="animate-spin" aria-hidden />}
              {client ? "Save" : "Create client"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
