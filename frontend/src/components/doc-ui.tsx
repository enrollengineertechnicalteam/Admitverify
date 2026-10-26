import { cx } from "./ui";
import type { Doc, DocStatus, MatrixRow, MatrixStatus, Slot } from "@/lib/api";

export const DOC_STATUS_LABEL: Record<DocStatus, string> = {
  uploaded: "Uploaded",
  extracted: "AI Extracted",
  verified: "Verified (Pass)",
  mismatch: "Mismatch Found",
  failed: "Extraction failed",
};

const docTone: Record<DocStatus, string> = {
  uploaded: "text-ink border-ink/30 bg-ink-soft",
  extracted: "text-amber border-amber/30 bg-amber-soft",
  verified: "text-stamp border-stamp/30 bg-stamp-soft",
  mismatch: "text-seal border-seal/40 bg-seal-soft",
  failed: "text-seal border-seal/40 bg-seal-soft",
};

export function DocBadge({ status }: { status: DocStatus }) {
  return <span className={cx("inline-flex whitespace-nowrap rounded border px-2 py-0.5 text-xs font-semibold", docTone[status])}>{DOC_STATUS_LABEL[status]}</span>;
}

const matrixTone: Record<MatrixStatus, string> = {
  MATCH: "bg-stamp-soft text-stamp",
  FUZZY_MATCH: "bg-amber-soft text-amber",
  MISMATCH: "bg-seal-soft text-seal",
  MISSING: "bg-ink-soft text-muted",
};

export function Matrix({ rows }: { rows: MatrixRow[] }) {
  if (rows.length === 0) return null;
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[420px] text-left text-xs">
        <thead className="text-muted">
          <tr>
            <th className="py-1 pr-2 font-semibold">Field</th>
            <th className="py-1 pr-2 font-semibold">Registered</th>
            <th className="py-1 pr-2 font-semibold">In document</th>
            <th className="py-1 font-semibold">Result</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-rule">
          {rows.map((r) => (
            <tr key={r.field}>
              <td className="py-1.5 pr-2 font-semibold">{r.label}</td>
              <td className="py-1.5 pr-2 break-words">{r.registered ?? "—"}</td>
              <td className="py-1.5 pr-2 break-words">{r.extracted ?? "—"}</td>
              <td className="py-1.5">
                <span className={cx("rounded px-1.5 py-0.5 font-semibold", matrixTone[r.status])}>{r.status.replace("_", " ")}</span>
                {r.score !== null && r.status !== "MATCH" && r.status !== "MISSING" && <span className="ml-1 text-muted">{r.score}%</span>}
                {r.remark && <div className="mt-0.5 text-muted">{r.remark}</div>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** What the student still has to upload, from their category and quotas (admin view). */
export function PendingSummary({ slots }: { slots: Slot[] }) {
  const required = slots.filter((s) => s.required);
  const missingRequired = required.filter((s) => !s.upload);
  const missingOptional = slots.filter((s) => !s.required && !s.upload);
  return (
    <div className="border-b border-rule px-5 py-3 text-sm" aria-label="Pending documents">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="font-semibold">Pending / Awaiting Upload</span>
        <span className="text-muted">
          {required.length - missingRequired.length} of {required.length} required uploaded
        </span>
      </div>
      {missingRequired.length === 0 ? (
        <p className="mt-1.5 font-semibold text-stamp">All required documents are uploaded.</p>
      ) : (
        <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
          <span className="text-muted">Required:</span>
          {missingRequired.map((s) => (
            <span key={s.key} className="rounded border border-seal/30 bg-seal-soft px-2 py-0.5 text-xs font-semibold text-seal">
              {s.label}
            </span>
          ))}
        </div>
      )}
      {missingOptional.length > 0 && (
        <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
          <span className="text-muted">Optional:</span>
          {missingOptional.map((s) => (
            <span key={s.key} className="rounded border border-rule-strong px-2 py-0.5 text-xs font-semibold text-muted">
              {s.label}
            </span>
          ))}
        </div>
      )}
    </div>
  );
}

/** Marks a document the student only has to upload when it applies (e.g. a gap certificate). */
export function OptionalTag({ doc }: { doc: { required: boolean } }) {
  if (doc.required) return null;
  return <span className="ml-2 rounded border border-rule-strong px-1.5 py-0.5 align-middle text-[11px] font-semibold text-muted">Optional</span>;
}

/** The admin's manual decision. The student sees plain wording; the admin sees who decided it was manual. */
export function ReviewBadge({ doc, admin }: { doc: Doc; admin?: boolean }) {
  if (doc.admin_review_status === "PENDING") return null;
  const approved = doc.admin_review_status === "APPROVED";
  return (
    <span className={cx("inline-flex whitespace-nowrap rounded border px-2 py-0.5 text-xs font-semibold", approved ? "border-stamp bg-stamp text-white" : "border-seal bg-seal text-white")}>
      {approved ? (admin ? "Approved (Manual)" : "Approved") : admin ? "Rejected" : "Rejected — Query Raised"}
    </span>
  );
}

/** A manual decision replaces the AI/rules status for the student; the admin keeps both. */
export function DocStateBadge({ doc }: { doc: Doc }) {
  return doc.admin_review_status === "PENDING" ? <DocBadge status={doc.status} /> : <ReviewBadge doc={doc} />;
}

/** The query the admin sent when rejecting, highlighted under the document row. */
export function QueryAlert({ doc }: { doc: Doc }) {
  if (doc.admin_review_status !== "REJECTED" || !doc.rejection_reason) return null;
  return (
    <div role="alert" className="mt-3 rounded-md border border-seal/40 bg-seal-soft px-3 py-2 text-sm text-seal">
      <span className="font-semibold">Admin Query: </span>
      {doc.rejection_reason}
    </div>
  );
}

/** Shown right under the document name when the scan is very blurry or the AI could not read it. */
export function QualityWarning({ doc }: { doc: Doc }) {
  if (!doc.quality_warning) return null;
  return (
    <p role="alert" className="mt-0.5 text-sm font-semibold text-amber">
      {doc.quality_warning}
    </p>
  );
}

export function Flags({ doc }: { doc: Doc }) {
  if (doc.flags.length === 0) return null;
  return (
    <div className="flex flex-wrap gap-1">
      {doc.flags.map((f) => (
        <span key={f} className="rounded bg-seal px-1.5 py-0.5 text-[11px] font-bold text-white">
          {f}
        </span>
      ))}
    </div>
  );
}
