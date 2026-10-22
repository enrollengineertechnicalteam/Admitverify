"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { fmtDateTime } from "@/lib/format";

interface Mail {
  to: string;
  subject: string;
  text: string;
  at: string;
}

/** Development only: emails captured by the API's console backend (AV_EMAIL_BACKEND=console). */
export default function DevMail() {
  const [mail, setMail] = useState<Mail[] | null>(null);
  const [off, setOff] = useState(false);

  useEffect(() => {
    const load = () => api<Mail[]>("/dev/outbox").then(setMail).catch(() => setOff(true));
    load();
    const id = setInterval(load, 3000);
    return () => clearInterval(id);
  }, []);

  const linkify = (text: string) =>
    text.split(/(https?:\/\/\S+)/g).map((part, i) =>
      /^https?:\/\//.test(part) ? (
        <a key={i} href={part} className="break-all font-semibold text-ink underline">
          {part}
        </a>
      ) : (
        <span key={i}>{part}</span>
      ),
    );

  return (
    <main className="mx-auto max-w-2xl px-4 py-8">
      <h1 className="text-2xl font-bold">Dev mailbox</h1>
      <p className="mt-1 text-sm text-muted">Emails the API would have sent. Only available when the API runs with AV_ENV=dev and AV_EMAIL_BACKEND=console.</p>
      {off && <p className="mt-6 rounded-md border border-rule bg-surface p-4 text-sm">The dev mailbox is off. With SMTP configured, check the real inbox (or Mailpit at localhost:8025 in Docker).</p>}
      <ul className="mt-6 space-y-3">
        {mail?.length === 0 && <li className="text-sm text-muted">No emails yet.</li>}
        {mail?.map((m, i) => (
          <li key={i} className="rounded-lg border border-rule bg-surface p-4">
            <div className="flex justify-between gap-4 text-sm">
              <span className="font-semibold">{m.subject}</span>
              <span className="shrink-0 text-muted">{fmtDateTime(m.at)}</span>
            </div>
            <div className="text-sm text-muted">To {m.to}</div>
            <pre className="mt-3 whitespace-pre-wrap font-sans text-sm leading-relaxed">{linkify(m.text)}</pre>
          </li>
        ))}
      </ul>
    </main>
  );
}
