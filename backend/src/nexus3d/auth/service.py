"""Password hashing, sessions, first-run setup and login throttling."""

import hashlib
import hmac
import secrets
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from nexus3d.auth.models import SessionRow, UserRow

SESSION_LIFETIME = timedelta(days=7)
MIN_PASSWORD_LENGTH = 12
USERNAME_PATTERN = r"^[a-zA-Z0-9_.-]{3,64}$"

_hasher = PasswordHasher()  # argon2id with library defaults (64 MiB per hash)
# Verified against when the user does not exist, so timing does not reveal usernames.
_DUMMY_HASH = _hasher.hash(secrets.token_urlsafe(16))
# Bounds memory and worker threads spent on hashing, whoever sends the requests.
_HASH_SLOTS = threading.BoundedSemaphore(2)


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def hash_password(password: str) -> str:
    with _HASH_SLOTS:
        return _hasher.hash(password)


def _verify(password_hash: str, password: str) -> None:
    with _HASH_SLOTS:
        _hasher.verify(password_hash, password)


def has_users(session: Session) -> bool:
    return (session.scalar(select(func.count()).select_from(UserRow)) or 0) > 0


def create_user(session: Session, username: str, password: str, now: datetime) -> UserRow:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"password must have at least {MIN_PASSWORD_LENGTH} characters")
    user = UserRow(username=username, password_hash=hash_password(password), created_at=now)
    session.add(user)
    session.flush()
    return user


def authenticate(session: Session, username: str, password: str) -> UserRow | None:
    user = session.scalar(select(UserRow).where(UserRow.username == username))
    try:
        _verify(user.password_hash if user else _DUMMY_HASH, password)
    except (VerificationError, InvalidHashError):
        return None
    if user is None:
        return None
    if _hasher.check_needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
    return user


@dataclass(frozen=True, slots=True)
class NewSession:
    token: str
    """Goes into the cookie; only its hash is stored."""
    csrf_token: str
    expires_at: datetime


def start_session(session: Session, user: UserRow, now: datetime) -> NewSession:
    token = secrets.token_urlsafe(32)
    csrf = secrets.token_urlsafe(32)
    expires = now + SESSION_LIFETIME
    session.add(
        SessionRow(
            token_hash=_digest(token),
            user_id=user.id,
            csrf_token=csrf,
            created_at=now,
            expires_at=expires,
        )
    )
    user.last_login_at = now
    session.execute(delete(SessionRow).where(SessionRow.expires_at < now))
    return NewSession(token=token, csrf_token=csrf, expires_at=expires)


def resolve_session(
    session: Session, token: str, now: datetime
) -> tuple[UserRow, SessionRow] | None:
    row = session.get(SessionRow, _digest(token))
    if row is None or row.expires_at <= now:
        return None
    user = session.get(UserRow, row.user_id)
    return (user, row) if user else None


def end_session(session: Session, token: str) -> None:
    session.execute(delete(SessionRow).where(SessionRow.token_hash == _digest(token)))


def tokens_match(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode(), b.encode())


SETUP_WINDOW_SECONDS = 15 * 60


class SetupToken:
    """Guards the creation of the first account (ADR 0015).

    For ``window_seconds`` after start-up the first visitor may create it without a
    token, like the setup screens of other self-hosted apps. After that, and always
    when the operator presets a token, only the one-time token works: it is printed to
    the server log, so only someone with access to the server can read it.
    """

    def __init__(
        self,
        preset: str | None = None,
        *,
        window_seconds: float = SETUP_WINDOW_SECONDS,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self.value: str | None = preset or secrets.token_urlsafe(24)
        self._monotonic = monotonic
        self._open_until = None if preset else monotonic() + window_seconds
        self._lock = threading.Lock()

    def open_seconds(self) -> int:
        """Seconds the setup stays open without a token; 0 when a token is required."""
        if self.value is None or self._open_until is None:
            return 0
        return max(0, int(self._open_until - self._monotonic()))

    def consume(self, candidate: str | None) -> bool:
        """Claim the setup, once: with the token, or without one while the window is open."""
        with self._lock:
            if self.value is None:
                return False
            if candidate is not None and tokens_match(self.value, candidate):
                self.value = None
                return True
            if candidate is None and self.open_seconds() > 0:
                self.value = None
                return True
            return False

    def restore(self, value: str) -> None:
        """Give back a claim whose account could not be created (``value``: the token
        before ``consume``)."""
        with self._lock:
            if self.value is None:
                self.value = value


class LoginThrottle:
    """At most ``limit`` attempts per key within ``window`` seconds; success resets a key.

    An attempt is counted before the password is checked, so parallel requests
    cannot get past the limit while earlier ones are still being verified.
    """

    _SWEEP_AT = 10_000

    def __init__(self, limit: int = 5, window: float = 300) -> None:
        self.limit = limit
        self.window = window
        self._attempts: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def _recent(self, key: str, now: float) -> deque[float]:
        attempts = self._attempts.get(key) or deque()
        while attempts and now - attempts[0] > self.window:
            attempts.popleft()
        return attempts

    def attempt(self, key: str, limit: int | None = None) -> int | None:
        """Count an attempt; seconds to wait instead if the key is over its limit."""
        limit = self.limit if limit is None else limit
        now = time.monotonic()
        with self._lock:
            if len(self._attempts) > self._SWEEP_AT:
                self._attempts = {k: a for k in self._attempts if (a := self._recent(k, now))}
            attempts = self._recent(key, now)
            if len(attempts) >= limit:
                return max(1, int(self.window - (now - attempts[0])))
            attempts.append(now)
            self._attempts[key] = attempts
            return None

    def succeeded(self, key: str) -> None:
        with self._lock:
            self._attempts.pop(key, None)
