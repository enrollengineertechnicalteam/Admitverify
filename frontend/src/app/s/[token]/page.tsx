"use client";

import { useEffect, useRef, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { StudentFrame } from "@/components/student-frame";
import { Button, Input, Notice, Spinner } from "@/components/ui";
import { api, ApiError, type Me } from "@/lib/api";

type Phase =
  | { kind: "checking" }
  | { kind: "dead"; message: string }
  | { kind: "ready"; name: string; emailHint: string }
  | { kind: "code"; name: string; emailHint: string; challenge: string };

const RESEND_WAIT = 30;

export default function InvitePage() {
  const { token } = useParams<{ token: string }>();
  const router = useRouter();
  const [phase, setPhase] = useState<Phase>({ kind: "checking" });
  const [code, setCode] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [info, setInfo] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [wait, setWait] = useState(0);
  const codeRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    api<{ email_hint: string; name_hint: string }>(`/auth/invite/${encodeURIComponent(token)}`)
      .then((r) => setPhase({ kind: "ready", name: r.name_hint, emailHint: r.email_hint }))
      .catch((e) => setPhase({ kind: "dead", message: e instanceof ApiError ? e.message : "We could not check this link. Check your internet connection and reload." }));
  }, [token]);

  useEffect(() => {
    if (wait <= 0) return;
    const t = setTimeout(() => setWait((w) => w - 1), 1000);
    return () => clearTimeout(t);
  }, [wait]);

  useEffect(() => {
    if (phase.kind === "code") codeRef.current?.focus();
  }, [phase.kind]);

  async function start() {
    if (phase.kind !== "ready") return;
    setBusy(true);
    setError(null);
    try {
      const r = await api<{ challenge: string }>(`/auth/invite/${encodeURIComponent(token)}/start`, { method: "POST" });
      setPhase({ ...phase, kind: "code", challenge: r.challenge });
      setWait(RESEND_WAIT);
    } catch (e) {
      if (e instanceof ApiError && e.status === 410) setPhase({ kind: "dead", message: e.message });
      else setError(e instanceof ApiError ? e.message : "Could not reach the server.");
    } finally {
      setBusy(false);
    }
  }

  async function verify(e: React.FormEvent) {
    e.preventDefault();
    if (phase.kind !== "code") return;
    setBusy(true);
    setError(null);
    setInfo(null);
    try {
      await api<Me>("/auth/otp/verify", { method: "POST", json: { challenge: phase.challenge, code } });
      router.replace("/s/home");
    } catch (err) {
      setCode("");
      codeRef.current?.focus();
      if (err instanceof ApiError && (err.status === 410 || err.status === 401)) setPhase({ kind: "dead", message: err.message });
      else setError(err instanceof ApiError ? err.message : "Could not reach the server.");
      setBusy(false);
    }
  }

  async function resend() {
    if (phase.kind !== "code") return;
    setError(null);
    setInfo(null);
    try {
      await api("/auth/otp/resend", { method: "POST", json: { challenge: phase.challenge } });
      setInfo(`New code sent to ${phase.emailHint}. Only the newest code works.`);
      setWait(RESEND_WAIT);
      setCode("");
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not reach the server.");
    }
  }

  return (
    <StudentFrame>
      {phase.kind === "checking" && <Spinner label="Checking your link" />}

      {phase.kind === "dead" && (
        <div className="space-y-4">
          <h1 className="text-2xl font-bold">This link doesn’t work</h1>
          <Notice tone="warning">{phase.message}</Notice>
          <p className="text-[15px] text-muted">Your documents and details are safe. Your counsellor can send you a fresh link in a minute.</p>
        </div>
      )}

      {phase.kind === "ready" && (
        <div className="space-y-5">
          <h1 className="text-2xl font-bold leading-snug">Hello {phase.name}</h1>
          <p className="text-[16px] leading-relaxed text-muted">
            Your counsellor has set up a page for you to upload your admission documents. First, let’s confirm it’s you.
          </p>
          <div className="rounded-lg border border-rule bg-surface p-4 text-[15px]">
            We’ll email a 6-digit code to <span className="font-semibold text-text">{phase.emailHint}</span>
          </div>
          {error && <Notice>{error}</Notice>}
          <Button onClick={start} busy={busy} className="min-h-12 w-full text-base">
            Email me a code
          </Button>
        </div>
      )}

      {phase.kind === "code" && (
        <form onSubmit={verify} noValidate className="space-y-5">
          <h1 className="text-2xl font-bold">Check your email</h1>
          <p className="text-[16px] leading-relaxed text-muted">
            We sent a 6-digit code to <span className="font-semibold text-text">{phase.emailHint}</span>. It can take a minute to arrive; check spam too.
          </p>
          {error && <Notice>{error}</Notice>}
          {info && <Notice tone="info">{info}</Notice>}
          <div>
            <label htmlFor="otp" className="mb-1.5 block text-sm font-semibold">
              6-digit code
            </label>
            <Input
              id="otp"
              ref={codeRef}
              inputMode="numeric"
              autoComplete="one-time-code"
              pattern="[0-9]*"
              maxLength={6}
              value={code}
              onChange={(e) => setCode(e.target.value.replace(/\D/g, "").slice(0, 6))}
              className="h-14 text-center text-3xl font-bold tracking-[0.5em] tabular"
            />
          </div>
          <Button type="submit" busy={busy} disabled={code.length !== 6} className="min-h-12 w-full text-base">
            Confirm
          </Button>
          <div className="text-center text-sm">
            {wait > 0 ? (
              <span className="text-muted tabular">You can ask for a new code in {wait} s</span>
            ) : (
              <button type="button" onClick={resend} className="font-semibold text-ink hover:underline">
                Send a new code
              </button>
            )}
          </div>
        </form>
      )}
    </StudentFrame>
  );
}
