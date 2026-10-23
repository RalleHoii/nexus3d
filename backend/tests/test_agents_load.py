"""Load (ADR 0025): 50 agents with 2000 containers on one console, read in one sync."""

import asyncio
import time

from sqlalchemy import func, select

from nexus3d.agents.hub import AgentHub
from nexus3d.connectors.docker import DockerConnector
from nexus3d.db import SessionFactory
from nexus3d.domain.clock import FixedClock
from nexus3d.incidents.broadcast import Broadcaster
from nexus3d.inventory.models import ResourceRow
from nexus3d.sources import ConfiguredSource, Runtime
from tests.test_agents import DOCKER, Agent, Pipe, _server

AGENTS = 50
CONTAINERS = 40


def _answers(host: int) -> dict[str, tuple[int, object]]:
    containers = [
        {
            "Id": f"{host:04x}{c:04x}" + "0" * 56,
            "Names": [f"/app-{c}"],
            "State": "running",
            "Status": "Up 1 hour",
        }
        for c in range(CONTAINERS)
    ]
    return {
        **DOCKER,
        "host_info": (200, {"Name": f"host-{host}"}),
        "list_containers": (200, containers),
    }


def test_fifty_agents_with_two_thousand_containers(
    session_factory: SessionFactory, clock: FixedClock
) -> None:
    names = [f"host-{i}" for i in range(AGENTS)]
    agents = [Agent(_answers(i)) for i in range(AGENTS)]

    async def test() -> float:
        hub = AgentHub(session_factory, clock)
        hub.configured = frozenset(names)
        tasks = []
        for name, agent in zip(names, agents, strict=True):
            agent.delay = 0.01  # a little network
            token = _server(session_factory, clock, name)
            pipe = Pipe()
            tasks.append(asyncio.create_task(hub.serve(pipe)))
            await agent.connect(pipe, token)
            tasks.append(asyncio.create_task(agent.answer(pipe)))
        sources = [
            ConfiguredSource(n, DockerConnector(None, clock, ops=hub.transport(n))) for n in names
        ]
        runtime = Runtime(sources, session_factory, clock, Broadcaster())
        started = time.monotonic()
        await runtime.refresh()
        took = time.monotonic() - started
        for task in tasks:
            task.cancel()
        return took

    took = asyncio.run(test())

    with session_factory() as session:
        containers = session.scalar(
            select(func.count()).select_from(ResourceRow).where(ResourceRow.type == "container")
        )
    assert containers == AGENTS * CONTAINERS
    assert all(a.most <= 4 for a in agents)
    assert took < 30, f"one sync of 2000 containers took {took:.1f} s"
