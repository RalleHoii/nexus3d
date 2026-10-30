"""Secrets at rest (ADR 0022): the AI provider's key, TOTP secrets and later channel
tokens are encrypted with AES-256-GCM before they are stored.

A sealed value reads ``enc:v1:<key id>:<nonce>:<ciphertext>``; the name of the row
or field it belongs to is bound as associated data, so a value cannot be moved to
another place. Values without the prefix are plain text from an older version and
are sealed at the next start.
"""

import base64
import binascii
import hashlib
import logging
import os
from collections.abc import Sequence
from pathlib import Path
from urllib.parse import urlsplit

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

log = logging.getLogger(__name__)

PREFIX = "enc:v1:"
KEY_BYTES = 32
KEY_FILE = "secret.key"


class SecretKeyError(ValueError):
    """A configured key is not 32 bytes of base64."""


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def parse_key(text: str) -> bytes:
    """32 bytes, written in base64 (standard or URL-safe, padding optional)."""
    cleaned = text.strip().replace("+", "-").replace("/", "_")
    try:
        key = _unb64(cleaned)
    except (binascii.Error, ValueError):
        raise SecretKeyError("the secret key must be base64") from None
    if len(key) != KEY_BYTES:
        raise SecretKeyError(
            f"the secret key must be {KEY_BYTES} bytes (base64 of 32 random bytes)"
        )
    return key


def new_key() -> str:
    return _b64(os.urandom(KEY_BYTES))


def key_id(key: bytes) -> str:
    return hashlib.sha256(b"nexus3d-vault|" + key).hexdigest()[:8]


class Vault:
    def __init__(self, key: bytes, old: Sequence[bytes] = ()) -> None:
        if len(key) != KEY_BYTES or any(len(k) != KEY_BYTES for k in old):
            raise SecretKeyError(f"keys must be {KEY_BYTES} bytes")
        self.key_id = key_id(key)
        self._current = AESGCM(key)
        self._keys = {key_id(k): AESGCM(k) for k in old} | {self.key_id: self._current}

    def seal(self, name: str, plaintext: str) -> str:
        nonce = os.urandom(12)
        sealed = self._current.encrypt(nonce, plaintext.encode(), name.encode())
        return f"{PREFIX}{self.key_id}:{_b64(nonce)}:{_b64(sealed)}"

    def open_sealed(self, name: str, value: str) -> str | None:
        """Like ``open``, but only what this vault sealed: never plain text (for values
        a browser brings back, such as the single sign-on flow cookie)."""
        return self.open(name, value) if value.startswith(PREFIX) else None

    def open(self, name: str, value: str) -> str | None:
        """The plain text; None when no configured key opens it (never the reason why
        in detail: the value is not logged)."""
        if not value.startswith(PREFIX):
            return value  # plain text from a version before ADR 0022
        try:
            kid, nonce, sealed = value[len(PREFIX) :].split(":")
            aead = self._keys.get(kid)
            if aead is None:
                log.warning(
                    "secret %s was sealed with an unknown key (%s); treated as missing", name, kid
                )
                return None
            return aead.decrypt(_unb64(nonce), _unb64(sealed), name.encode()).decode()
        except (ValueError, InvalidTag, binascii.Error, UnicodeDecodeError):
            log.warning("secret %s cannot be opened; treated as missing", name)
            return None

    def is_current(self, value: str) -> bool:
        return value.startswith(f"{PREFIX}{self.key_id}:")

    def reseal(self, name: str, value: str) -> str | None:
        """``value`` sealed with the current key, or None if it already is or cannot be
        opened (then it stays as it is)."""
        if self.is_current(value):
            return None
        plaintext = self.open(name, value)
        return None if plaintext is None else self.seal(name, plaintext)


def _database_dir(database_url: str) -> Path | None:
    parts = urlsplit(database_url)
    if not parts.scheme.startswith("sqlite"):
        return None
    path = database_url.split("///", 1)[1] if "///" in database_url else ""
    if not path or path == ":memory:" or path.startswith("file::memory"):
        return None
    return Path(path).parent


def load_vault(key: str | None, key_file: Path | None, old: str | None, database_url: str) -> Vault:
    """The vault of this installation: the key from the environment, a file, or a key
    file created next to the database on first start."""
    previous = [parse_key(k) for k in (old or "").split(",") if k.strip()]
    if key:
        return Vault(parse_key(key), previous)
    if key_file is not None:
        return Vault(parse_key(key_file.read_text(encoding="utf-8")), previous)
    directory = _database_dir(database_url)
    if directory is None:
        log.warning("no secret key configured and no database file: secrets last until restart")
        return Vault(os.urandom(KEY_BYTES), previous)
    path = directory / KEY_FILE
    if not path.exists():
        directory.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(new_key() + "\n")
        log.warning(
            "created the secret key %s; keep a copy apart from the database, or set "
            "NEXUS3D_SECRET_KEY (ADR 0022)",
            path,
        )
    return Vault(parse_key(path.read_text(encoding="utf-8")), previous)
