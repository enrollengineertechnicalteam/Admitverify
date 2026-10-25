"""Button A: read one document image with Gemini and return strict structured fields."""

from __future__ import annotations

from pydantic import BaseModel

from .config import get_settings


class GeminiNotConfigured(RuntimeError):
    pass


class ExtractedDoc(BaseModel):
    document_type_detected: str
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


PROMPT = """You read Indian admission documents (SSC/HSC marksheets, leaving certificates, CET/JEE scorecards,
caste, caste validity, defence and disability certificates). Headers and fields may be in English,
Marathi or Hindi (Devanagari).
Return only the requested fields for the document in the image:
- Write every name in English capital letters (transliterate Devanagari), exactly as spelled on the document.
- Dates as YYYY-MM-DD; convert Devanagari digits to 0-9. Use null when a date is absent.
- extracted_caste_category: the category/caste group as printed (e.g. OBC, SC, VJ-A, NT-B, SEBC).
- extracted_marks_obtained: total marks obtained; extracted_total_marks_or_percentage: the percentage or the maximum marks, as printed.
- Use null for anything not visible. Never guess."""


def extract(image: bytes, mime: str) -> ExtractedDoc:
    s = get_settings()
    if not s.gemini_api_key:
        raise GeminiNotConfigured("Set GEMINI_API_KEY to enable Gemini extraction.")
    from google import genai
    from google.genai import types

    resp = genai.Client(api_key=s.gemini_api_key).models.generate_content(
        model=s.gemini_model,
        contents=[types.Part.from_bytes(data=image, mime_type=mime), PROMPT],
        config=types.GenerateContentConfig(response_mime_type="application/json", response_schema=ExtractedDoc, temperature=0),
    )
    return resp.parsed or ExtractedDoc.model_validate_json(resp.text)
