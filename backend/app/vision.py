"""Button 1: read one document image with Groq's vision model and return strict structured fields."""

from __future__ import annotations

import base64
import re

import cv2
import httpx
import numpy as np
from pydantic import BaseModel

from .config import get_settings

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
MAX_IMAGE_BYTES = 3_000_000  # Groq rejects base64 images over 4 MB; base64 adds a third


class VisionNotConfigured(RuntimeError):
    pass


class ExtractedDoc(BaseModel):
    document_type_detected: str | None = None
    extracted_student_name: str | None = None
    extracted_father_name: str | None = None
    extracted_mother_name: str | None = None
    extracted_dob: str | None = None  # YYYY-MM-DD
    extracted_board_or_authority: str | None = None
    extracted_caste_category: str | None = None
    extracted_marks_obtained: float | None = None
    extracted_total_marks_or_percentage: float | None = None
    issue_date: str | None = None  # YYYY-MM-DD
    valid_till_date: str | None = None  # YYYY-MM-DD


PROMPT = """You read Indian engineering-admission documents: Maharashtra State Board, CBSE and ICSE SSC/HSC marksheets,
Leaving / Transfer Certificates, CET and JEE scorecards, and caste, caste validity, PWD and defence certificates.
Headers and fields may be in English, Marathi or Hindi (Devanagari). Read the image carefully.
Reply with one JSON object and nothing else, using exactly these keys:
document_type_detected, extracted_student_name, extracted_father_name, extracted_mother_name, extracted_dob,
extracted_board_or_authority, extracted_caste_category, extracted_marks_obtained,
extracted_total_marks_or_percentage, issue_date, valid_till_date.
Rules:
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
  विमुक्त जाती -> Vimukta Jati, भटक्या जमाती -> Nomadic Tribe, खुला -> General)
- जन्मदिनांक / Date of birth (read both the figures and the words) -> extracted_dob as YYYY-MM-DD
- शाळा सोडल्याचा दिनांक / Date of leaving school -> issue_date as YYYY-MM-DD
Transliterate names into standard English capital letters, e.g. "पाटील सार्थक महेश" -> "PATIL SARTHAK MAHESH".
Convert Marathi digits (०१२३४५६७८९) to 0-9. Never leave Devanagari characters in the returned values."""

CASTE_PROMPT = """This document is a caste or caste validity certificate. Read the whole certificate (header, title and body sentences such as
"belongs to the ... caste, which is recognised as Socially and Educationally Backward Class"). It names the sub-caste (for example Maratha, Kunbi, Mali)
and also the constitutional category in full: Socially and Educationally Backward Class, Other Backward Class, Special Backward Category,
Scheduled Caste, Scheduled Tribe, Vimukta Jati / Nomadic Tribes or Economically Weaker Section.
extracted_caste_category must contain that full-form category exactly as the certificate states it; when the sub-caste is also printed,
combine them, e.g. "Maratha - Socially and Educationally Backward Class". Translate Marathi or Hindi wording into the English full form.
If the certificate prints only a short form such as SEBC or OBC with no full form, return that short form unchanged. Never return the sub-caste alone."""


def system_prompt(doc_key: str | None) -> str:
    extra = {"lc": LC_PROMPT, "caste": CASTE_PROMPT, "caste_validity": CASTE_PROMPT}.get(doc_key or "")
    return PROMPT + "\n\n" + extra if extra else PROMPT


def looks_unreadable(ex: ExtractedDoc) -> bool:
    """No name and almost nothing else: the scan is too blurry or dark for the model to read."""
    others = [v for k, v in ex.model_dump().items() if k not in ("document_type_detected", "extracted_student_name")]
    return not ex.extracted_student_name and sum(v is not None for v in others) < 2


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
    resp = httpx.post(
        GROQ_URL,
        headers={"Authorization": f"Bearer {s.groq_api_key}"},
        json={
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
        },
        timeout=90,
    )
    if resp.status_code != 200:
        raise RuntimeError(f"Groq API {resp.status_code}: {resp.text[:300]}")
    return _parse(resp.json()["choices"][0]["message"]["content"])
