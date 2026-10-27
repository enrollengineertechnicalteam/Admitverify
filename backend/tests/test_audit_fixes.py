"""Regression tests for the mentor-audit fixes: upload safety, student-visible output, name/title rules, Groq robustness, admin flow."""

from pathlib import Path

import httpx
import pytest

from app import verify, vision
from app.config import get_settings

from .conftest import STUDENT, make_client
from .test_documents import SSC, doc, png_bytes, portal_token, run_slot, sharp_png, status_of, upload


def _png():
    return png_bytes(sharp_png())


# ── A: uploads, rate limits, what the student sees, locking ──

def test_empty_and_corrupt_uploads_are_422_not_500(admin):
    _, token = portal_token(admin)
    c = make_client()
    r = upload(c, token, "ssc", b"")
    assert r.status_code == 422 and "empty" in r.json()["detail"]
    for ctype, name in (("image/png", "x.png"), ("image/jpeg", "x.jpg"), ("application/pdf", "x.pdf")):
        r = upload(c, token, "ssc", b"\x00garbage not a real file" * 20, name, ctype)
        assert r.status_code == 422, name


def test_status_polling_from_two_tabs_never_hits_the_limit(admin):
    _, token = portal_token(admin)
    c = make_client()
    assert all(c.get(f"/api/v1/portal/{token}").status_code == 200 for _ in range(300))
    assert upload(c, token, "ssc", _png()).status_code == 200  # an upload still works after heavy polling


def test_guessing_links_is_still_limited():
    c = make_client()
    codes = [c.get("/api/v1/portal/not-a-real-token").status_code for _ in range(35)]
    assert codes[0] == 404 and codes[-1] == 429


def test_student_never_sees_internal_errors_or_ai_fields(admin, monkeypatch):
    s, token = portal_token(admin)
    c = make_client()
    upload(c, token, "ssc", _png())
    monkeypatch.setattr(get_settings(), "groq_api_key", "k")

    def boom(*a, **k):
        raise FileNotFoundError(r"C:\srv\uploads\secret\path.png")

    monkeypatch.setattr(vision, "extract", boom)
    r = admin.post(f"/api/v1/admin/students/{s['id']}/extract-ai")
    assert r.json()[0]["status"] == "failed" and "secret" not in (r.json()[0]["remarks"] or "")  # not even staff get the path

    slot = c.get(f"/api/v1/portal/{token}").json()["slots"][2]["upload"]
    assert slot["remarks"] == "We could not read this document automatically. Our team will check it by hand."

    monkeypatch.setattr(vision, "extract", lambda *a, **k: vision.ExtractedDoc(**SSC))
    admin.post(f"/api/v1/admin/students/{s['id']}/extract-ai")
    admin.post(f"/api/v1/admin/students/{s['id']}/verify-rules")
    slot = c.get(f"/api/v1/portal/{token}").json()["slots"][2]["upload"]
    assert slot["extracted"] is None and slot["matrix"] == [] and slot["flags"] == []
    assert admin.get(f"/api/v1/admin/students/{s['id']}/documents").json()[0]["extracted"]  # staff still do


def test_approved_document_is_locked_for_the_student(admin):
    s, token = portal_token(admin)
    c = make_client()
    first = upload(c, token, "ssc", _png()).json()["id"]
    admin.post(f"/api/v1/admin/students/{s['id']}/uploads/{first}/review", json={"action": "APPROVE"})
    r = upload(c, token, "ssc", png_bytes(sharp_png(1100, 1500)))
    assert r.status_code == 400 and r.json()["detail"] == "This document has already been approved and locked"
    assert c.get(f"/api/v1/portal/{token}").json()["slots"][2]["upload"]["locked"] is True
    # after a rejection the student may replace it again
    admin.post(f"/api/v1/admin/students/{s['id']}/uploads/{first}/review", json={"action": "REJECT", "query_reason": "cut off"})
    assert upload(c, token, "ssc", _png()).status_code == 200


def test_replacing_a_document_deletes_the_old_file(admin):
    s, token = portal_token(admin)
    c = make_client()
    files = lambda: [p for p in (Path(get_settings().upload_dir) / s["id"]).rglob("*") if p.is_file()]
    first = upload(c, token, "ssc", _png()).json()["id"]
    assert len(files()) == 1
    second = upload(c, token, "ssc", png_bytes(sharp_png(1100, 1500))).json()["id"]
    assert first != second and len(files()) == 1  # only the current file is kept


# ── B: titles ──

@pytest.mark.parametrize("slot,title", [
    ("ssc", "All India Secondary School Examination"), ("ssc", "Indian Certificate of Secondary Education"), ("ssc", "NIOS Secondary Course Marksheet"),
    ("hsc", "All India Senior School Certificate Examination"), ("hsc", "Indian School Certificate Examination"), ("hsc", "International Baccalaureate Diploma"),
    ("caste", "Certificate of Caste"), ("ews", "Income and Asset Certificate"), ("gap", "Declaration"), ("pwd", "UDID Card"),
])
def test_other_boards_and_certificate_names_match_their_slot(slot, title):
    row = next(r for r in run_slot(slot, doc(extracted_document_title=title))["rows"] if r["field"] == "title")
    assert row["status"] == "MATCH", (slot, title, row)


def test_unrecognised_heading_warns_but_a_different_known_document_fails():
    res = run_slot("income", doc(extracted_document_title="Municipal Letter", extracted_father_name="SURESH PATIL", valid_till_date="2027-03-31"))
    row = next(r for r in res["rows"] if r["field"] == "title")
    assert row["status"] == "FUZZY_MATCH" and "verify manually" in row["remark"] and res["ok"]
    wrong = run_slot("income", doc(extracted_document_title="Domicile Certificate", extracted_father_name="SURESH PATIL", valid_till_date="2027-03-31"))
    assert status_of(wrong, "title") == "MISMATCH" and not wrong["ok"]


def test_borderline_result_is_left_for_an_admin(admin, monkeypatch):
    s, token = portal_token(admin)
    upload(make_client(), token, "ssc", _png())
    monkeypatch.setattr(get_settings(), "groq_api_key", "k")
    monkeypatch.setattr(vision, "extract", lambda *a, **k: vision.ExtractedDoc(**{**SSC, "extracted_student_name": "PATIL RAHUL SURESHH"}))
    admin.post(f"/api/v1/admin/students/{s['id']}/extract-ai")
    d = admin.post(f"/api/v1/admin/students/{s['id']}/verify-rules").json()[0]
    assert d["status"] == "extracted" and d["remarks"].startswith("Needs admin review")


# ── B: names ──

@pytest.mark.parametrize("a,b", [
    ("Rahul Kumar", "RAHUL SHARMA"), ("Amit Kumar", "AMIT VERMA"), ("Sunil Patil", "SUNITA PATIL"), ("Amit Patil", "AMIR PATIL"), ("Rahul Suresh", "RAHUL SHARMA"),
])
def test_different_people_sharing_a_first_name_do_not_pass(a, b):
    assert verify.name_match(a, b)[0] == "MISMATCH"


def test_real_variants_still_match():
    assert verify.name_match("Rahul Suresh Patil", "PATIL RAHUL SURESH") == ("MATCH", 100)
    assert verify.name_match("Rahul Suresh Patil", "Rahul Sures Patil")[0] == "FUZZY_MATCH"
    assert verify.name_match("Rahul Patil", "RAHUL SURESH PATIL")[0] == "FUZZY_MATCH"  # a missing middle name is borderline, not a pass


@pytest.mark.parametrize("registered,written,expected", [
    ("Suresh Patil", "SURESH KULKARNI", "MISMATCH"),
    ("Suresh Patil", "SURESH PATIL", "MATCH"),
    ("Suresh Patil", "SURESH", "MATCH"),
    ("Suresh Patil", "SURESH MAHADEO PATIL", "MATCH"),
    ("Suresh", "SURESH KULKARNI", "FUZZY_MATCH"),  # given name only: the second word may be the grandfather's, so an admin decides
    ("Suresh", "SURESH PATIL", "MATCH"),
    ("Suresh", "SURESH MAHADEO", "FUZZY_MATCH"),
    ("Suresh Patil", "SURESH MAHADEO", "MISMATCH"),
])
def test_fathers_surname_must_agree(registered, written, expected):
    assert verify.father_match(registered, written, None, "Rahul Suresh Patil")[0] == expected


# ── B: dates ──

@pytest.mark.parametrize("text", ["2008-03-14", "14/03/2008", "14-03-2008", "14.03.2008", "2008/03/14", " 14/3/2008 "])
def test_dates_in_common_indian_formats(text):
    assert str(verify.parse_date(text)) == "2008-03-14"


def test_unreadable_date_has_a_remark():
    assert verify.parse_date("March 14th") is None and verify.parse_date("31/02/2008") is None
    res = run_slot("lc", doc(extracted_student_name="RAHUL SURESH PATIL", extracted_dob="fourteenth March"))
    row = next(r for r in res["rows"] if r["field"] == "dob")
    assert row["status"] == "MISMATCH" and "could not be read" in row["remark"]
    ok = run_slot("lc", doc(extracted_student_name="RAHUL SURESH PATIL", extracted_dob="14/03/2008"))
    assert status_of(ok, "dob") == "MATCH"


# ── B: Groq robustness ──

def test_lenient_numbers_and_list_names():
    ex = vision.ExtractedDoc(extracted_marks_obtained="442/500", extracted_total_marks_or_percentage="88.4%", extracted_annual_income="₹1,20,000/-",
                             extracted_student_name=["RAHUL", "SURESH", "PATIL"])
    assert (ex.extracted_marks_obtained, ex.extracted_total_marks_or_percentage, ex.extracted_annual_income) == (442.0, 88.4, 120000.0)
    assert ex.extracted_student_name == "RAHUL SURESH PATIL"
    assert vision.ExtractedDoc(extracted_marks_obtained="absent").extracted_marks_obtained is None


class Reply:
    def __init__(self, status=200, body=None, headers=None):
        self.status_code, self._body, self.headers = status, body, headers or {}
        self.text = str(body)

    def json(self):
        if isinstance(self._body, Exception):
            raise self._body
        return self._body


GOOD = {"choices": [{"message": {"content": '{"extracted_student_name": "RAHUL"}'}}]}


def _extract(monkeypatch, replies):
    monkeypatch.setattr(get_settings(), "groq_api_key", "k")
    calls, waits = [], []
    it = iter(replies)

    def post(*a, **k):
        calls.append(1)
        r = next(it)
        if isinstance(r, Exception):
            raise r
        return r

    monkeypatch.setattr(vision.httpx, "post", post)
    monkeypatch.setattr(vision, "_sleep", waits.append)
    return calls, waits


def test_rate_limited_calls_are_retried_with_back_off(monkeypatch):
    calls, waits = _extract(monkeypatch, [Reply(429, {}, {"Retry-After": "7"}), Reply(503, {}), httpx.ConnectError("down"), Reply(200, GOOD)])
    assert vision.extract(_png(), "image/png").extracted_student_name == "RAHUL"
    assert len(calls) == 4 and waits == [7.0, 2.0, 4.0]  # Retry-After is honoured, then exponential


def test_gives_up_with_a_clear_message(monkeypatch):
    _extract(monkeypatch, [Reply(429, {})] * 4)
    with pytest.raises(vision.VisionError, match="busy"):
        vision.extract(_png(), "image/png")


@pytest.mark.parametrize("body", [{}, {"choices": []}, {"choices": [{"message": {"content": None}}]}, ValueError("not json")])
def test_malformed_answers_give_a_clear_error(monkeypatch, body):
    _extract(monkeypatch, [Reply(200, body)])
    with pytest.raises(vision.VisionError):
        vision.extract(_png(), "image/png")


def test_bulk_extraction_is_spaced_out(admin, monkeypatch):
    s, token = portal_token(admin)
    c = make_client()
    for k in ("ssc", "hsc", "lc"):
        upload(c, token, k, _png())
    monkeypatch.setattr(get_settings(), "groq_api_key", "k")
    waits = []
    monkeypatch.setattr(vision, "_sleep", waits.append)
    monkeypatch.setattr(vision, "extract", lambda *a, **k: vision.ExtractedDoc(**SSC))
    admin.post(f"/api/v1/admin/students/{s['id']}/extract-ai")
    assert waits == [vision.CALL_GAP_S] * 2


# ── C: admin flow ──

def test_details_can_be_corrected_after_a_rejection(admin):
    s, token = portal_token(admin)
    c = make_client()
    first = upload(c, token, "ssc", _png()).json()["id"]
    admin.post(f"/api/v1/admin/students/{s['id']}/uploads/{first}/review", json={"action": "REJECT", "query_reason": "name is wrong"})
    assert admin.get(f"/api/v1/students/{s['id']}").json()["student"]["status"] == "needs_reupload"
    r = admin.patch(f"/api/v1/students/{s['id']}", json={**STUDENT, "student_name_ssc": "Rahul Suresh Patel"})
    assert r.status_code == 200 and r.json()["name"] == "Rahul Suresh Patel"


def test_status_moves_to_submitted_then_reviewed(admin):
    s, token = portal_token(admin)
    c = make_client()
    slots = c.get(f"/api/v1/portal/{token}").json()["slots"]
    required = [x["key"] for x in slots if x["required"]]
    ids = []
    for i, k in enumerate(required):
        ids.append(upload(c, token, k, _png()).json()["id"])
        want = "uploading" if i < len(required) - 1 else "submitted"
        assert admin.get(f"/api/v1/students/{s['id']}").json()["student"]["status"] == want
    for i, uid in enumerate(ids):
        admin.post(f"/api/v1/admin/students/{s['id']}/uploads/{uid}/review", json={"action": "APPROVE"})
    assert admin.get(f"/api/v1/students/{s['id']}").json()["student"]["status"] == "reviewed"
    assert admin.patch(f"/api/v1/students/{s['id']}", json=STUDENT).status_code == 409  # finished, so locked


def _csv_row(email, mobile, category="General", board="CBSE"):
    return f"Anita Rao,Ramesh Rao,01-06-2008,{board},{board},{category},no,no,{email},{mobile},80,75"


def test_csv_accepts_dropdown_labels_and_other_delimiters(admin):
    head = "student_name_ssc,father_name,dob,ssc_board,hsc_board,category,defence_quota,pwd_quota,email,mobile,ssc_total_marks,hsc_total_marks"
    for i, (sep, cat, board) in enumerate([(",", "Open / General", "cbse"), (";", "NT-B (NT-1)", "ICSE"), ("\t", "VJ / DT (A)", "Maharashtra State Board")]):
        text = "\n".join([head, _csv_row(f"d{i}@gmail.com", f"98000000{i}0", cat, board)]).replace(",", sep) if sep != "," else "\n".join([head, _csv_row(f"d{i}@gmail.com", f"98000000{i}0", cat, board)])
        r = admin.post("/api/v1/students/bulk", files={"file": ("s.csv", text.encode(), "text/csv")}).json()
        assert r["valid_rows"] == 1, (sep, r["rows"])


def test_labels_are_stored_as_canonical_values(admin):
    r = admin.post("/api/v1/students", json={**STUDENT, "category": "NT-B (NT-1)", "ssc_board": "icse / cisce", "hsc_board": "ISC"})
    assert r.status_code == 201, r.text
    assert (r.json()["category"], r.json()["ssc_board"], r.json()["hsc_board"]) == ("NT-B", "ICSE / CISCE", "ICSE / ISC")


def test_super_admin_can_make_a_year_current(admin):
    new = admin.post("/api/v1/admission-years", json={"label": "2027-28"}).json()
    assert new["is_active"] is False
    r = admin.post(f"/api/v1/admission-years/{new['id']}/make-current")
    assert r.status_code == 200 and r.json()["is_active"] is True
    years = admin.get("/api/v1/admission-years").json()
    assert [y["label"] for y in years if y["is_active"]] == ["2027-28"]
    assert admin.post("/api/v1/admission-years/9999/make-current").status_code == 404


# ═══════════════ Batch 2: cloud readiness ═══════════════

import os
import subprocess
import sys
import types

import cv2
import pymupdf
from sqlalchemy import select

from app import ratelimit
from app.config import Settings
from app.db import SessionLocal, engine_kwargs
from app.documents import backfill_file_bytes
from app.models import AuditLog, Upload
from app.precheck import QualityError, analyse, image_size

from .test_documents import pdf_bytes


# ── database URL ──

@pytest.mark.parametrize("given,expected", [
    ("postgres://u:p@db.x.supabase.co:5432/postgres", "postgresql+psycopg://u:p@db.x.supabase.co:5432/postgres"),
    ("postgresql://u:p@h/db?sslmode=require", "postgresql+psycopg://u:p@h/db?sslmode=require"),
    ("postgresql+psycopg://u:p@h/db", "postgresql+psycopg://u:p@h/db"),
    ("sqlite:///:memory:", "sqlite:///:memory:"),
])
def test_database_url_scheme_is_normalised(given, expected):
    assert Settings(AV_DATABASE_URL=given).database_url == expected


def test_plain_database_url_is_a_fallback_and_the_av_one_wins(monkeypatch):
    monkeypatch.delenv("AV_DATABASE_URL", raising=False)
    monkeypatch.setenv("DATABASE_URL", "postgres://a:b@host/d")
    assert Settings(_env_file=None).database_url == "postgresql+psycopg://a:b@host/d"
    monkeypatch.setenv("AV_DATABASE_URL", "postgresql://x:y@other/d")
    assert Settings(_env_file=None).database_url == "postgresql+psycopg://x:y@other/d"


def test_engine_options_for_cloud_databases():
    plain = engine_kwargs("postgresql+psycopg://u:p@db.example.com/postgres")
    assert plain["pool_pre_ping"] is True and "connect_args" not in plain
    for url in ("postgresql+psycopg://u:p@aws-0-eu.pooler.supabase.com:5432/postgres", "postgresql+psycopg://u:p@h:6543/postgres"):
        kw = engine_kwargs(url)
        assert kw["pool_pre_ping"] is True and kw["connect_args"] == {"prepare_threshold": None}


# ── files survive a wiped disk ──

def _disk(up_id):
    with SessionLocal() as db:
        up = db.get(Upload, up_id)
        return Path(get_settings().upload_dir) / up.file_key, up.file_bytes


def test_file_bytes_are_stored_and_files_come_back_after_the_disk_is_wiped(admin, monkeypatch):
    s, token = portal_token(admin)
    data = pdf_bytes()
    up_id = upload(make_client(), token, "ssc", data, "m.pdf", "application/pdf").json()["id"]
    path, stored = _disk(up_id)
    assert stored == data
    png = path.with_name(path.name + ".png")
    base = f"/api/v1/admin/students/{s['id']}"

    def wipe():  # the container restarted: the disk is empty
        path.unlink(missing_ok=True)
        png.unlink(missing_ok=True)

    wipe()
    assert admin.get(f"{base}/documents/{up_id}/file").headers["content-type"] == "image/png"  # preview, regenerated from the PDF
    wipe()
    r = admin.get(f"{base}/documents/{up_id}/download")
    assert r.status_code == 200 and r.content == data
    wipe()
    assert admin.get(f"{base}/uploads/download-all-pdf").status_code == 200
    wipe()
    seen = []
    monkeypatch.setattr(get_settings(), "groq_api_key", "k")
    monkeypatch.setattr(vision, "extract", lambda image, mime, key=None: seen.append(image[:4]) or vision.ExtractedDoc(**SSC))
    assert admin.post(f"{base}/extract-ai").status_code == 200 and seen == [b"\x89PNG"]


def test_missing_everywhere_is_a_404_not_a_crash(admin):
    s, token = portal_token(admin)
    up_id = upload(make_client(), token, "ssc", _png()).json()["id"]
    path, _ = _disk(up_id)
    path.unlink()
    with SessionLocal() as db:
        db.get(Upload, up_id).file_bytes = None
        db.commit()
    assert admin.get(f"/api/v1/admin/students/{s['id']}/documents/{up_id}/file").status_code == 404


def test_existing_files_are_backfilled_and_replaced_ones_are_dropped(admin):
    s, token = portal_token(admin)
    c = make_client()
    first = upload(c, token, "ssc", _png()).json()["id"]
    _, data = _disk(first)
    with SessionLocal() as db:
        db.get(Upload, first).file_bytes = None  # an upload made before the column existed
        db.commit()
        assert backfill_file_bytes(db) >= 1
    assert _disk(first)[1] == data
    upload(c, token, "ssc", png_bytes(sharp_png(1100, 1500)))
    assert _disk(first)[1] is None  # superseded: no longer kept


def test_listing_uploads_does_not_load_the_bytes(admin):
    from sqlalchemy import inspect

    s, token = portal_token(admin)
    upload(make_client(), token, "ssc", _png())
    with SessionLocal() as db:
        up = db.execute(select(Upload)).scalars().first()
        assert "file_bytes" in inspect(up).unloaded


# ── production settings ──

def _boot(**env):
    code = "from app.main import app; print(app.docs_url, app.openapi_url, [r.path for r in app.routes if 'outbox' in getattr(r, 'path', '')])"
    base = {k: v for k, v in os.environ.items() if not k.startswith("AV_")}
    return subprocess.run([sys.executable, "-c", code], cwd=str(Path(__file__).parent.parent), env={**base, "AV_DATABASE_URL": "sqlite:///:memory:", **env},
                          capture_output=True, text=True)


def test_production_hides_docs_and_dev_routes_and_rejects_the_default_key():
    ok = _boot(AV_ENV="prod", AV_SECRET_KEY="x" * 48)
    assert ok.returncode == 0 and ok.stdout.strip().endswith("None None []"), ok.stderr[-300:]
    bad = _boot(AV_ENV="prod")
    assert bad.returncode != 0 and "AV_SECRET_KEY" in bad.stderr
    dev = _boot(AV_ENV="dev")
    assert "/api/v1/docs" in dev.stdout and "outbox" in dev.stdout


# ── rate limiter ──

def test_idle_rate_limit_keys_are_evicted(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(ratelimit, "time", types.SimpleNamespace(monotonic=lambda: clock[0]))
    lim = ratelimit.RateLimiter()
    for i in range(500):
        lim.hit(f"ip:{i}", limit=5, window_s=60)
    assert len(lim._hits) == 500
    clock[0] += 200
    lim.hit("fresh", limit=5, window_s=60)
    assert set(lim._hits) == {"fresh"} and set(lim._window) == {"fresh"}


def _req(headers):
    from starlette.requests import Request

    return Request({"type": "http", "headers": [(k.encode(), v.encode()) for k, v in headers.items()], "client": ("9.9.9.9", 1)})


def test_forwarded_headers_are_only_trusted_when_configured(monkeypatch):
    spoof = _req({"x-forwarded-for": "1.2.3.4, 5.6.7.8"})
    assert ratelimit.client_ip(spoof) == "1.2.3.4"
    monkeypatch.setattr(get_settings(), "trust_proxy_headers", False)
    assert ratelimit.client_ip(spoof) == "9.9.9.9"


def test_login_lockout_is_per_email_and_address(admin):
    c = make_client()
    bad = lambda ip: c.post("/api/v1/auth/admin/login", json={"email": "boss@example.org", "password": "wrong-password"}, headers={"cf-connecting-ip": ip})
    for _ in range(5):
        assert bad("10.0.0.1").status_code == 401
    assert bad("10.0.0.1").status_code == 429  # the attacker is locked out
    ok = c.post("/api/v1/auth/admin/login", json={"email": "boss@example.org", "password": "Sup3rSecret!pw"}, headers={"cf-connecting-ip": "10.0.0.2"})
    assert ok.status_code == 200  # the real admin, elsewhere, is not


# ── session idle timeout ──

def test_background_polls_do_not_extend_the_session(admin):
    assert "set-cookie" in admin.get("/api/v1/auth/admin/me").headers
    quiet = admin.get("/api/v1/auth/admin/me", headers={"X-AV-Background-Poll": "1"})
    assert quiet.status_code == 200 and "set-cookie" not in quiet.headers


# ── image bombs and the download audit ──

def test_oversized_images_are_rejected_before_decoding():
    png = bytearray(_png())
    png[16:24] = (60000).to_bytes(4, "big") + (60000).to_bytes(4, "big")
    assert image_size(bytes(png)) == (60000, 60000)
    with pytest.raises(QualityError, match="too large"):
        analyse(bytes(png), ".png")
    jpg = cv2.imencode(".jpg", sharp_png(300, 200))[1].tobytes()
    assert image_size(jpg) == (300, 200)
    assert analyse(_png(), ".png")[1] == 1


def test_a_huge_pdf_page_is_refused_and_a_normal_one_is_not():
    doc = pymupdf.open()
    doc.new_page(width=14400, height=14400)
    with pytest.raises(QualityError, match="too large"):
        analyse(doc.tobytes(), ".pdf")
    assert analyse(pdf_bytes(), ".pdf")[0].startswith(b"\x89PNG")


def test_admin_downloads_are_audited(admin):
    s, token = portal_token(admin)
    up_id = upload(make_client(), token, "ssc", _png()).json()["id"]
    base = f"/api/v1/admin/students/{s['id']}"
    assert admin.get(f"{base}/documents/{up_id}/download").status_code == 200
    assert admin.get(f"{base}/uploads/download-all-pdf").status_code == 200
    with SessionLocal() as db:
        rows = db.execute(select(AuditLog.action, AuditLog.entity_id, AuditLog.detail_json).where(AuditLog.action.like("document.downloaded%"))).all()
    assert sorted(r[0] for r in rows) == ["document.downloaded", "document.downloaded_all"] and all(r[1] == s["id"] for r in rows)
    assert next(r for r in rows if r[0] == "document.downloaded")[2]["upload_id"] == up_id
