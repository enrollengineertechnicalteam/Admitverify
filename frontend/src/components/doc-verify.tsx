"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useAdmin } from "./admin-shell";
import { DocBadge, Flags, Matrix, OptionalTag, PendingSummary, QualityWarning, ReviewBadge } from "./doc-ui";
import { Button, Notice, Spinner } from "./ui";
import { ApiError, POLL, type Doc, type ReviewState, type Slot } from "@/lib/api";
import { fmtDateTime } from "@/lib/format";

const DECL_ERROR = "Please check the declaration box above to confirm manual verification before approving the final document.";

type Step = "extract-ai" | "verify-rules";
const STEP_LABEL: Record<Step, string> = {
  "extract-ai": "Extract data",
  "verify-rules": "Verify",
};

/** Admin document panel: preview, Button A (extract) and Button B (verify), for one document or all. */
export function DocVerify({ studentId, onChange }: { studentId: string; onChange?: () => void }) {
  const { call } = useAdmin();
  const [docs, setDocs] = useState<Doc[] | null>(null);
  const [slots, setSlots] = useState<Slot[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null); // "<step>:<uploadId|all>"
  const [preview, setPreview] = useState<Doc | null>(null);
  const [rejecting, setRejecting] = useState<string | null>(null); // upload id whose reject form is open
  const [reason, setReason] = useState("");
  const [formError, setFormError] = useState<string | null>(null);
  const [state, setState] = useState<ReviewState | null>(null);
  const [declared, setDeclared] = useState(false);
  const [declError, setDeclError] = useState<string | null>(null);
  const [previewFailed, setPreviewFailed] = useState(false);
  const loadFailed = useRef(false);

  const load = useCallback((background = false) => Promise.all([call<Doc[]>(`/admin/students/${studentId}/documents`, background ? POLL : undefined), call<Slot[]>(`/admin/students/${studentId}/checklist`, background ? POLL : undefined), call<ReviewState>(`/admin/students/${studentId}/review-state`, background ? POLL : undefined)]).then(([d, s, st]) => {
    setDocs(d);
    setSlots(s);
    setState(st);
    if (loadFailed.current) {
      loadFailed.current = false;
      setError(null); // a load error clears itself once a later load works
    }
  }).catch((e) => {
    loadFailed.current = true;
    setError(e instanceof ApiError ? e.message : "Could not load documents.");
  }), [call, studentId]);

  /** Fetches with the session cookie and saves the file; a failure shows here instead of navigating to raw JSON. */
  async function download(url: string, key: string) {
    setBusy(key);
    setError(null);
    try {
      const r = await fetch(url, { credentials: "include" });
      if (!r.ok) {
        const body = await r.json().catch(() => null);
        throw new Error(typeof body?.detail === "string" ? body.detail : `Download failed (${r.status}).`);
      }
      const name = /filename="?([^";]+)"?/.exec(r.headers.get("Content-Disposition") ?? "")?.[1] ?? "document";
      const href = URL.createObjectURL(await r.blob());
      const a = document.createElement("a");
      a.href = href;
      a.download = name;
      a.click();
      URL.revokeObjectURL(href);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Download failed.");
    } finally {
      setBusy(null);
    }
  }

  useEffect(() => {
    load();
    // Pick up uploads the student makes in the other tab.
    const id = setInterval(() => document.visibilityState === "visible" && !busy && load(true), 5000);
    return () => clearInterval(id);
  }, [load, busy]);

  useEffect(() => {
    if (!preview) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setPreview(null);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [preview]);

  async function run(step: Step, uploadId?: string) {
    setBusy(`${step}:${uploadId ?? "all"}`);
    setError(null);
    try {
      setDocs(await call<Doc[]>(`/admin/students/${studentId}/${step}${uploadId ? `?upload_id=${uploadId}` : ""}`, { method: "POST" }));
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not reach the server.");
    } finally {
      setBusy(null);
    }
  }

  async function review(d: Doc, action: "APPROVE" | "REJECT") {
    const isDeclared = declared || !!state?.counsellor_declaration_at;
    const othersPending = slots?.some((x) => x.required && x.upload?.id !== d.id && !(x.upload?.admin_review_status === "APPROVED" || x.upload?.status === "verified"));
    if (action === "APPROVE" && !isDeclared && slots && d.required && !othersPending) {
      setDeclError(DECL_ERROR);
      return;
    }
    setBusy(`review:${d.id}`);
    setError(null);
    setFormError(null);
    setDeclError(null);
    try {
      setDocs(await call<Doc[]>(`/admin/students/${studentId}/uploads/${d.id}/review`, { method: "POST", json: { action, query_reason: action === "REJECT" ? reason : null, counsellor_declaration_accepted: action === "APPROVE" && declared } }));
      load(true);
      setRejecting(null);
      setReason("");
      onChange?.();
    } catch (e) {
      const msg = e instanceof ApiError ? e.fields.query_reason ?? e.message : "Could not reach the server.";
      action === "REJECT" ? setFormError(msg) : msg === DECL_ERROR ? setDeclError(msg) : setError(msg);
    } finally {
      setBusy(null);
    }
  }

  const stepButtons = (uploadId?: string, small = false) =>
    (Object.keys(STEP_LABEL) as Step[]).map((step) => (
      <Button
        key={step}
        variant={step === "extract-ai" ? "primary" : "secondary"}
        className={small ? "min-h-8 px-3 text-xs" : undefined}
        title={uploadId ? "Runs on this document only" : "Runs on every uploaded document"}
        busy={busy === `${step}:${uploadId ?? "all"}`}
        disabled={!!busy}
        onClick={() => run(step, uploadId)}
      >
        {STEP_LABEL[step]}
      </Button>
    ));

  return (
    <section className="rounded-lg border border-rule bg-surface">
      <div className="flex flex-col gap-3 border-b border-rule px-5 py-3 sm:flex-row sm:items-center sm:justify-between">
        <h2 className="font-semibold">Documents</h2>
        {docs && docs.length > 0 && (
          <div className="flex flex-wrap gap-2">
            {stepButtons()}
            <Button variant="secondary" busy={busy === "dl:all"} disabled={!!busy} onClick={() => download(`/api/v1/admin/students/${studentId}/uploads/download-all-pdf`, "dl:all")}>
              Download All Documents (PDF)
            </Button>
          </div>
        )}
      </div>
      {state && state.unshared > 0 && (
        <div className="px-5 pt-4">
          <Notice tone="warning">Student has not shared their latest uploaded documents yet (awaiting student consent &amp; Share Documents action).</Notice>
        </div>
      )}
      {docs && docs.length > 0 && (
        <div className="border-b border-rule px-5 py-3">
          <label className="flex items-start gap-2 text-sm">
            <input type="checkbox" className="mt-0.5 h-4 w-4 shrink-0" checked={declared || !!state?.counsellor_declaration_at} disabled={!!state?.counsellor_declaration_at} onChange={(e) => { setDeclared(e.target.checked); setDeclError(null); }} />
            <span>I hereby confirm that I have manually inspected and cross-verified all uploaded documents against the student&apos;s registered details, and I take responsibility for the accuracy of this verification.</span>
          </label>
          {declError && <p role="alert" className="mt-1 text-sm font-semibold text-seal">{declError}</p>}
        </div>
      )}
      {slots && <PendingSummary slots={slots} />}
      {error && (
        <div className="px-5 pt-4">
          <Notice>{error}</Notice>
        </div>
      )}
      {!docs && !error && <div className="px-5"><Spinner label="Loading documents" /></div>}
      {docs && docs.length === 0 && <p className="px-5 py-4 text-sm text-muted">The student has not uploaded anything yet. Copy the upload link and open it in another tab to act as the student.</p>}
      {docs && docs.length > 0 && (
        <ul className="grid gap-4 p-5 lg:grid-cols-2">
          {docs.map((d) => (
            <li key={d.id} className="space-y-3 rounded-lg border border-rule p-4">
              <div className="flex items-start justify-between gap-2">
                <div className="min-w-0">
                  <div className="font-semibold">
                    {d.label}
                    <OptionalTag doc={d} />
                  </div>
                  <QualityWarning doc={d} />
                  <div className="truncate text-xs text-muted">
                    {d.filename} · {fmtDateTime(d.uploaded_at)}
                    {d.quality_score !== null && <> · sharpness {d.quality_score}</>}
                  </div>
                </div>
                <div className="flex flex-col items-end gap-1">
                  <DocBadge status={d.status} />
                  <ReviewBadge doc={d} admin />
                </div>
              </div>
              <Flags doc={d} />
              {d.remarks && <p className="text-sm text-seal">{d.remarks}</p>}
              <div className="flex flex-wrap gap-2">
                <Button variant="ghost" className="min-h-8 px-3 text-xs" onClick={() => { setPreviewFailed(false); setPreview(d); }}>
                  Preview
                </Button>
                <Button variant="ghost" className="min-h-8 px-3 text-xs" busy={busy === `dl:${d.id}`} disabled={!!busy} onClick={() => download(`/api/v1/admin/students/${studentId}/documents/${d.id}/download`, `dl:${d.id}`)}>
                  Download
                </Button>
                {stepButtons(d.id, true)}
              </div>
              <div className="space-y-2 border-t border-rule pt-3">
                <div className="flex flex-wrap gap-2">
                  {d.admin_review_status !== "APPROVED" && (
                    <Button variant="success" className="min-h-8 px-3 text-xs" busy={busy === `review:${d.id}` && rejecting !== d.id} disabled={!!busy} onClick={() => review(d, "APPROVE")}>
                      {d.admin_review_status === "REJECTED" || d.status === "mismatch" || d.status === "failed" ? "Approve Manually" : "Approve"}
                    </Button>
                  )}
                  {rejecting !== d.id && (
                    <Button
                      variant="seal"
                      className="min-h-8 px-3 text-xs"
                      disabled={!!busy}
                      onClick={() => {
                        setRejecting(d.id);
                        setReason(d.rejection_reason ?? "");
                        setFormError(null);
                      }}
                    >
                      {d.admin_review_status === "REJECTED" ? "Edit Query" : "Reject"}
                    </Button>
                  )}
                </div>
                {d.admin_review_status === "REJECTED" && d.rejection_reason && rejecting !== d.id && (
                  <p className="text-sm text-seal">
                    <span className="font-semibold">Query sent to student: </span>
                    {d.rejection_reason}
                  </p>
                )}
                {rejecting === d.id && (
                  <div className="space-y-2">
                    <label htmlFor={`reason-${d.id}`} className="block text-sm font-semibold">
                      Query / Rejection Reason for Student
                    </label>
                    <textarea
                      id={`reason-${d.id}`}
                      rows={3}
                      value={reason}
                      onChange={(e) => setReason(e.target.value)}
                      placeholder="e.g. Caste validity certificate is cut off at the bottom, please re-upload a clear scan"
                      className="block w-full rounded-md border border-rule-strong bg-surface px-3 py-2 text-sm focus:border-ink focus:outline-none focus:ring-2 focus:ring-ink/20"
                      autoFocus
                    />
                    {formError && <p className="text-sm text-seal">{formError}</p>}
                    <div className="flex flex-wrap gap-2">
                      <Button variant="seal" className="min-h-8 px-3 text-xs" busy={busy === `review:${d.id}`} disabled={!!busy || !reason.trim()} onClick={() => review(d, "REJECT")}>
                        Confirm Reject &amp; Send Query
                      </Button>
                      <Button variant="ghost" className="min-h-8 px-3 text-xs" disabled={!!busy} onClick={() => setRejecting(null)}>
                        Cancel
                      </Button>
                    </div>
                  </div>
                )}
              </div>
              {d.extracted && (
                <details open>
                  <summary className="cursor-pointer text-sm font-semibold">Extracted by Groq AI</summary>
                  <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-xs">
                    {Object.entries(d.extracted).map(([k, v]) => (
                      <div key={k} className="contents">
                        <dt className="text-muted">{k}</dt>
                        <dd className="break-words font-mono">{v === null ? "null" : String(v)}</dd>
                      </div>
                    ))}
                  </dl>
                </details>
              )}
              {d.matrix.length > 0 && (
                <div>
                  <div className="mb-1 text-sm font-semibold">Verification matrix</div>
                  <Matrix rows={d.matrix} />
                </div>
              )}
            </li>
          ))}
        </ul>
      )}

      {preview && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4" onClick={() => setPreview(null)}>
          <div role="dialog" aria-modal="true" aria-label={`Preview of ${preview.label}`} className="flex max-h-full w-full max-w-4xl flex-col overflow-hidden rounded-lg bg-surface" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center justify-between border-b border-rule px-4 py-2">
              <div className="font-semibold">
                {preview.label} <span className="text-xs font-normal text-muted">{preview.filename}</span>
                {preview.pages > 1 && <span className="ml-2 rounded bg-amber-soft px-1.5 py-0.5 text-xs font-semibold text-amber">Page 1 of {preview.pages}: only the first page is checked</span>}
              </div>
              <Button variant="ghost" className="min-h-8" onClick={() => setPreview(null)} autoFocus>
                Close
              </Button>
            </div>
            <div className="overflow-auto bg-paper p-2">
              {/* eslint-disable-next-line @next/next/no-img-element */}
              {previewFailed ? (
                <p className="p-6 text-center text-sm text-seal">The preview could not be loaded. The file may be missing; ask the student to upload it again.</p>
              ) : (
                <img src={`/api/v1/admin/students/${studentId}/documents/${preview.id}/file`} alt={preview.label} className="mx-auto h-auto max-w-full" onError={() => setPreviewFailed(true)} />
              )}
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
