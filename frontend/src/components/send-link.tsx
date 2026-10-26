"use client";

import { useState } from "react";
import { useAdmin } from "./admin-shell";
import { Button } from "./ui";
import { ApiError } from "@/lib/api";

export interface SendResult {
  ok: boolean;
  message: string;
}

/** Emails the student their /portal upload link (the same link again when one is live) and reports whether it went out. */
export function SendLinkButton({ studentId, resend, onResult }: { studentId: string; resend: boolean; onResult: (r: SendResult) => void }) {
  const { call } = useAdmin();
  const [busy, setBusy] = useState(false);

  async function send() {
    setBusy(true);
    try {
      const r = await call<{ url: string; email: string; status: string; error: string | null }>(`/admin/students/${studentId}/send-invite`, { method: "POST" });
      onResult(
        r.status === "sent"
          ? { ok: true, message: `Upload link emailed to ${r.email}` }
          : { ok: false, message: `Could not email ${r.email}: ${r.error ?? "the mail server refused it"}. The link still works: use Copy Student Upload Link.` },
      );
    } catch (e) {
      onResult({ ok: false, message: e instanceof ApiError ? e.message : "Could not reach the server." });
    } finally {
      setBusy(false);
    }
  }

  return (
    <Button busy={busy} onClick={send} className="whitespace-nowrap">
      {resend ? "Resend Upload Link Email" : "Send Upload Link to Gmail"}
    </Button>
  );
}
