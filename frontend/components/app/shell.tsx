"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { Briefcase, ChevronsUpDown, LogOut, Users, UsersRound } from "lucide-react";

import { Brand } from "@/components/app/brand";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { auth } from "@/lib/api";
import { cn } from "@/lib/utils";
import { useAuthStore } from "@/store/auth";

const NAV = [
  { href: "/clients", label: "Clients", icon: UsersRound },
  { href: "/engagements", label: "Engagements", icon: Briefcase },
  { href: "/team", label: "Team", icon: Users },
];

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const user = useAuthStore((s) => s.user);
  const firmName = user?.firmName ?? null;
  const email = user?.email ?? null;

  // The document review screen needs the width for the page image, so the
  // sidebar stays collapsed to icons there regardless of viewport.
  const compact = /^\/engagements\/[^/]+\/documents\/[^/]+/.test(pathname);
  // Expanded-only pieces: shown from xl up (never on the review screen).
  const xl = (cls: string) => (compact ? "" : cls);

  async function logout() {
    await auth.logout();
    router.replace("/login");
  }

  return (
    <div className="flex min-h-screen">
      <aside className={cn("sticky top-0 flex h-screen w-14 shrink-0 flex-col border-r bg-card", xl("xl:w-56"))}>
        <div className={cn("flex h-14 items-center border-b px-3", xl("xl:px-4"))}>
          <Brand className={cn("hidden", xl("xl:flex"))} />
          <Brand compact className={xl("xl:hidden")} />
        </div>
        <div className={cn("hidden px-4 pb-1 pt-4", xl("xl:block"))}>
          <p className="text-[11px] font-medium uppercase tracking-wider text-muted-foreground">Firm</p>
          <p className="truncate text-sm font-medium" title={firmName ?? undefined}>
            {firmName ?? "\u00a0"}
          </p>
        </div>
        <nav className="flex-1 space-y-0.5 p-2" aria-label="Main">
          {NAV.map(({ href, label, icon: Icon }) => {
            const active = pathname === href || pathname.startsWith(`${href}/`);
            return (
              <Link
                key={href}
                href={href}
                aria-current={active ? "page" : undefined}
                title={label}
                className={cn(
                  "flex items-center gap-2.5 rounded-md px-2.5 py-2 text-sm font-medium transition-colors",
                  active ? "bg-primary/10 text-primary" : "text-muted-foreground hover:bg-accent hover:text-foreground",
                )}
              >
                <Icon className="h-4 w-4 shrink-0" aria-hidden />
                <span className={cn("hidden", xl("xl:inline"))}>{label}</span>
              </Link>
            );
          })}
        </nav>
        <div className="border-t p-2">
          <DropdownMenu>
            <DropdownMenuTrigger className="flex w-full items-center gap-2 rounded-md px-2 py-2 text-left text-sm hover:bg-accent focus-visible:ring-2 focus-visible:ring-ring">
              <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-secondary text-xs font-semibold uppercase">
                {(email ?? "?").slice(0, 1)}
              </span>
              <span className={cn("hidden min-w-0 flex-1", xl("xl:block"))}>
                <span className="block truncate font-medium">{email ?? "Signed in"}</span>
                <span className="block text-xs capitalize text-muted-foreground">{user?.role}</span>
              </span>
              <ChevronsUpDown className={cn("hidden h-4 w-4 text-muted-foreground", xl("xl:block"))} aria-hidden />
            </DropdownMenuTrigger>
            <DropdownMenuContent side="top" align="start" className="w-56">
              <DropdownMenuLabel className="font-normal">
                <span className="block truncate text-sm font-medium">{email ?? "Signed in"}</span>
                <span className="block text-xs capitalize text-muted-foreground">{user?.role}</span>
              </DropdownMenuLabel>
              <DropdownMenuSeparator />
              <DropdownMenuItem onSelect={logout}>
                <LogOut aria-hidden /> Sign out
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
      </aside>
      <div className="min-w-0 flex-1">{children}</div>
    </div>
  );
}
