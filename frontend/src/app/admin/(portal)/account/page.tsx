"use client";

import { useState } from "react";
import { useAdmin } from "@/components/admin-shell";
import { Button, Field, Input, Notice, PageHeader } from "@/components/ui";
import { ApiError } from "@/lib/api";

export default function AccountPage() {
  const { user, call } = useAdmin();
  const [form, setForm] = useState({ current_password: "", new_password: "", confirm: "" });
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [done, setDone] = useState(false);
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setDone(false);
    if (form.new_password !== form.confirm) {
      setErrors({ confirm: "The two new passwords don’t match." });
      return;
    }
    setBusy(true);
    setErrors({});
    try {
      await call("/auth/admin/password", { method: "POST", json: { current_password: form.current_password, new_password: form.new_password } });
      setDone(true);
      setForm({ current_password: "", new_password: "", confirm: "" });
    } catch (err) {
      if (err instanceof ApiError) setErrors(Object.keys(err.fields).length ? err.fields : { _: err.message });
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mx-auto max-w-xl">
      <PageHeader title="My account" description={`${user.name}, ${user.email}`} />
      <form onSubmit={submit} noValidate className="space-y-5 rounded-lg border border-rule bg-surface p-6">
        <h2 className="font-semibold">Change password</h2>
        {done && <Notice tone="success">Password changed. You’ve been signed out everywhere else.</Notice>}
        {errors._ && <Notice>{errors._}</Notice>}
        <Field label="Current password" htmlFor="current_password" error={errors.current_password}>
          <Input id="current_password" type="password" autoComplete="current-password" value={form.current_password} onChange={(e) => setForm({ ...form, current_password: e.target.value })} invalid={!!errors.current_password} />
        </Field>
        <Field label="New password" htmlFor="new_password" error={errors.new_password} hint="At least 10 characters with upper- and lower-case letters and a number.">
          <Input id="new_password" type="password" autoComplete="new-password" value={form.new_password} onChange={(e) => setForm({ ...form, new_password: e.target.value })} invalid={!!errors.new_password} />
        </Field>
        <Field label="New password again" htmlFor="confirm" error={errors.confirm}>
          <Input id="confirm" type="password" autoComplete="new-password" value={form.confirm} onChange={(e) => setForm({ ...form, confirm: e.target.value })} invalid={!!errors.confirm} />
        </Field>
        <Button type="submit" busy={busy} disabled={!form.current_password || !form.new_password}>
          Change password
        </Button>
      </form>
    </div>
  );
}
