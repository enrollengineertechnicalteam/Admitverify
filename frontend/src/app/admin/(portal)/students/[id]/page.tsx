"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { useParams } from "next/navigation";
import { useAdmin } from "@/components/admin-shell";
import { CopyLinkButton } from "@/components/copy-link";
import { DocVerify } from "@/components/doc-verify";
import { SendLinkButton } from "@/components/send-link";
import { StudentForm, toPayload, valuesFromStudent } from "@/components/student-form";
import { Button, cx, Notice, Spinner, StatusBadge } from "@/components/ui";
import { ApiError, INVITE_LABEL, STATUS_LABEL, STATUS_ORDER, type Activity, type StudentDetail } from "@/lib/api";
import { fmtDate, fmtDateTime, fmtMobile, relative } from "@/lib/format";

const ACTION_TEXT: Record<string, string> = {
  "student.registered": "Registered",
  "student.updated": "Details changed",
  "student.bulk_registered": "Registered by CSV import",
  "invite.sent": "Upload link emailed",
  "invite.resent": "New upload link emailed",
  "invite.revoked": "Upload link cancelled",
  "invite.opened": "Opened the upload link",
  "otp.sent": "Sign-in code emailed",
  "otp.failed": "Entered a wrong sign-in code",
  "otp.verified": "Signed in with the code",
  "invite.emailed": "Upload link re-emailed",
  "email.failed": "Email could not be sent",
  "document.uploaded": "Uploaded a document",
  "document.extracted": "AI extraction run",
  "document.verified": "Rule verification run",
  "document.approved": "Document approved",
  "document.rejected": "Document rejected, query sent to the student",
};

function describe(a: Activity) {
  const base = ACTION_TEXT[a.action] ?? a.action;
  if (a.action === "student.updated" && a.detail_json) return `${base}: ${Object.keys(a.detail_json).join(", ")}`;
  return base;
}

export default function StudentPage() {
  const { id } = useParams<{ id: string }>();
  const { call } = useAdmin();
  const [d, setD] = useState<StudentDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [flash, setFlash] = useState<string | null>(null);
  const [busy, setBusy] = useState<"resend" | "revoke" | null>(null);
  const [editing, setEditing] = useState(false);
  const [confirmRevoke, setConfirmRevoke] = useState(false);

  const load = useCallback(() => call<StudentDetail>(`/students/${id}`).then(setD).catch((e) => setError(e instanceof ApiError ? e.message : "Could not load.")), [call, id]);
  useEffect(() => {
    load();
  }, [load]);

  async function act(kind: "resend" | "revoke") {
    setBusy(kind);
    setFlash(null);
    setError(null);
    try {
      await call(kind === "resend" ? `/students/${id}/invite` : `/students/${id}/invite/revoke`, { method: "POST" });
      setFlash(kind === "resend" ? `New link emailed to ${d?.student.email}. The previous link no longer works.` : "Link cancelled. The student can’t sign in until you send a new one.");
      setConfirmRevoke(false);
      await load();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not reach the server.");
    } finally {
      setBusy(null);
    }
  }

  if (error && !d) return <Notice>{error}</Notice>;
  if (!d) return <Spinner />;
  const s = d.student;
  const invite = d.invites[0];
  const live = invite && (invite.state === "active" || invite.state === "opened");
  const reached = STATUS_ORDER.indexOf(s.status);
  const editable = !["reviewed", "report_ready"].includes(s.status);

  return (
    <div className="space-y-6">
      <div>
        <Link href="/admin" className="text-sm font-semibold text-ink hover:underline">
          Students
        </Link>
        <div className="mt-2 flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
          <div>
            <h1 className="text-2xl font-bold tracking-tight">{s.name}</h1>
            <p className="mt-0.5 text-[15px] text-muted tabular">
              {s.registration_id}, {s.year_label} admission
            </p>
          </div>
          <span className={cx("stamp self-start text-base", s.status === "link_opened" || s.status === "report_ready" ? "text-stamp" : s.status === "needs_reupload" ? "text-seal" : "text-ink")}>
            {STATUS_LABEL[s.status]}
          </span>
        </div>
      </div>

      {flash && <Notice tone="success">{flash}</Notice>}
      {error && <Notice>{error}</Notice>}

      {/* Progress through the pipeline */}
      <ol className="flex flex-wrap gap-x-1 gap-y-2 text-xs" aria-label="Progress">
        {STATUS_ORDER.map((st, i) => (
          <li key={st} className="flex items-center gap-1">
            <span
              className={cx(
                "rounded-full border px-2.5 py-1 font-semibold",
                i < reached ? "border-ink/30 bg-ink-soft text-ink" : i === reached ? "border-ink bg-ink text-white" : "border-rule text-muted",
              )}
              aria-current={i === reached ? "step" : undefined}
            >
              {STATUS_LABEL[st]}
            </span>
            {i < STATUS_ORDER.length - 1 && <span aria-hidden className="h-px w-3 bg-rule-strong" />}
          </li>
        ))}
      </ol>

      <div className="grid gap-6 lg:grid-cols-[1fr_360px]">
        <div className="space-y-6">
          <section className="rounded-lg border border-rule bg-surface">
            <div className="flex items-center justify-between border-b border-rule px-5 py-3">
              <h2 className="font-semibold">Registration details</h2>
              <div className="flex flex-wrap items-center gap-3">
                <SendLinkButton
                  studentId={s.id}
                  resend={d.emails.some((m) => m.kind === "invite")}
                  onResult={(r) => {
                    if (r.ok) {
                      setFlash(r.message);
                      setError(null);
                    } else {
                      setError(r.message);
                      setFlash(null);
                    }
                    load();
                  }}
                />
                <CopyLinkButton studentId={s.id} onError={setError} />
                {editable && !editing && (
                  <button className="text-sm font-semibold text-ink hover:underline" onClick={() => setEditing(true)}>
                    Edit
                  </button>
                )}
              </div>
            </div>
            {editing ? (
              <div className="p-5">
                <StudentForm
                  showYear={false}
                  counsellorName={s.counsellor.name}
                  initial={valuesFromStudent(s)}
                  submitLabel="Save changes"
                  onSubmit={async (v) => {
                    const before = s.email;
                    await call(`/students/${id}`, { method: "PATCH", json: toPayload(v) });
                    setEditing(false);
                    setFlash(v.email.trim().toLowerCase() !== before ? "Saved. The email changed — send a new link so it reaches the new address." : "Saved.");
                    await load();
                  }}
                />
                <button className="mt-3 text-sm text-muted hover:underline" onClick={() => setEditing(false)}>
                  Cancel
                </button>
              </div>
            ) : (
              <dl className="grid gap-x-6 gap-y-4 p-5 text-[15px] sm:grid-cols-2">
                {(
                  [
                    ["Father's name", s.father_name],
                    ["Date of birth", fmtDate(s.dob)],
                    ["SSC board", s.ssc_board],
                    ["HSC board", s.hsc_board],
                    ["Category", s.category],
                    ["Quotas", [s.defence_quota && "Defence", s.pwd_quota && "PWD"].filter(Boolean).join(", ") || "None"],
                    ["Email", s.email],
                    ["Mobile", fmtMobile(s.mobile)],
                    ["SSC marks", s.ssc_total_marks],
                    ["HSC marks", s.hsc_total_marks],
                    ["CET marks", s.cet_marks],
                    ["JEE marks", s.jee_marks],
                    ["Counsellor", s.counsellor.name],
                    ["Registered", fmtDateTime(s.created_at)],
                  ] as [string, string | number | null][]
                ).map(([k, v]) => (
                  <div key={k}>
                    <dt className="text-sm text-muted">{k}</dt>
                    <dd className="break-words">{v ?? "—"}</dd>
                  </div>
                ))}
              </dl>
            )}
          </section>

          <DocVerify studentId={s.id} onChange={load} />

          <section className="rounded-lg border border-rule bg-surface">
            <h2 className="border-b border-rule px-5 py-3 font-semibold">Activity</h2>
            {d.activity.length === 0 ? (
              <p className="px-5 py-4 text-sm text-muted">Nothing yet.</p>
            ) : (
              <ol className="divide-y divide-rule">
                {d.activity.map((a) => (
                  <li key={a.id} className="flex items-start justify-between gap-4 px-5 py-3 text-sm">
                    <div>
                      <div className={cx(a.action === "otp.failed" && "text-amber")}>{describe(a)}</div>
                      <div className="text-xs text-muted">{a.actor_type === "student" ? "Student" : a.actor_name ?? "System"}</div>
                    </div>
                    <time className="shrink-0 text-xs text-muted" dateTime={a.at} title={fmtDateTime(a.at)}>
                      {relative(a.at)}
                    </time>
                  </li>
                ))}
              </ol>
            )}
          </section>
        </div>

        <aside className="space-y-6">
          <section className="rounded-lg border border-rule bg-surface p-5">
            <h2 className="font-semibold">Upload link</h2>
            {invite ? (
              <>
                <p className={cx("mt-1 text-[15px]", invite.state === "expired" || invite.state === "revoked" ? "text-seal" : invite.state === "used" ? "text-stamp" : "text-text")}>
                  {INVITE_LABEL[invite.state]}
                </p>
                <dl className="mt-3 space-y-1.5 text-sm">
                  <div className="flex justify-between gap-2">
                    <dt className="text-muted">Sent</dt>
                    <dd>{fmtDateTime(invite.created_at)}</dd>
                  </div>
                  <div className="flex justify-between gap-2">
                    <dt className="text-muted">Opened</dt>
                    <dd>{fmtDateTime(invite.opened_at)}</dd>
                  </div>
                  <div className="flex justify-between gap-2">
                    <dt className="text-muted">Signed in</dt>
                    <dd>{fmtDateTime(invite.used_at)}</dd>
                  </div>
                  <div className="flex justify-between gap-2">
                    <dt className="text-muted">{invite.revoked_at ? "Cancelled" : "Works until"}</dt>
                    <dd>{fmtDateTime(invite.revoked_at ?? invite.expires_at)}</dd>
                  </div>
                </dl>
              </>
            ) : (
              <p className="mt-1 text-sm text-muted">No link sent yet.</p>
            )}
            <div className="mt-4 flex flex-col gap-2">
              <Button variant={live ? "secondary" : "primary"} busy={busy === "resend"} onClick={() => act("resend")}>
                {invite ? "Send a new link" : "Send link"}
              </Button>
              {live &&
                (confirmRevoke ? (
                  <div className="rounded-md border border-seal/30 bg-seal-soft p-3 text-sm">
                    <p className="text-seal">The student won’t be able to sign in until you send a new link.</p>
                    <div className="mt-2 flex gap-2">
                      <Button variant="danger" busy={busy === "revoke"} onClick={() => act("revoke")}>
                        Cancel link
                      </Button>
                      <Button variant="ghost" onClick={() => setConfirmRevoke(false)}>
                        Keep it
                      </Button>
                    </div>
                  </div>
                ) : (
                  <Button variant="ghost" onClick={() => setConfirmRevoke(true)}>
                    Cancel link
                  </Button>
                ))}
            </div>
            {invite?.state === "used" && <p className="mt-3 text-xs text-muted">Links work once. If the student needs to sign in again on another device, send a new link.</p>}
          </section>

          <section className="rounded-lg border border-rule bg-surface">
            <h2 className="border-b border-rule px-5 py-3 font-semibold">Emails</h2>
            {d.emails.length === 0 ? (
              <p className="px-5 py-4 text-sm text-muted">No emails sent.</p>
            ) : (
              <ul className="divide-y divide-rule">
                {d.emails.map((m) => (
                  <li key={m.id} className="px-5 py-3 text-sm">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-semibold">{m.kind === "invite" ? "Upload link" : "Sign-in code"}</span>
                      <span
                        className={cx(
                          "rounded px-1.5 py-0.5 text-xs font-semibold",
                          m.status === "failed" || m.status === "bounced" ? "bg-seal-soft text-seal" : m.status === "opened" ? "bg-stamp-soft text-stamp" : m.status === "queued" ? "bg-amber-soft text-amber" : "bg-ink-soft text-ink",
                        )}
                      >
                        {m.status[0].toUpperCase() + m.status.slice(1)}
                      </span>
                    </div>
                    <div className="mt-0.5 text-xs text-muted">{fmtDateTime(m.created_at)}</div>
                    {m.error && <div className="mt-1 text-xs text-seal">{m.error}</div>}
                  </li>
                ))}
              </ul>
            )}
          </section>
        </aside>
      </div>
    </div>
  );
}
