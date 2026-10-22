"use client";

import { Suspense, useEffect, useRef, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import QRCode from "qrcode";
import { api, ApiError, type User } from "@/lib/api";
import { Button, Field, Input, Mark, Notice } from "@/components/ui";

type Step =
  | { kind: "password" }
  | { kind: "code"; challenge: string }
  | { kind: "setup"; challenge: string; uri: string; secret: string };

function safeNext(raw: string | null) {
  return raw && raw.startsWith("/admin") && !raw.startsWith("//") ? raw : "/admin";
}

function LoginInner() {
  const router = useRouter();
  const params = useSearchParams();
  const next = safeNext(params.get("next"));
  const [step, setStep] = useState<Step>({ kind: "password" });
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [qr, setQr] = useState<string | null>(null);
  const codeRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (step.kind === "setup") QRCode.toDataURL(step.uri, { margin: 1, width: 200, color: { dark: "#172a4f" } }).then(setQr);
    if (step.kind !== "password") codeRef.current?.focus();
  }, [step]);

  async function submitPassword(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const r = await api<{ stage: string; challenge: string; otpauth_uri: string | null; secret: string | null }>("/auth/admin/login", {
        method: "POST",
        json: { email, password },
      });
      setPassword("");
      setStep(r.stage === "2fa_setup" ? { kind: "setup", challenge: r.challenge, uri: r.otpauth_uri!, secret: r.secret! } : { kind: "code", challenge: r.challenge });
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not reach the server.");
    } finally {
      setBusy(false);
    }
  }

  async function submitCode(e: React.FormEvent) {
    e.preventDefault();
    if (step.kind === "password") return;
    setBusy(true);
    setError(null);
    try {
      await api<User>("/auth/admin/2fa", { method: "POST", json: { challenge: step.challenge, code: code.replace(/\s/g, "") } });
      router.replace(next);
    } catch (err) {
      setCode("");
      if (err instanceof ApiError && err.message.startsWith("Sign-in step expired")) setStep({ kind: "password" });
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
          {step.kind === "password" ? (
            <form onSubmit={submitPassword} className="space-y-5" noValidate>
              <h1 className="text-xl font-bold">Sign in</h1>
              {error && <Notice>{error}</Notice>}
              <Field label="Email" htmlFor="email">
                <Input id="email" type="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} autoFocus />
              </Field>
              <Field label="Password" htmlFor="password">
                <Input id="password" type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} />
              </Field>
              <Button type="submit" busy={busy} className="w-full" disabled={!email || !password}>
                Continue
              </Button>
            </form>
          ) : (
            <form onSubmit={submitCode} className="space-y-5" noValidate>
              <h1 className="text-xl font-bold">{step.kind === "setup" ? "Set up two-step sign-in" : "Enter your code"}</h1>
              {step.kind === "setup" ? (
                <div className="space-y-3 text-[15px] text-muted">
                  <p>Every admin account needs an authenticator app. Scan this with Google Authenticator, Microsoft Authenticator or any TOTP app.</p>
                  <div className="flex justify-center rounded-md border border-rule bg-paper p-3">
                    {qr ? <img src={qr} alt="QR code to add AdmitVerify to your authenticator app" width={200} height={200} /> : <div className="h-[200px]" />}
                  </div>
                  <details className="text-sm">
                    <summary className="cursor-pointer text-ink">Can’t scan? Enter the key by hand</summary>
                    <code className="mt-2 block break-all rounded bg-paper px-2 py-1.5 text-text">{step.secret.match(/.{1,4}/g)?.join(" ")}</code>
                  </details>
                  <p>Then type the 6-digit code the app shows.</p>
                </div>
              ) : (
                <p className="text-[15px] text-muted">Open your authenticator app and type the 6-digit code for AdmitVerify.</p>
              )}
              {error && <Notice>{error}</Notice>}
              <Field label="6-digit code" htmlFor="code">
                <Input
                  id="code"
                  ref={codeRef}
                  inputMode="numeric"
                  autoComplete="one-time-code"
                  pattern="[0-9]*"
                  maxLength={7}
                  value={code}
                  onChange={(e) => setCode(e.target.value.replace(/[^\d ]/g, ""))}
                  className="text-center text-2xl tracking-[0.4em] tabular"
                />
              </Field>
              <Button type="submit" busy={busy} className="w-full" disabled={code.replace(/\s/g, "").length !== 6}>
                {step.kind === "setup" ? "Turn on and sign in" : "Sign in"}
              </Button>
              <button type="button" className="w-full text-sm text-muted underline-offset-2 hover:underline" onClick={() => { setStep({ kind: "password" }); setError(null); setCode(""); }}>
                Use a different account
              </button>
            </form>
          )}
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
