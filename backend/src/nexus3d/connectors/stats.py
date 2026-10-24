"""Load of containers from Docker's one-shot stats (ADR 0018, ADR 0025).

One-shot stats carry no earlier CPU reading, so the CPU in use comes from two
readings a sync apart. Everything in the answer is untrusted: only plain
non-negative integers are taken, and the result is bounded.
"""

import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from nexus3d.domain import Load

MAX_CPUS = 4096
MAX_BYTES = 1 << 60
"""Docker reports no memory limit as about 2^63: no limit."""


@dataclass(frozen=True, slots=True)
class Reading:
    """Cumulative CPU time of the container and of the whole host, in nanoseconds."""

    container: int
    system: int


def _count(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


def _get(data: Any, *path: str) -> Any:
    for key in path:
        if not isinstance(data, dict):
            return None
        data = data.get(key)
    return data


def parse_stats(body: bytes, before: Reading | None, at: datetime) -> tuple[Load, Reading | None]:
    """The load in a stats answer, with the CPU in use since ``before``; and this
    answer's reading for the next time. Raises ``ValueError`` if it is not JSON."""
    try:
        data = json.loads(body)
    except RecursionError:
        raise ValueError("nested too deeply") from None
    container = _count(_get(data, "cpu_stats", "cpu_usage", "total_usage"))
    system = _count(_get(data, "cpu_stats", "system_cpu_usage"))
    cpus = _count(_get(data, "cpu_stats", "online_cpus"))
    if not cpus:
        per_cpu = _get(data, "cpu_stats", "cpu_usage", "percpu_usage")
        cpus = len(per_cpu) if isinstance(per_cpu, list) and per_cpu else None
    cpus = cpus if cpus is not None and 0 < cpus <= MAX_CPUS else None
    reading = Reading(container, system) if container is not None and system is not None else None

    cpu: float | None = None
    if reading and before and cpus:
        spent = reading.container - before.container
        elapsed = reading.system - before.system
        if spent >= 0 and elapsed > 0:
            # The host's time counts every core: the share of it times the cores.
            cpu = min(spent / elapsed * cpus, float(cpus))

    usage = _count(_get(data, "memory_stats", "usage"))
    limit = _count(_get(data, "memory_stats", "limit"))
    # Page cache the kernel can drop is not in use (as `docker stats` counts it).
    details = _get(data, "memory_stats", "stats")
    cache = None
    # cgroup v1 also has the cgroup's own "inactive_file"; "total_" counts what it holds.
    for key in ("total_inactive_file", "inactive_file"):
        cache = _count(_get(details, key))
        if cache is not None:
            break
    memory = None
    if usage is not None and usage <= MAX_BYTES:
        memory = usage - min(cache or 0, usage)
    if limit is not None and not 0 < limit <= MAX_BYTES:
        limit = None
    return Load(at=at, cpu=cpu, cpus=cpus, memory=memory, memory_limit=limit), reading
