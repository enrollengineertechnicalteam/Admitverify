from datetime import date

import cv2
import numpy as np
import pymupdf
import pytest

from app import verify, vision
from app.config import get_settings
from app.documents import BLURRY_WARNING

from .conftest import STUDENT, last_email, link_token, make_client, sign_in

BLURRY = "The document is very blurry, Try manualy verifying"
SSC_SLOT = 2  # the checklist always starts mht_cet, jee, ssc
TODAY = date(2026, 10, 25)
FACTS = {
    "name": "Rahul Suresh Patil", "father_name": "Suresh Patil", "dob": date(2008, 3, 14), "ssc_board": "Maharashtra State Board", "hsc_board": "Maharashtra State Board",
    "category": "OBC", "ssc_total_marks": 88.4, "hsc_total_marks": 82.5, "cet_marks": None, "jee_marks": None,
}
SSC = {
    "document_type_detected": "SSC Marksheet", "extracted_student_name": "PATIL RAHUL SURESH", "extracted_father_name": None,
    "extracted_dob": "2008-03-14", "extracted_board_or_authority": "Maharashtra State Board of Secondary & Higher Secondary Education, Pune",
    "extracted_marks_obtained": 442.0, "extracted_total_marks_or_percentage": 88.4,
}


def status_of(res, field):
    return next(r["status"] for r in res["rows"] if r["field"] == field)


def fields(res):
    """The compared fields, without the document-title row that every matrix starts with."""
    return [r["field"] for r in res["rows"] if r["field"] != "title"]


# ── rule engine ──

def test_name_order_and_honorifics():
    assert verify.name_match("Rahul Suresh Patil", "PATIL RAHUL SURESH") == ("MATCH", 100)
    assert verify.name_match("Rahul Suresh Patil", "KUMAR RAHUL SURESH PATIL")[0] == "MATCH"
    assert verify.name_match("Rahul Suresh Patil", "Rahul Sures Patil")[0] == "FUZZY_MATCH"
    assert verify.name_match("Rahul Suresh Patil", "AMIT SURESH PATIL")[0] == "MISMATCH"  # sibling
    assert verify.name_match("Rahul Suresh Patil", None)[0] == "MISSING"


def test_ssc_all_match():
    res = verify.run_rules(FACTS, {"ssc": SSC}, TODAY)["ssc"]
    assert res["ok"], res["rows"]
    assert fields(res) == ["name", "board"]  # no father, DOB or marks on the SSC


def test_ssc_skips_father_dob_and_marks_but_still_checks_name_and_board():
    ssc = {**SSC, "extracted_father_name": "SOMEONE ELSE", "extracted_dob": "1999-01-01",
           "extracted_marks_obtained": 1.0, "extracted_total_marks_or_percentage": 2.0}
    res = verify.run_rules(FACTS, {"ssc": ssc}, TODAY)["ssc"]
    assert fields(res) == ["name", "board"] and res["ok"]
    wrong_name = verify.run_rules(FACTS, {"ssc": {**SSC, "extracted_student_name": "AMIT SURESH PATIL"}}, TODAY)["ssc"]
    assert status_of(wrong_name, "name") == "MISMATCH"
    wrong_board = verify.run_rules(FACTS, {"ssc": {**SSC, "extracted_board_or_authority": "CBSE"}}, TODAY)["ssc"]
    assert status_of(wrong_board, "board") == "MISMATCH" and not wrong_board["ok"]


def test_lc_and_hsc_still_check_dob_and_marks():
    lc = {"document_type_detected": "LC", "extracted_student_name": "PATIL RAHUL SURESH", "extracted_father_name": "SURESH PATIL", "extracted_dob": "2008-03-15"}
    assert status_of(verify.run_rules(FACTS, {"lc": lc}, TODAY)["lc"], "dob") == "MISMATCH"
    assert verify.run_rules(FACTS, {"lc": {**lc, "extracted_dob": "2008-03-14"}}, TODAY)["lc"]["ok"]
    hsc = {"document_type_detected": "HSC", "extracted_student_name": "PATIL RAHUL SURESH", "extracted_board_or_authority": "Maharashtra State Board",
           "extracted_marks_obtained": 400, "extracted_total_marks_or_percentage": 70}
    assert status_of(verify.run_rules(FACTS, {"hsc": hsc}, TODAY)["hsc"], "marks") == "MISMATCH"


def test_cross_doc_dob_anchor_is_the_lc_not_the_ssc():
    ssc = {**SSC, "extracted_dob": "1999-01-01"}
    lc = {"document_type_detected": "LC", "extracted_student_name": "PATIL RAHUL SURESH", "extracted_dob": "2008-03-14"}
    caste = {"document_type_detected": "Caste Certificate", "extracted_student_name": "RAHUL SURESH PATIL",
             "extracted_caste_category": "Other Backward Class", "extracted_dob": "2008-03-14"}
    assert verify.run_rules(FACTS, {"ssc": ssc, "caste": caste}, TODAY)["caste"]["flags"] == []  # no LC, so no DOB anchor
    out = verify.run_rules(FACTS, {"ssc": ssc, "lc": lc, "caste": {**caste, "extracted_dob": "2008-05-05"}}, TODAY)
    assert "CROSS_DOC_IDENTITY_MISMATCH" in out["caste"]["flags"]


def category_status(registered, text, key="caste"):
    ex = {"document_type_detected": "Caste Certificate", "extracted_student_name": "RAHUL SURESH PATIL", "extracted_caste_category": text}
    return status_of(verify.run_rules({**FACTS, "category": registered}, {key: ex}, TODAY)[key], "category")


@pytest.mark.parametrize("key", ["caste", "caste_validity"])
@pytest.mark.parametrize("registered,text", [
    ("SEBC", "Maratha - Socially and Educationally Backward Class"), ("SEBC", "Maratha, Socially and Educationally Backward Class (SEBC)"),
    ("OBC", "Kunbi - Other Backward Class"), ("OBC", "Other Backward Class"), ("OBC", "OTHER BACKWARD CLASSES (OBC)"), ("SEBC", "Socially & Educationally Backward Class"),
    ("SBC", "Special Backward Category"), ("VJNT", "Nomadic Tribes (B)"), ("VJNT", "Vimukta Jati"), ("SC", "Scheduled Caste"),
    ("ST", "Scheduled Tribe"), ("EWS", "Economically Weaker Section"),
])
def test_full_form_category_matches(key, registered, text):
    assert category_status(registered, text, key) == "MATCH"


@pytest.mark.parametrize("key", ["caste", "caste_validity"])
@pytest.mark.parametrize("registered,text", [
    ("OBC", "OBC"), ("SC", "SC"), ("SEBC", "SEBC"), ("OBC", "Scheduled Caste"), ("SC", "Scheduled Tribe"),
    ("OBC", "Special Backward Category"), ("SBC", "Other Backward Class"), ("SEBC", "Maratha Caste/Tribes"),
    ("OBC", "Socially and Educationally Backward Class"), ("SEBC", "Other Backward Class"),
])
def test_short_form_or_wrong_caste_is_rejected(key, registered, text):
    assert category_status(registered, text, key) == "MISMATCH"


def category_row(registered, text):
    ex = {"document_type_detected": "Caste Certificate", "extracted_student_name": "RAHUL SURESH PATIL", "extracted_caste_category": text}
    res = verify.run_rules({**FACTS, "category": registered}, {"caste": ex}, TODAY)["caste"]
    return next(r for r in res["rows"] if r["field"] == "category")


def test_category_failure_message_names_the_registered_category():
    sebc = category_row("SEBC", "Maratha Caste/Tribes")
    assert sebc["status"] == "MISMATCH" and sebc["registered"] == "Socially and Educationally Backward Class"
    assert sebc["remark"] == ("Full form 'Socially and Educationally Backward Class' (for registered category SEBC) "
                              "not found in document; abbreviations are not accepted.")
    assert "OBC" not in sebc["remark"]
    obc = category_row("OBC", "OBC")
    assert "Full form 'Other Backward Class' (for registered category OBC)" in obc["remark"] and "SEBC" not in obc["remark"]
    wrong = category_row("OBC", "Maratha - Socially and Educationally Backward Class")
    assert wrong["status"] == "MISMATCH" and "The document says Socially and Educationally Backward Class." in wrong["remark"]
    assert category_row("SEBC", "Maratha - Socially and Educationally Backward Class")["status"] == "MATCH"


def test_missing_category_and_expiry():
    assert category_status("OBC", None) == "MISSING"
    caste = {"document_type_detected": "Caste Certificate", "extracted_student_name": "RAHUL SURESH PATIL",
             "extracted_caste_category": "Other Backward Class", "issue_date": "2025-01-01", "valid_till_date": "2026-01-01"}
    res = verify.run_rules(FACTS, {"caste": caste}, TODAY)["caste"]
    assert status_of(res, "category") == "MATCH" and res["flags"] == ["EXPIRED"] and not res["ok"]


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


def upload_draft(c, token, key, data, name="doc.png", ctype="image/png"):
    return c.post(f"/api/v1/portal/{token}/upload/{key}", files={"file": (name, data, ctype)})


def upload(c, token, key, data, name="doc.png", ctype="image/png"):
    """Uploads and shares at once, so the admin sees it; upload_draft keeps it hidden."""
    r = upload_draft(c, token, key, data, name, ctype)
    if r.status_code == 200:
        assert c.post(f"/api/v1/portal/{token}/share-documents", json={"consent_accepted": True}).status_code == 200
    return r


BASE = ["mht_cet", "jee", "ssc", "hsc", "lc"]
TAIL = ["income", "domicile", "gap"]
_n = [0]


def keys_for(admin, **over):
    _n[0] += 1
    body = {**STUDENT, "email": f"cl{_n[0]}@gmail.com", "mobile": f"90000{_n[0]:05d}", **over}
    assert admin.post("/api/v1/students", json=body).status_code == 201
    portal = make_client().get(f"/api/v1/portal/{link_token(last_email(body['email']))}").json()
    return [(x["key"], x["required"]) for x in portal["slots"]]


@pytest.mark.parametrize("category,extra", [
    ("General", []), ("OPEN", []), ("EWS", ["ews"]),
    ("SC", ["caste", "caste_validity"]), ("ST", ["caste", "caste_validity"]),
    ("VJ", ["caste", "caste_validity", "ncl"]), ("NT", ["caste", "caste_validity", "ncl"]), ("VJNT", ["caste", "caste_validity", "ncl"]),
    ("NT-B", ["caste", "caste_validity", "ncl"]), ("NT-C", ["caste", "caste_validity", "ncl"]), ("NT-D", ["caste", "caste_validity", "ncl"]),
    ("OBC", ["caste", "caste_validity", "ncl"]), ("SEBC", ["caste", "caste_validity", "ncl"]), ("SBC", ["caste", "caste_validity", "ncl"]),
])
def test_checklist_follows_the_category_matrix(admin, category, extra):
    keys = [k for k, _ in keys_for(admin, category=category)]
    assert sorted(keys) == sorted(BASE + extra + TAIL)  # everything else (caste, validity, NCL, EWS) is hidden


def test_quotas_add_their_certificates(admin):
    assert [k for k, _ in keys_for(admin, category="General")][-1] == "gap"
    both = [k for k, _ in keys_for(admin, category="General", defence_quota=True, pwd_quota=True)]
    assert both[-2:] == ["defence", "pwd"]
    assert "defence" in [k for k, _ in keys_for(admin, defence_quota=True)] and "pwd" not in [k for k, _ in keys_for(admin, defence_quota=True)]
    assert "defence" not in [k for k, _ in keys_for(admin, pwd_quota=True)]


def test_optional_documents_are_labelled_and_jee_follows_registered_marks(admin):
    required = dict(keys_for(admin, category="OBC"))
    assert required["gap"] is False and required["jee"] is False  # no JEE marks registered
    assert all(v for k, v in required.items() if k not in ("gap", "jee"))
    assert dict(keys_for(admin, jee_marks=91.2))["jee"] is True
    assert dict(keys_for(admin, cet_marks=95))["jee"] is False and dict(keys_for(admin, cet_marks=95))["mht_cet"] is True


def test_open_is_stored_as_general(admin):
    r = admin.post("/api/v1/students", json={**STUDENT, "category": "OPEN"})
    assert r.status_code == 201 and r.json()["category"] == "General"
    assert admin.post("/api/v1/students", json={**STUDENT, "email": "z@gmail.com", "category": "Brahmin"}).status_code == 422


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
    blurry = upload(c, token, "ssc", png_bytes(cv2.GaussianBlur(sharp_png(), (0, 0), 14)))  # kept, but flagged
    assert blurry.status_code == 200 and blurry.json()["quality_warning"] == BLURRY
    assert upload(c, token, "ssc", png_bytes(sharp_png(300, 400))).json()["quality_warning"] == BLURRY  # tiny scan
    assert upload(c, token, "ssc", b"hello", "x.txt", "text/plain").status_code == 415
    assert upload(c, token, "ssc", b"not a pdf", "x.pdf", "application/pdf").status_code == 422
    assert upload(c, token, "defence", png_bytes(sharp_png())).status_code == 404  # not on this checklist

    ok = upload(c, token, "ssc", png_bytes(sharp_png()))
    assert ok.status_code == 200 and ok.json()["status"] == "uploaded" and ok.json()["quality_score"] > 100 and ok.json()["quality_warning"] is None
    again = upload(c, token, "ssc", pdf_bytes(), "ssc.pdf", "application/pdf")  # replaces the PNG
    assert again.status_code == 200
    slots = c.get(f"/api/v1/portal/{token}").json()["slots"]
    assert slots[SSC_SLOT]["upload"]["filename"] == "ssc.pdf" and c.get(f"/api/v1/portal/{token}").json()["overall_status"] == "Uploaded"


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
    monkeypatch.setattr(get_settings(), "groq_api_key", "")
    assert admin.post(f"{base}/extract-ai").status_code == 503
    assert admin.post(f"{base}/extract-gemini").status_code == 503  # old route name still works

    fake = {
        "ssc": SSC,
        "lc": {"document_type_detected": "LC", "extracted_student_name": "RAHUL SURESH PATIL", "extracted_father_name": "SURESH PATIL", "extracted_dob": "2008-03-14"},
        "caste": {"document_type_detected": "Caste Certificate", "extracted_student_name": "SAMEER SURESH PATIL", "extracted_caste_category": "Other Backward Class"},
    }
    seen = []

    def fake_extract(image, mime, doc_key=None):
        seen.append(mime)
        assert image[:4] == b"\x89PNG"
        key = next(k for k, i in ids.items() if i == current["id"])
        return vision.ExtractedDoc(**fake[key])

    monkeypatch.setattr(vision, "extract", fake_extract)
    for key, uid in ids.items():
        current = {"id": uid}
        r = admin.post(f"{base}/extract-ai", params={"upload_id": uid})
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
    up = p["slots"][SSC_SLOT]["upload"]
    assert up["matrix"] == [] and up["extracted"] is None and up["flags"] == []  # the student never sees AI fields or the rule matrix
    assert next(r for r in docs["ssc"]["matrix"] if r["field"] == "name")["status"] in ("MATCH", "FUZZY_MATCH")
    assert admin.get(f"{base}/documents/{ids['ssc']}/file").headers["content-type"] == "image/png"


# ── Groq vision call ──

class FakeResp:
    def __init__(self, status=200, content="{}"):
        self.status_code, self.text, self._content = status, content, content

    def json(self):
        return {"choices": [{"message": {"content": self._content}}]}


def test_groq_request_shape_and_reply_parsing(monkeypatch):
    monkeypatch.setattr(get_settings(), "groq_api_key", "test-key")
    sent = {}

    def fake_post(url, headers, json, timeout):
        sent.update(url=url, headers=headers, body=json)
        reply = '{"document_type_detected": "SSC", "extracted_student_name": "PATIL RAHUL", "extracted_marks_obtained": "442", "extracted_dob": "2008-03-14"}'
        return FakeResp(content="<think>reading the header</think>```json " + reply + " ```")

    monkeypatch.setattr(vision.httpx, "post", fake_post)
    out = vision.extract(png_bytes(sharp_png()), "image/png")

    assert sent["url"] == "https://api.groq.com/openai/v1/chat/completions"
    assert sent["headers"]["Authorization"] == "Bearer test-key"
    body = sent["body"]
    assert body["model"] == "qwen/qwen3.8-27b" and body["temperature"] == 0.0 and body["response_format"] == {"type": "json_object"}
    assert body["messages"][1]["content"][1]["image_url"]["url"].startswith("data:image/png;base64,")
    assert out.extracted_student_name == "PATIL RAHUL" and out.extracted_marks_obtained == 442.0 and out.extracted_dob == "2008-03-14"
    assert out.extracted_father_name is None and out.valid_till_date is None


def test_groq_errors_and_missing_key(monkeypatch):

    monkeypatch.setattr(get_settings(), "groq_api_key", "")
    with pytest.raises(vision.VisionNotConfigured):
        vision.extract(b"x", "image/png")
    monkeypatch.setattr(get_settings(), "groq_api_key", "k")
    monkeypatch.setattr(vision.httpx, "post", lambda *a, **k: FakeResp(401, "invalid api key"))
    with pytest.raises(RuntimeError, match="Groq API 401: invalid api key"):
        vision.extract(png_bytes(sharp_png()), "image/png")


def test_big_images_are_shrunk_under_the_limit():
    noise = np.random.default_rng(1).integers(0, 255, (2600, 2600, 3), dtype=np.uint8)
    data, mime = vision._fit(png_bytes(noise), "image/png")
    assert mime == "image/jpeg" and len(data) <= vision.MAX_IMAGE_BYTES
    small = png_bytes(sharp_png())
    assert vision._fit(small, "image/png") == (small, "image/png")


def test_api_failure_is_recorded_on_the_document(admin, monkeypatch):
    s, token = portal_token(admin)
    upload(make_client(), token, "ssc", png_bytes(sharp_png()))
    monkeypatch.setattr(get_settings(), "groq_api_key", "k")
    monkeypatch.setattr(vision.httpx, "post", lambda *a, **k: FakeResp(429, "rate limit"))
    r = admin.post(f"/api/v1/admin/students/{s['id']}/extract-ai")
    assert r.status_code == 200 and r.json()[0]["status"] == "failed"
    assert r.json()[0]["remarks"].startswith("AI extraction failed: The AI service is busy (HTTP 429)")


# -- Marathi leaving certificate --

def test_lc_prompt_asks_for_english_from_marathi():
    prompt = vision.system_prompt("lc")
    for needle in ("विद्यार्थ्याचे नाव", "वडिलांचे नाव", "आईचे नाव", "जात व पोटजात", "जन्मदिनांक", "शाळा सोडल्याचा दिनांक",
                   "PATIL SARTHAK MAHESH", "०१२३४५६७८९", "YYYY-MM-DD"):
        assert needle in prompt
    assert vision.system_prompt("ssc") == vision.PROMPT and "Vimukta Jati" in vision.system_prompt("caste_validity")
    caste = vision.system_prompt("caste")
    for needle in ("Maratha - Socially and Educationally Backward Class", "body sentences", "return that short form unchanged", "Never return the sub-caste alone"):
        assert needle in caste


def test_lc_request_carries_marathi_instructions_and_transliterated_output_verifies(monkeypatch):
    monkeypatch.setattr(get_settings(), "groq_api_key", "k")
    seen = {}

    def fake_post(url, headers, json, timeout):
        seen["system"] = json["messages"][0]["content"]
        return FakeResp(content='{"document_type_detected": "Leaving Certificate", "extracted_student_name": "PATIL SARTHAK MAHESH", '
                                '"extracted_father_name": "MAHESH", "extracted_dob": "2008-03-14", "extracted_caste_category": "Other Backward Class", "issue_date": "2026-06-01"}')

    monkeypatch.setattr(vision.httpx, "post", fake_post)
    ex = vision.extract(png_bytes(sharp_png()), "image/png", "lc")
    assert "शाळा सोडल्याचा दाखला" in seen["system"]
    res = verify.run_rules({**FACTS, "name": "Sarthak Mahesh Patil", "father_name": "Mahesh"}, {"lc": ex.model_dump()}, TODAY)["lc"]
    assert res["ok"] and status_of(res, "name") == "MATCH" and status_of(res, "dob") == "MATCH"


# -- blurry / unreadable warning --

def test_unreadable_extraction_flags_the_document(admin, monkeypatch):
    s, token = portal_token(admin)
    c = make_client()
    upload(c, token, "ssc", png_bytes(sharp_png()))
    assert c.get(f"/api/v1/portal/{token}").json()["slots"][SSC_SLOT]["upload"]["quality_warning"] is None

    monkeypatch.setattr(vision, "extract", lambda image, mime, doc_key=None: vision.ExtractedDoc(document_type_detected="unknown"))
    admin.post(f"/api/v1/admin/students/{s['id']}/extract-ai")
    doc = admin.get(f"/api/v1/admin/students/{s['id']}/documents").json()[0]
    assert doc["quality_warning"] == BLURRY == BLURRY_WARNING
    assert c.get(f"/api/v1/portal/{token}").json()["slots"][SSC_SLOT]["upload"]["quality_warning"] == BLURRY


def test_looks_unreadable_rule():
    assert vision.looks_unreadable(vision.ExtractedDoc())
    assert not vision.looks_unreadable(vision.ExtractedDoc(extracted_student_name="PATIL RAHUL"))
    assert not vision.looks_unreadable(vision.ExtractedDoc(extracted_dob="2008-03-14", extracted_board_or_authority="CBSE"))


# -- father's name: given name decides --

@pytest.mark.parametrize("registered,extracted,expected", [
    ("Mahesh", "MAHESH", "MATCH"),
    ("Mahesh Patil", "MAHESH", "MATCH"),  # surname is the student's own
    ("Mahesh Patil", "SHRI MAHESH PATIL", "MATCH"),
    ("Mahesh", "LATE SHRI MAHESH PATIL", "MATCH"),
    ("Shri Mahesh", "MR MAHESH", "MATCH"),
    ("Mahesh Kishor", "MAHESH", "MATCH"),  # the shorter name is contained in the longer one
    ("Mahesh Krishna Patil", "Mahesh Patil", "MATCH"),
    ("Mahesh Krishna Patil", "MAHESH", "MATCH"),
    ("Mahesh Krishna Patil", "PATIL MAHESH KRISHNA", "MATCH"),
    ("Mahesh Patil", "GANESH", "MISMATCH"),
])
def test_father_given_name_match(registered, extracted, expected):
    facts = {**FACTS, "name": "Sarthak Mahesh Patil", "father_name": registered}
    ex = {"document_type_detected": "LC", "extracted_student_name": "PATIL SARTHAK MAHESH", "extracted_father_name": extracted, "extracted_dob": "2008-03-14"}
    assert status_of(verify.run_rules(facts, {"lc": ex}, TODAY)["lc"], "father") == expected


def test_father_taken_from_student_name_tokens_is_an_exact_match():
    facts = {**FACTS, "name": "Sarthak Mahesh Patil", "father_name": "Mahesh Patil"}
    ex = {"document_type_detected": "LC", "extracted_student_name": "PATIL SARTHAK MAHESH", "extracted_dob": "2008-03-14"}
    assert status_of(verify.run_rules(facts, {"lc": ex}, TODAY)["lc"], "father") == "MATCH"


# -- manual admin review --

ALL_KEYS = ("mht_cet", "ssc", "hsc", "lc", "caste", "caste_validity", "ncl", "income", "domicile")  # every mandatory document of an OBC student


def upload_all(admin, keys=("ssc",)):
    s, token = portal_token(admin)
    c = make_client()
    return s, token, c, {k: upload(c, token, k, png_bytes(sharp_png())).json()["id"] for k in keys}


def review(admin, s, upload_id, **body):
    return admin.post(f"/api/v1/admin/students/{s['id']}/uploads/{upload_id}/review", json={"counsellor_declaration_accepted": True, **body})


def test_reject_needs_a_reason_and_the_student_sees_it(admin):
    s, token, c, ids = upload_all(admin)
    uid = ids["ssc"]
    assert review(admin, s, uid, action="REJECT").status_code == 422
    assert review(admin, s, uid, action="REJECT", query_reason="   ").status_code == 422
    assert review(admin, s, uid, action="MAYBE").status_code == 422
    assert admin.get(f"/api/v1/admin/students/{s['id']}/documents").json()[0]["admin_review_status"] == "PENDING"

    r = review(admin, s, uid, action="REJECT", query_reason="  Cut off at the bottom, please re-upload a clear scan  ")
    assert r.status_code == 200, r.text
    doc = r.json()[0]
    assert doc["admin_review_status"] == "REJECTED" and doc["reviewed_at"]
    assert doc["rejection_reason"] == "Cut off at the bottom, please re-upload a clear scan"

    portal = c.get(f"/api/v1/portal/{token}").json()
    assert portal["slots"][SSC_SLOT]["upload"]["rejection_reason"] == doc["rejection_reason"]
    assert portal["slots"][SSC_SLOT]["upload"]["admin_review_status"] == "REJECTED"
    assert portal["overall_status"] == "Action Required / Query Raised"
    detail = admin.get(f"/api/v1/students/{s['id']}").json()
    assert detail["student"]["status"] == "needs_reupload"
    assert any(a["action"] == "document.rejected" and a["detail_json"]["overall"] == "Action Required / Query Raised" for a in detail["activity"])


def test_manual_approve_overrides_a_rejection_and_rule_mismatches(admin, monkeypatch):
    s, token, c, ids = upload_all(admin, ALL_KEYS)
    base = f"/api/v1/admin/students/{s['id']}"
    wrong = vision.ExtractedDoc(extracted_student_name="SOMEONE ELSE ENTIRELY", extracted_board_or_authority="CBSE")
    monkeypatch.setattr(vision, "extract", lambda image, mime, doc_key=None: wrong)
    admin.post(f"{base}/extract-ai")
    assert {d["status"] for d in admin.post(f"{base}/verify-rules").json()} == {"mismatch"}
    assert c.get(f"/api/v1/portal/{token}").json()["overall_status"] == "Mismatch Found"

    assert review(admin, s, ids["ssc"], action="REJECT", query_reason="Unreadable name").status_code == 200
    assert c.get(f"/api/v1/portal/{token}").json()["overall_status"] == "Action Required / Query Raised"

    for uid in ids.values():  # rejected and mismatched alike can be approved by hand
        r = review(admin, s, uid, action="APPROVE", query_reason="ignored when approving")
        assert r.status_code == 200
    docs = r.json()
    assert all(d["admin_review_status"] == "APPROVED" and d["rejection_reason"] is None for d in docs)
    assert all(d["status"] == "mismatch" for d in docs)  # the automatic result is kept; the manual decision overrides it
    assert c.get(f"/api/v1/portal/{token}").json()["overall_status"] == "Verified (Pass)"
    assert admin.get(f"/api/v1/students/{s['id']}").json()["student"]["status"] == "reviewed"

    # an approved document can still be rejected later
    review(admin, s, ids["hsc"], action="REJECT", query_reason="Marks are not visible")
    assert c.get(f"/api/v1/portal/{token}").json()["overall_status"] == "Action Required / Query Raised"


def test_reupload_of_a_rejected_document_starts_pending_again(admin):
    s, token, c, ids = upload_all(admin)
    review(admin, s, ids["ssc"], action="REJECT", query_reason="Cut off at the bottom")
    assert admin.get(f"/api/v1/students/{s['id']}").json()["student"]["status"] == "needs_reupload"

    new = upload_draft(c, token, "ssc", png_bytes(sharp_png())).json()
    assert new["id"] != ids["ssc"] and new["admin_review_status"] == "PENDING" and new["rejection_reason"] is None
    portal = c.get(f"/api/v1/portal/{token}").json()
    assert portal["slots"][SSC_SLOT]["upload"]["admin_review_status"] == "PENDING" and portal["overall_status"] == "Uploaded"
    assert admin.get(f"/api/v1/students/{s['id']}").json()["student"]["status"] == "uploading"

    # the replaced file can no longer be reviewed, nor can an unknown one
    assert review(admin, s, ids["ssc"], action="APPROVE").status_code == 404
    assert review(admin, s, "no-such-upload", action="APPROVE").status_code == 404


# -- the full document matrix: optional documents and the new rules --

def test_optional_documents_never_block_verified(admin):
    s, token, c, ids = upload_all(admin, ALL_KEYS)  # no jee (no marks registered) and no gap certificate
    for uid in ids.values():
        r = review(admin, s, uid, action="APPROVE")
    assert c.get(f"/api/v1/portal/{token}").json()["overall_status"] == "Verified (Pass)"
    assert {d["doc_key"]: d["required"] for d in r.json()}["income"] is True

    gap = upload(c, token, "gap", png_bytes(sharp_png())).json()  # an optional document can still be uploaded and reviewed
    assert gap["required"] is False
    assert c.get(f"/api/v1/portal/{token}").json()["overall_status"] == "Verified (Pass)"
    review(admin, s, gap["id"], action="REJECT", query_reason="Stamp paper is missing")
    assert c.get(f"/api/v1/portal/{token}").json()["overall_status"] == "Action Required / Query Raised"
    review(admin, s, gap["id"], action="APPROVE")
    assert c.get(f"/api/v1/portal/{token}").json()["overall_status"] == "Verified (Pass)"


def test_uploads_outside_the_checklist_are_refused(admin):
    s, token = portal_token(admin)  # OBC student: no EWS, no defence
    c = make_client()
    for key in ("ews", "defence", "pwd", "cet_jee"):
        assert upload(c, token, key, png_bytes(sharp_png())).status_code == 404
    assert upload(c, token, "ncl", png_bytes(sharp_png())).status_code == 200


def test_master_data_has_every_document_type_and_category():
    from sqlalchemy import select

    from app.db import SessionLocal
    from app.models import Category, DocumentType

    db = SessionLocal()
    docs = set(db.execute(select(DocumentType.code)).scalars())
    cats = set(db.execute(select(Category.code)).scalars())
    db.close()
    assert {"HSC_MARKSHEET", "SSC_MARKSHEET", "CET_SCORECARD", "LC", "DOMICILE", "CASTE_CERT", "CASTE_VALIDITY", "NCL", "EWS_CERT",
            "INCOME_CERT", "PWD_CERT", "GAP_CERT", "DEFENCE_CERT"} <= docs
    assert {"OPEN", "SC", "ST", "VJ", "NT", "VJNT", "OBC", "SEBC", "SBC", "EWS"} <= cats


def doc(**fields):
    return {"document_type_detected": "x", **fields}


def test_ews_certificate_needs_the_full_form():
    facts = {**FACTS, "category": "EWS"}
    ok = verify.run_rules(facts, {"ews": doc(extracted_student_name="RAHUL SURESH PATIL", extracted_father_name="SURESH PATIL",
                                             extracted_caste_category="Economically Weaker Section", issue_date="2026-04-01", valid_till_date="2027-03-31")}, TODAY)["ews"]
    assert ok["ok"] and status_of(ok, "category") == "MATCH" and status_of(ok, "father") == "MATCH"
    short = verify.run_rules(facts, {"ews": doc(extracted_student_name="RAHUL SURESH PATIL", extracted_caste_category="EWS")}, TODAY)["ews"]
    assert status_of(short, "category") == "MISMATCH" and "Economically Weaker Section" in verify.remarks(short)
    expired = verify.run_rules(facts, {"ews": doc(extracted_student_name="RAHUL SURESH PATIL", extracted_caste_category="Economically Weaker Section",
                                                  valid_till_date="2026-03-31")}, TODAY)["ews"]
    assert expired["flags"] == ["EXPIRED"] and not expired["ok"]


def test_ncl_domicile_and_gap_check_name_father_and_validity():
    ex = doc(extracted_student_name="PATIL RAHUL SURESH", extracted_father_name="SHRI SURESH PATIL", issue_date="2026-05-01")
    for key in ("ncl", "domicile", "gap"):
        res = verify.run_rules(FACTS, {key: ex}, TODAY)[key]
        assert fields(res) == ["name", "father", "issue_date"] and res["ok"], key
    stale = verify.run_rules(FACTS, {"ncl": {**ex, "valid_till_date": "2026-03-31"}}, TODAY)["ncl"]
    assert stale["flags"] == ["EXPIRED"] and not stale["ok"]
    assert status_of(verify.run_rules(FACTS, {"domicile": {**ex, "extracted_father_name": "GANESH PATIL"}}, TODAY)["domicile"], "father") == "MISMATCH"
    assert status_of(verify.run_rules(FACTS, {"gap": doc(extracted_student_name="SOMEONE ELSE")}, TODAY)["gap"], "name") == "MISMATCH"


def test_defence_certificate_issued_in_the_fathers_name_passes():
    res = verify.run_rules(FACTS, {"defence": doc(extracted_student_name="GANESH KRISHNA DESHMUKH")}, TODAY)["defence"]  # neither the student nor the father
    assert status_of(res, "name") == "MISMATCH"
    res = verify.run_rules(FACTS, {"defence": doc(extracted_student_name="SHRI SURESH PATIL")}, TODAY)["defence"]
    assert res["ok"] and status_of(res, "name") == "MATCH" and status_of(res, "father") == "MATCH"
    assert next(r for r in res["rows"] if r["field"] == "name")["remark"] == "Issued in the father's name."
    own = verify.run_rules(FACTS, {"defence": doc(extracted_student_name="RAHUL SURESH PATIL", extracted_father_name="SURESH PATIL")}, TODAY)["defence"]
    assert own["ok"]
    # a certificate issued to the father is not a different person in the cross-document check ...
    out = verify.run_rules(FACTS, {"ssc": SSC, "defence": doc(extracted_student_name="SURESH PATIL")}, TODAY)
    assert out["defence"]["flags"] == [] and out["defence"]["ok"]
    # ... but other documents still must be the student
    other = verify.run_rules(FACTS, {"ssc": SSC, "ncl": doc(extracted_student_name="GANESH KRISHNA DESHMUKH")}, TODAY)["ncl"]
    assert "CROSS_DOC_IDENTITY_MISMATCH" in other["flags"]


def test_cet_and_jee_marks_are_compared_only_when_registered_and_father_is_not_checked():
    cet = doc(extracted_student_name="PATIL RAHUL SURESH", extracted_father_name="NOT CHECKED", extracted_total_marks_or_percentage=95.12)
    res = verify.run_rules({**FACTS, "cet_marks": 95.12}, {"mht_cet": cet}, TODAY)["mht_cet"]
    assert fields(res) == ["name", "marks"] and res["ok"]
    assert status_of(verify.run_rules({**FACTS, "cet_marks": 80.0}, {"mht_cet": cet}, TODAY)["mht_cet"], "marks") == "MISMATCH"
    assert fields(verify.run_rules(FACTS, {"mht_cet": cet}, TODAY)["mht_cet"]) == ["name"]  # nothing registered to compare
    jee = verify.run_rules({**FACTS, "jee_marks": 91.0}, {"jee": doc(extracted_student_name="RAHUL PATIL SURESH", extracted_total_marks_or_percentage=91.0)}, TODAY)["jee"]
    assert jee["ok"] and status_of(jee, "marks") == "MATCH"
    hsc = doc(extracted_student_name="PATIL RAHUL SURESH", extracted_father_name="WRONG FATHER", extracted_board_or_authority="Maharashtra State Board",
              extracted_marks_obtained=82.5)
    assert "father" not in fields(verify.run_rules(FACTS, {"hsc": hsc}, TODAY)["hsc"])


def test_vj_and_nt_use_their_full_forms():
    assert category_status("VJ", "Vimukta Jati (A)", "caste") == "MATCH"
    assert category_status("NT", "Nomadic Tribes (B)", "caste_validity") == "MATCH"
    assert category_status("NT", "NT-B") == "MISMATCH" and category_status("VJ", "VJ") == "MISMATCH"
    assert category_status("NT", "Scheduled Caste") == "MISMATCH"


def test_every_new_document_has_an_extraction_prompt():
    expected = {
        "mht_cet": ("percentile", "National Testing Agency"), "jee": ("percentile", "State Common Entrance Test Cell"),
        "hsc": ("HSC", "percentage"), "ncl": ("उन्नत व प्रगत गटात", "31 March"), "income": ("उत्पन्नाचा दाखला", "extracted_annual_income"),
        "domicile": ("अधिवास व राष्ट्रीयत्व प्रमाणपत्र", "Maharashtra"), "ews": ("Economically Weaker Section", "valid_till_date"),
        "gap": ("affidavit", "stamp paper"), "defence": ("Sainik Welfare", "serviceman"),
    }
    for key, needles in expected.items():
        prompt = vision.system_prompt(key)
        assert prompt != vision.PROMPT and "PATIL SARTHAK MAHESH" in prompt or key in ("mht_cet", "jee", "hsc"), key
        for needle in needles:
            assert needle in prompt, (key, needle)
    assert "extracted_annual_income" in vision.ExtractedDoc.model_fields


# -- admin pending checklist and re-seeding an existing database --

def test_admin_checklist_shows_what_is_still_pending(admin):
    s, token = portal_token(admin)  # an OBC student
    url = f"/api/v1/admin/students/{s['id']}/checklist"
    slots = admin.get(url).json()
    assert [x["key"] for x in slots] == ["mht_cet", "jee", "ssc", "hsc", "lc", "caste", "caste_validity", "ncl", "income", "domicile", "gap"]
    assert all(x["upload"] is None for x in slots)
    assert {x["key"] for x in slots if not x["required"]} == {"jee", "gap"}

    c = make_client()
    upload(c, token, "ssc", png_bytes(sharp_png()))
    upload(c, token, "gap", png_bytes(sharp_png()))
    after = {x["key"]: x for x in admin.get(url).json()}
    assert after["ssc"]["upload"]["filename"] == "doc.png" and after["gap"]["upload"]["required"] is False and after["hsc"]["upload"] is None
    assert [k for k, x in after.items() if x["required"] and not x["upload"]] == ["mht_cet", "hsc", "lc", "caste", "caste_validity", "ncl", "income", "domicile"]
    assert [k for k, x in after.items() if not x["required"] and not x["upload"]] == ["jee"]
    assert [x["key"] for x in c.get(f"/api/v1/portal/{token}").json()["slots"]] == list(after)  # the same list the student sees
    assert admin.get("/api/v1/admin/students/no-such-student/checklist").status_code == 404


def test_reseeding_an_older_database_adds_the_new_master_rows_and_keeps_admin_edits():
    from sqlalchemy import delete, func, select

    from app.db import SessionLocal
    from app.models import Category, CategoryRequirement, DocumentType, DocumentVariant, ExtractionField
    from app.seed import seed

    db = SessionLocal()
    # what a dev database from before the matrix looks like: no NT, VJNT or defence rows, and an admin-renamed OBC
    new_cats = list(db.execute(select(Category.id).where(Category.code.in_(["NT", "VJNT"]))).scalars())
    defence = db.execute(select(DocumentType.id).where(DocumentType.code == "DEFENCE_CERT")).scalar_one()
    variants = list(db.execute(select(DocumentVariant.id).where(DocumentVariant.document_type_id == defence)).scalars())
    db.execute(delete(CategoryRequirement).where(CategoryRequirement.category_id.in_(new_cats) | (CategoryRequirement.document_type_id == defence)))
    db.execute(delete(ExtractionField).where(ExtractionField.variant_id.in_(variants)))
    db.execute(delete(DocumentVariant).where(DocumentVariant.document_type_id == defence))
    db.execute(delete(DocumentType).where(DocumentType.id == defence))
    db.execute(delete(Category).where(Category.id.in_(new_cats)))
    db.execute(select(Category).where(Category.code == "OBC")).scalar_one().name = "OBC (renamed by an admin)"
    db.commit()
    assert not db.execute(select(Category).where(Category.code.in_(["NT", "VJNT"]))).scalars().all()

    seed(db)
    assert {"NT", "VJNT"} <= set(db.execute(select(Category.code)).scalars())
    assert "DEFENCE_CERT" in set(db.execute(select(DocumentType.code)).scalars())
    nt = db.execute(select(Category.id).where(Category.code == "NT")).scalar_one()
    needs = set(db.execute(select(DocumentType.code).join(CategoryRequirement, CategoryRequirement.document_type_id == DocumentType.id)
                           .where(CategoryRequirement.category_id == nt)).scalars())
    assert {"CASTE_CERT", "CASTE_VALIDITY", "NCL", "INCOME_CERT", "DEFENCE_CERT"} <= needs
    assert db.execute(select(Category.name).where(Category.code == "OBC")).scalar_one() == "OBC (renamed by an admin)"  # not overwritten

    before = db.execute(select(func.count()).select_from(CategoryRequirement)).scalar_one()
    seed(db)
    assert db.execute(select(func.count()).select_from(CategoryRequirement)).scalar_one() == before  # running it again changes nothing
    db.close()


# -- NT sub-categories, separate SSC / HSC boards, strict mobile, academic years, downloads --

@pytest.mark.parametrize("registered,text", [
    ("NT-B", "Nomadic Tribe - B"), ("NT-B", "Nomadic Tribes (B)"), ("NT-C", "NOMADIC TRIBE - C"), ("NT-D", "Nomadic Tribe"),
    ("NT", "Nomadic Tribes"), ("VJ", "Vimukta Jati (A)"),
])
@pytest.mark.parametrize("key", ["caste", "caste_validity"])
def test_nt_variants_match_the_nomadic_tribe_full_forms(key, registered, text):
    assert category_status(registered, text, key) == "MATCH"


@pytest.mark.parametrize("registered,text", [
    ("NT-B", "NT-B"), ("NT-C", "NT-C"), ("NT-D", "NTD"), ("NT-B", "Scheduled Caste"), ("NT-C", "Other Backward Class"),
])
def test_nt_variants_reject_abbreviations_and_other_castes(registered, text):
    assert category_status(registered, text) == "MISMATCH"


def test_nt_failure_message_names_the_registered_variant():
    row = category_row("NT-B", "NT-B")
    assert row["status"] == "MISMATCH"
    assert "Full form 'Nomadic Tribe - B' (for registered category NT-B)" in row["remark"]


def test_nt_variants_can_be_registered_and_get_the_ncl_checklist(admin):
    for i, cat in enumerate(("NT-B", "NT-C", "NT-D")):
        r = admin.post("/api/v1/students", json={**STUDENT, "email": f"nt{i}@gmail.com", "mobile": f"91111111{i:02d}", "category": cat})
        assert r.status_code == 201 and r.json()["category"] == cat


def board_facts(**over):
    return {**FACTS, "ssc_board": "CBSE", "hsc_board": "Maharashtra State Board", **over}


def board_doc(board):
    return doc(extracted_student_name="PATIL RAHUL SURESH", extracted_board_or_authority=board, extracted_marks_obtained=82.5)


def test_ssc_and_hsc_are_checked_against_their_own_board():
    facts = board_facts()
    ssc = verify.run_rules(facts, {"ssc": board_doc("Central Board of Secondary Education, Delhi")}, TODAY)["ssc"]
    hsc = verify.run_rules(facts, {"hsc": board_doc("Maharashtra State Board of Secondary and Higher Secondary Education")}, TODAY)["hsc"]
    assert status_of(ssc, "board") == "MATCH" and status_of(hsc, "board") == "MATCH"
    # the same two boards the other way round: each marksheet is held against its own registered board
    assert status_of(verify.run_rules(facts, {"ssc": board_doc("Maharashtra State Board")}, TODAY)["ssc"], "board") == "MISMATCH"
    assert status_of(verify.run_rules(facts, {"hsc": board_doc("CBSE")}, TODAY)["hsc"], "board") == "MISMATCH"


@pytest.mark.parametrize("registered,text,expected", [
    ("ICSE / CISCE", "Council for the Indian School Certificate Examinations", "MATCH"),
    ("ICSE / ISC", "CISCE, New Delhi", "MATCH"),
    ("IB / IGCSE", "Cambridge Assessment International Education (IGCSE)", "MATCH"),
    ("IB", "International Baccalaureate", "MATCH"),
    ("NIOS", "National Institute of Open Schooling", "MATCH"),
    ("Other State Board", "Karnataka Secondary Education Examination Board", "MATCH"),
    ("Other State Board", "CBSE", "MISMATCH"),
    ("CBSE", "Karnataka Secondary Education Examination Board", "MISMATCH"),
    ("NIOS", "CBSE", "MISMATCH"),
])
def test_board_options_are_recognised(registered, text, expected):
    res = verify.run_rules(board_facts(ssc_board=registered), {"ssc": board_doc(text)}, TODAY)["ssc"]
    assert status_of(res, "board") == expected


def test_boards_are_registered_separately(admin):
    r = admin.post("/api/v1/students", json={**STUDENT, "ssc_board": "ICSE / CISCE", "hsc_board": "Maharashtra State Board"})
    assert r.status_code == 201 and (r.json()["ssc_board"], r.json()["hsc_board"]) == ("ICSE / CISCE", "Maharashtra State Board")
    assert "board" not in r.json()
    # each list has its own wording
    assert admin.post("/api/v1/students", json={**STUDENT, "email": "b1@gmail.com", "mobile": "9100000001", "hsc_board": "ICSE / CISCE"}).status_code == 422
    assert admin.post("/api/v1/students", json={**STUDENT, "email": "b2@gmail.com", "mobile": "9100000002", "ssc_board": "IB"}).status_code == 422
    assert admin.post("/api/v1/students", json={**STUDENT, "email": "b3@gmail.com", "mobile": "9100000003", "hsc_board": "IB"}).status_code == 201
    body = {k: v for k, v in STUDENT.items() if k != "hsc_board"}
    assert admin.post("/api/v1/students", json={**body, "email": "b4@gmail.com", "mobile": "9100000004"}).status_code == 422


@pytest.mark.parametrize("mobile", ["987654321", "98765432101", "98765abcde", "+919876543210", "98765 43210", "09876543210", "98765-43210"])
def test_mobile_must_be_exactly_ten_digits(admin, mobile):
    r = admin.post("/api/v1/students", json={**STUDENT, "mobile": mobile})
    assert r.status_code == 422 and "mobile" in {e["loc"][-1] for e in r.json()["detail"]}


def test_ten_digit_mobile_and_no_mobile_are_accepted(admin):
    assert admin.post("/api/v1/students", json={**STUDENT, "mobile": "9123456789"}).status_code == 201
    assert admin.post("/api/v1/students", json={**STUDENT, "email": "m1@gmail.com", "mobile": ""}).json()["mobile"] is None
    assert admin.post("/api/v1/students", json={**STUDENT, "email": "m2@gmail.com", "mobile": None}).status_code == 201


def counsellor_client(admin):
    admin.post("/api/v1/users", json={"name": "Asha", "email": "asha@example.org", "password": "Counsel0rPass"})
    c = make_client()
    sign_in(c, "asha@example.org", "Counsel0rPass")
    return c


def test_super_admin_adds_and_deletes_academic_years(admin):
    years = {y["label"]: y for y in admin.get("/api/v1/admission-years").json()}
    assert years["2026-27"]["student_count"] == 0 and years["2026-27"]["is_active"]

    r = admin.post("/api/v1/admission-years", json={"label": "2027-28"})
    assert r.status_code == 201 and r.json()["label"] == "2027-28" and r.json()["is_active"] is False
    assert [y["label"] for y in admin.get("/api/v1/admission-years").json()][:2] == ["2027-28", "2026-27"]
    assert admin.post("/api/v1/admission-years", json={"label": "2027-28"}).status_code == 409
    for bad in ("2027-29", "27-28", "2027/28", "abcd", "2027-2028", "1999-00", "2099-99"):
        assert admin.post("/api/v1/admission-years", json={"label": bad}).status_code == 422, bad

    new_id = r.json()["id"]
    assert admin.delete(f"/api/v1/admission-years/{new_id}").status_code == 204
    assert "2027-28" not in [y["label"] for y in admin.get("/api/v1/admission-years").json()]
    assert admin.delete(f"/api/v1/admission-years/{new_id}").status_code == 404


def test_a_year_with_students_or_the_current_year_cannot_be_deleted(admin):
    new = admin.post("/api/v1/admission-years", json={"label": "2027-28"}).json()
    s = admin.post("/api/v1/students", json={**STUDENT, "year_id": new["id"]}).json()
    assert s["registration_id"] == "AV-2027-000001" and s["year_label"] == "2027-28"
    blocked = admin.delete(f"/api/v1/admission-years/{new['id']}")
    assert blocked.status_code == 409 and "1 student is registered in 2027-28" in blocked.json()["detail"]
    assert next(y for y in admin.get("/api/v1/admission-years").json() if y["id"] == new["id"])["student_count"] == 1

    current = next(y for y in admin.get("/api/v1/admission-years").json() if y["is_active"])
    assert admin.delete(f"/api/v1/admission-years/{current['id']}").status_code == 409

    # the dashboard filter follows the same years
    assert admin.get("/api/v1/students", params={"year_id": new["id"]}).json()["total"] == 1
    assert admin.get("/api/v1/students", params={"year_id": current["id"]}).json()["total"] == 0


def test_a_year_that_has_configuration_cannot_be_deleted(admin):
    from app.db import SessionLocal
    from app.models import AdmissionYear, Rule

    new = admin.post("/api/v1/admission-years", json={"label": "2028-29"}).json()
    db = SessionLocal()
    rule = db.query(Rule).first()
    db.add(Rule(code="ZZ1", name="x", year_id=new["id"], logic_type=rule.logic_type, severity=rule.severity, message_template="x", version=1))
    db.commit()
    db.close()
    r = admin.delete(f"/api/v1/admission-years/{new['id']}")
    assert r.status_code == 409 and "rules configured" in r.json()["detail"]


def test_academic_year_changes_are_super_admin_only(admin):
    c = counsellor_client(admin)
    assert [y["label"] for y in c.get("/api/v1/admission-years").json()] == ["2026-27"]  # everyone can read the list
    assert c.post("/api/v1/admission-years", json={"label": "2027-28"}).status_code == 403
    year = admin.post("/api/v1/admission-years", json={"label": "2027-28"}).json()
    assert c.delete(f"/api/v1/admission-years/{year['id']}").status_code == 403
    assert "2027-28" in [y["label"] for y in admin.get("/api/v1/admission-years").json()]
    assert make_client().post("/api/v1/admission-years", json={"label": "2029-30"}).status_code == 401


def test_single_document_download_has_a_clean_name(admin):
    s, token, c, ids = upload_all(admin, ("ssc",))
    raw = png_bytes(sharp_png())
    ssc_id = upload(c, token, "ssc", raw).json()["id"]
    r = admin.get(f"/api/v1/admin/students/{s['id']}/documents/{ssc_id}/download")
    assert r.status_code == 200 and r.content == raw and r.headers["content-type"] == "image/png"
    assert 'filename="Rahul_Suresh_Patil_SSC_Marksheet.png"' in r.headers["content-disposition"]
    assert r.headers["content-disposition"].startswith("attachment")

    pdf = pdf_bytes()
    hsc_id = upload(c, token, "hsc", pdf, "marks.pdf", "application/pdf").json()["id"]
    r = admin.get(f"/api/v1/admin/students/{s['id']}/documents/{hsc_id}/download")
    assert r.content == pdf and "Rahul_Suresh_Patil_HSC_Marksheet.pdf" in r.headers["content-disposition"]
    assert admin.get(f"/api/v1/admin/students/{s['id']}/documents/nope/download").status_code == 404
    other = admin.post("/api/v1/students", json={**STUDENT, "email": "o@gmail.com", "mobile": "9200000001"}).json()
    assert admin.get(f"/api/v1/admin/students/{other['id']}/documents/{ssc_id}/download").status_code == 404


def test_download_all_documents_is_one_merged_pdf(admin):
    s, token = portal_token(admin)
    base = f"/api/v1/admin/students/{s['id']}/uploads/download-all-pdf"
    assert admin.get(base).status_code == 404  # nothing uploaded yet

    c = make_client()
    upload(c, token, "lc", png_bytes(sharp_png()))  # uploaded first, but the bundle follows the checklist order
    upload(c, token, "hsc", pdf_bytes(), "hsc.pdf", "application/pdf")
    upload(c, token, "ssc", png_bytes(sharp_png()), "ssc.jpg", "image/jpeg")
    r = admin.get(base)
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    assert 'filename="Rahul_Suresh_Patil_AV-2026-000001_All_Documents.pdf"' in r.headers["content-disposition"]

    merged = pymupdf.open(stream=r.content, filetype="pdf")
    assert merged.page_count == 3  # one image page, the one-page PDF, one image page
    assert [t[1] for t in merged.get_toc()] == ["SSC Marksheet", "HSC Marksheet", "Leaving Certificate"]
    assert "SSC Marksheet - AV-2026-000001" in merged[0].get_text()
    assert "HSC Marksheet - AV-2026-000001" in merged[1].get_text() and "line 3" in merged[1].get_text()  # original page kept
    assert merged[0].rect.width == 595 and len(merged[0].get_images()) == 1  # image placed on an A4 page
    assert admin.get("/api/v1/admin/students/nope/uploads/download-all-pdf").status_code == 404


# -- income certificate rules, and the document title / slot match --

def income(**over):
    return doc(**{"extracted_document_title": "INCOME CERTIFICATE", "extracted_father_name": "SHRI SURESH PATIL", "valid_till_date": "2027-03-31", **over})


def run_slot(slot, ex, facts=None):
    return verify.run_rules(facts or FACTS, {slot: ex}, TODAY)[slot]


def test_income_skips_the_student_name_and_requires_the_fathers_name():
    res = run_slot("income", income())
    assert fields(res) == ["father", "validity"] and res["ok"]  # there is no student-name row
    assert status_of(res, "father") == "MATCH"
    assert run_slot("income", doc(extracted_student_name="SURESH PATIL", valid_till_date="2027-03-31"))["ok"]  # the holder in either field
    assert run_slot("income", income(extracted_student_name="SOMEBODY ELSE"))["ok"]  # the student's own name is never compared
    wrong = run_slot("income", income(extracted_father_name="GANESH KRISHNA DESHMUKH"))
    assert status_of(wrong, "father") == "MISMATCH" and not wrong["ok"] and "does not match the father" in verify.remarks(wrong)
    missing = run_slot("income", doc(valid_till_date="2027-03-31"))
    assert status_of(missing, "father") == "MISSING" and not missing["ok"]
    assert status_of(run_slot("income", income(extracted_father_name="SURESH")), "father") == "MATCH"  # the given name is enough


def test_income_is_left_out_of_the_same_student_check():
    out = verify.run_rules(FACTS, {"ssc": SSC, "income": income(extracted_student_name="TOTALLY DIFFERENT PERSON")}, TODAY)
    assert out["income"]["flags"] == [] and "cross_doc" not in fields(out["income"]) and out["income"]["ok"]


@pytest.mark.parametrize("extra,expected,flags", [
    ({"valid_till_date": "2027-03-31"}, "MATCH", []),
    ({"valid_till_date": "2026-10-25"}, "MATCH", []),  # valid through today
    ({"valid_till_date": "2026-03-31"}, "MISMATCH", ["EXPIRED"]),
    ({"valid_till_date": None, "issue_date": "2026-05-01"}, "MATCH", []),  # financial year 2026-27 runs to 31 March 2027
    ({"valid_till_date": None, "issue_date": "2026-02-10"}, "MISMATCH", []),  # that year ended on 31 March 2026
    ({"valid_till_date": None, "issue_date": "2025-06-01"}, "MISMATCH", []),
    ({"valid_till_date": None}, "MISSING", []),
])
def test_income_must_be_valid_for_the_current_year(extra, expected, flags):
    res = run_slot("income", {**income(), **extra})
    assert status_of(res, "validity") == expected and res["flags"] == flags
    assert res["ok"] is (expected == "MATCH")
    assert "valid_till" not in fields(res)  # the validity row replaces the generic one


RIGHT_TITLES = [
    ("income", "Income Certificate"), ("income", "CERTIFICATE OF INCOME"), ("income", "Annual Income Certificate"),
    ("income", "INCOME CERTIFICATE (उत्पन्नाचा दाखला)"), ("income", "उत्पन्नाचे प्रमाणपत्र"), ("income", "मिळकतीचा दाखला"),
    ("mht_cet", "MHT-CET 2026 Score Card"), ("mht_cet", "State Common Entrance Test Cell"), ("mht_cet", "PCM Group Scorecard"),
    ("jee", "JEE (Main) Scorecard"), ("jee", "Joint Entrance Examination"), ("jee", "National Testing Agency"),
    ("ssc", "Secondary School Certificate Examination"), ("ssc", "STATEMENT OF MARKS (CLASS X)"), ("ssc", "10th Standard Marksheet"),
    ("hsc", "Higher Secondary Certificate Examination"), ("hsc", "Class XII Statement of Marks"), ("hsc", "HSC Marksheet"),
    ("lc", "School Leaving Certificate"), ("lc", "Transfer Certificate"), ("lc", "शाळा सोडल्याचा दाखला"),
    ("caste", "CASTE CERTIFICATE"), ("caste", "जातीचा दाखला"), ("caste", "जात प्रमाणपत्र"), ("caste", "Certificate of Scheduled Caste"),
    ("caste_validity", "Caste Validity Certificate"), ("caste_validity", "CERTIFICATE OF VALIDITY"), ("caste_validity", "जात वैधता प्रमाणपत्र"),
    ("caste_validity", "Scrutiny Committee"),
    ("ncl", "Non-Creamy Layer Certificate"), ("ncl", "NON CREAMY LAYER"), ("ncl", "उन्नत व प्रगत गटात मोडत नसल्याचे प्रमाणपत्र"),
    ("domicile", "Domicile Certificate"), ("domicile", "Nationality Certificate"), ("domicile", "अधिवास व राष्ट्रीयत्व प्रमाणपत्र"),
    ("ews", "Economically Weaker Section Certificate"), ("ews", "EWS Certificate"), ("ews", "आर्थिकदृष्ट्या दुर्बल घटक"),
    ("gap", "Gap Certificate"), ("gap", "AFFIDAVIT"), ("gap", "प्रतिज्ञापत्र"),
    ("defence", "Defence Certificate"), ("defence", "Ex-Serviceman Certificate"), ("defence", "Zilla Sainik Welfare"), ("defence", "Active Service Certificate"),
    ("pwd", "Disability Certificate"), ("pwd", "Person with Disability"), ("pwd", "UDID PWD"), ("pwd", "Divyang Certificate"),
]


@pytest.mark.parametrize("slot,title", RIGHT_TITLES)
def test_the_right_title_matches_its_slot(slot, title):
    res = run_slot(slot, doc(extracted_document_title=title))
    assert status_of(res, "title") == "MATCH", (slot, title)


@pytest.mark.parametrize("slot,title,found", [
    ("income", "SECONDARY SCHOOL CERTIFICATE STATEMENT OF MARKS", "SSC Marksheet"),
    ("income", "Domicile and Nationality Certificate", "Domicile & Nationality Certificate"),
    ("income", "CASTE CERTIFICATE", "Caste Certificate"),
    ("caste", "CERTIFICATE OF CASTE VALIDITY", "Caste Validity Certificate"),
    ("caste_validity", "Caste Certificate", "Caste Certificate"),
    ("ssc", "HIGHER SECONDARY CERTIFICATE", "HSC Marksheet"),
    ("ssc", "Class XII Statement of Marks", "HSC Marksheet"),
    ("hsc", "SECONDARY SCHOOL CERTIFICATE", "SSC Marksheet"),
    ("hsc", "Class X Statement of Marks", "SSC Marksheet"),
    ("lc", "INCOME CERTIFICATE", "Income Certificate"),
    ("ncl", "उत्पन्नाचा दाखला", "Income Certificate"),
])
def test_a_wrong_document_in_a_slot_is_flagged(slot, title, found):
    res = run_slot(slot, doc(extracted_document_title=title))
    assert status_of(res, "title") == "MISMATCH" and not res["ok"]
    expected = verify.TITLES[slot][0]
    assert next(r for r in res["rows"] if r["field"] == "title")["remark"] == f"Wrong document uploaded: expected {expected}, found {found}"


def test_a_title_nothing_recognises_and_a_missing_title():
    res = run_slot("income", doc(extracted_document_title="Electricity Bill", extracted_father_name="SURESH PATIL", valid_till_date="2027-03-31"))
    row = next(r for r in res["rows"] if r["field"] == "title")
    assert row["status"] == "FUZZY_MATCH" and row["remark"] == "Unrecognized heading — verify manually."  # not proof of a wrong file
    assert res["ok"]
    no_title = run_slot("income", doc(extracted_father_name="SURESH PATIL", valid_till_date="2027-03-31"))
    assert status_of(no_title, "title") == "MISSING" and no_title["ok"]  # nothing to compare, so it cannot fail the document
    assert "Document title" not in (verify.remarks(no_title) or "")
    cross = verify.run_rules(FACTS, {"ssc": {**SSC, "extracted_document_title": "Statement of Marks"}, "income": income()}, TODAY)
    assert status_of(cross["ssc"], "title") == "MATCH" and cross["ssc"]["ok"]


def test_every_slot_has_a_title_row_first_and_a_name():
    from app.documents import LABELS

    assert set(verify.TITLES) == set(verify.REQUIRED) == set(LABELS)
    for slot in verify.TITLES:
        assert run_slot(slot, doc())["rows"][0]["field"] == "title", slot


def test_the_title_is_extracted_and_asked_for_on_every_document(monkeypatch):
    assert "extracted_document_title" in vision.ExtractedDoc.model_fields
    for key in [*verify.TITLES, None]:
        prompt = vision.system_prompt(key)
        assert "extracted_document_title" in prompt and "INCOME CERTIFICATE (उत्पन्नाचा दाखला)" in prompt, key
    income_prompt = vision.system_prompt("income")
    for needle in ("श्री.", "issued in the name of the father", "extracted_father_name", "31 March", "उत्पन्नाचे प्रमाणपत्र", "मिळकतीचा दाखला"):
        assert needle in income_prompt, needle

    monkeypatch.setattr(get_settings(), "groq_api_key", "k")
    reply = '{"extracted_document_title": "INCOME CERTIFICATE (उत्पन्नाचा दाखला)", "extracted_father_name": "SURESH PATIL", "extracted_annual_income": 250000}'
    monkeypatch.setattr(vision.httpx, "post", lambda *a, **k: FakeResp(content=reply))
    ex = vision.extract(png_bytes(sharp_png()), "image/png", "income")
    assert ex.extracted_document_title.startswith("INCOME CERTIFICATE") and ex.extracted_father_name == "SURESH PATIL"
    # a title alone does not make a scan readable; a holder's name does
    assert vision.looks_unreadable(vision.ExtractedDoc(extracted_document_title="INCOME CERTIFICATE"))
    assert not vision.looks_unreadable(ex)


# -- a prefix such as Kumari / Kumar is not part of the name --

REGISTERED = "Jadhav Anushka Mahesh"


@pytest.mark.parametrize("written", [
    "KUMARI ANUSHKA MAHESH JADHAV", "Kumari Anushka Mahesh Jadhav", "KUMAR ANUSHKA MAHESH JADHAV", "KU. ANUSHKA MAHESH JADHAV",
    "KUM. ANUSHKA MAHESH JADHAV", "KUMARI. ANUSHKA MAHESH JADHAV", "MISS ANUSHKA MAHESH JADHAV", "Miss. Anushka Mahesh Jadhav",
    "CHI. SAU. ANUSHKA MAHESH JADHAV", "SMT. ANUSHKA MAHESH JADHAV", "SHRIMATI ANUSHKA MAHESH JADHAV", "ANUSHKA KUMARI MAHESH JADHAV",
    "JADHAV ANUSHKA MAHESH", "Jadhav Anushka Mahesh",
])
def test_name_prefixes_do_not_matter(written):
    assert verify.name_match(REGISTERED, written) == ("MATCH", 100)
    assert verify.name_match(written, REGISTERED) == ("MATCH", 100)
    assert verify.name_match("Kumari " + REGISTERED, written) == ("MATCH", 100)  # also when the admin typed the prefix


def test_different_people_are_still_different():
    assert verify.name_match(REGISTERED, "KUMARI PRIYA MAHESH PATIL")[0] == "MISMATCH"
    assert verify.name_match(REGISTERED, "KUMARI")[0] == "MISSING"  # a prefix alone is not a name


def test_a_prefix_never_changes_the_result_on_any_document():
    facts = {**FACTS, "name": REGISTERED, "father_name": "Mahesh Jadhav"}

    def ex(name):
        return doc(extracted_student_name=name, extracted_father_name="SHRI MAHESH JADHAV", extracted_board_or_authority="Maharashtra State Board",
                   extracted_dob="2008-03-14", extracted_marks_obtained=82.5, extracted_total_marks_or_percentage=82.5)

    for slot in ("ssc", "hsc", "lc", "ncl", "domicile", "gap", "mht_cet", "defence"):
        plain = run_slot(slot, ex("ANUSHKA MAHESH JADHAV"), facts)
        prefixed = run_slot(slot, ex("KUMARI ANUSHKA MAHESH JADHAV"), facts)
        assert [(r["field"], r["status"]) for r in prefixed["rows"]] == [(r["field"], r["status"]) for r in plain["rows"]], slot
        assert status_of(prefixed, "name") == "MATCH" and prefixed["ok"] == plain["ok"], slot

    # the same person on two documents, one with the prefix and one without, is not flagged
    out = verify.run_rules(facts, {"ssc": ex("KUMARI ANUSHKA MAHESH JADHAV"), "lc": ex("JADHAV ANUSHKA MAHESH")}, TODAY)
    assert out["lc"]["flags"] == [] and status_of(out["lc"], "cross_doc") == "MATCH"
