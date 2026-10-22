"""Secrets at rest (ADR 0022)."""

import sqlite3
import stat
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from nexus3d.db import create_db_engine, run_migrations
from nexus3d.domain.clock import SystemClock
from nexus3d.main import create_app
from nexus3d.settings import Settings
from nexus3d.vault import KEY_FILE, SecretKeyError, Vault, load_vault, new_key, parse_key
from tests.support import SETUP_TOKEN, sign_in

KEY = "fake-provider-key-for-tests-0123456789"


def _vault(text: str | None = None, old: tuple[str, ...] = ()) -> Vault:
    return Vault(parse_key(text or new_key()), [parse_key(k) for k in old])


def test_a_sealed_secret_opens_only_with_its_key_and_name() -> None:
    vault = _vault()
    sealed = vault.seal("assistant_api_key", KEY)

    assert sealed.startswith("enc:v1:") and KEY not in sealed
    assert vault.open("assistant_api_key", sealed) == KEY
    assert vault.open("totp:someone", sealed) is None  # bound to its place
    assert _vault().open("assistant_api_key", sealed) is None  # another key
    assert vault.seal("assistant_api_key", KEY) != sealed  # a fresh nonce every time


def test_rotation_seals_again_with_the_new_key() -> None:
    old_key = new_key()
    sealed = _vault(old_key).seal("x", KEY)
    rotated = _vault(new_key(), old=(old_key,))

    again = rotated.reseal("x", sealed)

    assert again is not None and rotated.is_current(again) and rotated.open("x", again) == KEY
    assert rotated.reseal("x", again) is None
    plain = rotated.reseal("x", "plain text of an older version")
    assert plain is not None and rotated.open("x", plain) == "plain text of an older version"


@pytest.mark.parametrize("bad", ["", "not base64 !", "c2hvcnQ="])
def test_a_bad_key_is_refused(bad: str) -> None:
    with pytest.raises(SecretKeyError):
        parse_key(bad)


def test_without_a_key_a_key_file_is_created_next_to_the_database(tmp_path: Path) -> None:
    url = f"sqlite:///{tmp_path / 'data' / 'n.db'}"
    first = load_vault(None, None, None, url)
    path = tmp_path / "data" / KEY_FILE

    assert path.exists() and stat.S_IMODE(path.stat().st_mode) == 0o600
    sealed = first.seal("x", KEY)
    assert load_vault(None, None, None, url).open("x", sealed) == KEY
    assert load_vault(new_key(), None, None, url).open("x", sealed) is None  # the variable wins


def _settings(tmp_path: Path, **extra: object) -> Settings:
    return Settings.model_validate(
        {
            "database_url": f"sqlite:///{tmp_path / 'n.db'}",
            "sync_interval_seconds": 3600,
            "setup_token": SETUP_TOKEN,
            "demo": False,
        }
        | extra
    )


def _stored(tmp_path: Path) -> str:
    con = sqlite3.connect(tmp_path / "n.db")
    try:
        (value,) = con.execute(
            "select value from app_settings where key = 'assistant_api_key'"
        ).fetchone()
    finally:
        con.close()
    return str(value)


def _set_key(client: TestClient) -> None:
    body = {"provider": "anthropic", "api_key": KEY}
    assert client.put("/api/v1/settings/assistant", json=body).status_code == 200


def test_the_api_key_is_stored_sealed_and_still_used(tmp_path: Path) -> None:
    with TestClient(create_app(_settings(tmp_path), SystemClock())) as client:
        sign_in(client)
        _set_key(client)
        assert client.get("/api/v1/diagnoses/assistant").json()["enabled"] is True

    assert _stored(tmp_path).startswith("enc:v1:") and KEY not in _stored(tmp_path)


def test_a_plain_key_of_an_older_version_is_sealed_at_start(tmp_path: Path) -> None:
    engine = create_db_engine(f"sqlite:///{tmp_path / 'n.db'}")
    run_migrations(engine)
    engine.dispose()
    con = sqlite3.connect(tmp_path / "n.db")
    con.execute(
        "insert into app_settings (key, value, updated_at) values "
        "('assistant_api_key', ?, '2026-01-01 00:00:00.000000')",
        (KEY,),
    )
    con.execute(
        "insert into app_settings (key, value, updated_at) values ('preferences', ?, "
        "'2026-01-01 00:00:00.000000')",
        ('{"assistant": {"provider": "anthropic"}}',),
    )
    con.commit()
    con.close()

    with TestClient(create_app(_settings(tmp_path), SystemClock())) as client:
        sign_in(client)
        assert client.get("/api/v1/diagnoses/assistant").json()["enabled"] is True

    assert _stored(tmp_path).startswith("enc:v1:")


def test_keys_rotate_and_a_wrong_key_does_not_stop_the_start(tmp_path: Path) -> None:
    first, second = new_key(), new_key()
    with TestClient(create_app(_settings(tmp_path, secret_key=first), SystemClock())) as client:
        sign_in(client)
        _set_key(client)
    sealed_first = _stored(tmp_path)

    rotated = _settings(tmp_path, secret_key=second, secret_key_old=first)
    with TestClient(create_app(rotated, SystemClock())) as client:
        sign_in(client)
        assert client.get("/api/v1/diagnoses/assistant").json()["enabled"] is True
    assert _stored(tmp_path) != sealed_first

    with TestClient(create_app(_settings(tmp_path, secret_key=second), SystemClock())) as client:
        sign_in(client)
        assert client.get("/api/v1/diagnoses/assistant").json()["enabled"] is True

    wrong = _settings(tmp_path, secret_key=new_key())
    with TestClient(create_app(wrong, SystemClock())) as client:
        sign_in(client)
        assert client.get("/api/v1/diagnoses/assistant").json()["enabled"] is False
