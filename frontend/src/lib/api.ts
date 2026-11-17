// Thin client for the FastAPI service. All calls go to same-origin /api (proxied by Next).

export type Role = "super_admin" | "counsellor";
export type StudentStatus =
  | "invited"
  | "link_opened"
  | "uploading"
  | "submitted"
  | "report_ready"
  | "reviewed"
  | "needs_reupload";
export type InviteState = "active" | "opened" | "used" | "expired" | "revoked" | "none";

export interface User {
  id: string;
  role: Role;
  name: string;
  email: string;
  is_active: boolean;
  last_login_at: string | null;
  created_at: string;
}

export type ScoreMode = "percentage" | "cgpa";

export interface Student {
  id: string;
  registration_id: string;
  name: string;
  email: string;
  mobile: string | null;
  dob: string;
  year_label: string;
  category: string | null;
  father_name: string | null;
  ssc_board: string | null;
  hsc_board: string | null;
  defence_quota: boolean;
  pwd_quota: boolean;
  ssc_score_mode: ScoreMode;
  hsc_score_mode: ScoreMode;
  ssc_total_marks: number | null;
  hsc_total_marks: number | null;
  cet_marks: number | null;
  jee_marks: number | null;
  counsellor: { id: string; name: string };
  status: StudentStatus;
  status_changed_at: string;
  created_at: string;
  invite_expires_at: string | null;
  invite_state: InviteState | null;
  upload_url?: string | null;
}

export interface StudentPage {
  items: Student[];
  total: number;
  page: number;
  page_size: number;
  counts: Record<StudentStatus, number>;
  server_time: string;
}

export interface Invite {
  id: string;
  created_at: string;
  expires_at: string;
  opened_at: string | null;
  used_at: string | null;
  revoked_at: string | null;
  state: InviteState;
}

export interface EmailLog {
  id: string;
  kind: "invite" | "otp";
  to_address: string;
  subject: string;
  status: "queued" | "sent" | "failed" | "bounced" | "opened";
  error: string | null;
  created_at: string;
  sent_at: string | null;
  opened_at: string | null;
}

export interface Activity {
  id: number;
  actor_type: string;
  actor_id: string | null;
  actor_name: string | null;
  action: string;
  detail_json: Record<string, unknown> | null;
  ip: string | null;
  at: string;
}

export interface StudentDetail {
  student: Student;
  invites: Invite[];
  emails: EmailLog[];
  activity: Activity[];
}

export interface BulkRow {
  row: number;
  ok: boolean;
  errors: Record<string, string>;
  registration_id: string | null;
  name: string | null;
  email: string | null;
}

export interface BulkResult {
  dry_run: boolean;
  total_rows: number;
  valid_rows: number;
  created: number;
  rows: BulkRow[];
}

export interface RequirementItem {
  key: string;
  label: string;
  required: boolean;
  default: boolean;
}

export interface ApprovalStat {
  id: string;
  name: string;
  email: string;
  role: "super_admin" | "counsellor";
  is_active: boolean;
  documents_approved: number;
  students_touched: number;
  students_fully_approved: number;
  last_approved_at: string | null;
}

export interface Requirements {
  fields: RequirementItem[];
  documents: RequirementItem[];
}

export interface Year {
  id: number;
  label: string;
  start_year: number;
  is_active: boolean;
  student_count: number;
}

export const SSC_BOARDS = ["Maharashtra State Board", "CBSE", "ICSE / CISCE", "IB / IGCSE", "NIOS", "Other State Board"] as const;
export const HSC_BOARDS = ["Maharashtra State Board", "CBSE", "ICSE / ISC", "IB", "NIOS", "Other State Board"] as const;
export const CATEGORIES = ["General", "SC", "ST", "VJ", "NT", "NT-B", "NT-C", "NT-D", "OBC", "SEBC", "SBC", "EWS"] as const;
const CATEGORY_LABELS: Record<string, string> = { General: "Open / General", VJ: "VJ / DT (A)", "NT-B": "NT-B (NT-1)", "NT-C": "NT-C (NT-2)", "NT-D": "NT-D (NT-3)" };
/** "General" is the Open category of the admission matrix. */
export const categoryLabel = (c: string) => CATEGORY_LABELS[c] ?? c;

export type DocStatus = "uploaded" | "extracted" | "verified" | "mismatch" | "failed";
export type MatrixStatus = "MATCH" | "FUZZY_MATCH" | "MISMATCH" | "MISSING";

export interface MatrixRow {
  field: string;
  label: string;
  registered: string | null;
  extracted: string | null;
  status: MatrixStatus;
  score: number | null;
  remark: string | null;
}

export interface Doc {
  id: string;
  doc_key: string;
  label: string;
  required: boolean;
  filename: string | null;
  status: DocStatus;
  remarks: string | null;
  quality_score: number | null;
  quality_warning: string | null;
  uploaded_at: string;
  admin_review_status: "PENDING" | "APPROVED" | "REJECTED";
  rejection_reason: string | null;
  reviewed_at: string | null;
  pages: number;
  locked: boolean; // approved or verified: the student can no longer replace it
  shared_with_admin: boolean;
  extracted: Record<string, string | number | null> | null;
  matrix: MatrixRow[];
  flags: string[];
}

export interface Slot {
  key: string;
  label: string;
  required: boolean;
  upload: Doc | null;
}

export interface Portal {
  name: string;
  registration_id: string;
  category: string | null;
  ssc_board: string | null;
  hsc_board: string | null;
  overall_status: string;
  slots: Slot[];
  unshared: number;
  consent_accepted_at: string | null;
}

export interface ReviewState {
  unshared: number;
  counsellor_declaration_at: string | null;
}

export interface Me {
  registration_id: string;
  name: string;
  email: string;
  mobile_hint: string;
  dob: string;
  year_label: string;
  status: StudentStatus;
  counsellor_name: string;
}

/** An API failure, with a top-line message and per-field messages when the server sent them. */
export class ApiError extends Error {
  status: number;
  fields: Record<string, string>;
  data: unknown;
  constructor(status: number, message: string, fields: Record<string, string> = {}, data: unknown = null) {
    super(message);
    this.status = status;
    this.fields = fields;
    this.data = data;
  }
}

function parseError(status: number, body: unknown): ApiError {
  const detail = (body as { detail?: unknown })?.detail;
  if (typeof detail === "string") return new ApiError(status, detail, {}, detail);
  if (Array.isArray(detail)) {
    // Pydantic validation errors
    const fields: Record<string, string> = {};
    for (const e of detail as { loc: (string | number)[]; msg: string }[]) {
      const key = String(e.loc[e.loc.length - 1]);
      fields[key] = (e.msg || "").replace(/^Value error, /, "");
    }
    return new ApiError(status, "Check the highlighted fields.", fields, detail);
  }
  if (detail && typeof detail === "object") {
    const d = detail as Record<string, unknown>;
    if (typeof d.message === "string") return new ApiError(status, d.message, {}, d);
    const fields = Object.fromEntries(Object.entries(d).map(([k, v]) => [k, String(v)]));
    return new ApiError(status, Object.values(fields)[0] ?? "Request failed.", fields, d);
  }
  if (status === 429) return new ApiError(status, "Too many attempts. Wait a minute and try again.");
  if (status >= 500) return new ApiError(status, "The server hit a problem. Try again in a moment.");
  return new ApiError(status, "Request failed.");
}

/** Pass as the request init on automatic refreshes so they do not extend the 30-minute idle session. */
export const POLL = { headers: { "X-AV-Background-Poll": "1" } } as const;

export async function api<T>(path: string, init: RequestInit & { json?: unknown } = {}): Promise<T> {
  const { json, headers, ...rest } = init;
  const res = await fetch(`/api/v1${path}`, {
    credentials: "same-origin",
    cache: "no-store",
    ...rest,
    headers: {
      "X-AV-CSRF": "1",
      ...(json !== undefined ? { "Content-Type": "application/json" } : {}),
      ...headers,
    },
    body: json !== undefined ? JSON.stringify(json) : rest.body,
  });
  if (res.status === 204) return undefined as T;
  let body: unknown = null;
  const text = await res.text();
  try {
    body = text ? JSON.parse(text) : null;
  } catch {
    body = text;
  }
  if (!res.ok) throw parseError(res.status, body);
  return body as T;
}

export const STATUS_ORDER: StudentStatus[] = [
  "invited",
  "link_opened",
  "uploading",
  "submitted",
  "report_ready",
  "reviewed",
];

export const STATUS_LABEL: Record<StudentStatus, string> = {
  invited: "Invited",
  link_opened: "Link opened",
  uploading: "Uploading",
  submitted: "Submitted",
  report_ready: "Report ready",
  reviewed: "Reviewed",
  needs_reupload: "Needs re-upload",
};

export const INVITE_LABEL: Record<InviteState, string> = {
  active: "Link sent",
  opened: "Link opened, code not entered",
  used: "Signed in",
  expired: "Link expired",
  revoked: "Link cancelled",
  none: "No link",
};
