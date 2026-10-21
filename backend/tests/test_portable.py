"""Export and import of the configuration (ADR 0016)."""

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient

from nexus3d import cli
from nexus3d.domain.clock import FixedClock
from nexus3d.main import create_app
from nexus3d.settings import Settings, get_settings
from tests.support import SETUP_TOKEN, make_settings, sign_in

KEY = "fake-provider-key-for-tests-9876543210"
WEBSITES = {
    "kind": "probe",
    "name": "websites",
    "endpoints": [{"name": "a", "url": "http://127.0.0.1:9/"}],
}
HOMELAB = {
    "kind": "manual",
    "name": "homelab",
    "zone": "home",
    "resources": [
        {
            "name": "router",
            "type": "device",
            "check": {"kind": "tcp", "host": "192.0.2.1", "port": 443},
        },
        {
            "name": "nas",
            "type": "host",
            "attributes": {"location": "basement"},
            "depends_on": ["router"],
        },
    ],
}
DOCKER = {"kind": "docker", "name": "server", "url": "http://socket-proxy:2375"}


def _settings(url: str, **extra: object) -> Settings:
    base: dict[str, object] = {
        "database_url": url,
        "sync_interval_seconds": 3600,
        "setup_token": SETUP_TOKEN,
    }
    return Settings.model_validate(base | extra)


@pytest.fixture
def instance(tmp_path: Path, clock: FixedClock) -> Iterator[TestClient]:
    with TestClient(create_app(_settings(f"sqlite:///{tmp_path / 'a.db'}"), clock)) as client:
        sign_in(client)
        yield client


@pytest.fixture
def other(tmp_path: Path, clock: FixedClock) -> Iterator[TestClient]:
    with TestClient(create_app(_settings(f"sqlite:///{tmp_path / 'b.db'}"), clock)) as client:
        sign_in(client)
        yield client


def _configure(client: TestClient) -> None:
    assert (
        client.put(
            "/api/v1/settings/sources", json={"sources": [WEBSITES, HOMELAB, DOCKER]}
        ).status_code
        == 200
    )
    client.put("/api/v1/settings/demo", json={"enabled": False})
    client.put("/api/v1/settings/proxy", json={"behind_proxy": True})
    body = {
        "provider": "openai-compatible",
        "base_url": "http://192.0.2.10/v1",
        "model": "m",
        "api_key": KEY,
    }
    assert client.put("/api/v1/settings/assistant", json=body).status_code == 200


def _export(client: TestClient) -> str:
    response = client.get("/api/v1/settings/export")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/yaml")
    assert "attachment" in response.headers["content-disposition"]
    return response.text


def test_export_and_import_carry_the_configuration_but_no_secret(
    instance: TestClient, other: TestClient
) -> None:
    _configure(instance)

    text = _export(instance)

    assert KEY not in text
    assert text.startswith("# Nexus3d configuration")
    document = yaml.safe_load(text)
    assert document["version"] == 1
    assert [s["name"] for s in document["sources"]] == ["websites", "homelab", "server"]

    response = other.post("/api/v1/settings/import", json={"content": text, "mode": "replace"})
    assert response.status_code == 200, response.text
    imported = response.json()
    original = instance.get("/api/v1/settings").json()
    assert imported["sources"] == original["sources"]
    assert imported["demo"] == original["demo"]
    assert imported["proxy"]["behind_proxy"] is True
    assert imported["assistant"]["provider"] == "openai-compatible"
    assert imported["assistant"]["api_key_set"] is False  # entered again on purpose
    assert imported["onboarding_done"] is True
    audit = [i["detail"] for i in other.get("/api/v1/audit").json()["items"]]
    assert any(d.startswith("configuration imported (replace): +3 ~0 -0 sources") for d in audit)


def test_export_is_audited(instance: TestClient) -> None:
    _export(instance)

    audit = [i["detail"] for i in instance.get("/api/v1/audit").json()["items"]]
    assert "configuration exported" in audit


def test_preview_shows_merge_and_replace_differently(instance: TestClient) -> None:
    instance.put("/api/v1/settings/sources", json={"sources": [WEBSITES, DOCKER]})
    changed = {**WEBSITES, "endpoints": [{"name": "b", "url": "http://127.0.0.1:9/b"}]}
    content = yaml.safe_dump({"version": 1, "sources": [changed, HOMELAB]})

    merge = instance.post("/api/v1/settings/import/preview", json={"content": content}).json()
    replace = instance.post(
        "/api/v1/settings/import/preview", json={"content": content, "mode": "replace"}
    ).json()

    assert (merge["added"], merge["changed"], merge["removed"]) == (["homelab"], ["websites"], [])
    assert replace["removed"] == ["server"]
    assert replace["settings"] == []  # the document has no settings and none differ
    # the preview changed nothing
    assert [s["name"] for s in instance.get("/api/v1/settings").json()["sources"]] == [
        "websites",
        "server",
    ]


@pytest.mark.parametrize(
    ("content", "reason"),
    [
        ("a: &x [1]\nb: *x", "aliases"),
        ("sources: [{kind: docker, name: d, url: 'unix:///var/run/docker.sock'}]", "proxy"),
        ("version: 2\nsources: []", "version"),
        (
            "sources: [{kind: manual, name: m, resources: "
            "[{name: a, type: host, depends_on: [zz]}]}]",
            "unknown resource",
        ),
        (
            "sources: [{kind: probe, name: demo, endpoints: [{name: a, url: 'http://x.example'}]}]",
            "demo",
        ),
        ("- just\n- a list", "mapping"),
        ("settings: {assistant: {provider: openai-compatible}}\nsources: []", "base URL"),
    ],
)
def test_bad_documents_change_nothing(instance: TestClient, content: str, reason: str) -> None:
    instance.put("/api/v1/settings/sources", json={"sources": [WEBSITES]})

    preview = instance.post("/api/v1/settings/import/preview", json={"content": content}).json()
    response = instance.post(
        "/api/v1/settings/import", json={"content": content, "mode": "replace"}
    )

    assert preview["valid"] is False
    assert reason in " ".join(preview["errors"])
    assert response.status_code == 422
    assert [s["name"] for s in instance.get("/api/v1/settings").json()["sources"]] == ["websites"]


def test_import_keeps_the_key_only_for_the_same_provider_and_address(instance: TestClient) -> None:
    _configure(instance)
    same = _export(instance)

    instance.post("/api/v1/settings/import", json={"content": same})
    assert instance.get("/api/v1/settings").json()["assistant"]["api_key_set"] is True

    moved = same.replace("http://192.0.2.10/v1", "http://198.51.100.20/v1")
    instance.post("/api/v1/settings/import", json={"content": moved})
    assert instance.get("/api/v1/settings").json()["assistant"]["api_key_set"] is False


def test_settings_fixed_by_the_operator_are_not_imported(
    database_url: str, clock: FixedClock
) -> None:
    with TestClient(create_app(make_settings(database_url), clock)) as client:  # NEXUS3D_DEMO set
        sign_in(client)
        content = "version: 1\nsettings: {demo: false}\nsources: []"
        preview = client.post("/api/v1/settings/import/preview", json={"content": content}).json()
        assert preview["notes"] == ["demo: fixed by the server, not changed"]
        client.post("/api/v1/settings/import", json={"content": content})
        assert client.get("/api/v1/settings").json()["demo"]["enabled"] is True


def test_the_command_line_exports_and_imports(
    instance: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    _configure(instance)
    text = _export(instance)
    source = tmp_path / "config.yaml"
    source.write_text(text)
    target = tmp_path / "target.db"
    monkeypatch.setenv("NEXUS3D_DATABASE_URL", f"sqlite:///{target}")
    get_settings.cache_clear()
    try:
        assert cli.main(["import", str(source), "--dry-run"]) == 0
        assert "dry run: nothing changed" in capsys.readouterr().out
        assert cli.main(["export"]) == 0
        assert yaml.safe_load(capsys.readouterr().out)["sources"] == []

        assert cli.main(["import", str(source), "--replace"]) == 0
        out = capsys.readouterr().out
        assert "   add  source homelab" in out
        assert cli.main(["export", "-o", str(tmp_path / "again.yaml")]) == 0
        again = yaml.safe_load((tmp_path / "again.yaml").read_text())
        assert again["sources"] == yaml.safe_load(text)["sources"]

        bad = tmp_path / "bad.yaml"
        bad.write_text("a: &x 1\nb: *x")
        assert cli.main(["import", str(bad)]) == 2
        assert "aliases" in capsys.readouterr().err
    finally:
        get_settings.cache_clear()
