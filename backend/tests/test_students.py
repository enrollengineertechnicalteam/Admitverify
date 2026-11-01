import re

from .conftest import STUDENT, last_email, make_client, sign_in


def test_register_issues_id_and_emails_invite(admin):
    r = admin.post("/api/v1/students", json=STUDENT)
    assert r.status_code == 201, r.text
    s = r.json()
    assert re.fullmatch(r"AV-2026-\d{6}", s["registration_id"])
    assert s["registration_id"] == "AV-2026-000001"
    assert s["mobile"] == "9876543210"
    assert s["status"] == "invited" and s["invite_state"] == "active"
    mail = last_email("rahul@gmail.com")
    assert "/portal/" in mail["text"] and "registeration with EnrollEngineer" in mail["text"]

    r2 = admin.post("/api/v1/students", json={**STUDENT, "email": "b@gmail.com", "mobile": "9123456780"})
    assert r2.json()["registration_id"] == "AV-2026-000002"

    detail = admin.get(f"/api/v1/students/{s['id']}").json()
    assert detail["emails"][0]["status"] == "sent"
    assert detail["invites"][0]["state"] == "active"
    assert any(a["action"] == "student.registered" for a in detail["activity"])


def test_duplicate_email_and_mobile(admin):
    admin.post("/api/v1/students", json=STUDENT)
    r = admin.post("/api/v1/students", json={**STUDENT, "email": "RAHUL@gmail.com", "mobile": "9876543210"})
    assert r.status_code == 409
    assert set(r.json()["detail"]) == {"email", "mobile"}


def test_validation_messages(admin):
    r = admin.post("/api/v1/students", json={**STUDENT, "mobile": "12345", "dob": "2024-01-01", "student_name_ssc": "R2D2"})
    assert r.status_code == 422
    fields = {e["loc"][-1] for e in r.json()["detail"]}
    assert fields == {"mobile", "dob", "student_name_ssc"}


def test_list_filters_search_and_counts(admin):
    admin.post("/api/v1/students", json=STUDENT)
    admin.post("/api/v1/students", json={**STUDENT, "student_name_ssc": "Sneha Kulkarni", "email": "sneha@gmail.com", "mobile": "9000000001"})
    page = admin.get("/api/v1/students").json()
    assert page["total"] == 2 and page["counts"]["invited"] == 2
    assert admin.get("/api/v1/students", params={"q": "sneha"}).json()["total"] == 1
    assert admin.get("/api/v1/students", params={"q": "000001"}).json()["total"] == 2  # reg ID + mobile both match
    assert admin.get("/api/v1/students", params={"q": "AV-2026-000002"}).json()["items"][0]["name"] == "Sneha Kulkarni"
    assert admin.get("/api/v1/students", params={"status": "link_opened"}).json()["total"] == 0


def test_counsellor_sees_only_assigned(admin):
    asha = admin.post("/api/v1/users", json={"name": "Asha", "email": "asha@example.org", "password": "Counsel0rPass"}).json()
    other = admin.post("/api/v1/students", json={**STUDENT, "email": "o@gmail.com", "mobile": "9000000002"}).json()

    c = make_client()
    sign_in(c, "asha@example.org", "Counsel0rPass")
    mine = c.post("/api/v1/students", json={**STUDENT, "email": "n@gmail.com", "mobile": "9000000003"}).json()
    assert [s["id"] for s in c.get("/api/v1/students").json()["items"]] == [mine["id"]]
    assert c.get(f"/api/v1/students/{other['id']}").status_code == 404
    assert c.post(f"/api/v1/students/{other['id']}/invite").status_code == 404
    assert mine["counsellor"]["id"] == asha["id"]


def test_counsellor_is_always_the_person_who_registers(admin):
    boss = admin.get("/api/v1/auth/admin/me").json()
    asha = admin.post("/api/v1/users", json={"name": "Asha", "email": "asha@example.org", "password": "Counsel0rPass"}).json()
    # A super admin who names someone else is still the counsellor: the field is not a choice any more.
    s = admin.post("/api/v1/students", json={**STUDENT, "counsellor_id": asha["id"]}).json()
    assert s["counsellor"]["id"] == boss["id"]
    c = make_client()
    sign_in(c, "asha@example.org", "Counsel0rPass")
    own = c.post("/api/v1/students", json={**STUDENT, "email": "m@gmail.com", "mobile": "9000000004", "counsellor_id": boss["id"]}).json()
    assert own["counsellor"]["id"] == asha["id"]
    # Editing does not hand the student over to whoever edits.
    r = admin.patch(f"/api/v1/students/{own['id']}", json={**STUDENT, "email": "m@gmail.com", "mobile": "9000000004"})
    assert r.status_code == 200 and r.json()["counsellor"]["id"] == asha["id"]


def test_edit_details_checks_duplicates(admin):
    a = admin.post("/api/v1/students", json=STUDENT).json()
    admin.post("/api/v1/students", json={**STUDENT, "email": "b@gmail.com", "mobile": "9000000009"})
    r = admin.patch(f"/api/v1/students/{a['id']}", json={**STUDENT, "email": "b@gmail.com"})
    assert r.status_code == 409 and "email" in r.json()["detail"]
    r = admin.patch(f"/api/v1/students/{a['id']}", json={**STUDENT, "email": "fixed@gmail.com"})
    assert r.status_code == 200 and r.json()["email"] == "fixed@gmail.com"


HEAD = "student_name_ssc,father_name,dob,ssc_board,hsc_board,category,defence_quota,pwd_quota,email,mobile,ssc_total_marks,hsc_total_marks"


def _row(name, email, mobile, dob, **o):
    v = {"board": "CBSE", "category": "General", "dq": "no", "pwd": "no", "ssc": "80", "hsc": "75", **o}
    return f"{name},Ramesh Rao,{dob},{v['board']},{v['board']},{v['category']},{v['dq']},{v['pwd']},{email},{mobile},{v['ssc']},{v['hsc']}\n"


def test_bulk_dry_run_reports_row_errors_then_commits(admin):
    admin.post("/api/v1/students", json=STUDENT)
    csv = (
        HEAD + "\n"
        + _row("Anita Deshmukh", "anita@gmail.com", "9811111111", "01-06-2008", pwd="yes")
        + _row("Bad Mobile", "bm@gmail.com", "12345", "01/06/2008")
        + _row("Dup Of Existing", "rahul@gmail.com", "9822222222", "2008-02-02")
        + _row("Dup In File", "anita@gmail.com", "9833333333", "02.02.2008")
        + _row("No Date", "nd@gmail.com", "9844444444", "someday")
        + "\n"
        + _row("Raj Kumar", "raj@gmail.com", "", "2008-07-07")
        + _row("Odd Category", "oc@gmail.com", "", "2008-07-07", category="Brahmin")
        + _row("Not Gmail", "ng@example.com", "9866666666", "2008-07-07")
    )
    files = {"file": ("students.csv", csv.encode(), "text/csv")}
    r = admin.post("/api/v1/students/bulk", files=files)
    body = r.json()
    assert r.status_code == 200 and body["dry_run"] and body["created"] == 0
    assert body["total_rows"] == 8 and body["valid_rows"] == 2
    by_row = {row["row"]: row for row in body["rows"]}
    assert "mobile" in by_row[3]["errors"]
    assert "email" in by_row[4]["errors"]
    assert "row 2" in by_row[5]["errors"]["email"]
    assert "dob" in by_row[6]["errors"]
    assert "category" in by_row[8]["errors"] and "email" in by_row[9]["errors"]
    assert admin.get("/api/v1/students").json()["total"] == 1

    r = admin.post("/api/v1/students/bulk?dry_run=false", files=files)
    assert r.json()["created"] == 2
    ids = [row["registration_id"] for row in r.json()["rows"] if row["ok"]]
    assert ids == ["AV-2026-000002", "AV-2026-000003"]
    assert last_email("raj@gmail.com")


def test_bulk_missing_columns(admin):
    r = admin.post("/api/v1/students/bulk", files={"file": ("x.csv", b"name,email\nA,b@gmail.com\n", "text/csv")})
    assert r.status_code == 422 and "father_name" in r.json()["detail"]


def test_template_download(admin):
    r = admin.get("/api/v1/students/bulk/template")
    assert r.status_code == 200 and r.text.startswith("student_name_ssc,father_name,dob")


def test_registration_requires_gmail_and_allows_no_mobile(admin):
    assert admin.post("/api/v1/students", json={**STUDENT, "email": "rahul@example.com"}).status_code == 422
    assert admin.post("/api/v1/students", json={**STUDENT, "email": "x@gmail.com.evil.com"}).status_code == 422
    r = admin.post("/api/v1/students", json={**STUDENT, "mobile": None})
    assert r.status_code == 201 and r.json()["mobile"] is None and r.json()["category"] == "OBC"
    assert r.json()["ssc_board"] == "Maharashtra State Board" and r.json()["ssc_total_marks"] == 88.4
