import uuid
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from nexus3d.audit.models import AuditEventRow
from nexus3d.domain import AuditAction, AuditOutcome


def record(
    session: Session,
    *,
    at: datetime,
    actor: str,
    action: AuditAction,
    outcome: AuditOutcome,
    detail: str | None = None,
    data: dict[str, Any] | None = None,
    run_id: uuid.UUID | None = None,
) -> AuditEventRow:
    event = AuditEventRow(
        at=at,
        actor=actor[:100],
        action=action,
        outcome=outcome,
        detail=detail[:1000] if detail else None,
        data=data,
        run_id=run_id,
    )
    session.add(event)
    return event
