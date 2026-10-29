"""A fake OpenID provider for tests: its own keys, discovery, JWKS and token endpoint,
answered through an httpx MockTransport (nothing leaves the process)."""

import base64
import hashlib
import json
import time
from typing import Any
from urllib.parse import parse_qs

import httpx2 as httpx
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

ISSUER = "https://id.example.org/realms/home"
CLIENT_ID = "nexus3d"
CLIENT_SECRET = "client-secret-0000"


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _int(value: int) -> str:
    return b64(value.to_bytes((value.bit_length() + 7) // 8, "big"))


class FakeProvider:
    def __init__(self) -> None:
        self.rsa = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.ec = ec.generate_private_key(ec.SECP256R1())
        self.claims: dict[str, Any] = {"preferred_username": "otto"}
        self.alg = "RS256"
        self.kid = "k1"
        self.issuer_in_discovery = ISSUER
        self.requests: list[httpx.Request] = []
        self.codes: dict[str, dict[str, str]] = {}
        self.token_override: str | None = None

    def jwks(self) -> dict[str, Any]:
        n = self.rsa.public_key().public_numbers()
        e = self.ec.public_key().public_numbers()
        return {
            "keys": [
                {"kty": "RSA", "kid": "k1", "use": "sig", "n": _int(n.n), "e": _int(n.e)},
                {"kty": "EC", "kid": "k2", "use": "sig", "crv": "P-256",
                 "x": b64(e.x.to_bytes(32, "big")), "y": b64(e.y.to_bytes(32, "big"))},
            ]
        }  # fmt: skip

    def sign(self, claims: dict[str, Any], alg: str | None = None, kid: str | None = None) -> str:
        alg = alg or self.alg
        header = {"alg": alg, "typ": "JWT", "kid": kid or ("k2" if alg == "ES256" else self.kid)}
        signed = f"{b64(json.dumps(header).encode())}.{b64(json.dumps(claims).encode())}"
        if alg == "RS256":
            signature = self.rsa.sign(signed.encode(), padding.PKCS1v15(), hashes.SHA256())
        elif alg == "ES256":
            r, s = decode_dss_signature(self.ec.sign(signed.encode(), ec.ECDSA(hashes.SHA256())))
            signature = r.to_bytes(32, "big") + s.to_bytes(32, "big")
        else:
            signature = b""
        return f"{signed}.{b64(signature)}"

    def authorize(self, url: str) -> str:
        """What the provider does after the person signs in: a code for this request."""
        query = parse_qs(url.split("?", 1)[1])
        code = f"code-{len(self.codes)}"
        self.codes[code] = {k: v[0] for k, v in query.items()}
        return code

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        url = str(request.url)
        if url == f"{ISSUER}/.well-known/openid-configuration":
            return httpx.Response(200, json={
                "issuer": self.issuer_in_discovery,
                "authorization_endpoint": f"{ISSUER}/protocol/openid-connect/auth",
                "token_endpoint": f"{ISSUER}/protocol/openid-connect/token",
                "jwks_uri": f"{ISSUER}/protocol/openid-connect/certs",
            })  # fmt: skip
        if url == f"{ISSUER}/protocol/openid-connect/certs":
            return httpx.Response(200, json=self.jwks())
        if url == f"{ISSUER}/protocol/openid-connect/token" and request.method == "POST":
            form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
            auth = request.headers.get("authorization", "")
            expected = base64.b64encode(f"{CLIENT_ID}:{CLIENT_SECRET}".encode()).decode()
            asked = self.codes.pop(form.get("code", ""), None)
            if auth != f"Basic {expected}" or asked is None:
                return httpx.Response(400, json={"error": "invalid_grant"})
            challenge = b64(hashlib.sha256(form.get("code_verifier", "").encode()).digest())
            if (
                challenge != asked["code_challenge"]
                or form.get("redirect_uri") != asked["redirect_uri"]
            ):
                return httpx.Response(400, json={"error": "invalid_grant"})
            now = int(time.time())
            claims = {"iss": ISSUER, "aud": CLIENT_ID, "sub": "u1", "iat": now,
                      "exp": now + 300, "nonce": asked["nonce"], **self.claims}  # fmt: skip
            token = self.token_override or self.sign(claims)
            return httpx.Response(
                200, json={"id_token": token, "access_token": "a", "token_type": "Bearer"}
            )
        return httpx.Response(404)

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self.handler))
