import type { ReactNode } from "react";
import { Mark } from "./ui";

/** Narrow, phone-first frame for every student page; `wide` fits the upload checklist and result tables. */
export function StudentFrame({ children, wide }: { children: ReactNode; wide?: boolean }) {
  const width = wide ? "max-w-3xl" : "max-w-md";
  return (
    <div className="flex min-h-dvh flex-col">
      <header className="border-b-[3px] border-ink bg-surface">
        <div className={`mx-auto flex h-14 ${width} items-center gap-2 px-4 text-ink`}>
          <Mark className="h-7 w-7" />
          <span className="font-bold">AdmitVerify</span>
          <span className="ml-auto text-xs text-muted">Document pre-check</span>
        </div>
      </header>
      <main className={`mx-auto w-full ${width} flex-1 px-4 py-8`}>{children}</main>
      <footer className={`mx-auto ${width} px-4 pb-6 text-center text-xs leading-relaxed text-muted`}>
        This is a pre-check by our counselling team, not an official verification. Final eligibility is decided by the admission authority.
      </footer>
    </div>
  );
}
