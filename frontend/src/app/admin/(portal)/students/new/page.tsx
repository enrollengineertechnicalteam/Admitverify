"use client";

import Link from "next/link";
import { useState } from "react";
import { useAdmin } from "@/components/admin-shell";
import { CopyLinkButton } from "@/components/copy-link";
import { StudentForm, toPayload } from "@/components/student-form";
import { Button, ButtonLink, PageHeader } from "@/components/ui";
import type { Student } from "@/lib/api";
import { fmtDate } from "@/lib/format";

export default function NewStudentPage() {
  const { call } = useAdmin();
  const [created, setCreated] = useState<Student | null>(null);
  const [formKey, setFormKey] = useState(0);

  if (created) {
    return (
      <div className="mx-auto max-w-xl">
        <div className="rounded-lg border border-rule bg-surface px-6 py-10 text-center">
          <p className="text-sm font-semibold text-muted">Registered</p>
          <h1 className="mt-1 text-2xl font-bold">{created.name}</h1>
          <div className="mt-6 flex justify-center">
            <span className="stamp stamp-in text-2xl text-ink tabular">{created.registration_id}</span>
          </div>
          <p className="mx-auto mt-8 max-w-sm text-[15px] text-muted">
            An upload link is on its way to <span className="font-semibold text-text">{created.email}</span>. It works until{" "}
            {fmtDate(created.invite_expires_at)}.
          </p>
          {created.upload_url && (
            <div className="mx-auto mt-4 max-w-md">
              <p className="text-xs text-muted">If the email does not arrive, send the student this link yourself:</p>
              <p className="mt-1 break-all rounded border border-rule bg-paper px-3 py-2 text-xs tabular text-text">{created.upload_url}</p>
            </div>
          )}
          <div className="mt-6 flex flex-wrap justify-center gap-2">
            <Button
              variant="secondary"
              onClick={() => {
                setCreated(null);
                setFormKey((k) => k + 1);
              }}
            >
              Register another
            </Button>
            <CopyLinkButton studentId={created.id} />
            <ButtonLink href="/admin" variant="secondary">
              Dashboard
            </ButtonLink>
            <ButtonLink href={`/admin/students/${created.id}`}>Open student</ButtonLink>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-xl">
      <Link href="/admin" className="text-sm font-semibold text-ink hover:underline">
        Students
      </Link>
      <PageHeader title="Register a student" description="Saving sends the student an email with their upload link. Registering many at once? Use Import CSV." />
      <div className="rounded-lg border border-rule bg-surface p-6">
        <StudentForm
          key={formKey}
          submitLabel="Register and email link"
          onSubmit={async (v) => setCreated(await call<Student>("/students", { method: "POST", json: toPayload(v) }))}
        />
      </div>
    </div>
  );
}
