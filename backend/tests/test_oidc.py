"""Single sign-on (ADR 0033): the token and flow checks against a fake provider."""

import asyncio
import json
import os
import time
from urllib.parse import parse_qs, urlsplit

import pytest

from nexus3d.auth.oidc import OIDC_FLOW, OidcClient, OidcError, check_claims, verify_signature
from nexus3d.vault import Vault
from tests.oidc_fake import CLIENT_ID, CLIENT_SECRET, ISSUER, FakeProvider, b64

REDIRECT = "https://nexus.example/api/v1/auth/oidc/callback"


def _client(fake: FakeProvider) -> OidcClient:
    vault = Vault(os.urandom(32))
    return OidcClient(
        issuer=ISSUER,
        client_id=CLIENT_ID,
        client_secret=CLIENT_SECRET,
        redirect_uri=REDIRECT,
        seal=lambda text: vault.seal(OIDC_FLOW, text),
        unseal=lambda value: vault.open_sealed(OIDC_FLOW, value),
        http=fake.client,
    )


def _sign_in(fake: FakeProvider, client: OidcClient) -> str:
    url, cookie = asyncio.run(client.start())
    code = fake.authorize(url)
    state = parse_qs(urlsplit(url).query)["state"][0]
    flow = client.flow(state=state, cookie=cookie)
    return asyncio.run(client.finish(flow, code)).subject


def test_a_full_sign_in_with_rs256_and_es256() -> None:
    fake = FakeProvider()
    client = _client(fake)
    assert _sign_in(fake, client) == "u1"  # the provider's stable subject, not a name
    fake.alg = "ES256"
    assert _sign_in(fake, client) == "u1"


def test_the_flow_is_this_browsers_sealed_and_recent() -> None:
    fake = FakeProvider()
    client = _client(fake)
    url, cookie = asyncio.run(client.start())
    state = parse_qs(urlsplit(url).query)["state"][0]
    for bad in (None, "", "garbage", cookie[:-4] + "AAAA"):
        with pytest.raises(OidcError, match="wrong_browser"):
            client.flow(state=state, cookie=bad)
    # Review: the vault's open() passes plain text through; a forged plain flow is refused.
    forged = json.dumps({"s": state, "n": "n", "v": "v", "t": time.time(), "l": None})
    with pytest.raises(OidcError, match="wrong_browser"):
        client.flow(state=state, cookie=forged)
    with pytest.raises(OidcError, match="wrong_browser"):
        client.flow(state="other", cookie=cookie)
    assert client.flow(state=state, cookie=cookie).state == state
    later = _client(fake)
    later._unseal = client._unseal
    later._clock = lambda: time.time() + 3600
    with pytest.raises(OidcError, match="expired_flow"):
        later.flow(state=state, cookie=cookie)


def test_starting_keeps_nothing_on_the_server() -> None:
    """Review: a stranger could fill a table of flows and stop everyone's sign-in."""
    fake = FakeProvider()
    client = _client(fake)
    for _ in range(2000):
        asyncio.run(client.start())
    assert not any(isinstance(v, dict) and len(v) > 10 for v in vars(client).values())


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
    assert token.url.path.endswith("/token")
    assert b"code_verifier=" in token.content and CLIENT_SECRET.encode() not in token.content
    start = next(iter(fake.codes.values()), None)
    assert start is None  # the code was used up
