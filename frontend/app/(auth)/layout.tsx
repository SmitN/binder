import { Brand } from "@/components/app/brand";

export default function AuthLayout({ children }: { children: React.ReactNode }) {
  return (
    <main className="flex min-h-screen flex-col items-center justify-center bg-muted/40 px-4 py-12">
      <Brand className="mb-8" />
      <div className="w-full max-w-sm">{children}</div>
      <p className="mt-8 max-w-sm text-center text-xs text-muted-foreground">
        Client shoebox in, review-ready workpapers out. Every AI-extracted value stays a draft until someone on your
        team verifies it.
      </p>
    </main>
  );
}
