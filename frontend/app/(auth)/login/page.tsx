"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";

import { Field, FormError, SubmitButton } from "@/components/app/auth-form";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { ApiError, auth, refreshSession } from "@/lib/api";

const DEFAULT_NEXT = "/clients";

/**
 * Only same-origin destinations: never bounce to another origin. String prefix
 * checks aren't enough (`/\evil.example` and `/\t/evil.example` are parsed by
 * browsers as protocol-relative), so resolve the value the way the browser would
 * and keep only the path part if the origin still matches.
 */
function safeNext(next: string | null): string {
  if (!next || typeof window === "undefined") return DEFAULT_NEXT;
  try {
    const url = new URL(next, window.location.origin);
    if (url.origin !== window.location.origin) return DEFAULT_NEXT;
    return `${url.pathname}${url.search}${url.hash}` || DEFAULT_NEXT;
  } catch {
    return DEFAULT_NEXT;
  }
}

function LoginForm() {
  const router = useRouter();
  const params = useSearchParams();
  const next = safeNext(params.get("next"));
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Already signed in (valid refresh cookie)? Skip the form.
  useEffect(() => {
    let active = true;
    refreshSession().then((t) => {
      if (active && t) router.replace(next);
    });
    return () => {
      active = false;
    };
  }, [next, router]);

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    setPending(true);
    setError(null);
    try {
      await auth.login(email.trim(), password);
      router.replace(next);
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.status === 401
            ? "That email and password don't match."
            : err.detail
          : "Couldn't reach the server. Try again.",
      );
      setPending(false);
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>Sign in</CardTitle>
        <CardDescription>Use the email your firm admin invited.</CardDescription>
      </CardHeader>
      <CardContent>
        <form onSubmit={onSubmit} className="space-y-4" noValidate>
          <FormError id="login-error" message={error} />
          <Field
            id="email"
            label="Email"
            type="email"
            autoComplete="email"
            required
            autoFocus
            aria-invalid={error ? true : undefined}
            aria-describedby={error ? "login-error" : undefined}
            value={email}
            onChange={(e) => setEmail(e.target.value)}
          />
          <Field
            id="password"
            label="Password"
            type="password"
            autoComplete="current-password"
            required
            aria-invalid={error ? true : undefined}
            aria-describedby={error ? "login-error" : undefined}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
          <SubmitButton pending={pending}>Sign in</SubmitButton>
        </form>
        <p className="mt-6 text-center text-sm text-muted-foreground">
          New firm?{" "}
          <Link href="/register" className="font-medium text-primary underline-offset-4 hover:underline">
            Create a firm account
          </Link>
        </p>
      </CardContent>
    </Card>
  );
}

export default function LoginPage() {
  return (
    <Suspense>
      <LoginForm />
    </Suspense>
  );
}
