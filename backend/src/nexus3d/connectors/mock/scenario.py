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


class ScenarioResource(_Strict):
    id: str = Field(min_length=1)
    type: ResourceType
    name: str = Field(min_length=1)
    zone: str | None = None
    attributes: dict[str, AttributeValue] = Field(default_factory=dict)
    signals: dict[str, ScenarioSignal] = Field(default_factory=dict)


class ScenarioRelation(_Strict):
    from_: str = Field(alias="from")
    to: str
    type: RelationType


class Scenario(_Strict):
    name: str
    description: str = ""
    resources: list[ScenarioResource]
    relations: list[ScenarioRelation] = Field(default_factory=list)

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
        return self


def load_scenario(name_or_path: str | Path) -> Scenario:
    """Load a bundled scenario by name (e.g. ``demo``) or a YAML file by path."""
    if isinstance(name_or_path, Path) or name_or_path.endswith((".yaml", ".yml")):
        text = Path(name_or_path).read_text(encoding="utf-8")
    else:
        bundled = resources.files("nexus3d.connectors.mock") / "scenarios" / f"{name_or_path}.yaml"
        text = bundled.read_text(encoding="utf-8")
    return Scenario.model_validate(yaml.safe_load(text))
