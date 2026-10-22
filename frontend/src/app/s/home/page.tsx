"use client";

import { useEffect, useState } from "react";
import { StudentFrame } from "@/components/student-frame";
import { Notice, Spinner } from "@/components/ui";
import { api, ApiError, STATUS_LABEL, type Me } from "@/lib/api";
import { fmtDate } from "@/lib/format";

export default function StudentHome() {
  const [me, setMe] = useState<Me | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [signedOut, setSignedOut] = useState(false);

  useEffect(() => {
    api<Me>("/me")
      .then(setMe)
      .catch((e) => setError(e instanceof ApiError ? e.message : "Could not load your page."));
  }, []);

  async function signOut() {
    await api("/me/logout", { method: "POST" }).catch(() => undefined);
    setMe(null);
    setSignedOut(true);
  }

  return (
    <StudentFrame>
      {signedOut ? (
        <div className="space-y-3">
          <h1 className="text-2xl font-bold">You’re signed out</h1>
          <p className="text-muted">To come back, ask your counsellor to send you a new link.</p>
        </div>
      ) : error ? (
        <div className="space-y-4">
          <h1 className="text-2xl font-bold">Open the link from your email</h1>
          <Notice tone="warning">{error}</Notice>
        </div>
      ) : !me ? (
        <Spinner />
      ) : (
        <div className="space-y-6">
          <div>
            <p className="text-sm font-semibold text-stamp">You’re signed in</p>
            <h1 className="mt-1 text-2xl font-bold leading-snug">Welcome, {me.name}</h1>
          </div>

          <div className="rounded-lg border border-rule bg-surface px-5 py-6 text-center">
            <p className="text-sm text-muted">Your Registration ID</p>
            <div className="mt-3 flex justify-center">
              <span className="stamp stamp-in text-2xl text-ink tabular">{me.registration_id}</span>
            </div>
            <p className="mt-4 text-sm text-muted">Quote this when you talk to your counsellor.</p>
          </div>

          <section className="rounded-lg border border-rule bg-surface">
            <h2 className="border-b border-rule px-5 py-3 font-semibold">Your details</h2>
            <dl className="divide-y divide-rule text-[15px]">
              {[
                ["Name", me.name],
                ["Date of birth", fmtDate(me.dob)],
                ["Email", me.email],
                ["Mobile", me.mobile_hint],
                ["Admission year", me.year_label],
                ["Counsellor", me.counsellor_name],
              ].map(([k, v]) => (
                <div key={k} className="flex justify-between gap-4 px-5 py-2.5">
                  <dt className="text-muted">{k}</dt>
                  <dd className="text-right font-medium break-all">{v}</dd>
                </div>
              ))}
            </dl>
            <p className="border-t border-rule px-5 py-3 text-sm text-muted">Something wrong? Tell your counsellor before you upload documents. The name should match your 12th marksheet exactly.</p>
          </section>

          <section className="rounded-lg border border-dashed border-rule-strong bg-surface p-5">
            <h2 className="font-semibold">Next: choose your category and upload documents</h2>
            <p className="mt-1 text-[15px] text-muted">
              Your document checklist will appear here. Keep your 10th and 12th marksheets, Leaving Certificate, domicile and (if you have them) caste, validity and
              non-creamy layer certificates ready, as clear photos or scans.
            </p>
            <p className="mt-3 text-sm">
              Status: <span className="font-semibold">{STATUS_LABEL[me.status]}</span>
            </p>
          </section>

          <button onClick={signOut} className="w-full text-center text-sm font-semibold text-ink hover:underline">
            Sign out
          </button>
        </div>
      )}
    </StudentFrame>
  );
}
