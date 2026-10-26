"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { api, ApiError, type User } from "@/lib/api";
import { cx, Mark, Spinner } from "./ui";

interface AdminCtx {
  user: User;
  /** Wraps api(): on 401 the session has ended, so go back to sign-in. */
  call: <T>(path: string, init?: Parameters<typeof api>[1]) => Promise<T>;
}

const Ctx = createContext<AdminCtx | null>(null);

export function useAdmin() {
  const v = useContext(Ctx);
  if (!v) throw new Error("useAdmin outside AdminShell");
  return v;
}

export function AdminShell({ children }: { children: ReactNode }) {
  const router = useRouter();
  const pathname = usePathname();
  const [user, setUser] = useState<User | null>(null);
  const [menuOpen, setMenuOpen] = useState(false);

  const toLogin = useCallback(() => {
    router.replace(`/admin/login?next=${encodeURIComponent(pathname)}`);
  }, [router, pathname]);

  useEffect(() => {
    api<User>("/auth/admin/me")
      .then(setUser)
      .catch(() => toLogin());
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => setMenuOpen(false), [pathname]);

  const call = useCallback(
    async <T,>(path: string, init?: Parameters<typeof api>[1]) => {
      try {
        return await api<T>(path, init);
      } catch (e) {
        if (e instanceof ApiError && e.status === 401) toLogin();
        throw e;
      }
    },
    [toLogin],
  );

  async function signOut() {
    await api("/auth/admin/logout", { method: "POST" }).catch(() => undefined);
    router.replace("/admin/login");
  }

  if (!user) return <div className="mx-auto max-w-6xl px-4"><Spinner label="Checking your session" /></div>;

  const nav = [
    { href: "/admin", label: "Students", match: (p: string) => p === "/admin" || p.startsWith("/admin/students") },
    ...(user.role === "super_admin"
      ? [
          { href: "/admin/users", label: "Team", match: (p: string) => p.startsWith("/admin/users") },
          { href: "/admin/power", label: "Super Admin Power", match: (p: string) => p.startsWith("/admin/power") },
        ]
      : []),
    { href: "/admin/account", label: "My account", match: (p: string) => p.startsWith("/admin/account") },
  ];

  return (
    <Ctx.Provider value={{ user, call }}>
      <header className="border-b border-rule bg-surface">
        <div className="mx-auto flex h-14 max-w-6xl items-center gap-6 px-4">
          <Link href="/admin" className="flex items-center gap-2 text-ink">
            <Mark className="h-7 w-7" />
            <span className="font-bold">AdmitVerify</span>
          </Link>
          <nav className="hidden h-full items-stretch gap-1 sm:flex" aria-label="Main">
            {nav.map((n) => (
              <Link
                key={n.href}
                href={n.href}
                aria-current={n.match(pathname) ? "page" : undefined}
                className={cx(
                  "flex items-center border-b-2 px-3 text-sm font-semibold",
                  n.match(pathname) ? "border-ink text-ink" : "border-transparent text-muted hover:text-text",
                )}
              >
                {n.label}
              </Link>
            ))}
          </nav>
          <div className="ml-auto hidden items-center gap-3 text-sm sm:flex">
            <span className="text-muted">
              {user.name}
              <span className="ml-1.5 rounded bg-ink-soft px-1.5 py-0.5 text-xs font-semibold text-ink">{user.role === "super_admin" ? "Super admin" : "Counsellor"}</span>
            </span>
            <button onClick={signOut} className="font-semibold text-ink hover:underline">
              Sign out
            </button>
          </div>
          <button className="ml-auto rounded p-2 text-ink sm:hidden" aria-expanded={menuOpen} aria-label="Menu" onClick={() => setMenuOpen((v) => !v)}>
            <svg viewBox="0 0 20 20" className="h-5 w-5" aria-hidden>
              <path d="M3 6h14M3 10h14M3 14h14" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
            </svg>
          </button>
        </div>
        {menuOpen && (
          <nav className="border-t border-rule px-4 py-2 sm:hidden" aria-label="Main">
            {nav.map((n) => (
              <Link key={n.href} href={n.href} className={cx("block rounded px-2 py-2.5 font-semibold", n.match(pathname) ? "text-ink" : "text-muted")}>
                {n.label}
              </Link>
            ))}
            <button onClick={signOut} className="block w-full px-2 py-2.5 text-left font-semibold text-ink">
              Sign out ({user.name})
            </button>
          </nav>
        )}
      </header>
      <main className="mx-auto max-w-6xl px-4 py-8">{children}</main>
    </Ctx.Provider>
  );
}
