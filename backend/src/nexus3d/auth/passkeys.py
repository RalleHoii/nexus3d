"""Passkeys (WebAuthn) as a second factor (ADR 0021), verified with py_webauthn.

The relying party is the host the console is served from (or
``NEXUS3D_WEBAUTHN_RP_ID``); each ceremony's challenge is kept with the session that
asked for it and used once.
"""

import base64
import json
import secrets
from dataclasses import dataclass
from typing import Any

from webauthn import (
    generate_authentication_options,
    generate_registration_options,
    options_to_json,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers.exceptions import InvalidAuthenticationResponse, InvalidRegistrationResponse
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria,
    AuthenticatorTransport,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from nexus3d.auth.models import PasskeyRow, UserRow

RP_NAME = "Nexus3d"
REGISTER = "register"
AUTHENTICATE = "authenticate"


class PasskeyError(ValueError):
    """The browser's answer does not verify (wrong origin, challenge, signature…)."""


@dataclass(frozen=True, slots=True)
class RelyingParty:
    rp_id: str
    origins: tuple[str, ...]
    """Pages a passkey answer may come from."""


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def unb64url(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def challenge_for(purpose: str) -> tuple[bytes, str]:
    """A new challenge and how the session stores it (purpose-bound)."""
    raw = secrets.token_bytes(32)
    return raw, f"{purpose}:{b64url(raw)}"


def stored_challenge(stored: str | None, purpose: str) -> bytes | None:
    if not stored or not stored.startswith(f"{purpose}:"):
        return None
    return unb64url(stored.split(":", 1)[1])


def _descriptor(row: PasskeyRow) -> PublicKeyCredentialDescriptor:
    transports = []
    for t in row.transports:
        try:
            transports.append(AuthenticatorTransport(t))
        except ValueError:
            continue
    return PublicKeyCredentialDescriptor(id=row.credential_id, transports=transports or None)


def registration_options(
    rp: RelyingParty, user: UserRow, existing: list[PasskeyRow], challenge: bytes
) -> dict[str, Any]:
    options = generate_registration_options(
        rp_id=rp.rp_id,
        rp_name=RP_NAME,
        user_id=user.id.bytes,
        user_name=user.username,
        challenge=challenge,
        authenticator_selection=AuthenticatorSelectionCriteria(
            resident_key=ResidentKeyRequirement.PREFERRED,
            user_verification=UserVerificationRequirement.PREFERRED,
        ),
        exclude_credentials=[_descriptor(r) for r in existing],
    )
    parsed: dict[str, Any] = json.loads(options_to_json(options))
    return parsed


@dataclass(frozen=True, slots=True)
class NewPasskey:
    credential_id: bytes
    public_key: bytes
    sign_count: int
    transports: list[str]


def verify_registration(
    rp: RelyingParty, credential: dict[str, Any], challenge: bytes
) -> NewPasskey:
    try:
        verified = verify_registration_response(
            credential=credential,
            expected_challenge=challenge,
            expected_rp_id=rp.rp_id,
            expected_origin=list(rp.origins),
        )
    except (InvalidRegistrationResponse, ValueError, KeyError, TypeError) as exc:
        raise PasskeyError("the passkey could not be verified") from exc
    response = credential.get("response")
    raw = response.get("transports") if isinstance(response, dict) else None
    transports = [t for t in raw if isinstance(t, str)][:10] if isinstance(raw, list) else []
    return NewPasskey(
        credential_id=verified.credential_id,
        public_key=verified.credential_public_key,
        sign_count=verified.sign_count,
        transports=transports,
    )


def authentication_options(
    rp: RelyingParty, passkeys: list[PasskeyRow], challenge: bytes
) -> dict[str, Any]:
    options = generate_authentication_options(
        rp_id=rp.rp_id,
        challenge=challenge,
        allow_credentials=[_descriptor(r) for r in passkeys],
        user_verification=UserVerificationRequirement.PREFERRED,
    )
    parsed: dict[str, Any] = json.loads(options_to_json(options))
    return parsed


def find_passkey(passkeys: list[PasskeyRow], credential: dict[str, Any]) -> PasskeyRow | None:
    raw = credential.get("rawId") or credential.get("id")
    if not isinstance(raw, str):
        return None
    try:
        wanted = unb64url(raw)
    except ValueError:
        return None
    return next((p for p in passkeys if secrets.compare_digest(p.credential_id, wanted)), None)


def verify_authentication(
    rp: RelyingParty, credential: dict[str, Any], passkey: PasskeyRow, challenge: bytes
) -> int:
    """The new signature counter."""
    try:
        verified = verify_authentication_response(
            credential=credential,
            expected_challenge=challenge,
            expected_rp_id=rp.rp_id,
            expected_origin=list(rp.origins),
            credential_public_key=passkey.public_key,
            credential_current_sign_count=passkey.sign_count,
        )
    except (InvalidAuthenticationResponse, ValueError, KeyError, TypeError) as exc:
        raise PasskeyError("the passkey could not be verified") from exc
    return verified.new_sign_count
