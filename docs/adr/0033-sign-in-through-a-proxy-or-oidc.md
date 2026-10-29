# 0033: Sign-in through a proxy (forward auth), then OIDC

Status: accepted (2026-10-25); forward auth built 2026-10-27, OIDC 2026-10-29. Approved by the maintainer ("Du kannst all diese Ideen umsetzen", for a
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

## Decision (OIDC)

- **Off unless the operator sets it**, in the environment only: `NEXUS3D_OIDC_ISSUER`
  (https), `NEXUS3D_OIDC_CLIENT_ID`, `NEXUS3D_OIDC_CLIENT_SECRET`, and
  `NEXUS3D_PUBLIC_URL` for the return address `<public url>/api/v1/auth/oidc/callback`;
  optional `NEXUS3D_OIDC_USERNAME_CLAIM` (default `preferred_username`) and
  `NEXUS3D_OIDC_NAME` (the button: "Sign in with …"). The client secret stays in the
  environment and is sent only to the token endpoint, in HTTP Basic auth.
- **The authorization code flow with PKCE (S256), `state` and `nonce`.** The state is
  kept on the server (ten minutes, used once, at most 1000 at a time) and in a cookie
  for this path only (`SameSite=Lax`, so the provider's redirect brings it), so a
  callback from another browser is refused.
- **Nothing from the provider is trusted unchecked:** its discovery document must name
  the configured issuer; endpoints must be https; answers are bounded; ID tokens are
  verified with the provider's keys (JWKS, refetched at most once a minute when a key
  is unknown), RS256 or ES256 only (never `none` or a shared secret, RSA keys of 2048
  bits or more), then issuer, audience (and `azp` with several), expiry and nonce.
  Verified with `cryptography`, which Nexus3d already uses: no new dependency.
- **Only existing accounts**, matched exactly by the claim; nothing is created. The
  provider's sign-in replaces the password only: an account with a Nexus3d second
  factor still enters it (unlike forward auth, where the portal is in front of every
  request).
- Failures send the browser back to the sign-in screen with a short reason; they are
  audited only when the sign-in was started in that browser, so the public callback
  cannot fill the audit log.

## Consequences

- One environment setting can sign people in without a password: the secret must stay
  in the proxy's configuration, and Nexus3d's port must not be reachable around the
  proxy with the secret (it never leaves the proxy).
- The threat model gets T33.
