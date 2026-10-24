"""What is affected if a resource fails (ADR 0028): everything that depends on it,
directly or through others, by the graph incidents are grouped with."""

import uuid
from collections import deque
from collections.abc import Collection
from dataclasses import dataclass

from nexus3d.incidents.detection import DependencyGraph

MAX_AFFECTED = 500


@dataclass(frozen=True, slots=True)
class Affected:
    resource_id: uuid.UUID
    distance: int
    """1: depends on it directly."""
    via: uuid.UUID | None
    """The resource it depends on on the shortest way there (None when direct)."""


def affected(
    graph: DependencyGraph,
    start: uuid.UUID,
    visible: Collection[uuid.UUID] | None = None,
    limit: int = MAX_AFFECTED,
) -> tuple[list[Affected], bool]:
    """Breadth first over the dependents; the second value is True when cut at
    ``limit``. Resources outside ``visible`` are walked through but not listed."""
    seen = {start}
    queue: deque[tuple[uuid.UUID, int, uuid.UUID | None]] = deque([(start, 0, None)])
    out: list[Affected] = []
    while queue:
        node, distance, _ = queue.popleft()
        for dependent in sorted(graph.dependents.get(node, frozenset())):
            if dependent in seen:
                continue
            seen.add(dependent)
            via = None if node == start else node
            if visible is None or dependent in visible:
                if len(out) >= limit:
                    return out, True
                out.append(Affected(dependent, distance + 1, via))
            queue.append((dependent, distance + 1, via))
    return out, False
