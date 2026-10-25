from datetime import date

import cv2
import numpy as np
import pymupdf

from app import gemini, verify
from app.config import get_settings

from .conftest import STUDENT, last_email, link_token, make_client

TODAY = date(2026, 10, 25)
FACTS = {
    "name": "Rahul Suresh Patil", "father_name": "Suresh Patil", "dob": date(2008, 3, 14), "board": "Maharashtra State Board",
    "category": "OBC", "ssc_total_marks": 88.4, "hsc_total_marks": 82.5, "cet_marks": None, "jee_marks": None,
}
SSC = {
    "document_type_detected": "SSC Marksheet", "extracted_student_name": "PATIL RAHUL SURESH", "extracted_father_name": None,
    "extracted_dob": "2008-03-14", "extracted_board_or_authority": "Maharashtra State Board of Secondary & Higher Secondary Education, Pune",
    "extracted_marks_obtained": 442.0, "extracted_total_marks_or_percentage": 88.4,
}


def status_of(res, field):
    return next(r["status"] for r in res["rows"] if r["field"] == field)


# ── rule engine ──

def test_name_order_and_honorifics():
    assert verify.name_match("Rahul Suresh Patil", "PATIL RAHUL SURESH") == ("MATCH", 100)
    assert verify.name_match("Rahul Suresh Patil", "KUMAR RAHUL SURESH PATIL")[0] == "MATCH"
    assert verify.name_match("Rahul Suresh Patil", "Rahul Sures Patil")[0] == "FUZZY_MATCH"
    assert verify.name_match("Rahul Suresh Patil", "AMIT SURESH PATIL")[0] == "MISMATCH"  # sibling
    assert verify.name_match("Rahul Suresh Patil", None)[0] == "MISSING"


def test_ssc_all_match_and_father_from_name_tokens():
    res = verify.run_rules(FACTS, {"ssc": SSC}, TODAY)["ssc"]
    assert res["ok"], res["rows"]
    assert status_of(res, "father") == "FUZZY_MATCH"  # "Suresh Patil" vs the last token SURESH of SURNAME FIRST FATHER


def test_wrong_dob_board_and_marks_are_flagged():
    ex = {**SSC, "extracted_dob": "2008-03-15", "extracted_board_or_authority": "CBSE", "extracted_total_marks_or_percentage": 70, "extracted_marks_obtained": 350}
    res = verify.run_rules(FACTS, {"ssc": ex}, TODAY)["ssc"]
    assert not res["ok"]
    assert [status_of(res, f) for f in ("dob", "board", "marks")] == ["MISMATCH"] * 3
    assert "Date of birth" in verify.remarks(res)


def test_category_synonyms_and_expiry():
    caste = {"document_type_detected": "Caste Certificate", "extracted_student_name": "RAHUL SURESH PATIL",
             "extracted_caste_category": "Other Backward Class", "issue_date": "2025-01-01", "valid_till_date": "2026-01-01"}
    res = verify.run_rules(FACTS, {"caste": caste}, TODAY)["caste"]
    assert status_of(res, "category") == "MATCH"
    assert res["flags"] == ["EXPIRED"] and not res["ok"]
    assert verify.norm_category("VJ-A") == "VJNT" and verify.norm_category("Scheduled Caste") == "SC"


def test_cross_document_identity_mismatch():
    lc = {"document_type_detected": "LC", "extracted_student_name": "AMIT SURESH PATIL", "extracted_dob": "2010-05-05"}
    out = verify.run_rules(FACTS, {"ssc": SSC, "lc": lc}, TODAY)
    assert "CROSS_DOC_IDENTITY_MISMATCH" in out["lc"]["flags"]
    assert status_of(out["lc"], "cross_doc") == "MISMATCH" and out["ssc"]["ok"]


# ── upload pipeline ──

def sharp_png(w=1000, h=1400):
    img = np.full((h, w, 3), 255, np.uint8)
    for i in range(40):
        cv2.putText(img, f"SSC MARKSHEET PATIL RAHUL SURESH {i}", (30, 40 + i * 33), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 0, 0), 2)
    return img


def png_bytes(img):
    return cv2.imencode(".png", img)[1].tobytes()


def pdf_bytes():
    doc = pymupdf.open()
    page = doc.new_page()
    for i in range(45):
        page.insert_text((50, 60 + i * 16), f"SSC MARKSHEET PATIL RAHUL SURESH line {i}", fontsize=12)
    return doc.tobytes()


def portal_token(admin):
    s = admin.post("/api/v1/students", json=STUDENT).json()
    return s, link_token(last_email("rahul@gmail.com"))


def upload(c, token, key, data, name="doc.png", ctype="image/png"):
    return c.post(f"/api/v1/portal/{token}/upload/{key}", files={"file": (name, data, ctype)})


def test_checklist_follows_registration(admin):
    _, token = portal_token(admin)  # OBC, no quotas, no CET/JEE
    p = make_client().get(f"/api/v1/portal/{token}").json()
    assert [s["key"] for s in p["slots"]] == ["ssc", "hsc", "lc", "caste", "caste_validity"]
    assert p["overall_status"] == "Awaiting uploads" and p["category"] == "OBC"

    admin.post("/api/v1/students", json={**STUDENT, "email": "g@gmail.com", "mobile": None, "category": "General", "defence_quota": True, "pwd_quota": True, "cet_marks": 150})
    p2 = make_client().get(f"/api/v1/portal/{link_token(last_email('g@gmail.com'))}").json()
    assert [s["key"] for s in p2["slots"]] == ["ssc", "hsc", "lc", "cet_jee", "defence", "pwd"]


def test_portal_open_marks_link_opened_and_flag_can_require_code(admin):
    s, token = portal_token(admin)
    c = make_client()
    assert c.get(f"/api/v1/portal/{token}").status_code == 200
    assert admin.get(f"/api/v1/students/{s['id']}").json()["student"]["status"] == "link_opened"
    assert c.get("/api/v1/portal/not-a-token").status_code == 404

    settings = get_settings()
    settings.direct_portal_access = False
    try:
        assert c.get(f"/api/v1/portal/{token}").status_code == 401
    finally:
        settings.direct_portal_access = True


def test_upload_rejects_bad_files_and_accepts_png_and_pdf(admin):
    _, token = portal_token(admin)
    c = make_client()
    blurry = cv2.GaussianBlur(sharp_png(), (0, 0), 14)
    assert "blurry" in upload(c, token, "ssc", png_bytes(blurry)).json()["detail"]
    assert "too small" in upload(c, token, "ssc", png_bytes(sharp_png(300, 400))).json()["detail"]
    assert upload(c, token, "ssc", b"hello", "x.txt", "text/plain").status_code == 415
    assert upload(c, token, "ssc", b"not a pdf", "x.pdf", "application/pdf").status_code == 422
    assert upload(c, token, "defence", png_bytes(sharp_png())).status_code == 404  # not on this checklist

    ok = upload(c, token, "ssc", png_bytes(sharp_png()))
    assert ok.status_code == 200 and ok.json()["status"] == "uploaded" and ok.json()["quality_score"] > 100
    again = upload(c, token, "ssc", pdf_bytes(), "ssc.pdf", "application/pdf")  # replaces the PNG
    assert again.status_code == 200
    slots = c.get(f"/api/v1/portal/{token}").json()["slots"]
    assert slots[0]["upload"]["filename"] == "ssc.pdf" and c.get(f"/api/v1/portal/{token}").json()["overall_status"] == "Uploaded"


def test_copy_link_matches_emailed_link(admin):
    s, token = portal_token(admin)
    url = admin.get(f"/api/v1/admin/students/{s['id']}/upload-link").json()["url"]
    assert url.endswith(f"/portal/{token}")
    admin.post(f"/api/v1/students/{s['id']}/invite/revoke")
    assert admin.get(f"/api/v1/admin/students/{s['id']}/upload-link").status_code == 409


def test_extract_then_verify_end_to_end(admin, monkeypatch):
    s, token = portal_token(admin)
    c = make_client()
    ids = {k: upload(c, token, k, png_bytes(sharp_png())).json()["id"] for k in ("ssc", "lc", "caste")}
    base = f"/api/v1/admin/students/{s['id']}"

    assert admin.post(f"{base}/verify-rules").status_code == 409  # nothing extracted yet
    monkeypatch.setattr(get_settings(), "gemini_api_key", "")
    assert admin.post(f"{base}/extract-gemini").status_code == 503

    fake = {
        "ssc": SSC,
        "lc": {"document_type_detected": "LC", "extracted_student_name": "RAHUL SURESH PATIL", "extracted_father_name": "SURESH PATIL", "extracted_dob": "2008-03-14"},
        "caste": {"document_type_detected": "Caste Certificate", "extracted_student_name": "SAMEER SURESH PATIL", "extracted_caste_category": "OBC"},
    }
    seen = []

    def fake_extract(image, mime):
        seen.append(mime)
        assert image[:4] == b"\x89PNG"
        key = next(k for k, i in ids.items() if i == current["id"])
        return gemini.ExtractedDoc(**fake[key])

    monkeypatch.setattr(gemini, "extract", fake_extract)
    for key, uid in ids.items():
        current = {"id": uid}
        r = admin.post(f"{base}/extract-gemini", params={"upload_id": uid})
        assert r.status_code == 200, r.text
    docs = {d["doc_key"]: d for d in admin.get(f"{base}/documents").json()}
    assert {d["status"] for d in docs.values()} == {"extracted"} and docs["ssc"]["extracted"]["extracted_dob"] == "2008-03-14"

    r = admin.post(f"{base}/verify-rules")
    assert r.status_code == 200, r.text
    docs = {d["doc_key"]: d for d in r.json()}
    assert docs["ssc"]["status"] == "verified" and docs["lc"]["status"] == "verified"
    assert docs["caste"]["status"] == "mismatch" and "CROSS_DOC_IDENTITY_MISMATCH" in docs["caste"]["flags"]
    assert "Student name" in docs["caste"]["remarks"]

    p = c.get(f"/api/v1/portal/{token}").json()
    assert p["overall_status"] == "Mismatch Found"
    assert p["slots"][0]["upload"]["matrix"][0]["status"] in ("MATCH", "FUZZY_MATCH")
    assert admin.get(f"{base}/documents/{ids['ssc']}/file").headers["content-type"] == "image/png"
