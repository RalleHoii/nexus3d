"""The validators' rules are in the API's schema too (finding 8 of 2026-11-05), so the
documentation and generated clients agree with what the server accepts."""

from typing import Any

from pydantic import ValidationError

from nexus3d.config import EndpointConfig
from nexus3d.main import create_app


def _schemas() -> dict[str, Any]:
    schemas: dict[str, Any] = create_app().openapi()["components"]["schemas"]
    return schemas


def _find(name: str) -> dict[str, Any]:
    schemas = _schemas()
    found = [v for k, v in schemas.items() if k == name or k.startswith(f"{name}-")]
    assert found, f"{name} not in {sorted(schemas)}"
    first: dict[str, Any] = found[0]
    return first


def test_names_tags_and_zones_say_their_rules() -> None:
    resource = _find("ManualResource")["properties"]
    assert resource["name"]["maxLength"] == 100 and resource["name"]["minLength"] == 1
    assert resource["name"]["pattern"].startswith("^[^/")
    tags = resource["tags"]
    assert tags["maxItems"] == 20
    assert tags["items"]["maxLength"] == 40
    assert tags["items"]["pattern"] == "^[a-z0-9][a-z0-9_.:-]{0,39}$"
    zone = _find("ZoneConfig")["properties"]["name"]
    assert zone["maxLength"] == 100 and "pattern" in zone
    source = _find("ManualSourceConfig")["properties"]["name"]
    assert source["pattern"] == "^[a-z0-9][a-z0-9-]{0,62}$"


def test_expected_status_takes_codes_and_classes() -> None:
    endpoint = EndpointConfig(name="a", url="http://192.0.2.7/", expect_status=["2xx", 204])
    assert endpoint.expect_status == ["2xx", 204]
    for bad in (["6xx"], [99], ["200x"]):
        try:
            EndpointConfig.model_validate(
                {"name": "a", "url": "http://192.0.2.7/", "expect_status": bad}
            )
        except ValidationError:
            continue
        raise AssertionError(bad)
