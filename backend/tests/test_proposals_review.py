"""Findings of the independent review of stage 2d (ADR 0024), one test each; every
test failed before its fix."""
# ruff: noqa: F811 (the fixtures of test_proposals are imported by name)

import json
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest
from fastapi.testclient import TestClient

import nexus3d.api.v1.proposals as routes
from nexus3d.llm import Turn
from nexus3d.proposals.check import _in_description
from tests.llm_fakes import USAGE, ScriptedProvider, Seen
from tests.test_access import _as, _as_admin, _group, _member
from tests.test_proposals import (  # noqa: F401 (fixtures)
    _hand,
    _propose,
    answering,
    careful,
    client,
    op,
    provider,
    refs,
)

DOTLESS_I = "\N{LATIN SMALL LETTER DOTLESS I}"
DOTTED_I = "\N{LATIN CAPITAL LETTER I WITH DOT ABOVE}"


def _names(client: TestClient) -> set[str]:
    return {r["name"] for r in client.get("/api/v1/topology").json()["resources"]}


def _wait(client: TestClient, name: str, present: bool = True) -> None:
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if (name in _names(client)) is present:
            return
        time.sleep(0.05)
    raise AssertionError(f"{name} never synced")


def _add(client: TestClient, **resource: Any) -> None:
    response = client.post("/api/v1/inventory/manual", json={"resource": resource})
    assert response.status_code == 201, response.text
    _wait(client, resource["name"])


def _source(client: TestClient) -> str:
    sources = client.get("/api/v1/settings").json()["sources"]
    return str(next(s["name"] for s in sources if s["kind"] == "manual"))


# --- F1: references keep pointing at what the preview named ---


def pointing(seen: Seen) -> list[dict[str, Any]]:
    r = refs(seen)
    return [
        op(
            "add_resource",
            name="files",
            type="container",
            zone="homeserver",
            depends_on=[r["postgres"]],
        ),
        op("add_relation", **{"from": "files", "type": "connects_to", "to": r["nas"]}),
    ]


@pytest.mark.parametrize("provider", [answering(pointing)])
def test_apply_writes_what_the_preview_named(
    client: TestClient, provider: ScriptedProvider
) -> None:
    _add(client, name="zzz", type="device")
    proposal = _propose(client, "files needs postgres and is plugged into the nas")
    assert [o["label"] for o in proposal["operations"]] == [
        "New container files in homeserver · needs postgres",
        "files connects to nas",
    ]
    _add(client, name="aaa", type="device", zone="homeserver")  # sorts before everything

    applied = client.post(f"/api/v1/proposals/{proposal['id']}/apply")

    assert applied.status_code == 200, applied.text
    files = _hand(client)["files"]
    assert files["depends_on"] == ["demo/postgres"] and files["connects_to"] == ["demo/nas"]


@pytest.mark.parametrize(
    "provider",
    [
        answering(
            lambda seen: [
                op("add_resource", name="files", type="container", depends_on=[refs(seen)["db1"]])
            ]
        )
    ],
)
def test_a_named_resource_gone_since_stops_the_apply(
    client: TestClient, provider: ScriptedProvider
) -> None:
    _add(client, name="db1", type="database")
    proposal = _propose(client, "files needs db1")
    assert client.delete(f"/api/v1/inventory/manual/{_source(client)}/db1").status_code == 200
    _wait(client, "db1", present=False)
    response = client.post(f"/api/v1/proposals/{proposal['id']}/apply")
    assert response.status_code == 409 and "changed since the preview" in response.text


# --- F2: a look-alike letter is not the address the person wrote ---


def test_a_look_alike_host_is_not_in_the_description() -> None:
    description = "The Pi-hole is at https://pi.example.org"
    assert _in_description("https://pi.example.org", description)
    assert _in_description("HTTPS://PI.example.org", description)
    assert not _in_description("https://p" + DOTLESS_I + ".example.org", description)  # dotless i
    assert not _in_description(
        "https://p" + DOTTED_I + ".example.org", description
    )  # dotted capital I


@pytest.mark.parametrize(
    "provider",
    [
        answering(
            lambda seen: [
                op(
                    "add_resource",
                    name="pihole",
                    type="service",
                    address="https://p" + DOTLESS_I + ".example.org",
                )
            ]
        )
    ],
)
def test_a_look_alike_address_never_becomes_a_check(
    client: TestClient, provider: ScriptedProvider
) -> None:
    proposal = _propose(client, "The Pi-hole is at https://pi.example.org")
    assert "not in your description" in proposal["operations"][0]["notes"][0]
    assert client.post(f"/api/v1/proposals/{proposal['id']}/apply").status_code == 200
    assert _hand(client)["pihole"]["check"] is None


# --- F3: the preview shows the address and every relation it writes ---


def extras(seen: Seen) -> list[dict[str, Any]]:
    r = refs(seen)
    return [
        op(
            "add_resource",
            name="nas2",
            type="device",
            zone="homeserver",
            address="192.0.2.50:445",
            runs_on=r["homeserver"],
            depends_on=[r["postgres"]],
            connects_to=[r["nextcloud"]],
            member_of=[r["backup"]],
            tags=["storage"],
        )
    ]


@pytest.mark.parametrize("provider", [answering(extras)])
def test_the_label_shows_the_check_and_relations(
    client: TestClient, provider: ScriptedProvider
) -> None:
    (operation,) = _propose(client, "A NAS nas2 at 192.0.2.50:445.")["operations"]
    assert operation["label"] == (
        "New device nas2 in homeserver · checked at 192.0.2.50:445 · runs on homeserver"
        " · needs postgres · connected to nextcloud · member of backup · tags storage"
    )


# --- F4: one proposal is applied once, also when asked several times at once ---


@pytest.mark.parametrize(
    "provider", [answering(lambda seen: [op("move_resource", name="pve", zone="basement")])]
)
def test_concurrent_applies_apply_once(client: TestClient, provider: ScriptedProvider) -> None:
    _add(client, name="pve", type="host", zone="rack")
    proposal = _propose(client, "move pve to the basement")
    with ThreadPoolExecutor(4) as pool:
        codes = list(
            pool.map(
                lambda _: client.post(f"/api/v1/proposals/{proposal['id']}/apply").status_code,
                range(4),
            )
        )
    assert sorted(codes) == [200, 409, 409, 409]
    assert client.post(f"/api/v1/proposals/{proposal['id']}/undo").status_code == 200
    assert _hand(client)["pve"]["zone"] == "rack"
    assert client.post(f"/api/v1/proposals/{proposal['id']}/undo").status_code == 409


# --- F5: the daily budget counts every request that reached the model ---


@pytest.mark.parametrize(
    "provider", [ScriptedProvider(lambda _: Turn(text='{"operations": [', usage=USAGE))]
)
def test_failed_answers_count(
    client: TestClient, provider: ScriptedProvider, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(routes, "DAILY_LIMIT", 2)
    codes = [
        client.post("/api/v1/proposals", json={"description": "x"}).status_code for _ in range(4)
    ]
    assert codes == [502, 502, 429, 429] and len(provider.conversations) == 2


def _slow() -> ScriptedProvider:
    def script(seen: Seen) -> Turn:
        return Turn(text=json.dumps({"operations": careful(seen), "notes": []}), usage=USAGE)

    return ScriptedProvider(script, delay=0.3)


@pytest.mark.parametrize("provider", [_slow()])
def test_parallel_requests_stay_within_the_budget(
    client: TestClient, provider: ScriptedProvider, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(routes, "DAILY_LIMIT", 2)
    with ThreadPoolExecutor(6) as pool:
        codes = list(
            pool.map(
                lambda _: client.post("/api/v1/proposals", json={"description": "x"}).status_code,
                range(6),
            )
        )
    assert sorted(codes) == [201, 201, 429, 429, 429, 429]
    assert len(provider.conversations) == 2


# --- F6: Undo takes back exactly what the proposal added ---


def two_needs(seen: Seen) -> list[dict[str, Any]]:
    r = refs(seen)
    return [
        op("add_relation", **{"from": r["web"], "type": "depends_on", "to": r["postgres"]}),
        op("add_relation", **{"from": r["web"], "type": "depends_on", "to": r["nas"]}),
    ]


@pytest.mark.parametrize("provider", [answering(two_needs)])
def test_undo_takes_back_two_relations_of_one_kind(
    client: TestClient, provider: ScriptedProvider
) -> None:
    _add(client, name="web", type="service", zone="homeserver")
    proposal = _propose(client, "web needs postgres and the nas")
    assert client.post(f"/api/v1/proposals/{proposal['id']}/apply").status_code == 200
    assert _hand(client)["web"]["depends_on"] == ["demo/postgres", "demo/nas"]
    assert client.post(f"/api/v1/proposals/{proposal['id']}/undo").status_code == 200
    assert _hand(client)["web"]["depends_on"] == []


@pytest.mark.parametrize(
    "provider",
    [
        answering(
            lambda seen: [
                op(
                    "add_relation",
                    **{"from": refs(seen)["vm1"], "type": "runs_on", "to": refs(seen)["nas"]},
                )
            ]
        )
    ],
)
def test_an_existing_runs_on_is_not_replaced(
    client: TestClient, provider: ScriptedProvider
) -> None:
    _add(client, name="pve", type="host")
    _add(client, name="vm1", type="vm", runs_on="pve")
    (operation,) = _propose(client, "vm1 actually runs on the nas")["operations"]
    assert not operation["accepted"]
    assert operation["reason"] == "'vm1' already runs on another resource"


@pytest.mark.parametrize(
    "provider",
    [answering(lambda seen: [op("add_resource", name="pve", type="host", zone="homeserver")])],
)
def test_undo_keeps_what_changed_since(client: TestClient, provider: ScriptedProvider) -> None:
    proposal = _propose(client, "a host pve")
    assert client.post(f"/api/v1/proposals/{proposal['id']}/apply").status_code == 200
    changed = {
        "name": "pve",
        "type": "host",
        "zone": "homeserver",
        "attributes": {"note": "hand-tuned"},
        "check": {"kind": "tcp", "host": "192.0.2.10", "port": 22},
    }
    assert (
        client.put(f"/api/v1/inventory/manual/{_source(client)}/pve", json=changed).status_code
        == 200
    )

    undone = client.post(f"/api/v1/proposals/{proposal['id']}/undo")

    assert undone.status_code == 200 and undone.json()["kept"] == ["pve"]
    assert _hand(client)["pve"]["attributes"] == {"note": "hand-tuned"}


# --- F7: a scoped operator's Undo names nothing it cannot see ---


@pytest.mark.parametrize(
    "provider",
    [answering(lambda seen: [op("add_resource", name="pve", type="host", zone="homeserver")])],
)
def test_a_scoped_undo_names_no_hidden_resource(
    client: TestClient, provider: ScriptedProvider
) -> None:
    home = _group(client, "home", ["homeserver"])
    _member(client, "otto", "operator", [home])
    _as(client, "otto")
    proposal = _propose(client, "a host pve")
    assert client.post(f"/api/v1/proposals/{proposal['id']}/apply").status_code == 200
    _as_admin(client)
    body = {"name": "secret-payroll-vm", "type": "vm", "zone": "app-vps", "runs_on": "pve"}
    assert client.post("/api/v1/inventory/manual", json={"resource": body}).status_code == 201
    _as(client, "otto")

    undone = client.post(f"/api/v1/proposals/{proposal['id']}/undo")

    assert "secret-payroll-vm" not in undone.text
    assert undone.status_code == 200 and undone.json()["kept"] == ["pve"]  # still needed
    assert "pve" in _hand(client)


# --- F8: malformed answers end as codes, not as errors of the server ---


@pytest.mark.parametrize(
    "provider",
    [
        ScriptedProvider(
            lambda _: Turn(text='{"operations": ' + "[" * 10000 + "]" * 10000 + "}", usage=USAGE)
        )
    ],
)
def test_an_answer_nested_too_deep_is_invalid(
    client: TestClient, provider: ScriptedProvider
) -> None:
    response = client.post("/api/v1/proposals", json={"description": "x"})
    assert response.status_code == 502 and "invalid_output" in response.text


@pytest.mark.parametrize(
    "provider",
    [
        ScriptedProvider(
            lambda _: Turn(
                text='{"operations": [{"op": "add_zone", "name": '
                + "[" * 900
                + "]" * 900
                + '}], "notes": []}',
                usage=USAGE,
            )
        )
    ],
)
def test_a_nested_field_is_refused(client: TestClient, provider: ScriptedProvider) -> None:
    response = client.post("/api/v1/proposals", json={"description": "x"})
    assert response.status_code == 201, response.text
    (operation,) = response.json()["operations"]
    assert not operation["accepted"] and "wrong kind" in operation["reason"]


# --- F9: a scoped operator's preview refuses what applying would refuse ---


@pytest.mark.parametrize(
    "provider",
    [
        answering(
            lambda seen: [
                op("add_zone", name="homeserver"),
                op("add_zone", name="app-vps", parent="homeserver"),
                op("add_resource", name="ups", type="device", zone="homeserver"),
            ]
        )
    ],
)
def test_zones_in_use_are_refused_in_the_preview(
    client: TestClient, provider: ScriptedProvider
) -> None:
    home = _group(client, "home", ["homeserver"])
    _member(client, "otto", "operator", [home])
    _as(client, "otto")
    proposal = _propose(client, "a ups; also put app-vps under homeserver")
    first, second, ups = proposal["operations"]
    assert "exists already" in first["reason"] and "exists already" in second["reason"]
    assert ups["accepted"]
    assert client.post(f"/api/v1/proposals/{proposal['id']}/apply").status_code == 200
    assert "redis" not in _names(client)


@pytest.mark.parametrize(
    "provider", [answering(lambda seen: [op("move_resource", name="pve", zone="basement")])]
)
def test_the_state_alone_stops_a_second_apply(
    client: TestClient, provider: ScriptedProvider, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Without the preview's fingerprint (which also changes after an apply), the
    # proposal's state, moved inside the change's transaction, still lets one through.
    monkeypatch.setattr(routes, "fingerprint", lambda _outcome: "same")
    _add(client, name="pve", type="host", zone="rack")
    proposal = _propose(client, "move pve to the basement")
    with ThreadPoolExecutor(4) as pool:
        codes = list(
            pool.map(
                lambda _: client.post(f"/api/v1/proposals/{proposal['id']}/apply").status_code,
                range(4),
            )
        )
    assert sorted(codes) == [200, 409, 409, 409]


def test_a_scoped_validation_message_naming_hidden_things_is_withheld(client: TestClient) -> None:
    from nexus3d.api.v1.changes import _names_hidden

    _add(client, name="secret-payroll-vm", type="vm", zone="app-vps")
    _add(client, name="pve", type="host", zone="homeserver")
    with client.app.state.context.session_factory() as session:  # type: ignore[attr-defined]
        home = frozenset({"homeserver"})
        assert _names_hidden(session, home, "'secret-payroll-vm' refers to unknown resource 'pve'")
        assert _names_hidden(session, home, "zone 'app-vps' is nested in itself")
        assert not _names_hidden(session, home, "'pve' refers to unknown resource 'nas'")
        assert not _names_hidden(session, home, "the name '' is too short")
