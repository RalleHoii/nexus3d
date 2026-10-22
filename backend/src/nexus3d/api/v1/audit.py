import uuid
from typing import Annotated

from fastapi import APIRouter, Query
from pydantic import BaseModel

from nexus3d.api.context import SessionDep
from nexus3d.api.problems import PROBLEM_RESPONSES
from nexus3d.api.security import UserDep
from nexus3d.audit.queries import AuditEventView, list_audit
from nexus3d.domain import Role

router = APIRouter(tags=["audit"], responses=PROBLEM_RESPONSES)


class AuditPage(BaseModel):
    items: list[AuditEventView]
    next_cursor: str | None


@router.get("/audit", operation_id="listAudit")
def get_audit(
    session: SessionDep,
    user: UserDep,
    cursor: Annotated[
        uuid.UUID | None, Query(description="Opaque cursor from a previous page's `next_cursor`.")
    ] = None,
    run_id: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> AuditPage:
    """Audit log, newest first. Read-only: there is no API to change or delete entries.
    Administrators see every entry, everyone else their own (ADR 0020)."""
    actor = None if user.allows(Role.ADMIN) else user.username
    items, next_cursor = list_audit(session, before=cursor, run_id=run_id, limit=limit, actor=actor)
    return AuditPage(items=items, next_cursor=next_cursor)
