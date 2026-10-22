"""Second factors (ADR 0021): TOTP, recovery codes, passkeys."""

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from nexus3d.auth.models import PasskeyRow, RecoveryCodeRow, UserRow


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
