# 0021: Two-factor authentication: TOTP, recovery codes, passkeys

Status: proposed (2026-10-22), extends ADR 0010; direction approved in the phase 2
plan (`docs/phase-2/01-plan.md` §5.4)

## Context

A console that reads the whole infrastructure needs more than a password, at least
for administrators. Self-hosters use authenticator apps (TOTP) and increasingly
passkeys; both must work without an external service.

## Decision

- **TOTP** (RFC 6238): SHA-1, 6 digits, 30 seconds, one step of clock drift either
  way, implemented with the standard library. A code is accepted once (the last used
  time step is stored), so a code seen over a shoulder cannot be replayed. The secret
  (160 bits) is stored encrypted (ADR 0022) and shown only while setting it up, as a
  QR code and as text.
- **Recovery codes:** ten one-time codes (60 bits each), shown once when TOTP is
  turned on or when they are renewed, stored as SHA-256 digests.
- **Passkeys** (WebAuthn) as a second method, one per device, named and revocable.
  The relying party is the host the console is served from (or
  `NEXUS3D_WEBAUTHN_RP_ID`); user verification is preferred. Passkeys are a second
  factor here, not a replacement for the password.
- **Sign-in in two steps.** After a correct password, an account with a second factor
  gets a pending session that can do nothing but finish the sign-in (5 minutes);
  `POST /auth/mfa` with a code, a recovery code or a passkey turns it into a full
  session. Attempts are throttled like passwords (5 per account in 5 minutes) and
  audited without the code.
- **Enforcement for admins** (a setting, also `NEXUS3D_REQUIRE_2FA_ADMINS`): an admin
  without a second factor can sign in, but every route except setting one up, the
  session and signing out answers 403 until it is done.
- Turning a factor off needs the password and, for TOTP, a current code. Admins can
  reset another account's second factors (audited), e.g. after a lost phone.

## Consequences

- Losing the authenticator and the recovery codes needs another admin, or access to
  the server (the command line can reset an account's factors).
- Passkeys are bound to the host name: a console reached under several names needs
  `NEXUS3D_WEBAUTHN_RP_ID`.
- New dependency: `webauthn` (py_webauthn, BSD-3-Clause) for verifying passkeys.
