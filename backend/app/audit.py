from __future__ import annotations

from fastapi import Request
from sqlalchemy.orm import Session

from .models import AuditLog
from .ratelimit import client_ip


def audit(
    db: Session,
    request: Request | None,
    *,
    action: str,
    actor_type: str,
    actor_id: str | None = None,
    entity: str | None = None,
    entity_id: str | None = None,
    detail: dict | None = None,
) -> None:
    """Add an append-only audit row to the current transaction (caller commits)."""
    db.add(
        AuditLog(
            actor_type=actor_type,
            actor_id=actor_id,
            action=action,
            entity=entity,
            entity_id=entity_id,
            detail_json=detail,
            ip=client_ip(request) if request else None,
        )
    )
