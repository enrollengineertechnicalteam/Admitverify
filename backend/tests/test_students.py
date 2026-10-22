import re

from .conftest import STUDENT, last_email, make_client, sign_in


def test_register_issues_id_and_emails_invite(admin):
    r = admin.post("/api/v1/students", json=STUDENT)
    assert r.status_code == 201, r.text
    s = r.json()
    assert re.fullmatch(r"AV-2026-\d{6}", s["registration_id"])
    assert s["registration_id"] == "AV-2026-000001"
    assert s["mobile"] == "9876543210"  # +91 and spaces stripped
    assert s["status"] == "invited" and s["invite_state"] == "active"
    mail = last_email("rahul@example.com")
    assert "AV-2026-000001" in mail["text"] and "/s/" in mail["text"]

    r2 = admin.post("/api/v1/students", json={**STUDENT, "email": "b@example.com", "mobile": "9123456780"})
    assert r2.json()["registration_id"] == "AV-2026-000002"

    detail = admin.get(f"/api/v1/students/{s['id']}").json()
    assert detail["emails"][0]["status"] == "sent"
    assert detail["invites"][0]["state"] == "active"
    assert any(a["action"] == "student.registered" for a in detail["activity"])


def test_duplicate_email_and_mobile(admin):
    admin.post("/api/v1/students", json=STUDENT)
    r = admin.post("/api/v1/students", json={**STUDENT, "email": "RAHUL@example.com", "mobile": "09876543210"})
    assert r.status_code == 409
    assert set(r.json()["detail"]) == {"email", "mobile"}


def test_validation_messages(admin):
    r = admin.post("/api/v1/students", json={**STUDENT, "mobile": "12345", "dob": "2024-01-01", "name": "R2D2"})
    assert r.status_code == 422
    fields = {e["loc"][-1] for e in r.json()["detail"]}
    assert fields == {"mobile", "dob", "name"}


def test_list_filters_search_and_counts(admin):
    admin.post("/api/v1/students", json=STUDENT)
    admin.post("/api/v1/students", json={**STUDENT, "name": "Sneha Kulkarni", "email": "sneha@example.com", "mobile": "9000000001"})
    page = admin.get("/api/v1/students").json()
    assert page["total"] == 2 and page["counts"]["invited"] == 2
    assert admin.get("/api/v1/students", params={"q": "sneha"}).json()["total"] == 1
    assert admin.get("/api/v1/students", params={"q": "000001"}).json()["total"] == 2  # reg ID + mobile both match
    assert admin.get("/api/v1/students", params={"q": "AV-2026-000002"}).json()["items"][0]["name"] == "Sneha Kulkarni"
    assert admin.get("/api/v1/students", params={"status": "link_opened"}).json()["total"] == 0


def test_counsellor_sees_only_assigned(admin):
    asha = admin.post("/api/v1/users", json={"name": "Asha", "email": "asha@example.org", "password": "Counsel0rPass"}).json()
    admin.post("/api/v1/users", json={"name": "Vikram", "email": "vik@example.org", "password": "Counsel0rPass"})
    mine = admin.post("/api/v1/students", json={**STUDENT, "counsellor_id": asha["id"]}).json()
    other = admin.post("/api/v1/students", json={**STUDENT, "email": "o@example.com", "mobile": "9000000002"}).json()

    c = make_client()
    sign_in(c, "asha@example.org", "Counsel0rPass")
    listed = c.get("/api/v1/students").json()
    assert [s["id"] for s in listed["items"]] == [mine["id"]]
    assert c.get(f"/api/v1/students/{other['id']}").status_code == 404
    assert c.post(f"/api/v1/students/{other['id']}/invite").status_code == 404

    # Counsellor registering defaults to self and cannot assign elsewhere.
    own = c.post("/api/v1/students", json={**STUDENT, "email": "n@example.com", "mobile": "9000000003"}).json()
    assert own["counsellor"]["id"] == asha["id"]
    vik_id = next(u["id"] for u in admin.get("/api/v1/users").json() if u["name"] == "Vikram")
    r = c.post("/api/v1/students", json={**STUDENT, "email": "m@example.com", "mobile": "9000000004", "counsellor_id": vik_id})
    assert r.status_code == 403


def test_edit_details_checks_duplicates(admin):
    a = admin.post("/api/v1/students", json=STUDENT).json()
    admin.post("/api/v1/students", json={**STUDENT, "email": "b@example.com", "mobile": "9000000009"})
    r = admin.patch(f"/api/v1/students/{a['id']}", json={**STUDENT, "email": "b@example.com"})
    assert r.status_code == 409 and "email" in r.json()["detail"]
    r = admin.patch(f"/api/v1/students/{a['id']}", json={**STUDENT, "email": "fixed@example.com"})
    assert r.status_code == 200 and r.json()["email"] == "fixed@example.com"


CSV_OK = "name,email,mobile,dob\nAnita Deshmukh,anita@example.com,9811111111,01-06-2008\n"


def test_bulk_dry_run_reports_row_errors_then_commits(admin):
    admin.post("/api/v1/students", json=STUDENT)
    csv = (
        "Full Name,Email ID,Mobile Number,Date of Birth\n"
        "Anita Deshmukh,anita@example.com,9811111111,01-06-2008\n"
        "Bad Mobile,bm@example.com,12345,01/06/2008\n"
        "Dup Of Existing,rahul@example.com,9822222222,2008-02-02\n"
        "Dup In File,anita@example.com,9833333333,02.02.2008\n"
        "No Date,nd@example.com,9844444444,someday\n"
        "\n"
        "Raj Kumar,raj@example.com,9855555555,2008-07-07\n"
    )
    files = {"file": ("students.csv", csv.encode(), "text/csv")}
    r = admin.post("/api/v1/students/bulk", files=files)
    body = r.json()
    assert r.status_code == 200 and body["dry_run"] and body["created"] == 0
    assert body["total_rows"] == 6 and body["valid_rows"] == 2
    by_row = {row["row"]: row for row in body["rows"]}
    assert "mobile" in by_row[3]["errors"]
    assert "email" in by_row[4]["errors"]
    assert "row 2" in by_row[5]["errors"]["email"]
    assert "dob" in by_row[6]["errors"]
    assert admin.get("/api/v1/students").json()["total"] == 1

    r = admin.post("/api/v1/students/bulk?dry_run=false", files=files)
    assert r.json()["created"] == 2
    ids = [row["registration_id"] for row in r.json()["rows"] if row["ok"]]
    assert ids == ["AV-2026-000002", "AV-2026-000003"]
    assert last_email("raj@example.com")


def test_bulk_missing_columns(admin):
    r = admin.post("/api/v1/students/bulk", files={"file": ("x.csv", b"name,email\nA,b@c.com\n", "text/csv")})
    assert r.status_code == 422 and "mobile" in r.json()["detail"]


def test_template_download(admin):
    r = admin.get("/api/v1/students/bulk/template")
    assert r.status_code == 200 and r.text.startswith("name,email,mobile,dob")
