"""Nexus3d watching itself (phase 2 plan §9.3): health, the stalled sync as an alert,
and metrics for Prometheus."""

import dataclasses
from collections.abc import Iterator
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from nexus3d import __version__
from nexus3d.domain.clock import FixedClock
from nexus3d.main import create_app
from tests.smtp_sink import SmtpSink
from tests.support import make_settings, sign_in
from tests.test_alerts import _email, _rule, _subjects, _tick

TOKEN = "metrics-token-for-tests"


@pytest.fixture
def client(database_url: str, clock: FixedClock) -> Iterator[TestClient]:
    settings = make_settings(
        database_url, sync_interval_seconds=60, alert_interval_seconds=300, metrics_token=TOKEN
    )
    with TestClient(create_app(settings, clock)) as c:
        sign_in(c)
        yield c


def _stall(clock: FixedClock) -> None:
    """Five minutes and a second without a round (4 rounds of 60 s, at least 5 min)."""
    clock.set(clock.now() + timedelta(seconds=301))


def test_health_reports_ok_and_version(client: TestClient) -> None:
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "version": __version__,
        "checks": {"database": "ok", "sync": "ok"},
    }


def test_a_stalled_sync_degrades_health_and_raises_an_alert(
    client: TestClient, clock: FixedClock
) -> None:
    sink = SmtpSink().run_in_thread()
    channel = _email(client, sink)
    _rule(
        client, [channel], name="console", trigger="source", scope={"kind": "all"}, delay_seconds=0
    )
    _tick(client)
    assert _subjects(sink) == []

    _stall(clock)

    assert client.get("/api/v1/health").json()["checks"] == {"database": "ok", "sync": "stalled"}
    assert client.get("/api/v1/health").json()["status"] == "degraded"
    _tick(client)
    assert any("has not read its sources for 5 minutes" in s for s in _subjects(sink))


def test_a_database_that_cannot_be_read_fails_the_health_check(client: TestClient) -> None:
    def broken() -> object:
        raise OperationalError("SELECT 1", {}, Exception("disk I/O error"))

    app = client.app
    context = app.state.context  # type: ignore[attr-defined]
    app.state.context = dataclasses.replace(context, session_factory=broken)  # type: ignore[attr-defined]
    try:
        response = client.get("/api/v1/health")
        # The session cannot be checked without the database: details with the token.
        detailed = client.get("/api/v1/health", headers={"Authorization": f"Bearer {TOKEN}"})
    finally:
        app.state.context = context  # type: ignore[attr-defined]
    assert response.status_code == 503
    assert response.json() == {"status": "failed"}
    assert detailed.status_code == 503
    assert detailed.json()["checks"]["database"] == "failed"


def test_metrics_need_their_token(client: TestClient, clock: FixedClock) -> None:
    assert client.get("/api/v1/metrics").status_code == 401
    assert (
        client.get("/api/v1/metrics", headers={"Authorization": "Bearer guess"}).status_code == 401
    )
    response = client.get("/api/v1/metrics", headers={"Authorization": f"Bearer {TOKEN}"})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain; version=0.0.4")
    text = response.text
    assert f'nexus3d_info{{version="{__version__}"}} 1' in text
    assert 'nexus3d_source_up{source="demo"} 1' in text
    assert 'nexus3d_resources{status="healthy"}' in text
    assert "nexus3d_incidents_open " in text and "nexus3d_agents_connected 0" in text
    assert "nexus3d_sync_stalled 0" in text
    _stall(clock)
    stalled = client.get("/api/v1/metrics", headers={"Authorization": f"Bearer {TOKEN}"}).text
    assert "nexus3d_sync_stalled 1" in stalled


def test_without_a_token_there_are_no_metrics(database_url: str, clock: FixedClock) -> None:
    with TestClient(create_app(make_settings(database_url), clock)) as client:
        assert client.get("/api/v1/metrics").status_code == 404
