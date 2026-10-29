# 0033: Sign-in through a proxy (forward auth), then OIDC

Status: accepted (2026-10-25) for forward auth; OIDC follows as its own step under
this record. Approved by the maintainer ("Du kannst all diese Ideen umsetzen", for a
list that named OIDC and forward auth). The details are Claude's choice. A change of a
security boundary: reviewed independently before it is used.

## Context

Self-hosters often put a sign-in portal in front of everything (Authelia, Authentik,
oauth2-proxy, Pomerium, Traefik/Caddy forward auth) and want one sign-in, with the
portal's second factor. Nexus3d has its own accounts, passwords and second factors
(ADR 0020, 0021).

## Decision (forward auth)

- **Off unless the operator sets it**, in the environment only (never in the console,
  never by import): `NEXUS3D_FORWARD_AUTH_HEADER` (the header with the user name, e.g.
  `Remote-User`) and `NEXUS3D_FORWARD_AUTH_SECRET` (at least 32 characters).
- **Trust needs the secret.** The proxy must send `X-Nexus3d-Proxy-Secret: <secret>`
  with every request it forwards. A user-name header without the secret is ignored
  (compared in constant time). The client's address is not the test: behind
  `NEXUS3D_FORWARDED_ALLOW_IPS` the server only sees the address the proxy reports.
- **Only existing accounts.** The name must match an active account (invited or made
  by an administrator, with its role and groups); nothing is created from a header. A
  name that matches none signs nobody in (audited, without the name).
- **What the proxy's sign-in replaces.** `GET /auth/session` turns a trusted request
  into an ordinary session (cookie, CSRF token, list of sessions, sign out), marked
  as made through the proxy and audited. Such a session needs no Nexus3d password and
  no Nexus3d second factor: the portal's own sign-in, second factor included, counts
  instead, also where administrators must have one (ADR 0021).
- **The proxy stays in charge.** A trusted request naming another user ends the
  session; so does one without the user header while the session was made through
  the proxy. Signing out of Nexus3d ends its session only; the next visit signs in
  again through the portal.
- Passwords, invitations and the setup assistant keep working beside it (e.g. an
  administrator who can reach the port directly).

## Decision (OIDC, next step)

The authorization code flow with PKCE, `state` and `nonce`, an issuer from the
operator's settings with discovery, ID tokens verified against its JWKS (issuer,
audience, expiry, nonce); accounts matched by a claim the operator names, never
created unless the operator allows it; the client secret sealed (ADR 0022).

## Consequences

- One environment setting can sign people in without a password: the secret must stay
  in the proxy's configuration, and Nexus3d's port must not be reachable around the
  proxy with the secret (it never leaves the proxy).
- The threat model gets T33.
