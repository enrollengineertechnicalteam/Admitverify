"use client";

import Link from "next/link";
import { forwardRef, type ButtonHTMLAttributes, type InputHTMLAttributes, type ReactNode, type SelectHTMLAttributes } from "react";
import { INVITE_LABEL, STATUS_LABEL, type InviteState, type StudentStatus } from "@/lib/api";

export function cx(...c: (string | false | null | undefined)[]) {
  return c.filter(Boolean).join(" ");
}

type Variant = "primary" | "secondary" | "ghost" | "danger" | "success" | "seal";
const variants: Record<Variant, string> = {
  primary: "bg-ink text-white hover:bg-ink-deep disabled:bg-rule-strong",
  secondary: "bg-surface text-ink border border-rule-strong hover:border-ink disabled:text-muted",
  ghost: "text-ink hover:bg-ink-soft disabled:text-muted",
  danger: "bg-surface text-seal border border-seal/40 hover:bg-seal-soft disabled:text-muted",
  success: "bg-stamp text-white hover:bg-stamp/90 disabled:bg-rule-strong",
  seal: "bg-seal text-white hover:bg-seal/90 disabled:bg-rule-strong",
};

export function Button({
  variant = "primary",
  busy,
  className,
  children,
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; busy?: boolean }) {
  return (
    <button
      {...props}
      disabled={props.disabled || busy}
      className={cx(
        "inline-flex min-h-10 items-center justify-center gap-2 rounded-md px-4 text-sm font-semibold transition-colors disabled:cursor-not-allowed",
        variants[variant],
        className,
      )}
    >
      {busy && <span className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-current border-t-transparent" aria-hidden />}
      {children}
    </button>
  );
}

export function ButtonLink({ href, variant = "primary", className, children }: { href: string; variant?: Variant; className?: string; children: ReactNode }) {
  return (
    <Link
      href={href}
      className={cx("inline-flex min-h-10 items-center justify-center gap-2 rounded-md px-4 text-sm font-semibold transition-colors", variants[variant], className)}
    >
      {children}
    </Link>
  );
}

export function Field({ label, hint, error, htmlFor, children }: { label: string; hint?: ReactNode; error?: string; htmlFor: string; children: ReactNode }) {
  return (
    <div className="space-y-1.5">
      <label htmlFor={htmlFor} className="block text-sm font-semibold text-text">
        {label}
      </label>
      {children}
      {error ? (
        <p id={`${htmlFor}-error`} className="text-sm text-seal">
          {error}
        </p>
      ) : hint ? (
        <p className="text-sm text-muted">{hint}</p>
      ) : null}
    </div>
  );
}

const inputCls =
  "block w-full rounded-md border bg-surface px-3 py-2.5 text-[15px] text-text placeholder:text-muted/70 focus:border-ink focus:outline-none focus:ring-2 focus:ring-ink/20";

export const Input = forwardRef<HTMLInputElement, InputHTMLAttributes<HTMLInputElement> & { invalid?: boolean }>(function Input(
  { invalid, className, ...props },
  ref,
) {
  return (
    <input
      ref={ref}
      aria-invalid={invalid || undefined}
      aria-describedby={invalid && props.id ? `${props.id}-error` : undefined}
      {...props}
      className={cx(inputCls, invalid ? "border-seal" : "border-rule-strong", className)}
    />
  );
});

export function Select({ invalid, className, ...props }: SelectHTMLAttributes<HTMLSelectElement> & { invalid?: boolean }) {
  return <select {...props} aria-invalid={invalid || undefined} className={cx(inputCls, invalid ? "border-seal" : "border-rule-strong", className)} />;
}

export function Notice({ tone = "error", children }: { tone?: "error" | "info" | "success" | "warning"; children: ReactNode }) {
  const tones = {
    error: "border-seal/30 bg-seal-soft text-seal",
    info: "border-ink/20 bg-ink-soft text-ink-deep",
    success: "border-stamp/30 bg-stamp-soft text-stamp",
    warning: "border-amber/30 bg-amber-soft text-amber",
  };
  return (
    <div role={tone === "error" ? "alert" : "status"} className={cx("rounded-md border px-4 py-3 text-sm", tones[tone])}>
      {children}
    </div>
  );
}

const statusTone: Record<StudentStatus, string> = {
  invited: "text-ink border-ink/30 bg-ink-soft",
  link_opened: "text-stamp border-stamp/30 bg-stamp-soft",
  uploading: "text-amber border-amber/30 bg-amber-soft",
  submitted: "text-ink-deep border-ink/40 bg-white",
  report_ready: "text-white border-stamp bg-stamp",
  reviewed: "text-white border-ink bg-ink",
  needs_reupload: "text-seal border-seal/40 bg-seal-soft",
};

export function StatusBadge({ status }: { status: StudentStatus }) {
  return (
    <span className={cx("inline-flex items-center whitespace-nowrap rounded border px-2 py-0.5 text-xs font-semibold", statusTone[status])}>
      {STATUS_LABEL[status]}
    </span>
  );
}

export function InviteNote({ state }: { state: InviteState | null }) {
  if (!state || state === "none") return null;
  const tone = state === "expired" || state === "revoked" ? "text-seal" : state === "used" ? "text-stamp" : "text-muted";
  return <span className={cx("text-xs", tone)}>{INVITE_LABEL[state]}</span>;
}

/** The mark: an ink seal with a tick, used in the header and on the student pages. */
export function Mark({ className = "h-8 w-8" }: { className?: string }) {
  return (
    <svg viewBox="0 0 32 32" className={className} aria-hidden>
      <circle cx="16" cy="16" r="14.5" fill="none" stroke="currentColor" strokeWidth="2" />
      <circle cx="16" cy="16" r="11" fill="none" stroke="currentColor" strokeWidth="1" strokeDasharray="2 2" />
      <path d="M10.5 16.5l3.6 3.6 7.4-8" fill="none" stroke="currentColor" strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

export function Spinner({ label = "Loading" }: { label?: string }) {
  return (
    <div className="flex items-center gap-2 py-10 text-sm text-muted" role="status">
      <span className="h-4 w-4 animate-spin rounded-full border-2 border-ink border-t-transparent" aria-hidden />
      {label}
    </div>
  );
}

export function PageHeader({ title, description, actions }: { title: string; description?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="mb-6 flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-text">{title}</h1>
        {description && <p className="mt-1 max-w-prose text-[15px] text-muted">{description}</p>}
      </div>
      {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
    </div>
  );
}
