"""Plays one rehearsal at a time (ADR 0028): its steps set and clear simulated statuses
in the overlay at their time; at the end, or on Stop, everything is cleared."""

import asyncio
import contextlib
import logging
import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from nexus3d.domain import EventKind, Status
from nexus3d.domain.clock import Clock
from nexus3d.rehearsal.overlay import Overlay, OverlayFullError, Simulated

log = logging.getLogger(__name__)

Evaluate = Callable[[EventKind | None, str], Awaitable[bool]]
"""Evaluate incidents with the overlay as it is now, recording an event if a kind is
given (the runtime's refresh, without reading the sources again). Runs to its end even
if the caller is cancelled."""
Ended = Callable[["Running"], Awaitable[None]]
"""Told when a rehearsal ends by itself (for the audit log)."""


class BusyError(Exception):
    """A rehearsal runs already."""


@dataclass(frozen=True, slots=True)
class Step:
    at: int
    """Seconds after the start."""
    resource_id: uuid.UUID
    status: Status
    """Down or degraded; healthy ends the resource's simulated failure."""
    detail: str


@dataclass
class Running:
    name: str
    title: str
    actor: str
    started_at: datetime
    ends_at: datetime
    steps: Sequence[Step]
    done: int = 0
    task: asyncio.Task[None] | None = field(default=None, repr=False)


class Player:
    def __init__(
        self,
        overlay: Overlay,
        evaluate: Evaluate,
        clock: Clock,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        ended: Ended | None = None,
    ) -> None:
        """``sleep`` waits that many seconds (tests move a fixed clock instead)."""
        self._ended = ended
        self._overlay = overlay
        self._evaluate = evaluate
        self._clock = clock
        self._sleep = sleep
        self._running: Running | None = None
        self._lock = asyncio.Lock()

    @property
    def running(self) -> Running | None:
        return self._running

    async def start(
        self, *, name: str, title: str, actor: str, steps: Sequence[Step], duration: int
    ) -> Running:
        async with self._lock:
            if self._running is not None:
                raise BusyError
            now = self._clock.now()
            running = Running(
                name=name,
                title=title,
                actor=actor,
                started_at=now,
                ends_at=now + timedelta(seconds=duration),
                steps=sorted(steps, key=lambda s: s.at),
            )
            self._overlay.clear()
            self._running = running
            # What happens at once is in place with the start, before the answer.
            for step in running.steps:
                if step.at > 0:
                    break
                self._apply(running, step)
                running.done += 1
        try:
            await self._evaluate(
                EventKind.SIMULATION_STARTED, f"rehearsal {title} started by {actor}"
            )
        except BaseException:
            if self._running is running:  # nothing left behind that blocks the next one
                self._running = None
                self._overlay.clear()
            raise
        # Stopped meanwhile: nothing to play (and no task left that nobody stops).
        if self._running is running:
            running.task = asyncio.create_task(self._play(running))
        return running

    async def stop(self, by: str) -> bool:
        """Clear everything at once; False if nothing ran."""
        async with self._lock:
            running = self._running
            if running is None:
                return False
            self._running = None
            self._overlay.clear()
        if running.task is not None and running.task is not asyncio.current_task():
            running.task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await running.task
        await self._evaluate(EventKind.SIMULATION_STOPPED, f"rehearsal {running.title} {by}")
        return True

    async def _play(self, running: Running) -> None:
        try:
            for step in running.steps[running.done :]:
                due = running.started_at + timedelta(seconds=step.at)
                await self._sleep_until(due)
                if self._running is not running:
                    return
                self._apply(running, step)
                running.done += 1
                await self._evaluate(None, "")
            await self._sleep_until(running.ends_at)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("rehearsal %s failed", running.name)
        if self._running is running and await self.stop("ended") and self._ended is not None:
            try:
                await self._ended(running)
            except Exception:
                log.exception("recording the end of rehearsal %s failed", running.name)

    def _apply(self, running: Running, step: Step) -> None:
        if step.status is Status.HEALTHY:
            self._overlay.clear(step.resource_id)
            return
        try:
            self._overlay.set(
                step.resource_id, Simulated(step.status, step.detail, running.ends_at)
            )
        except OverlayFullError:
            log.warning("rehearsal %s: overlay full, step skipped", running.name)

    async def _sleep_until(self, due: datetime) -> None:
        left = (due - self._clock.now()).total_seconds()
        if left > 0:
            await self._sleep(left)

    async def close(self) -> None:
        running = self._running
        if running is not None and running.task is not None:
            running.task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await running.task
        self._running = None
        self._overlay.clear()
