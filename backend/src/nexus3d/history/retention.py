"""How long what accumulates is kept (ADR 0030). Runs once a day, in batches, each in
a transaction of its own, so the database is never locked for long."""

import uuid
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import delete, func, select, tuple_, update
from sqlalchemy.orm import Session, aliased

from nexus3d.alerts.models import DeliveryRow, DeliveryState, MessageKind
from nexus3d.audit.models import AuditEventRow
from nexus3d.auth.models import InvitationRow, SessionRow
from nexus3d.diagnosis.models import DiagnosisRunRow
from nexus3d.history.models import LoadSampleRow, StatusChangeRow
from nexus3d.inventory.models import ResourceRow
from nexus3d.push.models import PushSubscriptionRow
from nexus3d.tools.models import EvidenceRow, ToolCallRow

STATUS_DAYS = 35
"""Status changes: enough for 30 days of availability with the status before them."""
LOAD_DAYS = 7
REMOVED_DAYS = 30
"""Resources gone from their source, with their history, samples, relations and
incident memberships (the database deletes those with them)."""
INVITATION_DAYS = 30
"""Invitations used or expired that long ago."""
REPEATS_KEPT = 50
"""Repeat messages kept per alert and channel, the newest; the first message of an
alert is not a repeat and stays with it."""
BATCH = 2000
"""Rows deleted per kind and transaction."""


@dataclass(frozen=True, slots=True)
class Keep:
    investigations_days: int = 90
    """Investigations with their evidence and tool calls, also the chat's; 0: forever."""
    audit_days: int = 365
    """The audit log; 0: forever."""


def _ids(session: Session, query: object, limit: int) -> list[uuid.UUID]:
    return list(session.scalars(query.limit(limit)))  # type: ignore[attr-defined]


def prune_batch(session: Session, now: datetime, keep: Keep, limit: int = BATCH) -> Counter[str]:
    """One batch of everything older than kept; the counts of what went."""
    gone: Counter[str] = Counter()
    cutoff = now - timedelta(days=STATUS_DAYS)
    # Older than the cutoff, unless it is the newest such row of its resource (the
    # status a window starts with); ties broken by id.
    newer = aliased(StatusChangeRow)
    old_status = _ids(
        session,
        select(StatusChangeRow.id).where(
            StatusChangeRow.at < cutoff,
            select(newer.id)
            .where(
                newer.resource_id == StatusChangeRow.resource_id,
                newer.at < cutoff,
                (newer.at > StatusChangeRow.at)
                | ((newer.at == StatusChangeRow.at) & (newer.id > StatusChangeRow.id)),
            )
            .exists(),
        ),
        limit,
    )
    if old_status:
        session.execute(delete(StatusChangeRow).where(StatusChangeRow.id.in_(old_status)))
        gone["status changes"] += len(old_status)
    # One statement per batch (one per row took seconds for a week of steps).
    old_load = (
        select(LoadSampleRow.resource_id, LoadSampleRow.bucket)
        .where(LoadSampleRow.bucket < now - timedelta(days=LOAD_DAYS))
        .limit(limit)
    )
    gone["load steps"] += _count(
        session.execute(
            delete(LoadSampleRow).where(
                tuple_(LoadSampleRow.resource_id, LoadSampleRow.bucket).in_(old_load)
            )
        )
    )
    if keep.investigations_days > 0:
        before = now - timedelta(days=keep.investigations_days)
        runs = _ids(
            session,
            select(DiagnosisRunRow.id).where(
                DiagnosisRunRow.finished_at.is_not(None), DiagnosisRunRow.finished_at < before
            ),
            limit,
        )
        if runs:
            # A run goes with its evidence and tool calls, whenever they were collected.
            gone["evidence"] += _count(
                session.execute(delete(EvidenceRow).where(EvidenceRow.run_id.in_(runs)))
            )
            gone["tool calls"] += _count(
                session.execute(delete(ToolCallRow).where(ToolCallRow.run_id.in_(runs)))
            )
            session.execute(delete(DiagnosisRunRow).where(DiagnosisRunRow.id.in_(runs)))
            gone["investigations"] += len(runs)
        # The chat's evidence and tool calls (no run of an investigation) by their age;
        # those of a run that is still kept stay with it.
        runs_kept = select(DiagnosisRunRow.id)
        evidence = _ids(
            session,
            select(EvidenceRow.id).where(
                EvidenceRow.collected_at < before, EvidenceRow.run_id.not_in(runs_kept)
            ),
            limit,
        )
        if evidence:
            session.execute(delete(EvidenceRow).where(EvidenceRow.id.in_(evidence)))
            gone["evidence"] += len(evidence)
        calls = _ids(
            session,
            select(ToolCallRow.id).where(
                ToolCallRow.started_at < before, ToolCallRow.run_id.not_in(runs_kept)
            ),
            limit,
        )
        if calls:
            session.execute(delete(ToolCallRow).where(ToolCallRow.id.in_(calls)))
            gone["tool calls"] += len(calls)
    if keep.audit_days > 0:
        audit = _ids(
            session,
            select(AuditEventRow.id).where(
                AuditEventRow.at < now - timedelta(days=keep.audit_days)
            ),
            limit,
        )
        if audit:
            session.execute(delete(AuditEventRow).where(AuditEventRow.id.in_(audit)))
            gone["audit entries"] += len(audit)
    gone += _prune_inventory_and_alerts(session, now, limit)
    # Ended sign-ins (also those nobody signs in after) and the browsers subscribed by
    # them: those receive nothing any more (ADR 0034); the console subscribes again
    # after the next sign-in.
    ended = _ids(session, select(SessionRow.token_hash).where(SessionRow.expires_at <= now), limit)
    if ended:
        session.execute(delete(SessionRow).where(SessionRow.token_hash.in_(ended)))
        gone["sessions"] += len(ended)
    orphans = _ids(
        session,
        select(PushSubscriptionRow.id).where(
            PushSubscriptionRow.session_id.is_(None)
            | PushSubscriptionRow.session_id.not_in(select(SessionRow.id))
        ),
        limit,
    )
    if orphans:
        session.execute(delete(PushSubscriptionRow).where(PushSubscriptionRow.id.in_(orphans)))
        gone["push subscriptions"] += len(orphans)
    return +gone


def _prune_inventory_and_alerts(session: Session, now: datetime, limit: int) -> Counter[str]:
    gone: Counter[str] = Counter()
    removed = _ids(
        session,
        select(ResourceRow.id).where(
            ResourceRow.removed_at.is_not(None),
            ResourceRow.removed_at < now - timedelta(days=REMOVED_DAYS),
        ),
        limit,
    )
    if removed:
        session.execute(
            update(ResourceRow).where(ResourceRow.merged_into.in_(removed)).values(merged_into=None)
        )
        session.execute(delete(ResourceRow).where(ResourceRow.id.in_(removed)))
        gone["removed resources"] += len(removed)
    newest_first = (
        func.row_number()
        .over(
            partition_by=(DeliveryRow.alert_id, DeliveryRow.channel_id),
            order_by=(DeliveryRow.created_at.desc(), DeliveryRow.id.desc()),
        )
        .label("place")
    )
    ranked = (
        select(DeliveryRow.id, newest_first)
        .where(
            DeliveryRow.kind == MessageKind.REPEAT,
            DeliveryRow.alert_id.is_not(None),
            DeliveryRow.state != DeliveryState.QUEUED,
        )
        .subquery()
    )
    repeats = _ids(session, select(ranked.c.id).where(ranked.c.place > REPEATS_KEPT), limit)
    if repeats:
        session.execute(delete(DeliveryRow).where(DeliveryRow.id.in_(repeats)))
        gone["repeat messages"] += len(repeats)
    before = now - timedelta(days=INVITATION_DAYS)
    invitations = _ids(
        session,
        select(InvitationRow.id).where(
            (InvitationRow.used_at < before)
            | (InvitationRow.used_at.is_(None) & (InvitationRow.expires_at < before))
        ),
        limit,
    )
    if invitations:
        session.execute(delete(InvitationRow).where(InvitationRow.id.in_(invitations)))
        gone["invitations"] += len(invitations)
    return gone


def prune(
    run: Callable[[Callable[[Session], Counter[str]]], Counter[str]],
    now: datetime,
    keep: Keep,
    limit: int = BATCH,
) -> dict[str, int]:
    """Batches until nothing is left to delete; ``run`` runs one in a transaction of
    its own and returns its counts."""
    total: Counter[str] = Counter()
    while True:
        gone = run(lambda session: prune_batch(session, now, keep, limit))
        total += gone
        if not gone:
            return dict(total)


def _count(result: object) -> int:
    return int(getattr(result, "rowcount", 0) or 0)
