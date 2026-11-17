"use client";

import { useCallback, useEffect, useState } from "react";
import { useParams } from "next/navigation";
import { DocStateBadge, Flags, Matrix, OptionalTag, QualityWarning, QueryAlert } from "@/components/doc-ui";
import { StudentFrame } from "@/components/student-frame";
import { cx, Notice, Spinner } from "@/components/ui";
import { api, ApiError, type Portal } from "@/lib/api";

const overallTone = (s: string) => (s.startsWith("Verified") ? "text-stamp" : s.startsWith("Mismatch") || s.startsWith("Action Required") ? "text-seal" : "text-ink");

export default function PortalPage() {
  const { token } = useParams<{ token: string }>();
  const [data, setData] = useState<Portal | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [consent, setConsent] = useState(false);
  const [shareMsg, setShareMsg] = useState<{ tone: "error" | "success"; text: string } | null>(null);
  const [slotMsg, setSlotMsg] = useState<Record<string, { tone: "error" | "warning" | "success"; text: string }>>({});

  const load = useCallback(
    () =>
      api<Portal>(`/portal/${token}`)
        .then((d) => {
          setData(d);
          setError(null);
        })
        .catch((e) => setError(e instanceof ApiError ? e.message : "Could not reach the server.")),
    [token],
  );

  // The same link is the live status tracker, so keep it fresh while the tab is open.
  useEffect(() => {
    load();
    const id = setInterval(() => document.visibilityState === "visible" && !busy && load(), 5000);
    return () => clearInterval(id);
  }, [load, busy]);

  async function upload(key: string, file: File | undefined) {
    if (!file) return;
    setBusy(key);
    setSlotMsg((m) => ({ ...m, [key]: { tone: "success", text: "" } }));
    const body = new FormData();
    body.append("file", file);
    try {
      const r = await api<{ warning: string | null }>(`/portal/${token}/upload/${key}`, { method: "POST", body });
      setSlotMsg((m) => ({ ...m, [key]: r.warning ? { tone: "warning", text: r.warning } : { tone: "success", text: "Uploaded." } }));
      setConsent(false); // a new file needs a fresh declaration and a new share
      setShareMsg(null);
      await load();
    } catch (e) {
      setSlotMsg((m) => ({ ...m, [key]: { tone: "error", text: e instanceof ApiError ? e.message : "Could not reach the server." } }));
    } finally {
      setBusy(null);
    }
  }

  async function share() {
    if (!consent) {
      setShareMsg({ tone: "error", text: "Please check the declaration box above before sharing your documents." });
      return;
    }
    setBusy("share");
    setShareMsg(null);
    try {
      await api(`/portal/${token}/share-documents`, { method: "POST", json: { consent_accepted: true } });
      setShareMsg({ tone: "success", text: "Documents shared with the Admission Office" });
      setConsent(false);
      await load();
    } catch (e) {
      setShareMsg({ tone: "error", text: e instanceof ApiError ? e.message : "Could not reach the server." });
    } finally {
      setBusy(null);
    }
  }

  if (error && !data)
    return (
      <StudentFrame wide>
        <Notice>{error}</Notice>
      </StudentFrame>
    );
  if (!data)
    return (
      <StudentFrame wide>
        <Spinner />
      </StudentFrame>
    );

  const mandatory = data.slots.filter((s) => s.required);
  const done = mandatory.filter((s) => s.upload).length;

  return (
    <StudentFrame wide>
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">{data.name}</h1>
          <p className="mt-0.5 text-[15px] text-muted tabular">{data.registration_id}</p>
          <p className="mt-0.5 text-sm text-muted">
            Category: <span className="font-semibold text-text">{data.category ?? "—"}</span> · SSC board: <span className="font-semibold text-text">{data.ssc_board ?? "—"}</span> · HSC board: <span className="font-semibold text-text">{data.hsc_board ?? "—"}</span>
          </p>
        </div>
        <span className={cx("stamp self-start text-base", overallTone(data.overall_status))}>{data.overall_status}</span>
      </div>

      <p className="mt-6 text-sm text-muted">
        {done} of {mandatory.length} required documents uploaded. Upload a clear PDF, JPG or PNG of each one; documents marked Optional are only needed if they apply to you. This page updates by itself as your documents are checked.
      </p>
      {error && <div className="mt-3"><Notice tone="warning">{error}</Notice></div>}

      <ul className="mt-4 space-y-4">
        {data.slots.map(({ key, label, required, upload: u }) => {
          const msg = slotMsg[key];
          return (
            <li key={key} className="rounded-lg border border-rule bg-surface p-4">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div>
                  <h2 className="font-semibold">
                    {label}
                    <OptionalTag doc={{ required }} />
                  </h2>
                  {u && <QualityWarning doc={u} />}
                  <p className="text-xs text-muted">{u ? u.filename : "Not uploaded yet"}</p>
                </div>
                {u && !u.shared_with_admin ? <span className="rounded border border-amber px-2 py-0.5 text-xs font-semibold text-amber">Uploaded (Draft — Click Share Documents below)</span> : u ? <DocStateBadge doc={u} /> : <span className="rounded border border-rule px-2 py-0.5 text-xs font-semibold text-muted">{required ? "Required" : "Optional"}</span>}
              </div>
              {u && <QueryAlert doc={u} />}
              {u && <div className="mt-2"><Flags doc={u} /></div>}
              {u?.remarks && <p className={cx("mt-2 text-sm", u.status === "uploaded" ? "text-amber" : "text-seal")}>{u.remarks}</p>}
              {u && u.matrix.length > 0 && (
                <div className="mt-3">
                  <Matrix rows={u.matrix} />
                </div>
              )}
              {msg?.text && <div className="mt-3"><Notice tone={msg.tone}>{msg.text}</Notice></div>}
              {u?.locked ? (
                <p className="mt-3 text-sm font-semibold text-stamp">Approved. This document is locked and cannot be replaced.</p>
              ) : (
              <div className="mt-3">
                <input
                  id={`file-${key}`}
                  type="file"
                  accept="application/pdf,image/jpeg,image/png"
                  className="sr-only"
                  disabled={busy !== null || u?.locked}
                  onChange={(e) => {
                    upload(key, e.target.files?.[0]);
                    e.target.value = "";
                  }}
                />
                <label
                  htmlFor={`file-${key}`}
                  className={cx(
                    "inline-flex min-h-10 cursor-pointer items-center justify-center gap-2 rounded-md px-4 text-sm font-semibold focus-within:outline",
                    u && u.admin_review_status !== "REJECTED" ? "border border-rule-strong bg-surface text-ink" : "bg-ink text-white",
                    busy !== null && "pointer-events-none opacity-60",
                  )}
                >
                  {busy === key && <span className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-current border-t-transparent" aria-hidden />}
                  {busy === key ? "Checking the scan" : u?.admin_review_status === "REJECTED" ? "Re-upload Document" : u ? "Replace file" : "Choose file"}
                </label>
              </div>
              )}
            </li>
          );
        })}
      </ul>

      <section className="mt-6 rounded-lg border border-rule bg-surface p-4">
        <label className="flex items-start gap-2 text-sm">
          <input type="checkbox" className="mt-0.5 h-4 w-4 shrink-0" checked={consent} disabled={busy !== null} onChange={(e) => { setConsent(e.target.checked); setShareMsg(null); }} />
          <span>I hereby declare that all documents uploaded by me are authentic, true copies of the originals, and have not been altered. I explicitly consent to the collection, storage, and AI-powered automated extraction as well as manual verification of my personal, academic, and category documents for admission processing.</span>
        </label>
        {shareMsg && <p role={shareMsg.tone === "error" ? "alert" : "status"} className={cx("mt-2 text-sm font-semibold", shareMsg.tone === "error" ? "text-seal" : "text-stamp")}>{shareMsg.text}</p>}
        {!consent && !shareMsg && <p className="mt-2 text-xs text-muted">Tick the declaration above to enable Share Documents.</p>}
        {data.unshared > 0 && !shareMsg && <p className="mt-2 text-sm text-amber">{data.unshared} uploaded {data.unshared === 1 ? "document is" : "documents are"} not shared with the Admission Office yet.</p>}
        <button
          type="button"
          onClick={share}
          disabled={!consent || busy !== null || data.slots.every((s) => !s.upload)}
          className="mt-3 inline-flex min-h-10 items-center justify-center rounded-md bg-ink px-4 text-sm font-semibold text-white disabled:opacity-60"
        >
          {busy === "share" ? "Sharing" : "Share Documents"}
        </button>
      </section>
    </StudentFrame>
  );
}
