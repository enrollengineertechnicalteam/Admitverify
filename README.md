# AdmitVerify — Sprint 0 + 1

Internal portal for the NGO counselling team to pre-verify engineering-admission documents.
This repository delivers **Sprint 0 (foundation)** and **Sprint 1 (registration and invite)**
from the Project Scope Document v0.1.

**Sprint 1 demo:** an admin registers a student → the student gets an email link → opens it,
confirms a 6-digit email code → the admin dashboard moves them from *Invited* to *Link opened*
within 5 seconds.

```
admitverify/
├── backend/            FastAPI + SQLAlchemy + Alembic (Python 3.12)
│   ├── app/
│   │   ├── models.py   schema v1 — every table in scope doc §11
│   │   ├── routers/    auth_admin, users, students, portal (student), reference
│   │   ├── seed.py     super admin + master data catalogued from the scope doc
│   │   └── …           security, email, audit, rate limiting
│   ├── alembic/        migration 0001 (schema v1)
│   └── tests/          27 API tests (run on SQLite and Postgres)
├── frontend/           Next.js 15 + React 19 + Tailwind 4 (TypeScript)
│   └── src/app/
│       ├── admin/      sign-in + 2FA, dashboard, register, CSV import, student, team, account
│       ├── s/          student link → email code → welcome
│       └── dev/mail    dev-only mailbox
├── docker-compose.yml  Postgres, Valkey, Mailpit, API, web
└── .github/workflows/ci.yml
```

## Run it

### With Docker (simplest)

```bash
docker compose up --build
```

| What | Where |
|---|---|
| Admin portal | http://localhost:3000/admin — `admin@example.org` / `ChangeMe!2026` |
| Emails (invites, codes) | http://localhost:8025 (Mailpit) |
| API docs (OpenAPI) | http://localhost:8000/api/v1/docs |

On first sign-in you scan a QR code with any authenticator app (Google Authenticator,
Microsoft Authenticator, 2FAS…). Then change the password under **My account**.

### Without Docker

Needs Python 3.12+, Node 22+ and a Postgres 16 database.

```bash
# API
cd backend
cp .env.example .env            # edit AV_DATABASE_URL if needed
pip install -r requirements-dev.txt
alembic upgrade head
python -m app.seed
uvicorn app.main:app --reload --port 8000

# Web (second terminal)
cd frontend
npm install
npm run dev                     # http://localhost:3000, proxies /api to :8000
```

With `AV_EMAIL_BACKEND=console` (the default) no email is sent; open
http://localhost:3000/dev/mail to see the invite link and sign-in codes.

### Tests

```bash
cd backend && pytest -q                         # SQLite in memory
AV_TEST_DATABASE_URL=postgresql+psycopg://admitverify:admitverify@localhost:5432/admitverify_test pytest -q
cd frontend && npm run typecheck && npm run build
```

CI runs all of this plus `alembic check` (fails if models and migrations drift).

## What's built, mapped to the scope document

| Requirement | Where |
|---|---|
| Admin login + mandatory TOTP 2FA, 30-min sliding session (§13.2) | `routers/auth_admin.py`, `/admin/login` |
| Roles enforced on the server: super admin vs counsellor (§4) | `deps.py`; counsellors only see/register their own students |
| FR-1.1 Register student, Registration ID `AV-2026-000123` | `POST /students`, `/admin/students/new` |
| FR-1.2 Bulk CSV with row-level error report | `POST /students/bulk?dry_run=…`, `/admin/students/import` (preview → confirm, downloadable problem rows) |
| FR-1.3 Emailed link: 256-bit token, stored hashed, single use, 7 days | `services.issue_invite`, `routers/portal.py` |
| FR-1.4 Resend / revoke; every email logged with status | student page; `email_message` table (sent / failed / opened) |
| FR-1.5 Duplicate email and mobile check | on create, edit and CSV (also within the same file) |
| Student link + 6-digit email OTP, 5 attempts, resend limited (§4, §13.2) | `/s/<token>` → `/s/home` |
| FR-3.1 Welcome page with Registration ID | `/s/home` |
| FR-6.1 List with filters + search (name / Reg ID / mobile / email) | `GET /students`, `/admin` |
| FR-6.2 Status pipeline, *Invited* / *Link opened* live within 5 s (O5) | pipeline header, 5-second refresh |
| FR-7.1 Audit log (logins, views, registrations, link and code events) | `audit_log`, `GET /audit`, student activity feed |
| Schema v1, all §11 tables | `models.py`, `alembic/versions/0001_schema_v1.py` |
| Master data catalogue (Sprint 0) | `seed.py`: 11 categories, 4 add-on flags, 13 document types, 26 variants from Appendix A, category→document requirements, 24 default rules (§8 + A.3), extraction fields for the main variants |
| CI/CD | GitHub Actions: Postgres + SQLite tests, migration drift check, typecheck, build |

### Decisions worth reviewing at sprint review

- **"Single use" link.** The link is consumed when the code is verified. The student stays
  signed in on that device until the link's 7-day expiry; on a new device they need a new
  link from the counsellor. Sending a new link (or cancelling it) ends the old session.
  If this is too strict for students who switch phones, the alternative is to allow the
  link + a fresh code until expiry.
- **Opening a link has no side effects** until the student presses *Email me a code*, so
  email security scanners that pre-open links can't mark a student as "opened" or burn codes.
- **Status *Link opened*** is set after the code is verified (status table in §5), not on the
  first click. The student page shows the in-between state as "Link opened, code not entered".
- **Live dashboard** polls every 5 seconds. SSE (`/notifications/stream`) arrives with the
  notification bell in Sprint 5; the polling is enough to meet O5 now.
- **Rate limiting** is in-process memory, correct for the single API container. Move it to
  Valkey when the API runs more than one worker.
- **Email bounces** are recorded as *failed* when SMTP refuses; detecting later bounces needs
  reading the Gmail inbox, left for Sprint 5.
- **Seed thresholds** (pass marks, 45% / 40%) are the scope doc's starting defaults; the
  product owner must confirm them against the 2026-27 CET Cell brochure (open question in §16.2).

## API summary (`/api/v1`)

Every state-changing request must send the header `X-AV-CSRF: 1` (the web app does this).

| Method + path | Who |
|---|---|
| `POST /auth/admin/login`, `POST /auth/admin/2fa`, `POST /auth/admin/logout`, `GET /auth/admin/me`, `POST /auth/admin/password` | Admin |
| `GET /users`, `POST /users`, `PATCH /users/{id}` (deactivate, reset 2FA) | Super admin |
| `GET /users/counsellors` | Admin |
| `GET /students`, `POST /students`, `GET/PATCH /students/{id}` | Admin (scoped) |
| `POST /students/bulk?dry_run=true|false`, `GET /students/bulk/template` | Admin |
| `POST /students/{id}/invite`, `POST /students/{id}/invite/revoke` | Admin |
| `GET /auth/invite/{token}`, `POST /auth/invite/{token}/start` | Student |
| `POST /auth/otp/verify`, `POST /auth/otp/resend`, `GET /me`, `POST /me/logout` | Student |
| `GET /admission-years`, `GET /categories`, `GET /document-types`, `GET /audit` | Admin |

## Direct upload portal and 2-button verification

1. **Register** a student (Gmail address required; category, board, quotas and SSC/HSC/CET/JEE marks). The student is emailed
   `/portal/<token>`; the admin can also press **Copy Student Upload Link** on the dashboard, after registering, or on the student page
   and open it in another tab to act as the student.
2. **Student** (`/portal/<token>`): the checklist follows the Maharashtra after-12th matrix. Everyone: MHT-CET, SSC, HSC, Leaving,
   Income and Domicile certificates (JEE is required only if JEE marks were registered, and Gap is always Optional). Caste + Validity for
   SC, ST, VJ, NT, VJNT, OBC, SEBC, SBC; Non-Creamy Layer for all of those except SC/ST; EWS Certificate for EWS only; Defence / PWD
   certificates for those quotas. Open/General students get none of the category certificates. Optional documents are badged and never
   block "Verified (Pass)". PDF/JPG/PNG only; page 1 of a PDF is rendered
   with PyMuPDF, then OpenCV measures size and blur (Laplacian variance). Unreadable files are rejected; a very blurry or tiny scan is kept and flagged "The document is very blurry, Try manualy verifying" for the admin. The same page is the live status tracker.
3. **Admin** (student page): preview each document, then
   - **Extract data** (reads the image with Groq) `POST /api/v1/admin/students/{id}/extract-ai[?upload_id=]` (`/extract-gemini` still works) reads the image into the fixed JSON fields;
   - **Verify** (RapidFuzz + Python rules) `POST /api/v1/admin/students/{id}/verify-rules[?upload_id=]` makes no API calls and fills the
     MATCH / FUZZY_MATCH / MISMATCH / MISSING matrix (name, father, board, HSC/CET/JEE marks, dates, and a cross-document identity check). The SSC marksheet checks only name and board (no father, DOB or marks); DOB is checked on the LC, and father on the other documents. Caste and validity certificates must state the full form of the category the admin registered (e.g. "Maratha - Socially and Educationally Backward Class" for SEBC); abbreviations alone do not verify.

4. **Manual review** (each document card): **Approve** or **Reject** with a query for the student
   (`POST /api/v1/admin/students/{id}/uploads/{upload_id}/review`, body `{"action": "APPROVE" | "REJECT", "query_reason": "..."}`).
   Approving always works, even on a document the AI or the rules flagged or that was rejected earlier, and clears the query. A rejection
   needs a non-empty reason, which the student sees as "Admin Query: ..." on `/portal/<token>`. Re-uploading starts the document as
   pending again. Any rejected document shows the student as "Action Required / Query Raised" and as "needs re-upload" on the dashboard.

5. **Registration details.** The SSC and HSC boards are registered separately (each marksheet is checked against its own board); the CSV
   import takes `ssc_board` and `hsc_board` columns. Mobile is optional but must be exactly 10 digits. Categories include VJ, NT, NT-B,
   NT-C and NT-D (all need Caste, Validity and Non-Creamy Layer certificates).
6. **Super Admin Power** (`/admin/power`, super admins only): add or delete academic years such as `2027-28`. The registration form and the
   dashboard's year filter read them from the database. A year with students, the current year, or one with configured rules cannot be deleted.
7. **Downloads.** Each document card has **Download** (the original file, named `{Student}_{Document}.ext`), and the Documents panel has
   **Download All Documents (PDF)**: every upload merged in checklist order into one PDF with bookmarks (PDFs appended, images as A4 pages).

Settings (environment variables or a `.env` next to `docker-compose.yml`):

| Variable | Default | Purpose |
|---|---|---|
| `GROQ_API_KEY` | empty | Required for button 1 (returns 503 without it); create one at https://console.groq.com/keys |
| `GROQ_MODEL` | `qwen/qwen3.8-27b` | Any Groq vision model that supports JSON mode |
| `DIRECT_PORTAL_ACCESS` | `true` | `false` makes the student confirm the emailed 6-digit code (`/s/<token>`) before `/portal` works |
| `GMAIL_WEBHOOK_URL` + `GMAIL_WEBHOOK_SECRET` | empty | Send mail through a Google Apps Script web app instead of SMTP (script in `docs/gmail-webhook.gs`). Used whenever the URL is set. The app POSTs JSON `{secret, to, subject, text, html, from_name}` and needs `{"ok": true}` back; anything else is recorded as a failed email |
| `SMTP_USER` + `SMTP_PASSWORD` | empty (Mailpit) | Your Gmail address and a 16-character Google App Password. Set both and mail goes through Gmail (`smtp.gmail.com`, STARTTLS on 587); leave `SMTP_USER` empty and it goes to Mailpit (`mailpit:1025`) |
| `SMTP_PORT` `SMTP_HOST` `SMTP_USE_TLS` `SMTP_FROM_EMAIL` | `0`, empty, `true`, empty | Optional. Port `465` uses SSL; the From address defaults to `EnrollEngineer <SMTP_USER>` |
| `PUBLIC_BASE_URL` | `http://localhost:3000` | The address in the emailed `/portal/<token>` link (`FRONTEND_URL` also works) |
| `AV_UPLOAD_DIR` | `uploads` (`/app/uploads` in Docker, a named volume) | Where uploaded files are stored |

Notes: the upload link is derived from the invite id and `AV_SECRET_KEY` so it can be copied again later (changing the key breaks old
links). Extraction is sequential and synchronous; fine for a counsellor's batch, move it to the Valkey queue if it becomes slow.

## Going to staging / production

Set at least: `AV_ENV=staging|prod`, a random `AV_SECRET_KEY` (the API refuses to start
with the dev key), `AV_COOKIE_SECURE=true`, `AV_PUBLIC_APP_URL=https://<your domain>`,
the Gmail SMTP settings from `backend/.env.example`, and a strong super-admin password.
Serve both containers behind Caddy + Cloudflare Tunnel as in scope doc §10; only the web
container needs to be reachable, since it proxies `/api`.

## Next: Sprint 2

Configuration screens on top of the tables already seeded (categories, document types,
variants, requirements, samples, extraction schema), and the student checklist, variant
picker and upload with quality checks — `upload` table and `/me/checklist` are the starting points.
