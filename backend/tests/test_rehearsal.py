"""What if, rehearsals and scenarios on the own inventory (ADR 0028)."""

import asyncio
import time
import uuid
from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import select

from nexus3d.config import ScenarioConfig
from nexus3d.db import SessionFactory, transaction
from nexus3d.domain import SIMULATION_SIGNAL, EventKind, ResourceType, Status
from nexus3d.domain.clock import FixedClock
from nexus3d.incidents.broadcast import Broadcaster
from nexus3d.incidents.detection import DependencyGraph
from nexus3d.inventory.models import ResourceRow, SourceRow, StatusSampleRow
from nexus3d.main import create_app
from nexus3d.rehearsal.impact import affected
from nexus3d.rehearsal.overlay import Overlay, Simulated
from nexus3d.rehearsal.player import BusyError, Player, Step
from nexus3d.sources import Runtime
from tests.support import make_settings, sign_in
from tests.test_access import _as, _as_admin, _group, _member

# --- what if ---


def ids(n: int) -> list[uuid.UUID]:
    return [uuid.UUID(int=i + 1) for i in range(n)]


def test_what_if_follows_the_dependents_with_their_way() -> None:
    a, b, c, d, e = ids(5)
    # b and c depend on a; d on c; e on d (a chain), and a loop back to a.
    graph = DependencyGraph(
        depends_on={},
        dependents={a: frozenset({b, c}), c: frozenset({d}), d: frozenset({e, a})},
    )
    found, cut = affected(graph, a)
    assert [(f.resource_id, f.distance, f.via) for f in found] == [
        (b, 1, None),
        (c, 1, None),
        (d, 2, c),
        (e, 3, d),
    ]
    assert not cut
    # Outside the area: walked through, not listed.
    found, _ = affected(graph, a, visible={b, e})
    assert [f.resource_id for f in found] == [b, e]
    found, cut = affected(graph, a, limit=2)
    assert len(found) == 2 and cut


# --- the overlay ---


def _resource(factory: SessionFactory, clock: FixedClock, name: str = "router") -> uuid.UUID:
    with transaction(factory) as session:
        source = SourceRow(name="lab", kind="manual", created_at=clock.now())
        session.add(source)
        session.flush()
        row = ResourceRow(
            source_id=source.id,
            external_id=name,
            type=ResourceType.DEVICE,
            name=name,
            attributes={},
            tags=[],
            first_seen_at=clock.now(),
            last_seen_at=clock.now(),
        )
        session.add(row)
        session.flush()
        return row.id


def _signal(factory: SessionFactory, rid: uuid.UUID) -> StatusSampleRow | None:
    with factory() as session:
        return session.get(StatusSampleRow, (rid, SIMULATION_SIGNAL))


def test_the_overlay_writes_a_simulated_signal_and_removes_it(
    session_factory: SessionFactory, clock: FixedClock
) -> None:
    rid = _resource(session_factory, clock)
    overlay = Overlay()
    overlay.set(rid, Simulated(Status.DOWN, "rehearsal", clock.now() + timedelta(minutes=5)))
    with transaction(session_factory) as session:
        overlay.apply(session, clock.now())
    row = _signal(session_factory, rid)
    assert row is not None and row.status is Status.DOWN and row.simulated
    # Expired: gone with the next evaluation.
    clock.set(clock.now() + timedelta(minutes=6))
    with transaction(session_factory) as session:
        overlay.apply(session, clock.now())
    assert _signal(session_factory, rid) is None
    with pytest.raises(ValueError):
        overlay.set(rid, Simulated(Status.HEALTHY, "", clock.now()))


def test_nothing_simulated_is_left_after_a_restart(
    session_factory: SessionFactory, clock: FixedClock
) -> None:
    rid = _resource(session_factory, clock)
    before = Overlay()
    before.set(rid, Simulated(Status.DOWN, "x", clock.now() + timedelta(hours=1)))
    with transaction(session_factory) as session:
        before.apply(session, clock.now())
    with transaction(session_factory) as session:
        Overlay().apply(session, clock.now())  # a fresh console
    assert _signal(session_factory, rid) is None


# --- the player ---


class Recorder:
    def __init__(self, overlay: Overlay, clock: FixedClock) -> None:
        self.overlay = overlay
        self.clock = clock
        self.seen: list[tuple[EventKind | None, dict[uuid.UUID, Status]]] = []

    async def evaluate(self, kind: EventKind | None, detail: str) -> bool:
        now = {r: s.status for r, s in self.overlay.entries(self.clock.now()).items()}
        self.seen.append((kind, now))
        return True

    async def sleep(self, seconds: float) -> None:
        self.clock.set(self.clock.now() + timedelta(seconds=seconds))
        await asyncio.sleep(0)


def test_a_scenario_plays_its_steps_then_clears_everything(clock: FixedClock) -> None:
    router, nas = ids(2)
    overlay = Overlay()
    rec = Recorder(overlay, clock)
    player = Player(overlay, rec.evaluate, clock, sleep=rec.sleep)
    steps = [
        Step(0, router, Status.DOWN, "power"),
        Step(30, nas, Status.DEGRADED, "slow disks"),
        Step(120, router, Status.HEALTHY, ""),
    ]

    async def run() -> None:
        running = await player.start(name="s", title="S", actor="ana", steps=steps, duration=300)
        with pytest.raises(BusyError):
            await player.start(name="t", title="T", actor="bo", steps=steps, duration=60)
        assert running.task is not None
        await running.task

    asyncio.run(run())
    kinds = [k for k, _ in rec.seen]
    assert kinds[0] is EventKind.SIMULATION_STARTED and kinds[-1] is EventKind.SIMULATION_STOPPED
    # What happens at once is in place with the start.
    assert rec.seen[0][1] == {router: Status.DOWN}
    states = [s for k, s in rec.seen if k is None]
    assert states == [
        {router: Status.DOWN, nas: Status.DEGRADED},
        {nas: Status.DEGRADED},
    ]
    assert rec.seen[-1][1] == {} and player.running is None


def test_stop_clears_at_once(clock: FixedClock) -> None:
    router = ids(1)[0]
    overlay = Overlay()
    rec = Recorder(overlay, clock)

    async def slow(seconds: float) -> None:
        await asyncio.sleep(3600)

    player = Player(overlay, rec.evaluate, clock, sleep=slow)

    async def run() -> None:
        await player.start(
            name="s", title="S", actor="ana", steps=[Step(0, router, Status.DOWN, "")], duration=600
        )
        await asyncio.sleep(0.01)
        assert overlay.entries(clock.now())
        assert await player.stop("stopped by ana")
        assert not await player.stop("again")

    asyncio.run(run())
    assert overlay.entries(clock.now()) == {} and player.running is None


def test_a_stop_while_starting_leaves_nothing_playing(clock: FixedClock) -> None:
    """Review of 2e: a Stop during the start's evaluation used to leave a task behind
    that played on for up to an hour, and a failing start blocked every next one."""
    router = ids(1)[0]
    overlay = Overlay()
    gate = asyncio.Event()

    async def evaluate(kind: EventKind | None, detail: str) -> bool:
        if kind is EventKind.SIMULATION_STARTED:
            await gate.wait()
        return True

    player = Player(overlay, evaluate, clock)
    steps = [Step(0, router, Status.DOWN, ""), Step(60, router, Status.DEGRADED, "")]

    async def run() -> None:
        starting = asyncio.create_task(
            player.start(name="s", title="S", actor="ana", steps=steps, duration=600)
        )
        await asyncio.sleep(0)
        assert await player.stop("stopped by bo")
        gate.set()
        running = await starting
        assert running.task is None and player.running is None
        assert overlay.entries(clock.now()) == {}

    asyncio.run(run())


def test_a_failing_start_does_not_block_the_next(clock: FixedClock) -> None:
    router = ids(1)[0]
    overlay = Overlay()
    calls = 0

    async def evaluate(kind: EventKind | None, detail: str) -> bool:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("database gone")
        return True

    player = Player(overlay, evaluate, clock)
    steps = [Step(0, router, Status.DOWN, "")]

    async def run() -> None:
        with pytest.raises(RuntimeError):
            await player.start(name="s", title="S", actor="ana", steps=steps, duration=60)
        assert player.running is None and overlay.entries(clock.now()) == {}
        await player.start(name="s", title="S", actor="ana", steps=steps, duration=60)
        await player.close()

    asyncio.run(run())


def test_a_natural_end_is_told(clock: FixedClock) -> None:
    overlay = Overlay()
    rec = Recorder(overlay, clock)
    ended: list[str] = []

    async def told(running: Any) -> None:
        ended.append(running.title)

    player = Player(overlay, rec.evaluate, clock, sleep=rec.sleep, ended=told)

    async def run() -> None:
        running = await player.start(
            name="s",
            title="S",
            actor="ana",
            steps=[Step(0, ids(1)[0], Status.DOWN, "")],
            duration=60,
        )
        assert running.task is not None
        await running.task
        # A Stop is audited by the endpoint, not told here.
        again = await player.start(
            name="t",
            title="T",
            actor="ana",
            steps=[Step(0, ids(1)[0], Status.DOWN, "")],
            duration=60,
        )
        assert again.task is not None
        await player.stop("stopped by ana")

    asyncio.run(run())
    assert ended == ["S"]


def test_a_cancelled_reevaluation_still_holds_the_lock(
    session_factory: SessionFactory, clock: FixedClock
) -> None:
    """Review of 2e: Stop cancelled the player during an evaluation, the lock was let
    go while its thread still ran, and a second evaluation ran at the same time."""
    runtime = Runtime([], session_factory, clock, Broadcaster())
    busy = 0
    most = 0

    def slow(note: Any, round_: Any = None) -> list[uuid.UUID]:
        nonlocal busy, most
        busy += 1
        most = max(most, busy)
        time.sleep(0.2)
        busy -= 1
        return []

    runtime._evaluate = slow  # type: ignore[method-assign]

    async def run() -> None:
        first = asyncio.create_task(runtime.reevaluate())
        await asyncio.sleep(0.05)
        first.cancel()
        await runtime.reevaluate(EventKind.SIMULATION_STOPPED, "stopped")

    asyncio.run(run())
    assert most == 1


def test_scenarios_are_checked() -> None:
    step = {"at": 0, "resource": "demo/redis", "status": "down"}
    ok = ScenarioConfig.model_validate(
        {"name": "router-down", "title": "Router down", "steps": [step]}
    )
    assert ok.duration == 600
    for bad in (
        {"name": "x", "title": "X", "steps": []},
        {"name": "x", "title": "X", "duration": 60, "steps": [{**step, "at": 61}]},
        {"name": "x", "title": "X", "steps": [{**step, "resource": "redis"}]},
        {"name": "x", "title": "X", "steps": [{**step, "status": "healthy-ish"}]},
        {"name": "X Y", "title": "X", "steps": [step]},
        {"name": "x", "title": "X", "duration": 7200, "steps": [step]},
    ):
        with pytest.raises(ValidationError):
            ScenarioConfig.model_validate(bad)


# --- over HTTP, on the demo ---


@pytest.fixture
def client(database_url: str, clock: FixedClock) -> Iterator[TestClient]:
    with TestClient(create_app(make_settings(database_url), clock)) as c:
        sign_in(c)
        yield c


def _id(client: TestClient, name: str) -> str:
    topology = client.get("/api/v1/topology").json()
    found: str = next(r["id"] for r in topology["resources"] if r["name"] == name)
    return found


def _status(client: TestClient, name: str) -> dict[str, Any]:
    topology = client.get("/api/v1/topology").json()
    found: dict[str, Any] = next(r for r in topology["resources"] if r["name"] == name)
    return found


def test_what_if_names_what_depends_on_it(client: TestClient) -> None:
    view = client.post(f"/api/v1/whatif/{_id(client, 'postgres')}").json()
    names = {a["name"]: a for a in view["affected"]}
    assert {"shop-api", "nextcloud", "backup"} <= set(names)
    assert names["shop-api"]["distance"] == 1
    assert any(a["distance"] > 1 and a["via"] for a in view["affected"])
    # Nothing was changed.
    assert _status(client, "postgres")["status"] == "healthy"
    assert client.post(f"/api/v1/whatif/{uuid.uuid4()}").status_code == 404


def test_a_rehearsed_failure_is_simulated_everywhere_and_stops(client: TestClient) -> None:
    redis = _id(client, "redis")
    started = client.post(f"/api/v1/rehearsal/resource/{redis}", json={"minutes": 5})
    assert started.status_code == 201, started.text
    assert started.json()["running"] and started.json()["title"] == "redis down"
    shown = _status(client, "redis")
    assert shown["status"] == "down" and shown["simulated"]
    incidents = client.get("/api/v1/incidents").json()
    assert any(i["simulated"] for i in incidents)
    again = client.post(f"/api/v1/rehearsal/resource/{redis}", json={"minutes": 5})
    assert again.status_code == 409
    stopped = client.post("/api/v1/rehearsal/stop").json()
    assert not stopped["running"]
    assert _status(client, "redis")["status"] == "healthy"
    details = [e["detail"] for e in client.get("/api/v1/audit").json()["items"]]
    assert "rehearsal of redis down for 5 min" in details and "rehearsal stopped" in details


def test_a_rehearsal_never_hides_a_real_failure(client: TestClient) -> None:
    """A simulated status is one more signal: it can make things look worse, never
    better (threat model T29)."""
    assert client.put("/api/v1/simulation/faults/database-outage").status_code == 200
    assert _status(client, "postgres")["status"] == "down"
    postgres = _id(client, "postgres")
    started = client.post(
        f"/api/v1/rehearsal/resource/{postgres}", json={"minutes": 5, "status": "degraded"}
    )
    assert started.status_code == 201, started.text
    assert _status(client, "postgres")["status"] == "down"
    client.post("/api/v1/rehearsal/stop")
    assert _status(client, "postgres")["status"] == "down"
    client.delete("/api/v1/simulation/faults")


def test_scenarios_are_settings_started_by_name(client: TestClient) -> None:
    scenario = {
        "name": "db-trouble",
        "title": "Database trouble",
        "duration": 120,
        "steps": [
            {"at": 0, "resource": "demo/postgres", "status": "degraded", "detail": "slow disks"},
            {"at": 60, "resource": "demo/postgres", "status": "down"},
        ],
    }
    saved = client.put("/api/v1/scenarios", json={"scenarios": [scenario]})
    assert saved.status_code == 200, saved.text
    assert client.get("/api/v1/scenarios").json()[0]["title"] == "Database trouble"
    exported = yaml.safe_load(client.get("/api/v1/settings/export").text)
    assert exported["scenarios"][0]["name"] == "db-trouble"
    started = client.post("/api/v1/rehearsal/scenarios/db-trouble")
    assert started.status_code == 201, started.text
    assert started.json()["steps"] == 2
    assert _status(client, "postgres")["status"] == "degraded"
    client.post("/api/v1/rehearsal/stop")
    assert client.post("/api/v1/rehearsal/scenarios/nope").status_code == 404
    bad = {
        **scenario,
        "name": "ghost",
        "steps": [{"at": 0, "resource": "demo/ghost", "status": "down"}],
    }
    client.put("/api/v1/scenarios", json={"scenarios": [scenario, bad]})
    refused = client.post("/api/v1/rehearsal/scenarios/ghost")
    assert refused.status_code == 422 and "demo/ghost" in refused.text


def test_a_scoped_operator_rehearses_only_in_its_area(client: TestClient) -> None:
    home = _group(client, "home", ["homeserver"])
    _member(client, "otto", "operator", [home])
    redis, postgres = _id(client, "redis"), _id(client, "postgres")
    _as(client, "otto")
    assert client.post(f"/api/v1/whatif/{redis}").status_code == 404  # app-vps
    view = client.post(f"/api/v1/whatif/{postgres}").json()
    assert all(a["zone"] == "homeserver" for a in view["affected"])
    assert client.post(f"/api/v1/rehearsal/resource/{redis}", json={}).status_code == 404
    foreign = {
        "name": "redis-down",
        "title": "Redis down",
        "steps": [{"at": 0, "resource": "demo/redis", "status": "down"}],
    }
    assert client.put("/api/v1/scenarios", json={"scenarios": [foreign]}).status_code == 422


def _scenario(name: str, resource: str) -> dict[str, Any]:
    return {
        "name": name,
        "title": name.title(),
        "steps": [{"at": 0, "resource": resource, "status": "down"}],
    }


def test_scoped_operators_see_and_change_only_scenarios_of_their_area(client: TestClient) -> None:
    """Review of 2e: a scoped operator could not save at all while a scenario outside
    the area existed, and saw the foreign ones with their resources."""
    foreign, home = _scenario("cache", "demo/redis"), _scenario("db", "demo/postgres")
    assert client.put("/api/v1/scenarios", json={"scenarios": [foreign, home]}).status_code == 200
    group = _group(client, "home", ["homeserver"])
    _member(client, "otto", "operator", [group])
    _as(client, "otto")
    assert [s["name"] for s in client.get("/api/v1/scenarios").json()] == ["db"]
    changed = {**home, "title": "Database rehearsal"}
    saved = client.put("/api/v1/scenarios", json={"scenarios": [changed]})
    assert saved.status_code == 200, saved.text
    assert [s["title"] for s in saved.json()] == ["Database rehearsal"]
    clash = client.put(
        "/api/v1/scenarios", json={"scenarios": [_scenario("cache", "demo/postgres")]}
    )
    assert clash.status_code == 409 and "redis" not in clash.text
    assert client.put("/api/v1/scenarios", json={"scenarios": []}).status_code == 200
    _as_admin(client)
    assert [s["name"] for s in client.get("/api/v1/scenarios").json()] == ["cache"]


def test_a_rehearsal_outside_the_area_is_shown_without_names(client: TestClient) -> None:
    group = _group(client, "home", ["homeserver"])
    _member(client, "vera", "viewer", [group])
    _member(client, "otto", "operator", [group])
    client.post(f"/api/v1/rehearsal/resource/{_id(client, 'redis')}", json={"minutes": 5})
    _as(client, "vera")
    seen = client.get("/api/v1/rehearsal").json()
    assert seen["running"] and seen["title"] == "A rehearsal"
    assert seen["name"] is None and seen["actor"] is None and "redis" not in str(seen)
    _as(client, "otto")
    assert client.post("/api/v1/rehearsal/stop").status_code == 403
    _as_admin(client)
    assert client.get("/api/v1/rehearsal").json()["title"] == "redis down"
    assert not client.post("/api/v1/rehearsal/stop").json()["running"]


def test_without_simulation_there_is_nothing(database_url: str, clock: FixedClock) -> None:
    settings = make_settings(database_url, simulation=False)
    with TestClient(create_app(settings, clock)) as c:
        sign_in(c)
        assert c.get("/api/v1/rehearsal").status_code == 404
        assert c.get("/api/v1/scenarios").status_code == 404
        rid = next(r["id"] for r in c.get("/api/v1/topology").json()["resources"])
        assert c.post(f"/api/v1/rehearsal/resource/{rid}", json={}).status_code == 404
        # What if only reads: it stays.
        assert c.post(f"/api/v1/whatif/{rid}").status_code == 200


def test_a_sync_keeps_the_rehearsal_signal(client: TestClient) -> None:
    redis = _id(client, "redis")
    client.post(f"/api/v1/rehearsal/resource/{redis}", json={"minutes": 5})
    context = client.app.state.context  # type: ignore[attr-defined]
    runtime = client.app.state.wiring._runtime  # type: ignore[attr-defined]
    assert client.portal is not None
    client.portal.call(runtime.refresh)  # a sync of every source
    with context.session_factory() as session:
        rows = session.scalars(
            select(StatusSampleRow).where(StatusSampleRow.signal == SIMULATION_SIGNAL)
        ).all()
        assert [str(r.resource_id) for r in rows] == [redis]
    client.post("/api/v1/rehearsal/stop")
