# 0022: Secrets encrypted at rest

Status: accepted (2026-10-23, proposed 2026-10-22), changes ADR 0015 decision 3 ("not encrypted");
direction approved in the phase 2 plan (`docs/phase-2/01-plan.md` §9.1)

## Context

The AI provider's API key is stored in the database as plain text (ADR 0015). TOTP
secrets (ADR 0021) and, later, alert channel tokens join it. A copied database file
or backup must not give these away.

## Decision

- Secrets are encrypted with AES-256-GCM (`cryptography`, Apache-2.0/BSD) before they
  are written, as `enc:v1:<key id>:<nonce>:<ciphertext>`; the row name is bound as
  associated data, so a value cannot be moved to another row.
- **The key** comes from `NEXUS3D_SECRET_KEY` (32 bytes, base64) or the file named by
  `NEXUS3D_SECRET_KEY_FILE`. Without either, Nexus3d creates a key file
  `secret.key` (mode 0600) next to the database on first start and logs where it is.
  That protects copies of the database alone, not the whole volume; the quickstart
  recommends a key from outside the volume (a Docker secret or an environment
  variable of the hosting panel).
- **Rotation:** set the new key and the old one in `NEXUS3D_SECRET_KEY_OLD`; at start
  every secret is decrypted with whichever key fits and written again with the new
  one. Plain-text secrets from older versions are encrypted at the first start.
- A secret that cannot be decrypted (wrong key) is treated as missing and logged
  without its value; the server still starts. Secrets are never exported, logged or
  returned.

## Consequences

- Losing the key loses the secrets: AI keys must be entered again, TOTP must be set
  up again (admins can reset it).
- Backups of the database are safe to keep apart from the key; backups of the whole
  volume with the generated key file are not.
