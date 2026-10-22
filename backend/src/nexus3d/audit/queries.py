import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from nexus3d.audit.models import AuditEventRow
from nexus3d.domain import AuditAction, AuditOutcome


class AuditEventView(BaseModel):
    id: uuid.UUID
    at: datetime
    actor: str
    action: AuditAction
    outcome: AuditOutcome
    run_id: uuid.UUID | None
    detail: str | None
    data: dict[str, Any] | None


def list_audit(
    session: Session,
    *,
    before: uuid.UUID | None = None,
    run_id: uuid.UUID | None = None,
    limit: int = 100,
    actor: str | None = None,
) -> tuple[list[AuditEventView], str | None]:
    """Newest first; ``actor``: only that user's entries."""
    query = select(AuditEventRow).order_by(AuditEventRow.id.desc()).limit(limit + 1)
    if before is not None:
        query = query.where(AuditEventRow.id < before)
    if run_id is not None:
        query = query.where(AuditEventRow.run_id == run_id)
    if actor is not None:
        query = query.where(AuditEventRow.actor == actor)
    rows = list(session.scalars(query))
    page = rows[:limit]
    cursor = str(page[-1].id) if len(rows) > limit and page else None
    views = [
        AuditEventView(
            id=r.id,
            at=r.at,
            actor=r.actor,
            action=r.action,
            outcome=r.outcome,
            run_id=r.run_id,
            detail=r.detail,
            data=r.data,
        )
        for r in page
    ]
    return views, cursor
