# 0010: Local authentication with session cookies

Status: accepted (2026-10-20)

## Context

Before real connectors exist, every endpoint that reads infrastructure data,
changes the simulation or starts an investigation must require a signed-in
user. Nexus3d is self-hosted, usually by one person or a small team, often
behind a reverse proxy. There is no external identity provider to depend on.

## Decision

- **Local accounts.** Passwords are hashed with argon2id (`argon2-cffi`
  defaults), at least 12 characters. Failed sign-ins take as long as
  successful ones (a dummy hash is verified for unknown users).
- **First user.** While no user exists, the server logs a one-time setup token
  at start (or takes `NEXUS3D_SETUP_TOKEN`, at least 16 characters). Creating
  the first account needs it, so whoever reaches the port first cannot claim
  the instance. The token is consumed by the first successful setup.
- **Sessions.** A random session token is set as cookie `nexus3d_session`
  (`HttpOnly`, `SameSite=Strict`, `Secure` when `NEXUS3D_COOKIE_SECURE=true`,
  7 days). Only its SHA-256 digest is stored, so a database leak does not
  leak sessions. Signing out deletes the session.
- **CSRF.** Each session has its own CSRF token, returned by
  `GET /auth/session` and required in `X-CSRF-Token` for every state-changing
  request (constant-time compare). In addition, a state-changing request
  whose `Origin` is neither the request's host nor listed in
  `NEXUS3D_ALLOWED_ORIGINS` is refused.
- **Throttling.** Within five minutes: five attempts per username and client
  address (a success resets this count), twenty per client address over all
  usernames, five setup attempts per client address. Further attempts get
  HTTP 429 with `Retry-After`. An attempt is counted before the password is
  checked, so parallel requests cannot get past the limit. At most two
  password hashes are computed at a time (argon2 needs 64 MiB each), so
  sign-in floods cannot exhaust memory or worker threads. In-memory, per
  process.
- **Setup after setup.** Once an account exists, setup requests are refused
  without an audit entry, so they cannot flood the log.
- **Scope.** Everything except `/health` and `/auth/*` requires a session.
  Sign-in (successful or not), sign-out and setup are written to the audit log.
- **No roles yet.** Every user is an administrator. Roles come with a need
  (and a new ADR).

## Consequences

- No external dependency for sign-in; OIDC can be added later behind the same
  `require_user` dependency.
- The throttle resets on restart and is per process; acceptable for a single
  deployable (ADR 0001).
- Behind a TLS-terminating proxy the operator must set
  `NEXUS3D_COOKIE_SECURE=true`; the README and `.env.example` say so.
