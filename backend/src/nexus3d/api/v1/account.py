"""One's own account: password and sessions (ADR 0020); second factors (ADR 0021)."""

import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, select

from nexus3d.api.context import AppContext, ContextDep, SessionDep
from nexus3d.api.problems import PROBLEM_RESPONSES
from nexus3d.api.security import (
    AccountDep,
    CurrentUser,
    relying_party,
    second_factor_enforced,
)
from nexus3d.api.v1.users import SessionInfo, sessions_of
from nexus3d.audit.log import record
from nexus3d.auth import mfa, passkeys, service
from nexus3d.auth.mfa import has_second_factor
from nexus3d.auth.models import PasskeyRow, RecoveryCodeRow, SessionRow, UserRow
from nexus3d.config import Theme
from nexus3d.domain import AuditAction, AuditOutcome, Role

router = APIRouter(prefix="/account", tags=["account"], responses=PROBLEM_RESPONSES)

Password = Annotated[str, Field(min_length=1, max_length=service.MAX_PASSWORD_LENGTH * 4)]


class AccountView(BaseModel):
    username: str
    role: Role
    zones: list[str] | None
    """Zones in the account's area, child zones included; None: everything."""
    second_factor: bool
    needs_second_factor: bool
    """An administrator who must set up a second factor before anything else."""
    sso_name: str | None = None
    """Single sign-on is offered (the provider's name, ADR 0033)."""
    sso_linked: bool = False
    """This account has linked an identity at the provider."""


class ThemeChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    theme: Theme | None
    """None: the installation's theme."""


class PasswordChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    current: Password
    new: Password


def _row(session: SessionDep, user_id: str) -> UserRow:
    row = session.get(UserRow, uuid.UUID(user_id))
    if row is None:
        raise HTTPException(401, "Not signed in")
    return row


@router.get("", operation_id="getAccount")
def get_account(session: SessionDep, user: AccountDep, context: ContextDep) -> AccountView:
    row = _row(session, user.id)
    return AccountView(
        username=user.username,
        role=user.role,
        zones=None if user.zones is None else sorted(user.zones),
        second_factor=has_second_factor(session, row),
        needs_second_factor=user.needs_second_factor,
        sso_name=context.oidc_name if context.oidc is not None else None,
        sso_linked=row.oidc_subject is not None,
    )


@router.post(
    "/sso/unlink", operation_id="unlinkSingleSignOn", status_code=status.HTTP_204_NO_CONTENT
)
def unlink_single_sign_on(session: SessionDep, user: AccountDep, context: ContextDep) -> None:
    """Single sign-on no longer signs this account in (ADR 0033); link again any time."""
    row = _row(session, user.id)
    if row.oidc_subject is not None:
        row.oidc_issuer, row.oidc_subject = None, None
        record(session, at=context.clock.now(), actor=user.username,
               action=AuditAction.ACCOUNT_CHANGED, outcome=AuditOutcome.SUCCESS,
               detail="single sign-on unlinked")  # fmt: skip
    session.commit()


@router.put("/theme", operation_id="setMyTheme", status_code=status.HTTP_204_NO_CONTENT)
def set_my_theme(body: ThemeChange, session: SessionDep, user: AccountDep) -> None:
    """One's own theme (ADR 0018): stored with the account, on every device."""
    _row(session, user.id).theme = body.theme
    session.commit()


@router.put("/password", operation_id="changePassword", status_code=status.HTTP_204_NO_CONTENT)
def change_password(
    body: PasswordChange, session: SessionDep, context: ContextDep, user: AccountDep
) -> None:
    """Needs the current password; ends every other session of the account."""
    key = f"password|{user.id}"
    if (wait := context.throttle.attempt(key)) is not None:
        raise HTTPException(
            429, "Too many attempts; try again later", headers={"Retry-After": str(wait)}
        )
    if service.authenticate(session, user.username, body.current) is None:
        session.commit()
        raise HTTPException(403, "The current password is wrong")
    if problem := service.check_password(body.new, user.username):
        raise HTTPException(422, problem)
    context.throttle.succeeded(key)
    row = _row(session, user.id)
    now = context.clock.now()
    row.password_hash = service.hash_password(body.new)
    row.password_changed_at = now
    ended = service.end_sessions(session, row.id, keep=user.session_id)
    record(
        session,
        at=now,
        actor=user.username,
        action=AuditAction.ACCOUNT_CHANGED,
        outcome=AuditOutcome.SUCCESS,
        detail=f"password changed, {ended} other sessions ended",
    )
    session.commit()


@router.get("/sessions", operation_id="listMySessions")
def list_my_sessions(
    session: SessionDep, context: ContextDep, user: AccountDep
) -> list[SessionInfo]:
    return sessions_of(session, uuid.UUID(user.id), context.clock.now(), user.session_id)


@router.delete(
    "/sessions/{session_id}", operation_id="endMySession", status_code=status.HTTP_204_NO_CONTENT
)
def end_my_session(
    session_id: uuid.UUID, session: SessionDep, context: ContextDep, user: AccountDep
) -> None:
    row = (
        session.query(SessionRow).filter_by(id=session_id, user_id=uuid.UUID(user.id)).one_or_none()
    )
    if row is None:
        raise HTTPException(404, "No such session")
    session.delete(row)
    record(
        session,
        at=context.clock.now(),
        actor=user.username,
        action=AuditAction.ACCOUNT_CHANGED,
        outcome=AuditOutcome.SUCCESS,
        detail="a session ended" + (" (this one)" if session_id == user.session_id else ""),
    )
    session.commit()


# --- second factors (ADR 0021) ---


class PasskeyView(BaseModel):
    id: uuid.UUID
    name: str
    created_at: datetime
    last_used_at: datetime | None


class SecondFactors(BaseModel):
    totp: bool
    recovery_codes_left: int
    passkeys: list[PasskeyView]
    required: bool
    """The installation requires a second factor of this account."""


class TotpSetup(BaseModel):
    secret: str
    """Shown while setting up only: base32, for typing it in."""
    uri: str
    """``otpauth://`` link, shown as a QR code."""


class CodeBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(min_length=6, max_length=10)


class PasswordBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    password: Password


class DisableTotp(PasswordBody):
    code: str = Field(min_length=6, max_length=10)


class RecoveryCodes(BaseModel):
    codes: list[str]
    """Shown once; each works once."""


class NewPasskeyBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Annotated[str, Field(min_length=1, max_length=64)]
    credential: dict[str, Any]
    """What ``navigator.credentials.create`` returned, as JSON."""


def _factors(
    session: SessionDep, context: AppContext, row: UserRow, user: CurrentUser
) -> SecondFactors:
    passkeys = session.scalars(
        select(PasskeyRow).where(PasskeyRow.user_id == row.id).order_by(PasskeyRow.created_at)
    )
    return SecondFactors(
        totp=row.totp_enabled_at is not None,
        recovery_codes_left=mfa.recovery_codes_left(session, row),
        passkeys=[
            PasskeyView(id=p.id, name=p.name, created_at=p.created_at, last_used_at=p.last_used_at)
            for p in passkeys
        ],
        required=second_factor_enforced(context, session, row),
    )


def _audit(session: SessionDep, context: AppContext, user: CurrentUser, detail: str) -> None:
    record(
        session,
        at=context.clock.now(),
        actor=user.username,
        action=AuditAction.SECOND_FACTOR,
        outcome=AuditOutcome.SUCCESS,
        detail=detail,
    )


def _keep_one(session: SessionDep, context: AppContext, row: UserRow) -> None:
    """Refuse to remove the last second factor where the installation requires one."""
    session.flush()
    if second_factor_enforced(context, session, row) and not mfa.has_second_factor(session, row):
        session.rollback()
        raise HTTPException(409, "This installation requires a second factor; add another first")


def _password(session: SessionDep, context: AppContext, user: CurrentUser, password: str) -> None:
    key = f"password|{user.id}"
    if (wait := context.throttle.attempt(key)) is not None:
        raise HTTPException(
            429, "Too many attempts; try again later", headers={"Retry-After": str(wait)}
        )
    if service.authenticate(session, user.username, password) is None:
        raise HTTPException(403, "The password is wrong")
    context.throttle.succeeded(key)


@router.get("/second-factors", operation_id="getSecondFactors")
def get_second_factors(session: SessionDep, context: ContextDep, user: AccountDep) -> SecondFactors:
    return _factors(session, context, _row(session, user.id), user)


@router.post("/totp/setup", operation_id="setupTotp")
def setup_totp(session: SessionDep, context: ContextDep, user: AccountDep) -> TotpSetup:
    """A new secret, not in use until a code from it confirms it (``/totp/enable``)."""
    row = _row(session, user.id)
    if row.totp_enabled_at is not None:
        raise HTTPException(409, "TOTP is on already; turn it off first")
    secret = mfa.new_totp_secret()
    row.totp_secret = context.vault.seal(mfa.secret_name(row), secret)
    session.commit()
    return TotpSetup(secret=secret, uri=mfa.otpauth_uri(secret, row.username))


@router.post("/totp/enable", operation_id="enableTotp")
def enable_totp(
    body: CodeBody, session: SessionDep, context: ContextDep, user: AccountDep
) -> RecoveryCodes:
    """Confirm the secret with a code from the app; returns ten recovery codes, once."""
    key = f"mfa|{user.id}"
    if (wait := context.throttle.attempt(key)) is not None:
        raise HTTPException(
            429, "Too many attempts; try again later", headers={"Retry-After": str(wait)}
        )
    row = _row(session, user.id)
    secret = mfa.open_secret(context.vault, row)
    if row.totp_enabled_at is not None or secret is None:
        raise HTTPException(409, "Start the setup first")
    now = context.clock.now()
    step = mfa.match_totp(secret, body.code, now, None)
    if step is None:
        raise HTTPException(422, "That code does not match; check the time on the phone")
    context.throttle.succeeded(key)
    row.totp_enabled_at, row.totp_last_step = now, step
    codes = mfa.new_recovery_codes(session, row)
    _audit(session, context, user, "TOTP turned on, recovery codes created")
    session.commit()
    return RecoveryCodes(codes=codes)


@router.post("/totp/disable", operation_id="disableTotp", status_code=status.HTTP_204_NO_CONTENT)
def disable_totp(
    body: DisableTotp, session: SessionDep, context: ContextDep, user: AccountDep
) -> None:
    """Needs the password and a current code."""
    _password(session, context, user, body.password)
    row = _row(session, user.id)
    if not mfa.check_totp(session, context.vault, row, body.code, context.clock.now()):
        session.commit()  # a code tried counts as used
        raise HTTPException(403, "That code does not match")
    row.totp_secret, row.totp_enabled_at, row.totp_last_step = None, None, None
    _keep_one(session, context, row)
    if not mfa.has_second_factor(session, row):
        session.execute(delete(RecoveryCodeRow).where(RecoveryCodeRow.user_id == row.id))
    _audit(session, context, user, "TOTP turned off")
    session.commit()


@router.post("/recovery-codes", operation_id="renewRecoveryCodes")
def renew_recovery_codes(
    body: PasswordBody, session: SessionDep, context: ContextDep, user: AccountDep
) -> RecoveryCodes:
    """Ten new codes; the old ones stop working. Needs the password."""
    _password(session, context, user, body.password)
    row = _row(session, user.id)
    if not mfa.has_second_factor(session, row):
        raise HTTPException(409, "Set up a second factor first")
    codes = mfa.new_recovery_codes(session, row)
    _audit(session, context, user, "recovery codes renewed")
    session.commit()
    return RecoveryCodes(codes=codes)


@router.post("/passkeys/options", operation_id="passkeyRegistrationOptions")
def passkey_options(
    request: Request, session: SessionDep, context: ContextDep, user: AccountDep
) -> dict[str, Any]:
    """Options for ``navigator.credentials.create``; the challenge stays with this session."""
    row = _row(session, user.id)
    existing = list(session.scalars(select(PasskeyRow).where(PasskeyRow.user_id == row.id)))
    raw, stored = passkeys.challenge_for(passkeys.REGISTER)
    current = _session_row(session, user)
    current.challenge = stored
    options = passkeys.registration_options(relying_party(request, context), row, existing, raw)
    session.commit()
    return options


@router.post("/passkeys", operation_id="addPasskey", status_code=status.HTTP_201_CREATED)
def add_passkey(
    body: NewPasskeyBody,
    request: Request,
    session: SessionDep,
    context: ContextDep,
    user: AccountDep,
) -> SecondFactors:
    row = _row(session, user.id)
    current = _session_row(session, user)
    challenge = passkeys.stored_challenge(current.challenge, passkeys.REGISTER)
    current.challenge = None
    if challenge is None:
        session.commit()
        raise HTTPException(409, "Ask for the options first")
    try:
        new = passkeys.verify_registration(
            relying_party(request, context), body.credential, challenge
        )
    except passkeys.PasskeyError as exc:
        session.commit()
        raise HTTPException(422, str(exc)) from None
    if session.scalar(select(PasskeyRow).where(PasskeyRow.credential_id == new.credential_id)):
        session.commit()
        raise HTTPException(409, "This passkey is registered already")
    session.add(
        PasskeyRow(
            user_id=row.id,
            name=body.name.strip(),
            credential_id=new.credential_id,
            public_key=new.public_key,
            sign_count=new.sign_count,
            transports=new.transports,
            created_at=context.clock.now(),
        )
    )
    _audit(session, context, user, f"passkey added: {body.name.strip()}")
    session.flush()
    view = _factors(session, context, row, user)
    session.commit()
    return view


@router.delete(
    "/passkeys/{passkey_id}", operation_id="removePasskey", status_code=status.HTTP_204_NO_CONTENT
)
def remove_passkey(
    passkey_id: uuid.UUID,
    body: PasswordBody,
    session: SessionDep,
    context: ContextDep,
    user: AccountDep,
) -> None:
    """Needs the password."""
    _password(session, context, user, body.password)
    passkey = session.get(PasskeyRow, passkey_id)
    if passkey is None or passkey.user_id != uuid.UUID(user.id):
        raise HTTPException(404, "No such passkey")
    session.delete(passkey)
    session.flush()
    _keep_one(session, context, row := _row(session, user.id))
    if not mfa.has_second_factor(session, row):
        session.execute(delete(RecoveryCodeRow).where(RecoveryCodeRow.user_id == row.id))
    _audit(session, context, user, f"passkey removed: {passkey.name}")
    session.commit()


def _session_row(session: SessionDep, user: CurrentUser) -> SessionRow:
    row = session.scalar(select(SessionRow).where(SessionRow.id == user.session_id))
    if row is None:
        raise HTTPException(401, "Not signed in")
    return row
