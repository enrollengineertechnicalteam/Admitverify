"use client";

import { useState } from "react";
import { useAdmin } from "./admin-shell";
import { Button } from "./ui";
import { ApiError } from "@/lib/api";

/** Copies the student's /portal/<token> link so the admin can open it in another tab as the student. */
export function CopyLinkButton({ studentId, variant = "secondary", onError }: { studentId: string; variant?: "primary" | "secondary" | "ghost"; onError?: (m: string) => void }) {
  const { call } = useAdmin();
  const [state, setState] = useState<"idle" | "busy" | "copied">("idle");

  async function copy() {
    setState("busy");
    try {
      const { url } = await call<{ url: string }>(`/admin/students/${studentId}/upload-link`);
      try {
        await navigator.clipboard.writeText(url);
      } catch {
        window.prompt("Copy this student upload link", url);
      }
      setState("copied");
      setTimeout(() => setState("idle"), 2000);
    } catch (e) {
      setState("idle");
      onError?.(e instanceof ApiError ? e.message : "Could not get the link.");
    }
  }

  return (
    <Button variant={variant} busy={state === "busy"} onClick={copy} className="whitespace-nowrap">
      {state === "copied" ? "Copied" : "Copy Student Upload Link"}
    </Button>
  );
}
