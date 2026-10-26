"""Button B: compare what the AI extracted with what the counsellor registered. Pure Python, no API calls.

Each document gets a matrix of rows {field, label, registered, extracted, status, score, remark}
with status MATCH | FUZZY_MATCH | MISMATCH | MISSING, plus flags (EXPIRED, CROSS_DOC_IDENTITY_MISMATCH).
"""

from __future__ import annotations

import re
from datetime import date

from rapidfuzz import fuzz

HONORIFICS = {"KUMAR", "KUMARI", "SHRI", "SMT", "MR", "MS", "LATE"}
FUZZY_MIN = 85
OK = ("MATCH", "FUZZY_MATCH")

# Which comparisons are mandatory per checklist slot; others run only if the extractor found the field.
REQUIRED = {
    # The SSC marksheet is checked for name and board only: it often prints no DOB or father, and its marks are not verified.
    # DOB is anchored on the LC.
    "ssc": ("name", "board"),
    "hsc": ("name", "board", "marks"),
    "mht_cet": ("name", "marks"),
    "jee": ("name", "marks"),
    "lc": ("name", "father", "dob"),
    "caste": ("name", "category"),
    "caste_validity": ("name", "category"),
    "ncl": ("name",),
    "income": ("name",),
    "domicile": ("name",),
    "gap": ("name",),
    "ews": ("name", "category"),
    "defence": ("name",),
    "pwd": ("name",),
}
# The father's name is compared on these (mandatory on the LC, otherwise whenever the document prints one).
FATHER_CHECKED = {"lc", "caste", "caste_validity", "ncl", "income", "domicile", "ews", "gap", "defence"}
# Often issued to a parent, naming the student only as ward: a name that matches the father also passes.
PARENT_ISSUED = {"income", "defence"}
LABELS = {
    "name": "Student name", "father": "Father's name", "dob": "Date of birth", "board": "Board",
    "category": "Category", "marks": "Marks", "issue_date": "Issue date", "valid_till": "Valid till",
    "cross_doc": "Same student as SSC marksheet",
}
# Caste and validity certificates state the category in full, so only the full form of the category the admin
# registered counts; an abbreviation such as OBC or SC alone does not verify.
FULL_FORMS = {
    "OBC": ["Other Backward Class", "Other Backward Classes"],
    "SEBC": ["Socially and Educationally Backward Class", "Socially and Educationally Backward Classes"],
    "SBC": ["Special Backward Category", "Special Backward Class"],
    "VJ": ["Vimukta Jati", "Denotified Tribe", "Nomadic Tribe"],
    "NT": ["Nomadic Tribe", "Nomadic Tribes"],
    # The letter is optional on the certificate: plain "Nomadic Tribe(s)" is accepted for every NT variant.
    "NT-B": ["Nomadic Tribe - B", "Nomadic Tribes - B", "Nomadic Tribe", "Nomadic Tribes"],
    "NT-C": ["Nomadic Tribe - C", "Nomadic Tribes - C", "Nomadic Tribe", "Nomadic Tribes"],
    "NT-D": ["Nomadic Tribe - D", "Nomadic Tribes - D", "Nomadic Tribe", "Nomadic Tribes"],
    "VJNT": ["Vimukta Jati", "Denotified Tribe", "Nomadic Tribe"],
    "SC": ["Scheduled Caste"],
    "ST": ["Scheduled Tribe"],
    "EWS": ["Economically Weaker Section", "Economically Weaker Sections"],
}
CATEGORY_MIN = 90


def name_tokens(s: str | None) -> list[str]:
    return [t for t in re.findall(r"[A-Z]+", (s or "").upper()) if t not in HONORIFICS]


def name_match(a: str | None, b: str | None) -> tuple[str, int]:
    """Order-insensitive, so SURNAME FIRST FATHER equals FIRST FATHER SURNAME."""
    ta, tb = name_tokens(a), name_tokens(b)
    if not ta or not tb:
        return "MISSING", 0
    if sorted(ta) == sorted(tb):
        return "MATCH", 100
    ja, jb = " ".join(ta), " ".join(tb)
    score = round(max(fuzz.token_sort_ratio(ja, jb), fuzz.token_set_ratio(ja, jb)))
    if sorted(ta) != sorted(tb):
        score = min(score, 99)  # only identical names score 100
    return ("FUZZY_MATCH" if score >= FUZZY_MIN else "MISMATCH"), score


def _father_vs(reg: list[str], ex: list[str], student: list[str]) -> tuple[str, int]:
    if not reg or not ex:
        return "MISSING", 0
    given = round(max(fuzz.ratio(reg[0], t) for t in ex))
    if given >= 90 and all(t in student for t in reg[1:]):  # any extra registered token is just the student's surname
        return "MATCH", given
    short, long_ = sorted((set(reg), set(ex)), key=len)
    if short <= long_:  # "Mahesh" or "Mahesh Patil" inside "Mahesh Krishna Patil"
        return "MATCH", 100
    status, score = name_match(" ".join(reg), " ".join(ex))
    return ("MATCH" if score >= 95 else status), score


def father_match(registered: str | None, ex_father: str | None, ex_name: str | None, student_name: str | None = None) -> tuple[str, int]:
    reg, student = name_tokens(registered), name_tokens(student_name)
    if name_tokens(ex_father):
        return _father_vs(reg, name_tokens(ex_father), student)
    toks = name_tokens(ex_name)
    if len(toks) < 3:
        return "MISSING", 0
    # The father's name is the middle token in "FIRST FATHER SURNAME" and the last in "SURNAME FIRST FATHER".
    rank = {"MATCH": 2, "FUZZY_MATCH": 1, "MISMATCH": 0, "MISSING": -1}
    return max((_father_vs(reg, [t], student) for t in (toks[1], toks[-1])), key=lambda r: (rank[r[0]], r[1]))


BOARD_NAMES = {
    "MH": "Maharashtra State Board", "CBSE": "CBSE", "ICSE": "ICSE / CISCE / ISC", "IB": "IB / IGCSE", "NIOS": "NIOS", "OTHER": "Other State Board",
}


def registered_board_key(label: str | None) -> str | None:
    """The board the admin picked (the SSC and HSC lists word ICSE and IB differently) as a comparable key."""
    t = (label or "").lower()
    if not t.strip():
        return None
    for key, pattern in (("MH", r"maharashtra"), ("CBSE", r"cbse"), ("ICSE", r"icse|cisce|isc"), ("IB", r"\bib\b|igcse"), ("NIOS", r"nios")):
        if re.search(pattern, t):
            return key
    return "OTHER"


def extracted_board_key(text: str | None) -> str | None:
    t = (text or "").lower()
    if not t.strip():
        return None
    for key, pattern in (
        ("MH", r"maharashtra"), ("CBSE", r"cbse|central board of secondary"),
        ("ICSE", r"icse|cisce|council for the indian school|indian certificate of secondary|indian school certificate"),
        ("IB", r"international baccalaureate|igcse|cambridge|\bib\b"), ("NIOS", r"nios|national institute of open schooling"),
    ):
        if re.search(pattern, t):
            return key
    return "OTHER"


def norm_text(s: str | None) -> str:
    letters = "".join(c if c.isalpha() else " " for c in (s or "").upper().replace("&", " AND "))
    return " ".join(letters.split())


def form_score(forms: list[str], text: str | None) -> int:
    """How well the text contains one of the full forms (a text shorter than a form must match it whole)."""
    t = norm_text(text)
    scores = [fuzz.partial_ratio(norm_text(f), t) if len(t) >= len(norm_text(f)) else fuzz.ratio(norm_text(f), t) for f in forms]
    return round(max(scores)) if t else 0


def parse_date(s: str | None) -> date | None:
    try:
        return date.fromisoformat((s or "").strip())
    except ValueError:
        return None


def _row(field: str, registered, extracted, status: str, score: int | None = None, remark: str | None = None) -> dict:
    return {
        "field": field, "label": LABELS[field], "registered": None if registered is None else str(registered),
        "extracted": None if extracted in (None, "") else str(extracted), "status": status, "score": score, "remark": remark,
    }


def verify_document(student: dict, doc_key: str, ex: dict, today: date) -> dict:
    """student: name, father_name, dob (date), ssc_board, hsc_board, category, ssc/hsc/cet/jee marks."""
    want = REQUIRED[doc_key]
    rows: list[dict] = []
    flags: list[str] = []

    ex_name = ex.get("extracted_student_name")
    status, score = name_match(student["name"], ex_name)
    remark, by_father = None, None
    if status != "MATCH" and doc_key in PARENT_ISSUED:
        cand = _father_vs(name_tokens(student["father_name"]), name_tokens(ex_name), name_tokens(student["name"]))
        # the father's name is a subset of the student's, so a clean father match beats a fuzzy student match
        if cand[0] == "MATCH" or (status not in OK and cand[0] in OK):
            (status, score), remark, by_father = cand, "Issued in the father's name.", cand
    rows.append(_row("name", student["name"], ex_name, status, score, remark))

    if doc_key in FATHER_CHECKED and (by_father or "father" in want or ex.get("extracted_father_name")):
        if by_father:
            fstatus, fscore = by_father
            shown = ex_name
        else:
            fstatus, fscore = father_match(student["father_name"], ex.get("extracted_father_name"), ex_name, student["name"])
            shown = ex.get("extracted_father_name") or ex_name
        rows.append(_row("father", student["father_name"], shown, fstatus, fscore))

    if doc_key != "ssc" and ("dob" in want or ex.get("extracted_dob")):
        got = parse_date(ex.get("extracted_dob"))
        status = "MISSING" if not ex.get("extracted_dob") else "MATCH" if got == student["dob"] else "MISMATCH"
        rows.append(_row("dob", student["dob"], ex.get("extracted_dob"), status))

    registered_board = student.get("ssc_board" if doc_key == "ssc" else "hsc_board")  # the two marksheets can come from different boards
    if "board" in want and registered_board:
        key, wanted = extracted_board_key(ex.get("extracted_board_or_authority")), registered_board_key(registered_board)
        shown = ex.get("extracted_board_or_authority") if key == "OTHER" else BOARD_NAMES.get(key)
        rows.append(_row("board", registered_board, shown, "MISSING" if key is None else "MATCH" if key == wanted else "MISMATCH"))

    if "category" in want and student["category"] in FULL_FORMS:
        raw, code = ex.get("extracted_caste_category"), student["category"]
        expected = FULL_FORMS[code][0]
        scores = {c: form_score(forms, raw) for c, forms in FULL_FORMS.items()}
        others = {c: sc for c, sc in scores.items() if c != code}
        if not norm_text(raw):
            rows.append(_row("category", expected, raw, "MISSING"))
        elif scores[code] >= CATEGORY_MIN and scores[code] >= max(others.values()):
            rows.append(_row("category", expected, raw, "MATCH" if scores[code] == 100 else "FUZZY_MATCH", scores[code]))
        else:
            remark = f"Full form '{expected}' (for registered category {code}) not found in document; abbreviations are not accepted."
            said = max(others, key=others.get)
            if others[said] >= CATEGORY_MIN:
                remark += f" The document says {FULL_FORMS[said][0]}."
            rows.append(_row("category", expected, raw, "MISMATCH", scores[code], remark))

    registered = {"hsc": [student["hsc_total_marks"]], "mht_cet": [student["cet_marks"]], "jee": [student["jee_marks"]]}.get(doc_key, [])
    registered = [m for m in registered if m is not None]
    if "marks" in want and registered:  # a CET/JEE score is only compared when the admin registered one
        found = [m for m in (ex.get("extracted_marks_obtained"), ex.get("extracted_total_marks_or_percentage")) if m is not None]
        gap = min((abs(r - m) for r in registered for m in found), default=None)
        status = "MISSING" if gap is None else "MATCH" if gap <= 0.01 else "FUZZY_MATCH" if gap <= 0.5 else "MISMATCH"
        rows.append(_row("marks", " / ".join(f"{r:g}" for r in registered), " / ".join(f"{m:g}" for m in found), status))

    issued = parse_date(ex.get("issue_date"))
    if ex.get("issue_date"):
        bad = issued is None or issued > today
        rows.append(_row("issue_date", None, ex["issue_date"], "MISMATCH" if bad else "MATCH", remark="Issue date is in the future." if bad else None))
    valid = parse_date(ex.get("valid_till_date"))
    if ex.get("valid_till_date"):
        expired = valid is None or valid < today
        if expired:
            flags.append("EXPIRED")
        rows.append(_row("valid_till", None, ex["valid_till_date"], "MISMATCH" if expired else "MATCH", remark="EXPIRED" if expired else None))

    return {"rows": rows, "flags": flags}


def cross_check(docs: dict[str, dict], student: dict | None = None) -> dict[str, dict]:
    """Every document must belong to the person on the SSC marksheet (the anchor)."""
    anchor = docs.get("ssc")
    if not anchor or not name_tokens(anchor.get("extracted_student_name")):
        return {}
    out = {}
    for key, ex in docs.items():
        if key == "ssc" or not name_tokens(ex.get("extracted_student_name")):
            continue
        reasons = []
        issued_to_father = student and key in PARENT_ISSUED and name_match(student["father_name"], ex["extracted_student_name"])[0] in OK
        if not issued_to_father and name_match(anchor["extracted_student_name"], ex["extracted_student_name"])[0] == "MISMATCH":
            reasons.append("name differs")
        lc_dob = (docs.get("lc") or {}).get("extracted_dob")  # the SSC may not print a DOB, so the LC is the anchor
        if key != "lc" and lc_dob and ex.get("extracted_dob") and lc_dob != ex["extracted_dob"]:
            reasons.append("date of birth differs")
        out[key] = _row("cross_doc", None, None, "MISMATCH" if reasons else "MATCH", remark=", ".join(reasons) or None)
        out[key]["flag"] = "CROSS_DOC_IDENTITY_MISMATCH" if reasons else None
    return out


def run_rules(student: dict, docs: dict[str, dict], today: date | None = None) -> dict[str, dict]:
    """docs: doc_key -> extracted JSON. Returns doc_key -> {rows, flags, ok}."""
    today = today or date.today()
    cross = cross_check(docs, student)
    results = {}
    for key, ex in docs.items():
        res = verify_document(student, key, ex, today)
        if key in cross:
            res["rows"].append({k: v for k, v in cross[key].items() if k != "flag"})
            if cross[key]["flag"]:
                res["flags"].append(cross[key]["flag"])
        res["ok"] = all(r["status"] in OK for r in res["rows"])
        results[key] = res
    return results


def remarks(result: dict) -> str | None:
    bad = [f"{r['label']}: {r['remark'] or r['status'].lower().replace('_', ' ')}" for r in result["rows"] if r["status"] not in OK]
    return "; ".join(bad) or None
