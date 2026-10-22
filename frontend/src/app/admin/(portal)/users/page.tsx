"use client";

import { useCallback, useEffect, useState } from "react";
import { useAdmin } from "@/components/admin-shell";
import { Button, cx, Field, Input, Notice, PageHeader, Select, Spinner } from "@/components/ui";
import { ApiError, type User } from "@/lib/api";
import { fmtDateTime } from "@/lib/format";

export default function UsersPage() {
  const { user: me, call } = useAdmin();
  const [users, setUsers] = useState<User[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [flash, setFlash] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [form, setForm] = useState({ name: "", email: "", password: "", role: "counsellor" });
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState<string | null>(null);

  const load = useCallback(() => call<User[]>("/users").then(setUsers).catch((e) => setError(e instanceof ApiError ? e.message : "Could not load.")), [call]);
  useEffect(() => {
    load();
  }, [load]);

  if (me.role !== "super_admin") return <Notice>Only a super admin can manage the team.</Notice>;

  async function add(e: React.FormEvent) {
    e.preventDefault();
    setBusy("add");
    setFieldErrors({});
    try {
      await call("/users", { method: "POST", json: form });
      setFlash(`Added ${form.name}. Share the temporary password with them privately; they set up their authenticator app at first sign-in.`);
      setForm({ name: "", email: "", password: "", role: "counsellor" });
      setAdding(false);
      await load();
    } catch (err) {
      if (err instanceof ApiError) setFieldErrors(Object.keys(err.fields).length ? err.fields : { _: err.message });
    } finally {
      setBusy(null);
    }
  }

  async function patch(u: User, body: Record<string, unknown>, msg: string) {
    setBusy(u.id);
    setError(null);
    try {
      await call(`/users/${u.id}`, { method: "PATCH", json: body });
      setFlash(msg);
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not reach the server.");
    } finally {
      setBusy(null);
    }
  }

  return (
    <>
      <PageHeader
        title="Team"
        description="Counsellors see and register only the students assigned to them. Super admins see everyone and manage this list."
        actions={!adding && <Button onClick={() => setAdding(true)}>Add team member</Button>}
      />
      {flash && <div className="mb-4"><Notice tone="success">{flash}</Notice></div>}
      {error && <div className="mb-4"><Notice>{error}</Notice></div>}

      {adding && (
        <form onSubmit={add} noValidate className="mb-6 space-y-4 rounded-lg border border-rule bg-surface p-5">
          <h2 className="font-semibold">New team member</h2>
          {fieldErrors._ && <Notice>{fieldErrors._}</Notice>}
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Name" htmlFor="u-name" error={fieldErrors.name}>
              <Input id="u-name" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} invalid={!!fieldErrors.name} />
            </Field>
            <Field label="Email" htmlFor="u-email" error={fieldErrors.email}>
              <Input id="u-email" type="email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} invalid={!!fieldErrors.email} />
            </Field>
            <Field label="Temporary password" htmlFor="u-password" error={fieldErrors.password} hint="At least 10 characters with upper- and lower-case letters and a number.">
              <Input id="u-password" type="text" autoComplete="new-password" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} invalid={!!fieldErrors.password} />
            </Field>
            <Field label="Role" htmlFor="u-role">
              <Select id="u-role" value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value })}>
                <option value="counsellor">Counsellor</option>
                <option value="super_admin">Super admin</option>
              </Select>
            </Field>
          </div>
          <div className="flex gap-2">
            <Button type="submit" busy={busy === "add"}>
              Add member
            </Button>
            <Button type="button" variant="ghost" onClick={() => setAdding(false)}>
              Cancel
            </Button>
          </div>
        </form>
      )}

      {!users ? (
        <Spinner />
      ) : (
        <div className="overflow-hidden rounded-lg border border-rule bg-surface">
          <ul className="divide-y divide-rule">
            {users.map((u) => (
              <li key={u.id} className={cx("flex flex-col gap-3 px-5 py-4 sm:flex-row sm:items-center sm:justify-between", !u.is_active && "bg-paper")}>
                <div>
                  <div className="font-semibold">
                    {u.name}
                    {u.id === me.id && <span className="ml-2 text-xs font-normal text-muted">(you)</span>}
                  </div>
                  <div className="text-sm text-muted">{u.email}</div>
                  <div className="mt-1 flex flex-wrap gap-1.5 text-xs">
                    <span className="rounded bg-ink-soft px-1.5 py-0.5 font-semibold text-ink">{u.role === "super_admin" ? "Super admin" : "Counsellor"}</span>
                    {!u.is_active && <span className="rounded bg-seal-soft px-1.5 py-0.5 font-semibold text-seal">Deactivated</span>}
                    {u.is_active && !u.totp_confirmed && <span className="rounded bg-amber-soft px-1.5 py-0.5 font-semibold text-amber">Hasn’t signed in yet</span>}
                    <span className="px-1.5 py-0.5 text-muted">Last sign-in {fmtDateTime(u.last_login_at)}</span>
                  </div>
                </div>
                {u.id !== me.id && (
                  <div className="flex gap-2">
                    {u.totp_confirmed && u.is_active && (
                      <Button variant="ghost" busy={busy === u.id} onClick={() => patch(u, { reset_2fa: true }, `${u.name} will set up their authenticator app again at next sign-in.`)}>
                        Reset 2FA
                      </Button>
                    )}
                    <Button
                      variant={u.is_active ? "danger" : "secondary"}
                      busy={busy === u.id}
                      onClick={() => patch(u, { is_active: !u.is_active }, u.is_active ? `${u.name} is deactivated and signed out.` : `${u.name} can sign in again.`)}
                    >
                      {u.is_active ? "Deactivate" : "Reactivate"}
                    </Button>
                  </div>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}
    </>
  );
}
