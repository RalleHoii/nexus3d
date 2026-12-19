"""History and retention (ADR 0030): status changes behind availability, load in
five-minute steps, and what is kept how long."""

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from itertools import pairwise

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from nexus3d.alerts.models import (
    AlertRow,
    AlertState,
    ChannelKind,
    ChannelRow,
    DeliveryRow,
    DeliveryState,
    MessageKind,
    RuleRow,
    Trigger,
)
from nexus3d.audit.log import record
from nexus3d.audit.models import AuditEventRow
from nexus3d.auth.models import InvitationRow
from nexus3d.db import SessionFactory, transaction
from nexus3d.diagnosis.models import DiagnosisRunRow
from nexus3d.domain import (
    AuditAction,
    AuditOutcome,
    Load,
    ResourceType,
    Role,
    RunState,
    Status,
    TargetKind,
)
from nexus3d.domain.clock import FixedClock
from nexus3d.history import retention
from nexus3d.history.models import LoadSampleRow, StatusChangeRow
from nexus3d.history.queries import Span, availability, merged, record_load, spans
from nexus3d.history.retention import Keep
from nexus3d.incidents.detection import evaluate
from nexus3d.inventory.models import ResourceRow, SourceRow
from nexus3d.main import create_app, prune_once
from nexus3d.tools.models import EvidenceRow, ToolCallRow
from tests.support import START, make_settings, sign_in
from tests.test_access import _as, _group, _member
from tests.test_incidents import _ids, _step, _step_with


def _changes(factory: SessionFactory, name: str) -> list[tuple[Status, bool]]:
    rid = uuid.UUID(_ids(factory)[name])
    with factory() as session:
        rows = session.scalars(
            select(StatusChangeRow)
            .where(StatusChangeRow.resource_id == rid)
            .order_by(StatusChangeRow.at)
        )
        return [(r.status, r.simulated) for r in rows]


# --- what is recorded ---


def test_every_status_change_is_recorded_and_simulated_ones_are_marked(
    session_factory: SessionFactory, clock: FixedClock
) -> None:
    _step(session_factory, clock, {})
    _step(session_factory, clock, {"db": Status.DOWN})
    _step(session_factory, clock, {"db": Status.DOWN})  # no change, no row
    _step(session_factory, clock, {})
    _step_with(session_factory, clock, {}, {"web": Status.DOWN})
    assert _changes(session_factory, "db") == [
        (Status.HEALTHY, False),
        (Status.DOWN, False),
        (Status.HEALTHY, False),
    ]
    assert _changes(session_factory, "web") == [(Status.HEALTHY, False), (Status.DOWN, True)]


def test_availability_counts_known_real_time() -> None:
    t0 = datetime(2026, 1, 1, tzinfo=UTC)
    hour = timedelta(hours=1)

    def span(start: int, end: int, status: Status, simulated: bool = False) -> Span:
        return Span(t0 + start * hour, t0 + end * hour, status, simulated)

    assert availability([]) is None
    assert availability([span(0, 3, Status.HEALTHY), span(3, 4, Status.DOWN)]) == 0.75
    # Degraded answers; unknown and simulated time is not counted.
    assert availability([span(0, 1, Status.DEGRADED), span(1, 2, Status.DOWN)]) == 0.5
    assert availability([span(0, 9, Status.UNKNOWN), span(9, 10, Status.HEALTHY)]) == 1.0
    assert availability([span(0, 9, Status.DOWN, True), span(9, 10, Status.HEALTHY)]) == 1.0


def test_spans_start_with_the_status_before_the_window(
    session_factory: SessionFactory, clock: FixedClock
) -> None:
    _step(session_factory, clock, {"db": Status.DOWN})
    start = clock.now()
    clock.set(clock.now() + timedelta(hours=2))
    _step(session_factory, clock, {})
    rid = uuid.UUID(_ids(session_factory)["db"])
    with session_factory() as session:
        found = spans(session, rid, start + timedelta(hours=1), clock.now())
    assert [(s.status, (s.end - s.start).total_seconds()) for s in found] == [
        (Status.DOWN, 3600.0),
        (Status.HEALTHY, 10.0),
    ]


def test_load_is_averaged_in_five_minute_steps(
    session_factory: SessionFactory, clock: FixedClock
) -> None:
    _step(session_factory, clock, {})
    rid = uuid.UUID(_ids(session_factory)["db"])
    recorded: dict[uuid.UUID, datetime] = {}
    start = datetime(2026, 1, 15, 12, 0, tzinfo=clock.now().tzinfo)
    with transaction(session_factory) as session:
        for minute, cpu in ((1, 1.0), (2, 3.0), (6, 0.5)):
            load = Load(at=start + timedelta(minutes=minute), cpu=cpu, cpus=4, memory=100)
            record_load(session, {rid: load}, recorded)
            record_load(session, {rid: load}, recorded)  # the same reading again: once
    with session_factory() as session:
        rows = list(session.scalars(select(LoadSampleRow).order_by(LoadSampleRow.bucket)))
    assert [(r.bucket.minute, r.cpu_sum / r.cpu_count, r.cpu_count) for r in rows] == [
        (0, 2.0, 2),
        (5, 0.5, 1),
    ]


# --- retention ---


def _old_things(factory: SessionFactory, clock: FixedClock, days: int) -> None:
    then = clock.now() - timedelta(days=days)
    run = uuid.uuid4()
    with transaction(factory) as session:
        session.add(
            DiagnosisRunRow(
                id=run,
                target_kind=TargetKind.RESOURCE,
                target_id=uuid.uuid4(),
                target_name="db",
                state=RunState.SUCCEEDED,
                requested_by="ana",
                created_at=then,
                started_at=then,
                finished_at=then,
            )
        )
        call = ToolCallRow(
            run_id=run, tool="read_logs", outcome="success", started_at=then, duration_ms=5
        )
        session.add(call)
        session.flush()
        session.add(
            EvidenceRow(
                run_id=run,
                tool_call_id=call.id,
                tool="read_logs",
                resource_id=uuid.uuid4(),
                source="demo",
                collected_at=then,
                content={},
                content_sha256="0" * 64,
            )
        )
        record(
            session,
            at=then,
            actor="ana",
            action=AuditAction.SIMULATION_CHANGED,
            outcome=AuditOutcome.SUCCESS,
            detail="old",
        )


def _count(factory: SessionFactory, model: type) -> int:
    with factory() as session:
        return int(session.scalar(select(func.count()).select_from(model)) or 0)


def test_retention_removes_what_is_older_than_kept(
    session_factory: SessionFactory, clock: FixedClock
) -> None:
    _old_things(session_factory, clock, days=400)
    _old_things(session_factory, clock, days=30)
    gone = prune_once(session_factory, clock, Keep())
    assert gone == {"investigations": 1, "evidence": 1, "tool calls": 1, "audit entries": 1}
    assert _count(session_factory, DiagnosisRunRow) == 1
    assert _count(session_factory, EvidenceRow) == 1
    with session_factory() as session:
        details = [a.detail for a in session.scalars(select(AuditEventRow))]
    assert "old" in details  # the 30 days old one
    assert any(
        d and d.startswith("removed by retention:") and "1 investigations" in d for d in details
    )
    # 0 keeps for ever; nothing to remove records nothing.
    assert prune_once(session_factory, clock, Keep(investigations_days=0, audit_days=0)) == {}


def test_status_history_keeps_the_status_before_its_window(
    session_factory: SessionFactory, clock: FixedClock
) -> None:
    start = clock.now()
    _step(session_factory, clock, {})
    _step(session_factory, clock, {"db": Status.DOWN})
    clock.set(start + timedelta(days=40))
    gone = prune_once(session_factory, clock, Keep())
    # db: healthy then down, both older: only the newest (down) stays.
    assert gone["status changes"] == 1
    assert _changes(session_factory, "db") == [(Status.DOWN, False)]


# --- over HTTP ---


@pytest.fixture
def demo(database_url: str, clock: FixedClock) -> Iterator[TestClient]:
    with TestClient(create_app(make_settings(database_url), clock)) as c:
        sign_in(c)
        yield c


def _id(client: TestClient, name: str) -> str:
    found: str = next(
        r["id"] for r in client.get("/api/v1/topology").json()["resources"] if r["name"] == name
    )
    return found


def test_the_console_serves_a_resources_history(demo: TestClient, clock: FixedClock) -> None:
    postgres, redis = _id(demo, "postgres"), _id(demo, "redis")
    clock.set(clock.now() + timedelta(hours=3))
    assert demo.put("/api/v1/simulation/faults/database-outage").status_code == 200
    clock.set(clock.now() + timedelta(hours=1))
    history = demo.get(f"/api/v1/resources/{postgres}/history").json()
    # The demo's fault is simulated: it does not count against availability.
    assert history["availability"]["day"] == 1.0
    assert [s["status"] for s in history["day"]] == ["healthy", "down"]
    assert history["day"][-1]["simulated"] is True
    # The demo reports load: it is kept in five-minute steps.
    assert history["load"] and history["load"][0]["cpus"] == 8
    assert demo.get(f"/api/v1/resources/{uuid.uuid4()}/history").status_code == 404
    home = _group(demo, "home", ["homeserver"])
    _member(demo, "vera", "viewer", [home])
    _as(demo, "vera")
    assert demo.get(f"/api/v1/resources/{postgres}/history").status_code == 200
    assert demo.get(f"/api/v1/resources/{redis}/history").status_code == 404  # app-vps


# --- after review ---


def test_a_resource_without_history_gets_one_without_a_change(
    session_factory: SessionFactory, clock: FixedClock
) -> None:
    """Review of ADR 0030: databases from before the history never got any for
    resources whose status did not change."""
    _step(session_factory, clock, {})
    with transaction(session_factory) as session:
        session.execute(delete(StatusChangeRow))  # as before the history existed
    _step(session_factory, clock, {})
    assert _changes(session_factory, "db") == [(Status.HEALTHY, False)]


def test_real_downtime_during_a_rehearsal_counts(
    session_factory: SessionFactory, clock: FixedClock
) -> None:
    """Review of ADR 0030: a rehearsal holding db down, then db really down, then the
    rehearsal ends: the real outage counted as simulated."""
    _step_with(session_factory, clock, {}, {})
    _step_with(session_factory, clock, {}, {"db": Status.DOWN})
    _step_with(session_factory, clock, {"db": Status.DOWN}, {"db": Status.DOWN})
    _step_with(session_factory, clock, {"db": Status.DOWN}, {})
    assert _changes(session_factory, "db") == [
        (Status.HEALTHY, False),
        (Status.DOWN, True),
        (Status.DOWN, False),
    ]


def test_a_removed_resource_is_unknown_until_it_comes_back(
    session_factory: SessionFactory, clock: FixedClock
) -> None:
    _step(session_factory, clock, {})
    rid = uuid.UUID(_ids(session_factory)["db"])
    with transaction(session_factory) as session:
        row = session.get(ResourceRow, rid)
        assert row is not None
        row.removed_at = clock.now()
        evaluate(session, clock.now())
    assert _changes(session_factory, "db")[-1] == (Status.UNKNOWN, False)
    _step(session_factory, clock, {})  # back
    assert _changes(session_factory, "db")[-1] == (Status.HEALTHY, False)


def test_a_flapping_day_is_merged_to_a_drawable_strip() -> None:
    t0 = datetime(2026, 1, 1, tzinfo=UTC)
    flapping = [
        Span(
            t0 + timedelta(minutes=i),
            t0 + timedelta(minutes=i + 1),
            Status.DOWN if i % 2 else Status.HEALTHY,
            False,
        )
        for i in range(1000)
    ]
    out = merged(flapping, 200)
    assert len(out) <= 200
    assert out[0].start == t0 and out[-1].end == t0 + timedelta(minutes=1000)
    assert all(a.end == b.start for a, b in pairwise(out))
    # Neighbours of one status become one part.
    same = [
        Span(t0, t0 + timedelta(hours=1), Status.HEALTHY, False),
        Span(t0 + timedelta(hours=1), t0 + timedelta(hours=2), Status.HEALTHY, False),
    ]
    assert len(merged(same, 200)) == 1


def test_retention_keeps_runs_with_their_evidence_and_works_in_batches(
    session_factory: SessionFactory, clock: FixedClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(retention, "BATCH", 1)
    old = clock.now() - timedelta(days=200)
    kept_run = uuid.uuid4()
    with transaction(session_factory) as session:
        # A run still going (never finished), with old evidence: both stay.
        session.add(
            DiagnosisRunRow(id=kept_run, target_kind=TargetKind.RESOURCE, target_id=uuid.uuid4(),
                            target_name="db", state=RunState.RUNNING, requested_by="ana",
                            created_at=old, started_at=old)
        )  # fmt: skip
        for run in (kept_run, uuid.uuid4(), uuid.uuid4()):  # the run's, then two chat answers'
            session.add(
                EvidenceRow(run_id=run, tool_call_id=uuid.uuid4(), tool="read_logs",
                            resource_id=uuid.uuid4(), source="demo", collected_at=old,
                            content={}, content_sha256="0" * 64)
            )  # fmt: skip
    gone = prune_once(session_factory, clock, Keep())
    assert gone == {"evidence": 2}
    assert (
        _count(session_factory, EvidenceRow) == 1 and _count(session_factory, DiagnosisRunRow) == 1
    )


def test_old_load_steps_go(session_factory: SessionFactory, clock: FixedClock) -> None:
    _step(session_factory, clock, {})
    rid = uuid.UUID(_ids(session_factory)["db"])
    with transaction(session_factory) as session:
        for days in (1, 8):
            record_load(
                session,
                {rid: Load(at=clock.now() - timedelta(days=days), cpu=float("nan"), memory=5)},
                {},
            )
    assert prune_once(session_factory, clock, Keep()) == {"load steps": 1}
    with session_factory() as session:
        [row] = list(session.scalars(select(LoadSampleRow)))
        assert row.cpu_count == 0 and row.memory_count == 1  # NaN is no reading


def _resource(
    session: Session, source: SourceRow, name: str, removed_at: datetime | None
) -> ResourceRow:
    row = ResourceRow(source_id=source.id, external_id=name, type=ResourceType.VM, name=name,
                      first_seen_at=removed_at or START, last_seen_at=removed_at or START,
                      removed_at=removed_at)  # fmt: skip
    session.add(row)
    session.flush()
    return row


def test_resources_removed_30_days_ago_go_with_their_history(
    session_factory: SessionFactory, clock: FixedClock
) -> None:
    now = clock.now()
    with transaction(session_factory) as session:
        source = SourceRow(name="lab", kind="demo", created_at=now)
        session.add(source)
        session.flush()
        old = _resource(session, source, "old", now - timedelta(days=31))
        recent = _resource(session, source, "recent", now - timedelta(days=29))
        present = _resource(session, source, "present", None)
        present.merged_into = old.id
        for row in (old, recent):
            session.add(StatusChangeRow(resource_id=row.id, at=now - timedelta(days=31),
                                        status=Status.UNKNOWN, simulated=False))  # fmt: skip
        old_id, present_id = old.id, present.id
    gone = prune_once(session_factory, clock, Keep())
    assert gone == {"removed resources": 1}
    with session_factory() as session:
        assert {r.name for r in session.scalars(select(ResourceRow))} == {"recent", "present"}
        assert (
            session.scalar(select(func.count()).where(StatusChangeRow.resource_id == old_id)) == 0
        )
        assert session.get(ResourceRow, present_id).merged_into is None  # type: ignore[union-attr]


def test_a_firing_alert_keeps_its_first_message_and_the_newest_repeats(
    session_factory: SessionFactory, clock: FixedClock
) -> None:
    now = clock.now()
    with transaction(session_factory) as session:
        rule = RuleRow(name="r", trigger=Trigger.INCIDENT, created_at=now, updated_at=now)
        channel = ChannelRow(name="c", kind=ChannelKind.NTFY, created_at=now, updated_at=now)
        session.add_all([rule, channel])
        session.flush()
        alert = AlertRow(rule_id=rule.id, key="incident:1", state=AlertState.FIRING, title="t",
                         severity=Status.DOWN, started_at=now, fired_at=now)  # fmt: skip
        session.add(alert)
        session.flush()

        def message(kind: MessageKind, minutes: int, state: DeliveryState) -> None:
            at = now + timedelta(minutes=minutes)
            session.add(DeliveryRow(alert_id=alert.id, channel_id=channel.id, kind=kind,
                                    state=state, created_at=at, next_attempt_at=at))  # fmt: skip

        message(MessageKind.FIRING, 0, DeliveryState.SENT)
        for minute in range(1, 61):
            message(MessageKind.REPEAT, minute, DeliveryState.SENT)
        message(MessageKind.REPEAT, 61, DeliveryState.QUEUED)
    assert prune_once(session_factory, clock, Keep()) == {"repeat messages": 10}
    with session_factory() as session:
        kept = list(session.scalars(select(DeliveryRow).order_by(DeliveryRow.created_at)))
    assert kept[0].kind is MessageKind.FIRING
    assert [d.created_at for d in kept[1:]] == [now + timedelta(minutes=m) for m in range(11, 62)]


def test_invitations_used_or_expired_30_days_ago_go(
    session_factory: SessionFactory, clock: FixedClock
) -> None:
    now = clock.now()

    def invitation(note: str, expires: int, used: int | None) -> InvitationRow:
        return InvitationRow(
            token_hash=note.ljust(64, "0"), role=Role.VIEWER, note=note, created_by="ana",
            created_at=now - timedelta(days=60), expires_at=now + timedelta(days=expires),
            used_at=None if used is None else now + timedelta(days=used),
        )  # fmt: skip

    with transaction(session_factory) as session:
        session.add_all([
            invitation("used-long-ago", expires=-20, used=-31),
            invitation("expired-long-ago", expires=-31, used=None),
            invitation("used-lately", expires=-40, used=-29),
            invitation("expired-lately", expires=-29, used=None),
            invitation("open", expires=5, used=None),
        ])  # fmt: skip
    assert prune_once(session_factory, clock, Keep()) == {"invitations": 2}
    with session_factory() as session:
        notes = {i.note for i in session.scalars(select(InvitationRow))}
    assert notes == {"used-lately", "expired-lately", "open"}
