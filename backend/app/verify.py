"""Button B: compare what the AI extracted with what the counsellor registered. Pure Python, no API calls.

Each document gets a matrix of rows {field, label, registered, extracted, status, score, remark}
with status MATCH | FUZZY_MATCH | MISMATCH | MISSING, plus flags (EXPIRED, CROSS_DOC_IDENTITY_MISMATCH).
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date

from rapidfuzz import fuzz

# Prefixes and titles that are not part of the name, so "KUMARI ANUSHKA MAHESH JADHAV" and "Jadhav Anushka Mahesh" are the same person.
# Includes the English and Marathi forms (कु. = KU/KUM/KUMARI, चि. = CHI, सौ. = SAU/SOW/SOU, श्री. = SHRI/SHREE).
HONORIFICS = {
    "KUMAR", "KUMARI", "KUM", "KU", "MISS", "MR", "MRS", "MS", "MASTER", "SHRI", "SHREE", "SHRIMATI", "SMT",
    "SAU", "SOW", "SOU", "CHI", "LATE", "DR",
}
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
    "income": ("father",),  # issued in the parent's name, so the holder is checked against the father, not the student
    "domicile": ("name",),
    "gap": ("name",),
    "ews": ("name", "category"),
    "defence": ("name",),
    "pwd": ("name",),
}
# The father's name is compared on these (mandatory on the LC, otherwise whenever the document prints one).
FATHER_CHECKED = {"lc", "caste", "caste_validity", "ncl", "income", "domicile", "ews", "gap", "defence"}
# Often issued to a parent, naming the student only as ward: a name that matches the father also passes.
PARENT_ISSUED = {"defence"}
# Left out of the same-student check: the name on an income certificate is the parent's.
SKIP_CROSS = {"income"}
RANK = {"MATCH": 2, "FUZZY_MATCH": 1, "MISMATCH": 0, "MISSING": -1}
LABELS = {
    "name": "Student name", "father": "Father's name", "dob": "Date of birth", "board": "Board",
    "category": "Category", "marks": "Marks", "issue_date": "Issue date", "valid_till": "Valid till",
    "cross_doc": "Same student as SSC marksheet", "title": "Document title", "validity": "Validity / Current Year",
}

# Document title / slot match: the name of each upload slot and the words its heading should contain (English and Marathi),
# so a file put in the wrong slot is caught. A heading that also holds an exclusion belongs to a neighbouring slot.
TITLES = {
    "mht_cet": ("MHT-CET Marksheet", ["MHT-CET", "STATE COMMON ENTRANCE TEST", "SCORECARD", "PCM", "PCB"]),
    "jee": ("JEE Marksheet", ["JEE", "JOINT ENTRANCE EXAMINATION", "NATIONAL TESTING AGENCY", "NTA"]),
    "ssc": ("SSC Marksheet", ["SECONDARY SCHOOL CERTIFICATE", "SSC", "STATEMENT OF MARKS", "CLASS X", "10TH", "ALL INDIA SECONDARY SCHOOL EXAMINATION",
                                   "INDIAN CERTIFICATE OF SECONDARY EDUCATION", "ICSE", "NATIONAL INSTITUTE OF OPEN SCHOOLING", "NIOS"]),
    "hsc": ("HSC Marksheet", ["HIGHER SECONDARY CERTIFICATE", "HSC", "CLASS XII", "12TH", "ALL INDIA SENIOR SCHOOL CERTIFICATE", "SENIOR SCHOOL CERTIFICATE",
                                 "SENIOR SECONDARY", "INDIAN SCHOOL CERTIFICATE", "ISC", "NATIONAL INSTITUTE OF OPEN SCHOOLING", "NIOS",
                                 "INTERNATIONAL BACCALAUREATE"]),
    "lc": ("Leaving Certificate", ["LEAVING CERTIFICATE", "SCHOOL LEAVING", "COLLEGE LEAVING", "TRANSFER CERTIFICATE", "शाळा सोडल्याचा दाखला"]),
    "caste": ("Caste Certificate", ["CASTE CERTIFICATE", "CERTIFICATE OF CASTE", "जातीचा दाखला", "जात प्रमाणपत्र", "SCHEDULED CASTE", "OTHER BACKWARD CLASS", "NOMADIC TRIBE", "VIMUKTA JATI"]),
    "caste_validity": ("Caste Validity Certificate", ["CASTE VALIDITY", "CERTIFICATE OF VALIDITY", "जात वैधता प्रमाणपत्र", "SCRUTINY COMMITTEE"]),
    "ncl": ("Non-Creamy Layer Certificate", ["NON-CREAMY LAYER", "NON CREAMY LAYER", "उन्नत व प्रगत गटात मोडत नसल्याचे प्रमाणपत्र"]),
    "income": ("Income Certificate", ["INCOME CERTIFICATE", "CERTIFICATE OF INCOME", "ANNUAL INCOME CERTIFICATE", "उत्पन्नाचा दाखला", "उत्पन्नाचे प्रमाणपत्र", "मिळकतीचा दाखला"]),
    "domicile": ("Domicile & Nationality Certificate", ["DOMICILE", "NATIONALITY", "अधिवास", "राष्ट्रीयत्व"]),
    "ews": ("EWS Certificate", ["ECONOMICALLY WEAKER SECTION", "EWS", "INCOME AND ASSET CERTIFICATE", "आर्थिकदृष्ट्या दुर्बल घटक"]),
    "gap": ("Gap Certificate", ["GAP CERTIFICATE", "AFFIDAVIT", "DECLARATION", "प्रतिज्ञापत्र"]),
    "defence": ("Defence Certificate", ["DEFENCE", "EX-SERVICEMAN", "SAINIK", "ACTIVE SERVICE"]),
    "pwd": ("PWD / Disability Certificate", ["DISABILITY", "PERSON WITH DISABILITY", "PWD", "DIVYANG", "UDID", "UNIQUE DISABILITY ID"]),
}
TITLE_EXCLUDES = {"ssc": ["HIGHER SECONDARY", "SENIOR SECONDARY", "SENIOR SCHOOL", "CLASS XII", "12TH"], "caste": ["VALIDITY"]}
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
    score = min(round(max(fuzz.token_sort_ratio(ja, jb), fuzz.token_set_ratio(ja, jb))), 99)  # only identical names score 100
    short, long_ = sorted((ta, tb), key=len)
    if len(short) < 2 or not _all_matched(short, long_):  # "Rahul Kumar" vs "RAHUL SHARMA" share one token only
        return "MISMATCH", min(score, FUZZY_MIN - 1)
    return ("FUZZY_MATCH" if score >= FUZZY_MIN else "MISMATCH"), score


def _all_matched(short: list[str], long_: list[str]) -> bool:
    """Every token of the shorter name has its own near-equal token in the longer one."""
    pool = list(long_)
    for t in short:
        best = max(pool, key=lambda x: fuzz.ratio(t, x), default=None)
        if best is None or fuzz.ratio(t, best) < FUZZY_MIN:
            return False
        pool.remove(best)
    return True


def _father_vs(reg: list[str], ex: list[str], student: list[str]) -> tuple[str, int]:
    if not reg or not ex:
        return "MISSING", 0
    given = round(max(fuzz.ratio(reg[0], t) for t in ex))
    if given >= 90:
        rest = [t for t in ex if fuzz.ratio(reg[0], t) < 90]  # what the document adds after the given name
        known = reg[1:] + student  # surname candidates: the father's own, or the student's
        if rest and not any(fuzz.ratio(r, k) >= FUZZY_MIN for r in rest for k in known):
            # "Suresh Patil" is not "SURESH KULKARNI". A father registered by his given name alone cannot be judged: the second word
            # may be the grandfather's name, so an admin decides.
            return ("FUZZY_MATCH" if len(reg) == 1 else "MISMATCH"), given
        if all(t in student for t in reg[1:]):  # any extra registered token is just the student's surname
            return "MATCH", given
    short, long_ = sorted((set(reg), set(ex)), key=len)
    if short <= long_ and (len(short) > 1 or given >= 90):  # "Mahesh Patil" inside "Mahesh Krishna Patil"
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
    return max((_father_vs(reg, [t], student) for t in (toks[1], toks[-1])), key=lambda r: (RANK[r[0]], r[1]))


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


def norm_title(s: str | None) -> str:
    """Upper case, punctuation to spaces; keeps Devanagari letters and their vowel signs."""
    out = []
    for ch in (s or "").upper():
        cat = unicodedata.category(ch)
        out.append(ch if ch.isalnum() or cat.startswith("M") else "" if cat == "Cf" else " ")
    return " ".join("".join(out).split())


def _keyword_in(text: str, keyword: str) -> bool:
    kw = norm_title(keyword)
    if not kw.isascii():
        return kw in text
    if re.search(r"(?<![A-Z0-9])" + re.escape(kw) + r"(?![A-Z0-9])", text):  # whole words: "CLASS X" is not "CLASS XII"
        return True
    return len(kw) >= 12 and fuzz.partial_ratio(kw, text) >= 90  # tolerate a misread letter in a long phrase


def title_slots(text: str) -> list[str]:
    """The upload slots whose heading words the text contains."""
    return [k for k, (_, words) in TITLES.items() if not any(x in text for x in TITLE_EXCLUDES.get(k, [])) and any(_keyword_in(text, w) for w in words)]


def title_row(doc_key: str, ex: dict) -> dict:
    expected, title = TITLES[doc_key][0], ex.get("extracted_document_title")
    if not norm_title(title):
        return _row("title", expected, None, "MISSING", remark="No document title could be read.")
    hits = title_slots(norm_title(f"{title} {ex.get('document_type_detected') or ''}"))
    if doc_key in hits:
        return _row("title", expected, title, "MATCH")
    if not hits:  # a heading we do not know is not proof of a wrong file; the admin looks at it
        return _row("title", expected, title, "FUZZY_MATCH", remark="Unrecognized heading — verify manually.")
    found = next(TITLES[k][0] for k in hits)
    return _row("title", expected, title, "MISMATCH", remark=f"Wrong document uploaded: expected {expected}, found {found}")


def income_validity(ex: dict, today: date, flags: list[str]) -> dict:
    """An income certificate covers one financial year (to 31 March): it must be valid today, by its end date or, failing that, its issue date."""
    wanted, till, issued = "valid for the current year", parse_date(ex.get("valid_till_date")), parse_date(ex.get("issue_date"))
    if ex.get("valid_till_date"):
        if till is None or till < today:
            flags.append("EXPIRED")
            return _row("validity", wanted, ex["valid_till_date"], "MISMATCH", remark="EXPIRED: the certificate is no longer valid.")
        return _row("validity", wanted, ex["valid_till_date"], "MATCH")
    if issued:
        year_end = date(issued.year + (issued.month > 3), 3, 31)
        if year_end < today:
            return _row("validity", wanted, ex["issue_date"], "MISMATCH", remark=f"Issued in the financial year that ended on {year_end:%d %b %Y}; not valid for the current year.")
        return _row("validity", wanted, ex["issue_date"], "MATCH")
    return _row("validity", wanted, None, "MISSING", remark="No issue or validity date could be read.")


def parse_date(s: str | None) -> date | None:
    """ISO, DD/MM/YYYY, DD-MM-YYYY, DD.MM.YYYY and YYYY/MM/DD (Indian documents write day first)."""
    text = (s or "").strip()
    m = re.fullmatch(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", text)
    parts = (m[1], m[2], m[3]) if m else None
    if parts is None and (m := re.fullmatch(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})", text)):
        parts = (m[3], m[2], m[1])
    try:
        return date(*map(int, parts)) if parts else None
    except ValueError:
        return None


def _row(field: str, registered, extracted, status: str, score: int | None = None, remark: str | None = None) -> dict:
    return {
        "field": field, "label": LABELS[field], "registered": None if registered is None else str(registered),
        "extracted": None if extracted in (None, "") else str(extracted), "status": status, "score": score, "remark": remark,
    }


def _marks_gap(registered: float, mode: str, printed: float) -> tuple[float, bool]:
    """(difference, converted) between the registered score and one printed on the marksheet, compared like for like.
    A CGPA is compared with a CGPA, a percentage with a percentage; only a mixed pair is converted with CBSE's 9.5 factor."""
    if mode == "cgpa":
        return (abs(registered - printed), False) if printed <= 10 else (abs(registered * 9.5 - printed), True)
    if printed <= 10 < registered:  # a CGPA printed beside a registered percentage
        return abs(registered - printed * 9.5), True
    return abs(registered - printed), False


def verify_document(student: dict, doc_key: str, ex: dict, today: date) -> dict:
    """student: name, father_name, dob (date), ssc_board, hsc_board, category, ssc/hsc/cet/jee marks."""
    want = REQUIRED[doc_key]
    rows: list[dict] = []
    flags: list[str] = []

    rows.append(title_row(doc_key, ex))
    ex_name = ex.get("extracted_student_name")
    by_father = None
    has_father = bool(name_tokens(student.get("father_name")))  # the father is optional at registration, then nothing is compared with him
    if doc_key == "income":
        if has_father:
            # The holder's name (in extracted_father_name or extracted_student_name) is checked against the father; the student's own name is not.
            holders = [h for h in (ex.get("extracted_father_name"), ex_name) if name_tokens(h)]
            best = max(((_father_vs(name_tokens(student["father_name"]), name_tokens(h), name_tokens(student["name"])), h) for h in holders),
                       key=lambda c: (RANK[c[0][0]], c[0][1]), default=None)
            fstatus, fscore = best[0] if best else ("MISSING", 0)
            rows.append(_row("father", student["father_name"], best[1] if best else None, fstatus, fscore,
                             "The name on the income certificate does not match the father's name." if fstatus == "MISMATCH" else None))
    else:
        status, score = name_match(student["name"], ex_name)
        remark = None
        if status != "MATCH" and doc_key in PARENT_ISSUED:
            cand = _father_vs(name_tokens(student["father_name"]), name_tokens(ex_name), name_tokens(student["name"]))
            # the father's name is a subset of the student's, so a clean father match beats a fuzzy student match
            if cand[0] == "MATCH" or (status not in OK and cand[0] in OK):
                (status, score), remark, by_father = cand, "Issued in the father's name.", cand
        rows.append(_row("name", student["name"], ex_name, status, score, remark))

    if doc_key != "income" and has_father and doc_key in FATHER_CHECKED and (by_father or "father" in want or ex.get("extracted_father_name")):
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
        unreadable = ex.get("extracted_dob") and got is None
        rows.append(_row("dob", student["dob"], ex.get("extracted_dob"), status,
                         remark=f"The date of birth '{ex['extracted_dob']}' could not be read as a date; check it by hand." if unreadable else None))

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

    registered = {"hsc": [student.get("hsc_total_marks")], "mht_cet": [student.get("cet_marks")], "jee": [student.get("jee_marks")]}.get(doc_key, [])
    registered = [m for m in registered if m is not None]
    if "marks" in want and registered:  # an HSC, CET or JEE score is only compared when the admin registered one
        mode = (student.get("hsc_score_mode") or "percentage") if doc_key == "hsc" else "percentage"
        found = [m for m in (ex.get("extracted_marks_obtained"), ex.get("extracted_total_marks_or_percentage")) if m is not None]
        best = min(((_marks_gap(r, mode, m) for r in registered for m in found)), default=None, key=lambda g: g[0])
        if best is None:
            status = "MISSING"
        elif best[1]:  # one side is a CGPA, the other a percentage: the 9.5 factor is only an approximation
            status = "FUZZY_MATCH" if best[0] <= 1.0 else "MISMATCH"
        else:
            status = "MATCH" if best[0] <= 0.01 else "FUZZY_MATCH" if best[0] <= 0.5 else "MISMATCH"
        unit = " CGPA" if mode == "cgpa" else ""
        rows.append(_row("marks", " / ".join(f"{r:g}{unit}" for r in registered), " / ".join(f"{m:g}" for m in found), status))

    issued = parse_date(ex.get("issue_date"))
    if ex.get("issue_date"):
        bad = issued is None or issued > today
        rows.append(_row("issue_date", None, ex["issue_date"], "MISMATCH" if bad else "MATCH", remark="Issue date is in the future." if bad else None))
    if doc_key == "income":
        rows.append(income_validity(ex, today, flags))
    valid = parse_date(ex.get("valid_till_date"))
    if ex.get("valid_till_date") and doc_key != "income":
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
        if key == "ssc" or key in SKIP_CROSS or not name_tokens(ex.get("extracted_student_name")):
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
        res["ok"] = not any(_blocks(r) for r in res["rows"])
        results[key] = res
    return results


def _blocks(row: dict) -> bool:
    """A row fails the document, except an unreadable title: with nothing to compare, the slot match cannot be judged."""
    return row["status"] not in OK and not (row["field"] == "title" and row["status"] == "MISSING")


def remarks(result: dict) -> str | None:
    bad = [f"{r['label']}: {r['remark'] or r['status'].lower().replace('_', ' ')}" for r in result["rows"] if _blocks(r)]
    return "; ".join(bad) or None
