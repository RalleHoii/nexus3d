"""Second factors: TOTP, recovery codes, passkeys and their enforcement (ADR 0021)."""

import base64
import hashlib
import json
import sqlite3
import struct
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import cbor2
import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

from nexus3d import cli
from nexus3d.auth import mfa
from nexus3d.domain.clock import FixedClock
from nexus3d.main import create_app
from nexus3d.vault import new_key
from tests.support import ADMIN, make_settings, sign_in

PASSWORD = ADMIN[1]
OTHER_PASSWORD = "a long and unusual passphrase 42"


@pytest.fixture
def client(database_url: str, clock: FixedClock) -> Iterator[TestClient]:
    with TestClient(create_app(make_settings(database_url), clock)) as c:
        sign_in(c)
        yield c


def _tick(clock: FixedClock, seconds: int = 30) -> None:
    clock.set(clock.now() + timedelta(seconds=seconds))


def _code(secret: str, clock: FixedClock) -> str:
    return mfa.totp(secret, mfa.time_step(clock.now()))


def _enable_totp(client: TestClient, clock: FixedClock) -> tuple[str, list[str]]:
    setup = client.post("/api/v1/account/totp/setup")
    assert setup.status_code == 200, setup.text
    secret: str = setup.json()["secret"]
    enabled = client.post("/api/v1/account/totp/enable", json={"code": _code(secret, clock)})
    assert enabled.status_code == 200, enabled.text
    codes: list[str] = enabled.json()["codes"]
    return secret, codes


def _login(client: TestClient, username: str = ADMIN[0], password: str = PASSWORD) -> Any:
    client.cookies.clear()
    client.headers.pop("X-CSRF-Token", None)
    response = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert response.status_code == 200, response.text
    body = response.json()
    client.headers["X-CSRF-Token"] = body["csrf_token"]
    return body


def _finish(client: TestClient, **body: str) -> Any:
    response = client.post("/api/v1/auth/mfa", json=body)
    if response.status_code == 200:
        client.headers["X-CSRF-Token"] = response.json()["csrf_token"]
    return response


def _audit_details(client: TestClient) -> list[str]:
    return [e["detail"] or "" for e in client.get("/api/v1/audit?limit=500").json()["items"]]


# --- TOTP arithmetic (RFC 6238, appendix B, SHA-1) ---

RFC_SECRET = base64.b32encode(b"12345678901234567890").decode()


@pytest.mark.parametrize(
    ("seconds", "expected"),
    [(59, "287082"), (1111111109, "081804"), (1234567890, "005924"), (2000000000, "279037")],
)
def test_totp_matches_the_rfc_6238_vectors(seconds: int, expected: str) -> None:
    now = datetime.fromtimestamp(seconds, UTC)
    assert mfa.totp(RFC_SECRET, mfa.time_step(now)) == expected


def test_a_code_counts_once_and_only_near_its_time() -> None:
    now = datetime.fromtimestamp(1234567890, UTC)
    step = mfa.time_step(now)
    current = mfa.totp(RFC_SECRET, step)
    assert mfa.match_totp(RFC_SECRET, current, now, None) == step
    assert mfa.match_totp(RFC_SECRET, current, now, step) is None  # replay
    before = mfa.totp(RFC_SECRET, step - 1)
    assert mfa.match_totp(RFC_SECRET, before, now, None) == step - 1  # one step of drift
    assert mfa.match_totp(RFC_SECRET, mfa.totp(RFC_SECRET, step - 2), now, None) is None
    assert mfa.match_totp(RFC_SECRET, mfa.totp(RFC_SECRET, step + 2), now, None) is None
    assert mfa.match_totp(RFC_SECRET, "12345a", now, None) is None
    assert mfa.match_totp(RFC_SECRET, f"{current[:3]} {current[3:]}", now, None) == step


def test_the_otpauth_link_names_issuer_and_account() -> None:
    uri = mfa.otpauth_uri("ABC", "anna lee")
    assert uri.startswith("otpauth://totp/Nexus3d%3Aanna%20lee?")
    assert "secret=ABC" in uri and "issuer=Nexus3d" in uri


# --- TOTP sign-in ---


def test_totp_turns_on_only_with_a_matching_code(client: TestClient, clock: FixedClock) -> None:
    setup = client.post("/api/v1/account/totp/setup").json()
    assert setup["uri"].startswith("otpauth://totp/")
    wrong = client.post("/api/v1/account/totp/enable", json={"code": "000000"})
    if wrong.status_code != 422:  # one in a million: the wrong code is right
        pytest.skip("random secret matched 000000")
    factors = client.get("/api/v1/account/second-factors").json()
    assert factors["totp"] is False
    enabled = client.post(
        "/api/v1/account/totp/enable", json={"code": _code(setup["secret"], clock)}
    )
    assert enabled.status_code == 200
    codes = enabled.json()["codes"]
    assert len(codes) == 10 and len(set(codes)) == 10
    factors = client.get("/api/v1/account/second-factors").json()
    assert factors["totp"] is True and factors["recovery_codes_left"] == 10
    again = client.post("/api/v1/account/totp/setup")
    assert again.status_code == 409  # a running TOTP is not replaced unnoticed


def test_the_secret_is_stored_sealed(
    client: TestClient, clock: FixedClock, database_url: str
) -> None:
    secret, _ = _enable_totp(client, clock)
    path = database_url.removeprefix("sqlite:///")
    with sqlite3.connect(path) as db:
        stored = db.execute("SELECT totp_secret FROM users").fetchone()[0]
    assert stored.startswith("enc:v1:") and secret not in stored


def test_sign_in_waits_for_the_second_factor(client: TestClient, clock: FixedClock) -> None:
    secret, _ = _enable_totp(client, clock)
    body = _login(client)
    assert body["authenticated"] is False and body["pending_second_factor"] is True
    assert body["role"] is None
    # The pending session opens nothing but the second step and signing out.
    for path in ("/api/v1/topology", "/api/v1/account", "/api/v1/account/second-factors"):
        assert client.get(path).status_code == 401, path
    assert client.post("/api/v1/account/totp/setup").status_code == 401
    session = client.get("/api/v1/auth/session").json()
    assert session["authenticated"] is False and session["pending_second_factor"] is True

    # The code that turned TOTP on was used already.
    assert _finish(client, code=_code(secret, clock)).status_code == 401
    pending_cookie = client.cookies.get("nexus3d_session")
    _tick(clock)
    done = _finish(client, code=_code(secret, clock))
    assert done.status_code == 200, done.text
    assert done.json()["authenticated"] is True and done.json()["role"] == "admin"
    assert client.cookies.get("nexus3d_session") != pending_cookie  # a new token
    assert client.get("/api/v1/topology").status_code == 200
    assert _finish(client, code=_code(secret, clock)).status_code == 409

    # The token of the pending session is gone. Only that token is sent: a cookie set
    # without the server's domain is a second cookie (httpx2 2.18), not a replacement.
    client.cookies.clear()
    client.cookies.set("nexus3d_session", pending_cookie or "")
    assert client.get("/api/v1/auth/session").json()["authenticated"] is False


def test_wrong_codes_are_audited_and_throttled(client: TestClient, clock: FixedClock) -> None:
    secret, _ = _enable_totp(client, clock)
    _login(client)
    good = _code(secret, clock)
    wrong = "000000" if good != "000000" else "111111"
    for _ in range(5):
        assert _finish(client, code=wrong).status_code == 401
    blocked = _finish(client, code=good)
    assert blocked.status_code == 429 and "Retry-After" in blocked.headers
    # A new sign-in does not reset the count of the account.
    _login(client)
    assert _finish(client, code=good).status_code == 429


def test_a_pending_sign_in_expires_after_five_minutes(
    client: TestClient, clock: FixedClock
) -> None:
    secret, _ = _enable_totp(client, clock)
    _login(client)
    _tick(clock, 5 * 60 + 1)
    assert _finish(client, code=_code(secret, clock)).status_code == 401
    assert client.get("/api/v1/auth/session").json()["pending_second_factor"] is False


def test_the_audit_shows_how_one_signed_in(client: TestClient, clock: FixedClock) -> None:
    secret, codes = _enable_totp(client, clock)
    _login(client)
    assert _finish(client, code="999999" if _code(secret, clock) != "999999" else "000001")
    _tick(clock)
    assert _finish(client, code=_code(secret, clock)).status_code == 200
    details = _audit_details(client)
    assert any("signed in with a code from the app" in d for d in details)
    assert any("a code from the app refused" in d for d in details)
    assert any("second factor due" in d for d in details)
    joined = " ".join(details)
    assert secret not in joined and not any(c in joined for c in codes)


def test_a_recovery_code_works_once(client: TestClient, clock: FixedClock) -> None:
    _, codes = _enable_totp(client, clock)
    _login(client)
    assert _finish(client, recovery_code=codes[0].lower()).status_code == 200
    assert client.get("/api/v1/account/second-factors").json()["recovery_codes_left"] == 9
    _login(client)
    assert _finish(client, recovery_code=codes[0]).status_code == 401
    assert _finish(client, recovery_code=codes[1].replace("-", "")).status_code == 200


def test_either_a_code_or_a_recovery_code(client: TestClient, clock: FixedClock) -> None:
    secret, codes = _enable_totp(client, clock)
    _login(client)
    assert _finish(client).status_code == 422
    both = _finish(client, code=_code(secret, clock), recovery_code=codes[0])
    assert both.status_code == 422


def test_new_recovery_codes_replace_the_old_ones(client: TestClient, clock: FixedClock) -> None:
    _, old = _enable_totp(client, clock)
    refused = client.post("/api/v1/account/recovery-codes", json={"password": "wrong password"})
    assert refused.status_code == 403
    renewed = client.post("/api/v1/account/recovery-codes", json={"password": PASSWORD})
    assert renewed.status_code == 200
    new = renewed.json()["codes"]
    _login(client)
    assert _finish(client, recovery_code=old[0]).status_code == 401
    assert _finish(client, recovery_code=new[0]).status_code == 200


def test_turning_totp_off_needs_password_and_code(client: TestClient, clock: FixedClock) -> None:
    secret, _ = _enable_totp(client, clock)
    _tick(clock)
    code = _code(secret, clock)
    body = {"password": "wrong password", "code": code}
    assert client.post("/api/v1/account/totp/disable", json=body).status_code == 403
    wrong_code = "000000" if code != "000000" else "111111"
    body = {"password": PASSWORD, "code": wrong_code}
    assert client.post("/api/v1/account/totp/disable", json=body).status_code == 403
    body = {"password": PASSWORD, "code": code}
    assert client.post("/api/v1/account/totp/disable", json=body).status_code == 204
    factors = client.get("/api/v1/account/second-factors").json()
    assert factors["totp"] is False and factors["recovery_codes_left"] == 0
    assert _login(client)["authenticated"] is True


def test_logout_works_while_the_second_factor_is_due(client: TestClient, clock: FixedClock) -> None:
    _enable_totp(client, clock)
    _login(client)
    assert client.post("/api/v1/auth/logout").status_code == 200
    assert client.get("/api/v1/auth/session").json()["pending_second_factor"] is False


# --- enforcement for administrators ---


def test_admins_must_set_up_a_second_factor_when_required(
    client: TestClient, clock: FixedClock
) -> None:
    response = client.put("/api/v1/settings/security", json={"require_2fa_admins": True})
    assert response.status_code == 200, response.text
    assert client.get("/api/v1/auth/session").json()["needs_second_factor"] is True
    refused = client.get("/api/v1/topology")
    assert refused.status_code == 403 and "second factor" in refused.json()["detail"]
    assert client.get("/api/v1/account").json()["needs_second_factor"] is True
    assert client.get("/api/v1/account/second-factors").json()["required"] is True

    secret, _ = _enable_totp(client, clock)
    assert client.get("/api/v1/topology").status_code == 200
    assert client.get("/api/v1/auth/session").json()["needs_second_factor"] is False

    # The last second factor cannot be removed while it is required.
    _tick(clock)
    body = {"password": PASSWORD, "code": _code(secret, clock)}
    refused = client.post("/api/v1/account/totp/disable", json=body)
    assert refused.status_code == 409
    assert client.get("/api/v1/account/second-factors").json()["totp"] is True


def test_the_operator_can_pin_the_requirement(database_url: str, clock: FixedClock) -> None:
    settings = make_settings(database_url, require_2fa_admins=True)
    with TestClient(create_app(settings, clock)) as c:
        sign_in(c)
        assert c.get("/api/v1/topology").status_code == 403
        body = {"require_2fa_admins": False}
        assert c.put("/api/v1/settings/security", json=body).status_code == 403
        assert c.get("/api/v1/settings").status_code == 403
        _enable_totp(c, clock)
        view = c.get("/api/v1/settings").json()
        assert view["require_2fa_admins"] is True and view["require_2fa_pinned"] is True
        assert c.put("/api/v1/settings/security", json=body).status_code == 409


def test_the_requirement_does_not_apply_to_other_roles(
    client: TestClient, clock: FixedClock
) -> None:
    _invite(client, "vera", "viewer")
    client.put("/api/v1/settings/security", json={"require_2fa_admins": True})
    _login(client, "vera", OTHER_PASSWORD)
    assert client.get("/api/v1/auth/session").json()["needs_second_factor"] is False
    assert client.get("/api/v1/zones").status_code == 200


def _invite(client: TestClient, username: str, role: str) -> str:
    response = client.post("/api/v1/invitations", json={"role": role, "group_ids": []})
    assert response.status_code == 201, response.text
    token = response.json()["token"]
    csrf = client.headers.pop("X-CSRF-Token")
    cookies = dict(client.cookies)
    client.cookies.clear()
    body = {"token": token, "username": username, "password": OTHER_PASSWORD}
    accepted = client.post("/api/v1/auth/invitation/accept", json=body)
    assert accepted.status_code == 200, accepted.text
    client.cookies.clear()
    for name, value in cookies.items():
        client.cookies.set(name, value)
    client.headers["X-CSRF-Token"] = csrf
    users = client.get("/api/v1/users").json()
    user_id: str = next(u["id"] for u in users if u["username"] == username)
    return user_id


# --- resets ---


def test_an_admin_resets_the_second_factors_of_another_account(
    client: TestClient, clock: FixedClock
) -> None:
    user_id = _invite(client, "otto", "operator")
    _login(client, "otto", OTHER_PASSWORD)
    _enable_totp(client, clock)
    _login(client, "otto", OTHER_PASSWORD)
    otto_cookie = client.cookies.get("nexus3d_session")
    _login(client)
    assert client.delete(f"/api/v1/users/{user_id}/second-factors").status_code == 204
    client.cookies.set("nexus3d_session", otto_cookie or "")
    assert client.get("/api/v1/auth/session").json()["pending_second_factor"] is False
    assert _login(client, "otto", OTHER_PASSWORD)["authenticated"] is True
    factors = client.get("/api/v1/account/second-factors").json()
    assert factors == {"totp": False, "recovery_codes_left": 0, "passkeys": [], "required": False}


def test_the_command_line_resets_a_locked_out_admin(
    database_url: str, clock: FixedClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    with TestClient(create_app(make_settings(database_url), clock)) as c:
        sign_in(c)
        _enable_totp(c, clock)
    monkeypatch.setenv("NEXUS3D_DATABASE_URL", database_url)
    monkeypatch.setattr(cli, "get_settings", lambda: make_settings(database_url))
    assert cli.main(["reset-2fa", "nobody"]) == 2
    assert cli.main(["reset-2fa", "ADMIN"]) == 0
    with TestClient(create_app(make_settings(database_url), clock)) as c:
        assert _login(c)["authenticated"] is True
        assert any("reset" in d for d in _audit_details(c))


# --- rotation of the secret key ---


def test_totp_secrets_are_sealed_again_when_the_key_rotates(
    database_url: str, clock: FixedClock
) -> None:
    first, second = new_key(), new_key()
    path = database_url.removeprefix("sqlite:///")

    def stored() -> str:
        with sqlite3.connect(path) as db:
            value: str = db.execute("SELECT totp_secret FROM users").fetchone()[0]
        return value

    with TestClient(create_app(make_settings(database_url, secret_key=first), clock)) as c:
        sign_in(c)
        secret, _ = _enable_totp(c, clock)
    before = stored()
    rotated = make_settings(database_url, secret_key=second, secret_key_old=first)
    with TestClient(create_app(rotated, clock)):
        pass
    assert stored() != before
    with TestClient(create_app(make_settings(database_url, secret_key=second), clock)) as c:
        _login(c)
        _tick(clock)
        assert _finish(c, code=_code(secret, clock)).status_code == 200


# --- passkeys, with a software authenticator ---

ORIGIN = "http://testserver"
RP_ID = "testserver"


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


class SoftAuthenticator:
    """Enough of a platform authenticator (ES256, attestation "none") for py_webauthn."""

    def __init__(self, credential_id: bytes = b"soft-credential-0001") -> None:
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.credential_id = credential_id
        self.count = 0

    def _cose(self) -> bytes:
        numbers = self.key.public_key().public_numbers()
        x, y = numbers.x.to_bytes(32, "big"), numbers.y.to_bytes(32, "big")
        return cbor2.dumps({1: 2, 3: -7, -1: 1, -2: x, -3: y})

    def _client_data(self, kind: str, challenge: str, origin: str) -> bytes:
        return json.dumps(
            {"type": kind, "challenge": challenge, "origin": origin, "crossOrigin": False}
        ).encode()

    def create(
        self, options: dict[str, Any], origin: str = ORIGIN, rp_id: str = RP_ID
    ) -> dict[str, Any]:
        client_data = self._client_data("webauthn.create", options["challenge"], origin)
        attested = (
            bytes(16) + struct.pack(">H", len(self.credential_id)) + self.credential_id
        ) + self._cose()
        auth_data = (
            hashlib.sha256(rp_id.encode()).digest()
            + bytes([0x45])  # user present, user verified, attested credential data
            + struct.pack(">I", self.count)
            + attested
        )
        attestation = cbor2.dumps({"fmt": "none", "attStmt": {}, "authData": auth_data})
        return {
            "id": _b64(self.credential_id),
            "rawId": _b64(self.credential_id),
            "type": "public-key",
            "response": {
                "clientDataJSON": _b64(client_data),
                "attestationObject": _b64(attestation),
                "transports": ["internal"],
            },
        }

    def get(
        self, options: dict[str, Any], origin: str = ORIGIN, rp_id: str = RP_ID
    ) -> dict[str, Any]:
        self.count += 1
        client_data = self._client_data("webauthn.get", options["challenge"], origin)
        auth_data = (
            hashlib.sha256(rp_id.encode()).digest() + bytes([0x05]) + struct.pack(">I", self.count)
        )
        signature = self.key.sign(
            auth_data + hashlib.sha256(client_data).digest(), ec.ECDSA(hashes.SHA256())
        )
        return {
            "id": _b64(self.credential_id),
            "rawId": _b64(self.credential_id),
            "type": "public-key",
            "response": {
                "clientDataJSON": _b64(client_data),
                "authenticatorData": _b64(auth_data),
                "signature": _b64(signature),
                "userHandle": None,
            },
        }


def _register(client: TestClient, device: SoftAuthenticator, name: str = "laptop") -> Any:
    options = client.post("/api/v1/account/passkeys/options")
    assert options.status_code == 200, options.text
    body = {"name": name, "credential": device.create(options.json())}
    return client.post("/api/v1/account/passkeys", json=body)


def _passkey_options(client: TestClient) -> dict[str, Any]:
    response = client.post("/api/v1/auth/mfa/passkey/options")
    assert response.status_code == 200, response.text
    options: dict[str, Any] = response.json()
    return options


def _answer(client: TestClient, credential: dict[str, Any]) -> Any:
    response = client.post("/api/v1/auth/mfa/passkey", json={"credential": credential})
    if response.status_code == 200:
        client.headers["X-CSRF-Token"] = response.json()["csrf_token"]
    return response


def test_a_passkey_is_registered_and_signs_in(client: TestClient) -> None:
    device = SoftAuthenticator()
    added = _register(client, device)
    assert added.status_code == 201, added.text
    assert [p["name"] for p in added.json()["passkeys"]] == ["laptop"]

    body = _login(client)
    assert body["pending_second_factor"] is True
    options = _passkey_options(client)
    assert options["rpId"] == RP_ID
    assert [c["id"] for c in options["allowCredentials"]] == [_b64(device.credential_id)]
    assertion = device.get(options)
    done = _answer(client, assertion)
    assert done.status_code == 200, done.text
    assert done.json()["authenticated"] is True
    passkey = client.get("/api/v1/account/second-factors").json()["passkeys"][0]
    assert passkey["last_used_at"] is not None
    assert any("the passkey laptop" in d for d in _audit_details(client))


def test_an_answer_counts_once(client: TestClient) -> None:
    device = SoftAuthenticator()
    _register(client, device)
    _login(client)
    assertion = device.get(_passkey_options(client))
    assert _answer(client, assertion).status_code == 200
    _login(client)
    _passkey_options(client)  # a new challenge: the old answer does not match it
    assert _answer(client, assertion).status_code == 401
    _login(client)
    assert _answer(client, assertion).status_code == 401  # no challenge at all


def test_a_passkey_answer_for_another_site_is_refused(client: TestClient) -> None:
    device = SoftAuthenticator()
    _register(client, device)
    _login(client)
    phished = device.get(_passkey_options(client), origin="https://nexus3d.example.net")
    assert _answer(client, phished).status_code == 401
    _login(client)
    other_rp = device.get(_passkey_options(client), rp_id="example.net")
    assert _answer(client, other_rp).status_code == 401


def test_an_unknown_passkey_is_refused(client: TestClient) -> None:
    _register(client, SoftAuthenticator())
    _login(client)
    stranger = SoftAuthenticator(b"another-credential-02")
    assert _answer(client, stranger.get(_passkey_options(client))).status_code == 401


def test_a_cloned_passkey_is_refused_by_its_counter(client: TestClient) -> None:
    device = SoftAuthenticator()
    _register(client, device)
    _login(client)
    assert _answer(client, device.get(_passkey_options(client))).status_code == 200
    device.count = 0  # a copy that has not seen the last use
    _login(client)
    assert _answer(client, device.get(_passkey_options(client))).status_code == 401


def test_a_registration_needs_its_challenge(client: TestClient) -> None:
    device = SoftAuthenticator()
    options = client.post("/api/v1/account/passkeys/options").json()
    forged = dict(options, challenge=_b64(b"not the challenge of this session"))
    body = {"name": "forged", "credential": device.create(forged)}
    assert client.post("/api/v1/account/passkeys", json=body).status_code == 422
    # The challenge was spent by the failed try.
    body = {"name": "late", "credential": device.create(options)}
    assert client.post("/api/v1/account/passkeys", json=body).status_code == 409
    assert _register(client, device).status_code == 201
    assert _register(client, device).status_code == 409  # the same passkey again


def test_removing_a_passkey_needs_the_password(client: TestClient) -> None:
    added = _register(client, SoftAuthenticator()).json()
    passkey_id = added["passkeys"][0]["id"]
    path = f"/api/v1/account/passkeys/{passkey_id}"
    wrong = client.request("DELETE", path, json={"password": "wrong password"})
    assert wrong.status_code == 403
    assert client.request("DELETE", path, json={"password": PASSWORD}).status_code == 204
    assert client.get("/api/v1/account/second-factors").json()["passkeys"] == []
    assert _login(client)["authenticated"] is True


def test_a_passkey_of_someone_else_cannot_be_removed(client: TestClient) -> None:
    added = _register(client, SoftAuthenticator()).json()
    passkey_id = added["passkeys"][0]["id"]
    _invite(client, "vera", "viewer")
    _login(client, "vera", OTHER_PASSWORD)
    path = f"/api/v1/account/passkeys/{passkey_id}"
    response = client.request("DELETE", path, json={"password": OTHER_PASSWORD})
    assert response.status_code == 404


def test_the_passkey_options_are_only_for_a_pending_sign_in(client: TestClient) -> None:
    _register(client, SoftAuthenticator())
    assert client.post("/api/v1/auth/mfa/passkey/options").status_code == 409
    client.cookies.clear()
    assert client.post("/api/v1/auth/mfa/passkey/options").status_code == 401


def test_the_configured_relying_party_is_used(database_url: str, clock: FixedClock) -> None:
    settings = make_settings(database_url, webauthn_rp_id="nexus3d.example.org")
    with TestClient(create_app(settings, clock)) as c:
        sign_in(c)
        options = c.post("/api/v1/account/passkeys/options").json()
        assert options["rp"]["id"] == "nexus3d.example.org"
        body = {"name": "laptop", "credential": SoftAuthenticator().create(options)}
        assert c.post("/api/v1/account/passkeys", json=body).status_code == 422
