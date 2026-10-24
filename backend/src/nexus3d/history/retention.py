"""How long what accumulates is kept (ADR 0030). Runs once a day."""

from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from nexus3d.audit.models import AuditEventRow
from nexus3d.diagnosis.models import DiagnosisRunRow
from nexus3d.history.models import LoadSampleRow, StatusChangeRow
from nexus3d.tools.models import EvidenceRow, ToolCallRow

STATUS_DAYS = 35
"""Status changes: enough for 30 days of availability with the status before them."""
LOAD_DAYS = 7


@dataclass(frozen=True, slots=True)
class Keep:
    investigations_days: int = 90
    """Investigations with their evidence and tool calls, also the chat's; 0: forever."""
    audit_days: int = 365
    """The audit log; 0: forever."""


def prune(session: Session, now: datetime, keep: Keep) -> dict[str, int]:
    """Delete what is older than kept; the counts of what went."""
    gone: dict[str, int] = {}
    # The status a resource had before the window counts for availability: keep the
    # newest change before the cutoff of each resource.
    cutoff = now - timedelta(days=STATUS_DAYS)
    newest: dict[object, tuple[datetime, object]] = {}
    old: list[object] = []
    for rid, at, row_id in session.execute(
        select(StatusChangeRow.resource_id, StatusChangeRow.at, StatusChangeRow.id).where(
            StatusChangeRow.at < cutoff
        )
    ):
        current = newest.get(rid)
        if current is None or at > current[0]:
            if current is not None:
                old.append(current[1])
            newest[rid] = (at, row_id)
        else:
            old.append(row_id)
    gone["status changes"] = _delete_ids(session, StatusChangeRow, old)
    gone["load steps"] = _count(
        session.execute(
            delete(LoadSampleRow).where(LoadSampleRow.bucket < now - timedelta(days=LOAD_DAYS))
        )
    )
    if keep.investigations_days > 0:
        before = now - timedelta(days=keep.investigations_days)
        gone["investigations"] = _count(
            session.execute(
                delete(DiagnosisRunRow).where(
                    DiagnosisRunRow.finished_at.is_not(None), DiagnosisRunRow.finished_at < before
                )
            )
        )
        gone["evidence"] = _count(
            session.execute(delete(EvidenceRow).where(EvidenceRow.collected_at < before))
        )
        gone["tool calls"] = _count(
            session.execute(delete(ToolCallRow).where(ToolCallRow.started_at < before))
        )
    if keep.audit_days > 0:
        gone["audit entries"] = _count(
            session.execute(
                delete(AuditEventRow).where(
                    AuditEventRow.at < now - timedelta(days=keep.audit_days)
                )
            )
        )
    return {k: v for k, v in gone.items() if v}


def _delete_ids(session: Session, model: type[StatusChangeRow], ids: list[object]) -> int:
    for start in range(0, len(ids), 500):
        session.execute(delete(model).where(model.id.in_(ids[start : start + 500])))
    return len(ids)


def _count(result: object) -> int:
    return int(getattr(result, "rowcount", 0) or 0)
