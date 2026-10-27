"use client";

import { useCallback, useEffect, useState } from "react";
import { useAdmin } from "@/components/admin-shell";
import { Button, Field, Input, Notice, PageHeader, Spinner } from "@/components/ui";
import { ApiError, type Year } from "@/lib/api";

/** Super Admin Power: the academic years that the registration form and the dashboard filter offer. */
export default function SuperAdminPowerPage() {
  const { user, call } = useAdmin();
  const [years, setYears] = useState<Year[] | null>(null);
  const [label, setLabel] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [confirming, setConfirming] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [fieldError, setFieldError] = useState<string | null>(null);
  const [flash, setFlash] = useState<string | null>(null);

  const load = useCallback(() => call<Year[]>("/admission-years").then(setYears).catch((e) => setError(e instanceof ApiError ? e.message : "Could not load the years.")), [call]);
  useEffect(() => {
    load();
  }, [load]);

  if (user.role !== "super_admin") return <Notice>Only a super admin can manage academic years.</Notice>;

  async function add(e: React.FormEvent) {
    e.preventDefault();
    setBusy("add");
    setError(null);
    setFieldError(null);
    setFlash(null);
    try {
      const y = await call<Year>("/admission-years", { method: "POST", json: { label: label.trim() } });
      setFlash(`${y.label} added. It now appears in the registration form and the dashboard filter.`);
      setLabel("");
      await load();
    } catch (err) {
      if (err instanceof ApiError) (err.fields.label ? setFieldError(err.fields.label) : setError(err.message));
      else setError("Could not reach the server.");
    } finally {
      setBusy(null);
    }
  }

  async function makeCurrent(y: Year) {
    setBusy(`cur:${y.id}`);
    setError(null);
    setFlash(null);
    try {
      await call(`/admission-years/${y.id}/make-current`, { method: "POST" });
      setFlash(`${y.label} is now the current academic year. New registrations default to it.`);
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not reach the server.");
    } finally {
      setBusy(null);
    }
  }

  async function remove(y: Year) {
    setBusy(`del:${y.id}`);
    setError(null);
    setFlash(null);
    try {
      await call(`/admission-years/${y.id}`, { method: "DELETE" });
      setFlash(`${y.label} deleted.`);
      setConfirming(null);
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not reach the server.");
      setConfirming(null);
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="mx-auto max-w-2xl space-y-6">
      <PageHeader title="Super Admin Power" description="Manage the academic years offered when registering students and filtering the dashboard." />
      {flash && <Notice tone="success">{flash}</Notice>}
      {error && <Notice>{error}</Notice>}

      <section className="rounded-lg border border-rule bg-surface">
        <h2 className="border-b border-rule px-5 py-3 font-semibold">Academic years</h2>
        {!years ? (
          <div className="px-5">
            <Spinner label="Loading years" />
          </div>
        ) : (
          <ul className="divide-y divide-rule">
            {years.map((y) => (
              <li key={y.id} className="flex flex-wrap items-center justify-between gap-3 px-5 py-3">
                <div>
                  <span className="font-semibold tabular">{y.label}</span>
                  {y.is_active && <span className="ml-2 rounded bg-stamp-soft px-1.5 py-0.5 text-xs font-semibold text-stamp">Current</span>}
                  <div className="text-sm text-muted">
                    {y.student_count} {y.student_count === 1 ? "student" : "students"}
                  </div>
                </div>
                {confirming === y.id ? (
                  <div className="flex items-center gap-2 text-sm">
                    <span className="text-seal">Delete {y.label}?</span>
                    <Button variant="seal" className="min-h-8 px-3 text-xs" busy={busy === `del:${y.id}`} onClick={() => remove(y)}>
                      Delete
                    </Button>
                    <Button variant="ghost" className="min-h-8 px-3 text-xs" onClick={() => setConfirming(null)}>
                      Cancel
                    </Button>
                  </div>
                ) : (
                  <div className="flex gap-2">
                    {!y.is_active && (
                      <Button variant="secondary" className="min-h-8 px-3 text-xs" busy={busy === `cur:${y.id}`} disabled={!!busy} onClick={() => makeCurrent(y)}>
                        Make Current
                      </Button>
                    )}
                    <Button variant="danger" className="min-h-8 px-3 text-xs" disabled={!!busy} onClick={() => setConfirming(y.id)}>
                      Delete
                    </Button>
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
        <p className="border-t border-rule px-5 py-3 text-xs text-muted">A year with students, the current year, or a year with configured rules cannot be deleted.</p>
      </section>

      <form onSubmit={add} className="rounded-lg border border-rule bg-surface p-5" noValidate>
        <Field label="Add an academic year" htmlFor="year-label" error={fieldError ?? undefined} hint="Format 2027-28: the start year, then the last two digits of the next year.">
          <div className="flex gap-2">
            <Input id="year-label" value={label} onChange={(e) => setLabel(e.target.value)} placeholder="2027-28" autoComplete="off" invalid={!!fieldError} className="max-w-[10rem]" />
            <Button type="submit" busy={busy === "add"} disabled={!label.trim()}>
              Add year
            </Button>
          </div>
        </Field>
      </form>
    </div>
  );
}
