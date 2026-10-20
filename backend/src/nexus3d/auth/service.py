"""Password hashing, sessions, first-run setup and login throttling."""

import hashlib
import hmac
import secrets
import time
from collections import defaultdict, deque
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

_hasher = PasswordHasher()  # argon2id with library defaults
# Verified against when the user does not exist, so timing does not reveal usernames.
_DUMMY_HASH = _hasher.hash(secrets.token_urlsafe(16))


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def hash_password(password: str) -> str:
    return _hasher.hash(password)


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
        _hasher.verify(user.password_hash if user else _DUMMY_HASH, password)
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


class SetupToken:
    """One-time token for creating the first account. It is printed to the server
    log at start-up (or preset via configuration), so only someone with access to
    the server can claim a fresh installation."""

    def __init__(self, preset: str | None = None) -> None:
        self.value: str | None = preset or secrets.token_urlsafe(24)

    def consume(self, candidate: str) -> bool:
        if self.value is None or not tokens_match(self.value, candidate):
            return False
        self.value = None
        return True


class LoginThrottle:
    """At most ``limit`` failed logins per key within ``window`` seconds."""

    def __init__(self, limit: int = 5, window: float = 300) -> None:
        self.limit = limit
        self.window = window
        self._failures: dict[str, deque[float]] = defaultdict(deque)

    def _prune(self, key: str, now: float) -> deque[float]:
        attempts = self._failures[key]
        while attempts and now - attempts[0] > self.window:
            attempts.popleft()
        return attempts

    def retry_after(self, key: str) -> int | None:
        now = time.monotonic()
        attempts = self._prune(key, now)
        if len(attempts) < self.limit:
            return None
        return max(1, int(self.window - (now - attempts[0])))

    def failed(self, key: str) -> None:
        self._failures[key].append(time.monotonic())

    def succeeded(self, key: str) -> None:
        self._failures.pop(key, None)
