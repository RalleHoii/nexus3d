"""Web push (ADR 0034): messages encrypted for one browser (RFC 8291, aes128gcm per RFC
8188) and signed for the push service with VAPID (RFC 8292). Built on
``cryptography``; nothing but the push service's address of a subscription is ever
contacted, and only addresses of the known push services are accepted."""

import base64
import json
import os
import struct
import time
from dataclasses import dataclass
from urllib.parse import urlsplit

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

RECORD_SIZE = 4096
MAX_PAYLOAD = 3000
PUSH_HOSTS = (
    "fcm.googleapis.com",
    "updates.push.services.mozilla.com",
    "push.services.mozilla.com",
    "web.push.apple.com",
)
PUSH_SUFFIXES = (".push.apple.com", ".notify.windows.com")
"""Where browsers' push services live (Chrome/Edge via FCM, Firefox, Safari, Windows)."""


class PushError(ValueError):
    pass


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def unb64(text: str) -> bytes:
    try:
        return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    except (ValueError, TypeError):
        raise PushError("not base64url") from None


def check_endpoint(url: str) -> str:
    """A subscription's address: https at a known push service, nothing else (the
    console must not be made to post to any address a browser claims)."""
    if len(url) > 1000 or any(ord(c) <= 0x20 or ord(c) >= 0x7F for c in url):
        raise PushError("not a push service address")
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    try:
        port = parts.port
    except ValueError:  # ":abc", ":99999"
        raise PushError("not a push service address") from None
    if parts.scheme != "https" or parts.username or parts.password or port not in (None, 443):
        raise PushError("not a push service address")
    if host not in PUSH_HOSTS and not host.endswith(PUSH_SUFFIXES):
        raise PushError("not a push service address")
    return url


def check_keys(p256dh: str, auth: str) -> tuple[bytes, bytes]:
    public = unb64(p256dh)
    secret = unb64(auth)
    if len(public) != 65 or public[0] != 4 or len(secret) != 16:
        raise PushError("not a browser's push keys")
    try:
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), public)
    except ValueError:
        raise PushError("not a browser's push keys") from None
    return public, secret


def _hkdf(salt: bytes, ikm: bytes, info: bytes, length: int) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=length, salt=salt, info=info).derive(ikm)


def encrypt(payload: bytes, ua_public: bytes, auth_secret: bytes, *, salt: bytes | None = None,
            server_key: ec.EllipticCurvePrivateKey | None = None) -> bytes:  # fmt: skip
    """The body of a push message for one browser (RFC 8291 §3, one record)."""
    if len(payload) > MAX_PAYLOAD:
        raise PushError("message too long")
    server_key = server_key or ec.generate_private_key(ec.SECP256R1())
    salt = salt or os.urandom(16)
    as_public = server_key.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    ua_key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_public)
    shared = server_key.exchange(ec.ECDH(), ua_key)
    ikm = _hkdf(auth_secret, shared, b"WebPush: info\x00" + ua_public + as_public, 32)
    cek = _hkdf(salt, ikm, b"Content-Encoding: aes128gcm\x00", 16)
    nonce = _hkdf(salt, ikm, b"Content-Encoding: nonce\x00", 12)
    ciphertext = AESGCM(cek).encrypt(nonce, payload + b"\x02", None)
    return salt + struct.pack("!IB", RECORD_SIZE, len(as_public)) + as_public + ciphertext


def decrypt(body: bytes, ua_private: ec.EllipticCurvePrivateKey, auth_secret: bytes) -> bytes:
    """What a browser does with ``encrypt``'s output (for tests)."""
    salt, (_rs, idlen) = body[:16], struct.unpack("!IB", body[16:21])
    as_public = body[21 : 21 + idlen]
    ciphertext = body[21 + idlen :]
    ua_public = ua_private.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    as_key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), as_public)
    shared = ua_private.exchange(ec.ECDH(), as_key)
    ikm = _hkdf(auth_secret, shared, b"WebPush: info\x00" + ua_public + as_public, 32)
    cek = _hkdf(salt, ikm, b"Content-Encoding: aes128gcm\x00", 16)
    nonce = _hkdf(salt, ikm, b"Content-Encoding: nonce\x00", 12)
    plain = AESGCM(cek).decrypt(nonce, ciphertext, None)
    return plain.rstrip(b"\x00")[:-1]


@dataclass(frozen=True, slots=True)
class Vapid:
    """The console's own key for push services (RFC 8292)."""

    key: ec.EllipticCurvePrivateKey

    @classmethod
    def generate(cls) -> "Vapid":
        return cls(ec.generate_private_key(ec.SECP256R1()))

    @classmethod
    def from_pem(cls, pem: str) -> "Vapid":
        key = serialization.load_pem_private_key(pem.encode(), password=None)
        if not isinstance(key, ec.EllipticCurvePrivateKey):
            raise PushError("not a VAPID key")
        return cls(key)

    def pem(self) -> str:
        return self.key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ).decode()

    @property
    def public(self) -> str:
        return b64(self.key.public_key().public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
        ))  # fmt: skip

    def header(self, endpoint: str, subject: str, now: float | None = None) -> str:
        """``Authorization: vapid t=<JWT>, k=<public key>`` for one push service."""
        parts = urlsplit(endpoint)
        claims = {"aud": f"{parts.scheme}://{parts.netloc}",
                  "exp": int((now or time.time()) + 12 * 3600), "sub": subject}  # fmt: skip
        head = b64(json.dumps({"typ": "JWT", "alg": "ES256"}).encode())
        body = b64(json.dumps(claims).encode())
        r, s = decode_dss_signature(
            self.key.sign(f"{head}.{body}".encode(), ec.ECDSA(hashes.SHA256()))
        )
        token = f"{head}.{body}.{b64(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}"
        return f"vapid t={token}, k={self.public}"
