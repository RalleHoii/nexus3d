"""Second factors (ADR 0021): TOTP (RFC 6238), recovery codes, passkeys (WebAuthn).

Codes, secrets and challenges are never logged; TOTP secrets are stored sealed
(ADR 0022), recovery codes as SHA-256 digests.
"""

import base64
import hashlib
import hmac
import secrets
import struct
from datetime import datetime
from typing import Any, cast
from urllib.parse import quote, urlencode

from sqlalchemy import CursorResult, delete, func, or_, select, update
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import set_committed_value

from nexus3d.auth.models import PasskeyRow, RecoveryCodeRow, UserRow
from nexus3d.vault import Vault

STEP_SECONDS = 30
DIGITS = 6
DRIFT_STEPS = 1
"""Codes of the step before and after the current one are accepted too."""
RECOVERY_CODES = 10
ISSUER = "Nexus3d"
_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O, 1/I: easy to type from paper


def has_second_factor(session: Session, user: UserRow) -> bool:
    if user.totp_enabled_at is not None:
        return True
    count = session.scalar(
        select(func.count()).select_from(PasskeyRow).where(PasskeyRow.user_id == user.id)
    )
    return bool(count)


def reset_second_factors(session: Session, user: UserRow) -> None:
    """TOTP, recovery codes and passkeys removed (an administrator's reset)."""
    user.totp_secret = None
    user.totp_enabled_at = None
    user.totp_last_step = None
    session.execute(delete(RecoveryCodeRow).where(RecoveryCodeRow.user_id == user.id))
    session.execute(delete(PasskeyRow).where(PasskeyRow.user_id == user.id))


# --- TOTP ---


def secret_name(user: UserRow) -> str:
    """Where a user's TOTP secret is sealed (bound as associated data)."""
    return f"totp:{user.id}"


def new_totp_secret() -> str:
    """160 random bits in base32, as authenticator apps expect."""
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def totp(secret: str, step: int) -> str:
    key = base64.b32decode(secret + "=" * (-len(secret) % 8), casefold=True)
    mac = hmac.new(key, struct.pack(">Q", step), hashlib.sha1).digest()
    offset = mac[-1] & 0x0F
    value = struct.unpack(">I", mac[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(value % 10**DIGITS).zfill(DIGITS)


def time_step(now: datetime) -> int:
    return int(now.timestamp()) // STEP_SECONDS


def match_totp(secret: str, code: str, now: datetime, last_step: int | None) -> int | None:
    """The time step ``code`` belongs to, if it is valid and newer than the last one
    accepted (so a code counts once)."""
    code = code.strip().replace(" ", "")
    if len(code) != DIGITS or not code.isdigit():
        return None
    current = time_step(now)
    for step in range(current - DRIFT_STEPS, current + DRIFT_STEPS + 1):
        if last_step is not None and step <= last_step:
            continue
        if hmac.compare_digest(totp(secret, step), code):
            return step
    return None


def otpauth_uri(secret: str, username: str) -> str:
    label = quote(f"{ISSUER}:{username}")
    query = urlencode(
        {"secret": secret, "issuer": ISSUER, "digits": DIGITS, "period": STEP_SECONDS}
    )
    return f"otpauth://totp/{label}?{query}"


def open_secret(vault: Vault, user: UserRow) -> str | None:
    return vault.open(secret_name(user), user.totp_secret) if user.totp_secret else None


def claim(session: Session, statement: Any) -> bool:
    """Run a conditional UPDATE; whether it changed the row (no one was faster)."""
    result = cast(
        CursorResult[Any], session.execute(statement.execution_options(synchronize_session=False))
    )
    return result.rowcount == 1


def check_totp(session: Session, vault: Vault, user: UserRow, code: str, now: datetime) -> bool:
    """A code of the user's enabled TOTP, accepted once, also by concurrent requests:
    the step is claimed by a conditional update."""
    if user.totp_enabled_at is None:
        return False
    secret = open_secret(vault, user)
    if secret is None:
        return False
    step = match_totp(secret, code, now, user.totp_last_step)
    if step is None:
        return False
    newer = or_(UserRow.totp_last_step.is_(None), UserRow.totp_last_step < step)
    if not claim(
        session,
        update(UserRow).where(UserRow.id == user.id, newer).values(totp_last_step=step),
    ):
        return False
    set_committed_value(user, "totp_last_step", step)
    return True


# --- recovery codes ---


def _normal(code: str) -> str:
    return "".join(c for c in code.upper() if c.isalnum())


def _code_hash(code: str) -> str:
    return hashlib.sha256(_normal(code).encode()).hexdigest()


def new_recovery_codes(session: Session, user: UserRow) -> list[str]:
    """Ten new one-time codes (60 bits each); the old ones stop working. Shown once."""
    session.execute(delete(RecoveryCodeRow).where(RecoveryCodeRow.user_id == user.id))
    codes = []
    for _ in range(RECOVERY_CODES):
        raw = "".join(secrets.choice(_ALPHABET) for _ in range(12))
        code = f"{raw[:4]}-{raw[4:8]}-{raw[8:]}"
        session.add(RecoveryCodeRow(user_id=user.id, code_hash=_code_hash(code)))
        codes.append(code)
    session.flush()
    return codes


def use_recovery_code(session: Session, user: UserRow, code: str, now: datetime) -> bool:
    """Each code once, also by concurrent requests (claimed by a conditional update)."""
    return claim(
        session,
        update(RecoveryCodeRow)
        .where(
            RecoveryCodeRow.user_id == user.id,
            RecoveryCodeRow.code_hash == _code_hash(code),
            RecoveryCodeRow.used_at.is_(None),
        )
        .values(used_at=now),
    )


def recovery_codes_left(session: Session, user: UserRow) -> int:
    return (
        session.scalar(
            select(func.count())
            .select_from(RecoveryCodeRow)
            .where(RecoveryCodeRow.user_id == user.id, RecoveryCodeRow.used_at.is_(None))
        )
        or 0
    )


def reseal_totp(session: Session, vault: Vault) -> int:
    """TOTP secrets sealed with the current key (ADR 0022 rotation)."""
    count = 0
    for user in session.scalars(select(UserRow).where(UserRow.totp_secret.is_not(None))):
        if user.totp_secret and (sealed := vault.reseal(secret_name(user), user.totp_secret)):
            user.totp_secret = sealed
            count += 1
    return count
