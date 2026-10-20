"""The only way tools reach live infrastructure data.

A narrow, read-only protocol implemented in the composition root
(``nexus3d.sources``). Tools never see connectors or credentials.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from nexus3d.domain import Capability, Status


@dataclass(frozen=True, slots=True)
class LiveSignal:
    signal: str
    status: Status
    observed_at: datetime
    ttl_seconds: int
    detail: str | None
    simulated: bool


@dataclass(frozen=True, slots=True)
class LogLine:
    at: datetime
    level: str
    message: str
    simulated: bool


class SourceGateway(Protocol):
    def capabilities(self, source_name: str) -> frozenset[Capability]: ...

    async def live_status(self, source_name: str, external_id: str) -> list[LiveSignal]: ...

    async def logs(
        self, source_name: str, external_id: str, since: datetime, limit: int
    ) -> list[LogLine]: ...
