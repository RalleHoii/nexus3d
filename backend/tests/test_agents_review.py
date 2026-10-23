"""Findings of the independent security review of M7b (ADR 0025), one test each;
every test failed before its fix."""

import asyncio
import time
from typing import Any

import pytest

import nexus3d.agents.hub as hub_module
import nexus3d.main as main_module
from nexus3d.agents.hub import FULL, MAX_HANDSHAKES, MAX_MESSAGE
from nexus3d.db import SessionFactory
from nexus3d.domain.clock import FixedClock
from tests.test_agents import Agent, Pipe, _hub, _server, run


def test_websocket_frames_are_limited_before_they_are_buffered(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict[str, Any] = {}
    monkeypatch.setattr("uvicorn.run", lambda *a, **kw: seen.update(kw))
    main_module.serve()
    assert seen["ws_max_size"] == MAX_MESSAGE == 4 << 20


def test_handshakes_in_progress_are_bounded(
    session_factory: SessionFactory, clock: FixedClock
) -> None:
    async def test() -> None:
        hub = _hub(session_factory, clock)
        # Connections that never answer the challenge (or send half a frame).
        silent = [Pipe() for _ in range(MAX_HANDSHAKES)]
        tasks = [asyncio.create_task(hub.serve(p)) for p in silent]
        await asyncio.sleep(0.05)
        one_more = Pipe()
        started = time.monotonic()
        await hub.serve(one_more)
        assert one_more.closed == FULL and time.monotonic() - started < 1
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        # Once they are gone, agents get in again.
        token = _server(session_factory, clock)
        pipe = Pipe()
        serving = asyncio.create_task(hub.serve(pipe))
        assert await Agent().connect(pipe, token) is not None
        await pipe.to_hub.put(None)
        await serving

    run(test)


def test_one_join_token_enrols_one_key(
    session_factory: SessionFactory, clock: FixedClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    verify = hub_module._verify

    def slow(*args: Any) -> bool:
        time.sleep(0.2)  # both enrolments have read the token before either spends it
        return verify(*args)

    monkeypatch.setattr(hub_module, "_verify", slow)
    token = _server(session_factory, clock)

    async def test() -> None:
        hub = _hub(session_factory, clock)
        pipes = [Pipe(), Pipe()]
        tasks = [asyncio.create_task(hub.serve(p)) for p in pipes]
        welcomes = await asyncio.gather(*(Agent().connect(p, token) for p in pipes))
        assert sum(w is not None for w in welcomes) == 1
        for pipe in pipes:
            await pipe.to_hub.put(None)
        await asyncio.gather(*tasks)

    run(test)
