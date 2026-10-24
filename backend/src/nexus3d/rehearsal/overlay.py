"""Simulated statuses laid over the own inventory (ADR 0028).

Each is one more status signal, ``simulation``, flagged ``simulated``: the worst status,
incidents, the timeline, alerts and investigations already treat it as simulated. No
connector, agent or piece of infrastructure is involved."""

import threading
import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from nexus3d.domain import SIMULATION_SIGNAL, Status
from nexus3d.inventory.models import ResourceRow, StatusSampleRow

MAX_RESOURCES = 100
GRACE_SECONDS = 3600
"""A signal outlives its end by this much, so it never turns "unknown" before the
overlay removes it."""


class OverlayFullError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class Simulated:
    status: Status
    detail: str
    until: datetime


class Overlay:
    """Changed on the event loop, read by the evaluation in a worker thread."""

    def __init__(self) -> None:
        self._entries: dict[uuid.UUID, Simulated] = {}
        self._lock = threading.Lock()

    def set(self, resource_id: uuid.UUID, simulated: Simulated) -> None:
        if simulated.status not in (Status.DOWN, Status.DEGRADED):
            raise ValueError("only down or degraded can be simulated")
        with self._lock:
            if resource_id not in self._entries and len(self._entries) >= MAX_RESOURCES:
                raise OverlayFullError
            self._entries[resource_id] = simulated

    def clear(self, resource_id: uuid.UUID | None = None) -> None:
        with self._lock:
            if resource_id is None:
                self._entries.clear()
            else:
                self._entries.pop(resource_id, None)

    def entries(self, now: datetime) -> dict[uuid.UUID, Simulated]:
        with self._lock:
            for rid in [r for r, s in self._entries.items() if s.until <= now]:
                del self._entries[rid]
            return dict(self._entries)

    def apply(self, session: Session, now: datetime) -> None:
        """Write the overlay as signals and remove the ones no longer in it (also those
        left over from before a restart)."""
        active = self.entries(now)
        for old in session.scalars(
            select(StatusSampleRow).where(StatusSampleRow.signal == SIMULATION_SIGNAL)
        ):
            if old.resource_id not in active:
                session.delete(old)
        present = set(
            session.scalars(
                select(ResourceRow.id).where(
                    ResourceRow.id.in_(list(active)), ResourceRow.removed_at.is_(None)
                )
            )
        )
        for rid, sim in active.items():
            if rid not in present:
                continue
            row = session.get(StatusSampleRow, (rid, SIMULATION_SIGNAL))
            if row is None:
                row = StatusSampleRow(resource_id=rid, signal=SIMULATION_SIGNAL)
                session.add(row)
            row.status = sim.status
            row.observed_at = now
            row.collected_at = now
            row.ttl_seconds = int((sim.until - now).total_seconds()) + GRACE_SECONDS
            row.detail = sim.detail[:500]
            row.simulated = True
        session.flush()
