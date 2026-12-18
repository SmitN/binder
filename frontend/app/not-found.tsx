import Link from "next/link";

export default function NotFound() {
  return (
    <main className="flex min-h-screen flex-col items-center justify-center gap-3 p-8 text-center">
      <p className="text-sm font-medium text-muted-foreground">404</p>
      <h1 className="text-xl font-semibold">This page doesn&apos;t exist</h1>
      <Link href="/clients" className="text-sm text-primary underline-offset-4 hover:underline">
        Go to clients
      </Link>
    </main>
  );
}
