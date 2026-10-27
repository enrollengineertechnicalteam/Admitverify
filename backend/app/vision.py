"""Button 1: read one document image with Groq's vision model and return strict structured fields."""

from __future__ import annotations

import base64
import re
import time

import cv2
import httpx
import numpy as np
from pydantic import BaseModel, field_validator

from .config import get_settings

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
RETRIES = 3  # extra tries on 429 / 5xx / network errors
CALL_GAP_S = 0.5  # pause between documents in a bulk run
_sleep = time.sleep
MAX_IMAGE_BYTES = 3_000_000  # Groq rejects base64 images over 4 MB; base64 adds a third


class VisionNotConfigured(RuntimeError):
    pass


class VisionError(RuntimeError):
    """A failure whose message is safe to show to staff (no paths, no stack traces)."""


def _num(v):
    """Models write '88.4%', '442/500' or '1,20,000/-'; take the first number."""
    if v is None or isinstance(v, (int, float)):
        return v
    m = re.search(r"-?\d+(?:\.\d+)?", str(v).replace(",", ""))
    return float(m.group()) if m else None


class ExtractedDoc(BaseModel):
    document_type_detected: str | None = None
    extracted_document_title: str | None = None  # the heading printed on the document, in English
    extracted_student_name: str | None = None
    extracted_father_name: str | None = None
    extracted_mother_name: str | None = None
    extracted_dob: str | None = None  # YYYY-MM-DD
    extracted_board_or_authority: str | None = None
    extracted_caste_category: str | None = None
    extracted_marks_obtained: float | None = None
    extracted_total_marks_or_percentage: float | None = None
    extracted_annual_income: float | None = None  # income certificate only
    issue_date: str | None = None  # YYYY-MM-DD
    valid_till_date: str | None = None  # YYYY-MM-DD

    @field_validator("extracted_marks_obtained", "extracted_total_marks_or_percentage", "extracted_annual_income", mode="before")
    @classmethod
    def _lenient_number(cls, v):
        return _num(v)

    @field_validator("*", mode="before")
    @classmethod
    def _join_lists(cls, v, info):
        if isinstance(v, (list, tuple)):  # a name returned as ["RAHUL", "PATIL"]
            return " ".join(str(x) for x in v)
        return v


PROMPT = """You read Indian engineering-admission documents: Maharashtra State Board, CBSE and ICSE SSC/HSC marksheets,
Leaving / Transfer Certificates, CET and JEE scorecards, and caste, caste validity, PWD and defence certificates.
Headers and fields may be in English, Marathi or Hindi (Devanagari). Read the image carefully.
Reply with one JSON object and nothing else, using exactly these keys:
document_type_detected, extracted_document_title, extracted_student_name, extracted_father_name, extracted_mother_name, extracted_dob,
extracted_board_or_authority, extracted_caste_category, extracted_marks_obtained,
extracted_total_marks_or_percentage, issue_date, valid_till_date.
Rules:
- extracted_document_title: the title or heading printed at the top of the document, in English capital letters. Translate a Marathi or Hindi title and keep the
  original after it, e.g. INCOME CERTIFICATE (उत्पन्नाचा दाखला). Common titles: शाळा सोडल्याचा दाखला = LEAVING CERTIFICATE, जातीचा दाखला / जात प्रमाणपत्र = CASTE CERTIFICATE,
  जात वैधता प्रमाणपत्र = CASTE VALIDITY CERTIFICATE, उन्नत व प्रगत गटात मोडत नसल्याचे प्रमाणपत्र = NON-CREAMY LAYER CERTIFICATE,
  उत्पन्नाचा दाखला / उत्पन्नाचे प्रमाणपत्र / मिळकतीचा दाखला = INCOME CERTIFICATE, अधिवास व राष्ट्रीयत्व प्रमाणपत्र = DOMICILE AND NATIONALITY CERTIFICATE,
  प्रतिज्ञापत्र = AFFIDAVIT, आर्थिकदृष्ट्या दुर्बल घटक = ECONOMICALLY WEAKER SECTION CERTIFICATE.
- Names: English capital letters (transliterate Devanagari), spelled exactly as on the document.
- Dates: YYYY-MM-DD, with Devanagari digits converted to 0-9. null when the date is absent.
- extracted_caste_category: the constitutional category written in full as printed (e.g. Other Backward Class). If only an abbreviation is printed, return it unchanged.
- extracted_marks_obtained: total marks obtained, as a number. extracted_total_marks_or_percentage: the percentage or the maximum marks, as a number.
- Use null for anything not visible or too blurry to read. Never guess."""

# Maharashtra leaving certificates are usually Marathi (Devanagari); the rule engine compares English text only.
LC_PROMPT = """This document is a Leaving / Transfer Certificate (शाळा सोडल्याचा दाखला / दाखला), printed or handwritten in Marathi (Devanagari).
Read every Marathi field accurately, then return ENGLISH values:
- विद्यार्थ्याचे नाव / Student's full name -> extracted_student_name
- वडिलांचे नाव / Father's name -> extracted_father_name
- आईचे नाव / Mother's name -> extracted_mother_name
- जात व पोटजात / Caste and sub-caste -> extracted_caste_category, as the full English category name
  (इतर मागास वर्ग -> Other Backward Class, अनुसूचित जाती -> Scheduled Caste, अनुसूचित जमाती -> Scheduled Tribe,
  विमुक्त जाती -> Vimukta Jati, भटक्या जमाती -> Nomadic Tribe (add - B, - C or - D if a letter is printed), खुला -> General)
- जन्मदिनांक / Date of birth (read both the figures and the words) -> extracted_dob as YYYY-MM-DD
- शाळा सोडल्याचा दिनांक / Date of leaving school -> issue_date as YYYY-MM-DD
Transliterate names into standard English capital letters, e.g. "पाटील सार्थक महेश" -> "PATIL SARTHAK MAHESH".
Convert Marathi digits (०१२३४५६७८९) to 0-9. Never leave Devanagari characters in the returned values."""

CASTE_PROMPT = """This document is a caste or caste validity certificate. Read the whole certificate (header, title and body sentences such as
"belongs to the ... caste, which is recognised as Socially and Educationally Backward Class"). It names the sub-caste (for example Maratha, Kunbi, Mali)
and also the constitutional category in full: Socially and Educationally Backward Class, Other Backward Class, Special Backward Category,
Scheduled Caste, Scheduled Tribe, Vimukta Jati / Denotified Tribe, Nomadic Tribe (with the letter B, C or D if printed, e.g. "Nomadic Tribe - B") or Economically Weaker Section.
extracted_caste_category must contain that full-form category exactly as the certificate states it; when the sub-caste is also printed,
combine them, e.g. "Maratha - Socially and Educationally Backward Class". Translate Marathi or Hindi wording into the English full form.
If the certificate prints only a short form such as SEBC or OBC with no full form, return that short form unchanged. Never return the sub-caste alone."""


# Maharashtra revenue certificates (MahaOnline, Tehsildar) are often Marathi or bilingual.
DEVANAGARI = """Transliterate names into standard English capital letters (e.g. "पाटील सार्थक महेश" -> "PATIL SARTHAK MAHESH"). Convert Marathi digits (०१२३४५६७८९) to 0-9
and all dates to YYYY-MM-DD. Never leave Devanagari characters in the returned values."""

CET_PROMPT = """This document is an MHT-CET or JEE Main score card / marksheet. Return the candidate's name, father's name, mother's name and date of birth,
and the issuing authority in extracted_board_or_authority (for example "State Common Entrance Test Cell, Maharashtra" or "National Testing Agency (NTA)").
Put the percentile score as a number in extracted_total_marks_or_percentage; put a raw score in extracted_marks_obtained only if one is printed separately."""

HSC_PROMPT = """This document is an HSC (12th) marksheet. Return the student's name, father's name, mother's name, the examining board in extracted_board_or_authority,
the total marks obtained in extracted_marks_obtained and the percentage in extracted_total_marks_or_percentage."""

NCL_PROMPT = """This document is a Non-Creamy Layer certificate (उन्नत व प्रगत गटात मोडत नसल्याचे प्रमाणपत्र), in Marathi or bilingual English / Marathi.
Return the candidate's name and father's name, the category or the non-creamy-layer statement in extracted_caste_category (the full category name as printed),
the issue date, and valid_till_date: the validity is strict (often up to 31 March of the admission year), so read it carefully."""

INCOME_PROMPT = """This document is an Income Certificate (उत्पन्नाचा दाखला / उत्पन्नाचे प्रमाणपत्र / मिळकतीचा दाखला) issued by the Tehsildar / MahaOnline, often in Marathi.
In Maharashtra it is issued in the name of the father or parent, not the student. Take the applicant / holder printed on it (श्री. / श्रीमती ...) and put that
name in extracted_father_name. If a son, daughter or ward is also named, put that name in extracted_student_name; otherwise leave it null.
Put the annual income as a number in extracted_annual_income. Read issue_date and valid_till_date carefully: the certificate is valid for one financial year,
usually until 31 March, so convert that date to YYYY-MM-DD."""

DOMICILE_PROMPT = """This document is a Domicile and Nationality certificate (अधिवास व राष्ट्रीयत्व प्रमाणपत्र) issued by a Maharashtra Tehsildar / Executive Magistrate.
Return the student's name and father's name, the issuing authority and state in extracted_board_or_authority (for example "Maharashtra", and the nationality "Indian" if printed), and issue_date."""

EWS_PROMPT = """This document is an Economically Weaker Section (EWS) eligibility certificate. Return the student's name and father's name.
extracted_caste_category must be the words "Economically Weaker Section" in full when they are printed; if only the abbreviation EWS is printed, return that unchanged.
Read issue_date and valid_till_date."""

GAP_PROMPT = """This document is a Gap Certificate, an affidavit on stamp paper. Return the student's name, father's name and the date of the affidavit as issue_date."""

DEFENCE_PROMPT = """This document is a Defence quota certificate (Zilla Sainik Welfare Officer / Ex-Serviceman / Active Service certificate).
extracted_student_name is the ward (son or daughter) it names; extracted_father_name is the serviceman. If only the serviceman is named, put that name in
extracted_student_name. Put the issuing office in extracted_board_or_authority and read issue_date."""

DOC_PROMPTS = {
    "lc": LC_PROMPT, "caste": CASTE_PROMPT, "caste_validity": CASTE_PROMPT,
    "mht_cet": CET_PROMPT, "jee": CET_PROMPT, "hsc": HSC_PROMPT,
    "ncl": NCL_PROMPT + "\n" + DEVANAGARI, "income": INCOME_PROMPT + "\n" + DEVANAGARI, "domicile": DOMICILE_PROMPT + "\n" + DEVANAGARI,
    "ews": EWS_PROMPT + "\n" + DEVANAGARI, "gap": GAP_PROMPT + "\n" + DEVANAGARI, "defence": DEFENCE_PROMPT + "\n" + DEVANAGARI,
}


def system_prompt(doc_key: str | None) -> str:
    extra = DOC_PROMPTS.get(doc_key or "")
    return PROMPT + "\n\n" + extra if extra else PROMPT


def looks_unreadable(ex: ExtractedDoc) -> bool:
    """No name and almost nothing else: the scan is too blurry or dark for the model to read."""
    others = [v for k, v in ex.model_dump().items() if k not in ("document_type_detected", "extracted_document_title", "extracted_student_name")]
    return not (ex.extracted_student_name or ex.extracted_father_name) and sum(v is not None for v in others) < 2


def _fit(image: bytes, mime: str) -> tuple[bytes, str]:
    """Re-encode as JPEG, shrinking if needed, so the base64 payload stays under Groq's limit."""
    if len(image) <= MAX_IMAGE_BYTES:
        return image, mime
    img = cv2.imdecode(np.frombuffer(image, np.uint8), cv2.IMREAD_COLOR)
    while True:
        data = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 85])[1].tobytes()
        if len(data) <= MAX_IMAGE_BYTES:
            return data, "image/jpeg"
        img = cv2.resize(img, None, fx=0.75, fy=0.75, interpolation=cv2.INTER_AREA)


def _parse(content: str) -> ExtractedDoc:
    text = re.sub(r"<think>.*?</think>", "", content, flags=re.S)  # reasoning models may prepend their thinking
    start, end = text.find("{"), text.rfind("}")
    return ExtractedDoc.model_validate_json(text[start : end + 1] if start != -1 else text)


def extract(image: bytes, mime: str, doc_key: str | None = None) -> ExtractedDoc:
    s = get_settings()
    if not s.groq_api_key:
        raise VisionNotConfigured("Set GROQ_API_KEY to enable AI extraction.")
    image, mime = _fit(image, mime)
    uri = f"data:{mime};base64,{base64.b64encode(image).decode()}"
    body = {
        "model": s.groq_model,
        "temperature": 0.0,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": system_prompt(doc_key)},
            {"role": "user", "content": [
                {"type": "text", "text": "Extract the fields from this document as JSON."},
                {"type": "image_url", "image_url": {"url": uri}},
            ]},
        ],
    }
    for attempt in range(RETRIES + 1):
        last = attempt == RETRIES
        try:
            resp = httpx.post(GROQ_URL, headers={"Authorization": f"Bearer {s.groq_api_key}"}, json=body, timeout=90)
        except httpx.TransportError as exc:
            if last:
                raise VisionError("The AI service could not be reached. Try again in a minute.") from exc
            _sleep(2**attempt)
            continue
        if resp.status_code == 429 or resp.status_code >= 500:
            if last:
                raise VisionError(f"The AI service is busy (HTTP {resp.status_code}). Try again in a minute.")
            _sleep(_retry_after(resp, attempt))
            continue
        break
    if resp.status_code != 200:
        raise VisionError(f"Groq API {resp.status_code}: {resp.text[:300]}")
    try:
        content = resp.json()["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise VisionError("The AI service returned an unexpected response.") from exc
    if not content:
        raise VisionError("The AI service returned an empty answer.")
    return _parse(content)


def _retry_after(resp, attempt: int) -> float:
    try:
        return min(float(resp.headers.get("Retry-After")), 30.0)
    except (TypeError, ValueError, AttributeError):
        return float(2**attempt)
