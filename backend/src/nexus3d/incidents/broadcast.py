"""In-process fan-out of new events to Server-Sent Events clients."""

import asyncio
from collections.abc import AsyncGenerator

from pydantic import BaseModel

from nexus3d.incidents.views import EventView


class StreamMessage(BaseModel):
    type: str
    """``event`` (a new timeline event) or ``resync`` (client missed messages)."""
    event: EventView | None = None


_RESYNC = StreamMessage(type="resync")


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

    async def stream(self, heartbeat_seconds: float = 15) -> AsyncGenerator[str]:
        """Yields SSE-formatted chunks until the consumer stops iterating."""
        queue: asyncio.Queue[StreamMessage] = asyncio.Queue(self._queue_size)
        self._subscribers.add(queue)
        try:
            yield "retry: 3000\n\n"
            while True:
                try:
                    message = await asyncio.wait_for(queue.get(), heartbeat_seconds)
                except TimeoutError:
                    yield ": heartbeat\n\n"
                    continue
                yield f"data: {message.model_dump_json()}\n\n"
        finally:
            self._subscribers.discard(queue)
