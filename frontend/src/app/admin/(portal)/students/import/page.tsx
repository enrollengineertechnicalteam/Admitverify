"use client";

import Link from "next/link";
import { useRef, useState } from "react";
import { useAdmin } from "@/components/admin-shell";
import { Button, ButtonLink, cx, Notice, PageHeader } from "@/components/ui";
import { api, ApiError, type BulkResult } from "@/lib/api";

const FIELD_LABEL: Record<string, string> = {
  student_name_ssc: "Student name",
  father_name: "Father's name",
  dob: "Date of birth",
  ssc_board: "SSC board",
  hsc_board: "HSC board",
  category: "Category",
  email: "Email",
  mobile: "Mobile",
  ssc_total_marks: "SSC marks",
  hsc_total_marks: "HSC marks",
  cet_marks: "CET marks",
  jee_marks: "JEE marks",
  counsellor_email: "Counsellor",
  admission_year: "Admission year",
};

function errorsCsv(result: BulkResult): string {
  const esc = (s: string) => `"${s.replace(/"/g, '""')}"`;
  const lines = ["row,name,email,problems"];
  for (const r of result.rows.filter((r) => !r.ok)) {
    const problems = Object.entries(r.errors).map(([k, v]) => `${FIELD_LABEL[k] ?? k}: ${v}`).join("; ");
    lines.push([r.row, esc(r.name ?? ""), esc(r.email ?? ""), esc(problems)].join(","));
  }
  return lines.join("\n");
}

export default function ImportPage() {
  const { call } = useAdmin();
  const inputRef = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<BulkResult | null>(null);
  const [done, setDone] = useState<BulkResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [dragOver, setDragOver] = useState(false);

  async function send(f: File, dryRun: boolean) {
    const body = new FormData();
    body.append("file", f);
    return call<BulkResult>(`/students/bulk?dry_run=${dryRun}`, { method: "POST", body });
  }

  async function choose(f: File | undefined) {
    if (!f) return;
    setFile(f);
    setPreview(null);
    setDone(null);
    setError(null);
    if (!/\.csv$/i.test(f.name)) {
      setError("Choose a .csv file. In Excel use File → Save As → CSV UTF-8.");
      return;
    }
    setBusy(true);
    try {
      setPreview(await send(f, true));
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not reach the server.");
    } finally {
      setBusy(false);
    }
  }

  async function commit() {
    if (!file) return;
    setBusy(true);
    setError(null);
    try {
      setDone(await send(file, false));
      setPreview(null);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not reach the server.");
    } finally {
      setBusy(false);
    }
  }

  async function downloadTemplate() {
    const text = await api<string>("/students/bulk/template").catch(() => "");
    download("students-template.csv", typeof text === "string" ? text : "");
  }

  function download(name: string, text: string) {
    const url = URL.createObjectURL(new Blob(["﻿" + text], { type: "text/csv" }));
    const a = Object.assign(document.createElement("a"), { href: url, download: name });
    a.click();
    URL.revokeObjectURL(url);
  }

  const result = done ?? preview;
  const bad = result ? result.rows.filter((r) => !r.ok) : [];

  return (
    <div className="mx-auto max-w-4xl">
      <Link href="/admin" className="text-sm font-semibold text-ink hover:underline">
        Students
      </Link>
      <PageHeader
        title="Import students from CSV"
        description="We check every row first and show you the problems. Nothing is saved and no emails go out until you confirm."
        actions={
          <Button variant="secondary" onClick={downloadTemplate}>
            Download template
          </Button>
        }
      />

      {!done && (
        <div
          onDragOver={(e) => {
            e.preventDefault();
            setDragOver(true);
          }}
          onDragLeave={() => setDragOver(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDragOver(false);
            choose(e.dataTransfer.files[0]);
          }}
          className={cx(
            "rounded-lg border-2 border-dashed bg-surface px-6 py-10 text-center transition-colors",
            dragOver ? "border-ink bg-ink-soft" : "border-rule-strong",
          )}
        >
          <p className="font-semibold">{file ? file.name : "Drop a CSV file here"}</p>
          <p className="mt-1 text-sm text-muted">
            Download the template for the columns. Student name, father’s name, date of birth, SSC and HSC board, category, Gmail address and SSC/HSC marks are required. Up to 1,000 rows.
          </p>
          <input ref={inputRef} type="file" accept=".csv,text/csv" className="sr-only" id="csv" onChange={(e) => choose(e.target.files?.[0])} />
          <Button variant="secondary" className="mt-4" busy={busy && !preview} onClick={() => inputRef.current?.click()}>
            {file ? "Choose a different file" : "Choose file"}
          </Button>
        </div>
      )}

      {error && <div className="mt-4"><Notice>{error}</Notice></div>}

      {result && (
        <section className="mt-6 space-y-4" aria-live="polite">
          {done ? (
            <Notice tone="success">
              Registered {done.created} {done.created === 1 ? "student" : "students"} and emailed their links.
              {bad.length > 0 && ` ${bad.length} ${bad.length === 1 ? "row was" : "rows were"} skipped — fix them and import again.`}
            </Notice>
          ) : (
            <div className="flex flex-col gap-3 rounded-lg border border-rule bg-surface p-4 sm:flex-row sm:items-center sm:justify-between">
              <p className="text-[15px]">
                <span className="font-semibold tabular">{result.valid_rows}</span> of <span className="tabular">{result.total_rows}</span> rows are ready.
                {bad.length > 0 && <span className="text-seal"> {bad.length} need fixing and will be skipped.</span>}
              </p>
              <Button onClick={commit} busy={busy} disabled={result.valid_rows === 0}>
                Register {result.valid_rows} and email links
              </Button>
            </div>
          )}

          {bad.length > 0 && (
            <div className="overflow-hidden rounded-lg border border-rule bg-surface">
              <div className="flex items-center justify-between border-b border-rule px-4 py-2.5">
                <h2 className="text-sm font-semibold">Rows with problems</h2>
                <button className="text-sm font-semibold text-ink hover:underline" onClick={() => download("import-problems.csv", errorsCsv(result))}>
                  Download problem rows
                </button>
              </div>
              <table className="w-full text-left text-sm">
                <thead className="bg-paper text-xs text-muted">
                  <tr>
                    <th className="w-16 px-4 py-2 font-semibold">Row</th>
                    <th className="px-4 py-2 font-semibold">Student</th>
                    <th className="px-4 py-2 font-semibold">What to fix</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-rule">
                  {bad.map((r) => (
                    <tr key={r.row} className="align-top">
                      <td className="px-4 py-2.5 tabular text-muted">{r.row}</td>
                      <td className="px-4 py-2.5">
                        <div className="font-semibold">{r.name || "—"}</div>
                        <div className="text-xs text-muted">{r.email}</div>
                      </td>
                      <td className="px-4 py-2.5">
                        <ul className="space-y-0.5">
                          {Object.entries(r.errors).map(([k, v]) => (
                            <li key={k}>
                              <span className="font-semibold">{FIELD_LABEL[k] ?? k}:</span> <span className="text-seal">{v}</span>
                            </li>
                          ))}
                        </ul>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {done && (
            <div className="flex gap-2">
              <ButtonLink href="/admin?status=invited">See invited students</ButtonLink>
              <Button variant="secondary" onClick={() => { setDone(null); setFile(null); }}>
                Import another file
              </Button>
            </div>
          )}
        </section>
      )}
    </div>
  );
}
