"""Shared test helpers."""

from datetime import UTC, datetime

from fastapi.testclient import TestClient

from nexus3d.settings import Settings

START = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)
SETUP_TOKEN = "test-setup-token-0123456789"
ADMIN = ("admin", "correct horse battery staple")


def make_settings(database_url: str, **overrides: object) -> Settings:
    values: dict[str, object] = {
        "database_url": database_url,
        "demo": True,
        "sync_interval_seconds": 3600,
        "setup_token": SETUP_TOKEN,
        "backup_interval_hours": 0,  # tests that copy ask for it
        # Test servers (mail, webhooks, models, sites) listen on 127.0.0.1; the egress
        # rules themselves are tested with this off (test_egress.py).
        "egress_loopback": True,
    }
    return Settings.model_validate(values | overrides)


def sign_in(client: TestClient) -> None:
    """Create the admin account (first time) or log in, and send CSRF headers from now on."""
    username, password = ADMIN
    if client.get("/api/v1/auth/session").json()["setup_required"]:
        body = {"token": SETUP_TOKEN, "username": username, "password": password}
        response = client.post("/api/v1/auth/setup", json=body)
    else:
        response = client.post(
            "/api/v1/auth/login", json={"username": username, "password": password}
        )
    assert response.status_code == 200, response.text
    client.headers["X-CSRF-Token"] = response.json()["csrf_token"]
