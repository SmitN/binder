"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";

import { Field, FormError, SubmitButton } from "@/components/app/auth-form";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { ApiError, auth } from "@/lib/api";

function AcceptInviteForm() {
  const router = useRouter();
  const queryToken = useSearchParams().get("token");
  // The token travels in the URL fragment (#token=...) so it never reaches a
  // server log, the Referer header or a proxy. `?token=` is still accepted for
  // links issued before that change. null = not read yet (first client render).
  const [token, setToken] = useState<string | null>(null);
  useEffect(() => {
    const fromHash = new URLSearchParams(window.location.hash.replace(/^#/, "")).get("token");
    setToken(fromHash || queryToken || "");
  }, [queryToken]);
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (token === null) return null;
  if (!token) {
    return (
      <Card>
        <CardHeader>
          <CardTitle>Invite link incomplete</CardTitle>
          <CardDescription>
            This link is missing its token. Ask your firm admin to copy the full invite link again.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <Link href="/login" className="text-sm font-medium text-primary underline-offset-4 hover:underline">
            Go to sign in
          </Link>
        </CardContent>
      </Card>
    );
  }

  const inviteToken = token;

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (password.length < 8) return setError("Password must be at least 8 characters.");
    if (password !== confirm) return setError("Passwords don't match.");
    setPending(true);
    setError(null);
    try {
      await auth.acceptInvite(inviteToken, password);
      router.replace("/clients");
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Couldn't reach the server. Try again.");
      setPending(false);
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>Join your firm</CardTitle>
        <CardDescription>Set a password to finish setting up your account.</CardDescription>
      </CardHeader>
      <CardContent>
        <form onSubmit={onSubmit} className="space-y-4" noValidate>
          <FormError message={error} />
          <Field
            id="password"
            label="Password"
            type="password"
            autoComplete="new-password"
            hint="At least 8 characters."
            required
            autoFocus
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
          <Field
            id="confirm"
            label="Confirm password"
            type="password"
            autoComplete="new-password"
            required
            value={confirm}
            onChange={(e) => setConfirm(e.target.value)}
          />
          <SubmitButton pending={pending}>Set password and continue</SubmitButton>
        </form>
      </CardContent>
    </Card>
  );
}

export default function AcceptInvitePage() {
  return (
    <Suspense>
      <AcceptInviteForm />
    </Suspense>
  );
}
