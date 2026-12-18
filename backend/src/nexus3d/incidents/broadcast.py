"""In-process fan-out of new events to Server-Sent Events clients."""

import asyncio
import contextlib
from collections.abc import AsyncGenerator, Callable

from pydantic import BaseModel

from nexus3d.incidents.views import EventView


class StreamMessage(BaseModel):
    type: str
    """``event`` (a new timeline event), ``resync`` (client missed messages) or
    ``changed`` (something else the console shows changed, e.g. an alert; it says
    nothing about what, so it is the same for every user)."""
    event: EventView | None = None


_RESYNC = StreamMessage(type="resync")
_CHANGED = StreamMessage(type="changed")


class Broadcaster:
    """Each subscriber gets a bounded queue. A slow client that overflows it gets
    a ``resync`` message instead of the dropped events and reloads its data."""

    def __init__(self, queue_size: int = 100, max_subscribers: int = 50) -> None:
        self._queue_size = queue_size
        self.max_subscribers = max_subscribers
        self._subscribers: set[asyncio.Queue[StreamMessage]] = set()

    @property
    def subscriber_count(self) -> int:
        return len(self._subscribers)

    @property
    def full(self) -> bool:
        return len(self._subscribers) >= self.max_subscribers

    def publish(self, events: list[EventView]) -> None:
        """Must be called from the event loop thread."""
        for queue in self._subscribers:
            for event in events:
                try:
                    queue.put_nowait(StreamMessage(type="event", event=event))
                except asyncio.QueueFull:
                    while not queue.empty():
                        queue.get_nowait()
                    queue.put_nowait(_RESYNC)
                    break

    def changed(self) -> None:
        """Ask every client to fetch again. Must be called from the event loop thread."""
        for queue in self._subscribers:
            with contextlib.suppress(asyncio.QueueFull):
                queue.put_nowait(_CHANGED)

    async def stream(
        self,
        heartbeat_seconds: float = 15,
        select: Callable[[EventView], EventView | None] | None = None,
        alive: Callable[[], bool] | None = None,
    ) -> AsyncGenerator[str]:
        """Yields SSE-formatted chunks until the consumer stops iterating. ``select``
        decides per event what this client sees (ADR 0020); ``alive`` is asked before
        every message and heartbeat, and the stream ends once it says no (the session
        ended, the account was disabled). Both run in a thread."""
        queue: asyncio.Queue[StreamMessage] = asyncio.Queue(self._queue_size)
        self._subscribers.add(queue)
        try:
            yield "retry: 3000\n\n"
            while True:
                try:
                    message = await asyncio.wait_for(queue.get(), heartbeat_seconds)
                except TimeoutError:
                    if alive is not None and not await asyncio.to_thread(alive):
                        return
                    yield ": heartbeat\n\n"
                    continue
                if alive is not None and not await asyncio.to_thread(alive):
                    return
                if select is not None and message.event is not None:
                    shown = await asyncio.to_thread(select, message.event)
                    if shown is None:
                        continue
                    message = StreamMessage(type="event", event=shown)
                yield f"data: {message.model_dump_json()}\n\n"
        finally:
            self._subscribers.discard(queue)
