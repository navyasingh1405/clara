"use client";

import { BookOpen, Database, LogOut, MessageSquare, Settings } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { TooltipProvider } from "@/components/ui/tooltip";
import { useSession, type SessionUser } from "@/lib/useSession";

const NAV = [
  { href: "/ask", label: "Ask", icon: MessageSquare },
  { href: "/data", label: "Data", icon: Database },
  { href: "/dictionary", label: "Dictionary", icon: BookOpen },
  { href: "/settings", label: "Settings", icon: Settings },
];

/**
 * The signed-in frame: one navigation bar, one workspace, one account menu.
 *
 * Everything authenticated renders inside this, so the product reads as one
 * application rather than a set of pages that happen to share a stylesheet.
 */
export function AppShell({ children }: { children: React.ReactNode }) {
  const { user, loading, signOut } = useSession();
  const pathname = usePathname();
  const router = useRouter();

  useEffect(() => {
    if (!loading && !user) router.replace("/signin");
  }, [loading, user, router]);

  if (loading) {
    return (
      <div className="grid min-h-dvh place-items-center">
        <p className="text-small text-ink-muted">Loading your workspace…</p>
      </div>
    );
  }

  if (!user) return null;

  return (
    <TooltipProvider delay={200}>
      <div className="min-h-dvh">
        <header className="sticky top-0 z-30 border-b border-rule bg-paper/85 backdrop-blur">
          <div className="mx-auto flex h-14 w-full max-w-6xl items-center gap-1 px-4 sm:px-6">
            <Link href="/ask" className="mr-2 flex items-baseline gap-2 shrink-0">
              <span className="text-lead font-semibold tracking-tight">Clara</span>
              <span className="hidden text-micro text-ink-muted sm:inline">
                analytics you can check
              </span>
            </Link>

            <nav aria-label="Main" className="flex items-center gap-0.5">
              {NAV.map((item) => {
                const active = pathname.startsWith(item.href);
                return (
                  <Link
                    key={item.href}
                    href={item.href}
                    aria-current={active ? "page" : undefined}
                    className={`inline-flex items-center gap-1.5 rounded-sm px-2.5 py-1.5 text-small transition-colors ${
                      active
                        ? "bg-surface text-ink"
                        : "text-ink-muted hover:text-ink"
                    }`}
                  >
                    <item.icon size={14} aria-hidden="true" />
                    <span className="hidden sm:inline">{item.label}</span>
                  </Link>
                );
              })}
            </nav>

            <div className="ml-auto flex items-center gap-2">
              <WorkspaceBadge user={user} />
              <AccountMenu user={user} onSignOut={signOut} />
            </div>
          </div>
        </header>

        <main className="mx-auto w-full max-w-6xl px-4 py-8 sm:px-6 sm:py-10">
          {children}
        </main>
      </div>
    </TooltipProvider>
  );
}

function WorkspaceBadge({ user }: { user: SessionUser }) {
  return (
    <span className="hidden items-center gap-1.5 rounded-sm border border-rule bg-surface px-2 py-1 text-micro text-ink-muted md:inline-flex">
      <span className="size-1.5 rounded-full bg-[var(--verified)]" aria-hidden="true" />
      {user.workspace.name}
    </span>
  );
}

function AccountMenu({
  user,
  onSignOut,
}: {
  user: SessionUser;
  onSignOut: () => void;
}) {
  const [open, setOpen] = useState(false);
  const initials =
    (user.full_name || user.email)
      .split(/[\s@.]+/)
      .filter(Boolean)
      .slice(0, 2)
      .map((part) => part[0]?.toUpperCase())
      .join("") || "?";

  return (
    <div className="relative">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        aria-haspopup="menu"
        className="grid size-8 place-items-center rounded-full border border-rule bg-surface font-mono text-micro transition-colors hover:border-ink-muted"
      >
        {initials}
        <span className="sr-only">Account menu for {user.email}</span>
      </button>

      {open && (
        <>
          <button
            type="button"
            aria-hidden="true"
            tabIndex={-1}
            onClick={() => setOpen(false)}
            className="fixed inset-0 z-40 cursor-default"
          />
          <div
            role="menu"
            className="absolute right-0 z-50 mt-1.5 w-60 rounded-sm border border-rule bg-surface p-1 shadow-sm"
          >
            <div className="border-b border-rule px-2.5 py-2">
              <p className="truncate text-small">{user.full_name || user.email}</p>
              <p className="truncate text-micro text-ink-muted">{user.email}</p>
              <p className="mt-1 text-micro text-ink-muted">
                {user.role} · {user.workspace.name}
              </p>
            </div>
            <Link
              href="/settings"
              role="menuitem"
              onClick={() => setOpen(false)}
              className="block rounded-sm px-2.5 py-1.5 text-small text-ink-muted transition-colors hover:bg-paper hover:text-ink"
            >
              Settings
            </Link>
            <button
              type="button"
              role="menuitem"
              onClick={onSignOut}
              className="flex w-full items-center gap-1.5 rounded-sm px-2.5 py-1.5 text-left text-small text-ink-muted transition-colors hover:bg-paper hover:text-ink"
            >
              <LogOut size={13} aria-hidden="true" /> Sign out
            </button>
          </div>
        </>
      )}
    </div>
  );
}
