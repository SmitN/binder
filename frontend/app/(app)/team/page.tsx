"use client";

import { useState } from "react";
import { toast } from "sonner";
import { Check, Copy, Loader2, ShieldCheck, UserPlus, Users } from "lucide-react";

import { EmptyState, PageHeader } from "@/components/app/common";
import { FormError } from "@/components/app/auth-form";
import { ConfirmDialog } from "@/components/engagement/confirm-dialog";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { ApiError, auth } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { toastError, useUsers } from "@/lib/hooks";
import type { InviteResponse, Role, UserOut } from "@/lib/types";
import { useAuthStore } from "@/store/auth";

export default function TeamPage() {
  const me = useAuthStore((s) => s.user);
  const isAdmin = me?.role === "admin";
  const { data: users, error, isLoading, mutate } = useUsers();
  const [revokeFor, setRevokeFor] = useState<UserOut | null>(null);
  const [deactivateFor, setDeactivateFor] = useState<UserOut | null>(null);

  async function reactivate(u: UserOut) {
    try {
      await auth.reactivate(u.id);
      toast.success(`${u.email} can sign in again`);
      await mutate();
    } catch (err) {
      toastError(err);
    }
  }

  return (
    <div className="mx-auto max-w-6xl p-6 lg:p-8">
      <PageHeader title="Team" description="People in your firm who can review and verify client documents." />
      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_22rem]">
        <div>
          {error ? (
            <EmptyState icon={Users} title="Team list unavailable">
              {error instanceof ApiError && error.status !== 404 ? error.detail : "The team list isn't available yet."}
            </EmptyState>
          ) : isLoading ? (
            <div className="space-y-2">
              <Skeleton className="h-11 w-full" />
              <Skeleton className="h-11 w-full" />
            </div>
          ) : (
            <div className="rounded-lg border bg-card">
              <Table>
                <TableHeader>
                  <TableRow className="hover:bg-transparent">
                    <TableHead>Email</TableHead>
                    <TableHead className="w-28">Role</TableHead>
                    {isAdmin && (
                      <TableHead className="w-64 text-right">
                        <span className="sr-only">Actions</span>
                      </TableHead>
                    )}
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {(users ?? []).map((u) => (
                    <TableRow key={u.id} className={u.disabled_at ? "text-muted-foreground" : undefined}>
                      <TableCell className="font-medium">
                        {u.email}
                        {u.id === me?.id && <span className="ml-2 text-xs font-normal text-muted-foreground">(you)</span>}
                        {u.disabled_at && (
                          <Badge variant="muted" className="ml-2">
                            Deactivated {formatDateTime(u.disabled_at)}
                          </Badge>
                        )}
                      </TableCell>
                      <TableCell>
                        <Badge variant={u.role === "admin" ? "info" : "muted"} className="capitalize">
                          {u.role === "admin" && <ShieldCheck aria-hidden />}
                          {u.role}
                        </Badge>
                      </TableCell>
                      {isAdmin && (
                        <TableCell className="text-right">
                          {u.id !== me?.id &&
                            (u.disabled_at ? (
                              <Button size="sm" variant="outline" onClick={() => void reactivate(u)}>
                                Reactivate
                              </Button>
                            ) : (
                              <div className="flex justify-end gap-1">
                                <Button size="sm" variant="ghost" onClick={() => setRevokeFor(u)}>
                                  Sign out everywhere
                                </Button>
                                <Button
                                  size="sm"
                                  variant="ghost"
                                  className="text-danger hover:text-danger"
                                  onClick={() => setDeactivateFor(u)}
                                >
                                  Deactivate
                                </Button>
                              </div>
                            ))}
                        </TableCell>
                      )}
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </div>
          )}
          <p className="mt-3 text-xs text-muted-foreground">Pending invites aren&apos;t listed yet.</p>
        </div>

        {isAdmin ? (
          <InviteCard />
        ) : (
          <Card>
            <CardHeader>
              <CardTitle>Invite teammates</CardTitle>
              <CardDescription>Only firm admins can invite people. Ask an admin to send you an invite link.</CardDescription>
            </CardHeader>
          </Card>
        )}
      </div>

      <ConfirmDialog
        open={deactivateFor !== null}
        onOpenChange={(o) => !o && setDeactivateFor(null)}
        title="Deactivate this account?"
        destructive
        confirmLabel="Deactivate"
        description={
          <>
            <p>
              <span className="font-medium text-foreground">{deactivateFor?.email}</span> is signed out immediately and
              can&apos;t sign in again until an admin reactivates them.
            </p>
            <p>Their name stays on everything they verified and in the audit trail.</p>
          </>
        }
        onConfirm={async () => {
          if (!deactivateFor) return;
          try {
            await auth.deactivate(deactivateFor.id);
            toast.success(`${deactivateFor.email} deactivated`);
            await mutate();
          } catch (err) {
            toastError(err);
            throw err;
          }
        }}
      />
      <ConfirmDialog
        open={revokeFor !== null}
        onOpenChange={(o) => !o && setRevokeFor(null)}
        title="Sign this person out everywhere?"
        confirmLabel="Sign out everywhere"
        description={
          <p>
            <span className="font-medium text-foreground">{revokeFor?.email}</span> will be signed out on every device
            within 15 minutes and must sign in again.
          </p>
        }
        onConfirm={async () => {
          if (!revokeFor) return;
          try {
            await auth.revokeSessions(revokeFor.id);
            toast.success("Sessions revoked");
          } catch (err) {
            toastError(err);
            throw err;
          }
        }}
      />
    </div>
  );
}

function InviteCard() {
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<Role>("preparer");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [invite, setInvite] = useState<InviteResponse | null>(null);
  const [copied, setCopied] = useState(false);

  const link = invite ? `${window.location.origin}/accept-invite#token=${encodeURIComponent(invite.token)}` : "";

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!email.trim()) return setError("Enter an email address.");
    setPending(true);
    setError(null);
    setCopied(false);
    try {
      setInvite(await auth.invite(email.trim(), role));
      setEmail("");
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Couldn't create the invite.");
    } finally {
      setPending(false);
    }
  }

  async function copy() {
    try {
      await navigator.clipboard.writeText(link);
      setCopied(true);
      toast.success("Invite link copied");
    } catch {
      toast.error("Couldn't copy. Select the link and copy it manually.");
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>Invite a teammate</CardTitle>
        <CardDescription>
          There&apos;s no email delivery yet: you&apos;ll get a one-time link to send them yourself.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <form onSubmit={submit} className="space-y-3" noValidate>
          <FormError message={error} />
          <div className="space-y-1.5">
            <Label htmlFor="invite-email">Email</Label>
            <Input id="invite-email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="invite-role">Role</Label>
            <Select value={role} onValueChange={(v) => setRole(v as Role)}>
              <SelectTrigger id="invite-role">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="preparer">Preparer: reviews and verifies</SelectItem>
                <SelectItem value="admin">Admin: also manages team and reopens</SelectItem>
              </SelectContent>
            </Select>
          </div>
          <Button type="submit" className="w-full" disabled={pending}>
            {pending ? <Loader2 className="animate-spin" aria-hidden /> : <UserPlus aria-hidden />}
            Create invite link
          </Button>
        </form>

        {invite && (
          <div className="space-y-2 rounded-md border border-info/30 bg-info-muted p-3">
            <p className="text-sm font-medium text-info">Invite for {invite.email}</p>
            <div className="flex gap-2">
              <Input readOnly value={link} aria-label="Invite link" className="h-8 font-mono text-xs" onFocus={(e) => e.target.select()} />
              <Button size="sm" variant="outline" onClick={copy} aria-label="Copy invite link">
                {copied ? <Check aria-hidden /> : <Copy aria-hidden />}
              </Button>
            </div>
            <p className="text-xs text-muted-foreground">
              Works once; expires {formatDateTime(invite.expires_at)}. It won&apos;t be shown again, so copy it now.
            </p>
          </div>
        )}
      </CardContent>
    </Card>
  );
}
