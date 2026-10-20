"""Fault simulation contract, as seen by the API.

Simulation exists only for mock sources: it changes what the mock connector
reports, never real infrastructure. The API depends on this protocol; the
implementation lives in the composition root (``nexus3d.sources``).
"""

from typing import Protocol

from pydantic import BaseModel


class FaultView(BaseModel):
    name: str
    title: str
    description: str
    active: bool


class SimulationView(BaseModel):
    source: str
    faults: list[FaultView]


class UnknownFaultError(KeyError):
    pass


class SimulationFailedError(RuntimeError):
    """The fault was toggled but the refresh that applies it failed."""


class SimulationController(Protocol):
    def view(self) -> SimulationView: ...

    async def activate(self, name: str) -> SimulationView: ...

    async def deactivate(self, name: str) -> SimulationView: ...

    async def clear(self) -> SimulationView: ...
