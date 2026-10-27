"""Idempotent seed: `python -m app.seed`

Loads the super admin from AV_SUPERADMIN_* and the starting master data catalogued in the
scope document (FR-2.1 – FR-2.7, sections 8 and Appendix A). Existing rows are left alone,
so admins' later edits are never overwritten. All thresholds are starting defaults that the
product owner must confirm against the current CET Cell brochure before go-live.
"""

from __future__ import annotations

import sys

from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import get_settings
from .db import SessionLocal
from .documents import backfill_file_bytes
from .models import (
    AddonFlag,
    AdmissionYear,
    AppUser,
    Category,
    CategoryRequirement,
    DocumentType,
    DocumentVariant,
    ExtractionField,
    Requirement,
    Role,
    Rule,
    Severity,
)
from .security import hash_password

YEARS = [("2026-27", 2026, True)]

# FR-2.1 — (code, name, is_reserved)
CATEGORIES = [
    ("OPEN", "Open", False),
    ("OBC", "Other Backward Class (OBC)", True),
    ("SC", "Scheduled Caste (SC)", True),
    ("ST", "Scheduled Tribe (ST)", True),
    ("VJ", "Vimukta Jati / Denotified Tribe (VJ/DT, NT-A)", True),
    ("NTB", "Nomadic Tribe B (NT-B)", True),
    ("NTC", "Nomadic Tribe C (NT-C)", True),
    ("NTD", "Nomadic Tribe D (NT-D)", True),
    ("SBC", "Special Backward Class (SBC)", True),
    ("SEBC", "Socially and Educationally Backward Class (SEBC)", True),
    ("NT", "Nomadic Tribe (NT)", True),
    ("NT-B", "Nomadic Tribe B (NT-B / NT-1)", True),
    ("NT-C", "Nomadic Tribe C (NT-C / NT-2)", True),
    ("NT-D", "Nomadic Tribe D (NT-D / NT-3)", True),
    ("VJNT", "Vimukta Jati and Nomadic Tribes (VJNT)", True),
    ("EWS", "Economically Weaker Section (EWS)", False),
]
ADDON_FLAGS = [("PWD", "Person with Disability"), ("DEFENCE", "Defence"), ("ORPHAN", "Orphan"), ("TFWS", "Tuition Fee Waiver Scheme")]

# FR-2.2 / FR-2.3 / Appendix A — (code, name, multi_page, [(variant, is_default, language_note)])
DOCUMENTS = [
    ("HSC_MARKSHEET", "12th (HSC) marksheet", False, [
        ("Maharashtra State Board", True, "English + Marathi labels"),
        ("CBSE", False, "English + Hindi labels"),
        ("ICSE (ISC)", False, "English"),
        ("Other State Board", False, None),
    ]),
    ("SSC_MARKSHEET", "10th (SSC) marksheet", False, [
        ("Maharashtra State Board", True, "English + Marathi labels; name printed surname first"),
        ("CBSE", False, "English + Hindi labels; DOB printed"),
        ("ICSE", False, "English; DOB printed"),
        ("Other State Board", False, None),
    ]),
    ("CET_SCORECARD", "MHT-CET / JEE scorecard", False, [("MHT-CET", True, None), ("JEE Main", False, None)]),
    ("LC", "Leaving / Transfer Certificate", True, [("School Leaving Certificate", True, "Often handwritten or Marathi")]),
    ("DOMICILE", "Domicile / Nationality certificate", True, [("Certificate of Age, Nationality and Domicile", True, "English")]),
    ("CASTE_CERT", "Caste certificate", True, [
        ("OBC", False, None), ("VJ/NT (Form 8)", False, None), ("SC (Form 6)", False, None),
        ("SEBC (Annexure-A)", False, "Marathi header"), ("ST (Form C)", False, None),
    ]),
    ("CASTE_VALIDITY", "Caste Validity certificate", True, [
        ("Social Justice Dept. committee (OBC / SC / VJ-NT)", True, "English"),
        ("ST — Tribal Research and Training Institute (Form G)", False, "English; has photo"),
    ]),
    ("NCL", "Non-Creamy Layer certificate", True, [
        ("Form B-2 Part A + B (OBC, VJ, NT, SBC)", True, "English"),
        ("SEBC Part A + B", False, "Marathi header"),
    ]),
    ("EWS_CERT", "EWS certificate", True, [("Annexure-A", True, "Born-digital PDF; Marathi text layer unreliable")]),
    ("INCOME_CERT", "Income certificate", True, [("Tahsildar income certificate", True, None)]),
    ("AADHAAR", "Aadhaar", True, [("Aadhaar card / e-Aadhaar", True, "Masked to last 4 digits")]),
    ("PWD_CERT", "PwD certificate", True, [("UDID / disability certificate", True, None)]),
    ("GAP_CERT", "Gap certificate", True, [("Affidavit", True, None)]),
    ("DEFENCE_CERT", "Defence quota certificate", True, [("Zilla Sainik Welfare / Ex-Serviceman certificate", True, "Often Marathi")]),
]

ALL_RESERVED = ["OBC", "SC", "ST", "VJ", "NT", "NT-B", "NT-C", "NT-D", "VJNT", "NTB", "NTC", "NTD", "SBC", "SEBC"]
NCL_CATEGORIES = ["OBC", "VJ", "NT", "NT-B", "NT-C", "NT-D", "VJNT", "NTB", "NTC", "NTD", "SBC", "SEBC"]

# FR-2.4 — base set for every category, then category-specific additions
BASE_REQUIREMENTS = [
    ("HSC_MARKSHEET", Requirement.mandatory), ("SSC_MARKSHEET", Requirement.mandatory),
    ("CET_SCORECARD", Requirement.mandatory), ("LC", Requirement.mandatory),
    ("DOMICILE", Requirement.mandatory), ("INCOME_CERT", Requirement.mandatory), ("AADHAAR", Requirement.optional),
    ("GAP_CERT", Requirement.optional), ("PWD_CERT", Requirement.conditional), ("DEFENCE_CERT", Requirement.conditional),
]
CONDITIONS = {
    "GAP_CERT": {"when": "gap_year", "note": "Only if there is a gap after 12th"},
    "PWD_CERT": {"when": "flag", "flag": "PWD"},
    "DEFENCE_CERT": {"when": "flag", "flag": "DEFENCE"},
}

# Appendix A — fields per (doc code, variant) for the main variants; the rest is configured in Sprint 2
FIELDS = {
    ("HSC_MARKSHEET", "Maharashtra State Board"): [
        ("name", "Name", "text", True, 0.9), ("mother_name", "Mother's first name", "text", False, 0.85),
        ("seat_no", "Seat no.", "text", True, 0.9), ("exam_month_year", "Exam month and year", "text", False, 0.85),
        ("subjects", "Subject marks", "subject_marks", True, 0.95), ("percentage", "Percentage", "number", False, 0.9),
        ("result", "Result", "text", True, 0.9),
    ],
    ("HSC_MARKSHEET", "CBSE"): [
        ("name", "Name", "text", True, 0.9), ("roll_no", "Roll no.", "text", True, 0.9),
        ("mother_name", "Mother's name", "text", False, 0.85), ("father_name", "Father's name", "text", False, 0.85),
        ("subjects", "Subject marks (theory + practical)", "subject_marks", True, 0.95), ("result", "Result", "text", True, 0.9),
    ],
    ("SSC_MARKSHEET", "CBSE"): [("name", "Name", "text", True, 0.9), ("dob", "Date of birth", "date", True, 0.95)],
    ("SSC_MARKSHEET", "ICSE"): [("name", "Name", "text", True, 0.9), ("dob", "Date of birth", "date", True, 0.95)],
    ("DOMICILE", "Certificate of Age, Nationality and Domicile"): [
        ("name", "Name", "text", True, 0.9), ("dob", "Date of birth", "date", True, 0.95),
        ("place_of_birth", "Place of birth", "text", False, 0.85), ("certificate_no", "O. No.", "text", True, 0.9),
        ("issue_date", "Issue date", "date", True, 0.9),
    ],
    ("NCL", "Form B-2 Part A + B (OBC, VJ, NT, SBC)"): [
        ("name", "Name", "text", True, 0.9), ("caste", "Caste", "text", True, 0.9),
        ("certificate_no", "Outward no.", "text", True, 0.9), ("issue_date", "Issue date", "date", True, 0.9),
        ("valid_upto", "Valid up to", "date", True, 0.95),
    ],
}

# Section 8 + Appendix A.3 — (code, name, logic_type, params, severity, message)
RULES = [
    ("E1", "Compulsory subjects", "presence", {"subjects": ["Physics", "Mathematics"]}, Severity.blocker, "Physics and Mathematics must both appear on the 12th marksheet."),
    ("E2", "Third subject", "presence", {"any_of": ["Chemistry", "Biology", "Biotechnology", "Technical-vocational"]}, Severity.blocker, "No eligible third subject (Chemistry, Biology, Biotechnology or a technical-vocational subject) found."),
    ("E3", "Group clear", "threshold", {"pass_mark": {"Maharashtra State Board": 35, "CBSE": 33, "ICSE (ISC)": 35}}, Severity.blocker, "{subject} is below the board pass mark."),
    ("E4", "Aggregate %", "formula", {"min_percent": {"OPEN": 45, "reserved": 40, "EWS": 40, "PWD": 40}}, Severity.blocker, "PCM/PCB aggregate {percent}% is below {min}% for {category}."),
    ("E5", "Result status", "match", {"accepted": ["PASS", "QUALIFIED"]}, Severity.blocker, "Result does not read Pass."),
    ("E6", "Board-specific totals", "formula", {"tolerance": 0}, Severity.warning, "Printed total does not match the sum of subject marks."),
    ("C1", "Required documents", "presence", {}, Severity.blocker, "{document} is required for {category} and was not uploaded."),
    ("C2", "Caste matches category", "match", {"source": "caste_master"}, Severity.blocker, "Caste on the certificate is not listed under {category}."),
    ("C3", "Validity certificate matches", "match", {}, Severity.blocker, "Name or caste on the validity certificate does not match the caste certificate."),
    ("C4", "NCL in force", "date_validity", {"cutoff": None}, Severity.blocker, "NCL is not valid for the {year} admission; obtain a new certificate."),
    ("C5", "EWS in force", "date_validity", {}, Severity.blocker, "EWS certificate is not for the correct financial year."),
    ("C6", "Issuing authority", "presence", {"field": "issuing_officer"}, Severity.warning, "Issuing office not found on {document}."),
    ("C7", "Validity matches caste certificate", "match", {"compare": ["certificate_no", "issue_date"]}, Severity.blocker, "Caste certificate number quoted on the validity certificate does not match."),
    ("C8", "NCL validity", "date_validity", {"cutoff": None}, Severity.blocker, "NCL valid-up-to date is before the admission cut-off."),
    ("C9", "EWS year", "date_validity", {}, Severity.blocker, "EWS certificate year does not cover the admission year."),
    ("C10", "Category on certificate", "match", {}, Severity.blocker, "Category on the caste certificate differs from the category chosen."),
    ("X1", "Name", "match", {"match": 90, "warn": 75, "reference": "HSC_MARKSHEET"}, Severity.blocker, "Name on {document} matches the 12th marksheet only {score}%."),
    ("X2", "Date of birth", "match", {"exact": True}, Severity.blocker, "Date of birth on {document} differs."),
    ("X3", "Father's / mother's name", "match", {}, Severity.warning, "Parent's name on {document} differs."),
    ("X4", "Registered details", "match", {}, Severity.warning, "Name or DOB read from documents differs from what was registered."),
    ("X5", "Mother's name", "match", {"first_token_only_for": ["Maharashtra State Board"]}, Severity.warning, "Mother's name differs between marksheets."),
    ("Q1", "Unreadable field", "threshold", {}, Severity.warning, "Not able to read {field}, please verify correctly."),
    ("Q2", "Wrong document", "match", {}, Severity.blocker, "Uploaded file does not look like a {variant}. Please re-upload."),
    ("Q3", "Poor image", "threshold", {"min_quality": 0.5}, Severity.warning, "Image unclear; please upload a clearer scan."),
]


def _get_or_create(db: Session, model, lookup: dict, **values):
    row = db.execute(select(model).filter_by(**lookup)).scalar_one_or_none()
    if row is None:
        row = model(**lookup, **values)
        db.add(row)
        db.flush()
    return row


def seed(db: Session) -> None:
    s = get_settings()

    years = {}
    for label, start, active in YEARS:
        years[label] = _get_or_create(db, AdmissionYear, {"label": label}, start_year=start, is_active=active)
    year = next(y for y in years.values() if y.is_active)

    cats = {}
    for i, (code, name, reserved) in enumerate(CATEGORIES):
        cats[code] = _get_or_create(db, Category, {"code": code}, name=name, is_reserved=reserved, sort_order=i)
    for code, name in ADDON_FLAGS:
        _get_or_create(db, AddonFlag, {"code": code}, name=name)

    docs = {}
    for i, (code, name, multi, variants) in enumerate(DOCUMENTS):
        d = _get_or_create(db, DocumentType, {"code": code}, name=name, allows_multi_page=multi, sort_order=i)
        docs[code] = d
        for vname, is_default, note in variants:
            v = _get_or_create(db, DocumentVariant, {"document_type_id": d.id, "name": vname}, is_default=is_default, language_note=note)
            for key, label, dtype, mandatory, conf in FIELDS.get((code, vname), []):
                _get_or_create(db, ExtractionField, {"variant_id": v.id, "field_key": key}, label=label, data_type=dtype,
                               is_mandatory=mandatory, min_confidence=conf)

    for ccode, cat in cats.items():
        reqs = list(BASE_REQUIREMENTS)
        if ccode in ALL_RESERVED:
            reqs += [("CASTE_CERT", Requirement.mandatory), ("CASTE_VALIDITY", Requirement.mandatory)]
        if ccode in NCL_CATEGORIES:
            reqs.append(("NCL", Requirement.mandatory))
        if ccode == "EWS":
            reqs.append(("EWS_CERT", Requirement.mandatory))
        for dcode, req in reqs:
            _get_or_create(db, CategoryRequirement, {"category_id": cat.id, "document_type_id": docs[dcode].id, "year_id": year.id},
                           requirement=req, condition_json=CONDITIONS.get(dcode))

    for code, name, logic, params, sev, msg in RULES:
        _get_or_create(db, Rule, {"code": code, "year_id": year.id, "version": 1}, name=name, logic_type=logic,
                       params_json=params, severity=sev, message_template=msg, applies_to_json=None)

    email = s.superadmin_email.lower()
    if not db.execute(select(AppUser).where(AppUser.email == email)).scalar_one_or_none():
        db.add(AppUser(role=Role.super_admin, name=s.superadmin_name, email=email, password_hash=hash_password(s.superadmin_password)))
        print(f"Created super admin {email} — sign in and enrol 2FA, then change the password.")

    db.commit()


def main() -> int:
    db = SessionLocal()
    try:
        seed(db)
        print(f"Stored {backfill_file_bytes(db)} existing upload file(s) in the database.")
    finally:
        db.close()
    print("Seed complete.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
