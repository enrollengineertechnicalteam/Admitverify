"use client";

import { STATUS_LABEL, STATUS_ORDER, type StudentStatus } from "@/lib/api";
import { cx } from "./ui";

/**
 * The student pipeline (FR-6.2) drawn as a run of stamped stages joined by a rule.
 * Each stage is a filter button; the count is the headline, the stage name the caption.
 */
export function Pipeline({
  counts,
  active,
  onSelect,
}: {
  counts: Record<StudentStatus, number>;
  active: StudentStatus | null;
  onSelect: (s: StudentStatus | null) => void;
}) {
  const total = Object.values(counts).reduce((a, b) => a + b, 0);
  return (
    <div className="rounded-lg border border-rule bg-surface">
      <div className="flex items-center justify-between border-b border-rule px-4 py-2.5 text-sm">
        <button
          onClick={() => onSelect(null)}
          aria-pressed={active === null}
          className={cx("font-semibold", active === null ? "text-ink" : "text-muted hover:text-ink")}
        >
          All students <span className="tabular">({total})</span>
        </button>
        {counts.needs_reupload > 0 && (
          <button
            onClick={() => onSelect(active === "needs_reupload" ? null : "needs_reupload")}
            aria-pressed={active === "needs_reupload"}
            className={cx("rounded border px-2 py-0.5 text-xs font-semibold", active === "needs_reupload" ? "border-seal bg-seal text-white" : "border-seal/40 text-seal")}
          >
            Needs re-upload · <span className="tabular">{counts.needs_reupload}</span>
          </button>
        )}
      </div>
      <ol className="relative grid grid-cols-3 gap-y-4 px-2 py-4 sm:grid-cols-6 sm:px-4">
        {/* the rule the stages sit on */}
        <span aria-hidden className="pointer-events-none absolute left-[8%] right-[8%] top-[2.15rem] hidden h-px bg-rule-strong sm:block" />
        {STATUS_ORDER.map((s, i) => {
          const n = counts[s] ?? 0;
          const isActive = active === s;
          return (
            <li key={s} className="relative flex justify-center">
              <button
                onClick={() => onSelect(isActive ? null : s)}
                aria-pressed={isActive}
                className="group flex w-full flex-col items-center gap-1.5 rounded-md px-1 py-1 text-center"
              >
                <span
                  className={cx(
                    "relative z-10 flex h-9 min-w-9 items-center justify-center rounded-full border-2 px-2 text-sm font-bold tabular transition-colors",
                    isActive
                      ? "border-ink bg-ink text-white"
                      : n > 0
                        ? "border-ink bg-surface text-ink group-hover:bg-ink-soft"
                        : "border-rule-strong bg-surface text-muted",
                  )}
                >
                  {n}
                </span>
                <span className={cx("text-xs font-semibold leading-tight sm:text-[13px]", isActive ? "text-ink" : n > 0 ? "text-text" : "text-muted")}>
                  <span className="sr-only">Stage {i + 1}: </span>
                  {STATUS_LABEL[s]}
                </span>
              </button>
            </li>
          );
        })}
      </ol>
    </div>
  );
}
