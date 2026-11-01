"""Mandatory / optional switches the Super Admin controls (registration fields and document slots).

Rows live in field_requirement; a key with no row uses the default below. Each request reads the table once
(cached on its DB session), so a change applies at once and nothing is stale across workers.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import FieldRequirement

# key -> (label, mandatory by default, message when it is mandatory and blank)
FIELDS: dict[str, tuple[str, bool, str]] = {
    "father_name": ("Father's name", True, "Enter the father's name."),
    "mobile": ("Mobile number", False, "Enter the mobile number."),
    "ssc_total_marks": ("SSC marks / percentage", False, "Enter the SSC marks or percentage."),
    "hsc_total_marks": ("HSC marks / percentage", False, "Enter the HSC marks or percentage."),
    "cet_marks": ("MHT-CET percentile", False, "Enter the MHT-CET percentile."),
    "jee_marks": ("JEE percentile", False, "Enter the JEE percentile."),
}
# Document slots: the usual default (a category can still hide a slot altogether).
DOCS: dict[str, bool] = {
    "mht_cet": True, "jee": False, "ssc": True, "hsc": True, "lc": True, "caste": True, "caste_validity": True, "ncl": True,
    "income": True, "domicile": True, "gap": False, "ews": True, "defence": True, "pwd": True,
}
DOC_PREFIX = "doc."


def valid_key(key: str) -> bool:
    return key in FIELDS or (key.startswith(DOC_PREFIX) and key[len(DOC_PREFIX):] in DOCS)


def overrides(db: Session) -> dict[str, bool]:
    if "requirements" not in db.info:
        db.info["requirements"] = {r.key: r.required for r in db.execute(select(FieldRequirement)).scalars()}
    return db.info["requirements"]


def forget(db: Session) -> None:
    db.info.pop("requirements", None)


def field_required(db: Session, key: str) -> bool:
    return overrides(db).get(key, FIELDS[key][1])


def missing_fields(db: Session, values: dict) -> dict[str, str]:
    """{field: message} for every mandatory registration field that is blank."""
    return {k: msg for k, (_, _, msg) in FIELDS.items() if field_required(db, k) and values.get(k) in (None, "")}
