"""Bounded work per request (hardening pass, task 5): list endpoints run a fixed number
of queries however many rows they show (no query per row)."""

from collections.abc import Iterator
from datetime import timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import event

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
from nexus3d.domain import Status
from nexus3d.domain.clock import FixedClock
from nexus3d.main import create_app
from tests.support import make_settings, sign_in


@pytest.fixture
def client(database_url: str, clock: FixedClock) -> Iterator[TestClient]:
    with TestClient(create_app(make_settings(database_url), clock)) as c:
        sign_in(c)
        yield c


def _alerts(client: TestClient, clock: FixedClock, count: int, repeats: int) -> None:
    app = client.app
    assert isinstance(app, FastAPI)
    now = clock.now()
    with app.state.context.session_factory() as session, session.begin():
        channel = ChannelRow(name="chat", kind=ChannelKind.SLACK, created_at=now, updated_at=now)
        rule = RuleRow(name="all", trigger=Trigger.INCIDENT, created_at=now, updated_at=now)
        session.add_all([channel, rule])
        session.flush()
        for i in range(count):
            at = now - timedelta(hours=i)
            alert = AlertRow(
                rule_id=rule.id, key=f"source:s{i}", state=AlertState.RESOLVED, title=f"t{i}",
                severity=Status.DOWN, zones=None, started_at=at, resolved_at=at,
            )  # fmt: skip
            session.add(alert)
            session.flush()
            for n in range(repeats):
                session.add(
                    DeliveryRow(
                        alert_id=alert.id, channel_id=channel.id,
                        kind=MessageKind.FIRING if n == 0 else MessageKind.REPEAT,
                        state=DeliveryState.SENT, attempts=1,
                        created_at=at + timedelta(minutes=n), next_attempt_at=at,
                    )
                )  # fmt: skip


def _selects(client: TestClient, path: str) -> tuple[int, list[dict[str, object]]]:
    app = client.app
    assert isinstance(app, FastAPI)
    engine = app.state.context.session_factory.kw["bind"]
    seen: list[str] = []

    def count(*args: object) -> None:
        statement = str(args[2])
        if statement.lstrip().upper().startswith("SELECT"):
            seen.append(statement)

    event.listen(engine, "before_cursor_execute", count)
    try:
        response = client.get(path)
    finally:
        event.remove(engine, "before_cursor_execute", count)
    assert response.status_code == 200, response.text
    body: list[dict[str, object]] = response.json()
    return len(seen), body


def test_the_alert_list_does_not_query_per_alert(client: TestClient, clock: FixedClock) -> None:
    _alerts(client, clock, count=3, repeats=2)
    few, _ = _selects(client, "/api/v1/alerts?state=resolved&limit=200")
    more = 120
    app = client.app
    assert isinstance(app, FastAPI)
    with app.state.context.session_factory() as session, session.begin():
        session.query(AlertRow).delete()
        session.query(ChannelRow).delete()
        session.query(RuleRow).delete()
    _alerts(client, clock, count=more, repeats=70)
    many, body = _selects(client, "/api/v1/alerts?state=resolved&limit=200")
    assert many == few  # one query for the deliveries of all alerts, not one each
    assert len(body) == more
    shown = body[0]["deliveries"]
    assert isinstance(shown, list) and len(shown) == 50  # the first 50 of 70
    assert [d["kind"] for d in shown[:2]] == ["firing", "repeat"]
