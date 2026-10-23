"""Database copies set in the console: how often, how many, where; a copy now; the
copies, which are not downloaded through the console."""

import stat
from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from nexus3d.domain.clock import FixedClock
from nexus3d.main import create_app
from nexus3d.settings import Settings
from tests.support import make_settings, sign_in


def _settings(database_url: str, **pinned: object) -> Settings:
    """Settings without the test default that fixes the copies, unless asked."""
    values = make_settings(database_url).model_dump(
        exclude={"backup_interval_hours", "backup_keep", "backup_dir"}
    )
    return Settings.model_validate({**{k: v for k, v in values.items() if v is not None}, **pinned})


@pytest.fixture
def client(database_url: str, clock: FixedClock) -> Iterator[TestClient]:
    with TestClient(create_app(_settings(database_url), clock)) as c:
        sign_in(c)
        yield c


def test_the_console_shows_the_database_and_how_it_is_copied(
    client: TestClient, tmp_path: Path
) -> None:
    status = client.get("/api/v1/backups").json()
    assert status["available"] and status["database"].endswith(".db")
    assert status["interval_hours"] == 24 and status["keep"] == 7 and not status["pinned"]
    assert status["directory"] == str(Path(status["database"]).parent / "backups")
    assert status["intervals"] == [0, 6, 12, 24, 48, 168]


def test_how_often_how_many_and_where_are_set_in_the_console(
    client: TestClient, tmp_path: Path
) -> None:
    folder = tmp_path / "offsite" / "nexus3d"
    body = {"interval_hours": 6, "keep": 3, "directory": str(folder)}
    response = client.put("/api/v1/backups/settings", json=body)
    assert response.status_code == 200, response.text
    status = response.json()
    assert (status["interval_hours"], status["keep"], status["directory"]) == (6, 3, str(folder))
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    service = client.app.state.context.backups  # type: ignore[attr-defined]
    assert (service.interval_hours, service.keep, service.directory) == (6, 3, folder)

    for _ in range(4):
        assert client.post("/api/v1/backups").status_code == 201
        clock = client.app.state.context.clock  # type: ignore[attr-defined]
        clock.set(clock.now() + timedelta(hours=1))
    copies = client.get("/api/v1/backups").json()["copies"]
    assert len(copies) == 3 and all(c["name"].startswith("nexus3d-") for c in copies)
    assert copies[0]["at"] > copies[-1]["at"]  # newest first

    # Back to the default folder; off.
    body = {"interval_hours": 0, "keep": 3, "directory": ""}
    status = client.put("/api/v1/backups/settings", json=body).json()
    assert status["interval_hours"] == 0
    assert status["directory"] == str(Path(status["database"]).parent / "backups")
    assert not service.due()


@pytest.mark.parametrize(
    ("directory", "reason"),
    [
        ("backups", "absolute"),
        ("/data/../etc", "absolute"),
        ("/", "root"),
        ("/proc/nexus3d", "cannot be written"),
    ],
)
def test_a_folder_that_cannot_hold_copies_is_refused(
    client: TestClient, directory: str, reason: str
) -> None:
    response = client.put(
        "/api/v1/backups/settings", json={"interval_hours": 24, "keep": 7, "directory": directory}
    )
    assert response.status_code == 422 and reason in response.text


def test_a_copy_is_made_now_and_never_downloaded(client: TestClient) -> None:
    # A copy holds every password hash: it stays in its folder.
    created = client.post("/api/v1/backups")
    assert created.status_code == 201
    name = created.json()["copies"][0]["name"]
    assert client.get(f"/api/v1/backups/{name}").status_code in (404, 405)
    details = [e["detail"] for e in client.get("/api/v1/audit").json()["items"]]
    assert f"database copied: {name}" in details


def test_the_operator_can_fix_the_copies(
    database_url: str, clock: FixedClock, tmp_path: Path
) -> None:
    settings = _settings(database_url, backup_interval_hours=12, backup_dir=str(tmp_path / "fixed"))
    with TestClient(create_app(settings, clock)) as client:
        sign_in(client)
        status = client.get("/api/v1/backups").json()
        assert status["pinned"] and status["interval_hours"] == 12
        assert status["directory"] == str(tmp_path / "fixed")
        body = {"interval_hours": 6, "keep": 3, "directory": None}
        assert client.put("/api/v1/backups/settings", json=body).status_code == 409


def test_interval_and_count_travel_with_an_export_the_folder_does_not(
    client: TestClient, tmp_path: Path
) -> None:
    body = {"interval_hours": 48, "keep": 14, "directory": str(tmp_path / "here")}
    assert client.put("/api/v1/backups/settings", json=body).status_code == 200
    exported = client.get("/api/v1/settings/export").text
    assert "interval_hours: 48" in exported and "keep: 14" in exported
    assert str(tmp_path / "here") not in exported
