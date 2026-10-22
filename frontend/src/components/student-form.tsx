"use client";

import { useEffect, useState } from "react";
import { useAdmin } from "./admin-shell";
import { Button, Field, Input, Notice, Select } from "./ui";
import { ApiError, type Year } from "@/lib/api";

export interface StudentFormValues {
  name: string;
  email: string;
  mobile: string;
  dob: string;
  year_id: string;
  counsellor_id: string;
}

export const emptyStudent: StudentFormValues = { name: "", email: "", mobile: "", dob: "", year_id: "", counsellor_id: "" };

function clientCheck(v: StudentFormValues): Record<string, string> {
  const e: Record<string, string> = {};
  if (v.name.trim().length < 2) e.name = "Enter the full name as printed on the 12th marksheet.";
  if (!/^\S+@\S+\.\S+$/.test(v.email.trim())) e.email = "Enter a valid email address.";
  const digits = v.mobile.replace(/\D/g, "").replace(/^(91|0)(?=\d{10}$)/, "");
  if (!/^[6-9]\d{9}$/.test(digits)) e.mobile = "Enter a 10-digit mobile number starting with 6, 7, 8 or 9.";
  if (!v.dob) e.dob = "Enter the date of birth.";
  return e;
}

export function StudentForm({
  initial = emptyStudent,
  submitLabel,
  onSubmit,
  showYear = true,
}: {
  initial?: StudentFormValues;
  submitLabel: string;
  onSubmit: (v: StudentFormValues) => Promise<void>;
  showYear?: boolean;
}) {
  const { user, call } = useAdmin();
  const [v, setV] = useState(initial);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [years, setYears] = useState<Year[]>([]);
  const [counsellors, setCounsellors] = useState<{ id: string; name: string }[]>([]);

  useEffect(() => {
    call<Year[]>("/admission-years").then((ys) => {
      setYears(ys);
      setV((cur) => (cur.year_id ? cur : { ...cur, year_id: String(ys.find((y) => y.is_active)?.id ?? ys[0]?.id ?? "") }));
    });
    call<{ id: string; name: string }[]>("/users/counsellors").then((cs) => {
      setCounsellors(cs);
      setV((cur) => (cur.counsellor_id ? cur : { ...cur, counsellor_id: user.id }));
    });
  }, [call, user.id]);

  const set = (k: keyof StudentFormValues) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => {
    setV((cur) => ({ ...cur, [k]: e.target.value }));
    if (errors[k]) setErrors(({ [k]: _, ...rest }) => rest);
  };

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    const local = clientCheck(v);
    setErrors(local);
    setFormError(null);
    if (Object.keys(local).length) {
      document.getElementById(Object.keys(local)[0])?.focus();
      return;
    }
    setBusy(true);
    try {
      await onSubmit(v);
    } catch (err) {
      if (err instanceof ApiError) {
        const map = { ...err.fields };
        setErrors(map);
        setFormError(Object.keys(map).length ? null : err.message);
        const first = Object.keys(map)[0];
        if (first) document.getElementById(first)?.focus();
      } else setFormError("Could not reach the server.");
    } finally {
      setBusy(false);
    }
  }

  const maxDob = new Date(new Date().getFullYear() - 13, 11, 31).toISOString().slice(0, 10);

  return (
    <form onSubmit={submit} noValidate className="space-y-5">
      {formError && <Notice>{formError}</Notice>}
      <Field label="Full name" htmlFor="name" error={errors.name} hint="Exactly as printed on the 12th marksheet. Other documents are matched against it.">
        <Input id="name" autoComplete="off" value={v.name} onChange={set("name")} invalid={!!errors.name} />
      </Field>
      <div className="grid gap-5 sm:grid-cols-2">
        <Field label="Email" htmlFor="email" error={errors.email} hint="The upload link and sign-in codes go here.">
          <Input id="email" type="email" autoComplete="off" value={v.email} onChange={set("email")} invalid={!!errors.email} />
        </Field>
        <Field label="Mobile" htmlFor="mobile" error={errors.mobile}>
          <Input id="mobile" type="tel" inputMode="tel" autoComplete="off" placeholder="98765 43210" value={v.mobile} onChange={set("mobile")} invalid={!!errors.mobile} />
        </Field>
      </div>
      <div className="grid gap-5 sm:grid-cols-2">
        <Field label="Date of birth" htmlFor="dob" error={errors.dob}>
          <Input id="dob" type="date" max={maxDob} value={v.dob} onChange={set("dob")} invalid={!!errors.dob} />
        </Field>
        {showYear && (
          <Field label="Admission year" htmlFor="year_id" error={errors.year_id}>
            <Select id="year_id" value={v.year_id} onChange={set("year_id")} invalid={!!errors.year_id}>
              {years.map((y) => (
                <option key={y.id} value={y.id}>
                  {y.label}
                  {y.is_active ? " (current)" : ""}
                </option>
              ))}
            </Select>
          </Field>
        )}
      </div>
      <Field
        label="Assigned counsellor"
        htmlFor="counsellor_id"
        error={errors.counsellor_id}
        hint={user.role === "super_admin" ? "They will see this student on their dashboard." : "Students you register are assigned to you."}
      >
        <Select id="counsellor_id" value={v.counsellor_id} onChange={set("counsellor_id")} disabled={user.role !== "super_admin"} invalid={!!errors.counsellor_id}>
          {counsellors.map((c) => (
            <option key={c.id} value={c.id}>
              {c.name}
            </option>
          ))}
        </Select>
      </Field>
      <div className="pt-2">
        <Button type="submit" busy={busy}>
          {submitLabel}
        </Button>
      </div>
    </form>
  );
}

export function toPayload(v: StudentFormValues) {
  return {
    name: v.name,
    email: v.email.trim(),
    mobile: v.mobile,
    dob: v.dob,
    year_id: v.year_id ? Number(v.year_id) : null,
    counsellor_id: v.counsellor_id || null,
  };
}
