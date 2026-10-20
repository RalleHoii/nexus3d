import ipaddress
import re

import pytest
from pydantic import ValidationError

from nexus3d.connectors.mock import Scenario, load_scenario

# Documentation ranges (RFC 5737). Real addresses must never appear in fixtures.
DOC_NETS = [ipaddress.ip_network(n) for n in ("192.0.2.0/24", "198.51.100.0/24", "203.0.113.0/24")]
IP_RE = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}(?:/\d{1,2})?\b")
DOMAIN_RE = re.compile(r"\b(?:[a-z0-9-]+\.)+[a-z]{2,}\b")
ALLOWED_TLDS = (".example", ".test")


def _strings(scenario: Scenario) -> list[str]:
    values: list[str] = []
    for r in scenario.resources:
        values += [r.name, *(str(v) for v in r.attributes.values())]
        values += [s.detail or "" for s in r.signals.values()]
    return values


def test_demo_scenario_shape() -> None:
    scenario = load_scenario("demo")

    assert len(scenario.resources) == 25
    assert {r.zone for r in scenario.resources if r.zone} == {"edge-vps", "app-vps", "homeserver"}


def test_demo_scenario_uses_documentation_addresses_only() -> None:
    for text in _strings(load_scenario("demo")):
        for match in IP_RE.findall(text):
            net = ipaddress.ip_network(match, strict=False)
            assert any(net.subnet_of(doc) for doc in DOC_NETS), match  # type: ignore[arg-type]


def test_demo_scenario_uses_reserved_domains_only() -> None:
    for text in _strings(load_scenario("demo")):
        for match in DOMAIN_RE.findall(text.lower()):
            if IP_RE.fullmatch(match):
                continue
            assert match.endswith(ALLOWED_TLDS), match


def _scenario(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "name": "t",
        "resources": [{"id": "a", "type": "host", "name": "a"}],
        "relations": [],
    }
    return base | overrides


def test_relation_to_unknown_resource_is_rejected() -> None:
    with pytest.raises(ValidationError, match="unknown resource"):
        Scenario.model_validate(
            _scenario(relations=[{"from": "a", "to": "missing", "type": "depends_on"}])
        )


def test_duplicate_resource_ids_are_rejected() -> None:
    resources = [{"id": "a", "type": "host", "name": "a"}] * 2
    with pytest.raises(ValidationError, match="duplicate"):
        Scenario.model_validate(_scenario(resources=resources))


def test_unknown_fields_are_rejected() -> None:
    with pytest.raises(ValidationError):
        Scenario.model_validate(_scenario(unexpected="x"))
