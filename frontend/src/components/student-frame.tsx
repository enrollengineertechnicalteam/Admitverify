import type { ReactNode } from "react";
import { Mark } from "./ui";

/** Narrow, phone-first frame for every student page. */
export function StudentFrame({ children }: { children: ReactNode }) {
  return (
    <div className="flex min-h-dvh flex-col">
      <header className="border-b-[3px] border-ink bg-surface">
        <div className="mx-auto flex h-14 max-w-md items-center gap-2 px-4 text-ink">
          <Mark className="h-7 w-7" />
          <span className="font-bold">AdmitVerify</span>
          <span className="ml-auto text-xs text-muted">Document pre-check</span>
        </div>
      </header>
      <main className="mx-auto w-full max-w-md flex-1 px-4 py-8">{children}</main>
      <footer className="mx-auto max-w-md px-4 pb-6 text-center text-xs leading-relaxed text-muted">
        This is a pre-check by our counselling team, not an official verification. Final eligibility is decided by the admission authority.
      </footer>
    </div>
  );
}
