import asyncio
import uuid
from datetime import UTC, datetime

from nexus3d.domain import EventKind
from nexus3d.incidents.broadcast import Broadcaster
from nexus3d.incidents.views import EventView


def _event() -> EventView:
    return EventView(
        id=uuid.uuid4(),
        at=datetime(2026, 1, 1, tzinfo=UTC),
        kind=EventKind.SYNC_FAILED,
        resource_id=None,
        resource_name=None,
        incident_id=None,
        from_status=None,
        to_status=None,
        detail="demo: unreachable",
        simulated=False,
    )


def test_subscribers_receive_published_events_as_sse() -> None:
    async def scenario() -> list[str]:
        broadcaster = Broadcaster()
        stream = broadcaster.stream(heartbeat_seconds=5)
        chunks = [await anext(stream)]  # retry hint, subscription is active now
        broadcaster.publish([_event()])
        chunks.append(await anext(stream))
        await stream.aclose()
        assert broadcaster.subscriber_count == 0
        return chunks

    retry, message = asyncio.run(scenario())
    assert retry == "retry: 3000\n\n"
    assert message.startswith('data: {"type":"event"')
    assert "demo: unreachable" in message


def test_slow_subscriber_gets_resync_instead_of_dropped_events() -> None:
    async def scenario() -> str:
        broadcaster = Broadcaster(queue_size=2)
        stream = broadcaster.stream(heartbeat_seconds=5)
        await anext(stream)
        broadcaster.publish([_event(), _event(), _event()])
        message = await anext(stream)
        await stream.aclose()
        return message

    assert asyncio.run(scenario()) == 'data: {"type":"resync","event":null}\n\n'


def test_heartbeat_keeps_idle_connections_alive() -> None:
    async def scenario() -> str:
        stream = Broadcaster().stream(heartbeat_seconds=0.01)
        await anext(stream)
        message = await anext(stream)
        await stream.aclose()
        return message

    assert asyncio.run(scenario()) == ": heartbeat\n\n"


def test_a_change_without_an_event_asks_every_client_to_fetch_again() -> None:
    async def scenario() -> str:
        broadcaster = Broadcaster()
        stream = broadcaster.stream(heartbeat_seconds=5, select=lambda _: None)
        await anext(stream)
        broadcaster.changed()
        message = await anext(stream)
        await stream.aclose()
        return message

    # Also for a client that sees no event at all: it names nothing.
    assert asyncio.run(scenario()) == 'data: {"type":"changed","event":null}\n\n'
