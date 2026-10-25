import { cx } from "./ui";
import type { Doc, DocStatus, MatrixRow, MatrixStatus } from "@/lib/api";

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
