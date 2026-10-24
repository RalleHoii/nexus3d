"""Scenario file format for the mock connector."""

from importlib import resources
from pathlib import Path
from typing import Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from nexus3d.domain import AttributeValue, RelationType, ResourceType, Status


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ScenarioSignal(_Strict):
    status: Status
    detail: str | None = None
    age_seconds: int = Field(default=0, ge=0)
    """How old the observation is at sync time; use > ttl to simulate stale data."""
    ttl_seconds: int = Field(default=120, gt=0)


class ScenarioLog(_Strict):
    level: str = Field(pattern=r"^(debug|info|warning|error|critical)$")
    message: str
    age_seconds: int = Field(default=60, ge=0)


class ScenarioLoad(_Strict):
    """What the demo resource uses (fictional, like everything in the demo)."""

    cpu: float = Field(ge=0, le=64)
    """Cores in use."""
    cpus: int = Field(default=2, ge=1, le=64)
    """Cores of its host."""
    memory_mb: int = Field(default=0, ge=0)
    memory_limit_mb: int | None = Field(default=None, ge=1)


class ScenarioResource(_Strict):
    id: str = Field(min_length=1)
    type: ResourceType
    name: str = Field(min_length=1)
    zone: str | None = None
    attributes: dict[str, AttributeValue] = Field(default_factory=dict)
    signals: dict[str, ScenarioSignal] = Field(default_factory=dict)
    logs: list[ScenarioLog] = Field(default_factory=list)
    load: ScenarioLoad | None = None


class ScenarioRelation(_Strict):
    from_: str = Field(alias="from")
    to: str
    type: RelationType


class FaultSignal(_Strict):
    resource: str
    signal: str
    status: Status
    detail: str | None = None
    ttl_seconds: int = Field(default=120, gt=0)


class FaultLog(ScenarioLog):
    resource: str


class ScenarioFault(_Strict):
    """A controlled failure for demos and tests. Overrides signals of the mock only."""

    name: str = Field(pattern=r"^[a-z0-9-]+$")
    title: str
    description: str = ""
    expected_origin: str
    """Resource id that actually causes the fault (ground truth for evaluations)."""
    symptom: str
    """Resource a user would notice first and start an investigation from."""
    injection: bool = False
    """Its logs contain prompt-injection attempts (evaluation of the AI assistant)."""
    signals: list[FaultSignal] = Field(min_length=1)
    logs: list[FaultLog] = Field(default_factory=list)


class Scenario(_Strict):
    name: str
    description: str = ""
    resources: list[ScenarioResource]
    relations: list[ScenarioRelation] = Field(default_factory=list)
    faults: list[ScenarioFault] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check_references(self) -> Self:
        ids = [r.id for r in self.resources]
        duplicates = {i for i in ids if ids.count(i) > 1}
        if duplicates:
            raise ValueError(f"duplicate resource ids: {sorted(duplicates)}")
        known = set(ids)
        for rel in self.relations:
            for end in (rel.from_, rel.to):
                if end not in known:
                    raise ValueError(f"relation references unknown resource {end!r}")
        fault_names = [f.name for f in self.faults]
        if len(fault_names) != len(set(fault_names)):
            raise ValueError("duplicate fault names")
        for fault in self.faults:
            refs = [
                fault.expected_origin,
                fault.symptom,
                *(s.resource for s in fault.signals),
                *(log.resource for log in fault.logs),
            ]
            for ref in refs:
                if ref not in known:
                    raise ValueError(f"fault {fault.name!r} references unknown resource {ref!r}")
        return self


def load_scenario(name_or_path: str | Path) -> Scenario:
    """Load a bundled scenario by name (e.g. ``demo``) or a YAML file by path."""
    if isinstance(name_or_path, Path) or name_or_path.endswith((".yaml", ".yml")):
        text = Path(name_or_path).read_text(encoding="utf-8")
    else:
        bundled = resources.files("nexus3d.connectors.mock") / "scenarios" / f"{name_or_path}.yaml"
        text = bundled.read_text(encoding="utf-8")
    return Scenario.model_validate(yaml.safe_load(text))
