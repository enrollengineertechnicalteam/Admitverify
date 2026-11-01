"use client";

import { Suspense, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { api, ApiError, type User } from "@/lib/api";
import { Button, Field, Input, Mark, Notice } from "@/components/ui";

function safeNext(raw: string | null) {
  return raw && raw.startsWith("/admin") && !raw.startsWith("//") ? raw : "/admin";
}

function LoginInner() {
  const router = useRouter();
  const params = useSearchParams();
  const next = safeNext(params.get("next"));
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api<User>("/auth/admin/login", { method: "POST", json: { email, password } });
      router.replace(next);
    } catch (err) {
      setPassword("");
      setError(err instanceof ApiError ? err.message : "Could not reach the server.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="flex min-h-dvh items-start justify-center px-4 py-12 sm:items-center">
      <div className="w-full max-w-sm">
        <div className="mb-8 flex items-center gap-3 text-ink">
          <Mark className="h-10 w-10" />
          <div>
            <div className="text-lg font-bold leading-tight">AdmitVerify</div>
            <div className="text-sm text-muted">Counsellor sign-in</div>
          </div>
        </div>

        <div className="rounded-lg border border-rule bg-surface p-6 shadow-[0_1px_0_#d9dee8]">
          <form onSubmit={submit} className="space-y-5" noValidate>
            <h1 className="text-xl font-bold">Sign in</h1>
            {error && <Notice>{error}</Notice>}
            <Field label="Email" htmlFor="email">
              <Input id="email" type="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} autoFocus />
            </Field>
            <Field label="Password" htmlFor="password">
              <Input id="password" type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} />
            </Field>
            <Button type="submit" busy={busy} className="w-full" disabled={!email || !password}>
              Sign in
            </Button>
          </form>
        </div>
        <p className="mt-6 text-center text-xs text-muted">Sessions end after 30 minutes without activity.</p>
      </div>
    </main>
  );
}

export default function LoginPage() {
  return (
    <Suspense>
      <LoginInner />
    </Suspense>
  );
}
