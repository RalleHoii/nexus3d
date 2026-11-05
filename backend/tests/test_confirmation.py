"""A failed check is down only when confirmed (homelab feedback, ADR 0029 addendum): a
second try a few seconds later, and failed rounds in a row. Until then it is degraded
and unconfirmed: shown, with its last checks, but no incident, alert or history."""

import asyncio
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient

from nexus3d.connectors.base import InventorySnapshot, ResourceRecord, StatusObservation
from nexus3d.connectors.probe import (
    SHORT_RETRY_SECONDS,
    Confirmations,
    ProbeConnector,
    ProbeEndpoint,
)
from nexus3d.db import SessionFactory, transaction
from nexus3d.domain import ResourceType, Status
from nexus3d.domain.clock import FixedClock, SystemClock
from nexus3d.incidents import queries as incidents
from nexus3d.incidents.detection import evaluate
from nexus3d.incidents.models import EventRow
from nexus3d.inventory.queries import list_resources
from nexus3d.inventory.sync import apply_sync, ensure_source
from nexus3d.main import create_app
from tests.support import make_settings, sign_in

NOW = datetime(2026, 11, 1, 15, 46, tzinfo=UTC)


def _rounds(*answers: Status, confirm_after: int = 2) -> list[tuple[Status, str, bool]]:
    """Each round asks ``attempt`` until it is answered; the answers are used in turn."""
    left = list(answers)
    confirmations = Confirmations(confirm_after, retry_seconds=0)

    async def attempt(_limit: float | None = None) -> tuple[Status, str]:
        return left.pop(0), "connection refused"

    async def run() -> list[tuple[Status, str, bool]]:
        out = []
        while left:
            out.append(await confirmations.check("site:shop", "http", attempt, lambda: NOW))
        return out

    return asyncio.run(run())


def test_a_failure_is_confirmed_only_in_a_row_and_by_a_second_try() -> None:
    # Round 1 fails: degraded, not confirmed yet (no second try: it would not confirm).
    # Round 2 fails, and its second try too: down.
    [first, second] = _rounds(Status.DOWN, Status.DOWN, Status.DOWN)
    assert first == (
        Status.DEGRADED,
        "not confirmed yet, 1 of 2 checks failed: connection refused",
        True,
    )
    assert second == (Status.DOWN, "connection refused", False)


def test_a_second_try_that_works_is_no_failure_and_starts_the_count_again() -> None:
    rounds = _rounds(Status.DOWN, Status.DOWN, Status.HEALTHY, Status.DOWN, Status.HEALTHY)
    assert rounds[0][2] is True  # unconfirmed
    assert rounds[1] == (Status.HEALTHY, "connection refused (on the second try)", False)
    assert rounds[2][2] is True  # a new failure: unconfirmed again, not confirmed
    assert rounds[3] == (Status.HEALTHY, "connection refused", False)  # no second try needed


def test_a_first_failure_does_not_wait_for_a_second_try() -> None:
    """An address that does not answer took its time limit twice plus the pause per
    round, so a new check showed up late (CI of 2026-11-04)."""
    confirmations = Confirmations(2, retry_seconds=30)
    tries = 0

    async def attempt(_limit: float | None = None) -> tuple[Status, str]:
        nonlocal tries
        tries += 1
        return Status.DOWN, "no answer"

    async def run() -> tuple[Status, str, bool]:
        async with asyncio.timeout(5):  # far less than the 30 s pause
            return await confirmations.check("site:shop", "http", attempt, lambda: NOW)

    status, _detail, unconfirmed = asyncio.run(run())
    assert (status, unconfirmed, tries) == (Status.DEGRADED, True, 1)


def test_confirm_after_one_is_down_at_once_and_the_last_checks_are_kept() -> None:
    confirmations = Confirmations(1, retry_seconds=-1)  # no second try either

    async def attempt(_limit: float | None = None) -> tuple[Status, str]:
        return Status.DOWN, "HTTP 503 in 12 ms"

    async def run() -> tuple[Status, str, bool]:
        return await confirmations.check("site:shop", "http", attempt, lambda: NOW)

    assert asyncio.run(run())[0] is Status.DOWN
    [record] = confirmations.recent("site:shop")
    assert (record.at, record.status, record.detail, record.retried) == (
        NOW,
        Status.DOWN,
        "HTTP 503 in 12 ms",
        False,
    )
    assert record.milliseconds >= 0


def test_a_closed_port_is_unconfirmed_first_then_down() -> None:
    connector = ProbeConnector(
        [ProbeEndpoint("closed", "http://127.0.0.1:9/")], SystemClock(), retry_seconds=0
    )

    async def two_rounds() -> list[StatusObservation]:
        try:
            first = await connector.get_status()
            second = await connector.get_status()
        finally:
            await connector.close()
        return [*first, *second]

    first, second = asyncio.run(two_rounds())
    assert (first.status, first.unconfirmed) == (Status.DEGRADED, True)
    assert (second.status, second.unconfirmed) == (Status.DOWN, False)
    # Newest first: the confirming round tried twice, the first one once.
    assert [c.retried for c in connector.recent_checks("site:closed")] == [True, False]


SNAPSHOT = InventorySnapshot(
    resources=[ResourceRecord("site:shop", ResourceType.WEBSITE, "shop")], relations=[]
)


def _step(
    factory: SessionFactory, clock: FixedClock, observation: dict[str, Any]
) -> list[EventRow]:
    with transaction(factory) as session:
        source = ensure_source(session, "websites", "probe", clock.now())
        obs = StatusObservation(
            "site:shop", "http", observed_at=clock.now(), ttl_seconds=120, **observation
        )
        apply_sync(session, source, SNAPSHOT, [obs], clock.now())
        events = evaluate(session, clock.now())
        session.expunge_all()
    clock.set(clock.now() + timedelta(seconds=30))
    return events


def test_an_unconfirmed_failure_opens_no_incident_and_is_no_status_change(
    session_factory: SessionFactory, clock: FixedClock
) -> None:
    _step(session_factory, clock, {"status": Status.HEALTHY})
    events = _step(session_factory, clock, {"status": Status.DEGRADED, "unconfirmed": True})
    assert events == []
    with session_factory() as session:
        assert incidents.list_incidents(session) == []
        [shop] = list_resources(session, clock.now()).items
    assert (shop.status, shop.unconfirmed) == (Status.DEGRADED, True)  # shown as it is
    # Confirmed: now it is an incident.
    events = _step(session_factory, clock, {"status": Status.DOWN})
    assert events
    with session_factory() as session:
        [incident] = incidents.list_incidents(session)
        [shop] = list_resources(session, clock.now()).items
    assert incident.severity is Status.DOWN and shop.unconfirmed is False


@pytest.fixture
def client(
    database_url: str, clock: FixedClock, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    monkeypatch.setattr("nexus3d.connectors.probe.RETRY_SECONDS", 0.0)
    with TestClient(create_app(make_settings(database_url, demo=False), clock)) as c:
        sign_in(c)
        yield c


def test_the_details_list_the_last_checks(client: TestClient) -> None:
    router = {
        "name": "router",
        "type": "device",
        "check": {"kind": "tcp", "host": "127.0.0.1", "port": 9},
    }
    source = {"kind": "manual", "name": "homelab", "zone": "home", "resources": [router]}
    assert client.put("/api/v1/settings/sources", json={"sources": [source]}).status_code == 200
    for _ in range(100):
        resources = client.get("/api/v1/topology").json()["resources"]
        found = [r for r in resources if r["name"] == "router" and r["status"] != "unknown"]
        if found:
            break
        asyncio.run(asyncio.sleep(0.05))
    [resource] = found
    assert (resource["status"], resource["unconfirmed"]) == ("degraded", True)
    checks = client.get(f"/api/v1/resources/{resource['id']}/checks").json()
    assert (
        checks and checks[0]["status"] == "down" and checks[0]["retried"] is False
    )  # a first failure: no second try yet
    assert checks[0]["signal"] == "tcp" and checks[0]["milliseconds"] >= 0
    assert (
        client.get("/api/v1/resources/00000000-0000-0000-0000-000000000000/checks").status_code
        == 404
    )


def test_a_time_out_gets_a_short_second_try_from_the_rounds_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Finding 2 of 2026-11-05: a time-out was down without a second try, and time-outs
    cause most false alarms. Now it gets one at once with a short limit, paid from the
    round's budget; a quick failure (refused) gets the full one after the pause."""
    monkeypatch.setattr("nexus3d.connectors.probe.QUICK_FAILURE", 0.05)
    confirmations = Confirmations(1, retry_seconds=0)
    limits: list[float | None] = []

    async def slow(limit: float | None = None) -> tuple[Status, str]:
        limits.append(limit)
        if limit is None:
            await asyncio.sleep(0.1)  # waited out its limit
            return Status.DOWN, "no complete answer within 10 s"
        return Status.HEALTHY, "HTTP 200 in 900 ms"

    async def run() -> tuple[Status, str, bool]:
        confirmations.start_round()
        return await confirmations.check("site:shop", "http", slow, lambda: NOW)

    status, detail, unconfirmed = asyncio.run(run())
    assert (status, unconfirmed) == (Status.HEALTHY, False)
    assert detail == "HTTP 200 in 900 ms (on the second try)"
    assert limits == [None, SHORT_RETRY_SECONDS]
    assert [r.retried for r in confirmations.recent("site:shop")] == [True]


def test_without_budget_left_one_more_failed_round_confirms(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Many dead targets cannot stretch a round: past the budget no second try, and the
    failure stays unconfirmed (no alert) until one more round fails."""
    monkeypatch.setattr("nexus3d.connectors.probe.QUICK_FAILURE", 0.05)
    monkeypatch.setattr("nexus3d.connectors.probe.RETRY_BUDGET_SECONDS", 0.0)
    confirmations = Confirmations(1, retry_seconds=0)
    tries = 0

    async def dead(_limit: float | None = None) -> tuple[Status, str]:
        nonlocal tries
        tries += 1
        await asyncio.sleep(0.1)
        return Status.DOWN, "no complete answer within 10 s"

    async def round_() -> tuple[Status, str, bool]:
        confirmations.start_round()
        return await confirmations.check("site:shop", "http", dead, lambda: NOW)

    first = asyncio.run(round_())
    assert (first[0], first[2]) == (Status.DEGRADED, True)
    assert "no time for a second try this round" in first[1]
    second = asyncio.run(round_())
    assert (second[0], second[2]) == (Status.DOWN, False)
    assert tries == 2  # one attempt per round, no second tries
