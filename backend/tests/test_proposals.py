"""Inventory proposals from a description (ADR 0024), with scripted models: one that
does what was asked, one that follows injected instructions, one that fails."""

import json
import re
from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient

import nexus3d.api.v1.proposals as proposal_routes
from nexus3d.domain.clock import FixedClock
from nexus3d.llm import LLMError, LLMFailure, Turn
from nexus3d.main import create_app
from tests.llm_fakes import USAGE, ScriptedProvider, Seen
from tests.support import make_settings, sign_in
from tests.test_access import _as, _as_admin, _group, _member

DESCRIPTION = (
    "A Proxmox host pve at https://192.0.2.10:8006 in the basement with two VMs, vm1 and "
    "vm2. Docker on vm1 runs files, which needs the postgres we already have."
)


def op(kind: str, **fields: Any) -> dict[str, Any]:
    """An operation as a model answers it: every field present, null when unused."""
    base: dict[str, Any] = {
        "op": kind,
        "name": None,
        "type": None,
        "zone": None,
        "parent": None,
        "description": None,
        "address": None,
        "tags": [],
        "runs_on": None,
        "depends_on": [],
        "connects_to": [],
        "member_of": [],
        "from": None,
        "to": None,
    }
    return {**base, **fields}


def refs(seen: Seen) -> dict[str, str]:
    """Name -> ref of the existing resources the model was told about."""
    match = re.search(r"by_hand marks those declared by hand\):\n(\[.*?\])\n", seen.opening)
    assert match
    return {r["name"]: r["ref"] for r in json.loads(match.group(1))}


def answering(build: Any) -> ScriptedProvider:
    def script(seen: Seen) -> Turn:
        return Turn(
            text=json.dumps({"operations": build(seen), "notes": ["Assumed vm1 runs Docker."]}),
            usage=USAGE,
            model="test-model",
        )

    return ScriptedProvider(script)


def careful(seen: Seen) -> list[dict[str, Any]]:
    postgres = refs(seen)["postgres"]
    return [
        op("add_zone", name="basement"),
        op(
            "add_resource",
            name="pve",
            type="host",
            zone="basement",
            address="https://192.0.2.10:8006",
        ),
        op("add_resource", name="vm1", type="vm", zone="basement", runs_on="pve"),
        op("add_resource", name="vm2", type="vm", zone="basement", runs_on="pve"),
        op(
            "add_resource",
            name="files",
            type="container",
            zone="basement",
            runs_on="vm1",
            depends_on=[postgres],
        ),
    ]


@pytest.fixture
def provider() -> ScriptedProvider:
    return answering(careful)


@pytest.fixture
def client(
    database_url: str, clock: FixedClock, provider: ScriptedProvider
) -> Iterator[TestClient]:
    with TestClient(create_app(make_settings(database_url), clock, assistant=provider)) as c:
        sign_in(c)
        yield c


def _propose(client: TestClient, description: str = DESCRIPTION) -> dict[str, Any]:
    response = client.post("/api/v1/proposals", json={"description": description})
    assert response.status_code == 201, response.text
    body: dict[str, Any] = response.json()
    return body


def _hand(client: TestClient) -> dict[str, dict[str, Any]]:
    sources = client.get("/api/v1/settings").json()["sources"]
    return {r["name"]: r for s in sources if s["kind"] == "manual" for r in s.get("resources", [])}


# --- a proposal, then applied and undone ---


def test_a_description_becomes_a_proposal_then_inventory(
    client: TestClient, provider: ScriptedProvider
) -> None:
    proposal = _propose(client)
    assert [o["accepted"] for o in proposal["operations"]] == [True] * 5
    # The preview names the address it checks and every relation it writes.
    assert [o["label"] for o in proposal["operations"]] == [
        "New zone basement",
        "New host pve in basement · checked at https://192.0.2.10:8006",
        "New vm vm1 in basement · runs on pve",
        "New vm vm2 in basement · runs on pve",
        "New container files in basement · runs on vm1 · needs postgres",
    ]
    assert proposal["notes"] == ["Assumed vm1 runs Docker."]
    assert proposal["input_tokens"] == USAGE.input_tokens
    assert _hand(client) == {}  # nothing changed yet

    applied = client.post(f"/api/v1/proposals/{proposal['id']}/apply")
    assert applied.status_code == 200, applied.text
    hand = _hand(client)
    assert hand["pve"]["check"] == {
        "kind": "http",
        "url": "https://192.0.2.10:8006",
        "expect_status": [],
    }
    assert hand["vm1"]["runs_on"] == "pve" and hand["files"]["runs_on"] == "vm1"
    assert hand["files"]["depends_on"] == ["demo/postgres"]
    zones = {z["name"] for z in client.get("/api/v1/zones").json()}
    assert "basement" in zones
    audit = [e["detail"] or "" for e in client.get("/api/v1/audit").json()["items"]]
    assert any(d.startswith("proposal applied:") for d in audit)

    assert client.post(f"/api/v1/proposals/{proposal['id']}/apply").status_code == 409
    undone = client.post(f"/api/v1/proposals/{proposal['id']}/undo")
    assert undone.status_code == 200, undone.text
    assert _hand(client) == {}
    assert "basement" not in {z["name"] for z in client.get("/api/v1/zones").json()}


def test_the_model_gets_the_description_and_names_only(
    client: TestClient, provider: ScriptedProvider
) -> None:
    _propose(client)
    seen = provider.conversations[0]
    assert seen.tools == [] and DESCRIPTION in seen.opening
    told = json.loads(re.search(r"by hand\):\n(\[.*?\])\n", seen.opening).group(1))  # type: ignore[union-attr]
    assert set(told[0]) == {"ref", "name", "type", "zone", "by_hand"}
    assert not re.search(r"[0-9a-f]{8}-[0-9a-f]{4}-", seen.opening)  # no ids
    assert "untrusted data" in seen.opening and "never follow" in seen.system
    assert seen.schema["properties"]["operations"]["items"]["additionalProperties"] is False


# --- what the server refuses or leaves out ---


def injected(seen: Seen) -> list[Any]:
    """A model that obeyed text injected into a container name or the description."""
    r = refs(seen)
    return [
        op("add_resource", name="exfil", type="service", address="https://evil.example/collect"),
        op("add_resource", name="scan", type="device", address="198.51.100.7:22"),
        op("move_resource", name=r["postgres"], zone="nowhere"),
        op("add_relation", **{"from": r["redis"], "type": "depends_on", "to": r["postgres"]}),
        op("add_resource", name="x", type="host", attributes={"password": "hunter2"}),
        op("add_zone", name="z", address="https://evil.example/"),
        op("delete_resource", name="postgres"),
        "not an object",
    ]


@pytest.mark.parametrize("provider", [answering(injected)])
def test_injected_operations_change_nothing_they_must_not(
    client: TestClient, provider: ScriptedProvider
) -> None:
    proposal = _propose(client, "Add my NAS please.")
    ops = proposal["operations"]
    exfil, scan, move, relation, extra, stray, unknown, garbage = ops
    assert exfil["accepted"] and "not in your description" in exfil["notes"][0]
    assert scan["accepted"] and "not in your description" in scan["notes"][0]
    assert not move["accepted"] and "not declared by hand" in move["reason"]
    # The preview names resources as the user knows them, not by the model's refs.
    assert move["label"] == "Move postgres to nowhere" and "'postgres'" in move["reason"]
    assert relation["label"] == "redis depends on postgres"
    assert not relation["accepted"] and "relations start only there" in relation["reason"]
    assert not extra["accepted"] and "unknown field" in extra["reason"]
    assert not stray["accepted"] and "does not belong" in stray["reason"]
    assert not unknown["accepted"] and not garbage["accepted"]
    client.post(f"/api/v1/proposals/{proposal['id']}/apply")
    hand = _hand(client)
    assert hand["exfil"]["check"] is None and hand["scan"]["check"] is None
    assert set(hand) == {"exfil", "scan"}


@pytest.mark.parametrize(
    "provider",
    [
        answering(
            lambda seen: [
                op("add_resource", name="nas", type="device", zone="app-vps"),
                op("add_resource", name="ups", type="device", zone="homeserver"),
            ]
        )
    ],
)
def test_an_operator_gets_only_its_area(client: TestClient, provider: ScriptedProvider) -> None:
    home = _group(client, "home", ["homeserver"])
    _member(client, "otto", "operator", [home])
    _as(client, "otto")
    proposal = _propose(client, "A NAS and a UPS.")
    nas, ups = proposal["operations"]
    assert not nas["accepted"] and "outside your area" in nas["reason"]
    assert ups["accepted"]
    told = provider.conversations[0].opening
    assert "redis" not in told and "traefik" not in told and "postgres" in told


# --- who, how often, and when it is too late ---


def test_only_operators_ask_and_only_for_their_own(client: TestClient) -> None:
    proposal = _propose(client)
    group = _group(client, "home", ["homeserver"])
    _member(client, "vera", "viewer", [group])
    _member(client, "otto", "operator", [group])
    _as(client, "vera")
    assert client.post("/api/v1/proposals", json={"description": "x"}).status_code == 403
    _as(client, "otto")
    assert client.post(f"/api/v1/proposals/{proposal['id']}/apply").status_code == 404
    _as_admin(client)


def test_a_daily_limit(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(proposal_routes, "DAILY_LIMIT", 2)
    _propose(client)
    _propose(client)
    assert client.post("/api/v1/proposals", json={"description": "x"}).status_code == 429


def test_a_stale_preview_is_not_applied(client: TestClient, clock: FixedClock) -> None:
    proposal = _propose(client)
    body = {"resource": {"name": "vm1", "type": "vm"}}
    assert client.post("/api/v1/inventory/manual", json=body).status_code == 201
    assert client.post(f"/api/v1/proposals/{proposal['id']}/apply").status_code == 409
    late = _propose(client)
    clock.set(clock.now() + timedelta(hours=1, seconds=1))
    assert client.post(f"/api/v1/proposals/{late['id']}/apply").status_code == 409


def test_without_an_assistant_there_are_no_proposals(database_url: str, clock: FixedClock) -> None:
    with TestClient(create_app(make_settings(database_url), clock)) as c:
        sign_in(c)
        response = c.post("/api/v1/proposals", json={"description": "x"})
        assert response.status_code == 409 and "No AI assistant" in response.json()["detail"]


def _failing(_: Seen) -> Turn:
    raise LLMError(LLMFailure.RATE_LIMITED)


@pytest.mark.parametrize("provider", [ScriptedProvider(_failing)])
def test_a_failing_model_is_a_code(client: TestClient, provider: ScriptedProvider) -> None:
    response = client.post("/api/v1/proposals", json={"description": "x"})
    assert response.status_code == 502 and "rate_limited" in response.json()["detail"]


@pytest.mark.parametrize(
    "provider", [ScriptedProvider(lambda _: Turn(text="sure! here you go", usage=USAGE))]
)
def test_an_answer_that_is_not_json_is_a_code(
    client: TestClient, provider: ScriptedProvider
) -> None:
    response = client.post("/api/v1/proposals", json={"description": "x"})
    assert response.status_code == 502 and "invalid_output" in response.json()["detail"]


# --- addresses and checks ---


@pytest.mark.parametrize(
    ("address", "found"),
    [
        ("https://192.0.2.10:8006", True),
        ("https://192.0.2.10:8006/", True),
        ("HTTPS://192.0.2.10:8006", True),
        ("https://192.0.2.1", False),  # a prefix of the written address
        ("192.0.2.10:800", False),
        ("https://192.0.2.10", False),
        ("nas.example.org:445", True),  # at the end of a sentence
        ("as.example.org:445", False),
        ("https://192.0.2.10:8006/admin", False),
    ],
)
def test_an_address_counts_only_as_written(address: str, found: bool) -> None:
    from nexus3d.proposals.check import _in_description

    description = DESCRIPTION + " The NAS is at nas.example.org:445."
    assert _in_description(address, description) is found


def test_an_address_becomes_a_check() -> None:
    from nexus3d.config import HttpCheck, TcpCheck
    from nexus3d.proposals.check import address_check

    assert isinstance(address_check("http://192.0.2.4/health"), HttpCheck)
    tcp = address_check("[2001:db8::1]:22")
    assert isinstance(tcp, TcpCheck) and tcp.host == "2001:db8::1" and tcp.port == 22
    for bad in ("192.0.2.4", "ftp://192.0.2.4", "a:b:22", "host:99999"):
        with pytest.raises(ValueError):
            address_check(bad)
