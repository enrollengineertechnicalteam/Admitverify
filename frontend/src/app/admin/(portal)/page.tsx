"use client";

import Link from "next/link";
import { Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useAdmin } from "@/components/admin-shell";
import { CopyLinkButton } from "@/components/copy-link";
import { Pipeline } from "@/components/pipeline";
import { ButtonLink, cx, Input, InviteNote, Notice, PageHeader, Select, Spinner, StatusBadge } from "@/components/ui";
import { ApiError, POLL, STATUS_LABEL, type StudentPage, type StudentStatus, type Year } from "@/lib/api";
import { fmtDate, fmtMobile, relative } from "@/lib/format";

const POLL_MS = 5000;

function Dashboard() {
  const { user, call } = useAdmin();
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();

  const status = (params.get("status") as StudentStatus | null) || null;
  const q = params.get("q") ?? "";
  const counsellor = params.get("counsellor") ?? "";
  const from = params.get("from") ?? "";
  const to = params.get("to") ?? "";
  const year = params.get("year") ?? "";
  const page = Number(params.get("page") ?? 1);

  const [data, setData] = useState<StudentPage | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [counsellors, setCounsellors] = useState<{ id: string; name: string }[]>([]);
  const [years, setYears] = useState<Year[]>([]);
  const [search, setSearch] = useState(q);
  const [lastFetch, setLastFetch] = useState<Date | null>(null);
  const [now, setNow] = useState(new Date());
  const [changed, setChanged] = useState<Set<string>>(new Set());
  const prevStatus = useRef<Map<string, string>>(new Map());

  const setParams = useCallback(
    (patch: Record<string, string | null>) => {
      const next = new URLSearchParams(params.toString());
      for (const [k, v] of Object.entries(patch)) {
        if (v) next.set(k, v);
        else next.delete(k);
      }
      if (!("page" in patch)) next.delete("page");
      router.replace(`${pathname}${next.size ? `?${next}` : ""}`, { scroll: false });
    },
    [params, pathname, router],
  );

  const query = useMemo(() => {
    const p = new URLSearchParams({ page: String(page), page_size: "25" });
    if (status) p.set("status", status);
    if (q) p.set("q", q);
    if (counsellor) p.set("counsellor_id", counsellor);
    if (from) p.set("created_from", from);
    if (to) p.set("created_to", to);
    if (year) p.set("year_id", year);
    return p.toString();
  }, [status, q, counsellor, from, to, year, page]);

  const load = useCallback(async (background = false) => {
    try {
      const d = await call<StudentPage>(`/students?${query}`, background ? POLL : undefined);
      // Mark rows whose status moved since the previous poll so the change is visible.
      const moved = new Set<string>();
      for (const s of d.items) {
        const before = prevStatus.current.get(s.id);
        if (before && before !== s.status) moved.add(s.id);
        prevStatus.current.set(s.id, s.status);
      }
      if (moved.size) {
        setChanged(moved);
        setTimeout(() => setChanged(new Set()), 4000);
      }
      setData(d);
      setError(null);
      setLastFetch(new Date());
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not load students.");
    }
  }, [call, query]);

  useEffect(() => {
    load();
    const id = setInterval(() => {
      if (document.visibilityState === "visible") load(true);
      setNow(new Date());
    }, POLL_MS);
    return () => clearInterval(id);
  }, [load]);

  useEffect(() => {
    if (user.role === "super_admin") call<{ id: string; name: string }[]>("/users/counsellors").then(setCounsellors).catch(() => undefined);
  }, [call, user.role]);

  // The years come from the Super Admin Power page, so a year added or deleted there shows up here on the next load.
  useEffect(() => {
    call<Year[]>("/admission-years").then(setYears).catch(() => undefined);
  }, [call]);

  // Debounced search box → URL
  useEffect(() => {
    const t = setTimeout(() => {
      if (search !== q) setParams({ q: search || null });
    }, 300);
    return () => clearTimeout(t);
  }, [search, q, setParams]);

  const pages = data ? Math.max(1, Math.ceil(data.total / data.page_size)) : 1;
  const filtered = !!(q || counsellor || from || to || year);

  return (
    <>
      <PageHeader
        title="Students"
        description={user.role === "super_admin" ? "Everyone registered, across admission years." : "Students assigned to you."}
        actions={
          <>
            <ButtonLink href="/admin/students/import" variant="secondary">
              Import CSV
            </ButtonLink>
            <ButtonLink href="/admin/students/new">Register student</ButtonLink>
          </>
        }
      />

      {data ? (
        <Pipeline counts={data.counts} active={status} onSelect={(s) => setParams({ status: s })} />
      ) : (
        <div className="h-[132px] rounded-lg border border-rule bg-surface" />
      )}

      <div className="mt-6 flex flex-col gap-3 lg:flex-row lg:items-end">
        <div className="flex-1">
          <label htmlFor="search" className="sr-only">
            Search
          </label>
          <Input id="search" type="search" placeholder="Search name, Registration ID, mobile or email" value={search} onChange={(e) => setSearch(e.target.value)} />
        </div>
        <div className="grid grid-cols-2 gap-3 sm:flex">
          {user.role === "super_admin" && (
            <div className="col-span-2 sm:w-48">
              <label htmlFor="counsellor" className="mb-1 block text-xs font-semibold text-muted">
                Counsellor
              </label>
              <Select id="counsellor" value={counsellor} onChange={(e) => setParams({ counsellor: e.target.value || null })}>
                <option value="">Everyone</option>
                {counsellors.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.name}
                  </option>
                ))}
              </Select>
            </div>
          )}
          <div className="col-span-2 sm:w-36">
            <label htmlFor="year" className="mb-1 block text-xs font-semibold text-muted">
              Admission year
            </label>
            <Select id="year" value={year} onChange={(e) => setParams({ year: e.target.value || null })}>
              <option value="">All years</option>
              {years.map((y) => (
                <option key={y.id} value={y.id}>
                  {y.label}
                </option>
              ))}
            </Select>
          </div>
          <div>
            <label htmlFor="from" className="mb-1 block text-xs font-semibold text-muted">
              Registered from
            </label>
            <Input id="from" type="date" value={from} max={to || undefined} onChange={(e) => setParams({ from: e.target.value || null })} />
          </div>
          <div>
            <label htmlFor="to" className="mb-1 block text-xs font-semibold text-muted">
              to
            </label>
            <Input id="to" type="date" value={to} min={from || undefined} onChange={(e) => setParams({ to: e.target.value || null })} />
          </div>
        </div>
      </div>

      <div className="mt-3 flex items-center justify-between text-sm text-muted">
        <span aria-live="polite">
          {data && (
            <>
              {data.total} {data.total === 1 ? "student" : "students"}
              {status && <> · {STATUS_LABEL[status]}</>}
              {filtered && (
                <button className="ml-2 font-semibold text-ink hover:underline" onClick={() => { setSearch(""); setParams({ q: null, counsellor: null, from: null, to: null, year: null }); }}>
                  Clear filters
                </button>
              )}
            </>
          )}
        </span>
        <span className="flex items-center gap-1.5">
          <span className={cx("h-2 w-2 rounded-full", error ? "bg-seal" : "bg-stamp")} aria-hidden />
          {error ? "Not updating" : lastFetch ? `Live · updated ${Math.max(0, Math.round((now.getTime() - lastFetch.getTime()) / 1000))} s ago` : "Connecting"}
        </span>
      </div>

      {error && !data && <div className="mt-4"><Notice>{error}</Notice></div>}
      {!data && !error && <Spinner />}

      {data && data.items.length === 0 && (
        <div className="mt-4 rounded-lg border border-dashed border-rule-strong bg-surface px-6 py-12 text-center">
          {data.total === 0 && !status && !filtered ? (
            <>
              <p className="font-semibold">No students yet</p>
              <p className="mt-1 text-sm text-muted">Register a student or import a CSV. Each one gets an email with their upload link.</p>
              <div className="mt-4 flex justify-center gap-2">
                <ButtonLink href="/admin/students/new">Register student</ButtonLink>
              </div>
            </>
          ) : (
            <p className="text-muted">No students match these filters.</p>
          )}
        </div>
      )}

      {data && data.items.length > 0 && (
        <>
          {/* Desktop table */}
          <div className="mt-4 hidden overflow-hidden rounded-lg border border-rule bg-surface md:block">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-rule bg-paper text-xs text-muted">
                <tr>
                  <th className="px-4 py-2.5 font-semibold">Student</th>
                  <th className="px-4 py-2.5 font-semibold">Registration ID</th>
                  <th className="px-4 py-2.5 font-semibold">Contact</th>
                  {user.role === "super_admin" && <th className="px-4 py-2.5 font-semibold">Counsellor</th>}
                  <th className="px-4 py-2.5 font-semibold">Status</th>
                  <th className="px-4 py-2.5 font-semibold">Since</th>
                  <th className="px-4 py-2.5 font-semibold">Upload link</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-rule">
                {data.items.map((s) => (
                  <tr key={s.id} className={cx("transition-colors duration-700", changed.has(s.id) ? "bg-stamp-soft" : "hover:bg-paper")}>
                    <td className="px-4 py-3">
                      <Link href={`/admin/students/${s.id}`} className="font-semibold text-ink hover:underline">
                        {s.name}
                      </Link>
                    </td>
                    <td className="px-4 py-3 tabular text-text">{s.registration_id}</td>
                    <td className="px-4 py-3">
                      <div className="tabular">{fmtMobile(s.mobile)}</div>
                      <div className="max-w-[220px] truncate text-xs text-muted">{s.email}</div>
                    </td>
                    {user.role === "super_admin" && <td className="px-4 py-3 text-muted">{s.counsellor.name}</td>}
                    <td className="px-4 py-3">
                      <div className="flex flex-col items-start gap-1">
                        <StatusBadge status={s.status} />
                        {s.status === "invited" && <InviteNote state={s.invite_state} />}
                      </div>
                    </td>
                    <td className="px-4 py-3 text-muted" title={fmtDate(s.status_changed_at)}>
                      {relative(s.status_changed_at, now)}
                    </td>
                    <td className="px-4 py-3">
                      <CopyLinkButton studentId={s.id} onError={setError} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {/* Phone cards */}
          <ul className="mt-4 space-y-2 md:hidden">
            {data.items.map((s) => (
              <li key={s.id}>
                <Link href={`/admin/students/${s.id}`} className={cx("block rounded-lg border border-rule bg-surface p-4", changed.has(s.id) && "bg-stamp-soft")}>
                  <div className="flex items-start justify-between gap-3">
                    <div>
                      <div className="font-semibold text-ink">{s.name}</div>
                      <div className="text-sm tabular text-muted">{s.registration_id}</div>
                    </div>
                    <StatusBadge status={s.status} />
                  </div>
                  <div className="mt-2 flex justify-between text-xs text-muted">
                    <span className="tabular">{fmtMobile(s.mobile)}</span>
                    <span>{relative(s.status_changed_at, now)}</span>
                  </div>
                </Link>
                <div className="mt-1">
                  <CopyLinkButton studentId={s.id} onError={setError} />
                </div>
              </li>
            ))}
          </ul>

          {pages > 1 && (
            <nav className="mt-4 flex items-center justify-between text-sm" aria-label="Pages">
              <button disabled={page <= 1} onClick={() => setParams({ page: String(page - 1) })} className="font-semibold text-ink disabled:text-muted">
                Previous
              </button>
              <span className="text-muted tabular">
                Page {page} of {pages}
              </span>
              <button disabled={page >= pages} onClick={() => setParams({ page: String(page + 1) })} className="font-semibold text-ink disabled:text-muted">
                Next
              </button>
            </nav>
          )}
        </>
      )}
    </>
  );
}

export default function DashboardPage() {
  return (
    <Suspense>
      <Dashboard />
    </Suspense>
  );
}
