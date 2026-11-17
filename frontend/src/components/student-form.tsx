"use client";

import { useEffect, useState } from "react";
import { useAdmin } from "./admin-shell";
import { Button, Field, Input, Notice, Select } from "./ui";
import { ApiError, CATEGORIES, HSC_BOARDS, SSC_BOARDS, categoryLabel, type Requirements, type ScoreMode, type Student, type Year } from "@/lib/api";

export interface StudentFormValues {
  student_name_ssc: string;
  father_name: string;
  dob: string;
  ssc_board: string;
  hsc_board: string;
  category: string;
  defence_quota: boolean;
  pwd_quota: boolean;
  email: string;
  mobile: string;
  ssc_score_mode: ScoreMode;
  ssc_total_marks: string;
  hsc_score_mode: ScoreMode;
  hsc_total_marks: string;
  cet_marks: string;
  jee_marks: string;
  year_id: string;
}

export const emptyStudent: StudentFormValues = {
  student_name_ssc: "",
  father_name: "",
  dob: "",
  ssc_board: "",
  hsc_board: "",
  category: "",
  defence_quota: false,
  pwd_quota: false,
  email: "",
  mobile: "",
  ssc_score_mode: "percentage",
  ssc_total_marks: "",
  hsc_score_mode: "percentage",
  hsc_total_marks: "",
  cet_marks: "",
  jee_marks: "",
  year_id: "",
};

export function valuesFromStudent(s: Student): StudentFormValues {
  const n = (x: number | null) => (x === null ? "" : String(x));
  return {
    student_name_ssc: s.name,
    father_name: s.father_name ?? "",
    dob: s.dob,
    ssc_board: s.ssc_board ?? "",
    hsc_board: s.hsc_board ?? "",
    category: s.category ?? "",
    defence_quota: s.defence_quota,
    pwd_quota: s.pwd_quota,
    email: s.email,
    mobile: s.mobile ?? "",
    ssc_score_mode: s.ssc_score_mode,
    ssc_total_marks: n(s.ssc_total_marks),
    hsc_score_mode: s.hsc_score_mode,
    hsc_total_marks: n(s.hsc_total_marks),
    cet_marks: n(s.cet_marks),
    jee_marks: n(s.jee_marks),
    year_id: "",
  };
}

/** What is mandatory until the server says otherwise (the Super Admin can change it). */
const DEFAULT_REQUIRED: Record<string, boolean> = { father_name: true, mobile: false, ssc_total_marks: false, hsc_total_marks: false, cet_marks: false, jee_marks: false };

const SCORE_FIELDS = ["ssc_total_marks", "hsc_total_marks", "cet_marks", "jee_marks"] as const;

/** Percentage: 0-100, CGPA: 0-10, at most two decimals. Same rule as the server. */
export function scoreError(raw: string, mode: ScoreMode): string | null {
  const t = raw.trim();
  if (!t) return null;
  if (mode === "cgpa") return /^\d{1,2}(\.\d{1,2})?$/.test(t) && Number(t) <= 10 ? null : "CGPA must be between 0 and 10 with up to 2 decimal places";
  return /^\d{1,3}(\.\d{1,2})?$/.test(t) && Number(t) <= 100 ? null : "Percentage must be between 0 and 100 with up to 2 decimal places";
}

const modeOf = (v: StudentFormValues, k: (typeof SCORE_FIELDS)[number]): ScoreMode => (k === "ssc_total_marks" ? v.ssc_score_mode : k === "hsc_total_marks" ? v.hsc_score_mode : "percentage");

function clientCheck(v: StudentFormValues, req: Record<string, boolean>): Record<string, string> {
  const e: Record<string, string> = {};
  if (v.student_name_ssc.trim().length < 2) e.student_name_ssc = "Enter the name exactly as on the SSC marksheet.";
  if (v.father_name.trim().length < 2 && (req.father_name || v.father_name.trim())) e.father_name = "Enter the father’s name.";
  if (!v.dob) e.dob = "Enter the date of birth.";
  if (!v.ssc_board) e.ssc_board = "Pick the board of the SSC (10th) marksheet.";
  if (!v.hsc_board) e.hsc_board = "Pick the board of the HSC (12th) marksheet.";
  if (!v.category) e.category = "Pick the category.";
  if (!/^[a-zA-Z0-9._%+-]+@gmail\.com$/.test(v.email.trim())) e.email = "Enter a valid @gmail.com address.";
  if (!v.mobile && req.mobile) e.mobile = "Enter the mobile number.";
  else if (v.mobile && !/^[0-9]{10}$/.test(v.mobile)) e.mobile = "Mobile number must be exactly 10 digits (numbers only).";
  for (const k of SCORE_FIELDS) {
    if (!v[k].trim() && req[k]) e[k] = "This is required.";
    const bad = scoreError(v[k], modeOf(v, k));
    if (bad) e[k] = bad;
  }
  return e;
}

export function StudentForm({
  initial = emptyStudent,
  submitLabel,
  onSubmit,
  showYear = true,
  counsellorName,
}: {
  initial?: StudentFormValues;
  submitLabel: string;
  onSubmit: (v: StudentFormValues) => Promise<void>;
  showYear?: boolean;
  counsellorName?: string; // when editing: the student's counsellor; when registering: you
}) {
  const { user, call } = useAdmin();
  const [v, setV] = useState(initial);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [years, setYears] = useState<Year[]>([]);
  const [req, setReq] = useState<Record<string, boolean>>(DEFAULT_REQUIRED);

  useEffect(() => {
    call<Year[]>("/admission-years").then((ys) => {
      setYears(ys);
      setV((cur) => (cur.year_id ? cur : { ...cur, year_id: String(ys.find((y) => y.is_active)?.id ?? ys[0]?.id ?? "") }));
    });
    call<Requirements>("/requirements")
      .then((r) => setReq({ ...DEFAULT_REQUIRED, ...Object.fromEntries(r.fields.map((f) => [f.key, f.required])) }))
      .catch(() => undefined); // the defaults stand; the server enforces the real rule anyway
  }, [call]);

  // Score fields are checked as you type.
  const live: Record<string, string> = {};
  for (const k of SCORE_FIELDS) {
    const bad = scoreError(v[k], modeOf(v, k));
    if (bad) live[k] = bad;
  }
  const shown = (k: string) => errors[k] ?? live[k];

  const clear = (k: string) => errors[k] && setErrors(({ [k]: _, ...rest }) => rest);
  const set = (k: keyof StudentFormValues) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => {
    const value = k === "mobile" ? e.target.value.replace(/\D/g, "").slice(0, 10) : e.target.value; // digits only, at most 10
    setV((cur) => ({ ...cur, [k]: value }));
    clear(k);
  };
  const toggle = (k: "defence_quota" | "pwd_quota") => (e: React.ChangeEvent<HTMLInputElement>) => setV((cur) => ({ ...cur, [k]: e.target.checked }));

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    const local = clientCheck(v, req);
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
  /** "*" for a mandatory field, "(optional)" for the others the Super Admin can switch. */
  const lbl = (base: string, key: string) => (key in req ? (req[key] ? `${base} *` : `${base} (optional)`) : base);
  const text = (id: keyof StudentFormValues, label: string, extra: { hint?: string; type?: string; placeholder?: string; inputMode?: "decimal" | "numeric" | "tel"; maxLength?: number; minLength?: number; pattern?: string } = {}) => (
    <Field label={label} htmlFor={id} error={errors[id]} hint={extra.hint}>
      <Input
        id={id}
        type={extra.type ?? "text"}
        inputMode={extra.inputMode}
        placeholder={extra.placeholder}
        maxLength={extra.maxLength}
        minLength={extra.minLength}
        pattern={extra.pattern}
        autoComplete="off"
        value={v[id] as string}
        onChange={set(id)}
        invalid={!!errors[id]}
      />
    </Field>
  );
  /** A score input; the SSC and HSC ones also pick Percentage or CGPA. */
  const score = (id: (typeof SCORE_FIELDS)[number], label: string, modeKey?: "ssc_score_mode" | "hsc_score_mode") => {
    const mode = modeOf(v, id);
    return (
      <Field label={lbl(label, id)} htmlFor={id} error={shown(id)} hint={mode === "cgpa" ? "0 to 10, up to 2 decimals (e.g. 9.74)" : "0 to 100, up to 2 decimals (e.g. 92.17)"}>
        <div className="flex items-stretch gap-2">
          {modeKey && (
            <div className="w-32 shrink-0">
              <Select aria-label={`${label} type`} value={v[modeKey]} onChange={set(modeKey)}>
                <option value="percentage">Percentage</option>
                <option value="cgpa">CGPA</option>
              </Select>
            </div>
          )}
          <Input
            id={id}
            type="number"
            inputMode="decimal"
            min={0}
            max={mode === "cgpa" ? 10 : 100}
            step="0.01"
            autoComplete="off"
            value={v[id]}
            onChange={set(id)}
            invalid={!!shown(id)}
            className="min-w-0 flex-1"
          />
        </div>
      </Field>
    );
  };

  return (
    <form onSubmit={submit} noValidate className="space-y-5">
      {formError && <Notice>{formError}</Notice>}
      {text("student_name_ssc", "Student Name (As on SSC Marksheet) *", { hint: "Other documents are matched against this spelling." })}
      <div className="grid gap-5 sm:grid-cols-2">
        {text("father_name", lbl("Father's Name", "father_name"))}
        <Field label="Date of Birth *" htmlFor="dob" error={errors.dob}>
          <Input id="dob" type="date" max={maxDob} value={v.dob} onChange={set("dob")} invalid={!!errors.dob} />
        </Field>
      </div>
      <div className="grid gap-5 sm:grid-cols-2">
        <Field label="SSC (10th) Board *" htmlFor="ssc_board" error={errors.ssc_board}>
          <Select id="ssc_board" value={v.ssc_board} onChange={set("ssc_board")} invalid={!!errors.ssc_board}>
            <option value="">Select board</option>
            {SSC_BOARDS.map((b) => (
              <option key={b}>{b}</option>
            ))}
          </Select>
        </Field>
        <Field label="HSC (12th) Board *" htmlFor="hsc_board" error={errors.hsc_board}>
          <Select id="hsc_board" value={v.hsc_board} onChange={set("hsc_board")} invalid={!!errors.hsc_board}>
            <option value="">Select board</option>
            {HSC_BOARDS.map((b) => (
              <option key={b}>{b}</option>
            ))}
          </Select>
        </Field>
      </div>
      <div>
        <Field label="Category *" htmlFor="category" error={errors.category} hint="Decides which certificates are requested: caste and validity for reserved categories, non-creamy layer for OBC/SEBC/SBC/VJ/NT, EWS certificate for EWS.">
          <Select id="category" value={v.category} onChange={set("category")} invalid={!!errors.category}>
            <option value="">Select category</option>
            {(v.category === "VJNT" ? [...CATEGORIES, "VJNT"] : CATEGORIES).map((c) => (
              <option key={c} value={c}>
                {categoryLabel(c)}
              </option>
            ))}
          </Select>
        </Field>
      </div>
      <div className="flex flex-wrap gap-x-8 gap-y-2">
        <label className="flex items-center gap-2 text-sm font-semibold">
          <input type="checkbox" className="h-4 w-4 accent-[#213a6b]" checked={v.defence_quota} onChange={toggle("defence_quota")} id="defence_quota" />
          Defence Quota
        </label>
        <label className="flex items-center gap-2 text-sm font-semibold">
          <input type="checkbox" className="h-4 w-4 accent-[#213a6b]" checked={v.pwd_quota} onChange={toggle("pwd_quota")} id="pwd_quota" />
          PWD Quota
        </label>
      </div>
      <div className="grid gap-5 sm:grid-cols-2">
        {text("email", "Email (Gmail) *", { type: "email", placeholder: "name@gmail.com", hint: "The upload link is emailed here." })}
        {text("mobile", lbl("Mobile", "mobile"), { type: "tel", inputMode: "numeric", placeholder: "9876543210", maxLength: 10, minLength: 10, pattern: "^[0-9]{10}$", hint: "Exactly 10 digits, numbers only." })}
      </div>
      <div className="grid items-start gap-5 sm:grid-cols-2">
        {score("ssc_total_marks", "SSC score", "ssc_score_mode")}
        {score("hsc_total_marks", "HSC score", "hsc_score_mode")}
        {score("cet_marks", "MHT-CET percentile")}
        {score("jee_marks", "JEE percentile")}
      </div>
      <div className="grid gap-5 sm:grid-cols-2">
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
        <Field label="Assigned counsellor" htmlFor="counsellor" hint="Every student is assigned to the person who registers them.">
          <Input id="counsellor" value={counsellorName ?? `${user.name} (${user.email})`} readOnly disabled />
        </Field>
      </div>
      <div className="pt-2">
        <Button type="submit" busy={busy}>
          {submitLabel}
        </Button>
      </div>
    </form>
  );
}

export function toPayload(v: StudentFormValues) {
  const num = (x: string) => (x.trim() === "" ? null : Number(x));
  return {
    student_name_ssc: v.student_name_ssc,
    father_name: v.father_name.trim() || null,
    dob: v.dob,
    ssc_board: v.ssc_board,
    hsc_board: v.hsc_board,
    category: v.category,
    defence_quota: v.defence_quota,
    pwd_quota: v.pwd_quota,
    email: v.email.trim(),
    mobile: v.mobile.trim() || null,
    ssc_score_mode: v.ssc_score_mode,
    ssc_total_marks: num(v.ssc_total_marks),
    hsc_score_mode: v.hsc_score_mode,
    hsc_total_marks: num(v.hsc_total_marks),
    cet_marks: num(v.cet_marks),
    jee_marks: num(v.jee_marks),
    year_id: v.year_id ? Number(v.year_id) : null,
  };
}
