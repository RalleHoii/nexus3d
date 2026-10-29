"""Single sign-on (ADR 0033): the token and flow checks against a fake provider."""

import asyncio
import json
import time

import pytest

from nexus3d.auth.oidc import OidcClient, OidcError, check_claims, verify_signature
from tests.oidc_fake import CLIENT_ID, CLIENT_SECRET, ISSUER, FakeProvider, b64

REDIRECT = "https://nexus.example/api/v1/auth/oidc/callback"


def _client(fake: FakeProvider) -> OidcClient:
    return OidcClient(
        issuer=ISSUER,
        client_id=CLIENT_ID,
        client_secret=CLIENT_SECRET,
        redirect_uri=REDIRECT,
        claim="preferred_username",
        http=fake.client,
    )


def _sign_in(fake: FakeProvider, client: OidcClient) -> str:
    url, state = asyncio.run(client.start())
    code = fake.authorize(url)
    return asyncio.run(client.finish(state=state, cookie_state=state, code=code))


def test_a_full_sign_in_with_rs256_and_es256() -> None:
    fake = FakeProvider()
    client = _client(fake)
    assert _sign_in(fake, client) == "otto"
    fake.alg = "ES256"
    assert _sign_in(fake, client) == "otto"


def test_state_is_once_and_bound_to_the_browser() -> None:
    fake = FakeProvider()
    client = _client(fake)
    url, state = asyncio.run(client.start())
    code = fake.authorize(url)
    with pytest.raises(OidcError, match="wrong_browser"):
        asyncio.run(client.finish(state=state, cookie_state="other", code=code))
    with pytest.raises(OidcError, match="wrong_browser"):
        asyncio.run(client.finish(state=state, cookie_state=None, code=code))
    assert asyncio.run(client.finish(state=state, cookie_state=state, code=code)) == "otto"
    with pytest.raises(OidcError, match="expired_flow"):
        asyncio.run(client.finish(state=state, cookie_state=state, code=code))


@pytest.mark.parametrize("tamper", ["none", "hs256", "other_key", "wrong_kid_alg", "garbage"])
def test_forged_tokens_are_refused(tamper: str) -> None:
    fake = FakeProvider()
    now = int(time.time())
    claims = {
        "iss": ISSUER,
        "aud": CLIENT_ID,
        "exp": now + 60,
        "nonce": "n",
        "preferred_username": "admin",
    }
    keys = {k["kid"]: k for k in fake.jwks()["keys"]}
    if tamper == "none":
        token = fake.sign(claims, alg="none")
    elif tamper == "hs256":
        token = fake.sign(claims, alg="HS256")
    elif tamper == "other_key":
        token = FakeProvider().sign(claims)
    elif tamper == "wrong_kid_alg":
        token = fake.sign(claims, alg="RS256", kid="k2")  # an RSA signature under the EC key
    else:
        token = "a.b"
    with pytest.raises(OidcError):
        verify_signature(token, keys)


def test_a_payload_changed_after_signing_is_refused() -> None:
    fake = FakeProvider()
    keys = {k["kid"]: k for k in fake.jwks()["keys"]}
    token = fake.sign({"preferred_username": "otto"})
    head, _, sig = token.split(".")
    forged = f"{head}.{b64(json.dumps({'preferred_username': 'admin'}).encode())}.{sig}"
    with pytest.raises(OidcError, match="invalid_signature"):
        verify_signature(forged, keys)


@pytest.mark.parametrize(
    ("change", "code"),
    [({"iss": "https://evil.example"}, "wrong_issuer"), ({"aud": "other"}, "wrong_audience"),
     ({"aud": [CLIENT_ID, "other"]}, "wrong_audience"), ({"exp": 1}, "expired"),
     ({"nonce": "x"}, "wrong_nonce"), ({"exp": "soon"}, "expired")],
)  # fmt: skip
def test_claims_are_checked(change: dict[str, object], code: str) -> None:
    now = time.time()
    claims = {"iss": ISSUER, "aud": CLIENT_ID, "exp": now + 60, "nonce": "n", **change}
    with pytest.raises(OidcError, match=code):
        check_claims(claims, issuer=ISSUER, client_id=CLIENT_ID, nonce="n", now=now)


def test_a_provider_that_names_another_issuer_is_refused() -> None:
    fake = FakeProvider()
    fake.issuer_in_discovery = "https://evil.example"
    with pytest.raises(OidcError, match="invalid_provider"):
        asyncio.run(_client(fake).start())


def test_the_token_request_carries_pkce_and_the_secret_only_in_basic_auth() -> None:
    fake = FakeProvider()
    client = _client(fake)
    _sign_in(fake, client)
    token = next(r for r in fake.requests if r.method == "POST")
    assert b"code_verifier=" in token.content and CLIENT_SECRET.encode() not in token.content
    start = next(iter(fake.codes.values()), None)
    assert start is None  # the code was used up
