"""Single sign-on with OpenID Connect (ADR 0033, second part).

The authorization code flow with PKCE, ``state`` and ``nonce``. Everything about the
provider comes from the operator's settings; the provider's answers are untrusted and
checked: its discovery document must name the configured issuer, ID tokens are
verified against its keys (RS256 or ES256 only), issuer, audience, expiry and nonce.
Only existing accounts are signed in."""

import base64
import hashlib
import json
import secrets
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode, urlsplit

import httpx2 as httpx
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

TIMEOUT_SECONDS = 10.0
MAX_BYTES = 512 * 1024
FLOW_SECONDS = 600
"""How long a sign-in may take at the provider."""
MAX_FLOWS = 1000
LEEWAY_SECONDS = 60
CACHE_SECONDS = 3600
SCOPES = "openid profile email"


class OidcError(Exception):
    """The sign-in failed; ``code`` says how, in words safe to show."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _b64(data: str) -> bytes:
    try:
        return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))
    except (ValueError, TypeError):
        raise OidcError("invalid_token") from None


def _b64int(data: object) -> int:
    if not isinstance(data, str) or not data:
        raise OidcError("invalid_keys")
    return int.from_bytes(_b64(data), "big")


def _https(url: object) -> str:
    if not isinstance(url, str) or len(url) > 500:
        raise OidcError("invalid_provider")
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
        raise OidcError("invalid_provider")
    if any(ord(c) <= 0x20 or ord(c) >= 0x7F for c in url):
        raise OidcError("invalid_provider")
    return url


def public_key(jwk: Mapping[str, Any]) -> tuple[str, Any]:
    """(algorithm, key) for one JSON Web Key: RSA for RS256, P-256 for ES256."""
    kty = jwk.get("kty")
    if kty == "RSA":
        n, e = _b64int(jwk.get("n")), _b64int(jwk.get("e"))
        if n.bit_length() < 2048:
            raise OidcError("invalid_keys")
        return "RS256", rsa.RSAPublicNumbers(e, n).public_key()
    if kty == "EC" and jwk.get("crv") == "P-256":
        x, y = _b64int(jwk.get("x")), _b64int(jwk.get("y"))
        try:
            return "ES256", ec.EllipticCurvePublicNumbers(x, y, ec.SECP256R1()).public_key()
        except ValueError:
            raise OidcError("invalid_keys") from None
    raise OidcError("invalid_keys")


def verify_signature(token: str, keys: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    """The claims of a compact JWS signed with one of ``keys`` (by ``kid``); only RS256
    and ES256, never ``none`` or a shared secret."""
    parts = token.split(".")
    if len(parts) != 3 or len(token) > 16_384:
        raise OidcError("invalid_token")
    try:
        header = json.loads(_b64(parts[0]))
        claims = json.loads(_b64(parts[1]))
    except (ValueError, RecursionError):
        raise OidcError("invalid_token") from None
    if not isinstance(header, dict) or not isinstance(claims, dict):
        raise OidcError("invalid_token")
    alg, kid = header.get("alg"), header.get("kid")
    if alg not in ("RS256", "ES256") or "crit" in header:
        raise OidcError("invalid_token")
    candidates = (
        [keys[kid]]
        if isinstance(kid, str) and kid in keys
        else (list(keys.values()) if kid is None else [])
    )
    signed = f"{parts[0]}.{parts[1]}".encode()
    signature = _b64(parts[2])
    for jwk in candidates:
        try:
            kind, key = public_key(jwk)
        except OidcError:
            continue
        if kind != alg:
            continue
        try:
            if alg == "RS256":
                key.verify(signature, signed, padding.PKCS1v15(), hashes.SHA256())
            else:
                if len(signature) != 64:
                    raise InvalidSignature
                der = encode_dss_signature(
                    int.from_bytes(signature[:32], "big"), int.from_bytes(signature[32:], "big")
                )
                key.verify(der, signed, ec.ECDSA(hashes.SHA256()))
        except InvalidSignature:
            continue
        return claims
    raise OidcError("invalid_signature")


def check_claims(
    claims: Mapping[str, Any], *, issuer: str, client_id: str, nonce: str, now: float
) -> None:
    if claims.get("iss") != issuer:
        raise OidcError("wrong_issuer")
    aud = claims.get("aud")
    audiences = [aud] if isinstance(aud, str) else aud if isinstance(aud, list) else []
    if client_id not in audiences:
        raise OidcError("wrong_audience")
    if len(audiences) > 1 and claims.get("azp") != client_id:
        raise OidcError("wrong_audience")
    exp, iat = claims.get("exp"), claims.get("iat")
    if not isinstance(exp, int | float) or isinstance(exp, bool) or exp < now - LEEWAY_SECONDS:
        raise OidcError("expired")
    if isinstance(iat, int | float) and not isinstance(iat, bool) and iat > now + LEEWAY_SECONDS:
        raise OidcError("invalid_token")
    sent = claims.get("nonce")
    if not isinstance(sent, str) or not secrets.compare_digest(sent, nonce):
        raise OidcError("wrong_nonce")


@dataclass(frozen=True, slots=True)
class Flow:
    nonce: str
    verifier: str
    started: float


@dataclass(frozen=True, slots=True)
class Provider:
    authorization_endpoint: str
    token_endpoint: str
    jwks_uri: str


class OidcClient:
    def __init__(
        self,
        *,
        issuer: str,
        client_id: str,
        client_secret: str,
        redirect_uri: str,
        claim: str,
        http: Callable[[], httpx.AsyncClient] | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.issuer = issuer
        self._client_id = client_id
        self._secret = client_secret
        self.redirect_uri = redirect_uri
        self.claim = claim
        self._http = http or (
            lambda: httpx.AsyncClient(timeout=TIMEOUT_SECONDS, follow_redirects=False)
        )
        self._clock = clock
        self._flows: dict[str, Flow] = {}
        self._lock = threading.Lock()
        self._provider: tuple[float, Provider] | None = None
        self._keys: tuple[float, dict[str, dict[str, Any]]] | None = None

    async def _get_json(self, url: str) -> dict[str, Any]:
        try:
            async with self._http() as http, http.stream("GET", url) as response:
                if response.status_code != 200:
                    raise OidcError("provider_unavailable")
                data = b""
                async for chunk in response.aiter_bytes():
                    data += chunk
                    if len(data) > MAX_BYTES:
                        raise OidcError("provider_unavailable")
        except httpx.HTTPError:
            raise OidcError("provider_unavailable") from None
        try:
            body = json.loads(data)
        except (ValueError, RecursionError):
            raise OidcError("invalid_provider") from None
        if not isinstance(body, dict):
            raise OidcError("invalid_provider")
        return body

    async def provider(self) -> Provider:
        now = self._clock()
        if self._provider and now - self._provider[0] < CACHE_SECONDS:
            return self._provider[1]
        found = await self._get_json(f"{self.issuer.rstrip('/')}/.well-known/openid-configuration")
        if found.get("issuer") != self.issuer:
            raise OidcError("invalid_provider")
        provider = Provider(
            authorization_endpoint=_https(found.get("authorization_endpoint")),
            token_endpoint=_https(found.get("token_endpoint")),
            jwks_uri=_https(found.get("jwks_uri")),
        )
        self._provider = (now, provider)
        return provider

    async def _jwks(self, *, fresh: bool = False) -> dict[str, dict[str, Any]]:
        now = self._clock()
        if self._keys and not fresh and now - self._keys[0] < CACHE_SECONDS:
            return self._keys[1]
        if self._keys and fresh and now - self._keys[0] < 60:
            return self._keys[1]  # at most one refresh a minute
        body = await self._get_json((await self.provider()).jwks_uri)
        listed = body.get("keys")
        if not isinstance(listed, list):
            raise OidcError("invalid_keys")
        keys: dict[str, dict[str, Any]] = {}
        for i, jwk in enumerate(listed[:50]):
            if isinstance(jwk, dict) and jwk.get("use", "sig") == "sig":
                kid = jwk.get("kid")
                keys[kid if isinstance(kid, str) else f"#{i}"] = jwk
        self._keys = (now, keys)
        return keys

    async def start(self) -> tuple[str, str]:
        """(the provider's address to send the browser to, the state)."""
        provider = await self.provider()
        state = secrets.token_urlsafe(32)
        flow = Flow(nonce=secrets.token_urlsafe(32), verifier=secrets.token_urlsafe(48),
                    started=self._clock())  # fmt: skip
        with self._lock:
            self._expire()
            if len(self._flows) >= MAX_FLOWS:
                raise OidcError("busy")
            self._flows[state] = flow
        challenge = base64.urlsafe_b64encode(hashlib.sha256(flow.verifier.encode()).digest())
        query = urlencode({
            "response_type": "code",
            "client_id": self._client_id,
            "redirect_uri": self.redirect_uri,
            "scope": SCOPES,
            "state": state,
            "nonce": flow.nonce,
            "code_challenge": challenge.decode().rstrip("="),
            "code_challenge_method": "S256",
        })  # fmt: skip
        separator = "&" if "?" in provider.authorization_endpoint else "?"
        return f"{provider.authorization_endpoint}{separator}{query}", state

    def _expire(self) -> None:
        now = self._clock()
        for key in [k for k, f in self._flows.items() if now - f.started > FLOW_SECONDS]:
            del self._flows[key]

    def _take(self, state: str) -> Flow:
        with self._lock:
            self._expire()
            flow = self._flows.pop(state, None)  # once
        if flow is None:
            raise OidcError("expired_flow")
        return flow

    async def finish(self, *, state: str, cookie_state: str | None, code: str) -> str:
        """The account name the provider vouches for, after every check."""
        if not cookie_state or not secrets.compare_digest(state, cookie_state):
            raise OidcError("wrong_browser")
        flow = self._take(state)
        if not code or len(code) > 2048:
            raise OidcError("invalid_answer")
        provider = await self.provider()
        try:
            async with self._http() as http:
                response = await http.post(
                    provider.token_endpoint,
                    data={
                        "grant_type": "authorization_code",
                        "code": code,
                        "redirect_uri": self.redirect_uri,
                        "code_verifier": flow.verifier,
                    },
                    auth=(self._client_id, self._secret),
                    headers={"Accept": "application/json"},
                )
        except httpx.HTTPError:
            raise OidcError("provider_unavailable") from None
        if response.status_code != 200 or len(response.content) > MAX_BYTES:
            raise OidcError("token_refused")
        try:
            body = response.json()
        except ValueError:
            raise OidcError("invalid_answer") from None
        token = body.get("id_token") if isinstance(body, dict) else None
        if not isinstance(token, str):
            raise OidcError("invalid_answer")
        try:
            claims = verify_signature(token, await self._jwks())
        except OidcError as exc:
            if exc.code != "invalid_signature":
                raise
            claims = verify_signature(token, await self._jwks(fresh=True))  # keys rotated
        check_claims(claims, issuer=self.issuer, client_id=self._client_id,
                     nonce=flow.nonce, now=self._clock())  # fmt: skip
        name = claims.get(self.claim)
        if not isinstance(name, str):
            raise OidcError("no_account_name")
        return name
